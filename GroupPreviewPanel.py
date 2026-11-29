"""
GroupPreviewPanel.py
─────────────────────────────────────────────────────────────────────────────
Bảng hiển thị vùng Crop theo Nhóm ở bên phải Canvas.
Thiết kế lại thumbnail cực đại (90% Ảnh / 10% Label).
- Click đúp lần 1: Mở hộp thoại Preview xem ảnh phóng to.
- Click đúp lần 2 (hoặc click ảnh trong preview): Nhảy tới vị trí Canvas.
─────────────────────────────────────────────────────────────────────────────
"""

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from libs.i18n import tr


class GroupPreviewPanel(QWidget):
    """Bảng Grid Thumbnail theo Nhóm thiết kế lại (90% Ảnh / 10% Label)."""

    jump_to_rect = Signal(object)

    def __init__(self, main_window=None, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.crop_rect_map = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(4)

        # Header chọn Nhóm
        header_layout = QHBoxLayout()
        self.lbl_group = QLabel(tr("group_label"))
        self.lbl_group.setStyleSheet("font-size: 11px; color: #89b4fa; font-weight: bold;")
        header_layout.addWidget(self.lbl_group)

        self.cbo_group = QComboBox()
        self.cbo_group.currentTextChanged.connect(self.refresh_thumbnails)
        header_layout.addWidget(self.cbo_group)
        layout.addLayout(header_layout)

        # ── Cấu hình Grid xem Thumbnail to ────────────────────────────────
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setWrapping(True)
        self.grid.setSpacing(8)

        # Ô Grid lớn: Rộng 170px, Cao 240px
        self.grid.setGridSize(QSize(170, 240))
        # Kích thước Icon hiển thị chiếm 90% chiều cao (~210px)
        self.grid.setIconSize(QSize(155, 210))

        self.grid.setStyleSheet("""
            QListWidget {
                background: #11111b;
                border: 1px solid #313244;
                border-radius: 6px;
                padding: 4px;
            }
            QListWidget::item {
                background: #1e1e2e;
                border: 1px solid #313244;
                border-radius: 6px;
                color: #cdd6f4;
                font-size: 10px;
                font-weight: bold;
            }
            QListWidget::item:selected {
                border: 2px solid #89b4fa;
                background: #313244;
                color: #89b4fa;
            }
            QListWidget::item:hover {
                border-color: #6c7086;
            }
        """)
        layout.addWidget(self.grid)

        self.grid.itemDoubleClicked.connect(self._on_item_double_clicked)

    def apply_language(self):
        """Cập nhật lại text khi đổi ngôn ngữ."""
        self.lbl_group.setText(tr("group_label"))
        self.refresh_thumbnails()

    def apply_theme(self, theme: dict):
        """Cập nhật giao diện màu sắc của GroupPreviewPanel theo theme mới."""
        c = theme or {
            "bg": "#11111b", "panel": "#181825", "surface": "#1e1e2e",
            "border": "#313244", "fg": "#cdd6f4", "accent": "#89b4fa", "muted": "#6c7086"
        }
        self.lbl_group.setStyleSheet(f"font-size: 11px; color: {c['accent']}; font-weight: bold;")
        self.grid.setStyleSheet(f"""
            QListWidget {{
                background: {c['bg']};
                border: 1px solid {c['border']};
                border-radius: 6px;
                padding: 4px;
            }}
            QListWidget::item {{
                background: {c['surface']};
                border: 1px solid {c['border']};
                border-radius: 6px;
                color: {c['fg']};
                font-size: 10px;
                font-weight: bold;
            }}
            QListWidget::item:selected {{
                border: 2px solid {c['accent']};
                background: {c['border']};
                color: {c['accent']};
            }}
            QListWidget::item:hover {{
                border-color: {c['muted']};
            }}
        """)

    def update_groups(self, groups: list, current_group: str):
        self.cbo_group.blockSignals(True)
        self.cbo_group.clear()
        self.cbo_group.addItems(groups)
        if current_group in groups:
            self.cbo_group.setCurrentText(current_group)
        self.cbo_group.blockSignals(False)
        self.refresh_thumbnails()

    def refresh_thumbnails(self):
        self.grid.clear()
        self.crop_rect_map.clear()

        if not self.main_window or not hasattr(self.main_window, "canvas"):
            return

        canvas = self.main_window.canvas
        selected_group = self.cbo_group.currentText()
        if not selected_group or not canvas.pages:
            return

        rects = [cr for cr in canvas.crop_rects if cr.group == selected_group]
        rects.sort(key=lambda x: x.index)

        for cr in rects:
            pixmap = self._render_crop_pixmap(canvas, cr)
            item = QListWidgetItem()
            item.setText(tr("crop_item_label", index=cr.index))
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            item.setData(Qt.UserRole, cr)
            item.setSizeHint(QSize(160, 230))

            if not pixmap.isNull():
                item.setIcon(QIcon(pixmap))

            self.grid.addItem(item)
            self.crop_rect_map[id(item)] = pixmap

    def _render_crop_pixmap(self, canvas, cr) -> QPixmap:
        r = cr.rect
        rx, ry, rw, rh = r.x(), r.y(), r.width(), r.height()
        if rw <= 0 or rh <= 0:
            return QPixmap()

        img = QImage(rw, rh, QImage.Format_RGB32)
        img.fill(Qt.white)
        painter = QPainter(img)

        r_bottom = ry + rh
        r_right = rx + rw

        for page in canvas.pages:
            if page.height <= 0:
                continue
            page_top = page.y_offset
            if page_top >= r_bottom:
                break
            page_bottom = page_top + page.height
            if page_bottom <= ry:
                continue

            inter_top = max(ry, page_top)
            inter_bottom = min(r_bottom, page_bottom)
            if inter_bottom <= inter_top:
                continue

            src_x = max(0, rx)
            src_right = min(r_right, page.width)
            src_w = src_right - src_x
            if src_w <= 0:
                continue

            src_img = QImage(page.path)
            if src_img.isNull():
                continue

            src_y = inter_top - page_top
            src_h = inter_bottom - inter_top
            sub = src_img.copy(QRect(src_x, src_y, src_w, src_h))

            dst_x = src_x - rx
            dst_y = inter_top - ry
            painter.drawImage(dst_x, dst_y, sub)

        painter.end()
        return QPixmap.fromImage(img)

    def _on_item_double_clicked(self, item: QListWidgetItem):
        cr = item.data(Qt.UserRole)
        if cr:
            self.jump_to_rect.emit(cr)
