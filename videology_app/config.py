import os
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv

load_dotenv()

PORT = int(os.getenv("VIDEOLOGY_PORT", "8445"))
DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
CACHE_DIR = DATA_DIR / "cache"
MANIFEST_PATH = DATA_DIR / "videology_manifest.json"

CACHE_DIR.mkdir(parents=True, exist_ok=True)

CONFIG: Dict[str, Any] = {
    "max_clip_duration_sec": float(os.getenv("MAX_CLIP_DURATION_SEC", "60.0")),
    "default_bitrate": os.getenv("DEFAULT_BITRATE", "128k"),
    "default_format": os.getenv("DEFAULT_FORMAT", "mp3"),
}
