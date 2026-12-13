#!/usr/bin/env python3
"""Copy a finished firmware build into firmware/ so a new robot can be flashed
without building (tools/setup.py flashes from there).

    .venv/bin/python tools/package_firmware.py [src/firmware/build]

Run it after a build that has been tested on a robot. It writes the five
images esptool needs and firmware/manifest.json with their flash offsets and
SHA-256 sums. The images hold no Wi-Fi details or device token: those are
written to the robot's settings partition by tools/setup.py.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "firmware"
NAMES = {  # build file -> name in firmware/
    "bootloader/bootloader.bin": "bootloader.bin",
    "partition_table/partition-table.bin": "partition-table.bin",
    "ota_data_initial.bin": "ota_data_initial.bin",
    "xiaozhi.bin": "bacon-app.bin",
    "generated_assets.bin": "assets.bin",
}


def built_at(app: bytes) -> str:
    """The __DATE__ __TIME__ the robot reports as fw_built."""
    m = re.search(rb"[A-Z][a-z]{2} [ 0-9]\d \d{4} \d\d:\d\d:\d\d", app)
    return m.group().decode() if m else ""


def main() -> None:
    build = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "src/firmware/build"
    args = json.loads((build / "flasher_args.json").read_text())
    by_file = {name: int(off, 16) for off, name in args["flash_files"].items()}
    missing = [f for f in NAMES if f not in by_file]
    if missing:
        raise SystemExit(f"flasher_args.json lacks {missing}; is this a full build?")
    OUT.mkdir(exist_ok=True)
    images = []
    for src, dst in NAMES.items():
        shutil.copyfile(build / src, OUT / dst)
        data = (OUT / dst).read_bytes()
        images.append({"file": dst, "offset": hex(by_file[src]),
                       "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    images.sort(key=lambda i: int(i["offset"], 16))
    manifest = {
        "chip": args["extra_esptool_args"]["chip"],
        "flash_args": args["write_flash_args"],
        "fw_built": built_at((OUT / "bacon-app.bin").read_bytes()),
        "nvs": {"offset": "0x9000", "size": "0x4000"},
        "images": images,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"firmware/ now holds the build from {manifest['fw_built']}")


if __name__ == "__main__":
    main()
