"""Typed wrapper around QSettings for persisting SyncTone user preferences."""

from dataclasses import dataclass
from PySide6.QtCore import QSettings


@dataclass
class LoadedSettings:
    """Snapshot of persisted application settings."""
    language: str
    obs_host: str
    obs_port: int
    obs_password: str
    volume_pct: int
    measure_mode_idx: int
    sync_video: bool


class AppSettings:
    """Manages persistent application settings backed by QSettings."""

    def __init__(self, organization: str = "SyncTone", application: str = "SyncTone") -> None:
        self.qsettings = QSettings(organization, application)

    def load(self) -> LoadedSettings:
        """Load persisted settings with sensible defaults."""
        return LoadedSettings(
            language=str(self.qsettings.value("app/language", "")),
            obs_host=str(self.qsettings.value("obs/host", "localhost")),
            obs_port=int(self.qsettings.value("obs/port", 4455)),
            obs_password=str(self.qsettings.value("obs/password", "")),
            volume_pct=int(self.qsettings.value("audio/volume_pct", 50)),
            measure_mode_idx=int(self.qsettings.value("measure/mode_idx", 0)),
            sync_video=bool(self.qsettings.value("obs/sync_video", False, type=bool)),
        )

    def set_language(self, lang_code: str) -> None:
        self.qsettings.setValue("app/language", lang_code)

    def get_output_device_name(self) -> str:
        return str(self.qsettings.value("audio/output_device_name", ""))

    def get_input_device_name(self) -> str:
        return str(self.qsettings.value("audio/input_device_name", ""))

    def save(
        self,
        *,
        language: str = "",
        obs_host: str,
        obs_port: int,
        obs_password: str,
        sync_video: bool,
        volume_pct: int,
        measure_mode_idx: int,
        output_device_name: str = "",
        input_device_name: str = "",
    ) -> None:
        """Persist current UI settings to QSettings."""
        if language:
            self.qsettings.setValue("app/language", language)
        self.qsettings.setValue("obs/host", obs_host)
        self.qsettings.setValue("obs/port", obs_port)
        self.qsettings.setValue("obs/password", obs_password)
        self.qsettings.setValue("obs/sync_video", sync_video)
        self.qsettings.setValue("audio/volume_pct", volume_pct)
        self.qsettings.setValue("measure/mode_idx", measure_mode_idx)
        if output_device_name:
            self.qsettings.setValue("audio/output_device_name", output_device_name)
        if input_device_name:
            self.qsettings.setValue("audio/input_device_name", input_device_name)
