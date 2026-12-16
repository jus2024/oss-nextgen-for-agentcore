"""サーバー側イベント記録。構造化ログに出し、BENCH_EVENT_LOG があれば JSONL にも追記する。"""
import json
import os
import threading
import time

_lock = threading.Lock()


def record(event: str, **fields) -> dict:
    rec = {"ts": time.time(), "event": event, **fields}
    line = json.dumps(rec, ensure_ascii=False)
    print(f"BENCH {line}", flush=True)
    path = os.environ.get("BENCH_EVENT_LOG")
    if path:
        with _lock, open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return rec
