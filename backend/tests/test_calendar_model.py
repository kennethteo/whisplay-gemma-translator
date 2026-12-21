from datetime import date, datetime, timedelta, timezone

from calendar_model import (
    build_user_message,
    parse_intent,
    resolve_add_start,
    resolve_day,
    resolve_range,
)

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)  # Friday


def test_parse_plain_json():
    assert parse_intent('{"action":"query","day":"tomorrow","part":null}') == {
        "action": "query", "day": "tomorrow", "part": None,
    }


def test_parse_fenced_and_prose():
    raw = 'Sure!\n```json\n{"action":"add","title":"dentist","day":"friday","time":"15:00"}\n```'
    intent = parse_intent(raw)
    assert intent == {"action": "add", "title": "dentist", "day": "friday",
                      "time": "15:00", "duration_min": 60}


def test_parse_garbage_is_unknown():
    for raw in ["", "hello", '{"action":"delete"}', '{"action":"query","day":"someday"}',
                '{"action":"add","title":"","day":"today","time":"10:00"}', "[1,2]"]:
        assert parse_intent(raw) == {"action": "unknown"}, raw


def test_parse_add_without_time():
    assert parse_intent('{"action":"add","title":"gym","day":"today"}') == {
        "action": "add_needs_time", "title": "gym",
    }


def test_duration_clamped():
    base = '{"action":"add","title":"x","day":"today","time":"10:00","duration_min":%s}'
    assert parse_intent(base % 0)["duration_min"] == 5
    assert parse_intent(base % 10000)["duration_min"] == 720


def test_resolve_day_weekday_today_and_next():
    assert resolve_day("friday", NOW) == date(2026, 12, 25)
    assert resolve_day("monday", NOW) == date(2026, 12, 28)
    assert resolve_day("2027-02-01", NOW) == date(2027, 2, 1)
    assert resolve_day("bogus", NOW) is None


def test_resolve_range_afternoon():
    assert resolve_range("tomorrow", "afternoon", NOW) == (
        datetime(2026, 12, 26, 12, 0, tzinfo=TZ),
        datetime(2026, 12, 26, 17, 0, tzinfo=TZ),
    )


def test_resolve_range_whole_day():
    assert resolve_range("today", None, NOW) == (
        datetime(2026, 12, 25, 0, 0, tzinfo=TZ),
        datetime(2026, 12, 26, 0, 0, tzinfo=TZ),
    )


def test_resolve_range_next_and_week():
    assert resolve_range("next", None, NOW) == (NOW, NOW + timedelta(hours=36))
    start, end = resolve_range("week", None, NOW)
    assert start == NOW
    assert end == datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=TZ)


def test_add_weekday_in_past_rolls_a_week():
    assert resolve_add_start("friday", "09:00", NOW) == datetime(2027, 1, 1, 9, 0, tzinfo=TZ)
    assert resolve_add_start("friday", "15:00", NOW) == datetime(2026, 12, 25, 15, 0, tzinfo=TZ)


def test_add_today_in_past_is_none():
    assert resolve_add_start("today", "09:00", NOW) is None
    assert resolve_add_start("2026-12-20", "09:00", NOW) is None


def test_bad_time_is_none():
    assert resolve_add_start("tomorrow", "25:00", NOW) is None
    assert parse_intent('{"action":"add","title":"x","day":"today","time":"25:00"}') == {
        "action": "add_needs_time", "title": "x",
    }


def test_user_message_has_date_and_weekday():
    msg = build_user_message("what's on", NOW)
    assert "Friday 2026-12-25 10:00" in msg
    assert "UTC+08:00" in msg
    assert msg.endswith("Request: what's on")


# --- DST (review fix): wall-clock times must follow the zone's rules ---
from zoneinfo import ZoneInfo  # noqa: E402

BERLIN = ZoneInfo("Europe/Berlin")
BERLIN_FRIDAY = datetime(2027, 3, 26, 10, 0, tzinfo=BERLIN)  # DST starts Sun 2027-03-28


def test_add_across_dst_keeps_wall_clock():
    start = resolve_add_start("monday", "09:00", BERLIN_FRIDAY)
    assert (start.hour, start.minute) == (9, 0)
    assert start.utcoffset() == timedelta(hours=2)


def test_weekday_roll_across_dst_keeps_wall_clock():
    start = resolve_add_start("friday", "09:00", BERLIN_FRIDAY)
    assert start.date() == date(2027, 4, 2)
    assert start.utcoffset() == timedelta(hours=2) and start.hour == 9


def test_range_across_dst_uses_local_midnight():
    start, end = resolve_range("monday", None, BERLIN_FRIDAY)
    assert start.utcoffset() == timedelta(hours=2) and start.hour == 0
    assert end.hour == 0 and end.date() == date(2027, 3, 30)


def test_local_now_uses_zone_rules(monkeypatch):
    from calendar_model import local_now

    monkeypatch.setenv("TZ", "Europe/Berlin")
    now = local_now()
    assert isinstance(now.tzinfo, ZoneInfo)
    assert now.replace(month=1, day=15).utcoffset() == timedelta(hours=1)
    assert now.replace(month=7, day=15).utcoffset() == timedelta(hours=2)
