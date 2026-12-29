"""その台本のために描いた絵を、オーナーがスマホで確かめるページ（koten scenes page）。

語りの順に、絵と、その絵が出ているあいだの語りを並べる。ChatGPT の絵（koten.visuals.screens）は、
文字と黒い猫を重ねた姿の画像で見せる。押した答えは、ページのデータベースの pictures/<鍵> に残る。
鍵は絵と語りの指紋（PictureSet.mark）なので、答えたあとで絵を描き直したり、語りが変わったり、番号が
ずれたりした絵には、前の「はい」を使わない（accept_answers）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from koten.visuals.moving import read_motion
from koten.visuals.pictures import Picture, PictureSet, accept_pictures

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


def pictures_page(found: PictureSet, images: Mapping[int, list[str]] | None = None) -> str:
    """images は、SVG でない絵の、絵の番号 → 見せる画像（ページからの相対パス）。"""
    items = []
    for p in found.pictures:
        issues = found.issues(p)
        svg = found.path(p).read_text("utf-8") if images is None and not issues else ""
        items.append(
            {
                "k": found.mark(p),
                "n": p.n,
                "name": p.label,
                "sha": found.sha(p),
                "chapter": p.chapter,
                "seconds": p.seconds,
                "title": p.title,
                "text": p.text,
                "before": p.before,
                "svg": own_ids(svg, p.name),
                "images": (images or {}).get(p.n, []),
                "moves": bool(svg) and read_motion(svg) is not None,
                "issues": issues,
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
    by_key = {found.mark(p): p for p in found.pictures}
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
            notes.append(f"{p.label}：直す　{a.get('note') or '（書き込みなし）'}")
    if unused:
        notes.append(f"いまの絵と語りに合わない答え {unused} 件は使わない")
    done = accept_pictures(found, sorted(yes), day=day) if yes else []
    if notes and not done:
        found.save()
    return done, notes
