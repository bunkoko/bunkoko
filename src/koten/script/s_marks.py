"""形式 S の章ごとに、使ってよい記号と、語りに入れなければならない記号（段3 の台本の書き手）。

- allowed_marks：その章で使ってよい記号の文（``{{answer:t_after}}``）→ 差し込まれる文の見本
  （差し込めない記号は文のまま空にせず、``Resolver`` が答えるものだけ値を入れる）
- needs：その章の語りに必ず入れる記号（Need）。満たしているかはプログラムの検査（Task 4）が見る
- stat_keys_for：章で使える統計の鍵
- story_marks：物語の章のあらすじ・人物の状況の記号（使える行で、空でないものだけ。段3-4）
- sentences：語りを 1 文ずつに切る（「同じ文に研究の記号が 2 つある」などの検査の単位）。
  例え話の会話の「」『』の中では切らない

記号の種類は koten.script.placeholders。研究・先人・的・統計の鍵はこの章の企画が持つものだけ。

はじめの章で使える記号・要る記号は、企画の入り方（layout の opening。koten.plan.layout。無い企画は
今までの「数字から」）で変わる：数字から＝統計の名前と動き（要る）、人の一場面から＝統計の名前と
動き（要らない。人物の呼び名は s_checks が見る）、回の問いから＝統計の名前と動きに回の問いの記号を
足す（問いが要る。答え・提案は使えない）、名言から＝昔の人の言葉と、誰の言葉か（どちらも要る。統計の
名前と動きは使ってよい）。名言の行が使えなくなった回は「数字から」で書く（layout_of）。

企画が名言を置いた対処法の章（saying_id。saying_of）も、昔の人の言葉と、誰の言葉かの記号が要る。

数字の 2 章で、語りが数まで読むのは頭の統計 1 つ（lead_stat。今の数字の章は、あと 1 つまで読んで
よい）。ほかの統計の数・年・出典は、画面と説明欄に出す（s_layers.stat_units）。

研究の話し方は 2 つ（how_ready が決める。1 つの研究に、どちらか片方の記号だけを使える）：
- 三つの短い文：{{finding_how:ID}}{{finding_by:ID}}ものだ。{{finding_say:ID}}
- 一つの文：{{finding_src:ID}}の研究によると、{{finding_say:ID}}

提案の話し方も 2 つ（say_ready が決める）：短い文に分けた言い方があれば {{proposal_say:的}}
（「。」で終わる、いくつかの文）、無ければ {{proposal:的}}（「〜する」の形で、文の中に置く）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from koten.findings import published_by
from koten.plan.layout import LEGACY, normalize_layout
from koten.plan.planner import COPING_ROLES
from koten.plan.storyline import norm_survey
from koten.script.placeholders import (
    PLACEHOLDER,
    STAT_KINDS,
    UNCHANGED,
    UnresolvedPlaceholder,
    marks,
)
from koten.shortlines import proposal_line, short_id
from koten.stats.keys import KeyFormatError, parse_key

if TYPE_CHECKING:
    from koten.script.data import EpisodeData
    from koten.script.placeholders import Resolver

# 答えが「。」で終わる記号（そのあとで文が終わる）
SENTENCE_MARKS = (
    "finding_say",
    "finding_how",
    "senjin",
    "senjin_who",
    "saying",
    "saying_about",
    "synopsis",
    "scene",
    "proposal_say",
)
TERMINATORS = "。！？"
CLOSERS = "」』）)"  # 文の終わりの「。」のあとに付く閉じ括弧は、前の文に付ける
BRACKETS = {"「": "」", "『": "』"}  # この括弧の中では文を切らない（例え話の会話）
SENJIN_KINDS_ALLOWED = ("senjin", "senjin_name", "senjin_who", "senjin_src")
SAYING_TOLD = ("saying", "saying_about")  # 語りで使う名言の記号（出典は画面と説明欄に出る）


@dataclass(frozen=True)
class Need:
    """kinds のどれかの記号が、その鍵で章の語りにあれば満たす。

    統計は、鍵が比べる記号（系列@年1~年2）なら、その 2 つの年の 1 点の記号（系列@年1・系列@年2）でも
    満たす。鍵が空文字なら「どの鍵でもよい」（opening の統計）。why は書き直しの指示に出す
    日本語。"""

    kinds: tuple[str, ...]
    key: str
    why: str


@dataclass
class Sentence:
    raw: str  # 記号のままの文
    ai: str  # 記号を除いた、AI が書いた文
    marks: list[tuple[str, str]] = field(default_factory=list)


def mark(kind: str, key: str) -> str:
    return f"{{{{{kind}:{key}}}}}"


def endpoints(key: str) -> list[str]:
    """比べる記号なら、その 2 つの年の 1 点の記号。そうでなければ空。"""
    try:
        k = parse_key(key)
    except KeyFormatError:
        return []
    if k.kind != "compare":
        return []
    return [f"{k.ident}@{k.year1}", f"{k.ident}@{k.year2}"]


def _with_endpoints(keys: list[str]) -> list[str]:
    out: list[str] = []
    for key in keys:
        out += [key, *endpoints(key)]
    return list(dict.fromkeys(out))


def _chapter_keys(chapter: dict[str, Any]) -> list[str]:
    return list(chapter.get("stat_ids") or [])


def stat_keys_for(chapter: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """章で使える統計の鍵（章の stat_ids と、比べる記号の 2 つの年の 1 点の記号）。
    opening は stats_past・stats_now の章の鍵すべて（ただし使える記号は名前と動きだけ。
    _opening_marks）。ほかの章は空。"""
    role = chapter.get("role")
    if role == "opening":
        keys: list[str] = []
        for c in plan.get("chapters", []):
            if c.get("role") in ("stats_past", "stats_now"):
                keys += _chapter_keys(c)
        return _with_endpoints(keys)
    if role in ("stats_past", "stats_now"):
        return _with_endpoints(_chapter_keys(chapter))
    return []


def _past_keys(plan: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    for c in plan.get("chapters", []):
        if c.get("role") == "stats_past":
            keys += _chapter_keys(c)
    return keys


def _is_compare(key: str) -> bool:
    try:
        return parse_key(key).kind == "compare"
    except KeyFormatError:
        return False


def _moved(key: str, data: EpisodeData) -> bool:
    """はじめの章で動きを言える比べる記号か。2 つの数が同じ組の動き（「なり、変わらなかった」）は、
    「{{stat_name:鍵}}は{{stat_move:鍵}}。」の形で読めないので外す。"""
    return _is_compare(key) and (data.stats.get(key) or {}).get("move") != UNCHANGED


def _survey_of(key: str, data: EpisodeData) -> str:
    return norm_survey((data.stats.get(key) or {}).get("survey") or "")


def lead_stat(chapter: dict[str, Any], data: EpisodeData) -> str | None:
    """数字の章で、数まで必ず語りで読む頭の統計の鍵。昔と比べる章は、いちばん頭の、動いた比べる鍵
    （どれも動かなければ頭の比べる鍵、比べる鍵が無ければ頭の鍵）。今の数字の章は、昔と比べる章の
    頭の統計と別の調査の、いちばん頭の鍵（同じ調査の、よく似た数を二つの章で続けて読まない。どれも
    同じ調査なら頭の鍵）。"""
    keys = _chapter_keys(chapter)
    if not keys:
        return None
    if chapter.get("role") != "stats_past":
        chs = data.plan.get("chapters", [])
        past = next((c for c in chs if c.get("role") == "stats_past"), {})
        read = lead_stat(past, data) if past else None
        survey = _survey_of(read, data) if read else ""
        return next((k for k in keys if survey and _survey_of(k, data) != survey), keys[0])
    return next(
        (k for k in keys if _moved(k, data)), next((k for k in keys if _is_compare(k)), keys[0])
    )


def how_ready(fid: str, data: EpisodeData) -> bool:
    """研究を三つの短い文で話せるか：確かめた「誰に何をしたか」の一文（短い言い方の台帳の
    finding_how の行）があり、発表した所・人・年も言える。"""
    return short_id("finding_how", fid) in data.short and bool(
        published_by(data.findings.get(fid) or {})
    )


def finding_kinds(fid: str, data: EpisodeData) -> tuple[str, ...]:
    """その研究を話すときに使う記号の種類（読む順）。"""
    if how_ready(fid, data):
        return ("finding_how", "finding_by", "finding_say")
    return ("finding_src", "finding_say")


def _past_marks(chapter: dict[str, Any], data: EpisodeData) -> list[tuple[str, str]]:
    """昔と比べる章の統計の記号：頭の統計（lead_stat）は名前・年・数・動き・出典、ほかの統計は
    名前と（動いたなら）動きだけ。"""
    out: list[tuple[str, str]] = []
    lead = lead_stat(chapter, data)
    for key in _chapter_keys(chapter):
        if key == lead:
            out += _stat_marks(_with_endpoints([key]))
            continue
        out.append(("stat_name", key))
        if _moved(key, data):
            out.append(("stat_move", key))
    return out


def _opening_marks(chapter: dict[str, Any], data: EpisodeData) -> list[tuple[str, str]]:
    """はじめの章の統計の記号：数と年は読まない（次の昔と比べる章で読む。2026-12-10 オーナーの
    見直し）。名前は鍵すべて、動きは動いた比べる鍵だけ。"""
    out: list[tuple[str, str]] = []
    for key in stat_keys_for(chapter, data.plan):
        out.append(("stat_name", key))
        if _moved(key, data):
            out.append(("stat_move", key))
    return out


def _main_target(plan: dict[str, Any]) -> str | None:
    """回の問いの的（企画の thesis.target_id）。答えをまとめる章は、この的の問いだけを読む。"""
    return (plan.get("thesis") or {}).get("target_id") or None


def saying_of(chapter: dict[str, Any], data: EpisodeData) -> str | None:
    """章の始めに置く名言の ID。使える行（data.sayings）でなければ None（名言の無い章と同じ）。"""
    sid = chapter.get("saying_id")
    return sid if sid and sid in data.sayings else None


def layout_of(data: EpisodeData) -> dict[str, str]:
    """回の入り方と順（企画の layout。無い企画は今までの形）。「名言から」の回で、はじめの章の名言が
    使えなくなっていれば（オーナーの印が外れた・台帳から消えた）、入り方は「数字から」にする。"""
    layout = normalize_layout(data.plan.get("layout"))
    if layout["opening"] == "saying":
        first = next((c for c in data.plan["chapters"] if c.get("role") == "opening"), {})
        if saying_of(first, data) is None:
            layout["opening"] = LEGACY["opening"]
    return layout


def has_second(tid: str, data: EpisodeData) -> bool:
    """的に後半の問い（question2）があるか。対処法の章で問いの続きが要るかと同じ決め方。"""
    return bool((data.targets.get(tid) or {}).get("question_second"))


def own_question(data: EpisodeData) -> bool:
    """答えをまとめる章で、この回の問いを、問いの記号でなく自分の言葉で言う回か。答えが二つ以上の回の
    的の問いは、どれも答えの一つにしかかからない。その回は、はじめの章の道しるべで言った、答え全部に
    かかる問いかけを、同じ言葉で言う。はじめの章で問いの記号を読んだ回（入り方が「回の問いから」）は、
    そこで読んだ問いを記号で言う。"""
    return len(answer_chapter_ids(data)) > 1 and layout_of(data)["opening"] != "question"


def _opening_questions(data: EpisodeData) -> list[tuple[str, str]]:
    """「回の問いから」の回のはじめの章の問いの記号：回の問いの的の question と、後半の問いがあれば
    question2。答え・提案は入れない（答えはまだ言わない）。回の問いの無い企画は空。"""
    main = _main_target(data.plan)
    if not main or layout_of(data)["opening"] != "question":
        return []
    return [("question", main)] + ([("question2", main)] if has_second(main, data) else [])


def _stat_marks(keys: list[str]) -> list[tuple[str, str]]:
    """統計の鍵ごとに使える記号。数・年は 1 点の記号だけ（比べる記号の数・年は差し込めない）、
    動きは比べる記号だけ。"""
    out: list[tuple[str, str]] = []
    for key in keys:
        compare = _is_compare(key)
        for kind in STAT_KINDS:
            if kind == "stat":
                continue
            if kind in ("stat_value", "stat_year") and compare:
                continue
            if kind == "stat_move" and not compare:
                continue
            out.append((kind, key))
    return out


def proposal_kind(tid: str, data: EpisodeData) -> str:
    """提案を語りで読む記号の種類。短い文に分けた言い方（確かめた行）があれば proposal_say。"""
    proposal = (data.targets.get(tid) or {}).get("proposal") or {}
    return "proposal_say" if proposal_line(data.short, tid, proposal) else "proposal"


def _senjin_id(chapter: dict[str, Any], data: EpisodeData) -> str | None:
    """章の先人。オーナーが確かめていない行は data.senjin に無い（先人の無い章と同じ）。"""
    sid = chapter.get("senjin_id")
    return sid if sid and sid in data.senjin else None


def story_marks(chapter: dict[str, Any], data: EpisodeData) -> list[tuple[str, str]]:
    """物語の章のあらすじ・人物の状況の記号（種類, ID）。章の synopsis_ids・scene_ids のうち、
    使える行（data.story）で、文が空でないものだけ（古典の空の状況は記号にしない）。あらすじが
    先。段3-4 より前の企画（ID が []）は空。"""
    out: list[tuple[str, str]] = []
    for kind, ids in (("synopsis", "synopsis_ids"), ("scene", "scene_ids")):
        for rid in chapter.get(ids) or []:
            row = data.story.get(rid)
            if row is not None and row.part == kind and not row.empty:
                out.append((kind, rid))
    return out


def _saying_marks(chapter: dict[str, Any], data: EpisodeData) -> list[tuple[str, str]]:
    sid = saying_of(chapter, data)
    return [(kind, sid) for kind in SAYING_TOLD] if sid else []


def _allowed_pairs(chapter: dict[str, Any], data: EpisodeData) -> list[tuple[str, str]]:
    role = chapter.get("role")
    plan = data.plan
    pairs: list[tuple[str, str]] = []
    if role == "opening":
        if layout_of(data)["opening"] == "saying":
            pairs += _saying_marks(chapter, data)
        pairs += _opening_marks(chapter, data) + _opening_questions(data)
    elif role == "stats_past":
        pairs += _past_marks(chapter, data)
    elif role == "stats_now":
        pairs += _stat_marks(stat_keys_for(chapter, plan))
        pairs += [("stat_name", k) for k in _with_endpoints(_past_keys(plan))]
    elif role == "study":
        for fid in chapter.get("finding_ids") or []:
            pairs += [(k, fid) for k in finding_kinds(fid, data)]
    elif role in COPING_ROLES:
        pairs += _saying_marks(chapter, data)
        tid = chapter.get("target_id")
        if tid:
            kinds = ("question", "question2", "answer", proposal_kind(tid, data))
            pairs += [(k, tid) for k in kinds]
        for fid in chapter.get("finding_ids") or []:
            pairs += [(k, fid) for k in finding_kinds(fid, data)]
        sid = _senjin_id(chapter, data)
        if sid:
            pairs += [(k, sid) for k in SENJIN_KINDS_ALLOWED]
    elif role == "recap":
        main = _main_target(plan)
        if main and not own_question(data):
            pairs += [("question", main), ("question2", main)]
        pairs += [("answer", tid) for tid in chapter.get("target_ids") or []]
    elif role == "story":
        for cid in chapter.get("candidate_ids") or []:
            pairs += [(k, cid) for k in ("quote", "title", "author")]
        pairs += story_marks(chapter, data)
        for fid in chapter.get("fact_ids") or []:
            pairs.append(("fact", fid))
            fact = data.facts.get(fid)
            for slot in getattr(fact, "slots", None) or {}:
                pairs.append(("fact", f"{fid}.{slot}"))
    return list(dict.fromkeys(pairs))


def allowed_marks(chapter: dict[str, Any], data: EpisodeData) -> dict[str, str]:
    """その章で使ってよい記号の文 → 差し込まれる文（差し込めないものは空文字）。"""
    from koten.script.gates import resolver_for

    resolver = resolver_for(data)
    out: dict[str, str] = {}
    for kind, key in _allowed_pairs(chapter, data):
        text = mark(kind, key)
        try:
            out[text] = resolver.resolve(text)
        except UnresolvedPlaceholder:
            out[text] = ""
    return out


def _saying_needs(chapter: dict[str, Any], data: EpisodeData) -> list[Need]:
    """名言から始める章の要る記号（名言の無い章は空）。"""
    sid = saying_of(chapter, data)
    if sid is None:
        return []
    return [
        Need(
            ("saying",),
            sid,
            f"昔の人の言葉（{mark('saying', sid)}）を、章のはじめの段落に、記号だけで置く",
        ),
        Need(
            ("saying_about",),
            sid,
            f"誰の言葉か（{mark('saying_about', sid)}）で、次の段落を始める",
        ),
    ]


def _opening_needs(chapter: dict[str, Any], data: EpisodeData) -> list[Need]:
    """はじめの章の要る記号（入り方ごと）。人の一場面から＝無し（人物の呼び名は s_checks が見る）、
    名言から＝昔の人の言葉と、誰の言葉か、
    回の問いから＝回の問い（後半の問いがあれば続きも。回の問いの無い企画は数字からと同じ）、
    数字から＝統計の名前と動き（動きの記号が無ければ名前）。"""
    opening = layout_of(data)["opening"]
    if opening == "scene":
        return []
    if opening == "saying":
        return _saying_needs(chapter, data)
    if questions := _opening_questions(data):
        main = questions[0][1]
        out = [
            Need(
                ("question",),
                main,
                f"はじめの章で、この回の問い（{{{{question:{main}}}}}）を語りに入れる"
                "（答えはまだ言わない）",
            )
        ]
        if len(questions) > 1:
            out.append(
                Need(
                    ("question2",),
                    main,
                    f"問いの続き（{{{{question2:{main}}}}}）を、問いのすぐあとに入れる",
                )
            )
        return out
    if any(kind == "stat_move" for kind, _ in _opening_marks(chapter, data)):
        return [
            Need(
                ("stat_move",),
                "",
                "冒頭に、昔と比べる統計の名前と動き（{{stat_name:比べる鍵}}は"
                "{{stat_move:比べる鍵}}。）を 1 つ以上入れる（数と年は読まない）",
            )
        ]
    return [
        Need(
            ("stat_name",),
            "",
            "冒頭に、統計の名前（{{stat_name:鍵}}）を 1 つ以上入れる（数と年は読まない）",
        )
    ]


def needs(chapter: dict[str, Any], data: EpisodeData) -> list[Need]:
    """その章の語りに入れる記号。"""
    role = chapter.get("role")
    out: list[Need] = []
    if role == "opening":
        out += _opening_needs(chapter, data)
    elif role == "stats_past":
        out += _past_needs(chapter, data)
    elif role == "stats_now":
        if key := lead_stat(chapter, data):
            out.append(Need(("stat_name",), key, f"統計の名前（{{{{stat_name:{key}}}}}）を入れる"))
            out.append(Need(("stat_value",), key, f"数（{{{{stat_value:{key}}}}}）を入れる"))
    elif role == "study":
        out += _finding_needs(chapter, data)
    elif role in COPING_ROLES:
        # 問い（question・question2）は使ってよいが、要らない（答えから入ってよい。問いは画面の
        # 答えのカードに出る。2026-12-28 オーナーが「はい」と言った見本の話し方）
        out += _saying_needs(chapter, data)
        tid = chapter.get("target_id")
        if tid:
            say = proposal_kind(tid, data)
            out += [
                Need(("answer",), tid, f"答え（{{{{answer:{tid}}}}}）をこの章の語りに入れる"),
                Need((say,), tid, f"提案（{mark(say, tid)}）を語りに入れる"),
            ]
        out += _finding_needs(chapter, data)
        sid = _senjin_id(chapter, data)
        if sid:
            out.append(Need(("senjin",), sid, f"先人のしたこと（{{{{senjin:{sid}}}}}）を入れる"))
            out.append(
                Need(("senjin_name",), sid, f"先人の名前（{{{{senjin_name:{sid}}}}}）を入れる")
            )
    elif role == "recap":
        for tid in chapter.get("target_ids") or []:
            out.append(Need(("answer",), tid, f"答え（{{{{answer:{tid}}}}}）をまとめに入れる"))
        main = _main_target(data.plan)
        if main and not own_question(data):
            out.append(
                Need(
                    ("question",),
                    main,
                    f"まとめに、この回の問い（{{{{question:{main}}}}}）を入れる"
                    "（対処法の章のほかの問いは読まない）",
                )
            )
            if has_second(main, data):
                out.append(
                    Need(
                        ("question2",),
                        main,
                        f"問いの続き（{{{{question2:{main}}}}}）を、問いのすぐあとに入れる"
                        "（答えは、続きの問いへの答え）",
                    )
                )
    elif role == "story":
        for kind, rid in story_marks(chapter, data):
            if kind == "synopsis":
                why = (
                    f"あらすじ（{{{{synopsis:{rid}}}}}）を、なぜ読むかの文のあと、一節の前に、"
                    "それだけで 1 文として置く"
                )
            else:
                why = (
                    f"人物の状況（{{{{scene:{rid}}}}}）を、あらすじのあと、一節の前に、"
                    "それだけで 1 文として置く"
                )
            out.append(Need((kind,), rid, why))
        out.append(Need(("quote",), "", "物語の一節（{{quote:候補の鍵}}）を入れる"))
    return out


def episode_proposals(data: EpisodeData) -> list[str]:
    """回の提案の文（対処法の章の的の提案。章の順）。おわりの章の材料と、おわりの章・物語の章の
    判定役の一覧（提案に無い行いの足しを見る）で使う。"""
    return [
        data.targets[c["target_id"]]["proposal"]["text"]
        for c in data.plan.get("chapters", [])
        if c.get("role") in COPING_ROLES and c.get("target_id") in data.targets
    ]


def episode_answers(data: EpisodeData) -> list[str]:
    """回の答えの文（対処法の章の的の答え。章の順。episode_proposals と同じ章だけ）。物語の章の
    材料で、最後の私の考えをどの答えにつなげるかを示すために使う。"""
    return [
        data.targets[c["target_id"]]["answer"]
        for c in data.plan.get("chapters", [])
        if c.get("role") in COPING_ROLES and c.get("target_id") in data.targets
    ]


# 答えの数と番号を言う漢数字（道しるべ。「二つ」「一つ目の答え」）。答えは回に 5 つまで
COUNT_WORDS = ("", "一", "二", "三", "四", "五")


def answer_chapter_ids(data: EpisodeData) -> list[str]:
    """答えのある対処法の章の ID（企画の順。episode_answers と同じ章）。"""
    return [
        c.get("chapter_id") or ""
        for c in data.plan.get("chapters", [])
        if c.get("role") in COPING_ROLES and c.get("target_id") in data.targets
    ]


def _past_needs(chapter: dict[str, Any], data: EpisodeData) -> list[Need]:
    """昔と比べる章の要る記号：頭の統計（lead_stat）の名前・年・数（動きは、読んでも読まなくてもよい）。
    ほかの統計は語りに無くてよい（読まなければ、画面と説明欄に出る）。"""
    key = lead_stat(chapter, data)
    if not key:
        return []
    out = [Need(("stat_name",), key, f"統計の名前（{{{{stat_name:{key}}}}}）を入れる")]
    for end in endpoints(key) or [key]:
        out.append(Need(("stat_value",), end, f"数（{{{{stat_value:{end}}}}}）を入れる"))
    for end in endpoints(key):
        out.append(Need(("stat_year",), end, f"年（{{{{stat_year:{end}}}}}）を入れる"))
    return out


def _finding_needs(chapter: dict[str, Any], data: EpisodeData) -> list[Need]:
    out: list[Need] = []
    for fid in chapter.get("finding_ids") or []:
        say = Need(("finding_say",), fid, f"研究の短い一文（{{{{finding_say:{fid}}}}}）を入れる")
        if how_ready(fid, data):
            how, by = mark("finding_how", fid), mark("finding_by", fid)
            out += [
                Need(("finding_how",), fid, f"研究で誰に何をしたかの一文（{how}）を入れる"),
                Need(("finding_by",), fid, f"研究を発表した人と年（{by}ものだ。）を入れる"),
                say,
            ]
            continue
        out.append(say)
        out.append(
            Need(
                ("finding_src",),
                fid,
                f"研究の出典（{{{{finding_src:{fid}}}}}）を、短い一文と同じ文に入れる",
            )
        )
    return out


def balanced(text: str) -> bool:
    """「」『』がどれも閉じていて、入れ子の順も合っているか。"""
    stack: list[str] = []
    for ch in text:
        if ch in BRACKETS:
            stack.append(BRACKETS[ch])
        elif ch in BRACKETS.values() and (not stack or stack.pop() != ch):
            return False
    return not stack


def sentences(text: str, resolver: Resolver) -> list[Sentence]:
    """語りを文に切る。「。！？」と、答えが「。」で終わる記号（SENTENCE_MARKS）のあとで切る。記号の中と、「」『』の中では切らない（例え話の会話
    「お先に失礼します。」と言った。は 1 文）。括弧が閉じていない段落は、括弧を見ずに切る（閉じ
    忘れで文を隠さない）。空の切れ端は文にしない。"""
    pieces: list[str] = []
    cur = ""
    pending = False  # 切る場所に来た（続く「。」や閉じ括弧は前の文に付ける）
    track = balanced(text)
    depth = 0  # 「」『』の深さ（track のときだけ数える）

    def flush() -> None:
        nonlocal cur, pending
        if cur.strip():
            pieces.append(cur.strip())
        cur, pending = "", False

    def plain(seg: str) -> None:
        nonlocal cur, pending, depth
        for ch in seg:
            if pending and ch not in TERMINATORS + CLOSERS:
                flush()
            cur += ch
            if track and ch in BRACKETS:
                depth += 1
            elif track and ch in BRACKETS.values():
                depth -= 1
            elif ch in TERMINATORS and depth == 0:
                pending = True  # 次の文字（または記号）が来るまで持ち越す

    pos = 0
    for m in PLACEHOLDER.finditer(text):
        plain(text[pos : m.start()])
        if pending:
            flush()
        cur += m.group(0)
        if m.group(1) in SENTENCE_MARKS and depth == 0:
            try:
                ends = resolver.resolve(m.group(0)).endswith("。")
            except UnresolvedPlaceholder:
                ends = False
            pending = ends
        pos = m.end()
    plain(text[pos:])
    flush()
    return [Sentence(raw=p, ai=PLACEHOLDER.sub("", p).strip(), marks=marks(p)) for p in pieces]
