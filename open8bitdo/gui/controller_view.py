"""Drawings of the Ultimate 2 (front and back) in the colours of the connected edition. Each remappable button is
clickable and shows what it's mapped to when that differs from the factory layout.

Layout traced from the real controller (all six centre buttons, the L4/R4 buttons under the triggers and the PL/PR
paddles); coordinates are on a 960 × 740 canvas.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .. import buttons

W, H = 960.0, 740.0


@dataclass(frozen=True)
class Palette:
    body_top: str
    body_bottom: str
    button: str
    button_dark: str
    glyph: str
    face_glyph: str
    stick_ring: str
    trim: str


PALETTES = {
    2: Palette("#a8402f", "#6a2219", "#5c2a21", "#3a1a14", "#e9c9a8", "#f3a73f", "#caa45c", "#3b1b15"),  # Wuchang
    3: Palette("#3b3f73", "#1f2145", "#2b2d55", "#181a35", "#d9dcff", "#f1d58a", "#9aa4ff", "#15162e"),  # Evernight
    4: Palette("#5f9fd8", "#2f6aa8", "#2f5f94", "#1f416a", "#eaf4ff", "#ffffff", "#bfe2ff", "#1c3a5e"),  # Clear Blue
    0: Palette("#4a4d55", "#26282d", "#34363c", "#1d1e22", "#e6e6ea", "#f0f0f0", "#8a8d96", "#17181b"),  # standard
}
FACE_COLORS = {"a": None, "b": None, "x": None, "y": None}

# key -> (shape, cx, cy, w, h); shape: "circle" (w = radius), "pill", "rect", "dpad", "trigger", "bumper", "paddle"
FRONT = {
    "lb": ("bumper", 200, 62, 200, 40), "rb": ("bumper", 760, 62, 200, 40),
    "l3": ("stick", 192, 232, 62, 0), "r3": ("stick", 610, 372, 62, 0),
    "up": ("dpad_up", 345, 333, 0, 0), "down": ("dpad_down", 345, 417, 0, 0),
    "left": ("dpad_left", 303, 375, 0, 0), "right": ("dpad_right", 387, 375, 0, 0),
    "y": ("circle", 757, 156, 33, 0), "x": ("circle", 690, 222, 33, 0),
    "b": ("circle", 824, 222, 33, 0), "a": ("circle", 757, 289, 33, 0),
    "view": ("circle", 352, 140, 21, 0), "home": ("circle", 481, 137, 27, 0), "menu": ("circle", 607, 140, 21, 0),
    "capture": ("circle", 420, 213, 21, 0), "star": ("circle", 543, 213, 21, 0),
    "profile": ("pill", 481, 294, 48, 24),
}
BACK = {   # seen from behind: the controller's right side is on the left
    "rt": ("trigger", 210, 92, 190, 92), "lt": ("trigger", 750, 92, 190, 92),
    "r4": ("pill", 335, 178, 120, 52), "l4": ("pill", 625, 178, 120, 52),
    "pr": ("paddle", 262, 380, 130, 170), "pl": ("paddle", 698, 380, 130, 170),
}
LABELS = {"a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT", "l3": "L3",
          "r3": "R3", "view": "", "menu": "", "home": "", "star": "★", "capture": "", "profile": "",
          "up": "", "down": "", "left": "", "right": "", "pl": "PL", "pr": "PR", "l4": "L4", "r4": "R4"}
FIXED = {"home": "Home: not remappable (8BitDo's software doesn't offer it either)",
         "star": "★ Star: not remappable (8BitDo's software doesn't offer it either); it sets turbo on the controller",
         "capture": "Square button: not part of the button mapping",
         "profile": "Profile: switches between the controller's three profiles and its built-in layout"}
SHORT_TARGET = {"none": "off", "view": "View", "menu": "Menu", "home": "Home", "up": "↑", "down": "↓", "left": "←",
                "right": "→", "turbo": "Turbo", "auto_turbo": "Auto", "screenshot": "Shot", "star": "★"}


def body_path(back: bool = False) -> QPainterPath:
    """Controller silhouette (symmetric, so the same for front and back)."""
    p = QPainterPath(QPointF(300, 52))
    p.cubicTo(380, 44, 580, 44, 660, 52)
    for c1, c2, end in (((760, 40), (850, 48), (882, 110)), ((925, 190), (950, 340), (948, 500)),
                        ((946, 620), (905, 712), (830, 712)), ((760, 712), (735, 640), (690, 560)),
                        ((660, 505), (610, 488), (480, 488)), ((350, 488), (300, 505), (270, 560)),
                        ((225, 640), (200, 712), (130, 712)), ((55, 712), (14, 620), (12, 500)),
                        ((10, 340), (35, 190), (78, 110)), ((110, 48), (200, 40), (300, 52))):
        p.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*end))
    p.closeSubpath()
    return p


class ControllerView(QWidget):
    clicked = Signal(str)

    def __init__(self, back: bool = False):
        super().__init__()
        self.back = back
        self.spots = BACK if back else FRONT
        self.targets: dict[str, str] = {}
        self.changed: set[str] = set()
        self.macro_keys: set[str] = set()
        self.selected: str | None = None
        self.hover: str | None = None
        self.edition = 0
        self.setMouseTracking(True)
        self.setMinimumSize(300, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(560, 430)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return int(w * H / W)

    # ---- state ----
    def set_state(self, targets, changed, macro_keys=frozenset(), edition=0):
        self.targets, self.changed, self.macro_keys = dict(targets), set(changed), set(macro_keys)
        self.edition = edition
        self.update()

    def select(self, key):
        self.selected = key if key in self.spots else None
        self.update()

    # ---- geometry ----
    def _xf(self):
        s = min(self.width() / W, self.height() / H)
        return s, (self.width() - W * s) / 2, (self.height() - H * s) / 2

    def _hit_rect(self, key) -> QRectF:
        shape, x, y, w, h = self.spots[key]
        if shape in ("circle", "stick"):
            r = w * 1.15
            return QRectF(x - r, y - r, 2 * r, 2 * r)
        if shape.startswith("dpad"):
            return QRectF(x - 26, y - 26, 52, 52)
        return QRectF(x - w / 2, y - h / 2, w, h)

    def _key_at(self, pos):
        s, ox, oy = self._xf()
        if s <= 0:
            return None
        pt = QPointF((pos.x() - ox) / s, (pos.y() - oy) / s)
        for key in self.spots:
            if self._hit_rect(key).contains(pt):
                return key
        return None

    def mouseMoveEvent(self, e):
        key = self._key_at(e.position())
        if key != self.hover:
            self.hover = key
            self.setCursor(Qt.PointingHandCursor if key and key not in FIXED else Qt.ArrowCursor)
            self.update()
        if key:
            QToolTip.showText(e.globalPosition().toPoint(), self._tip(key), self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def _tip(self, key):
        if key in FIXED:
            return FIXED[key]
        name = buttons.BY_KEY[key].label
        t = self.targets.get(key)
        tl = buttons.TARGET_LABELS.get(t, t) if t else "?"
        tip = f"{name}: {tl}" + ("" if key in self.changed else " (factory)")
        if key in self.macro_keys:
            tip += "\nA macro runs on this button"
        return tip + "\nClick to change"

    def mousePressEvent(self, e):
        key = self._key_at(e.position())
        if key and key not in FIXED:
            self.select(key)
            self.clicked.emit(key)

    # ---- painting ----
    def _px(self, canvas_px: float, screen_min: float = 12) -> int:
        """Font size in canvas units that is at least `screen_min` pixels on screen."""
        s = self._xf()[0] or 1
        return int(max(canvas_px, screen_min / s))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s, ox, oy = self._xf()
        p.translate(ox, oy)
        p.scale(s, s)
        pal = PALETTES.get(self.edition, PALETTES[0])
        body = body_path()
        # soft shadow
        p.save()
        p.translate(0, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawPath(body)
        p.restore()
        grad = QLinearGradient(0, 40, 0, 712)
        grad.setColorAt(0, QColor(pal.body_top))
        grad.setColorAt(1, QColor(pal.body_bottom))
        p.setBrush(grad)
        p.setPen(QPen(QColor(pal.trim), 3))
        p.drawPath(body)
        # top highlight
        hl = QLinearGradient(0, 50, 0, 260)
        hl.setColorAt(0, QColor(255, 255, 255, 40))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(hl)
        p.setPen(Qt.NoPen)
        p.drawPath(body)
        if self.back:
            self._paint_back_details(p, pal)
        else:
            self._paint_front_details(p, pal)
        order = sorted(self.spots, key=lambda k: self.spots[k][0] != "bumper")
        for key in order:
            self._paint_button(p, key, pal)
        for key in order:
            self._paint_callout(p, key)

    def _paint_front_details(self, p, pal):
        # recess around the left stick (gold ring on the Wuchang edition) and around the D-pad / right stick
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 45))
        p.drawEllipse(QPointF(345, 375), 92, 92)
        p.drawEllipse(QPointF(610, 372), 84, 84)
        ring = QColor(pal.stick_ring)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(ring, 12))
        p.drawEllipse(QPointF(192, 232), 82, 82)
        p.setPen(QPen(QColor(ring).darker(140), 2))
        p.drawEllipse(QPointF(192, 232), 89, 89)
        p.drawEllipse(QPointF(192, 232), 75, 75)
        # status LEDs: one between the middle buttons, three under Profile
        p.setPen(Qt.NoPen)
        for (x, y) in ((481, 213), (481, 352), (481, 372), (481, 392)):
            p.setBrush(QColor(120, 220, 230, 170))
            p.drawEllipse(QPointF(x, y), 4, 4)

    def _paint_back_details(self, p, pal):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawRoundedRect(QRectF(365, 215, 230, 100), 8, 8)    # label plate
        f = QFont(p.font())
        f.setBold(True)
        f.setPixelSize(self._px(24, 9))
        p.setFont(f)
        p.setPen(QColor(pal.glyph))
        p.drawText(QRectF(365, 220, 230, 90), Qt.AlignCenter, "8BitDo")
        # mode switch + charging pins
        p.setBrush(QColor(pal.button_dark))
        p.drawRoundedRect(QRectF(462, 358, 36, 18), 9, 9)
        p.setBrush(QColor("#d6a64a"))
        for x in (445, 480, 515):
            p.drawEllipse(QPointF(x, 412), 6, 6)

    def _button_brush(self, key, pal, center: QPointF, r: float):
        base = QColor(pal.button)
        if key in ("a", "b", "x", "y", "rt", "lt"):
            base = QColor(pal.button_dark)
        if key in ("l4", "r4") and self.edition == 2:
            base = QColor("#e2a234")
        g = QRadialGradient(QPointF(center.x() - r * 0.35, center.y() - r * 0.45), r * 1.6)
        g.setColorAt(0, base.lighter(150))
        g.setColorAt(0.55, base)
        g.setColorAt(1, base.darker(160))
        return QBrush(g)

    def _outline(self, key):
        if key == self.selected:
            return QPen(self.palette().highlight().color(), 6)
        if key == self.hover and key not in FIXED:
            return QPen(QColor(255, 255, 255, 200), 4)
        if key in self.changed:
            return QPen(self.palette().highlight().color().lighter(120), 4)
        return QPen(QColor(0, 0, 0, 110), 2)

    def _paint_button(self, p: QPainter, key, pal):
        shape, x, y, w, h = self.spots[key]
        c = QPointF(x, y)
        pen = self._outline(key)
        glyph = QColor(pal.face_glyph if key in ("a", "b", "x", "y") else pal.glyph)
        f = QFont(p.font())
        f.setBold(True)
        if shape in ("circle", "stick"):
            r = w
            if shape == "stick":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 70))
                p.drawEllipse(QPointF(x, y + 6), r + 4, r + 4)
            p.setBrush(self._button_brush(key, pal, c, r))
            p.setPen(pen)
            p.drawEllipse(c, r, r)
            if shape == "stick":
                p.setPen(QPen(QColor(0, 0, 0, 60), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, r * 0.72, r * 0.72)
            self._glyph(p, key, c, r, glyph, f)
        elif shape == "pill":
            rect = QRectF(x - w / 2, y - h / 2, w, h)
            p.setBrush(self._button_brush(key, pal, c, w / 2))
            p.setPen(pen)
            p.drawRoundedRect(rect, h / 2, h / 2)
            if LABELS.get(key):
                f.setPixelSize(self._px(h * 0.55, 11))
                p.setFont(f)
                p.setPen(QColor("#2a1608") if (key in ("l4", "r4") and self.edition == 2) else glyph)
                p.drawText(rect, Qt.AlignCenter, LABELS[key])
        elif shape.startswith("dpad"):
            self._paint_dpad_arm(p, key, pal, pen)
        else:
            rect = QRectF(x - w / 2, y - h / 2, w, h)
            path = QPainterPath()
            if shape == "trigger":
                path.addRoundedRect(rect, 26, 26)
            elif shape == "bumper":
                path.addRoundedRect(rect, h / 2, h / 2)
            else:   # paddle
                path.moveTo(rect.left() + 18, rect.top())
                path.lineTo(rect.right() - 10, rect.top() + 8)
                path.quadTo(rect.right(), rect.top() + 12, rect.right(), rect.top() + 30)
                path.lineTo(rect.right() - 8, rect.bottom() - 18)
                path.quadTo(rect.right() - 12, rect.bottom(), rect.right() - 32, rect.bottom())
                path.lineTo(rect.left() + 12, rect.bottom() - 10)
                path.quadTo(rect.left(), rect.bottom() - 16, rect.left(), rect.bottom() - 34)
                path.lineTo(rect.left(), rect.top() + 18)
                path.quadTo(rect.left(), rect.top(), rect.left() + 18, rect.top())
            g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            base = QColor(pal.button_dark if shape != "bumper" else pal.button)
            g.setColorAt(0, base.lighter(140))
            g.setColorAt(1, base.darker(130))
            p.setBrush(g)
            p.setPen(pen)
            p.drawPath(path)
            f.setPixelSize(self._px(min(h, 50) * 0.5 if shape != "paddle" else 30, 12))
            p.setFont(f)
            p.setPen(glyph)
            p.drawText(rect, Qt.AlignCenter, LABELS[key])

    def _paint_dpad_arm(self, p, key, pal, pen):
        cx, cy, arm, half = 345, 375, 64, 24
        rects = {"up": QRectF(cx - half, cy - arm - half + 10, 2 * half, arm),
                 "down": QRectF(cx - half, cy + half - 10, 2 * half, arm),
                 "left": QRectF(cx - arm - half + 10, cy - half, arm, 2 * half),
                 "right": QRectF(cx + half - 10, cy - half, arm, 2 * half)}
        r = rects[key]
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        base = QColor(pal.button_dark)
        g.setColorAt(0, base.lighter(150))
        g.setColorAt(1, base.darker(120))
        p.setBrush(g)
        p.setPen(pen)
        p.drawRoundedRect(r, 7, 7)
        # arrow
        c = r.center()
        tri = {"up": [(0, -9), (-8, 5), (8, 5)], "down": [(0, 9), (-8, -5), (8, -5)],
               "left": [(-9, 0), (5, -8), (5, 8)], "right": [(9, 0), (-5, -8), (-5, 8)]}[key]
        path = QPainterPath(QPointF(c.x() + tri[0][0], c.y() + tri[0][1]))
        for dx, dy in tri[1:]:
            path.lineTo(QPointF(c.x() + dx, c.y() + dy))
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.glyph).darker(115))
        p.drawPath(path)

    def _glyph(self, p, key, c, r, color, f):
        p.setPen(QPen(color, max(2.0, r * 0.12)))
        p.setBrush(Qt.NoBrush)
        if key == "view":        # two overlapping rectangles
            p.drawRect(QRectF(c.x() - r * 0.5, c.y() - r * 0.35, r * 0.6, r * 0.45))
            p.drawRect(QRectF(c.x() - r * 0.15, c.y() - r * 0.05, r * 0.6, r * 0.45))
        elif key == "menu":      # three lines
            for dy in (-0.32, 0, 0.32):
                p.drawLine(QPointF(c.x() - r * 0.45, c.y() + dy * r), QPointF(c.x() + r * 0.45, c.y() + dy * r))
        elif key == "home":      # ring
            p.setPen(QPen(color, r * 0.14))
            p.drawEllipse(c, r * 0.55, r * 0.55)
            f.setPixelSize(int(r * 0.55))
            p.setFont(f)
            p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignCenter, "8")
        elif key == "capture":   # square split diagonally
            sq = QRectF(c.x() - r * 0.45, c.y() - r * 0.45, r * 0.9, r * 0.9)
            p.drawRect(sq)
            tri = QPainterPath(sq.bottomLeft())
            tri.lineTo(sq.topLeft())
            tri.lineTo(sq.bottomRight())
            tri.closeSubpath()
            p.setBrush(color)
            p.drawPath(tri)
        else:
            text = LABELS.get(key, "")
            if text:
                f.setPixelSize(int(r * (0.95 if len(text) == 1 else 0.6)))
                p.setFont(f)
                p.setPen(color)
                p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignCenter, text)

    def _paint_callout(self, p: QPainter, key):
        """A badge next to remapped buttons ("→ A"), and a dot for buttons that run a macro."""
        if key in FIXED:
            return
        shape, x, y, w, h = self.spots[key]
        hr = self._hit_rect(key)
        acc = self.palette().highlight().color()
        if key in self.macro_keys:
            p.setPen(QPen(QColor("#2a1a00"), 2))
            p.setBrush(QColor("#f2b233"))
            d = self._px(10, 6)
            p.drawEllipse(QPointF(hr.right() - 4, hr.top() + 4), d, d)
        if key not in self.changed:
            return
        t = self.targets.get(key, "")
        text = "→ " + (SHORT_TARGET.get(t) or buttons.TARGET_LABELS.get(t, t).split(" ")[0] if not
                       t.startswith("custom") else "custom")
        f = QFont(p.font())
        f.setBold(True)
        f.setPixelSize(self._px(22, 12))
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(text) + f.pixelSize()
        th = f.pixelSize() * 1.55
        # place the badge below the button, nudged inside the canvas
        bx = min(max(hr.center().x() - tw / 2, 4), W - tw - 4)
        by = hr.bottom() + 6 if shape not in ("bumper", "trigger") else hr.bottom() + 4
        if by + th > H - 4:
            by = hr.top() - th - 6
        badge = QRectF(bx, by, tw, th)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRoundedRect(badge.translated(0, 3), th / 2, th / 2)
        p.setBrush(acc)
        p.drawRoundedRect(badge, th / 2, th / 2)
        p.setPen(self.palette().highlightedText().color())
        p.drawText(badge, Qt.AlignCenter, text)
