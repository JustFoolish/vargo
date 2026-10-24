"""冗余分析：多版本、孤儿包、内容重复（只读，不删任何文件）。

VaM 只会加载同一个包的最高版本，因此同一 base 的旧版本在装了新版本之后
不会再被使用，属于"可清理"的冗余；从所有已安装场景（含内容级 UID 引用）
出发不可达的包，则可能是删场景后留下的孤儿，需要人工确认后再清。
"""
import hashlib
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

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
