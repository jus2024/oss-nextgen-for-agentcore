"""ウォームアップ。送り先は WARMUP_TRANSPORT=async|sqs で抽象化する。

- async: AgentCore の非同期タスク（add_async_task / complete_async_task）。実行中は /ping が HealthyBusy を返す。
- thread: タスク登録なしのスレッド（ローカル比較用。応答後に microVM が止まりうる）。
- sqs: SQS → Lambda（案 2）。案 1 が不安定と分かった場合のみ実装する。
"""
import os
import threading
import time
from collections.abc import Callable
from typing import Protocol

from . import events
from .backends import get_backend

Job = Callable[[], None]


class Transport(Protocol):
    name: str

    def submit(self, job: Job) -> None: ...


class ThreadTransport:
    name = "thread"

    def submit(self, job: Job) -> None:
        threading.Thread(target=job, daemon=True).start()


class AsyncTaskTransport:
    """AgentCore の非同期タスクとして実行する。ハンドラ内ではブロックしない（別スレッド）。"""

    name = "async"

    def __init__(self, core_app) -> None:
        self.core = core_app

    def submit(self, job: Job) -> None:
        task_id = self.core.add_async_task("kb_warmup")

        def run() -> None:
            try:
                job()
            finally:
                self.core.complete_async_task(task_id)

        threading.Thread(target=run, daemon=True).start()


class SqsTransport:
    name = "sqs"

    def submit(self, job: Job) -> None:
        raise NotImplementedError("WARMUP_TRANSPORT=sqs は案 1（async）が不安定な場合のみ実装する")


class WarmupService:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport
        self.dedup_s = float(os.environ.get("WARMUP_DEDUP_MINUTES", "8")) * 60
        self._sessions: dict[str, dict] = {}
        self._lock = threading.Lock()

    def status(self, session: str) -> dict:
        s = self._sessions.get(session)
        if not s:
            return {"status": "none", "source": None, "started_at": None, "done_at": None, "error": None,
                    "fired": 0, "skipped": 0}
        return {k: s[k] for k in ("status", "source", "started_at", "done_at", "error", "fired", "skipped")}

    def fire(self, session: str, source: str) -> str:
        with self._lock:
            now = time.time()
            s = self._sessions.get(session)
            if s and now - s["started_at"] < self.dedup_s:
                s["skipped"] += 1
                events.record("warmup_skipped", source=source, session=session)
                return "skipped"
            fired = s["fired"] + 1 if s else 1
            s = {"status": "running", "source": source, "started_at": now, "done_at": None, "error": None,
                 "fired": fired, "skipped": 0}
            self._sessions[session] = s
        events.record("warmup_start", source=source, session=session, transport=self.transport.name)

        def job() -> None:
            try:
                get_backend().warmup()
            except Exception as e:  # noqa: BLE001  ウォームアップ失敗は記録して続行
                s["error"] = f"{type(e).__name__}: {e}"
            s["done_at"] = time.time()
            s["status"] = "done"
            events.record("warmup_done", source=source, session=session, error=s["error"])

        try:
            self.transport.submit(job)
        except Exception as e:  # noqa: BLE001  送り先の失敗も記録して続行
            s["status"], s["error"] = "done", f"submit failed: {type(e).__name__}: {e}"
            events.record("warmup_done", source=source, session=session, error=s["error"])
            return "failed"
        return "started"


_service: WarmupService | None = None


def init_service(core_app=None) -> WarmupService:
    """WARMUP_TRANSPORT に応じて送り先を選ぶ。"""
    global _service
    kind = os.environ.get("WARMUP_TRANSPORT", "async")
    if kind == "sqs":
        transport: Transport = SqsTransport()
    elif kind == "thread" or core_app is None:
        transport = ThreadTransport()
    else:
        transport = AsyncTaskTransport(core_app)
    _service = WarmupService(transport)
    return _service


def get_service() -> WarmupService:
    return _service or init_service(None)


# 現在のセッション（AgentCore では 1 セッション = 1 microVM。ローカルは 1 試行ずつ直列で動かす前提）
current_session: str = "default"
