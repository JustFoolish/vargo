"""场景可游玩度分类：区分入口场景、环境、素材/角色展示、工具面板。"""
import json
import os
import sys
import zipfile
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.scanner import Scanner  # noqa: E402
from core.var_parser import VarParser  # noqa: E402
from models import VarInfo, VarType  # noqa: E402


def make_scene(path, atom_types=(), with_json=True):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    base = os.path.basename(str(path))[:-4]
    meta = {'creatorName': base.split('.')[0], 'packageName': base.split('.')[1] if '.' in base else base,
            'dependencies': {}}
    with zipfile.ZipFile(str(path), 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        if with_json:
            scene = {'atoms': [{'type': t, 'storables': [{'id': 'control'}]} for t in atom_types]}
            zf.writestr('Saves/scene/test.json', json.dumps(scene))
        else:
            zf.writestr('Saves/scene/test.jpg', b'x')
    return str(path)


def test_playable_scene_with_two_persons(tmp_path):
    info = VarParser.parse_var(make_scene(
        tmp_path / 'A.Play.1.var', ['Person', 'Person', 'CustomUnityAsset']))
    assert info.var_type == VarType.SCENE
    assert info.scene_kind == 'playable'
    assert info.scene_persons == 2


def test_environment_scene_without_person(tmp_path):
    info = VarParser.parse_var(make_scene(
        tmp_path / 'B.Env.1.var', ['WindowCamera', 'CoreControl', 'CustomUnityAsset', 'InvisibleLight']))
    assert info.scene_kind == 'environment'


def test_look_scene_single_person_without_props(tmp_path):
    info = VarParser.parse_var(make_scene(
        tmp_path / 'C.Look.1.var', ['WindowCamera', 'CoreControl', 'Person', 'InvisibleLight']))
    assert info.scene_kind == 'look'


def test_utility_scene_only_system_atoms(tmp_path):
    info = VarParser.parse_var(make_scene(
        tmp_path / 'D.Util.1.var', ['WindowCamera', 'PlayerNavigationPanel', 'CoreControl', 'VRController']))
    assert info.scene_kind == 'utility'


def test_scene_folder_without_json_is_not_a_scene(tmp_path):
    info = VarParser.parse_var(make_scene(tmp_path / 'E.NotScene.1.var', with_json=False))
    assert info.var_type != VarType.SCENE
    assert info.scene_kind == ''


def test_reconcile_backfills_scene_kind_for_old_rows(tmp_path):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir()
    path = make_scene(addon / 'F.Play.1.var', ['Person', 'Person'])

    db = Database(str(tmp_path / 't.db'))
    db.add_var(VarInfo(name='F.Play.1', creator='F', package_name='Play',
                       file_path=path, dependencies=[], installed_at=datetime.now(),
                       file_size=os.path.getsize(path), var_type=VarType.SCENE,
                       scene_kind=''))

    Scanner(db, str(addon)).reconcile()
    info = db.get_var('F.Play.1')
    assert info is not None
    assert info.scene_kind == 'playable'
    assert info.scene_persons == 2


def test_reconcile_reclassifies_scene_without_json(tmp_path):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir()
    path = make_scene(addon / 'G.NotScene.1.var', with_json=False)

    db = Database(str(tmp_path / 't.db'))
    db.add_var(VarInfo(name='G.NotScene.1', creator='G', package_name='NotScene',
                       file_path=path, dependencies=[], installed_at=datetime.now(),
                       file_size=os.path.getsize(path), var_type=VarType.SCENE,
                       scene_kind=''))

    Scanner(db, str(addon)).reconcile()
    info = db.get_var('G.NotScene.1')
    assert info is not None
    assert info.var_type != VarType.SCENE
    assert info.scene_kind == ''

