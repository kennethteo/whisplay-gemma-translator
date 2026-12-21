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

"""Sentences the assistant speaks. The model's output is never spoken."""

from datetime import date, datetime, timedelta

MAX_LISTED = 3

UNKNOWN = "Sorry, I didn't catch that. Try: what's on tomorrow, or add dentist Friday at 3 PM."
PAST_TIME = "That time has already passed."
NOT_CONNECTED = "Google Calendar isn't connected yet. Run calendar_auth.py on the device."
OFFLINE = "I can't reach Google Calendar right now."


def NEEDS_TIME(title: str) -> str:
    return f"What time should I add {title}? Try: add {title} Friday at 3 PM."


def spoken_time(dt: datetime) -> str:
    if dt.minute == 0 and dt.hour == 12:
        return "noon"
    if dt.minute == 0 and dt.hour == 0:
        return "midnight"
    hour = dt.hour % 12 or 12
    suffix = "AM" if dt.hour < 12 else "PM"
    if dt.minute == 0:
        return f"{hour} {suffix}"
    return f"{hour}:{dt.minute:02d} {suffix}"


def absolute_date(d: date) -> str:
    return f"{d.strftime('%A %B')} {d.day}"


def spoken_date(d: date, now: datetime) -> str:
    today = now.date()
    if d == today:
        return "today"
    if d == today + timedelta(days=1):
        return "tomorrow"
    return absolute_date(d)


def _describe_one(event, with_date: bool, now: datetime) -> str:
    when = f"{spoken_date(event.start.date(), now)} " if with_date else ""
    if event.all_day:
        return f"{event.title}, {when}all day"
    return f"{event.title} {when}at {spoken_time(event.start)}"


def describe_events(events, label: str, now: datetime) -> str:
    if not events:
        return f"Nothing on your calendar {label}."
    multi_day = len({event.start.date() for event in events}) > 1
    items = [_describe_one(event, multi_day, now) for event in events[:MAX_LISTED]]
    extra = len(events) - MAX_LISTED
    if extra > 0:
        items.append(f"and {extra} more")
    noun = "event" if len(events) == 1 else "events"
    label_cap = label[:1].upper() + label[1:]
    return f"{label_cap} you have {len(events)} {noun}: {'; '.join(items)}."


def describe_created(event) -> str:
    return f"Added {event.title}, {absolute_date(event.start.date())} at {spoken_time(event.start)}."


def event_dict(event) -> dict:
    """JSON shape the kiosk UI renders."""
    return {
        "id": event.id,
        "title": event.title,
        "start": event.start.isoformat(),
        "end": event.end.isoformat(),
        "allDay": event.all_day,
        "time": "All day" if event.all_day else spoken_time(event.start),
    }
