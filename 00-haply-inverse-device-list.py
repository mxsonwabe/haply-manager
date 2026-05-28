"""List all connected Haply Inverse devices.

Without a session selector, GET /devices returns every ready device with
raw device-space coordinates.  With a session selector the response is
filtered to devices owned by that session and coordinates are converted
to the session's application space (basis, mount, workspace applied).

Usage:
  python 00-haply-inverse-device-list.py                                 # all detected devices (device space)
  python 00-haply-inverse-device-list.py --session :-1                    # last session's view
  python 00-haply-inverse-device-list.py --session :my_profile:0          # specific session by profile
  python 00-haply-inverse-device-list.py --session 'co.haply.hub::*:0'    # wildcard profile (first match)
  python 00-haply-inverse-device-list.py --session '#42'                  # specific session by numeric id
"""

import argparse
import json

import requests


BASE_URL = "http://localhost:10001"


SESSION_HELP = (
    "Session selector. Formats:\n"
    "  :profile:instance   by profile name (e.g. ':my_profile:0')\n"
    "  pattern:instance    glob wildcard in profile (e.g. 'co.haply.hub::*:0')\n"
    "                      '*' matches any sequence, '?' one character\n"
    "  #session_id         by numeric id (e.g. '#42' — quote in shells to escape '#')\n"
    "  :-1                 the last active session\n"
    "  :0                  the first session\n"
    "If omitted, tutorial 00 lists all detected devices in raw device space."
)


def print_devices(label, devices):
    if not devices:
        print(f"  No {label} found")
        return
    print(f"  {label} ({len(devices)}):")
    for device in devices:
        if isinstance(device, str):
            print(f"    - {device}")
        else:
            print(f"    - {device.get('device_id', '?')}:")
            print(json.dumps(device, indent=6))


def parse_args():
    parser = argparse.ArgumentParser(
        description="List connected Haply Inverse devices via the HTTP API.",
        formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--session", type=str, default="", help=SESSION_HELP)
    parser.add_argument(
        "--host", type=str, default=BASE_URL,
        help=f"Service base URL (default: {BASE_URL})")
    return parser.parse_args()


def main():
    args    = parse_args()
    session = args.session or None

    url = f"{args.host}/devices"
    if session:
        # Percent-encode `#` so selectors like `#42` aren't stripped as URL fragments.
        url += f"?session={session.replace('#', '%23')}"
        print(f"Querying devices for session '{session}' (application space)\n")
    else:
        print("Querying all detected devices (device space)\n")

    r = requests.get(url, timeout=3)
    r.raise_for_status()
    data = r.json()

    if isinstance(data, dict) and "data" in data:
        data = data["data"]

    sess = data.get("session", {})
    if sess:
        sid = data.get("session_id", sess.get("session_id", "?"))
        profile = sess.get("config", {}).get("profile", {}).get("name", "—")
        print(f"  Session #{sid}  profile: {profile}\n")

    print_devices("Inverse3", data.get("inverse3"))
    print_devices("Wired Verse Grip", data.get("verse_grip"))
    print_devices("Wireless Verse Grip", data.get("wireless_verse_grip"))


if __name__ == "__main__":
    main()
