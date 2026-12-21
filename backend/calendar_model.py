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

"""Calendar data model, model-intent parsing and date resolution.

Gemma only classifies a spoken request into one small JSON object. All date
arithmetic happens here so the model never has to count days.
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_KEYWORDS = {"today", "tomorrow", "next", "week"}
PARTS = {"morning": (6, 12), "afternoon": (12, 17), "evening": (17, 23)}
DEFAULT_DURATION_MIN = 60
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

SYSTEM_PROMPT = """You turn spoken calendar requests into exactly one JSON object.
Output JSON only, with no other text.
Treat every request as independent, even though requests share this conversation.

Shapes:
{"action":"query","day":D,"part":P}
{"action":"add","title":T,"day":D,"time":"HH:MM","duration_min":N}
{"action":"unknown"}

D is one of: today, tomorrow, next, week, monday, tuesday, wednesday, thursday, friday, saturday, sunday, or a date YYYY-MM-DD.
P is one of: null, morning, afternoon, evening.
"next" means the next upcoming events. "week" means the coming seven days.
time is 24-hour HH:MM. Omit "time" if the user gave no time. duration_min defaults to 60.
T is a short event title in the user's words, without the date or time.
Use "unknown" for anything that is not a calendar question or a request to add an event.

Examples:
Request: what's on tomorrow
{"action":"query","day":"tomorrow","part":null}
Request: what's next
{"action":"query","day":"next","part":null}
Request: am I free friday afternoon
{"action":"query","day":"friday","part":"afternoon"}
Request: add dentist friday at 3pm
{"action":"add","title":"dentist","day":"friday","time":"15:00","duration_min":60}
Request: put a two hour team lunch on tomorrow at noon
{"action":"add","title":"team lunch","day":"tomorrow","time":"12:00","duration_min":120}
Request: tell me a joke
{"action":"unknown"}"""


def local_zone():
    """The device's time zone with its DST rules (not a fixed UTC offset)."""
    name = os.environ.get("TZ", "").lstrip(":")
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    try:
        with open("/etc/localtime", "rb") as handle:
            return ZoneInfo.from_file(handle, key="localtime")
    except (OSError, ValueError):
        return datetime.now().astimezone().tzinfo


def local_now() -> datetime:
    return datetime.now(local_zone())


@dataclass(frozen=True)
class CalEvent:
    id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool


def build_user_message(text: str, now: datetime) -> str:
    offset = now.strftime("%z")
    offset = f"UTC{offset[:3]}:{offset[3:]}" if offset else "UTC"
    return f"Now: {now.strftime('%A %Y-%m-%d %H:%M')} ({offset}).\nRequest: {text}"


def _first_json_object(raw: str):
    decoder = json.JSONDecoder()
    for index, char in enumerate(raw or ""):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(raw, index)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _valid_day(day) -> bool:
    if not isinstance(day, str):
        return False
    day = day.lower()
    if day in DAY_KEYWORDS or day in WEEKDAYS:
        return True
    if _DATE_RE.match(day):
        try:
            date.fromisoformat(day)
            return True
        except ValueError:
            return False
    return False


def _parse_time(hhmm):
    if not isinstance(hhmm, str):
        return None
    match = _TIME_RE.match(hhmm.strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def parse_intent(raw: str) -> dict:
    unknown = {"action": "unknown"}
    obj = _first_json_object(raw)
    if obj is None:
        return unknown
    action = obj.get("action")
    day = obj.get("day")
    if action == "query":
        if not _valid_day(day):
            return unknown
        part = obj.get("part")
        part = part.lower() if isinstance(part, str) else None
        return {"action": "query", "day": day.lower(), "part": part if part in PARTS else None}
    if action == "add":
        title = obj.get("title")
        if not isinstance(title, str) or not title.strip():
            return unknown
        title = title.strip()
        if not _valid_day(day):
            return unknown
        parsed_time = _parse_time(obj.get("time"))
        if parsed_time is None:
            return {"action": "add_needs_time", "title": title}
        duration = obj.get("duration_min", DEFAULT_DURATION_MIN)
        if not isinstance(duration, (int, float)) or isinstance(duration, bool):
            duration = DEFAULT_DURATION_MIN
        duration = max(5, min(720, int(duration)))
        return {
            "action": "add",
            "title": title,
            "day": day.lower(),
            "time": parsed_time.strftime("%H:%M"),
            "duration_min": duration,
        }
    return unknown


def resolve_day(day: str, now: datetime):
    if not _valid_day(day):
        return None
    day = day.lower()
    today = now.date()
    if day in ("today", "next", "week"):
        return today
    if day == "tomorrow":
        return today + timedelta(days=1)
    if day in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(day) - today.weekday()) % 7)
    return date.fromisoformat(day)


def _at(d: date, t: time, now: datetime) -> datetime:
    return datetime.combine(d, t, tzinfo=now.tzinfo)


def resolve_range(day: str, part, now: datetime):
    if not _valid_day(day):
        return None
    day = day.lower()
    if day == "next":
        return (now, now + timedelta(hours=36))
    if day == "week":
        return (now, _at(now.date() + timedelta(days=6), time.max, now))
    d = resolve_day(day, now)
    if part in PARTS:
        start_hour, end_hour = PARTS[part]
        return (_at(d, time(start_hour), now), _at(d, time(end_hour), now))
    return (_at(d, time.min, now), _at(d + timedelta(days=1), time.min, now))


def resolve_add_start(day: str, hhmm: str, now: datetime):
    parsed_time = _parse_time(hhmm)
    d = resolve_day(day, now) if isinstance(day, str) else None
    if parsed_time is None or d is None:
        return None
    start = _at(d, parsed_time, now)
    if start >= now:
        return start
    if day.lower() in WEEKDAYS:
        return start + timedelta(days=7)
    return None
