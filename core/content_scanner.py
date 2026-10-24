"""内容级依赖扫描。

meta.json 的 dependencies 并不是 VaM 需要的全部内容：场景/预设 JSON 里还会
用 UID（``Creator.Package.3:/Custom/...``）直接引用其他包，这些引用不一定
出现在 meta 里。删除时只看 meta 依赖，就可能删掉场景实际还在用的包。

这里扫描每个 var 内的 JSON/预设文件，把 UID 引用抽出来存进
``content_refs`` 表，供删除安全评估使用。扫描是增量缓存的（按文件大小和
修改时间判断），第一次全量扫描约 1-3 分钟，之后启动只需要校验缓存。
"""
import logging
import os
import re
import zipfile
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 引号内的 "Creator.Package.4:/..." 或 "Creator.Package.latest:/..."
UID_PATTERN = re.compile(rb'"([^"\r\n]{2,200}?\.(?:latest|\d+)):/')

# VaM 里可能包含 UID 引用的文本文件
SCAN_EXTENSIONS = ('.json', '.vap', '.vaj', '.vam')

CHUNK_SIZE = 4 * 1024 * 1024
TAIL_SIZE = 320  # 处理跨块匹配


class ContentScanner:
    def __init__(self, database, addon_packages_dir: str):
        self.database = database
        self.addon_packages_dir = addon_packages_dir

    # ------------------------------------------------------------------
    # 待扫描列表
    # ------------------------------------------------------------------
    def pending_vars(self) -> List:
        """返回需要（重新）扫描的 VarInfo 列表。"""
        states = self.database.get_content_scan_states()
        pending = []
        for var in self.database.get_all_vars():
            path = var.file_path
            if not path or not os.path.exists(path):
                continue
            try:
                size = os.path.getsize(path)
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            state = states.get(var.name)
            if state and state[0] == size and abs(state[1] - mtime) < 2:
                continue
            pending.append(var)
        return pending

    def coverage(self) -> Tuple[int, int]:
        """(已扫描, 总 var 数)。"""
        states = self.database.get_content_scan_states()
        total = 0
        scanned = 0
        for var in self.database.get_all_vars():
            if not (var.file_path and os.path.exists(var.file_path)):
                continue
            total += 1
            state = states.get(var.name)
            if state:
                try:
                    if state[0] == os.path.getsize(var.file_path):
                        scanned += 1
                except OSError:
                    pass
        return scanned, total

    # ------------------------------------------------------------------
    # 扫描
    # ------------------------------------------------------------------
    def scan_pending(self, progress: Optional[Callable[[int, int], None]] = None,
                     should_cancel: Optional[Callable[[], bool]] = None) -> Dict[str, int]:
        pending = self.pending_vars()
        total = len(pending)
        stats = {'pending': total, 'scanned': 0, 'refs': 0, 'errors': 0, 'cancelled': 0}
        if not total:
            return stats

        for index, var in enumerate(pending, 1):
            if should_cancel and should_cancel():
                stats['cancelled'] = 1
                break
            try:
                stats['refs'] += self.scan_var(var.name, var.file_path)
                stats['scanned'] += 1
            except Exception as exc:  # noqa: BLE001 - 单个坏包不影响整体
                stats['errors'] += 1
                logger.warning('内容扫描失败 %s: %s', var.name, exc)
            if progress:
                progress(index, total)
        return stats

    def scan_var(self, var_name: str, path: str) -> int:
        """扫描单个 var，写入 content_refs 并记录扫描状态。"""
        refs = set()
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                lower = info.filename.lower()
                if lower == 'meta.json' or not lower.endswith(SCAN_EXTENSIONS):
                    continue
                source = info.filename
                self._scan_entry(zf, info, var_name, source, refs)

        size = os.path.getsize(path)
        mtime = os.path.getmtime(path)
        self.database.replace_content_refs(var_name, sorted(refs))
        self.database.mark_content_scanned(var_name, size, mtime)
        return len(refs)

    def _scan_entry(self, zf: zipfile.ZipFile, info, var_name: str, source: str, refs: set):
        keep = b''
        with zf.open(info) as handle:
            while True:
                chunk = handle.read(CHUNK_SIZE)
                if not chunk:
                    break
                data = keep + chunk
                for match in UID_PATTERN.finditer(data):
                    try:
                        ref = match.group(1).decode('utf-8')
                    except UnicodeDecodeError:
                        continue
                    ref = ref.strip()
                    if not ref or ref.lower() == var_name.lower():
                        continue
                    refs.add((ref, source))
                keep = data[-TAIL_SIZE:]
