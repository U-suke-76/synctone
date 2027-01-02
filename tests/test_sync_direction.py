"""Regression tests verifying physical OBS audio/video sync offset direction."""

from unittest.mock import MagicMock, patch
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from synctone.gui.main_window import MainWindow
from synctone.gui.obs_helpers import (
    compute_obs_target_offset,
    is_input_obs_source,
    obs_offset_to_preview_ms,
)
from synctone.i18n import I18nManager
from synctone.obs.client import ObsAudioSource, ObsVideoSource


@pytest.fixture(autouse=True)
def _reset_language():
    settings = QSettings("SyncTone", "SyncTone")
    settings.setValue("app/language", "ja")
    I18nManager.get_instance().current_lang = "ja"
    yield
    settings.setValue("app/language", "ja")
    I18nManager.get_instance().current_lang = "ja"


@pytest.mark.parametrize(
    "target_idx,backing_name",
    [
        (0, "FireFoxキャプチャ"),   # Apply to Mic -> negative offset pulls mic earlier
        (1, "FireFoxキャプチャ"),   # Apply to Firefox capture -> positive offset delays backing
        (2, "デスクトップ音声"),    # Apply to Desktop audio -> positive offset delays backing
    ],
)
def test_obs_physical_timing_converges_for_both_source_types(
    qapp, monkeypatch, target_idx, backing_name
):
    """Regardless of whether user picks mic or backing source, physical OBS arrival aligns."""
    measured_delay_ms = 112.2
    obs_offsets = {
        "マイク": 0,
        "FireFoxキャプチャ": 0,
        "デスクトップ音声": 0,
    }

    sources = [
        ObsAudioSource(name="マイク", kind="wasapi_input_capture", sync_offset_ms=0),
        ObsAudioSource(name="FireFoxキャプチャ", kind="wasapi_process_output_capture", sync_offset_ms=0),
        ObsAudioSource(name="デスクトップ音声", kind="wasapi_output_capture", sync_offset_ms=0),
    ]

    def mock_set_sync_offset(name: str, offset_ms: float) -> int:
        val = int(round(offset_ms))
        obs_offsets[name] = val
        return val

    win = MainWindow()
    try:
        win.obs_client._client = MagicMock()
        monkeypatch.setattr(win.obs_client, "get_audio_sources", lambda: sources)
        monkeypatch.setattr(win.obs_client, "get_video_sources", lambda: [])
        monkeypatch.setattr(win.obs_client, "set_sync_offset", mock_set_sync_offset)
        win._reload_obs_sources()

        win.combo_obs_source.setCurrentIndex(target_idx)
        win.spin_offset.setValue(measured_delay_ms)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            win._apply_offset_to_obs()

        # Physical arrival times in OBS:
        # Backing track arrives at 0 ms + its sync offset.
        # Microphone arrives at +measured_delay_ms + its sync offset.
        backing_arrival_ms = 0.0 + obs_offsets[backing_name]
        mic_arrival_ms = measured_delay_ms + obs_offsets["マイク"]
        residual_ms = abs(backing_arrival_ms - mic_arrival_ms)

        assert residual_ms <= 1.0, (
            f"OBS timing did not converge for target_idx={target_idx}: "
            f"backing={backing_arrival_ms}ms, mic={mic_arrival_ms}ms, "
            f"offsets={obs_offsets}"
        )
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize(
    "name,kind,expected_is_input",
    [
        # Input (microphone) sources -> negative offset
        ("マイク", "wasapi_input_capture", True),
        ("Mic/Aux", "wasapi_input_capture", True),
        ("AT-UMX3", "wasapi_input_capture", True),
        ("Mac Mic", "coreaudio_input_capture", True),
        ("Pulse Mic", "pulse_input_capture", True),
        ("마이크", "", True),
        ("麥克風", "", True),
        ("麦克风", "", True),
        # Output (backing-track) sources -> positive offset
        ("デスクトップ音声", "wasapi_output_capture", False),
        ("FireFoxキャプチャ", "wasapi_process_output_capture", False),
        ("Desktop Audio", "coreaudio_output_capture", False),
        ("Discord", "wasapi_process_output_capture", False),
        ("オケ音源", "", False),
    ],
)
def test_source_classification_and_offset_sign_matrix(name, kind, expected_is_input):
    """Verify source classification and signed offset round-trip across kinds and locales."""
    src = ObsAudioSource(name=name, kind=kind, sync_offset_ms=0)
    assert is_input_obs_source(src) is expected_is_input

    expected_target = -112.2 if expected_is_input else 112.2
    assert compute_obs_target_offset(112.2, src) == pytest.approx(expected_target, abs=1e-6)
    assert compute_obs_target_offset(0.0, src) == 0.0

    obs_int = int(round(expected_target))
    assert obs_offset_to_preview_ms(obs_int, src) == pytest.approx(112.0, abs=1e-6)


def test_apply_measured_button_writes_negative_offset_for_mic(qapp, monkeypatch):
    """'Apply Measured' confirmation dialog sends -112 ms when microphone is selected."""
    mic_source = ObsAudioSource(name="マイク", kind="wasapi_input_capture", sync_offset_ms=112)
    win = MainWindow()
    try:
        win.obs_client._client = MagicMock()
        monkeypatch.setattr(win.obs_client, "get_audio_sources", lambda: [mic_source])
        monkeypatch.setattr(win.obs_client, "get_video_sources", lambda: [])
        win._reload_obs_sources()

        win._last_measured_delay_ms = 112.2
        win.btn_apply_measured.setEnabled(True)

        # Accepts prompt -> writes -112 ms to mic
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as mock_q, \
             patch.object(win.obs_client, "set_sync_offset", return_value=-112) as mock_set:
            win.btn_apply_measured.click()
            mock_q.assert_called_once()
            mock_set.assert_called_once_with("マイク", -112)
            assert mic_source.sync_offset_ms == -112

        # Already matching -112 ms -> no redundant prompt
        with patch.object(QMessageBox, "question") as mock_q, \
             patch.object(win.obs_client, "set_sync_offset") as mock_set:
            win.btn_apply_measured.click()
            mock_q.assert_not_called()
            mock_set.assert_not_called()
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_video_sync_does_not_add_delay_when_mic_selected(qapp, monkeypatch):
    """Linked video Render Delay stays 0 ms for mic compensation and +112 ms for backing source."""
    mic_source = ObsAudioSource(name="マイク", kind="wasapi_input_capture", sync_offset_ms=0)
    fx_source = ObsAudioSource(name="FireFoxキャプチャ", kind="wasapi_process_output_capture", sync_offset_ms=0)
    vid_source = ObsVideoSource(name="FireFox映像", kind="window_capture", render_delay_ms=0)

    win = MainWindow()
    try:
        win.obs_client._client = MagicMock()
        monkeypatch.setattr(win.obs_client, "get_audio_sources", lambda: [mic_source, fx_source])
        monkeypatch.setattr(win.obs_client, "get_video_sources", lambda: [vid_source])
        win._reload_obs_sources()

        win.check_sync_video.setChecked(True)
        win.combo_obs_video_source.setCurrentIndex(0)
        win.spin_offset.setValue(112.2)

        # 1. Microphone selected -> mic gets -112 ms, video gets 0 ms
        win.combo_obs_source.setCurrentIndex(0)
        with patch.object(win.obs_client, "set_sync_offset", return_value=-112) as mock_set_audio, \
             patch.object(win.obs_client, "set_render_delay", return_value=0) as mock_set_video, \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            win._apply_offset_to_obs()
            mock_set_audio.assert_called_once_with("マイク", -112)
            mock_set_video.assert_called_once_with("FireFox映像", 0)

        # 2. Backing source selected -> Firefox audio gets +112 ms, video gets +112 ms
        win.combo_obs_source.setCurrentIndex(1)
        with patch.object(win.obs_client, "set_sync_offset", return_value=112) as mock_set_audio, \
             patch.object(win.obs_client, "set_render_delay", return_value=112) as mock_set_video, \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            win._apply_offset_to_obs()
            mock_set_audio.assert_called_once_with("FireFoxキャプチャ", 112)
            mock_set_video.assert_called_once_with("FireFox映像", 112)
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
