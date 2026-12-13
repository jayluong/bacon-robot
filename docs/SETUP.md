# Setting up Bacon on a new robot

One command sets up the Mac side and flashes a StackChan plugged in over USB. It works on a brand-new,
never-flashed robot and on one that already runs Bacon.

## What you need

- A Mac with Homebrew, `git` and `uv` (`brew install uv`).
- An M5Stack StackChan (CoreS3, ESP32-S3, 16 MB flash) and a USB-C **data** cable. Some cables only charge.
- A 2.4 GHz Wi-Fi network shared by the Mac and the robot.
- Your keys in `.env`. If you have a working Bacon checkout already, `--from` copies its `.env`, memory, photos and
  caches, so there is nothing to type.
- For the Hermes mind, Hermes Agent installed at `~/.local/bin/hermes`. Without it Bacon answers with the Claude mind.

## Run it

```bash
git clone <this repository> bacon-robot
cd bacon-robot
python3 tools/setup.py                 # add --from PATH/TO/OLD/CHECKOUT to bring over an existing .env and memory
```

Plug the robot in before you start. The command:

1. checks for `git`, `uv` and libopus (installs libopus with Homebrew when it is missing);
2. rebuilds `src/` from the pinned upstream commit plus `fork/bacon.patch`;
3. creates `.venv` with the exact package set in `brain/requirements-lock.txt`;
4. copies `.env`, `profile/`, `cache/` and models from `--from`, or creates `.env` and stops so you can fill in the
   keys it lists;
5. downloads the face-detection model (checked against a fixed checksum);
6. writes the Hermes profile when `BACON_MIND=hermes`;
7. **erases and flashes the robot**:
   - It asks first.
   - It saves a full copy of what was on the robot to `backups/` (once per robot).
   - It writes `firmware/` with the robot's Wi-Fi and gateway token. You're asked for the Wi-Fi password, which is
     written only to the robot.
8. installs and starts the launchd services `com.bacon.gateway`, `com.bacon.brain` and `com.bacon.mind`;
9. waits for the robot to connect and reports its firmware.

Each step is skipped when it is already done, so running it again is safe. A robot already on Bacon is only
reflashed if you say yes.

Then say "Hey Bacon, say hello".

### Other commands

| Command | Does |
| --- | --- |
| `python3 tools/setup.py check` | Lists what is ready and what is missing, and whether the robot is connected |
| `.venv/bin/python tools/setup.py flash --wifi-ssid NAME` | Only flashes the robot on USB |
| `python3 tools/setup.py services` | Only rewrites and restarts the background services |
| `--no-flash` | Sets up the Mac but leaves the robot alone |
| `--wifi hotspot` | Writes no Wi-Fi: type it on the robot's own hotspot page instead (leave the gateway address empty) |
| `--port /dev/cu.usbmodemXXXX` | Picks the robot when more than one USB serial device is plugged in |
| `--yes` | Flashes without asking. The Wi-Fi password comes from `BACON_WIFI_PASSWORD`, or from the Mac's keychain (macOS asks you to approve) |
| `--no-backup` | Skips the backup of the robot's old contents |

## For an agent running this

Run `python3 tools/setup.py --no-flash` (add `--from PATH` when the owner has an older checkout) and fix what it
reports. Flashing erases the robot, so flash only when the owner says so:

```bash
.venv/bin/python tools/setup.py flash --wifi-ssid "<their 2.4 GHz network>" --yes
```

If this Mac has joined that network before, the password comes from its keychain. macOS shows the owner a dialog to
approve; tell them to expect it. Otherwise ask the owner to run the same command without `--yes` in their own
terminal, so they can type the password. Then run `python3 tools/setup.py check` to see the robot connect. Do not
commit `.env` or anything in `backups/`.

## If something goes wrong

- **No robot on USB:** try another cable. If the port still doesn't appear, hold the reset button for about two
  seconds until the green light shows; that is download mode. Then run the flash step again.
- **Flashed but never connects:**
  - Check that the network is 2.4 GHz and the password was right.
  - The robot's screen shows a setup hotspot when it cannot join. Flash again, or use `--wifi hotspot` and enter the
    Wi-Fi on that page.
  - Read `logs/gateway.log`.
- **Mac on a different network or VLAN from the robot:** the robot finds the Mac by mDNS at boot. Both need to be on
  the same network, or mDNS has to cross between them.
- **Back to the factory firmware:** write the copy in `backups/` with
  `.venv/bin/python -m esptool --chip esp32s3 --port PORT write-flash 0 backups/<file>.bin`.

## Updating the firmware in `firmware/`

1. Build from `src/firmware` (see [the firmware guide](FIRMWARE.md)).
2. Install it on a robot over Wi-Fi with `tools/ota_update.py` and test it.
3. Run `.venv/bin/python tools/package_firmware.py` and commit `firmware/`.
