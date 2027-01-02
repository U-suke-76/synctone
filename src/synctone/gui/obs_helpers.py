"""Helper utilities for formatting and displaying OBS sources in GUI widgets."""

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from synctone.i18n import t
from synctone.obs.client import ObsAudioSource, ObsVideoSource

# Keywords identifying sources that usually carry the backing track (desktop / output audio)
_RECOMMENDED_SOURCE_KEYWORDS_CI = ("desktop",)
_RECOMMENDED_SOURCE_KEYWORDS = ("オケ", "デスクトップ")

# Keywords identifying microphone / vocal input sources
_INPUT_SOURCE_KEYWORDS_CI = ("mic",)
_INPUT_SOURCE_KEYWORDS = ("マイク", "마이크", "麥克風", "麦克风")


def is_recommended_obs_source(src: ObsAudioSource) -> bool:
    """Return True if the OBS audio source looks like the desktop/backing-track output."""
    if "output" in src.kind.lower():
        return True
    if any(k in src.name.lower() for k in _RECOMMENDED_SOURCE_KEYWORDS_CI):
        return True
    return any(k in src.name for k in _RECOMMENDED_SOURCE_KEYWORDS)


def is_input_obs_source(src: ObsAudioSource) -> bool:
    """Return True if the OBS audio source is an input (microphone) source."""
    if is_recommended_obs_source(src):
        return False
    if "input" in src.kind.lower():
        return True
    if any(k in src.name.lower() for k in _INPUT_SOURCE_KEYWORDS_CI):
        return True
    return any(k in src.name for k in _INPUT_SOURCE_KEYWORDS)


def compute_obs_target_offset(delay_ms: float, src: Optional[ObsAudioSource]) -> float:
    """Convert a measured positive delay (ms) into the signed OBS sync offset for `src`.

    Output / backing-track sources are delayed (+ms) to wait for the mic.
    Input / microphone sources are pulled earlier (-ms) to catch up to the backing track.
    """
    delay = abs(float(delay_ms))
    if delay == 0.0:
        return 0.0
    if src is not None and is_input_obs_source(src):
        return -delay
    return delay


def obs_offset_to_preview_ms(obs_offset_ms: int, src: Optional[ObsAudioSource]) -> float:
    """Convert a signed OBS sync offset back to the non-negative preview/spinbox magnitude."""
    if src is not None and is_input_obs_source(src):
        return max(0.0, float(-obs_offset_ms))
    return max(0.0, float(obs_offset_ms))


def format_obs_audio_label(src: ObsAudioSource) -> str:
    """Combo box label for an OBS audio source, e.g. 'Desktop [120 ms] (recommended)'."""
    label = f"{src.name} [{src.sync_offset_ms} ms]"
    if is_recommended_obs_source(src):
        label += f" {t('obs_recommended_source')}"
    return label


def format_obs_video_label(src: ObsVideoSource) -> str:
    """Combo box label for an OBS video source, e.g. 'Camera [80 ms]'."""
    return f"{src.name} [{src.render_delay_ms} ms]"


def set_combo_item_label(combo: QComboBox, idx: int, label: str) -> None:
    """Update both the visible text and tooltip of a combo box item."""
    combo.setItemText(idx, label)
    combo.setItemData(idx, label, Qt.ItemDataRole.ToolTipRole)
