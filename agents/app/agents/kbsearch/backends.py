"""検索バックエンド。SEARCH_BACKEND=retrieve|opensearch で差し替える。"""
import json
import os
import time
from dataclasses import dataclass
from typing import Protocol

import boto3

REGION = os.environ.get("AWS_REGION", "us-west-2")
EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"


@dataclass
class Hit:
    text: str
    doc_id: str
    score: float


class SearchBackend(Protocol):
    name: str

    def search(self, query: str, top_k: int = 5) -> list[Hit]: ...

    def warmup(self) -> None:
        """OCU を起こすための軽量クエリ。"""


class RetrieveBackend:
    name = "retrieve"

    def __init__(self) -> None:
        self.kb_id = os.environ.get("KB_ID") or self._resolve_kb_id()
        self.client = boto3.client("bedrock-agent-runtime", region_name=REGION)

    @staticmethod
    def _resolve_kb_id() -> str:
        """KB_ID が未設定なら KB_NAME（既定 nextgen-warmup-kb）で探す。デプロイ設定に ID を残さないため。"""
        name = os.environ.get("KB_NAME", "nextgen-warmup-kb")
        ba = boto3.client("bedrock-agent", region_name=REGION)
        for page in ba.get_paginator("list_knowledge_bases").paginate():
            for kb in page["knowledgeBaseSummaries"]:
                if kb["name"] == name:
                    return kb["knowledgeBaseId"]
        raise RuntimeError(f"knowledge base '{name}' not found in {REGION}")

    def search(self, query: str, top_k: int = 5) -> list[Hit]:
        r = self.client.retrieve(
            knowledgeBaseId=self.kb_id, retrievalQuery={"text": query},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": top_k}})
        hits = []
        for x in r["retrievalResults"]:
            uri = x.get("location", {}).get("s3Location", {}).get("uri", "")
            hits.append(Hit(text=x["content"]["text"], doc_id=uri.rsplit("/", 1)[-1].removesuffix(".txt"),
                            score=float(x.get("score", 0.0))))
        return hits

    def warmup(self) -> None:
        self.search(os.environ.get("WARMUP_QUERY", "規程"), top_k=1)


class OpenSearchBackend:
    """Retrieve が NextGen で失敗した場合の代替。Titan で埋め込み → aoss へ k-NN クエリ。"""

    name = "opensearch"

    def __init__(self) -> None:
        from opensearchpy import AWSV4SignerAuth, OpenSearch, RequestsHttpConnection
        self.index = os.environ.get("AOSS_INDEX", "bedrock-knowledge-base-default-index")
        host = os.environ["AOSS_ENDPOINT"].removeprefix("https://")
        auth = AWSV4SignerAuth(boto3.Session().get_credentials(), REGION, "aoss")
        self.os = OpenSearch(hosts=[{"host": host, "port": 443}], http_auth=auth, use_ssl=True,
                             connection_class=RequestsHttpConnection, timeout=60, pool_maxsize=4)
        self.bedrock = boto3.client("bedrock-runtime", region_name=REGION)

    def _embed(self, text: str) -> list[float]:
        r = self.bedrock.invoke_model(modelId=EMBED_MODEL_ID, body=json.dumps(
            {"inputText": text, "dimensions": 1024, "normalize": True}))
        return json.loads(r["body"].read())["embedding"]

    def search(self, query: str, top_k: int = 5) -> list[Hit]:
        body = {"size": top_k, "query": {"knn": {"bedrock-knowledge-base-default-vector": {
            "vector": self._embed(query), "k": top_k}}}}
        r = self.os.search(index=self.index, body=body)
        hits = []
        for h in r["hits"]["hits"]:
            src = h["_source"]
            meta = src.get("AMAZON_BEDROCK_METADATA", "")
            try:
                uri = json.loads(meta).get("source", "") if isinstance(meta, str) else ""
            except ValueError:
                uri = ""
            hits.append(Hit(text=src.get("AMAZON_BEDROCK_TEXT_CHUNK", ""),
                            doc_id=uri.rsplit("/", 1)[-1].removesuffix(".txt"), score=float(h["_score"])))
        return hits

    def warmup(self) -> None:
        self.os.search(index=self.index, body={"size": 1, "query": {"match_all": {}}})


_backend: SearchBackend | None = None


def get_backend() -> SearchBackend:
    global _backend
    if _backend is None:
        kind = os.environ.get("SEARCH_BACKEND", "retrieve")
        _backend = OpenSearchBackend() if kind == "opensearch" else RetrieveBackend()
    return _backend


def timed_search(query: str, top_k: int = 5) -> tuple[list[Hit], float]:
    b = get_backend()
    t0 = time.time()
    hits = b.search(query, top_k)
    return hits, time.time() - t0
