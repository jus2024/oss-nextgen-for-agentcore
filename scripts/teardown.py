#!/usr/bin/env python3
"""検証リソースを逆順で削除する（骨組み）。

各ステップは setup_env.py にリソースを追加するときに同時に実装する。
既定は --dry-run 相当（削除対象の列挙のみ）。実削除は --execute を明示した場合のみ。

削除順:
  1. Bedrock KB（データソース → KB）
  2. OpenSearch Serverless コレクション → コレクショングループ
  3. OpenSearch Serverless ポリシー（data / network / encryption）
  4. IAM ロールとインラインポリシー
  5. S3 バケット（中身を空にして削除）
  6. AgentCore ランタイム（agents/ で `agentcore remove` 相当を別途実行）
  7. SQS / Lambda（作成した場合のみ）
  8. Budgets
最後に Resource Groups Tagging API で project=nextgen-warmup の残存を確認する。
"""
import argparse
import os
import sys

import boto3

sys.path.insert(0, os.path.dirname(__file__))
from lib.common import PROJECT_TAG, require_region

STEPS: list[tuple[str, "callable"]] = []  # (名前, 関数(execute: bool)) を setup 追加時に登録


def remaining_tagged_resources() -> list[str]:
    client = boto3.client("resourcegroupstaggingapi")
    arns: list[str] = []
    for page in client.get_paginator("get_resources").paginate(
        TagFilters=[{"Key": "project", "Values": [PROJECT_TAG]}]
    ):
        arns += [r["ResourceARN"] for r in page["ResourceTagMappingList"]]
    return arns


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true", help="実際に削除する")
    args = ap.parse_args()
    require_region()
    for name, fn in STEPS:
        print(f"[{'delete' if args.execute else 'plan'}] {name}")
        fn(args.execute)
    left = remaining_tagged_resources()
    print(f"tagged resources remaining: {len(left)}")
    for arn in left:
        print("  ", arn)


if __name__ == "__main__":
    main()
