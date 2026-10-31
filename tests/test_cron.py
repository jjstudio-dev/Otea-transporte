import pytest

from dash_core.cron import parse_cron


def test_every_10_minutes():
    assert parse_cron("*/10 * * * *") == {"minute": {0, 10, 20, 30, 40, 50}}


def test_lists_ranges_and_steps():
    assert parse_cron("5 0-12/6 1,15 * *") == {"minute": {5}, "hour": {0, 6, 12}, "day": {1, 15}}


def test_weekday_converted_to_monday_zero():
    # cron: 0 y 7 = domingo, 1 = lunes  ->  arq: 6 = domingo, 0 = lunes
    assert parse_cron("0 3 * * 0")["weekday"] == {6}
    assert parse_cron("0 3 * * 7")["weekday"] == {6}
    assert parse_cron("0 3 * * 1-5")["weekday"] == {0, 1, 2, 3, 4}


@pytest.mark.parametrize("expr", ["* * * *", "61 * * * *", "*/0 * * * *", "5-1 * * * *"])
def test_invalid(expr):
    with pytest.raises(ValueError):
        parse_cron(expr)
