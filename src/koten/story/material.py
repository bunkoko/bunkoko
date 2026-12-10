"""あらすじ・人物の状況の材料：番号を付けた本文の区切り（HDD の本文と古典の台帳から）。

下書き役と判定役に同じ材料を見せる。本文は［c番号］の印で区切り、判定役は印の番号で根拠を指す。
HDD は材料を組むときだけ読む（検索・API の処理中は読まない）。今の辞書・訳・注釈書（S4）の本文は
入れない。英訳は english に入れ、番号を付けない（根拠・抜き出しにしない）。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from koten.facts.store import text_sha
from koten.index.build import ending_chunks, ndc_kind
from koten.parquet import data_files
from koten.ref.store import renderings_for_passage
from koten.ref.texts import ROLES, USABLE_STATUS, passage_sort_key
from koten.shiyaku.store import single, usable_text
from koten.story.ledger import scene_id, synopsis_id

BASIS_ROLES = ("kundoku", "translation", "commentary")
PREVIOUS = 3  # 古典で、前の節をいくつ見せるか


class MaterialError(ValueError):
    pass


@dataclass(frozen=True)
class Block:
    n: int
    label: str
    text: str


@dataclass(frozen=True)
class Window:
    blocks: tuple[Block, ...]

    @property
    def text(self) -> str:
        return "".join(f"［c{b.n}］{b.text}" for b in self.blocks)

    @property
    def numbers(self) -> frozenset[int]:
        return frozenset(b.n for b in self.blocks)


@dataclass(frozen=True)
class StoryMaterial:
    row_id: str
    part: str
    kind: str
    work_id: str
    candidate_id: str
    title: str
    windows: tuple[Window, ...]
    source_sha: str
    span: str
    passage: str = ""
    english: str = ""
    canon: bool = False

    @property
    def all_text(self) -> str:
        return "".join(w.text for w in self.windows)


def synopsis_kind(ndc: str, *, canon: bool) -> str:
    if canon:
        return "about"
    return "synopsis" if ndc_kind(ndc) == "小説" else "about"


def work_text(hdd_root: Path, work_id: str) -> tuple[str, list[dict[str, Any]]]:
    text = None
    for path in data_files(hdd_root / "clean", "*/texts.parquet"):
        t = pq.read_table(path, filters=[("work_id", "==", work_id)], columns=["text_orig"])
        if t.num_rows:
            text = t.column("text_orig")[0].as_py()
            break
    chunks: list[dict[str, Any]] = []
    for path in data_files(hdd_root / "chunks", "*.parquet"):
        chunks += pq.read_table(path, filters=[("work_id", "==", work_id)]).to_pylist()
    if text is None or not chunks:
        raise MaterialError(
            f"作品 {work_id} の本文が HDD に無い（uv run koten normalize aozora・chunk aozora）"
        )
    return text, sorted(chunks, key=lambda c: c["seq"])


def windows_for(
    text: str, chunks: list[dict[str, Any]], *, limit: int, skip: Collection[str] = ()
) -> tuple[Window, ...]:
    out: list[Window] = []
    cur: list[Block] = []
    size = 0
    for c in sorted(chunks, key=lambda c: c["seq"]):
        if c["chunk_id"] in skip:
            continue
        b = Block(c["seq"], c["section"], text[c["char_start"] : c["char_end"]])
        n = len(f"［c{b.n}］{b.text}")
        if n > limit:
            raise MaterialError(f"チャンク {c['chunk_id']} が区切りの字数 {limit} を超える")
        if cur and size + n > limit:
            out.append(Window(tuple(cur)))
            cur, size = [], 0
        cur.append(b)
        size += n
    if cur:
        out.append(Window(tuple(cur)))
    return tuple(out)


def synopsis_material(
    hdd_root: Path, work: Mapping[str, Any], *, limit: int = 30000
) -> StoryMaterial:
    work_id = work["work_id"]
    text, chunks = work_text(hdd_root, work_id)
    skip = ending_chunks(chunks, {work_id: work})
    return StoryMaterial(
        row_id=synopsis_id(work_id),
        part="synopsis",
        kind=synopsis_kind(work.get("ndc") or "", canon=False),
        work_id=work_id,
        candidate_id="",
        title=work.get("title") or "",
        windows=windows_for(text, chunks, limit=limit, skip=skip),
        source_sha=text_sha(text),
        span="",
    )


def scene_material(
    hdd_root: Path, candidate: Mapping[str, Any], *, before: int = 6000, after: int = 300
) -> StoryMaterial:
    work_id = candidate["work_id"]
    text, chunks = work_text(hdd_root, work_id)
    start = max(0, candidate["quote_start"] - before)
    end = min(len(text), candidate["quote_end"] + after)
    blocks = tuple(
        Block(c["seq"], c["section"], text[max(start, c["char_start"]) : min(end, c["char_end"])])
        for c in chunks
        if c["char_end"] > start and c["char_start"] < end
    )
    return StoryMaterial(
        row_id=scene_id(candidate["candidate_id"]),
        part="scene",
        kind="scene",
        work_id=work_id,
        candidate_id=candidate["candidate_id"],
        title=candidate.get("title") or "",
        windows=(Window(blocks),),
        source_sha=text_sha(text[start:end]),
        span=f"{start}-{end}",
        passage=candidate["quote_text"],
    )


def _body(r: Mapping[str, Any]) -> str:
    return r.get("display_text") or r["text"]


def canon_material(
    conn: sqlite3.Connection, candidate: Mapping[str, Any], *, part: str
) -> StoryMaterial:
    key = candidate["passage_key"]
    work, _, num = key.partition(":")
    rows = renderings_for_passage(conn, key, verified_only=False)
    source = next((r for r in rows if r["rendering_id"] == candidate.get("source_id")), None)
    blocks = [
        Block(
            1,
            f"本文（{candidate.get('source_id')}）",
            _body(source) if source else candidate["quote_text"],
        )
    ]
    for r in rows:
        if (
            r is source
            or r["role"] not in BASIS_ROLES
            or r["lang"] not in ("ja", "zh")
            or r["status"] != USABLE_STATUS
            or not usable_text(r, digital_ok=False)
        ):
            continue
        blocks.append(
            Block(
                len(blocks) + 1,
                f"{ROLES.get(r['role'], r['role'])}（{r['rendering_id']}）",
                _body(r),
            )
        )
    mine = passage_sort_key(num)
    prev = sorted(
        {
            k
            for (k,) in conn.execute(
                "SELECT DISTINCT passage_key FROM renderings WHERE passage_key LIKE ?",
                (f"{work}:%",),
            )
            if _before(k, mine)
        },
        key=lambda k: passage_sort_key(k.partition(":")[2]),
    )[-PREVIOUS:]
    for k in prev:
        used = [
            r
            for r in renderings_for_passage(conn, k, verified_only=True)
            if single(r, k) and r["lang"] in ("ja", "zh")
        ]
        used.sort(key=lambda r: r["role"] != "original")
        if used:
            blocks.append(Block(len(blocks) + 1, f"前の節 {k}", _body(used[0])))
    english = "\n".join(
        _body(r)
        for r in rows
        if r["lang"] == "en" and r["role"] == "translation" and usable_text(r, digital_ok=True)
    )
    work_id = candidate["work_id"]
    synopsis = part == "synopsis"
    return StoryMaterial(
        row_id=synopsis_id(work_id) if synopsis else scene_id(candidate["candidate_id"]),
        part=part,
        kind="about" if synopsis else "scene",
        work_id=work_id,
        candidate_id="" if synopsis else candidate["candidate_id"],
        title=candidate.get("title") or "",
        windows=(Window(tuple(blocks)),),
        source_sha=text_sha("".join(b.text for b in blocks)),
        span=key,
        passage=blocks[0].text if not synopsis else "",
        english=english,
        canon=True,
    )


def _before(key: str, mine: tuple) -> bool:
    try:
        return passage_sort_key(key.partition(":")[2]) < mine
    except TypeError:
        return False
