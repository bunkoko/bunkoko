"""説明欄の「数字と研究のくわしい説明」：頭の同じ統計を 1 行にまとめる。

統計の正確な文は「働く人が10人以上の勤め先で部下のいる上司（…）のうち、…」のように、調べた人の範囲が
長い。同じ人たちの数を並べる回では、同じ長い頭が何度も出て、YouTube の上限（5000 字）を超える。
そこで、調べた人の範囲を 1 度だけ書き、数をつないで書く。数・年・調査の名前は 1 つも落とさない。
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from koten.script.placeholders import PLACEHOLDER, Resolver, format_stat

HEAD_MIN = 20  # まとめる、共通の頭の字数（これより短い頭は、まとめても短くならない）
Row = dict[str, Any]


def _common_head(texts: Sequence[str]) -> str:
    """文の共通の頭。かっこの外の読点のあとか、かっこの外のかぎかっこの手前で切る。"""
    head = os.path.commonprefix(list(texts))
    depth = cut = 0
    for i, ch in enumerate(head):
        if ch in "（「『":
            cut = i if ch == "「" and not depth else cut
            depth += 1
        elif ch in "）」』":
            depth -= 1
        elif ch == "、" and not depth:
            cut = i + 1
    return head[:cut]


def _labels(rows: Sequence[Row]) -> list[str]:
    return list(dict.fromkeys(r["label"] for r in rows))


def _joins(group: Sequence[Row], row: Row) -> bool:
    """1 行にまとめてよいか：名前が同じ（年か調査だけがちがう）か、同じ調査で、頭が同じ。"""
    if row["label"] in _labels(group):
        return True
    if {r.get("survey") for r in group} != {row.get("survey")}:
        return False
    return len(_common_head([*_labels(group), row["label"]])) >= HEAD_MIN


def join_stats(rows: Sequence[Row]) -> str:
    """まとめた統計の文。"""
    if len(rows) == 1:
        return format_stat(rows[0])
    labels = _labels(rows)
    head = _common_head(labels) if len(labels) > 1 else ""
    surveys = list(dict.fromkeys(r["survey"] for r in rows))
    years = {r.get("year") for r in rows}
    same = len(surveys) == 1 and len(years) == 1  # 調査も年も同じなら、終わりに 1 度だけ書く
    parts = []
    for label in labels:
        shown = []
        for r in (r for r in rows if r["label"] == label):
            value = f"{r['value']}{r.get('unit') or ''}"
            if not same:
                value = f"{r['year']}年が{value}" + (
                    f"（{r['survey']}）" if len(surveys) > 1 else ""
                )
            shown.append(value)
        parts.append(f"{label[len(head) :]}は{'' if same else '、'}{'、'.join(shown)}")
    where = "、".join([*surveys, f"{rows[0]['year']}年"] if same else surveys[: len(surveys) == 1])
    return head + ("、" if same else "。").join(parts) + (f"（{where}）" if where else "")


def _row(line: str, resolver: Resolver) -> Row | None:
    """統計の台帳（stats.csv）の行の正確な文だけの行なら、その行。"""
    m = PLACEHOLDER.fullmatch(line.strip())
    row = resolver.stats.get(m.group(2).strip()) if m and m.group(1) == "stat" else None
    full = row is not None and not row.get("kind") and row.get("survey") and row.get("year")
    return row if full else None


def _is_note(line: str, resolver: Resolver) -> bool:
    """すぐ上の統計の注・計算の行か（統計の行でなく、統計の記号も無い行）。"""
    return _row(line, resolver) is None and "{{stat:" not in line


def detail_lines(raw: Sequence[str], resolver: Resolver) -> list[str]:
    """説明欄の層の行（記号のまま）から、差し込んだ文。

    注や計算の行は、すぐ上の統計の話なので、統計から離さず、ほかの統計を混ぜない：
    - すぐ上の統計には、いつもまとめてよい
    - 離れた所の統計には、どちらのあとにも注が無いときだけまとめる"""
    out: list[str | list[Row]] = []
    for i, line in enumerate(raw):
        row = _row(line, resolver)
        if row is None:
            out.append(resolver.resolve(line))
            continue
        after = next((x for x in raw[i + 1 :] if _row(x, resolver) is None), "")
        far = [] if after and _is_note(after, resolver) else out[:-1]
        free = [g for g, below in zip(far, out[1:], strict=False) if not isinstance(below, str)]
        groups = [g for g in (*free, *out[-1:]) if isinstance(g, list)]
        if (group := next((g for g in groups if _joins(g, row)), None)) is not None:
            group.append(row)
        else:
            out.append([row])
    lines = (x if isinstance(x, str) else join_stats(x) for x in out)
    return [x for x in lines if x.strip()]
