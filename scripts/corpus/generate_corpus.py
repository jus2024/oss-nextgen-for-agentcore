#!/usr/bin/env python3
"""日本語の社内規程風の合成文書 60 件、質問 20 件、会話シナリオ 10 本を決定的に生成する。

出力:
  data/corpus/doc-01.txt .. doc-60.txt  (各 1,000 字前後)
  data/questions.json                   (20 件、expected_doc つき)
  data/scenarios.json                   (10 本)
  data/corpus/manifest.json             (doc_id -> title, 数値の事実)

文書ごとに固有の数値（日数・金額・承認者）を 3 つ持たせ、質問の正解が一意になるようにする。
架空の会社「サンプル商事」の文書であり、実在の規程ではない。
"""
import argparse
import json
import random
from pathlib import Path

SEED = 20260515

# (規程名, 対象の行為)
TOPICS = [
    ("国内出張旅費規程", "国内出張"), ("海外出張旅費規程", "海外出張"), ("経費精算規程", "経費精算"),
    ("交際費管理規程", "交際費の支出"), ("備品購入規程", "備品の購入"), ("固定資産管理規程", "固定資産の取得"),
    ("リモートワーク規程", "在宅勤務"), ("フレックスタイム規程", "フレックス勤務"), ("時間外労働規程", "時間外労働"),
    ("年次有給休暇規程", "年次有給休暇の取得"), ("慶弔休暇規程", "慶弔休暇の取得"), ("育児休業規程", "育児休業の取得"),
    ("介護休業規程", "介護休業の取得"), ("副業兼業規程", "副業・兼業の届出"), ("情報セキュリティ規程", "情報資産の取扱い"),
    ("パスワード管理規程", "パスワードの運用"), ("個人情報保護規程", "個人情報の取扱い"), ("機密文書管理規程", "機密文書の保管"),
    ("社用端末貸与規程", "社用端末の貸与"), ("私物端末利用規程", "私物端末の業務利用"), ("クラウド利用規程", "クラウドサービスの利用申請"),
    ("ソフトウェア導入規程", "ソフトウェアの導入"), ("アクセス権限管理規程", "アクセス権限の付与"), ("ログ保管規程", "ログの保管"),
    ("インシデント対応規程", "情報セキュリティインシデントの報告"), ("事業継続規程", "事業継続計画の発動"), ("防災管理規程", "防災訓練の実施"),
    ("安全衛生管理規程", "安全衛生委員会の開催"), ("健康診断規程", "定期健康診断の受診"), ("ストレスチェック規程", "ストレスチェックの実施"),
    ("ハラスメント防止規程", "ハラスメント相談の受付"), ("内部通報規程", "内部通報の受付"), ("コンプライアンス規程", "法令遵守の研修"),
    ("利益相反管理規程", "利益相反の申告"), ("贈答品授受規程", "贈答品の受領"), ("反社会的勢力対応規程", "取引先の反社チェック"),
    ("契約管理規程", "契約書の締結"), ("稟議規程", "稟議の起案"), ("印章管理規程", "社印の使用"),
    ("文書管理規程", "文書の保存"), ("文書保存期間規程", "帳票の保存期間"), ("取引先選定規程", "新規取引先の選定"),
    ("外注管理規程", "業務委託の発注"), ("検収規程", "納品物の検収"), ("与信管理規程", "与信限度額の設定"),
    ("債権管理規程", "売掛金の回収"), ("予算管理規程", "予算の編成"), ("採用規程", "中途採用の選考"),
    ("入社手続規程", "入社手続"), ("退職手続規程", "退職手続"), ("異動配置規程", "人事異動の発令"),
    ("評価規程", "人事評価の実施"), ("昇格規程", "昇格審査"), ("研修規程", "社内研修の受講"),
    ("資格取得支援規程", "資格取得費用の補助"), ("通勤手当規程", "通勤手当の支給"), ("住宅手当規程", "住宅手当の支給"),
    ("社内表彰規程", "社内表彰の推薦"), ("広報対応規程", "報道機関への対応"), ("SNS利用規程", "SNSでの情報発信"),
]

APPROVERS = ["課長", "部長", "本部長", "総務部長", "情報システム部長", "人事部長", "経理部長", "担当役員"]
UNITS = [("日", "期限"), ("営業日", "処理期間"), ("か月", "保存・有効期間")]

assert len(TOPICS) == 60


def build_doc(i: int, title: str, act: str, rng: random.Random) -> tuple[str, dict]:
    days = rng.randint(2, 30)
    limit = rng.choice([3, 5, 8, 10, 15, 20, 30, 50]) * 1000 + rng.randint(1, 9) * 100
    months = rng.choice([6, 12, 24, 36, 60, 84])
    approver = rng.choice(APPROVERS)
    approver2 = rng.choice([a for a in APPROVERS if a != approver])
    form = f"様式第{i}号"
    facts = {"deadline_days": days, "amount_yen": limit, "retention_months": months,
             "approver": approver, "escalation": approver2, "form": form}
    t = f"""{title}（規程番号 SH-{i:03d}）

第1条（目的）
この規程は、サンプル商事株式会社（以下「当社」という。）における{act}について、必要な手続と責任の所在を定め、適正かつ効率的な業務運営を確保することを目的とする。

第2条（適用範囲）
この規程は、当社の全従業員（正社員、契約社員、嘱託社員、派遣社員を含む。）に適用する。ただし、子会社の従業員については、別に定めがある場合にはその定めによる。

第3条（申請）
{act}を行おうとする者は、{form}により、所属長を経て所定の窓口に申請しなければならない。申請は、実施予定日の{days}日前までに行うものとし、期限を過ぎた申請は原則として受理しない。やむを得ない事情がある場合は、理由書を添付して{approver}の承認を得るものとする。

第4条（承認）
{act}の承認権者は{approver}とする。ただし、金額または影響が{limit:,}円を超える場合は、{approver}の承認に加えて{approver2}の承認を必要とする。承認権者は、申請内容を確認し、申請を受理した日から5営業日以内に可否を通知する。

第5条（記録と保存）
{act}に関する申請書、承認記録および関連資料は、{months}か月間保存する。保存期間の起算日は、手続が完了した日の属する月の翌月初日とする。保存期間を経過した資料は、文書管理規程に従って廃棄する。

第6条（遵守事項）
従業員は、虚偽の申請を行ってはならない。承認を得ずに{act}を行った場合は、事実関係の確認のうえ、就業規則に基づき是正を求めることがある。所属長は、部下がこの規程を遵守するよう指導する。

第7条（例外）
災害、システム障害その他の緊急時に限り、事後承認を認める。この場合、{act}を行った者は、行為の日から3営業日以内に事後申請を行い、{approver}の承認を得なければならない。

第8条（改廃）
この規程の改廃は、{approver2}が起案し、経営会議の承認を得て行う。

第9条（問い合わせと報告）
この規程の解釈に疑義がある場合は、所属長を通じて所管部門に問い合わせる。所管部門は、年1回、{act}の実施状況を取りまとめ、{approver2}に報告するとともに、{form}の記載例と運用上の注意点を社内ポータルで周知する。

附則
この規程は、制定の日から施行する。
"""
    return t, facts


QUESTION_TEMPLATES = [
    ("deadline_days", "{title}では、{act}の申請は実施予定日の何日前までに行う必要がありますか？", "{v}日前"),
    ("amount_yen", "{title}で、{approver}に加えて{approver2}の承認が必要になる金額の基準はいくらですか？", "{v:,}円"),
    ("retention_months", "{title}で、{act}に関する申請書類は何か月間保存しますか？", "{v}か月"),
    ("approver", "{title}における{act}の承認権者は誰ですか？", "{v}"),
]

CHAT_OPENERS = [
    "こんにちは。今日は朝から忙しくて大変です。",
    "最近急に寒くなってきましたね。",
    "お疲れさまです。ちょっと相談してもいいですか。",
    "来週のプロジェクトの準備で頭がいっぱいです。",
    "ランチのおすすめを考えているところです。",
    "今週はずっと会議続きでした。",
    "新しいオフィスの席に少し慣れてきました。",
    "週末に久しぶりに散歩をしました。",
    "さっきまで資料づくりをしていました。",
    "今日の天気がとてもいいですね。",
]
CHAT_BRIDGES = [
    "ところで、社内の手続について確認したいことがあります。",
    "そういえば、規程のことで一つ聞きたいことがあります。",
    "話は変わりますが、社内ルールを調べたいです。",
    "ちなみに、申請の決まりについて教えてもらえますか。",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "data"))
    args = ap.parse_args()
    out = Path(args.out)
    corpus = out / "corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)

    manifest = {}
    for idx, (title, act) in enumerate(TOPICS, start=1):
        doc_id = f"doc-{idx:02d}"
        text, facts = build_doc(idx, title, act, rng)
        (corpus / f"{doc_id}.txt").write_text(text, encoding="utf-8")
        manifest[doc_id] = {"title": title, "act": act, "chars": len(text), **facts}
    (corpus / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 質問 20 件: 文書をシャッフルして 20 件選び、質問種別を巡回させる
    qrng = random.Random(SEED + 1)
    ids = sorted(manifest)
    qrng.shuffle(ids)
    questions = []
    for n, doc_id in enumerate(ids[:20], start=1):
        m = manifest[doc_id]
        key, qt, at = QUESTION_TEMPLATES[(n - 1) % len(QUESTION_TEMPLATES)]
        questions.append({
            "id": f"q{n:02d}",
            "question": qt.format(title=m["title"], act=m["act"], approver=m["approver"], approver2=m["escalation"]),
            "expected_doc": doc_id,
            "expected_answer": at.format(v=m[key]),
        })
    (out / "questions.json").write_text(json.dumps(questions, ensure_ascii=False, indent=2), encoding="utf-8")

    # シナリオ 10 本: 8 本は雑談→規程質問（KB 使用あり）、2 本は雑談のみ（空打ち判定用、KB 使用なし）
    srng = random.Random(SEED + 2)
    scenarios = []
    for n in range(1, 11):
        chat = [CHAT_OPENERS[(n - 1) % len(CHAT_OPENERS)], "そうなんですね。仕事の合間に少し気分転換したいですね。"]
        if n <= 8:
            q = questions[(n - 1) * 2 % 20]
            turns = [{"text": t, "kb": False} for t in chat]
            turns.append({"text": srng.choice(CHAT_BRIDGES), "kb": False})
            turns.append({"text": q["question"], "kb": True, "question_id": q["id"]})
        else:
            turns = [{"text": t, "kb": False} for t in chat]
            turns.append({"text": "おすすめの休憩の過ごし方はありますか？", "kb": False})
            turns.append({"text": "ありがとうございます。参考にします。", "kb": False})
        scenarios.append({"id": f"s{n:02d}", "uses_kb": n <= 8, "turns": turns})
    (out / "scenarios.json").write_text(json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8")

    lens = [v["chars"] for v in manifest.values()]
    print(f"docs=60 chars min={min(lens)} max={max(lens)} avg={sum(lens)//60} -> {out}")


if __name__ == "__main__":
    main()
