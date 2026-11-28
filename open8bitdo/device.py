"""Talking to the controller or its receiver over hidapi.

Who's who: the vendor configuration interface (usage page 0xFFA0) shows up as

    2dc8:310b  controller on the cable, or the receiver with the controller linked (X-input mode)
    2dc8:6012  the controller itself (when it enumerates under its own ID)
    2dc8:6013  the receiver with no controller linked (configuration only)

`identify` asks the device what it is; through the receiver, settings go to the linked controller.
"""
from __future__ import annotations

import glob
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

import hid

from . import firmware, macros, protocol as p
from .config import Config, MACROS_PER_SLOT

KNOWN_PIDS = (p.PID_XINPUT, p.PID_CONTROLLER, p.PID_RECEIVER)
READ_TIMEOUT_MS = 50          # the official reader waits 50 ms per report
DEBUG = bool(os.environ.get("OPEN8BITDO_DEBUG"))


class DeviceError(Exception):
    pass


@dataclass
class Found:
    path: bytes
    pid: int
    serial: str
    product: str


def find() -> list[Found]:
    out = []
    for d in hid.enumerate(p.VID, 0):
        # the configuration interface is vendor-defined (0xFFA0 as 6012/6013, 0xFF7A as 310b); the other HID
        # interface of the 310b is a keyboard/mouse (usage page 1)
        if d.get("usage_page", 0) < 0xFF00:
            continue
        if d["product_id"] not in KNOWN_PIDS:
            continue
        out.append(Found(d["path"], d["product_id"], d.get("serial_number") or "", d.get("product_string") or ""))
    return out


@dataclass
class Status:
    usb_pid: int                    # what it enumerates as
    device: p.DeviceInfo            # what it says it is (controller 0x6012 / receiver 0x6013) + its firmware
    controller_linked: bool         # a controller is reachable (cable, or linked to the receiver)
    controller_version: int | None  # ×100
    edition: int                    # 0 standard, 2 Wuchang, 3 Star Rail, 4 Clear Blue
    gamepad_mode: int | None        # 3 X-input, 1 D-input (None if unknown)

    @property
    def wireless(self) -> bool:
        return self.device.is_receiver and self.controller_linked

    @property
    def can_configure(self) -> bool:
        return self.controller_linked

    def describe(self) -> str:
        ed = p.EDITIONS.get(self.edition, "")
        name = "Ultimate 2 Wireless" + (f" ({ed} edition)" if ed else "")
        if self.device.is_receiver:
            if self.controller_linked:
                cv = _ver(self.controller_version)
                s = (f"{name} via the 2.4 GHz receiver, controller firmware {cv}, receiver firmware "
                     f"{self.device.version_str}")
            else:
                s = (f"Ultimate 2 Wireless receiver (firmware {self.device.version_str}), no controller linked: "
                     f"turn the controller on")
        else:
            s = f"{name} on USB, firmware {self.device.version_str}"
        if self.gamepad_mode is not None and self.controller_linked:
            s += f", {p.GAMEPAD_MODES.get(self.gamepad_mode, self.gamepad_mode)} mode"
        return s


def _ver(v):
    return "?" if v is None else f"{v // 100}.{v % 100:02d}"


class Device(firmware.Link):
    def __init__(self, found: Found, handle=None):
        self.found = found
        if handle is not None:          # tests pass a simulator
            self.h = handle
        else:
            self.h = hid.device()
            try:
                self.h.open_path(found.path)
            except OSError as e:
                raise DeviceError(f"can't open {found.path.decode(errors='replace')}: {e} (device access: see the "
                                  f"README's udev rule)") from e
            self.h.set_nonblocking(0)
        self.status: Status | None = None
        self._reports_off = False
        self._pad_fd = None
        if handle is None:
            self._hold_pad()

    def _hold_pad(self):
        """Keep the X-input pad's input device open while we talk to the receiver/controller.

        Linux's xpad driver only reads the controller's X-input endpoint while someone has the pad open; Windows'
        driver always does. With nobody reading it, the receiver answers the first configuration request by
        dropping the link and the controller switches off (tested 2026-11-28). Opening the event node read-only
        (no grab, games keep working) makes xpad poll, and then everything answers."""
        if self.found.pid != p.PID_XINPUT:
            return
        try:
            node = os.path.basename(self.found.path.decode())
            usb = os.path.dirname(os.path.dirname(os.path.realpath(f"/sys/class/hidraw/{node}/device")))
        except (OSError, UnicodeDecodeError):
            return
        for ev in sorted(glob.glob("/sys/class/input/event*")):
            try:
                intf = os.path.dirname(os.path.dirname(os.path.realpath(ev + "/device")))
                if os.path.dirname(intf) != usb:
                    continue
                with open(intf + "/bInterfaceClass") as f:
                    if f.read().strip() != "ff":          # the vendor-class (X-input) interface
                        continue
                self._pad_fd = os.open("/dev/input/" + os.path.basename(ev), os.O_RDONLY | os.O_NONBLOCK)
                return
            except OSError:
                continue
        if DEBUG:
            print("warning: couldn't open the X-input pad; requests may make the controller switch off")

    @classmethod
    def open_first(cls) -> "Device":
        devs = find()
        if not devs:
            raise DeviceError("no 8BitDo Ultimate 2 controller or receiver found")
        # prefer something with a controller behind it (310b) over an idle receiver
        devs.sort(key=lambda d: 0 if d.pid == p.PID_XINPUT else 1)
        return cls(devs[0])

    def close(self):
        try:
            if self._reports_off:
                self.send(p.report_state(True))
        except OSError:
            pass
        self.h.close()
        if self._pad_fd is not None:
            os.close(self._pad_fd)
            self._pad_fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- transport ----
    def send(self, report: bytes) -> None:
        if DEBUG:
            print("tx", report.rstrip(b"\0").hex(" "))
        n = self.h.write(bytes(report))
        if n < 0:
            raise DeviceError("write failed (device unplugged?)")

    def recv(self, timeout_ms: int = READ_TIMEOUT_MS) -> bytes | None:
        # hidapi's read(n, 0) blocks forever; always pass a real timeout
        r = self.h.read(p.REPORT_LEN, max(1, int(timeout_ms)))
        if not r:
            return None
        if DEBUG:
            print("rx", bytes(r).rstrip(b"\0").hex(" "))
        return bytes(r)

    def drain(self, ms: int = 30):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            if self.recv(10) is None:
                break

    def flush(self, limit: int = 32):
        """Drop reports already waiting (late replies to an earlier try, button reports), so a reply can't be
        taken for the wrong request."""
        for _ in range(limit):
            if self.recv(1) is None:
                break

    def ask(self, report: bytes, match: Callable[[bytes], bool], reads: int = 10,
            attempts: int = 5) -> bytes | None:
        """Send a request and read up to `reads` reports for the reply (official: 10 × 50 ms), retrying."""
        for _ in range(attempts):
            self.flush()
            self.send(report)
            for _ in range(reads):
                r = self.recv(READ_TIMEOUT_MS)
                if r is not None and match(r):
                    return r
        return None

    def config_reply(self, report: bytes, cmd: int, offset: int | None = None, **kw) -> p.Reply | None:
        """Wait for the reply to a config command. With `offset`, a reply that names another offset is ignored (a
        reply with offset 0 is accepted, in case the firmware doesn't echo it)."""
        def match(raw):
            rep = p.parse(raw)
            if not p.is_config_reply(rep, cmd):
                return False
            return offset is None or rep.offset in (offset, 0)
        r = self.ask(report, match, **kw)
        return p.parse(r) if r else None

    # ---- identification ----
    def identify(self) -> Status:
        self.drain()
        r = self.ask(p.identify(), p.is_identify_reply)
        if r is None:
            raise DeviceError("the device doesn't answer (is it an Ultimate 2 or its receiver?)")
        info = p.parse_identify(p.parse(r))
        linked, cver, edition, mode = False, None, 0, None
        if info.pid == p.PID_RECEIVER:
            # the official app asks for the linked controller only when the receiver enumerates as 310b; as 6013
            # it has no controller behind it
            if self.found.pid == p.PID_XINPUT:
                ci = self.ask(p.controller_info(), lambda raw: p.parse_controller_info(raw) is not None,
                              attempts=2)
                if ci:
                    cver, _beta, edition = p.parse_controller_info(ci)
                    linked = cver != 0
        else:
            linked, cver = True, info.version
            v = self.ask(p.Q_VERSION, lambda raw: p.parse_version_reply(raw) is not None, attempts=2)
            if v:
                edition = p.parse_version_reply(v)[2]
        if linked:
            m = self.ask(p.get_mode(), lambda raw: len(raw) > 18 and raw[0] == p.REPORT_IN and raw[1] == 4
                         and raw[4] == 0x05 and raw[5] == 0x01, attempts=2)
            if m:
                mode = 3 if m[18] == 1 else 1
        self.status = Status(self.found.pid, info, linked, cver, edition, mode)
        return self.status

    def require_controller(self) -> Status:
        st = self.status or self.identify()
        if not st.controller_linked:
            raise DeviceError("no controller linked to the receiver: turn the controller on (or plug it in)")
        return st

    # ---- session ----
    def begin(self):
        """What the official app does before talking settings: live button reports off, select the platform."""
        st = self.require_controller()
        self.send(p.report_state(False))
        self._reports_off = True
        time.sleep(0.05)
        self.drain()
        if st.gamepad_mode is not None:
            self.config_reply(p.select_platform(st.gamepad_mode), p.CMD_PLATFORM, attempts=2)

    def end(self):
        if self._reports_off:
            self.send(p.report_state(True))
            self._reports_off = False

    # ---- config image ----
    def read_config(self, progress: Callable[[int], None] | None = None) -> Config:
        data = bytearray()
        failures = 0
        while len(data) < p.CONFIG_SIZE:
            off = len(data)
            rep = self.config_reply(p.read_block(off, p.CONFIG_SIZE - off), p.CMD_READ_BLOCK, offset=off,
                                    attempts=1)
            if rep is None or not rep.data:
                failures += 1
                if failures >= 30:
                    raise DeviceError(f"reading settings failed at offset {off:#x}")
                time.sleep(0.05)
                continue
            failures = 0
            data += rep.data[:p.CONFIG_SIZE - off]
            if progress:
                progress(len(data) * 100 // p.CONFIG_SIZE)
        return Config(bytes(data))

    def write_ranges(self, cfg: Config, ranges: list[tuple[int, int]]):
        for off, n in ranges:
            end = off + n
            pos = off
            failures = 0
            while pos < end:
                chunk = bytes(cfg.data[pos:min(end, pos + p.BLOCK_CHUNK)])
                rep = self.config_reply(p.write_block(pos, chunk), p.CMD_WRITE_BLOCK, offset=pos, attempts=1)
                if rep is None:
                    failures += 1
                    if failures >= 30:
                        raise DeviceError(f"writing settings failed at offset {pos:#x}")
                    continue
                failures = 0
                step = (rep.length & 0xFF) or len(chunk)   # the device reports how much it took
                pos += min(step, len(chunk))
        self.save()

    def save(self):
        if self.config_reply(p.save(), p.CMD_SAVE, reads=60, attempts=3) is None:
            raise DeviceError("the controller didn't confirm saving the settings")

    def write_config(self, new: Config, old: Config | None, verify: bool = True):
        """Write what changed (or everything, without a known previous image), commit, and read it back."""
        if old is None:
            new.update_crc()
            ranges = [(0, p.CONFIG_SIZE)]
        else:
            ranges = new.changed_ranges(old)
        if not ranges:
            return
        self.write_ranges(new, ranges)
        if not verify:
            return
        for attempt in range(2):
            back = self.read_config()
            bad = [(o, n) for o, n in ranges if back.data[o:o + n] != new.data[o:o + n]]
            if not bad:
                return
            if attempt == 0:
                self.write_ranges(new, bad)        # one more go at whatever didn't stick
        raise DeviceError("the controller's settings don't match what was written (offsets "
                          + ", ".join(f"{o:#x}" for o, _ in bad) + "); a backup of the previous settings is in "
                          "~/.local/state/open8bitdo/backups")

    # ---- lighting mode ----
    def get_theme(self) -> int | None:
        rep = self.config_reply(p.get_theme(), p.CMD_GET_THEME, attempts=3)
        if rep is None or not rep.data:
            return None
        return rep.data[0]

    def set_theme(self, value: int):
        if self.config_reply(p.set_theme(value), p.CMD_SET_THEME, attempts=3) is None:
            raise DeviceError("the controller didn't confirm the lighting mode")

    def rumble(self, left: int, right: int, ms: int = 1000):
        """Run the motors (0..255 each) for `ms` ms: the official vibration test."""
        self.config_reply(p.rumble(left, right, ms), p.CMD_RUMBLE, attempts=1)

    # ---- macros ----
    def read_macro(self, mode: int, slot: int, index: int, steps: int) -> bytes:
        total = steps * macros.STEP_SIZE
        base = index * p.MACRO_REGION
        data = bytearray()
        failures = 0
        while len(data) < total:
            rep = self.config_reply(p.macro_read(mode, slot, base + len(data), total - len(data), total),
                                    p.CMD_MACRO_READ, attempts=1)
            if rep is None or not rep.data:
                failures += 1
                if failures >= 30:
                    raise DeviceError(f"reading macro {index + 1} of profile {slot + 1} failed")
                continue
            failures = 0
            data += rep.data
        return bytes(data[:total])

    def erase_macro(self, mode: int, slot: int, index: int):
        rep = self.config_reply(p.macro_erase(mode, slot, index * p.MACRO_REGION), p.CMD_MACRO_ERASE,
                                reads=60, attempts=2)
        if rep is None:
            raise DeviceError("the controller didn't confirm erasing the macro")

    def write_macro(self, mode: int, slot: int, index: int, steps: bytes):
        """Erase the macro's 4 KiB region and write the steps (official EraseMacro + WriteMacro + save)."""
        self.erase_macro(mode, slot, index)
        base = index * p.MACRO_REGION
        body = macros.padded(steps)
        total = base + len(body)
        pos = 0
        failures = 0
        while pos < len(body):
            chunk = body[pos:pos + p.MACRO_CHUNK]
            rep = self.config_reply(p.macro_write(mode, slot, chunk, base + pos, total), p.CMD_MACRO_WRITE,
                                    attempts=1)
            if rep is None:
                failures += 1
                if failures >= 30:
                    raise DeviceError(f"writing macro {index + 1} of profile {slot + 1} failed")
                continue
            failures = 0
            pos += (rep.length & 0xFFFF) or len(chunk)
        self.save()
        back = self.read_macro(mode, slot, index, len(steps) // macros.STEP_SIZE)
        if back != steps[:len(back)] or len(back) != len(steps) // macros.STEP_SIZE * macros.STEP_SIZE:
            raise DeviceError(f"macro {index + 1} of profile {slot + 1} didn't read back as written")

    def read_all_macros(self, cfg: Config) -> dict[tuple[int, int], list[macros.Step]]:
        out = {}
        for slot in range(3):
            if not cfg.macros_valid(slot):
                continue
            for i in range(MACROS_PER_SLOT):
                h = cfg.macro(slot, i)
                if not h.key_map or not h.max_steps:
                    continue
                n = min(h.max_steps, macros.MAX_STEPS)
                out[(slot, i)] = macros.unpack_steps(self.read_macro(cfg.gamepad_mode, slot, i, n), n)
        return out

    # ---- firmware ----
    def updater(self, target_pid: int) -> firmware.Updater:
        st = self.status or self.identify()
        if target_pid == p.PID_RECEIVER:
            if not st.device.is_receiver:
                raise DeviceError("no receiver here (plug the receiver in)")
            return firmware.Updater(self, wireless=False)
        if not st.controller_linked:
            raise DeviceError("no controller here: plug it in or turn it on")
        return firmware.Updater(self, wireless=st.device.is_receiver)

    def current_version(self, target_pid: int) -> int | None:
        st = self.status or self.identify()
        if target_pid == p.PID_RECEIVER:
            return st.device.version if st.device.is_receiver else None
        return st.controller_version
