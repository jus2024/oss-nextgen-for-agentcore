# AgentCore × OpenSearch Serverless NextGen ウォームアップ検証

OpenSearch Serverless NextGen（scale to zero）を Bedrock Knowledge Bases のベクトルストアにし、AgentCore Runtime 上の Strands エージェントから検索する。OCU が 0 のときの初回検索の待ち時間を、エージェント側のウォームアップ（事前のダミー検索）で隠せるかを計測する。

土台はテンプレート kiro-amplify-template-v2（Next.js + Amplify Gen 2 + CopilotKit + AG-UI + AgentCore CLI + Strands Agents）。

- 結果: [docs/results/](docs/results/)（CSV と集計表）
- 遭遇した事象と回避策: [docs/findings.md](docs/findings.md)
- 仕様: [.kiro/specs/nextgen-warmup/](.kiro/specs/nextgen-warmup/)

## 構成

```
ブラウザ（CopilotKit、モード切替、init、所要時間とウォームアップ状態の表示）
  → Next.js API Route（Amplify Hosting、SigV4。/api/copilotkit と /api/warmup）
    → AgentCore Runtime（Strands エージェント、AG-UI、tools: search_kb / warm_up_kb）
      → Bedrock Knowledge Base（Titan Text Embeddings V2、1024 次元）
        → OpenSearch Serverless NextGen（コレクショングループ: OCU 0〜4、VECTORSEARCH）
S3（合成文書 60 件）→ KB 同期
```

ウォームアップのモード（AG-UI の `forwardedProps.warmupMode`）:

| モード | 動作 |
|---|---|
| `none` | ウォームアップなし（基準） |
| `fixed` | 画面を開いた時点の init と、最初の発話の受信時に起動 |
| `agent` | 会話から KB を使いそうだとエージェントが判断した時点で、`warm_up_kb` を自分で呼ぶ |

ウォームアップは AgentCore の非同期タスク（`add_async_task` / `complete_async_task`）で実行し、実行中は `/ping` が `HealthyBusy` を返す。同じセッションでは、直近の発火から 8 分以内は再発火しない（`WARMUP_DEDUP_MINUTES`）。

## ディレクトリ

```
scripts/                 環境作成（setup_env.py）、teardown.py、create_budget.py、amplify_compute_role.py
  corpus/                合成コーパス・質問・シナリオの生成
data/                    生成済みコーパス（60 件）、questions.json（20 件）、scenarios.json（10 本）
agents/                  AgentCore CLI プロジェクト（nextgenwarmup）
  app/agents/kbsearch/   検索バックエンド（retrieve / opensearch）、ウォームアップ、AG-UI エージェント
bench/                   計測ドライバ（driver.py）、検索の正解率（eval_retrieval.py）、集計（aggregate.py）
src/                     Web 画面（トップページ）と API Route
docs/results/            計測結果
```

## 再現手順

前提: us-west-2 のみ。AWS 認証情報、Python 3.13、uv、Node.js 20 以上、Docker、AgentCore CLI（`npm i -g @aws/agentcore`）。全リソースに tag `project=nextgen-warmup` を付ける。

### 0. 予算アラート

```bash
uv venv scripts/.venv && uv pip install -p scripts/.venv -r scripts/requirements.txt
BUDGET_EMAIL=<YOUR_EMAIL> scripts/.venv/bin/python scripts/create_budget.py --limit 40
```

### 1. 検索環境（NextGen + KB）

```bash
scripts/.venv/bin/python scripts/corpus/generate_corpus.py   # data/ を生成（シード固定）
scripts/.venv/bin/python scripts/setup_env.py --dry-run
scripts/.venv/bin/python scripts/setup_env.py                # 状態は .state/env.json（コミットしない）
```

作成順: S3 → 暗号化・ネットワークポリシー → コレクショングループ（NEXTGEN、OCU 0〜4）→ コレクション → KB ロール → データアクセスポリシー → インデックス（SigV4 PUT、engine / mode なし）→ KB → データソース → 同期 → `_count` 安定待ち。

### 2. 検索の確認（A1）

```bash
agents/app/agents/.venv/bin/python bench/eval_retrieval.py
```

### 3. エージェント

```bash
cd agents/app/agents && uv sync && cd -
# ローカル（agentcore dev はコンテナ。Docker が必要）
cd agents && agentcore dev -l --skip-deploy -b
```

デプロイ前に、スタック名 `AgentCore-nextgenwarmup-default` が既存でないことを確認する（findings F-15）。

```bash
aws cloudformation describe-stacks --stack-name AgentCore-nextgenwarmup-default --region us-west-2   # 存在しないこと
# agents/agentcore/aws-targets.json に account と region（us-west-2）を設定（コミットしない）
cd agents && agentcore deploy --dry-run --yes && agentcore deploy --yes
```

LLM は `MODEL_ID`（既定 `global.anthropic.claude-sonnet-4-6`）で切り替える。

### 4. 計測

```bash
# 段階 1: ローカル、ウォームアップなしの初回検索（5 回）
nohup agents/app/agents/.venv/bin/python bench/driver.py --run a2 --target local --patterns none --trials 5 \
  > bench/state/a2.log 2>&1 &

# 段階 2: AgentCore Runtime、3 パターン × 20 試行（各試行の前に 15 分アイドル）
nohup agents/app/agents/.venv/bin/python bench/driver.py --run stage2 --target runtime \
  --patterns none,fixed,agent --trials 20 --idle-wait-minutes 15 --think-seconds 3 \
  > bench/state/stage2.log 2>&1 &

# 集計
agents/app/agents/.venv/bin/python bench/aggregate.py docs/results/stage2.csv > docs/results/stage2_summary.md
```

途中で止まっても、同じコマンドを再実行すると完了済みの試行を飛ばして再開する（`bench/state/<run>.json`）。見積り OCU 費用が $32（$40 の 8 割）を超えそうになると止まる。

### 5. Web 画面（Amplify Hosting）

1. Amplify コンソールで、このリポジトリのブランチを us-west-2 のアプリとして接続する。
2. 環境変数 `NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN` を設定する（ビルド時に埋め込まれるため、ビルド前に設定する）。
3. コンピューティングロールを作り、アプリに割り当てる（IAM 変更。内容を確認してから実行）。

   ```bash
   scripts/.venv/bin/python scripts/amplify_compute_role.py                                  # 内容の確認
   scripts/.venv/bin/python scripts/amplify_compute_role.py --execute --app-id <AMPLIFY_APP_ID>
   ```
4. 再デプロイする。

## 後片付け

```bash
scripts/.venv/bin/python scripts/teardown.py                       # 削除対象の確認
scripts/.venv/bin/python scripts/teardown.py --execute [--amplify-app-id <AMPLIFY_APP_ID>]
```

## 結果の要約

詳細なまとめは [docs/report.md](docs/report.md)。

| モード（段階 2、AgentCore Runtime、各 20 試行） | Retrieve 中央値 | 回答完了 中央値 | 検索前にウォームアップ完了 |
|---|---|---|---|
| none | 14.5 秒 | 19.3 秒 | - |
| fixed | 1.3 秒 | 5.2 秒 | 11/16 |
| agent | 10.4 秒 | 14.6 秒 | 0/16（見逃し 0、空打ち 0） |

画面（人が入力）では、agent は 2/2 で間に合った（本題の Retrieve 0.87〜1.28 秒）。none では、予告の発話でエージェントが先回りの本検索をし、24〜27 秒待った（[docs/results/ui_trials.md](docs/results/ui_trials.md)）。

## 費用の実績

| 項目 | 金額 |
|---|---|
| Amazon OpenSearch Service | $5.28 |
| Claude Sonnet 4.6（Bedrock） | $2.91 |
| Amazon Bedrock AgentCore | $0.59 |
| AWS Amplify | $0.46 |
| CloudWatch、ECR、S3、埋め込み | 約 $0.2 |
| 合計 | 約 $9.3 |

Cost Explorer、2026-12-16〜18（UTC）の途中集計。12-19 以降は未反映。段階 2 の OCU 見積り（$0.24/OCU-hour の仮値）は $5.07。
