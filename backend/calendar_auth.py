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

"""One-time Google sign-in for the calendar assistant.

Run on the Pi desktop (a browser opens), or over SSH with
`ssh -L 8080:localhost:8080 pi@<device>` and --no-browser, then open the
printed URL on your computer.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from calendar_service import (  # noqa: E402
    DEFAULT_CREDENTIALS_PATH,
    DEFAULT_TOKEN_PATH,
    SCOPES,
    save_token,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Connect the calendar assistant to Google Calendar.")
    parser.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS_PATH,
                        help=f"OAuth client JSON (Desktop app). Default: {DEFAULT_CREDENTIALS_PATH}")
    parser.add_argument("--token", type=Path, default=DEFAULT_TOKEN_PATH,
                        help=f"Where to save the token. Default: {DEFAULT_TOKEN_PATH}")
    parser.add_argument("--port", type=int, default=8080,
                        help="Local port for the sign-in redirect (default 8080).")
    parser.add_argument("--no-browser", action="store_true",
                        help="Print the sign-in URL instead of opening a browser (for SSH).")
    args = parser.parse_args(argv)

    if not args.credentials.exists():
        print(f"OAuth client file not found: {args.credentials}", file=sys.stderr)
        print("Create a Desktop OAuth client in Google Cloud and download it there.", file=sys.stderr)
        return 1

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(args.credentials), SCOPES)
    creds = flow.run_local_server(port=args.port, open_browser=not args.no_browser)
    save_token(creds, args.token)
    print(f"Google Calendar connected. Token saved to {args.token}")
    print("Restart the assistant service to pick it up.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
