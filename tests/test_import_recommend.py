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


def test_import_scene_then_delete_keeps_filled_dependency(tmp_path):
    """导入能补齐依赖的场景后删掉场景，应保留被其他场景需要的依赖。"""
    db, addon = build_library(tmp_path, [
        ('Installed.Scene.1', ('Missing.Pack.1',), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Missing.Pack.1')
    make_var(str(incoming), 'New.Scene.1', ('Missing.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    ok, _ = importer.execute_import(str(incoming), result)
    assert ok
    assert os.path.exists(os.path.join(addon, 'Missing.Pack.1.var'))
    assert os.path.exists(os.path.join(addon, 'New.Scene.1.var'))

    remover = Remover(db, addon)
    plan = remover.analyze_deletion('New.Scene.1')
    assert 'Missing.Pack.1' in plan.protected_deps, '被其他场景需要的依赖必须受保护'

    ok, _ = remover.execute_deletion('New.Scene.1', plan)
    assert ok
    assert not os.path.exists(os.path.join(addon, 'New.Scene.1.var'))
    assert os.path.exists(os.path.join(addon, 'Missing.Pack.1.var'))
    assert db.get_var('New.Scene.1') is None
    assert remover.dependency_summary('Installed.Scene.1') == (1, 0)


def test_reimport_fills_deps_of_existing_scene_without_overwriting_it(tmp_path):
    """已存在的场景缺依赖时，重新导入同一个包只补依赖、不覆盖场景。"""
    db, addon = build_library(tmp_path, [
        ('Scene.Existing.1', ('Dep.Pack.1',), True),
    ])
    scene_path = os.path.join(addon, 'Scene.Existing.1.var')
    with open(scene_path, 'rb') as handle:
        scene_bytes = handle.read()
    scene_mtime = os.path.getmtime(scene_path)

    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Scene.Existing.1', ('Dep.Pack.1',), True)
    make_var(str(incoming), 'Dep.Pack.1')

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert result.main_var_exists, '场景文件已存在，应判定为已存在'
    assert 'Dep.Pack.1' in importer.find_missing_fills(result)

    ok, _ = importer.execute_import(str(incoming), result)
    assert ok
    assert os.path.exists(os.path.join(addon, 'Dep.Pack.1.var')), '缺失依赖应被补上'
    with open(scene_path, 'rb') as handle:
        assert handle.read() == scene_bytes, '已有场景不应被重新覆盖'
    assert os.path.getmtime(scene_path) == scene_mtime

    remover = Remover(db, addon)
    assert remover.dependency_summary('Scene.Existing.1') == (1, 0)


def test_keep_deps_only_can_use_fill_from_another_main(tmp_path):
    """补齐项来自包里另一个主 Var 时，选中不需要它的场景也应能"仅补齐依赖"。"""
    db, addon = build_library(tmp_path, [
        ('Installed.Scene.1', ('Missing.Pack.1',), True),
    ])
    incoming = tmp_path / 'incoming'
    make_var(str(incoming), 'Missing.Pack.1')
    make_var(str(incoming), 'Unrelated.Pack.1')
    make_var(str(incoming), 'A.Scene.1', (), True)
    make_var(str(incoming), 'B.Scene.1', ('Missing.Pack.1',), True)
    make_var(str(incoming), 'C.Scene.1', ('Unrelated.Pack.1',), True)

    importer = Importer(db, addon, '')
    result = importer.analyze_import(str(incoming))
    assert 'Missing.Pack.1' in importer.find_missing_fills(result)

    selected = next(v for v in result.main_vars if v.name == 'A.Scene.1')
    result.selected_main_var = selected
    result.selected_main_var_path = next(
        p for v, p in zip(result.main_vars, result.main_var_paths) if v.name == 'A.Scene.1')

    # GUI 会把"能补齐缺失依赖"的 var 作为额外依赖传进来
    ok, msg = importer.execute_import(str(incoming), result,
                                      extra_dep_names=['Missing.Pack.1'])
    assert ok, msg
    assert os.path.exists(os.path.join(addon, 'Missing.Pack.1.var'))
    assert os.path.exists(os.path.join(addon, 'A.Scene.1.var'))
    assert not os.path.exists(os.path.join(addon, 'B.Scene.1.var')), '只导入选中的主 Var'
    assert not os.path.exists(os.path.join(addon, 'Unrelated.Pack.1.var')), '不导入其他主 Var 的无关依赖'

    remover = Remover(db, addon)
    plan = remover.analyze_deletion('A.Scene.1')
    assert 'Missing.Pack.1' not in plan.deletable_deps
    ok, _ = remover.execute_deletion('A.Scene.1', plan)
    assert ok
    assert not os.path.exists(os.path.join(addon, 'A.Scene.1.var'))
    assert os.path.exists(os.path.join(addon, 'Missing.Pack.1.var'))
    assert remover.dependency_summary('Installed.Scene.1') == (1, 0)


