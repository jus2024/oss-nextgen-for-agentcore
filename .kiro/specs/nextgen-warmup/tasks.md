# タスク: NextGen ウォームアップ検証

各段階の末尾で停止し、ユーザー確認を取る。`[ ]` は未着手。

## 段階0: 準備

- [x] 0.1 requirements / design / tasks のレビューと Q1〜Q6 の回答を受ける
- [x] 0.2 us-west-2 での NextGen 提供状況と OCU 単価を公式で確認し、費用見積り式を確定して報告（Q4）
- [x] 0.3 `scripts/create_budget.py`（$40 アラート）と `scripts/teardown.py` の骨組み、`.env.example`、`.gitignore` 追記（`.state/`, `bench/state/`, `.env`）
- [x] 0.4 `agentcore create`（agents / Python / Container / AG-UI / Strands / Bedrock / Memory なし / JWT なし）を実行し、生成物のサーバー構造を確認（Q3 判断材料）

## 段階1: 手元で基礎検証

- [x] 1.1 合成文書 60 件、質問 20 件、シナリオ 10 本の生成スクリプトとユニットテスト
- [x] 1.2 `scripts/lib/aoss_http.py`（SigV4 PUT/GET）と waiters
- [x] 1.3 `setup_env.py`: S3 → ポリシー → グループ → コレクション（`--dry-run` 確認後に実行。実行前にユーザー確認）
- [x] 1.4 インデックス作成（engine/mode なし）。拒否された場合は原文を `docs/findings.md` に記録
- [x] 1.5 KB、データソース、同期、`_count` 安定待ち
- [x] 1.6 `SearchBackend` と retrieve / opensearch 実装、ユニットテスト
- [x] 1.7 `search_kb` / `warm_up_kb` ツール（ウォームアップは暫定でスレッド実装）
- [x] 1.8 `bench/driver.py`（local 対象）と `agentcore dev` での動作確認
- [x] 1.9 **A1**: 20 問で正解文書を返すことを確認（Retrieve が 403 なら方針を確認してから切替）
- [x] 1.10 **A2**: ウォームアップなし・OCU 0 からの初回検索を 5 回計測し CSV 保存
- [x] 1.11 `docs/findings.md` 初版
- **停止点 1**: 結果と費用実績を報告

## 段階2: AgentCore Runtime で検証

- [x] 2.1 `agentcore deploy`（実行前にユーザー確認）、SigV4 ドライバ（`--target runtime`）
- [x] 2.2 `WarmupService` と `AsyncTransport`（`add_async_task` / `complete_async_task`、`HealthyBusy`）、dedup
- [x] 2.3 応答完了後にダミー検索が完走することの確認。不安定なら報告し、`SqsTransport` 実装の可否を確認
- [x] 2.4 `warmupMode` の 3 パターン、init ハンドラ、システムプロンプトの判断基準、STATE イベント
- [x] 2.5 init と発話が同一セッション/同一 microVM であることの確認
- [x] 2.6 試行ループ、状態ファイル再開、nohup 手順、CloudWatch OCU 取得、cost_guard
- [x] 2.7 小規模ドライラン（各パターン 2 試行）で CSV 項目と分類ロジックを検証
- [x] 2.8 本計測 3 パターン × 20 試行（開始前に見積り費用と所要時間を報告して承認を得る）
- [x] 2.9 `aggregate.py`（中央値、p95、比較表）、`docs/results/` に CSV と集計表
- **停止点 2**: 結果、費用実績、agent パターンの空打ち/見逃し/遅延を報告

## 段階3: Web 画面

- [x] 3.1 トップページのチャット UI、init 送信、所要時間表示
- [x] 3.2 モード切替と STATE イベントによるウォームアップ状態表示
- [x] 3.3 API Route が `forwardedProps` を通すことの確認、lint と型チェック
- [x] 3.4 Amplify Hosting デプロイとコンピューティングロール（`bedrock-agentcore:InvokeAgentRuntime`）。IAM 変更のためレビューを経る
- [x] 3.5 **A4**: 3 モードの手動確認
- **停止点 3**: 画面確認の結果を報告

## 仕上げ

- [x] 4.1 README（再現手順、費用実績、プレースホルダ表記）
- [x] 4.2 `docs/findings.md` 最終版（事象 / 何が起きたか / 回避策、エラー原文）
- [ ] 4.3 teardown 実行（ユーザー確認後）と残存リソース 0 の確認
- [ ] 4.4 コミットスキャン（アカウント ID / ARN / シークレットの混入チェック）、PR 作成
