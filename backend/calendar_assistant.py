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

"""Turn one spoken request into a calendar answer or a created event."""

from calendar_model import (
    PARTS,
    build_user_message,
    parse_intent,
    resolve_add_start,
    resolve_day,
    resolve_range,
)
from calendar_replies import (
    NEEDS_TIME,
    NOT_CONNECTED,
    OFFLINE,
    PAST_TIME,
    UNKNOWN,
    describe_created,
    describe_events,
    event_dict,
    spoken_date,
)
from calendar_service import CalendarUnavailable, NotAuthorized


def _reply(reply, events=(), created=None):
    return {
        "reply": reply,
        "events": [event_dict(e) for e in events],
        "created": event_dict(created) if created else None,
    }


def _label(day: str, part, now) -> str:
    if day == "next":
        label = "coming up"
    elif day == "week":
        label = "this week"
    else:
        spoken = spoken_date(resolve_day(day, now), now)
        label = spoken if spoken in ("today", "tomorrow") else f"on {spoken}"
    if part in PARTS:
        label += f" in the {part}"
    return label


def _query(intent, now, service, scheduler):
    start, end = resolve_range(intent["day"], intent["part"], now)
    try:
        events = service.list_events(start, end)
    except CalendarUnavailable:
        cached = scheduler.cached_range()
        # Earlier events today were over before the last sync, so only the end matters.
        if not cached or end > cached[1]:
            return _reply(OFFLINE)
        events = scheduler.cached_events(start, end)
    return _reply(describe_events(events, _label(intent["day"], intent["part"], now), now), events)


def _add(intent, now, service, scheduler):
    start = resolve_add_start(intent["day"], intent["time"], now)
    if start is None:
        return _reply(PAST_TIME)
    try:
        created = service.create_event(intent["title"], start, intent["duration_min"])
    except CalendarUnavailable:
        return _reply(OFFLINE)
    scheduler.refresh()
    return _reply(describe_created(created), created=created)


def answer(text, now, llm, service, scheduler) -> dict:
    if not text or not text.strip():
        return _reply(UNKNOWN)
    if not service.is_authorized():
        return _reply(NOT_CONNECTED)
    try:
        intent = parse_intent(llm(build_user_message(text.strip(), now)))
    except Exception as exc:  # the model server is down or misbehaving
        print(f"[Assistant] LLM failed: {exc}", flush=True)
        return _reply(UNKNOWN)
    try:
        if intent["action"] == "query":
            return _query(intent, now, service, scheduler)
        if intent["action"] == "add":
            return _add(intent, now, service, scheduler)
        if intent["action"] == "add_needs_time":
            return _reply(NEEDS_TIME(intent["title"]))
    except NotAuthorized:
        return _reply(NOT_CONNECTED)
    return _reply(UNKNOWN)
