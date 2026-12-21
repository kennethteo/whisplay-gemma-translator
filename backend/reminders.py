# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Cached upcoming events and proactive reminders.

The cache keeps reminders working through short network outages. Reminders
are keyed by (event id, start) so a rescheduled event is announced again at
its new time, and the old time is forgotten.
"""

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from calendar_model import local_now
from calendar_replies import event_dict, spoken_time
from calendar_service import NotAuthorized

CACHE_HOURS = 36
REFRESH_SECONDS = 300
TICK_SECONDS = 20
DEFAULT_STATE_PATH = Path(
    os.environ.get("WHISPLAY_REMINDER_STATE_FILE", "/tmp/whisplay-reminder-state.json")
)


class ReminderScheduler:
    def __init__(self, service, lead_minutes=10, state_path=DEFAULT_STATE_PATH, clock=local_now):
        self.service = service
        self.lead = timedelta(minutes=lead_minutes)
        self.state_path = Path(state_path)
        self.clock = clock
        self.online = False
        self.authorized = service.is_authorized() if hasattr(service, "is_authorized") else True
        self.last_sync = None
        self._events = []
        self._range = None
        self._announced = set()
        self._pending = []
        self._lock = threading.RLock()
        # Serializes whole refreshes so an older result never replaces a newer one.
        self._refresh_lock = threading.Lock()

    def refresh(self) -> None:
        with self._refresh_lock:
            self._refresh()

    def _refresh(self) -> None:
        now = self.clock()
        end = now + timedelta(hours=CACHE_HOURS)
        try:
            events = self.service.list_events(now, end)
        except NotAuthorized as exc:
            print(f"[Calendar] Not authorized: {exc}", flush=True)
            with self._lock:
                self.online = False
                self.authorized = False
            return
        except Exception as exc:  # keep the cache through any outage
            print(f"[Calendar] Refresh failed, keeping cache: {exc}", flush=True)
            with self._lock:
                self.online = False
            return
        with self._lock:
            self._events = list(events)
            self._range = (now, end)
            self.online = True
            self.authorized = True
            self.last_sync = now

    def tick(self) -> None:
        now = self.clock()
        with self._lock:
            current = {event.id: event for event in self._events}
            self._pending = [
                event for event in self._pending
                if event.id in current and current[event.id].start == event.start
            ]
            for event in self._events:
                key = (event.id, event.start)
                if event.all_day or key in self._announced:
                    continue
                if now <= event.start <= now + self.lead:
                    self._announced.add(key)
                    self._pending.append(event)
            self._write_state()

    def pending(self) -> list:
        with self._lock:
            return [
                {
                    "id": event.id,
                    "title": event.title,
                    "start": event.start.isoformat(),
                    "spoken": f"Reminder: {event.title} at {spoken_time(event.start)}.",
                }
                for event in self._pending
            ]

    def dismiss(self, ids=None) -> None:
        with self._lock:
            if ids is None:
                self._pending = []
            else:
                drop = set(ids)
                self._pending = [event for event in self._pending if event.id not in drop]
            self._write_state()

    def agenda(self) -> dict:
        now = self.clock()
        with self._lock:
            upcoming = [e for e in self._events if not e.all_day and e.start >= now]
            today = [e for e in self._events if e.start.date() == now.date() and e.end > now]
            return {
                "authorized": self.authorized,
                "online": self.online,
                "lastSync": self.last_sync.isoformat() if self.last_sync else None,
                "next": event_dict(upcoming[0]) if upcoming else None,
                "today": [event_dict(e) for e in today],
            }

    def cached_events(self, start, end) -> list:
        with self._lock:
            return [e for e in self._events if e.end > start and e.start < end]

    def cached_range(self):
        with self._lock:
            return self._range

    def run_forever(self, stop: threading.Event) -> None:
        last_refresh = None
        while True:
            if last_refresh is None or time.monotonic() - last_refresh >= REFRESH_SECONDS:
                self.refresh()
                last_refresh = time.monotonic()
            self.tick()
            if stop.wait(TICK_SECONDS):
                return

    def _write_state(self) -> None:
        payload = {"pending": bool(self._pending), "count": len(self._pending), "updatedAt": time.time()}
        try:
            tmp_path = self.state_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp_path, self.state_path)
        except OSError as exc:
            print(f"[Reminders] Could not write state file: {exc}", flush=True)
