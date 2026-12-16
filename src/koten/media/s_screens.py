"""形式 S の画面の文字（章の screen の層）から、カードの中身を作る（段3-3）。

- 章の頭（transition）は章タイトルのカード、一節の段落は引用カード（同じ段落の事実の項目は
  一節の下の小さい補足 note）。作り方は A〜D の card_specs と同じ部品（prepare.py）
- 数字の項目（stat）が 1 つだけで、ほかが出典（source）だけの段落は、今の統計のカード（比べる記号は
  折れ線、1 点は chart）。見出しは確かめた短い言い方（{{stat_name:鍵}}）
- それ以外で項目のある段落は、項目を層の順に並べた文字のカード（screen_card）
- 項目の無い段落にはカードを作らない（写真）
- 文は台本の記号のまま持っている。ここで Resolver に差し込む。解けない記号は
  UnresolvedPlaceholder のまま上げる
"""

from __future__ import annotations

from typing import Any

from koten.media.model import CardSpec
from koten.media.prepare import (
    quote_card_spec,
    stat_card_spec,
    title_card_spec,
)
from koten.script.placeholders import Resolver, UnresolvedPlaceholder, marks
from koten.script.s_marks import endpoints


def _screen_by_seg(script: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    by: dict[str, list[dict[str, str]]] = {}
    for ch in script["chapters"]:
        for item in ch.get("screen") or []:
            by.setdefault(item["seg_id"], []).append(item)
    return by


def _stat_answer(text: str, resolver: Resolver) -> tuple[dict[str, Any], str]:
    """数字の項目の文から、統計の答えと見出しの鍵。比べる行（→）は、2 つの年の鍵を端にもつ
    比べる記号の答え、1 点は {{stat_name:鍵}} の鍵の答え。"""
    found = marks(text)
    name_key = next((k for kind, k in found if kind == "stat_name"), None)
    if name_key is None:
        raise UnresolvedPlaceholder(f"{text}：画面の数字の行に {{{{stat_name:鍵}}}} がありません")
    if "→" in text:
        ends = [k for kind, k in found if kind == "stat_value"][:2]
        for ck, s in resolver.stats.items():
            if len(ends) == 2 and s.get("kind") == "compare" and endpoints(ck) == ends:
                return s, name_key
        raise UnresolvedPlaceholder(
            f"{text}：「→」で比べる2つの年に合う比べる記号が、この回の統計にありません"
        )
    if name_key not in resolver.stats:
        raise UnresolvedPlaceholder(f"{{{{stat_name:{name_key}}}}}：この回の統計にない鍵")
    return resolver.stats[name_key], name_key


def _stat_card(seg_id: str, text: str, resolver: Resolver) -> CardSpec:
    answer, name_key = _stat_answer(text, resolver)
    spec = stat_card_spec(seg_id, answer)
    assert spec.stat is not None
    spec.stat["label"] = resolver.resolve(f"{{{{stat_name:{name_key}}}}}")
    return spec


def s_card_specs(
    script: dict[str, Any], resolver: Resolver, warnings: list[str] | None = None
) -> list[CardSpec]:
    """形式 S の台本のカードの中身。写真の段落には作らない。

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
            else:
                unused = []
                if items:
                    out.append(_items_card(sid, items, resolver))
            for i in unused:
                _warn(warnings, sid, i)
    for sid, items in screen.items():
        if sid not in seen:
            for i in items:
                _warn(warnings, sid, i)
    return out


def _items_card(sid: str, items: list[dict[str, str]], resolver: Resolver) -> CardSpec:
    named = [i for i in items if i["kind"] == "stat" and "{{stat_name:" in i["text"]]
    others = [i for i in items if i["kind"] not in ("stat", "source")]
    if len(named) == 1 and not others:
        return _stat_card(sid, named[0]["text"], resolver)
    lines = [{"kind": i["kind"], "text": resolver.resolve(i["text"])} for i in items]
    return CardSpec(seg_id=sid, type="screen_card", lines=lines)


def _warn(warnings: list[str] | None, sid: str, item: dict[str, str]) -> None:
    if warnings is not None:
        warnings.append(f"{sid} の画面の文字（{item['kind']}）が、どの段落にも出ていません")
