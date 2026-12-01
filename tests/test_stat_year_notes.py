"""年ごとの注（段2・設計 §6.11・§5.12。R2-40）：その年にだけ当てはまる注（year_notes）を、比べる
文と今の値の文の終わりの括弧に添える。「from」の注は、その年から後もずっと当てはまる注。

記号の答え（year_notes）・文（format_stat・format_compare）・古い DB の列・オーナーの 2 行の指紋
（凍らせた写し）・統計の流れ（注の無い組を先に）・確かめのカード（年ごとの表に注）・取り込み（AI の
行と growth は下書きの注、オーナーの行は押したときだけ）。系列と数は試しのもの（実の台帳の数では
ない）。台帳の決まりと check_sha は tests/test_stat_series.py（区切りの say と同じ所）。
"""

from __future__ import annotations

import csv
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from koten.db import AI_CHECKER, HUMAN_CHECKER, SCHEMA, connect, db_path, load_series
from koten.embed.encoder import HashEncoder
from koten.plan.storyline import choose
from koten.sources.check import build_page, merge_checks, page_items, with_series_data
from koten.stats.keys import resolve_key
from koten.stats.series import (
    SERIES_FILE,
    YearNote,
    check_sha,
    meta_dir_for,
    parse_points,
    parse_series,
    read_point_rows,
    read_series_rows,
)
from tests.owner_rows import OWNER_ROWS, OWNER_SHAS, owner_shas
from tests.s_fixture import load_s
from tests.stat_keys_fixture import (
    FILE_SELECTOR,
    SERIES,
    build_kdb,
    point_row,
    rewrite,
    say,
    series_row,
)

KOKUMIN = {
    "series_id": "kokumin",
    "label": "生活が苦しいと感じる世帯の割合",
    "unit": "%",
    "survey": "国民生活基礎調査",
    "publisher": "厚生労働省",
    "year_notes": [{"year": "1995", "note": "兵庫県を除く"}],
}
KOSAI = {
    "series_id": "kosai",
    "themes": "時間・忙しさ",
    "label": "交際・付き合いの時間の平均",
    "unit": "分",
    "survey": "社会生活基本調査",
    "publisher": "総務省統計局",
    "year_notes": [{"year": "2021", "note": "友達とのメール・SNSでのやり取りも入る", "from": True}],
}
POINTS = [
    ("kokumin", "1995", "52.6"),
    ("kokumin", "2025", "55.4"),
    ("kosai", "2016", "30"),
    ("kosai", "2021", "25"),
    ("kosai", "2025", "22"),
]
FROM_NOTE = "2021年から、友達とのメール・SNSでのやり取りも入る"


@pytest.fixture
def kdb(settings_file, tmp_path):
    """tests/stat_keys_fixture の kdb に、kokumin（1995 年に注）と kosai（2021 年から の注）。"""
    kdb = build_kdb(settings_file, tmp_path)
    rewrite(kdb, extra_series=[KOKUMIN, KOSAI], extra_points=POINTS)
    return kdb


def answer(kdb, key: str) -> dict:
    d, why = resolve_key(kdb.conn, key)
    assert d is not None, why
    return d


def test_year_notes_go_inside_the_closing_parentheses(kdb):
    assert say(kdb.conn, "kokumin@1995~2025").endswith(
        "1995年の52.6%から、2025年には55.4%に上がった（国民生活基礎調査。1995年は兵庫県を除く）"
    )
    assert say(kdb.conn, "kokumin@1995").endswith(
        "は52.6%（国民生活基礎調査、1995年。1995年は兵庫県を除く）"
    )
    # 注の無い年は今のまま。答えの year_notes は、使う年に注があるときだけ
    assert say(kdb.conn, "kokumin@2025").endswith("は55.4%（国民生活基礎調査、2025年）")
    assert answer(kdb, "kokumin@1995~2025")["year_notes"] == ["1995年は兵庫県を除く"]
    assert answer(kdb, "kokumin@1995")["year_notes"] == ["1995年は兵庫県を除く"]
    assert "year_notes" not in answer(kdb, "kokumin@2025")


def test_a_one_year_note_is_only_for_that_year(kdb):
    # from の無い注は、比べる 2 つの年のどちらかのときだけ（あいだの年の注は添えない）
    notes = [*KOKUMIN["year_notes"], {"year": "2011", "note": "岩手県・宮城県・福島県を除く"}]
    rewrite(
        kdb,
        extra_series=[{**KOKUMIN, "year_notes": notes}],
        extra_points=[("kokumin", "2011", "61.5")],
    )
    assert say(kdb.conn, "kokumin@1995~2025").endswith("（国民生活基礎調査。1995年は兵庫県を除く）")
    assert say(kdb.conn, "kokumin@1995~2011").endswith(
        "（国民生活基礎調査。1995年は兵庫県を除く。2011年は岩手県・宮城県・福島県を除く）"
    )
    assert say(kdb.conn, "kokumin@2011~2025").endswith(
        "（国民生活基礎調査。2011年は岩手県・宮城県・福島県を除く）"
    )


def test_year_notes_come_after_the_index_base_and_the_survey(kdb):
    # 指数の基準があれば 基準・調査名・注 の順（R2-14）。年度の系列は「…年度は」
    idx = next(r for r in SERIES if r["series_id"] == "idx")
    fy = next(r for r in SERIES if r["series_id"] == "hours_fy")
    rewrite(
        kdb,
        extra_series=[
            {**idx, "year_notes": [{"year": "2018", "note": "調べる事業所の一部を入れ替えた"}]},
            {**fy, "year_notes": [{"year": "1986", "note": "沖縄県を除く"}]},
        ],
    )
    assert say(kdb.conn, "idx@2018~2025") == (
        "所定外労働時間の指数は、2018年の96.6から、2025年には106.8に増えた"
        "（2020年平均＝100。毎月勤労統計調査。2018年は調べる事業所の一部を入れ替えた）"
    )
    assert say(kdb.conn, "idx@2018") == (
        "所定外労働時間の指数は96.6"
        "（2020年平均＝100。毎月勤労統計調査、2018年。2018年は調べる事業所の一部を入れ替えた）"
    )
    assert say(kdb.conn, "hours_fy@1986").endswith(
        "（社会・人口統計体系、1986年度。1986年度は沖縄県を除く）"
    )


def test_from_notes_follow_the_years(kdb):  # R2-40
    assert say(kdb.conn, "kosai@2016~2021").endswith(f"（社会生活基本調査。{FROM_NOTE}）")
    assert say(kdb.conn, "kosai@2021").endswith(f"（社会生活基本調査、2021年。{FROM_NOTE}）")
    # どちらの年もその年から後なら足さない（今の値の文は、その年の点を読むときだけ）
    assert say(kdb.conn, "kosai@2021~2025").endswith("（社会生活基本調査）")
    assert say(kdb.conn, "kosai@2025").endswith("（社会生活基本調査、2025年）")
    # 年1 < その年 ≤ 年2 なら、間をまたいで比べる文にも足す（新しい年の点が足されても落ちない）
    assert say(kdb.conn, "kosai@2016~2025").endswith(f"（社会生活基本調査。{FROM_NOTE}）")
    assert answer(kdb, "kosai@2016~2025")["year_notes"] == [FROM_NOTE]
    assert "year_notes" not in answer(kdb, "kosai@2021~2025")


def test_an_older_db_gets_the_year_notes_column(kdb, tmp_path):
    # year_notes の列が無い、前の版の stat_series 表（今の SCHEMA から year_notes の行を除いたもの）
    table = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS stat_series") :]
    table = table[: table.index(");") + 2]
    old_sql = "\n".join(x for x in table.splitlines() if not x.strip().startswith("year_notes"))
    assert "year_notes" not in old_sql
    path = db_path(tmp_path / "old")
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as old:
        old.execute(old_sql)
    conn = connect(tmp_path / "old")
    assert "year_notes" in [r[1] for r in conn.execute("PRAGMA table_info(stat_series)")]
    load_series(conn, kdb.config, meta_dir_for(kdb.config))
    assert say(conn, "kokumin@1995").endswith("（国民生活基礎調査、1995年。1995年は兵庫県を除く）")


# --- オーナーの 2 行（凍らせた写し。tests/owner_rows.py） -------------------------------------


def copy_with_year_notes_column(root: Path, tmp_path: Path, notes: dict[str, str] | None = None):
    """root の写しを tmp_path に作り、stat_series.csv の見出しの joins の後に year_notes を足す。
    行の year_notes は空（notes に {series_id: JSON の文字} があれば、その行だけ入れる）。"""
    dst = tmp_path / "owner_rows"
    shutil.copytree(root, dst)
    path = dst / "config" / SERIES_FILE
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols, rows = list(reader.fieldnames or []), list(reader)
    assert "year_notes" not in cols  # 写しは year_notes の列を足す前の台帳
    cols.insert(cols.index("joins") + 1, "year_notes")
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "year_notes": (notes or {}).get(r["series_id"], "")})
    return dst


def test_owner_rows_keep_their_sha_with_year_notes(tmp_path):
    assert owner_shas(OWNER_ROWS) == OWNER_SHAS
    assert owner_shas(copy_with_year_notes_column(OWNER_ROWS, tmp_path)) == OWNER_SHAS
    # 注を足すと指紋は変わる（オーナーがカードを押し直すまで、前の行のまま。R2-34・R2-40）
    note = '[{"year": "2013", "note": "調べた事業所の数が少ない"}]'
    noted = copy_with_year_notes_column(OWNER_ROWS, tmp_path / "b", {"anzen_strong_stress": note})
    got = owner_shas(noted)
    assert got["lfs_long_hours"] == OWNER_SHAS["lfs_long_hours"]
    assert got["anzen_strong_stress"] != OWNER_SHAS["anzen_strong_stress"]


# --- 統計の流れ：注の無い組を先に（設計 §6.4・§6.11） ----------------------------------------

NOW = datetime(2026, 11, 1, tzinfo=UTC)
N_PAIR = {
    "series_id": "n_pair",
    "themes": "仕事の量",
    "label": "仕事の量に不満のある人の割合",
    "unit": "%",
    "survey": "架空の調査N",
    "publisher": "架空の役所",
}
N_POINTS = [
    ("n_pair", y, v) for y, v in (("2010", "5"), ("2011", "6"), ("2012", "7"), ("2025", "9"))
]
# 今の値だけの系列（4 年前の点とは組にしない）
N_NOW = {**N_PAIR, "series_id": "n_now", "survey": "架空の調査M", "label": "仕事を急ぐ人の割合"}
N_NOW_POINTS = [("n_now", "2021", "1"), ("n_now", "2025", "2")]


def _pair_of(tmp_path: Path, notes: list[dict]) -> str:
    conn = connect(tmp_path / "ssd")
    load_s(
        conn,
        tmp_path,
        only={"s_long", "s_stress"},
        extra_series=[{**N_PAIR, "year_notes": notes}, N_NOW],
        extra_points=[*N_POINTS, *N_NOW_POINTS],
        stats=(),
    )
    line = choose(
        conn,
        "仕事の量が多すぎて業務が終わらない",
        ["仕事の量", "時間・忙しさ"],
        encoder=HashEncoder(),
        query_prefix="query: ",
        recent=set(),
        blocked={},
        skip_series=set(),
        now=NOW,
    )
    (key,) = [k for k in line.past_keys() if k.startswith("n_pair@")]
    return key


def test_storyline_prefers_a_pair_without_notes(tmp_path):
    assert _pair_of(tmp_path / "a", []) == "n_pair@2010~2025"  # 注が無ければ今どおりいちばん古い点
    one = {"year": "2010", "note": "東京都を除く"}
    assert _pair_of(tmp_path / "b", [one]) == "n_pair@2011~2025"
    # 2012 から の注は、2011~2025 にも入る（2011 < 2012 ≤ 2025）。2012~2025 には入らない
    since = {"year": "2012", "note": "ネットでも答えられる", "from": True}
    assert _pair_of(tmp_path / "c", [one, since]) == "n_pair@2012~2025"
    # どの組にも注があれば、今どおりいちばん古い点（注は文に添える）
    last = {"year": "2025", "note": "東京都を除く"}
    assert _pair_of(tmp_path / "d", [last]) == "n_pair@2010~2025"


# --- 確かめのカード：年ごとの表に注 -----------------------------------------------------------


def _card(item: dict) -> dict:
    row = series_row(**item)
    pts = [point_row(item["series_id"], y, v) for sid, y, v in POINTS if sid == item["series_id"]]
    (it,) = page_items(
        {"stats": [], "findings": [], "leads": [], "series": [{**row, "points": pts}]}
    )
    return it


def test_card_shows_the_year_notes(tmp_path):
    kosai = _card(KOSAI)
    rows = {p["period"]: p["note"] for p in kosai["points"] if not p["gap"]}
    assert rows == {"2016": "", "2021": FROM_NOTE, "2025": ""}  # from の注は「{年}から、」
    assert kosai["year_notes"] == []  # 表に行の無い年の注だけを別に出す
    kokumin = _card(KOKUMIN)
    assert {p["period"]: p["note"] for p in kokumin["points"] if p["note"]} == {
        "1995": "1995年は兵庫県を除く"
    }
    # カードに出る文（いちばん新しい数）は、台本で読む文と同じ
    assert kokumin["line"].endswith("（国民生活基礎調査、2025年）")
    assert _card({**KOSAI, "year_notes": [{"year": "2025", "note": "東京都を除く"}]})[
        "line"
    ].endswith("（社会生活基本調査、2025年。2025年は東京都を除く）")
    # 表に行の無い年の注も、指紋に入るのでカードに出す
    early = {"year": "2010", "note": "東京都を除く"}
    off = _card({**KOSAI, "year_notes": [*KOSAI["year_notes"], early]})
    assert off["year_notes"] == ["2010年は東京都を除く"]
    assert "2010" not in {p["period"] for p in off["points"]}
    # ページの年ごとの表は、注のある年に「注：…」を出す（Playwright があればブラウザで見る）
    html = tmp_path / "page.html"
    html.write_text(build_page({"made": "t"}, items=[off]), "utf-8")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("Playwright がありません")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:  # ブラウザが起動できない環境
            pytest.skip(f"Playwright（Chromium）が使えません：{e}")
        try:
            page = browser.new_context().new_page()
            page.route("http*://**", lambda route: route.abort())  # 外には出ない
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(html.as_uri())
            page.wait_for_selector("#main .card .ptable")
            cells = page.locator(".ptable tr").all_inner_texts()
            card = page.inner_text("#main .card")
        finally:
            browser.close()
    assert not errors
    (row2021,) = [c for c in cells if c.startswith("2021年")]
    assert f"注：{FROM_NOTE}" in row2021
    assert all("注：" not in c for c in cells if not c.startswith("2021年"))
    assert "表に無い年の注：2010年は東京都を除く" in card


# --- 取り込み：AI の行と growth は下書きの注を入れ、オーナーの行は押したときだけ -----------------

TREND = next(r for r in SERIES if r["series_id"] == "trend_rate")  # オーナーの行
TREND_NOTE = [{"year": "2016", "note": "東京都を除く"}]
ADDED_PART = {"statInfId": "000031000002", "fileKind": "0", "sheet": "表1", "values": "D12",
              "periods": ["2026"], "label_cells": ["A12"], "unit_cell": "B3"}  # fmt: skip


def _draft(cells: dict, notes: list[dict], **extra) -> dict:
    """台帳の行の形の下書き（year_notes は下書きと同じに JSON の値のまま）。"""
    return {**series_row(**cells), "year_notes": notes, **extra}


def _ledger(kdb) -> dict[str, dict[str, str]]:
    return {r["series_id"]: r for r in read_series_rows(kdb.config)}


def test_merge_takes_the_notes_of_ai_rows_and_growth_but_owner_rows_only_when_pressed(kdb):
    owner_before = _ledger(kdb)["trend_rate"]
    assert owner_before["checked_by"] == HUMAN_CHECKER and owner_before["checked_sha"]
    noted = [*KOKUMIN["year_notes"], {"year": "2011", "note": "岩手県・宮城県・福島県を除く"}]
    grown = {"parts": [*FILE_SELECTOR["parts"], ADDED_PART]}
    drafts = {
        "made": "2026-12-01",
        "stats": [],
        "findings": [],
        "leads": [],
        "series": [
            _draft(KOKUMIN, noted),  # AI の行（選び方は台帳と同じ）
            _draft(KOSAI, [], selector=grown),  # AI の行に部分を足した（growth）：注を外す
            _draft(TREND, TREND_NOTE),  # オーナーの行（押していない）
        ],
    }
    res = merge_checks(drafts, {}, kdb.config, accept_rest=True)
    assert res.series_ai == ["kokumin", "kosai"] and res.series_owner_kept == ["trend_rate"]
    rows = _ledger(kdb)
    assert parse_series([rows["kokumin"]])[0].year_notes == (
        YearNote("1995", "兵庫県を除く"),
        YearNote("2011", "岩手県・宮城県・福島県を除く"),
    )
    assert rows["kokumin"]["checked_by"] == AI_CHECKER
    assert rows["kosai"]["year_notes"] == "[]"  # growth は下書きの year_notes を取る
    assert rows["trend_rate"] == owner_before  # 押していないオーナーの行は前のまま（指紋も）
    # オーナーがカードを押すと、注が入り、注を入れた指紋で確かめ直しになる（R2-34・R2-40）
    owner_only = {**drafts, "series": [_draft(TREND, TREND_NOTE)]}
    (card,) = page_items(with_series_data(owner_only, kdb.config))
    assert {p["period"]: p["note"] for p in card["points"] if p["note"]} == {
        "2016": "2016年は東京都を除く"
    }
    res = merge_checks(owner_only, {card["k"]: {"v": "ok", "at": 1764547200000}}, kdb.config)
    assert res.series_added == ["trend_rate"]
    row = _ledger(kdb)["trend_rate"]
    s = parse_series([row])[0]
    pts = parse_points([r for r in read_point_rows(kdb.config) if r["series_id"] == "trend_rate"])
    assert row["checked_by"] == HUMAN_CHECKER and row["checked_sha"] == check_sha(s, pts, None)
    assert row["checked_sha"] != owner_before["checked_sha"]
    load_series(kdb.conn, kdb.config, meta_dir_for(kdb.config))
    assert (
        kdb.conn.execute(
            "SELECT owner_ok FROM stat_series WHERE series_id = 'trend_rate'"
        ).fetchone()[0]
        == 1
    )
    assert say(kdb.conn, "trend_rate@2016").endswith(
        "（就労条件総合調査、2016年。2016年は東京都を除く）"
    )
