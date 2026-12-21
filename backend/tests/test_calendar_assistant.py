from datetime import datetime, timedelta, timezone

from calendar_assistant import answer
from calendar_model import CalEvent
from calendar_replies import NOT_CONNECTED, OFFLINE, PAST_TIME, UNKNOWN
from calendar_service import CalendarUnavailable

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)  # Friday


def at(hour, minute=0, day=25):
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def timed(id_, title, start):
    return CalEvent(id_, title, start, start + timedelta(hours=1), False)


class FakeService:
    def __init__(self, events=(), authorized=True):
        self.events = list(events)
        self.authorized = authorized
        self.fail = None
        self.list_calls = []
        self.created = []

    def is_authorized(self):
        return self.authorized

    def list_events(self, start, end):
        self.list_calls.append((start, end))
        if self.fail:
            raise self.fail
        return [e for e in self.events if e.end > start and e.start < end]

    def create_event(self, title, start, duration_min):
        if self.fail:
            raise self.fail
        event = CalEvent("new", title, start, start + timedelta(minutes=duration_min), False)
        self.created.append(event)
        return event


class FakeScheduler:
    def __init__(self, events=(), cached=None):
        self.events = list(events)
        self.cached = cached
        self.refreshed = 0

    def refresh(self):
        self.refreshed += 1

    def cached_range(self):
        return self.cached

    def cached_events(self, start, end):
        return [e for e in self.events if e.end > start and e.start < end]


def llm_returning(text):
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return text

    llm.calls = calls
    return llm


def test_query_tomorrow_lists_events():
    svc = FakeService([timed("a", "standup", at(9, day=26))])
    llm = llm_returning('{"action":"query","day":"tomorrow","part":null}')
    result = answer("what's on tomorrow", NOW, llm, svc, FakeScheduler())
    assert svc.list_calls == [(at(0, day=26), at(0, day=27))]
    assert result["reply"] == "Tomorrow you have 1 event: standup at 9 AM."
    assert [e["title"] for e in result["events"]] == ["standup"]
    assert result["created"] is None
    assert "Friday 2026-12-25 10:00" in llm.calls[0]


def test_query_part_and_weekday_labels():
    svc = FakeService()
    llm = llm_returning('{"action":"query","day":"monday","part":"afternoon"}')
    result = answer("am I free monday afternoon", NOW, llm, svc, FakeScheduler())
    assert svc.list_calls == [(at(12, day=28), at(17, day=28))]
    assert result["reply"] == "Nothing on your calendar on Monday December 28 in the afternoon."


def test_add_creates_and_reads_back():
    svc = FakeService()
    sched = FakeScheduler()
    llm = llm_returning('{"action":"add","title":"dentist","day":"tomorrow","time":"15:00"}')
    result = answer("add dentist tomorrow at 3pm", NOW, llm, svc, sched)
    assert svc.created[0].start == at(15, day=26)
    assert result["reply"] == "Added dentist, Saturday December 26 at 3 PM."
    assert result["created"]["title"] == "dentist"
    assert sched.refreshed == 1


def test_add_in_past_does_not_create():
    svc = FakeService()
    llm = llm_returning('{"action":"add","title":"x","day":"today","time":"08:00"}')
    result = answer("add x today at 8am", NOW, llm, svc, FakeScheduler())
    assert result["reply"] == PAST_TIME
    assert svc.created == []


def test_add_without_time_asks_for_one():
    svc = FakeService()
    llm = llm_returning('{"action":"add","title":"gym","day":"today"}')
    result = answer("add gym today", NOW, llm, svc, FakeScheduler())
    assert result["reply"].startswith("What time should I add gym?")
    assert svc.created == []


def test_garbage_llm_output_is_unknown_reply():
    svc = FakeService()
    result = answer("blah", NOW, llm_returning("I am not JSON"), svc, FakeScheduler())
    assert result == {"reply": UNKNOWN, "events": [], "created": None}
    assert svc.created == [] and svc.list_calls == []


def test_llm_exception_is_unknown_reply():
    def broken(prompt):
        raise ConnectionError("llm down")

    result = answer("what's next", NOW, broken, FakeService(), FakeScheduler())
    assert result["reply"] == UNKNOWN


def test_empty_text_is_unknown_without_llm():
    llm = llm_returning("{}")
    assert answer("   ", NOW, llm, FakeService(), FakeScheduler())["reply"] == UNKNOWN
    assert llm.calls == []


def test_not_authorized_skips_llm():
    llm = llm_returning('{"action":"query","day":"today","part":null}')
    result = answer("what's on", NOW, llm, FakeService(authorized=False), FakeScheduler())
    assert result["reply"] == NOT_CONNECTED
    assert llm.calls == []


def test_offline_query_uses_cache_inside_window():
    svc = FakeService()
    svc.fail = CalendarUnavailable("down")
    sched = FakeScheduler([timed("a", "standup", at(9, day=26))], cached=(at(9), at(9) + timedelta(hours=36)))
    llm = llm_returning('{"action":"query","day":"tomorrow","part":"morning"}')
    result = answer("tomorrow morning", NOW, llm, svc, sched)
    assert result["reply"] == "Tomorrow in the morning you have 1 event: standup at 9 AM."


def test_offline_query_outside_window_says_offline():
    svc = FakeService()
    svc.fail = CalendarUnavailable("down")
    sched = FakeScheduler([], cached=(at(9), at(9) + timedelta(hours=36)))
    llm = llm_returning('{"action":"query","day":"week","part":null}')
    assert answer("this week", NOW, llm, svc, sched)["reply"] == OFFLINE


def test_offline_add_says_offline():
    svc = FakeService()
    svc.fail = CalendarUnavailable("down")
    llm = llm_returning('{"action":"add","title":"x","day":"tomorrow","time":"10:00"}')
    assert answer("add x", NOW, llm, svc, FakeScheduler())["reply"] == OFFLINE
