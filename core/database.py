import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from models import VarInfo, ImportRecord, DependencyEdge, VarType


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        # 后台内容扫描与 UI 操作可能并发访问，放宽锁等待
        conn = sqlite3.Connection(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS vars (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    creator TEXT NOT NULL,
                    package_name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    dependencies TEXT NOT NULL,
                    installed_at TIMESTAMP NOT NULL,
                    file_size INTEGER DEFAULT 0,
                    modified_at TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS import_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TIMESTAMP NOT NULL,
                    main_var_name TEXT NOT NULL,
                    import_path TEXT NOT NULL,
                    all_dependencies TEXT NOT NULL,
                    incremental_deps TEXT NOT NULL,
                    transitive_deps TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dependency_graph (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    depender TEXT NOT NULL,
                    dependee TEXT NOT NULL,
                    UNIQUE(depender, dependee)
                );

                CREATE TABLE IF NOT EXISTS import_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL UNIQUE,
                    source_path TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    creator TEXT NOT NULL DEFAULT '',
                    imported_at TIMESTAMP NOT NULL
                );

                CREATE TABLE IF NOT EXISTS batch_vars (
                    batch_id TEXT NOT NULL,
                    var_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'accessory',
                    creator TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (batch_id, var_name)
                );

                CREATE TABLE IF NOT EXISTS content_refs (
                    depender TEXT NOT NULL,
                    dependee TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (depender, dependee, source)
                );

                CREATE TABLE IF NOT EXISTS content_scan (
                    var_name TEXT PRIMARY KEY,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mtime REAL NOT NULL DEFAULT 0,
                    scanned_at TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS var_ratings (
                    var_name TEXT PRIMARY KEY,
                    rating INTEGER NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );

                CREATE TABLE IF NOT EXISTS archive_status (
                    path TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMP NOT NULL
                );

                CREATE TABLE IF NOT EXISTS favorite_authors (
                    author TEXT PRIMARY KEY,
                    updated_at TIMESTAMP NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_vars_name ON vars(name);
                CREATE INDEX IF NOT EXISTS idx_dep_depender ON dependency_graph(depender);
                CREATE INDEX IF NOT EXISTS idx_dep_dependee ON dependency_graph(dependee);
                CREATE INDEX IF NOT EXISTS idx_batch_vars_name ON batch_vars(var_name);
                CREATE INDEX IF NOT EXISTS idx_batch_vars_batch ON batch_vars(batch_id);
                CREATE INDEX IF NOT EXISTS idx_content_refs_depender ON content_refs(depender);
                CREATE INDEX IF NOT EXISTS idx_content_refs_dependee ON content_refs(dependee);
            """)

            # 兼容迁移：添加新列
            self._migrate_add_column(conn, 'vars', 'var_type', "TEXT DEFAULT 'unknown'")
            self._migrate_add_column(conn, 'vars', 'has_image', "INTEGER DEFAULT 1")
            self._migrate_add_column(conn, 'vars', 'scene_kind', "TEXT DEFAULT ''")
            self._migrate_add_column(conn, 'vars', 'scene_persons', "INTEGER DEFAULT 0")
            self._migrate_add_column(conn, 'vars', 'scene_assets', "INTEGER DEFAULT 0")
            self._migrate_add_column(conn, 'vars', 'scene_atoms', "INTEGER DEFAULT 0")
            self._migrate_add_column(conn, 'vars', 'scene_bytes', "INTEGER DEFAULT 0")
            self._migrate_add_column(conn, 'import_batches', 'creator', "TEXT NOT NULL DEFAULT ''")
            self._migrate_add_column(conn, 'batch_vars', 'creator', "TEXT NOT NULL DEFAULT ''")

    def _migrate_add_column(self, conn, table: str, column: str, col_def: str):
        """如果列不存在则添加（兼容旧数据库）"""
        try:
            conn.execute(f"SELECT {column} FROM {table} LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

    # ============================================================
    # Var CRUD
    # ============================================================

    def add_var(self, var_info: VarInfo) -> int:
        installed_at = var_info.installed_at or datetime.now()
        modified_at = var_info.modified_at
        if modified_at and hasattr(modified_at, 'isoformat'):
            modified_at = modified_at.isoformat()
        if installed_at and hasattr(installed_at, 'isoformat'):
            installed_at = installed_at.isoformat()

        var_type_str = var_info.var_type.value if var_info.var_type else 'unknown'
        has_image_int = 1 if var_info.has_image else 0

        with self._get_connection() as conn:
            cursor = conn.execute("""
                INSERT OR REPLACE INTO vars
                    (name, creator, package_name, file_path, dependencies,
                     installed_at, file_size, modified_at, var_type, has_image,
                     scene_kind, scene_persons, scene_assets, scene_atoms, scene_bytes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                var_info.name,
                var_info.creator,
                var_info.package_name,
                var_info.file_path,
                json.dumps(var_info.dependencies),
                installed_at,
                var_info.file_size or 0,
                modified_at,
                var_type_str,
                has_image_int,
                var_info.scene_kind or '',
                var_info.scene_persons or 0,
                var_info.scene_assets or 0,
                var_info.scene_atoms or 0,
                var_info.scene_bytes or 0,
            ))
            return cursor.lastrowid

    def update_scene_info(self, name: str, kind: str, persons: int, assets: int,
                          atoms: int, scene_bytes: int):
        with self._get_connection() as conn:
            conn.execute("""
                UPDATE vars SET scene_kind = ?, scene_persons = ?, scene_assets = ?,
                               scene_atoms = ?, scene_bytes = ?
                WHERE name = ?
            """, (kind or '', persons or 0, assets or 0, atoms or 0, scene_bytes or 0, name))

    def update_var_type(self, name: str, var_type: str):
        with self._get_connection() as conn:
            conn.execute("UPDATE vars SET var_type = ? WHERE name = ?", (var_type, name))

    # ============================================================
    # 收藏评分 / 源包状态
    # ============================================================

    def set_var_rating(self, var_name: str, rating: int):
        """rating: 2=收藏, 1=喜欢, -1=不喜欢, 0=清除"""
        with self._get_connection() as conn:
            if rating == 0:
                conn.execute("DELETE FROM var_ratings WHERE var_name = ?", (var_name,))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO var_ratings (var_name, rating, updated_at)
                    VALUES (?, ?, ?)
                """, (var_name, rating, datetime.now().isoformat()))

    def get_var_ratings(self) -> Dict[str, int]:
        with self._get_connection() as conn:
            return {row['var_name']: row['rating']
                    for row in conn.execute("SELECT var_name, rating FROM var_ratings")}

    def get_var_rating(self, var_name: str) -> int:
        with self._get_connection() as conn:
            row = conn.execute("SELECT rating FROM var_ratings WHERE var_name = ?",
                               (var_name,)).fetchone()
            return row['rating'] if row else 0

    def set_archive_status(self, path: str, status: str):
        """status: keep/review/delete；空字符串表示恢复自动建议"""
        with self._get_connection() as conn:
            if not status:
                conn.execute("DELETE FROM archive_status WHERE path = ?", (path,))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO archive_status (path, status, updated_at)
                    VALUES (?, ?, ?)
                """, (path, status, datetime.now().isoformat()))

    def get_archive_statuses(self) -> Dict[str, str]:
        with self._get_connection() as conn:
            return {row['path']: row['status']
                    for row in conn.execute("SELECT path, status FROM archive_status")}

    def set_favorite_author(self, author: str, favorite: bool = True):
        key = (author or '').strip().lower()
        if not key:
            return
        with self._get_connection() as conn:
            if favorite:
                conn.execute("""
                    INSERT OR REPLACE INTO favorite_authors (author, updated_at)
                    VALUES (?, ?)
                """, (key, datetime.now().isoformat()))
            else:
                conn.execute("DELETE FROM favorite_authors WHERE author = ?", (key,))

    def get_favorite_authors(self) -> Set[str]:
        with self._get_connection() as conn:
            return {row['author'].lower()
                    for row in conn.execute("SELECT author FROM favorite_authors")}

    def remove_var(self, var_name: str) -> bool:
        with self._get_connection() as conn:
            cursor = conn.execute("DELETE FROM vars WHERE name = ?", (var_name,))
            # 内容级引用缓存跟随 var 一起清理
            conn.execute("DELETE FROM content_refs WHERE depender = ?", (var_name,))
            conn.execute("DELETE FROM content_scan WHERE var_name = ?", (var_name,))
            conn.execute("DELETE FROM var_ratings WHERE var_name = ?", (var_name,))
            return cursor.rowcount > 0

    def rename_var(self, old_name: str, new_name: str) -> bool:
        """重命名 var，并同步依赖图/批次/内容缓存里的引用。"""
        try:
            with self._get_connection() as conn:
                conn.execute("UPDATE OR REPLACE vars SET name = ? WHERE name = ?",
                             (new_name, old_name))
                conn.execute("UPDATE OR REPLACE dependency_graph SET depender = ? WHERE depender = ?",
                             (new_name, old_name))
                conn.execute("UPDATE OR REPLACE dependency_graph SET dependee = ? WHERE dependee = ?",
                             (new_name, old_name))
                conn.execute("UPDATE OR REPLACE batch_vars SET var_name = ? WHERE var_name = ?",
                             (new_name, old_name))
                conn.execute("UPDATE OR REPLACE content_refs SET depender = ? WHERE depender = ?",
                             (new_name, old_name))
                conn.execute("UPDATE OR REPLACE content_scan SET var_name = ? WHERE var_name = ?",
                             (new_name, old_name))
            return True
        except sqlite3.Error:
            return False

    def get_var(self, var_name: str) -> Optional[VarInfo]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM vars WHERE name = ?", (var_name,)).fetchone()
            if row:
                return self._row_to_var_info(row)
            return None

    def get_all_vars(self) -> List[VarInfo]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT * FROM vars ORDER BY installed_at DESC").fetchall()
            return [self._row_to_var_info(row) for row in rows]

    def var_exists(self, var_name: str) -> bool:
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT 1 FROM vars WHERE name = ?", (var_name,))
            return cursor.fetchone() is not None

    def get_all_var_names(self) -> List[str]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT name FROM vars").fetchall()
            return [row['name'] for row in rows]

    def get_vars_by_type(self, var_type: VarType) -> List[VarInfo]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM vars WHERE var_type = ? ORDER BY installed_at DESC",
                (var_type.value,)
            ).fetchall()
            return [self._row_to_var_info(row) for row in rows]

    def get_main_vars(self) -> List[VarInfo]:
        """获取所有主var（SCENE类型）"""
        return self.get_vars_by_type(VarType.SCENE)

    def get_accessory_vars(self) -> List[VarInfo]:
        """获取所有配件var（非SCENE类型）"""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM vars WHERE var_type != ? ORDER BY installed_at DESC",
                (VarType.SCENE.value,)
            ).fetchall()
            return [self._row_to_var_info(row) for row in rows]

    def _row_to_var_info(self, row: sqlite3.Row) -> VarInfo:
        try:
            modified_at = row['modified_at']
            if modified_at:
                modified_at = datetime.fromisoformat(modified_at)
        except (KeyError, TypeError):
            modified_at = None

        try:
            file_size = row['file_size'] if 'file_size' in row.keys() else 0
        except (KeyError, TypeError):
            file_size = 0

        file_path = row['file_path']
        if (file_size == 0 or modified_at is None) and file_path and os.path.exists(file_path):
            try:
                if file_size == 0:
                    file_size = os.path.getsize(file_path)
            except Exception:
                pass
            try:
                if modified_at is None:
                    modified_at = datetime.fromtimestamp(os.path.getmtime(file_path))
            except Exception:
                pass

        # 读取 var_type
        try:
            var_type_str = row['var_type'] if 'var_type' in row.keys() else 'unknown'
            var_type = VarType(var_type_str) if var_type_str else VarType.UNKNOWN
        except (KeyError, ValueError):
            var_type = VarType.UNKNOWN

        # 读取 has_image
        try:
            has_image = bool(row['has_image']) if 'has_image' in row.keys() else True
        except (KeyError, TypeError):
            has_image = True

        return VarInfo(
            id=row['id'],
            name=row['name'],
            creator=row['creator'],
            package_name=row['package_name'],
            file_path=file_path,
            dependencies=json.loads(row['dependencies']),
            installed_at=datetime.fromisoformat(row['installed_at']),
            file_size=file_size,
            modified_at=modified_at,
            var_type=var_type,
            has_image=has_image,
            scene_kind=row['scene_kind'] if 'scene_kind' in row.keys() else '',
            scene_persons=row['scene_persons'] if 'scene_persons' in row.keys() else 0,
            scene_assets=row['scene_assets'] if 'scene_assets' in row.keys() else 0,
            scene_atoms=row['scene_atoms'] if 'scene_atoms' in row.keys() else 0,
            scene_bytes=row['scene_bytes'] if 'scene_bytes' in row.keys() else 0,
        )

    # ============================================================
    # 导入记录
    # ============================================================

    def add_import_record(self, record: ImportRecord) -> int:
        with self._get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO import_records (timestamp, main_var_name, import_path,
                    all_dependencies, incremental_deps, transitive_deps)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                record.timestamp or datetime.now(),
                record.main_var_name,
                record.import_path,
                json.dumps(record.all_dependencies),
                json.dumps(record.incremental_deps),
                json.dumps(record.transitive_deps),
            ))
            return cursor.lastrowid

    def get_import_record(self, main_var_name: str) -> Optional[ImportRecord]:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM import_records WHERE main_var_name = ?",
                (main_var_name,)
            ).fetchone()
            if row:
                return self._row_to_import_record(row)
            return None

    def get_import_records_by_main_var(self, main_var_name: str) -> List[ImportRecord]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM import_records WHERE main_var_name = ? ORDER BY timestamp DESC",
                (main_var_name,)
            ).fetchall()
            return [self._row_to_import_record(row) for row in rows]

    def get_all_import_records(self) -> List[ImportRecord]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT * FROM import_records ORDER BY timestamp DESC").fetchall()
            return [self._row_to_import_record(row) for row in rows]

    def get_all_main_var_names(self) -> Set[str]:
        """获取所有"主var"名（基于 var_type=SCENE 或 import_records）"""
        main_vars = set()
        with self._get_connection() as conn:
            # 从 vars 表读取 SCENE 类型
            try:
                rows = conn.execute(
                    "SELECT name FROM vars WHERE var_type = ?", (VarType.SCENE.value,)
                ).fetchall()
                main_vars.update(row['name'] for row in rows)
            except sqlite3.OperationalError:
                pass

            # 从 import_records 读取
            rows = conn.execute("SELECT DISTINCT main_var_name FROM import_records").fetchall()
            main_vars.update(row['main_var_name'] for row in rows)

            # 从 dependency_graph 读取被依赖但不是依赖者的（可能是主var）
            # 一个var如果只有入度没有出度，可能是主var
            rows = conn.execute("""
                SELECT DISTINCT depender FROM dependency_graph
                WHERE depender NOT IN (SELECT DISTINCT dependee FROM dependency_graph)
            """).fetchall()
            # 不添加到 main_vars，这不可靠

        return main_vars

    def _row_to_import_record(self, row: sqlite3.Row) -> ImportRecord:
        return ImportRecord(
            id=row['id'],
            timestamp=datetime.fromisoformat(row['timestamp']),
            main_var_name=row['main_var_name'],
            import_path=row['import_path'],
            all_dependencies=json.loads(row['all_dependencies']),
            incremental_deps=json.loads(row['incremental_deps']),
            transitive_deps=json.loads(row['transitive_deps']),
        )

    # ============================================================
    # 导入批次与关联
    # ============================================================

    def create_batch(self, batch_id: str, source_path: str, source_type: str, creator: str = '') -> str:
        with self._get_connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO import_batches (batch_id, source_path, source_type, creator, imported_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (batch_id, source_path, source_type, creator, datetime.now().isoformat())
            )
            return batch_id

    def add_batch_var(self, batch_id: str, var_name: str, role: str = 'accessory', creator: str = ''):
        with self._get_connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO batch_vars (batch_id, var_name, role, creator) VALUES (?, ?, ?, ?)",
                (batch_id, var_name, role, creator)
            )

    def get_batch(self, batch_id: str) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM import_batches WHERE batch_id = ?",
                               (batch_id,)).fetchone()
            if row:
                return dict(row)
            return None

    def get_batches_for_var(self, var_name: str) -> List[dict]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT b.* FROM import_batches b "
                "JOIN batch_vars bv ON b.batch_id = bv.batch_id "
                "WHERE bv.var_name = ?",
                (var_name,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_batch_vars(self, batch_id: str) -> List[dict]:
        """返回批次内所有 var，包含是否还存在于 vars 表中"""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT bv.var_name, bv.role, bv.creator, "
                "CASE WHEN v.name IS NOT NULL THEN 1 ELSE 0 END AS exists_in_db "
                "FROM batch_vars bv "
                "LEFT JOIN vars v ON bv.var_name = v.name "
                "WHERE bv.batch_id = ?",
                (batch_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_batch_var_names(self, batch_id: str) -> List[str]:
        """获取批次中所有仍存在于 vars 表的 var 名"""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT bv.var_name FROM batch_vars bv "
                "JOIN vars v ON bv.var_name = v.name "
                "WHERE bv.batch_id = ?",
                (batch_id,)
            ).fetchall()
            return [r['var_name'] for r in rows]

    def get_all_batch_ids(self) -> List[str]:
        """获取所有批次 ID 列表，按导入时间倒序"""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT batch_id FROM import_batches ORDER BY imported_at DESC"
            ).fetchall()
            return [r['batch_id'] for r in rows]

    def find_same_package_existing(self, var_name: str) -> Optional[str]:
        """查找同 Creator.Package 但版本不同的已存在 var。
        先用 DB 中已有的 creator + package_name 查找同款不同版本。
        """
        # 先获取此 var 自身的 creator + package
        existing = self.get_var(var_name)
        if not existing:
            return None
        creator = existing.creator
        package = existing.package_name
        if not creator or not package:
            return None
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT name FROM vars WHERE creator = ? AND package_name = ? AND name != ? LIMIT 1",
                (creator, package, var_name)
            ).fetchone()
            if row:
                return row['name']
            return None

    def find_all_same_package_versions(self, var_name: str, creator: str = '',
                                         package_name: str = '') -> List[str]:
        """返回同 Creator.Package 的所有其他版本 var 名称列表"""
        if creator and package_name:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT name FROM vars WHERE creator = ? AND package_name = ? AND name != ?",
                    (creator, package_name, var_name)
                ).fetchall()
                return [r['name'] for r in rows]
        existing = self.get_var(var_name)
        if not existing:
            return []
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT name FROM vars WHERE creator = ? AND package_name = ? AND name != ?",
                (existing.creator, existing.package_name, var_name)
            ).fetchall()
            return [r['name'] for r in rows]

    # ============================================================
    # 依赖图
    # ============================================================

    def add_dependency(self, depender: str, dependee: str):
        with self._get_connection() as conn:
            conn.execute("""
                INSERT OR IGNORE INTO dependency_graph (depender, dependee)
                VALUES (?, ?)
            """, (depender, dependee))

    def add_dependencies(self, edges: List[DependencyEdge]):
        with self._get_connection() as conn:
            conn.executemany("""
                INSERT OR IGNORE INTO dependency_graph (depender, dependee)
                VALUES (?, ?)
            """, [(e.depender, e.dependee) for e in edges])

    def remove_dependencies_for(self, var_name: str):
        with self._get_connection() as conn:
            conn.execute("DELETE FROM dependency_graph WHERE depender = ?", (var_name,))

    def get_dependencies(self, var_name: str) -> List[str]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT dependee FROM dependency_graph WHERE depender = ?",
                (var_name,)
            ).fetchall()
            return [row['dependee'] for row in rows]

    def get_dependents(self, var_name: str) -> List[str]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT depender FROM dependency_graph WHERE dependee = ?",
                (var_name,)
            ).fetchall()
            return [row['depender'] for row in rows]

    def get_all_dependencies(self, var_name: str) -> List[str]:
        visited = set()
        to_visit = [var_name]
        while to_visit:
            current = to_visit.pop()
            deps = self.get_dependencies(current)
            for dep in deps:
                if dep not in visited:
                    visited.add(dep)
                    to_visit.append(dep)
        return list(visited)

    def get_all_dependency_edges(self) -> List[DependencyEdge]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT depender, dependee FROM dependency_graph").fetchall()
            return [DependencyEdge(row['depender'], row['dependee']) for row in rows]

    # ============================================================
    # 内容级引用（场景/预设 JSON 里的 "Creator.Package.1:/..." UID）
    # ============================================================

    def replace_content_refs(self, depender: str, refs: List[Tuple[str, str]]):
        """整体替换某个 var 的内容级引用。refs: [(dependee, source_file), ...]"""
        with self._get_connection() as conn:
            conn.execute("DELETE FROM content_refs WHERE depender = ?", (depender,))
            if refs:
                conn.executemany(
                    "INSERT OR IGNORE INTO content_refs (depender, dependee, source) VALUES (?, ?, ?)",
                    [(depender, dependee, source) for dependee, source in refs],
                )

    def get_all_content_refs(self) -> List[Tuple[str, str]]:
        """所有 (depender, dependee) 内容引用边。"""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT depender, dependee FROM content_refs"
            ).fetchall()
            return [(row['depender'], row['dependee']) for row in rows]

    def get_content_refs(self, depender: str) -> List[Tuple[str, str]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT dependee, source FROM content_refs WHERE depender = ?",
                (depender,),
            ).fetchall()
            return [(row['dependee'], row['source']) for row in rows]

    def mark_content_scanned(self, var_name: str, file_size: int, mtime: float):
        with self._get_connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO content_scan (var_name, file_size, mtime, scanned_at) "
                "VALUES (?, ?, ?, ?)",
                (var_name, file_size, mtime, datetime.now().isoformat()),
            )

    def get_content_scan_states(self) -> dict:
        """var_name -> (file_size, mtime)。"""
        with self._get_connection() as conn:
            rows = conn.execute("SELECT var_name, file_size, mtime FROM content_scan").fetchall()
            return {row['var_name']: (row['file_size'], row['mtime']) for row in rows}

    def clear_content_cache(self):
        """清空内容级扫描缓存（下次会全量重扫）。"""
        with self._get_connection() as conn:
            conn.execute("DELETE FROM content_refs")
            conn.execute("DELETE FROM content_scan")

    def prune_orphan_rows(self) -> int:
        """清理"依赖者已不存在"的残留行（保持依赖图与 var 表一致）。

        - 依赖者已被删除的 dependency_graph 边
        - 依赖者已被删除的 content_refs / content_scan
        指向缺失包的边会保留（依赖声明仍然存在）。
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM dependency_graph WHERE depender NOT IN (SELECT name FROM vars)"
            )
            conn.execute(
                "DELETE FROM content_refs WHERE depender NOT IN (SELECT name FROM vars)"
            )
            conn.execute(
                "DELETE FROM content_scan WHERE var_name NOT IN (SELECT name FROM vars)"
            )
            return cursor.rowcount

    # ============================================================
    # 维护操作
    # ============================================================

    def clear_all(self):
        """重新构建依赖关系（保留导入批次关联记录）"""
        with self._get_connection() as conn:
            conn.executescript("""
                DELETE FROM vars;
                DELETE FROM import_records;
                DELETE FROM dependency_graph;
                DELETE FROM content_refs;
                DELETE FROM content_scan;
            """)

    def rebuild_from_directory(self, addon_packages_dir: str, var_files: List[Tuple[str, VarInfo]]):
        self.clear_all()
        for file_path, var_info in var_files:
            var_info.file_path = file_path
            self.add_var(var_info)
            for dep in var_info.dependencies:
                self.add_dependency(var_info.name, dep)
