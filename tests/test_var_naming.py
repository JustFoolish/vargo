"""包名规范：VaM 以文件名为包 UID，meta.json 名字只用于展示。"""
import json
import os
import sys
import zipfile
from datetime import datetime

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.importer import Importer  # noqa: E402
from core.remover import Remover  # noqa: E402
from core.scanner import Scanner  # noqa: E402
from core.var_parser import VarParser  # noqa: E402
from models import VarInfo, VarType  # noqa: E402


def write_var(path, meta_creator, meta_package, dependencies=(), scene=False):
    meta = {'creatorName': meta_creator, 'packageName': meta_package,
            'dependencies': {d: '' for d in dependencies}}
    with zipfile.ZipFile(str(path), 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        zf.writestr('Custom/Scripts/test.cs', '//')
        if scene:
            zf.writestr('Saves/scene/test.json', '{}')
    return str(path)


def build_addon(tmp_path):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    return addon


def test_parser_uses_filename_as_package_name(tmp_path):
    path = tmp_path / 'Eosin.HandWristArmMorphs.3.var'
    write_var(path, 'Eosin', 'Hand Wrist Arm Morphs')
    info = VarParser.parse_var(str(path))
    assert info.name == 'Eosin.HandWristArmMorphs.3'
    assert info.package_name == 'Hand Wrist Arm Morphs'


def test_reconcile_migrates_legacy_meta_names(tmp_path):
    addon = build_addon(tmp_path)
    eosin = addon / 'Eosin.HandWristArmMorphs.2.var'
    write_var(eosin, 'Eosin', 'Hand Wrist Arm Morphs')
    scene = addon / 'Scene.Test.1.var'
    write_var(scene, 'Scene', 'Test', dependencies=['Eosin.HandWristArmMorphs.latest'], scene=True)

    db = Database(str(tmp_path / 't.db'))
    old_name = 'Eosin.Hand Wrist Arm Morphs.2'
    db.add_var(VarInfo(name=old_name, creator='Eosin', package_name='Hand Wrist Arm Morphs',
                       file_path=str(eosin), dependencies=[], installed_at=datetime.now(),
                       file_size=os.path.getsize(eosin), var_type=VarType.PLUGIN))
    db.add_var(VarInfo(name='Scene.Test.1', creator='Scene', package_name='Test',
                       file_path=str(scene),
                       dependencies=['Eosin.HandWristArmMorphs.latest'],
                       installed_at=datetime.now(), file_size=os.path.getsize(scene),
                       var_type=VarType.SCENE))
    db.add_dependency('Scene.Test.1', 'Eosin.HandWristArmMorphs.latest')
    db.add_dependency('Scene.Test.1', old_name)
    db.add_dependency(old_name, 'Some.Dep.1')
    db.create_batch('b1', 'x.zip', 'zip')
    db.add_batch_var('b1', old_name)
    db.replace_content_refs(old_name, [('Ref.Pack.1', 'Saves/scene/a.json')])
    db.mark_content_scanned(old_name, 1, 1.0)

    thumb_dir = addon / '.var_thumbnails'
    thumb_dir.mkdir()
    (thumb_dir / (old_name + '.thumb.jpg')).write_bytes(b'x')

    scanner = Scanner(db, str(addon))
    scanner.reconcile()

    new_name = 'Eosin.HandWristArmMorphs.2'
    assert db.get_var(new_name) is not None
    assert db.get_var(old_name) is None

    edges = {(e.depender, e.dependee) for e in db.get_all_dependency_edges()}
    assert (new_name, 'Some.Dep.1') in edges
    assert ('Scene.Test.1', new_name) in edges
    assert (old_name, 'Some.Dep.1') not in edges

    batch_names = {r['var_name'] for r in db.get_batch_vars('b1')}
    assert new_name in batch_names
    assert old_name not in batch_names

    assert db.get_content_refs(new_name) == [('Ref.Pack.1', 'Saves/scene/a.json')]
    assert new_name in db.get_content_scan_states()
    assert (thumb_dir / (new_name + '.thumb.jpg')).exists()

    assert Remover(db, str(addon)).dependency_summary('Scene.Test.1')[1] == 0


def test_reconcile_removes_same_file_duplicate_record(tmp_path):
    addon = build_addon(tmp_path)
    path = addon / 'Cgomes.Thamara.1.var'
    write_var(path, 'TacoCat', 'R_Room')

    db = Database(str(tmp_path / 't.db'))
    for name in ('TacoCat.R_Room.1', 'Cgomes.Thamara.1'):
        db.add_var(VarInfo(name=name, creator='x', package_name='y', file_path=str(path),
                           dependencies=[], installed_at=datetime.now(),
                           file_size=os.path.getsize(path), var_type=VarType.UNKNOWN))

    Scanner(db, str(addon)).reconcile()
    assert db.get_var('Cgomes.Thamara.1') is not None
    assert db.get_var('TacoCat.R_Room.1') is None


def test_import_fills_dependency_when_meta_name_differs_from_filename(tmp_path):
    """复现：Eosin.HandWristArmMorphs.3.var 的 meta 是 'Hand Wrist Arm Morphs'，
    场景依赖 HandWristArmMorphs.latest，导入时必须能按文件名找到并拷贝。"""
    addon = build_addon(tmp_path)
    installed = addon / 'Scene.Installed.1.var'
    write_var(installed, 'Scene', 'Installed',
              dependencies=['Eosin.HandWristArmMorphs.latest',
                            'Immersa Studios.Elf_Tower.latest'], scene=True)
    db = Database(str(tmp_path / 't.db'))
    Scanner(db, str(addon)).scan_all()

    incoming = tmp_path / 'incoming'
    incoming.mkdir()
    write_var(incoming / 'Eosin.HandWristArmMorphs.3.var', 'Eosin', 'Hand Wrist Arm Morphs')
    write_var(incoming / 'Immersa Studios.Elf_Tower.1.var', 'Immersa_Studios', 'Elf_Tower')
    write_var(incoming / 'New.Scene.1.var', 'New', 'Scene',
              dependencies=['Eosin.HandWristArmMorphs.latest',
                            'Immersa Studios.Elf_Tower.latest'], scene=True)

    importer = Importer(db, str(addon), '')
    result = importer.analyze_import(str(incoming))
    fills = importer.find_missing_fills(result)
    assert 'Eosin.HandWristArmMorphs.3' in fills
    assert 'Immersa Studios.Elf_Tower.1' in fills

    ok, msg = importer.execute_import(str(incoming), result)
    assert ok, msg
    assert '未找到' not in msg
    assert os.path.exists(addon / 'Eosin.HandWristArmMorphs.3.var')
    assert os.path.exists(addon / 'Immersa Studios.Elf_Tower.1.var')
    assert db.get_var('Eosin.HandWristArmMorphs.3') is not None
    assert db.get_var('Immersa Studios.Elf_Tower.1') is not None

    remover = Remover(db, str(addon))
    assert remover.dependency_summary('Scene.Installed.1')[1] == 0
