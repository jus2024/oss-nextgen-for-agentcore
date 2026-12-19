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

## F-10 OCU が 0 に戻る時間と、CloudWatch の見方

- 何が起きたか: 検索 OCU（`SearchOCU`）は、最後のリクエストから約 10 分後に 0 になった（`docs/results/a2_ocu_timeline.txt`、5 分粒度）。インデックス OCU（`IndexingOCU`）は、同期の約 5 分後に 0 になった。復帰時の検索 OCU は 2、インデックス OCU は 1 で、公式の記述（検索 2 ワーカー、インデックス 1 ワーカー）と一致する。
- 落とし穴: 「試行直前 5 分の最大値」を OCU 状態にすると、0 に落ちる直前の 2.0 を拾って常に 2.0 に見える（`a2` の 5 試行すべてで `ocu_before_search_max=2.0`）。
- 回避策: 最小値を併記する（`ocu_before_search_min`）。撮り直した試行では 0.0 を確認した。

## F-11 ベースラインでも LLM が `warm_up_kb` を自発的に呼ぶことがある

- 何が起きたか: システムプロンプトに指示がないのに、`warm_up_kb` ツールが登録されていると、1/5 試行（`a2-none-02`）で LLM が `warm_up_kb` を呼んでから `search_kb` を呼んだ。ウォームアップ開始から検索開始まで約 2 秒で、Retrieve は 13,075 ms だった。
- 回避策: `none` モードではツールを登録しない（段階 1 では `KB_ENABLE_WARMUP_TOOL=0`、段階 2 で `warmupMode` ごとの切替に置換）。該当試行は撮り直した（`a2r-none-01`）。

## F-12 コンテナのベースイメージと `.python-version` の不一致で `agentcore dev` が起動しない

- 何が起きたか: テンプレートの Dockerfile は `python:3.12-slim-trixie`。`.python-version` に 3.13 を置いたため、イメージ内の `uv sync` が 3.13 を別途取得し、非 root ユーザーから見えず次のエラーになった。

  ```
  Fatal Python error: Failed to import encodings module
  ModuleNotFoundError: No module named 'encodings'
  ```
- 回避策: Dockerfile のベースを `python:3.13-slim-trixie` に変更した。

## F-13 `agentcore dev`（Container）は Docker デーモンが必要

- 何が起きたか: Docker が停止していると次のエラーになった。

  ```
  Cannot connect to the Docker daemon at unix:///Users/okamasa/.docker/run/docker.sock. Is the docker daemon running?
  ```
- 回避策: Docker Desktop を起動する。

## F-14 OCU 0 からの初回検索（Retrieve）の待ち時間（段階 1 の実測）

- 何が起きたか: 15 分アイドル後の初回 Retrieve が 12.6〜16.2 秒かかった（5 回、中央値 13.7 秒）。2 回目以降は約 0.5 秒。先行記事の 13〜16 秒と同水準。詳細は `docs/results/stage1_summary.md`。

## F-15 `agentcore deploy` が、同名プロジェクトの既存スタックを上書きした（要注意）

- 何が起きたか: CloudFormation のスタック名は `AgentCore-<プロジェクト名>-<ターゲット名>` で決まる。`agentcore create` で Project name=`agents`、ターゲットを既定の `default` にしたところ、同じアカウント・リージョンにあった別プロジェクトのスタック `AgentCore-agents-default`（以前の検証の残骸）と名前が一致した。`agentcore deploy` はこのスタックを更新し、片付け段階で既存のランタイム 2 つ（`AWSMCPAgent`、`AWSMCPAgentProd`）を削除した。スタックが `UPDATE_COMPLETE_CLEANUP_IN_PROGRESS` になってからは取り消せない。
- `agentcore deploy --dry-run` は「Check stack status ✓」と表示するだけで、既存スタックの更新になることは示さなかった。
- 回避策: プロジェクト名を一意にする（この検証では `nextgenwarmup`。スタック `AgentCore-nextgenwarmup-default`、ランタイム `nextgenwarmup_agents`）。デプロイ前に `aws cloudformation describe-stacks --stack-name AgentCore-<name>-<target>` で、スタックが存在しないことを確認する。
- 影響: 旧スタック `AgentCore-agents-default` には、誤って作られた検証用ランタイム `agents_agents` が残っている。所有者の確認待ちのため、現時点では触っていない。

## F-16 `agentcore` の CDK プロジェクトで、CLI とライブラリのバージョンが合わない

- 何が起きたか: 生成時の `aws-cdk-lib` が `^2.248.0` で、解決された 2.279.0 が CLI（`aws-cdk` 2.1126.0）より新しかった。

  ```
  CDK synth failed: This AWS CDK Toolkit is not compatible with the AWS CDK library used by your application. Please upgrade to the latest version.
  (Cloud assembly schema version mismatch: Maximum schema version supported is 54.x.x, but found 55.0.0. You need at least CLI version 2.1149.0 to read this manifest.
  ```
- 補足: `agentcore deploy` は、プロジェクトの `node_modules/aws-cdk` ではなく CLI に同梱のツールキットを使うようで、`aws-cdk` を更新しても直らなかった。
- 回避策: `aws-cdk-lib` を `2.257.0` に固定した（`@aws/agentcore-cdk` が要求する下限）。

## F-17 `agentcore create` の `.gitignore` は `deployed-state.json` を追跡対象にしている

- 何が起きたか: `agents/agentcore/.gitignore` に `!.cli/deployed-state.json` があり、デプロイ後のランタイム ARN、ロール ARN（アカウント ID を含む）がコミットされる。
- 回避策: 否定ルールを削除した。誤ってコミットしたものは、push 前に履歴から取り除いた。

## F-18 生成テンプレートの AG-UI サーバーでは `add_async_task` がそのまま使えない

- 何が起きたか: `agentcore create`（AG-UI）が作る `main.py` は ag-ui-strands の `create_strands_app`（FastAPI）で、`BedrockAgentCoreApp` を使わない。`add_async_task` / `complete_async_task` は `BedrockAgentCoreApp` のメソッドで、HealthyBusy の判定は `BedrockAgentCoreApp` の `/ping` が行う。
- 回避策: `BedrockAgentCoreApp` のインスタンスをタスク追跡にだけ使い、FastAPI 側の `/ping` で `core.get_current_ping_status()` を返すようにした（`create_strands_app(..., ping_path=None)`）。
- 確認: AgentCore Runtime 上で、ウォームアップ中は `/ping` が `HealthyBusy`（`tasks: 1`）、完了後に `Healthy` に戻った（`ping_status` イベントを CloudWatch Logs で確認）。init の応答（3.6 秒）を返した後もダミー検索は完走した（`Async task completed: kb_warmup (… Duration: 18.69s)`）。

## F-19 ランタイムの `/ping` は約 2 秒おきに呼ばれる

- 何が起きたか: CloudWatch Logs に `GET /ping` が約 2 秒間隔で出る。応答の中身は記録されないので、HealthyBusy を確かめるには状態の遷移を自分でログに出す必要がある。

## F-20 init と発話は、同じ runtimeSessionId なら同じ microVM で処理された

- 何が起きたか: `invoke_agent_runtime` の `runtimeSessionId` を AG-UI の `threadId` と同じ値（33 文字以上）にすると、init、各発話、status の応答に含めたプロセス識別子（`boot_id`）がすべて一致した。ウォームアップ状態（プロセス内メモリ）もセッション内で引き継がれた。

## F-21 テンプレートの `package-lock.json` が `package.json` と一致せず、`npm ci` が失敗する

- 何が起きたか: Amplify Hosting のビルド（`amplify.yml`）と同じ `npm ci` が次のエラーで止まった。

  ```
  npm error `npm ci` can only install packages when your package.json and package-lock.json or npm-shrinkwrap.json are in sync. Please update your lock file with `npm install` before continuing.
  npm error Invalid: lock file's @aws-sdk/types@3.973.12 does not satisfy @aws-sdk/types@3.975.2
  npm error Invalid: lock file's @smithy/types@4.14.3 does not satisfy @smithy/types@4.21.0
  ```
- 回避策: `npm install` で lock ファイルを作り直した。

## F-22 テンプレートの API Route はセッション ID を送らない

- 何が起きたか: テンプレートの `sigv4Fetch` は `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` を付けない（Memory 用の TODO コメントのみ）。付けないと、init と以降の発話が同じ microVM に届く保証がなく、プロセス内に持つウォームアップ状態を共有できない。
- 回避策: AG-UI の `threadId` を runtimeSessionId として署名対象ヘッダーに入れた（`src/lib/agent/agentcoreFetch.ts`。33 文字未満なら延長）。CopilotKit の threadId は UUID（36 文字）。

## F-23 `NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN` はビルド時に埋め込まれる

- 何が起きたか: `NEXT_PUBLIC_` 接頭辞の環境変数は Next.js のビルド時にインライン化されるため、API Route（サーバー側）でもビルド時の値が使われた。ビルド後に値を変えても反映されない。
- 回避策: Amplify Hosting ではビルド前に環境変数を設定する。

## F-24 CopilotKit v2 の `connectAgent` は HttpAgent ではリクエストを送らない

- 何が起きたか: ページ表示時に CopilotKit が呼ぶ `connectAgent` は、`@ag-ui/client` の `HttpAgent` では `connect()` が NotSupported になり、AgentCore には何も届かない。画面を開いた時点の init は、別途送る必要がある。
- 対応: init と状態確認（status）は `/api/warmup` から送る。チャットの run とは別のリクエストなので、同じスレッドの run の重複（ag-ui-strands が拒否する）とも衝突しない。

## F-25 ウォームアップは「先行時間の分だけ」待ちを減らす

- 何が起きたか: OCU 0 からの復帰には、最初のリクエストから約 14 秒（none の Retrieve 中央値 14.5 秒）かかる。復帰中に届いた検索は、ウォームアップとほぼ同時に終わった。agent パターンでは、エージェントが規程の質問の 1 つ前の発話で `warm_up_kb` を呼んだが、検索までの先行時間が 7 秒前後しかなく、16 回すべて間に合わなかった（Retrieve 中央値 10.4 秒）。画面表示時の init（先行時間 約 15 秒）では 16 回中 11 回が間に合い、Retrieve 中央値は 1.3 秒になった。
- 示唆: 隠しきるには、検索の 15 秒程度前に起動する必要がある。エージェントの判断だけでは、会話の進みが速いと時間が足りない。

## F-26 Retrieve 経由のウォームアップは、復帰後の検索より時間がかかることがある

- 何が起きたか: ウォームアップ（`Retrieve`、クエリ「規程」、top_k=1）の所要は中央値 13.6〜16.9 秒、最大 32.0 秒で、none の初回検索（中央値 14.5 秒）と同程度かそれ以上だった。最初の Retrieve には、埋め込みモデルの呼び出しと、新しい microVM での boto3 クライアントの初期化（KB_ID の名前解決を含む）も含まれる。
- 未確認: `SEARCH_BACKEND=opensearch` の `match_all size=1`（ブログ推奨の軽量クエリ）と比べて復帰が速いかは、今回は計測していない。

## F-27 Cost Explorer の反映は 1 日以上遅れる

- 何が起きたか: 計測の翌日時点で、Cost Explorer には前日（UTC）分の一部しか出ていなかった（Amazon OpenSearch Service $0.72、Claude Sonnet 4.6 $0.24 など）。最終的な費用は 24〜48 時間後に確認する。

## F-28 作成直後のコンピューティングロールを Amplify に割り当てると失敗する

- 何が起きたか: IAM ロールを作った直後に `update_app(computeRoleArn=...)` を呼ぶと、次のエラーになった。約 20 秒後の再試行で成功した。

  ```
  BadRequestException: An error occurred (BadRequestException) when calling the UpdateApp operation: The compute role provided cannot be assumed by Amplify. Please verify the role exists and has the correct trust relationship.
  ```
- 原因: IAM の伝播待ち（信頼ポリシーの内容は変えずに成功した）。
- 回避策: `scripts/amplify_compute_role.py` で 10 秒間隔の再試行を入れた。

## F-29 テンプレートの API Route は Cognito トークンの存在しか確認しない

- 何が起きたか: `/api/copilotkit` は `Authorization: Bearer ` で始まるかだけを見ていた。公開 URL に対して、でたらめなトークン（`Bearer x`）で AgentCore まで届いた（LLM 費用と OCU の起動を第三者が発生させられる）。
- 回避策: `aws-jwt-verify` で Cognito のアクセストークンを検証する（署名、発行者、client_id、`token_use=access`、有効期限）。User Pool の情報は、ビルドで生成される `amplify_outputs.json` から読み、読めない場合は拒否する（`src/lib/agent/verifyAuth.ts`）。確認: トークンなし・でたらめ・形式だけの JWT・ID トークンは 401、正しいアクセストークンは 200。

## F-30 CopilotKit v2 のチャットが崩れる（スタイルの読み込み先と CSS レイヤー）

- 何が起きたか: v2 の `CopilotChat` を使いながら v1 のスタイル（`@copilotkit/react-ui/styles.css`）を読み込んでいたため、入力欄やボタンがほぼ素の HTML で表示された。v2 のスタイル（`@copilotkit/react-core/v2/styles.css`）に変えても、メッセージの余白と中央寄せが効かなかった。
- 原因: テンプレートの `globals.css` の `* { margin: 0; padding: 0 }` がレイヤー外にあり、Tailwind v4 の `@layer utilities` に入っている CopilotKit のユーティリティ（`mx-auto`、`px-*` など）より優先された。
- 回避策: リセットを `@layer reset` に入れた。あわせて、開発用インスペクタ（右上の「CopilotKit 2.0 is almost here」）を `enableInspector={false}` で消した。

## F-31 Amplify Hosting 経由では回答がストリーミングされない（既知）

- 何が起きたか: デプロイ環境では、回答の「最初の文字」と「完了」がほぼ同時だった（例: 1.9 / 1.9 秒、6.5 / 6.5 秒、13.4 / 13.4 秒）。ローカルの `next start` では 1.4 / 3.9 秒で、途中から表示された。Amplify Hosting の SSR が SSE をまとめて返すため。別プロジェクトで検証済みの既知事象。
- 影響: 段階 2 の計測（AgentCore を直接呼ぶ）には影響しない。画面の体感では、回答の表示が完了時刻まで遅れる。

## F-32 画面からの init は、直接呼ぶより遅い

- 何が起きたか: Amplify Hosting の画面から送る init の応答は 6.2〜6.7 秒だった（ドライバから直接呼ぶ段階 2 では中央値 1.76 秒、最大 3.0 秒）。SSR の Lambda と AgentCore の microVM の起動が重なるためと見ている（未切り分け）。ウォームアップの起動は init 処理の先頭で行うため、この遅れはウォームアップの開始には影響しにくい。
- 画面での実測（fixed、15 分以上のアイドル後）: ウォームアップ所要 27.5 秒と 15.6 秒。どちらも完了後に質問し、KB 検索を含む回答は 6.5〜6.8 秒（ストリーミングなしで完了まで）。

## F-33 画面での 2 回の試行の内訳（既存ログのみで分解）

AgentCore Runtime のログ（BENCH イベントと OTel のスパン、`spans` ストリーム）と CloudWatch の OCU から分解した。時刻は init の受信を 0 とする。両方とも fixed、直前 20 分以上 SearchOCU / IndexingOCU は 0。

| 項目 | 1 回目（ab0dc23a） | 2 回目（201853f4） |
|---|---|---|
| ウォームアップの `ListKnowledgeBases`（KB_ID の解決） | 0.11 秒 | 0.10 秒 |
| ウォームアップの `Retrieve`（OCU 0 からの復帰を含む） | **27.24 秒** | **15.29 秒** |
| 1 発話目（雑談、KB なし）の受信 | +19.40 秒（LLM 1.57 秒） | +4.95 秒（LLM 1.58 秒） |
| 規程の質問の受信 | +48.34 秒 | +36.50 秒 |
| 質問の `Retrieve` | 1.22 秒 | 1.05 秒 |
| 質問のサーバー処理全体（LLM → Retrieve → LLM） | 6.41 秒（1.51 + 1.22 + 3.66） | 5.88 秒（1.61 + 1.05 + 3.21） |
| 画面に表示された所要時間 | 6.8 秒 | 6.5 秒 |

- 1 回目と 2 回目のウォームアップ所要の差（27.5 秒と 15.6 秒）は、ほぼすべて `Retrieve` 1 回の所要の差だった。KB_ID の解決や microVM 側の処理ではない。OCU 0 からの復帰時間そのもののばらつきで、段階 2 の範囲（fixed 10.2〜25.3 秒、agent 最大 32.0 秒）とも合う。
- 画面の質問の `Retrieve`（1.22 秒、1.05 秒）は、段階 2 の fixed で検索前にウォームアップが完了していた 11 試行の範囲（0.52〜2.85 秒、中央値 0.75 秒）に入る。
- 画面の所要時間とサーバー処理の差は 0.4〜0.6 秒で、Amplify Hosting の SSR と通信の分。

## F-34 ウォームアップのツールがないと、エージェントは先回りで本検索をして利用者を待たせる

- 何が起きたか: 画面の none モードで、「来月、大阪へ出張することになりそうです。申請のことは後で相談させてください。」のような予告の発話に対し、エージェントが自分の判断で `search_kb` を呼んだ（2/2 回）。OCU 0 からの検索になり、雑談のつもりの発話で 24〜27 秒待った。agent モード（`warm_up_kb` あり）では、同じ発話で `warm_up_kb` だけを呼び（2/2 回）、2.5〜6.5 秒で返した。詳細は `docs/results/ui_trials.md`。
- 示唆: ウォームアップ用のツールを渡すと、エージェントは「今は検索しないが、もうすぐ検索しそう」という場面で、利用者を待たせない選択をした。
