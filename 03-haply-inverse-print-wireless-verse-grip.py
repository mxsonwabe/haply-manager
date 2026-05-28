"""Print real-time state from the first detected Wireless VerseGrip.

Streams orientation, hall sensor, buttons, and battery level from a WVG paired
to the service. A `probe_orientation` keepalive is sent on every tick so the
service keeps pushing state frames.

Pass `--full` to bypass the pretty one-line view and dump the entire raw JSON
payload from the service on every print tick.

Pass `--query-config` to request `session.force_render_full_state` on every
tick, so every frame carries the `config` block (device type, subtype,
workspace preset, mount transform, etc.) instead of just the state delta.
Handy when debugging setting changes live.
"""

import argparse
import json
import math
import asyncio
import websockets
from datetime import datetime, timedelta

URI = "ws://localhost:10001"    # WebSocket URI
PRINT_EVERY_MS = 100            # print telemetry once per N milliseconds


def get_first_wireless_verse_grip_device_id(data):
    """Return the first Wireless VerseGrip device ID, or '' if none."""
    if "wireless_verse_grip" not in data or not isinstance(data["wireless_verse_grip"], list):
        return ""
    wvgs = data["wireless_verse_grip"]
    if not wvgs:
        return ""
    return wvgs[0].get("device_id", "")


def quat_to_euler(q):
    """Convert a {w,x,y,z} quaternion to (roll, pitch, yaw) in degrees.

    Frame: +X right, +Y forward, +Z up.
      - pitch = rotation around +X (nose up/down)
      - roll  = rotation around +Y (bank)
      - yaw   = rotation around +Z (heading)
    Intrinsic order Z-X-Y (yaw → pitch → roll).
    """
    w, x, y, z = q.get("w", 1.0), q.get("x", 0.0), q.get("y", 0.0), q.get("z", 0.0)
    # pitch (rotation around X) — clamp to handle gimbal-lock domain errors
    sinp  = max(-1.0, min(1.0, 2.0 * (w * x + y * z)))
    pitch = math.asin(sinp)
    # yaw (rotation around Z)
    yaw  = math.atan2(2.0 * (w * z - x * y), 1.0 - 2.0 * (x * x + z * z))
    # roll (rotation around Y)
    roll = math.atan2(2.0 * (w * y - x * z), 1.0 - 2.0 * (x * x + y * y))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def print_state(device):
    """Pretty-print one WVG frame on a single self-rewriting line."""
    state   = device.get("state", {})
    o       = state.get("orientation", {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0})
    roll, pitch, yaw = quat_to_euler(o)
    hall    = state.get("hall", 0)
    buttons = state.get("buttons", {})
    battery = state.get("battery_level", 0.0)
    btn_str = "".join(k[0].upper() if v else "." for k, v in sorted(buttons.items())) or "---"
    # Grips report only rotation in the transform field — position and scale are
    # not applicable for an orientation-only device and are never emitted. The
    # rotation itself is omitted when identity; supply a default for display.
    # Enable serialization/explicit_fields to receive it even when identity.
    t      = state.get("transform", {})
    ws_rot = t.get("rotation", {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0})
    print(
        f"\rquat:(w:{o['w']:+.3f} x:{o['x']:+.3f} y:{o['y']:+.3f} z:{o['z']:+.3f})  "
        f"euler°:(r:{roll:+7.2f} p:{pitch:+7.2f} y:{yaw:+7.2f})  "
        f"hall:{hall:>3}  btn:{btn_str}  bat:{battery:.2f}  "
        f"ws.rot:(w:{ws_rot['w']:+.3f} x:{ws_rot['x']:+.3f} y:{ws_rot['y']:+.3f} z:{ws_rot['z']:+.3f})  ",
        end="",
        flush=True
    )


async def connect(full, query_config):
    first_message = True
    device_id = ""
    request_msg = {}
    print_delay = timedelta(milliseconds=PRINT_EVERY_MS)
    last_print = datetime.now()

    async with websockets.connect(URI) as websocket:
        print("WebSocket has been opened")

        try:
            while True:
                # Step 1 — Wait for a state frame from the service
                msg = await websocket.recv()
                data = json.loads(msg)

                if first_message:
                    first_message = False
                    # Step 2 — Pick the first WVG and prepare the first command
                    device_id = get_first_wireless_verse_grip_device_id(data)
                    if not device_id:
                        print("No Wireless VerseGrip found.")
                        await websocket.close()
                        return

                    print(f"✅ Connected to device: {device_id}")

                    request_msg = {
                        # Identify this session to Haply Hub so it can recognize the simulation,
                        # let you tweak device settings (workspace, basis, mount, ...) from the
                        # Hub UI, and automatically re-apply those tweaks on the next run.
                        "session": {
                            "configure": {
                                "profile": {"name": "co.haply.inverse.tutorials:print-wireless-verse-grip"}
                            }
                        },
                        "wireless_verse_grip": [
                            {
                                "device_id": device_id,
                                # probe_orientation is a cheap keepalive — it asks the service
                                # to include orientation in the next state frame.
                                "commands": {"probe_orientation": {}}
                            }
                        ]
                    }
                else:
                    # Step 3 — Print throttled telemetry; resend the probe keepalive
                    now = datetime.now()
                    if now > last_print + print_delay:
                        last_print = now
                        wvg = data.get("wireless_verse_grip")
                        if wvg:
                            if full:
                                print(json.dumps(data, indent=2))
                            else:
                                print_state(wvg[0])
                        else:
                            print("\rDevice lost. Waiting...", end="", flush=True)

                # Send the request message back to the server
                await websocket.send(json.dumps(request_msg))

                # Session profile is a one-shot handshake — strip it so subsequent
                # ticks only send the keepalive command.
                request_msg.pop("session", None)

                # When --query-config is on, ask the service to re-emit a full
                # snapshot on the next tick so `config` keeps arriving.
                if query_config:
                    request_msg["session"] = {"force_render_full_state": {}}

        except websockets.ConnectionClosed:
            print("\nWebSocket has been closed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true",
                        help="Print the full raw JSON payload instead of the one-line summary")
    parser.add_argument("--query-config", action="store_true",
                        help="Request session.force_render_full_state on every tick so every frame includes the `config` block")
    args = parser.parse_args()
    asyncio.run(connect(args.full, args.query_config))
