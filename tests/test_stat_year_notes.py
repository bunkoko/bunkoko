"""年ごとの注（段2・設計 §6.11・§5.12。R2-40）：その年にだけ当てはまる注（year_notes）を、比べる
文と今の値の文の終わりの括弧に添える。「from」の注は、その年から後もずっと当てはまる注で、台本の
文では言わず、画面（統計のカード）に出す（2026-12-01 オーナー）。

記号の答え（year_notes＝文で言う注・screen_year_notes＝画面の注）・文（format_stat・
format_compare）・企画の sha・古い DB の列・オーナーの 2 行の指紋（凍らせた写し）・統計の流れ
（1 つの年の注の無い組を先に）・確かめのカード（年ごとの表に注）・取り込み（AI の行と growth は
下書きの注、オーナーの行は押したときだけ）。系列と数は試しのもの（実の台帳の数ではない）。台帳の
決まりと check_sha は tests/test_stat_series.py（区切りの say と同じ所）。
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
from koten.facts.store import text_sha
from koten.plan.storyline import choose
from koten.script.data import EpisodeData
from koten.script.placeholders import format_stat
from koten.sources.check import build_page, merge_checks, page_items, with_series_data
from koten.stats.keys import key_sha, resolve_key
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
from tests.s_fixture import S_SERIES, load_s
from tests.stat_keys_fixture import (
    FILE_SELECTOR,
    SERIES,
    build_kdb,
    point_row,
    rewrite,
    say,
    series_row,
)
from tests.test_script_series import episode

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
# 実の lfs_long_hours の形（区切りは 2017・2018 年の前、from の注は 2019・2020 年、最新は 2025 年。
# 数は台帳の写し。series_id と区切りの note は試しのもの）
NET = [
    {"year": "2019", "note": "一部の地域ではネットでも答えられる", "from": True},
    {"year": "2020", "note": "全国でネットでも答えられる", "from": True},
]
NET_NOTES = [
    "2019年から、一部の地域ではネットでも答えられる",
    "2020年から、全国でネットでも答えられる",
]
LFS_SHAPE = {
    "breaks": [
        {"before": "2017", "note": "ベンチマーク人口を切り替えた"},
        {"before": "2018", "note": "データベースの表が変わった"},
    ],
    "year_notes": NET,
}
LFS_LIKE = {
    "series_id": "lfs_like",
    "label": "週60時間以上働いた人の数",
    "unit": "万人",
    "survey": "労働力調査",
    "publisher": "総務省統計局",
    **LFS_SHAPE,
}
LFS_VALUES = ("490", "474", "464", "450", "429", "432", "398", "375", "294", "292", "298", "291",
              "269", "253")  # fmt: skip
LFS_YEARS = [str(y) for y in range(2012, 2026)]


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
    # 1 つの年の注は画面にも出す（screen_year_notes も、注があるときだけ）
    assert answer(kdb, "kokumin@1995~2025")["screen_year_notes"] == ["1995年は兵庫県を除く"]
    assert answer(kdb, "kokumin@1995")["screen_year_notes"] == ["1995年は兵庫県を除く"]
    assert "screen_year_notes" not in answer(kdb, "kokumin@2025")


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


def test_from_notes_go_on_the_screen_not_into_the_sentence(kdb):  # 2026-12-01 オーナー
    # 文：from の注は、比べる文でも今の値の文でも言わない
    assert say(kdb.conn, "kosai@2016~2021") == (
        "交際・付き合いの時間の平均は、2016年の30分から、2021年には25分に減った（社会生活基本調査）"
    )
    assert say(kdb.conn, "kosai@2016~2025").endswith("に減った（社会生活基本調査）")
    assert say(kdb.conn, "kosai@2021~2025").endswith("に減った（社会生活基本調査）")
    assert say(kdb.conn, "kosai@2021") == (
        "交際・付き合いの時間の平均は25分（社会生活基本調査、2021年）"
    )
    assert say(kdb.conn, "kosai@2025").endswith("は22分（社会生活基本調査、2025年）")
    keys = ("kosai@2016~2021", "kosai@2016~2025", "kosai@2021~2025", "kosai@2021", "kosai@2025")
    for key in keys:
        assert "year_notes" not in answer(kdb, key), key
    # 画面：比べる組は、2 つの年の注と、年1 < その年 ≤ 年2 の from の注
    assert answer(kdb, "kosai@2016~2021")["screen_year_notes"] == [FROM_NOTE]
    assert answer(kdb, "kosai@2016~2025")["screen_year_notes"] == [FROM_NOTE]
    assert answer(kdb, "kosai@2021~2025")["screen_year_notes"] == [FROM_NOTE]  # 年1 の注
    # 今の値は、その年の注と、その年までの同じ区切りの中の from の注
    assert answer(kdb, "kosai@2021")["screen_year_notes"] == [FROM_NOTE]
    assert answer(kdb, "kosai@2025")["screen_year_notes"] == [FROM_NOTE]
    assert "screen_year_notes" not in answer(kdb, "kosai@2016")
    # 1 つの年の注は今までどおり文で言い、画面には 2 つの注を年の順に出す
    one = {"year": "2016", "note": "東京都を除く"}
    rewrite(kdb, extra_series=[{**KOSAI, "year_notes": [*KOSAI["year_notes"], one]}])
    assert say(kdb.conn, "kosai@2016~2025").endswith("（社会生活基本調査。2016年は東京都を除く）")
    d = answer(kdb, "kosai@2016~2025")
    assert d["year_notes"] == ["2016年は東京都を除く"]
    assert d["screen_year_notes"] == ["2016年は東京都を除く", FROM_NOTE]


def test_a_from_note_stays_in_its_segment_on_the_screen(kdb):
    # 区切りより前の from の注は、区切りの後の今の値の画面には出さない
    rewrite(kdb, breaks={"kosai": ["2025"]})
    assert answer(kdb, "kosai@2021")["screen_year_notes"] == [FROM_NOTE]
    assert "screen_year_notes" not in answer(kdb, "kosai@2025")
    # 点の無い年の from の注も、その年から今の値の年まで区切りが無ければ出す
    since = [{"year": "2019", "note": "ネットでも答えられる", "from": True}]
    after = [{"before": "2018", "note": "調べ方が変わった"}]
    rewrite(kdb, extra_series=[{**KOSAI, "year_notes": since, "breaks": after}])
    assert answer(kdb, "kosai@2025")["screen_year_notes"] == ["2019年から、ネットでも答えられる"]
    # その年と今の値の年のあいだに区切りの年があれば出さない（区切りの年は点が無くても見る）
    before = [{"year": "2017", "note": "ネットでも答えられる", "from": True}]
    rewrite(kdb, extra_series=[{**KOSAI, "year_notes": before, "breaks": after}])
    assert "screen_year_notes" not in answer(kdb, "kosai@2025")


def test_lfs_shaped_pairs_say_no_lasting_note(kdb):  # 2026-12-01 オーナー
    points = list(zip(["lfs_like"] * 14, LFS_YEARS, LFS_VALUES, strict=True))
    rewrite(kdb, extra_series=[LFS_LIKE], extra_points=points)
    for key in ("lfs_like@2018~2025", "lfs_like@2019~2020", "lfs_like@2018~2020"):
        line = say(kdb.conn, key)
        assert line.endswith("（労働力調査）") and "ネット" not in line, key
    assert say(kdb.conn, "lfs_like@2018~2025") == (
        "週60時間以上働いた人の数は、2018年の398万人から、2025年には253万人に減った（労働力調査）"
    )
    assert say(kdb.conn, "lfs_like@2025") == (
        "週60時間以上働いた人の数は253万人（労働力調査、2025年）"
    )
    # 画面には 2 つの注を年の順に
    assert answer(kdb, "lfs_like@2018~2025")["screen_year_notes"] == NET_NOTES
    assert answer(kdb, "lfs_like@2019~2025")["screen_year_notes"] == NET_NOTES
    assert answer(kdb, "lfs_like@2020~2025")["screen_year_notes"] == NET_NOTES[1:]
    assert answer(kdb, "lfs_like@2025")["screen_year_notes"] == NET_NOTES
    assert "screen_year_notes" not in answer(kdb, "lfs_like@2018")


def test_a_plan_made_before_the_change_is_told_the_sentence_changed(kdb):
    # key_sha は今までどおり文の指紋。from の注を言っていたころの企画には、今の知らせが出る
    key, kept = "kosai@2016~2025", "kokumin@1995~2025"
    before = format_stat({**answer(kdb, key), "year_notes": [FROM_NOTE]})
    assert before.endswith(f"（社会生活基本調査。{FROM_NOTE}）")
    assert key_sha(answer(kdb, key)) != text_sha(before)
    shas = {key: text_sha(before), kept: key_sha(answer(kdb, kept))}
    eid = episode(kdb, [{"stat_ids": [key, kept]}], stats=shas)
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert data.stat_issues == [f"{key}：企画のあとで統計の文が変わった（今の文を使う）"]
    assert set(data.stats) == {key, kept}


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


# --- 統計の流れ：1 つの年の注の無い組を先に（設計 §6.4・§6.11。2026-12-01 オーナー） ------------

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


def _past_keys(tmp_path: Path, extra_series: list[dict], extra_points: list[tuple]) -> list[str]:
    """s_long・s_stress と n_now に extra_series を足した台帳で、統計の流れの組の記号。"""
    conn = connect(tmp_path / "ssd")
    load_s(
        conn,
        tmp_path,
        only={"s_long", "s_stress"},
        extra_series=[*extra_series, N_NOW],
        extra_points=[*extra_points, *N_NOW_POINTS],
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
    return line.past_keys()


def _pair_of(tmp_path: Path, notes: list[dict]) -> str:
    keys = _past_keys(tmp_path, [{**N_PAIR, "year_notes": notes}], N_POINTS)
    (key,) = [k for k in keys if k.startswith("n_pair@")]
    return key


def test_storyline_avoids_only_one_year_notes_at_the_ends(tmp_path):
    assert _pair_of(tmp_path / "a", []) == "n_pair@2010~2025"  # 注が無ければ今どおりいちばん古い点
    one = {"year": "2010", "note": "東京都を除く"}
    assert _pair_of(tmp_path / "b", [one]) == "n_pair@2011~2025"
    # from の注は避けない（文で言わず、画面に出すので。2026-12-01 オーナー）
    since = {"year": "2012", "note": "ネットでも答えられる", "from": True}
    assert _pair_of(tmp_path / "c", [one, since]) == "n_pair@2011~2025"
    assert _pair_of(tmp_path / "e", [{**since, "year": "2010"}]) == "n_pair@2010~2025"
    # あいだの年の 1 つの年の注も避けない（その年の数は読まない）
    assert _pair_of(tmp_path / "f", [{**one, "year": "2011"}]) == "n_pair@2010~2025"
    # どの組にも注があれば、今どおりいちばん古い点（注は文に添える）
    last = {"year": "2025", "note": "東京都を除く"}
    assert _pair_of(tmp_path / "d", [last]) == "n_pair@2010~2025"


def test_storyline_keeps_comparing_lfs_long_hours_from_2018(tmp_path):  # 2026-12-01 オーナー
    # 実の lfs_long_hours の形（区切りは 2018 年から、from の注は 2019・2020 年、最新は 2025 年）
    (s_long,) = [r for r in S_SERIES if r["series_id"] == "s_long"]
    points = list(zip(["s_long"] * 14, LFS_YEARS, LFS_VALUES, strict=True))
    keys = _past_keys(tmp_path, [{**s_long, **LFS_SHAPE}, N_PAIR], [*points, *N_POINTS])
    assert [k for k in keys if k.startswith("s_long@")] == ["s_long@2018~2025"]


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
