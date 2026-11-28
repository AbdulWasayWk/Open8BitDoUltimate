import unittest

from open8bitdo import buttons, macros, protocol as p
from open8bitdo.config import MacroHeader
from open8bitdo.device import Device, DeviceError, Found
from open8bitdo.simulator import SimulatedDevice


def open_sim(kind="wired", usb_pid=p.PID_XINPUT, **kw):
    sim = SimulatedDevice(kind, **kw)
    return sim, Device(Found(b"sim", usb_pid, "", ""), handle=sim)


class Identify(unittest.TestCase):
    def test_wired(self):
        sim, dev = open_sim("wired", controller_version=110)
        st = dev.identify()
        self.assertEqual((st.device.pid, st.controller_version, st.edition, st.gamepad_mode), (0x6012, 110, 2, 3))
        self.assertFalse(st.wireless)
        self.assertIn("Wuchang", st.describe())

    def test_receiver_with_controller(self):
        sim, dev = open_sim("receiver")
        st = dev.identify()
        self.assertTrue(st.device.is_receiver)
        self.assertTrue(st.wireless)
        self.assertEqual(st.edition, 2)

    def test_idle_receiver(self):
        sim, dev = open_sim("receiver-idle", usb_pid=p.PID_RECEIVER)
        st = dev.identify()
        self.assertFalse(st.controller_linked)
        with self.assertRaises(DeviceError):
            dev.begin()


class NewController(unittest.TestCase):
    def test_first_change_creates_only_that_profile(self):
        from open8bitdo import session
        from open8bitdo.config import OFF_FLAG, ENABLE_FLAG
        sim, dev = open_sim(blank=True)
        dev.identify()
        cfg = dev.read_config()
        self.assertFalse(any(cfg.slot_used(s) for s in range(3)))
        self.assertEqual(cfg.current_slot, 3)
        old = cfg.copy()
        self.assertTrue(session.ensure_slot(cfg, 0, edition=2))
        cfg.set_button(0, "l4", "a")
        dev.write_config(cfg, old)
        back = dev.read_config()
        self.assertTrue(back.slot_used(0))
        self.assertEqual(back.button_target(0, "l4"), "a")
        self.assertEqual(back.button_target(0, "a"), "a")              # new-profile layout: identity in X-input
        self.assertEqual(back.stick_range(0, 0), (17, 128))             # official new-profile dead zone
        self.assertEqual(back.dynamic(0), (0x260032, 0x084E50))
        self.assertFalse(back.gyro(0)["enabled"])
        self.assertEqual(back.gyro(0)["sensitivity"], 10)
        # untouched slots stay exactly as they were (0xFF)
        self.assertEqual(back.slot_bytes(1), b"\xff" * len(back.slot_bytes(1)))
        self.assertEqual(bytes(back.data[0x10:0x14]), bytes([3, 0, 3, 0]))


    def test_delete_returns_slot_to_factory_blank(self):
        from open8bitdo import session
        sim, dev = open_sim(blank=True)
        dev.identify()
        before = dev.read_config()
        cfg = before.copy()
        session.ensure_slot(cfg, 1, 2)
        dev.write_config(cfg, before)
        created = dev.read_config()
        self.assertTrue(created.slot_used(1))
        gone = created.copy()
        gone.clear_slot(1)
        dev.write_config(gone, created)
        self.assertEqual(bytes(dev.read_config()), bytes(before))


class Settings(unittest.TestCase):
    def test_read_modify_write(self):
        sim, dev = open_sim()
        dev.identify()
        dev.begin()
        cfg = dev.read_config()
        self.assertEqual(bytes(cfg), bytes(sim.config))
        old = cfg.copy()
        cfg.set_button(1, "pr", "a")
        cfg.set_leds(1, [0x00FF00] * 24)
        dev.write_config(cfg, old)
        self.assertEqual(sim.saved, bytes(cfg))
        # only the changed bytes went out
        writes = [r for r in sim.log if r[1] == 4 and r[2] == p.CMD_WRITE_BLOCK]
        self.assertLess(len(writes), 6)
        dev.end()
        self.assertEqual(sim.log[-1][:5], p.report_state(True)[:5])

    def test_retry_on_dropped_reply(self):
        sim, dev = open_sim()
        dev.identify()
        sim.fail_next[p.CMD_READ_BLOCK] = 3
        cfg = dev.read_config()
        self.assertEqual(bytes(cfg), bytes(sim.config))

    def test_late_duplicate_replies(self):
        sim, dev = open_sim()
        dev.identify()
        sim.duplicate = True
        cfg = dev.read_config()
        self.assertEqual(bytes(cfg), bytes(sim.config))
        old = cfg.copy()
        cfg.set_leds(0, list(range(24)))
        cfg.set_name(2, "late replies")
        dev.write_config(cfg, old)
        self.assertEqual(sim.saved, bytes(cfg))

    def test_dropped_write_is_caught_and_redone(self):
        sim, dev = open_sim()
        dev.identify()
        cfg = dev.read_config()
        old = cfg.copy()
        cfg.set_button(0, "l4", "x")
        sim.ignore_writes = 1
        dev.write_config(cfg, old)
        self.assertEqual(bytes(sim.config), bytes(cfg))

    def test_write_that_never_sticks_raises(self):
        sim, dev = open_sim()
        dev.identify()
        cfg = dev.read_config()
        old = cfg.copy()
        cfg.set_button(0, "l4", "x")
        sim.ignore_writes = 10
        with self.assertRaises(DeviceError):
            dev.write_config(cfg, old)

    def test_theme(self):
        sim, dev = open_sim()
        dev.identify()
        dev.set_theme(4)
        self.assertEqual(dev.get_theme(), 4)

    def test_macros(self):
        sim, dev = open_sim()
        dev.identify()
        cfg = dev.read_config()
        steps = macros.from_text("a 100; - 50; ls-up+rt 200")
        dev.write_macro(cfg.gamepad_mode, 0, 2, macros.pack_steps(steps))
        old = cfg.copy()
        cfg.set_macro(0, 2, MacroHeader("Test", cfg.gamepad_mode, 0, len(steps), 0x2000,
                                        buttons.MACRO_BITS["pl"], 1, 0))
        dev.write_config(cfg, old)
        got = dev.read_all_macros(dev.read_config())
        self.assertEqual(macros.to_text(got[(0, 2)]), macros.to_text(steps))


if __name__ == "__main__":
    unittest.main()
