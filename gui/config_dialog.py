import json
import os
from pathlib import Path
from tkinter import Toplevel, Label, Entry, Button, messagebox, filedialog, Frame, Text


class ConfigDialog:
    def __init__(self, parent, config_path: str, on_config_changed=None, on_reinit_db=None):
        self.parent = parent
        self.config_path = config_path
        self.on_config_changed = on_config_changed
        self.on_reinit_db = on_reinit_db
        self.config = self._load_config()

        self.colors = {
            'bg_primary': '#1a2634',
            'bg_secondary': '#243447',
            'bg_card': '#2d3f54',
            'accent_blue': '#4a9eff',
            'accent_red': '#e74c3c',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
        }

        self.dialog = Toplevel(parent)
        self.dialog.title("设置")
        self.dialog.geometry("600x520")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=self.colors['bg_primary'])

        # 窗口居中
        self.dialog.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = 600, 520
        px, py = parent.winfo_x(), parent.winfo_y()
        self.dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self._create_widgets()

    def _load_config(self) -> dict:
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            'addon_packages_dir': '',
            'db_path': 'vargo.db',
            'game_exe': '',
            'library_dirs': [],
            'archive_dirs': [],
        }

    def _save_config(self):
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
            return True
        except Exception as e:
            messagebox.showerror("错误", f"保存配置失败: {e}", parent=self.parent)
            return False

    def _password_list(self) -> list:
        values = []
        primary = self.config.get('zip_password', '')
        if primary:
            values.append(primary)
        for password in (self.config.get('zip_passwords') or []):
            if isinstance(password, str) and password and password not in values:
                values.append(password)
        return values

    def _read_passwords(self) -> list:
        if not hasattr(self, 'zip_password_text'):
            return self._password_list()
        lines = [line.strip() for line in self.zip_password_text.get('1.0', 'end').splitlines()]
        return [line for line in lines if line]

    def _create_widgets(self):
        title_label = Label(self.dialog, text="⚙ 设置", bg=self.colors['bg_primary'],
                            fg=self.colors['text_primary'], font=('Segoe UI', 16, 'bold'))
        title_label.pack(pady=(20, 15))

        content = Frame(self.dialog, bg=self.colors['bg_primary'])
        content.pack(fill='both', expand=True, padx=30)

        row0 = Frame(content, bg=self.colors['bg_primary'])
        row0.pack(fill='x', pady=8)
        Label(row0, text="AddonPackages 目录:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left')
        self.addon_dir_var = Entry(row0, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                   fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                   relief='flat', bd=0, width=35)
        self.addon_dir_var.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.addon_dir_var.insert(0, self.config.get('addon_packages_dir', ''))
        self._make_btn(row0, "浏览...", self._browse_addon_dir, self.colors['accent_blue']).pack(side='left')

        row1 = Frame(content, bg=self.colors['bg_primary'])
        row1.pack(fill='x', pady=8)
        Label(row1, text="数据库路径:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left')
        self.db_path_var = Entry(row1, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                  fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                  relief='flat', bd=0, width=35)
        self.db_path_var.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.db_path_var.insert(0, self.config.get('db_path', 'vargo.db'))
        self._make_btn(row1, "浏览...", self._browse_db_path, self.colors['accent_blue']).pack(side='left')

        row2 = Frame(content, bg=self.colors['bg_primary'])
        row2.pack(fill='x', pady=8)
        Label(row2, text="解压密码:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left', anchor='n')
        self.zip_password_text = Text(row2, height=3, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                      fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                      relief='flat', bd=0, width=35, wrap='none')
        self.zip_password_text.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.zip_password_text.insert('1.0', '\n'.join(self._password_list()))
        Label(row2, text="（每行一个，\n按顺序尝试）", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 8), justify='left').pack(side='left', anchor='n')

        row3 = Frame(content, bg=self.colors['bg_primary'])
        row3.pack(fill='x', pady=8)
        Label(row3, text="游戏路径:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left')
        self.game_exe_var = Entry(row3, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                  fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                  relief='flat', bd=0, width=35)
        self.game_exe_var.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.game_exe_var.insert(0, self.config.get('game_exe', ''))
        self._make_btn(row3, "浏览...", self._browse_game_exe, self.colors['accent_blue']).pack(side='left')

        # 资料库目录
        row4 = Frame(content, bg=self.colors['bg_primary'])
        row4.pack(fill='x', pady=8)
        Label(row4, text="资料库目录:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left')
        self.library_dir_var = Entry(row4, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                     fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                     relief='flat', bd=0, width=35)
        self.library_dir_var.pack(side='left', fill='x', expand=True, padx=(0, 10))
        library_dirs = self.config.get('library_dirs', [])
        if library_dirs:
            self.library_dir_var.insert(0, library_dirs[0] if isinstance(library_dirs, list) else str(library_dirs))
        self._make_btn(row4, "浏览...", self._browse_library_dir, self.colors['accent_blue']).pack(side='left')
        Label(row4, text="（其他AddonPackages目录，用于从中导入）", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 8)).pack(side='left')

        # 源包目录（下载的 zip 存放位置）
        row5 = Frame(content, bg=self.colors['bg_primary'])
        row5.pack(fill='x', pady=8)
        Label(row5, text="源包目录:", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 10), width=20, anchor='w').pack(side='left')
        self.archive_dir_var = Entry(row5, font=('Segoe UI', 10), bg=self.colors['bg_secondary'],
                                     fg=self.colors['text_primary'], insertbackground=self.colors['text_primary'],
                                     relief='flat', bd=0, width=35)
        self.archive_dir_var.pack(side='left', fill='x', expand=True, padx=(0, 10))
        archive_dirs = self.config.get('archive_dirs', [])
        if archive_dirs:
            self.archive_dir_var.insert(0, archive_dirs[0] if isinstance(archive_dirs, list) else str(archive_dirs))
        self._make_btn(row5, "浏览...", self._browse_archive_dir, self.colors['accent_blue']).pack(side='left')
        Label(row5, text="（存放下载 .zip 的目录，用于收藏/清理）", bg=self.colors['bg_primary'],
              fg=self.colors['text_secondary'], font=('Segoe UI', 8)).pack(side='left')

        btn_frame = Frame(self.dialog, bg=self.colors['bg_primary'])
        btn_frame.pack(pady=20)

        self._make_btn(btn_frame, "基于AddonPackages初始化数据库", self._reinit_database,
                       self.colors['accent_red'], wide=True).pack(side='left', padx=5)
        self._make_btn(btn_frame, "保存", self._save, self.colors['accent_blue'], wide=True).pack(side='left', padx=5)
        self._make_btn(btn_frame, "取消", self.dialog.destroy, self.colors['bg_card'], wide=True).pack(side='left', padx=5)

    def _make_btn(self, parent, text, command, color, wide=False):
        btn = Label(parent, text=text, bg=color, fg=self.colors['text_primary'],
                    font=('Segoe UI', 10, 'bold' if wide else 'normal'),
                    padx=12 if wide else 8, pady=6, cursor='hand1')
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

    def _browse_addon_dir(self):
        path = filedialog.askdirectory(title="选择 AddonPackages 目录")
        if path:
            self.addon_dir_var.delete(0, 'end')
            self.addon_dir_var.insert(0, path)

    def _browse_db_path(self):
        path = filedialog.askopenfilename(
            title="选择数据库文件",
            filetypes=[("SQLite Database", "*.db"), ("All Files", "*.*")]
        )
        if path:
            self.db_path_var.delete(0, 'end')
            self.db_path_var.insert(0, path)

    def _browse_game_exe(self):
        path = filedialog.askopenfilename(
            title="选择游戏可执行文件",
            filetypes=[("Executable", "*.exe"), ("All Files", "*.*")]
        )
        if path:
            self.game_exe_var.delete(0, 'end')
            self.game_exe_var.insert(0, path)

    def _browse_library_dir(self):
        path = filedialog.askdirectory(title="选择资料库（AddonPackages）目录")
        if path:
            self.library_dir_var.delete(0, 'end')
            self.library_dir_var.insert(0, path)

    def _browse_archive_dir(self):
        path = filedialog.askdirectory(title="选择存放下载 .zip 的目录")
        if path:
            self.archive_dir_var.delete(0, 'end')
            self.archive_dir_var.insert(0, path)

    def _save(self):
        addon_dir = self.addon_dir_var.get().strip()
        db_path = self.db_path_var.get().strip()
        passwords = self._read_passwords()

        if not addon_dir:
            messagebox.showwarning("警告", "请指定 AddonPackages 目录", parent=self.parent)
            return

        if not os.path.isdir(addon_dir):
            messagebox.showwarning("警告", "AddonPackages 目录不存在", parent=self.parent)
            return

        self.config['addon_packages_dir'] = addon_dir
        self.config['db_path'] = db_path
        self.config['zip_passwords'] = passwords
        self.config['zip_password'] = passwords[0] if passwords else ''
        self.config['game_exe'] = self.game_exe_var.get().strip()
        library_dir = self.library_dir_var.get().strip()
        self.config['library_dirs'] = [library_dir] if library_dir else []
        archive_dir = self.archive_dir_var.get().strip()
        self.config['archive_dirs'] = [archive_dir] if archive_dir else []

        if self._save_config():
            self.dialog.destroy()
            if self.on_config_changed:
                self.on_config_changed(self.config)

    def _reinit_database(self):
        if not messagebox.askyesno("确认", "确定要基于AddonPackages初始化数据库吗？\n这将删除现有数据库并重新扫描目录。", parent=self.parent):
            return

        # 保存当前配置
        addon_dir = self.addon_dir_var.get().strip()
        db_path = self.db_path_var.get().strip()
        self.config['addon_packages_dir'] = addon_dir
        self.config['db_path'] = db_path
        passwords = self._read_passwords()
        self.config['zip_passwords'] = passwords
        self.config['zip_password'] = passwords[0] if passwords else ''
        self.config['game_exe'] = self.game_exe_var.get().strip()
        library_dir = self.library_dir_var.get().strip()
        self.config['library_dirs'] = [library_dir] if library_dir else []
        archive_dir = self.archive_dir_var.get().strip()
        self.config['archive_dirs'] = [archive_dir] if archive_dir else []
        self._save_config()

        self.dialog.destroy()

        # 由 app.py 处理：关闭数据库 → 删除文件 → 重建 → 扫描
        if self.on_reinit_db:
            self.on_reinit_db(self.config)

    def show(self):
        self.dialog.wait_window()
        return self.config