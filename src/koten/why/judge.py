"""「なぜ」の回の台本の判定（docs/why_flow.md「判定」）。

台本を書いたのとは別の AI に、台本の全文と、確かめ済みの材料（調査の正確な文・注・推定の式・昔の人の
文）を 1 回で見せて、プログラムの検査では分からない問題を挙げさせる。

答えは docs/checks/why-（名前）.json に、見せた文の指紋と一緒に残す。台本・台帳・決まりの文のどれか
が変われば指紋が変わり、判定からやり直す（オーナーの返事の名前と日を書き足しただけなら、変わらない）。
回にする（koten.why.run.build）のは、いまの文への判定に「直すまで公開しない」問題が無いときだけ。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.llm import ChatLLM, LLMError, fill, load_prompt, parse_json_object
from koten.plan.persona import persona_line
from koten.script.gates import resolver_for
from koten.script.placeholders import Resolver
from koten.script.s_judge import _mark_resolved
from koten.script.s_marks import mark
from koten.stats.keys import parse_key
from koten.why.build import item_lines
from koten.why.numbers import compute, exact_text
from koten.why.source import ITEM_KINDS, Why, WhyError, people_line

if TYPE_CHECKING:
    from koten.why.run import Checked

KINDS = {
    "wrong_claim": "材料と合わない",
    "unsupported": "根拠の無い言い切り",
    "guess_as_fact": "推定を事実のように言っている",
    "contradiction": "食い違い",
    "misleading_example": "誤解を招く例え話",
    "advice": "すすめ方",
    "old_words": "昔の人の言葉の言いかえ",
    "unclear": "声で一度聞いただけでは分からない",
    "cat": "黒い猫の一言",
}
_TEXT = {"type": "string"}
_ROW = {
    "kind": {"type": "string", "enum": list(KINDS)},
    "must": {"type": "boolean"},
    "para": _TEXT,
    "quote": _TEXT,
    "why": _TEXT,
    "fix": _TEXT,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "problems": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": _ROW,
                "required": list(_ROW),
                "additionalProperties": False,
            },
        }
    },
    "required": ["problems"],
    "additionalProperties": False,
}
RETRIES = 2
ITEM_NAMES = {kind: name for name, kind in ITEM_KINDS.items()}
PARA_HEADS = {"cat": "黒い猫：", "quote": "昔の人の言葉："}


@dataclass(frozen=True)
class Problem:
    kind: str
    must: bool  # 直すまで公開しない
    para: str
    quote: str
    why: str
    fix: str

    def line(self) -> str:
        fix = f"（案：{self.fix}）" if self.fix else ""
        return f"{self.para}「{self.quote}」：{KINDS[self.kind]}。{self.why}{fix}"


@dataclass
class Verdict:
    """いまの文への判定。判定がまだなら、must にそのことを書く。"""

    record: dict[str, Any] = field(default_factory=dict)  # だれが・いつ・どの決まりで
    must: list[str] = field(default_factory=list)  # 直すまで公開しない
    notes: list[str] = field(default_factory=list)  # 直したほうがよい


# --- 判定役に見せる文 ------------------------------------------------------------


def script_text(why: Why, resolver: Resolver) -> str:
    """台本の全文。段落に「章-段落」の番号を付け、差し込んだ所を〔 〕で囲む。"""

    def shown(text: str) -> str:
        return _mark_resolved(text, resolver)[0]

    out: list[str] = []
    for n, ch in enumerate(why.chapters, 1):
        out.append(f"\n■ {n}　{shown(ch.title)}（{ch.stage}の段）")
        for i, p in enumerate(ch.paras, 1):
            out.append(f"{n}-{i}　{PARA_HEADS.get(p.kind, '')}{shown(p.text)}")
            for item in p.items:
                name = ITEM_NAMES[item.kind]
                out += [f"　画面：{name}：{shown(x)}" for x in item_lines(item)]
    return "\n".join(out).strip()


def _stats(got: Checked, resolver: Resolver) -> list[str]:
    out = []
    for key in got.data.stats:
        where, _, note = got.ledger.get(parse_key(key).ident, "").partition("\n")
        out.append(f"- [{key}] {resolver.resolve(mark('stat', key))}")
        out += [
            f"  {head}：{x}" for head, x in (("資料の場所", where), ("注意", note)) if x.strip()
        ]
    return out


def _studies(got: Checked) -> list[str]:
    """研究の、正確な文・調べた人・言えないこと・書きとめたこと。"""
    out = []
    for f in got.data.findings.values():
        out.append(f"- [研究] {f['claim_ja']}（{f['authors_ja']}、{f['year']}年）")
        rows = (("調べた人", "population_ja"), ("言えないこと", "limits_ja"), ("注意", "note"))
        out += [f"  {head}：{f[key]}" for head, key in rows if f.get(key)]
    return out


def _numbers(why: Why, stats: Mapping[str, Mapping[str, Any]]) -> list[str]:
    out = []
    for key, n in why.numbers.items():
        said = f"声では「{n.say}」。" if n.say else ""
        value = exact_text(n, compute(key, why.numbers, stats))
        how = f"置いた仮定。{n.why}" if n.assume else f"式：{n.calc}"
        out.append(f"- {key}：{value}。{said}{how}")
    return out


def _words(got: Checked) -> list[str]:
    out = [
        f"- 声で読む言葉：「{m.text_ja}」（{m.source_ja}）{m.meaning_ja}"
        for m in got.data.sayings.values()
    ]
    return [*out, "- 本文から抜き書きした文：", got.excerpt.strip()] if got.excerpt else out


def question(got: Checked, prompts_dir: Path, prompt: str) -> tuple[str, str]:
    """判定役に見せる決まりの文と、台本と材料。"""
    if got.script is None or got.data is None:
        raise WhyError(f"{got.why.name}：まだ本文が無い")
    why, data = got.why, got.data
    resolver = resolver_for(data, got.script)
    system, user = load_prompt(prompts_dir, prompt)
    parts = {
        "proposals": [f"- {p.text}" for p in why.proposals],
        "stats": [*_stats(got, resolver), *_studies(got)],
        "numbers": _numbers(why, data.stats),
        "plain": [f"- 「{said}」：{reason}" for said, reason in why.plain.items()],
        "facts": [
            f"- {f.text_ja}（{'・'.join(s['title'] for s in data.fact_sources.get(fid, []))}）"
            for fid, f in data.facts.items()
        ],
        "words": _words(got),
    }
    return system, fill(
        user,
        question=why.question,
        answer=why.answer,
        title=why.title.text or "（まだ選んでいない）",
        persona="\n".join(
            x for x in (persona_line(data.plan["persona"]), people_line(why.people)) if x
        ),
        script=script_text(why, resolver),
        **{k: "\n".join(v) or "なし" for k, v in parts.items()},
    )


def question_sha(system: str, user: str) -> str:
    return hashlib.sha256(f"{system}\n{user}".encode()).hexdigest()[:16]


# --- 判定 ----------------------------------------------------------------------


def _bare(text: str) -> str:
    return re.sub(r"[〔〕\s]", "", text)


def _read(raw: str, shown: str) -> tuple[list[Problem], str]:
    """判定役の答えと、読めなかったわけ。"""
    try:
        rows = parse_json_object(raw)["problems"]
        got = [Problem(**{k: x[k] for k in _ROW}) for x in rows]
    except (ValueError, KeyError, TypeError):
        return [], "決めた形の JSON ではない"
    if odd := [p.kind for p in got if p.kind not in KINDS or not isinstance(p.must, bool)]:
        return [], f"kind か must が決めた値ではない（{'・'.join(map(str, odd))}）"
    bare = _bare(shown)
    if lost := [p for p in got if not _bare(p.quote) or _bare(p.quote) not in bare]:
        said = "・".join(f"{p.para}「{p.quote[:30]}」" for p in lost)
        return got, f"quote が台本に無い（一字も変えずに抜き出す）：{said}"
    return got, ""


def ask(
    llm: ChatLLM, system: str, user: str, *, log: Callable[[str], None] = lambda _: None
) -> list[Problem]:
    """判定役に聞く。答えが決めた形でなければ、わけを付けて 2 回まで聞き直す。"""
    shown = user.partition("【台本】")[2]
    text = user
    best: list[Problem] = []
    for _ in range(RETRIES + 1):
        got, trouble = _read(llm.complete(system, text, SCHEMA), shown)
        best = got or best
        if not trouble:
            return got
        log(f"判定役の答えを読み直す：{trouble}")
        text = f"{user}\n\n前の答えの直す点：{trouble}。全部を答え直す。"
    if best:
        return best  # 挙がった問題は、抜き出しが合わなくても捨てない
    raise LLMError(f"判定役の答えを読めない（{trouble}）")


def record_path(config_dir: Path, name: str) -> Path:
    return config_dir.parent / "docs" / "checks" / f"why-{name}.json"


def judge(
    got: Checked,
    config_dir: Path,
    llm: ChatLLM,
    prompts_dir: Path,
    prompt: str,
    *,
    now: datetime | None = None,
    log: Callable[[str], None] = lambda _: None,
) -> Path:
    """いまの文を判定に出し、答えを残す。"""
    system, user = question(got, prompts_dir, prompt)
    problems = ask(llm, system, user, log=log)
    record = {
        "name": got.why.name,
        "sha": question_sha(system, user),
        "prompt": prompt,
        "judge": llm.name,
        "judged_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "problems": [asdict(p) for p in problems],
    }
    path = record_path(config_dir, got.why.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return path


def verdict(got: Checked, config_dir: Path, prompts_dir: Path, prompt: str) -> Verdict:
    """残してある判定を読む。まだ無いか、判定のあとで文が変わっていれば、must にそのことを書く。"""
    path = record_path(config_dir, got.why.name)
    again = f"uv run koten why judge --id {got.why.name}"
    if not path.exists():
        return Verdict(must=[f"別の AI の判定がまだ（{again}）"])
    try:
        record = json.loads(path.read_text("utf-8"))
        problems = [Problem(**x) for x in record.pop("problems")]
    except (ValueError, KeyError, TypeError) as e:
        raise WhyError(f"{path} を読めない（{e}）") from e
    if record.get("sha") != question_sha(*question(got, prompts_dir, prompt)):
        return Verdict(must=[f"判定のあとで、台本か台帳の文が変わった（{again}）"])
    return Verdict(
        record,
        must=[p.line() for p in problems if p.must],
        notes=[p.line() for p in problems if not p.must],
    )
