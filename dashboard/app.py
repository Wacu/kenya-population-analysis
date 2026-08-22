"""Streamlit dashboard. Run with: streamlit run dashboard/app.py

Reads the CSV the pipeline produces, so run python src/pipeline.py first.
"""
import sys
from pathlib import Path

# streamlit run puts this file's own folder on the import path, not the project
# root, so "from src import ..." would fail. Add the root explicitly, which lets
# the app be started with a plain: streamlit run dashboard/app.py
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import geopandas as gpd
import pandas as pd
import plotly.express as px
import streamlit as st

from src import config
from src.pipeline import INDICATOR_FILE, PRIMARY_FILE

st.set_page_config(page_title="Kenya Population Explorer", layout="wide")

# The indicators offered in the dropdown. The key is the column name, the value
# is what the user sees and how it should be formatted.
INDICATORS = {
    "total_population": ("Total population", ",.0f"),
    "children_under_5": ("Children under 5", ",.0f"),
    "working_age": ("Working age (15-64)", ",.0f"),
    "elderly_65plus": ("Elderly (65+)", ",.0f"),
    "dependency_ratio": ("Dependency ratio", ".1f"),
    "child_dependency_ratio": ("Child dependency ratio", ".1f"),
    "elderly_dependency_ratio": ("Elderly dependency ratio", ".1f"),
    "sex_ratio": ("Sex ratio (males per 100 females)", ".1f"),
    "pct_children": ("Children under 5 (% of population)", ".1f"),
    "pct_elderly": ("Elderly (% of population)", ".1f"),
}


@st.cache_data
def load_table():
    """Load the county by year indicator table.

    Prefers the wider county_indicators.csv, which carries the sex split and
    density, and falls back to the primary deliverable if that has not been
    written. Cached so the file is read once per session rather than on every
    widget change.

    Returns:
        DataFrame of counties by year, or None if neither file exists.
    """
    for name in [INDICATOR_FILE, PRIMARY_FILE]:
        path = config.PROCESSED_DIR / name
        if path.exists():
            return pd.read_csv(path)
    return None


@st.cache_data
def load_geometry():
    """Load the county polygons for the choropleth.

    The GADM file is level 2, so it is dissolved up to the 47 counties the same
    way the pipeline does it. Geometry is simplified a little, since a browser
    does not need survey grade boundaries to draw a county map.

    Returns:
        GeoDataFrame with a county column, or None if the boundaries are absent.
    """
    path = config.BOUNDARY_DIR / "gadm41_KEN_2.json"
    if not path.exists():
        return None

    raw = gpd.read_file(path)
    counties = raw.dissolve(by="NAME_1", as_index=False)[["NAME_1", "geometry"]]
    counties = counties.rename(columns={"NAME_1": "county"})

    # Tolerance is in degrees, so 0.01 is roughly a kilometre. Plenty for a map
    # of the whole country, and it keeps the page responsive.
    counties["geometry"] = counties.geometry.simplify(0.01)
    return counties


# ==================== load, or explain why not ====================

table = load_table()

if table is None:
    st.error(
        "No data found. Run `python src/pipeline.py` first to build "
        "data/processed/kenya_population_by_county.csv."
    )
    st.stop()

st.title("Kenya Population Explorer")
st.caption(
    "WorldPop 1 km constrained, UN adjusted, aggregated to the 47 GADM counties. "
    "Totals are female plus male; children under 5 combines age codes 00 and 01."
)

# ==================== controls ====================

years = sorted(table["year"].unique())

with st.sidebar:
    st.header("Controls")
    year = st.select_slider("Year", options=years, value=years[-1])
    indicator = st.selectbox(
        "Indicator",
        options=list(INDICATORS.keys()),
        format_func=lambda key: INDICATORS[key][0],
    )
    st.divider()
    st.caption(
        "Dependency ratio here is (under 5 + 65 and over) / working age, which "
        "leaves out ages 5 to 14. See the README for why."
    )

label, number_format = INDICATORS[indicator]
one_year = table[table["year"] == year]

# ==================== headline figures ====================

# Four national numbers for the chosen year, so the page opens with context
# before any chart is read.
column_1, column_2, column_3, column_4 = st.columns(4)
column_1.metric("Total population", f"{one_year['total_population'].sum():,.0f}")
column_2.metric("Children under 5", f"{one_year['children_under_5'].sum():,.0f}")
column_3.metric("Elderly 65+", f"{one_year['elderly_65plus'].sum():,.0f}")

# The national ratio has to be recomputed from the totals. Averaging the 47
# county ratios would weight Lamu the same as Nairobi and give the wrong answer.
national_dependency = (
    (one_year["children_under_5"].sum() + one_year["elderly_65plus"].sum())
    / one_year["working_age"].sum() * 100
)
column_4.metric("Dependency ratio", f"{national_dependency:.1f}")

# ==================== map and ranking ====================

map_column, rank_column = st.columns([3, 2])

with map_column:
    st.subheader(f"{label}, {year}")
    counties = load_geometry()

    if counties is None:
        st.warning(
            "Boundaries not found, so the map cannot be drawn. Run the pipeline "
            "to fetch them. The ranking and trends below still work."
        )
    else:
        merged = counties.merge(one_year, on="county", how="left")
        figure = px.choropleth(
            merged,
            geojson=merged.geometry.__geo_interface__,
            locations=merged.index,
            color=indicator,
            hover_name="county",
            color_continuous_scale="Viridis",
            labels={indicator: label},
        )
        # Zoom to Kenya rather than showing the whole globe.
        figure.update_geos(fitbounds="locations", visible=False)
        figure.update_layout(margin=dict(l=0, r=0, t=0, b=0), height=520)
        st.plotly_chart(figure, width='stretch')

with rank_column:
    st.subheader("Counties ranked")
    ranked = one_year.sort_values(indicator, ascending=False)

    figure = px.bar(
        ranked.head(15).sort_values(indicator),
        x=indicator, y="county", orientation="h",
        labels={indicator: label, "county": ""},
    )
    figure.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=520)
    st.plotly_chart(figure, width='stretch')

# ==================== trends over time ====================

st.subheader("Change over time, 2021 to 2025")
trend_column, county_column = st.columns([2, 1])

with county_column:
    # Default to the five largest, which is a more useful starting view than
    # either nothing or all 47 lines at once.
    default = list(
        one_year.nlargest(5, "total_population")["county"]
    )
    chosen = st.multiselect(
        "Counties to compare",
        options=sorted(table["county"].unique()),
        default=default,
    )

with trend_column:
    if chosen:
        subset = table[table["county"].isin(chosen)]
        figure = px.line(
            subset, x="year", y=indicator, color="county", markers=True,
            labels={indicator: label, "year": "Year", "county": ""},
        )
        figure.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=380)
        figure.update_xaxes(tickvals=years)
        st.plotly_chart(figure, width='stretch')
    else:
        st.info("Pick at least one county to see a trend.")

# ==================== the table itself ====================

with st.expander(f"Data for {year}"):
    st.dataframe(
        one_year.sort_values("county").style.format(
            {column: fmt for column, (_, fmt) in INDICATORS.items()
             if column in one_year.columns}
        ),
        width='stretch',
        hide_index=True,
    )
    st.download_button(
        "Download this year as CSV",
        data=one_year.to_csv(index=False).encode("utf-8"),
        file_name=f"kenya_population_{year}.csv",
        mime="text/csv",
    )
