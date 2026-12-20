"""聞き手の猫の合いの手の置き場所（形式 S）。

置き場所はプログラムが決め、言葉は書き手（AI）が書く。ここでは次の 2 つだけを決める。
- plan_slots：企画の章ごとに、猫の言葉を置ける鍵（open・after_stat・after_story）。
- place：章の段（ID を振る前の形）に、鍵ごとの決まった位置へ猫の段を差し込む。
位置が見つからない鍵は、黙って置かない（猫の段を足さない）。
猫を入れない企画（plan["listener"] が True でない）は、鍵が空で、今の台本と同じ。
"""

from __future__ import annotations

from typing import Any

from koten.plan.planner import COPING_ROLES
from koten.script.placeholders import PLACEHOLDER, STAT_KINDS

LISTENER_KIND = "listener"
LISTENER_SLOTS = ("open", "after_stat", "after_story")
LISTENER_MAX = 8  # 1 回に置く猫の言葉の数の上限
CAT_PREFIX = "猫："  # 字幕で猫の文の頭に付ける

_ROLE_SLOTS: dict[str, tuple[str, ...]] = {
    "stats_past": ("open", "after_stat"),
    "stats_now": ("open", "after_stat"),
    "study": ("open",),
    "story": ("open", "after_story"),
}


def listener_on(plan: dict[str, Any]) -> bool:
    """企画が猫を入れる指定か。"""
    return plan.get("listener") is True


def is_listener(seg: dict[str, Any]) -> bool:
    return seg.get("kind") == LISTENER_KIND


def plan_slots(plan: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """企画の章の ID → その章で置ける鍵（企画の章の順）。猫を入れない企画は空。

    はじめの章・おわりの章・opening・ending・recap には置かない。対処法の章は企画の順で最初の
    1 章だけ。合計が LISTENER_MAX を超えたら、後ろの章の鍵（章の中は最後の鍵）から外す。"""
    if not listener_on(plan):
        return {}
    chapters = plan.get("chapters") or []
    slots: dict[str, list[str]] = {}
    coping_taken = False
    for i, ch in enumerate(chapters):
        if i == 0 or i == len(chapters) - 1:
            continue
        role = ch.get("role")
        if role in COPING_ROLES:
            if coping_taken:
                continue
            coping_taken = True
            keys: tuple[str, ...] = ("open",)
        else:
            keys = _ROLE_SLOTS.get(role, ())
        if keys:
            slots[ch["chapter_id"]] = list(keys)
    over = sum(map(len, slots.values())) - LISTENER_MAX
    for cid in reversed(list(slots)):
        while over > 0 and slots[cid]:
            slots[cid].pop()
            over -= 1
        if not slots[cid]:
            del slots[cid]
    return {cid: tuple(keys) for cid, keys in slots.items()}


def _kinds(seg: dict[str, Any]) -> set[str]:
    return {m.group(1) for m in PLACEHOLDER.finditer(seg.get("text", ""))}


def _is_narration(seg: dict[str, Any]) -> bool:
    return seg.get("kind") == "narration"


def _pos_open(segs: list[dict[str, Any]], role: str) -> int | None:
    """挿す位置（その番号の段の前）。無ければ None。"""
    if role in COPING_ROLES:
        # 問いの前には置かず、提案の記号を含む最初の語りの段落の前（問いも同じ段落なら置かない）
        for i, seg in enumerate(segs):
            if _is_narration(seg) and "proposal" in _kinds(seg):
                return None if _kinds(seg) & {"question", "question2"} else i
        return None
    for i, seg in enumerate(segs):
        if seg.get("kind") == "transition":
            return i + 1
    return 0


def _pos_after_stat(segs: list[dict[str, Any]]) -> int | None:
    for i, seg in enumerate(segs):
        if _is_narration(seg) and _kinds(seg) & set(STAT_KINDS):
            return i + 1
    return None


def _pos_after_story(segs: list[dict[str, Any]], take_chapter: bool) -> int | None:
    quote = next((i for i, s in enumerate(segs) if s.get("kind") == "quote"), None)
    if quote is None:
        return None
    for i in range(quote + 1, len(segs)):
        if _is_narration(segs[i]):
            if take_chapter and i == len(segs) - 1:
                return None  # 人の一言の章の最後の段落のあとには置かない
            return i + 1
    return None


def place(
    segments: list[dict[str, Any]],
    role: str,
    slots: tuple[str, ...],
    lines: dict[str, str],
    *,
    take_chapter: bool,
) -> list[dict[str, Any]]:
    """ID の無い段の並びに猫の段を差し込んだ、新しい並びを返す（入力は変えない）。"""
    inserts: list[tuple[int, int, dict[str, Any]]] = []
    for order, key in enumerate(LISTENER_SLOTS):
        text = (lines.get(key) or "").strip()
        if key not in slots or not text:
            continue
        if key == "open":
            pos = _pos_open(segments, role)
        elif key == "after_stat":
            pos = _pos_after_stat(segments)
        else:
            pos = _pos_after_story(segments, take_chapter)
        if pos is not None:
            inserts.append((pos, order, {"kind": LISTENER_KIND, "slot": key, "text": text}))
    out = list(segments)
    for pos, _, seg in sorted(inserts, key=lambda t: (t[0], t[1]), reverse=True):
        out.insert(pos, seg)
    return out
