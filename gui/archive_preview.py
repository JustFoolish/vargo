"""外部压缩包场景预览：按需解压后显示场景缩略图，可直接标记源包。"""
import io
import os
import shutil
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, List, Optional

from core.var_parser import VarParser
from models import VarType
from core.importer import Importer

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

from core.zip_extractor import ZipExtractor, ZipError


SCENE_KIND_LABELS = {
    'playable': '可游玩', 'environment': '环境', 'look': '素材',
    'utility': '工具', 'invalid': '异常', '': '场景',
}


class ArchivePreviewWindow(tk.Toplevel):
    def __init__(self, parent, archive_path: str, colors: Dict[str, str],
                 passwords: Optional[List[str]] = None, on_status=None,
                 database=None, addon_dir: str = '', on_imported=None):
        super().__init__(parent)
        self.parent = parent
        self.archive_path = archive_path
        self.colors = colors
        self.passwords = passwords or []
        self.on_status = on_status
        self.database = database
        self.addon_dir = addon_dir
        self.on_imported = on_imported
        self.temp_dir: Optional[str] = None
        self.items: List[dict] = []
        self._photos: Dict[int, object] = {}
        self._extracting = False
        self._importing = False

        self.title(f"场景预览 - {os.path.basename(archive_path)}")
        self.geometry("1060x720")
        self.minsize(820, 560)
        self.configure(bg=colors['bg_primary'])
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self._build_ui()
        self.after(50, self._start_extract)

    def _build_ui(self):
        header = tk.Frame(self, bg=self.colors['bg_primary'])
        header.pack(fill='x', padx=14, pady=(12, 6))
        tk.Label(header, text="🎬 包内场景预览", bg=self.colors['bg_primary'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 14, 'bold')).pack(side='left')
        tk.Label(header, text=os.path.basename(self.archive_path), bg=self.colors['bg_primary'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 9)).pack(side='left', padx=(10, 0))

        self.status_label = tk.Label(self, text="准备解压...", bg=self.colors['bg_primary'],
                                     fg=self.colors['text_secondary'], font=('Segoe UI', 9),
                                     anchor='w')
        self.status_label.pack(fill='x', padx=14)
        self.progress = ttk.Progressbar(self, orient='horizontal', mode='determinate')
        self.progress.pack(fill='x', padx=14, pady=(2, 6))

        body = tk.PanedWindow(self, orient='horizontal', bg=self.colors['bg_primary'],
                              sashwidth=6, bd=0)
        body.pack(fill='both', expand=True, padx=14, pady=(0, 8))

        left = tk.Frame(body, bg=self.colors['bg_card'])
        body.add(left, minsize=280)
        right = tk.Frame(body, bg=self.colors['bg_card'])
        body.add(right, minsize=420)

        tk.Label(left, text="场景列表", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 10, 'bold'),
                 anchor='w').pack(fill='x', padx=8, pady=(8, 4))
        self.scene_list = tk.Listbox(left, bg=self.colors['bg_secondary'],
                                     fg=self.colors['text_primary'], relief='flat', bd=0,
                                     font=('Segoe UI', 9),
                                     selectbackground=self.colors['accent_blue'])
        self.scene_list.pack(fill='both', expand=True, padx=8, pady=(0, 8))
        self.scene_list.bind('<<ListboxSelect>>', lambda e: self._show_selected())

        self.thumb_label = tk.Label(right, bg=self.colors['bg_secondary'], text="等待解压...",
                                    fg=self.colors['text_muted'], font=('Segoe UI', 10))
        self.thumb_label.pack(fill='both', expand=True, padx=10, pady=(10, 6))

        self.meta_text = tk.Text(right, height=6, bg=self.colors['bg_card'],
                                 fg=self.colors['text_secondary'], relief='flat', bd=0,
                                 font=('Consolas', 9), wrap='word', state='disabled')
        self.meta_text.pack(fill='x', padx=10)

        btn_frame = tk.Frame(self, bg=self.colors['bg_primary'])
        btn_frame.pack(fill='x', padx=14, pady=(0, 10))
        self.import_btn = self._button(btn_frame, "📥 导入当前场景", self._import_selected,
                                       self.colors['accent_green'])
        self.import_btn.pack(side='left', padx=4)
        self.import_btn.config(state='disabled')
        tk.Label(btn_frame, text="  直接标记这个压缩包：", bg=self.colors['bg_primary'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 9)).pack(side='left')
        for label, status, color in (
                ('❤ 收藏（保留）', 'keep', self.colors['accent_green']),
                ('❓ 待定', 'review', self.colors['bg_secondary']),
                ('🗑 可删', 'delete', self.colors['accent_orange'])):
            self._button(btn_frame, label, lambda s=status: self._mark(s), color).pack(side='left', padx=4)
        self._button(btn_frame, "关闭", self._close,
                     self.colors['accent_blue']).pack(side='right')

    def _button(self, parent, text, command, color):
        btn = tk.Label(parent, text=text, bg=color, fg='#ffffff',
                       font=('Segoe UI', 9, 'bold'), padx=10, pady=5, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        return btn

    # ---------- 解压 ----------

    def _start_extract(self):
        passwords = [p for p in self.passwords if p]
        self._extracting = True
        self.status_label.config(text="正在解压压缩包（大包可能需要几分钟）...")
        self.progress['value'] = 0

        def work():
            extractor = ZipExtractor(passwords[0] if passwords else '')
            try:
                probe = extractor.probe(self.archive_path)
                password_bytes = None
                if probe.encrypted:
                    found = extractor.find_password(self.archive_path, passwords, probe)
                    if found is None:
                        self.after(0, lambda: self._extract_failed(
                            "压缩包已加密，但设置里的密码都不匹配。\n"
                            "请先在「⚙ 设置 → 解压密码」中补充密码。"))
                        return
                    password_bytes = found[1]

                def progress(done, total, name):
                    self.after(0, lambda: self._on_progress(done, total, name))

                temp_dir = extractor.extract_or_raise(
                    self.archive_path, progress=progress, password_bytes=password_bytes)
                self.after(0, lambda: self._extract_done(temp_dir))
            except ZipError as exc:
                self.after(0, lambda e=exc: self._extract_failed(e.message))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda e=exc: self._extract_failed(str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, done, total, name):
        if total:
            self.progress['value'] = int(done * 100 / total)
        self.status_label.config(text=f"解压中 {done}/{total}: {name[:60]}")

    def _extract_failed(self, message: str):
        self._extracting = False
        self.status_label.config(text="解压失败")
        messagebox.showerror("无法预览", message, parent=self)
        self._close()

    def _extract_done(self, temp_dir: str):
        self._extracting = False
        self.temp_dir = temp_dir
        self.status_label.config(text="正在扫描场景...")
        self.update_idletasks()
        self._scan_scenes()
        if not self.items:
            self.status_label.config(text="包内没有找到场景")
            return
        self.status_label.config(text=f"找到 {len(self.items)} 个场景")
        for index, item in enumerate(self.items):
            kind = SCENE_KIND_LABELS.get(item['kind'], '场景')
            self.scene_list.insert('end', f"[{kind}] {item['name']}")
        self.scene_list.selection_set(0)
        self._show_selected()
        if self.import_btn:
            self.import_btn.config(state='normal')

    def _scan_scenes(self):
        for root, _, files in os.walk(self.temp_dir):
            for filename in files:
                if not filename.lower().endswith('.var'):
                    continue
                path = os.path.join(root, filename)
                try:
                    info = VarParser.parse_var(path)
                except Exception:
                    continue
                if info.var_type != VarType.SCENE:
                    continue
                cover = None
                if HAS_PIL:
                    try:
                        data = VarParser.get_cover_image(path)
                        if data:
                            cover = Image.open(io.BytesIO(data))
                            cover.thumbnail((520, 420))
                    except Exception:
                        cover = None
                self.items.append({
                    'name': info.name,
                    'kind': info.scene_kind,
                    'path': path,
                    'cover': cover,
                })

    def _show_selected(self):
        selection = self.scene_list.curselection()
        if not selection or selection[0] >= len(self.items):
            return
        index = selection[0]
        item = self.items[index]
        self._photos = getattr(self, '_photos', {})
        if item.get('cover') is not None:
            photo = ImageTk.PhotoImage(item['cover'])
            self._photos[index] = photo
            self.thumb_label.config(image=photo, text='')
        else:
            self.thumb_label.config(image='', text='（无预览图）')
        self.meta_text.config(state='normal')
        self.meta_text.delete('1.0', 'end')
        self.meta_text.insert('1.0',
                              f"名称: {item['name']}\n"
                              f"类型: {SCENE_KIND_LABELS.get(item['kind'], '场景')}\n"
                              f"内部路径: {os.path.relpath(item['path'], self.temp_dir)}")
        self.meta_text.config(state='disabled')

    def _import_selected(self):
        if self._importing:
            return
        if not self.database or not self.addon_dir:
            messagebox.showwarning("无法导入", "没有配置 AddonPackages 目录。", parent=self)
            return
        selection = self.scene_list.curselection()
        if not selection or selection[0] >= len(self.items):
            messagebox.showinfo("提示", "请先选择一个场景", parent=self)
            return
        item = self.items[selection[0]]
        if not messagebox.askyesno(
                "导入场景",
                f"将场景导入 AddonPackages：\n{item['name']}\n\n"
                f"会连同它需要的依赖一起导入；已有文件会跳过。继续？",
                parent=self):
            return

        self._importing = True
        self.import_btn.config(state='disabled')
        self.status_label.config(text=f"正在导入 {item['name']} ...")

        def work():
            try:
                importer = Importer(self.database, self.addon_dir, '')
                result = importer.analyze_import(self.temp_dir)
                target = next((v for v in result.main_vars if v.name == item['name']), None)
                if target is None:
                    self.after(0, lambda: self._import_done(False, "在包内没有找到该主场景", item['name']))
                    return
                result.selected_main_var = target
                result.selected_main_var_path = target._source_path or item['path']
                ok, msg = importer.execute_import(self.temp_dir, result,
                                                  source_label=self.archive_path)
                self.after(0, lambda: self._import_done(ok, msg, item['name']))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda e=exc: self._import_done(False, str(e), item['name']))

        threading.Thread(target=work, daemon=True).start()

    def _import_done(self, success: bool, message: str, scene_name: str = ''):
        self._importing = False
        self.import_btn.config(state='normal')
        if success:
            self.status_label.config(text=f"已导入，源包标为待定：{message}")
            if self.on_imported:
                self.on_imported(scene_name)
            messagebox.showinfo("导入完成", message + "\n\n源包已标为待定，试玩评分后再决定保留/删除。",
                                parent=self)
        else:
            self.status_label.config(text="导入失败")
            messagebox.showerror("导入失败", message, parent=self)

    def _mark(self, status: str):
        if self.on_status:
            result = self.on_status(status)
            if result is False:
                return
        self.status_label.config(text=f"已标记为：{ {'keep': '收藏', 'review': '待定', 'delete': '可删'}.get(status, status) }")

    def _close(self):
        if self._extracting or self._importing:
            messagebox.showinfo("请稍候", "正在处理压缩包，完成后才能关闭预览窗口。", parent=self)
            return
        if self.temp_dir and os.path.isdir(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.destroy()
