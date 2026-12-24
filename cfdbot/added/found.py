"""点検（checks.py・checks_extra.py）の答えの形と、行の並べ方。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Found:
    """点検の行と、止める理由（番号の組・理由）。"""

    lines: list[str] = field(default_factory=list)
    stops: list[tuple[tuple[int, ...], str]] = field(default_factory=list)
    absent: dict[int, str] = field(default_factory=dict)                          # データを、まだ取っていない番号 → そのことば（⚠ ではない。計算はしない）
    record: list[str] = field(default_factory=list)                               # 取得の記録の ⚠（1 行目に出す。1 つでもあれば、どの番号も計算しない）

    def say(self, line: str) -> None:
        self.lines.append(line)

    def stop(self, numbers: Iterable[int], why: str) -> None:
        self.stops.append((tuple(numbers), why))

    def of(self, number: int) -> list[str]:
        return [why for numbers, why in self.stops if number in numbers]

    @property
    def warns(self) -> list[str]:
        return [f"⚠ {why} → 止める番号: {'・'.join(map(str, numbers))}" for numbers, why in self.stops]


def years(x: pd.Series, show: Callable = lambda v: f"{v:,.0f}") -> str:
    """年（や月）ごとの値を、1 行に並べる。"""
    return "・".join(f"{y} {show(v)}" for y, v in x.items())


def pct(x: float) -> str:
    return f"{x:.0%}" if x in (0, 1) else f"{x:.1%}"


def low(share: pd.Series, least: float) -> str:
    """線に届かない年と、その割合。"""
    return years(share[share < least], lambda x: f"{x:.1%}")


def year_of(days: np.ndarray) -> np.ndarray:
    """1970-01-01 からの日数 → 年（無い日は 1970）。"""
    return np.maximum(np.asarray(days, dtype=np.int64), 0).astype("datetime64[D]").astype("datetime64[Y]").astype(np.int64) + 1970


__all__ = ["Found", "low", "pct", "year_of", "years"]
