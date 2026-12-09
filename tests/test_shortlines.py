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
    SENJIN_ROW,
    SERIES_ROW,
    STAT_ROW,
    edit_finding,
    owner_row,
    write_csv,
    write_short,
)


def test_owner_row_reads_and_is_usable(sconf):
    write_short(sconf, [owner_row(FINDING_ROW)])
    rows = read_short_lines(sconf)
    assert rows[0].owner_ok() and "finding:FN-x" in usable_lines(sconf)


def test_all_kinds_are_readable(sconf):
    write_short(sconf, [owner_row(r) for r in (FINDING_ROW, SERIES_ROW, STAT_ROW, SENJIN_ROW)])
    assert set(usable_lines(sconf)) == {
        "finding:FN-x",
        "series:sx_series",
        "stat:st_x",
        "senjin:SJ-x",
    }


def test_stale_when_base_changes(sconf):  # Review Focus 1
    write_short(sconf, [owner_row(FINDING_ROW)])
    edit_finding(sconf, "FN-x", claim_ja="（直した文）")
    assert read_short_lines(sconf)[0].owner_ok()  # 読み込みは止めない
    assert usable_lines(sconf) == {}
    assert line_state(read_short_lines(sconf)[0], base_rows(sconf)["finding:FN-x"]) == "stale"


def test_line_state_ok_missing_no_base(sconf):
    write_short(sconf, [owner_row(FINDING_ROW)])
    line = read_short_lines(sconf)[0]
    base = base_rows(sconf)["finding:FN-x"]
    assert line_state(line, base) == "ok"
    assert line_state(None, base) == "missing"
    assert line_state(line, None) == "no_base"
    assert line_state(None, None) == "no_base"  # 元の行が先（git pull の前は下書きを頼まない）


def test_line_state_draft_is_stale(sconf):
    write_short(sconf, [FINDING_ROW])  # 印が無い
    line = read_short_lines(sconf)[0]
    assert line_state(line, base_rows(sconf)["finding:FN-x"]) == "stale"


def test_edit_drops_owner_mark(sconf):
    row = owner_row(FINDING_ROW)
    row["say_ja"] = row["say_ja"].replace("傾向", "様子")
    write_short(sconf, [row])
    assert not read_short_lines(sconf)[0].owner_ok()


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
def test_finding_row_problems(sconf, patch, words):
    write_short(sconf, [{**owner_row(FINDING_ROW), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(sconf)


def test_finding_long_pop_point_triggers_only_the_length_problem(sconf):
    text = "オランダの働く人86人に、5日間、毎晩、仕事のあとに尋ねたものを集めて分けて見たもの"
    assert len(text) > 40
    write_short(sconf, [{**owner_row(FINDING_ROW), "pop_point_ja": text}])
    with pytest.raises(ShortLinesError) as e:
        read_short_lines(sconf)
    assert "40字まで" in str(e.value)
    assert "です・ます" not in str(e.value) and "元の行に無い数字" not in str(e.value)


def test_excluded_category_word_is_a_problem(sconf):
    (sconf / "blocked_keywords.yaml").write_text(
        "categories:\n  お金:\n    - 株\n", encoding="utf-8"
    )
    row = {**owner_row(FINDING_ROW), "say_ja": FINDING_ROW["say_ja"].replace("仕事", "株")}
    write_short(sconf, [row])
    with pytest.raises(ShortLinesError, match="除外カテゴリ"):
        read_short_lines(sconf)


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
        (SENJIN_ROW, {"say_ja": "古代ローマの皇帝"}, "say_ja は finding・series・stat の行だけ"),
        (SERIES_ROW, {"pop_point_ja": "どこか"}, "pop_point_ja は finding の行だけ"),
    ],
)
def test_other_kind_problems(sconf, base_row, patch, words):
    write_short(sconf, [{**owner_row(base_row), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(sconf)


def test_whole_file_stops_and_lists_every_problem(sconf):
    write_short(
        sconf,
        [
            {**owner_row(FINDING_ROW), "say_ja": "短い。"},
            {**owner_row(SERIES_ROW), "say_ja": "x。"},
        ],
    )
    with pytest.raises(ShortLinesError) as e:
        read_short_lines(sconf)
    assert "2行目" in str(e.value) and "3行目" in str(e.value)


def test_id_kind_ref_must_agree_and_be_unique(sconf):
    good = owner_row(FINDING_ROW)
    write_short(sconf, [{**good, "short_id": "finding:FN-y"}])
    with pytest.raises(ShortLinesError, match="kind:ref_id"):
        read_short_lines(sconf)
    write_short(sconf, [good, good])
    with pytest.raises(ShortLinesError, match="重なっている"):
        read_short_lines(sconf)
    write_short(sconf, [{**good, "kind": "paper", "short_id": "paper:FN-x"}])
    with pytest.raises(ShortLinesError, match="kind は"):
        read_short_lines(sconf)
    assert short_id("finding", "FN-x") == "finding:FN-x" and "finding" in KINDS


def test_missing_base_is_a_problem(sconf):
    row = {**owner_row(FINDING_ROW), "short_id": "finding:FN-none", "ref_id": "FN-none"}
    write_short(sconf, [row])
    with pytest.raises(ShortLinesError, match="元の行が無い"):
        read_short_lines(sconf)


def test_no_file_is_empty(tmp_path):
    assert read_short_lines(tmp_path) == []
    assert usable_lines(tmp_path) == {}


def test_columns_must_match(sconf):
    write_csv(sconf / SHORT_FILE, SHORT_COLUMNS[:-1], [owner_row(FINDING_ROW)])
    with pytest.raises(ShortLinesError, match="列は"):
        read_short_lines(sconf)


def test_blank_rows_are_skipped(sconf):
    write_short(sconf, [{c: "" for c in SHORT_COLUMNS}, owner_row(FINDING_ROW)])
    assert len(read_short_lines(sconf)) == 1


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
        ("senjin", "SJ-x"),
        ("finding", "FN-b"),
    ]
    assert needed_refs({}) == []  # 章の無い企画（古い版）


def test_needed_refs_names_an_unreadable_key():
    from koten.shortlines import ShortLinesError, needed_refs

    with pytest.raises(ShortLinesError, match="a@b@c"):
        needed_refs({"chapters": [{"stat_ids": ["a@b@c"]}]})


def test_todo_lists_missing_and_stale(sconf):
    from koten.shortlines import short_todo

    write_short(sconf, [owner_row(FINDING_ROW)])
    edit_finding(sconf, "FN-x", claim_ja="（直した文）")
    plan = {"chapters": [{"role": "study", "finding_ids": ["FN-x"]},
                         {"role": "coping", "finding_ids": [], "senjin_id": "SJ-x"}]}  # fmt: skip
    got = short_todo(plan, sconf)
    assert [(g["short_id"], g["state"]) for g in got] == [
        ("finding:FN-x", "stale"),
        ("senjin:SJ-x", "missing"),
    ]
    assert got[1] == {
        "short_id": "senjin:SJ-x", "kind": "senjin", "ref_id": "SJ-x", "state": "missing",
    }  # fmt: skip


def test_todo_is_empty_when_all_ok_and_unknown_ref_is_missing(sconf):
    from koten.shortlines import short_todo

    write_short(sconf, [owner_row(FINDING_ROW)])
    assert short_todo({"chapters": [{"finding_ids": ["FN-x"]}]}, sconf) == []
    got = short_todo({"chapters": [{"finding_ids": ["FN-none"]}]}, sconf)
    assert [(g["short_id"], g["state"]) for g in got] == [("finding:FN-none", "no_base")]


def test_limits_point_allows_up_to_80_chars(sconf):
    ok = "5日間だけの調べで、どちらが先かは分からない・86人だけで、広く当てはまるかは分からない"
    assert 40 < len(ok) <= 80
    write_short(sconf, [{**owner_row(FINDING_ROW), "limits_point_ja": ok}])
    assert read_short_lines(sconf)[0].limits_point_ja == ok


def test_limits_point_over_80_chars_fails(sconf):
    long = "5日間だけの調べで、どちらが先かは分からない・" * 4
    assert len(long) > 80
    write_short(sconf, [{**owner_row(FINDING_ROW), "limits_point_ja": long}])
    with pytest.raises(ShortLinesError, match="80字まで"):
        read_short_lines(sconf)
