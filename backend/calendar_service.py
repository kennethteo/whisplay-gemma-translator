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

"""Thin wrapper over the Google Calendar v3 API."""

import os
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path

from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from calendar_model import CalEvent

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CONFIG_DIR = Path.home() / ".config" / "whisplay-calendar"
DEFAULT_TOKEN_PATH = CONFIG_DIR / "token.json"
DEFAULT_CREDENTIALS_PATH = CONFIG_DIR / "credentials.json"


class NotAuthorized(Exception):
    """No usable OAuth token: run calendar_auth.py."""


class CalendarUnavailable(Exception):
    """Google Calendar could not be reached or returned an error."""


def calendar_ids_from_env() -> list:
    ids = [cid.strip() for cid in os.environ.get("CALENDAR_IDS", "primary").split(",")]
    return [cid for cid in ids if cid] or ["primary"]


def save_token(creds, token_path: Path) -> None:
    token_path = Path(token_path)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = token_path.with_suffix(".tmp")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(creds.to_json())
    os.replace(tmp_path, token_path)


class CalendarService:
    def __init__(self, token_path, calendar_ids, api=None):
        self.token_path = Path(token_path)
        self.calendar_ids = list(calendar_ids) or ["primary"]
        self._api_override = api
        self._api_cache = None
        self._lock = threading.Lock()
        self._execute_lock = threading.Lock()

    def is_authorized(self) -> bool:
        return self._api_override is not None or self.token_path.exists()

    def _api(self):
        if self._api_override is not None:
            return self._api_override
        with self._lock:
            if not self.token_path.exists():
                raise NotAuthorized("No Google Calendar token. Run calendar_auth.py.")
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build

            try:
                creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
            except (ValueError, OSError) as exc:
                raise NotAuthorized(f"Unreadable token: {exc}") from exc
            if creds.valid and self._api_cache is not None:
                return self._api_cache
            if not creds.valid:
                if not creds.refresh_token:
                    raise NotAuthorized("Token expired and has no refresh token.")
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    raise NotAuthorized(f"Token refresh failed: {exc}") from exc
                except (TransportError, OSError) as exc:
                    raise CalendarUnavailable(str(exc)) from exc
                save_token(creds, self.token_path)
            self._api_cache = build("calendar", "v3", credentials=creds, cache_discovery=False)
            return self._api_cache

    def _execute(self, request):
        # The cached client shares one httplib2 connection, which is not thread-safe.
        try:
            with self._execute_lock:
                return request.execute()
        except RefreshError as exc:
            raise NotAuthorized(str(exc)) from exc
        except (HttpError, TransportError, OSError) as exc:
            if getattr(getattr(exc, "resp", None), "status", None) == 401:
                raise NotAuthorized(str(exc)) from exc
            raise CalendarUnavailable(str(exc)) from exc

    def list_events(self, start: datetime, end: datetime) -> list:
        api = self._api()
        events = []
        for calendar_id in self.calendar_ids:
            page_token = None
            while True:
                params = dict(
                    calendarId=calendar_id,
                    timeMin=start.isoformat(),
                    timeMax=end.isoformat(),
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=250,
                )
                if page_token:
                    params["pageToken"] = page_token
                response = self._execute(api.events().list(**params))
                for item in response.get("items", []):
                    if item.get("status") == "cancelled":
                        continue
                    event = _to_event(item, start.tzinfo)
                    if event is not None:
                        events.append(event)
                page_token = response.get("nextPageToken")
                if not page_token:
                    break
        events.sort(key=lambda event: (event.start, not event.all_day, event.title))
        return events

    def create_event(self, title: str, start: datetime, duration_min: int) -> CalEvent:
        api = self._api()
        end = start + timedelta(minutes=duration_min)
        body = {
            "summary": title,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
        }
        created = self._execute(api.events().insert(calendarId=self.calendar_ids[0], body=body))
        return _to_event(created, start.tzinfo) or CalEvent(created.get("id", ""), title, start, end, False)


def _parse_point(point: dict, tz):
    if "dateTime" in point:
        return datetime.fromisoformat(point["dateTime"].replace("Z", "+00:00")).astimezone(tz), False
    if "date" in point:
        return datetime.combine(date.fromisoformat(point["date"]), time.min, tzinfo=tz), True
    return None, False


def _to_event(item: dict, tz):
    start, all_day = _parse_point(item.get("start") or {}, tz)
    end, _ = _parse_point(item.get("end") or {}, tz)
    if start is None:
        return None
    if end is None:
        end = start + (timedelta(days=1) if all_day else timedelta(hours=1))
    title = (item.get("summary") or "").strip() or "(no title)"
    return CalEvent(item.get("id", ""), title, start, end, all_day)
