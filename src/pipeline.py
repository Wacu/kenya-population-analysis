"""Entry point. Run with: python src/pipeline.py"""
import geopandas as gpd

from src import aggregation, config, data_access, validation
from src.utils import get_logger

# Output file names, written into data/processed.
LONG_FILE = "population_long.csv"
INDICATOR_FILE = "county_indicators.csv"
PRIMARY_FILE = "kenya_population_by_county.csv"

# The primary deliverable holds exactly these columns, in this order. County
# names are left as GADM writes them, so HomaBay and TaitaTaveta keep their
# unspaced form rather than being quietly renamed.
PRIMARY_COLUMNS = [
    "county",
    "year",
    "total_population",
    "children_under_5",
    "working_age",
    "elderly_65plus",
    "sex_ratio",
    "dependency_ratio",
    "child_dependency_ratio",
    "elderly_dependency_ratio",
    "pct_children",
    "pct_elderly",
]


def load_counties(boundary_path, logger):
    """Read the GADM file and dissolve it up to the 47 counties.

    GADM level 2 is 300 constituencies, not counties. The counties are in the
    NAME_1 column, so the constituencies are dissolved up one level and the
    column renamed to county.

    Args:
        boundary_path: path to gadm41_KEN_2.json, from fetch_boundaries.
        logger: logger from utils.get_logger.

    Returns:
        GeoDataFrame with a county column and one row per county, index reset so
        row order is stable. Row order sets the zone numbers later, so it must
        not be changed after this point.
    """
    raw = gpd.read_file(boundary_path)
    logger.info(
        "Read %d level 2 units (%s)",
        len(raw), ", ".join(sorted(set(raw["ENGTYPE_2"].astype(str)))),
    )

    # Dissolve merges all the constituency polygons that share a NAME_1 into one
    # county polygon. Only the name and the geometry are kept.
    counties = raw.dissolve(by="NAME_1", as_index=False)[["NAME_1", "geometry"]]
    counties = counties.rename(columns={"NAME_1": "county"}).reset_index(drop=True)

    logger.info("Dissolved to %d counties", len(counties))
    return counties


def main():
    """Access, validate, aggregate and write the analytical dataset.

    Runs the whole thing in order: fetch the data, check it, aggregate the
    rasters to counties, derive the indicators, write two CSVs. Safe to re-run,
    since anything already downloaded is skipped.

    Returns:
        The final county by year indicator DataFrame. Also written to
        data/processed/county_indicators.csv.
    """
    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    logger = get_logger("pipeline", config.LOG_DIR / "pipeline.log")
    logger.info("=" * 70)
    logger.info("Kenya population pipeline starting")

    # ---- 1. boundaries ----
    logger.info("STEP 1 of 6: boundaries")
    boundary_path = data_access.fetch_boundaries(logger)
    counties = load_counties(boundary_path, logger)

    # Stop if the counties are not what the rest of the run assumes. Everything
    # downstream is keyed on these 47 names, so a problem here would quietly
    # corrupt the output rather than fail.
    problems = validation.validate_counties(counties, logger)
    if problems:
        raise ValueError(f"county validation failed: {problems}")

    # ---- 2. work out which rasters we need ----
    logger.info("STEP 2 of 6: file index")
    index = data_access.build_file_index(
        config.YEARS, config.SEXES, config.AGE_CODES
    )
    logger.info("Expecting %d rasters", len(index))

    # ---- 3. check what the server actually has, then download ----
    logger.info("STEP 3 of 6: availability and download")
    present, missing = data_access.check_availability(index, logger)
    usable, failed = data_access.download_all(present, logger)

    # Coverage is checked on what we ended up with, not on what we hoped for.
    # A missing sex halves an age band rather than leaving a hole, so this is
    # the check that matters most.
    gaps = validation.validate_age_sex_coverage(usable, logger)
    if gaps:
        logger.warning(
            "Continuing with %d incomplete year and age combinations. "
            "Totals for those bands understate the true figure.", len(gaps),
        )

    if not usable:
        raise RuntimeError("no rasters available, cannot aggregate")

    # ---- 4. spatial checks and the zone grid ----
    logger.info("STEP 4 of 6: spatial alignment")
    reference_raster = usable[0]["path"]
    counties = validation.validate_crs(counties, reference_raster, logger)

    # The zone grid is built once, from one raster, and reused for all of them.
    # This is only valid because every raster shares the same grid, which
    # tests/test_validation.py checks.
    zones = aggregation.build_zone_grid(counties, reference_raster)
    logger.info(
        "Zone grid built: %s, %d pixels fall inside a county",
        zones.shape, int((zones > 0).sum()),
    )

    # ---- 5. aggregate ----
    logger.info("STEP 5 of 6: aggregation")
    long_df = aggregation.aggregate_all(usable, counties, zones.ravel(), logger)

    long_path = config.PROCESSED_DIR / LONG_FILE
    long_df.to_csv(long_path, index=False)
    logger.info("Wrote %s (%d rows)", long_path, len(long_df))

    # ---- 6. derive the indicators ----
    logger.info("STEP 6 of 6: indicators")
    table = aggregation.derive_indicators(long_df)

    # The primary deliverable: exactly the requested columns, in order. Written
    # first because this is the file the assessment asks for.
    primary_path = config.PROCESSED_DIR / PRIMARY_FILE
    table[PRIMARY_COLUMNS].to_csv(primary_path, index=False)
    logger.info("Wrote %s (%d rows, %d columns) <- primary dataset",
                primary_path, len(table), len(PRIMARY_COLUMNS))

    # The wider table as well, keeping the sex split, the 5 to 14 band, area and
    # density. The dashboard reads this one.
    indicator_path = config.PROCESSED_DIR / INDICATOR_FILE
    table.to_csv(indicator_path, index=False)
    logger.info("Wrote %s (%d rows, %d columns)",
                indicator_path, len(table), len(table.columns))

    # A short summary at the end, so the tail of the log says whether the run
    # produced something sensible without having to open the CSV.
    logger.info("-" * 70)
    logger.info(
        "Done. %d counties, %d years, %d rasters aggregated, %d failed, %d missing.",
        table["county"].nunique(), table["year"].nunique(),
        len(usable), len(failed), len(missing),
    )
    for year, total in table.groupby("year")["total_population"].sum().items():
        logger.info("  %s national total %s", year, f"{total:,.0f}")

    return table


if __name__ == "__main__":
    main()
