import os
from typing import Optional, List, Callable, Any
import tkinter as tk
from tkinter import Frame, Canvas, Scrollbar

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


Canvas.create_rounded_rect = lambda self, x1, y1, x2, y2, r=10, **kwargs: self.create_polygon(
    [x1 + r, y1, x2 - r, y1, x2, y1 + r, x2, y2 - r, x2 - r, y2, x1 + r, y2, x1, y2 - r, x1, y1 + r],
    smooth=True, **kwargs
)


class VarCanvas(Frame):
    def __init__(self, parent, item_height: int = 100, thumb_size: int = 80,
                 on_select: Optional[Callable] = None,
                 on_double_click: Optional[Callable] = None):
        super().__init__(parent)

        self.item_height = item_height
        self.thumb_size = thumb_size
        self.on_select = on_select
        self.on_double_click = on_double_click

        self.items: List[dict] = []
        self.filtered_items: List[dict] = []
        self.selected_index: Optional[int] = None
        self.thumbnail_cache: dict = {}
        self.keyword: str = ""
        self.type_filter: str = ""

        self.colors = {
            'bg': '#1a2634',
            'card': '#243447',
            'card_hover': '#2d3f54',
            'selected': '#4a9eff',
            'selected_hover': '#3a8eef',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
            'text_muted': '#6b7d8f',
            'accent': '#4a9eff',
            'accent_red': '#e74c3c',
        }

        self._setup_ui()
        self._bind_events()

    def _setup_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.canvas = Canvas(self, bg=self.colors['bg'], highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')

        self.scrollbar = Scrollbar(self, orient='vertical', command=self._on_scroll,
                                    bg=self.colors['card'], troughcolor=self.colors['bg'])
        self.scrollbar.grid(row=0, column=1, sticky='ns')

        self.canvas.config(yscrollcommand=self.scrollbar.set)

        self.scroll_region = self.canvas.create_rectangle(0, 0, 0, 0, fill='', outline='')

    def _bind_events(self):
        self.canvas.bind('<Button-1>', self._on_click)
        self.canvas.bind('<Double-Button-1>', self._on_double_click)
        self.canvas.bind('<MouseWheel>', self._on_mousewheel)
        self.canvas.bind('<Configure>', self._on_configure)

    def _on_scroll(self, *args):
        self.canvas.yview(*args)
        self._render_visible()

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(-1 * (event.delta // 120), 'units')
        self._render_visible()

    def _on_configure(self, event):
        self._update_scroll_region()
        self._render_visible()

    def _update_scroll_region(self):
        height = len(self.filtered_items) * self.item_height
        self.canvas.configure(scrollregion=(0, 0, self.winfo_width() - 20, height))

    TYPE_LABELS = {
        'scene': '场景', 'clothing': '服装', 'hair': '头发', 'morph': '变形',
        'plugin': '插件', 'texture': '贴图', 'asset': '资产', 'pose': '姿势',
        'unknown': '其他',
    }
    TYPE_COLORS = {
        'scene': '#4a9eff', 'clothing': '#f39c12', 'hair': '#e67e22',
        'morph': '#9b59b6', 'plugin': '#2ecc71', 'texture': '#e74c3c',
        'asset': '#1abc9c', 'pose': '#3498db',
    }
    SCENE_KIND_LABELS = {
        'playable': '场景', 'environment': '环境', 'look': '素材',
        'utility': '工具', 'invalid': '异常',
    }
    SCENE_KIND_COLORS = {
        'environment': '#1abc9c', 'look': '#f39c12',
        'utility': '#7f8c8d', 'invalid': '#e74c3c',
    }

    def add_item(self, var_name: str, creator: str, package_name: str = "",
                 thumb_path: Optional[str] = None, data: Any = None, info_text: str = "",
                 var_type: str = "", has_image: bool = True,
                 missing_deps: int = 0, dep_count: int = 0, scene_kind: str = "",
                 rating: int = 0, author_favorite: bool = False):
        item = {
            'name': var_name,
            'creator': creator,
            'package': package_name,
            'thumb': thumb_path,
            'data': data,
            'info_text': info_text,
            'var_type': var_type,
            'has_image': has_image,
            'missing_deps': missing_deps,
            'dep_count': dep_count,
            'scene_kind': scene_kind,
            'rating': rating,
            'author_favorite': author_favorite,
        }
        self.items.append(item)
        if self._match_item(item):
            self.filtered_items.append(item)

    def _match_item(self, item: dict) -> bool:
        if self.type_filter and item.get('var_type', '') != self.type_filter:
            return False
        if not self.keyword:
            return True
        keyword = self.keyword.lower()
        return (keyword in item['name'].lower() or
                keyword in item['creator'].lower() or
                keyword in item['package'].lower())

    def clear(self):
        self.items.clear()
        self.filtered_items.clear()
        self.selected_index = None
        self.canvas.delete('all')
        self.thumbnail_cache.clear()

    def render(self):
        self.canvas.delete('all')
        self._update_scroll_region()
        self._render_visible()

    def _visible_range(self):
        total = len(self.filtered_items)
        if total == 0:
            return 0, 0
        height = self.canvas.winfo_height()
        if height <= 1:
            return 0, min(total, 40)
        top = self.canvas.canvasy(0)
        start = max(0, int(top // self.item_height) - 1)
        end = min(total, int((top + height) // self.item_height) + 2)
        return start, end

    def _render_visible(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.canvas.delete('all')
        start, end = self._visible_range()
        width = self.canvas.winfo_width() - 20
        if width <= 0:
            width = 300
        for index in range(start, end):
            item = self.filtered_items[index]
            self._draw_item(0, index * self.item_height, width, item,
                            index == self.selected_index)

    @staticmethod
    def _text_px(text: str) -> float:
        return sum(12.0 if ord(ch) > 127 else 6.6 for ch in text)

    def _truncate(self, text: str, max_px: float) -> str:
        if max_px <= 0 or self._text_px(text) <= max_px:
            return text
        out = []
        width = 0.0
        for ch in text:
            char_width = 12.0 if ord(ch) > 127 else 6.6
            if width + char_width > max_px - 14:
                break
            out.append(ch)
            width += char_width
        return ''.join(out) + '…'

    def _draw_item(self, x: int, y: int, width: int, item: dict, selected: bool):
        card_color = self.colors['selected'] if selected else self.colors['card']
        text_color = self.colors['text_primary']

        self.canvas.create_rounded_rect(x, y, x + width, y + self.item_height - 4,
                                         r=8, fill=card_color, outline='')

        thumb_y = y + (self.item_height - self.thumb_size) // 2 - 2

        if item['thumb'] and os.path.exists(item['thumb']):
            photo = self._load_thumbnail(item['thumb'])
            if photo:
                self.canvas.create_rounded_rect(x + 8, thumb_y, x + 8 + self.thumb_size, thumb_y + self.thumb_size,
                                                r=6, fill='#1a2634', outline='')
                self.canvas.create_image(x + 8 + self.thumb_size // 2, thumb_y + self.thumb_size // 2,
                                         image=photo, tag='thumb')
        else:
            self.canvas.create_rounded_rect(x + 8, thumb_y, x + 8 + self.thumb_size, thumb_y + self.thumb_size,
                                            r=6, fill='#1a2634', outline='')
            self.canvas.create_text(x + 8 + self.thumb_size // 2, thumb_y + self.thumb_size // 2,
                                    text='📦', fill=self.colors['text_secondary'], font=('Segoe UI', 20))

        text_x = x + self.thumb_size + 20
        name_y = y + 18

        var_type = item.get('var_type', '')
        scene_kind = item.get('scene_kind', '')
        type_label = self.TYPE_LABELS.get(var_type, '其他')
        type_color = self.TYPE_COLORS.get(var_type, self.colors['text_muted'])
        if var_type == 'scene' and scene_kind in self.SCENE_KIND_LABELS:
            type_label = self.SCENE_KIND_LABELS[scene_kind]
            type_color = self.SCENE_KIND_COLORS.get(scene_kind, type_color)

        rating = item.get('rating', 0)
        author_favorite = item.get('author_favorite', False)
        if rating == 2 or author_favorite:
            self.canvas.create_rectangle(x + 1, y + 6, x + 4, y + self.item_height - 10,
                                          fill='#e74c3c', outline='')
        elif rating == -1:
            self.canvas.create_rectangle(x + 1, y + 6, x + 4, y + self.item_height - 10,
                                          fill='#e67e22', outline='')

        chip_w = 46
        self.canvas.create_rounded_rect(text_x, name_y - 9, text_x + chip_w, name_y + 9,
                                        r=4, fill=type_color, outline='')
        self.canvas.create_text(text_x + chip_w / 2, name_y, text=type_label,
                                fill='#ffffff', font=('Segoe UI', 7, 'bold'))

        badge_w = 0
        if rating == 2:
            badge_text, badge_color = '❤ 收藏', '#e74c3c'
        elif author_favorite:
            badge_text, badge_color = '❤ 作者', '#e74c3c'
        elif rating == 1:
            badge_text, badge_color = '👍 喜欢', '#2ecc71'
        elif rating == -1:
            badge_text, badge_color = '👎 不喜欢', '#e67e22'
        else:
            badge_text, badge_color = '', ''
        if badge_text:
            badge_x = text_x + chip_w + 6
            badge_w = 68
            self.canvas.create_rounded_rect(badge_x, name_y - 10, badge_x + badge_w, name_y + 10,
                                            r=5, fill=badge_color, outline='')
            self.canvas.create_text(badge_x + badge_w / 2, name_y, text=badge_text,
                                    fill='#ffffff', font=('Segoe UI', 7, 'bold'))

        name_x = text_x + chip_w + (badge_w + 8 if badge_w else 8)
        name_width = width - (name_x - x) - 10
        self.canvas.create_text(name_x, name_y,
                                 text=self._truncate(item['name'], name_width),
                                 anchor='w', fill=text_color, font=('Segoe UI', 11, 'bold'))

        creator_y = y + 42
        self.canvas.create_text(text_x, creator_y,
                                 text=self._truncate(f"by {item['creator']}", width - 90),
                                 anchor='w', fill=self.colors['text_secondary'], font=('Segoe UI', 9))

        info_y = y + 64
        info_text = item.get('info_text', '')
        missing = item.get('missing_deps', 0)
        if missing:
            info_text = f"⚠ {missing} 个依赖缺失 · {info_text}"
        if info_text:
            self.canvas.create_text(text_x, info_y,
                                     text=self._truncate(info_text, width - (text_x - x) - 10),
                                     anchor='w',
                                     fill=self.colors['accent_red'] if missing else self.colors['accent'],
                                     font=('Segoe UI', 8))

    def _load_thumbnail(self, path: str):
        if path in self.thumbnail_cache:
            return self.thumbnail_cache[path]

        if not HAS_PIL or not os.path.exists(path):
            return None

        try:
            img = Image.open(path)
            img.thumbnail((self.thumb_size, self.thumb_size))
            photo = ImageTk.PhotoImage(img)
            self.thumbnail_cache[path] = photo
            return photo
        except Exception:
            return None

    def _on_click(self, event):
        y = self.canvas.canvasy(event.y)
        index = int(y // self.item_height)

        if 0 <= index < len(self.filtered_items):
            self.selected_index = index
            self.render()
            if self.on_select:
                item = self.filtered_items[index]
                self.on_select(item)

    def _on_double_click(self, event):
        y = self.canvas.canvasy(event.y)
        index = int(y // self.item_height)

        if 0 <= index < len(self.filtered_items):
            if self.on_double_click:
                item = self.filtered_items[index]
                self.on_double_click(item)

    def filter(self, keyword: str):
        self.keyword = keyword.strip()
        self.selected_index = None
        self.filtered_items = [item for item in self.items if self._match_item(item)]
        self.render()

    def filter_by_type(self, type_str: str):
        self.type_filter = type_str
        self.selected_index = None
        self.filtered_items = [item for item in self.items if self._match_item(item)]
        self.render()

    def get_selected(self) -> Optional[dict]:
        if self.selected_index is not None and 0 <= self.selected_index < len(self.filtered_items):
            return self.filtered_items[self.selected_index]
        return None

    def get_all_items(self) -> List[dict]:
        return self.filtered_items

    def set_selection(self, index: int):
        if 0 <= index < len(self.filtered_items):
            self.selected_index = index
            self.render()
            self._scroll_to_index(index)
            item = self.filtered_items[index]
            if self.on_select:
                self.on_select(item)

    def _scroll_to_index(self, index: int):
        """滚动 Canvas 使指定索引的项可见"""
        total = len(self.filtered_items)
        if total <= 1:
            return
        # 让目标项显示在可视区域的上 1/3 处
        fraction = max(0, min(1, (index - 1) / total))
        self.canvas.yview_moveto(fraction)