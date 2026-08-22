"""Programmatic download and caching of WorldPop rasters and GADM boundaries."""
import zipfile
from concurrent.futures import ThreadPoolExecutor

import requests
from tqdm import tqdm

from src import config
from src.utils import human_size

# Settings used by the download functions below.
HEADERS = {"User-Agent": "kenya-population-analysis/1.0"}
TIMEOUT = 60                    # seconds to wait for the server to respond
MAX_TRIES = 3                   # WorldPop sometimes drops a connection part way
CHUNK_SIZE = 1024 * 1024        # write the file 1 MB at a time, not all at once
WORKERS = 8                     # how many files to fetch at the same time


def build_file_index(years, sexes, age_codes):
    """Construct the expected list of (year, sex, age, url, local_path) records."""

    records = []

    # Three nested loops give every combination we expect WorldPop to publish.
    # 5 years x 2 sexes x 20 age codes = 200 rasters.
    for year in years:
        # The folder part of the URL changes with the year, the file name repeats.
        folder = config.WORLDPOP_BASE.format(year=year)

        for sex in sexes:
            for age in age_codes:
                file_name = config.WORLDPOP_FILE.format(sex=sex, age=age, year=year)

                records.append({
                    "year": year,
                    "sex": sex,
                    "age": age,
                    "url": folder + "/" + file_name,
                    # Rasters are kept in one folder per year to stop data/raw
                    # from becoming a flat pile of 200 files.
                    "path": config.RAW_DIR / str(year) / file_name,
                })

    # The loops above build the list in year, sex, age order already, so every
    # run produces the same order and the logs can be compared between runs.
    return records


def check_url(record):
    """Ask the server about one file without downloading it. Used by the checker."""

    try:
        # HEAD returns the headers only, so this is fast even for a large raster.
        response = requests.head(
            record["url"], headers=HEADERS, timeout=TIMEOUT, allow_redirects=True
        )
    except requests.RequestException as error:
        # No response at all, for example a timeout or no internet connection.
        record["status"] = str(error)
        record["available"] = False
        return record

    # Content-Length is the file size in bytes. The download step compares the
    # size of what it saved against this to spot a truncated file.
    size = response.headers.get("Content-Length")
    record["remote_size"] = int(size) if size else None

    record["status"] = f"HTTP {response.status_code}"
    record["available"] = response.status_code == 200
    return record


def check_availability(index, logger):
    """HEAD each URL, return present and missing records, log the missing ones."""

    logger.info("Checking availability of %d WorldPop files", len(index))

    # Check several files at once, otherwise 200 requests one after another is will be so sloow.
    # .map keeps the results in the same order as the input list.
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        checked = list(tqdm(
            pool.map(check_url, index),
            total=len(index),
            desc="checking",
            unit="file",
        ))

    # Split into two lists and write a line to the log for anything missing, so
    # there is a permanent record of which age or year was not available.
    present = []
    missing = []
    for record in checked:
        if record["available"]:
            present.append(record)
        else:
            missing.append(record)
            logger.warning(
                "MISSING year %s sex %s age %s -> %s",
                record["year"], record["sex"], record["age"], record["status"],
            )

    logger.info("%d of %d files available", len(present), len(index))
    if missing:
        logger.warning(
            "%d files unavailable, they are excluded from the aggregation", len(missing)
        )

    return present, missing


def download_one(record, logger):
    """Download a single raster. Returns 'cached', 'downloaded' or 'failed'."""

    path = record["path"]
    expected_size = record.get("remote_size")

    # Skip anything already on disk at the right size, so a re-run picks up where
    # the last one stopped instead of fetching all 321 MB again.
    if path.exists():
        if expected_size is None or path.stat().st_size == expected_size:
            return "cached"

    path.parent.mkdir(parents=True, exist_ok=True)

    # Write to a temporary .part file first and rename only when the file is
    # complete. If the run is interrupted, the half written file keeps the .part
    # name, so the next run does not mistake it for a finished download.
    part_path = path.with_suffix(path.suffix + ".part")

    for attempt in range(1, MAX_TRIES + 1):
        try:
            # stream=True means the file is written in chunks as it arrives,
            # rather than being held in memory in one piece.
            response = requests.get(
                record["url"], headers=HEADERS, timeout=TIMEOUT, stream=True
            )
            response.raise_for_status()

            with open(part_path, "wb") as out_file:
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    out_file.write(chunk)

            # A short file means the connection dropped mid transfer. Treat it as
            # a failed attempt rather than saving a raster with missing rows.
            actual_size = part_path.stat().st_size
            if expected_size is not None and actual_size != expected_size:
                raise IOError(f"got {actual_size} bytes, expected {expected_size}")

            # The download is complete, so give the file its real name.
            part_path.replace(path)
            return "downloaded"

        except (requests.RequestException, IOError) as error:
            # Clear the incomplete file so the next attempt starts clean.
            part_path.unlink(missing_ok=True)

            if attempt == MAX_TRIES:
                logger.error("FAILED %s after %d tries: %s", path.name, attempt, error)
                return "failed"

            logger.warning(
                "retry %d of %d for %s: %s", attempt, MAX_TRIES, path.name, error
            )


def download_all(records, logger, max_workers=WORKERS):
    """Download in parallel, skipping any file already cached on disk."""

    logger.info("Downloading %d files to %s", len(records), config.RAW_DIR)

    # Download several files at once. Each job returns one of three words, so the
    # results can simply be counted afterwards.
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        jobs = [pool.submit(download_one, record, logger) for record in records]
        outcomes = list(tqdm(
            (job.result() for job in jobs),
            total=len(jobs),
            desc="downloading",
            unit="file",
        ))

    # Report what happened, and total up what is now on disk.
    downloaded = outcomes.count("downloaded")
    cached = outcomes.count("cached")
    failed = outcomes.count("failed")

    size_on_disk = 0
    for record in records:
        if record["path"].exists():
            size_on_disk = size_on_disk + record["path"].stat().st_size

    logger.info(
        "Downloaded %d, already cached %d, failed %d. %s on disk.",
        downloaded, cached, failed, human_size(size_on_disk),
    )

    # Hand back only the files that are actually usable, plus the failures so the
    # pipeline can decide whether to carry on.
    good = []
    bad = []
    for record, outcome in zip(records, outcomes):
        if outcome == "failed":
            bad.append(record)
        else:
            good.append(record)

    if bad:
        logger.error("%d files could not be downloaded", len(bad))

    return good, bad


def fetch_boundaries(logger):
    """Download and unzip the GADM level 2 GeoJSON if not already cached."""

    config.BOUNDARY_DIR.mkdir(parents=True, exist_ok=True)
    geojson_path = config.BOUNDARY_DIR / "gadm41_KEN_2.json"

    # Nothing to do if a previous run already fetched it.
    if geojson_path.exists():
        logger.info("Boundaries already cached at %s", geojson_path)
        return geojson_path

    logger.info("Downloading boundaries from %s", config.GADM_URL)
    zip_path = config.BOUNDARY_DIR / "gadm41_KEN_2.json.zip"

    response = requests.get(
        config.GADM_URL, headers=HEADERS, timeout=TIMEOUT, stream=True
    )
    response.raise_for_status()

    with open(zip_path, "wb") as out_file:
        for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
            out_file.write(chunk)

    # Unzip, then delete the archive since only the GeoJSON inside is needed.
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(config.BOUNDARY_DIR)
    zip_path.unlink()

    # GADM has changed its file naming before. Stop with a clear message rather
    # than letting the pipeline run on with no boundaries.
    if not geojson_path.exists():
        found = [item.name for item in config.BOUNDARY_DIR.iterdir()]
        raise FileNotFoundError(
            f"expected {geojson_path.name} in the GADM archive, found {found}"
        )

    logger.info(
        "Boundaries ready at %s (%s)",
        geojson_path, human_size(geojson_path.stat().st_size),
    )
    return geojson_path
