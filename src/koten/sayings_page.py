"""名言の一覧を、オーナーがスマホで確かめるページ（koten sayings page）。

1 つずつ、動画に出る形（縦書きの言葉と出典）・言葉のあとに読む一文・意味を並べる。押した答えは、
ページのデータベースの sayings/<ID> に残る。言葉と出典の指紋（sha）も一緒に残すので、答えたあとで
直した行には、前の「はい」を使わない（accept_answers）。

最近の外国の人の言葉（引用の行）には、元の言葉と、公式のページの同じ所を開くリンクも出す。オーナーが
「同じだった」を押すまで、「はい」は押せない。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

from koten.sayings import Saying, SayingsError, accept_sayings, saying_sha

TEMPLATE = Path(__file__).with_name("sayings_page.html")
ITEMS_MARK = "/*ITEMS*/[]"
RUN = 4  # ページの中の場所を指すのに要る、続いた語の数


def jump_url(url: str, original: str) -> str:
    """公式のページの、元の言葉の所を開くリンク（同じ文があれば、ブラウザが色を付ける）。

    引用符と省略の「'」はページによって字が違うので、それの無い、いちばん長く続いた語で指す。短い
    言葉は、ページの頭を開く。"""
    runs = [x.split() for x in re.split(r"\S*['’‘\"“”]\S*", original)]
    longest = max(runs, key=len)
    if len(longest) < RUN:
        return url
    # 「-」は、場所を指す書き方の記号と紛れるので、字の番号で書く
    return f"{url}#:~:text={quote(' '.join(longest), safe='').replace('-', '%2D')}"


def sayings_page(rows: Sequence[Saying], worries: Mapping[str, str]) -> str:
    """worries は、的の鍵 → 悩みの文（出す悩みを言葉で見せる）。最近の人の言葉を先に並べる。"""
    items = [
        {
            "k": s.saying_id,
            "sha": saying_sha(s),
            "text": s.shown,
            "about": s.about_ja,
            "source": s.source_ja,
            "where": s.source_where,
            "original": s.original,
            "url": jump_url(s.source_url, s.original) if s.quoted else s.source_url,
            "meaning": s.meaning_ja,
            "gloss": s.gloss_ja,
            "example": s.example,
            "worries": [worries.get(t, t) for t in s.targets] or list(s.themes),
            "ok": s.owner_ok(),
        }
        for s in sorted(rows, key=lambda s: not s.quoted)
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
        elif a.get("v") != "ok":
            notes.append(f"{s.saying_id}：使わない　{a.get('note') or '（書き込みなし）'}")
        elif s.quoted and a.get("read") is not True:
            notes.append(f"{s.saying_id}：元の言葉を公式のページと見比べた印が無いので、使わない")
        else:
            yes.append(s.saying_id)
    return accept_sayings(rows, yes, day=day, read=yes), yes, notes
