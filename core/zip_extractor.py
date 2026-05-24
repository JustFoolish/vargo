import os
import shutil
import tempfile
import zipfile
import logging
from typing import Optional, Tuple

# 配置日志
logging.basicConfig(
    level=logging.DEBUG,
    format='[ZIP] %(asctime)s - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)


class ZipExtractor:
    def __init__(self, default_password: str = ''):
        self.default_password = default_password

    def extract(self, zip_path: str, password: Optional[str] = None) -> Tuple[bool, str, str]:
        logger.info(f"开始解压: {zip_path}")
        logger.debug(f"密码: {'已设置' if password else '无'}")

        if not os.path.exists(zip_path):
            logger.error(f"文件不存在: {zip_path}")
            return False, "压缩包不存在", ""

        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        temp_base = os.path.join(base_dir, 'temp_import')
        os.makedirs(temp_base, exist_ok=True)

        # 创建唯一的临时目录
        import time
        unique_id = f"{int(time.time() * 1000)}"
        temp_dir = os.path.join(temp_base, f"extract_{unique_id}")
        os.makedirs(temp_dir, exist_ok=True)
        logger.debug(f"临时目录: {temp_dir}")

        pwd = password if password else self.default_password

        extracted_files = []
        extraction_success = False

        # ===== 检查ZIP文件信息 =====
        logger.debug("检查ZIP文件...")
        try:
            with zipfile.ZipFile(zip_path, 'r') as zf:
                for info in zf.infolist():
                    compress_type_name = {0: 'STORED', 8: 'DEFLATE', 9: 'DEFLATE64', 12: 'BZIP2', 14: 'LZMA', 93: 'ZSTD', 99: 'LZMA'}
                    ct_name = compress_type_name.get(info.compress_type, str(info.compress_type))
                    logger.debug(f"  文件: {info.filename}, 压缩方法: {ct_name}({info.compress_type}), 加密: {info.flag_bits & 0x1}")
        except Exception as e:
            logger.debug(f"  检查文件失败: {e}")

        # ===== 方法1: pyzipper (支持LZMA加密) =====
        if not extraction_success and pwd:
            logger.debug("尝试方法1: pyzipper (支持LZMA)")
            try:
                import pyzipper
            except ImportError:
                logger.warning("pyzipper 未安装")
            else:
                # 支持LZMA的密码编码列表（中文密码通常用GBK）
                pwd_encodings = ['gbk', 'gb2312', 'utf-8']
                for encoding in pwd_encodings:
                    if extraction_success:
                        break
                    try:
                        encoded_pwd = pwd.encode(encoding)
                    except Exception as e:
                        logger.debug(f"  密码无法用 {encoding} 编码: {e}")
                        continue

                    logger.debug(f"  使用编码 {encoding} 尝试密码")

                    try:
                        with pyzipper.AESZipFile(zip_path) as zf:
                            zf.setpassword(encoded_pwd)
                            # 测试读取
                            test_count = 0
                            first_error = None
                            for info in zf.infolist():
                                if info.is_dir() or info.filename.endswith('/'):
                                    continue
                                try:
                                    data = zf.read(info)
                                    test_count += 1
                                    if test_count >= 3:  # 测试3个文件就认为密码正确
                                        break
                                except Exception as e:
                                    first_error = str(e)
                                    break

                            if test_count >= 1:
                                # 密码有效，解压全部
                                extraction_success = True
                                with pyzipper.AESZipFile(zip_path) as zf:
                                    zf.setpassword(encoded_pwd)
                                    for info in zf.infolist():
                                        if info.is_dir() or info.filename.endswith('/'):
                                            continue
                                        try:
                                            data = zf.read(info)
                                            dest_path = os.path.join(temp_dir, info.filename)
                                            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                                            with open(dest_path, 'wb') as out_f:
                                                out_f.write(data)
                                            extracted_files.append(info.filename)
                                        except Exception as e:
                                            logger.warning(f"    解压失败 [{info.filename}]: {e}")
                                logger.info(f"方法1成功({encoding}): 解压了 {len(extracted_files)} 个文件")
                            else:
                                logger.debug(f"    密码验证失败: {first_error}")
                    except Exception as e:
                        logger.debug(f"  编码 {encoding} 失败: {e}")
                        continue

        # ===== 方法2: 标准库 zipfile (仅处理非LZMA的加密ZIP) =====
        if not extraction_success:
            logger.debug("尝试方法2: 标准库 zipfile")
            pwd_encodings = ['utf-8', 'gbk', 'gb2312']
            for encoding in pwd_encodings:
                if extraction_success:
                    break
                if not pwd:
                    break
                try:
                    encoded_pwd = pwd.encode(encoding)
                except Exception:
                    continue

                logger.debug(f"  使用编码 {encoding} 尝试密码")

                try:
                    with zipfile.ZipFile(zip_path, 'r') as zf:
                        for info in zf.infolist():
                            if info.is_dir() or info.filename.endswith('/'):
                                continue

                            # 跳过LZMA压缩的文件
                            if info.compress_type == 99:
                                logger.debug(f"    跳过LZMA文件: {info.filename}")
                                continue

                            try:
                                data = zf.read(info.filename, encoded_pwd)
                                dest_path = os.path.join(temp_dir, info.filename)
                                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                                with open(dest_path, 'wb') as out_f:
                                    out_f.write(data)
                                extracted_files.append(info.filename)
                                logger.debug(f"    解压成功: {info.filename}")
                            except Exception as e:
                                logger.debug(f"    解压失败 [{info.filename}]: {e}")
                                raise Exception(f"密码错误({encoding})")

                        if extracted_files:
                            extraction_success = True
                            logger.info(f"方法2成功({encoding}): 解压了 {len(extracted_files)} 个文件")
                except Exception as e:
                    logger.debug(f"  编码 {encoding} 失败: {e}")
                    extracted_files = []
                    continue

        # ===== 方法3: 尝试无密码 =====
        if not extraction_success:
            logger.debug("尝试方法3: 无密码")
            try:
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    for info in zf.infolist():
                        if info.is_dir() or info.filename.endswith('/'):
                            continue
                        # 跳过LZMA
                        if info.compress_type == 99:
                            continue
                        try:
                            data = zf.read(info.filename)
                            dest_path = os.path.join(temp_dir, info.filename)
                            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                            with open(dest_path, 'wb') as out_f:
                                out_f.write(data)
                            extracted_files.append(info.filename)
                            logger.debug(f"    解压成功: {info.filename}")
                        except Exception as e:
                            logger.debug(f"    解压失败 [{info.filename}]: {e}")
                            continue

                    if extracted_files:
                        extraction_success = True
                        logger.info(f"方法3成功(无密码): 解压了 {len(extracted_files)} 个文件")
            except Exception as e:
                logger.debug(f"方法3失败: {e}")

        logger.info(f"最终结果: 成功 {extraction_success}, 文件数 {len(extracted_files)}")

        # 检查结果
        all_files = []
        for root, dirs, files in os.walk(temp_dir):
            for f in files:
                all_files.append(os.path.join(root, f))

        logger.debug(f"临时目录有 {len(all_files)} 个文件")

        if len(all_files) > 0:
            return True, "", temp_dir
        else:
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)
            return False, "无法解压任何文件（该ZIP使用LZMA压缩，Python标准库不支持。请使用7-Zip手动解压。）", ""

    def cleanup(self, temp_dir: str):
        if temp_dir and os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir)
            except:
                pass

    @staticmethod
    def cleanup_all():
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        temp_base = os.path.join(base_dir, 'temp_import')
        if os.path.exists(temp_base):
            try:
                shutil.rmtree(temp_base)
            except:
                pass
