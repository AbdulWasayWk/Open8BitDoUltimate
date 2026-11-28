"""Profiles & backups, and firmware updates."""
from __future__ import annotations

import copy
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout)

from .. import firmware, protocol as p, session
from .pages import Page
from .widgets import heading, hint


class ProfilesPage(Page):
    title = "Profiles & backup"
    icon = "profiles"

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Profiles"))
        self.lay.addWidget(hint("The controller stores three profiles; the Profile button on the controller switches "
                                "between them (and its built-in layout). The one it's using now is marked active. "
                                "Pick the one to edit at the top of the window."))
        box = QGroupBox()
        g = QGridLayout(box)
        self.names, self.marks, self.dels = [], [], []
        for s in range(3):
            g.addWidget(QLabel(f"Profile {s + 1}"), s, 0)
            e = QLineEdit()
            e.setMaxLength(32)
            e.setPlaceholderText("(no name)")
            e.editingFinished.connect(lambda sl=s: self._name(sl))
            g.addWidget(e, s, 1)
            mark = QLabel()
            g.addWidget(mark, s, 2)
            edit = QPushButton("Edit")
            edit.clicked.connect(lambda _c=False, sl=s: self.state.set_slot(sl))
            g.addWidget(edit, s, 3)
            cp = QPushButton("Copy to…")
            menu = QMenu(cp)
            for t in range(3):
                if t != s:
                    menu.addAction(f"Profile {t + 1}", lambda a=s, b=t: self._copy(a, b))
            cp.setMenu(menu)
            g.addWidget(cp, s, 4)
            rs = QPushButton("Factory reset")
            rs.clicked.connect(lambda _c=False, sl=s: self._reset(sl))
            g.addWidget(rs, s, 5)
            dl = QPushButton("Delete")
            dl.setToolTip("Remove this profile from the controller")
            dl.clicked.connect(lambda _c=False, sl=s: self._delete(sl))
            g.addWidget(dl, s, 6)
            self.dels.append(dl)
            self.names.append(e)
            self.marks.append(mark)
        self.lay.addWidget(box)

        self.lay.addSpacing(12)
        self.lay.addWidget(heading("Backups"))
        self.lay.addWidget(hint(f"Before the first change in each session, Open8BitDo saves what was on the "
                                f"controller to {session.BACKUPS}. You can also save and load backups yourself; "
                                f"loading one puts it in the editor, then Save to controller writes it."))
        row = QHBoxLayout()
        for label, fn in (("Save backup…", self._save), ("Load backup…", self._load),
                          ("Open backups folder", self._folder)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        self.lay.addLayout(row)

        self.lay.addSpacing(12)
        self.lay.addWidget(heading("Controller"))
        self.info = QLabel()
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.info.setWordWrap(True)
        self.lay.addWidget(self.info)
        self.lay.addStretch(1)
        state.status_changed.connect(lambda _s: self.refresh())

    def _name(self, s):
        if self._quiet or not self.cfg:
            return
        if self.names[s].text() != self.cfg.name(s):
            self.cfg.set_name(s, self.names[s].text())
            self.changed()

    def _copy(self, a, b):
        if not self.cfg:
            return
        if QMessageBox.question(self, "Copy profile", f"Replace profile {b + 1} with a copy of profile {a + 1}? "
                                f"(Nothing is written until you save.)") != QMessageBox.Yes:
            return
        self.cfg.copy_slot(a, b)
        for i in range(4):
            if (a, i) in self.state.edit_macros:
                self.state.edit_macros[(b, i)] = copy.deepcopy(self.state.edit_macros[(a, i)])
            else:
                self.state.edit_macros.pop((b, i), None)
        self.changed()
        self.state.loaded.emit()

    def _reset(self, s):
        if not self.cfg:
            return
        if QMessageBox.question(self, "Factory reset", f"Reset every setting of profile {s + 1} (buttons, sticks, "
                                f"lighting, macros…) to factory values? (Nothing is written until you save.)") \
                != QMessageBox.Yes:
            return
        self.cfg.reset_slot(s)
        for i in range(4):
            self.state.edit_macros.pop((s, i), None)
        self.changed()
        self.state.loaded.emit()

    def _delete(self, s):
        if not self.cfg or self.state.slot_is_new(s):
            return
        if self.state.dirty():
            QMessageBox.information(self, "Delete profile", "Save or revert your changes first.")
            return
        if QMessageBox.question(self, "Delete profile", f"Delete profile {s + 1} from the controller? Its settings and "
                                f"macros are removed now (a backup is kept).") != QMessageBox.Yes:
            return
        self.state.delete_slot(s)

    def _save(self):
        if not self.state.snap:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save backup", str(Path.home() / "ultimate2-backup.json"),
                                              "Open8BitDo backup (*.json)")
        if path:
            snap = session.Snapshot(self.state.status, self.state.snap.config, self.state.snap.theme,
                                    self.state.snap.macros, True)
            session.save_backup(snap, Path(path))
            self.state.message.emit(f"Saved {path} (what's on the controller, not unsaved edits)")

    def _load(self):
        if not self.cfg:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load backup", str(session.BACKUPS),
                                              "Open8BitDo backup (*.json)")
        if not path:
            return
        try:
            b = session.load_backup(Path(path))
        except (OSError, ValueError, KeyError) as e:
            QMessageBox.warning(self, "Load backup", f"Can't read that file: {e}")
            return
        new = b.config.copy()
        new.data[0x10:0x14] = self.cfg.data[0x10:0x14]       # keep platform + active profile
        if b.macros_loaded:
            self.state.edit_macros = copy.deepcopy(b.macros)
        else:
            from ..config import OFF_MACRO, MACRO_FUN_SIZE
            end = OFF_MACRO + 3 * MACRO_FUN_SIZE
            new.data[OFF_MACRO:end] = self.cfg.data[OFF_MACRO:end]
        self.state.edit = new
        self.changed()
        self.state.loaded.emit()
        self.state.message.emit("Backup loaded into the editor: press Save to controller to write it")

    def _folder(self):
        session.BACKUPS.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(session.BACKUPS)])

    def refresh(self):
        st = self.state.status
        self.info.setText(st.describe() if st else "Not connected")
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        for s in range(3):
            self.names[s].setText(cfg.name(s))
            self.dels[s].setEnabled(not self.state.slot_is_new(s))
            if self.state.slot_is_new(s):
                self.marks[s].setText("new: created on the controller when you save a change to it")
            else:
                self.marks[s].setText("● active" if cfg.current_slot == s else "")
        self._quiet = False


class FirmwarePage(Page):
    title = "Firmware"
    icon = "firmware"

    def __init__(self, state):
        super().__init__(state)
        self.releases: dict[int, list[firmware.Release]] = {}
        self.lay.addWidget(heading("Firmware"))
        self.lay.addWidget(hint("Updates come from 8BitDo's own server (the same files the official app installs). "
                                "Only the firmware list and file are downloaded; nothing about you is sent."))
        self.boxes = {}
        for pid, title in ((p.PID_CONTROLLER, "Controller"), (p.PID_RECEIVER, "2.4 GHz receiver")):
            box = QGroupBox(title)
            f = QFormLayout(box)
            cur = QLabel("—")
            latest = QLabel("—")
            notes = QTextBrowser()
            notes.setMaximumHeight(90)
            notes.setOpenExternalLinks(False)
            row = QHBoxLayout()
            upd = QPushButton("Update")
            upd.clicked.connect(lambda _c=False, t=pid: self._update(t))
            local = QPushButton("Install from file…")
            local.clicked.connect(lambda _c=False, t=pid: self._from_file(t))
            row.addWidget(upd)
            row.addWidget(local)
            row.addStretch(1)
            f.addRow("Installed", cur)
            f.addRow("Latest", latest)
            f.addRow("What's new", notes)
            f.addRow(row)
            self.boxes[pid] = (box, cur, latest, notes, upd, local)
            self.lay.addWidget(box)
        row = QHBoxLayout()
        self.check = QPushButton("Check for updates")
        self.check.clicked.connect(self._check)
        self.beta = QPushButton("Include beta versions")
        self.beta.setCheckable(True)
        self.beta.toggled.connect(lambda _b: self._check())
        row.addWidget(self.check)
        row.addWidget(self.beta)
        row.addStretch(1)
        self.lay.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        self.stage = QLabel()
        self.lay.addWidget(self.bar)
        self.lay.addWidget(self.stage)
        self.lay.addWidget(hint("While updating: keep the controller charged or plugged in, keep it close to the "
                                "receiver, and don't unplug anything. The new firmware is written to a spare area "
                                "and only switched on at the very end, so an interrupted update leaves the old "
                                "firmware working; just run it again."))
        self.lay.addStretch(1)
        state.status_changed.connect(lambda _s: self.refresh())
        self._checked = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._checked:        # like the official app: look for updates when the page opens
            self._checked = True
            self._check()

    def _check(self):
        beta = self.beta.isChecked()

        def go():
            return {pid: firmware.releases(pid, beta) for pid in (p.PID_CONTROLLER, p.PID_RECEIVER)}

        def ok(rel):
            self.releases = rel
            self.refresh()
        self.state.run(go, ok, lambda m: self.state.error.emit(f"Couldn't reach 8BitDo's server: {m}"),
                       busy="Checking for updates…")

    def _available(self, pid) -> bool:
        st = self.state.status
        if st is None:
            return False
        if pid == p.PID_RECEIVER:
            return st.device.is_receiver
        return st.controller_linked

    def refresh(self):
        st = self.state.status
        self.body.setEnabled(True)
        for pid, (box, cur, latest, notes, upd, local) in self.boxes.items():
            v = self.state.dev.current_version(pid) if (self.state.dev and st) else None
            if not self._available(pid):
                cur.setText("not connected" if pid == p.PID_RECEIVER or st is None else
                            "controller not reachable (turn it on)")
            else:
                cur.setText("?" if v is None else f"{v // 100}.{v % 100:02d}"
                            + (" (via the receiver)" if pid == p.PID_CONTROLLER and st.wireless else ""))
            rels = self.releases.get(pid)
            if rels:
                r = rels[0]
                latest.setText(f"{r.version}  ({r.date}){'  beta' if r.beta else ''}")
                notes.setPlainText(r.notes)
                newer = v is None or firmware.version_key(r.version) > (v // 100, v % 100)
                upd.setText(f"Update to {r.version}" if newer else f"Reinstall {r.version}")
            else:
                latest.setText("press “Check for updates”")
                notes.clear()
                upd.setText("Update")
            upd.setEnabled(bool(rels) and self._available(pid) and not self.state.busy)
            local.setEnabled(self._available(pid) and not self.state.busy)

    def _from_file(self, pid):
        path, _ = QFileDialog.getOpenFileName(self, "Firmware file", str(Path.home() / "Downloads"),
                                              "8BitDo firmware (*.dat);;All files (*)")
        if not path:
            return
        try:
            fw = firmware.parse(Path(path).read_bytes())
        except (OSError, firmware.FirmwareError) as e:
            QMessageBox.warning(self, "Firmware", str(e))
            return
        if fw.pid != pid:
            QMessageBox.warning(self, "Firmware", f"That is {fw.target} firmware, not "
                                f"{firmware.TARGET_NAMES[pid]} firmware.")
            return
        self._run_update(pid, fw=fw)

    def _update(self, pid):
        rels = self.releases.get(pid)
        if rels:
            self._run_update(pid, rel=rels[0])

    def _run_update(self, pid, rel=None, fw=None):
        name = firmware.TARGET_NAMES[pid]
        version = rel.version if rel else fw.version_str
        st = self.state.status
        how = " through the receiver" if pid == p.PID_CONTROLLER and st and st.wireless else ""
        msg = (f"Install {name} firmware {version}{how}?\n\nKeep the controller charged (or plugged in) and close "
               f"to the receiver, and don't unplug anything until it's done. It takes about "
               f"{'a minute' if pid == p.PID_RECEIVER else 'one to three minutes'}.")
        if self.state.dirty():
            msg += "\n\nYou have unsaved setting changes; save them first if you want to keep them."
        if QMessageBox.question(self, "Firmware update", msg) != QMessageBox.Yes:
            return
        dev = self.state.dev
        self.bar.setVisible(True)
        self.bar.setValue(0)
        prog = self.state.progress

        def go():
            f = fw or firmware.download(rel)
            if f.pid != pid:
                raise firmware.FirmwareError(f"downloaded file is {f.target} firmware")
            up = dev.updater(pid)

            def report(pr):
                order = {"check": 0, "write": 0, "verify": 80, "finish": 95, "done": 100}
                span = {"write": 0.8, "verify": 0.15}.get(pr.stage, 0)
                prog.emit(int(order.get(pr.stage, 0) + pr.percent * span))
            up.update(f, report)
            return f

        def ok(f):
            self.bar.setValue(100)
            self.stage.setText(f"{name.capitalize()} firmware {f.version_str} installed. The device restarts and "
                               f"reconnects by itself.")
            QMessageBox.information(self, "Firmware update", f"Done: {name} firmware {f.version_str} is installed.\n\n"
                                    "The device restarts now. If it doesn't come back within a few seconds, turn the "
                                    "controller off and on (or replug the receiver).")

        def err(m):
            self.bar.setVisible(False)
            self.stage.setText(f"Update failed: {m}")
            QMessageBox.warning(self, "Firmware update", f"The update didn't finish: {m}\n\nThe old firmware is still "
                                "active. Check the battery and the connection and try again.")
        try:
            prog.disconnect(self.bar.setValue)
        except (RuntimeError, TypeError):
            pass
        prog.connect(self.bar.setValue)
        self.stage.setText("Updating… don't unplug anything")
        self.state.run(go, ok, err, busy=f"Updating the {name} firmware…")
