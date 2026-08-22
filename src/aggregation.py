"""Raster to county aggregation and derived demographic indicators."""
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize

from src import config, validation

# Zone 0 is reserved for "not in any county", which is most of the grid once you
# count the sea and the land over the border. Counties are numbered 1 upwards.
NO_COUNTY = 0

# Whether a pixel only touched by a county counts as inside it.
#
# Measured on the 2025 female infants raster: with False, a pixel belongs to the
# county covering its centre and 0.264 per cent of the population lands in no
# county at all, mostly along the coast and the borders. With True that drops to
# 0.022 per cent, twelve times better.
#
# The cost of True is that a pixel straddling two counties is given to whichever
# was rasterised last, so a handful of border pixels are credited to a neighbour.
# Losing people entirely is the worse error of the two, so True is the default.
# Each pixel still appears in exactly one zone, so nobody is counted twice.
ALL_TOUCHED = True


def build_zone_grid(counties, reference_raster):
    """Rasterise county polygons once onto the raster grid, return the zone array.

    Every raster shares one grid, so this is done a single time and the result is
    reused for all 200 files. That is what makes the aggregation tractable.

    Args:
        counties: GeoDataFrame of the 47 counties, already dissolved to level 1
            and in the same CRS as the rasters. Row order sets the zone numbers,
            so it must not be reordered afterwards.
        reference_raster: path to any one raster, used for its shape and
            transform. All 200 share these.

    Returns:
        A 2D int32 array the same shape as the raster. Each cell holds the zone
        number of the county covering it, or 0 for no county. Callers flatten it
        with .ravel() before passing it to zonal_sum.
    """
    with rasterio.open(reference_raster) as src:
        shape = src.shape
        transform = src.transform

    # Pair each geometry with its zone number. Counties are 1..47 because 0 means
    # "no county", so zone number is the row position plus one.
    shapes = []
    for position, geometry in enumerate(counties.geometry):
        shapes.append((geometry, position + 1))

    # Burn the polygons into an array. See ALL_TOUCHED above for why edge pixels
    # are included. Either way each pixel ends up in exactly one zone.
    zones = rasterize(
        shapes,
        out_shape=shape,
        transform=transform,
        fill=NO_COUNTY,
        all_touched=ALL_TOUCHED,
        dtype="int32",
    )

    return zones


def zonal_sum(raster_path, flat_zones, n_zones, logger):
    """Sum raster values per zone using np.bincount.

    Args:
        raster_path: path to one WorldPop raster.
        flat_zones: the zone grid from build_zone_grid, flattened with .ravel().
        n_zones: how many counties there are, 47. Zones run 1..n_zones.
        logger: logger from utils.get_logger.

    Returns:
        A float64 array of length n_zones. Position 0 is the total for zone 1,
        and so on, so it lines up with the county row order. Pixels outside every
        county are dropped rather than returned.
    """
    with rasterio.open(raster_path) as src:
        # masked=True keeps nodata out. Nodata here is -99999, so reading without
        # the mask would produce large negative county totals.
        masked = src.read(1, masked=True)

    # Log the sanity checks for this file, so anything odd is on record.
    validation.check_raster_values(masked, raster_path.name, logger)

    # Replace the masked cells with zero. They contribute nothing to a sum, and
    # bincount cannot work with a masked array directly.
    values = masked.filled(0).ravel()

    # weights makes bincount add up the population values rather than count
    # pixels. minlength keeps the output the same length even if a county
    # happens to have no pixels at all in this particular raster.
    sums = np.bincount(flat_zones, weights=values, minlength=n_zones + 1)

    # Drop position 0, the pixels belonging to no county.
    return sums[1:]


def aggregate_all(records, counties, flat_zones, logger):
    """Return a long dataframe of county by year by sex by age population.

    Args:
        records: list of usable file records, from data_access.download_all.
        counties: GeoDataFrame of the 47 counties, in the same row order that
            was used to build the zone grid.
        flat_zones: the flattened zone grid.
        logger: logger from utils.get_logger.

    Returns:
        DataFrame with one row per county, year, sex and age band, holding the
        columns county, year, sex, age, population and area_km2. Long rather
        than wide, so the indicators can be derived from it in one place.
    """
    county_names = list(counties["county"] if "county" in counties.columns
                        else counties["NAME_1"])
    n_zones = len(county_names)

    # County area is needed for population density later. It has to be measured
    # in a projected CRS, since areas computed in degrees are meaningless.
    areas = counties.to_crs(config.EQUAL_AREA_CRS).geometry.area / 1_000_000
    area_by_county = dict(zip(county_names, areas))

    logger.info(
        "Aggregating %d rasters over %d counties", len(records), n_zones
    )

    rows = []
    for position, record in enumerate(records, start=1):
        totals = zonal_sum(record["path"], flat_zones, n_zones, logger)

        # One row per county for this raster. The raster is one year, one sex and
        # one age band, so those three values are the same down the whole block.
        for name, total in zip(county_names, totals):
            rows.append({
                "county": name,
                "year": record["year"],
                "sex": record["sex"],
                "age": record["age"],
                "population": total,
                "area_km2": area_by_county[name],
            })

        # 200 rasters takes a while, so say where we are every 20 files.
        if position % 20 == 0:
            logger.info("  aggregated %d of %d rasters", position, len(records))

    long_df = pd.DataFrame(rows)
    logger.info(
        "Long table built: %d rows, %d counties, %d years",
        len(long_df), long_df["county"].nunique(), long_df["year"].nunique(),
    )

    return long_df


def derive_indicators(long_df):
    """Pivot to the final county by year table with all required indicators.

    Note on the dependency ratio: this follows the definition used in this
    project, (under 5 + 65 and over) / working age. That deliberately leaves out
    ages 5 to 14, codes 05 and 10, which the standard demographic ratio would
    count as young dependents. The columns for those ages are reported
    separately as population_5_14 so the choice is visible rather than hidden.

    Args:
        long_df: the long table from aggregate_all.

    Returns:
        DataFrame with one row per county and year, holding total population,
        the sex split, the age band totals, and the derived ratios. Sorted by
        county then year.
    """
    # Start with the total for each county and year, summing over sex and age.
    table = (
        long_df.groupby(["county", "year"], as_index=False)
        .agg(total_population=("population", "sum"), area_km2=("area_km2", "first"))
    )

    # The sex split. Totals are derived here as female plus male, which is why
    # the "t" rasters were never downloaded.
    by_sex = long_df.pivot_table(
        index=["county", "year"], columns="sex", values="population", aggfunc="sum"
    ).reset_index()
    by_sex = by_sex.rename(columns={"f": "female", "m": "male"})
    table = table.merge(by_sex, on=["county", "year"], how="left")

    # Now the age bands. Each is a sum over a list of age codes from config.
    age_bands = {
        # Codes 00 and 01, that is under 1 plus ages 1 to 4.
        "children_under_5": config.CHILDREN_U5,
        # Codes 15 through 60, that is the 15-19 band through the 60-64 band.
        "working_age": config.WORKING_AGE,
        # Codes 65 through 90, that is 65-69 and every band above it.
        "elderly_65plus": config.ELDERLY_65P,
        # The leftover codes, ages 5 to 14. Not part of any requested indicator,
        # but reported so every person in the total sits in exactly one band and
        # the columns can be checked against total_population.
        "population_5_14": ["05", "10"],
    }

    for column_name, codes in age_bands.items():
        band = long_df[long_df["age"].isin(codes)]
        band_total = (
            band.groupby(["county", "year"], as_index=False)["population"]
            .sum()
            .rename(columns={"population": column_name})
        )
        table = table.merge(band_total, on=["county", "year"], how="left")

    # ---- derived ratios ----

    # All of these are divisions, so every one guards against a zero
    # denominator. A county with no working age population would otherwise give
    # an infinity that then spreads through the dashboard.
    working = table["working_age"]
    total = table["total_population"]

    # Total dependency ratio: dependents per hundred working age people. Note
    # this uses under 5 plus 65 and over, as set out above, not 0 to 14.
    table["dependency_ratio"] = np.where(
        working > 0,
        (table["children_under_5"] + table["elderly_65plus"]) / working * 100,
        np.nan,
    )

    # The same ratio split into its two halves, so it is clear whether a county
    # is carrying children or older people.
    table["child_dependency_ratio"] = np.where(
        working > 0, table["children_under_5"] / working * 100, np.nan
    )
    table["elderly_dependency_ratio"] = np.where(
        working > 0, table["elderly_65plus"] / working * 100, np.nan
    )

    # Sex ratio, males per hundred females.
    table["sex_ratio"] = np.where(
        table["female"] > 0, table["male"] / table["female"] * 100, np.nan
    )

    # Shares of the total population, which are what the dashboard maps. Named
    # pct_ to match the column names the required output CSV asks for.
    table["pct_children"] = np.where(
        total > 0, table["children_under_5"] / total * 100, np.nan
    )
    table["pct_elderly"] = np.where(
        total > 0, table["elderly_65plus"] / total * 100, np.nan
    )

    # People per square kilometre. Not on the required list, but the brief asks
    # for choropleth maps and density is the usual thing to map.
    table["population_density"] = np.where(
        table["area_km2"] > 0, total / table["area_km2"], np.nan
    )

    # ---- rounding ----
    #
    # Everything above is computed at full precision, and only the final table
    # is rounded. Rounding first would push error into the ratios.
    #
    # Population counts go to whole people: a raster pixel holding 0.37 of a
    # person is a modelled estimate, so reporting fractions of a person down to
    # ten decimal places implies a precision the data does not have. Ratios and
    # percentages keep two decimals, which is enough to rank counties.
    people_columns = [
        "total_population", "female", "male", "children_under_5",
        "working_age", "elderly_65plus", "population_5_14",
    ]
    ratio_columns = [
        "dependency_ratio", "child_dependency_ratio", "elderly_dependency_ratio",
        "sex_ratio", "pct_children", "pct_elderly", "population_density",
        "area_km2",
    ]

    for column in people_columns:
        table[column] = table[column].round(0)
    for column in ratio_columns:
        table[column] = table[column].round(2)

    return table.sort_values(["county", "year"]).reset_index(drop=True)
