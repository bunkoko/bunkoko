"""統計の記号（段2。設計 §6.2）。

- `<stat_id>`：config/stats.csv の行（今まで通り）
- `<series_id>@<年>`：系列の1点
- `<series_id>@<年1>~<年2>`：比べる2点

系列の記号の答えは純粋な関数 series_entry が作る。SSD（企画・台本・差し込み）は resolve_key が
読み、台帳の CSV（確かめのページ）から読むときも、Series と点を作って同じ series_entry を通す。
文は koten.script.placeholders の format_stat・format_compare がコードで書く（LLM に書かせない。
R6）。
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from koten.db import AI_CHECKER, CHECKERS
from koten.facts.store import text_sha
from koten.script.placeholders import format_stat, move_word
from koten.stats.series import (
    DERIVED,
    POINTS_COLUMNS,
    SERIES_COLUMNS,
    Point,
    Series,
    comparable,
    derived_inputs,
    parse_points,
    parse_series,
    period_label,
    screen_year_notes,
    segments,
    spoken_year_notes,
    survey_cycle,
    value_num,
)

# 系列の記号。年は半角 4 桁、~ は半角だけ（\d は全角などの数字にも当たるので使わない）
_SERIES_KEY_RE = re.compile(r"(?P<ident>[a-z0-9][a-z0-9_]*)@(?P<y1>[0-9]{4})(?:~(?P<y2>[0-9]{4}))?")


class KeyFormatError(ValueError):
    """@ のある記号の形が違う。"""


@dataclass(frozen=True)
class StatKey:
    text: str  # 前後の空白を取った記号
    kind: str  # "stat"（stats.csv の行）・"point"（系列の1点）・"compare"（比べる2点）
    ident: str  # stat_id か series_id
    year1: str = ""
    year2: str = ""


def parse_key(text: str) -> StatKey:
    """記号を読む。@ が無ければ stats.csv の行。@ があれば系列の記号の形のときだけ読み、
    ほかは KeyFormatError。"""
    t = text.strip()
    if "@" not in t:
        return StatKey(t, "stat", t)
    m = _SERIES_KEY_RE.fullmatch(t)
    if m is None:
        raise KeyFormatError("記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>）")
    if m["y2"] is None:
        return StatKey(t, "point", m["ident"], m["y1"])
    return StatKey(t, "compare", m["ident"], m["y1"], m["y2"])


def _text(v: Any) -> str:
    return "" if v is None else str(v)


def series_from_ssd(row: Mapping[str, Any] | sqlite3.Row) -> Series:
    """SSD の stat_series の1行（dict でも sqlite3.Row でもよい。列は row.keys() で見る）を
    Series にする。

    themes は JSON の配列（台帳の ; 区切りではない）なので parse_series に渡さず、あとで入れる。
    selector・breaks・joins・year_notes は台帳と同じ JSON の文字なので parse_series が読む
    （breaks の項目の区切りの言い方 say も。R2-34。年ごとの注は YearNote の並び。§6.11）。"""
    have = set(row.keys())
    cells = {c: _text(row[c]) for c in SERIES_COLUMNS if c != "themes" and c in have}
    themes = json.loads(row["themes"] or "[]") if "themes" in have else []
    return replace(parse_series([cells])[0], themes=tuple(str(t) for t in themes))


def series_entry(
    key: StatKey,
    s: Series,
    points: list[Point],
    *,
    owner_ok: bool,
    trend_ok: bool,
    stale: bool,
    inputs: dict[str, tuple[bool, str]] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """系列の記号の答えと問題の文（問題が無ければ ""。答えがあるときは ""）。

    owner_ok・trend_ok・stale は SSD の列（CSV から読むときは check_sha・owner_ok・verify_trend・
    is_stale で出したもの）。保留・点が無い・数が無い・区切りが違う・年の順が違うときは答えず、
    stale は断らずに notes に書く（R2-13）。trend は比べる2点が両方 trend_from〜trend_to の中に
    あるときだけ（R2-12。1点の記号には付けない）。

    割合の系列（derived。設計 §6.10）の inputs は、分子・分母の ID → (owner_ok, source_kind)。
    series_ids は [割合, 分子, 分母]、unchecked はそのうちオーナーが確かめていない行（確かめ済みの
    行は並べない。§5.6。inputs に無い入力は確かめていない行）、uses_api は分子か分母が
    estat_api。checked_by は、unchecked が空のときは系列の行の確かめた人（オーナーか任せた
    確かめ。割合の系列は割合の行の）、ほかは AI。ほかの系列は inputs を見ない。

    年ごとの注（設計 §6.11・R2-40。2026-12-01 オーナー「台本の文で2019年から〜は言わなくて良いが、
    画面に出せば良い」）。どちらも注の文（series.year_note_text）の並び（年の順）で、注が無ければ
    鍵を入れない：
    - year_notes：文で言う注。1 つの年の注（「{期}は{注}」）だけで、今の値はその年の、比べる
      2 点は 2 つの年の注（series.spoken_year_notes）。format_stat・format_compare が閉じ括弧の
      終わりに添える（key_sha もこの文の指紋）。
    - screen_year_notes：統計のカードの画面に出す注。2 つの種類とも（from の注は「{期}から、
      {注}」）。今の値はその年の注と、その年より前の同じ区切りの中の from の注。比べる 2 点は
      2 つの年の注と、年1 < その年 ≤ 年2 の from の注（series.screen_year_notes）。media.prepare の
      card_specs がカードに渡す。"""
    if key.kind not in ("point", "compare"):
        raise ValueError(f"系列の記号ではない：{key.text}")
    if s.status:
        return None, f"{s.status}になった（台本では使わない）"
    y1 = key.year1
    y2 = key.year2 if key.kind == "compare" else key.year1
    if key.kind == "compare" and not y1 < y2:
        return None, f"前の年を先に書く（{y1}~{y2}）"
    ok, why = comparable(s, points, y1, y2)
    if not ok:
        return None, why
    by = {p.period: p for p in points}
    checked = {s.series_id: owner_ok}  # 行の ID → オーナーが確かめたか（割合は分子・分母も）
    uses_api = s.source_kind == "estat_api"
    if s.source_kind == DERIVED:
        for rid in derived_inputs(s):
            yes, kind = (inputs or {}).get(rid, (False, ""))
            checked.setdefault(rid, bool(yes))
            uses_api = uses_api or kind == "estat_api"
    unchecked = [rid for rid, yes in checked.items() if not yes]
    d: dict[str, Any] = {
        "stat_id": key.text,
        "kind": key.kind,
        "series_ids": list(checked),
        "unchecked": unchecked,
        "label": s.label,
        "value": by[y2].value,
        "unit": s.unit,
        "survey": s.survey,
        "publisher": s.publisher,
        "year": y2,
        "period_kind": s.period_kind,
        "period_label": period_label(y2, s.period_kind),
        "url": s.url,
        "source_kind": s.source_kind,
        "uses_api": uses_api,
        "trend": "",
        "trend_note": "",
        "status": "",
        # 系列の行の確かめた人のまま（任せた確かめはオーナーと書かない。M1）。確かめていない行が
        # あれば AI
        "checked_by": s.checked_by if not unchecked and s.checked_by in CHECKERS else AI_CHECKER,
        "checked_at": s.checked_at,
        "notes": [],
    }
    if stale:
        d["notes"].append(
            f"元の資料に新しい年がある（{s.latest_known}。uv run koten stats fetch --refresh）"
        )
    end = y2 if key.kind == "compare" else ""
    if notes := spoken_year_notes(s, y1, end):
        d["year_notes"] = notes
    if notes := screen_year_notes(s, points, y1, end):
        d["screen_year_notes"] = notes
    if key.kind == "point":
        return d, ""
    if trend_ok and s.trend_from <= y1 and y2 <= s.trend_to:
        d["trend"], d["trend_note"] = s.trend, s.trend_note
    seg = segments(s, points)
    same = sorted((p for p in points if seg[p.period] == seg[y1]), key=lambda p: p.period)
    d |= {
        "year1": y1,
        "year2": y2,
        "value1": by[y1].value,
        "value2": by[y2].value,
        "period_label1": period_label(y1, s.period_kind),
        "period_label2": period_label(y2, s.period_kind),
        "move": move_word(s.label, s.unit, by[y1].value, by[y2].value),
        # グラフのカードで並べる、同じ区切りの点（年の順。印の年は value ""。設計 §5.10）
        "points": [
            {
                "period": p.period,
                "label": period_label(p.period, s.period_kind),
                "value": p.value if value_num(p) is not None else "",
            }
            for p in same
        ],
        "cycle": survey_cycle(same),
    }
    return d, ""


def ssd_points(conn: sqlite3.Connection, series_id: str) -> list[Point]:
    """SSD の stat_points の、その系列の点（年の順）。数は value の文字のまま読む（value_num の列は
    使わない。R6）。resolve_key と統計の流れ（plan/storyline.py）が同じ読み方をする。"""
    rows = conn.execute(
        "SELECT * FROM stat_points WHERE series_id = ? ORDER BY period", (series_id,)
    ).fetchall()
    return parse_points([{c: _text(r[c]) for c in POINTS_COLUMNS} for r in rows])


def resolve_key(conn: sqlite3.Connection, key: str) -> tuple[dict[str, Any] | None, str]:
    """SSD の記号の答えと問題の文（企画・台本・差し込みで同じ答え）。例外は出さない。

    stats.csv の行は stats 表の行そのまま。系列は stat_series と stat_points の行を読み
    （数は value の文字。value_num の列は使わない）、series_entry に渡す。割合の系列（derived）は
    分子・分母の行（owner_ok・source_kind・status）も stat_series から読み（設計 §6.10）、分子か
    分母が保留なら答えない（割合そのものが保留でなくても。裁き R10-2）。"""
    try:
        k = parse_key(key)
    except KeyFormatError as e:
        return None, str(e)
    if k.kind == "stat":
        row = conn.execute("SELECT * FROM stats WHERE stat_id = ?", (k.ident,)).fetchone()
        if row is None:
            return None, "統計の表に無い（stats.csv から消えた）"
        if row["status"]:
            # 企画のあとで保留にした統計（規約を確かめるまで使わない。D-035）
            return None, f"{row['status']}になった（台本では使わない）"
        return dict(row), ""
    srow = conn.execute("SELECT * FROM stat_series WHERE series_id = ?", (k.ident,)).fetchone()
    if srow is None:
        return None, "統計の系列に無い（stat_series.csv から消えた）"
    s = series_from_ssd(srow)
    inputs: dict[str, tuple[bool, str]] | None = None
    if s.source_kind == DERIVED:
        inputs = {}
        for rid in derived_inputs(s):
            row = conn.execute(
                "SELECT owner_ok, source_kind, status FROM stat_series WHERE series_id = ?", (rid,)
            ).fetchone()
            if row is None:
                continue
            if _text(row["status"]).strip() and not s.status:
                return None, f"分子・分母の {rid} が保留になった（台本では使わない）"
            inputs[rid] = (bool(row["owner_ok"]), _text(row["source_kind"]))
    return series_entry(
        k,
        s,
        ssd_points(conn, k.ident),
        owner_ok=bool(srow["owner_ok"]),
        trend_ok=bool(srow["trend_ok"]),
        stale=bool(srow["stale"]),
        inputs=inputs,
    )


def key_sha(d: dict[str, Any]) -> str:
    """答えの文の指紋。企画に残し、台本のときに数が変わっていれば知らせる（今の事実と同じ）。"""
    return text_sha(format_stat(d))


def stat_numbers(d: dict[str, Any]) -> list[str]:
    """答えの数の文字（G1 が語りでの直書きを見る）：value・value1・value2 のうち数字を含むものと、
    その「,」を除いた形（「1,398」と「1398」）。出てきた順・重ねない。"""
    nums: list[str] = []
    for k in ("value", "value1", "value2"):
        text = _text(d.get(k))
        if re.search(r"\d", text):
            nums += [text, text.replace(",", "")]
    return list(dict.fromkeys(nums))
