# Calendar Reminder Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the two-lane voice translator with a single-user Google Calendar assistant: it shows the agenda, answers and adds events by voice, and gives proactive spoken and LED reminders.

**Architecture:** Pure-Python modules hold all calendar logic (parsing the model's intent, resolving dates, composing replies, scheduling reminders, wrapping the Google API) and are unit-tested with fakes. `backend/server.py` only routes HTTP to them and starts the scheduler thread. Gemma (the existing LiteRT session server) returns one JSON intent per request, called non-streaming from Python. The React kiosk becomes one `CalendarApp` view that reuses the existing recorder, STT, TTS and hardware-button polling.

**Tech Stack:** Python 3.12+ `http.server`, `google-api-python-client`, `google-auth-oauthlib`, pytest; React 18 + Vite; Playwright (pre-installed) for a UI smoke test; gpiozero.

**Spec:** `docs/superpowers/specs/2026-12-21-calendar-assistant-design.md`

## Global Constraints

- English only: STT `language: "en"`, TTS `lang=en`; `TRANSLATOR_PRELOAD_LANGUAGES` default `en`.
- Calendar endpoints answer loopback clients only (reuse `is_local_client` + the `Sec-Fetch-Site` check from `handle_kiosk_exit`), else 403.
- Token path `~/.config/whisplay-calendar/token.json`; client secrets `~/.config/whisplay-calendar/credentials.json`. Scope `https://www.googleapis.com/auth/calendar.events`.
- `CALENDAR_IDS` env (comma list, default `primary`). Events are created on the first id.
- `REMINDER_LEAD_MINUTES` default `10`; refresh every 5 min over the next 36 h; tick every 20 s.
- Reminder state file `/tmp/whisplay-reminder-state.json` (env `WHISPLAY_REMINDER_STATE_FILE`).
- Model output is never spoken; every spoken reply is built by Python templates.
- Every add is read back with weekday, month, day and time, e.g. `Added dentist, Friday December 26 at 3 PM.`
- Local time is the Pi's system timezone: `datetime.now().astimezone()`.
- Default event duration 60 minutes.
- Backend tests: `cd backend && python -m pytest tests -q`.

## Review Focus

1. "Add X Friday at 9am" spoken on Friday at 10am: the event goes to next Friday, never into the past (Task 1).
2. Gemma wraps the JSON in fences, adds prose or returns garbage: the reply is the "didn't catch that" template, never a 500 (Task 1, Task 4).
3. Wi-Fi drops or the token is revoked mid-day: the cache is kept, reminders still fire from it, the agenda shows "offline" (Task 3).
4. An event rescheduled in Google after it was cached: the old time is not announced; the new time is announced once (reminder key is `(id, start)`) (Task 3).
5. The button is pressed while a reminder banner is up: the reminder is dismissed and no recording starts; a reminder that arrives mid-recording waits until the reply has finished speaking (Task 6).

---

## File Structure

- Create `backend/calendar_model.py`: the `CalEvent` dataclass, intent parsing, date/range resolution, the system prompt, the per-request user message.
- Create `backend/calendar_replies.py`: spoken/displayed sentence templates.
- Create `backend/calendar_service.py`: the Google Calendar API wrapper. Create `backend/calendar_auth.py`: the one-time OAuth CLI.
- Create `backend/reminders.py`: `ReminderScheduler` (event cache, agenda, pending reminders, state file).
- Create `backend/calendar_assistant.py`: `answer(text, now, llm, service, scheduler)`, the request orchestrator.
- Modify `backend/server.py`: routes, scheduler thread, `en` preload default. Modify `backend/litert_session_server.py`: default system prompt.
- Modify `deploy/whisplay_plus_gpio.py`: blink while a reminder is pending.
- Create `frontend/src/CalendarApp.jsx`, `frontend/src/components/AgendaView.jsx`, `frontend/src/components/ReminderBanner.jsx`, `frontend/src/utils/calendarApi.js`. Modify `App.jsx`, `SettingsOverlay.jsx`, `style.css`. Delete `TranslatorApp.jsx`, `LanguageLane.jsx`.
- Tests: `backend/tests/test_*.py`, `backend/requirements-dev.txt` (pytest), `frontend/scripts/smoke.mjs`.

---

### Task 1: Event model, intent parsing and date resolution

**Files:**
- Create: `backend/calendar_model.py`, `backend/requirements-dev.txt` (`pytest`), `backend/tests/__init__.py` (empty), `backend/tests/conftest.py` (adds `backend/` to `sys.path`)
- Test: `backend/tests/test_calendar_model.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) CalEvent(id: str, title: str, start: datetime, end: datetime, all_day: bool)`. Datetimes are tz-aware; for all-day events `start` is local midnight.
  - `SYSTEM_PROMPT: str`, which defines exactly three JSON shapes:
    `{"action":"query","day":D,"part":P}`, `{"action":"add","title":T,"day":D,"time":"HH:MM","duration_min":N}`, `{"action":"unknown"}`, where `D` is one of `today|tomorrow|next|week|monday..sunday|YYYY-MM-DD` and `P` is one of `null|morning|afternoon|evening`. It includes 4–6 few-shot examples and the instruction to output JSON only.
  - `build_user_message(text: str, now: datetime) -> str`. Prefix: `Now: Sunday 2026-12-21 14:05 (UTC+08:00).` then `Request: <text>`.
  - `parse_intent(raw: str) -> dict`. Takes the first `{...}` object in `raw` (fences and prose tolerated) and validates its shape. Returns `{"action":"unknown"}` on any failure. `add` without a valid `time` becomes `{"action":"add_needs_time","title":...}`. `duration_min` is clamped to 5..720 and defaults to 60.
  - `resolve_day(day: str, now: datetime) -> date | None`. A weekday means today if it matches today, otherwise the next occurrence.
  - `resolve_range(day: str, part: str | None, now: datetime) -> tuple[datetime, datetime] | None`. `next` returns `(now, now+36h)`; `week` returns `(now, end of day now+6)`; parts are morning 06–12, afternoon 12–17, evening 17–23; otherwise the whole day.
  - `resolve_add_start(day: str, hhmm: str, now: datetime) -> datetime | None`. If the result is in the past: weekday specs get +7 days; `today`/`tomorrow`/explicit dates return `None`.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_calendar_model.py`, using `NOW = datetime(2026,12,25,10,0,tzinfo=timezone(timedelta(hours=8)))` (a Friday):
  - `test_parse_plain_json`: `parse_intent('{"action":"query","day":"tomorrow","part":null}') == {"action":"query","day":"tomorrow","part":None}`
  - `test_parse_fenced_and_prose`: `parse_intent('Sure!\n```json\n{"action":"add","title":"dentist","day":"friday","time":"15:00"}\n```')["duration_min"] == 60`
  - `test_parse_garbage_is_unknown`: for `"", "hello", '{"action":"delete"}', '{"action":"query","day":"someday"}'` the result is `{"action":"unknown"}`
  - `test_parse_add_without_time`: `parse_intent('{"action":"add","title":"gym","day":"today"}') == {"action":"add_needs_time","title":"gym"}`
  - `test_duration_clamped`: `duration_min` 0 → 5, 10000 → 720
  - `test_resolve_day_weekday_today_and_next`: `"friday"` → 2026-12-25, `"monday"` → 2026-12-28
  - `test_resolve_range_afternoon`: `("tomorrow","afternoon")` → 2026-12-26 12:00 to 17:00 (+08:00)
  - `test_resolve_range_next_and_week`: `next` = `(NOW, NOW+36h)`; `week` ends at 2026-12-31 23:59:59.999999
  - `test_add_weekday_in_past_rolls_a_week`: `resolve_add_start("friday","09:00",NOW)` → 2027-01-01 09:00
  - `test_add_today_in_past_is_none`: `resolve_add_start("today","09:00",NOW) is None`; `"2026-12-20"` also `None`
  - `test_bad_time_is_none`: `"25:00"` → `None`
  - `test_user_message_has_date_and_weekday`: `"Friday 2026-12-25 10:00" in build_user_message("x", NOW)`

- [ ] **Step 2: Run and see them fail.** Run: `cd backend && pip install -r requirements-dev.txt && python -m pytest tests/test_calendar_model.py -q`. Expected: `ModuleNotFoundError: calendar_model`.

- [ ] **Step 3: Implement `backend/calendar_model.py`** with the interfaces above. Use `json.JSONDecoder().raw_decode` starting at each `{` to find the first object.

- [ ] **Step 4: Run.** Expected: all pass.

- [ ] **Step 5: Commit** `backend/calendar_model.py backend/tests backend/requirements-dev.txt` with message "Add calendar intent parsing and date resolution".

### Task 2: Reply templates

**Files:** Create `backend/calendar_replies.py`; Test `backend/tests/test_calendar_replies.py`

**Interfaces:**
- Consumes: `CalEvent` (Task 1).
- Produces:
  - `spoken_time(dt) -> str`: `"3 PM"`, `"9:30 AM"`, `"noon"`.
  - `spoken_date(d: date, now: datetime) -> str`: `"today"`, `"tomorrow"`, else `"Friday December 26"`.
  - `describe_events(events: list[CalEvent], label: str, now) -> str`.
  - `describe_created(ev: CalEvent) -> str`.
  - Constants `UNKNOWN`, `NEEDS_TIME(title)`, `PAST_TIME`, `NOT_CONNECTED`, `OFFLINE`.

Exact copy:
- empty: `"Nothing on your calendar {label}."`
- 1–3 events: `"{label_cap} you have {n} event(s): {title} at {time}, ..."`; all-day events read `"{title}, all day"`.
- more than 3: list the first 3, then `"and {k} more."`
- created: `"Added {title}, {Weekday Month D} at {time}."` (always absolute, even for today)
- `UNKNOWN = "Sorry, I didn't catch that. Try: what's on tomorrow, or add dentist Friday at 3 PM."`
- `NEEDS_TIME = "What time should I add {title}? Try: add {title} Friday at 3 PM."`
- `PAST_TIME = "That time has already passed."`
- `NOT_CONNECTED = "Google Calendar isn't connected yet. Run calendar_auth.py on the device."`
- `OFFLINE = "I can't reach Google Calendar right now."`

- [ ] **Step 1: Write failing tests**: `test_spoken_time_variants` (15:00→"3 PM", 9:30→"9:30 AM", 12:00→"noon"); `test_describe_empty` (`"Nothing on your calendar tomorrow."`); `test_describe_two_events_with_all_day`; `test_describe_more_than_three` ends with `"and 2 more."`; `test_describe_created_uses_absolute_date` (`"Added dentist, Friday December 25 at 3 PM."` with NOW on that same Friday).
- [ ] **Step 2: Run**: `python -m pytest tests/test_calendar_replies.py -q`. Expected: import error.
- [ ] **Step 3: Implement** `backend/calendar_replies.py`.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit**: "Add calendar reply templates".

### Task 3: Google Calendar service, OAuth CLI, reminder scheduler

**Files:**
- Create: `backend/calendar_service.py`, `backend/calendar_auth.py`, `backend/reminders.py`
- Modify: `backend/requirements.txt` (add `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2`; pin the versions pip resolves)
- Test: `backend/tests/test_calendar_service.py`, `backend/tests/test_reminders.py`

**Interfaces:**
- Consumes: `CalEvent`.
- Produces:
  - `class NotAuthorized(Exception)`, `class CalendarUnavailable(Exception)`.
  - `CalendarService(token_path: Path, calendar_ids: list[str], api=None)`. `api` is an injectable object shaped like `googleapiclient.discovery.build("calendar","v3",...)`. When `None`, it is built lazily from the token, refreshing and re-saving it.
    - `is_authorized() -> bool` (the token file exists).
    - `list_events(start, end) -> list[CalEvent]`: merges all calendar ids, sorted by start, `singleEvents=True`, `orderBy="startTime"`, skips `status == "cancelled"`; title defaults to `"(no title)"`.
    - `create_event(title, start, duration_min) -> CalEvent`: on `calendar_ids[0]`, with `start/end.dateTime` as ISO with offset.
    - Raises `NotAuthorized` when there is no token or refresh fails with `RefreshError`; raises `CalendarUnavailable` for network/HTTP errors.
  - `calendar_auth.py main()`: `InstalledAppFlow.from_client_secrets_file(credentials, SCOPES).run_local_server(port=0, open_browser=True)`; writes the token with mode 0600 and prints the path. Flags `--credentials`, `--token`, `--no-browser` (prints the URL for SSH-tunnel use). Verify `google-auth-oauthlib`'s current `run_local_server` signature via Context7 first.
  - `ReminderScheduler(service, lead_minutes=10, state_path=Path, clock=lambda: datetime.now().astimezone())`:
    - `refresh() -> None`: caches `list_events(now, now+36h)`; sets `online`, `authorized`, `last_sync`. On exception it keeps the old cache and sets `online=False` (`authorized=False` for `NotAuthorized`).
    - `tick() -> None`: for each cached non-all-day event with `now <= start <= now+lead` whose key `(id, start)` hasn't been announced, appends it to pending and marks it announced. It drops pending events no longer in the cache or whose start changed. It writes the state file `{"pending": bool, "count": n, "updatedAt": ts}` atomically (tmp + replace, like `_write_state` in the GPIO bridge).
    - `pending() -> list[dict]` with `{"id","title","start"(ISO),"spoken"}`, where `spoken = "Reminder: {title} at {time}."`.
    - `dismiss(ids: list[str] | None) -> None` (`None` dismisses all; rewrites the state file).
    - `agenda() -> dict`: `{"authorized","online","lastSync","next": event|None,"today":[events]}`. `today` holds the remaining events (end > now) on today's date; `next` is the first non-all-day event with start ≥ now in the cache.
    - `cached_range() -> tuple[datetime, datetime] | None`.
    - `run_forever(stop: threading.Event)`: refresh every 300 s, tick every 20 s.

- [ ] **Step 1: Write failing service tests** with a `FakeApi` that records `events().list(...)` / `insert(...)` calls and returns canned items:
  - `test_list_merges_calendars_sorted_and_skips_cancelled`
  - `test_all_day_event_parsed` (`start.date` → `all_day=True`, local midnight)
  - `test_create_sends_offset_datetimes`: the insert body has `"dateTime": "2026-12-26T15:00:00+08:00"` and end +60 min; returns a `CalEvent`.
  - `test_missing_token_raises_not_authorized` (with `api=None`, path doesn't exist).
  - `test_http_error_raises_unavailable` (the fake's `execute` raises `OSError`).
- [ ] **Step 2: Write failing scheduler tests** with a `FakeService` and a mutable clock:
  - `test_reminder_fires_once_within_lead`: event at 10:08, clock 10:00, `tick()` twice → one pending; the state file has `"pending": true`.
  - `test_all_day_never_reminds`
  - `test_dismiss_clears_and_writes_state`
  - `test_refresh_failure_keeps_cache_and_marks_offline` (the service raises `CalendarUnavailable` on the second refresh; `agenda()["online"] is False`, events still present; `tick()` still fires the reminder)
  - `test_rescheduled_event_announced_at_new_time` (same id, start moved 10:08 → 11:08: after refresh and tick at 10:00 the pending list is empty; at 11:00 it fires)
  - `test_not_authorized_sets_flag`
  - `test_agenda_next_and_today`
- [ ] **Step 3: Run** `python -m pytest tests/test_calendar_service.py tests/test_reminders.py -q`. Expected: import errors.
- [ ] **Step 4: Implement** `calendar_service.py`, `reminders.py`, `calendar_auth.py`; add the dependencies and `pip install -r requirements.txt`.
- [ ] **Step 5: Run all backend tests.** Expected: pass. Also run `python backend/calendar_auth.py --help` and expect usage output.
- [ ] **Step 6: Commit**: "Add Google Calendar service, OAuth CLI and reminder scheduler".

### Task 4: Assistant orchestration and HTTP endpoints

**Files:**
- Create: `backend/calendar_assistant.py`
- Modify: `backend/server.py`, `backend/litert_session_server.py`
- Test: `backend/tests/test_calendar_assistant.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `answer(text: str, now: datetime, llm: Callable[[str], str], service: CalendarService, scheduler: ReminderScheduler) -> dict` returning `{"reply": str, "events": [event dicts], "created": event dict | None}`. Flow: empty text → `UNKNOWN`. Not authorized → `NOT_CONNECTED` (without calling the llm). Then `parse_intent(llm(build_user_message(text, now)))`. For `query`: resolve the range; call `service.list_events`; on `CalendarUnavailable`, fall back to the scheduler cache if the range lies inside `cached_range()`, else `OFFLINE`. For `add`: `resolve_add_start` (`None` → `PAST_TIME`) → `create_event` → `scheduler.refresh()` → `describe_created`. An `llm` exception → `UNKNOWN`.
  - `server.py`: `llm_complete(prompt: str) -> str` POSTs `{"model":..., "messages":[{"role":"user","content":prompt}], "stream": false}` to `http://127.0.0.1:9379/v1/chat/completions` (60 s timeout) and returns `choices[0].message.content`.
  - Routes (loopback-only, JSON):
    - `GET /api/calendar/agenda` → `scheduler.agenda()`
    - `POST /api/calendar/ask {text}` → `answer(...)`
    - `GET /api/reminders` → `{"pending": scheduler.pending()}`
    - `POST /api/reminders/dismiss {ids?}` → `{"status":"ok"}`

    Event dicts: `{"id","title","start","end","allDay","time"}`, where `time` is the `spoken_time` value or `"All day"`.
  - At startup, `__main__` builds `CalendarService` from the env and the constraints paths, then starts `scheduler.run_forever` on a daemon thread before `serve_forever`. `TRANSLATOR_PRELOAD_LANGUAGES` defaults to `"en"`.
  - `litert_session_server.py`: rename the env var to `ASSISTANT_SYSTEM_PROMPT`; its default is `calendar_model.SYSTEM_PROMPT` (import via a `sys.path` insert of the script dir).

- [ ] **Step 1: Write failing tests** with fake llm/service/scheduler:
  - `test_query_tomorrow_lists_events` (the llm returns a query JSON; the reply comes from `describe_events`; `list_events` gets the tomorrow range)
  - `test_add_creates_and_reads_back` (`created` is set; the reply starts with `"Added dentist, "`; `scheduler.refresh` is called)
  - `test_add_in_past_does_not_create`
  - `test_garbage_llm_output_is_unknown_reply` (and `create_event` is never called)
  - `test_llm_exception_is_unknown_reply`
  - `test_not_authorized_skips_llm`
  - `test_offline_query_uses_cache_inside_window` / `test_offline_query_outside_window_says_offline`
- [ ] **Step 2: Run** `python -m pytest tests/test_calendar_assistant.py -q`. Expected: import error.
- [ ] **Step 3: Implement** `calendar_assistant.py`, then the routes and startup changes in `server.py` and the prompt change in `litert_session_server.py`.
- [ ] **Step 4: Run all backend tests.** Expected: pass.
- [ ] **Step 5: Route smoke test** without models: start the server with `TRANSLATOR_PRELOAD_LANGUAGES=` and `TRANSLATOR_PORT=3999` and no token. Then:
  - `curl -s localhost:3999/api/calendar/agenda` → `"authorized": false`
  - `curl -s -XPOST localhost:3999/api/calendar/ask -d '{"text":"what is on tomorrow"}'` → the `NOT_CONNECTED` reply
  - `curl -s localhost:3999/api/reminders` → `{"pending": []}`

  Stop the server.
- [ ] **Step 6: Commit**: "Wire calendar assistant endpoints and reminder thread".

### Task 5: LED blinks while a reminder is pending

**Files:** Modify `deploy/whisplay_plus_gpio.py`; Test `backend/tests/test_gpio_reminder.py`

**Interfaces:**
- Produces: `reminder_pending(path: Path, now: float) -> bool` in `whisplay_plus_gpio.py`. True when the file parses, `pending` is true, and `updatedAt` is within 120 s. The main loop: while not pressed and a reminder is pending, toggle the LEDs every 0.25 s; otherwise keep the existing 2 s heartbeat. Read the file at most once per 0.5 s. `WHISPLAY_REMINDER_STATE_FILE` overrides the path.

- [ ] **Step 1: Write failing tests** (import the module via `importlib` from `deploy/`; it must not import gpiozero at module import): fresh pending → True; stale (200 s) → False; missing file → False; invalid JSON → False.
- [ ] **Step 2: Run.** Expected: fail (no function).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass. Also `python -c "import ast;ast.parse(open('deploy/whisplay_plus_gpio.py').read())"`.
- [ ] **Step 5: Commit**: "Blink Whisplay LED while a calendar reminder is pending".

### Task 6: CalendarApp kiosk UI

**Files:**
- Create: `frontend/src/CalendarApp.jsx`, `frontend/src/components/AgendaView.jsx`, `frontend/src/components/ReminderBanner.jsx`, `frontend/src/utils/calendarApi.js`, `frontend/scripts/smoke.mjs`
- Modify: `frontend/src/App.jsx` (render `CalendarApp`; drop lane/language config and the LLM connection test), `frontend/src/components/SettingsOverlay.jsx` (remove language and keyboard-mode controls; keep volume, theme, exit), `frontend/style.css`, `frontend/index.html` title, `frontend/package.json` (add the script `"smoke": "node scripts/smoke.mjs"`)
- Delete: `frontend/src/TranslatorApp.jsx`, `frontend/src/components/LanguageLane.jsx`, and any helpers left unused in `utils/api.js` (keep `transcribeAudio`, `extractSpeechChunks`, `splitTextIntoSpeechChunks`)

**Interfaces:**
- Consumes: the Task 4 routes and payloads; `useAudioRecorder`, `transcribeAudio(b64, "en")`, `playBlip`, `Visualizer`, the `/api/tts?text=&lang=en` WAV.
- Produces (`calendarApi.js`): `fetchAgenda()`, `askCalendar(text)`, `fetchReminders()`, `dismissReminders(ids)`, `speak(text, sessionRef)`. `speak` reuses the existing chunked TTS chain logic moved out of `TranslatorApp` and resolves when playback ends.

Behaviour:
- Agenda polls every 30 s and refreshes after an add. The layout shows a clock (HH:MM, weekday date), then NEXT (title in large type, time, "in 25 min" / "now"), then the today list. The status line shows `Offline · last sync 10:42` or `Not connected — run calendar_auth.py`. The layout fits 480×320 and 320×480.
- Push-to-talk: holding `z` or the hardware button (`/api/hardware` polling, carried over unchanged) records. On release: STT (en) → shows `“{transcript}”` → `askCalendar` → shows the reply → `speak(reply)`. States: `idle | listening | thinking | speaking`.
- Reminders poll every 10 s. A new id (not shown before) is queued. When the state is `idle`, the banner shows; `playBlip("reminder")` (add the type to `audio-blip.js`) plays, then `speak(spoken)`. If not dismissed, the device re-speaks once 120 s later. While the banner is up, a button or `z` press calls `dismissReminders(ids)`, hides the banner and does not start a recording.

- [ ] **Step 1: Write the smoke test** `frontend/scripts/smoke.mjs`. It uses Playwright Chromium with `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream` against `vite preview --port 4173`. `page.route` mocks:
  - `/api/calendar/agenda` (one next event "Standup")
  - `/api/stt` → `{text:"what's on tomorrow"}`
  - `/api/calendar/ask` → `{reply:"Nothing on your calendar tomorrow.",events:[],created:null}`
  - `/api/tts` → a 0.1 s silent WAV
  - `/api/reminders` → empty at first, then `[{id:"r1",title:"Dentist",start:...,spoken:"Reminder: Dentist at 3 PM."}]` after a flag flips
  - `/api/reminders/dismiss` (records calls)
  - `/api/hardware` → `{enabled:false}`

  Assertions, which print `SMOKE OK` and exit 0, or exit 1 with the failure:
  - (a) text `Standup` is visible
  - (b) after keydown `z`, waiting 800 ms, keyup `z`, the text `Nothing on your calendar tomorrow.` appears
  - (c) after the reminder flag flips, `Dentist` appears in `.reminder-banner` within 12 s
  - (d) after pressing `z`, the dismiss route was called with `["r1"]`, the banner is gone, and `/api/stt` was not called a second time
  - (e) at viewport 480×320 `document.documentElement.scrollWidth <= 480`
- [ ] **Step 2: Run** `cd frontend && npm run build && npm run smoke`. Expected: fails (the app is still the translator).
- [ ] **Step 3: Implement** the files above.
- [ ] **Step 4: Run** `npm run build && npm run smoke`. Expected: `SMOKE OK`. Take a 480×320 screenshot at deviceScaleFactor 1 and inspect it for overflow or clipping.
- [ ] **Step 5: Commit**: "Replace translator UI with calendar assistant view".

### Task 7: Docs and deployment

**Files:** Modify `README.md`, `WHISPLAY-PLUS-SETUP.md`, `deploy/whisplay-plus.env`, `deploy/gemma-translator.service` (env only, keep the unit name), `setup.sh` (install `requirements-dev.txt` only when `--dev`)

- [ ] **Step 1:** README: rewrite the intro and features for the calendar assistant; replace the Keyboard Shortcuts section with: hold Z / button to talk, Z / button dismisses a reminder. Add a "Connect Google Calendar" section:
  1. In Google Cloud, create a project and enable the Calendar API.
  2. Set up the OAuth consent screen (External, add yourself as a test user).
  3. Create an OAuth client of type Desktop and download it as `~/.config/whisplay-calendar/credentials.json`.
  4. Run `venv/bin/python backend/calendar_auth.py` on the Pi desktop, or with `--no-browser` over `ssh -L`.
  5. Restart the service.

  Note that apps in "Testing" publishing status get refresh tokens that expire after 7 days; publishing the app (unverified is fine for personal use) avoids weekly re-auth. Verify this claim against Google's current docs before writing it. Document `CALENDAR_IDS` and `REMINDER_LEAD_MINUTES`.
- [ ] **Step 2:** `WHISPLAY-PLUS-SETUP.md`: add a calendar step after deployment that links the README section; set `TRANSLATOR_PRELOAD_LANGUAGES=en` in `deploy/whisplay-plus.env`.
- [ ] **Step 3: Verify:** `grep -rn "lane1Language\|TranslatorApp\|LanguageLane" frontend/src` returns nothing; all backend tests pass; `npm run build && npm run smoke` prints `SMOKE OK`.
- [ ] **Step 4: Commit**: "Document Google Calendar setup for the assistant".

## Manual check on the Pi (after all tasks)

Run calendar_auth, restart, then:
- Ask "what's on tomorrow".
- Say "add test event today at <now+15 min>" and confirm it appears on your phone.
- Wait for the chime, the spoken reminder and the fast LED blink; press the button and check that the LED returns to the heartbeat.
- Turn Wi-Fi off: the agenda shows offline and the reminders for cached events still fire.
