from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QWidget
)
from PySide6.QtCore import Qt

from libs.i18n import tr
from webtoon_common import key_event_to_combo_string


class ShortcutChooserDialog(QDialog):
    def __init__(self, groups: list, current_shortcuts: dict, parent=None, theme: dict = None):
        super().__init__(parent)
        self.setWindowTitle(tr("shortcut_chooser_title"))
        self.setMinimumWidth(460)
        self.resize(460, 500)

        self.groups = groups
        self.inputs = {}

        # Áp dụng theme động (nếu không truyền vào sẽ dùng mặc định dark)
        self.apply_theme(theme or {
            "bg": "#11111b", "panel": "#181825", "surface": "#1e1e2e",
            "border": "#313244", "fg": "#cdd6f4", "accent": "#89b4fa", "muted": "#6c7086"
        })

        layout = QVBoxLayout(self)

        # Search
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText(tr("shortcut_search_placeholder"))
        self.search_bar.textChanged.connect(self._filter_groups)
        layout.addWidget(self.search_bar)

        hint = QLabel(tr("shortcut_hint"))
        hint.setObjectName("shortcut_hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Clear
        btn_clear_all = QPushButton(tr("shortcut_clear_all"))
        btn_clear_all.setObjectName("btn_clear_all")
        btn_clear_all.clicked.connect(self._clear_all_shortcuts)
        layout.addWidget(btn_clear_all)

        # Scroll
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)

        for group in self.groups:
            row = QHBoxLayout()

            lbl = QLabel(group)
            lbl.setStyleSheet("font-weight: bold;")
            lbl.setFixedWidth(140)

            # MAIN shortcut
            main_input = QLineEdit()
            main_input.setFixedWidth(90)
            main_input.setAlignment(Qt.AlignCenter)
            main_input.setText(
                (current_shortcuts.get(group, {}).get("main", "")
                 if isinstance(current_shortcuts.get(group), dict)
                 else current_shortcuts.get(group, ""))
            )

            # ALT shortcut
            alt_input = QLineEdit()
            alt_input.setFixedWidth(90)
            alt_input.setAlignment(Qt.AlignCenter)
            alt_input.setPlaceholderText(tr("shortcut_alt_placeholder"))

            alt_input.setText(
                (current_shortcuts.get(group, {}).get("alt", "")
                 if isinstance(current_shortcuts.get(group), dict)
                 else "")
            )

            main_input.keyPressEvent = lambda e, inp=main_input: self._handle_key(e, inp)
            alt_input.keyPressEvent = lambda e, inp=alt_input: self._handle_key(e, inp)

            row.addWidget(lbl)
            row.addStretch()
            row.addWidget(main_input)
            row.addWidget(alt_input)

            self.scroll_layout.addLayout(row)

            self.inputs[group] = (lbl, main_input, alt_input, row)

        scroll.setWidget(self.scroll_content)
        layout.addWidget(scroll)

        # Buttons
        btn_layout = QHBoxLayout()

        btn_ok = QPushButton(tr("shortcut_save"))
        btn_ok.clicked.connect(self.accept)

        btn_cancel = QPushButton(tr("shortcut_cancel"))
        btn_cancel.clicked.connect(self.reject)

        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)

        layout.addLayout(btn_layout)

    def apply_theme(self, c: dict):
        """Cập nhật stylesheet động dựa theo biến theme truyền vào."""
        self.setStyleSheet(f"""
            QDialog {{ background: {c['surface']}; color: {c['fg']}; font-family: 'JetBrains Mono', monospace; }}
            QLabel {{ color: {c['fg']}; font-size: 12px; }}
            QLabel#shortcut_hint {{ color: {c['muted']}; font-size: 10px; padding: 2px 0; }}
            QLineEdit {{
                background: {c['bg']}; color: {c['accent']}; border: 1px solid {c['border']};
                border-radius: 4px; padding: 4px; font-weight: bold; text-align: center;
            }}
            QLineEdit:focus {{ border-color: {c['accent']}; }}
            QPushButton {{
                background: {c['panel']}; color: {c['fg']}; border: 1px solid {c['border']};
                border-radius: 5px; padding: 6px 12px;
            }}
            QPushButton:hover {{ background: {c['border']}; border-color: {c['accent']}; }}
            QPushButton#btn_clear_all {{ color: #f38ba8; border: 1px solid #f38ba8; }}
            QScrollArea {{ border: none; background: transparent; }}
            QWidget#scroll_content {{ background: transparent; }}
        """)

    def _filter_groups(self, text):
        for group, (lbl, main, alt, row) in self.inputs.items():
            visible = text.lower() in group.lower()
            lbl.setVisible(visible)
            main.setVisible(visible)
            alt.setVisible(visible)

    def _clear_all_shortcuts(self):
        for _, main, alt, _ in self.inputs.values():
            main.clear()
            alt.clear()

    def _handle_key(self, event, txt_input):
        key = event.key()
        mods = event.modifiers()

        if key in (Qt.Key_Backspace, Qt.Key_Delete) and mods == Qt.NoModifier:
            txt_input.clear()
            return

        combo = key_event_to_combo_string(event)
        if combo:
            txt_input.setText(combo)

    def get_shortcuts(self):
        shortcuts = {}

        for group, (_, main, alt, _) in self.inputs.items():
            main_val = main.text().strip()
            alt_val = alt.text().strip()

            if main_val or alt_val:
                shortcuts[group] = {
                    "main": main_val,
                    "alt": alt_val
                }

        return shortcuts
