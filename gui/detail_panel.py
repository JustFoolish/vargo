import os
from tkinter import Frame, Label, Toplevel

from gui.scroll_frame import ScrollableFrame


class _Tooltip:
    """最小悬浮提示，tkinter 没有原生的。"""
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self._tip = None
        widget.bind('<Enter>', self._show)
        widget.bind('<Leave>', self._hide)

    def _show(self, e):
        if self._tip:
            return
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self._tip = Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        Label(self._tip, text=self.text, bg='#ffffdd', fg='#333333',
              font=('Segoe UI', 8), padx=6, pady=2, relief='solid', bd=1).pack()

    def _hide(self, e):
        if self._tip:
            self._tip.destroy()
            self._tip = None


class DetailPanel(Frame):
    """Var 详情面板：整体可滚动，信息按区块组织。

    依赖会显示解析结果（已安装版本 / 缺失），可点击跳转；
    被依赖、内容级 UID 引用、导入批次也都在这里展示。
    """

    BG = '#2d3f54'
    BG_CARD = '#243447'
    BG_DEEP = '#1a2634'

    TYPE_COLORS = {
        'scene': '#4a9eff', 'clothing': '#f39c12', 'hair': '#e67e22',
        'morph': '#9b59b6', 'plugin': '#2ecc71', 'texture': '#e74c3c',
        'asset': '#1abc9c', 'pose': '#3498db',
    }
    TYPE_LABELS = {
        'scene': '场景/人物', 'clothing': '服装', 'hair': '头发', 'morph': '变形',
        'plugin': '插件', 'texture': '贴图', 'asset': '资产', 'pose': '姿势',
        'unknown': '其他',
    }

    def __init__(self, parent, thumb_size: int = 200, on_batch_delete=None,
                 on_view_batch=None, on_open_var=None, on_open_folder=None, on_copy=None,
                 on_rate=None, on_toggle_author=None):
        super().__init__(parent, bg=self.BG)
        self.thumb_size = thumb_size
        self.thumbnail_cache = {}
        self.on_batch_delete = on_batch_delete
        self.on_view_batch = on_view_batch
        self.on_open_var = on_open_var
        self.on_open_folder = on_open_folder
        self.on_copy = on_copy
        self.on_rate = on_rate
        self.on_toggle_author = on_toggle_author
        self._current_batch_id = None
        self._wrap_width = 420

        self.scroll = ScrollableFrame(self, bg=self.BG)
        self.scroll.pack(fill='both', expand=True)
        self.body = self.scroll.body
        self.body.columnconfigure(0, weight=1)
        self._show_placeholder()

    # ------------------------------------------------------------------
    # 基础构件
    # ------------------------------------------------------------------
    def _clear_body(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.thumbnail_cache.clear()

    def _show_placeholder(self):
        self._clear_body()
        Label(self.body, text='在左侧选择一个 Var 查看详情',
              bg=self.BG, fg='#6b7d8f', font=('Segoe UI', 11)).pack(pady=40)

    def _section(self, title: str, subtitle: str = '') -> Frame:
        wrapper = Frame(self.body, bg=self.BG)
        wrapper.pack(fill='x', pady=(12, 0))

        head = Frame(wrapper, bg=self.BG)
        head.pack(fill='x')
        Label(head, text=title, bg=self.BG, fg='#ffffff',
              font=('Segoe UI', 10, 'bold'), anchor='w').pack(side='left')
        if subtitle:
            Label(head, text=subtitle, bg=self.BG, fg='#6b7d8f',
                  font=('Segoe UI', 9), anchor='e').pack(side='right')

        content = Frame(wrapper, bg=self.BG_CARD)
        content.pack(fill='x', pady=(5, 0))
        return content

    def _row(self, parent, icon='', text='', color='#a0b4c8', small='',
             wraplength=None, clickable=False, command=None):
        wraplength = wraplength or self._wrap_width
        row = Frame(parent, bg=self.BG_CARD)
        row.pack(fill='x', padx=6, pady=2)
        if icon:
            Label(row, text=icon, bg=self.BG_CARD, fg=color,
                  font=('Segoe UI', 9, 'bold'), width=2, anchor='w').pack(side='left', anchor='n')
        label = Label(row, text=text, bg=self.BG_CARD, fg=color,
                      font=('Segoe UI', 9), anchor='w', justify='left',
                      wraplength=wraplength,
                      cursor='hand2' if clickable else 'arrow')
        label.pack(side='left', fill='x', expand=True)
        if small:
            Label(row, text=small, bg=self.BG_CARD, fg='#6b7d8f',
                  font=('Segoe UI', 8)).pack(side='right', padx=(6, 2))
        if clickable and command:
            label.bind('<Button-1>', lambda e: command())
            label.bind('<Enter>', lambda e: label.configure(fg='#4a9eff'))
            label.bind('<Leave>', lambda e: label.configure(fg=color))
        return row

    def _field(self, parent, text: str, value: str, mono: bool = False,
               color: str = '#a0b4c8'):
        row = Frame(parent, bg=self.BG)
        row.pack(fill='x', pady=1)
        Label(row, text=text, bg=self.BG, fg='#6b7d8f',
              font=('Segoe UI', 9), width=9, anchor='w').pack(side='left')
        label = Label(row, text=value or 'N/A', bg=self.BG, fg=color,
                      font=('Consolas' if mono else 'Segoe UI', 9),
                      anchor='w', justify='left', wraplength=self._wrap_width)
        label.pack(side='left', fill='x', expand=True)
        return label

    def _action_button(self, parent, text, command, color='#3498db'):
        btn = Label(parent, text=text, bg=color, fg='#ffffff',
                    font=('Segoe UI', 8, 'bold'), padx=8, pady=3, cursor='hand1')
        btn.pack(side='left', padx=(0, 6))
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self._lighten(color)))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    @staticmethod
    def _lighten(hex_color: str) -> str:
        try:
            value = hex_color.lstrip('#')
            r, g, b = (min(255, int(value[i:i + 2], 16) + 18) for i in (0, 2, 4))
            return f'#{r:02x}{g:02x}{b:02x}'
        except Exception:
            return hex_color

    # ------------------------------------------------------------------
    # 展示
    # ------------------------------------------------------------------
    def show(self, var_info: dict, import_record: dict = None, thumb_path: str = None,
             var_file_path: str = None, batch_id: str = None, batch_var_count: int = 0,
             dependency_details=None, dependent_details=None, content_refs=None):
        self._current_batch_id = batch_id
        self._clear_body()
        self.scroll.scroll_to_top()
        available = self.scroll.canvas.winfo_width()
        if available <= 1:
            available = 720
        # 预留缩略图、类型徽标和字段标签的宽度，避免出现横向裁切
        self._wrap_width = max(160, available - self.thumb_size - 110)

        var_type = var_info.get('var_type')
        type_value = var_type.value if hasattr(var_type, 'value') else (
            str(var_type) if var_type else 'unknown')
        type_color = self.TYPE_COLORS.get(type_value, '#6b7d8f')
        type_label = self.TYPE_LABELS.get(type_value, type_value)

        # ---- 顶部：封面 + 概要 ----
        top = Frame(self.body, bg=self.BG)
        top.pack(fill='x', pady=(4, 0))

        thumb_frame = Frame(top, bg=self.BG_DEEP, width=self.thumb_size, height=self.thumb_size)
        thumb_frame.pack(side='left', padx=(0, 14))
        thumb_frame.pack_propagate(False)
        self.thumb_label = Label(thumb_frame, bg=self.BG_DEEP, text='Loading...',
                                 fg='#6b7d8f', font=('Segoe UI', 9))
        self.thumb_label.pack(expand=True, fill='both')

        info = Frame(top, bg=self.BG)
        info.pack(side='left', fill='both', expand=True)

        name_row = Frame(info, bg=self.BG)
        name_row.pack(fill='x', pady=(0, 4))
        Label(name_row, text=type_label, bg=type_color, fg='#ffffff',
              font=('Segoe UI', 8, 'bold'), padx=6, pady=2).pack(side='left', padx=(0, 6))
        rating = var_info.get('rating', 0)
        author_favorite = bool(var_info.get('author_favorite'))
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
            Label(name_row, text=badge_text, bg=badge_color, fg='#ffffff',
                  font=('Segoe UI', 8, 'bold'), padx=7, pady=2).pack(side='left', padx=(0, 6))
        name_label = Label(name_row, text=var_info.get('name', 'N/A'), bg=self.BG,
                           fg='#ffffff', font=('Segoe UI', 12, 'bold'),
                           anchor='w', justify='left', wraplength=self._wrap_width)
        name_label.pack(side='left', fill='x', expand=True)

        dependencies = var_info.get('dependencies', []) or []
        missing = [d for d in dependencies
                   if isinstance(d, dict) and not d.get('exists')]
        if missing:
            Label(info, text=f'⚠ {len(missing)} 个依赖缺失',
                  bg=self.BG, fg='#e74c3c', font=('Segoe UI', 9, 'bold'),
                  anchor='w').pack(fill='x', pady=(0, 4))

        creator = var_info.get('creator', 'N/A')
        package = var_info.get('package_name', '')
        version = ''
        if var_info.get('name', '').count('.') >= 2:
            version = var_info['name'].rsplit('.', 1)[-1]
        size_text = self._format_file_size(var_info.get('file_size') or 0)
        modified = var_info.get('modified_at')
        modified_text = modified.strftime('%Y-%m-%d %H:%M') if hasattr(modified, 'strftime') \
            else (str(modified) if modified else 'N/A')
        imported = (import_record or {}).get('timestamp') or '（未跟踪）'
        path_text = var_file_path or var_info.get('file_path') or 'N/A'

        self._field(info, '创建者', creator)
        self._field(info, '包名', package or 'N/A')
        self._field(info, '版本', version or 'N/A')
        self._field(info, '大小', size_text)
        self._field(info, '修改时间', modified_text)
        self._field(info, '导入时间', imported)
        self._field(info, '文件路径', path_text, mono=True, color='#8fa3b8')

        actions = Frame(info, bg=self.BG)
        actions.pack(fill='x', pady=(6, 0))
        if self.on_open_folder and path_text and path_text != 'N/A':
            self._action_button(actions, '📂 打开目录',
                                lambda: self.on_open_folder(path_text), '#3498db')
        if self.on_copy:
            self._action_button(actions, '复制包名',
                                lambda: self.on_copy(var_info.get('name', '')), '#5d6d7e')
            self._action_button(actions, '复制路径',
                                lambda: self.on_copy(path_text), '#5d6d7e')

        # ---- 收藏与评分 ----
        if self.on_rate and var_info.get('rating') is not None:
            rating = var_info.get('rating', 0)
            rating_labels = {2: '❤ 已收藏', 1: '👍 喜欢', -1: '👎 不喜欢', 0: '未评分'}
            rate_section = self._section('⭐ 收藏与评分', rating_labels.get(rating, '未评分'))
            rate_row = Frame(rate_section, bg=self.BG)
            rate_row.pack(fill='x', pady=(4, 0))
            for label, value, color in (
                    ('❤ 收藏', 2, '#2ecc71'),
                    ('👍 喜欢', 1, '#4a9eff'),
                    ('👎 不喜欢', -1, '#e67e22'),
                    ('清除评分', 0, '#5d6d7e')):
                self._action_button(rate_row, label,
                                    lambda v=value: self.on_rate(v), color)
            Label(rate_section,
                  text='评分会汇总到「📦 源包」窗口，用于建议哪些 zip 可以清理。',
                  bg=self.BG, fg='#6b7d8f', font=('Segoe UI', 8),
                  anchor='w', justify='left', wraplength=self._wrap_width).pack(fill='x', pady=(4, 0))

            author = var_info.get('author') or ''
            if author and self.on_toggle_author:
                author_row = Frame(rate_section, bg=self.BG)
                author_row.pack(fill='x', pady=(6, 0))
                favorite = bool(var_info.get('author_favorite'))
                Label(author_row, text=f'作者：{author}', bg=self.BG,
                      fg='#a0b4c8', font=('Segoe UI', 9)).pack(side='left')
                self._action_button(
                    author_row,
                    '💔 取消喜欢作者' if favorite else '❤ 喜欢作者',
                    lambda: self.on_toggle_author(author),
                    '#2ecc71' if favorite else '#5d6d7e')
                Label(rate_section,
                      text='喜欢作者后，该作者的所有作品都会进入收藏清单，源包建议保留；'
                           '仍需你手动选择才能删除。',
                      bg=self.BG, fg='#6b7d8f', font=('Segoe UI', 8),
                      anchor='w', justify='left', wraplength=self._wrap_width).pack(fill='x', pady=(2, 0))

        # ---- 依赖 ----
        dep_section = self._section('📦 依赖', f'{len(dependencies)} 个'
                                    + (f' · {len(missing)} 缺失' if missing else ''))
        if dependency_details:
            for dep in dependency_details[:300]:
                exists = dep.get('exists')
                resolved = dep.get('resolved') or ''
                dep_name = dep.get('name', '')
                tail = ''
                if resolved and resolved.lower() != dep_name.lower():
                    tail = f' → {resolved}'
                self._row(dep_section, '✓' if exists else '✗',
                          f'{dep_name}{tail}',
                          '#2ecc71' if exists else '#e74c3c',
                          small='' if exists else '缺失',
                          clickable=bool(self.on_open_var),
                          command=(lambda n=(resolved or dep_name): self.on_open_var(n)))
            if len(dependency_details) > 300:
                Label(dep_section, text=f'... 还有 {len(dependency_details) - 300} 个',
                      bg=self.BG_CARD, fg='#6b7d8f', font=('Segoe UI', 8),
                      anchor='w').pack(fill='x', padx=8, pady=2)
        else:
            Label(dep_section, text='（无）', bg=self.BG_CARD, fg='#6b7d8f',
                  font=('Segoe UI', 9), anchor='w').pack(fill='x', padx=8, pady=4)

        # ---- 被依赖 ----
        dependent_section = self._section('🔗 被依赖', f'{len(dependent_details or [])} 个')
        if dependent_details:
            for item in dependent_details[:200]:
                dep_name = item.get('name', '')
                creator_text = item.get('creator', '')
                self._row(dependent_section, '←', dep_name,
                          '#8fa3b8', small=f'by {creator_text}' if creator_text else '',
                          clickable=bool(self.on_open_var),
                          command=(lambda n=dep_name: self.on_open_var(n)))
        else:
            Label(dependent_section, text='（没有其他 Var 依赖它）', bg=self.BG_CARD,
                  fg='#6b7d8f', font=('Segoe UI', 9), anchor='w').pack(fill='x', padx=8, pady=4)

        # ---- 内容级引用 ----
        ref_section = self._section('🔍 内容级引用',
                                    f'{len(content_refs or [])} 条（场景/预设里的 UID）')
        if content_refs:
            grouped = {}
            for dependee, source in content_refs:
                grouped.setdefault(dependee, []).append(source)
            for dependee, sources in list(grouped.items())[:120]:
                self._row(ref_section, '•', dependee, '#a0b4c8',
                          small=f'{len(sources)} 处',
                          clickable=bool(self.on_open_var),
                          command=(lambda n=dependee: self.on_open_var(n)))
            if len(grouped) > 120:
                Label(ref_section, text=f'... 还有 {len(grouped) - 120} 个',
                      bg=self.BG_CARD, fg='#6b7d8f', font=('Segoe UI', 8),
                      anchor='w').pack(fill='x', padx=8, pady=2)
        else:
            Label(ref_section, text='（无；或尚未完成内容级深度检查）', bg=self.BG_CARD,
                  fg='#6b7d8f', font=('Segoe UI', 9), anchor='w').pack(fill='x', padx=8, pady=4)

        # ---- 增量依赖（导入时新增的） ----
        incr = (import_record or {}).get('incremental_deps') or []
        if incr:
            incr_section = self._section('📥 本次导入新增依赖', f'{len(incr)} 个')
            for dep in incr[:200]:
                self._row(incr_section, '+', str(dep), '#f39c12')

        # ---- 批次 ----
        if batch_id and batch_var_count > 0:
            batch_section = self._section('🗂 导入批次', f'{batch_var_count} 个 var')
            Label(batch_section, text=batch_id, bg=self.BG_CARD, fg='#f39c12',
                  font=('Consolas', 9), anchor='w', wraplength=self._wrap_width).pack(
                fill='x', padx=8, pady=(4, 2))
            btn_row = Frame(batch_section, bg=self.BG_CARD)
            btn_row.pack(fill='x', padx=8, pady=(0, 6))
            view_btn = self._action_button(btn_row, '查看导入包',
                                           self._on_view_batch_click, '#3498db')
            delete_btn = self._action_button(btn_row, '溯源删除',
                                             self._on_batch_delete_click, '#e74c3c')
            _Tooltip(view_btn, '查看此批次导入的所有 Var 文件详情')
            _Tooltip(delete_btn, '按导入批次删除：撤销本次导入，保护被其他场景引用的 Var')

        # 底部留白
        Frame(self.body, bg=self.BG, height=14).pack(fill='x')
        self._load_thumbnail(thumb_path, var_file_path)

    # ------------------------------------------------------------------
    def _format_file_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return 'N/A'
        value = float(size_bytes)
        for unit in ['B', 'KB', 'MB', 'GB']:
            if value < 1024:
                return f'{value:.1f} {unit}'
            value /= 1024
        return f'{value:.2f} TB'

    def _load_thumbnail(self, path: str = None, var_file_path: str = None):
        if not hasattr(self, 'thumb_label'):
            return
        cover_data = None
        if var_file_path and os.path.exists(var_file_path):
            try:
                import zipfile
                with zipfile.ZipFile(var_file_path, 'r') as zf:
                    for name in zf.namelist():
                        lower = name.lower()
                        if 'saves/scene/' in lower and lower.endswith(('.jpg', '.jpeg', '.png')):
                            cover_data = zf.read(name)
                            break
            except Exception:
                pass

        try:
            from PIL import Image, ImageTk
        except ImportError:
            self.thumb_label.config(text='无图片')
            return

        source = None
        if cover_data:
            key = var_file_path
            source = cover_data
        elif path and os.path.exists(path):
            key = path
            source = path
        else:
            self.thumb_label.config(image='', text='无图片')
            return

        try:
            if key in self.thumbnail_cache:
                photo = self.thumbnail_cache[key]
            else:
                import io
                if isinstance(source, bytes):
                    img = Image.open(io.BytesIO(source))
                else:
                    img = Image.open(source)
                img.thumbnail((self.thumb_size, self.thumb_size))
                photo = ImageTk.PhotoImage(img)
                self.thumbnail_cache[key] = photo
            self.thumb_label.config(image=photo, text='')
            self.thumb_label.image = photo
        except Exception:
            self.thumb_label.config(image='', text='无图片')

    def _on_batch_delete_click(self):
        if self.on_batch_delete and self._current_batch_id:
            self.on_batch_delete(self._current_batch_id)

    def _on_view_batch_click(self):
        if self.on_view_batch and self._current_batch_id:
            self.on_view_batch(self._current_batch_id)

    def clear(self):
        self._current_batch_id = None
        self._show_placeholder()
