# Calendar Reminder Assistant: Design

Date: 2026-12-21
Status: approved (approach and design approved in conversation)

## Intent

Turn the Whisplay translator (Raspberry Pi 5, Whisplay Plus screen, one
push-to-talk button, speaker, LED) into a small desk/doorway device that keeps
the owner aware of their Google Calendar: it shows what's next, answers spoken
questions about the schedule, adds events by voice, and announces upcoming
events on its own, without the owner reaching for a phone.

## Goals

- Show the next event (large type) and the rest of today's events on the screen.
- Hold the button and ask: "what's on tomorrow?", "what's next?", "am I free Friday afternoon?"
  The device reads the answer aloud and shows it on screen.
- Hold the button and say "add dentist Friday at 3pm": the event is created on
  the owner's Google Calendar, and the device confirms it aloud with the
  resolved date and time ("Added dentist, Friday December 26 at 3 PM").
- Proactive reminders: about 10 minutes before a timed event starts, play a
  chime, speak the event title and time, and blink the LED until the owner
  presses the button.

## Non-goals (v1)

- Translation. All translation UI and prompts are removed.
- Editing, moving, or deleting events by voice.
- Languages other than English (STT/TTS stay on the `en` models only).
- Multiple Google accounts, shared-calendar management, invitations/RSVP.
- Spoken reminders for all-day events. They are shown on the agenda only.

## Anti-goals

- Silently creating an event at the wrong date or time. Every add is read back
  aloud with the absolute date and time it resolved to.
- Missing a reminder while the device has power. Reminders keep working from
  cached events through short network outages.
- Exposing the owner's calendar or Google token to the LAN. Calendar endpoints
  answer only local (loopback) clients, as `/api/kiosk/exit` does today.

## Constraints

- Speech-to-text, the language model, and text-to-speech stay on the device: Moonshine STT/TTS and
  Gemma 4 E2B on LiteRT-LM. Only calendar data uses the network (Wi-Fi).
- Gemma E2B is small. Parsing a request into a structured action must be
  narrow: a fixed JSON schema, with the current date, time, and timezone in every
  request. Date arithmetic is done in Python, not by the model.
- Google OAuth on a kiosk with no keyboard. Google's "limited-input device"
  flow is believed not to allow Calendar scopes (to verify during
  planning). The fallback is a one-time desktop (loopback) OAuth run on the
  Pi's desktop or over an SSH tunnel, using a Desktop-type OAuth client from
  the owner's own Google Cloud project.

## Approaches considered

1. **Device-only calendar.** Fully offline and private, but doesn't sync with the
   owner's phone. Rejected.
2. **Read-only calendar feed link (ICS).** No sign-in, but events added by voice
   can't reach the phone. Rejected.
3. **Google Calendar API with OAuth (chosen).** Shows the owner's real events,
   and voice-added events sync to their phone. Costs: network dependency, a one-time sign-in setup.

## Design

Built on the existing pipeline: `backend/server.py` (HTTP API, STT/TTS),
`backend/litert_session_server.py` (persistent Gemma session),
`frontend/` (React kiosk UI), `deploy/whisplay_plus_gpio.py` (button/LED bridge).

### Backend

- **`backend/calendar_service.py`** (new): wraps the Google Calendar API
  (`google-api-python-client`, `google-auth-oauthlib`). It loads the OAuth token from
  `~/.config/whisplay-calendar/token.json`, refreshes it automatically,
  lists events in a time range, and creates a timed event. Calendar: `primary` by default,
  overridable by env var `CALENDAR_IDS`.
- **`backend/calendar_auth.py`** (new): a one-time CLI that runs the loopback OAuth flow
  from `credentials.json` and writes the token. Documented in the setup guide.
- **Event cache + reminder scheduler**: a background thread in `server.py`
  refreshes events for the next 36 hours every 5 minutes into memory. Every
  20 seconds it checks for timed events starting within `REMINDER_LEAD_MINUTES`
  (default 10) that haven't yet been announced, and marks them as pending
  reminders. It keeps the set of announced event IDs in memory, so after a
  restart, an event already inside the window is announced once more.
- **Pending-reminder LED signal**: the scheduler writes a small state file
  (`/tmp/whisplay-reminder-state.json`). `whisplay_plus_gpio.py` reads it and
  blinks the LED while a reminder is pending, instead of its idle heartbeat.
- **Intent parsing**: the Gemma system prompt changes from translation to an
  extractor that outputs one JSON object:
  `{"action": "query", "range": "today|tomorrow|next|week|<weekday>|<YYYY-MM-DD>"}`
  or `{"action": "add", "title": "...", "date": "YYYY-MM-DD", "time": "HH:MM", "duration_min": 60}`
  or `{"action": "unknown"}`. Each user message is prefixed with the current
  local date, weekday, time, and timezone. Python validates the JSON and
  resolves relative ranges. Non-streaming completion. The model's output is never spoken directly.
- **Endpoints** (all loopback-only):
  - `GET /api/calendar/agenda`: next event and today's remaining events, plus
    an online/offline flag and the last sync time.
  - `POST /api/calendar/ask` `{text}`: parse the request with Gemma, run it against
    the cache or the API, and return `{reply, events?, created?}`, where `reply`
    is a short sentence to speak, composed in Python from templates.
  - `GET /api/reminders`: pending reminders. `POST /api/reminders/dismiss`.

### Frontend

- Replace `TranslatorApp` with `CalendarApp`: a single view with the clock, the
  next event (title, start time, "in 25 min"), and today's remaining events
  below it. The status line shows offline or not-signed-in states. Responsive
  for the Whisplay screen, keeping the existing theme color and retro style.
- Holding the button (GPIO polling via `/api/hardware`, and the `z` key) records
  audio, then calls `/api/stt` (en), then `/api/calendar/ask`. The device
  shows the transcript and the reply, and speaks the reply through `/api/tts`
  (en), reusing the existing chunked TTS playback.
- Polls `/api/reminders` every 10 s. When a new reminder arrives, it plays the
  chime (`audio-blip`), speaks "Reminder: <title> at <time>", and shows a
  full-screen banner. A button press while a reminder is shown dismisses it
  instead of starting a recording. If a reminder isn't dismissed, the device
  repeats the announcement once, 2 minutes later.
- The settings overlay drops the language and keyboard-lane options and keeps
  volume and theme. Language revolvers and lanes are removed.

### Deployment

- Add the Google client libraries to `backend/requirements.txt`.
- `WHISPLAY-PLUS-SETUP.md` and `README.md` gain a "Connect Google Calendar" section:
  create the OAuth client, copy `credentials.json`, run `calendar_auth.py`.
- `TRANSLATOR_PRELOAD_LANGUAGES` defaults to `en` only.

## Left to the builder

- File and component naming, and the exact layout and type sizes on screen.
- The exact Gemma prompt wording and few-shot examples, tuned against a small
  test set of spoken requests (pure-Python tests for range resolution and JSON
  validation; prompt checked by hand on the Pi).
- Whether to keep translation code in git history only (expected) or behind a flag (not required).
