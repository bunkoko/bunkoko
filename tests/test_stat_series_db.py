"""統計の系列を SSD に入れる（koten.db.load_series・koten db init）。"""

from __future__ import annotations

import csv
import json
import re
import shutil

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.db import (
    AI_CHECKER,
    DELEGATED_CHECKER,
    HUMAN_CHECKER,
    TREND_OWNER_PROBLEM,
    StatsError,
    connect,
    load_series,
    stats_problems,
)
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    check_sha,
    load_meta,
    parse_points,
    parse_series,
)

META = {
    "stat_name": "労働力調査", "gov_org": "総務省統計局", "title": "就業状態別人口",
    "stats_data_id": "0003000001",
    "chosen": [{"class": "区分", "item": "計", "code": "001", "unit": ""}],
}  # fmt: skip
SELECTOR = {"statsDataId": "0003000001", "cdCat01": "001"}


def srow(**kw):
    base = {c: "" for c in SERIES_COLUMNS}
    base.update(
        series_id="work_rate",
        themes="仕事;孤独",
        label="就業している人の割合",
        unit="％",
        survey="労働力調査",
        publisher="総務省統計局",
        table_title="就業状態別人口",
        source_kind="estat_api",
        period_kind="年",
        selector=json.dumps(SELECTOR, ensure_ascii=False),
        url="https://www.e-stat.go.jp/stat-search/files?toukei=1",
        latest_known="2022",
    )
    base.update(kw)
    return base


def prow(period, value="", mark="", **kw):
    base = {c: "" for c in POINTS_COLUMNS}
    base.update(series_id="work_rate", period=period, value=value, mark=mark)
    base.update(kw)
    return base


GOOD_POINTS = [prow("2020", "10"), prow("2021", mark="…"), prow("2022", "1,230")]


def write_csv(path, cols, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def cfg(tmp_path):
    c = tmp_path / "config"
    c.mkdir()
    (c / "themes.yaml").write_text("themes:\n  - 仕事\n  - 孤独\n", encoding="utf-8")
    (c / "blocked_keywords.yaml").write_text(
        "categories:\n  医療:\n    - うつ病\n", encoding="utf-8"
    )
    write_csv(
        c / "stats.csv",
        ["stat_id", "theme", "label", "value", "url"],
        [dict(stat_id="old_stat", theme="仕事", label="x", value="1", url="https://x.example/")],
    )
    meta = tmp_path / "docs" / "estat"
    meta.mkdir(parents=True)
    (meta / "work_rate.json").write_text(json.dumps(META, ensure_ascii=False), encoding="utf-8")
    write_csv(c / SERIES_FILE, SERIES_COLUMNS, [srow()])
    write_csv(c / POINTS_FILE, POINTS_COLUMNS, GOOD_POINTS)
    return c


@pytest.fixture
def meta_dir(cfg):
    return cfg.parent / "docs" / "estat"


@pytest.fixture
def conn(tmp_path):
    return connect(tmp_path / "ssd")


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_load_series_loads_both_tables(conn, cfg, meta_dir):
    assert load_series(conn, cfg, meta_dir) == (1, 3)
    r = conn.execute("SELECT * FROM stat_series").fetchone()
    assert json.loads(r["themes"]) == ["仕事", "孤独"]
    assert json.loads(r["selector"]) == SELECTOR
    assert r["latest_period"] == "2022" and r["stale"] == 0 and r["trend_ok"] == 0
    assert len(r["check_sha"]) == 16 and r["owner_ok"] == 0


def test_header_only_loads_zero(conn, cfg, meta_dir):
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [])
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [])
    assert load_series(conn, cfg, meta_dir) == (0, 0)


def test_load_series_is_all_or_nothing(conn, cfg, meta_dir):
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [srow(), srow(series_id="Bad Id")])
    with pytest.raises(StatsError):
        load_series(conn, cfg, meta_dir)
    assert count(conn, "stat_series") == 0 and count(conn, "stat_points") == 0


def test_bad_reload_keeps_the_previous_load(conn, cfg, meta_dir):
    load_series(conn, cfg, meta_dir)
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [prow("2020", "10"), prow("2020", "11")])
    with pytest.raises(StatsError):
        load_series(conn, cfg, meta_dir)
    assert count(conn, "stat_series") == 1 and count(conn, "stat_points") == 3


def test_missing_meta_is_a_problem(conn, cfg, meta_dir):
    (meta_dir / "work_rate.json").unlink()
    with pytest.raises(StatsError):
        load_series(conn, cfg, meta_dir)
    assert count(conn, "stat_series") == 0


def test_loaded_points_carry_segment_value_num_and_label(conn, cfg, meta_dir):
    pts = [
        prow("2020", "10", src_label="A"),
        prow("2021", mark="…", src_label="A"),
        prow("2022", "1,230", src_label="B"),
    ]
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, pts)
    load_series(conn, cfg, meta_dir)
    r = conn.execute("SELECT * FROM stat_points WHERE period='2021'").fetchone()
    assert r["segment"] == 0 and r["value_num"] is None and r["mark"] == "…"
    assert r["period_label"] == "2021年" and r["value"] == ""
    r = conn.execute("SELECT * FROM stat_points WHERE period='2022'").fetchone()
    assert r["segment"] == 1 and r["value_num"] == 1230.0 and r["value"] == "1,230"


def test_owner_ok_lapses_after_a_refetch(conn, cfg, meta_dir):
    s = parse_series([srow()])[0]
    sha = check_sha(s, parse_points(GOOD_POINTS), load_meta(meta_dir, "work_rate"))
    write_csv(
        cfg / SERIES_FILE,
        SERIES_COLUMNS,
        [srow(checked_by=HUMAN_CHECKER, checked_at="2026-11-20", checked_sha=sha)],
    )
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0] == 1
    changed = [prow("2020", "11"), *GOOD_POINTS[1:]]
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, changed)
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0] == 0
    # AI の確認では、sha が合っていても owner_ok にならない
    write_csv(
        cfg / SERIES_FILE,
        SERIES_COLUMNS,
        [srow(checked_by=AI_CHECKER, checked_at="2026-11-20", checked_sha=sha)],
    )
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, GOOD_POINTS)
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0] == 0


def test_delegated_trend_series_loads_with_trend_ok(conn, cfg, meta_dir):
    trend = dict(trend="増加", trend_from="2020", trend_to="2022", trend_note="同じ調査")
    s = parse_series([srow(**trend)])[0]
    sha = check_sha(s, parse_points(GOOD_POINTS), load_meta(meta_dir, "work_rate"))
    deleg = srow(**trend, checked_by=DELEGATED_CHECKER, checked_at="2026-12-11", checked_sha=sha)
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [deleg])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok, trend_ok FROM stat_series").fetchone()[:] == (1, 1)
    # 増え方の無い任せた確かめの行は、増え方を言えない
    plain = srow(checked_by=DELEGATED_CHECKER, checked_at="2026-12-11", checked_sha=sha)
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [plain])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok, trend_ok FROM stat_series").fetchone()[:] == (1, 0)
    # AI の行の増え方は、今までどおり台帳の問題
    ai = {**deleg, "checked_by": AI_CHECKER, "checked_sha": ""}
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [ai])
    with pytest.raises(StatsError, match=re.escape(TREND_OWNER_PROBLEM)):
        load_series(conn, cfg, meta_dir)


def test_trend_owner_hint_never_asks_to_rewrite_checked_by():
    # 増え方はオーナーか任せた確かめが確かめた行だけ。直し方は、増え方を消すか、オーナーが確かめの
    # ページで印を付けるか（checked_by を手でオーナーにするよう誘わない。最終見直し I1）
    assert TREND_OWNER_PROBLEM == (
        "増え方（trend・trend_from・trend_to・trend_note）はオーナーか任せた確かめが確かめた行だけ。"
        "消すか、確かめのページで増え方に印を付ける（checked_by は手で書き換えない）"
    )
    assert "オーナーにする" not in TREND_OWNER_PROBLEM


def test_stats_trend_needs_a_checked_row():
    base = dict(
        stat_id="a", theme="仕事", label="x", value="1", url="https://x.example/",
        trend="増加", trend_note="同じ設問", checked_at="2026-12-11",
    )  # fmt: skip
    for by in ("", AI_CHECKER):
        got = stats_problems([{**base, "checked_by": by}])
        assert any(TREND_OWNER_PROBLEM in m for m in got), (by, got)
    for by in (HUMAN_CHECKER, DELEGATED_CHECKER):
        assert stats_problems([{**base, "checked_by": by}]) == []
    assert (
        stats_problems([{**base, "trend": "", "trend_note": "", "checked_by": DELEGATED_CHECKER}])
        == []
    )


def test_stale_and_trend_ok(conn, cfg, meta_dir):
    trend = dict(
        latest_known="2023", trend="増加", trend_from="2020", trend_to="2022", trend_note="同じ調査"
    )
    pts = [prow("2020", "1"), prow("2022", "5")]
    stale_owner = srow(
        **trend, checked_by=HUMAN_CHECKER, checked_at="2026-11-20", checked_sha="old"
    )
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [stale_owner])
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, pts)
    load_series(conn, cfg, meta_dir)
    r = conn.execute("SELECT * FROM stat_series").fetchone()
    # 増え方が数で言えても、オーナーの確かめが無ければ trend_ok にしない（L12）
    assert r["stale"] == 1 and r["latest_period"] == "2022" and r["trend_ok"] == 0
    sha = check_sha(parse_series([srow(**trend)])[0], parse_points(pts), META)
    owner = srow(**trend, checked_by=HUMAN_CHECKER, checked_at="2026-11-20", checked_sha=sha)
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [owner])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT trend_ok, owner_ok FROM stat_series").fetchone()[:] == (1, 1)
    # 数が変わって確かめが外れたら、増え方が今も言えても trend_ok にしない
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [prow("2020", "2"), prow("2022", "5")])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT trend_ok, owner_ok FROM stat_series").fetchone()[:] == (0, 0)
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [prow("2020", "5"), prow("2022", "1")])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT trend_ok FROM stat_series").fetchone()[0] == 0


def test_latest_period_is_null_without_numbers(conn, cfg, meta_dir):
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [prow("2020", mark="-")])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT latest_period FROM stat_series").fetchone()[0] is None


def test_estat_file_series_has_sha_without_meta(conn, cfg, meta_dir):
    sel = {
        "parts": [
            {"statInfId": "1", "fileKind": "0", "sheet": "", "values": "B2:B5", "periods": ["2020"]}
        ]
    }
    write_csv(
        cfg / SERIES_FILE,
        SERIES_COLUMNS,
        [
            srow(
                source_kind="estat_file",
                selector=json.dumps(sel),
                survey="x",
                publisher="y",
                table_title="z",
            )
        ],
    )
    assert load_series(conn, cfg, meta_dir)[0] == 1


@pytest.fixture
def cli_env(cfg, tmp_path):
    shutil.copy("config/sources.yaml", cfg / "sources.yaml")
    p = cfg / "settings.toml"
    p.write_text(
        f'[paths]\nhdd_root = "{tmp_path / "hdd"}"\nssd_root = "{tmp_path / "ssd2"}"\n',
        encoding="utf-8",
    )
    return p


def test_db_init_prints_series_line(cli_env):
    r = CliRunner().invoke(app, ["db", "init", "--settings", str(cli_env)])
    assert r.exit_code == 0, r.output
    assert "統計 1 件を読み込みました（config/stats.csv）" in r.output
    assert (
        "統計の系列 1 件・年ごとの数 3 件を読み込みました"
        "（config/stat_series.csv・stat_points.csv）"
    ) in r.output


def test_db_init_exits_2_on_a_bad_ledger(cli_env, cfg):
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [srow(series_id="Bad Id")])
    r = CliRunner().invoke(app, ["db", "init", "--settings", str(cli_env)])
    assert r.exit_code == 2


# --- 見出しの言い方だけが違う年の境（joins。R44） ----------------------------------------------

JOIN = {"before": "2022", "from": "A", "to": "B", "note": "両方の年の調査票で問いが同じ"}
LABELED = [
    prow("2020", "10", src_label="A"),
    prow("2021", mark="…", src_label="A"),
    prow("2022", "1,230", src_label="B"),
]


def segment_numbers(conn):
    return [r[0] for r in conn.execute("SELECT segment FROM stat_points ORDER BY period")]


def test_load_series_stores_the_joins_and_the_segments_use_them(conn, cfg, meta_dir):
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, LABELED)
    joined = srow(joins=json.dumps([JOIN], ensure_ascii=False))
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [joined])
    load_series(conn, cfg, meta_dir)
    assert json.loads(conn.execute("SELECT joins FROM stat_series").fetchone()[0]) == [JOIN]
    assert segment_numbers(conn) == [0, 0, 0]
    # joins の無い系列は [] で、見出しの変わる 2022 で区切る
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [srow()])
    load_series(conn, cfg, meta_dir)
    assert json.loads(conn.execute("SELECT joins FROM stat_series").fetchone()[0]) == []
    assert segment_numbers(conn) == [0, 0, 1]


def test_check_sha_in_the_ssd_includes_the_joins(conn, cfg, meta_dir):
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, LABELED)
    joined = srow(joins=json.dumps([JOIN], ensure_ascii=False))
    s = parse_series([joined])[0]
    sha = check_sha(s, parse_points(LABELED), load_meta(meta_dir, "work_rate"))
    owner = srow(joins=joined["joins"], checked_by=HUMAN_CHECKER, checked_at="2026-11-27",
                 checked_sha=sha)  # fmt: skip
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [owner])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT check_sha, owner_ok FROM stat_series").fetchone()[:] == (sha, 1)
    # 根拠（note）だけを変えても、確かめは外れる
    other = json.dumps([{**JOIN, "note": "別の根拠"}], ensure_ascii=False)
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [{**owner, "joins": other}])
    load_series(conn, cfg, meta_dir)
    assert conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0] == 0


OLD_STAT_SERIES = """CREATE TABLE stat_series (
    series_id TEXT PRIMARY KEY, themes TEXT NOT NULL, label TEXT NOT NULL, unit TEXT,
    survey TEXT, publisher TEXT, source_kind TEXT, period_kind TEXT, selector TEXT,
    table_title TEXT, url TEXT, latest_known TEXT, breaks TEXT, trend TEXT, trend_from TEXT,
    trend_to TEXT, trend_note TEXT, status TEXT, checked_by TEXT, checked_at TEXT,
    checked_sha TEXT, "where" TEXT, note TEXT, check_sha TEXT, owner_ok INTEGER,
    latest_period TEXT, stale INTEGER, trend_ok INTEGER
)"""


def test_an_older_db_without_the_joins_column_gets_it(tmp_path, cfg, meta_dir):
    import sqlite3

    from koten.db import db_path

    path = db_path(tmp_path / "old")
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as old:  # joins の列が無い、前の版の stat_series 表
        old.execute(OLD_STAT_SERIES)
    conn = connect(tmp_path / "old")
    assert "joins" in [r[1] for r in conn.execute("PRAGMA table_info(stat_series)")]
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [srow(joins=json.dumps([JOIN]))])
    assert load_series(conn, cfg, meta_dir) == (1, 3)
    assert json.loads(conn.execute("SELECT joins FROM stat_series").fetchone()[0]) == [JOIN]
