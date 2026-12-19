"""OpenSearch Serverless データプレーンへの SigV4 署名つき HTTP 呼び出し。"""
import hashlib
import json

import boto3
import requests
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest


def aoss_request(method: str, endpoint: str, path: str, body: dict | None = None,
                 region: str = "us-west-2", timeout: float = 120.0) -> requests.Response:
    """SigV4（service=aoss）で署名して送る。レスポンスは呼び出し側で判定する。"""
    url = endpoint.rstrip("/") + "/" + path.lstrip("/")
    data = json.dumps(body) if body is not None else None
    # aoss は x-amz-content-sha256 を署名対象に含める必要がある（無いと 403）
    payload_hash = hashlib.sha256((data or "").encode("utf-8")).hexdigest()
    headers = {"Content-Type": "application/json", "x-amz-content-sha256": payload_hash}
    creds = boto3.Session().get_credentials().get_frozen_credentials()
    req = AWSRequest(method=method, url=url, data=data, headers=headers)
    SigV4Auth(creds, "aoss", region).add_auth(req)
    return requests.request(method, url, data=data, headers=dict(req.headers), timeout=timeout)
