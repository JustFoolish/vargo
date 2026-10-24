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
from core.remover import Remover  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name, dependencies=(), files=None):
    """生成最小 var；files 里可以塞场景 JSON 等额外内容。"""
    parts = name.rsplit('.', 1)
    if parts[-1].isdigit():
        base, version = parts[0], parts[-1]
    else:
        base, version = name, '1'
    creator, _, package = base.partition('.')
    meta = {
        'creatorName': creator,
        'packageName': package or base,
        'dependencies': {dep: '' for dep in dependencies},
    }
    path = os.path.join(str(directory), f'{base}.{version}.var')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        for inner, content in (files or {}).items():
            zf.writestr(inner, content)
    return path


def build_library(tmp_path, specs):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    for spec in specs:
        make_var(addon, *spec)
    db = Database(str(tmp_path / 'test.db'))
    Scanner(db, str(addon)).scan_all()
    return db, str(addon)


SCENE_JSON = 'Saves/scene/test.json'


def test_content_ref_protects_even_without_meta_dependency(tmp_path):
    db, addon = build_library(tmp_path, [
        ('PetaZwega.Kelly.6', (), None),
        ('ispinox.Scene.1', (), {SCENE_JSON: json.dumps({
            'uid': 'PetaZwega.Kelly.4:/Custom/Foo',
        })}),
    ])
    remover = Remover(db, addon)

    # 只凭 meta 依赖时看不出问题
    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan.blocked_reason == ''
    assert plan.content_scanned == 0 and plan.content_total == 2

    stats = ContentScanner(db, addon).scan_pending()
    assert stats['scanned'] == 2
    assert stats['refs'] >= 1

    remover.invalidate()
    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan.blocked_reason, '场景 JSON 里的 UID 引用也必须保护 Kelly.6'
    assert 'ispinox.Scene.1' in plan.blocked_reason
    assert plan.content_scanned == plan.content_total == 2


def test_content_ref_in_batch_deletion(tmp_path):
    db, addon = build_library(tmp_path, [
        ('PackA.Kelly.4', (), None),
        ('PackA.Extra.1', (), None),
        ('ispinox.Scene.1', (), {SCENE_JSON: json.dumps({
            'uid': 'PackA.Kelly.4:/Custom/Foo',
        })}),
    ])
    ContentScanner(db, addon).scan_pending()
    db.create_batch('b1', 'PackA.zip', 'zip')
    for name in ('PackA.Kelly.4', 'PackA.Extra.1'):
        db.add_batch_var('b1', name)

    remover = Remover(db, addon)
    plan = remover.analyze_batch_deletion('b1')
    assert 'PackA.Kelly.4' in plan.protected_vars
    assert 'PackA.Extra.1' in plan.deletable_vars
    assert plan.content_scanned == plan.content_total


def test_scan_is_incremental_and_ignores_self_refs(tmp_path):
    db, addon = build_library(tmp_path, [
        ('Creator.Pack.1', (), {SCENE_JSON: json.dumps({
            'self': 'Creator.Pack.1:/Custom/Foo',
            'other': 'Other.Pkg.2:/Custom/Bar',
        })}),
    ])
    scanner = ContentScanner(db, addon)
    first = scanner.scan_pending()
    assert first['scanned'] == 1
    assert db.get_content_refs('Creator.Pack.1') == [('Other.Pkg.2', SCENE_JSON)]

    second = scanner.scan_pending()
    assert second['pending'] == 0 and second['scanned'] == 0


def test_coverage_reports_scanned_vs_total(tmp_path):
    db, addon = build_library(tmp_path, [
        ('A.Scene.1', (), {SCENE_JSON: '{"x":"B.Pack.1:/y"}'}),
        ('B.Pack.1', (), None),
    ])
    scanner = ContentScanner(db, addon)
    assert scanner.coverage() == (0, 2)
    scanner.scan_pending()
    assert scanner.coverage() == (2, 2)


def test_latest_uid_reference_also_collected(tmp_path):
    db, addon = build_library(tmp_path, [
        ('A.Scene.1', (), {SCENE_JSON: '{"uid":"B.Pack.latest:/Custom/X"}'}),
        ('B.Pack.2', (), None),
    ])
    ContentScanner(db, addon).scan_pending()
    remover = Remover(db, addon)
    plan = remover.analyze_deletion('B.Pack.2')
    assert plan.blocked_reason, '.latest 引用也必须保护已安装版本'
