import asyncio
import json
import logging
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from videology_app.cache import cache_store
from videology_app.config import CACHE_DIR, CONFIG, PORT
from videology_app.extractor import extract_media_sync, probe_media_sync
from videology_app.schemas import ConfigUpdateRequest, ExtractRequest, ProbeRequest
from videology_app.telemetry import vlog

logger = logging.getLogger("resonance-videology.routes")

router = APIRouter()


@router.get("/api/health")
async def health_check():
    items = cache_store.list_items()
    total_size = sum(item.get("sizeBytes", 0) for item in items)
    return {
        "status": "ok",
        "service": "videology",
        "port": PORT,
        "cachedItems": len(items),
        "totalSizeBytes": total_size,
        "config": CONFIG,
    }


@router.get("/api/logs")
async def get_videology_logs(limit: int = 500):
    return {"events": vlog.recent(limit)}


@router.post("/api/logs/clear")
async def clear_videology_logs():
    vlog.clear()
    vlog.emit("SYSTEM", "Videology log buffer cleared by operator", "INFO")
    return {"status": "cleared"}


@router.get("/api/logs/stream")
async def stream_videology_logs():
    q = vlog.subscribe()

    async def log_generator():
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            vlog.unsubscribe(q)

    return StreamingResponse(log_generator(), media_type="text/event-stream")


@router.post("/api/probe")
async def probe_media(req: ProbeRequest):
    try:
        return await asyncio.to_thread(probe_media_sync, req.url)
    except ValueError as exc:
        vlog.emit("PROBE", f"Invalid URL rejected: {exc}", "WARN")
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Probe failed")
        vlog.emit("PROBE", f"Probe failed: {exc}", "ERROR")
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/api/extract")
@router.post("/api/youtube/import")
async def extract_media(req: ExtractRequest):
    try:
        return await asyncio.to_thread(extract_media_sync, req)
    except ValueError as exc:
        vlog.emit("EXTRACT", f"Extraction rejected: {exc}", "WARN")
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Extraction failed")
        vlog.emit("EXTRACT", f"Extraction failed: {exc}", "ERROR")
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/api/cache")
async def get_cache_list():
    return {"items": cache_store.list_items()}


@router.get("/api/download/{filename}")
async def download_file(filename: str):
    safe_name = Path(filename).name
    file_path = CACHE_DIR / safe_name
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found in cache")

    item_title = safe_name
    for item in cache_store.manifest.values():
        if item.get("filename") == safe_name:
            item_title = item.get("title", safe_name)
            break

    clean_title = re.sub(r'[\\/*?:"<>|]', "", item_title).strip()
    ext = file_path.suffix
    download_filename = f"{clean_title}{ext}" if clean_title else safe_name

    media_type = "video/mp4" if ext == ".mp4" else ("audio/mpeg" if ext == ".mp3" else "application/octet-stream")
    return FileResponse(
        path=str(file_path),
        filename=download_filename,
        media_type=media_type,
    )


@router.delete("/api/cache/{filename}")
async def delete_cache_item(filename: str):
    deleted = cache_store.delete_item(filename)
    if not deleted:
        raise HTTPException(status_code=404, detail="Item not found")
    vlog.emit("CACHE", f"Deleted cached file '{filename}'", "INFO")
    return {"status": "deleted", "filename": filename}


@router.delete("/api/cache")
async def clear_cache():
    cleared = cache_store.clear_all()
    vlog.emit("CACHE", f"Cleared cache ({cleared} files removed)", "WARN")
    return {"status": "cleared", "deletedCount": cleared}


@router.get("/api/config")
async def get_config():
    return CONFIG


@router.post("/api/config")
async def update_config(req: ConfigUpdateRequest):
    if req.max_clip_duration_sec is not None:
        CONFIG["max_clip_duration_sec"] = max(5.0, min(300.0, req.max_clip_duration_sec))
    if req.default_bitrate is not None:
        CONFIG["default_bitrate"] = req.default_bitrate
    if req.default_format is not None:
        CONFIG["default_format"] = req.default_format
    vlog.emit(
        "SYSTEM",
        f"Updated limits (max={CONFIG['max_clip_duration_sec']}s, bitrate={CONFIG['default_bitrate']}, format={CONFIG['default_format']})",
        "INFO",
    )
    return {"status": "updated", "config": CONFIG}
