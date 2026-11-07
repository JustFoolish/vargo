"""源包收藏与清理窗口：根据场景评分给 zip 建议，人工确认后删除。"""
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

from core.archive_manager import (
    ArchiveInfo, ArchiveManager, DELETE, KEEP, REVIEW,
)
from gui.archive_preview import ArchivePreviewWindow

STATUS_DISPLAY = {
    KEEP: '❤ 收藏',
    REVIEW: '❓ 待定',
    DELETE: '🗑 可删',
}


class ArchiveDialog(tk.Toplevel):
    def __init__(self, parent, database, addon_dir: str, archive_dir: str,
                 colors: Dict[str, str], on_changed=None, on_save_dir=None,
                 zip_passwords=None):
        super().__init__(parent)
        self.parent = parent
        self.database = database
        self.addon_dir = addon_dir
        self.archive_dir = archive_dir or ''
        self.colors = colors
        self.on_changed = on_changed
        self.on_save_dir = on_save_dir
        self.zip_passwords = zip_passwords or []

        self.manager = ArchiveManager(database, addon_dir, self.archive_dir)
        self.infos: List[ArchiveInfo] = []
        self.filter_status = ''
        self.current_info: Optional[ArchiveInfo] = None
        self.current_scene: Optional[str] = None

        self.title("📦 源包收藏与清理")
        self.geometry("1220x780")
        self.minsize(1000, 620)
        self.configure(bg=self.colors['bg_primary'])
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self._build_ui()
        self.after(50, self._load)

    # ---------- UI ----------

    def _build_ui(self):
        header = tk.Frame(self, bg=self.colors['bg_primary'])
        header.pack(fill='x', padx=18, pady=(14, 6))

        tk.Label(header, text="📦 源包收藏与清理", bg=self.colors['bg_primary'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 16, 'bold')).pack(side='left')
        tk.Label(header, text="  按已安装场景的评分给压缩包建议；删除只删 zip，不动资源库",
                 bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
                 font=('Segoe UI', 9)).pack(side='left', padx=(8, 0))

        dir_frame = tk.Frame(self, bg=self.colors['bg_primary'])
        dir_frame.pack(fill='x', padx=18, pady=(0, 6))
        tk.Label(dir_frame, text="源包目录:", bg=self.colors['bg_primary'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 9, 'bold')).pack(side='left')
        self.dir_label = tk.Label(dir_frame, text=self.archive_dir or '（未设置）',
                                  bg=self.colors['bg_primary'], fg=self.colors['accent_blue'],
                                  font=('Segoe UI', 9), anchor='w')
        self.dir_label.pack(side='left', padx=8, fill='x', expand=True)
        self._button(dir_frame, "选择目录...", self._choose_dir,
                     self.colors['bg_secondary']).pack(side='right')
        self._button(dir_frame, "刷新", self._load,
                     self.colors['accent_blue']).pack(side='right', padx=6)

        self.summary_label = tk.Label(self, text="正在扫描...", bg=self.colors['bg_primary'],
                                      fg=self.colors['text_secondary'],
                                      font=('Segoe UI', 9), anchor='w')
        self.summary_label.pack(fill='x', padx=18, pady=(2, 4))

        filter_frame = tk.Frame(self, bg=self.colors['bg_primary'])
        filter_frame.pack(fill='x', padx=18, pady=(0, 6))
        tk.Label(filter_frame, text="筛选:", bg=self.colors['bg_primary'],
                 fg=self.colors['text_secondary'], font=('Segoe UI', 9)).pack(side='left')
        self.filter_buttons: Dict[str, tk.Label] = {}
        for label, key in (('全部', ''), ('❤ 收藏', KEEP),
                           ('❓ 待定', REVIEW), ('🗑 可删', DELETE)):
            btn = tk.Label(filter_frame, text=label, bg=self.colors['bg_secondary'],
                           fg=self.colors['text_secondary'], font=('Segoe UI', 8),
                           padx=8, pady=3, cursor='hand1')
            btn.pack(side='left', padx=2)
            btn.bind('<Button-1>', lambda e, k=key: self._set_filter(k))
            self.filter_buttons[key] = btn
        self._highlight_filter('')

        self._button(filter_frame, "标为收藏", lambda: self._set_selected_status(KEEP),
                     self.colors['accent_green']).pack(side='right', padx=2)
        self._button(filter_frame, "标为待定", lambda: self._set_selected_status(REVIEW),
                     self.colors['bg_secondary']).pack(side='right', padx=2)
        self._button(filter_frame, "标为可删", lambda: self._set_selected_status(DELETE),
                     self.colors['accent_orange']).pack(side='right', padx=2)
        self._button(filter_frame, "恢复自动", lambda: self._set_selected_status(''),
                     self.colors['bg_secondary']).pack(side='right', padx=2)
        self._button(filter_frame, "全选可删", self._select_delete,
                     self.colors['bg_secondary']).pack(side='right', padx=2)
        self._button(filter_frame, "删除选中（仅可删）", self._delete_selected,
                     self.colors['accent_red']).pack(side='right', padx=8)

        paned = tk.PanedWindow(self, orient='horizontal', bg=self.colors['bg_primary'],
                               sashwidth=6, bd=0)
        paned.pack(fill='both', expand=True, padx=18, pady=(0, 8))

        left = tk.Frame(paned, bg=self.colors['bg_card'])
        paned.add(left, minsize=650)
        right = tk.Frame(paned, bg=self.colors['bg_card'])
        paned.add(right, minsize=320)

        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass
        style.configure('Archive.Treeview',
                        background=self.colors['bg_secondary'],
                        fieldbackground=self.colors['bg_secondary'],
                        foreground=self.colors['text_primary'],
                        rowheight=25, font=('Segoe UI', 9), borderwidth=0)
        style.map('Archive.Treeview',
                  background=[('selected', self.colors['accent_blue'])],
                  foreground=[('selected', '#ffffff')])
        style.configure('Archive.Treeview.Heading',
                        background=self.colors['bg_primary'],
                        foreground=self.colors['text_secondary'],
                        font=('Segoe UI', 9, 'bold'))

        columns = ('name', 'size', 'coverage', 'unimported', 'scenes', 'auto', 'decision')
        self.tree = ttk.Treeview(left, columns=columns, show='headings',
                                 style='Archive.Treeview', selectmode='extended')
        headings = {
            'name': ('压缩包', 300), 'size': ('大小', 90),
            'coverage': ('已装/包内', 100), 'unimported': ('未导入', 120),
            'scenes': ('已装场景评分', 130), 'auto': ('建议', 90),
            'decision': ('我的决定', 90),
        }
        for col, (text, width) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor='w' if col == 'name' else 'center')
        self.tree.tag_configure(KEEP, foreground=self.colors['accent_green'],
                                background='#12301f')
        self.tree.tag_configure(DELETE, foreground=self.colors['accent_red'],
                                background='#3a1717')
        self.tree.tag_configure(REVIEW, foreground=self.colors['text_secondary'])
        self.tree.pack(fill='both', expand=True, padx=6, pady=6)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self._show_detail())

        tk.Label(right, text="压缩包详情", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 11, 'bold'),
                 anchor='w').pack(fill='x', padx=10, pady=(8, 4))

        self.detail_text = tk.Text(right, height=10, bg=self.colors['bg_secondary'],
                                   fg=self.colors['text_secondary'], relief='flat', bd=0,
                                   font=('Consolas', 9), wrap='word', state='disabled')
        self.detail_text.pack(fill='x', padx=10)

        tk.Label(right, text="已安装场景（可评分）", bg=self.colors['bg_card'],
                 fg=self.colors['text_primary'], font=('Segoe UI', 9, 'bold'),
                 anchor='w').pack(fill='x', padx=10, pady=(8, 2))
        self._button(right, "🎬 预览包内场景（含未导入）", self._preview_selected,
                     self.colors['accent_blue']).pack(fill='x', padx=10, pady=(0, 4))
        self.scene_list = tk.Listbox(right, height=8, bg=self.colors['bg_secondary'],
                                     fg=self.colors['text_primary'], relief='flat', bd=0,
                                     font=('Segoe UI', 9), selectbackground=self.colors['accent_blue'])
        self.scene_list.pack(fill='both', expand=True, padx=10)
        self.scene_list.bind('<<ListboxSelect>>', lambda e: self._select_scene())

        rate_frame = tk.Frame(right, bg=self.colors['bg_card'])
        rate_frame.pack(fill='x', padx=10, pady=6)
        for label, rating, color in (
                ('❤ 收藏', 2, self.colors['accent_green']),
                ('👍 喜欢', 1, self.colors['accent_blue']),
                ('👎 不喜欢', -1, self.colors['accent_orange']),
                ('清除', 0, self.colors['bg_secondary'])):
            self._button(rate_frame, label, lambda r=rating: self._rate_scene(r),
                         color).pack(side='left', padx=2)

        self.unimported_text = tk.Text(right, height=7, bg=self.colors['bg_secondary'],
                                       fg=self.colors['text_muted'], relief='flat', bd=0,
                                       font=('Consolas', 8), wrap='word', state='disabled')
        self.unimported_text.pack(fill='x', padx=10, pady=(2, 8))

    def _button(self, parent, text, command, color):
        btn = tk.Label(parent, text=text, bg=color, fg=self.colors['text_primary'],
                       font=('Segoe UI', 8, 'bold'), padx=8, pady=4, cursor='hand1')
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self.colors['accent_blue']))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    # ---------- 数据 ----------

    def _load(self):
        if not self.archive_dir or not os.path.isdir(self.archive_dir):
            self.summary_label.config(text="请先选择源包目录（存放下载 .zip 的目录）")
            return
        self.summary_label.config(text="正在扫描压缩包...")
        self.update_idletasks()
        try:
            self.infos = self.manager.scan()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("扫描失败", str(exc), parent=self)
            self.infos = []
        self._rebuild_tree()
        self._update_summary()

    def _rebuild_tree(self):
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        for info in self.infos:
            if self.filter_status and info.status != self.filter_status:
                continue
            values = (
                info.name,
                ArchiveManager.format_size(info.size),
                f"{info.installed_count}/{info.var_count}",
                (f"{info.unimported_count} / {ArchiveManager.format_size(info.unimported_bytes)}"
                 if info.unimported_count else '—'),
                info.scene_summary,
                STATUS_DISPLAY.get(info.auto_status, info.auto_status),
                STATUS_DISPLAY.get(info.status, info.status) + ('*' if info.manual_status else ''),
            )
            self.tree.insert('', 'end', iid=info.path, values=values, tags=(info.status,))
        for path in selected:
            if self.tree.exists(path):
                self.tree.selection_add(path)

    def _update_summary(self):
        stats = ArchiveManager.summary(self.infos)
        total_gb = stats['total'] and sum(i.size for i in self.infos)
        self.summary_label.config(
            text=(f"共 {stats['total']} 个压缩包 / {ArchiveManager.format_size(total_gb)}    "
                  f"❤ 收藏 {stats.get(KEEP, 0)} 个（{ArchiveManager.format_size(stats.get('keep_bytes', 0))}）    "
                  f"❓ 待定 {stats.get(REVIEW, 0)} 个（{ArchiveManager.format_size(stats.get('review_bytes', 0))}）    "
                  f"🗑 可删 {stats.get(DELETE, 0)} 个（{ArchiveManager.format_size(stats.get('delete_bytes', 0))}）"))

    def _set_filter(self, key: str):
        self.filter_status = key
        self._highlight_filter(key)
        self._rebuild_tree()

    def _highlight_filter(self, key: str):
        for k, btn in self.filter_buttons.items():
            active = (k == key)
            btn.configure(bg=self.colors['accent_blue'] if active else self.colors['bg_secondary'],
                          fg='#ffffff' if active else self.colors['text_secondary'])

    def _selected_infos(self) -> List[ArchiveInfo]:
        by_path = {info.path: info for info in self.infos}
        return [by_path[p] for p in self.tree.selection() if p in by_path]

    def _select_delete(self):
        paths = [info.path for info in self.infos if info.status == DELETE]
        if not paths:
            messagebox.showinfo("提示", "当前没有「可删」的压缩包", parent=self)
            return
        self.tree.selection_set(paths)

    def _preview_selected(self):
        selected = self._selected_infos()
        if not selected:
            messagebox.showinfo("提示", "请先选中一个压缩包", parent=self)
            return
        info = selected[0]
        ArchivePreviewWindow(
            self, info.path, self.colors,
            passwords=self.zip_passwords,
            on_status=lambda status, path=info.path: self._mark_path(path, status),
            database=self.database,
            addon_dir=self.addon_dir,
            on_imported=lambda name, path=info.path: self._on_preview_imported(path, name),
        )

    def _on_preview_imported(self, path: str, scene_name: str = ''):
        """预览里导入场景后，源包先标为待定，等你游玩评分后再决定保留/删除。"""
        self._mark_path(path, REVIEW)
        self._load()

    def _mark_path(self, path: str, status: str):
        info = next((item for item in self.infos if item.path == path), None)
        if not info:
            return False
        if status == DELETE and info.favorite_author_names:
            names = '、'.join(info.favorite_author_names)
            if not messagebox.askyesno(
                    "喜欢作者的作品",
                    f"这个压缩包包含喜欢作者的作品：{names}\n\n确认要手动标为可删吗？",
                    parent=self):
                return False
        self.manager.set_status(path, status)
        self.manager.refresh(info)
        if self.tree.exists(path):
            values = list(self.tree.item(path, 'values'))
            values[5] = STATUS_DISPLAY.get(info.auto_status, info.auto_status)
            values[6] = STATUS_DISPLAY.get(info.status, info.status) + (
                '*' if info.manual_status else '')
            self.tree.item(path, values=values, tags=(info.status,))
        self._update_summary()
        return True

    def _set_selected_status(self, status: str):
        selected = self._selected_infos()
        if not selected:
            messagebox.showinfo("提示", "请先选中压缩包", parent=self)
            return
        if status == DELETE:
            favorite = [info for info in selected if info.favorite_author_names]
            if favorite:
                names = sorted({n for info in favorite for n in info.favorite_author_names})
                if not messagebox.askyesno(
                        "喜欢作者的作品",
                        f"选中的压缩包包含喜欢作者的作品：\n{'、'.join(names)}\n\n"
                        f"自动建议是保留。确认要手动标为可删吗？",
                        parent=self):
                    return
        for info in selected:
            self.manager.set_status(info.path, status)
            self.manager.refresh(info)
            if self.tree.exists(info.path):
                values = list(self.tree.item(info.path, 'values'))
                values[6] = STATUS_DISPLAY.get(info.status, info.status) + (
                    '*' if info.manual_status else '')
                self.tree.item(info.path, values=values, tags=(info.status,))
        self._update_summary()

    def _delete_selected(self):
        selected = self._selected_infos()
        if not selected:
            messagebox.showinfo("提示", "请先选中压缩包", parent=self)
            return
        removable = [info for info in selected if info.status == DELETE]
        blocked = [info for info in selected if info.status != DELETE]
        if not removable:
            messagebox.showwarning("无法删除",
                                   "选中的包不是「可删」状态。\n请先标为可删，或只选择可删的包。",
                                   parent=self)
            return

        total = sum(info.size for info in removable)
        unimported = sum(info.unimported_count for info in removable)
        note = f"将永久删除 {len(removable)} 个压缩包，释放 {ArchiveManager.format_size(total)}。"
        if unimported:
            note += f"\n其中有 {unimported} 个未导入的 var，删除后会丢失。"
        favorite = sorted({n for info in removable for n in info.favorite_author_names})
        if favorite:
            note += f"\n\n注意：其中包含喜欢作者的作品（{'、'.join(favorite)}），这是你手动选择的删除。"
        note += "\n\n不会删除 AddonPackages 里已安装的 var。继续？"
        if not messagebox.askyesno("确认删除源包", note, parent=self):
            return

        deleted = 0
        freed = 0
        errors = []
        for info in removable:
            ok, msg, size = self.manager.delete(info.path)
            if ok:
                deleted += 1
                freed += size
                self.infos.remove(info)
                if self.tree.exists(info.path):
                    self.tree.delete(info.path)
            else:
                errors.append(f"{info.name}: {msg}")
        if blocked:
            errors.append(f"{len(blocked)} 个非「可删」包已跳过")
        self._rebuild_tree()
        self._update_summary()
        if self.on_changed:
            self.on_changed()
        if errors:
            messagebox.showwarning("部分完成",
                                   f"已删除 {deleted} 个，释放 {ArchiveManager.format_size(freed)}。\n\n"
                                   + '\n'.join(errors[:10]), parent=self)
        else:
            messagebox.showinfo("删除完成",
                                f"已删除 {deleted} 个压缩包，释放 {ArchiveManager.format_size(freed)}。",
                                parent=self)

    # ---------- 详情 / 评分 ----------

    def _show_detail(self):
        selected = self._selected_infos()
        if not selected:
            self.current_info = None
            return
        info = selected[0]
        self.current_info = info
        text = (
            f"{info.path}\n"
            f"大小: {ArchiveManager.format_size(info.size)}\n"
            f"包内 var: {info.var_count}  已安装: {info.installed_count}  "
            f"未导入: {info.unimported_count} ({ArchiveManager.format_size(info.unimported_bytes)})\n"
            f"已装场景: {len(info.installed_scenes)}  {info.scene_summary}\n"
            + (f"喜欢作者: {'、'.join(info.favorite_author_names)}"
               f"（{info.favorite_author_count} 个 var）\n"
               if info.favorite_author_names else "")
            + f"自动建议: {STATUS_DISPLAY.get(info.auto_status, info.auto_status)}"
            f"（{info.auto_reason}）\n"
            f"我的决定: {STATUS_DISPLAY.get(info.status, info.status)}"
            + ("（手动）" if info.manual_status else "（自动）")
        )
        self.detail_text.config(state='normal')
        self.detail_text.delete('1.0', 'end')
        self.detail_text.insert('1.0', text)
        self.detail_text.config(state='disabled')

        self.scene_list.delete(0, 'end')
        for scene in info.installed_scenes:
            if scene.rating == 2:
                status_text = '❤ 收藏'
            elif scene.author_favorite:
                status_text = '❤ 作者'
            elif scene.rating == 1:
                status_text = '👍 喜欢'
            elif scene.rating == -1:
                status_text = '👎 不喜欢'
            else:
                status_text = '· 未评分'
            self.scene_list.insert('end', f"{status_text}  {scene.name}")
        self.current_scene = None

        self.unimported_text.config(state='normal')
        self.unimported_text.delete('1.0', 'end')
        self.unimported_text.insert('1.0', "未导入 var（删除源包会丢失）:\n")
        self.unimported_text.config(state='disabled')
        if info.unimported_count:
            self.unimported_text.config(state='normal')
            self.unimported_text.insert('end', f"共 {info.unimported_count} 个，"
                                              f"{ArchiveManager.format_size(info.unimported_bytes)}\n")
            self.unimported_text.config(state='disabled')

    def _select_scene(self):
        if not self.current_info:
            return
        selection = self.scene_list.curselection()
        if not selection:
            return
        index = selection[0]
        if index < len(self.current_info.installed_scenes):
            self.current_scene = self.current_info.installed_scenes[index].name

    def _rate_scene(self, rating: int):
        if not self.current_info or not self.current_scene:
            messagebox.showinfo("提示", "请先在右侧选择一个已安装场景", parent=self)
            return
        self.database.set_var_rating(self.current_scene, rating)
        self.manager.refresh(self.current_info)
        if self.tree.exists(self.current_info.path):
            info = self.current_info
            values = list(self.tree.item(info.path, 'values'))
            values[4] = info.scene_summary
            values[5] = STATUS_DISPLAY.get(info.auto_status, info.auto_status)
            values[6] = STATUS_DISPLAY.get(info.status, info.status) + (
                '*' if info.manual_status else '')
            self.tree.item(info.path, values=values, tags=(info.status,))
        self._update_summary()
        self._show_detail()
        if self.on_changed:
            self.on_changed()

    def _choose_dir(self):
        path = filedialog.askdirectory(title="选择存放下载压缩包的目录",
                                       initialdir=self.archive_dir or os.path.dirname(self.addon_dir))
        if not path:
            return
        self.archive_dir = path
        self.dir_label.config(text=path)
        self.manager.archive_dir = path
        if self.on_save_dir:
            self.on_save_dir(path)
        self._load()

    def _close(self):
        if self.on_changed:
            self.on_changed()
        self.destroy()
