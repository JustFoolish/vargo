"""旧版本清理 CLI。

默认 dry-run：数据库复制到临时目录后分析，不删任何文件。
只有显式 --apply --yes 才会真正删除（安全集合以外的旧版本一律保留）。

    python tests/cleanup_old_versions.py                # 只读预览
    python tests/cleanup_old_versions.py --scan-content # 先补内容级引用再预览
    python tests/cleanup_old_versions.py --apply --yes  # 真正删除
"""
import argparse
import os
import shutil
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from core.content_scanner import ContentScanner  # noqa: E402
from core.database import Database              # noqa: E402
from core.redundancy import RedundancyAnalyzer  # noqa: E402

ADDON_DIR = r'C:\Users\19048\games\SVIP-S\AddonPackages'


def human(size: int) -> str:
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024:
            return f'{value:.1f} {unit}'
        value /= 1024
    return f'{value:.1f} TB'


def print_plan(plan):
    print(f'\n可安全清理的旧版本: {len(plan.safe)} 个，{human(plan.safe_size)}')
    print(f'保留（仍被引用）: {len(plan.referenced)} 个，{human(plan.referenced_size)}')
    print(f'深度清理候选（无任何场景使用的非场景包）: {len(plan.orphans)} 个，{human(plan.orphan_size)}')
    if plan.skipped:
        print(f'跳过: {len(plan.skipped)} 个（保留版本文件不可读）')
    if plan.content_scanned < plan.content_total:
        print(f'⚠ 内容级检查未完成: {plan.content_scanned}/{plan.content_total}')

    print('\n--- 将删除的旧版本 ---')
    for item in plan.safe[:30]:
        print(f'  {human(item.size):>9}  {item.name}  → 保留 {item.keep_name}')
    if len(plan.safe) > 30:
        print(f'  ... 共 {len(plan.safe)} 个')

    print('\n--- 保留（仍被其他包精确引用）---')
    for item in plan.referenced[:15]:
        refs = plan.referenced_by.get(item.name, [])
        print(f'  {human(item.size):>9}  {item.name}  <- {", ".join(refs[:3])}')
    if len(plan.referenced) > 15:
        print(f'  ... 共 {len(plan.referenced)} 个')

    print('\n--- 深度清理候选（默认不删）---')
    for item in plan.orphans[:15]:
        print(f'  {human(item.size):>9}  {item.name}  [{item.var_type}]')
    if len(plan.orphans) > 15:
        print(f'  ... 共 {len(plan.orphans)} 个')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=os.path.join(REPO_ROOT, 'vargo.db'))
    parser.add_argument('--scan-content', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--include-orphans', action='store_true',
                        help='深度清理：同时删除没有任何场景使用的非场景包（有风险）')
    args = parser.parse_args()

    if args.apply:
        if not args.yes:
            print('拒绝执行：真正删除需要同时加 --apply --yes')
            return 2
        db = Database(args.db)
        analyzer = RedundancyAnalyzer(db, ADDON_DIR)
        plan = analyzer.plan_cleanup()
        print_plan(plan)
        result = analyzer.execute_cleanup(include_orphans=args.include_orphans)
        print(f'\n已删除 {len(result["removed"])} 个，释放 {human(result["freed"])}')
        if result.get('orphans_removed'):
            print(f'其中深度清理 {result["orphans_removed"]} 个未使用包')
        if result['failed']:
            print(f'失败 {len(result["failed"])} 个: {result["failed"][:5]}')
        return 0 if not result['failed'] else 1

    temp_dir = tempfile.mkdtemp(prefix='vargo_cleanup_')
    db_copy = os.path.join(temp_dir, 'vargo.db')
    shutil.copy(args.db, db_copy)
    db = Database(db_copy)
    if args.scan_content:
        print('内容级扫描中（只写临时数据库副本）...')
        stats = ContentScanner(db, ADDON_DIR).scan_pending()
        print(f'  扫描 {stats["scanned"]} 个 var，引用 {stats["refs"]} 条')

    plan = RedundancyAnalyzer(db, ADDON_DIR).plan_cleanup()
    print_plan(plan)
    print('\n（dry-run：未删除任何文件；确认无误后加 --apply --yes 执行）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
