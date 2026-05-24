import os
from datetime import datetime
from typing import List, Tuple, Optional, Dict, Any
import zipfile

from core.database import Database
from core.var_parser import VarParser, VarParseError
from models import VarInfo, DependencyEdge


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
