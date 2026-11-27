"""
CanvasWidget.py
─────────────────────────────────────────────────────────────────────────────
Canvas hiển thị dải ảnh webtoon đã ghép ảo (virtualized), cho phép vẽ vùng
crop, zoom/pan/scroll, và (mới) double-click để TỰ ĐỘNG dò vùng nội dung
xung quanh điểm click (auto-fill region), giới hạn bởi vùng nền trống
(blank/màu trắng).
─────────────────────────────────────────────────────────────────────────────
"""
import bisect

from PySide6.QtWidgets import QWidget, QSizePolicy, QMenu, QApplication
from PySide6.QtCore import Qt, QRect, QPoint, Signal
from PySide6.QtGui import (
    QPainter, QPen, QColor, QFont, QPixmap, QImage,
    QDragEnterEvent, QDropEvent, QMouseEvent, QPaintEvent, QFontMetrics, QWheelEvent, QKeyEvent
)

from webtoon_common import (
    PageInfo, CropRect, PageCache, _collect_image_paths,
    PAGE_CACHE_SIZE, PRELOAD_MARGIN,
    AUTO_REGION_BLANK_THRESHOLD, AUTO_REGION_INITIAL_MARGIN,
    AUTO_REGION_MAX_MARGIN, AUTO_REGION_MAX_EXPANSIONS,
    AUTO_REGION_MAX_ITER, AUTO_REGION_MIN_SIZE,
)


#─────────────────────────────────────────────────────────────────────────────
# Canvas: virtualized merged strip + rect drawing + Zoom/Pan/Scroll
#─────────────────────────────────────────────────────────────────────────────
class CanvasWidget(QWidget):
    status_msg = Signal(str)
    rect_changed = Signal()
    request_page = Signal(object)  # PageInfo that needs full-res decode
    group_picked = Signal(str)     # Eyedropper: nhóm vừa được "lấy mẫu" từ 1 vùng có sẵn

    def __init__(self):
        super().__init__()
        self.pages: list[PageInfo] = []
        self._valid_pages: set = set()
        self._y_offsets: list[int] = []
        self.total_width = 0
        self.total_height = 0

        self.crop_rects: list[CropRect] = []
        self.drawing = False
        self.draw_start: QPoint | None = None
        self.draw_current: QPoint | None = None
        self.hover_rect_idx: int = -1
        self.selected_rect_idx: int = -1
        self.resizing_rect_idx: int = -1
        self.resize_corner: str | None = None
        self.resize_anchor: QPoint | None = None

        # Corner handles are sized in screen pixels so they remain usable at
        # every zoom level.
        self._resize_handle_size = 12

        # view transform: image-space -> canvas-space
        #   canvas_x = img_x * scale + offset_x
        #   canvas_y = (img_y - scroll_y) * scale
        self.scale = 1.0
        self.offset_x = 0
        self.scroll_y = 0.0
        self._scale_initialized = False

        self.panning = False
        self.pan_start: QPoint | None = None

        self.page_cache = PageCache(PAGE_CACHE_SIZE)
        self.pending_loads: set = set()

        self.current_group = "Mặc định"
        self.get_groups = None  # Will be set by main window

        # Overlay gợi ý phím tắt nhóm: [phím] nhóm, nhóm ...
        self.get_shortcuts = None  # Will be set by main window -> trả về self.group_shortcuts
        self.overlay_settings: dict = {}  # Will be set by main window (từ settings.py)
        self.theme_colors = {
            "bg": "#11111b", "panel": "#181825", "surface": "#1e1e2e",
            "border": "#313244", "fg": "#cdd6f4", "accent": "#89b4fa", "muted": "#6c7086",
        }

        self.scrollbar = None  # wired in by main window

        # Auto-fill vùng (double-click) — có thể chỉnh threshold từ ngoài
        self.auto_region_threshold = AUTO_REGION_BLANK_THRESHOLD

        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(400, 300)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(f"background: {self.theme_colors['bg']};")

    # ── page / layout management ────────────────────────────────────────
    def clear(self):
        self.pages = []
        self._valid_pages = set()
        self._y_offsets = []
        self.total_width = 0
        self.total_height = 0
        self.crop_rects.clear()
        self.selected_rect_idx = -1
        self.page_cache.clear()
        self.pending_loads.clear()
        self.scroll_y = 0.0
        self._scale_initialized = False
        self._update_scrollbar()
        self.update()

    def set_pages(self, pages: list):
        """Full reset: pages identity/order changed (remove/reorder/clear)."""
        self.pages = pages
        self.crop_rects.clear()
        self.selected_rect_idx = -1
        self.page_cache.clear()
        self.pending_loads.clear()
        self._valid_pages = set(pages)
        self._recompute_layout()
        self.scroll_y = 0.0
        self._scale_initialized = False
        self._maybe_fit_width()
        self._update_scrollbar()
        self.update()

    def remap_crop_rects_for_reorder(self, new_pages: list):
        """Giữ lại các vùng crop khi thứ tự trang thay đổi (kéo-thả sắp xếp
        lại, hoặc đổi chỗ 2 trang qua menu/double-click), thay vì xóa sạch.

        Mỗi vùng crop được "bám" theo trang chứa điểm trên cùng của nó
        (owner page) và khoảng cách cục bộ (local_top) tính từ đỉnh trang đó.
        Sau khi trang đổi vị trí, y_offset của owner page thay đổi -> tính lại
        rect.y() = y_offset MỚI + local_top, giữ nguyên x/width/height.

        QUAN TRỌNG: phải gọi hàm này TRƯỚC khi self.pages/_y_offsets bị ghi
        đè bởi layout mới — tức là lúc gọi, self.pages/_y_offsets vẫn còn là
        layout CŨ (trước khi đổi chỗ), dùng để xác định owner page cho từng
        vùng crop hiện có.

        Giới hạn: nếu 1 vùng crop trải dài qua ranh giới của trang bị đổi chỗ,
        phần nằm ở trang tiếp theo có thể không còn khớp hoàn hảo — trường
        hợp phổ biến (vùng nằm gọn trong 1 trang) luôn được xử lý đúng.
        """
        if not self.pages or not self.crop_rects:
            return

        old_pages = self.pages
        old_offsets = self._y_offsets

        # Tính y_offset MỚI cho từng trang (chưa ghi vào state thật).
        new_offset_by_page = {}
        y = 0
        for p in new_pages:
            new_offset_by_page[p] = y
            y += max(0, p.height)

        kept = []
        for cr in self.crop_rects:
            top = cr.rect.y()
            idx = bisect.bisect_right(old_offsets, top) - 1
            idx = max(0, min(idx, len(old_pages) - 1))
            owner = old_pages[idx]

            new_off = new_offset_by_page.get(owner)
            if new_off is None:
                # Trang chứa vùng này không còn trong danh sách mới -> bỏ vùng.
                continue

            local_top = top - owner.y_offset
            cr.rect = QRect(cr.rect.x(), new_off + local_top, cr.rect.width(), cr.rect.height())
            kept.append(cr)

        self.crop_rects = kept
        if self.selected_rect_idx >= len(self.crop_rects):
            self.selected_rect_idx = -1
        self._renumber()

    def update_layout(self, pages: list):
        """Incremental: same page set (or pages appended), sizes may have
        just arrived from background probes. Keeps crop rects + view."""
        self.pages = pages
        self._valid_pages = set(pages)
        self._recompute_layout()
        self._maybe_fit_width()
        self._clamp_scroll()
        self._update_scrollbar()
        self.update()

    def _recompute_layout(self):
        y = 0
        total_w = 0
        offsets = []
        for p in self.pages:
            p.y_offset = y
            offsets.append(y)
            y += p.height
            if p.width > total_w:
                total_w = p.width
        self.total_height = y
        self.total_width = total_w
        self._y_offsets = offsets

    def _maybe_fit_width(self):
        if not self._scale_initialized and self.total_width > 0:
            avail = max(1, self.width() - 20)
            self.scale = max(0.05, min(avail / self.total_width, 5.0))
            self._scale_initialized = True

    # ── coordinate helpers ──────────────────────────────────────────────
    def _canvas_to_img(self, pt: QPoint) -> QPoint:
        return QPoint(
            int((pt.x() - self.offset_x) / self.scale),
            int(pt.y() / self.scale + self.scroll_y),
        )

    def _img_to_canvas(self, pt: QPoint) -> QPoint:
        return QPoint(
            int(pt.x() * self.scale + self.offset_x),
            int((pt.y() - self.scroll_y) * self.scale),
        )

    def _rect_to_canvas(self, r: QRect) -> QRect:
        tl = self._img_to_canvas(r.topLeft())
        br = self._img_to_canvas(r.bottomRight())
        return QRect(tl, br)

    def _corner_at(self, rect: QRect, point: QPoint) -> str | None:
        """Return the corner handle under a canvas-space point, if any."""
        size = self._resize_handle_size
        corners = {
            "tl": rect.topLeft(), "tr": rect.topRight(),
            "bl": rect.bottomLeft(), "br": rect.bottomRight(),
        }
        for name, corner in corners.items():
            handle = QRect(corner.x() - size // 2, corner.y() - size // 2, size, size)
            if handle.contains(point):
                return name
        return None

    def _resized_rect(self, original: QRect, point: QPoint, corner: str) -> QRect:
        """Resize from one corner while keeping the opposite corner fixed."""
        x, y = point.x(), point.y()
        if corner == "tl":
            right, bottom = original.right(), original.bottom()
            x = min(x, right - 5)
            y = min(y, bottom - 5)
            return QRect(QPoint(x, y), QPoint(right, bottom))
        if corner == "tr":
            left, bottom = original.left(), original.bottom()
            x = max(x, left + 5)
            y = min(y, bottom - 5)
            return QRect(QPoint(left, y), QPoint(x, bottom))
        if corner == "bl":
            right, top = original.right(), original.top()
            x = min(x, right - 5)
            y = max(y, top + 5)
            return QRect(QPoint(x, top), QPoint(right, y))
        left, top = original.left(), original.top()
        x = max(x, left + 5)
        y = max(y, top + 5)
        return QRect(QPoint(left, top), QPoint(x, y))

    def _next_index(self) -> int:
        used = {cr.index for cr in self.crop_rects}
        i = 1
        while i in used:
            i += 1
        return i

    def get_merged_pixmap(self) -> "QPixmap | None":
        """Composite all loaded pages into a single QPixmap for AI scanning.

        Returns None if no pages are loaded or no pages have been decoded yet.
        Pages that are not yet in the cache are rendered as a solid placeholder
        so the geometry is still correct.
        """
        if not self.pages or self.total_width <= 0 or self.total_height <= 0:
            return None

        result = QPixmap(self.total_width, self.total_height)
        result.fill(QColor(self.theme_colors["surface"]))
        painter = QPainter(result)

        any_page_drawn = False
        for page in self.pages:
            if page.height <= 0:
                continue
            pix = self.page_cache.get(page)
            if pix is not None:
                dst = QRect(0, page.y_offset, page.width, page.height)
                painter.drawPixmap(dst, pix)
                any_page_drawn = True

        painter.end()

        if not any_page_drawn:
            return None
        return result

    # ── scrolling ────────────────────────────────────────────────────────
    def _max_scroll(self) -> float:
        if self.scale <= 0:
            return 0.0
        return max(0.0, self.total_height - self.height() / self.scale)

    def _clamp_scroll(self):
        self.scroll_y = max(0.0, min(self.scroll_y, self._max_scroll()))

    def _update_scrollbar(self):
        if self.scrollbar is None:
            return
        max_scroll = int(self._max_scroll())
        self.scrollbar.blockSignals(True)
        self.scrollbar.setRange(0, max_scroll)
        page_step = max(1, int(self.height() / self.scale)) if self.scale > 0 else 1
        self.scrollbar.setPageStep(page_step)
        self.scrollbar.setSingleStep(max(1, page_step // 20))
        self.scrollbar.setValue(int(self.scroll_y))
        self.scrollbar.blockSignals(False)

    def on_scrollbar_changed(self, value: int):
        self.scroll_y = float(value)
        self.update()

    # ── visible range ────────────────────────────────────────────────────
    def _visible_page_range(self):
        """Returns (lo, hi) page indices intersecting the viewport, plus a
        wider (preload_lo, preload_hi) range for background pre-decoding."""
        if not self.pages:
            return (0, 0), (0, 0)
        view_top = self.scroll_y
        view_bottom = self.scroll_y + self.height() / self.scale

        lo = bisect.bisect_right(self._y_offsets, view_top) - 1
        lo = max(0, lo)
        hi = bisect.bisect_left(self._y_offsets, view_bottom)
        hi = min(len(self.pages), max(hi, lo + 1))

        plo = max(0, lo - PRELOAD_MARGIN)
        phi = min(len(self.pages), hi + PRELOAD_MARGIN)
        return (lo, hi), (plo, phi)

    # ── mouse & wheel ─────────────────────────────────────────────────────
    def wheelEvent(self, e: QWheelEvent):
        if not self.pages:
            return
        delta = e.angleDelta().y()
        if e.modifiers() & Qt.ControlModifier:
            # zoom around cursor
            # A fixed 10% decrement feels abrupt near minimum zoom and can
            # make the whole strip appear to jump while zooming out. Use a
            # symmetric exponential step so in/out remain reversible.
            factor = 1.1 if delta > 0 else (1.0 / 1.1)
            new_scale = max(0.05, min(5.0, self.scale * factor))
            mouse_pos = e.position().toPoint()
            img_x = (mouse_pos.x() - self.offset_x) / self.scale
            img_y = mouse_pos.y() / self.scale + self.scroll_y
            self.scale = new_scale
            self.scroll_y = img_y - mouse_pos.y() / self.scale
            content_w = self.total_width * self.scale
            centered_offset = max(0, int((self.width() - content_w) // 2))
            # Keep the cursor's image point fixed when the content is wider
            # than the viewport. When it fits, center it consistently.
            self.offset_x = (
                mouse_pos.x() - img_x * self.scale
                if content_w > self.width()
                else centered_offset
            )
        else:
            # scroll the strip
            step = (-60 if delta > 0 else 60) / self.scale
            self.scroll_y += step
        self._clamp_scroll()
        self._update_scrollbar()
        self.update()

    def mousePressEvent(self, e: QMouseEvent):
        if not self.pages:
            return

        if e.button() == Qt.MiddleButton:
            self.panning = True
            self.pan_start = e.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            return

        if e.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            canvas_pt = e.position().toPoint()
            img_pt = self._canvas_to_img(canvas_pt)
            clicked_idx = -1
            for i, cr in enumerate(self.crop_rects):
                if self._corner_at(self._rect_to_canvas(cr.rect), canvas_pt):
                    clicked_idx = i
                    break

            if clicked_idx >= 0:
                self.selected_rect_idx = clicked_idx
                cr = self.crop_rects[clicked_idx]
                self.resize_corner = self._corner_at(self._rect_to_canvas(cr.rect), canvas_pt)
                self.resizing_rect_idx = clicked_idx
                self.resize_anchor = QPoint(cr.rect.topLeft())
                self.status_msg.emit(f"Đang đổi kích thước vùng #{cr.index}")
                self.setCursor(Qt.SizeFDiagCursor if self.resize_corner in ("tl", "br") else Qt.SizeBDiagCursor)
            elif self.selected_rect_idx >= 0 and self.selected_rect_idx < len(self.crop_rects) and self.crop_rects[self.selected_rect_idx].contains(img_pt):
                clicked_idx = self.selected_rect_idx
                self.selected_rect_idx = clicked_idx
                cr = self.crop_rects[clicked_idx]
                self.status_msg.emit(f"Đã chọn vùng #{cr.index} (Nhóm: {cr.group}) - Chuột phải để đổi nhóm/xóa")
            else:
                for i, cr in enumerate(self.crop_rects):
                    if cr.contains(img_pt):
                        clicked_idx = i
                        break
                if clicked_idx >= 0:
                    self.selected_rect_idx = clicked_idx
                    cr = self.crop_rects[clicked_idx]
                    self.status_msg.emit(f"Đã chọn vùng #{cr.index} (Nhóm: {cr.group}) - Chuột phải để đổi nhóm/xóa")
                else:
                    self.selected_rect_idx = -1
                    self.drawing = True
                    self.draw_start = img_pt
                    self.draw_current = img_pt
            self.update()

    def mouseMoveEvent(self, e: QMouseEvent):
        if not self.pages:
            return

        if self.panning:
            delta = e.position().toPoint() - self.pan_start
            self.scroll_y -= delta.y() / self.scale
            self.offset_x += delta.x()
            self.pan_start = e.position().toPoint()
            self._clamp_scroll()
            self._update_scrollbar()
            self.update()
            return

        if self.resizing_rect_idx >= 0:
            cr = self.crop_rects[self.resizing_rect_idx]
            current = self._canvas_to_img(e.position().toPoint())
            new_rect = self._resized_rect(cr.rect, current, self.resize_corner)
            bounds = QRect(0, 0, self.total_width, self.total_height)
            cr.rect = new_rect.intersected(bounds)
            self.update()
            return

        img_pt = self._canvas_to_img(e.position().toPoint())
        if self.drawing:
            self.draw_current = img_pt
            self.update()
        else:
            old = self.hover_rect_idx
            self.hover_rect_idx = -1
            for i, cr in enumerate(self.crop_rects):
                if cr.contains(img_pt):
                    self.hover_rect_idx = i
                    break
            if old != self.hover_rect_idx:
                self.update()

            if self.hover_rect_idx >= 0:
                corner = self._corner_at(self._rect_to_canvas(self.crop_rects[self.hover_rect_idx].rect), e.position().toPoint())
                if corner:
                    self.setCursor(Qt.SizeFDiagCursor if corner in ("tl", "br") else Qt.SizeBDiagCursor)
                else:
                    self.setCursor(Qt.PointingHandCursor)
                if self.hover_rect_idx != self.selected_rect_idx:
                    cr = self.crop_rects[self.hover_rect_idx]
                    self.status_msg.emit(f"Click để chọn vùng #{cr.index} (Nhóm: {cr.group})")
            else:
                self.setCursor(Qt.CrossCursor)

    def mouseReleaseEvent(self, e: QMouseEvent):
        if not self.pages:
            return

        if e.button() == Qt.MiddleButton:
            self.panning = False
            self.setCursor(Qt.CrossCursor)
            return

        if e.button() == Qt.LeftButton and self.drawing:
            self.drawing = False
            end_pt = self._canvas_to_img(e.position().toPoint())
            rect = QRect(self.draw_start, end_pt).normalized()

            if rect.width() > 5 and rect.height() > 5:
                img_rect = QRect(0, 0, self.total_width, self.total_height)
                rect = rect.intersected(img_rect)
                cr = CropRect(rect, self._next_index(), self.current_group)
                self.crop_rects.append(cr)
                self.selected_rect_idx = len(self.crop_rects) - 1
                self.status_msg.emit(f"Đã thêm vùng #{cr.index} vào nhóm '{cr.group}'. Tổng: {len(self.crop_rects)} vùng.")

            self.draw_start = None
            self.draw_current = None
            self.update()
            self.rect_changed.emit()
        elif e.button() == Qt.LeftButton and self.resizing_rect_idx >= 0:
            self.resizing_rect_idx = -1
            self.resize_corner = None
            self.resize_anchor = None
            self.setCursor(Qt.CrossCursor)
            self.update()
            self.rect_changed.emit()

    def mouseDoubleClickEvent(self, e: QMouseEvent):
        """Double-click: tự động dò và tạo vùng crop bao quanh nội dung
        (điểm ảnh 'active') tại vị trí click, giới hạn bởi vùng nền trống
        xung quanh (auto-fill region). Có thể tắt trong Cài đặt."""
        if not self.pages:
            return
        if e.button() != Qt.LeftButton:
            return
        if not self.overlay_settings.get("auto_region_enabled", True):
            return

        img_pt = self._canvas_to_img(e.position().toPoint())

        # Nếu double-click ngay trong 1 vùng đã có sẵn thì bỏ qua (đã được
        # chọn bởi mousePressEvent phía trên rồi).
        for cr in self.crop_rects:
            if cr.contains(img_pt):
                return

        self._auto_fill_region(img_pt)

    def contextMenuEvent(self, e):
        if not self.pages:
            return
        img_pt = self._canvas_to_img(e.pos())
        for i, cr in enumerate(self.crop_rects):
            if cr.contains(img_pt):
                menu = QMenu(self)

                del_action = menu.addAction("Xóa vùng này")
                del_action.triggered.connect(lambda: self._delete_rect(i))

                if self.get_groups:
                    groups = self.get_groups()
                    if groups:
                        group_menu = menu.addMenu("Chuyển sang nhóm")
                        for g in groups:
                            action = group_menu.addAction(g)
                            action.triggered.connect(lambda checked, idx=i, grp=g: self._change_rect_group(idx, grp))

                pick_action = menu.addAction(f"🎯 Chọn nhanh vùng này (dùng nhóm '{cr.group}' làm nhóm hiện tại)")
                pick_action.triggered.connect(lambda checked, grp=cr.group: self._pick_group_as_current(grp))

                menu.exec(e.globalPos())
                return

    def _pick_group_as_current(self, group: str):
        """Eyedropper: 'lấy mẫu' nhóm từ 1 vùng crop có sẵn và đặt nó làm
        nhóm hiện tại (current_group), y như vẽ vùng mới sẽ vào nhóm này —
        không cần nhớ/bấm phím tắt hay mở panel nhóm bên trái."""
        self.current_group = group
        self.group_picked.emit(group)
        self.status_msg.emit(f"🎯 Đã chọn nhanh nhóm '{group}' làm nhóm hiện tại.")

    def _delete_rect(self, idx):
        self.crop_rects.pop(idx)
        self._renumber()
        self.selected_rect_idx = -1
        self.status_msg.emit(f"Đã xóa vùng. Còn {len(self.crop_rects)} vùng.")
        self.update()
        self.rect_changed.emit()

    # ── phím tắt: Delete/Backspace xóa vùng đang chọn ────────────────────
    def keyPressEvent(self, e: QKeyEvent):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self.selected_rect_idx >= 0 and self.selected_rect_idx < len(self.crop_rects):
                self._delete_rect(self.selected_rect_idx)
                e.accept()
                return
        super().keyPressEvent(e)

    def _change_rect_group(self, idx, new_group):
        self.crop_rects[idx].group = new_group
        self.status_msg.emit(f"Đã chuyển vùng #{self.crop_rects[idx].index} sang nhóm '{new_group}'.")
        self.update()
        self.rect_changed.emit()

    def _renumber(self):
        for i, cr in enumerate(self.crop_rects):
            cr.index = i + 1

    def resizeEvent(self, e):
        self._clamp_scroll()
        self._update_scrollbar()
        self.update()

    # ── async page loading ──────────────────────────────────────────────
    def on_page_ready(self, info: PageInfo, qimage: QImage):
        self.pending_loads.discard(info)
        if info not in self._valid_pages:
            return
        self.page_cache.put(info, QPixmap.fromImage(qimage))
        self.update()

    def _request_visible_pages(self, plo, phi):
        for i in range(plo, phi):
            page = self.pages[i]
            if page.height <= 0:
                continue
            if self.page_cache.get(page) is None and page not in self.pending_loads:
                self.pending_loads.add(page)
                self.request_page.emit(page)

    # ── paint ─────────────────────────────────────────────────────────────
    def paintEvent(self, e: QPaintEvent):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(self.theme_colors["bg"]))

        if not self.pages:
            p.setPen(QColor(self.theme_colors["border"]))
            p.setFont(QFont("monospace", 12))
            p.drawText(self.rect(), Qt.AlignCenter, "Kéo thả ảnh (hoặc cả thư mục) vào đây\nhoặc dùng bảng bên trái")
            return

        (lo, hi), (plo, phi) = self._visible_page_range()
        self._request_visible_pages(plo, phi)

        content_w = int(self.total_width * self.scale)
        # Keep horizontal centering in sync with zoom and resize. Avoid
        # changing the view transform as a side effect of painting.
        self.offset_x = max(0, (self.width() - content_w) // 2)

        for i in range(lo, hi):
            page = self.pages[i]
            if page.height <= 0:
                continue
            top = QPoint(0, page.y_offset)
            dst_tl = self._img_to_canvas(top)
            w_canvas = int(page.width * self.scale)
            h_canvas = int(page.height * self.scale)
            dst = QRect(dst_tl.x(), dst_tl.y(), w_canvas, h_canvas)

            pix = self.page_cache.get(page)
            if pix is not None:
                p.drawPixmap(dst, pix)
            else:
                p.fillRect(dst, QColor(self.theme_colors["surface"]))
                p.setPen(QColor(self.theme_colors["border"]))
                p.setFont(QFont("monospace", 10))
                p.drawText(dst, Qt.AlignCenter, f"Đang tải… ({i + 1}/{len(self.pages)})")

        # crop rects
        for i, cr in enumerate(self.crop_rects):
            if cr.rect.bottom() < self.scroll_y or cr.rect.top() > self.scroll_y + self.height() / self.scale:
                continue
            cr_canvas = self._rect_to_canvas(cr.rect)
            is_hover = (i == self.hover_rect_idx)
            is_selected = (i == self.selected_rect_idx)

            if is_selected:
                fill_color = QColor(249, 226, 175, 60)
            elif is_hover:
                fill_color = QColor(239, 83, 80, 50)
            else:
                fill_color = QColor(137, 180, 250, 35)
            p.fillRect(cr_canvas, fill_color)

            if is_selected:
                border_color = QColor("#f9e2af")
                pen = QPen(border_color, 3, Qt.SolidLine)
            elif is_hover:
                border_color = QColor("#f38ba8")
                pen = QPen(border_color, 2, Qt.SolidLine)
            else:
                border_color = QColor(self.theme_colors["accent"])
                pen = QPen(border_color, 2, Qt.SolidLine)
            p.setPen(pen)
            p.drawRect(cr_canvas)

            label = f"#{cr.index} | {cr.group}"
            font = QFont("monospace", 9, QFont.Bold)
            p.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(label) + 12
            th = fm.height() + 6
            badge = QRect(cr_canvas.left(), cr_canvas.top() - th if cr_canvas.top() > th else cr_canvas.top(), tw, th)
            p.fillRect(badge, border_color)
            p.setPen(QColor(self.theme_colors["surface"]))
            p.drawText(badge, Qt.AlignCenter, label)

        if self.drawing and self.draw_start and self.draw_current:
            r = QRect(self.draw_start, self.draw_current).normalized()
            cr = self._rect_to_canvas(r)
            p.fillRect(cr, QColor(166, 227, 161, 50))
            pen = QPen(QColor("#a6e3a1"), 2, Qt.DashLine)
            p.setPen(pen)
            p.drawRect(cr)
            p.setPen(QColor("#a6e3a1"))
            p.setFont(QFont("monospace", 9))
            p.drawText(cr.topLeft() + QPoint(4, 14), f"{r.width()}×{r.height()}")

        # position indicator
        p.setPen(QColor("#6c7086"))
        p.setFont(QFont("monospace", 9))
        cur_page = bisect.bisect_right(self._y_offsets, self.scroll_y)
        cur_page = max(1, min(cur_page, len(self.pages)))
        p.drawText(8, self.height() - 8, f"Trang ~{cur_page}/{len(self.pages)}  |  zoom {self.scale * 100:.0f}%")

        self._paint_shortcut_overlay(p)

    def _paint_shortcut_overlay(self, p: QPainter):
        """Vẽ overlay gợi ý phím tắt nhóm ở một góc canvas, dạng:
            [phím] nhóm, nhóm, ...
        Bật/tắt, vị trí góc, màu chữ, cỡ chữ được cấu hình qua Cài đặt (settings.py)."""
        settings = self.overlay_settings or {}
        if not settings.get("overlay_enabled", True):
            return
        if not self.get_shortcuts:
            return

        shortcuts = self.get_shortcuts() or {}
        if not shortcuts:
            return

        # Gom nhóm theo phím: phím -> [nhóm, nhóm, ...] (main + phím phụ)
        key_to_groups: dict[str, list] = {}
        for group, sc in shortcuts.items():
            if not isinstance(sc, dict):
                continue
            for slot in ("main", "alt"):
                key = (sc.get(slot) or "").strip()
                if not key:
                    continue
                bucket = key_to_groups.setdefault(key, [])
                if group not in bucket:
                    bucket.append(group)

        if not key_to_groups:
            return

        font_size = int(settings.get("overlay_font_size", 11))
        text_color = QColor(settings.get("overlay_color", "#a6e3a1"))
        corner = settings.get("overlay_corner", "top_right")

        font = QFont("monospace", font_size, QFont.Bold)
        fm = QFontMetrics(font)

        lines = [f"[{key}] {', '.join(groups)}" for key, groups in sorted(key_to_groups.items())]

        pad = 8
        line_h = fm.height() + 4
        max_w = max((fm.horizontalAdvance(line) for line in lines), default=0)
        total_w = max_w + pad * 2
        total_h = line_h * len(lines) + pad * 2

        margin = 10
        if corner == "top_left":
            x0, y0 = margin, margin
        elif corner == "bottom_left":
            x0, y0 = margin, self.height() - total_h - margin
        elif corner == "bottom_right":
            x0, y0 = self.width() - total_w - margin, self.height() - total_h - margin
        else:  # top_right (mặc định)
            x0, y0 = self.width() - total_w - margin, margin

        bg_rect = QRect(x0, y0, total_w, total_h)
        p.fillRect(bg_rect, QColor(17, 17, 27, 205))
        p.setPen(QPen(QColor("#313244"), 1))
        p.drawRect(bg_rect)

        p.setFont(font)
        p.setPen(text_color)
        ty = y0 + pad + fm.ascent()
        for line in lines:
            p.drawText(x0 + pad, ty, line)
            ty += line_h

    # ── drag & drop straight onto canvas ────────────────────────────────
    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e: QDropEvent):
        paths = _collect_image_paths([u.toLocalFile() for u in e.mimeData().urls()])
        if paths:
            self.parent_window._add_files(paths)

    # ── Auto-fill vùng (double-click) ────────────────────────────────────
    def _build_window_image(self, win_top: int, win_bottom: int) -> QImage:
        """Ghép (composite) một cửa sổ dọc [win_top, win_bottom) của dải ảnh
        thành 1 QImage duy nhất, dùng để dò vùng nội dung. Ưu tiên lấy từ
        page_cache (đã decode sẵn) để nhanh, nếu chưa có thì đọc trực tiếp
        từ file."""
        win_top = max(0, win_top)
        win_bottom = min(self.total_height, win_bottom)
        w = self.total_width
        h = win_bottom - win_top
        if w <= 0 or h <= 0:
            return QImage()

        img = QImage(w, h, QImage.Format_RGB32)
        img.fill(Qt.white)
        painter = QPainter(img)

        start = bisect.bisect_right(self._y_offsets, win_top) - 1
        start = max(0, start)
        for i in range(start, len(self.pages)):
            page = self.pages[i]
            if page.height <= 0:
                continue
            page_top = page.y_offset
            if page_top >= win_bottom:
                break
            page_bottom = page_top + page.height
            if page_bottom <= win_top:
                continue

            pix = self.page_cache.get(page)
            if pix is not None:
                src_img = pix.toImage()
            else:
                src_img = QImage(page.path)
                if src_img.isNull():
                    continue

            inter_top = max(win_top, page_top)
            inter_bottom = min(win_bottom, page_bottom)
            if inter_bottom <= inter_top:
                continue

            src_y = inter_top - page_top
            src_h = inter_bottom - inter_top
            src_w = min(page.width, src_img.width())
            if src_w <= 0 or src_h <= 0:
                continue
            sub = src_img.copy(QRect(0, src_y, src_w, src_h))

            dst_y = inter_top - win_top
            painter.drawImage(QPoint(0, dst_y), sub)

        painter.end()
        return img

    @staticmethod
    def _is_blank_color(c: QColor, threshold: int) -> bool:
        if c.alpha() < 10:
            return True
        return c.red() >= threshold and c.green() >= threshold and c.blue() >= threshold

    def _pixel_active(self, image: QImage, x: int, y: int, threshold: int) -> bool:
        if x < 0 or x >= image.width() or y < 0 or y >= image.height():
            return False
        return not self._is_blank_color(image.pixelColor(x, y), threshold)

    def _row_has_active(self, image: QImage, y: int, x0: int, x1: int, threshold: int) -> bool:
        if y < 0 or y >= image.height():
            return False
        x0 = max(0, x0)
        x1 = min(image.width(), x1)
        for x in range(x0, x1):
            if not self._is_blank_color(image.pixelColor(x, y), threshold):
                return True
        return False

    def _col_has_active(self, image: QImage, x: int, y0: int, y1: int, threshold: int) -> bool:
        if x < 0 or x >= image.width():
            return False
        y0 = max(0, y0)
        y1 = min(image.height(), y1)
        for y in range(y0, y1):
            if not self._is_blank_color(image.pixelColor(x, y), threshold):
                return True
        return False

    def _grow_box(self, image: QImage, start_x: int, start_y: int, threshold: int):
        """Phát triển (grow) hộp bao (bounding box) từ 1 điểm active ra 4
        hướng, dừng lại ngay khi gặp hàng/cột hoàn toàn 'trắng/blank'."""
        top, left = start_y, start_x
        bottom, right = start_y + 1, start_x + 1
        iterations = 0
        changed = True
        while changed and iterations < AUTO_REGION_MAX_ITER:
            changed = False
            iterations += 1
            if top > 0 and self._row_has_active(image, top - 1, left, right, threshold):
                top -= 1
                changed = True
            if bottom < image.height() and self._row_has_active(image, bottom, left, right, threshold):
                bottom += 1
                changed = True
            if left > 0 and self._col_has_active(image, left - 1, top, bottom, threshold):
                left -= 1
                changed = True
            if right < image.width() and self._col_has_active(image, right, top, bottom, threshold):
                right += 1
                changed = True
        return top, left, bottom, right

    def _auto_fill_region(self, img_pt: QPoint):
        """Tự động tạo 1 vùng crop bao quanh nội dung (điểm ảnh active) tại
        img_pt, giới hạn bởi vùng nền trống (blank) xung quanh."""
        if (img_pt.x() < 0 or img_pt.x() >= self.total_width or
                img_pt.y() < 0 or img_pt.y() >= self.total_height):
            return

        threshold = self.auto_region_threshold
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            margin = AUTO_REGION_INITIAL_MARGIN
            result_rect = None

            for _attempt in range(AUTO_REGION_MAX_EXPANSIONS):
                win_top = img_pt.y() - margin
                win_bottom = img_pt.y() + margin
                image = self._build_window_image(win_top, win_bottom)
                if image.isNull():
                    break

                win_top_clamped = max(0, win_top)
                local_x = img_pt.x()
                local_y = img_pt.y() - win_top_clamped

                if not self._pixel_active(image, local_x, local_y, threshold):
                    self.status_msg.emit(
                        "Điểm double-click nằm trên vùng trống — không có nội dung để tự động tạo vùng."
                    )
                    return

                top, left, bottom, right = self._grow_box(image, local_x, local_y, threshold)

                touches_top = (top == 0 and win_top_clamped > 0)
                touches_bottom = (bottom == image.height() and (win_top_clamped + image.height()) < self.total_height)
                if (touches_top or touches_bottom) and margin < AUTO_REGION_MAX_MARGIN:
                    margin = min(margin * 2, AUTO_REGION_MAX_MARGIN)
                    continue

                result_rect = QRect(left, top + win_top_clamped, right - left, bottom - top)
                break

            if result_rect is None:
                self.status_msg.emit("Không thể tự động xác định vùng tại điểm này.")
                return

            img_bounds = QRect(0, 0, self.total_width, self.total_height)
            result_rect = result_rect.intersected(img_bounds)
            if result_rect.width() < AUTO_REGION_MIN_SIZE or result_rect.height() < AUTO_REGION_MIN_SIZE:
                self.status_msg.emit("Vùng phát hiện quá nhỏ — vui lòng vẽ tay vùng này.")
                return

            cr = CropRect(result_rect, self._next_index(), self.current_group)
            self.crop_rects.append(cr)
            self.selected_rect_idx = len(self.crop_rects) - 1
            self.status_msg.emit(
                f"Đã tự động tạo vùng #{cr.index} ({result_rect.width()}×{result_rect.height()}px) "
                f"vào nhóm '{cr.group}'. Tổng: {len(self.crop_rects)} vùng."
            )
            self.update()
            self.rect_changed.emit()
        finally:
            QApplication.restoreOverrideCursor()
