"""形式 S の台本の推敲役（prompts/s_polish_v2.md）。2026-12-23 オーナー「台本はyomiyasuで推敲して
ほしい」。

推敲のスキル yomiyasu（MIT。prompts/yomiyasu に写した版）の決まりで、検査と判定役を通った章の語りの
段落を直させる。直すのは AI が書いたつなぎの文だけで、記号（{{種類:鍵}}）は、数も順も変えさせない
（変えた段落の直しは捨てる）。見出し・物語の原文・猫の段は渡さない。

直した章を使うかは流れ（s_run）が決める：プログラムの検査・長さ・判定役にもう一度通し、通らなければ
推敲の前の章のままにする。

コメントへの問いかけ（説明欄に出る、AI が書いた文）も同じ推敲役で直す（2026-12-23 オーナー「概要欄も
yomiyasuで推敲してください」）。説明欄の決まった文は人が推敲した文で、確かめた文は直さない。
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from koten.llm import ChatLLM, fill, load_prompt, parse_json_object
from koten.plan.persona import persona_line
from koten.script.data import EpisodeData
from koten.script.gates import resolver_for
from koten.script.placeholders import PLACEHOLDER, marks
from koten.script.s_listener import is_listener
from koten.script.s_marks import mark
from koten.script.s_writer import NO_PREVIOUS, _resolved, persona_of

YOMIYASU_VERSION = "3.6.0"
RULES_FROM, RULES_TO = "## 1. 基本原則", "## 2. 実行手順"
CATALOG_CHAPTERS = (1, 6, 8)  # slop-catalog.md の章：比喩の動詞・前置きと結び・成り立たない比喩
QUESTION_TITLE = "コメントへの問いかけ（声では読まず、説明欄の終わりに一文で出す）"
TRIES = 2  # 答えの JSON を読めなかったときに聞き直す回数（初めの 1 回を含む）

POLISH_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "text": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["n", "text", "why"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["changes"],
    "additionalProperties": False,
}


@dataclass
class Polished:
    chapter: dict[str, Any]  # 直しを入れた章（直しが無ければ、元の章と同じ中身）
    changes: list[dict[str, str]] = field(default_factory=list)  # seg_id・before・after・why
    dropped: list[str] = field(default_factory=list)  # 捨てた直しとそのわけ
    unreadable: bool = False  # 答えを読めなかった


def _read(prompts_dir: Path, name: str) -> str:
    return (prompts_dir / "yomiyasu" / name).read_text("utf-8").strip()


def yomiyasu_rules(prompts_dir: Path) -> str:
    """写した SKILL.md の「1. 基本原則」（手順と出力の形は、道具を使わない推敲役には渡さない）。"""
    text = _read(prompts_dir, "SKILL.md")
    start, end = text.find(RULES_FROM), text.find(RULES_TO)
    if start < 0 or end < start:
        raise ValueError(f"prompts/yomiyasu/SKILL.md に「{RULES_FROM}」「{RULES_TO}」が無い")
    return text[start:end].strip()


def yomiyasu_catalog(prompts_dir: Path) -> str:
    """写した slop-catalog.md のうち、語りで使う章（CATALOG_CHAPTERS）。"""
    chapters = re.split(r"(?m)^(?=## )", _read(prompts_dir, "slop-catalog.md"))
    out = []
    for n in CATALOG_CHAPTERS:
        found = next((c for c in chapters if c.startswith(f"## {n}. ")), None)
        if found is None:
            raise ValueError(f"prompts/yomiyasu/slop-catalog.md に {n} 章が無い")
        out.append(found.strip().removesuffix("---").strip())
    return "\n\n".join(out)


def _marks_in_order(text: str) -> list[tuple[str, str]]:
    """段落の記号（重なりも数える）。"""
    return [(m.group(1), m.group(2).strip()) for m in PLACEHOLDER.finditer(text)]


def change_problem(before: str, after: str) -> str | None:
    """直した段落を使えないわけ。使えるなら None。"""
    if not after:
        return "空の段落にした"
    if "\n" in after:
        return "段落を分けた"
    if _marks_in_order(before) != _marks_in_order(after):
        return "記号を変えた"
    rest = PLACEHOLDER.sub("", after)
    if "{{" in rest or "}}" in rest:
        return "記号の形が崩れた"
    return None


def _shown(segments: list[dict[str, Any]]) -> list[str]:
    """推敲役に見せる段落の行。語りの段落に番号を付け、猫の言葉と、物語の原文が入る所は、番号の無い行で
    置かれた所に出す（見せないと、猫への返事や、原文の前後の知らせが唐突な文に見えて、消されたり別の
    話に変えられたりする）。"""
    lines, n = [], 0
    for seg in segments:
        if is_listener(seg):
            lines.append(
                f"（ここで黒い猫が「{seg['text']}」と言う。すぐあとの段落は、猫の言葉への返事から"
                "始まる。猫の言葉は直さない）"
            )
        elif seg["kind"] == "narration":
            n += 1
            lines.append(f"{n}. {seg['text']}")
        elif any(kind == "quote" for kind, _ in marks(seg["text"])):  # 名言（saying）の段は除く
            lines.append(
                "（ここで、物語の原文を同じ声で読む。前の段落の、原文を読むと知らせる文と、すぐあとの"
                "段落のはじめの、原文が終わったと知らせる文は、消さない）"
            )
    return lines


class SPolisher:
    def __init__(self, llm: ChatLLM, prompts_dir: Path, prompt: str = "s_polish_v2"):
        self.llm = llm
        self.prompt = prompt
        system, self.user_tpl = load_prompt(prompts_dir, prompt)
        self.system = fill(
            system,
            rules=yomiyasu_rules(prompts_dir),
            essay=_read(prompts_dir, "doc-types-essay.md")
            + "\n\n"
            + _read(prompts_dir, "domains-essay.md"),
            catalog=yomiyasu_catalog(prompts_dir),
        )

    def polish(
        self,
        chapter: dict[str, Any],
        data: EpisodeData,
        *,
        previous_text: str,
        feedback: list[str],
    ) -> Polished:
        """章の語りの段落を推敲させ、使える直しを入れた章を返す（渡した章は変えない）。"""
        segs = [s for s in chapter["segments"] if s["kind"] == "narration"]
        out = Polished(copy.deepcopy(chapter))
        if not segs:
            return out
        user = self._user(chapter, segs, data, previous_text, feedback)
        got = self._ask(user)
        if got is None:
            out.unreadable = True
            return out
        by_id = {s["seg_id"]: s for s in out.chapter["segments"]}
        seen: set[int] = set()
        for item in got:
            n, after = item.get("n"), str(item.get("text") or "").strip()
            if not isinstance(n, int) or not 1 <= n <= len(segs) or n in seen:
                out.dropped.append(f"{n}番目：その番号の段落が無いか、2 度直した")
                continue
            seen.add(n)
            seg = segs[n - 1]
            before = seg["text"]
            if after == before:
                continue
            if problem := change_problem(before, after):
                out.dropped.append(f"{n}番目：{problem}")
                continue
            by_id[seg["seg_id"]]["text"] = after
            why = str(item.get("why") or "").strip()
            out.changes.append(
                {"seg_id": seg["seg_id"], "before": before, "after": after, "why": why}
            )
        return out

    def polish_question(self, text: str, data: EpisodeData, *, previous_text: str) -> Polished:
        """コメントへの問いかけ（説明欄の終わりに出る、書き手が書いた文）を、段落が一つの章として
        推敲させる。返す章の、ただ一つの段落が推敲したあとの問いかけ。"""
        seg = {"seg_id": "question", "kind": "narration", "text": text}
        chapter = {"title": QUESTION_TITLE, "role": "comment_prompt", "segments": [seg]}
        return self.polish(chapter, data, previous_text=previous_text, feedback=[])

    def _ask(self, user: str) -> list[dict[str, Any]] | None:
        for _ in range(TRIES):
            try:
                got = parse_json_object(self.llm.complete(self.system, user, POLISH_SCHEMA))
            except ValueError:
                continue
            changes = got.get("changes")
            if isinstance(changes, list) and all(isinstance(c, dict) for c in changes):
                return changes
        return None

    def _user(
        self,
        chapter: dict[str, Any],
        segs: list[dict[str, Any]],
        data: EpisodeData,
        previous_text: str,
        feedback: list[str],
    ) -> str:
        resolver = resolver_for(data)
        used = dict.fromkeys(m for s in segs for m in marks(s["text"]))
        inserted = [f"- {mark(*m)}＝{_resolved(mark(*m), resolver)}" for m in used]
        fb = ""
        if feedback:
            fb = (
                "\n前に直した語りが、台本の検査で止まった。元の段落から、次の問題を起こさないように"
                "直し直す（直せない段落は、そのままにする）：\n"
            ) + "\n".join(f"- {x}" for x in feedback)
        return fill(
            self.user_tpl,
            chapter_title=chapter.get("title") or "",
            role=chapter.get("role") or "",
            persona=persona_line(persona_of(data)),
            previous=previous_text or NO_PREVIOUS,
            marks="\n".join(inserted) or "（なし）",
            paragraphs="\n".join(_shown(chapter["segments"])),
            feedback=fb,
        )
