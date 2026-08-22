"""Tests for the derived demographic indicators."""
import pytest


@pytest.mark.skip(reason="enable once derive_indicators is implemented")
def test_dependency_ratio_maths():
    """Dependency ratio is (under 5 + 65 plus) / working age, as a percentage."""
    raise NotImplementedError


@pytest.mark.skip(reason="enable once derive_indicators is implemented")
def test_sex_ratio_is_males_per_hundred_females():
    raise NotImplementedError


@pytest.mark.skip(reason="enable once derive_indicators is implemented")
def test_county_totals_match_sum_of_age_bands():
    """Total population must equal the sum of all 20 age bands across both sexes."""
    raise NotImplementedError
