from datetime import date, datetime, timedelta, timezone

from calendar_model import CalEvent
from calendar_replies import (
    NEEDS_TIME,
    describe_created,
    describe_events,
    spoken_date,
    spoken_time,
)

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)  # Friday


def ev(title, day, hour=None, minute=0, all_day=False):
    if all_day:
        start = datetime(2026, 12, day, tzinfo=TZ)
        return CalEvent(title, title, start, start + timedelta(days=1), True)
    start = datetime(2026, 12, day, hour, minute, tzinfo=TZ)
    return CalEvent(title, title, start, start + timedelta(hours=1), False)


def test_spoken_time_variants():
    assert spoken_time(datetime(2026, 1, 1, 15, 0)) == "3 PM"
    assert spoken_time(datetime(2026, 1, 1, 9, 30)) == "9:30 AM"
    assert spoken_time(datetime(2026, 1, 1, 12, 0)) == "noon"
    assert spoken_time(datetime(2026, 1, 1, 0, 0)) == "midnight"
    assert spoken_time(datetime(2026, 1, 1, 0, 15)) == "12:15 AM"


def test_spoken_date():
    assert spoken_date(date(2026, 12, 25), NOW) == "today"
    assert spoken_date(date(2026, 12, 26), NOW) == "tomorrow"
    assert spoken_date(date(2026, 12, 28), NOW) == "Monday December 28"


def test_describe_empty():
    assert describe_events([], "tomorrow", NOW) == "Nothing on your calendar tomorrow."


def test_describe_two_events_with_all_day():
    events = [ev("holiday", 26, all_day=True), ev("standup", 26, 9)]
    assert describe_events(events, "tomorrow", NOW) == (
        "Tomorrow you have 2 events: holiday, all day; standup at 9 AM."
    )


def test_describe_one_event_singular():
    assert describe_events([ev("gym", 26, 18)], "tomorrow", NOW) == (
        "Tomorrow you have 1 event: gym at 6 PM."
    )


def test_describe_more_than_three():
    events = [ev(f"e{i}", 26, 8 + i) for i in range(5)]
    assert describe_events(events, "tomorrow", NOW) == (
        "Tomorrow you have 5 events: e0 at 8 AM; e1 at 9 AM; e2 at 10 AM; and 2 more."
    )


def test_describe_multi_day_includes_dates():
    events = [ev("lunch", 25, 12), ev("dentist", 28, 15)]
    assert describe_events(events, "this week", NOW) == (
        "This week you have 2 events: lunch today at noon; dentist Monday December 28 at 3 PM."
    )


def test_describe_created_uses_absolute_date():
    assert describe_created(ev("dentist", 25, 15)) == "Added dentist, Friday December 25 at 3 PM."


def test_needs_time():
    assert NEEDS_TIME("gym") == "What time should I add gym? Try: add gym Friday at 3 PM."
