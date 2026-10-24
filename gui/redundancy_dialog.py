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
        state = 'normal' if (not busy and self.plan and self.plan.safe) else 'disabled'
        self.confirm_btn.config(cursor='hand1' if state == 'normal' else 'arrow')
        self.confirm_btn.configure(bg=self.colors.get('accent_red', '#e74c3c') if state == 'normal'
                                   else self.colors.get('bg_card', '#2d3f54'))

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

        self.text.config(state='disabled')

        if plan.safe:
            self.summary_label.config(
                text=f"可安全清理 {len(plan.safe)} 个旧版本（{_human(plan.safe_size)}）；"
                     f"保留 {len(plan.referenced)} 个被引用的旧版本。")
        else:
            self.summary_label.config(text="当前没有可安全清理的旧版本。")

    def _on_error(self, message: str):
        self._set_busy(False)
        messagebox.showerror("分析失败", message, parent=self.dialog)

    # ------------------------------------------------------------------
    def _confirm(self):
        if not self.plan or not self.plan.safe or self._busy:
            return
        message = (
            f"将永久删除 {len(self.plan.safe)} 个旧版本，释放约 {_human(self.plan.safe_size)}。\n\n"
            f"每个包保留最高版本；仍被其他包引用的旧版本（{len(self.plan.referenced)} 个）不会删除。\n\n"
            f"确定继续吗？"
        )
        if not messagebox.askyesno("确认清理", message, parent=self.dialog):
            return
        self._set_busy(True, "正在删除...")

        def progress(done, total, name):
            percent = int(done * 100 / total) if total else 0
            self.parent.after(0, lambda: self.status_label.config(
                text=f"正在删除 {done}/{total}（{percent}%）"))

        def work():
            try:
                result = self.analyzer.execute_cleanup(progress=progress)
            except Exception as exc:  # noqa: BLE001
                self.parent.after(0, lambda: self._on_error(str(exc)))
                return
            self.parent.after(0, lambda: self._on_done(result))

        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, result):
        self._set_busy(False)
        message = f"已删除 {len(result['removed'])} 个旧版本，释放 {_human(result['freed'])}。"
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
