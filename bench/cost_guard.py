"""見積り OCU 費用の累計。予算（$40 の 8 割）を超えそうなら停止する。

OCU 単価は公式料金ページの例（$0.24 / OCU-hour）を上限側の仮値として使う。実際の請求で検証すること。
見積り: 試行ごとの稼働 = 検索の実行時間 + アイドル判定 10 分（NextGen は 10 分無リクエストで 0 OCU）。
検索 OCU は復帰時に 2、インデックス OCU は検索だけの試行では 0 とみなす。
"""
import json
import os
from pathlib import Path

OCU_USD_PER_HOUR = float(os.environ.get("OCU_USD_PER_HOUR", "0.24"))
SEARCH_OCU_ON_WAKE = 2
IDLE_TAIL_S = 600
BUDGET_USD = float(os.environ.get("BUDGET_USD_LIMIT", "40"))
STOP_RATIO = float(os.environ.get("BUDGET_STOP_RATIO", "0.8"))


def trial_cost_usd(active_s: float) -> float:
    return SEARCH_OCU_ON_WAKE * (active_s + IDLE_TAIL_S) / 3600.0 * OCU_USD_PER_HOUR


class CostGuard:
    def __init__(self, path: Path, baseline_usd: float = 0.0) -> None:
        self.path = path
        self.total = baseline_usd
        if path.exists():
            self.total = json.loads(path.read_text()).get("total_usd", baseline_usd)

    def add(self, active_s: float) -> float:
        self.total += trial_cost_usd(active_s)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"total_usd": round(self.total, 4)}))
        return self.total

    def would_exceed(self, next_active_s: float = 60.0) -> bool:
        return self.total + trial_cost_usd(next_active_s) > BUDGET_USD * STOP_RATIO
