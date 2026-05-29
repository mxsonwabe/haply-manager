"""
versegrip_keepalive.py  (v2 — aggressive keepalive)
=====================================================
Keeps Wireless VerseGrip styluses awake by sending high-frequency
probe_orientation commands AND by reacting immediately to device-sleep
events with a rapid wake burst.

Why the v1 script didn't work
------------------------------
probe_orientation DOES cause the dongle to send an RF wake packet to the
stylus — this was confirmed by seeing devices wake up automatically after
the probe runs, without any button press. HOWEVER, the stylus has a
hardware inactivity timer of ~2-3 seconds. With a 2-second probe interval,
there's often a gap long enough for the stylus to fall back asleep.

The fix: probe every 250ms (configurable) so the RF keepalive fires
continuously. On any device-sleep event, fire a rapid burst of 10
extra probes within 500ms to "shock" the device back awake.

Requirements:
    pip install websockets

Usage:
    python versegrip_keepalive.py

    # Faster polling (more aggressive, default is 250ms):
    python versegrip_keepalive.py --interval 0.1

    # Slower if you notice "session-probe-dropped" warnings in the output:
    python versegrip_keepalive.py --interval 0.5

How to inspect available HTTP endpoints
-----------------------------------------
The Haply Inverse Service exposes a Swagger UI at:
    http://localhost:10000
Open that in your browser to see all REST API endpoints. There may be an
undocumented wake endpoint not covered in the public docs. Look for anything
under /wireless_verse_grip/{id}/ — if you find a wake endpoint, add it to
the try_http_wake() function below.

Notes
------
- The `rate/websocket/zoh_window_ms` service setting suppresses probes
  sent faster than its window. If you see "session-probe-dropped" warnings
  in the events output, increase --interval slightly.
- When your Unity app is actively running and sending set_cursor_force /
  set_cursor_position every frame, it keeps the full RF chain alive and
  this script is not needed. This script is for idle periods.
"""

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime

try:
    import websockets
except ImportError:
    print("ERROR: 'websockets' library not found.")
    print("Please install it:  pip install websockets")
    sys.exit(1)

# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_HOST = "localhost"
SIMULATION_PORT = 10001
EVENTS_PORT = 10020
HTTP_PORT = 10000  # REST API / Swagger UI at http://localhost:10000

# Number of rapid-fire probes to send when a device-sleep event is caught.
WAKE_BURST_COUNT = 10
WAKE_BURST_DELAY_S = 0.05  # 50ms between burst probes (= 200ms total burst)

# ── Shared state ──────────────────────────────────────────────────────────────

# This dict maps device_id → asyncio.Event.
# When the event listener sees a device-sleep event, it sets the event.
# The main loop reads it and fires a burst.
sleep_events: dict[str, asyncio.Event] = defaultdict(asyncio.Event)

# ── Helpers ───────────────────────────────────────────────────────────────────


def log(message: str):
    now = datetime.now().strftime("%H:%M:%S.%f")[:-3]  # HH:MM:SS.mmm
    print(f"[{now}] {message}")


def build_probe_message(device_ids: list[str]) -> str:
    """
    Build the combined keepalive message.

    We send probe_orientation for each wireless VerseGrip.
    This causes the Inverse Service to request fresh state from the dongle,
    which in turn sends an RF keepalive to the stylus.
    """
    entries = [
        {"device_id": did, "commands": {"probe_orientation": {}}} for did in device_ids
    ]
    return json.dumps({"wireless_verse_grip": entries})


def extract_verse_grip_info(inventory: dict) -> list[dict]:
    """Pull awake/battery status from the initial inventory."""
    grips = []
    for entry in inventory.get("wireless_verse_grip", []):
        device_id = entry.get("device_id", "unknown")
        status = entry.get("status", {})
        state = entry.get("state", {})
        grips.append(
            {
                "device_id": device_id,
                "awake": status.get("awake"),
                "ready": status.get("ready"),
                "battery_level": state.get("battery_level"),
            }
        )
    return grips


def format_battery(level) -> str:
    if level is None:
        return "?"
    return f"{int(level * 100)}%"


def format_awake(awake) -> str:
    if awake is True:
        return "✅ awake"
    if awake is False:
        return "😴 sleeping"
    return "❓ unknown"


# ── Main keepalive loop ───────────────────────────────────────────────────────


async def keepalive_loop(device_ids: list[str], interval: float, ws):
    """
    Core loop: send probe_orientation at the configured interval,
    and immediately fire a burst whenever a sleep event is detected.

    Parameters:
        device_ids  — list of wireless VerseGrip device IDs to keep awake
        interval    — seconds between normal probes
        ws          — already-open WebSocket connection
    """
    probe_msg = build_probe_message(device_ids)
    burst_msg = build_probe_message(
        device_ids
    )  # same message, just renamed for clarity
    tick = 0
    wake_counts = defaultdict(int)  # how many times each device was woken

    log(f"Keepalive active for devices: {device_ids}")
    log(
        f"Probe interval: {interval}s  |  Burst on sleep: {WAKE_BURST_COUNT} × {WAKE_BURST_DELAY_S}s"
    )
    log("─" * 50)

    while True:
        tick += 1

        # ── Check if any device fired a sleep event ─────────────────────────
        # sleep_events is populated by the concurrent event_listener coroutine.
        sleeping_devices = [did for did, ev in sleep_events.items() if ev.is_set()]

        if sleeping_devices:
            # Clear the events first so we don't re-trigger on the same sleep.
            for did in sleeping_devices:
                sleep_events[did].clear()
                wake_counts[did] += 1

            log(
                f"⚡ BURST WAKE for {sleeping_devices} (wake #{[wake_counts[d] for d in sleeping_devices]})"
            )

            # Fire rapid-fire probes to push through the sleep timer.
            for burst_i in range(WAKE_BURST_COUNT):
                await ws.send(burst_msg)
                await ws.recv()  # must read each response to keep exchange in sync
                if burst_i < WAKE_BURST_COUNT - 1:
                    await asyncio.sleep(WAKE_BURST_DELAY_S)

            log(f"  Burst complete — checking status next tick...")

        else:
            # Normal tick: send one probe and read one response.
            await ws.send(probe_msg)
            raw_response = await ws.recv()
            response = json.loads(raw_response)

            # Every 20 ticks (~every 20*interval seconds) print a status line.
            if tick % 20 == 0:
                status_parts = []
                for entry in response.get("wireless_verse_grip", []):
                    did = entry.get("device_id", "?")
                    awake = entry.get("status", {}).get("awake")
                    batt = entry.get("state", {}).get("battery_level")
                    status_parts.append(
                        f"  [{did}] {format_awake(awake)} | {format_battery(batt)}"
                    )
                if status_parts:
                    log(f"Tick {tick} status:")
                    for s in status_parts:
                        log(s)

        # Wait before next probe.
        await asyncio.sleep(interval)


# ── Event listener ────────────────────────────────────────────────────────────


async def event_listener():
    """
    Listen to port 10020 for system events.
    On device-sleep, set the corresponding asyncio.Event so the keepalive
    loop can immediately fire a wake burst.
    """
    url = f"ws://{SERVICE_HOST}:{EVENTS_PORT}"
    try:
        async with websockets.connect(url) as ws:
            log(f"Events channel connected ({url}). Watching for sleep events...")
            async for raw_message in ws:
                event = json.loads(raw_message)
                name = event.get("name", "")
                level = event.get("level", "info")
                message = event.get("message", "")
                data = event.get("data", {})

                # Signal the keepalive loop whenever a stylus goes to sleep.
                if name == "device-sleep":
                    device_id = data.get("device_id", "")
                    log(f"😴 SLEEP EVENT [{device_id}] — queuing burst wake")
                    sleep_events[device_id].set()

                # Print other notable events.
                elif name in {
                    "device-battery-low",
                    "device-battery-critical",
                    "device-connected",
                    "device-disconnected",
                }:
                    icons = {
                        "device-battery-low": "🔋",
                        "device-battery-critical": "🪫",
                        "device-connected": "🔗",
                        "device-disconnected": "❌",
                    }
                    device_id = data.get("device_id", "")
                    icon = icons.get(name, "ℹ️")
                    device_str = f"[{device_id}] " if device_id else ""
                    log(f"{icon} {device_str}[{level.upper()}] {name}: {message}")

    except ConnectionRefusedError:
        log("Events channel: could not connect. Events monitoring disabled.")
    except websockets.exceptions.ConnectionClosedError:
        log("Events channel: connection closed.")


# ── HTTP wake attempt (experimental) ─────────────────────────────────────────


async def try_http_wake(device_id: str):
    """
    Attempt to wake a device via the HTTP REST API.

    The documented API doesn't list a wake endpoint, but you can check the
    full Swagger UI at http://localhost:10000 to look for one.

    This function tries a few likely patterns. It will silently ignore 404s
    (endpoint doesn't exist) but log any 200/201 responses.

    To use this, uncomment the call in main() below.
    """
    # Python's built-in http.client avoids an extra dependency.
    import http.client
    import urllib.error

    candidates = [
        f"/wireless_verse_grip/{device_id}/wake",
        f"/wireless_verse_grip/{device_id}/wakeup",
        f"/devices/{device_id}/wake",
    ]

    conn = http.client.HTTPConnection(SERVICE_HOST, HTTP_PORT, timeout=2)
    for path in candidates:
        try:
            conn.request(
                "POST", path, body="{}", headers={"Content-Type": "application/json"}
            )
            resp = conn.getresponse()
            resp.read()  # must consume body
            if resp.status in (200, 201, 204):
                log(f"🌅 HTTP wake succeeded: POST {path} → {resp.status}")
                return
            elif resp.status != 404:
                log(f"  HTTP {path} → {resp.status} (unexpected)")
        except Exception:
            pass
    conn.close()


# ── Entry point ───────────────────────────────────────────────────────────────


async def main(interval: float):
    """
    1. Connect to the simulation WebSocket.
    2. Parse the initial inventory to discover VerseGrip device IDs.
    3. Run the keepalive loop and the event listener concurrently.
    """
    url = f"ws://{SERVICE_HOST}:{SIMULATION_PORT}"
    log(f"Connecting to Haply Inverse Service at {url} ...")
    log(
        f"💡 Tip: open http://localhost:{HTTP_PORT} in your browser to explore all REST API endpoints"
    )
    log("")

    try:
        async with websockets.connect(url) as ws:
            log("Connected! Reading initial device inventory...")
            inventory = json.loads(await ws.recv())

            grips = extract_verse_grip_info(inventory)
            if not grips:
                log("⚠️  No Wireless VerseGrip devices found.")
                log("    Make sure the Haply Hub is running and styluses are paired.")
                return

            log(f"Found {len(grips)} Wireless VerseGrip(s):")
            for g in grips:
                awake_str = format_awake(g["awake"])
                batt_str = format_battery(g["battery_level"])
                log(f"  Device {g['device_id']}: {awake_str} | Battery: {batt_str}")
            log("")

            device_ids = [g["device_id"] for g in grips]

            # Run the keepalive loop and event listener at the same time.
            # asyncio.gather() starts both "tasks" concurrently — neither
            # blocks the other.
            await asyncio.gather(
                keepalive_loop(device_ids, interval, ws),
                event_listener(),
            )

    except ConnectionRefusedError:
        log("ERROR: Could not connect. Is the Haply Hub running?")
    except websockets.exceptions.ConnectionClosedError as e:
        log(f"Connection closed: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Keep Haply Wireless VerseGrip styluses awake."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.25,
        help="Seconds between keepalive probes (default: 0.25). "
        "If you see 'session-probe-dropped' warnings, try 0.5 or 1.0.",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  Haply Wireless VerseGrip Keepalive  (v2 — aggressive)")
    print("=" * 60)
    print()

    try:
        asyncio.run(main(args.interval))
    except KeyboardInterrupt:
        print("\nStopped.")
