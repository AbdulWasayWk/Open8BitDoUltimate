"""Ultimate 2 buttons: the physical buttons, what each can be remapped to, and the two bit layouts the firmware uses.

The config image has a 22-entry table per profile, one u32 per physical button (index = MAP_KEY_E in the official
app), holding a bitmask of the outputs that button produces (`MAP_BITS`). Macros, their trigger buttons and the gyro
activation button use `MACRO_BITS`, which has the same values for every button the two have in common.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Button:
    key: str           # short id used by the CLI and saved files
    label: str         # shown in the UI
    index: int         # position in the 22-entry mapping table


# Physical buttons, in mapping-table order (official MAP_KEY_E, then the four extra buttons).
BUTTONS = [
    Button("a", "A", 0), Button("b", "B", 1), Button("x", "X", 2), Button("y", "Y", 3),
    Button("lb", "LB", 4), Button("rb", "RB", 5), Button("lt", "LT", 6), Button("rt", "RT", 7),
    Button("l3", "L3 (left stick press)", 8), Button("r3", "R3 (right stick press)", 9),
    Button("view", "View", 10), Button("menu", "Menu", 11), Button("star", "★ Star", 12),
    Button("home", "Home", 13),
    Button("up", "D-pad up", 14), Button("down", "D-pad down", 15), Button("left", "D-pad left", 16),
    Button("right", "D-pad right", 17),
    Button("pr", "PR (right back paddle)", 18), Button("pl", "PL (left back paddle)", 19),
    Button("l4", "L4", 20), Button("r4", "R4", 21),
]
BY_KEY = {b.key: b for b in BUTTONS}
BY_INDEX = {b.index: b for b in BUTTONS}
EXTRA_BUTTONS = ("pr", "pl", "l4", "r4")   # unassigned (0) by default

# Output bits in the mapping table (official BasicAdvanceUIData KEY_*_MAP / DIR_*_MAP). RT and Home are set at run
# time by AutoR2AndHome: changeKey() (RT 0x8000, Home 0x20000) for every pad except the old SN30 Pro+ firmware
# (originalKey(): RT 0x20000, Home 0x8000). Verified on the Ultimate 2: RT = 0x20000 makes RT press Guide.
MAP_BITS = {
    "a": 0x2000, "b": 0x1000, "x": 0x10, "y": 0x20,
    "lb": 0x400, "rb": 0x800, "lt": 0x4000, "rt": 0x8000,
    "l3": 0x2, "r3": 0x4, "view": 0x8, "menu": 0x1,
    "home": 0x20000, "star": 0x10000,                     # star = "menu/share": the button's own function (turbo)
    "up": 0x200, "down": 0x100, "left": 0x80, "right": 0x40,
    "screenshot": 0x400000, "turbo": 0x800000, "auto_turbo": 0x1000000,
    "pr": 0x2000000, "pl": 0x4000000, "l4": 0x200000, "r4": 0x40000000,
}
MAP_NONE = 0   # disabled / unassigned

# What the official app offers as targets (MappingSettingController.settingMappings for the Ultimate 2): the
# standard buttons and "disabled"; the ☆ button can also be set to turbo or auto-turbo.
TARGETS = ["a", "b", "x", "y", "lb", "lt", "l3", "rb", "rt", "r3", "view", "menu", "home",
           "up", "down", "left", "right", "none"]
STAR_TARGETS = TARGETS + ["turbo", "auto_turbo"]
TARGET_LABELS = {
    "a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT",
    "l3": "L3", "r3": "R3", "view": "View / −", "menu": "Menu / +", "home": "Home",
    "up": "D-pad up", "down": "D-pad down", "left": "D-pad left", "right": "D-pad right",
    "none": "Disabled", "turbo": "Turbo (☆ default)", "auto_turbo": "Auto turbo", "star": "☆ Star",
    "screenshot": "Screenshot", "pr": "PR", "pl": "PL", "l4": "L4", "r4": "R4",
}
# The buttons the official app lets you remap on the Ultimate 2 (CustomizePosition.getUltimate2): everything but Home
# and ★ Star (the Profile and square buttons aren't in the mapping table at all).
REMAPPABLE = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "view", "menu", "up", "down", "left", "right",
              "pr", "pl", "l4", "r4"]

# The ☆ button's "turbo" choice is stored as the menu/share bit (its factory function); AUTO_TURBO has its own bit.
TARGET_BITS = dict(MAP_BITS, none=MAP_NONE, turbo=MAP_BITS["star"])


def default_mapping(gamepad_mode: int) -> list[int]:
    """Factory layout of a new profile (official Ultimate2_4Advance2UI.getKeys): each button keeps its own function;
    in Switch mode A/B and X/Y trade places (Nintendo positions) and ☆ is the screenshot button."""
    keys = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "view", "menu", "star", "home",
            "up", "down", "left", "right"]
    if gamepad_mode == 0:
        keys[0:4] = ["b", "a", "y", "x"]
    table = [MAP_BITS[k] for k in keys] + [MAP_NONE] * 4
    if gamepad_mode == 0:
        table[12] = MAP_BITS["screenshot"]
    return table


def target_of(bits: int, button: str | None = None) -> str:
    """Name for a mapping value (the reverse of TARGET_BITS); 'custom:0x…' if it isn't a single known output."""
    if bits == MAP_NONE:
        return "none"
    if button == "star" and bits == MAP_BITS["star"]:
        return "turbo"
    for k, v in MAP_BITS.items():
        if v == bits:
            return k
    return f"custom:{bits:#x}"


def bits_of(target: str) -> int:
    if target.startswith("custom:"):
        return int(target.split(":", 1)[1], 0)
    try:
        return TARGET_BITS[target]
    except KeyError:
        raise ValueError(f"unknown target {target!r} (one of: {', '.join(STAR_TARGETS)})") from None


# Macro / gyro bit layout (official BasicAdvanceUIData.getKey, MacroStep).
MACRO_BITS = {
    "a": 0x2000, "b": 0x1000, "x": 0x10, "y": 0x20,
    "lb": 0x400, "rb": 0x800, "lt": 0x4000, "rt": 0x8000,
    "l3": 0x2, "r3": 0x4, "view": 0x8, "menu": 0x1,
    "up": 0x200, "down": 0x100, "left": 0x80, "right": 0x40,
    "pr": 0x2000000, "pl": 0x4000000, "l4": 0x200000, "r4": 0x40000000,
    "star": 0x10000, "home": 0x20000,
}
# Buttons a macro can be put on (official MacroStep.hasTypeKeys; P5 doesn't exist on this controller).
MACRO_TRIGGERS = ["a", "b", "x", "y", "up", "down", "left", "right", "pr", "pl", "l4", "r4", "lb", "lt", "l3",
                  "rb", "rt", "r3", "view", "menu", "star"]
# Buttons that can switch the gyro on (official AxisView.getKeyMapString).
GYRO_KEYS = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "l4", "r4", "pr", "pl",
             "up", "down", "left", "right"]


def macro_key_of(bits: int) -> str | None:
    for k, v in MACRO_BITS.items():
        if v == bits:
            return k
    return None
