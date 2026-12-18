#!/usr/bin/env python3
"""Amplify Hosting のコンピューティングロールを作り、アプリに割り当てる（IAM 変更。レビュー対象）。

権限は bedrock-agentcore:InvokeAgentRuntime のみで、対象は検証用ランタイム（とそのエンドポイント）に限定する。
既定は --dry-run（作成内容の表示のみ）。

使い方:
  python scripts/amplify_compute_role.py                       # dry-run
  python scripts/amplify_compute_role.py --execute --app-id <AMPLIFY_APP_ID>
"""
import argparse
import json
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
from lib.common import PREFIX, REGION, require_region, tags_kv

ROOT = Path(__file__).resolve().parents[1]
ROLE = PREFIX + "amplify-compute"


def runtime_arn() -> str:
    st = json.loads((ROOT / "agents" / "agentcore" / ".cli" / "deployed-state.json").read_text())
    return st["targets"]["default"]["resources"]["runtimes"]["agents"]["runtimeArn"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--app-id", help="Amplify アプリ ID（指定するとアプリにロールを割り当てる）")
    args = ap.parse_args()
    require_region()
    account = boto3.client("sts").get_caller_identity()["Account"]
    arn = runtime_arn()
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "amplify.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": account}}}]}
    policy = {"Version": "2012-10-17", "Statement": [{
        "Sid": "InvokeWarmupAgentRuntime", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeAgentRuntime",
        "Resource": [arn, f"{arn}/*"]}]}
    if not args.execute:
        print("role:", ROLE)
        print("trust:", json.dumps(trust, indent=2).replace(account, "<ACCOUNT_ID>"))
        print("policy:", json.dumps(policy, indent=2).replace(account, "<ACCOUNT_ID>"))
        print("app-id:", args.app_id or "(未指定: 割り当てはしない)")
        return
    iam = boto3.client("iam")
    try:
        role_arn = iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust), Tags=tags_kv(),
                                   Description="nextgen-warmup Amplify Hosting compute role")["Role"]["Arn"]
        print("created role", ROLE)
    except ClientError as e:
        if e.response["Error"]["Code"] != "EntityAlreadyExists":
            raise
        role_arn = iam.get_role(RoleName=ROLE)["Role"]["Arn"]
    iam.put_role_policy(RoleName=ROLE, PolicyName=PREFIX + "invoke-agentcore", PolicyDocument=json.dumps(policy))
    if args.app_id:
        amp = boto3.client("amplify", region_name=REGION)
        for attempt in range(6):  # 作成直後のロールは IAM の伝播待ちで assume できないことがある（F-28）
            try:
                amp.update_app(appId=args.app_id, computeRoleArn=role_arn)
                break
            except amp.exceptions.BadRequestException:
                if attempt == 5:
                    raise
                time.sleep(10)
        print("assigned compute role to app", args.app_id)


if __name__ == "__main__":
    main()
