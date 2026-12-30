"""民間の調査の数字を、資料とページごとに並べた見比べのページ（koten sources compare）。

民間の調査は、元の資料の画像も文も写さない（D-035）ので、オーナーが元の資料を開いて見比べる。1 件
ずつのページ（page.html）では同じ資料を何度も開くことになるので、同じページの数字を並べて出す。
押した結果の鍵と形は page.html と同じで、koten sources merge がそのまま取り込む。
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

from koten.sources.check import SourcesError

TEMPLATE = Path(__file__).with_name("compare.html")
_PAGE = re.compile(r"(\d+)ページ(?:（PDFの(\d+)ページ目）)?")


@dataclass
class Row:
    item: dict[str, Any]
    look: str  # 見る所（どの表・図の、どの行か）


@dataclass
class Page:
    said: str  # 「19 ページ」（ページの番号の無い資料は空）
    link: str
    rows: list[Row] = field(default_factory=list)


@dataclass
class Doc:
    title: str
    url: str
    pages: list[Page]


def _place(where: str, url: str) -> tuple[int, Page, str]:
    """台帳の「どこに書いてあるか」の 1 文目から、ページの番号・開くページ・見る所。
    印刷と PDF で番号が違えば、PDF の番号で開く。"""
    first = where.partition("。")[0].strip()
    m = _PAGE.search(first)
    if m is None:
        return 0, Page("", url), first
    n = int(m[2] or m[1])
    said = f"{m[1]} ページ" + (f"（PDF の {m[2]} ページ目）" if m[2] else "")
    return n, Page(said, f"{url}#page={n}"), first[m.end() :].removeprefix("の")


def groups(items: Sequence[dict[str, Any]]) -> list[Doc]:
    """ページの項目（check.page_items）のうち、民間の調査の数字を、資料 → ページの順に並べる。"""
    docs: dict[str, dict[int, Page]] = {}
    for it in items:
        if it["kind"] != "stat" or not it.get("private"):
            continue
        n, page, look = _place(it["where"], it["url"])
        docs.setdefault(it["url"], {}).setdefault(n, page).rows.append(Row(it, look))
    out = []
    for url, pages in docs.items():
        names = Counter(r.item["f"]["survey"] for p in pages.values() for r in p.rows)
        out.append(Doc(names.most_common(1)[0][0], url, [pages[n] for n in sorted(pages)]))
    return out


def _button(value: str, text: str) -> str:
    return f'<button type="button" value="{value}" aria-pressed="false">{text}</button>'


def _row(r: Row, doc: Doc) -> str:
    f, k = r.item["f"], escape(r.item["k"])
    survey = "" if f["survey"] == doc.title else f"{f['survey']}、"
    return (
        f'<li data-k="{k}"><p class="num">{escape(f["value"] + f["unit"])}</p><div>'
        f"<p>{escape(f['label'])}</p>"
        f'<p class="small">{escape(survey)}{escape(f["year"])}年の調査</p>'
        f'<p class="small"><b>見る所</b>{escape(r.look)}</p>'
        f'<div class="press">{_button("ok", "合っている")}{_button("ng", "違う")}</div>'
        f'<label class="note" hidden>どこが違いましたか（書かなくてもよい）<textarea id="{k}-note" '
        'rows="2"></textarea></label></div></li>'
    )


def _doc(d: Doc) -> str:
    body = "".join(
        f'<a class="open" href="{escape(p.link)}" target="_blank" rel="noopener">'
        f"{p.said + 'を開く' if p.said else '資料を開く'}</a>"
        f"<ul>{''.join(_row(r, d) for r in p.rows)}</ul>"
        for p in d.pages
    )
    n = sum(len(p.rows) for p in d.pages)
    return f'<section><h2>{escape(d.title)}</h2><p class="small">数字 {n} 個</p>{body}</section>'


def build_compare(items: Sequence[dict[str, Any]], title: str = "") -> str:
    """見比べのページ（HTML）。title は動画の題。民間の調査の数字が無ければ SourcesError。"""
    docs = groups(items)
    if not docs:
        raise SourcesError("見比べる民間の調査の数字はありません")
    n = sum(len(p.rows) for d in docs for p in d.pages)
    video = f"動画「{escape(title)}」" if title else "動画"
    html = TEMPLATE.read_text("utf-8").replace("{{COUNT}}", str(n)).replace("{{VIDEO}}", video)
    return html.replace("{{DOCS}}", "\n".join(map(_doc, docs)))
