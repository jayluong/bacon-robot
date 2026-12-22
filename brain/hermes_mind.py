"""Bacon's mind on Hermes Agent (BACON_MIND=hermes).

The same job as agent.py, with the thinking done by a Hermes agent instead of
a Claude Agent SDK session. Hermes holds the conversation, the persona
(SOUL.md), its own long-term memory and skills; it can run on this Mac or in a
remote sandbox. The body stays here:

  brain --POST /v1/runs, SSE events-->  Hermes API server (BACON_HERMES_URL)
  Hermes --MCP over HTTP-->             the tool server below (BACON_TOOLS_PORT)

The tools are the ones agent.py defines (look, move_head, sound_effect and the
rest), served unchanged over MCP, so each still checks the owner's own words
before it writes anything. remember and forget are left out: memory is
Hermes's own (tools/hermes_setup.py writes that into its config).

Everything the model writes is spoken sentence by sentence as it arrives,
exactly as in agent.py.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import re
import secrets
import time
import uuid

import aiohttp

import agent as claude_agent
import skills
from agent import ANSWER_TIMEOUT_S, IDLE_RESET_S, MAX_TURNS_PER_SESSION, unkept
from speech import IGNORE, SentenceChunker

log = logging.getLogger("bacon.mind")

HERMES_URL = os.environ.get("BACON_HERMES_URL", "http://127.0.0.1:8643").rstrip("/")
HERMES_KEY = os.environ.get("BACON_HERMES_KEY", "")
# Where Hermes reaches the body's tools. Loopback while both run on this Mac;
# a private address (a tailnet one) once Hermes lives in a sandbox.
TOOLS_HOST = os.environ.get("BACON_TOOLS_HOST", "127.0.0.1")
TOOLS_PORT = int(os.environ.get("BACON_TOOLS_PORT", "8774"))
TOOLS_TOKEN = os.environ.get("BACON_TOOLS_TOKEN", "")
SERVER = "bacon"                         # the MCP server's name in Hermes: tools are mcp__bacon__<name>
LEFT_OUT = ("remember", "forget", "connect_app")   # Hermes has its own memory; Composio is not carried over yet
DONE = ("run.completed", "run.failed", "run.cancelled")
STAGE = re.compile(r"\*[^*]*\*")
# A tool call written out as words instead of made: the room heard "(mcpbacongoogle) (command:
# websearch, args: {"query": ..." read aloud as his whole answer (14 Dec 2026). Never spoken.
FAKE_TOOL = re.compile(r"(?i)\bmcp_*bacon|\bmcp_{1,2}\w|\(\s*command\s*:|\bargs\s*:\s*\{|\{\s*\"\w+\"\s*:|"
                       r"</?(tool_call|function|invoke)\b|\btool_call\b")
# A Hermes gateway gives new conversations the body's tools only after its first housekeeping
# pass, a minute after it starts; before that he answers "my sound system is not set up" and
# keeps believing it for the rest of the conversation (10 Dec 2026). Until then: the old routes.
SETTLE_S = float(os.environ.get("BACON_HERMES_SETTLE_S", "75"))
# No words and no tool call this long into a run: the model server is stuck (12 Dec 2026:
# nothing for 119 s, the room in silence). Give up then instead of after the full limit.
FIRST_S = float(os.environ.get("BACON_HERMES_FIRST_S", "30"))
# Tools he may fairly call again after speaking in one answer (aim, look, look again; search twice).
AGAIN_OK = ("look", "move_head", "web_search", "wait_for_body", "memory", "session_search")
TOOL_MAX = 5                             # calls of any one tool in one answer
REPEAT_MIN = 12                          # letters; shorter lines ("Boom.") may be said twice on purpose


def line_key(piece: str) -> str:
    """A spoken line reduced to its letters, to tell when the model says it again."""
    return re.sub(r"[^a-z0-9]+", "", STAGE.sub("", piece).lower())


def tool_name(raw: str) -> str:
    """'mcp__bacon__look' -> 'look'; Hermes's own tools keep their names."""
    raw = str(raw or "")
    for prefix in (f"mcp__{SERVER}__", f"mcp_{SERVER}_", f"{SERVER}:"):
        if raw.startswith(prefix):
            return raw[len(prefix):]
    return raw


class HermesAgent(claude_agent.Agent):
    """One conversation with Hermes. ask() is called once per round."""

    def __init__(self, brain) -> None:
        super().__init__(brain)          # builds the tools (self.server); no Claude session is ever started
        if not HERMES_KEY:
            raise RuntimeError("BACON_HERMES_KEY is not set")
        if not TOOLS_TOKEN:
            raise RuntimeError("BACON_TOOLS_TOKEN is not set")
        self.session_id = ""
        self.run_id = ""
        self._tools_task: asyncio.Task | None = None
        self._http: aiohttp.ClientSession | None = None
        self.up_since: float | None = None      # when Hermes was first seen answering, this time round
        self.backup: claude_agent.Agent | None = None   # the Claude mind, for when Hermes is away

    # -- the body's tools, served to Hermes ---------------------------------

    async def serve_tools(self) -> None:
        """The MCP server Hermes calls. Started once, with the brain."""
        if self._tools_task is not None and not self._tools_task.done():
            return
        import uvicorn
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

        manager = StreamableHTTPSessionManager(app=self.server["instance"], stateless=True, json_response=True)
        want = f"Bearer {TOOLS_TOKEN}".encode()

        async def app(scope, receive, send):
            if scope["type"] == "lifespan":
                async with manager.run():
                    while True:
                        msg = await receive()
                        if msg["type"] == "lifespan.startup":
                            await send({"type": "lifespan.startup.complete"})
                        elif msg["type"] == "lifespan.shutdown":
                            await send({"type": "lifespan.shutdown.complete"})
                            return
            if scope["type"] != "http":
                return
            given = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not secrets.compare_digest(given, want) or scope.get("path", "").rstrip("/") != "/mcp":
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
            await manager.handle_request(scope, receive, send)

        server = uvicorn.Server(uvicorn.Config(app, host=TOOLS_HOST, port=TOOLS_PORT, log_level="warning", access_log=False))
        server.install_signal_handlers = lambda: None        # the brain owns the signals

        async def serve() -> None:
            try:
                await server.serve()
            except SystemExit as exc:        # uvicorn exits the process when it cannot bind: not the brain's fault
                log.error("body tools: could not listen on %s:%d (%s); Hermes will have no body", TOOLS_HOST, TOOLS_PORT, exc)

        self._tools_task = asyncio.create_task(serve())
        log.info("body tools served to Hermes on %s:%d", TOOLS_HOST, TOOLS_PORT)

    # -- session ------------------------------------------------------------

    def _client(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(headers={"Authorization": f"Bearer {HERMES_KEY}"})
        return self._http

    def _session(self) -> str:
        stale = self.session_id and (time.monotonic() - self.last_used > IDLE_RESET_S or self.turns >= MAX_TURNS_PER_SESSION)
        if stale or not self.session_id:
            # A new transcript. What he knows about the owner is in Hermes's memory, not in the transcript.
            self.session_id = f"bacon-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            self.turns = 0
            log.info("mind: new conversation %s", self.session_id)
        # In use from now: a second run in the same round (a nudge, a retry) belongs to this
        # conversation. Stamped only when the round ended, the nudge after the first question
        # of the day went to a new conversation without the question (14 Dec 2026).
        self.last_used = time.monotonic()
        return self.session_id

    async def reset(self) -> None:
        self.session_id = ""

    async def interrupt(self) -> None:
        """the owner cut the answer short: stop the model writing more of it."""
        if self.run_id and self.lock.locked():
            try:
                async with self._client().post(f"{HERMES_URL}/v1/runs/{self.run_id}/stop",
                                               timeout=aiohttp.ClientTimeout(total=5)) as r:
                    await r.read()
            except Exception as exc:
                log.debug("mind interrupt: %s", exc)

    async def _check(self) -> bool:
        """Is Hermes answering? Keeps up_since, and starts a new conversation after it was away."""
        try:
            async with self._client().get(f"{HERMES_URL}/health", timeout=aiohttp.ClientTimeout(total=5)) as r:
                up = r.status == 200
        except Exception:
            up = False
        if up and self.up_since is None:
            self.up_since = time.monotonic()
            log.info("mind: Hermes at %s answers; ready in %.0f s", HERMES_URL, SETTLE_S)
        elif not up and self.up_since is not None:
            self.up_since = None
            self.session_id = ""
            log.warning("mind: Hermes at %s stopped answering", HERMES_URL)
        return up

    def ready(self) -> bool:
        return self.up_since is not None and time.monotonic() - self.up_since >= SETTLE_S

    async def warm(self) -> None:
        await self.serve_tools()
        if not await self._check():
            log.warning("mind: Hermes is not reachable at %s yet", HERMES_URL)

    async def keep_warm(self, every_s: float = 300) -> None:
        """Nothing to keep warm: Hermes holds the session. Watches that it is there, and keeps the tool server up."""
        while True:
            await asyncio.sleep(10)
            await self.serve_tools()
            await self._check()

    # -- one round ----------------------------------------------------------

    async def _run(self, prompt: str, on_delta, on_tool) -> str:
        """One Hermes run. Returns its final text; raises if it failed."""
        http = self._client()
        body = {"input": prompt, "session_id": self._session()}
        async with http.post(f"{HERMES_URL}/v1/runs", json=body, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status >= 300:
                raise RuntimeError(f"Hermes refused the run: {r.status} {(await r.text())[:200]}")
            self.run_id = (await r.json())["run_id"]
        final = ""
        timeout = aiohttp.ClientTimeout(total=None, sock_read=ANSWER_TIMEOUT_S)
        async with http.get(f"{HERMES_URL}/v1/runs/{self.run_id}/events", timeout=timeout) as r:
            if r.status >= 300:
                raise RuntimeError(f"Hermes events: {r.status}")
            async for raw in r.content:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:])
                except ValueError:
                    continue
                kind = ev.get("event")
                if kind == "message.delta":
                    await on_delta(ev.get("delta") or "")
                elif kind == "tool.started":
                    await on_tool(tool_name(ev.get("tool")))
                elif kind == "run.completed":
                    final = str(ev.get("output") or "")
                elif kind in ("run.failed", "run.cancelled"):
                    if kind == "run.failed":
                        if str(ev.get("output") or "").strip():
                            # Out of steps (agent.max_turns) with something to say: that is the answer.
                            log.warning("Hermes run stopped short: %s", json.dumps(ev)[:300])
                            final = str(ev["output"])
                        else:
                            raise RuntimeError(f"Hermes run failed: {json.dumps(ev)[:400]}")
                if kind in DONE:
                    break
        return final

    async def ask(self, mcp, question: str, round_rec: dict, say) -> str:
        """Answer one thing the owner said. Every sentence goes to say() as soon
        as it is written; round_rec["spoken"] counts them."""
        if not self.ready():
            await self._check()
            if not self.ready():
                # Hermes is starting or gone: the Claude mind answers this one, with the same body.
                log.warning("mind: Hermes is not ready; the Claude mind answers")
                round_rec["mind"] = "claude"
                if self.backup is None:
                    self.backup = claude_agent.Agent(self.brain)
                return await self.backup.ask(mcp, question, round_rec, say)
        async with self.lock:
            await self.serve_tools()
            self.mcp, self.round, self.spoke_interim = mcp, round_rec, False
            self.heard = question
            now = dt.datetime.now(skills.TZ).strftime("%A %d %B %Y, %I:%M %p")
            chunker = SentenceChunker()
            pending: list[str] = []      # what was said since the last tool call: the answer itself
            before: list[str] = []       # what was said before that, kept in case nothing follows
            said: set[str] = set()
            looping = False
            junk = False                 # a tool call written as words: drop the rest of this run's text
            spoken = 0
            t0 = time.monotonic()
            limit: list = []             # the run's asyncio.timeout, to lift FIRST_S once output starts

            def started() -> None:
                if limit and limit[0].when() is not None and time.monotonic() - t0 < ANSWER_TIMEOUT_S * 2:
                    limit[0].reschedule(asyncio.get_running_loop().time() + ANSWER_TIMEOUT_S * 2 - (time.monotonic() - t0))
                    limit.clear()

            async def emit(pieces: list[str]) -> None:
                nonlocal spoken, looping, junk
                for piece in pieces:
                    if looping or junk or not piece or IGNORE.fullmatch(piece):
                        continue         # "(ignore)" is a signal to the brain, never said
                    if FAKE_TOOL.search(piece):
                        junk = True
                        round_rec["fake_tool"] = True
                        log.info("agent +%.1fs wrote a tool call as words, not said: %r", time.monotonic() - t0, piece[:60])
                        continue
                    key = line_key(piece)
                    if len(key) >= REPEAT_MIN and key in said:
                        # The local model answers, calls a tool it did not need, then gives the same
                        # answer again, up to its step limit (10 Dec 2026). The answer is over: stop it.
                        looping = True
                        round_rec["stopped_repeat"] = True
                        log.info("agent +%.1fs repeats %r; stopping the run", time.monotonic() - t0, piece[:50])
                        await self.interrupt_quietly()
                        return
                    said.add(key)
                    if spoken == 0:
                        log.info("agent +%.1fs first words", time.monotonic() - t0)
                        round_rec["first_words_ms"] = round((time.monotonic() - t0) * 1000)
                    spoken += 1
                    self.spoke_interim = True
                    pending.append(piece)
                    await say(piece)

            async def on_delta(text: str) -> None:
                started()
                await emit(chunker.feed(text))

            async def on_tool(name: str) -> None:
                nonlocal looping, junk
                started()
                await emit(chunker.flush())                  # the line before the tool call
                # GLM writes "*mcp__bacon__web_search*" and then makes the call for real: the text
                # was only a label. Without this the forecast after it was never said (22 Dec 2026).
                junk = False
                used = round_rec.get("tools", [])
                # Look again only after aiming somewhere new: a second photo from the same spot,
                # taken while he still talked about the first, held the camera 8 s (14 Dec 2026).
                same_view = name == "look" and used[-1:] == ["look"]
                if not looping and ((pending and (name in used and name not in AGAIN_OK or same_view)) or used.count(name) >= TOOL_MAX):
                    # He made the sound, said his line, and is making the same sound again (10 Dec 2026).
                    looping = True
                    round_rec["stopped_repeat"] = True
                    log.info("agent +%.1fs calls %s again; stopping the run", time.monotonic() - t0, name)
                    await self.interrupt_quietly()
                    return
                if looping:
                    return
                if pending:
                    before[:] = pending
                pending.clear()
                round_rec.setdefault("tools", []).append(name)
                log.info("agent +%.1fs tool %s", time.monotonic() - t0, name)

            final = ""
            try:
                note = " [Filming mode: the camera is rolling. Say first names only, never an email address, and money as round numbers.]" if skills.filming() else ""
                if getattr(self.brain, "fun", None) is not None:
                    note += " [Slot machine: " + ("open on your screen" if self.brain.fun.slot_open(0) else "closed") + ".]"
                if getattr(self.brain, "characters", None) is not None:
                    note += self.brain.characters.note()   # a character card is on
                prompt = (f"[{now}, {skills.TZ.key}; you: {self.brain.state_line()}]{note} "
                          f"the owner says (transcribed from speech, may have mistakes): {question}")
                for attempt in range(2):
                    async with asyncio.timeout(min(FIRST_S, ANSWER_TIMEOUT_S * 2)) as cm:
                        limit[:] = [cm]
                        output = await self._run(prompt, on_delta, on_tool)
                    await emit(chunker.flush())
                    if not spoken and not junk and output.strip() and not IGNORE.fullmatch(output.strip()):
                        await emit([output.strip()])         # nothing streamed: say the answer whole
                    final = " ".join(pending or before).strip()
                    round_rec["agent_ms"] = round((time.monotonic() - t0) * 1000)
                    if junk and not attempt and not round_rec.get("tools"):
                        log.info("agent wrote its tool call as words; nudging")
                        round_rec["nudged"] = True
                        junk = False
                        prompt = ("[note from your own body, not the owner] You wrote a tool call out as text, so it was "
                                  "not run and nothing was said. If you know the answer, just say it in one short line. "
                                  "Otherwise call the tool for real, then say the result. He asked: " + question)
                        continue
                    if attempt or round_rec.get("tools") or not unkept(final):
                        break
                    # The model said what it was about to do and stopped. Ask once.
                    log.info("agent promised %r without a tool call; nudging", final[:60])
                    round_rec["nudged"] = True
                    pending.clear()
                    prompt = ("[note from your own body, not the owner] You said you would do that but called no tool, "
                              "so nothing happened. Call the tools now, then say the result in one short line. "
                              "Do not repeat the line you already said.")
            except Exception as exc:
                log.warning("agent round failed: %r", exc)
                await self.interrupt_quietly()
                raise
            finally:
                self._bg = [t for t in self._bg if not t.done()]
                self.mcp = None
                self.run_id = ""
                self.last_used = time.monotonic()
                self.turns += 1
                self.last_answer = final
                round_rec["spoken"] = spoken
            return final

    async def interrupt_quietly(self) -> None:
        if not self.run_id:
            return
        try:
            async with self._client().post(f"{HERMES_URL}/v1/runs/{self.run_id}/stop",
                                           timeout=aiohttp.ClientTimeout(total=5)) as r:
                await r.read()
        except Exception:
            pass
