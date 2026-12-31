import os
from typing import Dict, List, Optional, Set, Tuple

from core.database import Database
from core.library import LibraryIndex
from core.var_parser import VarParser
from models import BatchDeletionPlan, DeletionPlan, ImportRecord


class Remover:
    """删除分析。

    安全模型：以磁盘上的真实 .var 文件为准（见 core.library），
    按 VaM 的版本规则（依赖声明 N 由 >= N 的版本满足）评估"删除后
    是否还有已安装 var 缺依赖"，并把仍被需要的版本救回删除集合之外。
    """

    def __init__(self, database: Database, addon_packages_dir: str):
        self.database = database
        self.addon_packages_dir = addon_packages_dir
        self.thumbnail_dir = os.path.join(addon_packages_dir, '.var_thumbnails')
        self._index: Optional[LibraryIndex] = None
        self.last_freed_bytes = 0

    # ------------------------------------------------------------------
    # 索引
    # ------------------------------------------------------------------
    def invalidate(self):
        self._index = None

    def _get_index(self, refresh: bool = False) -> LibraryIndex:
        if refresh or self._index is None:
            self._index = LibraryIndex.build(self.database, self.addon_packages_dir)
        return self._index

    def _resolve_var_name(self, dep_name: str) -> Optional[str]:
        """把依赖声明解析为实际安装的最高满足版本。"""
        return self._get_index().best(dep_name)

    def _get_dependents_list(self, var_name: str) -> List[str]:
        return self._get_index().dependents_of(var_name)

    def _transitive_scope(self, index: LibraryIndex, main_var_name: str) -> Set[str]:
        """主 var 实际会用到的传递依赖（每个依赖取最高满足版本）。"""
        scope: Set[str] = set()
        stack = list(index.deps_of(main_var_name))
        while stack:
            dep = stack.pop()
            resolved = index.best(dep)
            if not resolved or resolved in scope:
                continue
            scope.add(resolved)
            stack.extend(index.deps_of(resolved))
        return scope

    # ------------------------------------------------------------------
    # 单个删除
    # ------------------------------------------------------------------
    def analyze_deletion(self, main_var_name: str) -> Optional[DeletionPlan]:
        index = self._get_index()
        var_info = self.database.get_var(main_var_name)
        installed = main_var_name in index.packages
        if var_info is None and not installed:
            return None

        scope = self._transitive_scope(index, main_var_name) if installed else set()
        result = index.plan(scope | {main_var_name})

        deletable = sorted(result.deletable - {main_var_name})
        protected = sorted(result.protected)
        protected_with_dependents: Dict[str, List[str]] = {
            name: sorted({depender for depender, _ in result.protected[name]})
            for name in protected
        }

        blocked_reason = ''
        if main_var_name in result.protected:
            holders = protected_with_dependents.get(main_var_name, [])
            blocked_reason = (
                '该 var 仍被其他已安装 var 依赖，删除会导致它们缺失依赖：'
                + '、'.join(holders[:5])
                + (f' 等 {len(holders)} 个' if len(holders) > 5 else '')
            )

        batch_id, batch_vars = self._batch_info(main_var_name)

        return DeletionPlan(
            main_var=main_var_name,
            incremental_deps=sorted(scope),
            deletable_deps=deletable,
            protected_deps=protected,
            protected_deps_with_dependents=protected_with_dependents,
            all_related=[main_var_name] + sorted(scope),
            batch_id=batch_id,
            batch_vars=batch_vars,
            blocked_reason=blocked_reason,
            missing_file=not installed,
            content_scanned=index.content_scanned,
            content_total=index.content_total,
        )

    def _batch_info(self, main_var_name: str) -> Tuple[Optional[str], List[str]]:
        batches = self.database.get_batches_for_var(main_var_name)
        if not batches:
            return None, []
        batch_id = batches[0].get('batch_id')
        if not batch_id:
            return None, []
        batch_vars = [
            f"{r['var_name']} (by {r.get('creator', 'Unknown')})"
            for r in self.database.get_batch_vars(batch_id)
            if r['var_name'] != main_var_name and r.get('exists_in_db')
        ]
        return batch_id, batch_vars

    def _sum_existing_var_bytes(self, names: List[str]) -> int:
        """按磁盘真实文件大小计算这些 var 共占多少字节（忽略已不存在的文件）。"""
        index = self._get_index()
        total = 0
        for name in names:
            package = index.packages.get(name)
            path = package.path if package else None
            if not path:
                record = self.database.get_var(name)
                path = record.file_path if record else None
            if not path or not os.path.exists(path):
                continue
            try:
                total += os.path.getsize(path)
            except OSError:
                continue
        return total

    def estimate_deletion_bytes(self, plan: DeletionPlan) -> int:
        """单个 var 删除计划预计可释放的磁盘空间（主 var + 将删除的独立依赖）。"""
        if not plan:
            return 0
        names = [plan.main_var] + list(plan.deletable_deps or [])
        return self._sum_existing_var_bytes(names)

    def estimate_batch_deletion_bytes(self, plan: BatchDeletionPlan) -> int:
        """批次删除计划预计可释放的磁盘空间。"""
        if not plan:
            return 0
        return self._sum_existing_var_bytes(list(plan.deletable_vars or []))

    def execute_deletion(self, main_var_name: str, plan: DeletionPlan = None) -> Tuple[bool, str]:
        self.last_freed_bytes = 0
        try:
            # 执行前按磁盘真实状态重新评估，避免使用过期的删除计划
            fresh = self.analyze_deletion(main_var_name)
            if fresh is None:
                return False, f'找不到 {main_var_name}，无法删除'
            if fresh.blocked_reason:
                return False, fresh.blocked_reason

            index = self._get_index()
            planned: List[Tuple[str, Optional[str], int]] = []  # (var, 文件, 大小)
            not_found: List[str] = []

            main_package = index.packages.get(main_var_name)
            main_file = main_package.path if main_package else None
            if not main_file:
                record = self.database.get_var(main_var_name)
                if record and record.file_path and os.path.exists(record.file_path):
                    main_file = record.file_path
            if main_file and os.path.exists(main_file):
                planned.append((main_var_name, main_file, os.path.getsize(main_file)))
            else:
                planned.append((main_var_name, None, 0))
                not_found.append(main_var_name)

            for dep in fresh.deletable_deps:
                package = index.packages.get(dep)
                dep_file = package.path if package else None
                if not dep_file:
                    record = self.database.get_var(dep)
                    if record and record.file_path and os.path.exists(record.file_path):
                        dep_file = record.file_path
                if dep_file and os.path.exists(dep_file):
                    planned.append((dep, dep_file, os.path.getsize(dep_file)))
                else:
                    planned.append((dep, None, 0))
                    not_found.append(dep)

            # 先删文件；只有确实删掉（或文件本来就不存在）的 var 才清数据库记录。
            # 否则会出现"删除失败 → 记录没了 → 下次 reconcile 又当新文件加回来"。
            removed_vars: List[str] = []
            locked: List[Tuple[str, str]] = []
            actual_freed = 0
            for var_name, file_path, size in planned:
                if not file_path:
                    removed_vars.append(var_name)
                    continue
                try:
                    os.remove(file_path)
                    removed_vars.append(var_name)
                    actual_freed += size
                except Exception as exc:  # noqa: BLE001
                    locked.append((var_name, str(exc)))

            for var_name in removed_vars:
                self.database.remove_var(var_name)
                self.database.remove_dependencies_for(var_name)
                thumb = os.path.join(self.thumbnail_dir, var_name + '.thumb.jpg')
                if os.path.exists(thumb):
                    try:
                        os.remove(thumb)
                    except Exception:
                        pass

            self.invalidate()
            self.last_freed_bytes = actual_freed

            if locked:
                names = '、'.join(name for name, _ in locked[:5])
                more = f' 等 {len(locked)} 个' if len(locked) > 5 else ''
                msg = f'部分文件删除失败（可能正被 VaM 占用）：{names}{more}'
                msg += '\n这些 var 已保留在库中，文件没有删除，不会出现"删了又复活"。'
                if removed_vars:
                    msg += (f'\n本次已成功删除 {len(removed_vars)} 个 var，'
                            f'实际释放 {self._format_size(actual_freed)}')
                return False, msg

            msg = f'成功删除 {main_var_name}'
            if len(removed_vars) > 1:
                msg += (f' 及 {len(removed_vars) - 1} 个独立依赖 '
                        f'(实际释放 {self._format_size(actual_freed)})')
            elif actual_freed:
                msg += f' (实际释放 {self._format_size(actual_freed)})'
            if fresh.protected_deps:
                msg += f'\n已保留 {len(fresh.protected_deps)} 个仍被其他 var 需要的依赖'
            if not_found and fresh.missing_file:
                msg += '\n该 var 文件已不存在，仅清理了数据库记录'
            return True, msg

        except Exception as exc:  # noqa: BLE001
            return False, f'删除失败: {exc}'

    # ============================================================
    # 批次删除（溯源资料包删除）
    # ============================================================

    def analyze_batch_deletion(self, batch_id: str) -> Optional[BatchDeletionPlan]:
        batch_info = self.database.get_batch(batch_id)
        if not batch_info:
            return None

        index = self._get_index()
        all_batch_vars = self.database.get_batch_vars(batch_id)
        all_batch_var_names = {r['var_name'] for r in all_batch_vars}
        batch_scope_set = {r['var_name'] for r in all_batch_vars
                           if r.get('exists_in_db')} & index.installed_names
        if not batch_scope_set:
            return None

        result = index.plan(batch_scope_set)
        deletable = sorted(result.deletable)
        protected = sorted(result.protected)

        protected_with_dependents: Dict[str, List[str]] = {}
        for var_name in protected:
            external = sorted({depender for depender, _ in result.protected[var_name]})
            protected_with_dependents[var_name] = external

        main_vars = [r['var_name'] for r in all_batch_vars
                     if r.get('role') == 'main' and r['var_name'] in batch_scope_set]

        return BatchDeletionPlan(
            batch_id=batch_id,
            source_path=batch_info.get('source_path', ''),
            source_type=batch_info.get('source_type', ''),
            imported_at=batch_info.get('imported_at', ''),
            main_vars=main_vars,
            batch_scope=sorted(batch_scope_set),
            deletable_vars=deletable,
            protected_vars=protected,
            protected_with_dependents=protected_with_dependents,
            content_scanned=index.content_scanned,
            content_total=index.content_total,
        )

    def execute_batch_deletion(self, plan: BatchDeletionPlan) -> Tuple[bool, str]:
        self.last_freed_bytes = 0
        try:
            fresh = self.analyze_batch_deletion(plan.batch_id)
            if fresh is None:
                return False, '批次不存在或没有可删除的 var'

            index = self._get_index()
            planned: List[Tuple[str, Optional[str], int]] = []
            not_found: List[str] = []

            for var_name in fresh.deletable_vars:
                package = index.packages.get(var_name)
                file_path = package.path if package else None
                if not file_path:
                    record = self.database.get_var(var_name)
                    if record and record.file_path and os.path.exists(record.file_path):
                        file_path = record.file_path
                if file_path and os.path.exists(file_path):
                    planned.append((var_name, file_path, os.path.getsize(file_path)))
                else:
                    planned.append((var_name, None, 0))
                    not_found.append(var_name)

            removed_vars: List[str] = []
            locked: List[Tuple[str, str]] = []
            actual_freed = 0
            for var_name, file_path, size in planned:
                if not file_path:
                    removed_vars.append(var_name)
                    continue
                try:
                    os.remove(file_path)
                    removed_vars.append(var_name)
                    actual_freed += size
                except Exception as exc:  # noqa: BLE001
                    locked.append((var_name, str(exc)))

            for var_name in removed_vars:
                thumb = os.path.join(self.thumbnail_dir, var_name + '.thumb.jpg')
                if os.path.exists(thumb):
                    try:
                        os.remove(thumb)
                    except Exception:
                        pass
                self.database.remove_var(var_name)
                self.database.remove_dependencies_for(var_name)

            self.invalidate()
            self.last_freed_bytes = actual_freed

            if locked:
                names = '、'.join(name for name, _ in locked[:5])
                more = f' 等 {len(locked)} 个' if len(locked) > 5 else ''
                msg = f'部分文件删除失败（可能正被 VaM 占用）：{names}{more}'
                msg += '\n这些 var 已保留在库中，文件没有删除，不会出现"删了又复活"。'
                if removed_vars:
                    msg += (f'\n本批次已成功删除 {len(removed_vars)} 个 var，'
                            f'实际释放 {self._format_size(actual_freed)}')
                if fresh.protected_vars:
                    msg += f'\n另有 {len(fresh.protected_vars)} 个 var 受保护未删除'
                return False, msg

            parts = ['批次删除完成',
                     f'已删除 {len(removed_vars)} 个 var '
                     f'(实际释放 {self._format_size(actual_freed)})']
            if fresh.protected_vars:
                parts.append(f'已保护 {len(fresh.protected_vars)} 个 var（仍被其他 var 依赖）')
            if not_found and len(not_found) < len(planned):
                parts.append(f'文件未找到: {", ".join(not_found[:5])}')
            return True, '\n'.join(parts)

        except Exception as exc:  # noqa: BLE001
            return False, f'批次删除失败: {exc}'

    # ------------------------------------------------------------------
    # 信息
    # ------------------------------------------------------------------
    def _format_size(self, size_bytes: int) -> str:
        if not size_bytes:
            return '0 B'
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f'{size_bytes:.2f} {unit}'
            size_bytes /= 1024
        return f'{size_bytes:.2f} TB'

    def get_all_imported_main_vars(self) -> List[str]:
        records = self.database.get_all_import_records()
        return [r.main_var_name for r in records]

    def dependency_summary(self, var_name: str) -> Tuple[int, int]:
        """返回 (声明依赖数, 缺失依赖数)，供列表标记使用。"""
        index = self._get_index()
        dependencies = index.deps_of(var_name)
        missing = sum(1 for dep in dependencies if not index.best(dep))
        return len(dependencies), missing

    def missing_dependencies(self, var_name: str) -> List[str]:
        """返回当前无法解析的依赖声明列表。"""
        index = self._get_index()
        return [dep for dep in index.deps_of(var_name) if not index.best(dep)]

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
            'var_type': var.var_type,
            'file_path': var.file_path if hasattr(var, 'file_path') and var.file_path else None,
        }

    def get_var_detailed_info(self, var_name: str) -> Optional[dict]:
        index = self._get_index()
        var = self.database.get_var(var_name)
        package = index.packages.get(var_name)
        if not var and not package:
            return None

        dependencies = index.deps_of(var_name) if package else (var.dependencies if var else [])

        dep_details = []
        for dep in dependencies:
            resolved = index.best(dep)
            dep_var = self.database.get_var(resolved) if resolved else None
            dep_details.append({
                'name': dep,
                'resolved': resolved or '',
                'creator': dep_var.creator if dep_var else 'Unknown',
                'package_name': dep_var.package_name if dep_var else 'Unknown',
                'exists': bool(resolved),
            })

        dependent_details = []
        for dep_name in index.dependents_of(var_name):
            dep_var = self.database.get_var(dep_name)
            dependent_details.append({
                'name': dep_name,
                'creator': dep_var.creator if dep_var else 'Unknown',
                'package_name': dep_var.package_name if dep_var else 'Unknown',
                'exists': dep_var is not None,
            })

        return {
            'name': var.name if var else var_name,
            'creator': var.creator if var else 'Unknown',
            'package_name': var.package_name if var else 'Unknown',
            'var_type': var.var_type if var else None,
            'dependencies': dep_details,
            'dependents': dependent_details,
            'file_size': var.file_size if var else (os.path.getsize(package.path) if package else 0),
            'modified_at': var.modified_at if var else None,
            'installed_at': var.installed_at if var else None,
            'file_path': var.file_path if var else (package.path if package else None),
        }
