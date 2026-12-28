"""Centralized QSettings wrapper for SyncTone application preferences."""

from PySide6.QtCore import QSettings

AUTO_SCENE_CONSENT_KEY = "verifier/auto_scene_consent"


def get_app_settings() -> QSettings:
    """Return the shared QSettings instance for SyncTone."""
    return QSettings("SyncTone", "SyncTone")


def has_auto_scene_consent(settings: QSettings | None = None) -> bool:
    """Return True if the user has granted one-time consent for temporary OBS scenes."""
    s = settings or get_app_settings()
    val = s.value(AUTO_SCENE_CONSENT_KEY, False)
    if isinstance(val, bool):
        return val
    return str(val).lower() in ("true", "1", "yes")


def set_auto_scene_consent(consented: bool, settings: QSettings | None = None) -> None:
    """Persist the user's consent choice for temporary OBS measurement scenes."""
    s = settings or get_app_settings()
    s.setValue(AUTO_SCENE_CONSENT_KEY, bool(consented))
