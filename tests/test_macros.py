import unittest

from open8bitdo import macros as m


class Steps(unittest.TestCase):
    def test_pack_unpack(self):
        s = m.Step(120, {"a", "lb", "rt"}, left="up", right="downright")
        raw = s.pack()
        self.assertEqual(len(raw), 10)
        self.assertEqual(raw.hex(), "7800" + "00a4" + "0000" + "7f00" + "ffff")   # keys = 0x2000|0x400|0x8000
        back = m.Step.unpack(raw)
        self.assertEqual((back.ms, back.keys, back.left, back.right), (120, {"a", "lb", "rt"}, "up", "downright"))

    def test_raw_stick_kept(self):
        raw = bytes.fromhex("6400 0000 0000 4040 7f7f")
        s = m.Step.unpack(raw)
        self.assertEqual(s.raw_left, 0x4040)
        self.assertEqual(s.pack(), raw)

    def test_text(self):
        steps = m.from_text("a+lb 120; - 50\nls-up+rt 200ms  # comment\nb")
        self.assertEqual(len(steps), 4)
        self.assertEqual(steps[1].keys, set())
        self.assertEqual(steps[2].left, "up")
        self.assertEqual(steps[3].ms, 100)
        self.assertEqual(m.from_text(m.to_text(steps))[2].keys, {"rt"})
        with self.assertRaises(ValueError):
            m.from_text("a+zz 10")
        with self.assertRaises(ValueError):
            m.from_text("ls-sideways 10")

    def test_limits(self):
        with self.assertRaises(ValueError):
            m.pack_steps([m.Step()] * 201)
        self.assertEqual(len(m.padded(bytes(10))), 32)
        self.assertEqual(len(m.padded(bytes(64))), 64)


if __name__ == "__main__":
    unittest.main()
