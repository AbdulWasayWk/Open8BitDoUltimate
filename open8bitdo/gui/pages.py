"""Settings pages: buttons, sticks & triggers, vibration, motion."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from .. import buttons, config as cfgmod
from .controller_view import ControllerView
from .widgets import SliderSpin, StickPreview, heading, hint


class Page(QScrollArea):
    title = ""
    icon = ""

    def __init__(self, state):
        super().__init__()
        self.state = state
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.body = QWidget()
        self.setWidget(self.body)
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(18, 14, 18, 14)
        self._quiet = False
        state.loaded.connect(self.refresh)
        state.slot_changed.connect(lambda _: self.refresh())

    def refresh(self):
        pass

    @property
    def cfg(self) -> cfgmod.Config | None:
        return self.state.edit

    @property
    def slot(self) -> int:
        return self.state.slot

    def changed(self):
        self.state.touch()


class ButtonsPage(Page):
    title = "Buttons"
    icon = "buttons"
    GROUPS = [("Face buttons", ["a", "b", "x", "y"]),
              ("D-pad", ["up", "down", "left", "right"]),
              ("Shoulders and triggers", ["lb", "rb", "lt", "rt"]),
              ("Back buttons", ["l4", "r4", "pl", "pr"]),
              ("Sticks and centre", ["l3", "r3", "view", "menu"])]
    SHORT = {"l3": "L3 (left stick)", "r3": "R3 (right stick)", "pl": "PL (left paddle)", "pr": "PR (right paddle)",
             "up": "D-pad ↑", "down": "D-pad ↓", "left": "D-pad ←", "right": "D-pad →"}

    def __init__(self, state):
        super().__init__(state)
        head = QHBoxLayout()
        head.addWidget(heading("Button mapping"))
        head.addStretch(1)
        reset = QPushButton("Factory layout for this profile")
        reset.clicked.connect(self._reset)
        head.addWidget(reset)
        self.lay.addLayout(head)
        self.lay.addWidget(hint("Click a button on the controller or pick from the lists. Buttons that do something "
                                "different from the factory layout are outlined and show what they do now; an "
                                "orange dot means a macro runs on that button. L4, R4 and the back paddles do "
                                "nothing until you assign them. Home, ★ and Profile can't be remapped."))
        views = QHBoxLayout()
        self.front = ControllerView(back=False)
        self.back = ControllerView(back=True)
        for v, cap in ((self.front, "Front"), (self.back, "Back")):
            v.clicked.connect(self._focus)
            col = QVBoxLayout()
            col.addWidget(v, 1)
            lab = QLabel(cap)
            lab.setAlignment(Qt.AlignCenter)
            col.addWidget(lab)
            views.addLayout(col, 3 if v is self.front else 2)
        self.lay.addLayout(views, 3)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.combos: dict[str, QComboBox] = {}
        self.labels: dict[str, QLabel] = {}
        for col, (title, keys) in enumerate(self.GROUPS):
            t = QLabel(title)
            f = t.font()
            f.setBold(True)
            t.setFont(f)
            grid.addWidget(t, 0, col * 2, 1, 2)
            for row, k in enumerate(keys, 1):
                lab = QLabel(self.SHORT.get(k, buttons.BY_KEY[k].label))
                combo = QComboBox()
                combo.setMinimumWidth(118)
                for target in buttons.TARGETS:
                    combo.addItem(buttons.TARGET_LABELS[target], target)
                combo.currentIndexChanged.connect(lambda _i, key=k: self._picked(key))
                grid.addWidget(lab, row, col * 2)
                grid.addWidget(combo, row, col * 2 + 1)
                self.combos[k] = combo
                self.labels[k] = lab
        for col in range(len(self.GROUPS)):
            grid.setColumnStretch(col * 2 + 1, 1)
        self.lay.addLayout(grid)
        self.mode_hint = hint("")
        self.lay.addWidget(self.mode_hint)

    def _focus(self, key):
        self.front.select(key)
        self.back.select(key)
        self.combos[key].setFocus()
        self.combos[key].showPopup()

    def _picked(self, key):
        if self._quiet or not self.cfg:
            return
        target = self.combos[key].currentData()
        self.cfg.set_button(self.slot, key, target)
        self.front.select(key)
        self.back.select(key)
        self.changed()
        self.refresh()

    def _reset(self):
        if self.cfg:
            self.cfg.reset_mapping(self.slot)
            self.changed()
            self.refresh()

    def refresh(self):
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        table = cfg.mapping(self.slot)
        default = buttons.default_mapping(cfg.gamepad_mode)
        targets, changed = {}, set()
        for b in buttons.BUTTONS:
            t = buttons.target_of(table[b.index], b.key)
            targets[b.key] = t
            if b.key not in self.combos:
                continue
            combo = self.combos[b.key]
            i = combo.findData(t)
            if i < 0:
                # a value the official app doesn't offer here (set by the factory or another tool)
                combo.addItem(buttons.TARGET_LABELS.get(t, f"Other ({t})"), t)
                i = combo.count() - 1
            combo.setCurrentIndex(i)
            is_changed = table[b.index] != default[b.index]
            if is_changed:
                changed.add(b.key)
            f = self.labels[b.key].font()
            f.setBold(is_changed)
            self.labels[b.key].setFont(f)
        macro_keys = set()
        for i in range(cfgmod.MACROS_PER_SLOT):
            h = cfg.macro(self.slot, i)
            if h.trigger and h.max_steps:
                macro_keys.add(h.trigger)
        edition = self.state.status.edition if self.state.status else 0
        for v in (self.front, self.back):
            v.set_state(targets, changed, macro_keys, edition)
        self._quiet = False
        self.mode_hint.setText(f"Output names follow the controller's {self.state.mode_name} mode. Each mode "
                               f"(X-input, D-input, Switch) keeps its own settings; you're editing this one.")


class SticksPage(Page):
    title = "Sticks & triggers"
    icon = "sticks"

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Sticks"))
        self.lay.addWidget(hint("Dead zone: how far a stick moves before it registers. Range: how far it must go to "
                                "reach full output (smaller = full output sooner). Both are out of 128."))
        sticks = QHBoxLayout()
        self.prev, self.dead, self.rng, self.inv_x, self.inv_y = {}, {}, {}, {}, {}
        for side, name in ((0, "Left stick"), (1, "Right stick")):
            box = QGroupBox(name)
            g = QGridLayout(box)
            self.prev[side] = StickPreview()
            g.addWidget(self.prev[side], 0, 0, 4, 1)
            self.dead[side] = SliderSpin(0, 127)
            self.rng[side] = SliderSpin(1, 128)
            g.addWidget(QLabel("Dead zone"), 0, 1)
            g.addWidget(self.dead[side], 0, 2)
            g.addWidget(QLabel("Range"), 1, 1)
            g.addWidget(self.rng[side], 1, 2)
            self.inv_x[side] = QCheckBox("Invert X-axis")
            self.inv_y[side] = QCheckBox("Invert Y-axis")
            g.addWidget(self.inv_x[side], 2, 1, 1, 2)
            g.addWidget(self.inv_y[side], 3, 1, 1, 2)
            self.dead[side].changed.connect(lambda _v, s=side: self._stick(s))
            self.rng[side].changed.connect(lambda _v, s=side: self._stick(s))
            self.inv_x[side].toggled.connect(lambda _v: self._features())
            self.inv_y[side].toggled.connect(lambda _v: self._features())
            sticks.addWidget(box)
        self.lay.addLayout(sticks)
        self.swap_sticks = QCheckBox("Swap the left and right joysticks")
        self.swap_dpad = QCheckBox("Swap D-pad and left joystick")
        for cb in (self.swap_sticks, self.swap_dpad):
            cb.toggled.connect(lambda _v: self._features())
            self.lay.addWidget(cb)

        self.lay.addSpacing(14)
        self.lay.addWidget(heading("Triggers"))
        self.lay.addWidget(hint("Start: how far you press before the trigger registers. End: the point where it "
                                "reports fully pressed."))
        trig = QHBoxLayout()
        self.t_start, self.t_end = {}, {}
        for side, name in ((0, "LT"), (1, "RT")):
            box = QGroupBox(name)
            f = QFormLayout(box)
            self.t_start[side] = SliderSpin(0, 99, suffix=" %")
            self.t_end[side] = SliderSpin(1, 100, suffix=" %")
            f.addRow("Start", self.t_start[side])
            f.addRow("End", self.t_end[side])
            self.t_start[side].changed.connect(lambda _v, s=side: self._trigger(s))
            self.t_end[side].changed.connect(lambda _v, s=side: self._trigger(s))
            trig.addWidget(box)
        self.lay.addLayout(trig)
        self.swap_triggers = QCheckBox("Swap LT and RT")
        self.swap_triggers.toggled.connect(lambda _v: self._features())
        self.lay.addWidget(self.swap_triggers)
        self.lay.addStretch(1)

    def _stick(self, side):
        if self._quiet or not self.cfg:
            return
        dead, rng = self.dead[side].value(), self.rng[side].value()
        if dead >= rng:
            dead = rng - 1
            self.dead[side].set(dead)
        self.cfg.set_stick_range(self.slot, side, dead, rng)
        self.changed()
        self.refresh()

    def _trigger(self, side):
        if self._quiet or not self.cfg:
            return
        a, b = self.t_start[side].value(), self.t_end[side].value()
        if a >= b:
            a = b - 1
        self.cfg.set_trigger_range(self.slot, side, round(a * 255 / 100), round(b * 255 / 100))
        self.changed()
        self.refresh()

    def _features(self):
        if self._quiet or not self.cfg:
            return
        s = self.slot
        for name, cb in (("invert_lx", self.inv_x[0]), ("invert_ly", self.inv_y[0]), ("invert_rx", self.inv_x[1]),
                         ("invert_ry", self.inv_y[1]), ("swap_sticks", self.swap_sticks),
                         ("swap_dpad", self.swap_dpad), ("swap_triggers", self.swap_triggers)):
            self.cfg.set_feature(s, name, cb.isChecked())
        self.changed()
        self.refresh()

    def refresh(self):
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        s = self.slot
        for side in (0, 1):
            dead, rng = cfg.stick_range(s, side)
            self.dead[side].set(dead)
            self.rng[side].set(rng)
            ix = cfg.feature(s, "invert_lx" if side == 0 else "invert_rx")
            iy = cfg.feature(s, "invert_ly" if side == 0 else "invert_ry")
            self.inv_x[side].setChecked(ix)
            self.inv_y[side].setChecked(iy)
            self.prev[side].set(dead, rng, ix, iy)
            a, b = cfg.trigger_range(s, side)
            self.t_start[side].set(round(a * 100 / 255))
            self.t_end[side].set(round(b * 100 / 255))
        self.swap_sticks.setChecked(cfg.feature(s, "swap_sticks"))
        self.swap_dpad.setChecked(cfg.feature(s, "swap_dpad"))
        self.swap_triggers.setChecked(cfg.feature(s, "swap_triggers"))
        self._quiet = False


class VibrationPage(Page):
    title = "Vibration"
    icon = "vibration"
    LEVELS = ["Off", "20 %", "40 %", "60 %", "80 %", "100 %"]

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Vibration"))
        self.lay.addWidget(hint("Strength of the left (heavy) and right (light) motors in this profile."))
        self.dinput = hint("The controller is in D-input mode, which has no vibration settings (the official app "
                           "hides this page there too).")
        self.lay.addWidget(self.dinput)
        box = QGroupBox("Motors")
        f = QFormLayout(box)
        self.level = {}
        for side, name in ((0, "Left motor"), (1, "Right motor")):
            row = QHBoxLayout()
            s = SliderSpin(0, 5)
            s.spin.setSuffix(" / 5")
            s.changed.connect(lambda _v: self._set())
            test = QPushButton("Test")
            test.setToolTip("Run this motor for a second at the chosen strength")
            test.clicked.connect(lambda _c=False, sd=side: self._test(sd))
            row.addWidget(s, 1)
            row.addWidget(test)
            self.level[side] = s
            w = QWidget()
            w.setLayout(row)
            f.addRow(name, w)
        both = QPushButton("Test both")
        both.clicked.connect(lambda: self._test(None))
        f.addRow("", both)
        self.lay.addWidget(box)
        self.lay.addStretch(1)

    def _set(self):
        if self._quiet or not self.cfg:
            return
        self.cfg.set_rumble_levels(self.slot, self.level[0].value(), self.level[1].value())
        self.changed()

    def _test(self, side):
        l = self.level[0].value() * 255 // 5 if side in (0, None) else 0
        r = self.level[1].value() * 255 // 5 if side in (1, None) else 0
        self.state.rumble(l, r)

    def refresh(self):
        cfg = self.cfg
        dinput = cfg is not None and cfg.gamepad_mode == 1
        self.dinput.setVisible(dinput)
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        lv = cfg.rumble_levels(self.slot)
        self.level[0].set(lv[0])
        self.level[1].set(lv[1])
        self._quiet = False


class MotionPage(Page):
    title = "Motion"
    icon = "motion"

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Motion controls (gyro)"))
        self.lay.addWidget(hint("Turn the controller's tilt into stick movement, switched on by a button."))
        box = QGroupBox("Map motion sensing to")
        h = QHBoxLayout(box)
        self.target = QButtonGroup(self)
        for i, name in ((0, "Off"), (2, "Left stick"), (1, "Right stick")):
            rb = QRadioButton(name)
            self.target.addButton(rb, i)
            h.addWidget(rb)
        h.addStretch(1)
        self.target.idClicked.connect(self._target)
        self.lay.addWidget(box)
        self.opts = QGroupBox("Enable")
        f = QFormLayout(self.opts)
        self.key = QComboBox()
        for k in buttons.GYRO_KEYS:
            self.key.addItem(buttons.TARGET_LABELS.get(k, k.upper()), k)
        self.key.currentIndexChanged.connect(lambda _i: self._write())
        f.addRow("Button", self.key)
        self.method = QComboBox()
        self.method.addItem("Hold the button", 1)
        self.method.addItem("Press to switch on / off", 2)
        self.method.currentIndexChanged.connect(lambda _i: self._write())
        f.addRow("Method", self.method)
        self.sens = SliderSpin(1, 10)
        self.sens.changed.connect(lambda _v: self._write())
        f.addRow("Sensitivity", self.sens)
        f.addRow("", hint("Higher values respond faster, lower values improve stability."))
        self.dead = SliderSpin(0, 100)
        self.dead.changed.connect(lambda _v: self._write())
        f.addRow("Dead zone", self.dead)
        f.addRow("", hint("Adjust to enhance stability and reduce unintended actions."))
        self.lay.addWidget(self.opts)
        self.lay.addStretch(1)

    def _target(self, stick):
        if self._quiet or not self.cfg:
            return
        g = self.cfg.gyro(self.slot)
        if stick == 0:
            self.cfg.set_gyro(self.slot, 0)
        else:
            # official defaults when switching on: RT for the right stick, LT for the left, hold
            key = g["key"] if g["enabled"] and g["key"] else buttons.MACRO_BITS["rt" if stick == 1 else "lt"]
            act = g["activation"] if g["activation"] in (1, 2) else 1
            sens = g["sensitivity"] if 1 <= g["sensitivity"] <= 10 else 5
            dead = g["dead_compensation"] if g["enabled"] and g["dead_compensation"] <= 100 else 40
            self.cfg.set_gyro(self.slot, stick, key, act, sens, dead)
        self.changed()
        self.refresh()

    def _write(self):
        if self._quiet or not self.cfg:
            return
        stick = self.target.checkedId()
        if stick <= 0:
            return
        self.cfg.set_gyro(self.slot, stick, buttons.MACRO_BITS[self.key.currentData()], self.method.currentData(),
                          self.sens.value(), self.dead.value())
        self.changed()

    def refresh(self):
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        g = cfg.gyro(self.slot)
        stick = g["stick"] if g["enabled"] and g["stick"] in (1, 2) else 0
        self.target.button(stick).setChecked(True)
        self.opts.setEnabled(stick != 0)
        key = buttons.macro_key_of(g["key"]) or ("rt" if stick == 1 else "lt")
        i = self.key.findData(key)
        self.key.setCurrentIndex(max(0, i))
        self.method.setCurrentIndex(1 if g["activation"] == 2 else 0)
        self.sens.set(g["sensitivity"] if 1 <= g["sensitivity"] <= 10 else 5)
        self.dead.set(g["dead_compensation"] if g["dead_compensation"] <= 100 else 40)
        self._quiet = False
