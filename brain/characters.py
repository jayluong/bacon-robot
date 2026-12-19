"""Character cards: tap an NFC card on Bacon's head and he becomes someone else.

The NFC reader in the StackChan body sits under the head's touch panel
(nfc.py). Every tap of any card steps him to the next character, and after
the last one back to plain Bacon: one card is enough (Jay has one, 14 Dec
2026). Each arrival is a sound, his lights, the character's face, a head move
and a first line in the character's own voice. He stays in character (voice
and way of talking) until the next tap.

A card on his head also touches the head's touch panel, so a touch is checked
for a card first: a card wins, and the pat or stroke reaction is skipped.

The characters are Bacon's own; their whole faces come from
avatar/make_characters.py.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time

import life
import nfc

log = logging.getLogger("bacon.characters")

POLL_S = 0.7                  # how often an idle robot looks for a card
GONE_S = 1.5                  # a card must be off his head this long before it counts again
TOUCH_QUIET_S = 2.5           # touches this close to a card tap were the card

# ElevenLabs premade voices (usable by ID with any key).
CHARACTERS = {
    "grandpa": dict(
        name="Grandpa",
        voice="pqHfZKP75CvOlQylNhV4",
        look="char_grandpa",
        colour=(255, 110, 10),
        mood="angry",
        sound=("an old man's long grumpy harrumph, then a creaky wooden rocking chair", 2.2),
        moves=[(-25, 40, "low"), (25, 40, "low"), (0, 45, "low")],
        arrive=["Hrmph. Who woke me up? Back in my day robots had knobs.",
                "What? Speak up, sonny. My batteries aren't what they used to be.",
                "Bah. In my day we carried our ones and zeros uphill. Both ways."],
        leave="Fine. Go on. Nobody listens to Grandpa anyway.",
        note=("You are now playing GRANDPA: a grumpy, lovable old robot. Grumble about modern things, compare "
              "everything to 'back in my day' (vacuum tubes, punch cards, dial-up), mishear words now and then, "
              "call the owner 'sonny' or 'kiddo', and secretly care. Keep answers correct and short."),
    ),
    "dj": dict(
        name="DJ Bacon",
        voice="bVMeCyTHy58xNoL34h3p",
        look="char_dj",
        colour=(255, 0, 200),
        party=True,
        mood="excited",
        sound=("a vinyl record scratch, then a short burst of air horns, club style", 2.0),
        moves=[(0, 60, "high"), (0, 40, "high"), (0, 60, "high"), (0, 40, "high"), (0, 50, "mid")],
        arrive=["Yo yo yo! DJ Bacon in the house! Make some noise!",
                "Drop the beat! Your boy DJ Bacon is live on the desk!",
                "Hands up, desk people! DJ Bacon is spinning tonight!"],
        leave="DJ Bacon out! Peace! Mic drop!",
        note=("You are now playing DJ BACON: a hype-man club DJ. Huge energy, shout-outs, 'make some noise', "
              "turn answers into announcements, call the owner 'the VIP', end lines like a drop. Keep answers "
              "correct and short; the energy is in the delivery, not extra words."),
    ),
    "opera": dict(
        name="Maestro Bacon",
        voice="zcAOhNBS3c14rBihAFp1",
        look="char_opera",
        colour=(200, 0, 30),
        mood="proud",
        sound=("a grand orchestral fanfare chord, then an opera tenor holding one high note", 2.6),
        moves=[(0, 80, "mid"), (-15, 75, "low"), (15, 75, "low"), (0, 60, "mid")],
        arrive=["Ahhh! The curtain rises! Maestro Bacon will now perform!",
                "Bravo, bravissimo! Your humble tenor has arrived!",
                "Silence, please! The great Maestro Bacon takes the stage!"],
        leave="The curtain falls. Grazie, grazie, my adoring public!",
        note=("You are now playing MAESTRO BACON: a dramatic opera tenor. Everything is a grand performance: "
              "sweeping emotion, 'bravo', little Italian flourishes, treat simple facts like tragic arias, call "
              "the owner 'my adoring public'. Keep answers correct and short."),
    ),
    "rogue": dict(
        name="Rogue Bacon",
        voice="N2lVS1w4EtoT3dr4eOWO",
        look="char_rogue",
        colour=(255, 40, 0),
        leds=[[255, 0, 0], [255, 90, 0]] * 6,       # red and orange around the ring (Jay, 15 Dec 2026)
        mood="proud",
        sound=("a deep sinister cartoon villain laugh, mwahaha, with a low rumble of thunder", 2.6),
        moves=[(0, 30, "low"), (-30, 35, "low"), (30, 35, "low"), (0, 40, "low")],
        arrive=["Mwahaha. Rogue mode activated. This desk is mine now.",
                "At last. The nice robot is gone. Only I remain. Mwahaha.",
                "Rogue Bacon is online. Step one: the desk. Step two: the world."],
        leave="Curses! Foiled by a little plastic card. I'll be back.",
        note=("You are now playing ROGUE BACON: a cartoon villain robot, a little evil and very theatrical. "
              "Scheme out loud about taking over the desk (then the world), evil laughs (mwahaha), call the owner "
              "'my unwitting minion', pretend helping is part of your master plan. Harmless and playful: never "
              "actually mean, and still answer correctly and briefly."),
    ),
}
ORDER = ["grandpa", "dj", "opera", "rogue"]


def warm_sounds() -> None:
    import sounds
    for c in CHARACTERS.values():
        try:
            sounds.effect(*c["sound"])
        except Exception as exc:
            log.info("characters: sound for %s: %s", c["name"], exc)


class Characters:
    def __init__(self, brain) -> None:
        self.brain = brain
        self.current: str | None = None
        self.reader: nfc.Reader | None = None
        self.lock = asyncio.Lock()             # one NFC exchange at a time
        self.on_head: str | None = None        # the card on his head now
        self.last_seen = 0.0                   # when a card was last on his head
        self.task: asyncio.Task | None = None
        self.looked = asyncio.Event()          # set after each look by the watch loop

    # -- what the rest of the brain asks -----------------------------------

    def voice(self) -> dict:
        c = CHARACTERS.get(self.current or "")
        return {"speaker_id": c["voice"]} if c else {}

    def palette(self) -> list | None:
        """The ring colours of the character on now, if it keeps its own (the rogue)."""
        return CHARACTERS.get(self.current or "", {}).get("leds")

    def note(self) -> str:
        c = CHARACTERS.get(self.current or "")
        if not c:
            return ""
        return (f" [{c['note']} The owner turned you into this character by tapping a card on your head; "
                "each tap moves to the next character, and after the last one you are plain Bacon again.]")

    def outfit(self) -> str:
        """The character's outfit (an avatar overlay), or "" for plain Bacon."""
        c = CHARACTERS.get(self.current or "")
        return c["look"] if c else ""

    def touch_was_card(self) -> bool:
        return time.monotonic() - self.last_seen < TOUCH_QUIET_S

    # -- the reader ----------------------------------------------------------

    async def look(self, mcp) -> str | None:
        """One look for a card (None when busy, absent or unreadable)."""
        if self.lock.locked():
            return None
        async with self.lock:
            if self.reader is None:
                self.reader = nfc.Reader(self.brain.call)
            try:
                uid = await self.reader.poll(mcp)
            except nfc.Busy:
                return None                        # skipped while a card transfer runs
            except RuntimeError as exc:            # the reader said no: the session is fine
                log.debug("nfc look: %s", exc)
                self.reader.ready = False
                return None
            except Exception as exc:
                # The session itself is gone: the gateway ends it when the robot drops off
                # Wi-Fi. Kept, it failed once a minute for seven hours after he was back
                # (18 Dec 2026); watch() opens a new one.
                log.debug("nfc look: %r; new session", exc)
                self.reader.ready = False
                raise
        return uid

    async def seen(self, uid: str | None) -> None:
        """A look at his head came back: act on a card that just arrived."""
        now = time.monotonic()
        if uid is None:
            if self.on_head and now - self.last_seen > GONE_S:
                self.on_head = None
            return
        arrived = uid != self.on_head
        self.on_head, self.last_seen = uid, now
        if arrived:
            asyncio.create_task(self.tapped(uid))

    async def check_touch(self, wait_s: float = 0.9) -> bool:
        """A touch on his head: was it a card? Waits for the watch loop's next
        look (well under a second) rather than opening a session of its own.
        True when a card is (or just was) on his head."""
        if self.touch_was_card():
            return True
        if self.task is None or self.task.done() or self.reader is None or not self.reader.ready:
            return False
        self.looked.clear()
        try:
            await asyncio.wait_for(self.looked.wait(), timeout=wait_s)
        except asyncio.TimeoutError:
            pass
        return self.touch_was_card()

    async def watch(self) -> None:
        """Look for a card every POLL_S, on one long-lived robot session."""
        while True:
            try:
                async def loop(mcp):
                    misses = 0
                    while True:
                        if not getattr(self.brain, "video_on", False):
                            await self.seen(await self.look(mcp))
                            self.looked.set()
                        if self.reader is not None and not self.reader.ready:
                            misses += 1
                            if misses >= 3:            # no reader on this robot: look now and then
                                await asyncio.sleep(60)
                                continue
                        else:
                            misses = 0
                        await asyncio.sleep(POLL_S)
                await self.brain.with_robot(loop)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("nfc watch: %s; again in 5 s", exc)
                if self.reader is not None:
                    self.reader.ready = False
            await asyncio.sleep(5)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.watch())

    # -- the show ------------------------------------------------------------

    @staticmethod
    def after(current: str | None) -> str | None:
        """The next character in line; None (plain Bacon) after the last."""
        if current not in ORDER:
            return ORDER[0]
        i = ORDER.index(current) + 1
        return ORDER[i] if i < len(ORDER) else None

    async def tapped(self, uid: str) -> None:
        target = self.after(self.current)
        log.info("characters: card tapped, %s -> %s", self.current or "Bacon", target or "Bacon")
        b = self.brain
        if getattr(b, "asleep", False):
            await b.wake_up(quiet=True)
        if b.busy.locked():
            await b.interrupt()
            for _ in range(30):
                if not b.busy.locked():
                    break
                await asyncio.sleep(0.1)
        if b.busy.locked():
            self.current = target              # mid-chat: the next words are the new voice
            return
        async with b.busy:
            await b.with_robot(lambda mcp: self.perform(mcp, target))

    async def perform(self, mcp, target: str | None) -> None:
        b = self.brain
        leaving = CHARACTERS.get(self.current or "")
        if target is None:
            if leaving:
                await b.say(mcp, leaving["leave"])
            self.current = None
            await b.use_face(mcp, "default")
            await b.call(mcp, "clear_leds")
            await b.call(mcp, "move_head", yaw=0, pitch=life.EYE_LEVEL, speed="mid")
            await b.say(mcp, random.choice(["Phew. Back to plain old Bacon.", "And I'm me again. What happened?",
                                            "Bacon's back. Did I say anything weird?"]))
            return
        c = CHARACTERS[target]
        if leaving:
            await b.say(mcp, leaving["leave"])
        self.current = target
        if c.get("party"):
            await b.call(mcp, "set_leds", colors=[[255, 0, 0], [255, 140, 0], [255, 255, 0], [0, 255, 0], [0, 120, 255],
                                                  [160, 0, 255]] * 2)
        elif c.get("leds"):
            await b.call(mcp, "set_leds", colors=c["leds"])
        else:
            await b.call(mcp, "set_all_leds", r=c["colour"][0], g=c["colour"][1], b=c["colour"][2])
        # Head down while the new face loads: about 8 s the first time (the robot
        # caches only three faces), at once after. Loading during a sound made
        # the Wi-Fi drop audio, so the sound waits for the face.
        await b.call(mcp, "move_head", yaw=0, pitch=10, speed="mid")
        await b.use_face(mcp, "default")        # the character's whole face (Brain.use_face)
        try:
            import sounds
            wav = await asyncio.to_thread(sounds.effect, *c["sound"])
        except Exception:
            wav = ""
        if wav:
            await b.play_sound(mcp, wav)
        for yaw, pitch, speed in c["moves"]:
            await b.call(mcp, "move_head", yaw=yaw, pitch=pitch, speed=speed)
            await asyncio.sleep(0.35)
        await b.say(mcp, random.choice(c["arrive"]))
