"""
versegrip_keepalive.py
======================
Keeps all connected Wireless VerseGrip styluses awake by periodically
sending a `probe_orientation` keepalive command to the Haply Inverse Service.

Run this script ALONGSIDE your Unity app. It acts as a background poller
that prevents the stylus from entering power-saving sleep mode.

Requirements:
    pip install websockets

Usage:
    python versegrip_keepalive.py

    # Or, to customise how often the ping is sent (default: every 2 seconds):
    python versegrip_keepalive.py --interval 1.0

How it works:
    1. Connects to the Haply Inverse Service WebSocket on port 10001.
    2. Reads the initial device inventory the service sends on connect.
    3. Finds all wireless_verse_grip devices automatically.
    4. Sends `probe_orientation` to each one every <interval> seconds.
    5. Prints the awake/battery status so you can monitor the stylus health.
    6. Also listens to the Events channel (port 10020) for sleep/battery alerts.

Note on `probe_orientation`:
    This is the official SDK keepalive for the VerseGrip. It tells the service
    "I'm still here, please keep the stylus awake." If your main Unity app is
    ALREADY sending commands like set_cursor_force every tick, you won't need
    this script — the existing traffic acts as the keepalive. This script is
    specifically for idle periods or when Unity isn't actively commanding the grip.
"""

import asyncio
import json
import argparse
import sys
from datetime import datetime

# websockets is a Python library for communicating over WebSocket connections.
# Install it with: pip install websockets
try:
    import websockets
except ImportError:
    print("ERROR: 'websockets' library not found.")
    print("Please install it by running:  pip install websockets")
    sys.exit(1)


# ── Configuration ─────────────────────────────────────────────────────────────

# The Haply Inverse Service always runs on localhost (your own machine).
# Port 10001 is the real-time simulation/control channel.
# Port 10020 is the read-only events/monitoring channel.
SERVICE_HOST = "localhost"
SIMULATION_PORT = 10001
EVENTS_PORT = 10020


# ── Helpers ───────────────────────────────────────────────────────────────────

def log(message: str):
    """Print a timestamped log line."""
    now = datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] {message}")


def build_probe_message(device_ids: list[str]) -> str:
    """
    Build the JSON keepalive message for a list of wireless VerseGrip device IDs.

    The `probe_orientation` command is described in the Haply docs as a
    "monitoring-only keepalive" — it doesn't move anything, it just tells the
    service (and the stylus firmware) that a client is still active.

    Example output for device IDs ["1117", "1150"]:
    {
        "wireless_verse_grip": [
            { "device_id": "1117", "commands": { "probe_orientation": {} } },
            { "device_id": "1150", "commands": { "probe_orientation": {} } }
        ]
    }
    """
    entries = [
        {"device_id": did, "commands": {"probe_orientation": {}}}
        for did in device_ids
    ]
    return json.dumps({"wireless_verse_grip": entries})


def extract_verse_grip_info(inventory: dict) -> list[dict]:
    """
    Pull out all wireless_verse_grip entries from the initial inventory message
    the service sends when you first connect.

    Returns a list of dicts with device_id, awake status, and battery level.
    """
    grips = []
    for entry in inventory.get("wireless_verse_grip", []):
        device_id = entry.get("device_id", "unknown")
        status = entry.get("status", {})
        state = entry.get("state", {})
        grips.append({
            "device_id": device_id,
            "awake": status.get("awake", None),
            "ready": status.get("ready", None),
            "battery_level": state.get("battery_level", None),
            "battery_voltage": state.get("battery_voltage", None),
        })
    return grips


# ── Main keepalive loop ───────────────────────────────────────────────────────

async def keepalive_loop(interval: float):
    """
    Connect to the simulation channel, discover wireless VerseGrip devices,
    and send probe_orientation keepalives on a fixed interval.

    `interval` is in seconds — e.g., 2.0 means one ping every 2 seconds.
    """
    url = f"ws://{SERVICE_HOST}:{SIMULATION_PORT}"
    log(f"Connecting to Haply Inverse Service at {url} ...")

    try:
        # `async with` here means: open the connection, do our work, then
        # automatically close it cleanly when we're done (or on error).
        async with websockets.connect(url) as ws:
            log("Connected! Waiting for device inventory...")

            # Step 1: The service sends a full device inventory as its very
            # first message when a client connects. We read that here.
            raw_inventory = await ws.recv()
            inventory = json.loads(raw_inventory)

            # Step 2: Find all wireless VerseGrip devices in the inventory.
            grips = extract_verse_grip_info(inventory)

            if not grips:
                log("⚠️  No Wireless VerseGrip devices found in inventory.")
                log("    Make sure the Haply Hub is running and styluses are paired.")
                return

            # Print what we found.
            log(f"Found {len(grips)} Wireless VerseGrip(s):")
            for grip in grips:
                battery_pct = int(grip["battery_level"] * 100) if grip["battery_level"] is not None else "?"
                awake_str = "✅ AWAKE" if grip["awake"] else "😴 SLEEPING"
                log(f"    Device {grip['device_id']}: {awake_str} | Battery: {battery_pct}%")

            device_ids = [g["device_id"] for g in grips]
            probe_msg = build_probe_message(device_ids)

            log(f"\nStarting keepalive loop — pinging every {interval}s.")
            log("Press Ctrl+C to stop.\n")

            tick = 0
            while True:
                tick += 1

                # Send the probe_orientation keepalive to all VerseGrip devices.
                await ws.send(probe_msg)

                # The protocol guarantees one response per message we send,
                # so we read the response to keep the exchange in sync.
                raw_response = await ws.recv()
                response = json.loads(raw_response)

                # Every 10 ticks (i.e., every 10 * interval seconds), print
                # a status update so you can see if things are still healthy.
                if tick % 10 == 0:
                    for entry in response.get("wireless_verse_grip", []):
                        did = entry.get("device_id", "?")
                        status = entry.get("status", {})
                        state = entry.get("state", {})
                        awake = status.get("awake")
                        battery = state.get("battery_level")
                        battery_str = f"{int(battery * 100)}%" if battery is not None else "?"
                        awake_str = "✅ awake" if awake else "😴 sleeping"
                        log(f"  [{tick}] Device {did}: {awake_str} | Battery: {battery_str}")

                # Wait before the next ping.
                await asyncio.sleep(interval)

    except ConnectionRefusedError:
        log("ERROR: Could not connect to the Haply Inverse Service.")
        log("  → Make sure the Haply Hub is running before starting this script.")
    except websockets.exceptions.ConnectionClosedError as e:
        log(f"Connection closed unexpectedly: {e}")


# ── Event listener (optional, runs in parallel) ───────────────────────────────

async def event_listener():
    """
    Connect to the Events channel (port 10020) and print relevant alerts:
    - device-sleep   → stylus went to sleep
    - device-battery-low / device-battery-critical → charge your stylus!
    - device-connected / device-disconnected

    This runs in parallel with the keepalive loop, so you get live alerts
    while the keepalive runs in the background.
    """
    url = f"ws://{SERVICE_HOST}:{EVENTS_PORT}"
    log(f"Connecting to Events channel at {url} ...")

    try:
        async with websockets.connect(url) as ws:
            log("Events channel connected. Monitoring for sleep/battery events...\n")
            async for raw_message in ws:
                # `async for` loops over every message the server sends us.
                event = json.loads(raw_message)
                name = event.get("name", "")
                level = event.get("level", "info")
                message = event.get("message", "")
                device_id = event.get("data", {}).get("device_id", "")

                # Only print events we care about (sleep and battery).
                interesting = {
                    "device-sleep",
                    "device-battery-low",
                    "device-battery-critical",
                    "device-connected",
                    "device-disconnected",
                }
                if name in interesting:
                    icon = {
                        "device-sleep": "😴",
                        "device-battery-low": "🔋",
                        "device-battery-critical": "🪫",
                        "device-connected": "🔗",
                        "device-disconnected": "❌",
                    }.get(name, "ℹ️")
                    device_str = f" [{device_id}]" if device_id else ""
                    log(f"{icon} EVENT{device_str} [{level.upper()}] {name}: {message}")

    except ConnectionRefusedError:
        log("Events channel: could not connect. Events monitoring disabled.")
    except websockets.exceptions.ConnectionClosedError:
        log("Events channel: connection closed.")


# ── Entry point ───────────────────────────────────────────────────────────────

async def main(interval: float):
    """
    Run both the keepalive loop and the event listener at the same time.

    `asyncio.gather` is like saying "start both of these tasks and run them
    concurrently" — they don't block each other.
    """
    await asyncio.gather(
        keepalive_loop(interval),
        event_listener(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Keep Haply Wireless VerseGrip styluses awake via probe_orientation keepalives."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Seconds between keepalive pings (default: 2.0). "
             "Lower = more responsive wakeup, higher = less CPU/bandwidth.",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  Haply Wireless VerseGrip Keepalive")
    print("  Prevents stylus sleep during your Unity session")
    print("=" * 60)
    print()

    try:
        asyncio.run(main(args.interval))
    except KeyboardInterrupt:
        print("\nStopped.")
