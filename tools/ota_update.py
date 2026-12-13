"""Install a firmware app image on the robot over Wi-Fi.

    .venv/bin/python tools/ota_update.py [src/firmware/build/xiaozhi.bin]

Serves the image on this computer's LAN address, asks the robot (through the
running gateway's firmware_update tool) to download it into its spare app
slot and reboot, then waits for it to come back. Wi-Fi and gateway settings
are kept. If the new image fails to start, the bootloader returns to the
previous one.

Build the image first, from src/firmware:

    docker run --rm -v "$PWD":/project -w /project espressif/idf:v5.5.2 \\
        idf.py -DBOARD_NAME=stackchan -DBOARD_TYPE=stackchan build

(after one full `python ./scripts/release.py stackchan`, which writes sdkconfig).
"""

from __future__ import annotations

import asyncio
import functools
import http.server
import json
import socket
import sys
import threading
import time
from pathlib import Path

from dotenv import dotenv_values
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
PORT = 8790


def lan_address() -> str:
    """The Mac address the robot can reach: the local end of its gateway
    connection (the Mac may also be on a wired subnet the robot cannot see)."""
    import subprocess
    out = subprocess.run(["lsof", "-nP", "-iTCP:8765", "-sTCP:ESTABLISHED"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "->" in line:
            return line.split()[-2].split("->")[0].rsplit(":", 1)[0]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; this only picks the outgoing interface
        return s.getsockname()[0]
    finally:
        s.close()


async def call(token: str, tool: str, args: dict, timeout: float = 12) -> dict:
    try:
        async with streamablehttp_client("http://127.0.0.1:8767/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = await asyncio.wait_for(s.call_tool(tool, args), timeout)
                text = "".join(getattr(c, "text", "") for c in res.content)
                return json.loads(text) if text.startswith("{") else {"raw": text}
    except Exception as exc:
        return {"error": repr(exc)}


async def main() -> int:
    image = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "src/firmware/build/xiaozhi.bin").resolve()
    if not image.is_file():
        print(f"no firmware image at {image}")
        return 1
    token = dotenv_values(ROOT / ".env", interpolate=False).get("STACKCHAN_TOKEN", "")
    before = await call(token, "sensors_read", {})
    if "uptime_s" not in before:
        print("the robot is not connected to the gateway")
        return 1
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, fmt, *args) -> None:
            print(f"  robot fetched: {fmt % args}", flush=True)

    handler = functools.partial(Quiet, directory=str(image.parent))
    ip = lan_address()
    server = http.server.ThreadingHTTPServer((ip, PORT), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"sending {image.name} ({image.stat().st_size} bytes); was built {before.get('fw_built', 'unknown')}")
    await call(token, "firmware_update", {"url": f"http://{ip}:{PORT}/{image.name}"})  # times out: the robot is busy downloading
    gone, started = False, time.monotonic()
    try:
        while time.monotonic() - started < 300:
            await asyncio.sleep(5)
            now = await call(token, "sensors_read", {})
            if "uptime_s" not in now:
                gone = True
            elif now["uptime_s"] < before["uptime_s"]:
                print(f"robot back after {time.monotonic() - started:.0f} s; now built {now.get('fw_built', 'unknown')}")
                return 0
            elif gone:
                # Reconnected without rebooting: the download failed and the
                # old firmware is still running.
                print(f"robot reconnected without rebooting (uptime {now['uptime_s']} s): the update did not install")
                return 1
        print("the robot did not come back within five minutes")
        return 1
    finally:
        server.shutdown()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
