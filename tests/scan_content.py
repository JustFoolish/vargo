"""手动构建/刷新内容级深度检查缓存（写入 vargo.db 的 content_refs 表）。

只扫描 .var 内部文件，不会修改或删除任何 .var。

    python tests/scan_content.py            # 增量扫描 vargo.db
    python tests/scan_content.py --reset    # 先清空缓存再全量扫描
"""
import argparse
import os
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from core.content_scanner import ContentScanner  # noqa: E402
from core.database import Database              # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=os.path.join(REPO_ROOT, 'vargo.db'))
    parser.add_argument('--reset', action='store_true')
    args = parser.parse_args()

    db = Database(args.db)
    if args.reset:
        db.clear_content_cache()

    scanner = ContentScanner(db, r'C:\Users\19048\games\SVIP-S\AddonPackages')
    started = time.time()
    last = [0]

    def progress(done, total):
        if done - last[0] >= 50 or done == total:
            last[0] = done
            print(f'\r扫描 {done}/{total}', end='', flush=True)

    stats = scanner.scan_pending(progress=progress)
    elapsed = time.time() - started
    scanned, total = scanner.coverage()
    print(f'\n完成: 扫描 {stats["scanned"]} 个 var，收集引用 {stats["refs"]} 条，'
          f'错误 {stats["errors"]} 个，用时 {elapsed:.1f}s')
    print(f'覆盖率: {scanned}/{total}')


if __name__ == '__main__':
    main()
