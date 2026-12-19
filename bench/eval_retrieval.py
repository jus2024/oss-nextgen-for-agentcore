#!/usr/bin/env python3
"""A1: 質問 20 件で、検索バックエンドが正解文書を返すか確認する（エージェント/LLM を介さない）。

使い方: KB_ID=... SEARCH_BACKEND=retrieve python bench/eval_retrieval.py
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents" / "app" / "agents"))
from kbsearch.backends import get_backend, timed_search


def main() -> None:
    if "KB_ID" not in os.environ:
        os.environ["KB_ID"] = json.loads((ROOT / ".state" / "env.json").read_text())["kb_id"]
    qs = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
    print("backend:", get_backend().name)
    top1 = top5 = 0
    rows = []
    for q in qs:
        hits, sec = timed_search(q["question"], 5)
        docs = [h.doc_id for h in hits]
        ok1 = bool(docs) and docs[0] == q["expected_doc"]
        ok5 = q["expected_doc"] in docs
        top1 += ok1
        top5 += ok5
        rows.append({"id": q["id"], "expected": q["expected_doc"], "docs": docs, "sec": round(sec, 2),
                     "top1": ok1, "top5": ok5})
        print(q["id"], q["expected_doc"], docs, f"{sec:.2f}s", "OK" if ok5 else "NG")
    print(f"top1={top1}/20 top5={top5}/20")
    out = ROOT / "docs" / "results" / "a1_retrieval.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"top1": top1, "top5": top5, "rows": rows}, ensure_ascii=False, indent=2))
    sys.exit(0 if top5 == 20 else 1)


if __name__ == "__main__":
    main()
