"""重复/冗余体检（只读）：多版本、孤儿包、内容完全相同的文件。

数据库会先复制到临时目录再分析；不会删除或修改任何 .var。

    python tests/analyze_redundancy.py                 # 基于已缓存的内容引用
    python tests/analyze_redundancy.py --scan-content  # 先做内容级扫描再做可达性分析
    python tests/analyze_redundancy.py --hash          # 额外检查内容完全相同的文件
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=os.path.join(REPO_ROOT, 'vargo.db'))
    parser.add_argument('--scan-content', action='store_true')
    parser.add_argument('--hash', action='store_true', help='检查内容完全相同的文件（较慢）')
    args = parser.parse_args()

    temp_dir = tempfile.mkdtemp(prefix='vargo_redundancy_')
    db_copy = os.path.join(temp_dir, 'vargo.db')
    shutil.copy(args.db, db_copy)
    db = Database(db_copy)

    if args.scan_content:
        print('内容级扫描中（只写临时数据库副本）...')
        stats = ContentScanner(db, ADDON_DIR).scan_pending()
        print(f'  扫描 {stats["scanned"]} 个 var，引用 {stats["refs"]} 条，错误 {stats["errors"]} 个')

    report = RedundancyAnalyzer(db, ADDON_DIR).analyze(check_duplicates=args.hash)

    print(f'\n已安装: {report.installed_count} 个 var'
          f'（内容级覆盖率 {report.content_scanned}/{report.content_total}）')

    print(f'\n一、多版本冗余: {len(report.redundant_versions)} 个，可回收 {human(report.redundant_size)}')
    print('   （VaM 只加载同一包的最高版本，其它版本永远不会被使用）')
    for item in report.redundant_versions[:10]:
        print(f'   {human(item.size):>10}  {item.name}  → 已有 {item.highest}')

    print(f'\n二、孤儿包（无任何已安装场景可达）: {len(report.orphans)} 个，{human(report.orphan_size)}')
    print('   （可能是删场景后遗留，也可能是你手动装的独立服装/道具，需人工确认）')
    for item in report.orphans[:10]:
        print(f'   {human(item.size):>10}  {item.name}  [{item.var_type}]')

    if args.hash:
        print(f'\n三、内容完全相同的文件: {len(report.duplicate_files)} 组')
        for group in report.duplicate_files[:10]:
            print('   ' + ' == '.join(os.path.basename(p) for p in group))

    if report.duplicate_records:
        print(f'\n四、同一文件的多条数据库记录: {len(report.duplicate_records)} 组')
        for kept, dropped in report.duplicate_records[:10]:
            print(f'   保留 {kept}，忽略 {dropped}')


if __name__ == '__main__':
    main()
