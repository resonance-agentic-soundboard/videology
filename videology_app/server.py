import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from videology_app.cache import cache_store
from videology_app.config import CACHE_DIR, PORT
from videology_app.routes import router
from videology_app.telemetry import fmt_size, vlog

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    vlog.set_loop(asyncio.get_running_loop())
    items = cache_store.list_items()
    total_size = sum(item.get("sizeBytes", 0) for item in items)
    vlog.emit(
        "SYSTEM",
        f"Videology service started on :{PORT} (cache: {len(items)} items, {fmt_size(total_size)})",
        "INFO",
    )
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Resonance Videology Service",
        description="Dedicated YouTube & Media extraction, canonical caching, range-slicing and MP4 export API.",
        version="1.2.1",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_no_cache_header(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/data/cache"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    application.include_router(router)

    if CACHE_DIR.exists():
        application.mount("/data/cache", StaticFiles(directory=str(CACHE_DIR)), name="cache")

    web_dir = Path(__file__).resolve().parent.parent / "web"
    if web_dir.exists():
        application.mount("/", StaticFiles(directory=str(web_dir), html=True), name="web")

    return application
