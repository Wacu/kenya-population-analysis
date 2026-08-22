"""Programmatic download and caching of WorldPop rasters and GADM boundaries."""


def build_file_index(years, sexes, age_codes):
    """Construct the expected list of (year, sex, age, url, local_path) records."""
    raise NotImplementedError


def check_availability(index, logger):
    """HEAD each URL, return present and missing records, log the missing ones."""
    raise NotImplementedError


def download_all(records, logger, max_workers=8):
    """Download in parallel, skipping any file already cached on disk."""
    raise NotImplementedError


def fetch_boundaries(logger):
    """Download and unzip the GADM level 2 GeoJSON if not already cached."""
    raise NotImplementedError
