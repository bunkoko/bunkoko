"""あらすじ・人物の状況の台帳（config/synopses.csv・config/scenes.csv）と SSD の表。

あらすじ（作品ごと）と人物の状況（候補の一節ごと）は、AI が下書きし、AI が判定し、オーナーが
スマホで確かめる（確かめをオーナーが任せた Claude がする行もある）。台帳は git の CSV。
読み込みは全部か何もしないか（1 行でも決まりに合わなければ全部を止める。short_lines.csv と同じ）。
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from koten.db import HUMAN_CHECKER
from koten.facts.store import text_sha
from koten.shortlines import DELEGATED_CHECKER

SYNOPSES_FILE = "synopses.csv"
SCENES_FILE = "scenes.csv"
SYNOPSIS_COLUMNS = (
    "synopsis_id",
    "work_id",
    "kind",
    "text_ja",
    "support",
    "evidence",
    "source_sha",
    "windows",
    "drafter",
    "judge",
    "status",
    "issues",
    "checked_by",
    "checked_at",
    "checked_sha",
    "note",
)
SCENE_COLUMNS = (
    "scene_id",
    "candidate_id",
    "work_id",
    "text_ja",
    "span",
    "span_sha",
    "support",
    "evidence",
    "drafter",
    "judge",
    "status",
    "issues",
    "checked_by",
    "checked_at",
    "checked_sha",
    "note",
)
STATUSES = ("draft", "ai_checked", "verified")
KINDS = ("synopsis", "about")
# 文の数の下・上、字数の上（下書きを作るときの決まり。読み込みでは見ないので、前の決まり
# （あらすじは 2〜4 文・200 字まで）で書いた行も使える）
LIMITS = {"synopsis": (2, 3, 120), "about": (2, 4, 150), "scene": (1, 2, 120)}
SAFETY = "安全："
OWNER_NOTE = "オーナー："
# オーナーが任せた Claude（確かめのページの任せた確かめ）の「違う」のひとことの頭
DELEGATED_NOTE = DELEGATED_CHECKER + "："
ISSUE_SEP = "；"  # CSV と SSD の issues のつなぎ（unsafe_story_works のテストと同じ）
CANON = "canon:"
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class StoryError(ValueError):
    pass


def synopsis_id(work_id: str) -> str:
    return "SY-" + work_id.replace(":", "-")


def scene_id(candidate_id: str) -> str:
    return "SC-" + re.sub(r"[:#/]", "-", candidate_id)


@dataclass(frozen=True)
class StoryRow:
    row_id: str
    part: str  # synopsis / scene
    work_id: str
    candidate_id: str  # synopsis は ""
    kind: str  # synopsis / about / scene
    text_ja: str
    support: list[list[int]]
    evidence: list[list[str]]
    source_sha: str  # scene は span_sha
    span: str  # synopsis は ""
    windows: int  # scene は 1
    drafter: str
    judge: str
    status: str
    issues: list[str]
    checked_by: str
    checked_at: str
    checked_sha: str
    note: str

    @property
    def text_sha(self) -> str:
        return text_sha(self.text_ja)

    @property
    def state(self) -> str:
        """verified でも、確かめた人（オーナーか、オーナーが任せた Claude）の印が無い・
        確かめたあとで文が変わった行は ai_checked（確かめ直し）。ほかは status。"""
        if self.status == "verified" and not (
            self.checked_by in (HUMAN_CHECKER, DELEGATED_CHECKER)
            and self.checked_sha == self.text_sha
        ):
            return "ai_checked"
        return self.status

    @property
    def unsafe(self) -> bool:
        return any(i.startswith(SAFETY) for i in self.issues)

    @property
    def usable(self) -> bool:
        return self.state in ("ai_checked", "verified") and not self.unsafe

    @property
    def owner_ok(self) -> bool:
        """state が verified（オーナーか、オーナーが任せた Claude が確かめて、文が変わっていない）。
        名前は「オーナー」だが、任せた Claude の確かめも含む（2026-12-10 オーナーの決め）。"""
        return self.state == "verified"

    @property
    def empty(self) -> bool:
        return self.text_ja == ""


def _split_issues(cell: str) -> list[str]:
    return [i.strip() for i in cell.split(ISSUE_SEP) if i.strip()]


def _json_list(cell: str, *, inner_int: bool) -> list[list] | None:
    """「並びの並び」の JSON。形が違えば None。"""
    try:
        v = json.loads(cell) if cell else []
    except ValueError:
        return None
    if not isinstance(v, list) or not all(isinstance(x, list) for x in v):
        return None
    want = int if inner_int else str
    for x in v:
        for y in x:
            if isinstance(y, bool) or not isinstance(y, want):
                return None
    return v


def _row_problems(part: str, v: Mapping[str, str]) -> tuple[StoryRow | None, list[str]]:
    from koten.script.gates import split_sentences  # data → ledger → gates → data の輪を避ける

    problems: list[str] = []
    synopsis = part == "synopsis"
    row_id = v["synopsis_id" if synopsis else "scene_id"]
    work_id = v["work_id"]
    cand = "" if synopsis else v["candidate_id"]
    if row_id != (synopsis_id(work_id) if synopsis else scene_id(cand)):
        want = synopsis_id(work_id) if synopsis else scene_id(cand)
        problems.append(f"ID が {want} と違う")
    kind = v["kind"] if synopsis else "scene"
    if synopsis and kind not in KINDS:
        problems.append(f"kind は {'・'.join(KINDS)} のどれか")
    if v["status"] not in STATUSES:
        problems.append(f"status は {'・'.join(STATUSES)} のどれか")
    text = v["text_ja"]
    n = len(split_sentences(text)) if text else 0
    support = _json_list(v["support"], inner_int=True)
    evidence = _json_list(v["evidence"], inner_int=False)
    for name, val in (("support", support), ("evidence", evidence)):
        if val is None:
            problems.append(f"{name} は JSON の並びの並び")
        elif len(val) != n:
            problems.append(f"{name} の長さ（{len(val)}）が文の数（{n}）と違う")
    windows = 1
    if synopsis:
        try:
            windows = int(v["windows"])
        except ValueError:
            problems.append("windows は整数")
            windows = 0
    if v["status"] == "verified":
        if v["checked_by"] not in (HUMAN_CHECKER, DELEGATED_CHECKER):
            problems.append(
                f"verified は checked_by が「{HUMAN_CHECKER}」か「{DELEGATED_CHECKER}」"
            )
        if not DATE.match(v["checked_at"]) or not _is_date(v["checked_at"]):
            problems.append("verified は checked_at が日付（YYYY-MM-DD）")
    if v["status"] != "draft" and not text and not cand.startswith(CANON):
        problems.append("text_ja が空（古典の一節の人物の状況だけ空にしてよい）")
    if problems:
        return None, problems
    row = StoryRow(
        row_id=row_id,
        part=part,
        work_id=work_id,
        candidate_id=cand,
        kind=kind,
        text_ja=text,
        support=support or [],
        evidence=evidence or [],
        source_sha=v["source_sha" if synopsis else "span_sha"],
        span="" if synopsis else v["span"],
        windows=windows,
        drafter=v["drafter"],
        judge=v["judge"],
        status=v["status"],
        issues=_split_issues(v["issues"]),
        checked_by=v["checked_by"],
        checked_at=v["checked_at"],
        checked_sha=v["checked_sha"],
        note=v["note"],
    )
    return row, []


def _is_date(s: str) -> bool:
    try:
        date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _read(config_dir: Path, part: str) -> dict[str, StoryRow]:
    name, columns = (
        (SYNOPSES_FILE, SYNOPSIS_COLUMNS) if part == "synopsis" else (SCENES_FILE, SCENE_COLUMNS)
    )
    path = config_dir / name
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != columns:
            raise StoryError(f"{name} の列は {','.join(columns)} にしてください")
        rows = list(reader)
    out: dict[str, StoryRow] = {}
    problems: list[str] = []
    for line, r in enumerate(rows, start=2):
        v = {c: (r.get(c) or "").strip() for c in columns}
        if not any(v.values()):
            continue
        rid = v[columns[0]]
        row, probs = _row_problems(part, v)
        problems += [f"{name} {line}行目（{rid}）：{p}" for p in probs]
        if rid in out:
            problems.append(f"{name} {line}行目（{rid}）：ID が重複している")
        if row is not None:
            out[rid] = row
    if problems:
        raise StoryError("\n".join(problems))
    return out


def read_synopses(config_dir: Path) -> dict[str, StoryRow]:
    return _read(config_dir, "synopsis")


def read_scenes(config_dir: Path) -> dict[str, StoryRow]:
    return _read(config_dir, "scene")


def write_story(config_dir: Path, part: str, rows: Mapping[str, StoryRow]) -> None:
    """ID の順に書く（一時ファイルに書いてから置き換える）。"""
    synopsis = part == "synopsis"
    name, columns = (SYNOPSES_FILE, SYNOPSIS_COLUMNS) if synopsis else (SCENES_FILE, SCENE_COLUMNS)
    path = config_dir / name
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        # 改行は LF（リポジトリの台帳と同じ。check.py の _csv_text と同じ）
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columns)
        for rid in sorted(rows):
            r = rows[rid]
            cells = {
                columns[0]: r.row_id,
                "work_id": r.work_id,
                "candidate_id": r.candidate_id,
                "kind": r.kind,
                "text_ja": r.text_ja,
                "span": r.span,
                "span_sha": r.source_sha,
                "source_sha": r.source_sha,
                "windows": str(r.windows),
                "support": json.dumps(r.support, ensure_ascii=False),
                "evidence": json.dumps(r.evidence, ensure_ascii=False),
                "drafter": r.drafter,
                "judge": r.judge,
                "status": r.status,
                "issues": ISSUE_SEP.join(r.issues),
                "checked_by": r.checked_by,
                "checked_at": r.checked_at,
                "checked_sha": r.checked_sha,
                "note": r.note,
            }
            w.writerow([cells[c] for c in columns])
    os.replace(tmp, path)


_COMMON = (
    "text_ja TEXT NOT NULL, support TEXT NOT NULL, evidence TEXT NOT NULL, "
    "drafter TEXT NOT NULL, judge TEXT NOT NULL, status TEXT NOT NULL, issues TEXT NOT NULL, "
    "checked_by TEXT NOT NULL, checked_at TEXT NOT NULL, checked_sha TEXT NOT NULL, "
    "note TEXT NOT NULL, text_sha TEXT NOT NULL"
)
SCHEMA = f"""
CREATE TABLE synopses (
    synopsis_id TEXT PRIMARY KEY, work_id TEXT NOT NULL, kind TEXT NOT NULL,
    source_sha TEXT NOT NULL, windows INTEGER NOT NULL, {_COMMON}
);
CREATE INDEX idx_synopses_work ON synopses(work_id);
CREATE TABLE scenes (
    scene_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, work_id TEXT NOT NULL,
    span TEXT NOT NULL, span_sha TEXT NOT NULL, {_COMMON}
);
"""
_TABLES = {"synopsis": "synopses", "scene": "scenes"}


def build_story(conn: sqlite3.Connection, config_dir: Path) -> tuple[int, int]:
    """台帳から SSD の synopses・scenes を作り直す（draft と安全の行も含めて全部）。"""
    synopses = read_synopses(config_dir)
    scenes = read_scenes(config_dir)

    def common(r: StoryRow) -> list:
        return [
            r.text_ja,
            json.dumps(r.support, ensure_ascii=False),
            json.dumps(r.evidence, ensure_ascii=False),
            r.drafter,
            r.judge,
            r.status,
            ISSUE_SEP.join(r.issues),
            r.checked_by,
            r.checked_at,
            r.checked_sha,
            r.note,
            r.text_sha,
        ]

    with conn:
        conn.execute("DROP TABLE IF EXISTS synopses")
        conn.execute("DROP TABLE IF EXISTS scenes")
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO synopses VALUES (?,?,?,?,?" + ",?" * 12 + ")",
            [
                [r.row_id, r.work_id, r.kind, r.source_sha, r.windows, *common(r)]
                for r in synopses.values()
            ],
        )
        conn.executemany(
            "INSERT INTO scenes VALUES (?,?,?,?,?" + ",?" * 12 + ")",
            [
                [r.row_id, r.candidate_id, r.work_id, r.span, r.source_sha, *common(r)]
                for r in scenes.values()
            ],
        )
    return len(synopses), len(scenes)


def _from_db(part: str, r: sqlite3.Row) -> StoryRow:
    synopsis = part == "synopsis"
    return StoryRow(
        row_id=r["synopsis_id" if synopsis else "scene_id"],
        part=part,
        work_id=r["work_id"],
        candidate_id="" if synopsis else r["candidate_id"],
        kind=r["kind"] if synopsis else "scene",
        text_ja=r["text_ja"],
        support=json.loads(r["support"]),
        evidence=json.loads(r["evidence"]),
        source_sha=r["source_sha" if synopsis else "span_sha"],
        span="" if synopsis else r["span"],
        windows=r["windows"] if synopsis else 1,
        drafter=r["drafter"],
        judge=r["judge"],
        status=r["status"],
        issues=_split_issues(r["issues"]),
        checked_by=r["checked_by"],
        checked_at=r["checked_at"],
        checked_sha=r["checked_sha"],
        note=r["note"],
    )


def load_story(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, StoryRow]:
    """ID（SY-… か SC-…）で、SSD の両方の表から引く。表が無ければ {}。"""
    want = list(dict.fromkeys(ids))
    if not want:
        return {}
    conn.row_factory = sqlite3.Row
    out: dict[str, StoryRow] = {}
    marks = ",".join("?" for _ in want)
    for part, table in _TABLES.items():
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone():
            continue
        col = "synopsis_id" if part == "synopsis" else "scene_id"
        for r in conn.execute(f"SELECT * FROM {table} WHERE {col} IN ({marks})", want):
            out[r[col]] = _from_db(part, r)
    return out
