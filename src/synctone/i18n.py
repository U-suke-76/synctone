"""Internationalization (i18n) module supporting Japanese, English, Korean, Traditional Chinese, and Simplified Chinese."""

from typing import Dict, Any, Optional
from PySide6.QtCore import QLocale

from synctone.locales import ja, en, ko, zh_tw, zh_cn

LANGUAGES = {
    "ja": "日本語",
    "en": "English",
    "ko": "한국어",
    "zh_TW": "繁體中文",
    "zh_CN": "简体中文",
}

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "ja": ja.MESSAGES,
    "en": en.MESSAGES,
    "ko": ko.MESSAGES,
    "zh_TW": zh_tw.MESSAGES,
    "zh_CN": zh_cn.MESSAGES,
}


class I18nManager:
    """Manages application language state and text translation."""

    _instance: Optional["I18nManager"] = None

    def __init__(self):
        self._current_lang: str = self.detect_system_lang()

    @classmethod
    def get_instance(cls) -> "I18nManager":
        if cls._instance is None:
            cls._instance = I18nManager()
        return cls._instance

    @staticmethod
    def detect_system_lang() -> str:
        """Detect language from OS locale."""
        sys_locale = QLocale.system().name().lower()
        if sys_locale.startswith("ja"):
            return "ja"
        elif sys_locale.startswith("ko"):
            return "ko"
        elif sys_locale.startswith("zh_tw") or sys_locale.startswith("zh_hk") or sys_locale.startswith("zh_mo") or "hant" in sys_locale:
            return "zh_TW"
        elif sys_locale.startswith("zh"):
            return "zh_CN"
        else:
            return "en"

    @property
    def current_lang(self) -> str:
        return self._current_lang

    @current_lang.setter
    def current_lang(self, lang: str) -> None:
        if lang in LANGUAGES:
            self._current_lang = lang

    def t(self, key: str, **kwargs: Any) -> str:
        """Translate key into current language with optional keyword formatting."""
        lang_dict = TRANSLATIONS.get(self._current_lang, TRANSLATIONS["en"])
        template = lang_dict.get(key, TRANSLATIONS["en"].get(key, key))
        if kwargs:
            try:
                return template.format(**kwargs)
            except Exception:
                return template
        return template


def t(key: str, **kwargs: Any) -> str:
    """Shortcut helper for translating strings."""
    return I18nManager.get_instance().t(key, **kwargs)
