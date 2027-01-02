"""Main application window for SyncTone."""

import sys
import os
import atexit
from typing import List, Optional
import numpy as np

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QMainWindow,
    QMessageBox,
)
from PySide6.QtCore import Qt, qInstallMessageHandler, QtMsgType
from synctone.core.app_logger import get_logger, get_log_path

def _qt_message_handler(mode: QtMsgType, context, message: str) -> None:
    """Filter out benign internal Qt font size warnings."""
    if sys is None or sys.stderr is None:
        return
    if "setPointSize: Point size <= 0" in message:
        return
    if "QFont::setPixelSize" in message:
        return
    sys.stderr.write(f"{message}\n")

qInstallMessageHandler(_qt_message_handler)
atexit.register(lambda: qInstallMessageHandler(None))

from synctone.core.chirp import ChirpAnalyzer, MultiMeasureResult
from synctone.core.audio_io import AudioEngine, AudioDeviceInfo
from synctone.obs.client import MAX_RENDER_DELAY_MS, ObsClient, ObsAudioSource, ObsVideoSource
from synctone.gui.audio_devices import (
    compute_level_meter_display,
    format_device_label,
    get_hostapi_rank,
    populate_device_combo,
)
from synctone.gui.main_window_ui import MainWindowUIMixin
from synctone.gui.obs_helpers import (
    compute_obs_target_offset as _compute_obs_target_offset,
    format_obs_audio_label as _format_obs_audio_label,
    format_obs_video_label as _format_obs_video_label,
    is_input_obs_source as _is_input_obs_source,
    is_recommended_obs_source as _is_recommended_obs_source,
    obs_offset_to_preview_ms as _obs_offset_to_preview_ms,
    set_combo_item_label as _set_combo_item_label,
)
from synctone.gui.settings_store import get_app_settings
from synctone.gui.verifier_window import SyncVerifierWindow
from synctone.gui.workers import MeasurementWorker, TestToneWorker  # noqa: F401 (re-exported)
from synctone.gui.styles import DARK_THEME_QSS, build_dark_theme_qss, level_bar_style
from synctone.i18n import t, LANGUAGES, I18nManager


class MainWindow(MainWindowUIMixin, QMainWindow):
    """Main window of SyncTone application."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("SyncTone - OBS音声同期アシスタント")
        self.resize(1140, 950)
        self.setMinimumSize(980, 820)
        get_logger().info("SyncTone started (log=%s)", get_log_path())

        # Settings
        self.settings = get_app_settings()

        # Core engines
        self.analyzer = ChirpAnalyzer(sample_rate=48000, amplitude=0.5)
        self.audio_engine = AudioEngine(sample_rate=48000)
        self.obs_client = ObsClient()

        self.worker: Optional[MeasurementWorker] = None
        self.test_worker: Optional[TestToneWorker] = None
        self.last_multi_result: Optional[MultiMeasureResult] = None
        self.last_recorded: Optional[np.ndarray] = None
        self._last_measured_delay_ms: float = 0.0
        self._has_applied_measured: bool = False
        self._latest_obs_offset: Optional[int] = None
        self.obs_sources: List[ObsAudioSource] = []
        self._latest_obs_video_delay: Optional[int] = None
        self.obs_video_sources: List[ObsVideoSource] = []
        self.verifier_window: Optional[SyncVerifierWindow] = None

        self._apply_dark_theme()
        self._init_ui()
        self._load_saved_settings()
        self._refresh_audio_devices()
        self._start_level_monitor()

    def _apply_dark_theme(self) -> None:
        """Apply a sleek, modern dark theme stylesheet."""
        self.setStyleSheet(build_dark_theme_qss())

    def _on_language_changed(self, index: int) -> None:
        """Handle language selection change from header dropdown."""
        lang_code = self.combo_language.itemData(index)
        if lang_code and lang_code in LANGUAGES:
            I18nManager.get_instance().current_lang = str(lang_code)
            self.settings.setValue("app/language", str(lang_code))
            self.retranslate_ui()
            # Also refresh device names so recommended badges match language
            self._refresh_audio_devices()

    # --- Settings Persistence ---
    def _load_saved_settings(self) -> None:
        """Load persistent settings from QSettings."""
        saved_lang = self.settings.value("app/language", "")
        if saved_lang and saved_lang in LANGUAGES:
            I18nManager.get_instance().current_lang = str(saved_lang)
            self.combo_language.blockSignals(True)
            for idx in range(self.combo_language.count()):
                if self.combo_language.itemData(idx) == saved_lang:
                    self.combo_language.setCurrentIndex(idx)
                    break
            self.combo_language.blockSignals(False)
            self.retranslate_ui()

        host = self.settings.value("obs/host", "localhost")
        port = int(self.settings.value("obs/port", 4455))
        password = self.settings.value("obs/password", "")
        vol = int(self.settings.value("audio/volume_pct", 50))
        mode_idx = int(self.settings.value("measure/mode_idx", 0))

        self.obs_host_input.setText(host)
        self.obs_port_input.setValue(port)
        self.obs_password_input.setText(password)

        self.vol_slider.setValue(vol)
        self.vol_label.setText(f"{vol}%")
        self.analyzer.set_amplitude(vol / 100.0)

        if 0 <= mode_idx < self.combo_measure_mode.count():
            self.combo_measure_mode.setCurrentIndex(mode_idx)
            total = int(self.combo_measure_mode.currentData() or 3)
            self.progress_bar.setRange(0, total)

        # Keep video sync unchecked on MainWindow (managed inside SyncVerifierWindow)
        self.check_sync_video.setChecked(False)
        self.video_container.setVisible(False)

    def _save_settings(self) -> None:
        """Save settings to QSettings."""
        cur_lang = self.combo_language.currentData()
        if cur_lang:
            self.settings.setValue("app/language", cur_lang)
        self.settings.setValue("obs/host", self.obs_host_input.text().strip())
        self.settings.setValue("obs/port", self.obs_port_input.value())
        self.settings.setValue("obs/password", self.obs_password_input.text())
        self.settings.setValue("obs/sync_video", self.check_sync_video.isChecked())
        total = int(self.combo_measure_mode.currentData() or 3)
        self.progress_bar.setRange(0, total)
        self.settings.setValue("audio/volume_pct", self.vol_slider.value())
        self.settings.setValue("measure/mode_idx", self.combo_measure_mode.currentIndex())

        if self.combo_out_device.count() > 0:
            self.settings.setValue("audio/output_device_name", self.combo_out_device.currentText())
            out_meta = self.combo_out_device.currentData(Qt.ItemDataRole.UserRole + 1)
            if isinstance(out_meta, tuple) and len(out_meta) == 2:
                self.settings.setValue("audio/output_device_raw_name", out_meta[0])
                self.settings.setValue("audio/output_device_hostapi", out_meta[1])
        if self.combo_in_device.count() > 0:
            self.settings.setValue("audio/input_device_name", self.combo_in_device.currentText())
            in_meta = self.combo_in_device.currentData(Qt.ItemDataRole.UserRole + 1)
            if isinstance(in_meta, tuple) and len(in_meta) == 2:
                self.settings.setValue("audio/input_device_raw_name", in_meta[0])
                self.settings.setValue("audio/input_device_hostapi", in_meta[1])

    def _on_volume_changed(self, value: int) -> None:
        self.vol_label.setText(f"{value}%")
        self.analyzer.set_amplitude(value / 100.0)
        self._save_settings()

    def _play_test_tone(self) -> None:
        if self.test_worker is not None and self.test_worker.isRunning():
            return
        if self.worker is not None and self.worker.isRunning():
            return
        out_idx = self.combo_out_device.currentData()
        amp = self.vol_slider.value() / 100.0
        self.test_tone_btn.setEnabled(False)
        self.test_worker = TestToneWorker(out_device_idx=out_idx, amplitude=amp)
        self.test_worker.finished.connect(self._on_test_tone_finished)
        self.test_worker.start()
        self.status_bar.showMessage(t("status_test_tone_played"))

    def _on_test_tone_finished(self) -> None:
        if self.worker is None or not self.worker.isRunning():
            self.test_tone_btn.setEnabled(True)

    @staticmethod
    def _level_bar_style(color: str) -> str:
        return level_bar_style(color)

    def _start_level_monitor(self) -> None:
        # Skip opening real hardware in dummy/test mode
        if os.environ.get("SYNCTONE_TEST_DUMMY_AUDIO", "0") == "1":
            self._level_timer.start()
            return
        try:
            self.level_monitor.start(self.combo_in_device.currentData())
            self._level_timer.start()
        except Exception as e:
            # Meter is a convenience feature: fail silently (no popup) and show the reason as a tooltip
            self._stop_level_monitor()
            self.level_label.setText("N/A")
            self.level_bar.setToolTip(t("audio_level_error", error=str(e)))

    def _stop_level_monitor(self) -> None:
        self._level_timer.stop()
        self.level_monitor.stop()
        self._level_smoothed = 0.0
        self.level_bar.setValue(0)
        self.level_label.setText("-- dB")
        self._set_level_bar_color("#00e676")

    def _set_level_bar_color(self, color: str) -> None:
        if getattr(self, "_level_bar_color", None) != color:
            self._level_bar_color = color
            self.level_bar.setStyleSheet(self._level_bar_style(color))

    def _update_level_meter(self) -> None:
        """Poll peak level and update the meter (dB scale -60..0, fast attack / slow release)."""
        peak = self.level_monitor.read_peak()
        self._level_smoothed, bar_val, color, text = compute_level_meter_display(
            peak, self._level_smoothed
        )
        self.level_bar.setValue(bar_val)
        self._set_level_bar_color(color)
        self.level_label.setText(text)

    def _on_device_selection_changed(self) -> None:
        self._save_settings()
        # Restart live level meter on the newly selected input device (not while measuring)
        if self.worker is None or not self.worker.isRunning():
            self._start_level_monitor()
        self._sync_verifier_targets()

    # --- Device Management ---
    @staticmethod
    def _get_hostapi_rank(hostapi: str) -> int:
        return get_hostapi_rank(hostapi)

    @staticmethod
    def _format_device_label(dev: AudioDeviceInfo, is_output: bool) -> str:
        return format_device_label(dev, is_output=is_output)

    def _populate_device_combo(
        self,
        combo: QComboBox,
        devices: List[AudioDeviceInfo],
        saved_name: str,
        is_output: bool,
        saved_raw_name: str = "",
        saved_hostapi: str = "",
    ) -> None:
        """Sort devices by host API preference, populate combo box, and select the best match."""
        populate_device_combo(
            combo,
            devices,
            saved_name,
            is_output=is_output,
            saved_raw_name=saved_raw_name,
            saved_hostapi=saved_hostapi,
        )

    def _refresh_audio_devices(self) -> None:
        prev_in_idx = self.combo_in_device.currentData()
        self.combo_out_device.blockSignals(True)
        self.combo_in_device.blockSignals(True)
        self.combo_out_device.clear()
        self.combo_in_device.clear()

        try:
            out_devs, in_devs = self.audio_engine.get_devices()
            saved_out = str(self.settings.value("audio/output_device_name", "") or "")
            saved_in = str(self.settings.value("audio/input_device_name", "") or "")
            saved_out_raw = str(self.settings.value("audio/output_device_raw_name", "") or "")
            saved_out_api = str(self.settings.value("audio/output_device_hostapi", "") or "")
            saved_in_raw = str(self.settings.value("audio/input_device_raw_name", "") or "")
            saved_in_api = str(self.settings.value("audio/input_device_hostapi", "") or "")

            self._populate_device_combo(
                self.combo_out_device, out_devs, saved_out, is_output=True,
                saved_raw_name=saved_out_raw, saved_hostapi=saved_out_api,
            )
            self._populate_device_combo(
                self.combo_in_device, in_devs, saved_in, is_output=False,
                saved_raw_name=saved_in_raw, saved_hostapi=saved_in_api,
            )

            self.status_bar.showMessage(t("status_device_refreshed", out_count=len(out_devs), in_count=len(in_devs)))
        except Exception as e:
            QMessageBox.warning(self, t("dialog_device_error_title"), t("dialog_device_error_msg", error=str(e)))
        finally:
            self.combo_out_device.blockSignals(False)
            self.combo_in_device.blockSignals(False)
            if (
                self.combo_in_device.currentData() != prev_in_idx
                and (self.worker is None or not self.worker.isRunning())
            ):
                self._start_level_monitor()

    # --- OBS Integration ---
    def _toggle_obs_connection(self) -> None:
        if self.obs_client.is_connected:
            self.obs_client.disconnect()
            get_logger().info("OBS disconnected")
            self._update_obs_ui_disconnected()
        else:
            host = self.obs_host_input.text().strip() or "localhost"
            port = self.obs_port_input.value()
            password = self.obs_password_input.text()

            self.obs_client.host = host
            self.obs_client.port = port
            self.obs_client.password = password

            try:
                self.obs_client.connect()
                get_logger().info("OBS connected: host=%s port=%d", host, port)
                self._update_obs_ui_connected()
                self._save_settings()
            except Exception as e:
                get_logger().warning("OBS connect failed: host=%s port=%d error=%s", host, port, e)
                self._update_obs_ui_disconnected()
                QMessageBox.critical(
                    self,
                    t("dialog_obs_connect_error_title"),
                    t("dialog_obs_connect_error_msg", port=port, error=str(e))
                )

    def _update_obs_ui_connected(self) -> None:
        self.obs_status_label.setText(t("obs_connected"))
        self.obs_status_label.setStyleSheet("color: #00e676; font-weight: bold;")
        self.obs_connect_btn.setText(t("obs_disconnect"))
        self.obs_host_input.setEnabled(False)
        self.obs_port_input.setEnabled(False)
        self.obs_password_input.setEnabled(False)

        # Load audio sources
        self._reload_obs_sources()

    def _update_obs_ui_disconnected(self) -> None:
        self.obs_status_label.setText(t("obs_disconnected"))
        self.obs_status_label.setStyleSheet("color: #ff5252; font-weight: bold;")
        self.obs_connect_btn.setText(t("obs_connect"))
        self.obs_host_input.setEnabled(True)
        self.obs_port_input.setEnabled(True)
        self.obs_password_input.setEnabled(True)

        self.combo_obs_source.clear()
        self.combo_obs_source.addItem(t("obs_not_connected_source"))
        self.combo_obs_source.setEnabled(False)
        self.btn_fetch_obs.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.current_offset_label.setText(t("current_obs_none"))
        self.diff_offset_label.setText("")
        self._latest_obs_offset = None
        self.btn_apply_obs.setText(t("btn_apply_obs_none"))
        self.btn_apply_obs.setEnabled(False)

        self.combo_obs_video_source.clear()
        self.combo_obs_video_source.addItem(t("obs_not_connected_video_source"))
        self.combo_obs_video_source.setEnabled(False)
        self.current_video_delay_label.setText(t("current_video_delay_none"))
        self._latest_obs_video_delay = None
        self.obs_video_sources.clear()
        self._sync_verifier_targets()

    def _reload_obs_sources(self) -> None:
        self.combo_obs_source.clear()
        self.combo_obs_video_source.clear()
        try:
            self.obs_sources = self.obs_client.get_audio_sources()
            if not self.obs_sources:
                self.combo_obs_source.addItem(t("obs_no_sources"))
                self.combo_obs_source.setEnabled(False)
                self.btn_fetch_obs.setEnabled(False)
                self.apply_btn.setEnabled(False)
                self._latest_obs_offset = None
                self.btn_apply_obs.setText(t("btn_apply_obs_none"))
                self.btn_apply_obs.setEnabled(False)
            else:
                self.combo_obs_source.setEnabled(True)
                self.btn_fetch_obs.setEnabled(True)
                self.apply_btn.setEnabled(True)

                recommended_idx = 0
                for idx, src in enumerate(self.obs_sources):
                    label = _format_obs_audio_label(src)
                    if _is_recommended_obs_source(src):
                        recommended_idx = idx
                    self.combo_obs_source.addItem(label, src)
                    self.combo_obs_source.setItemData(idx, label, Qt.ItemDataRole.ToolTipRole)

                self.combo_obs_source.setCurrentIndex(recommended_idx)
                self._on_obs_source_selected(recommended_idx)

            # Load video sources
            try:
                self.obs_video_sources = self.obs_client.get_video_sources()
                if not self.obs_video_sources:
                    self.combo_obs_video_source.addItem(t("obs_no_video_sources"))
                    self.combo_obs_video_source.setEnabled(False)
                else:
                    self.combo_obs_video_source.setEnabled(True)
                    for v_idx, v_src in enumerate(self.obs_video_sources):
                        v_label = _format_obs_video_label(v_src)
                        self.combo_obs_video_source.addItem(v_label, v_src)
                        self.combo_obs_video_source.setItemData(v_idx, v_label, Qt.ItemDataRole.ToolTipRole)
                    self.combo_obs_video_source.setCurrentIndex(0)
                    self._on_obs_video_source_selected(0)
            except Exception:
                self.combo_obs_video_source.addItem(t("obs_no_video_sources"))
                self.combo_obs_video_source.setEnabled(False)

            self.status_bar.showMessage(t("status_obs_loaded", count=len(self.obs_sources)))
        except Exception as e:
            QMessageBox.warning(self, t("dialog_source_error_title"), t("dialog_source_error_msg", error=str(e)))

    def _on_video_check_toggled(self, checked: bool) -> None:
        self.video_container.setVisible(checked)
        self._save_settings()

    def _on_obs_video_source_selected(self, index: int) -> None:
        if 0 <= index < len(self.obs_video_sources):
            v_src = self.obs_video_sources[index]
            self._latest_obs_video_delay = v_src.render_delay_ms
            self.current_video_delay_label.setText(t("current_video_delay_val", delay=v_src.render_delay_ms))
        else:
            self._latest_obs_video_delay = None
            self.current_video_delay_label.setText(t("current_video_delay_none"))
        self._sync_verifier_targets()

    def _fetch_current_obs_offset(self) -> None:
        """Fetch real-time sync offset from OBS for the currently selected audio source and apply to preview."""
        if not self.obs_client.is_connected:
            return
        src = self._selected_obs_audio_source()
        if src is None:
            return

        try:
            latest_offset = self.obs_client.get_sync_offset(src.name)
            src.sync_offset_ms = latest_offset
            self._latest_obs_offset = latest_offset

            # Update combo text
            self._refresh_selected_audio_label(src)
            self.current_offset_label.setText(t("current_obs_val", offset=latest_offset))

            # Update button in manual adjustment row
            self.btn_apply_obs.setText(t("btn_apply_obs", offset=latest_offset))
            self.btn_apply_obs.setEnabled(True)

            # Automatically reflect to manual adjustment spinbox so user immediately sees waveform shift!
            self.spin_offset.setValue(_obs_offset_to_preview_ms(latest_offset, src))

            self._update_obs_diff_display()
            self.status_bar.showMessage(t("status_fetched_obs", name=src.name, offset=latest_offset))
        except Exception as e:
            QMessageBox.warning(self, t("dialog_fetch_error_title"), t("dialog_fetch_error_msg", error=str(e)))

    def _update_obs_diff_display(self) -> None:
        """Update difference indicator between current OBS offset and target offset."""
        if not self.obs_client.is_connected:
            self.diff_offset_label.setText("")
            return
        src = self._selected_obs_audio_source()
        if src is None:
            self.diff_offset_label.setText("")
            return

        current_ms = float(src.sync_offset_ms)
        spin_ms = round(float(self.spin_offset.value()), 1)
        # If the spinbox is still at 0.0ms before the user applies a measurement, compare against the
        # measured delay so we never show a misleading "-126.0 ms" diff against raw 0.0ms.
        raw_target_ms = (
            self._last_measured_delay_ms
            if (spin_ms == 0.0 and self._last_measured_delay_ms > 0.0 and not self._has_applied_measured)
            else spin_ms
        )
        target_ms = _compute_obs_target_offset(raw_target_ms, src)
        diff = target_ms - current_ms

        if self._last_measured_delay_ms > 0.0 or raw_target_ms > 0.0:
            if abs(diff) < 0.05:
                self.diff_offset_label.setText(t("diff_matched"))
                self.diff_offset_label.setStyleSheet("color: #00e676; font-size: 11px; font-weight: bold;")
            elif diff > 0:
                self.diff_offset_label.setText(t("diff_needed", diff=diff))
                self.diff_offset_label.setStyleSheet("color: #00e5ff; font-size: 11px; font-weight: bold;")
            else:
                self.diff_offset_label.setText(t("diff_value", diff=diff))
                self.diff_offset_label.setStyleSheet("color: #ffca28; font-size: 11px; font-weight: bold;")
        else:
            self.diff_offset_label.setText("")

    def _on_obs_source_selected(self, index: int) -> None:
        if index < 0 or not self.obs_sources:
            return
        src = self.combo_obs_source.itemData(index)
        if isinstance(src, ObsAudioSource):
            self._latest_obs_offset = src.sync_offset_ms
            self.btn_apply_obs.setText(t("btn_apply_obs", offset=src.sync_offset_ms))
            self.btn_apply_obs.setEnabled(True)
            self.current_offset_label.setText(t("current_obs_val", offset=src.sync_offset_ms))
            self._update_obs_diff_display()
            self._sync_verifier_targets()

    # --- Measurement Flow ---
    def _start_measurement(self) -> None:
        out_idx = self.combo_out_device.currentData()
        in_idx = self.combo_in_device.currentData()
        total_runs = int(self.combo_measure_mode.currentData() or 3)

        # Release the mic stream so the measurement stream can use it exclusively;
        # the live meter keeps running, fed by the measurement stream itself.
        self.level_monitor.stop()
        self._level_smoothed = 0.0
        self._level_timer.start()

        self.measure_btn.setEnabled(False)
        self.test_tone_btn.setEnabled(False)
        self.vol_slider.setEnabled(False)
        self.measure_btn.setText(t("btn_measuring", current=1, total=total_runs))
        self.progress_bar.setRange(0, total_runs)
        self.progress_bar.setValue(0)
        self.status_bar.showMessage(t("status_measuring", total=total_runs))

        self.worker = MeasurementWorker(
            analyzer=self.analyzer,
            audio_engine=self.audio_engine,
            out_device_idx=out_idx,
            in_device_idx=in_idx,
            total_runs=total_runs,
        )
        self.worker.step_progress.connect(self._on_step_progress)
        self.worker.finished_measurement.connect(self._on_measurement_finished)
        self.worker.error_occurred.connect(self._on_measurement_error)
        self.worker.level_peak.connect(self.level_monitor.feed)
        self.worker.start()

    def _end_measurement_level_meter(self) -> None:
        """Resume always-on mic level monitoring after a measurement."""
        self._start_level_monitor()

    def _on_step_progress(self, current: int, total: int) -> None:
        self.measure_btn.setText(t("btn_measuring", current=current, total=total))
        self.progress_bar.setValue(current)
        self.status_bar.showMessage(t("status_sampling", current=current, total=total))

    def _on_measurement_finished(self, multi: MultiMeasureResult, best_recorded: np.ndarray) -> None:
        self._end_measurement_level_meter()
        self.measure_btn.setEnabled(True)
        self.test_tone_btn.setEnabled(True)
        self.vol_slider.setEnabled(True)
        self.measure_btn.setText(t("btn_start_measure"))
        self.progress_bar.setValue(self.progress_bar.maximum())

        self.last_multi_result = multi
        self.last_recorded = best_recorded

        self._refresh_measurement_result_labels()

        # Set manual adjustment controls with 0.1ms precision (preserve user's current manual offset!)
        median_ms = max(0.0, multi.median_delay_ms)
        precise_ms = round(median_ms, 1)
        self._last_measured_delay_ms = precise_ms
        self.btn_apply_measured.setEnabled(True)
        get_logger().info(
            "audio measure finished: median=%.1fms runs=%s jitter=%.1fms",
            precise_ms,
            [round(r.delay_ms, 1) for r in multi.individual_results],
            multi.jitter_ms,
        )

        current_offset_ms = round(float(self.spin_offset.value()), 1)
        self._sync_apply_measured_button_text(current_offset_ms)

        self.plot_widget.set_data(
            ref_signal=self.analyzer.reference_signal,
            rec_signal=best_recorded,
            sample_rate=self.analyzer.sample_rate,
            result=multi.best_result,
            initial_offset_ms=current_offset_ms,
        )
        self.status_bar.showMessage(t("status_measured_guide", delay=precise_ms))
        self._update_obs_diff_display()


    def _on_measurement_error(self, error_msg: str) -> None:
        self._end_measurement_level_meter()
        self.measure_btn.setEnabled(True)
        self.test_tone_btn.setEnabled(True)
        self.vol_slider.setEnabled(True)
        self.measure_btn.setText(t("btn_start_measure"))
        self.progress_bar.setValue(0)
        self.status_bar.showMessage(t("status_error"))
        QMessageBox.critical(self, t("dialog_measure_error_title"), t("dialog_measure_error_msg", error=error_msg))

    # --- Manual Adjustment ---
    def _apply_measured_to_adjustment(self) -> None:
        """Apply the last measured delay into manual spinbox, and prompt to apply to OBS if out of sync."""
        if self._last_measured_delay_ms <= 0.0:
            return
        self._has_applied_measured = True
        self.spin_offset.setValue(self._last_measured_delay_ms)
        self.btn_apply_measured.setText(t("btn_applied_measured", delay=self._last_measured_delay_ms))
        self.status_bar.showMessage(t("status_applied_adj", delay=self._last_measured_delay_ms))
        self._update_obs_diff_display()
        self._prompt_apply_to_obs_if_diff(self._last_measured_delay_ms)

    def _prompt_apply_to_obs_if_diff(self, measured_ms: float) -> None:
        """Prompt to apply the measured offset to OBS when connected and the source offset differs."""
        if not self.obs_client.is_connected:
            return
        src = self._selected_obs_audio_source()
        if src is None:
            return
        target_int_ms = int(round(_compute_obs_target_offset(measured_ms, src)))
        if target_int_ms == src.sync_offset_ms:
            return

        diff = target_int_ms - src.sync_offset_ms
        diff_str = f"+{diff} ms" if diff > 0 else f"{diff} ms"
        confirm = QMessageBox.question(
            self,
            t("dialog_confirm_apply_title"),
            t(
                "dialog_prompt_apply_after_graph_msg",
                measured=measured_ms,
                name=src.name,
                current=src.sync_offset_ms,
                target=target_int_ms,
                diff=diff_str,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        try:
            actual_audio_ms = self._apply_audio_offset(src, target_int_ms)
            self.status_bar.showMessage(t("status_applied_obs", name=src.name, offset=actual_audio_ms))
        except Exception as e:
            QMessageBox.critical(self, t("dialog_apply_error_title"), t("dialog_apply_error_msg", error=str(e)))

    def _apply_obs_to_adjustment(self) -> None:
        """Apply current OBS offset to manual adjustment to preview current OBS alignment."""
        if self._latest_obs_offset is None:
            return
        src = self._selected_obs_audio_source()
        self.spin_offset.setValue(_obs_offset_to_preview_ms(self._latest_obs_offset, src))
        self._update_obs_diff_display()
        src_name = src.name if src is not None else ""
        self.status_bar.showMessage(t("status_fetched_obs", name=src_name, offset=self._latest_obs_offset))

    def _reset_offset_to_zero(self) -> None:
        """Reset manual offset to 0ms to inspect uncorrected raw delay."""
        self.spin_offset.setValue(0.0)
        if self._last_measured_delay_ms > 0.0:
            self.btn_apply_measured.setText(t("btn_apply_measured", delay=self._last_measured_delay_ms))
        self._update_obs_diff_display()
        self.status_bar.showMessage(t("status_reset_zero"))

    def _adjust_offset(self, delta: float) -> None:
        """Adjust offset by a relative delta (+1, -1, +0.1, -0.1 ms)."""
        new_val = max(0.0, min(self.spin_offset.maximum(), self.spin_offset.value() + delta))
        self.spin_offset.setValue(round(new_val, 1))

    def _sync_apply_measured_button_text(self, value: Optional[float] = None) -> None:
        """Show 'applied' on the measured-delay button when the manual offset matches it."""
        if self._last_measured_delay_ms <= 0.0:
            self.btn_apply_measured.setText(t("btn_apply_measured_unmeasured"))
            return
        cur_val = self.spin_offset.value() if value is None else value
        key = "btn_applied_measured" if abs(cur_val - self._last_measured_delay_ms) < 0.05 else "btn_apply_measured"
        self.btn_apply_measured.setText(t(key, delay=self._last_measured_delay_ms))

    def _on_spinbox_changed(self, value: float) -> None:
        self.slider_offset.blockSignals(True)
        slider_val = int(round(min(1000.0, value) * 10))
        self.slider_offset.setValue(slider_val)
        self.slider_offset.blockSignals(False)
        self.plot_widget.update_manual_offset(float(value))
        self._sync_apply_measured_button_text(value)
        self._update_obs_diff_display()

    def _on_slider_changed(self, value: int) -> None:
        float_val = value / 10.0
        self.spin_offset.blockSignals(True)
        self.spin_offset.setValue(float_val)
        self.spin_offset.blockSignals(False)
        self.plot_widget.update_manual_offset(float_val)
        self._sync_apply_measured_button_text(float_val)
        self._update_obs_diff_display()

    # --- Apply to OBS ---
    def _apply_offset_to_obs(self) -> None:
        """Apply the manual offset to the selected OBS audio (and optionally video) source."""
        if not self.obs_client.is_connected:
            QMessageBox.warning(self, t("dialog_obs_unconnected_title"), t("dialog_obs_unconnected_msg"))
            return

        src = self._selected_obs_audio_source()
        if src is None:
            return

        raw_offset_ms = round(self.spin_offset.value(), 1)
        # Round to integer for OBS Studio compatibility (negative for mic/input, positive for output/backing)
        target_int_ms = int(round(_compute_obs_target_offset(raw_offset_ms, src)))
        video_target_int_ms = 0 if _is_input_obs_source(src) else int(round(raw_offset_ms))
        video_src = self._selected_obs_video_source() if self.check_sync_video.isChecked() else None

        if not self._confirm_apply_to_obs(src, video_src, target_int_ms):
            return

        try:
            actual_audio_ms = self._apply_audio_offset(src, target_int_ms)
            if video_src:
                actual_vid_ms = self._apply_video_delay(video_src, video_target_int_ms)
                self._notify_applied_with_video(src.name, actual_audio_ms, video_src.name, actual_vid_ms)
            else:
                QMessageBox.information(
                    self,
                    t("dialog_applied_title"),
                    t("dialog_applied_msg", name=src.name, target=actual_audio_ms)
                )
                self.status_bar.showMessage(t("status_applied_obs", name=src.name, offset=actual_audio_ms))
        except Exception as e:
            QMessageBox.critical(self, t("dialog_apply_error_title"), t("dialog_apply_error_msg", error=str(e)))

    def _confirm_apply_to_obs(
        self, src: ObsAudioSource, video_src: Optional[ObsVideoSource], target_int_ms: int
    ) -> bool:
        """Ask the user to confirm applying offsets to OBS. Returns True if confirmed."""
        if video_src:
            raw_video_ms = 0 if _is_input_obs_source(src) else abs(target_int_ms)
            video_target_ms = min(MAX_RENDER_DELAY_MS, raw_video_ms)
            limit_note = f"\n{t('warn_render_delay_limit')}" if raw_video_ms > MAX_RENDER_DELAY_MS else ""
            confirm_msg = t(
                "dialog_confirm_apply_with_video_msg",
                audio_name=src.name,
                audio_target=target_int_ms,
                video_name=video_src.name,
                video_target=video_target_ms,
                limit_note=limit_note,
            )
        else:
            diff = target_int_ms - src.sync_offset_ms
            diff_str = f"+{diff} ms" if diff > 0 else f"{diff} ms"
            confirm_msg = t(
                "dialog_confirm_apply_msg",
                name=src.name,
                current=src.sync_offset_ms,
                target=target_int_ms,
                diff=diff_str,
            )

        confirm = QMessageBox.question(
            self,
            t("dialog_confirm_apply_title"),
            confirm_msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return confirm == QMessageBox.StandardButton.Yes

    def _apply_audio_offset(self, src: ObsAudioSource, target_int_ms: int) -> int:
        """Set the audio sync offset on OBS and refresh related UI. Returns the actual value."""
        actual_audio_ms = self.obs_client.set_sync_offset(src.name, target_int_ms)
        get_logger().info("apply audio offset: source=%r target=%dms actual=%dms", src.name, target_int_ms, actual_audio_ms)
        src.sync_offset_ms = actual_audio_ms
        self._has_applied_measured = True
        if isinstance(actual_audio_ms, int):
            self._latest_obs_offset = actual_audio_ms
            self.btn_apply_obs.setText(t("btn_apply_obs", offset=actual_audio_ms))
            self.btn_apply_obs.setEnabled(True)
        self.current_offset_label.setText(t("current_obs_val", offset=actual_audio_ms))
        self._refresh_selected_audio_label(src)
        self._update_obs_diff_display()
        return actual_audio_ms

    def _notify_applied_with_video(
        self, audio_name: str, audio_ms: int, video_name: str, video_ms: int
    ) -> None:
        """Show the success dialog / status message after applying audio + video offsets."""
        QMessageBox.information(
            self,
            t("dialog_applied_title"),
            t(
                "dialog_applied_with_video_msg",
                audio_name=audio_name,
                audio_target=audio_ms,
                video_name=video_name,
                video_target=video_ms,
            ),
        )
        self.status_bar.showMessage(
            t(
                "status_applied_obs_with_video",
                audio_name=audio_name,
                audio_offset=audio_ms,
                video_name=video_name,
                video_offset=video_ms,
            )
        )

    def _selected_obs_audio_source(self) -> Optional[ObsAudioSource]:
        """Return the OBS audio source currently selected in the combo box (or None)."""
        idx = self.combo_obs_source.currentIndex()
        if idx < 0 or not self.obs_sources:
            return None
        src = self.combo_obs_source.itemData(idx)
        return src if isinstance(src, ObsAudioSource) else None

    def _selected_obs_video_source(self) -> Optional[ObsVideoSource]:
        """Return the OBS video source currently selected in the combo box (or None)."""
        v_idx = self.combo_obs_video_source.currentIndex()
        if not (0 <= v_idx < len(self.obs_video_sources)):
            return None
        v_src = self.combo_obs_video_source.itemData(v_idx)
        return v_src if isinstance(v_src, ObsVideoSource) else None

    def _refresh_selected_audio_label(self, src: ObsAudioSource) -> None:
        """Re-render the combo label of the selected audio source after its offset changed."""
        _set_combo_item_label(self.combo_obs_source, self.combo_obs_source.currentIndex(), _format_obs_audio_label(src))

    def _apply_video_delay(self, v_src: ObsVideoSource, target_ms: int) -> int:
        """Set render delay on OBS for the selected video source and refresh related UI."""
        actual_vid_ms = self.obs_client.set_render_delay(v_src.name, target_ms)
        v_src.render_delay_ms = actual_vid_ms
        self._latest_obs_video_delay = actual_vid_ms
        _set_combo_item_label(
            self.combo_obs_video_source,
            self.combo_obs_video_source.currentIndex(),
            _format_obs_video_label(v_src),
        )
        self.current_video_delay_label.setText(t("current_video_delay_val", delay=actual_vid_ms))
        return actual_vid_ms

    def _get_selected_obs_source_name(self) -> Optional[str]:
        """Helper to get currently selected OBS audio source name if connected."""
        if not self.obs_client.is_connected:
            return None
        src = self._selected_obs_audio_source()
        return src.name if src is not None else None

    def _get_selected_obs_video_source_name(self) -> Optional[str]:
        """Helper to get currently selected OBS video source name if connected and video sync is enabled."""
        if not self.obs_client.is_connected or not self.check_sync_video.isChecked():
            return None
        v_src = self._selected_obs_video_source()
        return v_src.name if v_src is not None else None

    def _sync_verifier_targets(self) -> None:
        """Keep the open verifier window's device, audio source, and video source in sync."""
        if self.verifier_window is not None and self.verifier_window.isVisible():
            self.verifier_window.update_device_and_source(
                self.combo_out_device.currentData(),
                self._get_selected_obs_source_name(),
                self._get_selected_obs_video_source_name(),
            )

    def _open_verifier_window(self) -> None:
        """Open or focus the independent AV Sync Verifier window."""
        out_idx = self.combo_out_device.currentData()
        cur_source = self._get_selected_obs_source_name()
        cur_video_source = self._get_selected_obs_video_source_name()

        if self.verifier_window is None or not self.verifier_window.isVisible():
            if self.verifier_window is not None:
                try:
                    self.verifier_window.close()
                    self.verifier_window.deleteLater()
                except Exception:
                    pass
                self.verifier_window = None
            dummy = os.environ.get("SYNCTONE_TEST_DUMMY_AUDIO", "0") == "1"
            win = SyncVerifierWindow(
                obs_client=self.obs_client,
                output_device_idx=out_idx,
                current_obs_source=cur_source,
                current_obs_video_source=cur_video_source,
                on_offset_changed_cb=self._on_verifier_offset_changed,
                on_video_delay_changed_cb=self._on_verifier_video_delay_changed,
                dummy_mode=dummy,
                parent=self,
            )
            win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            win.destroyed.connect(lambda: setattr(self, "verifier_window", None))
            self.verifier_window = win
            self.verifier_window.show()
        else:
            self.verifier_window.update_device_and_source(out_idx, cur_source, cur_video_source)
            self.verifier_window.raise_()
            self.verifier_window.activateWindow()

    def _update_stability_and_level_badge(
        self,
        multi: MultiMeasureResult,
        recorded: Optional[np.ndarray] = None,
    ) -> None:
        """Update jitter/stability badge and append audio level diagnostics (clipping/low volume)."""
        if len(multi.individual_results) > 1:
            jitter = multi.jitter_ms
            if jitter < 0.05:
                stab_txt = t("badge_perfect")
                stab_color = "#00e676"
            elif jitter <= 1.0:
                stab_txt = t("badge_max_diff_stable", diff=jitter)
                stab_color = "#00e676"
            elif jitter <= 3.0:
                stab_txt = t("badge_max_diff_moderate", diff=jitter)
                stab_color = "#ffca28"
            else:
                stab_txt = t("badge_max_diff_noisy", diff=jitter)
                stab_color = "#ff5252"
        else:
            conf_pct = int(multi.overall_confidence * 100)
            stab_txt = t("badge_confidence", conf=conf_pct)
            stab_color = "#00e676" if conf_pct >= 60 else "#ffca28"

        # Check recorded signal peak level for clipping (>0.98) or near-silence (<0.015)
        if recorded is not None and len(recorded) > 0:
            peak_amp = float(np.max(np.abs(recorded)))
            if peak_amp >= 0.98:
                stab_txt = f"{stab_txt}\n{t('warn_clipping')}"
                stab_color = "#ffca28"
            elif 0.0 < peak_amp < 0.015:
                stab_txt = f"{stab_txt}\n{t('warn_low_volume')}"
                stab_color = "#ff5252"

        self.jitter_badge.setText(stab_txt)
        self.jitter_badge.setStyleSheet(f"color: {stab_color}; font-weight: bold; font-size: 11px;")

    def _on_verifier_offset_changed(self, new_val: float) -> None:
        """Callback when offset is trimmed from the verifier window."""
        self.spin_offset.blockSignals(True)
        self.spin_offset.setValue(new_val)
        self.spin_offset.blockSignals(False)
        self.slider_offset.blockSignals(True)
        self.slider_offset.setValue(int(round(min(1000.0, new_val) * 10)))
        self.slider_offset.blockSignals(False)
        self.plot_widget.update_manual_offset(new_val)
        target_int = int(round(new_val))
        self._latest_obs_offset = target_int

        # Update audio source combo & label in MainWindow
        idx = self.combo_obs_source.currentIndex()
        if 0 <= idx < len(self.obs_sources):
            src = self.obs_sources[idx]
            src.sync_offset_ms = target_int
            self.current_offset_label.setText(t("current_obs_val", offset=target_int))
            _set_combo_item_label(self.combo_obs_source, idx, _format_obs_audio_label(src))

        # Also synchronize linked video source render delay if enabled
        if self.obs_client.is_connected and self.check_sync_video.isChecked():
            v_src = self._selected_obs_video_source()
            if v_src is not None:
                try:
                    self._apply_video_delay(v_src, target_int)
                except Exception:
                    pass

        self._update_obs_diff_display()

    def _on_verifier_video_delay_changed(self, actual_vid_ms: int) -> None:
        """Callback when video render delay is adjusted from the verifier window (audio offset stays untouched)."""
        v_src = self._selected_obs_video_source()
        if v_src is not None:
            v_src.render_delay_ms = actual_vid_ms
            _set_combo_item_label(
                self.combo_obs_video_source,
                self.combo_obs_video_source.currentIndex(),
                _format_obs_video_label(v_src),
            )
        self._latest_obs_video_delay = actual_vid_ms
        self.current_video_delay_label.setText(t("current_video_delay_val", delay=actual_vid_ms))


    def closeEvent(self, event):
        self._level_timer.stop()
        self.level_monitor.stop()
        if self.test_worker is not None and self.test_worker.isRunning():
            self.test_worker.requestInterruption()
            self.test_worker.wait(5000)
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait(5000)
        if self.verifier_window is not None:
            try:
                self.verifier_window.close()
                self.verifier_window.deleteLater()
                self.verifier_window = None
            except Exception:
                pass
        self._save_settings()
        super().closeEvent(event)


def main():
    from PySide6.QtCore import QDir, QLockFile

    app = QApplication(sys.argv)
    lock_file = QLockFile(os.path.join(QDir.tempPath(), "SyncTone.lock"))
    lock_file.setStaleLockTime(0)
    if not lock_file.tryLock(100):
        QMessageBox.information(
            None,
            "SyncTone",
            "SyncTone はすでに起動しています。\n(SyncTone is already running.)",
        )
        sys.exit(0)

    window = MainWindow()
    window.show()
    exit_code = app.exec()
    lock_file.unlock()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
