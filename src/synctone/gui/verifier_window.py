"""Real-time AV Sync and Auditory Verification Window (AV Sync Checker)."""

from typing import Optional, Callable
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSlider, QSpinBox, QComboBox, QFrame, QFileDialog,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeyEvent

from synctone.core.av_analysis import AvOffsetResult
from synctone.core.verifier_audio import SyncAudioPlayer
from synctone.core.app_logger import get_logger
from synctone.gui.game_capture import GameCaptureTargetWindow, _D3D11Presenter  # noqa: F401
from synctone.gui.settings_store import AUTO_SCENE_CONSENT_KEY
from synctone.gui.styles import VERIFIER_DIALOG_QSS
from synctone.gui.sync_canvas import SyncCanvas  # noqa: F401 (re-exported)
from synctone.gui.verifier_auto_measure import AutoMeasureMixin
from synctone.gui.workers import RecordingAnalysisWorker
from synctone.obs.client import (
    MAX_RENDER_DELAY_MS,
    MEASUREMENT_GAME_SOURCE_NAME,
    MEASUREMENT_WINDOW_SOURCE_NAME,
    ObsClient,
)
from synctone.i18n import t

# Analysis workers still running after their window was closed (kept alive until they finish)
_orphan_workers: list = []


class SyncVerifierWindow(AutoMeasureMixin, QDialog):
    """Independent verification window for real-time auditory & visual sync testing."""

    # Tempo used during automatic recording measurement (non-commensurate with 30/60 fps)
    ANALYSIS_BPM = 110
    AUTO_RECORD_SECONDS = 8
    AUTO_VIDEO_POLL_INTERVAL_MS = 250
    AUTO_VIDEO_MAX_POLLS = 48               # up to 12.0 s waiting for OBS first-time capture hook
    AUTO_VIDEO_REFRESH_AT_POLLS = (10, 22)  # nudge OBS source visibility at 2.5 s and 5.5 s if still black

    # Thresholds for 3-tier AV offset verdict (based on 60 fps = 16.7 ms/frame)
    OFFSET_OK_MS = 17.0     # <= 17 ms (~1 frame): practically in sync
    OFFSET_MINOR_MS = 33.0  # <= 33 ms (~2 frames): minor offset
    APPLY_HIDE_THRESHOLD_MS = 3.0    # hide noisy apply button when already within ±3 ms
    AUTO_CALIBRATE_MAX_ROUNDS = 3    # max closed-loop passes (measure -> apply -> verify)
    AUTO_CALIBRATE_CONVERGE_MS = 5.0 # stop early once |offset| <= 5 ms
    AUTO_CALIBRATE_VERIFY_SECONDS = 6

    CONSENT_SETTINGS_KEY = AUTO_SCENE_CONSENT_KEY

    def __init__(
        self,
        obs_client: ObsClient,
        output_device_idx: Optional[int] = None,
        current_obs_source: Optional[str] = None,
        current_obs_video_source: Optional[str] = None,
        on_offset_changed_cb: Optional[Callable[[float], None]] = None,
        on_video_delay_changed_cb: Optional[Callable[[int], None]] = None,
        dummy_mode: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.obs_client = obs_client
        self.output_device_idx = output_device_idx
        self.current_obs_source = current_obs_source
        self.current_obs_video_source = current_obs_video_source
        self.on_offset_changed_cb = on_offset_changed_cb
        self.on_video_delay_changed_cb = on_video_delay_changed_cb
        self.dummy_mode = dummy_mode
        self._analysis_worker: Optional[RecordingAnalysisWorker] = None
        self.last_analysis_result: Optional[AvOffsetResult] = None
        self._pending_apply_delta: Optional[int] = None
        self._pending_apply_is_video: bool = False
        self.game_capture_window: Optional[GameCaptureTargetWindow] = None

        # Auto-recording state
        self._auto_recording: bool = False
        self._obs_recording_started: bool = False
        self._auto_record_remaining: int = 0
        self._pre_auto_was_running: bool = False
        self._pre_auto_bpm: int = 120
        self._pre_auto_scene: Optional[str] = None
        self._auto_opened_game_capture: bool = False
        self._auto_capture_source: str = ""
        self._video_poll_count: int = 0
        self._auto_calibrate_active: bool = False
        self._auto_calibrate_round: int = 0
        self._auto_initial_video_delay: Optional[int] = None
        self._auto_best_candidate: Optional[tuple] = None
        self._auto_calibrate_history: list[int] = []
        self._auto_record_timer = QTimer(self)
        self._auto_record_timer.setInterval(1000)
        self._auto_record_timer.timeout.connect(self._on_auto_record_tick)
        self._wait_for_video_timer = QTimer(self)
        self._wait_for_video_timer.setInterval(self.AUTO_VIDEO_POLL_INTERVAL_MS)
        self._wait_for_video_timer.timeout.connect(self._on_wait_for_video_tick)

        self.player = SyncAudioPlayer(
            sample_rate=48000,
            bpm=120.0,
            amplitude=0.5,
            output_device_idx=self.output_device_idx,
            dummy_mode=self.dummy_mode,
        )

        self.resize(860, 560)
        self.setMinimumSize(780, 480)
        self._apply_dark_theme()
        self._init_ui()
        self.retranslate_ui()

    def _apply_dark_theme(self) -> None:
        self.setStyleSheet(VERIFIER_DIALOG_QSS)

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # 1. OBS Capture Instruction Banner
        self.hint_banner = QFrame()
        self.hint_banner.setObjectName("obs_hint_banner")
        banner_layout = QHBoxLayout(self.hint_banner)
        banner_layout.setContentsMargins(8, 6, 8, 6)
        self.label_hint = QLabel()
        self.label_hint.setStyleSheet("color: #82b1ff; font-weight: bold; font-size: 11px;")
        self.label_hint.setWordWrap(True)
        banner_layout.addWidget(self.label_hint, stretch=1)

        self.btn_game_capture = QPushButton()
        self.btn_game_capture.setObjectName("game_capture_btn")
        self.btn_game_capture.clicked.connect(self._open_game_capture_window)
        banner_layout.addWidget(self.btn_game_capture)

        self.btn_revoke_consent = QPushButton()
        self.btn_revoke_consent.setObjectName("revoke_consent_btn")
        self.btn_revoke_consent.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid #3d3d56; color: #aaaacc; "
            "font-size: 11px; padding: 4px 8px; border-radius: 4px; }"
            "QPushButton:hover { color: #ffffff; border-color: #82aaff; }"
        )
        self.btn_revoke_consent.clicked.connect(self._on_revoke_consent_clicked)
        banner_layout.addWidget(self.btn_revoke_consent)
        main_layout.addWidget(self.hint_banner)

        # 2. Visual Animation Canvas (unified visual + analysis canvas)
        self.canvas = SyncCanvas(self.player, self)
        main_layout.addWidget(self.canvas, stretch=1)

        # 3. Control Panel
        self.ctrl_panel = QFrame()
        self.ctrl_panel.setObjectName("ctrl_panel")
        ctrl_layout = QVBoxLayout(self.ctrl_panel)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(8)

        # Row 1: Play/Stop + Tempo + Volume + Auto Measure + File Analyze
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        self.btn_play = QPushButton()
        self.btn_play.setObjectName("play_btn")
        self.btn_play.setMinimumWidth(140)
        self.btn_play.clicked.connect(self._toggle_playback)
        row1.addWidget(self.btn_play)

        self.label_tempo = QLabel()
        row1.addWidget(self.label_tempo)

        self.spin_bpm = QSpinBox()
        self.spin_bpm.setRange(40, 240)
        self.spin_bpm.setValue(120)
        self.spin_bpm.setSuffix(" BPM")
        self.spin_bpm.setFixedWidth(118)
        self.spin_bpm.valueChanged.connect(self._on_bpm_changed)
        row1.addWidget(self.spin_bpm)

        self.label_volume = QLabel()
        row1.addWidget(self.label_volume)

        self.slider_volume = QSlider(Qt.Orientation.Horizontal)
        self.slider_volume.setRange(10, 100)
        self.slider_volume.setValue(50)
        self.slider_volume.setFixedWidth(90)
        self.slider_volume.valueChanged.connect(self._on_volume_changed)
        row1.addWidget(self.slider_volume)

        row1.addStretch()

        self.btn_auto_measure = QPushButton()
        self.btn_auto_measure.setObjectName("auto_measure_btn")
        self.btn_auto_measure.clicked.connect(self._on_auto_measure_clicked)
        row1.addWidget(self.btn_auto_measure)

        self.btn_analyze = QPushButton()
        self.btn_analyze.setObjectName("analyze_btn")
        self.btn_analyze.clicked.connect(self._choose_and_analyze_recording)
        row1.addWidget(self.btn_analyze)
        ctrl_layout.addLayout(row1)

        # Row 2: Persistent In-Window Analysis Result Card
        self.result_frame = QFrame()
        self.result_frame.setObjectName("result_frame")
        res_layout = QHBoxLayout(self.result_frame)
        res_layout.setContentsMargins(8, 6, 8, 6)
        res_layout.setSpacing(10)

        res_text_layout = QVBoxLayout()
        res_text_layout.setContentsMargins(0, 0, 0, 0)
        res_text_layout.setSpacing(2)

        self.label_result_main = QLabel()
        self.label_result_main.setStyleSheet("color: #d8d8ee; font-weight: bold; font-size: 12px;")
        self.label_result_main.setWordWrap(True)
        res_text_layout.addWidget(self.label_result_main)

        self.label_result_sub = QLabel()
        self.label_result_sub.setStyleSheet("color: #9999bb; font-size: 11px;")
        self.label_result_sub.setWordWrap(True)
        res_text_layout.addWidget(self.label_result_sub)

        res_layout.addLayout(res_text_layout, stretch=1)

        self.btn_apply_result = QPushButton()
        self.btn_apply_result.setObjectName("apply_result_btn")
        self.btn_apply_result.setVisible(False)
        self.btn_apply_result.clicked.connect(self._apply_analysis_result)
        res_layout.addWidget(self.btn_apply_result)

        ctrl_layout.addWidget(self.result_frame)

        # Row 3: OBS Direct Trim Shortcut Bar
        self.obs_trim_frame = QFrame()
        self.obs_trim_frame.setObjectName("obs_trim_frame")
        obs_trim_layout = QHBoxLayout(self.obs_trim_frame)
        obs_trim_layout.setContentsMargins(0, 4, 0, 0)
        obs_trim_layout.setSpacing(5)

        self.label_obs_trim_title = QLabel()
        self.label_obs_trim_title.setStyleSheet("font-weight: bold; color: #82aaff; font-size: 11px;")
        obs_trim_layout.addWidget(self.label_obs_trim_title)

        self.combo_video_source = QComboBox()
        self.combo_video_source.setMinimumWidth(160)
        self.combo_video_source.setMaximumWidth(230)
        self.combo_video_source.currentIndexChanged.connect(self._on_video_source_selected)
        obs_trim_layout.addWidget(self.combo_video_source)

        self.label_obs_info = QLabel()
        self.label_obs_info.setStyleSheet("color: #bbbbcc; font-size: 11px;")
        obs_trim_layout.addWidget(self.label_obs_info)

        obs_trim_layout.addStretch()

        # Negative trim buttons: -20ms, -5ms, -1ms
        for delta in [-20, -5, -1]:
            btn = QPushButton(f"{delta}ms")
            btn.setObjectName("trim_btn")
            btn.setMinimumWidth(52)
            btn.clicked.connect(lambda checked, d=delta: self._adjust_obs_offset(d))
            obs_trim_layout.addWidget(btn)

        # Direct numeric input spinbox for OBS delay
        self.spin_obs_delay = QSpinBox()
        self.spin_obs_delay.setObjectName("obs_delay_spin")
        self.spin_obs_delay.setRange(0, 5000)
        self.spin_obs_delay.setSuffix(" ms")
        self.spin_obs_delay.setFixedWidth(104)
        self.spin_obs_delay.editingFinished.connect(self._on_obs_delay_spin_finished)
        obs_trim_layout.addWidget(self.spin_obs_delay)

        # Positive trim buttons: +1ms, +5ms, +20ms
        for delta in [1, 5, 20]:
            btn = QPushButton(f"+{delta}ms")
            btn.setObjectName("trim_btn")
            btn.setMinimumWidth(52)
            btn.clicked.connect(lambda checked, d=delta: self._adjust_obs_offset(d))
            obs_trim_layout.addWidget(btn)

        ctrl_layout.addWidget(self.obs_trim_frame)
        main_layout.addWidget(self.ctrl_panel)

    def retranslate_ui(self) -> None:
        """Update strings to current locale."""
        self.setWindowTitle(t("verifier_title"))
        self.label_hint.setText(t("verifier_obs_hint"))
        self.btn_game_capture.setText(t("verifier_game_capture_btn"))
        self.btn_revoke_consent.setText(t("verifier_revoke_consent_btn"))
        self._update_consent_button()
        if self.game_capture_window is not None:
            self.game_capture_window.setTitle(t("verifier_game_capture_title"))
        self.label_tempo.setText(t("verifier_tempo"))
        self.label_volume.setText(t("verifier_volume"))
        self.label_obs_trim_title.setText(
            t("verifier_obs_video_trim") if self.current_obs_video_source else t("verifier_obs_trim")
        )
        self._update_measure_buttons()
        self._update_play_button_text()
        self._refresh_obs_info()
        if self.last_analysis_result is None and not self._auto_recording and self._analysis_worker is None:
            self.label_result_main.setText(t("verifier_result_idle_title"))
            self.label_result_sub.setText(t("verifier_result_idle_desc"))
            self.btn_apply_result.setVisible(False)
        elif self.last_analysis_result is not None and not self._auto_recording and self._analysis_worker is None:
            self._render_analysis_result(self.last_analysis_result)

    def _update_play_button_text(self) -> None:
        if self.player.is_running:
            self.btn_play.setObjectName("stop_btn")
            self.btn_play.setText(t("verifier_stop"))
        else:
            self.btn_play.setObjectName("play_btn")
            self.btn_play.setText(t("verifier_play"))
        self.btn_play.style().unpolish(self.btn_play)
        self.btn_play.style().polish(self.btn_play)

    def _update_measure_buttons(self) -> None:
        is_busy = self._analysis_worker is not None
        if self._auto_recording:
            self.btn_auto_measure.setEnabled(True)
            self.btn_auto_measure.setText(t("verifier_auto_cancel"))
            self.btn_analyze.setEnabled(False)
            self.btn_analyze.setText(t("verifier_analyze_btn"))
        elif is_busy:
            self.btn_auto_measure.setEnabled(False)
            self.btn_auto_measure.setText(t("verifier_auto_measure_btn"))
            self.btn_analyze.setEnabled(False)
            self.btn_analyze.setText(t("verifier_analyze_running"))
        else:
            self.btn_auto_measure.setEnabled(bool(self.obs_client.is_connected))
            self.btn_auto_measure.setText(t("verifier_auto_measure_btn"))
            self.btn_analyze.setEnabled(True)
            self.btn_analyze.setText(t("verifier_analyze_btn"))

    def _populate_video_sources(self) -> None:
        """Fetch OBS video sources into combo_video_source (preserving current selection if possible)."""
        self.combo_video_source.blockSignals(True)
        self.combo_video_source.clear()
        if not self.obs_client.is_connected:
            self.combo_video_source.setVisible(False)
            self.combo_video_source.blockSignals(False)
            return

        sources = []
        try:
            raw_sources = self.obs_client.get_video_sources()
            if isinstance(raw_sources, list):
                sources = [
                    s for s in raw_sources
                    if getattr(s, "name", "") not in (MEASUREMENT_WINDOW_SOURCE_NAME, MEASUREMENT_GAME_SOURCE_NAME)
                ]
        except Exception:
            sources = []

        if not sources:
            self.combo_video_source.setVisible(False)
            self.combo_video_source.blockSignals(False)
            return

        self.combo_video_source.setVisible(True)
        selected_idx = 0
        for idx, s in enumerate(sources):
            self.combo_video_source.addItem(s.name, s.name)
            if self.current_obs_video_source and s.name == self.current_obs_video_source:
                selected_idx = idx
        self.combo_video_source.setCurrentIndex(selected_idx)
        self.current_obs_video_source = self.combo_video_source.currentData()
        self.combo_video_source.blockSignals(False)

    def _on_video_source_selected(self, index: int) -> None:
        if index < 0:
            return
        name = self.combo_video_source.itemData(index)
        if name:
            self.current_obs_video_source = str(name)
            self._refresh_obs_info()

    def _refresh_obs_info(self) -> None:
        if self.obs_client.is_connected and self.combo_video_source.count() == 0:
            self._populate_video_sources()
        elif not self.obs_client.is_connected:
            self.combo_video_source.setVisible(False)

        self.label_obs_trim_title.setText(
            t("verifier_obs_video_trim") if self.current_obs_video_source else t("verifier_obs_trim")
        )
        target_name = self.current_obs_video_source or self.current_obs_source
        self._update_measure_buttons()
        if not self.obs_client.is_connected or not target_name:
            self.label_obs_info.setVisible(True)
            self.label_obs_info.setText(t("verifier_obs_not_connected"))
            self.obs_trim_frame.setEnabled(False)
            return

        self.obs_trim_frame.setEnabled(True)
        try:
            if self.current_obs_video_source:
                cur_val = self.obs_client.get_render_delay(self.current_obs_video_source)
                self.spin_obs_delay.setRange(0, MAX_RENDER_DELAY_MS)
            else:
                cur_val = self.obs_client.get_sync_offset(target_name)
                self.spin_obs_delay.setRange(0, 5000)
            self.spin_obs_delay.blockSignals(True)
            self.spin_obs_delay.setValue(int(cur_val))
            self.spin_obs_delay.blockSignals(False)
            if not self.combo_video_source.isHidden():
                self.label_obs_info.setVisible(False)
            else:
                self.label_obs_info.setVisible(True)
                self.label_obs_info.setText(
                    f"{t('verifier_target_source', name=target_name)} | {t('verifier_obs_current', offset=cur_val)}"
                )
        except Exception:
            self.label_obs_info.setVisible(True)
            self.label_obs_info.setText(t("verifier_obs_not_connected"))

    def _toggle_playback(self) -> None:
        if self.player.is_running:
            self.player.stop()
        else:
            self.player.start()
        self._update_play_button_text()

    def _open_game_capture_window(self) -> None:
        """Open (or re-show) a top-level native D3D11 window that OBS 'Game Capture' can hook directly."""
        if self.game_capture_window is None:
            self.game_capture_window = GameCaptureTargetWindow(self.canvas, self._toggle_playback)
        self.game_capture_window.setTitle(t("verifier_game_capture_title"))
        self.game_capture_window.show()
        self.game_capture_window.resume_timer()
        self.game_capture_window.raise_()
        self.game_capture_window.requestActivate()

    # --- Recording analysis ---
    def _choose_and_analyze_recording(self) -> None:
        """Let the user pick an OBS recording and analyze it in the background."""
        if self._analysis_worker is not None or self._auto_recording:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, t("verifier_analyze_file_title"), "", t("verifier_analyze_file_filter")
        )
        if path:
            self.start_recording_analysis(path)

    def start_recording_analysis(self, path: str, wrap_phase: float = 0.5) -> None:
        """Start analyzing the given recording file (result shown in the window when finished)."""
        if self._analysis_worker is not None:
            return
        self.btn_apply_result.setVisible(False)
        self._show_result_message(t("verifier_analyze_running"), path)
        self._analysis_worker = RecordingAnalysisWorker(path, wrap_phase=wrap_phase)
        self._analysis_worker.finished_analysis.connect(self._on_analysis_finished)
        self._analysis_worker.error_occurred.connect(self._on_analysis_error)
        self._update_measure_buttons()
        self._analysis_worker.start()

    def _end_analysis(self) -> None:
        if self._analysis_worker is not None:
            self._analysis_worker.wait(1000)
            self._analysis_worker = None
        self._update_measure_buttons()

    @classmethod
    def format_analysis_summary(cls, result: AvOffsetResult) -> str:
        """Human readable summary of an analysis result (positive offset: video later than audio)."""
        off = result.offset_ms
        abs_off = abs(off)
        if abs_off < 1.0:
            head = t("verifier_analyze_in_sync")
        elif off > 0:
            head = t("verifier_analyze_video_late", ms=off)
        else:
            head = t("verifier_analyze_audio_late", ms=-off)

        if abs_off <= cls.OFFSET_OK_MS:
            grade = t("verifier_analyze_grade_ok")
        elif abs_off <= cls.OFFSET_MINOR_MS:
            grade = t("verifier_analyze_grade_minor")
        else:
            grade = t("verifier_analyze_grade_large")

        detail = t(
            "verifier_analyze_detail",
            unc=result.uncertainty_ms, beeps=result.n_beeps, frames=result.n_frames,
        )
        return f"{head}\n{grade}\n{detail}"

    def _show_result_message(self, title: str, detail: str, is_error: bool = False) -> None:
        color = "#ff8a80" if is_error else "#d8d8ee"
        self.label_result_main.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px;")
        self.label_result_main.setText(title)
        self.label_result_sub.setText(detail)

    def _render_analysis_result(self, result: AvOffsetResult) -> None:
        lines = self.format_analysis_summary(result).split("\n")
        head = lines[0] if len(lines) > 0 else ""
        grade = lines[1] if len(lines) > 1 else ""
        detail = lines[2] if len(lines) > 2 else ""

        abs_off = abs(result.offset_ms)
        if abs_off <= self.OFFSET_OK_MS:
            color = "#69f0ae"
        elif abs_off <= self.OFFSET_MINOR_MS:
            color = "#ffd54f"
        else:
            color = "#ff8a80"

        self.label_result_main.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px;")
        self.label_result_main.setText(f"{head}  —  {grade}")
        self.label_result_sub.setText(detail)

        # Prepare one-click apply button if OBS is connected and adjustment is non-zero
        delta = int(round(result.offset_ms))
        self._pending_apply_delta = None
        self._pending_apply_is_video = False
        self.btn_apply_result.setVisible(False)

        if abs_off <= self.APPLY_HIDE_THRESHOLD_MS:
            return

        if delta != 0 and self.obs_client.is_connected and self.current_obs_video_source:
            try:
                cur_vid = self.obs_client.get_render_delay(self.current_obs_video_source)
            except Exception:
                cur_vid = None
            if cur_vid is not None:
                raw_target = cur_vid - delta
                new_vid = max(0, min(MAX_RENDER_DELAY_MS, raw_target))
                if new_vid != cur_vid:
                    self._pending_apply_delta = int(new_vid - cur_vid)
                    self._pending_apply_is_video = True
                    self.btn_apply_result.setText(
                        t("verifier_apply_result_btn", cur=cur_vid, new=new_vid)
                    )
                    self.btn_apply_result.setEnabled(True)
                    self.btn_apply_result.setVisible(True)
                if raw_target != new_vid:
                    self.label_result_sub.setText(
                        f"{detail}\n{t('verifier_analyze_video_clamp_note', rest=abs(raw_target - new_vid))}"
                    )
                return

        if delta != 0 and self.obs_client.is_connected and self.current_obs_source:
            try:
                cur = self.obs_client.get_sync_offset(self.current_obs_source)
            except Exception:
                cur = None
            if cur is not None:
                new_val = max(0, cur + delta)
                if new_val != cur:
                    self._pending_apply_delta = int(new_val - cur)
                    self._pending_apply_is_video = False
                    self.btn_apply_result.setText(
                        t("verifier_apply_result_btn", cur=cur, new=new_val)
                    )
                    self.btn_apply_result.setEnabled(True)
                    self.btn_apply_result.setVisible(True)
                if cur + delta < 0:
                    self.label_result_sub.setText(
                        f"{detail}\n{t('verifier_analyze_clamp_note', rest=-(cur + delta))}"
                    )

    def _on_analysis_finished(self, result: AvOffsetResult) -> None:
        self._end_analysis()
        if self._auto_calibrate_active:
            done_info = self._handle_auto_calibrate_result(result)
            if done_info is None:
                return  # next calibration round has been scheduled
            result, proposal = done_info
            self.last_analysis_result = result
            if proposal is not None:
                initial, target, rounds_done, path_str, residual_ms = proposal
                self.label_result_main.setStyleSheet("color: #ffd54f; font-weight: bold; font-size: 12px;")
                self.label_result_main.setText(
                    t("verifier_auto_proposal_main", initial=initial, target=target, diff=target - initial)
                )
                self.label_result_sub.setText(
                    t(
                        "verifier_auto_proposal_sub",
                        rounds=rounds_done,
                        path=path_str,
                        residual=residual_ms,
                    )
                )
                self._pending_apply_delta = int(target - initial)
                self._pending_apply_is_video = True
                self.btn_apply_result.setText(t("verifier_apply_result_btn", cur=initial, new=target))
                self.btn_apply_result.setEnabled(True)
                self.btn_apply_result.setVisible(True)
                return
            self._render_analysis_result(result)
            return
        self.last_analysis_result = result
        self._render_analysis_result(result)

    def _apply_analysis_result(self) -> None:
        if self._pending_apply_delta is None:
            return
        delta = self._pending_apply_delta
        self._pending_apply_delta = None
        self._adjust_obs_offset(float(delta))
        self.btn_apply_result.setText(t("verifier_apply_result_done"))
        self.btn_apply_result.setEnabled(False)

    def _on_analysis_error(self, error_msg: str) -> None:
        get_logger().error("analysis error: %s", error_msg)
        self._end_analysis()
        if self._auto_calibrate_active:
            self._rollback_auto_calibration()
        self._show_result_message(
            t("verifier_analyze_error_title"),
            t("verifier_analyze_error_msg", error=error_msg),
            is_error=True,
        )

    def _on_bpm_changed(self, value: int) -> None:
        self.player.set_bpm(float(value))

    def _on_volume_changed(self, value: int) -> None:
        self.player.set_amplitude(value / 100.0)

    def _on_obs_delay_spin_finished(self) -> None:
        """Apply direct numeric entry from the OBS delay spinbox."""
        if not self.obs_client.is_connected:
            return
        target_val = self.spin_obs_delay.value()
        if self.current_obs_video_source:
            try:
                cur = self.obs_client.get_render_delay(self.current_obs_video_source)
                if target_val != cur:
                    self._adjust_obs_offset(float(target_val - cur))
            except Exception:
                pass
            return
        if self.current_obs_source:
            try:
                cur = self.obs_client.get_sync_offset(self.current_obs_source)
                if target_val != cur:
                    self._adjust_obs_offset(float(target_val - cur))
            except Exception:
                pass

    def _adjust_obs_offset(self, delta_ms: float) -> None:
        """Directly adjust OBS video render delay (preferred) or audio sync offset from the verifier window."""
        if not self.obs_client.is_connected:
            return

        if self.current_obs_video_source:
            try:
                cur = self.obs_client.get_render_delay(self.current_obs_video_source)
                new_val = max(0, min(MAX_RENDER_DELAY_MS, int(round(cur + delta_ms))))
                actual = self.obs_client.set_render_delay(self.current_obs_video_source, new_val)
                self._refresh_obs_info()
                if self.on_video_delay_changed_cb is not None:
                    self.on_video_delay_changed_cb(actual)
            except Exception:
                pass
            return

        if not self.current_obs_source:
            return

        try:
            cur = self.obs_client.get_sync_offset(self.current_obs_source)
            new_val = max(0, int(round(cur + delta_ms)))
            self.obs_client.set_sync_offset(self.current_obs_source, new_val)
            self._refresh_obs_info()

            if self.on_offset_changed_cb is not None:
                self.on_offset_changed_cb(float(new_val))
        except Exception:
            pass

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space:
            self._toggle_playback()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
        else:
            super().keyPressEvent(event)

    def update_device_and_source(
        self,
        device_idx: Optional[int],
        obs_source: Optional[str],
        obs_video_source: Optional[str] = None,
    ) -> None:
        """Update hardware output device and OBS source target dynamically."""
        self.output_device_idx = device_idx
        self.current_obs_source = obs_source
        if obs_video_source is not None:
            self.current_obs_video_source = obs_video_source
        self.player.set_output_device(device_idx)
        self._populate_video_sources()
        self._refresh_obs_info()

    def closeEvent(self, event) -> None:
        """Ensure audio stream, auto-recording, and animation timer stop cleanly when window is closed."""
        if self._auto_recording:
            self._cancel_auto_measure()
        self.canvas.stop_timer()
        self.player.stop()
        if self.game_capture_window is not None:
            try:
                self.game_capture_window.stop_timer()
                self.game_capture_window.close()
            except Exception:
                pass
            self.game_capture_window = None
        if self._analysis_worker is not None:
            # Let a running analysis finish in the background without touching this (closed) window
            worker = self._analysis_worker
            self._analysis_worker = None
            worker.finished_analysis.disconnect()
            worker.error_occurred.disconnect()
            _orphan_workers.append(worker)
            worker.finished.connect(lambda w=worker: _orphan_workers.remove(w))
        super().closeEvent(event)
