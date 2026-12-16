"""warmupMode に応じて挙動を切り替える StrandsAgent。

forwardedProps:
  warmupMode: none | fixed | agent
  init: true     LLM を呼ばず、(fixed なら) ウォームアップだけ起動して即座に返す
  status: true   LLM を呼ばず、現在のウォームアップ状態だけ返す（画面のポーリング用）

返すイベント:
  STATE_SNAPSHOT  {"warmup": {"status": "none|running|done", ...}, "mode": ...}
  CUSTOM(name="bench")  {"boot_id": ..., "events": [この run 中のサーバー側イベント], "warmup": {...}}
"""
import time
from collections.abc import AsyncIterator
from typing import Any

from ag_ui.core import (
    CustomEvent,
    EventType,
    RunFinishedEvent,
    RunStartedEvent,
    StateSnapshotEvent,
)
from ag_ui_strands import RunFinishedSuccessOutcome, StrandsAgent

from . import events, warmup

MODES = ("none", "fixed", "agent")


def mode_of(input_data: Any) -> str:
    props = getattr(input_data, "forwarded_props", None) or {}
    m = props.get("warmupMode", "none")
    return m if m in MODES else "none"


def tools_for(input_data: Any) -> list[str]:
    """template_tools_provider: agent モードのみ warm_up_kb を見せる。"""
    return ["search_kb", "warm_up_kb"] if mode_of(input_data) == "agent" else ["search_kb"]


def _state(mode: str, session: str) -> dict:
    return {"mode": mode, "warmup": warmup.get_service().status(session)}


def _extras(mode: str, session: str, t0: float) -> list[Any]:
    return [
        StateSnapshotEvent(type=EventType.STATE_SNAPSHOT, snapshot=_state(mode, session)),
        CustomEvent(type=EventType.CUSTOM, name="bench", value={
            "boot_id": events.BOOT_ID, "mode": mode, "session": session, "server_now": time.time(),
            "events": events.since(t0), "warmup": warmup.get_service().status(session)}),
    ]


class WarmupAgent(StrandsAgent):
    async def run(self, input_data, **kwargs) -> AsyncIterator[Any]:
        t0 = time.time()
        props = input_data.forwarded_props or {}
        mode = mode_of(input_data)
        session = input_data.thread_id or "default"
        warmup.current_session = session
        events.record("run_start", mode=mode, session=session, init=bool(props.get("init")),
                      status=bool(props.get("status")))

        if props.get("init") or props.get("status"):
            if props.get("init") and mode == "fixed":  # (a) 画面を開いた時点
                warmup.get_service().fire(session, "init")
            yield RunStartedEvent(type=EventType.RUN_STARTED, thread_id=input_data.thread_id,
                                  run_id=input_data.run_id)
            for ev in _extras(mode, session, t0):
                yield ev
            yield RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id=input_data.thread_id,
                                   run_id=input_data.run_id, outcome=RunFinishedSuccessOutcome(type="success"))
            return

        if mode == "fixed":  # (b) 最初の発話を受けた時点で、回答生成と並行して起動
            msgs = input_data.messages or []
            if not any(getattr(m, "role", None) == "assistant" for m in msgs):
                warmup.get_service().fire(session, "first_utterance")

        async for ev in super().run(input_data, **kwargs):
            if getattr(ev, "type", None) == EventType.RUN_FINISHED:
                for extra in _extras(mode, session, t0):
                    yield extra
            yield ev
