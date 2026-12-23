"""arXiv の論文の手法（docs/arxiv_methods.md）のうち、手元で計算できるもの。決まりは docs/arxiv_calc.md。

どれも、儲けの判定はしない・試した数に入れない。クラウドの分（./cfd arxiv calc）は、文書の数字・式・乱数で作った世界だけ。
Mac の分（./cfd arxiv look）は、手元のデータを読むだけ（値段は取りに行かない）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

SEED = 20261222
DAYS = 252                                     # 1 年の日の数（暗号資産も同じに置く）


class NotReady(Exception):
    """表に要るデータが無い。理由を、そのまま報告に出す。"""


@dataclass(frozen=True)
class Part:
    """1 つの項目。compute が数字の辞書を返し、lines がそれを報告の行にする。"""
    number: str
    title: str
    item: str
    compute: Callable[..., dict]
    lines: Callable[[dict], list[str]]


def rng(name: str) -> np.random.Generator:
    """項目ごとの、別の乱数の並び。名前だけで決まるので、項目を足しても、ほかの項目の数字は変わらない。"""
    return np.random.default_rng([SEED, *name.encode()])


def pct(x: float, digits: int = 0) -> str:
    """割合。0 でないものを 0%、全部でないものを 100% と書かない。マイナスは「−」で書く（丸めて 0 になるなら、付けない）。"""
    step = 10.0 ** -digits
    v = 100.0 * float(x)
    if v <= 0:
        size = f"{abs(v):.{digits}f}%"
        return f"−{size}" if float(size[:-1]) else size
    if 0 < v < step / 2:
        return f"{step:.{digits}f}% 未満"
    if 100 - step / 2 <= v < 100:
        return f"{100 - step:.{digits}f}% より上"
    return f"{v:.{digits}f}%"


def table(head: list[str], rows: list[list[str]]) -> list[str]:
    """マークダウンの表の行。"""
    if any(len(r) != len(head) for r in rows):
        raise ValueError(f"表の列の数が合わない: {head}")
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows)]
