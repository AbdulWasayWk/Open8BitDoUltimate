"""Macros: up to four per profile, each run by one button."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QTableWidget, QToolButton, QVBoxLayout, QWidget)

from .. import buttons, config as cfgmod, macros
from ..config import MacroHeader
from .pages import Page
from .widgets import heading, hint

LOOP_SINGLE, LOOP_REPEAT, LOOP_MULTI = 0, 1, 2
REPEAT_FOREVER = 0xFFFFFFFF      # the official app stores -1 for "Repeated"


class KeysButton(QToolButton):
    """A menu of checkable buttons for one step."""

    def __init__(self, keys: set[str], on_change):
        super().__init__()
        self.setPopupMode(QToolButton.InstantPopup)
        self.menu_ = QMenu(self)
        self.actions_ = {}
        for k in macros.KEY_ORDER:
            a = self.menu_.addAction(macros.KEY_LABELS[k] + ("" if len(macros.KEY_LABELS[k]) > 1 else ""))
            a.setCheckable(True)
            a.setChecked(k in keys)
            a.toggled.connect(lambda _c: (self._label(), on_change()))
            self.actions_[k] = a
        self.setMenu(self.menu_)
        self._label()

    def keys(self) -> set[str]:
        return {k for k, a in self.actions_.items() if a.isChecked()}

    def _label(self):
        ks = self.keys()
        self.setText(" + ".join(macros.KEY_LABELS[k] for k in macros.KEY_ORDER if k in ks) or "(none)")


class MacrosPage(Page):
    title = "Macros"
    icon = "macros"

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Macros"))
        self.lay.addWidget(hint("Each profile has four macros. A macro plays a sequence of button presses and stick "
                                "moves when you press its button (the button's normal function is replaced). "
                                "Macros are saved to the controller with <b>Save to controller</b>."))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(260)
        self.list.currentRowChanged.connect(lambda _r: self._show())
        row.addWidget(self.list)
        right = QVBoxLayout()
        head = QGroupBox("Macro")
        f = QFormLayout(head)
        self.trigger = QComboBox()
        self.trigger.addItem("Not used", None)
        for k in buttons.MACRO_TRIGGERS:
            self.trigger.addItem(buttons.BY_KEY[k].label, k)
        self.trigger.currentIndexChanged.connect(lambda _i: self._header())
        f.addRow("Button", self.trigger)
        self.name = QLineEdit()
        self.name.setMaxLength(32)
        self.name.editingFinished.connect(self._header)
        f.addRow("Name", self.name)
        loop = QHBoxLayout()
        self.loop = QComboBox()
        self.loop.addItem("Single (play once)", LOOP_SINGLE)
        self.loop.addItem("Repeated (while held)", LOOP_REPEAT)
        self.loop.addItem("Multiple times", LOOP_MULTI)
        self.loop.currentIndexChanged.connect(lambda _i: self._header())
        self.times = QSpinBox()
        self.times.setRange(1, 99)
        self.times.setSuffix(" ×")
        self.times.valueChanged.connect(lambda _v: self._header())
        self.interval = QSpinBox()
        self.interval.setRange(0, 60000)
        self.interval.setSuffix(" ms between runs")
        self.interval.valueChanged.connect(lambda _v: self._header())
        loop.addWidget(self.loop)
        loop.addWidget(self.times)
        loop.addWidget(self.interval)
        loop.addStretch(1)
        lw = QWidget()
        lw.setLayout(loop)
        f.addRow("Play", lw)
        right.addWidget(head)

        steps = QGroupBox("Steps")
        sv = QVBoxLayout(steps)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Buttons held", "Left stick", "Right stick", "Duration"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(34)
        sv.addWidget(self.table, 1)
        bar = QHBoxLayout()
        for label, fn in (("Add step", self._add), ("Remove", self._remove), ("Move up", lambda: self._move(-1)),
                          ("Move down", lambda: self._move(1)), ("Edit as text…", self._as_text)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        self.uniform = QSpinBox()
        self.uniform.setRange(0, 60000)
        self.uniform.setValue(100)
        self.uniform.setSuffix(" ms")
        ub = QPushButton("Set all durations")
        ub.clicked.connect(self._uniform)
        bar.addWidget(self.uniform)
        bar.addWidget(ub)
        sv.addLayout(bar)
        self.count = hint("")
        sv.addWidget(self.count)
        right.addWidget(steps, 1)
        row.addLayout(right, 1)
        self.lay.addLayout(row, 1)

    # ---- data ----
    def _index(self) -> int:
        return max(0, self.list.currentRow())

    def _steps(self) -> list[macros.Step]:
        return self.state.edit_macros.get((self.slot, self._index()), [])

    def _store_steps(self, steps):
        key = (self.slot, self._index())
        self.state.edit_macros[key] = steps
        self._header()

    def _header(self):
        if self._quiet or not self.cfg:
            return
        i = self._index()
        trig = self.trigger.currentData()
        steps = self._steps()
        loop = self.loop.currentData()
        self.times.setEnabled(loop == LOOP_MULTI)
        self.interval.setEnabled(loop != LOOP_SINGLE)
        if trig is None or not steps:
            # official: a macro without a button or without steps isn't stored
            self.cfg.set_macro(self.slot, i, None)
        else:
            cycles = {LOOP_SINGLE: 1, LOOP_REPEAT: REPEAT_FOREVER, LOOP_MULTI: self.times.value()}[loop]
            interval = 0 if loop == LOOP_SINGLE else self.interval.value()
            self.cfg.set_macro(self.slot, i, MacroHeader(self.name.text(), self.cfg.gamepad_mode, 0, len(steps),
                                                         i * 0x1000, buttons.MACRO_BITS[trig], cycles, interval))
        self.changed()
        self._list()

    # ---- table ----
    def _fill_table(self):
        steps = self._steps()
        self.table.setRowCount(len(steps))
        for r, s in enumerate(steps):
            self.table.setCellWidget(r, 0, KeysButton(s.keys, self._table_changed))
            for col, side in ((1, s.left), (2, s.right)):
                combo = QComboBox()
                combo.addItem("—", None)
                for d in macros.DIRECTIONS:
                    combo.addItem(macros.DIR_LABELS[d] + " " + d, d)
                combo.setCurrentIndex(max(0, combo.findData(side)))
                combo.currentIndexChanged.connect(lambda _i: self._table_changed())
                self.table.setCellWidget(r, col, combo)
            spin = QSpinBox()
            spin.setRange(0, 60000)
            spin.setSuffix(" ms")
            spin.setValue(s.ms)
            spin.valueChanged.connect(lambda _v: self._table_changed())
            self.table.setCellWidget(r, 3, spin)
        self.count.setText(f"{len(steps)} of {macros.MAX_STEPS} steps")

    def _read_table(self) -> list[macros.Step]:
        old = self._steps()
        out = []
        for r in range(self.table.rowCount()):
            keys = self.table.cellWidget(r, 0).keys()
            left = self.table.cellWidget(r, 1).currentData()
            right = self.table.cellWidget(r, 2).currentData()
            ms = self.table.cellWidget(r, 3).value()
            s = macros.Step(ms, keys, left, right)
            if r < len(old):       # keep what the editor doesn't show (analog triggers, odd stick values)
                s.triggers = old[r].triggers
                if left is None and old[r].left is None:
                    s.raw_left = old[r].raw_left
                if right is None and old[r].right is None:
                    s.raw_right = old[r].raw_right
            out.append(s)
        return out

    def _table_changed(self):
        if self._quiet:
            return
        self._store_steps(self._read_table())

    def _add(self):
        steps = self._read_table()
        if len(steps) >= macros.MAX_STEPS:
            return
        r = self.table.currentRow()
        pos = len(steps) if r < 0 else r + 1
        steps.insert(pos, macros.Step(100))
        self._store_steps(steps)
        self._quiet = True
        self._fill_table()
        self._quiet = False
        self.table.selectRow(pos)

    def _remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        steps = self._read_table()
        for r in rows:
            del steps[r]
        self._store_steps(steps)
        self._quiet = True
        self._fill_table()
        self._quiet = False

    def _move(self, d):
        r = self.table.currentRow()
        steps = self._read_table()
        if r < 0 or not 0 <= r + d < len(steps):
            return
        steps[r], steps[r + d] = steps[r + d], steps[r]
        self._store_steps(steps)
        self._quiet = True
        self._fill_table()
        self._quiet = False
        self.table.selectRow(r + d)

    def _uniform(self):
        steps = self._read_table()
        for s in steps:
            s.ms = self.uniform.value()
        self._store_steps(steps)
        self._quiet = True
        self._fill_table()
        self._quiet = False

    def _as_text(self):
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Macro as text")
        dlg.setText("One step per line: buttons joined with + (a b x y lb rb lt rt l3 r3 view menu up down left "
                    "right, ls-up / rs-downleft … for sticks), then the duration in ms. '-' is a pause.")
        edit = QPlainTextEdit(macros.to_text(self._read_table()))
        edit.setMinimumSize(420, 300)
        dlg.layout().addWidget(edit, dlg.layout().rowCount(), 0, 1, dlg.layout().columnCount())
        dlg.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        if dlg.exec() != QMessageBox.Ok:
            return
        try:
            steps = macros.from_text(edit.toPlainText())
        except ValueError as e:
            QMessageBox.warning(self, "Macro", str(e))
            return
        self._store_steps(steps)
        self._quiet = True
        self._fill_table()
        self._quiet = False

    # ---- refresh ----
    def _list(self):
        cfg = self.cfg
        row = self._index()
        self.list.blockSignals(True)
        self.list.clear()
        for i in range(cfgmod.MACROS_PER_SLOT):
            h = cfg.macro(self.slot, i)
            n = len(self.state.edit_macros.get((self.slot, i), []))
            if h.trigger and h.max_steps:
                text = f"Macro {i + 1}: {buttons.BY_KEY[h.trigger].label}  ({n} steps)"
                if h.name:
                    text += f"\n   {h.name}"
            else:
                text = f"Macro {i + 1}: not used" + (f" ({n} steps, no button)" if n else "")
            QListWidgetItem(text, self.list)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)

    def _show(self):
        cfg = self.cfg
        if cfg is None:
            return
        self._quiet = True
        h = cfg.macro(self.slot, self._index())
        used = bool(h.trigger and h.max_steps)
        self.trigger.setCurrentIndex(max(0, self.trigger.findData(h.trigger)) if used else 0)
        self.name.setText(h.name if used else "")
        if not used or h.cycles in (0, 1):
            loop = LOOP_SINGLE
        elif h.cycles == REPEAT_FOREVER:
            loop = LOOP_REPEAT
        else:
            loop = LOOP_MULTI
        self.loop.setCurrentIndex(loop)
        self.times.setValue(min(99, max(1, h.cycles)) if loop == LOOP_MULTI else 2)
        self.interval.setValue(min(60000, h.interval_ms) if used else 0)
        self.times.setEnabled(loop == LOOP_MULTI)
        self.interval.setEnabled(loop != LOOP_SINGLE)
        self._fill_table()
        self._quiet = False

    def refresh(self):
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            self.list.clear()
            return
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self._list()
        self._show()
