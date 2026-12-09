"""
settings.py
─────────────────────────────────────────────────────────────────────────────
Cài đặt ứng dụng: overlay gợi ý phím tắt nhóm hiển thị đè lên canvas, dạng
    [phím] nhóm, nhóm, ...
Cho phép bật/tắt, chọn vị trí góc hiển thị, màu chữ và cỡ chữ. Cấu hình được
lưu bền (persist) qua QSettings nên sẽ được nhớ lại giữa các lần mở app.
─────────────────────────────────────────────────────────────────────────────
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QMessageBox,
    QComboBox, QSlider, QSpinBox, QPushButton, QColorDialog, QGroupBox
)
from PySide6.QtCore import Qt, QSettings, QTime, QCoreApplication
from PySide6.QtGui import QColor
import json
from pathlib import Path
from libs.i18n import coerce_language, get_languages, tr

def _read_theme(theme_name: str) -> dict:
    """Load theme colors from themes/<name>.json, with a safe dark fallback."""
    folder = Path(__file__).resolve().parent / "themes"
    for name in (theme_name, "dark"):
        try:
            data = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
            required = ("bg", "panel", "surface", "border", "fg", "accent", "muted")
            if all(key in data for key in required):
                return data
        except (OSError, json.JSONDecodeError):
            continue
    return {"bg": "#11111b", "panel": "#181825", "surface": "#1e1e2e", "border": "#313244", "fg": "#cdd6f4", "accent": "#89b4fa", "muted": "#6c7086"}

ORG_NAME = "WebtoonCropper"
APP_NAME = "WebtoonCropper"

CORNER_TOP_LEFT = "top_left"
CORNER_TOP_RIGHT = "top_right"
CORNER_BOTTOM_LEFT = "bottom_left"
CORNER_BOTTOM_RIGHT = "bottom_right"

CORNER_KEYS = {
    CORNER_TOP_LEFT: "corner_top_left",
    CORNER_TOP_RIGHT: "corner_top_right",
    CORNER_BOTTOM_LEFT: "corner_bottom_left",
    CORNER_BOTTOM_RIGHT: "corner_bottom_right",
}

DEFAULT_SETTINGS = {
    "language": "vi",
    "theme": "dark",
    "overlay_enabled": True,
    "overlay_corner": CORNER_TOP_RIGHT,
    "overlay_color": "#a6e3a1",
    "overlay_font_size": 11,
    "autosave_enabled": False,
    "autosave_interval_minutes": 5,
    "auto_region_enabled": True,
    "export_project_file_enabled": False,
}


def load_settings() -> dict:
    """Đọc cấu hình overlay + tự động lưu đã lưu (nếu chưa có thì trả về mặc định)."""
    s = QSettings(ORG_NAME, APP_NAME)
    s.beginGroup("shortcut_overlay")
    result = {
        "overlay_enabled": s.value("enabled", DEFAULT_SETTINGS["overlay_enabled"], type=bool),
        "overlay_corner": s.value("corner", DEFAULT_SETTINGS["overlay_corner"], type=str),
        "overlay_color": s.value("color", DEFAULT_SETTINGS["overlay_color"], type=str),
        "overlay_font_size": s.value("font_size", DEFAULT_SETTINGS["overlay_font_size"], type=int),
    }
    s.endGroup()

    s.beginGroup("ui")
    result["language"] = s.value("language", "vi", type=str)
    result["theme"] = s.value("theme", "dark", type=str)
    s.endGroup()
    result["language"] = coerce_language(result["language"])
    theme_folder = Path(__file__).resolve().parent / "themes"
    valid_themes = {p.stem for p in theme_folder.glob("*.json")}
    if result["theme"] not in valid_themes:
        result["theme"] = "dark"

    s.beginGroup("autosave")
    result["autosave_enabled"] = s.value(
        "enabled", DEFAULT_SETTINGS["autosave_enabled"], type=bool
    )
    result["autosave_interval_minutes"] = s.value(
        "interval_minutes", DEFAULT_SETTINGS["autosave_interval_minutes"], type=int
    )
    s.endGroup()

    s.beginGroup("auto_region")
    result["auto_region_enabled"] = s.value(
        "enabled", DEFAULT_SETTINGS["auto_region_enabled"], type=bool
    )
    s.endGroup()

    s.beginGroup("export")
    result["export_project_file_enabled"] = s.value(
        "project_file_enabled", DEFAULT_SETTINGS["export_project_file_enabled"], type=bool
    )
    s.endGroup()

    if result["overlay_corner"] not in CORNER_KEYS:
        result["overlay_corner"] = CORNER_TOP_RIGHT
    if not QColor(result["overlay_color"]).isValid():
        result["overlay_color"] = DEFAULT_SETTINGS["overlay_color"]
    if result["autosave_interval_minutes"] < 1:
        result["autosave_interval_minutes"] = DEFAULT_SETTINGS["autosave_interval_minutes"]

    return result


def save_settings(settings: dict):
    """Lưu cấu hình overlay + tự động lưu xuống QSettings (bền giữa các lần chạy app)."""
    s = QSettings(ORG_NAME, APP_NAME)
    s.beginGroup("ui")
    s.setValue("language", settings.get("language", "vi"))
    s.setValue("theme", settings.get("theme", "dark"))
    s.endGroup()
    s.beginGroup("shortcut_overlay")
    s.setValue("enabled", bool(settings.get("overlay_enabled", True)))
    s.setValue("corner", settings.get("overlay_corner", CORNER_TOP_RIGHT))
    s.setValue("color", settings.get("overlay_color", "#a6e3a1"))
    s.setValue("font_size", int(settings.get("overlay_font_size", 11)))
    s.endGroup()

    s.beginGroup("autosave")
    s.setValue("enabled", bool(settings.get("autosave_enabled", False)))
    s.setValue(
        "interval_minutes",
        max(1, int(settings.get("autosave_interval_minutes", 5))),
    )
    s.endGroup()

    s.beginGroup("auto_region")
    s.setValue("enabled", bool(settings.get("auto_region_enabled", True)))
    s.endGroup()

    s.beginGroup("export")
    s.setValue("project_file_enabled", bool(settings.get("export_project_file_enabled", False)))
    s.endGroup()

    s.sync()


class SettingsDialog(QDialog):
    """Dialog Cài đặt chung của app — hiện gồm overlay gợi ý phím tắt nhóm."""

    def __init__(self, current_settings: dict, parent=None, on_reset_autosave=None):
        super().__init__(parent)
        self.setWindowTitle(tr("settings_title"))
        self.setMinimumWidth(380)

        self._settings = dict(DEFAULT_SETTINGS)
        self._settings.update(current_settings or {})
        self._on_reset_autosave = on_reset_autosave
        self._theme = _read_theme(self._settings.get("theme", "dark"))
        self.setStyleSheet(self._dialog_stylesheet())

        layout = QVBoxLayout(self)

        ui_box = QGroupBox(tr("ui_group"))
        ui_layout = QVBoxLayout(ui_box)
        row_language = QHBoxLayout()
        row_language.addWidget(QLabel(tr("language_label")))
        self.combo_language = QComboBox()
        for code, name in get_languages():
            self.combo_language.addItem(name, code)
        idx = self.combo_language.findData(self._settings.get("language", "vi"))
        self.combo_language.setCurrentIndex(max(0, idx))
        row_language.addWidget(self.combo_language, 1)
        ui_layout.addLayout(row_language)

        row_theme = QHBoxLayout()
        row_theme.addWidget(QLabel(tr("theme_label")))
        self.combo_theme = QComboBox()
        theme_path = Path(__file__).resolve().parent / "themes"
        theme_names = {"dark": "Dark", "qt6": "Qt6", "light": "Light", "raspberry": "Purple Raspberry"}
        for path in sorted(theme_path.glob("*.json")):
            self.combo_theme.addItem(theme_names.get(path.stem, path.stem), path.stem)
        idx = self.combo_theme.findData(self._settings.get("theme", "dark"))
        self.combo_theme.setCurrentIndex(max(0, idx))
        row_theme.addWidget(self.combo_theme, 1)
        ui_layout.addLayout(row_theme)
        layout.addWidget(ui_box)

        self.combo_theme.currentIndexChanged.connect(self._refresh_dialog_theme)
        self._refresh_dialog_theme()
        self._build_remaining_settings(layout)

    def _dialog_stylesheet(self):
        c = self._theme
        return f"""
            QDialog {{ background: {c['bg']}; color: {c['fg']}; font-family: 'JetBrains Mono', monospace; }}
            QLabel {{ color: {c['fg']}; font-size: 12px; }}
            QLabel#settings_hint {{ color: {c['muted']}; font-size: 10px; padding: 2px; }}
            QLabel#settings_status {{ color: {c['accent']}; font-size: 10px; }}
            QGroupBox {{
                color: {c['accent']}; font-weight: bold; font-size: 12px;
                border: 1px solid {c['border']}; border-radius: 6px;
                margin-top: 12px; padding-top: 12px;
            }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; }}
            QComboBox {{
                background: {c['panel']}; color: {c['fg']}; border: 1px solid {c['border']};
                border-radius: 4px; padding: 4px;
            }}
            QSpinBox {{
                background: {c['panel']}; color: {c['fg']}; border: 1px solid {c['border']};
                border-radius: 4px; padding: 4px;
            }}
            QPushButton {{
                background: {c['surface']}; color: {c['fg']}; border: 1px solid {c['border']};
                border-radius: 5px; padding: 6px 12px;
            }}
            QPushButton:hover {{ background: {c['border']}; border-color: {c['accent']}; }}
            QCheckBox {{ color: {c['fg']}; font-size: 12px; }}
            QSlider::groove:horizontal {{ background: {c['border']}; height: 4px; border-radius: 2px; }}
            QSlider::handle:horizontal {{
                background: {c['accent']}; width: 14px; margin: -6px 0; border-radius: 7px;
            }}
        """

    def _refresh_dialog_theme(self, _index=None):
        selected = self.combo_theme.currentData()
        if not selected:
            return
        self._theme = _read_theme(selected)
        self.setStyleSheet(self._dialog_stylesheet())

    def _build_remaining_settings(self, layout):

        box = QGroupBox(tr("overlay_group"))
        box_layout = QVBoxLayout(box)

        self.chk_enabled = QCheckBox(tr("overlay_enable"))
        self.chk_enabled.setChecked(self._settings["overlay_enabled"])
        self.chk_enabled.toggled.connect(self._update_enabled_state)
        box_layout.addWidget(self.chk_enabled)

        # Vị trí góc
        row_pos = QHBoxLayout()
        row_pos.addWidget(QLabel(tr("overlay_position")))
        self.combo_corner = QComboBox()
        for key, key_i18n in CORNER_KEYS.items():
            self.combo_corner.addItem(tr(key_i18n), key)
        idx = self.combo_corner.findData(self._settings["overlay_corner"])
        if idx >= 0:
            self.combo_corner.setCurrentIndex(idx)
        row_pos.addWidget(self.combo_corner, 1)
        box_layout.addLayout(row_pos)

        # Màu chữ
        row_color = QHBoxLayout()
        row_color.addWidget(QLabel(tr("overlay_text_color")))
        self.btn_color = QPushButton()
        self.btn_color.setFixedSize(60, 24)
        self._current_color = QColor(self._settings["overlay_color"])
        self._refresh_color_btn()
        self.btn_color.clicked.connect(self._pick_color)
        row_color.addWidget(self.btn_color)
        row_color.addStretch()
        box_layout.addLayout(row_color)

        # Cỡ chữ
        row_size = QHBoxLayout()
        row_size.addWidget(QLabel(tr("overlay_font_size")))
        self.slider_size = QSlider(Qt.Horizontal)
        self.slider_size.setMinimum(8)
        self.slider_size.setMaximum(24)
        self.slider_size.setValue(int(self._settings["overlay_font_size"]))
        self.lbl_size_val = QLabel(str(self.slider_size.value()))
        self.lbl_size_val.setFixedWidth(24)
        self.slider_size.valueChanged.connect(lambda v: self.lbl_size_val.setText(str(v)))
        row_size.addWidget(self.slider_size, 1)
        row_size.addWidget(self.lbl_size_val)
        box_layout.addLayout(row_size)

        layout.addWidget(box)

        preview_hint = QLabel(tr("overlay_format_hint"))
        preview_hint.setObjectName("settings_hint")
        layout.addWidget(preview_hint)

        # ── Auto-fill vùng khi double-click ─────────────────────────────────
        auto_box = QGroupBox(tr("auto_region_group"))
        auto_layout = QVBoxLayout(auto_box)

        self.chk_auto_region = QCheckBox(tr("auto_region_enable"))
        self.chk_auto_region.setChecked(self._settings["auto_region_enabled"])
        auto_layout.addWidget(self.chk_auto_region)

        auto_hint = QLabel(tr("auto_region_hint"))
        auto_hint.setObjectName("settings_hint")
        auto_hint.setWordWrap(True)
        auto_layout.addWidget(auto_hint)

        layout.addWidget(auto_box)

        # ── Xuất kèm file dự án khi crop ────────────────────────────────────
        export_box = QGroupBox(tr("export_group"))
        export_layout = QVBoxLayout(export_box)

        self.chk_export_project = QCheckBox(tr("export_project_enable"))
        self.chk_export_project.setChecked(self._settings["export_project_file_enabled"])
        export_layout.addWidget(self.chk_export_project)

        export_hint = QLabel(tr("export_project_hint"))
        export_hint.setObjectName("settings_hint")
        export_hint.setWordWrap(True)
        export_layout.addWidget(export_hint)

        layout.addWidget(export_box)

        # ── Tự động lưu dự án ────────────────────────────────────────────
        autosave_box = QGroupBox(tr("autosave_group"))
        autosave_layout = QVBoxLayout(autosave_box)

        self.chk_autosave = QCheckBox(tr("autosave_enable"))
        self.chk_autosave.setChecked(self._settings["autosave_enabled"])
        self.chk_autosave.toggled.connect(self._update_autosave_enabled_state)
        autosave_layout.addWidget(self.chk_autosave)

        row_interval = QHBoxLayout()
        row_interval.addWidget(QLabel(tr("autosave_interval")))
        self.spin_autosave = QSpinBox()
        self.spin_autosave.setMinimum(1)
        self.spin_autosave.setMaximum(180)
        self.spin_autosave.setValue(int(self._settings["autosave_interval_minutes"]))
        row_interval.addWidget(self.spin_autosave, 1)
        autosave_layout.addLayout(row_interval)

        row_reset = QHBoxLayout()
        self.btn_reset_autosave = QPushButton(tr("autosave_reset"))
        self.btn_reset_autosave.setToolTip(tr("autosave_reset_tooltip"))
        self.btn_reset_autosave.clicked.connect(self._handle_reset_autosave)
        row_reset.addWidget(self.btn_reset_autosave)
        self.lbl_reset_status = QLabel("")
        self.lbl_reset_status.setObjectName("settings_status")
        row_reset.addWidget(self.lbl_reset_status)
        row_reset.addStretch()
        autosave_layout.addLayout(row_reset)

        autosave_hint = QLabel(tr("autosave_hint"))
        autosave_hint.setObjectName("settings_hint")
        autosave_hint.setWordWrap(True)
        autosave_layout.addWidget(autosave_hint)

        layout.addWidget(autosave_box)

        self._update_enabled_state(self.chk_enabled.isChecked())
        self._update_autosave_enabled_state(self.chk_autosave.isChecked())

        btn_layout = QHBoxLayout()
        btn_about = QPushButton(tr("btn_about"))
        btn_about.clicked.connect(self._show_about_dialog)
        btn_layout.addWidget(btn_about)
        btn_ok = QPushButton(tr("btn_save"))
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton(tr("btn_cancel"))
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)
        layout.addLayout(btn_layout)

    def _update_enabled_state(self, enabled: bool):
        self.combo_corner.setEnabled(enabled)
        self.btn_color.setEnabled(enabled)
        self.slider_size.setEnabled(enabled)

    def _update_autosave_enabled_state(self, enabled: bool):
        self.spin_autosave.setEnabled(enabled)

    def _handle_reset_autosave(self):
        did_reset = self._on_reset_autosave() if self._on_reset_autosave else False
        if did_reset:
            self.lbl_reset_status.setText(
                tr("autosave_reset_success", time=QTime.currentTime().toString('HH:mm:ss'))
            )
        else:
            self.lbl_reset_status.setText(tr("autosave_reset_disabled"))

    def _refresh_color_btn(self):
        self.btn_color.setStyleSheet(
            f"background:{self._current_color.name()}; "
            f"border:1px solid #45475a; border-radius:4px;"
        )

    def _pick_color(self):
        color = QColorDialog.getColor(self._current_color, self, tr("color_picker_title"))
        if color.isValid():
            self._current_color = color
            self._refresh_color_btn()

    def get_settings(self) -> dict:
        return {
            "language": self.combo_language.currentData()
            or self._settings.get("language", "vi"),
            "theme": self.combo_theme.currentData(),
            "overlay_enabled": self.chk_enabled.isChecked(),
            "overlay_corner": self.combo_corner.currentData(),
            "overlay_color": self._current_color.name(),
            "overlay_font_size": self.slider_size.value(),
            "auto_region_enabled": self.chk_auto_region.isChecked(),
            "export_project_file_enabled": self.chk_export_project.isChecked(),
            "autosave_enabled": self.chk_autosave.isChecked(),
            "autosave_interval_minutes": self.spin_autosave.value(),
        }

    def _show_about_dialog(self):
        app_name = QCoreApplication.applicationName() or "MangaSlice"
        version = QCoreApplication.applicationVersion() or "1.0"
        url = "https://github.com/Quocraft1436/MangaSlice"

        about_text = f"""
        <h3>{app_name}</h3>
        <p><b>{tr("version")}:</b> {version}</p>
        <p><b>{tr("author")}:</b> Quocraft1436</p>
        <p><b>{tr("license")}:</b> MIT</p>
        <p><b>GitHub:</b> <a href="{url}">{url}</a></p>
        """

        QMessageBox.about(self, f"{tr('btn_about')} {app_name}", about_text)
