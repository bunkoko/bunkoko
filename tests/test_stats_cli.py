"""koten stats meta・fetch・list。実際の e-Stat は呼ばず MockTransport で動かす。"""

from __future__ import annotations

import csv
import io
import json
import re
from types import SimpleNamespace

import httpx
import openpyxl
import pytest
from typer.testing import CliRunner

import koten.cli as cli
from koten.cli import app
from koten.db import AI_CHECKER, DELEGATED_CHECKER, HUMAN_CHECKER, connect
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    check_sha,
    load_meta,
    parse_points,
    parse_series,
    read_point_rows,
    read_series_rows,
    survey_cycle,
)
from tests.test_estat import SEL, SID, cls, data_json, item, meta_json, table_inf, v

runner = CliRunner()
SECRET = "0123456789abcdef0123456789abcdef01234567"
OTHER_SID = "0009999999"
TIMES = [item(f"{y}000000", f"{y}年") for y in (2019, 2020, 2021, 2022, 2023)]
CLASSES = [
    cls("tab", "表章項目", [item("01", "割合", "%")]),
    cls("cat01", "年齢", [item("1", "総数"), item("2", "20～29歳")]),
    cls("area", "地域", [item("00000", "全国")]),
    cls("time", "時間軸(年次)", TIMES),
]
VALUES = [v(2019, "10"), v(2021, "12"), v(2022, "13")]  # 2020 が抜けている


def srow(**kw):
    base = {c: "" for c in SERIES_COLUMNS}
    base.update(
        series_id="age_rate",
        themes="仕事",
        label="20代の割合",
        unit="%",
        survey="就業構造基本調査",
        publisher="総務省",
        table_title="年齢別の割合",
        source_kind="estat_api",
        period_kind="年",
        selector=json.dumps(SEL, ensure_ascii=False),
        url="https://www.e-stat.go.jp/stat-search/files?toukei=1",
    )
    base.update(kw)
    return base


def prow(period, value="", mark="", **kw):
    base = {c: "" for c in POINTS_COLUMNS}
    base.update(series_id="age_rate", period=period, value=value, mark=mark)
    base.update(kw)
    return base


def write_csv(path, cols, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def estat_server(seen, state):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if "file-download" in req.url.path:
            body = state["files"].get(req.url.params["statInfId"])
            return httpx.Response(404 if body is None else 200, content=body or b"")
        q = req.url.params
        assert q.get("appId") == SECRET
        if q.get("statsDataId") == OTHER_SID:
            if state.get("html"):
                return httpx.Response(200, text="<html>メンテナンス中</html>")
            return httpx.Response(403, text="forbidden")
        table = table_inf(TITLE={"@no": "410101", "$": state["title"]})
        if req.url.path.endswith("getMetaInfo"):
            return httpx.Response(200, json=meta_json(CLASSES, table=table))
        vals = [{**x, "@cat01": q.get("cdCat01", "2")} for x in state["values"]]
        body = data_json(vals, classes=CLASSES)
        body["GET_STATS_DATA"]["STATISTICAL_DATA"]["TABLE_INF"] = table
        return httpx.Response(200, json=body)

    return handler


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    cfg = root / "config"
    cfg.mkdir(parents=True)
    (root / "docs" / "estat").mkdir(parents=True)
    (cfg / "sources.yaml").write_text("{}\n", encoding="utf-8")
    (cfg / "themes.yaml").write_text("themes:\n  - 仕事\n  - 孤独\n", encoding="utf-8")
    (cfg / "blocked_keywords.yaml").write_text(
        "categories:\n  医療:\n    - うつ病\n", encoding="utf-8"
    )
    write_csv(cfg / "stats.csv", ["stat_id", "theme", "label", "value", "url"], [])
    write_csv(cfg / SERIES_FILE, SERIES_COLUMNS, [srow()])
    write_csv(cfg / POINTS_FILE, POINTS_COLUMNS, [])
    settings = cfg / "settings.toml"
    settings.write_text(
        f'[paths]\nhdd_root = "{tmp_path / "nohdd" / "koten"}"\n'
        f'ssd_root = "{tmp_path / "ssd"}"\n\n[rate_limit]\nper_host_per_sec = 1000\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KOTEN_CONTACT", "test@koten.invalid")
    monkeypatch.delenv("KOTEN_ESTAT_APPID", raising=False)
    monkeypatch.setattr("koten.config.REPO_ROOT", root)  # data/estat-cache を tmp に
    seen: list[httpx.Request] = []
    state = {"values": list(VALUES), "title": "年齢別の割合", "files": {}}
    client = httpx.Client(transport=httpx.MockTransport(estat_server(seen, state)))
    real = cli._make_fetcher
    holder = SimpleNamespace(client=client)
    monkeypatch.setattr(
        cli, "_make_fetcher", lambda s, raw_dir, client=None: real(s, raw_dir, client=holder.client)
    )
    return SimpleNamespace(
        root=root, config=cfg, docs=root / "docs" / "estat", settings=str(settings),
        seen=seen, tmp=tmp_path, state=state,
    )  # fmt: skip


def stats(env, *args):
    return runner.invoke(app, ["stats", *args, "--settings", env.settings])


def tree_text(env):
    return "\n".join(
        p.read_bytes().decode("utf-8", "replace") for p in env.tmp.rglob("*") if p.is_file()
    )


def test_fetch_skips_api_series_without_app_id(env):
    r = stats(env, "fetch", "--check")
    assert "e-Stat の ID が無い" in r.output and r.exit_code == 0
    assert env.seen == []


def test_fetch_writes_points_and_never_prints_the_id(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    assert SECRET not in r.output
    assert (
        "3 点" in r.output and "抜けた年 2020" in r.output and "最新の数のある年 2022" in r.output
    )
    assert (
        "uv run koten db init" in r.output
        and "git add config/stat_points.csv config/stat_series.csv docs/estat" in r.output
        and 'git commit -m "統計の系列の数"' in r.output
        and "git push" in r.output
    )
    rows = read_point_rows(env.config)
    assert [x["period"] for x in rows] == ["2019", "2021", "2022"]
    rec = json.loads((env.docs / "age_rate.json").read_text("utf-8"))
    assert [c["item"] for c in rec["chosen"]] == ["割合", "20～29歳", "全国"]
    assert SECRET not in tree_text(env)  # マニフェスト・キャッシュ・CSV・docs/estat のどこにも無い
    assert env.seen and all(req.url.params["appId"] == SECRET for req in env.seen)


def test_check_writes_nothing(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0 and "3 点" in r.output
    assert read_point_rows(env.config) == [] and not list(env.docs.glob("*.json"))
    assert "db init" not in r.output


def test_unknown_series_exits_2(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    r = stats(env, "fetch", "--series", "nope")
    assert r.exit_code == 2 and "nope" in r.output


def test_403_prints_hint_and_other_series_still_run(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    bad = srow(series_id="bad_rate", selector=json.dumps({**SEL, "statsDataId": OTHER_SID}))
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(), bad])
    r = stats(env, "fetch")
    assert r.exit_code == 1
    assert "bad_rate" in r.output and "ID が違うか、使えなくなっている" in r.output
    assert r.output.rstrip().endswith("1 系列が失敗。赤の行を Claude に伝える")
    assert SECRET not in r.output and SECRET not in tree_text(env)
    assert [x["series_id"] for x in read_point_rows(env.config)] == ["age_rate"] * 3


def test_changed_values_report_and_owner_warning(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    write_csv(env.config / POINTS_FILE, POINTS_COLUMNS, [prow("2019", "9"), prow("2021", "12")])
    r = stats(env, "fetch", "--check")
    assert "2019: 9 → 10" in r.output and "2021:" not in r.output.split("前から")[1]
    assert "オーナーの確かめが外れる" not in r.output  # 台帳の確かめがオーナーでないので出さない
    assert "増えた年：2022" in r.output and "消えた年" not in r.output
    assert read_point_rows(env.config)[0]["value"] == "9"  # --check は書かない


def owner_checked(env):
    """今の取り方で台帳に書いたあと、その数・表の情報に対してオーナーが確かめた形にする。"""
    assert stats(env, "fetch").exit_code == 0
    s = parse_series(read_series_rows(env.config))[0]
    sha = check_sha(s, parse_points(read_point_rows(env.config)), load_meta(env.docs, "age_rate"))
    row = srow(checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [row])


def test_owner_note_follows_the_real_lapse_rule(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)
    r = stats(env, "fetch", "--check", "--refresh")  # 何も変わらない
    assert r.exit_code == 0 and "オーナーの確かめが外れる" not in r.output
    env.state["values"] = [*VALUES, v(2023, "14")]  # 新しい年だけ
    r = stats(env, "fetch", "--check", "--refresh")
    assert "オーナーの確かめが外れる" in r.output and "増えた年：2023" in r.output
    assert "前から変わった数" not in r.output
    env.state["values"] = VALUES[:2]  # 数のあった年が消える：その系列は失敗（R29）
    r = stats(env, "fetch", "--check", "--refresh")
    assert r.exit_code == 1 and "age_rate：" in r.output and "2022" in r.output
    assert "前の数は残す" in r.output and "オーナーの確かめが外れる" not in r.output


def test_owner_note_when_only_the_table_title_changes(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)
    env.state["title"] = "新しい題"
    r = stats(env, "fetch", "--check", "--refresh")
    assert "オーナーの確かめが外れる" in r.output and "前から変わった数" not in r.output
    assert "増えた年" not in r.output


def served_files(env):
    csv_body = "表題,,,\n,2021年,2022年,2023年\n孤独,39.5,40.0,40.1\n".encode()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "表1"
    ws.append(["", 2021, 2022])
    ws.append(["x", 1.5, "-"])
    buf = io.BytesIO()
    wb.save(buf)
    env.state["files"] = {"000001": csv_body, "000002": buf.getvalue()}
    csv_part = {
        "statInfId": "000001", "fileKind": "0", "updated": "2026-01-01", "sheet": "",
        "values": "B3:D3", "periods_cells": "B2:D2", "label_cells": ["A3"],
    }  # fmt: skip
    xlsx_part = {
        "statInfId": "000002", "fileKind": "0", "updated": "2026-01-01", "sheet": "表1",
        "values": "B2:C2", "periods_cells": "B1:C1",
    }  # fmt: skip
    rows = [
        srow(series_id=sid, source_kind="estat_file", selector=json.dumps({"parts": [part]}))
        for sid, part in (("csv_rate", csv_part), ("xlsx_rate", xlsx_part))
    ]
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)


def manifest_times(env):
    path = env.root / "data" / "estat-cache" / "manifest.jsonl"
    entries = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]
    return {re.search(r"statInfId=(\d+)", e["url"]).group(1): e["fetched_at"] for e in entries}


def test_file_series_end_to_end_with_cache_and_refresh(env):  # appId は無くてよい
    served_files(env)
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    assert (
        "csv_rate：3 点" in r.output and "xlsx_rate：2 点" in r.output and "mark 2022:-" in r.output
    )
    rows = read_point_rows(env.config)
    assert [(x["series_id"], x["period"], x["value"], x["mark"]) for x in rows] == [
        ("csv_rate", "2021", "39.5", ""), ("csv_rate", "2022", "40.0", ""),
        ("csv_rate", "2023", "40.1", ""), ("xlsx_rate", "2021", "1.5", ""),
        ("xlsx_rate", "2022", "", "-"),
    ]  # fmt: skip
    times = manifest_times(env)
    for x in rows:
        assert x["fetched_at"] == times["000001" if x["series_id"] == "csv_rate" else "000002"]
    assert len(env.seen) == 2
    r = stats(env, "fetch")  # 取り直さない：要求は増えず、取った日時も変わらない
    assert len(env.seen) == 2 and manifest_times(env) == times
    assert {x["fetched_at"] for x in read_point_rows(env.config)} == set(times.values())
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 0 and len(env.seen) == 4
    assert manifest_times(env) == times  # 中身が同じなら日時は前のまま


def test_drafts_are_check_only(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    draft = {"series": [{**srow(series_id="draft_rate"), "themes": ["仕事"], "selector": SEL}]}
    path = env.tmp / "draft.json"
    path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    before = (env.config / POINTS_FILE).read_bytes()
    r = stats(env, "fetch", "--drafts", str(path))
    assert r.exit_code == 0, r.output
    assert "draft_rate" in r.output and "台帳には書かない" in r.output
    assert (env.config / POINTS_FILE).read_bytes() == before
    assert not list(env.docs.glob("*.json"))


def test_meta_writes_selector_into_drafts_and_chosen_items_only(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    item_ = {
        "series_id": "age_rate", "source_kind": "estat_api", "stats_data_id": SID,
        "selector_names": {"年齢": "20～29歳"},
    }  # fmt: skip
    skipped = {"series_id": "file_rate", "source_kind": "estat_file"}
    path = env.tmp / "draft.json"
    path.write_text(json.dumps({"series": [item_, skipped]}, ensure_ascii=False), "utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 0, r.output
    data = json.loads(path.read_text("utf-8"))
    assert data["series"][0]["selector"] == SEL and "selector" not in data["series"][1]
    text = (env.docs / "age_rate.json").read_text("utf-8")
    assert "20～29歳" in text and "総数" not in text and text.endswith("\n")
    assert "git add docs/estat docs/research" in r.output
    assert 'git commit -m "表の情報"' in r.output and "git push" in r.output
    assert SECRET not in r.output and SECRET not in tree_text(env)


def test_meta_failures_continue_and_exit_1(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    bad = {"series_id": "bad_rate", "source_kind": "estat_api", "stats_data_id": OTHER_SID,
           "selector_names": {"年齢": "20～29歳"}}  # fmt: skip
    wrong = {"series_id": "wrong_rate", "source_kind": "estat_api", "stats_data_id": SID,
             "selector_names": {"年齢": "30代"}}  # fmt: skip
    good = {"series_id": "age_rate", "source_kind": "estat_api",
            "selector": {"statsDataId": SID}, "selector_names": {"年齢": "20～29歳"}}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps({"series": [bad, wrong, good]}, ensure_ascii=False), "utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 1
    assert "bad_rate" in r.output and "使えなくなっている" in r.output
    assert "wrong_rate" in r.output and "総数" in r.output  # 候補の名前
    assert json.loads(path.read_text("utf-8"))["series"][2]["selector"] == SEL


def test_meta_without_app_id_exits_2(env):
    path = env.tmp / "draft.json"
    path.write_text('{"series": []}', encoding="utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 2 and "KOTEN_ESTAT_APPID" in r.output


def test_list_filters(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    r = stats(env, "list")
    assert r.exit_code == 0 and "db init" in r.output  # まだ SSD に無い
    assert stats(env, "fetch").exit_code == 0
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(latest_known="2023")])
    r = runner.invoke(app, ["db", "init", "--settings", env.settings])
    assert r.exit_code == 0, r.output
    r = stats(env, "list")
    assert "age_rate" in r.output and "20代の割合" in r.output and "3 点" in r.output
    assert "最新 2022" in r.output and "確かめ 未" in r.output and "[stale]" in r.output
    assert "age_rate" in stats(env, "list", "--theme", "仕事").output
    assert "age_rate" not in stats(env, "list", "--theme", "孤独").output
    assert "age_rate" in stats(env, "list", "--stale").output
    assert "age_rate" in stats(env, "list", "--unchecked").output
    write_csv(
        env.config / SERIES_FILE,
        SERIES_COLUMNS,
        [srow(checked_by=AI_CHECKER, checked_at="2026-11-01", checked_sha="x")],
    )
    r = runner.invoke(app, ["db", "init", "--settings", env.settings])
    assert r.exit_code == 0, r.output
    out = stats(env, "list").output
    assert "確かめ AI" in out and "[stale]" not in out
    assert "age_rate" not in stats(env, "list", "--stale").output


def test_estat_cache_falls_back_when_hdd_is_missing(env):
    s = cli._settings(env.settings)
    assert cli._estat_cache(s) == env.root / "data" / "estat-cache"
    s.hdd_root.mkdir(parents=True)
    assert cli._estat_cache(s) == s.hdd_root / "raw" / "estat"


def test_crash_never_shows_locals():
    assert app.pretty_exceptions_show_locals is False


def two_series(env, **kw):
    other = srow(
        series_id="all_rate", label="全体の割合", selector=json.dumps({**SEL, "cdCat01": "1"})
    )
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(**kw), other])


def test_failed_file_series_does_not_stop_the_others(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    served_files(env)
    env.state["files"].pop("000001")  # csv_rate のファイルは 404
    csv_row = next(r for r in read_series_rows(env.config) if r["series_id"] == "csv_rate")
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [csv_row, srow()])
    write_csv(env.config / POINTS_FILE, POINTS_COLUMNS, [prow("2020", "7", series_id="csv_rate")])
    r = stats(env, "fetch")
    assert r.exit_code == 1 and "csv_rate" in r.output and "404" in r.output
    rows = read_point_rows(env.config)
    assert [(x["series_id"], x["period"]) for x in rows] == [
        ("age_rate", "2019"), ("age_rate", "2021"), ("age_rate", "2022"), ("csv_rate", "2020"),
    ]  # fmt: skip
    assert (env.docs / "age_rate.json").exists()  # 点が書けた系列の表の情報だけ
    assert SECRET not in r.output and SECRET not in tree_text(env)


def test_non_json_answer_is_a_series_failure(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    env.state["html"] = True
    bad = srow(series_id="bad_rate", selector=json.dumps({**SEL, "statsDataId": OTHER_SID}))
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [bad, srow()])
    r = stats(env, "fetch")
    assert r.exit_code == 1 and "bad_rate" in r.output
    assert [x["series_id"] for x in read_point_rows(env.config)] == ["age_rate"] * 3
    assert not (env.docs / "bad_rate.json").exists()


def test_nothing_is_written_when_check_only_even_for_meta(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch", "--check", "--refresh").exit_code == 0
    assert not list(env.docs.glob("*.json"))


def test_same_table_two_series_keep_their_own_meta_and_owner_check(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    two_series(env)
    assert stats(env, "fetch").exit_code == 0
    a = json.loads((env.docs / "age_rate.json").read_text("utf-8"))
    b = json.loads((env.docs / "all_rate.json").read_text("utf-8"))
    assert [c["item"] for c in a["chosen"]] == ["割合", "20～29歳", "全国"]
    assert [c["item"] for c in b["chosen"]] == ["割合", "総数", "全国"]
    rows = []
    for s in parse_series(read_series_rows(env.config)):
        mine = [r for r in read_point_rows(env.config) if r["series_id"] == s.series_id]
        sha = check_sha(s, parse_points(mine), load_meta(env.docs, s.series_id))
        rows.append(
            srow(
                series_id=s.series_id,
                label=s.label,
                selector=json.dumps(s.selector),
                checked_by=HUMAN_CHECKER,
                checked_at="2026-11-01",
                checked_sha=sha,
            )
        )
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    assert stats(env, "list").output.count("確かめ オーナー") == 2  # 表の情報と選びが合っている
    before_b = (env.docs / "all_rate.json").read_bytes()
    r = stats(env, "fetch", "--series", "age_rate", "--refresh")  # 片方だけ取り直す
    assert r.exit_code == 0 and "all_rate" not in r.output
    assert "オーナーの確かめが外れる" not in r.output
    assert (env.docs / "all_rate.json").read_bytes() == before_b
    r = stats(env, "fetch", "--check")  # 両方とも、確かめは残っている
    assert r.exit_code == 0 and "オーナーの確かめが外れる" not in r.output
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    assert stats(env, "list").output.count("確かめ オーナー") == 2  # 取り直したあとも


def test_series_option_narrows_the_run(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    two_series(env)
    write_csv(env.config / POINTS_FILE, POINTS_COLUMNS, [prow("2019", "9", series_id="age_rate")])
    r = stats(env, "fetch", "--series", "all_rate")
    assert r.exit_code == 0 and "all_rate：" in r.output and "age_rate：" not in r.output
    rows = read_point_rows(env.config)
    assert [(x["series_id"], x["value"]) for x in rows if x["series_id"] == "age_rate"] == [
        ("age_rate", "9")
    ]  # 頼まなかった系列は触らない
    assert len([x for x in rows if x["series_id"] == "all_rate"]) == 3
    assert not (env.docs / "age_rate.json").exists()


def test_empty_message_names_the_drafts_file(env):
    path = env.tmp / "empty.json"
    path.write_text('{"series": []}', encoding="utf-8")
    r = stats(env, "fetch", "--drafts", str(path))
    assert "empty.json" in r.output and SERIES_FILE not in r.output


def test_meta_bad_items_are_reported_and_skipped(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    names = {"年齢": "20～29歳"}
    items = [
        {"source_kind": "estat_api", "stats_data_id": SID, "selector_names": names},
        {"series_id": "../evil", "source_kind": "estat_api", "stats_data_id": SID,
         "selector_names": names},
        {"series_id": "str_sel", "source_kind": "estat_api", "selector": "oops",
         "selector_names": names},
        {"series_id": "list_names", "source_kind": "estat_api", "stats_data_id": SID,
         "selector_names": ["年齢"]},
        {"series_id": "age_rate", "source_kind": "estat_api", "stats_data_id": SID,
         "selector_names": names},
    ]  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps({"series": items}, ensure_ascii=False), encoding="utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 1
    for name in ("series_id なし", "../evil", "str_sel", "list_names"):
        assert name in r.output
    assert [p.name for p in env.docs.glob("*.json")] == ["age_rate.json"]
    assert not list(env.root.rglob("evil*")) and not list(env.docs.glob("*.tmp"))
    assert json.loads(path.read_text("utf-8"))["series"][4]["selector"] == SEL


def test_list_shows_a_lapsed_owner_check(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch").exit_code == 0
    owner = srow(checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha="old")
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [owner])
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    out = stats(env, "list").output
    assert "確かめが外れた" in out and "確かめ 未" not in out and "確かめ オーナー" not in out
    out = stats(env, "list", "--theme", "孤独").output
    assert "条件に合う系列がありません" in out and "db init" not in out


def test_stats_list_marks_a_delegated_series(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch").exit_code == 0
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    sha = connect(env.tmp / "ssd").execute("SELECT check_sha FROM stat_series").fetchone()[0]
    assert sha
    deleg = srow(checked_by=DELEGATED_CHECKER, checked_at="2026-12-11", checked_sha=sha)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [deleg])
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    out = stats(env, "list").output
    assert "確かめ 任せた" in out and "確かめ 未" not in out and "確かめが外れた" not in out
    assert "条件に合う系列がありません" in stats(env, "list", "--unchecked").output
    import typer.main

    cmd = typer.main.get_command(app).commands["stats"].commands["list"]
    opt = next(o for o in cmd.params if o.name == "unchecked")
    assert opt.help == "まだ確かめていない系列だけ（オーナーか任せた確かめ）"


def test_lapsed_counts_a_delegated_check(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)
    s = parse_series(read_series_rows(env.config))[0]
    sha = check_sha(s, parse_points(read_point_rows(env.config)), load_meta(env.docs, "age_rate"))
    deleg = srow(checked_by=DELEGATED_CHECKER, checked_at="2026-12-11", checked_sha=sha)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [deleg])
    r = stats(env, "fetch", "--check", "--refresh")  # 何も変わらない
    assert r.exit_code == 0 and "確かめが外れる" not in r.output
    env.state["values"] = [*VALUES, v(2023, "14")]
    r = stats(env, "fetch", "--check", "--refresh")
    assert "  任せた確かめが外れる（数・名前・表の情報が前の確かめと違う）" in r.output
    assert "オーナーの確かめが外れる" not in r.output and "増えた年：2023" in r.output


def test_failure_text_names_the_exception_and_handles_empty_messages():
    assert cli._estat_failure("x", httpx.HTTPError("")) == "x：HTTPError"
    assert cli._estat_failure("x", httpx.ReadTimeout("遅い")) == "x：ReadTimeout：遅い"
    assert cli._estat_failure("x", ValueError("")) == "x：ValueError"
    assert cli._estat_failure("x", cli._ManifestError("記録が壊れた")) == "x：記録が壊れた"


def test_http_failures_carry_the_exception_name(env, monkeypatch):
    served_files(env)
    env.state["files"].pop("000001")
    r = stats(env, "fetch", "--series", "csv_rate")
    assert r.exit_code == 1 and "csv_rate：HTTPStatusError：" in r.output


def test_broken_manifest_is_reported_as_local(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    cache = env.root / "data" / "estat-cache"
    cache.mkdir(parents=True)
    (cache / "manifest.jsonl").write_text("{broken\n", encoding="utf-8")
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 1 and "manifest.jsonl" in r.output and "取得の記録" in r.output
    assert "JSONDecodeError：" not in r.output


def _meta_draft(env):
    d = {"series": [{"series_id": "age_rate", "source_kind": "estat_api", "stats_data_id": SID,
                     "selector_names": {"年齢": "20～29歳"}}]}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return path


def test_meta_refuses_a_selection_different_from_the_ledger_row(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    for moved in (
        {**SEL, "statsDataId": "0001112223"},  # 別の表
        {**SEL, "cdCat01": "1"},  # 同じ表の別の選び方
    ):
        write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(selector=json.dumps(moved))])
        path = _meta_draft(env)
        before = path.read_text("utf-8")
        r = stats(env, "meta", "--drafts", str(path))
        assert r.exit_code == 1, r.output
        assert "台帳の age_rate と選び方が違う。新しい series_id で下書きする" in r.output
        assert not (env.docs / "age_rate.json").exists()  # 表の情報は書き換えない
        assert "selector" not in json.loads(path.read_text("utf-8"))["series"][0]
        assert json.loads(path.read_text("utf-8")) == json.loads(before)


def test_meta_writes_for_an_id_not_in_the_ledger(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    d = {"series": [{"series_id": "new_rate", "source_kind": "estat_api", "stats_data_id": SID,
                     "selector_names": {"年齢": "20～29歳"}}]}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 0, r.output
    assert (env.docs / "new_rate.json").exists()
    assert json.loads(path.read_text("utf-8"))["series"][0]["selector"] == SEL


def test_meta_writes_when_the_selection_equals_the_ledger_row(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    path = _meta_draft(env)
    r = stats(env, "meta", "--drafts", str(path))  # 台帳の行は SEL と同じ
    assert r.exit_code == 0, r.output
    assert (env.docs / "age_rate.json").exists()
    assert json.loads(path.read_text("utf-8"))["series"][0]["selector"] == SEL


def test_meta_with_non_string_name_value_is_an_item_failure(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    d = {"series": [{"series_id": "age_rate", "source_kind": "estat_api", "stats_data_id": SID,
                     "selector_names": {"年齢": 20}}]}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 1 and "age_rate" in r.output and "文字列" in r.output


@pytest.mark.parametrize("command", ["meta", "fetch"])  # fetch --drafts も同じ読み方（m13）
@pytest.mark.parametrize("body", ["これはJSONでない", "[1, 2]", '{"series": [1]}'])
def test_meta_refuses_a_bad_drafts_file(env, monkeypatch, body, command):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    path = env.tmp / "draft.json"
    path.write_text(body, encoding="utf-8")
    r = stats(env, command, "--drafts", str(path))
    assert r.exit_code == 2 and "下書き" in r.output and "Traceback" not in r.output
    assert env.seen == []  # e-Stat には何も聞かない


def test_fetch_skips_held_rows_unless_named(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    # 外した系列（保留）は表が取れない形のまま
    held = srow(
        series_id="held_rate", status="保留", selector=json.dumps({**SEL, "statsDataId": OTHER_SID})
    )
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(), held])
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    assert r.output.count("held_rate：保留なので飛ばす") == 1
    assert all(req.url.params.get("statsDataId") != OTHER_SID for req in env.seen)
    assert [x["series_id"] for x in read_point_rows(env.config)] == ["age_rate"] * 3
    # 名前を挙げれば取りに行く（ここでは表が無いので失敗する）
    r = stats(env, "fetch", "--series", "held_rate")
    assert r.exit_code == 1 and "held_rate：" in r.output and "保留なので飛ばす" not in r.output
    assert any(req.url.params.get("statsDataId") == OTHER_SID for req in env.seen)
    # 全部が保留なら、取る系列は無い
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [held])
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0 and "held_rate：保留なので飛ばす" in r.output
    assert "取る系列がありません（保留でない系列が無い）" in r.output


# --- 最後の見直しの直し：e-Stat の公の名前と単位を台帳に写す（R25） ------------------------


def _renamed_row():
    return srow(unit="人", publisher="総務省統計局", table_title="古い題")


def test_fetch_copies_official_names_and_unit_into_the_ledger(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [_renamed_row()])
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    assert "age_rate：表の題（table_title）を e-Stat のとおりにする：'古い題' → '年齢別の割合'" in (
        r.output
    )
    assert "age_rate：作成機関（publisher）を e-Stat のとおりにする：'総務省統計局' → '総務省'" in (
        r.output
    )
    assert "age_rate：単位（unit）を e-Stat のとおりにする：'人' → '%'" in r.output
    assert "調査名（survey）" not in r.output  # 同じものは書かない
    (row,) = read_series_rows(env.config)
    assert (row["table_title"], row["publisher"], row["unit"]) == ("年齢別の割合", "総務省", "%")
    assert {k: v for k, v in row.items() if k not in ("table_title", "publisher", "unit")} == {
        k: v for k, v in _renamed_row().items() if k not in ("table_title", "publisher", "unit")
    }
    assert not list(env.config.glob("*.tmp"))
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    assert SECRET not in r.output and SECRET not in tree_text(env)


def test_check_and_drafts_modes_never_write_the_ledger(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [_renamed_row()])
    before = (env.config / SERIES_FILE).read_bytes()
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0 and "'古い題' → '年齢別の割合'" in r.output
    assert (env.config / SERIES_FILE).read_bytes() == before
    draft = {"series": [{**_renamed_row(), "series_id": "draft_rate", "themes": ["仕事"],
                         "selector": SEL}]}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    r = stats(env, "fetch", "--drafts", str(path))
    assert r.exit_code == 0 and "draft_rate：表の題（table_title）が e-Stat と違う" in r.output
    assert (env.config / SERIES_FILE).read_bytes() == before


def test_owner_check_lapses_when_e_stat_renames_the_table(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)
    env.state["title"] = "新しい題"
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 0, r.output
    assert "オーナーの確かめが外れる" in r.output and "'年齢別の割合' → '新しい題'" in r.output
    assert read_series_rows(env.config)[0]["table_title"] == "新しい題"
    assert load_meta(env.docs, "age_rate")["title"] == "新しい題"
    r = runner.invoke(app, ["db", "init", "--settings", env.settings])
    assert r.exit_code == 0, r.output  # 台帳と表の情報がそろっているので通る
    assert "確かめが外れた" in stats(env, "list").output


def test_units_that_differ_by_year_fail_the_series(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    env.state["values"] = [v(2019, "10"), v(2021, "12", **{"@unit": "千人"})]
    before = (env.config / SERIES_FILE).read_bytes()
    r = stats(env, "fetch")
    assert r.exit_code == 1 and "age_rate：" in r.output and "単位が年ごとに違う" in r.output
    assert read_point_rows(env.config) == [] and not list(env.docs.glob("*.json"))
    assert (env.config / SERIES_FILE).read_bytes() == before


def test_unit_edited_after_fetch_stops_db_init(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch").exit_code == 0
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(unit="千人")])
    r = runner.invoke(app, ["db", "init", "--settings", env.settings])
    assert r.exit_code == 2 and "e-Stat の単位 '%' と unit '千人' が違う" in r.output


# --- 最後の見直しの直し：取り直しで数が減る・部分の型・応答（R29・R30・F7・L13） -----


def test_refetch_that_loses_a_numbered_year_fails_and_keeps_the_points(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch").exit_code == 0
    before = [(env.config / POINTS_FILE).read_bytes(), (env.docs / "age_rate.json").read_bytes()]
    env.state["values"] = VALUES[:2]
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 1, r.output
    assert "age_rate：前に数があった年が、取り直すと無い（2022）" in r.output
    assert "表か、セルの位置（selector）" in r.output and "前の数は残す" in r.output
    assert [(env.config / POINTS_FILE).read_bytes(), (env.docs / "age_rate.json").read_bytes()] == (
        before
    )


def test_file_series_that_yields_nothing_on_refetch_fails(env):
    served_files(env)
    assert stats(env, "fetch").exit_code == 0
    before = [x for x in read_point_rows(env.config) if x["series_id"] == "csv_rate"]
    env.state["files"]["000001"] = "表題,,,\n,2021年,2022年,2023年\n孤独,,,\n".encode()
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 1 and "csv_rate：数が1つも取れなかった（前は 3 点）" in r.output
    assert [x for x in read_point_rows(env.config) if x["series_id"] == "csv_rate"] == before
    assert any(x["series_id"] == "xlsx_rate" for x in read_point_rows(env.config))


def test_html_answer_for_a_file_never_replaces_the_cached_file(env):
    served_files(env)
    assert stats(env, "fetch").exit_code == 0
    cached = env.root / "data" / "estat-cache" / "files" / "000001_0"
    good = cached.read_bytes()
    points = (env.config / POINTS_FILE).read_bytes()
    env.state["files"]["000001"] = b"<!DOCTYPE html><html><body>maintenance</body></html>"
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 1 and "csv_rate：" in r.output and "HTML" in r.output
    assert cached.read_bytes() == good and (env.config / POINTS_FILE).read_bytes() == points


def test_mistyped_file_part_fails_only_its_series(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    served_files(env)
    rows = read_series_rows(env.config)
    for r_ in rows:
        if r_["series_id"] == "xlsx_rate":
            sel = json.loads(r_["selector"])
            sel["parts"][0]["values"] = ["B2:C2"]
            r_["selector"] = json.dumps(sel, ensure_ascii=False)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [*rows, srow()])
    r = stats(env, "fetch")
    assert r.exit_code == 1 and "xlsx_rate：" in r.output and "values" in r.output
    assert "Traceback" not in r.output
    assert {x["series_id"] for x in read_point_rows(env.config)} == {"age_rate", "csv_rate"}


def test_unexpected_type_errors_are_one_series_failures(env, monkeypatch):
    import koten.stats.files as files

    served_files(env)
    real = files.file_points

    def flaky(s, fetch, grids=None):
        if s.series_id == "csv_rate":
            raise TypeError("'NoneType' object is not iterable")
        return real(s, fetch, grids)

    monkeypatch.setattr(files, "file_points", flaky)
    r = stats(env, "fetch")
    assert r.exit_code == 1 and "csv_rate：TypeError：" in r.output
    assert [x["series_id"] for x in read_point_rows(env.config)] == ["xlsx_rate"] * 2


def test_meta_type_errors_are_item_failures(env, monkeypatch):
    import koten.stats.estat as estat

    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)

    def broken(meta, names):
        raise AttributeError("'int' object has no attribute 'strip'")

    monkeypatch.setattr(estat, "resolve_selector", broken)
    r = stats(env, "meta", "--drafts", str(_meta_draft(env)))
    assert r.exit_code == 1 and "age_rate：AttributeError：" in r.output


def test_fetch_reports_a_changed_heading(env):
    served_files(env)
    assert stats(env, "fetch").exit_code == 0
    env.state["files"]["000001"] = "表題,,,\n,2021年,2022年,2023年\n孤立,39.5,40.0,40.1\n".encode()
    r = stats(env, "fetch", "--refresh", "--series", "csv_rate")
    assert r.exit_code == 0, r.output
    assert "見出しが変わった：'孤独' → '孤立'（2021・2022・2023）" in r.output


def test_report_warns_about_marks_that_look_like_numbers():
    from koten.stats import report as rp
    from koten.stats.series import Point

    s = parse_series([srow(source_kind="estat_file")])[0]
    pts = [
        Point("age_rate", y, v, m, "0", "", "", "", "")
        for y, v, m in (("2019", "1", ""), ("2020", "", "x"), ("2021", "", "△1.5"),
                        ("2022", "", "１２３４"), ("2023", "", "12.3 1)"))
    ]  # fmt: skip
    lines = rp.report_lines(s, pts, units=set(), diffs=[], changed=[])
    warn = [x for x in lines if "数字を含む印" in x]
    assert len(warn) == 1 and "2021:△1.5" in warn[0] and "2023:12.3 1)" in warn[0]
    assert "2022:１２３４" in warn[0] and "2020:x" not in warn[0]


# --- stats meta：符号だけの下書き・種類の空白（R37・R26） ----------------------------------------


def _drafts_file(env, *items):
    path = env.tmp / "draft.json"
    path.write_text(json.dumps({"series": list(items)}, ensure_ascii=False), "utf-8")
    return path


def test_meta_from_codes_writes_the_meta(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    item = {"series_id": "code_rate", "source_kind": "estat_api", "selector": SEL}
    path = _drafts_file(env, item)
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 0, r.output
    rec = json.loads((env.docs / "code_rate.json").read_text("utf-8"))
    assert [c["code"] for c in rec["chosen"]] == ["01", "2", "00000"]
    assert json.loads(path.read_text("utf-8"))["series"][0]["selector"] == SEL
    assert "1 系列を決め" in r.output


def test_meta_from_codes_names_what_is_missing(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    bad = {"statsDataId": SID, "cdTab": "01", "cdCat01": "9"}  # 地域が無い・年齢の 9 は表に無い
    extra = {**SEL, "cdCat02": "1"}
    path = _drafts_file(
        env,
        {"series_id": "bad_rate", "source_kind": "estat_api", "selector": bad},
        {"series_id": "extra_rate", "source_kind": "estat_api", "selector": extra},
    )
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 1
    bad_line = next(x for x in r.output.splitlines() if x.startswith("bad_rate："))
    assert "地域" in bad_line and "cdArea" in bad_line and "'9'" in bad_line
    assert "extra_rate：" in r.output and "cdCat02" in r.output
    assert not list(env.docs.glob("*.json"))


def test_meta_says_what_to_add_when_neither_names_nor_codes(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    path = _drafts_file(
        env, {"series_id": "bare_rate", "source_kind": "estat_api", "stats_data_id": SID}
    )
    r = stats(env, "meta", "--drafts", str(path))
    assert r.exit_code == 1 and "bare_rate：" in r.output and "selector_names" in r.output
    assert "0 系列を決め、1 系列が失敗" in r.output


def test_meta_reads_a_padded_kind(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    item = {"series_id": "age_rate", "source_kind": "estat_api ", "stats_data_id": SID,
            "selector_names": {"年齢": "20～29歳"}}  # fmt: skip
    r = stats(env, "meta", "--drafts", str(_drafts_file(env, item)))
    assert r.exit_code == 0, r.output
    assert (env.docs / "age_rate.json").exists()


# --- stats hold・stats list の保留（L14・UX-12） -----------------------------------------


def test_hold_and_release_a_series(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    two_series(env, note="前のメモ")
    assert stats(env, "fetch").exit_code == 0
    r = stats(env, "hold", "--series", "age_rate", "--note", "分類を選び直す")
    assert r.exit_code == 0, r.output
    rows = {x["series_id"]: x for x in read_series_rows(env.config)}
    assert rows["age_rate"]["status"] == "保留" and rows["all_rate"]["status"] == ""
    note = rows["age_rate"]["note"]
    assert note.startswith("前のメモ") and "分類を選び直す" in note
    assert not list(env.config.glob("*.tmp"))
    assert "保留なので飛ばす" in stats(env, "fetch", "--check").output
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0
    out = stats(env, "list").output
    assert "age_rate" in out and "[保留]" in out.split("age_rate")[1].splitlines()[0]
    assert "age_rate" not in stats(env, "list", "--unchecked").output  # 外した系列は出さない
    assert "all_rate" in stats(env, "list", "--unchecked").output
    r = stats(env, "hold", "--series", "age_rate", "--release")
    assert r.exit_code == 0 and read_series_rows(env.config)[0]["status"] == ""


def test_hold_refuses_unknown_ids_and_app_id_urls(env):
    before = (env.config / SERIES_FILE).read_bytes()
    r = stats(env, "hold", "--series", "nope")
    assert r.exit_code == 2 and "nope" in r.output
    fake = "f" * 40
    r = stats(env, "hold", "--series", "age_rate", "--note", f"https://x/?appId={fake}")
    assert r.exit_code == 2 and fake not in r.output
    assert (env.config / SERIES_FILE).read_bytes() == before


# --- 取ったあとの取り込み：台帳の名前と単位を使う（N1） ---------------------------------------

STAT_DRAFT = {
    "stat_id": "long_hours_rate", "theme": "仕事", "label": "週60時間以上働く人の割合",
    "value": "5.1", "unit": "%", "survey": "労働力調査", "year": "2024",
    "url": "https://www.stat.go.jp/data/roudou/index.html", "publisher": "総務省統計局",
}  # fmt: skip


def sources(env, *args):
    return runner.invoke(app, ["sources", *args, "--settings", env.settings])


def _research(env, name, body):
    path = env.root / "docs" / "research" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return path


def _merged_and_fetched(env, monkeypatch, **draft):
    """下書き（台帳にまだ無い系列）→ stats meta → 取り込み（AI の行）→ stats fetch まで。"""
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [])
    item_ = {c: v for c, v in srow(**draft).items() if not c.startswith("checked_")}
    item_.update(themes=["仕事"], selector={}, breaks=[], stats_data_id=SID,
                 selector_names={"年齢": "20～29歳"}, evidence="表の 20～29歳")  # fmt: skip
    path = _research(
        env, "2026-11-20-source-drafts.json", {"made": "2026-11-20", "series": [item_]}
    )
    assert stats(env, "meta", "--drafts", str(path)).exit_code == 0
    no_taps = env.tmp / "no-taps.json"
    no_taps.write_text("{}", encoding="utf-8")
    r = sources(env, "merge", "--from", str(no_taps), "--accept-rest", "--drafts", str(path))
    assert r.exit_code == 0 and "統計の系列 1" in r.output, r.output
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    return no_taps, r


def _stats_only_merge(env, no_taps):
    """統計だけの新しい下書きを、--drafts なし（docs/research の下書き全部）で取り込む。"""
    _research(env, "2026-11-27-source-drafts.json", {"made": "2026-11-27", "stats": [STAT_DRAFT]})
    return sources(env, "merge", "--from", str(no_taps), "--accept-rest")


def test_merge_after_the_fetch_copied_the_unit_keeps_it_and_writes_the_new_stat(env, monkeypatch):
    env.state["values"] = [v(y, n, **{"@unit": "千人"}) for y, n in ((2019, "10"), (2021, "12"))]
    no_taps, r = _merged_and_fetched(env, monkeypatch, unit="人")
    assert "age_rate：単位（unit）を e-Stat のとおりにする：'人' → '千人'" in r.output
    assert read_series_rows(env.config)[0]["unit"] == "千人"
    r = _stats_only_merge(env, no_taps)
    assert r.exit_code == 0, r.output  # 下書きの古い単位（人）を書き戻して止まらない
    assert "AI が確かめた統計：long_hours_rate" in r.output
    with (env.config / "stats.csv").open(encoding="utf-8") as f:
        assert [x["stat_id"] for x in csv.DictReader(f)] == ["long_hours_rate"]
    (row,) = read_series_rows(env.config)
    assert row["unit"] == "千人" and row["checked_by"] == AI_CHECKER
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0


def test_merge_after_an_e_stat_retitle_keeps_the_copied_title(env, monkeypatch):
    no_taps, _ = _merged_and_fetched(env, monkeypatch)
    env.state["title"] = "新しい題"
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 0 and "'年齢別の割合' → '新しい題'" in r.output, r.output
    r = _stats_only_merge(env, no_taps)
    assert r.exit_code == 0, r.output  # 下書きの古い題は書き戻さない
    assert "AI が確かめた統計：long_hours_rate" in r.output
    (row,) = read_series_rows(env.config)
    assert row["table_title"] == "新しい題" == load_meta(env.docs, "age_rate")["title"]
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0


def test_unit_message_names_the_fetch_that_fixes_the_ledger(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    assert stats(env, "fetch").exit_code == 0
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [srow(unit="千人")])  # 台帳が数と食い違う
    r = runner.invoke(app, ["db", "init", "--settings", env.settings])
    assert r.exit_code == 2 and "e-Stat の単位 '%' と unit '千人' が違う" in r.output
    assert "uv run koten stats fetch --series age_rate" in r.output
    assert "stats fetch が写す" not in r.output
    r = stats(env, "fetch", "--series", "age_rate")  # 言われたとおりにすると直る
    assert r.exit_code == 0 and "単位（unit）を e-Stat のとおりにする：'千人' → '%'" in r.output
    assert runner.invoke(app, ["db", "init", "--settings", env.settings]).exit_code == 0


def test_drafts_with_an_app_id_are_refused_before_any_request(env, monkeypatch):
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    fake = "e" * 40  # SECRET とは別の、下書きに貼られた ID
    url = f"https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData?appId={fake}&statsDataId={SID}"
    item_ = {**srow(series_id="leak_rate"), "themes": ["仕事"], "selector": SEL, "evidence": url}
    path = _drafts_file(env, item_)
    before = path.read_bytes()
    for cmd in ("meta", "fetch"):
        r = stats(env, cmd, "--drafts", str(path))
        assert r.exit_code == 2, (cmd, r.output)
        assert "leak_rate：evidence に appId が入っている" in r.output and fake not in r.output
    assert env.seen == [] and path.read_bytes() == before
    assert not list(env.docs.glob("*.json"))


# --- .xls・1 回の実行で 1 回だけ取る・読む（R38・R40） -------------------------------------


def xls_bytes(rows):
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("表1")
    for r, row in enumerate(rows):
        for c, x in enumerate(row):
            ws.write(r, c, x)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def one_file_series(series_id, parts):
    return srow(
        series_id=series_id, source_kind="estat_file", selector=json.dumps({"parts": parts})
    )


def xls_part(col, sid="000003"):
    return {
        "statInfId": sid, "fileKind": "4", "updated": "2026-01-01", "sheet": "表1",
        "values": f"{col}2:{col}2", "periods_cells": f"{col}1:{col}1",
    }  # fmt: skip


def file_requests(env, sid):
    return [r for r in env.seen if r.url.params.get("statInfId") == sid]


def test_xls_file_series_is_read_and_a_broken_xls_keeps_the_cached_file(env):
    env.state["files"] = {"000003": xls_bytes([["", 2021, 2022], ["x", 1.5, 2.5]])}
    write_csv(
        env.config / SERIES_FILE, SERIES_COLUMNS, [one_file_series("xls_rate", [xls_part("B")])]
    )
    r = stats(env, "fetch")
    assert r.exit_code == 0, r.output
    assert [(x["period"], x["value"]) for x in read_point_rows(env.config)] == [("2021", "1.5")]
    cached = env.root / "data" / "estat-cache" / "files" / "000003_4"
    good = cached.read_bytes()
    points = (env.config / POINTS_FILE).read_bytes()
    env.state["files"]["000003"] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"junk" * 50
    r = stats(env, "fetch", "--refresh")
    assert (
        r.exit_code == 1 and "xls_rate：" in r.output and "Excel（.xls）として開けない" in r.output
    )
    assert cached.read_bytes() == good and (env.config / POINTS_FILE).read_bytes() == points


def test_one_url_is_downloaded_once_per_run_across_parts_and_series(env):
    env.state["files"] = {"000003": xls_bytes([["", 2021, 2022, 2023], ["x", 1.5, 2.5, 3.5]])}
    rows = [
        one_file_series("many_parts", [xls_part("B"), xls_part("C"), xls_part("D")]),
        one_file_series("same_file", [xls_part("B")]),
    ]
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)
    r = stats(env, "fetch", "--refresh")
    assert r.exit_code == 0, r.output
    assert len(file_requests(env, "000003")) == 1
    assert len(read_point_rows(env.config)) == 4
    r = stats(env, "fetch", "--check", "--refresh")
    assert r.exit_code == 0 and len(file_requests(env, "000003")) == 2  # 実行ごとに 1 回


def test_one_grid_is_parsed_once_per_run(env, monkeypatch):
    import koten.stats.files as files

    env.state["files"] = {"000003": xls_bytes([["", 2021, 2022, 2023], ["x", 1.5, 2.5, 3.5]])}
    rows = [
        one_file_series("many_parts", [xls_part("B"), xls_part("C"), xls_part("D")]),
        one_file_series("same_file", [xls_part("B")]),
    ]
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)
    calls = []
    real = files._grid_from_bytes
    monkeypatch.setattr(
        files, "_grid_from_bytes", lambda data, sheet: calls.append(sheet) or real(data, sheet)
    )
    assert stats(env, "fetch").exit_code == 0
    assert calls == ["表1"]


def test_a_failed_file_is_not_retried_in_the_same_run_and_says_so(env):
    rows = [
        one_file_series("first", [xls_part("B")]),
        one_file_series("second", [xls_part("B")]),
    ]
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)  # 000003 は配らない（404）
    r = stats(env, "fetch")
    assert r.exit_code == 1
    assert len(file_requests(env, "000003")) == 1
    marker = "この実行で先に失敗したファイル。取り直していない"
    first, _, second = r.output.partition("second：")
    assert "first：" in first and marker not in first
    assert marker in second


def test_part_name_is_kept_when_the_grid_is_reused_across_series(env):
    env.state["files"] = {"000003": xls_bytes([["", 2021, 2022], ["x", 1.5, 2.5]])}
    bad = xls_part("B")
    worse = {**xls_part("C"), "periods_cells": "A2:A2"}  # 「x」は年として読めない
    rows = [
        one_file_series("first", [xls_part("B")]),
        one_file_series("second", [bad, worse]),
    ]
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)
    r = stats(env, "fetch")
    assert r.exit_code == 1 and len(file_requests(env, "000003")) == 1
    assert "second：" in r.output and "2 番目の part（000003_4）" in r.output


# --- 見出しの言い方だけが違う年の境（joins。R44） ----------------------------------------------

OLD_WORDS, NEW_WORDS = "ストレスを感じる事柄がある", "ストレスとなっていると感じる事柄がある"
JOIN = {"before": "2023", "from": OLD_WORDS, "to": NEW_WORDS, "note": "両方の調査票で同じ問い"}


def joined_file_series(env, *joins, old=OLD_WORDS, new=NEW_WORDS, breaks=""):
    """1つの CSV の2つの部分：2021・2022 年は前の言い方（old）、2023 年は新しい言い方（new）の
    見出し。"""
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(
        [["表題", "", "", ""], ["", "2021年", "2022年", "2023年"],
         [old, "39.5", "40.0", ""], [new, "", "", "40.1"]]
    )  # fmt: skip
    env.state["files"] = {"000001": buf.getvalue().encode()}
    parts = [
        {"statInfId": "000001", "fileKind": "0", "sheet": "", "values": "B3:C3",
         "periods_cells": "B2:C2", "label_cells": ["A3"]},
        {"statInfId": "000001", "fileKind": "0", "sheet": "", "values": "D4:D4",
         "periods_cells": "D2:D2", "label_cells": ["A4"]},
    ]  # fmt: skip
    row = srow(
        series_id="anzen_rate", source_kind="estat_file", selector=json.dumps({"parts": parts}),
        joins=json.dumps(list(joins), ensure_ascii=False) if joins else "", breaks=breaks,
    )  # fmt: skip
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [row])
    return row


def test_check_prints_the_used_join_and_counts_one_segment(env):
    joined_file_series(env)
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0, r.output
    assert "anzen_rate：3 点" in r.output and "区切り 2 区間" in r.output
    joined_file_series(env, JOIN)
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0, r.output
    assert "区切り 1 区間" in r.output
    assert f"  つないだ境（同じ問い）：2023（'{OLD_WORDS}' → '{NEW_WORDS}'）" in r.output
    assert "使われていない" not in r.output


UNUSED = (
    f"anzen_rate：つないだ境 2023 は使われていない（見出しが from・to と違う"
    f"（前 '{OLD_WORDS}'・この年 '{NEW_WORDS}'））。"
)


def test_an_unused_join_is_a_yellow_line_not_a_failure(env):
    joined_file_series(env, {**JOIN, "to": "別の言い方"})
    for args in (["--check"], []):
        r = stats(env, "fetch", *args)
        assert r.exit_code == 0, r.output
        assert UNUSED + "この行を Claude に伝える" in r.output, args
        assert "区切り 2 区間" in r.output and "つないだ境（同じ問い）" not in r.output
    # 書くものは変わらない（つながなくても、数は書く）
    assert [x["period"] for x in read_point_rows(env.config)] == ["2021", "2022", "2023"]
    colored = runner.invoke(app, ["stats", "fetch", "--check", "--settings", env.settings],
                            color=True)  # fmt: skip
    assert f"\x1b[33m{UNUSED}" in colored.output  # 黄色


def test_an_unused_join_in_a_draft_says_to_fix_the_draft(env):
    row = joined_file_series(env)
    item = {**row, "themes": ["仕事"], "selector": json.loads(row["selector"]),
            "joins": [{**JOIN, "to": "別の言い方"}]}  # fmt: skip
    path = env.tmp / "draft.json"
    path.write_text(json.dumps({"series": [item]}, ensure_ascii=False), encoding="utf-8")
    r = stats(env, "fetch", "--drafts", str(path))
    assert r.exit_code == 0, r.output
    assert UNUSED + "下書きの joins を直す" in r.output
    assert "この行を Claude に伝える" not in r.output


def test_report_lines_list_only_the_used_joins():
    from koten.stats import report as rp
    from koten.stats.series import Point

    joins = [JOIN, {**JOIN, "before": "2030"}]
    s = parse_series([srow(source_kind="estat_file", joins=json.dumps(joins))])[0]
    pts = [
        Point("age_rate", y, "1", "", part, lab, "", "", "")
        for y, part, lab in (("2021", "0", OLD_WORDS), ("2022", "0", OLD_WORDS),
                             ("2023", "1", NEW_WORDS))
    ]  # fmt: skip
    lines = rp.report_lines(s, pts, units=set(), diffs=[], changed=[], labels=["'a' → 'b'（2021）"])
    assert "区切り 1 区間" in lines[0]
    used = f"  つないだ境（同じ問い）：2023（'{OLD_WORDS}' → '{NEW_WORDS}'）"
    assert lines[1:] == ["  見出しが変わった：'a' → 'b'（2021）", used]


def drift_line(year, old, new):
    return f"  見出しの言い方が変わる境：{year}（{old!r} → {new!r}）"


def test_check_prints_where_the_heading_wording_changes_as_stored(env):
    # 改行と空白の並びは、台帳（stat_points.csv）には1つの空白で入る。行はその台帳の文字で出す
    joined_file_series(env, old="ストレスを感じる\n事柄  がある")
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0, r.output
    want = drift_line("2023", "ストレスを感じる 事柄 がある", NEW_WORDS)
    assert want in r.output and r.output.count("見出しの言い方が変わる境") == 1
    assert stats(env, "fetch").exit_code == 0
    stored = {x["period"]: x["src_label"] for x in read_point_rows(env.config)}
    assert want == drift_line("2023", stored["2022"], stored["2023"])


def test_check_prints_no_wording_change_line_for_a_joined_year(env):
    joined_file_series(env, JOIN)
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0, r.output
    assert "つないだ境（同じ問い）：2023" in r.output and "見出しの言い方が変わる境" not in r.output


def test_check_prints_the_wording_change_at_a_break_year(env):
    joined_file_series(env, breaks='[{"before": "2023", "note": "郵送に変わった"}]')
    r = stats(env, "fetch", "--check")
    assert r.exit_code == 0, r.output
    assert drift_line("2023", OLD_WORDS, NEW_WORDS) in r.output and "区切り 2 区間" in r.output


# --- 2回目の全体の見直し：5年ごとの調査（m14）・見出しの空白だけの変化（m3） --------------------

FIVE_YEARLY = [str(y) for y in range(1981, 2022, 5)]  # 1981・1986・…・2021 の 9 回


def _year_points(years, **kw):
    from koten.stats.series import Point

    return [
        Point("age_rate", y, "1", "", "", kw.get("label", ""), kw.get("unit", ""), "", "")
        for y in years
    ]


def test_a_survey_every_five_years_shows_only_the_missing_round():
    from koten.stats import report as rp

    s = parse_series([srow(period_kind="年度")])[0]
    pts = _year_points(FIVE_YEARLY)
    assert rp.missing_years(pts) == []
    head = rp.report_lines(s, pts, units=set(), diffs=[], changed=[])[0]
    assert "抜けた年 なし（5年ごとの調査）" in head
    # 1回抜けても刻みは 5 のまま（最大公約数）。抜けた回だけが出る（R2-20）
    gone = _year_points([y for y in FIVE_YEARLY if y != "2001"])
    assert survey_cycle(gone) == 5 and rp.missing_years(gone) == ["2001"]
    head = rp.report_lines(s, gone, units=set(), diffs=[], changed=[])[0]
    assert "抜けた年 2001（5年ごとの調査）" in head


@pytest.mark.parametrize(
    "years,want",
    [
        (["2019", "2021", "2022"], ["2020"]),  # 間がそろわない
        (["2019", "2021"], ["2020"]),  # 2 点だけでは、何年ごとの調査か分からない
        (["2019", "2020", "2021"], []),  # 毎年
    ],
)
def test_missing_years_outside_a_survey_cycle(years, want):
    from koten.stats import report as rp

    assert rp.missing_years(_year_points(years)) == want


def test_spacing_labels_lists_only_changes_of_spacing_and_width():
    from koten.stats import report as rp
    from koten.stats.series import Point

    def pts(*labels):
        return [Point("age_rate", y, "1", "", "0", lab, "", "", "")
                for y, lab in zip(("2021", "2022", "2023"), labels, strict=True)]  # fmt: skip

    old = pts("合計（％）", "合計（％）", "孤独")
    new = pts("合 計(%)", "合 計(%)", "孤立")
    assert rp.spacing_labels(old, new) == ["'合計（％）' → '合 計(%)'（2021・2022）"]
    assert rp.changed_labels(old, new) == ["'孤独' → '孤立'（2023）"]
    s = parse_series([srow(source_kind="estat_file")])[0]
    lines = rp.report_lines(s, new, units=set(), diffs=[], changed=[], lapsed=True,
                            spacing=rp.spacing_labels(old, new))  # fmt: skip
    want = "  見出しの空白・全角半角だけが変わった：'合計（％）' → '合 計(%)'（2021・2022）"
    assert want in lines
    assert lines[-1] == "  オーナーの確かめが外れる（数・名前・表の情報が前の確かめと違う）"


def test_unit_only_change_says_why_the_check_lapses():  # R2-20
    from koten.stats import report as rp

    s = parse_series([srow()])[0]
    old = _year_points(["2021", "2022"], unit="（単位：％）")
    new = _year_points(["2021", "2022"], unit="（単位：%）")
    got = rp.changed_units(old, new)
    assert got == ["'（単位：％）' → '（単位：%）'（2021・2022）"]
    lines = rp.report_lines(
        s, new, units=set(), diffs=[], changed=[], lapsed=True, units_changed=got
    )
    assert "  単位の文字だけが変わった：'（単位：％）' → '（単位：%）'（2021・2022）" in lines
    assert lines[-1].startswith("  オーナーの確かめが外れる")
    assert rp.changed_units(new, new) == []
    # 任せた確かめの行は、任せた確かめが外れると言う（オーナーの確かめとは言わない）
    deleg = parse_series([srow(checked_by=DELEGATED_CHECKER, checked_at="2026-12-11")])[0]
    lines = rp.report_lines(deleg, new, units=set(), diffs=[], changed=[], lapsed=True)
    assert lines[-1] == "  任せた確かめが外れる（数・名前・表の情報が前の確かめと違う）"


def test_fetch_says_when_only_the_unit_text_changed(env, monkeypatch):  # R2-20
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)
    env.state["values"] = [{**x, "@unit": "％"} for x in VALUES]  # 数は同じ。単位の文字だけ
    out = stats(env, "fetch", "--check", "--refresh").output
    assert "  単位の文字だけが変わった：" in out
    assert out.index("  単位の文字だけが変わった：") < out.index("  オーナーの確かめが外れる")


def test_fetch_explains_a_lapse_from_a_heading_that_only_changed_its_spacing(env):
    served_files(env)
    assert stats(env, "fetch").exit_code == 0
    rows = read_series_rows(env.config)
    pts = [p for p in parse_points(read_point_rows(env.config)) if p.series_id == "csv_rate"]
    for r in rows:
        if r["series_id"] == "csv_rate":
            sha = check_sha(parse_series([r])[0], pts, None)
            r.update(checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, rows)
    body = "表題,,,\n,2021年,2022年,2023年\n孤　独,39.5,40.0,40.1\n"
    env.state["files"]["000001"] = body.encode()
    r = stats(env, "fetch", "--refresh", "--series", "csv_rate")
    assert r.exit_code == 0, r.output
    # 区切りも数も変わらないが、オーナーの確かめは外れる。そのわけを出す（m3）
    want = "  見出しの空白・全角半角だけが変わった：'孤独' → '孤 独'（2021・2022・2023）"
    assert want in r.output
    assert "オーナーの確かめが外れる" in r.output and "見出しが変わった：" not in r.output
