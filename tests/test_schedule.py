from datetime import datetime, timedelta, timezone

from jobbot.schedule import is_due, next_run_at

MINSK = timezone(timedelta(hours=3))


class EdgeRng:
    """Always picks the low (or high) end of any random range."""

    def __init__(self, high=False):
        self.high = high

    def uniform(self, lo, hi):
        return hi if self.high else lo


def at(day, hour, minute=0):
    return datetime(2026, 10, day, hour, minute, tzinfo=MINSK)  # 2026-10-23 is a Friday


def test_weekday_gap_is_two_to_four_hours():
    assert next_run_at(at(23, 10), EdgeRng()) == at(23, 12)
    assert next_run_at(at(23, 10), EdgeRng(high=True)) == at(23, 14)


def test_weekend_gap_is_four_to_six_hours():
    assert next_run_at(at(24, 9), EdgeRng()) == at(24, 13)
    assert next_run_at(at(24, 9), EdgeRng(high=True)) == at(24, 15)


def test_late_evening_moves_to_next_morning_window():
    assert next_run_at(at(23, 21, 30), EdgeRng()) == at(24, 8, 30)
    assert next_run_at(at(23, 21, 30), EdgeRng(high=True)) == at(24, 10, 30)


def test_is_due_only_when_time_has_come():
    assert is_due(at(23, 12), next_run=None) is True
    assert is_due(at(23, 12), next_run=at(23, 13)) is False
    assert is_due(at(23, 13), next_run=at(23, 13)) is True
