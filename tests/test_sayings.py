"""名言の台帳（koten.sayings）：決まり・オーナーの印・選び方。本物の config には書かない。"""

from __future__ import annotations

import csv
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from koten.plan.targets import read_targets
from koten.sayings import (
    COLUMNS,
    SAYINGS_FILE,
    Saying,
    SayingsError,
    accept_sayings,
    check_text,
    choose_saying,
    choose_topic,
    read_sayings,
    saying_sha,
    usable,
    write_sayings,
)

CONFIG = Path(__file__).resolve().parents[1] / "config"
TARGETS = ("work_overload", "overload_mind", "future_worry_stuck")
BODY = "　山路を登りながら、こう考えた。\n　智に働けば角が立つ。とかくに人の世は住みにくい。\n"


def saying(n: int = 1, **kw) -> Saying:
    base = Saying(
        saying_id=f"MG-soseki-{n}",
        targets=("work_overload",),
        themes=("仕事の量",),
        person_ja="夏目漱石",
        person_id="aozora:person:000148",
        form="文",
        original="",
        text_ja="とかくに人の世は住みにくい。",
        reading_ja="",
        meaning_ja="人の世は、とにかく暮らしにくいものだ",
        gloss_ja="",
        about_ja="夏目漱石が1906年に発表した小説『草枕』の、はじめに出てくる言葉だ。",
        source_ja="夏目漱石『草枕』（1906年）",
        source_title="草枕",
        source_where="一",
        author_ja="夏目漱石",
        translator_ja="",
        base_book="夏目漱石全集3、ちくま文庫、筑摩書房、1987（昭和62）年12月1日",
        first_pub="「新小説」1906（明治39）年9月",
        work_id="aozora:000776",
        source_url="https://www.aozora.gr.jp/cards/000148/card776.html",
        license="PD_JP",
        evidence="青空文庫の本文の「一」で、一字ずつ合うことを確かめた。",
    )
    return replace(base, **kw)


def quoted(**kw) -> Saying:
    """権利の残る、最近の人の言葉の行（人も講演も、実在しない例）。"""
    base = saying(
        saying_id="MG-sample-road",
        targets=("future_worry_stuck",),
        themes=(),
        person_ja="エマ・サンプル",
        person_id="",
        original="you can't see the whole road in the morning; you only see it in the evening.",
        text_ja="朝に、道のぜんぶは見えない。見えるのは、夕方になってからだ。",
        meaning_ja="歩いてきた道の形は、歩いたあとで分かる",
        about_ja="エマ・サンプルが、2005年、見本大学の卒業式の講演で話した言葉だ。",
        source_ja="エマ・サンプル　見本大学の卒業式の講演（2005年）",
        source_title="見本大学の卒業式の講演",
        source_where="講演の終わりのほう",
        author_ja="",
        base_book="",
        first_pub="2005年6月12日",
        work_id="",
        source_url="https://example.org/speech",
        license="引用",
        evidence="見本大学のページの、講演の全文。",
    )
    return replace(base, **kw)


def ok(n: int = 1, **kw) -> Saying:
    s = saying(n, **{"text_ja": f"{n}番目の言葉は、こう続いていた。", **kw})
    return accept_sayings([s], [s.saying_id], day="2026-12-28")[0]


@pytest.fixture
def config(tmp_path):
    for name in ("themes.yaml", "blocked_keywords.yaml"):
        shutil.copy(CONFIG / name, tmp_path / name)
    return tmp_path


def test_the_example_is_what_follows_the_head_in_the_note():
    assert saying(note="オーナーに見せる。例：こう続ける。").example == "こう続ける。"
    assert saying(note="調べ中").example == ""


def problems(config, *rows) -> str:
    write_sayings(config, rows)
    with pytest.raises(SayingsError) as e:
        read_sayings(config, target_ids=TARGETS)
    return str(e.value)


def test_no_file_is_an_empty_list_and_rows_round_trip(config):
    assert read_sayings(config, target_ids=TARGETS) == []
    rows = [saying(1), ok(2, targets=(), themes=("孤独", "幸福"))]
    write_sayings(config, rows)
    assert read_sayings(config, target_ids=TARGETS) == rows
    header = (config / SAYINGS_FILE).read_text("utf-8").splitlines()[0]
    assert header == ",".join(COLUMNS)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"saying_id": "soseki"}, "MG- で始まる"),
        ({"targets": (), "themes": ()}, "targets か themes"),
        ({"targets": ("nothing",)}, "的の一覧に無い鍵"),
        ({"themes": ("天気",)}, "テーマの一覧"),
        ({"work_id": "776"}, "work_id は"),
        ({"person_id": "漱石"}, "person_id は"),
        ({"text_ja": "とかくに人の世は"}, "一続きの文"),
        ({"text_ja": "あ" * 90 + "。"}, "8〜90字"),
        ({"text_ja": "とかくに\n人の世は住みにくい。"}, "一続きの文"),
        ({"text_ja": "とかくに（中略）人の世は住みにくい。"}, "途中を省かない"),
        ({"meaning_ja": ""}, "meaning_ja"),
        ({"about_ja": "ある小説の、はじめに出てくる言葉だ。"}, "人の名前"),
        ({"about_ja": "夏目漱石の『草枕』の言葉だ。よい言葉だ。"}, "1 文にする"),
        ({"about_ja": "夏目漱石が1907年に発表した小説『草枕』の言葉だ。"}, "初出の欄"),
        ({"about_ja": "夏目漱石が39歳で書いた小説『草枕』の言葉だ。"}, "初出の欄"),
        ({"about_ja": "夏目漱石が書いた小説の、はじめの言葉だ。"}, "作品の題"),
        ({"about_ja": "夏目漱石の小説『坊っちゃん』の言葉だ。"}, "『坊っちゃん』が、作品の題"),
        ({"form": "名言"}, "form は"),
        ({"form": ""}, "form は"),
        ({"text_ja": "花を買ひ来て妻としたしむ。"}, "reading_ja"),
        ({"reading_ja": "あ" * 161}, "160字まで"),
        ({"about_ja": "夏目漱石の小説『草枕』の言葉です。"}, "です・ます"),
        ({"source_ja": "『草枕』"}, "source_ja に"),
        ({"license": "COPYRIGHTED"}, "R1"),
        ({"license": ""}, "R1"),
        ({"original": "It is hard to live in this world."}, "「引用」の行だけに書く"),
        ({"source_url": "https://ja.wikipedia.org/wiki/草枕"}, "ウィキペディア"),
        ({"evidence": ""}, "evidence が空"),
        ({"status": "ok"}, "status は"),
        ({"checked_at": "12月28日"}, "checked_at"),
    ],
)
def test_rows_that_break_a_rule_stop_everything(config, change, message):
    assert message in problems(config, saying(1, **change))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"original": ""}, "original（元の言葉）は 15〜220字"),
        ({"original": "One day is short. Two are long. Three are enough."}, "original は 2 文まで"),
        ({"original": "you can't see … it in the evening."}, "original の途中を省かない"),
        ({"original": "you can't see [the road] in the morning."}, "original の途中を省かない"),
        ({"text_ja": "朝は見えない。昼も見えない。夕方に見える。"}, "text_ja は 2 文まで"),
        ({"source_ja": "エマ・サンプル　見本大学の卒業式の講演"}, "first_pub（話した年月日・"),
        ({"source_ja": "見本大学の卒業式の講演（2005年）"}, "person_ja（人の名前）"),
        ({"first_pub": ""}, "first_pub（話した年月日・"),
        ({"source_title": ""}, "source_title（講演や本の題）が空"),
        ({"source_where": ""}, "source_where"),
        ({"work_id": "aozora:000776"}, "work_id を空にする"),
        ({"translator_ja": "訳した人"}, "translator_ja を空にする"),
        ({"form": "詩歌", "reading_ja": "あさに。"}, "引用の行の form は 文"),
        ({"about_ja": "エマ・サンプルが、2006年、見本大学の講演で話した言葉だ。"}, "初出の欄"),
        ({"source_url": "https://en.wikipedia.org/wiki/Road"}, "ウィキペディア"),
    ],
)
def test_recent_words_are_short_and_name_their_source(config, change, message):
    assert message in problems(config, quoted(**change))


def test_recent_words_need_the_owners_eyes_on_the_original(config):
    """最近の人の言葉（2026-12-29 オーナー「はい。英語は日本語に翻訳して欲しい」）。"""
    row = quoted()
    write_sayings(config, [saying(), row])
    assert read_sayings(config, target_ids=TARGETS) == [saying(), row]
    assert row.quoted and not saying().quoted
    with pytest.raises(SayingsError, match="公式のページと見比べた"):
        accept_sayings([row], [row.saying_id], day="2026-12-29")
    (done,) = accept_sayings([row], [row.saying_id], day="2026-12-29", read=[row.saying_id])
    assert done.owner_ok() and usable([done]) == [done]
    assert not replace(done, original=row.original.replace("whole ", "")).owner_ok()


def test_the_new_column_keeps_the_answers_already_given():
    """元の言葉（original）の無い行の指紋は、欄を足す前と同じ（押してもらった「はい」が外れない）。"""
    assert saying_sha(saying()) == "f7e31f606e67cb2f"


def test_a_title_and_a_job_before_the_name_are_not_talk_of_research(config):
    title = saying(
        about_ja="物理学者の夏目漱石が1906年の『科学者と草枕』に書いた言葉だ。",
        source_title="科学者と草枕",
    )
    write_sayings(config, [title])
    assert read_sayings(config, target_ids=TARGETS) == [title]
    for about in (
        "夏目漱石の小説『草枕』の言葉で、学者も引く言葉だ。",
        "哲学者が好きな、夏目漱石の小説『草枕』の言葉だ。",
        "夏目漱石の小説『草枕』の言葉で、科学の話だ。",
    ):
        assert "研究と調査の言葉" in problems(config, saying(1, about_ja=about))


def test_the_same_words_or_id_twice_is_a_problem(config):
    text = problems(config, saying(1), saying(1))
    assert "saying_id が 2行目 と重なっている" in text
    assert "text_ja が 2行目 と重なっている" in text


def test_owner_mark_falls_off_when_words_or_source_change():
    s = ok()
    assert s.owner_ok() and s.checked_sha == saying_sha(s) and s.checked_at == "2026-12-28"
    assert replace(s, targets=("overload_mind",), themes=(), note="x").owner_ok()  # 出す悩みだけ
    for change in ({"text_ja": "別の言葉である。"}, {"about_ja": "別。"}, {"license": "CC0"}):
        assert not replace(s, **change).owner_ok()
    assert not replace(s, checked_by="Claude（オーナーが任せた）").owner_ok()
    assert not saying().owner_ok()  # まだの行
    with pytest.raises(SayingsError, match="台帳に無い：MG-none"):
        accept_sayings([s], ["MG-none"], day="2026-12-28")


def test_words_are_checked_letter_by_letter_against_the_book():
    assert check_text(saying(), BODY) is None
    assert "一字ずつは見つからない" in check_text(
        saying(text_ja="とかくこの世は住みにくい。"), BODY
    )


def poem(**kw) -> Saying:
    base = saying(
        9,
        person_ja="石川啄木",
        person_id="aozora:person:000153",
        form="詩歌",
        text_ja="はたらけど／はたらけど猶わが生活楽にならざり／ぢっと手を見る",
        reading_ja="はたらけど、はたらけど、なおわがくらし、らくにならざり。じっと手を見る。",
        about_ja="石川啄木が1910年に出した歌集『一握の砂』の歌だ。",
        source_ja="石川啄木『一握の砂』（1910年）",
        source_title="一握の砂",
        first_pub="「一握の砂」東雲堂書店、1910（明治43）年12月1日",
        work_id="aozora:000816",
    )
    return replace(base, **kw)


def test_a_poem_keeps_its_lines_on_screen_and_has_its_own_reading(config):
    write_sayings(config, [poem()])
    assert read_sayings(config, target_ids=TARGETS) == [poem()]
    assert poem().shown.splitlines()[1] == "はたらけど猶わが生活楽にならざり"
    assert poem().inline == "はたらけど　はたらけど猶わが生活楽にならざり　ぢっと手を見る"
    assert poem().spoken == poem().reading_ja
    assert saying().shown == saying().spoken == saying().text_ja  # 今の仮名の文は、同じ字を読む
    assert "reading_ja" in problems(config, poem(reading_ja=""))
    assert not poem(about_ja="石川啄木が詠んだ歌だ。").owner_ok()  # 題の無い一文も書ける
    write_sayings(config, [poem(about_ja="石川啄木が、働く自分を詠んだ歌だ。")])
    assert len(read_sayings(config, target_ids=TARGETS)) == 1


def test_a_poem_is_compared_line_by_line_with_the_book():
    body = (
        "かなしくもあるか\n\n　はたらけど\nはたらけど猶わが生活楽にならざり\n　　ぢっと手を見る\n"
    )
    assert check_text(poem(), body) is None
    cut = poem(text_ja="はたらけど猶わが生活楽に／ぢっと手を見る")
    assert "一字ずつは見つからない" in check_text(cut, body)  # 行の途中で切った形は合わない


def test_only_checked_rows_by_other_people_are_usable():
    rows = [saying(1), ok(2), ok(3, person_ja="芥川龍之介", person_id="aozora:person:000879")]
    assert [s.saying_id for s in usable(rows)] == ["MG-soseki-2", "MG-soseki-3"]
    assert [s.saying_id for s in usable(rows, people=["夏目漱石"])] == ["MG-soseki-3"]
    assert [s.saying_id for s in usable(rows, people=["aozora:person:000879"])] == ["MG-soseki-2"]
    assert usable(rows, works=["aozora:000776"]) == []


def test_choose_prefers_unused_then_target_then_ledger_order():
    a = ok(1, targets=(), themes=("仕事の量",))
    b = ok(2, targets=("work_overload",), themes=())
    c = ok(3, targets=("work_overload",), themes=())
    rows = [a, b, c]
    themes = ["仕事の量"]
    assert choose_saying(rows, "work_overload", themes) is b
    assert choose_saying(rows, "work_overload", themes, recent=[b.saying_id]) is c
    assert choose_saying(rows, "work_overload", themes, recent=[b.saying_id, c.saying_id]) is a
    # どれも使っていれば、使ったのがいちばん古い行（recent は新しい順）
    assert choose_saying(rows, "work_overload", themes, recent=[s.saying_id for s in rows]) is c
    assert choose_saying(rows, None, ["孤独"]) is None and choose_saying([], None, themes) is None


def test_an_opening_saying_that_fits_more_answers_comes_first():
    one = ok(1, targets=("work_overload",))
    two = ok(2, targets=("work_overload", "overload_mind"))
    other = ok(3, targets=("overload_mind", "future_worry_stuck"))
    pick = choose_saying(
        [one, two, other], "work_overload", (), also=["work_overload", "overload_mind"]
    )
    assert pick is two
    assert (
        choose_saying([one, two, other], "work_overload", ()) is one
    )  # ほかの的が無ければ台帳の順


def test_topic_saying_goes_to_a_chapter_without_a_person_first():
    sides = [
        ("coping_work", "work_overload", ["仕事の量"]),
        ("coping", "overload_mind", ["仕事の量"]),
        ("coping_extra", "future_worry_stuck", ["将来への不安"]),
    ]
    by_target = [
        ok(1, targets=("work_overload",), themes=()),
        ok(2, targets=("overload_mind",), themes=()),
    ]
    assert choose_topic(by_target, sides) == ("coping_work", by_target[0])
    assert choose_topic(by_target, sides, empty=["coping"]) == ("coping", by_target[1])
    assert choose_topic(by_target, sides, recent=["MG-soseki-1"]) == ("coping", by_target[1])
    shared = [ok(3, targets=("work_overload", "overload_mind"), themes=())]
    assert choose_topic(shared, sides) == ("coping", shared[0])  # 同じなら後ろの章
    assert choose_topic([ok(4, targets=(), themes=("孤独",))], sides) is None


def test_the_real_ledger_follows_the_rules():
    ids = [t.target_id for t in read_targets(CONFIG).targets]
    rows = read_sayings(CONFIG, target_ids=ids)
    if rows:  # オーナーが確かめる前の行（draft）もある
        with (CONFIG / SAYINGS_FILE).open(encoding="utf-8", newline="") as f:
            assert next(csv.reader(f)) == list(COLUMNS)
