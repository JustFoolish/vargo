import logging
import os
from datetime import datetime
from typing import List, Tuple, Optional, Dict, Any
import zipfile

from core.database import Database
from core.var_parser import VarParser, VarParseError
from models import VarInfo, DependencyEdge

logger = logging.getLogger(__name__)


class Scanner:
    def __init__(self, database: Database, addon_packages_dir: str):
        self.database = database
        self.addon_packages_dir = addon_packages_dir
        self.thumbnail_dir = os.path.join(addon_packages_dir, '.var_thumbnails')
    
    def scan_all(self, progress_callback: Optional[callable] = None) -> Tuple[int, int, List[str]]:
        var_files = self._list_var_files()
        
        if not var_files:
            return 0, 0, []
        
        success_count = 0
        error_files = []
        
        for i, var_path in enumerate(var_files):
            try:
                var_info = VarParser.parse_var(var_path)
                var_info.file_path = var_path
                var_info.installed_at = self._get_file_mtime(var_path)
                var_info.file_size = self._get_file_size(var_path)
                var_info.modified_at = self._get_file_mtime(var_path)

                self.database.add_var(var_info)

                # 无条件写入所有依赖边（依赖关系即使目标不存在也应记录）
                for dep_name in var_info.dependencies:
                    self.database.add_dependency(var_info.name, dep_name)
                
                success_count += 1
                
            except VarParseError as e:
                error_files.append(f"{os.path.basename(var_path)}: {e}")
            
            if progress_callback:
                progress = int((i + 1) / len(var_files) * 100)
                progress_callback(progress, i + 1, len(var_files))
        
        return success_count, len(var_files), error_files
    
    def reconcile(self) -> Tuple[List[str], List[str], List[str]]:
        """把数据库与磁盘对齐：
        - 删除文件已不存在的"幽灵记录"
        - 解析磁盘上还没入库的 .var 文件
        返回 (removed, added, errors)。
        """
        removed: List[str] = []
        added: List[str] = []
        errors: List[str] = []

        for var in self.database.get_all_vars():
            if var.file_path and os.path.exists(var.file_path):
                continue
            self.database.remove_var(var.name)
            self.database.remove_dependencies_for(var.name)
            removed.append(var.name)

        if not os.path.isdir(self.addon_packages_dir):
            return removed, added, errors

        renamed = self._normalize_var_names()
        if renamed:
            logger.info('规范化包名: %d 个 var 改为按文件名命名（VaM 规则）', len(renamed))
        backfilled = self._backfill_scene_info()
        if backfilled:
            logger.info('补充场景分类: %d 个场景', backfilled)

        existing_names = {name.lower() for name in self.database.get_all_var_names()}
        for filename in os.listdir(self.addon_packages_dir):
            if not filename.lower().endswith('.var'):
                continue
            path = os.path.join(self.addon_packages_dir, filename)
            if not os.path.isfile(path):
                continue
            if filename[:-4].lower() in existing_names:
                continue
            try:
                var_info = VarParser.parse_var(path)
            except VarParseError as exc:
                errors.append(f'{filename}: {exc}')
                continue
            if var_info.name.lower() in existing_names:
                # 文件名与 meta 里的包名可能不同（如 14mhz.Plugin-XXX.3.var），
                # 解析出的名字已在库中就不再重复处理
                continue
            var_info.file_path = path
            var_info.installed_at = self._get_file_mtime(path)
            var_info.file_size = self._get_file_size(path)
            var_info.modified_at = self._get_file_mtime(path)
            self.database.add_var(var_info)
            for dep_name in var_info.dependencies:
                self.database.add_dependency(var_info.name, dep_name)
            existing_names.add(var_info.name.lower())
            added.append(var_info.name)

        removed_thumbs = self._cleanup_orphan_thumbnails()
        pruned_edges = self.database.prune_orphan_rows()
        if removed_thumbs or pruned_edges:
            logger.info('清理残留: 孤儿缩略图 %d 个, 失效依赖边 %d 条',
                        removed_thumbs, pruned_edges)

        return removed, added, errors

    def _normalize_var_names(self) -> List[Tuple[str, str]]:
        """把旧数据里按 meta.json 命名的记录改成文件名命名。

        VaM 的包 UID 来自文件名（缓存、依赖声明都是文件名风格），
        meta.json 只用于展示。历史 DB 里两者不一致的记录会导致依赖匹配失败。
        """
        renamed: List[Tuple[str, str]] = []
        existing = {var.name: var for var in self.database.get_all_vars()}
        for name, var in list(existing.items()):
            path = var.file_path
            if not (path and os.path.exists(path)):
                continue
            filename = os.path.basename(path)
            stem = filename[:-4] if filename.lower().endswith('.var') else filename
            if stem == name:
                continue
            if stem in existing:
                # 已经存在文件名命名的记录（同一文件两条记录），删掉旧记录
                self.database.remove_var(name)
                self.database.remove_dependencies_for(name)
                existing.pop(name, None)
                renamed.append((name, stem))
                continue
            if not self.database.rename_var(name, stem):
                continue
            existing[stem] = existing.pop(name)
            renamed.append((name, stem))
            old_thumb = os.path.join(self.thumbnail_dir, name + '.thumb.jpg')
            new_thumb = os.path.join(self.thumbnail_dir, stem + '.thumb.jpg')
            if os.path.exists(old_thumb) and not os.path.exists(new_thumb):
                try:
                    os.replace(old_thumb, new_thumb)
                except OSError:
                    pass
        return renamed

    def _backfill_scene_info(self) -> int:
        """给旧数据库里的场景补充可游玩度分类（只处理还没有分类的）。"""
        count = 0
        for var in self.database.get_all_vars():
            if var.var_type.value != 'scene' or var.scene_kind:
                continue
            if not (var.file_path and os.path.exists(var.file_path)):
                continue
            try:
                info = VarParser.parse_var(var.file_path)
            except Exception:
                continue
            if info.var_type != var.var_type:
                self.database.update_var_type(var.name, info.var_type.value)
            if info.var_type.value != 'scene':
                continue
            self.database.update_scene_info(
                var.name, info.scene_kind, info.scene_persons, info.scene_assets,
                info.scene_atoms, info.scene_bytes)
            count += 1
        return count

    def _cleanup_orphan_thumbnails(self) -> int:
        """删除没有对应 var 的缩略图（幽灵记录 / 已删除 var 留下的）。"""
        if not os.path.isdir(self.thumbnail_dir):
            return 0
        valid = {name.lower() for name in self.database.get_all_var_names()}
        removed = 0
        for filename in os.listdir(self.thumbnail_dir):
            if not filename.endswith('.thumb.jpg'):
                continue
            var_name = filename[:-len('.thumb.jpg')]
            if var_name.lower() in valid:
                continue
            try:
                os.remove(os.path.join(self.thumbnail_dir, filename))
                removed += 1
            except OSError:
                pass
        return removed

    def _list_var_files(self) -> List[str]:
        var_files = []
        if not os.path.exists(self.addon_packages_dir):
            return var_files
        
        for f in os.listdir(self.addon_packages_dir):
            if f.endswith('.var'):
                full_path = os.path.join(self.addon_packages_dir, f)
                if zipfile.is_zipfile(full_path):
                    var_files.append(full_path)
        
        return sorted(var_files)
    
    def _get_file_mtime(self, file_path: str) -> datetime:
        try:
            mtime = os.path.getmtime(file_path)
            return datetime.fromtimestamp(mtime)
        except Exception:
            return datetime.now()
    
    def _get_file_size(self, file_path: str) -> int:
        try:
            return os.path.getsize(file_path)
        except Exception:
            return 0
    
    def generate_thumbnails(self, var_files: List[str] = None, 
                           progress_callback: Optional[callable] = None) -> int:
        if var_files is None:
            var_files = self._list_var_files()
        
        os.makedirs(self.thumbnail_dir, exist_ok=True)
        
        try:
            from PIL import Image
            import io
            HAS_PIL = True
        except ImportError:
            HAS_PIL = False
        
        if not HAS_PIL:
            return 0
        
        count = 0
        for i, var_path in enumerate(var_files):
            try:
                cover_data = VarParser.get_cover_image(var_path)
                if cover_data:
                    var_info = VarParser.parse_var(var_path)
                    img = Image.open(io.BytesIO(cover_data))
                    img.thumbnail((200, 200))
                    thumb_filename = var_info.name + '.thumb.jpg'
                    thumb_path = os.path.join(self.thumbnail_dir, thumb_filename)
                    img.convert('RGB').save(thumb_path, 'JPEG')
                    count += 1
            except Exception:
                continue
            
            if progress_callback:
                progress = int((i + 1) / len(var_files) * 100)
                progress_callback(progress, i + 1, len(var_files))
        
        return count
    
    def get_thumbnail_path(self, var_name: str) -> Optional[str]:
        thumb_path = os.path.join(self.thumbnail_dir, var_name + '.thumb.jpg')
        if os.path.exists(thumb_path):
            return thumb_path
        return None
    
    def is_database_empty(self) -> bool:
        vars = self.database.get_all_vars()
        return len(vars) == 0
