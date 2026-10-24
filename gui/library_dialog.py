"""从资料库导入对话框"""
import io
import os
import shutil
import threading
from datetime import datetime
from typing import Callable, List, Optional, Dict
from tkinter import Toplevel, Frame, Label, Entry, messagebox, filedialog

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

from core.database import Database
from core.var_parser import VarParser, VarParseError
from core.importer import Importer, ImportResult
from models import VarInfo, VarType
from gui.canvas_list import VarCanvas


class LibraryImportDialog:
    def __init__(
        self,
        parent,
        database: Database,
        importer: Importer,
        config: dict,
        on_import_complete: Callable,
    ):
        self.parent = parent
        self.database = database
        self.importer = importer
        self.config = config
        self.on_import_complete = on_import_complete

        self.library_vars: List[VarInfo] = []
        self.var_index: Dict[str, str] = {}
        self.is_loading = False
        self.selected_var: Optional[VarInfo] = None

        self.colors = {
            'bg_primary': '#1a2634',
            'bg_secondary': '#243447',
            'bg_card': '#2d3f54',
            'bg_card_hover': '#374a5e',
            'accent_blue': '#4a9eff',
            'accent_green': '#2ecc71',
            'accent_red': '#e74c3c',
            'accent_orange': '#f39c12',
            'text_primary': '#ffffff',
            'text_secondary': '#a0b4c8',
            'text_muted': '#6b7d8f',
            'border': '#3d5066',
        }

        self._create_dialog()

    def _create_dialog(self):
        self.dialog = Toplevel(self.parent)
        self.dialog.title("从资料库导入")
        self.dialog.geometry("700x550")
        self.dialog.resizable(True, True)
        self.dialog.minsize(600, 400)
        self.dialog.transient(self.parent)
        self.dialog.grab_set()
        self.dialog.configure(bg=self.colors['bg_primary'])

        # 居中
        self.dialog.update_idletasks()
        pw, ph = self.parent.winfo_width(), self.parent.winfo_height()
        dw, dh = 700, 550
        px, py = self.parent.winfo_x(), self.parent.winfo_y()
        self.dialog.geometry(f"{dw}x{dh}+{px + (pw - dw) // 2}+{py + (ph - dh) // 2}")

        self.dialog.columnconfigure(0, weight=1)
        self.dialog.rowconfigure(2, weight=1)

        self._create_header()
        self._create_search_bar()
        self._create_var_list()
        self._create_footer()

        # 异步加载资料库
        self._load_library()

    def _create_header(self):
        header = Frame(self.dialog, bg=self.colors['bg_primary'])
        header.grid(row=0, column=0, sticky='ew', padx=20, pady=(20, 10))

        Label(
            header, text="从资料库导入",
            bg=self.colors['bg_primary'], fg=self.colors['text_primary'],
            font=('Segoe UI', 16, 'bold')
        ).pack(side='left')

        self.status_label = Label(
            header, text="正在加载...",
            bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
            font=('Segoe UI', 10)
        )
        self.status_label.pack(side='right')

    def _create_search_bar(self):
        search_frame = Frame(self.dialog, bg=self.colors['bg_primary'])
        search_frame.grid(row=1, column=0, sticky='ew', padx=20, pady=(0, 10))
        search_frame.columnconfigure(0, weight=1)

        self.search_entry = Entry(
            search_frame, font=('Segoe UI', 11),
            bg=self.colors['bg_secondary'], fg=self.colors['text_primary'],
            insertbackground=self.colors['text_primary'], relief='flat', bd=0
        )
        self.search_entry.grid(row=0, column=0, sticky='ew')
        self.search_entry.insert(0, '')
        self.search_entry.bind('<KeyRelease>', lambda e: self._on_search())

        Label(
            search_frame, text="🔍", bg=self.colors['bg_primary'],
            fg=self.colors['text_secondary'], font=('Segoe UI', 12)
        ).grid(row=0, column=1, padx=(8, 0))

    def _create_var_list(self):
        list_frame = Frame(self.dialog, bg=self.colors['bg_secondary'])
        list_frame.grid(row=2, column=0, sticky='nsew', padx=20, pady=(0, 10))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self.var_canvas = VarCanvas(
            list_frame,
            item_height=100, thumb_size=80,
            on_select=self._on_list_select,
        )
        self.var_canvas.grid(row=0, column=0, sticky='nsew')

    def _create_footer(self):
        footer = Frame(self.dialog, bg=self.colors['bg_primary'])
        footer.grid(row=3, column=0, sticky='ew', padx=20, pady=(0, 20))

        # 选择信息
        self.selection_label = Label(
            footer, text="",
            bg=self.colors['bg_primary'], fg=self.colors['text_secondary'],
            font=('Segoe UI', 10)
        )
        self.selection_label.pack(side='left')

        # 按钮
        btn_frame = Frame(footer, bg=self.colors['bg_primary'])
        btn_frame.pack(side='right')

        self._make_btn(btn_frame, "导入选中", self._on_import,
                       self.colors['accent_green'], wide=True).pack(side='left', padx=3)
        self._make_btn(btn_frame, "清理重复", self._clean_duplicates,
                       self.colors['accent_red']).pack(side='left', padx=3)
        self._make_btn(btn_frame, "关闭", self.dialog.destroy,
                       self.colors['text_muted']).pack(side='left', padx=3)

    def _make_btn(self, parent, text, command, color, wide=False):
        btn = Label(
            parent, text=text, bg=color, fg=self.colors['text_primary'],
            font=('Segoe UI', 10, 'bold' if wide else 'normal'),
            padx=12 if wide else 10, pady=6, cursor='hand1'
        )
        btn.bind('<Button-1>', lambda e: command())
        btn.bind('<Enter>', lambda e: btn.configure(bg=self._lighten(color, 10)))
        btn.bind('<Leave>', lambda e: btn.configure(bg=color))
        return btn

    def _lighten(self, hex_color: str, amount: int) -> str:
        try:
            hex_color = hex_color.lstrip('#')
            r = min(255, int(hex_color[0:2], 16) + amount)
            g = min(255, int(hex_color[2:4], 16) + amount)
            b = min(255, int(hex_color[4:6], 16) + amount)
            return f'#{r:02x}{g:02x}{b:02x}'
        except Exception:
            return hex_color

    # ============================================================
    # 加载资料库
    # ============================================================

    def _load_library(self):
        self.is_loading = True
        self.status_label.config(text="正在加载...")

        def do_load():
            library_dirs = self.config.get('library_dirs', [])
            if not library_dirs:
                self.dialog.after(0, lambda: self._on_load_error("未配置资料库目录。请先在设置中添加。"))
                return

            all_vars = []
            all_index = {}

            for lib_dir in library_dirs:
                if not os.path.isdir(lib_dir):
                    continue
                # 扫描 SCENE 类型 var
                scene_vars, index = self._scan_library_dir(lib_dir)
                all_vars.extend(scene_vars)
                all_index.update(index)

            all_vars.sort(key=lambda v: v.name.lower())
            # 去重
            seen = set()
            unique_vars = []
            for v in all_vars:
                key = v.name.lower()
                if key not in seen:
                    seen.add(key)
                    unique_vars.append(v)

            self.library_vars = unique_vars
            self.filtered_vars = list(unique_vars)
            self.var_index = all_index

            self.dialog.after(0, lambda: self._on_load_complete())

        threading.Thread(target=do_load, daemon=True).start()

    def _scan_library_dir(self, lib_dir: str):
        """扫描资料库目录，返回 (SCENE类型var列表, var索引)"""
        scene_vars = []
        var_index = VarParser.build_var_index([lib_dir])

        scanned_paths = set()
        for name_lower, path in var_index.items():
            norm_path = os.path.normpath(path).lower()
            if norm_path in scanned_paths:
                continue
            scanned_paths.add(norm_path)

            if not VarParser.is_var_file(path):
                continue

            try:
                var = VarParser.parse_var(path)
                if VarType.is_main(var.var_type):
                    var._source_path = path
                    if os.path.exists(path):
                        var.file_size = os.path.getsize(path)
                    scene_vars.append(var)
            except VarParseError:
                continue

        return scene_vars, var_index

    def _on_load_complete(self):
        self.is_loading = False
        count = len(self.library_vars)
        self.status_label.config(text=f"共 {count} 个场景/人物")

        existing_names = {n.lower() for n in self._existing_var_names()}
        self.var_canvas.clear()
        for var in self.library_vars:
            is_existing = var.name.lower() in existing_names
            size_mb = var.file_size / 1024 / 1024 if var.file_size else 0
            info_text = f"{size_mb:.1f}MB" if size_mb > 0 else ""
            if is_existing:
                info_text = ("[已存在] " + info_text).strip()
            self.var_canvas.add_item(
                var_name=var.name,
                creator=var.creator,
                package_name=var.package_name,
                thumb_path=self._thumb_path_for(var),
                data=var,
                info_text=info_text,
                var_type=var.var_type.value if var.var_type else '',
            )
        self.var_canvas.render()

        # 后台生成缩略图
        self._generate_thumbnails_background()

    def _thumb_path_for(self, var: VarInfo) -> Optional[str]:
        """返回 var 的缩略图缓存路径（可能还不存在）"""
        thumb_dir = self.importer.thumbnail_dir
        thumb_path = os.path.join(thumb_dir, var.name + '.thumb.jpg')
        if os.path.exists(thumb_path):
            return thumb_path
        return None

    def _generate_thumbnails_background(self):
        """后台线程为所有 var 生成缩略图缓存"""
        if not HAS_PIL:
            return

        def do_generate():
            os.makedirs(self.importer.thumbnail_dir, exist_ok=True)
            for var in self.library_vars:
                if not var._source_path or not os.path.exists(var._source_path):
                    continue
                thumb_path = os.path.join(self.importer.thumbnail_dir, var.name + '.thumb.jpg')
                if os.path.exists(thumb_path):
                    self.dialog.after(0, self.var_canvas.render)
                    continue
                try:
                    cover = VarParser.get_cover_image(var._source_path)
                    if cover:
                        img = Image.open(io.BytesIO(cover))
                        img.thumbnail((200, 200))
                        img.convert('RGB').save(thumb_path, 'JPEG')
                        self.dialog.after(0, self.var_canvas.render)
                except Exception:
                    pass

        threading.Thread(target=do_generate, daemon=True).start()

    def _on_load_error(self, msg: str):
        self.is_loading = False
        self.status_label.config(text="加载失败")

    def _on_list_select(self, item: dict):
        """VarCanvas 选中回调"""
        var = item.get('data')
        if var and isinstance(var, VarInfo):
            self.selected_var = var
            dep_count = len(var.dependencies)
            size_mb = var.file_size / 1024 / 1024 if var.file_size else 0
            self.selection_label.config(
                text=f"已选择: {var.name} | 创建者: {var.creator} | "
                     f"大小: {size_mb:.1f}MB | 直接依赖: {dep_count} 个"
            )

    def _clean_duplicates(self):
        """删除资料库中与当前库重复的 var 文件"""
        if not self.library_vars:
            return

        existing_names = {n.lower() for n in self._existing_var_names()}
        duplicates = [v for v in self.library_vars
                     if v._source_path
                     and v.name.lower() in existing_names
                     and os.path.exists(v._source_path)]

        if not duplicates:
            messagebox.showinfo("清理重复", "没有发现重复的 var。", parent=self.dialog)
            return

        dup_list = "\n".join(f"  - {v.name}" for v in duplicates[:15])
        if len(duplicates) > 15:
            dup_list += f"\n  ... 及其他 {len(duplicates) - 15} 个"

        confirm = messagebox.askyesno(
            "清理重复",
            f"将删除资料库中与当前库重复的 {len(duplicates)} 个 var 文件：\n\n"
            f"{dup_list}\n\n"
            f"此操作不可撤消，确认？",
            parent=self.dialog
        )
        if not confirm:
            return

        deleted = 0
        errors = []
        for var in duplicates:
            try:
                os.remove(var._source_path)
                deleted += 1
            except Exception as e:
                errors.append(f"{var.name}: {e}")

        # 重新加载
        self.status_label.config(text="正在刷新...")
        self._load_library()

        msg = f"已删除 {deleted} 个重复文件"
        if errors:
            msg += f"\n{len(errors)} 个失败"
        messagebox.showinfo("完成", msg, parent=self.dialog)

    # ============================================================
    # 导入
    # ============================================================

    def _on_import(self):
        if not self.selected_var:
            messagebox.showwarning("提示", "请先选择要导入的场景/人物", parent=self.dialog)
            return

        var = self.selected_var
        var_path = var._source_path

        if not var_path or not os.path.exists(var_path):
            messagebox.showerror("错误", f"找不到文件: {var.name}", parent=self.dialog)
            return

        # 获取该var所在的资料库目录
        lib_dir = os.path.dirname(var_path)
        # 找到对应的 library_dirs 配置项
        library_dirs = self.config.get('library_dirs', [])
        actual_lib_dir = None
        for ld in library_dirs:
            if os.path.commonpath([ld, var_path]) == os.path.normpath(ld):
                actual_lib_dir = ld
                break
        if not actual_lib_dir:
            actual_lib_dir = lib_dir

        # 构建导入分析
        result = ImportResult()
        result.source_name = var.name

        # 解析主var
        try:
            main_var = VarParser.parse_var(var_path)
            main_var._source_path = var_path
            if os.path.exists(var_path):
                main_var.file_size = os.path.getsize(var_path)
        except VarParseError as e:
            messagebox.showerror("错误", f"解析失败: {e}", parent=self.dialog)
            return

        result.main_vars = [main_var]
        result.selected_main_var = main_var
        result.selected_main_var_path = var_path
        result.main_var_paths = [var_path]

        existing_var_names = set(self._existing_var_names())
        if main_var.name.lower() in {n.lower() for n in existing_var_names}:
            result.main_var_exists = True

        # 构建索引（资料库 + 当前库）
        all_search_dirs = [actual_lib_dir, self.importer.addon_packages_dir]
        var_index = VarParser.build_var_index(all_search_dirs)
        result._var_index = var_index

        # 递归解析依赖
        _, all_deps, edges = VarParser.parse_var_recursive(var_path, var_index)
        result.all_dependencies = all_deps
        result.transitive_deps = all_deps
        for dep in all_deps:
            result.var_types[dep.name] = dep.var_type
            result.has_images[dep.name] = dep.has_image

        existing = []
        incremental = []
        for dep in all_deps:
            if dep.name.lower() in {n.lower() for n in existing_var_names}:
                existing.append(dep.name)
            else:
                incremental.append(dep)
        result.existing_deps = existing
        result.incremental_deps = incremental
        result.success = True

        result.source_type = 'library'

        # 确认对话框
        dep_preview = "\n".join([f"  - {d.name} ({VarType.label(d.var_type)})" for d in all_deps[:10]])
        if len(all_deps) > 10:
            dep_preview += f"\n  ... 共 {len(all_deps)} 个依赖"

        confirm_msg = (
            f"确认导入?\n\n"
            f"场景/人物: {main_var.name}\n"
            f"创建者: {main_var.creator}\n"
            f"类型: {VarType.label(main_var.var_type)}\n\n"
            f"所有依赖 ({len(all_deps)}):\n{dep_preview}\n\n"
            f"其中已存在: {len(existing)} 个\n"
            f"新依赖: {len(incremental)} 个"
        )

        if result.main_var_exists:
            confirm_msg = f"[已存在] {confirm_msg}\n\n注意：主var已存在，将只导入新依赖。"

        if not messagebox.askyesno("确认导入", confirm_msg, parent=self.dialog):
            return

        # 执行导入
        self.status_label.config(text="正在导入...")

        def do_import():
            # 拷贝文件
            os.makedirs(self.importer.addon_packages_dir, exist_ok=True)
            imported_files = []

            try:
                # 主var
                if not result.main_var_exists:
                    main_dest = os.path.join(
                        self.importer.addon_packages_dir, os.path.basename(var_path)
                    )
                    shutil.copy2(var_path, main_dest)
                    imported_files.append(main_dest)

                    self.database.add_var(VarInfo(
                        name=main_var.name,
                        creator=main_var.creator,
                        package_name=main_var.package_name,
                        file_path=main_dest,
                        dependencies=main_var.dependencies,
                        installed_at=datetime.now(),
                        var_type=main_var.var_type,
                        has_image=main_var.has_image,
                    ))
                    for dep_name in main_var.dependencies:
                        self.database.add_dependency(main_var.name, dep_name)

                # 依赖
                missing = []
                for dep in result.incremental_deps:
                    dep_src = VarParser.find_var_in_index(dep.name, var_index)
                    if dep_src and os.path.exists(dep_src):
                        dep_dest = os.path.join(
                            self.importer.addon_packages_dir, os.path.basename(dep_src)
                        )
                        if not os.path.exists(dep_dest):
                            shutil.copy2(dep_src, dep_dest)
                            imported_files.append(dep_dest)
                        self.database.add_var(VarInfo(
                            name=dep.name,
                            creator=dep.creator,
                            package_name=dep.package_name,
                            file_path=dep_dest,
                            dependencies=dep.dependencies,
                            installed_at=datetime.now(),
                            var_type=dep.var_type,
                            has_image=dep.has_image,
                        ))
                    else:
                        missing.append(dep.name)

                # 依赖边
                for dep in all_deps:
                    for sub_dep in dep.dependencies:
                        self.database.add_dependency(dep.name, sub_dep)

                # 缩略图
                self.importer._generate_thumbnails(imported_files)

                total_size = sum(os.path.getsize(f) for f in imported_files if os.path.exists(f))
                size_str = self._format_size(total_size)

                msg = f"导入完成: {main_var.name}\n已导入 {len(imported_files)} 个文件 (共{size_str})"
                if missing:
                    msg += f"\n未找到的依赖 ({len(missing)}):\n" + "\n".join(missing[:5])

                self.dialog.after(0, lambda: self._on_import_done(msg))
                self.dialog.after(0, self.on_import_complete)

            except Exception as e:
                self.dialog.after(0, lambda: self._on_import_error(str(e)))

        threading.Thread(target=do_import, daemon=True).start()

    def _on_import_done(self, msg: str):
        self.status_label.config(text="导入完成")
        messagebox.showinfo("导入结果", msg, parent=self.dialog)
        # 刷新列表，更新"已存在"标记，不关闭对话框
        existing_names = {n.lower() for n in self._existing_var_names()}
        for item in self.var_canvas.filtered_items:
            var = item.get('data')
            if var and isinstance(var, VarInfo):
                is_existing = var.name.lower() in existing_names
                info_parts = []
                size_mb = var.file_size / 1024 / 1024 if var.file_size else 0
                if size_mb > 0:
                    info_parts.append(f"{size_mb:.1f}MB")
                if is_existing:
                    info_parts.append("[已存在]")
                item['info_text'] = " ".join(info_parts)
        self.var_canvas.render()
        self.status_label.config(text=f"共 {len(self.library_vars)} 个场景/人物")

    def _on_import_error(self, error: str):
        self.status_label.config(text="导入失败")
        messagebox.showerror("导入失败", error, parent=self.dialog)

    def _existing_var_names(self) -> set:
        """真正已安装的 var 名（数据库有记录且文件存在），幽灵记录不算。"""
        names = set()
        for var in self.database.get_all_vars():
            if var.file_path and os.path.exists(var.file_path):
                names.add(var.name)
        return names

    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"


def show_library_dialog(parent, database, importer, config, on_complete):
    LibraryImportDialog(parent, database, importer, config, on_complete)
