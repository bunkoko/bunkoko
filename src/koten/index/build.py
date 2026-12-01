"""索引づくり（SPEC §5・§8.4）。HDD の候補・埋め込みから、検索時に読むものを SSD に書く。

<SSD_ROOT>/koten-hot/
  cache/candidates.parquet   検索時に使う引用候補表
                             （使用可のライセンスの作品だけ。作品名・著者・NDC・権利つき。
                             作品の終わりの一節の印 ending も。R2-36）
  index/<embed_model>/       dense.npy（float16・長さ1）、ids.json、
                             bm25.npz、bm25_vocab.json、meta.json

密ベクトルは100万件以下なので内積の全探索（FAISS の IndexFlatIP と同じ結果）を numpy で行う。
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from koten.augment.extract import CANDIDATES_SCHEMA, iter_candidates, llm_slug
from koten.embed.encoder import passage_text
from koten.embed.run import emb_dir, load_embeddings
from koten.index.bm25 import BM25
from koten.index.tokenize import get_tokenizer
from koten.ingest.aozora import ndc_codes
from koten.license import is_usable
from koten.parquet import data_files, read_rows, write_rows

WORK_FIELDS = [
    ("title", pa.string()),
    ("author_ids", pa.list_(pa.string())),
    ("author_names", pa.list_(pa.string())),
    ("author_display", pa.list_(pa.string())),
    ("translator_ids", pa.list_(pa.string())),
    ("translator_names", pa.list_(pa.string())),
    ("license", pa.string()),
    ("review_required", pa.bool_()),
    ("kana_type", pa.string()),
    ("lang", pa.string()),
    # 出典の表示（SPEC R7：底本・URL）。台本と説明欄で HDD を読まずに済むよう SSD に写す
    ("base_book", pa.string()),
    ("url", pa.string()),
    ("ndc", pa.string()),  # 物語の種類（形式 S で回す。R2-37）
]
# 古典の一節の候補（M8b）だけが持つ列：一節の番号と、quote_text の言葉（論語の白文なら zh）
CANON_FIELDS = [
    ("passage_key", pa.string()),
    ("quote_lang", pa.string()),
    ("source_id", pa.string()),
]
# 作品の終わりの一節（形式 S の物語の検索で外す。結末を言わないため。R2-36）
MARK_FIELDS = [("ending", pa.bool_())]
CACHE_SCHEMA = pa.schema(
    list(CANDIDATES_SCHEMA) + [pa.field(n, t) for n, t in WORK_FIELDS + CANON_FIELDS + MARK_FIELDS]
)
CHUNK_MARK_COLUMNS = ["chunk_id", "work_id", "seq", "section"]  # 本文の列は読まない


def cache_path(ssd_root: Path) -> Path:
    return ssd_root / "cache" / "candidates.parquet"


def index_dir(ssd_root: Path, model: str) -> Path:
    return ssd_root / "index" / llm_slug(model)


def _works(hdd_root: Path) -> dict[str, dict]:
    works: dict[str, dict] = {}
    for p in data_files(hdd_root / "clean", "*/works.parquet"):
        works.update({w["work_id"]: w for w in read_rows(p)})
    return works


NDC_KINDS = {"1": "詩", "3": "小説", "4": "随筆", "5": "日記"}  # 9x1・9x3・9x4・9x5


def ndc_kind(ndc: str) -> str:
    """NDC の 1 つ目の符号の種類（R2-37）：1xx は哲学、9x1 は詩・9x3 は小説・9x4 は随筆・
    9x5 は日記、ほかの符号はその他。NDC が無ければ ""。"""
    codes = ndc_codes(ndc or "")
    if not codes:
        return ""
    code = codes[0]
    if code.startswith("1"):
        return "哲学"
    if len(code) == 3 and code.startswith("9"):
        return NDC_KINDS.get(code[2], "その他")
    return "その他"


def ending_chunks(
    chunks: Iterable[Mapping[str, Any]], works: Mapping[str, Mapping[str, Any]]
) -> set[str]:
    """作品の終わりの部分のチャンクの ID（R2-36。狭く取る：筋のある小説だけ）。

    小説（ndc_kind が小説）でチャンクが 3 つ以上の作品だけ。チャンクの数を N として、章が 2 つ
    以上あり、最後の章（終わりから続く同じ section）のチャンクが max(1, N // 5) 以下ならその章、
    ほかは終わりの max(1, N // 10) 個。ほかの作品（短い詩や随筆を外さない）と works に無い作品は
    入れない。chunks は chunk_id・work_id・seq・section を持つ行。"""
    by_work: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for c in chunks:
        by_work[c["work_id"]].append(c)
    out: set[str] = set()
    for work_id, rows in by_work.items():
        w = works.get(work_id)
        if w is None or ndc_kind(w.get("ndc") or "") != "小説" or len(rows) < 3:
            continue
        rows = sorted(rows, key=lambda c: c["seq"])
        n = len(rows)
        last = 0  # 最後の章のチャンクの数
        while last < n and rows[n - 1 - last]["section"] == rows[-1]["section"]:
            last += 1
        if last < n and last <= max(1, n // 5):
            tail = last
        else:
            tail = max(1, n // 10)
        out.update(c["chunk_id"] for c in rows[n - tail :])
    return out


def _chunk_marks(files: Iterable[Path]) -> Iterator[dict[str, Any]]:
    """HDD のチャンクの、作品の終わりを決める列だけ（本文は読まない）。"""
    for p in files:
        yield from pq.read_table(p, columns=CHUNK_MARK_COLUMNS).to_pylist()


NO_CHUNK_FILES = (
    "チャンクのファイルが無いので、作品の終わりの印を付けられなかった"
    "（物語の検索は作品の終わりを外せない）"
)


def build_index(
    hdd_root: Path,
    ssd_root: Path,
    augment_dir: Path,
    model: str,
    *,
    tokenizer: str = "sudachi",
    log: Callable[[str], None] = lambda _: None,
    warn: Callable[[str], None] = lambda _: None,
) -> dict:
    """warn は、知らせたいが止めない文（CLI は黄色で出す）。"""
    works = _works(hdd_root)
    ids, vecs = load_embeddings(emb_dir(hdd_root, model))
    row_of = {cid: i for i, cid in enumerate(ids)}
    # 古典の一節（canon）と HDD にチャンクの無い作品は、終わりの印を付けない
    chunk_files = data_files(hdd_root / "chunks", "*.parquet")
    marks = list(_chunk_marks(chunk_files))
    ending = ending_chunks(marks, works)
    ending_works = {c["work_id"] for c in marks if c["chunk_id"] in ending}

    from koten.canon.build import iter_canon

    cache: list[dict] = []
    dropped_license = missing_emb = 0
    for c in chain(iter_candidates(augment_dir), iter_canon(hdd_root)):
        w = works.get(c["work_id"])
        if w is None or not is_usable(w["license"]):
            dropped_license += 1  # R1：使用可でない作品の候補は検索に出さない
            continue
        if c["candidate_id"] not in row_of:
            missing_emb += 1
            continue
        row = {**c, **{n: w.get(n) for n, _ in WORK_FIELDS}}
        # 古典の一節（M8b）は、NDL の資料の本文なら候補ごとに要確認にする
        row["review_required"] = bool(w.get("review_required")) or bool(c.get("review_required"))
        row["ending"] = c.get("chunk_id") in ending
        cache.append(row)
    log(f"候補 {len(cache)} 件（権利で除外 {dropped_license}、埋め込み未作成 {missing_emb}）")
    log(f"作品の終わりの印 {len(ending)} 件（{len(ending_works)} 作品）")
    if not chunk_files and any(
        is_usable(w["license"]) and ndc_kind(w.get("ndc") or "") == "小説" for w in works.values()
    ):
        warn(NO_CHUNK_FILES)

    order = [row_of[c["candidate_id"]] for c in cache]
    dense = vecs[order] if order else np.zeros((0, vecs.shape[1] if vecs.ndim == 2 else 0))
    tok = get_tokenizer(tokenizer)
    bm25 = BM25.build([tok(passage_text(c)) for c in cache])

    write_rows(cache_path(ssd_root), cache, CACHE_SCHEMA)
    out = index_dir(ssd_root, model)
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "dense.npy", dense.astype(np.float16))
    (out / "ids.json").write_text(json.dumps([c["candidate_id"] for c in cache]), "utf-8")
    bm25.save(out)
    meta = {
        "model": model,
        "dim": int(dense.shape[1]) if dense.ndim == 2 else 0,
        "count": len(cache),
        "tokenizer": tokenizer,
        "augment": str(augment_dir.relative_to(hdd_root)),
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    log(f"索引を書きました：{out}")
    return meta
