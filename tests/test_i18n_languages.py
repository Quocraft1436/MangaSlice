"""Language list comes from lang/*.json, not a hardcoded table."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import libs.i18n as i18n


class DynamicLanguageTests(unittest.TestCase):
    def setUp(self):
        self._saved = (
            i18n._LANG,
            dict(i18n._STRINGS),
            dict(i18n._LANG_CACHE),
            i18n._WARN_I18N,
        )
        i18n._WARN_I18N = False
        i18n._LANG_CACHE.clear()

    def tearDown(self):
        lang, strings, cache, warn = self._saved
        i18n._LANG = lang
        i18n._STRINGS.clear()
        i18n._STRINGS.update(strings)
        i18n._LANG_CACHE.clear()
        i18n._LANG_CACHE.update(cache)
        i18n._WARN_I18N = warn

    def test_existing_locales_keep_their_labels(self):
        i18n.set_language("en")
        self.assertEqual(
            i18n.get_languages(),
            [("en", "English"), ("vi", "Vietnamese")],
        )

        i18n.set_language("vi")
        self.assertEqual(
            i18n.get_languages(),
            [("en", "English"), ("vi", "Tiếng Việt")],
        )
        self.assertEqual(i18n.get_language(), "vi")

    def test_unknown_saved_language_falls_back_to_english(self):
        self.assertEqual(i18n.coerce_language("cz"), "en")
        self.assertEqual(i18n.coerce_language("EN"), "en")
        self.assertEqual(i18n.coerce_language("en-US"), "en")
        self.assertEqual(i18n.coerce_language("vi"), "vi")
        self.assertEqual(i18n.coerce_language(""), "en")

        i18n.set_language("cz")
        self.assertEqual(i18n.get_language(), "en")
        self.assertEqual(i18n.tr("language_label"), "Language:")

    def test_new_locale_file_appears_without_a_code_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "en.json").write_text(
                json.dumps({"lang_en": "English", "lang_ja": "Japanese"}),
                encoding="utf-8",
            )
            (folder / "ja.json").write_text(
                json.dumps({"lang_ja": "日本語"}),
                encoding="utf-8",
            )
            (folder / "broken.json").write_text("{", encoding="utf-8")
            (folder / "notes.txt").write_text("ignore me", encoding="utf-8")

            with patch.object(i18n, "_lang_dir", return_value=str(folder)):
                i18n._LANG_CACHE.clear()
                i18n.set_language("en")
                self.assertEqual(
                    i18n.get_languages(),
                    [("en", "English"), ("ja", "Japanese")],
                )
                # jp is the existing alias for a ja locale file.
                self.assertEqual(i18n.coerce_language("jp"), "ja")
                i18n.set_language("jp")
                self.assertEqual(i18n.get_language(), "ja")
                self.assertEqual(
                    dict(i18n.get_languages())["ja"],
                    "日本語",
                )

            (folder / "pt_br.json").write_text(
                json.dumps({"language_name": "Português (Brasil)"}),
                encoding="utf-8",
            )
            with patch.object(i18n, "_lang_dir", return_value=str(folder)):
                i18n._LANG_CACHE.clear()
                self.assertEqual(i18n.normalize_language("pt-BR"), "pt_br")
                i18n.set_language("pt-BR")
                self.assertEqual(i18n.get_language(), "pt_br")
                languages = dict(i18n.get_languages())
                self.assertEqual(languages["pt_br"], "Português (Brasil)")
                self.assertEqual(languages["en"], "English")
                self.assertNotIn("broken", languages)

    def test_no_locale_files_keeps_english_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(i18n, "_lang_dir", return_value=tmp):
                i18n._LANG_CACHE.clear()
                self.assertEqual(i18n.get_languages(), [])
                self.assertEqual(i18n.coerce_language("vi"), "en")
                i18n.set_language("vi")
                self.assertEqual(i18n.get_language(), "en")

    def test_settings_source_has_no_hardcoded_language_list(self):
        source = Path(__file__).resolve().parent.parent.joinpath("settings.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn('("vi", "lang_vi")', source)
        self.assertNotIn('{"vi", "en", "cz"}', source)
        self.assertIn("get_languages()", source)


class LanguagePickerTests(unittest.TestCase):
    """Settings combo uses the dynamic list. Skipped when Qt is not installed."""

    def setUp(self):
        self._saved = (
            i18n._LANG,
            dict(i18n._STRINGS),
            dict(i18n._LANG_CACHE),
            i18n._WARN_I18N,
        )
        i18n._WARN_I18N = False
        i18n._LANG_CACHE.clear()

    def tearDown(self):
        lang, strings, cache, warn = self._saved
        i18n._LANG = lang
        i18n._STRINGS.clear()
        i18n._STRINGS.update(strings)
        i18n._LANG_CACHE.clear()
        i18n._LANG_CACHE.update(cache)
        i18n._WARN_I18N = warn

    def test_picker_lists_every_locale_and_keeps_saved_choice(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        config_dir = tempfile.mkdtemp(prefix="mangaslice-i18n-")
        os.environ["XDG_CONFIG_HOME"] = config_dir
        os.environ["HOME"] = config_dir
        try:
            from PySide6.QtWidgets import QApplication
            from settings import DEFAULT_SETTINGS, SettingsDialog, load_settings, save_settings
        except Exception as exc:
            self.skipTest(f"PySide6 unavailable: {exc}")

        QApplication.instance() or QApplication([])

        i18n.set_language("vi")
        dialog = SettingsDialog({"language": "vi"})
        listed = [
            (dialog.combo_language.itemData(i), dialog.combo_language.itemText(i))
            for i in range(dialog.combo_language.count())
        ]
        self.assertEqual(listed, [("en", "English"), ("vi", "Tiếng Việt")])
        self.assertEqual(dialog.combo_language.currentData(), "vi")

        i18n.set_language("en")
        dialog_en = SettingsDialog({"language": "en"})
        names = {
            dialog_en.combo_language.itemData(i): dialog_en.combo_language.itemText(i)
            for i in range(dialog_en.combo_language.count())
        }
        self.assertEqual(names, {"en": "English", "vi": "Vietnamese"})
        self.assertEqual(dialog_en.combo_language.currentData(), "en")
        self.assertEqual(
            set(names),
            {code for code, _name in i18n.get_languages()},
        )

        payload = dict(DEFAULT_SETTINGS)
        payload["language"] = "cz"
        save_settings(payload)
        self.assertEqual(load_settings()["language"], "en")

        payload["language"] = "vi"
        save_settings(payload)
        self.assertEqual(load_settings()["language"], "vi")


if __name__ == "__main__":
    unittest.main()
