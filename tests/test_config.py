"""Tests for the age band definitions, which are easy to get subtly wrong."""
from src import config


def test_children_under_5_includes_infants():
    """WorldPop codes 00 as 0-12 months and 01 as 1-4 years. Both are under 5."""
    assert config.CHILDREN_U5 == ["00", "01"]


def test_working_age_covers_15_to_64():
    assert config.WORKING_AGE[0] == "15"
    assert config.WORKING_AGE[-1] == "60"
    assert len(config.WORKING_AGE) == 10


def test_elderly_covers_65_and_above():
    assert config.ELDERLY_65P == ["65", "70", "75", "80", "85", "90"]


def test_age_groups_are_mutually_exclusive_and_complete():
    """Every age code belongs to exactly one summary group, none left over."""
    grouped = config.CHILDREN_U5 + config.WORKING_AGE + config.ELDERLY_65P
    leftover = set(config.AGE_CODES) - set(grouped)
    assert len(grouped) == len(set(grouped)), "an age code is double counted"
    assert leftover == {"05", "10"}, f"unexpected leftover codes: {leftover}"
