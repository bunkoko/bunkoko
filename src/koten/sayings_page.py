"""名言の一覧を、オーナーがスマホで確かめるページ（koten sayings page）。

1 つずつ、動画に出る形（縦書きの言葉と出典）・言葉のあとに読む一文・意味を並べる。押した答えは、
ページのデータベースの sayings/<ID> に残る。言葉と出典の指紋（sha）も一緒に残すので、答えたあとで
直した行には、前の「はい」を使わない（accept_answers）。
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from koten.sayings import Saying, SayingsError, accept_sayings, saying_sha

TEMPLATE = Path(__file__).with_name("sayings_page.html")
ITEMS_MARK = "/*ITEMS*/[]"
EXAMPLE_HEAD = "例："  # note のこの続きは、言葉のあとの語りの例としてページに出す


def _example(note: str) -> str:
    head, found, rest = note.partition(EXAMPLE_HEAD)
    return rest.strip() if found else ""


def sayings_page(rows: Sequence[Saying], worries: Mapping[str, str]) -> str:
    """worries は、的の鍵 → 悩みの文（出す悩みを言葉で見せる）。"""
    items = [
        {
            "k": s.saying_id,
            "sha": saying_sha(s),
            "text": s.text_ja,
            "about": s.about_ja,
            "source": s.source_ja,
            "where": s.source_where,
            "url": s.source_url,
            "meaning": s.meaning_ja,
            "example": _example(s.note),
            "worries": [worries.get(t, t) for t in s.targets] or list(s.themes),
            "ok": s.owner_ok(),
        }
        for s in rows
    ]
    html = TEMPLATE.read_text("utf-8")
    if html.count(ITEMS_MARK) != 1:
        raise ValueError(f"{TEMPLATE.name} に差し込む印 {ITEMS_MARK} がない")
    return html.replace(ITEMS_MARK, json.dumps(items, ensure_ascii=False).replace("<", "\\u003c"))


def accept_answers(
    rows: Sequence[Saying], answers: Mapping[str, Any] | Iterable[Any], *, day: str
) -> tuple[list[Saying], list[str], list[str]]:
    """ページで押した答え（データベースの sayings を JSON にしたもの）を入れる。

    （印を付けた並び・「はい」の ID・使わなかった答えと「使わない」の説明）を返す。"""
    by_id = {s.saying_id: s for s in rows}
    yes: list[str] = []
    notes: list[str] = []
    for a in list(answers.values() if isinstance(answers, Mapping) else answers):
        a = a.get("data", a) if isinstance(a, Mapping) else {}
        s = by_id.get(str(a.get("k")))
        if s is None:
            raise SayingsError(f"名言の台帳に無い行の答えがあります（{a.get('k')}）")
        if a.get("sha") != saying_sha(s):
            notes.append(f"{s.saying_id}：答えたあとで直した行なので、もう一度確かめる")
        elif a.get("v") == "ok":
            yes.append(s.saying_id)
        else:
            notes.append(f"{s.saying_id}：使わない　{a.get('note') or '（書き込みなし）'}")
    return accept_sayings(rows, yes, day=day), yes, notes
