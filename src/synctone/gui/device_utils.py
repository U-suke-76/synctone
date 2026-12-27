"""Pure helper utilities for audio device sorting and OBS source labeling."""

from typing import List
from synctone.core.audio_io import AudioDeviceInfo
from synctone.obs.client import ObsAudioSource, ObsVideoSource
from synctone.i18n import t


def get_api_rank(hostapi: str) -> int:
    """Rank audio host APIs so low-latency APIs (WASAPI) appear first."""
    h = hostapi.lower()
    if "wasapi" in h:
        return 0
    if "directsound" in h:
        return 1
    if "wdm" in h:
        return 2
    if "mme" in h:
        return 3
    return 4


def sort_audio_devices(devices: List[AudioDeviceInfo], is_output: bool) -> List[AudioDeviceInfo]:
    """Return devices sorted by host API rank, default flag, and device name."""
    return sorted(
        devices,
        key=lambda d: (
            get_api_rank(d.hostapi_name),
            not (d.is_default_output if is_output else d.is_default_input),
            d.name,
        ),
    )


def format_device_label(dev: AudioDeviceInfo, is_output: bool) -> str:
    """Format an audio device label with API and default badges."""
    h = dev.hostapi_name
    is_def = dev.is_default_output if is_output else dev.is_default_input
    if "wasapi" in h.lower():
        badge = t("device_rec_wasapi")
    elif "mme" in h.lower():
        badge = t("device_compat_mme")
    else:
        badge = f"({h})"
    def_badge = t("device_default") if is_def else ""
    return f"{dev.name} {badge}{def_badge}"


def is_recommended_obs_audio_source(src: ObsAudioSource) -> bool:
    """Return True if the OBS audio source is likely the backing track / desktop audio."""
    return (
        "output" in src.kind.lower()
        or "desktop" in src.name.lower()
        or "オケ" in src.name
        or "デスクトップ" in src.name
    )


def format_obs_audio_source_label(src: ObsAudioSource) -> str:
    """Format display label for an OBS audio source combo box entry."""
    label = f"{src.name} [{src.sync_offset_ms} ms]"
    if is_recommended_obs_audio_source(src):
        label += f" {t('obs_recommended_source')}"
    return label


def format_obs_video_source_label(src: ObsVideoSource) -> str:
    """Format display label for an OBS video source combo box entry."""
    return f"{src.name} [{src.render_delay_ms} ms]"
