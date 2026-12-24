"""JM-40: はじめから勧めていた 13 個を、1 本に束ねる（docs/jquants_added.md 2.5）。

計算の済んだ番号の、月ごとの数字（study.saved）だけを使う。値段は、もう見ない。中身と重みは、値動きを見る前に決めたもので、後から変えない。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import book as B
from .funds import Switch
from .judge import NAMES, SHORT, t_value
from .measure import KEYS, Got, judged, references
from .picks import Plan
from .world import World

NUMBER = 40
MEMBERS = (1, 2, 3, 4, 10, 13, 14, 16, 17, 20, 21, 38, 39)
MIXED, EVENTS, LATE = (1, 2, 3, 4, 38, 39), (10, 13, 14), 39                      # 安さと混ぜる形・発表の後・遅れて始まる番号
INSIDE, WHOLE = "束ねた番号", "計算できた全部を、1 個ずつ見当のふれでそろえて束ねた版"
# 見当のふれ（くらべる相手との差の、1 年の散らばり。%）。計算の前に、番号ごとの見込みと一緒に決めたもの（docs/team_20261224/chance.py）
SWING = {1: 7, 2: 6.5, 3: 6, 4: 7.5, 5: 10.5, 6: 8, 7: 2, 8: 2.2, 9: 2.2, 10: 6.5, 11: 6, 12: 6, 13: 6, 14: 6.5, 15: 7, 16: 7, 17: 6, 18: 6, 19: 8, 20: 5, 21: 4, 22: 9,
         23: 4, 24: 7, 26: 5, 27: 2, 28: 5, 29: 11, 30: 5, 31: 13, 32: 14, 33: 6, 34: 5, 35: 13, 36: 9, 37: 12, 38: 5, 39: 5}


def pieces(numbers, joined: bool) -> list[tuple[int, ...]]:
    """似たものを 1 つにまとめた並び（残りは、1 つずつ）。joined ＝ JM-20 と JM-1 の重なりが 50% を超えた。"""
    use, cheap = [n for n in MEMBERS if n in set(numbers)], {*MIXED, *([20] if joined else [])}
    groups = [[n for n in use if n in cheap], [n for n in use if n in EVENTS], *([n] for n in use if n not in cheap and n not in EVENTS)]
    return [tuple(g) for g in groups if g]


def _show(groups: list[tuple[int, ...]]) -> str:
    left = [n for n in MEMBERS if not any(n in g for g in groups)]
    return "／".join("・".join(map(str, g)) for g in groups) + f"（／の間は、同じ重さ）。入れなかった番号: {'・'.join(map(str, left)) or '無い'}"


def make(parts: dict[int, dict[str, np.ndarray]], joined: bool, least: int | None = None) -> Got | None:
    """束ねた 1 本。parts ＝ 計算の済んだ番号の、月ごとの数字。残ったまとまりが 2 つに満たなければ None。least は measure.judged と同じ。

    期間は、39 のほかが全部そろう最初の月から。39 が始まる前は、39 を抜いて平均する。
    """
    groups = pieces(parts, joined)
    if len(groups) < 2:
        return None
    use = [n for g in groups for n in g]
    first = {n: int(parts[n]["months"][0]) for n in use}
    start = max(first[n] for n in use if n != LATE)
    months = np.arange(start, min(int(parts[n]["months"][-1]) for n in use) + 1)

    def lined(n: int, x: np.ndarray) -> np.ndarray:
        """番号 n の並びを、束ねる月にそろえる（始まる前は、欠け。39 だけに起きる）。"""
        wait = max(first[n] - start, 0)
        body = x[..., max(start - first[n], 0):][..., :len(months) - wait]
        return np.concatenate([np.full((*x.shape[:-1], wait), np.nan), body], axis=-1)

    def bundled(name: str) -> np.ndarray:
        """まとまりの中で平均してから、まとまりどうしを平均する。"""
        rows = {n: lined(n, parts[n][name]) for n in use}
        over = lambda those: np.mean([np.mean([rows[n] for n in g], axis=0) for g in those], axis=0)
        early = [tuple(n for n in g if n != LATE) for g in groups]
        return np.where(months < first.get(LATE, start), over([g for g in early if g]), over(groups))
    x = B.Result(pd.PeriodIndex.from_ordinals(months, freq="M"), bundled("gross"), bundled("turn"), bundled("rand"), np.zeros((2, 0)), float("nan"), B._items([]))
    got = Got(NUMBER, None, x, judged(NUMBER, x, least))
    if got.judged["verdict"] == SHORT:
        return got
    lines = {label: pd.Series(bundled(f"ref_{key}"), index=x.months) if all(f"ref_{key}" in parts[n] for n in use) else None for label, key in KEYS.items()}
    got.common = references(NUMBER, x, lines)
    rows = [pd.Series(v["net"], index=pd.PeriodIndex.from_ordinals(v["months"], freq="M")) / SWING[n] for n, v in parts.items()]
    line = pd.concat(rows, axis=1).reindex(x.months).mean(axis=1)                 # その月に数字のある番号だけの平均
    got.more = {INSIDE: _show(groups), WHOLE: f"{len(rows)} 個・t 値 {t_value(line.to_numpy()):.2f}（{len(line)} か月）"}
    return got


def foresee(w: World, plans: dict[int, Plan | Switch]) -> str:
    """点検の行: 点検で組を作れた番号だけで束ねるときの、始まりと月の数（39 は、計算のときに入る。始まりは変わらない）。"""
    there = {n: B.counted(w.index, plans[n].groups, plans[n].form) for n in MEMBERS if n in plans and plans[n].groups}
    head, none = f"- JM-40 {NAMES[NUMBER]}: ", [n for n in MEMBERS if n != LATE and n not in there]
    if there:
        lo, hi = max(m.lo for m in there.values()), min(m.hi for m in there.values())
        head += f"始まりは {pd.Period(ordinal=lo, freq='M')}（いちばん遅い番号: {'・'.join(str(n) for n, m in there.items() if m.lo == lo)}）・月 {hi - lo + 1}。"
    return head + f"組の無い番号: {'・'.join(map(str, none)) or '無い'}"


__all__ = ["INSIDE", "MEMBERS", "NUMBER", "SWING", "WHOLE", "foresee", "make", "pieces"]
