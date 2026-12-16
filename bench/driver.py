#!/usr/bin/env python3
"""計測ドライバ。nohup で実行でき、状態ファイル（bench/state/<run>.json）から途中再開できる。

使い方:
  nohup python bench/driver.py --run stage2 --target runtime --patterns none,fixed,agent --trials 20 \
      > bench/state/stage2.log 2>&1 &
  再開: 同じコマンドを再実行（完了済み試行はスキップ）

1 試行 = アイドル待ち → （fixed のみ）init → シナリオの各発話 → status 要求（サーバー側の最終状態を回収）。
サーバー側の時刻は各応答の CUSTOM(name=bench) から取る（local / runtime 共通）。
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
from agui_client import LocalTarget, RuntimeTarget, send_control, send_turn
from cost_guard import CostGuard
from ocu_metrics import get_ocu

FIELDS = [
    "trial_id", "pattern", "scenario", "uses_kb", "session_id", "target", "model_id",
    "ocu_before_search_min", "ocu_before_search_last", "ocu_before_search_max", "ocu_before_indexing_max",
    "kb_turn_index", "client_first_event_s", "client_first_text_s", "client_last_event_s",
    "retrieve_ms", "search_start_ts", "warmup_source", "warmup_start_ts", "warmup_done_ts",
    "warmup_before_search", "warmup_lead_s", "warm_up_called", "warm_up_call_turn", "kb_used",
    "empty_shot", "missed", "late", "same_boot", "boot_ids", "init_s", "think_s", "idle_wait_min",
    "est_cost_total_usd", "error", "turns_json",
]


def ts_iso(t: float | None) -> str:
    if t is None:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"


def first_text_s(r) -> float | None:
    for e in r.events:
        if e["type"] == "TEXT_MESSAGE_CONTENT":
            return e["ts"] - r.t_send
    return None


def run_trial(args, target, trial: dict, scenario: dict, env: dict, guard: CostGuard, log) -> dict:
    if args.idle_wait_minutes > 0:
        log(f"{trial['trial_id']}: idle wait {args.idle_wait_minutes} min")
        time.sleep(args.idle_wait_minutes * 60)
    ocu = get_ocu(env, minutes=5)
    session = f"{trial['trial_id']}-{uuid.uuid4().hex}"  # runtimeSessionId は 33 文字以上
    forwarded = {"warmupMode": trial["pattern"]}
    t0 = time.time()
    boots, errors, turns = set(), [], []
    init_s = None
    if trial["pattern"] == "fixed":  # (a) 画面を開いた時点の init
        r = send_control(target, session, {**forwarded, "init": True})
        init_s = r.last_s
        boots.add((r.bench or {}).get("boot_id"))
        if r.error:
            errors.append(f"init: {r.error}")
    history: list[dict] = []
    server_events: list[dict] = []
    kb_turn = None
    warm_call_turn = None
    for i, turn in enumerate(scenario["turns"]):
        if args.think_seconds > 0:
            time.sleep(args.think_seconds)  # 利用者が次の発話を入力する時間
        r = send_turn(target, session, history, turn["text"], forwarded)
        history.append({"id": str(uuid.uuid4()), "role": "user", "content": turn["text"]})
        history.append({"id": str(uuid.uuid4()), "role": "assistant", "content": r.text or "(no text)"})
        tools = [n for n, _ in r.tool_calls]
        b = r.bench or {}
        boots.add(b.get("boot_id"))
        server_events += b.get("events", [])
        if "warm_up_kb" in tools and warm_call_turn is None:
            warm_call_turn = i
        turns.append({"i": i, "text": turn["text"][:30], "kb_label": turn["kb"], "first_s": r.first_s,
                      "first_text_s": first_text_s(r), "last_s": r.last_s, "tools": tools})
        if r.error:
            errors.append(f"turn{i}: {r.error}")
        if "search_kb" in tools and kb_turn is None:
            kb_turn = (i, r)
    final = send_control(target, session, {**forwarded, "status": True})
    t_end = time.time()
    fb = final.bench or {}
    boots.add(fb.get("boot_id"))
    w = fb.get("warmup") or {}
    searches = [e for e in server_events if e["event"] == "search_start"]
    dones = [e for e in server_events if e["event"] == "search_done"]
    search_start = searches[0]["ts"] if searches else None
    w_start, w_done = w.get("started_at"), w.get("done_at")
    before = None if (search_start is None or w_start is None) else (w_done is not None and w_done < search_start)
    warm_called = warm_call_turn is not None
    kb_used = search_start is not None
    cost = guard.add(t_end - t0)
    kr = kb_turn[1] if kb_turn else None
    boots.discard(None)
    return {
        "trial_id": trial["trial_id"], "pattern": trial["pattern"], "scenario": trial["scenario"],
        "uses_kb": scenario["uses_kb"], "session_id": session, "target": args.target,
        "model_id": os.environ.get("MODEL_ID", "default"),
        "ocu_before_search_min": ocu.get("SearchOCU", {}).get("min"),
        "ocu_before_search_last": ocu.get("SearchOCU", {}).get("last"),
        "ocu_before_search_max": ocu.get("SearchOCU", {}).get("max"),
        "ocu_before_indexing_max": ocu.get("IndexingOCU", {}).get("max"),
        "kb_turn_index": None if kb_turn is None else kb_turn[0],
        "client_first_event_s": None if kr is None else kr.first_s,
        "client_first_text_s": None if kr is None else first_text_s(kr),
        "client_last_event_s": None if kr is None else kr.last_s,
        "retrieve_ms": dones[0].get("retrieve_ms") if dones else None,
        "search_start_ts": ts_iso(search_start), "warmup_source": w.get("source") or "",
        "warmup_start_ts": ts_iso(w_start), "warmup_done_ts": ts_iso(w_done),
        "warmup_before_search": before,
        "warmup_lead_s": None if (search_start is None or w_start is None) else round(search_start - w_start, 3),
        "warm_up_called": warm_called, "warm_up_call_turn": warm_call_turn, "kb_used": kb_used,
        "empty_shot": warm_called and not kb_used, "missed": kb_used and not warm_called,
        "late": bool(warm_called and kb_used and before is False),
        "same_boot": len(boots) == 1, "boot_ids": ",".join(sorted(boots)), "init_s": init_s,
        "think_s": args.think_seconds, "idle_wait_min": args.idle_wait_minutes,
        "est_cost_total_usd": round(cost, 3), "error": " | ".join(errors),
        "turns_json": json.dumps(turns, ensure_ascii=False),
    }


def runtime_arn() -> str:
    p = ROOT / "agents" / "agentcore" / ".cli" / "deployed-state.json"
    st = json.loads(p.read_text())
    return st["targets"]["default"]["resources"]["runtimes"]["agents"]["runtimeArn"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--target", choices=["local", "runtime"], default="local")
    ap.add_argument("--url", default="http://localhost:8080/invocations")
    ap.add_argument("--patterns", default="none")
    ap.add_argument("--trials", type=int, default=5, help="パターンごとの試行数")
    ap.add_argument("--scenarios", default="s01,s02,s03,s04,s05,s06,s07,s08,s09,s10")
    ap.add_argument("--idle-wait-minutes", type=float, default=float(os.environ.get("IDLE_WAIT_MINUTES", "15")))
    ap.add_argument("--think-seconds", type=float, default=float(os.environ.get("THINK_SECONDS", "3")))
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
    target = RuntimeTarget(runtime_arn()) if args.target == "runtime" else LocalTarget(args.url)

    def log(m: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

    # 試行計画: パターンを巡回させて時間帯の偏りを避け、パターン内ではシナリオを巡回
    plan = [{"trial_id": f"{args.run}-{p}-{i + 1:02d}", "pattern": p, "scenario": sids[i % len(sids)]}
            for i in range(args.trials) for p in patterns]
    done = set(json.loads(state_path.read_text())["done"]) if state_path.exists() else set()
    guard = CostGuard(state_dir / f"{args.run}.cost.json")
    new_file = not csv_path.exists()
    log(f"plan={len(plan)} done={len(done)} target={args.target}")
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for trial in plan:
            if trial["trial_id"] in done:
                continue
            if guard.would_exceed():
                log(f"STOP: 見積り費用 ${guard.total:.2f} が予算の 8 割に近い")
                break
            row = run_trial(args, target, trial, scen[trial["scenario"]], env, guard, log)
            w.writerow(row)
            f.flush()
            done.add(trial["trial_id"])
            state_path.write_text(json.dumps({"done": sorted(done)}))
            log(f"{trial['trial_id']} {trial['scenario']} last={row['client_last_event_s']} "
                f"retrieve_ms={row['retrieve_ms']} warm_before={row['warmup_before_search']} "
                f"ocu_min={row['ocu_before_search_min']} boot_same={row['same_boot']} err={row['error'][:200]}")
    log("finished")


if __name__ == "__main__":
    main()
