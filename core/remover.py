import os
from typing import List, Set, Dict, Optional, Tuple

from core.database import Database
from core.var_parser import VarParser
from models import BatchDeletionPlan, DeletionPlan, ImportRecord


class Remover:
    def __init__(self, database: Database, addon_packages_dir: str):
        self.database = database
        self.addon_packages_dir = addon_packages_dir
        self.thumbnail_dir = os.path.join(addon_packages_dir, '.var_thumbnails')

    def _resolve_var_name(self, dep_name: str) -> Optional[str]:
        """将依赖声明名解析为数据库中实际存储的 var 名。
        例如 'Creator.Package.latest' → 'Creator.Package.2'"""
        if self.database.get_var(dep_name):
            return dep_name
        # 模糊匹配
        all_names = self.database.get_all_var_names()
        for name in all_names:
            if VarParser._match_var_name(dep_name, name):
                return name
        return None

    def analyze_deletion(self, main_var_name: str) -> Optional[DeletionPlan]:
        var_info = self.database.get_var(main_var_name)
        if not var_info:
            return None

        # Step 1: 递归收集所有传递依赖
        all_transitive_deps: Set[str] = set()
        to_visit = list(var_info.dependencies)
        while to_visit:
            dep = to_visit.pop()
            # 将依赖声明名解析为实际存储名，避免 .latest 不匹配
            resolved = self._resolve_var_name(dep)
            dep_key = resolved or dep
            if dep_key not in all_transitive_deps:
                all_transitive_deps.add(dep_key)
                if resolved:
                    dep_var = self.database.get_var(resolved)
                else:
                    dep_var = None
                if dep_var:
                    for sub_dep in dep_var.dependencies:
                        sub_resolved = self._resolve_var_name(sub_dep) or sub_dep
                        if sub_resolved not in all_transitive_deps:
                            to_visit.append(sub_resolved)

        # Step 2: 删除范围 = 主var + 所有传递依赖
        deletion_scope = all_transitive_deps | {main_var_name}

        # Step 3: 对每个传递依赖，检查是否有外部依赖者
        protected: Set[str] = set()

        def protect_chain(dep_name: str):
            """保护一个依赖，并级联保护它的所有传递依赖"""
            if dep_name in protected:
                return
            protected.add(dep_name)
            resolved = self._resolve_var_name(dep_name)
            dep_var = self.database.get_var(resolved) if resolved else None
            if dep_var:
                for sub_dep in dep_var.dependencies:
                    sub_resolved = self._resolve_var_name(sub_dep) or sub_dep
                    protect_chain(sub_resolved)

        for dep in all_transitive_deps:
            dependents = set(self._get_dependents_list(dep))
            external_dependents = dependents - deletion_scope
            if external_dependents:
                protect_chain(dep)

        deletable = sorted(all_transitive_deps - protected)
        protected_list = sorted(protected)

        protected_with_dependents: Dict[str, List[str]] = {}
        for dep in protected_list:
            protected_with_dependents[dep] = self._get_dependents_list(dep)

        # Step 4: 查询批次关联信息
        batch_id = None
        batch_vars = []
        batches = self.database.get_batches_for_var(main_var_name)
        if batches:
            # 使用最近的一个批次
            latest_batch = batches[0]
            batch_id = latest_batch.get('batch_id')
            if batch_id:
                batch_var_records = self.database.get_batch_vars(batch_id)
                batch_vars = [
                    f"{r['var_name']} (by {r.get('creator', 'Unknown')})"
                    for r in batch_var_records
                    if r['var_name'] != main_var_name and r.get('exists_in_db')
                ]

        return DeletionPlan(
            main_var=main_var_name,
            incremental_deps=sorted(all_transitive_deps),
            deletable_deps=deletable,
            protected_deps=protected_list,
            protected_deps_with_dependents=protected_with_dependents,
            all_related=[main_var_name] + sorted(all_transitive_deps),
            batch_id=batch_id,
            batch_vars=batch_vars,
        )

    def _get_dependents_list(self, var_name: str) -> List[str]:
        dependents: Set[str] = set()
        var_lower = var_name.lower()

        direct_dependents = self.database.get_dependents(var_name)
        for dep in direct_dependents:
            if dep != var_name:
                dependents.add(dep)

        all_edges = self.database.get_all_dependency_edges()
        for edge in all_edges:
            if edge.depender.lower() == var_lower:
                continue
            # 精确匹配
            if edge.dependee.lower() == var_lower:
                dependents.add(edge.depender)
            # 模糊匹配：处理 .latest vs 精确版本号 的情况
            # 例如 edge: A->LibVaM.Lan.latest, 查找 LibVaM.Lan.2 的依赖者时也能匹配
            elif VarParser._match_var_name(edge.dependee, var_name):
                dependents.add(edge.depender)
            # 反向：edge: A->LibVaM.Lan.2, 查找时用了 LibVaM.Lan.latest
            elif VarParser._match_var_name(var_name, edge.dependee):
                dependents.add(edge.depender)

        return sorted(dependents)

    def execute_deletion(self, main_var_name: str, plan: DeletionPlan) -> Tuple[bool, str]:
        try:
            deleted_files = []
            not_found_files = []
            errors = []
            files_to_delete = []  # 记录要删除的文件路径及其大小

            # 首先从数据库获取主var的文件路径
            var_record = self.database.get_var(main_var_name)
            main_file = None
            if var_record and var_record.file_path and os.path.exists(var_record.file_path):
                main_file = var_record.file_path
            else:
                # 使用新的匹配逻辑查找
                main_file = VarParser.find_var_file_by_name(main_var_name, self.addon_packages_dir)

            # 收集要删除的文件（计算大小后再删除）
            if main_file and os.path.exists(main_file):
                files_to_delete.append((main_file, os.path.getsize(main_file)))
            else:
                not_found_files.append(main_var_name)

            # 收集依赖文件
            for dep in plan.deletable_deps:
                dep_file = None

                # 首先尝试从数据库获取文件路径
                dep_record = self.database.get_var(dep)
                if dep_record and dep_record.file_path and os.path.exists(dep_record.file_path):
                    dep_file = dep_record.file_path
                else:
                    # 使用新的匹配逻辑在addon目录中查找
                    dep_file = VarParser.find_var_file_by_name(dep, self.addon_packages_dir)

                if dep_file:
                    files_to_delete.append((dep_file, os.path.getsize(dep_file)))
                else:
                    not_found_files.append(dep)

            # 删除缩略图
            main_thumb = os.path.join(self.thumbnail_dir, main_var_name + '.thumb.jpg')
            if os.path.exists(main_thumb):
                os.remove(main_thumb)

            # 执行删除
            for file_path, size in files_to_delete:
                try:
                    os.remove(file_path)
                    deleted_files.append(file_path)
                except Exception as e:
                    errors.append(f"删除文件失败 {file_path}: {e}")

            # 删除数据库记录
            self.database.remove_var(main_var_name)
            self.database.remove_dependencies_for(main_var_name)
            for dep in plan.deletable_deps:
                self.database.remove_var(dep)
                self.database.remove_dependencies_for(dep)

            # 删除依赖的缩略图
            for dep in plan.deletable_deps:
                thumb_file = os.path.join(self.thumbnail_dir, dep + '.thumb.jpg')
                if os.path.exists(thumb_file):
                    os.remove(thumb_file)

            # 计算删除的文件总大小
            total_size = sum(size for _, size in files_to_delete)
            size_str = self._format_size(total_size)

            msg = f"成功删除 {main_var_name}"
            if deleted_files:
                msg += f"及 {len(deleted_files)} 个文件 (共{size_str})"
            if not_found_files:
                msg += f"\n文件未找到: {', '.join(not_found_files)}"
            if errors:
                msg += f"\n错误: {'; '.join(errors)}"

            return True, msg

        except Exception as e:
            return False, f"删除失败: {str(e)}"

    # ============================================================
    # 批次删除（溯源资料包删除）
    # ============================================================

    def analyze_batch_deletion(self, batch_id: str) -> Optional[BatchDeletionPlan]:
        """分析批次删除，返回 BatchDeletionPlan。
        批次内部依赖关系忽略，但被批次外 var 依赖的会受保护。"""
        batch_info = self.database.get_batch(batch_id)
        if not batch_info:
            return None

        # 批次中所有仍存在于 vars 表的 var
        batch_scope_set: Set[str] = set(self.database.get_batch_var_names(batch_id))
        if not batch_scope_set:
            return None

        # 批次中所有 var（含已不存在的），用于判断"外部依赖者"
        all_batch_vars = self.database.get_batch_vars(batch_id)
        all_batch_var_names: Set[str] = set(r['var_name'] for r in all_batch_vars)

        # 批次中的主 var
        main_vars = [r['var_name'] for r in all_batch_vars
                     if r.get('role') == 'main' and r['var_name'] in batch_scope_set]

        # 对每个 var 检查外部依赖者
        protected: Set[str] = set()

        def protect_chain(dep_name: str):
            """级联保护：保护 dep_name 及其所有传递依赖"""
            if dep_name in protected:
                return
            if dep_name not in batch_scope_set:
                return  # 不在批次范围内，不需要保护（本来就不删除）
            protected.add(dep_name)
            dep_var = self.database.get_var(dep_name)
            if dep_var:
                for sub_dep in dep_var.dependencies:
                    sub_resolved = self._resolve_var_name(sub_dep) or sub_dep
                    protect_chain(sub_resolved)

        for var_name in batch_scope_set:
            dependents = set(self._get_dependents_list(var_name))
            # 外部依赖者 = 依赖者不在批次所有 var 中
            external_dependents = dependents - all_batch_var_names
            if external_dependents:
                protect_chain(var_name)

        deletable = sorted(batch_scope_set - protected)
        protected_list = sorted(protected)

        protected_with_dependents: Dict[str, List[str]] = {}
        for dep in protected_list:
            all_deps = self._get_dependents_list(dep)
            # 只显示外部依赖者
            external = [d for d in all_deps if d not in all_batch_var_names]
            protected_with_dependents[dep] = external

        return BatchDeletionPlan(
            batch_id=batch_id,
            source_path=batch_info.get('source_path', ''),
            source_type=batch_info.get('source_type', ''),
            imported_at=batch_info.get('imported_at', ''),
            main_vars=main_vars,
            batch_scope=sorted(batch_scope_set),
            deletable_vars=deletable,
            protected_vars=protected_list,
            protected_with_dependents=protected_with_dependents,
        )

    def execute_batch_deletion(self, plan: BatchDeletionPlan) -> Tuple[bool, str]:
        """执行批次删除"""
        try:
            files_to_delete: List[Tuple[str, int]] = []
            not_found: List[str] = []
            errors: List[str] = []

            for var_name in plan.deletable_vars:
                var_record = self.database.get_var(var_name)
                file_path = None

                if var_record and var_record.file_path and os.path.exists(var_record.file_path):
                    file_path = var_record.file_path
                else:
                    file_path = VarParser.find_var_file_by_name(var_name, self.addon_packages_dir)

                if file_path and os.path.exists(file_path):
                    files_to_delete.append((file_path, os.path.getsize(file_path)))
                else:
                    not_found.append(var_name)

            # 删除文件 + 缩略图
            for file_path, _ in files_to_delete:
                try:
                    os.remove(file_path)
                except Exception as e:
                    errors.append(f"删除文件失败 {file_path}: {e}")

            for var_name in plan.deletable_vars:
                thumb = os.path.join(self.thumbnail_dir, var_name + '.thumb.jpg')
                if os.path.exists(thumb):
                    try:
                        os.remove(thumb)
                    except Exception:
                        pass

            # 删除数据库记录
            for var_name in plan.deletable_vars:
                self.database.remove_var(var_name)
                self.database.remove_dependencies_for(var_name)

            # 计算统计
            total_size = sum(size for _, size in files_to_delete)
            size_str = self._format_size(total_size)

            msg_parts = [f"批次删除完成"]
            msg_parts.append(f"已删除 {len(plan.deletable_vars)} 个 var (共{size_str})")
            if plan.protected_vars:
                msg_parts.append(f"已保护 {len(plan.protected_vars)} 个 var（被外部依赖）")
            if not_found:
                msg_parts.append(f"文件未找到: {', '.join(not_found[:5])}")
            if errors:
                msg_parts.append(f"错误: {'; '.join(errors[:3])}")

            return True, '\n'.join(msg_parts)

        except Exception as e:
            return False, f"批次删除失败: {str(e)}"

    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} TB"

    def get_all_imported_main_vars(self) -> List[str]:
        records = self.database.get_all_import_records()
        return [r.main_var_name for r in records]

    def get_var_info(self, var_name: str) -> Optional[dict]:
        var = self.database.get_var(var_name)
        if not var:
            return None
        return {
            'name': var.name,
            'creator': var.creator,
            'package_name': var.package_name,
            'dependencies': var.dependencies,
            'file_size': var.file_size,
            'modified_at': var.modified_at,
            'installed_at': var.installed_at,
            'file_path': var.file_path if hasattr(var, 'file_path') and var.file_path else None
        }

    def get_var_detailed_info(self, var_name: str) -> Optional[dict]:
        """获取var的详细信息，包括依赖和被依赖情况"""
        var = self.database.get_var(var_name)
        if not var:
            return None

        # 获取该var依赖的列表
        dependencies = var.dependencies or []

        # 获取依赖该var的列表（反向依赖 — 用模糊匹配）
        deps_raw = self._get_dependents_list(var_name)

        # 检查每个依赖是否存在数据库中
        dep_details = []
        for dep in dependencies:
            dep_var = self.database.get_var(dep)
            if dep_var:
                dep_details.append({
                    'name': dep,
                    'creator': dep_var.creator,
                    'package_name': dep_var.package_name,
                    'exists': True
                })
            else:
                dep_details.append({
                    'name': dep,
                    'creator': 'Unknown',
                    'package_name': 'Unknown',
                    'exists': False
                })

        # 检查每个反向依赖的详细信息
        dependent_details = []
        for dep_name in deps_raw:
            dep_var = self.database.get_var(dep_name)
            if dep_var:
                dependent_details.append({
                    'name': dep_name,
                    'creator': dep_var.creator,
                    'package_name': dep_var.package_name,
                    'exists': True
                })
            else:
                dependent_details.append({
                    'name': dep_name,
                    'creator': 'Unknown',
                    'package_name': 'Unknown',
                    'exists': False
                })

        return {
            'name': var.name,
            'creator': var.creator,
            'package_name': var.package_name,
            'dependencies': dep_details,
            'dependents': dependent_details,
            'file_size': var.file_size,
            'modified_at': var.modified_at,
            'file_path': var.file_path if hasattr(var, 'file_path') and var.file_path else None
        }