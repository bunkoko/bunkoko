"""短い言い方の台帳（config/short_lines.csv）：読み込みの決まり・オーナーの印・元の行が変わったとき。"""

import re

import pytest

from koten.shortlines import (
    KINDS,
    SHORT_COLUMNS,
    SHORT_FILE,
    ShortLinesError,
    base_rows,
    line_state,
    read_short_lines,
    short_id,
    usable_lines,
)
from tests.short_fixture import (
    FINDING_ROW,
    HOW_ROW,
    PROPOSAL_BASE,
    PROPOSAL_ROW,
    SENJIN_ROW,
    SERIES_ROW,
    STAT_ROW,
    edit_finding,
    owner_row,
    write_csv,
    write_short,
    write_targets,
)


def test_owner_row_reads_and_is_usable(short_conf):
    write_short(short_conf, [owner_row(FINDING_ROW)])
    rows = read_short_lines(short_conf)
    assert rows[0].owner_ok() and "finding:FN-x" in usable_lines(short_conf)


def test_all_kinds_are_readable(short_conf):
    rows = (FINDING_ROW, HOW_ROW, SERIES_ROW, STAT_ROW, SENJIN_ROW)
    write_short(short_conf, [owner_row(r) for r in rows])
    assert set(usable_lines(short_conf)) == {
        "finding:FN-x",
        "finding_how:FN-x",
        "series:sx_series",
        "stat:st_x",
        "senjin:SJ-x",
    }


def test_stale_when_base_changes(short_conf):  # Review Focus 1
    write_short(short_conf, [owner_row(FINDING_ROW)])
    edit_finding(short_conf, "FN-x", claim_ja="（直した文）")
    assert read_short_lines(short_conf)[0].owner_ok()  # 読み込みは止めない
    assert usable_lines(short_conf) == {}
    assert (
        line_state(read_short_lines(short_conf)[0], base_rows(short_conf)["finding:FN-x"])
        == "stale"
    )


def test_line_state_ok_missing_no_base(short_conf):
    write_short(short_conf, [owner_row(FINDING_ROW)])
    line = read_short_lines(short_conf)[0]
    base = base_rows(short_conf)["finding:FN-x"]
    assert line_state(line, base) == "ok"
    assert line_state(None, base) == "missing"
    assert line_state(line, None) == "no_base"
    assert line_state(None, None) == "no_base"  # 元の行が先（git pull の前は下書きを頼まない）


def test_delegated_row_is_usable_but_not_an_owner_row(short_conf):
    # 2026-12-09 オーナー「アは基本あなたの判断でおねがい」：任された Claude の確かめも使える
    from koten.shortlines import DELEGATED_CHECKER

    write_short(short_conf, [owner_row(FINDING_ROW, by=DELEGATED_CHECKER)])
    line = read_short_lines(short_conf)[0]
    assert line.checked_ok() and not line.owner_ok()
    assert "finding:FN-x" in usable_lines(short_conf)
    assert line_state(line, base_rows(short_conf)["finding:FN-x"]) == "ok"


@pytest.mark.parametrize("by", ["AI（調べ役と見直し役）", "Claude", ""])
def test_other_checkers_are_not_usable(short_conf, by):
    write_short(short_conf, [owner_row(FINDING_ROW, by=by)])
    line = read_short_lines(short_conf)[0]
    assert not line.checked_ok() and usable_lines(short_conf) == {}
    assert line_state(line, base_rows(short_conf)["finding:FN-x"]) == "stale"


def test_line_state_draft_is_stale(short_conf):
    write_short(short_conf, [FINDING_ROW])  # 印が無い
    line = read_short_lines(short_conf)[0]
    assert line_state(line, base_rows(short_conf)["finding:FN-x"]) == "stale"


def test_edit_drops_owner_mark(short_conf):
    row = owner_row(FINDING_ROW)
    row["say_ja"] = row["say_ja"].replace("傾向", "様子")
    write_short(short_conf, [row])
    assert not read_short_lines(short_conf)[0].owner_ok()


@pytest.mark.parametrize(
    "patch, words",
    [
        ({"say_ja": "短い。"}, "20〜90字"),
        ({"say_ja": "切り離しにくい傾向がありました。"}, "です・ます"),
        (
            {
                "say_ja": "仕事をやり終えたと思えなかった日ほど、"
                "その晩に気持ちを切り離しにくく、効果があった。"
            },
            "効き目",
        ),
        (
            {
                "say_ja": "「仕事をやり終えたと思えなかった日」ほど、"
                "その晩に気持ちを切り離しにくかった。"
            },
            "「」",
        ),
        (
            {
                "say_ja": "120人の働く人では、やり終えたと思えなかった日ほど、"
                "その晩に切り離しにくかった。"
            },
            "元の行に無い数字（120）",
        ),
        (
            {"say_ja": "やり終えたと思えなかった日ほど、その晩に切り離しにくい傾向があった"},
            "「。」で終える",
        ),
        (
            {
                "pop_point_ja": "オランダの働く人86人に、5日間、毎晩、"
                "仕事のあとに尋ねたものを集めて分けて見たもの"
            },
            "40字まで",
        ),
        ({"pop_point_ja": "オランダの働く人86人に尋ねたものです"}, "です・ます"),
        ({"limits_point_ja": "どちらが先かは分からない。"}, "「。」で終えない"),
        ({"who_ja": "古代ローマの皇帝だ。"}, "who_ja は senjin の行だけ"),
    ],
)
def test_finding_row_problems(short_conf, patch, words):
    write_short(short_conf, [{**owner_row(FINDING_ROW), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)


@pytest.mark.parametrize(
    "patch, words",
    [
        # 誰に何をしたかの 1 文で、「研究がある。」「実験がある。」などで終える
        ({"say_ja": "オランダで働く86人に、毎晩その日のことをたずねた。"}, "で終える"),
        (
            {"say_ja": "オランダで働く86人を調べた。毎晩その日のことをたずねた研究がある。"},
            "1文で書く",
        ),
        ({"say_ja": "働く人の研究がある。"}, "20〜90字"),
        ({"say_ja": "オランダで働く120人に、毎晩たずねた研究がある。"}, "元の行に無い数字（120）"),
        ({"pop_point_ja": "オランダの働く人86人"}, "pop_point_ja は finding の行だけ"),
    ],
)
def test_finding_how_row_problems(short_conf, patch, words):
    write_short(short_conf, [{**owner_row(HOW_ROW), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)


@pytest.mark.parametrize("end", ["研究", "実験", "調査", "分析"])
def test_finding_how_row_may_end_with_the_kind_of_study(short_conf, end):
    text = f"オランダで働く86人に、5日間、毎晩その日のことをたずねた{end}がある。"
    write_short(short_conf, [owner_row({**HOW_ROW, "say_ja": text})])
    assert usable_lines(short_conf)["finding_how:FN-x"].say_ja == text


def test_finding_how_row_is_stale_when_the_study_row_changes(short_conf):
    write_short(short_conf, [owner_row(HOW_ROW)])
    edit_finding(short_conf, "FN-x", population_ja="オランダの働く人80人")
    assert usable_lines(short_conf) == {}


def test_finding_long_pop_point_triggers_only_the_length_problem(short_conf):
    text = "オランダの働く人86人に、5日間、毎晩、仕事のあとに尋ねたものを集めて分けて見たもの"
    assert len(text) > 40
    write_short(short_conf, [{**owner_row(FINDING_ROW), "pop_point_ja": text}])
    with pytest.raises(ShortLinesError) as e:
        read_short_lines(short_conf)
    assert "40字まで" in str(e.value)
    assert "です・ます" not in str(e.value) and "元の行に無い数字" not in str(e.value)


def test_excluded_category_word_is_a_problem(short_conf):
    (short_conf / "blocked_keywords.yaml").write_text(
        "categories:\n  お金:\n    - 株\n", encoding="utf-8"
    )
    row = {**owner_row(FINDING_ROW), "say_ja": FINDING_ROW["say_ja"].replace("仕事", "株")}
    write_short(short_conf, [row])
    with pytest.raises(ShortLinesError, match="除外カテゴリ"):
        read_short_lines(short_conf)


@pytest.mark.parametrize(
    "base_row, patch, words",
    [
        (SERIES_ROW, {"say_ja": "週60時間以上働いた人の割合。"}, "名詞の形"),
        (SERIES_ROW, {"say_ja": "週60時間以上働いた人が減った割合"}, "増え方の言葉"),
        (SERIES_ROW, {"say_ja": "週70時間以上働いた人の割合"}, "元の行に無い数字（70）"),
        (
            SERIES_ROW,
            {
                "say_ja": "農業・林業以外の産業で働く15歳以上の雇われて働く人のうち"
                "週60時間以上働いた人の割合"
            },
            "40字まで",
        ),
        (STAT_ROW, {"say_ja": "週60時間以上働く人が増えた割合"}, "増え方の言葉"),
        (
            SENJIN_ROW,
            {"source_url": "https://ja.wikipedia.org/wiki/x"},
            "ウィキペディア",
        ),
        (SENJIN_ROW, {"evidence": ""}, "evidence が空"),
        (SENJIN_ROW, {"who_ja": "研究でも知られた皇帝だ。"}, "研究と調査の言葉"),
        (SENJIN_ROW, {"who_ja": "古代ローマの皇帝で、手記を書き続けた人だ"}, "「。」で終える"),
        (
            SENJIN_ROW,
            {"say_ja": "古代ローマの皇帝"},
            "say_ja は finding・finding_how・series・stat・proposal の行だけ",
        ),
        (SERIES_ROW, {"pop_point_ja": "どこか"}, "pop_point_ja は finding の行だけ"),
    ],
)
def test_other_kind_problems(short_conf, base_row, patch, words):
    write_short(short_conf, [{**owner_row(base_row), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)


def test_whole_file_stops_and_lists_every_problem(short_conf):
    write_short(
        short_conf,
        [
            {**owner_row(FINDING_ROW), "say_ja": "短い。"},
            {**owner_row(SERIES_ROW), "say_ja": "x。"},
        ],
    )
    with pytest.raises(ShortLinesError) as e:
        read_short_lines(short_conf)
    assert "2行目" in str(e.value) and "3行目" in str(e.value)


def test_id_kind_ref_must_agree_and_be_unique(short_conf):
    good = owner_row(FINDING_ROW)
    write_short(short_conf, [{**good, "short_id": "finding:FN-y"}])
    with pytest.raises(ShortLinesError, match="kind:ref_id"):
        read_short_lines(short_conf)
    write_short(short_conf, [good, good])
    with pytest.raises(ShortLinesError, match="重なっている"):
        read_short_lines(short_conf)
    write_short(short_conf, [{**good, "kind": "paper", "short_id": "paper:FN-x"}])
    with pytest.raises(ShortLinesError, match="kind は"):
        read_short_lines(short_conf)
    assert short_id("finding", "FN-x") == "finding:FN-x" and "finding" in KINDS


def test_row_without_base_loads_and_is_unusable(short_conf):  # R9
    # 元の行が無くなった行（統計の replaces で外した・研究を消した）は、読み込みを止めない。
    # 使えない行（no_base）として数える
    row = {**owner_row(FINDING_ROW), "short_id": "finding:FN-none", "ref_id": "FN-none"}
    write_short(short_conf, [row, owner_row(SENJIN_ROW)])
    rows = read_short_lines(short_conf)
    assert [r.short_id for r in rows] == ["finding:FN-none", "senjin:SJ-x"]
    assert line_state(rows[0], base_rows(short_conf).get("finding:FN-none")) == "no_base"
    assert set(usable_lines(short_conf)) == {"senjin:SJ-x"}


def test_base_number_change_makes_the_row_stale_not_unreadable(short_conf):  # C1・R9
    # 元の行の数字を直した（86人→90人）：前の短い言い方の 86 は今の元の行に無いが、
    # 読み込みは止めず、その行は「確かめ直し」（stale）。ほかの行は使える
    write_short(short_conf, [owner_row(FINDING_ROW), owner_row(SENJIN_ROW)])
    edit_finding(short_conf, "FN-x", population_ja="オランダの働く人90人")
    rows = read_short_lines(short_conf)
    assert line_state(rows[0], base_rows(short_conf)["finding:FN-x"]) == "stale"
    assert set(usable_lines(short_conf)) == {"senjin:SJ-x"}


@pytest.mark.parametrize(
    "patch, words",
    [
        ({"say_ja": "切り離しにくい傾向がありました。"}, "です・ます"),
        ({"say_ja": "短い。"}, "20〜90字"),
        ({"pop_point_ja": "「オランダの働く人」86人"}, "「」"),
        ({"status": "done"}, "status は"),
    ],
)
def test_stale_or_baseless_row_still_follows_the_other_rules(short_conf, patch, words):  # R9
    # 元の行に頼らない決まり（字数・終わり方・言葉・状態など）は、どの行にも当てる
    edit_finding(short_conf, "FN-x", population_ja="オランダの働く人90人")
    write_short(short_conf, [{**owner_row(FINDING_ROW), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)
    gone = {"short_id": "finding:FN-none", "ref_id": "FN-none"}
    write_short(short_conf, [{**owner_row(FINDING_ROW), **gone, **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)


def test_numbers_are_checked_only_against_the_current_base(short_conf):  # R9
    # ref_sha が今の元の行と同じ行は、今までどおり元の行に無い数字で止まる
    write_short(short_conf, [{**owner_row(FINDING_ROW), "pop_point_ja": "オランダの働く人90人"}])
    with pytest.raises(ShortLinesError, match="元の行に無い数字（90）"):
        read_short_lines(short_conf)


def test_draft_without_base_is_a_problem_for_the_page_and_the_merge(short_conf):
    # 下書き（ページ）と取り込みで書く行は、今の元の行で確かめる（無ければ問題）
    from koten.findings import read_blocked
    from koten.shortlines import short_problems

    row = {**FINDING_ROW, "short_id": "finding:FN-none", "ref_id": "FN-none"}
    got = short_problems(row, base=None, blocked=read_blocked(short_conf))
    assert any("元の行が無い" in p for p in got)


def test_senjin_who_is_one_sentence(short_conf):  # M4
    row = {**owner_row(SENJIN_ROW), "who_ja": "古代ローマの皇帝だ。手記を書き続けた人だ。"}
    write_short(short_conf, [row])
    with pytest.raises(ShortLinesError, match="1文"):
        read_short_lines(short_conf)


def test_senjin_who_may_name_a_scholar_by_job(short_conf):
    """片仮名の名前のすぐ前の肩書（哲学者のセネカ）は、研究の話ではない。ほかの「学者」は止める。"""
    ok = "古代ローマの人で、一日の終え方を、哲学者のセネカが書き残している。"
    write_short(short_conf, [owner_row({**SENJIN_ROW, "who_ja": ok})])
    assert read_short_lines(short_conf)[0].who_ja == ok
    for bad in (
        "古代ローマの人で、哲学者が好んで語る皇帝である。",
        "古代ローマの、学者の皇帝である。",
    ):
        write_short(short_conf, [owner_row({**SENJIN_ROW, "who_ja": bad})])
        with pytest.raises(ShortLinesError, match="研究と調査の言葉"):
            read_short_lines(short_conf)


def test_senjin_evidence_has_no_corner_quotes(short_conf):  # M5
    row = {**owner_row(SENJIN_ROW), "evidence": "第1巻の序に「皇帝」とある"}
    write_short(short_conf, [row])
    with pytest.raises(ShortLinesError, match="evidence に引用（「」）"):
        read_short_lines(short_conf)
    # 英語の本の語句を ' ' で示すのはよい（下書きの evidence の書き方）
    ok = {**owner_row(SENJIN_ROW), "evidence": "book-1.xhtml 'the emperor' の段落で確かめた"}
    write_short(short_conf, [ok])
    assert read_short_lines(short_conf)[0].evidence == ok["evidence"]


def test_no_file_is_empty(tmp_path):
    assert read_short_lines(tmp_path) == []
    assert usable_lines(tmp_path) == {}


def test_columns_must_match(short_conf):
    write_csv(short_conf / SHORT_FILE, SHORT_COLUMNS[:-1], [owner_row(FINDING_ROW)])
    with pytest.raises(ShortLinesError, match="列は"):
        read_short_lines(short_conf)


def test_blank_rows_are_skipped(short_conf):
    write_short(short_conf, [{c: "" for c in SHORT_COLUMNS}, owner_row(FINDING_ROW)])
    assert len(read_short_lines(short_conf)) == 1


# --- 回に要る短い言い方（段3-1 Task 4） ---------------------------------------------------


def test_needed_refs_dedup_kinds():
    from koten.shortlines import needed_refs

    plan = {"chapters": [
        {"role": "stats_now", "stat_ids": ["lfs_long_hours@2025", "anzen_r7_amount"]},
        {"role": "stats_past", "stat_ids": ["lfs_long_hours@2018~2025"]},
        {"role": "study", "finding_ids": ["FN-a"]},
        {"role": "coping_work", "finding_ids": [], "senjin_id": "SJ-x"},
        {"role": "coping", "finding_ids": ["FN-b"], "senjin_id": None},
        {"role": "story", "candidate_ids": ["c1"]},
    ]}  # fmt: skip
    assert needed_refs(plan) == [
        ("series", "lfs_long_hours"),
        ("stat", "anzen_r7_amount"),
        ("finding", "FN-a"),
        ("finding_how", "FN-a"),
        ("senjin", "SJ-x"),
        ("finding", "FN-b"),
        ("finding_how", "FN-b"),
    ]
    assert needed_refs({}) == []  # 章の無い企画（古い版）


def test_needed_refs_names_an_unreadable_key():
    from koten.shortlines import ShortLinesError, needed_refs

    with pytest.raises(ShortLinesError, match="a@b@c"):
        needed_refs({"chapters": [{"stat_ids": ["a@b@c"]}]})


def test_proposal_row_follows_the_target_list(short_conf):
    """提案を短い文に分けた行：元の文は的の一覧の提案の文。一覧の文が変われば使えない。"""
    write_targets(short_conf, tested="仕事のあとに、散歩に出る")
    assert base_rows(short_conf)["proposal:t_x"] == PROPOSAL_BASE
    # 試した研究の手の文は、的の鍵/研究の ID
    assert base_rows(short_conf)["proposal:t_x/FN-x"] == {"text": "仕事のあとに、散歩に出る"}
    write_short(short_conf, [owner_row(PROPOSAL_ROW)])
    assert usable_lines(short_conf)["proposal:t_x"].say_ja == PROPOSAL_ROW["say_ja"]
    path = short_conf / "coping_targets.yaml"
    path.write_text(path.read_text("utf-8").replace("仕事の始めに", "昼に"), encoding="utf-8")
    assert usable_lines(short_conf) == {}


@pytest.mark.parametrize(
    "say, words",
    [
        ("朝に、手元の仕事を書き出す。要らないものを外す。", "40〜150字"),
        (
            "仕事の始めに、手元の仕事のそれぞれに、そもそも要るかを問い、決めかねるものは"
            "頼んだ人に確かめる。",
            "2〜6文に分ける",
        ),
        (
            "仕事の始めに、手元の仕事のそれぞれに、そもそも要るか、要るならどこまでで足りるかを"
            "自分に問う。決めかねるものは確かめる。",
            "1文は45字まで",
        ),
        (
            "仕事の始めに、手元の仕事のそれぞれに、二つのことを聞く。研究でも、そもそも要るかを"
            "聞いている。",
            "研究と調査の言葉",
        ),
        (
            "仕事の始めに、手元の仕事のそれぞれに、二つのことを聞く。そうすれば、気持ちが楽になる。",
            "効き目",
        ),
        (
            "仕事の始めに、手元の仕事のそれぞれに、3つのことを聞く。そもそも要るか。どこまでか。",
            "元の行に無い数字（3）",
        ),
        (
            "仕事の始めに、手元の仕事のそれぞれに、二つのことを聞く。そもそも要るか。決めかねる"
            "ものは確かめます。",
            "です・ます",
        ),
    ],
)
def test_proposal_row_problems(short_conf, say, words):
    write_targets(short_conf)
    write_short(short_conf, [{**owner_row(PROPOSAL_ROW), "say_ja": say}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(short_conf)


def test_only_a_long_proposal_asks_for_a_row():
    """45 字までの提案はそのまま読むので、分けた行を求めない。"""
    from koten.shortlines import needed_refs

    long = {"kind": "untested", "text": "あ" * 46}
    tried = {"kind": "tested", "tested": "FN-try", "text": "い" * 46}
    plan = {
        "thesis": {
            "target_id": "t_mind",
            "proposal": tried,
            "work": {"target_id": "t_work", "proposal": long},
            "extra": {"target_id": "t_extra", "proposal": {**long, "text": "う" * 45}},
        },
        "chapters": [
            {"role": "coping_work", "target_id": "t_work"},
            {"role": "coping", "target_id": "t_mind"},
            {"role": "coping_extra", "target_id": "t_extra"},
        ],
    }
    assert needed_refs(plan) == [("proposal", "t_work"), ("proposal", "t_mind/FN-try")]


def test_todo_lists_missing_and_stale(short_conf):
    from koten.shortlines import short_todo

    write_short(short_conf, [owner_row(FINDING_ROW)])
    edit_finding(short_conf, "FN-x", claim_ja="（直した文）")
    plan = {"chapters": [{"role": "study", "finding_ids": ["FN-x"]},
                         {"role": "coping", "finding_ids": [], "senjin_id": "SJ-x"}]}  # fmt: skip
    got = short_todo(plan, short_conf)
    assert [(g["short_id"], g["state"]) for g in got] == [
        ("finding:FN-x", "stale"),
        ("finding_how:FN-x", "missing"),
        ("senjin:SJ-x", "missing"),
    ]
    assert got[2] == {
        "short_id": "senjin:SJ-x", "kind": "senjin", "ref_id": "SJ-x", "state": "missing",
    }  # fmt: skip


def test_todo_is_empty_when_all_ok_and_unknown_ref_is_missing(short_conf):
    from koten.shortlines import short_todo

    write_short(short_conf, [owner_row(FINDING_ROW), owner_row(HOW_ROW)])
    assert short_todo({"chapters": [{"finding_ids": ["FN-x"]}]}, short_conf) == []
    got = short_todo({"chapters": [{"finding_ids": ["FN-none"]}]}, short_conf)
    assert [(g["short_id"], g["state"]) for g in got] == [
        ("finding:FN-none", "no_base"),
        ("finding_how:FN-none", "no_base"),
    ]


def test_limits_point_allows_up_to_80_chars(short_conf):
    ok = "5日間だけの調べで、どちらが先かは分からない・86人だけで、広く当てはまるかは分からない"
    assert 40 < len(ok) <= 80
    write_short(short_conf, [{**owner_row(FINDING_ROW), "limits_point_ja": ok}])
    assert read_short_lines(short_conf)[0].limits_point_ja == ok


def test_limits_point_over_80_chars_fails(short_conf):
    long = "5日間だけの調べで、どちらが先かは分からない・" * 4
    assert len(long) > 80
    write_short(short_conf, [{**owner_row(FINDING_ROW), "limits_point_ja": long}])
    with pytest.raises(ShortLinesError, match="80字まで"):
        read_short_lines(short_conf)
