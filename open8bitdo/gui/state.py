"""GUI state: the controller connection (all device calls on one background thread), what was read from the
controller, and the edit buffer the pages change until "Save to controller"."""
from __future__ import annotations

import copy
import os
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QTimer, Signal

from .. import config as cfgmod, device, macros, protocol as p, session
from ..config import Config


class AppState(QObject):
    status_changed = Signal(object)      # device.Status or None
    loaded = Signal()                    # a fresh snapshot is in; pages refresh
    edited = Signal()                    # the edit buffer changed
    slot_changed = Signal(int)
    busy_changed = Signal(bool, str)
    progress = Signal(int)
    message = Signal(str)
    error = Signal(str)
    _done = Signal(object, object, object, object)

    def __init__(self):
        super().__init__()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="open8bitdo")
        self._done.connect(self._deliver)
        self.dev: device.Device | None = None
        self.status: device.Status | None = None
        self.snap: session.Snapshot | None = None
        self.edit: Config | None = None
        self.base: Config | None = None
        self.new_slots: set[int] = set()
        self.edit_macros: dict[tuple[int, int], list[macros.Step]] = {}
        self.slot = 0
        self.busy = 0
        self._seen: tuple | None = None
        self._watch = QTimer(self)
        self._watch.timeout.connect(self._poll)
        self._watch.start(2000)
        QTimer.singleShot(0, self._poll)

    # ---- background calls ----
    def run(self, fn: Callable, ok: Callable | None = None, err: Callable | None = None, busy: str = ""):
        """Run fn() on the device thread; ok(result) / err(message) come back on the UI thread."""
        if busy:
            self.busy += 1
            self.busy_changed.emit(True, busy)

        def job():
            try:
                return fn(), None
            except Exception as e:      # noqa: BLE001 - reported to the user
                traceback.print_exc()
                return None, e
        fut = self._pool.submit(job)
        fut.add_done_callback(lambda f: self._done.emit(f.result(), ok, err, busy))

    def _deliver(self, result, ok, err, busy):
        value, exc = result
        if busy:
            self.busy -= 1
            self.busy_changed.emit(self.busy > 0, "")
        if exc is None:
            if ok:
                ok(value)
            return
        if isinstance(exc, (OSError, device.DeviceError)) and self.dev is not None and not self._still_there():
            self._lost()
        msg = str(exc) or type(exc).__name__
        if err:
            err(msg)
        else:
            self.error.emit(msg)

    # ---- connection ----
    def _still_there(self) -> bool:
        return os.environ.get("OPEN8BITDO_SIMULATE") is not None or any(
            f.path == self.dev.found.path for f in device.find())

    def _poll(self):
        if self.busy:
            return

        def look():
            if os.environ.get("OPEN8BITDO_SIMULATE"):
                return (("sim",),)
            return tuple(sorted((f.path, f.pid) for f in device.find()))
        self.run(look, self._seen_devices)

    def _seen_devices(self, seen):
        if seen == self._seen:
            return
        self._seen = seen
        if self.dev is not None:
            self._lost()
        if seen:
            self.connect_device()

    def _lost(self):
        dev, self.dev = self.dev, None
        if dev is not None:
            self.run(dev.close)
        self.status = None
        self.snap = None
        self.edit = None
        self.edit_macros = {}
        self.status_changed.emit(None)
        self.loaded.emit()

    def connect_device(self):
        def go():
            dev = session.connect()
            st = dev.status
            snap = session.read(dev, with_macros=True, progress=self.progress.emit) if st.can_configure else None
            if snap:
                dev.end()
            return dev, snap
        self.run(go, self._connected, lambda m: self.error.emit(f"couldn't talk to the controller: {m}"),
                 busy="Reading the controller…")

    def _connected(self, result):
        dev, snap = result
        self.dev = dev
        self.status = dev.status
        self.snap = snap
        if snap:
            self.slot = snap.config.current_slot if snap.config.current_slot < 3 else 0
        self._reset_edit()
        self.status_changed.emit(self.status)
        self.loaded.emit()
        if self.status.can_configure:
            self.message.emit("Settings read from the controller")

    def reload(self):
        if self.dev is None:
            self.connect_device()
            return

        def go():
            snap = session.read(self.dev, with_macros=True, progress=self.progress.emit)
            self.dev.end()
            return snap
        self.run(go, self._reloaded, busy="Reading the controller…")

    def _reloaded(self, snap):
        self.snap = snap
        self._reset_edit()
        self.loaded.emit()

    def _reset_edit(self):
        if self.snap:
            # profiles that were never created show the values they'll get; they're only written if changed
            edition = self.status.edition if self.status else 0
            self.base, self.new_slots = session.with_empty_slots(self.snap.config, edition)
            self.edit = self.base.copy()
            self.edit_macros = copy.deepcopy(self.snap.macros)
        else:
            self.base, self.new_slots = None, set()
            self.edit = None
            self.edit_macros = {}

    def slot_is_new(self, slot: int) -> bool:
        return slot in self.new_slots

    def _to_write(self) -> Config:
        """The edit buffer, minus new profiles nobody touched (those stay uncreated on the controller)."""
        new = self.edit.copy()
        for s in self.new_slots:
            if new.slot_bytes(s) == self.base.slot_bytes(s) and not any(
                    self.edit_macros.get((s, i)) for i in range(4)):
                new.copy_slot_from(self.snap.config, s)
        return new

    # ---- editing ----
    @property
    def ready(self) -> bool:
        return self.edit is not None and self.dev is not None

    def set_slot(self, slot: int):
        if slot != self.slot:
            self.slot = slot
            self.slot_changed.emit(slot)

    def touch(self):
        self.edited.emit()

    def changed_macros(self) -> list[tuple[int, int]]:
        if not self.snap:
            return []
        keys = set(self.edit_macros) | set(self.snap.macros)
        out = []
        for k in sorted(keys):
            a = [s.pack() for s in self.edit_macros.get(k, [])]
            b = [s.pack() for s in self.snap.macros.get(k, [])]
            if a != b and self.edit_macros.get(k):
                out.append(k)
        return out

    def dirty(self) -> bool:
        if not self.ready or not self.snap:
            return False
        return bool(self.edit.changed_ranges(self.base)) or bool(self.changed_macros())

    def revert(self):
        self._reset_edit()
        self.loaded.emit()

    def save(self, done: Callable | None = None):
        if not self.dirty():
            return
        dev, snap = self.dev, self.snap
        new = self._to_write()
        new_macros = copy.deepcopy(self.edit_macros)
        todo = self.changed_macros()

        def go():
            session.backup_once(snap)
            dev.begin()
            for (s, i) in todo:
                dev.write_macro(new.gamepad_mode, s, i, macros.pack_steps(new_macros[(s, i)]))
            dev.write_config(new, snap.config)
            dev.end()
            return True

        def ok(_):
            snap.config = new.copy()
            snap.macros = copy.deepcopy({k: v for k, v in new_macros.items() if v})
            keep = self.edit
            self._reset_edit()            # new baseline (profiles just created are no longer "new")
            for s in range(3):            # keep unsaved-looking state of still-uncreated slots as edited
                if s in self.new_slots:
                    self.edit.copy_slot_from(keep, s)
            self.loaded.emit()
            self.edited.emit()
            self.message.emit("Saved to the controller")
            if done:
                done()
        self.run(go, ok, busy="Saving to the controller…")

    def delete_slot(self, slot: int):
        """Delete a profile on the controller right away (like the official app), then re-read."""
        dev, snap = self.dev, self.snap

        def go():
            session.backup_once(snap)
            new = snap.config.copy()
            new.clear_slot(slot)
            dev.begin()
            dev.write_config(new, snap.config)
            out = session.read(dev, with_macros=True)
            dev.end()
            return out

        def ok(new_snap):
            self.snap = new_snap
            self._reset_edit()
            self.loaded.emit()
            self.message.emit(f"Profile {slot + 1} deleted")
        self.run(go, ok, busy=f"Deleting profile {slot + 1}…")

    def set_theme(self, value: int):
        def go():
            self.dev.set_theme(value)
            return value

        def ok(v):
            if self.snap:
                self.snap.theme = v
            self.message.emit(f"Lighting: {cfgmod.THEMES.get(v, 'Off')}")
        self.run(go, ok, busy="Setting the lighting…")

    def off_theme(self) -> int:
        return cfgmod.edition_off_theme(self.status.edition if self.status else 0)

    def rumble(self, left: int, right: int):
        if self.dev:
            self.run(lambda: self.dev.rumble(left, right, 1000))

    def shutdown(self):
        self._watch.stop()
        dev = self.dev
        if dev is not None:
            self._pool.submit(dev.close)
        self._pool.shutdown(wait=True, cancel_futures=True)

    @property
    def gamepad_mode(self) -> int:
        return self.edit.gamepad_mode if self.edit else 3

    @property
    def mode_name(self) -> str:
        return p.GAMEPAD_MODES.get(self.gamepad_mode, str(self.gamepad_mode))
