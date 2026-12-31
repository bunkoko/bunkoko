"""形式 S の画面の文字（章の screen の層）から、カードの中身を作る（段3-3）。

- 章の頭（transition）は章タイトルのカード、一節の段落は引用カード（同じ段落の事実の項目は
  一節の下の小さい補足 note）。作り方は A〜D の card_specs と同じ部品（prepare.py）。名言の段落も
  引用カード
- 数字の項目（stat）が 1 つだけで、ほかが出典（source）だけの段落は、今の統計のカード（比べる記号は
  折れ線、1 点は chart）。見出しは確かめた短い言い方（{{stat_name:鍵}}）
- いくつかの統計を 1 枚にまとめるグラフの行（頭が「折れ線：」「増減：」。「なぜ」の回）のある
  段落は、グラフのカード（graph_card）
- それ以外で項目のある段落は、項目を層の順に並べた文字のカード（screen_card）
- 項目の無い段落にはカードを作らない（語りに合う場面の絵。koten.visuals.scenes）
- 文は台本の記号のまま持っている。ここで Resolver に差し込む。解けない記号は
  UnresolvedPlaceholder のまま上げる
"""

from __future__ import annotations

from typing import Any

from koten.media.model import CardSpec
from koten.media.prepare import (
    quote_card_spec,
    saying_card_spec,
    stat_card_spec,
    title_card_spec,
)
from koten.script.graphs import Graph, read_graph
from koten.script.placeholders import Resolver, UnresolvedPlaceholder, is_saying, marks
from koten.script.s_layers import SOURCE_HEAD
from koten.script.s_marks import endpoints, mark


def _screen_by_seg(script: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    by: dict[str, list[dict[str, str]]] = {}
    for ch in script["chapters"]:
        for item in ch.get("screen") or []:
            by.setdefault(item["seg_id"], []).append(item)
    return by


def _stat_answer(text: str, resolver: Resolver) -> tuple[dict[str, Any], str]:
    """数字の項目の文から、統計の答えと見出しの鍵。比べる行（→）は、2 つの年の鍵を端にもつ
    比べる記号の答え、1 点は {{stat_name:鍵}} の鍵の答え。"""
    ck, name_key = _stat_keys(text, resolver)
    return resolver.stats[ck], name_key


def _stat_keys(text: str, resolver: Resolver) -> tuple[str, str]:
    """数字の項目の文から、統計の鍵（比べる行は比べる記号の鍵）と見出しの鍵。"""
    found = marks(text)
    name_key = next((k for kind, k in found if kind == "stat_name"), None)
    if name_key is None:
        raise UnresolvedPlaceholder(f"{text}：画面の数字の行に {{{{stat_name:鍵}}}} がありません")
    if "→" in text:
        ends = [k for kind, k in found if kind == "stat_value"][:2]
        for ck, s in resolver.stats.items():
            if len(ends) == 2 and s.get("kind") == "compare" and endpoints(ck) == ends:
                return ck, name_key
        raise UnresolvedPlaceholder(
            f"{text}：「→」で比べる2つの年に合う比べる記号が、この回の統計にありません"
        )
    if name_key not in resolver.stats:
        raise UnresolvedPlaceholder(f"{{{{stat_name:{name_key}}}}}：この回の統計にない鍵")
    return name_key, name_key


def _stat_card(seg_id: str, text: str, resolver: Resolver) -> CardSpec:
    answer, name_key = _stat_answer(text, resolver)
    spec = stat_card_spec(seg_id, answer)
    assert spec.stat is not None
    spec.stat["label"] = resolver.resolve(f"{{{{stat_name:{name_key}}}}}")
    return spec


def s_card_specs(
    script: dict[str, Any], resolver: Resolver, warnings: list[str] | None = None
) -> list[CardSpec]:
    """形式 S の台本のカードの中身。画面の文字の無い段落（場面の絵）には作らない。

    どこにも出ない画面の文字（段落の無い seg_id・章の頭の段落・一節の段落の事実以外）は、止めずに
    warnings に 1 文ずつ足す。一節の段落の物語の作品名・出典の行は、引用カードの出典と同じなので
    出さなくてよい（警告も無い）。"""
    screen = _screen_by_seg(script)
    out: list[CardSpec] = []
    seen: set[str] = set()
    for ch in script["chapters"]:
        for seg in ch["segments"]:
            sid = seg["seg_id"]
            seen.add(sid)
            items = screen.get(sid, [])
            visual = seg.get("visual") or {}
            if seg["kind"] == "transition":
                out.append(title_card_spec(seg, resolver))
                unused = items
            elif visual.get("type") == "quote_card" and visual.get("ref") in resolver.candidates:
                note = "　".join(resolver.resolve(i["text"]) for i in items if i["kind"] == "fact")
                out.append(quote_card_spec(seg, resolver.candidates[visual["ref"]], note))
                unused = [i for i in items if i["kind"] not in ("fact", "story", "source")]
            elif is_saying(seg):
                row = resolver.sayings.get(visual.get("ref") or "")
                if row is None:  # 止める文は、語りの記号と同じ
                    resolver.resolve(seg["text"])
                out.append(saying_card_spec(seg, row))
                unused = [i for i in items if i["kind"] != "source"]  # 出典はカードに出る
            else:
                unused = []
                if items:
                    out.append(_items_card(sid, items, resolver))
            for i in unused:
                _warn(warnings, sid, i, resolver)
    for sid, items in screen.items():
        if sid not in seen:
            for i in items:
                _warn(warnings, sid, i, resolver)
    return out


def _figures(items: list[dict[str, str]]) -> tuple[list[dict[str, str]], bool]:
    """数字の行（記号のある stat の項目。記号の無い stat の項目は年の注）と、そのどれもが、確かめた
    短い名前（{{stat_name:鍵}}）で始まる行か。「なぜ」の回は、名前を台本のファイルに書いた数字の行が
    ある（koten.why.build）。"""
    rows = [i for i in items if i["kind"] == "stat" and marks(i["text"])]
    return rows, bool(rows) and all("{{stat_name:" in i["text"] for i in rows)


def _single_stat(items: list[dict[str, str]]) -> str | None:
    """数字の項目が 1 つだけで、ほかが出典（と年の注）だけなら、その項目の文（グラフになる）。"""
    figures, named = _figures(items)
    others = [i for i in items if i["kind"] not in ("stat", "source")]
    return figures[0]["text"] if named and len(figures) == 1 and not others else None


def _graph(items: list[dict[str, str]]) -> Graph | None:
    """いくつかの統計を 1 枚にまとめるグラフの行があれば、その中身。"""
    found = (read_graph(i["text"]) for i in items if i["kind"] == "stat")
    return next((g for g in found if g), None)


def _graph_card(
    sid: str, graph: Graph, items: list[dict[str, str]], resolver: Resolver
) -> CardSpec:
    """グラフのカード。数と年は統計の行のまま、出典と注は台本の行。"""

    def point(key: str) -> dict[str, str]:
        label = resolver.resolve(mark("stat_year", key))  # 無い鍵は、ここで止まる
        s = resolver.stats[key]
        return {"year": str(s["year"]), "label": label, "value": str(s["value"])}

    def texts(kind: str) -> list[str]:
        return [resolver.resolve(i["text"]) for i in items if i["kind"] == kind]

    rows = [{"name": name, "points": [point(k) for k in keys]} for name, keys in graph.rows]
    stat = {
        "shape": graph.shape,
        "label": resolver.resolve(graph.title),
        "unit": resolver.stats[graph.rows[0][1][0]].get("unit") or "",
        "rows": rows,
        "source": "　".join(texts("source")),
        "notes": texts("note"),
    }
    return CardSpec(seg_id=sid, type="graph_card", stat=stat)


def s_chart_answers(script: dict[str, Any], resolver: Resolver) -> list[dict[str, Any]]:
    """画面でグラフになる統計の答え（s_card_specs の chart・line_chart と同じ段落）。
    台本で出てきた順。説明欄の「を加工して作成」はこれから作る。"""
    screen = _screen_by_seg(script)
    out: list[dict[str, Any]] = []
    for ch in script["chapters"]:
        for seg in ch["segments"]:
            items = screen.get(seg["seg_id"], [])
            if seg["kind"] in ("transition", "quote"):
                continue
            if (text := _single_stat(items)) is not None:
                out.append(_stat_answer(text, resolver)[0])
    return out


def s_graph_stats(script: dict[str, Any], resolver: Resolver) -> list[dict[str, Any]]:
    """いくつかの統計を 1 枚にまとめるグラフに使った統計。台本で出てきた順。"""
    graphs = (_graph(items) for items in _screen_by_seg(script).values())
    return [resolver.stats[k] for g in graphs if g for _, keys in g.rows for k in keys]


def _items_card(sid: str, items: list[dict[str, str]], resolver: Resolver) -> CardSpec:
    if graph := _graph(items):
        return _graph_card(sid, graph, items, resolver)
    if (text := _single_stat(items)) is not None:
        return _stat_card(sid, text, resolver)
    figures, named = _figures(items)
    lines = []
    notes = []
    for i in items:
        if named and i["kind"] == "source" and "{{stat_src:" in i["text"]:
            continue  # 章の数字をまとめた出典。この画面には、この画面の数字の出典だけを出す
        line = {"kind": i["kind"], "text": resolver.resolve(i["text"])}
        if i["kind"] == "senjin" and i["text"].startswith(SOURCE_HEAD):
            line["kind"] = "source"  # 前の版の台本は、昔の人の出典を senjin の項目で持つ
        # 注（年の注は、記号の無い数字の項目）は、出典の下の小さい字
        if i["kind"] == "note" or (i["kind"] == "stat" and i not in figures):
            line["kind"] = "note"
            notes.append(line)
        else:
            lines.append(line)
    if named:
        lines.append({"kind": "source", "text": resolver.resolve(_own_source(figures, resolver))})
    at = max((n for n, x in enumerate(lines) if x["kind"] == "source"), default=len(lines) - 1)
    lines[at + 1 : at + 1] = notes
    return CardSpec(seg_id=sid, type="screen_card", lines=lines)


def _own_source(figures: list[dict[str, str]], resolver: Resolver) -> str:
    """この画面の数字の統計の出典の行（記号のまま）。同じ調査（調査名・作成者）は 1 度だけ。"""
    keys: list[str] = []
    seen: set[tuple[str, str]] = set()
    for i in figures:
        ck, _ = _stat_keys(i["text"], resolver)
        entry = resolver.stats[ck]
        pair = (entry.get("survey") or "", entry.get("publisher") or "")
        if pair not in seen:
            seen.add(pair)
            keys.append(f"{{{{stat_src:{ck}}}}}")
    return f"{SOURCE_HEAD}{'・'.join(keys)}"


def _warn(warnings: list[str] | None, sid: str, item: dict[str, str], resolver: Resolver) -> None:
    if warnings is None:
        return
    try:
        text = resolver.resolve(item["text"])
    except UnresolvedPlaceholder:
        text = item["text"]  # 警告のために止めない（記号のまま見せる）
    warnings.append(
        f"{sid} の画面の文字『{text}』が、どの画面にも出ていません"
        "（台本の画面の文字と段落の対応を見直す）"
    )
