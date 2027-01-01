"""「なぜ」の回の台本の、プログラムの検査（docs/why_flow.md「検査」）。

AI を使わずに分かることだけを見る：数が台帳と合うか、推定を推定と言っているか、昔の人の言葉が
一字ずつ合うか、画面だけで何の話か分かるか、言い方の決まり。話の筋・台帳の文との合い方・例え話が
誤解を招かないかは、判定（koten.why.judge）が見る。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from koten.media.thumbs import plain_text
from koten.plan.targets import EFFECT_WORDS
from koten.script.gates import (
    QUANT_CLAIM,
    TITLE_MAX,
    TITLE_NG,
    TITLE_REF_NG,
    resolver_for,
)
from koten.script.graphs import HEADS as GRAPH_HEADS
from koten.script.graphs import graph_problems
from koten.script.placeholders import (
    FINDING_KINDS,
    NUMBER_KINDS,
    PLACEHOLDER,
    SAYING_KINDS,
    STAT_KINDS,
    marks,
)
from koten.script.run import length_estimate
from koten.script.s_checks import (
    LISTENER_PROPOSAL,
    NARRATOR,
    PLAIN_HEARSAY,
    RESEARCH_WORD,
    _breath_issues,
    _maybe_count,
    _opinion_repeat_issues,
    _persona_issues,
    _repeat_issues,
)
from koten.script.s_marks import Sentence, sentences
from koten.stats.keys import parse_key
from koten.vague import pointing_phrases, vague_phrases
from koten.why.build import graph_of, para_texts
from koten.why.numbers import (
    CONVERSIONS,
    NumberError,
    assumptions,
    compute,
    kanji_number,
    ledger_keys,
    parts,
    say_problem,
)
from koten.why.source import Chapter, Item, Para, Why

if TYPE_CHECKING:
    from koten.script.data import EpisodeData
    from koten.script.writer import ScriptConfig

# この回の台本で使える記号（前の流れの、的・先人・物語・一節の記号は使わない）
KINDS = frozenset((*STAT_KINDS, *FINDING_KINDS, *SAYING_KINDS, *NUMBER_KINDS, "fact"))
_K = "〇一二三四五六七八九十百千万億"
_UNIT = "割|パーセント|％|%|時間|分|時|日|週|か月|ヶ月|月|年|代|人|倍|回|通|円|歳|件|番目"
_NUM = rf"(?:[0-9０-９][0-9０-９,，.．]*|[{_K}]+)"
TYPED = re.compile(rf"(?P<n>{_NUM})(?P<unit>{_UNIT})|[0-9０-９]+|[{_K}]{{2,}}|半分|半数")
# 数を言っていない言葉
NOT_NUMBER = re.compile(
    r"一(?:人|日|年|月(?!の)|番|回|週|分|時|件)(?!目)|万一|十分(?!間|ほど|くらい)"
)
SPAN_UNITS = {"分", "時間", "日", "か月", "週"}  # 式の中の、単位の換算（60分・12か月）
TREND = re.compile(
    r"年々|(?:増え|減り|伸び|短くなり|長くなり)(?:続け|つづけ)|右肩|(?:急|激)(?:増|減)"
)
POLITE = re.compile(r"(?:です|ます|でした|ました|ません|でしょう|ください)(?:[ねよか]*)[。？！?!]")
QUOTE = re.compile(r"「([^「」]{3,})」")
KEYS_ONLY = ("chart", "finding")  # 台帳の記号か番号だけを書く画面（文はプログラムが作る）
# 国の統計のページの場所 → 調べた所（stats.csv の行は、調べた所の名前を持たない）
OFFICES = {
    "mhlw.go.jp": "厚生労働省",
    "stat.go.jp": "総務省",
    "soumu.go.jp": "総務省",
    "cao.go.jp": "内閣府",
}
INSTITUTE = re.compile(r"研究(?:所|機構|センター|会)")  # 調べた所の名前の「研究」
THUMB_LINES = re.compile(r"[^*\[\]]*\*?[^*\[\]]*\[[^*\[\]/]+\][^*\[\]]*\*?[^*\[\]]*$")
THINK = "これは私の考え"
# 推定を話す所の言い方（2027-01-01 オーナー「「ここから先は私の考えだが」と言うだけで良い」）
MINE = re.compile(r"推定|私の考え|私は考え")
ADVICE_ROLES = ("tomorrow", "close")  # 提案を話す章
CAT_MAX, CAT_SENTENCES, CATS = 45, 2, 12  # 猫の一言の字数・文の数・1 本の回数
# 猫が自分の話をする言い方（2026-12-31 オーナー「猫としての自我を出すというよりは純粋な疑問を」）。
# 「わたした」（渡した）は当てない
CAT_SELF = re.compile(
    r"(?:ぼく|わたし|あたし|わがはい|吾輩)(?=[はがもをにのと、。？?]|$)"
    r"|ひなた|昼寝|ひるね|しっぽ|ひげ|肉球|おやつ"
)
RUN_MAX = 2  # 数を言う文を、続けてよい数
RUN_MAX_GUESS = 3  # 推定の章では、計算の順に話すので 1 つ多く
SAYINGS_MAX = 3  # 1 本で読む、昔の人の言葉の数（一人・同じ作品から）
MAYBE_MAX = 5  # 「〜かもしれない」で終わる文の、1 本の数
# 「百人に十三人」は、耳では「百人、二十三人」に聞こえる（十日は「とおか」なので別）
EAR_TWENTY = re.compile(rf"に(?:十(?!日)[{_K}]*|1[0-9](?![0-9]))(?:{_UNIT})?")
# 割合の言い方（2027-01-01 オーナー「100人のうち〜ではなく、%で言ってほしい」）
PER_HUNDRED = re.compile(rf"(?:百|100|１００)人(?:のうち|中|に(?=、?(?:{_NUM}|ひとり)))")


@dataclass
class _Ctx:
    why: Why
    data: EpisodeData
    script: dict[str, Any]
    resolver: Any
    excerpt: str  # 昔の人の文の抜き書き（空白を除いたもの）
    ledger: Mapping[str, str]  # 統計・系列の ID → 台帳の「どこに書いてあるか」と注
    out: list[str] = field(default_factory=list)
    plain_used: set[str] = field(default_factory=set)

    def add(self, where: str, problem: str, text: str = "") -> None:
        t = text.strip()
        quoted = f"（「{t[:40]}{'…' if len(t) > 40 else ''}」）" if t else ""
        line = f"{where}：{problem}{quoted}"
        if line not in self.out:
            self.out.append(line)


def script_issues(
    why: Why,
    data: EpisodeData,
    script: dict[str, Any],
    cfg: ScriptConfig,
    *,
    excerpt: str,
    ledger: Mapping[str, str],
) -> list[str]:
    """台本の問題（空なら通る）。excerpt は、昔の人の文の抜き書き（why.words のファイルの中身）。
    ledger は、データベースに無い台帳の欄（どこに書いてあるか・注）の文。"""
    c = _Ctx(why, data, script, resolver_for(data, script), re.sub(r"\s", "", excerpt), ledger)
    _marks(c)
    _numbers(c)
    _shown(c)
    _screens(c)
    _studies(c)
    _words(c)
    _wording(c)
    _ear(c)
    _cats(c)
    _stages(c)
    _heads(c)
    _unused(c)
    est = length_estimate(script, c.resolver, cfg.chars_per_min)["est_sec"]
    if not cfg.min_sec <= est <= cfg.max_sec:
        span = f"{cfg.min_sec // 60}〜{cfg.max_sec // 60}分"
        c.add("長さ", f"見積もりが {est // 60}分{est % 60:02d}秒で、{span}の外")
    return c.out


def _talks(ch: Chapter) -> list[Para]:
    return [p for p in ch.paras if p.kind == "talk"]


def _where(ch: Chapter) -> str:
    return f"「{ch.title}」"


# --- 記号と数 -------------------------------------------------------------------


def _marks(c: _Ctx) -> None:
    texts = [(_where(ch), t) for ch in c.why.chapters for p in ch.paras for t in para_texts(p)]
    texts += [(_where(ch), ch.title) for ch in c.why.chapters]
    texts += [("コメントへの問いかけ", c.why.comment)]
    texts += [("説明欄", t) for t in c.script["description"]]
    for where, text in texts:
        for kind, key in marks(text):
            if kind not in KINDS:
                c.add(where, f"「なぜ」の回で使えない記号（{{{{{kind}:{key}}}}}）")
        for p in c.resolver.problems(text):
            c.add(where, p)
    for x in (
        *c.data.stat_issues,
        *c.data.fact_issues,
        *c.data.finding_issues,
        *(f"{m['short_id']} の短い言い方がまだ無い" for m in c.data.short_missing),
    ):
        c.add("台帳", x)


def _pairs(text: str) -> set[tuple[str, str]]:
    """文の中の「数＋単位」（「30人」「六十時間」）。"""
    out = set()
    for m in TYPED.finditer(text):
        if m["n"]:
            out.add((_value(m["n"]), m["unit"].replace("％", "%")))
    return out


def _value(n: str) -> str:
    plain = n.translate(str.maketrans("０１２３４５６７８９，．", "0123456789,.")).replace(",", "")
    try:
        return str(kanji_number(plain.rstrip(".")))
    except ValueError:
        return n


def _ledger_text(c: _Ctx, ch: Chapter) -> str:
    """章で使った台帳の行の文（数の名前・どこに書いてあるか・注・出来事の文）。"""
    texts = [t for p in ch.paras for t in para_texts(p)]
    keys: list[str] = []
    out: list[str] = []
    for kind, key in (m for t in texts for m in marks(t)):
        if kind in STAT_KINDS:
            keys.append(key)
        elif kind in NUMBER_KINDS:
            keys += ledger_keys(key, c.why.numbers)
        elif kind == "fact" and (f := c.data.facts.get(key.partition(".")[0])):
            out.append(f.text_ja)
    for key in dict.fromkeys(keys):
        s = c.data.stats.get(key) or {}
        out += [str(s.get(k) or "") for k in ("label", "survey", "period_label")]
        out += [f"{s['year']}年"] if s.get("year") else []
        out += [str(n) for n in s.get("screen_year_notes") or []]
        out.append(c.ledger.get(parse_key(key).ident, ""))
    return "\n".join(out)


def _without_plain(c: _Ctx, text: str) -> str:
    """確かめて書いた言い方（plain）と、昔の人の言葉・台詞の「」を除いた、記号の外の文。"""
    t = PLACEHOLDER.sub("\0", text)
    for phrase in sorted(c.why.plain, key=len, reverse=True):
        if phrase in t:
            c.plain_used.add(phrase)
            t = t.replace(phrase, "\0")
    return t


def _typed(item: Item) -> str:
    """画面の文字のうち、人が書いた文（グラフは、統計の ID を除いた、題と名前）。"""
    graph = graph_of(item)
    return graph.words if graph else item.text


def _numbers(c: _Ctx) -> None:
    """記号の外に直接書いた数は、章で使った台帳の行にある数か、plain に理由を書いた言い方だけ。"""
    for ch in c.why.chapters:
        known = _pairs(_ledger_text(c, ch))
        rows = [("", ch.title)] + [(p.kind, p.text) for p in ch.paras]
        rows += [(i.kind, _typed(i)) for p in ch.paras for i in p.items if i.kind not in KEYS_ONLY]
        for kind, text in rows:
            for m in TYPED.finditer(NOT_NUMBER.sub("\0", _without_plain(c, text))):
                pair = (_value(m["n"]), m["unit"]) if m["n"] else None
                if pair in known:
                    continue
                if kind in ("guess", "calc") and pair and pair[1] in SPAN_UNITS:
                    if pair[0].isdigit() and int(pair[0]) in CONVERSIONS:
                        continue
                c.add(
                    _where(ch),
                    f"「{m[0]}」を直接書いている。numbers に式と言い方を書いて {{{{num:鍵}}}} で"
                    "入れるか、統計の数でなければ plain に理由を書く",
                    text,
                )
    heads = [("題名の案", t) for t in c.why.titles] + [("問い", c.why.question)]
    heads += [("答え", c.why.answer), ("コメントへの問いかけ", c.why.comment)]
    heads += [("サムネイルの文字", plain_text(t)) for t in c.why.thumbs]
    for where, text in heads:
        for m in TYPED.finditer(NOT_NUMBER.sub("\0", _without_plain(c, text))):
            c.add(where, f"「{m[0]}」は plain に理由を書く", text)
    for phrase, reason in c.why.plain.items():
        n = c.why.numbers.get(reason)  # 理由が numbers の鍵なら、その数と合うかを見る
        if n is None:
            continue
        try:
            bad = say_problem(phrase, compute(reason, c.why.numbers, c.data.stats), n.unit)
        except NumberError as e:
            bad = str(e)
        if bad:
            c.add("plain", bad)


def _shown(c: _Ctx) -> None:
    """声で言った数のもとの統計と置いた仮定は、同じ章か前の章の画面に出ていること。どこの調査の
    数かは、数を言う章までの語りで名前を言うこと。"""
    seen: set[str] = set()
    assumed: set[str] = set()
    told = ""
    for ch, out in zip(c.why.chapters, c.script["chapters"], strict=True):
        shown = [(i["kind"], m) for i in out["screen"] for m in marks(i["text"])]
        seen |= {key for _, (kind, key) in shown if kind == "stat_value"}
        assumed |= {key for _, (kind, key) in shown if kind == "val"}
        told += "".join(p.text for p in _talks(ch))
        for p in ch.paras:
            for kind, key in marks(p.text):
                if kind not in NUMBER_KINDS:
                    continue
                name = f"{{{{{kind}:{key}}}}}"
                for k in ledger_keys(key, c.why.numbers):
                    if k not in seen:
                        c.add(_where(ch), f"{name} のもとの数 {k} が、画面に出ていない", p.text)
                    if not _named(c.data.stats.get(k) or {}, told):
                        s = (c.data.stats.get(k) or {}).get("survey") or k
                        c.add(_where(ch), f"{name} が、どこの調査の数か言っていない（{s}）", p.text)
                for a in assumptions(key, c.why.numbers):
                    if a not in assumed and a != key:
                        c.add(
                            _where(ch),
                            f"{name} に使った仮定 {{{{val:{a}}}}} が、画面の式に出ていない",
                            p.text,
                        )


def _named(stat: dict[str, Any], told: str) -> bool:
    """語りが、調査の名前か、調べた所の名前を言っているか。"""
    host = urlparse(str(stat.get("url") or "")).hostname or ""
    office = next((x for h, x in OFFICES.items() if f".{host}".endswith(f".{h}")), "")
    names = f"{stat.get('survey') or ''}「{stat.get('publisher') or ''}「{office}"
    parts = [re.sub(r"\d{4}$|®|^株式会社", "", x) for x in re.split(r"[「」・（）()]", names)]
    return any(len(x) >= 4 and x in told for x in map(str.strip, parts))


# --- 画面 -----------------------------------------------------------------------


def _screens(c: _Ctx) -> None:
    agreed = {p.text for p in c.why.proposals}
    for ch in c.why.chapters:
        for p in ch.paras:
            kinds = [i.kind for i in p.items]
            if "chart" in kinds and len(kinds) > 1:
                c.add(
                    _where(ch),
                    "グラフの段落に、ほかの画面の文字を付けない（グラフにならない）",
                    p.text,
                )
            graphs = [k for k in kinds if k in GRAPH_HEADS]
            if graphs and (len(graphs) > 1 or set(kinds) - {*graphs, "note"}):
                c.add(_where(ch), "グラフの段落に、注のほかの画面の文字を付けない", p.text)
            if "answer" in kinds and "question" not in kinds:
                c.add(_where(ch), "答えの画面には、問い（> 問い：）も一緒に出す", p.text)
            for i in p.items:
                bare = PLACEHOLDER.sub("", i.text)
                if i.kind in KEYS_ONLY:
                    continue
                if graph := graph_of(i):
                    for bad in graph_problems(graph, c.data.stats):
                        c.add(_where(ch), bad, graph.words)
                if i.kind == "source" and bare.strip("・　 "):
                    c.add(_where(ch), "出典は記号だけで書く（台帳から入る）", i.text)
                if i.kind == "fact" and "fact" not in {k for k, _ in marks(i.text)}:
                    c.add(_where(ch), "出来事は、台帳の {{fact:…}} で書く", i.text)
                if i.kind == "proposal" and i.text not in agreed:
                    c.add(_where(ch), "提案の画面の文字は、proposals の text と同じにする", i.text)
                if i.kind == "question" and i.text != c.why.question:
                    c.add(_where(ch), "問いの画面の文字は、question と同じにする", i.text)
                if i.kind == "answer" and i.text != c.why.answer:
                    c.add(_where(ch), "答えの画面の文字は、answer と同じにする", i.text)
                if i.kind in ("figure", "calc", "guess") and "　" not in i.text:
                    c.add(_where(ch), "何の数かと、数のあいだに全角の空白を置く", i.text)
                if i.kind == "figure" and not _dated(i.text):
                    c.add(_where(ch), "数字の画面に、いつの数か（年）が無い", i.text)
                _apart(c, _where(ch), "画面の文字", _typed(i))


def _studies(c: _Ctx) -> None:
    """研究を話す章の画面に、その研究の画面（何が分かったか・調べた人・注意・出典）があるか。
    発表した人の文（「…らが、2023年に発表した」）が、「ものだ。」で終わるか。"""
    for ch in c.why.chapters:
        told = {k for p in _talks(ch) for kind, k in marks(p.text) if kind in FINDING_KINDS}
        shown = {i.text for p in ch.paras for i in p.items if i.kind == "finding"}
        for fid in sorted(told - shown):
            c.add(_where(ch), f"{fid} の研究の画面（> 研究：{fid}）が、同じ章に無い")
        for fid in sorted(shown - told):
            c.add(_where(ch), f"{fid} の研究を、語りで話していない")
        for p in _talks(ch):
            for m in PLACEHOLDER.finditer(p.text):
                if m[1] == "finding_by" and not p.text.startswith("ものだ。", m.end()):
                    c.add(_where(ch), f"{m[0]} のあとは「ものだ。」で文を終える", p.text)


def _dated(text: str) -> bool:
    return any(k == "stat_year" for k, _ in marks(text)) or bool(re.search(r"\d{4}年", text))


def _apart(c: _Ctx, where: str, what: str, text: str) -> None:
    """それだけで読まれる文（画面・題・サムネイル）の言い方。"""
    bare = PLACEHOLDER.sub("\0", text)
    if found := vague_phrases(bare):
        c.add(where, f"{what}に、指すものがあいまいな言い方（{'・'.join(found)}）", text)
    if found := pointing_phrases(bare):
        c.add(where, f"{what}に、前後を指す言い方（{'・'.join(found)}）", text)


# --- 昔の人の言葉と「」 -----------------------------------------------------------


def _words(c: _Ctx) -> None:
    quotes = [(ch, p) for ch in c.why.chapters for p in ch.paras if p.kind == "quote"]
    rows = [c.data.sayings.get(marks(p.text)[0][1]) for _, p in quotes]
    if not any(ch.role == "words" for ch, _ in quotes):
        c.add("言葉", "昔の人の言葉の引用（{{saying:…}} だけの段落）が無い")
    if len(quotes) > SAYINGS_MAX:
        c.add("言葉", f"昔の人の言葉の引用は {SAYINGS_MAX} つまで（いま {len(quotes)}）")
    if len({(m.person_ja, m.source_title) for m in rows if m}) > 1:
        c.add("言葉", "昔の人の言葉は、一人の、同じ作品から引く")
    if quotes and not c.excerpt:
        c.add("言葉", "昔の人の文の抜き書き（words のファイル）が無い")
    for m in rows:
        if m and c.excerpt and re.sub(r"\s", "", m.text_ja) not in c.excerpt:
            c.add("言葉", f"{m.saying_id} の言葉が、抜き書きに一字ずつは無い", m.text_ja)
    speech = set(c.why.speech)
    before = ""
    for ch in c.why.chapters:
        before += _ledger_text(c, ch)
        for text in (t for p in ch.paras for t in para_texts(p)):
            for said in QUOTE.findall(text):
                bare = said.strip("。")
                if bare in speech or said in speech or said in before:
                    continue
                if "{{" in said or re.sub(r"\s", "", said) in c.excerpt:
                    continue
                c.add(
                    _where(ch),
                    f"「{said}」が、台帳の行にも、昔の人の文にも、台詞（speech）にも無い",
                )


# --- 言い方 ----------------------------------------------------------------------


def _wording(c: _Ctx) -> None:
    persona = c.data.plan["persona"]
    others = [n for n in c.data.persona_names if n != persona["name"]]
    known = re.compile("|".join(c.why.people) or r"(?!)")  # people に書いた人は、呼び名で出してよい
    chapters = c.script["chapters"]
    maybe = 0
    for n, (ch, out) in enumerate(zip(c.why.chapters, chapters, strict=True)):
        where = _where(ch)
        run, most = 0, RUN_MAX_GUESS if ch.role == "guess" else RUN_MAX
        for p in _talks(ch):
            for s in sentences(p.text, c.resolver):
                run = run + 1 if any(k in ("num", "stat_value") for k, _ in s.marks) else 0
                if run == most + 1:
                    c.add(where, f"数を言う文が {run} つ続く（{most} つまで）", s.raw)
                _sentence(c, where, s, ch.role)
                named = replace(s, ai=known.sub("", s.ai))
                for x in (*_breath_issues(s), *_persona_issues(named, persona, others)):
                    c.add(where, x.removeprefix("検査："))
        told = [_without_question(x, c.why.question) for x in chapters[:n]]
        for x in _repeat_issues(_without_question(out, c.why.question), told, c.resolver):
            c.add(where, x.removeprefix("検査："))
        for x in _opinion_repeat_issues(out, chapters[:n], c.resolver):
            if "かもしれない" not in x:
                c.add(where, x.removeprefix("検査："))
        maybe += _maybe_count(out, c.resolver)
    if maybe > MAYBE_MAX:
        c.add("言い方", f"「〜かもしれない」で終わる文が {maybe} ある（{MAYBE_MAX} まで）")


def _without_question(chapter: dict[str, Any], question: str) -> dict[str, Any]:
    """回の問いを言う文を除いた章（問いは、始めと終わりで同じ文を言う。繰り返しに数えない）。"""
    line = question.rstrip("。") + "。"
    return {
        **chapter,
        "segments": [{**s, "text": s["text"].replace(line, "")} for s in chapter["segments"]],
    }


def _sentence(c: _Ctx, where: str, s: Sentence, role: str) -> None:
    kinds = {k for k, _ in s.marks}
    if found := vague_phrases(s.ai):
        c.add(where, f"指すものがあいまいな言い方（{'・'.join(found)}）", s.raw)
    promise = next((w for w in EFFECT_WORDS if w in s.ai), None)
    if promise and role in ADVICE_ROLES:  # ほかの章の「真っ先に消える」などは、いまの話
        c.add(where, f"提案の効き目を約束する言い方（{promise}）", s.raw)
    if m := TREND.search(s.ai):
        c.add(where, f"増え方・減り方を続きのように言わない（{m[0]}）", s.raw)
    if RESEARCH_WORD.search(INSTITUTE.sub("", s.ai)) and not kinds & set(FINDING_KINDS):
        c.add(where, "研究・実験・論文の話は、研究の記号と同じ文でだけ言う", s.raw)
    speech = {x.strip("。") for x in c.why.speech}  # 人の言い方（台詞）は、見立てに数えない
    told = QUOTE.sub(lambda m: "" if m[1].strip("。") in speech else m[0], s.ai)
    if (m := QUANT_CLAIM.search(told)) and not kinds & {"num", "stat_value", *FINDING_KINDS}:
        c.add(where, f"どれだけの人かの言い方は、数と同じ文でだけ使う（{m[0]}）", s.raw)
    if PLAIN_HEARSAY.search(s.ai):
        c.add(where, "誰が言ったかの無い言い伝えの言い方", s.raw)


def _ear(c: _Ctx) -> None:
    """声で読む数の言い方。記号の所も、声で読む言い方を入れてから見る。"""
    for ch in c.why.chapters:
        for p in ch.paras:
            if p.kind not in ("talk", "cat") or c.resolver.problems(p.text):
                continue
            spoken = c.resolver.resolve(p.text)
            if m := PER_HUNDRED.search(spoken):
                c.add(_where(ch), f"割合はパーセントで言う（{m[0]}）")
            for m in EAR_TWENTY.finditer(spoken):
                c.add(
                    _where(ch),
                    f"「{m[0]}」は、耳では「二{m[0][1:]}」に聞こえる（「〜のうち」「〜を」などに"
                    "言いかえる）",
                )


def _cats(c: _Ctx) -> None:
    cats = [(ch, p) for ch in c.why.chapters for p in ch.paras if p.kind == "cat"]
    if len(cats) > CATS:
        c.add("黒い猫", f"一言は {CATS} まで（いま {len(cats)}）")
    asks = sum(p.text.endswith(("？", "?")) for _, p in cats)
    if asks * 3 < len(cats) * 2:
        c.add("黒い猫", f"ほとんどを問いにする（いま {len(cats)} のうち {asks}）")
    for ch, p in cats:
        where, text = f"{_where(ch)}の黒い猫", PLACEHOLDER.sub("", p.text)
        if not c.resolver.problems(p.text) and len(c.resolver.resolve(p.text)) > CAT_MAX:
            c.add(where, f"一言は {CAT_MAX} 字まで", p.text)
        if len(re.findall(r"[^。！？!?　]+[。！？!?]*", p.text)) > CAT_SENTENCES:
            c.add(where, f"一言は {CAT_SENTENCES} 文まで", p.text)
        if POLITE.search(p.text):
            c.add(where, "です・ますで話さない", p.text)
        if m := LISTENER_PROPOSAL.search(text):
            c.add(where, f"提案をしない（{m[0]}）", p.text)
        if NARRATOR.search(text):
            c.add(where, "語り手の言い方をしない", p.text)
        if m := CAT_SELF.search(text):
            c.add(where, f"自分の話をしない（{m[0]}）", p.text)
        for name in {m.person_ja for m in c.data.sayings.values()}:
            if name in text:
                c.add(where, f"昔の人の名前（{name}）は語り手が言う", p.text)


def _stages(c: _Ctx) -> None:
    by: dict[str, str] = {}
    for ch in c.why.chapters:
        by[ch.role] = by.get(ch.role, "") + "".join(p.text for p in _talks(ch)) + "\n"
    person = c.data.plan["persona"]["name"]
    if person not in by["why"]:
        c.add("はじめの章", f"例え話の人物の{person}が出ていない")
    for role, name in (("why", "はじめの章"), ("close", "おわりの章")):
        if c.why.question.rstrip("。") not in by[role]:
            c.add(name, "回の問い（question の文）を、そのまま言っていない")
    if "推定" in by["why"]:  # 2027-01-01 オーナー「事前に予告しなくて良い」
        c.add("はじめの章", "推定を話すことを、前もって言わない")
    items = [(ch.role, i.kind) for ch in c.why.chapters for p in ch.paras for i in p.items]
    if "guess" in by:
        if not MINE.search(by["guess"]):
            c.add(
                "推定の章",
                "調査の数字でなく考えだと、声で言っていない（「ここから先は私の考えだが」）",
            )
        if ("guess", "guess") not in items:
            c.add("推定の章", "式と置いた仮定を書いた画面（> 推定：）が無い")
        if not MINE.search(by["close"]) or "推定" not in c.why.answer:
            c.add("おわりの章", "推定を足した答えだと、声と画面（answer の文）で言っていない")
    elif any(k == "guess" for _, k in items):
        c.add("推定", "推定の画面は、推定の章に置く")
    if c.why.proposals and THINK not in by["tomorrow"]:
        c.add("明日ひとつの章", f"提案を「{THINK}だが、〜」の形で言っていない")
    if c.why.proposals and not any(k == "proposal" for _, k in items):
        c.add("明日ひとつの章", "提案の画面（> 提案：）が無い")
    if "明日" not in by["close"] or "ほしい" not in by["close"]:
        c.add("おわりの章", "「明日、〜してみてほしい」の呼びかけが無い")
    if ("close", "answer") not in items:
        c.add("おわりの章", "答えの画面（> 答え：）が無い")


def _heads(c: _Ctx) -> None:
    """それだけで読まれる文：題名の案・章の題・問い・答え・問いかけ・サムネイルの文字。"""
    people = {m.person_ja for m in c.data.sayings.values()}
    for t in c.why.titles:
        if len(t) > TITLE_MAX:
            c.add("題名の案", f"{TITLE_MAX} 字まで（いま {len(t)}）", t)
        for w in (*TITLE_NG, *TITLE_REF_NG, *people):
            if w in t:
                c.add("題名の案", f"「{w}」を使わない", t)
        _apart(c, "題名の案", "題名", t)
    for t in c.why.thumbs:
        rows = t.split("/")
        if sum(r.startswith("*") for r in rows) != 1 or not THUMB_LINES.match(t):
            c.add("サムネイルの文字", "大きい行の頭に * を 1 つ、色を付ける言葉に [ ] を 1 組", t)
        for w in people:
            if w in t:
                c.add("サムネイルの文字", f"「{w}」を使わない", t)
        _apart(c, "サムネイルの文字", "サムネイルの文字", plain_text(t))
    for ch in c.why.chapters:
        _apart(c, _where(ch), "章の題", ch.title)
    for what, t in (
        ("問い", c.why.question),
        ("答え", c.why.answer),
        ("コメントへの問いかけ", c.why.comment),
    ):
        _apart(c, what, what, t)


def _unused(c: _Ctx) -> None:
    """書いたのに使っていない行（直したあとの消し忘れ）。"""
    texts = [t for ch in c.why.chapters for p in ch.paras for t in para_texts(p)]
    texts += [ch.title for ch in c.why.chapters]
    keys = [key for t in texts for kind, key in marks(t) if kind in NUMBER_KINDS]
    keys += c.why.plain.values()  # plain の理由に書いた鍵
    used = {k for key in keys for k in parts(key, c.why.numbers)}
    for key in c.why.numbers:
        if key not in used:
            c.add("numbers", f"{key} を使っていない")
    for phrase in c.why.plain:
        if phrase not in c.plain_used:
            c.add("plain", f"「{phrase}」を使っていない")
    body = "\n".join(texts)
    for name in c.why.people:
        if name not in body:
            c.add("people", f"{name} を使っていない")
    for said in c.why.speech:
        if said not in body:
            c.add("speech", f"「{said}」を使っていない")


def waiting(why: Why, data: EpisodeData | None = None) -> list[str]:
    """オーナーの返事を待つこと（あれば、回にしない）。"""
    out = []
    if not (why.title.text and why.title.by):
        out.append("題名を選んでもらう（title）")
    out += [f"提案を確かめてもらう：{p.text}" for p in why.proposals if not p.by]
    if data:
        out += [
            f"昔の人の言葉を確かめてもらう：{m.text_ja}（{sid}）"
            for sid, m in data.sayings.items()
            if not m.owner_ok()
        ]
    return out
