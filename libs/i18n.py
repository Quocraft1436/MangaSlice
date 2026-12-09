"""
i18n.py - Internationalization helper for TKtagger
Loads translations from separate language files in the lang/ directory.
Available languages are discovered from those files (en.json, vi.json, ...).
Add a locale by dropping lang/<code>.json in place — no language list to edit.
"""

import inspect
import json
import os
import re
from pathlib import Path

# from libs.app_paths import resource_path

_LANG = "en"  # default language
_STRINGS: dict = {}  # cache for loaded language strings
_LANG_CACHE: dict = {}  # cache for all loaded languages
_DEBUG_LANG = False  # flag to show actual keys instead of translations

# Show warnings for missing/unused translation keys.
_WARN_I18N = True


def _lang_dir() -> str:
    """Return the language directory."""
    return str(resource_path("lang"))


def resource_path(*parts):
    return Path(__file__).resolve().parent.parent.joinpath(*parts)


def _load_language(lang: str) -> dict:
    """Load a specific language file and cache it."""
    if lang in _LANG_CACHE:
        return _LANG_CACHE[lang]

    lang_file = os.path.join(_lang_dir(), f"{lang}.json")

    if not os.path.exists(lang_file):
        if _WARN_I18N:
            print(f"[warning] missing language file: {lang_file}")
        _LANG_CACHE[lang] = {}
        return {}

    try:
        with open(lang_file, encoding="utf-8") as f:
            strings = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        if _WARN_I18N:
            print(f"[warning] failed to load language file {lang_file}: {exc}")
        _LANG_CACHE[lang] = {}
        return {}

    _LANG_CACHE[lang] = strings
    return strings


def _available_locales() -> list[tuple[str, dict]]:
    """Return ``(code, strings)`` for every readable locale object in lang/.

    The code is the file stem (``vi.json`` -> ``vi``). Unreadable files and
    JSON values that are not objects are skipped.
    """
    directory = _lang_dir()
    if not os.path.isdir(directory):
        return []

    found: list[tuple[str, dict]] = []
    for filename in sorted(os.listdir(directory), key=str.lower):
        if not filename.endswith(".json"):
            continue

        code = os.path.splitext(filename)[0]
        if not code or code.startswith("."):
            continue

        path = os.path.join(directory, filename)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            if _WARN_I18N:
                print(f"[warning] failed to load language file {path}: {exc}")
            continue

        if not isinstance(data, dict):
            if _WARN_I18N:
                print(f"[warning] language file is not an object: {path}")
            continue

        _LANG_CACHE[code] = data
        found.append((code, data))

    return found


def _language_codes() -> list[str]:
    """Language codes discovered from lang/*.json, in filename order."""
    return [code for code, _strings in _available_locales()]


def _language_display_name(code: str, strings: dict) -> str:
    """Pick a human label for ``code``.

    Order:
      1. ``lang_<code>`` in the active language (translated label).
      2. ``lang_<code>`` inside that locale file (native name).
      3. ``language_name`` inside that locale file.
      4. The code itself.
    """
    name_key = f"lang_{code}"
    active = _STRINGS if _STRINGS else _load_language(_LANG)

    for source in (active, strings):
        if not isinstance(source, dict):
            continue
        value = source.get(name_key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    value = strings.get("language_name") if isinstance(strings, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return code


def get_languages() -> list[tuple[str, str]]:
    """Return ``(code, display_name)`` for every locale file in lang/.

    Adding ``lang/<code>.json`` makes that language show up. Include
    ``lang_<code>`` (native name) or ``language_name`` in the file so the
    picker has a label without editing any other locale.
    """
    return [
        (code, _language_display_name(code, strings))
        for code, strings in _available_locales()
    ]


def _get_call_location() -> str:
    """
    Return the source location where tr() was called.

    Example:
        main.py:125
    """
    frame = inspect.currentframe()

    try:
        # Current frame -> _get_call_location
        # Caller       -> tr
        # Caller       -> actual source code
        frame = frame.f_back.f_back

        if frame is None:
            return "unknown location"

        filename = os.path.basename(frame.f_code.co_filename)
        line = frame.f_lineno

        return f"{filename}:{line}"
    finally:
        del frame


def _warn_missing_key(lang: str, key: str):
    """Warn when a translation key is missing."""
    location = _get_call_location()

    print(f"[warning] missing key at {location}: language={lang}, key={key!r}")


def _warn_unused_keys():
    """
    Check all language files against English.

    English is treated as the reference language.

    Warn when another language contains keys that do not
    exist in en.json.
    """
    en = _load_language("en")

    if not en:
        return

    for filename in sorted(os.listdir(_lang_dir())):
        if not filename.endswith(".json"):
            continue

        lang = os.path.splitext(filename)[0]

        if lang == "en":
            continue

        strings = _load_language(lang)

        extra_keys = sorted(set(strings) - set(en))

        for key in extra_keys:
            print(
                f"[warning] unused translation key: "
                f"{lang}.json -> {key!r} "
                f"(missing from en.json)"
            )


def check_languages():
    """
    Check all translation files against en.json.

    Reports:
      - missing keys in each language
      - extra/unused keys
    """
    en = _load_language("en")

    if not en:
        print("[warning] en.json is missing or empty")
        return

    i18n_dir = _lang_dir()

    if not os.path.isdir(i18n_dir):
        print(f"[warning] language directory missing: {i18n_dir}")
        return

    reference_keys = set(en)

    for filename in sorted(os.listdir(i18n_dir)):
        if not filename.endswith(".json"):
            continue

        lang = os.path.splitext(filename)[0]

        if lang == "en":
            continue

        strings = _load_language(lang)
        language_keys = set(strings)

        missing_keys = sorted(reference_keys - language_keys)
        extra_keys = sorted(language_keys - reference_keys)

        for key in missing_keys:
            print(
                f"[warning] some language missing key "
                f"Ref from EN: {lang.upper()}: {key}"
            )

        for key in extra_keys:
            print(f"[warning] unused tag: {lang.upper()}: {key} (not defined in EN)")


def _load():
    """Load the current language into _STRINGS."""
    global _STRINGS
    _STRINGS = _load_language(_LANG)


def normalize_language(lang: str) -> str:
    """Accept locale forms and the common JP alias for Japanese (ja).

    An exact ``lang/<code>.json`` match is kept, so a file such as
    ``pt_br.json`` stays ``pt_br``. Otherwise a regional suffix is dropped
    (``en-US`` -> ``en``) and ``jp`` maps to ``ja``.
    """
    raw = (lang or "").strip().lower().replace("-", "_")
    if not raw:
        return raw

    if os.path.isfile(os.path.join(_lang_dir(), f"{raw}.json")):
        return raw

    code = raw.split("_")[0]
    return "ja" if code == "jp" else code


def coerce_language(lang: str, fallback: str = "en") -> str:
    """Return ``lang`` when that locale exists, otherwise a real fallback.

    Unknown codes use ``fallback`` when that locale file exists. If it does
    not, the first discovered locale is used. With no locale files at all,
    ``fallback`` is returned unchanged.
    """
    codes = _language_codes()
    code = normalize_language("" if lang is None else str(lang))
    if code in codes:
        return code

    fallback_code = normalize_language("" if fallback is None else str(fallback))
    if not codes or fallback_code in codes:
        return fallback_code or "en"
    return codes[0]


def set_language(lang: str):
    """Switch active language.

    Unknown codes fall back to a locale that actually exists (English when
    ``lang/en.json`` is present).
    """
    global _LANG, _STRINGS

    lang = coerce_language(lang)
    _load_language(lang)

    _LANG = lang
    _STRINGS = _LANG_CACHE.get(lang, {})


def set_debug(enabled: bool):
    """Enable or disable debug mode to show raw keys."""
    global _DEBUG_LANG
    _DEBUG_LANG = enabled


def set_warning(enabled: bool):
    """Enable or disable i18n warnings."""
    global _WARN_I18N
    _WARN_I18N = enabled


def get_language() -> str:
    """Return the currently active language code."""
    return _LANG


def tr(key: str, **kwargs) -> str:
    """
    Return the translated string for *key*.

    Behavior:
      1. Debug mode -> return raw key.
      2. Try current language.
      3. Fall back to English.
      4. If English is also missing, return the key.
    """
    if _DEBUG_LANG:
        return key

    if not _STRINGS:
        _load()

    # Try current language first.
    text = _STRINGS.get(key)

    if text is None:
        if _LANG != "en":
            # Report missing key in active language.
            if _WARN_I18N:
                _warn_missing_key(_LANG, key)

            # Fallback to English.
            text = _load_language("en").get(key)

    # Final fallback: key itself.
    if text is None:
        if _WARN_I18N:
            location = _get_call_location()
            print(
                f"[warning] missing key at {location}: key={key!r} is missing from EN"
            )

        text = key

    # Format with provided kwargs.
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            if _WARN_I18N:
                location = _get_call_location()
                print(f"[warning] invalid format tags at {location}: key={key!r}")

    return text


# Eagerly load default language on import.
_load()
