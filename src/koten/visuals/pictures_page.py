"""その台本のために描いた絵を、オーナーがスマホで確かめるページ（koten scenes page）。

語りの順に、絵と、その絵が出ているあいだの語りを並べる。押した答えは、ページのデータベースの
pictures/<絵の番号> に残る。絵の指紋（sha）も一緒に残すので、答えたあとで描き直した絵には、前の
「はい」を使わない（accept_answers）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from koten.visuals.pictures import Picture, PicturesError, PictureSet, accept_pictures, picture_rows

TEMPLATE = Path(__file__).with_name("pictures_page.html")
ITEMS_MARK = "/*ITEMS*/[]"
EPISODE_MARK = '/*EPISODE*/""'


def _script_json(value: Any) -> str:
    """<script> の中に置ける JSON。"""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def _own_ids(svg: str, name: str) -> str:
    """1 枚のページに並べても混ざらないように、SVG の中の id の頭に絵の番号を付ける。"""
    svg = re.sub(r'\bid="([^"]+)"', rf'id="p{name}-\1"', svg)
    return re.sub(r"url\(#([^)]+)\)", rf"url(#p{name}-\1)", svg)


def pictures_page(found: PictureSet) -> str:
    items = []
    for row in picture_rows(found):
        p: Picture = row["picture"]
        items.append(
            {
                "k": p.name,
                "n": p.n,
                "sha": found.sha(p),
                "chapter": p.chapter,
                "seconds": p.seconds,
                "title": p.title,
                "text": p.text,
                "before": p.before,
                "svg": "" if row["issues"] else _own_ids(row["svg"], p.name),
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

    「はい」の絵に印を付け、（印を付けた絵・使わなかった答えと「直す」の説明）を返す。
    """
    rows = list(answers.values() if isinstance(answers, Mapping) else answers)
    by_name = {p.name: p for p in found.pictures}
    yes: list[int] = []
    notes: list[str] = []
    for a in rows:
        a = a.get("data", a) if isinstance(a, Mapping) else {}
        p = by_name.get(str(a.get("k")))
        if p is None:
            raise PicturesError(f"この回に無い絵の答えがあります（{a.get('k')}）")
        if a.get("sha") != found.sha(p):
            notes.append(f"{p.n} 枚目：答えたあとで描き直した絵なので、もう一度確かめる")
        elif a.get("v") == "ok":
            yes.append(p.n)
        else:
            notes.append(f"{p.n} 枚目：直す　{a.get('note') or '（書き込みなし）'}")
    return accept_pictures(found, sorted(yes), day=day) if yes else [], notes
