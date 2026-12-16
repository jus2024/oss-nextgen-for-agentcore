#!/usr/bin/env python3
"""検証リソースを逆順で削除する。

既定は計画の表示のみ（何も削除しない）。実削除は --execute を明示した場合のみ。
名前は setup_env.py / amplify_compute_role.py / agents/agentcore と同じ定数を使う。

削除順:
  1. AgentCore スタック（AgentCore-nextgenwarmup-default。ランタイム、実行ロール、ECR など）
  2. Amplify Hosting のコンピューティングロール（アプリ本体は --amplify-app-id 指定時のみ削除）
  3. Bedrock KB（データソース → KB）
  4. OpenSearch Serverless コレクション → コレクショングループ
  5. OpenSearch Serverless ポリシー（data / network / encryption）
  6. KB 用 IAM ロール
  7. S3 バケット（中身を空にして削除）
  8. Budgets
最後に Resource Groups Tagging API で project=nextgen-warmup の残存を確認する。

注意: 旧スタック AgentCore-agents-default（F-15）は別プロジェクトのものだったため、このスクリプトでは削除しない。
"""
import argparse
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
from lib.common import PREFIX, PROJECT_TAG, REGION, require_region

STACK = "AgentCore-nextgenwarmup-default"
GROUP = PREFIX + "cg"
COLLECTION = PREFIX + "vec"
POLICIES = [("data", PREFIX + "data", "access"), ("network", PREFIX + "net", "security"),
            ("encryption", PREFIX + "enc", "security")]
KB_ROLE = PREFIX + "kb-role"
COMPUTE_ROLE = PREFIX + "amplify-compute"
KB_NAME = PREFIX + "kb"
BUDGET = PREFIX + "budget"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def gone(e: ClientError) -> bool:
    return e.response["Error"]["Code"] in (
        "ResourceNotFoundException", "NoSuchEntity", "NoSuchBucket", "NotFoundException", "ValidationError")


def delete_stack(execute: bool) -> None:
    cf = boto3.client("cloudformation", region_name=REGION)
    try:
        s = cf.describe_stacks(StackName=STACK)["Stacks"][0]
    except ClientError as e:
        if gone(e):
            log(f"stack {STACK}: none")
            return
        raise
    tags = {t["Key"]: t["Value"] for t in s.get("Tags", [])}
    if tags.get("agentcore:project-name") != "nextgenwarmup":
        sys.exit(f"stack {STACK} の project-name タグが想定と違う（{tags}）。削除を中止")
    log(f"stack {STACK}: {s['StackStatus']} -> delete")
    if execute:
        cf.delete_stack(StackName=STACK)
        cf.get_waiter("stack_delete_complete").wait(StackName=STACK, WaiterConfig={"Delay": 20, "MaxAttempts": 90})
        log("  deleted")


def delete_role(name: str, execute: bool) -> None:
    iam = boto3.client("iam")
    try:
        iam.get_role(RoleName=name)
    except ClientError as e:
        if gone(e):
            log(f"role {name}: none")
            return
        raise
    log(f"role {name} -> delete")
    if execute:
        for p in iam.list_role_policies(RoleName=name)["PolicyNames"]:
            iam.delete_role_policy(RoleName=name, PolicyName=p)
        for p in iam.list_attached_role_policies(RoleName=name)["AttachedPolicies"]:
            iam.detach_role_policy(RoleName=name, PolicyArn=p["PolicyArn"])
        iam.delete_role(RoleName=name)


def delete_amplify(app_id: str | None, execute: bool) -> None:
    if app_id:
        log(f"amplify app {app_id} -> delete")
        if execute:
            boto3.client("amplify", region_name=REGION).delete_app(appId=app_id)
    delete_role(COMPUTE_ROLE, execute)


def delete_kb(execute: bool) -> None:
    ba = boto3.client("bedrock-agent", region_name=REGION)
    kbs = [k for k in ba.list_knowledge_bases()["knowledgeBaseSummaries"] if k["name"] == KB_NAME]
    if not kbs:
        log("kb: none")
    for kb in kbs:
        kid = kb["knowledgeBaseId"]
        for ds in ba.list_data_sources(knowledgeBaseId=kid)["dataSourceSummaries"]:
            log(f"data source {ds['dataSourceId']} -> delete")
            if execute:
                ba.delete_data_source(knowledgeBaseId=kid, dataSourceId=ds["dataSourceId"])
        log(f"kb {kid} -> delete")
        if execute:
            ba.delete_knowledge_base(knowledgeBaseId=kid)
            for _ in range(60):
                try:
                    ba.get_knowledge_base(knowledgeBaseId=kid)
                    time.sleep(5)
                except ClientError as e:
                    if gone(e):
                        break
                    raise


def delete_aoss(execute: bool) -> None:
    c = boto3.client("opensearchserverless", region_name=REGION)
    cols = c.batch_get_collection(names=[COLLECTION])["collectionDetails"]
    for col in cols:
        log(f"collection {COLLECTION} ({col['status']}) -> delete")
        if execute:
            c.delete_collection(id=col["id"])
    if not cols:
        log("collection: none")
    if execute and cols:
        for _ in range(60):
            if not c.batch_get_collection(names=[COLLECTION])["collectionDetails"]:
                break
            time.sleep(10)
    groups = c.batch_get_collection_group(names=[GROUP])["collectionGroupDetails"]
    for g in groups:
        log(f"collection group {GROUP} -> delete")
        if execute:
            c.delete_collection_group(id=g["id"])
    if not groups:
        log("collection group: none")
    for kind, name, api in POLICIES:
        try:
            if api == "access":
                c.get_access_policy(type=kind, name=name)
            else:
                c.get_security_policy(type=kind, name=name)
        except ClientError as e:
            if gone(e):
                log(f"{kind} policy {name}: none")
                continue
            raise
        log(f"{kind} policy {name} -> delete")
        if execute:
            if api == "access":
                c.delete_access_policy(type=kind, name=name)
            else:
                c.delete_security_policy(type=kind, name=name)


def delete_bucket(execute: bool) -> None:
    account = boto3.client("sts").get_caller_identity()["Account"]
    name = f"{PREFIX}{account}-usw2"
    s3 = boto3.resource("s3", region_name=REGION)
    b = s3.Bucket(name)
    try:
        b.meta.client.head_bucket(Bucket=name)
    except ClientError:
        log("bucket: none")
        return
    log(f"bucket {PREFIX}<ACCOUNT_ID>-usw2 -> empty and delete")
    if execute:
        b.object_versions.delete()
        b.objects.delete()
        b.delete()


def delete_budget(execute: bool) -> None:
    account = boto3.client("sts").get_caller_identity()["Account"]
    bc = boto3.client("budgets", region_name="us-east-1")
    try:
        bc.describe_budget(AccountId=account, BudgetName=BUDGET)
    except ClientError as e:
        if gone(e):
            log("budget: none")
            return
        raise
    log(f"budget {BUDGET} -> delete")
    if execute:
        bc.delete_budget(AccountId=account, BudgetName=BUDGET)


def remaining_tagged_resources() -> list[str]:
    client = boto3.client("resourcegroupstaggingapi", region_name=REGION)
    arns: list[str] = []
    for page in client.get_paginator("get_resources").paginate(
        TagFilters=[{"Key": "project", "Values": [PROJECT_TAG]}]
    ):
        arns += [r["ResourceARN"] for r in page["ResourceTagMappingList"]]
    return arns


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true", help="実際に削除する")
    ap.add_argument("--amplify-app-id", help="Amplify Hosting のアプリも削除する場合に指定")
    ap.add_argument("--keep-budget", action="store_true")
    args = ap.parse_args()
    require_region()
    ex = args.execute
    log("EXECUTE" if ex else "PLAN ONLY（--execute で削除）")
    delete_stack(ex)
    delete_amplify(args.amplify_app_id, ex)
    delete_kb(ex)
    delete_aoss(ex)
    delete_role(KB_ROLE, ex)
    delete_bucket(ex)
    if not args.keep_budget:
        delete_budget(ex)
    left = remaining_tagged_resources()
    log(f"tagged resources remaining (project={PROJECT_TAG}, {REGION}): {len(left)}")
    for arn in left:
        print("  ", arn.split(":")[2], arn.rsplit(":", 1)[-1][:80])


if __name__ == "__main__":
    main()
