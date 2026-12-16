from strands import tool

from . import events, warmup
from .backends import timed_search


@tool
def search_kb(query: str) -> str:
    """社内規程のナレッジベースを検索し、関連する条文の抜粋を返す。社内規程・手続・制度の質問に使う。"""
    events.record("search_start", query=query)
    hits, sec = timed_search(query)
    events.record("search_done", query=query, retrieve_ms=round(sec * 1000), n=len(hits),
                  docs=[h.doc_id for h in hits])
    if not hits:
        return "該当する規程は見つかりませんでした。"
    return "\n\n".join(f"[{h.doc_id}] {h.text}" for h in hits)


@tool
def warm_up_kb() -> str:
    """ナレッジベース検索の待ち時間を減らすため、事前のダミー検索を非同期で開始する。すぐに戻る。"""
    events.record("warm_up_tool_called")
    return f"warm-up {warmup.get_service().fire(warmup.current_session, 'agent')}"
