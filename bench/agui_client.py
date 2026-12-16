"""AG-UI クライアント。

- local:   HTTP で localhost:8080/invocations に送る（agentcore dev / uvicorn）
- runtime: boto3 の invoke_agent_runtime（SigV4）で AgentCore Runtime に送る

どちらも SSE を読み、イベント時刻・ツール呼び出し・CUSTOM(name=bench) のサーバー側イベントを集める。
"""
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
    bench: dict | None = None  # CUSTOM(name="bench") の value
    state: dict | None = None  # 最後の STATE_SNAPSHOT
    session_returned: str | None = None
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


def _consume(res: TurnResult, lines) -> None:
    for ev in parse_sse_lines(lines):
        now = time.time()
        if res.t_first is None:
            res.t_first = now
        t = ev.get("type")
        # CUSTOM / STATE は計測用の付帯情報なので、最終イベント時刻には RUN_FINISHED までを使う
        if t not in ("CUSTOM", "STATE_SNAPSHOT"):
            res.t_last = now
        res.events.append({"ts": now, "type": t, "toolCallName": ev.get("toolCallName")})
        if t == "TOOL_CALL_START":
            res.tool_calls.append((ev.get("toolCallName", ""), now))
        elif t == "TEXT_MESSAGE_CONTENT":
            res.text += ev.get("delta", "")
        elif t == "RUN_ERROR":
            res.error = ev.get("message", "RUN_ERROR")
        elif t == "CUSTOM" and ev.get("name") == "bench":
            res.bench = ev.get("value")
        elif t == "STATE_SNAPSHOT":
            res.state = ev.get("snapshot")


class LocalTarget:
    def __init__(self, url: str = "http://localhost:8080/invocations") -> None:
        self.url = url

    def send(self, body: dict, session: str, timeout: float = 300.0) -> TurnResult:
        res = TurnResult(t_send=time.time())
        try:
            with requests.post(self.url, json=body, stream=True, timeout=timeout,
                               headers={"Accept": "text/event-stream"}) as r:
                if r.status_code != 200:
                    res.error = f"HTTP {r.status_code}: {r.text[:300]}"
                    return res
                _consume(res, r.iter_lines())
        except requests.RequestException as e:
            res.error = f"{type(e).__name__}: {e}"
        return res


class RuntimeTarget:
    """invoke_agent_runtime（SigV4）。runtimeSessionId に AG-UI の threadId と同じ値（33 文字以上）を使う。"""

    def __init__(self, runtime_arn: str, region: str = "us-west-2") -> None:
        import boto3
        from botocore.config import Config
        self.arn = runtime_arn
        self.client = boto3.client("bedrock-agentcore", region_name=region,
                                   config=Config(read_timeout=600, retries={"max_attempts": 1}))

    def send(self, body: dict, session: str, timeout: float = 300.0) -> TurnResult:
        res = TurnResult(t_send=time.time())
        try:
            r = self.client.invoke_agent_runtime(
                agentRuntimeArn=self.arn, runtimeSessionId=session, contentType="application/json",
                accept="text/event-stream", payload=json.dumps(body).encode("utf-8"))
            res.session_returned = r.get("runtimeSessionId")
            _consume(res, r["response"].iter_lines())
        except Exception as e:  # noqa: BLE001  計測を止めずにエラーとして記録する
            res.error = f"{type(e).__name__}: {e}"
        return res


def send_turn(target, session: str, history: list[dict], user_text: str,
              forwarded: dict | None = None) -> TurnResult:
    """history に user 発話を足して送る。呼び出し側が history に応答を追記する。"""
    messages = history + [{"id": str(uuid.uuid4()), "role": "user", "content": user_text}]
    return target.send(build_input(session, messages, forwarded), session)


def send_control(target, session: str, forwarded: dict) -> TurnResult:
    """init / status など LLM を呼ばない制御リクエスト。"""
    msg = [{"id": str(uuid.uuid4()), "role": "user", "content": "__control__"}]
    return target.send(build_input(session, msg, forwarded), session)
