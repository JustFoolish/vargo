"""冗余分析：多版本、孤儿包、内容重复（只读，不删任何文件）。

VaM 只会加载同一个包的最高版本，因此同一 base 的旧版本在装了新版本之后
不会再被使用，属于"可清理"的冗余；从所有已安装场景（含内容级 UID 引用）
出发不可达的包，则可能是删场景后留下的孤儿，需要人工确认后再清。
"""
import hashlib
import os
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from core import versioning
from core.library import LibraryIndex


@dataclass
class RedundantVersion:
    name: str
    path: str
    size: int
    base: str
    version: int
    highest: str


@dataclass
class OrphanPackage:
    name: str
    path: str
    size: int
    var_type: str


@dataclass
class CleanupCandidate:
    name: str
    path: str
    size: int
    base: str
    version: int
    keep_name: str


@dataclass
class CleanupPlan:
    """旧版本清理计划。

    safe:       没有被任何"保留的 var"精确引用的旧版本，可安全删除
    referenced: 仍被（meta 依赖或内容 UID）精确点名的旧版本，必须保留
    """
    safe: List[CleanupCandidate] = field(default_factory=list)
    referenced: List[CleanupCandidate] = field(default_factory=list)
    referenced_by: Dict[str, List[str]] = field(default_factory=dict)
    skipped: List[Tuple[str, str]] = field(default_factory=list)
    content_scanned: int = 0
    content_total: int = 0

    @property
    def safe_size(self) -> int:
        return sum(item.size for item in self.safe)

    @property
    def referenced_size(self) -> int:
        return sum(item.size for item in self.referenced)


@dataclass
class RedundancyReport:
    redundant_versions: List[RedundantVersion] = field(default_factory=list)
    orphans: List[OrphanPackage] = field(default_factory=list)
    duplicate_files: List[List[str]] = field(default_factory=list)
    duplicate_records: List = field(default_factory=list)  # [(保留名, 丢弃名), ...]
    installed_count: int = 0
    content_scanned: int = 0
    content_total: int = 0

    @property
    def redundant_size(self) -> int:
        return sum(item.size for item in self.redundant_versions)

    @property
    def orphan_size(self) -> int:
        return sum(item.size for item in self.orphans)


class RedundancyAnalyzer:
    def __init__(self, database, addon_packages_dir: str):
        self.database = database
        self.addon_packages_dir = addon_packages_dir

    def analyze(self, check_duplicates: bool = False) -> RedundancyReport:
        index = LibraryIndex.build(self.database, self.addon_packages_dir)
        report = RedundancyReport(
            installed_count=len(index.packages),
            content_scanned=index.content_scanned,
            content_total=index.content_total,
            duplicate_records=list(index.duplicate_records),
        )

        sizes = {name: os.path.getsize(pkg.path) for name, pkg in index.packages.items()}
        by_base: Dict[str, List[str]] = defaultdict(list)
        for name in index.packages:
            by_base[versioning.base_name(name).lower()].append(name)

        for names in by_base.values():
            if len(names) < 2:
                continue
            names.sort(key=versioning.version_of)
            highest = names[-1]
            for name in names[:-1]:
                report.redundant_versions.append(RedundantVersion(
                    name=name,
                    path=index.packages[name].path,
                    size=sizes[name],
                    base=versioning.base_name(name),
                    version=versioning.version_of(name),
                    highest=highest,
                ))
        report.redundant_versions.sort(key=lambda item: item.size, reverse=True)

        # 从所有场景出发，沿 meta 依赖 + 内容级引用做可达性分析
        var_types = {}
        scenes = []
        for var in self.database.get_all_vars():
            if var.name not in index.packages:
                continue
            var_types[var.name] = var.var_type.value
            if var.var_type.value == 'scene':
                scenes.append(var.name)

        reachable = set(scenes)
        stack = list(scenes)
        while stack:
            current = stack.pop()
            for dep in index.requirements_of(current):
                resolved = index.best(dep)
                if resolved and resolved not in reachable:
                    reachable.add(resolved)
                    stack.append(resolved)

        for name in index.packages:
            if name in reachable:
                continue
            report.orphans.append(OrphanPackage(
                name=name,
                path=index.packages[name].path,
                size=sizes[name],
                var_type=var_types.get(name, 'unknown'),
            ))
        report.orphans.sort(key=lambda item: item.size, reverse=True)

        if check_duplicates:
            report.duplicate_files = self._find_duplicate_contents(index)
        return report

    # ------------------------------------------------------------------
    # 旧版本清理
    # ------------------------------------------------------------------
    def plan_cleanup(self) -> CleanupPlan:
        """只把"没有任何保留 var 精确引用"的旧版本列入可删除。

        VaM 对 UID/依赖会优先找最接近的已安装版本；只要还有别的 var
        精确点名某个旧版本，就不能假设新版本能完全替代它（文件内容、
        参数可能不同），所以这类旧版本一律保留。
        """
        index = LibraryIndex.build(self.database, self.addon_packages_dir)
        installed = index.installed_names
        sizes = {name: os.path.getsize(pkg.path) for name, pkg in index.packages.items()}

        by_base: Dict[str, List[str]] = defaultdict(list)
        for name in index.packages:
            by_base[versioning.base_name(name).lower()].append(name)

        plan = CleanupPlan(content_scanned=index.content_scanned,
                           content_total=index.content_total)
        candidates: Dict[str, str] = {}  # 旧版本 -> 保留的最高版本
        for names in by_base.values():
            if len(names) < 2:
                continue
            names.sort(key=versioning.version_of)
            keep = names[-1]
            if not self._readable(index.packages[keep].path):
                for name in names[:-1]:
                    plan.skipped.append((name, f'保留版本 {keep} 的文件不可读，整组跳过'))
                continue
            for name in names[:-1]:
                candidates[name] = keep

        deletable = set(candidates)
        protected: Dict[str, List[str]] = {}
        while True:
            remaining = installed - deletable
            # (base, version) -> 精确点名该版本的 var
            refs_map: Dict[Tuple[str, int], List[str]] = defaultdict(list)
            for var in remaining:
                for dep in index.requirements_of(var):
                    base, version, is_latest = versioning.split_name(dep)
                    if is_latest or version == 0:
                        continue  # .latest / 无版本号 → 最高版本即可满足
                    refs_map[(base.lower(), version)].append(var)

            changed = False
            for name in list(deletable):
                key = (versioning.base_name(name).lower(), versioning.version_of(name))
                referrers = sorted(set(refs_map.get(key, ())) - {name})
                if not referrers:
                    continue
                deletable.discard(name)
                protected[name] = referrers
                changed = True
            if not changed:
                break

        for name, keep in candidates.items():
            package = index.packages[name]
            item = CleanupCandidate(
                name=name,
                path=package.path,
                size=sizes[name],
                base=versioning.base_name(name),
                version=versioning.version_of(name),
                keep_name=keep,
            )
            if name in deletable:
                plan.safe.append(item)
            else:
                plan.referenced.append(item)
                plan.referenced_by[name] = protected.get(name, [])

        plan.safe.sort(key=lambda item: item.size, reverse=True)
        plan.referenced.sort(key=lambda item: item.size, reverse=True)
        return plan

    def execute_cleanup(self, progress=None) -> dict:
        """执行安全清理：只删 plan 里的 safe 版本，保留最高版本与所有被引用的旧版本。"""
        fresh = self.plan_cleanup()
        removed: List[str] = []
        failed: List[Tuple[str, str]] = []
        freed = 0
        total = len(fresh.safe)

        for index, candidate in enumerate(fresh.safe, 1):
            if progress:
                progress(index - 1, total, candidate.name)
            try:
                if not os.path.exists(candidate.path):
                    raise FileNotFoundError('文件已不存在')
                os.remove(candidate.path)
            except Exception as exc:  # noqa: BLE001
                failed.append((candidate.name, str(exc)))
                continue

            # 文件确实删掉后才清数据库记录
            self.database.remove_var(candidate.name)
            self.database.remove_dependencies_for(candidate.name)
            thumb = os.path.join(self.addon_packages_dir, '.var_thumbnails',
                                 candidate.name + '.thumb.jpg')
            if os.path.exists(thumb):
                try:
                    os.remove(thumb)
                except OSError:
                    pass
            removed.append(candidate.name)
            freed += candidate.size
            if progress:
                progress(index, total, candidate.name)

        return {'removed': removed, 'failed': failed, 'freed': freed, 'total': total}

    @staticmethod
    def _readable(path: str) -> bool:
        try:
            if not zipfile.is_zipfile(path):
                return False
            with zipfile.ZipFile(path) as zf:
                zf.read('meta.json')
            return True
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _find_duplicate_contents(index: LibraryIndex) -> List[List[str]]:
        """按大小分组后做 MD5，找出内容完全相同的文件。"""
        by_size: Dict[int, List[str]] = defaultdict(list)
        seen_paths = set()
        for pkg in index.packages.values():
            path = os.path.normcase(os.path.abspath(pkg.path))
            if path in seen_paths:
                continue
            seen_paths.add(path)
            try:
                by_size[os.path.getsize(pkg.path)].append(pkg.path)
            except OSError:
                continue

        duplicates: List[List[str]] = []
        for paths in by_size.values():
            if len(paths) < 2:
                continue
            by_hash: Dict[str, List[str]] = defaultdict(list)
            for path in paths:
                digest = hashlib.md5()
                try:
                    with open(path, 'rb') as handle:
                        while True:
                            chunk = handle.read(8 * 1024 * 1024)
                            if not chunk:
                                break
                            digest.update(chunk)
                except OSError:
                    continue
                by_hash[digest.hexdigest()].append(path)
            duplicates.extend(group for group in by_hash.values() if len(group) > 1)
        return duplicates
