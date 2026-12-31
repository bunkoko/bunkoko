"""統計と研究の下書きを、スマホで確かめるページにし、確かめた行を台帳に書く。

下書き（JSON）の形：

    {"made": "2026-11-21",
     "stats": [{stat_id, theme, label, value, unit, survey, year, url, publisher, published,
                where, evidence, trend, trend_note, replaces, check_note}],
     "findings": [{findings.csv の列（status などを除く。use・approach・target も）,
                   license_evidence, where, check_note}],
     "leads": [{lead_id, kind: private_survey か paid_paper, theme, title, publisher, date, url,
                terms_url, doi, authors, year, journal, volume, issue, pages, why,
                target（有料の論文の的の鍵。任意）}],
     "series": [{stat_series.csv の列（status・checked_* を除く）, selector_names, stats_data_id,
                 evidence, check_note}],
     "facts": [{facts.csv の列（checked_by・checked_at を除く。slots は JSON のオブジェクト、
                links は並び）, sources: [{kind, role, title, url, locator, excerpt, license,
                credit}], check_note}]}

ページのデータベースの文書（checks/<キー>）の形：

    {k, kind, v: "ok" か "ng", at（押した時刻。ミリ秒）, note,
     fix: {人が直した列}, trend: 増え方も確かめたか,
     joins: つないだ境（統計の系列）の根拠も読んで、同じ問いだと確かめたか,
     read: 本文の結果の節で確かめたか, retr: 取り下げ・訂正を確かめたか,
     terms: 引用の決まりを読んだか, entry: {人が書いた列（有料の論文は use・approach も）}}

キーは下書きの中身から作る（下書きを直したら、確かめ直してもらうため）。研究のキーには
use・approach・target も入る（分け直したら押し直し。この変更の前に作ったページの研究の結果は、
キーが合わないので取り込まれない。ページを作り直して押す）。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from koten.db import (
    AI_CHECKER,
    CHECKERS,
    DELEGATED_CHECKER,
    HUMAN_CHECKER,
    STATS_COLUMNS,
    TRENDS,
    checked,
    stats_problems,
)
from koten.facts.store import text_sha
from koten.findings import (
    APPROACH_JA,
    APPROACHES,
    DESIGNS,
    EFFECTS,
    FINDINGS_FILE,
    NOTE_MAX,
    OPEN_LICENSES,
    REPLICATION,
    REPLICATION_JA,
    TARGET_KEY,
    USE_JA,
    USES,
    Finding,
    FindingsError,
    published_by,
    read_blocked,
    read_findings,
    strength_label,
)
from koten.findings import COLUMNS as FINDING_COLUMNS
from koten.plan.targets import TargetsError, accept_targets, read_targets
from koten.ref.registry import read_registry
from koten.ref.texts import load_canon, read_renderings
from koten.script.placeholders import format_stat, is_ratio_unit
from koten.senjin import (
    SENJIN_COLUMNS,
    SENJIN_FILE,
    SENJIN_SHA_SKIP,
    Senjin,
    SenjinError,
    read_senjin,
    senjin_sha,
)
from koten.shortlines import (
    KIND_JA,
    KINDS,
    OPTIONAL_KINDS,
    SHORT_COLUMNS,
    SHORT_FILE,
    TEXT_FIELDS,
    ShortLine,
    ShortLinesError,
    base_rows,
    line_state,
    read_short_lines,
    ref_sha_of,
    short_id,
    short_problems,
    short_sha,
)
from koten.stats.estat import OFFICIAL_LABELS
from koten.stats.files import FILE_URL, cell_pos, read_grid
from koten.stats.keys import KeyFormatError, StatKey, parse_key, series_entry
from koten.stats.pdf import place_text
from koten.stats.report import series_from_draft
from koten.stats.series import (
    DERIVED,
    DIGITS_RE,
    NOTE_JOIN,
    PDF_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    Point,
    Series,
    SeriesError,
    check_sha,
    derived_inputs,
    digits_ok,
    fetched_parts,
    has_app_id,
    is_stale,
    join_note,
    join_status,
    kept_selector,
    load_meta,
    meta_dir_for,
    norm_unit,
    owner_ok,
    parse_points,
    part_overlaps,
    period_label,
    read_point_rows,
    read_series_rows,
    segments,
    selection_change,
    series_problems,
    survey_cycle,
    to_decimal,
    trend_checked,
    value_num,
    verify_trend,
    year_note_text,
)
from koten.stats.series import POINTS_COLUMNS as POINT_COLUMNS
from koten.survey_publishers import PublisherError, Publishers, load_publishers
from koten.worries.master import load_blocked_keywords

TEMPLATE = Path(__file__).with_name("page.html")
ITEMS_MARK = "/*__ITEMS__*/[]"
MADE_MARK = '/*__MADE__*/""'
# stats.csv の列。読み込み（STATS_COLUMNS）のあとに、確かめた場所・人・日・メモを足す
STATS_FILE_COLUMNS = [*STATS_COLUMNS, "where", "note"]
CHECKER = HUMAN_CHECKER
TOKYO = ZoneInfo("Asia/Tokyo")
STAT_FIX = ("label", "value", "unit", "year", "survey")
FINDING_FIX = ("claim_ja", "limits_ja", "population_ja")
LEAD_STAT = ("label", "value", "unit", "survey", "year", "url")
LEAD_FINDING = (
    "claim_ja",
    "limits_ja",
    "population_ja",
    "effect_ja",
    "design",
    "use",
    "approach",
    "replication",
    "replication_note",
    "affiliation_ja",
    "authors_ja",
)
ASCII_ID = re.compile(r"[a-z0-9][a-z0-9_]*$")


class SourcesError(ValueError):
    pass


def _key(prefix: str, *parts: Any) -> str:
    body = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return f"{prefix}-{hashlib.sha1(body.encode()).hexdigest()[:12]}"


def stat_key(d: dict[str, Any]) -> str:
    return _key(
        "s", *(str(d.get(c, "")) for c in ("stat_id", "label", "value", "unit", "survey", "year"))
    )


def finding_key(d: dict[str, Any]) -> str:
    return _key(
        "f",
        *(str(d.get(c, "")) for c in ("finding_id", "claim_ja", "limits_ja", "population_ja")),
        str(d.get("doi", "")),
        # 研究の使い方・手の種類・的（設計 §6.6）。分け直したら押し直す
        *(str(d.get(c, "")) for c in ("use", "approach", "target")),
    )


def lead_key(d: dict[str, Any]) -> str:
    return _key("l", str(d.get("lead_id", "")), str(d.get("url", "")))


def senjin_key(d: dict[str, Any]) -> str:
    """先人の行の鍵。オーナーの印（senjin_sha）が覆う欄のどれかを直したら、確かめ直してもらう。"""
    return _key("j", *(str(d.get(c, "")) for c in SENJIN_COLUMNS if c not in SENJIN_SHA_SKIP))


# 短い言い方の下書き 1 行の欄（short_lines.csv の書く欄。check_note は鍵に入れない）
SHORT_DRAFT_FIELDS = (
    "kind",
    "ref_id",
    "say_ja",
    "pop_point_ja",
    "limits_point_ja",
    "who_ja",
    "source_url",
    "source_where",
    "evidence",
)


def _short_text_key(d: dict[str, Any]) -> str:
    return _key("short", *(str(d.get(c, "")) for c in SHORT_DRAFT_FIELDS))


def short_key(d: dict[str, Any], base_sha: str) -> str:
    """短い言い方の行の鍵：下書きの文の部分と、カードを作ったときの元の行の指紋（ref_sha_of）。

    文・出典・確かめた場所のどれかを直したら、確かめ直してもらう。ページを作ったあとで元の行が
    変わったら（オーナーが見た元の行と違う）、押した結果は当たらない（R10）。前の部分は文だけで
    決まるので、取り込みで「元の行が変わったので確かめ直す」と言える。
    """
    return f"{_short_text_key(d)}-{base_sha}"


def _short_base_sha(d: dict[str, Any], bases: Mapping[str, dict[str, str]]) -> str:
    """下書きの行の、今の元の行の指紋（元の行が無い・種類が違うなら空）。"""
    kind = str(d.get("kind", ""))
    base = bases.get(short_id(kind, str(d.get("ref_id", ""))))
    return ref_sha_of(kind, base) if base is not None and kind in KINDS else ""


def fact_key(d: Mapping[str, Any]) -> str:
    """背景の事実の鍵：ID と文の指紋。文を直したら、確かめ直してもらう（出典・メモは入れない）。"""
    return _key("fact", str(d.get("fact_id", "")), text_sha(str(d.get("text_ja", ""))))


def interp_texts(config_dir: Path) -> dict[str, str]:
    """renderings.csv の rendering_id -> 文（display_text、空なら text）。先人のカードに出す。

    読めなければ空（ページは作れる）。"""
    try:
        works = {w.ref_id: w for w in read_registry(config_dir)}
        rows = read_renderings(config_dir, works, load_canon(config_dir))
    except Exception:  # noqa: BLE001 - 台帳が無い・壊れていてもページは作る
        return {}
    return {r.rendering_id: (r.display_text or r.text) for r in rows}


def read_drafts(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict):
        raise SourcesError(f"{path} は下書きの形ではありません")
    for part in ("stats", "findings", "leads", "series", "senjin", "short", "facts"):
        data.setdefault(part, [])
        if not isinstance(data[part], list):
            raise SourcesError(f"{path} の {part} が並びではありません")
    return data


# 鍵・照らし合わせに使う ID と種類。下書きでも台帳でも、前後の空白を1回だけ取る（R26）
_ID_FIELDS = (
    "series_id",
    "stat_id",
    "finding_id",
    "lead_id",
    "senjin_id",
    "fact_id",
    "ref_id",
    "kind",
    "source_kind",
    "period_kind",
)


def _strip_ids(d: Any) -> Any:
    if not isinstance(d, dict):
        return d
    return {**d, **{k: d[k].strip() for k in _ID_FIELDS if isinstance(d.get(k), str)}}


def normalize_drafts(drafts: dict[str, Any]) -> dict[str, Any]:
    """下書きの各項目の ID と種類（_ID_FIELDS）の前後の空白を取った写し。

    ページの鍵と取り込みの鍵・台帳との照らし合わせ・書く行が、同じ値になるように。何度でも同じ。
    """
    out = dict(drafts)
    for part in ("stats", "findings", "leads", "series", "senjin", "short", "facts"):
        if isinstance(drafts.get(part), list):
            out[part] = [_strip_ids(d) for d in drafts[part]]
    return out


def _finding(d: dict[str, Any], **over: str) -> Finding:
    v = {c: str(d.get(c) or "").strip() for c in FINDING_COLUMNS}
    v.update(over)
    themes = tuple(t.strip() for t in re.split(r"[;；]", v["themes"]) if t.strip())
    return Finding(**{**v, "themes": themes})


def finding_lines(d: dict[str, Any]) -> list[str]:
    """台本に入る形（出典と一文・限界・調べた人）。docs/findings.md のとおり。"""
    f = _finding(d)
    out = [f"{f.source_label()}では、{f.claim_ja.rstrip('。')}。"]
    if f.limits_ja:
        out.append(f"ただ、この研究は、{f.limits_ja.rstrip('。')}。")
    if f.population_ja and f.design != "theory":
        out.append(f"この研究で調べたのは、{f.population_ja.rstrip('。')}です。")
    return out


# --- 統計の系列（e-Stat の複数年の数） ---------------------------------------------


SELECTOR_CHANGED = "台帳の {id} と選び方が違う。新しい series_id で下書きする"
# selector がまだ無い下書き（生の値が無い・{}）の案内は、source_kind で分ける
SELECTOR_UNRESOLVED = {
    "estat_api": "selector がまだ無い（Mac で uv run koten stats meta --drafts <下書き>）",
    "estat_file": "selector（parts）がまだ無い。ファイルの位置を下書きに書く",
    PDF_FILE: "selector がまだ無い。PDF のページと読む高さを下書きに書く",
}
SELECTOR_NO_KIND = f"selector がまだ無い。source_kind を estat_api・estat_file・{PDF_FILE} にする"
SELECTOR_NOT_OBJECT = "selector が JSON のオブジェクトになっていない"
SELECTOR_STALE = "下書きが台帳より古い（台帳の部分のほうが多い）。下書きを台帳に合わせる"
SELECTOR_GROWTH = (
    "部分を足した・直した。先に uv run koten stats fetch --drafts <下書き> で部分を確かめて"
    "（ファイルの系列はクラウドでも確かめられる）から merge --accept-rest で入れ、"
    "Mac で uv run koten stats fetch で数を取ってから確かめる"
)
SELECTOR_GROWTH_SKIP = (
    "部分を足した・直した。先に uv run koten stats fetch --drafts <下書き> で部分を"
    "確かめてから、AI の行として --accept-rest で取り込む"
)
SELECTOR_OVERLAP = "足した部分が前の部分と重なる（{why}）。下書きを直す"
_SELECTOR_NOTES = {"different": SELECTOR_CHANGED, "invalid": SELECTOR_NOT_OBJECT,
                   "stale": SELECTOR_STALE, "growth": SELECTOR_GROWTH}  # fmt: skip
# 台帳に何も書かない選び方の状態（押しても、--accept-rest でも）
_REFUSED_STATES = ("different", "unresolved", "invalid", "stale")
# 部分の重なりを見る状態（R27：新しい系列は全部の部分を、same・growth は数の無い部分を）
_OVERLAP_STATES = ("new", "same", "growth")
# stats fetch が e-Stat から台帳に写す欄（R25）。台帳にあって数のある API の系列は、下書きでなく
# 台帳の値を使う（取る前の下書きの古い値を、カード・鍵・書く行に持ち込まない。N1）。unit は、
# 点に e-Stat の単位があるときだけ（e-Stat が単位を出さない系列は、下書きの unit を使う。I1）
OFFICIAL_FROM_LEDGER = tuple(OFFICIAL_LABELS)
# with_series_data が足す欄（下書きの欄ではない）
_ADDED = ("points", "meta", "selector_state", "selector_overlap", "ledger_status", "inputs")
# 割合の系列（derived）の入力の役（カードの言葉）
INPUT_ROLES = ("分子", "分母")
# URL や文を書く欄。ここに appId があれば、API の URL を貼ったので dbview の URL を案内する
_URL_TEXT_FIELDS = ("url", "evidence", "check_note", "where", "note")
APP_ID_TIP = "（e-Stat の API の URL は貼らない。dbview?sid= の URL にする）"


def app_id_fields(item: dict[str, Any]) -> list[str]:
    """下書きの系列の欄のうち、appId（API の URL の appId=… や JSON の appId の鍵）が入った欄。

    evidence・check_note・where・note のような文の欄も、url・selector なども見る（S3）。
    with_series_data が足した欄（点・表の情報など）は見ない。"""
    out = []
    for k, v in item.items():
        if k in _ADDED:
            continue
        text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
        if has_app_id(text) or has_app_id(f"{k}="):
            out.append("（欄の名前）" if has_app_id(str(k)) else str(k))
    return out


def app_id_note(item: dict[str, Any]) -> str:
    """appId が入った下書きの系列の知らせ。入っていなければ ""。

    値は出さない（ID の欄に入っていれば ID も出さない）。URL・文の欄なら dbview の URL を
    案内し、selector などは「下書きを直す」だけ。"""
    fields = app_id_fields(item)
    if not fields:
        return ""
    who = "（series_id）" if "series_id" in fields else str(item.get("series_id", "")).strip()
    tip = APP_ID_TIP if set(fields) & set(_URL_TEXT_FIELDS) else ""
    return f"{who}：{'・'.join(fields)} に appId が入っている{tip}。下書きを直す"


def _raw_selector_state(raw: Any) -> str:
    """下書きの selector の生の値：まだ無い（unresolved）・オブジェクトでない（invalid）・ある。

    あるときは ""。まだ無いのは、無い・null・空の文字・{} だけ。JSON の文字列で書いた
    オブジェクトは読む（台帳の行から作る todo の形）。"""
    if isinstance(raw, str):
        if not raw.strip():
            return "unresolved"
        try:
            raw = json.loads(raw)
        except ValueError:
            return "invalid"
    if raw is None or raw == {}:
        return "unresolved"
    return "" if isinstance(raw, dict) else "invalid"


def _selector_note(d: dict[str, Any]) -> str:
    """系列の選び方の状態の注記（カードと取り込みで同じ文）。無ければ ""。"""
    state = d.get("selector_state", "")
    if state == "unresolved":
        return SELECTOR_UNRESOLVED.get(str(d.get("source_kind", "")).strip(), SELECTOR_NO_KIND)
    if state in _OVERLAP_STATES and d.get("selector_overlap"):
        return SELECTOR_OVERLAP.format(why=d["selector_overlap"])
    return _SELECTOR_NOTES.get(state, "").format(id=str(d.get("series_id", "")).strip())


def with_series_data(drafts: dict[str, Any], config_dir: Path) -> dict[str, Any]:
    """series の各項目に、台帳の点（points）と表の情報（meta）を足した写しを返す。

    ページの鍵と取り込みの鍵は、どちらもこの写しから作る（同じデータから鍵を出すため）。
    ID と種類は前後の空白を取った値にする（normalize_drafts）。
    selector_state は new・same・growth・stale・different・unresolved・invalid。点が付くのは
    same だけ（台帳に無い系列・selector がまだ無い・オブジェクトでない系列・台帳の行と
    選び方が違う系列は数なし）。estat_file の部分がほかの部分と重なれば、その理由を
    selector_overlap に入れる（取り込まない。R27：new は全部の部分、same・growth は数を
    取っていない部分）。ledger_status は台帳の行の status（保留 など）。表の情報は estat_api の
    系列だけ（docs/estat/<series_id>.json。db.py と同じ）。
    台帳にあって数のある estat_api の系列は、survey・publisher・table_title を台帳の値にする
    （stats fetch が e-Stat から写した言葉。下書きは取る前のままのことがある。N1）。unit も、点に
    e-Stat の単位があれば台帳の値（e-Stat が単位を出さない系列は下書きの unit。I1）。
    台帳に無い系列・数がまだ無い系列・estat_file の系列は、下書きのまま。
    series_id に appId が入った系列は、表の情報を読まない（M2。断るのは page_items・merge_checks）。
    割合の系列（derived。設計 §6.10）には、分子と分母の台帳の行の label・unit と点を inputs に
    足す（[分子, 分母]。カードに年ごとの「分子・分母・割合」を出す。ほかの系列には足さない）。
    """
    drafts = normalize_drafts(drafts)
    rows = read_point_rows(config_dir)
    meta_dir = meta_dir_for(config_dir)
    ledger = {r.get("series_id", "").strip(): r for r in read_series_rows(config_dir)}
    out = []
    for item in drafts.get("series") or []:
        sid = str(item.get("series_id", "")).strip()
        # 選び方は変えられない（R21）。変えられるのは estat_file の数を取っていない部分（R22・R23）
        s = series_from_draft(item)
        mine = [r for r in rows if r.get("series_id", "").strip() == sid]
        prev = ledger.get(sid)
        if (
            prev is not None
            and mine
            and s.source_kind == "estat_api"
            and str(prev.get("source_kind") or "").strip() == "estat_api"
        ):
            # カード・鍵・書く行が、stats fetch の写した台帳の言葉とそろう（N1）。unit は、点に
            # e-Stat の単位があるときだけ写したもの（無ければ下書きの unit を使う。I1）
            unit = any(norm_unit(r.get("src_unit", "")) for r in mine)
            cols = [c for c in OFFICIAL_FROM_LEDGER if c != "unit" or unit]
            item = {**item, **{c: str(prev.get(c) or "") for c in cols}}
        overlap = ""
        state = _raw_selector_state(item.get("selector"))
        if not state and sid not in ledger:
            state = "new"
            if s.source_kind == "estat_file":
                overlap = "、".join(part_overlaps(s.selector, set(), []))
        elif not state:
            old = series_from_draft(ledger[sid]).selector
            pts = parse_points(mine)
            state = selection_change(s.source_kind, s.selector, old, points=pts)
            if state in _OVERLAP_STATES and s.source_kind == "estat_file":
                n = len(old["parts"]) if isinstance(old.get("parts"), list) else 0
                overlap = "、".join(part_overlaps(s.selector, fetched_parts(pts, n), pts))
        shown = sorted(mine, key=lambda r: r.get("period", "")) if state == "same" else []
        meta = None
        # appId の入った series_id は表の情報のファイル名にしない（読めない名前の文に値が出る）。
        # その系列は page_items・merge_checks が S3 の知らせで断る（M2）
        if s.source_kind == "estat_api" and not has_app_id(sid):
            try:
                meta = load_meta(meta_dir, sid)
            except SeriesError as e:
                raise SourcesError(str(e)) from e
        held = str((ledger.get(sid) or {}).get("status") or "").strip()
        extra = {"inputs": _inputs(s, ledger, rows)} if s.source_kind == DERIVED else {}
        out.append({**item, "points": [{c: r.get(c, "") for c in POINT_COLUMNS} for r in shown],
                    "meta": meta, "selector_state": state, "selector_overlap": overlap,
                    "ledger_status": held, **extra})  # fmt: skip
    return {**drafts, "series": out}


def _inputs(
    s: Series, ledger: dict[str, dict[str, str]], rows: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """割合の系列の分子と分母：役・series_id・台帳の label と unit・台帳の点（年の順）。

    台帳の行のどこかの欄に appId があれば、その行の言葉と点はカードに出さない（裁き R10-1 と同じ。
    その行を直すまで台帳は読み込めない）。"""
    out = []
    for role, rid in zip(INPUT_ROLES, derived_inputs(s), strict=True):
        prev = ledger.get(rid) or {}
        if any(has_app_id(str(v or "")) for v in prev.values()):
            out.append({"role": role, "series_id": rid, "label": "", "unit": "", "points": []})
            continue
        mine = sorted(
            (r for r in rows if r.get("series_id", "").strip() == rid),
            key=lambda r: r.get("period", ""),
        )
        out.append(
            {
                "role": role,
                "series_id": rid,
                "label": str(prev.get("label") or "").strip(),
                "unit": str(prev.get("unit") or "").strip(),
                "points": [{c: r.get(c, "") for c in POINT_COLUMNS} for r in mine],
            }
        )
    return out


def _points_of(item: dict[str, Any]) -> list[Point]:
    return parse_points(list(item.get("points") or []))


def series_key(item: dict[str, Any]) -> str:
    """数・名前・区切りのどれかが変われば変わる鍵（check_sha）。数がまだ無いうちは別の鍵。

    check_sha に入らない series_id・period_kind・survey・publisher・trend も鍵に入れる
    （同じ中身の2系列がぶつからず、増え方の言葉を直したら押し直しになる）。
    """
    s = series_from_draft(item)
    sha = check_sha(s, _points_of(item), item.get("meta"))
    return _key(
        "r", s.series_id, sha, s.period_kind, s.survey, s.publisher,
        s.trend, s.trend_from, s.trend_to, s.trend_note,
    )  # fmt: skip


def _has_numbers(item: dict[str, Any]) -> bool:
    return _newest_numeric(_points_of(item)) is not None


def _newest_numeric(points: list[Point]) -> Point | None:
    nums = [p for p in points if value_num(p) is not None]
    return max(nums, key=lambda p: p.period) if nums else None


def series_line(item: dict[str, Any], point: Point | None) -> str:
    """その点の今の値の文（記号 <series_id>@<年> の答えを format_stat。台本で読む文と同じ形）。

    文は点の数・期と系列の label・単位・調査名だけで決まる（owner_ok・trend_ok・stale に
    よらない）。保留の系列のカードにも文を出す（保留はカードの知らせで言う）。"""
    if point is None:
        return ""
    s = replace(series_from_draft(item), status="")
    key = StatKey(f"{s.series_id}@{point.period}", "point", s.series_id, point.period)
    d, _ = series_entry(key, s, [point], owner_ok=False, trend_ok=False, stale=False)
    return format_stat(d) if d is not None else ""


def _key_entry(
    text: str, s: Series, points: list[Point], flags: dict[str, bool]
) -> tuple[dict[str, Any] | None, str]:
    """回で読む記号の答えと問題の文（SSD の resolve_key と同じ series_entry）。"""
    try:
        key = parse_key(text)
    except KeyFormatError as e:
        return None, str(e)
    if key.kind == "stat" or key.ident != s.series_id:
        return None, f"系列 {s.series_id} の記号ではない"
    return series_entry(key, s, points, **flags)


def _move(d: dict[str, Any]) -> dict[str, Any]:
    """比べる文の動き。ページで label を直したら、dir と ratio_unit から動きの言葉を決め直す
    （placeholders.move_word と同じ決まり。ratio_unit は is_ratio_unit。P7a）。"""
    a, b = to_decimal(d["value1"]), to_decimal(d["value2"])
    way = "same" if a == b else "up" if b > a else "down"
    return {"word": d["move"], "dir": way, "ratio_unit": is_ratio_unit(d["unit"])}


def _read_lines(d: dict[str, Any], s: Series, points: list[Point]) -> dict[str, list[Any]]:
    """回で読む記号（todo の keys）ごとの、その回で読む文（設計 §5.6）。

    - lines：記号の答えを format_stat（今の値の文と比べる文）。読めない記号は「（{記号}：{問題}）」
    - tails：文から「{label}は」を除いた残り（ページで label を直したら組み直す）。読めない記号は空
    - moves：比べる文は {"word", "dir", "ratio_unit"}、今の値の文と読めない記号は {}
    答えは SSD の resolve_key と同じ series_entry で、owner_ok・trend_ok・stale も db.py と同じに
    台帳から出す。keys が無ければ3つとも []。"""
    keys = [str(x).strip() for x in d.get("keys") or []]
    out: dict[str, list[Any]] = {"lines": [], "tails": [], "moves": []}
    if not keys:
        return out
    ok = owner_ok(s, check_sha(s, points, d.get("meta")))
    flags = {
        "owner_ok": ok,
        # 増え方はオーナーか任せた確かめの行だけ（load_series の trend_ok と同じ。M2）
        "trend_ok": bool(s.trend) and ok and trend_checked(s) and verify_trend(s, points)[0],
        "stale": is_stale(s, points),
    }
    for text in keys:
        entry, why = _key_entry(text, s, points, flags)
        if entry is None:
            out["lines"].append(f"（{text}：{why}）")
            out["tails"].append("")
            out["moves"].append({})
            continue
        line = format_stat(entry)
        out["lines"].append(line)
        out["tails"].append(line.removeprefix(f"{s.label}は"))
        out["moves"].append(_move(entry) if entry["kind"] == "compare" else {})
    return out


def _newest_part(item: dict[str, Any], points: list[Point]) -> tuple[int, dict[str, Any]] | None:
    """estat_file の系列の、いちばん新しい点の part（無ければ最後の part）。"""
    sel = series_from_draft(item).selector
    parts = sel.get("parts") if isinstance(sel, dict) else None
    if not isinstance(parts, list) or not parts:
        return None
    newest = max(points, key=lambda p: p.period) if points else None
    idx = len(parts) - 1
    if newest is not None and newest.part.strip().isdigit() and int(newest.part) < len(parts):
        idx = int(newest.part)
    return (idx, parts[idx]) if isinstance(parts[idx], dict) else None


EXCERPT_ROWS, EXCERPT_COLS = 14, 10  # 1つの表で見せる大きさの上限
_VERTICAL_CELLS = 12  # 縦の範囲は先頭の 12 セルまで


def _ref_cells(ref: Any, limit: int | None = None) -> list[tuple[int, int]]:
    """ "A3"・"D12:R12"・"D5:D20" のセルの位置（行, 列。0 始まり）。"""
    a, _, b = str(ref).partition(":")
    r1, c1 = cell_pos(a)
    r2, c2 = cell_pos(b) if b else (r1, c1)
    out = [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    return out[:limit] if limit else out


def _excerpt_table(
    grid: list[list[str]],
    rows: list[int],
    cols: list[int],
    values: list[tuple[int, int]],
    heads: list[tuple[int, int]],
) -> dict[str, Any]:
    """rows・cols（並んだ番号）の表。番号が飛ぶところには「…」の行・列を入れる。

    hl は数のセル、lab は見出し・年・単位のセルの位置。label_rows は見出しのセルがあって
    数のセルの無い行（行ごと黄色）。"""

    def with_gaps(nums: list[int]) -> list[int | None]:
        out: list[int | None] = []
        for n in sorted(set(nums)):
            if out and out[-1] is not None and n > out[-1] + 1:
                out.append(None)
            out.append(n)
        return out

    rr, cc = with_gaps(rows), with_gaps(cols)
    rpos = {r: i for i, r in enumerate(rr) if r is not None}
    cpos = {c: j for j, c in enumerate(cc) if c is not None}

    def text(r: int | None, c: int | None) -> str:
        if r is None or c is None:
            return "…"
        row = grid[r] if r < len(grid) else []
        return row[c] if c < len(row) else ""

    def where(cells: list[tuple[int, int]]) -> list[list[int]]:
        seen: list[list[int]] = []
        for r, c in cells:
            if r in rpos and c in cpos and [rpos[r], cpos[c]] not in seen:
                seen.append([rpos[r], cpos[c]])
        return seen

    value_rows = {rpos[r] for r, c in values if r in rpos and c in cpos}
    return {
        "rows": [[text(r, c) for c in cc] for r in rr],
        "hl": where(values),
        "lab": where(heads),
        "label_rows": sorted({i for i, _ in where(heads)} - value_rows),
    }


def excerpt_from_grid(spec: dict[str, Any], grid: list[list[str]]) -> dict[str, Any]:
    """数のセル（赤）と、年・見出し・単位のセル（黄色）が並んで見える抜き出し（R36）。

    全部が 14 行 × 10 列に入るなら、まわりを含めた1つの表。大きいときは、数の行（列）と
    その年のセル・その行（列）の見出しの列（行）を1つの表にし（飛ぶところは「…」）、
    そこに入らない見出し・単位のセルは小さい表（caption つき）にする。表は tables に並べ、
    先頭の表は rows・hl・lab・label_rows にもある。縦の範囲は先頭の 12 セルまで。"""
    a, _, b = str(spec["values"]).partition(":")
    r1, c1 = cell_pos(a)
    r2, c2 = cell_pos(b) if b else (r1, c1)
    vertical = c1 == c2 and r2 > r1
    limit = _VERTICAL_CELLS if vertical else None
    values = _ref_cells(spec["values"], limit)
    periods = _ref_cells(spec["periods_cells"], limit) if spec.get("periods_cells") else []
    refs = [("見出しのセル", ref) for ref in spec.get("label_cells") or []]
    if spec.get("unit_cell"):
        refs.append(("単位のセル", spec["unit_cell"]))
    named = [(name, ref, _ref_cells(ref, _VERTICAL_CELLS)) for name, ref in refs]
    heads = periods + [cell for _, _, cells in named for cell in cells]
    every = values + heads
    top, bottom = min(r for r, _ in every), max(r for r, _ in every)
    left, right = min(c for _, c in every), max(c for _, c in every)
    if bottom - top + 1 <= EXCERPT_ROWS and right - left + 1 <= EXCERPT_COLS:
        # まわりを1行・1列ずつ（上限まで）
        if bottom - top + 1 < EXCERPT_ROWS and top > 0:
            top -= 1
        if bottom - top + 1 < EXCERPT_ROWS and bottom + 1 < len(grid):
            bottom += 1
        if right - left + 1 < EXCERPT_COLS and left > 0:
            left -= 1
        if right - left + 1 < EXCERPT_COLS:
            right += 1
        main = _excerpt_table(
            grid, list(range(top, bottom + 1)), list(range(left, right + 1)), values, heads
        )
        return {**main, "tables": [main]}
    vrows, vcols = {r for r, _ in values}, {c for _, c in values}
    label_cells = [cell for name, _, cells in named if name == "見出しのセル" for cell in cells]
    if vertical:  # 数の列・年の列と、数の行の上下にある見出しの行
        rows = sorted(vrows | {r for r, c in label_cells if c in vcols})
        cols = sorted(vcols | {c for _, c in periods})
    else:  # 数の行・年の行と、数の行の左右にある見出しの列
        rows = sorted(vrows | {r for r, _ in periods})
        cols = sorted(vcols | {c for r, c in label_cells if r in vrows})
    main = _excerpt_table(grid, rows, cols, values, heads)
    shown = {(r, c) for r in rows for c in cols}
    tables = [main]
    for name, ref, cells in named:
        if all(cell in shown for cell in cells):
            continue
        small = _excerpt_table(grid, [r for r, _ in cells], [c for _, c in cells], [], cells)
        tables.append({**small, "caption": f"{name} {str(ref).strip()}"})
    return {**main, "tables": tables}


def file_excerpt(
    item: dict[str, Any], fetch: Callable[[str, str], tuple[Path, str]]
) -> dict[str, Any] | None:
    """estat_file の系列の、いちばん新しい part のファイルから数のまわりを抜き出す。"""
    part = _newest_part(item, _points_of(item))
    if part is None:
        return None
    spec = part[1]
    sid, kind = str(spec.get("statInfId", "")).strip(), str(spec.get("fileKind", "")).strip()
    if not (sid and kind and spec.get("values")):
        return None
    if not (DIGITS_RE.fullmatch(sid) and DIGITS_RE.fullmatch(kind)):
        raise SourcesError(f"statInfId・fileKind は半角の数字だけ（{sid!r}・{kind!r}）")
    path, _ = fetch(FILE_URL.format(sid=sid, kind=kind), f"files/{sid}_{kind}")
    return excerpt_from_grid(spec, read_grid(Path(path), str(spec.get("sheet", ""))))


def _source_words(
    item: dict[str, Any], points: list[Point]
) -> tuple[list[list[str]], list[str], str]:
    """元の資料の言葉（名前と値の並び）・選んだ分類・元の表へのリンク。"""
    meta = item.get("meta") or {}
    pairs: list[list[str]] = []
    chosen: list[str] = []
    link = ""
    if series_from_draft(item).source_kind == "estat_api":
        if not meta:
            pairs.append(
                ["表の情報", "まだ無い（Mac で uv run koten stats meta --drafts <下書き>）"]
            )
        no = f"（{meta['title_no']}）" if meta.get("title_no") else ""
        for name, val in (
            ("統計名", meta.get("stat_name")),
            ("作った機関", meta.get("gov_org")),
            ("表の題", f"{meta['title']}{no}" if meta.get("title") else ""),
            ("調査の年月", meta.get("survey_date")),
            ("更新日", meta.get("updated_date")),
            ("公開日", meta.get("open_date")),
            ("statsDataId", meta.get("stats_data_id")),
        ):
            if val not in (None, ""):
                pairs.append([name, str(val)])
        chosen = [
            f"{c.get('class', '')}：{c.get('item', '')}"
            for c in meta.get("chosen") or []
            if isinstance(c, dict)
        ]
        # 台帳の単位の隣に、e-Stat の単位（選んだ項目の単位と、数に付いた単位）
        units = [
            f"{c.get('unit')}（{c.get('class', '')}：{c.get('item', '')}）"
            for c in meta.get("chosen") or []
            if isinstance(c, dict) and str(c.get("unit") or "").strip()
        ]
        pairs.append(["台帳の単位", series_from_draft(item).unit])
        if meta:
            pairs.append(["e-Stat の単位（選んだ項目）", "・".join(units) or "なし"])
        if points:
            got = sorted({p.src_unit.strip() for p in points if p.src_unit.strip()})
            pairs.append(["e-Stat の単位（数）", "・".join(got) or "なし"])
        sdid = str(
            series_from_draft(item).selector.get("statsDataId") or item.get("stats_data_id") or ""
        )
        link = f"https://www.e-stat.go.jp/dbview?sid={sdid}" if sdid else ""
    elif series_from_draft(item).source_kind == DERIVED:
        # 割合の系列：分子と分母（台帳の言葉）と、プログラムの出し方（設計 §6.10）
        for x in item.get("inputs") or []:
            label, rid = x.get("label", ""), x.get("series_id", "")
            pairs.append([x.get("role", ""), f"{label}（{rid}）" if label else rid])
        digits = series_from_draft(item).selector.get("digits")
        way = "整数に" if digits == 0 else f"小数{digits}桁で" if digits_ok(digits) else ""
        pairs += [
            ["割合の出し方", f"分子 ÷ 分母 × 100 を、プログラムが{way}四捨五入（AI は割らない）"],
            ["台帳の単位", series_from_draft(item).unit],
        ]
    elif series_from_draft(item).source_kind == PDF_FILE:
        sel = series_from_draft(item).selector
        pairs.append(["元の資料", place_text(sel)])
        if sel.get("url"):
            link = f"{sel['url']}#page={sel.get('page')}"
    else:
        part = _newest_part(item, points)
        if part:
            spec = part[1]
            pairs += [
                ["statInfId", str(spec.get("statInfId", ""))],
                ["シート", str(spec.get("sheet", ""))],
            ]
            sid, kind = str(spec.get("statInfId", "")), str(spec.get("fileKind", ""))
            link = FILE_URL.format(sid=sid, kind=kind) if sid and kind else ""
            updated = spec.get("updated") or item.get("updated")
            if updated:
                pairs.append(["更新日", str(updated)])
        newest = max(points, key=lambda p: p.period) if points else None
        if newest is not None:
            pairs += [
                ["見出しのセル", newest.src_label],
                ["台帳の単位", series_from_draft(item).unit],
                ["単位のセル", newest.src_unit or "（なし）"],
            ]
    return [p for p in pairs if p[1] != ""], chosen, link


def _point_rows(item: dict[str, Any], points: list[Point]) -> list[dict[str, Any]]:
    """年ごとの数の行。gap は抜けた年、brk は区切りの始まり、join はつないだ境の年（R44。
    見出しの言い方だけが違い、区切らない）、note はその年の年ごとの注の文（year_note_text。
    「{期}は{注}」は台本の文でも言う注、from の注「{期}から、{注}」は統計のカードの画面だけに
    出す注（2026-12-01 オーナー）。無ければ ""。設計 §6.11・R2-40）。何年ごとかの
    調査（survey_cycle）なら、刻みの年の抜けだけを行にする（あいだの年は抜けた年ではない。
    m14・R2-20）。

    割合の系列（inputs がある）は、どの行にも num・den（その年の分子・分母の台帳の点の
    {"value", "mark"}。点が無い年は None）を足す（年ごとの「分子・分母・割合」。設計 §6.10）。"""
    s = series_from_draft(item)
    seg = segments(s, points)
    joined = {j.before for j, why in join_status(s, points) if not why}
    cycle = survey_cycle(points)
    first = min((int(p.period) for p in points if p.period.isdigit()), default=0)
    inputs = [{p.period: p for p in _points_of(x)} for x in item.get("inputs") or []]
    notes = {n.year: year_note_text(n, s.period_kind) for n in s.year_notes}

    def with_inputs(row: dict[str, Any]) -> dict[str, Any]:
        row = {**row, "note": notes.get(row["period"], "")}
        if not inputs:
            return row
        cells = [by.get(row["period"]) for by in inputs]
        num, den = ({"value": q.value, "mark": q.mark} if q else None for q in cells)
        return {**row, "num": num, "den": den}

    out: list[dict[str, Any]] = []
    prev: Point | None = None
    for p in sorted(points, key=lambda p: p.period):
        if prev is not None and p.period.isdigit() and prev.period.isdigit():
            for y in range(int(prev.period) + 1, min(int(p.period), int(prev.period) + 200)):
                if cycle and (y - first) % cycle:
                    continue
                out.append(with_inputs(
                    {"period": f"{y:04d}", "label": period_label(f"{y:04d}", s.period_kind),
                     "value": "", "mark": "", "gap": True, "segment": seg[prev.period],
                     "brk": False, "join": False}))  # fmt: skip
        out.append(
            with_inputs(
                {
                    "period": p.period,
                    "label": period_label(p.period, s.period_kind),
                    "value": p.value,
                    "mark": p.mark,
                    "gap": False,
                    "segment": seg[p.period],
                    "brk": prev is not None and seg[p.period] > seg[prev.period],
                    "join": p.period in joined,
                }
            )
        )
        prev = p
    return out


def _notes_off_table(s: Series, rows: list[dict[str, Any]]) -> list[str]:
    """年ごとの注のうち、年ごとの表の行（_point_rows）に無い年の注の文（年の順）。指紋
    （check_sha）に入る注は、どれもカードに出す。"""
    shown = {r["period"] for r in rows}
    return [
        year_note_text(n, s.period_kind)
        for n in sorted(s.year_notes, key=lambda n: n.year)
        if n.year not in shown
    ]


def trend_offered(kind: str, d: Mapping[str, Any]) -> bool:
    """カードに「増え方も確かめた」の印が出るか（統計と統計の系列。ほかの種類は False）。

    統計は決まりの言葉の trend と根拠の trend_note があるとき。系列は trend と trend_note があり、
    カードの数で増え方が言えるとき（verify_trend。d は with_series_data の項目）。ページの項目と、
    任せた確かめの増え方の書き込みでも同じ決まり（オーナーと同じ）。"""
    if kind == "stat":
        return d.get("trend") in TRENDS and bool(str(d.get("trend_note") or "").strip())
    if kind == "series":
        s = series_from_draft(d)
        return bool(s.trend) and bool(s.trend_note.strip()) and verify_trend(s, _points_of(d))[0]
    return False


def _series_item(
    d: dict[str, Any], excerpt: Callable[[dict[str, Any]], dict[str, Any] | None] | None
) -> dict[str, Any]:
    s = series_from_draft(d)
    points = _points_of(d)
    source, chosen, link = _source_words(d, points)
    ok_trend = trend_offered("series", d)
    meta = {k: v for k, v in (d.get("meta") or {}).items() if k != "times"} or None
    newest = _newest_numeric(points)
    rows = _point_rows(d, points)
    return {
        "k": series_key(d),
        "kind": "series",
        "id": s.series_id,
        "theme": "／".join(s.themes),
        "label": s.label,
        "unit": s.unit,
        "survey": s.survey,
        "publisher": s.publisher,
        "table_title": s.table_title,
        "url": s.url,
        "source_kind": s.source_kind,
        "period_kind": s.period_kind,
        "line": series_line(d, newest),
        # 文の「〇〇は」より後ろ。ページで label を直したときに文を組み直す
        "tail": series_line(d, newest).removeprefix(f"{s.label}は") if newest else "",
        # 回の確かめのページ（todo の keys）では、その回で読む文を全部（lines・tails・moves）
        **_read_lines(d, s, points),
        "meta": meta,
        "source": source,
        "chosen": chosen,
        "link": link,
        "selector_state": d.get("selector_state", ""),
        "selector_note": _selector_note(d),
        "held": d.get("ledger_status") == "保留",
        "has_numbers": _newest_numeric(points) is not None,
        # 割合の系列の分子と分母（役・ID・label・単位）。点の行の num・den と並べて出す（§6.10）
        "inputs": [
            {"role": x["role"], "id": x["series_id"], "label": x["label"], "unit": x["unit"]}
            for x in d.get("inputs") or []
        ],
        "points": rows,
        # 年ごとの注（§6.11）のうち、年ごとの表に行の無い年の文（表の行の注は points の note）
        "year_notes": _notes_off_table(s, rows),
        # 区切りの言い方（say。R2-34）。カードの「決めた区切り」に「言い方「…」」で出す
        "breaks": [{"before": b.before, "note": b.note, "say": b.say} for b in s.breaks],
        # つないだ境（R44）。used はカードの数で区切りを消したか、why は消さなかったわけ
        "joins": [
            {
                "before": j.before,
                "from": j.from_label,
                "to": j.to_label,
                "note": j.note,
                "used": not why,
                "why": why,
            }
            for j, why in join_status(s, points)
        ],
        "excerpt": excerpt(d) if excerpt and s.source_kind == "estat_file" else None,
        "trend": s.trend if ok_trend else "",
        "trend_from": s.trend_from if ok_trend else "",
        "trend_to": s.trend_to if ok_trend else "",
        "trend_note": s.trend_note if ok_trend else "",
        "evidence": d.get("evidence", ""),
        "check_note": d.get("check_note", ""),
        "f": {"label": s.label},
    }


def page_items(
    drafts: dict[str, Any],
    *,
    excerpt: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    renderings: Mapping[str, str] | None = None,
    config_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """ページに出す1件ずつ。統計・研究は下書きの文、有料の論文と、Claude が読まない民間の調査
    （leads）は書誌だけ。Claude が下書きした民間の調査（stats）は、数字と場所だけ。

    先人の行には、interp_id の文を renderings（rendering_id -> 文）から interp_text に入れる。"""
    drafts = normalize_drafts(drafts)
    out: list[dict[str, Any]] = []
    publishers = load_publishers(config_dir) if config_dir else None
    for d in drafts["stats"]:
        private = publishers and publishers.private(d.get("url", ""))
        maker = publishers.of(d.get("url", "")) if private else None
        out.append(
            {
                "k": stat_key(d),
                "kind": "stat",
                "id": d["stat_id"],
                "theme": d.get("theme", ""),
                "line": format_stat(d),
                "f": {c: str(d.get(c, "")) for c in STAT_FIX},
                "publisher": d.get("publisher", ""),
                "published": d.get("published", ""),
                "url": d.get("url", ""),
                # 元の資料の該当ページ（koten sources locate）：画像・ページの番号・飛ぶリンク
                "img": "" if private else d.get("img", ""),
                "zoom": "" if private else d.get("zoom", ""),
                "page": d.get("page") or "",
                "jump": d.get("jump") or d.get("doc_url") or d.get("url", ""),
                "where": d.get("where", ""),
                "evidence": "" if private else d.get("evidence", ""),
                # 民間の調査：発行元の引用の決まりと、使うときに守ること。画像と文は出さない
                "private": {
                    "publisher": maker.name if maker else "",
                    "terms": maker.terms if maker else "",
                    "terms_url": maker.terms_url if maker else "",
                    "care": maker.care if maker else "",
                }
                if private
                else None,
                "trend": d.get("trend", "") if trend_offered("stat", d) else "",
                "trend_note": d.get("trend_note", "") if trend_offered("stat", d) else "",
                "replaces": d.get("replaces", ""),
                "check_note": d.get("check_note", ""),
            }
        )
    for d in drafts["findings"]:
        f = _finding(d)
        out.append(
            {
                "k": finding_key(d),
                "kind": "finding",
                "id": d["finding_id"],
                "theme": d.get("themes", ""),
                "lines": finding_lines(d),
                "src": f.source_label(),
                "f": {c: str(d.get(c, "")) for c in FINDING_FIX},
                "citation": f.citation(),
                "license": d.get("license", ""),
                "license_evidence": d.get("license_evidence", ""),
                "url": f"https://doi.org/{f.doi}" if f.doi else f.url,
                # 論文の結果の文（本文にそのままあると確かめた文）と、その文に飛ぶリンク
                "passages": [
                    {k: x.get(k) for k in ("role", "section", "text", "mark")}
                    for x in d.get("passages") or []
                ],
                "jump": d.get("jump") or (f"https://doi.org/{f.doi}" if f.doi else f.url),
                "where": d.get("where", ""),
                "design": DESIGNS.get(f.design, f.design),
                # 研究の種類・手の種類・的と、形式 S の出典の言い方（設計 §6.6）。use の無い
                # 下書き・古い台帳の行でも止めない（空と、source_label と同じ言い方）
                "use": USE_JA.get(d.get("use", ""), ""),
                "approach": APPROACH_JA.get(d.get("approach", ""), ""),
                "target": d.get("target", ""),
                "src_s": strength_label(d),
                "by": published_by(d),  # 三つの短い文で話すときに、声と字幕に出る文
                "replication": REPLICATION_JA.get(f.replication, f.replication),
                "replication_note": f.replication_note,
                "effect": f.effect_ja,
                "check_note": d.get("check_note", ""),
            }
        )
    for d in drafts["leads"]:
        kind = d.get("kind")
        if kind not in ("private_survey", "paid_paper"):
            raise SourcesError(f"{d.get('lead_id')}：kind は private_survey か paid_paper")
        item = {
            "k": lead_key(d),
            "kind": kind,
            "id": d["lead_id"],
            "theme": d.get("theme", ""),
            "title": d.get("title", ""),
            "publisher": d.get("publisher", ""),
            "date": d.get("date", ""),
            "url": d.get("url", "") or (f"https://doi.org/{d['doi']}" if d.get("doi") else ""),
            "terms_url": d.get("terms_url", ""),
            "why": d.get("why", ""),
        }
        if kind == "private_survey":
            item["f"] = {
                "survey": f"{d.get('publisher', '')}「{d.get('title', '')}」",
                "url": item["url"],
            }
        else:
            item["citation"] = _finding(
                {**d, "authors": d.get("authors", ""), "year": str(d.get("year", ""))}
            ).citation()
            item["f"] = {
                "affiliation_ja": d.get("affiliation_ja", ""),
                "authors_ja": d.get("authors_ja", ""),
            }
        out.append(item)
    for d in drafts.get("senjin") or []:
        out.append(
            {
                "k": senjin_key(d),
                "kind": "senjin",
                "id": d["senjin_id"],
                "theme": _targets_text(d),
                "person": d.get("person_ja", ""),
                "era": {"classic": "古典", "modern": "近代・現代"}.get(
                    d.get("era", ""), d.get("era", "")
                ),
                "text": d.get("text_ja", ""),
                "interp_text": (renderings or {}).get(str(d.get("interp_id") or "").strip(), ""),
                "interp_id": d.get("interp_id", ""),
                "passage_id": d.get("passage_id", ""),
                "source": d.get("source_ja", ""),
                "source_title": d.get("source_title", ""),
                "source_where": d.get("source_where", ""),
                "edition": d.get("edition", ""),
                "url": d.get("source_url", ""),
                "rights": d.get("rights", ""),
                "evidence": d.get("evidence", ""),
                "check_note": d.get("check_note", ""),
                "f": {"text_ja": str(d.get("text_ja", ""))},
            }
        )
    out += _short_items(drafts.get("short") or [], config_dir)
    from koten.sources.fact_cards import fact_items  # fact_cards が check を読むので、使うときに

    out += fact_items(drafts.get("facts") or [])
    from koten.sources.story_cards import story_page_items  # story_cards も check を読む

    out += story_page_items(drafts)
    # appId の入った下書きの系列はページに出さない（値は文に出さない。S3）。全部を一度に出す
    if leaks := [n for d in drafts.get("series") or [] if (n := app_id_note(d))]:
        raise SourcesError("、".join(leaks))
    for d in drafts.get("series") or []:
        out.append(_series_item(d, excerpt))
    keys = [x["k"] for x in out]
    if len(keys) != len(set(keys)):
        raise SourcesError("下書きに同じ中身の行が2つあります")
    return out


# 元の行（今の台帳）のうち、カードに見せる欄：kind → [(ラベル, 列)]
_SHORT_BASE_SHOWN = {
    "finding": (("元の文", "claim_ja"), ("調べた人", "population_ja"), ("限界", "limits_ja")),
    "finding_how": (("調べた人", "population_ja"), ("元の文", "claim_ja"), ("限界", "limits_ja")),
    "series": (("名前", "label"), ("単位", "unit")),
    "stat": (("名前", "label"), ("単位", "unit")),
    "senjin": (("人", "person_ja"), ("行い", "text_ja")),
    "proposal": (("元の文", "text"),),
}


def _short_items(rows: list[dict[str, Any]], config_dir: Path | None) -> list[dict[str, Any]]:
    """短い言い方の下書きをカードにする。元の行が無い・決まりに合わない・同じ元の行の下書きが
    2つある行が1つでもあれば、全部の問題を1つの SourcesError にして、ページを作らない。"""
    if not rows:
        return []
    if config_dir is None:
        raise SourcesError("短い言い方の行があるが、元の行（今の台帳）を読む config の場所が無い")
    bases = base_rows(config_dir)
    blocked = read_blocked(config_dir)
    out = []
    problems: list[str] = []
    seen: set[str] = set()
    for d in rows:
        kind, ref = str(d.get("kind", "")), str(d.get("ref_id", ""))
        sid = short_id(kind, ref)
        if sid in seen:  # 2枚のカードになり、両方を押すと後のほうが残る（M1）
            problems.append(f"{sid}：同じ元の行の短い言い方が2つある（1つにする）")
            continue
        seen.add(sid)
        base = bases.get(sid)
        base_sha = _short_base_sha(d, bases)
        v = {c: str(d.get(c) or "").strip() for c in SHORT_DRAFT_FIELDS}
        v.update(short_id=sid, status="draft", ref_sha=base_sha or "x")
        if found := short_problems(v, base=base, blocked=blocked):
            problems.append(f"{sid}：{'、'.join(found)}")
            continue
        out.append(
            {
                "k": short_key(d, base_sha),
                "kind": "short",
                "short_kind": kind,
                "id": sid,
                "theme": KIND_JA[kind],
                "base": [
                    {"label": label, "text": base.get(col, "")}
                    for label, col in _SHORT_BASE_SHOWN[kind]
                ],
                "say": v["say_ja"],
                "pop_point": v["pop_point_ja"],
                "limits_point": v["limits_point_ja"],
                "who": v["who_ja"],
                "url": v["source_url"],
                "source_where": v["source_where"],
                "evidence": v["evidence"],
                "check_note": str(d.get("check_note") or ""),
                "f": {c: v[c] for c in TEXT_FIELDS[kind]},
            }
        )
    if problems:
        raise SourcesError("短い言い方の下書きに問題があります：\n" + "\n".join(problems))
    return out


def _targets_text(d: dict[str, Any]) -> str:
    t = d.get("targets", "")
    return ";".join(str(x) for x in t) if isinstance(t, list) else str(t)


def _script_json(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def build_page(
    drafts: dict[str, Any],
    *,
    excerpt: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    items: list[dict[str, Any]] | None = None,
    renderings: Mapping[str, str] | None = None,
    config_dir: Path | None = None,
) -> str:
    html = TEMPLATE.read_text("utf-8")
    if ITEMS_MARK not in html or MADE_MARK not in html:
        raise ValueError(f"{TEMPLATE.name} に差し込む印がない")
    return html.replace(
        ITEMS_MARK,
        _script_json(
            items
            if items is not None
            else page_items(drafts, excerpt=excerpt, renderings=renderings, config_dir=config_dir)
        ),
    ).replace(MADE_MARK, _script_json(str(drafts.get("made", ""))))


# --- 台帳に書く -----------------------------------------------------------------


@dataclass
class MergeResult:
    stats_added: list[str] = field(default_factory=list)
    stats_removed: list[str] = field(default_factory=list)
    findings_added: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)  # 人が「違う」「使わない」を押した
    # 押したが、確かめが足りず入れなかった（理由つき）
    skipped: list[str] = field(default_factory=list)
    # 下書きに無いキー（下書きを直す前の押した跡）
    unknown: list[str] = field(default_factory=list)
    unchecked: int = 0  # まだ押していない行
    # 押していないので、AI が確かめた行として入れた（accept_rest のとき）
    stats_ai: list[str] = field(default_factory=list)
    findings_ai: list[str] = field(default_factory=list)
    series_added: list[str] = field(default_factory=list)
    series_ai: list[str] = field(default_factory=list)
    # 部分を足した・直した系列で、人の行（オーナーか任せた確かめ）を AI の行に戻した
    series_downgraded: list[str] = field(default_factory=list)
    # 部分を足した・直した下書きの label が台帳と違った（台帳の label のまま）
    series_label_kept: list[str] = field(default_factory=list)
    # 台帳の系列に「違う」が押されて、保留にした
    series_held: list[str] = field(default_factory=list)
    # そのうち、確かめ済みの行（オーナーか任せた確かめ）だったので、その確かめも外した
    # （AI の行にした。I2）
    series_unconfirmed: list[str] = field(default_factory=list)
    # 任せた確かめの統計・研究に「違う」が押されて、統計は保留に、研究は下書きに戻した（AI の行に
    # して、任せた確かめを外した。C1）
    stats_held: list[str] = field(default_factory=list)
    findings_reopened: list[str] = field(default_factory=list)
    # 押していない下書き（--accept-rest）で、台帳の行が確かめ済みの行（オーナーか任せた確かめ）
    # なので書き換えなかった（m4）
    series_owner_kept: list[str] = field(default_factory=list)
    # 人が確かめた系列で、つないだ境の「確かめた」に印が無かった（joins を外して入れた。R44）
    series_joins_dropped: list[str] = field(default_factory=list)
    # 人が確かめた系列で、どのつなぎもカードの数で使っていなかった（印が出ない。joins を外した）
    series_joins_unused: list[str] = field(default_factory=list)
    # 人が増え方に印を付けたが、つないだ境を外したので増え方が言えなくなった（入れなかった）
    series_trend_dropped: list[str] = field(default_factory=list)
    # 任せた確かめの「合っている」で、増え方も入れた統計・系列（stat_id・series_id。オーナーが見る）
    trend_delegated: list[str] = field(default_factory=list)
    # 人が「合っている」を押して senjin.csv に書いた先人の行
    senjin_added: list[str] = field(default_factory=list)
    # 人が「合っている」を押して short_lines.csv に書いた短い言い方の行（short_id）
    short_added: list[str] = field(default_factory=list)
    # 統計の replaces で元の行を外したので、使えなくなった短い言い方（short_id。行は消さない）
    short_orphaned: list[str] = field(default_factory=list)
    # 背景の事実（facts.csv）：「合っている」を押した行・押していない AI の行・「違う」で外した行
    facts_added: list[str] = field(default_factory=list)
    facts_ai: list[str] = field(default_factory=list)
    facts_removed: list[str] = field(default_factory=list)
    # あらすじ・人物の状況（story_cards.merge_story）：「合っている」で verified にした行・
    # 「違う」で draft に戻した行
    synopses_verified: list[str] = field(default_factory=list)
    synopses_back: list[str] = field(default_factory=list)
    scenes_verified: list[str] = field(default_factory=list)
    scenes_back: list[str] = field(default_factory=list)
    # 確かめた印を付けた的・押した結果を episode_checks.csv に足した回（この回の筋）
    targets_accepted: list[str] = field(default_factory=list)
    thesis_checked: list[str] = field(default_factory=list)


def _day(at: Any) -> str:
    try:
        return datetime.fromtimestamp(float(at) / 1000, TOKYO).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return date.today().isoformat()


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _themes(config_dir: Path) -> set[str]:
    path = config_dir / "themes.yaml"
    if not path.exists():
        return set()
    return set(yaml.safe_load(path.read_text("utf-8")).get("themes") or [])


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists():
        return [], []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def _csv_text(columns: list[str], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") or "" for c in columns})
    return buf.getvalue()


def _stat_row(
    d: dict[str, Any], c: dict[str, Any], *, from_lead: bool, by: str, day: str
) -> dict[str, str]:
    fix = c.get("entry" if from_lead else "fix") or {}
    row = {col: _text(d.get(col, "")) for col in STATS_COLUMNS}
    for col in LEAD_STAT if from_lead else STAT_FIX:
        if _text(fix.get(col)):
            row[col] = _text(fix[col])
    row["status"] = ""
    # 増え方は、人（オーナーか任せた確かめ）が「増え方も確かめた」に印を付けたときだけ（AI の行には
    # 書かない。CLAUDE.md「増え続けています」は、増え方をオーナーか任せた確かめが確かめた統計の
    # 隣だけ）
    if (
        from_lead
        or by not in CHECKERS
        or not (c.get("trend") and d.get("trend") in TRENDS and d.get("trend_note"))
    ):
        row["trend"] = row["trend_note"] = ""
    row["where"] = _text(d.get("where", "")) if not from_lead else "人が元のページで確かめた"
    row["checked_by"] = by
    row["checked_at"] = day
    row["note"] = _text(c.get("note", ""))[:200]
    return row


def _finding_row(
    d: dict[str, Any], c: dict[str, Any], *, kind: str, by: str, day: str, ai_day: str
) -> dict[str, str]:
    row = {col: _text(d.get(col, "")) for col in FINDING_COLUMNS}
    if kind == "paid_paper":
        row["finding_id"] = str(d.get("finding_id") or f"FN-{d['lead_id']}")
        row["themes"] = _text(d.get("themes") or d.get("theme"))
        row["license"] = "COPYRIGHTED"
        row["year"] = _text(d.get("year"))
        for col in LEAD_FINDING:
            if _text((c.get("entry") or {}).get(col)):
                row[col] = _text(c["entry"][col])
        if not row["replication"]:
            row["replication"] = "not_tested"
        # 研究の種類を選ばなければ、関係を調べた研究（手の種類なし）。的は下書きのまま
        if not row["use"]:
            row["use"] = "association"
    else:
        for col in FINDING_FIX:
            if _text((c.get("fix") or {}).get(col)):
                row[col] = _text(c["fix"][col])
    # オーナーか任せた確かめが本文で確かめた行は verified（AI の行は ai_checked）
    human = by in CHECKERS
    row.update(
        status="verified" if human else "ai_checked",
        verified_from="full_text",
        checked_by=by,
        checked_at=day,
        # 人が押したときは押した日。AI の行は、調べ役が Crossref と論文のページで見た日
        retraction_checked_at=day if human else ai_day,
        note=_text(c.get("note", ""))[:200] or row.get("note", ""),
    )
    return row


def _senjin_row(d: dict[str, Any], c: dict[str, Any], *, day: str) -> dict[str, str]:
    """senjin.csv の1行：人が「合っている」を押した行。行いの文は直した文があればそれ。
    checked_sha は直したあとの文の指紋。"""
    v = {col: _text(d.get(col, "")) for col in SENJIN_COLUMNS}
    v["targets"] = _text(_targets_text(d))
    if _text((c.get("fix") or {}).get("text_ja")):
        v["text_ja"] = _text(c["fix"]["text_ja"])
    targets = tuple(t.strip() for t in re.split(r"[;；]", v["targets"]) if t.strip())
    v["targets"] = ";".join(targets)
    v.update(
        status="verified",
        checked_by=CHECKER,
        checked_at=day,
        note=_text(c.get("note", ""))[:200] or v["note"],
    )
    s = Senjin(**{**v, "targets": targets})
    return {**v, "checked_sha": senjin_sha(s)}


def _senjin_text(config_dir: Path, new_rows: list[dict[str, str]]) -> str:
    """今の senjin.csv に新しい行を足した（同じ senjin_id は置き換え）全部を、read_senjin で確かめて
    から CSV の文字にする。1行でも決まりに合わなければ SourcesError（どの台帳も書かない）。"""
    cols, old = _read_csv(config_dir / SENJIN_FILE)
    if cols and tuple(cols) != SENJIN_COLUMNS:
        raise SourcesError(f"{SENJIN_FILE} の列が決まりと違うので書きません")
    old = [_strip_ids(r) for r in old]
    by_new = {r["senjin_id"]: r for r in new_rows}
    rows = [by_new.pop(r.get("senjin_id", ""), r) for r in old]
    rows += list(by_new.values())
    text = _csv_text(list(SENJIN_COLUMNS), rows)
    try:
        target_ids = [t.target_id for t in read_targets(config_dir).targets]
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            (trial / SENJIN_FILE).write_text(text, "utf-8")
            for name in ("canon.yaml", "blocked_keywords.yaml"):
                if (config_dir / name).exists():
                    shutil.copy(config_dir / name, trial / name)
            read_senjin(trial, target_ids=target_ids)
    except (SenjinError, TargetsError) as e:
        raise SourcesError(f"{SENJIN_FILE} に問題が出るので書きません：{e}") from e
    return text


def _short_rebased(
    by_key: dict[str, tuple[str, dict[str, Any]]],
    checks: dict[str, Any],
    bases: Mapping[str, dict[str, str]],
    res: MergeResult,
) -> None:
    """ページを作ったあとで元の行が変わった・無くなった短い言い方（R10）。

    押した結果の鍵は、文の部分が今の下書きと同じで、元の行の指紋の部分だけが違う。その結果は
    当てず（オーナーが見た元の行と違う）、知らない結果・押していない行には数えず、確かめ直しとして
    skipped に書く。
    """
    for key, (kind, d) in by_key.items():
        if kind != "short" or key in checks:
            continue
        head = f"{_short_text_key(d)}-"
        old = [k for k in res.unknown if k.startswith(head)]
        if not old:
            continue
        res.unknown = [k for k in res.unknown if k not in old]
        res.unchecked -= 1
        sid = short_id(str(d.get("kind", "")), str(d.get("ref_id", "")))
        if sid in bases:
            why = (
                "元の行が変わったので確かめ直す"
                "（ページを作ったあとで元の行が直された。ページを作り直して押し直す）"
            )
        else:
            why = (
                "元の行が今の台帳に無いので入れなかった"
                "（git pull で最新の台帳を取ってから、下書きとページを作り直す）"
            )
        res.skipped.append(f"{sid}：{why}")


def _short_orphaned(
    config_dir: Path, stats_removed: list[str], new_short: list[dict[str, str]]
) -> list[str]:
    """統計の replaces で外した行を元にしていた短い言い方（台帳の行とこの取り込みで書く行）。

    台帳の決まりでは読まずに、short_id の列だけを見る（短い言い方の台帳の問題で、統計の取り込みを
    止めない）。行は消さない（使えない行として残り、short todo に出る。R11）。
    """
    if not stats_removed:
        return []
    _, rows = _read_csv(config_dir / SHORT_FILE)
    have = {(r.get("short_id") or "").strip() for r in rows} | {r["short_id"] for r in new_short}
    return [sid for x in stats_removed if (sid := short_id("stat", x)) in have]


def _short_row(
    d: dict[str, Any], c: dict[str, Any], base: dict[str, str], *, day: str, by: str = CHECKER
) -> dict[str, str]:
    """short_lines.csv の1行：人が「合っている」を押した行（by は確かめた人。任せた確かめは
    DELEGATED_CHECKER）。直した文（fix）があればそれ。
    ref_sha は今の元の行から、checked_sha は直したあとの文から作る。"""
    kind = str(d.get("kind", "")).strip()
    v = {col: _text(d.get(col, "")) for col in SHORT_COLUMNS}
    fix = c.get("fix") or {}
    for col in TEXT_FIELDS.get(kind, ()):
        if col in fix and _text(fix[col]):
            v[col] = _text(fix[col])
    v.update(
        short_id=short_id(kind, v["ref_id"]),
        ref_sha=ref_sha_of(kind, base),
        status="verified",
        checked_by=by,
        checked_at=day,
        note=_text(c.get("note", ""))[:200],
    )
    return {**v, "checked_sha": short_sha(ShortLine(**{**v, "checked_sha": ""}))}


def _short_text(config_dir: Path, new_rows: list[dict[str, str]]) -> str:
    """今の short_lines.csv に新しい行を足した（同じ short_id は置き換え）全部を、台帳と同じ決まりで
    確かめてから CSV の文字にする。足す行は今の元の行に対して確かめる。
    1行でも決まりに合わなければ SourcesError（どの台帳も書かない）。"""
    try:
        old = read_short_lines(config_dir)
    except ShortLinesError as e:
        raise SourcesError(f"{SHORT_FILE} に問題があるので書きません：{e}") from e
    bases = base_rows(config_dir)
    blocked = read_blocked(config_dir)
    by_new = {r["short_id"]: r for r in new_rows}
    rows = [by_new.pop(s.short_id, asdict(s)) for s in old] + list(by_new.values())
    problems = []
    for r in new_rows:
        problems += [
            f"{r['short_id']}：{p}"
            for p in short_problems(r, base=bases.get(r["short_id"]), blocked=blocked)
        ]
    if problems:
        raise SourcesError(f"{SHORT_FILE} に問題が出るので書きません：" + "、".join(problems))
    return _csv_text(list(SHORT_COLUMNS), rows)


@dataclass
class ShortAccept:
    added: list[str] = field(default_factory=list)  # 台帳に書いた short_id
    kept: list[str] = field(default_factory=list)  # オーナーが確かめた今の行なので置き換えない


def accept_short(
    drafts: dict[str, Any], config_dir: Path, *, day: str, ids: list[str] | None = None
) -> ShortAccept:
    """オーナーが任せた確かめ（2026-12-09 オーナー「アは基本あなたの判断でおねがい」）：
    下書きの短い言い方を、Claude が元の文（先人は出典の本文も）と比べて確かめた行として
    short_lines.csv に書く（checked_by は DELEGATED_CHECKER）。確かめは書く前に Claude がする。

    ids を渡すとその行だけ（下書きに無い short_id は SourcesError）。下書きはページと同じ決まりで
    今の元の行に対して確かめ、1行でも合わなければ何も書かない。オーナーが確かめた今の行
    （元の行が変わっていない）は置き換えない（kept）。"""
    rows = list(normalize_drafts(drafts).get("short") or [])
    if ids is not None:
        have = {short_id(str(d.get("kind", "")), str(d.get("ref_id", ""))) for d in rows}
        if unknown := [i for i in ids if i not in have]:
            raise SourcesError(f"下書きに無い短い言い方：{'・'.join(unknown)}")
        rows = [
            d for d in rows if short_id(str(d.get("kind", "")), str(d.get("ref_id", ""))) in ids
        ]
    res = ShortAccept()
    if not rows:
        return res
    _short_items(rows, config_dir)  # 決まりに合わない・元の行が無い・重なりは、ここで全部止める
    bases = base_rows(config_dir)
    try:
        lines = {s.short_id: s for s in read_short_lines(config_dir)}
    except ShortLinesError as e:
        raise SourcesError(f"{SHORT_FILE} に問題があるので書きません：{e}") from e
    new: list[dict[str, str]] = []
    for d in rows:
        sid = short_id(str(d.get("kind", "")), str(d.get("ref_id", "")))
        old, base = lines.get(sid), bases[sid]
        if old is not None and old.owner_ok() and line_state(old, base) == "ok":
            res.kept.append(sid)
            continue
        new.append(_short_row(d, {}, base, day=day, by=DELEGATED_CHECKER))
    if new:
        _replace_all([(config_dir / SHORT_FILE, _short_text(config_dir, new))])
    res.added = [r["short_id"] for r in new]
    return res


def _series_cell(col: str, v: Any) -> str:
    """下書きの値を stat_series.csv の欄の文字にする（selector は JSON のまま）。"""
    if col == "themes" and isinstance(v, list):
        v = ";".join(str(x) for x in v)
    elif isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    return "" if v is None else _text(v) if col != "selector" else str(v)


def _joins_unticked(d: dict[str, Any], c: dict[str, Any]) -> bool:
    """つないだ境（joins）のある系列で、「つないだ境の根拠も読んで、同じ問いだと確かめた」に
    印が無い（人の行は joins を外して入れる。R44）。"""
    return bool(series_from_draft(d).joins) and not c.get("joins")


def _joins_used(d: dict[str, Any]) -> bool:
    """下書きの joins の1つでも、カードの数で区切りを消した（カードに印が出た）。"""
    return any(not why for _, why in join_status(series_from_draft(d), _points_of(d)))


def _trend_lost(d: dict[str, Any], c: dict[str, Any]) -> bool:
    """人が増え方に印を付けたが、印の無いつないだ境を外したので、増え方が言えなくなった。"""
    if not (c.get("trend") and _text(d.get("trend_note")) and _joins_unticked(d, c)):
        return False  # 増え方の印が出ない行（根拠が無い）は、印があっても増え方を書かない
    s, points = series_from_draft(d), _points_of(d)
    return verify_trend(s, points)[0] and not verify_trend(replace(s, joins=()), points)[0]


def _series_row(
    d: dict[str, Any], c: dict[str, Any], *, by: str, day: str, old: dict[str, str] | None
) -> dict[str, str]:
    """stat_series.csv の1行。人が確かめた行は、label の直しを当てたあとの check_sha を入れる。

    status は台帳の行のまま（保留の系列は、「合っている」でも保留のまま。L9）。
    note は台帳の note を残し、うしろに足す（人が押した行は押したときのメモ、無ければ下書きの
    note。AI の行は下書きの note）。オーナーの「違う」・保留の理由を消さない。同じ文は1回だけ
    （join_note。N2・M1）。
    つないだ境（joins）は、人の行では、つないだ境の「確かめた」に印があるときだけ残す（無ければ
    つながずに入れ、増え方と check_sha も joins を外したあとで決める）。AI の行は下書きのまま
    （R44）。選び方が台帳と same なら、selector は台帳の文字のまま（I1b）。
    人の行は、オーナー（HUMAN_CHECKER）と任せた確かめ（DELEGATED_CHECKER）の行。増え方は
    どちらの行にも、「増え方も確かめた」の印があり、数でも言えるときだけ書く。"""
    row = {col: _series_cell(col, d.get(col, "")) for col in SERIES_COLUMNS}
    if old is not None and d.get("selector_state") == "same":
        # 選び方が台帳と同じ（前後の空白などだけの違い）なら、台帳の文字のまま書く（check_sha を
        # 変えない。I1b）
        row["selector"] = str(old.get("selector") or "")
    fix = c.get("fix") or {}
    if _text(fix.get("label")):
        row["label"] = _text(fix["label"])
    human = by in CHECKERS
    if human and _joins_unticked(d, c):
        row["joins"] = ""
    s = series_from_draft(row)
    if not (
        by in CHECKERS
        and c.get("trend")
        and _text(row.get("trend_note"))  # 根拠の無い増え方は書かない（trend_offered と同じ）
        and verify_trend(s, _points_of(d))[0]
    ):
        for col in ("trend", "trend_from", "trend_to", "trend_note"):
            row[col] = ""
    row["status"] = str((old or {}).get("status") or "").strip()
    row["checked_by"], row["checked_at"] = by, day
    row["checked_sha"] = (
        check_sha(series_from_draft(row), _points_of(d), d.get("meta")) if human else ""
    )
    # note は足すだけ：台帳の note のうしろに、押したときのメモ（無ければ下書きの note）を足す
    new = _text(c.get("note", ""))[:200] or row.get("note", "")
    row["note"] = join_note((old or {}).get("note", ""), new)
    return row


# 部分を足した・直した下書き（growth）から台帳に取る欄（R28・R44・年ごとの注は §6.11）。ほかは
# 台帳の行のまま。note は置き換えず、台帳の note に足す（保留・「違う」の理由を残す。N2・join_note）
GROWTH_FROM_DRAFT = ("selector", "latest_known", "breaks", "joins", "year_notes", "where")


def _grown_row(
    prev: dict[str, str], d: dict[str, Any], *, day: str, points: list[Point]
) -> dict[str, str]:
    """growth の行：台帳の行に、下書きの selector・latest_known・breaks・joins・year_notes・where を
    当て、note を足す。

    label（オーナーが直した言い方）・themes・unit・survey・publisher・table_title・period_kind・
    url・status は台帳のまま。note は台帳の note のうしろに下書きの note を足す（N2）。
    selector は、台帳にある部分を台帳の文字のまま、足した部分と決まりで直せる所だけを下書きから
    （kept_selector。points は台帳のその系列の点。I1b）。
    増え方は外し、AI の行にする（数を取ってから確かめ直す）。"""
    row = {col: str(prev.get(col) or "") for col in SERIES_COLUMNS}
    for col in GROWTH_FROM_DRAFT:
        if col in d:
            row[col] = _series_cell(col, d[col])
    if "selector" in d:
        kept = kept_selector(
            "estat_file",
            series_from_draft(d).selector,
            series_from_draft(prev).selector,
            points=points,
        )
        row["selector"] = _series_cell("selector", kept)
    if "note" in d:
        row["note"] = join_note(row["note"], _series_cell("note", d["note"]))
    for col in ("trend", "trend_from", "trend_to", "trend_note"):
        row[col] = ""
    row["checked_by"], row["checked_at"], row["checked_sha"] = AI_CHECKER, day, ""
    return row


def _held_row(
    prev: dict[str, str], c: dict[str, Any], *, day: str, by: str = HUMAN_CHECKER
) -> dict[str, str]:
    """台帳の系列に「違う」が押された：保留にして、押した人（by。オーナーか任せた確かめ）の
    メモを足す。

    オーナーか任せた確かめが確かめた行なら、その確かめも外す（I2）：AI の行にして checked_sha と
    増え方を消す（保留を外しても、回で使う前にもう一度確かめる）。label・selector・breaks・joins
    などほかの欄はそのまま。"""
    row = dict(prev)
    row["status"] = "保留"
    if str(prev.get("checked_by") or "").strip() in CHECKERS:
        row["checked_by"], row["checked_at"], row["checked_sha"] = AI_CHECKER, day, ""
        for col in ("trend", "trend_from", "trend_to", "trend_note"):
            row[col] = ""
    # 区切りは「 ／ 」（M4）
    row["note"] = join_note(prev.get("note", ""), _ng_mark(c, day=day, by=by))
    return row


def _ng_mark(c: dict[str, Any], *, day: str, by: str) -> str:
    """「違う」を押した印：「{日} {押した人}が「違う」：{メモ}」（メモが無ければ「：」から後は
    無い）。"""
    note = _text(c.get("note", ""))[:200]
    return f"{day} {by}が「違う」" + (f"：{note}" if note else "")


def _held_stat_row(prev: dict[str, str], c: dict[str, Any], *, day: str, by: str) -> dict[str, str]:
    """台帳の任せた確かめの統計に「違う」が押された：保留にして、AI の行に戻す（C1）。

    増え方は消し（保留の行は増え方を言わない）、押した人（by）の印をメモに足す。ほかの欄は
    そのまま。オーナーが「合っている」を押し直せば、保留が外れてオーナーの行になる（_stat_row）。"""
    row = dict(prev)
    row.update(status="保留", checked_by=AI_CHECKER, checked_at=day, trend="", trend_note="")
    row["note"] = join_note(prev.get("note", ""), _ng_mark(c, day=day, by=by))
    return row


def _reopened_finding_row(
    prev: dict[str, str], c: dict[str, Any], *, day: str, by: str
) -> dict[str, str]:
    """台帳の任せた確かめの研究（verified）に「違う」が押された：下書き（draft）の AI の行に戻す
    （C1）。押した人（by）の印をメモに足す。ほかの欄はそのまま。"""
    row = dict(prev)
    row.update(status="draft", checked_by=AI_CHECKER, checked_at=day)
    row["note"] = _fit_note(prev.get("note", ""), _ng_mark(c, day=day, by=by))
    return row


def _fit_note(old: str, mark: str) -> str:
    """研究のメモ（NOTE_MAX 字まで）に印を足す。長すぎれば、印は残し前のメモを詰める（「…」）。

    印だけで NOTE_MAX を超えるときは、印の頭から NOTE_MAX 字。メモが長いせいで「違う」の
    取り込みが止まらないように。"""
    note = join_note(old, mark)
    if len(note) <= NOTE_MAX:
        return note
    mark = re.sub(r"\s+", " ", mark).strip()[:NOTE_MAX]
    room = NOTE_MAX - len(mark) - len(NOTE_JOIN) - 1
    old = re.sub(r"\s+", " ", str(old or "")).strip()
    return f"{old[:room]}…{NOTE_JOIN}{mark}" if room > 0 and old else mark


def _series_check(
    config_dir: Path,
    rows: list[dict[str, str]],
    point_rows: list[dict[str, str]],
    stats_rows: list[dict[str, str]],
    themes: set[str],
) -> None:
    metas: dict[str, dict] = {}
    for r in rows:
        sid = r.get("series_id", "").strip()
        if r.get("source_kind", "").strip() == "estat_api" and sid and sid not in metas:
            try:
                meta = load_meta(meta_dir_for(config_dir), sid)
            except SeriesError as e:
                raise SourcesError(f"{SERIES_FILE} に問題が出るので書きません：{e}") from e
            if meta is not None:
                metas[sid] = meta
    try:
        blocked = load_blocked_keywords(config_dir)
    except (OSError, KeyError, TypeError, AttributeError, yaml.YAMLError) as e:
        raise SourcesError(f"blocked_keywords.yaml を読めない（{type(e).__name__}）") from e
    problems = series_problems(
        rows,
        point_rows,
        themes=themes,
        legacy_ids={(r.get("stat_id") or "").strip() for r in stats_rows},
        blocked=blocked,
        metas=metas,
    )
    if problems:
        raise SourcesError(f"{SERIES_FILE} に問題が出るので書きません：" + "、".join(problems))


def _replace_all(writes: list[tuple[Path, str]]) -> None:
    """台帳を書く：先に全部を一時ファイル（同じ場所の .tmp）に書き、そのあと1つずつ置き換える。

    一時ファイルを書いている途中で止まれば、どの台帳も前のまま（L10）。"""
    done: list[tuple[Path, Path]] = []
    try:
        for path, text in writes:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8", newline="")
            done.append((tmp, path))
        for tmp, path in done:
            os.replace(tmp, path)
    finally:
        for tmp, _ in done:
            tmp.unlink(missing_ok=True)


LEAD_SKIP = "民間の調査・有料の論文はオーナーが確かめる"
EVIDENCE_SKIP = "民間の調査の文は写さない（evidence を空にする）"
SHORT_SKIP = "短い言い方・先人は任せた確かめでは入れない"
OWNER_SKIP = "オーナーが確かめた行は書き換えない"
HELD_SKIP = "保留・下書きに戻った行は任せた確かめでは入れない（オーナーが確かめる）"
FIX_SKIP = "任せた確かめでは直さない（違うを押し、下書きを直してから確かめ直す）"
_LEDGER_ID = {"stat": "stat_id", "finding": "finding_id", "series": "series_id"}


def _checked_by(r: Mapping[str, Any]) -> str:
    return str(r.get("checked_by") or "").strip()


def _delegated_refusal(
    kind: str,
    d: Mapping[str, Any],
    owner: Mapping[str, set[str]],
    held: Mapping[str, set[str]],
    publishers: Publishers | None = None,
) -> str:
    """任せた確かめ（DELEGATED_CHECKER）の「合っている」「違う」を断るわけ（入れてよければ ""）。

    順に：民間の調査・有料の論文（lead）、短い言い方・先人、オーナーの行（owner は種類ごとの
    オーナーの行の ID。確かめが外れたオーナーの系列も）、保留・下書きに戻った行（held は種類ごとの
    台帳の行の ID：保留の統計・系列と、draft の研究。M3）、本文を読めない研究（CC BY・CC0 でない。
    有料の論文と同じくオーナー）。増え方のある行は断らない（押しに増え方の印があるときだけ増え方を書く）。"""
    if kind in ("private_survey", "paid_paper"):
        return LEAD_SKIP
    if kind == "stat" and publishers and publishers.private(d.get("url", "")):
        return LEAD_SKIP
    if kind in ("short", "senjin"):
        return SHORT_SKIP
    col = _LEDGER_ID.get(kind)
    ident = str(d.get(col) or "").strip() if col else ""
    if ident and ident in owner.get(kind, set()):
        return OWNER_SKIP
    if ident and ident in held.get(kind, set()):
        return HELD_SKIP
    if kind == "finding" and d.get("license") not in OPEN_LICENSES:
        return LEAD_SKIP
    return ""


def _private_refusal(
    d: Mapping[str, Any], c: Mapping[str, Any] | None, publishers: Publishers | None
) -> str:
    """統計の下書きのうち、民間の調査を台帳に入れないわけ（よければ ""）。

    商用で使えると確かめた発行元だけ（2026-12-22 オーナー）。文は写さない（D-035）。オーナーが
    カードで調査の名前を直したときは、直した名前で見る。"""
    if publishers is None or not publishers.private(d.get("url", "")):
        return ""
    if _text(d.get("evidence")):
        return EVIDENCE_SKIP
    fix = (c or {}).get("fix") or {}
    survey = _text(fix.get("survey")) or d.get("survey", "")
    return publishers.refusal({**d, "survey": survey}, by_claude=True)


def _own_edits(d: Mapping[str, Any], c: Mapping[str, Any]) -> bool:
    """押した結果の直し（fix・entry）に、カード（下書き）と違う文があるか（空の欄と、下書きと
    同じ文は直しではない。_text で比べる。I2）。"""
    for part in ("fix", "entry"):
        edits = c.get(part)
        if not isinstance(edits, Mapping):
            continue
        for col, value in edits.items():
            if _text(value) and _text(value) != _text(d.get(col)):
                return True
    return False


def merge_checks(
    drafts: dict[str, Any],
    checks: dict[str, Any],
    config_dir: Path,
    *,
    accept_rest: bool = False,
    checker: str = HUMAN_CHECKER,
) -> MergeResult:
    """押した結果を、stats.csv・findings.csv・stat_series.csv（統計の系列）・senjin.csv（先人）・
    short_lines.csv（短い言い方）・facts.csv（背景の事実）・synopses.csv・scenes.csv（あらすじ・
    人物の状況）・coping_targets.yaml（的）・episode_checks.csv（この回の筋）に書く。

    checker は押した人：オーナー（HUMAN_CHECKER）か、オーナーが任せた Claude（DELEGATED_CHECKER。
    2026-12-10 オーナー。独立した Opus の確かめ）。任せた確かめで入れるのは、事実・あらすじ・
    人物の状況・的・この回の筋と、統計・統計の系列・CC BY の研究（2026-12-11 オーナー）。
    オーナーの行は書き換えない（skipped「{ID}：オーナーが確かめた行は書き換えない」。確かめが
    外れたオーナーの系列も）。民間の調査・有料の論文・短い言い方・
    先人の押しと、保留・下書きに戻った行（台帳の保留の統計・系列と draft の研究）の押しは入れない
    （_delegated_refusal の文を skipped に）。任せた確かめの「合っている」にも
    オーナーと同じ印が要り（研究は read・retr、系列のつないだ境は joins、増え方は trend）、
    増え方は印があり、コードが出したときだけ書く。
    任せた確かめの「合っている」は、自分の直し（fix・entry にカードと違う文）を入れない
    （FIX_SKIP）。
    オーナーの統計を replaces で外す任せた確かめの「合っている」も入れない（OWNER_SKIP）。
    任せた確かめは accept_rest と一緒に使えない（SourcesError）。

    - 人が「合っている」「入れる」を押した行：人が確かめた行（checked_by は押した人・verified）
    - accept_rest のとき、統計と CC BY の研究と統計の系列で押していない行：AI が確かめた行
      （checked_by AI・ai_checked）。台本で使えるが、回で使ったら承認の前にオーナーか任せた
      確かめが確かめる。
      民間の調査と有料の論文は人が数字や一文を書くまで入れない
    - 「違う」「使わない」を押した行は入れない
    - 人（オーナーか任せた確かめ）が確かめた行を、AI が確かめた行で上書きしない。ただし統計の
      系列で部分を足した・直した下書き（growth）は、accept_rest のとき人の行も AI の行に戻して
      入れる（series_downgraded。人は前の部分の数だけを確かめたので）。growth で下書きから
      取るのは selector・latest_known・breaks・joins・year_notes・where だけ（label などは台帳の
      まま。R28）
    - つないだ境（joins。R44）：人が「合っている」を押した系列は、つないだ境の「確かめた」にも
      印があるときだけ joins を残す。印が無ければ joins を外して入れる（series_joins_dropped。
      どのつなぎもカードの数で使っていなかった系列は、印が出ないので series_joins_unused）。
      増え方と check_sha も外したあとで決める。増え方に印があったのに、外したので言えなく
      なった系列は series_trend_dropped。AI の行（accept_rest）は下書きの joins のまま
    - note は足すだけ（台帳の note を残し、まだ無い文をうしろに「 ／ 」で足す。join_note）：
      AI の行は下書きの note、オーナーが押した行は押したときのメモ（無ければ下書きの note）。
      オーナーの「違う」・保留の理由を消さない（N2・M1）
    - 台帳にあって数のある API の系列は、調査名・作成機関・表の題を台帳のまま書く。単位も、
      点に e-Stat の単位があれば台帳のまま（stats fetch が写した言葉。with_series_data。N1・I1）
    - 統計の系列の選び方が台帳と違う・台帳より古い・selector がまだ無い・オブジェクトでない
      下書きと、部分がほかの部分と重なる下書き、どこかの欄に appId（e-Stat の API の URL）が
      入った下書きは入れない（理由を skipped に。S3）
    - 台帳にある系列のカード（数が出ていたもの）に「違う」が押されたら、その行を保留にする
      （series_held。メモは押した人の言葉を足す。確かめ済みの行は、その確かめも外す。
      series_unconfirmed）
    - 台帳の任せた確かめの統計に「違う」（オーナーか任せた確かめ）が押されたら、その行を保留の
      AI の行にする（stats_held）。台帳の任せた確かめの研究（verified）は、下書き（draft）の AI の
      行に戻す（findings_reopened）。どちらもメモに押した人の印を足し、ほかの欄はそのまま（C1）。
      オーナーの行と AI の行の「違う」は、今までどおり何も書かない
    - どれかの台帳が決まりに合わなくなるなら、どれも書かずに止める（SourcesError）。
      書くときは書く台帳を全部一時ファイルに書いてから置き換える
    - 統計の下書きの replaces に書いた古い行（転載サイトを出典にした行など）は、置き換える行を
      入れたときに外す。外した行を元にしていた短い言い方は消さずに short_orphaned で知らせる
      （元の行が無いので使えない。R11）
    - 短い言い方（short_lines.csv）は、オーナーが「合っている」を押し、元の文と比べた印
      （昔の人は出典の本文の印も）がある行だけを入れる（accept_rest でも入れない）。押した結果の
      鍵はページを作ったときの元の行の指紋を含むので、そのあとで元の行が変わった・無くなった行は
      入れず、確かめ直しとして skipped に書く（R10）
    - 背景の事実（facts.csv・fact_sources.csv。fact_cards.merge_facts）は、「合っている」に資料を
      開いて確かめた印（read）があるときだけオーナーの行にする。accept_rest のとき押していない
      下書きは AI の行（checked_by AI。台帳の人の行は書き換えない）。「違う」は台帳から外す
    - ID と種類（series_id・stat_id・finding_id・lead_id・source_kind・period_kind）は、
      下書きでも台帳でも、前後の空白を取った値で照らし、書く（R26）
    - あらすじ・人物の状況・的・この回の筋（story_cards.merge_story）は、押した行だけを書く。的の
      印は、ほかの台帳を書いたあとで accept_targets が付ける（付けられるかは先に試す）
    """
    if checker not in CHECKERS:
        raise SourcesError(f"確かめた人は {HUMAN_CHECKER} か {DELEGATED_CHECKER}（{checker}）")
    if accept_rest and checker != HUMAN_CHECKER:
        # 押していない行を AI の行として入れるのは、オーナーの取り込みだけ（CLI も断る）
        raise SourcesError(f"任せた確かめ（{checker}）は accept_rest と一緒に使えない")
    from koten.sources.story_cards import STORY_KINDS, merge_story, story_by_key

    res = MergeResult()
    drafts = with_series_data(normalize_drafts(drafts), config_dir)
    try:
        publishers = load_publishers(config_dir)
    except PublisherError as e:
        raise SourcesError(str(e)) from e
    themes = _themes(config_dir)
    ai_day = str(drafts.get("made") or date.today().isoformat())
    by_key: dict[str, tuple[str, dict[str, Any]]] = {}
    for d in drafts["stats"]:
        by_key[stat_key(d)] = ("stat", d)
    for d in drafts["findings"]:
        by_key[finding_key(d)] = ("finding", d)
    for d in drafts["leads"]:
        by_key[lead_key(d)] = (d.get("kind", ""), d)
    for d in drafts["series"]:
        by_key[series_key(d)] = ("series", d)
    for d in drafts.get("senjin") or []:
        by_key[senjin_key(d)] = ("senjin", d)
    short_bases = base_rows(config_dir) if drafts.get("short") else {}
    for d in drafts.get("short") or []:
        by_key[short_key(d, _short_base_sha(d, short_bases))] = ("short", d)
    for d in drafts.get("facts") or []:
        by_key[fact_key(d)] = ("fact", d)
    by_key.update(story_by_key(drafts))
    res.unknown = [k for k in checks if k not in by_key]
    res.unchecked = sum(1 for k in by_key if k not in checks)
    _short_rebased(by_key, checks, short_bases, res)

    stats_path = config_dir / "stats.csv"
    cols, old = _read_csv(stats_path)
    old = [_strip_ids(r) for r in old]
    find_path = config_dir / "findings.csv"
    fcols, fold = _read_csv(find_path)
    fold = [_strip_ids(r) for r in fold]
    if fcols and fcols != FINDING_COLUMNS:
        raise SourcesError(f"{find_path.name} の列が決まりと違うので書きません")
    # 確かめ済みの行（オーナーか任せた確かめ）：押していない下書き（accept_rest）・growth・
    # 「違う」で守る・外す。owner はオーナーの行だけ：任せた確かめの押しでは書き換えない
    human_stats = {r["stat_id"] for r in old if _checked_by(r) in CHECKERS}
    human_findings = {
        r["finding_id"] for r in fold if (r.get("status") or "").strip() == "verified"
    }
    old_series = [_strip_ids(r) for r in read_series_rows(config_dir)]
    human_series = {r["series_id"] for r in old_series if _checked_by(r) in CHECKERS}
    owner = {
        "stat": {r["stat_id"] for r in old if _checked_by(r) == HUMAN_CHECKER},
        "finding": {
            r["finding_id"]
            for r in fold
            if (r.get("status") or "").strip() == "verified" and _checked_by(r) == HUMAN_CHECKER
        },
        # 数が変わって確かめが外れた（sha が違う）オーナーの行も、オーナーの行
        "series": {r["series_id"] for r in old_series if _checked_by(r) == HUMAN_CHECKER},
    }
    # 保留・下書きに戻った行：任せた確かめでは押さない（M3）
    held = {
        "stat": {r["stat_id"] for r in old if (r.get("status") or "").strip() == "保留"},
        "finding": {r["finding_id"] for r in fold if (r.get("status") or "").strip() == "draft"},
        "series": {r["series_id"] for r in old_series if (r.get("status") or "").strip() == "保留"},
    }
    # 任せた確かめの行：「違う」で統計は保留、研究は下書きに戻す（C1）
    ledger_stats = {r["stat_id"]: r for r in old if _checked_by(r) == DELEGATED_CHECKER}
    ledger_finds = {
        r["finding_id"]: r
        for r in fold
        if (r.get("status") or "").strip() == "verified" and _checked_by(r) == DELEGATED_CHECKER
    }
    held_stats: dict[str, dict[str, str]] = {}
    reopened: dict[str, dict[str, str]] = {}
    new_series: list[dict[str, str]] = []
    point_rows = read_point_rows(config_dir)

    new_stats: list[dict[str, str]] = []
    new_findings: list[dict[str, str]] = []
    new_senjin: list[dict[str, str]] = []
    new_short: list[dict[str, str]] = []
    removes: set[str] = set()
    ledger_series = {r["series_id"]: r for r in old_series}
    for key, (kind, d) in by_key.items():
        c = checks.get(key)
        name = (
            d.get("stat_id")
            or d.get("finding_id")
            or d.get("lead_id")
            or d.get("series_id")
            or d.get("senjin_id")
            or d.get("fact_id")
            or (
                short_id(str(d.get("kind", "")).strip(), str(d.get("ref_id", "")).strip())
                if kind == "short"
                else None
            )
            or key
        )
        if kind == "fact" or kind in STORY_KINDS:  # 下の merge_facts・merge_story がまとめて決める
            continue
        if kind == "series" and (leak := app_id_note(d)):
            # 下書きの欄に appId：押した結果があっても、その系列は何も書かない（値は出さない。S3）
            res.skipped.append(leak)
            continue
        if checker != HUMAN_CHECKER and isinstance(c, dict) and c.get("v") in ("ok", "ng"):
            # 任せた確かめ（独立した Opus）：断る押しは何も書かない。ほかはオーナーと同じ道で、
            # 押した人を checker にして書く
            if why := _delegated_refusal(kind, d, owner, held, publishers):
                res.skipped.append(f"{name}：{why}")
                continue
            if c.get("v") == "ok" and _own_edits(d, c):
                # 自分で直した文を自分で確かめたことにしない（I2。「違う」は直しを当てない）
                res.skipped.append(f"{name}：{FIX_SKIP}")
                continue
            rep = str(d.get("replaces") or "").strip() if kind == "stat" else ""
            if c.get("v") == "ok" and rep and rep in owner["stat"]:
                # replaces でオーナーの統計を外さない（T2-a）
                res.skipped.append(f"{name}：{OWNER_SKIP}（置き換える元の {rep}）")
                continue
        ng = isinstance(c, dict) and c.get("v") == "ng"
        if kind == "stat" and not ng and (why := _private_refusal(d, c, publishers)):
            res.skipped.append(f"{name}：{why}")
            continue
        state = d.get("selector_state") if kind == "series" else None
        if state in _REFUSED_STATES and not ng:
            # 台帳の行の選び方は変えない（AI の行も人の行も）。行も数もそのまま
            res.skipped.append(f"{name}：{_selector_note(d)}")
            continue
        if kind == "series" and d.get("selector_overlap") and not ng:
            # 部分がほかの部分と重なる（R27）。行も数もそのまま
            res.skipped.append(f"{name}：{_selector_note(d)}")
            continue
        if state == "growth" and not ng:
            if not accept_rest:
                res.skipped.append(f"{name}：{SELECTOR_GROWTH_SKIP}")
                continue
            # 部分を足した・直した行は AI の行（人の行も AI に戻す）。数はそのまま。
            # 下書きから取るのは選び方などだけ。label（オーナーが直した言い方）は台帳のまま
            sid = d["series_id"]
            prev = ledger_series.get(sid) or {}
            if sid in human_series:
                res.series_downgraded.append(sid)
            if "label" in d and _text(d.get("label")) != _text(prev.get("label")):
                res.series_label_kept.append(sid)
            pts = parse_points([r for r in point_rows if r.get("series_id", "").strip() == sid])
            new_series.append(_grown_row(prev, d, day=ai_day, points=pts))
            res.series_ai.append(sid)
            continue
        if kind == "series" and isinstance(c, dict) and c.get("v") == "ok" and not _has_numbers(d):
            # 数が無い系列の「合っている」は押していないのと同じ（数が入ると鍵も変わる）
            res.skipped.append(
                f"{name}：数がまだ無いので、人の確かめには入れなかった（Mac で uv run koten "
                "stats fetch のあと、数が入ってから確かめる）"
                + ("" if accept_rest else "。AI の行として入れるなら --accept-rest で取り込む")
            )
            c = None
        if not isinstance(c, dict) or c.get("v") not in ("ok", "ng"):
            if not accept_rest or kind not in ("stat", "finding", "series"):
                continue
            if kind == "series":
                if d["series_id"] in human_series:
                    # オーナーの行は、押していない下書きでは書き換えない。それを言う（m4）
                    res.series_owner_kept.append(d["series_id"])
                    continue
                # 数がまだ無くても AI の行として入れる（koten stats fetch は台帳の系列だけ取る）
                new_series.append(
                    _series_row(
                        d, {}, by=AI_CHECKER, day=ai_day, old=ledger_series.get(d["series_id"])
                    )
                )
                res.series_ai.append(d["series_id"])
                continue
            if kind == "stat" and d["stat_id"] in human_stats:
                continue
            if kind == "finding" and d["finding_id"] in human_findings:
                continue
            if kind == "finding" and d.get("license") not in OPEN_LICENSES:
                continue
            if kind == "stat":
                new_stats.append(_stat_row(d, {}, from_lead=False, by=AI_CHECKER, day=ai_day))
                res.stats_ai.append(d["stat_id"])
                if d.get("replaces"):
                    removes.add(str(d["replaces"]).strip())
            else:
                new_findings.append(
                    _finding_row(d, {}, kind=kind, by=AI_CHECKER, day=ai_day, ai_day=ai_day)
                )
                res.findings_ai.append(d["finding_id"])
            continue
        if c.get("v") == "ng":
            res.rejected.append(name)
            sid = d.get("series_id")
            ng_day = _day(c.get("at"))
            stat_id = str(d.get("stat_id") or "").strip() if kind == "stat" else ""
            find_id = str(d.get("finding_id") or "").strip() if kind == "finding" else ""
            if kind == "series" and state == "same" and sid in ledger_series:
                # 台帳の系列のカード（台帳の数が出ていた）に「違う」：使わず・取らない（L9）
                new_series.append(_held_row(ledger_series[sid], c, day=ng_day, by=checker))
                res.series_held.append(sid)
                if sid in human_series:
                    res.series_unconfirmed.append(sid)
            elif stat_id in ledger_stats:
                # 任せた確かめの統計に「違う」：保留の AI の行にする（C1）
                held_stats[stat_id] = _held_stat_row(
                    ledger_stats[stat_id], c, day=ng_day, by=checker
                )
                res.stats_held.append(stat_id)
            elif find_id in ledger_finds:
                # 任せた確かめの研究に「違う」：下書きの AI の行に戻す（C1）
                reopened[find_id] = _reopened_finding_row(
                    ledger_finds[find_id], c, day=ng_day, by=checker
                )
                res.findings_reopened.append(find_id)
            continue
        day = _day(c.get("at"))
        if kind == "series":
            new_series.append(
                _series_row(d, c, by=checker, day=day, old=ledger_series.get(d["series_id"]))
            )
            if _joins_unticked(d, c):  # つないだ境は外して入れた（R44）
                # どのつなぎも使っていなければ、カードに印は出なかった（別に知らせる）
                lost = res.series_joins_dropped if _joins_used(d) else res.series_joins_unused
                lost.append(d["series_id"])
            if _trend_lost(d, c):
                res.series_trend_dropped.append(d["series_id"])
            if checker == DELEGATED_CHECKER and new_series[-1].get("trend"):
                res.trend_delegated.append(d["series_id"])
        elif kind == "stat":
            new_stats.append(_stat_row(d, c, from_lead=False, by=checker, day=day))
            if checker == DELEGATED_CHECKER and new_stats[-1].get("trend"):
                res.trend_delegated.append(d["stat_id"])
            if d.get("replaces"):
                removes.add(str(d["replaces"]).strip())
        elif kind == "private_survey":
            entry = c.get("entry") or {}
            if not c.get("terms"):
                res.skipped.append(f"{name}：引用の決まりを読んだ印が無い")
                continue
            if not (_text(entry.get("label")) and re.search(r"\d", _text(entry.get("value")))):
                res.skipped.append(f"{name}：何の数字か（label）と数字（value）が要る")
                continue
            url = _text(entry.get("url")) or d.get("url", "")
            named = {"url": url, "survey": entry.get("survey") or d.get("survey", "")}
            if publishers and (why := publishers.refusal(named)):
                res.skipped.append(f"{name}：{why}")
                continue
            sid = str(d.get("stat_id") or "").strip() or f"priv_{d['lead_id']}"
            if not ASCII_ID.match(sid):
                raise SourcesError(f"{name}：stat_id は英小文字・数字・_ で（{sid}）")
            new_stats.append(
                _stat_row(
                    {**d, "stat_id": sid, "theme": d.get("theme", ""), "url": d.get("url", "")},
                    c,
                    from_lead=True,
                    by=CHECKER,
                    day=day,
                )
            )
        elif kind == "short":
            sk = str(d.get("kind", "")).strip()
            if not c.get("cmp"):
                res.skipped.append(f"{name}：元の文と比べて確かめた印が要る")
                continue
            if sk == "senjin" and not c.get("read"):
                res.skipped.append(f"{name}：出典の本文で確かめた印が要る")
                continue
            if (base := short_bases.get(name)) is None:
                raise SourcesError(f"{name}：元の行が今の台帳に無いので書きません")
            new_short.append(_short_row(d, c, base, day=day))
        elif kind == "senjin":
            if not c.get("read"):
                res.skipped.append(f"{name}：出典の本文で確かめた印が要る")
                continue
            new_senjin.append(_senjin_row(d, c, day=day))
        elif kind in ("finding", "paid_paper"):
            if not (c.get("read") and c.get("retr")):
                res.skipped.append(f"{name}：本文の結果の節と、取り下げ・訂正を確かめた印が要る")
                continue
            new_findings.append(_finding_row(d, c, kind=kind, by=checker, day=day, ai_day=ai_day))
    for r in new_stats:
        if themes and r["theme"] not in themes:
            raise SourcesError(f"{r['stat_id']}：themes.yaml に無いテーマ（{r['theme']}）")
    for r in new_findings:
        if r["design"] not in DESIGNS or r["effect_ja"] not in EFFECTS:
            raise SourcesError(f"{r['finding_id']}：design・effect_ja が決まりの言葉でない")
        if r["replication"] not in REPLICATION:
            raise SourcesError(f"{r['finding_id']}：replication が決まりの言葉でない")
        if r["use"] not in USES or r["approach"] not in APPROACHES:
            raise SourcesError(f"{r['finding_id']}：use・approach が決まりの言葉でない")
        if not TARGET_KEY.match(r["target"]):
            raise SourcesError(f"{r['finding_id']}：target が的の鍵の形でない（{r['target']}）")

    columns = [*cols, *(c for c in STATS_FILE_COLUMNS if c not in cols)]
    added = {r["stat_id"] for r in new_stats}
    kept = []
    for r in old:
        if r.get("stat_id") in added:
            continue
        if r.get("stat_id") in removes:
            res.stats_removed.append(r["stat_id"])
            continue
        kept.append(held_stats.get(r.get("stat_id", ""), r))  # 保留にした行は同じ場所で
    stats_rows = kept + new_stats
    write_stats = bool(new_stats or res.stats_removed or held_stats)
    # 書かない台帳は確かめない（短い言い方だけの取り込みが、ほかの台帳の古い問題で止まらないように）
    if write_stats and (problems := stats_problems(stats_rows)):
        raise SourcesError("stats.csv に問題が出るので書きません：" + "、".join(problems))

    # 同じ series_id の行は同じ場所で入れ替える（並びを変えない）
    by_new = {r["series_id"]: r for r in new_series}
    series_rows = [by_new.pop(r.get("series_id"), r) for r in old_series]
    series_rows += list(by_new.values())
    if series_rows and (
        new_series or new_stats
    ):  # stats だけの取り込みでも、stat_id と series_id がぶつかるのを見る
        _series_check(config_dir, series_rows, point_rows, stats_rows, themes)

    fadded = {r["finding_id"] for r in new_findings}
    find_rows = [
        reopened.get(r.get("finding_id", ""), r)  # 下書きに戻した行は同じ場所で
        for r in fold
        if r.get("finding_id") not in fadded
    ] + new_findings
    find_text = _csv_text(FINDING_COLUMNS, find_rows)
    write_findings = bool(new_findings or reopened)

    # findings.csv は、書く前に決まり（koten findings build と同じ）で読めるかを確かめる
    if write_findings:
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            (trial / "findings.csv").write_text(find_text, "utf-8")
            # 臨床の研究の除外は、除外カテゴリの言葉も見る（koten findings build と同じ）
            for name in ("themes.yaml", "blocked_keywords.yaml"):
                if (config_dir / name).exists():
                    shutil.copy(config_dir / name, trial / name)
            try:
                read_findings(trial)
            except FindingsError as e:
                raise SourcesError(f"findings.csv に問題が出るので書きません：{e}") from e

    senjin_text = _senjin_text(config_dir, new_senjin) if new_senjin else ""

    short_text = _short_text(config_dir, new_short) if new_short else ""
    res.short_orphaned = _short_orphaned(config_dir, res.stats_removed, new_short)

    from koten.sources.fact_cards import merge_facts

    today = date.today().isoformat()
    writes: list[tuple[Path, str]] = merge_facts(
        {k: d for k, (kind, d) in by_key.items() if kind == "fact"},
        checks,
        config_dir,
        accept_rest=accept_rest,
        day=today,
        ai_day=ai_day,
        res=res,
        checker=checker,
    )
    story_writes, target_ids = merge_story(
        {k: v for k, v in by_key.items() if v[0] in STORY_KINDS},
        checks,
        config_dir,
        day=today,
        res=res,
        checker=checker,
    )
    writes += story_writes
    if new_short:
        writes.append((config_dir / SHORT_FILE, short_text))
    if new_senjin:
        writes.append((config_dir / SENJIN_FILE, senjin_text))
    if write_stats:
        writes.append((stats_path, _csv_text(columns, stats_rows)))
    if write_findings:
        writes.append((find_path, find_text))
    if new_series:
        writes.append((config_dir / SERIES_FILE, _csv_text(SERIES_COLUMNS, series_rows)))
    _replace_all(writes)
    if target_ids:  # 付けられるかは merge_story が一時フォルダで試した
        try:
            accept_targets(config_dir, target_ids, day=today, checker=checker)
        except TargetsError as e:
            raise SourcesError(f"的の印を付けられない（ほかの台帳は書いた）：{e}") from e
        res.targets_accepted = target_ids
    ai_series, held = set(res.series_ai), set(res.series_held)
    res.series_added = [
        r["series_id"] for r in new_series if r["series_id"] not in ai_series | held
    ]
    res.senjin_added = [r["senjin_id"] for r in new_senjin]
    res.short_added = [r["short_id"] for r in new_short]
    ai_stats, ai_findings = set(res.stats_ai), set(res.findings_ai)
    res.stats_added = [r["stat_id"] for r in new_stats if r["stat_id"] not in ai_stats]
    res.findings_added = [
        r["finding_id"] for r in new_findings if r["finding_id"] not in ai_findings
    ]
    return res


# --- 回で使った行だけを確かめる -----------------------------------------------------

DRAFTS_GLOB = "docs/research/*-source-drafts.json"


def collect_drafts(paths: list[Path]) -> dict[str, Any]:
    """下書きのファイルをまとめる。同じ ID は後のファイルを使う（ファイル名の日付の順に渡す）。"""
    out: dict[str, Any] = {
        "made": "",
        "stats": {},
        "findings": {},
        "leads": {},
        "series": {},
        "senjin": {},
        "short": {},
        "facts": {},
    }
    for path in paths:
        d = read_drafts(path)
        out["made"] = str(d.get("made") or out["made"])
        for part, idk in (
            ("stats", "stat_id"),
            ("findings", "finding_id"),
            ("leads", "lead_id"),
            ("series", "series_id"),
            ("senjin", "senjin_id"),
            ("short", ""),
            ("facts", "fact_id"),
        ):
            for x in d[part]:
                x = _strip_ids(x)
                if part == "short":  # 短い言い方の行には ID の列が無い。kind:ref_id が ID
                    out[part][short_id(str(x.get("kind", "")), str(x.get("ref_id", "")))] = x
                else:
                    out[part][x[idk]] = x
    return {**out, **{part: list(out[part].values()) for part in out if part != "made"}}


TREND_FIELDS = ("trend", "trend_from", "trend_to", "trend_note")


def _series_decided(d: dict[str, Any]) -> bool:
    """todo を書いたあとで決まった系列（with_series_data の項目）：今の中身（check_sha）で
    オーナーか任せた確かめが済んだ行（db の owner_ok と同じ決まり）と、「違う」で保留にした行
    （台本で使えない。保留を外せば、次の sources todo にまた出る）。"""
    if d.get("ledger_status") == "保留":
        return True
    s = series_from_draft(d)
    return owner_ok(s, check_sha(s, _points_of(d), d.get("meta")))


def todo_drafts(
    drafts: dict[str, Any],
    todo: dict[str, Any],
    config_dir: Path,
    *,
    undecided_only: bool = False,
    pressed: Collection[str] | None = None,
) -> dict[str, Any]:
    """回で使った、人がまだ確かめていない行だけのページの材料。

    あらすじ・人物の状況・的・この回の筋（todo の synopses・scenes・targets・thesis）は、
    story_cards.story_todo_parts が今の台帳の文で作る（部分の名前は todo と同じ）。
    undecided_only（sources page --todo）：todo を書いたあとで決まった行（任せた確かめのあとなど）は
    入れない。事実・あらすじ・人物の状況・的・この回の筋と、統計（台帳の行がオーナーか任せた確かめ
    の行）・研究（verified）・系列（今の中身でオーナーか任せた確かめが済んだ行と、保留にした行。
    _series_decided）。確かめが外れたオーナーの系列は出す。短い言い方・先人は今までどおり。
    押した結果を書くとき（merge）は既定の False（決まった行も照らす）。
    pressed（merge のとき。押した結果の鍵）：台帳から外れた事実（任せた確かめの「違う」）は、
    押していなければ入れずに進む。押していれば「台帳に無い事実」で止める（fact_todo_rows）。

    文と数字は今の台帳（動画で言っている形）、元の資料の場所・該当箇所は下書きから取る。
    下書きに無い行（人が台帳に直に書いた行）も、台帳の文と URL で出す。系列の項目には、todo の
    keys のその系列の記号（回で読んだ記号）を keys に入れる（カードに、その回で読む文を出す）。
    """
    drafts = normalize_drafts(drafts)
    _, stat_rows = _read_csv(config_dir / "stats.csv")
    _, find_rows = _read_csv(config_dir / FINDINGS_FILE)
    ledger_s = {r["stat_id"]: r for r in map(_strip_ids, stat_rows)}
    ledger_f = {r["finding_id"]: r for r in map(_strip_ids, find_rows)}
    draft_s = {d["stat_id"]: d for d in drafts["stats"]}
    draft_f = {d["finding_id"]: d for d in drafts["findings"]}
    # あらすじ・人物の状況の並びは {id, title, …} の形（story_cards.story_todo_parts が読む）
    todo = {
        k: [str(x).strip() for x in v]
        if isinstance(v, list) and k not in ("short", "synopses", "scenes")
        else v
        for k, v in todo.items()
    }
    stats, findings, missing = [], [], []
    for sid in todo.get("stats") or []:
        if sid not in ledger_s:
            missing.append(sid)
            continue
        if undecided_only and checked(ledger_s[sid]):
            continue  # todo のあとで、オーナーか任せた確かめが確かめた
        row = {k: v for k, v in ledger_s[sid].items() if k in STATS_COLUMNS or k == "where"}
        stats.append(
            {**draft_s.get(sid, {}), **{k: v for k, v in row.items() if v}, "replaces": ""}
        )
    for fid in todo.get("findings") or []:
        if fid not in ledger_f:
            missing.append(fid)
            continue
        if undecided_only and (ledger_f[fid].get("status") or "").strip() == "verified":
            continue
        findings.append({**draft_f.get(fid, {}), **ledger_f[fid]})
    series_rows = [_strip_ids(r) for r in read_series_rows(config_dir)]
    ledger_r = {r["series_id"]: r for r in series_rows}
    draft_r = {d["series_id"]: d for d in drafts.get("series") or []}
    read = todo.get("keys") or {}  # 系列ごとの、回で読んだ記号（無い todo もある）
    series = []
    for rid in todo.get("series") or []:
        if rid not in ledger_r:
            missing.append(rid)
            continue
        row = {k: v for k, v in ledger_r[rid].items() if k in SERIES_COLUMNS}
        row["themes"] = [x.strip() for x in row["themes"].split(";") if x.strip()]
        keep = {
            k: v
            for k, v in draft_r.get(rid, {}).items()
            if k in ("evidence", "check_note", "selector_names", "stats_data_id", "updated")
        }
        if not row.get(
            "trend", ""
        ).strip():  # 台帳の行（AI の行）に増え方が無ければ、下書きのを使う
            keep.update({k: v for k, v in draft_r.get(rid, {}).items() if k in TREND_FIELDS})
        series.append(
            {
                **keep,
                **{k: v for k, v in row.items() if k not in TREND_FIELDS or v},
                "keys": list(read.get(rid) or []),
            }
        )
    # 短い言い方：todo は {"short_id", ...} の並び（short_id だけの文字列でもよい）。
    # 下書きがある行だけページにできる（無ければ Claude が下書きしてから作り直す）
    draft_short = {
        short_id(str(d.get("kind", "")), str(d.get("ref_id", ""))): d
        for d in drafts.get("short") or []
    }
    short, undrafted = [], []
    for x in todo.get("short") or []:
        sid = str(x.get("short_id", "") if isinstance(x, dict) else x).strip()
        if sid in draft_short:
            short.append(draft_short[sid])
        elif sid.partition(":")[0] not in OPTIONAL_KINDS:  # 無くても台本を書ける行は、待たない
            undrafted.append(sid)
    from koten.sources.fact_cards import fact_todo_rows

    draft_fact = {d["fact_id"]: d for d in drafts.get("facts") or []}
    facts = [
        {"check_note": draft_fact.get(row["fact_id"], {}).get("check_note", ""), **row}
        for row in fact_todo_rows(
            todo.get("facts") or [],
            config_dir,
            undecided_only=undecided_only,
            pressed=pressed,
            drafted=draft_fact,
        )
    ]
    from koten.sources.story_cards import story_todo_parts

    story = story_todo_parts(todo, config_dir, undecided_only=undecided_only)
    if missing:
        raise SourcesError(
            f"台帳に無い行があります（{'・'.join(missing)}）：git pull してから作り直す"
        )
    if undrafted:
        raise SourcesError(
            f"短い言い方の下書きがまだありません（{'・'.join(undrafted)}）："
            "Claude に下書きしてもらってから、ページを作り直す"
        )
    out = with_series_data(
        {
            "made": f"回 {todo.get('episode_id', '')}",
            "stats": stats,
            "findings": findings,
            "leads": [],
            "series": series,
            "short": short,
            "facts": facts,
            **story,
        },
        config_dir,
    )
    if undecided_only:
        out["series"] = [d for d in out["series"] if not _series_decided(d)]
    return out
