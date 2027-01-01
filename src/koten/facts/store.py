"""背景の事実を SSD の SQLite に作り直す（koten facts build）。

入力は3つ。どれかがおかしければ1件も入れ替えない（統計の stats.csv と同じ扱い）。
HDD をつないでいないときは、1 の行は SSD にあるものを残し、2 と 3 だけを入れ直す。
1. HDD の書誌（clean/*/works.parquet・persons.parquet）→ persons・works_meta と、自動の事実
   （生没年・訳者・初出・原題・出てから○年。origin=auto）
2. config/facts.csv：人が出典で確かめた事実（origin=curated・status=verified。checked_by が必須）
3. config/fact_sources.csv：その出典（確かめた出典 role=confirm が、ウィキペディア以外に1つ以上）

台本づくり（企画・台本・ゲート）は SSD のこの表だけを読む（HDD は読まない）。
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from koten.db import AI_CHECKER
from koten.facts.dates import years_since
from koten.facts.model import Fact
from koten.license import is_usable
from koten.parquet import data_files, read_rows

FACT_COLUMNS = [
    "fact_id",
    "subject_type",
    "subject_id",
    "scope",
    "kind",
    "text_ja",
    "slots",
    "date",
    "sensitive",
    "interest",
    "checked_by",
    "checked_at",
    "links",
]
SOURCE_COLUMNS = [
    "fact_id",
    "seq",
    "kind",
    "role",
    "title",
    "url",
    "locator",
    "excerpt",
    "license",
    "credit",
]
# 確かめた出典（role=confirm）に使える種類。ウィキペディアは手がかり（lead）だけ（R2・D-013）
# aozora_card は青空文庫の図書カード（底本・初出。SPEC §7.5）。確かめた出典に使える
CONFIRM_KINDS = (
    "aozora_csv",
    "aozora_text",
    "aozora_card",
    "ndl",
    "wikidata_ref",
    "book",
    "web",
    "museum",
)
LEAD_KINDS = ("wikipedia", "wikidata")
# AI が確かめた行（checked_by が AI_CHECKER）の出典に使えないホスト（ウィキペディアとその写し・
# 今の辞書。手がかりにしてよいが、確かめた出典にしない。SPEC R2）
BANNED_FACT_HOSTS = ("wikipedia.org", "wikiwand.com", "weblio.jp", "kotobank.jp")
# AI の行で、出典の文（excerpt）を写してよい資料の種類（保護期間の切れた青空文庫の本文・カード）
EXCERPT_KINDS = ("aozora_text", "aozora_csv", "aozora_card")
EXCERPT_LICENSES = ("政府標準利用規約", "PDL")
AOZORA_CREDIT = "青空文庫 作家別作品一覧（CC BY 4.0）"
AOZORA_LICENSE = "CC BY 4.0"
AOZORA_SITE = "https://www.aozora.gr.jp/"
FIRST_PUB = re.compile(r"^「([^」]+)」\s*(\d{4})（[^）]*）年(\d{1,2})月")


class FactsError(ValueError):
    pass


@dataclass
class Source:
    fact_id: str
    seq: int
    kind: str
    role: str
    title: str = ""
    url: str = ""
    locator: str = ""
    excerpt: str = ""
    license: str = ""
    credit: str = ""

    def row(self) -> dict[str, Any]:
        return {c: getattr(self, c) for c in SOURCE_COLUMNS}


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _pid_num(person_id: str) -> str:
    return person_id.rsplit(":", 1)[-1]


def person_card_url(person_id: str) -> str:
    """青空文庫の作家別作品一覧のページ（人物 ID から）。"""
    num = _pid_num(person_id)
    return f"{AOZORA_SITE}index_pages/person{int(num) if num.isdigit() else num}.html"


# --- 自動の事実（青空文庫の書誌から） ---------------------------------------


def derive_auto(
    works: list[dict[str, Any]], persons: list[dict[str, Any]], today: date
) -> tuple[list[Fact], list[Source]]:
    facts: list[Fact] = []
    sources: list[Source] = []

    def add(fact: Fact, url: str) -> None:
        facts.append(fact)
        sources.append(
            Source(
                fact.fact_id,
                1,
                "aozora_csv",
                "confirm",
                title="青空文庫 作家別作品一覧（作品CSV）",
                url=url,
                license=AOZORA_LICENSE,
                credit=AOZORA_CREDIT,
            )
        )

    by_id = {p["person_id"]: p for p in persons}
    for p in persons:
        if p["person_id"] != p.get("canonical_id", p["person_id"]):
            continue  # 別名は代表の人物の事実にまとめる
        by, dy = _year(p.get("birth_date")), _year(p.get("death_date"))
        if not (by and dy and p.get("name")):
            continue
        num = _pid_num(p["person_id"])
        add(
            Fact(
                fact_id=f"A-p{num}-lifespan",
                subject_type="person",
                subject_id=p["person_id"],
                scope="person",
                kind="lifespan",
                text_ja=f"{p['name']}は{by}年に生まれ、{dy}年に亡くなりました。",
                slots={"person": p["name"], "year": by, "year2": dy},
                date=p["birth_date"] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p["birth_date"]) else "",
                origin="auto",
                status="auto",
                interest=1,
            ),
            person_card_url(p["person_id"]),
        )

    for w in works:
        if not is_usable(w.get("license") or ""):
            continue
        wid, title, url = w["work_id"], w["title"], w.get("url") or ""
        num = wid.rsplit(":", 1)[-1]
        translators = [
            by_id[t]["name"] for t in (w.get("translator_ids") or []) if t in by_id
        ] or list(w.get("translator_names") or [])
        if translators:
            slots: dict[str, Any] = {"title": title}
            for i, name in enumerate(translators):
                slots["person" if i == 0 else f"person{i + 1}"] = name
            add(
                Fact(
                    fact_id=f"A-w{num}-translation",
                    subject_type="work",
                    subject_id=wid,
                    scope="translation",
                    kind="translation",
                    text_ja=f"ここで読む『{title}』は、{'・'.join(translators)}による日本語訳です。",
                    slots=slots,
                    origin="auto",
                    status="auto",
                    interest=2,
                ),
                url,
            )
        orig = (w.get("original_title") or "").strip()
        if orig and orig != title and "『" not in orig and "」" not in orig:
            add(
                Fact(
                    fact_id=f"A-w{num}-original_title",
                    subject_type="work",
                    subject_id=wid,
                    scope="original_work" if translators else "work",
                    kind="original_title",
                    text_ja=f"『{title}』のもとの題は『{orig}』です。",
                    slots={"title": title, "title2": orig},
                    origin="auto",
                    status="auto",
                    interest=2,
                ),
                url,
            )
        m = FIRST_PUB.match((w.get("first_pub") or "").strip())
        if m and not translators:  # 訳書の初出は訳と原著のどちらか分からないので使わない
            periodical, year, month = m.group(1), m.group(2), str(int(m.group(3)))
            serial = "～" in w["first_pub"] or "〜" in w["first_pub"]
            text = (
                f"『{title}』は、{year}年{month}月から「{periodical}」に載りました。"
                if serial
                else f"『{title}』が最初に載ったのは、{year}年{month}月の「{periodical}」です。"
            )
            add(
                Fact(
                    fact_id=f"A-w{num}-first_pub",
                    subject_type="work",
                    subject_id=wid,
                    scope="work",
                    kind="first_pub",
                    text_ja=text,
                    slots={"title": title, "year": year, "month": month, "periodical": periodical},
                    date=f"{year}-{int(month):02d}",
                    origin="auto",
                    status="auto",
                    interest=2,
                ),
                url,
            )
            n = years_since(int(year), today, int(month))
            if n:
                add(
                    Fact(
                        fact_id=f"A-w{num}-years_since",
                        subject_type="work",
                        subject_id=wid,
                        scope="work",
                        kind="years_since",
                        text_ja=f"『{title}』が最初に世に出てから、{n}年あまりがたちます。",
                        slots={"title": title, "number": f"{n}年あまり"},
                        origin="auto",
                        status="auto",
                        interest=1,
                    ),
                    url,
                )
    return facts, sources


def _year(d: str | None) -> str | None:
    m = re.match(r"(\d{4})", d or "")
    return m.group(1) if m else None


# --- 人が確かめた事実（config の CSV） --------------------------------------


def ai_checked(f: Fact) -> bool:
    """AI（調べ役と見直し役）が確かめた行か。人の行は、checked_by が AI_CHECKER でないすべて。
    自動の事実（A-…）は人の確かめを待たない（承認を止めない）。"""
    return f.origin == "curated" and f.checked_by == AI_CHECKER


def read_curated(
    config_dir: Path,
    known_subjects: set[str] | None,
    blocked: Callable[[str], tuple[str, str] | None] = lambda _: None,
) -> tuple[list[Fact], list[Source]]:
    """config/facts.csv と fact_sources.csv を読み、全部を確かめる。1つでも問題があれば止める。

    known_subjects が None なら、subject_id が書誌に有るかは見ない（クラウドの取り込みの試し読み）。
    AI が確かめた行（ai_checked）と、オーナーが任せた Claude が確かめた行（DELEGATED_CHECKER。
    確かめのページの任せた確かめ。2026-12-10 オーナー）の出典は、BANNED_FACT_HOSTS のホストを
    使えず、出典の文（excerpt）は保護期間の切れた青空文庫か政府の資料だけが写せる。"""
    from koten.shortlines import DELEGATED_CHECKER  # shortlines は store を読むので、使うときに

    fpath, spath = config_dir / "facts.csv", config_dir / "fact_sources.csv"
    rows = _read_csv(fpath)
    srows = _read_csv(spath)
    problems: list[str] = []
    facts: list[Fact] = []
    seen: set[str] = set()
    for i, r in enumerate(rows, start=2):
        where = f"facts.csv {i}行目（{r.get('fact_id', '')}）"
        try:
            slots = json.loads(r.get("slots") or "{}")
            links = json.loads(r.get("links") or "[]")
        except json.JSONDecodeError as e:
            problems.append(f"{where}：slots・links が JSON ではない（{e}）")
            continue
        if not isinstance(slots, dict) or not isinstance(links, list):
            problems.append(f"{where}：slots は {{…}}、links は […] の JSON にする")
            continue
        interest = (r.get("interest") or "2").strip()
        if not interest.isdigit():
            problems.append(f"{where}：interest は1〜3の数字")
            continue
        f = Fact(
            fact_id=(r.get("fact_id") or "").strip(),
            subject_type=(r.get("subject_type") or "").strip(),
            subject_id=(r.get("subject_id") or "").strip(),
            scope=(r.get("scope") or "").strip(),
            kind=(r.get("kind") or "").strip(),
            text_ja=(r.get("text_ja") or "").strip(),
            slots=slots,
            date=(r.get("date") or "").strip(),
            origin="curated",
            status="verified",
            sensitive=(r.get("sensitive") or "none").strip(),
            interest=int(interest),
            checked_by=(r.get("checked_by") or "").strip(),
            checked_at=(r.get("checked_at") or "").strip(),
            links=links,
        )
        if not f.fact_id.startswith("F-"):
            problems.append(f"{where}：人が確かめた事実の ID は F- で始める")
        if f.fact_id in seen:
            problems.append(f"{where}：fact_id が重複")
        seen.add(f.fact_id)
        if f.subject_type not in ("person", "work", "era"):
            problems.append(f"{where}：subject_type は person・work・era")
        elif (
            f.subject_type != "era"
            and known_subjects is not None
            and f.subject_id not in known_subjects
        ):
            problems.append(f"{where}：subject_id {f.subject_id} が書誌に無い")
        if not f.slots:
            problems.append(f"{where}：項目（slots）が1つも無い（名前か年を項目にする）")
        problems += [f"{where}：{p}" for p in f.problems()]
        if hit := blocked(f.text_ja):
            problems.append(f"{where}：除外カテゴリ「{hit[0]}」の語（{hit[1]}）")
        facts.append(f)
    ai_ids = {f.fact_id for f in facts if ai_checked(f) or f.checked_by == DELEGATED_CHECKER}
    sources: list[Source] = []
    seen_src: set[tuple[str, int]] = set()
    for i, r in enumerate(srows, start=2):
        where = f"fact_sources.csv {i}行目（{r.get('fact_id', '')}）"
        try:
            s = Source(
                fact_id=(r.get("fact_id") or "").strip(),
                seq=int((r.get("seq") or "").strip()),
                kind=(r.get("kind") or "").strip(),
                role=(r.get("role") or "").strip(),
                title=(r.get("title") or "").strip(),
                url=(r.get("url") or "").strip(),
                locator=(r.get("locator") or "").strip(),
                excerpt=(r.get("excerpt") or "").strip(),
                license=(r.get("license") or "").strip(),
                credit=(r.get("credit") or "").strip(),
            )
        except ValueError:
            problems.append(f"{where}：seq が数字ではない（空も不可）")
            continue
        if (s.fact_id, s.seq) in seen_src:
            problems.append(f"{where}：fact_id と seq の組が重複")
        seen_src.add((s.fact_id, s.seq))
        if s.fact_id not in seen:
            problems.append(f"{where}：facts.csv に無い事実")
        if s.role not in ("confirm", "lead"):
            problems.append(f"{where}：role は confirm か lead")
        if s.role == "confirm" and _is_wikipedia(s):
            problems.append(
                f"{where}：ウィキペディアは確かめた出典（confirm）にできない（手がかり lead）"
            )
        if s.role == "confirm" and s.kind not in CONFIRM_KINDS:
            problems.append(
                f"{where}：確かめた出典に {s.kind} は使えない（{'・'.join(CONFIRM_KINDS)}）"
            )
        if s.role == "lead" and s.kind not in CONFIRM_KINDS + LEAD_KINDS:
            problems.append(f"{where}：kind {s.kind} は使えない")
        if s.fact_id in ai_ids:
            problems += [f"{where}：{p}" for p in _ai_source_problems(s)]
        if not (s.url or s.locator):
            problems.append(f"{where}：url か locator（本の題とページなど）が要る")
        if not s.license:
            problems.append(f"{where}：license が空")
        if "CC BY" in s.license.upper() and not s.credit:
            problems.append(f"{where}：CC BY には出典表記（credit）が要る")
        sources.append(s)
    confirmed = {
        s.fact_id
        for s in sources
        if s.role == "confirm" and s.kind in CONFIRM_KINDS and not _is_wikipedia(s)
    }
    for f in facts:
        if f.fact_id not in confirmed:
            problems.append(
                f"facts.csv（{f.fact_id}）：確かめた出典（role=confirm、ウィキペディア以外）が無い"
            )
    if problems:
        raise FactsError("背景の事実に問題があります：\n" + "\n".join(f"- {p}" for p in problems))
    return facts, sources


def excerpt_allowed(kind: str, license_: str) -> bool:
    """出典の文（excerpt）を写してよい資料か。"""
    return kind in EXCERPT_KINDS or any(k in license_ for k in EXCERPT_LICENSES)


def _ai_source_problems(s: Source) -> list[str]:
    """AI が確かめた行の出典の決まり（確かめた出典のホスト・写した文）。"""
    out = []
    host = (urlparse(s.url).hostname or "").lower() if s.url else ""
    if s.role == "confirm" and host.endswith(BANNED_FACT_HOSTS):
        out.append(f"確かめた出典に {host} は使えない（ウィキペディアとその写し・今の辞書）")
    if s.excerpt and not excerpt_allowed(s.kind, s.license):
        out.append("資料の文は写さない（保護期間の切れた本文と政府の資料だけ）")
    return out


def _is_wikipedia(s: Source) -> bool:
    host = (urlparse(s.url).hostname or "") if s.url else ""
    names = f"{s.title} {s.credit}"
    return (
        host.endswith(("wikipedia.org", "wikimedia.org", "wikiwand.com"))
        or "ウィキペディア" in names
        or "wikipedia" in names.lower()
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as f:  # Excel で保存した BOM 付きでも読む
        return list(csv.DictReader(f))


# --- 作り直す --------------------------------------------------------------


@dataclass
class BuildResult:
    persons: int
    works: int
    auto: int
    curated: int
    unlisted: list[str] = field(default_factory=list)  # 人か作品が書誌に無い事実（止めない）


def build_facts(
    conn: sqlite3.Connection,
    hdd_root: Path | None,
    config_dir: Path,
    *,
    today: date | None = None,
    blocked: Callable[[str], tuple[str, str] | None] = lambda _: None,
) -> BuildResult:
    """hdd_root が None なら（HDD が未接続のとき）、書誌と自動の事実は SSD にあるものを残し、
    確かめた事実だけを入れ直す。"""
    if hdd_root is None:
        return _refresh_curated(conn, config_dir, blocked)
    today = today or date.today()
    works: list[dict[str, Any]] = []
    persons: list[dict[str, Any]] = []
    for p in data_files(hdd_root / "clean", "*/works.parquet"):
        works += read_rows(p)
    for p in data_files(hdd_root / "clean", "*/persons.parquet"):
        persons += read_rows(p)
    if not works:
        raise FactsError(f"書誌がありません（{hdd_root}/clean/*/works.parquet）。koten ingest が先")
    for p in persons:
        p["canonical_id"] = p.get("canonical_id") or p["person_id"]
    canon = {p["person_id"]: p["canonical_id"] for p in persons}
    auto, auto_src = derive_auto(works, persons, today)
    curated, cur_src, unlisted = _curated(
        config_dir, canon, {w["work_id"] for w in works}, {f.fact_id for f in auto}, blocked
    )
    with conn:
        for table in ("persons", "works_meta", "facts", "fact_sources"):
            conn.execute(f"DELETE FROM {table}")
        conn.executemany(
            "INSERT OR REPLACE INTO persons(person_id, canonical_id, name, name_yomi, birth_date, "
            "death_date) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    p["person_id"],
                    p["canonical_id"],
                    p.get("name") or "",
                    p.get("name_yomi"),
                    p.get("birth_date"),
                    p.get("death_date"),
                )
                for p in persons
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO works_meta(work_id, title, title_yomi, original_title, "
            "first_pub, base_book, parent_book, url, author_ids, translator_ids) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    w["work_id"],
                    w["title"],
                    w.get("title_yomi"),
                    w.get("original_title"),
                    w.get("first_pub"),
                    w.get("base_book"),
                    w.get("parent_book"),
                    w.get("url"),
                    json.dumps(
                        [canon.get(a, a) for a in w.get("author_ids") or []], ensure_ascii=False
                    ),
                    json.dumps(list(w.get("translator_ids") or []), ensure_ascii=False),
                )
                for w in works
            ],
        )
        insert_facts(conn, auto + curated, auto_src + cur_src)
    return BuildResult(len(persons), len(works), len(auto), len(curated), unlisted)


def _curated(
    config_dir: Path,
    canon: dict[str, str],
    work_ids: set[str],
    auto_ids: set[str],
    blocked: Callable[[str], tuple[str, str] | None],
) -> tuple[list[Fact], list[Source], list[str]]:
    """確かめた事実を読み、書誌（canon は人物 ID → 代表の人物 ID）に合わせる。

    人か作品が書誌に無い事実は、止めずに終わりの一覧で返す：「なぜ」の回は書誌に無い人の話もできる
    （番号の書き間違いなら、企画に自動で付かないだけ）。1 本の動画の行が、ほかの動画を止めない。"""
    known = set(canon) | set(canon.values()) | work_ids
    curated, sources = read_curated(config_dir, None, blocked)
    unlisted = [
        f"{f.fact_id}（{f.subject_id}）"
        for f in curated
        if f.subject_type != "era" and f.subject_id not in known
    ]
    for f in curated:
        if f.subject_type == "person":
            f.subject_id = canon.get(f.subject_id, f.subject_id)  # 別名で書いても代表の人物に付ける
    if clash := auto_ids & {f.fact_id for f in curated}:
        raise FactsError(f"自動の事実と ID が重なる：{sorted(clash)}")
    return curated, sources, unlisted


def _refresh_curated(
    conn: sqlite3.Connection,
    config_dir: Path,
    blocked: Callable[[str], tuple[str, str] | None],
) -> BuildResult:
    """SSD にある書誌と自動の事実に手を付けず、確かめた事実とその出典だけを入れ直す。"""
    canon = dict(conn.execute("SELECT person_id, canonical_id FROM persons").fetchall())
    work_ids = {r[0] for r in conn.execute("SELECT work_id FROM works_meta")}
    if not work_ids:
        raise FactsError("SSD に書誌がありません。HDD をつないで koten facts build が先")
    auto_ids = {r[0] for r in conn.execute("SELECT fact_id FROM facts WHERE origin = 'auto'")}
    curated, sources, unlisted = _curated(config_dir, canon, work_ids, auto_ids, blocked)
    with conn:
        conn.execute(
            "DELETE FROM fact_sources WHERE fact_id NOT IN "
            "(SELECT fact_id FROM facts WHERE origin = 'auto')"
        )
        conn.execute("DELETE FROM facts WHERE origin != 'auto'")
        insert_facts(conn, curated, sources)
    return BuildResult(len(canon), len(work_ids), len(auto_ids), len(curated), unlisted)


def insert_facts(conn: sqlite3.Connection, facts: list[Fact], sources: list[Source]) -> None:
    """事実とその出典の行を足す（commit は呼び手がする）。"""
    cols = list(Fact("x", "work", "", "work", "k", "t。").to_row()) + ["text_sha"]
    conn.executemany(
        f"INSERT INTO facts({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
        [[*f.to_row().values(), text_sha(f.text_ja)] for f in facts],
    )
    conn.executemany(
        f"INSERT INTO fact_sources({', '.join(SOURCE_COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in SOURCE_COLUMNS)})",
        [list(s.row().values()) for s in sources],
    )


# --- 読む（企画・台本から。SSD だけ） ---------------------------------------


def load_facts(conn: sqlite3.Connection, fact_ids: list[str]) -> dict[str, Fact]:
    if not fact_ids:
        return {}
    marks = ",".join("?" for _ in fact_ids)
    return {
        r["fact_id"]: Fact.from_row(dict(r))
        for r in conn.execute(f"SELECT * FROM facts WHERE fact_id IN ({marks})", fact_ids)
    }


def load_sources(conn: sqlite3.Connection, fact_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not fact_ids:
        return {}
    marks = ",".join("?" for _ in fact_ids)
    out: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute(
        f"SELECT * FROM fact_sources WHERE fact_id IN ({marks}) ORDER BY fact_id, seq", fact_ids
    ):
        out.setdefault(r["fact_id"], []).append(dict(r))
    return out


def fact_shas(conn: sqlite3.Connection, fact_ids: list[str]) -> dict[str, str]:
    if not fact_ids:
        return {}
    marks = ",".join("?" for _ in fact_ids)
    return {
        r[0]: r[1]
        for r in conn.execute(
            f"SELECT fact_id, text_sha FROM facts WHERE fact_id IN ({marks})", fact_ids
        )
    }
