from datetime import datetime
from zoneinfo import ZoneInfo

from factory.plan_left import describe_pace


def test_a_week_in_which_the_clocks_change_is_not_an_hour_off():
    """The week starts an hour early, because it is counted in local time."""
    zone = ZoneInfo("Europe/Amsterdam")
    # The clocks go back on October 25, so this week starts on the 22nd at 11:00.
    report = {
        "reported_at": datetime(2026, 10, 23, 3, 30, tzinfo=zone),
        "seven_day_used": 0.5,
        "seven_day_resets_at": datetime(2026, 10, 29, 10, tzinfo=zone),
    }

    # 16.5 hours have passed, and a tenth of a week is 16.8.
    line = describe_pace("seven_day", report, report["reported_at"])
    assert line == "Too early to say if it lasts until then."
