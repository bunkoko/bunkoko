"""先人の台帳（設計 §7）：歴史上の人が実際にしたこと（先人のやり方）の、オーナーが確かめた一覧。

config/senjin.csv（Claude が下書きし、オーナーが確かめる）。対処の提案の前に読む文の元になる。

- 文（text_ja）は「その人が何をしたか」の事実だけ。効き目の約束・研究や調査の話・です・ます・
  除外カテゴリの言葉は書かない。数字や年は止めない（行いの中の年は台帳の事実）
- 権利が copyrighted の出典は、文を引用しない（「」を使わない。自分の言葉で書く）
- ウィキペディアは出典にも、確かめた本文の場所（evidence）にも使わない（SPEC R2）
- evidence は 200字まで。権利が copyrighted の行は、evidence にも「」を使わない
- オーナーの印（checked_by・checked_sha）は、文・出典などが変わると外れる
- 企画は型ごとに 1 行まで選ぶ（2本立ての設計 §6.4）。章をまとめて選ぶのは assign_senjin
"""

from __future__ import annotations

import csv
import itertools
import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from koten.db import HUMAN_CHECKER
from koten.facts.store import text_sha
from koten.findings import read_blocked
from koten.plan.targets import EFFECT_WORDS, POLITE_END, RESEARCH_WORDS
from koten.ref.texts import RENDERING_ID, load_canon, passage_problem
from koten.worries.master import keyword_block

SENJIN_FILE = "senjin.csv"
SENJIN_COLUMNS = (
    "senjin_id",
    "targets",
    "person_ja",
    "person_id",
    "era",
    "text_ja",
    "interp_id",
    "passage_id",
    "source_ja",
    "source_title",
    "source_where",
    "edition",
    "source_url",
    "rights",
    "evidence",
    "status",
    "checked_by",
    "checked_at",
    "checked_sha",
    "note",
)
ID = re.compile(r"SJ-[0-9a-z][0-9a-z-]*$")
PERSON_ID = re.compile(r"^(?:aozora:person:\d+|canon:person:\S+)$")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ERAS = ("classic", "modern")
RIGHTS = ("public_domain", "copyrighted")
STATUSES = ("verified", "draft")
TEXT_MAX = 120
PERSON_MAX = 20
SOURCE_MAX = 30
EVIDENCE_MAX = 200  # findings の NOTE_MAX と同じ
WIKIPEDIA = "wikipedia.org"
# sha に入れない欄（オーナーの印と状態・メモ）
SENJIN_SHA_SKIP = ("checked_by", "checked_at", "checked_sha", "status", "note")


class SenjinError(ValueError):
    pass


# edition の頭の、元の訳（「George Long 訳（1862）、Standard Ebooks 版」）
_TRANSLATION = re.compile(r"(?P<who>[^、（）]+ ?訳)（(?P<year>[0-9〜]+)）")


@dataclass(frozen=True)
class Senjin:
    senjin_id: str
    targets: tuple[str, ...]
    person_ja: str
    person_id: str
    era: str
    text_ja: str
    interp_id: str
    passage_id: str
    source_ja: str
    source_title: str
    source_where: str
    edition: str
    source_url: str
    rights: str
    evidence: str
    status: str
    checked_by: str
    checked_at: str
    checked_sha: str
    note: str

    @property
    def translation(self) -> str:
        """古い訳から取った話の、訳した人と年（「George Long 訳、1862年」。画面の出典に添える）。
        edition の頭が訳でない資料（原文・日本語の本）は空。"""
        m = _TRANSLATION.match(self.edition)
        return f"{m['who']}、{m['year']}年" if m else ""

    def owner_ok(self) -> bool:
        """status が verified で、オーナーの印があり、確かめたあとで文・出典が変わっていない。"""
        return (
            self.status == "verified"
            and self.checked_by == HUMAN_CHECKER
            and self.checked_sha == senjin_sha(self)
        )


def row_of(s: Senjin) -> dict[str, str]:
    """CSV に書く 1 行（targets は ; でつなぐ）。"""
    return {c: (";".join(s.targets) if c == "targets" else getattr(s, c)) for c in SENJIN_COLUMNS}


def senjin_sha(s: Senjin) -> str:
    """オーナーが確かめた文の指紋（印・状態・メモを除いた欄）。"""
    body = {
        f.name: list(getattr(s, f.name)) if f.name == "targets" else getattr(s, f.name)
        for f in fields(s)
        if f.name not in SENJIN_SHA_SKIP
    }
    return text_sha(json.dumps(body, ensure_ascii=False, sort_keys=True))


def senjin_text_problem(text: str, *, blocked: dict[str, list[str]], quotes_ok: bool) -> str | None:
    """先人の行いの文に書かない言葉があれば、直し方を返す。数・年は止めない。"""
    for label, words in (("効き目", EFFECT_WORDS), ("研究と調査", RESEARCH_WORDS)):
        if hit := next((w for w in words if w in text), None):
            return f"{label}の言葉（「{hit}」）を書かない"
    if found := keyword_block(text, blocked):
        return f"除外カテゴリの言葉（「{found[1]}」。{found[0]}）を書かない"
    if POLITE_END.search(text.rstrip("。．. ？?！!")):
        return "です・ますで終えない（である調の形で書く）"
    if not quotes_ok and re.search(r"[「」『』]", text):
        return "引用（「」）を書かない（権利のある本の文は、自分の言葉で書く）"
    return None


def wikipedia_problems(source_url: str, evidence: str) -> list[str]:
    """ウィキペディアを出典・確かめた場所にしていないか（SPEC R2。ここだけで決まりを持つ）。"""
    out = []
    host = (urlparse(source_url).hostname or "").lower()
    if host == WIKIPEDIA or host.endswith("." + WIKIPEDIA):
        out.append("source_url にウィキペディアは使えない（別の資料で確かめる）")
    if not evidence:
        out.append("evidence が空（確かめた本文の場所を書く）")
    elif "wikipedia" in evidence.lower() or "ウィキペディア" in evidence:
        out.append("evidence にウィキペディアは書けない（確かめた本文の場所を書く）")
    return out


def _day_ok(text: str) -> bool:
    if not DATE.match(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def read_senjin(config_dir: Path, *, target_ids: Collection[str]) -> list[Senjin]:
    """config/senjin.csv を読む。決まりに合わない行が1つでもあれば、全部を止める。"""
    path = config_dir / SENJIN_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = tuple(reader.fieldnames or ())
        if cols != SENJIN_COLUMNS:
            raise SenjinError(f"{path.name} の列は {','.join(SENJIN_COLUMNS)} にしてください")
        rows = list(reader)
    blocked = read_blocked(config_dir)
    canon = load_canon(config_dir)
    out: list[Senjin] = []
    problems: list[str] = []
    seen: set[str] = set()
    for line, r in enumerate(rows, start=2):
        v = {c: (r.get(c) or "").strip() for c in SENJIN_COLUMNS}
        if not any(v.values()):
            continue
        where = f"{line}行目"
        sid = v["senjin_id"]
        if not ID.match(sid):
            problems.append(f"{where}：senjin_id は SJ- で始まる形にする（{sid}）")
        if sid in seen:
            problems.append(f"{where}：{sid} が重なっている")
        seen.add(sid)
        targets = tuple(t.strip() for t in re.split(r"[;；]", v["targets"]) if t.strip())
        if not targets:
            problems.append(f"{where}：targets が空")
        if bad := [t for t in targets if t not in target_ids]:
            problems.append(f"{where}：的の型の一覧に無い鍵（{'・'.join(bad)}）")
        for col, mx in (("person_ja", PERSON_MAX), ("source_ja", SOURCE_MAX)):
            if not v[col]:
                problems.append(f"{where}：{col} が空")
            elif len(v[col]) > mx:
                problems.append(f"{where}：{col} が長い（{len(v[col])}字。{mx}字まで）")
        if v["person_id"] and not PERSON_ID.match(v["person_id"]):
            problems.append(
                f"{where}：person_id は aozora:person:数字 か canon:person:名前 の形"
                f"（{v['person_id']}）"
            )
        if v["era"] not in ERAS:
            problems.append(f"{where}：era は classic か modern（{v['era']}）")
        if v["rights"] not in RIGHTS:
            problems.append(f"{where}：rights は public_domain か copyrighted（{v['rights']}）")
        if v["status"] not in STATUSES:
            problems.append(f"{where}：status は verified か draft（{v['status']}）")
        text = v["text_ja"]
        if not text:
            problems.append(f"{where}：text_ja が空")
        elif len(text) > TEXT_MAX:
            problems.append(f"{where}：text_ja が長い（{len(text)}字。{TEXT_MAX}字まで）")
        elif msg := senjin_text_problem(
            text, blocked=blocked, quotes_ok=v["rights"] == "public_domain"
        ):
            problems.append(f"{where}：text_ja に{msg}")
        if v["interp_id"] and not RENDERING_ID.match(v["interp_id"]):
            problems.append(f"{where}：interp_id は I- で始める（{v['interp_id']}）")
        if v["passage_id"] and (msg := passage_problem(v["passage_id"], canon)):
            problems.append(f"{where}：passage_id：{msg}")
        problems += [f"{where}：{p}" for p in wikipedia_problems(v["source_url"], v["evidence"])]
        if len(v["evidence"]) > EVIDENCE_MAX:
            problems.append(
                f"{where}：evidence が長い（{len(v['evidence'])}字。{EVIDENCE_MAX}字まで）"
            )
        elif v["rights"] == "copyrighted" and re.search(r"[「」『』]", v["evidence"]):
            problems.append(f"{where}：evidence に引用（「」）を書かない（自分の言葉で書く）")
        if v["checked_at"] and not _day_ok(v["checked_at"]):
            problems.append(f"{where}：checked_at は YYYY-MM-DD の形（{v['checked_at']}）")
        out.append(Senjin(**{**v, "targets": targets}))
    if problems:
        raise SenjinError(f"{path.name} に問題があります：\n" + "\n".join(problems))
    return out


def choose_senjin(
    rows: Sequence[Senjin], target_id: str, *, recent: set[str], taken: set[str]
) -> Senjin | None:
    """型 target_id の章で読む先人の行を 1 つ（2本立ての設計 §6.4）。無ければ None。

    オーナーが確かめた行（owner_ok）で、targets に型の鍵があり、同じ回でまだ使っていない（taken に
    無い）行を、最近の回で使っていない行 → 古典の人（era: classic）→ senjin_id の順に並べた 1 つ目。
    taken は変えない（選んだ行を足すのは企画。1 つの行は 1 回の中で 1 度だけ）。"""
    ok = [r for r in rows if r.owner_ok() and target_id in r.targets and r.senjin_id not in taken]
    return min(
        ok, key=lambda r: (r.senjin_id in recent, r.era != "classic", r.senjin_id), default=None
    )


ASSIGN_CAP = 8  # assign_senjin が 1 つの章で比べる行の数の上限（並びの良い順）


def _rank(r: Senjin, recent: Collection[str]) -> tuple[bool, bool, str]:
    """choose_senjin と同じ並び：最近の回で使っていない → 古典の人（era: classic）→ senjin_id。"""
    return (r.senjin_id in recent, r.era != "classic", r.senjin_id)


def assign_senjin(
    rows: Sequence[Senjin], sides: Sequence[tuple[str, str]], *, recent: Collection[str]
) -> dict[str, Senjin | None]:
    """対処法の章（sides：章の役と型の鍵。回の章の順）ごとの先人の行を、まとめて選ぶ（2本立ての
    設計 §6.4）。無い章は None。

    1 つの行も、同じ人（person_id。空なら person_ja）も 1 回に 1 度。いちばん多くの章に行が入る
    組を選び、同じ数なら前の章から順に choose_senjin と同じ並びで良い行の組。前の章が並びの良い
    行を取ったせいで、あとの章が空になることはない（W0007：仕事面がマルクス・アウレリウスを取り、
    気持ちの面の唯一の行（同じ人）が外れた）。オーナーが確かめた行（owner_ok）だけを選ぶ。"""
    cands: list[list[Senjin | None]] = []
    for _, target_id in sides:
        ok = sorted(
            (r for r in rows if r.owner_ok() and target_id in r.targets),
            key=lambda r: _rank(r, recent),
        )
        cands.append([*ok[:ASSIGN_CAP], None])
    best: tuple[Senjin | None, ...] = tuple(None for _ in sides)
    best_score: tuple | None = None
    for combo in itertools.product(*cands):
        picked = [r for r in combo if r is not None]
        if len({r.senjin_id for r in picked}) < len(picked):
            continue
        if len({r.person_id or r.person_ja for r in picked}) < len(picked):
            continue
        score = (-len(picked), [(0, _rank(r, recent)) if r else (1,) for r in combo])
        if best_score is None or score < best_score:
            best, best_score = combo, score
    return {role: r for (role, _), r in zip(sides, best, strict=True)}
