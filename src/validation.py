"""File, spatial and data quality validation checks."""
import rasterio

from src import config

# A single 1 km pixel holding more than this many people of ONE age band and ONE
# sex is worth a warning. It is a smell test, not a hard rule, so nothing is
# rejected on the strength of it.
#
# Set deliberately tight. Measured against the 200 downloaded rasters the real
# maximum is about 1900 people per pixel, in the child bands over central
# Nairobi, so this threshold warns on roughly 80 of the 200 files. The warnings
# are expected, they are there to be skimmed rather than acted on one by one.
MAX_PLAUSIBLE_PER_PIXEL = 600


def validate_age_sex_coverage(records, logger):
    """Verify both sexes exist for every age group in every year.

    Args:
        records: list of file records from data_access.build_file_index, each
            holding at least the keys year, sex and age.
        logger: logger from utils.get_logger, used to record every gap found.

    Returns:
        List of (year, age, [missing sexes]) tuples. Empty list means coverage
        is complete.
    """

    logger.info("Checking age and sex coverage across %d records", len(records))

    # Group the records so we can ask, for one year and one age band, which sexes
    # we actually have. The key is (year, age) and the value is the set of sexes.
    found = {}
    for record in records:
        key = (record["year"], record["age"])
        found.setdefault(key, set()).add(record["sex"])

    # Now compare what we have against every combination we expect. Both sexes are
    # needed because totals are derived as female + male, so a missing sex would
    # silently halve that age band instead of showing up as a gap.
    gaps = []
    for year in config.YEARS:
        for age in config.AGE_CODES:
            have = found.get((year, age), set())
            missing = set(config.SEXES) - have

            if missing:
                gaps.append((year, age, sorted(missing)))
                logger.error(
                    "COVERAGE GAP year %s age %s is missing sex %s",
                    year, age, ", ".join(sorted(missing)),
                )

    if gaps:
        logger.error(
            "%d year and age combinations are incomplete, totals for them "
            "would be wrong, not just absent", len(gaps),
        )
    else:
        logger.info(
            "Coverage complete: both sexes present for all %d age bands in all %d years",
            len(config.AGE_CODES), len(config.YEARS),
        )

    return gaps


def validate_crs(gdf, raster_path, logger):
    """Confirm boundaries and rasters share EPSG:4326, align them if not.

    Args:
        gdf: GeoDataFrame of boundaries, read from the GADM file.
        raster_path: path to any one raster, used as the reference CRS.
        logger: logger from utils.get_logger.

    Returns:
        The same GeoDataFrame if the CRS already matches, otherwise a
        reprojected copy of it. The rasters are never altered.

    Raises:
        ValueError: if the boundary file has no CRS at all, since there is then
            no safe way to align the two.
    """

    with rasterio.open(raster_path) as src:
        raster_crs = src.crs

    logger.info("Boundary CRS %s, raster CRS %s", gdf.crs, raster_crs)

    # Both should already be WGS 84. GADM publishes in EPSG:4326 and so does
    # WorldPop, so a mismatch here means something unexpected was downloaded.
    if gdf.crs is None:
        raise ValueError(
            "the boundary file has no CRS set, cannot safely align it to the rasters"
        )

    if gdf.crs == raster_crs:
        logger.info("CRS match, no reprojection needed")
        return gdf

    # Reproject the boundaries rather than the rasters. Warping 200 rasters would
    # be slow and would resample population counts, which must not be altered.
    logger.warning(
        "CRS mismatch, reprojecting boundaries from %s to %s", gdf.crs, raster_crs
    )
    return gdf.to_crs(raster_crs)


def validate_counties(gdf, logger, expected=47):
    """Confirm all 47 counties are present and names are clean.

    Args:
        gdf: GeoDataFrame of counties, after the dissolve up to level 1. The
            name is read from a "county" column, or "NAME_1" if that is absent.
        logger: logger from utils.get_logger.
        expected: how many counties there should be. Kenya has 47.

    Returns:
        List of problem descriptions as strings. Empty list means every check
        passed.

    Raises:
        KeyError: if neither a "county" nor a "NAME_1" column is present.
    """

    # The county name lives in NAME_1 in the raw GADM file. After the dissolve it
    # is usually renamed to "county", so accept either.
    if "county" in gdf.columns:
        name_column = "county"
    elif "NAME_1" in gdf.columns:
        name_column = "NAME_1"
    else:
        raise KeyError(
            f"no county name column found, looked for 'county' and 'NAME_1' "
            f"in {list(gdf.columns)}"
        )

    names = list(gdf[name_column])
    logger.info("Found %d rows in column '%s'", len(names), name_column)

    problems = []

    # Check 1, the count. The brief asks for the 47 counties, so anything else
    # means the dissolve to level 1 did not happen or went wrong.
    if len(names) != expected:
        problems.append(f"expected {expected} counties, found {len(names)}")
        logger.error("COUNT expected %d counties, found %d", expected, len(names))

    # Check 2, duplicates. Two rows for one county would double count its people.
    seen = set()
    duplicates = set()
    for name in names:
        if name in seen:
            duplicates.add(name)
        seen.add(name)

    if duplicates:
        problems.append(f"duplicate county names: {sorted(duplicates)}")
        logger.error("DUPLICATE county names %s", sorted(duplicates))

    # Check 3, empty or padded names, which break joins to the dashboard later.
    for name in names:
        if name is None or str(name).strip() == "":
            problems.append("a county name is blank")
            logger.error("BLANK county name found")
        elif str(name) != str(name).strip():
            problems.append(f"county name has surrounding spaces: {name!r}")
            logger.warning("PADDED county name %r", name)

    # Check 4, geometry. An invalid or empty polygon would drop that county from
    # the zonal aggregation without any obvious error.
    empty = gdf[gdf.geometry.is_empty | gdf.geometry.isna()]
    if len(empty) > 0:
        problems.append(f"{len(empty)} counties have no geometry")
        logger.error("EMPTY geometry for %s", list(empty[name_column]))

    invalid = gdf[~gdf.geometry.is_valid]
    if len(invalid) > 0:
        # Not fatal, rasterio can usually still burn these, so warn and carry on.
        logger.warning("INVALID geometry for %s", list(invalid[name_column]))

    # Log the full list once. GADM writes some names without spaces, for example
    # HomaBay and TaitaTaveta, so this is here to be read by eye before the names
    # are used as dashboard labels.
    logger.info("County names: %s", ", ".join(sorted(str(n) for n in names)))

    if problems:
        logger.error("County validation found %d problem(s)", len(problems))
    else:
        logger.info("County validation passed: %d clean, unique counties", len(names))

    return problems


def check_raster_values(array, label, logger):
    """Log negative values, all-zero rasters and implausible maxima.

    Args:
        array: the raster band, expected to be read with masked=True so that
            nodata is already excluded.
        label: short name for the log lines, for example "f_00_2025".
        logger: logger from utils.get_logger.

    Returns:
        List of short problem labels, for example ["negative values"]. Empty
        list means the raster looks sound.
    """

    # The array is expected to arrive masked, so nodata (-99999) is already
    # excluded. If it is not masked, the checks below will catch it as negatives.
    problems = []

    total = float(array.sum())
    smallest = float(array.min())
    largest = float(array.max())

    # Check 1, negatives. Population cannot be negative, so this almost always
    # means nodata was read as a real value instead of being masked out.
    if smallest < 0:
        problems.append("negative values")
        logger.error(
            "NEGATIVE values in %s, min is %s. Nodata is probably not masked.",
            label, smallest,
        )

    # Check 2, an empty raster. A file that reads as all zeros is usually a failed
    # download rather than a genuine absence of people.
    if total == 0:
        problems.append("all zero")
        logger.error("ALL ZERO raster %s, the file is likely corrupt", label)

    # Check 3, an implausibly crowded pixel, which suggests a units or scaling issue.
    if largest > MAX_PLAUSIBLE_PER_PIXEL:
        problems.append("implausible maximum")
        logger.warning(
            "HIGH maximum in %s, %s people in one 1 km pixel for a single age and sex",
            label, round(largest, 1),
        )

    logger.info(
        "%s: sum %s, min %s, max %s", label, round(total, 1), smallest, round(largest, 1)
    )

    return problems
