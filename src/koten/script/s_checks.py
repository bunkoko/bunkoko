"""形式 S の台本のプログラムの検査（段3 の台本。問題があれば Task 8 の流れが書き直させる）。

AI が書くのは、語りのつなぎの文・例え話・章の見出しだけ。数・研究・問い・答え・提案・昔の人の
行いは記号（{{種類:鍵}}）でプログラムが入れる。ここでは、AI の文（記号の外。s_marks.sentences の
Sentence.ai）がそれを持ち込んでいないか、要る記号がそろい、決まった順と場所にあるかを見る。

- s_chapter_issues：1 章の問題（見出し・語りの段落・物語の一節の段落）。前の章を渡すと、前の章と
  同じ言い方で文を終えていないか（繰り返し）も見る。「答えは、」のすぐあとに答えの記号を置いて
  文を終えていないか（答えの文）は、どの章でも見る
- 考えの言い方の繰り返し：「〜と私は思う」などの同じ形の文末は、回で OPINION_MAX 回まで。同じ章と、
  すぐ前の章では使わない。「〜かもしれない」にも上限がある
- 道しるべ：はじめの章で答えの数を言い、対処法の章で「一つ目の答え」のように番号を言う（答えが
  2 つ以上の回。数と番号が企画と合うかを見る。2026-12-28 オーナーが「はい」と言った見本の話し方）
- s_script_issues：回をまたぐ決まり（「試してみてほしい」の呼びかけは、回で一度だけ、おわりの章で）
- 例え話の人物：企画の persona（台帳から回ごとに選んだ人）の呼び名を、人物を初めて出す章（いまの
  数字の章。入り方が「人の一場面から」の回は、はじめの章で出し、いまの数字の章でその人に戻る）で
  出し、ほかの呼び名（ローマ字一文字＋さん・台帳のほかの人）と年代を書かない（2026-12-20 オーナー）
- 指すものがあいまいな言い方（「元の資料」「ある調査」など。koten.vague）を、語りと見出しに
  書かない（2026-12-20 オーナー）

問題は 1 つにつき直し方の分かる 1 行で、頭は CHECK と決まりの名前（「検査：数字：…」）。決まりは
docs/superpowers/plans/2026-12-09-stage3-script-v6.md の Task 4 の 1〜15 と、見出し（Ruling R2）。
段落は台本の段落（segments の 1 つ）。見出しの段落（kind transition）は見出しの決まりだけで見る。
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from itertools import chain, pairwise
from typing import TYPE_CHECKING, Any

from koten.media.model import split_sentences
from koten.number_words import NUMBER_CLAIM
from koten.plan.layout import normalize_layout
from koten.plan.planner import COPING_ROLES
from koten.plan.targets import EFFECT_WORDS, POLITE_END
from koten.script.gates import (
    FINDING_ATTR,
    HEADLINE_EVIDENCE,
    HEARSAY,
    NEVER_EVIDENCE,
    NEVER_RESEARCH,
    PERSONAL_TREND,
    QUANT_CLAIM,
    RESEARCH_CLAIM,
    SURVEY_CLAIM,
    TOLD_BY,
    TRENDS,
    _names,
    _passage_text,
    fact_leaks,
    resolver_for,
)
from koten.script.placeholders import (
    FINDING_KINDS,
    PLACEHOLDER,
    PROPOSAL_KINDS,
    STAT_KINDS,
    STORY_KINDS,
    THESIS_KINDS,
    Resolver,
    UnresolvedPlaceholder,
    marks,
)
from koten.script.s_listener import is_listener
from koten.script.s_marks import (
    BRACKETS,
    COUNT_WORDS,
    SAYING_TOLD,
    Sentence,
    allowed_marks,
    answer_chapter_ids,
    balanced,
    endpoints,
    mark,
    needs,
    proposal_kind,
    saying_of,
    sentences,
)
from koten.shortlines import CHANGE_WORDS
from koten.textnorm import normalize_for_match
from koten.vague import pointing_phrases, vague_phrases

if TYPE_CHECKING:
    from koten.script.data import EpisodeData

CHECK = "検査："  # 問題の頭
# 昔の人の時代は {{senjin_who}}・{{senjin}} だけが言う（Mac の報告 2026-12-15）
OLD_TIME_WORDS = ("遠い昔", "ずいぶん昔", "大昔", "昔に生き", "当時", "何百年", "世紀")
# 当時の直後が「間」なら 相当時間・担当時間・割当時間 で、時代ではない
OLD_TIME = re.compile("|".join(w + "(?!間)" if w == "当時" else w for w in OLD_TIME_WORDS))
# 先人のしたこと {{senjin:ID}} は「名前は、〜」で始まる一文。前に記号か「〜は、」を置くと
# 主語が二重。ただし、前の「、」で区切った最後の言葉が下のつなぎの言葉なら通す（「だが、」など）
SENJIN_LEAD = re.compile(r"(?:\{\{|[はがも]、?\s*$)")
SENJIN_LEAD_INS = frozenset(
    {
        "だが",
        "ところが",
        "けれども",
        "もっとも",
        "まずは",
        "昔も",
        "それでも",
        "でも",
        "では",
        "それでは",
        "ここでは",
    }
)
# 人のしたことの言い直し（「〜た、と言える」「〜たとも言える」「〜た、と言えよう・言えそうだ」
# 「〜た、と言ってよい・いい」）。今の話の「同じことが言える」は当たらない
INFERENCE = re.compile(
    r"(?:た|ていた|でいた)、?と(?:も)?(?:言|い)(?:え(?:る|よう|そう)|って(?:も)?(?:いい|よい))"
)
PARABLE_INTRO = re.compile(r"例え話|たとえ話|実在しない|がいるとしよう")  # 例え話の人物の断り
# 例え話の人物を初めて出す章の、問題の文での呼び方（s_writer の書き方と同じ言い方）
INTRO_CHAPTERS = {"opening": "はじめの章", "stats_now": "いまの数字の章"}
LATIN_SAN = re.compile(r"[A-Za-zＡ-Ｚａ-ｚ]さん")  # 「Bさん」のような、ほかの呼び名
# 本当にいそうな名前（2026-12-28 オーナー「森さんなど、本当にいそうな名前にしないでほしい」）。
# よくある名字だけを見る（「お母さん」「店員さん」などを止めないよう、漢字＋さん の形では見ない）
SURNAMES = (
    "佐藤|鈴木|高橋|田中|伊藤|渡辺|山本|中村|小林|加藤|吉田|山田|佐々木|山口|松本|井上|木村|"
    "林|斎藤|斉藤|清水|山崎|森|池田|橋本|阿部|石川|山下|中島|石井|小川|前田|岡田|長谷川|"
    "藤田|後藤|近藤|村上|遠藤|青木|坂本|福田|太田|西村|藤井|岡本|金子|藤原|三浦|中野|中川|"
    "原田|松田|竹内|小野|田村|中山|和田|石田|上田|内田|柴田|酒井|宮崎|横山|高木|安藤|宮本|"
    "大野|小島|工藤|谷口|今井|高田|丸山|増田|杉山|村田|大塚|新井|小山|平野|藤本|河野|上野|"
    "野口|武田|松井|千葉|菅原|岩崎|久保|木下|佐野|野村|松尾|市川|菊地|杉本|古川|大西|島田|"
    "水野|桜井|川村|吉川"
)
SURNAME_SAN = re.compile(rf"(?:{SURNAMES})さん")
CALL_TO_TRY = re.compile(r"試して(?:みて)?ほしい")  # おわりの章で一度だけの呼びかけ

DIGIT = re.compile(r"[0-9０-９]")
# 漢数字で言う量（「週に六十時間」「三十年前」「一日に百通」「昔の倍は」）。数は記号で入るので、
# AI の文には書かない。小さな数（「一時間」「一年前」「人一倍」「二回」「二、三通」）・「三通り」・
# 大げさに言うだけの「何十回も」は止めない
_KANJI = "〇一二三四五六七八九十百千万億"
KANJI_AMOUNT = re.compile(
    rf"(?<![何幾{_KANJI}])(?:(?:[{_KANJI}]{{2,}}|[二三四五六七八九十百千万億])(?:時間|年前|倍)"
    rf"|(?:[{_KANJI}]{{2,}}|[四五六七八九十百千万億])(?:回|件|通(?!り)))"
    r"|の倍(?=[はもの、]|以上|近く|ほど|くらい|ぐらい)"
)
RESEARCH_WORD = re.compile(r"研究|実験|論文")  # 研究の記号の文でだけ言える言葉
# 統計か研究の記号の文でだけ言える言葉。gates の SURVEY_CLAIM はです・ます（「ことが分かりました」）
# なので、である調の「ことが分かった」と、「アンケート」「調べたところ」を足す（Ruling R11）
# 量の言い方を言える、数の入る記号（名前・年・動き・出典の記号だけでは量を言えない。M10）
VALUE_KINDS = ("stat", "stat_value")
SURVEY_MSG = "調査の言い方は、統計の記号（{{stat_value:鍵}}など）と同じ文でだけ使う"
QUANT_MSG = "量の言い方は、数の記号（{{stat_value:鍵}}）と同じ文でだけ使う"
SURVEY_WORD = re.compile(
    r"調査|アンケート|調べ(?:たところ|た結果)"
    r"|ことが[、,]?(?:(?:分か|わか)った|明らかになった|判明した|示された|確かめられた"
    r"|確認された|報告された)"
)
# 言い伝えの言い方の、である調（gates の HEARSAY はです・ますだけ）。いつも止める（Ruling R11）
PLAIN_HEARSAY = re.compile(
    r"(?:と|そう)も?(?:言|い)われて(?:いる|きた|おり)"
    r"|と(?:考えられ|指摘され|報告され|され|見られ|して知られ)て(?:いる|きた|おり)"
)
# 「〜そうだ」。プロンプトは伝え聞きでも様子でも書かせない（様子は「〜ように見える」）。ここで
# 止めるのは、伝え聞きになりうる形（「するそうだ」「休みだそうだ」「多いそうだ」、過去形の「言った・
# 読んだ・書いた・話した・疲れた・寝たそうだ」）と、それと字の上で見分けられない様子の形（「言い
# そうだ」「笑いそうだ」「言いたそうだ」「話したそうだ」。どれもプロンプトが書かせない）。言った人が
# いても止める。字の上で様子の形とだけ分かる「降りそうだ」「多そうだ」「帰りたそうだ」「会社に
# いそうだ」と、会話の「そうだ、」は止めない（プロンプトと判定役に任せる）
SOUDA = re.compile(
    r"(?:[るだ]|(?<=[っんいしえけげせぜてでねへべぺめれきぎじちぢにひびぴみ一-龥])た"
    r"|(?<![にがもはでて])い)そうだ"
)
SOUDA_MSG = "「〜そうだ」は書かない（伝え聞きも様子も。様子は「〜ように見える」と書く）"
# 続いていることを言う言葉（統計の段落で止める）。「なおさら」「直す」は除く
STILL = re.compile(r"今も|相変わらず|変わらず|依然|なお(?![さしすせそ])")
SLEEP_WORDS = ("眠り", "睡眠", "寝つき", "体調", "健康")
NARRATOR = re.compile(r"私は|私には|私の考えでは|私の見方では|これは私の考え")
NAMED_BACKREF = re.compile(r"(?:部分|章)で(?:話|言|見|触れ|述べ)|前の章|さっきの部分")
HOWTO = re.compile(r"比べて(?:みて)?ほしい")  # 「比べてほしい」「見比べてほしい」
# 研究の短い一文のすぐあとの続き（「、」「と」「という」）。新しい文の頭の「ところが」などは除く
SAY_CONTINUES = re.compile(
    r"[\s」』）)]*(?:[、，,]|と(?!ころ|はいえ|いっても|にかく|もかく|もすれば|ても|りあえず|くに"
    r"|きどき|きに|うとう|たんに|りわけ))"
)
COPY_RUN = 12  # この字数だけ続けて記号の文と同じなら、書き写しとみなす
COPY_PUNCT = re.compile(r"[、。，．,.！？!?・…―—「」『』（）()〔〕\s]")
COPY_KINDS = {  # 書き写しを見る記号の文
    "question": "問い",
    "question2": "問い",
    "answer": "答え",
    "proposal": "提案",
    "proposal_say": "提案",
    "finding_say": "研究の短い一文",
    "senjin": "昔の人の行い",
    "senjin_who": "昔の人の「どんな人か」",
    "saying": "名言",
    "saying_about": "誰の言葉か",
    "synopsis": "あらすじ",
    "scene": "人物の状況",
}
COPY_KEEP = ("提案", "答え")  # 記号を置けない章でも、中身を自分の言葉で言うもの（外させない）
STORY_BANNED = frozenset((*FINDING_KINDS, *STAT_KINDS, *THESIS_KINDS))  # 物語の章に置かない
# 物語の原文のすぐあとで、原文の終わりを知らせる言い方（「ここまでが、小説の文である。」など）
QUOTE_END = re.compile(r"ここまで|ここで(?:終わ|切れ|途切れ)|^と、")
NO_PROPOSAL = {"recap": "答えをまとめる章", "ending": "おわりの章"}
QUOTE_MAX = 40
END_TRIM = "。．. ？?！!」』）) 　"
REPEAT_TAIL = 10  # 記号のあとの AI の言葉が、これだけ続けて前の章と同じ文末なら繰り返しとみなす
ANSWER_ONLY = re.compile(r"答えは[、，,]?\s*\{\{answer:[^{}]+\}\}(?:だ|です)?[。．]?$")


def _q(text: str) -> str:
    """問題の文を、40 字ほどで切って括弧に入れる。"""
    t = text.strip()
    return f"（「{t[:QUOTE_MAX]}{'…' if len(t) > QUOTE_MAX else ''}」）"


def _planned(chapter: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    """台本の章に、企画の同じ章（target_id・finding_ids・basis など）を重ねたもの。"""
    cid = chapter.get("chapter_id")
    plan_ch = next((c for c in data.plan.get("chapters", []) if c.get("chapter_id") == cid), {})
    return {**plan_ch, **chapter}


def _outside_brackets(text: str) -> str:
    """「」『』の外の文字だけ（会話の中の言い方は文末として見ない）。閉じていなければそのまま。"""
    if not balanced(text):
        return text
    out, depth = [], 0
    for ch in text:
        if ch in BRACKETS:
            depth += 1
        elif ch in BRACKETS.values():
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _plain(text: str) -> str:
    return COPY_PUNCT.sub("", normalize_for_match(text))


BREATH_MAX = 35  # 記号の外で、区切りの無いまま続けてよい字数（声で一回聞いて取れる長さ）
BREATH_CUT = re.compile(r"[、。，．！？!?「」『』（）()…・\s]")  # 声の切れ目になる字


def _breath_issues(s: Sentence) -> list[str]:
    """区切りの無いまま長く続く所。差し込まれる文（台帳の確かめた文）の字は数えない。"""
    return [
        f"{CHECK}読点：区切りの無いまま{len(run)}字続く（「{run[:12]}…」）。声で一回聞いて分かる"
        f"ように、{BREATH_MAX}字までの所で「、」を入れるか、文を分ける{_q(s.raw)}"
        for run in BREATH_CUT.split(PLACEHOLDER.sub("。", s.raw))
        if len(run) > BREATH_MAX
    ]


def _tail(s: Sentence) -> str:
    """文の、最後の記号のあとの AI の言葉（句読点を除く）の末尾 REPEAT_TAIL 字。足りなければ空。"""
    plain = _plain(PLACEHOLDER.split(s.raw)[-1])
    return plain[-REPEAT_TAIL:] if len(plain) >= REPEAT_TAIL else ""


def _tails(chapter: dict[str, Any], resolver: Resolver) -> list[str]:
    """章の語りの文の、AI の言葉の文末（最後の記号のあと。句読点を除く末尾 REPEAT_TAIL 字）。
    見出し（transition）と物語の一節（quote）は見ない。記号で終わる文や、短い文末は出さない。"""
    out = []
    for seg in chapter.get("segments") or []:
        if seg.get("kind") in ("transition", "quote") or is_listener(seg):
            continue
        for s in sentences(seg.get("text") or "", resolver):
            if tail := _tail(s):
                out.append(tail)
    return out


def _repeat_issues(
    chapter: dict[str, Any], previous: Sequence[dict[str, Any]], resolver: Resolver
) -> list[str]:
    """この章の文が、前の章のどれかと同じ言い方で終わっていないか（同じ章の中は見ない）。"""
    if not previous:
        return []
    earlier = [(p.get("chapter_id"), t) for p in previous for t in _tails(p, resolver)]
    issues = []
    for seg in chapter.get("segments") or []:
        if seg.get("kind") in ("transition", "quote") or is_listener(seg):
            continue
        for s in sentences(seg.get("text") or "", resolver):
            ending = _tail(s)
            if not ending:
                continue
            cid = next((c for c, t in earlier if t == ending), None)
            if cid is not None:
                issues.append(
                    f"{CHECK}繰り返し：前の章（{cid}）と同じ言い方で文を終えている（…{ending}）。"
                    f"前の章の文と同じ言い方で終えず、文の終わりを変える{_q(s.raw)}"
                )
    return issues


OPINION_ENDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("と私は思う", re.compile(r"(?<!ふ)と(?:私は)?思う$")),
    ("と私は考えている", re.compile(r"と(?:私は)?考え(?:る|ている)$")),
    ("のではないだろうか", re.compile(r"の?ではないだろうか$")),
    ("のではないか", re.compile(r"の?ではないか$")),
)
OPINION_MAX = 2  # 考えを言う同じ形の文末は、回でこの回数まで
MAYBE_END = re.compile(r"かも(?:しれ|知れ)ない$")  # 「〜かもしれない」で終わる文
MAYBE_CHAPTER, MAYBE_EPISODE = 2, 5  # 章で・回で使ってよい数
# 道しるべ（答えの数と番号）
ANSWER_COUNT = re.compile(r"([一二三四五])つ(?!目)")
ANSWER_NUMBER = re.compile(r"([一二三四五])つ目の(?:私の)?答え")
LAST_ANSWER = "最後の答え"
# 答えが一つの回で言わない、答えの番号と、二つ以上の数
NOT_ONE = re.compile(
    r"[一二三四五]つ目の(?:私の)?答え|最後の答え|答え[はがを]?[、，]?[二三四五]つ(?!目)"
    r"|[二三四五]つの(?:私の)?答え"
)
NOW_VALUES_MAX = 2  # 今の数字の章で、語りが数を読む統計の数（ほかは画面と説明欄に出る）


def _opinion_form(s: Sentence) -> str | None:
    """文の、語り手の考えを言う文末の形の名前（最後の記号のあとの AI の言葉。「」『』の外）。"""
    plain = _plain(_outside_brackets(PLACEHOLDER.split(s.raw)[-1])).rstrip(END_TRIM)
    return next((name for name, pat in OPINION_ENDS if pat.search(plain)), None)


def _narration_sentences(chapter: dict[str, Any], resolver: Resolver) -> list[Sentence]:
    """章の語りの文（見出し・物語の一節・猫の段は除く）。"""
    return [
        s
        for seg in chapter.get("segments") or []
        if seg.get("kind") not in ("transition", "quote") and not is_listener(seg)
        for s in sentences(seg.get("text") or "", resolver)
    ]


def _opinion_repeat_issues(
    chapter: dict[str, Any], previous: Sequence[dict[str, Any]], resolver: Resolver
) -> list[str]:
    """語り手の考えを言う文末（〜と私は思う など）の同じ形を、この章の前の文・すぐ前の章で使って
    いないか、回で OPINION_MAX 回を超えないか。「〜かもしれない」は章と回の上限だけを見る。"""
    earlier = [
        [f for s in _narration_sentences(p, resolver) if (f := _opinion_form(s))] for p in previous
    ]
    counts = Counter(f for forms in earlier for f in forms)
    last_id = previous[-1].get("chapter_id") if previous else ""
    last_forms = set(earlier[-1]) if earlier else set()
    here: set[str] = set()
    issues = []
    for s in _narration_sentences(chapter, resolver):
        form = _opinion_form(s)
        if not form:
            continue
        if form in here:
            where = "この章の前の文でも使った"
        elif form in last_forms:
            where = f"前の章（{last_id}）でも使った"
        elif counts[form] >= OPINION_MAX:
            where = f"前の章までに {counts[form]} 回使った"
        else:
            where = ""
        here.add(form)
        if not where:
            continue
        issues.append(
            f"{CHECK}考えの言い方の繰り返し：「〜{form}」は{where}。"
            f"語り手の考えを言う同じ形の文末は、回で {OPINION_MAX} 回までで、同じ章と続く章では"
            "使わない（「私は」の有る無し、"
            "「考える」と「考えている」は同じ形として数える。例え話の人物が思うことなら"
            "「〜つもりだ」「〜と決めた」のように書く）。「〜と私は思う」「〜と私は考えている」"
            "「〜のではないだろうか」「〜のではないか」「〜のは、どうだろうか」「私なら、〜」のうち、"
            f"まだ使っていない言い方にするか、考えの言い方をやめてふつうの文で終える{_q(s.raw)}"
        )
    return issues + _maybe_issues(chapter, previous, resolver)


def _maybe_count(chapter: dict[str, Any], resolver: Resolver) -> int:
    return sum(
        bool(MAYBE_END.search(_outside_brackets(s.ai).rstrip(END_TRIM)))
        for s in _narration_sentences(chapter, resolver)
    )


def _maybe_issues(
    chapter: dict[str, Any], previous: Sequence[dict[str, Any]], resolver: Resolver
) -> list[str]:
    """「〜かもしれない」で終わる文の数（章で MAYBE_CHAPTER・回で MAYBE_EPISODE まで）。"""
    n = _maybe_count(chapter, resolver)
    total = n + sum(_maybe_count(p, resolver) for p in previous)
    if not n or (n <= MAYBE_CHAPTER and total <= MAYBE_EPISODE):
        return []
    return [
        f"{CHECK}考えの言い方の繰り返し：「〜かもしれない」で終わる文が多い（この章で {n} 回・回で"
        f" {total} 回。章で {MAYBE_CHAPTER} 回・回で {MAYBE_EPISODE} 回まで）。言い切れることは"
        "言い切り、ほかの言い方に変える"
    ]


def _signpost_issues(ch: dict[str, Any], data: EpisodeData, ai_texts: Sequence[str]) -> list[str]:
    """道しるべ：答えが 2 つ以上の回は、はじめの章で答えの数を言い、対処法の章で何番目の答えかを
    言う。数と番号は企画の対処法の章の数と順に合わせる（答えをまとめる章で言う数も）。答えが 1 つ
    の回は、番号も数も言わない。ai_texts は章の AI の文（1 文ずつ）。"""
    role, order = ch.get("role"), answer_chapter_ids(data)
    n = len(order)
    if n == 1 and role in ("opening", "recap", *COPING_ROLES):
        if t := next((t for t in ai_texts if NOT_ONE.search(t)), None):
            return [
                f"{CHECK}道しるべ：この回の答えは一つなので、何番目かも、二つ以上の数も言わない"
                f"（「私の答えはこうだ。」のように言う）{_q(t)}"
            ]
    if n < 2 or n >= len(COUNT_WORDS):
        return []
    if role in ("opening", "recap"):
        right = COUNT_WORDS[n]
        counted = [(t, ANSWER_COUNT.findall(t)) for t in ai_texts if "答え" in t]
        for t, found in counted:
            # 「一つ」は、答えが 2 つ以上の回では答えの数でない（「どれか一つ」「一つの物語」）
            if right not in found and (bad := next((w for w in found if w != "一"), None)):
                return [
                    f"{CHECK}道しるべ：答えの数が合わない（「{bad}つ」。この回の答えは{right}つ）"
                    f"{_q(t)}"
                ]
        if role == "opening" and not any(right in found for _, found in counted):
            return [
                f"{CHECK}道しるべ：はじめの章の終わりで、答えの数を言う（「まず数字を見て、それから"
                "私の答えを"
                f"{COUNT_WORDS[n]}つ、順番に話していく。」のように。この回の答えは"
                f"{COUNT_WORDS[n]}つ）"
            ]
        return []
    if role not in COPING_ROLES or ch.get("chapter_id") not in order:
        return []
    k = order.index(ch["chapter_id"]) + 1
    said = [COUNT_WORDS.index(m) for t in ai_texts for m in ANSWER_NUMBER.findall(t)]
    if k == n and any(LAST_ANSWER in t for t in ai_texts):
        said.append(k)
    last = f"か「{LAST_ANSWER}」" if k == n else ""
    if any(x > k for x in said) or (k != n and any(LAST_ANSWER in t for t in ai_texts)):
        return [
            f"{CHECK}道しるべ：答えの番号が合わない（この章は{COUNT_WORDS[k]}つ目の答え。"
            f"「{COUNT_WORDS[k]}つ目の答え」{last}と言う）"
        ]
    if k not in said:
        return [
            f"{CHECK}道しるべ：この章の答えが何番目かを言う（「{COUNT_WORDS[k]}つ目の答え」{last}"
            "という言葉を、答えの記号の前に入れる）"
        ]
    return []


def _answer_sentence_issues(s: Sentence) -> list[str]:
    """「答えは、」のすぐあとに答えの記号を置いて文を終えると、主語と文末がかみ合わない。"""
    if not ANSWER_ONLY.search(s.raw.strip()):
        return []
    return [
        f"{CHECK}答えの文：「答えは、」のすぐあとに答えの記号を置いて文を終えると、主語と文末が"
        "かみ合わない。「私の答えはこうだ。{{answer:鍵}}。」や「私の答えは、三つある。まず、"
        f"{{{{answer:鍵}}}}。」のように文を切る{_q(s.raw)}"
    ]


def _copy_sources(data: EpisodeData, resolver: Resolver) -> list[tuple[str, str, str]]:
    """回のどの章でも書き写させない文（記号, 何の文か, 句読点を除いた文）。回のすべての的の
    問い・答え・提案、企画の研究の短い一文、先人の行いと「どんな人か」（Ruling R10）、物語の章の
    あらすじ・人物の状況（段3-4）。"""
    finding_ids = (i for c in data.plan.get("chapters", []) for i in c.get("finding_ids") or [])
    pairs = [(k, t) for t in data.targets for k in THESIS_KINDS]
    pairs += [("finding_say", f) for f in dict.fromkeys(finding_ids)]
    pairs += [(k, sid) for sid in data.senjin for k in ("senjin", "senjin_who")]
    pairs += [(k, sid) for sid in data.sayings for k in SAYING_TOLD]
    pairs += [(row.part, rid) for rid, row in data.story.items()]
    out = []
    for kind, key in pairs:
        name = mark(kind, key)
        try:
            text = _plain(resolver.resolve(name))
        except UnresolvedPlaceholder:
            continue  # 差し込めない記号は 1 記号で止まる
        if len(text) >= COPY_RUN:
            out.append((name, COPY_KINDS[kind], text))
    return out


def _copied(raw: str, sources: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """記号の外の AI の文に、記号の文の 12 字続きが出ていれば、その記号と何の文か。"""
    pieces = [_plain(p) for p in PLACEHOLDER.sub("\x00", raw).split("\x00")]
    return [
        (name, what)
        for name, what, src in sources
        if any(p[i : i + COPY_RUN] in src for p in pieces for i in range(len(p) - COPY_RUN + 1))
    ]


def headline_issues(text: str, what: str, names: Sequence[str] = ()) -> list[str]:
    """AI が書く見出しの言い方（章の見出し・動画のタイトル・コメントへの問いかけ。what はその名前）
    の決まり：記号・数字・研究と調査と数と移り変わりの言葉・効き目・指すものがあいまいな言い方
    と前後を指す言い方（koten.vague。画面の文字になる）・記号で入れる名前（names。見出しには
    記号を置けない）を入れない。問題の文の頭に CHECK は付けない。"""
    bare = PLACEHOLDER.sub("", text)
    out = []
    if "{{" in text or "}}" in text:
        out.append(f"{what}に記号を使わない{_q(text)}")
    if DIGIT.search(bare):
        out.append(f"{what}に数字を書かない{_q(text)}")
    hits = (p.search(bare) for p in (HEADLINE_EVIDENCE, RESEARCH_CLAIM, SURVEY_CLAIM, NUMBER_CLAIM))
    if m := next((h for h in hits if h), None):
        out.append(f"{what}に研究・調査・数・移り変わりの言葉「{m.group(0)}」を入れない{_q(text)}")
    if w := next((w for w in EFFECT_WORDS if w in bare), None):
        out.append(f"{what}で効き目を約束しない（「{w}」）{_q(text)}")
    if found := vague_phrases(bare):
        out.append(
            f"{what}に、指すものがあいまいな言い方（{'・'.join(found)}）を入れない（何を指すかを"
            f"名前で書く）{_q(text)}"
        )
    # 見出し・タイトル・問いかけは、それだけで読まれる（画面に一枚で出る・検索の一覧に出る）。
    # 前後を指す言い方は使わない（2026-12-20 オーナー「画面上でもその画面さえ見れば大体言って
    # いることが分かるようにしてほしい。文脈などはあまり信用しないでください」）
    if found := pointing_phrases(bare):
        out.append(
            f"{what}に、前後を指す言い方（{'・'.join(found)}）を入れない（{what}だけを読んでも"
            f"何の話か分かるように、指すものを言葉で書く）{_q(text)}"
        )
    out += [
        f"{what}に作品名・書いた人・昔の人の名前「{n}」を入れない{_q(text)}"
        for n in names
        if n in bare
    ]
    return out


def _title_issues(chapter: dict[str, Any], names: list[str]) -> list[str]:
    """見出し（章の title と見出しの段落）の決まり（headline_issues）。"""
    titles = [chapter.get("title") or ""] + [
        s.get("text") or "" for s in chapter.get("segments") or [] if s.get("kind") == "transition"
    ]
    return [
        f"{CHECK}見出し：{x}"
        for title in dict.fromkeys(t for t in titles if t.strip())
        for x in headline_issues(title, "見出し", names)
    ]


QUOTED_RUN = 8  # この字数だけ続けて同じなら、引用した言葉を使ったとみなす（repeats_quote）


def quoted_names(data: EpisodeData) -> set[str]:
    """引用した最近の人の名前（全部の名前と、姓だけ）。見出しと動画のタイトルに出さない。"""
    names = {m.person_ja for m in data.sayings.values() if m.quoted}
    return names | {n.split("・")[-1] for n in names}


def repeats_quote(text: str, data: EpisodeData) -> bool:
    """引用した最近の人の言葉を、そのまま QUOTED_RUN 字続けて使っているか（読点と空白は除く）。
    動画のタイトルに、引用した言葉を出さない（言葉を、動画を見せるための看板にしない）。"""
    bare, *quotes = (
        re.sub(r"[、。\s]", "", x)
        for x in (text, *(m.text_ja for m in data.sayings.values() if m.quoted))
    )
    return any(
        words[i : i + QUOTED_RUN] in bare
        for words in quotes
        for i in range(max(len(words) - QUOTED_RUN, 0) + 1)
    )


def _typed_names(data: EpisodeData) -> list[str]:
    """記号で入れる名前（AI の文に直接書かない）：A〜D の G1 と同じ著者名・訳者名・『作品名』
    （gates._names。1 字の名前は普通の語と区別できないので除く）と、台本で読む先人と、名言を言った
    人の名前（同じく 2 字から）・名言の『作品名』。"""
    rows = [*data.senjin.values(), *data.sayings.values()]
    people = {r.person_ja for r in rows if len(r.person_ja or "") >= 2}
    books = {f"『{m.source_title}』" for m in data.sayings.values() if not m.quoted}
    return sorted(_names(data) | people | books | quoted_names(data))


def _name_issues(
    s: Sentence, data: EpisodeData, names: list[str], passage: str, facts: set[str]
) -> list[str]:
    """人名・作品名・年は記号で入れる（CLAUDE.md・SPEC R6）。AI の文（記号の外）に、記号で入れる
    名前（_typed_names）と、背景の年・書誌の人名・事実の項目（gates.fact_leaks。章の一節と前後の
    文脈にある語は除く）を直接書かない。facts は章に渡した事実（この文が指す事実を足して見る）。"""
    q, out = _q(s.raw), []
    for n in names:
        if n in s.ai:
            out.append(
                f"{CHECK}名前：「{n}」を直接書かない（作品名・書いた人・昔の人の名前は "
                f"{{{{title:…}}}}・{{{{author:…}}}}・{{{{senjin_name:…}}}} の記号で入れる。"
                f"章のはじめの言葉を言った人の名前は {{{{saying_about:…}}}} の文に入っている）{q}"
            )
    here = facts | {key.partition(".")[0].strip() for kind, key in s.marks if kind == "fact"}
    out += [f"{CHECK}{x}{q}" for x in fact_leaks(s.raw, data, passage, here)]
    return out


def _senjin_double_subject(lead: str) -> bool:
    """{{senjin:ID}} の前の文（lead）が主語を持つ。記号があれば主語あり。「、」で区切った最後の
    言葉がつなぎの言葉（SENJIN_LEAD_INS）なら主語なし。ほかは「は・が・も」で終わるかで見る。"""
    if "{{" in lead:
        return True
    last = re.split(r"[、，,]", lead.strip().rstrip("、，,").strip())[-1].strip()
    if last in SENJIN_LEAD_INS:
        return False
    return bool(SENJIN_LEAD.search(lead))


def _senjin_lead_issues(s: Sentence) -> list[str]:
    """{{senjin:ID}} の前に、名前の記号や「〜は、」を置かない（主語が二重になる）。"""
    for m in re.finditer(r"\{\{senjin:", s.raw):
        if _senjin_double_subject(s.raw[: m.start()]):
            return [
                f"{CHECK}昔の人の行い：{{{{senjin:…}}}} は「名前は、〜」で始まる一文なので、"
                f"文の頭に置く（前に名前の記号や「〜は、」を置くと主語が二重になる）{_q(s.raw)}"
            ]
    return []


def _inference_issues(s: Sentence) -> list[str]:
    """「〜た、と言える」で、人（昔の人・物語の人）のしたことを記号の外で言い直さない。"""
    if INFERENCE.search(s.ai):
        return [
            f"{CHECK}言い直し：人がしたことを「〜た、と言える」のように言い直さない（昔の人・物語の人"
            f"のしたことは記号の文だけで言い、そのあとは今の私たちの話にする）{_q(s.raw)}"
        ]
    return []


def _old_time_issues(s: Sentence, role: str) -> list[str]:
    """対処の章で、昔の人の時代の言葉を記号の外（s.ai）で書かない。"""
    if role not in COPING_ROLES:
        return []
    m = OLD_TIME.search(s.ai)
    if not m:
        return []
    return [
        f"{CHECK}昔の人の時代：時代の言葉（「{m.group(0)}」）を記号の外で書かない。どんな人かは "
        f"{{{{senjin_who:…}}}}、したことは {{{{senjin:…}}}} が言う。前置きは「ここで、"
        f"{{{{senjin_name:…}}}}の話をしよう。」のように名前の記号で出し、そのあとの一文は今の私たちか"
        f"例え話の人物のことだけを言う（例え話の人物の昔のことなら「入社したころ」のように書く）{_q(s.raw)}"
    ]


def intro_role(data: EpisodeData) -> str:
    """例え話の人物を初めて出す章の役：入り方が「人の一場面から」の回は opening、ほかは stats_now
    （layout の無い企画も）。"""
    scene = normalize_layout(data.plan.get("layout"))["opening"] == "scene"
    return "opening" if scene else "stats_now"


def _parable_issues(s: Sentence, role: str, intro: str = "stats_now") -> list[str]:
    """例え話の人物の断りは、人物を初めて出す章（intro。ふつうは stats_now）で一度だけ。"""
    m = PARABLE_INTRO.search(s.ai)
    if m and role != intro:
        where = INTRO_CHAPTERS.get(intro, intro)
        return [
            f"{CHECK}例え話：例え話の人物の断り（「{m.group(0)}」）は、人物を初めて出す章（{where}）"
            f"で一度だけ言う（この章では書かない）。この章で初めて出す人物がいるなら、その人を出さず、"
            f"{where}の人物と、そのまわりの名前の無い人（上司・同僚・家族）で描く{_q(s.raw)}"
        ]
    return []


def _vague_issues(s: Sentence) -> list[str]:
    """指すものがあいまいな言い方（koten.vague）を、AI の文（記号の外）に書かない。"""
    if found := vague_phrases(s.ai):
        return [
            f"{CHECK}{_q(s.raw)}に、指すものがあいまいな言い方（{'・'.join(found)}）がある。"
            "調査や研究は記号で名前を出し、ほかのものも何を指すかを名前で書く"
        ]
    return []


def _persona(data: EpisodeData) -> dict[str, Any] | None:
    """企画の例え話の人物（呼び名のある persona。無い企画は検査しない）。"""
    persona = data.plan.get("persona")
    return persona if isinstance(persona, dict) and persona.get("name") else None


def _persona_issues(s: Sentence, persona: dict[str, Any], others: Sequence[str]) -> list[str]:
    """例え話の人物：ほかの呼び名（ローマ字一文字＋さん・台帳のほかの人・よくある名字＋さん）と、
    この人の年代を AI の文（記号の外）に書かない。ほかの人の呼び名の一部がこの人の呼び名なら、
    この人の呼び名を除いた文で見る（「小林さん」の回の「林さん」のような重なりで止めない）。"""
    name, ai, q = persona["name"], s.ai, _q(s.raw)
    found = [m.group(0) for m in LATIN_SAN.finditer(ai) if m.group(0) != name]
    found += [o for o in others if o in (ai if name in o else ai.replace(name, "\0"))]
    found += [m.group(0) for m in SURNAME_SAN.finditer(ai.replace(name, "\0"))]
    out = [
        f"{CHECK}例え話の人物：ほかの呼び名（「{w}」）を使わない。この回の例え話の人物は"
        f"『{name}』（ほかの人は、上司・同僚・家族のような名前の無い人で描く）{q}"
        for w in dict.fromkeys(found)
    ]
    if (age := persona.get("age")) and age in ai:
        out.append(
            f"{CHECK}例え話の人物：年代（「{age}」）を語りで言わない（年代は暮らしの様子で分かる"
            f"ようにする）{q}"
        )
    return out


def _persona_intro_issues(
    persona: dict[str, Any], ai: Sequence[str], role: str = "stats_now", *, back: bool = False
) -> list[str]:
    """人物を初めて出す章（role。ふつうは stats_now）で、例え話の人物をこの回の呼び名で出す。
    back なら、はじめの章で出した人物に、この章（いまの数字の章）で呼び名で戻る。"""
    name = persona["name"]
    if any(name in a for a in ai):
        return []
    where = INTRO_CHAPTERS.get(role, role)
    if back:
        return [
            f"{CHECK}例え話の人物：{where}で、{name}の一日に戻っていない（数を読み終えたら、"
            f"はじめの章の{name}の場面に呼び名で戻る。紹介し直さない）"
        ]
    job = persona.get("job") or ""
    return [
        f"{CHECK}例え話の人物：{where}で、例え話の人物を『{name}』の呼び名で出す"
        f"（「たとえば、{name}という{job}がいるとしよう。」）"
    ]


def _mark_issues(text: str, role: str, allowed: dict[str, str], resolver: Resolver) -> list[str]:
    """1 記号・14 物語（置かない記号と一節の置き方）・15 提案の場所。"""
    out = []
    for m in PLACEHOLDER.finditer(text):
        kind, name = m.group(1), mark(m.group(1), m.group(2).strip())
        if role == "story" and kind in STORY_BANNED:
            out.append(
                f"{CHECK}物語：物語の章に研究・統計・問い・答え・提案の記号 {name} を置かない"
            )
        elif role != "story" and kind in STORY_KINDS:
            out.append(f"{CHECK}物語の材料：あらすじ・人物の状況の記号 {name} は物語の章でだけ使う")
        elif role in NO_PROPOSAL and kind in PROPOSAL_KINDS:
            out.append(
                f"{CHECK}提案の場所：{NO_PROPOSAL[role]}に提案の記号 {name} を置かない"
                "（提案は対処法の章で言う）"
            )
        elif name not in allowed:
            out.append(
                f"{CHECK}記号：この章で使えない記号 {name} を外す（使える記号の一覧にある記号だけを"
                "使う）"
            )
        else:
            out += [
                f"{CHECK}記号：解けない記号 {name} がある（{p}）" for p in resolver.problems(name)
            ]
    # 種類の無い記号（{{howto:…}}）と、閉じていない記号
    rest = PLACEHOLDER.sub("", text)
    out += [f"{CHECK}記号：使えない記号を外す（{p}）" for p in resolver.problems(rest)]
    quotes = [m.group(0) for m in PLACEHOLDER.finditer(text) if m.group(1) == "quote"]
    if role == "story" and quotes and (len(quotes) > 1 or text.strip() != quotes[0]):
        out.append(
            f"{CHECK}物語：物語の一節の記号 {quotes[0]} は、その記号だけの段落に 1 つだけ置く"
            + _q(text)
        )
    return out


def _sentence_issues(
    s: Sentence,
    role: str,
    *,
    stat_para: bool,
    proposal_para: bool,
    research_para: bool,
    sources: list[tuple[str, str, str]],
    allowed: dict[str, str],
) -> list[str]:
    """1 文の AI の文の問題（決まり 3〜9・11〜13）。"""
    ai, q, out = s.ai, _q(s.raw), []
    kinds = {k for k, _ in s.marks}
    say = {key for k, key in s.marks if k == "finding_say"}
    src = {key for k, key in s.marks if k == "finding_src"}
    pair = bool(say & src)
    has_stat = bool(kinds & set(STAT_KINDS))
    has_value = bool(kinds & set(VALUE_KINDS))
    # 3 研究：出典と短い一文は同じ鍵で同じ文に。研究の言葉はその文でだけ
    for key in sorted(say - src):
        if mark("finding_how", key) in allowed:
            continue  # 三つの短い文で話す研究（_three_issues が見る）
        out.append(
            f"{CHECK}研究：研究の短い一文 {{{{finding_say:{key}}}}} と同じ文に、出典 "
            f"{{{{finding_src:{key}}}}} を置く（「{{{{finding_src:{key}}}}}の研究によると、"
            f"{{{{finding_say:{key}}}}}」の形）{q}"
        )
    for key in sorted(src - say):
        out.append(
            f"{CHECK}研究：出典 {{{{finding_src:{key}}}}} は、研究の短い一文 "
            f"{{{{finding_say:{key}}}}} と同じ文でだけ言う{q}"
        )
    if not pair and (m := RESEARCH_WORD.search(ai) or RESEARCH_CLAIM.search(ai)):
        out.append(
            f"{CHECK}研究：研究・実験の話（「{m.group(0)}」）は、研究の記号の文でだけ言う（つなぎの"
            f"文で研究を出さない）{q}"
        )
    if m := NEVER_RESEARCH.search(ai):
        out.append(f"{CHECK}研究：「{m.group(0)}」は言わない（1 つの研究で言えることを越える）{q}")
    # 4 調査：調査の言い方は統計の記号のある文でだけ、量の言い方は数の記号（stat_value）のある文で
    # だけ（名前・年・動き・出典の記号だけの文では、量を言える数が無い）。時期・ほかの調査・言い伝え
    # は言わない
    body = PLACEHOLDER.sub("", FINDING_ATTR.sub("", s.raw)) if pair else ai
    checks = [] if has_stat else [(SURVEY_CLAIM, SURVEY_MSG)]
    checks += [] if has_value else [(QUANT_CLAIM, QUANT_MSG)]
    checks += [] if has_stat or pair else [(SURVEY_WORD, SURVEY_MSG)]
    for pattern, msg in checks:
        if m := pattern.search(body):
            out.append(f"{CHECK}調査：「{m.group(0)}」のような{msg}{q}")
            break
    if m := NEVER_EVIDENCE.search(ai):
        out.append(
            f"{CHECK}調査：「{m.group(0)}」は言わない（調べた時期は記号で入る。ほかの調査や国どうしの"
            f"順位は無い）{q}"
        )
    for m in chain(HEARSAY.finditer(ai), PLAIN_HEARSAY.finditer(ai)):
        if not TOLD_BY.search(ai[: m.start()]):
            out.append(
                f"{CHECK}調査：「{m.group(0)}」のような言い伝えの言い方をしない（誰が言ったかを"
                f"示せない）{q}"
            )
            break
    if SOUDA.search(ai):
        out.append(f"{CHECK}調査：{SOUDA_MSG}{q}")
    # 5 数字
    if DIGIT.search(ai):
        out.append(f"{CHECK}数字：AI の文に数字を書かない{q}")
    elif m := NUMBER_CLAIM.search(ai):
        out.append(
            f"{CHECK}数字：「{m.group(0)}」のような割合・人数の言い方を書かない（数は統計の記号で"
            f"入る）{q}"
        )
    elif m := KANJI_AMOUNT.search(ai):
        out.append(
            f"{CHECK}数字：「{m.group(0)}」のような、漢数字で言う量を書かない（数は統計の記号で入る）"
            f"{q}"
        )
    # 6 動き：移り変わりはいつも。統計の段落では動きの言葉と「今も」の類も
    for pattern in TRENDS.values():
        trend = (m for m in pattern.finditer(ai) if not PERSONAL_TREND.search(ai[: m.start()]))
        if m := next(trend, None):
            out.append(
                f"{CHECK}動き：「{m.group(0)}」のような移り変わりを言わない（動きは "
                f"{{{{stat_move:鍵}}}} だけで入る）{q}"
            )
    if stat_para:
        if w := next((w for w in CHANGE_WORDS if w in ai), None):
            out.append(
                f"{CHECK}動き：統計の記号のある段落に、動きの言葉「{w}」を書かない（動きは "
                f"{{{{stat_move:鍵}}}} で入る）{q}"
            )
        if m := STILL.search(ai):
            out.append(
                f"{CHECK}動き：統計の記号のある段落に「{m.group(0)}」を書かない（続いていることは"
                f"数で言えない。くらべるだけなら「それでも」）{q}"
            )
    # 7 効き目
    if w := next((w for w in EFFECT_WORDS if w in ai), None):
        out.append(f"{CHECK}効き目：効き目を約束しない（「{w}」）{q}")
    if proposal_para and (w := next((w for w in SLEEP_WORDS if w in ai), None)):
        out.append(
            f"{CHECK}効き目：提案の記号のある段落に「{w}」を書かない（眠りや体への効き目を"
            f"約束しない）{q}"
        )
    # 8 である調（会話の「」『』の中は見ない）
    if POLITE_END.search(_outside_brackets(ai).rstrip(END_TRIM)):
        out.append(f"{CHECK}である調：です・ますで終えず、である調で書く{q}")
    # 9 書き写し
    for name, what in _copied(s.raw, sources):
        if name in allowed:
            use = f"記号 {name} を使う"
        elif what in COPY_KEEP and role != "opening":  # はじめの章は、答えをまだ言わない
            use = (
                f"この章では記号 {name} を置けない。中身（提案なら、条件も）は落とさず、同じ言葉が"
                f"{COPY_RUN}字続かないように、間の言葉を変えるか、文を分ける"
            )
        else:
            use = f"この章では記号 {name} も置けないので外す"
        out.append(f"{CHECK}書き写し：{what}の文を書き写さない。{use}{q}")
    # 11 研究の所
    if research_para and (m := NARRATOR.search(ai)):
        out.append(
            f"{CHECK}研究の所：研究のある段落に「{m.group(0)}」を書かない（語り手の考えは、"
            f"研究の無い段落で言う）{q}"
        )
    # 12 名前で指さない
    if m := NAMED_BACKREF.search(ai):
        out.append(
            f"{CHECK}名前で指さない：前の章を名前で指さない（「{m.group(0)}」）。例え話の人物の"
            f"場面を思い出せる文で言う{q}"
        )
    # 13 確かめ方・呼びかけ
    if m := HOWTO.search(ai):
        out.append(f"{CHECK}確かめ方：確かめ方の文（「{m.group(0)}」）を語りに入れない{q}")
    if role != "ending" and CALL_TO_TRY.search(ai):
        out.append(
            f"{CHECK}呼びかけ：「試してみてほしい」の呼びかけは、おわりの章で一度だけ言う{q}"
        )
    return out


def _three_form(key: str) -> str:
    return f"{mark('finding_how', key)}{mark('finding_by', key)}ものだ。{mark('finding_say', key)}"


# 三つ目の文の前に置いてよい言葉（続く研究で同じ調子にならないように）
THREE_LEADS = ("それによると、", "結果はこうだ。")


def _three_issues(text: str, allowed: dict[str, str]) -> list[str]:
    """3 研究（三つの短い文）：誰に何をしたか・発表した人と年・分かったことの 3 つの記号を、この順で
    続けて置く（_three_form。三つ目の前に THREE_LEADS の言葉だけを置いてよい）。"""
    kinds = ("finding_how", "finding_by", "finding_say")
    ids = [
        key for kind, key in marks(text) if kind in kinds and mark("finding_how", key) in allowed
    ]
    out = []
    lead = f"(?:{'|'.join(THREE_LEADS)})?"
    for key in dict.fromkeys(ids):
        how, by, say = (rf"\{{\{{{kind}:\s*{re.escape(key)}\s*\}}\}}" for kind in kinds)
        rest, n = re.subn(rf"{how}\s*{by}\s*ものだ。\s*{lead}\s*{say}", "", text)
        if n == 1 and not any(k in kinds and i == key for k, i in marks(rest)):
            continue
        out.append(
            f"{CHECK}研究：この研究は、三つの短い文で続けて話す（「{_three_form(key)}」の形。三つ目の"
            f"文の前には「{'」か「'.join(THREE_LEADS)}」だけを置ける。三つの記号のあいだにほかの"
            f"言葉を入れず、同じ段落に一度だけ置く）{_q(text)}"
        )
    return out


def _say_issues(text: str) -> list[str]:
    """3 研究：短い一文のすぐあとは、段落の終わりか次の文（「、」「と」「という」で続けない）。
    「」『』で括らない（括弧の中では文が切れず、あとの研究の言葉まで研究の文になる）。"""
    out = []
    for m in PLACEHOLDER.finditer(text):
        if m.group(1) != "finding_say":
            continue
        if SAY_CONTINUES.match(text, m.end()):
            out.append(
                f"{CHECK}研究：{m.group(0)} のあとに「、」「と」「という」を続けない（短い一文で"
                f"文を終え、段落を変えるか次の文にする）{_q(text[m.start() :])}"
            )
        if _inside_brackets(text, m.start()):
            out.append(f"{CHECK}研究：{m.group(0)} を「」『』で括らない{_q(text[m.start() :])}")
    return out


# 短い文に分けた提案（{{proposal_say}}）は「。」で終わる文なので、文の続きの言葉を付けない
# （「ようやく」「ようは」「ことによると」で始まるのは、新しい文）
PROPOSAL_CONTINUES = re.compile(
    r"\s*(?:[。]|よう(?!や|は)|の[がはをも]|こと(?!によると)[がはをもに]|つもり)"
)


def _proposal_say_issues(text: str) -> list[str]:
    """短い文に分けた提案のあとに、「ようにしてみたい」「のがいい」のような文の続きを付けず、
    「」で括らない。"""
    out = []
    for m in PLACEHOLDER.finditer(text):
        if m.group(1) != "proposal_say":
            continue
        if SAY_CONTINUES.match(text, m.end()) or PROPOSAL_CONTINUES.match(text, m.end()):
            out.append(
                f"{CHECK}提案の文：{m.group(0)} は「。」で終わる、いくつかの短い文として入る。すぐ"
                "あとに「ようにしてみたい」「のがいい」のような続きを付けない（前の文で「私なら、"
                f"こうしてみたい。」のように受け、あとは新しい文にする）{_q(text[m.start() :])}"
            )
        if _inside_brackets(text, m.start()):
            out.append(f"{CHECK}提案の文：{m.group(0)} を「」『』で括らない{_q(text[m.start() :])}")
    return out


def _story_alone(name: str) -> str:
    return (
        f"{CHECK}あらすじ・状況：{name} は文の頭に置き、記号だけで 1 文にする"
        "（前後に言葉を足さない・「」に入れない）"
    )


def _story_sentence_issues(s: Sentence) -> list[str]:
    """あらすじ・人物の状況の記号は、記号だけで 1 文（AI の文が前に付く・「」に入れる・ほかの
    記号と同じ文にするのは問題）。"""
    names = [mark(k, key) for k, key in s.marks if k in STORY_KINDS]
    if names and (s.ai or len(s.marks) > 1):
        return [_story_alone(n) for n in names]
    return []


def _story_after_issues(text: str) -> list[str]:
    """あらすじ・人物の状況の記号のすぐあとを「、」「と」「という」で続けない（記号の文は「。」で
    終わり、続けた言葉は前の文に付かないので、文ごとの見方では見つからない）。"""
    return [
        _story_alone(mark(m.group(1), m.group(2).strip()))
        for m in PLACEHOLDER.finditer(text)
        if m.group(1) in STORY_KINDS and SAY_CONTINUES.match(text, m.end())
    ]


def _saying_issues(ch: dict[str, Any], body: list[dict[str, Any]], data: EpisodeData) -> list[str]:
    """名言の置き方：言葉は、章のはじめの段落に記号だけで一度。誰の言葉かの記号は、すぐ次の段落の頭に
    一度（「、」「と」で続けない）。最近の人の言葉（引用の行）は、同じ段落で、語り手の考えを言葉より
    長く話す（引用の決まり。docs/sayings.md）。記号が無いのは、要る記号の検査が見る。"""
    sid = saying_of(ch, data)
    if sid is None:
        return []
    texts = [(seg.get("text") or "").strip() for seg in body]

    def places(kind: str) -> list[int]:
        return [i for i, t in enumerate(texts) for m in marks(t) if m == (kind, sid)]

    out = []
    said, about = mark("saying", sid), mark("saying_about", sid)
    if (at := places("saying")) and (at != [0] or not PLACEHOLDER.fullmatch(texts[0])):
        out.append(
            f"{CHECK}名言：{said} は、章のはじめの段落に、記号だけで一度だけ置く（前後に言葉を"
            "足さない）"
        )
    if at := places("saying_about"):
        first = PLACEHOLDER.match(texts[at[0]])
        alone = first and marks(first.group(0)) == [("saying_about", sid)]
        if at != [1] or not alone or SAY_CONTINUES.match(texts[1], first.end()):
            out.append(
                f"{CHECK}名言：{about} は「。」で終わる一文なので、言葉のすぐ次の段落の頭に"
                "一度だけ置き、あとは新しい文にする"
            )
        own = len(PLACEHOLDER.sub("", texts[at[0]]).strip())
        row = data.sayings[sid]
        if row.quoted and own <= len(row.text_ja):
            out.append(
                f"{CHECK}名言：{about} と同じ段落で、引用した言葉（{len(row.text_ja)} 字）より"
                f"長く、自分の考えを話す（いま {own} 字）"
            )
    return out


def _story_order_issues(body: list[dict[str, Any]]) -> list[str]:
    """物語の章の順：最初のあらすじ → 最初の人物の状況 → 一節の段落。"""
    seq = [kind for seg in body for kind, _ in marks(seg.get("text") or "")]
    found = [seq.index(k) for k in ("synopsis", "scene", "quote") if k in seq]
    if found != sorted(found):
        return [f"{CHECK}物語の順：あらすじ → 人物の状況 → 一節 の順に置く"]
    return []


def _quote_end_issues(body: list[dict[str, Any]]) -> list[str]:
    """物語の原文のすぐあとの段落は、原文がここで終わったと知らせる文で始める（原文と語りは同じ声で
    続くので、知らせが無いと、語り手の言い直しまで作品の文に聞こえる）。"""
    for seg, after in pairwise(body):
        if any(kind == "quote" for kind, _ in marks(seg.get("text") or "")):
            first = (after.get("text") or "").strip().split("。")[0]
            if not QUOTE_END.search(first):
                return [
                    f"{CHECK}原文の終わり：原文のすぐあとの段落は、原文がここで終わったと知らせる短い"
                    f"一文で始める（例：「ここまでが、小説の文である。」）{_q(first)}"
                ]
    return []


def _inside_brackets(text: str, pos: int) -> bool:
    """text の pos が「」『』の中か（括弧が閉じていない段落は中と見ない）。"""
    if not balanced(text):
        return False
    before = text[:pos]
    return sum(before.count(c) for c in BRACKETS) > sum(before.count(c) for c in BRACKETS.values())


def _need_issues(ch: dict[str, Any], data: EpisodeData, body: list[dict[str, Any]]) -> list[str]:
    """2 要る記号。比べる記号の鍵は、その 2 つの年の 1 点の記号でも満たす。鍵が空ならどれでも。"""
    present = [m for seg in body for m in marks(seg.get("text") or "")]
    return [
        f"{CHECK}要る記号：{n.why}"
        for n in needs(ch, data)
        if not any(
            kind in n.kinds and (not n.key or key == n.key or key in endpoints(n.key))
            for kind, key in present
        )
    ]


def _now_value_issues(body: list[dict[str, Any]]) -> list[str]:
    """今の数字の章で、語りが数を読む統計は NOW_VALUES_MAX 個まで。"""
    keys = dict.fromkeys(
        key for seg in body for kind, key in marks(seg.get("text") or "") if kind == "stat_value"
    )
    if len(keys) <= NOW_VALUES_MAX:
        return []
    return [
        f"{CHECK}読む数：この章の語りで数を読む統計は {NOW_VALUES_MAX} 個まで（今は {len(keys)}"
        " 個）。ほかの数は、プログラムが画面と説明欄に出すので、語りでは読まない"
    ]


def _question_issues(
    ch: dict[str, Any], data: EpisodeData, seq: list[tuple[str, str]]
) -> list[str]:
    """対処法の章で問いの前半を読んだら、後半（何ができるのか）も読む（答えは後半の問いへの答え）。"""
    tid = ch.get("target_id") or ""
    second = (data.targets.get(tid) or {}).get("question_second")
    if ("question", tid) in seq and second and ("question2", tid) not in seq:
        return [
            f"{CHECK}問い：問いの前半（{{{{question:{tid}}}}}）を読むなら、すぐあとに続き"
            f"（{{{{question2:{tid}}}}}）も入れる（答えは後半の問いへの答え）。問いを読まずに、答え"
            "から入ってもよい"
        ]
    return []


def _order_issues(ch: dict[str, Any], body: list[dict[str, Any]], data: EpisodeData) -> list[str]:
    """10 順：問い → 答え → 提案。試した研究の短い一文は提案より前。"""
    tid = ch.get("target_id")
    if not tid:
        return []
    seq = [m for seg in body for m in marks(seg.get("text") or "")]

    def first(kind: str, key: str) -> int | None:
        return next((i for i, m in enumerate(seq) if m == (kind, key)), None)

    out = []
    say = proposal_kind(tid, data)
    q, a, p = first("question", tid), first("answer", tid), first(say, tid)
    found = [i for i in (q, a, p) if i is not None]
    if found != sorted(found):
        out.append(
            f"{CHECK}順：問い（{{{{question:{tid}}}}}）→ 答え（{{{{answer:{tid}}}}}）→ 提案"
            f"（{mark(say, tid)}）の順に置く"
        )
    tested = (ch.get("basis") or {}).get("tested")
    t = first("finding_say", tested) if tested else None
    if t is not None and p is not None and t > p:
        out.append(
            f"{CHECK}順：試した研究の短い一文 {{{{finding_say:{tested}}}}} は、提案 "
            f"{mark(say, tid)} より前に置く"
        )
    return out + _question_issues(ch, data, seq)


def _call_count(chapter: dict[str, Any]) -> int:
    return sum(
        len(CALL_TO_TRY.findall(PLACEHOLDER.sub("", s.get("text") or "")))
        for s in chapter.get("segments") or []
        if s.get("kind") != "transition" and not is_listener(s)
    )


LISTENER_PROPOSAL = re.compile(r"のがいい|といい(?![つなぁ])(?:よ|ね)?|べき|してみて|やってみて")
# 猫が言わない数の言葉。一人・ひとり・一つ・一緒・一番・一度・唯一は猫の気持ちの言葉なので止めない。
# 十分（足りている）も止めない
LISTENER_NUMBER_WORD = re.compile(
    r"(?!十分)[〇二三四五六七八九十百千万][〇一二三四五六七八九十百千万]*"
    r"(?:つ|人|個|回|日|年|割|倍|歳|時間|分|か月|ヶ月|ヵ月|週|本|枚|度|番|目|点|円|件|冊)"
    r"|ふたつ|みっつ|よっつ|(?<!い)いつつ|むっつ|ななつ|やっつ|ここのつ|とお(?![りいくるし])|ふたり"
    r"|半分|何割"
)
LISTENER_EVAL = re.compile(r"多い|少ない|すごい|効きそう|効く")
LISTENER_BACKREF = re.compile(r"さっき|先ほど|さきほど")
LISTENER_MAX_SENTENCES = 2


def listener_issues(seg: dict[str, Any], data: EpisodeData, names: list[str]) -> list[str]:
    """猫（聞き手）の 1 段の問題（空なら通る）。猫は数字・研究・提案・名前・評価を言わず、
    前を指さず、です・ます体にせず、1〜2 文で話す。記号は 1 つも入れない。"""
    text = (seg.get("text") or "").strip()
    q = _q(text)

    def stop(rule: str, why: str) -> str:
        return f"{CHECK}猫：{rule}を言わない（{why}）{q}"

    out: list[str] = []
    if PLACEHOLDER.search(text):
        return [stop("記号", "猫の文に {{…}} の記号を入れず、ふつうの言葉だけで書く")]
    plain = PLACEHOLDER.sub("", text)
    if DIGIT.search(plain) or NUMBER_CLAIM.search(plain) or QUANT_CLAIM.search(plain):
        out.append(stop("数", "猫は数字・年・量を言わない。数のない素朴な感想にする"))
    if m := LISTENER_NUMBER_WORD.search(plain):
        out.append(
            stop("数", f"「{m.group()}」のような数の言葉は猫は言わない。数のない言い方にする")
        )
    if LISTENER_EVAL.search(plain):
        out.append(stop("評価", "多い・少ない・すごい・効くなどの評価は言わず、気持ちだけにする"))
    if RESEARCH_WORD.search(plain) or RESEARCH_CLAIM.search(plain):
        out.append(stop("研究", "研究・実験・論文の話は語り手の役。猫は気持ちだけを言う"))
    if SURVEY_WORD.search(plain) or SURVEY_CLAIM.search(plain):
        out.append(stop("調査", "調査の話は語り手の役。猫は気持ちだけを言う"))
    if any(w in plain for w in EFFECT_WORDS) or LISTENER_PROPOSAL.search(plain):
        out.append(
            stop("効き目・提案", "猫は効き目を約束せず、提案もしない。気持ちを言うだけにする")
        )
    if HEARSAY.search(plain) or PLAIN_HEARSAY.search(plain):
        out.append(stop("言い伝え", "「〜と言われている」のような伝え聞きは使わない"))
    if vague := vague_phrases(plain):
        out.append(
            stop("あいまいな言い方", f"「{vague[0]}」は何を指すか名前で言う、または使わない")
        )
    if NARRATOR.search(plain) or any(pat.search(plain) for _, pat in OPINION_ENDS):
        out.append(stop("語り手の言い方", "「私は〜」「〜と思う」は語り手の役。猫は猫の言葉で話す"))
    if NAMED_BACKREF.search(plain) or LISTENER_BACKREF.search(plain):
        out.append(stop("前を指す言い方", "「さっき」「前の章」など前の話を指さない"))
    if pointing_phrases(plain):
        out.append(stop("指す言葉", "「それ」「この」など、前後を指す言葉を使わない"))
    sents = split_sentences(text)
    if any(POLITE_END.search(s.rstrip("。．.…‥ ？?！!")) for s in sents):
        out.append(stop("です・ます体", "猫はくだけた言い方（「〜だね」「〜かな」）で話す"))
    if len(sents) > LISTENER_MAX_SENTENCES:
        out.append(stop("3 文以上", f"1 か所は {LISTENER_MAX_SENTENCES} 文までにする"))
    # 猫は記号を使わないので、名前・年・事実の語は「記号で入れる」ではなく「言わない」と伝える
    leaked = [n for n in names if n in plain]
    for leak in fact_leaks(text, data, "", set()):
        word = re.search(r"「(.+?)」", leak)
        leaked.append(word.group(1) if word else leak)
    out += [f"{CHECK}猫：名前を言わない「{w}」{q}" for w in dict.fromkeys(leaked)]
    return list(dict.fromkeys(out))


def s_chapter_issues(
    chapter: dict[str, Any], data: EpisodeData, previous: Sequence[dict[str, Any]] = ()
) -> list[str]:
    """1 章の語りの問題（空なら通る）。chapter は台本の章（segments の narration と quote）。
    previous は書き終えた前の章（繰り返しの検査に使う。空なら見ない）。"""
    ch = _planned(chapter, data)
    role = ch.get("role") or ""
    resolver = resolver_for(data)
    allowed = allowed_marks(ch, data)
    sources = _copy_sources(data, resolver)
    cats = [s for s in chapter.get("segments") or [] if is_listener(s)]
    body = [
        s
        for s in chapter.get("segments") or []
        if s.get("kind") != "transition" and not is_listener(s)
    ]
    names = _typed_names(data)
    passage = _passage_text({"sources": ch.get("candidate_ids") or []}, data)
    facts = set(ch.get("fact_ids") or [])
    persona = _persona(data)
    others = [n for n in data.persona_names if persona and n != persona["name"]]
    intro = intro_role(data)  # 例え話の人物を初めて出す章
    ai_texts: list[str] = []  # 章の AI の文（記号の外。例え話の人物の呼び名を見る）
    issues = _title_issues(chapter, names)
    for seg in body:
        text = seg.get("text") or ""
        here = {k for k, _ in marks(text)}
        issues += _mark_issues(text, role, allowed, resolver)
        for s in sentences(text, resolver):
            issues += _sentence_issues(
                s,
                role,
                stat_para=bool(here & set(STAT_KINDS)),
                proposal_para=bool(here & set(PROPOSAL_KINDS)),
                research_para=bool(here & set(FINDING_KINDS)),
                sources=sources,
                allowed=allowed,
            )
            issues += _name_issues(s, data, names, passage, facts)
            issues += _senjin_lead_issues(s)
            issues += _inference_issues(s)
            issues += _old_time_issues(s, role)
            issues += _parable_issues(s, role, intro)
            issues += _vague_issues(s)
            issues += _breath_issues(s)
            issues += _story_sentence_issues(s)
            issues += _answer_sentence_issues(s)
            if persona:
                issues += _persona_issues(s, persona, others)
            ai_texts.append(s.ai)
        issues += _say_issues(text)
        issues += _three_issues(text, allowed)
        issues += _story_after_issues(text)
        issues += _proposal_say_issues(text)
    for cat in cats:
        issues += listener_issues(cat, data, names)
    issues += _repeat_issues(chapter, previous, resolver)
    issues += _opinion_repeat_issues(chapter, previous, resolver)
    issues += _saying_issues(ch, body, data)
    issues += _need_issues(ch, data, body)
    issues += _signpost_issues(ch, data, ai_texts)
    if role == "stats_now":
        issues += _now_value_issues(body)
    if persona and role == intro:
        issues += _persona_intro_issues(persona, ai_texts, role)
    elif persona and role == "stats_now":  # はじめの章で出した人物に戻る（人の一場面からの回）
        issues += _persona_intro_issues(persona, ai_texts, role, back=True)
    if role in COPING_ROLES:
        issues += _order_issues(ch, body, data)
    if role == "story":
        issues += _story_order_issues(body) + _quote_end_issues(body)
    if role == "ending":
        n = _call_count(chapter)
        if n == 0:
            issues.append(
                f"{CHECK}呼びかけ：おわりの章で一度だけ「明日、この中のどれか一つを試してみてほしい」"
                "と呼びかける"
            )
        elif n > 1:
            issues.append(
                f"{CHECK}呼びかけ：「試してみてほしい」の呼びかけは一度だけにする（今は {n} 回）"
            )
    return list(dict.fromkeys(issues))


def s_script_issues(chapters: list[dict[str, Any]]) -> list[str]:
    """回をまたぐ決まり：「試してみてほしい」の呼びかけは、回で一度だけ、おわりの章で。"""
    calls = [
        (ch.get("chapter_id"), ch.get("role")) for ch in chapters for _ in range(_call_count(ch))
    ]
    if len(calls) == 1 and calls[0][1] == "ending":
        return []
    where = "、".join(f"{cid}（{role}）" for cid, role in calls) or "無い"
    return [
        f"{CHECK}呼びかけ：「試してみてほしい」の呼びかけは、回で一度だけ、おわりの章で言う"
        f"（今は {where}）"
    ]
