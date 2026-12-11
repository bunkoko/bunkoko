"""koten stats fetch の報告（点の数・抜けた年・変わった数）。ネットにも DB にも触らない。"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from koten.db import DELEGATED_CHECKER
from koten.stats.series import (
    SERIES_COLUMNS,
    Point,
    Series,
    join_status,
    label_drifts,
    label_key,
    parse_points,
    parse_series,
    segments,
    survey_cycle,
    value_num,
)

_YEAR_LEN = 4


def _text(p: Point | None) -> str:
    if p is None:
        return "なし"
    return p.value.strip() or (f"（{p.mark}）" if p.mark.strip() else "（空）")


def latest_with_number(points: list[Point]) -> str:
    years = sorted(p.period for p in points if value_num(p) is not None)
    return years[-1] if years else ""


def missing_years(points: list[Point]) -> list[str]:
    """最初と最後の年のあいだで、点が1つも無い年。

    何年ごとかの調査（survey_cycle）なら、最初の年から刻みごとの年のうち、点の無い年だけ（あいだの
    年は抜けた年でない。m14・R2-20）。"""
    years = sorted(int(p.period) for p in points if len(p.period) == _YEAR_LEN)
    if len(years) < 2:
        return []
    have = set(years)
    step = survey_cycle(points) or 1
    return [str(y) for y in range(years[0], years[-1] + 1, step) if y not in have]


def mark_list(points: list[Point]) -> list[str]:
    return [
        f"{p.period}:{p.mark}" for p in sorted(points, key=lambda p: p.period) if p.mark.strip()
    ]


def numeric_marks(points: list[Point]) -> list[str]:
    """数字を含む印（△1.5・全角の数字・「12.3 1)」など）。読めなかった数かもしれない（F11）。"""
    return [
        f"{p.period}:{p.mark}"
        for p in sorted(points, key=lambda p: p.period)
        if re.search(r"[0-9]", unicodedata.normalize("NFKC", p.mark))
    ]


def changed_values(old: list[Point], new: list[Point]) -> list[str]:
    """前の台帳の点から値か mark が変わった年。「年: 前 → 今」。増えた年・消えた年は含めない。"""
    now = {p.period: p for p in new}
    return [
        f"{p.period}: {_text(p)} → {_text(now[p.period])}"
        for p in sorted(old, key=lambda p: p.period)
        if p.period in now and (now[p.period].value, now[p.period].mark) != (p.value, p.mark)
    ]


def added_removed_years(old: list[Point], new: list[Point]) -> tuple[list[str], list[str]]:
    a, b = {p.period for p in old}, {p.period for p in new}
    return sorted(b - a), sorted(a - b)


def shrink_problem(old: list[Point], new: list[Point]) -> str:
    """取り直しで数が減ったなら、その文（R29）。前に点があったのに1つも取れない、または
    前に数があった年が無い。減っていなければ ""。"""
    if old and not new:
        return f"数が1つも取れなかった（前は {len(old)} 点）"
    now = {p.period for p in new}
    lost = sorted(p.period for p in old if value_num(p) is not None and p.period not in now)
    return f"前に数があった年が、取り直すと無い（{'・'.join(lost)}）" if lost else ""


def changed_labels(old: list[Point], new: list[Point]) -> list[str]:
    """同じ年の見出し（src_label）が前の台帳から変わったところ。「'前' → '今'（年）」（L13）。"""
    now = {p.period: p for p in new}
    pairs: dict[tuple[str, str], list[str]] = {}
    for p in sorted(old, key=lambda p: p.period):
        q = now.get(p.period)
        if q is not None and label_key(q.src_label) != label_key(p.src_label):
            pairs.setdefault((p.src_label, q.src_label), []).append(p.period)
    return [f"{a!r} → {b!r}（{'・'.join(years)}）" for (a, b), years in pairs.items()]


def spacing_labels(old: list[Point], new: list[Point]) -> list[str]:
    """同じ年の見出し（src_label）の文字が、空白か全角・半角だけ変わったところ（m3）。

    見出しの変化（changed_labels）にも区切りにも数えないが（label_key が同じ。R41）、check_sha は
    見出しの文字のままで作るので、オーナーの確かめは外れる。そのわけを報告に出すため。
    形は changed_labels と同じ「'前' → '今'（年）」。"""
    now = {p.period: p for p in new}
    pairs: dict[tuple[str, str], list[str]] = {}
    for p in sorted(old, key=lambda p: p.period):
        q = now.get(p.period)
        if q is not None and q.src_label != p.src_label:
            if label_key(q.src_label) == label_key(p.src_label):
                pairs.setdefault((p.src_label, q.src_label), []).append(p.period)
    return [f"{a!r} → {b!r}（{'・'.join(years)}）" for (a, b), years in pairs.items()]


def changed_units(old: list[Point], new: list[Point]) -> list[str]:
    """同じ年の点の src_unit（単位の文字）が前の台帳から変わったところ。「'前' → '今'（年・年）」。

    単位の文字だけが変わっても（％ → %）check_sha は変わるので、確かめ（オーナーか任せた確かめ）が
    外れる。そのわけを報告に出すために使う（R2-20）。"""
    now = {p.period: p for p in new}
    pairs: dict[tuple[str, str], list[str]] = {}
    for p in sorted(old, key=lambda p: p.period):
        q = now.get(p.period)
        if q is not None and q.src_unit != p.src_unit:
            pairs.setdefault((p.src_unit, q.src_unit), []).append(p.period)
    return [f"{a!r} → {b!r}（{'・'.join(years)}）" for (a, b), years in pairs.items()]


def units_text(points: list[Point], units: set[str]) -> str:
    return (
        "・".join(sorted({*units, *(p.src_unit for p in points if p.src_unit.strip())})) or "なし"
    )


def report_lines(
    s: Series,
    points: list[Point],
    *,
    units: set[str],
    diffs: list[str],
    changed: list[str],
    added: list[str] | None = None,
    removed: list[str] | None = None,
    lapsed: bool = False,
    labels: list[str] | None = None,
    spacing: list[str] | None = None,
    units_changed: list[str] | None = None,
) -> list[str]:
    """系列1つ分の報告。1行目が要約、続きが気をつける点。

    区切りの区間の数は、つないだ境（joins。R44）を当てたあと。使ったつなぎは1つずつ出し、
    joins で消していない見出しの言い方の変化も1つずつ出す（前と後の見出しは台帳の文字のまま）。"""
    seg = segments(s, points)
    cycle = survey_cycle(points)  # 何年ごとかの調査なら、あいだの年は抜けた年でない（m14）
    head = [
        f"{len(points)} 点",
        f"最新の数のある年 {latest_with_number(points) or 'なし'}",
        f"抜けた年 {'・'.join(missing_years(points)) or 'なし'}"
        + (f"（{cycle}年ごとの調査）" if cycle else ""),
        f"mark {'・'.join(mark_list(points)) or 'なし'}",
        f"区切り {len(set(seg.values()))} 区間",
        f"単位 {units_text(points, units)}",
    ]
    lines = [f"{s.series_id}：" + "、".join(head)]
    lines += [f"  台帳との違い：{d}" for d in diffs]
    if odd := numeric_marks(points):
        lines.append(
            "  数字を含む印（数として読めない。CSV の版か別のセルを選ぶ）：" + "・".join(odd)
        )
    if changed:
        lines.append("  前から変わった数：" + "、".join(changed))
    if added:
        lines.append("  増えた年：" + "・".join(added))
    if removed:
        lines.append("  消えた年：" + "・".join(removed))
    for x in labels or []:
        lines.append(f"  見出しが変わった：{x}")
    for x in spacing or []:  # 確かめが外れるわけ（区切りは変わらない。m3）
        lines.append(f"  見出しの空白・全角半角だけが変わった：{x}")
    for j, why in join_status(s, points):  # 使われなかった境は、CLI が黄色で出す
        if not why:
            pair = f"{j.from_label!r} → {j.to_label!r}"
            lines.append(f"  つないだ境（同じ問い）：{j.before}（{pair}）")
    # 区切った見出しの変化。joins の from・to は、この行の文字を写す
    for year, before, now in label_drifts(s, points):
        lines.append(f"  見出しの言い方が変わる境：{year}（{before!r} → {now!r}）")
    for x in units_changed or []:  # 確かめが外れるわけ（数は同じ。R2-20）
        lines.append(f"  単位の文字だけが変わった：{x}")
    if lapsed:
        # 誰の確かめが外れるか（台帳の行の checked_by。任せた確かめをオーナーのと言わない）
        who = "任せた確かめ" if s.checked_by == DELEGATED_CHECKER else "オーナーの確かめ"
        lines.append(f"  {who}が外れる（数・名前・表の情報が前の確かめと違う）")
    return lines


def series_from_draft(item: Mapping[str, Any]) -> Series:
    """下書きの series の1件を、台帳の1行と同じ形にして Series にする。

    下書きでは themes が配列、selector・breaks・joins が JSON の値のままでもよい。
    """
    row: dict[str, str] = {}
    for c in SERIES_COLUMNS:
        v = item.get(c, "")
        if c == "themes" and isinstance(v, list):
            v = ";".join(str(t) for t in v)
        elif isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        row[c] = "" if v is None else str(v)
    return parse_series([row])[0]


def stored_points(rows: list[dict[str, str]], series_id: str) -> list[Point]:
    return parse_points([r for r in rows if r.get("series_id", "").strip() == series_id])
