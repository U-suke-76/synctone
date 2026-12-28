"""60 FPS Animated Visual & AV Sync Canvas widget for OBS Window/Game Capture."""

import math
from typing import Optional

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from synctone.core.verifier_audio import SyncAudioPlayer
from synctone.i18n import t


class SyncCanvas(QWidget):
    """60 FPS Animated Visual & AV Sync Canvas for OBS Window/Game Capture."""

    def __init__(self, player: SyncAudioPlayer, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.player = player
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # 60 FPS animation timer (~16.6ms)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)
        self._timer.start()

        # Flash decay tracker (confined to center line & badge so it never disturbs recording analysis)
        self._flash_intensity: float = 0.0

    def stop_timer(self) -> None:
        """Stop the 60fps animation timer."""
        if self._timer.isActive():
            self._timer.stop()

    def paintEvent(self, event) -> None:
        self.render_scene(self, self.width(), self.height())

    def render_scene(self, paint_device, w: int, h: int) -> None:
        """Render the current animation frame onto any QPaintDevice (QWidget or QOpenGLWindow)."""
        painter = QPainter(paint_device)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            # Background
            painter.fillRect(0, 0, w, h, QColor("#101016"))

            # Obtain current player phase (-0.5 to +0.5; 0.0 at center hit / beep)
            # Use sub-millisecond continuous clock phase (DAC-anchored) instead of block-quantized get_phase()
            is_running = self.player.is_running
            if is_running:
                clock_phase = self.player.get_clock_phase()
                phase = clock_phase if clock_phase < 0.5 else clock_phase - 1.0
            else:
                phase = -0.5

            # Trigger flash intensity when phase approaches center (hit point)
            if is_running and abs(phase) < 0.035:
                self._flash_intensity = 1.0
            else:
                self._flash_intensity = max(0.0, self._flash_intensity - 0.08)

            self._draw_av_sync_mode(painter, w, h, phase, is_running)
        finally:
            painter.end()

    def _draw_av_sync_mode(self, painter: QPainter, w: int, h: int, phase: float, is_running: bool) -> None:
        """Render the horizontal sweeper timeline with milliseconds scale and clean center hit indicator."""
        center_x = w / 2.0
        track_y = h * 0.55
        track_h = 36.0

        # Timeline track background
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#181824")))
        painter.drawRoundedRect(20, int(track_y - track_h / 2), w - 40, int(track_h), 6, 6)

        # Millisecond scale markings
        # Total time span represented across width = 1 cycle duration (60 / BPM)
        cycle_ms = (60.0 / self.player.bpm) * 1000.0
        half_span_ms = cycle_ms / 2.0

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QPen(QColor("#555570"), 1))

        # Draw ticks every 50ms or 100ms depending on tempo
        step_ms = 50.0 if cycle_ms <= 800.0 else 100.0
        cur_ms = -math.floor(half_span_ms / step_ms) * step_ms

        while cur_ms <= half_span_ms:
            rel = cur_ms / cycle_ms  # -0.5 to 0.5
            x = center_x + rel * (w - 60)
            if 30 <= x <= w - 30:
                is_major = (abs(cur_ms) < 1e-4) or (abs(cur_ms) % (step_ms * 2) < 1e-4)
                tick_h = 14 if is_major else 8
                painter.drawLine(int(x), int(track_y - tick_h / 2), int(x), int(track_y + tick_h / 2))

                if is_major and abs(cur_ms) > 1e-4:
                    label = f"{int(cur_ms):+d}ms"
                    painter.drawText(int(x - 30), int(track_y + 24), 60, 16, Qt.AlignmentFlag.AlignCenter, label)
            cur_ms += step_ms

        # Center Hit Target Line (0 ms)
        hit_pen = QPen(QColor(255, 255, 255, 220), 2)
        if self._flash_intensity > 0.0:
            glow_pen = QPen(QColor(0, 229, 255, int(180 * self._flash_intensity)), 6)
            painter.setPen(glow_pen)
            painter.drawLine(int(center_x), 15, int(center_x), h - 15)

        painter.setPen(hit_pen)
        painter.drawLine(int(center_x), 15, int(center_x), h - 15)

        # Center target badge (HIT 0ms)
        badge_y = track_y - track_h / 2 - 28
        badge_w = 76
        badge_h = 22
        badge_rect_x = center_x - badge_w / 2

        badge_color = QColor(0, 229, 255) if self._flash_intensity > 0.2 else QColor("#222234")
        text_color = QColor("#000000") if self._flash_intensity > 0.2 else QColor("#82aaff")

        painter.setPen(QPen(QColor("#00e5ff"), 1))
        painter.setBrush(QBrush(badge_color))
        painter.drawRoundedRect(int(badge_rect_x), int(badge_y), badge_w, badge_h, 4, 4)

        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(text_color)
        painter.drawText(int(badge_rect_x), int(badge_y), badge_w, badge_h, Qt.AlignmentFlag.AlignCenter, "HIT 0ms")

        # Moving Sweeper Bar (high-contrast bright core so both human eyes and recording analysis track it cleanly)
        # phase goes from -0.5 (left) to 0.0 (center) to +0.5 (right)
        bar_x = center_x + phase * (w - 60)
        bar_x = max(20.0, min(float(w - 20), bar_x))

        if is_running:
            # Outer glow
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(255, 64, 129, 75)))
            painter.drawRoundedRect(int(bar_x - 7), int(track_y - 26), 14, 52, 6, 6)

            # Pink body
            painter.setBrush(QBrush(QColor("#ff4081")))
            painter.drawRoundedRect(QRectF(bar_x - 3.5, track_y - 22, 7.0, 44.0), 3, 3)

            # Bright white center core for crisp visual & optical tracking
            painter.setBrush(QBrush(QColor("#ffffff")))
            painter.drawRect(QRectF(bar_x - 1.5, track_y - 20, 3.0, 40.0))

            # Top pointer triangle
            pointer_y = track_y - 26
            painter.setBrush(QBrush(QColor("#ff4081")))
            points = [
                (int(bar_x), int(pointer_y)),
                (int(bar_x - 5), int(pointer_y - 8)),
                (int(bar_x + 5), int(pointer_y - 8)),
            ]
            painter.drawPolygon([QPoint(px, py) for px, py in points])
        else:
            # Idle cue text (drawn below track so it doesn't overlap HIT 0ms badge)
            painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
            painter.setPen(QColor("#8888aa"))
            painter.drawText(0, int(track_y + 42), w, 24, Qt.AlignmentFlag.AlignCenter, t("verifier_play"))
