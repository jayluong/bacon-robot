# Bacon

Bacon is a desk robot with attitude: an M5Stack StackChan that talks back, looks around, plays games, guards the desk
and dances when he hears hip hop. He wakes to **"Hey Bacon"**.

**[Demo script](docs/DEMO.md) · [Architecture](docs/ARCHITECTURE.md) · [Faces](docs/FACES.md) · [Firmware](docs/FIRMWARE.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)**

## What he does

- **Talks.** Wake phrase, follow-up questions without it, a voice lock for the owner, web search, and optional apps.
- **Has feelings.** Thirteen moods on his face and the light ring under him. Insult him and he swears back in TV
  bleeps (a big one gets the finger). Compliment him and he blushes; three in a row and he turns diva.
- **Feels being handled.** Head pats, being picked up, shaken, tipped over, screen taps and swipes.
- **Plays.** Simon says, doodle guess, magic eight ball, slot machine, reflex game, photo booth.
- **Sees.** Describes the room, follows a face, and in sentry mode patrols and takes a mugshot of intruders.
- **Hears music.** Recognises the genre, puts on the matching outfit and dances. "It's a gangsta party" gets the full show.
- **Acts it out.** Every answer comes with body language he picks himself: a feeling (seventeen of them, each with its own
  ring animation and posture), head moves, and little marks drawn on his face (hearts, tears, an anger mark, zzz, a light
  bulb...). The model writes stage directions such as `*shrug*` or `*hearts*` into its reply and the brain performs them
  (`brain/stage.py`, `brain/gestures.py`, `brain/moods.py`). Ask him how he is feeling.
- **Makes noise.** Any sound effect on request ("do a lightsaber"), and original songs about anything you name, which he
  sings through his speaker and dances to. Needs an ElevenLabs key with Sound Effects and Music Generation turned on.

## How it fits together

```mermaid
flowchart LR
    R[Bacon<br/>microphones · face · camera · motors · lights]
    G[Gateway on the Mac<br/>audio · device tools]
    B[Brain<br/>conversation · games · moods]
    C[Claude]
    V[Voice service]
    R <-->|Wi-Fi| G
    G <-->|local HTTP| B
    B <-->|requests| C
    G <-->|speech synthesis| V
```

- `brain/` is the conversation loop, phrase book, moods, games, senses and optional account adapters.
- `src/` is the gateway and firmware checkout. `fork/bacon.patch` rebuilds our changes on the pinned upstream commit
  in `fork/UPSTREAM_BASE`; `fork/files/` holds readable copies.
- `avatar/` has the face and outfit generators and the files the robot loads.
- `tests/` has the brain and gateway suites.

## Setting up

Clone this repository, plug in a StackChan (new or already flashed) and run:

```bash
python3 tools/setup.py            # add --from PATH to bring .env and memory from another checkout
```

It installs everything, flashes the robot after asking and starts the services. See
[Setting up Bacon on a new robot](docs/SETUP.md).

## Running it

Both services run under launchd as `com.bacon.gateway` and `com.bacon.brain` and read this checkout's `.env`
(settings start with `BACON_` for the brain and `STACKCHAN_` for the gateway).

```bash
launchctl kickstart -k gui/$(id -u)/com.bacon.gateway
launchctl kickstart -k gui/$(id -u)/com.bacon.brain
PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/brain
PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/gateway
```

Logs are in `logs/`. `python3 tools/setup.py check` shows what is running and whether the robot is connected.

## Credits and licence

MIT; see [LICENSE](LICENSE). The firmware and gateway build on
[kisaragi-mochi/stackchan-mcp](https://github.com/kisaragi-mochi/stackchan-mcp), which builds on xiaozhi-esp32; the servo
library in the combined firmware is GPL-3.0. Notices for everything this project builds on are in
[THIRD_PARTY.md](THIRD_PARTY.md) and `LICENSES/`.
