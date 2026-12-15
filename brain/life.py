"""Small signs of life: looking at the owner while he talks, and not sitting frozen.

Eye contact. During a conversation the robot takes a quiet photo about once
a second, finds the nearest face with the same local detector the presence
check uses (OpenCV YuNet, nothing leaves the Mac), and turns its head toward
it. It holds still while it speaks (speech and photos share one line to the
robot) and while the camera tool is in use.

Idle life. When someone is at the desk and nothing is going on, the head
drifts a few degrees every so often and now and then glances aside. Never in
quiet hours, never mid-conversation.

Camera geometry was measured on the robot on 9 November 2026 by moving the
head a known angle and correlating the two photos: about 6.1 pixels per
degree of yaw and 7.2 per degree of pitch at 320x240. Turning right (yaw up)
moves the picture left; looking up (pitch up) moves it down.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import random
import time
from pathlib import Path

log = logging.getLogger("bacon.life")

EYE_CONTACT = os.environ.get("BACON_EYE_CONTACT", "0") == "1"
IDLE_LIFE = os.environ.get("BACON_IDLE_LIFE", "1") == "1"
FOLLOW_MINUTES = float(os.environ.get("BACON_FOLLOW_MINUTES", "5"))  # "follow me" switches itself off after this
FOLLOW_GAIN = 0.8        # follow mode corrects harder than eye contact, to keep up with someone walking
PX_PER_DEG_YAW = 6.1
PX_PER_DEG_PITCH = 7.2
AIM = (160, 105)       # where the face should sit in the 320x240 photo
GAIN = 0.6             # fraction of the error corrected per step (the scale is approximate)
DEADBAND_DEG = 4.0     # smaller errors are left alone, so it does not twitch
MAX_STEP_DEG = 14.0
YAW_LIMIT = 60
PITCH_MIN, PITCH_MAX = 8, 55
# Pitch 22 is about level. People are usually above him (standing, or sitting
# at a desk he is on), so he faces up, while resting and while someone talks
# to him (Jay, 12 Dec 2026). 45 since 14 Dec 2026: his neutral position, the
# same pitch the firmware holds at power-on (BOOT_INIT_PITCH_DEG).
EYE_LEVEL = int(os.environ.get("BACON_EYE_LEVEL", "45"))
LISTEN_POSE = (0, EYE_LEVEL)
REST_POSE = (0, EYE_LEVEL)


def aim_step(face_cx: float, face_cy: float, yaw: float, pitch: float) -> tuple[int, int] | None:
    """New (yaw, pitch) that turns the head toward a face at this pixel, or
    None when it is already close enough."""
    err_yaw = (face_cx - AIM[0]) / PX_PER_DEG_YAW
    err_pitch = (AIM[1] - face_cy) / PX_PER_DEG_PITCH
    if abs(err_yaw) < DEADBAND_DEG and abs(err_pitch) < DEADBAND_DEG:
        return None
    step_yaw = max(-MAX_STEP_DEG, min(MAX_STEP_DEG, err_yaw * GAIN))
    step_pitch = max(-MAX_STEP_DEG, min(MAX_STEP_DEG, err_pitch * GAIN))
    new_yaw = max(-YAW_LIMIT, min(YAW_LIMIT, yaw + step_yaw))
    new_pitch = max(PITCH_MIN, min(PITCH_MAX, pitch + step_pitch))
    return round(new_yaw), round(new_pitch)


# Where else to look for a face before a photo. Up first: someone sitting close
# has their face above the usual across-the-desk shot (seen 9 Dec 2026).
FIND_POSES = ((0, 34), (0, 50), (-30, 34), (30, 34))
FRAME_GAIN = 0.9       # a photo is framed in one or two firm steps, not eased into
FRAME_STEP_DEG = 28.0


def frame_step(face_cx: float, face_cy: float, angles: tuple[float, float]) -> tuple[int, int] | None:
    """Head angles that put a face at this pixel (320x240 terms) in the middle
    of the frame, or None when it is close enough already."""
    err_yaw = (face_cx - AIM[0]) / PX_PER_DEG_YAW
    err_pitch = (AIM[1] - face_cy) / PX_PER_DEG_PITCH
    if abs(err_yaw) < DEADBAND_DEG and abs(err_pitch) < DEADBAND_DEG:
        return None
    yaw = angles[0] + max(-FRAME_STEP_DEG, min(FRAME_STEP_DEG, err_yaw * FRAME_GAIN))
    pitch = angles[1] + max(-FRAME_STEP_DEG, min(FRAME_STEP_DEG, err_pitch * FRAME_GAIN))
    return round(max(-YAW_LIMIT, min(YAW_LIMIT, yaw))), round(max(PITCH_MIN, min(PITCH_MAX, pitch)))


def largest_face(faces) -> tuple[float, float] | None:
    """Centre of the biggest face YuNet found (rows of x, y, w, h, ...)."""
    if faces is None or len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])[:4]
    return float(x + w / 2), float(y + h / 2)


class Life:
    def __init__(self, brain) -> None:
        self.brain = brain
        self.pose = list(REST_POSE)
        self.hold_until = 0.0      # eye contact stands down (camera tool, head tool)
        self.tracking: asyncio.Task | None = None
        self.follow_task: asyncio.Task | None = None   # "follow me" is on while this runs
        self.follow_until = 0.0
        self.looks = 0             # photos taken for eye contact this conversation
        self.turns = 0             # head moves made for eye contact this conversation

    def hold(self, seconds: float) -> None:
        """Leave the head and camera alone for a while."""
        self.hold_until = max(self.hold_until, time.monotonic() + seconds)

    # -- framing a photo ------------------------------------------------------

    async def find_face(self, mcp, looks: int = 6, search: bool = True) -> bool:
        """Before a photo: find the nearest face and turn the head until it
        sits in the middle of the frame. With search, a few other poses are
        tried when nobody is in view. True when a face was found. Each look is
        one quick photo, about a second."""
        brain = self.brain
        poses = list(FIND_POSES) if search else []
        found = False
        for look in range(looks):
            photo = await brain.call(mcp, "take_photo", question="framing")
            path = photo.get("image_path", "") if isinstance(photo, dict) else ""
            if not path:
                break
            try:
                faces = await asyncio.to_thread(brain.senses.detect, path)
            finally:
                try:
                    Path(path).unlink()
                except OSError:
                    pass
            centre = largest_face(faces)
            if centre is None:
                if found or not poses:
                    break       # he moved out of frame, or there is nowhere else to look
                yaw, pitch = poses.pop(0)
                await brain.call(mcp, "move_head", yaw=yaw, pitch=pitch, speed="high")
                await asyncio.sleep(0.4)
                continue
            found = True
            width, height = getattr(brain.senses, "last_size", (320, 240))
            target = frame_step(centre[0] * 320 / width, centre[1] * 240 / height, await self._angles(mcp))
            if target is None:
                break           # centred
            await brain.call(mcp, "move_head", yaw=target[0], pitch=target[1], speed="mid")
            await asyncio.sleep(0.5)
        log.info("framing: %s after %d look(s)", "face centred" if found else "no face found", look + 1)
        return found

    async def _angles(self, mcp) -> tuple[float, float]:
        a = await self.brain.call(mcp, "get_head_angles")
        return float(a.get("yaw", 0)), float(a.get("pitch", LISTEN_POSE[1]))

    # -- eye contact ----------------------------------------------------------

    def start_tracking(self, mcp) -> None:
        if not EYE_CONTACT:
            # No camera tracking: still face where people usually are, so his
            # photos and his eyes are on them, not the desk (12 Dec 2026).
            if not self.following() and time.monotonic() >= self.hold_until:
                asyncio.create_task(self._face_listener(mcp))
            return
        if self.tracking is not None and not self.tracking.done():
            return
        self.looks = self.turns = 0
        self.tracking = asyncio.create_task(self._track(mcp))

    async def _face_listener(self, mcp) -> None:
        try:
            await self.brain.call(mcp, "move_head", yaw=LISTEN_POSE[0], pitch=LISTEN_POSE[1], speed="mid")
            self.pose = list(LISTEN_POSE)
        except Exception as exc:
            log.debug("face listener: %r", exc)

    async def stop_tracking(self) -> None:
        task, self.tracking = self.tracking, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
            log.info("eye contact: %d looks, %d head turns", self.looks, self.turns)

    async def _track(self, mcp) -> None:
        brain = self.brain
        try:
            await brain.call(mcp, "move_head", yaw=LISTEN_POSE[0], pitch=LISTEN_POSE[1], speed="mid")
            self.pose = list(LISTEN_POSE)
            while True:
                await asyncio.sleep(0.6)
                # Only while listening. A photo takes the robot about a second,
                # and the first words of an answer would wait behind it.
                if brain.speaking or brain.answering or time.monotonic() < self.hold_until:
                    continue
                photo = await brain.call(mcp, "take_photo", question="eye contact")
                path = photo.get("image_path", "")
                if not path:
                    continue
                self.looks += 1
                try:
                    faces = await asyncio.to_thread(brain.senses.detect, path)
                finally:
                    try:
                        Path(path).unlink()
                    except OSError:
                        pass
                centre = largest_face(faces)
                if centre is None or brain.speaking or brain.answering or time.monotonic() < self.hold_until:
                    continue
                # The maths is in 320x240 terms; firmware 19 took 640x480 photos, so scale.
                width, height = getattr(brain.senses, "last_size", (320, 240))
                centre = (centre[0] * 320 / width, centre[1] * 240 / height)
                target = aim_step(centre[0], centre[1], self.pose[0], self.pose[1])
                if target is not None:
                    await brain.call(mcp, "move_head", yaw=target[0], pitch=target[1], speed="mid")
                    self.pose = list(target)
                    self.turns += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("eye contact stopped: %s", exc)

    # -- follow me ------------------------------------------------------------

    def following(self) -> bool:
        return self.follow_task is not None and not self.follow_task.done()

    def set_follow(self, on: bool) -> str:
        """Start or stop turning the head to keep the nearest face in view."""
        if not on:
            if not self.following():
                return "You were not following."
            self.follow_task.cancel()
            return "Stopped following."
        try:
            import cv2  # noqa: F401
        except ImportError:
            return "Following needs the vision package (opencv), which is not installed."
        if self.following():
            self.follow_until = time.monotonic() + FOLLOW_MINUTES * 60
            return "Already following; the timer was reset."
        self.follow_until = time.monotonic() + FOLLOW_MINUTES * 60
        self.follow_task = asyncio.create_task(self._follow())
        return (f"Following now for up to {FOLLOW_MINUTES:g} minutes: your head will keep turning to face him. "
                "It works best in good light. He can say stop following.")

    async def _follow(self) -> None:
        brain = self.brain
        log.info("follow: on")
        self.follow_looks = self.follow_turns = 0
        try:
            while time.monotonic() < self.follow_until:
                try:
                    await brain.with_robot(self._follow_session)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.info("follow: robot link dropped (%s); retrying", exc)
                    await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            pass
        finally:
            log.info("follow: off after %d looks, %d head turns", self.follow_looks, self.follow_turns)
            self.follow_task = None
            try:
                async def settle(mcp):
                    await brain.call(mcp, "clear_leds")
                    if not brain.engaged():
                        await brain.call(mcp, "move_head", yaw=REST_POSE[0], pitch=REST_POSE[1], speed="low")
                await asyncio.shield(brain.with_robot(settle))
            except (asyncio.CancelledError, Exception):
                pass

    async def _follow_session(self, mcp) -> None:
        brain = self.brain
        missed, sweep = 0, 0
        lit = False
        while time.monotonic() < self.follow_until:
            await asyncio.sleep(0.15)
            # Speech and photos share one line to the robot, and a pose he asked for wins.
            if brain.speaking or brain.answering or time.monotonic() < self.hold_until:
                lit = False  # mood lights or a listening cue may have replaced ours
                await asyncio.sleep(0.4)
                continue
            if not lit and not brain.engaged():
                await brain.call(mcp, "set_all_leds", r=0, g=40, b=10)  # a dim green: follow mode is on
                lit = True
            photo = await brain.call(mcp, "take_photo", question="follow")
            path = photo.get("image_path", "")
            if not path:
                await asyncio.sleep(1.0)
                continue
            self.follow_looks += 1
            try:
                faces = await asyncio.to_thread(brain.senses.detect, path)
            finally:
                try:
                    Path(path).unlink()
                except OSError:
                    pass
            if brain.speaking or brain.answering or time.monotonic() < self.hold_until:
                continue
            centre = largest_face(faces)
            angles = await brain.call(mcp, "get_head_angles")
            yaw, pitch = float(angles.get("yaw", self.pose[0])), float(angles.get("pitch", self.pose[1]))
            if centre is None:
                missed += 1
                if missed >= 4 and missed % 2 == 0:
                    # Lost him: look left, ahead, right in turn until a face shows up.
                    sweep += 1
                    target = ((-45, 0, 45, 0)[sweep % 4], 24)
                    await brain.call(mcp, "move_head", yaw=target[0], pitch=target[1], speed="mid")
                continue
            missed = 0
            width, height = getattr(brain.senses, "last_size", (320, 240))
            err_yaw = (centre[0] * 320 / width - AIM[0]) / PX_PER_DEG_YAW
            err_pitch = (AIM[1] - centre[1] * 240 / height) / PX_PER_DEG_PITCH
            if abs(err_yaw) < DEADBAND_DEG and abs(err_pitch) < DEADBAND_DEG:
                continue
            new_yaw = max(-YAW_LIMIT - 20, min(YAW_LIMIT + 20, yaw + max(-22, min(22, err_yaw * FOLLOW_GAIN))))
            new_pitch = max(PITCH_MIN, min(PITCH_MAX + 10, pitch + max(-16, min(16, err_pitch * FOLLOW_GAIN))))
            await brain.call(mcp, "move_head", yaw=round(new_yaw), pitch=round(new_pitch), speed="high")
            self.pose = [round(new_yaw), round(new_pitch)]
            self.follow_turns += 1

    # -- idle life ------------------------------------------------------------

    async def idle_loop(self) -> None:
        await asyncio.sleep(45)
        next_move = time.monotonic() + random.uniform(15, 30)
        drifted = False
        while True:
            await asyncio.sleep(1.0)
            brain = self.brain
            hour = dt.datetime.now().hour
            someone_here = time.time() - brain.senses.last_seen < 180
            if not IDLE_LIFE or self.following() or brain.engaged() or brain.faces_loading or not 8 <= hour < 22:
                next_move = time.monotonic() + random.uniform(15, 30)
                continue
            if not someone_here:
                if drifted:  # nobody to perform for: settle back
                    drifted = False
                    await self._move(*REST_POSE, speed="low")
                continue
            if time.monotonic() < next_move:
                continue
            next_move = time.monotonic() + random.uniform(14, 38)
            try:
                if random.random() < 0.15:
                    side = random.choice((-1, 1)) * random.randint(18, 28)   # a glance aside
                    await self._move(side, REST_POSE[1] - 8, speed="mid")
                    await asyncio.sleep(random.uniform(1.0, 1.8))
                    if not brain.engaged():
                        await self._move(random.randint(-4, 4), REST_POSE[1], speed="low")
                else:
                    await self._move(random.randint(-9, 9), REST_POSE[1] + random.randint(-6, 3), speed="low")
                drifted = True
            except Exception as exc:
                log.debug("idle move: %s", exc)

    async def _move(self, yaw: int, pitch: int, speed: str) -> None:
        if self.brain.engaged():
            return
        await self.brain.with_robot(lambda mcp: self.brain.call(mcp, "move_head", yaw=yaw, pitch=pitch, speed=speed))
        self.pose = [yaw, pitch]
