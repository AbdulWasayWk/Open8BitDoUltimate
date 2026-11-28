"""Small reusable widgets."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QColorDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QSpinBox,
                               QWidget)


def heading(text: str, size: int = 15) -> QLabel:
    lab = QLabel(text)
    f = lab.font()
    f.setPointSize(size)
    f.setBold(True)
    lab.setFont(f)
    return lab


def hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.RichText if "<" in text else Qt.PlainText)
    lab.setOpenExternalLinks(True)
    pal = lab.palette()
    c = pal.color(lab.foregroundRole())
    c.setAlphaF(0.7)
    pal.setColor(lab.foregroundRole(), c)
    lab.setPalette(pal)
    return lab


def qcolor(rgb: int) -> QColor:
    return QColor((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF)


def rgb_of(c: QColor) -> int:
    return (c.red() << 16) | (c.green() << 8) | c.blue()


class ColorButton(QPushButton):
    changed = Signal(int)

    def __init__(self, rgb: int = 0, title: str = "Colour"):
        super().__init__()
        self.title = title
        self.setFixedSize(QSize(56, 30))
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)
        self.set(rgb)

    def set(self, rgb: int):
        self.rgb = rgb & 0xFFFFFF
        self.setToolTip(f"#{self.rgb:06X}")
        self.setStyleSheet(f"QPushButton {{ background: #{self.rgb:06x}; border: 1px solid palette(mid); "
                           f"border-radius: 5px; }}")

    def _pick(self):
        c = QColorDialog.getColor(qcolor(self.rgb), self, self.title)
        if c.isValid():
            self.set(rgb_of(c))
            self.changed.emit(self.rgb)


class SliderSpin(QWidget):
    """Slider + spin box kept in sync; `changed(value)` fires when the user lets go / types."""
    changed = Signal(int)

    def __init__(self, lo: int, hi: int, value: int = 0, suffix: str = ""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(lo, hi)
        self.spin = QSpinBox()
        self.spin.setRange(lo, hi)
        self.spin.setSuffix(suffix)
        self.spin.setMinimumWidth(80)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self._quiet = False
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.slider.sliderReleased.connect(lambda: self.changed.emit(self.value()))
        self.set(value)

    def value(self) -> int:
        return self.spin.value()

    def set(self, v: int):
        self._quiet = True
        self.slider.setValue(v)
        self.spin.setValue(v)
        self._quiet = False

    def setRange(self, lo, hi):
        self._quiet = True
        self.slider.setRange(lo, hi)
        self.spin.setRange(lo, hi)
        self._quiet = False

    def _from_slider(self, v):
        if self._quiet:
            return
        self._quiet = True
        self.spin.setValue(v)
        self._quiet = False
        if not self.slider.isSliderDown():
            self.changed.emit(v)

    def _from_spin(self, v):
        if self._quiet:
            return
        self._quiet = True
        self.slider.setValue(v)
        self._quiet = False
        self.changed.emit(v)


class StickPreview(QWidget):
    """A stick's travel: grey dead zone in the middle, the active ring, and the outer limit."""

    def __init__(self):
        super().__init__()
        self.dead = 0
        self.range = 128
        self.inv_x = self.inv_y = False
        self.setMinimumSize(150, 150)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(160, 160)

    def set(self, dead, rng, inv_x=False, inv_y=False):
        self.dead, self.range, self.inv_x, self.inv_y = dead, rng, inv_x, inv_y
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = min(self.width(), self.height()) / 2 - 6
        c = QPointF(self.width() / 2, self.height() / 2)
        pal = self.palette()
        accent = pal.highlight().color()
        p.setPen(QPen(pal.mid().color(), 1.5))
        p.setBrush(pal.base().color())
        p.drawEllipse(c, r, r)
        active = QColor(accent)
        active.setAlphaF(0.25)
        p.setPen(Qt.NoPen)
        p.setBrush(active)
        rr = r * self.range / 128
        p.drawEllipse(c, rr, rr)
        p.setBrush(pal.window().color())
        dr = r * self.dead / 128
        p.drawEllipse(c, dr, dr)
        p.setPen(QPen(accent, 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, rr, rr)
        p.setPen(QPen(pal.mid().color(), 1, Qt.DashLine))
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        f = p.font()
        f.setPointSizeF(f.pointSizeF() * 0.85)
        p.setFont(f)
        p.setPen(pal.text().color())
        if self.inv_x:
            p.drawText(QRectF(c.x() + r - 40, c.y() - 18, 40, 16), Qt.AlignRight, "X⇄")
        if self.inv_y:
            p.drawText(QRectF(c.x() + 4, c.y() - r, 40, 16), Qt.AlignLeft, "Y⇅")


class LedRings(QWidget):
    """The two LED rings around the sticks (12 + 12). Click (or drag over) LEDs to select them."""
    selection_changed = Signal()

    def __init__(self):
        super().__init__()
        self.colors = [0] * 24
        self.selected: set[int] = set()
        self.setMinimumSize(520, 250)
        self.setMouseTracking(False)
        self._drag_add = None

    def set_colors(self, colors):
        self.colors = list(colors)
        self.update()

    def _centers(self):
        w, h = self.width(), self.height()
        r = min(w / 5.2, (h / 2 - 6) / 1.25)
        return [QPointF(w * 0.27, h / 2), QPointF(w * 0.73, h / 2)], r

    def _led_pos(self, i):
        centers, r = self._centers()
        ring, k = divmod(i, 12)
        # LED 0 at the top, going clockwise (the official app's left1..left12 / right1..right12)
        a = -math.pi / 2 + k * 2 * math.pi / 12
        c = centers[ring]
        return QPointF(c.x() + r * math.cos(a), c.y() + r * math.sin(a)), r

    def _hit(self, pos):
        for i in range(24):
            pt, r = self._led_pos(i)
            if (pt - pos).manhattanLength() < r * 0.32:
                return i
        return None

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if i is None:
            if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                self.selected.clear()
                self.update()
                self.selection_changed.emit()
            return
        if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
            self.selected.clear()
        self._drag_add = i not in self.selected
        self._toggle(i, self._drag_add)

    def mouseMoveEvent(self, e):
        if self._drag_add is None:
            return
        i = self._hit(e.position())
        if i is not None:
            self._toggle(i, self._drag_add)

    def mouseReleaseEvent(self, e):
        self._drag_add = None

    def _toggle(self, i, add):
        if add:
            self.selected.add(i)
        else:
            self.selected.discard(i)
        self.update()
        self.selection_changed.emit()

    def select_ring(self, ring: int | None):
        self.selected = set(range(24)) if ring is None else set(range(ring * 12, ring * 12 + 12))
        self.update()
        self.selection_changed.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        centers, r = self._centers()
        for k, c in enumerate(centers):
            p.setPen(QPen(pal.mid().color(), 2))
            p.setBrush(pal.base().color())
            p.drawEllipse(c, r * 0.62, r * 0.62)
            p.setPen(pal.text().color())
            f = QFont(p.font())
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(c.x() - 60, c.y() - 10, 120, 20), Qt.AlignCenter,
                       "Left stick" if k == 0 else "Right stick")
        for i in range(24):
            pt, _ = self._led_pos(i)
            size = r * 0.22
            col = qcolor(self.colors[i])
            p.setBrush(QBrush(col))
            if i in self.selected:
                p.setPen(QPen(pal.highlight().color(), 4))
            else:
                p.setPen(QPen(pal.mid().color(), 1.5))
            p.drawEllipse(pt, size, size)
