"""旧版本清理对话框：默认只删除"没有任何保留 var 精确引用"的旧版本。"""
import threading
import tkinter as tk
from tkinter import Toplevel, messagebox


def _human(size: int) -> str:
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024:
            return f'{value:.1f} {unit}'
        value /= 1024
    return f'{value:.1f} TB'


class RedundancyCleanupDialog:
    def __init__(self, parent, analyzer, colors: dict, on_done=None):
        self.parent = parent
        self.analyzer = analyzer
        self.colors = colors or {}
        self.on_done = on_done
        self.plan = None
        self._busy = False

        c = self.colors
        self.dialog = Toplevel(parent)
        self.dialog.title("清理旧版本")
        self.dialog.geometry("780x640")
        self.dialog.minsize(680, 520)
        self.dialog.transient(parent)
        self.dialog.configure(bg=c.get('bg_primary', '#1a2634'))

        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = 780, 640
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(
            f"{dw}x{dh}+{px + max(0, (pw - dw) // 2)}+{py + max(0, (ph - dh) // 2)}")

        tk.Label(self.dialog, text="🧹 清理旧版本（冗余包）",
                 bg=c.get('bg_primary', '#1a2634'), fg=c.get('text_primary', '#ffffff'),
                 font=('Segoe UI', 16, 'bold')).pack(pady=(18, 6))

        self.summary_label = tk.Label(
            self.dialog, text="正在分析...", bg=c.get('bg_primary', '#1a2634'),
            fg=c.get('text_secondary', '#a0b4c8'), font=('Segoe UI', 10),
            justify='left', wraplength=720)
        self.summary_label.pack(padx=25, pady=(0, 8), anchor='w')

        # 深度清理开关（默认关闭）
        deep_frame = tk.Frame(self.dialog, bg=c.get('bg_primary', '#1a2634'))
        deep_frame.pack(fill='x', padx=25, pady=(0, 6))
        self.deep_var = tk.BooleanVar(value=False)
        self.deep_check = tk.Checkbutton(
            deep_frame, text="深度清理：额外删除未被任何场景使用的非场景包",
            variable=self.deep_var, command=self._on_deep_toggle,
            bg=c.get('bg_primary', '#1a2634'), fg=c.get('accent_orange', '#f39c12'),
            selectcolor=c.get('bg_secondary', '#243447'),
            activebackground=c.get('bg_primary', '#1a2634'),
            activeforeground=c.get('text_primary', '#ffffff'),
            font=('Segoe UI', 10, 'bold'), bd=0, highlightthickness=0, anchor='w')
        self.deep_check.pack(anchor='w')
        self.deep_hint = tk.Label(
            deep_frame, text="", bg=c.get('bg_primary', '#1a2634'),
            fg=c.get('text_muted', '#6b7d8f'), font=('Segoe UI', 9),
            justify='left', wraplength=720, anchor='w')
        self.deep_hint.pack(anchor='w', padx=(22, 0))

        text_frame = tk.Frame(self.dialog, bg=c.get('bg_secondary', '#243447'))
        text_frame.pack(fill='both', expand=True, padx=20, pady=(0, 10))

        scroll = tk.Scrollbar(text_frame, orient='vertical')
        scroll.pack(side='right', fill='y')
        self.text = tk.Text(text_frame, bg=c.get('bg_secondary', '#243447'),
                            fg=c.get('text_primary', '#ffffff'), relief='flat', bd=0,
                            font=('Consolas', 9), wrap='none', padx=8, pady=8,
                            yscrollcommand=scroll.set)
        self.text.pack(side='left', fill='both', expand=True)
        scroll.config(command=self.text.yview)
        self.text.tag_config('header', foreground='#4a9eff', font=('Consolas', 9, 'bold'))
        self.text.tag_config('good', foreground='#2ecc71')
        self.text.tag_config('warn', foreground='#f39c12')
        self.text.tag_config('muted', foreground='#8fa3b8')
        self.text.tag_config('danger', foreground='#e74c3c')

        self.status_label = tk.Label(self.dialog, text="", bg=c.get('bg_primary', '#1a2634'),
                                     fg=c.get('text_secondary', '#a0b4c8'), font=('Segoe UI', 9))
        self.status_label.pack(pady=(0, 6))

        btn_row = tk.Frame(self.dialog, bg=c.get('bg_primary', '#1a2634'))
        btn_row.pack(pady=(0, 16))

        self.confirm_btn = self._button(btn_row, "删除可清理的旧版本", self._confirm,
                                        c.get('accent_red', '#e74c3c'))
        self.confirm_btn.pack(side='left', padx=6)
        self._button(btn_row, "关闭", self._close, c.get('bg_card', '#2d3f54')).pack(side='left', padx=6)

        self.dialog.protocol("WM_DELETE_WINDOW", self._close)
        self._set_busy(True, "正在分析...")
        self._start_analysis()

    # ------------------------------------------------------------------
    def _button(self, parent, text, command, color):
        btn = tk.Label(parent, text=text, bg=color, fg=self.colors.get('text_primary', '#ffffff'),
                       font=('Segoe UI', 10, 'bold'), padx=18, pady=8, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self._lighten(color)))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    def _lighten(self, hex_color: str) -> str:
        try:
            value = hex_color.lstrip('#')
            r, g, b = (min(255, int(value[i:i + 2], 16) + 18) for i in (0, 2, 4))
            return f'#{r:02x}{g:02x}{b:02x}'
        except Exception:
            return hex_color

    def _set_busy(self, busy: bool, text: str = ""):
        self._busy = busy
        if text:
            self.status_label.config(text=text)
        can_confirm = bool(self.plan and (self.plan.safe or self.plan.orphans))
        state = 'normal' if (not busy and can_confirm) else 'disabled'
        self.confirm_btn.config(cursor='hand1' if state == 'normal' else 'arrow')
        self.confirm_btn.configure(bg=self.colors.get('accent_red', '#e74c3c') if state == 'normal'
                                   else self.colors.get('bg_card', '#2d3f54'))
        if busy:
            self.deep_check.config(state='disabled')
        else:
            has_orphans = bool(self.plan and self.plan.orphans)
            self.deep_check.config(state='normal' if has_orphans else 'disabled')

    def _on_deep_toggle(self):
        """只是刷新一下汇总文字，不重新分析。"""
        if self.plan:
            self._render(self.plan)

    # ------------------------------------------------------------------
    def _start_analysis(self):
        def work():
            try:
                plan = self.analyzer.plan_cleanup()
            except Exception as exc:  # noqa: BLE001
                self.parent.after(0, lambda: self._on_error(str(exc)))
                return
            self.parent.after(0, lambda: self._on_plan(plan))

        threading.Thread(target=work, daemon=True).start()

    def _on_plan(self, plan):
        self.plan = plan
        self._render(plan)
        self._set_busy(False)

    def _render(self, plan):
        self.text.config(state='normal')
        self.text.delete('1.0', 'end')

        if not plan.safe:
            self.text.insert('end', "没有可以安全清理的旧版本。\n", 'good')
        else:
            self.text.insert('end', f"将删除 {len(plan.safe)} 个旧版本，"
                                    f"释放约 {_human(plan.safe_size)}\n", 'header')

        self.text.insert('end', "\n安全规则：每个包保留最高版本；任何仍被其他包"
                                "（meta 依赖或场景 UID 引用）精确点名的旧版本都不会删除。\n", 'muted')

        if plan.content_scanned < plan.content_total:
            self.text.insert(
                'end',
                f"⚠ 内容级深度检查尚未完成（{plan.content_scanned}/{plan.content_total}），"
                f"未扫描的 var 可能还有 UID 引用，建议扫描完成后再清理。\n", 'warn')

        if plan.referenced:
            self.text.insert('end', f"\n因仍被引用而保留：{len(plan.referenced)} 个，"
                                    f"{_human(plan.referenced_size)}\n", 'warn')

        if plan.skipped:
            self.text.insert('end', f"\n跳过 {len(plan.skipped)} 个（保留版本文件不可读，整组不清理）\n", 'danger')
            for name, reason in plan.skipped[:10]:
                self.text.insert('end', f"  {name}：{reason}\n", 'muted')

        if plan.safe:
            self.text.insert('end', "\n── 将删除 ──\n", 'header')
            for item in plan.safe:
                self.text.insert('end', f"  {_human(item.size):>9}  {item.name}"
                                        f"  → 保留 {item.keep_name}\n")

        if plan.referenced:
            self.text.insert('end', "\n── 保留（仍被引用） ──\n", 'header')
            for item in plan.referenced:
                refs = plan.referenced_by.get(item.name, [])
                refs_text = '、'.join(refs[:3]) + (f' 等 {len(refs)} 个' if len(refs) > 3 else '')
                self.text.insert('end', f"  {_human(item.size):>9}  {item.name}"
                                        f"  <- {refs_text}\n", 'muted')

        deep = bool(self.deep_var.get() and plan.orphans)
        if deep:
            self.text.insert('end', "\n── 深度清理将删除（无任何场景使用） ──\n", 'header')
            for item in plan.orphans[:50]:
                self.text.insert('end', f"  {_human(item.size):>9}  {item.name}"
                                        f"  [{item.var_type}]\n", 'danger')
            if len(plan.orphans) > 50:
                self.text.insert('end', f"  ... 共 {len(plan.orphans)} 个\n", 'muted')

        self.text.config(state='disabled')

        if plan.orphans:
            self.deep_check.config(
                state='normal' if not self._busy else 'disabled',
                text=f"深度清理：额外删除未被任何场景使用的非场景包"
                     f"（{len(plan.orphans)} 个，{_human(plan.orphan_size)}）")
            self.deep_hint.config(
                text="这些包没有被任何已安装场景/预设引用；但服装、头发、插件仍可能"
                     "在游戏里手动使用。删除后只能重新下载，请确认你不需要手动换装。")
        else:
            self.deep_var.set(False)
            self.deep_check.config(state='disabled',
                                   text="深度清理：没有发现未被使用的非场景包")
            self.deep_hint.config(text="")

        if plan.safe or deep:
            count = len(plan.safe) + (len(plan.orphans) if deep else 0)
            total = plan.safe_size + (plan.orphan_size if deep else 0)
            self.summary_label.config(
                text=f"将清理 {count} 个包（约 {_human(total)}）："
                     f"旧版本 {len(plan.safe)} 个（{_human(plan.safe_size)}）"
                     + (f"，未使用包 {len(plan.orphans)} 个（{_human(plan.orphan_size)}）"
                        if deep else "")
                     + f"；保留 {len(plan.referenced)} 个被引用的旧版本。")
        else:
            self.summary_label.config(text="当前没有可安全清理的旧版本。")

    def _on_error(self, message: str):
        self._set_busy(False)
        messagebox.showerror("分析失败", message, parent=self.dialog)

    # ------------------------------------------------------------------
    def _confirm(self):
        if not self.plan or not (self.plan.safe or self.plan.orphans) or self._busy:
            return
        deep = bool(self.deep_var.get() and self.plan.orphans)
        count = len(self.plan.safe) + (len(self.plan.orphans) if deep else 0)
        total = self.plan.safe_size + (self.plan.orphan_size if deep else 0)
        message = (
            f"将永久删除 {count} 个包，释放约 {_human(total)}。\n\n"
            f"旧版本：{len(self.plan.safe)} 个（每个包保留最高版本，被引用的旧版本不删）\n"
        )
        if deep:
            message += (f"\n⚠ 深度清理会额外删除 {len(self.plan.orphans)} 个"
                        f"没有任何场景使用的包（{_human(self.plan.orphan_size)}），"
                        f"其中可能包含你会在游戏里手动使用的服装/头发/插件。\n")
        message += "\n确定继续吗？"
        if not messagebox.askyesno("确认清理", message, parent=self.dialog):
            return
        self._set_busy(True, "正在删除...")

        def progress(done, total_count, name):
            percent = int(done * 100 / total_count) if total_count else 0
            self.parent.after(0, lambda: self.status_label.config(
                text=f"正在删除 {done}/{total_count}（{percent}%）"))

        def work():
            try:
                result = self.analyzer.execute_cleanup(include_orphans=deep, progress=progress)
            except Exception as exc:  # noqa: BLE001
                self.parent.after(0, lambda: self._on_error(str(exc)))
                return
            self.parent.after(0, lambda: self._on_done(result))

        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, result):
        self._set_busy(False)
        message = f"已删除 {len(result['removed'])} 个包，释放 {_human(result['freed'])}。"
        if result.get('orphans_removed'):
            message += f"\n其中未使用包 {result['orphans_removed']} 个。"
        if result['failed']:
            names = '、'.join(name for name, _ in result['failed'][:5])
            message += (f"\n\n{len(result['failed'])} 个文件删除失败（可能被占用），"
                        f"已保留在库中：{names}")
            messagebox.showwarning("清理完成（有失败项）", message, parent=self.dialog)
        else:
            messagebox.showinfo("清理完成", message, parent=self.dialog)
        if self.on_done:
            self.on_done()
        self.dialog.destroy()

    def _close(self):
        if self._busy:
            if not messagebox.askyesno("正在操作", "任务还在进行中，确定关闭吗？", parent=self.dialog):
                return
        self.dialog.destroy()

    def show(self):
        self.dialog.wait_window()
