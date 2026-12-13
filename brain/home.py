"""Home Assistant: the robot reads the house and switches things by voice.

Set BACON_HASS_URL (for example https://ha.example.net) and BACON_HASS_TOKEN (a
long-lived access token made for the robot's own Home Assistant user) in
.env. Without both, the tool says it is not set up.

Reading works for every entity. Changing only works for the domains in
BACON_HOME_DOMAINS (default: light, switch, fan, scene, media_player,
climate, input_boolean), so a lock, an alarm or a garage door stays out of
reach unless the owner adds its domain on purpose.
"""

from __future__ import annotations

import difflib
import logging
import os
import re

import aiohttp

log = logging.getLogger("bacon.home")

URL = os.environ.get("BACON_HASS_URL", "").rstrip("/")
TOKEN = os.environ.get("BACON_HASS_TOKEN", "")
DOMAINS = {d.strip() for d in os.environ.get(
    "BACON_HOME_DOMAINS", "light,switch,fan,scene,media_player,climate,input_boolean").split(",") if d.strip()}
ACTIONS = ("list", "state", "turn_on", "turn_off", "toggle", "set", "scene")
COLOURS = {"red": (255, 0, 0), "orange": (255, 120, 0), "yellow": (255, 220, 0), "green": (0, 255, 0), "cyan": (0, 255, 255),
           "blue": (0, 0, 255), "purple": (160, 0, 255), "pink": (255, 80, 160), "white": (255, 255, 255),
           "warm": (255, 170, 90)}


def ready() -> bool:
    return bool(URL and TOKEN)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def match(states: list[dict], target: str, domains: set | None = None) -> list[dict]:
    """The entities a spoken name most likely means, best first. Every word of
    the name found in the friendly name wins; otherwise the closest spelling."""
    want = _words(target)
    if not want:
        return []
    pool = [s for s in states if domains is None or s["entity_id"].split(".")[0] in domains]
    scored = []
    for s in pool:
        name = str((s.get("attributes") or {}).get("friendly_name") or s["entity_id"].split(".", 1)[1])
        have = _words(name) + _words(s["entity_id"].split(".", 1)[1]) + [s["entity_id"].split(".")[0]]
        hits = sum(1 for w in want if w in have or w.rstrip("s") in have)
        if hits == len(want):
            scored.append((2.0 - len(have) * 0.01, s))       # all words there: shorter names first
        else:
            ratio = difflib.SequenceMatcher(None, " ".join(want), " ".join(_words(name))).ratio()
            if ratio >= 0.72:
                scored.append((ratio, s))
    scored.sort(key=lambda x: -x[0])
    if scored and scored[0][0] >= 1.0:
        scored = [x for x in scored if x[0] >= 1.0]
    return [s for _, s in scored[:6]]


def describe(s: dict) -> str:
    a = s.get("attributes") or {}
    name = a.get("friendly_name") or s["entity_id"]
    extra = []
    if a.get("unit_of_measurement"):
        return f"{name}: {s.get('state')} {a['unit_of_measurement']}"
    if isinstance(a.get("brightness"), (int, float)):
        extra.append(f"{round(a['brightness'] / 255 * 100)} percent")
    if a.get("current_temperature") is not None:
        extra.append(f"now {a['current_temperature']}, set to {a.get('temperature')}")
    return f"{name}: {s.get('state')}" + (f" ({', '.join(extra)})" if extra else "")


async def _request(method: str, path: str, body: dict | None = None):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
        async with http.request(method, URL + path, json=body,
                                headers={"Authorization": f"Bearer {TOKEN}"}) as resp:
            if resp.status == 401:
                raise PermissionError("Home Assistant refused the token")
            resp.raise_for_status()
            return await resp.json()


async def home(action: str, target: str = "", value: str = "") -> str:
    """One spoken request. Returns what to tell the owner."""
    if not ready():
        return "Home Assistant is not set up. The owner needs to put BACON_HASS_URL and BACON_HASS_TOKEN in the robot's settings."
    action = action.strip().lower()
    if action not in ACTIONS:
        return f"action must be one of: {', '.join(ACTIONS)}"
    try:
        states = await _request("GET", "/api/states")
    except PermissionError as exc:
        return f"{exc}. The owner needs to make a new token."
    except Exception as exc:
        log.warning("home: %r", exc)
        return "Home Assistant did not answer."

    if action == "list":
        words = _words(target)
        mine = [s for s in states if s["entity_id"].split(".")[0] in DOMAINS and s.get("state") != "unavailable"
                and (not words or any(w in _words(describe(s)) + [s["entity_id"].split(".")[0]] for w in words))]
        if not mine:
            return "Nothing matches that."
        on = [s for s in mine if s.get("state") in ("on", "playing", "heat", "cool")]
        return (f"{len(mine)} things, {len(on)} on. " + "; ".join(describe(s) for s in (on or mine)[:14]))[:1400]
    if action == "state":
        found = match(states, target)
        if not found:
            return f"Nothing called {target!r} in Home Assistant."
        return "; ".join(describe(s) for s in found[:4])

    domains = {"scene", "script"} & DOMAINS if action == "scene" else DOMAINS
    found = match(states, target, domains)
    if not found:
        elsewhere = match(states, target)
        if elsewhere:
            return (f"{describe(elsewhere[0])} is a {elsewhere[0]['entity_id'].split('.')[0]}, "
                    "which you are not allowed to change. You can only read it.")
        return f"Nothing called {target!r} that you can control."
    if len(found) > 1 and action != "scene":
        names = [(s.get("attributes") or {}).get("friendly_name") or s["entity_id"] for s in found]
        # Several lights with the same words ("office" -> lamp, ceiling): do them all only when they share a domain.
        if len({s["entity_id"].split(".")[0] for s in found}) > 1:
            return "Which one? " + ", ".join(names[:5])
    targets = found if action != "scene" else found[:1]
    done = []
    for s in targets:
        entity = s["entity_id"]
        domain = entity.split(".")[0]
        service, data = action, {"entity_id": entity}
        if action == "scene":
            service = "turn_on"
        elif action == "set":
            service = "turn_on"
            v = value.strip().lower()
            number = re.search(r"-?\d+(\.\d+)?", v)
            if domain == "light" and v in COLOURS:
                data["rgb_color"] = list(COLOURS[v])
            elif domain == "light" and number:
                data["brightness_pct"] = max(1, min(100, int(float(number.group()))))
            elif domain == "climate" and number:
                service, data["temperature"] = "set_temperature", float(number.group())
            elif domain == "media_player" and number:
                service, data["volume_level"] = "volume_set", max(0.0, min(1.0, float(number.group()) / 100))
            elif domain == "fan" and number:
                service, data["percentage"] = "set_percentage", max(0, min(100, int(float(number.group()))))
            else:
                return (f"Could not set {describe(s)} to {value!r}. Lights take a percent or a colour "
                        f"({', '.join(COLOURS)}); thermostats a temperature; speakers and fans a percent.")
        try:
            await _request("POST", f"/api/services/{domain}/{service}", data)
        except Exception as exc:
            log.warning("home %s %s: %r", service, entity, exc)
            return f"Home Assistant would not do that to {describe(s)}."
        done.append((s.get("attributes") or {}).get("friendly_name") or entity)
        log.info("home: %s.%s %s %s", domain, service, entity, {k: v for k, v in data.items() if k != "entity_id"})
    return f"Done: {action.replace('_', ' ')} {', '.join(done)}" + (f" to {value}" if action == "set" else "") + "."
