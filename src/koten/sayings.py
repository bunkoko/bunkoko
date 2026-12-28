"""名言の台帳（config/sayings.csv）：動画や話題の始めに出す、昔の人の短い言葉の、オーナーが
確かめた一覧（docs/sayings.md。設計は docs/superpowers/specs/2026-12-28-sayings-design.md）。

2026-12-28 オーナー：「偉人の名言なども引用、話題の最初の言葉などにしたい」、仕組みを作ることに
「はい」。

- 言葉（text_ja）は、本人の書いた本（青空文庫の本文）に一字ずつ合う、一続きの文だけ。照らし
  合わせは check_text（uv run koten sayings check）
- 権利は license.py で判定して使えるものだけ（R1・R5。訳した人の没年も見る）
- 誰の何の言葉か（about_ja）は 1 文。人の名前を必ず入れ、年は初出の欄にある年だけ
- 使えるのは、オーナーが「はい」と押した行だけ（checked_by がオーナーで、印のあとで言葉・出典が
  変わっていない）
- 行の並びは、面白い順。企画は、最近の回で使っていない行を、的 → テーマの順に合わせて選ぶ
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import date
from pathlib import Path

import yaml

from koten.db import HUMAN_CHECKER
from koten.facts.store import text_sha
from koten.findings import read_blocked
from koten.license import License, is_usable
from koten.plan.targets import EFFECT_WORDS, POLITE_END, RESEARCH_WORDS
from koten.senjin import wikipedia_problems
from koten.worries.master import keyword_block

SAYINGS_FILE = "sayings.csv"
COLUMNS = (
    "saying_id",
    "targets",
    "themes",
    "person_ja",
    "person_id",
    "text_ja",
    "meaning_ja",
    "about_ja",
    "source_ja",
    "source_title",
    "source_where",
    "first_pub",
    "work_id",
    "source_url",
    "license",
    "evidence",
    "status",
    "checked_by",
    "checked_at",
    "checked_sha",
    "note",
)
LISTS = ("targets", "themes")
ID = re.compile(r"SY-[0-9a-z][0-9a-z-]*$")
WORK_ID = re.compile(r"aozora:work:(\d+)$")
PERSON_ID = re.compile(r"aozora:person:\d+$")
STATUSES = ("verified", "draft")
TEXT_MIN, TEXT_MAX = 8, 90
ABOUT_MIN, ABOUT_MAX = 12, 80
MEANING_MAX = 80
SOURCE_MAX = 60
EVIDENCE_MAX = 200
SENTENCE_END = re.compile(r"[。！？」』…]$")
YEAR = re.compile(r"(?<![0-9])(1[0-9]{3}|20[0-9]{2})(?![0-9])")
NUMBER = re.compile(r"[0-9０-９]+")
# 印に入れない欄（オーナーの印・状態・メモ・どの悩みに出すか）。出す悩みを足しても、言葉と出典の
# 確かめはそのまま使える
SHA_SKIP = ("targets", "themes", "status", "checked_by", "checked_at", "checked_sha", "note")


class SayingsError(ValueError):
    pass


@dataclass(frozen=True)
class Saying:
    saying_id: str
    targets: tuple[str, ...]
    themes: tuple[str, ...]
    person_ja: str
    person_id: str
    text_ja: str
    meaning_ja: str
    about_ja: str
    source_ja: str
    source_title: str
    source_where: str
    first_pub: str
    work_id: str
    source_url: str
    license: str
    evidence: str
    status: str = "draft"
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""
    note: str = ""

    def owner_ok(self) -> bool:
        """使ってよい行か：verified で、オーナーの印のあとで言葉・出典が変わっていない。"""
        return (
            self.status == "verified"
            and self.checked_by == HUMAN_CHECKER
            and self.checked_sha == saying_sha(self)
        )


def saying_sha(s: Saying) -> str:
    """オーナーが確かめた言葉と出典の指紋。"""
    body = {f.name: getattr(s, f.name) for f in fields(s) if f.name not in SHA_SKIP}
    return text_sha(json.dumps(body, ensure_ascii=False, sort_keys=True))


def row_of(s: Saying) -> dict[str, str]:
    return {c: ";".join(getattr(s, c)) if c in LISTS else getattr(s, c) for c in COLUMNS}


def _themes(config_dir: Path) -> set[str]:
    path = config_dir / "themes.yaml"
    if not path.exists():
        return set()
    return set((yaml.safe_load(path.read_text("utf-8")) or {}).get("themes") or [])


def _about_problems(s: Saying) -> list[str]:
    """「誰の何の言葉か」の一文：1 文・人の名前・初出の欄にある年だけ。"""
    out = []
    about = s.about_ja
    if not ABOUT_MIN <= len(about) <= ABOUT_MAX:
        out.append(f"about_ja は {ABOUT_MIN}〜{ABOUT_MAX}字（いま {len(about)}字）")
    if not about.endswith("。") or about.count("。") != 1:
        out.append("about_ja は「。」で終わる 1 文にする")
    if s.person_ja not in about:
        out.append("about_ja に person_ja（人の名前）を入れる")
    if s.source_title and f"『{s.source_title}』" not in about:
        out.append("about_ja に『作品の題』（source_title）を入れる")
    if POLITE_END.search(about.rstrip("。")):
        out.append("about_ja を、です・ますで終えない")
    years = set(YEAR.findall(s.first_pub))
    if extra := [n for n in NUMBER.findall(about) if n not in years]:
        out.append(f"about_ja の数（{'・'.join(extra)}）が、初出の欄（first_pub）に無い")
    for label, words in (("効き目", EFFECT_WORDS), ("研究と調査", RESEARCH_WORDS)):
        if hit := next((w for w in words if w in about), None):
            out.append(f"about_ja に{label}の言葉（「{hit}」）を書かない")
    return out


def row_problems(
    s: Saying,
    *,
    target_ids: Collection[str],
    themes: Collection[str],
    blocked: Mapping[str, list[str]],
) -> list[str]:
    """1 行の問題（決まりに合えば空）。"""
    out = []
    if not ID.match(s.saying_id):
        out.append(f"saying_id は SY- で始まる形にする（{s.saying_id}）")
    if not s.targets and not s.themes:
        out.append("targets か themes を 1 つ以上書く")
    if bad := [t for t in s.targets if t not in target_ids]:
        out.append(f"的の一覧に無い鍵（{'・'.join(bad)}）")
    if bad := [t for t in s.themes if t not in themes]:
        out.append(f"テーマの一覧（themes.yaml）に無い（{'・'.join(bad)}）")
    if not s.person_ja:
        out.append("person_ja が空")
    if s.person_id and not PERSON_ID.match(s.person_id):
        out.append(f"person_id は aozora:person:数字 の形（{s.person_id}）")
    if not WORK_ID.match(s.work_id):
        out.append(f"work_id は aozora:work:数字 の形（{s.work_id}）")
    if not TEXT_MIN <= len(s.text_ja) <= TEXT_MAX:
        out.append(f"text_ja は {TEXT_MIN}〜{TEXT_MAX}字（いま {len(s.text_ja)}字）")
    if not SENTENCE_END.search(s.text_ja) or "\n" in s.text_ja:
        out.append("text_ja は、文の終わりまでの一続きの文にする（途中で切らない・改行しない）")
    if re.search(r"[…‥]{2,}.*[…‥]{2,}|（中略）|（略）|［", s.text_ja):
        out.append("text_ja の途中を省かない")
    if found := keyword_block(s.text_ja, dict(blocked)):
        out.append(f"text_ja に除外カテゴリの言葉（「{found[1]}」。{found[0]}）がある")
    if not s.meaning_ja or len(s.meaning_ja) > MEANING_MAX:
        out.append(f"meaning_ja（今の言葉での意味）は 1〜{MEANING_MAX}字")
    out += _about_problems(s)
    if not s.source_ja or len(s.source_ja) > SOURCE_MAX:
        out.append(f"source_ja（画面の出典）は 1〜{SOURCE_MAX}字")
    elif s.person_ja not in s.source_ja:
        out.append("source_ja に person_ja（人の名前）を入れる")
    if s.license not in set(License) or not is_usable(s.license):
        out.append(f"license は、画面に原文を出せるもの（R1）だけ（{s.license or '空'}）")
    out += wikipedia_problems(s.source_url, s.evidence)
    if not s.source_url.startswith("https://"):
        out.append("source_url は https:// で始める")
    if len(s.evidence) > EVIDENCE_MAX:
        out.append(f"evidence が長い（{len(s.evidence)}字。{EVIDENCE_MAX}字まで）")
    if s.status not in STATUSES:
        out.append(f"status は verified か draft（{s.status}）")
    if s.checked_at:
        try:
            date.fromisoformat(s.checked_at)
        except ValueError:
            out.append(f"checked_at は YYYY-MM-DD の形（{s.checked_at}）")
    return out


def read_sayings(config_dir: Path, *, target_ids: Collection[str]) -> list[Saying]:
    """config/sayings.csv を読む。決まりに合わない行が 1 つでもあれば、全部を止める。"""
    path = config_dir / SAYINGS_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise SayingsError(f"{path.name} の列は {','.join(COLUMNS)} にしてください")
        rows = list(reader)
    blocked, themes = read_blocked(config_dir), _themes(config_dir)
    out: list[Saying] = []
    problems: list[str] = []
    seen: dict[str, str] = {}
    for line, r in enumerate(rows, start=2):
        v = {c: (r.get(c) or "").strip() for c in COLUMNS}
        if not any(v.values()):
            continue
        lists = {c: tuple(t.strip() for t in re.split(r"[;；]", v[c]) if t.strip()) for c in LISTS}
        s = Saying(**{**v, **lists})
        found = row_problems(s, target_ids=target_ids, themes=themes, blocked=blocked)
        for key, label in ((s.saying_id, "saying_id"), (s.text_ja, "text_ja")):
            if key in seen:
                found.append(f"{label} が {seen[key]} と重なっている")
            seen[key] = f"{line}行目"
        problems += [f"{line}行目：{p}" for p in found]
        out.append(s)
    if problems:
        raise SayingsError(f"{path.name} に問題があります：\n" + "\n".join(problems))
    return out


def write_sayings(config_dir: Path, rows: Iterable[Saying]) -> None:
    with (config_dir / SAYINGS_FILE).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(row_of(s) for s in rows)


def accept_sayings(rows: Sequence[Saying], ids: Collection[str], *, day: str) -> list[Saying]:
    """オーナーが「はい」と言った行に印を付けた並び（ほかの行はそのまま）。"""
    known = {s.saying_id for s in rows}
    if missing := sorted(set(ids) - known):
        raise SayingsError(f"名言の台帳に無い：{'・'.join(missing)}")
    out = []
    for s in rows:
        if s.saying_id in ids:
            s = replace(s, status="verified", checked_by=HUMAN_CHECKER, checked_at=day)
            s = replace(s, checked_sha=saying_sha(s))
        out.append(s)
    return out


def check_text(s: Saying, body: str) -> str | None:
    """言葉が本文（青空文庫の本文から、ふりがなと注記を除いたもの）に一字ずつ合うか。合わなければ
    問題の文。"""
    if s.text_ja in body:
        return None
    return f"{s.saying_id}：『{s.source_title}』の本文に、この言葉が一字ずつは見つからない"


def _fit(s: Saying, target_id: str | None, themes: Collection[str]) -> int | None:
    """行が的・テーマに合う度合い（0＝的に合う、1＝テーマに合う、None＝合わない）。"""
    if target_id and target_id in s.targets:
        return 0
    return 1 if set(s.themes) & set(themes) else None


def usable(
    rows: Iterable[Saying], *, people: Collection[str] = (), works: Collection[str] = ()
) -> list[Saying]:
    """オーナーが確かめた行のうち、同じ回の物語の作者・昔の人（people は名前か人の ID）と同じ
    作品（works）を除いたもの（台帳の順）。"""
    return [
        s
        for s in rows
        if s.owner_ok()
        and s.person_ja not in people
        and not (s.person_id and s.person_id in people)
        and s.work_id not in works
    ]


def choose_saying(
    rows: Sequence[Saying],
    target_id: str | None,
    themes: Collection[str],
    *,
    recent: Collection[str] = (),
) -> Saying | None:
    """的（無ければテーマ）に合う行を 1 つ。最近の回で使っていない行 → 的に合う行 → 台帳の順。"""
    found = [
        ((s.saying_id in recent, fit, i), s)
        for i, s in enumerate(rows)
        if (fit := _fit(s, target_id, themes)) is not None
    ]
    return min(found, key=lambda x: x[0])[1] if found else None


def choose_topic(
    rows: Sequence[Saying],
    sides: Sequence[tuple[str, str, Collection[str]]],
    *,
    empty: Collection[str] = (),
    recent: Collection[str] = (),
) -> tuple[str, Saying] | None:
    """答えの章（sides：章の役・的・的のテーマ。章の順）のうち、名言から始める章を 1 つ選ぶ。

    昔の人の話の無い章（empty）を先に、次に、最近使っていない・的に合う・台帳の順で良い名言の
    ある章。同じなら後ろの章（はじめの章から遠いほう）。合う名言が無ければ None。"""
    best = None
    for at, (role, target_id, themes) in enumerate(sides):
        s = choose_saying(rows, target_id, themes, recent=recent)
        if s is None:
            continue
        fit = _fit(s, target_id, themes)
        key = (role not in empty, s.saying_id in recent, fit, rows.index(s), -at)
        if best is None or key < best[0]:
            best = (key, role, s)
    return (best[1], best[2]) if best else None
