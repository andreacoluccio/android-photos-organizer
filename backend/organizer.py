"""Reorganize photos into a date-based folder hierarchy."""
import asyncio
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional


def _parse_date(taken_at: Optional[str], file_date: Optional[str]) -> Optional[datetime]:
    for ds in (taken_at, file_date):
        if ds:
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d"):
                try:
                    return datetime.strptime(ds[:19], fmt[:len(ds[:19])])
                except ValueError:
                    pass
    return None


def _build_target_path(
    file_name: str,
    dt: datetime,
    target_root: Path,
    mode: str,
) -> Path:
    if mode == "year":
        return target_root / str(dt.year) / file_name
    if mode == "year-month":
        return target_root / str(dt.year) / f"{dt.month:02d}" / file_name
    # default: year-month-day
    return (
        target_root
        / str(dt.year)
        / f"{dt.month:02d}"
        / f"{dt.day:02d}"
        / file_name
    )


class Organizer:
    def __init__(self, db: Any):
        self.db = db

    async def preview(
        self,
        target_folder: str,
        mode: str = "year-month",
        category: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict:
        """Return a preview of what would be moved/copied (no disk changes)."""
        photos = await self.db.get_photos(
            category=category,
            date_from=date_from,
            date_to=date_to,
            limit=10_000,
            offset=0,
        )
        target_root = Path(target_folder)
        moves: List[Dict] = []
        skipped = 0

        for p in photos:
            dt = _parse_date(p.get("taken_at"), p.get("file_date"))
            if not dt:
                skipped += 1
                continue
            dest = _build_target_path(p["file_name"], dt, target_root, mode)
            moves.append(
                {
                    "id": p["id"],
                    "from": p["file_path"],
                    "to": str(dest),
                    "file_name": p["file_name"],
                    "date": dt.strftime("%Y-%m-%d"),
                }
            )

        return {"moves": moves, "total": len(moves), "skipped": skipped}

    async def execute(
        self,
        target_folder: str,
        mode: str = "year-month",
        operation: Literal["move", "copy"] = "copy",
        category: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict:
        """Actually move or copy photos. Returns counts of successes and errors."""
        preview = await self.preview(
            target_folder, mode, category, date_from, date_to
        )
        moves = preview["moves"]

        done = 0
        errors: List[Dict] = []

        for i, m in enumerate(moves):
            src = Path(m["from"])
            dest = Path(m["to"])
            try:
                if not src.exists():
                    raise FileNotFoundError(f"Sorgente non trovata: {src}")

                # Handle name conflicts
                if dest.exists():
                    stem = dest.stem
                    suffix = dest.suffix
                    counter = 1
                    while dest.exists():
                        dest = dest.parent / f"{stem}_{counter}{suffix}"
                        counter += 1

                dest.parent.mkdir(parents=True, exist_ok=True)

                if operation == "move":
                    shutil.move(str(src), str(dest))
                    # Update DB path
                    photo = await self.db.get_photo_by_path(str(src))
                    if photo:
                        async with __import__("aiosqlite").connect(self.db.db_path) as db:
                            await db.execute(
                                "UPDATE photos SET file_path = ? WHERE id = ?",
                                [str(dest), photo["id"]],
                            )
                            await db.commit()
                else:
                    shutil.copy2(str(src), str(dest))

                done += 1
            except Exception as exc:
                errors.append({"file": m["file_name"], "error": str(exc)})

            if i % 10 == 0:
                await asyncio.sleep(0)

        return {
            "operation": operation,
            "done": done,
            "errors": errors,
            "total": len(moves),
        }
