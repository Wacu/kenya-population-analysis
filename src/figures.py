"""The three required figures, written to outputs/figures as PNG files.

Kept separate from the aggregation so the numbers can be produced without
needing a plotting library, and so a figure can be redrawn without re-reading
200 rasters.
"""
import matplotlib
# Use a non interactive backend. The pipeline runs from a terminal with no
# window to draw into, and this must be set before pyplot is imported.
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import LogNorm

from src import config

# The age and sex group shown on the raster map. Female children under five,
# which is codes 00 and 01 added together. Chosen because under five girls are
# the group most programmes target, and it ties the map to the child indicators
# in the output table.
MAP_YEAR = 2025
MAP_SEX = "f"
MAP_AGE_CODES = config.CHILDREN_U5
MAP_LABEL = "Female children under 5"

# Figures are saved at this resolution. Large enough to read, small enough to
# commit.
DPI = 150


def _save(figure, name, logger):
    """Write one figure to outputs/figures and close it.

    Args:
        figure: the matplotlib figure to save.
        name: file name, including the .png extension.
        logger: logger from utils.get_logger.

    Returns:
        Path to the saved file.
    """
    config.FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    path = config.FIGURE_DIR / name

    figure.savefig(path, dpi=DPI, bbox_inches="tight")
    plt.close(figure)

    logger.info("Wrote figure %s", path)
    return path


def raster_map(counties, logger):
    """Map one age and sex group at the raster level, with county outlines.

    This is drawn from the rasters directly rather than from county totals, so
    it shows where people actually are inside each county. That is the whole
    point of using gridded population data.

    Args:
        counties: GeoDataFrame of the 47 counties, used for the outlines.
        logger: logger from utils.get_logger.

    Returns:
        Path to the saved PNG.
    """
    # Add the age codes together to get the whole under five band for one sex.
    total = None
    extent = None
    for age in MAP_AGE_CODES:
        name = config.WORLDPOP_FILE.format(sex=MAP_SEX, age=age, year=MAP_YEAR)
        path = config.RAW_DIR / str(MAP_YEAR) / name

        with rasterio.open(path) as src:
            band = src.read(1, masked=True).filled(0)
            # left, right, bottom, top, which is what imshow wants.
            extent = (src.bounds.left, src.bounds.right,
                      src.bounds.bottom, src.bounds.top)

        total = band if total is None else total + band

    logger.info(
        "Raster map: %s in %d, %d age codes, %.0f people",
        MAP_LABEL, MAP_YEAR, len(MAP_AGE_CODES), total.sum(),
    )

    figure, axis = plt.subplots(figsize=(9, 10))

    # Population is extremely skewed: most pixels hold a handful of people and a
    # few Nairobi pixels hold hundreds. On a linear scale the whole country looks
    # empty, so a log scale is used. Zero cannot be shown on a log scale, so the
    # zeros are masked out and left as background instead.
    shown = np.ma.masked_where(total <= 0, total)

    image = axis.imshow(
        shown,
        extent=extent,
        cmap="magma",
        norm=LogNorm(vmin=max(shown.min(), 0.1), vmax=shown.max()),
        interpolation="nearest",
    )

    # County outlines on top, so the raster detail can be placed geographically.
    counties.boundary.plot(ax=axis, edgecolor="white", linewidth=0.4, alpha=0.7)

    axis.set_title(
        f"{MAP_LABEL}, {MAP_YEAR}\n1 km grid, WorldPop constrained UN adjusted",
        fontsize=12,
    )
    axis.set_xlabel("Longitude")
    axis.set_ylabel("Latitude")

    bar = figure.colorbar(image, ax=axis, shrink=0.6)
    bar.set_label("People per 1 km pixel (log scale)")

    return _save(figure, "raster_map_children_under_5_2025.png", logger)


def national_timeseries(table, logger):
    """Plot total population for the whole country, 2021 to 2025.

    Args:
        table: the county by year indicator table from derive_indicators.
        logger: logger from utils.get_logger.

    Returns:
        Path to the saved PNG.
    """
    # Sum the counties to get a national figure for each year.
    by_year = table.groupby("year")["total_population"].sum()
    logger.info(
        "Timeseries: %s to %s, %.0f to %.0f people",
        by_year.index.min(), by_year.index.max(), by_year.iloc[0], by_year.iloc[-1],
    )

    figure, axis = plt.subplots(figsize=(9, 5))

    axis.plot(by_year.index, by_year.values / 1_000_000,
              marker="o", linewidth=2, color="#1f6f8b")

    # Label each point, since there are only five and the exact figures matter
    # more than the shape of the line.
    for year, value in by_year.items():
        axis.annotate(
            f"{value/1_000_000:.1f}M",
            (year, value / 1_000_000),
            textcoords="offset points", xytext=(0, 9), ha="center", fontsize=9,
        )

    axis.set_title("Kenya total population, 2021 to 2025", fontsize=12)
    axis.set_xlabel("Year")
    axis.set_ylabel("Population (millions)")
    axis.set_xticks(list(by_year.index))
    axis.grid(alpha=0.3)

    # Start the y axis a little below the first value rather than at zero, so the
    # year on year change is visible instead of being a flat line near the top.
    axis.set_ylim(by_year.min() / 1_000_000 - 2, by_year.max() / 1_000_000 + 2)

    return _save(figure, "national_population_2021_2025.png", logger)


def children_vs_area(table, logger, year=2025):
    """Scatter children under 5 against county area.

    County area comes from the GADM geometry, measured in a projected CRS so the
    figures are in real square kilometres rather than square degrees.

    Args:
        table: the county by year indicator table, which carries area_km2.
        logger: logger from utils.get_logger.
        year: which year to plot.

    Returns:
        Path to the saved PNG.
    """
    one_year = table[table["year"] == year]

    # Measure the relationship rather than asserting it in the title. Both
    # quantities are heavily skewed, so the correlation is taken on the logs,
    # which is also what the log scaled axes below show.
    correlation = np.corrcoef(
        np.log(one_year["area_km2"]), np.log(one_year["children_under_5"])
    )[0, 1]

    logger.info(
        "Scatter: %d counties, area %.0f to %.0f km2, log-log correlation %.3f",
        len(one_year), one_year["area_km2"].min(), one_year["area_km2"].max(),
        correlation,
    )

    figure, axis = plt.subplots(figsize=(9, 6))

    axis.scatter(
        one_year["area_km2"], one_year["children_under_5"],
        s=40, alpha=0.75, color="#c1462f", edgecolor="white", linewidth=0.5,
    )

    # Name the counties that sit at the extremes, which are the ones worth
    # reading off the chart. Labelling all 47 would be unreadable.
    notable = set(one_year.nlargest(4, "children_under_5")["county"]) | \
              set(one_year.nlargest(3, "area_km2")["county"])
    for _, row in one_year.iterrows():
        if row["county"] in notable:
            axis.annotate(
                row["county"], (row["area_km2"], row["children_under_5"]),
                textcoords="offset points", xytext=(6, 3), fontsize=8,
            )

    # Both quantities span several orders of magnitude, from Mombasa at a couple
    # of hundred square kilometres to Turkana at tens of thousands, so log axes
    # keep the small counties from being squashed into the corner.
    axis.set_xscale("log")
    axis.set_yscale("log")

    axis.set_title(
        f"Children under 5 against county area, {year}\n"
        f"Barely related: log-log correlation {correlation:+.2f}. "
        "A big county is not a populous one.",
        fontsize=12,
    )
    axis.set_xlabel("County area (km², log scale)")
    axis.set_ylabel("Children under 5 (log scale)")
    axis.grid(alpha=0.3, which="both")

    return _save(figure, f"children_under_5_vs_area_{year}.png", logger)


def make_all(table, counties, logger):
    """Draw all three required figures.

    Args:
        table: the county by year indicator table from derive_indicators.
        counties: GeoDataFrame of the 47 counties.
        logger: logger from utils.get_logger.

    Returns:
        List of paths to the saved PNGs.
    """
    logger.info("Drawing figures into %s", config.FIGURE_DIR)
    return [
        raster_map(counties, logger),
        national_timeseries(table, logger),
        children_vs_area(table, logger),
    ]
