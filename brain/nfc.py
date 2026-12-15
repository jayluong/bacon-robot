"""Bacon's NFC reader: the ST25R3916 in the StackChan body (0x50, internal I2C).

The firmware tool self.nfc.run (gateway: nfc_run) runs a short script of I2C
steps in one call; this module writes those scripts and reads the answers. It
speaks enough ISO 14443-A to see a card and read its UID: REQA, then the
anticollision and select cascade (4-, 7- and 10-byte UIDs). MIFARE cards and
fobs, NTAG stickers and most hotel and transit-style cards are type A.

The field is only on while polling, a few milliseconds at a time.

Register map and commands from the ST25R3916 datasheet (DS12484), as used by
ST's RFAL library.
"""

from __future__ import annotations

import logging

log = logging.getLogger("bacon.nfc")

# Operation bytes (first byte after the I2C address)
def W(reg: int) -> int:          # register write
    return reg & 0x3F


def R(reg: int) -> int:          # register read
    return 0x40 | (reg & 0x3F)


FIFO_LOAD = 0x80
FIFO_READ = 0x9F

# Registers
IO_CONF2 = 0x01
OP_CONTROL = 0x02
MODE = 0x03
BIT_RATE = 0x04
ISO14443A = 0x05
IRQ_MASK_MAIN = 0x16          # four mask registers, 0x16..0x19
IRQ_MAIN = 0x1A               # four interrupt registers, 0x1A..0x1D (reading clears them)
FIFO_STATUS1 = 0x1E
NUM_TX_BYTES1 = 0x22
IC_IDENTITY = 0x3F

# Direct commands
SET_DEFAULT = 0xC1
STOP = 0xC2
TRANSMIT_WITH_CRC = 0xC4
TRANSMIT_WITHOUT_CRC = 0xC5
TRANSMIT_REQA = 0xC6
TRANSMIT_WUPA = 0xC7
ADJUST_REGULATORS = 0xD6
CLEAR_FIFO = 0xDB

# Operation control bits
EN, RX_EN, TX_EN = 0x80, 0x40, 0x08

# Main interrupt bits
I_OSC, I_RXS, I_RXE, I_TXE, I_COL = 0x80, 0x20, 0x10, 0x08, 0x04
# Error interrupt bits
I_CRC, I_PAR, I_ERR2, I_ERR1 = 0x80, 0x40, 0x20, 0x10

SEL = (0x93, 0x95, 0x97)      # the three cascade levels
CASCADE_TAG = 0x88


# -- script steps -------------------------------------------------------------

def write(*data: int) -> list[int]:
    return [1, len(data), *data]


def read(op: int, n: int) -> list[int]:
    return [2, 1, op, n]


# The firmware waits in whole ticks of 10 ms and rounds down: a 3 ms wait was
# no wait at all, and the card's answer was read while it was still arriving
# (14 Dec 2026). Every wait is at least one tick.
TICK_MS = 10


def wait(ms: int) -> list[int]:
    return [3, max(TICK_MS, min(100, -(-int(ms) // TICK_MS) * TICK_MS))]


def cmd(c: int) -> list[int]:
    return write(c)


def set_reg(reg: int, value: int) -> list[int]:
    return write(W(reg), value)


def tx_bytes(n_bytes: int, n_bits: int = 0) -> list[int]:
    """Set how much the next transmit sends (registers 0x22, 0x23)."""
    n = (n_bytes << 3) | (n_bits & 7)
    return write(W(NUM_TX_BYTES1), (n >> 8) & 0xFF, n & 0xFF)


def collect(fifo_max: int) -> list[int]:
    """Read the four interrupt registers, the two FIFO status registers and
    up to fifo_max FIFO bytes."""
    return read(R(IRQ_MAIN), 4) + read(R(FIFO_STATUS1), 2) + read(FIFO_READ, fifo_max)


# -- whole scripts ------------------------------------------------------------

def init_script() -> list[int]:
    """Power-on setup: defaults, 3.3 V supply, oscillator, ISO 14443-A at 106 kbit/s."""
    return (cmd(SET_DEFAULT) + wait(2)
            + set_reg(IO_CONF2, 0x80)                 # sup3V: the body runs the chip at 3.3 V
            + set_reg(OP_CONTROL, EN) + wait(10)      # oscillator on, settle
            + cmd(ADJUST_REGULATORS) + wait(5)
            + set_reg(MODE, 0x08)                     # initiator, ISO 14443-A
            + set_reg(BIT_RATE, 0x00)                 # 106 kbit/s both ways
            + set_reg(ISO14443A, 0x00)
            + write(W(IRQ_MASK_MAIN), 0, 0, 0, 0)     # nothing masked: we read the flags ourselves
            + read(R(IC_IDENTITY), 1))


def field(on: bool) -> list[int]:
    return set_reg(OP_CONTROL, EN | RX_EN | TX_EN if on else EN)


def reqa_script() -> list[int]:
    """Field on, REQA, collect the ATQA, field off."""
    return (field(True) + wait(5)
            + read(R(IRQ_MAIN), 4)                    # clear stale flags
            + cmd(CLEAR_FIFO) + set_reg(ISO14443A, 0x00)
            + cmd(TRANSMIT_WUPA) + wait(3)            # WUPA also wakes a card left halted on the reader
            + collect(2))


def anticollision_script(level: int) -> list[int]:
    """SEL n, NVB 0x20: every card answers with its UID part and BCC."""
    return (read(R(IRQ_MAIN), 4) + cmd(CLEAR_FIFO)
            + set_reg(ISO14443A, 0x01)                # antcl: collision-aware reception
            + write(FIFO_LOAD, SEL[level], 0x20) + tx_bytes(2)
            + cmd(TRANSMIT_WITHOUT_CRC) + wait(3)
            + collect(5)
            + set_reg(ISO14443A, 0x00))


def select_script(level: int, part: list[int]) -> list[int]:
    """SEL n, NVB 0x70, UID part, BCC (with CRC): the card answers its SAK."""
    bcc = part[0] ^ part[1] ^ part[2] ^ part[3]
    return (read(R(IRQ_MAIN), 4) + cmd(CLEAR_FIFO)
            + write(FIFO_LOAD, SEL[level], 0x70, *part[:4], bcc) + tx_bytes(7)
            + cmd(TRANSMIT_WITH_CRC) + wait(3)
            + collect(3))


def off_script() -> list[int]:
    return field(False)


# -- reading answers ----------------------------------------------------------

def received(reads: list[list[int]]) -> tuple[list[int], dict]:
    """The bytes a card sent, from the last collect(): (bytes, flags)."""
    irq, status, fifo = reads[-3], reads[-2], reads[-1]
    count = status[0] | ((status[1] >> 6) & 0x03) << 8
    flags = {"rxe": bool(irq[0] & I_RXE), "col": bool(irq[0] & I_COL),
             "crc": bool(irq[2] & I_CRC), "par": bool(irq[2] & I_PAR),
             "framing": bool(irq[2] & (I_ERR1 | I_ERR2)), "count": count}
    return fifo[:min(count, len(fifo))], flags


def uid_part(data: list[int]) -> list[int] | None:
    """The four UID bytes from an anticollision answer, if its BCC checks out."""
    if len(data) < 5 or data[0] ^ data[1] ^ data[2] ^ data[3] != data[4]:
        return None
    return data[:4]


def is_st25r3916(identity: int) -> bool:
    return identity >> 3 == 0x05


def uid_text(uid: list[int]) -> str:
    return ":".join(f"{b:02x}" for b in uid)


# -- the reader -----------------------------------------------------------------

class Busy(RuntimeError):
    """The gateway held the poll back (a card transfer is running); the reader is fine."""


class Reader:
    """Polls for a type A card through a robot MCP session."""

    def __init__(self, call) -> None:
        self.call = call          # async (mcp, tool, **args) -> dict
        self.ready = False

    async def run(self, mcp, script: list[int]) -> list[list[int]]:
        r = await self.call(mcp, "nfc_run", script=script)
        if r.get("error") == "busy":
            raise Busy("card transfer")
        if not r.get("ok"):
            raise RuntimeError(f"nfc: {r.get('error', r)} at step {r.get('step')}")
        return r.get("reads", [])

    async def start(self, mcp) -> bool:
        reads = await self.run(mcp, init_script())
        ident = reads[-1][0] if reads and reads[-1] else 0
        self.ready = is_st25r3916(ident)
        log.info("nfc: reader %s (identity 0x%02x)", "ready" if self.ready else "not found", ident)
        return self.ready

    async def poll(self, mcp) -> str | None:
        """One look for a card. Returns its UID as text, or None."""
        if not self.ready and not await self.start(mcp):
            return None
        try:
            atqa, flags = received(await self.run(mcp, reqa_script()))
            if len(atqa) < 2 and not flags["col"]:
                return None
            uid: list[int] = []
            for level in range(3):
                data, flags = received(await self.run(mcp, anticollision_script(level)))
                part = uid_part(data)
                if part is None:
                    log.info("nfc: anticollision level %d failed (%s, %s)", level + 1, data, flags)
                    return None
                sak, _ = received(await self.run(mcp, select_script(level, part)))
                if part[0] != CASCADE_TAG:
                    uid += part
                    break
                uid += part[1:]                            # 0x88: the UID goes on at the next level
                if sak and not sak[0] & 0x04:
                    log.info("nfc: cascade tag but SAK %02x says complete", sak[0])
            return uid_text(uid) if uid else None
        finally:
            try:
                await self.run(mcp, off_script())
            except Exception:
                pass
