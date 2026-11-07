"""源包收藏/清理：zip 覆盖率、场景评分汇总、自动建议与手动状态。"""
import json
import os
import sys
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.archive_manager import (  # noqa: E402
    ArchiveManager, DELETE, KEEP, REVIEW, RATING_DISLIKE, RATING_FAVORITE,
)
from core.database import Database  # noqa: E402
from core.scanner import Scanner  # noqa: E402


def make_var(directory, name, scene=True):
    os.makedirs(str(directory), exist_ok=True)
    base, version = name.rsplit('.', 1)
    creator, _, package = base.partition('.')
    meta = {'creatorName': creator, 'packageName': package or base, 'dependencies': {}}
    path = os.path.join(str(directory), f'{base}.{version}.var')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('meta.json', json.dumps(meta))
        if scene:
            zf.writestr('Saves/scene/test.json', json.dumps({'atoms': [{'type': 'Person'} for _ in range(2)]}))
        else:
            zf.writestr('Custom/Scripts/test.cs', '//')
    return path


def make_zip(path, var_paths):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with zipfile.ZipFile(str(path), 'w', zipfile.ZIP_DEFLATED) as zf:
        for var_path in var_paths:
            zf.write(var_path, os.path.basename(var_path))
    return str(path)


def build(tmp_path):
    addon = tmp_path / 'AddonPackages'
    addon.mkdir()
    db = Database(str(tmp_path / 't.db'))
    return db, addon


def test_keep_when_any_installed_scene_is_favorite(tmp_path):
    db, addon = build(tmp_path)
    scene = make_var(addon, 'A.Scene.1')
    make_var(addon, 'B.Other.1')
    Scanner(db, str(addon)).scan_all()
    db.set_var_rating('A.Scene.1', RATING_FAVORITE)

    archive = make_zip(tmp_path / 'archives' / 'pack.zip', [scene])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    infos = manager.scan()

    assert len(infos) == 1
    info = infos[0]
    assert info.auto_status == KEEP
    assert info.status == KEEP
    assert info.favorite_count == 1
    assert info.installed_count == 1


def test_delete_when_all_installed_scenes_disliked(tmp_path):
    db, addon = build(tmp_path)
    scene_a = make_var(addon, 'A.Scene.1')
    scene_b = make_var(addon, 'B.Scene.1')
    Scanner(db, str(addon)).scan_all()
    db.set_var_rating('A.Scene.1', RATING_DISLIKE)
    db.set_var_rating('B.Scene.1', RATING_DISLIKE)
    # 两个场景都已安装，但评分让自动建议为可删
    archive = make_zip(tmp_path / 'archives' / 'all_disliked.zip', [scene_a, scene_b])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]
    assert info.dislike_count == 2
    assert info.auto_status == DELETE


def test_review_when_scene_unrated(tmp_path):
    db, addon = build(tmp_path)
    scene = make_var(addon, 'A.Scene.1')
    Scanner(db, str(addon)).scan_all()
    archive = make_zip(tmp_path / 'archives' / 'review.zip', [scene])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    assert manager.scan()[0].auto_status == REVIEW


def test_manual_status_overrides_auto(tmp_path):
    db, addon = build(tmp_path)
    scene = make_var(addon, 'A.Scene.1')
    Scanner(db, str(addon)).scan_all()
    db.set_var_rating('A.Scene.1', RATING_DISLIKE)
    archive = make_zip(tmp_path / 'archives' / 'manual.zip', [scene])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))

    info = manager.scan()[0]
    assert info.auto_status == DELETE
    assert info.status == DELETE

    db.set_archive_status(archive, KEEP)
    info = manager.scan()[0]
    assert info.manual_status == KEEP
    assert info.status == KEEP

    db.set_archive_status(archive, '')
    assert manager.scan()[0].status == DELETE


def test_version_aware_coverage_and_unimported_count(tmp_path):
    db, addon = build(tmp_path)
    make_var(addon, 'A.Scene.2')
    Scanner(db, str(addon)).scan_all()
    db.set_var_rating('A.Scene.2', RATING_FAVORITE)

    # zip 里是旧版 .1，但本地已安装 .2，应算覆盖
    src = tmp_path / 'src'
    old_scene = make_var(src, 'A.Scene.1')
    old_tmp = tmp_path / 'src2'
    unimported = make_var(old_tmp, 'Z.Missing.1')
    archive = make_zip(tmp_path / 'archives' / 'coverage.zip', [old_scene, unimported])

    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]
    assert info.installed_count == 1
    assert info.unimported_count == 1
    assert info.auto_status == KEEP


def test_delete_archive_removes_file_and_clears_status(tmp_path):
    db, addon = build(tmp_path)
    scene = make_var(addon, 'A.Scene.1')
    Scanner(db, str(addon)).scan_all()
    archive = make_zip(tmp_path / 'archives' / 'delete_me.zip', [scene])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]
    db.set_archive_status(archive, DELETE)

    ok, msg, freed = manager.delete(archive)
    assert ok, msg
    assert freed > 0
    assert not os.path.exists(archive)
    assert manager.database.get_archive_statuses().get(archive) is None


def test_favorite_author_keeps_all_works_even_unimported(tmp_path):
    db, addon = build(tmp_path)
    make_var(addon, 'Fav.Scene.1')  # 安装的是同作者场景
    Scanner(db, str(addon)).scan_all()
    db.set_favorite_author('Fav')

    # zip 里放的是同作者一个完全没安装的作品
    src = tmp_path / 'src'
    unimported = make_var(src, 'Fav.Other.1')
    archive = make_zip(tmp_path / 'archives' / 'fav.zip', [unimported])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]

    assert info.favorite_author_names == ['Fav']
    assert info.favorite_author_count == 1
    assert info.auto_status == KEEP
    assert '喜欢作者' in info.auto_reason


def test_favorite_author_counts_installed_scene_as_favorite(tmp_path):
    db, addon = build(tmp_path)
    scene = make_var(addon, 'Fav.Scene.1')
    Scanner(db, str(addon)).scan_all()
    db.set_favorite_author('Fav')
    archive = make_zip(tmp_path / 'archives' / 'fav_installed.zip', [scene])

    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]
    assert info.favorite_count == 1
    assert info.unrated_count == 0
    assert info.auto_status == KEEP
    assert info.installed_scenes[0].author_favorite is True


def test_favorite_plugin_author_does_not_keep_all_archives(tmp_path):
    """喜欢一个只做插件的作者，不应把所有引用该插件的包都保留。"""
    db, addon = build(tmp_path)
    make_var(addon, 'Plugin.Pack.1', scene=False)
    Scanner(db, str(addon)).scan_all()
    db.set_favorite_author('Plugin')

    src = tmp_path / 'src'
    unimported = make_var(src, 'Other.Scene.1')
    make_zip(tmp_path / 'archives' / 'plugin_user.zip', [unimported])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))
    info = manager.scan()[0]

    assert info.favorite_author_names == []
    assert info.auto_status == REVIEW


def test_favorite_author_zip_can_only_be_deleted_by_manual_override(tmp_path):
    db, addon = build(tmp_path)
    make_var(addon, 'Fav.Scene.1')
    Scanner(db, str(addon)).scan_all()
    db.set_favorite_author('Fav')
    src = tmp_path / 'src'
    archive = make_zip(tmp_path / 'archives' / 'fav_manual.zip',
                       [make_var(src, 'Fav.Other.1')])
    manager = ArchiveManager(db, str(addon), str(tmp_path / 'archives'))

    info = manager.scan()[0]
    assert info.auto_status == KEEP
    assert info.status == KEEP

    db.set_archive_status(archive, DELETE)
    info = manager.scan()[0]
    assert info.status == DELETE
    assert info.manual_status == DELETE
