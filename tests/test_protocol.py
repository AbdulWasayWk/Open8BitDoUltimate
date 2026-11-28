"""Packets must match what the official app (8BitDoAdvance.dll) builds, byte for byte."""
import struct
import unittest

from open8bitdo import protocol as p


def hx(b):
    return bytes(b).rstrip(b"\0").hex(" ")


class CRC(unittest.TestCase):
    def test_modbus(self):
        self.assertEqual(p.crc16(b"123456789"), 0x4B37)     # CRC-16/MODBUS check value
        self.assertEqual(p.crc16(b""), 0xFFFF)


class ConfigPackets(unittest.TestCase):
    def test_identify_and_queries(self):
        # static arrays from the official app (HIDManage.getRR_CMD / getmode_CMD / getControllerVersion_CMD)
        self.assertEqual(hx(p.identify()), "81 04 00 01")
        self.assertEqual(hx(p.get_mode()), "81 04 05 01")
        self.assertEqual(hx(p.controller_info()), "81 04 21 01 00 00 06")
        self.assertEqual(hx(p.Q_VERSION), "81 05 00 21 01")
        self.assertEqual(len(p.Q_VERSION), 64)
        for pkt in (p.identify(), p.get_mode(), p.controller_info(), p.save()):
            self.assertEqual(len(pkt), 64)

    def test_read_request_fills_cc(self):
        pkt = p.read_block(0, p.CONFIG_SIZE)
        crc = p.crc16(b"\xcc" * 45)
        self.assertEqual(pkt[:18], bytes([0x81, 0x04, 0x02, 0, 0, 0, 45, 0, crc & 0xFF, crc >> 8,
                                          0x38, 0x06, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(pkt[18:63], b"\xcc" * 45)
        self.assertEqual(pkt[63], 0)
        # near the end only the remaining bytes are requested
        pkt = p.read_block(0x630, 8)
        self.assertEqual(struct.unpack_from("<H", pkt, 6)[0], 8)
        self.assertEqual(struct.unpack_from("<I", pkt, 14)[0], 0x630)

    def test_current_slot_read(self):
        # getUltimate2CurrentSlot: len 0x14, total 0x14, offset 0
        pkt = p.read_block(0, 0x14, total=0x14)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2),
                         (2, 0, 0x14, p.crc16(b"\xcc" * 0x14), 0x14, 0))

    def test_write_block(self):
        data = bytes(range(10))
        pkt = p.write_block(0x50C, data)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (1, 0, 10, p.crc16(data), 0x638, 0x50C))
        self.assertEqual(pkt[18:28], data)
        self.assertEqual(pkt[28:], bytes(36))

    def test_write_chunk_limit(self):
        pkt = p.write_block(0, bytes(100))
        self.assertEqual(struct.unpack_from("<H", pkt, 6)[0], 45)

    def test_save_and_report_state(self):
        self.assertEqual(hx(p.save()), "81 04 06 00 23 01")
        self.assertEqual(hx(p.report_state(False)), "81 04 07")
        self.assertEqual(hx(p.report_state(True)), "81 04 07 00 01")

    def test_theme_and_platform(self):
        # zero-length data still carries the CRC of nothing (0xffff) in the official builder
        self.assertEqual(hx(p.set_theme(4)), "81 04 40 00 04 00 00 00 ff ff")
        self.assertEqual(hx(p.get_theme()), "81 04 41 00 00 00 00 00 ff ff")
        self.assertEqual(hx(p.select_platform(3)), "81 04 14 00 03 00 00 00 ff ff")

    def test_rumble(self):
        # setRUMBLE: (right << 24) | (left << 16) | 1000 ms -> sub = 1000, len = left | right << 8
        self.assertEqual(hx(p.rumble(255, 51, 1000)), "81 04 08 00 e8 03 ff 33")

    def test_macro_packets(self):
        self.assertEqual(p.macro_params(3, 2), 0x0302)
        pkt = p.macro_erase(3, 1, 0x2000)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (0x104, 0x0301, 0x1000, 0, 0, 0x2000))
        data = bytes(range(32))
        pkt = p.macro_write(3, 0, data, 0x1020, 0x1040)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (0x103, 0x0300, 32, p.crc16(data), 0x1040, 0x1020))
        pkt = p.macro_read(1, 2, 0x3000, 100, 100)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (0x102, 0x0102, 32, p.crc16(b"\xcc" * 32), 100, 0x3000))


class FirmwarePackets(unittest.TestCase):
    def test_info(self):
        self.assertEqual(hx(p.fw_info()), "81 05 c1")
        self.assertEqual(hx(p.fw_info(wireless=True)), "81 06 c1")

    def test_crc_request(self):
        pkt = p.fw_crc(0x1000, 0x1000)
        data = struct.pack("<II", 0x1000, 0x1000) + b"\xcc" * 4
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (0xC3, 0, 12, p.crc16(data), 0, 0))
        self.assertEqual(pkt[18:30], data)

    def test_erase_write_finish_reset(self):
        self.assertEqual(struct.unpack_from("<HHHHII", p.fw_erase(0x3000), 2), (4, 0, 0, 0, 0, 0x3000))
        chunk = bytes(range(46))
        pkt = p.fw_write(0x2E, chunk)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (3, 0, 46, p.crc16(chunk), 46, 0x2E))
        self.assertEqual(pkt[18:64], chunk)
        pkt = p.fw_finish(0x23800, 110)
        data = struct.pack("<II", 0x23800, 110)
        self.assertEqual(struct.unpack_from("<HHHHII", pkt, 2), (0xC4, 0, 8, p.crc16(data), 8, 0))
        self.assertEqual(pkt[18:26], data)
        self.assertEqual(hx(p.fw_reset()), "81 05 07 00 00 00 08 00 00 00 08")


class Replies(unittest.TestCase):
    def test_identify_reply(self):
        # captured from the user's receiver (firmware 1.04)
        raw = bytes.fromhex("02 04 04 00 00 01 00 00 00 00 00 00 00 00 00 00 00 00 68 00 00 00 13 60") + bytes(40)
        self.assertTrue(p.is_identify_reply(raw))
        info = p.parse_identify(p.parse(raw))
        self.assertEqual((info.pid, info.version_str, info.beta), (0x6013, "1.04", 0))
        self.assertTrue(info.is_receiver)

    def test_version_reply(self):
        raw = bytes.fromhex("02 22 68 00 00 00 00") + bytes(57)
        self.assertEqual(p.parse_version_reply(raw), (104, 0, 0))

    def test_config_reply(self):
        body = bytes([2, 4]) + struct.pack("<HHHHII", 4, 2, 3, 0, 0x638, 0) + b"abc"
        rep = p.parse(body + bytes(64 - len(body)))
        self.assertTrue(p.is_config_reply(rep, 2))
        self.assertEqual(rep.data, b"abc")
        self.assertFalse(p.is_config_reply(rep, 1))


if __name__ == "__main__":
    unittest.main()
