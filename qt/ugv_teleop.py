#!/usr/bin/env python3
"""Pindad UGV teleoperation UI: Qt (PySide6) desktop port of the Android app.

Speaks the same protocol as the phone app:
  video    WebRTC page served by MediaMTX at http://<ip>:8889/cctv/
  control  UDP <ip>:4210, one line per packet, 20 PWM channels (1000-2000 us)
             "V|ch1,...,ch20\\n"  virtual mode (on-screen joystick, buttons, camera drag)
             "R|ch1,...,ch20\\n"  remote mode (USB RC transmitter / gamepad)
  gateway  UDP <ip>:5005  {"action":"switch_gateway","provider":"starlink"|"4g"}

Start it with ../run-qt-dgx-spark.sh, which sets up the Python environment.
"""
from __future__ import annotations

import argparse
import ipaddress
import signal
import socket
import sys
import threading

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QKeySequence, QPalette, QShortcut
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView  # must be imported before QApplication exists
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

import gamepad as gp
from tile_map import TileMap
from widgets import (ICON_LAYERS, ICON_MY_LOCATION, AvionicsView, Crosshair, JoystickView, MapIconButton,
                     RoundButton, Toast, clamp)

UDP_PORT = 4210
GATEWAY_UDP_PORT = 5005
DEFAULT_IP = "100.95.163.23"
DEFAULT_MAP_CENTER = (-6.9267, 107.6450)   # map area shown before a position fix
TX_INTERVAL_MS = 30                        # resend period while the stick is held
CAM_SEND_INTERVAL_MS = 35                  # camera pan/tilt drag rate limit

GREEN, WHITE, BLUE = "#00FF00", "#FFFFFF", "#00B0FF"

# Stretch the MediaMTX <video> over the whole view (same CSS the Android app injects).
VIDEO_CSS_JS = """
(function() {
    var style = document.createElement('style');
    style.innerHTML = 'body, html { margin: 0; padding: 0; width: 100vw; height: 100vh; overflow: hidden; background: #000; }' +
                      'video { position: fixed; top: 0; left: 0; width: 100vw !important; height: 100vh !important; object-fit: fill !important; }';
    document.head.appendChild(style);
})();
"""

# Linux ABS code -> (Android axis id used for display order, label, rcChannels index).
# Labels and channel slots are exactly those of MainActivity.dispatchGenericMotionEvent.
AXES = {
    gp.ABS_X: (0, "CH1(X)", 0),
    gp.ABS_Y: (1, "CH2(Y)", 1),
    gp.ABS_Z: (11, "CH3(Z)", 2),
    gp.ABS_RX: (12, "CH4(RX)", 3),
    gp.ABS_RY: (13, "CH5(RY)", 4),
    gp.ABS_RZ: (14, "CH6(RZ)", 5),
    gp.ABS_HAT0X: (15, "HatX", 13),
    gp.ABS_HAT0Y: (16, "HatY", 14),
    gp.ABS_THROTTLE: (19, "CH7(Thr19)", 6),
    gp.ABS_RUDDER: (20, "CH8(Rud20)", 7),
    gp.ABS_WHEEL: (21, "CH13(Whl21)", 12),
    gp.ABS_GAS: (22, "CH14(Gas)", 10),
    gp.ABS_BRAKE: (23, "CH15(Brk)", 11),
}

BUTTON_NAMES = {
    gp.BTN_TL: "Switch L1 (SA/SB/SC)",
    gp.BTN_TR: "Switch R1 (SA/SB/SC)",
    gp.BTN_TL2: "Switch L2",
    gp.BTN_TR2: "Switch R2",
    gp.BTN_X: "Switch S1 (X)",
    gp.BTN_Y: "Switch S2 (Y)",
    gp.BTN_A: "Button A (Fire)",
    gp.BTN_B: "Button B",
    gp.BTN_C: "Button C",
    gp.BTN_Z: "Button Z",
    gp.BTN_DPAD_UP: "DPAD Up",
    gp.BTN_DPAD_DOWN: "DPAD Down",
    gp.BTN_DPAD_LEFT: "DPAD Left",
    gp.BTN_DPAD_RIGHT: "DPAD Right",
}


class UdpLink(QObject):
    """UDP sender. Host names are resolved off the GUI thread."""

    resolved = Signal(str, object)   # host, (family, address) or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sock: socket.socket | None = None
        self._family = None
        self._address: str | None = None
        self.resolved.connect(self._on_resolved)

    def connect_to(self, host: str) -> None:
        threading.Thread(target=self._resolve, args=(host,), daemon=True).start()

    def _resolve(self, host: str) -> None:
        try:
            family, _, _, _, sockaddr = socket.getaddrinfo(host, None, type=socket.SOCK_DGRAM)[0]
            self.resolved.emit(host, (family, sockaddr[0]))
        except OSError:
            self.resolved.emit(host, None)

    def _on_resolved(self, _host: str, result) -> None:
        if result is None:
            return
        family, address = result
        if self._sock is None or self._family != family:
            self.close()
            self._sock = socket.socket(family, socket.SOCK_DGRAM)
            self._sock.setblocking(False)
            self._family = family
        self._address = address

    def send(self, payload: str, port: int) -> None:
        if self._sock is None or self._address is None:
            return
        try:
            self._sock.sendto(payload.encode(), (self._address, port))
        except OSError:
            pass   # network down / unreachable: same as the Android app, keep going

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
        self._sock = None
        self._address = None


class CameraDragLayer(QWidget):
    """Transparent layer over the video. In virtual mode, dragging pans/tilts the camera."""

    dragged = Signal(int, int)   # dx, dy in pixels since the last emit

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False
        self._last = None
        self._last_send_ms = 0

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._active = True
            self._last = event.position()

    def mouseMoveEvent(self, event) -> None:
        if not self._active:
            return
        now = event.timestamp()
        if now - self._last_send_ms < CAM_SEND_INTERVAL_MS:
            return
        cur = event.position()
        dx, dy = int(cur.x() - self._last.x()), int(cur.y() - self._last.y())
        if dx or dy:
            self.dragged.emit(dx, dy)
            self._last = cur
            self._last_send_ms = now

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._active = False


class MainWindow(QWidget):
    def __init__(self, args: argparse.Namespace):
        super().__init__()
        self.setWindowTitle("Pindad-UGV Teleoperation")
        self.setMinimumSize(900, 500)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#000000"))
        self.setPalette(pal)
        self.setAutoFillBackground(True)

        self.settings = QSettings()
        self.forced_scale = args.scale
        self.scale = 1.0

        # ---- state (mirrors MainActivity) ----
        self.control_mode = "remote"
        self.active_gear = "N"
        self.rc_channels = [1500.0] * 20
        self.cam_state_pwm = 1000
        self.fire_state_pwm = 1000
        self.cam_pan_pwm = 1500
        self.cam_tilt_pwm = 1500
        self.last_throttle = 0
        self.last_steering = 0
        self.held = False
        self.current_heading = 0.0
        self.ugv_point: tuple[float, float] | None = None
        self.map_open = False

        self.udp = UdpLink(self)
        self.udp.resolved.connect(self._on_resolved)
        self.tx_timer = QTimer(self)
        self.tx_timer.setInterval(TX_INTERVAL_MS)
        self.tx_timer.timeout.connect(self._tx_tick)

        # ---- widgets, bottom to top ----
        self.video = QWebEngineView(self)
        self.video.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.video.page().setBackgroundColor(QColor("#000000"))
        self.video.page().profile().setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
        self.video.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        self.video.loadFinished.connect(self._on_video_loaded)
        self.video.setHtml("<html><body style='background:#000'></body></html>")

        self.cam_layer = CameraDragLayer(self)
        self.cam_layer.dragged.connect(self._on_cam_drag)
        self.crosshair = Crosshair(self)

        self.top_bar = QFrame(self)
        self.top_bar.setObjectName("topBar")
        bar = QHBoxLayout(self.top_bar)
        self.ip_edit = QLineEdit(args.ip or self.settings.value("ip", DEFAULT_IP), self.top_bar)
        self.ip_edit.setPlaceholderText("IP Tailscale")
        edit_pal = self.ip_edit.palette()
        edit_pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#AAAAAA"))
        self.ip_edit.setPalette(edit_pal)
        self.ip_edit.returnPressed.connect(self._on_connect_clicked)
        self.btn_connect = QPushButton("CONNECT", self.top_bar)
        self.btn_connect.clicked.connect(self._on_connect_clicked)
        bar.addWidget(self.ip_edit)
        bar.addWidget(self.btn_connect)

        self.status_label = QLabel("DISCONNECTED", self)

        self.btn_open_map = QPushButton("MAPS", self)
        self.btn_modem4g = QPushButton("MODEM 4G", self)
        self.btn_starlink = QPushButton("STARLINK", self)
        self.btn_mode = QPushButton("MODE: REMOTE", self)
        self._overlay_colors = {self.btn_open_map: WHITE, self.btn_modem4g: GREEN,
                                self.btn_starlink: WHITE, self.btn_mode: GREEN}
        self.btn_open_map.clicked.connect(lambda: self._set_map_open(True))
        self.btn_modem4g.clicked.connect(lambda: self._on_gateway("4g"))
        self.btn_starlink.clicked.connect(lambda: self._on_gateway("starlink"))
        self.btn_mode.clicked.connect(self._on_mode_clicked)

        self.map = TileMap(self)
        self.map.set_layer(str(self.settings.value("map_layer", "sat")))
        self.map.set_zoom(18)
        self.map.set_center(*DEFAULT_MAP_CENTER)
        self.map.hide()
        self.btn_close_map = QPushButton("X", self.map)
        self.btn_close_map.clicked.connect(lambda: self._set_map_open(False))
        self.btn_map_me = MapIconButton(ICON_MY_LOCATION, "Center on my position", self.map)
        self.btn_map_me.clicked.connect(self._center_on_me)
        self.btn_map_layer = MapIconButton(ICON_LAYERS, "Satellite or street map", self.map)
        self.btn_map_layer.clicked.connect(self._toggle_map_layer)

        self.avionics = AvionicsView(self)

        self.gear_buttons: dict[str, QPushButton] = {}
        for gear in "PRND":
            btn = QPushButton(gear, self)
            btn.clicked.connect(lambda _=False, g=gear: self._on_gear_clicked(g))
            self.gear_buttons[gear] = btn

        self.joystick = JoystickView(self)
        self.joystick.moved.connect(self._on_virtual_joystick)

        self.btn_fire = RoundButton("Fire (virtual mode)", self)
        self.btn_fire.pressed.connect(self._on_fire_pressed)
        self.btn_fire.released.connect(self._on_fire_released)
        self.btn_switch_cam = RoundButton("Switch camera (virtual mode)", self)
        self.btn_switch_cam.clicked.connect(self._on_switch_cam)

        self.debug_label = QLabel("Remote Debug: (Belum ada input)", self)
        self.debug_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.debug_label.setWordWrap(True)

        self.toast = Toast(self)

        self._update_gear_ui("N")
        self._apply_mode_input()

        QShortcut(QKeySequence(Qt.Key.Key_F11), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._leave_fullscreen)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)

        # ---- RC transmitter / gamepad ----
        self.joy = gp.LinuxJoystick(args.joystick, self)
        self.joy.axes_changed.connect(self._on_gamepad_axes)
        self.joy.button_changed.connect(self._on_gamepad_button)
        self.joy.connected.connect(lambda _p, name: self._toast(f"Gamepad connected: {name}"))
        self.joy.disconnected.connect(lambda _p: self._toast("Gamepad disconnected"))
        self.joy.start()

        # ---- position for the map marker (system location service) ----
        self.position_source = None
        self._start_location_updates()

    # ================= scaling & layout =================

    def dp(self, value: float) -> int:
        return round(value * self.scale)

    def _compute_scale(self) -> float:
        if self.forced_scale:
            return self.forced_scale
        # 1 dp == 1 px on a 1280x640 window, growing with the window (1.5 at 1920x1080).
        return clamp(min(self.width() / 1280, self.height() / 640), 1.0, 4.0)

    def _overlay_style(self, color: str) -> str:
        d = self.dp
        return (f"QPushButton {{ background: rgba(0,0,0,128); color: {color}; border: none;"
                f" border-radius: {d(4)}px; padding: {d(8)}px {d(12)}px; font-size: {d(12)}px; font-weight: 600; }}"
                "QPushButton:pressed { background: rgba(255,255,255,70); }")

    def _set_overlay_color(self, btn: QPushButton, color: str) -> None:
        self._overlay_colors[btn] = color
        btn.setStyleSheet(self._overlay_style(color))

    def _restyle(self) -> None:
        d = self.dp
        self.top_bar.setStyleSheet("QFrame#topBar { background: rgba(0,0,0,128); }")
        self.top_bar.layout().setContentsMargins(d(4), d(4), d(4), d(4))
        self.top_bar.layout().setSpacing(d(4))
        self.ip_edit.setFixedWidth(d(120))
        self.ip_edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: white; border: none; border-bottom: {max(1, d(1))}px solid #AAAAAA;"
            f" font-size: {d(14)}px; padding: {d(6)}px {d(2)}px; selection-background-color: #00B0FF; }}"
            f"QLineEdit:focus {{ border-bottom: {max(2, d(2))}px solid #00B0FF; }}")
        self.btn_connect.setStyleSheet(
            f"QPushButton {{ background: #D6D7D7; color: black; border: none; border-radius: {d(2)}px;"
            f" padding: {d(8)}px {d(16)}px; font-size: {d(14)}px; font-weight: 600; }}"
            "QPushButton:pressed { background: #BDBDBD; }")
        self.status_label.setStyleSheet(f"color: {GREEN}; font-size: {d(14)}px; font-weight: bold; background: transparent;")
        for btn, color in self._overlay_colors.items():
            btn.setStyleSheet(self._overlay_style(color))
        self.btn_close_map.setStyleSheet(
            f"QPushButton {{ background: rgba(0,0,0,153); color: white; border: none; border-radius: {d(4)}px;"
            f" font-size: {d(12)}px; font-weight: bold; padding: 0; }}"
            "QPushButton:pressed { background: rgba(255,255,255,70); }")
        self.map.corner_radius = d(12)
        self.map.ui_scale = self.scale
        self._update_gear_ui(self.active_gear)
        self.debug_label.setStyleSheet(f"color: #00FFFF; background: rgba(0,0,0,221); font-size: {d(12)}px;")
        self.debug_label.setContentsMargins(d(4), d(4), d(4), d(4))

    def resizeEvent(self, _event) -> None:
        new_scale = self._compute_scale()
        if abs(new_scale - self.scale) > 0.01 or not hasattr(self, "_styled"):
            self.scale = new_scale
            self._styled = True
            self._restyle()
        self._relayout()

    def _relayout(self) -> None:
        d = self.dp
        W, H = self.width(), self.height()
        self.video.setGeometry(0, 0, W, H)
        self.cam_layer.setGeometry(0, 0, W, H)
        cs = d(56)
        self.crosshair.setGeometry((W - cs) // 2, (H - cs) // 2, cs, cs)

        # Top-left: IP bar and status
        self.top_bar.adjustSize()
        self.top_bar.move(0, 0)
        tb = self.top_bar.geometry()
        self.status_label.adjustSize()
        self.status_label.move(tb.right() + 1 + d(12), tb.center().y() - self.status_label.height() // 2)
        below_bar = tb.bottom() + 1

        for btn in (self.btn_open_map, self.btn_mode, self.btn_modem4g, self.btn_starlink):
            btn.adjustSize()
        if self.map_open:
            # Map card where MAPS was; the gateway/mode buttons move below it so they stay reachable.
            self.map.setGeometry(d(8), below_bar, d(220), d(130))
            x, y = d(8), self.map.geometry().bottom() + 1 + d(8)
            for btn in (self.btn_modem4g, self.btn_starlink, self.btn_mode):
                btn.move(x, y)
                x += btn.width() + d(8)
        else:
            self.btn_open_map.move(d(8), below_bar + d(8))
            self.btn_mode.move(self.btn_open_map.geometry().right() + 1 + d(8), below_bar + d(8))
            y = self.btn_open_map.geometry().bottom() + 1 + d(8)
            self.btn_modem4g.move(d(8), y)
            self.btn_starlink.move(self.btn_modem4g.geometry().right() + 1 + d(8), y)

        mw, mh, b = d(220), d(130), d(32)
        self.btn_close_map.setGeometry(mw - d(4) - b, d(4), b, b)
        self.btn_map_me.setGeometry(mw - d(4) - b, mh - d(40) - b, b, b)
        self.btn_map_layer.setGeometry(mw - d(4) - b, mh - d(4) - b, b, b)

        # Top-right: instruments with the P R N D row centred underneath
        av_w, av_h = d(220), d(110)
        self.avionics.setGeometry(W - av_w, 0, av_w, av_h)
        g, gap = d(36), d(6)
        gx = W - av_w + (av_w - (4 * g + 3 * gap)) // 2
        for i, gear in enumerate("PRND"):
            self.gear_buttons[gear].setGeometry(gx + i * (g + gap), av_h + d(4), g, g)

        # Bottom: joystick left, fire + camera switch right
        js = d(180)
        self.joystick.setGeometry(d(24), H - d(32) - js, js, js)
        f = d(90)
        self.btn_fire.setGeometry(W - d(36) - f, H - d(120) - f, f, f)
        c = d(65)
        self.btn_switch_cam.setGeometry(W - d(50) - c, H - d(35) - c, c, c)
        self._layout_debug_label()

    def _layout_debug_label(self) -> None:
        W, H = self.width(), self.height()
        h = self.debug_label.heightForWidth(W)
        if h <= 0:
            h = self.debug_label.sizeHint().height()
        self.debug_label.setGeometry(0, H - h, W, h)

    def _set_debug(self, text: str) -> None:
        self.debug_label.setText(text)
        self._layout_debug_label()

    def _toast(self, text: str, long: bool = False) -> None:
        self.toast.show_message(text, self.scale, long)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
        else:
            self.showFullScreen()

    def _leave_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()

    # ================= connection & video =================

    def _on_connect_clicked(self) -> None:
        ip = self.ip_edit.text().strip()
        if not ip:
            return
        self.settings.setValue("ip", ip)
        self.status_label.setText("CONNECTING WEBRTC...")
        self.status_label.adjustSize()
        host = ip
        try:
            if ipaddress.ip_address(ip).version == 6:
                host = f"[{ip}]"
        except ValueError:
            pass   # host name
        self.video.load(QUrl(f"http://{host}:8889/cctv/"))
        self.udp.connect_to(ip)

    def _on_resolved(self, host: str, result) -> None:
        if result is None:
            self.status_label.setText(f"CANNOT RESOLVE {host}")
        else:
            self.status_label.setText(f"CONNECTED TO {host}")
        self.status_label.adjustSize()

    def _on_video_loaded(self, ok: bool) -> None:
        if ok:
            self.video.page().runJavaScript(VIDEO_CSS_JS)

    def _on_gateway(self, provider: str) -> None:
        self._set_overlay_color(self.btn_modem4g, GREEN if provider == "4g" else WHITE)
        self._set_overlay_color(self.btn_starlink, GREEN if provider == "starlink" else WHITE)
        self.udp.send(f'{{"action":"switch_gateway","provider":"{provider}"}}', GATEWAY_UDP_PORT)

    def _send_udp(self, command: str) -> None:
        if not (command.startswith("V|") or command.startswith("R|")):
            command = "V|" + command
        self.udp.send(command, UDP_PORT)

    # ================= control mode =================

    def _on_mode_clicked(self) -> None:
        self._set_held(False)
        self.last_throttle = 0
        self.last_steering = 0
        if self.control_mode == "remote":
            self.control_mode = "virtual"
            self.btn_mode.setText("MODE: VIRTUAL")
            self._set_overlay_color(self.btn_mode, BLUE)
            self._set_debug("Remote Debug: (Mode Virtual Aktif)")
        else:
            self.control_mode = "remote"
            self.btn_mode.setText("MODE: REMOTE")
            self._set_overlay_color(self.btn_mode, GREEN)
            self._set_debug("Remote Debug: (Menunggu Input...)")
        self._apply_mode_input()
        self._relayout()

    def _apply_mode_input(self) -> None:
        # Remote mode: clicks on the video go to the web page. Virtual mode: dragging moves the camera.
        self.cam_layer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                                    self.control_mode != "virtual")

    def _set_held(self, held: bool) -> None:
        self.held = held
        if held:
            self.tx_timer.start()
        else:
            self.tx_timer.stop()

    def _tx_tick(self) -> None:
        if not self.held:
            return
        if self.control_mode == "virtual":
            self._send_virtual()
        else:
            self._send_udp(self._remote_payload())

    def _apply_motion(self, throttle: int, steering: int) -> None:
        """Simulated attitude/heading from stick input (the UGV does not send telemetry yet)."""
        self.current_heading = (self.current_heading + steering * 0.025) % 360.0
        self.avionics.set_instrument_data(throttle * 0.4, steering * 0.45, self.current_heading)
        self.map.set_heading(self.current_heading)

    def _handle_stick(self, throttle: int, steering: int, send) -> None:
        changed = (throttle, steering) != (self.last_throttle, self.last_steering)
        self.last_throttle, self.last_steering = throttle, steering
        self._apply_motion(throttle, steering)
        if throttle == 0 and steering == 0:
            self._set_held(False)
            self.avionics.set_instrument_data(0.0, 0.0, self.current_heading)
            send()
        else:
            if changed:
                send()
            if not self.held:
                self._set_held(True)

    # ---------- virtual mode ----------

    def _on_virtual_joystick(self, throttle: int, steering: int) -> None:
        if self.control_mode == "virtual":
            self._handle_stick(throttle, steering, self._send_virtual)

    def _on_fire_pressed(self) -> None:
        if self.control_mode == "virtual":
            self.btn_fire.set_dimmed(True)
            self.fire_state_pwm = 2000   # CH8 = 2000 (fire)
            self._send_virtual()

    def _on_fire_released(self) -> None:
        self.btn_fire.set_dimmed(False)
        if self.control_mode == "virtual":
            self.fire_state_pwm = 1000
            self._send_virtual()

    def _on_switch_cam(self) -> None:
        if self.control_mode == "virtual":
            self.cam_state_pwm = 2000 if self.cam_state_pwm == 1000 else 1000   # CH9 toggle
            self._send_virtual()

    def _on_gear_clicked(self, gear: str) -> None:
        if self.control_mode == "virtual":
            self._update_gear_ui(gear)
            self._send_virtual()

    def _on_cam_drag(self, dx: int, dy: int) -> None:
        if self.control_mode != "virtual":
            return
        self.cam_pan_pwm = clamp(self.cam_pan_pwm + dx * 5, 1000, 2000)
        self.cam_tilt_pwm = clamp(self.cam_tilt_pwm - dy * 5, 1000, 2000)
        self._send_virtual()

    def _update_gear_ui(self, gear: str) -> None:
        self.active_gear = gear
        d = self.dp
        for g, btn in self.gear_buttons.items():
            bg, fg = ("#00FF00", "#000000") if g == gear else ("#333333", "#FFFFFF")
            btn.setStyleSheet(f"QPushButton {{ background: {bg}; color: {fg}; border: none;"
                              f" font-size: {d(12)}px; font-weight: bold; padding: 0; }}")

    def _send_virtual(self) -> None:
        pwm = [1500] * 20
        throttle_pwm = 1500 + self.last_throttle * 5
        steering_pwm = 1500 + self.last_steering * 5
        if self.active_gear in ("D", "R"):
            pwm[0], pwm[1] = steering_pwm, throttle_pwm   # CH1 steering, CH2 throttle
        elif self.active_gear == "P":
            pwm[2], pwm[3] = throttle_pwm, steering_pwm   # CH3 throttle, CH4 steering while parked
        pwm[4] = self.cam_tilt_pwm
        pwm[5] = self.cam_pan_pwm
        pwm[6] = {"R": 1000, "N": 1500, "D": 2000}.get(self.active_gear, 1500)
        pwm[7] = self.fire_state_pwm
        pwm[8] = self.cam_state_pwm
        self._send_udp("V|" + ",".join(str(v) for v in pwm) + "\n")

    # ---------- remote mode (RC transmitter on USB) ----------

    def _remote_payload(self) -> str:
        return "R|" + ",".join(str(int(v)) for v in self.rc_channels) + "\n"

    def _on_gamepad_axes(self, axes: dict) -> None:
        if self.control_mode != "remote":
            return
        parts = []
        for code in sorted(axes, key=lambda c: AXES[c][0] if c in AXES else 100 + c):
            value = axes[code]
            name = AXES[code][1] if code in AXES else f"EXT_{code}"
            parts.append(f"{name}:{int(value * 100)}% ")
            if code in AXES:
                self.rc_channels[AXES[code][2]] = 1500.0 + value * 500.0
        self._set_debug("CH: " + "".join(parts))

        throttle = clamp(int(-axes.get(gp.ABS_Y, 0.0) * 100), -100, 100)
        steering = clamp(int(axes.get(gp.ABS_Z, 0.0) * 100), -100, 100)
        payload = self._remote_payload()
        self._handle_stick(throttle, steering, lambda: self._send_udp(payload))

    def _on_gamepad_button(self, code: int, pressed: bool) -> None:
        if self.control_mode != "remote":
            return
        name = BUTTON_NAMES.get(code, f"Key Code: 0x{code:03X}")
        self._set_debug(f"TOMBOL/SWITCH: {name} = {'DITEKAN' if pressed else 'DILEPAS'}")
        if code == gp.BTN_A:   # switch F -> channel 9
            self.rc_channels[8] = 2000.0 if pressed else 1000.0
            self._send_udp(self._remote_payload())

    # ================= map =================

    def _set_map_open(self, is_open: bool) -> None:
        self.map_open = is_open
        self.map.setVisible(is_open)
        self.btn_open_map.setVisible(not is_open)
        self._relayout()

    def _toggle_map_layer(self) -> None:
        layer = "street" if self.map.layer == "sat" else "sat"
        self.map.set_layer(layer)
        self.settings.setValue("map_layer", layer)

    def _start_location_updates(self) -> None:
        try:
            from PySide6.QtPositioning import QGeoPositionInfoSource
        except ImportError:
            return
        source = QGeoPositionInfoSource.createDefaultSource(self)
        if source is None:
            print("[location] no system location service; the map marker stays hidden", flush=True)
            return
        self.position_source = source
        self._centered_on_me = False
        source.setUpdateInterval(1000)
        source.positionUpdated.connect(self._on_position)
        source.errorOccurred.connect(self._on_position_error)
        last = source.lastKnownPosition()
        if last.isValid():
            self._on_position(last)
        source.startUpdates()

    def _on_position_error(self, error) -> None:
        if not getattr(self, "_position_error_shown", False):
            self._position_error_shown = True
            print(f"[location] system location unavailable ({error.name}); the map marker stays hidden until "
                  "it works. On the DGX desktop: Settings > Privacy > Location Services.", flush=True)

    def _on_position(self, info) -> None:
        from PySide6.QtPositioning import QGeoPositionInfo
        coord = info.coordinate()
        if not coord.isValid():
            return
        accuracy = 0.0
        if info.hasAttribute(QGeoPositionInfo.Attribute.HorizontalAccuracy):
            accuracy = info.attribute(QGeoPositionInfo.Attribute.HorizontalAccuracy)
        self.ugv_point = (coord.latitude(), coord.longitude())
        self.map.set_vehicle(coord.latitude(), coord.longitude(), accuracy)
        if not self._centered_on_me:
            self._centered_on_me = True
            self.map.set_center(*self.ugv_point)

    def _center_on_me(self) -> None:
        if self.ugv_point is None:
            self._toast("Position not available yet (no location fix from the system).")
            return
        if self.map.zoom < 18:
            self.map.set_zoom(18)
        self.map.set_center(*self.ugv_point)

    # ================= shutdown =================

    def closeEvent(self, event) -> None:
        self.tx_timer.stop()
        self.joy.stop()
        if self.position_source is not None:
            self.position_source.stopUpdates()
        self.udp.close()
        super().closeEvent(event)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pindad UGV teleoperation UI (Qt)")
    parser.add_argument("--ip", help=f"UGV IP / host name to pre-fill (default: last used, else {DEFAULT_IP})")
    parser.add_argument("--connect", action="store_true", help="connect right after start")
    parser.add_argument("--fullscreen", action="store_true", help="start fullscreen (F11 toggles, Esc leaves)")
    parser.add_argument("--scale", type=float, help="UI scale factor (default: follows window size)")
    parser.add_argument("--joystick", metavar="DEV", help="joystick device, e.g. /dev/input/js0 (default: auto)")
    args, qt_args = parser.parse_known_args()

    QApplication.setOrganizationName("PindadUGV")
    QApplication.setApplicationName("teleop-qt")
    app = QApplication([sys.argv[0], *qt_args])
    app.setDesktopFileName("pindad-ugv-teleop")   # identifies the app to GeoClue (location service)
    window = MainWindow(args)
    window.resize(1280, 720)
    if args.fullscreen:
        window.showFullScreen()
    else:
        window.showMaximized()
    if args.connect:
        QTimer.singleShot(0, window._on_connect_clicked)

    # Ctrl+C in the terminal closes the window. Qt's event loop never runs Python code on its own,
    # so wake the interpreter every 200 ms to let it notice the signal.
    def stop(*_args):
        window.close()
        app.quit()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    wake = QTimer()
    wake.timeout.connect(lambda: None)
    wake.start(200)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
