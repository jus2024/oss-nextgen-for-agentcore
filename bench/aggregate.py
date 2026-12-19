#!/usr/bin/env python3
"""計測 CSV を集計して Markdown の比較表を出す。

使い方: python bench/aggregate.py docs/results/stage2.csv > docs/results/stage2_summary.md

- 待ち時間の指標は、KB を使った試行（kb_used=True）だけで計算する。
- p95 は最近傍順位法（n が小さいので、ほぼ最大値になる点に注意）。
"""
import csv
import math
import statistics
import sys
from collections import defaultdict


def b(v: str) -> bool:
    return v == "True"


def f(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def p95(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def fmt(x: float | None, d: int = 1) -> str:
    return "-" if x is None else f"{x:.{d}f}"


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as fp:
        rows = list(csv.DictReader(fp))
    by = defaultdict(list)
    for r in rows:
        by[r["pattern"]].append(r)
    order = [p for p in ("none", "fixed", "agent") if p in by]

    print(f"# 集計: `{sys.argv[1]}`\n")
    print(f"試行数 {len(rows)}。待ち時間は KB を使った試行のみ。秒単位。\n")
    print("| パターン | 試行 | KB 使用 | Retrieve 中央値 | Retrieve p95 | 回答完了 中央値 | 回答完了 p95 "
          "| 最初の文字 中央値 | 検索前にウォームアップ完了 | エラー |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for p in order:
        rs = by[p]
        kb = [r for r in rs if b(r["kb_used"])]
        ret = [f(r["retrieve_ms"]) / 1000 for r in kb if f(r["retrieve_ms"]) is not None]
        last = [f(r["client_last_event_s"]) for r in kb if f(r["client_last_event_s"]) is not None]
        first = [f(r["client_first_text_s"]) for r in kb if f(r["client_first_text_s"]) is not None]
        warm = [r for r in kb if r["warmup_before_search"] in ("True", "False")]
        warm_ok = sum(b(r["warmup_before_search"]) for r in warm)
        err = sum(1 for r in rs if r["error"])
        print(f"| {p} | {len(rs)} | {len(kb)} | {fmt(statistics.median(ret) if ret else None)} | {fmt(p95(ret))} "
              f"| {fmt(statistics.median(last) if last else None)} | {fmt(p95(last))} "
              f"| {fmt(statistics.median(first) if first else None)} "
              f"| {warm_ok}/{len(warm) if warm else 0} | {err} |")

    if "agent" in by:
        rs = by["agent"]
        print("\n## agent パターンの判断\n")
        print("| 指標 | 件数 | 定義 |")
        print("|---|---|---|")
        print(f"| 空打ち | {sum(b(r['empty_shot']) for r in rs)} | warm_up_kb を呼んだが、そのシナリオで KB を使わなかった |")
        print(f"| 見逃し | {sum(b(r['missed']) for r in rs)} | warm_up_kb を呼ばずに search_kb を呼んだ |")
        print(f"| 遅延 | {sum(b(r['late']) for r in rs)} | warm_up_kb を呼んだが、検索開始までに完了しなかった |")
        hit = [r for r in rs if b(r["warm_up_called"]) and b(r["kb_used"]) and not b(r["late"])]
        print(f"| 間に合った | {len(hit)} | warm_up_kb を呼び、検索開始前に完了した |")
        lead = [f(r["warmup_lead_s"]) for r in rs if f(r["warmup_lead_s"]) is not None]
        if lead:
            print(f"\nウォームアップ開始から検索開始までの秒数: 中央値 {fmt(statistics.median(lead))}、"
                  f"最小 {fmt(min(lead))}、最大 {fmt(max(lead))}")

    print("\n## 同一セッション・同一 microVM\n")
    same = sum(b(r["same_boot"]) for r in rows)
    print(f"init と全発話と status が同じ boot_id だった試行: {same}/{len(rows)}")
    cold = [r for r in rows if r["ocu_before_search_last"] in ("0.0", "0")]
    print(f"\n試行直前の SearchOCU（CloudWatch の直近値）が 0 だった試行: {len(cold)}/{len(rows)}")
    costs = [f(r["est_cost_total_usd"]) for r in rows if f(r["est_cost_total_usd"]) is not None]
    if costs:
        print(f"\n見積り OCU 費用の累計（$0.24/OCU-hour の仮値）: ${max(costs):.2f}")


if __name__ == "__main__":
    main()
