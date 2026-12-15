"""Bacon's body senses: head touch, motion, hand wave, presence, dance.

Robot events arrive from the gateway at the brain's /event endpoint
({"event": "robot", "event_type": ..., "subtype": ...}):

- touch/tap (head pat) and proximity/wave: like the wake phrase. During a
  conversation they mean "I'm talking" (Bacon says "Yeah?").
- touch/stroke: ends a conversation; when idle, a cute reaction.
- motion/picked_up, put_down, shake, tipped, upright: a short spoken
  reaction, only when idle, rate limited.

Presence: while idle (and outside quiet hours) the robot takes a photo
every PRESENCE_EVERY_S, the Mac looks for a face with OpenCV YuNet (local, no
upload; brain/models/face_detection_yunet_2023mar.onnx from opencv_zoo), and Bacon greets the owner when he shows up after being away for
PRESENCE_AWAY_S. Presence photos are deleted right after the check.

Dance: gateway beat mode (head sway and LED flashes on the music's beat)
for DANCE_S seconds or until a head stroke.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import time
from pathlib import Path

import lines as phrases

log = logging.getLogger("bacon.senses")

PRESENCE_EVERY_S = int(os.environ.get("BACON_PRESENCE_EVERY_S", "20"))
PRESENCE_AWAY_S = int(os.environ.get("BACON_PRESENCE_AWAY_S", "600"))
GREET_COOLDOWN_S = int(os.environ.get("BACON_GREET_COOLDOWN_S", "1800"))
YUNET = Path(__file__).with_name("models") / "face_detection_yunet_2023mar.onnx"
DANCE_S = int(os.environ.get("BACON_DANCE_S", "45"))

# Each line carries a voice direction for Fish Audio's drama-3: a bracketed cue
# before the words, written the way you would brief a voice actor. The cue is
# sent with the line and never spoken. Cues stay short so the directed line
# still fits the gateway's 60 character speech cache and a reaction plays at
# once. BACON_VOICE_DIRECTIONS=0 sends the plain lines again.
# Only Fish reads the cues; other engines would say them aloud, so they default to off there.
# "local" (self-hosted voices) filters them per voice in the gateway (tts/openai_speech.py).
VOICE_DIRECTIONS = os.environ.get(
    "BACON_VOICE_DIRECTIONS", "1" if os.environ.get("BACON_TTS_ENGINE", "fish") in ("fish", "local") else "0") != "0"
STROKE_BYE = os.environ.get("BACON_STROKE_BYE", "0") == "1"
# A lift must come at least LIFT_TOUCH_GAP after a touch, LIFT_SELF_MOVE_S
# after the robot last turned its own head, and hold for LIFT_CONFIRM_S with
# no touch or put-down (8 Dec: 1.5/1.0 still called a pat "airborne").
LIFT_TOUCH_GAP = float(os.environ.get("BACON_LIFT_TOUCH_GAP", "3.0"))
LIFT_CONFIRM_S = float(os.environ.get("BACON_LIFT_CONFIRM_S", "1.5"))
LIFT_SELF_MOVE_S = float(os.environ.get("BACON_LIFT_SELF_MOVE_S", "2.5"))
# All through that wait it must be in a hand: the motion reading (about 0.005 g
# at rest on the desk) is taken LIFT_SAMPLES times across it, and all but
# LIFT_STILL_OK of them must show movement. A bump or a quick slide across the
# desk goes still again inside the wait (9 and 10 Dec). Tilt is not used: the
# sensor is in the head, so it tilts whenever he looks up or down.
LIFT_HELD_MOTION = float(os.environ.get("BACON_LIFT_HELD_MOTION", "0.02"))
LIFT_SAMPLES = 6
LIFT_STILL_OK = int(os.environ.get("BACON_LIFT_STILL_OK", "1"))

# The lines and their moods live in lines.py with the rest of the phrase book.
REACTIONS = phrases.REACTIONS


def directed(cue: str, line: str, on: bool | None = None) -> str:
    """The line as sent to the voice: "[cue] line", or the plain line when
    directions are off or there is no cue."""
    on = VOICE_DIRECTIONS if on is None else on
    return f"[{cue}] {line}" if on and cue else line


class Senses:
    def __init__(self, brain) -> None:
        self.brain = brain
        self.last_reaction: dict[tuple, float] = {}
        self.last_seen = 0.0
        self.present_since = 0.0  # start of the current unbroken stretch at the desk
        self.last_absent_start = time.time()
        self.last_greet = 0.0
        self._cascade = None
        self.last_touch = 0.0  # monotonic time of the last head touch or screen touch
        self.last_put_down = 0.0
        self.lift_said = False  # "Thanks for the ride" only after a lift it reacted to

    # -- events -----------------------------------------------------------

    async def on_robot_event(self, ev: dict) -> None:
        kind = (ev.get("event_type"), ev.get("subtype"))
        log.info("robot event %s/%s", *kind)
        if kind[0] in ("touch", "screen"):
            self.last_touch = time.monotonic()
        elif kind == ("motion", "put_down"):
            self.last_put_down = time.monotonic()
        chars = getattr(self.brain, "characters", None)
        if kind[0] == "touch" and chars is not None and await chars.check_touch():
            # A card tapped on his head presses the touch panel too: the card wins.
            log.info("touch %s was a character card", kind[1])
            return
        fun = getattr(self.brain, "fun", None)
        if fun is not None and fun.offer(kind):
            return  # a game was waiting for exactly this
        if fun is not None and (getattr(fun, "armed", False) or kind == ("screen", "swipe_left")) \
                and await fun.guard_event(kind):
            return  # sentry mode: a touch, a lift or a hand close by sets it off
        if getattr(self.brain, "asleep", False):
            # Asleep: a touch on the head or the screen wakes it; being moved or waved at does not.
            if kind[0] in ("touch", "screen"):
                await self.brain.wake_up()
            return
        # A touch on the head or a tap on the screen puts away a video or a card. Swipes
        # keep their meaning during one (volume, stop).
        if (kind[0] == "touch" or kind in (("screen", "tap"), ("screen", "hold"))) \
                and getattr(self.brain, "video_on", False) and await self.brain.stop_video():
            log.info("video stopped by a touch")
            return
        if (kind[0] == "touch" or kind in (("screen", "tap"), ("screen", "hold"))) \
                and getattr(self.brain, "face_set", "") == "picture" and await self.brain.put_picture_away():
            log.info("picture put away by a touch")
            return
        if kind[0] == "screen":
            # A tap already opens the microphone (the ears report it as a wake); the rest are gestures.
            if kind[1] != "tap" and fun is not None:
                try:
                    await fun.on_screen(kind[1])
                except Exception as exc:
                    log.warning("screen gesture %s failed: %s", kind[1], exc)
            return
        if kind[0] == "motion" and str(kind[1]).startswith("head_"):
            kind = ("motion", "head_moved")
        if kind in (("touch", "tap"), ("proximity", "wave")):
            if time.time() - self.last_reaction.get(("pat",), 0) < 2.5:
                return  # one pat, not three
            if kind == ("proximity", "wave") and not self.brain.busy.locked():
                # Hands move near the robot all the time (13:38 on a call): a
                # wave stops a dance or interrupts, but never starts a chat.
                log.info("wave ignored while idle")
                return
            self.last_reaction[("pat",)] = time.time()
            if not self.brain.start_turn({"event": "wake", "wake_word": f"head {kind[1]}", "question": ""}):
                # Mid-conversation: stop talking at once, then "Yeah?".
                log.info("%s/%s while busy: interrupting", *kind)
                await self.brain.interrupt()
                await self.brain.utterances.put({"event": "wake", "wake_word": kind[1]})
            return
        if kind == ("touch", "stroke") and self.brain.busy.locked():
            # The head sensor reports strokes nobody made while the robot is
            # talking and moving its head, and each one ended the chat with
            # "Catch you later". Off unless BACON_STROKE_BYE=1.
            if STROKE_BYE:
                await self.brain.utterances.put({"event": "stroke"})
                return
            # Only a stroke while it is quietly listening counts as a pet:
            # one that arrives while it talks or moves is the sensor, not a hand.
            since = getattr(self.brain, "listening_since", 0.0)
            if not since or time.monotonic() - since < 1.0 or time.time() - self.last_reaction.get(kind, 0) < 8:
                log.info("stroke during a chat ignored")
                return
            self.last_reaction[kind] = time.time()
            await self.brain.utterances.put({"event": "pet"})
            return
        if kind == ("motion", "picked_up") and not await self._real_lift():
            return
        if kind == ("motion", "put_down"):
            if not self.lift_said:
                return
            self.lift_said = False
        if kind in REACTIONS and not self.brain.busy.locked():
            if time.time() - self.last_reaction.get(kind, 0) < 20:
                return
            if kind == ("motion", "picked_up"):
                self.lift_said = True
            self.last_reaction[kind] = time.time()
            mood, lines = REACTIONS[kind]
            cue, line = phrases.choose(kind, lines)
            await self.brain.quick_say(directed(cue, line), mood)

    async def _real_lift(self) -> bool:
        """The body's motion sensor also fires on a tap or stroke of the head
        (the jolt), on its own head turning, and on the speaker during a video:
        "Hey, I'm airborne!" on the desk (8 Dec). Count a lift only with no
        touch from 3 s before to 1.5 s after, no head move of its own in the
        last 2.5 s, no video, no put-down within the wait, and movement all
        through the wait: in the air for the full 1.5 s."""
        t0 = time.monotonic()
        if getattr(self.brain, "video_on", False) or t0 - self.last_touch < LIFT_TOUCH_GAP:
            log.info("picked_up ignored (touch or video)")
            return False
        if t0 - getattr(self.brain, "last_self_move", 0.0) < LIFT_SELF_MOVE_S:
            log.info("picked_up ignored (its own head just moved)")
            return False
        samples = await self._watch(LIFT_CONFIRM_S)
        if self.last_touch >= t0 or self.last_put_down >= t0 or getattr(self.brain, "video_on", False):
            log.info("picked_up ignored (touch or put-down right after)")
            return False
        if samples is not None and not self.held(samples):
            log.info("picked_up ignored (not in the air for %.1f s: motion %s)", LIFT_CONFIRM_S,
                     " ".join(f"{m:.3f}" for m in samples))
            return False
        return True

    def note_rest(self, sensors: dict) -> None:
        """Kept for fun.ambient_tick; the resting pose is no longer used."""

    def held(self, samples: list[float]) -> bool:
        """Whether these motion readings, taken across the wait, are a robot
        kept in a hand: moving in all but LIFT_STILL_OK of them."""
        still = sum(1 for m in samples if m < LIFT_HELD_MOTION)
        return bool(samples) and still <= LIFT_STILL_OK

    async def _watch(self, seconds: float) -> list[float] | None:
        """The motion reading LIFT_SAMPLES times across `seconds`. None when it
        cannot be read (then the lift counts as it did before, on time alone)."""
        t0 = time.monotonic()

        async def read(mcp):
            out = []
            for i in range(LIFT_SAMPLES):
                due = t0 + seconds * (i + 1) / LIFT_SAMPLES
                await asyncio.sleep(max(0.0, due - time.monotonic()))
                out.append((await self.brain.call(mcp, "sensors_read")).get("motion"))
            return out

        try:
            samples = await asyncio.wait_for(self.brain.with_robot(read), seconds + 4.0)
        except Exception as exc:
            log.debug("lift check: %s", exc)
            samples = None
        if samples is None or any(not isinstance(m, (int, float)) for m in samples):
            await asyncio.sleep(max(0.0, t0 + seconds - time.monotonic()))
            return None
        return [float(m) for m in samples]

    # -- presence ---------------------------------------------------------

    def detect(self, path: str):
        """Faces in a photo, as YuNet rows (x, y, w, h, landmarks..., score),
        or None. Local OpenCV; on the robot's own photos it found the owner in 9
        of 10 face shots and 0 of 20 empty-room shots."""
        import cv2

        img = cv2.imread(path)
        if img is None:
            return None
        self.last_size = (img.shape[1], img.shape[0])  # eye contact scales by this
        if self._cascade is None:
            self._cascade = cv2.FaceDetectorYN.create(str(YUNET), "", (img.shape[1], img.shape[0]), 0.7, 0.3, 50)
        self._cascade.setInputSize((img.shape[1], img.shape[0]))
        _, faces = self._cascade.detect(img)
        return faces

    def _faces(self, path: str) -> int:
        faces = self.detect(path)
        return 0 if faces is None else len(faces)

    async def presence_loop(self) -> None:
        await asyncio.sleep(30)
        while True:
            await asyncio.sleep(PRESENCE_EVERY_S)
            now_local = dt.datetime.now()
            if now_local.hour >= 22 or now_local.hour < 8 or self.brain.busy.locked():
                continue
            try:
                path = await self.brain.quiet_photo()
            except Exception as exc:
                log.debug("presence photo failed: %s", exc)
                continue
            if not path:
                continue
            try:
                n = await asyncio.to_thread(self._faces, path)
            except Exception as exc:
                # Never let one bad check (e.g. cv2 mid-reinstall) end the loop.
                log.warning("presence check failed: %s", exc)
                n = 0
            finally:
                try:
                    Path(path).unlink()
                except OSError:
                    pass
            now = time.time()
            if n:
                away = now - self.last_seen if self.last_seen else now - self.last_absent_start
                if not self.present_since or away > 300:
                    self.present_since = now  # a gap of five minutes counts as a break
                self.last_seen = now
                if away >= PRESENCE_AWAY_S and now - self.last_greet >= GREET_COOLDOWN_S \
                        and not self.brain.busy.locked():
                    self.last_greet = now
                    log.info("presence: the owner back after %.0f s", away)
                    asyncio.create_task(self.brain.greet())
