"""Macro steps: the 10-byte records stored in each macro's 4 KiB region, and a compact text form.

    step = ms:u16  keys:u16  triggers:u16  left_stick:u16  right_stick:u16

`keys` uses the macro bit layout (official MacroStep.getKey). The official app puts LT/RT into `keys` for the
Ultimate 2 (its X-input analog-trigger branch checks another controller's settings and never runs), so we do too;
an analog `triggers` value read from the controller is kept. Sticks are x | y << 8 with 0x00 / 0x7F / 0xFF per axis.

Text form, one step per line or separated by ';':   a+lb 120   ·   ls-up+rt 200   ·   - 50 (a pause)
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

STEP_SIZE = 10
MAX_STEPS = 200          # official S_Macro.max_step
CENTER = 0x7F7F

STEP_KEYS = {
    "a": 0x2000, "b": 0x1000, "x": 0x10, "y": 0x20,
    "lb": 0x400, "rb": 0x800, "lt": 0x4000, "rt": 0x8000,
    "l3": 0x2, "r3": 0x4, "view": 0x8, "menu": 0x1,
    "up": 0x200, "down": 0x100, "left": 0x80, "right": 0x40,
}
KEY_ORDER = ["a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "view", "menu", "up", "down", "left", "right"]
KEY_LABELS = {"a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT", "l3": "L3",
              "r3": "R3", "view": "View", "menu": "Menu", "up": "↑", "down": "↓", "left": "←", "right": "→"}

# stick positions the official editor offers (8 directions); center = not moved
DIRECTIONS = {
    "up": 0x007F, "down": 0xFF7F, "left": 0x7F00, "right": 0x7FFF,
    "upleft": 0x0000, "upright": 0x00FF, "downleft": 0xFF00, "downright": 0xFFFF,
}
DIR_BY_VALUE = {v: k for k, v in DIRECTIONS.items()}
DIR_LABELS = {"up": "↑", "down": "↓", "left": "←", "right": "→", "upleft": "↖", "upright": "↗",
              "downleft": "↙", "downright": "↘"}


@dataclass
class Step:
    ms: int = 100
    keys: set[str] = field(default_factory=set)
    left: str | None = None        # stick direction name, None = centre
    right: str | None = None
    triggers: int = 0              # raw analog trigger value (kept as read)
    raw_left: int | None = None    # stick value that isn't one of the 8 directions (kept as read)
    raw_right: int | None = None

    def pack(self) -> bytes:
        keys = 0
        for k in self.keys:
            keys |= STEP_KEYS[k]
        left = self.raw_left if self.raw_left is not None else DIRECTIONS.get(self.left, CENTER)
        right = self.raw_right if self.raw_right is not None else DIRECTIONS.get(self.right, CENTER)
        return struct.pack("<HHHHH", max(0, min(self.ms, 0xFFFF)), keys, self.triggers, left, right)

    @classmethod
    def unpack(cls, b: bytes) -> "Step":
        ms, keys, trig, left, right = struct.unpack("<HHHHH", b[:STEP_SIZE])
        names = {k for k, bit in STEP_KEYS.items() if keys & bit}
        step = cls(ms, names, triggers=trig)
        for side, v in (("left", left), ("right", right)):
            if v == CENTER:
                continue
            if v in DIR_BY_VALUE:
                setattr(step, side, DIR_BY_VALUE[v])
            else:
                setattr(step, "raw_" + side, v)
        return step

    def describe(self) -> str:
        parts = [KEY_LABELS[k] for k in KEY_ORDER if k in self.keys]
        if self.left or self.raw_left is not None:
            parts.append("LS" + DIR_LABELS.get(self.left, "?"))
        if self.right or self.raw_right is not None:
            parts.append("RS" + DIR_LABELS.get(self.right, "?"))
        return (" + ".join(parts) or "(nothing)") + f"  {self.ms} ms"


def pack_steps(steps: list[Step]) -> bytes:
    if len(steps) > MAX_STEPS:
        raise ValueError(f"a macro has at most {MAX_STEPS} steps")
    return b"".join(s.pack() for s in steps)


def unpack_steps(data: bytes, count: int) -> list[Step]:
    count = min(count, len(data) // STEP_SIZE)
    return [Step.unpack(data[i * STEP_SIZE:(i + 1) * STEP_SIZE]) for i in range(count)]


def padded(data: bytes, unit: int = 32) -> bytes:
    """The official writer sends whole 32-byte chunks; the tail is zero-filled here."""
    n = len(data)
    size = n if n % unit == 0 else (n // unit + 1) * unit
    return data + bytes(size - n)


def to_text(steps: list[Step]) -> str:
    lines = []
    for s in steps:
        parts = [k for k in KEY_ORDER if k in s.keys]
        if s.left:
            parts.append("ls-" + s.left)
        if s.right:
            parts.append("rs-" + s.right)
        lines.append(f"{'+'.join(parts) or '-'} {s.ms}")
    return "\n".join(lines)


def from_text(text: str) -> list[Step]:
    steps = []
    for chunk in text.replace(";", "\n").splitlines():
        chunk = chunk.split("#", 1)[0].strip()
        if not chunk:
            continue
        toks = chunk.split()
        if len(toks) == 1:
            toks.append("100")
        if len(toks) != 2:
            raise ValueError(f"bad macro step {chunk!r} (use: buttons ms, e.g. a+lb 120)")
        names, ms = toks[0].lower(), toks[1].lower().removesuffix("ms")
        try:
            step = Step(int(ms))
        except ValueError:
            raise ValueError(f"bad duration in {chunk!r}") from None
        if not 0 <= step.ms <= 0xFFFF:
            raise ValueError(f"step duration must be 0..65535 ms ({chunk!r})")
        if names not in ("-", "none", "wait"):
            for n in names.split("+"):
                if n.startswith(("ls-", "rs-")):
                    d = n[3:]
                    if d not in DIRECTIONS:
                        raise ValueError(f"unknown stick direction {n!r} (one of {', '.join(DIRECTIONS)})")
                    setattr(step, "left" if n.startswith("ls") else "right", d)
                elif n in STEP_KEYS:
                    step.keys.add(n)
                else:
                    raise ValueError(f"unknown button {n!r} (buttons: {', '.join(KEY_ORDER)}; sticks: ls-up …)")
        steps.append(step)
    if len(steps) > MAX_STEPS:
        raise ValueError(f"a macro has at most {MAX_STEPS} steps")
    return steps
