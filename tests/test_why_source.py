"""「なぜ」の回の台本のファイルを読む。"""

from __future__ import annotations

import pytest

from koten.why.source import Item, WhyError, parse_why, read_why, why_names
from tests.why_fixture import ANSWER, BODY, HEAD, MORE, TITLES_ONLY, VIEWER, WHY


def test_a_script_file_becomes_chapters_with_talk_cat_and_quotes():
    why = parse_why("t", WHY)
    assert [c.role for c in why.chapters] == [
        "why", "truth", "reason", "guess", "words", "tomorrow", "close",
    ]  # fmt: skip
    first = why.chapters[0]
    assert (first.stage, first.title) == ("なぜ", "早く帰れる日の重い足取り")
    assert [p.kind for p in first.paras] == ["talk", "talk", "cat", "talk"]
    assert first.paras[2].text == "残業は減ったのに？"
    assert first.paras[3].items == (Item("question", "残業は減ったのに、なぜ息つくひまもないのか"),)
    assert [i.kind for i in why.chapters[1].paras[0].items] == ["figure", "note"]
    assert [p.kind for p in why.chapters[4].paras] == ["talk", "quote", "cat"]
    assert why.title.text == why.titles[0] and why.title.by == "オーナー"
    assert why.proposals[0].by == "オーナー"
    assert why.numbers["cut_day"].say == "およそ二十分"


def test_a_file_with_only_title_ideas_can_be_read():
    why = parse_why("t", TITLES_ONLY)
    assert why.chapters == () and why.title.text == "" and len(why.titles) == 3


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ("---\nworry", "worry", "頭（--- で囲んだ YAML）がありません"),
        ("worry: W0007\n", "", "worry が無い"),
        ("persona:", "person:", "知らない鍵：person"),
        ("  - 空いた時間は、どこへ消えたのか\n", "", "題名の案は 3 つ"),
        ("空いた時間は、どこへ", "空いた時間は、なぜ", "別の形を 1 つ"),
        ("pick: 1", "pick: 4", "title は {pick"),
        ("assume: 20", "assume: 20, x: 1", "numbers：days：使えない欄"),
        ("## 理由｜", "## りゆう｜", "章の頭は「## 段｜章の題」"),
        (
            "## 理由｜短くなったのは時間だけ",
            "## 推定｜短くなったのは時間だけ",
            "「理由」の段が無い",
        ),
        ("> 推定：", "> 見積：", "画面の文字は「> 数字：…」"),
        ("@2018~2025\n", "@2025\n", "グラフは、比べる統計の記号"),
        ("> 注：雇われて", "> 研究：雇われて", "研究は、研究の一覧の番号（FN-…）だけを書く"),
        ("猫：残業は減ったのに？", "猫：残業は減ったのに？\n> 注：x", "語りの段落のすぐ下に書く"),
        (f"answer: {ANSWER}\n", "", "answer が無い"),
    ],
)
def test_a_broken_file_says_what_to_fix(old, new, why):
    assert old in WHY
    with pytest.raises(WhyError) as e:
        parse_why("t", WHY.replace(old, new, 1))
    assert why in str(e.value)


def test_what_the_viewer_gains_is_decided_before_the_script():  # 2027-01-01 オーナー
    viewer = parse_why("t", WHY).viewer
    assert viewer.before == "余裕が無いのは、自分の段取りが悪いからだ"
    assert viewer.after == "ひと息つく時間を削って、早く帰っていたのだ"
    assert viewer.gets == ("自分のせいにしなくてすむ", "明日のひと息を先に取っておける")
    assert parse_why("t", TITLES_ONLY).viewer.gets == ()  # 題名を選んでもらう前は、まだ無くてよい


@pytest.mark.parametrize(
    "viewer",
    [
        "",
        "viewer: 得をする\n",
        "viewer: {after: 見たあと, gets: [得るもの]}\n",
        "viewer: {before: 見る前, after: , gets: [得るもの]}\n",
        "viewer: {before: 見る前, after: 見たあと, gets: []}\n",
        "viewer: {before: 見る前, after: 見たあと, gets: [a, b, c, d]}\n",
        "viewer: {before: 見る前, after: 見たあと, get: [得るもの]}\n",
    ],
)
def test_a_script_cannot_be_written_without_what_the_viewer_gains(viewer):
    with pytest.raises(WhyError, match="viewer に、見る前（before）・見たあと（after）・得るもの"):
        parse_why("t", WHY.replace(VIEWER, viewer, 1))


def test_another_person_in_the_story_has_a_letter_and_a_line():
    people = "people:\n  Bさん: 半年で辞めた新人\nplain:\n"
    assert parse_why("t", WHY.replace("plain:\n", people, 1)).people == {
        "Bさん": "半年で辞めた新人"
    }
    assert parse_why("t", WHY).people == {}


@pytest.mark.parametrize("row", ["森さん: 辞めた新人", "Aさん: 辞めた新人", "BCさん: x", "Bさん:"])
def test_the_name_of_another_person_must_not_look_real(row):
    with pytest.raises(WhyError, match="people は「Bさん: どんな人か」"):
        parse_why("t", WHY.replace("plain:\n", f"people:\n  {row}\nplain:\n", 1))


def test_the_stages_must_come_in_order():
    parts = BODY.split("## ")
    swapped = "## ".join([parts[0], *parts[1:3], parts[5], parts[3], parts[4], *parts[6:]])
    with pytest.raises(WhyError, match="段の順は"):
        parse_why("t", HEAD + MORE + swapped)


def test_a_reason_may_come_after_the_estimate():
    parts = BODY.split("## ")
    later = "## ".join([*parts[:3], parts[4], parts[3], *parts[5:]])
    roles = [c.role for c in parse_why("t", HEAD + MORE + later).chapters]
    assert roles.index("guess") < roles.index("reason") < roles.index("words")


def test_a_file_without_an_estimate_is_fine():
    parts = BODY.split("## ")
    without = "## ".join([*parts[:4], *parts[5:]])
    assert "guess" not in [c.role for c in parse_why("t", HEAD + MORE + without).chapters]


def test_files_are_listed_by_name(tmp_path):
    (tmp_path / "whys").mkdir()
    (tmp_path / "whys" / "overtime.md").write_text(WHY, "utf-8")
    (tmp_path / "whys" / "overtime-words.txt").write_text("x", "utf-8")
    assert why_names(tmp_path) == ["overtime"]
    assert read_why(tmp_path, "overtime").worry == "W0007"
    with pytest.raises(WhyError, match="ありません"):
        read_why(tmp_path, "gone")
    with pytest.raises(WhyError, match="英小文字"):
        read_why(tmp_path, "../x")
