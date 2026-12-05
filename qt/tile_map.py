"""Small slippy-map widget (Esri satellite / OpenStreetMap tiles), replacing osmdroid.

Drag to pan, mouse wheel or double-click to zoom. Tiles are cached on disk
(~/.cache/PindadUGV/teleop-qt/tiles) so areas you have already seen load offline.
"""
from __future__ import annotations

import math
import os
import time
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QWidget

from widgets import clamp, make_pen

TILE = 256
MAX_LAT = 85.05112878
MIN_ZOOM = 2
USER_AGENT = b"UGV-Teleop-Qt/1.0"

LAYERS = {
    # Esri World Imagery, same source as the Android app. Esri orders the path z/y/x.
    "sat": {"max_zoom": 19, "attribution": "Imagery © Esri", "attribution_color": "#FFFFFF"},
    # OpenStreetMap France style
    "street": {"max_zoom": 20, "attribution": "© OpenStreetMap contributors", "attribution_color": "#444444"},
}


def tile_url(layer: str, z: int, x: int, y: int) -> str:
    if layer == "sat":
        return f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
    return f"https://{'abc'[(x + y) % 3]}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png"


def to_world(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Lat/lon -> Web Mercator pixel coordinates at this zoom."""
    size = TILE * (1 << zoom)
    s = math.sin(math.radians(clamp(lat, -MAX_LAT, MAX_LAT)))
    x = (lon + 180.0) / 360.0 * size
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * size
    return x, y


def from_world(x: float, y: float, zoom: int) -> tuple[float, float]:
    size = TILE * (1 << zoom)
    lon = x / size * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / size))))
    return lat, lon


class TileMap(QWidget):
    MAX_PENDING = 48      # concurrent tile downloads
    MEM_TILES = 300       # decoded tiles kept in memory
    RETRY_AFTER_S = 15    # wait before re-requesting a tile that failed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer = "sat"
        self.zoom = 18
        self.lat, self.lon = 0.0, 0.0
        self.corner_radius = 0.0
        self.ui_scale = 1.0
        self.vehicle: tuple[float, float, float] | None = None  # lat, lon, accuracy (m)
        self.heading = 0.0

        self._tiles: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._pending: dict[tuple, QNetworkReply] = {}
        self._failed: dict[tuple, float] = {}
        self._drag_from: QPointF | None = None
        self._wheel_acc = 0

        self._nam = QNetworkAccessManager(self)
        cache_root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        disk = QNetworkDiskCache(self)
        disk.setCacheDirectory(os.path.join(cache_root, "tiles"))
        disk.setMaximumCacheSize(256 * 1024 * 1024)
        self._nam.setCache(disk)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    # ---------- public API ----------

    def set_layer(self, layer: str) -> None:
        self.layer = layer if layer in LAYERS else "sat"
        self.zoom = min(self.zoom, LAYERS[self.layer]["max_zoom"])
        self.update()

    def set_center(self, lat: float, lon: float) -> None:
        self.lat = clamp(lat, -MAX_LAT, MAX_LAT)
        self.lon = (lon + 180.0) % 360.0 - 180.0
        self.update()

    def set_zoom(self, zoom: int) -> None:
        self.zoom = int(clamp(zoom, MIN_ZOOM, LAYERS[self.layer]["max_zoom"]))
        self.update()

    def set_vehicle(self, lat: float, lon: float, accuracy_m: float) -> None:
        self.vehicle = (lat, lon, accuracy_m)
        self.update()

    def set_heading(self, heading: float) -> None:
        self.heading = heading
        if self.vehicle is not None and self.isVisible():
            self.update()

    # ---------- tiles ----------

    def _cached(self, key: tuple) -> QPixmap | None:
        pix = self._tiles.get(key)
        if pix is not None:
            self._tiles.move_to_end(key)
        return pix

    def _request(self, key: tuple) -> None:
        if key in self._pending or len(self._pending) >= self.MAX_PENDING:
            return
        failed_at = self._failed.get(key)
        if failed_at is not None and time.monotonic() - failed_at < self.RETRY_AFTER_S:
            return
        req = QNetworkRequest(QUrl(tile_url(*key)))
        req.setRawHeader(b"User-Agent", USER_AGENT)
        req.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QNetworkRequest.CacheLoadControl.PreferCache)
        reply = self._nam.get(req)
        self._pending[key] = reply
        reply.finished.connect(lambda: self._on_reply(key, reply))

    def _on_reply(self, key: tuple, reply: QNetworkReply) -> None:
        self._pending.pop(key, None)
        pix = QPixmap()
        if reply.error() == QNetworkReply.NetworkError.NoError and pix.loadFromData(reply.readAll()):
            self._tiles[key] = pix
            self._failed.pop(key, None)
            while len(self._tiles) > self.MEM_TILES:
                self._tiles.popitem(last=False)
            self.update()
        else:
            self._failed[key] = time.monotonic()
        reply.deleteLater()

    def _draw_from_parent(self, p: QPainter, key: tuple, dest: QRectF) -> None:
        """While a tile loads, stretch a lower-zoom tile we already have."""
        layer, z, x, y = key
        for d in range(1, 6):
            if z - d < 0:
                return
            parent = self._tiles.get((layer, z - d, x >> d, y >> d))
            if parent is None:
                continue
            part = parent.width() / (1 << d)
            src = QRectF((x - ((x >> d) << d)) * part, (y - ((y >> d) << d)) * part, part, part)
            p.drawPixmap(dest, parent, src)
            return

    # ---------- painting ----------

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.corner_radius > 0:
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), self.corner_radius, self.corner_radius)
            p.setClipPath(clip)
        p.fillRect(self.rect(), QColor("#1A1A1A"))

        z = self.zoom
        n = 1 << z
        cx, cy = to_world(self.lat, self.lon, z)
        ox, oy = round(cx - w / 2), round(cy - h / 2)
        for ty in range(max(0, oy // TILE), min(n - 1, (oy + h) // TILE) + 1):
            for tx in range(ox // TILE, (ox + w) // TILE + 1):
                key = (self.layer, z, tx % n, ty)
                dest = QRectF(tx * TILE - ox, ty * TILE - oy, TILE, TILE)
                pix = self._cached(key)
                if pix is not None:
                    p.drawPixmap(dest, pix, QRectF(pix.rect()))
                else:
                    self._request(key)
                    self._draw_from_parent(p, key, dest)

        self._draw_vehicle(p, ox, oy)
        self._draw_attribution(p)
        p.end()

    def _draw_vehicle(self, p: QPainter, ox: float, oy: float) -> None:
        if self.vehicle is None:
            return
        lat, lon, accuracy = self.vehicle
        wx, wy = to_world(lat, lon, self.zoom)
        x, y = wx - ox, wy - oy
        r = 9 * self.ui_scale            # 24 px on the phone is ~9 dp
        k = r / 24

        meters_per_px = 156543.03392 * math.cos(math.radians(lat)) / (1 << self.zoom)
        accuracy_px = accuracy / meters_per_px if meters_per_px > 0 else 0
        if accuracy_px > r:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#3300FF00"))
            p.drawEllipse(QPointF(x, y), accuracy_px, accuracy_px)

        p.setBrush(QColor("#00FF00"))
        p.setPen(make_pen("#000000", 4 * k))
        p.drawEllipse(QPointF(x, y), r, r)

        p.save()
        p.translate(x, y)
        p.rotate(self.heading)
        arrow = QPainterPath()
        arrow.moveTo(0, -r - 12 * k)
        arrow.lineTo(-10 * k, -2 * k)
        arrow.lineTo(10 * k, -2 * k)
        arrow.closeSubpath()
        p.fillPath(arrow, QColor("#000000"))
        p.restore()

    def _draw_attribution(self, p: QPainter) -> None:
        info = LAYERS[self.layer]
        font = QFont(p.font())
        font.setPixelSize(max(8, round(9 * self.ui_scale)))
        p.setFont(font)
        p.setPen(QColor(info["attribution_color"]))
        p.drawText(QPointF(round(8 * self.ui_scale), self.height() - round(6 * self.ui_scale)), info["attribution"])

    # ---------- mouse ----------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is None:
            return
        delta = event.position() - self._drag_from
        self._drag_from = event.position()
        cx, cy = to_world(self.lat, self.lon, self.zoom)
        self.set_center(*from_world(cx - delta.x(), cy - delta.y(), self.zoom))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event) -> None:
        self._zoom_at(event.position(), +1)

    def wheelEvent(self, event) -> None:
        self._wheel_acc += event.angleDelta().y()
        while abs(self._wheel_acc) >= 120:
            step = 1 if self._wheel_acc > 0 else -1
            self._wheel_acc -= step * 120
            self._zoom_at(event.position(), step)
        event.accept()

    def _zoom_at(self, pos: QPointF, step: int) -> None:
        """Zoom one level, keeping the point under the cursor where it is."""
        new_zoom = int(clamp(self.zoom + step, MIN_ZOOM, LAYERS[self.layer]["max_zoom"]))
        if new_zoom == self.zoom:
            return
        w, h = self.width(), self.height()
        cx, cy = to_world(self.lat, self.lon, self.zoom)
        lat, lon = from_world(cx - w / 2 + pos.x(), cy - h / 2 + pos.y(), self.zoom)
        nx, ny = to_world(lat, lon, new_zoom)
        self.zoom = new_zoom
        self.set_center(*from_world(nx - pos.x() + w / 2, ny - pos.y() + h / 2, new_zoom))
