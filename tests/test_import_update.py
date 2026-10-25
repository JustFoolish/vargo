"""更新检测：导入新版本后删除旧版本，并保留仍被新版本使用的依赖。"""
import json
import os
import sys
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.importer import Importer  # noqa: E402
from core.remover import Remover  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name, dependencies=(), scene=False):
    os.makedirs(directory, exist_ok=True)
    parts = name.rsplit('.', 1)
    base, version = (parts[0], parts[1]) if parts[-1].isdigit() else (name, '1')
    creator, _, package = base.partition('.')
    meta = {'creatorName': creator, 'packageName': package or base,
            'dependencies': {d: '' for d in dependencies}}
    path = os.path.join(str(directory), f'{base}.{version}.var')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        zf.writestr(f'Custom/Scripts/{base}.cs', '//')
        if scene:
            zf.writestr('Saves/scene/test.json', '{}')
    return path


def build_library(tmp_path, specs):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    for spec in specs:
        make_var(str(addon), *spec)
    db = Database(str(tmp_path / 't.db'))
    Scanner(db, str(addon)).scan_all()
    return db, str(addon)


def test_find_update_targets_detects_older_versions(tmp_path):
    db, addon = build_library(tmp_path, [
        ('X.Scene.1', (), True),
        ('X.Scene.3', (), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'X.Scene.5', (), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    updates = importer.find_update_targets(result)

    assert updates == {'X.Scene.5': ['X.Scene.1', 'X.Scene.3']}


def test_find_update_targets_ignores_same_or_newer_installed(tmp_path):
    db, addon = build_library(tmp_path, [
        ('X.Scene.5', (), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'X.Scene.3', (), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert importer.find_update_targets(result) == {}


def test_import_update_then_delete_old_keeps_shared_deps(tmp_path):
    db, addon = build_library(tmp_path, [
        ('X.Scene.1', ('Shared.Pack.1', 'OldOnly.Pack.1'), True),
        ('Shared.Pack.1', ()),
        ('OldOnly.Pack.1', ()),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'X.Scene.5', ('Shared.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert importer.find_update_targets(result) == {'X.Scene.5': ['X.Scene.1']}

    ok, msg = importer.execute_import(str(incoming), result)
    assert ok, msg
    assert os.path.exists(os.path.join(addon, 'X.Scene.5.var'))

    remover = Remover(db, addon)
    plan = remover.analyze_deletion('X.Scene.1')
    assert 'Shared.Pack.1' in plan.protected_deps, '新版本仍需要的依赖必须保留'
    assert 'OldOnly.Pack.1' in plan.deletable_deps, '只被旧版本使用的依赖应清理'

    ok, msg = remover.execute_deletion('X.Scene.1', plan)
    assert ok, msg
    assert not os.path.exists(os.path.join(addon, 'X.Scene.1.var'))
    assert os.path.exists(os.path.join(addon, 'X.Scene.5.var'))
    assert os.path.exists(os.path.join(addon, 'Shared.Pack.1.var'))
    assert not os.path.exists(os.path.join(addon, 'OldOnly.Pack.1.var'))
    assert remover.dependency_summary('X.Scene.5') == (1, 0)
