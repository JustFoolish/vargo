import os
import shutil
import sys
import zipfile

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

pyzipper = pytest.importorskip('pyzipper')

from core.zip_extractor import ZipExtractor, ZipError  # noqa: E402


def write_aes_zip(path, entries: dict, password: str, compression=pyzipper.ZIP_DEFLATED):
    with pyzipper.AESZipFile(path, 'w', compression=compression,
                             encryption=pyzipper.WZ_AES) as zf:
        zf.setpassword(password.encode('gbk'))
        zf.setencryption(pyzipper.WZ_AES, nbits=256)
        for name, data in entries.items():
            zf.writestr(name, data)


def write_plain_zip(path, entries: dict):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


@pytest.fixture
def extractor():
    return ZipExtractor()


@pytest.fixture
def aes_zip(tmp_path):
    path = tmp_path / 'pack.zip'
    write_aes_zip(path, {
        'MyPack/依赖/foo.1.var': b'PK\x03\x04 first var content',
        'MyPack/MyPack.Scene.1.var': b'PK\x03\x04 scene content' * 100,
        'MyPack/更新说明.txt': '说明'.encode('utf-8'),
    }, 'Q群1064868284')
    return path


def test_probe_detects_aes_and_real_compression(extractor, aes_zip):
    probe = extractor.probe(str(aes_zip))
    assert probe.encryption == 'aes'
    assert probe.encrypted is True
    assert len(probe.file_entries) == 3
    for entry in probe.file_entries:
        # 中央目录里是 99（WinZip AES 占位符），真实方法是 DEFLATE
        assert entry.compress_type == zipfile.ZIP_DEFLATED
        assert entry.aes is True
    assert probe.total_size > 0


def test_extract_with_correct_password(extractor, aes_zip):
    out = extractor.extract_or_raise(str(aes_zip), 'Q群1064868284')
    try:
        names = sorted(os.listdir(out))
        assert 'MyPack' in names
        var_path = os.path.join(out, 'MyPack', '依赖', 'foo.1.var')
        assert os.path.exists(var_path)
        with open(var_path, 'rb') as f:
            assert f.read() == b'PK\x03\x04 first var content'
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_extract_with_wrong_password_reports_bad_password(extractor, aes_zip):
    with pytest.raises(ZipError) as info:
        extractor.extract_or_raise(str(aes_zip), '错的密码')
    assert info.value.code == 'bad_password'


def test_legacy_extract_api_returns_failure_message(extractor, aes_zip):
    ok, error, temp_dir = extractor.extract(str(aes_zip), '错的密码')
    assert ok is False
    assert '密码' in error
    assert temp_dir == ''


def test_find_password_tries_candidates_in_order(extractor, aes_zip):
    found = extractor.find_password(str(aes_zip), ['旧的密码', 'Q群1064868284'])
    assert found is not None
    assert found[0] == 'Q群1064868284'
    assert found[1] == 'Q群1064868284'.encode('gbk')


def test_find_password_returns_none_when_all_wrong(extractor, aes_zip):
    assert extractor.find_password(str(aes_zip), ['a', 'b']) is None


def test_missing_password_raises_need_password(extractor, aes_zip):
    with pytest.raises(ZipError) as info:
        extractor.extract_or_raise(str(aes_zip), None)
    assert info.value.code == 'need_password'


def test_plain_zip_needs_no_password(extractor, tmp_path):
    path = tmp_path / 'plain.zip'
    write_plain_zip(path, {'a/b.var': b'hello'})
    probe = extractor.probe(str(path))
    assert probe.encryption is None
    out = extractor.extract_or_raise(str(path))
    try:
        with open(os.path.join(out, 'a', 'b.var'), 'rb') as f:
            assert f.read() == b'hello'
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_legacy_gbk_filename_is_decoded():
    from core.zip_extractor import _decode_entry_name
    # "╥└└╡" 是 "依赖" 的 GBK 字节被按 cp437 解码后的样子（7-Zip 的典型产物）
    info = zipfile.ZipInfo('╥└└╡/a.var')
    info.flag_bits = 0  # 未声明 UTF-8
    assert _decode_entry_name(info) == '依赖/a.var'


def test_path_traversal_is_rejected(extractor, tmp_path):
    path = tmp_path / 'evil.zip'
    write_plain_zip(path, {'../evil.txt': b'x'})
    with pytest.raises(ZipError) as info:
        extractor.extract_or_raise(str(path))
    assert info.value.code == 'unsafe_name'


def test_progress_callback_receives_total(extractor, aes_zip):
    seen = []

    def on_progress(done, total, current):
        seen.append((done, total))

    out = extractor.extract_or_raise(str(aes_zip), 'Q群1064868284', progress=on_progress)
    try:
        assert seen
        assert seen[-1][0] == seen[-1][1] == extractor.probe(str(aes_zip)).total_size
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_corrupt_zip_reports_corrupt(extractor, tmp_path):
    path = tmp_path / 'bad.zip'
    path.write_bytes(b'not a zip at all')
    with pytest.raises(ZipError) as info:
        extractor.probe(str(path))
    assert info.value.code == 'corrupt'


# ----------------------------------------------------------------------
# GUI 解压流程（用假的 Tk 对象，不打开窗口）
# ----------------------------------------------------------------------
class _FakeRoot:
    def after(self, delay, callback, *args):
        callback(*args)


class _FakeLabel:
    def config(self, **kwargs):
        pass


def _make_fake_app(config: dict, config_path: str):
    from gui.app import VargoApp

    app = VargoApp.__new__(VargoApp)
    app.root = _FakeRoot()
    app.status_label = _FakeLabel()
    app.config = config
    app.config_path = config_path
    app.saved = {}
    app.prompted = []
    app._show_extract_progress = lambda *a, **k: None
    app._reset_drop_zone = lambda *a, **k: None
    app._on_zip_progress = lambda *a, **k: None
    app._on_zip_extracted = lambda zip_path, temp_dir: app.saved.update(
        {'ok': True, 'temp_dir': temp_dir})
    app._on_zip_failed = lambda msg: app.saved.update({'ok': False, 'error': msg})
    app._prompt_zip_password = lambda zip_path, probe, message: app.prompted.append(message)
    return app


def test_worker_uses_second_configured_password(aes_zip, tmp_path):
    app = _make_fake_app(
        {'zip_password': '旧的密码', 'zip_passwords': ['旧的密码', 'Q群1064868284']},
        str(tmp_path / 'config.json'))
    app._zip_worker(str(aes_zip), None, None)

    assert app.saved.get('ok') is True
    assert app.prompted == []
    out = app.saved['temp_dir']
    try:
        assert os.path.exists(os.path.join(out, 'MyPack', '依赖', 'foo.1.var'))
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_worker_prompts_when_all_passwords_wrong(aes_zip, tmp_path):
    app = _make_fake_app({'zip_password': '错的', 'zip_passwords': ['也错']},
                         str(tmp_path / 'config.json'))
    app._zip_worker(str(aes_zip), None, None)
    assert app.prompted and '请输入新的解压密码' in app.prompted[0]
    assert not app.saved


def test_worker_prompts_again_for_wrong_typed_password(aes_zip, tmp_path):
    app = _make_fake_app({'zip_password': '', 'zip_passwords': []},
                         str(tmp_path / 'config.json'))
    app._zip_worker(str(aes_zip), '错的密码', None)
    assert app.prompted and '不正确' in app.prompted[0]


def test_worker_reports_corrupt_file(tmp_path):
    bad = tmp_path / 'bad.zip'
    bad.write_bytes(b'broken')
    app = _make_fake_app({}, str(tmp_path / 'config.json'))
    app._zip_worker(str(bad), None, None)
    assert app.saved.get('ok') is False
    assert 'ZIP' in app.saved.get('error', '')


def test_password_candidates_dedupe_and_order(tmp_path):
    app = _make_fake_app(
        {'zip_password': 'A', 'zip_passwords': ['B', 'A', '', 'C']},
        str(tmp_path / 'config.json'))
    assert app._zip_password_candidates() == ['A', 'B', 'C']

