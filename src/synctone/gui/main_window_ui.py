"""UI layout construction and dynamic retranslation mixin for MainWindow."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from synctone.core.audio_io import InputLevelMonitor
from synctone.gui.plot_widget import SyncPlotWidget
from synctone.gui.styles import (
    APPLY_MEASURED_BTN_QSS,
    APPLY_OBS_BTN_QSS,
    PANEL_FRAME_QSS,
    TRIM_DELTA_BTN_QSS,
)
from synctone.i18n import I18nManager, LANGUAGES, t


class MainWindowUIMixin:
    """Mixin encapsulating widget construction and i18n retranslation for MainWindow."""

    def _init_ui(self) -> None:
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(12, 6, 12, 6)
        main_layout.setSpacing(6)

        # 0. Header bar: Language selector
        main_layout.addLayout(self._build_header_bar())

        # 1. Top Section: OBS Connection & Audio Device Configuration (Side-by-side)
        top_layout = QHBoxLayout()
        top_layout.setSpacing(10)
        top_layout.addWidget(self._build_obs_box(), stretch=3)
        top_layout.addWidget(self._build_device_box(), stretch=5)
        main_layout.addLayout(top_layout, stretch=0)

        # 2. Middle Section: Plots (Waveform and Cross-Correlation) - Give maximum vertical expansion!
        main_layout.addWidget(self._build_plot_box(), stretch=10)

        # 3. Bottom Section: Measurement & OBS Application Panel
        main_layout.addWidget(self._build_bottom_box(), stretch=0)

        # Status Bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        # Initial translation
        self.retranslate_ui()
        self.status_bar.showMessage(t("status_ready"))

    def _build_header_bar(self) -> QHBoxLayout:
        """Header bar with the language selector."""
        header_bar = QHBoxLayout()
        header_bar.setContentsMargins(0, 0, 0, 0)
        header_bar.addStretch()
        self.label_lang = QLabel("🌐")
        header_bar.addWidget(self.label_lang)
        self.combo_language = QComboBox()
        self.combo_language.setMinimumWidth(125)
        for code, name in LANGUAGES.items():
            self.combo_language.addItem(name, code)
        cur_code = I18nManager.get_instance().current_lang
        for idx in range(self.combo_language.count()):
            if self.combo_language.itemData(idx) == cur_code:
                self.combo_language.setCurrentIndex(idx)
                break
        self.combo_language.currentIndexChanged.connect(self._on_language_changed)
        header_bar.addWidget(self.combo_language)
        return header_bar

    def _build_obs_box(self) -> QGroupBox:
        """1-A. OBS Connection Box."""
        self.obs_box = QGroupBox()
        self.obs_box.setMinimumWidth(310)
        obs_layout = QGridLayout(self.obs_box)
        obs_layout.setContentsMargins(10, 8, 10, 8)
        obs_layout.setSpacing(6)

        self.label_host_port = QLabel()
        obs_layout.addWidget(self.label_host_port, 0, 0)
        host_port_layout = QHBoxLayout()
        self.obs_host_input = QLineEdit("localhost")
        self.obs_host_input.setPlaceholderText("localhost")
        self.obs_host_input.setMinimumWidth(110)
        self.obs_port_input = QSpinBox()
        self.obs_port_input.setRange(1024, 65535)
        self.obs_port_input.setValue(4455)
        self.obs_port_input.setFixedWidth(96)
        host_port_layout.addWidget(self.obs_host_input, stretch=1)
        host_port_layout.addWidget(self.obs_port_input)
        obs_layout.addLayout(host_port_layout, 0, 1)

        self.label_password = QLabel()
        obs_layout.addWidget(self.label_password, 1, 0)
        self.obs_password_input = QLineEdit()
        self.obs_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.obs_password_input.setPlaceholderText("設定している場合のみ入力")
        obs_layout.addWidget(self.obs_password_input, 1, 1)

        btn_status_layout = QHBoxLayout()
        self.obs_connect_btn = QPushButton()
        self.obs_connect_btn.clicked.connect(self._toggle_obs_connection)
        self.obs_status_label = QLabel()
        self.obs_status_label.setStyleSheet("color: #ff5252; font-weight: bold;")
        btn_status_layout.addWidget(self.obs_connect_btn)
        btn_status_layout.addWidget(self.obs_status_label)
        obs_layout.addLayout(btn_status_layout, 2, 0, 1, 2)
        return self.obs_box

    def _build_device_box(self) -> QGroupBox:
        """1-B. Audio Hardware Device Selection & Volume Box (with live input level meter)."""
        self.device_box = QGroupBox()
        dev_layout = QGridLayout(self.device_box)
        dev_layout.setContentsMargins(10, 8, 10, 8)
        dev_layout.setSpacing(6)

        self.label_playback = QLabel()
        dev_layout.addWidget(self.label_playback, 0, 0)
        self.combo_out_device = QComboBox()
        self.combo_out_device.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_out_device.view().setMinimumWidth(460)
        self.combo_out_device.currentIndexChanged.connect(self._on_device_selection_changed)
        dev_layout.addWidget(self.combo_out_device, 0, 1)

        self.label_recording = QLabel()
        dev_layout.addWidget(self.label_recording, 1, 0)
        self.combo_in_device = QComboBox()
        self.combo_in_device.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_in_device.view().setMinimumWidth(460)
        self.combo_in_device.currentIndexChanged.connect(self._on_device_selection_changed)
        dev_layout.addWidget(self.combo_in_device, 1, 1)

        # Volume controls
        self.label_volume = QLabel()
        dev_layout.addWidget(self.label_volume, 2, 0)
        vol_layout = QHBoxLayout()
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(10, 100)
        self.vol_slider.setValue(50)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        self.vol_label = QLabel("50%")
        self.vol_label.setFixedWidth(42)

        self.test_tone_btn = QPushButton()
        self.test_tone_btn.clicked.connect(self._play_test_tone)

        self.refresh_devices_btn = QPushButton()
        self.refresh_devices_btn.clicked.connect(self._refresh_audio_devices)

        vol_layout.addWidget(self.vol_slider)
        vol_layout.addWidget(self.vol_label)
        vol_layout.addWidget(self.test_tone_btn)
        vol_layout.addWidget(self.refresh_devices_btn)
        dev_layout.addLayout(vol_layout, 2, 1)

        # Live microphone input level meter (pre-measurement check)
        self.level_icon = QLabel()
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.setTextVisible(False)
        self.level_bar.setFixedHeight(14)
        self.level_bar.setMinimumHeight(14)
        self.level_bar.setStyleSheet(self._level_bar_style("#00e676"))
        self.level_label = QLabel("-- dB")
        self.level_label.setFixedWidth(64)
        self.level_label.setStyleSheet("color: #aaaabb; font-size: 11px;")
        level_layout = QHBoxLayout()
        level_layout.addWidget(self.level_icon)
        level_layout.addWidget(self.level_bar, stretch=1)
        level_layout.addWidget(self.level_label)
        dev_layout.addLayout(level_layout, 3, 1)

        self.level_monitor = InputLevelMonitor()
        self._level_smoothed: float = 0.0
        self._level_timer = QTimer(self)
        self._level_timer.setInterval(50)
        self._level_timer.timeout.connect(self._update_level_meter)
        return self.device_box

    def _build_plot_box(self) -> QGroupBox:
        """2. Waveform / cross-correlation plot area."""
        self.plot_box = QGroupBox()
        self.plot_box.setMinimumHeight(390)
        self.plot_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        plot_layout = QVBoxLayout(self.plot_box)
        plot_layout.setContentsMargins(8, 6, 8, 8)
        self.plot_widget = SyncPlotWidget(self)
        self.plot_widget.setMinimumHeight(360)
        self.plot_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        plot_layout.addWidget(self.plot_widget)
        return self.plot_box

    def _build_bottom_box(self) -> QGroupBox:
        """3. Measurement controls, results, manual adjustment and OBS apply panel."""
        self.bottom_box = QGroupBox()
        bottom_layout = QVBoxLayout(self.bottom_box)
        bottom_layout.setContentsMargins(10, 8, 10, 8)
        bottom_layout.setSpacing(8)

        bottom_layout.addLayout(self._build_measure_row())

        # Results and Adjustment Row
        result_row = QHBoxLayout()
        result_row.setSpacing(10)
        result_row.addWidget(self._build_result_frame(), stretch=3)
        result_row.addWidget(self._build_adjust_frame(), stretch=4)
        # OBS Target and Apply - Widest stretch to accommodate long source names
        result_row.addWidget(self._build_apply_frame(), stretch=5)
        bottom_layout.addLayout(result_row)
        return self.bottom_box

    def _build_measure_row(self) -> QHBoxLayout:
        """Measure button, mode selection, progress bar and verifier button."""
        measure_row = QHBoxLayout()
        measure_row.setSpacing(10)

        self.combo_measure_mode = QComboBox()
        self.combo_measure_mode.addItem("3回測定 (標準・おすすめ)", 3)
        self.combo_measure_mode.addItem("1回測定 (クイック)", 1)
        self.combo_measure_mode.addItem("5回測定 (徹底検証・高信頼度)", 5)
        self.combo_measure_mode.currentIndexChanged.connect(self._save_settings)
        measure_row.addWidget(self.combo_measure_mode)

        self.measure_btn = QPushButton()
        self.measure_btn.setObjectName("measure_btn")
        self.measure_btn.clicked.connect(self._start_measurement)
        measure_row.addWidget(self.measure_btn, stretch=1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 3)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setFixedWidth(80)
        measure_row.addWidget(self.progress_bar)

        self.btn_open_verifier = QPushButton()
        self.btn_open_verifier.setObjectName("verifier_btn")
        self.btn_open_verifier.clicked.connect(self._open_verifier_window)
        measure_row.addWidget(self.btn_open_verifier)
        return measure_row

    def _build_result_frame(self) -> QFrame:
        """Result badge (Median + Runs history + Jitter)."""
        res_frame = QFrame()
        res_frame.setStyleSheet(PANEL_FRAME_QSS)
        res_layout = QVBoxLayout(res_frame)
        res_layout.setContentsMargins(8, 6, 8, 6)
        res_layout.setSpacing(5)

        self.delay_label = QLabel("検出遅延: -- ms")
        self.delay_label.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        self.delay_label.setStyleSheet("color: #00e5ff;")

        self.runs_label = QLabel("履歴: --")
        self.runs_label.setStyleSheet("color: #bbbbcc; font-size: 11px; line-height: 1.2;")
        self.runs_label.setWordWrap(True)

        self.jitter_badge = QLabel("ばらつき: --")
        self.jitter_badge.setStyleSheet("color: #888899; font-weight: bold; font-size: 11px;")
        self.jitter_badge.setWordWrap(True)

        res_layout.addWidget(self.delay_label)
        res_layout.addWidget(self.runs_label)
        res_layout.addWidget(self.jitter_badge)
        res_layout.addStretch()
        return res_frame

    def _build_adjust_frame(self) -> QFrame:
        """Manual Adjustment Controls - 2-tier button layout to eliminate horizontal crowding."""
        adj_frame = QFrame()
        adj_frame.setStyleSheet(PANEL_FRAME_QSS)
        adj_layout = QVBoxLayout(adj_frame)
        adj_layout.setContentsMargins(8, 6, 8, 6)
        adj_layout.setSpacing(5)

        # Row 1: Primary action button (Full width)
        self.btn_apply_measured = QPushButton()
        self.btn_apply_measured.setEnabled(False)
        self.btn_apply_measured.setStyleSheet(APPLY_MEASURED_BTN_QSS)
        self.btn_apply_measured.clicked.connect(self._apply_measured_to_adjustment)
        adj_layout.addWidget(self.btn_apply_measured)

        # Row 2: Secondary buttons side-by-side (OBS value & Raw 0ms)
        btn_sub_row = QHBoxLayout()
        btn_sub_row.setSpacing(6)

        self.btn_apply_obs = QPushButton()
        self.btn_apply_obs.setEnabled(False)
        self.btn_apply_obs.setStyleSheet(APPLY_OBS_BTN_QSS)
        self.btn_apply_obs.clicked.connect(self._apply_obs_to_adjustment)
        btn_sub_row.addWidget(self.btn_apply_obs, stretch=3)

        self.btn_reset_zero = QPushButton()
        self.btn_reset_zero.setStyleSheet("padding: 4px 6px; font-size: 11px;")
        self.btn_reset_zero.clicked.connect(self._reset_offset_to_zero)
        btn_sub_row.addWidget(self.btn_reset_zero, stretch=2)

        adj_layout.addLayout(btn_sub_row)

        # Row 3: Label and Spinbox side by side
        spin_row = QHBoxLayout()
        spin_row.setContentsMargins(0, 0, 0, 0)
        self.label_manual_trim = QLabel()
        spin_row.addWidget(self.label_manual_trim)
        spin_row.addStretch()

        self.spin_offset = QDoubleSpinBox()
        self.spin_offset.setRange(0.0, 2000.0)
        self.spin_offset.setDecimals(1)
        self.spin_offset.setSingleStep(0.1)
        self.spin_offset.setSuffix(" ms")
        self.spin_offset.setMinimumWidth(105)
        self.spin_offset.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.spin_offset.valueChanged.connect(self._on_spinbox_changed)
        spin_row.addWidget(self.spin_offset)
        adj_layout.addLayout(spin_row)

        # Row 4: Delta trim buttons evenly distributed across full width
        trim_btn_row = QHBoxLayout()
        trim_btn_row.setSpacing(4)
        trim_btn_row.setContentsMargins(0, 0, 0, 0)

        for delta, text in [(-1.0, "-1ms"), (-0.1, "-0.1ms"), (+0.1, "+0.1ms"), (+1.0, "+1ms")]:
            btn = QPushButton(text)
            btn.setStyleSheet(TRIM_DELTA_BTN_QSS)
            btn.clicked.connect(lambda checked=False, d=delta: self._adjust_offset(d))
            trim_btn_row.addWidget(btn)

        adj_layout.addLayout(trim_btn_row)

        self.slider_offset = QSlider(Qt.Orientation.Horizontal)
        self.slider_offset.setRange(0, 10000)  # 0.0 to 1000.0 ms (0.1ms step)
        self.slider_offset.valueChanged.connect(self._on_slider_changed)
        adj_layout.addWidget(self.slider_offset)
        adj_layout.addStretch()
        return adj_frame

    def _build_apply_frame(self) -> QFrame:
        """OBS target source selection (audio + optional video) and apply button."""
        apply_frame = QFrame()
        apply_frame.setStyleSheet(PANEL_FRAME_QSS)
        apply_layout = QVBoxLayout(apply_frame)
        apply_layout.setContentsMargins(8, 6, 8, 6)
        apply_layout.setSpacing(5)

        target_header = QHBoxLayout()
        target_header.setSpacing(6)
        self.label_obs_target = QLabel()
        target_header.addWidget(self.label_obs_target)
        target_header.addStretch()

        self.btn_fetch_obs = QPushButton()
        self.btn_fetch_obs.setEnabled(False)
        self.btn_fetch_obs.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        self.btn_fetch_obs.clicked.connect(self._fetch_current_obs_offset)
        target_header.addWidget(self.btn_fetch_obs)
        apply_layout.addLayout(target_header)

        self.combo_obs_source = QComboBox()
        self.combo_obs_source.addItem("OBS未接続 (ソース選択不可)")
        self.combo_obs_source.setEnabled(False)
        self.combo_obs_source.setMinimumHeight(26)
        self.combo_obs_source.currentIndexChanged.connect(self._on_obs_source_selected)
        # Ensure dropdown popup list is wide enough (420px) so long source names never truncate with '...'
        self.combo_obs_source.view().setMinimumWidth(420)
        apply_layout.addWidget(self.combo_obs_source)

        status_row = QHBoxLayout()
        self.current_offset_label = QLabel()
        self.current_offset_label.setStyleSheet("color: #aaaabb; font-size: 11px;")
        status_row.addWidget(self.current_offset_label)

        self.diff_offset_label = QLabel("")
        self.diff_offset_label.setStyleSheet("font-size: 11px; font-weight: bold;")
        status_row.addWidget(self.diff_offset_label)
        status_row.addStretch()
        apply_layout.addLayout(status_row)

        # Video source synchronization was moved to the AV Sync Verifier window.
        # Keep hidden attributes only for backward compatibility with internal helpers.
        self.check_sync_video = QCheckBox()
        self.check_sync_video.setVisible(False)
        self.check_sync_video.setChecked(False)
        self.check_sync_video.toggled.connect(self._on_video_check_toggled)

        self.video_container = QWidget()
        self.video_container.setVisible(False)
        video_layout = QVBoxLayout(self.video_container)
        video_layout.setContentsMargins(0, 0, 0, 2)
        video_layout.setSpacing(4)

        self.combo_obs_video_source = QComboBox()
        self.combo_obs_video_source.addItem("OBS未接続 (映像ソース選択不可)")
        self.combo_obs_video_source.setEnabled(False)
        self.combo_obs_video_source.setMinimumHeight(26)
        self.combo_obs_video_source.currentIndexChanged.connect(self._on_obs_video_source_selected)
        self.combo_obs_video_source.view().setMinimumWidth(420)
        video_layout.addWidget(self.combo_obs_video_source)

        video_status_row = QHBoxLayout()
        self.current_video_delay_label = QLabel()
        self.current_video_delay_label.setStyleSheet("color: #8899aa; font-size: 10px;")
        video_status_row.addWidget(self.current_video_delay_label)
        video_status_row.addStretch()
        video_layout.addLayout(video_status_row)

        apply_layout.addStretch()

        self.apply_btn = QPushButton()
        self.apply_btn.setObjectName("apply_btn")
        self.apply_btn.setEnabled(False)
        self.apply_btn.setMinimumHeight(32)
        self.apply_btn.clicked.connect(self._apply_offset_to_obs)
        apply_layout.addWidget(self.apply_btn)
        return apply_frame

    def retranslate_ui(self) -> None:
        """Dynamically update all UI labels, buttons, and group titles in current language."""
        self.setWindowTitle(t("app_title"))

        # Header
        self.label_lang.setText("🌐")

        # Group 1: OBS
        self.obs_box.setTitle(t("obs_group"))
        self.label_host_port.setText(t("obs_host_port"))
        self.label_password.setText(t("obs_password"))
        self.obs_password_input.setPlaceholderText(t("obs_password_placeholder"))
        if self.obs_client.is_connected:
            self.obs_connect_btn.setText(t("obs_disconnect"))
            self.obs_status_label.setText(t("obs_connected"))
        else:
            self.obs_connect_btn.setText(t("obs_connect"))
            self.obs_status_label.setText(t("obs_disconnected"))

        # Group 2: Audio Devices & Volume
        self.device_box.setTitle(t("audio_group"))
        self.label_playback.setText(t("audio_playback"))
        self.label_recording.setText(t("audio_recording"))
        self.label_volume.setText(t("audio_volume"))
        self.test_tone_btn.setText(t("audio_test_tone"))
        self.test_tone_btn.setToolTip(t("audio_test_tooltip"))
        self.refresh_devices_btn.setText(t("audio_refresh"))
        self.refresh_devices_btn.setToolTip(t("audio_refresh_tooltip"))
        self.level_icon.setText(t("audio_level"))
        self.level_icon.setToolTip(t("audio_level_tooltip"))
        self.level_bar.setToolTip(t("audio_level_tooltip"))

        # Group 3: Plot Widget
        self.plot_box.setTitle(t("plot_group"))
        self.plot_widget.retranslate_ui()

        # Group 4: Measurement and OBS Apply
        self.bottom_box.setTitle(t("measure_group"))
        self.combo_measure_mode.blockSignals(True)
        self.combo_measure_mode.setItemText(0, t("mode_3_runs"))
        self.combo_measure_mode.setItemText(1, t("mode_1_run"))
        self.combo_measure_mode.setItemText(2, t("mode_5_runs"))
        self.combo_measure_mode.blockSignals(False)

        if self.worker is None or not self.worker.isRunning():
            self.measure_btn.setText(t("btn_start_measure"))

        self.btn_open_verifier.setText(t("btn_open_verifier"))
        self.btn_open_verifier.setToolTip(t("btn_open_verifier_tooltip"))
        if self.verifier_window is not None and self.verifier_window.isVisible():
            self.verifier_window.retranslate_ui()

        self.btn_reset_zero.setText(t("btn_reset_zero"))
        self.label_manual_trim.setText(t("manual_trim"))

        # Applied / measured button
        self._sync_apply_measured_button_text()

        # OBS current value button
        if self._latest_obs_offset is not None:
            self.btn_apply_obs.setText(t("btn_apply_obs", offset=self._latest_obs_offset))
            self.btn_apply_obs.setEnabled(True)
        else:
            self.btn_apply_obs.setText(t("btn_apply_obs_none"))
            self.btn_apply_obs.setEnabled(False)

        # OBS Target and Apply
        self.label_obs_target.setText(t("obs_target_source"))
        self.btn_fetch_obs.setText(t("btn_fetch_obs"))
        self.btn_fetch_obs.setToolTip(t("btn_fetch_obs_tooltip"))
        self.apply_btn.setText(t("btn_apply_to_obs"))

        # Video sync options
        self.check_sync_video.setText(t("obs_sync_video"))

        if not self.obs_client.is_connected:
            if self.combo_obs_source.count() > 0:
                self.combo_obs_source.setItemText(0, t("obs_not_connected_source"))
            self.current_offset_label.setText(t("current_obs_none"))

            if self.combo_obs_video_source.count() > 0:
                self.combo_obs_video_source.setItemText(0, t("obs_not_connected_video_source"))
            self.current_video_delay_label.setText(t("current_video_delay_none"))
        else:
            src = self._selected_obs_audio_source()
            if src is not None:
                self.current_offset_label.setText(t("current_obs_val", offset=src.sync_offset_ms))
            else:
                self.current_offset_label.setText(t("current_obs_none"))

            v_src = self._selected_obs_video_source()
            if v_src is not None:
                self.current_video_delay_label.setText(t("current_video_delay_val", delay=v_src.render_delay_ms))
            else:
                self.current_video_delay_label.setText(t("current_video_delay_none"))

        self._update_obs_diff_display()
        self._refresh_measurement_result_labels()

    def _refresh_measurement_result_labels(self) -> None:
        """Render the delay, run history, and stability/level badge for the last measurement."""
        if self.last_multi_result:
            median_ms = max(0.0, self.last_multi_result.median_delay_ms)
            self.delay_label.setText(t("detected_delay", delay=median_ms))
            runs_strs = [f"{r.delay_ms:.1f}ms" for r in self.last_multi_result.individual_results]
            if len(runs_strs) > 1:
                self.runs_label.setText(t("runs_history", history=" / ".join(runs_strs)))
            else:
                self.runs_label.setText(t("single_run", run=runs_strs[0]))

            self._update_stability_and_level_badge(self.last_multi_result, self.last_recorded)
        else:
            self.delay_label.setText(t("detected_delay", delay=0.0).replace("0.0", "--"))
            self.runs_label.setText(f"{t('runs_history', history='--').split(':')[0]}: --")
            self.jitter_badge.setText(t("badge_pending"))
