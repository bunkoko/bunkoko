"""割合の系列（段2・設計 §6.10）：分子 ÷ 分母 × 100 をプログラムが Decimal で出す。

台帳の決まり（series_problems）・点の作り方（derive_points）・記号の答え（割合・分子・分母の
3 つの行）・確かめのカード（年ごとに分子・分母・割合）・説明欄の「加工して作成」・統計の流れ
（分母を単独で選ばない）・stats fetch（分子と分母のあとに割合を書く）。系列と数は試しのもの
（実の台帳の数ではない）。オーナーの 2 行の指紋は凍らせた写し（tests/owner_rows.py）で守る。
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

import koten.cli as cli
from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import HUMAN_CHECKER, connect, load_series
from koten.embed.encoder import HashEncoder
from koten.media.prepare import kit_input
from koten.media.produce import unchecked_parts
from koten.plan.storyline import choose
from koten.script.placeholders import Resolver
from koten.sources.check import build_page, page_items, todo_drafts, with_series_data
from koten.stats.keys import parse_key, resolve_key, series_entry
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    derive_points,
    meta_dir_for,
    parse_points,
    parse_series,
    read_point_rows,
    series_problems,
)
from tests.owner_rows import OWNER_ROWS, OWNER_SHAS, owner_shas
from tests.s_fixture import S_SERIES, load_s
from tests.stat_keys_fixture import THEMES, build_kdb, point_row, rewrite, say, series_row
from tests.test_estat import cls, data_json, item, meta_json, table_inf, v

SDID = "0003037314"
TITLE = "就業時間別の雇用者数"
URL = f"https://www.e-stat.go.jp/dbview?sid={SDID}"
BREAK = {"before": "2017", "note": "推計の基準が変わった"}
# 分子（オーナーが確かめた API の系列）と分母（AI の API の系列）。同じ表・同じ単位・同じ区切り
NUM = {
    "series_id": "num",
    "label": "週60時間以上働いた雇用者の数（年平均）",
    "unit": "万人",
    "survey": "労働力調査",
    "publisher": "総務省",
    "source_kind": "estat_api",
    "selector": {"statsDataId": SDID, "cdCat04": "13"},
    "table_title": TITLE,
    "url": URL,
    "breaks": [BREAK],
    "checked_by": HUMAN_CHECKER,
}
DEN = {
    **NUM,
    "series_id": "den",
    "label": "仕事をした雇用者の数（年平均）",
    "selector": {"statsDataId": SDID, "cdCat04": "03"},
    "checked_by": "AI（調べ役と見直し役）",
}
SHARE = {
    "series_id": "share",
    "label": "仕事をした雇用者のうち、週60時間以上働いた人の割合",
    "unit": "%",
    "survey": "労働力調査",
    "publisher": "総務省",
    "source_kind": "derived",
    "selector": {"numerator": "num", "denominator": "den", "digits": 1},
    "table_title": TITLE,
    "url": URL,
    "breaks": [BREAK],
}


def _meta(code: str, item_name: str) -> dict:
    return {
        "stats_data_id": SDID,
        "stat_name": "労働力調査",
        "gov_org": "総務省",
        "title": TITLE,
        "chosen": [{"class": "就業時間", "item": item_name, "code": code, "unit": "万人"}],
    }


METAS = {"num": _meta("13", "60時間以上"), "den": _meta("03", "総数")}
NUM_VALUES = {"2011": "…", "2018": "398", "2025": "253"}
DEN_VALUES = {"2011": "…", "2018": "5758", "2025": "5954"}


def share(digits: int = 1, **cells) -> object:
    """割合の Series（分子 num・分母 den）。"""
    sel = {**SHARE["selector"], "digits": digits}
    return parse_series([series_row(**{**SHARE, "selector": sel, **cells})])[0]


def pts(sid: str, values: dict[str, str]) -> list:
    """点（"…" などの数でない文字は印）。API の点と同じに見出し・part は空、単位は万人。"""
    rows = []
    for year, text in values.items():
        row = point_row(sid, year, text)
        rows.append({**row, "part": "", "src_label": "", "src_unit": "万人", "fetched_at": "t"})
    return parse_points(rows)


def _point_dict(p) -> dict[str, str]:
    return {c: getattr(p, c) for c in POINTS_COLUMNS}


@pytest.fixture
def kdb(settings_file, tmp_path):
    """tests/stat_keys_fixture の kdb に、num（オーナー）・den（AI）と、その表の情報、
    share（点は derive_points で作って stat_points.csv に書く）を足す。"""
    kdb = build_kdb(settings_file, tmp_path)
    num, den = pts("num", NUM_VALUES), pts("den", DEN_VALUES)
    made = derive_points(share(), num, den, fetched_at="2026-11-29T00:00:00+00:00")
    rewrite(
        kdb,
        extra_series=[NUM, DEN, SHARE],
        extra_points=[_point_dict(p) for p in [*num, *den, *made]],
        metas=METAS,
    )
    return kdb


@pytest.fixture
def sconf(kdb):
    return kdb.config


def _drafts() -> dict:
    return {"made": "2026-11-29", "stats": [], "findings": [], "leads": [], "series": []}


def test_share_points_are_decimal_and_half_up():
    got = derive_points(
        share(digits=1),
        pts("num", {"2011": "…", "2018": "398", "2025": "253"}),
        pts("den", {"2011": "…", "2018": "5758", "2025": "5954"}),
        fetched_at="t",
    )
    assert [(p.period, p.value, p.src_unit) for p in got] == [
        ("2018", "6.9", "%"),
        ("2025", "4.2", "%"),
    ]
    one = derive_points(
        share(digits=0), pts("num", {"2020": "1"}), pts("den", {"2020": "8"}), fetched_at="t"
    )
    assert one[0].value == "13"  # 12.5 は 0 から遠いほうへ（ROUND_HALF_UP）
    zero = derive_points(
        share(digits=1), pts("num", {"2020": "1"}), pts("den", {"2020": "0"}), fetched_at="t"
    )
    assert zero == []
    # 点の形：見出しは「分子の見出しか ID ÷ 分母の見出しか ID」、part は空、src_sha は 2 つの値の
    # 文字の sha256 の頭 16 桁（JSON の並び ["分子", "分母"] の文字で）
    p = got[0]
    assert (p.series_id, p.mark, p.part, p.src_label, p.fetched_at) == (
        "share",
        "",
        "",
        "num ÷ den",
        "t",
    )
    want = hashlib.sha256(json.dumps(["398", "5758"]).encode("utf-8")).hexdigest()[:16]
    assert p.src_sha == want
    # 見出しがあれば見出し、桁は digits（3 桁）・「,」のある数も読む・片方だけの年は作らない
    labeled = [replace(x, src_label="計") for x in pts("num", {"2020": "1,398"})]
    got = derive_points(
        share(digits=3), labeled, pts("den", {"2020": "5,758", "2021": "6000"}), fetched_at="t"
    )
    assert [(x.period, x.value, x.src_label) for x in got] == [("2020", "24.279", "計 ÷ den")]


def test_derived_rows_follow_the_rules():
    def problems(*rows, metas=METAS):
        return series_problems(
            [series_row(**r) for r in rows],
            [],
            themes=set(THEMES),
            legacy_ids=set(),
            blocked={},
            metas=metas,
        )

    assert problems(NUM, DEN, SHARE) == []

    def hit(text, *rows, metas=METAS):
        got = problems(*rows, metas=metas)
        assert any(text in m for m in got), got

    sel = SHARE["selector"]
    hit(
        "分母（denominator）の nope が台帳に無い",
        NUM,
        {**SHARE, "selector": {**sel, "denominator": "nope"}},
    )
    # 分子が割合の系列
    again = {**SHARE, "series_id": "share2", "selector": {**sel, "numerator": "share"}}
    hit("分子（numerator）の share は割合の系列（derived）", NUM, DEN, SHARE, again)
    hit("割合の系列の unit は %", NUM, DEN, {**SHARE, "unit": "人"})
    hit("breaks に分子・分母の区切りの 2017 が無い", NUM, DEN, {**SHARE, "breaks": []})
    joins = [{"before": "2019", "from": "a", "to": "b", "note": "同じ問い"}]
    hit("割合の系列は joins を使わない", NUM, DEN, {**SHARE, "joins": joins})
    # ほかの決まり：digits・同じ ID・period_kind・単位・同じ表・調査名と作成機関
    hit("selector の digits は 0〜3 の整数", NUM, DEN, {**SHARE, "selector": {**sel, "digits": 4}})
    hit(
        "selector の digits は 0〜3 の整数",
        NUM,
        DEN,
        {**SHARE, "selector": {**sel, "digits": True}},
    )
    hit("分子と分母が同じ系列（num）", NUM, {**SHARE, "selector": {**sel, "denominator": "num"}})
    hit("分子と分母の period_kind が違う", NUM, {**DEN, "period_kind": "年度"}, SHARE)
    hit("period_kind は分子と同じにする", NUM, DEN, {**SHARE, "period_kind": "年度"})
    hit("分子と分母の単位が違う", NUM, {**DEN, "unit": "人"}, SHARE)
    other = {**DEN, "selector": {"statsDataId": "0000000001", "cdCat04": "03"}}
    hit(
        "分子と分母は同じ表から（statsDataId が違う",
        NUM,
        other,
        SHARE,
        metas={**METAS, "den": {**METAS["den"], "stats_data_id": "0000000001"}},
    )
    hit(
        "分子と分母は同じ表から（source_kind が違う",
        NUM,
        {**DEN, "source_kind": "estat_file", "selector": {"parts": []}},
        SHARE,
    )
    hit("survey は分子と同じにする", NUM, DEN, {**SHARE, "survey": "別の調査"})
    hit("publisher は分子と同じにする", NUM, DEN, {**SHARE, "publisher": "厚生労働省"})
    hit(
        "selector の numerator・denominator は台帳の series_id",
        NUM,
        DEN,
        {**SHARE, "selector": {"digits": 1}},
    )


NET19 = {"year": "2019", "note": "一部の地域ではネットでも答えられる", "from": True}
NET20 = {"year": "2020", "note": "全国でネットでも答えられる", "from": True}
HYOGO = {"year": "2018", "note": "兵庫県を除く"}


def test_a_share_carries_the_notes_of_its_inputs(tmp_path):  # 最後の見直し（progress 238）
    def problems(*rows):
        return series_problems(
            [series_row(**r) for r in rows],
            [],
            themes=set(THEMES),
            legacy_ids=set(),
            blocked={},
            metas=METAS,
        )

    p = "stat_series.csv 4行目："  # SHARE の行
    # 分子と分母の注（同じ year・note・from）を全部含めば、割合だけの注を足してよい
    num, den = {**NUM, "year_notes": [NET19, NET20]}, {**DEN, "year_notes": [NET19]}
    assert problems(num, den, {**SHARE, "year_notes": [NET19, NET20]}) == []
    assert problems(num, den, {**SHARE, "year_notes": [NET19, NET20, HYOGO]}) == []
    got = problems({**NUM, "year_notes": [NET20]}, {**DEN, "year_notes": [HYOGO, NET19]}, SHARE)
    assert [m for m in got if m.startswith(p)] == [
        f"{p}year_notes に分子・分母の num の 2020 年の注が無い",
        f"{p}year_notes に分子・分母の den の 2018 年の注が無い",
        f"{p}year_notes に分子・分母の den の 2019 年の注が無い",
    ]
    # 同じ年でも、note か from が違えば無いのと同じ
    for other in (
        {**NET19, "note": "ネットでも答えられる"},
        {"year": "2019", "note": NET19["note"]},
    ):
        got = problems(num, den, {**SHARE, "year_notes": [other, NET20]})
        assert [m for m in got if m.startswith(p)] == [
            f"{p}year_notes に分子・分母の num の 2019 年の注が無い",
            f"{p}year_notes に分子・分母の den の 2019 年の注が無い",
        ], other
    # 分子か分母の行に appId があれば、それだけを言う（裁き R10-1。注は比べない）
    url = "https://api.e-stat.go.jp/x?appId=SECRETSECRET&statsDataId=1"
    leaked = {**den, "selector": {"statsDataId": url, "cdCat04": "03"}}
    got = problems(num, leaked, SHARE)
    assert [m for m in got if m.startswith(p)] == [
        f"{p}分子・分母の den の欄に appId が入っている（その行を直すまで割合を確かめない）"
    ]
    # 実の台帳はこの決まりでも読める（lfs_long_hours_share は分母の 2019・2020 年の注を持つ）
    load_series(connect(tmp_path / "ssd"), DEFAULT_CONFIG_DIR, meta_dir_for(DEFAULT_CONFIG_DIR))


def test_a_share_never_prints_an_input_rows_app_id(fenv):  # 裁き R10-1
    # 分母の statsDataId に API の URL（appId の入った）を貼った台帳：その行の値は出さない
    url = "https://api.e-stat.go.jp/x?appId=SECRETSECRET&statsDataId=1"
    leaked = {**DEN, "selector": {"statsDataId": url, "cdCat04": "03"}}
    got = series_problems(
        [series_row(**r) for r in (NUM, leaked, SHARE)],
        [],
        themes=set(THEMES),
        legacy_ids=set(),
        blocked={},
        metas=METAS,
    )
    assert not any("SECRET" in m for m in got), got
    want = (
        "stat_series.csv 4行目：分子・分母の den の欄に appId が入っている"
        "（その行を直すまで割合を確かめない）"
    )
    assert [m for m in got if m.startswith("stat_series.csv 4行目")] == [want]  # ほかは比べない
    # db init の出力にも、割合のカードにも出ない
    den_sel = json.dumps({**F_SEL, "cdCat01": "1", "statsDataId": url})
    rows = [F_SERIES[0], {**F_SERIES[1], "selector": den_sel}, F_SERIES[2]]
    _write(fenv.config / SERIES_FILE, SERIES_COLUMNS, rows)
    init = runner.invoke(app, ["db", "init", "--settings", fenv.settings])
    assert init.exit_code != 0 and "SECRET" not in init.output
    assert "4行目：分子・分母の f_den の欄に appId が入っている" in init.output
    # 割合のカード：分母の行の言葉に appId があっても、その行の言葉は出さない
    rows = [F_SERIES[0], {**F_SERIES[1], "label": f"仕事をした雇用者の数 {url}"}, F_SERIES[2]]
    _write(fenv.config / SERIES_FILE, SERIES_COLUMNS, rows)
    share_sel = json.loads(F_SERIES[2]["selector"])
    share_draft = {**F_SERIES[2], "themes": ["仕事"], "selector": share_sel}
    (it,) = page_items(with_series_data({**_drafts(), "series": [share_draft]}, fenv.config))
    assert "SECRET" not in json.dumps(it, ensure_ascii=False)
    assert it["inputs"][1] == {"role": "分母", "id": "f_den", "label": "", "unit": ""}


def test_a_share_key_lists_all_three_series(kdb):
    d, _ = resolve_key(kdb.conn, "share@2018~2025")  # 分子はオーナーの行
    assert (
        d["series_ids"] == ["share", "num", "den"]
        and d["unchecked"] == ["share", "den"]
        and d["uses_api"]
    )
    assert say(kdb.conn, "share@2018~2025") == (
        "仕事をした雇用者のうち、週60時間以上働いた人の割合は、2018年の6.9%から、"
        "2025年には4.2%に下がった（労働力調査）"
    )
    # 分子も分母もオーナーが確かめた行なら、割合の行だけ。ファイルの系列だけなら API を使わない
    s = share(checked_by=HUMAN_CHECKER)
    points = parse_points(
        [
            _point_dict(p)
            for p in derive_points(
                s, pts("num", NUM_VALUES), pts("den", DEN_VALUES), fetched_at="t"
            )
        ]
    )
    key = parse_key("share@2025")
    flags = {"owner_ok": True, "trend_ok": False, "stale": False}
    both = {"num": (True, "estat_file"), "den": (True, "estat_file")}
    d, _ = series_entry(key, s, points, **flags, inputs=both)
    assert d["unchecked"] == [] and not d["uses_api"] and d["checked_by"] == HUMAN_CHECKER
    d, _ = series_entry(key, s, points, **flags, inputs={**both, "den": (False, "estat_api")})
    assert d["unchecked"] == ["den"] and d["uses_api"] and d["checked_by"] != HUMAN_CHECKER
    # ほかの系列の答えは今のまま（入力の行は無い）
    d, _ = resolve_key(kdb.conn, "num@2018~2025")
    assert d["series_ids"] == ["num"] and d["unchecked"] == [] and d["uses_api"]


def test_a_hold_on_an_input_stops_the_share(kdb):  # 裁き R10-2
    rewrite(kdb, held="den")
    assert resolve_key(kdb.conn, "share@2018~2025") == (
        None,
        "分子・分母の den が保留になった（台本では使わない）",
    )
    rewrite(kdb, extra_series=[DEN], held="num")  # den の保留を外し、num を保留に
    assert resolve_key(kdb.conn, "share@2025") == (
        None,
        "分子・分母の num が保留になった（台本では使わない）",
    )
    rewrite(kdb, extra_series=[NUM], held="share")  # 割合そのものの保留は今までの文
    assert resolve_key(kdb.conn, "share@2025") == (None, "保留になった（台本では使わない）")


def test_owner_rows_keep_their_sha_with_derived_rules():  # 凍らせた写しを新しいコードで読む
    assert owner_shas(OWNER_ROWS) == OWNER_SHAS


def _episode(kdb, key: str) -> SimpleNamespace:
    d, why = resolve_key(kdb.conn, key)
    assert d is not None, why
    seg = {"seg_id": "ch1-s1", "kind": "narration", "text": f"{{{{stat:{key}}}}}"}
    script = {"chapters": [{"chapter_id": "ch1", "segments": [seg]}]}
    data = SimpleNamespace(stats={key: d}, findings={})
    return SimpleNamespace(script=script, data=data, resolver=SimpleNamespace(numbers={}))


def test_input_cards_keep_their_one_sentence(kdb, sconf):
    # 台帳に share・num（オーナー）・den。ep は段落 {{stat:share@2018~2025}} の回
    ep = _episode(kdb, "share@2018~2025")
    assert unchecked_parts(ep)["series"] == ["share", "den"]
    assert unchecked_parts(ep)["keys"] == {"share": ["share@2018~2025"]}
    todo = {"episode_id": "E1", "series": ["share", "den"], "keys": {"share": ["share@2018~2025"]}}
    items = {it["id"]: it for it in page_items(todo_drafts(_drafts(), todo, sconf))}
    assert items["share"]["lines"] == [say(kdb.conn, "share@2018~2025")]
    # den_line：今の series_line の1文
    den_line = "仕事をした雇用者の数（年平均）は5954万人（労働力調査、2025年）"
    assert items["den"]["lines"] == [] and items["den"]["line"] == den_line


def test_card_shows_numerator_denominator_and_share(kdb, sconf):
    todo = {"episode_id": "E1", "series": ["share"], "keys": {"share": ["share@2018~2025"]}}
    out = todo_drafts(_drafts(), todo, sconf)
    (it,) = page_items(out)
    assert it["inputs"] == [
        {"role": "分子", "id": "num", "label": NUM["label"], "unit": "万人"},
        {"role": "分母", "id": "den", "label": DEN["label"], "unit": "万人"},
    ]
    rows = [(p["label"], p["num"], p["den"], p["value"]) for p in it["points"] if not p["gap"]]
    assert rows == [
        ("2018年", {"value": "398", "mark": ""}, {"value": "5758", "mark": ""}, "6.9"),
        ("2025年", {"value": "253", "mark": ""}, {"value": "5954", "mark": ""}, "4.2"),
    ]
    assert all(p["num"] is None and p["den"] is None for p in it["points"] if p["gap"])
    # 元の資料の言葉に、分子と分母と割合の出し方
    source = dict(it["source"])
    assert source["分子"] == f"{NUM['label']}（num）" and source["分母"] == f"{DEN['label']}（den）"
    assert "小数1桁" in source["割合の出し方"]
    # ほかの系列のカードには入力が無い（今のまま）
    plain = {x["id"]: x for x in page_items(todo_drafts(_drafts(), {"series": ["num"]}, sconf))}
    assert plain["num"]["inputs"] == [] and "num" not in plain["num"]["points"][0]
    # ページの表は、入力があれば「分子・分母・割合」の列
    body = build_page(out).split("function pointTable")[1].split("\nfunction ")[0]
    assert "分子" in body and "分母" in body and "割合" in body


def test_a_share_brings_the_processed_line_without_a_chart():
    # 答え：share@2025（point・source_kind derived・労働力調査・総務省）を語りの段落の
    # {{stat:share@2025}} だけで使う（chart の段落は無い）
    s = share()
    made = derive_points(s, pts("num", NUM_VALUES), pts("den", DEN_VALUES), fetched_at="t")
    inputs = {"num": (True, "estat_api"), "den": (False, "estat_api")}

    def answer(key: str) -> dict:
        d, why = series_entry(
            parse_key(key), s, made, owner_ok=False, trend_ok=False, stale=False, inputs=inputs
        )
        assert d is not None, why
        return d

    d = answer("share@2025")
    assert (d["kind"], d["source_kind"], d["survey"], d["publisher"]) == (
        "point", "derived", "労働力調査", "総務省",
    )  # fmt: skip

    def script(*segments):
        chapter = {
            "chapter_id": "ch1",
            "role": "stats_now",
            "title": "いま",
            "segments": list(segments),
        }
        return {"episode_id": "E1", "format": "S", "title": "仕事の時間", "chapters": [chapter]}

    narr = {
        "seg_id": "ch1-s1",
        "kind": "narration",
        "text": "{{stat:share@2025}}。",
        "visual": {"type": "photo"},
    }
    resolver = Resolver({}, {"share@2025": d}, {"W0001": "仕事の時間が長い"})
    kit = kit_input(script(narr), resolver, fact_sources={}, credits=[], hashtags=[])
    made_line = "「労働力調査」（総務省）を加工して作成"
    assert kit.data_sources.count(made_line) == 1
    assert kit.data_sources == [f"「労働力調査」（総務省）2025年　{URL}", made_line]
    # グラフにも使っても 1 回だけ
    chart = {
        "seg_id": "ch1-s2",
        "kind": "stat",
        "text": "{{stat:share@2018~2025}}",
        "visual": {"type": "chart", "ref": "share@2018~2025"},
    }
    stats = {"share@2025": d, "share@2018~2025": answer("share@2018~2025")}
    kit = kit_input(
        script(narr, chart), Resolver({}, stats, {}), fact_sources={}, credits=[], hashtags=[]
    )
    assert kit.data_sources.count(made_line) == 1


S_SHARE = {  # tests/s_fixture.py の s_long（分子）÷ s_deno（分母）
    "series_id": "s_share",
    "themes": "仕事の量",
    "label": "働く人のうち、週60時間以上働いた人の割合",
    "unit": "%",
    "survey": "労働力調査",
    "publisher": "総務省統計局",
    "source_kind": "derived",
    "selector": {"numerator": "s_long", "denominator": "s_deno", "digits": 1},
}
S_SHARE_POINTS = [("s_share", "2018", "6.9"), ("s_share", "2025", "4.2")]
NOW = datetime(2026, 11, 1, tzinfo=UTC)


def test_storyline_never_picks_a_tens_unit_alone(tmp_path):  # 2026-12-04 Claude の判断
    # 「十人」「百人」「千人」の数は、そのまま読むと「◯十人」になって不自然なので単独では選ばない
    # （割合の分子・分母としては使える）。同じ行で単位が「人」なら選ばれる
    only = {"s_long", "s_deno", "s_leave", "s_over", "s_stress"}
    args = {"encoder": HashEncoder(), "query_prefix": "query: ", "recent": set(), "blocked": {}}
    args |= {"skip_series": set(), "now": NOW}
    row = {
        "series_id": "a_tens",
        "themes": "仕事の量",
        "label": "週60時間以上働いて仕事が終わらない人の数",
        "survey": "架空の調査T",
        "publisher": "架空の役所",
        "checked_by": HUMAN_CHECKER,
    }
    pts = [("a_tens", "2018", "1234"), ("a_tens", "2025", "1100")]

    def picked(name, unit):
        conn = connect(tmp_path / name / "ssd")
        load_s(
            conn, tmp_path / name, only=only, extra_series=[{**row, "unit": unit}], extra_points=pts
        )
        line = choose(conn, "週60時間以上働いて仕事が終わらない", ["仕事の量"], **args)
        return {parse_key(k).ident for k in line.stats}

    assert "a_tens" in picked("people", "人")
    for i, unit in enumerate(("十人", "百人", "千人")):
        assert "a_tens" not in picked(f"tens{i}", unit)


def test_storyline_never_picks_an_index_as_a_now_value(tmp_path):  # 2026-12-14 Claude の判断
    # 基準年つきの指数は、値そのものが基準年との比べ。基準年が区切りの手前にあると、「今の値」と
    # して読むだけで区切りをまたぐ比べになる。今の値には選ばず、同じ区切りの中の組には使える
    only = {"s_long", "s_deno", "s_leave", "s_over", "s_stress"}
    args = {"encoder": HashEncoder(), "query_prefix": "query: ", "recent": set(), "blocked": {}}
    args |= {"skip_series": set(), "now": NOW}
    row = {
        "series_id": "a_index",
        "themes": "仕事の量",
        "label": "週60時間以上働いて仕事が終わらない人の残業時間",
        "survey": "架空の調査I",
        "publisher": "架空の役所",
        "checked_by": HUMAN_CHECKER,
    }

    def picked(name, unit, years):
        conn = connect(tmp_path / name / "ssd")
        pts = [("a_index", y, "110.5") for y in years]
        load_s(
            conn, tmp_path / name, only=only, extra_series=[{**row, "unit": unit}], extra_points=pts
        )
        line = choose(conn, "週60時間以上働いて仕事が終わらない", ["仕事の量"], **args)
        return {k for k in line.stats if parse_key(k).ident == "a_index"}

    assert "a_index@2025" in picked("hours", "時間", ("2024", "2025"))
    assert not picked("idx", "指数（2020年平均＝100）", ("2024", "2025"))
    assert picked("pair", "指数（2020年平均＝100）", ("2018", "2025")) == {"a_index@2018~2025"}


def test_storyline_never_picks_a_denominator_alone(tmp_path):
    def picked(conn) -> set[str]:
        line = choose(
            conn,
            "仕事の量が多すぎて業務が終わらない",
            ["仕事の量", "時間・忙しさ"],
            encoder=HashEncoder(),
            query_prefix="query: ",
            recent=set(),
            blocked={},
            skip_series=set(),  # skip_series に無くても
            now=NOW,
        )
        return {parse_key(k).ident for k in line.stats}

    only = {"s_long", "s_deno", "s_leave", "s_over", "s_stress"}
    plain = connect(tmp_path / "a" / "ssd")
    load_s(plain, tmp_path / "a", only=only)
    assert "s_deno" in picked(plain)  # 割合の行が無ければ、分母も 1 つの系列として選ばれる
    conn = connect(tmp_path / "b" / "ssd")
    load_s(conn, tmp_path / "b", only=only, extra_series=[S_SHARE], extra_points=S_SHARE_POINTS)
    got = picked(conn)
    assert "s_deno" not in got and "s_long" in got


def test_storyline_skips_a_share_whose_input_is_held(tmp_path):  # 裁き R10-2
    only = {"s_long", "s_deno", "s_leave", "s_over", "s_stress"}
    deno = next(r for r in S_SERIES if r["series_id"] == "s_deno")
    args = {"encoder": HashEncoder(), "query_prefix": "query: ", "recent": set(), "blocked": {}}
    args |= {"skip_series": set(), "now": NOW}
    worry, themes = "仕事の量が多すぎて業務が終わらない", ["仕事の量", "時間・忙しさ"]
    plain = connect(tmp_path / "a" / "ssd")
    load_s(plain, tmp_path / "a", only=only, extra_series=[S_SHARE], extra_points=S_SHARE_POINTS)
    line = choose(plain, worry, themes, **args)
    assert "s_share" in {parse_key(k).ident for k in line.stats}  # 保留が無ければ選ばれる
    held = connect(tmp_path / "b" / "ssd")
    extra = [S_SHARE, {**deno, "status": "保留"}]
    load_s(held, tmp_path / "b", only=only, extra_series=extra, extra_points=S_SHARE_POINTS)
    line = choose(held, worry, themes, **args)
    assert "s_share" not in {parse_key(k).ident for k in line.stats}


def test_storyline_counts_the_inputs_of_a_share_for_the_owner_check(tmp_path):  # 最後の見直し M4
    # 割合の行はオーナーの印でも、分母 s_deno が AI の行なら、答えの unchecked が空でない：
    # オーナーが確かめたとして並べず、理由にも書かない。a_rival は同じ label（近さが同じ）の AI の
    # 行で、ID が先。分子 s_long（オーナーの行）は skip_series で単独では選ばない
    deno = next(r for r in S_SERIES if r["series_id"] == "s_deno")
    share = {**S_SHARE, "checked_by": HUMAN_CHECKER}
    rival = {
        "series_id": "a_rival",
        "themes": "仕事の量",
        "label": S_SHARE["label"],
        "unit": "%",
        "survey": "架空の調査R",
        "publisher": "架空の役所",
    }
    points = [*S_SHARE_POINTS, ("a_rival", "2018", "7.0"), ("a_rival", "2025", "5.0")]
    args = {"encoder": HashEncoder(), "query_prefix": "query: ", "recent": set(), "blocked": {}}
    args |= {"skip_series": {"s_long"}, "now": NOW}

    def chosen(name, extra):
        conn = connect(tmp_path / name / "ssd")
        load_s(
            conn,
            tmp_path / name,
            only={"s_long", "s_deno"},
            extra_series=[share, rival, *extra],
            extra_points=points,
        )
        row = conn.execute("SELECT owner_ok FROM stat_series WHERE series_id = 's_share'")
        assert row.fetchone()[0] == 1  # 割合の行そのものはオーナーが確かめた
        line = choose(
            conn, "仕事の量が多すぎて業務が終わらない", ["仕事の量", "時間・忙しさ"], **args
        )
        return line, {i.key: i for i in line.items}

    line, items = chosen("ai", [])
    d, _ = resolve_key(connect(tmp_path / "ai" / "ssd"), "s_share@2025")
    assert d["unchecked"] == ["s_deno"]
    assert line.past_keys() == ["a_rival@2018~2025", "s_share@2018~2025"]
    assert items["s_share@2018~2025"].reason == "テーマ「仕事の量」・AI が確かめた"
    # 分母もオーナーの行なら、割合はオーナーが確かめた（先に並ぶ）
    line, items = chosen("owner", [{**deno, "checked_by": HUMAN_CHECKER}])
    assert line.past_keys() == ["s_share@2018~2025", "a_rival@2018~2025"]
    assert items["s_share@2018~2025"].reason == "テーマ「仕事の量」・確かめてある"


def test_storyline_compares_the_share_before_its_numerator(tmp_path):  # 2026-12-04 オーナー
    # 同じ表の割合と分子（人数）は同じ調査なので、組は 1 つだけ。割合をオーナーが確かめたら
    # （割合・分子・分母とも）、近さに関わらず割合で比べる。AI の割合なら、今までどおり
    # オーナーの行の分子で比べる。分子は組でなくなっても、今の値には選ばれうる
    deno = next(r for r in S_SERIES if r["series_id"] == "s_deno")
    only = {"s_long", "s_deno", "s_leave", "s_over", "s_stress"}
    args = {"encoder": HashEncoder(), "query_prefix": "query: ", "recent": set(), "blocked": {}}
    args |= {"skip_series": set(), "now": NOW}
    # 割合の label を悩みの文から遠くし、近さでは分子が先になるようにする
    far = {**S_SHARE, "label": "雇われて働く人に占める長い時間の人の割合"}

    def past(name, extra):
        conn = connect(tmp_path / name / "ssd")
        load_s(conn, tmp_path / name, only=only, extra_series=extra, extra_points=S_SHARE_POINTS)
        line = choose(conn, "週60時間以上働いて仕事が終わらない", ["仕事の量"], **args)
        return [parse_key(k).ident for k in line.past_keys()]

    assert "s_long" in past("ai", [far])  # AI の割合：オーナーの行の人数で比べる
    owner = [{**far, "checked_by": HUMAN_CHECKER}, {**deno, "checked_by": HUMAN_CHECKER}]
    got = past("owner", owner)
    assert "s_share" in got and "s_long" not in got


# --- stats fetch（偽の e-Stat。tests/test_stats_cli.py と同じ作り） -------------------------------

runner = CliRunner()
SECRET = "0123456789abcdef0123456789abcdef01234567"  # 試しの ID（本物ではない）
F_SID = "0003090287"
F_SEL = {"statsDataId": F_SID, "cdTab": "01", "cdArea": "00000"}
F_TITLE = "就業時間別の雇用者数"
F_CLASSES = [
    cls("tab", "表章項目", [item("01", "実数", "万人")]),
    cls("cat01", "就業時間", [item("1", "総数"), item("2", "60時間以上")]),
    cls("area", "地域", [item("00000", "全国")]),
    cls("time", "時間軸(年次)", [item(f"{y}000000", f"{y}年") for y in range(2019, 2024)]),
]
F_VALUES = {  # cdCat01 → 年 → 数
    "2": {2019: "398", 2021: "300", 2022: "253"},
    "1": {2019: "5758", 2021: "5900", 2022: "5954"},
}


def _frow(**cells) -> dict[str, str]:
    row = dict.fromkeys(SERIES_COLUMNS, "")
    row.update(themes="仕事", unit="万人", survey="労働力調査", publisher="総務省")
    row.update(source_kind="estat_api", period_kind="年", table_title=F_TITLE)
    row.update(url=f"https://www.e-stat.go.jp/dbview?sid={F_SID}", **cells)
    return {
        k: json.dumps(x, ensure_ascii=False) if isinstance(x, dict) else x for k, x in row.items()
    }


F_SERIES = [
    _frow(series_id="f_num", label="週60時間以上の雇用者の数", selector={**F_SEL, "cdCat01": "2"}),
    _frow(series_id="f_den", label="仕事をした雇用者の数", selector={**F_SEL, "cdCat01": "1"}),
    _frow(
        series_id="f_share",
        label="雇用者のうち週60時間以上の人の割合",
        unit="%",
        source_kind="derived",
        selector={"numerator": "f_num", "denominator": "f_den", "digits": 1},
    ),
]
F_SHARES = ["6.9", "5.1", "4.2"]  # 398÷5758・300÷5900・253÷5954（%。小数1桁）


def _write(path, cols, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def fenv(tmp_path, monkeypatch):
    """偽の e-Stat（cdCat01 ごとに別の数）と、f_num・f_den・f_share の台帳。"""
    root = tmp_path / "repo"
    cfg = root / "config"
    cfg.mkdir(parents=True)
    (root / "docs" / "estat").mkdir(parents=True)
    (cfg / "sources.yaml").write_text("{}\n", encoding="utf-8")
    (cfg / "themes.yaml").write_text("themes:\n  - 仕事\n", encoding="utf-8")
    (cfg / "blocked_keywords.yaml").write_text("categories: {}\n", encoding="utf-8")
    _write(cfg / "stats.csv", ["stat_id", "theme", "label", "value", "url"], [])
    _write(cfg / SERIES_FILE, SERIES_COLUMNS, F_SERIES)
    _write(cfg / POINTS_FILE, POINTS_COLUMNS, [])
    settings = cfg / "settings.toml"
    settings.write_text(
        f'[paths]\nhdd_root = "{tmp_path / "nohdd" / "koten"}"\n'
        f'ssd_root = "{tmp_path / "ssd"}"\n\n[rate_limit]\nper_host_per_sec = 1000\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KOTEN_CONTACT", "test@koten.invalid")
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    monkeypatch.setattr("koten.config.REPO_ROOT", root)
    seen: list[httpx.Request] = []
    fail: set[str] = set()  # この cdCat01 の数の問いは 403

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        q = req.url.params
        table = table_inf(
            STAT_NAME={"@code": "00200531", "$": "労働力調査"},
            GOV_ORG={"@code": "00200", "$": "総務省"},
            TITLE={"@no": "2-8-1", "$": F_TITLE},
        )
        if req.url.path.endswith("getMetaInfo"):
            return httpx.Response(200, json=meta_json(F_CLASSES, table=table))
        code = q.get("cdCat01", "")
        if code in fail:
            return httpx.Response(403, text="forbidden")
        vals = [v(y, x, **{"@cat01": code, "@unit": "万人"}) for y, x in F_VALUES[code].items()]
        body = data_json(vals, classes=F_CLASSES)
        body["GET_STATS_DATA"]["STATISTICAL_DATA"]["TABLE_INF"] = table
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    real = cli._make_fetcher
    monkeypatch.setattr(
        cli, "_make_fetcher", lambda s, raw_dir, client_=None, **kw: real(s, raw_dir, client=client)
    )
    return SimpleNamespace(config=cfg, settings=str(settings), seen=seen, fail=fail)


def _stats(env, *args):
    return runner.invoke(app, ["stats", *args, "--settings", env.settings])


def _rows(env, sid):
    return [r for r in read_point_rows(env.config) if r["series_id"] == sid]


def test_fetch_writes_the_share_after_its_inputs(fenv):
    r = _stats(fenv, "fetch", "--check")  # 確かめるだけ：何も書かない
    assert r.exit_code == 0, r.output
    assert "f_share：3 点" in r.output and read_point_rows(fenv.config) == []
    r = _stats(fenv, "fetch")
    assert r.exit_code == 0, r.output
    assert SECRET not in r.output
    # 分子と分母を取ったあとに割合（ほかと同じに報告する）
    assert r.output.index("f_num：") < r.output.index("f_share：")
    assert r.output.index("f_den：") < r.output.index("f_share：")
    got = _rows(fenv, "f_share")
    assert [x["period"] for x in got] == ["2019", "2021", "2022"]
    assert [x["value"] for x in got] == F_SHARES
    assert {(x["src_unit"], x["src_label"], x["part"]) for x in got} == {("%", "f_num ÷ f_den", "")}
    # 割合の系列は e-Stat に聞かない（分子と分母の数だけ。表の情報も無い）
    asked = {x.url.params.get("cdCat01") for x in fenv.seen if "getStatsData" in x.url.path}
    assert asked == {"1", "2"} and all(x.url.params["statsDataId"] == F_SID for x in fenv.seen)
    assert not (fenv.config.parent / "docs" / "estat" / "f_share.json").exists()
    init = runner.invoke(app, ["db", "init", "--settings", fenv.settings])
    assert init.exit_code == 0, init.output
    # この回で取らなかった分子・分母は台帳の点：e-Stat の ID が無くても割合だけ作り直せる
    n = len(fenv.seen)
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("KOTEN_ESTAT_APPID")
        r = _stats(fenv, "fetch", "--series", "f_share")
    assert r.exit_code == 0, r.output
    assert len(fenv.seen) == n and [x["value"] for x in _rows(fenv, "f_share")] == F_SHARES


def test_fetch_never_divides_new_numbers_by_old_ones(fenv):
    # 分母を取れなかった回は割合を作らない（新しい分子と台帳の古い分母を割らない）
    fenv.fail.add("1")
    r = _stats(fenv, "fetch")
    assert r.exit_code == 1 and SECRET not in r.output
    assert (
        "f_share：分子・分母の f_den を取れなかったので、割合を作らない（前の点を残す）" in r.output
    )
    assert _rows(fenv, "f_share") == [] and len(_rows(fenv, "f_num")) == 3
    # 分母だけを頼んだ回は割合を触らず、作り直す命令を黄色で出す
    fenv.fail.clear()
    r = _stats(fenv, "fetch", "--series", "f_den")
    assert r.exit_code == 0, r.output
    assert (
        "f_share：割合の系列は作り直していない（uv run koten stats fetch --series f_share）"
        in r.output
    )
    assert _rows(fenv, "f_share") == []
    r = _stats(fenv, "fetch", "--series", "f_share")
    assert r.exit_code == 0 and [x["value"] for x in _rows(fenv, "f_share")] == F_SHARES


def test_fetch_never_remakes_a_share_whose_input_is_held(fenv):  # 裁き R10-2
    assert _stats(fenv, "fetch").exit_code == 0
    before = _rows(fenv, "f_share")
    assert [x["value"] for x in before] == F_SHARES
    assert _stats(fenv, "hold", "--series", "f_den", "--note", "試し").exit_code == 0
    note = "f_share：分子・分母の f_den が保留なので、割合を作り直さない"
    r = _stats(fenv, "fetch")
    assert r.exit_code == 0, r.output
    assert note in r.output and _rows(fenv, "f_share") == before
    # 台帳の分子の数を変えても、割合は作り直さない（保留の分母と割らない）
    pts = read_point_rows(fenv.config)
    for x in pts:
        if (x["series_id"], x["period"]) == ("f_num", "2019"):
            x["value"] = "500"
    _write(fenv.config / POINTS_FILE, POINTS_COLUMNS, pts)
    r = _stats(fenv, "fetch", "--series", "f_share", "--series", "f_den")
    assert r.exit_code == 0, r.output
    assert note in r.output and _rows(fenv, "f_share") == before
    assert "割合の系列は作り直していない" not in r.output
