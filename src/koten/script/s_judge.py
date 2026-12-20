"""形式 S の台本の判定役（prompts/judge_v10.md）。

プログラムの検査（s_checks）が止める機械的な問題のあと、意味の問題を LLM に 1 文ずつ見せる：
提案に無い行いの足し・効き目の約束・研究の言い過ぎと感想・例えの中の数・記号の外の事実・
例え話の人物の出し方・調べた人より広い話・物語の言い直しの行き過ぎ・数の比べ違い・例え話の人物の
場面の、前の章との食い違い（前の章までの語りと比べる）と、この回の例え話の人物（企画の persona）の
仕事・暮らしとの食い違い・指すものがあいまいな言い方・はじめの章で答えを先に言うこと（judge_v10。
2026-12-20 オーナー）。system の手本の呼び名と仕事には、この回の人物のものを差し込む。
どれか 1 つでも返れば、章は書き直しになる（合否はコードが決める）。判定役は [llm.judge]。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.llm import ChatLLM, fill, load_prompt, parse_json_object
from koten.plan.layout import layout_line, normalize_layout
from koten.plan.persona import persona_line
from koten.script.gates import resolver_for
from koten.script.placeholders import PLACEHOLDER, UnresolvedPlaceholder
from koten.script.s_checks import _planned
from koten.script.s_marks import (
    Sentence,
    allowed_marks,
    episode_answers,
    episode_proposals,
    mark,
    sentences,
    stat_keys_for,
    story_marks,
)
from koten.script.s_writer import NO_PREVIOUS, persona_of, tail_cut, with_persona

if TYPE_CHECKING:
    from koten.script.data import EpisodeData
    from koten.script.placeholders import Resolver

JUDGE = "判定："
HEAD_CHARS = 40  # 問題の行に引く文の頭の字数
TRIES = 3

PROBLEMS = {
    "adds_action": "提案に無い行いを足している",
    "promise": "効き目を約束している",
    "research_overreach": (
        "研究が示していないことを、示したように言っている（研究が物語を確かめたと言うのも）"
    ),
    "research_opinion": "研究の所に、語り手の感想・評価を足している",
    "number_confusion": "例えの中の数が、統計と紛れる",
    "fact_unsupported": "人・作品・時代の事実を、記号の外で言っている",
    "parable_unmarked": "例え話の人物を、例え話と分からない形で出している",
    "broader_group": "統計や研究を、調べた人より広い人の話にしている",
    "story_overreach": "物語の言い直しが、原文と前後の文脈に無いことを言っている",
    "compare_wrong": "差し込まれた数どうしの比べ方が違う",
    "scene_mismatch": "例え話の人物の場所・時・したことが、前の章で描いたことと食い違う",
    "vague_reference": "指すものがあいまいな言い方がある（何を指すかを名前で書く）",
    "early_answer": "はじめの章で答えを先に言っている",
}
S_JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "problems": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(PROBLEMS)},
                    },
                },
                "required": ["n", "problems"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}
NO_ANSWER = f"{JUDGE}判定役の答えを読めなかった"
EXTRA_KINDS = ("finding_pop", "finding_limits")  # 研究の全文のほかに見せる調べた人・限界
PROPOSAL_ROLES = ("ending", "story")  # 一覧に回の提案を載せる章（提案の記号は置けない章）


def _mark_resolved(raw: str, resolver: Resolver) -> tuple[str, str]:
    """記号を差し込んだ文。（差し込んだ所を〔〕で囲んだ文, 囲まない文）。差し込めない記号は
    そのまま残す。"""
    marked: list[str] = []
    plain: list[str] = []
    pos = 0
    for m in PLACEHOLDER.finditer(raw):
        before = raw[pos : m.start()]
        marked.append(before)
        plain.append(before)
        try:
            value = resolver.resolve(m.group(0))
            marked.append(f"〔{value}〕")
            plain.append(value)
        except UnresolvedPlaceholder:
            marked.append(m.group(0))
            plain.append(m.group(0))
        pos = m.end()
    rest = raw[pos:]
    return "".join(marked + [rest]), "".join(plain + [rest])


def s_verdict(
    sents: list[Sentence], got: dict[str, Any], resolver: Resolver | None = None
) -> list[str]:
    """AI の文（ai に字がある文）に 1 から番号を振った順で、判定役の答えを問題にする。
    resolver があれば、文の頭は記号を差し込んだ文から取る。"""
    answers: dict[int, list[str]] = {}
    for item in got.get("sentences") or []:
        if isinstance(item, dict) and isinstance(item.get("n"), int):
            answers.setdefault(item["n"], []).extend(
                p for p in item.get("problems") or [] if p in PROBLEMS
            )
    issues: list[str] = []
    for n, s in enumerate((s for s in sents if s.ai), start=1):
        if n not in answers:
            issues.append(f"{JUDGE}{n}文目の答えが無い")
            continue
        head = _mark_resolved(s.raw, resolver)[1] if resolver else s.raw
        head = head[:HEAD_CHARS]
        issues += [f"{JUDGE}{n}文目「{head}」：{PROBLEMS[p]}" for p in dict.fromkeys(answers[n])]
    return issues


class SJudge:
    def __init__(self, llm: ChatLLM, prompts_dir: Path, prompt: str = "judge_v10"):
        self.llm = llm
        self.system, self.user_tpl = load_prompt(prompts_dir, prompt)

    def _listing(self, chapter: dict[str, Any], data: EpisodeData, resolver: Resolver) -> str:
        """その章の差し込まれる文の一覧。研究は全文・調べた人・限界も、統計は正確な文も。
        おわりの章と物語の章は、回の提案も「回の提案：」として載せる（その章には差し込まれないが、
        例え話の人物が提案どおりにする場面と語り手の考えを、提案に無い行いの足しで見るため）。
        物語の章のあらすじ・人物の状況は「〔ID〕文」で載せる（同じ文を ID なしで重ねない）。"""
        story = story_marks(chapter, data)
        with_id = {mark(kind, rid) for kind, rid in story}
        lines = [t for name, t in allowed_marks(chapter, data).items() if t and name not in with_id]
        lines += [f"〔{rid}〕{data.story[rid].text_ja}" for _, rid in story]
        if chapter.get("role") == "opening":
            # 答えを先に言っていないか（early_answer）を見るため。はじめの章には差し込まれない
            lines += [f"回の答え：{a}" for a in episode_answers(data)]
        if chapter.get("role") in PROPOSAL_ROLES or chapter.get("role") == "opening":
            lines += [f"回の提案：{p}" for p in episode_proposals(data)]
        for fid in chapter.get("finding_ids") or []:
            for kind in ("finding", *EXTRA_KINDS):
                try:
                    lines.append(resolver.resolve(f"{{{{{kind}:{fid}}}}}"))
                except UnresolvedPlaceholder:
                    pass
        for key in stat_keys_for(chapter, data.plan):
            try:
                lines.append(resolver.resolve(f"{{{{stat:{key}}}}}"))
            except UnresolvedPlaceholder:
                pass
        return "\n".join(f"- {t}" for t in dict.fromkeys(lines)) or "（なし）"

    def _original(self, chapter: dict[str, Any], data: EpisodeData) -> str:
        blocks = []
        for cid in chapter.get("candidate_ids") or []:
            c = data.candidates.get(cid)
            if c:
                blocks.append(f"一節：{c['quote_text']}\n前後の文脈：{c['context_text']}")
        return "\n\n".join(blocks) or "（物語の章ではない）"

    def judge(self, chapter: dict[str, Any], data: EpisodeData, *, previous_text: str) -> list[str]:
        """問題の一覧（空なら合格）。判定役の答えを読めなかったときも問題として返す。"""
        ch = _planned(chapter, data)
        resolver = resolver_for(data)
        sents: list[Sentence] = []
        for seg in chapter.get("segments") or []:
            if seg.get("kind") == "narration":
                sents += sentences(seg.get("text") or "", resolver)
        shown = [s for s in sents if s.ai]
        if not shown:
            return []
        numbered = "\n".join(
            f"{n}. {_mark_resolved(s.raw, resolver)[0]}" for n, s in enumerate(shown, start=1)
        )
        system = with_persona(self.system, data)  # 人物が無ければ ValueError（AI を呼ぶ前）
        user = fill(
            self.user_tpl,
            chapter_title=chapter.get("title") or "",
            role=ch.get("role") or "",
            persona=persona_line(persona_of(data)),
            # 「この回の入り方：」の行に続けるので、layout_line の頭の「入り方：」は重ねない
            layout=layout_line(normalize_layout(data.plan.get("layout"))).removeprefix("入り方："),
            marks=self._listing(ch, data, resolver),
            original=self._original(ch, data),
            previous=tail_cut(previous_text) or NO_PREVIOUS,
            sentences=numbered,
        )
        for _ in range(TRIES):
            try:
                got = parse_json_object(self.llm.complete(system, user, S_JUDGE_SCHEMA))
            except ValueError:
                continue
            if isinstance(got.get("sentences"), list):
                return s_verdict(sents, got, resolver)
        return [NO_ANSWER]
