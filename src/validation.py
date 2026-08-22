"""File, spatial and data quality validation checks."""


def validate_age_sex_coverage(records, logger):
    """Verify both sexes exist for every age group in every year."""
    raise NotImplementedError


def validate_crs(gdf, raster_path, logger):
    """Confirm boundaries and rasters share EPSG:4326, align them if not."""
    raise NotImplementedError


def validate_counties(gdf, logger, expected=47):
    """Confirm all 47 counties are present and names are clean."""
    raise NotImplementedError


def check_raster_values(array, label, logger):
    """Log negative values, all-zero rasters and implausible maxima."""
    raise NotImplementedError
