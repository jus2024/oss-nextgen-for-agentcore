"""scripts 共通: リージョン固定、タグ、名前接頭辞。"""
import os
import sys

REGION = "us-west-2"
PROJECT_TAG = os.environ.get("PROJECT_TAG", "nextgen-warmup")
PREFIX = "nextgen-warmup-"


def require_region() -> str:
    """us-west-2 以外が指定されていたら終了する。"""
    for var in ("AWS_REGION", "AWS_DEFAULT_REGION"):
        v = os.environ.get(var)
        if v and v != REGION:
            sys.exit(f"{var}={v} は不可。この検証は {REGION} のみ。")
    os.environ["AWS_REGION"] = REGION
    os.environ["AWS_DEFAULT_REGION"] = REGION
    return REGION


def tags_kv() -> list[dict]:
    """boto3 の Tags 形式（Key/Value）。"""
    return [{"Key": "project", "Value": PROJECT_TAG}]


def tags_lower_kv() -> list[dict]:
    """OpenSearch Serverless の tags 形式（key/value）。"""
    return [{"key": "project", "value": PROJECT_TAG}]
