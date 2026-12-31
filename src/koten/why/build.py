"""「なぜ」の回の企画と台本を、台本のファイル（config/whys/（名前）.md）から作る（docs/why_flow.md）。

AI は使わない。企画と台本は形式 S と同じ形（企画の flow が why）にするので、声・画面・説明欄・承認の
仕組みがそのまま読める。使った記号（統計・事実・研究・昔の人の言葉）は、本文と画面の文字から数える。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.facts.store import fact_shas
from koten.findings import finding_shas
from koten.plan.persona import load_personas
from koten.plan.planner import PLAN_SCHEMA_VERSION_S, insert_episode
from koten.plan.targets import read_targets
from koten.sayings import read_sayings, saying_sha
from koten.script.gates import resolver_for
from koten.script.graphs import HEADS as GRAPH_HEADS
from koten.script.graphs import MADE, Graph, parse_graph
from koten.script.placeholders import (
    FINDING_KINDS,
    NUMBER_KINDS,
    SAYING_KINDS,
    SHORT_FIELDS,
    STAT_KINDS,
    marks,
)
from koten.script.s_layers import (
    ANSWER_HEAD,
    CARE_HEAD,
    LIMITS_HEAD,
    POP_HEAD,
    PROPOSAL_HEAD,
    QUESTION_HEAD,
    SOURCE_HEAD,
    chart_lines,
)
from koten.script.s_marks import mark
from koten.script.s_writer import S_SCHEMA_VERSION
from koten.stats.keys import key_sha, parse_key, resolve_key
from koten.stats.series import note_lines
from koten.why import FLOW
from koten.why.numbers import Number, assumptions, ledger_keys, number_row
from koten.why.source import Chapter, Item, Para, Why, WhyError

if TYPE_CHECKING:
    from koten.script.data import EpisodeData
    from koten.script.placeholders import Resolver

CALC_HEAD = "計算："  # 調査の数を、割り算などで言いかえた画面と説明欄の頭
GUESS_HEAD = "推定："  # 推定の画面と説明欄の頭（その 1 枚だけで、調査の数字でないと分かるように）
HEADS = {
    **GRAPH_HEADS,
    "calc": CALC_HEAD,
    "guess": GUESS_HEAD,
    "source": SOURCE_HEAD,
    "question": QUESTION_HEAD,
    "answer": ANSWER_HEAD,
    "proposal": PROPOSAL_HEAD,
}
# ファイルの画面の文字の種類 → 台本の画面の層の種類
SCREEN = {
    "figure": "stat",
    **dict.fromkeys(GRAPH_HEADS, "stat"),
    "calc": "stat",
    "guess": "stat",
    "fact": "fact",
    "note": "note",
    "words": "words",
    "source": "source",
    "question": "thesis",
    "answer": "thesis",
    "proposal": "thesis",
}
OPEN_STATES = ("planned", "script_done", "voiced", "rendered", "error")  # まだ承認していない回


def why_sha(text: str) -> str:
    """台本のファイルの指紋（判定が、いまの文への判定かを見る）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --- 使った記号 ---------------------------------------------------------------


def graph_of(item: Item) -> Graph | None:
    """「折れ線」「増減」の中身。ほかの画面の文字なら None。"""
    return parse_graph(item.kind, item.text) if item.kind in GRAPH_HEADS else None


def item_lines(item: Item) -> list[str]:
    """画面の文字の行。グラフは数と年の行、研究は「何が分かったか・調べた人・注意」の 3 行。"""
    if item.kind == "chart":
        return chart_lines(item.text)
    if graph := graph_of(item):
        return [graph.line()]
    if item.kind == "finding":
        return [
            mark("finding_say", item.text),
            f"{POP_HEAD}{mark('finding_pop_point', item.text)}",
            f"{CARE_HEAD}{mark('finding_limits_point', item.text)}",
        ]
    return [item.text]


def para_texts(p: Para) -> list[str]:
    """段落の文と画面の文字。"""
    return [p.text, *(line for item in p.items for line in item_lines(item))]


def shown_keys(p: Para) -> list[str]:
    """段落の画面に、数を出す統計の記号（グラフは比べる記号）。"""
    out: list[str] = []
    for item in p.items:
        if item.kind == "chart":
            out.append(item.text)
        else:
            found = (m for line in item_lines(item) for m in marks(line))
            out += [k for kind, k in found if kind in ("stat", "stat_value")]
    return list(dict.fromkeys(out))


def _used(texts: Iterable[str], numbers: Mapping[str, Number]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {
        "stat_ids": [],
        "fact_ids": [],
        "finding_ids": [],
        "saying_ids": [],
    }
    for kind, key in (m for t in texts for m in marks(t)):
        if kind in STAT_KINDS:
            out["stat_ids"].append(key)
        elif kind in NUMBER_KINDS:
            out["stat_ids"] += ledger_keys(key, numbers)
        elif kind == "fact":
            out["fact_ids"].append(key.partition(".")[0].strip())
        elif kind in FINDING_KINDS:
            out["finding_ids"].append(key)
        elif kind in SAYING_KINDS:
            out["saying_ids"].append(key)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def _short_refs(texts: Iterable[str]) -> list[list[str]]:
    """使った、確かめた短い言い方の元（種類, ID）：グラフの名前と、研究の短い一文。"""
    out: list[list[str]] = []
    for kind, key in (m for t in texts for m in marks(t)):
        if kind == "stat_name":
            k = parse_key(key)
            out.append(["stat" if k.kind == "stat" else "series", k.ident])
        elif kind in SHORT_FIELDS:
            out.append(["finding_how" if kind == "finding_how" else "finding", key])
    return [list(x) for x in dict.fromkeys(tuple(x) for x in out)]


# --- 企画 ---------------------------------------------------------------------


def make_plan(
    why: Why, conn: sqlite3.Connection, config_dir: Path, *, sha: str, now: datetime
) -> dict[str, Any]:
    """回の企画（形式 S の形。章の ID は ch1 から、長さの目安は台本のときに入れる）。"""
    if not why.chapters:
        raise WhyError(f"{why.name}：まだ本文が無い（題名を選んでもらう段）")
    worry = conn.execute(
        "SELECT text_general, text_raw FROM worries WHERE worry_id = ?", (why.worry,)
    ).fetchone()
    if worry is None:
        raise WhyError(f"{why.name}：悩み {why.worry} が悩みの一覧に無い")
    persona = next((p for p in load_personas(config_dir) if p["id"] == why.persona), None)
    if persona is None:
        raise WhyError(f"{why.name}：例え話の人物 {why.persona} が config/personas.yaml に無い")
    chapters = []
    texts: list[str] = []
    for n, ch in enumerate(why.chapters, 1):
        here = [ch.title, *(t for p in ch.paras for t in para_texts(p))]
        texts += here
        used = _used(here, why.numbers)
        charts = [i.text for p in ch.paras for i in p.items if i.kind == "chart"]
        used["stat_ids"] = list(dict.fromkeys([*used["stat_ids"], *charts]))
        chapters.append(
            {
                "chapter_id": f"ch{n}",
                "role": ch.role,
                "title": ch.title,
                "target_sec": 0,
                **used,
            }
        )

    def ids(key: str) -> list[str]:
        return list(dict.fromkeys(x for c in chapters for x in c[key]))

    stats = {k: d for k in ids("stat_ids") if (d := resolve_key(conn, k)[0]) is not None}
    return {
        "schema_version": PLAN_SCHEMA_VERSION_S,
        "format": "S",
        "format_name": "なぜの回",
        "flow": FLOW,
        "why": {"name": why.name, "sha": sha},
        "question": why.question,
        "answer": why.answer,
        "titles": list(why.titles),
        "thumbs": list(why.thumbs),
        "feel": why.feel,
        "theme": list(why.theme),
        "worries": [{"worry_id": why.worry, "text": worry["text_general"] or worry["text_raw"]}],
        "persona": persona,
        **({"people": dict(why.people)} if why.people else {}),
        "listener": any(p.kind == "cat" for ch in why.chapters for p in ch.paras),
        "numbers": {k: number_row(n) for k, n in why.numbers.items()},
        "chapters": chapters,
        "short": _short_refs(texts),
        "selection": [],
        "stats": {k: key_sha(d) for k, d in stats.items()},
        "facts": fact_shas(conn, ids("fact_ids")),
        "findings": finding_shas(conn, ids("finding_ids")),
        "saying": _saying_shas(config_dir, ids("saying_ids")),
        "ad_break_after_chapters": [c["chapter_id"] for c in chapters[1:-1]],
        "review_required": False,
        "created_at": now.isoformat(timespec="seconds"),
    }


def _saying_shas(config_dir: Path, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    keys = [t.target_id for t in read_targets(config_dir).targets]
    rows = {m.saying_id: m for m in read_sayings(config_dir, target_ids=keys)}
    return {i: saying_sha(rows[i]) for i in ids if i in rows}


def save_plan(conn: sqlite3.Connection, plan: dict[str, Any], now: datetime | None = None) -> str:
    """企画を回にする。同じ「なぜ」の、まだ承認していない回があれば、その回を直す。"""
    now = now or datetime.now(UTC)
    name = plan["why"]["name"]
    rows = conn.execute(
        "SELECT episode_id, state, plan_json FROM episodes "
        "WHERE state != 'discarded' AND plan_json IS NOT NULL ORDER BY created_at DESC"
    ).fetchall()
    old = next(
        (r for r in rows if (json.loads(r["plan_json"]).get("why") or {}).get("name") == name),
        None,
    )
    if old is None:
        with conn:
            return insert_episode(conn, plan, now)
    if old["state"] not in OPEN_STATES:
        raise WhyError(
            f"{old['episode_id']} は {old['state']}（承認か公開のあと）なので、作り直さない"
        )
    plan["episode_id"] = old["episode_id"]
    with conn:
        conn.execute(
            "UPDATE episodes SET theme = ?, worry_ids = ?, plan_json = ? WHERE episode_id = ?",
            (
                json.dumps(plan["theme"], ensure_ascii=False),
                json.dumps([w["worry_id"] for w in plan["worries"]]),
                json.dumps(plan, ensure_ascii=False),
                old["episode_id"],
            ),
        )
    return old["episode_id"]


# --- 台本 ---------------------------------------------------------------------


def _para_screen(p: Para, data: EpisodeData) -> list[tuple[str, str]]:
    """段落の画面の文字（層の種類, 文）。統計の数・研究・出来事には、台帳の出典の行を足す。"""
    rows: list[tuple[str, str]] = []
    for item in p.items:
        if item.kind == "chart":
            rows += [("stat", line) for line in chart_lines(item.text, data.stats.get(item.text))]
        elif item.kind == "finding":
            rows += [("finding", line) for line in item_lines(item)]
        else:
            head = HEADS.get(item.kind, "")
            rows += [(SCREEN[item.kind], head + line) for line in item_lines(item)]
        if graph := graph_of(item):  # 系列の年の断り（「グラフ」と同じように、画面にも出す）
            stats = (data.stats.get(k) or {} for _, keys in graph.rows for k in keys)
            rows += [("note", n) for n in dict.fromkeys(n for s in stats for n in note_lines(s))]

    def survey(key: str) -> tuple[str, str]:
        s = data.stats.get(key) or {}
        return (s.get("survey") or key, s.get("publisher") or "")

    told = {survey(k) for _, text in rows for kind, k in marks(text) if kind == "stat_src"}
    need = {survey(k): mark("stat_src", k) for k in reversed(shown_keys(p))}
    sources = [need[s] for s in dict.fromkeys(map(survey, shown_keys(p))) if s not in told]
    sources += [mark("finding_src", i.text) for i in p.items if i.kind == "finding"]
    sources += [
        s["title"]
        for fid in _used([text for _, text in rows], {})["fact_ids"]
        for s in data.fact_sources.get(fid, [])
        if s["role"] == "confirm"
    ]
    if sources:
        made = MADE if any(i.kind in GRAPH_HEADS for i in p.items) else ""
        rows.append(("source", SOURCE_HEAD + "・".join(dict.fromkeys(sources)) + made))
    return rows


def _segment(p: Para) -> dict[str, Any]:
    if p.kind == "cat":
        return {"kind": "listener", "slot": "open" if p.text[-1] in "？?" else "after_stat"}
    if p.kind == "quote":
        ref = marks(p.text)[0][1]
        return {
            "kind": "quote",
            "read_as": "original",
            "visual": {"type": "quote_card", "ref": ref},
        }
    used = _used([p.text], {})
    return {
        "kind": "narration",
        "visual": {"type": "photo", "ref": None},
        **{k: used[f] for k, f in (("facts", "fact_ids"), ("findings", "finding_ids")) if used[f]},
    }


def _script_chapter(n: int, ch: Chapter, data: EpisodeData, resolver: Resolver) -> dict[str, Any]:
    cid = f"ch{n}"
    rows: list[tuple[dict[str, Any], str, Para | None]] = []
    if n > 1:  # はじめの章には題の段落を置かない（すぐ場面から入る）
        head = {"kind": "transition", "visual": {"type": "title_card", "ref": None}}
        if facts := _used([ch.title], {})["fact_ids"]:
            head["facts"] = facts
        rows.append((head, ch.title, None))
    rows += [(_segment(p), p.text, p) for p in ch.paras]
    segments: list[dict[str, Any]] = []
    screen: list[dict[str, str]] = []
    counts = {"s": 0, "l": 0}
    for body, text, para in rows:
        tag = "l" if body["kind"] == "listener" else "s"
        counts[tag] += 1
        seg_id = f"{cid}-{tag}{counts[tag]}"
        segments.append({"seg_id": seg_id, "text": text, **body})
        for kind, line in _para_screen(para, data) if para else []:
            screen.append({"seg_id": seg_id, "kind": kind, "text": line})
    used = {
        k: list(dict.fromkeys(x for s in segments for x in s.get(k, [])))
        for k in ("facts", "findings")
    }
    return {
        "chapter_id": cid,
        "role": ch.role,
        "title": _resolved(ch.title, resolver),  # 目次と一覧は、記号を解かずに出す
        "target_sec": 1,
        "segments": segments,
        "screen": screen,
        **{k: v for k, v in used.items() if v},
    }


def make_script(why: Why, data: EpisodeData, chars_per_min: int) -> dict[str, Any]:
    """台本の JSON（形式 S の形）。章の長さの目安は、読み上げる字数から決める。"""
    resolver = resolver_for(data)
    chapters = [_script_chapter(n, ch, data, resolver) for n, ch in enumerate(why.chapters, 1)]
    for ch in chapters:
        chars = sum(len(_resolved(s["text"], resolver)) for s in ch["segments"])
        ch["target_sec"] = max(1, round(chars * 60 / chars_per_min))
    return {
        "schema_version": S_SCHEMA_VERSION,
        "episode_id": data.episode_id,
        "format": "S",
        "title": why.title.text or why.question,
        "theme": list(why.theme),
        "worries": [{"worry_id": w["worry_id"], "text": w["text"]} for w in data.plan["worries"]],
        "chapters": chapters,
        "description": description(why, data),
        "human_take": {"chapter_id": chapters[-1]["chapter_id"], "text": None, "audio_path": None},
        "comment_prompt": why.comment,
        "featured_books": [],
        "ad_break_candidates_sec": None,
        "review_required": False,
        "verification": None,
        "timings": None,
    }


def _resolved(text: str, resolver: Resolver) -> str:
    try:
        return resolver.resolve(text)
    except KeyError:
        return text


def description(why: Why, data: EpisodeData) -> list[str]:
    """説明欄のくわしい説明（記号のまま）：統計の正確な文・注・計算と推定の式と置いた仮定・研究の
    全文。"""
    out: list[str] = []
    for p in (p for ch in why.chapters for p in ch.paras):
        out += [mark("stat", k) for k in shown_keys(p)]
        for item in p.items:
            if item.kind == "note":
                out.append(CARE_HEAD + item.text)
            elif item.kind in ("calc", "guess"):
                out.append(HEADS[item.kind] + item.text)
                keys = [k for kind, k in marks(item.text) if kind in NUMBER_KINDS]
                placed = dict.fromkeys(a for k in keys for a in assumptions(k, why.numbers))
                out += [f"置いた仮定：{mark('val', a)}（{why.numbers[a].why}）" for a in placed]
        for fid in _used(para_texts(p), {})["finding_ids"]:
            out += [
                f"{mark('finding_src', fid)}：{mark('finding', fid)}",
                f"{POP_HEAD}{mark('finding_pop', fid)}",
                f"{LIMITS_HEAD}{mark('finding_limits', fid)}",
            ]
    return list(dict.fromkeys(out))
