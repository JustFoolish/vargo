import os
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from core import versioning
from core.database import Database
from core.library import LibraryIndex
from core.var_parser import VarParser, VarParseError
from models import VarInfo, ImportRecord, DependencyEdge, VarType


class ImportResult:
    def __init__(self):
        self.success: bool = False
        self.main_vars: List[VarInfo] = []           # 所有找到的主var（SCENE类型）
        self.selected_main_var: Optional[VarInfo] = None
        self.main_var_paths: List[str] = []           # 所有主var的路径
        self.selected_main_var_path: Optional[str] = None
        self.main_var_exists: bool = False
        self.all_dependencies: List[VarInfo] = []      # 所有依赖（含传递）
        self.incremental_deps: List[VarInfo] = []      # 新依赖（不存在于DB的）
        self.transitive_deps: List[VarInfo] = []
        self.existing_deps: List[str] = []             # 已存在的依赖名
        self.imported_files: List[str] = []
        self.error_message: Optional[str] = None
        self.project_name: str = ""
        self.source_name: str = ""
        self.source_type: str = ""                     # 'folder' | 'var' | 'zip' | 'library'
        self.var_types: Dict[str, VarType] = {}        # 每个var的类型
        self.has_images: Dict[str, bool] = {}          # 每个var是否有图
        self.main_dep_names: Dict[str, List[str]] = {}  # 主var名 -> 它的依赖闭包（name 列表）
        self._var_index: Dict[str, str] = {}           # 内部使用的var索引
        self._temp_dir: Optional[str] = None
        self._zip_path: Optional[str] = None


class Importer:
    def __init__(self, database: Database, addon_packages_dir: str, zip_password: str = ''):
        self.database = database
        self.addon_packages_dir = addon_packages_dir
        self.thumbnail_dir = os.path.join(addon_packages_dir, '.var_thumbnails')
        self.zip_password = zip_password

    # ============================================================
    # 导入分析
    # ============================================================

    def analyze_import(self, import_dir: str) -> ImportResult:
        """分析导入目录，返回 ImportResult"""
        result = ImportResult()

        if not os.path.isdir(import_dir):
            result.error_message = f"目录不存在: {import_dir}"
            return result

        # Step 1: 扫描所有 .var 文件
        all_var_paths = self._scan_all_var_files(import_dir)
        if not all_var_paths:
            result.error_message = f"在 {import_dir} 中未找到 .var 文件"
            return result

        # Step 2: 解析所有var并分类
        parsed_vars: List[VarInfo] = []
        var_path_map: Dict[str, str] = {}  # name_lower → path
        for path in all_var_paths:
            try:
                var = VarParser.parse_var(path)
                var._source_path = path
                parsed_vars.append(var)
                var_path_map[var.name.lower()] = path
                result.var_types[var.name] = var.var_type
                result.has_images[var.name] = var.has_image
            except VarParseError:
                continue

        if not parsed_vars:
            result.error_message = f"所有 .var 文件均无法解析"
            return result

        # Step 3: 构建全局索引
        var_index = VarParser.build_var_index([import_dir])
        result._var_index = var_index

        # Step 4: 找出所有 SCENE 类型的 var（主var）
        main_vars = [v for v in parsed_vars if VarType.is_main(v.var_type)]

        # 如果没有 SCENE 类型，降级：把有依赖的var当主var
        if not main_vars:
            main_vars = [v for v in parsed_vars if v.dependencies]
        # 再降级：所有var
        if not main_vars:
            main_vars = parsed_vars

        # Step 5: 按目录分组，识别项目名
        projects = self._group_by_project(import_dir, main_vars)

        # Step 6: 收集所有主var和依赖
        existing_var_names = self._existing_var_names()

        all_main_vars = []
        all_main_var_paths = []
        all_deps_combined: Dict[str, VarInfo] = {}  # name_lower → VarInfo
        all_edges: List[Tuple[str, str]] = []

        for project_name, main_var_list in projects:
            for mv in main_var_list:
                path = mv._source_path
                all_main_vars.append(mv)
                all_main_var_paths.append(path)
                mv.project_name = project_name

                # 设置文件属性
                if path and os.path.exists(path):
                    mv.file_size = os.path.getsize(path)
                    mv.modified_at = datetime.fromtimestamp(os.path.getmtime(path))

                # 递归解析依赖
                try:
                    _, deps, edges = VarParser.parse_var_recursive(path, var_index)
                    result.main_dep_names[mv.name] = [dep.name for dep in deps]
                    for dep in deps:
                        dl = dep.name.lower()
                        if dl not in all_deps_combined:
                            all_deps_combined[dl] = dep
                            # 设置文件属性
                            dep_path = VarParser.find_var_in_index(dep.name, var_index)
                            if dep_path and os.path.exists(dep_path):
                                dep.file_size = os.path.getsize(dep_path)
                                dep.modified_at = datetime.fromtimestamp(os.path.getmtime(dep_path))
                                dep._source_path = dep_path
                            result.var_types[dep.name] = dep.var_type
                            result.has_images[dep.name] = dep.has_image
                    all_edges.extend(edges)
                except VarParseError:
                    continue

        if not all_main_vars:
            result.error_message = "未找到可导入的主var"
            return result

        # Step 7: 填充结果
        result.main_vars = all_main_vars
        result.main_var_paths = all_main_var_paths
        result.selected_main_var = all_main_vars[0]
        result.selected_main_var_path = all_main_var_paths[0]

        # 检查已存在
        if all_main_vars[0].name.lower() in {n.lower() for n in existing_var_names}:
            result.main_var_exists = True

        # 依赖去重并分类
        all_deps_list = list(all_deps_combined.values())
        result.all_dependencies = all_deps_list
        result.transitive_deps = all_deps_list

        # 区分已存在和新依赖
        existing = []
        incremental = []
        for dep in all_deps_list:
            if dep.name.lower() in {n.lower() for n in existing_var_names}:
                existing.append(dep.name)
            else:
                incremental.append(dep)
        result.existing_deps = existing
        result.incremental_deps = incremental

        result.success = True
        return result

    def analyze_single_var(self, var_path: str) -> ImportResult:
        """分析单个 .var 文件"""
        result = ImportResult()

        if not os.path.exists(var_path):
            result.error_message = f"文件不存在: {var_path}"
            return result

        try:
            main_var = VarParser.parse_var(var_path)
            main_var._source_path = var_path

            if os.path.exists(var_path):
                main_var.file_size = os.path.getsize(var_path)
                main_var.modified_at = datetime.fromtimestamp(os.path.getmtime(var_path))

            result.var_types[main_var.name] = main_var.var_type
            result.has_images[main_var.name] = main_var.has_image

            # 从文件所在目录构建索引
            search_dir = os.path.dirname(var_path)
            var_index = VarParser.build_var_index([search_dir])

            all_deps, edges = VarParser.parse_var_recursive(var_path, var_index)

            for dep in all_deps:
                dep_path = VarParser.find_var_in_index(dep.name, var_index)
                if dep_path and os.path.exists(dep_path):
                    dep.file_size = os.path.getsize(dep_path)
                    dep.modified_at = datetime.fromtimestamp(os.path.getmtime(dep_path))
                    dep._source_path = dep_path
                result.var_types[dep.name] = dep.var_type
                result.has_images[dep.name] = dep.has_image

            result.main_vars = [main_var]
            result.selected_main_var = main_var
            result.selected_main_var_path = var_path
            result.main_var_paths = [var_path]
            result.main_dep_names[main_var.name] = [dep.name for dep in all_deps]
            result.all_dependencies = all_deps
            result.transitive_deps = all_deps

            existing_var_names = self._existing_var_names()
            if main_var.name.lower() in {n.lower() for n in existing_var_names}:
                result.main_var_exists = True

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

        except VarParseError as e:
            result.error_message = str(e)

        return result

    # ============================================================
    # 导入执行
    # ============================================================

    def execute_import(self, import_dir: str, result: ImportResult, source_label: str = None,
                       extra_dep_names: Optional[List[str]] = None) -> Tuple[bool, str]:
        if not result.success:
            return False, result.error_message or "导入分析失败"

        try:
            os.makedirs(self.addon_packages_dir, exist_ok=True)
            os.makedirs(self.thumbnail_dir, exist_ok=True)

            imported_files = []
            main_var = result.selected_main_var
            main_var_path = result.selected_main_var_path

            # 动态检查主var是否已存在（以磁盘文件为准，数据库幽灵记录不算）
            main_record = self.database.get_var(main_var.name)
            main_var_exists = bool(
                main_record and main_record.file_path and os.path.exists(main_record.file_path))

            # 导入主var
            if not main_var_exists and main_var_path:
                main_dest = os.path.join(self.addon_packages_dir, os.path.basename(main_var_path))
                shutil.copy2(main_var_path, main_dest)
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
                    scene_kind=getattr(main_var, 'scene_kind', ''),
                    scene_persons=getattr(main_var, 'scene_persons', 0),
                    scene_assets=getattr(main_var, 'scene_assets', 0),
                    scene_atoms=getattr(main_var, 'scene_atoms', 0),
                    scene_bytes=getattr(main_var, 'scene_bytes', 0),
                ))

                for dep_name in main_var.dependencies:
                    self.database.add_dependency(main_var.name, dep_name)

            # 确定要导入的依赖：只导入所选主 var 的依赖闭包 + 显式补齐项
            # （多主 var 的包里，其他主 var 的依赖不应一股脑全拷进来）
            dep_by_name = {d.name.lower(): d for d in result.all_dependencies}
            candidate_vars: Dict[str, VarInfo] = {v.name.lower(): v for v in result.main_vars}
            candidate_vars.update(dep_by_name)
            wanted: Dict[str, VarInfo] = {}

            def add_dependency_tree(var: VarInfo):
                key = var.name.lower()
                if key in wanted or var.name == result.selected_main_var.name:
                    return
                wanted[key] = var
                for sub_name in var.dependencies:
                    sub_var = self._match_result_dep(sub_name, candidate_vars)
                    if sub_var is not None:
                        add_dependency_tree(sub_var)

            selected_names = result.main_dep_names.get(result.selected_main_var.name)
            if selected_names is None:
                selected_names = [d.name for d in result.all_dependencies]
            for name in selected_names:
                var = candidate_vars.get(str(name).lower())
                if var is not None:
                    add_dependency_tree(var)
            # 显式补齐项（可能来自包里另一个主 var）
            for name in (extra_dep_names or []):
                var = candidate_vars.get(str(name).lower())
                if var is not None:
                    add_dependency_tree(var)

            deps_to_import = list(wanted.values())

            # 使用预建索引查找依赖文件
            var_index = getattr(result, '_var_index', {})
            if not var_index:
                var_index = VarParser.build_var_index([import_dir])

            missing_deps = []
            imported_deps: List[Tuple[VarInfo, str]] = []

            for dep in deps_to_import:
                # 优先使用解析阶段记录的真实文件路径：meta 里的包名可能与文件名
                # 不同（如 Eosin.HandWristArmMorphs.3.var 的 meta 写成带空格的名字）
                dep_src = getattr(dep, 'file_path', None)
                if not (dep_src and os.path.exists(dep_src)):
                    dep_src = VarParser.find_var_in_index(dep.name, var_index)
                if not dep_src:
                    # 在导入目录下搜索
                    dep_src = VarParser.find_var_file_by_name(dep.name, import_dir)

                if dep_src and os.path.exists(dep_src):
                    dep_dest = os.path.join(self.addon_packages_dir, os.path.basename(dep_src))
                    if not os.path.exists(dep_dest):
                        shutil.copy2(dep_src, dep_dest)
                        imported_files.append(dep_dest)
                    imported_deps.append((dep, dep_dest))
                else:
                    missing_deps.append(dep.name)

            # 写入数据库
            for dep, dep_dest in imported_deps:
                self.database.add_var(VarInfo(
                    name=dep.name,
                    creator=dep.creator,
                    package_name=dep.package_name,
                    file_path=dep_dest,
                    dependencies=dep.dependencies,
                    installed_at=datetime.now(),
                    var_type=dep.var_type,
                    has_image=dep.has_image,
                    scene_kind=getattr(dep, 'scene_kind', ''),
                    scene_persons=getattr(dep, 'scene_persons', 0),
                    scene_assets=getattr(dep, 'scene_assets', 0),
                    scene_atoms=getattr(dep, 'scene_atoms', 0),
                    scene_bytes=getattr(dep, 'scene_bytes', 0),
                ))

            # 写入依赖边
            edges = []
            for dep in deps_to_import:
                for sub_dep in dep.dependencies:
                    edges.append(DependencyEdge(dep.name, sub_dep))
            for edge in edges:
                self.database.add_dependency(edge.depender, edge.dependee)

            # 记录导入批次（关联）
            main_creator = main_var.creator or ''
            batch_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{main_var.package_name}"
            self.database.create_batch(batch_id, source_label or import_dir, result.source_type or 'folder', main_creator)
            # 主var
            self.database.add_batch_var(batch_id, main_var.name, 'main', main_creator)
            # 所有依赖（包括已存在的）
            for dep in result.all_dependencies:
                role = 'main' if VarType.is_main(dep.var_type) else 'accessory'
                self.database.add_batch_var(batch_id, dep.name, role, dep.creator or '')

            # 生成缩略图
            self._generate_thumbnails(imported_files)

            # 构建结果消息
            total_size = sum(os.path.getsize(f) for f in imported_files if os.path.exists(f))
            size_str = self._format_size(total_size)

            msg_parts = []
            if main_var_exists:
                msg_parts.append(f"已存在 {main_var.name}")
            else:
                msg_parts.append(f"成功导入 {main_var.name}")

            imported_count = len(imported_files)
            if imported_count > 0:
                msg_parts.append(f"，已导入 {imported_count} 个依赖 (共{size_str})")

            if missing_deps:
                msg_parts.append(f"\n注意：以下依赖文件未找到: {', '.join(missing_deps[:10])}")
                if len(missing_deps) > 10:
                    msg_parts.append(f" ... 共 {len(missing_deps)} 个")

            return True, ''.join(msg_parts)

        except Exception as e:
            for f in imported_files:
                try:
                    os.remove(f)
                except Exception:
                    pass
            return False, f"导入失败: {str(e)}"

    # ============================================================
    # 缺失依赖推荐
    # ============================================================

    def find_update_targets(self, result: 'ImportResult') -> Dict[str, List[str]]:
        """检测本次导入是不是已有包的新版本。

        返回: {新版本主 var 名: [本地旧版本名, ...]}（只包含版本号更低的同包 var）
        """
        index = LibraryIndex.build(self.database, self.addon_packages_dir)
        installed_by_base: Dict[str, List[str]] = defaultdict(list)
        for name in index.installed_names:
            installed_by_base[versioning.base_name(name).lower()].append(name)

        updates: Dict[str, List[str]] = {}
        for main in result.main_vars:
            base = versioning.base_name(main.name).lower()
            new_version = versioning.version_of(main.name)
            older = [name for name in installed_by_base.get(base, [])
                     if versioning.version_of(name) < new_version]
            if older:
                updates[main.name] = sorted(older, key=versioning.version_of)
        return updates

    @staticmethod
    def _match_result_dep(dep_name: str, candidates: Dict[str, VarInfo]) -> Optional[VarInfo]:
        """在导入包的 var 集合里按依赖声明找最合适的版本。"""
        exact = candidates.get(dep_name.lower())
        if exact:
            return exact
        matches = [v for v in candidates.values()
                   if versioning.dep_satisfied_by(dep_name, v.name)]
        if not matches:
            return None
        return max(matches, key=lambda v: versioning.version_of(v.name))

    def find_missing_fills(self, result: 'ImportResult') -> Dict[str, List[Tuple[str, str]]]:
        """找出本次导入包中能补齐库内"缺失依赖"的 var。

        返回: {候选 var 名: [(缺失它的已安装 var 名, 依赖声明), ...]}
        用于在导入预览里标记"推荐导入"。
        """
        index = LibraryIndex.build(self.database, self.addon_packages_dir)
        installed = index.installed_names
        missing: List[Tuple[str, str]] = []
        for var_name in installed:
            for dep in index.requirements_of(var_name):
                if not index.satisfied(dep, installed):
                    missing.append((var_name, dep))
        if not missing:
            return {}

        candidates: Set[str] = {var.name for var in result.main_vars}
        candidates |= {var.name for var in result.all_dependencies}
        if not candidates:
            return {}

        by_base: Dict[str, List[str]] = defaultdict(list)
        for candidate in candidates:
            by_base[versioning.base_name(candidate).lower()].append(candidate)

        fills: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for depender, dep in missing:
            for candidate in by_base.get(versioning.base_name(dep).lower(), ()):
                if versioning.dep_satisfied_by(dep, candidate):
                    fills[candidate].append((depender, dep))
        return dict(fills)

    # ============================================================
    # 辅助方法
    # ============================================================

    def _existing_var_names(self) -> Set[str]:
        """真正已安装的 var 名（数据库有记录且文件存在）。"""
        names: Set[str] = set()
        for var in self.database.get_all_vars():
            if var.file_path and os.path.exists(var.file_path):
                names.add(var.name)
        return names

    def _scan_all_var_files(self, directory: str) -> List[str]:
        """递归扫描目录下所有 .var 文件"""
        var_paths = []
        for root, _, files in os.walk(directory):
            for f in files:
                if f.endswith('.var'):
                    full_path = os.path.join(root, f)
                    if VarParser.is_var_file(full_path):
                        var_paths.append(full_path)
        return var_paths

    def _group_by_project(
        self, import_dir: str, main_vars: List[VarInfo]
    ) -> List[Tuple[str, List[VarInfo]]]:
        """
        按目录层级将主var分组为项目。
        一个"项目" = 同一直接子目录下的所有SCENE类型var。
        如果所有var都在顶层，则整体作为一个项目。
        """
        if not main_vars:
            return []

        # 计算每个var相对于import_dir的深度
        def rel_depth(path):
            try:
                rel = os.path.relpath(path, import_dir)
                return len(Path(rel).parts)
            except Exception:
                return 1

        # 按直接父目录分组
        groups: Dict[str, List[VarInfo]] = {}
        for mv in main_vars:
            path = mv._source_path
            if not path:
                continue
            parent = os.path.dirname(path)
            if parent == import_dir:
                key = "__root__"
            else:
                # 找到 import_dir 下的第一级子目录
                rel = os.path.relpath(parent, import_dir)
                first_dir = rel.split(os.sep)[0]
                key = first_dir
            if key not in groups:
                groups[key] = []
            groups[key].append(mv)

        # 转换为列表
        result = []
        for key, vars_list in groups.items():
            project_name = key if key != "__root__" else os.path.basename(import_dir) or "导入项目"
            result.append((project_name, vars_list))

        return result

    def _generate_thumbnails(self, var_files: List[str]):
        try:
            from PIL import Image
            import io
        except ImportError:
            return

        os.makedirs(self.thumbnail_dir, exist_ok=True)

        for var_path in var_files:
            try:
                cover_data = VarParser.get_cover_image(var_path)
                if cover_data:
                    var_info = VarParser.parse_var(var_path)
                    img = Image.open(io.BytesIO(cover_data))
                    img.thumbnail((200, 200))
                    thumb_filename = var_info.name + '.thumb.jpg'
                    thumb_path = os.path.join(self.thumbnail_dir, thumb_filename)
                    img.convert('RGB').save(thumb_path, 'JPEG')
            except Exception:
                continue

    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"
