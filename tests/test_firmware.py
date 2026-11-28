import os
import struct
import unittest
import zlib
from pathlib import Path

from open8bitdo import firmware as fw, protocol as p
from open8bitdo.device import Device, Found
from open8bitdo.simulator import SimulatedDevice

VENDOR = Path(__file__).resolve().parent.parent / "vendor-app" / "firmware"


def telink_image(size: int, code: int, seed: int) -> bytes:
    """A fake Telink image: 'KNLT' at 8, code size at 0x18, CRC-32 (no final xor) in the code's last 4 bytes."""
    body = bytearray((i * seed + 7) & 0xFF for i in range(size))
    body[8:12] = b"KNLT"
    struct.pack_into("<I", body, 0x18, code)
    struct.pack_into("<I", body, code - 4, zlib.crc32(bytes(body[:code - 4])) ^ 0xFFFFFFFF)
    return bytes(body)


def fw_file(pid=p.PID_CONTROLLER, version=110, size=0x5000, code=0x4800, seed=13) -> bytes:
    img = telink_image(size, code, seed)
    return struct.pack("<7I", version, 0x5000, size, pid, 0x12345678, 0, 0) + img


class Files(unittest.TestCase):
    def test_parse(self):
        f = fw.parse(fw_file())
        self.assertEqual((f.version_str, f.size, f.target), ("1.10", 0x5000, "controller"))

    def test_rejects(self):
        good = fw_file()
        with self.assertRaises(fw.FirmwareError):
            fw.parse(good[:-1])                                  # truncated
        bad = bytearray(good)
        bad[100] ^= 0xFF
        with self.assertRaises(fw.FirmwareError):
            fw.parse(bytes(bad))                                 # corrupted code
        with self.assertRaises(fw.FirmwareError):
            fw.parse(fw_file(pid=0x3109))                        # another product

    @unittest.skipUnless(VENDOR.is_dir(), "official firmware files not present")
    def test_official_files(self):
        for f in sorted(VENDOR.glob("*.dat")):
            parsed = fw.parse(f.read_bytes())
            self.assertIn(parsed.pid, (p.PID_CONTROLLER, p.PID_RECEIVER), f.name)


class Update(unittest.TestCase):
    def make(self, kind="wired", old_seed=13, new_seed=29):
        old = fw.parse(fw_file(seed=old_seed, version=109))
        new = fw.parse(fw_file(seed=new_seed, version=110))
        sim = SimulatedDevice(kind, controller_fw=old.image, receiver_fw=b"")
        dev = Device(Found(b"sim", p.PID_XINPUT, "", ""), handle=sim)
        return sim, dev, old, new

    def test_full_update(self):
        sim, dev, old, new = self.make()
        dev.identify()
        up = dev.updater(p.PID_CONTROLLER)
        self.assertFalse(up.wireless)
        stages = []
        up.update(new, progress=lambda pr: stages.append(pr.stage))
        self.assertEqual(bytes(sim.flash[p.PID_CONTROLLER]), new.image)
        self.assertEqual(sim.versions[p.PID_CONTROLLER], 110)
        self.assertIn("verify", stages)
        self.assertEqual(stages[-1], "done")
        # official order: C1 first, C4 then 07 last
        cmds = [struct.unpack_from("<H", r, 2)[0] for r in sim.log if r[1] == p.CH_UPDATE and r[:5] != p.Q_VERSION[:5]]
        self.assertEqual(cmds[0], p.FW_INFO)
        self.assertEqual(cmds[-2:], [p.FW_FINISH, p.FW_RESET])

    def test_identical_blocks_skipped(self):
        sim, dev, old, new = self.make(new_seed=13)
        dev.identify()
        dev.updater(p.PID_CONTROLLER).update(fw.parse(fw_file(seed=13, version=110)))
        writes = [r for r in sim.log if r[1] == p.CH_UPDATE and r[:5] != p.Q_VERSION[:5] and r[2] in (p.FW_ERASE, p.FW_WRITE)]
        self.assertEqual(writes, [])

    def test_wireless_controller_update_uses_06(self):
        sim, dev, old, new = self.make(kind="receiver")
        st = dev.identify()
        self.assertTrue(st.wireless)
        up = dev.updater(p.PID_CONTROLLER)
        self.assertTrue(up.wireless)
        up.update(new)
        self.assertTrue(all(r[1] == p.CH_UPDATE_WIRELESS for r in sim.log if r[1] in (5, 6)))
        self.assertEqual(bytes(sim.flash[p.PID_CONTROLLER]), new.image)

    def test_failed_write_activates_nothing(self):
        sim, dev, old, new = self.make()
        dev.identify()
        sim.fail_next[p.FW_WRITE] = 10**6
        up = dev.updater(p.PID_CONTROLLER)
        up.reply_timeout_ms = 1
        with self.assertRaises(fw.FirmwareError):
            up.update(new)
        self.assertEqual(bytes(sim.flash[p.PID_CONTROLLER]), old.image)
        self.assertFalse(any(r[1] == p.CH_UPDATE and r[2] == p.FW_FINISH for r in sim.log))

    def test_compare_is_read_only(self):
        sim, dev, old, new = self.make()
        dev.identify()
        matches = dev.updater(p.PID_CONTROLLER).compare(old)
        self.assertTrue(all(matches))
        self.assertTrue(all(r[2] == p.FW_CRC for r in sim.log if r[1] == p.CH_UPDATE and r[:5] != p.Q_VERSION[:5]))


if __name__ == "__main__":
    unittest.main()
