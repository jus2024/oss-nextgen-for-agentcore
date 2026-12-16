"""AG-UI クライアント。local は HTTP、runtime（段階2）は invoke_agent_runtime を使う。"""
import json
import time
import uuid
from dataclasses import dataclass, field

import requests


@dataclass
class TurnResult:
    t_send: float
    t_first: float | None = None
    t_last: float | None = None
    text: str = ""
    events: list[dict] = field(default_factory=list)
    tool_calls: list[tuple[str, float]] = field(default_factory=list)  # (name, ts)
    error: str | None = None

    @property
    def first_s(self) -> float | None:
        return None if self.t_first is None else self.t_first - self.t_send

    @property
    def last_s(self) -> float | None:
        return None if self.t_last is None else self.t_last - self.t_send


def build_input(thread_id: str, messages: list[dict], forwarded: dict | None = None) -> dict:
    return {"threadId": thread_id, "runId": str(uuid.uuid4()), "state": {}, "tools": [], "context": [],
            "messages": messages, "forwardedProps": forwarded or {}}


def parse_sse_lines(lines) -> "iter[dict]":
    for raw in lines:
        if not raw:
            continue
        line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload:
                try:
                    yield json.loads(payload)
                except ValueError:
                    continue


def run_local(url: str, thread_id: str, history: list[dict], user_text: str,
              forwarded: dict | None = None, timeout: float = 300.0) -> TurnResult:
    """history に user 発話を足して送る。応答テキストを返し、呼び出し側が history に追記する。"""
    messages = history + [{"id": str(uuid.uuid4()), "role": "user", "content": user_text}]
    body = build_input(thread_id, messages, forwarded)
    res = TurnResult(t_send=time.time())
    try:
        with requests.post(url, json=body, stream=True, timeout=timeout,
                           headers={"Accept": "text/event-stream"}) as r:
            if r.status_code != 200:
                res.error = f"HTTP {r.status_code}: {r.text[:300]}"
                return res
            for ev in parse_sse_lines(r.iter_lines()):
                now = time.time()
                if res.t_first is None:
                    res.t_first = now
                res.t_last = now
                res.events.append({"ts": now, **{k: ev.get(k) for k in ("type", "toolCallName", "delta")}})
                t = ev.get("type")
                if t == "TOOL_CALL_START":
                    res.tool_calls.append((ev.get("toolCallName", ""), now))
                elif t == "TEXT_MESSAGE_CONTENT":
                    res.text += ev.get("delta", "")
                elif t == "RUN_ERROR":
                    res.error = ev.get("message", "RUN_ERROR")
    except requests.RequestException as e:
        res.error = f"{type(e).__name__}: {e}"
    return res
