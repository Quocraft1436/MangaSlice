"""
webtoon_common.py
─────────────────────────────────────────────────────────────────────────────
Các thành phần dùng chung giữa PageListWidget.py và CanvasWidget.py:
- Hằng số cấu hình
- PageInfo / CropRect (data model)
- WorkerSignals + các QRunnable task chạy nền (đọc size, thumbnail, full-res)
- PageCache (LRU cache pixmap)
- Hàm tiện ích _collect_image_paths
─────────────────────────────────────────────────────────────────────────────
"""
import os
from collections import OrderedDict

from PySide6.QtCore import Qt, QRect, QPoint, QSize, Signal, QObject, QRunnable
from PySide6.QtGui import QImage, QImageReader, QPixmap, QKeySequence


#─────────────────────────────────────────────────────────────────────────────
# Hằng số cấu hình
#─────────────────────────────────────────────────────────────────────────────
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
THUMB_WIDTH = 70            # page-list thumbnail width (px)
PAGE_CACHE_SIZE = 18        # how many full-res decoded pages the canvas keeps
PRELOAD_MARGIN = 2          # extra pages above/below viewport to pre-decode
LAYOUT_REFRESH_EVERY = 250  # rebuild virtual layout every N probes finished

# ── Auto-fill vùng (double-click) ───────────────────────────────────────────
AUTO_REGION_BLANK_THRESHOLD = 235   # pixel coi là "trắng/blank" nếu R,G,B đều >= giá trị này
AUTO_REGION_INITIAL_MARGIN = 500    # cửa sổ quét ban đầu (px) phía trên/dưới điểm double-click
AUTO_REGION_MAX_MARGIN = 4000       # giới hạn tối đa của cửa sổ quét (tránh quét cả ảnh dài)
AUTO_REGION_MAX_EXPANSIONS = 4      # số lần được phép phóng to cửa sổ quét
AUTO_REGION_MAX_ITER = 3000         # giới hạn số vòng lặp phát triển vùng (an toàn hiệu năng)
AUTO_REGION_MIN_SIZE = 5            # kích thước tối thiểu (px) để chấp nhận vùng tự động


#─────────────────────────────────────────────────────────────────────────────
# Tổ hợp phím tắt (hỗ trợ Ctrl/Shift/Alt) — dùng chung giữa ShortcutChooserDialog
# (bắt phím để gán) và WebtoonCropper.keyPressEvent (so khớp khi làm việc).
#─────────────────────────────────────────────────────────────────────────────
_MODIFIER_ONLY_KEYS = {
    Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_AltGr, Qt.Key_Meta,
}


def key_event_to_combo_string(event) -> "str | None":
    """Chuyển 1 QKeyEvent thành chuỗi tổ hợp phím chuẩn hoá, vd 'A', 'Ctrl+A',
    'Ctrl+Shift+F1'. Cùng 1 hàm được dùng để CẢ bắt phím lúc gán (dialog) LẪN
    so khớp lúc dùng phím tắt, nên luôn sinh ra chuỗi giống nhau cho cùng 1
    tổ hợp phím bấm.

    Trả về None nếu phím bấm chỉ thuần là modifier (Ctrl/Shift/Alt/Meta) hoặc
    không xác định được tên phím.
    """
    key = event.key()
    if key in _MODIFIER_ONLY_KEYS:
        return None

    key_name = QKeySequence(key).toString()
    if not key_name:
        return None

    mods = event.modifiers()
    parts = []
    if mods & Qt.ControlModifier:
        parts.append("Ctrl")
    if mods & Qt.ShiftModifier:
        parts.append("Shift")
    if mods & Qt.AltModifier:
        parts.append("Alt")
    parts.append(key_name)

    return "+".join(parts)


#─────────────────────────────────────────────────────────────────────────────
# Page data
#─────────────────────────────────────────────────────────────────────────────
class PageInfo:
    """Lightweight per-page record. No pixel data is stored here."""
    __slots__ = ("path", "width", "height", "y_offset")

    def __init__(self, path: str):
        self.path = path
        self.width = 0
        self.height = 0
        self.y_offset = 0


class CropRect:
    def __init__(self, rect: QRect, index: int, group: str = "Mặc định"):
        self.rect = QRect(rect)
        self.index = index  # display number
        self.group = group

    def contains(self, point: QPoint) -> bool:
        return self.rect.contains(point)


#─────────────────────────────────────────────────────────────────────────────
# Background workers
#─────────────────────────────────────────────────────────────────────────────
class WorkerSignals(QObject):
    size_ready = Signal(object, int, int)   # PageInfo, width, height
    size_error = Signal(object)             # PageInfo
    thumb_ready = Signal(object, QImage)    # PageInfo, thumbnail image
    page_ready = Signal(object, QImage)     # PageInfo, full-res image


class SizeProbeTask(QRunnable):
    """Reads only the image header to get dimensions - very cheap."""

    def __init__(self, info: PageInfo, signals: WorkerSignals):
        super().__init__()
        self.info = info
        self.signals = signals

    def run(self):
        reader = QImageReader(self.info.path)
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            self.signals.size_ready.emit(self.info, size.width(), size.height())
        else:
            self.signals.size_error.emit(self.info)


class ThumbTask(QRunnable):
    """Decodes a small thumbnail directly (fast, low memory)."""

    def __init__(self, info: PageInfo, target_w: int, signals: WorkerSignals):
        super().__init__()
        self.info = info
        self.target_w = target_w
        self.signals = signals

    def run(self):
        reader = QImageReader(self.info.path)
        size = reader.size()
        if size.isValid() and size.width() > 0:
            ratio = self.target_w / size.width()
            th = max(1, int(size.height() * ratio))
            reader.setScaledSize(QSize(self.target_w, th))
        img = reader.read()
        if not img.isNull():
            self.signals.thumb_ready.emit(self.info, img)


class PageLoadTask(QRunnable):
    """Decodes a full-resolution page for canvas display."""

    def __init__(self, info: PageInfo, signals: WorkerSignals):
        super().__init__()
        self.info = info
        self.signals = signals

    def run(self):
        img = QImage(self.info.path)
        if not img.isNull():
            self.signals.page_ready.emit(self.info, img)


class PageCache:
    """Simple LRU cache mapping PageInfo -> QPixmap."""

    def __init__(self, max_size: int = PAGE_CACHE_SIZE):
        self.max_size = max_size
        self._data: "OrderedDict[PageInfo, QPixmap]" = OrderedDict()

    def get(self, key: PageInfo):
        pix = self._data.get(key)
        if pix is not None:
            self._data.move_to_end(key)
        return pix

    def put(self, key: PageInfo, pixmap: QPixmap):
        self._data[key] = pixmap
        self._data.move_to_end(key)
        while len(self._data) > self.max_size:
            self._data.popitem(last=False)

    def clear(self):
        self._data.clear()


#─────────────────────────────────────────────────────────────────────────────
# helpers
#─────────────────────────────────────────────────────────────────────────────
def _collect_image_paths(urls: list) -> list:
    """Expand dropped/selected paths: keep image files, recurse into folders."""
    paths = []
    for u in urls:
        if os.path.isdir(u):
            for root, _dirs, files in os.walk(u):
                for f in files:
                    if f.lower().endswith(IMAGE_EXTS):
                        paths.append(os.path.join(root, f))
        elif u.lower().endswith(IMAGE_EXTS):
            paths.append(u)
    return paths
