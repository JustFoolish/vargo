"""旧版本清理计划测试：核心是"仍被别的包精确引用的旧版本不能删"。"""
import json
import os
import sys
import zipfile

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.content_scanner import ContentScanner  # noqa: E402
from core.database import Database  # noqa: E402
from core.redundancy import RedundancyAnalyzer  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name, dependencies=(), files=None):
    parts = name.rsplit('.', 1)
    base, version = (parts[0], parts[1]) if parts[-1].isdigit() else (name, '1')
    creator, _, package = base.partition('.')
    meta = {'creatorName': creator, 'packageName': package or base,
            'dependencies': {d: '' for d in dependencies}}
    path = os.path.join(str(directory), f'{base}.{version}.var')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        zf.writestr(f'Custom/Scripts/{base}.cs', '//')
        for inner, content in (files or {}).items():
            zf.writestr(inner, content)
    return path


def build(tmp_path, specs):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    for spec in specs:
        make_var(addon, *spec)
    db = Database(str(tmp_path / 't.db'))
    Scanner(db, str(addon)).scan_all()
    return db, str(addon)


SCENE_JSON = 'Saves/scene/test.json'


def test_old_version_referenced_by_other_package_is_kept(tmp_path):
    """A 依赖新版本、B 依赖旧版本 → 旧版本必须保留。"""
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
        ('A.New.1', ('X.Pack.6',), None),
        ('B.Old.1', ('X.Pack.4',), None),
    ])
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()

    safe_names = {item.name for item in plan.safe}
    referenced_names = {item.name for item in plan.referenced}
    assert 'X.Pack.4' in referenced_names
    assert 'X.Pack.4' not in safe_names
    assert 'B.Old.1' in plan.referenced_by['X.Pack.4']


def test_unreferenced_old_version_is_safe(tmp_path):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
        ('A.New.1', ('X.Pack.6',), None),
    ])
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    assert [item.name for item in plan.safe] == ['X.Pack.4']
    assert plan.safe[0].keep_name == 'X.Pack.6'


def test_latest_reference_does_not_protect_old_version(tmp_path):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
        ('A.New.1', ('X.Pack.latest',), None),
    ])
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    assert [item.name for item in plan.safe] == ['X.Pack.4']


def test_content_uid_reference_protects_old_version(tmp_path):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
        ('A.Scene.1', (), {SCENE_JSON: json.dumps({'uid': 'X.Pack.4:/Custom/Foo'})}),
    ])
    ContentScanner(db, addon).scan_pending()
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    assert 'X.Pack.4' in {item.name for item in plan.referenced}
    assert 'A.Scene.1' in plan.referenced_by['X.Pack.4']


def test_execute_cleanup_only_removes_safe_and_keeps_highest(tmp_path):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
        ('Y.Pack.4', (), None),
        ('Y.Pack.6', (), None),
        ('B.Old.1', ('Y.Pack.4',), None),
    ])
    analyzer = RedundancyAnalyzer(db, addon)
    result = analyzer.execute_cleanup()

    assert result['removed'] == ['X.Pack.4']
    assert not os.path.exists(os.path.join(addon, 'X.Pack.4.var'))
    assert os.path.exists(os.path.join(addon, 'X.Pack.6.var'))
    assert os.path.exists(os.path.join(addon, 'Y.Pack.4.var')), '被引用的旧版本不能删'
    assert os.path.exists(os.path.join(addon, 'Y.Pack.6.var'))
    assert db.get_var('X.Pack.4') is None
    assert db.get_var('Y.Pack.4') is not None


def test_locked_file_keeps_db_record(tmp_path, monkeypatch):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
    ])
    analyzer = RedundancyAnalyzer(db, addon)

    def deny(path):
        raise PermissionError('file is locked')

    monkeypatch.setattr(os, 'remove', deny)
    result = analyzer.execute_cleanup()
    assert result['removed'] == []
    assert result['failed'] and result['failed'][0][0] == 'X.Pack.4'
    assert db.get_var('X.Pack.4') is not None
    assert os.path.exists(os.path.join(addon, 'X.Pack.4.var'))


def test_unreadable_keep_version_skips_whole_group(tmp_path):
    db, addon = build(tmp_path, [
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
    ])
    # 扫描完之后把最高版本弄坏（模拟损坏文件）
    with open(os.path.join(addon, 'X.Pack.6.var'), 'wb') as f:
        f.write(b'corrupted')

    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    assert not plan.safe
    assert plan.skipped and plan.skipped[0][0] == 'X.Pack.4'


def test_fixpoint_candidate_chain(tmp_path):
    """旧场景 S.1 依赖旧版本 X.4；S.1 自己也是旧版本。
    两者都没被外部引用时可以一起清理；一旦 S.1 被引用，X.4 也必须保留。"""
    db, addon = build(tmp_path, [
        ('S.Scene.1', ('X.Pack.4',), None),
        ('S.Scene.2', (), None),
        ('X.Pack.4', (), None),
        ('X.Pack.6', (), None),
    ])
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    safe = {item.name for item in plan.safe}
    assert {'S.Scene.1', 'X.Pack.4'} <= safe

    # 再加一个依赖 S.1 的包 → S.1 保留，X.4 也跟着保留
    make_var(addon, 'R.New.1', ('S.Scene.1',))
    Scanner(db, addon).scan_all()
    plan = RedundancyAnalyzer(db, addon).plan_cleanup()
    safe = {item.name for item in plan.safe}
    assert 'S.Scene.1' not in safe
    assert 'X.Pack.4' not in safe
