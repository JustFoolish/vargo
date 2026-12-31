import json
import os
import sys
import zipfile

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.database import Database  # noqa: E402
from core.library import LibraryIndex  # noqa: E402
from core.remover import Remover  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name: str, dependencies=()):
    """在 directory 下生成一个最小可解析的 .var（meta.json + 一个脚本）。"""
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
        zf.writestr(f'Custom/Scripts/{base}.cs', '// dummy')
    return path


def build_library(tmp_path, specs):
    """specs: [(name, [deps...]), ...]，返回 (db, addon_dir, remover, scanner)。"""
    addon = tmp_path / 'AddonPackages'
    addon.mkdir(exist_ok=True)
    for name, deps in specs:
        make_var(addon, name, deps)
    db = Database(str(tmp_path / 'test.db'))
    scanner = Scanner(db, str(addon))
    scanner.scan_all()
    return db, str(addon), Remover(db, str(addon)), scanner


def test_upgrade_version_satisfies_dependency(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('PetaZwega.Kelly.6', []),
        ('ispinox.Scene.1', ['PetaZwega.Kelly.4']),
    ])

    # VaM 规则：Kelly.6 >= Kelly.4，所以 Kelly.6 被场景依赖
    assert remover._get_dependents_list('PetaZwega.Kelly.6') == ['ispinox.Scene.1']

    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan is not None
    assert plan.blocked_reason, '删除唯一的满足版本应被阻止'

    ok, msg = remover.execute_deletion('PetaZwega.Kelly.6', plan)
    assert ok is False
    assert os.path.exists(os.path.join(addon, 'PetaZwega.Kelly.6.var'))


def test_older_version_can_be_deleted_when_newer_satisfies(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('PetaZwega.Kelly.5', []),
        ('PetaZwega.Kelly.6', []),
        ('ispinox.Scene.1', ['PetaZwega.Kelly.6']),
    ])

    plan = remover.analyze_deletion('PetaZwega.Kelly.5')
    assert plan.blocked_reason == ''
    ok, _ = remover.execute_deletion('PetaZwega.Kelly.5', plan)
    assert ok is True
    assert not os.path.exists(os.path.join(addon, 'PetaZwega.Kelly.5.var'))
    assert os.path.exists(os.path.join(addon, 'PetaZwega.Kelly.6.var'))


def test_batch_deletion_keeps_version_still_needed(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('PackA.Scene.1', ['PetaZwega.Kelly.4']),
        ('PackA.Extra.1', []),
        ('PetaZwega.Kelly.4', []),
        ('ispinox.Scene.1', ['PetaZwega.Kelly.4']),
    ])
    db.create_batch('batch1', 'PackA.zip', 'zip')
    for name in ('PackA.Scene.1', 'PackA.Extra.1', 'PetaZwega.Kelly.4'):
        db.add_batch_var('batch1', name, 'main' if name.endswith('Scene.1') else 'accessory')

    plan = remover.analyze_batch_deletion('batch1')
    assert plan is not None
    assert 'PetaZwega.Kelly.4' in plan.protected_vars
    assert 'PetaZwega.Kelly.4' not in plan.deletable_vars

    ok, _ = remover.execute_batch_deletion(plan)
    assert ok is True
    assert os.path.exists(os.path.join(addon, 'PetaZwega.Kelly.4.var'))
    assert not os.path.exists(os.path.join(addon, 'PackA.Extra.1.var'))


def test_unscanned_file_still_protects(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('PetaZwega.Kelly.6', []),
    ])
    # 扫描之后才放进目录的 var（数据库不知道）
    make_var(addon, 'ispinox.NewScene.1', ['PetaZwega.Kelly.4'])

    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan.blocked_reason, '未扫描文件里的依赖也必须保护'


def test_ghost_record_is_not_treated_as_installed(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('PetaZwega.Kelly.6', []),
        ('ispinox.Scene.1', ['PetaZwega.Kelly.6']),
    ])
    # 场景文件被外部删掉，数据库仍有记录 → 幽灵记录不应再保护 Kelly.6
    os.remove(os.path.join(addon, 'ispinox.Scene.1.var'))

    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan.blocked_reason == ''
    assert plan.missing_file is False


def test_ghost_main_only_cleans_database(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [('PetaZwega.Kelly.6', [])])
    os.remove(os.path.join(addon, 'PetaZwega.Kelly.6.var'))

    plan = remover.analyze_deletion('PetaZwega.Kelly.6')
    assert plan.missing_file is True
    ok, msg = remover.execute_deletion('PetaZwega.Kelly.6', plan)
    assert ok is True
    assert db.get_var('PetaZwega.Kelly.6') is None


def test_reconcile_removes_ghosts_and_adds_unscanned(tmp_path):
    db, addon, remover, scanner = build_library(tmp_path, [
        ('PackA.Scene.1', []),
        ('PackB.Scene.1', []),
    ])
    os.remove(os.path.join(addon, 'PackB.Scene.1.var'))
    make_var(addon, 'PackC.Scene.1', [])

    removed, added, errors = scanner.reconcile()
    assert 'PackB.Scene.1' in removed
    assert 'PackC.Scene.1' in added
    assert errors == []
    assert db.get_var('PackB.Scene.1') is None
    assert db.get_var('PackC.Scene.1') is not None


def test_plan_rescues_only_the_minimum_needed_version(tmp_path):
    """有两个可用版本时，只救回满足条件的那一个（最高的）。"""
    db, addon, remover, _ = build_library(tmp_path, [
        ('PackA.Scene.1', []),
        ('PetaZwega.Kelly.5', []),
        ('PetaZwega.Kelly.6', []),
        ('ispinox.Scene.1', ['PetaZwega.Kelly.5']),
    ])
    db.create_batch('b1', 'PackA.zip', 'zip')
    for name in ('PackA.Scene.1', 'PetaZwega.Kelly.5', 'PetaZwega.Kelly.6'):
        db.add_batch_var('b1', name)

    plan = remover.analyze_batch_deletion('b1')
    # 场景要 >=5，保留 6 即可满足；5 可以删
    assert 'PetaZwega.Kelly.6' in plan.protected_vars
    assert 'PetaZwega.Kelly.5' in plan.deletable_vars


def test_version_parser_rules():
    from core.versioning import dep_satisfied_by, best_match

    assert dep_satisfied_by('A.B.4', 'A.B.6')
    assert dep_satisfied_by('A.B.4', 'A.B.4')
    assert not dep_satisfied_by('A.B.5', 'A.B.4')
    assert dep_satisfied_by('A.B.latest', 'A.B.1')
    assert dep_satisfied_by('A.B', 'A.B.9')
    assert best_match('A.B.4', ['A.B.3', 'A.B.6', 'A.B.5']) == 'A.B.6'
def test_estimate_deletion_bytes_matches_disk_files(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('Scene.Main.1', ['Unique.Dep.1']),
        ('Unique.Dep.1', []),
    ])
    plan = remover.analyze_deletion('Scene.Main.1')
    expected = (os.path.getsize(os.path.join(addon, 'Scene.Main.1.var'))
                + os.path.getsize(os.path.join(addon, 'Unique.Dep.1.var')))
    assert remover.estimate_deletion_bytes(plan) == expected

    ok, _ = remover.execute_deletion('Scene.Main.1', plan)
    assert ok
    assert remover.last_freed_bytes == expected, '实际释放应按成功删除的文件累计'


def test_estimate_batch_deletion_bytes_matches_actual(tmp_path):
    db, addon, remover, _ = build_library(tmp_path, [
        ('Pack.Scene.1', ['Pack.Dep.1']),
        ('Pack.Dep.1', []),
    ])
    db.create_batch('b1', 'Pack.zip', 'zip')
    db.add_batch_var('b1', 'Pack.Scene.1', 'main')
    db.add_batch_var('b1', 'Pack.Dep.1')

    plan = remover.analyze_batch_deletion('b1')
    expected = (os.path.getsize(os.path.join(addon, 'Pack.Scene.1.var'))
                + os.path.getsize(os.path.join(addon, 'Pack.Dep.1.var')))
    assert remover.estimate_batch_deletion_bytes(plan) == expected

    ok, msg = remover.execute_batch_deletion(plan)
    assert ok, msg
    assert remover.last_freed_bytes == expected


def test_partial_deletion_reports_actual_freed(tmp_path, monkeypatch):
    db, addon, remover, _ = build_library(tmp_path, [
        ('Scene.Main.1', ['Unique.Dep.1']),
        ('Unique.Dep.1', []),
    ])
    plan = remover.analyze_deletion('Scene.Main.1')
    main_size = os.path.getsize(os.path.join(addon, 'Scene.Main.1.var'))
    original_remove = os.remove

    def fake_remove(path):
        if os.path.basename(path).startswith('Unique.Dep.1'):
            raise PermissionError('locked for test')
        return original_remove(path)

    monkeypatch.setattr(os, 'remove', fake_remove)
    ok, msg = remover.execute_deletion('Scene.Main.1', plan)
    assert ok is False
    assert '实际释放' in msg
    assert remover.last_freed_bytes == main_size
    assert os.path.exists(os.path.join(addon, 'Unique.Dep.1.var'))


