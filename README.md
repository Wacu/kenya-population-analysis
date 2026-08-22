# Kenya Population Analysis
## Project description

This project processes WorldPop gridded population rasters into a county
level dataset for Kenya and provides a dashboard for exploring it.

The pipeline downloads age and sex structured population estimates for 2021
to 2025, validates them, aggregates them from 1km grid cells to the 47
counties, and calculates demographic indicators used in health planning. No
file is downloaded or edited by hand. Running one command reproduces the
full output.

Outputs:

- `data/processed/kenya_population_by_county.csv`, one row per county per
  year with population counts, dependency ratios and age structure shares
- `data/processed/kenya_population_age_sex.csv`, the same data broken down
  by five year age band and sex, used by the age pyramid in the dashboard
- `data/processed/kenya_counties.geojson`, the 47 county boundaries used in
  the aggregation, saved so the map and the numbers stay consistent
- `logs/validation_log.txt`, a record of the checks run and the decisions
  taken about the data
- A Streamlit dashboard

## Public health context

Age structure determines what a health system has to provide, and Kenya's
counties vary enough that a national average is not much use for planning.

Children under five drive demand for routine immunisation, growth
monitoring, nutrition programmes and paediatric care. A county with a high
share of under fives needs a different service mix and different staffing
from one with a low share.

The population aged 65 and over drives demand for chronic disease
management, particularly hypertension and diabetes, and for services that
most primary facilities in Kenya were not originally set up to deliver.
This group is small nationally but growing, and it is concentrated in some
counties more than others.

The dependency ratio compares the dependent age groups to the working age
population that supports them through the tax base and household income. A
high ratio means more people needing care relative to the number funding
it, so it is a health financing issue as well as a clinical one. The child
and elderly components are reported separately because they call for
different interventions, and a combined figure can look similar in two
counties that need very different things.

The dashboard allows a planner to move from the national picture to a
single county and see which of these pressures applies there.

## Setup

Requires Python 3.10 or later.

```bash
git clone https://github.com/Wacu/kenya-population-analysis.git
cd kenya-population-analysis

python -m venv myenv
myenv\Scripts\activate          # Windows
source myenv/bin/activate       # macOS or Linux

pip install -r requirements.txt
```

Geopandas and rasterio depend on GDAL. On Windows the pip wheels include
it and the above should work. If the install fails, conda handles the
binary dependencies more reliably:

```bash
conda create -n kenya-pop python=3.11 geopandas rasterio -c conda-forge
conda activate kenya-pop
pip install -r requirements.txt
```

No API keys or accounts are required. Both data sources are open.

## Usage

Run the pipeline:

```bash
python -m src.pipeline
```

This downloads the boundaries and 200 WorldPop rasters, validates them,
aggregates to counties and writes the results to `data/processed/`. The
download is about 320MB and takes roughly 20 minutes. Rasters are cached in
`data/raw/`, so later runs reuse them and complete in [X] minutes.

Options:

```bash
python -m src.pipeline --years 2025        # single year, for a quick check
python -m src.pipeline --skip-check        # skip the availability pass when
                                           # rasters are already cached
```

Launch the dashboard:

```bash
streamlit run dashboard/app.py
```

It opens at `http://localhost:8501` and reads the processed CSVs, so the
pipeline needs to have run at least once. The processed outputs are
committed to this repository, so the dashboard will run on a fresh clone
without waiting for the download.

Run the tests:

```bash
pytest -q
```

These cover the age band definitions and the boundary validation logic. The
age band grouping is easy to get wrong and an error there would carry
through into every indicator, so it is worth testing directly.

## Data sources

Population estimates come from WorldPop, Global 2015-2030 release R2024B, at 1km resolution, UN adjusted and constrained, downloaded per year from `data.worldpop.org/GIS/AgeSex_structures/Global_2015_2030/R2024B/{year}/KEN/v1/1km_ua/constrained/` using the pattern `ken_{sex}_{age}_{year}_CN_1km_R2024B_UA_v1.tif`, with sex codes `f` and `m` and twenty age bands (`00`, `01`, then five year bands to `90`), giving 200 files across 2021 to 2025. WorldPop does not support directory listing, so the pipeline builds these paths from the documented naming convention and confirms each with a HEAD request before downloading, logging anything missing rather than failing. R2024B is a beta release and WorldPop note it may change. Administrative boundaries are GADM 4.1 Kenya level 2, downloaded and unzipped by the pipeline from `geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_KEN_2.json.zip`. Both sources are in WGS 84 (EPSG:4326), which the pipeline verifies rather than assumes, and county areas are computed after reprojecting to Arc 1960 / UTM 37S (EPSG:21037) since area measured in degrees is not meaningful. WorldPop data is licensed CC BY 4.0: Bondarenko M. et al. (2025), Constrained estimates of 2015-2030 total number of people per grid square broken down by gender and age groupings, R2024B version v1, WorldPop, University of Southampton, DOI 10.5258/SOTON/WP00805. GADM is free for non-commercial use.
## Assumptions and decisions

The GADM level 2 file is described as counties in the brief, but it
actually contains 300 constituencies, and the NAME_2 field holds
numeric codes rather than names. Counties sit in NAME_1. I decided to
dissolve the level 2 units up to level 1 to get the 47 counties the
output asks for.

The brief says unconstrained in the text but points at the
constrained folder in the path. I used constrained, since the path is
specific. Note that ua in the folder name means UN adjusted, not
unconstrained, which is probably where the confusion comes from.

WorldPop splits the under fives into two bands, 00 for the first year
of life and 01 for ages one to four. Children under five is the sum
of both. Taking a single band would miss every infant.

I only downloaded the male and female rasters. The t files were
the two added together, so I derive totals instead of downloading
another 100 files  therefore saving on memory storage


## Validation and known issues
