
import geopandas as gpd

from src import aggregation, config, data_access, figures, validation
from src.utils import get_logger

# Output file names, written into data/processed.
LONG_FILE = "population_long.csv"
INDICATOR_FILE = "county_indicators.csv"
PRIMARY_FILE = "kenya_population_by_county.csv"

# The validation log is one of the deliverables, so it is written into outputs/
# where it is kept, rather than into logs/ which is ignored as per machine noise.
# It records every file processed, anything missing, each check performed and the
# decisions taken, which is what the brief asks the log to document.
VALIDATION_LOG = "validation_log.txt"

# The decisions taken about data quality, written into the log at the start of
# every run. The brief asks the log to document them, and putting them here
# rather than only in the README means the log is self contained: whoever reads
# it can see what was decided without opening anything else.
DECISIONS = [
    "Source: 1km_ua/constrained. The brief says unconstrained in prose but its "
    "path says constrained, and the path is specific. 'ua' means UN adjusted.",
    "Only the f and m rasters are downloaded. Totals are derived as f + m, so "
    "the t files would be a redundant 100 extra downloads.",
    "Children under 5 is age codes 00 and 01 added together. WorldPop splits "
    "the under fives into under 1 and ages 1 to 4, so taking one code alone "
    "would miss every infant.",
    "Nodata is -99999 and is masked out before any sum. Left unmasked, county "
    "totals come out around minus 83 billion.",
    "GADM level 2 is 300 constituencies, not counties. The 47 counties are in "
    "NAME_1, so level 2 is dissolved up one level.",
    "County names are kept exactly as GADM writes them, so HomaBay and "
    "TaitaTaveta keep their unspaced form rather than being silently renamed.",
    "Zone grid uses all_touched=True. With centre only assignment 0.264 per "
    "cent of people fall in no county at all, mostly coast and border; this "
    "brings that down to 0.022 per cent. The cost is that a pixel straddling "
    "two counties is credited to one of them. Each pixel is still in exactly "
    "one zone, so nobody is double counted.",
    "Dependency ratio is (under 5 + 65 and over) / working age, per the brief. "
    "That leaves ages 5 to 14 out of the numerator, unlike the standard 0 to 14 "
    "definition, so those people are reported separately as population_5_14.",
    "Every ratio guards its denominator and yields NaN rather than infinity, so "
    "an empty county cannot break the dashboard colour scales.",
    "A raster whose per-pixel maximum exceeds 1200 people is logged as a "
    "warning, not rejected. The true maximum in this data is about 1904 people "
    "in dense Nairobi pixels, so roughly 29 of the 200 files warn and those "
    "warnings are expected.",
    "Files already on disk at the right byte size are not downloaded again, and "
    "an interrupted download is left as a .part file so it is never mistaken "
    "for a complete raster.",
]


def log_decisions(logger):
    """Write the data quality decisions into the validation log.

    Args:
        logger: logger from utils.get_logger.

    Returns:
        None. Everything goes to the log.
    """
    logger.info("DECISIONS TAKEN ON DATA QUALITY")
    for number, decision in enumerate(DECISIONS, start=1):
        logger.info("  %2d. %s", number, decision)
    logger.info("-" * 70)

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
    logger = get_logger("pipeline", config.OUTPUT_DIR / VALIDATION_LOG)
    logger.info("=" * 70)
    logger.info("Kenya population pipeline starting")
    log_decisions(logger)

    # ---- 1. boundaries ----
    logger.info("STEP 1 of 7: boundaries")
    boundary_path = data_access.fetch_boundaries(logger)
    counties = load_counties(boundary_path, logger)

    # Stop if the counties are not what the rest of the run assumes. Everything
    # downstream is keyed on these 47 names, so a problem here would quietly
    # corrupt the output rather than fail.
    problems = validation.validate_counties(counties, logger)
    if problems:
        raise ValueError(f"county validation failed: {problems}")

    # ---- 2. work out which rasters we need ----
    logger.info("STEP 2 of 7: file index")
    index = data_access.build_file_index(
        config.YEARS, config.SEXES, config.AGE_CODES
    )
    logger.info("Expecting %d rasters", len(index))

    # ---- 3. check what the server actually has, then download ----
    logger.info("STEP 3 of 7: availability and download")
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
    logger.info("STEP 4 of 7: spatial alignment")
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
    logger.info("STEP 5 of 7: aggregation")
    long_df = aggregation.aggregate_all(usable, counties, zones.ravel(), logger)

    long_path = config.PROCESSED_DIR / LONG_FILE
    long_df.to_csv(long_path, index=False)
    logger.info("Wrote %s (%d rows)", long_path, len(long_df))

    # ---- 6. derive the indicators ----
    logger.info("STEP 6 of 7: indicators")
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

    # ---- 7. figures ----
    logger.info("STEP 7 of 7: figures")
    figure_paths = figures.make_all(table, counties, logger)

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

    logger.info("Figures written: %s", ", ".join(p.name for p in figure_paths))

    return table


if __name__ == "__main__":
    main()
