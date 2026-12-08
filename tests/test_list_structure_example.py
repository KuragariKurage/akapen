from support import TEMPLATE_RULES

from akapen.matching import detecting, find_hits
from akapen.rules import load_rules

OVERVIEW = """## 施設の運用

- 翌週の予約を確認する作業は、参加者が多い日ほど時間がかかるので、閉館の一時間前に始めて担当者が二人そろっている間に終える。`booking_list`を開き、利用者から届いた申込書と予約の日時が一致するかを確認して、同じ時刻に重複した予約があれば申込者へ希望の時刻を聞く。`room_status`で部屋の利用可否を調べ、清掃や点検で使えない部屋を予約している団体には、同じ人数で使える別の部屋を案内する。`contact_list`には変更の連絡を受けた担当者と確認した日時を記入し、連絡がつかない団体は翌朝の担当者が分かるように記録する。最後に責任者が翌週の利用予定と保留中の予約を確認し、対応が必要な予約を翌朝の担当者に伝える。
- 初めて施設を使う団体には利用日までに受付の場所と開館時間を伝え、準備に必要な時間を事前に担当者へ知らせてもらうようにする。
- 開館前に利用予定の部屋を巡回し、机や椅子の数と室内の状態を確認する。不足している備品があれば、利用開始までに別の部屋から運ぶ。
- 予約が取り消された場合は、空いた時間を予約一覧に反映し、同じ時間帯を希望して待っている団体へ申込順に連絡する。返答の期限は連絡した翌日の閉館時刻とする。
- 利用後の忘れ物は発見した部屋と日時を記録し、受付で保管する。持ち主から連絡を受けたら、品物の特徴を聞いてから返却の日時を決める。
- 月末に利用実績をまとめ、予約の件数と実際に使われた部屋の数を集計する。取り消しが多かった時間帯は、受付に届いた連絡の内容を確認する。利用者から届いた要望を読み、複数の団体が気にしている点をまとめる。翌月の担当者会議で混雑する時間帯と対応が必要な要望を共有し、変更できる運用を相談する。会議で決めた対応は担当者と期限を記録して、翌月の会議で実施した結果を確認できるようにする。
"""

PROCEDURE = """## 開館前の点検

1. 当日の予約一覧を開き、最初に使う部屋と利用開始時刻を確認して、巡回する順序を決める。
2. 利用予定の部屋を巡回し、机と椅子の数が予約内容と一致するかを確認して、準備する備品を記録する。
3. 照明と空調が動くことを確認し、交換や修理が必要な設備を点検記録に記入して、担当者に連絡する。
4. 受付に戻り、部屋の準備が終わった時刻を記録して、利用者を案内できる部屋を受付の担当者に伝える。
5. 利用開始時刻になったら申込者の名前と予約した部屋を確認し、利用後に必要な手続きを案内する。
"""


def test_stand_in_flags_items_one_and_six_and_unevenness_but_no_steps() -> None:
    # Arrange
    rules = load_rules(TEMPLATE_RULES)
    document = f"{OVERVIEW}\n{PROCEDURE}"

    # Act
    hits = find_hits(
        document, rules=detecting(rules.words), usage_rules=detecting(rules.usages)
    )

    # Assert
    sentence_hits = [
        hit for hit in hits if hit.label == "1 項目に 3 文以上ある箇条書き"
    ]
    assert [(hit.line, hit.matched) for hit in sentence_hits] == [
        (3, "5 文"),
        (8, "5 文"),
    ]
    assert (
        sentence_hits[0].advice
        == "理由や条件が付く説明は段落に移し、先頭の文で結論を言う"
    )
    (uneven,) = [hit for hit in hits if hit.label == "項目の長さが不ぞろいな箇条書き"]
    assert (uneven.line, uneven.matched) == (3, "5.1 倍")
    long_sentences = [hit for hit in hits if hit.label == "60 字以上の文"]
    assert [(hit.line, hit.matched) for hit in long_sentences] == [
        (3, "60 字"),
        (3, "72 字"),
        (3, "64 字"),
        (3, "65 字"),
        (4, "60 字"),
    ]
    assert len(hits) == 8
    assert all(hit.line <= 8 for hit in hits)
