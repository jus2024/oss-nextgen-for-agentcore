#!/usr/bin/env python3
"""計測ドライバ（段階1: local 対象）。nohup で実行でき、状態ファイルから再開できる。

使い方:
  nohup python bench/driver.py --run a2 --patterns none --trials 5 --scenarios s01,s02,s03,s04,s05 \
      --idle-wait-minutes 15 > bench/state/a2.log 2>&1 &
  再開: 同じコマンドを再実行（完了済み試行はスキップ）

server 側イベントは BENCH_EVENT_LOG（agents 側が JSONL で追記）から読む。
"""
import argparse
import csv
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from agui_client import run_local
from cost_guard import CostGuard
from ocu_metrics import get_ocu

FIELDS = ["trial_id", "pattern", "scenario", "session_id", "ocu_before_search_max", "ocu_before_search_min", "ocu_before_indexing_max",
          "client_first_event_s", "client_last_event_s", "retrieve_ms", "search_start_ts", "warmup_start_ts",
          "warmup_done_ts", "warmup_before_search", "warm_up_called", "kb_used", "empty_shot", "missed", "late",
          "idle_wait_min", "est_cost_total_usd", "error", "turns_json"]


def ts_iso(t: float | None) -> str:
    return "" if t is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"


def read_server_events(path: Path, t0: float, t1: float) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if t0 - 1 <= e["ts"] <= t1:
            out.append(e)
    return out


def wait_idle(minutes: float, log) -> None:
    end = time.time() + minutes * 60
    while time.time() < end:
        time.sleep(min(30, max(0, end - time.time())))
    log(f"idle wait {minutes} min done")


def run_trial(args, trial: dict, scenario: dict, state: dict, guard: CostGuard, log) -> dict:
    if args.idle_wait_minutes > 0:
        log(f"{trial['trial_id']}: idle wait {args.idle_wait_minutes} min")
        wait_idle(args.idle_wait_minutes, log)
    ocu = get_ocu(state, minutes=5)
    session = str(uuid.uuid4())
    forwarded = {"warmupMode": trial["pattern"]}
    history: list[dict] = []
    turns = []
    t_trial0 = time.time()
    kb_res = None
    err = None
    for turn in scenario["turns"]:
        r = run_local(args.url, session, history, turn["text"], forwarded)
        history.append({"id": str(uuid.uuid4()), "role": "user", "content": turn["text"]})
        history.append({"id": str(uuid.uuid4()), "role": "assistant", "content": r.text or "(no text)"})
        turns.append({"text": turn["text"][:30], "kb": turn["kb"], "first_s": r.first_s, "last_s": r.last_s,
                      "tools": [n for n, _ in r.tool_calls]})
        if r.error:
            err = r.error
        if turn["kb"]:
            kb_res = r
    t_end = time.time()
    time.sleep(3)  # ウォームアップ完了ログの書き込み待ち
    ev = read_server_events(Path(args.event_log), t_trial0, time.time())
    by = {}
    for e in ev:
        by.setdefault(e["event"], []).append(e)
    search_start = by.get("search_start", [{}])[0].get("ts")
    retrieve_ms = by.get("search_done", [{}])[0].get("retrieve_ms")
    w_start = by.get("warmup_start", [{}])[0].get("ts")
    w_done = by.get("warmup_done", [{}])[0].get("ts")
    warm_called = any(n == "warm_up_kb" for t in turns for n in t["tools"])
    kb_used = search_start is not None
    before = None if (w_done is None or search_start is None) else w_done < search_start
    cost = guard.add(t_end - t_trial0)
    return {
        "trial_id": trial["trial_id"], "pattern": trial["pattern"], "scenario": trial["scenario"],
        "session_id": session,
        "ocu_before_search_max": ocu.get("SearchOCU", {}).get("max"),
        "ocu_before_search_min": ocu.get("SearchOCU", {}).get("min"),
        "ocu_before_indexing_max": ocu.get("IndexingOCU", {}).get("max"),
        "client_first_event_s": None if kb_res is None else kb_res.first_s,
        "client_last_event_s": None if kb_res is None else kb_res.last_s,
        "retrieve_ms": retrieve_ms, "search_start_ts": ts_iso(search_start),
        "warmup_start_ts": ts_iso(w_start), "warmup_done_ts": ts_iso(w_done), "warmup_before_search": before,
        "warm_up_called": warm_called, "kb_used": kb_used,
        "empty_shot": warm_called and not kb_used, "missed": kb_used and not warm_called,
        "late": bool(warm_called and kb_used and before is False),
        "idle_wait_min": args.idle_wait_minutes, "est_cost_total_usd": round(cost, 3),
        "error": err or "", "turns_json": json.dumps(turns, ensure_ascii=False),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--url", default="http://localhost:8080/invocations")
    ap.add_argument("--patterns", default="none")
    ap.add_argument("--trials", type=int, default=5, help="パターンごとの試行数")
    ap.add_argument("--scenarios", default="s01,s02,s03,s04,s05")
    ap.add_argument("--idle-wait-minutes", type=float, default=float(os.environ.get("IDLE_WAIT_MINUTES", "15")))
    ap.add_argument("--event-log", default=os.environ.get("BENCH_EVENT_LOG", str(ROOT / "bench/state/server_events.jsonl")))
    args = ap.parse_args()

    state_dir = ROOT / "bench" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / f"{args.run}.json"
    csv_path = ROOT / "docs" / "results" / f"{args.run}.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    env = json.loads((ROOT / ".state" / "env.json").read_text())
    scen = {s["id"]: s for s in json.loads((ROOT / "data" / "scenarios.json").read_text(encoding="utf-8"))}
    sids = args.scenarios.split(",")
    patterns = args.patterns.split(",")

    def log(m: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

    # 試行計画: パターンを巡回させて時間帯の偏りを避け、シナリオも巡回
    plan = []
    for i in range(args.trials):
        for p in patterns:
            plan.append({"trial_id": f"{args.run}-{p}-{i + 1:02d}", "pattern": p, "scenario": sids[i % len(sids)]})
    done = set(json.loads(state_path.read_text())["done"]) if state_path.exists() else set()
    guard = CostGuard(state_dir / f"{args.run}.cost.json")
    new_file = not csv_path.exists()
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for trial in plan:
            if trial["trial_id"] in done:
                continue
            if guard.would_exceed():
                log(f"STOP: 見積り費用 ${guard.total:.2f} が予算の上限（8 割）に近い")
                break
            row = run_trial(args, trial, scen[trial["scenario"]], env, guard, log)
            w.writerow(row)
            f.flush()
            done.add(trial["trial_id"])
            state_path.write_text(json.dumps({"done": sorted(done)}))
            log(f"{trial['trial_id']} first={row['client_first_event_s']} last={row['client_last_event_s']} "
                f"retrieve_ms={row['retrieve_ms']} ocu_before={row['ocu_before_search_max']} err={row['error']}")
    log("finished")


if __name__ == "__main__":
    main()
