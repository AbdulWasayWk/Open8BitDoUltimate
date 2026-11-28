"""Open8BitDo main window."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import __version__
from .device_pages import FirmwarePage, ProfilesPage
from .lighting_page import LightingPage
from .macros_page import MacrosPage
from .pages import ButtonsPage, MotionPage, SticksPage, VibrationPage
from .state import AppState
from .widgets import heading, hint

ICON = Path(__file__).with_name("open8bitdo.svg")
NAV_ICONS = {"buttons": "input-gaming", "sticks": "transform-move", "vibration": "audio-volume-high",
             "lighting": "color-management", "motion": "transform-rotate", "macros": "media-record",
             "profiles": "document-save", "firmware": "system-software-update"}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Open8BitDo")
        self.setWindowIcon(QIcon(str(ICON)))
        self.resize(1240, 820)
        self.state = AppState()
        st = self.state

        # top bar: what's connected, which profile, save / revert
        top = QFrame()
        top.setFrameShape(QFrame.StyledPanel)
        tl = QHBoxLayout(top)
        self.device = QLabel("Looking for the controller…")
        self.device.setWordWrap(True)
        tl.addWidget(self.device, 1)
        tl.addWidget(QLabel("Editing"))
        self.profile = QComboBox()
        self.profile.setMinimumWidth(190)
        self.profile.currentIndexChanged.connect(self._profile_picked)
        tl.addWidget(self.profile)
        self.reload = QPushButton("Reload")
        self.reload.setToolTip("Read everything from the controller again (unsaved changes are dropped)")
        self.reload.clicked.connect(self._reload)
        self.revert = QPushButton("Revert")
        self.revert.clicked.connect(st.revert)
        self.save = QPushButton("Save to controller")
        self.save.setDefault(True)
        self.save.clicked.connect(lambda: st.save())
        for b in (self.reload, self.revert, self.save):
            tl.addWidget(b)
        QShortcut(QKeySequence.Save, self, activated=lambda: st.save())

        # message when there's nothing to configure
        self.banner = QFrame()
        bl = QVBoxLayout(self.banner)
        self.banner_title = heading("No controller found", 13)
        self.banner_text = hint("")
        bl.addWidget(self.banner_title)
        bl.addWidget(self.banner_text)

        self.pages = [ButtonsPage(st), SticksPage(st), VibrationPage(st), LightingPage(st), MotionPage(st),
                      MacrosPage(st), ProfilesPage(st), FirmwarePage(st)]
        self.nav = QListWidget()
        self.nav.setIconSize(QSize(22, 22))
        self.nav.setFixedWidth(210)
        self.nav.setSpacing(2)
        f = self.nav.font()
        f.setPointSizeF(f.pointSizeF() * 1.1)
        self.nav.setFont(f)
        self.nav.setStyleSheet(
            "QListWidget { padding: 6px; border-radius: 8px; outline: 0; }"
            "QListWidget::item { padding: 9px 8px; border-radius: 6px; color: palette(text); }"
            "QListWidget::item:hover { background: palette(midlight); }"
            "QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }")
        self.stack = QStackedWidget()
        for page in self.pages:
            item = QListWidgetItem(QIcon.fromTheme(NAV_ICONS.get(page.icon, "")), page.title)
            self.nav.addItem(item)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.addWidget(top)
        cl.addWidget(self.banner)
        row = QHBoxLayout()
        row.addWidget(self.nav)
        row.addWidget(self.stack, 1)
        cl.addLayout(row, 1)
        self.setCentralWidget(central)

        self.busy_bar = QProgressBar()
        self.busy_bar.setMaximumWidth(220)
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setVisible(False)
        self.statusBar().addPermanentWidget(self.busy_bar)
        self.statusBar().addPermanentWidget(QLabel(f"Open8BitDo {__version__}"))

        st.status_changed.connect(self._status)
        st.loaded.connect(self._loaded)
        st.edited.connect(self._edited)
        st.slot_changed.connect(lambda s: self._fill_profiles())
        st.busy_changed.connect(self._busy)
        st.progress.connect(self._progress)
        st.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        st.error.connect(self._error)
        self._status(None)
        self._edited()

    # ---- state updates ----
    def _status(self, status):
        if status is None:
            self.device.setText("<b>No controller</b>")
            self.banner_title.setText("No controller found")
            self.banner_text.setText("Plug the controller in with its USB cable, or plug in the 2.4 GHz receiver and "
                                     "turn the controller on. (If it's plugged in and still not found, the device "
                                     "access rule may be missing: see the README.)")
            self.banner.setVisible(True)
        else:
            self.device.setText(f"<b>{status.describe()}</b>")
            if not status.can_configure:
                self.banner_title.setText("Receiver found, but no controller")
                self.banner_text.setText("Turn the controller on (it links to the receiver by itself) to change its "
                                         "settings. You can update the receiver's firmware now.")
                self.banner.setVisible(True)
            elif self.state.snap and self.state.snap.config.current_slot >= 3:
                self.banner_title.setText("The controller isn't using a profile right now")
                self.banner_text.setText("It's on its built-in default layout. Your changes go into the profile you "
                                         "pick above; press the Profile button on the controller to switch to it. "
                                         "New profiles start from 8BitDo's defaults.")
                self.banner.setVisible(True)
            else:
                self.banner.setVisible(False)
        self._fill_profiles()
        self._edited()

    def _loaded(self):
        self._status(self.state.status)

    def _fill_profiles(self):
        cfg = self.state.edit
        self.profile.blockSignals(True)
        self.profile.clear()
        if cfg:
            for s in range(3):
                name = cfg.name(s)
                if self.state.slot_is_new(s):
                    text = f"Profile {s + 1}  (new)"
                else:
                    text = f"Profile {s + 1}" + (f": {name}" if name else "") + \
                           ("  (active)" if cfg.current_slot == s else "")
                self.profile.addItem(text, s)
            self.profile.setCurrentIndex(self.state.slot)
        self.profile.setEnabled(cfg is not None)
        self.profile.blockSignals(False)

    def _profile_picked(self, i):
        if i >= 0:
            self.state.set_slot(i)

    def _edited(self):
        dirty = self.state.dirty()
        ready = self.state.ready and not self.state.busy
        self.save.setEnabled(dirty and ready)
        self.revert.setEnabled(dirty and ready)
        self.reload.setEnabled(not self.state.busy and self.state.status is not None)
        self.setWindowTitle("Open8BitDo" + (" •" if dirty else ""))
        self.save.setText("Save to controller •" if dirty else "Save to controller")

    def _busy(self, busy, text):
        self.busy_bar.setVisible(busy)
        if busy:
            self.busy_bar.setRange(0, 0)
            if text:
                self.statusBar().showMessage(text)
        else:
            self.statusBar().clearMessage()
        self._edited()
        for page in self.pages:
            if isinstance(page, FirmwarePage):
                page.refresh()

    def _progress(self, pct):
        self.busy_bar.setRange(0, 100)
        self.busy_bar.setValue(pct)

    def _error(self, msg):
        self.statusBar().showMessage("Error: " + msg, 10000)
        QMessageBox.warning(self, "Open8BitDo", msg)

    def _reload(self):
        if self.state.dirty() and QMessageBox.question(
                self, "Reload", "Drop your unsaved changes and read the controller again?") != QMessageBox.Yes:
            return
        self.state.reload()

    def closeEvent(self, e):
        if self.state.busy:
            QMessageBox.information(self, "Open8BitDo", "Please wait until the controller is done.")
            e.ignore()
            return
        if self.state.dirty():
            r = QMessageBox.question(self, "Unsaved changes", "Save your changes to the controller before closing?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                e.ignore()
                return
            if r == QMessageBox.Save:
                e.ignore()
                self.state.save(done=self.close)
                return
        self.state.shutdown()
        e.accept()


def main(argv=None) -> int:
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("open8bitdo")
    app.setApplicationDisplayName("Open8BitDo")
    app.setDesktopFileName("open8bitdo")
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
