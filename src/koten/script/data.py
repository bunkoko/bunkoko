"""台本づくりで使うデータ（一節・統計・悩み・背景の事実・昔の辞書の語釈・時代の解釈）。

SSD の候補表と SQLite だけを読む（HDD は読まない）。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from koten.facts.model import Fact
from koten.facts.store import load_facts, load_sources, text_sha
from koten.findings import load_findings
from koten.index.build import cache_path
from koten.plan.persona import load_personas
from koten.ref.store import load_refs, load_renderings
from koten.ref.texts import USABLE_STATUS
from koten.sayings import Saying, read_sayings, saying_sha
from koten.senjin import Senjin, read_senjin, senjin_sha
from koten.shiyaku.store import Reading, reading_for, usable_text
from koten.shortlines import ShortLine, short_todo, usable_lines
from koten.stats.keys import KeyFormatError, key_sha, parse_key, resolve_key
from koten.story.ledger import StoryRow, load_story

STORY_DRAFT = "uv run koten story draft --episode latest"


def load_candidates(ssd_root: Path, candidate_ids: list[str]) -> dict[str, dict[str, Any]]:
    """SSD の候補表から、指定した候補だけを読む。"""
    if not candidate_ids:
        return {}
    table = pq.read_table(cache_path(ssd_root), filters=[("candidate_id", "in", candidate_ids)])
    return {r["candidate_id"]: r for r in table.to_pylist()}


def canon_source_problem(
    conn: sqlite3.Connection, c: dict[str, Any], reading: Reading | None
) -> str | None:
    """古典の一節の候補（M8b）の画面の本文が、今も使えて、読みの元と合っているか。"""
    sid = c.get("source_id") or ""
    src = load_renderings(conn, [sid]).get(sid) if sid else None
    if src is None:
        return f"一節の本文 {sid or '（候補表に無い）'} が、使えない資料になった"
    if (src.get("display_text") or src["text"]) != c["quote_text"]:
        return f"一節の本文 {sid} が、候補を作ったあとで変わった"
    # 電子版から取り込んだ英訳は、英訳からの訳の元（これから作るものも）のときだけ一節にできる
    relay = reading is None or reading.kind == "relay"
    if not usable_text(src, digital_ok=relay):
        return f"一節の本文 {sid} が、人が確かめた形でなくなった（{src['status']}）"
    if reading is None:
        return None
    if reading.kind == "pd":
        if sid != reading.ref and not (
            src["role"] == "original" and src["status"] == USABLE_STATUS
        ):
            return f"画面の一節 {sid} と、古い日本語訳 {reading.ref} が合わない"
    elif sid != reading.source_id:
        return f"画面の一節 {sid} と、訳の元 {reading.source_id} が違う"
    return None


def plan_targets(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """企画の的（thesis・thesis.work・thesis.extra）を的の鍵で。どれも thesis_body の形。"""
    thesis = plan.get("thesis") or {}
    out = {}
    for t in (thesis, thesis.get("work"), thesis.get("extra")):
        if t and t.get("target_id"):
            out[t["target_id"]] = t
    return out


def plan_target_issues(plan: dict[str, Any], config_dir: Path) -> list[str]:
    """企画の的（thesis・work・extra）が、企画のあとで的の一覧（coping_targets.yaml）で変わった
    （企画の sha と今の target_sha が違う）か、一覧から無くなったか。台本は企画のときの文
    （plan_targets）で書くので止めずに、統計・研究・事実と同じ「企画のあとで…」の注にして、人の
    確かめ（G6）に回す。"""
    from koten.plan.targets import read_targets, target_sha

    planned = plan_targets(plan)
    if not planned:
        return []
    now = read_targets(config_dir)
    issues = []
    for tid, t in planned.items():
        cur = now.get(tid)
        if cur is None:
            issues.append(f"{tid}：企画のあとで的の一覧から無くなった（企画のときの文を使う）")
        elif t.get("sha") not in (None, target_sha(cur, now.howto_forms)):
            issues.append(f"{tid}：企画のあとで的の文が変わった（企画のときの文を使う）")
    return issues


def load_plan_senjin(plan: dict[str, Any], config_dir: Path) -> tuple[dict[str, Senjin], list[str]]:
    """企画の章の senjin_id の先人の行（今の台帳の行）と問題。企画のあとで行が変わっていれば
    （企画の senjin の指紋と今の senjin_sha が違う）「今の行を使う」と、台帳に無ければ知らせる。"""
    from koten.plan.targets import read_targets

    ids = list(dict.fromkeys(c["senjin_id"] for c in plan["chapters"] if c.get("senjin_id")))
    if not ids:
        return {}, []
    rows = {
        r.senjin_id: r
        for r in read_senjin(
            config_dir, target_ids=[t.target_id for t in read_targets(config_dir).targets]
        )
    }
    found, issues = {}, []
    for sid in ids:
        r = rows.get(sid)
        if r is None:
            issues.append(f"{sid}：先人の台帳に無い")
            continue
        if not r.owner_ok():  # オーナーが確かめていない行は台本で読まない（編集後の確かめ直しも）
            issues.append(
                f"先人の行 {sid} はオーナーの確かめ済みでない"
                "（台本で使わない。uv run koten senjin list で確かめる）"
            )
            continue
        if (plan.get("senjin") or {}).get(sid) not in (None, senjin_sha(r)):
            issues.append(f"{sid}：企画のあとで先人の行が変わった（今の行を使う）")
        found[sid] = r
    return found, issues


def load_plan_sayings(
    plan: dict[str, Any], config_dir: Path
) -> tuple[dict[str, Saying], list[str]]:
    """企画の章の始めに置く名言（章の saying_id。「なぜ」の回は saying_ids）の、今の台帳の行と問題
    （load_plan_senjin と同じ決まり：オーナーの印が無い行は使わない。企画のあとで変わった行は、
    今の行を使って知らせる）。"""
    from koten.plan.targets import read_targets

    ids = [c["saying_id"] for c in plan["chapters"] if c.get("saying_id")]
    ids = list(dict.fromkeys(ids + [i for c in plan["chapters"] for i in c.get("saying_ids", [])]))
    if not ids:
        return {}, []
    keys = [t.target_id for t in read_targets(config_dir).targets]
    rows = {m.saying_id: m for m in read_sayings(config_dir, target_ids=keys)}
    found, issues = {}, []
    for sid in ids:
        m = rows.get(sid)
        if m is None:
            issues.append(f"{sid}：名言の台帳に無い（この章は名言なしで書く）")
        elif not m.owner_ok():
            issues.append(f"{sid}：オーナーの確かめ済みでない（この章は名言なしで書く）")
        else:
            if (plan.get("saying") or {}).get(sid) not in (None, saying_sha(m)):
                issues.append(f"{sid}：企画のあとで名言の行が変わった（今の行を使う）")
            found[sid] = m
    return found, issues


def load_plan_story(
    conn: sqlite3.Connection, plan: dict[str, Any]
) -> tuple[dict[str, StoryRow], list[str]]:
    """企画の物語の章のあらすじ・人物の状況の行（SSD の表の今の行。使える行だけ）と問題。
    台帳に無い・使えない（下書きのまま・安全の問題）行は問題にして外す（台本は AI を呼ぶ前に
    止まる）。企画の指紋が "" でなく、今の文と違えば「企画のあとで…」の注（止めない。今の文を
    使う）。段3-4 より前の企画（ID が []）は何も無い。"""
    ids = list(
        dict.fromkeys(
            rid
            for c in plan["chapters"]
            for rid in [*(c.get("synopsis_ids") or []), *(c.get("scene_ids") or [])]
        )
    )
    if not ids:
        return {}, []
    rows = load_story(conn, ids)
    shas = {**(plan.get("synopses") or {}), **(plan.get("scenes") or {})}
    found: dict[str, StoryRow] = {}
    issues: list[str] = []
    for rid in ids:
        r = rows.get(rid)
        if r is None:
            issues.append(f"{rid}：あらすじ・人物の状況の台帳に無い（{STORY_DRAFT}）")
            continue
        if not r.usable:
            unsafe = "・安全の問題" if r.unsafe else ""
            issues.append(f"{rid}：使えない（{r.state}{unsafe}。{STORY_DRAFT}）")
            continue
        if shas.get(rid) and shas[rid] != r.text_sha:
            issues.append(f"{rid}：企画のあとで文が変わった（今の文を使う）")
        found[rid] = r
    return found, issues


@dataclass
class EpisodeData:
    episode_id: str
    plan: dict[str, Any]
    candidates: dict[str, dict[str, Any]]
    stats: dict[str, dict[str, Any]]
    worries: dict[str, dict[str, Any]]
    facts: dict[str, Fact] = field(default_factory=dict)  # 企画に付いた事実のうち、今も使えるもの
    fact_sources: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    fact_issues: list[str] = field(default_factory=list)  # 使えなくなった・文が変わった事実
    person_names: list[str] = field(default_factory=list)  # 書誌にある人名（語りでの直書きを見る）
    # 企画に付いた昔の辞書の語釈（J-）・時代の解釈（I-）のうち、今も使えて確かめ済みのもの
    refs: dict[str, dict[str, Any]] = field(default_factory=dict)
    ref_issues: list[str] = field(default_factory=list)
    s4_titles: list[str] = field(default_factory=list)  # 照合に使う今の本の書名（語りで出さない）
    # 企画に付いた研究の一文のうち、今も使えるもの（D-034）
    findings: dict[str, dict[str, Any]] = field(default_factory=dict)
    finding_issues: list[str] = field(default_factory=list)
    # 企画のあとで使えなくなった（保留・削除・区切り・形の違う記号）・文が変わった統計
    stat_issues: list[str] = field(default_factory=list)
    stat_notes: list[str] = field(default_factory=list)  # 統計の注意（止めない。答えの notes）
    # 古典の一節（passage_key のある候補）の日本語：古い日本語訳か、承認済みの自前の訳（M8b）
    readings: dict[str, Reading] = field(default_factory=dict)
    reading_issues: list[str] = field(default_factory=list)
    # 形式 S（load に config_dir を渡したとき）：確かめた短い言い方（short_id → 行）・回に要るのに
    # 無い・確かめ直しが要る行（short_todo の答え）・企画の章の先人の行・的（的の鍵 → thesis の形。
    # 企画のときの文）と、企画のあとで的の一覧で変わった的
    short: dict[str, ShortLine] = field(default_factory=dict)
    short_missing: list[dict[str, str]] = field(default_factory=list)
    senjin: dict[str, Senjin] = field(default_factory=dict)
    senjin_issues: list[str] = field(default_factory=list)
    # 形式 S：企画の章の始めに置く名言の行（オーナーが確かめた行だけ）と、使えない・変わった行
    sayings: dict[str, Saying] = field(default_factory=dict)
    saying_issues: list[str] = field(default_factory=list)
    targets: dict[str, dict[str, Any]] = field(default_factory=dict)
    target_issues: list[str] = field(default_factory=list)  # 企画のあとで変わった・無くなった的
    # 例え話の人物の台帳の呼び名（企画に persona がある形式 S の回。検査がほかの呼び名を止める）
    persona_names: list[str] = field(default_factory=list)
    # 形式 S（config_dir が無くても SSD から読む）：企画の物語の章のあらすじ・人物の状況の行
    # （ID → 行。使える行だけ。load_plan_story）と、台帳に無い・使えない・企画のあとで変わった行
    story: dict[str, StoryRow] = field(default_factory=dict)
    story_issues: list[str] = field(default_factory=list)

    @classmethod
    def load(
        cls,
        conn: sqlite3.Connection,
        ssd_root: Path,
        episode_id: str,
        config_dir: Path | None = None,
    ) -> EpisodeData:
        row = conn.execute("SELECT * FROM episodes WHERE episode_id = ?", (episode_id,)).fetchone()
        if row is None:
            raise KeyError(f"{episode_id} という回はありません")
        plan = json.loads(row["plan_json"])
        ids = [s["candidate_id"] for s in plan["selection"]]
        # 統計の記号（stats.csv の行・系列の1点・比べる2点）は、企画・台本・差し込みで同じ答え
        # （resolve_key。設計 §6.2）。使えない記号（保留・削除・区切り・形の違う記号）は問題に、
        # 企画の sha（S の企画の stats）と今の文が違えば「変わった」、答えの注は止めない注意に
        stat_ids = sorted({sid for c in plan["chapters"] for sid in c.get("stat_ids", [])})
        stats, stat_issues, stat_notes = {}, [], []
        planned_shas = plan.get("stats") or {}  # A〜D の企画には無い（sha を見ない）
        for sid in stat_ids:
            d, why = resolve_key(conn, sid)
            if d is None:
                stat_issues.append(f"{sid}：{why}")
                continue
            if planned_shas.get(sid) not in (None, key_sha(d)):
                stat_issues.append(f"{sid}：企画のあとで統計の文が変わった（今の文を使う）")
            stat_notes += [f"{sid}：{note}" for note in d.get("notes") or []]
            stats[sid] = d
        # 比べる記号（系列@年1~年2）の語りは、数と年を 2 つの年の 1 点の記号（stat_value・
        # stat_year）で入れる。その 2 点も同じ答えで読む（入らなければ問題）。形式 S だけ（A〜D は
        # 比べる記号の文をそのまま差し込むので、2 点は要らない）
        for sid in stat_ids if plan.get("format") == "S" else []:
            try:
                k = parse_key(sid)
            except KeyFormatError:
                continue
            if k.kind != "compare":
                continue
            for year in (k.year1, k.year2):
                end = f"{k.ident}@{year}"
                if end in stats:
                    continue
                d, why = resolve_key(conn, end)
                if d is None:
                    stat_issues.append(f"{end}（{sid} の年）：{why}")
                else:
                    stats[end] = d
        worry_ids = [w["worry_id"] for w in plan["worries"]]
        marks = ",".join("?" for _ in worry_ids)
        worries = {
            r["worry_id"]: dict(r)
            for r in conn.execute(f"SELECT * FROM worries WHERE worry_id IN ({marks})", worry_ids)
        }
        fact_ids = list(dict.fromkeys(f for c in plan["chapters"] for f in c.get("fact_ids", [])))
        loaded = load_facts(conn, fact_ids)
        facts, issues = {}, []
        for fid in fact_ids:
            f = loaded.get(fid)
            if f is None:
                issues.append(f"{fid}：事実の表に無い（koten facts build で消えた）")
            elif not f.usable:
                issues.append(f"{fid}：使えない状態（{f.status}・{f.sensitive}）")
            else:
                if (plan.get("facts") or {}).get(fid) not in (None, text_sha(f.text_ja)):
                    issues.append(f"{fid}：企画のあとで事実の文が変わった（今の文を使う）")
                facts[fid] = f
        names = [
            r[0] for r in conn.execute("SELECT DISTINCT name FROM persons WHERE length(name) >= 3")
        ]
        ref_ids = list(dict.fromkeys(i for c in plan["chapters"] for i in c.get("ref_ids", [])))
        found = load_refs(conn, ref_ids)
        refs, ref_issues = {}, []
        for rid in ref_ids:
            r = found.get(rid)
            if r is None:
                ref_issues.append(
                    f"{rid}：資料の表に無いか、使えない資料になった（koten ref build）"
                )
            elif r["status"] != USABLE_STATUS:
                ref_issues.append(f"{rid}：まだ画像と照らし合わせていない（{r['status']}）")
            else:
                if (plan.get("refs") or {}).get(rid) not in (None, r["text_sha"]):
                    ref_issues.append(f"{rid}：企画のあとで本文が変わった（今の本文を使う）")
                refs[rid] = r
        s4 = [r[0] for r in conn.execute("SELECT title FROM s4_titles")]
        finding_ids = list(
            dict.fromkeys(i for c in plan["chapters"] for i in c.get("finding_ids", []))
        )
        got = load_findings(conn, finding_ids)
        findings, finding_issues = {}, []
        for fid in finding_ids:
            f = got.get(fid)
            if f is None:
                finding_issues.append(f"{fid}：研究の表に無い（koten findings build で消えた）")
            elif not f["usable"]:
                finding_issues.append(
                    f"{fid}：使えない状態になった（{f['status']}・{f['replication']}）"
                )
            else:
                if (plan.get("findings") or {}).get(fid) not in (None, f["text_sha"]):
                    finding_issues.append(
                        f"{fid}：企画のあとで研究の一文が変わった（今の文を使う）"
                    )
                findings[fid] = f
        candidates = load_candidates(ssd_root, ids)
        readings, reading_issues = {}, []
        for cid, c in candidates.items():
            if not c.get("passage_key"):
                continue
            r = reading_for(conn, c["passage_key"])
            if problem := canon_source_problem(conn, c, r):
                # 画面の一節の本文が、台帳で使えなくなった・変わった・訳の元と違う（R2・D-024）
                reading_issues.append(
                    f"{cid}：{problem}"
                    "（uv run koten canon build → koten embed → koten index build）"
                )
                continue
            if r is None:
                reading_issues.append(
                    f"{cid}：一節 {c['passage_key']} の日本語がまだありません"
                    f"（uv run koten shiyaku draft --passage {c['passage_key']} → 読んで approve）"
                )
            else:
                readings[cid] = r
        story, story_issues = load_plan_story(conn, plan) if plan.get("format") == "S" else ({}, [])
        short, short_missing, senjin, senjin_issues, targets = {}, [], {}, [], {}
        sayings, saying_issues = {}, []
        target_issues: list[str] = []
        persona_names: list[str] = []
        if config_dir is not None and plan.get("format") == "S":
            short = usable_lines(config_dir)
            short_missing = short_todo(plan, config_dir)
            senjin, senjin_issues = load_plan_senjin(plan, config_dir)
            sayings, saying_issues = load_plan_sayings(plan, config_dir)
            targets = plan_targets(plan)
            target_issues = plan_target_issues(plan, config_dir)
            if plan.get("persona"):  # 台帳が読めなければ PersonaError（ほかの台帳と同じに断る）
                persona_names = [p["name"] for p in load_personas(config_dir)]
        return cls(
            episode_id,
            plan,
            candidates,
            stats,
            worries,
            facts=facts,
            fact_sources=load_sources(conn, list(facts)),
            fact_issues=issues,
            person_names=names,
            refs=refs,
            ref_issues=ref_issues,
            s4_titles=s4,
            findings=findings,
            finding_issues=finding_issues,
            stat_issues=stat_issues,
            stat_notes=stat_notes,
            readings=readings,
            reading_issues=reading_issues,
            short=short,
            short_missing=short_missing,
            senjin=senjin,
            senjin_issues=senjin_issues,
            sayings=sayings,
            saying_issues=saying_issues,
            targets=targets,
            target_issues=target_issues,
            persona_names=persona_names,
            story=story,
            story_issues=story_issues,
        )
