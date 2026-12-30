"""「なぜ」の回の流れ（docs/why_flow.md）：台本のファイルを確かめ（check）、回にする（build）。

確かめ（check）は、config の台帳だけから、一時のデータベースを作ってする。HDD も Mac の
データベースも要らないので、クラウドでも Mac でも同じ答えになる。
回にする（build）のは、検査の問題が無く、オーナーの返事（題名・提案・昔の人の言葉）がそろい、いまの
文への AI の判定（koten.why.judge）が通っているときだけ。
"""

from __future__ import annotations

import csv
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.db import connect, load_series, load_stats
from koten.facts.store import insert_facts, read_curated
from koten.findings import build_findings, read_findings
from koten.plan.targets import read_targets
from koten.sayings import read_sayings
from koten.script import gates
from koten.script.data import EpisodeData
from koten.script.run import (
    ScriptResult,
    _early_gates,
    _finish,
    _save,
    facts_record,
    findings_record,
)
from koten.script.writer import ScriptConfig
from koten.stats.series import meta_dir_for, read_series_rows
from koten.why.build import make_plan, make_script, save_plan, why_sha
from koten.why.checks import script_issues, waiting
from koten.why.source import Why, WhyError, parse_why, why_path, whys_dir

if TYPE_CHECKING:
    from koten.why.judge import Verdict

LEDGERS = "uv run koten db init && uv run koten findings build && uv run koten facts build"


@dataclass
class Checked:
    """確かめの答え。本文の無いファイル（題名を選んでもらう段）は、script も data も無い。"""

    why: Why
    sha: str
    problems: list[str] = field(default_factory=list)  # 直すこと
    waiting: list[str] = field(default_factory=list)  # オーナーの返事を待つこと
    script: dict[str, Any] | None = None
    data: EpisodeData | None = None
    excerpt: str = ""  # 昔の人の文の抜き書き
    ledger: dict[str, str] = field(default_factory=dict)  # 統計・系列の ID → 台帳の場所と注


def excerpt_of(why: Why, config_dir: Path) -> str:
    """昔の人の文の抜き書き（config/whys/（words のファイル））。書いていなければ空。"""
    if not why.words:
        return ""
    path = whys_dir(config_dir) / Path(why.words).name
    if not path.exists():
        raise WhyError(f"{why.name}：昔の人の文の抜き書き {path} がありません")
    return path.read_text("utf-8")


def _ledger_db(folder: Path, why: Why, config_dir: Path) -> sqlite3.Connection:
    """config の台帳（統計・系列・研究・確かめた事実）だけを入れた、一時のデータベース。悩みは、
    文の代わりに回の問いを入れた行を 1 つ作る（本物の悩みの文は Mac のデータベースにある）。"""
    conn = connect(folder)
    load_stats(conn, config_dir / "stats.csv")
    load_series(conn, config_dir, meta_dir_for(config_dir))
    build_findings(conn, read_findings(config_dir))
    with conn:
        insert_facts(conn, *read_curated(config_dir, None))
        conn.execute(
            "INSERT INTO worries(worry_id, text_raw, text_general, source_type, status) "
            "VALUES (?, ?, ?, 'manual', 'active')",
            (why.worry, why.question, why.question),
        )
    return conn


def _ledger_notes(config_dir: Path) -> dict[str, str]:
    """統計・系列の ID → 台帳の「どこに書いてあるか」と注（データベースに無い欄）。"""
    with (config_dir / "stats.csv").open(encoding="utf-8", newline="") as f:
        rows = [(r["stat_id"], r) for r in csv.DictReader(f)]
    rows += [(r["series_id"], r) for r in read_series_rows(config_dir)]
    return {k: f"{r.get('where') or ''}\n{r.get('note') or ''}" for k, r in rows}


def _all_sayings(data: EpisodeData, config_dir: Path) -> None:
    """昔の人の言葉は、オーナーの返事がまだの行も入れて確かめる（返事は waiting で待つ）。"""
    ids = [i for c in data.plan["chapters"] for i in c["saying_ids"]]
    keys = [t.target_id for t in read_targets(config_dir).targets]
    rows = {m.saying_id: m for m in read_sayings(config_dir, target_ids=keys)} if ids else {}
    data.sayings = {i: rows[i] for i in ids if i in rows}


def check(
    config_dir: Path, name: str, cfg: ScriptConfig, *, now: datetime | None = None
) -> Checked:
    """台本のファイルを確かめる。"""
    path = why_path(config_dir, name)
    if not path.exists():
        raise WhyError(f"{path} がありません")
    text = path.read_text("utf-8")
    why = parse_why(name, text)
    out = Checked(why, why_sha(text))
    if not why.chapters:
        out.waiting = waiting(why)
        return out
    now = now or datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix="koten-why-") as tmp:
        conn = _ledger_db(Path(tmp), why, config_dir)
        try:
            plan = make_plan(why, conn, config_dir, sha=out.sha, now=now)
            data = EpisodeData.load(conn, Path(tmp), save_plan(conn, plan, now), config_dir)
        finally:
            conn.close()
    _all_sayings(data, config_dir)
    out.data = data
    out.script = make_script(why, data, cfg.chars_per_min)
    out.excerpt = excerpt_of(why, config_dir)
    out.ledger = _ledger_notes(config_dir)
    out.problems = script_issues(why, data, out.script, cfg, excerpt=out.excerpt, ledger=out.ledger)
    out.waiting = waiting(why, data)
    return out


def build(
    conn: sqlite3.Connection,
    ssd_root: Path,
    config_dir: Path,
    name: str,
    cfg: ScriptConfig,
    categories: dict[str, list[str]],
    judged: Callable[[Checked], Verdict],
    *,
    log: Callable[[str], None] = lambda _: None,
    now: datetime | None = None,
) -> ScriptResult:
    """台本のファイルを回にする（同じ「なぜ」の、まだ承認していない回があれば作り直す）。

    judged は、いまの文への判定を読む関数（koten.why.judge.verdict）。どれか 1 つでも足りなければ、
    データベースを変えずに WhyError。"""
    now = now or datetime.now(UTC)
    got = check(config_dir, name, cfg, now=now)
    if got.script is None:
        raise WhyError(f"{name}：まだ本文が無い（{'／'.join(got.waiting) or '本文を書く'}）")
    told = judged(got)
    stops = [*(f"直す：{x}" for x in got.problems), *(f"返事を待つ：{x}" for x in got.waiting)]
    stops += [f"判定：{x}" for x in told.must]
    if stops:
        raise WhyError(f"{name} はまだ回にできません：\n" + "\n".join(f"- {x}" for x in stops))
    plan = make_plan(got.why, conn, config_dir, sha=got.sha, now=now)
    old = [k for k in ("stats", "facts", "findings") if plan[k] != got.data.plan[k]]
    if old:
        raise WhyError(f"データベースの台帳が、config の台帳より古い（{LEDGERS}）")
    episode_id = save_plan(conn, plan, now)
    data = EpisodeData.load(conn, ssd_root, episode_id, config_dir)
    script = make_script(got.why, data, cfg.chars_per_min)
    verification: dict[str, Any] = {
        "created_at": now.isoformat(timespec="seconds"),
        "why": {"name": name, "sha": got.sha},
        "judge": told.record.get("judge") or "",
    }
    if msg := _early_gates(conn, data, categories, verification, 0, 0):
        return _save(conn, episode_id, "error", msg, False, None, verification, log)
    verification["G1"] = gates._gate([])  # 検査（koten.why.checks）と
    verification["G3"] = gates._gate([], **told.record)  # 判定（koten.why.judge）を通った
    review, errors = _finish(
        script,
        data,
        gates.resolver_for(data, script),
        cfg,
        verification,
        viewing=[f"判定役：{x}" for x in told.notes],  # 直したほうがよい所（止めない）
        length_notes=[],
        records={"facts": facts_record, "findings": findings_record},
    )
    if errors:
        msg = f"スキーマ：{'、'.join(errors)[:300]}"
        return _save(conn, episode_id, "error", msg, review, None, verification, log)
    msg = gates.summarize(verification)
    return _save(conn, episode_id, "script_done", msg, review, script, verification, log)
