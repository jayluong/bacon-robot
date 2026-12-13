# A robot's home on a server

One robot = one home: three containers from one image, sharing localhost and
one `/profile` volume. A second robot is the same image with its own volume,
token and address.

| Container | Command | Ports |
|---|---|---|
| gateway | `gateway` (default) | **8080, the one public port** (`deploy/front.py`): the robot's WebSocket, camera uploads and file downloads, and `GET /health`. Behind it, internal: 8765 WebSocket, 8766 capture, 8767 |
| brain | `brain` | 8771 internal (`GET /health` answers `{"ok": true, "busy": false}`), 8772 model adapter, 8774 the body's tools for the mind |
| mind | `mind` | 8643 internal: the Hermes API server (`GET /health`). Only with `BACON_MIND=hermes` |

`GET /health` on 8080 answers `{"ok": true, "gateway": true, "brain": {...}}`, and 503 until the
gateway listens. The brain is reported, not required: the robot can connect before the brain is up.

Start order looks after itself: the mind waits for the brain's tool server, and for the first
75 seconds after the mind starts the brain answers with its built-in Claude mind.
The mind keeps its own home (memory, conversations, an SQLite `state.db`) in `/profile/hermes`;
stop the mind container before copying that folder.

Build from the kit root: `docker build -f deploy/Dockerfile -t stackchan-home .`

## What is in `/profile` (back this up)

`memory.md`, `personality.md` (optional, the owner's own words for its
character), `reminders.json`, `state/` (voice enrolment, games, taught music),
`config/`, `photos/`, `videos/`, `logs/`, `home/` (short-lived audio clips).
See `brain/paths.py`.

## Settings (environment variables; secrets from the platform's secret store)

Per robot: `STACKCHAN_TOKEN` (32+ characters, the same one the robot holds),
`STACKCHAN_WAKE_NAME`, `BACON_FACE`, `BACON_TTS_ENGINE` and that
engine's key and voice ID, `BACON_TIMEZONE`.
Model: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `BACON_AGENT_MODEL`.
Mind: `BACON_MIND=hermes`, and two secrets you make up, the same in the brain and mind
containers: `BACON_HERMES_KEY` and `BACON_TOOLS_TOKEN` (32+ random characters each).
Address: `VISION_URL`, the full address the robot uploads photos to
(`https://<home address>/capture` behind an HTTPS entry).
Optional: `BACON_HASS_URL`, `BACON_HASS_TOKEN`, and the feature switches
listed in `.env.example`. Leave the owner-only ones (Google, Stripe, code
tasks) unset for a robot that belongs to someone else.

## Pointing a robot at its home

No flashing needed. While the robot is still connected to its current gateway,
call that gateway's `gateway_config_set` tool with the new `url`
(`ws://<home address>:8080/...`, or `wss://<home address>/...` behind an HTTPS entry; same form as `gateway_config_get` shows) and
`token`. The robot stores it and uses it on its next reconnect. Keep the old
gateway running until the robot shows up at the new one, so it can be pointed
back if the new address is wrong.
