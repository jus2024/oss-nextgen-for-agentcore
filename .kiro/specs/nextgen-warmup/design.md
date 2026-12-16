# 設計: NextGen ウォームアップ検証

## 1. アーキテクチャ

```
ブラウザ (CopilotKit, warmupMode 切替, init 送信)
  → /api/copilotkit (Next.js API Route, SigV4)        [段階3]
bench driver (boto3 invoke_agent_runtime, SigV4)      [段階2]
bench driver (HTTP localhost:8080)                    [段階1]
  → AgentCore Runtime (AG-UI, /invocations, /ping)
      Strands agent + tools: search_kb / warm_up_kb
        → Warmup service (dedup, transport: async|sqs)
        → Search backend (retrieve | opensearch)
            → Bedrock KB Retrieve  /  opensearch-py (SigV4, aoss)
  → Bedrock KB (Titan Text Embeddings V2, 1024 次元)
  → OpenSearch Serverless NextGen
      collection group (min OCU 0 / max 4, standby ENABLED)
        └ VECTORSEARCH collection └ vector index
S3 (合成文書 60 件) → KB 同期
```

## 2. ディレクトリ

```
scripts/
  corpus/generate_corpus.py      合成文書 60 件（seed 固定）、questions.json(20)、scenarios.json(10)
  setup_env.py                   段階的に冪等作成（--step で個別実行）
  teardown.py                    タグ/接頭辞で逆順削除、削除後に残存確認
  create_budget.py               AWS Budgets $40 アラート
  lib/                           aoss_http.py(SigV4 PUT/GET), waiters.py, tags.py
bench/
  driver.py                      --target local|runtime、状態ファイル再開、nohup 前提
  ocu_metrics.py                 CloudWatch SearchOCU/IndexingOCU 取得
  cost_guard.py                  OCU 時間の累計、$32 超過で停止
  aggregate.py                   中央値/p95/比較表(Markdown)
agents/app/…                     agentcore create 生成物 + 以下を追加
  tools/search.py, tools/warmup.py, backends/{retrieve,opensearch}.py
  warmup/{service.py,transport_async.py,transport_sqs.py(必要時のみ)}
  state_events.py                STATE/CUSTOM イベント発行
src/…                            トップページにチャット UI（段階3）
docs/results/, docs/findings.md
```

`agents/` に Web UI 層を置かず、`src/` に Python を置かない（structure ルール）。

## 3. 設定（環境変数、`.env.example` にプレースホルダのみ）

| 変数 | 既定 | 用途 |
|------|------|------|
| `AWS_REGION` | us-west-2 | 固定。他値はスクリプトが拒否 |
| `KB_ID` | なし | setup_env が出力 |
| `MODEL_ID` | Sonnet 級 | Haiku 級へ切替可 |
| `SEARCH_BACKEND` | retrieve | `retrieve` / `opensearch` |
| `AOSS_ENDPOINT`, `AOSS_INDEX` | なし | opensearch 時 |
| `WARMUP_TRANSPORT` | async | `async` / `sqs` |
| `WARMUP_DEDUP_MINUTES` | 8 | 再発火抑止 |
| `IDLE_WAIT_MINUTES` | 15 | 試行前アイドル待ち |
| `BUDGET_USD_LIMIT` / `BUDGET_STOP_RATIO` | 40 / 0.8 | cost_guard |

## 4. 主要設計判断

### 4.1 環境作成（scripts/setup_env.py）

順序: S3 → 暗号化ポリシー → ネットワークポリシー → コレクショングループ → コレクション → KB ロール → データアクセスポリシー（KB ロール＋実行者。`aoss:CreateIndex/DescribeIndex/UpdateIndex/DeleteIndex/ReadDocument/WriteDocument` と collection 権限）→ 伝播待ち（30〜60 秒、403 時は再試行）→ インデックス PUT → KB → データソース → ingestion → `_count` 安定待ち。

- インデックスは `settings.index.knn=true`、`knn_vector` dimension=1024、`engine`/`mode` なし。テキスト/メタデータのフィールド名は KB 設定と一致させる。
- NextGen は新エンドポイント形式（`<collectionId>.aoss.<region>.on.aws`）。API クライアントは boto3 のバージョンが `generation` に対応していることを最初に確認する（非対応なら更新）。
- 各 API 呼び出しにタグを付与。タグ非対応は接頭辞 `nextgen-warmup-`。
- 冪等: 既存確認してスキップ。状態は `.state/env.json`（gitignore）に保存。
- `_count` 安定: 10 秒間隔で連続 3 回同値、上限 10 分。

### 4.2 検索バックエンド

`SearchBackend` プロトコル（`search(query, top_k) -> list[Hit]`、`Hit` はテキスト、文書 ID、スコア）。`retrieve` は `bedrock-agent-runtime.retrieve`。`opensearch` は Titan で埋め込み → opensearch-py（`AWSV4SignerAuth`, service=`aoss`）の k-NN クエリ。切替は環境変数のみ。サーバー側の所要時間は backend 内で計測し、AG-UI の CUSTOM イベントと構造化ログで返す。

### 4.3 ウォームアップ

- ダミー検索は軽量クエリ（Retrieve で固定短文、または opensearch の `match_all size=1`）。ブログは `match_all size=1` を推奨。Retrieve 経由では埋め込み呼び出しも走るため、どちらが OCU 復帰を起こすかは段階1で比較する。
- `WarmupService.fire(session_id)`: dedup 判定（セッション単位の最終発火時刻、メモリ内。microVM が同じなら有効）→ transport へ委譲 → 状態（none/running/done）を保持し STATE イベントで通知。
- `AsyncTransport`: `add_async_task("kb_warmup")` → バックグラウンドスレッドで検索 → `complete_async_task`。ハンドラ内でブロックしない（公式の注意）。
- `SqsTransport`: 必要時のみ。SQS → Lambda。
- Q3 の結果次第で、`BedrockAgentCoreApp` 利用 or 自前 `/ping`（実行中タスクがあれば `HealthyBusy`）で実装する。

### 4.4 3 パターン

| mode | 起動点 |
|------|--------|
| none | 起動しない。`warm_up_kb` ツールも無効化 |
| fixed | init リクエスト（`forwardedProps.init=true`）でハンドラが LLM を呼ばず fire して即返す。最初の発話では、LLM 呼び出し前に fire して並行実行 |
| agent | 固定フックなし。システムプロンプトに判断基準（社内規程、手続き、制度、申請などの話題が出たら、回答前に `warm_up_kb` を呼ぶ。雑談では呼ばない）を記載。`warm_up_kb` は fixed/none では登録しない |

入口で `forwardedProps.warmupMode` を読み、リクエストごとにツールセットとフックを決める。

### 4.5 計測ドライバ

- 試行ループ: アイドル待ち → （任意）OCU 状態取得 → セッション開始 → init（fixed のみ）→ シナリオの各発話を送信 → イベント時刻を記録 → CSV 追記 → 状態ファイル更新。
- 同一試行内は同じセッション ID を使い、init と発話が同じ microVM かをレスポンス内のインスタンス識別子（コンテナ起動 ID をログ/CUSTOM で返す）で検証する。
- 試行の割り当て: 3 パターンをブロックランダム化し、時間帯の偏りを避ける。
- 「先行完了」判定: `warmup_done_ts < search_start_ts`。
- agent パターンの分類: 空打ち / 見逃し / 遅延を、ツール呼び出し時刻とシナリオの「KB 使用あり/なし」ラベルから算出。
- cost_guard: 試行ごとに「OCU 稼働時間の見積り = 実際に起動していた区間（CloudWatch、取れなければ idle 待ち除く稼働推定）」を単価で積算し、$32 で停止。
- nohup 実行と再開: `bench/state/run.json`（gitignore）。

### 4.6 Web 画面（段階3）

`src/app/page.tsx` に CopilotKit チャット。モード切替は `forwardedProps.warmupMode` に反映。init は `useEffect` で 1 回送信。所要時間はイベント時刻から算出。ウォームアップ状態は STATE イベントを購読して表示。API Route は既存の `/api/copilotkit`（SigV4）を流用し、`forwardedProps` を通す。Amplify のコンピューティングロール変更は IAM 変更としてレビュー対象。

### 4.7 teardown

逆順: KB・データソース → コレクション → コレクショングループ → ポリシー（データ/ネットワーク/暗号化）→ IAM ロール → S3 → AgentCore（`agentcore destroy` 相当）→ SQS/Lambda（作成時）→ Budgets。`--dry-run` と、削除後のタグ検索による残存確認を持つ。実削除はユーザー確認を取る。

## 5. リスクと対応

| リスク | 対応 |
|--------|------|
| Retrieve が NextGen で 403 | opensearch バックエンドへ切替、原文を findings に記録 |
| インデックスで engine 省略が拒否される | 事象を記録し Q2 で再確認 |
| `add_async_task` が AG-UI テンプレートで使えない | Q3 の代替、最終的に sqs |
| 15 分待ち × 60 試行の費用/時間 | Q4/Q5 で見積り確定、cost_guard で停止 |
| ウォームアップがセッション内で再利用されない（別 microVM） | セッション ID 固定と microVM 識別子で検証 |
| 10 分アイドルで OCU が戻らない／CloudWatch 遅延 | 待ちを設定値にし、OCU 状態を記録して無効試行を除外 |

## 6. 検証方針（狭い範囲から）

Python は `ruff` とユニットテスト（dedup、backend 差し替え、集計、cost_guard）。スクリプトは `--dry-run`。フロントは lint と型チェック。実環境検証は段階ごとに受け入れ条件を満たしてから進む。
