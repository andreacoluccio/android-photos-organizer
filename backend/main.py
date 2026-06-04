"""FastAPI application – Photos Organizer backend."""
import asyncio
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import aiofiles
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .ai_checker import AIChecker
from .categorizer import CAT_COLORS, guess_category_from_path
from .database import Database
from .duplicates import DuplicateDetector
from .organizer import Organizer
from .scanner import Scanner, SUPPORTED
from . import adb as _adb

# ── Paths ──────────────────────────────────────────────────────────────────────
ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / "data"
THUMBNAILS_DIR = DATA_DIR / "thumbnails"
DB_PATH = DATA_DIR / "photos.db"
FRONTEND_DIR = ROOT_DIR / "frontend"

DATA_DIR.mkdir(parents=True, exist_ok=True)
THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)

# ── Services ───────────────────────────────────────────────────────────────────
db = Database(DB_PATH)
ai = AIChecker()
scanner = Scanner(db, THUMBNAILS_DIR)
detector = DuplicateDetector(db, ai)
organizer = Organizer(db)

# Stores per-session cancel events and extra params
_scan_params: Dict[str, Dict] = {}  # session_id -> {cancel: Event, max_files: Optional[int]}

# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(title="Photos Organizer", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _startup() -> None:
    await db.init()


# ── Static files & root ────────────────────────────────────────────────────────
app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR / "static")),
    name="static",
)


@app.get("/", include_in_schema=False)
async def root():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


# ── Stats ──────────────────────────────────────────────────────────────────────
@app.get("/api/stats")
async def get_stats():
    return await db.get_stats()


# ── Photos ─────────────────────────────────────────────────────────────────────
@app.get("/api/photos")
async def list_photos(
    category: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "taken_at",
    sort_order: str = "DESC",
    limit: int = Query(default=60, le=200),
    offset: int = 0,
):
    photos = await db.get_photos(
        category=category,
        date_from=date_from,
        date_to=date_to,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    total = await db.count_photos(
        category=category, date_from=date_from, date_to=date_to, search=search
    )
    return {"photos": photos, "total": total, "limit": limit, "offset": offset}


@app.get("/api/photos/{photo_id}/thumbnail")
async def get_thumbnail(photo_id: str):
    # Validate ID is a hex string (no path traversal)
    if not all(c in "0123456789abcdef" for c in photo_id) or len(photo_id) != 32:
        raise HTTPException(400, "ID non valido")
    thumb = THUMBNAILS_DIR / f"{photo_id}.jpg"
    if not thumb.exists():
        raise HTTPException(404, "Thumbnail non trovata")
    return FileResponse(str(thumb), media_type="image/jpeg")


@app.get("/api/photos/{photo_id}/original")
async def get_original(photo_id: str):
    if not all(c in "0123456789abcdef" for c in photo_id) or len(photo_id) != 32:
        raise HTTPException(400, "ID non valido")
    photo = await db.get_photo_by_id(photo_id)
    if not photo:
        raise HTTPException(404, "Foto non trovata nel DB")
    file_path = Path(photo["file_path"])
    media_type = scanner.get_media_type(str(file_path))

    if file_path.exists():
        return FileResponse(str(file_path), media_type=media_type)

    # File not on local disk → try ADB pull
    if await _adb.is_device_connected():
        tmp = await _adb.pull_to_temp(str(file_path))
        if tmp and tmp.exists():
            # Stream and clean up
            async def _stream_and_delete():
                try:
                    async with aiofiles.open(str(tmp), "rb") as f:
                        while chunk := await f.read(65536):
                            yield chunk
                finally:
                    tmp.unlink(missing_ok=True)
            return StreamingResponse(_stream_and_delete(), media_type=media_type)

    raise HTTPException(404, "File non trovato su disco né via ADB")


class PhotoUpdate(BaseModel):
    category: Optional[str] = None
    tags: Optional[List[str]] = None


@app.patch("/api/photos/{photo_id}")
async def update_photo(photo_id: str, body: PhotoUpdate):
    updates: Dict[str, Any] = {}
    if body.category is not None:
        updates["category"] = body.category
    if body.tags is not None:
        updates["tags"] = json.dumps(body.tags)
    await db.update_photo(photo_id, updates)
    return {"ok": True}


class BulkDeleteRequest(BaseModel):
    ids: List[str]
    delete_from_disk: bool = False


@app.delete("/api/photos")
async def bulk_delete(body: BulkDeleteRequest):
    if not body.ids:
        raise HTTPException(400, "Nessun ID fornito")
    if len(body.ids) > 1000:
        raise HTTPException(400, "Troppi ID (max 1000 per richiesta)")

    deleted_disk = 0
    errors: List[str] = []

    if body.delete_from_disk:
        for pid in body.ids:
            photo = await db.get_photo_by_id(pid)
            if photo:
                try:
                    fp = photo["file_path"]
                    local = Path(fp)
                    # Use ADB if explicitly flagged OR if the local path doesn't exist
                    # (catches photos indexed before the 'source' column was added)
                    if photo.get("source") == "adb" or not local.exists():
                        ok = await _adb.delete_file(fp)
                        if ok:
                            deleted_disk += 1
                        else:
                            errors.append(f"{photo['file_name']}: adb rm fallito")
                    else:
                        local.unlink()
                        deleted_disk += 1
                    (THUMBNAILS_DIR / f"{pid}.jpg").unlink(missing_ok=True)
                except Exception as exc:
                    errors.append(f"{photo['file_name']}: {exc}")

    await db.delete_photos_from_db(body.ids)
    return {"deleted_db": len(body.ids), "deleted_disk": deleted_disk, "errors": errors}


class BulkCategorizeRequest(BaseModel):
    ids: List[str]
    category: str


@app.post("/api/photos/bulk-categorize")
async def bulk_categorize(body: BulkCategorizeRequest):
    # Auto-create category if it doesn't exist yet
    cats = await db.get_categories()
    if not any(c["name"] == body.category for c in cats):
        color = CAT_COLORS.get(body.category, "#6366f1")
        await db.create_category(body.category, color=color)
    for pid in body.ids:
        await db.update_photo(pid, {"category": body.category})
    return {"updated": len(body.ids)}


# ── Bulk move / copy photos to a local folder ─────────────────────────────────
class BulkMoveRequest(BaseModel):
    ids: List[str]
    target_folder: str
    operation: Literal["move", "copy"] = "copy"


@app.post("/api/photos/bulk-move")
async def bulk_move_photos(body: BulkMoveRequest):
    target = Path(body.target_folder.strip())
    if not target.is_absolute():
        raise HTTPException(400, "Percorso di destinazione non assoluto")
    target.mkdir(parents=True, exist_ok=True)

    done = 0
    errors: List[str] = []

    for pid in body.ids:
        photo = await db.get_photo_by_id(pid)
        if not photo:
            continue
        src = Path(photo["file_path"])
        if not src.exists():
            errors.append(f"{photo['file_name']}: file non trovato su disco")
            continue
        dst = target / src.name
        # Resolve name conflicts
        if dst.exists():
            n = 1
            while dst.exists():
                dst = target / f"{src.stem}_{n}{src.suffix}"
                n += 1
        try:
            if body.operation == "move":
                shutil.move(str(src), str(dst))
                await db.update_photo_path(pid, str(dst))
            else:
                shutil.copy2(str(src), str(dst))
            done += 1
        except Exception as exc:
            errors.append(f"{photo['file_name']}: {exc}")

    return {"done": done, "total": len(body.ids), "errors": errors}


# ── Photo search (SSE) ────────────────────────────────────────────────────────
_STOP_WORDS = {"foto", "di", "del", "della", "dei", "degli", "un", "una", "il",
               "la", "le", "lo", "gli", "con", "per", "in", "a", "e", "o",
               "che", "da", "su", "al", "ai", "alle", "una", "delle"}


class PhotoSearchRequest(BaseModel):
    query: str
    use_ai: bool = True


@app.post("/api/search/photos")
async def search_photos(body: PhotoSearchRequest):
    """SSE stream: search photos by text description, optionally using AI vision."""

    async def _stream():
        query = body.query.strip()
        if not query:
            yield f"data: {json.dumps({'type': 'complete', 'total': 0})}\n\n"
            return

        all_photos = await db.get_all_photos_basic()
        total = len(all_photos)
        yield f"data: {json.dumps({'type': 'start', 'total': total})}\n\n"

        keywords = [w for w in query.lower().split() if w not in _STOP_WORDS] or query.lower().split()
        found = 0
        ai_available = body.use_ai and await ai.is_available()

        for i, photo in enumerate(all_photos):
            matched = False

            # 1. Fast text match: filename, path, category
            haystack = (
                photo["file_name"].lower() + " "
                + photo["file_path"].lower() + " "
                + (photo.get("category") or "").lower()
            )
            if any(kw in haystack for kw in keywords):
                matched = True

            # 2. AI vision fallback
            if not matched and ai_available:
                thumb = THUMBNAILS_DIR / f"{photo['id']}.jpg"
                if thumb.exists():
                    matched = await ai.matches_query(str(thumb), query)

            if matched:
                found += 1
                yield f"data: {json.dumps({'type': 'match', 'photo': photo})}\n\n"

            if i % 5 == 0:
                yield f"data: {json.dumps({'type': 'progress', 'current': i + 1, 'total': total, 'found': found})}\n\n"
                await asyncio.sleep(0)

        yield f"data: {json.dumps({'type': 'complete', 'total': found})}\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Scan ───────────────────────────────────────────────────────────────────────
class ScanStartRequest(BaseModel):
    folder_path: str
    max_files: Optional[int] = None


@app.post("/api/scan/start")
async def scan_start(body: ScanStartRequest):
    folder = Path(body.folder_path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(400, f"Cartella non trovata: {body.folder_path}")
    session_id = uuid.uuid4().hex
    await db.create_scan_session(session_id, str(folder))
    _scan_params[session_id] = {"cancel": asyncio.Event(), "max_files": body.max_files}
    return {"session_id": session_id}


@app.get("/api/scan/{session_id}/stream")
async def scan_stream(session_id: str):
    session = await db.get_scan_session(session_id)
    if not session:
        raise HTTPException(404, "Sessione non trovata")
    params = _scan_params.get(session_id, {})
    cancel_event = params.get("cancel")
    max_files = params.get("max_files")

    async def _generate():
        try:
            async for event in scanner.scan_folder(
                session["folder_path"], session_id,
                max_files=max_files, cancel_event=cancel_event,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            _scan_params.pop(session_id, None)

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/scan/{session_id}/cancel")
async def cancel_scan(session_id: str):
    params = _scan_params.get(session_id)
    if params and params.get("cancel"):
        params["cancel"].set()
    return {"ok": True}


# ── ADB ────────────────────────────────────────────────────────────────────────
@app.get("/api/adb/status")
async def adb_status():
    adb_path = _adb.find_adb()
    if not adb_path:
        return {"available": False, "adb_path": None, "devices": []}
    devices = await _adb.get_devices()
    return {"available": True, "adb_path": adb_path, "devices": devices}


class AdbScanRequest(BaseModel):
    remote_dir: str = "/sdcard/DCIM"
    max_files: Optional[int] = None


@app.post("/api/adb/scan/start")
async def adb_scan_start(body: AdbScanRequest):
    if not await _adb.is_device_connected():
        raise HTTPException(400, "Nessun dispositivo ADB connesso")
    session_id = uuid.uuid4().hex
    await db.create_scan_session(session_id, f"adb:{body.remote_dir}")
    _scan_params[session_id] = {"cancel": asyncio.Event(), "max_files": body.max_files}
    return {"session_id": session_id}


@app.get("/api/adb/scan/{session_id}/stream")
async def adb_scan_stream(session_id: str):
    session = await db.get_scan_session(session_id)
    if not session:
        raise HTTPException(404, "Sessione non trovata")
    remote_dir = session["folder_path"].removeprefix("adb:")
    params = _scan_params.get(session_id, {})
    cancel_event = params.get("cancel")
    max_files = params.get("max_files")

    async def _generate():
        try:
            async for event in scanner.scan_adb(
                remote_dir, session_id,
                max_files=max_files, cancel_event=cancel_event,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            _scan_params.pop(session_id, None)

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/adb/scan/{session_id}/cancel")
async def cancel_adb_scan(session_id: str):
    params = _scan_params.get(session_id)
    if params and params.get("cancel"):
        params["cancel"].set()
    return {"ok": True}


# ── Duplicates ─────────────────────────────────────────────────────────────────
class DuplicateDetectRequest(BaseModel):
    use_ai: bool = False


@app.post("/api/duplicates/detect")
async def detect_duplicates_stream(body: DuplicateDetectRequest):
    async def _generate():
        async for event in detector.detect(use_ai=body.use_ai):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/duplicates")
async def get_duplicates():
    groups = await db.get_duplicate_groups()
    return {"groups": groups, "total": len(groups)}


class ResolveRequest(BaseModel):
    group_id: str
    keep_id: str  # ID of the photo to keep; delete the rest
    delete_from_disk: bool = False


@app.post("/api/duplicates/resolve")
async def resolve_duplicate(body: ResolveRequest):
    groups = await db.get_duplicate_groups()
    group = next((g for g in groups if g["id"] == body.group_id), None)
    if not group:
        raise HTTPException(404, "Gruppo non trovato")

    to_delete = [p["id"] for p in group["photos"] if p["id"] != body.keep_id]
    if not to_delete:
        return {"deleted": 0}

    if body.delete_from_disk:
        for pid in to_delete:
            photo = await db.get_photo_by_id(pid)
            if photo:
                fp = photo["file_path"]
                local = Path(fp)
                if photo.get("source") == "adb" or not local.exists():
                    await _adb.delete_file(fp)
                else:
                    local.unlink(missing_ok=True)
                (THUMBNAILS_DIR / f"{pid}.jpg").unlink(missing_ok=True)

    await db.delete_photos_from_db(to_delete)
    return {"deleted": len(to_delete)}


# ── Organizer ──────────────────────────────────────────────────────────────────
class OrganizePreviewRequest(BaseModel):
    target_folder: str
    mode: str = "year-month"
    category: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None


@app.post("/api/organize/preview")
async def organize_preview(body: OrganizePreviewRequest):
    result = await organizer.preview(
        body.target_folder, body.mode, body.category, body.date_from, body.date_to
    )
    # Return only first 200 entries in preview to keep response small
    result["moves"] = result["moves"][:200]
    return result


class OrganizeExecuteRequest(BaseModel):
    target_folder: str
    mode: str = "year-month"
    operation: Literal["move", "copy"] = "copy"
    category: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None


@app.post("/api/organize/execute")
async def organize_execute(body: OrganizeExecuteRequest):
    return await organizer.execute(
        body.target_folder,
        body.mode,
        body.operation,
        body.category,
        body.date_from,
        body.date_to,
    )


# ── Categories ─────────────────────────────────────────────────────────────────
@app.get("/api/categories")
async def list_categories():
    cats = await db.get_categories()
    return {"categories": cats}


class CategoryCreate(BaseModel):
    name: str
    color: str = "#6366f1"
    description: str = ""


@app.post("/api/categories", status_code=201)
async def create_category(body: CategoryCreate):
    # Sanitise name
    name = body.name.strip()[:64]
    if not name:
        raise HTTPException(400, "Nome vuoto")
    cat_id = await db.create_category(name, body.color, body.description)
    return {"id": cat_id, "name": name, "color": body.color}


@app.delete("/api/categories/{category_id}")
async def delete_category(category_id: int):
    await db.delete_category(category_id)
    return {"ok": True}


# ── Folder picker (macOS native dialog) ──────────────────────────────────────────
@app.get("/api/pick-folder")
async def pick_folder():
    """Open a native macOS folder picker and return the selected path."""
    def _run():
        result = subprocess.run(
            ["osascript", "-e",
             'POSIX path of (choose folder with prompt "Seleziona la cartella delle foto")'],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0:
            return result.stdout.strip().rstrip("/")
        return None

    try:
        path = await asyncio.to_thread(_run)
    except Exception:
        path = None
    return {"path": path}


# ── ADB directory listing (for device folder browser) ────────────────────────
@app.get("/api/adb/ls")
async def adb_ls(path: str = Query(default="/sdcard")):
    """List subdirectories of a path on the connected ADB device."""
    adb_bin = _adb.find_adb() or "adb"

    def _run():
        # ls -p appends '/' to directories — fast single call
        result = subprocess.run(
            [adb_bin, "shell", f"ls -p '{path}'"],
            capture_output=True, text=True, timeout=15,
        )
        dirs = []
        for entry in result.stdout.splitlines():
            entry = entry.strip()
            if entry.endswith("/") and "Permission denied" not in entry:
                dirs.append(entry.rstrip("/"))
        return dirs

    try:
        dirs = await asyncio.to_thread(_run)
        return {"dirs": sorted(dirs), "path": path}
    except Exception as e:
        return {"dirs": [], "path": path, "error": str(e)}


# ── AI ─────────────────────────────────────────────────────────────────────────
@app.get("/api/ai/status")
async def ai_status():
    available = await ai.is_available()
    return {"available": available, "model": ai.model}


class AIDescribeRequest(BaseModel):
    photo_id: str


@app.post("/api/ai/describe")
async def ai_describe(body: AIDescribeRequest):
    photo = await db.get_photo_by_id(body.photo_id)
    if not photo:
        raise HTTPException(404, "Foto non trovata")
    desc = await ai.describe_photo(photo["file_path"])
    return {"description": desc}


class AISuggestCategoryRequest(BaseModel):
    photo_id: str


@app.post("/api/ai/suggest-category")
async def ai_suggest_category(body: AISuggestCategoryRequest):
    photo = await db.get_photo_by_id(body.photo_id)
    if not photo:
        raise HTTPException(404, "Foto non trovata")
    cats = await db.get_categories()
    names = [c["name"] for c in cats]
    suggestion = await ai.suggest_category(photo["file_path"], names)
    return {"suggestion": suggestion}


# ── Auto-categorize (SSE) ──────────────────────────────────────────────────────
@app.post("/api/ai/auto-categorize")
async def auto_categorize():
    """Batch-categorize all uncategorized photos (rules first, then AI)."""

    async def _stream():
        photos = await db.get_uncategorized_photos()
        total = len(photos)
        if total == 0:
            yield f"data: {json.dumps({'type': 'complete', 'updated': 0, 'total': 0})}\n\n"
            return

        yield f"data: {json.dumps({'type': 'start', 'total': total})}\n\n"

        ai_available = await ai.is_available()
        cats = await db.get_categories()
        known_cats: set[str] = {c["name"] for c in cats}
        cat_names: list[str] = [c["name"] for c in cats]
        updated = 0

        for i, photo in enumerate(photos):
            cat: Optional[str] = None

            # 1. Rule-based (fast, no network)
            cat = guess_category_from_path(photo["file_path"])

            # 2. AI fallback using local thumbnail
            if cat is None and ai_available:
                thumb = THUMBNAILS_DIR / f"{photo['id']}.jpg"
                if thumb.exists():
                    cat = await ai.suggest_category(str(thumb), cat_names)

            if cat:
                # Auto-create category if needed
                if cat not in known_cats:
                    color = CAT_COLORS.get(cat, "#6366f1")
                    await db.create_category(cat, color=color)
                    known_cats.add(cat)
                    cat_names.append(cat)
                await db.update_photo(photo["id"], {"category": cat})
                updated += 1

            yield f"data: {json.dumps({'type': 'progress', 'current': i + 1, 'total': total, 'file': photo['file_name'], 'category': cat})}\n\n"

            if i % 10 == 0:
                await asyncio.sleep(0)

        yield f"data: {json.dumps({'type': 'complete', 'updated': updated, 'total': total})}\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── ADB Organizer ──────────────────────────────────────────────────────────────
@app.get("/api/adb/organize/categories")
async def adb_org_categories():
    """Categories that have ADB photos, with counts."""
    summary = await db.get_adb_category_summary()
    return {"categories": summary}


class ADBOrgExecuteRequest(BaseModel):
    category: str
    destination: str          # remote destination directory on device
    operation: Literal["move", "copy"] = "copy"


@app.post("/api/adb/organize/execute")
async def adb_org_execute(body: ADBOrgExecuteRequest):
    """SSE stream: copy or move ADB photos of a given category on the device."""
    if not body.destination.strip():
        raise HTTPException(400, "Cartella di destinazione mancante")

    async def _stream():
        # Get ADB photos in this category (new + legacy records)
        photos = await db.get_photos_by_category(body.category, source="adb")
        if not photos:
            # Also include old records (source='local') whose paths don't exist locally
            all_cat = await db.get_photos_by_category(body.category)
            photos = [p for p in all_cat if not Path(p["file_path"]).exists()]

        total = len(photos)
        if total == 0:
            yield f"data: {json.dumps({'type': 'complete', 'moved': 0, 'errors': 0})}\n\n"
            return

        yield f"data: {json.dumps({'type': 'start', 'total': total})}\n\n"

        dst_dir = body.destination.rstrip("/")
        await _adb.mkdir_p(dst_dir)

        moved = 0
        errors = 0
        for i, photo in enumerate(photos):
            src = photo["file_path"]
            dst = f"{dst_dir}/{Path(src).name}"
            if body.operation == "move":
                ok = await _adb.move_file(src, dst)
                if ok:
                    await db.update_photo_path(photo["id"], dst)
                    moved += 1
                else:
                    errors += 1
            else:
                ok = await _adb.copy_file(src, dst)
                if ok:
                    moved += 1
                else:
                    errors += 1

            yield f"data: {json.dumps({'type': 'progress', 'current': i + 1, 'total': total, 'file': Path(src).name, 'ok': ok})}\n\n"

        yield f"data: {json.dumps({'type': 'complete', 'moved': moved, 'errors': errors})}\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
