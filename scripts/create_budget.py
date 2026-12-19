#!/usr/bin/env python3
"""AWS Budgets に検証用の $40 コストアラートを作る。

AWS Budgets はグローバルサービスで API は us-east-1 のエンドポイントを使う。
作成するのは Budget のみで、検証リソースは us-west-2 のみ。
既定はアカウント全体の月次予算。--tag-filter を付けると
project=nextgen-warmup のコスト配分タグで絞る（事前に Billing でタグ有効化が必要で、反映に最大 24 時間かかる）。

使い方:
  BUDGET_EMAIL=you@example.com python scripts/create_budget.py [--limit 40] [--tag-filter] [--dry-run]
"""
import argparse
import json
import os
import sys

import boto3

sys.path.insert(0, os.path.dirname(__file__))
from lib.common import PREFIX, PROJECT_TAG, require_region

THRESHOLDS = [(50.0, "ACTUAL"), (80.0, "ACTUAL"), (100.0, "ACTUAL"), (100.0, "FORECASTED")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=float, default=40.0)
    ap.add_argument("--tag-filter", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    require_region()
    email = os.environ.get("BUDGET_EMAIL")
    if not email:
        sys.exit("BUDGET_EMAIL を環境変数で指定してください")

    budget = {
        "BudgetName": f"{PREFIX}budget",
        "BudgetType": "COST",
        "TimeUnit": "MONTHLY",
        "BudgetLimit": {"Amount": f"{args.limit:.2f}", "Unit": "USD"},
    }
    if args.tag_filter:
        budget["CostFilters"] = {"TagKeyValue": [f"user:project${PROJECT_TAG}"]}
    notifications = [
        {
            "Notification": {
                "NotificationType": kind,
                "ComparisonOperator": "GREATER_THAN",
                "Threshold": pct,
                "ThresholdType": "PERCENTAGE",
            },
            "Subscribers": [{"SubscriptionType": "EMAIL", "Address": email}],
        }
        for pct, kind in THRESHOLDS
    ]
    if args.dry_run:
        print(json.dumps({"Budget": budget, "Notifications": notifications}, indent=2))
        return

    sts = boto3.client("sts")
    account_id = sts.get_caller_identity()["Account"]
    client = boto3.client("budgets", region_name="us-east-1")
    client.create_budget(
        AccountId=account_id,
        Budget=budget,
        NotificationsWithSubscribers=notifications,
        ResourceTags=[{"Key": "project", "Value": PROJECT_TAG}],
    )
    print(f"created budget {budget['BudgetName']} (limit ${args.limit:.2f})")


if __name__ == "__main__":
    main()
