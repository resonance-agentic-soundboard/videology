import asyncio
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Set


def fmt_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.0f} KB"
    return f"{size_bytes} B"


def fmt_dur(sec: float) -> str:
    if not sec or sec <= 0:
        return "0s"
    if sec >= 60:
        m = int(sec // 60)
        s = int(sec % 60)
        return f"{m}m {s:02d}s"
    return f"{sec:.1f}s"


class VideologyTelemetryStore:
    """Thread-safe structured log ring buffer with async SSE fan-out for Videology."""

    def __init__(self, max_events: int = 2000) -> None:
        self._lock = threading.Lock()
        self._events: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        self._counter: int = 0
        self._subscribers: Set[asyncio.Queue] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @staticmethod
    def _push_ring(q: asyncio.Queue, ev: Dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            pass

    def emit(
        self,
        category: str,
        message: str,
        level: str = "INFO",
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            self._counter += 1
            ev: Dict[str, Any] = {
                "id": self._counter,
                "ts": time.time(),
                "level": level.upper(),
                "category": category.upper(),
                "message": message,
                "meta": meta,
            }
            self._events.append(ev)
            subs = list(self._subscribers)

        if self._loop and subs:
            for q in subs:
                try:
                    self._loop.call_soon_threadsafe(self._push_ring, q, ev)
                except Exception:
                    pass
        return ev

    def recent(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._events)
        return items[-max(1, min(limit, 2000)):]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)


vlog = VideologyTelemetryStore()
