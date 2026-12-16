# 段階 1 の結果

## A1: 検索が正解文書を返すか（質問 20 件、`bench/eval_retrieval.py`）

| バックエンド | top1 | top5 |
|---|---|---|
| Retrieve（KB、NextGen） | 18/20 | 20/20 |

詳細: `a1_retrieval.json`。KB の作成、同期、Retrieve はすべて NextGen で成功した。

## A2: ウォームアップなし、OCU 0 からの初回検索（5 回）

15 分アイドル後の、KB を使う会話シナリオでの値。CSV は `stage1_cold_baseline.csv`。

| 試行 | シナリオ | Retrieve（ms） | クライアント最終イベントまで（秒） |
|---|---|---|---|
| a2-none-01 | s01 | 12,628 | 16.5 |
| a2-none-03 | s03 | 13,328 | 17.1 |
| a2-none-04 | s04 | 14,772 | 18.0 |
| a2-none-05 | s05 | 13,702 | 17.0 |
| a2r-none-01 | s02 | 16,217 | 19.5 |
| 中央値 | | 13,702 | 17.1 |

- `a2-none-02` は LLM が `warm_up_kb` を呼んだため除外し、`a2r-none-01` で撮り直した（findings F-11）。
- `a2r-none-01` のみ `ocu_before_search_min`=0.0 を記録（findings F-10）。他の 4 試行は CloudWatch の 5 分粒度の推移（`a2_ocu_timeline.txt`）で、各試行前に 0 だったことを確認した。
- シナリオは「雑談 3 発話 → 規程の質問」。表の値は規程の質問の発話。
- 見積り費用（OCU のみ、$0.24/OCU-hour の仮値）: 約 $0.42。

## 実施した主な環境
- us-west-2、コレクショングループ NEXTGEN（OCU 0〜4）、VECTORSEARCH コレクション、Titan Text Embeddings V2（1024 次元）、LLM は `global.anthropic.claude-sonnet-4-6`。
