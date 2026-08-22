"""Raster to county aggregation and derived demographic indicators."""


def build_zone_grid(counties, reference_raster):
    """Rasterise county polygons once onto the raster grid, return the zone array."""
    raise NotImplementedError


def zonal_sum(raster_path, flat_zones, n_zones, logger):
    """Sum raster values per zone using np.bincount."""
    raise NotImplementedError


def aggregate_all(records, counties, flat_zones, logger):
    """Return a long dataframe of county by year by sex by age population."""
    raise NotImplementedError


def derive_indicators(long_df):
    """Pivot to the final county by year table with all required indicators."""
    raise NotImplementedError
