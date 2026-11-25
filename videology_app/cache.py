import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from videology_app.config import CACHE_DIR, MANIFEST_PATH

logger = logging.getLogger("resonance-videology.cache")


class VideoCacheStore:
    def __init__(self, cache_dir: Path, manifest_path: Path):
        self.cache_dir = cache_dir
        self.manifest_path = manifest_path
        self.manifest: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Could not read videology manifest, starting fresh: %s", exc)
        return {}

    def _save(self) -> None:
        try:
            self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
            self.manifest_path.write_text(
                json.dumps(self.manifest, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("Could not persist videology manifest: %s", exc)

    def record_canonical(
        self,
        canonical_id: str,
        title: str,
        duration: float,
        filepath: Path,
        media_type: str = "audio",
        variant: str = "",
    ) -> None:
        ext = filepath.suffix.lstrip(".").lower()
        key = f"canon_{canonical_id}_{ext}_{variant}" if variant else f"canon_{canonical_id}_{ext}"
        self.manifest[key] = {
            "type": "canonical",
            "canonicalId": canonical_id,
            "title": title,
            "duration": duration,
            "filename": filepath.name,
            "format": ext,
            "mediaType": media_type,
            "resolution": variant or None,
            "sizeBytes": filepath.stat().st_size if filepath.exists() else 0,
            "createdAt": time.time(),
        }
        self._save()

    def record_clip(
        self,
        sound_id: str,
        canonical_id: str,
        title: str,
        duration: float,
        filepath: Path,
        start_sec: Optional[float] = None,
        end_sec: Optional[float] = None,
        is_full: bool = False,
    ) -> None:
        ext = filepath.suffix.lstrip(".").lower()
        media_type = "video" if ext == "mp4" else "audio"
        self.manifest[f"clip_{sound_id}"] = {
            "type": "clip",
            "soundId": sound_id,
            "canonicalId": canonical_id,
            "title": title,
            "duration": duration,
            "startSec": start_sec,
            "endSec": end_sec,
            "isFull": is_full,
            "filename": filepath.name,
            "format": ext,
            "mediaType": media_type,
            "sizeBytes": filepath.stat().st_size if filepath.exists() else 0,
            "createdAt": time.time(),
        }
        self._save()

    def list_items(self) -> List[Dict[str, Any]]:
        items = []
        for key, info in list(self.manifest.items()):
            file = self.cache_dir / info.get("filename", "")
            if file.exists():
                info["sizeBytes"] = file.stat().st_size
                ext = file.suffix.lstrip(".").lower()
                if "format" not in info:
                    info["format"] = ext
                if "mediaType" not in info:
                    info["mediaType"] = "video" if ext == "mp4" else "audio"
                items.append(info)
            else:
                self.manifest.pop(key, None)
        self._save()
        items.sort(key=lambda x: x.get("createdAt", 0), reverse=True)
        return items

    def delete_item(self, filename: str) -> bool:
        deleted = False
        target = self.cache_dir / filename
        if target.exists() and not target.is_dir():
            try:
                target.unlink()
                deleted = True
            except Exception as e:
                logger.error("Failed to delete file %s: %s", filename, e)

        keys_to_remove = [k for k, v in self.manifest.items() if v.get("filename") == filename]
        for k in keys_to_remove:
            self.manifest.pop(k, None)
            deleted = True
        self._save()
        return deleted

    def clear_all(self) -> int:
        count = 0
        if self.cache_dir.exists():
            for p in self.cache_dir.iterdir():
                if p.is_file():
                    try:
                        p.unlink()
                        count += 1
                    except Exception:
                        pass
        self.manifest.clear()
        self._save()
        return count


cache_store = VideoCacheStore(CACHE_DIR, MANIFEST_PATH)
