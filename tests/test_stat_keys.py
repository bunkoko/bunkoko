"""統計の記号（段2・設計 §6.2・§6.3）：stats.csv の行・系列の1点・比べる2点を1つの答えで読み、
文（比べる文の動きの言葉も）はコードが書く。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from koten.db import AI_CHECKER, DELEGATED_CHECKER, HUMAN_CHECKER
from koten.script.placeholders import (
    _strip_tail_notes,
    format_stat,
    index_base,
    is_ratio_unit,
    move_word,
    stat_keys,
)
from koten.stats.keys import (
    KeyFormatError,
    StatKey,
    key_sha,
    parse_key,
    resolve_key,
    series_entry,
    series_from_ssd,
)
from koten.stats.series import parse_points
from tests.stat_keys_fixture import build_kdb, rewrite, say


@pytest.fixture
def kdb(settings_file, tmp_path):
    return build_kdb(settings_file, tmp_path)


def test_parse_key_forms():
    assert parse_key(" old_stat ") == StatKey("old_stat", "stat", "old_stat")
    assert parse_key("work_rate@2024") == StatKey("work_rate@2024", "point", "work_rate", "2024")
    assert parse_key("work_rate@2019~2024") == StatKey(
        "work_rate@2019~2024", "compare", "work_rate", "2019", "2024"
    )
    bad = (
        "work_rate@24",
        "work_rate@2019〜2024",
        "work_rate@2019～2024",
        "work_rate@2019 ~2024",
        "Work_rate@2019",
        "work_rate@2019~2024~2025",
    )
    for key in bad:
        with pytest.raises(KeyFormatError):
            parse_key(key)


def test_stat_keys_in_order_stripped_without_repeats():
    # 文の中の統計の記号：出てきた順・前後の空白を取る・重ねない。ほかの記号は数えない（R9-1）
    text = (
        "{{stat: hours_fy@1986~2021 }}と{{fact:F1.year}}、{{stat:old_stat}}。"
        "また{{stat:hours_fy@1986~2021}}と{{stat:idx@2025}}"
    )
    assert stat_keys(text) == ["hours_fy@1986~2021", "old_stat", "idx@2025"]
    assert stat_keys("記号の無い文。") == []


def test_sentences(kdb):
    d, why = resolve_key(kdb.conn, "work_rate@2024")
    assert why == ""
    assert (d["value"], d["period_label"], d["unchecked"], d["checked_by"], d["trend"]) == (
        "12.5",
        "2024年",
        ["work_rate"],
        AI_CHECKER,
        "",
    )
    assert say(kdb.conn, "work_rate@2024") == "就業している人の割合は12.5％（労働力調査、2024年）"
    assert say(kdb.conn, "work_rate@2019~2024") == (
        "就業している人の割合は、2019年の11.0％から、2024年には12.5％に上がった（労働力調査）"
    )
    got = resolve_key(kdb.conn, "work_rate@2019~2024")[0]["points"]
    assert [p["period"] for p in got] == ["2019", "2020", "2021", "2024"]
    assert resolve_key(kdb.conn, "work_rate@2019~2020")[0]["move"] == "変わらなかった"  # 11.0 と 11
    assert say(kdb.conn, "work_rate@2019~2020") == (
        "就業している人の割合は、2019年の11.0％から、2020年も11％で、変わらなかった（労働力調査）"
    )
    assert say(kdb.conn, "hours_fy@1986~2021") == (
        "1日に仕事をした時間の平均は、1986年度の444分から、2021年度には387分に減った"
        "（社会・人口統計体系）"
    )
    assert say(kdb.conn, "idx@2018~2025") == (
        "所定外労働時間の指数は、2018年の96.6から、2025年には106.8に増えた"
        "（2020年平均＝100。毎月勤労統計調査）"
    )
    assert say(kdb.conn, "idx@2025") == (
        "所定外労働時間の指数は106.8（2020年平均＝100。毎月勤労統計調査、2025年）"
    )
    assert "2018年の1,398万人から、2025年には253万人に減った" in say(kdb.conn, "people@2018~2025")


def test_stats_csv_rows_keep_todays_answer_and_sentence(kdb):
    row = kdb.conn.execute("SELECT * FROM stats WHERE stat_id = 'old_stat'").fetchone()
    assert resolve_key(kdb.conn, " old_stat ") == (dict(row), "")
    assert say(kdb.conn, "old_stat") == (
        "仕事の量を挙げた人の割合は39.5%（労働安全衛生調査、2025年）"
    )
    kdb.conn.execute("UPDATE stats SET status = '保留' WHERE stat_id = 'old_stat'")
    assert resolve_key(kdb.conn, "old_stat") == (None, "保留になった（台本では使わない）")


def test_refusals(kdb):
    cases = {
        "work_rate@2016~2024": "調べ方が変わっている",
        "work_rate@2021": "2021 は数が無い（…）",
        "work_rate@2023": "2023 の点が無い",
        "work_rate@2024~2019": "前の年を先に書く",
        "work_rate@2024~2024": "前の年を先に書く",
        "nope@2024": "統計の系列に無い（stat_series.csv から消えた）",
        "gone": "統計の表に無い（stats.csv から消えた）",
    }
    for key, why in cases.items():
        d, got = resolve_key(kdb.conn, key)
        assert d is None and got.startswith(why), (key, got)
    assert resolve_key(kdb.conn, "work_rate@2024~2019") == (None, "前の年を先に書く（2024~2019）")
    old = kdb.conn.execute("SELECT * FROM stats WHERE stat_id = 'old_stat'").fetchone()
    assert resolve_key(kdb.conn, "old_stat") == (dict(old), "")
    assert resolve_key(kdb.conn, "work_rate@2019 ~2024") == (
        None,
        "記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>）",
    )
    rewrite(kdb, held="work_rate")
    assert resolve_key(kdb.conn, "work_rate@2024") == (None, "保留になった（台本では使わない）")


def test_sha_follows_the_numbers_and_stale_is_a_note(kdb):
    a = key_sha(resolve_key(kdb.conn, "work_rate@2019~2024")[0])
    rewrite(kdb, value={("work_rate", "2024"): "12.6"}, latest_known={"work_rate": "2025"})
    d, why = resolve_key(kdb.conn, "work_rate@2019~2024")
    assert why == "" and key_sha(d) != a
    assert d["notes"] == ["元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"]


def test_move_words():
    assert move_word("…の割合（年平均）", "人", "1", "2") == "上がった"
    assert move_word("取得率", "件", "2", "1") == "下がった"
    assert move_word("差", "ポイント", "1", "2") == "上がった"
    assert move_word("人の数（年平均）", "万人", "2", "1") == "減った"
    assert move_word("人の数（年平均）", "万人", "1", "2") == "増えた"
    assert move_word("人の数", "％", "1", "2") == "上がった"  # 単位は norm_unit のあとで見る
    # 終わりの括弧は何度でも外す（全角・半角・入れ子）。数は Decimal で比べる（, と .0 は同じ数）
    assert move_word("…の割合（年平均）(推計)", "人", "2", "1") == "下がった"
    assert move_word("…人の割合（労働安全衛生調査（実態調査））", "人", "1", "2") == "上がった"
    assert move_word("人の数", "万人", "1,398", "1398.0") == "変わらなかった"
    with pytest.raises(ValueError):
        move_word("人の数", "万人", "1", "…")


def test_is_ratio_unit_needs_the_whole_unit():
    assert is_ratio_unit("％") is True and is_ratio_unit("ポイント") is True
    assert is_ratio_unit("%ポイント") is False and is_ratio_unit("人") is False


def test_tail_notes_are_balanced_groups_at_the_end():
    assert _strip_tail_notes("人の割合") == "人の割合"  # 括弧の無い label はそのまま
    assert _strip_tail_notes("…人の割合（労働安全衛生調査（実態調査））") == "…人の割合"
    assert _strip_tail_notes("…の割合（年平均）(推計）") == "…の割合"  # 全角・半角が混ざっても
    assert _strip_tail_notes("割合（年平均）の人数") == "割合（年平均）の人数"  # 終わりでない括弧
    assert _strip_tail_notes("人の数）") == "人の数）"  # 釣り合わない閉じ括弧は外さない


def test_index_base():
    assert index_base("指数") == ""
    assert index_base("指数（2020年平均＝100）") == "2020年平均＝100"
    assert index_base("指数(2015年=100)") == "2015年=100"
    assert index_base("指数（2020年＝100）（季節調整値）") is None
    assert index_base("万人") is None and index_base("％") is None
    # 基準を読めない指数の単位は、ふつうの単位として値のあとに付ける
    d = {
        "kind": "point",
        "label": "所定外労働時間の指数",
        "value": "106.8",
        "unit": "指数（2020年＝100）（季節調整値）",
        "survey": "毎月勤労統計調査",
        "period_label": "2025年",
    }
    assert format_stat(d) == (
        "所定外労働時間の指数は106.8指数（2020年＝100）（季節調整値）（毎月勤労統計調査、2025年）"
    )


def test_an_unchanged_index_keeps_the_base_in_the_closing_bracket(kdb):
    rewrite(kdb, value={("idx", "2025"): "96.60"})
    assert say(kdb.conn, "idx@2018~2025") == (
        "所定外労働時間の指数は、2018年の96.6から、2025年も96.60で、変わらなかった"
        "（2020年平均＝100。毎月勤労統計調査）"
    )


def test_trend_only_inside_the_checked_range(kdb):
    keys = ("trend_rate@2016~2018", "trend_rate@2015~2018", "trend_rate@2018")
    got = {k: resolve_key(kdb.conn, k)[0] for k in keys}
    assert {k: d["trend"] for k, d in got.items()} == {
        "trend_rate@2016~2018": "増加",
        "trend_rate@2015~2018": "",
        "trend_rate@2018": "",
    }
    inside = got["trend_rate@2016~2018"]
    assert inside["trend_note"] and got["trend_rate@2015~2018"]["trend_note"] == ""
    # オーナーの行は、確かめたままなら「オーナー」で、確かめる行に出ない
    assert (inside["checked_by"], inside["unchecked"]) == (HUMAN_CHECKER, [])
    rewrite(kdb, value={("trend_rate", "2018"): "5"})  # 数が変わればオーナーの確かめが外れる
    d = resolve_key(kdb.conn, "trend_rate@2016~2018")[0]
    assert (d["trend"], d["checked_by"], d["unchecked"]) == ("", AI_CHECKER, ["trend_rate"])


def test_compare_answer_lists_the_points_of_the_same_segment(kdb):
    d = resolve_key(kdb.conn, "work_rate@2019~2020")[0]
    assert (d["kind"], d["stat_id"], d["series_ids"]) == (
        "compare",
        "work_rate@2019~2020",
        ["work_rate"],
    )
    assert (d["year1"], d["value1"], d["period_label1"]) == ("2019", "11.0", "2019年")
    assert (d["year2"], d["value2"], d["period_label2"]) == ("2020", "11", "2020年")
    assert (d["year"], d["value"], d["period_label"]) == ("2020", "11", "2020年")
    # 比べる2点と同じ区切りの点を年の順に（2 つの年の外の点も。印の年は value ""）。
    # 2014・2016 は前の区切りなので入らない
    assert d["points"] == [
        {"period": "2019", "label": "2019年", "value": "11.0"},
        {"period": "2020", "label": "2020年", "value": "11"},
        {"period": "2021", "label": "2021年", "value": ""},
        {"period": "2024", "label": "2024年", "value": "12.5"},
    ]
    assert d["cycle"] == 0 and d["uses_api"] is False and d["source_kind"] == "estat_file"
    # 5 年ごとの調査なら cycle は 5（あいだの年は抜けた年ではない）
    every5 = [("hours_fy", str(y), "400") for y in range(1991, 2021, 5)]
    rewrite(kdb, extra_points=every5)
    d = resolve_key(kdb.conn, "hours_fy@1986~2021")[0]
    assert d["cycle"] == 5 and [p["label"] for p in d["points"]][:2] == ["1986年度", "1991年度"]


def test_series_entry_reads_the_same_from_rows_outside_the_ssd(kdb):
    row = kdb.conn.execute("SELECT * FROM stat_series WHERE series_id = 'work_rate'").fetchone()
    s = series_from_ssd(row)  # sqlite3.Row のまま
    assert s == series_from_ssd(dict(row))
    assert (s.themes, s.unit, [b.before for b in s.breaks]) == (("仕事の量",), "％", ["2019"])
    pts = parse_points(
        [
            {"series_id": "work_rate", "period": "2019", "value": "11.0"},
            {"series_id": "work_rate", "period": "2024", "value": "12.5"},
        ]
    )
    key = parse_key("work_rate@2019~2024")
    owner = replace(s, checked_by=HUMAN_CHECKER)  # owner_ok は、確かめた人のいる行で
    d, why = series_entry(key, owner, pts, owner_ok=True, trend_ok=False, stale=True)
    assert why == "" and (d["checked_by"], d["unchecked"]) == (HUMAN_CHECKER, [])
    assert d["notes"] == ["元の資料に新しい年がある（2024。uv run koten stats fetch --refresh）"]
    assert format_stat(d) == say(kdb.conn, "work_rate@2019~2024")
    with pytest.raises(ValueError):
        series_entry(parse_key("old_stat"), s, pts, owner_ok=True, trend_ok=False, stale=False)


def test_series_entry_carries_the_real_checker(kdb):
    # 答えの checked_by は、系列の行の確かめた人のまま（任せた確かめをオーナーと言わない。最終見直し
    # M1）。確かめていない（owner_ok でない）行は AI
    row = kdb.conn.execute("SELECT * FROM stat_series WHERE series_id = 'work_rate'").fetchone()
    s = series_from_ssd(row)
    pts = parse_points([{"series_id": "work_rate", "period": "2024", "value": "12.5"}])
    key = parse_key("work_rate@2024")
    flags = {"trend_ok": False, "stale": False}
    for by in (HUMAN_CHECKER, DELEGATED_CHECKER):
        d, _ = series_entry(key, replace(s, checked_by=by), pts, owner_ok=True, **flags)
        assert (d["checked_by"], d["unchecked"]) == (by, [])
        d, _ = series_entry(key, replace(s, checked_by=by), pts, owner_ok=False, **flags)
        assert (d["checked_by"], d["unchecked"]) == (AI_CHECKER, ["work_rate"])
    # 確かめた人の無い行を owner_ok で渡しても、オーナーとは書かない
    d, _ = series_entry(key, replace(s, checked_by=AI_CHECKER), pts, owner_ok=True, **flags)
    assert d["checked_by"] == AI_CHECKER
