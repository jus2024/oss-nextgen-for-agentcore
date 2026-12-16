# 要件定義: AgentCore × OpenSearch Serverless NextGen ウォームアップ検証

## 1. 目的

OpenSearch Serverless NextGen（scale to zero）を Bedrock Knowledge Bases のベクトルストアにし、AgentCore Runtime 上の Strands エージェントから検索する。OCU 0 からの初回検索で出る待ち時間（公式ドキュメント: 10〜30 秒、ブログ: 約 10 秒、先行記事の実測: 13〜16 秒）を、エージェント側のウォームアップ（事前のダミー検索）で隠せるかを検証する。

担当範囲は実装、計測、ハマりどころの記録まで。記事化は別担当。

## 2. 制約（全段階共通）

| ID | 制約 |
|----|------|
| C-1 | リージョンは us-west-2 のみ。他リージョンにリソースを作らない |
| C-2 | 予算上限は検証全体で $40。コレクショングループの最大 OCU は indexing=4 / search=4 |
| C-3 | 見積り OCU 費用が $32（上限の 8 割）を超えそうなら計測を自動停止する |
| C-4 | 全リソースに tag `project=nextgen-warmup` を付ける（タグ非対応リソースは名前接頭辞 `nextgen-warmup-` で識別） |
| C-5 | teardown スクリプトで全リソースを削除できる |
| C-6 | シークレット、アカウント ID、ARN をコミットしない。設定は環境変数と `.env`（gitignore 済み）。文書では `<ACCOUNT_ID>` 等のプレースホルダ |
| C-7 | 仕様は公式ドキュメントと AWS MCP で確認してから実装する |
| C-8 | 実装は feature ブランチで行う。段階ごとに停止し、ユーザー確認を取る |
| C-9 | LLM は Bedrock の Sonnet 級を既定とし、環境変数 `MODEL_ID` で切り替える |

## 3. 機能要件

### 段階1: 手元で基礎検証

- R1.1 `scripts/` に boto3 で NextGen 環境を作る Python スクリプトを置く。作成対象は、コレクショングループ（NEXTGEN、min OCU=0、max=4）、暗号化・ネットワーク・データアクセスの各ポリシー、VECTORSEARCH コレクション、ベクトルインデックス、KB 用 IAM ロール、KB、S3 データソース、同期（ingestion job）。
- R1.2 インデックスのマッピングに `engine` と `mode` を入れない。
- R1.3 KB ロールのデータアクセスポリシーに `aoss:UpdateIndex` を含める。
- R1.4 インデックス作成は SigV4 署名つき PUT で行う。
- R1.5 同期後、インデックスの `_count` が安定するまで待つ。
- R1.6 日本語の社内規程風の合成文書 60 件（各 1,000 字前後）を生成するスクリプトを作り、S3 に置く。生成は決定的（シード固定）にする。
- R1.7 質問リスト 20 件（正解文書つき）と、会話シナリオ 10 本（雑談から規程の質問へ移る流れ）を用意する。
- R1.8 `agents/` のエージェントに `search_kb(query)`（KB Retrieve）と `warm_up_kb()`（非同期ダミー検索を開始して即返す）を持たせる。
- R1.9 検索実装は差し替え可能にする（`SEARCH_BACKEND=retrieve|opensearch`）。Retrieve が NextGen で 403（`Request Content Checksum Verification Failed`）等で失敗した場合に、opensearch-py の直接クエリへ切り替えられる。失敗事象は `docs/findings.md` に記録する。
- R1.10 `agentcore dev` で起動し、`bench/` のドライバから `localhost:8080` へ AG-UI 形式のリクエストを送って動作確認する。
- **受け入れ条件 A1**: 質問リスト 20 件で、Retrieve（または切替後の検索）が正解文書を返す。
- **受け入れ条件 A2**: OCU 0 からの初回検索の所要時間を、ウォームアップなしで 5 回測り、CSV に記録する。

### 段階2: AgentCore Runtime にデプロイして検証

- R2.1 `agentcore deploy` でデプロイし、ドライバから SigV4 で `invoke_agent_runtime` を呼ぶ。
- R2.2 非同期ウォームアップは AgentCore の非同期タスク（`add_async_task` / `complete_async_task`）で実装する。応答完了後もダミー検索が完走し、セッションが HealthyBusy になることを確認する。
- R2.3 送り先を抽象化する（`WARMUP_TRANSPORT=async|sqs`）。`sqs`（SQS → Lambda がダミー検索）は、`async` が不安定と分かった場合のみ実装する。
- R2.4 重複回避: 同一セッションでは直近の発火から N 分（既定 8 分、`WARMUP_DEDUP_MINUTES` で設定可）以内は再発火しない。
- R2.5 `forwardedProps.warmupMode` で 3 パターンを切り替える。
  - `none`: ウォームアップなし（基準）。
  - `fixed`: (a) init リクエスト（LLM を呼ばずウォームアップだけ起動して即返す）と (b) 最初の発話受信時に回答生成と並行してウォームアップ起動、の両方。
  - `agent`: 固定フックなし。エージェントが会話から KB 利用を予測し、自分で `warm_up_kb` を呼ぶ。判断基準はシステムプロンプトに書く。
- R2.6 init と以降の発話が同じセッション ID（同じ microVM）で処理されることを確認する。
- **受け入れ条件 A3**: 3 パターン × 20 試行を計測し、CSV と集計表を `docs/results/` に出す。

### 段階3: Web 画面

- R3.1 CopilotKit のチャット画面（トップページ `src/app/page.tsx`）。ページを開いた時点で init を送る。
- R3.2 各回答の所要時間を表示する。
- R3.3 ウォームアップ状態（未実施 / 実行中 / 完了）を AG-UI の STATE（または CUSTOM）イベントで表示する。
- R3.4 画面上でモード（none / fixed / agent）を切り替えられる。
- R3.5 Amplify Hosting にデプロイし、コンピューティングロールに `bedrock-agentcore:InvokeAgentRuntime` を許可する（高感度変更。レビュー必須）。
- **受け入れ条件 A4**: ブラウザで 3 モードを切り替え、体感の違いと表示を確認できる。

## 4. 計測要件

- M1 各試行の前にアイドル待ち（既定 15 分、`IDLE_WAIT_MINUTES` で設定可）を入れる。NextGen のアイドル判定は 10 分で固定（公式）。
- M2 ドライバは nohup でバックグラウンド実行でき、状態ファイル（JSON）から途中再開できる。
- M3 CSV 項目: 試行 ID、パターン、シナリオ、セッション ID、OCU 状態（CloudWatch の SearchOCU / IndexingOCU。取得できる範囲）、クライアント側の最初のイベントまでの時間、最終イベントまでの時間、サーバー側 Retrieve 所要時間、ウォームアップの開始・完了時刻、ウォームアップが検索開始より前に完了したか。
- M4 agent パターンは追加で次を数える: 空打ち（`warm_up_kb` を呼んだが KB 未使用）、見逃し（`warm_up_kb` なしで `search_kb`）、遅延（判断が遅れ検索に間に合わなかった）。
- M5 集計は中央値と p95、パターン別比較表（Markdown）。
- M6 試行ごとの見積り OCU 時間を累計し、$32 を超えそうなら停止する。
- M7 AWS Budgets に $40 アラートを作るスクリプトを用意する。

## 5. 成果物

`scripts/`（環境作成、teardown、Budgets）、`bench/`（ドライバ、集計）、`agents/`、Web 画面、`docs/results/`（CSV と集計表）、`docs/findings.md`（事象 / 何が起きたか / 回避策。エラーメッセージは原文）、README（再現手順と費用の実績）。

## 6. 対象外

本番向け堅牢化、継続キープウォーム（必要になれば相談）、他ベクトルストア実装。

## 7. 公式ドキュメント確認結果と未解決事項

確認済み（AWS MCP 経由）:

- コレクショングループ作成は `create_collection_group(generation='NEXTGEN', standbyReplicas, capacityLimits)`。NextGen ではコレクショングループが必須。
- スケールゼロ: グループ内の全コレクションが 10 分無リクエストで 0 OCU。検索とインデックスは独立して 0 になり、独立して復帰する。復帰時の初回リクエストは 10〜30 秒（ブログは約 10 秒）。
- ブログ記載のインデックス作成例は `settings: {index.knn: true}` と `knn_vector`。この例は method に `engine: faiss` を含んでおり、R1.2 の指示と食い違う。実装時に実機で確認する（Q2）。
- 非同期タスク: `app.add_async_task(name)` → task_id、`app.complete_async_task(task_id)`、`@app.ping` で HEALTHY / HEALTHY_BUSY。ただし `app` は `BedrockAgentCoreApp` を指す。
- AG-UI コンテナは `POST /invocations` と `GET /ping` を 8080 で公開する。

**要確認（ユーザー判断が必要）**:

- **Q1（仕様の食い違い）**: AWS ブログ "Selecting a vector store for Amazon Bedrock Knowledge Bases" の同じページに、「NextGen は Bedrock KB の Retrieve API とまだ互換性がない」という記述と、「KB は NextGen をサポートした」という記述が併存する。KB 作成と同期が通るか、Retrieve が通るかは実機でしか判定できない。
- **Q2（仕様の食い違い）**: NextGen のインデックスで `engine` を省略するか（ご指示）、ブログ例のとおり `faiss` を明示するか。ご指示どおり省略から始め、失敗した場合に記録して再確認する方針でよいか。
- **Q3（設計リスク）**: `agentcore create` の AG-UI テンプレートは ag-ui-strands の FastAPI サーバーで、`BedrockAgentCoreApp` を使わない可能性が高い。その場合 `add_async_task` は直接使えない。代替は (i) `BedrockAgentCoreApp` を使うよう `agents/app` を調整する、(ii) `/ping` を自前で実装し HealthyBusy を返す。どちらも実装前にテンプレート生成物を見て判断し、報告する。
- **Q4（予算）**: OCU 単価は未確認。段階1の冒頭で公式料金ページから us-west-2 の NextGen 単価を取得し、見積り式を確定して報告する。LLM（Sonnet）費用と KB 埋め込み費用は OCU 見積りに別枠で加える。
- **Q5（試行数と時間）**: 3 パターン × 20 試行 × 15 分待ち = 約 15 時間。試行 60 回それぞれが OCU の再起動を伴うため、費用見積りは Q4 後に確定する。
- **Q6（リポジトリ）**: 作業ツリーのリモートは既に `jus2024/oss-nextgen-for-agentcore`。これを新規リポジトリとして扱う前提で進める。
