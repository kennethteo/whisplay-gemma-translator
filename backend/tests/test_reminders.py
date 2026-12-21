import json
import threading
from datetime import datetime, timedelta, timezone

from calendar_model import CalEvent
from calendar_service import CalendarUnavailable, NotAuthorized
from reminders import ReminderScheduler

TZ = timezone(timedelta(hours=8))


def at(hour, minute=0, day=25):
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def timed(id_, title, start):
    return CalEvent(id_, title, start, start + timedelta(hours=1), False)


class FakeService:
    def __init__(self, events):
        self.events = events
        self.fail = None
        self.calls = []

    def list_events(self, start, end):
        self.calls.append((start, end))
        if self.fail:
            raise self.fail
        return [e for e in self.events if e.end > start and e.start < end]


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def make(events, now, tmp_path, lead=10):
    clock = Clock(now)
    svc = FakeService(events)
    sched = ReminderScheduler(svc, lead_minutes=lead, state_path=tmp_path / "state.json", clock=clock)
    return sched, svc, clock


def state(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())


def test_reminder_fires_once_within_lead(tmp_path):
    sched, svc, clock = make([timed("a", "dentist", at(10, 8)), timed("b", "later", at(11))], at(10), tmp_path)
    sched.refresh()
    assert svc.calls[0] == (at(10), at(10) + timedelta(hours=36))
    sched.tick()
    sched.tick()
    pending = sched.pending()
    assert [p["id"] for p in pending] == ["a"]
    assert pending[0]["spoken"] == "Reminder: dentist at 10:08 AM."
    assert pending[0]["start"] == at(10, 8).isoformat()
    assert state(tmp_path)["pending"] is True
    sched.dismiss(None)
    clock.now = at(10, 5)
    sched.tick()
    assert sched.pending() == []


def test_all_day_never_reminds(tmp_path):
    allday = CalEvent("h", "holiday", at(0, day=26), at(0, day=27), True)
    sched, _, _ = make([allday], at(23, 55), tmp_path)
    sched.refresh()
    sched.tick()
    assert sched.pending() == []
    assert state(tmp_path)["pending"] is False


def test_dismiss_clears_and_writes_state(tmp_path):
    sched, _, _ = make([timed("a", "x", at(10, 5)), timed("b", "y", at(10, 6))], at(10), tmp_path)
    sched.refresh()
    sched.tick()
    sched.dismiss(["a"])
    assert [p["id"] for p in sched.pending()] == ["b"]
    assert state(tmp_path)["count"] == 1
    sched.dismiss(None)
    assert sched.pending() == []
    assert state(tmp_path)["pending"] is False


def test_refresh_failure_keeps_cache_and_marks_offline(tmp_path):
    sched, svc, clock = make([timed("a", "dentist", at(11))], at(10), tmp_path)
    sched.refresh()
    assert sched.agenda()["online"] is True
    svc.fail = CalendarUnavailable("down")
    sched.refresh()
    agenda = sched.agenda()
    assert agenda["online"] is False
    assert agenda["authorized"] is True
    assert agenda["next"]["title"] == "dentist"
    clock.now = at(10, 55)
    sched.tick()
    assert [p["id"] for p in sched.pending()] == ["a"]


def test_rescheduled_event_announced_at_new_time(tmp_path):
    sched, svc, clock = make([timed("a", "dentist", at(10, 8))], at(9, 59), tmp_path)
    sched.refresh()
    sched.tick()
    assert [p["id"] for p in sched.pending()] == ["a"]
    svc.events = [timed("a", "dentist", at(11, 8))]
    clock.now = at(10)
    sched.refresh()
    sched.tick()
    assert sched.pending() == []
    clock.now = at(11)
    sched.tick()
    assert [p["start"] for p in sched.pending()] == [at(11, 8).isoformat()]


def test_not_authorized_sets_flag(tmp_path):
    sched, svc, _ = make([], at(10), tmp_path)
    svc.fail = NotAuthorized("no token")
    sched.refresh()
    agenda = sched.agenda()
    assert agenda["authorized"] is False
    assert agenda["online"] is False


def test_agenda_next_and_today(tmp_path):
    events = [
        timed("past", "breakfast", at(7)),
        CalEvent("h", "holiday", at(0), at(0, day=26), True),
        timed("n", "standup", at(10, 30)),
        timed("t", "gym", at(18)),
        timed("tm", "tomorrow thing", at(9, day=26)),
    ]
    sched, _, _ = make(events, at(10), tmp_path)
    sched.refresh()
    agenda = sched.agenda()
    assert agenda["next"]["title"] == "standup"
    assert agenda["next"]["time"] == "10:30 AM"
    assert [e["title"] for e in agenda["today"]] == ["holiday", "standup", "gym"]
    assert agenda["today"][0]["allDay"] is True and agenda["today"][0]["time"] == "All day"
    assert agenda["lastSync"] == at(10).isoformat()
    assert sched.cached_range() == (at(10), at(10) + timedelta(hours=36))


def test_cached_range_none_before_first_sync(tmp_path):
    sched, _, _ = make([], at(10), tmp_path)
    assert sched.cached_range() is None
    assert sched.agenda()["next"] is None


def test_run_forever_refreshes_and_ticks_until_stopped(tmp_path):
    sched, svc, _ = make([timed("a", "x", at(10, 5))], at(10), tmp_path)
    stop = threading.Event()
    stop.set()
    sched.run_forever(stop)
    assert len(svc.calls) == 1
    assert [p["id"] for p in sched.pending()] == ["a"]


def test_concurrent_refreshes_keep_the_newest_result(tmp_path):
    import time as _time

    old = [timed("old", "old", at(11))]
    new = [timed("new", "new", at(11))]

    class SlowThenFast:
        def __init__(self):
            self.calls = 0
            self.lock = threading.Lock()

        def is_authorized(self):
            return True

        def list_events(self, start, end):
            with self.lock:
                self.calls += 1
                n = self.calls
            if n == 1:
                _time.sleep(0.2)
                return old
            return new

    sched = ReminderScheduler(SlowThenFast(), state_path=tmp_path / "s.json", clock=Clock(at(10)))
    first = threading.Thread(target=sched.refresh)
    first.start()
    _time.sleep(0.05)
    second = threading.Thread(target=sched.refresh)
    second.start()
    first.join()
    second.join()
    assert [e["title"] for e in sched.agenda()["today"]] == ["new"]
