"""brain/nfc.py against a simulated ST25R3916 and card.

The simulation follows the same register map and commands as nfc.py, so it
checks the scripts are well formed and the UID cascade is put together right;
only the real chip can confirm the register details.
"""

import asyncio
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import nfc  # noqa: E402


def bcc(part):
    return part[0] ^ part[1] ^ part[2] ^ part[3]


class FakeChip:
    """Just enough ST25R3916 for REQA/WUPA, anticollision and select."""

    def __init__(self, uid=None):
        self.uid = uid               # the card on the reader, or None
        self.regs = [0] * 64
        self.regs[nfc.IC_IDENTITY] = 0x2A
        self.irq = [0, 0, 0, 0]
        self.fifo = []
        self.tx = []

    def levels(self):
        u = self.uid
        if len(u) == 4:
            return [u]
        if len(u) == 7:
            return [[0x88, *u[:3]], u[3:]]
        return [[0x88, *u[:3]], [0x88, *u[3:6]], u[6:]]

    def answer(self, data):
        self.fifo = list(data)
        self.irq[0] |= nfc.I_RXE | nfc.I_TXE

    def command(self, c):
        field = self.regs[nfc.OP_CONTROL] & nfc.TX_EN
        if c == nfc.CLEAR_FIFO:
            self.fifo, self.tx = [], []
        elif c in (nfc.TRANSMIT_REQA, nfc.TRANSMIT_WUPA):
            if field and self.uid:
                self.answer([0x44, 0x00])
        elif c == nfc.TRANSMIT_WITHOUT_CRC and field and self.uid:
            level = nfc.SEL.index(self.tx[0])
            part = self.levels()[level]
            self.answer([*part, bcc(part)])
        elif c == nfc.TRANSMIT_WITH_CRC and field and self.uid:
            level = nfc.SEL.index(self.tx[0])
            last = level == len(self.levels()) - 1
            self.answer([0x08 if last else 0x04])

    def step(self, data, n_read=0):
        op = data[0]
        if op >= 0xC0:
            self.command(op)
            return []
        if op == nfc.FIFO_LOAD:
            self.tx = list(data[1:])
            return []
        if op == nfc.FIFO_READ:
            out, self.fifo = (self.fifo + [0] * n_read)[:n_read], self.fifo[n_read:]
            return out
        reg = op & 0x3F
        if op & 0x40:                                   # read, auto-increment
            out = []
            for k in range(n_read):
                r = reg + k
                if nfc.IRQ_MAIN <= r <= nfc.IRQ_MAIN + 3:
                    out.append(self.irq[r - nfc.IRQ_MAIN])
                    self.irq[r - nfc.IRQ_MAIN] = 0
                elif r == nfc.FIFO_STATUS1:
                    out.append(len(self.fifo) & 0xFF)
                elif r == nfc.FIFO_STATUS1 + 1:
                    out.append((len(self.fifo) >> 8) << 6)
                else:
                    out.append(self.regs[r])
            return out
        for k, v in enumerate(data[1:]):
            self.regs[reg + k] = v
        return []

    async def call(self, mcp, tool, script):
        assert tool == "nfc_run"
        reads, i = [], 0
        while i < len(script):
            op = script[i]
            if op == 3:
                i += 2
                continue
            n = script[i + 1]
            data = script[i + 2:i + 2 + n]
            i += 2 + n
            if op == 2:
                m = script[i]
                i += 1
                reads.append(self.step(data, m))
            else:
                self.step(data)
        return {"ok": True, "reads": reads}


class Reader(unittest.IsolatedAsyncioTestCase):
    async def read(self, uid):
        chip = FakeChip(uid)
        r = nfc.Reader(chip.call)
        got = await r.poll(None)
        self.assertEqual(chip.regs[nfc.OP_CONTROL] & nfc.TX_EN, 0)   # field off afterwards
        return got

    async def test_no_card(self):
        self.assertIsNone(await self.read(None))

    async def test_four_byte_uid(self):
        self.assertEqual(await self.read([0xDE, 0xAD, 0xBE, 0xEF]), "de:ad:be:ef")

    async def test_seven_byte_uid(self):                 # NTAG stickers
        self.assertEqual(await self.read([0x04, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66]), "04:11:22:33:44:55:66")

    async def test_ten_byte_uid(self):
        uid = list(range(1, 11))
        self.assertEqual(await self.read(uid), nfc.uid_text(uid))

    async def test_wrong_chip(self):
        chip = FakeChip([1, 2, 3, 4])
        chip.regs[nfc.IC_IDENTITY] = 0x00
        self.assertIsNone(await nfc.Reader(chip.call).poll(None))


class Parsing(unittest.TestCase):
    def test_uid_part_checks_bcc(self):
        self.assertEqual(nfc.uid_part([1, 2, 3, 4, 1 ^ 2 ^ 3 ^ 4]), [1, 2, 3, 4])
        self.assertIsNone(nfc.uid_part([1, 2, 3, 4, 0]))

    def test_tx_bytes(self):
        self.assertEqual(nfc.tx_bytes(7), [1, 3, nfc.W(nfc.NUM_TX_BYTES1), 0x00, 0x38])

    def test_scripts_fit_the_firmware_limit(self):
        for script in (nfc.init_script(), nfc.reqa_script(), nfc.anticollision_script(0),
                       nfc.select_script(2, [1, 2, 3, 4])):
            self.assertLessEqual(len(script), 384)


if __name__ == "__main__":
    unittest.main()
