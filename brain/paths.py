"""Where one robot keeps everything that is its own.

A robot's profile is one folder: its memory, reminders, voice enrolment,
game state, personality, photos and per-robot settings. Back that folder
up, move it or mount it as a volume and the robot comes with it; a second
robot is the same code with a different folder.

BACON_PROFILE names the folder (default: profile/ beside this kit).

    profile/
      memory.md            long-term memory ("remember that ...")
      personality.md       optional: extra lines for its character, in plain words
      reminders.json  announced.json  last_dance.json
      state/               voice.json, fun.json, taught_music.json, daily check-ins
      config/              code_folders.json, the `filming` switch
      photos/              pictures it took
      ears/                the last few clips it heard (overwritten quickly)

Files from the old places (brain/, brain/state/, config/, photos/) are moved
in the first time this runs.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

log = logging.getLogger("bacon.paths")

ROOT = Path(__file__).resolve().parents[1]
BRAIN_DIR = Path(__file__).resolve().parent
PROFILE = Path(os.environ.get("BACON_PROFILE") or ROOT / "profile").expanduser()

MEMORY_FILE = PROFILE / "memory.md"
PERSONALITY_FILE = PROFILE / "personality.md"
REMINDERS_FILE = PROFILE / "reminders.json"
ANNOUNCED_FILE = PROFILE / "announced.json"
DANCE_FILE = PROFILE / "last_dance.json"
STATE_DIR = PROFILE / "state"
CONFIG_DIR = PROFILE / "config"
PHOTOS_DIR = Path(os.environ.get("BACON_PHOTO_DIR") or PROFILE / "photos").expanduser()

_LEGACY = [
    (BRAIN_DIR / "memory.md", MEMORY_FILE),
    (BRAIN_DIR / "reminders.json", REMINDERS_FILE),
    (BRAIN_DIR / "announced.json", ANNOUNCED_FILE),
    (BRAIN_DIR / "last_dance.json", DANCE_FILE),
    (BRAIN_DIR / "state", STATE_DIR),
    (ROOT / "config" / "code_folders.json", CONFIG_DIR / "code_folders.json"),
    (ROOT / "config" / "filming", CONFIG_DIR / "filming"),
    (ROOT / "photos", PHOTOS_DIR),
]


def migrate(pairs=None) -> list[str]:
    """Move files from the old places into the profile. Never overwrites."""
    moved = []
    for old, new in (_LEGACY if pairs is None else pairs):
        try:
            if not old.exists() or old.resolve() == new.resolve():
                continue
            if old.is_dir():
                new.mkdir(parents=True, exist_ok=True)
                for item in sorted(old.iterdir()):
                    if not (new / item.name).exists():
                        shutil.move(str(item), str(new / item.name))
                        moved.append(item.name)
                if not any(old.iterdir()):
                    old.rmdir()
            elif not new.exists():
                new.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(new))
                moved.append(old.name)
        except OSError as exc:
            log.warning("profile: could not move %s: %s", old, exc)
    return moved


def personality() -> str:
    """The owner's own lines for this robot's character ("" when there are none)."""
    try:
        return PERSONALITY_FILE.read_text().strip()[:4000]
    except OSError:
        return ""


for _d in (PROFILE, STATE_DIR, CONFIG_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # a read-only kit: say so once, keep going
        log.warning("profile: cannot create %s: %s", _d, exc)
_moved = migrate()
if _moved:
    log.info("profile: moved %d item(s) into %s", len(_moved), PROFILE)
