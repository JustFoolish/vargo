"""ZIP 解压模块。

VaM 资源站的压缩包通常由 7-Zip 生成：AES-256 加密 + Deflate 压缩，
中央目录里压缩方法写的是 99（WinZip AES 占位符），真实压缩方法在
0x9901 扩展字段里。密码还会随分享批次变化，所以这里做了：

  * 准确识别加密方式（AES / 传统 ZipCrypto / 无加密）与真实压缩方法
  * 用最小文件快速校验密码（避免解压到一半才发现密码错误）
  * 支持一次尝试多个候选密码（密码轮换后老压缩包仍可用）
  * 流式解压 + 进度回调，不会把整个 var 读进内存
  * 带错误码的异常，失败时能给出准确原因（密码错误 / 不是 ZIP / 空间不足）

对外保留旧的 ``extract() -> (ok, error, temp_dir)`` 接口。
"""
import logging
import os
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

try:
    import pyzipper
    HAS_PYZIPPER = True
except ImportError:  # pragma: no cover - 依赖缺失时给出明确提示
    pyzipper = None
    HAS_PYZIPPER = False


# ZIP 压缩方法
ZIP_STORED = 0
ZIP_DEFLATED = 8
ZIP_BZIP2 = 12
ZIP_LZMA = 14
WZ_AES_COMPRESS_TYPE = 99
EXTRA_WZ_AES = 0x9901

COMPRESSION_NAMES = {
    ZIP_STORED: 'STORED',
    ZIP_DEFLATED: 'DEFLATE',
    9: 'DEFLATE64',
    ZIP_BZIP2: 'BZIP2',
    ZIP_LZMA: 'LZMA',
    93: 'ZSTD',
}

# 中文 Windows 上创建的压缩包密码多为 GBK 字节；7-Zip 命令行有时用 UTF-8
PASSWORD_ENCODINGS = ('gbk', 'gb18030', 'utf-8', 'utf-16-le')

CHUNK_SIZE = 1024 * 1024  # 1 MiB

_WINDOWS_INVALID_CHARS = set('<>:"|?*')


class ZipError(Exception):
    """带错误码的解压异常，方便 GUI 区分处理。"""

    #: not_found / corrupt / empty / need_password / bad_password /
    #: unsupported / unsafe_name / disk_full / io
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ZipEntry:
    index: int
    raw_name: str          # 压缩包里的原始文件名（按 cp437 解码后的形态）
    name: str              # 还原编码后的显示名（中文目录 / 文件名）
    size: int
    compress_size: int
    compress_type: int     # 真实压缩方法
    encrypted: bool
    aes: bool
    is_dir: bool
    info: object = field(repr=False, default=None)

    @property
    def compression_name(self) -> str:
        return COMPRESSION_NAMES.get(self.compress_type, str(self.compress_type))


@dataclass
class ZipProbe:
    path: str
    archive_size: int
    entries: List[ZipEntry] = field(default_factory=list)
    encryption: Optional[str] = None       # 'aes' / 'zipcrypto' / None
    total_size: int = 0
    archive_comment: bytes = b''

    @property
    def encrypted(self) -> bool:
        return self.encryption is not None

    @property
    def file_entries(self) -> List[ZipEntry]:
        return [e for e in self.entries if not e.is_dir]


def _parse_aes_extra(extra: bytes):
    """解析 0x9901 扩展字段 -> (version, vendor, strength, compression_method)。"""
    i = 0
    while i + 4 <= len(extra):
        header_id, size = int.from_bytes(extra[i:i + 2], 'little'), int.from_bytes(extra[i + 2:i + 4], 'little')
        data = extra[i + 4:i + 4 + size]
        if header_id == EXTRA_WZ_AES and len(data) >= 7:
            version = int.from_bytes(data[0:2], 'little')
            vendor = data[2:4]
            strength = data[4]
            method = int.from_bytes(data[5:7], 'little')
            return version, vendor, strength, method
        i += 4 + size
    return None


def _decode_entry_name(info) -> str:
    """还原压缩包内文件名。

    7-Zip 在中文 Windows 上用 GBK 写文件名且不设置 UTF-8 标志位，
    zipfile/pyzipper 会按 cp437 解码，于是出现 "╥└└╡"（依赖）这样的乱码。
    """
    name = info.filename
    if info.flag_bits & 0x800:  # 已声明 UTF-8
        return name
    try:
        raw = name.encode('cp437')
    except UnicodeEncodeError:
        return name
    for encoding in ('gbk', 'utf-8'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return name


def _safe_parts(name: str) -> List[str]:
    """把压缩包内路径拆成安全的相对路径片段，拒绝路径穿越。"""
    normalized = name.replace('\\', '/')
    if normalized.startswith('/') or (len(normalized) > 1 and normalized[1] == ':'):
        raise ZipError('unsafe_name', f'压缩包内存在非法绝对路径: {name}')
    parts = []
    for part in normalized.split('/'):
        if part in ('', '.'):
            continue
        if part == '..':
            raise ZipError('unsafe_name', f'压缩包内存在路径穿越: {name}')
        cleaned = ''.join('_' if (c in _WINDOWS_INVALID_CHARS or ord(c) < 32) else c for c in part)
        cleaned = cleaned.rstrip(' .')
        if cleaned:
            parts.append(cleaned)
    return parts


def _encode_passwords(password: str) -> List[bytes]:
    """把密码字符串编码成候选字节串（去重、保持顺序）。"""
    result = []
    for encoding in PASSWORD_ENCODINGS:
        try:
            encoded = password.encode(encoding)
        except (UnicodeEncodeError, LookupError):
            continue
        if encoded not in result:
            result.append(encoded)
    return result


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024:
            return f'{value:.2f} {unit}'
        value /= 1024
    return f'{value:.2f} TB'


class ZipExtractor:
    def __init__(self, default_password: str = ''):
        self.default_password = default_password
        self._temp_base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'temp_import'
        )

    # ------------------------------------------------------------------
    # 探测
    # ------------------------------------------------------------------
    def probe(self, zip_path: str) -> ZipProbe:
        if not os.path.exists(zip_path):
            raise ZipError('not_found', f'压缩包不存在: {zip_path}')

        archive_size = os.path.getsize(zip_path)
        try:
            with zipfile.ZipFile(zip_path, 'r') as zf:
                infos = zf.infolist()
                comment = zf.comment or b''
        except zipfile.BadZipFile as exc:
            raise ZipError('corrupt', f'不是有效的 ZIP 压缩包或文件已损坏: {exc}') from exc
        except OSError as exc:
            raise ZipError('io', f'无法读取压缩包: {exc}') from exc

        entries: List[ZipEntry] = []
        total_size = 0
        has_aes = False
        has_zipcrypto = False

        for index, info in enumerate(infos):
            aes_info = _parse_aes_extra(info.extra)
            aes = aes_info is not None
            encrypted = bool(info.flag_bits & 0x1)
            method = aes_info[3] if aes else info.compress_type
            entry = ZipEntry(
                index=index,
                raw_name=info.filename,
                name=_decode_entry_name(info),
                size=info.file_size,
                compress_size=info.compress_size,
                compress_type=method,
                encrypted=encrypted,
                aes=aes,
                is_dir=info.is_dir() or info.filename.endswith('/'),
                info=info,
            )
            entries.append(entry)
            if not entry.is_dir:
                total_size += entry.size
            if encrypted and aes:
                has_aes = True
            elif encrypted:
                has_zipcrypto = True

        if not entries:
            raise ZipError('empty', '压缩包是空的')

        encryption = 'aes' if has_aes else ('zipcrypto' if has_zipcrypto else None)
        probe = ZipProbe(
            path=zip_path,
            archive_size=archive_size,
            entries=entries,
            encryption=encryption,
            total_size=total_size,
            archive_comment=comment,
        )

        methods = sorted({e.compression_name for e in entries if not e.is_dir})
        logger.debug(
            '探测 %s: %d 项, 加密=%s, 压缩=%s, 解压后大小=%s',
            os.path.basename(zip_path), len(entries), encryption or '无',
            '/'.join(methods) or '-', _human_size(total_size),
        )
        return probe

    # ------------------------------------------------------------------
    # 密码
    # ------------------------------------------------------------------
    def verify_password(self, zip_path: str, password: Union[str, bytes],
                        probe: Optional[ZipProbe] = None) -> bool:
        """快速校验密码：只读最小的加密文件。"""
        probe = probe or self.probe(zip_path)
        if not probe.encrypted:
            return True
        if not HAS_PYZIPPER:
            raise ZipError('unsupported', '压缩包已加密，但缺少 pyzipper 依赖（pip install pyzipper）')

        encoded_list = [password] if isinstance(password, bytes) else _encode_passwords(password)
        candidates = [e for e in probe.file_entries if e.encrypted and e.size > 0]
        if not candidates:
            candidates = [e for e in probe.file_entries if e.encrypted]
        if not candidates:
            return True
        target = min(candidates, key=lambda e: e.size)

        for encoded in encoded_list:
            try:
                with pyzipper.AESZipFile(zip_path) as zf:
                    zf.setpassword(encoded)
                    with zf.open(zf.getinfo(target.raw_name) if target.raw_name in zf.NameToInfo
                                 else zf.filelist[target.index]) as src:
                        while src.read(CHUNK_SIZE):
                            pass
                return True
            except RuntimeError:
                continue          # AES 校验位不匹配（密码错误）
            except zipfile.BadZipFile:
                continue          # ZipCrypto：CRC 校验失败
            except Exception as exc:  # noqa: BLE001 - 其他异常说明不是密码问题
                raise ZipError('io', f'校验密码时出错: {exc}') from exc
        return False

    def resolve_password(self, zip_path: str, password: str,
                         probe: Optional[ZipProbe] = None) -> Optional[bytes]:
        """返回密码可用的字节串；密码错误返回 None。"""
        probe = probe or self.probe(zip_path)
        if not probe.encrypted:
            return b''
        for encoded in _encode_passwords(password):
            if self.verify_password(zip_path, encoded, probe):
                return encoded
        return None

    def find_password(self, zip_path: str, candidates: List[str],
                      probe: Optional[ZipProbe] = None) -> Optional[Tuple[str, bytes]]:
        """在候选密码中找出可用的一个，返回 (原文密码, 编码后字节)。"""
        probe = probe or self.probe(zip_path)
        if not probe.encrypted:
            return ('', b'')
        for candidate in candidates:
            if not candidate:
                continue
            encoded = self.resolve_password(zip_path, candidate, probe)
            if encoded is not None:
                logger.info('密码匹配成功: %s', candidate)
                return candidate, encoded
        return None

    # ------------------------------------------------------------------
    # 解压
    # ------------------------------------------------------------------
    def extract(self, zip_path: str, password: Optional[str] = None,
                progress: Optional[Callable[[int, int, str], None]] = None
                ) -> Tuple[bool, str, str]:
        """兼容旧接口：返回 (成功, 错误信息, 临时目录)。"""
        try:
            temp_dir = self.extract_or_raise(zip_path, password, progress=progress)
            return True, '', temp_dir
        except ZipError as exc:
            logger.error('解压失败[%s]: %s', exc.code, exc.message)
            return False, exc.message, ''

    def extract_or_raise(self, zip_path: str, password: Union[str, bytes, None] = None,
                         progress: Optional[Callable[[int, int, str], None]] = None,
                         probe: Optional[ZipProbe] = None,
                         password_bytes: Optional[bytes] = None) -> str:
        probe = probe or self.probe(zip_path)

        pwd = password_bytes
        if pwd is None:
            pwd = self._default_password_bytes(zip_path, password, probe)

        if probe.encrypted and not HAS_PYZIPPER:
            raise ZipError('unsupported', '压缩包已加密，但缺少 pyzipper 依赖（pip install pyzipper）')

        if probe.encrypted and not pwd:
            kind = 'AES-256' if probe.encryption == 'aes' else 'ZIP 传统加密'
            raise ZipError('need_password', f'该压缩包已加密（{kind}），需要解压密码')

        self._check_space(probe)

        os.makedirs(self._temp_base, exist_ok=True)
        temp_dir = tempfile.mkdtemp(prefix=f'extract_{int(time.time() * 1000)}_', dir=self._temp_base)
        done = 0
        current = ''
        last_report = 0.0
        total = probe.total_size or 1

        try:
            zf_cls = pyzipper.AESZipFile if HAS_PYZIPPER else zipfile.ZipFile
            with zf_cls(zip_path) as zf:
                if pwd and hasattr(zf, 'setpassword'):
                    zf.setpassword(pwd)
                for entry in probe.file_entries:
                    current = entry.name
                    parts = _safe_parts(entry.name)
                    if not parts:
                        continue
                    dest_path = os.path.join(temp_dir, *parts)
                    os.makedirs(os.path.dirname(dest_path) or temp_dir, exist_ok=True)
                    info = zf.getinfo(entry.raw_name) if entry.raw_name in zf.NameToInfo \
                        else zf.filelist[entry.index]
                    try:
                        with zf.open(info) as src, open(dest_path, 'wb') as dst:
                            while True:
                                chunk = src.read(CHUNK_SIZE)
                                if not chunk:
                                    break
                                dst.write(chunk)
                                done += len(chunk)
                                if progress and time.monotonic() - last_report >= 0.15:
                                    last_report = time.monotonic()
                                    progress(done, total, current)
                    except RuntimeError as exc:
                        if 'password' in str(exc).lower():
                            raise ZipError('bad_password', '解压密码错误') from exc
                        raise
                    except zipfile.BadZipFile as exc:
                        # AES 的 HMAC / ZipCrypto 的 CRC 校验失败：几乎都是密码不对
                        raise ZipError('bad_password', f'解压密码错误或文件损坏: {exc}') from exc
                    if progress:
                        progress(done, total, current)

            logger.info('解压完成: %s -> %s (%s)', os.path.basename(zip_path),
                        temp_dir, _human_size(done))
            return temp_dir
        except ZipError:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
        except OSError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            if getattr(exc, 'errno', None) in (28, 112):
                raise ZipError('disk_full', f'磁盘空间不足: {exc}') from exc
            raise ZipError('io', f'解压过程中出错: {exc}') from exc
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise ZipError('io', f'解压过程中出错: {exc}') from exc

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def _default_password_bytes(self, zip_path: str, password, probe: ZipProbe) -> bytes:
        if isinstance(password, bytes):
            return password
        pwd_text = password if password is not None else self.default_password
        if not probe.encrypted or not pwd_text:
            return b''
        resolved = self.resolve_password(zip_path, pwd_text, probe)
        if resolved is None:
            raise ZipError('bad_password', '解压密码错误')
        return resolved

    def _check_space(self, probe: ZipProbe):
        try:
            free = shutil.disk_usage(self._temp_base if os.path.isdir(self._temp_base)
                                     else os.path.dirname(self._temp_base)).free
        except OSError:
            return
        needed = int(probe.total_size * 1.02)
        if free < needed:
            raise ZipError(
                'disk_full',
                f'磁盘空间不足：解压需要约 {_human_size(needed)}，当前剩余 {_human_size(free)}',
            )

    def cleanup(self, temp_dir: str):
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)

    @staticmethod
    def cleanup_all():
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'temp_import')
        if os.path.exists(base):
            shutil.rmtree(base, ignore_errors=True)
