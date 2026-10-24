import tkinter as tk
from tkinter import Toplevel


class ZipPasswordDialog:
    """导入加密 ZIP 时询问解压密码。

    密码会随分享批次更换，所以导入时如果配置里的密码全部不匹配，
    就弹出这个对话框，让用户输入新密码并可选择记入配置。
    """

    def __init__(self, parent, archive_name: str, colors: dict,
                 message: str = '', initial: str = '', remember_default: bool = True):
        self.parent = parent
        self.colors = colors or {}
        self.result = None

        c = self.colors
        self.dialog = Toplevel(parent)
        self.dialog.title("需要解压密码")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=c.get('bg_primary', '#1a2634'))

        width, height = 520, 300
        self.dialog.geometry(f"{width}x{height}")
        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(
            f"{width}x{height}+{px + max(0, (pw - width) // 2)}+{py + max(0, (ph - height) // 2)}"
        )

        tk.Label(self.dialog, text="🔒 压缩包需要解压密码", bg=c.get('bg_primary', '#1a2634'),
                 fg=c.get('text_primary', '#ffffff'), font=('Segoe UI', 14, 'bold')).pack(pady=(22, 8))

        tk.Label(self.dialog, text=archive_name, bg=c.get('bg_primary', '#1a2634'),
                 fg=c.get('accent_blue', '#4a9eff'), font=('Segoe UI', 10),
                 wraplength=460, justify='center').pack(padx=20)

        if message:
            tk.Label(self.dialog, text=message, bg=c.get('bg_primary', '#1a2634'),
                     fg=c.get('accent_red', '#e74c3c'), font=('Segoe UI', 9),
                     wraplength=460, justify='center').pack(padx=20, pady=(10, 0))

        entry_row = tk.Frame(self.dialog, bg=c.get('bg_primary', '#1a2634'))
        entry_row.pack(fill='x', padx=40, pady=(18, 6))
        tk.Label(entry_row, text="密码:", bg=c.get('bg_primary', '#1a2634'),
                 fg=c.get('text_secondary', '#a0b4c8'), font=('Segoe UI', 10)).pack(side='left', padx=(0, 8))

        self.password_var = tk.StringVar(value=initial)
        self.entry = tk.Entry(entry_row, textvariable=self.password_var, show='●',
                              font=('Segoe UI', 11), bg=c.get('bg_secondary', '#243447'),
                              fg=c.get('text_primary', '#ffffff'),
                              insertbackground=c.get('text_primary', '#ffffff'),
                              relief='flat', bd=0)
        self.entry.pack(side='left', fill='x', expand=True, ipady=6, padx=(0, 6))

        self.show_var = tk.BooleanVar(value=False)
        show_btn = tk.Label(entry_row, text="显示", bg=c.get('bg_card', '#2d3f54'),
                            fg=c.get('text_primary', '#ffffff'), font=('Segoe UI', 9),
                            padx=8, pady=4, cursor='hand1')
        show_btn.pack(side='left')
        show_btn.bind('<Button-1>', lambda e: self._toggle_show())

        self.remember_var = tk.BooleanVar(value=remember_default)
        tk.Checkbutton(
            self.dialog, text="记住此密码（下次自动使用）", variable=self.remember_var,
            bg=c.get('bg_primary', '#1a2634'), fg=c.get('text_secondary', '#a0b4c8'),
            selectcolor=c.get('bg_secondary', '#243447'), activebackground=c.get('bg_primary', '#1a2634'),
            activeforeground=c.get('text_primary', '#ffffff'),
            font=('Segoe UI', 9), bd=0, highlightthickness=0,
        ).pack(pady=(4, 10))

        btn_row = tk.Frame(self.dialog, bg=c.get('bg_primary', '#1a2634'))
        btn_row.pack(pady=(4, 18))

        self._button(btn_row, "解压", self._ok, c.get('accent_blue', '#4a9eff')).pack(side='left', padx=6)
        self._button(btn_row, "取消", self._cancel, c.get('bg_card', '#2d3f54')).pack(side='left', padx=6)

        self.dialog.bind('<Return>', lambda e: self._ok())
        self.dialog.bind('<Escape>', lambda e: self._cancel())
        self.dialog.protocol("WM_DELETE_WINDOW", self._cancel)
        self.entry.focus_set()
        self.entry.select_range(0, 'end')

    def _button(self, parent, text, command, color):
        btn = tk.Label(parent, text=text, bg=color, fg=self.colors.get('text_primary', '#ffffff'),
                       font=('Segoe UI', 10, 'bold'), padx=22, pady=7, cursor='hand1')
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

    def _toggle_show(self):
        visible = not self.show_var.get()
        self.show_var.set(visible)
        self.entry.configure(show='' if visible else '●')

    def _ok(self):
        password = self.password_var.get()
        if not password:
            return
        self.result = (password, bool(self.remember_var.get()))
        self.dialog.destroy()

    def _cancel(self):
        self.result = None
        self.dialog.destroy()

    def show(self):
        self.dialog.wait_window()
        return self.result
