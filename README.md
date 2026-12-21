# Gemma Calendar Assistant

> **Raspberry Pi 5 + Whisplay Plus + PiSugar 3 Plus** · [Hardware and software installation guide](WHISPLAY-PLUS-SETUP.md)

A small desk or doorway device that keeps you on top of your Google Calendar. It shows what's next, answers spoken questions about your schedule, adds events by voice, and announces upcoming events on its own. It is adapted from the on-device Gemma Translator, built with the assistance of [Google Antigravity](https://antigravity.google/) and powered by [Gemma 4](https://ai.google.dev/gemma/docs/core) and [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-lm). Speech-to-text and text-to-speech use [Moonshine](https://github.com/moonshine-ai/moonshine).

## Features

- **Agenda at a glance**: The screen shows the clock, your next event in large type, and the rest of today's events.
- **Ask by voice**: Hold the button and say "what's on tomorrow?", "what's next?" or "am I free Friday afternoon?". The answer is shown and read aloud.
- **Add by voice**: "Add dentist Friday at 3pm" creates the event on your Google Calendar, then reads back the exact date and time it used ("Added dentist, Friday December 26 at 3 PM").
- **Reminders**: About 10 minutes before a timed event, the device chimes, speaks the event and blinks the LED until you press the button. If you don't, it repeats once after 2 minutes.
- **On-device speech and language model**: Speech recognition, Gemma and speech synthesis run locally on the Pi. Only calendar data uses the network. Reminders keep working from cached events through short Wi-Fi outages.

## Prerequisites

- Python 3.12+ (Raspberry Pi OS Trixie provides Python 3.13)
- Node.js 18+ (20 LTS recommended) & npm — installed automatically by `deploy-pi.sh` on Raspberry Pi OS / Debian
- Linux or macOS

## Required Hardware

- **Compute**: Raspberry Pi 5 with 8GB RAM
- **Audio Input**: Microphone or USB audio capture interface
- **Audio Output**: Speaker or headphone output device
- **Display**: Display monitor or touchscreen (e.g., 480x320 kiosk display)

<img width="3024" height="1672" src="https://storage.googleapis.com/experiments-uploads/gemma-translator/gemma-translator-cad.gif" />

## Setup Instructions

1. **Make Scripts Executable**
   Ensure the setup, download, start, and deployment scripts have execute permissions:
   ```bash
   chmod +x setup.sh download_model.sh start.sh deploy-pi.sh
   ```

2. **Install Dependencies**
   Run the setup script to create a Python virtual environment (`venv`) and install all required packages:
   ```bash
   ./setup.sh
   ```

3. **Download the Model**
   Run the model downloader script to fetch the `gemma4-e2b` model from Hugging Face and import it into LiteRT-LM:
   ```bash
   ./download_model.sh
   ```

4. **Connect Google Calendar** (see [below](#connect-google-calendar))

## Connect Google Calendar

The assistant uses your own Google Cloud project to sign in to your calendar. Google's sign-in for TVs and other limited-input devices doesn't allow Calendar access, so you sign in once with a browser instead.

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and enable the **Google Calendar API**.
2. Configure the **OAuth consent screen** (Google Auth Platform): user type **External**, and add your Google account as a test user.
3. Under **Audience**, choose **Publish app**. Apps left in *Testing* get sign-ins that expire after 7 days, which would make you re-connect every week. For personal use you don't need verification: you'll see an "unverified app" warning when you sign in, which you can accept for your own project.
4. Create an **OAuth client ID** of type **Desktop app**, download its JSON, and save it on the Pi as `~/.config/whisplay-calendar/credentials.json`.
5. Sign in, either:
   - on the Pi's desktop: `venv/bin/python backend/calendar_auth.py` (a browser opens), or
   - from your computer over SSH: `ssh -L 8080:localhost:8080 <user>@<pi-address>`, then run `venv/bin/python backend/calendar_auth.py --no-browser` on the Pi and open the printed URL on your computer.
6. Restart the assistant (`sudo systemctl restart gemma-translator.service`, or rerun `./start.sh`).

The token is saved to `~/.config/whisplay-calendar/token.json` (readable only by you). Until it exists, the screen shows "Not connected — run calendar_auth.py".

Optional settings (environment variables for the service):

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `CALENDAR_IDS` | `primary` | Comma-separated calendar IDs to show. New events go to the first one. |
| `REMINDER_LEAD_MINUTES` | `10` | How many minutes before an event to announce it. |

All-day events are shown on the agenda but are not announced.

## Running the Application

Start all services (LiteRT-LM, the Python API server, and the Vite Web UI) in development mode:
```bash
./start.sh
```

To run in production mode (skipping Vite dev server and serving compiled UI assets from `frontend/dist/` via `backend/server.py` on port 3000):
```bash
./start.sh --prod
```

The application will be accessible at:
- **Web UI (Dev)**: `http://localhost:5173`
- **Web UI (Prod) / API server**: `http://localhost:3000`
- **LiteRT-LM**: `http://localhost:9379`

### Warm-model behavior

At startup, `backend/litert_session_server.py` loads Gemma and creates one
persistent conversation with the calendar system prompt already in the KV
cache. Gemma only turns each spoken request into a small JSON action; dates,
times and the spoken replies are worked out in Python
(`backend/calendar_model.py`, `backend/calendar_replies.py`). The Python API
loads the English STT/TTS models before it begins accepting requests and
refreshes upcoming events from Google every 5 minutes.

The main Raspberry Pi tuning variables are:

```bash
TRANSLATOR_PRELOAD_LANGUAGES=en
TRANSLATOR_SPEECH_MODEL_CACHE_SIZE=2
LITERT_MAX_NUM_TOKENS=4096
LITERT_RESET_AT_TOKENS=3200
```

The persistent conversation is recreated automatically at the reset threshold
to prevent an unbounded KV cache.

### Accessing the UI from another device

The Web UI listens on all network interfaces by default. Connect a phone,
tablet, or computer to the same local network as the device, find the
device's IP address, and open:

- **Production / appliance deployment:** `http://<device-ip>:3000`
- **Development mode:** `http://<device-ip>:5173`

For example, if the device's address is `192.168.1.42`, open
`http://192.168.1.42:3000`. On Raspberry Pi OS, the address can be found with
`hostname -I`.

The bind address and ports can be overridden when needed:

```bash
TRANSLATOR_HOST=0.0.0.0 TRANSLATOR_PORT=3000 ./start.sh --prod
TRANSLATOR_WEB_PORT=5173 ./start.sh
```

Calendar data is served only to the browser on the device itself: from another
device the page loads, but the agenda, voice requests and reminders are refused.

Set `TRANSLATOR_HOST=127.0.0.1` to disable LAN access. This feature is intended
for trusted local networks; it does not expose the service through a router or
the public internet. Remote browsers can view and control the UI, but microphone
capture may require HTTPS because of browser security rules.

## Raspberry Pi Appliance Deployment

To deploy as a permanent systemd kiosk service on a Raspberry Pi 5 (8GB):
```bash
./deploy-pi.sh
```
This automated script installs Debian audio/venv packages, sets up the Python environment, builds production UI assets, downloads the LiteRT model, registers the systemd unit from `deploy/gemma-translator.service`, and configures LXDE GUI autostart (`~/.config/lxsession/rpd-x/autostart`) to launch Chromium in kiosk mode pointing to `http://localhost:3000`.

For Whisplay Plus hardware, follow the [Raspberry Pi 5 + Whisplay Plus + PiSugar 3 Plus installation guide](WHISPLAY-PLUS-SETUP.md). It covers assembly, the Whisplay Plus driver, battery management, and deployment with `./deploy-whisplay-plus.sh`.

## Project Structure

- `frontend/` - React (Vite) web frontend (`index.html`, `src/`, styles, and Vite configuration). `npm run build && npm run smoke` runs a headless UI smoke test.
- `backend/` - Python API server for Moonshine STT/TTS, the Google Calendar integration and reminder scheduler, and the persistent LiteRT-LM service. Tests live in `backend/tests/` (`pip install -r backend/requirements-dev.txt`, then `cd backend && python -m pytest tests`).
- `deploy/` - Parameterizable systemd service unit template (`gemma-translator.service`).
- `stl/` - STL files for 3D printing the hardware case.
- `setup.sh` - Automates Python virtual environment creation and dependency installation.
- `download_model.sh` - Fetches the required LiteRT model.
- `start.sh` - Multi-process launcher supporting `--prod` and development modes.
- `deploy-pi.sh` - One-command Raspberry Pi automated deployment script.

## Controls

| Control | Action |
| :--- | :--- |
| **Hold the Whisplay button** or **hold Z** | Record a question or an "add" request; release to send it. |
| **Press the button** or **Z** while a reminder is showing | Dismiss the reminder (no recording starts). |
| **⚙ (top right)** | Settings: system volume, theme color, exit the kiosk. |

The RGB LED blinks slowly while idle, blinks fast while a reminder is waiting, and stays lit while you hold the button.

## Credits
Made by a small team at [Google Creative Lab](https://github.com/googlecreativelab):
- [Alan Yam](https://github.com/alanvww)
- [Shashwath Santosh](https://x.com/shashwth)
- [Dan Motzenbecker](https://github.com/dmotz)

## Disclaimer

This is not an officially supported Google product. This project is not
eligible for the [Google Open Source Software Vulnerability Rewards
Program](https://bughunters.google.com/open-source-security).
