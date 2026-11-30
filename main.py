import bisect
import json
import os
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTime,
    QTimer,
    Signal,
    QCoreApplication,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollBar,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
    QApplication,
)

from GroupPreviewPanel import GroupPreviewPanel

PROJECT_VERSION = 1
PROJECT_EXT = ".wtcp"  # Webtoon Crop Project
PROJECT_FILTER = "Webtoon Crop Project (*.wtcp)"

import libs.i18n as i18n
from libs.i18n import tr
from style import CANVAS_WIDGET_STYLE, MAIN_WINDOW_STYLE

try:
    from shortcut_choose import ShortcutChooserDialog
except Exception:
    raise (Exception)

from CanvasWidget import CanvasWidget
from PageListWidget import PageListWidget
from settings import SettingsDialog, _read_theme, load_settings, save_settings

# ── Các thành phần dùng chung ──────────────────────
from webtoon_common import (
    LAYOUT_REFRESH_EVERY,
    PAGE_CACHE_SIZE,
    PRELOAD_MARGIN,
    THUMB_WIDTH,
    CropRect,
    PageCache,
    PageInfo,
    PageLoadTask,
    SizeProbeTask,
    ThumbTask,
    WorkerSignals,
    _collect_image_paths,
    key_event_to_combo_string,
)

# ─────────────────────────────────────────────────────────────────────────────
# Main window
# ─────────────────────────────────────────────────────────────────────────────
class WebtoonCropper(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(app.applicationName())
        self.setMinimumSize(950, 700)
        self.resize(1200, 800)

        self.groups = [tr("default_group_name")]
        self.current_group = tr("default_group_name")

        self.group_shortcuts = {}
        self.shortcut_cycle = defaultdict(int)

        self.overlay_settings = load_settings()
        self.language = self.overlay_settings.get("language", "vi")
        i18n.set_language(self.language)
        self.theme_name = self.overlay_settings.get("theme", "dark")

        # ── Tự động lưu dự án ────────────────────────────────────────────
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        self._apply_autosave_settings()

        self.pool = QThreadPool.globalInstance()
        self.signals = WorkerSignals()
        self.signals.size_ready.connect(self._on_size_ready)
        self.signals.size_error.connect(self._on_size_error)
        self.signals.thumb_ready.connect(self._on_thumb_ready)

        self._info_to_item: dict = {}
        self._probe_total = 0
        self._probe_remaining = 0

        # ── Project Session state ────────────────────────────────────────
        self.session_path: "str | None" = None  # đường dẫn file .wtcp hiện tại
        self._pending_session: "dict | None" = (
            None  # dữ liệu chờ áp dụng sau khi probe xong
        )
        self._session_loading = False  # đang trong quá trình load session?
        self._session_error_infos: list = []  # PageInfo bị lỗi/thiếu khi load session
        self._session_path_folders: list = []  # các thư mục ảnh gốc đã lưu trong .wtcp (fallback khi thiếu ảnh)
        self._session_folder_lookup: "dict | None" = (
            None  # cache basename -> full path, dò trong _session_path_folders
        )

        self._setup_style()
        self._build_ui()
        self._apply_theme_to_widgets()
        self._apply_language()

        self.signals.page_ready.connect(self.canvas.on_page_ready)
        self.canvas.request_page.connect(self._on_request_page)

    def _setup_style(self):
        theme_path = (
            Path(__file__).resolve().parent / "themes" / f"{self.theme_name}.json"
        )
        try:
            theme = json.loads(theme_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            theme = json.loads(
                (Path(__file__).resolve().parent / "themes" / "dark.json").read_text(
                    encoding="utf-8"
                )
            )
        bg, panel, surface, border, fg, accent, muted = (
            theme[k]
            for k in ("bg", "panel", "surface", "border", "fg", "accent", "muted")
        )
        self._colors = dict(
            bg=bg,
            panel=panel,
            surface=surface,
            border=border,
            fg=fg,
            accent=accent,
            muted=muted,
        )
        self.setStyleSheet(f"""
            QMainWindow {{ background: {bg}; }}
            QWidget {{ background: {bg}; color: {fg}; font-family: 'JetBrains Mono', monospace; }}
            QPushButton, QToolButton {{
                background: {surface};
                color: {fg};
                border: 1px solid {border};
                border-radius: 5px;
                padding: 6px 10px;
                font-size: 12px;
            }}
            QPushButton:hover {{ background: {border}; border-color: {accent}; }}
            QPushButton:pressed {{ background: {panel}; }}
            QPushButton:disabled {{ color: {muted}; border-color: {surface}; }}
            QPushButton#crop_btn {{
                background: {panel};
                border-color: {accent};
                color: {accent};
                font-weight: bold;
            }}
            QPushButton#crop_btn:hover {{ background: {accent}; color: {bg}; }}
            QLabel#section_label {{
                color: {muted};
                font-size: 10px;
                padding: 4px 0;
                letter-spacing: 1px;
                font-weight: bold;
            }}
            QStatusBar {{ background: {panel}; color: {muted}; font-size: 11px; }}
            QProgressBar {{
                background: {panel}; border: 1px solid {border}; border-radius: 3px;
                color: {fg}; font-size: 10px; max-width: 220px; max-height: 14px;
            }}
            QProgressBar::chunk {{ background: {accent}; }}
            QSplitter::handle {{ background: {border}; width: 1px; }}
            QToolBar {{ background: {panel}; border-bottom: 1px solid {border}; spacing: 4px; padding: 4px; }}
            QScrollBar:vertical {{ background: {surface}; width: 12px; }}
            QScrollBar::handle:vertical {{ background: {border}; border-radius: 5px; min-height: 24px; }}
            QScrollBar::handle:vertical:hover {{ background: {muted}; }}
            QLineEdit {{
                background: {panel};
                color: {fg};
                border: 1px solid {border};
                border-radius: 5px;
                padding: 4px 6px;
                font-size: 12px;
            }}
            QLineEdit:focus {{ border-color: {accent}; }}
            QListWidget#group_list {{
                background: {panel};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 2px;
            }}
            QListWidget#group_list::item {{
                padding: 6px 8px;
                margin: 2px;
                border-radius: 4px;
                color: {fg};
            }}
            QListWidget#group_list::item:hover {{
                background: {surface};
                border: 1px solid {border};
            }}
            QListWidget#group_list::item:selected {{
                background: {panel};
                border: 1px solid {accent};
                color: {accent};
                font-weight: bold;
            }}
            QMenu {{ background: {surface}; color: {fg}; border: 1px solid {border}; }}
        """)

    def _apply_theme_to_widgets(self):
        c = self._colors
        self.canvas.theme_colors = c
        self.canvas.setStyleSheet(f"background: {c['bg']};")
        self.canvas.update()
        self.page_list.setStyleSheet(f"""
            QListWidget {{ background: {c["panel"]}; color: {c["fg"]}; border: 1px solid {c["border"]}; border-radius: 6px; padding: 4px; }}
            QListWidget::item {{ background: {c["surface"]}; color: {c["fg"]}; border: 1px solid {c["border"]}; border-radius: 4px; padding: 4px; margin: 2px; font-size: 10px; }}
            QListWidget::item:selected {{ background: {c["panel"]}; border-color: {c["accent"]}; }}
            QListWidget::item:hover {{ border-color: {c["muted"]}; }}
        """)
        self.hint_label.setStyleSheet(
            f"color: {c['muted']}; font-size: 9px; padding: 4px;"
        )
        self.rect_count_lbl.setStyleSheet(f"color: {c['accent']}; font-size: 10px;")

        theme_colors = _read_theme(self.theme_name)
        if hasattr(self, "group_preview_panel") and self.group_preview_panel:
            self.group_preview_panel.apply_theme(theme_colors)

    def _build_ui(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)

        self.btn_open_session = QPushButton(tr("open_project"))
        self.btn_open_session.setToolTip(tr("tooltip_open_project"))
        self.btn_open_session.clicked.connect(self._load_session)
        tb.addWidget(self.btn_open_session)

        self.btn_save_session = QPushButton(tr("save_project"))
        self.btn_save_session.setToolTip(tr("tooltip_save_project"))
        self.btn_save_session.clicked.connect(self._save_session)
        tb.addWidget(self.btn_save_session)

        tb.addSeparator()

        self.btn_add = QPushButton(tr("add_images"))
        self.btn_add.clicked.connect(self._open_files)
        tb.addWidget(self.btn_add)

        self.btn_add_folder = QPushButton(tr("add_folder"))
        self.btn_add_folder.setToolTip(tr("tooltip_add_folder"))
        self.btn_add_folder.clicked.connect(self._open_folder)
        tb.addWidget(self.btn_add_folder)

        tb.addSeparator()

        self.btn_delete_menu = QToolButton()
        self.btn_delete_menu.setText(tr("delete"))
        self.btn_delete_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_delete_menu.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )

        warning_label = QLabel(tr("warning_no_confirm_delete"))
        warning_label.setStyleSheet("color: red; font-weight: bold; padding: 5px;")

        widget_container = QWidget()
        layout = QVBoxLayout(widget_container)
        layout.addWidget(warning_label)
        layout.setContentsMargins(0, 0, 0, 0)

        warning_action = QWidgetAction(self)
        warning_action.setDefaultWidget(widget_container)

        delete_menu = QMenu(self)
        delete_menu.addAction(warning_action)

        action_page = QAction(tr("action_delete_current_page"), self)
        action_page.triggered.connect(self._remove_page)

        action_rects = QAction(tr("action_delete_regions_on_page"), self)
        action_rects.triggered.connect(self._clear_rects)

        action_page_and_rects = QAction(tr("action_delete_page_and_regions"), self)
        action_page_and_rects.triggered.connect(self._clear_all)

        action_all = QAction(tr("action_delete_all_reset"), self)
        action_all.triggered.connect(self._reset_project_state)

        delete_menu.addAction(action_page)
        delete_menu.addAction(action_rects)
        delete_menu.addAction(action_page_and_rects)
        delete_menu.addSeparator()
        delete_menu.addAction(action_all)

        self.btn_delete_menu.setMenu(delete_menu)
        tb.addWidget(self.btn_delete_menu)

        self.btn_shortcuts = QPushButton(tr("shortcuts"))
        self.btn_shortcuts.setToolTip(tr("tooltip_shortcuts"))
        self.btn_shortcuts.clicked.connect(self._open_shortcut_dialog)
        tb.addWidget(self.btn_shortcuts)

        self.btn_settings = QPushButton(tr("settings"))
        self.btn_settings.setToolTip(tr("tooltip_settings"))
        self.btn_settings.clicked.connect(self._open_settings_dialog)
        tb.addWidget(self.btn_settings)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(True)
        tb.addWidget(self.progress)

        self.btn_crop = QPushButton(tr("crop_export"))
        self.btn_crop.setObjectName("crop_btn")
        self.btn_crop.setFixedHeight(32)
        self.btn_crop.clicked.connect(self._do_crop)
        self.btn_crop.setEnabled(False)
        tb.addWidget(self.btn_crop)

        central = QWidget()
        self.setCentralWidget(central)
        central_layout = QHBoxLayout(central)
        central_layout.setContentsMargins(8, 8, 8, 8)
        central_layout.setSpacing(8)

        self.main_spliter = QSplitter(Qt.Horizontal)
        self.main_spliter.setHandleWidth(4)
        central_layout.addWidget(self.main_spliter)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 4, 4)
        left_layout.setSpacing(6)

        splitter = QSplitter(Qt.Vertical)
        self.left_splitter = splitter

        header_horizontal = QHBoxLayout()

        lbl = QLabel(tr("pages"))
        self.page_label = lbl
        lbl.setObjectName("section_label")
        lbl.setWordWrap(True)
        header_horizontal.addWidget(lbl)

        self.page_list = PageListWidget()
        self.page_list.pages_added.connect(
            lambda: self._rebuild_layout(full_reset=False)
        )
        self.page_list.pages_removed.connect(
            lambda: self._rebuild_layout(full_reset=True)
        )
        self.page_list.reorder_changed.connect(self._on_pages_reordered)
        self.page_list.setAcceptDrops(True)
        self.page_list.dragEnterEvent = self._list_drag_enter
        self.page_list.dropEvent = self._list_drop

        lbl_group = QLabel(tr("crop_groups"))
        self.group_label = lbl_group
        lbl_group.setObjectName("section_label")

        export_layout = QHBoxLayout()
        export_layout.setSpacing(2)

        self.btn_import_groups = QPushButton(tr("import"))
        self.btn_import_groups.clicked.connect(self._import_groups)
        export_layout.addWidget(self.btn_import_groups)

        self.btn_export_groups = QPushButton(tr("export"))
        self.btn_export_groups.clicked.connect(self._export_groups)
        export_layout.addWidget(self.btn_export_groups)

        self.group_search_edit = QLineEdit()
        self.group_search_edit.setPlaceholderText(tr("search_groups"))
        self.group_search_edit.setClearButtonEnabled(True)
        self.group_search_edit.textChanged.connect(self._filter_groups)

        self.group_list = QListWidget()
        self.group_list.setObjectName("group_list")
        self.group_list.currentRowChanged.connect(self._on_group_selected)

        group_btn_layout = QHBoxLayout()
        group_btn_layout.setSpacing(2)

        self.btn_add_group = QPushButton("+")
        self.btn_add_group.setToolTip(tr("tooltip_add_group"))
        self.btn_add_group.clicked.connect(self._add_group)

        self.btn_remove_group = QPushButton("✕")
        self.btn_remove_group.setToolTip(tr("tooltip_remove_group"))
        self.btn_remove_group.clicked.connect(self._remove_group)

        self.btn_rename_group = QPushButton("✎")
        self.btn_rename_group.setToolTip(tr("tooltip_rename_group"))
        self.btn_rename_group.clicked.connect(self._rename_group)

        group_btn_layout.addWidget(self.btn_add_group)
        group_btn_layout.addWidget(self.btn_remove_group)
        group_btn_layout.addWidget(self.btn_rename_group)

        hint = QLabel(tr("help"))
        self.help_label = hint
        self.hint_label = hint
        hint.setWordWrap(True)

        page_widget = QWidget()
        page_layout = QVBoxLayout(page_widget)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.addLayout(header_horizontal)
        page_layout.addWidget(self.page_list)

        group_widget = QWidget()
        group_layout = QVBoxLayout(group_widget)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.addWidget(lbl_group)
        group_layout.addLayout(export_layout)
        group_layout.addWidget(self.group_search_edit)
        group_layout.addWidget(self.group_list)
        group_layout.addLayout(group_btn_layout)

        splitter.addWidget(page_widget)
        splitter.addWidget(group_widget)

        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)

        left_layout.addWidget(splitter)
        left_layout.addWidget(hint)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        rect_bar = QHBoxLayout()
        lbl2 = QLabel(tr("canvas_help"))
        self.canvas_label = lbl2
        lbl2.setObjectName("section_label")
        rect_bar.addWidget(lbl2)
        rect_bar.addStretch()
        self.rect_count_lbl = QLabel(tr("rect_count_format", count=0))
        self.rect_count_lbl.setStyleSheet("color: #89b4fa; font-size: 10px;")
        rect_bar.addWidget(self.rect_count_lbl)
        right_layout.addLayout(rect_bar)

        canvas_row = QHBoxLayout()
        canvas_row.setContentsMargins(0, 0, 0, 0)
        canvas_row.setSpacing(0)

        self.canvas = CanvasWidget()
        self.canvas.parent_window = self
        self.canvas.status_msg.connect(self._on_canvas_status)
        self.canvas.rect_changed.connect(self._update_rect_count)
        self.canvas.get_groups = lambda: self.groups
        self.canvas.get_shortcuts = lambda: self.group_shortcuts
        self.canvas.group_picked.connect(self._on_group_picked)
        self.canvas.overlay_settings = self.overlay_settings
        canvas_row.addWidget(self.canvas)

        self.scrollbar = QScrollBar(Qt.Vertical)
        self.scrollbar.valueChanged.connect(self.canvas.on_scrollbar_changed)
        self.canvas.scrollbar = self.scrollbar
        canvas_row.addWidget(self.scrollbar)

        right_layout.addLayout(canvas_row)

        self.group_preview_panel = GroupPreviewPanel(main_window=self)
        self.group_preview_panel.jump_to_rect.connect(self.jump_to_crop_rect)

        self.main_spliter.addWidget(left)
        self.main_spliter.addWidget(right)
        self.main_spliter.addWidget(self.group_preview_panel)
        self.main_spliter.setStretchFactor(0, 1)
        self.main_spliter.setStretchFactor(1, 3)
        self.main_spliter.setStretchFactor(2, 1)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage(tr("greeting_message"))

        self._refresh_groups()

    # ── Group Management ──────────────────────────────────────────────────
    def _refresh_groups(self):
        self.group_list.clear()
        for name in self.groups:
            prefix = "● " if name == self.current_group else "   "
            self.group_list.addItem(f"{prefix}{name}")

        row = (
            self.groups.index(self.current_group)
            if self.current_group in self.groups
            else -1
        )
        if row >= 0:
            self.group_list.setCurrentRow(row)

        if hasattr(self, "group_search_edit"):
            self._filter_groups(self.group_search_edit.text())

        self.group_preview_panel.update_groups(self.groups, self.current_group)

    def _filter_groups(self, text: str):
        keyword = text.strip().casefold()
        for row, name in enumerate(self.groups):
            match = keyword in name.casefold()
            self.group_list.setRowHidden(row, not match)

    def _on_group_selected(self, row):
        if row >= 0:
            self.current_group = self.groups[row]
            self.canvas.current_group = self.current_group

    def _on_group_picked(self, group: str):
        if group not in self.groups:
            return
        self.current_group = group
        self.canvas.current_group = group
        self._refresh_groups()

    def _add_group(self):
        name, ok = QInputDialog.getText(self, tr("add_group_title"), tr("add_group_prompt"))
        if ok and name.strip():
            name = name.strip()
            if name not in self.groups:
                self.groups.append(name)
                self._refresh_groups()
                self.current_group = name
                self.canvas.current_group = name
                self.status.showMessage(tr("status_group_added", name=name))

    def _remove_group(self):
        row = self.group_list.currentRow()
        if row >= 0:
            if len(self.groups) <= 1:
                QMessageBox.warning(
                    self, tr("error"), tr("min_one_group_cannot_delete")
                )
                return

            name = self.groups[row]

            reply = QMessageBox.question(
                self,
                tr("delete_group_title"),
                tr("delete_group_confirm", name=name, default_group=tr("default_group_name")),
                QMessageBox.Yes | QMessageBox.No,
            )

            if reply == QMessageBox.Yes:
                default_name = tr("default_group_name")
                for cr in self.canvas.crop_rects:
                    if cr.group == name:
                        cr.group = default_name

                self.groups.remove(name)
                self._refresh_groups()
                self.canvas.update()
                self.status.showMessage(tr("status_group_deleted", name=name))

    def _rename_group(self):
        row = self.group_list.currentRow()
        if row >= 0:
            old_name = self.groups[row]
            if old_name == tr("default_group_name"):
                QMessageBox.warning(self, tr("error"), tr("rename_default_forbidden"))
                return
            new_name, ok = QInputDialog.getText(
                self, tr("rename_group_title"), tr("rename_group_prompt"), text=old_name
            )
            if ok and new_name.strip() and new_name.strip() != old_name:
                new_name = new_name.strip()
                if new_name in self.groups:
                    QMessageBox.warning(self, tr("error"), tr("group_name_exists"))
                    return
                for cr in self.canvas.crop_rects:
                    if cr.group == old_name:
                        cr.group = new_name
                self.groups[row] = new_name
                self.current_group = new_name
                self.canvas.current_group = new_name
                self._refresh_groups()
                self.canvas.update()
                self.status.showMessage(tr("status_group_renamed", name=new_name))

    # ── drag-drop onto page list ────────────────────────────────────────
    def _list_drag_enter(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            QListWidget.dragEnterEvent(self.page_list, e)

    def _list_drop(self, e: QDropEvent):
        if e.mimeData().hasUrls():
            paths = _collect_image_paths([u.toLocalFile() for u in e.mimeData().urls()])
            if paths:
                self._add_files(paths)
        else:
            QListWidget.dropEvent(self.page_list, e)

    # ── file operations ───────────────────────────────────────────────────
    def _open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("dialog_select_images"), "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if paths:
            self._add_files(paths)

    def _open_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, tr("dialog_select_folder")
        )
        if not folder:
            return
        paths = _collect_image_paths([folder])
        if not paths:
            QMessageBox.information(
                self, tr("no_images_found_title"), tr("no_images_found_msg")
            )
            return
        self._add_files(paths)

    def _add_files(self, paths: list, preserve_order: bool = False):
        if preserve_order:
            paths = list(paths)
        else:
            paths = sorted(set(paths))
        if not paths:
            return

        self.page_list.begin_batch()
        new_infos = []
        for path in paths:
            if (
                preserve_order
                and self._session_path_folders
                and not os.path.exists(path)
            ):
                resolved = self._resolve_via_session_folders(path)
                if resolved:
                    path = resolved
            item = self.page_list.add_page_placeholder(path)
            info = item.data(Qt.UserRole)
            self._info_to_item[info] = item
            new_infos.append(info)
        self.page_list.end_batch(len(new_infos))

        n = len(new_infos)
        self._probe_total += n
        self._probe_remaining += n
        self.progress.setRange(0, self._probe_total)
        self.progress.setValue(self._probe_total - self._probe_remaining)
        self.progress.setFormat(tr("progress_reading_images"))
        self.progress.setVisible(True)
        self.status.showMessage(tr("status_added_pages_probing", count=n))

        for info in new_infos:
            self.pool.start(SizeProbeTask(info, self.signals))
            self.pool.start(ThumbTask(info, THUMB_WIDTH, self.signals))

    # ── background probe callbacks ──────────────────────────────────────
    def _on_size_ready(self, info: PageInfo, w: int, h: int):
        info.width, info.height = w, h
        self._on_probe_done()

    def _on_size_error(self, info: PageInfo):
        info.width, info.height = 0, 0
        item = self._info_to_item.get(info)
        if item is not None:
            if not os.path.exists(info.path):
                self.page_list.mark_item_error(
                    item, tr("err_file_not_found")
                )
            else:
                self.page_list.mark_item_error(
                    item, tr("err_file_corrupt")
                )
        if self._session_loading:
            self._session_error_infos.append(info)
        self._on_probe_done()

    def _on_probe_done(self):
        if self._probe_remaining > 0:
            self._probe_remaining -= 1
        done = self._probe_total - self._probe_remaining
        self.progress.setValue(done)

        if self._probe_remaining == 0:
            self.progress.setVisible(False)
            total = self._probe_total
            self._probe_total = 0
            self._rebuild_layout(full_reset=False)
            self.status.showMessage(
                tr("status_probe_done", total=total, count=self.page_list.count())
            )

            if self._pending_session is not None:
                self._finish_session_load()
            if self._session_loading and self._session_error_infos:
                self._maybe_prompt_relink()
        elif done % LAYOUT_REFRESH_EVERY == 0:
            self._rebuild_layout(full_reset=False)

    def _on_thumb_ready(self, info: PageInfo, qimage: QImage):
        item = self._info_to_item.get(info)
        if item is not None:
            self.page_list.set_item_thumb(item, qimage)

    def _on_request_page(self, info: PageInfo):
        self.pool.start(PageLoadTask(info, self.signals))

    # ── Project Session (New / Save / Open) ─────────────────────────────
    def _reset_project_state(self):
        self._info_to_item.clear()
        self._probe_total = 0
        self._probe_remaining = 0
        self._pending_session = None
        self._session_loading = False
        self._session_error_infos = []
        self._session_path_folders = []
        self._session_folder_lookup = None
        self.progress.setVisible(False)

        self.page_list.clear_all()
        self.canvas.clear()

        default_group = tr("default_group_name")
        self.groups = [default_group]
        self.current_group = default_group
        self.group_shortcuts = {}
        self.shortcut_cycle.clear()
        self.canvas.current_group = self.current_group
        self._refresh_groups()

        self.btn_crop.setEnabled(False)
        self.rect_count_lbl.setText(tr("rect_count_format", count=0))

    def _normalize_shortcuts(self):
        fixed = {}
        for group, sc in self.group_shortcuts.items():
            if isinstance(sc, str):
                fixed[group] = {"main": sc, "alt": ""}
            else:
                fixed[group] = {"main": sc.get("main", ""), "alt": sc.get("alt", "")}
        self.group_shortcuts = fixed

    def _collect_session_data(self) -> dict:
        self._normalize_shortcuts()
        pages = self.page_list.get_pages()

        path_folders = []
        _seen_folders = set()
        for p in pages:
            d = os.path.dirname(p.path)
            if d and d not in _seen_folders:
                _seen_folders.add(d)
                path_folders.append(d)

        return {
            "version": PROJECT_VERSION,
            "pages": [p.path for p in pages],
            "path_folders": path_folders,
            "groups": self.groups,
            "current_group": self.current_group,
            "group_shortcuts": self.group_shortcuts,
            "crop_rects": [
                {
                    "x": cr.rect.x(),
                    "y": cr.rect.y(),
                    "w": cr.rect.width(),
                    "h": cr.rect.height(),
                    "index": cr.index,
                    "group": cr.group,
                }
                for cr in self.canvas.crop_rects
            ],
            "selected_rect": self.canvas.selected_rect_idx,
            "view": {
                "scale": self.canvas.scale,
                "scroll": self.canvas.scroll_y,
                "offset_x": self.canvas.offset_x,
            },
            "ui": {
                "window": {
                    "x": self.x(),
                    "y": self.y(),
                    "width": self.width(),
                    "height": self.height(),
                },
                "left_splitter": self.left_splitter.sizes(),
            },
        }

    def _write_session_data(self, path: str) -> bool:
        data = self._collect_session_data()
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            QMessageBox.critical(self, tr("error"), f"{tr('err_save_project')}\n{e}")
            return False

        self.session_path = path
        self.setWindowTitle(f"{app.applicationName()} — {Path(path).stem}")
        return True

    def _save_session(self):
        default_path = self.session_path or "project.wtcp"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog_save_project"), default_path, PROJECT_FILTER
        )
        if not path:
            return
        if not path.lower().endswith(PROJECT_EXT):
            path += PROJECT_EXT

        if self._write_session_data(path):
            self.status.showMessage(tr("status_project_saved", path=path))

    def _load_session(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("dialog_open_project"), "", PROJECT_FILTER)
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            QMessageBox.critical(self, tr("error"), f"{tr('err_read_project')}\n{e}")
            return

        self._reset_project_state()

        default_group = tr("default_group_name")
        groups = data.get("groups") or [default_group]
        if default_group not in groups:
            groups.insert(0, default_group)
        self.groups = groups
        self.current_group = data.get("current_group", default_group)
        if self.current_group not in self.groups:
            self.current_group = default_group
        self.canvas.current_group = self.current_group
        self.group_shortcuts = data.get("group_shortcuts", {}) or {}
        self._refresh_groups()

        ui = data.get("ui") or {}
        win = ui.get("window")
        if win:
            try:
                self.move(int(win.get("x", self.x())), int(win.get("y", self.y())))
                self.resize(
                    int(win.get("width", self.width())),
                    int(win.get("height", self.height())),
                )
            except Exception:
                pass
        splitter_sizes = ui.get("left_splitter")
        if splitter_sizes:
            try:
                self.left_splitter.setSizes([int(s) for s in splitter_sizes])
            except Exception:
                pass

        self.session_path = path
        self.setWindowTitle(f"{app.applicationName()} — {Path(path).stem}")

        pages = data.get("pages") or []
        if not pages:
            self.status.showMessage(tr("status_project_empty"))
            return

        self._pending_session = data
        self._session_loading = True
        self._session_error_infos = []
        self._session_path_folders = data.get("path_folders") or []
        self._session_folder_lookup = None

        self.status.showMessage(tr("status_restoring_project", count=len(pages)))
        self._add_files(pages, preserve_order=True)

    def _finish_session_load(self):
        data = self._pending_session
        self._pending_session = None
        if data is None:
            return

        default_group = tr("default_group_name")
        raw_rects = data.get("crop_rects") or []
        self.canvas.crop_rects = [
            CropRect(
                QRect(r["x"], r["y"], r["w"], r["h"]),
                r.get("index", i + 1),
                r.get("group", default_group),
            )
            for i, r in enumerate(raw_rects)
        ]
        sel = data.get("selected_rect", -1)
        self.canvas.selected_rect_idx = (
            sel if 0 <= sel < len(self.canvas.crop_rects) else -1
        )

        view = data.get("view") or {}
        if "scale" in view:
            self.canvas.scale = float(view["scale"])
            self.canvas._scale_initialized = True
        if "scroll" in view:
            self.canvas.scroll_y = float(view["scroll"])
        if "offset_x" in view:
            self.canvas.offset_x = int(view["offset_x"])
        self.canvas._clamp_scroll()
        self.canvas._update_scrollbar()
        self.canvas.update()

        self._update_rect_count()
        n_missing = len(self._session_error_infos)
        if n_missing:
            self.status.showMessage(tr("status_project_restored_missing", count=n_missing))
        else:
            self.status.showMessage(
                tr("status_project_restored", name=Path(self.session_path).name)
            )

        if not self._session_error_infos:
            self._session_loading = False

    def _resolve_via_session_folders(self, missing_path: str) -> "str | None":
        if self._session_folder_lookup is None:
            lookup: dict = {}
            for folder in self._session_path_folders:
                if not folder or not os.path.isdir(folder):
                    continue
                for root, _dirs, files in os.walk(folder):
                    for f in files:
                        lookup.setdefault(f, os.path.join(root, f))
            self._session_folder_lookup = lookup

        found = self._session_folder_lookup.get(Path(missing_path).name)
        if found and os.path.exists(found):
            return found
        return None

    def _maybe_prompt_relink(self):
        infos = self._session_error_infos
        if not infos:
            self._session_loading = False
            return

        names = "\n".join(f"⚠ {Path(i.path).name}" for i in infos[:15])
        more = tr("missing_images_more", count=len(infos) - 15) if len(infos) > 15 else ""
        box = QMessageBox(self)
        box.setWindowTitle(tr("missing_images_title"))
        box.setText(f"{tr('missing_images_msg', count=len(infos))}\n{names}{more}")
        skip_btn = box.addButton(tr("btn_skip"), QMessageBox.RejectRole)
        relink_btn = box.addButton(tr("btn_select_new_folder"), QMessageBox.AcceptRole)
        box.exec()

        self._session_loading = False

        if box.clickedButton() == relink_btn:
            self._relink_missing(infos)

    def _relink_missing(self, infos: list):
        folder = QFileDialog.getExistingDirectory(
            self, tr("dialog_select_source_folder")
        )
        if not folder:
            return

        if folder not in self._session_path_folders:
            self._session_path_folders.append(folder)
        self._session_folder_lookup = None

        lookup: dict = {}
        for root, _dirs, files in os.walk(folder):
            for f in files:
                lookup.setdefault(f, os.path.join(root, f))

        relinked = []
        still_missing = []
        for info in infos:
            found = lookup.get(Path(info.path).name)
            if found:
                relinked.append((info, found))
            else:
                still_missing.append(info)

        if not relinked:
            self.status.showMessage(tr("status_relink_no_match"))
            return

        n = len(relinked)
        self._probe_total += n
        self._probe_remaining += n
        self.progress.setRange(0, self._probe_total)
        self.progress.setValue(self._probe_total - self._probe_remaining)
        self.progress.setFormat(tr("progress_reading_relinked"))
        self.progress.setVisible(True)

        self._session_error_infos = still_missing
        self._session_loading = True

        for info, new_path in relinked:
            item = self._info_to_item.get(info)
            if item is not None:
                self.page_list.relink_item_path(item, new_path)
            info.width, info.height = 0, 0
            self.pool.start(SizeProbeTask(info, self.signals))
            self.pool.start(ThumbTask(info, THUMB_WIDTH, self.signals))

        self.status.showMessage(
            tr("status_relinked_found", found=n, missing=len(still_missing))
        )

    # ── page management ─────────────────────────────────────────────────
    def _remove_page(self):
        row = self.page_list.currentRow()
        if row >= 0:
            item = self.page_list.item(row)
            info = item.data(Qt.UserRole)
            self._info_to_item.pop(info, None)
        self.page_list.remove_selected()

    def _clear_all(self):
        self._info_to_item.clear()
        self._probe_total = 0
        self._probe_remaining = 0
        self.progress.setVisible(False)
        self.page_list.clear_all()
        self.canvas.clear()
        self.btn_crop.setEnabled(False)
        self.rect_count_lbl.setText(tr("rect_count_format", count=0))

    def _clear_rects(self):
        self.canvas.crop_rects.clear()
        self.canvas.selected_rect_idx = -1
        self.canvas.update()
        self.rect_count_lbl.setText(tr("rect_count_format", count=0))
        self.btn_crop.setEnabled(False)
        self.status.showMessage(tr("status_all_rects_cleared"))

    # ── page reorder (kéo-thả sắp xếp lại / đổi chỗ 2 trang) ─────────────
    def _on_pages_reordered(self):
        pages = self.page_list.get_pages()
        if not pages:
            self.canvas.clear()
            self.btn_crop.setEnabled(False)
            return
        self.canvas.remap_crop_rects_for_reorder(pages)
        self.canvas.update_layout(pages)
        valid = sum(1 for p in pages if p.height > 0)
        if valid == len(pages):
            self.status.showMessage(
                tr("status_pages_layout_ready", count=len(pages), w=self.canvas.total_width, h=self.canvas.total_height)
            )
        self._update_rect_count()

    # ── rebuild virtual layout ──────────────────────────────────────────
    def _rebuild_layout(self, full_reset: bool):
        pages = self.page_list.get_pages()
        if not pages:
            self.canvas.clear()
            self.btn_crop.setEnabled(False)
            return
        if full_reset:
            self.canvas.set_pages(pages)
        else:
            self.canvas.update_layout(pages)
        valid = sum(1 for p in pages if p.height > 0)
        if valid == len(pages):
            self.status.showMessage(
                tr("status_pages_layout_ready", count=len(pages), w=self.canvas.total_width, h=self.canvas.total_height)
            )
        self._update_rect_count()

    # ── crop & export by group (reads source files on demand) ────────────
    def _do_crop(self):
        if not self.canvas.pages or not self.canvas.crop_rects:
            return

        out_dir = QFileDialog.getExistingDirectory(self, tr("dialog_select_crop_output"))
        if not out_dir:
            return

        pages = self.canvas.pages
        y_offsets = self.canvas._y_offsets

        grouped_rects = defaultdict(list)
        for cr in self.canvas.crop_rects:
            grouped_rects[cr.group].append(cr)

        source_cache: "OrderedDict[str, QImage]" = OrderedDict()

        def get_source(path: str) -> QImage:
            img = source_cache.get(path)
            if img is None:
                img = QImage(path)
                source_cache[path] = img
                if len(source_cache) > 8:
                    source_cache.popitem(last=False)
            return img

        total_saved = 0
        errors = []

        for group_name, rects in grouped_rects.items():
            group_dir = os.path.join(out_dir, group_name)
            os.makedirs(group_dir, exist_ok=True)
            rects.sort(key=lambda x: x.index)

            for cr in rects:
                r = cr.rect
                rx, ry, rw, rh = r.x(), r.y(), r.width(), r.height()
                r_bottom = ry + rh
                r_right = rx + rw

                out_img = QImage(rw, rh, QImage.Format_RGB32)
                out_img.fill(Qt.white)
                painter = QPainter(out_img)

                start = bisect.bisect_right(y_offsets, ry) - 1
                start = max(0, start)
                for i in range(start, len(pages)):
                    page = pages[i]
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

                    src_img = get_source(page.path)
                    if src_img.isNull():
                        errors.append(
                            f"{group_name}/#{cr.index} ({Path(page.path).name})"
                        )
                        continue

                    src_y = inter_top - page_top
                    src_h = inter_bottom - inter_top
                    sub = src_img.copy(QRect(src_x, src_y, src_w, src_h))

                    dst_x = src_x - rx
                    dst_y = inter_top - ry
                    painter.drawImage(QPoint(dst_x, dst_y), sub)

                painter.end()

                out_path = os.path.join(group_dir, f"crop_{cr.index:03d}.png")
                ok = out_img.save(out_path, "PNG")
                if ok:
                    total_saved += 1
                else:
                    errors.append(f"{group_name}/#{cr.index}")

        msg = tr("crop_success_msg", saved=total_saved, total=len(self.canvas.crop_rects), path=out_dir)

        project_saved_path = self._maybe_export_project_file(out_dir)
        if project_saved_path:
            msg += f"\n{tr('crop_project_attached_msg', name=os.path.basename(project_saved_path))}"

        if errors:
            shown = ", ".join(errors[:10])
            more = f" (+{len(errors) - 10} khác)" if len(errors) > 10 else ""
            msg += f"\n{tr('crop_errors_msg', errors=f'{shown}{more}')}"
        QMessageBox.information(self, tr("crop_complete_title"), msg)
        self.status.showMessage(
            tr("status_crop_complete", saved=total_saved, groups=len(grouped_rects))
        )

    # ── xuất kèm file dự án (.wtcp) khi crop, nếu bật trong Cài đặt ─────────
    def _maybe_export_project_file(self, out_dir: str) -> "str | None":
        if not self.overlay_settings.get("export_project_file_enabled", False):
            return None

        base_name = Path(self.session_path).stem if self.session_path else "project"
        out_path = os.path.join(out_dir, f"{base_name}.wtcp")

        try:
            data = self._collect_session_data()
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return out_path
        except Exception as e:
            self.status.showMessage(tr("status_export_project_err", err=e))
            return None

    # ── helpers ───────────────────────────────────────────────────────────
    def _on_canvas_status(self, msg: str):
        self.status.showMessage(msg)

    def _update_rect_count(self, _=None):
        n = len(self.canvas.crop_rects)
        self.rect_count_lbl.setText(tr("rect_count_format", count=n))
        self.btn_crop.setEnabled(n > 0 and len(self.canvas.pages) > 0)
        self.group_preview_panel.refresh_thumbnails()

    # -- Tool -----------------------------------------------------------------
    def _export_groups(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog_export_groups"), "groups.json", "JSON Files (*.json)"
        )
        if not path:
            return

        data = {"groups": self.groups, "current_group": self.current_group}

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            self.status.showMessage(tr("status_export_groups_success"))
        except Exception as e:
            QMessageBox.critical(self, tr("error"), str(e))

    def _import_groups(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("dialog_import_groups"), "", "JSON Files (*.json)"
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            groups = data.get("groups", [])
            if not isinstance(groups, list) or not groups:
                QMessageBox.warning(self, tr("error"), tr("err_invalid_json"))
                return

            default_group = tr("default_group_name")
            if default_group not in groups:
                groups.insert(0, default_group)

            self.groups = groups

            self.current_group = data.get("current_group", default_group)
            if self.current_group not in self.groups:
                self.current_group = default_group

            self.canvas.current_group = self.current_group
            self._refresh_groups()
            self.status.showMessage(tr("status_import_groups_success"))

        except Exception as e:
            QMessageBox.critical(self, tr("error"), str(e))

    def _open_shortcut_dialog(self):
        theme_colors = _read_theme(self.theme_name)
        dialog = ShortcutChooserDialog(
            self.groups,
            self.group_shortcuts,
            self,
            theme=theme_colors
        )
        if dialog.exec() == ShortcutChooserDialog.Accepted:
            self.group_shortcuts = dialog.get_shortcuts()
            self.shortcut_cycle.clear()

            status_lst = []
            for group, sc in self.group_shortcuts.items():
                if not isinstance(sc, dict):
                    continue
                keys = ", ".join(k for k in (sc.get("main"), sc.get("alt")) if k)
                if keys:
                    status_lst.append(f"[{keys}] {group}")

            if status_lst:
                msg = tr("status_shortcuts_updated", shortcuts=", ".join(status_lst))
            else:
                msg = tr("status_shortcuts_cleared")

            self.status.showMessage(msg)
            self.canvas.update()

    def _open_settings_dialog(self):
        dialog = SettingsDialog(
            self.overlay_settings,
            self,
            on_reset_autosave=self._reset_autosave_timer,
        )
        if dialog.exec() == SettingsDialog.Accepted:
            self.overlay_settings = dialog.get_settings()
            self.language = self.overlay_settings.get("language", "vi")
            i18n.set_language(self.language)
            self.theme_name = self.overlay_settings.get("theme", "dark")

            self._setup_style()

            theme_colors = _read_theme(self.theme_name)
            self._apply_theme_to_widgets()

            self._apply_language()
            self.canvas.theme_colors = theme_colors
            self.canvas.overlay_settings = self.overlay_settings

            save_settings(self.overlay_settings)
            self.canvas.update()
            self._apply_autosave_settings()
            self.status.showMessage(tr("saved_settings"))

    def _apply_language(self):
        i18n.set_language(self.language)

        widgets = (
            self.btn_open_session,
            self.btn_save_session,
            self.btn_add,
            self.btn_add_folder,
            self.btn_delete_menu,
            self.btn_shortcuts,
            self.btn_settings,
            self.btn_crop,
        )
        keys = (
            "open_project",
            "save_project",
            "add_images",
            "add_folder",
            "delete",
            "shortcuts",
            "settings",
            "crop_export",
        )
        for widget, key in zip(widgets, keys):
            widget.setText(tr(key))

        self.page_label.setText(tr("pages"))
        self.group_label.setText(tr("crop_groups"))
        self.btn_import_groups.setText(tr("import"))
        self.btn_export_groups.setText(tr("export"))
        self.group_search_edit.setPlaceholderText(tr("search_groups"))
        self.help_label.setText(tr("help"))
        self.canvas_label.setText(tr("canvas_help"))

        self.btn_add_group.setToolTip(tr("tooltip_add_group"))
        self.btn_remove_group.setToolTip(tr("tooltip_remove_group"))
        self.btn_rename_group.setToolTip(tr("tooltip_rename_group"))

        if hasattr(self, "group_preview_panel") and self.group_preview_panel:
            self.group_preview_panel.apply_language()
        if hasattr(self, "canvas") and self.canvas:
            self.canvas.update()

    def _apply_new_page_order(self, new_order: list):
        n = self.page_list.count()
        if len(new_order) != n:
            return
        cur = [self.page_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(n)]
        if all(a is b for a, b in zip(cur, new_order)):
            return

        pos = {id(info): i for i, info in enumerate(cur)}
        self.page_list.setUpdatesEnabled(False)
        self.page_list.blockSignals(True)
        try:
            for i, target in enumerate(new_order):
                if cur[i] is target:
                    continue
                j = pos[id(target)]
                self.page_list.swap_rows(i, j)
                cur[i], cur[j] = cur[j], cur[i]
                pos[id(cur[i])] = i
                pos[id(cur[j])] = j
        finally:
            self.page_list.blockSignals(False)
            self.page_list.setUpdatesEnabled(True)

        self.page_list.reorder_changed.emit()

    def jump_to_crop_rect(self, cr):
        if not cr or not self.canvas.pages:
            return

        for idx, rect_item in enumerate(self.canvas.crop_rects):
            if rect_item.index == cr.index and rect_item.group == cr.group:
                self.canvas.selected_rect_idx = idx
                break

        canvas_h = self.canvas.height()
        target_y = cr.rect.center().y() - (canvas_h / (2 * self.canvas.scale))

        self.canvas.scroll_y = max(0, target_y)
        self.canvas._clamp_scroll()
        self.canvas._update_scrollbar()
        self.canvas.update()
        self.status.showMessage(tr("status_jumped_to_rect", index=cr.index, group=cr.group))

    # ── Tự động lưu dự án ────────────────────────────────────────────────
    def _apply_autosave_settings(self):
        enabled = bool(self.overlay_settings.get("autosave_enabled", False))
        minutes = int(self.overlay_settings.get("autosave_interval_minutes", 5) or 1)
        minutes = max(1, minutes)

        self.autosave_timer.stop()
        self.autosave_timer.setInterval(minutes * 60 * 1000)
        if enabled:
            self.autosave_timer.start()

    def _reset_autosave_timer(self) -> bool:
        if self.autosave_timer.isActive():
            self.autosave_timer.stop()
            self.autosave_timer.start()
            return True
        return False

    def _autosave(self):
        if not self.session_path:
            return
        if not self.page_list.get_pages():
            return
        if self._write_session_data(self.session_path):
            self.status.showMessage(
                tr("status_autosaved_at", time=QTime.currentTime().toString('HH:mm:ss')),
                4000,
            )

    def keyPressEvent(self, event):
        combo = key_event_to_combo_string(event)

        if combo:
            combo_cf = combo.casefold()

            matched_groups = [
                group
                for group, shortcut in self.group_shortcuts.items()
                if isinstance(shortcut, dict)
                and (
                    (shortcut.get("main") or "").casefold() == combo_cf
                    or (shortcut.get("alt") or "").casefold() == combo_cf
                )
            ]

            if matched_groups:
                idx = self.shortcut_cycle[combo]

                if idx >= len(matched_groups):
                    idx = 0

                target_group = matched_groups[idx]

                self.shortcut_cycle[combo] = (idx + 1) % len(matched_groups)

                self.current_group = target_group
                self.canvas.current_group = target_group

                self._refresh_groups()

                if self.canvas.selected_rect_idx >= 0:
                    self.canvas.crop_rects[
                        self.canvas.selected_rect_idx
                    ].group = target_group
                    self.canvas.update()
                    self.canvas.rect_changed.emit()
                    self.status.showMessage(
                        tr("status_key_switch_group", combo=combo, group=target_group, current=idx + 1, total=len(matched_groups))
                    )
                else:
                    self.status.showMessage(
                        tr("status_key_switch_group", combo=combo, group=target_group, current=idx + 1, total=len(matched_groups))
                    )
                return

        super().keyPressEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Webtoon Cropper")
    app.setApplicationVersion("1.0")
    app.setStyle("Fusion")
    win = WebtoonCropper()
    win.show()
    sys.exit(app.exec())
