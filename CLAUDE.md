# Bacon robot kit

Bacon is a StackChan desk robot. The firmware and gateway live in `src/`, rebuilt by `tools/bootstrap-src.sh` from
`fork/bacon.patch`. The brain is in `brain/`, and the services run under launchd on a Mac.

## Setting up a Mac or a new robot

Follow [docs/SETUP.md](docs/SETUP.md). In short: run `python3 tools/setup.py --no-flash` (add `--from PATH` when the
owner has an older checkout) and fix what it reports. When the owner says to flash, run
`.venv/bin/python tools/setup.py flash --wifi-ssid NAME --yes`: the Wi-Fi password comes from the Mac's keychain after
the owner approves a macOS dialog. Finish with `python3 tools/setup.py check`.

## Rules

- Flashing erases the robot. Never flash, over USB or over Wi-Fi (`tools/ota_update.py`), without the owner's go-ahead
  each time.
- Never commit `.env`, `profile/`, `backups/` or any copy of a robot's flash. `firmware/` holds only the tested
  images, refreshed with `tools/package_firmware.py`.
- After changing anything in `src/`, regenerate `fork/bacon.patch` and the copies in `fork/files/`. Check that the
  patch applied to `fork/UPSTREAM_BASE` reproduces `src/`.
- Tests: `PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/brain`, and the same with
  `tests/gateway`.
