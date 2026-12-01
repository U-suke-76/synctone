"""Audio device formatting, selection, and level meter helpers for the GUI."""

from typing import List, Optional, Tuple
import numpy as np

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from synctone.core.audio_io import AudioDeviceInfo
from synctone.i18n import t


def get_hostapi_rank(hostapi: str) -> int:
    """Return priority rank for an audio host API (lower is preferred)."""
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


def format_device_label(dev: AudioDeviceInfo, is_output: bool) -> str:
    """Format an audio device name with host API and default-device badges."""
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


def populate_device_combo(
    combo: QComboBox,
    devices: List[AudioDeviceInfo],
    saved_name: str,
    is_output: bool,
    saved_raw_name: str = "",
    saved_hostapi: str = "",
) -> None:
    """Sort devices by host API preference, populate combo box, and select the best match."""
    devices.sort(
        key=lambda d: (
            get_hostapi_rank(d.hostapi_name),
            not (d.is_default_output if is_output else d.is_default_input),
            d.name,
        )
    )
    exact_match_idx = -1
    name_match_idx = -1
    legacy_match_idx = -1
    first_wasapi = -1
    for idx, dev in enumerate(devices):
        label = format_device_label(dev, is_output=is_output)
        combo.addItem(label, dev.index)
        combo.setItemData(idx, (dev.name, dev.hostapi_name), Qt.ItemDataRole.UserRole + 1)
        is_def = dev.is_default_output if is_output else dev.is_default_input
        if "wasapi" in dev.hostapi_name.lower() and (first_wasapi == -1 or is_def):
            first_wasapi = idx
        if saved_raw_name and dev.name == saved_raw_name:
            if saved_hostapi and dev.hostapi_name == saved_hostapi:
                exact_match_idx = idx
            elif name_match_idx == -1:
                name_match_idx = idx
        if saved_name and (saved_name == label or saved_name in label):
            legacy_match_idx = idx

    match_idx = (
        exact_match_idx
        if exact_match_idx >= 0
        else (name_match_idx if name_match_idx >= 0 else legacy_match_idx)
    )
    if combo.count() > 0:
        chosen = match_idx if match_idx >= 0 else (first_wasapi if first_wasapi >= 0 else 0)
        combo.setCurrentIndex(chosen)


def compute_level_meter_display(
    peak: float, prev_smoothed: float
) -> Tuple[float, int, str, str]:
    """Compute smoothed peak, meter bar percentage (0..100), bar color, and display text."""
    smoothed = peak if peak > prev_smoothed else prev_smoothed * 0.85
    db = 20.0 * float(np.log10(smoothed)) if smoothed > 1e-6 else -120.0
    bar_val = int(round(max(0.0, min(1.0, (db + 60.0) / 60.0)) * 100))

    if smoothed >= 0.98:
        color = "#ff5252"
        label_text = t("audio_level_clip")
    elif smoothed < 0.015:
        color = "#ffca28"
        label_text = f"{db:.0f} dB" if db > -100.0 else "-- dB"
    else:
        color = "#00e676"
        label_text = f"{db:.0f} dB" if db > -100.0 else "-- dB"

    return smoothed, bar_val, color, label_text
