"""A drawing of the Ultimate 2 (front, plus the four extra buttons) where each button shows what it's mapped to."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import buttons

# button -> (kind, x, y, w, h) on a 1000 × 640 canvas
SPOTS = {
    "lt": ("rect", 150, 18, 150, 44), "rt": ("rect", 700, 18, 150, 44),
    "lb": ("rect", 140, 74, 190, 38), "rb": ("rect", 670, 74, 190, 38),
    "l4": ("rect", 20, 18, 110, 40), "r4": ("rect", 870, 18, 110, 40),
    "pl": ("rect", 20, 70, 110, 40), "pr": ("rect", 870, 70, 110, 40),
    "l3": ("circle", 255, 255, 62, 0), "r3": ("circle", 620, 405, 62, 0),
    "up": ("rect", 345, 345, 46, 46), "down": ("rect", 345, 437, 46, 46),
    "left": ("rect", 299, 391, 46, 46), "right": ("rect", 391, 391, 46, 46),
    "y": ("circle", 760, 190, 30, 0), "a": ("circle", 760, 316, 30, 0),
    "x": ("circle", 697, 253, 30, 0), "b": ("circle", 823, 253, 30, 0),
    "view": ("circle", 430, 255, 20, 0), "menu": ("circle", 570, 255, 20, 0),
    "home": ("circle", 500, 185, 28, 0), "star": ("circle", 500, 320, 20, 0),
}
SHORT = {"a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT", "l3": "L3",
         "r3": "R3", "view": "⧉", "menu": "≡", "star": "☆", "home": "⌂", "up": "↑", "down": "↓", "left": "←",
         "right": "→", "pr": "PR", "pl": "PL", "l4": "L4", "r4": "R4"}
TARGET_SHORT = dict(SHORT, none="✕", turbo="T", auto_turbo="AT", screenshot="📷", view="View", menu="Menu",
                    home="Home", star="☆")


class ControllerView(QWidget):
    clicked = Signal(str)

    def __init__(self):
        super().__init__()
        self.targets: dict[str, str] = {}
        self.changed: set[str] = set()
        self.macro_keys: set[str] = set()
        self.selected: str | None = None
        self.setMinimumSize(560, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def set_state(self, targets: dict[str, str], changed: set[str], macro_keys: set[str] = frozenset()):
        self.targets, self.changed, self.macro_keys = targets, set(changed), set(macro_keys)
        self.update()

    def select(self, key: str | None):
        self.selected = key
        self.update()

    def _xf(self):
        s = min(self.width() / 1000, self.height() / 640)
        ox = (self.width() - 1000 * s) / 2
        oy = (self.height() - 640 * s) / 2
        return s, ox, oy

    def _rect(self, key) -> QRectF:
        kind, x, y, w, h = SPOTS[key]
        s, ox, oy = self._xf()
        if kind == "circle":
            return QRectF(ox + (x - w) * s, oy + (y - w) * s, 2 * w * s, 2 * w * s)
        return QRectF(ox + x * s, oy + y * s, w * s, h * s)

    def mousePressEvent(self, e):
        for key in SPOTS:
            if self._rect(key).contains(e.position()):
                self.select(key)
                self.clicked.emit(key)
                return

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        s, ox, oy = self._xf()
        accent = pal.highlight().color()
        body = QColor(pal.button().color())
        # body outline (cubic segments on the 1000 × 640 canvas)
        def pt(x, y):
            return QPointF(ox + x * s, oy + y * s)
        path = QPainterPath(pt(250, 125))
        path.lineTo(pt(750, 125))
        for c1, c2, end in (((850, 120), (905, 150), (930, 220)), ((965, 320), (990, 470), (975, 560)),
                            ((965, 620), (900, 640), (860, 610)), ((800, 560), (760, 510), (690, 500)),
                            ((600, 490), (400, 490), (310, 500)), ((240, 510), (200, 560), (140, 610)),
                            ((100, 640), (35, 620), (25, 560)), ((10, 470), (35, 320), (70, 220)),
                            ((95, 150), (150, 120), (250, 125))):
            path.cubicTo(pt(*c1), pt(*c2), pt(*end))
        path.closeSubpath()
        p.setPen(QPen(pal.mid().color(), 2))
        p.setBrush(body)
        p.drawPath(path)
        # back-button labels
        f = QFont(p.font())
        f.setPointSizeF(max(7.0, 11 * s * 1.4))
        p.setFont(f)
        p.setPen(pal.text().color())
        p.drawText(QRectF(ox + 20 * s, oy + 112 * s, 110 * s, 22 * s), Qt.AlignCenter, "back")
        p.drawText(QRectF(ox + 870 * s, oy + 112 * s, 110 * s, 22 * s), Qt.AlignCenter, "back")
        for key in SPOTS:
            self._button(p, key, s, accent)

    def _button(self, p: QPainter, key, s, accent):
        pal = self.palette()
        r = self._rect(key)
        kind = SPOTS[key][0]
        sel = key == self.selected
        changed = key in self.changed
        fill = QColor(accent) if changed else QColor(pal.base().color())
        if changed:
            fill.setAlphaF(0.35)
        p.setBrush(fill)
        p.setPen(QPen(accent if sel else pal.mid().color(), 3.5 if sel else 1.5))
        if kind == "circle":
            p.drawEllipse(r)
        else:
            p.drawRoundedRect(r, 8 * s, 8 * s)
        f = QFont(p.font())
        f.setBold(True)
        f.setPointSizeF(max(7.0, min(r.height() * 0.32, 18.0)))
        p.setFont(f)
        p.setPen(pal.text().color())
        target = self.targets.get(key)
        label = SHORT[key]
        if changed and target:
            tl = TARGET_SHORT.get(target, "?") if not target.startswith("custom") else "…"
            p.drawText(r.adjusted(0, 0, 0, -r.height() * 0.35), Qt.AlignCenter, label)
            f.setBold(False)
            f.setPointSizeF(max(6.5, f.pointSizeF() * 0.75))
            p.setFont(f)
            p.drawText(r.adjusted(0, r.height() * 0.4, 0, 0), Qt.AlignCenter, "→ " + tl)
        else:
            p.drawText(r, Qt.AlignCenter, label)
        if key in self.macro_keys:
            dot = QRectF(r.right() - 12 * s, r.top() - 2 * s, 14 * s, 14 * s)
            p.setBrush(QColor("#e0a020"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(dot)
