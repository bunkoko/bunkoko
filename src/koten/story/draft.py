"""koten story draft：回の物語の章のあらすじ・人物の状況を、1 行ずつ作って台帳に書く（Mac だけ。
HDD の本文を読む）。

行ごとに材料 → 下書き → コードの確かめ → 判定役（story/flow.py）。台帳は 1 行作るたびに書く
（あとの行の失敗で、使った利用枠を捨てない）。verified（オーナーか任せた Claude が確かめた）行で
本文の指紋が同じものは作り直さない（ほかの回でも使う）。

「安全：」の問題のある行は、--redo のときだけ作り直す（ほかのときは、そのまま残して安全の理由で
使えない行として知らせる）。作り直しても、前の行の「安全：」の問題はみな残す（人や確かめ役が
本文で確かめた理由を、AI の新しい下書きで黙って消さない）。外すのは、人が台帳の issues から
消したときだけ。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from koten.llm import ChatLLM
from koten.parquet import data_files, read_rows
from koten.plan.planner import refresh_story, story_ids_for
from koten.plan.targets import person_names
from koten.script.data import load_candidates
from koten.story.flow import Drafted, StoryFlowConfig, StoryLLMError, draft_row
from koten.story.ledger import (
    CANON,
    DELEGATED_NOTE,
    OWNER_NOTE,
    SAFETY,
    StoryError,
    StoryRow,
    build_story,
    read_scenes,
    read_synopses,
    scene_id,
    synopsis_id,
    write_story,
)
from koten.story.material import (
    MaterialError,
    StoryMaterial,
    canon_material,
    scene_material,
    synopsis_material,
)
from koten.worries.master import load_blocked_keywords

REFRESH_STATES = ("planned", "error")


@dataclass
class DraftReport:
    made: list[str] = field(default_factory=list)  # ai_checked になった行
    left: list[str] = field(default_factory=list)  # draft のまま。「{ID}（{問題}）」
    kept: list[str] = field(default_factory=list)  # すでに良い行（作らない）
    failed: list[str] = field(default_factory=list)  # AI・材料の失敗。「{ID}：{理由}」
    unsafe_works: list[str] = field(default_factory=list)
    plan_refreshed: bool = False
    notes: list[str] = field(default_factory=list)


def rows_to_make(
    ids: Sequence[str],
    ledger: Mapping[str, StoryRow],
    materials: Mapping[str, StoryMaterial],
    *,
    redo: bool,
) -> list[str]:
    """作る行：行が無い・draft・材料の指紋が変わった・redo のどれか。
    verified で指紋が同じ行は作らない。「安全：」の問題のある行は、redo のときだけ作る
    （draft でも、材料の指紋が変わっても作らない。安全の理由は本文のその場所のことなので）。"""
    out = []
    for rid in ids:
        row = ledger.get(rid)
        m = materials[rid]
        if redo or row is None:
            out.append(rid)
        elif not row.unsafe and (row.status == "draft" or m.source_sha != row.source_sha):
            out.append(rid)
    return out


def _safety(row: StoryRow) -> list[str]:
    return [i for i in row.issues if i.startswith(SAFETY)]


def reset_story(config_dir: Path, work_ids: Collection[str], *, day: str) -> list[str]:
    """本文が変わった作品のあらすじ・人物の状況の行を draft に戻す（確かめた人・日・指紋を空に）。
    オーナーと、オーナーが任せた Claude のひとこと（note）は消さない。返すのは戻した ID。"""
    back: list[str] = []
    for part, read in (("synopsis", read_synopses), ("scene", read_scenes)):
        rows = read(config_dir)
        changed = False
        for rid, r in list(rows.items()):
            if r.work_id not in work_ids or r.status == "draft":
                continue
            keep = r.note.startswith((OWNER_NOTE, DELEGATED_NOTE))
            note = r.note if keep else f"本文が変わった（{day}）"
            rows[rid] = replace(
                r, status="draft", checked_by="", checked_at="", checked_sha="", note=note
            )
            back.append(rid)
            changed = True
        if changed:
            write_story(config_dir, part, rows)
    return back


def _works(hdd_root: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in data_files(hdd_root / "clean", "*/works.parquet"):
        out.update({w["work_id"]: w for w in read_rows(p)})
    return out


def _titled(row: Mapping[str, Any], title: str) -> dict[str, Any]:
    """候補・作品の組に題名を足す（候補の表には題名が無い。下書き役に題名を渡す）。"""
    return {**row, "title": title or row.get("title") or ""}


def _story_pick(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    ch = next((c for c in plan.get("chapters") or [] if c["role"] == "story"), None)
    if ch is None or not ch.get("candidate_ids"):
        raise StoryError("この回の企画に物語の章がありません")
    cid = ch["candidate_ids"][0]
    pick = next((s for s in plan.get("selection") or [] if s["candidate_id"] == cid), None)
    if pick is None:
        raise StoryError(f"企画の selection に {cid} がありません")
    return ch, pick


def _material(
    conn: sqlite3.Connection,
    hdd_root: Path,
    cand: Mapping[str, Any],
    rid: str,
    cfg: StoryFlowConfig,
    works: Mapping[str, Mapping[str, Any]],
    title: str,
) -> StoryMaterial:
    work_id = cand["work_id"]
    scene = rid.startswith("SC-")
    c = _titled(cand, title)
    if work_id.startswith(CANON):
        return canon_material(conn, c, part="scene" if scene else "synopsis")
    if scene:
        return scene_material(hdd_root, c, before=cfg.scene_before, after=cfg.scene_after)
    if work_id not in works:
        raise MaterialError(f"作品 {work_id} の書誌が HDD に無い（koten ingest aozora）")
    return synopsis_material(hdd_root, _titled(works[work_id], title), limit=cfg.window_chars)


def _owner_feedback(row: StoryRow | None) -> list[str]:
    """確かめのページの「違う」のひとこと（オーナーか、オーナーが任せた Claude）を、
    書き直しに渡す。"""
    if row is None:
        return []
    if row.note.startswith(OWNER_NOTE):
        return [f"オーナーのひとこと：{row.note[len(OWNER_NOTE) :]}"]
    if row.note.startswith(DELEGATED_NOTE):
        return [f"確かめ役のひとこと：{row.note[len(DELEGATED_NOTE) :]}"]
    return []


def _read_before(m: StoryMaterial, synopses: Mapping[str, StoryRow]) -> str:
    """人物の状況のすぐ前に読むあらすじの文。台本で使えない行（読まれない文）は渡さない。"""
    row = synopses.get(synopsis_id(m.work_id)) if m.part == "scene" else None
    return row.text_ja if row is not None and row.usable else ""


def _read_together(
    made: Sequence[str], sc_id: str, ledger: Mapping[str, Mapping[str, StoryRow]]
) -> list[str]:
    """あらすじを作り、すぐあとに読む人物の状況を作らなかったときの知らせ。人物の状況は、前の
    あらすじの続きとして書いてあるので、続けて読んで確かめてもらう。"""
    scene = ledger["scene"].get(sc_id)
    if scene is None or not scene.text_ja or sc_id in made:
        return []
    return [
        f"あらすじ {i} が新しくなった。人物の状況 {sc_id} と続けて読み、つながらなければ "
        f"--redo --id {sc_id} で作り直す"
        for i in made
        if i in ledger["synopsis"] and ledger["synopsis"][i].kind == "synopsis"
    ]


def _kept_safety(d: Drafted, prior: StoryRow | None) -> list[str]:
    """前の行の「安全：」の問題のうち、新しい下書きの問題に無いもの（作り直しても残す）。"""
    return [i for i in (_safety(prior) if prior is not None else []) if i not in d.issues]


def _to_row(m: StoryMaterial, d: Drafted, prior: StoryRow | None) -> StoryRow:
    # 前の行の「安全：」の問題は、新しい下書きが安全でも危なくても残す（人や確かめ役が本文で確かめた
    # 理由を黙って消さない）。残した行は draft（使えない）
    kept = _kept_safety(d, prior)
    status = "draft" if kept else d.status
    # 作れなかった行は、オーナーのひとことを残す（次の下書きに渡すため）。作れた行は空にする
    note = prior.note if prior is not None and status == "draft" else ""
    return StoryRow(
        row_id=m.row_id,
        part=m.part,
        work_id=m.work_id,
        candidate_id=m.candidate_id,
        kind=m.kind,
        text_ja=d.text,
        support=d.support,
        evidence=d.evidence,
        source_sha=m.source_sha,
        span=m.span,
        windows=len(m.windows) if m.part == "synopsis" else 1,
        drafter=d.drafter,
        judge=d.judge,
        status=status,
        issues=[*d.issues, *kept],
        checked_by="",
        checked_at="",
        checked_sha="",
        note=note,
    )


def run_story_draft(
    conn: sqlite3.Connection,
    ssd_root: Path,
    hdd_root: Path,
    config_dir: Path,
    prompts_dir: Path,
    episode_id: str,
    drafter: ChatLLM,
    judge: ChatLLM,
    cfg: StoryFlowConfig,
    *,
    redo: bool = False,
    ids: Collection[str] = (),
    force: bool = False,
    log: Callable[[str], None] = lambda _: None,
) -> DraftReport:
    conn.row_factory = sqlite3.Row
    ep = conn.execute(
        "SELECT format, state, plan_json FROM episodes WHERE episode_id = ?", (episode_id,)
    ).fetchone()
    if ep is None:
        raise StoryError(f"{episode_id} という回はありません")
    if ep["format"] != "S":
        raise StoryError(f"{episode_id} は形式 S の回ではない（物語の章のあらすじは形式 S だけ）")
    plan = json.loads(ep["plan_json"])
    ch, pick = _story_pick(plan)
    if not ch.get("synopsis_ids"):  # 段3-4 より前に作った企画
        story = story_ids_for(conn, pick)
        row_ids = [*story.synopsis_ids, *story.scene_ids]
    else:
        row_ids = [*ch["synopsis_ids"], *(ch.get("scene_ids") or [])]
    cid = pick["candidate_id"]
    if scene_id(cid) not in row_ids:  # 古典の空の状況の行など：まだ無ければ作る
        row_ids.append(scene_id(cid))
    row_ids = list(dict.fromkeys(row_ids))
    if ids:
        for i in ids:
            if i not in row_ids:
                raise StoryError(f"{i} はこの回の物語の行ではない")
        row_ids = [i for i in row_ids if i in set(ids)]
    report = DraftReport()
    cand = load_candidates(ssd_root, [cid]).get(cid)
    if cand is None:
        raise StoryError(f"候補 {cid} が候補表に無い（koten index build）")
    cand = {**cand, "work_id": pick["work_id"]}
    works = _works(hdd_root)
    s4_titles = [r[0] for r in conn.execute("SELECT title FROM s4_titles")]
    names = person_names(conn)
    categories = load_blocked_keywords(config_dir)
    title = pick.get("title") or ""

    materials: dict[str, StoryMaterial] = {}
    for rid in row_ids:
        try:
            materials[rid] = _material(conn, hdd_root, cand, rid, cfg, works, title)
        except MaterialError as e:
            report.failed.append(f"{rid}：{e}")
    ledger = {"synopsis": read_synopses(config_dir), "scene": read_scenes(config_dir)}
    existing = {**ledger["synopsis"], **ledger["scene"]}
    todo = rows_to_make([r for r in row_ids if r in materials], existing, materials, redo=redo)
    for rid in (r for r in row_ids if r in materials and r not in todo):
        row = existing[rid]
        if not row.unsafe:
            report.kept.append(rid)
            continue
        # 安全の理由で作らなかった行：draft のまま残し、使えない作品として知らせる
        report.left.append(f"{rid}（{'、'.join(_safety(row))[:120]}）")
        if row.work_id not in report.unsafe_works:
            report.unsafe_works.append(row.work_id)
    for rid in todo:
        prior = existing.get(rid)
        m = materials[rid]
        if prior is not None and prior.state == "verified":
            report.notes.append(f"確かめ済みの {rid} を作り直した（--redo か本文の変更）")
        log(f"{rid}：下書き")
        try:
            d = draft_row(
                m,
                drafter,
                judge,
                prompts_dir,
                cfg,
                s4_titles=s4_titles,
                names=names,
                categories=categories,
                synopsis=_read_before(m, ledger["synopsis"]),
                feedback=_owner_feedback(prior),
                log=log,
            )
        except StoryLLMError as e:
            report.failed.append(f"{rid}：{e}")
            continue
        row = _to_row(m, d, prior)
        if _kept_safety(d, prior):
            report.notes.append(
                f"{rid}：前の安全の理由を残した（外すのは、人が台帳の issues から消したときだけ）"
            )
        ledger[m.part][rid] = row
        write_story(config_dir, m.part, ledger[m.part])  # 1 行ずつ書く
        if row.status == "ai_checked":
            report.made.append(rid)
        else:
            report.left.append(f"{rid}（{'、'.join(row.issues)[:120]}）")
            if row.unsafe and row.work_id not in report.unsafe_works:
                report.unsafe_works.append(row.work_id)
    report.notes += _read_together(report.made, scene_id(cid), ledger)
    build_story(conn, config_dir)
    if ep["state"] in REFRESH_STATES or force:
        new = refresh_story(conn, plan)
        with conn:
            conn.execute(
                "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
                (json.dumps(new, ensure_ascii=False), episode_id),
            )
        report.plan_refreshed = True
    else:
        report.notes.append(
            f"台本と合わせるには uv run koten story draft --episode {episode_id} --force のあと "
            f"uv run koten script --episode {episode_id} --force"
        )
    return report
