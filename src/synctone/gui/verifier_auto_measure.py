"""One-click OBS auto-recording & measurement state machine mixin for SyncVerifierWindow."""

import ctypes
import os
import sys
from typing import Optional

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMessageBox

from synctone.core.app_logger import get_logger
from synctone.gui.settings_store import has_auto_scene_consent, set_auto_scene_consent
from synctone.i18n import t
from synctone.obs.client import (
    MEASUREMENT_GAME_SOURCE_NAME,
    MEASUREMENT_WINDOW_SOURCE_NAME,
)


def png_has_visible_content(png_bytes: Optional[bytes]) -> bool:
    """Return True if a screenshot PNG is non-empty and contains bright UI elements (not a black frame)."""
    if not png_bytes:
        return False
    img = QImage.fromData(png_bytes)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        return False
    gray = img.convertToFormat(QImage.Format.Format_Grayscale8)
    ptr = gray.constBits()
    if not ptr:
        return False
    # Center hit line, badge, and sweeping bar have luminance well above 80 (pure black frame is 0)
    return max(ptr) >= 80


def get_win32_class_name(hwnd: int) -> str:
    """Return the exact Win32 window class name for OBS window/game capture matching."""
    if sys.platform == "win32" and hwnd:
        try:
            buf = ctypes.create_unicode_buffer(256)
            if ctypes.windll.user32.GetClassNameW(hwnd, buf, 256) > 0 and buf.value:
                return buf.value
        except Exception:
            pass
    return "QtWindow"


class AutoMeasureMixin:
    """Mixin encapsulating auto-scene consent, OBS auto-recording, and state restoration."""

    def _has_auto_scene_consent(self) -> bool:
        return has_auto_scene_consent()

    def _set_auto_scene_consent(self, consented: bool) -> None:
        set_auto_scene_consent(consented)
        self._update_consent_button()

    def _update_consent_button(self) -> None:
        self.btn_revoke_consent.setVisible(self._has_auto_scene_consent())

    def _on_revoke_consent_clicked(self) -> None:
        self._set_auto_scene_consent(False)
        self._show_result_message(
            t("verifier_consent_revoked"),
            t("verifier_result_idle_desc"),
        )

    def _ensure_auto_scene_consent(self) -> bool:
        """Ask for one-time consent before creating a temporary OBS measurement scene."""
        if self._has_auto_scene_consent():
            return True
        answer = QMessageBox.question(
            self,
            t("verifier_consent_title"),
            t("verifier_consent_msg"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._set_auto_scene_consent(True)
            return True
        return False

    def _on_auto_measure_clicked(self) -> None:
        if self._auto_recording:
            self._cancel_auto_measure()
        else:
            self.start_auto_measure()

    def start_auto_measure(self, skip_consent: Optional[bool] = None) -> None:
        """Start automatic OBS recording for a few seconds and analyze the resulting file."""
        if self._auto_recording or self._analysis_worker is not None:
            return
        if not self.obs_client.is_connected:
            self._show_result_message(t("verifier_obs_not_connected"), "", is_error=True)
            return

        bypass_consent = self.dummy_mode if skip_consent is None else skip_consent
        if not bypass_consent and not self._ensure_auto_scene_consent():
            return

        try:
            if self.obs_client.get_record_status():
                self._show_result_message(
                    t("verifier_auto_already_recording_title"),
                    t("verifier_auto_already_recording_desc"),
                    is_error=True,
                )
                return
        except Exception as e:
            self._show_result_message(t("verifier_analyze_error_title"), str(e), is_error=True)
            return

        self._pre_auto_was_running = self.player.is_running
        self._pre_auto_bpm = self.spin_bpm.value()
        self._pre_auto_scene = None

        # Determine whether the selected video source uses game_capture; if so, open the D3D11 target window
        is_game_capture = False
        if self.current_obs_video_source:
            try:
                is_game_capture = self.obs_client.get_input_kind(self.current_obs_video_source) == "game_capture"
            except Exception:
                is_game_capture = False

        if is_game_capture:
            was_open = self.game_capture_window is not None and self.game_capture_window.isVisible()
            self._open_game_capture_window()
            self._auto_opened_game_capture = not was_open
            QApplication.processEvents()
            target_title = t("verifier_game_capture_title")
            target_hwnd = int(self.game_capture_window.winId()) if self.game_capture_window else 0
        else:
            self._auto_opened_game_capture = False
            target_title = self.windowTitle()
            target_hwnd = int(self.winId())

        window_class = self._get_win32_class_name(target_hwnd)
        exe_name = os.path.basename(sys.executable)

        output_device_name: Optional[str] = None
        if self.output_device_idx is not None and not self.dummy_mode:
            try:
                import sounddevice as sd

                dev_info = sd.query_devices(self.output_device_idx)
                output_device_name = str(dev_info.get("name", "")) or None
            except Exception:
                output_device_name = None

        # Prepare dedicated measurement scene with a cloned source (does not alter user's original scene/source)
        try:
            orig_scene, capture_kind = self.obs_client.prepare_measurement_scene(
                self.current_obs_video_source,
                window_title=target_title,
                exe_name=exe_name,
                audio_source=self.current_obs_source,
                window_class=window_class,
                output_device_name=output_device_name,
            )
            self._pre_auto_scene = orig_scene or None
            self._auto_capture_source = (
                MEASUREMENT_GAME_SOURCE_NAME if capture_kind == "game_capture" else MEASUREMENT_WINDOW_SOURCE_NAME
            )
            self._auto_target_title = target_title
        except Exception as e:
            self._restore_pre_auto_state()
            self._show_result_message(t("verifier_analyze_error_title"), str(e), is_error=True)
            return

        # Use non-commensurate tempo for sub-millisecond video phase sampling
        self.spin_bpm.setValue(self.ANALYSIS_BPM)
        if not self.player.is_running:
            self.player.start()
            self._update_play_button_text()

        self._auto_recording = True
        self._obs_recording_started = False
        self._auto_record_remaining = self.AUTO_RECORD_SECONDS
        self._video_poll_count = 0

        # Initialize closed-loop video render-delay calibration when a video source is targeted
        self._auto_calibrate_active = False
        self._auto_calibrate_round = 0
        self._auto_initial_video_delay = None
        self._auto_best_candidate = None
        self._auto_calibrate_history = []
        if self.obs_client.is_connected and self.current_obs_video_source:
            try:
                cur_vid = self.obs_client.get_render_delay(self.current_obs_video_source)
            except Exception:
                cur_vid = None
            if cur_vid is not None:
                self._auto_calibrate_active = True
                self._auto_calibrate_round = 1
                self._auto_initial_video_delay = cur_vid
                self._auto_calibrate_history = [cur_vid]

        get_logger().info(
            "auto_measure start: video_source=%r audio_source=%r initial_delay=%s bpm=%s",
            self.current_obs_video_source,
            self.current_obs_source,
            self._auto_initial_video_delay,
            self.ANALYSIS_BPM,
        )
        self.spin_bpm.setEnabled(False)
        self.btn_apply_result.setVisible(False)
        self._update_measure_buttons()

        # In dummy/test mode start immediately; in real mode verify OBS actually receives non-black frames first
        if self.dummy_mode:
            self._begin_obs_recording()
        else:
            self._show_result_message(
                t("verifier_auto_waiting_video"),
                t("verifier_auto_recording_desc"),
            )
            self._wait_for_video_timer.start()

    @staticmethod
    def _png_has_visible_content(png_bytes: Optional[bytes]) -> bool:
        return png_has_visible_content(png_bytes)

    def _on_wait_for_video_tick(self) -> None:
        if not self._auto_recording:
            self._wait_for_video_timer.stop()
            return

        self._video_poll_count += 1
        png_bytes = None
        if self._auto_capture_source:
            try:
                png_bytes = self.obs_client.get_source_screenshot_png(self._auto_capture_source)
            except Exception:
                png_bytes = None

        if self._png_has_visible_content(png_bytes):
            get_logger().info(
                "wait_for_video OK: source=%r polls=%d (%.2fs)",
                self._auto_capture_source,
                self._video_poll_count,
                self._video_poll_count * self.AUTO_VIDEO_POLL_INTERVAL_MS / 1000.0,
            )
            self._wait_for_video_timer.stop()
            # Brief settle so a few frames flow before recording starts
            QTimer.singleShot(250, self._begin_obs_recording)
            return

        # If still black at 2.5s / 5.5s, toggle visibility to nudge OBS game_capture to re-hook
        if self._video_poll_count in self.AUTO_VIDEO_REFRESH_AT_POLLS and self._auto_capture_source:
            get_logger().info(
                "wait_for_video refresh: source=%r poll=%d",
                self._auto_capture_source,
                self._video_poll_count,
            )
            try:
                self.obs_client.refresh_measurement_capture_source(
                    self._auto_capture_source,
                    window_title=getattr(self, "_auto_target_title", None),
                )
            except Exception:
                pass

        if self._video_poll_count >= self.AUTO_VIDEO_MAX_POLLS:
            get_logger().warning(
                "wait_for_video TIMEOUT: source=%r polls=%d",
                self._auto_capture_source,
                self._video_poll_count,
            )
            self._wait_for_video_timer.stop()
            self._auto_recording = False
            self.spin_bpm.setEnabled(True)
            if self._auto_calibrate_active:
                self._rollback_auto_calibration()
            else:
                self._restore_pre_auto_state()
            self._update_measure_buttons()
            self._show_result_message(
                t("verifier_analyze_error_title"),
                t("verifier_auto_video_timeout"),
                is_error=True,
            )

    def _begin_obs_recording(self) -> None:
        if not self._auto_recording:
            return
        try:
            self.obs_client.start_record()
        except Exception as e:
            self._auto_recording = False
            self._obs_recording_started = False
            self.spin_bpm.setEnabled(True)
            if self._auto_calibrate_active:
                self._rollback_auto_calibration()
            else:
                self._restore_pre_auto_state()
            self._update_measure_buttons()
            self._show_result_message(t("verifier_analyze_error_title"), str(e), is_error=True)
            return
        self._obs_recording_started = True
        self._show_result_message(
            t("verifier_auto_recording_status", sec=self._auto_record_remaining),
            t("verifier_auto_recording_desc"),
        )
        self._auto_record_timer.start()

    def _on_auto_record_tick(self) -> None:
        self._auto_record_remaining -= 1
        if self._auto_record_remaining > 0:
            self._show_result_message(
                t("verifier_auto_recording_status", sec=self._auto_record_remaining),
                t("verifier_auto_recording_desc"),
            )
            return
        self._finish_auto_record()

    def _finish_auto_record(self) -> None:
        self._wait_for_video_timer.stop()
        self._auto_record_timer.stop()
        self._auto_recording = False
        self._obs_recording_started = False
        self.spin_bpm.setEnabled(True)

        output_path = ""
        try:
            output_path = self.obs_client.stop_record()
        except Exception as e:
            self._restore_pre_auto_state()
            self._update_measure_buttons()
            self._show_result_message(t("verifier_analyze_error_title"), str(e), is_error=True)
            return

        if not output_path:
            if self._auto_calibrate_active:
                self._rollback_auto_calibration()
            self._restore_pre_auto_state()
            self._update_measure_buttons()
            self._show_result_message(
                t("verifier_analyze_error_title"),
                t("verifier_auto_no_path"),
                is_error=True,
            )
            return

        # During multi-round calibration, keep the measurement scene & game capture window alive
        # until calibration converges, finishes, errors, or is canceled.
        if not self._auto_calibrate_active:
            self._restore_pre_auto_state()
        self._update_measure_buttons()

        self._show_result_message(t("verifier_analyze_running"), output_path)
        # Brief delay so OBS finishes flushing the container trailer before PyAV opens it
        QTimer.singleShot(350, lambda p=output_path: self.start_recording_analysis(p))

    def _cancel_auto_measure(self) -> None:
        if not self._auto_recording:
            return
        self._wait_for_video_timer.stop()
        self._auto_record_timer.stop()
        was_recording = self._obs_recording_started
        self._auto_recording = False
        self._obs_recording_started = False
        self.spin_bpm.setEnabled(True)
        if was_recording:
            try:
                if self.obs_client.is_connected:
                    self.obs_client.stop_record()
            except Exception:
                pass
        if self._auto_calibrate_active:
            self._rollback_auto_calibration()
        self._restore_pre_auto_state()
        self._update_measure_buttons()
        self._show_result_message(t("verifier_result_idle_title"), t("verifier_result_idle_desc"))

    def _apply_video_delay_silently(self, target_ms: int) -> Optional[int]:
        if not (self.obs_client.is_connected and self.current_obs_video_source):
            return None
        try:
            actual = self.obs_client.set_render_delay(self.current_obs_video_source, target_ms)
        except Exception:
            return None
        # Keep the active measurement scene's capture source in sync during closed-loop calibration
        # so the follow-up round actually records the new render delay.
        if (
            self._auto_calibrate_active
            and self._auto_capture_source
            and self._auto_capture_source != self.current_obs_video_source
        ):
            try:
                self.obs_client.set_render_delay(self._auto_capture_source, actual)
            except Exception as e:
                get_logger().warning(
                    "failed to mirror render delay onto capture source %r: %s",
                    self._auto_capture_source,
                    e,
                )
        self.spin_obs_delay.blockSignals(True)
        self.spin_obs_delay.setValue(int(actual))
        self.spin_obs_delay.blockSignals(False)
        if self.on_video_delay_changed_cb is not None:
            self.on_video_delay_changed_cb(int(actual))
        return int(actual)

    def _rollback_auto_calibration(self) -> None:
        initial = self._auto_initial_video_delay
        if initial is not None:
            get_logger().info("auto_calibrate rollback: restoring delay=%d ms", initial)
            self._apply_video_delay_silently(initial)
        self._auto_calibrate_active = False
        self._auto_calibrate_round = 0
        self._auto_initial_video_delay = None
        self._auto_best_candidate = None
        self._restore_pre_auto_state()

    def _start_calibration_followup_round(self, seconds: int) -> None:
        if not self._auto_calibrate_active or self._auto_recording:
            return
        if not (self.obs_client.is_connected and self.current_obs_video_source):
            self._rollback_auto_calibration()
            return
        # Keep original _pre_auto_was_running / _pre_auto_bpm from round 1 so final restore returns to user state
        if self.spin_bpm.value() != self.ANALYSIS_BPM:
            self.spin_bpm.setValue(self.ANALYSIS_BPM)
        self.spin_bpm.setEnabled(False)
        if not self.player.is_running:
            self.player.start()
            self._update_play_button_text()
        self._auto_record_remaining = seconds
        self._auto_recording = True
        self._obs_recording_started = False
        self._video_poll_count = 0
        self._update_measure_buttons()
        if self.dummy_mode:
            self._begin_obs_recording()
        else:
            self._wait_for_video_timer.start()

    def _handle_auto_calibrate_result(self, result):
        """Process one auto-measure pass. Returns None if another pass was scheduled, else (result, note)."""
        from synctone.gui.verifier_window import MAX_RENDER_DELAY_MS

        rounds_done = self._auto_calibrate_round
        initial = self._auto_initial_video_delay
        try:
            cur_vid = self.obs_client.get_render_delay(self.current_obs_video_source)
        except Exception:
            cur_vid = None

        if cur_vid is None or initial is None:
            self._auto_calibrate_active = False
            self._auto_initial_video_delay = None
            self._auto_best_candidate = None
            self._restore_pre_auto_state()
            return result, ""

        abs_off = abs(float(result.offset_ms))
        get_logger().info(
            "auto_calibrate round=%d/%d cur_vid=%d offset=%.2fms unc=±%.2fms beeps=%d frames=%d",
            rounds_done,
            self.AUTO_CALIBRATE_MAX_ROUNDS,
            cur_vid,
            result.offset_ms,
            result.uncertainty_ms,
            result.n_beeps,
            result.n_frames,
        )
        if self._auto_best_candidate is None or abs_off < self._auto_best_candidate[1]:
            self._auto_best_candidate = (cur_vid, abs_off, result)

        # Converged within target tolerance -> restore OBS to initial value and PROPOSE the converged value
        if abs_off <= self.AUTO_CALIBRATE_CONVERGE_MS:
            get_logger().info(
                "auto_calibrate CONVERGED: rounds=%d %d -> %d ms (offset=%.2fms)",
                rounds_done, initial, cur_vid, result.offset_ms,
            )
            proposal = None
            if cur_vid != initial:
                path_str = " → ".join(f"{v}" for v in self._auto_calibrate_history) + " ms"
                proposal = (initial, cur_vid, rounds_done, path_str, float(result.offset_ms))
                self._apply_video_delay_silently(initial)
            self._auto_calibrate_active = False
            self._auto_initial_video_delay = None
            self._auto_best_candidate = None
            self._auto_calibrate_history = []
            self._restore_pre_auto_state()
            return result, proposal

        # More rounds available -> apply honest delta and re-measure
        if rounds_done < self.AUTO_CALIBRATE_MAX_ROUNDS:
            delta = int(round(result.offset_ms))
            new_vid = max(0, min(MAX_RENDER_DELAY_MS, cur_vid - delta))
            if new_vid != cur_vid:
                actual = self._apply_video_delay_silently(new_vid)
                if actual is not None:
                    self._auto_calibrate_history.append(actual)
                    self._auto_calibrate_round = rounds_done + 1
                    get_logger().info(
                        "auto_calibrate apply: %d -> %d ms (starting round %d/%d)",
                        cur_vid, actual, self._auto_calibrate_round, self.AUTO_CALIBRATE_MAX_ROUNDS,
                    )
                    self._show_result_message(
                        t(
                            "verifier_auto_calibrate_next",
                            round=self._auto_calibrate_round,
                            total=self.AUTO_CALIBRATE_MAX_ROUNDS,
                            cur=cur_vid,
                            new=actual,
                        ),
                        t("verifier_auto_recording_desc"),
                    )
                    delay_ms = 0 if self.dummy_mode else 400
                    QTimer.singleShot(
                        delay_ms,
                        lambda: self._start_calibration_followup_round(self.AUTO_CALIBRATE_VERIFY_SECONDS),
                    )
                    return None

        # Max rounds reached (or clamped) -> restore OBS to initial value and PROPOSE the best delay
        best_delay, best_abs, best_result = self._auto_best_candidate
        get_logger().info(
            "auto_calibrate DONE (best): rounds=%d %d -> %d ms (|offset|=%.2fms)",
            rounds_done, initial, best_delay, best_abs,
        )
        proposal = None
        if best_delay != initial:
            path_str = " → ".join(f"{v}" for v in self._auto_calibrate_history) + " ms"
            proposal = (initial, best_delay, rounds_done, path_str, float(best_result.offset_ms))
            self._apply_video_delay_silently(initial)
        elif cur_vid != initial:
            self._apply_video_delay_silently(initial)
        self._auto_calibrate_active = False
        self._auto_initial_video_delay = None
        self._auto_best_candidate = None
        self._auto_calibrate_history = []
        self._restore_pre_auto_state()
        return best_result, proposal

    @staticmethod
    def _get_win32_class_name(hwnd: int) -> str:
        return get_win32_class_name(hwnd)

    def _restore_pre_auto_state(self) -> None:
        self.spin_bpm.setValue(self._pre_auto_bpm)
        if not self._pre_auto_was_running and self.player.is_running:
            self.player.stop()
            self._update_play_button_text()
        if self._auto_opened_game_capture and self.game_capture_window is not None:
            # Hide and pause timer instead of destroying HWND/D3D11 SwapChain so OBS Game Capture
            # keeps its hook intact and immediately resumes capturing on subsequent measurements.
            self._auto_opened_game_capture = False
            try:
                self.game_capture_window.pause_timer()
                self.game_capture_window.hide()
            except Exception:
                pass
        else:
            self._auto_opened_game_capture = False

        if self._pre_auto_scene and self.obs_client.is_connected:
            scene_to_restore = self._pre_auto_scene
            self._pre_auto_scene = None
            try:
                self.obs_client.set_current_scene(scene_to_restore)
            except Exception:
                pass
            try:
                self.obs_client.cleanup_measurement_scene()
            except Exception:
                pass
        else:
            self._pre_auto_scene = None
