from datetime import datetime, timedelta, timezone

import pytest

from calendar_service import CalendarService, CalendarUnavailable, NotAuthorized
from tests.fakes import FakeApi

TZ = timezone(timedelta(hours=8))
START = datetime(2026, 12, 25, 0, 0, tzinfo=TZ)
END = START + timedelta(days=2)


def timed(id_, title, iso_start, iso_end, status="confirmed"):
    return {"id": id_, "summary": title, "status": status,
            "start": {"dateTime": iso_start}, "end": {"dateTime": iso_end}}


def service(api, ids=("primary",), tmp_path=None):
    return CalendarService(tmp_path or "/nonexistent/token.json", list(ids), api=api)


def test_list_merges_calendars_sorted_and_skips_cancelled():
    api = FakeApi({
        "primary": [timed("a", "late", "2026-12-25T15:00:00+08:00", "2026-12-25T16:00:00+08:00"),
                    timed("x", "gone", "2026-12-25T09:00:00+08:00", "2026-12-25T10:00:00+08:00",
                          status="cancelled")],
        "work": [timed("b", "early", "2026-12-25T01:00:00Z", "2026-12-25T02:00:00Z"),
                 {"id": "c", "start": {"dateTime": "2026-12-25T12:00:00+08:00"},
                  "end": {"dateTime": "2026-12-25T13:00:00+08:00"}}],
    })
    events = service(api, ids=("primary", "work")).list_events(START, END)
    assert [e.title for e in events] == ["early", "(no title)", "late"]
    assert events[0].start == datetime(2026, 12, 25, 9, 0, tzinfo=TZ)
    assert events[0].start.utcoffset() == timedelta(hours=8)
    call = api.resource.list_calls[0]
    assert call["singleEvents"] is True and call["orderBy"] == "startTime"
    assert call["timeMin"] == START.isoformat() and call["timeMax"] == END.isoformat()


def test_all_day_event_parsed():
    api = FakeApi({"primary": [{"id": "h", "summary": "holiday", "start": {"date": "2026-12-26"},
                                "end": {"date": "2026-12-27"}}]})
    [event] = service(api).list_events(START, END)
    assert event.all_day is True
    assert event.start == datetime(2026, 12, 26, tzinfo=TZ)
    assert event.end == datetime(2026, 12, 27, tzinfo=TZ)


def test_create_sends_offset_datetimes():
    api = FakeApi()
    created = service(api, ids=("primary", "work")).create_event(
        "dentist", datetime(2026, 12, 26, 15, 0, tzinfo=TZ), 60)
    calendar_id, body = api.resource.insert_calls[0]
    assert calendar_id == "primary"
    assert body["summary"] == "dentist"
    assert body["start"] == {"dateTime": "2026-12-26T15:00:00+08:00"}
    assert body["end"] == {"dateTime": "2026-12-26T16:00:00+08:00"}
    assert created.id == "new-id" and created.title == "dentist" and not created.all_day


def test_missing_token_raises_not_authorized(tmp_path):
    svc = CalendarService(tmp_path / "token.json", ["primary"])
    assert svc.is_authorized() is False
    with pytest.raises(NotAuthorized):
        svc.list_events(START, END)


def test_http_error_raises_unavailable():
    svc = service(FakeApi(fail=OSError("network down")))
    with pytest.raises(CalendarUnavailable):
        svc.list_events(START, END)
    with pytest.raises(CalendarUnavailable):
        svc.create_event("x", START, 60)


def test_event_times_follow_zone_rules_across_dst():
    from zoneinfo import ZoneInfo

    berlin = ZoneInfo("Europe/Berlin")
    api = FakeApi({"primary": [timed("a", "after", "2027-03-29T07:00:00Z", "2027-03-29T08:00:00Z")]})
    start = datetime(2027, 3, 26, 10, 0, tzinfo=berlin)
    [event] = service(api).list_events(start, start + timedelta(days=5))
    assert event.start.hour == 9 and event.start.utcoffset() == timedelta(hours=2)


def test_api_calls_are_serialized_across_threads():
    import threading
    import time as _time

    state = {"active": 0, "max": 0}
    lock = threading.Lock()

    class SlowCall:
        def execute(self):
            with lock:
                state["active"] += 1
                state["max"] = max(state["max"], state["active"])
            _time.sleep(0.05)
            with lock:
                state["active"] -= 1
            return {"items": []}

    class SlowEvents:
        def list(self, **kwargs):
            return SlowCall()

    class SlowApi:
        def events(self):
            return SlowEvents()

    svc = service(SlowApi())
    threads = [threading.Thread(target=svc.list_events, args=(START, END)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 1
