"""Tests for the derived demographic indicators.

Two kinds of test here. The first set builds a tiny table by hand with round
numbers, so the arithmetic of each indicator can be checked against a figure
worked out on paper. The second set runs against the real county output, to
confirm the identities still hold on 47 counties of actual data.
"""
import numpy as np
import pandas as pd
import pytest

from src import aggregation, config

INDICATOR_FILE = config.PROCESSED_DIR / "county_indicators.csv"

needs_output = pytest.mark.skipif(
    not INDICATOR_FILE.exists(),
    reason="county_indicators.csv not built yet, run the pipeline first",
)


def make_long_df(per_age_female, per_age_male, county="Testland", area_km2=100.0):
    """Build a long table where every age band holds the same figure.

    Using one number per sex for every age code keeps the expected totals easy
    to work out by hand: a band of N age codes simply holds N times the number.

    Args:
        per_age_female: female population placed in every single age code.
        per_age_male: male population placed in every single age code.
        county: county name to use.
        area_km2: area, used only by population density.

    Returns:
        DataFrame in the same shape aggregate_all produces.
    """
    rows = []
    for age in config.AGE_CODES:
        for sex, value in [("f", per_age_female), ("m", per_age_male)]:
            rows.append({
                "county": county,
                "year": 2025,
                "sex": sex,
                "age": age,
                "population": float(value),
                "area_km2": area_km2,
            })
    return pd.DataFrame(rows)


@pytest.fixture
def simple_table():
    """One county with 100 people of each sex in every age code.

    That gives, per band: under 5 has 2 codes so 400 people, working age has 10
    codes so 2000, elderly has 6 codes so 1200, ages 5 to 14 has 2 codes so 400.
    Total is 20 codes times 200, which is 4000.
    """
    return aggregation.derive_indicators(make_long_df(100, 100)).iloc[0]


# ==================== the age bands themselves ====================

def test_age_bands_hold_what_we_expect(simple_table):
    """Each band sums the right number of age codes, with 100 per sex per code."""
    assert simple_table["children_under_5"] == 400      # codes 00, 01
    assert simple_table["working_age"] == 2000          # codes 15..60, ten bands
    assert simple_table["elderly_65plus"] == 1200       # codes 65..90, six bands
    assert simple_table["population_5_14"] == 400       # codes 05, 10
    assert simple_table["total_population"] == 4000     # all twenty codes


def test_children_under_5_includes_infants():
    """Under fives must be codes 00 and 01 together, not just one of them.

    WorldPop splits the under fives into the first year of life and ages one to
    four. Taking a single code would miss every infant, so this pins the sum.
    """
    # Put people only in code 00, the infants, and nowhere else.
    rows = []
    for age in config.AGE_CODES:
        for sex in config.SEXES:
            rows.append({
                "county": "Testland", "year": 2025, "sex": sex, "age": age,
                "population": 50.0 if age == "00" else 0.0, "area_km2": 100.0,
            })
    result = aggregation.derive_indicators(pd.DataFrame(rows)).iloc[0]

    # 50 female plus 50 male infants, and they must land in the under 5 band.
    assert result["children_under_5"] == 100
    assert result["total_population"] == 100


# ==================== the required ratios ====================

def test_dependency_ratio_maths(simple_table):
    """Dependency ratio is (under 5 + 65 plus) / working age, as a percentage."""
    # (400 + 1200) / 2000 * 100 = 80
    assert simple_table["dependency_ratio"] == pytest.approx(80.0)


def test_child_and_elderly_dependency_split(simple_table):
    """The two halves are each measured against working age, and sum to the whole."""
    # 400 / 2000 * 100 = 20, and 1200 / 2000 * 100 = 60
    assert simple_table["child_dependency_ratio"] == pytest.approx(20.0)
    assert simple_table["elderly_dependency_ratio"] == pytest.approx(60.0)
    assert (
        simple_table["child_dependency_ratio"]
        + simple_table["elderly_dependency_ratio"]
        == pytest.approx(simple_table["dependency_ratio"])
    )


def test_dependency_ratio_excludes_ages_5_to_14(simple_table):
    """Ages 5 to 14 are deliberately left out of the dependency numerator.

    This project defines dependency as under 5 plus 65 and over, so the 400
    people in codes 05 and 10 must not appear in the ratio. If someone later
    switches to the standard 0 to 14 definition, this test is what will catch it.
    """
    numerator = (
        simple_table["dependency_ratio"] / 100 * simple_table["working_age"]
    )
    assert numerator == pytest.approx(1600)          # 400 + 1200, not 2000
    assert simple_table["population_5_14"] == 400    # present, just not counted


def test_sex_ratio_is_males_per_hundred_females():
    """Sex ratio is male / female * 100, so more men gives a figure above 100."""
    # 150 men and 100 women in every age code.
    result = aggregation.derive_indicators(make_long_df(100, 150)).iloc[0]

    assert result["male"] == 3000        # 150 x 20 age codes
    assert result["female"] == 2000      # 100 x 20 age codes
    assert result["sex_ratio"] == pytest.approx(150.0)


def test_proportions_are_shares_of_total(simple_table):
    """Proportions are each band over the total population, as a percentage."""
    # 400 / 4000 * 100 = 10, and 1200 / 4000 * 100 = 30
    assert simple_table["pct_children"] == pytest.approx(10.0)
    assert simple_table["pct_elderly"] == pytest.approx(30.0)


def test_population_density_uses_area(simple_table):
    """Density is people per square kilometre, from the projected area."""
    # 4000 people over 100 km2
    assert simple_table["population_density"] == pytest.approx(40.0)


# ==================== division guards ====================

def test_zero_working_age_gives_nan_not_infinity():
    """A county with no working age people must not produce an infinity.

    An infinity would flow into the dashboard and break its colour scales, so
    the ratios are set to NaN instead.
    """
    rows = []
    for age in config.AGE_CODES:
        for sex in config.SEXES:
            # People in the child and elderly bands only, nobody of working age.
            in_working_age = age in config.WORKING_AGE
            rows.append({
                "county": "Testland", "year": 2025, "sex": sex, "age": age,
                "population": 0.0 if in_working_age else 10.0, "area_km2": 100.0,
            })
    result = aggregation.derive_indicators(pd.DataFrame(rows)).iloc[0]

    assert result["working_age"] == 0
    assert np.isnan(result["dependency_ratio"])
    assert np.isnan(result["child_dependency_ratio"])
    assert np.isnan(result["elderly_dependency_ratio"])


def test_empty_county_gives_nan_not_infinity():
    """A county with nobody at all must not divide by zero either."""
    result = aggregation.derive_indicators(make_long_df(0, 0)).iloc[0]

    assert result["total_population"] == 0
    assert np.isnan(result["sex_ratio"])
    assert np.isnan(result["pct_children"])
    assert np.isnan(result["pct_elderly"])


# ==================== identities on the real output ====================

@needs_output
def test_county_totals_match_sum_of_age_bands():
    """Total population must equal the sum of all 20 age bands across both sexes.

    Checked on the real output. The four band columns between them cover every
    one of the 20 age codes, so they must add back up to the total.
    """
    table = pd.read_csv(INDICATOR_FILE)
    bands = table[
        ["children_under_5", "population_5_14", "working_age", "elderly_65plus"]
    ].sum(axis=1)

    # The output is rounded to whole people, and each column is rounded on its
    # own, so four bands can each move by up to half a person. Allow two people
    # of slack rather than demanding exactness the rounding cannot give.
    assert np.allclose(table["total_population"], bands, atol=2)


@needs_output
def test_real_totals_match_sex_split():
    """Total must also equal female plus male, since totals are derived that way."""
    table = pd.read_csv(INDICATOR_FILE)
    # Two columns rounded independently, so allow one person of slack.
    assert np.allclose(
        table["total_population"], table["female"] + table["male"], atol=1
    )


@needs_output
def test_real_output_shape_and_completeness():
    """47 counties across 5 years, with no gaps and no nulls."""
    table = pd.read_csv(INDICATOR_FILE)

    assert table["county"].nunique() == 47
    assert sorted(table["year"].unique()) == config.YEARS
    assert len(table) == 47 * len(config.YEARS)
    assert not table.isna().any().any(), "the real output should have no nulls"


@needs_output
def test_real_indicators_are_in_plausible_ranges():
    """Sanity bounds on the real figures, to catch a units or scaling mistake."""
    table = pd.read_csv(INDICATOR_FILE)

    # Nobody negative, anywhere.
    assert (table["total_population"] >= 0).all()

    # Percentages that are shares of a total cannot exceed 100.
    assert table["pct_children"].between(0, 100).all()
    assert table["pct_elderly"].between(0, 100).all()

    # Kenya's national total should sit in the tens of millions each year.
    by_year = table.groupby("year")["total_population"].sum()
    assert by_year.between(40_000_000, 70_000_000).all()

    # Population should grow year on year at the national level.
    assert by_year.is_monotonic_increasing
