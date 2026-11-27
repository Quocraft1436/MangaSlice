from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QWidget
)
from PySide6.QtCore import Qt

from webtoon_common import key_event_to_combo_string


class ShortcutChooserDialog(QDialog):
    def __init__(self, groups: list, current_shortcuts: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Gán phím tắt chọn nhóm")
        self.setMinimumWidth(460)
        self.resize(460, 500)

        self.groups = groups
        self.inputs = {}

        self.setStyleSheet("""
            QDialog { background: #1e1e2e; color: #cdd6f4; font-family: 'JetBrains Mono', monospace; }
            QLabel { color: #cdd6f4; font-size: 12px; }
            QLineEdit {
                background: #11111b; color: #a6e3a1; border: 1px solid #313244;
                border-radius: 4px; padding: 4px; font-weight: bold; text-align: center;
            }
            QLineEdit:focus { border-color: #89b4fa; }
            QPushButton {
                background: #313244; color: #cdd6f4; border: 1px solid #45475a;
                border-radius: 5px; padding: 6px 12px;
            }
            QPushButton:hover { background: #45475a; border-color: #89b4fa; }
        """)

        layout = QVBoxLayout(self)

        # Search
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Tìm kiếm nhóm...")
        self.search_bar.textChanged.connect(self._filter_groups)
        layout.addWidget(self.search_bar)

        hint = QLabel("Bấm vào ô rồi nhấn phím muốn gán — hỗ trợ tổ hợp Ctrl / Shift / Alt (vd: Ctrl+A)")
        hint.setStyleSheet("color: #6c7086; font-size: 10px; padding: 2px 0;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Clear
        btn_clear_all = QPushButton("Xóa tất cả phím tắt")
        btn_clear_all.setStyleSheet("color: #f38ba8; border: 1px solid #f38ba8;")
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

            # ALT shortcut (phím phụ, KHÔNG phải phím Alt trên bàn phím)
            alt_input = QLineEdit()
            alt_input.setFixedWidth(90)
            alt_input.setAlignment(Qt.AlignCenter)
            alt_input.setPlaceholderText("Phím phụ")

            alt_input.setText(
                (current_shortcuts.get(group, {}).get("alt", "")
                 if isinstance(current_shortcuts.get(group), dict)
                 else "")
            )

            # key override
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

        btn_ok = QPushButton("Lưu cấu hình")
        btn_ok.clicked.connect(self.accept)

        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)

        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)

        layout.addLayout(btn_layout)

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

        # Backspace/Delete không kèm modifier -> xóa phím tắt đang gán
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
