"""导入推荐：包内 var 能补齐库内缺失依赖时，应被标记为推荐。"""
import json
import os
import sys
import zipfile

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.importer import Importer  # noqa: E402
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


def test_recommends_var_that_fills_missing_dependency(tmp_path):
    db, addon = build_library(tmp_path, [
        ('Scene.Installed.1', ('Missing.Pack.1',), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Missing.Pack.1')
    make_var(str(incoming), 'New.Scene.1', ('Missing.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert result.success

    fills = importer.find_missing_fills(result)
    assert 'Missing.Pack.1' in fills
    probe = fills['Missing.Pack.1']
    assert any(depender == 'Scene.Installed.1' and dep == 'Missing.Pack.1'
               for depender, dep in probe)


def test_higher_version_in_package_fills_older_requirement(tmp_path):
    db, addon = build_library(tmp_path, [
        ('Scene.Installed.1', ('Up.Pack.4',), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Up.Pack.6')
    make_var(str(incoming), 'New.Scene.1', ('Up.Pack.6',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    fills = importer.find_missing_fills(result)

    assert 'Up.Pack.6' in fills, '包里的更高版本也应算作能补齐 Up.Pack.4'
    assert fills['Up.Pack.6'][0][1] == 'Up.Pack.4'


def test_no_recommendation_when_library_has_no_missing_dependency(tmp_path):
    db, addon = build_library(tmp_path, [
        ('Scene.Installed.1', ('Lib.Pack.1',), True),
        ('Lib.Pack.1', (), False),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Other.Pack.1')
    make_var(str(incoming), 'New.Scene.1', ('Other.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert importer.find_missing_fills(result) == {}


def test_package_without_the_missing_dependency_is_not_recommended(tmp_path):
    db, addon = build_library(tmp_path, [
        ('Scene.Installed.1', ('Missing.Pack.1',), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Unrelated.Pack.1')
    make_var(str(incoming), 'New.Scene.1', ('Unrelated.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert importer.find_missing_fills(result) == {}
