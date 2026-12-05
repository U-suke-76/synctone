"""Unit tests for synctone.i18n translation completeness and formatting."""

import string
import pytest

from synctone.i18n import LANGUAGES, TRANSLATIONS, I18nManager


def _extract_placeholders(template: str) -> set[str]:
    """Extract named/positional format field names from a format string."""
    formatter = string.Formatter()
    fields = set()
    for _, field_name, _, _ in formatter.parse(template):
        if field_name is not None:
            fields.add(field_name)
    return fields


class TestI18nConsistency:
    """Verify all 5 languages stay in sync."""

    def test_languages_and_translations_match(self):
        assert set(LANGUAGES.keys()) == set(TRANSLATIONS.keys())
        assert set(LANGUAGES.keys()) == {"ja", "en", "ko", "zh_TW", "zh_CN"}

    def test_all_languages_have_identical_keys(self):
        base_keys = set(TRANSLATIONS["ja"].keys())
        for lang, entries in TRANSLATIONS.items():
            lang_keys = set(entries.keys())
            missing = base_keys - lang_keys
            extra = lang_keys - base_keys
            assert not missing, f"{lang} is missing keys: {sorted(missing)}"
            assert not extra, f"{lang} has unexpected extra keys: {sorted(extra)}"

    def test_no_empty_translations(self):
        for lang, entries in TRANSLATIONS.items():
            for key, value in entries.items():
                assert isinstance(value, str) and value.strip() != "", (
                    f"Empty translation for {lang}.{key}"
                )

    def test_format_placeholders_match_across_languages(self):
        base_entries = TRANSLATIONS["ja"]
        for key, base_template in base_entries.items():
            expected = _extract_placeholders(base_template)
            for lang, entries in TRANSLATIONS.items():
                actual = _extract_placeholders(entries[key])
                assert actual == expected, (
                    f"Placeholder mismatch for key '{key}' in '{lang}': "
                    f"expected {expected}, got {actual}"
                )


class TestI18nManager:
    """Verify I18nManager lookup and fallback behavior."""

    def test_language_switch_and_formatting(self):
        mgr = I18nManager()
        mgr.current_lang = "en"
        assert mgr.current_lang == "en"
        text = mgr.t("status_measured_auto", delay=12.34)
        assert "12.3" in text

        # Unknown language code should be ignored
        mgr.current_lang = "fr"
        assert mgr.current_lang == "en"

    def test_missing_key_falls_back_to_key_name(self):
        mgr = I18nManager()
        mgr.current_lang = "ja"
        assert mgr.t("nonexistent_translation_key") == "nonexistent_translation_key"

    def test_invalid_format_kwargs_returns_raw_template(self):
        mgr = I18nManager()
        mgr.current_lang = "en"
        # Missing required 'delay' kwarg should not raise KeyError
        result = mgr.t("status_measured_auto", wrong_arg=1)
        assert "{delay" in result
