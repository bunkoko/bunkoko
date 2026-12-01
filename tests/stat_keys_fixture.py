"""統計の記号のテスト用：stats.csv の1行と、ファイルの系列（estat_file）を SSD に入れた
試しの DB。

tests/test_stat_keys.py の kdb が使い、段2 のほかの task のテストも import する。系列・点・
表の情報を足すときは rewrite の extra_series・extra_points・metas を使う（この file は
書き換えない）。系列と数は試しのもの（実の台帳の数ではない）。
"""

from __future__ import annotations

import csv
import json
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from koten.config import load_settings
from koten.db import AI_CHECKER, HUMAN_CHECKER, connect, load_series, load_stats
from koten.script.placeholders import format_stat
from koten.stats.keys import resolve_key
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    check_sha,
    load_meta,
    meta_dir_for,
    parse_points,
    parse_series,
    read_point_rows,
    read_series_rows,
    to_decimal,
)

THEMES = ("仕事の量", "時間・忙しさ")
# tests/test_sources.py の FILE_SELECTOR と同じ形（ファイルの系列の部分が1つ）
FILE_SELECTOR = {
    "parts": [
        {
            "statInfId": "000031000001",
            "fileKind": "0",
            "sheet": "表1",
            "values": "D12:F12",
            "periods_cells": "D5:F5",
            "label_cells": ["A12"],
            "unit_cell": "B3",
        }
    ]
}
BREAK_NOTE = "調べ方が変わった"  # rewrite の breaks に年だけを書いたときの note
OLD_STAT = {
    "stat_id": "old_stat",
    "theme": "仕事の量",
    "label": "仕事の量を挙げた人の割合",
    "value": "39.5",
    "unit": "%",
    "survey": "労働安全衛生調査",
    "year": "2025",
    "url": "https://www.mhlw.go.jp/toukei/list/49-23.html",
}
# 書かない欄は series_row の既定（AI が確かめたファイルの系列・年・テーマは仕事の量）
SERIES = [
    {
        "series_id": "work_rate",
        "label": "就業している人の割合",
        "unit": "％",
        "survey": "労働力調査",
        "publisher": "総務省統計局",
        "breaks": [{"before": "2019", "note": BREAK_NOTE}],
        "latest_known": "2024",
    },
    {
        "series_id": "hours_fy",
        "themes": "時間・忙しさ",
        "label": "1日に仕事をした時間の平均",
        "unit": "分",
        "survey": "社会・人口統計体系",
        "publisher": "総務省統計局",
        "period_kind": "年度",
    },
    {
        "series_id": "idx",
        "themes": "時間・忙しさ",
        "label": "所定外労働時間の指数",
        "unit": "指数（2020年平均＝100）",
        "survey": "毎月勤労統計調査",
        "publisher": "厚生労働省",
    },
    {
        "series_id": "people",
        "themes": "仕事の量;時間・忙しさ",
        "label": "週60時間以上働いた人の数（年平均）",
        "unit": "万人",
        "survey": "労働力調査",
        "publisher": "総務省統計局",
    },
    {
        # オーナーの行。checked_sha は rewrite が今の点の check_sha を入れる
        "series_id": "trend_rate",
        "label": "仕事が多すぎると感じる人の割合",
        "unit": "%",
        "survey": "就労条件総合調査",
        "publisher": "厚生労働省",
        "trend": "増加",
        "trend_from": "2016",
        "trend_to": "2018",
        "trend_note": "2016年から2018年まで、同じ調査・同じ問いで毎年増えた",
        "checked_by": HUMAN_CHECKER,
    },
]
# (series_id, 年, 文字)。数として読めない文字は印（mark）
POINTS = [
    ("work_rate", "2014", "9.8"),
    ("work_rate", "2016", "10.1"),
    ("work_rate", "2019", "11.0"),
    ("work_rate", "2020", "11"),
    ("work_rate", "2021", "…"),
    ("work_rate", "2024", "12.5"),
    ("hours_fy", "1986", "444"),
    ("hours_fy", "2021", "387"),
    ("idx", "2018", "96.6"),
    ("idx", "2025", "106.8"),
    ("people", "2018", "1,398"),
    ("people", "2025", "253"),
    ("trend_rate", "2015", "1"),
    ("trend_rate", "2016", "2"),
    ("trend_rate", "2017", "3"),
    ("trend_rate", "2018", "4"),
]


def series_row(**cells: Any) -> dict[str, str]:
    """台帳（stat_series.csv）の1行。書かない欄は既定の値。dict・list の欄は JSON にし、
    themes の並びは ; でつなぐ。"""
    row: dict[str, Any] = dict.fromkeys(SERIES_COLUMNS, "")
    row.update(
        themes="仕事の量",
        source_kind="estat_file",
        period_kind="年",
        selector=FILE_SELECTOR,
        table_title="表1",
        url="https://www.e-stat.go.jp/stat-search/files?toukei=00000000",
        checked_by=AI_CHECKER,
        checked_at="2026-11-29",
    )
    row.update(cells)
    if isinstance(row["themes"], (list, tuple)):
        row["themes"] = ";".join(row["themes"])
    return {
        k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
        for k, v in row.items()
    }


def _value_cells(text: str) -> dict[str, str]:
    """数として読めれば value、読めなければ印（mark）にする（e-Stat の読み取りと同じ分け方）。"""
    if to_decimal(text) is not None:
        return {"value": text, "mark": ""}
    return {"value": "", "mark": text}


def point_row(series_id: str, period: str, text: str) -> dict[str, str]:
    """点（stat_points.csv）の1行。ファイルの1つ目の部分の点（part 0・見出し「計」）。"""
    row = dict.fromkeys(POINTS_COLUMNS, "")
    row.update(series_id=series_id, period=period, part="0", src_label="計")
    row.update(_value_cells(text))
    return row


def _write_csv(path: Path, columns: Iterable[str], rows: Iterable[Mapping[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(columns), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def build_kdb(settings_file: Path, tmp_path: Path) -> SimpleNamespace:
    """settings の SSD に、OLD_STAT（stats.csv）と SERIES・POINTS（系列の台帳）を入れる。

    tmp_path / "kdb" / "config" に台帳を書く（表の情報は meta_dir_for のとおり
    tmp_path / "kdb" / "docs" / "estat"）。返すのは SimpleNamespace(conn, ssd, config)。"""
    ssd = load_settings(settings_file).ssd_root
    config = tmp_path / "kdb" / "config"
    config.mkdir(parents=True)
    (config / "themes.yaml").write_text(
        "themes:\n" + "".join(f"  - {t}\n" for t in THEMES), encoding="utf-8"
    )
    # load_blocked_keywords は data["categories"] を引くので、空のファイルでは load_series が落ちる
    (config / "blocked_keywords.yaml").write_text("categories: {}\n", encoding="utf-8")
    _write_csv(config / "stats.csv", OLD_STAT, [OLD_STAT])
    _write_csv(config / SERIES_FILE, SERIES_COLUMNS, [])
    _write_csv(config / POINTS_FILE, POINTS_COLUMNS, [])
    kdb = SimpleNamespace(conn=connect(ssd), ssd=ssd, config=config)
    load_stats(kdb.conn, config / "stats.csv")
    rewrite(kdb, extra_series=SERIES, extra_points=POINTS)
    return kdb


def rewrite(
    kdb: SimpleNamespace,
    *,
    value: Mapping[tuple[str, str], str] | None = None,
    held: str | Iterable[str] | None = None,
    latest_known: Mapping[str, str] | None = None,
    breaks: Mapping[str, Iterable[str | Mapping[str, str]]] | None = None,
    extra_series: Iterable[Mapping[str, Any]] = (),
    extra_points: Iterable[tuple[str, str, str] | Mapping[str, str]] = (),
    metas: Mapping[str, dict] | None = None,
) -> None:
    """台帳の CSV を書き直して、SSD に読み直す（load_series）。

    - value：{(series_id, 年): 文字}。今ある点の数を変える（数として読めなければ印）
    - held：保留にする系列の ID（1つか並び）
    - latest_known：{series_id: 年}
    - breaks：{series_id: [年 か {"before": …, "note": …}]}。その系列の区切りを置き換える
      （年だけなら note は BREAK_NOTE）
    - extra_series：足す系列の行（series_row の欄。同じ series_id の行は置き換える）
    - extra_points：足す点（(series_id, 年, 文字) か、点の行の dict。同じ年の点は置き換える）
    - metas：{series_id: 表の情報}。docs/estat/<series_id>.json に書く（estat_api の系列に要る）

    オーナーの行で checked_sha が空なら、そのときの点（と表の情報）の check_sha を入れる。
    あとで数を変えれば、決まりどおりオーナーの確かめが外れる。"""
    meta_dir = meta_dir_for(kdb.config)
    for sid, meta in (metas or {}).items():
        meta_dir.mkdir(parents=True, exist_ok=True)
        (meta_dir / f"{sid}.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
    series = {r["series_id"]: r for r in read_series_rows(kdb.config)}
    for cells in extra_series:
        row = series_row(**cells)
        series[row["series_id"]] = row
    points = {(r["series_id"], r["period"]): r for r in read_point_rows(kdb.config)}
    for p in extra_points:
        if isinstance(p, Mapping):
            row = {**dict.fromkeys(POINTS_COLUMNS, ""), **p}
        else:
            row = point_row(*p)
        points[(row["series_id"], row["period"])] = row
    for at, text in (value or {}).items():
        points[at] = {**points[at], **_value_cells(text)}
    for sid in [held] if isinstance(held, str) else held or ():
        series[sid]["status"] = "保留"
    for sid, year in (latest_known or {}).items():
        series[sid]["latest_known"] = year
    for sid, items in (breaks or {}).items():
        cells = [b if isinstance(b, Mapping) else {"before": b, "note": BREAK_NOTE} for b in items]
        series[sid]["breaks"] = json.dumps([dict(b) for b in cells], ensure_ascii=False)
    for row in series.values():
        if row["checked_by"] == HUMAN_CHECKER and not row["checked_sha"]:
            s = parse_series([row])[0]
            pts = parse_points([p for p in points.values() if p["series_id"] == s.series_id])
            meta = load_meta(meta_dir, s.series_id) if s.source_kind == "estat_api" else None
            row["checked_sha"] = check_sha(s, pts, meta)
    _write_csv(kdb.config / SERIES_FILE, SERIES_COLUMNS, series.values())
    _write_csv(kdb.config / POINTS_FILE, POINTS_COLUMNS, points.values())
    load_series(kdb.conn, kdb.config, meta_dir)


def say(conn: sqlite3.Connection, key: str) -> str:
    """記号の答えの文（resolve_key の答えを format_stat）。読めない記号は、その問題の文で落とす。"""
    d, why = resolve_key(conn, key)
    if d is None:
        raise AssertionError(f"{key}：{why}")
    return format_stat(d)
