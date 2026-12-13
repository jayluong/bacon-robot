#!/usr/bin/env python3
"""One public port for a robot's home.

The platform gives an app one port. The gateway has two the robot needs (its
WebSocket, and the HTTP server for camera uploads and file downloads), so this
small front door listens on BACON_FRONT_PORT and passes each request on:

  GET /health            answered here: is the gateway listening, is the brain up
  a WebSocket upgrade -> the robot's WebSocket     (127.0.0.1:WS_PORT, default 8765)
  anything else       -> the capture HTTP server   (127.0.0.1:CAPTURE_PORT, default 8766)

It checks nothing itself: the gateway behind it still demands the robot's token
on every connection and upload. Started by `tools/run.py gateway` when
BACON_FRONT_PORT is set; on a desk Mac it is not needed.
"""
from __future__ import annotations

import asyncio
import logging
import os

import aiohttp
from aiohttp import web

log = logging.getLogger("bacon.front")
WS_PORT = int(os.environ.get("WS_PORT", "8765"))
CAPTURE_PORT = int(os.environ.get("CAPTURE_PORT", "8766"))
BRAIN_PORT = int(os.environ.get("BACON_BRAIN_PORT", "8771"))
# Headers that belong to one hop and must not be copied to the next.
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}
WS_OWN = HOP | {"sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions",
                "sec-websocket-accept", "sec-websocket-protocol"}


async def listening(port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1.0)
        writer.close()
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def health(request: web.Request) -> web.Response:
    gateway = await listening(WS_PORT) and await listening(CAPTURE_PORT)
    brain = None
    try:
        async with request.app["http"].get(f"http://127.0.0.1:{BRAIN_PORT}/health",
                                           timeout=aiohttp.ClientTimeout(total=1.5)) as r:
            brain = (await r.json()) if r.status == 200 else None
    except Exception:
        pass
    # The robot can connect as soon as the gateway is up; the brain is reported, not required.
    return web.json_response({"ok": gateway, "gateway": gateway, "brain": brain}, status=200 if gateway else 503)


async def robot_socket(request: web.Request) -> web.StreamResponse:
    """The robot's WebSocket, passed through frame by frame in both directions."""
    headers = {k: v for k, v in request.headers.items() if k.lower() not in WS_OWN}
    protocols = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
    try:
        inner = await request.app["http"].ws_connect(
            f"ws://127.0.0.1:{WS_PORT}{request.rel_url}", headers=headers, protocols=protocols,
            max_msg_size=0, autoping=False, timeout=aiohttp.ClientWSTimeout(ws_close=5))
    except aiohttp.WSServerHandshakeError as exc:
        return web.Response(status=exc.status, text=exc.message or "refused")      # a wrong token: say what the gateway said
    except aiohttp.ClientError as exc:
        log.warning("gateway not reachable for the robot's socket: %r", exc)
        return web.Response(status=503, text="gateway not ready")
    outer = web.WebSocketResponse(max_msg_size=0, autoping=False, protocols=protocols)
    await outer.prepare(request)
    log.info("robot connected from %s", request.headers.get("X-Forwarded-For", request.remote))

    async def pump(src, dst) -> None:
        async for msg in src:
            if msg.type == aiohttp.WSMsgType.BINARY:
                await dst.send_bytes(msg.data)
            elif msg.type == aiohttp.WSMsgType.TEXT:
                await dst.send_str(msg.data)
            elif msg.type == aiohttp.WSMsgType.PING:
                await dst.ping(msg.data)
            elif msg.type == aiohttp.WSMsgType.PONG:
                await dst.pong(msg.data)
            else:
                break

    tasks = [asyncio.create_task(pump(outer, inner)), asyncio.create_task(pump(inner, outer))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await inner.close()
        await outer.close()
        log.info("robot disconnected")
    return outer


async def passthrough(request: web.Request) -> web.StreamResponse:
    if request.headers.get("Upgrade", "").lower() == "websocket":
        return await robot_socket(request)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    body = request.content if request.can_read_body else None      # streamed: a photo or a sound clip
    try:
        async with request.app["http"].request(
                request.method, f"http://127.0.0.1:{CAPTURE_PORT}{request.rel_url}", headers=headers, data=body,
                allow_redirects=False, timeout=aiohttp.ClientTimeout(total=None, sock_connect=5, sock_read=120)) as r:
            out = web.StreamResponse(status=r.status,
                                     headers={k: v for k, v in r.headers.items() if k.lower() not in HOP})
            if "Content-Length" in r.headers:
                out.content_length = int(r.headers["Content-Length"])
            await out.prepare(request)
            async for chunk in r.content.iter_chunked(64 * 1024):      # streamed: a video for the robot's screen
                await out.write(chunk)
            await out.write_eof()
            return out
    except aiohttp.ClientConnectorError:
        return web.Response(status=503, text="gateway not ready")


async def make_app() -> web.Application:
    app = web.Application(client_max_size=0)
    app["http"] = aiohttp.ClientSession(auto_decompress=False)

    async def close(app: web.Application) -> None:
        await app["http"].close()

    app.on_cleanup.append(close)
    app.router.add_get("/health", health)
    app.router.add_route("*", "/{tail:.*}", passthrough)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    port = int(os.environ.get("BACON_FRONT_PORT", "8080"))
    log.info("front door on %d -> robot socket %d, capture %d", port, WS_PORT, CAPTURE_PORT)
    web.run_app(make_app(), host=os.environ.get("BACON_FRONT_HOST", "0.0.0.0"), port=port, print=None, access_log=None)


if __name__ == "__main__":
    main()
