"""その台本のために描いた絵を、オーナーがスマホで確かめるページ（koten scenes page）。

語りの順に、絵と、その絵が出ているあいだの語りを並べる。押した答えは、ページのデータベースの
pictures/<鍵> に残る。鍵は絵と語りの指紋（answer_key）なので、答えたあとで絵を描き直したり、語りが
変わったり、番号がずれたりした絵には、前の「はい」を使わない（accept_answers）。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from koten.visuals.pictures import Picture, PictureSet, accept_pictures, picture_rows

TEMPLATE = Path(__file__).with_name("pictures_page.html")
ITEMS_MARK = "/*ITEMS*/[]"
EPISODE_MARK = '/*EPISODE*/""'


def _script_json(value: Any) -> str:
    """<script> の中に置ける JSON。"""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def own_ids(svg: str, name: str) -> str:
    """1 枚のページに並べても混ざらないように、SVG の中の id の頭に絵の番号を付ける。"""
    svg = re.sub(r'\bid="([^"]+)"', rf'id="p{name}-\1"', svg)
    return re.sub(r"url\(#([^)]+)\)", rf"url(#p{name}-\1)", svg)


def answer_key(found: PictureSet, p: Picture) -> str:
    """答えの鍵：いまの絵と、その絵が出ているあいだの語りの指紋。"""
    return hashlib.sha256(f"{found.sha(p)}\n{p.text}".encode()).hexdigest()[:16]


def pictures_page(found: PictureSet) -> str:
    items = []
    for row in picture_rows(found):
        p: Picture = row["picture"]
        items.append(
            {
                "k": answer_key(found, p),
                "n": p.n,
                "sha": found.sha(p),
                "chapter": p.chapter,
                "seconds": p.seconds,
                "title": p.title,
                "text": p.text,
                "before": p.before,
                "svg": "" if row["issues"] else own_ids(row["svg"], p.name),
                "moves": row["motion"] is not None,
                "issues": row["issues"],
            }
        )
    html = TEMPLATE.read_text("utf-8")
    for mark, value in ((ITEMS_MARK, items), (EPISODE_MARK, found.episode_id)):
        if html.count(mark) != 1:
            raise ValueError(f"{TEMPLATE.name} に差し込む印 {mark} がない")
        html = html.replace(mark, _script_json(value))
    return html


def accept_answers(
    found: PictureSet, answers: Mapping[str, Any] | Iterable[Any], *, day: str
) -> tuple[list[Picture], list[str]]:
    """ページで押した答え（データベースの pictures を JSON にしたもの）を入れる。

    「はい」の絵に印を付け、「直す」の絵は前の印を外す。いまの絵と語りに合わない答えは使わない。
    （印を付けた絵・「直す」と使わなかった答えの説明）を返す。
    """
    rows = list(answers.values() if isinstance(answers, Mapping) else answers)
    by_key = {answer_key(found, p): p for p in found.pictures}
    yes: list[int] = []
    notes: list[str] = []
    unused = 0
    for a in rows:
        a = a.get("data", a) if isinstance(a, Mapping) else {}
        p = by_key.get(str(a.get("k")))
        if p is None:
            unused += 1
        elif a.get("v") == "ok":
            yes.append(p.n)
        else:
            p.checked_by = p.checked_at = p.checked_sha = ""
            notes.append(f"{p.n} 枚目：直す　{a.get('note') or '（書き込みなし）'}")
    if unused:
        notes.append(f"いまの絵と語りに合わない答え {unused} 件は使わない")
    done = accept_pictures(found, sorted(yes), day=day) if yes else []
    if notes and not done:
        found.save()
    return done, notes
