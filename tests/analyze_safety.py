"""删除安全性分析（研究/回归用）：用真实 vargo.db + AddonPackages 评估删除算法。

全程只读：数据库先复制到临时目录再打开；.var 只用 zipfile 只读；不会调用删除。

检查项：
  1. 数据库与磁盘是否一致（幽灵记录 / 未扫描文件）
  2. 用当前算法对每个场景生成删除计划，再按 VaM 的版本语义检查
     "删除后是否还有已安装的 var 缺少依赖"（即误删）
  3. 内容级引用（场景 JSON 里的 UID）是否超出 meta.json 声明

用法:
    python tests/analyze_safety.py [--sample N] [--content-sample N] [--verify N]
"""
import argparse
import collections
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from core.database import Database          # noqa: E402
from core.remover import Remover            # noqa: E402

ADDON_DIR = r'C:\Users\19048\games\SVIP-S\AddonPackages'
DB_PATH = os.path.join(REPO_ROOT, 'vargo.db')

VERSION_RE = re.compile(r'\.(\d+)$')
UID_RE = re.compile(r'([A-Za-z0-9_.\-]+\.\d+):/')


def base_name(name: str) -> str:
    name = name[:-7] if name.lower().endswith('.latest') else name
    match = VERSION_RE.search(name)
    return name[:match.start()].lower() if match else name.lower()


def version_of(name: str) -> int:
    name = name[:-7] if name.lower().endswith('.latest') else name
    match = VERSION_RE.search(name)
    return int(match.group(1)) if match else 0


def is_latest(dep: str) -> bool:
    return dep.lower().endswith('.latest')


def has_version(dep: str) -> bool:
    return bool(VERSION_RE.search(dep))


def satisfied_by(dep: str, index: dict) -> bool:
    """VaM 语义：X.Y.N 由任意 >= N 的已安装版本满足；.latest 由任意版本满足。

    index: base_name -> [versions]
    """
    versions = index.get(base_name(dep))
    if not versions:
        return False
    if not has_version(dep):
        return True
    return max(versions) >= version_of(dep)


def version_index(names) -> dict:
    index = collections.defaultdict(list)
    for name in names:
        index[base_name(name)].append(version_of(name))
    return index


def load_db_copy() -> Database:
    temp_dir = tempfile.mkdtemp(prefix='vargo_safety_')
    temp_path = os.path.join(temp_dir, 'vargo.db')
    shutil.copy(DB_PATH, temp_path)
    db = Database(temp_path)
    # 缓存只读查询
    edges = db.get_all_dependency_edges()
    names = db.get_all_var_names()
    db.get_all_dependency_edges = lambda: edges
    db.get_all_var_names = lambda: names
    return db


def check_drift(db: Database):
    rows = db.get_all_vars()
    ghosts = [v for v in rows if not (v.file_path and os.path.exists(v.file_path))]
    db_files = {os.path.basename(v.file_path).lower() for v in rows if v.file_path}
    disk_files = {f.lower() for f in os.listdir(ADDON_DIR) if f.endswith('.var')}
    print(f'数据库 var 记录   : {len(rows)}')
    print(f'磁盘 .var 文件    : {len(disk_files)}')
    print(f'幽灵记录(无文件)  : {len(ghosts)}')
    print(f'未扫描文件(无记录): {len(disk_files - db_files)}')
    print(f'  幽灵示例: {[v.name for v in ghosts[:5]]}')
    return rows


class Graph:
    """把当前 remover.py 的解析/保护规则搬到内存里，便于快速模拟。"""

    def __init__(self, db: Database, rows):
        self.deps = {v.name: list(v.dependencies or []) for v in rows}
        self.names = list(self.deps)
        self.name_by_lower = {}
        for n in self.names:
            self.name_by_lower.setdefault(n.lower(), n)
        self.base_names = collections.defaultdict(list)
        for n in self.names:
            self.base_names[base_name(n)].append(n)

        self.exact_dependers = collections.defaultdict(set)
        self.base_dependers = collections.defaultdict(set)
        for edge in db.get_all_dependency_edges():
            dependee = edge.dependee
            self.exact_dependers[dependee.lower()].add(edge.depender)
            if not has_version(dependee) or is_latest(dependee):
                self.base_dependers[base_name(dependee)].add(edge.depender)

    def resolve(self, dep: str):
        """等价于 Remover._resolve_var_name（精确名优先，否则按 base 匹配任意版本）。"""
        exact = self.name_by_lower.get(dep.lower())
        if exact:
            return exact
        if not has_version(dep) or is_latest(dep):
            candidates = self.base_names.get(base_name(dep))
            return candidates[0] if candidates else None
        return None

    def dependents(self, var_name: str) -> set:
        found = set(self.exact_dependers.get(var_name.lower(), ()))
        found |= self.base_dependers.get(base_name(var_name), set())
        found.discard(var_name)
        return found

    def plan_deletions(self, main_var: str) -> set:
        """等价于 Remover.analyze_deletion 的删除集合（deletable + main）。"""
        scope = set()
        stack = list(self.deps.get(main_var, []))
        while stack:
            dep = stack.pop()
            resolved = self.resolve(dep) or dep
            if resolved in scope:
                continue
            scope.add(resolved)
            for sub in self.deps.get(resolved, []):
                sub_resolved = self.resolve(sub) or sub
                if sub_resolved not in scope:
                    stack.append(sub_resolved)

        protected = set()

        def protect_chain(name):
            if name in protected:
                return
            protected.add(name)
            for sub in self.deps.get(name, []):
                protect_chain(self.resolve(sub) or sub)

        for dep in scope:
            if self.dependents(dep) - scope:
                protect_chain(dep)

        return (scope - protected) | {main_var}


def simulate(graph: Graph, rows, sample_size: int):
    installed = {v.name for v in rows if v.file_path and os.path.exists(v.file_path)}
    requirements = [(v.name, d) for v in rows if v.name in installed for d in (v.dependencies or [])]
    scenes = [v.name for v in rows if v.var_type.value == 'scene' and v.name in installed]

    random.seed(7)
    if sample_size and sample_size < len(scenes):
        scenes = random.sample(scenes, sample_size)

    unsafe = []
    t0 = time.time()
    before_index = version_index(installed)
    sizes = []
    risky_mains = []
    for name in scenes:
        dependers = graph.dependents(name)
        if dependers:
            risky_mains.append((name, sorted(dependers)))
        deleted = graph.plan_deletions(name)
        sizes.append(len(deleted))
        remaining_index = version_index(installed - deleted)
        broken = [(depender, dep) for depender, dep in requirements
                  if depender not in deleted
                  and satisfied_by(dep, before_index)          # 删除前是好的
                  and not satisfied_by(dep, remaining_index)]  # 删除后坏了
        if broken:
            unsafe.append((name, len(deleted), broken))
    print(f'\n模拟删除 {len(scenes)} 个场景，用时 {time.time() - t0:.1f}s')
    print(f'删除计划规模: 平均 {sum(sizes) / max(1, len(sizes)):.1f} 个 var',
          f'（最少 {min(sizes)}，最多 {max(sizes)}）')
    print(f'主 var 本身被其他 var 依赖（当前算法不保护）: {len(risky_mains)} 个')
    for name, dependers in risky_mains[:5]:
        print(f'    {name}  <- 被 {dependers[:3]} 依赖')
    print(f'会破坏其他已安装 var 的删除计划: {len(unsafe)} / {len(scenes)}')
    for name, count, broken in unsafe[:10]:
        print(f'\n  ✗ 删除 {name}（连带 {count} 个 var）')
        for depender, dep in broken[:4]:
            print(f'      将导致 {depender} 缺少 {dep}')
    return unsafe


def verify_equivalence(graph: Graph, remover: Remover, rows, count: int):
    """用真正的 remover 校验内存模拟是否等价。"""
    scenes = [v.name for v in rows if v.var_type.value == 'scene'
              and v.file_path and os.path.exists(v.file_path)]
    random.seed(3)
    for name in random.sample(scenes, min(count, len(scenes))):
        plan = remover.analyze_deletion(name)
        real = set(plan.deletable_deps) | {name}
        mine = graph.plan_deletions(name)
        status = 'OK' if real == mine else f'DIFF real-mine={sorted(real - mine)[:3]} mine-real={sorted(mine - real)[:3]}'
        print(f'  等价性 {name}: {status}')


def simulate_batches(graph: Graph, db: Database, rows):
    """模拟 analyze_batch_deletion：批次内互不保护，批次外依赖者保护。"""
    installed = {v.name for v in rows if v.file_path and os.path.exists(v.file_path)}
    requirements = [(v.name, d) for v in rows if v.name in installed for d in (v.dependencies or [])]
    before_index = version_index(installed)

    unsafe = []
    sizes = []
    skipped = 0
    for batch_id in db.get_all_batch_ids():
        batch_vars = db.get_batch_vars(batch_id)
        scope = {r['var_name'] for r in batch_vars if r['exists_in_db'] and r['var_name'] in installed}
        if not scope:
            skipped += 1
            continue
        all_names = {r['var_name'] for r in batch_vars}

        protected = set()

        def protect_chain(name):
            if name in protected or name not in scope:
                return
            protected.add(name)
            for sub in graph.deps.get(name, []):
                protect_chain(graph.resolve(sub) or sub)

        for name in scope:
            if graph.dependents(name) - all_names:
                protect_chain(name)

        deleted = scope - protected
        sizes.append(len(deleted))
        remaining_index = version_index(installed - deleted)
        broken = [(depender, dep) for depender, dep in requirements
                  if depender not in deleted
                  and satisfied_by(dep, before_index)
                  and not satisfied_by(dep, remaining_index)]
        if broken:
            unsafe.append((batch_id, len(deleted), broken))

    print(f'\n模拟批次删除: {len(sizes)} 个有效批次（跳过 {skipped}）')
    if sizes:
        print(f'每批删除规模: 平均 {sum(sizes) / len(sizes):.1f}，最多 {max(sizes)} 个 var')
    print(f'会破坏其他已安装 var 的批次删除: {len(unsafe)} / {len(sizes)}')
    for batch_id, count, broken in unsafe[:10]:
        info = db.get_batch(batch_id) or {}
        print(f'\n  ✗ 批次 {os.path.basename(info.get("source_path", batch_id))}（删除 {count} 个）')
        for depender, dep in broken[:3]:
            print(f'      将导致 {depender} 缺少 {dep}')
    return unsafe


def simulate_new_algorithm(db: Database, rows):
    """用新的 LibraryIndex 安全模型模拟同样的删除，验证不再误伤。"""
    from core.library import LibraryIndex

    index = LibraryIndex.build(db, ADDON_DIR)
    installed = index.installed_names
    requirements = [(v.name, d) for v in rows if v.name in installed for d in (v.dependencies or [])]
    before_index = version_index(installed)
    print(f'\n新算法索引: 已安装 {len(installed)}，幽灵 {len(index.ghosts)}，未扫描补录 {len(index.unscanned)}')

    def closure(main):
        scope, stack = set(), list(index.deps_of(main))
        while stack:
            dep = stack.pop()
            resolved = index.best(dep)
            if not resolved or resolved in scope:
                continue
            scope.add(resolved)
            stack.extend(index.deps_of(resolved))
        return scope

    scenes = [v.name for v in rows if v.var_type.value == 'scene' and v.name in installed]
    blocked = unsafe = 0
    t0 = time.time()
    for name in scenes:
        result = index.plan(closure(name) | {name})
        if name in result.protected:
            blocked += 1
            continue
        remaining_index = version_index(installed - result.deletable)
        broken = [(depender, dep) for depender, dep in requirements
                  if depender not in result.deletable
                  and satisfied_by(dep, before_index)
                  and not satisfied_by(dep, remaining_index)]
        if broken:
            unsafe += 1
    print(f'新算法模拟单个删除 {len(scenes)} 个场景，用时 {time.time() - t0:.1f}s')
    print(f'  会拒绝删除(保护主 var): {blocked} 个；仍会破坏其他 var: {unsafe} 个')

    unsafe_batches = 0
    batch_count = 0
    for batch_id in db.get_all_batch_ids():
        batch_vars = db.get_batch_vars(batch_id)
        scope = {r['var_name'] for r in batch_vars if r['exists_in_db']} & installed
        if not scope:
            continue
        batch_count += 1
        result = index.plan(scope)
        remaining_index = version_index(installed - result.deletable)
        broken = [(depender, dep) for depender, dep in requirements
                  if depender not in result.deletable
                  and satisfied_by(dep, before_index)
                  and not satisfied_by(dep, remaining_index)]
        if broken:
            unsafe_batches += 1
    print(f'新算法模拟批次删除 {batch_count} 个批次，仍会破坏其他 var: {unsafe_batches} 个')


def content_refs_sample(rows, count: int):
    scenes = [v for v in rows if v.var_type.value == 'scene'
              and v.file_path and os.path.exists(v.file_path)
              and v.file_size < 120 * 1024 * 1024]
    random.seed(11)
    scenes = random.sample(scenes, min(count, len(scenes)))
    undeclared_cases = 0
    for v in scenes:
        try:
            with zipfile.ZipFile(v.file_path) as zf:
                meta = json.loads(zf.read('meta.json').decode('utf-8'))
                declared = {base_name(d) for d in (meta.get('dependencies') or {})}
                refs = set()
                for name in zf.namelist():
                    if not name.lower().endswith('.json') or name.lower() == 'meta.json':
                        continue
                    refs.update(UID_RE.findall(zf.read(name).decode('utf-8', 'replace')))
        except Exception:
            continue
        extra = {base_name(r) for r in refs} - declared
        if extra:
            undeclared_cases += 1
            print(f'  {v.name}: 未声明引用 {sorted(extra)[:5]}')
    print(f'\n内容级引用抽样 {len(scenes)} 个场景，其中 {undeclared_cases} 个存在未声明的 UID 依赖')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sample', type=int, default=0, help='模拟删除的场景数，0 表示全部')
    parser.add_argument('--content-sample', type=int, default=40)
    parser.add_argument('--verify', type=int, default=0, help='用真实 Remover 校验前 N 个场景')
    parser.add_argument('--scan-content', action='store_true',
                        help='先做内容级深度扫描（只写临时数据库副本）')
    args = parser.parse_args()

    db = load_db_copy()
    if args.scan_content:
        from core.content_scanner import ContentScanner
        print('内容级深度扫描中（只写临时数据库副本）...')
        stats = ContentScanner(db, ADDON_DIR).scan_pending()
        print(f'  扫描 {stats["scanned"]} 个 var，引用 {stats["refs"]} 条，错误 {stats["errors"]} 个')
    rows = check_drift(db)
    graph = Graph(db, rows)
    if args.verify:
        verify_equivalence(graph, Remover(db, ADDON_DIR), rows, args.verify)
    simulate(graph, rows, args.sample)
    simulate_batches(graph, db, rows)
    simulate_new_algorithm(db, rows)
    print('\n--- 内容级引用抽样 ---')
    content_refs_sample(rows, args.content_sample)


if __name__ == '__main__':
    main()
