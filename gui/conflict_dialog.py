"""版本冲突处理对话框"""
import tkinter as tk
from tkinter import messagebox


class ConflictDialog:
    """导入时发现同款 var 已存在，让用户选择替换或共存"""

    def __init__(self, parent, conflicts: dict, conflict_choices: dict):
        """
        conflicts: {new_var_name: [old_name1, old_name2, ...]}
        conflict_choices: {new_var_name: 'replace'|'coexist'}
        """
        self.parent = parent
        self.conflicts = conflicts
        self.choices = conflict_choices  # 直接修改传入的 dict

        if not conflicts:
            return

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
            'replace_bg': '#3d1515',
            'coexist_bg': '#1a2d1a',
        }

        self.dialog = tk.Toplevel(parent)
        self.dialog.title("版本冲突处理")
        self.dialog.geometry("550x400")
        self.dialog.resizable(True, True)
        self.dialog.minsize(400, 250)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=self.colors['bg_primary'])

        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = 550, 400
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self._build_ui()

    def _build_ui(self):
        # 标题
        header = tk.Frame(self.dialog, bg=self.colors['bg_primary'])
        header.pack(fill='x', padx=15, pady=(15, 5))

        tk.Label(header, text=f"检测到 {len(self.conflicts)} 个版本冲突",
                 bg=self.colors['bg_primary'], fg=self.colors['accent_orange'],
                 font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        tk.Label(header, text="同款 Var 的旧版本已存在，请选择如何处理：",
                 bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
                 font=('Segoe UI', 9)).pack(anchor='w', pady=(2, 0))

        # 可滚动内容
        list_frame = tk.Frame(self.dialog, bg=self.colors['bg_secondary'])
        list_frame.pack(fill='both', expand=True, padx=15, pady=10)

        canvas = tk.Canvas(list_frame, bg=self.colors['bg_secondary'],
                           highlightthickness=0)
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

        self.row_widgets = {}  # {new_name: (replace_btn, coexist_btn, status_label)}

        for new_name, old_names in self.conflicts.items():
            row = tk.Frame(container, bg=self.colors['bg_card'])
            row.pack(fill='x', pady=2)

            # 新版本信息
            info_frame = tk.Frame(row, bg=self.colors['bg_card'])
            info_frame.pack(fill='x', padx=10, pady=8)

            tk.Label(info_frame, text=f"NEW: {new_name}",
                     bg=self.colors['bg_card'], fg=self.colors['accent_green'],
                     font=('Consolas', 9, 'bold'), anchor='w').pack(anchor='w')

            for old in old_names:
                tk.Label(info_frame, text=f"  OLD: {old}",
                         bg=self.colors['bg_card'], fg=self.colors['accent_orange'],
                         font=('Consolas', 9), anchor='w').pack(anchor='w')

            # 选择按钮
            btn_frame = tk.Frame(row, bg=self.colors['bg_card'])
            btn_frame.pack(fill='x', padx=10, pady=(0, 8))

            status_lbl = tk.Label(btn_frame, text="[ 共存 ]",
                                  bg=self.colors['coexist_bg'],
                                  fg=self.colors['accent_green'],
                                  font=('Segoe UI', 8, 'bold'), padx=6, pady=2)

            btn_replace = tk.Label(btn_frame, text="替换（删除旧版）",
                                   bg=self.colors['bg_secondary'],
                                   fg=self.colors['accent_red'],
                                   font=('Segoe UI', 9), padx=8, pady=3, cursor='hand1')
            btn_replace.pack(side='left', padx=(0, 5))

            btn_coexist = tk.Label(btn_frame, text="共存（保留两者）",
                                   bg=self.colors['bg_secondary'],
                                   fg=self.colors['accent_green'],
                                   font=('Segoe UI', 9), padx=8, pady=3, cursor='hand1')
            btn_coexist.pack(side='left', padx=5)

            status_lbl.pack(side='right')

            btn_replace.bind('<Button-1>',
                lambda e, nn=new_name, sl=status_lbl: (
                    self.choices.__setitem__(nn, 'replace'),
                    sl.config(text="[ 替换 ]", bg=self.colors['replace_bg'],
                              fg=self.colors['accent_red'])))
            btn_coexist.bind('<Button-1>',
                lambda e, nn=new_name, sl=status_lbl: (
                    self.choices.__setitem__(nn, 'coexist'),
                    sl.config(text="[ 共存 ]", bg=self.colors['coexist_bg'],
                              fg=self.colors['accent_green'])))

            # 悬停
            for btn, color in [(btn_replace, self.colors['accent_red']),
                               (btn_coexist, self.colors['accent_green'])]:
                btn.bind('<Enter>', lambda e, b=btn, c=color:
                         b.configure(bg=c, fg='#ffffff'))
                btn_leave_color = self.colors['bg_secondary']
                btn.bind('<Leave>', lambda e, b=btn, bc=btn_leave_color:
                         b.configure(bg=bc, fg=color))

            self.row_widgets[new_name] = (btn_replace, btn_coexist, status_lbl)

        # 底部按钮
        bottom = tk.Frame(self.dialog, bg=self.colors['bg_primary'])
        bottom.pack(fill='x', padx=15, pady=(0, 15))

        tk.Label(bottom, text="选择后点击「确认」继续导入",
                 bg=self.colors['bg_primary'], fg=self.colors['text_muted'],
                 font=('Segoe UI', 8)).pack(side='left')

        self._make_btn(bottom, "全部替换", self._replace_all,
                       self.colors['accent_red']).pack(side='right', padx=3)
        self._make_btn(bottom, "全部共存", self._coexist_all,
                       self.colors['accent_green']).pack(side='right', padx=3)
        self._make_btn(bottom, "确认", self.dialog.destroy,
                       self.colors['accent_blue'], wide=True).pack(side='right', padx=3)

    def _replace_all(self):
        for name in self.conflicts:
            self.choices[name] = 'replace'
        for new_name, (_, _, sl) in self.row_widgets.items():
            sl.config(text="[ 替换 ]", bg=self.colors['replace_bg'],
                      fg=self.colors['accent_red'])

    def _coexist_all(self):
        for name in self.conflicts:
            self.choices[name] = 'coexist'
        for new_name, (_, _, sl) in self.row_widgets.items():
            sl.config(text="[ 共存 ]", bg=self.colors['coexist_bg'],
                      fg=self.colors['accent_green'])

    def _make_btn(self, parent, text, command, color, wide=False):
        btn = tk.Label(parent, text=text, bg=color, fg='#ffffff',
                       font=('Segoe UI', 9, 'bold' if wide else 'normal'),
                       padx=12 if wide else 8, pady=5, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self._lighten(color, 15)))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    def _lighten(self, hex_color, amount):
        try:
            hex_color = hex_color.lstrip('#')
            r = min(255, int(hex_color[0:2], 16) + amount)
            g = min(255, int(hex_color[2:4], 16) + amount)
            b = min(255, int(hex_color[4:6], 16) + amount)
            return f'#{r:02x}{g:02x}{b:02x}'
        except:
            return hex_color

    def show(self):
        self.dialog.wait_window()
        return self.choices
