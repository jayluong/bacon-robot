#!/usr/bin/env python3
"""Save the robot's USB serial log to a file.

    .venv/bin/python tools/serial_log.py SECONDS OUT.log [--boot] [--port /dev/cu.usbmodemXXXX]

--boot restarts the robot first, so the log starts at power-on. Opening the
port can restart the robot anyway on some boards; keep that in mind when
reading reconnects in the gateway log.
"""
import argparse
import glob
import time

import serial

parser = argparse.ArgumentParser()
parser.add_argument("seconds", type=float)
parser.add_argument("out")
parser.add_argument("--boot", action="store_true", help="restart the robot first")
parser.add_argument("--port", help="default: the only /dev/cu.usbmodem* device")
args = parser.parse_args()
ports = [args.port] if args.port else sorted(glob.glob("/dev/cu.usbmodem*"))
if len(ports) != 1:
    raise SystemExit(f"Found {ports or 'no robot'} on USB; name one with --port.")
s = serial.Serial(ports[0], 115200, timeout=0.3)
if args.boot:
    s.dtr = False
    s.rts = True
    time.sleep(0.2)
    s.rts = False  # hard reset via RTS
end = time.time() + args.seconds
with open(args.out, "wb") as f:
    while time.time() < end:
        f.write(s.read(4096))
        f.flush()
