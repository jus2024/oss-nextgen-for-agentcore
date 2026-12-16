"""ウォームアップ。送り先は Transport で抽象化する（段階1は thread、段階2で async / sqs を追加）。"""
import os
import threading
import time
from typing import Callable, Protocol

from . import events
from .backends import get_backend


class Transport(Protocol):
    def submit(self, fn: Callable[[], None]) -> None: ...


class ThreadTransport:
    def submit(self, fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True).start()


class WarmupService:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport
        self.dedup_s = float(os.environ.get("WARMUP_DEDUP_MINUTES", "8")) * 60
        self.last_fire: float | None = None
        self.state = "none"  # none | running | done
        self._lock = threading.Lock()

    def fire(self, source: str) -> str:
        with self._lock:
            now = time.time()
            if self.last_fire is not None and now - self.last_fire < self.dedup_s:
                events.record("warmup_skipped", source=source)
                return "skipped"
            self.last_fire = now
            self.state = "running"
        events.record("warmup_start", source=source)

        def run() -> None:
            err = None
            try:
                get_backend().warmup()
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
            self.state = "done"
            events.record("warmup_done", source=source, error=err)

        self.transport.submit(run)
        return "started"


_service: WarmupService | None = None


def get_service() -> WarmupService:
    global _service
    if _service is None:
        _service = WarmupService(ThreadTransport())
    return _service
