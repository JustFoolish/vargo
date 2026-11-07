"""源压缩包收藏与清理：把外部 .zip 与已安装场景、评分关联起来。"""
import os
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from core import versioning
from core.database import Database


KEEP = 'keep'
REVIEW = 'review'
DELETE = 'delete'

STATUS_LABELS = {
    KEEP: '收藏',
    REVIEW: '待定',
    DELETE: '可删',
}

RATING_FAVORITE = 2
RATING_LIKE = 1
RATING_DISLIKE = -1
RATING_NONE = 0


@dataclass
class ArchiveScene:
    name: str
    rating: int
    size: int
    var_type: str = 'scene'
    author: str = ''
    author_favorite: bool = False


@dataclass
class ArchiveInfo:
    path: str
    size: int
    mtime: float
    var_count: int = 0
    installed_count: int = 0
    installed_bytes: int = 0
    unimported_count: int = 0
    unimported_bytes: int = 0
    installed_scenes: List[ArchiveScene] = field(default_factory=list)
    candidate_author_counts: Dict[str, int] = field(default_factory=dict)
    favorite_author_names: List[str] = field(default_factory=list)
    favorite_author_count: int = 0
    favorite_count: int = 0
    like_count: int = 0
    dislike_count: int = 0
    unrated_count: int = 0
    auto_status: str = REVIEW
    auto_reason: str = ''
    manual_status: str = ''
    status: str = REVIEW
    error: str = ''

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def rated_count(self) -> int:
        return self.favorite_count + self.like_count + self.dislike_count

    @property
    def scene_summary(self) -> str:
        parts = []
        if self.favorite_count:
            parts.append(f'❤{self.favorite_count}')
        if self.like_count:
            parts.append(f'👍{self.like_count}')
        if self.dislike_count:
            parts.append(f'👎{self.dislike_count}')
        if self.unrated_count:
            parts.append(f'未评{self.unrated_count}')
        return ' '.join(parts) or '无已装场景'


class ArchiveManager:
    def __init__(self, database: Database, addon_dir: str, archive_dir: str):
        self.database = database
        self.addon_dir = addon_dir
        self.archive_dir = archive_dir

    # ---------- 扫描 ----------

    def scan(self, progress: Optional[Callable[[int, int], None]] = None) -> List[ArchiveInfo]:
        if not self.archive_dir or not os.path.isdir(self.archive_dir):
            return []

        zip_paths = []
        for root, _, files in os.walk(self.archive_dir):
            for filename in files:
                if filename.lower().endswith('.zip'):
                    zip_paths.append(os.path.join(root, filename))

        installed_by_base = self._installed_index()
        ratings = self.database.get_var_ratings()
        statuses = self.database.get_archive_statuses()
        favorite_authors = self.database.get_favorite_authors()
        scene_authors = {
            versioning.author_of(var.name).lower()
            for var in self.database.get_all_vars()
            if var.var_type.value == 'scene'
        }

        results: List[ArchiveInfo] = []
        total = len(zip_paths)
        for index, path in enumerate(zip_paths):
            try:
                info = self._analyze_zip(path, installed_by_base, ratings,
                                         favorite_authors, scene_authors)
            except Exception as exc:  # noqa: BLE001
                info = ArchiveInfo(path=path, size=os.path.getsize(path),
                                   mtime=os.path.getmtime(path), error=str(exc))
                info.auto_reason = f'无法读取: {exc}'
            info.manual_status = statuses.get(path, '')
            info.status = info.manual_status or info.auto_status
            results.append(info)
            if progress:
                progress(index + 1, total)

        results.sort(key=lambda item: item.size, reverse=True)
        return results

    def _installed_index(self) -> Dict[str, List]:
        by_base: Dict[str, List] = defaultdict(list)
        for var in self.database.get_all_vars():
            if not (var.file_path and os.path.exists(var.file_path)):
                continue
            by_base[versioning.base_name(var.name).lower()].append(var)
        return by_base

    def _analyze_zip(self, path: str, installed_by_base: Dict[str, List],
                     ratings: Dict[str, int], favorite_authors, scene_authors) -> ArchiveInfo:
        info = ArchiveInfo(path=path, size=os.path.getsize(path),
                           mtime=os.path.getmtime(path))
        scenes: Dict[str, ArchiveScene] = {}

        with zipfile.ZipFile(path) as zf:
            entries = [item for item in zf.infolist()
                       if item.filename.lower().endswith('.var')]
            info.var_count = len(entries)
            for entry in entries:
                entry_name = os.path.basename(entry.filename)[:-4]
                author = versioning.author_of(entry_name)
                author_is_scene_author = author.lower() in scene_authors
                candidates = installed_by_base.get(
                    versioning.base_name(entry_name).lower(), [])
                entry_version = versioning.version_of(entry_name)
                matches = [var for var in candidates
                           if versioning.version_of(var.name) >= entry_version]
                if matches:
                    info.installed_count += 1
                    info.installed_bytes += entry.file_size
                    installed = max(matches, key=lambda v: versioning.version_of(v.name))
                    if installed.var_type.value == 'scene':
                        author_is_scene_author = True
                        if installed.name not in scenes:
                            scene_author = versioning.author_of(installed.name)
                            scenes[installed.name] = ArchiveScene(
                                name=installed.name,
                                rating=ratings.get(installed.name, 0),
                                size=installed.file_size or entry.file_size,
                                author=scene_author,
                                author_favorite=scene_author.lower() in favorite_authors,
                            )
                else:
                    info.unimported_count += 1
                    info.unimported_bytes += entry.file_size

                # 只把"有场景作品的作者"算作候选，避免喜欢一个插件作者
                # 就把所有引用该插件的压缩包都保留下来
                if author_is_scene_author:
                    info.candidate_author_counts[author] = (
                        info.candidate_author_counts.get(author, 0) + 1)

        info.installed_scenes = sorted(scenes.values(), key=lambda s: s.name.lower())
        info.favorite_author_names = sorted(
            author for author in info.candidate_author_counts
            if author.lower() in favorite_authors)
        info.favorite_author_count = sum(info.candidate_author_counts[a]
                                         for a in info.favorite_author_names)
        self._count_ratings(info)
        self._apply_auto_status(info)
        return info

    @staticmethod
    def _count_ratings(info: ArchiveInfo):
        info.favorite_count = info.like_count = info.dislike_count = info.unrated_count = 0
        for scene in info.installed_scenes:
            if scene.rating == RATING_FAVORITE or scene.author_favorite:
                info.favorite_count += 1
            elif scene.rating == RATING_LIKE:
                info.like_count += 1
            elif scene.rating == RATING_DISLIKE:
                info.dislike_count += 1
            else:
                info.unrated_count += 1

    def refresh(self, info: ArchiveInfo):
        """评分/状态变化后，重新计算单个压缩包的汇总和建议。"""
        ratings = self.database.get_var_ratings()
        favorite_authors = self.database.get_favorite_authors()
        for scene in info.installed_scenes:
            scene.rating = ratings.get(scene.name, 0)
            scene.author_favorite = scene.author.lower() in favorite_authors
        info.favorite_author_names = sorted(
            author for author in info.candidate_author_counts
            if author.lower() in favorite_authors)
        info.favorite_author_count = sum(info.candidate_author_counts[a]
                                         for a in info.favorite_author_names)
        self._count_ratings(info)
        self._apply_auto_status(info)
        info.manual_status = self.database.get_archive_statuses().get(info.path, '')
        info.status = info.manual_status or info.auto_status

    @staticmethod
    def _apply_auto_status(info: ArchiveInfo):
        rated = info.rated_count
        if info.error or info.var_count == 0:
            info.auto_status = REVIEW
            info.auto_reason = '无法读取包内容'
        elif info.favorite_author_names:
            names = '、'.join(info.favorite_author_names[:3])
            more = f' 等 {len(info.favorite_author_names)} 人' if len(info.favorite_author_names) > 3 else ''
            info.auto_status = KEEP
            info.auto_reason = f'包含喜欢作者的作品：{names}{more}'
        elif info.favorite_count > 0:
            info.auto_status = KEEP
            info.auto_reason = f'包含 {info.favorite_count} 个收藏场景'
        elif info.installed_scenes and rated > 0 \
                and info.dislike_count == rated and info.unrated_count == 0:
            info.auto_status = DELETE
            info.auto_reason = '已安装场景全部不喜欢'
            if info.unimported_count:
                info.auto_reason += f'（会丢失 {info.unimported_count} 个未导入 var）'
        elif not info.installed_scenes:
            info.auto_status = REVIEW
            info.auto_reason = '没有已安装场景，无法按评分判断'
        elif info.unrated_count:
            info.auto_status = REVIEW
            info.auto_reason = f'{info.unrated_count} 个已装场景未评分'
        else:
            info.auto_status = REVIEW
            info.auto_reason = '包含喜欢的场景，建议保留或复查'

    # ---------- 状态 / 删除 ----------

    def set_status(self, path: str, status: str):
        self.database.set_archive_status(path, status)

    def delete(self, path: str) -> Tuple[bool, str, int]:
        if not os.path.isfile(path):
            return False, '文件不存在', 0
        try:
            size = os.path.getsize(path)
            os.remove(path)
        except OSError as exc:
            return False, str(exc), 0
        self.database.set_archive_status(path, '')
        return True, '', size

    @staticmethod
    def summary(infos: List[ArchiveInfo]) -> Dict[str, int]:
        result = {KEEP: 0, REVIEW: 0, DELETE: 0, 'total': 0,
                  'keep_bytes': 0, 'review_bytes': 0, 'delete_bytes': 0}
        for info in infos:
            result['total'] += 1
            result[info.status] = result.get(info.status, 0) + 1
            result[f'{info.status}_bytes'] = result.get(f'{info.status}_bytes', 0) + info.size
        return result

    @staticmethod
    def format_size(size: int) -> str:
        value = float(size or 0)
        for unit in ('B', 'KB', 'MB', 'GB'):
            if value < 1024:
                return f'{value:.1f} {unit}'
            value /= 1024
        return f'{value:.1f} TB'
