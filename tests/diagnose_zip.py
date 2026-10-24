"""诊断一个 .zip 压缩包：加密方式、真实压缩算法、密码是否可用、能否解压。

用法:
    python tests/diagnose_zip.py <zip路径> [密码 ...] [--extract]

不提供密码时，自动读取 config.json 里的 zip_password / zip_passwords。
--extract 会真正解压到临时目录并在完成后删除（用于验证完整性）。
"""
import argparse
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from core.zip_extractor import ZipExtractor, ZipError, _human_size  # noqa: E402


def config_passwords():
    path = os.path.join(REPO_ROOT, 'config.json')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    values = [data.get('zip_password', '')] + list(data.get('zip_passwords') or [])
    result = []
    for value in values:
        if isinstance(value, str) and value and value not in result:
            result.append(value)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('zip_path')
    parser.add_argument('passwords', nargs='*')
    parser.add_argument('--extract', action='store_true')
    args = parser.parse_args()

    extractor = ZipExtractor()
    print(f'压缩包: {args.zip_path}')
    print(f'大小  : {_human_size(os.path.getsize(args.zip_path))}')

    try:
        probe = extractor.probe(args.zip_path)
    except ZipError as exc:
        print(f'✗ 探测失败[{exc.code}]: {exc.message}')
        return 1

    methods = sorted({e.compression_name for e in probe.file_entries})
    print(f'条目  : {len(probe.entries)}（文件 {len(probe.file_entries)}）')
    print(f'加密  : {probe.encryption or "无"}')
    print(f'算法  : {", ".join(methods) or "-"}')
    print(f'解压后: {_human_size(probe.total_size)}')

    password = None
    if probe.encrypted:
        candidates = args.passwords or config_passwords()
        if not candidates:
            print('✗ 压缩包已加密，但没有可用密码（命令行和 config.json 都没有）')
            return 2
        print(f'尝试密码: {len(candidates)} 个')
        found = extractor.find_password(args.zip_path, candidates, probe)
        if not found:
            print('✗ 所有候选密码都不匹配 —— 需要向资源发布方确认新的解压密码')
            return 2
        password, _ = found
        print(f'✓ 密码可用: {password}')

    if not args.extract:
        print('（未加 --extract，仅做检查，不写入磁盘）')
        return 0

    last = [0.0]

    def progress(done, total, current):
        import time
        now = time.monotonic()
        if now - last[0] < 0.5 and done < total:
            return
        last[0] = now
        percent = int(done * 100 / total) if total else 0
        print(f'\r解压中 {percent:3d}%  {_human_size(done)} / {_human_size(total)}', end='', flush=True)

    temp_dir = ''
    try:
        temp_dir = extractor.extract_or_raise(args.zip_path, password, progress=progress, probe=probe)
        print(f'\r解压成功: {_human_size(probe.total_size)} -> {temp_dir}')
        vars_found = sum(1 for _, _, files in os.walk(temp_dir) for f in files if f.endswith('.var'))
        print(f'其中 .var 文件: {vars_found}')
        return 0
    except ZipError as exc:
        print(f'\n✗ 解压失败[{exc.code}]: {exc.message}')
        return 3
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
            print('临时目录已清理')


if __name__ == '__main__':
    sys.exit(main())
