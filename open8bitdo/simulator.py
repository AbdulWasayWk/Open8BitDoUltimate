"""A simulated Ultimate 2 (controller, receiver, or receiver + controller) speaking the protocol, for tests and for
trying the app without hardware (`OPEN8BITDO_SIMULATE=1`). It behaves like the real firmware as far as the official
app's code tells us; it is not a capture of the real device.
"""
from __future__ import annotations

import struct
from collections import deque

from . import config as cfgmod, protocol as p


class SimulatedDevice:
    """Looks like a hidapi device: write(report) / read(n, timeout)."""

    def __init__(self, kind: str = "wired", edition: int = 2, mode: int = 3, controller_fw: bytes | None = None,
                 receiver_fw: bytes | None = None, controller_version: int = 109, receiver_version: int = 104,
                 blank: bool = False):
        self.kind = kind                    # "wired", "receiver" (+ controller), "receiver-idle"
        self.edition = edition
        self.mode = mode                    # 3 X-input, 1 D-input
        self.config = bytearray(bytes(cfgmod.blank(mode)))
        if blank:     # a new controller: never configured, all 0xFF but the live mode / active-slot fields
            self.config = bytearray(b"\xff" * p.CONFIG_SIZE)
            self.config[0x10:0x14] = bytes([mode, 0, 3, 0])
        self.saved = bytes(self.config)
        self.theme = 2
        self.macros = {}                    # (mode, slot) -> bytearray(4 * 4096)
        self.out = deque()
        self.log = []                       # every report written
        self.fail_next = {}                 # cmd -> how many replies to drop
        self.duplicate = False              # send every reply twice (late replies)
        self.ignore_writes = 0              # acknowledge but don't store this many block writes
        self.versions = {p.PID_CONTROLLER: controller_version, p.PID_RECEIVER: receiver_version}
        self.flash = {p.PID_CONTROLLER: bytearray(controller_fw or b""), p.PID_RECEIVER: bytearray(receiver_fw or b"")}
        self.spare = {k: bytearray(v) for k, v in self.flash.items()}   # OTA area starts as a copy
        self.finished = {}
        self.reset_count = 0
        self.closed = False

    # ---- hidapi surface ----
    def write(self, data):
        r = bytes(data)
        self.log.append(r)
        self._handle(r)
        return len(r)

    def read(self, n, timeout_ms=0):
        if self.out:
            return list(self.out.popleft())
        return []

    def set_nonblocking(self, v):
        pass

    def close(self):
        self.closed = True

    # ---- helpers ----
    @property
    def device_pid(self):
        return p.PID_CONTROLLER if self.kind == "wired" else p.PID_RECEIVER

    @property
    def controller_present(self):
        return self.kind in ("wired", "receiver")

    def _reply(self, channel, a, b, data=b"", length=None, total=0, offset=0):
        if self.fail_next.get(b):
            self.fail_next[b] -= 1
            return
        n = len(data) if length is None else length
        body = bytes([p.REPORT_IN, channel]) + struct.pack("<HHHHII", a, b, n, p.crc16(data), total, offset) + data
        self.out.append(body + bytes(64 - len(body)))
        if self.duplicate:
            self.out.append(body + bytes(64 - len(body)))

    def _raw(self, *body):
        self.out.append(bytes(body) + bytes(64 - len(body)))

    def _handle(self, r):
        if r[0] != p.REPORT_OUT:
            return
        ch = r[1]
        if r[:5] == p.Q_VERSION[:5]:
            v = self.versions[self.device_pid]
            self._raw(p.REPORT_IN, 0x22, v & 0xFF, v >> 8, 0, 0, self.edition if self.kind == "wired" else 0)
            return
        cmd, sub, length, crc, total, offset = struct.unpack_from("<HHHHII", r, 2)
        data = r[p.DATA_OFFSET:p.DATA_OFFSET + length]
        if ch == p.CH_CONFIG:
            self.last_crc = crc
            self._config(cmd, sub, length, total, offset, data)
        elif ch in (p.CH_UPDATE, p.CH_UPDATE_WIRELESS):
            target = p.PID_CONTROLLER if (ch == p.CH_UPDATE_WIRELESS or self.kind == "wired") else p.PID_RECEIVER
            self._update(target, cmd, length, total, offset, r[p.DATA_OFFSET:p.DATA_OFFSET + length])

    def _config(self, cmd, sub, length, total, offset, data):
        R = p.CMD_REPLY
        if cmd == p.CMD_IDENTIFY:
            v = self.versions[self.device_pid]
            body = bytes([p.REPORT_IN, 4, 4, 0, 0, 1]) + bytes(12) + bytes([v & 0xFF, v >> 8, 0, 0]) \
                + struct.pack("<H", self.device_pid)
            self.out.append(body + bytes(64 - len(body)))
            return
        if cmd == p.CMD_CONTROLLER_INFO:
            v = self.versions[p.PID_CONTROLLER] if self.controller_present else 0
            body = bytes([p.REPORT_IN, 4, 4, 0, 0x21, 1]) + bytes(13) + bytes([v & 0xFF, v >> 8, 0, 0, self.edition])
            self.out.append(body + bytes(64 - len(body)))
            return
        if not self.controller_present:
            return                                   # an idle receiver has nobody to forward to
        if cmd == p.CMD_GET_MODE:
            body = bytes([p.REPORT_IN, 4, 4, 0, 5, 1]) + bytes(12) + bytes([1 if self.mode == 3 else 0])
            self.out.append(body + bytes(64 - len(body)))
        elif cmd == p.CMD_REPORT_STATE:
            pass
        elif cmd == p.CMD_RUMBLE:
            self.last_rumble = (length & 0xFF, length >> 8, sub)
            self._reply(4, R, cmd)
        elif cmd == p.CMD_PLATFORM:
            self._reply(4, R, cmd)
        elif cmd == p.CMD_READ_BLOCK:
            n = min(length, p.CONFIG_SIZE - offset, 46)
            self._reply(4, R, cmd, bytes(self.config[offset:offset + n]), total=total, offset=offset)
        elif cmd == p.CMD_WRITE_BLOCK:
            if self.last_crc != p.crc16(data):
                raise AssertionError("config write with a bad CRC")
            if self.ignore_writes:
                self.ignore_writes -= 1
            else:
                self.config[offset:offset + len(data)] = data
            self._reply(4, R, cmd, length=len(data), total=total, offset=offset)
        elif cmd == p.CMD_SAVE and sub == p.SAVE_SUB:
            self.saved = bytes(self.config)
            self._reply(4, R, cmd)
        elif cmd == p.CMD_SET_THEME:
            self.theme = sub
            self._reply(4, R, cmd)
        elif cmd == p.CMD_GET_THEME:
            self._reply(4, R, cmd, bytes([self.theme]))
        elif cmd in (p.CMD_MACRO_ERASE, p.CMD_MACRO_WRITE, p.CMD_MACRO_READ):
            mode, slot = sub >> 8, sub & 0xFF
            region = self.macros.setdefault((mode, slot), bytearray(b"\xff" * 4 * p.MACRO_REGION))
            if cmd == p.CMD_MACRO_ERASE:
                region[offset:offset + length] = b"\xff" * length
                self._reply(4, R, cmd)
            elif cmd == p.CMD_MACRO_WRITE:
                region[offset:offset + len(data)] = data
                self._reply(4, R, cmd, length=len(data))
            else:
                n = min(length, 32)
                self._reply(4, R, cmd, bytes(region[offset:offset + n]))

    def _update(self, target, cmd, length, total, offset, data):
        spare = self.spare[target]
        if cmd == p.FW_INFO:
            self._reply(5, 0, cmd, struct.pack("<HHH", 0, 0, target))
        elif cmd == p.FW_CRC:
            off, n = struct.unpack_from("<II", data)
            self._reply(5, 0, cmd, struct.pack("<H", p.crc16(bytes(spare[off:off + n]))))
        elif cmd == p.FW_ERASE:
            if len(spare) < offset + 0x1000:
                spare.extend(b"\xff" * (offset + 0x1000 - len(spare)))
            spare[offset:offset + 0x1000] = b"\xff" * 0x1000
            self._reply(5, 0, cmd)
        elif cmd == p.FW_WRITE:
            if len(spare) < offset + len(data):
                spare.extend(b"\xff" * (offset + len(data) - len(spare)))
            spare[offset:offset + len(data)] = data
            self._reply(5, 0, cmd)
        elif cmd == p.FW_FINISH:
            size, version = struct.unpack_from("<II", data)
            self.finished[target] = (size, version)
            self._reply(5, 0, cmd)
        elif cmd == p.FW_RESET:
            if target in self.finished:
                size, version = self.finished.pop(target)
                self.flash[target] = bytearray(spare[:size])
                self.versions[target] = version
            self.reset_count += 1
