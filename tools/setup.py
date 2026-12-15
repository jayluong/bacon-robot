#!/usr/bin/env python3
"""Set up Bacon on this Mac and flash a StackChan plugged in over USB.

    python3 tools/setup.py                      # every step that is not done yet
    python3 tools/setup.py --from ~/old/bacon-robot
                                                # first bring over .env, memory, photos, caches
    python3 tools/setup.py check                # what is ready and what is missing
    python3 tools/setup.py flash                # only flash the robot on USB
    python3 tools/setup.py services             # only (re)install and start the Mac services

Steps, in order (each is skipped when already done):
  1. tools      uv, git and libopus are on this Mac
  2. source     src/ rebuilt from the pinned upstream plus fork/bacon.patch
  3. python     .venv with the exact working package set
  4. settings   .env (copied with --from, or created; you fill in the keys)
  5. models     the face-detection model Bacon uses to spot people
  6. hermes     the Hermes profile, when BACON_MIND=hermes
  7. flash      erase the robot on USB and write firmware/ plus its Wi-Fi and token
  8. services   launchd services com.bacon.gateway, com.bacon.brain (and com.bacon.mind);
                a second robot's checkout uses com.bacon.<BACON_INSTANCE>.* (docs/SECOND_ROBOT.md)
  9. robot      wait until the robot connects and report its firmware

Flashing erases the robot. A full backup of what was on it is saved to
backups/ first (once per robot), and the command asks before erasing unless
--yes is given. The Wi-Fi password is read from BACON_WIFI_PASSWORD or asked
for; it is written only to the robot, never to a file here.

Only Python's standard library is needed to start it.
"""
from __future__ import annotations

import argparse
import getpass
import glob
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV_PY = ROOT / ".venv" / "bin" / "python"
FIRMWARE = ROOT / "firmware"
BACKUPS = ROOT / "backups"
AGENTS = Path.home() / "Library" / "LaunchAgents"
YUNET = ROOT / "brain" / "models" / "face_detection_yunet_2023mar.onnx"
YUNET_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
YUNET_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
# Things that belong to one robot or one owner and are not in git.
CARRY = [".env", "profile", "cache", "brain/models", "models"]


class Stop(Exception):
    """A step cannot go on; the message says what to do."""


def say(msg: str) -> None:
    print(msg, flush=True)


def step(title: str) -> None:
    say(f"\n== {title}")


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    say("  $ " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def read_env() -> dict[str, str]:
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[key.strip()] = value
    return env


def ask_yes(question: str, assume: bool) -> bool:
    if assume:
        return True
    if not sys.stdin.isatty():
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


# 1 ---------------------------------------------------------------------------
def tools() -> None:
    step("1. tools")
    if sys.platform != "darwin":
        raise Stop("The services are launchd ones: run this on a Mac.")
    missing = [t for t in ("git", "uv") if not shutil.which(t)]
    if missing:
        raise Stop(f"Install {', '.join(missing)} first (uv: `brew install uv`, git: `xcode-select --install`).")
    if not any(Path(p).exists() for p in ("/opt/homebrew/lib/libopus.dylib", "/usr/local/lib/libopus.dylib")):
        if not shutil.which("brew"):
            raise Stop("Install Homebrew, then `brew install opus` (the robot's audio codec).")
        run(["brew", "install", "opus"])
    say("  git, uv and libopus are here")


# 2 ---------------------------------------------------------------------------
def source() -> None:
    step("2. source")
    if (ROOT / "src" / "gateway").is_dir() and (ROOT / "src" / "firmware").is_dir():
        say("  src/ is here")
        return
    if (ROOT / "src").exists():
        raise Stop("src/ exists but is incomplete. Move it aside and run this again.")
    run(["bash", ROOT / "tools" / "bootstrap-src.sh"])


# 3 ---------------------------------------------------------------------------
def python() -> None:
    step("3. python")
    if not VENV_PY.exists():
        run(["uv", "venv", ROOT / ".venv", "--python", "3.12"])
    run(["uv", "pip", "install", "--quiet", "--python", VENV_PY, "-r", ROOT / "brain" / "requirements-lock.txt"])
    run(["uv", "pip", "install", "--quiet", "--python", VENV_PY, "--no-deps", "-e", ROOT / "src" / "gateway"])
    say("  .venv is ready")


# 4 ---------------------------------------------------------------------------
def carry_from(other: Path) -> None:
    step(f"4a. bringing local files from {other}")
    other = other.expanduser().resolve()
    if other == ROOT:
        say("  that is this checkout; nothing to bring")
        return
    if not (other / ".env").exists():
        raise Stop(f"{other} has no .env; is it a Bacon checkout?")
    for name in CARRY:
        src, dst = other / name, ROOT / name
        if not src.exists():
            continue
        if src.is_dir():
            # Keep anything already here; add what is missing.
            for path in src.rglob("*"):
                target = dst / path.relative_to(src)
                if path.is_dir() or target.exists() or "__pycache__" in path.parts:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
            say(f"  {name}/")
        elif not dst.exists():
            shutil.copy2(src, dst)
            if name == ".env":
                os.chmod(dst, 0o600)
            say(f"  {name}")
        else:
            say(f"  {name} already here, kept")


def settings_problems(env: dict[str, str]) -> list[str]:
    problems = []
    if len(env.get("STACKCHAN_TOKEN", "")) < 32:
        problems.append("STACKCHAN_TOKEN (run tools/configure.py for a fresh one)")
    if not (env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN") or env.get("BACON_CLAUDE_LOGIN") == "1"):
        problems.append("ANTHROPIC_API_KEY, or ANTHROPIC_BASE_URL with ANTHROPIC_AUTH_TOKEN")
    engine = env.get("BACON_TTS_ENGINE", "fish")
    need = {"fish": ["FISH_AUDIO_API_KEY", "STACKCHAN_FISH_VOICE_OWNER"],
            "elevenlabs": ["STACKCHAN_ELEVENLABS_KEY", "STACKCHAN_ELEVEN_VOICE_OWNER"],
            "local": ["STACKCHAN_SPEECH_URL", "STACKCHAN_SPEECH_KEY"]}.get(engine, [])
    problems += [f"{k} (voice engine {engine})" for k in need if not env.get(k)]
    if not env.get("BACON_TIMEZONE"):
        problems.append("BACON_TIMEZONE (such as America/Los_Angeles)")
    return problems


def settings() -> dict[str, str]:
    step("4. settings")
    if not (ROOT / ".env").exists():
        run([VENV_PY, ROOT / "tools" / "configure.py"])
    env = read_env()
    problems = settings_problems(env)
    if problems:
        raise Stop("Fill these in .env, then run this again:\n    " + "\n    ".join(problems))
    say(f"  .env is complete (voice {env.get('BACON_TTS_ENGINE', 'fish')}, mind {env.get('BACON_MIND', 'claude')})")
    return env


# 5 ---------------------------------------------------------------------------
def models() -> None:
    step("5. models")
    if YUNET.exists() and hashlib.sha256(YUNET.read_bytes()).hexdigest() == YUNET_SHA:
        say("  face-detection model is here")
        return
    YUNET.parent.mkdir(parents=True, exist_ok=True)
    say(f"  downloading {YUNET.name} (OpenCV model zoo)")
    data = urllib.request.urlopen(YUNET_URL, timeout=60).read()
    if hashlib.sha256(data).hexdigest() != YUNET_SHA:
        raise Stop("The downloaded face-detection model has the wrong checksum; not using it.")
    YUNET.write_bytes(data)


# 6 ---------------------------------------------------------------------------
def hermes_binary() -> str | None:
    found = shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes")
    return found if Path(found).exists() else None


def hermes(env: dict[str, str]) -> bool:
    step("6. hermes")
    if env.get("BACON_MIND", "claude") != "hermes":
        say("  BACON_MIND is not hermes; the Claude mind answers")
        return False
    if not hermes_binary():
        say("  Hermes is not installed (~/.local/bin/hermes). Bacon will answer with the Claude mind\n"
            "  until it is; install Hermes Agent and run this again.")
        return False
    # A second robot's checkout has its own profile, API port and tool port (docs/SECOND_ROBOT.md).
    profile = env.get("BACON_HERMES_PROFILE", "bacon")
    home = Path.home() / ".hermes" / "profiles" / profile
    if not home.is_dir():
        run([hermes_binary(), "profile", "create", profile, "--no-alias"])   # fresh: nothing copied in
    api_port = urllib.parse.urlsplit(env.get("BACON_HERMES_URL") or "http://127.0.0.1:8643").port or 8643
    tools_url = f"http://127.0.0.1:{env.get('BACON_TOOLS_PORT', '8774')}/mcp"
    run([VENV_PY, ROOT / "tools" / "hermes_setup.py", "--home", str(home), "--api-port", str(api_port),
         "--tools-url", tools_url])
    return True


# 7 ---------------------------------------------------------------------------
# The StackChan's whole flash. A complete backup (read-flash 0 ALL) is exactly this long.
FLASH_BYTES = 16 * 1024 * 1024
MAC = re.compile(r"^\s*MAC:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})\b", re.I | re.M)


def usb_ports() -> list[str]:
    return sorted(glob.glob("/dev/cu.usbmodem*"))


def robot_identity(info: str) -> tuple[str, str]:
    """The robot's MAC address and flash size, from esptool's flash-id output.

    Both must be known before anything is erased (14 Dec 2026): the MAC names
    the robot's own backup, so a robot without one would share "unknown" with
    every other unidentified robot and could be erased with no backup of its
    own; and an unread flash size would let a board of the wrong size through."""
    mac = MAC.search(info)
    size = re.search(r"Detected flash size:\s*(\S+)", info)
    if not mac or mac.group(1).lower() in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        raise Stop("esptool did not report the robot's MAC address, which names its backup; nothing was erased.\n"
                   "Unplug it, plug it back in (or hold reset two seconds for download mode) and run this again.")
    if not size or size.group(1) == "Unknown":
        raise Stop("esptool could not read the robot's flash size; nothing was erased. Run this again, and if it\n"
                   "keeps happening, try another USB-C data cable.")
    if size.group(1) != "16MB":
        raise Stop(f"This board has {size.group(1)} of flash, not 16 MB; it is not the StackChan this firmware is for.")
    return mac.group(1).lower(), size.group(1)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_problem(path: Path) -> str | None:
    """Why a file in backups/ cannot stand in for the robot's backup, or None
    if it can: it must hold the whole flash, and match its .sha256 file when
    there is one (backups from before 14 Dec 2026 have none)."""
    size = path.stat().st_size
    if size != FLASH_BYTES:
        return f"it holds {size} bytes, not the {FLASH_BYTES} of a full backup"
    sidecar = path.with_name(path.name + ".sha256")
    if sidecar.exists():
        stored = (sidecar.read_text().split() or [""])[0].lower()
        if stored != sha256_of(path):
            return "it does not match its checksum file"
    return None


def existing_backup(tag: str) -> Path | None:
    for path in sorted(BACKUPS.glob(f"stackchan-{tag}-*.bin")):
        problem = backup_problem(path)
        if problem is None:
            return path
        say(f"  not counting backups/{path.name} as a backup: {problem}")
    return None


def save_backup(port: str, tag: str) -> Path:
    """Read the robot's whole flash into backups/, and only put it there once
    it is known to be complete: read into a .part file, check its length,
    have the robot compare it with its flash, store its SHA-256 alongside,
    then rename it into place. An interrupted read leaves no .bin behind, so
    the next run cannot mistake it for a backup and erase the robot."""
    backup = BACKUPS / f"stackchan-{tag}-{date.today():%Y-%m-%d}.bin"
    part = backup.with_name(backup.name + ".part")
    sidecar = backup.with_name(backup.name + ".sha256")
    part.unlink(missing_ok=True)
    say(f"  saving everything on the robot to {backup.relative_to(ROOT)} first (a few minutes)")
    try:
        esptool(port, "--baud", "921600", "read-flash", "0", "ALL", str(part))
        size = part.stat().st_size if part.exists() else 0
        if size != FLASH_BYTES:
            raise Stop(f"The backup came out {size} bytes, not {FLASH_BYTES}; nothing was erased. Run this again.")
        # The robot works out the checksum of its own flash and esptool compares it with the file.
        esptool(port, "verify-flash", "--flash-mode", "keep", "--flash-freq", "keep", "--flash-size", "keep",
                "0", str(part))
        tmp = sidecar.with_name(sidecar.name + ".part")
        tmp.write_text(f"{sha256_of(part)}  {backup.name}\n")
        os.replace(tmp, sidecar)
        os.replace(part, backup)
    finally:
        part.unlink(missing_ok=True)
    say(f"  backup checked against the robot and saved ({backup.name}, checksum in {sidecar.name})")
    return backup


def esptool(port: str, *args: str, capture: bool = False) -> subprocess.CompletedProcess:
    cmd = [VENV_PY, "-m", "esptool", "--chip", "esp32s3", "--port", port, *args]
    if capture:
        say("  $ " + " ".join(str(c) for c in cmd))
        out = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
        if out.returncode != 0:
            raise Stop("esptool could not talk to the robot:\n" + (out.stdout + out.stderr)[-1500:] +
                       "\nTry another USB-C data cable, or hold the robot's reset button for two seconds\n"
                       "(download mode, green light) and run this again.")
        return out
    return run(cmd)


def manifest() -> dict:
    data = json.loads((FIRMWARE / "manifest.json").read_text())
    for image in data["images"]:
        blob = (FIRMWARE / image["file"]).read_bytes()
        if hashlib.sha256(blob).hexdigest() != image["sha256"]:
            raise Stop(f"firmware/{image['file']} does not match firmware/manifest.json")
    return data


def nvs_image(folder: Path, token: str, ssid: str, password: str) -> Path:
    """The robot's settings partition: its Wi-Fi and the gateway token.
    Leaving websocket.url empty makes it find the Mac by mDNS at every boot."""
    def field(value: str) -> str:
        if any(c in value for c in ',"\n'):
            raise Stop("Wi-Fi names and passwords with commas, quotes or line breaks cannot be written; "
                       "use --wifi hotspot and type them on the robot's setup page instead.")
        return value
    rows = ["key,type,encoding,value", "websocket,namespace,,", f"token,data,string,{field(token)}"]
    if ssid:
        rows += ["wifi,namespace,,", f"ssid,data,string,{field(ssid)}", f"password,data,string,{field(password)}"]
    csv = folder / "nvs.csv"
    csv.write_text("\n".join(rows) + "\n")
    out = folder / "nvs.bin"
    subprocess.run([str(VENV_PY), "-m", "esp_idf_nvs_partition_gen", "generate", str(csv), str(out), "0x4000",
                    "--outdir", str(folder)], check=True, capture_output=True, text=True)
    csv.unlink()
    if not out.exists():
        raise Stop("Could not build the robot's settings image.")
    return out


def keychain_wifi_password(ssid: str) -> str | None:
    """The password this Mac saved for the network, if it has joined it. macOS
    shows a dialog asking for the Mac's password before handing it over."""
    known = subprocess.run(["security", "find-generic-password", "-D", "AirPort network password", "-a", ssid],
                           capture_output=True)
    if known.returncode != 0:
        return None
    say(f"  this Mac knows {ssid}: approve the macOS dialog to hand its password to the robot")
    out = subprocess.run(["security", "find-generic-password", "-D", "AirPort network password", "-a", ssid, "-w"],
                         capture_output=True, text=True)
    return out.stdout.rstrip("\n") if out.returncode == 0 and out.stdout.strip() else None


def wifi_details(args) -> tuple[str, str]:
    if args.wifi == "hotspot":
        return "", ""
    ssid = args.wifi_ssid or read_env().get("BACON_WIFI_SSID", "")
    if not ssid:
        if not sys.stdin.isatty():
            raise Stop("Give the robot's Wi-Fi name with --wifi-ssid NAME (2.4 GHz), or --wifi hotspot.")
        ssid = input("  Wi-Fi network for the robot (2.4 GHz): ").strip()
    password = os.environ.get("BACON_WIFI_PASSWORD")
    if password is None:
        password = keychain_wifi_password(ssid)
    if password is None:
        if not sys.stdin.isatty():
            raise Stop("Set BACON_WIFI_PASSWORD for the robot's Wi-Fi, or run this in a terminal to be asked.")
        password = getpass.getpass(f"  Password for {ssid} (not saved here): ")
    if len(ssid.encode()) > 32 or (password and not 8 <= len(password.encode()) <= 63):
        raise Stop("A Wi-Fi name is at most 32 bytes and a WPA password 8 to 63.")
    return ssid, password


def flash(args, env: dict[str, str], required: bool) -> bool:
    step("7. flash the robot")
    fw = manifest()
    ports = [args.port] if args.port else usb_ports()
    if not ports:
        if required:
            raise Stop("No robot on USB. Plug it in with a USB-C data cable (some cables only charge).")
        say("  no robot on USB; skipped")
        return False
    if len(ports) > 1:
        raise Stop(f"More than one USB serial device ({', '.join(ports)}); choose with --port.")
    port = ports[0]
    mac, size = robot_identity(esptool(port, "flash-id", capture=True).stdout)
    say(f"  robot {mac} on {port}, flash {size}")
    if not ask_yes(f"  Erase the robot on {port} and install Bacon (built {fw['fw_built']})?", args.yes):
        say("  not flashed (answer yes, or pass --yes)")
        return False
    ssid, password = wifi_details(args)
    BACKUPS.mkdir(exist_ok=True)
    tag = mac.replace(":", "")
    if args.no_backup:
        say("  no backup (--no-backup)")
    elif found := existing_backup(tag):
        say(f"  backup of {mac} already in backups/ ({found.name})")
    else:
        save_backup(port, tag)
    with tempfile.TemporaryDirectory() as tmp:
        nvs = nvs_image(Path(tmp), env["STACKCHAN_TOKEN"], ssid, password)
        flash_args = [a.replace("_", "-") if a.startswith("--") else a for a in fw["flash_args"]]
        pairs = []
        for image in fw["images"]:
            pairs += [image["offset"], str(FIRMWARE / image["file"])]
        pairs += [fw["nvs"]["offset"], str(nvs)]
        esptool(port, "erase-flash")
        esptool(port, "--baud", "921600", "write-flash", *flash_args, *pairs)
    if ssid:
        say(f"  flashed; the robot joins {ssid} and finds this Mac by itself")
    else:
        say("  flashed. On a phone, join the robot's Wi-Fi hotspot shown on its screen and enter your\n"
            "  2.4 GHz network there; leave the gateway address empty.")
    return True


# 8 ---------------------------------------------------------------------------
def label(name: str, env: dict[str, str] | None = None) -> str:
    """The launchd label of one service: com.bacon.<name>, or com.bacon.<instance>.<name>
    for a second robot's checkout on the same Mac (BACON_INSTANCE in its .env)."""
    instance = (env if env is not None else read_env()).get("BACON_INSTANCE", "").strip()
    return f"com.bacon.{instance}.{name}" if instance else f"com.bacon.{name}"


def service_plist(label: str, program: list[str], log: str, path_extra: str = "") -> dict:
    home = str(Path.home())
    env = {"PATH": path_extra + "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
           "HOME": home, "LANG": "en_US.UTF-8"}
    if not label.endswith(".mind"):
        env["CLAUDE_CONFIG_DIR"] = f"{home}/.bacon/claude"
    return {"Label": label, "ProgramArguments": program, "WorkingDirectory": str(ROOT),
            "EnvironmentVariables": env, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10,
            "ProcessType": "Interactive", "StandardOutPath": str(ROOT / "logs" / log),
            "StandardErrorPath": str(ROOT / "logs" / log)}


def services(with_mind: bool) -> None:
    step("8. services")
    (ROOT / "logs").mkdir(exist_ok=True)
    (Path.home() / ".bacon" / "claude").mkdir(parents=True, exist_ok=True)
    AGENTS.mkdir(parents=True, exist_ok=True)
    run_py = [str(VENV_PY), str(ROOT / "tools" / "run.py")]
    gateway, brain, mind = label("gateway"), label("brain"), label("mind")
    plists = {
        gateway: service_plist(gateway, run_py + ["gateway"], "gateway.log"),
        brain: service_plist(brain, run_py + ["brain"], "brain.log"),
    }
    if with_mind:
        plists[mind] = service_plist(mind, [str(ROOT / "tools" / "run-mind.sh")], "mind.log",
                                     path_extra=f"{Path.home()}/.local/bin:")
    domain = f"gui/{os.getuid()}"
    labels = [gateway, brain, mind]
    for name in labels:  # stop all first, including a mind that is no longer wanted
        subprocess.run(["launchctl", "bootout", f"{domain}/{name}"], capture_output=True)
    if not with_mind and (AGENTS / f"{mind}.plist").exists():
        (AGENTS / f"{mind}.plist").unlink()
    for name in labels:  # the mind starts last: it waits for the brain's tool port
        if name not in plists:
            continue
        path = AGENTS / f"{name}.plist"
        path.write_bytes(plistlib.dumps(plists[name]))
        run(["launchctl", "bootstrap", domain, str(path)])
    say(f"  running: {', '.join(plists)} (logs in logs/)")


# 9 ---------------------------------------------------------------------------
def robot_status() -> dict | None:
    out = subprocess.run([str(VENV_PY), str(ROOT / "tok.py"), "sensors_read", "{}"], cwd=ROOT,
                         capture_output=True, text=True, timeout=30)
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def wait_for_robot(seconds: int) -> None:
    step("9. robot")
    say(f"  waiting up to {seconds} s for the robot to connect")
    end = time.time() + seconds
    while time.time() < end:
        try:
            status = robot_status()
        except subprocess.TimeoutExpired:
            status = None
        if status and status.get("fw_built"):
            want = json.loads((FIRMWARE / "manifest.json").read_text())["fw_built"]
            note = "" if status["fw_built"] == want else f" (firmware/ holds {want}; flash to update)"
            say(f"  connected; firmware built {status['fw_built']}{note}")
            say('  Say "Hey Bacon, say hello" to check his voice.')
            return
        time.sleep(5)
    raise Stop("The robot did not connect. Check logs/gateway.log, that the Mac and robot share a network,\n"
               "and that the robot's screen is not showing its Wi-Fi setup page.")


def check() -> None:
    step("check")
    env = read_env()
    rows = [
        ("source", (ROOT / "src" / "gateway").is_dir()),
        ("python", VENV_PY.exists()),
        (".env", (ROOT / ".env").exists() and not settings_problems(env)),
        ("face model", YUNET.exists()),
        ("hermes", env.get("BACON_MIND") != "hermes" or bool(hermes_binary())),
        ("firmware/", (FIRMWARE / "manifest.json").exists()),
        ("services", all((AGENTS / f"{label(n)}.plist").exists() for n in ("gateway", "brain"))),
    ]
    for name, ok in rows:
        say(f"  {'ok     ' if ok else 'MISSING'} {name}")
    for problem in settings_problems(env) if (ROOT / ".env").exists() else []:
        say(f"          .env needs {problem}")
    ports = usb_ports()
    say(f"  USB    {', '.join(ports) if ports else 'no robot on USB'}")
    status = robot_status() if VENV_PY.exists() else None
    say(f"  robot  {'connected, firmware ' + status['fw_built'] if status and status.get('fw_built') else 'not connected'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", nargs="?", default="all", choices=["all", "check", "flash", "services"])
    parser.add_argument("--from", dest="source", type=Path, help="another Bacon checkout to copy .env, profile/ and caches from")
    parser.add_argument("--port", help="the robot's USB serial device, when more than one is plugged in")
    parser.add_argument("--wifi-ssid", help="the 2.4 GHz network the robot joins")
    parser.add_argument("--wifi", choices=["write", "hotspot"], default="write",
                        help="hotspot: type Wi-Fi on the robot's own setup page instead")
    parser.add_argument("--yes", action="store_true", help="erase and flash without asking")
    parser.add_argument("--no-backup", action="store_true", help="do not save the robot's old contents first")
    parser.add_argument("--no-flash", action="store_true", help="skip flashing even if a robot is on USB")
    args = parser.parse_args()
    try:
        if args.what == "flash" and args.no_flash:
            # Asked to flash and not to flash: do neither, before touching USB.
            raise Stop("`flash` and --no-flash ask for opposite things; nothing was done.\n"
                       "Leave out --no-flash to flash the robot, or run `check` to look without changing anything.")
        if args.what == "check":
            return check()
        if args.what == "flash":
            env = read_env()
            if len(env.get("STACKCHAN_TOKEN", "")) < 32:
                raise Stop("No STACKCHAN_TOKEN in .env yet: run the full setup first.")
            flash(args, env, True)
            return None
        tools()
        source()
        python()
        if args.source:
            carry_from(args.source)
        env = settings()
        models()
        with_mind = hermes(env)
        if args.what == "services":
            return services(with_mind)
        flashed = False if args.no_flash else flash(args, env, False)
        services(with_mind)
        wait_for_robot(240 if flashed else 90)
        say("\nBacon is set up.")
    except Stop as stop:
        say(f"\nStopped: {stop}")
        sys.exit(1)
    except subprocess.CalledProcessError as err:
        say(f"\nStopped: a command failed ({err.cmd[0]} exit {err.returncode}); see its output above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
