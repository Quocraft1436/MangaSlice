"""
PageListWidget.py
─────────────────────────────────────────────────────────────────────────────
Bảng danh sách trang (panel bên trái) với khả năng kéo-thả để sắp xếp lại
thứ tự trang, đánh dấu lỗi ảnh, và đổi vị trí 2 trang qua menu chuột phải.
─────────────────────────────────────────────────────────────────────────────
"""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
)

from libs.i18n import tr
from webtoon_common import THUMB_WIDTH, PageInfo


# ─────────────────────────────────────────────────────────────────────────────
# Page list (left panel) with drag-to-reorder
# ─────────────────────────────────────────────────────────────────────────────
class PageListWidget(QListWidget):
    pages_added = Signal()
    pages_removed = Signal()
    reorder_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setSpacing(4)
        self.setContentsMargins(0, 0, 4, 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setUniformItemSizes(True)  # big perf win for huge lists
        self.setStyleSheet("""
            QListWidget {
                background: #181825;
                border: 1px solid #313244;
                border-radius: 6px;
                padding: 4px;
            }
            QListWidget::item {
                background: #1e1e2e;
                border: 1px solid #313244;
                border-radius: 4px;
                color: #cdd6f4;
                padding: 4px;
                margin: 2px;
                font-size: 10px;
            }
            QListWidget::item:selected {
                background: #313244;
                border-color: #89b4fa;
            }
            QListWidget::item:hover {
                border-color: #6c7086;
            }
        """)
        self._batch_mode = False
        self.model().rowsMoved.connect(self._on_rows_moved)
        # Double-click vào 1 trang -> mở luôn dialog đổi vị trí (thay vì phải
        # chuột phải > chọn menu mới thấy).
        self.itemDoubleClicked.connect(self._prompt_swap)

    def _on_rows_moved(self, *args):
        if not self._batch_mode:
            self.reorder_changed.emit()

    # ── batch add (avoids O(n) work per item while adding thousands) ───────
    def begin_batch(self):
        self._batch_mode = True

    def end_batch(self, added: int):
        self._batch_mode = False
        if added:
            self.pages_added.emit()

    def add_page_placeholder(self, path: str) -> QListWidgetItem:
        item = QListWidgetItem()
        name = Path(path).name
        short = name[:14] + "…" if len(name) > 15 else name
        item.setText(short)
        info = PageInfo(path)
        item.setData(Qt.UserRole, info)
        item.setSizeHint(QSize(130, THUMB_WIDTH + 30))
        self.addItem(item)
        return item

    def set_item_thumb(self, item: QListWidgetItem, qimage: QImage):
        item.setData(Qt.DecorationRole, QPixmap.fromImage(qimage))

    def relink_item_path(self, item: QListWidgetItem, new_path: str):
        """Cập nhật lại PageInfo.path + tên hiển thị sau khi tìm lại được file."""
        info = item.data(Qt.UserRole)
        info.path = new_path
        name = Path(new_path).name
        short = name[:14] + "…" if len(name) > 15 else name
        item.setText(short)
        self.clear_item_error(item)

    def mark_item_error(
        self, item: QListWidgetItem, message: str = None
    ):
        if message is None:
            message = tr("image_read_error")
        if not item.text().endswith(" ⚠"):
            item.setText(item.text() + " ⚠")
        item.setToolTip(message)

    def clear_item_error(self, item: QListWidgetItem):
        text = item.text()
        if text.endswith(" ⚠"):
            item.setText(text[:-2])
        item.setToolTip("")

    def get_pages(self) -> list:
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def remove_selected(self):
        row = self.currentRow()
        if row >= 0:
            self.takeItem(row)
            self.pages_removed.emit()

    def clear_all(self):
        self.clear()
        self.pages_removed.emit()

    # ── right-click: swap page order bằng cách nhập số trang ────────────────
    def contextMenuEvent(self, e):
        item = self.itemAt(e.pos())
        if item is None:
            return

        menu = QMenu(self)
        swap_action = menu.addAction(tr("menu_swap_page"))
        action = menu.exec(e.globalPos())

        if action == swap_action:
            self._prompt_swap(item)

    def _prompt_swap(self, item: QListWidgetItem):
        row = self.row(item)
        total = self.count()
        if total < 2:
            return

        target, ok = QInputDialog.getInt(
            self,
            tr("swap_dialog_title"),
            tr("swap_dialog_prompt", current=row + 1, total=total),
            row + 1,
            1,
            total,
        )
        if not ok:
            return

        target_row = target - 1
        if target_row == row:
            return

        self.swap_rows(row, target_row)

    def swap_rows(self, row_a: int, row_b: int):
        """Hoán đổi nội dung (ảnh, tên, thumbnail) giữa 2 vị trí trong danh sách."""
        if row_a == row_b:
            return
        item_a = self.item(row_a)
        item_b = self.item(row_b)
        if item_a is None or item_b is None:
            return

        text_a, text_b = item_a.text(), item_b.text()
        data_a, data_b = item_a.data(Qt.UserRole), item_b.data(Qt.UserRole)
        deco_a, deco_b = item_a.data(Qt.DecorationRole), item_b.data(Qt.DecorationRole)
        tip_a, tip_b = item_a.toolTip(), item_b.toolTip()

        item_a.setText(text_b)
        item_b.setText(text_a)
        item_a.setData(Qt.UserRole, data_b)
        item_b.setData(Qt.UserRole, data_a)
        item_a.setData(Qt.DecorationRole, deco_b)
        item_b.setData(Qt.DecorationRole, deco_a)
        item_a.setToolTip(tip_b)
        item_b.setToolTip(tip_a)

        self.setCurrentRow(row_b)
        self.reorder_changed.emit()
