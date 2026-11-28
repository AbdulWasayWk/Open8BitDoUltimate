import struct
import unittest

from open8bitdo import buttons, config as c
from open8bitdo.protocol import CONFIG_SIZE


class Layout(unittest.TestCase):
    def test_offsets_match_official_writers(self):
        # writeUltimate2MapKey: 0xe4 + slot*0x5c + index*4; writeUltimate2single: 0x50c + slot*0x64 (100 bytes);
        # writeUltimate2Macro: 0x1f4 + slot*0xd8; macro name 0x1fc + slot*0xd8 + i*0x34; total 0x638
        self.assertEqual(c.OFF_MAP + 4, 0xE4)
        self.assertEqual(c.MAP_SIZE, 0x5C)
        self.assertEqual((c.OFF_SINGLE, c.SINGLE_SIZE), (0x50C, 0x64))
        self.assertEqual((c.OFF_MACRO, c.MACRO_FUN_SIZE, c.MACRO_REC_SIZE), (0x1F4, 0xD8, 0x34))
        self.assertEqual((c.OFF_RUMBLE, c.OFF_SIXAXIS, c.OFF_DYNAMIC, c.OFF_HOTWHEEL), (0x74, 0x494, 0x4B8, 0x4DC))
        self.assertEqual(c.OFF_SINGLE + 3 * c.SINGLE_SIZE, CONFIG_SIZE)

    def test_round_trip_keeps_unknown_bytes(self):
        raw = bytes((i * 37 + 11) & 0xFF for i in range(CONFIG_SIZE))
        cfg = c.Config(raw)
        self.assertEqual(bytes(cfg), raw)
        cfg.set_name(1, "Souls")
        changed = cfg.changed_ranges(c.Config(raw))
        self.assertEqual(changed, [(c.OFF_NAME + 32, 32)])


class Fields(unittest.TestCase):
    def setUp(self):
        self.cfg = c.blank(3)

    def test_defaults(self):
        cfg = self.cfg
        self.assertEqual(cfg.gamepad_mode, 3)
        self.assertEqual(cfg.stick_range(0, 0), (17, 128))       # official new-profile dead zone
        self.assertEqual(cfg.trigger_range(2, 1), (0, 255))
        self.assertEqual(cfg.rumble_levels(0), (5, 5))
        self.assertEqual(cfg.trigger_rumble_range(0, 0), (1, 100))
        self.assertEqual(cfg.hotwheel(1)[2], 7)
        self.assertFalse(cfg.gyro(0)["enabled"])
        self.assertEqual(cfg.leds(0), [0x7E3200] * 24)
        self.assertTrue(cfg.slot_used(0))

    def test_mapping(self):
        cfg = self.cfg
        cfg.set_button(0, "pl", "a")
        self.assertEqual(cfg.button_target(0, "pl"), "a")
        self.assertTrue(cfg.mapping_valid(0))
        self.assertEqual(cfg.mapping(0)[19], buttons.MAP_BITS["a"])
        with self.assertRaises(ValueError):
            cfg.set_button(0, "star", "auto_turbo")  # Home and ★ aren't remappable (as in the official app)
        with self.assertRaises(ValueError):
            cfg.set_button(0, "home", "a")
        self.assertEqual(cfg.button_target(0, "star"), "turbo")      # its factory function
        with self.assertRaises(ValueError):
            cfg.set_button(0, "a", "turbo")         # turbo isn't a target for normal buttons
        cfg.set_button(0, "r4", "none")
        self.assertEqual(cfg.button_target(0, "r4"), "none")
        # other slots untouched
        self.assertEqual(cfg.mapping(1), buttons.default_mapping(3))

    def test_rt_home_bits_are_official_changekey(self):
        # AutoR2AndHome → changeKey() for the Ultimate 2: KEY_R2_MAP 0x8000, KEY_HOME_MAP 0x20000. The reverse
        # (originalKey, old SN30 Pro+ only) makes RT press Guide / open the Steam overlay on this controller.
        self.assertEqual((buttons.MAP_BITS["rt"], buttons.MAP_BITS["home"]), (0x8000, 0x20000))
        for mode in (0, 1, 3):
            table = buttons.default_mapping(mode)
            self.assertEqual((table[7], table[13]), (0x8000, 0x20000))
        self.assertEqual(self.cfg.mapping(0)[7], 0x8000)
        for k in set(buttons.MAP_BITS) & set(buttons.MACRO_BITS):
            self.assertEqual(buttons.MAP_BITS[k], buttons.MACRO_BITS[k], k)

    def test_invalid_table_reads_as_defaults(self):
        cfg = c.Config(bytes(CONFIG_SIZE))
        struct.pack_into("<H", cfg.data, c.OFF_MODE, 0)
        self.assertEqual(cfg.mapping(0)[12], buttons.MAP_BITS["screenshot"])   # Switch mode default for ☆

    def test_sticks_triggers_features(self):
        cfg = self.cfg
        cfg.set_stick_range(1, 0, 10, 120)
        self.assertEqual(cfg.stick_range(1, 0), (10, 120))
        with self.assertRaises(ValueError):
            cfg.set_stick_range(1, 0, 50, 20)
        cfg.set_trigger_range(1, 1, 20, 200)
        self.assertEqual(cfg.trigger_range(1, 1), (20, 200))
        cfg.set_feature(1, "swap_sticks", True)
        cfg.set_feature(1, "invert_ry", True)
        self.assertEqual(cfg.features(1), 0x18)
        cfg.set_feature(1, "swap_dpad", True)
        self.assertEqual(cfg.features(1), 0x118)
        cfg.set_feature(1, "swap_dpad", False)
        cfg.set_feature(1, "swap_sticks", False)
        self.assertEqual(cfg.features(1), 0x8)
        self.assertEqual(c.STICK_FEATURE_MASK, 0x351F)
        self.assertEqual(c.TRIGGER_FEATURE_MASK, 0x280)

    def test_rumble_gyro_lighting(self):
        cfg = self.cfg
        cfg.set_rumble_levels(0, 2, 0)
        self.assertEqual(cfg.rumble_levels(0), (2, 0))
        self.assertAlmostEqual(cfg.rumble(0)[0], 0.4, places=5)
        cfg.set_gyro(0, 1, buttons.MACRO_BITS["rt"], 2, 7, 30)
        g = cfg.gyro(0)
        self.assertEqual((g["enabled"], g["stick"], g["key"], g["activation"], g["sensitivity"],
                          g["dead_compensation"]), (True, 1, 0x8000, 2, 7, 30))
        cfg.set_gyro(0, 0)
        self.assertFalse(cfg.gyro(0)["enabled"])
        cfg.set_leds(2, [0xFF0000] * 12 + [0x0000FF] * 12)
        self.assertEqual(cfg.leds(2)[0], 0xFF0000)
        self.assertEqual(cfg.leds(2)[23], 0x0000FF)
        cfg.set_hotwheel(0, 0x123456, 0x654321, 3)
        self.assertEqual(cfg.hotwheel(0), (0x123456, 0x654321, 3))
        cfg.set_dynamic(0, 0xABCDEF, 0)
        self.assertEqual(cfg.dynamic(0), (0xABCDEF, 0))

    def test_names(self):
        cfg = self.cfg
        cfg.set_name(0, "Wuchang ⚔ setup with a very long name that is cut")
        self.assertTrue(len(cfg.name(0).encode()) <= 32)
        cfg.data[c.OFF_NAME + 32:c.OFF_NAME + 64] = b"\xff" * 32
        self.assertEqual(cfg.name(1), "")

    def test_macro_headers(self):
        cfg = self.cfg
        h = c.MacroHeader("Combo", 3, 0, 12, 0x1000, buttons.MACRO_BITS["pl"], 1, 0)
        cfg.set_macro(0, 1, h)
        got = cfg.macro(0, 1)
        self.assertEqual((got.name, got.max_steps, got.offset, got.trigger), ("Combo", 12, 0x1000, "pl"))
        self.assertEqual(cfg.data[c.OFF_MACRO + 4], 1)        # total_cnt
        cfg.set_macro(0, 1, None)
        self.assertIsNone(cfg.macro(0, 1).trigger)
        self.assertEqual(cfg.data[c.OFF_MACRO + 4], 0)

    def test_copy_and_reset(self):
        cfg = self.cfg
        cfg.set_button(0, "a", "b")
        cfg.set_name(0, "One")
        cfg.copy_slot(0, 2)
        self.assertEqual(cfg.button_target(2, "a"), "b")
        self.assertEqual(cfg.name(2), "One")
        cfg.reset_slot(2)
        self.assertEqual(cfg.mapping(2), buttons.default_mapping(3))

    def test_switch_mode_trigger_default(self):
        self.assertEqual(c.blank(0).trigger_range(0, 0), (77, 255))

    def test_edition_off_theme(self):
        self.assertEqual(c.edition_off_theme(2), 6)
        self.assertEqual(c.edition_off_theme(0), 5)


if __name__ == "__main__":
    unittest.main()
