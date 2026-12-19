"""サーバー側イベント記録。構造化ログに出し、メモリに保持し、BENCH_EVENT_LOG があれば JSONL にも追記する。

メモリ上のイベントは AG-UI の CUSTOM イベント（name="bench"）でクライアントへ返す。
"""
import json
import os
import threading
import time
import uuid

_lock = threading.Lock()
_buffer: list[dict] = []
BOOT_ID = uuid.uuid4().hex[:12]  # microVM / プロセスの識別（init と発話が同じインスタンスか確認する）
_MAX = 2000


def record(event: str, **fields) -> dict:
    rec = {"ts": time.time(), "event": event, **fields}
    line = json.dumps(rec, ensure_ascii=False)
    print(f"BENCH {line}", flush=True)
    with _lock:
        _buffer.append(rec)
        del _buffer[:-_MAX]
    path = os.environ.get("BENCH_EVENT_LOG")
    if path:
        with _lock, open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return rec


def since(ts: float) -> list[dict]:
    with _lock:
        return [e for e in _buffer if e["ts"] >= ts]
