"""清理完整性测试：删除/对账之后不能留下"删了又复活"的残留。"""
import json
import os
import sys
import zipfile

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.remover import Remover  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name, dependencies=()):
    parts = name.rsplit('.', 1)
    base, version = (parts[0], parts[1]) if parts[-1].isdigit() else (name, '1')
    creator, _, package = base.partition('.')
    meta = {'creatorName': creator, 'packageName': package or base,
            'dependencies': {d: '' for d in dependencies}}
    path = os.path.join(str(directory), f'{base}.{version}.var')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        zf.writestr(f'Custom/Scripts/{base}.cs', '//')
    return path


def build(tmp_path, specs):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    for spec in specs:
        make_var(addon, *spec)
    db = Database(str(tmp_path / 't.db'))
    scanner = Scanner(db, str(addon))
    scanner.scan_all()
    return db, str(addon), scanner


def test_deletion_failure_keeps_db_record(tmp_path, monkeypatch):
    db, addon, _ = build(tmp_path, [('Pack.Scene.1', [])])
    remover = Remover(db, addon)
    plan = remover.analyze_deletion('Pack.Scene.1')

    def deny(path):
        raise PermissionError('file is locked')

    monkeypatch.setattr(os, 'remove', deny)
    ok, msg = remover.execute_deletion('Pack.Scene.1', plan)
    assert ok is False, '文件没删掉就不能报告成功'
    assert 'locked' in msg or '失败' in msg
    # 记录必须保留，否则下次 reconcile 会把它当"新文件"重新加回来
    assert db.get_var('Pack.Scene.1') is not None
    assert os.path.exists(os.path.join(addon, 'Pack.Scene.1.var'))


def test_batch_deletion_failure_keeps_db_record(tmp_path, monkeypatch):
    db, addon, _ = build(tmp_path, [('Pack.A.1', []), ('Pack.B.1', [])])
    db.create_batch('b1', 'Pack.zip', 'zip')
    db.add_batch_var('b1', 'Pack.A.1')
    db.add_batch_var('b1', 'Pack.B.1')

    remover = Remover(db, addon)
    plan = remover.analyze_batch_deletion('b1')

    def deny(path):
        raise PermissionError('file is locked')

    monkeypatch.setattr(os, 'remove', deny)
    ok, msg = remover.execute_batch_deletion(plan)
    assert ok is False
    assert db.get_var('Pack.A.1') is not None
    assert db.get_var('Pack.B.1') is not None


def test_reconcile_removes_orphan_thumbnails(tmp_path):
    db, addon, scanner = build(tmp_path, [('Pack.A.1', []), ('Pack.B.1', [])])
    thumb_dir = os.path.join(addon, '.var_thumbnails')
    os.makedirs(thumb_dir, exist_ok=True)
    for name in ('Pack.A.1', 'Pack.B.1', 'Ghost.Old.9'):
        with open(os.path.join(thumb_dir, name + '.thumb.jpg'), 'wb') as f:
            f.write(b'x')

    os.remove(os.path.join(addon, 'Pack.B.1.var'))
    scanner.reconcile()

    remaining = set(os.listdir(thumb_dir))
    assert 'Pack.A.1.thumb.jpg' in remaining
    assert 'Pack.B.1.thumb.jpg' not in remaining
    assert 'Ghost.Old.9.thumb.jpg' not in remaining


def test_reconcile_prunes_stale_graph_rows(tmp_path):
    db, addon, scanner = build(tmp_path, [('Pack.A.1', [])])
    db.add_dependency('Ghost.Gone.1', 'Pack.A.1')
    db.add_dependency('Pack.A.1', 'Missing.Pack.1')

    scanner.reconcile()
    edges = [(e.depender, e.dependee) for e in db.get_all_dependency_edges()]
    assert ('Ghost.Gone.1', 'Pack.A.1') not in edges, '依赖者已不存在的边应清掉'
    assert ('Pack.A.1', 'Missing.Pack.1') in edges, '指向缺失包的边要保留（依赖仍然存在）'
