"""Lighting: the RGB rings around the sticks."""
from __future__ import annotations

from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QFormLayout, QGroupBox, QHBoxLayout, QPushButton,
                               QRadioButton, QWidget)

from .. import config as cfgmod
from .pages import Page
from .widgets import ColorButton, LedRings, SliderSpin, heading, hint, qcolor, rgb_of


class LightingPage(Page):
    title = "Lighting"
    icon = "lighting"

    def __init__(self, state):
        super().__init__(state)
        self.lay.addWidget(heading("Stick lighting"))
        self.lay.addWidget(hint("The mode switches right away. Colours belong to the profile and are sent with "
                                "<b>Save to controller</b>."))
        box = QGroupBox("Mode")
        h = QHBoxLayout(box)
        self.mode = QButtonGroup(self)
        for value, name in ((2, "Dynamic"), (3, "Hotwheel"), (4, "Custom"), (5, "Off")):
            rb = QRadioButton(name)
            self.mode.addButton(rb, value)
            h.addWidget(rb)
        h.addStretch(1)
        self.mode.idClicked.connect(self._mode)
        self.lay.addWidget(box)

        self.dyn = QGroupBox("Dynamic")
        f = QFormLayout(self.dyn)
        self.dyn_color = ColorButton(title="Dynamic colour")
        self.dyn_bg = ColorButton(title="Dynamic background")
        self.dyn_color.changed.connect(lambda _c: self._dynamic())
        self.dyn_bg.changed.connect(lambda _c: self._dynamic())
        f.addRow("Effect colour", self.dyn_color)
        f.addRow("Background", self.dyn_bg)
        self.lay.addWidget(self.dyn)

        self.hot = QGroupBox("Hotwheel")
        f = QFormLayout(self.hot)
        self.hot_color = ColorButton(title="Hotwheel colour")
        self.hot_bg = ColorButton(title="Hotwheel background")
        self.hot_speed = SliderSpin(1, 15)
        self.hot_color.changed.connect(lambda _c: self._hotwheel())
        self.hot_bg.changed.connect(lambda _c: self._hotwheel())
        self.hot_speed.changed.connect(lambda _v: self._hotwheel())
        f.addRow("Effect colour", self.hot_color)
        f.addRow("Background", self.hot_bg)
        f.addRow("Speed", self.hot_speed)
        self.lay.addWidget(self.hot)

        self.custom = QGroupBox("Custom: one colour per LED")
        v = QHBoxLayout(self.custom)
        self.rings = LedRings()
        v.addWidget(self.rings, 1)
        tools = QWidget()
        tl = QFormLayout(tools)
        pick = QPushButton("Colour selected LEDs…")
        pick.clicked.connect(self._paint)
        tl.addRow(pick)
        for label, ring in (("Select left ring", 0), ("Select right ring", 1), ("Select all", None)):
            b = QPushButton(label)
            b.clicked.connect(lambda _c=False, r=ring: self.rings.select_ring(r))
            tl.addRow(b)
        clear = QPushButton("Turn selected off")
        clear.clicked.connect(lambda: self._fill(0))
        tl.addRow(clear)
        tl.addRow(hint("Click an LED, Ctrl+click or drag to select several."))
        v.addWidget(tools)
        self.lay.addWidget(self.custom)
        self.lay.addStretch(1)

    def _mode(self, value):
        if self._quiet or not self.state.ready:
            return
        if value == 5:
            value = self.state.off_theme()
        self.state.set_theme(value)

    def _dynamic(self):
        if self._quiet or not self.cfg:
            return
        self.cfg.set_dynamic(self.slot, self.dyn_color.rgb, self.dyn_bg.rgb)
        self.changed()

    def _hotwheel(self):
        if self._quiet or not self.cfg:
            return
        self.cfg.set_hotwheel(self.slot, self.hot_color.rgb, self.hot_bg.rgb, self.hot_speed.value())
        self.changed()

    def _paint(self):
        if not self.rings.selected:
            self.rings.select_ring(None)
        first = min(self.rings.selected)
        c = QColorDialog.getColor(qcolor(self.rings.colors[first]), self, "LED colour")
        if c.isValid():
            self._fill(rgb_of(c))

    def _fill(self, rgb):
        if not self.cfg or not self.rings.selected:
            return
        cols = self.cfg.leds(self.slot)
        for i in self.rings.selected:
            cols[i] = rgb
        self.cfg.set_leds(self.slot, cols)
        self.rings.set_colors(cols)
        self.changed()

    def refresh(self):
        cfg = self.cfg
        self.body.setEnabled(cfg is not None)
        if cfg is None:
            return
        self._quiet = True
        theme = self.state.snap.theme if self.state.snap else None
        if theme in (cfgmod.THEME_OFF, cfgmod.THEME_OFF_COLOR2):
            theme = 5
        btn = self.mode.button(theme) if theme in (2, 3, 4, 5) else None
        if btn:
            btn.setChecked(True)
        c, bg = cfg.dynamic(self.slot)
        self.dyn_color.set(c)
        self.dyn_bg.set(bg)
        c, bg, sp = cfg.hotwheel(self.slot)
        self.hot_color.set(c)
        self.hot_bg.set(bg)
        self.hot_speed.set(sp if 1 <= sp <= 15 else 7)
        self.rings.set_colors(cfg.leds(self.slot))
        self._quiet = False
