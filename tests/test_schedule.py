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


def test_a_run_never_starts_at_night_even_when_the_saved_time_has_come():
    overdue = at(23, 2, 59)
    assert is_due(at(23, 3), overdue) is False
    assert is_due(at(23, 8, 29), overdue) is False
    assert is_due(at(23, 8, 30), overdue) is True
    assert is_due(at(23, 23, 0), overdue) is True
    assert is_due(at(23, 23, 1), overdue) is False
    assert is_due(at(24, 0, 39), overdue) is False
    assert is_due(at(23, 3), next_run=None) is False


def test_the_day_window_is_in_minsk_time():
    assert is_due(datetime(2026, 10, 23, 5, 30, tzinfo=timezone.utc), next_run=None) is True  # 08:30 in Minsk
    assert is_due(datetime(2026, 10, 23, 21, 39, tzinfo=timezone.utc), next_run=None) is False  # 00:39


def test_after_midnight_the_next_run_waits_for_the_same_morning():
    assert next_run_at(at(23, 0, 44), EdgeRng()) == at(23, 8, 30)
    assert next_run_at(at(23, 0, 44), EdgeRng(high=True)) == at(23, 10, 30)
    assert next_run_at(at(24, 2, 0), EdgeRng()) == at(24, 8, 30)  # a weekend, the gap ends at 06:00


def test_a_gap_that_ends_past_midnight_waits_for_the_next_morning():
    assert next_run_at(at(23, 22, 30), EdgeRng()) == at(24, 8, 30)  # the gap ends at 00:30
    assert next_run_at(at(24, 20, 0), EdgeRng(high=True)) == at(25, 10, 30)  # at 02:00


def test_the_next_run_may_fall_on_the_edges_of_the_day():
    assert next_run_at(at(23, 21, 0), EdgeRng()) == at(23, 23, 0)
    assert next_run_at(at(23, 21, 1), EdgeRng()) == at(24, 8, 30)
    assert next_run_at(at(23, 6, 30), EdgeRng()) == at(23, 8, 30)
    assert next_run_at(at(23, 6, 29), EdgeRng(high=True)) == at(23, 10, 29)
