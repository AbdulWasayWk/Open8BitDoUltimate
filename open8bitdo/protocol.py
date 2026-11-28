"""8BitDo Ultimate 2 HID protocol: packet framing, CRC, command builders and reply parsers. Pure, no I/O.

Everything here mirrors what the official "8BitDo Ultimate Software V2" (1.38) sends, byte for byte, as read from
its native `8BitDoAdvance.dll` (see docs/PROTOCOL.md for the derivation).

Reports are 64 bytes on the vendor HID interface (usage page 0xFFA0): output report 0x81, input report 0x02.

    out: 81 | ch | cmd:u16 | sub:u16 | len:u16 crc:u16 | total:u32 | offset:u32 | data[...] | 0-pad to 64
    in:  02 | ch | a:u16   | b:u16   | len:u16 crc:u16 | total:u32 | offset:u32 | data[...]

`ch` is 0x04 for configuration commands, 0x05 for firmware-update commands (0x06 = update the controller through
the receiver). Configuration replies come back as a=4, b=<cmd>; update replies as a=<status, 0 = OK>, b=<cmd>.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

VID = 0x2DC8
PID_XINPUT = 0x310B          # controller on the cable, or the receiver with the controller linked, in X-input mode
PID_CONTROLLER = 0x6012      # Ultimate 2 controller (its own ID, as reported by the identify command)
PID_RECEIVER = 0x6013        # Ultimate 2 2.4 GHz receiver
USAGE_PAGES = (0xFFA0, 0xFF7A)   # vendor configuration interface: 0xFFA0 as 6012/6013, 0xFF7A as 310b

REPORT_OUT = 0x81
REPORT_IN = 0x02
CH_CONFIG = 0x04
CH_UPDATE = 0x05
CH_UPDATE_WIRELESS = 0x06
REPORT_LEN = 64
HEADER_LEN = 16                # cmd .. offset
DATA_OFFSET = 2 + HEADER_LEN   # where data starts in a report (with the report ID)
BLOCK_CHUNK = 45               # max data bytes per config block read/write (official clamp 0x2d)
MACRO_CHUNK = 32               # max data bytes per macro read/write (official clamp 0x20)
FW_CHUNK = 46                  # firmware bytes per write packet (official 0x2e)

# configuration commands (channel 0x04)
CMD_WRITE_BLOCK = 0x01         # write into the config image at offset
CMD_READ_BLOCK = 0x02          # read from the config image at offset
CMD_REPLY = 0x04               # reply marker (field a of every config reply)
CMD_SAVE = 0x06                # sub 0x123: commit the config image to flash
SAVE_SUB = 0x123
CMD_REPORT_STATE = 0x07        # sub 1/0: live button reports on/off (the official app turns them off while it talks)
CMD_RUMBLE = 0x08             # sub = duration ms; len field = left | right << 8 (0..255): run the motors (test)
CMD_PLATFORM = 0x14            # sub = gamepad mode: select which platform's settings the following reads/writes use
CMD_SET_THEME = 0x40           # sub = lighting mode
CMD_GET_THEME = 0x41
CMD_IDENTIFY = 0x0100          # data: version*100 u16, beta u8, -, PID u16
CMD_GET_MODE = 0x0105          # data[0]: 1 = X-input, 0 = D-input
CMD_CONTROLLER_INFO = 0x0121   # through the receiver: the linked controller's version and edition
CMD_MACRO_READ = 0x102
CMD_MACRO_WRITE = 0x103
CMD_MACRO_ERASE = 0x104

# firmware update commands (channel 0x05 / 0x06)
FW_ERASE = 0x04                # erase the 4 KiB block at offset
FW_WRITE = 0x03
FW_RESET = 0x07
FW_INFO = 0xC1                 # "init": reply data carries the PID; the official app sends it before updating
FW_CRC = 0xC3                  # CRC-16 of a flash range (data: offset u32, len u32, pad u32)
FW_FINISH = 0xC4               # data: image size u32, version u32 (marks the new image valid)

# simple queries on channel 0x05 (no header semantics in the reply)
Q_VERSION = bytes([REPORT_OUT, 0x05, 0x00, 0x21, 0x01]) + bytes(59)   # reply 02 22 ver:u16 beta:u8 - edition:u8

CONFIG_SIZE = 0x638            # 1592-byte config image (3 profile slots)
MACRO_REGION = 0x1000          # each macro has 4 KiB on the device

GAMEPAD_MODES = {0: "Switch", 1: "D-input (Android)", 2: "macOS", 3: "X-input (Windows)"}
EDITIONS = {0: "", 2: "Wuchang", 3: "Honkai: Star Rail - Evernight", 4: "Clear Blue"}

# The official app's packets come from a debug build that fills unused stack with 0xCC; the data area of a read
# request is never initialised, so it goes out as 0xCC bytes (and the CRC covers them). We send the same bytes.
FILL = 0xCC


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/MODBUS (reflected poly 0xA001, init 0xFFFF, no final xor): the app's ANSI_CRC_16."""
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _report(channel: int, header: bytes, data: bytes = b"") -> bytes:
    body = bytes([REPORT_OUT, channel]) + header + data
    if len(body) > REPORT_LEN:
        raise ValueError("report too long")
    return body + bytes(REPORT_LEN - len(body))


def header(cmd: int, sub: int = 0, length: int = 0, crc: int = 0, total: int = 0, offset: int = 0) -> bytes:
    return struct.pack("<HHHHII", cmd & 0xFFFF, sub & 0xFFFF, length & 0xFFFF, crc & 0xFFFF, total, offset)


def block_packet(cmd: int, sub: int = 0, data: bytes | None = None, length: int = 0, total: int = 0,
                 offset: int = 0, limit: int = BLOCK_CHUNK) -> bytes:
    """A config packet that carries a CRC of its data area (the app's block read/write builder).

    With `data=None` (a read request) the data area is `length` 0xCC bytes, as the official app sends it.
    """
    if data is None:
        n = min(length, limit)
        payload = bytes([FILL]) * n
    else:
        payload = bytes(data[:limit])
        n = len(payload)
    return _report(CH_CONFIG, header(cmd, sub, n, crc16(payload), total, offset), payload)


def plain_packet(cmd: int, sub: int = 0, length: int = 0, offset: int = 0) -> bytes:
    """A config packet without data or CRC (save, report state, macro erase)."""
    return _report(CH_CONFIG, header(cmd, sub, length, 0, 0, offset))


def raw_packet(*body: int) -> bytes:
    return bytes(body) + bytes(REPORT_LEN - len(body))


# ---- config channel requests ----

def read_block(offset: int, remaining: int, total: int = CONFIG_SIZE) -> bytes:
    return block_packet(CMD_READ_BLOCK, 0, None, remaining, total, offset)


def write_block(offset: int, data: bytes, total: int = CONFIG_SIZE) -> bytes:
    return block_packet(CMD_WRITE_BLOCK, 0, data, total=total, offset=offset)


def save() -> bytes:
    return plain_packet(CMD_SAVE, SAVE_SUB)


def report_state(on: bool) -> bytes:
    return plain_packet(CMD_REPORT_STATE, 1 if on else 0)


def rumble(left: int, right: int, ms: int = 1000) -> bytes:
    """The official vibration test (setRUMBLE): motors at left/right strength 0..255 for `ms` milliseconds."""
    return plain_packet(CMD_RUMBLE, ms, (left & 0xFF) | (right & 0xFF) << 8)


def select_platform(mode: int) -> bytes:
    return block_packet(CMD_PLATFORM, mode, b"")


def set_theme(value: int) -> bytes:
    return block_packet(CMD_SET_THEME, value, b"", limit=MACRO_CHUNK)


def get_theme() -> bytes:
    return block_packet(CMD_GET_THEME, 0, b"")


def identify() -> bytes:
    return raw_packet(REPORT_OUT, CH_CONFIG, 0x00, 0x01)


def get_mode() -> bytes:
    return raw_packet(REPORT_OUT, CH_CONFIG, 0x05, 0x01)


def controller_info() -> bytes:
    return raw_packet(REPORT_OUT, CH_CONFIG, 0x21, 0x01, 0x00, 0x00, 0x06)


def macro_params(mode: int, slot: int) -> int:
    return ((mode & 0xFF) << 8) | (slot & 0xFF)


def macro_erase(mode: int, slot: int, offset: int, length: int = MACRO_REGION) -> bytes:
    return plain_packet(CMD_MACRO_ERASE, macro_params(mode, slot), length, offset)


def macro_write(mode: int, slot: int, data: bytes, offset: int, total: int) -> bytes:
    return block_packet(CMD_MACRO_WRITE, macro_params(mode, slot), data, total=total, offset=offset,
                        limit=MACRO_CHUNK)


def macro_read(mode: int, slot: int, offset: int, remaining: int, total: int) -> bytes:
    return block_packet(CMD_MACRO_READ, macro_params(mode, slot), None, remaining, total, offset,
                        limit=MACRO_CHUNK)


# ---- firmware channel requests ----

def fw_packet(cmd: int, length: int = 0, field8: int = 0, offset: int = 0, data: bytes | None = None,
              wireless: bool = False) -> bytes:
    """The app's Generate_BootCmdPacketupdate: header + optional data with a CRC of it.

    The update channel byte is 0x05, or 0x06 when the controller is updated through the receiver. The report is
    written as 0x81 + the first 63 bytes of the packet.
    """
    ch = CH_UPDATE_WIRELESS if wireless else CH_UPDATE
    if data:
        crc = crc16(data)
        hdr = header(cmd, 0, length, crc, field8, offset)
        return _report(ch, hdr, data)
    return _report(ch, header(cmd, 0, length, 0, field8, offset))


def fw_info(wireless=False) -> bytes:
    return fw_packet(FW_INFO, wireless=wireless)


def fw_crc(offset: int, length: int, wireless=False) -> bytes:
    # 12 bytes: offset, length and 4 never-initialised bytes (0xCC in the official app)
    data = struct.pack("<II", offset, length) + bytes([FILL]) * 4
    return fw_packet(FW_CRC, 12, 0, 0, data, wireless)


def fw_erase(offset: int, wireless=False) -> bytes:
    return fw_packet(FW_ERASE, 0, 0, offset, None, wireless)


def fw_write(offset: int, data: bytes, wireless=False) -> bytes:
    return fw_packet(FW_WRITE, len(data), len(data), offset, data, wireless)


def fw_finish(size: int, version: int, wireless=False) -> bytes:
    return fw_packet(FW_FINISH, 8, 8, 0, struct.pack("<II", size, version), wireless)


def fw_reset(wireless=False) -> bytes:
    return fw_packet(FW_RESET, 8, 8, 0, None, wireless)


# ---- replies ----

@dataclass
class Reply:
    channel: int
    a: int           # config: 4 (reply marker); update: status (0 = OK)
    b: int           # the command this answers
    length: int
    crc: int
    total: int
    offset: int
    data: bytes      # `length` bytes from offset 18 (clipped to the report)
    raw: bytes

    @property
    def ok(self) -> bool:
        return self.a == 0


def parse(report: bytes) -> Reply | None:
    """Parse an input report (with its report ID 0x02). None if it isn't a framed reply."""
    r = bytes(report)
    if len(r) < DATA_OFFSET or r[0] != REPORT_IN:
        return None
    a, b, length, crc, total, offset = struct.unpack_from("<HHHHII", r, 2)
    data = r[DATA_OFFSET:DATA_OFFSET + length]
    return Reply(r[1], a, b, length, crc, total, offset, data, r)


def is_config_reply(rep: Reply | None, cmd: int) -> bool:
    return rep is not None and rep.channel == CH_CONFIG and rep.a == CMD_REPLY and rep.b == cmd


def is_update_reply(rep: Reply | None, cmd: int) -> bool:
    """The app accepts channel bytes with (ch & 5) == 5 and a status of 0 for success."""
    return rep is not None and (rep.channel & 0x05) == 0x05 and rep.b == cmd


@dataclass
class DeviceInfo:
    pid: int                 # 0x6012 controller / 0x6013 receiver
    version: int             # firmware version * 100
    beta: int

    @property
    def version_str(self) -> str:
        return f"{self.version // 100}.{self.version % 100:02d}"

    @property
    def is_receiver(self) -> bool:
        return self.pid == PID_RECEIVER


def parse_identify(rep: Reply) -> DeviceInfo:
    raw = rep.raw
    return DeviceInfo(pid=raw[22] | raw[23] << 8, version=raw[18] | raw[19] << 8, beta=raw[20])


def is_identify_reply(raw: bytes) -> bool:
    return len(raw) >= 24 and raw[0] == REPORT_IN and raw[1] == CH_CONFIG and raw[5] == 0x01 and raw[4] == 0x00


def parse_version_reply(raw: bytes) -> tuple[int, int, int] | None:
    """Reply to Q_VERSION: (version*100, beta, edition) or None."""
    if len(raw) < 7 or raw[0] != REPORT_IN or raw[1] != 0x22:
        return None
    return raw[2] | raw[3] << 8, raw[4], raw[6]


def parse_controller_info(raw: bytes) -> tuple[int, int, int] | None:
    """Reply to CMD_CONTROLLER_INFO through the receiver: (version*100, beta, edition) of the linked controller."""
    if len(raw) < 24 or raw[0] != REPORT_IN or raw[1] != CH_CONFIG or raw[4] != 0x21 or raw[5] != 0x01:
        return None
    return raw[19] | raw[20] << 8, raw[21], raw[23]


def parse_controller_battery(raw: bytes) -> int | None:
    """Byte 18 of the controller-info reply; 0x64 (100) on a charged controller: battery percent (unconfirmed)."""
    return raw[18] if len(raw) > 18 else None
