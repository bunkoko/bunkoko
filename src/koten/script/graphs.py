"""いくつかの統計を 1 枚にまとめるグラフ（「なぜ」の回の画面。書き方は docs/why_flow.md）。

台本のファイルには、何の数か・名前・統計の ID だけを書く。数・年・増えた分は、統計の行から出す。

    > 折れ線：何の数か　名前＝ID・ID・ID／名前＝ID・ID・ID    年の順。どの線も同じ年
    > 増減：何の数か　名前＝前の年の ID・あとの年の ID／名前＝…

台本の JSON では、数字の行（stat）の 1 つになる：頭が「折れ線：」「増減：」で、数と年は記号。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from koten.script.placeholders import marks
from koten.script.s_marks import mark
from koten.stats.series import to_decimal
from koten.survey_publishers import office

LINES, CHANGE = "lines", "change"
NAMES = {LINES: "折れ線", CHANGE: "増減"}
HEADS = {shape: f"{name}：" for shape, name in NAMES.items()}
MADE = "を加工して作成"  # グラフの出典の終わり
MAX_LINES, MAX_BARS = 2, 5  # 色で見分けられる線の数・名前が並ぶ棒の数
NAME_WIDTH = {LINES: 6.0, CHANGE: 5.0}  # 名前の 1 行の幅（全角の字で数える）

_KEY = r"[a-z][a-z0-9_]*(?:@\d{4})?"
_ROW = re.compile(rf"(?P<name>[^＝／　{{}}]+)＝(?P<keys>{_KEY}(?:・{_KEY})+)")


@dataclass(frozen=True)
class Graph:
    shape: str
    title: str
    rows: tuple[tuple[str, tuple[str, ...]], ...]  # 線か棒ごとの（名前, 統計の ID）

    @property
    def words(self) -> str:
        """人が書いた文（題と名前）。"""
        return f"{self.title}　{'／'.join(name for name, _ in self.rows)}"

    def line(self) -> str:
        """画面の行（頭は付けない）。"""

        def figure(key: str) -> str:
            return f"{mark('stat_value', key)}（{mark('stat_year', key)}）"

        rows = (f"{name} {'→ '.join(map(figure, keys))}" for name, keys in self.rows)
        return f"{self.title}　{'／'.join(rows)}"


def parse_graph(shape: str, text: str) -> Graph | None:
    """台本のファイルの行（「折れ線：」のあと）を読む。決まった形でなければ None。"""
    title, _, body = text.strip().rpartition("　")
    rows = [_ROW.fullmatch(x.strip()) for x in body.split("／")]
    if not title.strip() or not all(rows):
        return None
    found = tuple((m["name"].strip(), tuple(m["keys"].split("・"))) for m in rows if m)
    return Graph(shape, title.strip(), found)


def read_graph(line: str) -> Graph | None:
    """台本の JSON の数字の行から、グラフの中身。グラフの行でなければ None。"""
    shape = next((s for s, head in HEADS.items() if line.startswith(head)), None)
    if shape is None:
        return None
    title, _, body = line.removeprefix(HEADS[shape]).rpartition("　")
    rows = []
    for row in body.split("／"):
        name, _, figures = row.partition(" ")
        rows.append((name, tuple(k for kind, k in marks(figures) if kind == "stat_value")))
    return Graph(shape, title, tuple(rows)) if all(keys for _, keys in rows) else None


def width(text: str) -> float:
    """文の幅。全角の字を 1、半角の字を 0.6 と数える。"""
    return sum(0.6 if c.isascii() else 1.0 for c in text)


def name_parts(name: str) -> tuple[str, ...]:
    """棒の名前を、はじめの数字の前で 2 行に分ける（「昼12時〜1時」→「昼」「12時〜1時」）。"""
    m = re.fullmatch(r"(\D+)(\d.*)", name)
    return (m[1], m[2]) if m else (name,)


def change_text(first: str, last: str, unit: str) -> str:
    """前の数からあとの数への差（「+5.4分」「−4.0分」）。小数の桁は、もとの数の多いほう。"""
    a, b = to_decimal(first), to_decimal(last)
    if a is None or b is None:
        raise ValueError(f"数として読めない（{first}・{last}）")
    diff = b - a
    sign = "+" if diff > 0 else "−" if diff < 0 else "±"
    return f"{sign}{abs(diff):,f}{unit}"


def _survey(s: Mapping[str, Any]) -> str:
    return str(s.get("survey") or "")


def _public(s: Mapping[str, Any]) -> bool:
    """役所の調査か（統計の系列は、作成機関のある役所の統計だけ）。"""
    return bool(s.get("publisher") or office(str(s.get("url") or ""), _survey(s)))


def graph_problems(graph: Graph, stats: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """グラフにできない理由。一覧に無い ID があれば、記号の検査が知らせるので、ここでは見ない。"""
    head = NAMES[graph.shape]
    if any(k not in stats for _, keys in graph.rows for k in keys):
        return []
    rows = [(name, [stats[k] for k in keys]) for name, keys in graph.rows]
    years = [[str(s.get("year") or "") for s in found] for _, found in rows]
    units = list(dict.fromkeys(str(s.get("unit") or "") for _, found in rows for s in found))
    out: list[str] = []
    if graph.shape == LINES and len(rows) > MAX_LINES:
        out.append(f"線は {MAX_LINES} 本まで（いま {len(rows)} 本）")
    if graph.shape == CHANGE and len(rows) > MAX_BARS:
        out.append(f"棒は {MAX_BARS} 本まで（いま {len(rows)} 本）")
    if graph.shape == CHANGE and any(len(found) != 2 for _, found in rows):
        out.append("ID は 2 つずつ（前の年・あとの年）")
    elif any(ys != sorted(set(ys)) for ys in years):
        out.append("ID は、年の順に並べる（同じ年は 1 つ）")
    elif any(ys != years[0] for ys in years):
        each = "／".join(f"{n} {'・'.join(ys)}" for (n, _), ys in zip(rows, years, strict=True))
        out.append(f"年がそろわない（{each}）")
    elif graph.shape == CHANGE and any(f"{y}年" not in graph.title for y in years[0]):
        out.append(f"題に、比べる年（{'・'.join(f'{y}年' for y in years[0])}）が無い")
    if len(units) > 1:
        out.append(f"単位が違う（{'・'.join(units)}）")
    keys = [k for _, row in graph.rows for k in row]
    if bad := [k for k in keys if to_decimal(str(stats[k]["value"])) is None]:
        out.append(f"数として読めない（{'・'.join(bad)}）")
    if private := dict.fromkeys(_survey(stats[k]) for k in keys if not _public(stats[k])):
        why = "民間の調査には、改変を認めない発行元がある"
        out.append(f"役所の調査だけをグラフにする（{'・'.join(private)}。{why}）")
    for name, _ in rows:
        shown = name_parts(name) if graph.shape == CHANGE else (name,)
        if max(map(width, shown)) > NAME_WIDTH[graph.shape]:
            out.append(f"名前が長い（{name}。全角 {NAME_WIDTH[graph.shape]:.0f} 字まで）")
    return [f"{head}：{x}" for x in out]
