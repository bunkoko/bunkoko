"""あらすじ・人物の状況の台帳と koten story build（段3-4）。"""

from __future__ import annotations

import csv
import json
import sqlite3

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.db import connect
from koten.facts.store import text_sha
from koten.ids import chunk_of
from koten.plan.planner import unsafe_scene_chunks, unsafe_story_works
from koten.shortlines import DELEGATED_CHECKER
from koten.story.ledger import (
    ISSUE_SEP,
    LIMITS,
    SAFETY,
    SCENE_COLUMNS,
    SYNOPSIS_COLUMNS,
    StoryError,
    build_story,
    load_story,
    read_scenes,
    read_synopses,
    scene_id,
    synopsis_id,
    write_story,
)

T2 = "ある男が旅に出る。やがて家へ帰る。"


def syn(work, text=T2, **kw):
    row = {c: "" for c in SYNOPSIS_COLUMNS}
    n = len([x for x in text.split("。") if x])
    row.update(
        synopsis_id=synopsis_id(work),
        work_id=work,
        kind="synopsis",
        text_ja=text,
        support=json.dumps([[1]] * n),
        evidence=json.dumps([["根拠"]] * n),
        windows="1",
        drafter="opus",
        judge="sonnet",
        status="ai_checked",
    )
    row.update(kw)
    return row


def scene(cand, text=T2, **kw):
    row = {c: "" for c in SCENE_COLUMNS}
    n = len([x for x in text.split("。") if x])
    row.update(
        scene_id=scene_id(cand),
        candidate_id=cand,
        work_id=cand.split("#")[0],
        text_ja=text,
        span="1-2",
        support=json.dumps([[1]] * n),
        evidence=json.dumps([["根拠"]] * n),
        drafter="opus",
        judge="sonnet",
        status="ai_checked",
    )
    row.update(kw)
    return row


def put(cfg, name, columns, *rows):
    cfg.mkdir(parents=True, exist_ok=True)
    with (cfg / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, columns)
        w.writeheader()
        w.writerows(rows)


def put_syn(cfg, *rows):
    put(cfg, "synopses.csv", SYNOPSIS_COLUMNS, *rows)


def put_scene(cfg, *rows):
    put(cfg, "scenes.csv", SCENE_COLUMNS, *rows)


def verified(by="オーナー", text=T2, **kw):
    return dict(
        status="verified", checked_by=by, checked_at="2026-12-10", checked_sha=text_sha(text), **kw
    )


def test_ids():
    assert synopsis_id("aozora:000289") == "SY-aozora-000289"
    assert scene_id("aozora:000289#6/q2") == "SC-aozora-000289-6-q2"
    assert scene_id("canon:lunyu:1.1") == "SC-canon-lunyu-1.1"


def fixture_dir(tmp_path):
    cfg = tmp_path / "cfg"
    put_syn(
        cfg,
        syn("aozora:101"),
        syn("aozora:102", **verified()),
        syn("aozora:103", status="draft", issues="安全：死因を避けられない"),
    )
    put_scene(
        cfg,
        scene("aozora:101#2/q1"),
        scene("canon:lunyu:1.1", text="", support="[]", evidence="[]", work_id="canon:lunyu"),
    )
    return cfg


def test_read_and_states(tmp_path):
    cfg = fixture_dir(tmp_path)
    rows, scenes = read_synopses(cfg), read_scenes(cfg)
    assert rows["SY-aozora-101"].usable and not rows["SY-aozora-101"].owner_ok
    assert rows["SY-aozora-102"].owner_ok
    assert rows["SY-aozora-103"].unsafe and not rows["SY-aozora-103"].usable
    assert scenes["SC-canon-lunyu-1.1"].empty and scenes["SC-canon-lunyu-1.1"].usable
    assert rows["SY-aozora-101"].support == [[1], [1]]


def test_delegated_checker_counts_as_checked(tmp_path):
    cfg = tmp_path / "cfg"
    put_syn(cfg, syn("aozora:101", **verified(by=DELEGATED_CHECKER)))
    assert read_synopses(cfg)["SY-aozora-101"].owner_ok


def test_verified_with_changed_text_is_ai_checked(tmp_path):
    cfg = tmp_path / "cfg"
    put_syn(cfg, syn("aozora:101", **{**verified(), "checked_sha": text_sha("古い文。")}))
    r = read_synopses(cfg)["SY-aozora-101"]
    assert r.state == "ai_checked" and r.status == "verified" and not r.owner_ok


@pytest.mark.parametrize(
    "cell,word",
    [
        ("id", "ID"),
        ("status", "status"),
        ("support", "文の数"),
        ("checked_by", "オーナー"),
        ("dup", "重複"),
        ("empty", "空"),
    ],
)
def test_one_bad_row_stops_all(tmp_path, cell, word):
    cfg = tmp_path / "cfg"
    good, bad = syn("aozora:101"), syn("aozora:102")
    if cell == "id":
        bad["synopsis_id"] = "SY-違う"
    elif cell == "status":
        bad["status"] = "ok"
    elif cell == "support":
        bad["support"] = "[[1]]"
    elif cell == "checked_by":
        bad.update(verified(by="誰か"))
    elif cell == "dup":
        bad = syn("aozora:101")
    elif cell == "empty":
        bad.update(text_ja="", support="[]", evidence="[]")
    put_syn(cfg, good, bad)
    with pytest.raises(StoryError, match=word) as e:
        read_synopses(cfg)
    assert "2行目" in str(e.value) or "3行目" in str(e.value)


def test_rows_written_under_the_old_drafting_rules_still_load(tmp_path):
    """文の数・字数・名前の数の決まりは、下書きを作るときの確かめだけ（story/checks.py）。
    前の決まりで書いた長いあらすじ・人物の状況の行も、そのまま使える。"""
    one = "一郎は、次郎と三郎と四郎に会うために、" + "と" * 29 + "。"  # 49 字・名前が 4 つ
    old = one * 4  # 4 文・196 字
    assert len(old) == 196 and len(old) > LIMITS["synopsis"][2]
    support = json.dumps([[1], [50], [90], [130]])
    put(tmp_path, "synopses.csv", SYNOPSIS_COLUMNS, syn("aozora:1", old, support=support))
    put(tmp_path, "scenes.csv", SCENE_COLUMNS, scene("aozora:1#1/q1", "男は" + "と" * 70 + "。"))
    (row,) = read_synopses(tmp_path).values()
    assert row.usable and row.text_ja == old and row.support == [[1], [50], [90], [130]]
    (row,) = read_scenes(tmp_path).values()
    assert row.usable


def test_missing_files_and_bad_header(tmp_path):
    assert read_synopses(tmp_path) == {} and read_scenes(tmp_path) == {}
    (tmp_path / "synopses.csv").write_text("a,b\n", "utf-8")
    with pytest.raises(StoryError, match="列"):
        read_synopses(tmp_path)


def test_build_story_tables(tmp_path):
    cfg = fixture_dir(tmp_path)
    conn = connect(tmp_path / "ssd")
    assert build_story(conn, cfg) == (3, 2)
    assert unsafe_story_works(conn) == {"aozora:103"}
    got = load_story(conn, ["SY-aozora-101", "SC-aozora-101-2-q1", "SY-なし"])
    assert set(got) == {"SY-aozora-101", "SC-aozora-101-2-q1"}
    assert got["SY-aozora-101"] == read_synopses(cfg)["SY-aozora-101"]
    assert got["SC-aozora-101-2-q1"] == read_scenes(cfg)["SC-aozora-101-2-q1"]
    assert build_story(conn, cfg) == (3, 2)  # 作り直しても同じ


def test_unsafe_needs_an_issue_that_starts_with_safety():
    # 企画が外すのは、問題のどれかが「安全：」で始まる行だけ（台帳の行の unsafe と同じ決め方）
    cells = {
        "aozora:1": "安全：死因を避けられない",
        "aozora:2": f"長さ：長い{ISSUE_SEP}安全：死因を避けられない",
        "aozora:3": "判定役：本文の安全：という語の扱いが違う",  # 問題の中にあるだけ
        "aozora:4": "",
    }
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE synopses(work_id TEXT, issues TEXT)")
    conn.execute("CREATE TABLE scenes(candidate_id TEXT, issues TEXT)")
    conn.executemany("INSERT INTO synopses VALUES (?, ?)", cells.items())
    conn.executemany("INSERT INTO scenes VALUES (?, ?)", cells.items())
    same_as_row = {
        k for k, v in cells.items() if any(i.startswith(SAFETY) for i in v.split(ISSUE_SEP))
    }
    assert unsafe_story_works(conn) == same_as_row == {"aozora:1", "aozora:2"}
    assert unsafe_scene_chunks(conn) == same_as_row


def test_unsafe_scene_keeps_the_whole_chunk_out():
    # 安全の理由の行は、同じチャンク（候補の ID の「/q番号」の前）の一節をみな外す。
    # augment は /q の番号を振り直し、同じチャンクのほかの一節も危ない場面に同じくらい近い
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE scenes(candidate_id TEXT, issues TEXT)")
    conn.executemany(
        "INSERT INTO scenes VALUES (?, ?)",
        [("aozora:1#5/q1", "安全：一節のすぐあとが心中の場面"), ("aozora:1#7/q1", "長さ：長い")],
    )
    chunks = unsafe_scene_chunks(conn)
    assert chunks == {"aozora:1#5"}
    assert chunk_of("aozora:1#5/q1") in chunks and chunk_of("aozora:1#5/q2") in chunks
    assert chunk_of("aozora:1#6/q1") not in chunks and chunk_of("aozora:1#7/q1") not in chunks
    assert chunk_of("aozora:1#15/q1") not in chunks  # 番号の頭が同じだけのチャンク


def test_load_story_without_tables(tmp_path):
    assert load_story(connect(tmp_path / "ssd"), ["SY-x"]) == {}


def test_write_then_read_round_trip(tmp_path):
    cfg = fixture_dir(tmp_path)
    before = (read_synopses(cfg), read_scenes(cfg))
    out = tmp_path / "out"
    out.mkdir()
    write_story(out, "synopsis", before[0])
    write_story(out, "scene", before[1])
    assert (read_synopses(out), read_scenes(out)) == before
    assert not list(out.glob("*.tmp"))
    assert [
        r["synopsis_id"] for r in csv.DictReader((out / "synopses.csv").open(encoding="utf-8"))
    ] == sorted(before[0])


def test_write_story_uses_lf(tmp_path):
    # 確かめのページの取り込みが書き直しても、リポジトリの LF の台帳を CRLF にしない
    cfg = fixture_dir(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    write_story(out, "synopsis", read_synopses(cfg))
    write_story(out, "scene", read_scenes(cfg))
    for name in ("synopses.csv", "scenes.csv"):
        data = (out / name).read_bytes()
        assert b"\r\n" not in data and data.count(b"\n") >= 2


def test_cli_story_build_and_list(settings_file):
    cfg = settings_file.parent
    (cfg / "sources.yaml").write_text("{}", "utf-8")
    put_syn(
        cfg,
        syn("aozora:101"),
        syn("aozora:102", **verified()),
        syn("aozora:104", **{**verified(), "checked_sha": "古い"}),
    )
    put_scene(cfg)
    r = CliRunner().invoke(app, ["story", "build", "--settings", str(settings_file)])
    assert r.exit_code == 0, r.output
    assert "あらすじ 3・人物の状況 0 行を SSD に入れました" in r.output
    r = CliRunner().invoke(app, ["story", "list", "--settings", str(settings_file)])
    assert r.exit_code == 0
    lines = {ln.split("｜")[0]: ln for ln in r.output.splitlines()}
    assert "スマホで確かめる" in lines["SY-aozora-101"]
    assert "スマホで確かめる" not in lines["SY-aozora-102"]
    assert "確かめ直し" in lines["SY-aozora-104"]
    put_syn(cfg, syn("aozora:101", status="x"))
    r = CliRunner().invoke(app, ["story", "build", "--settings", str(settings_file)])
    assert r.exit_code == 2
