"""形式 S の回の入り方と、数字の 2 つの章の順（2026-12-20 オーナー 質問2「はい」）。

YouTube の収益化の決まりは、同じ型で量産したように見える動画を例に挙げている
（docs/research/2026-12-20-youtube-ai-policy-check.md ①）。例え話の人物を回ごとに変えるのに加えて、
はじめの章の入り方（数字から・名言から・人の一場面から・回の問いから）と、数字の 2 つの章の順
（昔と比べてから今・今を見てから昔と比べる）を、直前の回と同じにならないように回す
（docs/superpowers/specs/2026-12-20-opening-order-variety.md）。「名言から」は、昔の人の短い言葉で動画を
始める入り方（2026-12-28 オーナー「はい」。docs/sayings.md）。回の答えに合う、オーナーが確かめた
名言がある回だけで選ぶ。

- normalize_layout：企画の layout を読む（無い企画は今までの形 LEGACY）
- choose_layout：新しい企画の入り方と順を、最近の形式 S の企画の layout から選ぶ
- choose_opening：layout の無い前の企画に書き足す入り方（順は昔と比べてから今のまま。章は
  並べ替えない）
- has_question：企画に回の問い（thesis の的の問い）があるか（無ければ「回の問いから」を選ばない）
- order_chapters：formats.yaml の章の並びを、順に合わせて並べる（今→昔なら stats_now を先に）
- layout_line：dry-run・書き手の材料に出す 1 行
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

OPENINGS = ("numbers", "saying", "scene", "question")
ORDERS = ("past_first", "now_first")
# 回す順（はじめての回はいちばん上＝今までと同じ形）。「名言から」を除いた並びは、名言の無い回が
# 今までどおりに回る順
LAYOUTS = (
    ("numbers", "past_first"),
    ("saying", "now_first"),
    ("scene", "now_first"),
    ("question", "past_first"),
    ("saying", "past_first"),
    ("numbers", "now_first"),
    ("scene", "past_first"),
    ("question", "now_first"),
)
LEGACY = {"opening": "numbers", "order": "past_first"}  # layout の無い前の企画（今までの形）
OPENING_LABELS = {
    "numbers": "数字から",
    "saying": "名言から",
    "scene": "人の一場面から",
    "question": "回の問いから",
}
ORDER_LABELS = {"past_first": "昔と比べてから今", "now_first": "今を見てから昔と比べる"}
STATS_PAIR = ("stats_past", "stats_now")  # 順で入れ替える 2 つの章


class LayoutError(ValueError):
    """企画の layout の形が違う。"""


def normalize_layout(raw: object) -> dict[str, str]:
    """企画の layout（opening・order）の写し。None は LEGACY（今までの形）。形が違えば
    LayoutError。"""
    if raw is None:
        return dict(LEGACY)
    if isinstance(raw, Mapping) and raw.get("opening") in OPENINGS and raw.get("order") in ORDERS:
        return {"opening": str(raw["opening"]), "order": str(raw["order"])}
    raise LayoutError(
        f"企画の入り方と数字の順の形が違う（{raw!r}。opening は {'・'.join(OPENINGS)}、"
        f"order は {'・'.join(ORDERS)}）"
    )


def _last_use(values: Sequence[object], value: object) -> int | None:
    """新しい順の並び values で value を最後に使った位置（0 がいちばん新しい）。使っていなければ
    None。"""
    return next((i for i, v in enumerate(values) if v == value), None)


def _rank(used_at: int | None, index: int) -> tuple[bool, int, int]:
    """使っていないものが先（同じなら決まった並びの順）、次に使ったのが古いもの。"""
    return (used_at is not None, -(used_at or 0), index)


def _allowed(opening: str, *, question: bool, saying: bool) -> bool:
    """この回で選べる入り方か（回の問いの無い回・合う名言の無い回では、その入り方を選ばない）。"""
    return {"question": question, "saying": saying}.get(opening, True)


def choose_layout(
    recent: Sequence[Mapping[str, Any] | None], *, question: bool, saying: bool = False
) -> dict[str, str]:
    """次の企画の入り方と順。recent は前の形式 S の企画の layout（新しい順。None は LEGACY）。

    1. question が False（回の問いの記号が無い）なら「回の問いから」を、saying が False（回の答えに
       合う名言が無い）なら「名言から」を除く
    2. 直前（recent[0]）と入り方も順も違うものだけにする（残らなければ順だけ違うもの。それも
       無ければ全部）
    3. 使っていないものを先に（LAYOUTS の順）、次に使ったのが古いものの順に並べ、先頭を返す"""
    pairs = [(x["opening"], x["order"]) for x in (normalize_layout(r) for r in recent)]
    pool = [lay for lay in LAYOUTS if _allowed(lay[0], question=question, saying=saying)]
    if pairs:
        last_o, last_r = pairs[0]
        pool = (
            [lay for lay in pool if lay[0] != last_o and lay[1] != last_r]
            or [lay for lay in pool if lay[1] != last_r]
            or pool
        )
    best = min(pool, key=lambda lay: _rank(_last_use(pairs, lay), LAYOUTS.index(lay)))
    return {"opening": best[0], "order": best[1]}


def choose_opening(recent: Sequence[Mapping[str, Any] | None], *, question: bool) -> dict[str, str]:
    """layout の無い前の企画に書き足す入り方（順は past_first に決める。章は並べ替えない）。
    入り方だけを、choose_layout と同じ並べ方で選ぶ：直前と違う入り方 → 使っていないもの（OPENINGS
    の順）→ 使ったのが古いもの。question が False なら「回の問いから」を除く。「名言から」は、企画に
    名言が無いのでいつも除く。"""
    openings = [normalize_layout(r)["opening"] for r in recent]
    pool = [o for o in OPENINGS if _allowed(o, question=question, saying=False)]
    if openings:
        pool = [o for o in pool if o != openings[0]] or pool
    best = min(pool, key=lambda o: _rank(_last_use(openings, o), OPENINGS.index(o)))
    return {"opening": best, "order": "past_first"}


def has_question(plan: Mapping[str, Any]) -> bool:
    """企画に回の問い（thesis の的の鍵と問いの文）があるか。s_marks の _main_target と同じ的。"""
    thesis = plan.get("thesis") or {}
    return bool(thesis.get("target_id") and thesis.get("question_first"))


def order_chapters(specs: Sequence[Mapping[str, Any]], order: str) -> list[Mapping[str, Any]]:
    """formats.yaml の章の並び（昔→今）を順に合わせる：now_first なら stats_past と stats_now の
    位置を入れ替える（ほかの章はそのまま）。"""
    out = list(specs)
    if order != "now_first":
        return out
    at = [i for i, c in enumerate(out) if c.get("role") in STATS_PAIR]
    if len(at) == 2:
        i, j = at
        out[i], out[j] = out[j], out[i]
    return out


def layout_line(layout: Mapping[str, Any]) -> str:
    """dry-run と書き手の材料に出す 1 行。"""
    lay = normalize_layout(layout)
    return f"入り方：{OPENING_LABELS[lay['opening']]}／数字の順：{ORDER_LABELS[lay['order']]}"
