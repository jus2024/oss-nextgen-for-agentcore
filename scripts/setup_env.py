#!/usr/bin/env python3
"""NextGen 検証環境を作る（冪等）。us-west-2 固定。

作成順: s3 → policies(encryption/network) → group → collection → role → access → index → kb → datasource → ingest
状態は .state/env.json に保存する（gitignore 済み。ARN やアカウント ID を含むためコミットしない）。

使い方:
  python scripts/setup_env.py --dry-run
  python scripts/setup_env.py                 # 全ステップ
  python scripts/setup_env.py --step index    # 個別ステップ
"""
import argparse
import json
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
from lib.aoss_http import aoss_request
from lib.common import (
    PREFIX,
    PROJECT_TAG,
    REGION,
    require_region,
    tags_kv,
    tags_lower_kv,
)

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".state" / "env.json"

GROUP = PREFIX + "cg"
COLLECTION = PREFIX + "vec"
POLICY_ENC = PREFIX + "enc"
POLICY_NET = PREFIX + "net"
POLICY_DATA = PREFIX + "data"
ROLE = PREFIX + "kb-role"
KB_NAME = PREFIX + "kb"
DS_NAME = PREFIX + "ds"
INDEX = "bedrock-knowledge-base-default-index"
VECTOR_FIELD = "bedrock-knowledge-base-default-vector"
TEXT_FIELD = "AMAZON_BEDROCK_TEXT_CHUNK"
META_FIELD = "AMAZON_BEDROCK_METADATA"
EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"
DIM = 1024
STEPS = ["s3", "policies", "group", "collection", "role", "access", "index", "kb", "datasource", "ingest"]


def load() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(st: dict) -> None:
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(st, indent=2))


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def aoss():
    return boto3.client("opensearchserverless", region_name=REGION)


def ident(st: dict) -> None:
    if "account" not in st:
        sts = boto3.client("sts")
        i = sts.get_caller_identity()
        st["account"] = i["Account"]
        st["caller_arn"] = i["Arn"]
        st["bucket"] = f"{PREFIX}{i['Account']}-usw2"
        save(st)


def step_s3(st: dict) -> None:
    s3 = boto3.client("s3", region_name=REGION)
    b = st["bucket"]
    try:
        s3.head_bucket(Bucket=b)
    except ClientError:
        s3.create_bucket(Bucket=b, CreateBucketConfiguration={"LocationConstraint": REGION})
        log(f"created bucket {b}")
    s3.put_bucket_tagging(Bucket=b, Tagging={"TagSet": tags_kv()})
    s3.put_public_access_block(Bucket=b, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    docs = sorted((ROOT / "data" / "corpus").glob("doc-*.txt"))
    if len(docs) != 60:
        sys.exit("data/corpus に 60 件ない。scripts/corpus/generate_corpus.py を先に実行")
    for p in docs:
        s3.upload_file(str(p), b, f"corpus/{p.name}", ExtraArgs={"ContentType": "text/plain; charset=utf-8"})
    log(f"uploaded {len(docs)} docs to s3://{b}/corpus/")


def _create_policy(c, kind: str, name: str, policy: list | dict, create_fn) -> None:
    try:
        create_fn(type=kind, name=name, policy=json.dumps(policy))
        log(f"created {kind} policy {name}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConflictException":
            log(f"{kind} policy {name} exists")
        else:
            raise


def step_policies(st: dict) -> None:
    c = aoss()
    _create_policy(c, "encryption", POLICY_ENC,
                   {"Rules": [{"ResourceType": "collection", "Resource": [f"collection/{COLLECTION}"]}],
                    "AWSOwnedKey": True}, c.create_security_policy)
    _create_policy(c, "network", POLICY_NET,
                   [{"Rules": [{"ResourceType": "collection", "Resource": [f"collection/{COLLECTION}"]}],
                     "AllowFromPublic": True}], c.create_security_policy)


def step_group(st: dict) -> None:
    c = aoss()
    got = c.batch_get_collection_group(names=[GROUP])["collectionGroupDetails"]
    if got:
        log(f"group {GROUP} exists: {got[0].get('capacityLimits')}")
        return
    c.create_collection_group(
        name=GROUP, standbyReplicas="ENABLED", generation="NEXTGEN", tags=tags_lower_kv(),
        capacityLimits={"minIndexingCapacityInOCU": 0, "maxIndexingCapacityInOCU": 4,
                        "minSearchCapacityInOCU": 0, "maxSearchCapacityInOCU": 4})
    log(f"created collection group {GROUP} (NEXTGEN, OCU 0..4)")


def step_collection(st: dict) -> None:
    c = aoss()
    got = c.batch_get_collection(names=[COLLECTION])["collectionDetails"]
    if not got:
        c.create_collection(name=COLLECTION, type="VECTORSEARCH", collectionGroupName=GROUP,
                            tags=tags_lower_kv())
        log(f"created collection {COLLECTION}")
    for _ in range(60):
        d = c.batch_get_collection(names=[COLLECTION])["collectionDetails"][0]
        if d["status"] == "ACTIVE":
            st["collection_arn"] = d["arn"]
            st["collection_id"] = d["id"]
            st["collection_endpoint"] = d["collectionEndpoint"]
            save(st)
            log(f"collection ACTIVE endpoint={d['collectionEndpoint']}")
            return
        time.sleep(10)
    sys.exit("collection が ACTIVE にならない")


def step_role(st: dict) -> None:
    iam = boto3.client("iam")
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "bedrock.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": st["account"]},
                      "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock:{REGION}:{st['account']}:knowledge-base/*"}}}]}
    try:
        r = iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust),
                            Tags=tags_kv(), Description="nextgen-warmup KB role")
        log(f"created role {ROLE}")
        st["role_arn"] = r["Role"]["Arn"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "EntityAlreadyExists":
            raise
        st["role_arn"] = iam.get_role(RoleName=ROLE)["Role"]["Arn"]
    policy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "bedrock:InvokeModel",
         "Resource": f"arn:aws:bedrock:{REGION}::foundation-model/{EMBED_MODEL_ID}"},
        {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": f"arn:aws:s3:::{st['bucket']}"},
        {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{st['bucket']}/*"},
        {"Effect": "Allow", "Action": "aoss:APIAccessAll", "Resource": st["collection_arn"]}]}
    iam.put_role_policy(RoleName=ROLE, PolicyName=PREFIX + "kb-policy", PolicyDocument=json.dumps(policy))
    save(st)


def step_access(st: dict) -> None:
    c = aoss()
    policy = [{"Rules": [
        {"ResourceType": "collection", "Resource": [f"collection/{COLLECTION}"],
         "Permission": ["aoss:CreateCollectionItems", "aoss:DescribeCollectionItems",
                        "aoss:UpdateCollectionItems", "aoss:DeleteCollectionItems"]},
        {"ResourceType": "index", "Resource": [f"index/{COLLECTION}/*"],
         "Permission": ["aoss:CreateIndex", "aoss:DescribeIndex", "aoss:UpdateIndex", "aoss:DeleteIndex",
                        "aoss:ReadDocument", "aoss:WriteDocument"]}],
        "Principal": [st["role_arn"], st["caller_arn"]]}]
    _create_policy(c, "data", POLICY_DATA, policy, c.create_access_policy)
    log("waiting 60s for data access policy propagation")
    time.sleep(60)


INDEX_BODY = {
    "settings": {"index": {"knn": True}},
    "mappings": {"properties": {
        VECTOR_FIELD: {"type": "knn_vector", "dimension": DIM,
                       "method": {"name": "hnsw", "space_type": "l2"}},  # engine / mode は入れない
        TEXT_FIELD: {"type": "text"},
        META_FIELD: {"type": "text", "index": False}}},
}


def step_index(st: dict) -> None:
    ep = st["collection_endpoint"]
    deadline = time.time() + 300
    while True:
        r = aoss_request("PUT", ep, INDEX, INDEX_BODY)
        log(f"PUT {INDEX} -> {r.status_code} {r.text[:300]}")
        if r.status_code in (200, 201):
            return
        if "resource_already_exists" in r.text:
            return
        if r.status_code == 403 and time.time() < deadline:
            time.sleep(15)  # ポリシー伝播待ち
            continue
        sys.exit(f"index 作成失敗 status={r.status_code} body={r.text}")


def step_kb(st: dict) -> None:
    ba = boto3.client("bedrock-agent", region_name=REGION)
    for kb in ba.list_knowledge_bases()["knowledgeBaseSummaries"]:
        if kb["name"] == KB_NAME:
            st["kb_id"] = kb["knowledgeBaseId"]
            save(st)
            log(f"kb exists {kb['knowledgeBaseId']}")
            return
    for attempt in range(10):
        try:
            r = ba.create_knowledge_base(
                name=KB_NAME, roleArn=st["role_arn"], tags={"project": PROJECT_TAG},
                knowledgeBaseConfiguration={"type": "VECTOR", "vectorKnowledgeBaseConfiguration": {
                    "embeddingModelArn": f"arn:aws:bedrock:{REGION}::foundation-model/{EMBED_MODEL_ID}",
                    "embeddingModelConfiguration": {"bedrockEmbeddingModelConfiguration": {
                        "dimensions": DIM, "embeddingDataType": "FLOAT32"}}}},
                storageConfiguration={"type": "OPENSEARCH_SERVERLESS", "opensearchServerlessConfiguration": {
                    "collectionArn": st["collection_arn"], "vectorIndexName": INDEX,
                    "fieldMapping": {"vectorField": VECTOR_FIELD, "textField": TEXT_FIELD,
                                     "metadataField": META_FIELD}}})
            st["kb_id"] = r["knowledgeBase"]["knowledgeBaseId"]
            save(st)
            log(f"created kb {st['kb_id']}")
            return
        except ClientError as e:
            msg = e.response["Error"]["Message"]
            log(f"create_knowledge_base attempt {attempt}: {e.response['Error']['Code']}: {msg}")
            if attempt == 9 or "ValidationException" not in e.response["Error"]["Code"]:
                raise
            time.sleep(20)  # IAM / ポリシー伝播待ち


def step_datasource(st: dict) -> None:
    ba = boto3.client("bedrock-agent", region_name=REGION)
    for ds in ba.list_data_sources(knowledgeBaseId=st["kb_id"])["dataSourceSummaries"]:
        if ds["name"] == DS_NAME:
            st["ds_id"] = ds["dataSourceId"]
            save(st)
            return
    r = ba.create_data_source(
        knowledgeBaseId=st["kb_id"], name=DS_NAME,
        dataSourceConfiguration={"type": "S3", "s3Configuration": {
            "bucketArn": f"arn:aws:s3:::{st['bucket']}", "inclusionPrefixes": ["corpus/"]}})
    st["ds_id"] = r["dataSource"]["dataSourceId"]
    save(st)
    log(f"created data source {st['ds_id']}")


def count_docs(st: dict) -> int:
    r = aoss_request("GET", st["collection_endpoint"], f"{INDEX}/_count", timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"_count status={r.status_code} body={r.text}")
    return r.json()["count"]


def step_ingest(st: dict) -> None:
    ba = boto3.client("bedrock-agent", region_name=REGION)
    j = ba.start_ingestion_job(knowledgeBaseId=st["kb_id"], dataSourceId=st["ds_id"])["ingestionJob"]
    jid = j["ingestionJobId"]
    log(f"ingestion job {jid} started")
    while True:
        j = ba.get_ingestion_job(knowledgeBaseId=st["kb_id"], dataSourceId=st["ds_id"],
                                 ingestionJobId=jid)["ingestionJob"]
        log(f"  status={j['status']} stats={j.get('statistics')}")
        if j["status"] in ("COMPLETE", "FAILED", "STOPPED"):
            break
        time.sleep(15)
    if j["status"] != "COMPLETE":
        sys.exit(f"ingestion {j['status']}: {j.get('failureReasons')}")
    prev, stable = -1, 0
    for _ in range(60):  # 10 秒間隔、連続 3 回同値で安定、上限 10 分
        n = count_docs(st)
        log(f"  _count={n}")
        stable = stable + 1 if n == prev else 0
        prev = n
        if stable >= 2 and n > 0:
            st["index_count"] = n
            save(st)
            log(f"_count stable at {n}")
            return
        time.sleep(10)
    sys.exit("_count が安定しない")


FUNCS = {s: globals()[f"step_{s}"] for s in STEPS}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=STEPS)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    require_region()
    steps = [args.step] if args.step else STEPS
    if args.dry_run:
        print("plan:", " -> ".join(steps))
        print(f"region={REGION} group={GROUP}(NEXTGEN OCU 0..4) collection={COLLECTION} kb={KB_NAME}")
        print(f"index={INDEX} dim={DIM} (engine/mode なし) tag project={PROJECT_TAG}")
        return
    st = load()
    ident(st)
    for s in steps:
        log(f"== step {s}")
        FUNCS[s](st)
        save(st)


if __name__ == "__main__":
    main()
