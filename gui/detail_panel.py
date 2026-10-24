import os
from tkinter import Frame, Label, Text, Scrollbar, Toplevel


class _Tooltip:
    """ponytail: 最小悬浮提示，tkinter 没有原生的"""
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
    def __init__(self, parent, thumb_size: int = 200, on_batch_delete=None, on_view_batch=None):
        super().__init__(parent, bg='#2d3f54')
        self.thumb_size = thumb_size
        self.thumbnail_cache = {}
        self.on_batch_delete = on_batch_delete
        self.on_view_batch = on_view_batch
        self._current_batch_id: str = None
        self._setup_ui()

    def _setup_ui(self):
        self.columnconfigure(0, weight=1)

        top_section = Frame(self, bg='#2d3f54')
        top_section.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        top_section.columnconfigure(0, weight=1)
        top_section.columnconfigure(1, weight=1)

        self.thumb_frame = Frame(top_section, bg='#243447', width=self.thumb_size, height=self.thumb_size)
        self.thumb_frame.grid(row=0, column=0, padx=(0, 15), sticky='n')
        self.thumb_frame.grid_propagate(False)

        self.thumb_label = Label(self.thumb_frame, bg='#243447', text='无图片',
                                  fg='#a0b4c8', font=('Segoe UI', 10))
        self.thumb_label.pack(expand=True, fill='both')

        info_frame = Frame(top_section, bg='#2d3f54')
        info_frame.grid(row=0, column=1, sticky='nsew')
        info_frame.columnconfigure(0, weight=1)

        self.name_label = Label(info_frame, text='名称:', bg='#2d3f54',
                                fg='#ffffff', font=('Segoe UI', 12, 'bold'), anchor='w')
        self.name_label.grid(row=0, column=0, sticky='ew', pady=(0, 6))

        self.creator_label = Label(info_frame, text='创建者:', bg='#2d3f54',
                                   fg='#a0b4c8', font=('Segoe UI', 10), anchor='w')
        self.creator_label.grid(row=1, column=0, sticky='ew', pady=(0, 4))

        self.package_label = Label(info_frame, text='包名:', bg='#2d3f54',
                                   fg='#a0b4c8', font=('Segoe UI', 10), anchor='w')
        self.package_label.grid(row=2, column=0, sticky='ew', pady=(0, 4))

        self.file_size_label = Label(info_frame, text='文件大小:', bg='#2d3f54',
                                    fg='#a0b4c8', font=('Segoe UI', 10), anchor='w')
        self.file_size_label.grid(row=3, column=0, sticky='ew', pady=(0, 4))

        self.modified_label = Label(info_frame, text='修改时间:', bg='#2d3f54',
                                    fg='#a0b4c8', font=('Segoe UI', 10), anchor='w')
        self.modified_label.grid(row=4, column=0, sticky='ew', pady=(0, 4))

        self.import_time_label = Label(info_frame, text='导入时间:', bg='#2d3f54',
                                       fg='#a0b4c8', font=('Segoe UI', 10), anchor='w')
        self.import_time_label.grid(row=5, column=0, sticky='ew', pady=(0, 4))

        # 批次信息行（默认隐藏）
        self.batch_frame = Frame(info_frame, bg='#2d3f54')
        self.batch_frame.grid(row=6, column=0, sticky='ew', pady=(6, 0))
        self.batch_frame.columnconfigure(0, weight=1)

        self.batch_label = Label(self.batch_frame, text='', bg='#2d3f54',
                                  fg='#f39c12', font=('Segoe UI', 9, 'bold'), anchor='w')
        self.batch_label.pack(side='left')

        self.batch_view_btn = Label(self.batch_frame, text='查看导入包',
                                     bg='#3498db', fg='#ffffff',
                                     font=('Segoe UI', 8, 'bold'),
                                     padx=8, pady=2, cursor='hand1')
        self.batch_view_btn.bind('<Button-1>', lambda e: self._on_view_batch_click())
        self.batch_view_btn.bind('<Enter>', lambda e: self.batch_view_btn.configure(bg='#2980b9'))
        self.batch_view_btn.bind('<Leave>', lambda e: self.batch_view_btn.configure(bg='#3498db'))

        self.batch_delete_btn = Label(self.batch_frame, text='溯源删除',
                                       bg='#e74c3c', fg='#ffffff',
                                       font=('Segoe UI', 8, 'bold'),
                                       padx=8, pady=2, cursor='hand1')
        self.batch_delete_btn.bind('<Button-1>', lambda e: self._on_batch_delete_click())
        self.batch_delete_btn.bind('<Enter>', lambda e: self.batch_delete_btn.configure(bg='#c0392b'))
        self.batch_delete_btn.bind('<Leave>', lambda e: self.batch_delete_btn.configure(bg='#e74c3c'))

        _Tooltip(self.batch_view_btn, '查看此批次导入的所有 Var 文件详情')
        _Tooltip(self.batch_delete_btn, '按导入批次删除：撤销本次导入的所有 Var 文件，保护被其他场景引用的 Var')

        self.batch_frame.grid_remove()  # 默认隐藏

        deps_section = Frame(self, bg='#2d3f54')
        deps_section.grid(row=1, column=0, sticky='nsew', pady=(5, 0))
        deps_section.columnconfigure(0, weight=1)
        deps_section.rowconfigure(1, weight=1)

        deps_label = Label(deps_section, text='📦 依赖', bg='#2d3f54',
                          fg='#ffffff', font=('Segoe UI', 10, 'bold'), anchor='w')
        deps_label.grid(row=0, column=0, sticky='ew', pady=(0, 5))

        deps_container = Frame(deps_section, bg='#243447')
        deps_container.grid(row=1, column=0, sticky='nsew', pady=(0, 5))
        deps_container.columnconfigure(0, weight=1)
        deps_container.rowconfigure(0, weight=1)

        self.deps_scroll_y = Scrollbar(deps_container, orient='vertical')
        self.deps_scroll_y.grid(row=0, column=1, sticky='ns')

        self.deps_scroll_x = Scrollbar(deps_container, orient='horizontal')
        self.deps_scroll_x.grid(row=1, column=0, sticky='ew')

        self.deps_text = Text(deps_container, height=5, font=('Consolas', 9),
                              yscrollcommand=self.deps_scroll_y.set,
                              xscrollcommand=self.deps_scroll_x.set,
                              state='disabled', bg='#1a2634', fg='#a0b4c8',
                              relief='flat', bd=0)
        self.deps_text.grid(row=0, column=0, sticky='nsew')

        self.deps_scroll_y.config(command=self.deps_text.yview)
        self.deps_scroll_x.config(command=self.deps_text.xview)

        incr_label = Label(deps_section, text='📥 增量依赖', bg='#2d3f54',
                          fg='#ffffff', font=('Segoe UI', 10, 'bold'), anchor='w')
        incr_label.grid(row=2, column=0, sticky='ew', pady=(8, 5))

        incr_container = Frame(deps_section, bg='#243447')
        incr_container.grid(row=3, column=0, sticky='nsew', pady=(0, 5))
        incr_container.columnconfigure(0, weight=1)
        incr_container.rowconfigure(0, weight=1)

        self.incr_scroll_y = Scrollbar(incr_container, orient='vertical')
        self.incr_scroll_y.grid(row=0, column=1, sticky='ns')

        self.incr_scroll_x = Scrollbar(incr_container, orient='horizontal')
        self.incr_scroll_x.grid(row=1, column=0, sticky='ew')

        self.incr_text = Text(incr_container, height=3, font=('Consolas', 9),
                               yscrollcommand=self.incr_scroll_y.set,
                               xscrollcommand=self.incr_scroll_x.set,
                               state='disabled', bg='#1a2634', fg='#a0b4c8',
                               relief='flat', bd=0)
        self.incr_text.grid(row=0, column=0, sticky='nsew')

        self.incr_scroll_y.config(command=self.incr_text.yview)
        self.incr_scroll_x.config(command=self.incr_text.xview)

    def show(self, var_info: dict, import_record: dict = None, thumb_path: str = None,
             var_file_path: str = None, batch_id: str = None, batch_var_count: int = 0):
        self._current_batch_id = batch_id
        var_type = var_info.get('var_type', None)
        type_label = self._var_type_label(var_type)
        self.name_label.config(text=f"📦 [{type_label}] {var_info.get('name', 'N/A')}")
        self.creator_label.config(text=f"👤 创建者: {var_info.get('creator', 'N/A')}")

        package_name = var_info.get('package_name', '')
        self.package_label.config(text=f"📁 包名: {package_name if package_name else 'N/A'}")

        file_size = var_info.get('file_size', 0)
        if file_size is not None and file_size > 0:
            size_str = self._format_file_size(file_size)
        else:
            size_str = 'N/A'
        self.file_size_label.config(text=f"💾 大小: {size_str}")

        modified_at = var_info.get('modified_at')
        if modified_at is not None:
            if hasattr(modified_at, 'strftime'):
                modified_str = modified_at.strftime('%Y-%m-%d %H:%M:%S')
            else:
                modified_str = str(modified_at)
        else:
            modified_str = 'N/A'
        self.modified_label.config(text=f"📅 修改时间: {modified_str}")

        if import_record:
            self.import_time_label.config(text=f"📥 导入时间: {import_record.get('timestamp') or 'N/A'}")
            incr_deps = import_record.get('incremental_deps', [])
            if incr_deps:
                self.incr_text.config(state='normal')
                self.incr_text.delete('1.0', 'end')
                for dep in incr_deps:
                    self.incr_text.insert('end', f"  + {dep}\n")
                self.incr_text.config(state='disabled')
            else:
                self.incr_text.config(state='normal')
                self.incr_text.delete('1.0', 'end')
                self.incr_text.insert('end', "  （无）")
                self.incr_text.config(state='disabled')
        else:
            self.import_time_label.config(text="📥 导入时间: （未跟踪）")
            self.incr_text.config(state='normal')
            self.incr_text.delete('1.0', 'end')
            self.incr_text.insert('end', "  （未跟踪）")
            self.incr_text.config(state='disabled')

        # 批次信息
        if batch_id and batch_var_count > 0:
            short_id = batch_id[:10] + '...' if len(batch_id) > 13 else batch_id
            self.batch_label.config(text=f"📦 资料包批次: {short_id} ({batch_var_count} 个 var)")
            self.batch_view_btn.pack(side='right', padx=(0, 4))
            self.batch_delete_btn.pack(side='right')
            self.batch_frame.grid()
        else:
            self.batch_frame.grid_remove()

        deps = var_info.get('dependencies', [])
        if deps:
            self.deps_text.config(state='normal')
            self.deps_text.delete('1.0', 'end')
            for dep in deps:
                self.deps_text.insert('end', f"  - {dep}\n")
            self.deps_text.config(state='disabled')
        else:
            self.deps_text.config(state='normal')
            self.deps_text.delete('1.0', 'end')
            self.deps_text.insert('end', "  （无）")
            self.deps_text.config(state='disabled')

        self.thumb_label.config(image='', text='Loading...')
        self.thumbnail_cache.clear()
        self._load_thumbnail(thumb_path, var_file_path)

    def _format_file_size(self, size_bytes: int) -> str:
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"

    def _load_thumbnail(self, path: str = None, var_file_path: str = None):
        if not hasattr(self, 'thumb_label'):
            return

        thumb_path = path
        cover_data = None

        if var_file_path and os.path.exists(var_file_path):
            try:
                import zipfile
                with zipfile.ZipFile(var_file_path, 'r') as zf:
                    for name in zf.namelist():
                        name_lower = name.lower()
                        if 'saves/scene/' in name_lower and name_lower.endswith(('.jpg', '.jpeg', '.png')):
                            cover_data = zf.read(name)
                            break
            except Exception:
                pass

        if not cover_data and thumb_path and os.path.exists(thumb_path):
            try:
                from PIL import Image, ImageTk
                if thumb_path in self.thumbnail_cache:
                    photo = self.thumbnail_cache[thumb_path]
                else:
                    img = Image.open(thumb_path)
                    aspect = img.width / img.height
                    if aspect > 1:
                        new_w = self.thumb_size
                        new_h = int(self.thumb_size / aspect)
                    else:
                        new_h = self.thumb_size
                        new_w = int(self.thumb_size * aspect)
                    img = img.resize((new_w, new_h))
                    photo = ImageTk.PhotoImage(img)
                    self.thumbnail_cache[thumb_path] = photo
                self.thumb_label.config(image=photo, text='')
                self.thumb_label.image = photo
                return
            except Exception:
                pass

        if cover_data:
            try:
                import io
                from PIL import Image, ImageTk
                cache_key = var_file_path
                if cache_key in self.thumbnail_cache:
                    photo = self.thumbnail_cache[cache_key]
                else:
                    img = Image.open(io.BytesIO(cover_data))
                    aspect = img.width / img.height
                    if aspect > 1:
                        new_w = self.thumb_size
                        new_h = int(self.thumb_size / aspect)
                    else:
                        new_h = self.thumb_size
                        new_w = int(self.thumb_size * aspect)
                    img = img.resize((new_w, new_h))
                    photo = ImageTk.PhotoImage(img)
                    self.thumbnail_cache[cache_key] = photo
                self.thumb_label.config(image=photo, text='')
                self.thumb_label.image = photo
            except Exception:
                self.thumb_label.config(image='', text='无图片')
        else:
            self.thumb_label.config(image='', text='无图片')

    def _var_type_label(self, var_type) -> str:
        if var_type is None:
            return "?"
        if hasattr(var_type, 'value'):
            vt = var_type.value
        else:
            vt = str(var_type)
        labels = {
            'scene': '场景/人物',
            'clothing': '服装',
            'hair': '头发',
            'morph': '变形',
            'plugin': '插件',
            'texture': '贴图',
            'asset': '资产',
            'pose': '姿势',
            'unknown': '其他',
        }
        return labels.get(vt, vt)

    def clear(self):
        self.name_label.config(text='名称:')
        self.creator_label.config(text='创建者:')
        self.package_label.config(text='包名:')
        self.file_size_label.config(text='文件大小:')
        self.modified_label.config(text='修改时间:')
        self.import_time_label.config(text='导入时间:')
        self.deps_text.config(state='normal')
        self.deps_text.delete('1.0', 'end')
        self.deps_text.config(state='disabled')
        self.incr_text.config(state='normal')
        self.incr_text.delete('1.0', 'end')
        self.incr_text.config(state='disabled')
        self.thumb_label.config(image='', text='无图片')
        self.thumbnail_cache.clear()
        self.batch_frame.grid_remove()
        self._current_batch_id = None

    def _on_batch_delete_click(self):
        if self.on_batch_delete and self._current_batch_id:
            self.on_batch_delete(self._current_batch_id)

    def _on_view_batch_click(self):
        if self.on_view_batch and self._current_batch_id:
            self.on_view_batch(self._current_batch_id)