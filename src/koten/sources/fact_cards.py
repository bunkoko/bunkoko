"""背景の事実（config/facts.csv・fact_sources.csv）を、確かめのページの「事実」のカードにし、
押した結果と AI が確かめた行を台帳に書く（check.py から呼ぶ）。

流れは統計・研究と同じ。調べ役が下書き（docs/research/*-source-drafts.json の facts）を作り、
見直し役が確かめ、accept_rest で AI の行（checked_by が AI_CHECKER）として台帳に入る。回で使った
AI の行は、承認の前にオーナーがページで確かめる（資料を開き、どこに書いてあるかを見た印 read が
あるときだけ「合っている」がオーナーの行になる）。

- 人の行（checked_by が AI_CHECKER でない行）を AI の行で書き換えない
- 書く前に、一時フォルダで台帳と同じ決まり（read_curated）で読めるかを確かめる。問題があれば
  何も書かない（SourcesError）
- 出典の文（excerpt）を画面に出してよいのは、保護期間の切れた青空文庫と政府の資料だけ
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from koten.db import AI_CHECKER, HUMAN_CHECKER
from koten.facts.store import (
    FACT_COLUMNS,
    SOURCE_COLUMNS,
    FactsError,
    excerpt_allowed,
    read_curated,
)
from koten.sources.check import (
    MergeResult,
    SourcesError,
    _csv_text,
    _day,
    _read_csv,
    fact_key,
)
from koten.worries.master import keyword_block, load_blocked_keywords

FACTS_FILE = "facts.csv"
FACT_KEY_HEAD = "fact-"  # 事実の鍵の頭（check.fact_key）
SOURCES_FILE = "fact_sources.csv"
SUBJECT_JA = {"person": "人物", "work": "作品", "era": "時代"}
# 何の事実かを言う項目（人物は person、作品は title）
SUBJECT_SLOT = {"person": "person", "work": "title"}


def may_copy(src: Mapping[str, Any]) -> bool:
    """出典の文を写してよい資料か（保護期間の切れた青空文庫の本文・カードと、政府標準利用規約・PDL
    の資料。それ以外の本の文・ウェブの文は画面にも台帳にも写さない）。"""
    return excerpt_allowed(str(src.get("kind") or ""), str(src.get("license") or ""))


def _subject_text(d: Mapping[str, Any]) -> str:
    kind = str(d.get("subject_type") or "")
    slots = d.get("slots") if isinstance(d.get("slots"), dict) else {}
    name = str(slots.get(SUBJECT_SLOT.get(kind, ""), "") or d.get("subject_id") or "")
    return f"{SUBJECT_JA.get(kind, kind)}：{name}"


def fact_items(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """下書き（か台帳の行）の事実を、ページの項目にする。出典は、資料の名前・URL・どこに書いて
    あるか（locator）・種類。資料の文（excerpt）は、写してよい資料のものだけ。"""
    out = []
    for d in rows:
        out.append(
            {
                "k": fact_key(d),
                "kind": "fact",
                "id": d["fact_id"],
                "subject": _subject_text(d),
                "text": str(d.get("text_ja") or ""),
                "sources": [
                    {
                        "title": str(s.get("title") or ""),
                        "url": str(s.get("url") or ""),
                        "locator": str(s.get("locator") or ""),
                        "kind": str(s.get("kind") or ""),
                        "excerpt": str(s.get("excerpt") or "") if may_copy(s) else "",
                    }
                    for s in d.get("sources") or []
                ],
                "check_note": str(d.get("check_note") or ""),
            }
        )
    return out


def _json_cell(value: Any, default: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value or json.dumps(default))
        except json.JSONDecodeError:
            return default
    return value if value is not None else default


def fact_todo_rows(
    ids: Sequence[str],
    config_dir: Path,
    *,
    undecided_only: bool = False,
    pressed: Collection[str] | None = None,
    drafted: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """回で使った AI の行を、台帳（facts.csv・fact_sources.csv）からページの材料にする。
    台帳に無い ID があれば SourcesError（git pull していない）。

    undecided_only（ページを作るとき）：todo を書いたあとで決まった事実（もう AI の行でない＝
    オーナーか任せた確かめの行、「違う」で台帳から外れた行）は入れない。

    pressed（押した結果を書くとき。押した結果の鍵）：台帳に無い事実のうち、押していないものは
    入れずに進む（任せた確かめの「違う」で外れた事実。オーナーのページには出ないので押しも無い）。
    押していれば今までどおり止める（git pull していない台帳に押しを書かない）。事実の鍵は文の
    指紋を含むので、drafted（下書きの事実。fact_id → 行）の文から作る。下書きにも無い事実は鍵が
    分からないので、どの事実にも当たらない事実の鍵の押しがあれば、押したものとして止める。"""
    _, frows = _read_csv(config_dir / FACTS_FILE)
    _, srows = _read_csv(config_dir / SOURCES_FILE)
    ledger = {(r.get("fact_id") or "").strip(): r for r in frows}
    if undecided_only:
        ids = [
            i
            for i in ids
            if i in ledger and (ledger[i].get("checked_by") or "").strip() == AI_CHECKER
        ]
    if pressed is not None:
        ids = [i for i in ids if i in ledger or _gone_pressed(i, pressed, ledger, drafted or {})]
    if missing := [i for i in ids if i not in ledger]:
        raise SourcesError(
            f"台帳に無い事実があります（{'・'.join(missing)}）：git pull してから作り直す"
        )
    out = []
    for fid in ids:
        r = ledger[fid]
        d: dict[str, Any] = {c: r.get(c, "") for c in FACT_COLUMNS}
        d["fact_id"] = fid
        d["slots"] = _json_cell(r.get("slots"), {})
        d["links"] = _json_cell(r.get("links"), [])
        d["sources"] = [
            {c: s.get(c, "") for c in SOURCE_COLUMNS if c not in ("fact_id", "seq")}
            for s in sorted(
                (s for s in srows if (s.get("fact_id") or "").strip() == fid),
                key=lambda s: int(s.get("seq") or 0),
            )
        ]
        out.append(d)
    return out


def _gone_pressed(
    fid: str,
    pressed: Collection[str],
    ledger: Mapping[str, Mapping[str, Any]],
    drafted: Mapping[str, Mapping[str, Any]],
) -> bool:
    """台帳に無い事実 fid に、押した結果があるか（あるかもしれないか）。"""
    if fid in drafted:
        return fact_key(drafted[fid]) in pressed
    known = {fact_key({**r, "fact_id": i}) for i, r in ledger.items()}
    return any(k.startswith(FACT_KEY_HEAD) and k not in known for k in pressed)


def _fact_row(d: Mapping[str, Any], *, by: str, day: str) -> dict[str, str]:
    row = {c: str(d.get(c) if d.get(c) is not None else "").strip() for c in FACT_COLUMNS}
    row["slots"] = json.dumps(_json_cell(d.get("slots"), {}), ensure_ascii=False)
    row["links"] = json.dumps(_json_cell(d.get("links"), []), ensure_ascii=False)
    row["sensitive"] = row["sensitive"] or "none"
    row["interest"] = row["interest"] or "2"
    row.update(checked_by=by, checked_at=day)
    return row


def _source_rows(d: Mapping[str, Any]) -> list[dict[str, str]]:
    return [
        {
            **{c: str(s.get(c) or "").strip() for c in SOURCE_COLUMNS},
            "fact_id": str(d["fact_id"]).strip(),
            "seq": str(i),
        }
        for i, s in enumerate(d.get("sources") or [], start=1)
    ]


def merge_facts(
    items: Mapping[str, Mapping[str, Any]],
    checks: Mapping[str, Any],
    config_dir: Path,
    *,
    accept_rest: bool,
    day: str,
    ai_day: str,
    res: MergeResult,
    checker: str = HUMAN_CHECKER,
) -> list[tuple[Path, str]]:
    """押した結果（items は鍵 -> 下書きの事実）を、台帳に書く文字にして返す（書くのは check.py の
    _replace_all の1回）。res に facts_added・facts_ai・facts_removed・skipped・rejected を足す。

    - 「合っている」：資料を開いて確かめた印（read）があるときだけ、checker の行（押した日）。
      印が無ければ skipped
    - 「違う」：台帳の行と出典の行を消す（facts_removed。台帳に無ければ rejected）
    - checker がオーナーでない（オーナーが任せた Claude。2026-12-10 オーナー）とき、台帳の
      オーナーの行（checked_by がオーナー）は「合っている」でも「違う」でも変えない（skipped）
    - 押していない行は、accept_rest のとき AI の行（checked_by AI_CHECKER、checked_at は下書きの
      made = ai_day）。台帳の人の行は AI の行で書き換えない
    - 書く前に、一時フォルダで read_curated（書誌は見ない）に通す。問題があれば何も書かない
    """
    fcols, frows = _read_csv(config_dir / FACTS_FILE)
    scols, srows = _read_csv(config_dir / SOURCES_FILE)
    if (fcols and fcols != FACT_COLUMNS) or (scols and scols != SOURCE_COLUMNS):
        raise SourcesError(f"{FACTS_FILE}・{SOURCES_FILE} の列が決まりと違うので書きません")
    ledger = {(r.get("fact_id") or "").strip(): r for r in frows}
    new: dict[str, tuple[dict[str, str], list[dict[str, str]]]] = {}
    removed: set[str] = set()
    for key, d in items.items():
        fid = str(d["fact_id"]).strip()
        c = checks.get(key)
        verdict = c.get("v") if isinstance(c, dict) else None
        owner_row = (ledger.get(fid) or {}).get("checked_by", "").strip() == HUMAN_CHECKER
        if verdict in ("ok", "ng") and checker != HUMAN_CHECKER and owner_row:
            res.skipped.append(f"{fid}：オーナーが確かめた行は変えない")
            continue
        if verdict == "ng":
            if fid in ledger:
                removed.add(fid)
                new.pop(fid, None)
                res.facts_removed.append(fid)
            else:
                res.rejected.append(fid)
        elif verdict == "ok":
            if not c.get("read"):
                res.skipped.append(f"{fid}：資料を開いて確かめた印が要る")
                continue
            removed.discard(fid)
            pressed = _day(c.get("at")) if c.get("at") else day
            new[fid] = (_fact_row(d, by=checker, day=pressed), _source_rows(d))
            res.facts_added.append(fid)
        elif accept_rest:
            old = ledger.get(fid)
            if old is not None and (old.get("checked_by") or "").strip() != AI_CHECKER:
                if (old.get("text_ja") or "").strip() != str(d.get("text_ja") or "").strip():
                    res.skipped.append(f"{fid}：台帳の人が確かめた行は AI の行で書き換えない")
                continue
            new[fid] = (_fact_row(d, by=AI_CHECKER, day=ai_day), _source_rows(d))
            res.facts_ai.append(fid)
    if not (new or removed):
        return []
    touched = set(new) | removed
    out_f = [r for r in frows if (r.get("fact_id") or "").strip() not in touched]
    out_s = [r for r in srows if (r.get("fact_id") or "").strip() not in touched]
    for frow, sources in new.values():
        out_f.append(frow)
        out_s += sources
    facts_text = _csv_text(FACT_COLUMNS, out_f)
    sources_text = _csv_text(SOURCE_COLUMNS, out_s)
    _trial(config_dir, facts_text, sources_text)
    return [(config_dir / FACTS_FILE, facts_text), (config_dir / SOURCES_FILE, sources_text)]


def _trial(config_dir: Path, facts_text: str, sources_text: str) -> None:
    """書く文字を一時フォルダに置いて、koten facts build と同じ決まりで読めるかを確かめる
    （書誌に subject_id が有るかは、Mac で facts build するときに見る）。"""
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp)
        (trial / FACTS_FILE).write_text(facts_text, "utf-8")
        (trial / SOURCES_FILE).write_text(sources_text, "utf-8")
        shutil.copy(config_dir / "blocked_keywords.yaml", trial / "blocked_keywords.yaml")
        try:
            categories = load_blocked_keywords(trial)
            read_curated(trial, None, lambda text: keyword_block(text, categories))
        except FactsError as e:
            raise SourcesError(f"{FACTS_FILE} に問題が出るので書きません：{e}") from e
        except (OSError, KeyError, TypeError, AttributeError) as e:
            raise SourcesError(f"blocked_keywords.yaml を読めない（{type(e).__name__}）") from e
