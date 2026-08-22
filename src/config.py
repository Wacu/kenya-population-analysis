"""Central configuration for the Kenya population pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
BOUNDARY_DIR = ROOT / "data" / "boundaries"
OUTPUT_DIR = ROOT / "outputs"
FIGURE_DIR = OUTPUT_DIR / "figures"
LOG_DIR = ROOT / "logs"

COUNTRY = "KEN"
YEARS = [2021, 2022, 2023, 2024, 2025]
SEXES = ["f", "m"]           # "t" is derived as f + m, so it is not downloaded
AGE_CODES = ["00", "01"] + [f"{a:02d}" for a in range(5, 95, 5)]

WORLDPOP_BASE = (
    "https://data.worldpop.org/GIS/AgeSex_structures/Global_2015_2030/"
    "R2024B/{year}/KEN/v1/1km_ua/constrained"
)
WORLDPOP_FILE = "ken_{sex}_{age}_{year}_CN_1km_R2024B_UA_v1.tif"

GADM_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_KEN_2.json.zip"

# Age code groupings. WorldPop codes 00 as 0-12 months and 01 as 1-4 years,
# so children under 5 is the sum of both.
CHILDREN_U5 = ["00", "01"]
WORKING_AGE = [f"{a:02d}" for a in range(15, 65, 5)]
ELDERLY_65P = [f"{a:02d}" for a in range(65, 95, 5)]

EQUAL_AREA_CRS = "EPSG:21037"   # Arc 1960 / UTM 37S, for county area in km2
