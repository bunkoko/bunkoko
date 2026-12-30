"""あらすじ・人物の状況の下書き → コードの確かめ → 判定役 → 書き直し（決まった回数まで）。

今の shiyaku と同じ流れ（設計 §7.2-3）。合否はコードが決める。
- 下書き（Opus）は、文と、文で使った名前（names）と、文ごとの根拠のチャンクの番号（support）と、
  安全の答え（safety）を返す。safety が空でなければ、書き直さず・判定役を呼ばずに draft で終える
  （「安全：」の問題。§7.4）。
- 人物の状況の下書きには、すぐ前に読むあらすじも見せる（続けて聞いて分かるように。2026-12-30）。
- 長い作品のあらすじ・about（区切りが 2 つ以上）は、区切りごとに根拠つきの覚え書きを作り、
  下書きには本文の代わりに覚え書きを渡す。
- 判定役（Sonnet）は、文が根拠にした区切りの本文をまるごと見て、1 文ずつ判定し、本文から
  そのまま写した抜き出しを返す。抜き出しが本文に無ければ、その文は根拠なし（作り話の引用を
  カードに出さない）。
- ウィキペディアの文は、下書きにも判定にも渡さない（R2）。渡すのは材料の本文（と古典の英訳）だけ。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from koten.llm import ChatLLM, fill, load_prompt
from koten.script.gates import split_sentences
from koten.shiyaku.flow import ShiyakuLLMError, _ask, model_of
from koten.story.checks import (
    SENTENCE_CHARS,
    listening_issues,
    listens,
    story_issues,
    support_issues,
)
from koten.story.ledger import LIMITS, SAFETY, StoryError
from koten.story.material import StoryMaterial
from koten.textnorm import normalize_for_match

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "names": {"type": "array", "items": {"type": "string"}},
        "support": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
        "safety": {"type": "string"},
    },
    "required": ["text", "names", "support", "safety"],
    "additionalProperties": False,
}
NOTES_SCHEMA = {
    "type": "object",
    "properties": {
        "notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "support": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "support"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["notes"],
    "additionalProperties": False,
}
VERDICTS = ("supported", "divided", "unsupported")
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "verdict": {"type": "string", "enum": list(VERDICTS)},
                    "evidence": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
                    "problem": {"type": "string"},
                },
                "required": ["n", "verdict", "evidence", "problem"],
                "additionalProperties": False,
            },
        },
        "problems": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["sentences", "problems"],
    "additionalProperties": False,
}
EVIDENCE_MAX = 160  # 抜き出し 1 つの字数（台帳に入れ、スマホのページで HDD なしに見せる）
EVIDENCE_COUNT = 2  # 1 文の抜き出しの数
MARK = re.compile(r"［c\d+］")

KIND_NAMES = {"synopsis": "あらすじ", "about": "どんな本か", "scene": "人物の状況"}
# 声で聞くだけで分かるための決まり（小説のあらすじと、古典でない作品の人物の状況。2026-12-30）。
# 判定役にも見せる（下書き役が names に書き落とした名前と、文の組み立ては、コードで分からない）。
# 字数は LLM が数えまちがえるので、ここには書かない（「文の数と字数」で言い、コードが数える）
LISTENING_RULE = (
    "名前（人と、名前のある動物）は 2 つまでにし、ほかの人は「今の妻」「母」「知り合いの畳屋」の"
    "ように、関係や仕事で呼ぶ（耳で聞く人が覚えきれないため）。する人を文の初めに置き、主語とその"
    "動きのあいだに、別の人のする文をはさまない。"
)
KIND_RULES = {
    "synopsis": "小説のあらすじ。話の始まりの状況（だれが、どんなことで困っているか・もめているか）"
    "だけを書く。話の後ろ半分の出来事と、結末（物語が最後にどうなるか）は書かない（動画では、"
    "あらすじのすぐあとに、話の途中の一つの場面を読む。あらすじが先の出来事まで言うと、順番が逆に"
    "なる）。一文目で、主人公が何をしている人かを言う（本文から分かるとき）。" + LISTENING_RULE,
    "about": "どんな本か。本の文から分かること（どんな形の文章か（随筆・日記・手紙・詩・対話"
    "など）・誰が語っているか・何を話題にしているか）だけを書く。成り立ち・作者・時代・評価は"
    "書かない（それは別に確かめた事実で話す）。",
    "scene": "人物の状況。引いた一節の場面で、誰が・どこで・直前に何があったかを書く。"
    "引いた一節そのものを言い直さない（一節は動画で別に読む）。一節よりあとの出来事は書かない"
    "（後ろの本文は、場面を確かめるためだけに渡している）。動画では、あらすじ（随筆などでは、どんな"
    "本かの文）のすぐあとに続けて読む。聞く人は、あらすじに出た人と出来事を、もう知っている。"
    + LISTENING_RULE,
}
CANON_RULES = {
    "about": "どんな本か。渡した節の文から分かること（誰の言葉を誰がまとめた形か・何を話題にして"
    "いるか）だけを書く。成り立ち・作者・時代・評価は書かない（それは別に確かめた事実で話す）。",
    "scene": "人物の状況。引いた節の話し手・相手・話題が、渡した文から分かるときだけ、それを書く。"
    "分からなければ text を空の文字列にし、support を空の並びにする。引いた一節そのものを"
    "言い直さない（一節は動画で別に読む）。",
}
NONE = "（なし）"


@dataclass
class StoryFlowConfig:
    draft_prompt: str = "story_draft_v3"
    notes_prompt: str = "story_notes_v1"
    judge_prompt: str = "story_judge_v1"
    retries: int = 2
    window_chars: int = 30000
    scene_before: int = 6000
    scene_after: int = 300


class StoryLLMError(RuntimeError):
    pass


@dataclass
class Drafted:
    text: str
    support: list[list[int]]
    evidence: list[list[str]]
    status: str  # ai_checked / draft
    issues: list[str]
    drafter: str
    judge: str


def _ask_story(llm: ChatLLM, system: str, user: str, schema: dict[str, Any], who: str) -> Any:
    try:
        return _ask(llm, system, user, schema, who)
    except ShiyakuLLMError as e:
        raise StoryLLMError(str(e)) from e


def _window_of(material: StoryMaterial, nums: Sequence[int]) -> int | None:
    return next((k for k, w in enumerate(material.windows) if w.numbers & set(nums)), None)


def _found(excerpt: str, body: str) -> bool:
    e = normalize_for_match(excerpt)
    return bool(e) and e in body


def story_verdict(
    material: StoryMaterial,
    n_sentences: int,
    support: list[list[int]],
    answers: Mapping[int, dict[str, Any]],
) -> tuple[list[str], list[list[str]]]:
    """判定役の答え（区切りの番号 → 答え）から、問題と文ごとの抜き出しを決める（コードが決める）。

    抜き出しは 2 つまで・160 字で切り、その区切りの本文（［c番号］の印を除く）にあるものだけ残す。
    """
    bodies = [normalize_for_match("".join(b.text for b in w.blocks)) for w in material.windows]
    issues: list[str] = []
    evidence: list[list[str]] = []
    for i in range(1, n_sentences + 1):
        nums = support[i - 1] if i <= len(support) else []
        k = _window_of(material, nums)
        got = (answers.get(k) or {}).get("sentences") if k is not None else None
        x = next((s for s in got or [] if isinstance(s, dict) and s.get("n") == i), None)
        if x is None:
            issues.append(f"文 {i} の判定が無い")
            evidence.append([])
            continue
        kept = []
        for e in list(x.get("evidence") or [])[:EVIDENCE_COUNT]:
            e = MARK.sub("", str(e)).strip()[:EVIDENCE_MAX]
            if _found(e, bodies[k]):
                kept.append(e)
        evidence.append(kept)
        verdict = x.get("verdict")
        if verdict != "supported":
            problem = str(x.get("problem") or "").strip() or "本文から言えない"
            issues.append(f"文 {i}：{problem}（{verdict}）")
        elif not kept:
            issues.append(f"文 {i} の根拠の抜き出しが本文に見つからない")
    seen: set[str] = set()
    for a in answers.values():
        problems = a.get("problems")
        for p in problems if isinstance(problems, list) else []:
            p = str(p).strip()
            if p and p not in seen:
                seen.add(p)
                issues.append(f"判定役：{p}")
    return issues, evidence


def _support(raw: Any) -> list[list[int]]:
    if not isinstance(raw, list):
        return []
    return [
        [x for x in s if isinstance(x, int) and not isinstance(x, bool)]
        if isinstance(s, list)
        else []
        for s in raw
    ]


def _names(raw: Any) -> list[str] | None:
    """文で使った名前の一覧。並びでなければ None（コードの確かめが書き直させる）。"""
    if not isinstance(raw, list):
        return None
    return [x.strip() for x in raw if isinstance(x, str) and x.strip()]


def _fit(rows: Sequence[Sequence[Any]], n: int) -> list[list[Any]]:
    """文の数に合わせる（台帳は、文の数と根拠・抜き出しの数が同じでないと読めない）。"""
    return [list(x) for x in rows[:n]] + [[] for _ in range(n - len(rows))]


def _cites(nums: Sequence[int]) -> str:
    return "・".join(f"c{x}" for x in nums)


def _lines(items: Sequence[str], empty: str) -> str:
    return "\n".join(f"- {x}" for x in items) or empty


def _labels(material: StoryMaterial) -> str:
    """古典のチャンクの見出し（本文・訓読・訳・注釈・前の節）。本文の印には見出しが無いので、
    どのチャンクが引いた節で、どれが前の節かを別に見せる。青空文庫の作品は渡さない。"""
    if not material.canon:
        return NONE
    rows = [f"- c{b.n}：{b.label}" for w in material.windows for b in w.blocks if b.label]
    return "\n".join(rows) or NONE


def _kind_rule(material: StoryMaterial) -> str:
    if material.canon and material.kind in CANON_RULES:
        return CANON_RULES[material.kind]
    return KIND_RULES[material.kind]


def _limits(material: StoryMaterial) -> str:
    low, high, chars = LIMITS[material.kind]
    if listens(material.kind, material):
        return f"{low}〜{high} 文、合わせて {chars} 字まで。1 文は {SENTENCE_CHARS} 字まで"
    return f"{low}〜{high} 文、{chars} 字まで"


def _notes(
    material: StoryMaterial,
    drafter: ChatLLM,
    prompts_dir: Path,
    cfg: StoryFlowConfig,
    common: Mapping[str, str],
    log: Callable[[str], None],
) -> str:
    """長い作品：区切りごとに根拠つきの覚え書きを作り、下書きに渡す形にする。"""
    system, tpl = load_prompt(prompts_dir, cfg.notes_prompt)
    count = len(material.windows)
    parts: list[str] = []
    for k, w in enumerate(material.windows):
        log(f"  {material.row_id}：覚え書き（区切り {k + 1}／{count}）")
        user = fill(tpl, **common, window_no=k + 1, window_count=count, window_text=w.text)
        raw = _ask_story(drafter, system, user, NOTES_SCHEMA, "覚え書き")
        notes = []
        for x in raw.get("notes") or []:
            if not isinstance(x, dict):
                continue
            text = str(x.get("text") or "").strip()
            nums = [n for n in _support([x.get("support")])[0] if n in w.numbers]
            if text and nums:  # 根拠の無い覚え書き・区切りの外の番号だけの覚え書きは渡さない
                notes.append(f"{text}（根拠：{_cites(nums)}）")
        parts.append(f"区切り {k + 1}：\n{_lines(notes, NONE)}")
    return "\n".join(parts)


def draft_row(
    material: StoryMaterial,
    drafter: ChatLLM,
    judge: ChatLLM,
    prompts_dir: Path,
    cfg: StoryFlowConfig,
    *,
    s4_titles: Sequence[str],
    names: Sequence[str],
    categories: Mapping[str, list[str]],
    synopsis: str = "",
    feedback: Sequence[str] = (),
    log: Callable[[str], None] = lambda _: None,
) -> Drafted:
    """synopsis は、人物の状況のすぐ前に読むあらすじの文（古典には見せない。根拠にもしない）。"""
    if (m := model_of(drafter)) == model_of(judge):
        raise StoryError(
            f"下書きと判定役が同じモデル（{m}）。settings の llm.story_judge を別のモデルにする"
            "（D-023）"
        )
    kind = material.kind
    common = {
        "title": material.title or "（題名は渡していない）",
        "kind_name": KIND_NAMES[kind],
        "kind_rule": _kind_rule(material),
        "passage": material.passage or NONE,
        "english": material.english or NONE,
        "labels": _labels(material),
    }
    d_system, d_user = load_prompt(prompts_dir, cfg.draft_prompt)
    j_system, j_user = load_prompt(prompts_dir, cfg.judge_prompt)
    if kind != "scene" and len(material.windows) > 1:
        head = (
            "覚え書き（長い作品なので、本文の区切りごとに本文から作った。根拠はチャンクの番号。"
            "1 つの文の根拠は 1 つの区切りの中だけにする）"
        )
        body = _notes(material, drafter, prompts_dir, cfg, common, log)
    else:
        head = "本文（［c番号］はチャンクの番号。根拠はこの番号で示す）"
        body = material.all_text
    before = (synopsis if kind == "scene" and listens(kind, material) else "") or NONE
    count = len(material.windows)
    text, support, evidence, issues = "", [], [], []
    judged = False
    for attempt in range(cfg.retries + 1):
        user = fill(
            d_user,
            **common,
            limits=_limits(material),
            material_head=head,
            material=body,
            synopsis=before,
            previous=text or NONE,
            feedback=_lines([*feedback, *issues], "（なし。初めての下書き）"),
        )
        raw = _ask_story(drafter, d_system, user, DRAFT_SCHEMA, "下書き")
        text = str(raw.get("text") or "").strip()
        support = _support(raw.get("support"))
        evidence, judged = [], False
        if safety := str(raw.get("safety") or "").strip():
            issues = [f"{SAFETY}{safety}"]
            log(f"  {material.row_id}：{issues[0][:120]}")
            break
        if not text and kind == "scene" and material.canon:
            return Drafted("", [], [], "ai_checked", [], drafter.name, "")
        sentences = split_sentences(text)
        issues = [
            *story_issues(
                text,
                kind,
                material,
                support=support,
                s4_titles=s4_titles,
                names=names,
                categories=categories,
            ),
            *listening_issues(
                text, kind, material, support=support, names=_names(raw.get("names"))
            ),
            *support_issues(support, len(sentences), material),
        ]
        if not issues:
            groups: dict[int, list[int]] = {}
            for i, nums in enumerate(support, start=1):
                groups.setdefault(_window_of(material, nums), []).append(i)
            answers: dict[int, dict[str, Any]] = {}
            for k in sorted(groups):
                lines = "\n".join(
                    f"文 {i}：{sentences[i - 1]}（根拠：{_cites(support[i - 1])}）"
                    for i in groups[k]
                )
                user = fill(
                    j_user,
                    **common,
                    window_head=f"{k + 1}／{count}",
                    window_text=material.windows[k].text,
                    sentences=lines,
                )
                answers[k] = _ask_story(judge, j_system, user, JUDGE_SCHEMA, "判定役")
            judged = True
            issues, evidence = story_verdict(material, len(sentences), support, answers)
            if not issues:
                return Drafted(text, support, evidence, "ai_checked", [], drafter.name, judge.name)
        log(f"  {material.row_id}：書き直し（{attempt + 1}回目）：{'、'.join(issues)[:120]}")
    n = len(split_sentences(text)) if text else 0
    return Drafted(
        text=text,
        support=_fit(support, n),
        evidence=_fit(evidence, n),
        status="draft",
        issues=issues,
        drafter=drafter.name,
        judge=judge.name if judged else "",
    )
