"""名言の台帳の行を、青空文庫の一覧と本文で確かめ直す（koten sayings check）。

- 作品の番号・人・初出が、青空文庫の一覧と合うか
- 権利を license.py で判定し直して、台帳の判定と同じか（R1・R3・R4。訳した人の没年も見る）
- 言葉が本文に一字ずつあるか
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from koten.ingest.aozora import (
    AOZORA_SITE,
    AozoraWork,
    judge_license,
    mirror_url,
    text_rel_path,
)
from koten.ingest.review import AozoraReview
from koten.license import may_store_text
from koten.net import Fetcher
from koten.normalize.aozora import parse, read_zip_text
from koten.sayings import WORK_ID, Saying, check_text


def work_text(w: AozoraWork, fetcher: Fetcher, base_url: str | None = None) -> str | None:
    """作品の本文（ふりがなと注記を除いたもの）。手元に無ければ 1 つだけ取る。本文のファイルが
    無い作品は None。"""
    rel = text_rel_path(w.text_url)
    if rel is None:
        return None
    path: Path = fetcher.raw_dir / rel
    if not path.exists():
        path, _ = fetcher.fetch(mirror_url(w.text_url, base_url or AOZORA_SITE), rel)
    return parse(read_zip_text(path)).text_orig


def check_sources(
    rows: Sequence[Saying],
    listed: Mapping[str, AozoraWork],
    text_of: Callable[[AozoraWork], str | None],
    review: AozoraReview | None = None,
) -> list[str]:
    """台帳の行の問題（空なら、すべて本文と権利が合う）。"""
    out = []
    for s in rows:
        m = WORK_ID.match(s.work_id)
        w = listed.get(m[1]) if m else None
        if w is None:
            out.append(f"{s.saying_id}：青空文庫の一覧に無い作品（{s.work_id}）")
            continue
        found = []
        if w.title != s.source_title:
            found.append(f"作品の題が違う（一覧は『{w.title}』）")
        authors = {f"aozora:person:{int(p['person_id'])}" for p in w.persons}
        if s.person_id and s.person_id not in authors:
            found.append(f"人の番号が、この作品の人ではない（{s.person_id}）")
        if s.first_pub != w.first_pub:
            found.append(f"初出が違う（一覧は「{w.first_pub or '空'}」）")
        lic, why = judge_license(w, review)
        if str(lic) != s.license:
            found.append(f"権利の判定が違う（いまの判定は {lic}：{why}）")
        if not may_store_text(lic):
            found.append(f"この作品の本文は使えない（{lic}：{why}）")
        else:
            body = text_of(w)
            if body is None:
                found.append("本文のファイルが青空文庫に無い")
            elif issue := check_text(s, body):
                found.append(issue.partition("：")[2])
        out += [f"{s.saying_id}：{x}" for x in found]
    return out
