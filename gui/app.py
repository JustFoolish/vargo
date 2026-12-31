import json
import os
import sys
import io
import threading
import logging
from typing import Optional, Dict, List, Any
import tkinter as tk
from tkinter import messagebox, filedialog, Toplevel

# 配置日志
logging.basicConfig(
    level=logging.DEBUG,
    format='[APP] %(asctime)s - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

try:
    import ttk
    HAS_TTK = True
except ImportError:
    HAS_TTK = False

try:
    from tkinterdnd2 import DND_FILES
    HAS_DND = True
except ImportError:
    HAS_DND = False

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

from core.zip_extractor import ZipExtractor, ZipError
from core import versioning
from core.database import Database
from core.importer import Importer, ImportResult
from core.remover import Remover
from core.scanner import Scanner
from core.content_scanner import ContentScanner
from core.redundancy import RedundancyAnalyzer
from core.var_parser import VarParser
from gui.canvas_list import VarCanvas
from gui.archive_dialog import ArchiveDialog
from gui.detail_panel import DetailPanel
from gui.config_dialog import ConfigDialog
from gui.delete_dialog import DeleteConfirmDialog, BatchDeleteConfirmDialog
from gui.library_dialog import show_library_dialog
from gui.password_dialog import ZipPasswordDialog
from gui.redundancy_dialog import RedundancyCleanupDialog


def _get_config_path() -> str:
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, 'config.json')


class VargoApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("vargo")

        self.config_path = _get_config_path()
        self.config = self._load_config()

        # 默认窗口：足够同时放下列表和完整详情；上次的大小/位置会恢复
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = max(1100, min(1440, screen_w - 80))
        height = max(720, min(940, screen_h - 80))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(1100, 720)
        saved_geometry = self.config.get('window_geometry')
        if saved_geometry:
            try:
                self.root.geometry(saved_geometry)
            except tk.TclError:
                pass
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.sort_mode = self.config.get('sort_mode', 'scene_time')

        self.db: Optional[Database] = None
        self.scanner: Optional[Scanner] = None
        self.importer: Optional[Importer] = None
        self.remover: Optional[Remover] = None
        self.content_scanner: Optional[ContentScanner] = None
        self._content_scan_running = False

        self.current_import_result: Optional[ImportResult] = None
        self.current_import_dir: Optional[str] = None
        self._import_missing_fills: dict = {}
        self._import_updates: dict = {}
        self._selected_var_name: Optional[str] = None
        self._selected_item: Optional[dict] = None
        self.is_scanning = False
        self.scan_cancelled = False

        self._setup_style()
        self._setup_ui()
        self._init_system()

    def _setup_style(self):
        style = ttk.Style() if HAS_TTK else None

        if HAS_TTK:
            try:
                style.theme_use('clam')
            except:
                pass

        self.colors = {
            'bg_primary': '#1a2634',
            'bg_secondary': '#243447',
            'bg_card': '#2d3f54',
            'bg_card_hover': '#374a5e',
            'accent_blue': '#4a9eff',
            'accent_green': '#2ecc71',
            'accent_red': '#e74c3c',
            'accent_orange': '#f39c12',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
            'text_muted': '#6b7d8f',
            'border': '#3d5066',
            'drop_zone': '#1e3a5f',
            'drop_zone_active': '#2a5a8f',
            'selected_hover': '#3a8eef',
        }

    def _load_config(self) -> dict:
        self.config_created = False
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        self._save_default_config()
        return {'addon_packages_dir': '', 'db_path': 'vargo.db', 'zip_password': '', 'zip_passwords': []}

    def _save_default_config(self):
        default_config = {'addon_packages_dir': '', 'db_path': 'vargo.db',
                          'zip_password': '', 'zip_passwords': [],
                          'library_dirs': [], 'archive_dirs': []}
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(default_config, f, indent=4, ensure_ascii=False)
            self.config_created = True
        except Exception:
            pass

    def _setup_ui(self):
        self.root.configure(bg=self.colors['bg_primary'])

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        self._create_header()
        self._create_main_content()
        self._create_status_bar()
        self._bind_shortcuts()

    def _create_header(self):
        header = tk.Frame(self.root, bg=self.colors['bg_primary'], height=58)
        header.grid(row=0, column=0, sticky='ew')
        header.columnconfigure(0, weight=0)
        header.columnconfigure(1, weight=1)
        header.columnconfigure(2, weight=0)

        btn_frame = tk.Frame(header, bg=self.colors['bg_primary'])
        btn_frame.grid(row=0, column=0, sticky='w', padx=14)

        self._make_header_btn(btn_frame, "⚙ 设置", self._open_config).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "📁 目录", self._open_addon_dir).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "📚 资料库", self._open_library_import).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "📦 源包", self._open_archive_manager).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "🧹 清理旧版", self._open_redundancy_cleanup).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "▶ 启动", self._launch_game,
                              highlight_color=self.colors['accent_green']).pack(side='left', padx=2)
        self._make_header_btn(btn_frame, "❓ 说明", self._show_help).pack(side='left', padx=2)

        title_frame = tk.Frame(header, bg=self.colors['bg_primary'])
        title_frame.grid(row=0, column=1, sticky='ns')
        tk.Label(title_frame, text="vargo", bg=self.colors['bg_primary'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 18, 'bold')).pack(pady=(8, 0))
        self.subtitle_label = tk.Label(title_frame, text="", bg=self.colors['bg_primary'],
                                        fg=self.colors['text_secondary'], font=('Segoe UI', 9))
        self.subtitle_label.pack()

        tk.Label(header, text="VaM 资源管理", bg=self.colors['bg_primary'],
                 fg=self.colors['text_muted'], font=('Segoe UI', 8)).grid(
            row=0, column=2, sticky='e', padx=14)

    def _create_status_bar(self):
        bar = tk.Frame(self.root, bg=self.colors['bg_secondary'], height=28)
        bar.grid(row=2, column=0, sticky='ew')
        bar.grid_propagate(False)
        bar.columnconfigure(1, weight=1)

        self.status_label = tk.Label(bar, text="", bg=self.colors['bg_secondary'],
                                      fg=self.colors['text_secondary'], font=('Segoe UI', 9),
                                      anchor='w')
        self.status_label.grid(row=0, column=0, sticky='w', padx=14, pady=4)

        self.library_stats_label = tk.Label(bar, text="", bg=self.colors['bg_secondary'],
                                             fg=self.colors['text_muted'], font=('Segoe UI', 9),
                                             anchor='e')
        self.library_stats_label.grid(row=0, column=2, sticky='e', padx=14, pady=4)

    def _make_header_btn(self, parent, text, command, highlight_color=None):
        bg = highlight_color if highlight_color else self.colors['bg_secondary']
        btn = tk.Label(parent, text=text, bg=bg, fg=self.colors['text_primary'],
                       font=('Segoe UI', 10), padx=15, pady=8, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self.colors['bg_card_hover']))
        btn.bind('<Leave>', lambda e: btn.configure(bg=bg))
        return btn

    def _create_main_content(self):
        main_frame = tk.Frame(self.root, bg=self.colors['bg_primary'])
        main_frame.grid(row=1, column=0, sticky='nsew', padx=12, pady=(0, 10))
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(0, weight=1)

        paned = tk.PanedWindow(main_frame, orient='horizontal', sashwidth=6,
                               bd=0, relief='flat', sashrelief='flat',
                               bg=self.colors['border'], showhandle=False)
        paned.grid(row=0, column=0, sticky='nsew')
        self.main_paned = paned

        left = tk.Frame(paned, bg=self.colors['bg_primary'])
        right = tk.Frame(paned, bg=self.colors['bg_primary'])
        paned.add(left, minsize=460, width=700)
        paned.add(right, minsize=500, width=720)

        self._create_left_panel(left)
        self._create_right_panel(right)
        self.root.after(200, self._restore_sash)

    def _restore_sash(self):
        try:
            width = self.main_paned.winfo_width()
            sash = self.config.get('main_sash')
            if not isinstance(sash, int) or not (250 < sash < width - 250):
                sash = int(width * 0.52)
            self.main_paned.sash_place(0, sash, 0)
        except Exception:
            pass

    def _create_left_panel(self, parent):
        left_container = tk.Frame(parent, bg=self.colors['bg_primary'])
        left_container.pack(fill='both', expand=True)
        left_container.columnconfigure(0, weight=1)
        left_container.rowconfigure(2, weight=1)

        search_card = self._make_card(left_container)
        search_card.grid(row=0, column=0, sticky='ew', pady=(0, 10))

        search_frame = tk.Frame(search_card, bg=self.colors['bg_card'])
        search_frame.pack(fill='x', padx=10, pady=10)

        tk.Label(search_frame, text="🔍 搜索", bg=self.colors['bg_card'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 10, 'bold')).pack(anchor='w')

        search_input_frame = tk.Frame(search_frame, bg=self.colors['bg_card'])
        search_input_frame.pack(fill='x', pady=(8, 0))

        self.search_entry = tk.Entry(search_input_frame, font=('Segoe UI', 11), bg=self.colors['bg_secondary'],
                                     fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                     relief='flat', bd=0)
        self.search_entry.pack(side='left', fill='x', expand=True, padx=(0, 8))
        self.search_entry.bind('<Return>', lambda e: self._on_search())

        self._make_action_btn(search_input_frame, "搜索", self._on_search,
                              self.colors['accent_blue']).pack(side='left', padx=2)
        self._make_action_btn(search_input_frame, "清除", self._clear_search,
                              self.colors['text_muted']).pack(side='left')

        # 类型筛选栏
        type_filter_card = self._make_card(left_container)
        type_filter_card.grid(row=1, column=0, sticky='ew', pady=(0, 10))

        type_filter_frame = tk.Frame(type_filter_card, bg=self.colors['bg_card'])
        type_filter_frame.pack(fill='x', padx=8, pady=6)

        tk.Label(type_filter_frame, text="筛选:", bg=self.colors['bg_card'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 9, 'bold')).pack(side='left', padx=(0, 6))

        self._type_btns: dict[str, tk.Label] = {}
        self._active_type: str = ""  # 当前选中的类型，空=全部

        type_filters = [
            ("全部", ""),
            ("场景", "scene"),
            ("服装", "clothing"),
            ("头发", "hair"),
            ("变形", "morph"),
            ("插件", "plugin"),
            ("贴图", "texture"),
            ("资产", "asset"),
            ("姿势", "pose"),
            ("其他", "unknown"),
        ]

        for label_text, type_val in type_filters:
            btn = tk.Label(type_filter_frame, text=label_text,
                           bg=self.colors['bg_secondary'], fg=self.colors['text_secondary'],
                           font=('Segoe UI', 8), padx=5, pady=2, cursor='hand1')
            btn.pack(side='left', padx=1)
            btn.bind('<Button-1>', lambda e, tv=type_val: self._on_type_filter(tv))
            btn.bind('<Enter>', lambda e, b=btn: b.configure(bg=self.colors['accent_blue'], fg='#ffffff'))
            btn.bind('<Leave>', lambda e, b=btn, tv=type_val:
                     b.configure(
                         bg=self.colors['accent_blue'] if self._active_type == tv else self.colors['bg_secondary'],
                         fg='#ffffff' if self._active_type == tv else self.colors['text_secondary']))
            self._type_btns[type_val] = btn

        # 默认高亮"全部"按钮
        all_btn = self._type_btns.get("")
        if all_btn:
            all_btn.configure(bg=self.colors['accent_blue'], fg='#ffffff')

        scene_filter_frame = tk.Frame(type_filter_card, bg=self.colors['bg_card'])
        scene_filter_frame.pack(fill='x', padx=8, pady=(0, 6))
        self.playable_only_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            scene_filter_frame, text="仅显示可游玩场景（隐藏 环境/素材/工具）",
            variable=self.playable_only_var, command=self._refresh_var_list,
            bg=self.colors['bg_card'], fg=self.colors['text_secondary'],
            selectcolor=self.colors['bg_secondary'],
            activebackground=self.colors['bg_card'],
            activeforeground=self.colors['text_primary'],
            font=('Segoe UI', 8), bd=0, highlightthickness=0,
            cursor='hand1').pack(side='left')
        self.favorite_only_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            scene_filter_frame, text="❤ 仅显示收藏",
            variable=self.favorite_only_var, command=self._refresh_var_list,
            bg=self.colors['bg_card'], fg=self.colors['accent_green'],
            selectcolor=self.colors['bg_secondary'],
            activebackground=self.colors['bg_card'],
            activeforeground=self.colors['accent_green'],
            font=('Segoe UI', 8), bd=0, highlightthickness=0,
            cursor='hand1').pack(side='left', padx=(14, 0))

        list_card = self._make_card(left_container)
        list_card.grid(row=2, column=0, sticky='nsew')

        header_frame = tk.Frame(list_card, bg=self.colors['bg_card'])
        header_frame.pack(fill='x', padx=15, pady=(12, 5))

        tk.Label(header_frame, text="📦 已安装的 Var", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 12, 'bold')).pack(side='left')

        self.list_stats_label = tk.Label(header_frame, text="", bg=self.colors['bg_card'],
                                          fg=self.colors['text_muted'], font=('Segoe UI', 9))
        self.list_stats_label.pack(side='right')

        self.sort_btn = tk.Label(header_frame, text="排序: 场景优先",
                                  bg=self.colors['bg_secondary'], fg=self.colors['text_secondary'],
                                  font=('Segoe UI', 8), padx=8, pady=2, cursor='hand1')
        self.sort_btn.pack(side='right', padx=(0, 8))
        self.sort_btn.config(text=f"排序: {dict(self.SORT_MODES).get(self.sort_mode, '场景优先')}")
        self.sort_btn.bind('<Button-1>', lambda e: self._cycle_sort())
        self.sort_btn.bind('<Enter>', lambda e: self.sort_btn.configure(bg=self.colors['accent_blue'],
                                                                       fg='#ffffff'))
        self.sort_btn.bind('<Leave>', lambda e: self.sort_btn.configure(bg=self.colors['bg_secondary'],
                                                                       fg=self.colors['text_secondary']))

        self.var_canvas = VarCanvas(
            list_card,
            item_height=100,
            thumb_size=70,
            on_select=self._on_var_selected,
            on_double_click=self._on_var_double_click
        )
        self.var_canvas.pack(fill='both', expand=True, padx=10, pady=(0, 5))

        btn_bar = tk.Frame(list_card, bg=self.colors['bg_card'])
        btn_bar.pack(fill='x', padx=10, pady=(0, 10))

        self._make_action_btn(btn_bar, "↻ 刷新", self._refresh_var_list,
                              self.colors['accent_blue']).pack(side='left', padx=3)
        self._make_action_btn(btn_bar, "🗑 删除", self._delete_selected,
                              self.colors['accent_red']).pack(side='left', padx=3)

    def _create_right_panel(self, parent):
        right_container = tk.Frame(parent, bg=self.colors['bg_primary'])
        right_container.pack(fill='both', expand=True)
        right_container.columnconfigure(0, weight=1)
        right_container.rowconfigure(0, weight=0)  # 导入区不自动扩展
        right_container.rowconfigure(1, weight=1)  # 详情区自动扩展

        import_card = self._make_card(right_container)
        import_card.grid(row=0, column=0, sticky='ew', pady=(0, 8))

        self.import_header = tk.Frame(import_card, bg=self.colors['bg_card'])
        self.import_header.pack(fill='x', padx=15, pady=(8, 0))
        tk.Label(self.import_header, text="📥 导入 Var", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 12, 'bold'),
                 anchor='w').pack(side='left')
        self.import_toggle_btn = tk.Label(self.import_header, text="收起 ▴",
                                          bg=self.colors['bg_secondary'],
                                          fg=self.colors['text_secondary'],
                                          font=('Segoe UI', 9), padx=8, pady=2,
                                          cursor='hand1')
        self.import_toggle_btn.pack(side='right')
        self.import_toggle_btn.bind('<Button-1>', lambda e: self._toggle_import_panel())

        self.import_body = tk.Frame(import_card, bg=self.colors['bg_card'])
        self.import_body.pack(fill='both', expand=True)

        self.import_recommend_label = tk.Label(
            self.import_body, text="", bg=self.colors['bg_card'],
            fg=self.colors['accent_green'], font=('Segoe UI', 9, 'bold'),
            anchor='w', justify='left', wraplength=640)

        self.drop_frame = tk.Frame(self.import_body, bg=self.colors['drop_zone'], relief='solid', bd=2)
        self.drop_frame.pack(fill='x', padx=15, pady=10)
        self.drop_frame.configure(highlightbackground=self.colors['border'], highlightthickness=2)

        self.drop_label = tk.Label(
            self.drop_frame,
            text="拖拽文件夹或 .var 文件到此处\n或点击选择文件/文件夹",
            bg=self.colors['drop_zone'], fg=self.colors['text_secondary'],
            font=('Segoe UI', 11), justify='center', pady=18
        )
        self.drop_label.pack(fill='both', padx=15, pady=12)
        self.drop_enabled = True
        self.drop_label.bind('<Button-1>', lambda e: self._on_drop_click(e))
        self.drop_frame.bind('<Enter>', lambda e: self._on_drop_enter())
        self.drop_frame.bind('<Leave>', lambda e: self._on_drop_leave())

        if HAS_DND:
            try:
                self.drop_frame.drop_target_register(DND_FILES)
                self.drop_frame.dnd_bind('<<Drop>>', self._on_drop)
            except Exception:
                # 纯 tk.Tk 或打包环境缺少 tkdnd 时不启用拖拽
                pass

        self.var_selector_frame = tk.Frame(self.import_body, bg=self.colors['bg_card'])
        self.var_selector_frame.pack_forget()

        tk.Label(self.var_selector_frame, text="选择主 Var:", bg=self.colors['bg_card'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 10)).pack(anchor='w', pady=(5, 3))

        selector_container = tk.Frame(self.var_selector_frame, bg=self.colors['bg_card'])
        selector_container.pack(fill='x', pady=(0, 5))

        # Canvas 固定高度用于滚动
        self.selector_canvas = tk.Canvas(selector_container, height=150,
                                         bg=self.colors['bg_secondary'],
                                         highlightthickness=0, relief='flat')
        self.selector_canvas.pack(side='left', fill='both', expand=True)
        self.selector_frame = tk.Frame(self.selector_canvas, bg=self.colors['bg_secondary'])
        self.selector_canvas.create_window((0, 0), window=self.selector_frame, anchor='nw')

        self.selector_scroll = tk.Scrollbar(selector_container, orient='vertical')
        self.selector_scroll.pack(side='right', fill='y')
        self.selector_scroll.config(command=self.selector_canvas.yview)
        self.selector_canvas.config(yscrollcommand=self.selector_scroll.set)

        # 递归绑定鼠标滚轮到所有子控件
        def on_mousewheel(e):
            self.selector_canvas.yview_scroll(int(-1 * (e.delta / 120)), 'units')
        def bind_mousewheel_to_children(widget):
            widget.bind('<MouseWheel>', on_mousewheel)
            for child in widget.winfo_children():
                bind_mousewheel_to_children(child)
        self.selector_frame.bind('<Map>', lambda e: bind_mousewheel_to_children(self.selector_frame))

        self.selector_labels = []
        self.selector_var_indices = {}  # label索引 -> var索引

        def on_selector_click(event):
            for i, label in enumerate(self.selector_labels):
                if label == event.widget:
                    self.var_selector.selection_clear(0, 'end')
                    self.var_selector.selection_set(i)
                    self.var_selector.activate(i)
                    self._on_var_selector_changed(None)
                    break

        def on_label_double_click(event):
            for i, label in enumerate(self.selector_labels):
                if label == event.widget:
                    self.var_selector.selection_clear(0, 'end')
                    self.var_selector.selection_set(i)
                    self._on_var_selector_double_click()
                    break

        self.selector_frame.bind('<Button-1>', on_selector_click)

        self.var_selector = tk.Listbox(selector_container, font=('Segoe UI', 10),
                                       bg=self.colors['bg_secondary'], fg=self.colors['text_primary'],
                                       selectbackground=self.colors['accent_blue'],
                                       selectforeground=self.colors['text_primary'],
                                       relief='flat', bd=0, height=3)
        self.var_selector.pack_forget()  # 隐藏但保留用于事件处理
        self.var_selector.bind('<<ListboxSelect>>', self._on_var_selector_changed)
        self.var_selector.bind('<Double-Button-1>', lambda e: self._on_var_selector_double_click())
        self.var_selector.bind('<Configure>', lambda e: self._update_selector_height())

        # _create_right_panel的剩余部分
        self.import_card = import_card
        self.import_preview_frame = tk.Frame(self.import_body, bg=self.colors['bg_card'])
        self.import_preview_frame.pack_forget()  # 没有导入任务时不占高度

        preview_scroll_y = tk.Scrollbar(self.import_preview_frame, orient='vertical')
        preview_scroll_y.pack(side='right', fill='y')

        self.preview_text = tk.Text(
            self.import_preview_frame, height=10,
            yscrollcommand=preview_scroll_y.set,
            state='disabled', font=('Consolas', 10), bg=self.colors['bg_secondary'],
            fg=self.colors['text_primary'], relief='flat', bd=0
        )
        self.preview_text.pack(side='left', fill='both', expand=True)
        preview_scroll_y.config(command=self.preview_text.yview)

        btn_frame = tk.Frame(self.import_body, bg=self.colors['bg_card'])
        btn_frame.pack(fill='x', padx=15, pady=(0, 12))

        self.import_btn = self._make_action_btn(btn_frame, "✓ 确认导入",
                                                self._execute_import,
                                                self.colors['accent_green'], wide=True)
        self.import_btn.pack(side='left', padx=3)
        self.import_btn.config(state='disabled')

        self._make_action_btn(btn_frame, "✕ 取消", self._cancel_import,
                              self.colors['text_muted']).pack(side='left', padx=3)

        self.keep_deps_only_var = tk.BooleanVar(value=False)
        self.keep_deps_only_check = tk.Checkbutton(
            btn_frame, text="仅补齐依赖（导入后删除该场景）",
            variable=self.keep_deps_only_var,
            command=self._on_keep_option_toggle,
            bg=self.colors['bg_card'], fg=self.colors['accent_green'],
            selectcolor=self.colors['bg_secondary'],
            activebackground=self.colors['bg_card'],
            activeforeground=self.colors['accent_green'],
            font=('Segoe UI', 9), bd=0, highlightthickness=0,
            cursor='hand1')
        self.keep_deps_only_check.pack(side='left', padx=(10, 3))
        self.keep_deps_only_check.config(state='disabled')

        self.delete_old_versions_var = tk.BooleanVar(value=False)
        self.delete_old_versions_check = tk.Checkbutton(
            btn_frame, text="导入后删除旧版本",
            variable=self.delete_old_versions_var,
            command=self._on_delete_old_toggle,
            bg=self.colors['bg_card'], fg=self.colors['accent_blue'],
            selectcolor=self.colors['bg_secondary'],
            activebackground=self.colors['bg_card'],
            activeforeground=self.colors['accent_blue'],
            font=('Segoe UI', 9), bd=0, highlightthickness=0,
            cursor='hand1')
        self.delete_old_versions_check.pack(side='left', padx=(8, 3))
        self.delete_old_versions_check.config(state='disabled')

        detail_card = self._make_card(right_container)
        detail_card.grid(row=1, column=0, sticky='nsew')

        tk.Label(detail_card, text="📄 Var 详情", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 12, 'bold'),
                 anchor='w').pack(anchor='w', padx=15, pady=(12, 5))

        self.detail_panel = DetailPanel(detail_card, thumb_size=200,
                                         on_batch_delete=self._delete_batch,
                                         on_view_batch=self._view_batch,
                                         on_open_var=self._navigate_to_var,
                                         on_open_folder=self._open_file_location,
                                         on_copy=self._copy_to_clipboard,
                                         on_rate=self._rate_selected_var,
                                         on_toggle_author=self._toggle_favorite_author)
        self.detail_panel.pack(fill='both', expand=True, padx=10, pady=(0, 10))

    def _toggle_import_panel(self):
        if self.import_body.winfo_ismapped():
            self.import_body.pack_forget()
            self.import_toggle_btn.config(text="展开 ▾")
        else:
            self.import_body.pack(fill='both', expand=True)
            self.import_toggle_btn.config(text="收起 ▴")

    def _update_selector_height(self):
        """根据项目数量动态调整列表高度，最大高度限制为150px"""
        if not self.current_import_result:
            return
        count = len(self.current_import_result.main_vars)
        line_height = 22
        max_height = 150
        # 限制最大高度，允许滚动
        content_height = min(count * line_height, max_height)
        self.selector_canvas.configure(height=content_height)
        self.selector_canvas.update_idletasks()
        self.selector_canvas.configure(scrollregion=self.selector_canvas.bbox('all'))

    def _on_label_clicked(self, idx):
        """标签点击事件"""
        if not self.current_import_result:
            return
        if idx < len(self.current_import_result.main_vars):
            self.current_import_result.selected_main_var = self.current_import_result.main_vars[idx]
            self.current_import_result.selected_main_var_path = self.current_import_result.main_var_paths[idx]
            self._update_preview_for_selected_var()
            self._refresh_import_option_states()

    def _on_label_double_clicked(self, idx):
        """标签双击事件"""
        if not self.current_import_result:
            return
        if idx < len(self.current_import_result.main_vars):
            self.current_import_result.selected_main_var = self.current_import_result.main_vars[idx]
            self.current_import_result.selected_main_var_path = self.current_import_result.main_var_paths[idx]
            self._show_import_detail()

    def _make_card(self, parent):
        card = tk.Frame(parent, bg=self.colors['bg_card'], relief='flat')
        return card

    def _make_action_btn(self, parent, text, command, color, wide=False):
        btn = tk.Label(parent, text=text, bg=color, fg=self.colors['text_primary'],
                       font=('Segoe UI', 10, 'bold' if wide else 'normal'),
                       padx=12 if wide else 10, pady=6, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self._lighten_color(color, 10)))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    def _lighten_color(self, hex_color: str, amount: int) -> str:
        try:
            hex_color = hex_color.lstrip('#')
            r = min(255, int(hex_color[0:2], 16) + amount)
            g = min(255, int(hex_color[2:4], 16) + amount)
            b = min(255, int(hex_color[4:6], 16) + amount)
            return f'#{r:02x}{g:02x}{b:02x}'
        except:
            return hex_color

    def _on_drop_enter(self):
        self.drop_frame.configure(bg=self.colors['drop_zone_active'])
        self.drop_label.configure(bg=self.colors['drop_zone_active'])

    def _on_drop_leave(self):
        self.drop_frame.configure(bg=self.colors['drop_zone'])
        self.drop_label.configure(bg=self.colors['drop_zone'])

    def _init_system(self):
        # 清理上次遗留的临时目录
        ZipExtractor.cleanup_all()

        addon_dir = self.config.get('addon_packages_dir', '')
        db_path = self.config.get('db_path', 'vargo.db')

        if not addon_dir or not os.path.isdir(addon_dir):
            self._open_config()
            return

        self._setup_database(db_path, addon_dir)

        if self.scanner.is_database_empty():
            self._scan_and_initialize()
        else:
            # 启动时对齐数据库与磁盘：清掉幽灵记录、补录未扫描的 var，
            # 避免删除/导入基于过期的依赖图做决定
            try:
                removed, added, errors = self.scanner.reconcile()
                if removed or added:
                    logger.info(f"库一致性检查: 清理幽灵记录 {len(removed)} 个, "
                                f"补录未扫描 var {len(added)} 个")
                if errors:
                    logger.warning(f"库一致性检查: {len(errors)} 个文件解析失败")
                if self.remover:
                    self.remover.invalidate()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"库一致性检查失败: {exc}")
            self._refresh_var_list()
            self._start_content_scan()

        self._update_title()

        if getattr(self, 'config_created', False):
            config_dir = os.path.dirname(self.config_path)
            db_full_path = db_path if os.path.isabs(db_path) else os.path.join(config_dir, db_path)
            info_msg = (f"配置文件和数据库文件位置:\n"
                       f"配置: {self.config_path}\n"
                       f"数据库: {db_full_path}\n\n"
                       f"可在设置中修改路径")
            messagebox.showinfo("文件位置", info_msg, parent=self.root)

    def _close_database(self):
        self.db = None
        self.scanner = None
        self.importer = None
        self.remover = None
        self.content_scanner = None

    def _setup_database(self, db_path: str, addon_dir: str):
        try:
            zip_password = self.config.get('zip_password', '')
            self.db = Database(db_path)
            self.scanner = Scanner(self.db, addon_dir)
            self.importer = Importer(self.db, addon_dir, zip_password)
            self.remover = Remover(self.db, addon_dir)
            self.content_scanner = ContentScanner(self.db, addon_dir)
        except Exception as e:
            messagebox.showerror("错误", f"数据库初始化失败: {e}", parent=self.root)

    # -------- 内容级深度检查（后台增量扫描） --------

    def _start_content_scan(self):
        if not self.content_scanner or self._content_scan_running or self.is_scanning:
            return
        self._content_scan_running = True

        def progress(done, total):
            self.root.after(0, lambda: self._on_content_scan_progress(done, total))

        def work():
            stats = {}
            try:
                stats = self.content_scanner.scan_pending(progress=progress)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"内容级深度检查失败: {exc}")
            self.root.after(0, lambda: self._on_content_scan_done(stats))

        threading.Thread(target=work, daemon=True).start()

    def _on_content_scan_progress(self, done: int, total: int):
        self.status_label.config(text=f"内容级深度检查 {done}/{total}...")

    def _on_content_scan_done(self, stats: dict):
        self._content_scan_running = False
        if self.remover:
            self.remover.invalidate()
        scanned = stats.get('scanned', 0) if isinstance(stats, dict) else 0
        if scanned:
            logger.info(f"内容级深度检查完成: 扫描 {scanned} 个 var，"
                        f"收集引用 {stats.get('refs', 0)} 条")
        current = self.status_label.cget('text')
        if current.startswith("内容级深度检查"):
            self.status_label.config(text="")

    def _create_progress_dialog(self):
        self.progress_window = Toplevel(self.root)
        self.progress_window.title("初始化")
        self.progress_window.geometry("450x220")
        self.progress_window.resizable(False, False)
        self.progress_window.transient(self.root)
        self.progress_window.grab_set()
        self.progress_window.configure(bg=self.colors['bg_card'])

        # 窗口居中
        self.progress_window.update_idletasks()
        pw, ph = self.root.winfo_width(), self.root.winfo_height()
        dw, dh = 450, 220
        px, py = self.root.winfo_x(), self.root.winfo_y()
        self.progress_window.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self.progress_window.columnconfigure(0, weight=1)
        self.progress_window.rowconfigure(2, weight=1)

        self.progress_title_label = tk.Label(self.progress_window, text="正在扫描 AddonPackages...",
                                             font=('Segoe UI', 14, 'bold'), bg=self.colors['bg_card'],
                                             fg=self.colors['text_primary'])
        self.progress_title_label.grid(row=0, column=0, padx=20, pady=(25, 15))

        progress_outline = tk.Frame(self.progress_window, bg=self.colors['bg_secondary'], relief='flat')
        progress_outline.grid(row=1, column=0, padx=30, pady=10)

        self.progress_canvas = tk.Canvas(progress_outline, width=390, height=25, bg=self.colors['bg_secondary'],
                                         highlightthickness=0, relief='flat')
        self.progress_canvas.pack(fill='both', expand=True)

        self.progress_bar_id = self.progress_canvas.create_rectangle(0, 0, 0, 25, fill=self.colors['accent_blue'], outline='')
        self.progress_text_id = self.progress_canvas.create_text(195, 12, text='0%', fill=self.colors['text_primary'],
                                                                  font=('Segoe UI', 10, 'bold'))

        self.progress_detail_label = tk.Label(self.progress_window, text="Preparing...",
                                               font=('Segoe UI', 10), bg=self.colors['bg_card'],
                                               fg=self.colors['text_secondary'])
        self.progress_detail_label.grid(row=2, column=0, padx=20, pady=(5, 10))

        btn_frame = tk.Frame(self.progress_window, bg=self.colors['bg_card'])
        btn_frame.grid(row=3, column=0, pady=(0, 20))

        cancel_btn = tk.Label(btn_frame, text="取消", bg=self.colors['accent_red'],
                               fg=self.colors['text_primary'], font=('Segoe UI', 10, 'bold'),
                               padx=20, pady=8, cursor='hand1')
        cancel_btn.bind('<Button-1>', lambda e: self._cancel_scan())
        cancel_btn.pack()

        self.progress_window.protocol("WM_DELETE_WINDOW", self._cancel_scan)

    def _update_scan_progress(self, progress: int, current: int, total: int, phase: str = "scanning"):
        if not hasattr(self, 'progress_window'):
            return

        width = 390 * progress // 100
        self.progress_canvas.coords(self.progress_bar_id, 0, 0, width, 25)
        self.progress_canvas.itemconfig(self.progress_text_id, text=f'{progress}%')

        if phase == "scanning":
            self.progress_detail_label.config(text=f"已扫描: {current} / {total} 个 Var")
        elif phase == "thumbs":
            self.progress_detail_label.config(text=f"正在生成缩略图: {current} / {total}")

    def _cancel_scan(self):
        self.scan_cancelled = True
        if hasattr(self, 'progress_window'):
            self.progress_window.destroy()

    def _scan_and_initialize(self):
        self.is_scanning = True
        self.scan_cancelled = False
        self._create_progress_dialog()

        def scan():
            phase = "scanning"

            def progress_callback(p, cur, tot):
                if self.scan_cancelled:
                    return False
                self.root.after(0, lambda: self._update_scan_progress(p, cur, tot, phase))
                return True

            success, total, errors = self.scanner.scan_all(progress_callback=progress_callback)

            if self.scan_cancelled:
                self.root.after(0, lambda: self._on_scan_cancelled())
                return

            phase = "thumbs"
            self.root.after(0, lambda: self.progress_title_label.config(text="正在生成缩略图..."))
            self.scanner.generate_thumbnails(progress_callback=progress_callback)

            if self.scan_cancelled:
                self.root.after(0, lambda: self._on_scan_cancelled())
                return

            self.root.after(0, lambda: self._on_scan_complete(success, total, errors))

        threading.Thread(target=scan, daemon=True).start()

    def _on_scan_cancelled(self):
        self.is_scanning = False
        if hasattr(self, 'progress_window'):
            self.progress_window.destroy()
        messagebox.showinfo("已取消", "扫描已被取消，数据库未更新。", parent=self.root)
        self.status_label.config(text="扫描已取消")

    def _on_scan_complete(self, success: int, total: int, errors: List[str]):
        self.is_scanning = False
        if hasattr(self, 'progress_window'):
            self.progress_window.destroy()

        if self.remover:
            self.remover.invalidate()
        self._start_content_scan()
        self.status_label.config(text=f"已加载 {success} / {total} 个 Var")
        self._refresh_var_list()

        if errors:
            error_msg = f"扫描完成，但有 {len(errors)} 个文件解析失败:\n" + "\n".join(errors[:5])
            if len(errors) > 5:
                error_msg += f"\n... 还有 {len(errors) - 5} 个"
            messagebox.showwarning("扫描警告", error_msg, parent=self.root)

    def _update_title(self):
        addon_dir = self.config.get('addon_packages_dir', '')
        if addon_dir:
            name = os.path.basename(addon_dir) or addon_dir
            self.subtitle_label.config(text="小V怡情，大V伤身doge")

    def on_config_changed(self, config: dict):
        self.config = config
        db_path = config.get('db_path', 'vargo.db')
        addon_dir = config.get('addon_packages_dir', '')
        self._setup_database(db_path, addon_dir)

        if self.scanner.is_database_empty():
            self._scan_and_initialize()
        else:
            self._refresh_var_list()

        self._update_title()
        self._start_content_scan()

    def _open_config(self):
        ConfigDialog(self.root, self.config_path, self.on_config_changed, self._reinit_and_scan)

    def _open_redundancy_cleanup(self):
        addon_dir = self.config.get('addon_packages_dir', '')
        if not self.db or not addon_dir:
            messagebox.showwarning("警告", "请先配置 AddonPackages 目录", parent=self.root)
            return
        analyzer = RedundancyAnalyzer(self.db, addon_dir)
        dialog = RedundancyCleanupDialog(self.root, analyzer, self.colors,
                                         on_done=self._after_redundancy_cleanup)
        dialog.show()

    def _after_redundancy_cleanup(self):
        if self.remover:
            self.remover.invalidate()
        self._refresh_var_list()

    def _show_help(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("使用说明 - vargo")
        dialog.geometry("650x550")
        dialog.resizable(True, True)
        dialog.minsize(500, 400)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=self.colors['bg_primary'])

        dialog.update_idletasks()
        pw, ph = self.root.winfo_width(), self.root.winfo_height()
        dw, dh = 650, 550
        px, py = self.root.winfo_x(), self.root.winfo_y()
        dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        header = tk.Frame(dialog, bg=self.colors['bg_primary'])
        header.pack(fill='x', padx=20, pady=(20, 10))
        tk.Label(header, text="vargo 使用说明", bg=self.colors['bg_primary'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 16, 'bold')).pack()

        canvas = tk.Canvas(dialog, bg=self.colors['bg_primary'],
                          highlightthickness=0, relief='flat')
        scrollbar = tk.Scrollbar(dialog, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True, padx=20)

        content = tk.Frame(canvas, bg=self.colors['bg_primary'])
        canvas.create_window((0, 0), window=content, anchor='nw')

        content.bind('<Configure>', lambda e: canvas.configure(
            scrollregion=canvas.bbox('all')))
        canvas.bind('<MouseWheel>', lambda e: canvas.yview_scroll(
            int(-1 * (e.delta / 120)), 'units'))

        sections = [
            ("概述",
             "vargo 是 VaM (Virt-A-Mate) 游戏的 AddonPackages 管理工具，"
             "用于扫描、导入、删除和管理 .var 文件，支持依赖追踪和批次关联。"),
            ("⚙ 首先：配置设置",
             "使用前请务必先点击左上角「⚙ 设置」完成配置！\n"
             "  • AddonPackages 目录：你的 VaM 游戏 var 包所在目录（必填）\n"
             "  • 数据库路径：首次使用自动生成（默认 vargo.db），无需手动配置\n"
             "  • 解压密码：用于解压加密 .zip 压缩包，可填多个（每行一个）\n"
             "  • 游戏路径：VaM.exe 路径，用于「启动游戏」按钮\n"
             "  • 资料库目录：其他 AddonPackages 目录，用于从中导入 var\n"
             "  • 源包目录：存放下载 .zip 的目录，用于「📦 源包」收藏/清理\n"
             "  • 基于AddonPackages初始化数据库：清空现有数据，重新扫描目录"),
            ("📥 导入 Var",
             "支持多种导入方式：\n"
             "  • 拖拽文件夹或 .var/.zip 文件到右侧导入区域\n"
             "  • 点击导入区域，选择文件或文件夹\n"
             "  • 点击「从资料库导入」按钮，从其他 AddonPackages 目录导入\n"
             "  • 拖拽加密 .zip 压缩包（会自动尝试设置里的密码，全部不匹配时会弹窗询问）\n\n"
             "导入时会分析所有依赖（dependency），并提示哪些依赖已存在、哪些需要新增。"
             "如果有多个主 var（场景），可以通过标签页切换选择要导入的项目。\n"
             "  • ★ 推荐导入：包内 var 能补齐库内缺失依赖时会标出\n"
             "  • 仅补齐依赖：导入后删除该场景，只保留仍被其他场景需要的依赖\n"
             "  • 已存在但缺依赖：重新导入只补依赖，不会覆盖已有场景\n"
             "  • 更新检测：同包新版本会标 🔄，可勾选「导入后删除旧版本」"),
            ("🔍 搜索与筛选",
             "  • 搜索框：支持按名称、创建者、包名关键字搜索\n"
             "  • 类型筛选：点击类型按钮（场景/服装/头发/变形/插件/贴图/资产/姿势/其他）过滤 var 列表\n"
             "  • 仅显示可游玩场景：隐藏环境/素材/工具类场景，只看剧情入口\n"
             "  • 两个功能可组合使用"),
            ("📦 Var 列表",
             "左侧显示所有已安装的 var，按场景优先 + 导入时间排序。"
             "每个 var 显示缩略图、名称、创建者、类型标签、文件大小和导入日期。\n"
             "  • 场景会细分显示：场景（可游玩）/ 环境 / 素材 / 工具 / 异常\n"
             "  • 单击选中 var，右侧显示详情\n"
             "  • 双击查看依赖关系\n"
             "  • 刷新按钮重新从数据库加载列表"),
            ("📄 Var 详情",
             "选中 var 后右侧详情面板显示：\n"
             "  • 缩略图预览（优先显示场景封面图）\n"
             "  • 名称、创建者、包名、文件大小、修改时间、导入时间\n"
             "  • 依赖列表（该 var 声明依赖的其他 var）\n"
             "  • 增量依赖（导入时实际新增的依赖）\n"
             "  • 资料包批次信息（可溯源删除整个批次）"),
            ("🗑 删除 Var",
             "选中 var 后点击「删除」按钮：\n"
             "  • 删除确认框顶部会显示预计释放的磁盘空间（主 Var + 将删除的独立依赖）\n"
             "    受保护依赖保留，不计入；确认按钮也会标明“释放 X”\n"
             "  • 确认框是按当前文件大小估算；删除完成后显示实际释放（成功删除的文件累计）\n"
             "  • 系统会递归分析所有传递依赖\n"
             "  • 被其他 var 依赖的 var 受级联保护，不会被删除\n"
             "  • 版本按 VaM 规则判断：声明 X.4 时装有 X.5/X.6 也算满足，不会误删\n"
             "  • 删除前会先模拟删除并复查，仍被需要的版本会自动保留\n"
             "  • 后台会做内容级深度检查（扫描场景/预设 JSON 里的 UID 引用），完成后保护更准确\n"
             "  • 不可删除的 var 会显示依赖者列表，可点击跳转查看\n"
             "  • 溯源删除：撤销某次资料包导入操作，批次内部依赖互不保护"),
            ("⭐ 收藏与评分",
             "在 Var 详情里给场景评分：\n"
             "  • ❤ 收藏：该场景所在压缩包建议保留，不会自动清理\n"
             "  • 👍 喜欢：保留，压缩包标记为待定\n"
             "  • 👎 不喜欢：没有收藏、且已装场景全部不喜欢时，压缩包建议可删\n"
             "  • 清除评分：回到未评级\n"
             "  • ❤ 喜欢作者：该作者所有已安装作品进入收藏清单，包含其作品的 zip 建议保留\n\n"
             "评分只作用于已安装场景；它不会直接删除任何东西，只影响「📦 源包」窗口的建议。"),
            ("📦 源包收藏与清理",
             "用于清理外部下载目录里的 .zip（不清理 AddonPackages）：\n"
             "  • 扫描每个压缩包，显示包内 var 数、已安装数、未导入数与体积\n"
             "  • 汇总包内已安装场景的评分和喜欢的作者，给出 收藏/待定/可删 建议\n"
             "  • 喜欢作者或收藏的包自动建议保留，不会被自动选中删除\n"
             "  • 可手动把某个包标为收藏、待定、可删，或恢复自动\n"
             "  • 手动指定的状态后面带 *；点「恢复自动」重新按评分计算\n"
             "  • 删除只删除选中的「可删」zip；有未导入 var 时会提示会丢失多少\n"
             "  • 包含喜欢作者的包要删除，必须由你手动选中并二次确认\n"
             "  • 🎬 预览包内场景：按需解压查看所有场景（含未导入），可直接在预览里标记源包\n"
             "    选中场景点「📥 导入当前场景」可连同依赖导入；导入后源包标为待定\n"
             "    加密包会使用设置里的密码；大包首次预览需要几分钟\n\n"
             "源包目录在「⚙ 设置 → 源包目录」中指定。"),
            ("🎬 场景可游玩度",
             "VaM 的 Saves/scene 里不全是可游玩场景。vargo 会读取场景 JSON 的 atom 组成：\n"
             "  • 场景：≥2 个 Person，或 1 个 Person + 明显道具/音频/UI（剧情入口）\n"
             "  • 环境：没有 Person，但有 CustomUnityAsset（房间/环境，可加载）\n"
             "  • 素材：只有 1 个 Person、几乎没有道具（角色/服装展示，常被其他场景引用）\n"
             "  • 工具：只有相机/UI 等系统 atom（插件/控制面板）\n"
             "  • 异常：没有场景 JSON，会自动归回服装/资产等类型\n\n"
             "首次启动会给旧库补分类（约 20–40 秒），之后只处理新导入的场景。"),
            ("🧹 清理旧版本",
             "点击「🧹 清理旧版本」先预览再执行：\n"
             "  • 安全模式：只删除没有任何保留 var 精确引用的旧版本\n"
             "  • 如果 A 依赖新版、B 依赖旧版，旧版本会保留（VaM 会优先匹配被点名的版本）\n"
             "  • 深度清理：额外删除没有任何已安装场景/预设可达的非场景包；"
             "VaM 允许手动使用服装/插件，删除后只能重新下载\n"
             "  • 执行后列出删除/保留的包与依赖"),
            ("📋 类型分类",
             "场景 (scene) —— 包含 Saves/scene/*.json；列表里再细分 场景/环境/素材/工具\n"
             "服装 (clothing) —— 服装配件\n"
             "头发 (hair) —— 发型配件\n"
             "变形 (morph) —— 变形数据\n"
             "插件 (plugin) —— 插件/脚本\n"
             "贴图 (texture) —— 贴图/皮肤/化妆\n"
             "资产 (asset) —— 资产/道具/环境\n"
             "姿势 (pose) —— 姿势预设\n"
             "其他 (unknown) —— 无法自动分类"),
        ]

        for title, body in sections:
            section_frame = tk.Frame(content, bg=self.colors['bg_primary'])
            section_frame.pack(fill='x', pady=(0, 12))

            tk.Label(section_frame, text=title, bg=self.colors['bg_primary'],
                     fg=self.colors['accent_blue'], font=('Segoe UI', 11, 'bold'),
                     anchor='w', justify='left').pack(anchor='w')

            body_label = tk.Label(section_frame, text=body, bg=self.colors['bg_primary'],
                                 fg=self.colors['text_secondary'], font=('Segoe UI', 10),
                                 anchor='w', justify='left', wraplength=580)
            body_label.pack(anchor='w', padx=(0, 10), pady=(2, 0))

        btn_frame = tk.Frame(dialog, bg=self.colors['bg_primary'])
        btn_frame.pack(pady=(10, 20))
        close_btn = tk.Label(btn_frame, text="关闭", bg=self.colors['accent_blue'],
                            fg=self.colors['text_primary'], font=('Segoe UI', 10, 'bold'),
                            padx=20, pady=8, cursor='hand1')
        close_btn.bind('<Button-1>', lambda e: dialog.destroy())
        close_btn.bind('<Enter>', lambda e: close_btn.configure(bg=self._lighten_color(self.colors['accent_blue'], 20)))
        close_btn.bind('<Leave>', lambda e: close_btn.configure(bg=self.colors['accent_blue']))
        close_btn.pack()

    def _open_library_import(self):
        library_dirs = self.config.get('library_dirs', [])
        if not library_dirs or not any(os.path.isdir(d) for d in library_dirs):
            messagebox.showwarning("提示",
                "请先在设置中配置资料库目录（其他 AddonPackages 目录）",
                parent=self.root)
            return
        if not self.db or not self.importer:
            messagebox.showwarning("警告", "请先在设置中配置 AddonPackages 目录", parent=self.root)
            return
        show_library_dialog(
            self.root, self.db, self.importer, self.config,
            on_complete=self._refresh_var_list
        )

    def _open_addon_dir(self):
        addon_dir = self.config.get('addon_packages_dir', '')
        if addon_dir and os.path.isdir(addon_dir):
            os.startfile(addon_dir)
        else:
            messagebox.showwarning("警告", "请先在设置中配置 AddonPackages 目录", parent=self.root)

    def _launch_game(self):
        game_exe = self.config.get('game_exe', '')
        if not game_exe:
            messagebox.showwarning("警告", "请先在设置中配置游戏路径", parent=self.root)
            return
        if not os.path.exists(game_exe):
            messagebox.showerror("错误", f"游戏路径不存在:\n{game_exe}", parent=self.root)
            return
        logger.info(f"启动游戏: {game_exe}")
        os.startfile(game_exe)

    def _reinit_and_scan(self, config: dict = None):
        if config:
            self.config = config

        addon_dir = self.config.get('addon_packages_dir', '')
        db_path = self.config.get('db_path', 'vargo.db')

        # 清空数据库所有数据（比删除文件更可靠，避免Windows文件锁问题）
        if self.db:
            self.db.clear_all()
        else:
            self._setup_database(db_path, addon_dir)

        self.is_scanning = True
        self.scan_cancelled = False
        self._create_progress_dialog()

        def scan():
            phase = "scanning"

            def progress_callback(p, cur, tot):
                if self.scan_cancelled:
                    return False
                self.root.after(0, lambda: self._update_scan_progress(p, cur, tot, phase))
                return True

            success, total, errors = self.scanner.scan_all(progress_callback=progress_callback)

            if self.scan_cancelled:
                self.root.after(0, lambda: self._on_scan_cancelled())
                return

            phase = "thumbs"
            self.root.after(0, lambda: self.progress_title_label.config(text="正在生成缩略图..."))
            self.scanner.generate_thumbnails(progress_callback=progress_callback)

            if self.scan_cancelled:
                self.root.after(0, lambda: self._on_scan_cancelled())
                return

            self.root.after(0, lambda: self._on_scan_complete(success, total, errors))

        threading.Thread(target=scan, daemon=True).start()

    def _on_drop(self, event):
        if HAS_DND:
            self._on_drop_enter()
            data = event.data
            if isinstance(data, str):
                paths = self.root.tk.splitlist(data)
                if paths:
                    path = paths[0]
                    logger.debug(f"拖拽路径: {path}")
                    if path.endswith('.zip') and os.path.isfile(path):
                        self._import_zip(path)
                    elif os.path.isdir(path):
                        self._analyze_import(path)
                    elif path.endswith('.var') and os.path.isfile(path):
                        self._analyze_single_var(path)

    def _on_drop_click(self, event):
        if not getattr(self, 'drop_enabled', True):
            return
        path = filedialog.askopenfilename(
            title="选择要导入的文件或文件夹",
            filetypes=[("Var/Zip Files", "*.var;*.zip"), ("Var Files", "*.var"), ("Zip Files", "*.zip"), ("All Files", "*.*")]
        )
        if path:
            logger.debug(f"选择路径: {path}")
            if path.endswith('.zip') and os.path.isfile(path):
                self._import_zip(path)
            elif os.path.isdir(path):
                self._analyze_import(path)
            elif path.endswith('.var'):
                self._analyze_single_var(path)

    def _reset_import_recommendation(self):
        self._import_missing_fills = {}
        self._import_updates = {}
        try:
            self.import_recommend_label.pack_forget()
        except Exception:
            pass
        try:
            self.keep_deps_only_var.set(False)
            self.keep_deps_only_check.config(state='disabled')
            self.delete_old_versions_var.set(False)
            self.delete_old_versions_check.config(state='disabled')
        except Exception:
            pass

    def _import_zip(self, zip_path: str):
        """导入ZIP压缩包"""
        if not self.importer:
            messagebox.showwarning("警告", "请先在设置中配置 AddonPackages 目录", parent=self.root)
            return

        self._reset_import_recommendation()
        logger.info(f"准备解压ZIP: {zip_path}")

        # 禁用拖放区域防止重复点击
        self.drop_enabled = False
        self.drop_frame.configure(bg='#404040')
        self.drop_label.configure(fg='#808080')
        self._show_extract_progress(True, "正在检查压缩包...")

        threading.Thread(target=self._zip_worker, args=(zip_path, None, None), daemon=True).start()

    # -------- ZIP 解压流程（支持密码轮换 / 重试） --------

    def _zip_password_candidates(self) -> List[str]:
        """按顺序返回配置中的解压密码（新密码在前，去重）。"""
        candidates: List[str] = []
        values = [self.config.get('zip_password', '')]
        values += list(self.config.get('zip_passwords') or [])
        for value in values:
            if isinstance(value, str) and value and value not in candidates:
                candidates.append(value)
        return candidates

    def _save_config_file(self):
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
        except Exception as exc:
            logger.warning(f"保存配置失败: {exc}")

    def _remember_zip_password(self, password: str):
        """记住新密码：写到密码列表最前面，下次自动尝试。"""
        passwords = [p for p in (self.config.get('zip_passwords') or []) if p != password]
        passwords.insert(0, password)
        self.config['zip_passwords'] = passwords
        self.config['zip_password'] = password
        self._save_config_file()
        logger.info("已记住新的解压密码")

    def _zip_worker(self, zip_path: str, password: Optional[str], probe):
        """后台线程：探测 → 匹配密码 → 流式解压。"""
        extractor = ZipExtractor()
        try:
            if probe is None:
                probe = extractor.probe(zip_path)

            password_bytes = b''
            if probe.encrypted:
                if password:
                    password_bytes = extractor.resolve_password(zip_path, password, probe)
                    if password_bytes is None:
                        self.root.after(0, lambda: self._prompt_zip_password(
                            zip_path, probe, f'密码「{password}」不正确'))
                        return
                else:
                    found = extractor.find_password(zip_path, self._zip_password_candidates(), probe)
                    if not found:
                        self.root.after(0, lambda: self._prompt_zip_password(
                            zip_path, probe, '配置中的密码都不匹配，请输入新的解压密码'))
                        return
                    password, password_bytes = found

            self.root.after(0, lambda: self._show_extract_progress(True, "正在解压ZIP..."))
            temp_dir = extractor.extract_or_raise(
                zip_path, password, progress=self._on_zip_progress,
                probe=probe, password_bytes=password_bytes)

        except ZipError as exc:
            logger.error(f"ZIP解压失败[{exc.code}]: {exc.message}")
            msg = exc.message
            self.root.after(0, lambda: self._on_zip_failed(msg))
            return
        except Exception as exc:
            logger.exception("ZIP解压异常")
            msg = str(exc)
            self.root.after(0, lambda: self._on_zip_failed(msg))
            return

        logger.info(f"ZIP解压成功: {temp_dir}")
        self.root.after(0, lambda: self._on_zip_extracted(zip_path, temp_dir))

    def _prompt_zip_password(self, zip_path: str, probe, message: str):
        """主线程：弹出密码输入框，输入后重试。"""
        self._show_extract_progress(False)
        self.status_label.config(text="等待输入解压密码...")

        initial = (self._zip_password_candidates() or [''])[0]
        dialog = ZipPasswordDialog(self.root, os.path.basename(zip_path), self.colors,
                                   message=message, initial=initial)
        result = dialog.show()
        if not result:
            self.status_label.config(text="")
            self._reset_drop_zone()
            return

        password, remember = result
        if remember:
            self._remember_zip_password(password)

        self.status_label.config(text="")
        self._show_extract_progress(True, "正在解压ZIP...")
        threading.Thread(target=self._zip_worker, args=(zip_path, password, probe), daemon=True).start()

    def _on_zip_progress(self, done: int, total: int, current: str):
        percent = int(done * 100 / total) if total else 0
        text = f"正在解压... {percent}%  ({done / 1048576:.0f}/{total / 1048576:.0f} MB)"
        self.root.after(0, lambda: self._show_extract_progress(True, text))

    def _reset_drop_zone(self):
        self._show_extract_progress(False)
        self.drop_enabled = True
        self.drop_frame.configure(bg=self.colors['drop_zone'])
        self.drop_label.configure(fg=self.colors['text_secondary'])

    def _show_extract_progress(self, show: bool, message: str = ""):
        """在拖放区域显示/隐藏解压进度"""
        if show:
            self.drop_label.config(text=message, fg=self.colors['accent_blue'])
        else:
            self.drop_label.config(
                text="拖拽文件夹或 .var 文件到此处\n或点击选择文件/文件夹",
                fg=self.colors['text_secondary']
            )

    def _on_zip_extracted(self, zip_path: str, temp_dir: str):
        """ZIP解压成功后，分析并导入内容"""
        self._show_extract_progress(False)
        self.status_label.config(text="解压完成，正在分析...")
        self.current_import_dir = temp_dir

        def analyze():
            result = self.importer.analyze_import(temp_dir)
            result.source_name = os.path.basename(zip_path)
            result.source_type = 'zip'
            result._temp_dir = temp_dir
            result._zip_path = zip_path
            self.root.after(0, lambda: self._show_import_preview(result))

        threading.Thread(target=analyze, daemon=True).start()

    def _on_zip_failed(self, error: str):
        self.status_label.config(text="")
        self._reset_drop_zone()
        messagebox.showerror("解压失败", f"无法解压ZIP文件:\n{error}", parent=self.root)

    def _analyze_import(self, import_dir: str):
        if not self.importer:
            messagebox.showwarning("警告", "请先在设置中配置 AddonPackages 目录", parent=self.root)
            return

        self._reset_import_recommendation()
        self.status_label.config(text="正在分析...")
        self.current_import_dir = import_dir

        def analyze():
            result = self.importer.analyze_import(import_dir)
            result.source_name = os.path.basename(import_dir)
            result.source_type = 'folder'
            self.root.after(0, lambda: self._show_import_preview(result))

        threading.Thread(target=analyze, daemon=True).start()

    def _analyze_single_var(self, var_path: str):
        if not self.importer:
            messagebox.showwarning("警告", "请先在设置中配置 AddonPackages 目录", parent=self.root)
            return

        self._reset_import_recommendation()
        self.status_label.config(text="正在分析...")
        self.current_import_dir = var_path

        def analyze():
            result = self.importer.analyze_single_var(var_path)
            result.source_name = os.path.basename(var_path)
            result.source_type = 'var'
            self.root.after(0, lambda: self._show_import_preview(result))

        threading.Thread(target=analyze, daemon=True).start()

    def _show_import_preview(self, result: ImportResult):
        self.status_label.config(text="")

        if not result.success:
            messagebox.showerror("分析失败", result.error_message, parent=self.root)
            return

        self.current_import_result = result
        self.import_preview_frame.pack(fill='x', padx=15, pady=(0, 10))
        self.import_btn.config(state='normal')

        # 找出本包能补齐的"库内缺失依赖"
        try:
            self._import_missing_fills = self.importer.find_missing_fills(result) if self.importer else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"缺失依赖推荐分析失败: {exc}")
            self._import_missing_fills = {}

        # 检测本包是不是已有场景的新版本
        try:
            self._import_updates = self.importer.find_update_targets(result) if self.importer else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"更新检测失败: {exc}")
            self._import_updates = {}

        if self._import_missing_fills:
            self.status_label.config(
                text=f"★ 本包可补齐 {len(self._import_missing_fills)} 个缺失依赖，推荐导入")
            self.import_recommend_label.config(
                text=f"★ 推荐导入：本包包含 {len(self._import_missing_fills)} 个"
                     f"库内缺失依赖；导入只补依赖，不覆盖已有场景")
            self.import_recommend_label.pack(fill='x', padx=15, pady=(6, 0),
                                             before=self.drop_frame)
        elif self._import_updates:
            self.status_label.config(
                text=f"🔄 检测到 {len(self._import_updates)} 个场景更新，导入后可删除旧版本")
            self.import_recommend_label.pack_forget()
        else:
            self.status_label.config(text="")
            self.import_recommend_label.pack_forget()

        # 无论只有一个还是多个主var，都显示选中var的详情（第一个）
        self.root.after(100, self._show_import_detail)
        for label in self.selector_labels:
            label.destroy()
        self.selector_labels.clear()
        self.selector_var_indices.clear()

        # 创建新的彩色标签
        for idx, var in enumerate(result.main_vars):
            is_exists = self._main_var_exists(var)
            missing_deps = []
            if is_exists and self.remover:
                try:
                    missing_deps = self.remover.missing_dependencies(var.name)
                except Exception:
                    missing_deps = []
            project_label = f"[{var.project_name}] " if var.project_name else ""

            frame = tk.Frame(self.selector_frame, bg=self.colors['bg_secondary'])
            frame.pack(fill='x', pady=0)

            # 收集所有子控件用于悬停效果
            children = []

            # 项目名标签（如果存在）
            if project_label:
                proj_lbl = tk.Label(frame, text=project_label, bg=self.colors['bg_secondary'],
                                    fg=self.colors['accent_orange'], font=('Segoe UI', 10))
                proj_lbl.pack(side='left')
                children.append(proj_lbl)
                proj_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            # 主var名标签
            var_lbl = tk.Label(frame, text=f"{var.name}", bg=self.colors['bg_secondary'],
                               fg=self.colors['text_primary'], font=('Segoe UI', 10))
            var_lbl.pack(side='left')
            children.append(var_lbl)
            var_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            # 创建者标签
            creator_lbl = tk.Label(frame, text=f" ({var.creator})", bg=self.colors['bg_secondary'],
                                  fg=self.colors['text_secondary'], font=('Segoe UI', 10))
            creator_lbl.pack(side='left')
            children.append(creator_lbl)
            creator_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            scene_kind = getattr(var, 'scene_kind', '')
            if scene_kind and scene_kind != 'playable':
                kind_text = VarCanvas.SCENE_KIND_LABELS.get(scene_kind, scene_kind)
                kind_lbl = tk.Label(frame, text=f" [{kind_text}]", bg=self.colors['bg_secondary'],
                                    fg=VarCanvas.SCENE_KIND_COLORS.get(
                                        scene_kind, self.colors['text_muted']),
                                    font=('Segoe UI', 9, 'bold'))
                kind_lbl.pack(side='left')
                children.append(kind_lbl)
                kind_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            fill = self._main_recommendation(var)
            if fill and not is_exists:
                dependers = sorted({d for d, _ in fill})
                rec_text = f" ★ 推荐（补齐 {len(fill)} 个缺失依赖"
                if dependers:
                    rec_text += f"，{dependers[0]} 等需要"
                rec_text += "）"
                rec_lbl = tk.Label(frame, text=rec_text, bg=self.colors['bg_secondary'],
                                   fg=self.colors['accent_green'],
                                   font=('Segoe UI', 9, 'bold'))
                rec_lbl.pack(side='left')
                children.append(rec_lbl)
                rec_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            # 更新标记（蓝）
            updates = self._import_updates.get(var.name)
            if updates:
                upd_text = f" 🔄更新（旧版 {', '.join(updates[:2])}"
                if len(updates) > 2:
                    upd_text += f" 等 {len(updates)} 个"
                upd_text += "）"
                upd_lbl = tk.Label(frame, text=upd_text, bg=self.colors['bg_secondary'],
                                   fg=self.colors['accent_blue'],
                                   font=('Segoe UI', 9, 'bold'))
                upd_lbl.pack(side='left')
                children.append(upd_lbl)
                upd_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            # EXISTS标签（红色）／已存在但缺依赖（橙色）
            if is_exists:
                if missing_deps:
                    exists_text = f" [已存在·缺{len(missing_deps)}依赖]"
                    exists_color = self.colors['accent_orange']
                else:
                    exists_text = " [已存在]"
                    exists_color = self.colors['accent_red']
                exists_lbl = tk.Label(frame, text=exists_text, bg=self.colors['bg_secondary'],
                                     fg=exists_color, font=('Segoe UI', 10, 'bold'))
                exists_lbl.pack(side='left')
                children.append(exists_lbl)
                exists_lbl.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

                # 删除按钮
                def make_delete_handler(v=var, p=result.main_var_paths[idx]):
                    return lambda e: self._on_delete_import_var(v, p)
                del_btn = tk.Label(frame, text="删除", bg=self.colors['bg_secondary'],
                                   fg=self.colors['accent_red'], font=('Segoe UI', 9), cursor='hand1')
                del_btn.pack(side='right', padx=(5, 10))
                children.append(del_btn)
                del_btn.bind('<Button-1>', make_delete_handler())

            # 悬停效果 - 整行动态高亮
            def on_enter(e, f=frame, c=children):
                f.configure(bg=self.colors['bg_card_hover'])
                for child in c:
                    child.configure(bg=self.colors['bg_card_hover'])
            def on_leave(e, f=frame, c=children):
                f.configure(bg=self.colors['bg_secondary'])
                for child in c:
                    child.configure(bg=self.colors['bg_secondary'])

            frame.bind('<Enter>', on_enter)
            frame.bind('<Leave>', on_leave)
            frame.bind('<Button-1>', lambda e, i=idx: self._on_label_clicked(i))
            frame.bind('<Double-Button-1>', lambda e, i=idx: self._on_label_double_clicked(i))

            self.selector_labels.append(frame)
            self.selector_var_indices[id(frame)] = idx

        self._update_selector_height()

        if len(result.main_vars) > 1:
            self.var_selector_frame.pack(fill='x', padx=15, pady=(0, 10))
        else:
            self.var_selector_frame.pack_forget()

        self._update_preview_for_selected_var()
        self._refresh_import_option_states()

    def _main_var_exists(self, var) -> bool:
        """以磁盘文件为准判断主 var 是否已安装。"""
        if not self.db or not var:
            return False
        record = self.db.get_var(var.name)
        return bool(record and record.file_path and os.path.exists(record.file_path))

    def _main_recommendation(self, var):
        """某个主 var 导入后会连带补齐的缺失依赖。"""
        fills = self._import_missing_fills
        if not fills:
            return []
        # 单主 var 时，包内所有补齐项都属于它（含传递依赖）
        if len(self.current_import_result.main_vars) == 1:
            pairs = []
            for candidate_pairs in fills.values():
                pairs.extend(candidate_pairs)
            return pairs
        pairs = list(fills.get(var.name, []))
        if var.dependencies:
            for candidate, candidate_pairs in fills.items():
                if candidate == var.name:
                    continue
                if any(versioning.dep_satisfied_by(dep, candidate)
                       for dep in var.dependencies):
                    pairs.extend(candidate_pairs)
        return pairs

    def _on_keep_option_toggle(self):
        if self.keep_deps_only_var.get():
            self.delete_old_versions_var.set(False)
            self.delete_old_versions_check.config(state='disabled')
        self._update_delete_old_check()

    def _on_delete_old_toggle(self):
        if self.delete_old_versions_var.get():
            self.keep_deps_only_var.set(False)
        self._update_keep_deps_check()

    def _refresh_import_option_states(self):
        self._update_delete_old_check()
        self._update_keep_deps_check()

    def _update_delete_old_check(self):
        """检测到更新时默认勾选"导入后删除旧版本"。"""
        if not hasattr(self, 'delete_old_versions_check') or not self.current_import_result:
            return
        main = self.current_import_result.selected_main_var
        if not main:
            return
        updates = self._import_updates.get(main.name, [])
        if self.keep_deps_only_var.get():
            self.delete_old_versions_var.set(False)
            self.delete_old_versions_check.config(
                state='disabled', text="导入后删除旧版本")
            return
        exists = self._main_var_exists(main)
        enabled = bool(updates) and not exists
        self.delete_old_versions_check.config(state='normal' if enabled else 'disabled')
        text = (f"导入后删除旧版本（{len(updates)} 个）"
                if updates else "导入后删除旧版本")
        self.delete_old_versions_check.config(text=text)
        self.delete_old_versions_var.set(enabled)

    def _update_keep_deps_check(self):
        """只要"本包能补齐库内缺失依赖"且当前场景尚未安装，就允许仅补齐依赖。"""
        if not hasattr(self, 'keep_deps_only_check') or not self.current_import_result:
            return
        main = self.current_import_result.selected_main_var
        if not main:
            return
        package_fills = bool(self._import_missing_fills)
        exists = self._main_var_exists(main)
        delete_mode = bool(getattr(self, 'delete_old_versions_var', None)
                           and self.delete_old_versions_var.get())
        enabled = package_fills and not exists and not delete_mode
        self.keep_deps_only_check.config(state='normal' if enabled else 'disabled')
        if delete_mode:
            text = "仅补齐依赖（已选择删除旧版本模式）"
        elif exists and package_fills:
            text = "仅补齐依赖（场景已存在，不能自动删除）"
        elif not package_fills:
            text = "仅补齐依赖（本包不含缺失依赖）"
        else:
            text = "仅补齐依赖（导入后删除该场景）"
        self.keep_deps_only_check.config(text=text)
        if not enabled:
            self.keep_deps_only_var.set(False)

    def _on_var_selector_changed(self, event):
        if not self.current_import_result:
            return

        selection = self.var_selector.curselection()
        if selection:
            idx = selection[0]
            if idx < len(self.current_import_result.main_vars):
                self.current_import_result.selected_main_var = self.current_import_result.main_vars[idx]
                self.current_import_result.selected_main_var_path = self.current_import_result.main_var_paths[idx]
                self._update_preview_for_selected_var()
                self._refresh_import_option_states()

    def _on_var_selector_double_click(self):
        """双击主Var列表项，显示详情"""
        if not self.current_import_result:
            return

        selection = self.var_selector.curselection()
        if selection:
            idx = selection[0]
            if idx < len(self.current_import_result.main_vars):
                self.current_import_result.selected_main_var = self.current_import_result.main_vars[idx]
                self.current_import_result.selected_main_var_path = self.current_import_result.main_var_paths[idx]
                self._show_import_detail()
                self._refresh_import_option_states()

    def _update_preview_for_selected_var(self):
        if not self.current_import_result:
            return

        result = self.current_import_result
        main_var = result.selected_main_var

        main_exists = self._main_var_exists(main_var)
        main_missing = []
        if main_exists and self.remover:
            try:
                main_missing = self.remover.missing_dependencies(main_var.name)
            except Exception:
                main_missing = []
        main_fill = self._main_recommendation(main_var) if main_exists else []

        preview_lines = []
        fills = getattr(self, '_import_missing_fills', {})
        if fills:
            preview_lines.append(f"★ 推荐导入：本包可补齐 {len(fills)} 个库内缺失依赖")
            for candidate, pairs in list(fills.items())[:10]:
                dependers = sorted({depender for depender, _ in pairs})
                more = f" 等 {len(dependers)} 个" if len(dependers) > 3 else ''
                preview_lines.append(
                    f"  ★ {candidate}  ← 被 {', '.join(dependers[:3])}{more} 需要")
            if len(fills) > 10:
                preview_lines.append(f"  ... 共 {len(fills)} 个")
            preview_lines.append("")

        # 来源文件名
        if result.source_name:
            preview_lines.append(f"Source: {result.source_name}")
        main_vt = result.var_types.get(main_var.name)
        type_label_str = f"[{main_vt.value}]" if main_vt else ""
        main_kind = getattr(main_var, 'scene_kind', '')
        if main_kind and main_kind != 'playable':
            type_label_str += f"[{VarCanvas.SCENE_KIND_LABELS.get(main_kind, main_kind)}]"
        preview_lines.append(f"Main Var: {type_label_str} {main_var.name}")
        if main_exists:
            if main_missing:
                preview_lines.append(
                    f"⚠️ 主Var已存在，但缺 {len(main_missing)} 个依赖；"
                    f"本次导入会补齐依赖（不会覆盖已有场景）")
                if main_fill:
                    preview_lines.append("   本包含其中可补齐的依赖，可以直接点「补齐依赖」")
                else:
                    preview_lines.append("   本包不包含这些缺失依赖，导入无法补齐")
            else:
                preview_lines.append("⚠️ 主Var已存在，将只导入新依赖")

        updates = self._import_updates.get(main_var.name, [])
        if updates:
            preview_lines.append(
                f"🔄 检测到更新：已有 {', '.join(updates)} → 本次 {main_var.name}")
        preview_lines.append(f"Creator: {main_var.creator}")
        preview_lines.append(f"Package: {main_var.package_name}")
        preview_lines.append("")

        var_deps = []
        for dep in result.all_dependencies:
            for main_v in result.main_vars:
                if dep.name in main_v.dependencies:
                    var_deps.append((dep, main_v.name))
                    break

        preview_lines.append(f"All Dependencies ({len(result.all_dependencies)}):")
        for dep in result.all_dependencies:
            vt = result.var_types.get(dep.name)
            type_tag = f"[{vt.value}]" if vt else ""
            marker = "★ " if dep.name in fills else ""
            preview_lines.append(f"  {marker}{type_tag} {dep.name}")

        if result.existing_deps:
            preview_lines.append("")
            preview_lines.append(f"Already Exists ({len(result.existing_deps)} - will skip):")
            for dep in result.existing_deps:
                preview_lines.append(f"  - {dep}")

        if result.incremental_deps:
            preview_lines.append("")
            preview_lines.append(f"New Dependencies ({len(result.incremental_deps)}):")
            for dep in result.incremental_deps:
                vt = result.var_types.get(dep.name)
                type_tag = f"[{vt.value}]" if vt else ""
                preview_lines.append(f"  + {type_tag} {dep.name}")

        self.preview_text.config(state='normal')
        self.preview_text.delete('1.0', 'end')
        for line in preview_lines:
            if '★' in line:
                self.preview_text.insert('end', line + '\n', 'recommend')
            elif '🔄' in line:
                self.preview_text.insert('end', line + '\n', 'update')
            elif '⚠️' in line:
                self.preview_text.insert('end', line + '\n', 'warning')
            else:
                self.preview_text.insert('end', line + '\n')
        self.preview_text.tag_config('warning', foreground=self.colors['accent_orange'])
        self.preview_text.tag_config('recommend', foreground=self.colors['accent_green'])
        self.preview_text.tag_config('update', foreground=self.colors['accent_blue'])
        self.preview_text.config(state='disabled')

        try:
            self.import_btn.config(
                text="✓ 补齐依赖"
                if (main_exists and main_missing and main_fill) else "✓ 确认导入")
        except Exception:
            pass

    def _show_import_detail(self):
        if not self.current_import_result:
            return

        result = self.current_import_result
        main_var = result.selected_main_var

        var_info = {
            'name': main_var.name,
            'creator': main_var.creator,
            'package_name': main_var.package_name,
            'var_type': result.var_types.get(main_var.name),
            'dependencies': [{'name': d.name, 'exists': True, 'resolved': d.name}
                             for d in result.all_dependencies],
            'file_size': getattr(main_var, 'file_size', 0) or 0,
            'modified_at': getattr(main_var, 'modified_at', None)
        }

        import_record = {
            'timestamp': '(预览-尚未导入)',
            'incremental_deps': [d.name for d in result.incremental_deps]
        }

        var_file_path = result.selected_main_var_path

        self.detail_panel.show(var_info, import_record, var_file_path=var_file_path,
                               dependency_details=var_info['dependencies'])

        # 确保窗口足够高以显示详情图片
        self.root.update_idletasks()
        # 计算详情面板需要的最小高度（缩略图200px + 信息区 + padding）
        detail_min_height = 280
        # 计算当前右侧容器可用高度
        right_container = self.root.nametowidget(self.root.winfo_children()[1])
        avail_h = right_container.winfo_height()
        # 获取导入区域高度
        import_h = 0
        for child in right_container.winfo_children():
            if isinstance(child, tk.Frame) and hasattr(child, 'winfo_ismapped') and child.winfo_ismapped():
                import_h = child.winfo_height()
                break
        # 所需窗口高度 = header(60) + max(导入区, 详情区) + padding
        needed_h = 60 + max(import_h, detail_min_height) + 50
        geom = self.root.geometry()
        # geometry可能是 "WxH+X+Y" 格式
        geom_parts = geom.split('+')
        wh = geom_parts[0].split('x')
        w = int(wh[0])
        h = int(wh[1])
        if h < needed_h:
            self.root.geometry(f"{w}x{needed_h}")

    def _format_file_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"

    def _execute_import(self):
        if not self.current_import_result:
            return

        result = self.current_import_result
        import_dir = self.current_import_dir
        temp_dir = getattr(result, '_temp_dir', None)
        keep_deps_only = bool(getattr(self, 'keep_deps_only_var', None)
                              and self.keep_deps_only_var.get())
        delete_old = bool(getattr(self, 'delete_old_versions_var', None)
                          and self.delete_old_versions_var.get())
        main_name = result.selected_main_var.name if result.selected_main_var else ''
        old_versions = list(self._import_updates.get(main_name, [])) if delete_old else []

        if keep_deps_only:
            if not messagebox.askyesno(
                    "仅补齐依赖",
                    f"导入完成后将自动删除场景：\n{main_name}\n\n"
                    f"仍被其他场景需要的依赖会保留，只被该场景使用的依赖会一起清理。\n\n继续？",
                    parent=self.root):
                return

        if delete_old and old_versions:
            shown = '\n'.join(f"  · {name}" for name in old_versions[:8])
            more = f"\n  ... 共 {len(old_versions)} 个" if len(old_versions) > 8 else ''
            old_bytes = 0
            for old_name in old_versions:
                record = self.db.get_var(old_name) if self.db else None
                if record and record.file_path and os.path.exists(record.file_path):
                    try:
                        old_bytes += os.path.getsize(record.file_path)
                    except OSError:
                        pass
            if not messagebox.askyesno(
                    "删除旧版本",
                    f"导入完成后将删除旧版本：\n{shown}{more}\n\n"
                    f"旧版本文件约 {self._format_file_size(old_bytes)}（依赖清理另计）。\n"
                    f"仍被其他内容需要的依赖会保留，只被旧版本使用的依赖会一起清理。\n\n继续？",
                    parent=self.root):
                return

        logger.info(f"导入: 主var={result.selected_main_var.name}, 已存在={result.main_var_exists}, 目录={import_dir}")

        self.import_btn.config(state='disabled')
        if keep_deps_only:
            self.status_label.config(text="导入中（完成后删除场景）...")
        elif delete_old and old_versions:
            self.status_label.config(text="导入中（完成后删除旧版本）...")
        else:
            self.status_label.config(text="Importing...")

        def do_import():
            source_label = getattr(result, '_zip_path', None) or import_dir
            extra_names = list(getattr(self, '_import_missing_fills', {}).keys())
            success, msg = self.importer.execute_import(
                import_dir, result, source_label=source_label,
                extra_dep_names=extra_names)

            def finish():
                if success and keep_deps_only:
                    self._on_import_complete(success, msg, quiet=True)
                    self._delete_just_imported_scene(main_name)
                elif success and delete_old and old_versions:
                    self._on_import_complete(success, msg, quiet=True)
                    self._delete_old_versions(old_versions)
                else:
                    self._on_import_complete(success, msg)

            self.root.after(0, finish)

        threading.Thread(target=do_import, daemon=True).start()

    def _delete_old_versions(self, old_names: List[str]):
        """导入新版本后删除同包的旧版本，依赖按安全规则保留。"""
        if not self.remover or not old_names:
            return

        removed = []
        blocked = []
        failed = []
        kept_deps = set()
        freed_bytes = 0
        for name in old_names:
            try:
                plan = self.remover.analyze_deletion(name)
            except Exception as exc:  # noqa: BLE001
                failed.append((name, str(exc)))
                continue
            if plan is None:
                continue
            if plan.blocked_reason:
                blocked.append((name, plan.blocked_reason))
                continue
            kept_deps.update(plan.protected_deps)
            ok, msg = self.remover.execute_deletion(name, plan)
            if ok:
                removed.append(name)
                freed_bytes += self.remover.last_freed_bytes
            else:
                failed.append((name, msg))
            self.remover.invalidate()

        self._refresh_var_list()

        lines = [f"已删除旧版本 {len(removed)} 个，释放 {self._format_file_size(freed_bytes)}。"]
        if removed:
            lines.append('  · ' + '\n  · '.join(removed[:10]))
            if len(removed) > 10:
                lines.append(f"  ... 共 {len(removed)} 个")
        if kept_deps:
            lines.append(f"\n仍被其他内容需要的 {len(kept_deps)} 个依赖已保留。")
        if blocked:
            lines.append(f"\n{len(blocked)} 个旧版本因仍被引用而保留：")
            lines.append('  · ' + '\n  · '.join(name for name, _ in blocked[:5]))
        if failed:
            lines.append(f"\n{len(failed)} 个旧版本删除失败（可能被占用）。")

        if removed:
            messagebox.showinfo("更新完成", '\n'.join(lines), parent=self.root)
        elif blocked:
            messagebox.showwarning("旧版本未删除", '\n'.join(lines), parent=self.root)
        else:
            messagebox.showerror("删除旧版本失败", '\n'.join(lines), parent=self.root)

    def _delete_just_imported_scene(self, var_name: str):
        """导入后删除场景，只保留被其他已安装 var 需要的依赖。"""
        if not self.remover or not var_name:
            return
        try:
            plan = self.remover.analyze_deletion(var_name)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("删除场景失败", str(exc), parent=self.root)
            return
        if plan is None:
            messagebox.showwarning("仅补齐依赖", f"场景 {var_name} 不在库中，未执行删除。",
                                   parent=self.root)
            return
        if plan.blocked_reason:
            messagebox.showwarning(
                "依赖已补齐，场景保留",
                f"{plan.blocked_reason}\n\n场景仍保留在库中，可稍后手动删除。",
                parent=self.root)
            return

        kept = list(plan.protected_deps)
        ok, msg = self.remover.execute_deletion(var_name, plan)
        actual_freed = self.remover.last_freed_bytes
        self.remover.invalidate()
        self._refresh_var_list()
        if not ok:
            messagebox.showerror("场景删除失败", msg, parent=self.root)
            return

        kept_text = ''
        if kept:
            shown = '\n'.join(f'  · {name}' for name in kept[:10])
            more = f'\n  ... 共 {len(kept)} 个' if len(kept) > 10 else ''
            kept_text = f'\n\n仍被其他包需要的 {len(kept)} 个依赖已保留：\n{shown}{more}'
        messagebox.showinfo(
            "仅补齐依赖完成",
            f"场景 {var_name} 已删除，实际释放 {self._format_file_size(actual_freed)}。{kept_text}\n\n"
            f"只被该场景使用的依赖也已一并清理。",
            parent=self.root)

    def _on_import_complete(self, success: bool, msg: str, quiet: bool = False):
        self.status_label.config(text="")
        if self.remover:
            self.remover.invalidate()
        self._start_content_scan()
        self.drop_enabled = True
        self.drop_frame.configure(bg=self.colors['drop_zone'])
        self.drop_label.configure(fg=self.colors['text_secondary'])

        if success:
            if not quiet:
                if "已存在" in msg or "存在" in msg:
                    messagebox.showwarning("提示", msg, parent=self.root)
                else:
                    messagebox.showinfo("成功", msg, parent=self.root)
            # 刷新列表但保留导入预览，方便继续导入其他项目
            self._refresh_var_list()
            # 重新分析当前目录，更新已导入状态
            if self.current_import_dir:
                self._analyze_import(self.current_import_dir)
        else:
            messagebox.showerror("失败", msg, parent=self.root)
            self.import_btn.config(state='normal')

    def _on_delete_import_var(self, var, var_path):
        """删除导入预览中已存在的var"""
        var_name = var.name
        if not messagebox.askyesno("确认删除", f"确定要删除已存在的 {var_name} 吗？\n\n注意：这将同时删除其所有依赖项（除非被其他var引用）。", parent=self.root):
            return

        # 获取删除计划
        plan = self.remover.analyze_deletion(var_name) if self.remover else None
        if not plan:
            messagebox.showerror("错误", "无法获取删除计划", parent=self.root)
            return

        # 显示删除预览
        reclaim_bytes = self.remover.estimate_deletion_bytes(plan) if self.remover else 0
        reclaim_str = self._format_file_size(reclaim_bytes) if reclaim_bytes else '0 B'
        msg = f"将删除:\n- {var_name}\n\n预计释放磁盘空间: {reclaim_str}"
        if plan.deletable_deps:
            msg += f"\n- 依赖: {', '.join(plan.deletable_deps[:5])}"
            if len(plan.deletable_deps) > 5:
                msg += f"\n  ... 共 {len(plan.deletable_deps)} 个依赖"
        if plan.protected_deps:
            msg += f"\n\n保留（被其他var引用）:\n- {', '.join(plan.protected_deps[:5])}"
            if len(plan.protected_deps) > 5:
                msg += f"\n  ... 共 {len(plan.protected_deps)} 个依赖"

        if not messagebox.askyesno("确认删除", msg, parent=self.root):
            return

        # 执行删除
        success, msg_text = self.remover.execute_deletion(var_name, plan) if self.remover else (False, "Remover未初始化")
        if success:
            messagebox.showinfo("删除完成", msg_text, parent=self.root)
        else:
            messagebox.showerror("删除失败", msg_text, parent=self.root)
        # 即使失败也可能删掉了一部分文件，刷新列表保持一致
        self._refresh_var_list()
        if self.remover:
            self.remover.invalidate()
        if success and self.current_import_result and var_name in [v.name for v in self.current_import_result.main_vars]:
            if self.current_import_dir:
                self._analyze_import(self.current_import_dir)

    def _cancel_import(self):
        # 清理temp目录（如果是从ZIP解压的）
        if self.current_import_result and hasattr(self.current_import_result, '_temp_dir'):
            try:
                import shutil
                temp_dir = self.current_import_result._temp_dir
                if os.path.exists(temp_dir):
                    shutil.rmtree(temp_dir)
                    logger.debug(f"已清理临时目录: {temp_dir}")
            except Exception as e:
                logger.warning(f"清理临时目录失败: {e}")

        self.import_preview_frame.pack_forget()
        self.var_selector_frame.pack_forget()
        self.import_btn.config(state='disabled')
        self._reset_import_recommendation()
        self.current_import_result = None
        self.current_import_dir = None
        self.drop_enabled = True
        self.drop_frame.configure(bg=self.colors['drop_zone'])
        self.drop_label.configure(fg=self.colors['text_secondary'])
        self.detail_panel.clear()

    def _refresh_var_list(self):
        if not self.db or not self.scanner:
            return

        self.var_canvas.clear()
        vars = self.db.get_all_vars()
        ratings = self.db.get_var_ratings()
        favorite_authors = self.db.get_favorite_authors()

        def is_favorite(var) -> bool:
            return (ratings.get(var.name, 0) == 2
                    or versioning.author_of(var.name).lower() in favorite_authors)

        if getattr(self, 'favorite_only_var', None) and self.favorite_only_var.get():
            vars = [v for v in vars if is_favorite(v)]
        if getattr(self, 'playable_only_var', None) and self.playable_only_var.get():
            vars = [v for v in vars
                    if v.var_type.value != 'scene' or not v.scene_kind
                    or v.scene_kind == 'playable']
        vars = self._sort_vars(vars)

        missing_total = 0
        for var in vars:
            thumb_path = self.scanner.get_thumbnail_path(var.name)
            size_str = self._format_file_size(var.file_size) if var.file_size else 'N/A'
            date_str = var.installed_at.strftime('%Y-%m-%d') if var.installed_at else 'N/A'
            dep_count, missing = 0, 0
            if self.remover:
                try:
                    dep_count, missing = self.remover.dependency_summary(var.name)
                except Exception:
                    dep_count, missing = 0, 0
            missing_total += 1 if missing else 0
            rating = ratings.get(var.name, 0)
            author_favorite = versioning.author_of(var.name).lower() in favorite_authors
            info_text = f"{size_str} · {date_str} · {dep_count} 依赖"
            var_type_val = var.var_type.value if var.var_type else 'unknown'
            self.var_canvas.add_item(
                var_name=var.name,
                creator=var.creator,
                package_name=var.package_name,
                thumb_path=thumb_path,
                data=var,
                info_text=info_text,
                var_type=var_type_val,
                has_image=var.has_image,
                missing_deps=missing,
                dep_count=dep_count,
                scene_kind=getattr(var, 'scene_kind', ''),
                rating=rating,
                author_favorite=author_favorite,
            )

        self.var_canvas.render()

        main_count = sum(1 for v in vars if v.var_type and v.var_type.value == 'scene')
        playable_count = sum(1 for v in vars
                             if v.var_type and v.var_type.value == 'scene'
                             and getattr(v, 'scene_kind', '') == 'playable')
        favorite_count = sum(1 for v in vars if is_favorite(v))
        acc_count = len(vars) - main_count
        self.list_stats_label.config(
            text=f"场景 {main_count}（可游玩 {playable_count}） · 配件 {acc_count} · ❤ {favorite_count}")
        self.library_stats_label.config(
            text=f"共 {len(vars)} 个 Var · 场景 {main_count} · 收藏 {favorite_count} · 有缺失依赖 {missing_total} 个")
        self.status_label.config(text=f"共 {len(vars)} 个 Var")

    def _sort_vars(self, vars):
        mode = self.sort_mode
        if mode == 'name':
            return sorted(vars, key=lambda v: v.name.lower())
        if mode == 'size':
            return sorted(vars, key=lambda v: v.file_size or 0, reverse=True)
        if mode == 'installed':
            return sorted(vars, key=lambda v: v.installed_at.timestamp() if v.installed_at else 0,
                          reverse=True)
        if mode == 'type':
            return sorted(vars, key=lambda v: (v.var_type.value if v.var_type else 'unknown',
                                               v.name.lower()))
        # 默认：场景优先，其次按导入时间倒序
        return sorted(vars, key=lambda v: (
            not (v.var_type and v.var_type.value == 'scene'),
            -(v.installed_at.timestamp() if v.installed_at else 0)))

    SORT_MODES = [
        ('scene_time', '场景优先'),
        ('name', '名称 A→Z'),
        ('size', '文件大小'),
        ('installed', '导入时间'),
        ('type', '类型'),
    ]

    def _cycle_sort(self):
        keys = [key for key, _ in self.SORT_MODES]
        labels = dict(self.SORT_MODES)
        try:
            index = (keys.index(self.sort_mode) + 1) % len(keys)
        except ValueError:
            index = 0
        self.sort_mode = keys[index]
        self.sort_btn.config(text=f"排序: {labels[self.sort_mode]}")
        self._refresh_var_list()

    def _on_var_selected(self, item: dict):
        if not item or not self.db:
            return

        var_name = item['name']
        self._selected_var_name = var_name
        self._selected_item = item
        var_info = None
        if self.remover:
            var_info = self.remover.get_var_detailed_info(var_name)
            if not var_info:
                var_info = self.remover.get_var_info(var_name)
        if not var_info:
            return
        var_info['rating'] = self.db.get_var_rating(var_name)
        author = versioning.author_of(var_name)
        var_info['author'] = author
        var_info['author_favorite'] = author.lower() in self.db.get_favorite_authors()

        # 兜底：老接口返回的是字符串依赖，转成带解析状态的结构
        dependencies = var_info.get('dependencies') or []
        if dependencies and isinstance(dependencies[0], str):
            converted = []
            for dep in dependencies:
                resolved = self.remover._resolve_var_name(dep) if self.remover else None
                converted.append({'name': dep, 'resolved': resolved or '',
                                  'exists': bool(resolved)})
            var_info['dependencies'] = converted

        import_record = self.db.get_import_record(var_name)
        thumb_path = self.scanner.get_thumbnail_path(var_name) if self.scanner else None
        var_file_path = var_info.get('file_path')

        batch_id = None
        batch_var_count = 0
        batches = self.db.get_batches_for_var(var_name)
        if batches:
            batch_id = batches[0].get('batch_id')
            if batch_id:
                batch_vars = self.db.get_batch_vars(batch_id)
                batch_var_count = sum(1 for r in batch_vars if r.get('exists_in_db'))

        installed_at = var_info.get('installed_at')
        ts_display = installed_at.strftime('%Y-%m-%d %H:%M') if hasattr(installed_at, 'strftime') \
            else (str(installed_at) if installed_at else None)

        try:
            content_refs = self.db.get_content_refs(var_name)
        except Exception:
            content_refs = []

        self.detail_panel.show(
            var_info,
            {'timestamp': ts_display,
             'incremental_deps': import_record.incremental_deps if import_record else []},
            thumb_path,
            var_file_path,
            batch_id=batch_id,
            batch_var_count=batch_var_count,
            dependency_details=var_info.get('dependencies'),
            dependent_details=var_info.get('dependents'),
            content_refs=content_refs,
        )

    def _rate_selected_var(self, rating: int):
        if not self.db or not self._selected_var_name:
            return
        self.db.set_var_rating(self._selected_var_name, rating)
        self._refresh_var_list()
        for item in self.var_canvas.filtered_items:
            if item['name'] == self._selected_var_name:
                self._on_var_selected(item)
                break

    def _toggle_favorite_author(self, author: str):
        if not self.db or not author:
            return
        favorites = self.db.get_favorite_authors()
        self.db.set_favorite_author(author, author.lower() not in favorites)
        self._refresh_var_list()
        for item in self.var_canvas.filtered_items:
            if item['name'] == self._selected_var_name:
                self._on_var_selected(item)
                break

    def _open_archive_manager(self):
        if not self.db:
            messagebox.showwarning("警告", "请先配置 AddonPackages 目录", parent=self.root)
            return
        dirs = self.config.get('archive_dirs') or []
        archive_dir = dirs[0] if isinstance(dirs, list) and dirs else ''
        dialog = ArchiveDialog(
            self.root, self.db, self.config.get('addon_packages_dir', ''),
            archive_dir, self.colors,
            on_changed=self._refresh_var_list,
            on_save_dir=self._save_archive_dir,
            zip_passwords=(self.config.get('zip_passwords')
                           or [self.config.get('zip_password', '')]),
        )
        dialog.focus_set()

    def _save_archive_dir(self, path: str):
        self.config['archive_dirs'] = [path] if path else []
        self._save_config_file()

    def _on_var_double_click(self, item: dict):
        if not item or not self.remover:
            return
        info = self.remover.get_var_info(item['name'])
        if info and info.get('file_path'):
            self._open_file_location(info['file_path'])

    def _open_file_location(self, path: str):
        if not path or path == 'N/A':
            return
        try:
            import subprocess
            if os.path.isdir(path):
                os.startfile(path)
            else:
                subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror('打开失败', f'无法打开位置:\n{path}\n\n{exc}', parent=self.root)

    def _copy_to_clipboard(self, text: str):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text or '')
            self.status_label.config(text='已复制到剪贴板')
        except Exception:
            pass

    def _on_search(self):
        keyword = self.search_entry.get().strip()
        self.var_canvas.filter(keyword)
        self._update_filter_stats()

    def _clear_search(self):
        self.search_entry.delete(0, 'end')
        self.var_canvas.filter('')
        self._update_filter_stats()

    def _on_type_filter(self, type_val: str):
        """点击类型筛选按钮"""
        self._active_type = type_val
        # 更新按钮样式
        for tv, btn in self._type_btns.items():
            if tv == type_val:
                btn.configure(bg=self.colors['accent_blue'], fg='#ffffff')
            else:
                btn.configure(bg=self.colors['bg_secondary'], fg=self.colors['text_secondary'])
        self.var_canvas.filter_by_type(type_val)
        self._update_filter_stats()

    def _update_filter_stats(self):
        total = len(self.var_canvas.items)
        shown = len(self.var_canvas.filtered_items)
        if shown != total:
            self.list_stats_label.config(text=f"显示 {shown} / {total}")
        else:
            scenes = sum(1 for item in self.var_canvas.items
                         if item.get('var_type') == 'scene')
            self.list_stats_label.config(text=f"场景 {scenes} · 配件 {total - scenes}")

    def _delete_selected(self):
        selected_item = self.var_canvas.get_selected()
        if not selected_item:
            messagebox.showwarning("警告", "请先选择要删除的 Var", parent=self.root)
            return

        var_name = selected_item['name']
        var_data = selected_item.get('data')
        var_size = var_data.file_size if var_data and hasattr(var_data, 'file_size') else 0
        var_path = getattr(var_data, 'file_path', None) if var_data else None
        if var_path and os.path.exists(var_path):
            try:
                var_size = os.path.getsize(var_path)
            except OSError:
                pass
        size_str = self._format_file_size(var_size) if var_size else '0 B'

        plan = self.remover.analyze_deletion(var_name) if self.remover else None

        if not plan:
            if messagebox.askyesno("确认", f"未找到 {var_name} 的导入记录，但会删除该 Var 文件。\n预计释放磁盘空间: {size_str}\n\n确定要删除吗？", parent=self.root):
                self._delete_var_directly(var_name)
            return

        # 获取详细信息（含版本感知的反向依赖）
        var_info = self.remover.get_var_detailed_info(var_name) or {}

        # 检查是否有外部依赖者 — 有则直接禁止删除，提供跳转列表
        dependents = var_info.get('dependents', [])
        if dependents:
            dep_names = [d.get('name', '?') for d in dependents]
            if len(dep_names) == 1:
                # 只有一个依赖者，直接问是否跳转
                want_goto = messagebox.askyesno(
                    "无法删除",
                    f"【{var_name}】被【{dep_names[0]}】依赖，不能删除。\n\n"
                    f"是否跳转到列表中查看？",
                    parent=self.root
                )
                if want_goto:
                    self._navigate_to_var(dep_names[0])
            else:
                # 多个依赖者，弹出列表供选择
                self._show_dependent_list_dialog(var_name, dep_names)
            return

        if plan.blocked_reason:
            messagebox.showerror("无法删除", plan.blocked_reason, parent=self.root)
            return

        def on_confirm():
            success, msg_text = self.remover.execute_deletion(plan.main_var, plan)
            if success:
                messagebox.showinfo("成功", msg_text, parent=self.root)
            else:
                messagebox.showerror("失败", msg_text, parent=self.root)
            # 部分删除失败时也可能已经删掉了一部分，刷新列表保持一致
            self._refresh_var_list()
            self.detail_panel.clear()
            if self.remover:
                self.remover.invalidate()

        # 显示自定义删除确认对话框
        reclaim_bytes = self.remover.estimate_deletion_bytes(plan)
        dialog = DeleteConfirmDialog(
            self.root,
            var_name=var_name,
            var_info=var_info,
            deletable_deps=plan.deletable_deps,
            protected_deps=plan.protected_deps,
            protected_with_dependents=plan.protected_deps_with_dependents,
            on_confirm=on_confirm,
            batch_id=plan.batch_id,
            batch_vars=plan.batch_vars,
            content_coverage=(plan.content_scanned, plan.content_total),
            reclaim_bytes=reclaim_bytes,
        )
        dialog.show()

    def _navigate_to_var(self, var_name: str):
        """在列表中定位到指定 var"""
        # 清除搜索筛选
        self.search_entry.delete(0, 'end')
        self.var_canvas.filter('')
        # 找到目标 var 在列表中的索引
        for i, item in enumerate(self.var_canvas.filtered_items):
            if item['name'] == var_name:
                self.var_canvas.set_selection(i)
                # 触发选择事件更新详情面板
                self._on_var_selected(item)
                return
        # 如果过滤列表里没有（可能被类型筛选了），先重置类型筛选
        if self._active_type:
            self._on_type_filter('')
            for i, item in enumerate(self.var_canvas.filtered_items):
                if item['name'] == var_name:
                    self.var_canvas.set_selection(i)
                    self._on_var_selected(item)
                    return
        messagebox.showinfo("提示", f"在列表中未找到 {var_name}\n可能在搜索过滤中被隐藏了。", parent=self.root)

    def _show_dependent_list_dialog(self, var_name: str, dep_names: list):
        """弹出依赖者列表，用户点击即可跳转"""
        dialog = tk.Toplevel(self.root)
        dialog.title(f"依赖 {var_name} 的 Var")
        dialog.geometry("500x350")
        dialog.resizable(True, True)
        dialog.minsize(350, 200)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=self.colors['bg_primary'])

        # 居中
        dialog.update_idletasks()
        pw, ph = self.root.winfo_width(), self.root.winfo_height()
        dw, dh = 500, 350
        px, py = self.root.winfo_x(), self.root.winfo_y()
        dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        # 标题
        header = tk.Frame(dialog, bg=self.colors['bg_primary'])
        header.pack(fill='x', padx=15, pady=(15, 10))
        tk.Label(header, text=f"【{var_name}】被以下 {len(dep_names)} 个 Var 依赖，无法删除",
                 bg=self.colors['bg_primary'], fg=self.colors['accent_red'],
                 font=('Segoe UI', 10, 'bold'), wraplength=460, justify='left').pack()
        tk.Label(header, text="点击可跳转查看",
                 bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
                 font=('Segoe UI', 9)).pack(anchor='w', pady=(2, 0))

        # 可滚动列表
        list_frame = tk.Frame(dialog, bg=self.colors['bg_secondary'])
        list_frame.pack(fill='both', expand=True, padx=15, pady=(0, 10))

        canvas = tk.Canvas(list_frame, bg=self.colors['bg_secondary'],
                           highlightthickness=0, relief='flat')
        scrollbar = tk.Scrollbar(list_frame, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)

        container = tk.Frame(canvas, bg=self.colors['bg_secondary'])
        canvas.create_window((0, 0), window=container, anchor='nw')

        container.bind('<Configure>', lambda e: canvas.configure(
            scrollregion=canvas.bbox('all')))
        canvas.bind('<MouseWheel>', lambda e: canvas.yview_scroll(
            int(-1 * (e.delta / 120)), 'units'))

        def make_row(name):
            row = tk.Frame(container, bg=self.colors['bg_card'])
            row.pack(fill='x', pady=1)

            # 获取类型标签
            var_data = self.db.get_var(name) if self.db else None
            type_label = ''
            if var_data and var_data.var_type:
                from models import VarType
                type_label = VarType.label(var_data.var_type)

            name_color = self.colors['accent_blue'] if type_label else self.colors['text_primary']
            lbl = tk.Label(row, text=f"[{type_label}] {name}" if type_label else name,
                           bg=self.colors['bg_card'], fg=name_color,
                           font=('Segoe UI', 10), anchor='w', padx=12, pady=8)
            lbl.pack(fill='x')

            # 悬停效果
            row.bind('<Enter>', lambda e, r=row, l=lbl: (
                r.configure(bg=self.colors['selected_hover']),
                l.configure(bg=self.colors['selected_hover'])))
            row.bind('<Leave>', lambda e, r=row, l=lbl: (
                r.configure(bg=self.colors['bg_card']),
                l.configure(bg=self.colors['bg_card'])))
            row.bind('<Button-1>', lambda e, n=name:
                self._navigate_to_var(n))
            lbl.bind('<Button-1>', lambda e, n=name:
                self._navigate_to_var(n))
            row.bind('<Double-Button-1>', lambda e, n=name:
                self._navigate_to_var(n))
            lbl.bind('<Double-Button-1>', lambda e, n=name:
                self._navigate_to_var(n))

        for dep_name in dep_names:
            make_row(dep_name)

        # 关闭按钮
        btn_frame = tk.Frame(dialog, bg=self.colors['bg_primary'])
        btn_frame.pack(pady=(0, 15))
        self._make_action_btn(btn_frame, "关闭", dialog.destroy,
                              self.colors['text_muted']).pack()

    def _delete_batch(self, batch_id: str):
        """溯源资料包删除"""
        if not self.remover:
            return

        plan = self.remover.analyze_batch_deletion(batch_id)
        if not plan:
            messagebox.showwarning("警告", "无法分析该批次，可能批次已清空。", parent=self.root)
            return

        if not plan.deletable_vars:
            messagebox.showinfo("提示",
                f"该批次中所有 Var 均被外部依赖，无法删除。\n\n"
                f"受保护: {len(plan.protected_vars)} 个",
                parent=self.root)
            return

        def on_confirm():
            success, msg = self.remover.execute_batch_deletion(plan)
            if success:
                messagebox.showinfo("成功", msg, parent=self.root)
            else:
                messagebox.showerror("失败", msg, parent=self.root)
            # 部分删除失败时也可能已经删掉了一部分，刷新列表保持一致
            self._refresh_var_list()
            self.detail_panel.clear()
            if self.remover:
                self.remover.invalidate()

        dialog = BatchDeleteConfirmDialog(self.root, plan,
                                           on_confirm=on_confirm,
                                           reclaim_bytes=self.remover.estimate_batch_deletion_bytes(plan))
        dialog.show()

    def _view_batch(self, batch_id: str):
        """查看导入包详情"""
        batch = self.db.get_batch(batch_id)
        if not batch:
            messagebox.showwarning("警告", "批次不存在。", parent=self.root)
            return

        batch_vars = self.db.get_batch_vars(batch_id)
        main_vars = [v for v in batch_vars if v['role'] == 'main' and v['exists_in_db']]
        acc_vars = [v for v in batch_vars if v['role'] == 'accessory' and v['exists_in_db']]
        deleted_vars = [v for v in batch_vars if not v['exists_in_db']]

        dialog = tk.Toplevel(self.root)
        dialog.title("导入包详情")
        dialog.geometry("550x500")
        dialog.resizable(True, True)
        dialog.minsize(400, 300)
        dialog.configure(bg=self.colors['bg_primary'])
        dialog.transient(self.root)
        dialog.grab_set()

        dialog.update_idletasks()
        pw, ph = self.root.winfo_width(), self.root.winfo_height()
        px, py = self.root.winfo_x(), self.root.winfo_y()
        dialog.geometry(f"550x500+{px + (pw - 550) // 2}+{py + (ph - 500) // 2}")

        # 批次基本信息
        info_frame = tk.Frame(dialog, bg=self.colors['bg_card'])
        info_frame.pack(fill='x', padx=15, pady=(12, 5))

        imported_at = batch.get('imported_at', '')
        if imported_at:
            imported_at = imported_at.replace('T', ' ')[:19]  # ISO → YYYY-MM-DD HH:MM:SS

        info_lines = [
            f"批次 ID: {batch['batch_id']}",
            f"来源路径: {batch['source_path']}",
            f"来源类型: {batch['source_type']}",
            f"导入时间: {imported_at}",
            f"创建者: {batch.get('creator', 'N/A')}",
        ]
        for line in info_lines:
            tk.Label(info_frame, text=line, bg=self.colors['bg_card'],
                     fg=self.colors['text_primary'], font=('Segoe UI', 10),
                     anchor='w').pack(anchor='w', pady=1)

        # 提示
        tk.Label(dialog, text="双击可跳转查看 Var 详情",
                 bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
                 font=('Segoe UI', 9)).pack(anchor='w', padx=15, pady=(8, 4))

        # 可滚动 Canvas 列表
        list_frame = tk.Frame(dialog, bg=self.colors['bg_secondary'])
        list_frame.pack(fill='both', expand=True, padx=15, pady=(0, 10))

        canvas = tk.Canvas(list_frame, bg=self.colors['bg_secondary'],
                           highlightthickness=0, relief='flat')
        scrollbar = tk.Scrollbar(list_frame, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)

        container = tk.Frame(canvas, bg=self.colors['bg_secondary'])
        canvas.create_window((0, 0), window=container, anchor='nw')
        container.bind('<Configure>', lambda e: canvas.configure(
            scrollregion=canvas.bbox('all')))
        canvas.bind('<MouseWheel>', lambda e: canvas.yview_scroll(
            int(-1 * (e.delta / 120)), 'units'))

        def section_header(title, count, color):
            h = tk.Frame(container, bg=self.colors['bg_secondary'])
            h.pack(fill='x', pady=(8, 2))
            tk.Label(h, text=f"{title} ({count} 个)", bg=self.colors['bg_secondary'],
                     fg=color, font=('Segoe UI', 9, 'bold'), anchor='w').pack(padx=8)

        def make_row(v, exists):
            row = tk.Frame(container, bg=self.colors['bg_card'])
            row.pack(fill='x', pady=1)

            role_tag = '★ 主' if v['role'] == 'main' else '  附属'
            creator = v.get('creator', '')
            text = f"{role_tag}  {v['var_name']}"
            if not exists:
                text += '  [已删除]'

            fg = self.colors['accent_orange'] if v['role'] == 'main' else self.colors['accent_blue']
            if not exists:
                fg = self.colors['text_muted']

            lbl = tk.Label(row, text=text, bg=self.colors['bg_card'], fg=fg,
                           font=('Segoe UI', 10), anchor='w', padx=12, pady=6)
            lbl.pack(fill='x')

            if exists:
                row.bind('<Enter>', lambda e, r=row, l=lbl: (
                    r.configure(bg=self.colors['selected_hover']),
                    l.configure(bg=self.colors['selected_hover'])))
                row.bind('<Leave>', lambda e, r=row, l=lbl: (
                    r.configure(bg=self.colors['bg_card']),
                    l.configure(bg=self.colors['bg_card'])))
                for widget in (row, lbl):
                    widget.bind('<Double-Button-1>', lambda e, n=v['var_name']:
                        self._navigate_to_var(n))
                    widget.bind('<Button-1>', lambda e, n=v['var_name']:
                        self._navigate_to_var(n))
            else:
                row.bind('<Button-1>', lambda e: None)

        if main_vars:
            section_header('★ 主要 Var', len(main_vars), self.colors['accent_orange'])
            for v in main_vars:
                make_row(v, True)
        if acc_vars:
            section_header('  附属 Var', len(acc_vars), self.colors['accent_blue'])
            for v in acc_vars:
                make_row(v, True)
        if deleted_vars:
            section_header('✗ 已删除', len(deleted_vars), self.colors['text_muted'])
            for v in deleted_vars:
                make_row(v, False)

        close_btn = tk.Label(dialog, text='关闭', bg='#3498db', fg='#ffffff',
                             font=('Segoe UI', 10, 'bold'), padx=20, pady=6,
                             cursor='hand1')
        close_btn.pack(pady=(0, 12))
        close_btn.bind('<Button-1>', lambda e: dialog.destroy())
        close_btn.bind('<Enter>', lambda e: close_btn.configure(bg='#2980b9'))
        close_btn.bind('<Leave>', lambda e: close_btn.configure(bg='#3498db'))

    def _delete_var_directly(self, var_name: str):
        addon_dir = self.config.get('addon_packages_dir', '')
        if not addon_dir:
            return

        var_path = os.path.join(addon_dir, var_name)
        if not var_path.endswith('.var'):
            var_path += '.var'

        if os.path.exists(var_path):
            try:
                file_size = os.path.getsize(var_path)
                os.remove(var_path)
                self.db.remove_var(var_name)
                self.db.remove_dependencies_for(var_name)
                size_str = self._format_file_size(file_size)
                messagebox.showinfo("成功", f"已删除 {var_name} ({size_str})", parent=self.root)
                self._refresh_var_list()
                self.detail_panel.clear()
            except Exception as e:
                messagebox.showerror("失败", f"删除失败: {e}", parent=self.root)

    def _bind_shortcuts(self):
        self.root.bind('<Up>', lambda e: self._move_selection(-1))
        self.root.bind('<Down>', lambda e: self._move_selection(1))
        self.root.bind('<Delete>', lambda e: self._delete_key())
        self.root.bind('<Control-f>', lambda e: self.search_entry.focus_set())

    def _typing_in_input(self) -> bool:
        try:
            widget = self.root.focus_get()
        except Exception:
            widget = None
        return isinstance(widget, (tk.Entry, tk.Text, tk.Listbox))

    def _move_selection(self, delta: int):
        if self._typing_in_input():
            return None
        total = len(self.var_canvas.filtered_items)
        if not total:
            return 'break'
        current = self.var_canvas.selected_index
        index = 0 if current is None else max(0, min(total - 1, current + delta))
        self.var_canvas.set_selection(index)
        return 'break'

    def _delete_key(self):
        if not self._typing_in_input():
            self._delete_selected()
        return 'break'

    def _on_close(self):
        try:
            self.config['window_geometry'] = self.root.geometry()
            self.config['sort_mode'] = self.sort_mode
            try:
                self.config['main_sash'] = int(self.main_paned.sash_coord(0)[0])
            except Exception:
                pass
            self._save_config_file()
        finally:
            self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except ImportError:
        root = tk.Tk()

    app = VargoApp(root)
    app.run()


if __name__ == '__main__':
    main()