"""VaM 包名与依赖版本规则。

VaM 的依赖语义（与游戏日志实测一致）：

    依赖声明 ``Creator.Package.N``  由任意 ``>= N`` 的已安装版本满足；
    ``Creator.Package.latest``      或无版本号的声明，由任意已安装版本满足。

旧实现把带版本号的依赖当成"精确匹配"，导致：

    * 场景声明 PetaZwega.Kelly.4、实际只装了 Kelly.6 时，vargo 认为
      Kelly.6 "没有被依赖"，删除它不会保护 → 场景坏掉；
    * 反过来导入时又可能把低版本当成满足，漏拷依赖。

这里统一成一套规则，供 Remover / Importer / 依赖展示共用。
"""
import re
from typing import Iterable, List, Optional

LATEST_SUFFIX = '.latest'
_VERSION_RE = re.compile(r'^(.*)\.(\d+)$')


def split_name(name: str):
    """拆成 (基础名, 版本号, 是否 .latest)。无版本号时版本为 0。"""
    is_latest = name.lower().endswith(LATEST_SUFFIX)
    core = name[:-len(LATEST_SUFFIX)] if is_latest else name
    match = _VERSION_RE.match(core)
    if match:
        return match.group(1), int(match.group(2)), is_latest
    return core, 0, is_latest


def base_name(name: str) -> str:
    return split_name(name)[0]


def author_of(name: str) -> str:
    """包名里的作者（第一段，VaM 文件名规则 Creator.Package.Version）。"""
    return name.split('.', 1)[0]


def version_of(name: str) -> int:
    return split_name(name)[1]


def dep_satisfied_by(dep: str, candidate: str) -> bool:
    """已安装的 candidate 是否满足依赖声明 dep。"""
    dep_base, dep_version, dep_is_latest = split_name(dep)
    cand_base, cand_version, _ = split_name(candidate)
    if dep_base.lower() != cand_base.lower():
        return False
    if dep_is_latest or dep_version == 0:
        return True
    return cand_version >= dep_version


def best_match(dep: str, candidates: Iterable[str]) -> Optional[str]:
    """在候选里找满足 dep 的最高版本（VaM 实际加载的那个）。"""
    matched: List[str] = [c for c in candidates if dep_satisfied_by(dep, c)]
    if not matched:
        return None
    return max(matched, key=version_of)
