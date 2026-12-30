"""プレースホルダの差し込み（SPEC §8.7・R6）。

台本を書く LLM には、引用・出典・著者名・作品名・統計の数字を書かせず、次の記号で指定させる。
音声化・画面づくりの前に、DB の値で機械的に置き換える。これで引用文は必ず原文と一致する。

- {{quote:<candidate_id>}}   一節の原文
- {{quote_ja:<candidate_id>}} 古典の一節の日本語（古い日本語訳か、承認済みの自前の訳。M8b）
- {{source:<candidate_id>}}  著者『作品名』（訳者訳）章（画面・語りで出典を言うとき）
- {{author:<candidate_id>}}  著者名
- {{title:<candidate_id>}}   『作品名』
- {{stat:<stat_id>}}         統計の内容と値（例：……は32.9%（労働安全衛生調査、2025年））
- {{worry:<worry_id>}}       一般化した悩み文
- {{fact:<fact_id>}}         背景の事実の確認済みの1文（形式 S の回はである調の終わり。plain_fact）
- {{fact:<fact_id>.<項目>}}  その事実の項目（人名・地名・作品名・年・年齢・数。year_wareki で和暦）
- {{def:<J-…>}}               昔の辞書の語釈（資料のまま。「」の中に置く）
- {{def_src:<J-…>}}           その辞書（例：1891年（明治24年）の『言海』）
- {{interp:<I-…>}}            時代の解釈（訓読・古い訳・注釈。資料のまま。「」の中に置く）
- {{interp_src:<I-…>}}        その資料
- {{finding:<FN-…>}}          研究の一文（人が論文の本文で確かめて書いた文）
- {{finding_src:<FN-…>}}      その研究（例：ミシガン大学の調査（2019年））
- {{finding_pop:<FN-…>}}      その研究で調べた人（台帳の population_ja。例：アメリカの大学生300人）
- {{finding_limits:<FN-…>}}   その研究の限界（台帳の limits_ja）

形式 S（段3）で足す記号（語りで使う名前・数・年・動きは、確かめた短い言い方か、DB の値）：
- {{stat_name:<鍵>}}・{{stat_value:<鍵>}}・{{stat_year:<鍵>}}・{{stat_move:<鍵>}}・{{stat_src:<鍵>}}
  統計の名前（短い言い方）・数と単位・年（期）・動きの言葉・出典。鍵は stat と同じ
- {{finding_say:<FN-…>}}・{{finding_pop_point:<FN-…>}}・{{finding_limits_point:<FN-…>}}
  研究の短い一文・調べた人（名詞の形）・限界（名詞の形）。確かめた短い言い方だけ
- {{finding_how:<FN-…>}}・{{finding_by:<FN-…>}}
  研究を三つの短い文で話すときの、誰に何をしたかの一文（確かめた短い言い方だけ）と、
  発表した所・人・年（台帳の所属・著者・年からコードが作る。「…が、2025年に発表した」）
- {{senjin:<SJ-…>}}・{{senjin_name:<SJ-…>}}・{{senjin_who:<SJ-…>}}・{{senjin_src:<SJ-…>}}
  先人のしたこと・名前・どんな人か（短い言い方）・出典
- {{saying:<MG-…>}}・{{saying_about:<MG-…>}}・{{saying_src:<MG-…>}}
  名言（名言の台帳 config/sayings.csv の言葉。声は確かめた読みで読む）・それが誰の、いつの、何の
  言葉かの一文・出典。言葉は、章の始めの、記号だけの段落に置く
- {{question:<的>}}・{{question2:<的>}}・{{answer:<的>}}・{{proposal:<的>}}
  的の一覧（回の企画の thesis）の問い（前半・後半）・答え・提案
- {{proposal_say:<的>}}
  提案を、語りで聞きやすい短い文に分けた言い方（確かめた短い言い方だけ。「。」で終わる）
- {{synopsis:<SY-…>}}・{{scene:<SC-…>}}
  物語の作品のあらすじ・一節の人物の状況（台帳 synopses.csv・scenes.csv の確かめた行の文。
  物語の章でだけ、記号だけで 1 文として読む。段3-4）
- {{num:<鍵>}}・{{val:<鍵>}}
  「なぜ」の回の、声で読む数の言い方（「四割」「およそ二十分」）と、同じ数の正確な値と単位
  （「40.5%」「21分」）。言い方は台本のファイルの numbers に書き、値は台帳の数と置いた仮定から
  プログラムが計算する。言い方が値と合わなければ差し込まない（koten.why.numbers）
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from koten.authors import author_label, translator_label
from koten.findings import published_by
from koten.ref.store import ref_source_label, ref_text
from koten.stats.series import norm_unit, to_decimal
from koten.survey_publishers import cite

if TYPE_CHECKING:
    from collections.abc import Mapping

    from koten.sayings import Saying
    from koten.senjin import Senjin
    from koten.shortlines import ShortLine
    from koten.story.ledger import StoryRow
    from koten.why.numbers import Number

PLACEHOLDER = re.compile(
    r"\{\{(quote|quote_ja|source|author|title|stat|stat_name|stat_value|stat_year|stat_move"
    r"|stat_src|worry|fact|def|def_src|interp|interp_src"
    r"|finding|finding_src|finding_pop|finding_limits|finding_say|finding_pop_point"
    r"|finding_limits_point|finding_how|finding_by|senjin|senjin_name|senjin_who|senjin_src"
    r"|saying|saying_about|saying_src"
    r"|question|question2|answer|proposal|proposal_say|synopsis|scene|num|val)"
    r":([^{}]+?)\}\}"
)
STAT_KINDS = ("stat", "stat_name", "stat_value", "stat_year", "stat_move", "stat_src")
FINDING_SAY_KINDS = (
    "finding_say",
    "finding_pop_point",
    "finding_limits_point",
    "finding_how",
    "finding_by",
)
FINDING_KINDS = ("finding", "finding_src", "finding_pop", "finding_limits", *FINDING_SAY_KINDS)
SENJIN_KINDS = ("senjin", "senjin_name", "senjin_who", "senjin_src")
SAYING_KINDS = ("saying", "saying_about", "saying_src")  # 名言の台帳
PROPOSAL_KINDS = ("proposal", "proposal_say")  # 提案の文と、短い文に分けた言い方
THESIS_KINDS = ("question", "question2", "answer", *PROPOSAL_KINDS)
STORY_KINDS = ("synopsis", "scene")  # あらすじ・人物の状況（種類の名前は台帳の行の part と同じ）
NUMBER_KINDS = ("num", "val")  # 「なぜ」の回の、声で読む数と、その正確な値
NO_STORY = "あらすじ・人物の状況の行が使えない（uv run koten story draft --episode latest）"
# 形式 S の台本だけで使う記号（A〜D の台本では使えない。{{stat:…}} は A〜D の記号）
S_ONLY_KINDS = (
    *(k for k in STAT_KINDS if k != "stat"),
    *FINDING_SAY_KINDS,
    *SENJIN_KINDS,
    *SAYING_KINDS,
    *THESIS_KINDS,
    *STORY_KINDS,
    *NUMBER_KINDS,
)
# 短い言い方の欄（kind → 台帳 short_lines.csv の列）
SHORT_FIELDS = {
    "finding_say": "say_ja",
    "finding_pop_point": "pop_point_ja",
    "finding_limits_point": "limits_point_ja",
    "finding_how": "say_ja",
    "senjin_who": "who_ja",
}
# 短い言い方の記号 → 台帳の行の種類（short_id の頭）。ここに無い記号は finding の行
SHORT_LINE_KINDS = {"finding_how": "finding_how", "senjin_who": "senjin"}
NO_SHORT = "確かめた短い言い方が無い（uv run koten short todo --episode latest）"
REF_KINDS = {"def": "J-", "def_src": "J-", "interp": "I-", "interp_src": "I-"}
# 研究の記号と、差し込む台帳の欄（D-034。調べた人と限界も人が論文の本文で確かめた値）
FINDING_FIELDS = {
    "finding": "claim_ja",
    "finding_src": "source_label",
    "finding_pop": "population_ja",
    "finding_limits": "limits_ja",
}
ANY_BRACES = re.compile(r"\{\{[^{}]*\}\}")
# 形式 S の語り（である調）で読む、事実の文（項目の無い {{fact:ID}}）の終わり。先に自動の事実の文
# （koten.facts.store.derive_auto）の終わりの形を、無ければ「でした。」「です。」を、1 文ずつ直す
# （2026-12-10 オーナーの見直し②。A〜D は文のまま）
PLAIN_FACT_TAILS = (
    ("に亡くなりました。", "に亡くなった。"),
    ("による日本語訳です。", "による日本語訳だ。"),
    ("』です。", "』だ。"),
    ("」に載りました。", "」に載った。"),
    ("」です。", "」だ。"),
    ("年あまりがたちます。", "年あまりがたつ。"),
    ("でした。", "だった。"),
    ("です。", "だ。"),
)
_OPEN = {"「": "」", "『": "』"}


def stat_keys(text: str) -> list[str]:
    """文の中の統計の記号（{{stat:…}}）。差し込みと同じに前後の空白を取り、出てきた順・重ねない。"""
    keys = (m.group(2).strip() for m in PLACEHOLDER.finditer(text) if m.group(1) == "stat")
    return list(dict.fromkeys(keys))


def is_saying(seg: dict[str, Any]) -> bool:
    """名言の段落か（kind が quote で、記号が {{saying:ID}} の段）。"""
    return seg.get("kind") == "quote" and (seg.get("text") or "").startswith("{{saying:")


def marks(text: str) -> list[tuple[str, str]]:
    """文の中の記号（種類, 鍵）。差し込みと同じに前後の空白を取り、出てきた順・重ねない。"""
    found = ((m.group(1), m.group(2).strip()) for m in PLACEHOLDER.finditer(text))
    return list(dict.fromkeys(found))


def stat_refs(text: str) -> list[str]:
    """文の中の統計の記号（STAT_KINDS のどれか）の鍵。出てきた順・重ねない。"""
    return list(dict.fromkeys(key for kind, key in marks(text) if kind in STAT_KINDS))


class UnresolvedPlaceholder(KeyError):
    pass


def _fact_sentences(text: str) -> list[str]:
    """事実の文を「。」で 1 文ずつに切る（「」『』の中の「。」では切らない）。"""
    out: list[str] = []
    cur, depth = "", 0
    for ch in text:
        cur += ch
        if ch in _OPEN:
            depth += 1
        elif ch in _OPEN.values() and depth:
            depth -= 1
        elif ch == "。" and depth == 0:
            out.append(cur)
            cur = ""
    return [*out, cur] if cur else out


def plain_fact(text: str) -> str:
    """事実の文を、1 文ずつである調の終わりにする（PLAIN_FACT_TAILS。文の終わりだけを見る。
    「」『』の中の文は変えない）。"""
    out = []
    for sent in _fact_sentences(text):
        for polite, plain in PLAIN_FACT_TAILS:
            if sent.endswith(polite):
                sent = sent[: -len(polite)] + plain
                break
        out.append(sent)
    return "".join(out)


def format_stat(s: dict[str, Any]) -> str:
    """統計の記号の答え（koten.stats.keys）の文。数・期・動きの言葉はコードが書く（R6）。

    kind の無い行（stats.csv の行）は今の文。系列の1点（point）は
    「{label}は{値}（{調査名}、{期}）」、比べる2点（compare）は format_compare。単位が「指数」か
    「指数（基準）」なら（index_base）、値に単位を付けず、基準を閉じ括弧の頭に置く
    （format_compare と同じ）。年ごとの注（答えの year_notes。設計 §6.11）は閉じ括弧の終わりに
    「。」でつなぐ（「（国民生活基礎調査、1995年。1995年は兵庫県を除く）」）。year_notes は 1 つの
    年の注だけで、from の注（「2019年から、…」）は答えの screen_year_notes にあり、文では言わない
    （画面に出す。2026-12-01 オーナー）。"""
    if s.get("kind") == "compare":
        return format_compare(s)
    if s.get("kind") == "point":
        unit = s.get("unit") or ""
        base = index_base(unit)
        value = f"{s['value']}{'' if base is not None else unit}"
        when = "、".join(x for x in (s.get("survey") or "", s.get("period_label") or "") if x)
        return f"{s['label']}は{value}{_closing(base, when, *_year_notes(s))}"
    unit = s.get("unit") or ""
    value = f"{s['value']}{unit}"
    survey = s.get("survey") or ""
    year = f"、{s['year']}年" if s.get("year") else ""
    where = f"（{survey}{year}）" if survey else ""
    return f"{s['label']}は{value}{where}"


UNCHANGED = "変わらなかった"  # 2 つの数が同じときの動きの言葉
# 形式 S の {{stat_move:…}} は、比べる文の形「…{{stat_value:年2}}に{{stat_move:…}}。」の「に」の
# あとに入る。2 つの数が同じときは「…253万人になり、変わらなかった。」と読む
UNCHANGED_AFTER_NI = f"なり、{UNCHANGED}"


def format_compare(s: dict[str, Any]) -> str:
    """比べる2点の文（設計 §6.3・R2-14。2 つの期と数を必ず並べる。動きの言葉は move_word）。

    「{label}は、{期1}の{値1}{単位}から、{期2}には{値2}{単位}に{動き}（{調査名}）」。2 つの数が
    同じなら「{label}は、{期1}の{値1}{単位}から、{期2}も{値2}{単位}で、変わらなかった（{調査名}）」。
    閉じ括弧の中は、指数の基準・調査名・年ごとの注（答えの year_notes。1 つの年の注だけ。設計
    §6.11）の順に「。」でつなぐ（「（国民生活基礎調査。1995年は兵庫県を除く）」）。from の注は
    言わない（答えの screen_year_notes。画面に出す。2026-12-01 オーナー）。
    """
    unit = s.get("unit") or ""
    base = index_base(unit)
    shown = "" if base is not None else unit
    v1, v2 = str(s["value1"]), str(s["value2"])
    p1, p2 = s["period_label1"], s["period_label2"]
    move = move_word(s["label"], unit, v1, v2)
    where = _closing(base, s.get("survey") or "", *_year_notes(s))
    if move == UNCHANGED:
        return f"{s['label']}は、{p1}の{v1}{shown}から、{p2}も{v2}{shown}で、{move}{where}"
    return f"{s['label']}は、{p1}の{v1}{shown}から、{p2}には{v2}{shown}に{move}{where}"


def _year_notes(s: dict[str, Any]) -> list[str]:
    """答えの文で言う年ごとの注の文（koten.stats.keys.series_entry が year_notes に入れる 1 つの
    年の注。無ければ []）。画面の注（screen_year_notes）は読まない。"""
    return [str(x) for x in s.get("year_notes") or [] if str(x)]


def _closing(*parts: str | None) -> str:
    """文の終わりの括弧。空でない部分を「。」でつなぐ（どれも空なら括弧を付けない）。"""
    inner = "。".join(p for p in parts if p)
    return f"（{inner}）" if inner else ""


_OPENS, _CLOSES = "（(", "）)"  # 括弧（全角・半角。1 組の中で混ざってもよい）


def _tail_group_start(text: str) -> int | None:
    """text の終わりの閉じ括弧と釣り合う開き括弧の位置。後ろから深さを数えるので、入れ子の
    括弧も1組として見る。閉じ括弧で終わらないか、釣り合う開き括弧が無ければ None。"""
    if not text or text[-1] not in _CLOSES:
        return None
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] in _CLOSES:
            depth += 1
        elif text[i] in _OPENS:
            depth -= 1
            if depth == 0:
                return i
    return None


def strip_tail_notes(label: str) -> str:
    """label の終わりの括弧の注を何度でも外す（「…の割合（年平均）(推計)」→「…の割合」、
    「…の割合（労働安全衛生調査（実態調査））」→「…の割合」）。終わりが括弧でなければそのまま。"""
    head = label.strip()
    while (i := _tail_group_start(head)) is not None:
        head = head[:i].rstrip()
    return head


_strip_tail_notes = strip_tail_notes  # 前の名前（tests/test_stat_keys.py が import する）


def is_ratio_unit(unit: str) -> bool:
    """割合の単位か：単位が % かポイント（norm_unit のあと。同じ文字のときだけで、「%ポイント」の
    ように、ほかの字が付いた単位は違う）。"""
    return norm_unit(unit) in {"%", "ポイント"}


def is_ratio(label: str, unit: str) -> bool:
    """割合の数か：単位が % かポイント（is_ratio_unit）か、label の終わりの括弧の注（入れ子も）を
    何度でも外した残り（strip_tail_notes）が「割合」「率」で終わる。比べる文の動きの言葉
    （move_word）と、統計の流れの区切りの一文の「この{n}つの割合は」（plan/storyline.py）が、
    同じこの決まりで決める。"""
    return is_ratio_unit(unit) or strip_tail_notes(label).endswith(("割合", "率"))


def move_word(label: str, unit: str, value1: str, value2: str) -> str:
    """value1 から value2 への動きの言葉（R2-14。コードが書く。2026-11-26 オーナー：Q1 の a）。

    数は Decimal で比べ、同じ（11.0 と 11 も）なら「変わらなかった」。割合の数（is_ratio：単位が
    % かポイントか、label の終わりの括弧の注を外した残りが「割合」「率」で終わる）なら
    「上がった・下がった」、ほかは「増えた・減った」。数として読めなければ ValueError。"""
    a, b = to_decimal(value1), to_decimal(value2)
    if a is None or b is None:
        raise ValueError(f"数として読めない（{value1!r}・{value2!r}）")
    if a == b:
        return UNCHANGED
    if is_ratio(label, unit):
        return "上がった" if b > a else "下がった"
    return "増えた" if b > a else "減った"


def index_base(unit: str) -> str | None:
    """指数の単位の基準。単位が「指数」だけなら ""、「指数」のあとが釣り合う括弧 1 組だけなら
    その中（「指数（2020年平均＝100）」→「2020年平均＝100」）。ほかは None（指数で始まらない
    単位も、「指数（2020年＝100）（季節調整値）」も、ふつうの単位として値のあとに付ける）。"""
    u = (unit or "").strip()
    if not u.startswith("指数"):
        return None
    rest = u.removeprefix("指数").strip()
    if not rest:
        return ""
    if _tail_group_start(rest) == 0:
        return rest[1:-1].strip()
    return None


SECTION_MAX = 30  # 出典に入れる章の名前の上限（本文が混ざった長い章名を語らせない）


def short_section(section: str) -> str:
    """章の名前（「大見出し / 中見出し / 小見出し」）が長ければ深い見出しから外し、
    1つにしてもまだ長ければ切る。"""
    parts = [p.strip() for p in (section or "").split(" / ") if p.strip()]
    while len(parts) > 1 and len(" / ".join(parts)) > SECTION_MAX:
        parts.pop()
    out = " / ".join(parts)
    if len(out) > SECTION_MAX:
        out = out[:SECTION_MAX].rstrip() + "…"
    return out


def format_source(c: dict[str, Any]) -> str:
    author = author_label(c)
    translator = translator_label(c)
    translator = f"（{translator}訳）" if translator else ""
    section = short_section(c.get("section") or "")
    section = f"「{section}」" if section else ""
    return f"{author}『{c['title']}』{translator}{section}"


class Resolver:
    def __init__(
        self,
        candidates: dict[str, dict[str, Any]],
        stats: dict[str, dict[str, Any]],
        worries: dict[str, str],
        facts: dict[str, Any] | None = None,
        refs: dict[str, dict[str, Any]] | None = None,
        findings: dict[str, dict[str, Any]] | None = None,
        readings: dict[str, Any] | None = None,
        expected: dict[str, dict[str, Any]] | None = None,
        short: dict[str, ShortLine] | None = None,
        senjin: dict[str, Senjin] | None = None,
        targets: dict[str, dict[str, Any]] | None = None,
        plain_facts: bool = False,
        story: Mapping[str, StoryRow] | None = None,
        sayings: Mapping[str, Saying] | None = None,
        numbers: Mapping[str, Number] | None = None,
    ):
        self.candidates = candidates
        self.stats = stats
        self.worries = worries
        self.facts = facts or {}  # この回の企画に付いた、使える事実だけ（koten.facts.model.Fact）
        self.refs = refs or {}  # この回の企画に付いた、確かめ済みの語釈・解釈だけ
        self.findings = findings or {}  # この回の企画に付いた、使える研究の一文だけ（D-034）
        # 古典の一節の日本語（候補ID → koten.shiyaku.store.Reading。M8b）
        self.readings = readings or {}
        # 書いた台本を読むときの、書いたときの訳（候補ID → translation）。違えば差し込まない
        self.expected = expected or {}
        # 形式 S：確かめた短い言い方（short_id → 行）・企画の先人の行・企画の的（鍵 → thesis の形）
        self.short = short or {}
        self.senjin = senjin or {}
        self.targets = targets or {}
        # 形式 S：項目の無い事実の記号を、である調の文で入れる（plain_fact。項目の値は変えない）
        self.plain_facts = plain_facts
        # 形式 S：企画の物語の章のあらすじ・人物の状況の行（ID → 行。使える行だけ。段3-4）
        self.story = story or {}
        # 形式 S：企画の章の始めに置く名言の行（ID → 行。オーナーが確かめた行だけ）
        self.sayings = sayings or {}
        # 「なぜ」の回：企画の numbers（鍵 → 式と声の言い方。値は self.stats の今の数から出す）
        self.numbers = numbers or {}

    def value(self, kind: str, key: str) -> str:
        return self._value(kind, key, speech=False)

    def _value(self, kind: str, key: str, *, speech: bool) -> str:
        """speech のときは、語釈・解釈・一節の日本語を、人が確かめた読み上げの読みで返す。

        読み（かな）が無ければ、画面と同じ本文。ほかの記号は画面と同じ。
        """
        key = key.strip()
        if kind in ("quote", "quote_ja", "source", "author", "title"):
            c = self.candidates.get(key)
            if c is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の一節にない候補")
            if kind == "quote":
                return c["quote_text"]
            if kind == "quote_ja":
                r = self.readings.get(key)
                if r is None:
                    raise UnresolvedPlaceholder(
                        f"{{{{quote_ja:{key}}}}}：この一節の日本語がまだありません"
                        "（koten shiyaku draft → approve）"
                    )
                exp = self.expected.get(key)
                if exp is not None and (
                    exp["ref"] != r.ref or (exp.get("sha") and exp["sha"] != r.sha)
                ):
                    raise UnresolvedPlaceholder(
                        f"{{{{quote_ja:{key}}}}}：台本のあとで一節の日本語が変わった"
                        f"（{exp['ref']}→{r.ref}。koten script --force で書き直す）"
                    )
                return (r.speech or r.text) if speech else r.text
            if kind == "source":
                return format_source(c)
            if kind == "author":
                return author_label(c)
            return f"『{c['title']}』"
        if kind == "stat":
            s = self.stats.get(key)
            if s is None:
                raise UnresolvedPlaceholder(f"{{{{stat:{key}}}}}：この回の統計にない")
            return format_stat(s)
        if kind in STAT_KINDS:
            return self._stat_part(kind, key)
        if kind in SHORT_FIELDS:
            return self._short_text(kind, key)
        if kind in SENJIN_KINDS:
            s = self.senjin.get(key)
            if s is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い先人の行")
            return {"senjin": s.text_ja, "senjin_name": s.person_ja, "senjin_src": s.source_ja}[
                kind
            ]
        if kind in SAYING_KINDS:
            m = self.sayings.get(key)
            if m is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い名言の行")
            if kind == "saying":
                return m.spoken if speech else m.inline
            return m.about_ja if kind == "saying_about" else m.source_ja
        if kind in NUMBER_KINDS:
            return self._number(kind, key)
        if kind in STORY_KINDS:
            row = self.story.get(key)
            if row is None or row.part != kind or row.empty or not row.usable:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：{NO_STORY}")
            return row.text_ja  # 読み上げも画面と同じ文
        if kind in THESIS_KINDS:
            t = self.targets.get(key)
            if t is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い的")
            if kind == "proposal":
                return t["proposal"]["text"]
            if kind == "proposal_say":
                from koten.shortlines import proposal_line

                line = proposal_line(self.short, key, t.get("proposal") or {})
                if line is None:
                    raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：{NO_SHORT}")
                return line.say_ja
            return t[{"question": "question_first", "question2": "question_second"}.get(kind, kind)]
        if kind == "worry":
            w = self.worries.get(key)
            if w is None:
                raise UnresolvedPlaceholder(f"{{{{worry:{key}}}}}：この回の悩みにない")
            return w
        if kind == "fact":
            fid, _, slot = key.partition(".")
            fid, slot = fid.strip(), slot.strip()
            f = self.facts.get(fid)
            if f is None:
                raise UnresolvedPlaceholder(f"{{{{fact:{key}}}}}：この回の企画に無い事実")
            if not slot:
                return plain_fact(f.text_ja) if self.plain_facts else f.text_ja
            try:
                return f.slot_text(slot)
            except (KeyError, ValueError) as e:
                raise UnresolvedPlaceholder(f"{{{{fact:{key}}}}}：{e}") from e
        if kind in REF_KINDS:
            r = self.refs.get(key)
            if r is None or not key.startswith(REF_KINDS[kind]):
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い語釈・解釈")
            if kind.endswith("_src"):
                return ref_source_label(r)
            return (r.get("reading") or ref_text(r)) if speech else ref_text(r)
        if kind in FINDING_FIELDS:
            f = self.findings.get(key)
            if f is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い研究")
            value = f.get(FINDING_FIELDS[kind]) or ""
            if not value:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：台帳のこの欄が空")
            return value
        if kind == "finding_by":
            f = self.findings.get(key)
            if f is None:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：この回の企画に無い研究")
            value = published_by(f)
            if not value:
                raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：台帳の著者か年が空")
            return value
        raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}")

    def _number(self, kind: str, key: str) -> str:
        """「なぜ」の回の数：声の言い方（num）か、正確な値と単位（val）。"""
        from koten.why.numbers import NumberError, compute, exact_text, say_problem

        here = f"{{{{{kind}:{key}}}}}"
        try:
            value = compute(key, self.numbers, self.stats)
        except NumberError as e:
            raise UnresolvedPlaceholder(f"{here}：{e}") from e
        n = self.numbers[key]
        if kind == "val":
            return exact_text(n, value)
        if problem := "声の言い方（say）が無い" if not n.say else say_problem(n.say, value, n.unit):
            raise UnresolvedPlaceholder(f"{here}：{problem}")
        return n.say

    def _short_text(self, kind: str, key: str) -> str:
        """確かめた短い言い方の欄（SHORT_FIELDS）。研究は finding:ID、研究の調べ方は
        finding_how:ID、先人は senjin:ID の行。"""
        sid = f"{SHORT_LINE_KINDS.get(kind, 'finding')}:{key}"
        line = self.short.get(sid)
        if line is None:
            raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：{NO_SHORT}")
        value = getattr(line, SHORT_FIELDS[kind])
        if not value:
            raise UnresolvedPlaceholder(f"{{{{{kind}:{key}}}}}：短い言い方のこの欄が空")
        return value

    def _stat_part(self, kind: str, key: str) -> str:
        """統計の記号の部分（名前・数・年・動き・出典）。数・年・動きはコードが DB の値から書く。"""
        from koten.stats.keys import KeyFormatError, parse_key

        here = f"{{{{{kind}:{key}}}}}"
        if kind == "stat_name":
            try:
                k = parse_key(key)
            except KeyFormatError as e:
                raise UnresolvedPlaceholder(f"{here}：{e}") from e
            line = self.short.get(f"{'stat' if k.kind == 'stat' else 'series'}:{k.ident}")
            if line is None or not line.say_ja:
                raise UnresolvedPlaceholder(f"{here}：{NO_SHORT}")
            return line.say_ja
        s = self.stats.get(key)
        if s is None:
            raise UnresolvedPlaceholder(f"{here}：この回の統計にない")
        compare = s.get("kind") == "compare"
        if kind == "stat_move":
            if not compare:
                raise UnresolvedPlaceholder(f"{here}：比べる記号（系列@年1~年2）でない")
            move = str(s["move"])
            return UNCHANGED_AFTER_NI if move == UNCHANGED else move
        if kind == "stat_src":
            survey, publisher = s.get("survey") or "", s.get("publisher") or ""
            if not survey:
                raise UnresolvedPlaceholder(f"{here}：調査名が無い")
            return f"{survey}（{publisher}）" if publisher else cite(survey, s.get("url") or "")
        if compare:
            what = "数" if kind == "stat_value" else "年"
            raise UnresolvedPlaceholder(
                f"{here}：比べる記号の{what}は、年の記号（系列@年）で入れる"
            )
        if kind == "stat_year":
            if s.get("kind") == "point":
                return str(s["period_label"])
            if not s.get("year"):
                raise UnresolvedPlaceholder(f"{here}：年が無い行")
            return f"{s['year']}年"
        unit = s.get("unit") or ""  # stat_value：指数の単位は値に付けない（format_stat と同じ）
        return f"{s['value']}{'' if index_base(unit) is not None else unit}"

    def resolve(self, text: str) -> str:
        """画面と説明欄に出す文。"""
        return self._sub(text, speech=False)

    def speak(self, text: str) -> str:
        """読み上げる文（VOICEVOX に渡す）。

        {{def:}}・{{interp:}} は語釈・解釈の読み（reading）、{{quote_ja:}} は古い日本語訳の読み
        （Reading.speech）、{{saying:}} は名言の読み（reading_ja）を差し込む。人が確かめたかなで、
        VOICEVOX が文語・カタカナを読み違えないようにする（docs/ref_sources.md）。読みが無ければ
        画面と同じ本文。ほかは resolve と同じ。
        """
        return self._sub(text, speech=True)

    def _sub(self, text: str, *, speech: bool) -> str:
        out = PLACEHOLDER.sub(lambda m: self._value(m.group(1), m.group(2), speech=speech), text)
        stray = ANY_BRACES.search(out)
        if stray:
            raise UnresolvedPlaceholder(f"{stray.group(0)}：使えない記号")
        return out

    def problems(self, text: str) -> list[str]:
        """解決できないプレースホルダの一覧（空なら全部解決できる）。"""
        found = []
        for m in PLACEHOLDER.finditer(text):
            try:
                self.value(m.group(1), m.group(2))
            except UnresolvedPlaceholder as e:
                found.append(str(e))
        rest = PLACEHOLDER.sub("", text)
        found += [f"{m.group(0)}：使えない記号" for m in ANY_BRACES.finditer(rest)]
        rest = ANY_BRACES.sub("", rest)
        if "{{" in rest or "}}" in rest:
            found.append("閉じていない記号（{{ か }} だけが残っている）")
        return found
