import tkinter as tk
from tkinter import Frame, Label, Text, Scrollbar


class DeleteConfirmDialog:
    def __init__(self, parent, var_name: str, var_info: dict, deletable_deps: list,
                 protected_deps: list, protected_with_dependents: dict,
                 on_confirm=None, on_cancel=None,
                 batch_id: str = None, batch_vars: list = None,
                 content_coverage: tuple = None, reclaim_bytes: int = 0):
        self.parent = parent
        self.var_name = var_name
        self.var_info = var_info
        self.deletable_deps = deletable_deps
        self.protected_deps = protected_deps
        self.protected_with_dependents = protected_with_dependents
        self.content_coverage = content_coverage
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.result = False
        self.batch_id = batch_id
        self.batch_vars = batch_vars or []
        self.reclaim_bytes = reclaim_bytes or 0

        self.colors = {
            'bg_primary': '#1a2634',
            'bg_secondary': '#243447',
            'bg_card': '#2d3f54',
            'accent_blue': '#4a9eff',
            'accent_red': '#e74c3c',
            'accent_green': '#2ecc71',
            'accent_orange': '#f39c12',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
            'text_muted': '#6b7d8f',
            'warning_bg': '#3d1515',
            'warning_border': '#e74c3c',
        }

        self.dialog = tk.Toplevel(parent)
        self.dialog.title("删除确认")
        self.dialog.geometry("700x600")
        self.dialog.resizable(True, True)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=self.colors['bg_primary'])

        # 窗口居中
        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = 700, 600
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self._create_widgets()
        self._populate_data()

    def _create_widgets(self):
        self.dialog.columnconfigure(0, weight=1)
        self.dialog.rowconfigure(2, weight=1)

        # === 预计释放空间（醒目横幅） ===
        self.space_frame = Frame(self.dialog, bg='#12301f',
                                 highlightbackground=self.colors['accent_green'],
                                 highlightthickness=1)
        self.space_frame.grid(row=0, column=0, sticky='ew', padx=15, pady=(15, 0))
        self.space_label = Label(
            self.space_frame, text="", bg='#12301f', fg=self.colors['accent_green'],
            font=('Segoe UI', 13, 'bold'), justify='left', anchor='w')
        self.space_label.pack(fill='x', padx=14, pady=9)

        # === 顶部警告横幅 (有受保护依赖时显示) ===
        self.warning_frame = Frame(self.dialog, bg=self.colors['warning_bg'],
                                   highlightbackground=self.colors['warning_border'],
                                   highlightthickness=1)
        self.warning_frame.grid(row=1, column=0, sticky='ew', padx=15, pady=(8, 0))

        self.warning_label = Label(
            self.warning_frame,
            text="",
            bg=self.colors['warning_bg'], fg=self.colors['accent_red'],
            font=('Segoe UI', 10, 'bold'),
            justify='left', wraplength=640
        )
        self.warning_label.pack(fill='x', padx=15, pady=12)

        # === 主内容 ===
        content_frame = Frame(self.dialog, bg=self.colors['bg_primary'])
        content_frame.grid(row=2, column=0, sticky='nsew', padx=15, pady=(10, 10))
        content_frame.columnconfigure(0, weight=1)
        content_frame.rowconfigure(0, weight=1)

        text_frame = Frame(content_frame, bg=self.colors['bg_secondary'])
        text_frame.grid(row=0, column=0, sticky='nsew')
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        scroll_y = Scrollbar(text_frame, orient='vertical')
        scroll_y.grid(row=0, column=1, sticky='ns')

        scroll_x = Scrollbar(text_frame, orient='horizontal')
        scroll_x.grid(row=1, column=0, sticky='ew')

        self.info_text = Text(text_frame, font=('Consolas', 10),
                              bg=self.colors['bg_secondary'], fg=self.colors['text_primary'],
                              yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set,
                              wrap='none', relief='flat', bd=0, padx=10, pady=10)
        self.info_text.grid(row=0, column=0, sticky='nsew')
        scroll_y.config(command=self.info_text.yview)
        scroll_x.config(command=self.info_text.xview)

        # === 底部按钮 ===
        bottom_frame = Frame(self.dialog, bg=self.colors['bg_primary'])
        bottom_frame.grid(row=3, column=0, sticky='ew', padx=15, pady=(0, 15))

        # 左侧提示
        self.bottom_hint = Label(
            bottom_frame, text="",
            bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
            font=('Segoe UI', 9)
        )
        self.bottom_hint.pack(side='left', pady=(0, 5))

        btn_frame = Frame(bottom_frame, bg=self.colors['bg_primary'])
        btn_frame.pack(side='right')

        self.confirm_btn = self._make_btn(btn_frame, "确认删除", self._do_confirm,
                                          self.colors['accent_red'], wide=True)
        self.confirm_btn.pack(side='left', padx=5)

        self._make_btn(btn_frame, "取消", self._do_cancel,
                       self.colors['bg_card'], wide=True).pack(side='left', padx=5)

    def _make_btn(self, parent, text, command, color, wide=False):
        btn = Label(parent, text=text, bg=color, fg=self.colors['text_primary'],
                    font=('Segoe UI', 10, 'bold' if wide else 'normal'),
                    padx=15 if wide else 10, pady=8, cursor='hand1')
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

    def _populate_data(self):
        info = self.var_info
        deps = info.get('dependencies', []) if info else []
        dependents = info.get('dependents', []) if info else []

        size_text = self._format_size(self.reclaim_bytes)
        if self.reclaim_bytes:
            self.space_label.config(text=f"💾 预计释放磁盘空间：{size_text}")
        else:
            self.space_label.config(text="💾 预计释放磁盘空间：0 B（仅清理数据库记录）")
        self.confirm_btn.config(text=f"确认删除（释放 {size_text}）")

        # 判断是否有受保护的依赖
        has_protected = len(self.protected_deps) > 0
        has_dependents = len(dependents) > 0

        # === 顶部警告 ===
        warnings = []
        if self.content_coverage:
            scanned, total = self.content_coverage
            if total and scanned < total:
                warnings.append(
                    f"🔍 内容级深度检查尚未完成（{scanned}/{total}），"
                    f"场景/预设里的 UID 引用可能漏检")
        if has_dependents:
            dep_names = [d.get('name', '?') for d in dependents]
            warnings.append(f"⚠ 该 Var 被 {len(dependents)} 个其他 Var 依赖，删除将导致它们无法正常工作！")
            warnings.append(f"   依赖者: {', '.join(dep_names[:5])}")
            if len(dep_names) > 5:
                warnings.append(f"            ... 及其他 {len(dep_names) - 5} 个")

        if has_protected:
            warnings.append(f"🔒 该 Var 的 {len(self.protected_deps)} 个依赖被其他 Var 共用，将被保留（不删除）")
            for dep in self.protected_deps[:3]:
                dep_dependents = self.protected_with_dependents.get(dep, [])
                dep_dependents_clean = [d for d in dep_dependents if d != self.var_name]
                warnings.append(f"   • {dep} 还被 {', '.join(dep_dependents_clean[:3])} 依赖")
            if len(self.protected_deps) > 3:
                warnings.append(f"   ... 及其他 {len(self.protected_deps) - 3} 个")

        if warnings:
            self.warning_label.config(text='\n'.join(warnings))
            self.warning_frame.grid()
        else:
            self.warning_frame.grid_remove()

        # === 详情文本 ===
        lines = []
        lines.append("═══ 待删除的主 Var ═══")
        if info:
            lines.append(f"  名称: {info.get('name', 'N/A')}")
            lines.append(f"  创建者: {info.get('creator', 'N/A')}")
            lines.append(f"  包名: {info.get('package_name', 'N/A')}")
            if info.get('file_size'):
                lines.append(f"  文件大小: {self._format_size(info.get('file_size', 0))}")
        else:
            lines.append(f"  {self.var_name} (无详细信息)")

        lines.append("")
        lines.append(f"═══ 直接依赖 ({len(deps)} 个) ═══")

        if deps:
            deletable_names = set(d.lower() for d in self.deletable_deps)
            for dep in deps:
                name = dep.get('name', 'N/A')
                creator = dep.get('creator', 'Unknown')
                exists = dep.get('exists', False)
                if name.lower() in deletable_names:
                    lines.append(f"  ✓ {name} — 将删除")
                else:
                    lines.append(f"  ✗ {name} — 受保护，保留")
        else:
            lines.append("  （无依赖）")

        lines.append("")
        lines.append(f"═══ 被依赖关系 ({len(dependents)} 个) ═══")

        if dependents:
            lines.append("  ⚠ 以下 Var 依赖当前 Var：")
            for dep in dependents:
                name = dep.get('name', 'N/A')
                creator = dep.get('creator', 'Unknown')
                lines.append(f"    ← {name} (by {creator})")
        else:
            lines.append("  （无其他 Var 依赖该 Var）")

        lines.append("")
        lines.append(f"═══ 同批次关联 ({len(self.batch_vars)} 个) ═══")

        if self.batch_vars:
            lines.append("  以下 Var 与此 Var 属于同一次导入的资料包：")
            for bv in self.batch_vars:
                lines.append(f"    • {bv}")
            lines.append("  （删除后它们可能成为孤立包，建议一并检查）")
        else:
            lines.append("  （无批次关联信息）")

        lines.append("")
        lines.append("═══ 删除汇总 ═══")
        lines.append(f"  预计释放磁盘空间: {size_text}")
        lines.append("  （主 Var + 将删除的独立依赖；受保护依赖保留，不计入）")
        lines.append(f"  将删除主 Var: {self.var_name}")
        lines.append(f"  将删除独立依赖: {len(self.deletable_deps)} 个")
        if self.deletable_deps:
            for d in self.deletable_deps:
                lines.append(f"    ✓ {d}")
        lines.append(f"  受保护依赖（不删除）: {len(self.protected_deps)} 个")
        if self.protected_deps:
            for dep in self.protected_deps:
                dependents_list = self.protected_with_dependents.get(dep, [])
                external = [d for d in dependents_list if d != self.var_name]
                lines.append(f"    ✗ {dep}")
                if external:
                    lines.append(f"      被依赖: {', '.join(external)}")

        # 渲染文本
        self.info_text.config(state='normal')
        self.info_text.delete('1.0', 'end')

        for line in lines:
            if '═══' in line:
                self.info_text.insert('end', line + '\n', 'header')
            elif line.startswith('  ✓') or line.startswith('    ✓'):
                self.info_text.insert('end', line + '\n', 'green')
            elif line.startswith('  ✗') or line.startswith('    ✗') or '⚠' in line:
                self.info_text.insert('end', line + '\n', 'red')
            elif line.startswith('  ←'):
                self.info_text.insert('end', line + '\n', 'orange')
            else:
                self.info_text.insert('end', line + '\n', 'normal')

        self.info_text.tag_config('header', foreground='#4a9eff', font=('Consolas', 10, 'bold'))
        self.info_text.tag_config('green', foreground='#2ecc71')
        self.info_text.tag_config('red', foreground='#e74c3c')
        self.info_text.tag_config('orange', foreground='#f39c12')
        self.info_text.tag_config('normal', foreground=self.colors['text_primary'])

        self.info_text.config(state='disabled')

        # 底部提示
        if has_protected and has_dependents:
            self.bottom_hint.config(
                text="⚠ 该 Var 既有依赖者，又有受保护的依赖 — 请仔细确认后三思而行",
                fg=self.colors['accent_red'])
        elif has_protected:
            self.bottom_hint.config(
                text="🔒 部分依赖被其他 Var 共用，将被保留",
                fg=self.colors['accent_orange'])
        elif has_dependents:
            self.bottom_hint.config(
                text="⚠ 该 Var 被其他 Var 依赖 — 删除前请三思！",
                fg=self.colors['accent_red'])
        else:
            self.bottom_hint.config(
                text="✓ 该 Var 无外部依赖，可安全删除",
                fg=self.colors['accent_green'])

    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"

    def _do_confirm(self):
        self.result = True
        self.dialog.destroy()
        if self.on_confirm:
            self.on_confirm()

    def _do_cancel(self):
        self.result = False
        self.dialog.destroy()
        if self.on_cancel:
            self.on_cancel()

    def show(self):
        self.dialog.wait_window()
        return self.result


class BatchDeleteConfirmDialog:
    """批次删除确认对话框 — 显示批次内所有 var 的删除/保护情况"""

    def __init__(self, parent, plan, on_confirm=None, on_cancel=None, reclaim_bytes: int = 0):
        """
        plan: BatchDeletionPlan
        """
        self.parent = parent
        self.plan = plan
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.reclaim_bytes = reclaim_bytes or 0
        self.result = False

        self.colors = {
            'bg_primary': '#1a2634',
            'bg_secondary': '#243447',
            'bg_card': '#2d3f54',
            'accent_blue': '#4a9eff',
            'accent_red': '#e74c3c',
            'accent_green': '#2ecc71',
            'accent_orange': '#f39c12',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
            'text_muted': '#6b7d8f',
            'warning_bg': '#3d1515',
            'warning_border': '#e74c3c',
        }

        self.dialog = tk.Toplevel(parent)
        self.dialog.title("溯源资料包删除确认")
        self.dialog.geometry("700x600")
        self.dialog.resizable(True, True)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=self.colors['bg_primary'])

        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = 700, 600
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self._create_widgets()
        self._populate_data()

    def _create_widgets(self):
        self.dialog.columnconfigure(0, weight=1)
        self.dialog.rowconfigure(2, weight=1)

        # 预计释放空间（醒目横幅）
        self.space_frame = Frame(self.dialog, bg='#12301f',
                                 highlightbackground=self.colors['accent_green'],
                                 highlightthickness=1)
        self.space_frame.grid(row=0, column=0, sticky='ew', padx=15, pady=(15, 0))
        self.space_label = Label(
            self.space_frame, text="", bg='#12301f', fg=self.colors['accent_green'],
            font=('Segoe UI', 13, 'bold'), justify='left', anchor='w')
        self.space_label.pack(fill='x', padx=14, pady=9)

        # 顶部警告
        self.warning_frame = tk.Frame(self.dialog, bg=self.colors['warning_bg'],
                                       highlightbackground=self.colors['warning_border'],
                                       highlightthickness=1)
        self.warning_frame.grid(row=1, column=0, sticky='ew', padx=15, pady=(8, 0))

        self.warning_label = tk.Label(
            self.warning_frame, text="",
            bg=self.colors['warning_bg'], fg=self.colors['accent_red'],
            font=('Segoe UI', 10, 'bold'),
            justify='left', wraplength=640
        )
        self.warning_label.pack(fill='x', padx=15, pady=12)

        # 主内容
        content_frame = tk.Frame(self.dialog, bg=self.colors['bg_primary'])
        content_frame.grid(row=2, column=0, sticky='nsew', padx=15, pady=(10, 10))
        content_frame.columnconfigure(0, weight=1)
        content_frame.rowconfigure(0, weight=1)

        text_frame = tk.Frame(content_frame, bg=self.colors['bg_secondary'])
        text_frame.grid(row=0, column=0, sticky='nsew')
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        scroll_y = tk.Scrollbar(text_frame, orient='vertical')
        scroll_y.grid(row=0, column=1, sticky='ns')

        self.info_text = tk.Text(text_frame, font=('Consolas', 10),
                                  bg=self.colors['bg_secondary'], fg=self.colors['text_primary'],
                                  yscrollcommand=scroll_y.set,
                                  wrap='word', relief='flat', bd=0, padx=10, pady=10)
        self.info_text.grid(row=0, column=0, sticky='nsew')
        scroll_y.config(command=self.info_text.yview)

        # 底部按钮
        bottom_frame = tk.Frame(self.dialog, bg=self.colors['bg_primary'])
        bottom_frame.grid(row=3, column=0, sticky='ew', padx=15, pady=(0, 15))

        self.bottom_hint = tk.Label(
            bottom_frame, text="",
            bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
            font=('Segoe UI', 9)
        )
        self.bottom_hint.pack(side='left')

        btn_frame = tk.Frame(bottom_frame, bg=self.colors['bg_primary'])
        btn_frame.pack(side='right')

        self.confirm_btn = self._make_btn(btn_frame, "确认删除", self._do_confirm,
                                          self.colors['accent_red'], wide=True)
        self.confirm_btn.pack(side='left', padx=5)

        self._make_btn(btn_frame, "取消", self._do_cancel,
                       self.colors['bg_card'], wide=True).pack(side='left', padx=5)

    def _make_btn(self, parent, text, command, color, wide=False):
        btn = tk.Label(parent, text=text, bg=color, fg=self.colors['text_primary'],
                       font=('Segoe UI', 10, 'bold' if wide else 'normal'),
                       padx=15 if wide else 10, pady=8, cursor='hand1')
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

    def _populate_data(self):
        plan = self.plan
        has_protected = len(plan.protected_vars) > 0

        size_text = self._format_size(self.reclaim_bytes)
        if self.reclaim_bytes:
            self.space_label.config(text=f"💾 预计释放磁盘空间：{size_text}")
        else:
            self.space_label.config(text="💾 预计释放磁盘空间：0 B（仅清理数据库记录）")
        self.confirm_btn.config(text=f"确认删除（释放 {size_text}）")

        content_scanned = getattr(plan, 'content_scanned', 0)
        content_total = getattr(plan, 'content_total', 0)
        coverage_complete = (not content_total) or content_scanned >= content_total
        coverage_note = ''
        if not coverage_complete:
            coverage_note = (f"\n🔍 内容级深度检查尚未完成"
                             f"（{content_scanned}/{content_total}），可能漏检 UID 引用")

        # 顶部警告
        if has_protected:
            self.warning_label.config(
                text=f"⚠ {len(plan.protected_vars)} 个 Var 被批次外的其他 Var 依赖，将被保护（不删除）"
                + coverage_note)
        elif not coverage_complete:
            self.warning_label.config(
                text="ℹ 未发现外部依赖（内容级深度检查尚未完成）" + coverage_note)
        else:
            self.warning_label.config(
                text="✓ 批次内所有 Var 均无外部依赖，可全部安全删除")
            self.warning_frame.configure(bg='#1a2d1a',
                                         highlightbackground=self.colors['accent_green'])
            self.warning_label.configure(bg='#1a2d1a', fg=self.colors['accent_green'])

        # 详情文本
        lines = []
        lines.append("═══ 资料包批次信息 ═══")
        short_id = plan.batch_id[:30] + '...' if len(plan.batch_id) > 33 else plan.batch_id
        lines.append(f"  批次ID: {short_id}")
        lines.append(f"  导入来源: {plan.source_path}")
        source_type_label = {'folder': '文件夹', 'var': '单个Var', 'zip': 'ZIP压缩包'}.get(
            plan.source_type, plan.source_type)
        lines.append(f"  导入类型: {source_type_label}")
        lines.append(f"  导入时间: {plan.imported_at}")

        lines.append("")
        lines.append(f"═══ 主 Var ({len(plan.main_vars)} 个) ═══")
        for mv in plan.main_vars:
            lines.append(f"  ★ {mv}")

        lines.append("")
        lines.append(f"═══ 将删除的 Var ({len(plan.deletable_vars)} 个) ═══")
        if plan.deletable_vars:
            for var in plan.deletable_vars:
                lines.append(f"  ✓ {var}")
        else:
            lines.append("  （无）")

        lines.append("")
        lines.append(f"═══ 受保护的 Var ({len(plan.protected_vars)} 个) ═══")
        if plan.protected_vars:
            for var in plan.protected_vars:
                external = plan.protected_with_dependents.get(var, [])
                lines.append(f"  ✗ {var}")
                if external:
                    lines.append(f"    被外部依赖: {', '.join(external[:5])}")
                    if len(external) > 5:
                        lines.append(f"    ... 及其他 {len(external) - 5} 个")
        else:
            lines.append("  （无）")

        lines.append("")
        lines.append("═══ 删除汇总 ═══")
        lines.append(f"  预计释放磁盘空间: {size_text}")
        lines.append("  （按磁盘真实文件大小估算；受保护依赖保留，不计入）")
        lines.append(f"  资料包共 {len(plan.batch_scope)} 个 Var")
        lines.append(f"  将删除: {len(plan.deletable_vars)} 个")
        lines.append(f"  受保护: {len(plan.protected_vars)} 个")

        # 渲染
        self.info_text.config(state='normal')
        self.info_text.delete('1.0', 'end')

        for line in lines:
            if '═══' in line:
                self.info_text.insert('end', line + '\n', 'header')
            elif line.startswith('  ✓'):
                self.info_text.insert('end', line + '\n', 'green')
            elif line.startswith('  ✗') or line.startswith('    被外部依赖'):
                self.info_text.insert('end', line + '\n', 'red')
            elif line.startswith('  ★'):
                self.info_text.insert('end', line + '\n', 'orange')
            elif '⚠' in line:
                self.info_text.insert('end', line + '\n', 'red')
            else:
                self.info_text.insert('end', line + '\n', 'normal')

        self.info_text.tag_config('header', foreground='#4a9eff', font=('Consolas', 10, 'bold'))
        self.info_text.tag_config('green', foreground='#2ecc71')
        self.info_text.tag_config('red', foreground='#e74c3c')
        self.info_text.tag_config('orange', foreground='#f39c12')
        self.info_text.tag_config('normal', foreground=self.colors['text_primary'])

        self.info_text.config(state='disabled')

        # 底部提示
        if has_protected:
            self.bottom_hint.config(
                text=f"🔒 {len(plan.protected_vars)} 个 Var 被外部依赖，将被保留",
                fg=self.colors['accent_orange'])
        else:
            self.bottom_hint.config(
                text="✓ 批次内无外部依赖，可安全全部删除",
                fg=self.colors['accent_green'])

    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        value = float(size_bytes)
        for unit in ['B', 'KB', 'MB', 'GB']:
            if value < 1024:
                return f"{value:.2f} {unit}"
            value /= 1024
        return f"{value:.2f} TB"

    def _do_confirm(self):
        self.result = True
        self.dialog.destroy()
        if self.on_confirm:
            self.on_confirm()

    def _do_cancel(self):
        self.result = False
        self.dialog.destroy()
        if self.on_cancel:
            self.on_cancel()

    def show(self):
        self.dialog.wait_window()
        return self.result
