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
from koten.script.placeholders import PLACEHOLDER, PROPOSAL_KINDS

LISTENER_KIND = "listener"
LISTENER_SLOTS = ("open", "after_stat", "after_story")
LISTENER_MAX = 8  # 1 回に置く猫の言葉の数の上限
CAT_PREFIX = "猫："  # 字幕で猫の文の頭に付ける

_STAT_ROLES = ("stats_past", "stats_now")  # 数字の 2 つの章（頭の問いは、先に来る章だけに置く）
_ROLE_SLOTS: dict[str, tuple[str, ...]] = {
    "study": ("open",),
    "story": ("after_story",),
    **dict.fromkeys(COPING_ROLES, ("open",)),
}


def listener_on(plan: dict[str, Any]) -> bool:
    """企画が猫を入れる指定か。"""
    return plan.get("listener") is True


def is_listener(seg: dict[str, Any]) -> bool:
    return seg.get("kind") == LISTENER_KIND


def plan_slots(plan: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """企画の章の ID → その章で置ける鍵（企画の章の順）。猫を入れない企画は空。

    はじめの章・おわりの章・opening・ending・recap には置かない。数字の章は、先の章だけ章の頭にも
    置く。対処法の章は、どの答えの章にも 1 つ。合計が LISTENER_MAX を超えたら、後ろの章の鍵（章の
    中は最後の鍵）から外す。"""
    if not listener_on(plan):
        return {}
    chapters = plan.get("chapters") or []
    slots: dict[str, list[str]] = {}
    stat_seen = False
    for ch in chapters[1:-1]:
        role = ch.get("role")
        keys = _ROLE_SLOTS.get(role, ())
        if role in _STAT_ROLES:
            keys = ("after_stat",) if stat_seen else ("open", "after_stat")
            stat_seen = True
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
            if _is_narration(seg) and _kinds(seg) & set(PROPOSAL_KINDS):
                return None if _kinds(seg) & {"question", "question2"} else i
        return None
    for i, seg in enumerate(segs):
        if seg.get("kind") == "transition":
            return i + 1
    return 0


def _pos_after_stat(segs: list[dict[str, Any]]) -> int | None:
    for i, seg in enumerate(segs):
        # 数の画面と間は stat_value・stat_year から出る。名前・出典だけの段落のあとには置かない
        if _is_narration(seg) and _kinds(seg) & {"stat_value", "stat_year"}:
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


# 書き手への指示（猫を入れる回の、置ける所のある章だけに渡す。決まった文。手本の文は書かない：
# 写させないため）
S_LISTENER_GUIDE = (
    "この章には、聞き手の猫の合いの手を入れる。"
    "猫は、見ている人の驚き・気持ち・素朴な問いを、語り手より先に口にする役。\n"
    "- 猫が言ってよいのは、驚き・気持ち・素朴な問いだけ\n"
    "- 猫は、数字（0〜9・０〜９と、数を表す言葉）・年・研究・調査・提案・"
    "事実（人名・作品名・地名・出来事）・評価（多い・少ない・すごい・効きそう など）を言わない。"
    "記号（{{…}}）も入れない\n"
    "- 猫は、語り手の言葉を言い直さない。語り手がこれから言うことを先取りして答えない\n"
    "- 猫は、前を指さない（「さっき」「前の章」・こそあど言葉）。"
    "指すものがあいまいな言い方もしない\n"
    "- 猫は、効き目を約束しない\n"
    "- くだけた言い方（です・ます体にしない）で、1 か所に 1〜2 文\n"
    "- 出力の listener に、下に書く鍵ごとに 1 か所ずつ書く。鍵の位置に合う内容にする\n"
    "- 猫の言葉のすぐあとの語りは、まずその言葉を受けてから先へ進む（問いには答え、気持ちには一言返"
    "す。猫の言葉を繰り返さない・猫を呼ばない）\n"
    "- 言い回しは毎回変える。同じ出だし・同じ終わりを繰り返さない"
)

_SLOT_NOTES = {
    "open": "open：章の頭（語りの前）。見ている人の素朴な問い",
    "after_stat": "after_stat：章で初めて数（値・年）の記号が出た段落のすぐあと。数字を聞いた驚き",
    "after_story": "after_story：物語の一節のあとの、最初の語りの段落のあと。聞いた気持ち",
}


# 対処法の章の open（位置も、言う中身も、章の頭とは違う）
_COPING_OPEN = (
    "open：提案の記号がある段落のすぐ前。この章の答えを聞いた人の、素朴な問いか、言い返したくなる気持"
    "ち。返事は、提案の記号と同じ段落の、はじめの文に書く（一つ前の段落に書くと、猫より先に返事が聞こ"
    "える）。答えと"
    "食い違うことを言わない（答えが「〜より先に、〜を決める」なら、後まわしと言ったほうをたずねない）。"
    "言い返したくなる気持ちにしたときは、「反対の声」はその猫の言葉への答えで済ませ、語りの中で別の反対"
    "の声を重ねない"
)


def listener_guide(slots: tuple[str, ...], role: str = "") -> str:
    """S_LISTENER_GUIDE に、この章で書く鍵とその位置の説明を足した文。"""
    said = {**_SLOT_NOTES, "open": _COPING_OPEN} if role in COPING_ROLES else _SLOT_NOTES
    notes = "\n".join(f"- {said[k]}" for k in slots if k in said)
    return f"{S_LISTENER_GUIDE}\n\nこの章で書く所：\n{notes}"


def chapter_schema(base: dict[str, Any], slots: tuple[str, ...]) -> dict[str, Any]:
    """書き手の出力の形に、必須の listener（鍵は slots、どれも必須の文字列）を足した写し。
    slots が空なら base をそのまま返す。"""
    if not slots:
        return base
    listener = {
        "type": "object",
        "properties": {k: {"type": "string"} for k in slots},
        "required": list(slots),
        "additionalProperties": False,
    }
    return {
        **base,
        "properties": {**base["properties"], "listener": listener},
        "required": [*base["required"], "listener"],
    }
