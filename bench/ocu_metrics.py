"""CloudWatch から SearchOCU / IndexingOCU を取得する（取得できる範囲）。"""
import datetime as dt

import boto3


def _group_dims(state: dict) -> list[dict]:
    return [{"Name": "ClientId", "Value": state["account"]},
            {"Name": "CollectionGroupId", "Value": state["group_id"]},
            {"Name": "CollectionGroupName", "Value": state["group_name"]}]


def ensure_group_ids(state: dict) -> None:
    if "group_id" in state:
        return
    c = boto3.client("opensearchserverless", region_name="us-west-2")
    g = c.batch_get_collection_group(names=["nextgen-warmup-cg"])["collectionGroupDetails"][0]
    state["group_id"] = g["id"]
    state["group_name"] = g["name"]


def get_ocu(state: dict, minutes: int = 15, end: dt.datetime | None = None) -> dict:
    """直近 minutes 分の SearchOCU / IndexingOCU の最大値と最終値。取得失敗時は None。"""
    ensure_group_ids(state)
    cw = boto3.client("cloudwatch", region_name="us-west-2")
    end = end or dt.datetime.now(dt.UTC)
    out: dict = {}
    for metric in ("SearchOCU", "IndexingOCU"):
        try:
            r = cw.get_metric_statistics(
                Namespace="AWS/AOSS", MetricName=metric, Dimensions=_group_dims(state),
                StartTime=end - dt.timedelta(minutes=minutes), EndTime=end, Period=60,
                Statistics=["Maximum", "Minimum"])
            pts = sorted(r["Datapoints"], key=lambda p: p["Timestamp"])
            out[metric] = {"max": max((p["Maximum"] for p in pts), default=None),
                           "min": min((p["Minimum"] for p in pts), default=None),
                           "last": pts[-1]["Maximum"] if pts else None, "n": len(pts)}
        except Exception as e:  # noqa: BLE001  CloudWatch 権限/遅延で取れない場合も計測は続行
            out[metric] = {"error": f"{type(e).__name__}: {e}"}
    return out
