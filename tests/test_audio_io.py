"""Unit tests for synctone.core.audio_io (InputLevelMonitor & AudioEngine)."""

from unittest.mock import MagicMock, patch
import numpy as np
import pytest
import sounddevice as sd

from synctone.core.audio_io import AudioEngine, InputLevelMonitor


class TestInputLevelMonitor:
    """Tests for InputLevelMonitor."""

    def test_initial_state(self):
        monitor = InputLevelMonitor()
        assert monitor.is_running is False
        assert monitor.read_peak() == 0.0

    def test_feed_and_read_peak_keeps_max_and_resets(self):
        monitor = InputLevelMonitor()
        monitor.feed(0.25)
        monitor.feed(0.8)
        monitor.feed(0.4)
        assert monitor.read_peak() == pytest.approx(0.8)
        # Subsequent read after reset returns 0.0
        assert monitor.read_peak() == 0.0

    def test_callback_computes_abs_peak(self):
        monitor = InputLevelMonitor()
        indata = np.array([[-0.6], [0.2], [0.4]], dtype=np.float32)
        monitor._callback(indata, frames=3, time_info=None, status=None)
        assert monitor.read_peak() == pytest.approx(0.6)

        # Zero frames should not crash or raise peak
        monitor._callback(np.empty((0, 1), dtype=np.float32), frames=0, time_info=None, status=None)
        assert monitor.read_peak() == 0.0

    def test_start_opens_stream_at_48000(self):
        fake_stream = MagicMock()
        with patch("synctone.core.audio_io.sd.InputStream", return_value=fake_stream) as mock_cls, \
             patch.object(AudioEngine, "get_device_default_samplerate", return_value=44100):
            monitor = InputLevelMonitor()
            monitor.start(input_device_idx=2)

            assert monitor.is_running is True
            mock_cls.assert_called_once()
            _, kwargs = mock_cls.call_args
            assert kwargs["samplerate"] == 48000
            assert kwargs["device"] == 2
            fake_stream.start.assert_called_once()

    def test_start_falls_back_to_native_samplerate(self):
        fake_stream = MagicMock()

        def side_effect(*args, **kwargs):
            if kwargs["samplerate"] == 48000:
                raise RuntimeError("48000 not supported")
            return fake_stream

        with patch("synctone.core.audio_io.sd.InputStream", side_effect=side_effect) as mock_cls, \
             patch.object(AudioEngine, "get_device_default_samplerate", return_value=44100):
            monitor = InputLevelMonitor()
            monitor.start(input_device_idx=1)

            assert monitor.is_running is True
            assert mock_cls.call_count == 2
            assert mock_cls.call_args_list[1].kwargs["samplerate"] == 44100
            fake_stream.start.assert_called_once()

    def test_start_raises_runtime_error_when_all_rates_fail(self):
        with patch("synctone.core.audio_io.sd.InputStream", side_effect=OSError("no device")), \
             patch.object(AudioEngine, "get_device_default_samplerate", return_value=44100):
            monitor = InputLevelMonitor()
            with pytest.raises(RuntimeError, match="no device"):
                monitor.start(input_device_idx=0)
            assert monitor.is_running is False

    def test_stop_closes_stream_and_swallows_errors(self):
        fake_stream = MagicMock()
        fake_stream.stop.side_effect = RuntimeError("already closed")
        with patch("synctone.core.audio_io.sd.InputStream", return_value=fake_stream), \
             patch.object(AudioEngine, "get_device_default_samplerate", return_value=44100):
            monitor = InputLevelMonitor()
            monitor.start()
            monitor.feed(0.9)
            monitor.stop()

            assert monitor.is_running is False
            assert monitor.read_peak() == 0.0
            fake_stream.stop.assert_called_once()


class TestAudioEngine:
    """Tests for AudioEngine."""

    def test_get_devices_classifies_input_and_output(self):
        raw_devices = [
            {
                "name": "Headphones",
                "hostapi": 0,
                "max_input_channels": 0,
                "max_output_channels": 2,
                "default_samplerate": 48000.0,
            },
            {
                "name": "USB Mic",
                "hostapi": 1,
                "max_input_channels": 1,
                "max_output_channels": 0,
                "default_samplerate": 44100.0,
            },
            {
                "name": "Audio Interface",
                "hostapi": 1,
                "max_input_channels": 2,
                "max_output_channels": 2,
                "default_samplerate": 48000.0,
            },
        ]
        hostapis = [{"name": "MME"}, {"name": "WASAPI"}]

        with patch("synctone.core.audio_io.sd.query_devices", return_value=raw_devices), \
             patch("synctone.core.audio_io.sd.query_hostapis", return_value=hostapis), \
             patch("synctone.core.audio_io.sd.default") as mock_default:
            mock_default.device = (1, 0)
            outputs, inputs = AudioEngine.get_devices()

        assert [d.name for d in outputs] == ["Headphones", "Audio Interface"]
        assert [d.name for d in inputs] == ["USB Mic", "Audio Interface"]
        assert outputs[0].is_default_output is True
        assert outputs[0].hostapi_name == "MME"
        assert inputs[0].is_default_input is True
        assert inputs[0].hostapi_name == "WASAPI"

    def test_get_device_default_samplerate_returns_valid_rate(self):
        with patch("synctone.core.audio_io.sd.query_devices", return_value={"default_samplerate": 44100.0}):
            sr = AudioEngine.get_device_default_samplerate(input_device_idx=1)
        assert sr == 44100

    def test_get_device_default_samplerate_fallback_on_error_or_invalid(self):
        with patch("synctone.core.audio_io.sd.query_devices", side_effect=Exception("fail")):
            sr = AudioEngine.get_device_default_samplerate(input_device_idx=1, fallback=44100)
        assert sr == 44100

        with patch("synctone.core.audio_io.sd.query_devices", return_value={"default_samplerate": 0}):
            sr = AudioEngine.get_device_default_samplerate(input_device_idx=1, fallback=48000)
        assert sr == 48000

    def test_get_candidate_samplerates_deduplicates_and_orders(self):
        with patch.object(AudioEngine, "get_device_default_samplerate", return_value=44100):
            assert AudioEngine.get_candidate_samplerates(48000, input_device_idx=1) == [48000, 44100]

        with patch.object(AudioEngine, "get_device_default_samplerate", return_value=48000):
            assert AudioEngine.get_candidate_samplerates(48000, input_device_idx=1) == [48000]

    def test_play_and_record_pads_trailing_silence_for_1d_input(self):
        engine = AudioEngine(sample_rate=1000)
        playback = np.ones(100, dtype=np.float32)

        def fake_playrec(signal, samplerate, channels, dtype, device, blocking):
            assert samplerate == 1000
            assert channels == 1
            assert device == (3, 2)
            assert blocking is True
            # 100 + 0.5 * 1000 = 600 samples, stereo (2 channels)
            assert signal.shape == (600, 2)
            assert np.all(signal[:100] == 1.0)
            assert np.all(signal[100:] == 0.0)
            return np.full((600, 1), 0.25, dtype=np.float32)

        with patch("synctone.core.audio_io.sd.playrec", side_effect=fake_playrec):
            rec = engine.play_and_record(playback, output_device_idx=2, input_device_idx=3, record_extra_seconds=0.5)

        assert rec.shape == (600,)
        assert np.allclose(rec, 0.25)

    def test_play_and_record_with_level_callback_streams_and_reports_peaks(self):
        engine = AudioEngine(sample_rate=1000)
        playback = np.ones(100, dtype=np.float32)
        reported_peaks = []

        class FakeStream:
            def __init__(self, samplerate, channels, dtype, device, callback, finished_callback):
                self._cb = callback
                self._finished_cb = finished_callback
                assert samplerate == 1000
                assert channels == (1, 2)
                assert device == (1, 0)

            def __enter__(self):
                # Simulate two audio blocks of 80 frames each (total play_signal = 100 + 50 = 150)
                blocks = [
                    np.full((80, 1), 0.3, dtype=np.float32),
                    np.full((80, 1), -0.7, dtype=np.float32),
                ]
                for indata in blocks:
                    outdata = np.zeros((len(indata), 2), dtype=np.float32)
                    try:
                        self._cb(indata, outdata, len(indata), None, None)
                    except sd.CallbackStop:
                        self._finished_cb()
                        break
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                return False

        with patch("synctone.core.audio_io.sd.Stream", FakeStream):
            rec = engine.play_and_record(
                playback,
                output_device_idx=0,
                input_device_idx=1,
                record_extra_seconds=0.05,
                level_callback=reported_peaks.append,
            )

        assert rec.shape == (150,)
        assert np.allclose(rec[:80], 0.3)
        assert np.allclose(rec[80:], -0.7)
        assert len(reported_peaks) == 2
        assert reported_peaks[0] == pytest.approx(0.3)
        assert reported_peaks[1] == pytest.approx(0.7)
