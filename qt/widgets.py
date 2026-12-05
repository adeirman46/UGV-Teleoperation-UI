"""Custom-painted overlay widgets, ported from the Android views.

Colours keep the Android "#AARRGGBB" notation, which QColor reads the same way.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget


def make_pen(color: str, width: float) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    return pen


def draw_text_centered(p: QPainter, x: float, baseline: float, text: str) -> None:
    """Android Canvas.drawText with Paint.Align.CENTER: x is the centre, y the baseline."""
    width = QFontMetricsF(p.font()).horizontalAdvance(text)
    p.drawText(QPointF(x - width / 2, baseline), text)


def clamp(value, low, high):
    return max(low, min(high, value))


class AvionicsView(QWidget):
    """Artificial horizon (left) and compass (right). Port of AvionicsView.kt."""

    # AvionicsView.kt draws with raw pixel constants that were tuned on the phone, where
    # min(w/2, h)/2 came out at ~151 px. Scale every constant by the same ratio here.
    _REF_HALF = 151.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._pitch = 0.0
        self._roll = 0.0
        self._heading = 0.0

    def set_instrument_data(self, pitch: float, roll: float, heading: float) -> None:
        self._pitch, self._roll, self._heading = pitch, roll, heading
        self.update()

    def _dial(self, p: QPainter, cx: float, cy: float, radius: float, white: QPen) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#4D000000"))
        p.drawEllipse(QPointF(cx, cy), radius, radius)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(white)
        p.drawEllipse(QPointF(cx, cy), radius, radius)

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        half = min(w / 2, h) / 2
        k = half / self._REF_HALF
        radius = half - 10 * k
        cx1, cy1 = w / 4, h / 2          # horizon centre (left)
        cx2, cy2 = 3 * w / 4, h / 2      # compass centre (right)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        font.setPixelSize(max(1, round(18 * k)))
        p.setFont(font)
        white = make_pen("#FFFFFF", 2 * k)

        # 1. Artificial horizon
        self._dial(p, cx1, cy1, radius, white)
        p.save()
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx1, cy1), radius, radius)
        p.setClipPath(clip)
        p.translate(cx1, cy1)
        p.rotate(self._roll)
        p.translate(0, self._pitch * 2 * k)
        p.setPen(white)
        for i in range(-4, 5):
            if i == 0:
                p.drawLine(QPointF(-radius, 0), QPointF(radius, 0))
                continue
            y = i * 20 * k
            line_w = (20 if abs(i) % 2 == 0 else 10) * k
            p.drawLine(QPointF(-line_w, y), QPointF(line_w, y))
            if abs(i) % 2 == 0:
                label = str(abs(i) * 10)
                draw_text_centered(p, -line_w - 15 * k, y + 6 * k, label)
                draw_text_centered(p, line_w + 15 * k, y + 6 * k, label)
        p.restore()

        # Fixed aircraft symbol
        p.setPen(make_pen("#00FF00", 3 * k))
        p.drawLine(QPointF(cx1 - 20 * k, cy1), QPointF(cx1 - 5 * k, cy1))
        p.drawLine(QPointF(cx1 + 5 * k, cy1), QPointF(cx1 + 20 * k, cy1))
        p.drawLine(QPointF(cx1, cy1 - 5 * k), QPointF(cx1, cy1 + 5 * k))

        # 2. Compass
        self._dial(p, cx2, cy2, radius, white)
        p.save()
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx2, cy2), radius, radius)
        p.setClipPath(clip)
        p.translate(cx2, cy2)
        p.rotate(-self._heading)
        p.setPen(white)
        for i in range(0, 360, 30):
            p.drawLine(QPointF(0, -radius), QPointF(0, -radius + 8 * k))
            if i % 90 == 0:
                draw_text_centered(p, 0, -radius + 28 * k, "NESW"[i // 90])
            else:
                draw_text_centered(p, 0, -radius + 25 * k, str(i // 10))
            p.rotate(30)
        p.restore()

        # Red needle
        needle = QPainterPath()
        needle.moveTo(cx2, cy2 - radius - 2 * k)
        needle.lineTo(cx2 - 8 * k, cy2 - radius + 15 * k)
        needle.lineTo(cx2 + 8 * k, cy2 - radius + 15 * k)
        needle.closeSubpath()
        p.fillPath(needle, QColor("#FF0000"))
        p.end()


class JoystickView(QWidget):
    """On-screen joystick. Emits moved(throttle, steering), both in -100..100.

    Port of JoystickView.kt; drag with the mouse (or a touchscreen).
    """

    moved = Signal(int, int)

    _REF_BASE = 210.0  # base radius in px on the phone; scales the stroke widths

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False
        self._center = QPointF()
        self._hat = QPointF()
        self._base = 1.0
        self._hat_r = 1.0

    def resizeEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        self._center = QPointF(w / 2, h / 2)
        self._base = max(1.0, min(w, h) / 2 * 0.85)
        self._hat_r = self._base * 0.38
        self._hat = QPointF(self._center)

    def paintEvent(self, _event) -> None:
        k = self._base / self._REF_BASE
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#55222222"))
        p.drawEllipse(self._center, self._base, self._base)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(make_pen("#8800E5FF", 4 * k))
        p.drawEllipse(self._center, self._base, self._base)
        p.drawEllipse(self._center, self._base * 0.5, self._base * 0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#CC00B0FF"))
        p.drawEllipse(self._hat, self._hat_r, self._hat_r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(make_pen("#FFFFFF", 3 * k))
        p.drawEllipse(self._hat, self._hat_r, self._hat_r)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._active = True
            self._move_hat(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self._active:
            self._move_hat(event.position())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._active:
            self.reset()

    def reset(self) -> None:
        self._active = False
        self._hat = QPointF(self._center)
        self.moved.emit(0, 0)
        self.update()

    def _move_hat(self, pos: QPointF) -> None:
        dx = pos.x() - self._center.x()
        dy = pos.y() - self._center.y()
        if math.hypot(dx, dy) < self._base:
            self._hat = QPointF(pos)
        else:
            angle = math.atan2(dy, dx)
            self._hat = QPointF(self._center.x() + math.cos(angle) * self._base,
                                self._center.y() + math.sin(angle) * self._base)
        steering = clamp(int((self._hat.x() - self._center.x()) / self._base * 100), -100, 100)
        throttle = clamp(int(-((self._hat.y() - self._center.y()) / self._base) * 100), -100, 100)
        self.moved.emit(throttle, steering)
        self.update()


class RoundButton(QWidget):
    """Round blue button (fire / switch camera), like bg_circle_blue on Android."""

    pressed = Signal()
    released = Signal()
    clicked = Signal()

    def __init__(self, tooltip: str = "", parent=None):
        super().__init__(parent)
        self._down = False
        self._dimmed = False
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_dimmed(self, dimmed: bool) -> None:
        self._dimmed = dimmed
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(0.7 if self._dimmed else 1.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#CC00B0FF"))
        p.drawEllipse(QRectF(self.rect()))
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._down = True
            self.pressed.emit()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._down:
            self._down = False
            self.released.emit()
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()


class Crosshair(QWidget):
    """Centre-screen crosshair (ic_crosshair.xml, 48x48 viewport)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = min(self.width(), self.height()) / 48
        p.scale(s, s)
        p.setPen(make_pen("#8000E5FF", 2))
        p.drawEllipse(QPointF(24, 24), 18, 18)
        p.setPen(make_pen("#00E5FF", 2))
        p.drawEllipse(QPointF(24, 24), 1, 1)
        for x1, y1, x2, y2 in ((24, 6, 24, 16), (24, 32, 24, 42), (6, 24, 16, 24), (32, 24, 42, 24)):
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        p.end()


# Material icons (Apache 2.0), same path data as the Android drawables.
ICON_MY_LOCATION = (
    "M12,8c-2.21,0 -4,1.79 -4,4s1.79,4 4,4 4,-1.79 4,-4 -1.79,-4 -4,-4zM20.94,11c-0.46,-4.17 "
    "-3.77,-7.48 -7.94,-7.94L13,1h-2v2.06C6.83,3.52 3.52,6.83 3.06,11L1,11v2h2.06c0.46,4.17 "
    "3.77,7.48 7.94,7.94L11,23h2v-2.06c4.17,-0.46 7.48,-3.77 7.94,-7.94L23,13v-2h-2.06zM12,19c-3.87,"
    "0 -7,-3.13 -7,-7s3.13,-7 7,-7 7,3.13 7,7 -3.13,7 -7,7z"
)
ICON_LAYERS = (
    "M11.99,18.54l-7.37,-5.73L3,14.07l9,7 9,-7 -1.63,-1.27 -7.38,5.74zM12,16l7.36,-5.73L21,9l-9,-7 "
    "-9,7 1.63,1.27L12,16z"
)


class MapIconButton(QAbstractButton):
    """Small dark rounded button with a white icon, used inside the map (bg_map_button)."""

    def __init__(self, path_data: str, tooltip: str, parent=None):
        super().__init__(parent)
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
               f'<path fill="#FFFFFF" d="{path_data}"/></svg>')
        self._icon = QSvgRenderer(QByteArray(svg.encode()), self)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        corner = r.width() * 8 / 32   # 8 dp corners on a 32 dp button
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#99000000"))
        p.drawRoundedRect(r, corner, corner)
        if self.isDown():
            p.setBrush(QColor("#40FFFFFF"))
            p.drawRoundedRect(r, corner, corner)
        pad = r.width() * 6 / 32      # 6 dp padding
        self._icon.render(p, r.adjusted(pad, pad, -pad, -pad))
        p.end()


class Toast(QLabel):
    """Short message near the bottom of the window, like an Android Toast."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, scale: float, long: bool = False) -> None:
        self.setText(text)
        self.setStyleSheet(
            f"background: rgba(50, 50, 50, 230); color: white; border-radius: {round(16 * scale)}px;"
            f"padding: {round(8 * scale)}px {round(16 * scale)}px; font-size: {round(14 * scale)}px;"
        )
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - round(72 * scale))
        self.show()
        self.raise_()
        self._timer.start(3500 if long else 2000)
