"""以"磁盘真实文件"为准的资源库索引与删除安全评估。

vargo 以前的删除判断只看数据库：数据库里的依赖边、数据库里的 var 记录。
长期使用后会出现两类漂移：

    幽灵记录：数据库认为已安装，文件其实已经不在了（残留 52 个）
    未扫描文件：文件已在 AddonPackages 里，数据库还不知道（遗漏 75 个）

再加上版本规则错误（精确匹配 vs VaM 的"大于等于"），删除就可能带走
别的场景仍然需要的 var。这个模块把三件事修好：

    1. 索引以磁盘上的 .var 文件为准，数据库只作为元数据缓存；
    2. 依赖满足按 VaM 规则（>= 声明版本）；
    3. 删除计划先"删掉再检查"：保留集合里任何 var 的依赖如果因此变缺，
       就把对应的版本从删除集合里救回来（protect），而不是事后才发现。
"""
import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Set, Tuple

from core import versioning
from core.var_parser import VarParser, VarParseError


@dataclass
class Package:
    name: str
    path: str
    dependencies: List[str] = field(default_factory=list)
    #: 场景/预设 JSON 里的 UID 引用（meta 之外的实际使用）
    content_deps: List[str] = field(default_factory=list)
    in_db: bool = True


@dataclass
class SafetyPlan:
    """删除安全评估结果。"""
    requested: Set[str]
    deletable: Set[str]
    #: 被"救回来"的 var -> [(保留下来的 var, 它需要的依赖声明), ...]
    protected: Dict[str, List[Tuple[str, str]]]
    #: 保留下来的 var -> 删除后仍然无法满足、且删除前也无法满足的依赖（历史遗留缺失）
    preexisting_missing: Dict[str, List[str]]


class LibraryIndex:
    def __init__(self, packages: Dict[str, Package], ghosts: List[str],
                 unscanned: List[str], parse_errors: List[str] = None,
                 content_scanned: int = 0, content_total: int = 0,
                 duplicate_records: List[Tuple[str, str]] = None):
        self.packages = packages
        self.ghosts = ghosts
        self.unscanned = unscanned
        self.parse_errors = parse_errors or []
        self.content_scanned = content_scanned
        self.content_total = content_total
        #: 同一文件对应多条数据库记录：(保留的名字, 丢弃的名字)
        self.duplicate_records = duplicate_records or []
        self.by_base: Dict[str, List[str]] = {}
        for package in packages.values():
            self.by_base.setdefault(versioning.base_name(package.name).lower(), []).append(package.name)

        #: 每个 var 的完整需求 = meta 依赖 + 内容级 UID 引用
        self.requirements: Dict[str, List[str]] = {
            name: list(dict.fromkeys(list(pkg.dependencies) + list(pkg.content_deps)))
            for name, pkg in packages.items()
        }

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    @classmethod
    def build(cls, database, addon_packages_dir: str) -> 'LibraryIndex':
        packages: Dict[str, Package] = {}
        ghosts: List[str] = []
        unscanned: List[str] = []
        parse_errors: List[str] = []
        duplicate_records: List[Tuple[str, str]] = []
        known_files = set()

        content_map: Dict[str, set] = {}
        try:
            for depender, dependee in database.get_all_content_refs():
                content_map.setdefault(depender, set()).add(dependee)
        except Exception:  # noqa: BLE001 - 旧数据库没有表时降级为仅 meta 依赖
            content_map = {}

        # 同一路径可能有多条数据库记录（历史导入/改名造成），按路径去重，
        # 优先保留与文件名一致的记录（VaM 的包标识来自文件名）
        by_path: Dict[str, List] = {}
        for var in database.get_all_vars():
            path = var.file_path
            if not (path and os.path.exists(path)):
                ghosts.append(var.name)
                continue
            key = os.path.normcase(os.path.abspath(path))
            by_path.setdefault(key, []).append(var)

        for key, records in by_path.items():
            stem = os.path.basename(key)[:-4].lower()
            chosen = next((v for v in records if v.name.lower() == stem), records[0])
            for other in records:
                if other.name != chosen.name:
                    duplicate_records.append((chosen.name, other.name))
            packages[chosen.name] = Package(
                chosen.name, chosen.file_path, list(chosen.dependencies or []),
                sorted(content_map.get(chosen.name, ())), in_db=True)
            known_files.add(key)

        if addon_packages_dir and os.path.isdir(addon_packages_dir):
            for filename in os.listdir(addon_packages_dir):
                if not filename.lower().endswith('.var'):
                    continue
                path = os.path.join(addon_packages_dir, filename)
                if not os.path.isfile(path):
                    continue
                if os.path.normcase(os.path.abspath(path)) in known_files:
                    continue
                try:
                    info = VarParser.parse_var(path)
                except VarParseError as exc:
                    parse_errors.append(f'{filename}: {exc}')
                    continue
                if info.name in packages:
                    # 同名文件已在索引中（数据库路径不同），以磁盘文件为准
                    continue
                packages[info.name] = Package(
                    info.name, path, list(info.dependencies or []),
                    sorted(content_map.get(info.name, ())), in_db=False)
                unscanned.append(info.name)

        states = database.get_content_scan_states()
        content_scanned = sum(1 for name in packages if name in states)
        return cls(packages, ghosts, unscanned, parse_errors,
                   content_scanned=content_scanned, content_total=len(packages),
                   duplicate_records=duplicate_records)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    @property
    def installed_names(self) -> Set[str]:
        return set(self.packages)

    def deps_of(self, name: str) -> List[str]:
        package = self.packages.get(name)
        return package.dependencies if package else []

    def requirements_of(self, name: str) -> List[str]:
        """删除评估用的完整需求：meta 依赖 + 内容级 UID 引用。"""
        return self.requirements.get(name, [])

    def satisfied(self, dep: str, available: Set[str]) -> bool:
        """在 available 集合里，dep 是否被满足（VaM 规则）。"""
        candidates = self.by_base.get(versioning.base_name(dep).lower())
        if not candidates:
            return False
        present = [c for c in candidates if c in available]
        if not present:
            return False
        if versioning.split_name(dep)[2] or versioning.version_of(dep) == 0:
            return True
        need = versioning.version_of(dep)
        return any(versioning.version_of(c) >= need for c in present)

    def best(self, dep: str, available: Set[str] = None) -> str:
        """返回满足 dep 的最高已安装版本（VaM 会加载的那个）。"""
        available = self.installed_names if available is None else available
        candidates = [c for c in self.by_base.get(versioning.base_name(dep).lower(), [])
                      if c in available and versioning.dep_satisfied_by(dep, c)]
        if not candidates:
            return None
        return max(candidates, key=versioning.version_of)

    def dependents_of(self, name: str) -> List[str]:
        """哪些已安装 var 依赖 name（版本感知，含内容级引用）。"""
        result = []
        for package in self.packages.values():
            if package.name == name:
                continue
            if any(versioning.dep_satisfied_by(dep, name)
                   for dep in self.requirements_of(package.name)):
                result.append(package.name)
        return sorted(result)

    # ------------------------------------------------------------------
    # 安全评估
    # ------------------------------------------------------------------
    def plan(self, requested: Iterable[str]) -> SafetyPlan:
        """评估删除 requested 是否安全，并把"别人还需要"的版本救回来。"""
        requested = {name for name in requested if name in self.packages}
        deletion: Set[str] = set(requested)
        keep: Set[str] = set(self.packages) - deletion
        before: Set[str] = set(self.packages)

        protected: Dict[str, List[Tuple[str, str]]] = {}
        preexisting_missing: Dict[str, List[str]] = {}

        changed = True
        while changed:
            changed = False
            for var_name in list(keep):
                for dep in self.requirements_of(var_name):
                    if self.satisfied(dep, keep):
                        continue
                    if not self.satisfied(dep, before):
                        # 删除前就缺（历史遗留），本次删除不负责
                        preexisting_missing.setdefault(var_name, []).append(dep)
                        continue
                    candidates = [name for name in deletion
                                  if versioning.dep_satisfied_by(dep, name)]
                    if not candidates:
                        # 理论上不会发生：before 满足且候选只可能在 keep/deletion
                        preexisting_missing.setdefault(var_name, []).append(dep)
                        continue
                    rescued = max(candidates, key=versioning.version_of)
                    deletion.discard(rescued)
                    keep.add(rescued)
                    protected.setdefault(rescued, []).append((var_name, dep))
                    changed = True

        return SafetyPlan(
            requested=requested,
            deletable=deletion,
            protected=protected,
            preexisting_missing=preexisting_missing,
        )
