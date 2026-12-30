"""的の一覧（config/coping_targets.yaml）と、対処法・「今の働く人では」の章の研究の選び方。

設計 §6.6・§6.12（R2-29〜R2-32）。的＝研究が扱う状態（例「仕事が終わっても、仕事のことから
気持ちが離れない」）。回の問い・答え・提案・確かめ方の文は、的ごとに一覧に書く（Claude が下書きし、
オーナーが一度確かめる）。コードが企画に写し、台本に差し込む。手元の AI も台本の AI も、この文を
書かない・言い換えない（2026-11-30 オーナー：1a・2a）。

- read_targets：一覧を読む。全部か何もしないか（問題は全部を 1 つの TargetsError に）
- target_sha・owner_ok：オーナーが確かめた印（鍵・文・確かめ方の形が変われば外れる）
- checked_ok：オーナーか、オーナーが任せた Claude が確かめた印（2026-12-10 オーナー。企画の注と
  承認の止め・sources todo はこちら）
- accept_targets：確かめた印を書く（3 行だけを書き換え、コメントと並びは残す）
- coping_basis・study_findings：SSD の研究の表から、対処法の組と「今の働く人では」の研究を選ぶ
- choose_target：悩みのテーマから、回の的を選ぶ
- shows_problem：物語の選び役が返す「この場面が見せること」の確かめ（R2-35）
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from koten.db import HUMAN_CHECKER
from koten.embed.encoder import Encoder
from koten.facts.store import text_sha
from koten.findings import (
    TARGET_KEY,
    FindingsError,
    clinical_hit,
    paper_of,
    read_blocked,
    read_findings,
    read_themes,
)
from koten.number_words import KANJI_NUM, NUM, NUMBER_CLAIM
from koten.textnorm import normalize_for_match
from koten.worries.master import keyword_block

TARGETS_FILE = "coping_targets.yaml"
HOWTO_SLOT = "{howto_note}"  # 確かめ方の形に、見る人が書き留めることを入れる所
TEXT_MAX = 40  # 的の文・問いの文・答え（選び役のプロンプトと見出しに収まる長さ。R2-29）
PROPOSAL_MAX = 80  # 提案（試した研究が無いとき・試した研究ごと）
HOWTO_NOTE_MAX = 30
HOWTO_FORM_MAX = 60  # {howto_note} を除いて
HEADING_MAX = 15  # 「今の働く人では」の章の見出し
THEMES_MAX = 3
QUESTIONS_COUNT = 3  # 問いの言い回し（回ごとに順に使う）
FORMS_COUNT = 3  # 確かめ方の形（回ごとに順に使う）
STUDY_MAX = 2  # 「今の働く人では」の章で読む関係の研究の数
CHECK_KEYS = ("checked_by", "checked_at", "checked_sha")
TARGET_KEYS = {
    "id",
    "target",
    "themes",
    "study_heading",
    "questions",
    "answer",
    "proposal",
    "howto_note",
    "side",
    "with",
    *CHECK_KEYS,
}
SIDES = ("mind", "work")  # 気持ちの面・仕事面（仕事面の型は with で気持ちの面の型と組）
PROPOSAL_KEYS = {"why", "untested", "tested"}
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")

# 一覧の文に書かない言葉（R2-29。台本の検査が止める言葉を、読み込みで先に止める。段3b の検査と、
# 物語の「この場面が見せること」の確かめも同じ並びを使う）
# 数・年：算用数字・元号・漢数字の年数と数え方（年・日・回・度・人・倍・割。「一言」「一つ」は
# 数えない）と、台本の G1 が止める割合・人数の言い方（NUMBER_CLAIM：大半・半数・二倍など）
NUMBER_WORDS = re.compile(
    rf"[{NUM}]|明治|大正|昭和|平成|令和|[{KANJI_NUM}数]+(?:年|日|回|度|人|倍|割)"
    rf"|{NUMBER_CLAIM.pattern}"
)
CHANGE_WORDS = (  # 増え方と移り変わり
    "増え",
    "減っ",
    "減り",
    "減る",
    "多くなっ",
    "少なくなっ",
    "高まっ",
    "深まっ",
    "上がっ",
    "下がっ",
    "昔より",
    "年前",
    "年々",
    "この数十年",
)
EFFECT_WORDS = (  # 効き目の約束（設計 §8.4 の EFFECT_CLAIM。2026-11-30 に足した 6 つも）
    "効果",
    "効く",
    "効き",
    "改善",
    "解消",
    "治る",
    "治す",
    "予防",
    "楽になる",
    "軽くなる",
    "眠れる",
    "消える",
    "前向きになる",
    "区切れる",
    "手を離せる",
    "頭から離れる",
    "気にならなくなる",
    "切り替えられる",
    "置いて帰れる",
)
RESEARCH_WORDS = (  # 研究と調査（研究の話は研究の記号の文でだけ）
    "研究",
    "調査",
    "実験",
    "論文",
    "データ",
    "専門家",
    "統計",
    "分析",
    "科学",
    "学者",
    "医師",
)
AIM_WORDS = (  # 作者のねらいの言い方（物語の「この場面が見せること」に書かない。R2-35）
    "作者",
    "著者",
    "ねらい",
    "狙い",
    "意図",
    "伝えたかった",
    "描きたかった",
    "訴え",
    "込め",
    "見抜",
)
# 選び役が、本文に書かれていないのに足しやすい気持ちの言葉（Mac の報告 2026-12-15 と、
# E20261210-02・E20261214-02・E20261215-01 の任せた確かめ）。「この場面が見せること」に使うなら、
# 一節か前後の文にも同じ言葉が要る（shows_problem の source）。1 つの組は同じ言葉の表記ゆれで、
# 組のどれか 1 つが source にあれば通す
FEELING_WORDS: tuple[tuple[str, ...], ...] = (
    ("焦燥", "焦躁"),
    ("焦り", "焦っ", "焦つ", "あせり", "あせっ", "あせつ"),
    ("苛立", "いらだ", "苛だ", "いら立"),
    ("苛々", "いらいら", "いら〳〵", "苛〳〵"),
    ("不安",),
    ("孤独",),
    ("寂し", "淋し", "さびし", "さみし"),
    ("悲し", "哀し", "かなし"),
    ("怒り", "いかり"),
    ("憤",),
    ("絶望",),
    ("虚し", "空し", "むなし"),
    ("後悔",),
    ("悔や", "悔い", "悔し", "くや"),
    ("葛藤",),
    ("軽蔑",),
    ("罪悪感",),
    ("劣等感",),
    ("嫉妬",),
    ("憂鬱", "憂欝"),
    ("恐怖",),
    ("怯え", "脅え", "おびえ"),
    ("安堵",),
    ("喜び", "悦び", "歓び", "よろこび"),
    ("嬉し", "うれし"),
    ("満足",),
    ("充実",),
    ("達成感",),
    ("疲労感",),
    ("無力感",),
    ("諦め", "あきらめ"),
)
# 気持ちの言葉に見えて、そうでない語（気持ちの検査の前に shows から取り除く）
NON_FEELING = (
    "不安定",  # 「不安定」は ぐらぐらして安定しないこと
    "満足に",  # 「満足に」は 十分に・きちんと、の副詞
)

SHOWS_MAX = 60  # 物語の「この場面が見せること」（R2-35）
POLITE_END = re.compile(
    r"(?:です|ます|でした|ました|ません|ましょう|でしょう)(?:か|ね|よ|よね|かね)?$"
)
OLD_TABLE_NOTE = (
    "研究の表に use の列が無い（古い表か、表が無い。uv run koten findings build で作り直す）"
)


class TargetsError(ValueError):
    pass


@dataclass(frozen=True)
class Question:
    first: str  # 前半：悩みの重さや形についての問い
    second: str  # 後半：何ができるか


@dataclass(frozen=True)
class Tested:
    finding: str  # 試した研究（use が intervention）の ID
    text: str  # その研究が試した手と同じ形の提案


@dataclass(frozen=True)
class Target:
    target_id: str
    target: str
    themes: tuple[str, ...]
    study_heading: str
    questions: tuple[Question, ...]
    answer: str
    why: str  # 「なぜ」で読む関係の研究の ID（台帳にこの的の関係の研究が無ければ空）
    untested: str  # 試した研究が無いときの提案
    tested: tuple[Tested, ...]
    howto_note: str
    checked_by: str
    checked_at: str
    checked_sha: str
    side: str = "mind"  # "mind"（気持ちの面。書かなければこれ）か "work"（仕事面）
    partner: str = ""  # YAML の with。仕事面の型の組の気持ちの面の型の id（mind の型は ""）


@dataclass(frozen=True)
class Targets:
    howto_forms: tuple[str, ...]
    targets: tuple[Target, ...]

    def get(self, target_id: str) -> Target | None:
        return next((t for t in self.targets if t.target_id == target_id), None)


@dataclass(frozen=True)
class Basis:
    """対処法の組（R2-31）。kind は tested（試した研究の手を提案）か untested。"""

    why: str | None
    tested: str | None
    differs: None  # 同じ手で結果が違った研究（台帳での結び方は、当たる行を足すときに決める）
    kind: str
    proposal: str
    notes: tuple[str, ...]


def text_problem(
    text: str, *, blocked: dict[str, list[str]], names: Iterable[str] = ()
) -> str | None:
    """一覧の文に書かない言葉があれば、直し方を返す（数・移り変わり・効き目・研究・除外・人名・
    です・ます）。"""
    if m := NUMBER_WORDS.search(text):
        return f"数・年の言葉（「{m.group(0)}」）を書かない"
    for label, words in (
        ("移り変わり", CHANGE_WORDS),
        ("効き目", EFFECT_WORDS),
        ("研究・調査", RESEARCH_WORDS),
    ):
        if hit := next((w for w in words if w in text), None):
            return f"{label}の言葉（「{hit}」）を書かない"
    if found := keyword_block(text, blocked):
        return f"除外カテゴリの言葉（「{found[1]}」。{found[0]}）を書かない"
    if name := next((n for n in names if n and n in text), None):
        return f"人名（「{name}」）を書かない"
    if POLITE_END.search(text.rstrip("。．. ？?！!")):
        return "です・ますで終えない（である調の形で書く）"
    return None


def shows_problem(
    text: str, *, blocked: dict[str, list[str]], source: str | None = None
) -> str | None:
    """物語の選び役が返す「この場面が見せること」に書かない言葉があれば、直し方を返す（R2-35）。

    空・60 字を超える・数と年（一覧の文と同じ NUMBER_WORDS。「一人」「一日」も）・移り変わり・
    研究と調査・作者のねらいの言葉・除外カテゴリの言葉（blocked_keywords.yaml）。この文は段3 で
    台本の書き手に渡るので、的の一覧の文（text_problem）と同じ並びで見る。
    source（選び役が見た一節と前後の文。要旨は含めない）があれば、FEELING_WORDS の気持ちの言葉は
    source にも同じ言葉があるときだけ通す（本文に無い気持ちを足さない）。表記ゆれ（焦燥／焦躁、
    寂し／淋し など）は 1 つの言葉として数える。「不安定」「満足に」は気持ちの言葉に数えない。
    source が None なら見ない。"""
    text = text.strip()
    if not text:
        return "この場面が見せることが空"
    if len(text) > SHOWS_MAX:
        return f"この場面が見せることが長い（{len(text)}字。{SHOWS_MAX}字まで）"
    if m := NUMBER_WORDS.search(text):
        return f"数・年の言葉（「{m.group(0)}」）を書かない"
    for label, words in (
        ("移り変わり", CHANGE_WORDS),
        ("研究・調査", RESEARCH_WORDS),
        ("作者のねらい", AIM_WORDS),
    ):
        if hit := next((w for w in words if w in text), None):
            return f"{label}の言葉（「{hit}」）を書かない"
    if found := keyword_block(text, blocked):
        return f"除外カテゴリの言葉（「{found[1]}」。{found[0]}）を書かない"
    if source is not None:
        norm, src = normalize_for_match(text), normalize_for_match(source)
        for w in NON_FEELING:
            norm = norm.replace(w, "")
        hit = next(
            (
                v
                for g in FEELING_WORDS
                if (v := next((x for x in g if x in norm), None)) and not any(x in src for x in g)
            ),
            None,
        )
        if hit:
            return f"本文に無い気持ちの言葉（「{hit}」）を書かない"
    return None


def target_sha(t: Target, forms: tuple[str, ...]) -> str:
    """オーナーが確かめた文の指紋（鍵・文全部・提案の研究の ID・確かめ方の形）。"""
    body = {
        "id": t.target_id,
        "target": t.target,
        "study_heading": t.study_heading,
        "questions": [[q.first, q.second] for q in t.questions],
        "answer": t.answer,
        "why": t.why,
        "untested": t.untested,
        "tested": [[x.finding, x.text] for x in t.tested],
        "howto_note": t.howto_note,
        "howto_forms": list(forms),
    }
    if t.side == "work":  # 仕事面の型だけ。side のない型の指紋（オーナーの印）は今のまま
        body["side"] = t.side
        body["with"] = t.partner
    return text_sha(json.dumps(body, ensure_ascii=False, sort_keys=True))


def owner_ok(t: Target, forms: tuple[str, ...]) -> bool:
    """オーナーが確かめた文のままか（checked_by がオーナーで、checked_sha が今の sha）。"""
    return t.checked_by == HUMAN_CHECKER and t.checked_sha == target_sha(t, forms)


def _checkers() -> tuple[str, ...]:
    # shortlines は targets を読むので、使うときに読む（輪を避ける）
    from koten.shortlines import CHECKERS

    return CHECKERS


def checked_ok(t: Target, forms: tuple[str, ...]) -> bool:
    """確かめた文のままか：checked_by がオーナーか、オーナーが任せた Claude（「Claude（オーナーが
    任せた）」。確かめのページの任せた確かめ。2026-12-10 オーナー）で、checked_sha が今の sha。
    企画の注・承認の止め・sources todo はこちらで見る（owner_ok はオーナーの印だけ）。"""
    return t.checked_by in _checkers() and t.checked_sha == target_sha(t, forms)


def person_names(conn: sqlite3.Connection) -> list[str]:
    """人名の表の名前（3 字以上。台本の検査 script/data.py と同じ）。"""
    return [r[0] for r in conn.execute("SELECT DISTINCT name FROM persons WHERE length(name) >= 3")]


# --- 読み込み ---------------------------------------------------------------------


def _s(value: Any) -> str:
    return "" if value is None else str(value).strip()


class _Reader:
    """1 つの一覧を読む（問題を集める）。"""

    def __init__(self, config_dir: Path, names: Iterable[str]) -> None:
        self.problems: list[str] = []
        self.names = [n for n in names if n]
        self.themes = read_themes(config_dir)
        try:
            self.blocked = read_blocked(config_dir)
        except FindingsError as e:
            raise TargetsError(str(e)) from e
        try:
            self.ledger = {f.finding_id: f for f in read_findings(config_dir)}
        except FindingsError as e:
            raise TargetsError(f"研究の台帳を読めない（{e}）") from e

    def text(self, where: str, key: str, value: Any, most: int) -> str:
        """文の欄（終わりの「。」は外して読む）。空・長さ・書かない言葉を見る。"""
        if isinstance(value, (dict, list)):
            self.problems.append(f"{where}：{key} は 1 つの文で書く")
            return ""
        text = _s(value).rstrip("。．.").rstrip()
        if not text:
            self.problems.append(f"{where}：{key} が空")
        elif len(text) > most:
            self.problems.append(f"{where}：{key} が長い（{len(text)}字。{most}字まで）")
        elif bad := text_problem(text, blocked=self.blocked, names=self.names):
            self.problems.append(f"{where}：{key} に{bad}")
        return text

    def forms(self, raw: Any) -> tuple[str, ...]:
        if not isinstance(raw, list) or len(raw) != FORMS_COUNT:
            self.problems.append(
                f"howto_forms（確かめ方の形）はちょうど {FORMS_COUNT} つ"
                f"（どれも {HOWTO_SLOT} を 1 つ入れる）"
            )
            return ()
        out = []
        for i, x in enumerate(raw, start=1):
            where = f"howto_forms の {i} つ目"
            form = _s(x).rstrip("。．.").rstrip()
            rest = form.replace(HOWTO_SLOT, "")
            if form.count(HOWTO_SLOT) != 1:
                self.problems.append(f"{where}：{HOWTO_SLOT} をちょうど 1 つ入れる")
            if len(rest) > HOWTO_FORM_MAX:
                self.problems.append(
                    f"{where}が長い（{HOWTO_SLOT} を除いて{len(rest)}字。{HOWTO_FORM_MAX}字まで）"
                )
            elif bad := text_problem(form, blocked=self.blocked, names=self.names):
                self.problems.append(f"{where}に{bad}")
            out.append(form)
        return tuple(out)

    def target(self, n: int, d: Any, seen: set[str]) -> Target | None:
        if not isinstance(d, dict):
            self.problems.append(f"{n}番目の的：鍵と値の形（id: … など）で書く")
            return None
        tid = _s(d.get("id"))
        where = tid or f"{n}番目の的"
        bad = self.problems.append
        if not tid or not TARGET_KEY.fullmatch(tid):
            bad(f"{where}：id は英小文字で始め、英小文字・数字・_ だけで書く（{tid or '空'}）")
        elif tid in seen:
            bad(f"{where}：id が重なっている")
        seen.add(tid)
        if extra := sorted(str(k) for k in d if k not in TARGET_KEYS):
            bad(f"{where}：知らない鍵（{'・'.join(extra)}）")
        target = self.text(where, "target", d.get("target"), TEXT_MAX)
        raw_themes = d.get("themes")
        if not isinstance(raw_themes, list):
            bad(f"{where}：themes は並び（[仕事の量, 時間・忙しさ] の形）で書く")
            raw_themes = []
        themes = tuple(_s(x) for x in raw_themes)
        if not 1 <= len(themes) <= THEMES_MAX:
            bad(f"{where}：themes は themes.yaml の語を 1〜{THEMES_MAX} 個")
        if self.themes and (unknown := [x for x in themes if x not in self.themes]):
            bad(f"{where}：themes に themes.yaml に無いテーマ（{'・'.join(unknown)}）")
        heading = self.text(where, "study_heading", d.get("study_heading"), HEADING_MAX)
        questions: list[Question] = []
        raw_q = d.get("questions")
        if (
            not isinstance(raw_q, list)
            or len(raw_q) != QUESTIONS_COUNT
            or not all(isinstance(q, dict) for q in raw_q)
        ):
            bad(
                f"{where}：questions はちょうど {QUESTIONS_COUNT} つ"
                "（どれも first と second の 2 文）"
            )
        else:
            for i, q in enumerate(raw_q, start=1):
                first = self.text(where, f"questions の {i} つ目の first", q.get("first"), TEXT_MAX)
                second = self.text(
                    where, f"questions の {i} つ目の second", q.get("second"), TEXT_MAX
                )
                questions.append(Question(first, second))
        answer = self.text(where, "answer", d.get("answer"), TEXT_MAX)
        proposal = d.get("proposal")
        if not isinstance(proposal, dict):
            bad(f"{where}：proposal は why・untested・tested の形で書く")
            proposal = {}
        if extra := sorted(str(k) for k in proposal if k not in PROPOSAL_KEYS):
            bad(f"{where}：proposal に知らない鍵（{'・'.join(extra)}）")
        untested = self.text(where, "proposal.untested", proposal.get("untested"), PROPOSAL_MAX)
        raw_t = proposal.get("tested") or []
        if not isinstance(raw_t, list) or not all(isinstance(x, dict) for x in raw_t):
            bad(f"{where}：proposal.tested は finding と text の組の並びで書く")
            raw_t = []
        tested = []
        for i, x in enumerate(raw_t, start=1):
            fid = _s(x.get("finding"))
            key = f"proposal.tested の {fid or f'{i} つ目'} の text"
            tested.append(Tested(fid, self.text(where, key, x.get("text"), PROPOSAL_MAX)))
        side = _s(d.get("side")) or "mind"
        partner = _s(d.get("with"))
        if side not in SIDES:
            bad(f"{where}：side は mind か work（{side}）")
        elif side == "work" and not partner:
            bad(f"{where}：仕事面の型（side: work）に with が無い（組の気持ちの面の型の id）")
        elif side == "mind" and partner:
            bad(f"{where}：気持ちの面の型に with は書かない（with は仕事面の型だけ）")
        t = Target(
            target_id=tid,
            target=target,
            themes=themes,
            study_heading=heading,
            questions=tuple(questions),
            answer=answer,
            why=_s(proposal.get("why")),
            untested=untested,
            tested=tuple(tested),
            howto_note=self.text(where, "howto_note", d.get("howto_note"), HOWTO_NOTE_MAX),
            **{k: _s(d.get(k)) for k in CHECK_KEYS},
            side=side,
            partner=partner,
        )
        self.ledger_pairs(where, t)
        return t

    def pairs(self, targets: list[Target]) -> None:
        """仕事面の型の with（型をまたぐ決まり）：先が一覧にある気持ちの面の型で、1 つの気持ちの面の
        型を 2 つの仕事面の型が指さない。"""
        bad = self.problems.append
        by_id = {t.target_id: t for t in targets}
        users: dict[str, list[str]] = {}
        for t in targets:
            if t.side != "work" or not t.partner:
                continue
            other = by_id.get(t.partner)
            if other is None:
                bad(f"{t.target_id}：with の {t.partner} が一覧に無い")
            elif other.side == "work":
                bad(f"{t.target_id}：with の {t.partner} は仕事面の型（気持ちの面の型を書く）")
            else:
                users.setdefault(t.partner, []).append(t.target_id)
        for mind, works in users.items():
            if len(works) > 1:
                bad(f"{mind} を 2 つの仕事面の型（{'・'.join(works)}）が with に書いている")

    def ledger_pairs(self, where: str, t: Target) -> None:
        """提案のもとの研究（why）と試した研究（tested）が、台帳のこの的の行か。"""
        bad = self.problems.append
        assoc = sorted(
            fid
            for fid, f in self.ledger.items()
            if f.target == t.target_id and f.use == "association"
        )
        if t.why:
            f = self.ledger.get(t.why)
            if f is None:
                bad(f"{where}：proposal.why の {t.why} が研究の台帳（findings.csv）に無い")
            else:
                if f.use != "association":
                    bad(
                        f"{where}：proposal.why の {t.why} は関係を調べた研究（use が association）"
                        f"でない（{f.use or '空'}）"
                    )
                if f.target != t.target_id:
                    bad(
                        f"{where}：proposal.why の {t.why} の target が {t.target_id} でない"
                        f"（{f.target or '空'}）"
                    )
        elif assoc:
            bad(
                f"{where}：proposal.why が空（台帳に {t.target_id} の関係を調べた研究がある："
                f"{'・'.join(assoc)}。提案のもとにした行を書く）"
            )
        seen: set[str] = set()
        for x in t.tested:
            if not x.finding:
                bad(f"{where}：proposal.tested の finding が空")
                continue
            if x.finding in seen:
                bad(f"{where}：proposal.tested に {x.finding} が重なっている")
            seen.add(x.finding)
            f = self.ledger.get(x.finding)
            if f is None:
                bad(f"{where}：proposal.tested の {x.finding} が研究の台帳（findings.csv）に無い")
                continue
            if f.use != "intervention":
                bad(
                    f"{where}：proposal.tested の {x.finding} は試して確かめた研究（use が "
                    f"intervention）でない（{f.use or '空'}）"
                )
            if f.target != t.target_id:
                bad(
                    f"{where}：proposal.tested の {x.finding} の target が {t.target_id} でない"
                    f"（{f.target or '空'}）"
                )


def read_targets(config_dir: Path, *, names: Iterable[str] = ()) -> Targets:
    """config/coping_targets.yaml を読む（R2-29）。ファイルが無い・空なら Targets((), ())。

    読み込みは全部か何もしないか：決まりに合わない所が 1 つでもあれば、全部の問題を 1 つの
    TargetsError にして止める。checked_by・checked_at・checked_sha の鍵が無い的は '' と読む。
    names は人名の表の名前（SSD があるときだけ渡す）。
    """
    path = config_dir / TARGETS_FILE
    if not path.exists():
        return Targets((), ())
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
    except yaml.YAMLError as e:
        raise TargetsError(f"{TARGETS_FILE} を YAML として読めない（{e}）") from e
    if data is None:
        return Targets((), ())
    if not isinstance(data, dict):
        raise TargetsError(f"{TARGETS_FILE} は howto_forms と targets の形で書く")
    r = _Reader(config_dir, names)
    if extra := sorted(str(k) for k in data if k not in ("howto_forms", "targets")):
        r.problems.append(f"知らない鍵（{'・'.join(extra)}）")
    forms = r.forms(data.get("howto_forms"))
    raw = data.get("targets") or []
    if not isinstance(raw, list):
        r.problems.append("targets は的の並び（- id: … の形）で書く")
        raw = []
    seen: set[str] = set()
    targets = [t for n, d in enumerate(raw, start=1) if (t := r.target(n, d, seen)) is not None]
    r.pairs(targets)
    if r.problems:
        raise TargetsError(f"{TARGETS_FILE} に問題があります：" + "、".join(r.problems))
    return Targets(forms, tuple(targets))


# --- オーナーの印 -------------------------------------------------------------------


def _item_nodes(root: Any) -> dict[str, yaml.MappingNode]:
    """一覧の YAML の的ごとの節（id → 節）。"""
    out: dict[str, yaml.MappingNode] = {}
    if not isinstance(root, yaml.MappingNode):
        return out
    for k, v in root.value:
        if getattr(k, "value", None) != "targets" or not isinstance(v, yaml.SequenceNode):
            continue
        for item in v.value:
            if not isinstance(item, yaml.MappingNode):
                continue
            for kk, vv in item.value:
                if getattr(kk, "value", None) == "id" and isinstance(vv, yaml.ScalarNode):
                    out[vv.value.strip()] = item
    return out


def _quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def accept_targets(
    config_dir: Path,
    ids: list[str],
    *,
    day: str,
    names: Iterable[str] = (),
    checker: str = HUMAN_CHECKER,
) -> dict[str, str]:
    """確かめた的に印を付ける（id → 書いた sha）。何度でも書ける。

    名前の的の checked_by（checker：オーナーか、オーナーが任せた Claude）・checked_at・checked_sha
    の 3 行だけを書き換え、コメントと並びは残す（YAML を作り直さない）。checked_at・checked_sha の
    行が無い的は、無い行を checked_by の行のすぐ後に同じ字下げで足す。値は '…' で囲む（日付・数に
    読まないように）。一覧が読めない（names は targets list と同じ人名の表の名前）・一覧に無い id・
    checked_by の行も無い的（入れる場所が決まらない）・checker がその 2 つでないなら、何も書かずに
    TargetsError。オーナーの印を任せた確かめで書き換えないのは、呼ぶ側が決める
    （sources merge --delegated。story_cards.merge_story）。
    """
    if checker not in _checkers():
        raise TargetsError(f"確かめた人は {'か'.join(_checkers())}（{checker}）")
    if not DAY.match(day):
        raise TargetsError(f"日付は 2026-11-30 の形（{day}）")
    targets = read_targets(config_dir, names=names)
    want = list(dict.fromkeys(i.strip() for i in ids if i.strip()))
    if not want:
        raise TargetsError("印を付ける的の鍵を 1 つ以上渡す（--id）")
    found = {i: targets.get(i) for i in want}
    if missing := [i for i, t in found.items() if t is None]:
        raise TargetsError(
            f"一覧に無い的（{'・'.join(missing)}）。鍵は uv run koten targets list で見る"
        )
    shas = {i: target_sha(t, targets.howto_forms) for i, t in found.items() if t is not None}
    path = config_dir / TARGETS_FILE
    text = path.read_text("utf-8")
    lines = text.splitlines(keepends=True)
    items = _item_nodes(yaml.compose(text, Loader=yaml.SafeLoader))
    replace_at: dict[int, str] = {}
    insert_after: dict[int, list[str]] = {}
    for tid in want:
        values = {"checked_by": checker, "checked_at": day, "checked_sha": shas[tid]}
        item = items.get(tid)
        pairs = {
            k.value: (k, v)
            for k, v in (item.value if item is not None else [])
            if isinstance(k, yaml.ScalarNode)
        }
        if item is None or item.flow_style or "checked_by" not in pairs:
            raise TargetsError(
                f"{tid}：checked_by の行が無いので、印を入れる場所が決まらない"
                "（的の行に checked_by: '' を足してから。何も書いていない）"
            )
        for key in CHECK_KEYS:
            if key not in pairs:
                continue
            k, v = pairs[key]
            line_no = k.start_mark.line
            if not isinstance(v, yaml.ScalarNode) or v.end_mark.line != line_no:
                raise TargetsError(f"{tid}：{key} は 1 行で書く（何も書いていない）")
            line = lines[line_no]
            replace_at[line_no] = (
                line[: k.start_mark.column]
                + f"{key}: {_quoted(values[key])}"
                + line[v.end_mark.column :]
            )
        k, _ = pairs["checked_by"]
        indent = " " * k.start_mark.column
        add = [f"{indent}{key}: {_quoted(values[key])}\n" for key in CHECK_KEYS if key not in pairs]
        if add:
            insert_after[k.start_mark.line] = add
    out: list[str] = []
    for i, line in enumerate(lines):
        line = replace_at.get(i, line)
        if i in insert_after and not line.endswith("\n"):
            line += "\n"
        out.append(line)
        out.extend(insert_after.get(i, []))
    new_text = "".join(out)
    # 書き換えたのが 3 つの値だけかを、読み直して確かめる（違えば何も書かない）
    expected = yaml.safe_load(text)
    for d in expected["targets"]:
        if isinstance(d, dict) and _s(d.get("id")) in shas:
            tid = _s(d.get("id"))
            d.update(checked_by=checker, checked_at=day, checked_sha=shas[tid])
    if yaml.safe_load(new_text) != expected:
        raise TargetsError(f"{TARGETS_FILE} の書き換えを確かめられない（何も書いていない）")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(new_text, "utf-8")
    os.replace(tmp, path)
    return shas


# --- 対処法と「今の働く人では」の研究（SSD の findings 表から） -----------------------------------


def _target_rows(
    conn: sqlite3.Connection, target_id: str, blocked: dict[str, list[str]]
) -> list[dict[str, Any]] | None:
    """的の鍵が同じで、台本で使えて、臨床の言葉に当たらない行（finding_id 順）。

    SSD の表に use・target の列が無い（古い表・表が無い）なら None（当て推量で使わない）。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    if not {"use", "target", "usable", "status"} <= cols:
        return None
    cur = conn.execute(
        "SELECT * FROM findings WHERE usable = 1 AND target = ? ORDER BY finding_id", (target_id,)
    )
    names = [c[0] for c in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur]
    return [r for r in rows if clinical_hit(r, blocked) is None]


def coping_basis(conn: sqlite3.Connection, t: Target, *, blocked: dict[str, list[str]]) -> Basis:
    """対処法の組（R2-31）：なぜ（一覧の why が使える関係の研究のとき）・試した方法（同じ的の
    試した研究のうち、一覧に組の提案がある行。オーナーが確かめた行 → ID の順で 1 つ）と提案の文。"""
    rows = _target_rows(conn, t.target_id, blocked)
    if rows is None:
        return Basis(None, None, None, "untested", t.untested, (OLD_TABLE_NOTE,))
    by_id = {r["finding_id"]: r for r in rows}
    notes: list[str] = []
    why = None
    if t.why:
        if (by_id.get(t.why) or {}).get("use") == "association":
            why = t.why
        else:
            notes.append(f"なぜの研究 {t.why} が使えない（台帳で使える行でない）")
    pairs = {x.finding: x.text for x in t.tested}
    tried = [r for r in rows if r["use"] == "intervention"]
    usable = {r["finding_id"] for r in tried}
    # 一覧が組の提案を書いた研究が、SSD で使えない（無い・使えない状態・臨床の言葉・
    # 試した研究でない）
    notes += [
        f"試した研究 {fid} が使えない（台帳で使える行でない）" for fid in pairs if fid not in usable
    ]
    paired = sorted(
        (r for r in tried if r["finding_id"] in pairs),
        key=lambda r: (r["status"] != "verified", r["finding_id"]),
    )
    if paired:
        tested = paired[0]["finding_id"]
        return Basis(why, tested, None, "tested", pairs[tested], tuple(notes))
    if tried:
        ids = "・".join(r["finding_id"] for r in tried)
        notes.append(f"的の一覧に、この試した研究の提案が無い（{ids}）")
    elif not pairs:
        notes.append("試した研究なし")
    return Basis(why, None, None, "untested", t.untested, tuple(notes))


def study_findings(
    conn: sqlite3.Connection,
    target_id: str,
    *,
    blocked: dict[str, list[str]],
    exclude: set[str],
    recent: set[str],
) -> list[str]:
    """「今の働く人では」の章で読む研究（R2-32・裁き P3）：同じ的の関係の研究のうち対処法で使って
    いないものを、最近の回で使っていない → オーナーが確かめた → ID の順で 2 件まで。同じ論文から
    書いた行は、先の 1 つだけ。

    なぜ・試した研究があるかどうかには頼らない（1 件でもあれば章ができる）。"""
    rows = _target_rows(conn, target_id, blocked)
    if rows is None:
        return []
    picked = sorted(
        (r for r in rows if r["use"] == "association" and r["finding_id"] not in exclude),
        key=lambda r: (r["finding_id"] in recent, r["status"] != "verified", r["finding_id"]),
    )
    papers: dict[str, str] = {}
    for r in picked:
        papers.setdefault(paper_of(r), r["finding_id"])
    return list(papers.values())[:STUDY_MAX]


@dataclass(frozen=True)
class Pick:
    """回の型の組（2本立て）：気持ちの面の型 mind と、仕事面の型 work（組む型が無ければ None）。"""

    mind: Target
    work: Target | None


def pair_for(targets: Targets, t: Target) -> Pick:
    """t が仕事面ならその相手の気持ちの面と、気持ちの面ならそれを with に書いた仕事面（無ければ
    None）と組む。read_targets が、仕事面の with は一覧にある気持ちの面を指すと確かめている。"""
    if t.side == "work":
        mind = targets.get(t.partner)
        assert mind is not None  # read_targets が確かめた
        return Pick(mind, t)
    work = next((x for x in targets.targets if x.side == "work" and x.partner == t.target_id), None)
    return Pick(t, work)


def choose_target(
    conn: sqlite3.Connection,
    targets: Targets,
    themes: list[str],
    *,
    recent: set[str],
    blocked: dict[str, list[str]],
    worry_text: str = "",
    encoder: Encoder | None = None,
    query_prefix: str = "",
    exclude: Collection[str] = (),
) -> Target | None:
    """悩みのテーマと重なる型を 1 つ選ぶ（R2-30）。合う型が無ければ None。仕事面の型も候補
    （exclude の鍵の型は候補にしない）。

    並びは (テーマの順位, 最近の回で使った（組の片方でも）, -悩みの文との近さ, 研究の段, 鍵)。近さは
    storyline.choose と同じ（悩みの文と型の文の埋め込みの内積。encoder が None なら 0）。
    研究の段は台帳を見る（研究で支えられる回を先に）：coping_basis に試した研究があれば 0、
    なぜの研究か「今の働く人では」の研究
    （study_findings。対処法で使わない同じ的の関係の研究）があれば 1、どちらも無ければ 2
    （裁き P11。なぜの研究が隠れても、関係の研究が残れば章ができるので段 1）。"""
    order: dict[str, int] = {}
    for i, theme in enumerate(themes):
        order.setdefault(theme, i)
    cands = [
        t
        for t in targets.targets
        if t.target_id not in exclude and any(x in order for x in t.themes)
    ]
    close = [0.0] * len(cands)
    if encoder is not None and cands:
        vecs = encoder.encode(
            [query_prefix + worry_text, *(query_prefix + t.target for t in cands)]
        )
        close = [float(v @ vecs[0]) for v in vecs[1:]]
    best: tuple[tuple[int, bool, float, int, str], Target] | None = None
    for t, c in zip(cands, close, strict=True):
        b = coping_basis(conn, t, blocked=blocked)
        used = {x for x in (b.why, b.tested) if x}
        study = study_findings(conn, t.target_id, blocked=blocked, exclude=used, recent=set())
        tier = 0 if b.tested else 1 if (b.why or study) else 2
        pair = pair_for(targets, t)
        key = (
            min(order[x] for x in t.themes if x in order),
            any(m is not None and m.target_id in recent for m in (pair.mind, pair.work)),
            -c,
            tier,
            t.target_id,
        )
        if best is None or key < best[0]:
            best = (key, t)
    return best[1] if best else None
