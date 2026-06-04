"""Photo folder scanner: extracts metadata, hashes, and generates thumbnails."""
import asyncio
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, Optional

from . import adb as _adb

import imagehash
from PIL import Image, ExifTags

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    _HEIF = True
except ImportError:
    _HEIF = False

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif"}
if _HEIF:
    SUPPORTED.update({".heic", ".heif"})

MEDIA_TYPES: Dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".heic": "image/heic",
    ".heif": "image/heic",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".bmp": "image/bmp",
}


def _to_degrees(value: Any) -> float:
    d, m, s = value
    return float(d) + float(m) / 60.0 + float(s) / 3600.0


def _extract_exif(img: Image.Image) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    try:
        raw = img._getexif()  # type: ignore[attr-defined]
        if not raw:
            return result
        exif = {ExifTags.TAGS.get(k, k): v for k, v in raw.items()}

        for field in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
            if field in exif and exif[field]:
                try:
                    dt = datetime.strptime(str(exif[field]), "%Y:%m:%d %H:%M:%S")
                    result["taken_at"] = dt.isoformat()
                    break
                except (ValueError, TypeError):
                    pass

        if "Make" in exif:
            result["camera_make"] = str(exif["Make"]).strip("\x00").strip()
        if "Model" in exif:
            result["camera_model"] = str(exif["Model"]).strip("\x00").strip()

        gps_info = exif.get("GPSInfo")
        if gps_info:
            gps = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps_info.items()}
            keys = ("GPSLatitude", "GPSLatitudeRef", "GPSLongitude", "GPSLongitudeRef")
            if all(k in gps for k in keys):
                lat = _to_degrees(gps["GPSLatitude"])
                lon = _to_degrees(gps["GPSLongitude"])
                if gps["GPSLatitudeRef"] == "S":
                    lat = -lat
                if gps["GPSLongitudeRef"] == "W":
                    lon = -lon
                result["latitude"] = round(lat, 6)
                result["longitude"] = round(lon, 6)
    except Exception:
        pass
    return result


def _md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _photo_id(file_path: Path) -> str:
    """Stable ID: MD5 of the absolute file path."""
    return hashlib.md5(str(file_path).encode()).hexdigest()


def _make_thumbnail(img: Image.Image, thumb_path: Path, size: int = 320) -> None:
    if thumb_path.exists():
        return
    thumb = img.copy()
    thumb.thumbnail((size, size), Image.Resampling.LANCZOS)
    if thumb.mode not in ("RGB", "L"):
        thumb = thumb.convert("RGB")
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    thumb.save(str(thumb_path), "JPEG", quality=82, optimize=True)


class Scanner:
    def __init__(self, db: Any, thumbnails_dir: Path):
        self.db = db
        self.thumbnails_dir = thumbnails_dir
        self.thumbnails_dir.mkdir(parents=True, exist_ok=True)

    def thumbnail_path(self, photo_id: str) -> Path:
        return self.thumbnails_dir / f"{photo_id}.jpg"

    async def scan_folder(
        self,
        folder_path: str,
        session_id: str,
        max_files: Optional[int] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> AsyncGenerator[Dict, None]:
        folder = Path(folder_path)
        if not folder.exists() or not folder.is_dir():
            yield {"type": "error", "message": f"Cartella non trovata: {folder_path}"}
            return

        # Collect all supported image files
        all_files: list[Path] = []
        for ext in SUPPORTED:
            all_files.extend(folder.rglob(f"*{ext}"))
            all_files.extend(folder.rglob(f"*{ext.upper()}"))
        # Deduplicate (case-insensitive glob may produce duplicates)
        seen: set[str] = set()
        unique: list[Path] = []
        for p in all_files:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                unique.append(p)
        all_files = sorted(unique)
        if max_files and max_files > 0:
            all_files = all_files[:max_files]
        total = len(all_files)

        await self.db.update_scan_session(session_id, total_files=total)
        yield {"type": "start", "total": total, "session_id": session_id}

        indexed = 0
        for i, file_path in enumerate(all_files):
            if cancel_event and cancel_event.is_set():
                yield {"type": "cancelled", "indexed": indexed}
                return
            try:
                existing = await self.db.get_photo_by_path(str(file_path))
                if existing:
                    yield {
                        "type": "progress",
                        "current": i + 1,
                        "total": total,
                        "file": file_path.name,
                        "skipped": True,
                    }
                    continue

                stat = file_path.stat()
                with Image.open(str(file_path)) as img:
                    width, height = img.size
                    exif = _extract_exif(img)
                    pid = _photo_id(file_path)
                    _make_thumbnail(img, self.thumbnail_path(pid))

                content_md5 = _md5_file(file_path)
                try:
                    with Image.open(str(file_path)) as img2:
                        ph = str(imagehash.phash(img2))
                        dh = str(imagehash.dhash(img2))
                except Exception:
                    ph = None
                    dh = None

                photo = {
                    "id": pid,
                    "file_path": str(file_path),
                    "file_name": file_path.name,
                    "file_size": stat.st_size,
                    "width": width,
                    "height": height,
                    "taken_at": exif.get("taken_at"),
                    "file_date": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    "camera_make": exif.get("camera_make"),
                    "camera_model": exif.get("camera_model"),
                    "latitude": exif.get("latitude"),
                    "longitude": exif.get("longitude"),
                    "md5": content_md5,
                    "phash": ph,
                    "dhash": dh,
                    "category": "uncategorized",
                    "tags": "[]",
                    "is_deleted": 0,
                    "indexed_at": datetime.now().isoformat(),
                    "source": "local",
                }
                await self.db.upsert_photo(photo)
                indexed += 1

                yield {
                    "type": "progress",
                    "current": i + 1,
                    "total": total,
                    "file": file_path.name,
                    "skipped": False,
                }

            except Exception as exc:
                yield {
                    "type": "warning",
                    "current": i + 1,
                    "total": total,
                    "file": file_path.name,
                    "error": str(exc),
                }

            # Yield control periodically
            if i % 5 == 0:
                await asyncio.sleep(0)

        await self.db.update_scan_session(
            session_id,
            status="completed",
            completed_at=datetime.now().isoformat(),
            indexed_files=indexed,
        )
        yield {"type": "complete", "total": total, "indexed": indexed, "session_id": session_id}

    def get_media_type(self, file_path: str) -> str:
        suffix = Path(file_path).suffix.lower()
        return MEDIA_TYPES.get(suffix, "application/octet-stream")

    async def scan_adb(
        self,
        remote_dir: str,
        session_id: str,
        max_files: Optional[int] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> AsyncGenerator[Dict, None]:
        """
        Scan an Android device via ADB.
        For each file: pull to temp → process (EXIF, hash, thumbnail) → delete temp.
        The stored file_path is the remote device path (e.g. /sdcard/DCIM/Camera/IMG.jpg).
        """
        connected = await _adb.is_device_connected()
        if not connected:
            yield {"type": "error", "message": "Nessun dispositivo ADB connesso"}
            return

        yield {"type": "phase", "label": "Recupero lista file dal dispositivo…"}
        remote_files = await _adb.list_photos(remote_dir)
        total = len(remote_files)
        if total == 0:
            yield {"type": "error", "message": f"Nessuna foto trovata in {remote_dir}"}
            return

        if max_files and max_files > 0:
            remote_files = remote_files[:max_files]
        total = len(remote_files)
        await self.db.update_scan_session(session_id, total_files=total)
        yield {"type": "start", "total": total, "session_id": session_id}

        indexed = 0
        for i, remote_path in enumerate(remote_files):
            if cancel_event and cancel_event.is_set():
                yield {"type": "cancelled", "indexed": indexed}
                return
            tmp: Optional[Path] = None
            try:
                # Skip if already indexed by this remote path
                existing = await self.db.get_photo_by_path(remote_path)
                if existing:
                    yield {
                        "type": "progress",
                        "current": i + 1,
                        "total": total,
                        "file": Path(remote_path).name,
                        "skipped": True,
                    }
                    continue

                # Pull from device
                tmp = await _adb.pull_to_temp(remote_path)
                if tmp is None:
                    yield {
                        "type": "warning",
                        "current": i + 1,
                        "total": total,
                        "file": Path(remote_path).name,
                        "error": "Pull ADB fallito",
                    }
                    continue

                stat = tmp.stat()
                with Image.open(str(tmp)) as img:
                    width, height = img.size
                    exif = _extract_exif(img)
                    # ID is based on remote path for ADB scans
                    pid = hashlib.md5(remote_path.encode()).hexdigest()
                    _make_thumbnail(img, self.thumbnail_path(pid))

                content_md5 = _md5_file(tmp)
                try:
                    with Image.open(str(tmp)) as img2:
                        ph = str(imagehash.phash(img2))
                        dh = str(imagehash.dhash(img2))
                except Exception:
                    ph = None
                    dh = None

                photo = {
                    "id": pid,
                    "file_path": remote_path,  # store remote path
                    "file_name": Path(remote_path).name,
                    "file_size": stat.st_size,
                    "width": width,
                    "height": height,
                    "taken_at": exif.get("taken_at"),
                    "file_date": datetime.now().isoformat(),
                    "camera_make": exif.get("camera_make"),
                    "camera_model": exif.get("camera_model"),
                    "latitude": exif.get("latitude"),
                    "longitude": exif.get("longitude"),
                    "md5": content_md5,
                    "phash": ph,
                    "dhash": dh,
                    "category": "uncategorized",
                    "tags": "[]",
                    "is_deleted": 0,
                    "indexed_at": datetime.now().isoformat(),
                    "source": "adb",
                }
                await self.db.upsert_photo(photo)
                indexed += 1

                yield {
                    "type": "progress",
                    "current": i + 1,
                    "total": total,
                    "file": Path(remote_path).name,
                    "skipped": False,
                }

            except Exception as exc:
                yield {
                    "type": "warning",
                    "current": i + 1,
                    "total": total,
                    "file": Path(remote_path).name,
                    "error": str(exc),
                }
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

            if i % 5 == 0:
                await asyncio.sleep(0)

        await self.db.update_scan_session(
            session_id,
            status="completed",
            completed_at=datetime.now().isoformat(),
            indexed_files=indexed,
        )
        yield {"type": "complete", "total": total, "indexed": indexed, "session_id": session_id}
