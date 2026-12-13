"""Bacon's soul on his SD card: the profile folder, encrypted.

    python tools/soul.py list                 backups on the card
    python tools/soul.py backup               make one now (even if unchanged)
    python tools/soul.py restore [NAME] [DIR] unpack the newest (or NAME) into DIR
                                              (default: a new folder beside profile/,
                                              so nothing is overwritten by accident)

Needs the gateway running and the robot connected.
"""
import asyncio
import datetime as dt
import json
import sys
from pathlib import Path

from dotenv import dotenv_values
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "brain"))
import paths  # noqa: E402
import sdcard  # noqa: E402

TOKEN = dotenv_values(ROOT / ".env", interpolate=False).get("STACKCHAN_TOKEN", "")


async def call(mcp, tool_name, **args):
    res = await mcp.call_tool(tool_name, args)
    text = "".join(getattr(c, "text", "") for c in res.content)
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text}


async def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    async with streamablehttp_client("http://127.0.0.1:8767/mcp", headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _):
        async with ClientSession(r, w) as mcp:
            await mcp.initialize()
            if cmd == "list":
                for name in await sdcard.soul_list(call, mcp):
                    print(name)
            elif cmd == "backup":
                print(await sdcard.soul_backup(call, mcp, force=True) or "backup failed")
            elif cmd == "restore":
                name = sys.argv[2] if len(sys.argv) > 2 else ""
                into = Path(sys.argv[3]) if len(sys.argv) > 3 else \
                    paths.PROFILE.with_name(f"profile-restored-{dt.datetime.now():%Y%m%d-%H%M%S}")
                print("restored into", await sdcard.soul_restore(call, mcp, name, into))
            else:
                print(__doc__)


asyncio.run(main())
