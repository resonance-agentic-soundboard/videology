import base64
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parents[1]
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

# Ensure test imports never touch ./data in the repository tree
_TEST_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("DATA_DIR", _TEST_TMP.name)

if importlib.util.find_spec("dotenv") is None:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda *args, **kwargs: False)

HAS_PYDANTIC = importlib.util.find_spec("pydantic") is not None
HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None

from videology_app.cache import VideoCacheStore  # noqa: E402
from videology_app.telemetry import VideologyTelemetryStore, fmt_dur, fmt_size  # noqa: E402


class TestVideologyTelemetry(unittest.TestCase):
    def test_formatters(self) -> None:
        self.assertEqual(fmt_size(512), "512 B")
        self.assertEqual(fmt_size(2048), "2 KB")
        self.assertEqual(fmt_size(3 * 1024 * 1024), "3.0 MB")
        self.assertEqual(fmt_dur(0), "0s")
        self.assertEqual(fmt_dur(12.34), "12.3s")
        self.assertEqual(fmt_dur(125), "2m 05s")

    def test_telemetry_ring_buffer(self) -> None:
        store = VideologyTelemetryStore(max_events=5)
        for i in range(7):
            store.emit("probe", f"event {i}", "info", {"idx": i})
        recent = store.recent(limit=10)
        self.assertEqual(len(recent), 5)
        self.assertEqual(recent[0]["message"], "event 2")
        self.assertEqual(recent[-1]["category"], "PROBE")
        store.clear()
        self.assertEqual(store.recent(), [])


class TestVideologyCacheStore(unittest.TestCase):
    def test_record_list_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cache_dir = tmp_path / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            manifest = tmp_path / "videology_manifest.json"

            store = VideoCacheStore(cache_dir, manifest)
            canon_file = cache_dir / "canonical_abc12345678.mp3"
            canon_file.write_bytes(b"ID3test")
            store.record_canonical("abc12345678", "Sample Audio", 12.5, canon_file, media_type="audio")

            clip_file = cache_dir / "usr_clip1.mp3"
            clip_file.write_bytes(b"ID3clip")
            store.record_clip(
                sound_id="usr_clip1",
                canonical_id="abc12345678",
                title="Sample Clip",
                duration=4.0,
                filepath=clip_file,
                start_sec=1.0,
                end_sec=5.0,
                is_full=False,
            )

            items = store.list_items()
            self.assertEqual(len(items), 2)
            self.assertTrue(store.delete_item("usr_clip1.mp3"))
            self.assertEqual(len(store.list_items()), 1)
            removed = store.clear_all()
            self.assertEqual(removed, 1)
            self.assertEqual(store.list_items(), [])


@unittest.skipUnless(HAS_PYDANTIC, "pydantic is required to import videology_app.extractor")
class TestVideologyExtractorHelpers(unittest.TestCase):
    def test_url_and_resolution_parsing(self) -> None:
        from videology_app.extractor import extract_canonical_id, is_valid_url, parse_resolution

        self.assertEqual(parse_resolution("1080p"), (1080, "1080p"))
        self.assertEqual(parse_resolution("best"), (None, "best"))
        self.assertEqual(extract_canonical_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_canonical_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertFalse(is_valid_url("http://127.0.0.1:8080/test"))
        self.assertFalse(is_valid_url("ftp://example.com/file"))


def _collect_fastapi_route_paths(container, _visited=None) -> set[str]:
    if _visited is None:
        _visited = set()
    obj_id = id(container)
    if obj_id in _visited:
        return set()
    _visited.add(obj_id)

    routes = getattr(container, "routes", None)
    if routes is None:
        routes = getattr(getattr(container, "router", None), "routes", None)
    if routes is None:
        routes = getattr(getattr(container, "app", None), "routes", None)

    paths: set[str] = set()
    for route in routes or ():
        r_path = getattr(route, "path", None)
        sub_routes = getattr(route, "routes", None)
        if sub_routes is None:
            sub_routes = getattr(getattr(route, "router", None), "routes", None)
        if sub_routes is None:
            sub_routes = getattr(getattr(route, "app", None), "routes", None)

        if sub_routes is not None:
            prefix = r_path if (r_path and r_path != "/") else ""
            for sub_path in _collect_fastapi_route_paths(route, _visited):
                paths.add(f"{prefix}{sub_path}" if sub_path.startswith("/") else sub_path)
        if r_path:
            paths.add(r_path)
    return paths


@unittest.skipUnless(HAS_FASTAPI, "fastapi is required to verify HTTP route parity")
class TestVideologyRoutes(unittest.TestCase):
    def test_expected_routes_registered(self) -> None:
        added_uvicorn_stub = False
        if importlib.util.find_spec("uvicorn") is None and "uvicorn" not in sys.modules:
            sys.modules["uvicorn"] = types.SimpleNamespace(run=lambda *a, **kw: None)
            added_uvicorn_stub = True
        try:
            app_path = MODULE_ROOT / "app.py"
            spec = importlib.util.spec_from_file_location("_videology_entry", app_path)
            if spec is None or spec.loader is None:
                self.fail(f"Could not load videology entrypoint at {app_path}")
            videology_entry = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(videology_entry)
        finally:
            if added_uvicorn_stub:
                sys.modules.pop("uvicorn", None)

        paths = _collect_fastapi_route_paths(videology_entry.app)
        openapi_paths = set((videology_entry.app.openapi().get("paths") or {}).keys())
        all_paths = paths | openapi_paths
        expected = {
            "/api/health",
            "/api/probe",
            "/api/extract",
            "/api/youtube/import",
            "/api/cache",
            "/api/cache/{filename}",
            "/api/download/{filename}",
            "/api/logs",
            "/api/logs/stream",
        }
        self.assertTrue(
            expected.issubset(all_paths),
            f"Missing routes from {app_path}: {expected - all_paths} (found={sorted(p for p in all_paths if p)})",
        )


if __name__ == "__main__":
    unittest.main()
