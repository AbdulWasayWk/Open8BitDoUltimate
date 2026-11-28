"""Shared by the CLI and the GUI: connecting, backups, and writing changes safely."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, macros, protocol as p
from .config import Config, MACROS_PER_SLOT, MacroHeader
from .device import Device, DeviceError, Status

STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "open8bitdo"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "open8bitdo"
BACKUPS = STATE / "backups"


@dataclass
class Snapshot:
    """Everything read from the controller: the config image, the lighting mode and (optionally) the macros."""
    status: Status | None
    config: Config
    theme: int | None = None
    macros: dict[tuple[int, int], list[macros.Step]] = field(default_factory=dict)
    macros_loaded: bool = False

    def to_json(self) -> dict:
        st = self.status
        return {
            "app": "open8bitdo", "app_version": __version__, "format": 1,
            "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
            "device": None if st is None else {
                "pid": f"{st.device.pid:#06x}", "firmware": st.device.version_str,
                "controller_firmware": st.controller_version, "edition": st.edition,
                "gamepad_mode": st.gamepad_mode},
            "config": bytes(self.config).hex(),
            "theme": self.theme,
            "macros": {f"{s + 1}.{i + 1}": macros.to_text(v) for (s, i), v in self.macros.items()}
            if self.macros_loaded else None,
        }

    @classmethod
    def from_json(cls, d: dict) -> "Snapshot":
        if d.get("app") != "open8bitdo":
            raise ValueError("not an Open8BitDo backup")
        cfg = Config(bytes.fromhex(d["config"]))
        snap = cls(None, cfg, d.get("theme"))
        if d.get("macros") is not None:
            snap.macros_loaded = True
            for key, text in d["macros"].items():
                s, i = (int(x) - 1 for x in key.split("."))
                snap.macros[(s, i)] = macros.from_text(text)
        return snap


def save_backup(snap: Snapshot, path: Path | None = None) -> Path:
    if path is None:
        BACKUPS.mkdir(parents=True, exist_ok=True)
        path = BACKUPS / time.strftime("ultimate2-%Y%m%d-%H%M%S.json")
    Path(path).write_text(json.dumps(snap.to_json(), indent=1))
    return Path(path)


def load_backup(path: Path) -> Snapshot:
    return Snapshot.from_json(json.loads(Path(path).read_text()))


def connect() -> Device:
    if os.environ.get("OPEN8BITDO_SIMULATE"):
        from .device import Found
        from .simulator import SimulatedDevice
        sim = SimulatedDevice("wired", blank=os.environ.get("OPEN8BITDO_SIMULATE") == "blank")
        dev = Device(Found(b"simulated", p.PID_XINPUT, "", "simulated"), handle=sim)
    else:
        dev = Device.open_first()
    dev.identify()
    return dev


def read(dev: Device, with_macros: bool = False, progress=None) -> Snapshot:
    dev.begin()
    cfg = dev.read_config(progress)
    theme = dev.get_theme()
    snap = Snapshot(dev.status, cfg, theme)
    if with_macros:
        snap.macros = dev.read_all_macros(cfg)
        snap.macros_loaded = True
    return snap


_backed_up: set[str] = set()


def backup_once(snap: Snapshot) -> Path | None:
    """Keep a copy of what was on the controller before the first change this run."""
    key = bytes(snap.config).hex()
    if key in _backed_up:
        return None
    _backed_up.add(key)
    return save_backup(snap)


def apply(dev: Device, before: Snapshot, after: Config):
    """Write only what changed in the config image (the official app's partial writes + commit)."""
    backup_once(before)
    dev.write_config(after, before.config)
    before.config = after.copy()


def set_macro(dev: Device, snap: Snapshot, slot: int, index: int, trigger_bits: int, steps: list[macros.Step],
              name: str = "", cycles: int = 1, interval_ms: int = 0):
    """Store one macro: its steps in its own region, then its header in the config image."""
    backup_once(snap)
    cfg = snap.config.copy()
    ensure_slot(cfg, slot, snap.status.edition if snap.status else 0)
    mode = cfg.gamepad_mode
    if steps and trigger_bits:
        dev.write_macro(mode, slot, index, macros.pack_steps(steps))
        header = MacroHeader(name, mode, 0, len(steps), index * p.MACRO_REGION, trigger_bits, cycles, interval_ms)
    else:
        header = None
    cfg.set_macro(slot, index, header)
    dev.write_config(cfg, snap.config)
    snap.config = cfg
    if header:
        snap.macros[(slot, index)] = steps
    else:
        snap.macros.pop((slot, index), None)


def restore(dev: Device, current: Snapshot, backup: Snapshot):
    """Write a backup back: the config image (only what differs) and its macros."""
    backup_once(current)
    new = backup.config.copy()
    # keep the controller's own header fields (platform, active slot): a backup from another mode mustn't change them
    new.data[0x10:0x14] = current.config.data[0x10:0x14]
    if not backup.macros_loaded:
        # without the macros' steps, keep the controller's macro headers (they describe what's stored now)
        from .config import OFF_MACRO, MACRO_FUN_SIZE
        end = OFF_MACRO + 3 * MACRO_FUN_SIZE
        new.data[OFF_MACRO:end] = current.config.data[OFF_MACRO:end]
    else:
        for (s, i), steps in backup.macros.items():
            if steps:
                dev.write_macro(new.gamepad_mode, s, i, macros.pack_steps(steps))
    dev.write_config(new, current.config)
    current.config = new
    if backup.theme in (2, 3, 4, 5, 6):
        dev.set_theme(backup.theme)
        current.theme = backup.theme


def ensure_slot(cfg: Config, slot: int, edition: int = 0) -> bool:
    """A profile slot that was never created (all 0xFF on a new controller) is created with the official app's
    new-profile values before anything in it is changed. Returns True if it was created."""
    if cfg.slot_used(slot):
        return False
    cfg.init_slot(slot, f"Profile {slot + 1}", edition)
    return True


def with_empty_slots(cfg: Config, edition: int = 0) -> tuple[Config, set[int]]:
    """A copy where every unused slot shows the values it gets when created; and which slots those were."""
    out = cfg.copy()
    empty = {s for s in range(3) if not cfg.slot_used(s)}
    for s in empty:
        out.init_slot(s, f"Profile {s + 1}", edition)
    return out, empty


def slot_arg(text: str) -> int:
    n = int(text)
    if n not in (1, 2, 3):
        raise ValueError("profile is 1, 2 or 3")
    return n - 1


__all__ = ["Snapshot", "connect", "read", "apply", "save_backup", "load_backup", "backup_once", "restore",
           "set_macro", "slot_arg", "ensure_slot", "with_empty_slots", "DeviceError", "MACROS_PER_SLOT", "CONFIG_DIR", "STATE", "BACKUPS"]
