# 遭遇したことの一覧

形式: 事象 / 何が起きたか / 回避策。エラーメッセージは原文。アカウント ID などはプレースホルダ。

## F-01 NextGen のコレクション作成は通るが、ボディ付きの署名つきリクエストが 403 になる

- 何が起きたか: SigV4（service=`aoss`）で `PUT <index>` を送ると、データアクセスポリシーを作って 3 分以上待っても 403 が続いた。`GET _cat/indices`（ボディなし）は 200 だった。ポリシーの内容、IAM 権限（Administrators グループ）には問題がなかった。

  ```
  {"status":403,"request-id":"…","error":{"reason":"403 Forbidden","type":"Forbidden"}}
  ```
- 原因: `x-amz-content-sha256` ヘッダーを付けずに botocore の `SigV4Auth` で署名していた。OpenSearch Serverless はこのヘッダーが必要。
- 回避策: ペイロードの SHA-256 を `x-amz-content-sha256` ヘッダーに入れて署名する（`scripts/lib/aoss_http.py`）。opensearch-py の `AWSV4SignerAuth` は自動で付ける。
- 補足: ブログの「ポリシー作成後 30〜60 秒待つ。403 ならリトライ」という手順に従って待っても直らないので、伝播待ちと取り違えやすい。

## F-02 KB と NextGen の組み合わせ（公式記述の食い違い）

- 食い違い: ブログ "Selecting a vector store for Amazon Bedrock Knowledge Bases" に、「NextGen collections (generally available May 2026) aren’t yet compatible with the Amazon Bedrock Knowledge Bases Retrieve API」と「Amazon Bedrock Knowledge Bases now supports Amazon OpenSearch Serverless NextGen collections」が併存する。
- 実機の結果（us-west-2、2026-05 時点）:
  - KB 作成: 成功（`OPENSEARCH_SERVERLESS`、インデックスは engine / mode なし）
  - 同期: 60 文書 → `_count`=300 で安定、失敗 0
  - Retrieve: 成功。質問 20 件で top5 に正解 20/20、top1 18/20
- 結論: この構成では Retrieve は動いた。`SEARCH_BACKEND=opensearch` への切替は未使用（実装は保持）。

## F-03 インデックスの engine / mode を省略しても作成できる

- 何が起きたか: `knn_vector` に `method: {name: hnsw, space_type: l2}` だけを指定（engine なし、mode なし）して作成できた。応答は `{"acknowledged":true,"shards_acknowledged":false,...}`。`method` 自体を省略した 4 次元のテストインデックスも作成できた。
- 注意: 公式ブログのインデックス例は `"engine": "faiss"` を含む。

## F-04 `agentcore create` が入れ子の git リポジトリを作る

- 何が起きたか: `agents/` に `.git` が作られ（`Initialize git repository`）、親リポジトリからはサブモジュール相当に見える。
- 回避策: `agents/.git` を削除した。

## F-05 `agentcore create` の venv が Python 3.14 で、ag-ui-strands 非対応

- 何が起きたか: 生成された `.venv` と `agentcore.json` の `runtimeVersion` が `PYTHON_3_14` だった。Dockerfile は `python:3.12-slim-trixie`。
- 回避策: `.python-version` を 3.13 にして venv を作り直し、`runtimeVersion` を `PYTHON_3_13` に変更した。

## F-06 既定のモデル ID（Sonnet 4.5）が使えない

- 何が起きたか: 生成テンプレートの既定 `global.anthropic.claude-sonnet-4-5-20250929-v1:0` で次のエラーになった。

  ```
  An error occurred (ResourceNotFoundException) when calling the ConverseStream operation: Access denied. This Model is marked by provider as Legacy and you have not been actively using the model in the last 30 days. Please upgrade to an active model on Amazon Bedrock
  ```
- 回避策: 既定を `global.anthropic.claude-sonnet-4-6`（ACTIVE）に変更。`MODEL_ID` 環境変数で切替可能。

## F-07 OpenSearch Serverless のセキュリティポリシーはタグ非対応

- 何が起きたか: `create_security_policy` / `create_access_policy` に tags 引数がない。
- 回避策: 名前接頭辞 `nextgen-warmup-` で識別し、teardown は名前で削除する。

## F-08 質問文とタイトルの語彙衝突で検索が外れる

- 何が起きたか: 「債権管理規程に基づく申請書類の保存期間は…」が、タイトルに「保存期間」を含む別文書（文書保存期間規程）を上位にした（top5 19/20）。
- 回避策: 質問文に対象行為を加えて曖昧さを減らした（top5 20/20）。KB の不具合ではない。

## F-09 CloudWatch のディメンション（NextGen）

- 何が起きたか: `SearchOCU` / `IndexingOCU` はコレクション単位ではなく、ディメンション `ClientId` + `CollectionGroupId` + `CollectionGroupName` で出る（namespace `AWS/AOSS`）。コレクション単位のメトリクスは `SearchRequestCount` などで、OCU は出ない。
