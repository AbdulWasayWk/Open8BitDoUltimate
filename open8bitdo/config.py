"""The Ultimate 2 configuration image (1592 bytes, `custom_config_record_t_u2` in the official app).

The controller keeps three profile slots. The image is edited in place: every accessor reads/writes the exact bytes,
so fields this module doesn't know about, padding and unknown values survive a read → modify → write round trip
unchanged. Offsets were checked against the official native writers (writeUltimate2MapKey, writeUltimate2single…).

Layout (all little-endian; [3] = one entry per profile slot):

    0x000 flag[3] u32          slot in use (0x20200911)        0x494 sixaxis[3]   12 B  gyro → stick
    0x00C crc u32              CRC-16 of the image (unchecked)  0x4B8 dynamic[3]   12 B  lighting "dynamic"
    0x010 gamepad_mode u16     0 Switch, 1 D-input, 3 X-input   0x4DC hotwheel[3]  16 B  lighting "hotwheel"
    0x012 cur_slot u16         active profile                   0x50C single[3]   100 B  lighting "custom" (24 LEDs)
    0x014 name[3][32]          profile names (UTF-8)
    0x074 rumble[3]      12 B  vibration strength per motor
    0x098 joystick[3]     8 B  stick dead zone / range
    0x0B0 trigger[3]      8 B  trigger dead zone / range
    0x0C8 special[3]      8 B  feature bits (axis inversion, swaps…)
    0x0E0 map_key[3]     92 B  button mapping table (22 × u32)
    0x1F4 macro_fun[3]  216 B  4 macro headers per slot
    0x47C x_rumble[3]     8 B  trigger-vibration input range
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from . import buttons
from .protocol import CONFIG_SIZE, crc16

ENABLE_FLAG = 0x20200911       # a section with this flag is in use (official enableFlag)
DISABLE_FLAG = 0x20190000      # official notenableFlag (gyro off)
SLOTS = 3
MACROS_PER_SLOT = 4

OFF_FLAG, OFF_CRC, OFF_MODE, OFF_CUR_SLOT = 0x000, 0x00C, 0x010, 0x012
OFF_NAME, NAME_LEN = 0x014, 32
OFF_RUMBLE, RUMBLE_SIZE = 0x074, 12
OFF_JOY, JOY_SIZE = 0x098, 8
OFF_TRIGGER, TRIGGER_SIZE = 0x0B0, 8
OFF_SPECIAL, SPECIAL_SIZE = 0x0C8, 8
OFF_MAP, MAP_SIZE, MAP_COUNT = 0x0E0, 92, 22
OFF_MACRO, MACRO_FUN_SIZE, MACRO_REC_SIZE = 0x1F4, 216, 52
OFF_XRUMBLE, XRUMBLE_SIZE = 0x47C, 8
OFF_SIXAXIS, SIXAXIS_SIZE = 0x494, 12
OFF_DYNAMIC, DYNAMIC_SIZE = 0x4B8, 12
OFF_HOTWHEEL, HOTWHEEL_SIZE = 0x4DC, 16
OFF_SINGLE, SINGLE_SIZE, LED_COUNT = 0x50C, 100, 24

# Feature bits (official switchSpecial_feature / HandleSpecial_feature). The official app shows only the first seven
# for the Ultimate 2 (labels from its language table); the rest belong to other 8BitDo controllers and are kept as read.
FEATURES = {
    "invert_lx": (0x1, "Invert X-axis (left stick)"),
    "invert_ly": (0x2, "Invert Y-axis (left stick)"),
    "invert_rx": (0x4, "Invert X-axis (right stick)"),
    "invert_ry": (0x8, "Invert Y-axis (right stick)"),
    "swap_sticks": (0x10, "Swap the left and right joysticks"),
    "swap_dpad": (0x100, "Swap D-pad and left joystick"),
    "swap_triggers": (0x80, "Swap LT and RT"),
}
OTHER_FEATURE_BITS = {0x200: "trigger mode", 0x400: "right stick to triggers", 0x800: "motion enhance",
                      0x1000: "dead-zone mode", 0x2000: "4-way stick", 0x4000: "sleep", 0x8000: "trigger vibration",
                      0x10000: "upward", 0x20000: "front", 0x40000: "after"}
# The flags the official UI masks out when you reset a page (official clearSticks/clearTriger/clearRumble).
STICK_FEATURE_MASK = 0xFFFFFFFF & ~(-13600 & 0xFFFFFFFF)
TRIGGER_FEATURE_MASK = 0xFFFFFFFF & ~(-641 & 0xFFFFFFFF)
RUMBLE_FEATURE_MASK = 0x8000

# Lighting modes (sent with CMD_SET_THEME; the per-slot colours live in the image).
THEMES = {2: "Dynamic", 3: "Hotwheel", 4: "Custom", 5: "Off"}
THEME_OFF = 5
THEME_OFF_COLOR2 = 6           # "off" on the Wuchang edition (official: m_ControllerColor == 2)
RUMBLE_LEVELS = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]


def edition_off_theme(edition: int) -> int:
    return THEME_OFF_COLOR2 if edition == 2 else THEME_OFF


# Default lighting colours of a new profile per edition (official temp_new): (dynamic colour, dynamic background)
DYNAMIC_DEFAULTS = {3: (0x340007, 0x260032), 4: (0x546C80, 0x003C70)}
DYNAMIC_DEFAULT = (0x260032, 0x084E50)
HOTWHEEL_DEFAULT = (0xCC6200, 0xCC0000, 7)
CUSTOM_DEFAULT = 0x7E3200
NEW_STICK_DEADZONE = 17

# Every per-slot section: (base offset, size). With the slot flag and name, a slot is exactly these ranges.
SLOT_SECTIONS = ((OFF_NAME, NAME_LEN), (OFF_RUMBLE, RUMBLE_SIZE), (OFF_JOY, JOY_SIZE), (OFF_TRIGGER, TRIGGER_SIZE),
                 (OFF_SPECIAL, SPECIAL_SIZE), (OFF_MAP, MAP_SIZE), (OFF_MACRO, MACRO_FUN_SIZE),
                 (OFF_XRUMBLE, XRUMBLE_SIZE), (OFF_SIXAXIS, SIXAXIS_SIZE), (OFF_DYNAMIC, DYNAMIC_SIZE),
                 (OFF_HOTWHEEL, HOTWHEEL_SIZE), (OFF_SINGLE, SINGLE_SIZE))


@dataclass
class MacroHeader:
    """One of the 4 macros of a slot (record_macro_content_t). Steps live in a separate 4 KiB region."""
    name: str
    gamepad_mode: int
    special_flag: int
    max_steps: int          # number of 10-byte steps
    offset: int             # region offset (index * 0x1000)
    key_map: int            # trigger button, MACRO_BITS layout (0 = unused)
    cycles: int             # repeat count
    interval_ms: int        # pause between repeats

    @property
    def trigger(self) -> str | None:
        return buttons.macro_key_of(self.key_map) if self.key_map else None


def _name_bytes(text: str) -> bytes:
    raw = text.encode("utf-8")[:NAME_LEN]
    while raw:   # don't cut a UTF-8 sequence in half
        try:
            raw.decode("utf-8")
            break
        except UnicodeDecodeError:
            raw = raw[:-1]
    return raw + bytes(NAME_LEN - len(raw))


def _name_text(raw: bytes) -> str:
    if all(b == 0xFF for b in raw):
        return ""
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


class Config:
    """A mutable view of the config image."""

    def __init__(self, data: bytes):
        if len(data) != CONFIG_SIZE:
            raise ValueError(f"config image must be {CONFIG_SIZE} bytes, got {len(data)}")
        self.data = bytearray(data)

    def copy(self) -> "Config":
        return Config(bytes(self.data))

    def __bytes__(self):
        return bytes(self.data)

    # ---- raw access ----
    def _u8(self, off):
        return self.data[off]

    def _set_u8(self, off, v):
        self.data[off] = int(v) & 0xFF

    def _u16(self, off):
        return struct.unpack_from("<H", self.data, off)[0]

    def _set_u16(self, off, v):
        struct.pack_into("<H", self.data, off, int(v) & 0xFFFF)

    def _u32(self, off):
        return struct.unpack_from("<I", self.data, off)[0]

    def _set_u32(self, off, v):
        struct.pack_into("<I", self.data, off, int(v) & 0xFFFFFFFF)

    def _f32(self, off):
        return struct.unpack_from("<f", self.data, off)[0]

    def _set_f32(self, off, v):
        struct.pack_into("<f", self.data, off, float(v))

    @staticmethod
    def _slot(slot):
        if not 0 <= slot < SLOTS:
            raise ValueError("profile slot must be 0, 1 or 2")
        return slot

    # ---- header ----
    @property
    def gamepad_mode(self) -> int:
        return self._u16(OFF_MODE)

    @property
    def current_slot(self) -> int:
        return self._u16(OFF_CUR_SLOT)

    def slot_used(self, slot) -> bool:
        return self._u32(OFF_FLAG + 4 * self._slot(slot)) == ENABLE_FLAG

    def mark_slot_used(self, slot):
        self._set_u32(OFF_FLAG + 4 * self._slot(slot), ENABLE_FLAG)

    def update_crc(self):
        """The official app stores a CRC-16 over the image (computed with the old CRC field in place). The firmware
        doesn't check it (partial writes never update it); we refresh it on full writes like the app does."""
        self._set_u32(OFF_CRC, crc16(bytes(self.data)))

    # ---- names ----
    def name(self, slot) -> str:
        off = OFF_NAME + NAME_LEN * self._slot(slot)
        return _name_text(bytes(self.data[off:off + NAME_LEN]))

    def set_name(self, slot, text: str):
        off = OFF_NAME + NAME_LEN * self._slot(slot)
        self.data[off:off + NAME_LEN] = _name_bytes(text)

    # ---- button mapping ----
    def _map_off(self, slot):
        return OFF_MAP + MAP_SIZE * self._slot(slot)

    def mapping_valid(self, slot) -> bool:
        return self._u32(self._map_off(slot)) == ENABLE_FLAG

    def mapping(self, slot) -> list[int]:
        """The 22 mapping values (MAP_BITS layout). An unused table reads as the factory defaults."""
        if not self.mapping_valid(slot):
            return buttons.default_mapping(self.gamepad_mode)
        off = self._map_off(slot) + 4
        return list(struct.unpack_from("<22I", self.data, off))

    def set_mapping(self, slot, values: list[int]):
        if len(values) != MAP_COUNT:
            raise ValueError("mapping table has 22 entries")
        off = self._map_off(slot)
        struct.pack_into("<22I", self.data, off + 4, *[v & 0xFFFFFFFF for v in values])
        # the official app marks the table in use only when it differs from the defaults
        if values != buttons.default_mapping(self.gamepad_mode):
            self._set_u32(off, ENABLE_FLAG)

    def set_button(self, slot, button: str, target: str):
        b = buttons.BY_KEY[button]
        if button not in buttons.REMAPPABLE:
            raise ValueError(f"{b.label} isn't remappable (the official app doesn't offer it either)")
        if target not in (buttons.STAR_TARGETS if button == "star" else buttons.TARGETS) \
                and not target.startswith("custom:"):
            raise ValueError(f"{b.label} can't be set to {target!r}")
        table = self.mapping(slot)
        table[b.index] = buttons.bits_of(target)
        self.set_mapping(slot, table)

    def button_target(self, slot, button: str) -> str:
        b = buttons.BY_KEY[button]
        return buttons.target_of(self.mapping(slot)[b.index], button)

    def reset_mapping(self, slot):
        off = self._map_off(slot)
        struct.pack_into("<22I", self.data, off + 4, *buttons.default_mapping(self.gamepad_mode))

    # ---- sticks / triggers ----
    def stick_range(self, slot, side: int) -> tuple[int, int]:
        """(dead zone, outer range) in 0..128 for side 0 = left, 1 = right."""
        off = OFF_JOY + JOY_SIZE * self._slot(slot) + 4 + 2 * side
        return self.data[off], self.data[off + 1]

    def set_stick_range(self, slot, side: int, start: int, end: int):
        if not 0 <= start < end <= 128:
            raise ValueError("stick range: 0 ≤ dead zone < range ≤ 128")
        base = OFF_JOY + JOY_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4 + 2 * side] = start
        self.data[base + 5 + 2 * side] = end

    def trigger_range(self, slot, side: int) -> tuple[int, int]:
        """(start, end) in 0..255 (the official UI shows percent: value * 100 / 255)."""
        off = OFF_TRIGGER + TRIGGER_SIZE * self._slot(slot) + 4 + 2 * side
        return self.data[off], self.data[off + 1]

    def set_trigger_range(self, slot, side: int, start: int, end: int):
        if not 0 <= start < end <= 255:
            raise ValueError("trigger range: 0 ≤ start < end ≤ 255")
        base = OFF_TRIGGER + TRIGGER_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4 + 2 * side] = start
        self.data[base + 5 + 2 * side] = end

    # ---- feature bits ----
    def features(self, slot) -> int:
        base = OFF_SPECIAL + SPECIAL_SIZE * self._slot(slot)
        if self._u32(base) != ENABLE_FLAG:
            return 0
        return self._u32(base + 4)

    def set_features(self, slot, bits: int):
        base = OFF_SPECIAL + SPECIAL_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self._set_u32(base + 4, bits)

    def feature(self, slot, name) -> bool:
        return bool(self.features(slot) & FEATURES[name][0])

    def set_feature(self, slot, name, on: bool):
        bit = FEATURES[name][0]
        bits = self.features(slot)
        self.set_features(slot, (bits | bit) if on else (bits & ~bit))

    # ---- vibration ----
    def rumble(self, slot) -> tuple[float, float]:
        base = OFF_RUMBLE + RUMBLE_SIZE * self._slot(slot)
        if self._u32(base) != ENABLE_FLAG:
            return 1.0, 1.0
        return self._f32(base + 4), self._f32(base + 8)

    def rumble_levels(self, slot) -> tuple[int, int]:
        """Strength per motor as the official 0–5 steps (0 = off, 5 = 100 %)."""
        return tuple(_level(v) for v in self.rumble(slot))

    def set_rumble_levels(self, slot, left: int, right: int):
        for v in (left, right):
            if not 0 <= v <= 5:
                raise ValueError("vibration level is 0..5")
        base = OFF_RUMBLE + RUMBLE_SIZE * self._slot(slot)
        self._set_f32(base + 4, RUMBLE_LEVELS[left])
        self._set_f32(base + 8, RUMBLE_LEVELS[right])
        self._set_u32(base, ENABLE_FLAG)

    def trigger_rumble_range(self, slot, side: int) -> tuple[int, int]:
        base = OFF_XRUMBLE + XRUMBLE_SIZE * self._slot(slot)
        if self._u32(base) != ENABLE_FLAG:
            return 1, 100
        return self.data[base + 4 + 2 * side], self.data[base + 5 + 2 * side]

    def set_trigger_rumble_range(self, slot, side: int, start: int, end: int):
        if not (1 <= start <= 91 and 9 <= end <= 100 and start < end):
            raise ValueError("trigger vibration range: 1 ≤ start ≤ 91, 9 ≤ end ≤ 100, start < end")
        base = OFF_XRUMBLE + XRUMBLE_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4 + 2 * side] = start
        self.data[base + 5 + 2 * side] = end

    # ---- gyro (six-axis) ----
    def gyro(self, slot) -> dict:
        base = OFF_SIXAXIS + SIXAXIS_SIZE * self._slot(slot)
        return {
            "enabled": self._u32(base) == ENABLE_FLAG,
            "key": self._u32(base + 4),                 # activation button, MACRO_BITS layout
            "activation": self.data[base + 8],           # 1 = hold, 2 = press to toggle
            "sensitivity": self.data[base + 9],          # 1..10
            "dead_compensation": self.data[base + 10],   # 0..100
            "stick": self.data[base + 11],               # 0 off, 1 right stick, 2 left stick
        }

    def set_gyro(self, slot, stick: int, key: int = 0, activation: int = 1, sensitivity: int = 5,
                 dead_compensation: int = 40):
        """Official AxisView: stick 0 turns the gyro off; enabling picks RT (right) / LT (left) as the default key."""
        if stick not in (0, 1, 2) or activation not in (0, 1, 2):
            raise ValueError("gyro: stick 0/1/2, activation 1 (hold) or 2 (toggle)")
        if not 1 <= sensitivity <= 10 or not 0 <= dead_compensation <= 100:
            raise ValueError("gyro: sensitivity 1..10, dead-zone compensation 0..100")
        base = OFF_SIXAXIS + SIXAXIS_SIZE * self._slot(slot)
        if stick == 0:
            key, activation, sensitivity, dead_compensation = 0, 0, 5, 40
        self._set_u32(base, ENABLE_FLAG if stick else DISABLE_FLAG)
        self._set_u32(base + 4, key)
        self.data[base + 8] = activation
        self.data[base + 9] = sensitivity
        self.data[base + 10] = dead_compensation
        self.data[base + 11] = stick

    # ---- lighting ----
    def dynamic(self, slot) -> tuple[int, int]:
        """(colour, background colour) as 0xRRGGBB."""
        base = OFF_DYNAMIC + DYNAMIC_SIZE * self._slot(slot)
        return self._u32(base + 4), self._u32(base + 8)

    def set_dynamic(self, slot, color: int, bg: int):
        base = OFF_DYNAMIC + DYNAMIC_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self._set_u32(base + 4, color)
        self._set_u32(base + 8, bg)

    def hotwheel(self, slot) -> tuple[int, int, int]:
        """(colour, background colour, speed)."""
        base = OFF_HOTWHEEL + HOTWHEEL_SIZE * self._slot(slot)
        return self._u32(base + 4), self._u32(base + 8), self.data[base + 12]

    def set_hotwheel(self, slot, color: int, bg: int, speed: int):
        base = OFF_HOTWHEEL + HOTWHEEL_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        self._set_u32(base + 4, color)
        self._set_u32(base + 8, bg)
        self.data[base + 12] = speed

    def leds(self, slot) -> list[int]:
        """The 24 custom LED colours (0xRRGGBB): 12 around the left stick, then 12 around the right."""
        base = OFF_SINGLE + SINGLE_SIZE * self._slot(slot)
        return list(struct.unpack_from("<24I", self.data, base + 4))

    def set_leds(self, slot, colors: list[int]):
        if len(colors) != LED_COUNT:
            raise ValueError("24 LED colours")
        base = OFF_SINGLE + SINGLE_SIZE * self._slot(slot)
        self._set_u32(base, ENABLE_FLAG)
        struct.pack_into("<24I", self.data, base + 4, *[c & 0xFFFFFF for c in colors])

    # ---- macros (headers; steps are separate) ----
    def _macro_off(self, slot, index):
        if not 0 <= index < MACROS_PER_SLOT:
            raise ValueError("macro index is 0..3")
        return OFF_MACRO + MACRO_FUN_SIZE * self._slot(slot) + 8 + MACRO_REC_SIZE * index

    def macros_valid(self, slot) -> bool:
        return self._u32(OFF_MACRO + MACRO_FUN_SIZE * self._slot(slot)) == ENABLE_FLAG

    def macro(self, slot, index) -> MacroHeader:
        off = self._macro_off(slot, index)
        name = _name_text(bytes(self.data[off:off + 32]))
        mode, special, steps, region = struct.unpack_from("<BBHH", self.data, off + 32)
        key, cycles, interval = struct.unpack_from("<III", self.data, off + 40)
        if not self.macros_valid(slot):
            key = 0
        return MacroHeader(name, mode, special, steps, region, key, cycles, interval)

    def set_macro(self, slot, index, header: MacroHeader | None):
        """Write one macro header (None = clear it) and update the slot's macro count like the official app."""
        off = self._macro_off(slot, index)
        if header is None:
            header = MacroHeader("", self.gamepad_mode, 0, 0, 0, 0, 0, 0)
        self.data[off:off + 32] = _name_bytes(header.name)
        struct.pack_into("<BBHH", self.data, off + 32, header.gamepad_mode, header.special_flag,
                         header.max_steps, header.offset)
        struct.pack_into("<III", self.data, off + 40, header.key_map, header.cycles, header.interval_ms)
        fun = OFF_MACRO + MACRO_FUN_SIZE * self._slot(slot)
        self._set_u32(fun, ENABLE_FLAG)
        count = sum(1 for i in range(MACROS_PER_SLOT) if struct.unpack_from("<H", self.data,
                                                                               self._macro_off(slot, i) + 34)[0])
        self.data[fun + 4] = count

    # ---- whole-slot operations ----
    def reset_slot(self, slot):
        """Factory values for one slot, as the official app's 'clear' functions write them."""
        self.reset_mapping(slot)
        base = OFF_RUMBLE + RUMBLE_SIZE * slot
        self._set_u32(base, ENABLE_FLAG)
        self._set_f32(base + 4, 1.0)
        self._set_f32(base + 8, 1.0)
        base = OFF_XRUMBLE + XRUMBLE_SIZE * slot
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4:base + 8] = bytes([1, 100, 1, 100])
        base = OFF_JOY + JOY_SIZE * slot
        self.data[base + 4:base + 8] = bytes([0, 128, 0, 128])
        base = OFF_TRIGGER + TRIGGER_SIZE * slot
        start = 77 if self.gamepad_mode == 0 else 0      # official isSupportSwitchTrigger: Switch mode starts at 77
        self.data[base + 4:base + 8] = bytes([start, 255, start, 255])
        self._set_u32(OFF_SPECIAL + SPECIAL_SIZE * slot + 4, 0)
        self.set_gyro(slot, 0)
        base = OFF_DYNAMIC + DYNAMIC_SIZE * slot
        self._set_u32(base + 4, 0)
        self._set_u32(base + 8, 0)
        base = OFF_HOTWHEEL + HOTWHEEL_SIZE * slot
        self._set_u32(base + 4, 0)
        self._set_u32(base + 8, 0)
        self.data[base + 12] = 7
        base = OFF_SINGLE + SINGLE_SIZE * slot
        self.data[base + 4:base + SINGLE_SIZE] = bytes(SINGLE_SIZE - 4)
        for i in range(MACROS_PER_SLOT):
            off = self._macro_off(slot, i)
            struct.pack_into("<HH", self.data, off + 34, 0, 0)       # max_steps, offset
            struct.pack_into("<I", self.data, off + 40, 0)            # key_map
            self.data[off + 33] = 0                                   # special_flag
        self.data[OFF_MACRO + MACRO_FUN_SIZE * slot + 4] = 0

    def slot_ranges(self, slot) -> list[tuple[int, int]]:
        """Every byte range that belongs to one profile slot (its flag, name and all sections)."""
        s = self._slot(slot)
        return [(OFF_FLAG + 4 * s, 4)] + [(off + size * s, size) for off, size in SLOT_SECTIONS]

    def slot_bytes(self, slot) -> bytes:
        return b"".join(bytes(self.data[o:o + n]) for o, n in self.slot_ranges(slot))

    def copy_slot_from(self, other: "Config", slot):
        for o, n in self.slot_ranges(slot):
            self.data[o:o + n] = other.data[o:o + n]

    def init_slot(self, slot, name: str = "", edition: int = 0):
        """Create a profile in an unused slot exactly as the official app does (temp_new + copyFile): every section
        with its 'in use' flag and the new-profile defaults (stick dead zone 17, edition colours, gyro off…)."""
        s = self._slot(slot)
        mode = self.gamepad_mode
        self._set_u32(OFF_FLAG + 4 * s, ENABLE_FLAG)
        self.set_name(s, name)
        base = OFF_RUMBLE + RUMBLE_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        self._set_f32(base + 4, 1.0)
        self._set_f32(base + 8, 1.0)
        base = OFF_XRUMBLE + XRUMBLE_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4:base + 8] = bytes([1, 100, 1, 100])
        base = OFF_JOY + JOY_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        self.data[base + 4:base + 8] = bytes([NEW_STICK_DEADZONE, 128, NEW_STICK_DEADZONE, 128])
        base = OFF_TRIGGER + TRIGGER_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        start = 77 if mode == 0 else 0
        self.data[base + 4:base + 8] = bytes([start, 255, start, 255])
        base = OFF_SPECIAL + SPECIAL_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        self._set_u32(base + 4, 0)
        base = OFF_MAP + MAP_SIZE * s
        self._set_u32(base, ENABLE_FLAG)
        struct.pack_into("<22I", self.data, base + 4, *buttons.default_mapping(mode))
        base = OFF_MACRO + MACRO_FUN_SIZE * s
        self.data[base:base + MACRO_FUN_SIZE] = bytes(MACRO_FUN_SIZE)
        self._set_u32(base, ENABLE_FLAG)
        for i in range(MACROS_PER_SLOT):
            self.data[base + 8 + MACRO_REC_SIZE * i + 32] = mode & 0xFF
        base = OFF_SIXAXIS + SIXAXIS_SIZE * s
        self.data[base:base + SIXAXIS_SIZE] = bytes(SIXAXIS_SIZE)
        self._set_u32(base, DISABLE_FLAG)
        self.data[base + 9] = 10          # sensitivity
        self.data[base + 10] = 40         # dead-zone compensation
        color, bg = DYNAMIC_DEFAULTS.get(edition, DYNAMIC_DEFAULT)
        self.set_dynamic(s, color, bg)
        self.set_hotwheel(s, *HOTWHEEL_DEFAULT)
        base = OFF_HOTWHEEL + HOTWHEEL_SIZE * s
        self.data[base + 13:base + 16] = bytes(3)
        self.set_leds(s, [CUSTOM_DEFAULT] * LED_COUNT)

    def clear_slot(self, slot):
        """Delete a profile: put its bytes back to the factory-blank state (0xFF), which the controller treats as
        "no profile" (verified on hardware 2026-11-28). The official app's delete instead zeroes the flags and leaves
        the values behind; the result is the same unused slot."""
        for o, n in self.slot_ranges(slot):
            self.data[o:o + n] = b"\xff" * n

    def copy_slot(self, src: int, dst: int):
        """Copy a profile to another slot (official copy())."""
        for (a, n), (b, _) in zip(self.slot_ranges(src), self.slot_ranges(dst)):
            self.data[b:b + n] = self.data[a:a + n]

    def changed_ranges(self, other: "Config", gap: int = 8) -> list[tuple[int, int]]:
        """Byte ranges (offset, length) where this image differs from `other`, merged across small gaps."""
        ranges: list[list[int]] = []
        for i, (x, y) in enumerate(zip(self.data, other.data)):
            if x != y:
                if ranges and i - (ranges[-1][0] + ranges[-1][1]) <= gap:
                    ranges[-1][1] = i - ranges[-1][0] + 1
                else:
                    ranges.append([i, 1])
        return [tuple(r) for r in ranges]


def _level(v: float) -> int:
    return min(range(len(RUMBLE_LEVELS)), key=lambda i: abs(RUMBLE_LEVELS[i] - v))


def blank(gamepad_mode: int = 3) -> Config:
    """A fresh image with factory values in every slot (for tests and offline editing)."""
    cfg = Config(bytes(CONFIG_SIZE))
    cfg._set_u16(OFF_MODE, gamepad_mode)
    for s in range(SLOTS):
        cfg.init_slot(s, f"Profile {s + 1}")
    return cfg
