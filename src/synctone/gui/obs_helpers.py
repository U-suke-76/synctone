"""Helper utilities for formatting and displaying OBS sources in GUI widgets."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from synctone.i18n import t
from synctone.obs.client import ObsAudioSource, ObsVideoSource

# Keywords identifying sources that usually carry the backing track (desktop / output audio)
_RECOMMENDED_SOURCE_KEYWORDS_CI = ("desktop",)
_RECOMMENDED_SOURCE_KEYWORDS = ("オケ", "デスクトップ")


def is_recommended_obs_source(src: ObsAudioSource) -> bool:
    """Return True if the OBS audio source looks like the desktop/backing-track output."""
    if "output" in src.kind.lower():
        return True
    if any(k in src.name.lower() for k in _RECOMMENDED_SOURCE_KEYWORDS_CI):
        return True
    return any(k in src.name for k in _RECOMMENDED_SOURCE_KEYWORDS)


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
