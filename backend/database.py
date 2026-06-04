"""SQLite database layer using aiosqlite."""
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id          TEXT PRIMARY KEY,
    file_path   TEXT UNIQUE NOT NULL,
    source      TEXT NOT NULL DEFAULT 'local',
    file_name   TEXT NOT NULL,
    file_size   INTEGER NOT NULL DEFAULT 0,
    width       INTEGER,
    height      INTEGER,
    taken_at    TEXT,
    file_date   TEXT,
    camera_make TEXT,
    camera_model TEXT,
    latitude    REAL,
    longitude   REAL,
    md5         TEXT,
    phash       TEXT,
    dhash       TEXT,
    category    TEXT NOT NULL DEFAULT 'uncategorized',
    tags        TEXT NOT NULL DEFAULT '[]',
    is_deleted  INTEGER NOT NULL DEFAULT 0,
    indexed_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_photos_md5      ON photos(md5);
CREATE INDEX IF NOT EXISTS idx_photos_phash    ON photos(phash);
CREATE INDEX IF NOT EXISTS idx_photos_taken_at ON photos(taken_at);
CREATE INDEX IF NOT EXISTS idx_photos_category ON photos(category);

CREATE TABLE IF NOT EXISTS duplicate_groups (
    group_id         TEXT NOT NULL,
    photo_id         TEXT NOT NULL,
    similarity_score REAL NOT NULL DEFAULT 1.0,
    detection_method TEXT NOT NULL,
    PRIMARY KEY (group_id, photo_id),
    FOREIGN KEY (photo_id) REFERENCES photos(id)
);

CREATE TABLE IF NOT EXISTS categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT UNIQUE NOT NULL,
    color       TEXT NOT NULL DEFAULT '#6366f1',
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_sessions (
    id             TEXT PRIMARY KEY,
    folder_path    TEXT NOT NULL,
    started_at     TEXT NOT NULL,
    completed_at   TEXT,
    total_files    INTEGER NOT NULL DEFAULT 0,
    indexed_files  INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'running'
);
"""


class Database:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    async def init(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(SCHEMA)
            # migration: add source column if it doesn't exist yet
            try:
                await db.execute("ALTER TABLE photos ADD COLUMN source TEXT NOT NULL DEFAULT 'local'")
                await db.commit()
            except Exception:
                pass  # column already exists

    # ------------------------------------------------------------------ photos

    async def upsert_photo(self, photo: Dict[str, Any]) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT OR REPLACE INTO photos
                   (id, file_path, file_name, file_size, width, height,
                    taken_at, file_date, camera_make, camera_model,
                    latitude, longitude, md5, phash, dhash,
                    category, tags, is_deleted, indexed_at, source)
                   VALUES
                   (:id, :file_path, :file_name, :file_size, :width, :height,
                    :taken_at, :file_date, :camera_make, :camera_model,
                    :latitude, :longitude, :md5, :phash, :dhash,
                    :category, :tags, :is_deleted, :indexed_at, :source)""",
                photo,
            )
            await db.commit()

    async def get_photos(
        self,
        category: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "taken_at",
        sort_order: str = "DESC",
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict]:
        conds: List[str] = ["is_deleted = 0"]
        params: List[Any] = []

        if category and category != "all":
            conds.append("category = ?")
            params.append(category)
        if date_from:
            conds.append("COALESCE(taken_at, file_date) >= ?")
            params.append(date_from)
        if date_to:
            conds.append("COALESCE(taken_at, file_date) <= ?")
            params.append(date_to)
        if search:
            conds.append(
                "(file_name LIKE ? OR tags LIKE ? OR camera_make LIKE ? OR camera_model LIKE ?)"
            )
            like = f"%{search}%"
            params.extend([like, like, like, like])

        safe_sort = {"taken_at", "file_date", "file_size", "file_name", "indexed_at"}
        col = sort_by if sort_by in safe_sort else "taken_at"
        direction = "DESC" if sort_order.upper() == "DESC" else "ASC"

        query = (
            f"SELECT * FROM photos WHERE {' AND '.join(conds)} "
            f"ORDER BY {col} {direction} NULLS LAST LIMIT ? OFFSET ?"
        )
        params.extend([limit, offset])

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(query, params) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def count_photos(
        self,
        category: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        search: Optional[str] = None,
    ) -> int:
        conds: List[str] = ["is_deleted = 0"]
        params: List[Any] = []

        if category and category != "all":
            conds.append("category = ?")
            params.append(category)
        if date_from:
            conds.append("COALESCE(taken_at, file_date) >= ?")
            params.append(date_from)
        if date_to:
            conds.append("COALESCE(taken_at, file_date) <= ?")
            params.append(date_to)
        if search:
            conds.append(
                "(file_name LIKE ? OR tags LIKE ? OR camera_make LIKE ? OR camera_model LIKE ?)"
            )
            like = f"%{search}%"
            params.extend([like, like, like, like])

        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                f"SELECT COUNT(*) FROM photos WHERE {' AND '.join(conds)}", params
            ) as cur:
                row = await cur.fetchone()
                return row[0] if row else 0

    async def get_photo_by_id(self, photo_id: str) -> Optional[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM photos WHERE id = ?", [photo_id]
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def get_photo_by_path(self, file_path: str) -> Optional[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM photos WHERE file_path = ?", [file_path]
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def update_photo(self, photo_id: str, updates: Dict[str, Any]) -> None:
        allowed = {"category", "tags", "is_deleted"}
        filtered = {k: v for k, v in updates.items() if k in allowed}
        if not filtered:
            return
        set_clause = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [photo_id]
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                f"UPDATE photos SET {set_clause} WHERE id = ?", values
            )
            await db.commit()

    async def delete_photos_from_db(self, photo_ids: List[str]) -> None:
        ph = ",".join("?" * len(photo_ids))
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(f"DELETE FROM photos WHERE id IN ({ph})", photo_ids)
            await db.execute(
                f"DELETE FROM duplicate_groups WHERE photo_id IN ({ph})", photo_ids
            )
            await db.commit()

    async def get_all_photos_for_dedup(self) -> List[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT id, file_path, file_name, file_size, md5, phash, dhash "
                "FROM photos WHERE is_deleted = 0"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def get_stats(self) -> Dict:
        async with aiosqlite.connect(self.db_path) as db:
            stats: Dict[str, Any] = {}

            async with db.execute(
                "SELECT COUNT(*), COALESCE(SUM(file_size), 0) FROM photos WHERE is_deleted = 0"
            ) as cur:
                row = await cur.fetchone()
                stats["total_photos"] = row[0]
                stats["total_size"] = row[1]

            async with db.execute(
                "SELECT category, COUNT(*) FROM photos WHERE is_deleted = 0 "
                "GROUP BY category ORDER BY COUNT(*) DESC"
            ) as cur:
                stats["by_category"] = [
                    {"category": r[0], "count": r[1]} for r in await cur.fetchall()
                ]

            async with db.execute(
                "SELECT strftime('%Y', COALESCE(taken_at, file_date)) as yr, COUNT(*) "
                "FROM photos WHERE is_deleted = 0 AND yr IS NOT NULL "
                "GROUP BY yr ORDER BY yr DESC"
            ) as cur:
                stats["by_year"] = [
                    {"year": r[0], "count": r[1]} for r in await cur.fetchall()
                ]

            async with db.execute(
                "SELECT COUNT(DISTINCT group_id) FROM duplicate_groups dg "
                "JOIN photos p ON p.id = dg.photo_id WHERE p.is_deleted = 0"
            ) as cur:
                row = await cur.fetchone()
                stats["duplicate_groups"] = row[0] if row else 0

            return stats

    # --------------------------------------------------------------- duplicates

    async def clear_duplicate_groups(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM duplicate_groups")
            await db.commit()

    async def insert_duplicate_group(
        self,
        group_id: str,
        photo_ids: List[str],
        method: str,
        similarity: float = 1.0,
    ) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            for pid in photo_ids:
                await db.execute(
                    "INSERT OR REPLACE INTO duplicate_groups "
                    "(group_id, photo_id, similarity_score, detection_method) "
                    "VALUES (?, ?, ?, ?)",
                    [group_id, pid, similarity, method],
                )
            await db.commit()

    async def get_duplicate_groups(self) -> List[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """SELECT dg.group_id, dg.detection_method, dg.similarity_score,
                          p.id as photo_id, p.file_path, p.file_name, p.file_size,
                          p.width, p.height, p.taken_at, p.file_date, p.category
                   FROM duplicate_groups dg
                   JOIN photos p ON p.id = dg.photo_id
                   WHERE p.is_deleted = 0
                   ORDER BY dg.group_id, p.file_size DESC"""
            ) as cur:
                rows = await cur.fetchall()

        groups: Dict[str, Dict] = {}
        for row in rows:
            gid = row["group_id"]
            if gid not in groups:
                groups[gid] = {
                    "id": gid,
                    "method": row["detection_method"],
                    "similarity": row["similarity_score"],
                    "photos": [],
                }
            groups[gid]["photos"].append(
                {
                    "id": row["photo_id"],
                    "file_path": row["file_path"],
                    "file_name": row["file_name"],
                    "file_size": row["file_size"],
                    "width": row["width"],
                    "height": row["height"],
                    "taken_at": row["taken_at"],
                    "file_date": row["file_date"],
                    "category": row["category"],
                }
            )
        return [g for g in groups.values() if len(g["photos"]) > 1]

    # --------------------------------------------------------------- categories

    async def get_categories(self) -> List[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM categories ORDER BY name"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def create_category(
        self, name: str, color: str = "#6366f1", description: str = ""
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "INSERT INTO categories (name, color, description, created_at) "
                "VALUES (?, ?, ?, ?)",
                [name, color, description, datetime.now().isoformat()],
            )
            await db.commit()
            return cur.lastrowid  # type: ignore[return-value]

    async def delete_category(self, category_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT name FROM categories WHERE id = ?", [category_id]
            ) as cur:
                row = await cur.fetchone()
            if row:
                await db.execute(
                    "UPDATE photos SET category = 'uncategorized' WHERE category = ?",
                    [row[0]],
                )
            await db.execute("DELETE FROM categories WHERE id = ?", [category_id])
            await db.commit()

    # ------------------------------------------------------------ scan sessions

    async def create_scan_session(self, session_id: str, folder_path: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO scan_sessions (id, folder_path, started_at) VALUES (?, ?, ?)",
                [session_id, folder_path, datetime.now().isoformat()],
            )
            await db.commit()

    async def get_scan_session(self, session_id: str) -> Optional[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM scan_sessions WHERE id = ?", [session_id]
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None

    async def update_scan_session(self, session_id: str, **kwargs: Any) -> None:
        allowed = {"total_files", "indexed_files", "status", "completed_at"}
        filtered = {k: v for k, v in kwargs.items() if k in allowed}
        if not filtered:
            return
        set_clause = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [session_id]
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                f"UPDATE scan_sessions SET {set_clause} WHERE id = ?", values
            )
            await db.commit()

    # ----------------------------------------------------------- categorizer

    async def get_uncategorized_photos(self) -> List[Dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT id, file_path, file_name FROM photos "
                "WHERE category = 'uncategorized' AND is_deleted = 0"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def get_photos_by_category(
        self, category: str, source: Optional[str] = None
    ) -> List[Dict]:
        params: List[Any] = [category]
        cond = "category = ? AND is_deleted = 0"
        if source:
            cond += " AND source = ?"
            params.append(source)
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                f"SELECT id, file_path, file_name, file_size, source "
                f"FROM photos WHERE {cond} ORDER BY file_name",
                params,
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def get_adb_category_summary(self) -> List[Dict]:
        """Category summary for ADB photos only (including old ones without source='adb')."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                """SELECT category, COUNT(*) as count FROM photos
                   WHERE is_deleted = 0
                     AND (source = 'adb' OR (source = 'local' AND file_path LIKE '/%' AND file_path NOT LIKE '/Users/%' AND file_path NOT LIKE '/Volumes/%'))
                   GROUP BY category ORDER BY count DESC"""
            ) as cur:
                return [{"category": r[0], "count": r[1]} for r in await cur.fetchall()]

    async def update_photo_path(self, photo_id: str, new_path: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE photos SET file_path = ? WHERE id = ?", [new_path, photo_id]
            )
            await db.commit()

    async def get_all_photos_basic(self) -> List[Dict]:
        """Return all non-deleted photos with fields needed for search/display."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT id, file_path, file_name, file_size, category, source, "
                "COALESCE(taken_at, file_date) AS taken_at "
                "FROM photos WHERE is_deleted = 0 "
                "ORDER BY COALESCE(taken_at, file_date) DESC"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
