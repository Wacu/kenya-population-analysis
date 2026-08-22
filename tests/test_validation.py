"""Tests for the validation module.

These run against the real downloaded data in data/raw and data/boundaries,
rather than against invented fixtures. The point is to prove the checks fire on
the actual WorldPop and GADM files, including the two traps found while
exploring them: nodata of -99999 and GADM level 2 being constituencies.

If the data has not been downloaded yet, the tests that need it are skipped
rather than failed, so the suite still runs on a clean checkout.
"""
import geopandas as gpd
import numpy as np
import pytest
import rasterio

from src import config, data_access, validation
from src.utils import get_logger

# A raster used by several tests. Any of the 200 would do.
SAMPLE_RASTER = config.RAW_DIR / "2025" / "ken_f_00_2025_CN_1km_R2024B_UA_v1.tif"
BOUNDARY_FILE = config.BOUNDARY_DIR / "gadm41_KEN_2.json"

# Skip markers, so a clean checkout without the data reports skips not failures.
needs_raster = pytest.mark.skipif(
    not SAMPLE_RASTER.exists(),
    reason="rasters not downloaded, run the pipeline first",
)
needs_boundaries = pytest.mark.skipif(
    not BOUNDARY_FILE.exists(),
    reason="boundaries not downloaded, run the pipeline first",
)


@pytest.fixture(scope="module")
def logger():
    """A logger writing to its own test log, so test output is kept separate."""
    return get_logger("tests", config.LOG_DIR / "test_validation.log")


@pytest.fixture(scope="module")
def raw_counties():
    """The GADM file as published: 300 constituencies, counties in NAME_1."""
    return gpd.read_file(BOUNDARY_FILE)


@pytest.fixture(scope="module")
def counties(raw_counties):
    """The 47 counties, dissolved up from level 2 the way the pipeline does it."""
    return raw_counties.dissolve(by="NAME_1", as_index=False)[["NAME_1", "geometry"]]


# ==================== age and sex coverage ====================

def test_full_index_has_complete_coverage(logger):
    """The 200 expected files cover both sexes for every age band and year."""
    index = data_access.build_file_index(
        config.YEARS, config.SEXES, config.AGE_CODES
    )
    assert len(index) == 200

    gaps = validation.validate_age_sex_coverage(index, logger)
    assert gaps == []


def test_missing_sex_is_reported_not_ignored(logger):
    """Dropping one sex must be flagged, since totals are derived as f + m.

    This is the failure that matters most. A missing sex does not leave a hole
    in the output, it silently halves that age band, so it has to be caught here.
    """
    index = data_access.build_file_index(
        config.YEARS, config.SEXES, config.AGE_CODES
    )
    # Remove exactly one file, male age 05 in 2023.
    broken = [
        r for r in index
        if not (r["year"] == 2023 and r["sex"] == "m" and r["age"] == "05")
    ]
    assert len(broken) == 199

    gaps = validation.validate_age_sex_coverage(broken, logger)
    assert gaps == [(2023, "05", ["m"])]


def test_whole_year_missing_is_reported(logger):
    """A year absent altogether shows up as a gap for all 20 age bands."""
    index = data_access.build_file_index([2021, 2022], config.SEXES, config.AGE_CODES)
    gaps = validation.validate_age_sex_coverage(index, logger)

    # 2023, 2024 and 2025 are all absent, so 3 years x 20 age bands.
    assert len(gaps) == 3 * len(config.AGE_CODES)


# ==================== CRS ====================

@needs_raster
@needs_boundaries
def test_boundaries_and_rasters_already_share_crs(raw_counties, logger):
    """Both sources are WGS 84, so no reprojection should happen."""
    result = validation.validate_crs(raw_counties, SAMPLE_RASTER, logger)

    assert str(result.crs) == "EPSG:4326"
    # Unchanged object means no reprojection was needed.
    assert result.crs == raw_counties.crs


@needs_raster
@needs_boundaries
def test_mismatched_crs_is_reprojected_to_the_raster(raw_counties, logger):
    """Boundaries in another CRS come back matching the raster, not the other way."""
    # Deliberately push the boundaries into a different CRS.
    wrong_crs = raw_counties.to_crs("EPSG:21037")
    assert str(wrong_crs.crs) != "EPSG:4326"

    result = validation.validate_crs(wrong_crs, SAMPLE_RASTER, logger)
    # Compare EPSG codes, not the string form. A CRS taken from rasterio prints
    # as a full WKT block, so str() would not equal "EPSG:4326" even when it is.
    assert result.crs.to_epsg() == 4326


@needs_raster
@needs_boundaries
def test_missing_crs_raises(raw_counties, logger):
    """Boundaries with no CRS cannot be aligned safely, so this must raise."""
    # set_crs with allow_override is the supported way to clear a CRS. Assigning
    # to .crs directly does the same thing but is deprecated.
    no_crs = raw_counties.set_crs(None, allow_override=True)

    with pytest.raises(ValueError):
        validation.validate_crs(no_crs, SAMPLE_RASTER, logger)


# ==================== counties ====================

@needs_boundaries
def test_dissolved_counties_are_the_47(counties, logger):
    """After the dissolve there are 47 clean, unique counties and no problems."""
    assert len(counties) == 47

    problems = validation.validate_counties(counties, logger)
    assert problems == []


@needs_boundaries
def test_raw_level2_is_rejected(raw_counties, logger):
    """The GADM file as published is 300 constituencies, so it must fail.

    This guards the assumption the whole aggregation rests on. If someone
    later feeds level 2 straight into the zonal step, this test is what says no.
    """
    assert len(raw_counties) == 300

    problems = validation.validate_counties(raw_counties, logger)
    assert problems, "level 2 has 300 rows, it must not pass as counties"
    assert any("expected 47" in p for p in problems)


@needs_boundaries
def test_name_2_is_constituencies_not_counties(raw_counties):
    """NAME_2 is constituencies, which is why counties are taken from NAME_1.

    Level 2 holds 300 constituencies against Kenya's 47 counties, and the names
    are not even unique, so NAME_2 cannot stand in for a county label. One row
    is a bare numeric code rather than a name.
    """
    # The type column says outright what these units are.
    assert set(raw_counties["ENGTYPE_2"]) == {"Constituency"}

    # Far too many distinct values to be counties, and not unique either.
    assert raw_counties["NAME_2"].nunique() == 298
    assert raw_counties["NAME_1"].nunique() == 47

    # At least one NAME_2 is an unusable numeric code.
    codes = [v for v in raw_counties["NAME_2"] if str(v).strip().isdigit()]
    assert codes, "expected at least one numeric NAME_2 code"


@needs_boundaries
def test_blank_county_name_is_flagged(counties, logger):
    """An empty name would break the join to the dashboard, so it is reported."""
    broken = counties.copy()
    broken.loc[0, "NAME_1"] = "  "

    problems = validation.validate_counties(broken, logger)
    assert any("blank" in p for p in problems)


@needs_boundaries
def test_duplicate_county_is_flagged(counties, logger):
    """Two rows for one county would double count its people."""
    broken = counties.copy()
    broken.loc[1, "NAME_1"] = broken.loc[0, "NAME_1"]

    problems = validation.validate_counties(broken, logger)
    assert any("duplicate" in p for p in problems)


@needs_boundaries
def test_missing_name_column_raises(counties, logger):
    """With no county or NAME_1 column there is nothing to validate against."""
    renamed = counties.rename(columns={"NAME_1": "something_else"})

    with pytest.raises(KeyError):
        validation.validate_counties(renamed, logger)


@needs_boundaries
def test_county_column_is_accepted_too(counties, logger):
    """The dissolve step renames NAME_1 to county, so that name must work."""
    renamed = counties.rename(columns={"NAME_1": "county"})

    problems = validation.validate_counties(renamed, logger)
    assert problems == []


# ==================== raster values ====================

@needs_raster
def test_masked_raster_passes(logger):
    """Read with masked=True, a real raster has no negatives and is not empty."""
    with rasterio.open(SAMPLE_RASTER) as src:
        array = src.read(1, masked=True)

    problems = validation.check_raster_values(array, "f_00_2025", logger)
    # The tight per-pixel threshold may warn, but nothing else should.
    assert "negative values" not in problems
    assert "all zero" not in problems


@needs_raster
def test_unmasked_nodata_is_caught(logger):
    """Reading without the mask must be flagged, this is the -99999 trap.

    Nodata is -99999, so an unmasked read sums to a large negative number. If
    this check ever stops firing, county totals would be nonsense.
    """
    with rasterio.open(SAMPLE_RASTER) as src:
        array = src.read(1)          # deliberately not masked

    problems = validation.check_raster_values(array, "f_00_2025 unmasked", logger)
    assert "negative values" in problems
    assert array.sum() < 0


@needs_raster
def test_nodata_value_is_what_we_expect(logger):
    """The whole masking approach assumes nodata is -99999. Pin that down."""
    with rasterio.open(SAMPLE_RASTER) as src:
        assert src.nodata == -99999.0
        assert str(src.crs) == "EPSG:4326"


def test_all_zero_array_is_flagged(logger):
    """A raster of all zeros means a failed download, not an empty county."""
    problems = validation.check_raster_values(
        np.zeros((10, 10)), "fake empty", logger
    )
    assert "all zero" in problems


def test_implausible_pixel_is_flagged(logger):
    """A single absurd pixel triggers the per-pixel warning."""
    array = np.zeros((10, 10))
    array[5, 5] = validation.MAX_PLAUSIBLE_PER_PIXEL + 1

    problems = validation.check_raster_values(array, "fake crowded", logger)
    assert "implausible maximum" in problems


# ==================== the grid every raster shares ====================

@needs_raster
def test_all_rasters_share_one_grid():
    """The zone grid is built once and reused, so every raster must align.

    Only the headers are read, so this stays fast across all 200 files.
    """
    files = sorted(config.RAW_DIR.rglob("*.tif"))
    if len(files) < 2:
        pytest.skip("need more than one raster to compare grids")

    grids = set()
    for path in files:
        with rasterio.open(path) as src:
            grids.add((src.shape, tuple(src.transform), str(src.crs), src.nodata))

    assert len(grids) == 1, f"rasters do not share one grid, found {len(grids)}"
