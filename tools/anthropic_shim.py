#!/usr/bin/env python3
"""Loopback adapter between the Claude Agent SDK and a gateway for local models.

The SDK's bundled CLI sends `system`-role messages in the middle of a
conversation. Claude accepts that; many local model servers answer
"System message must be at the beginning." This adapter rewrites each such
message into user text (wrapped in <system-reminder>), merges it into the
neighbouring user turn, and streams the gateway's answer back unchanged.

    UPSTREAM=https://gateway.example .venv/bin/python tools/anthropic_shim.py [port]

Binds to 127.0.0.1 only. The Authorization header is passed through, never logged.
"""
from __future__ import annotations

import json
import os
import sys
import time

from aiohttp import ClientSession, ClientTimeout, web

UPSTREAM = os.environ["UPSTREAM"].rstrip("/")
# Optional timing log (no message text, no credentials): one JSON line per request.
TIMING_LOG = os.environ.get("BACON_SHIM_LOG")
# BACON_SHIM_NO_THINK=1 asks the model server to skip its reasoning pass
# (chat-template switch). Reasoning ran from 8 s to 90 s before the first
# spoken word in tests on 26 November 2026; without it answers start in about 1 s.
NO_THINK = os.environ.get("BACON_SHIM_NO_THINK", "0") == "1"
DROP = {"host", "content-length", "transfer-encoding", "connection", "accept-encoding"}


def _blocks(content) -> list:
    return [{"type": "text", "text": content}] if isinstance(content, str) else list(content or [])


def rewrite(body: dict) -> dict:
    out: list[dict] = []
    for msg in body.get("messages", []):
        role, blocks = msg.get("role"), _blocks(msg.get("content"))
        if role == "system":
            role = "user"
            blocks = [{"type": "text", "text": "<system-reminder>\n" + b.get("text", "") + "\n</system-reminder>"}
                      for b in blocks if b.get("type") == "text"]
        if out and out[-1]["role"] == role == "user":
            out[-1]["content"] = _blocks(out[-1]["content"]) + blocks
        else:
            out.append({**msg, "role": role, "content": blocks if role != msg.get("role") else msg.get("content")})
    body["messages"] = out
    if NO_THINK:
        body.setdefault("extra_body", {}).setdefault("chat_template_kwargs", {})["enable_thinking"] = False
    return body


async def handle(req: web.Request) -> web.StreamResponse:
    data = await req.read()
    note: dict = {"path": req.path}
    if req.method == "POST" and req.path.endswith("/messages"):
        try:
            body = rewrite(json.loads(data))
            note.update(model=body.get("model"), tools=len(body.get("tools", [])), turns=len(body["messages"]),
                        request_kb=round(len(data) / 1024, 1))
            data = json.dumps(body).encode()
        except (ValueError, AttributeError):
            pass  # not JSON we understand: pass it through untouched
    t0 = time.monotonic()
    headers = {k: v for k, v in req.headers.items() if k.lower() not in DROP}
    async with req.app["session"].request(req.method, UPSTREAM + req.path_qs, data=data, headers=headers) as up:
        resp = web.StreamResponse(status=up.status, headers={
            k: v for k, v in up.headers.items() if k.lower() in ("content-type", "cache-control", "request-id")})
        await resp.prepare(req)
        size = 0
        async for chunk in up.content.iter_any():
            if not size:
                note["first_byte_s"] = round(time.monotonic() - t0, 2)
            size += len(chunk)
            await resp.write(chunk)
        await resp.write_eof()
        if TIMING_LOG:
            note.update(status=up.status, total_s=round(time.monotonic() - t0, 2), reply_kb=round(size / 1024, 1),
                        at=time.strftime("%H:%M:%S"))
            with open(TIMING_LOG, "a") as fh:
                fh.write(json.dumps(note) + "\n")
        return resp


async def _session(app: web.Application):
    app["session"] = ClientSession(timeout=ClientTimeout(total=None, sock_connect=15))
    yield
    await app["session"].close()


def main() -> None:
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.cleanup_ctx.append(_session)
    app.router.add_route("*", "/{tail:.*}", handle)
    web.run_app(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8772, print=None)


if __name__ == "__main__":
    main()
