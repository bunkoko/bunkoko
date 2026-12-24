"""計算の通しの予行（0 円の点検の、いちばん終わりに動かす。docs/jquants_added.md 11 章の 2026-12-25）。

1 回だけの計算で初めて動く所（でたらめに選ぶ 300 回・参考の列・判定・39 の学び・束ねる 40・まとめ・報告）を、本物の開示と一覧と組のまま、最後まで動かしてみる。
値段の動きだけは、でたらめな数に置きかえるので、成績は分からない。言うのは、動いたかどうかだけ。書いたファイルは、その場で捨てる。印も、試した数も、変えない。
"""

from __future__ import annotations

import os
import re
import resource
import sys
import tempfile
import traceback
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import bundle as U
from . import learn, study
from .found import Found
from .funds import Switch
from .picks import Plan
from .prices import GAP, Prices
from .ready import FUND, NIKKEI, VARIANTS, Fund, Ready
from .world import World

SEED, SWING = 20261225, 0.02                # 乱数の種・でたらめな、1 日の動きの大きさ
LEAST = 4                                   # 予行で、最後まで動かすのに要る月の数（決まりの 60 か月は、変えない）
Log = Callable[[str], None]


def _walk(seed: int, rows: int, cols: int) -> np.ndarray:
    """1 から始めて、でたらめに動く線（行 × 列）。"""
    move = np.random.default_rng([SEED, seed]).normal(0, SWING, (rows - 1, cols))
    return np.vstack([np.ones((1, cols)), np.cumprod(1 + move, axis=0)])


def _shaken(p: Prices, seed: int) -> Prices:
    return replace(p, grow=_walk(seed, *p.grow.shape))


class Fake(Ready):
    """値打ちの動きだけを、でたらめな数に置きかえた材料。"""

    def variant(self, name: str) -> Prices:
        return _shaken(super().variant(name), 1 + list(VARIANTS).index(name))


def fake(r: Ready) -> Fake:
    w = replace(r.w, prices=_shaken(r.w.prices, 0), _made=dict(r.w._made), _line=dict(r.w._line), _spread=dict(r.w._spread))     # 覚え書きは写しなので、本物の側には残らない
    line = _walk(100, len(r.w.index) + 1, 1)[:, 0]
    fund = Fund(line, line, pd.DatetimeIndex([]))
    return Fake(**vars(r) | {"w": w, "funds": {FUND: fund, NIKKEI: fund}})


def _unreal(w: World) -> World:
    """39 に学ばせるための、始値と終値も、でたらめな世界（値段の有る日と無い日・会社の数字は、本物のまま）。"""
    line, gap = 1000 * _walk(101, *w.close.shape), 1 + np.random.default_rng([SEED, 102]).normal(0, SWING / 4, w.close.shape)
    close = np.where(np.isfinite(w.close), line, np.nan)
    return replace(w, open=np.where(np.isfinite(w.open), line * gap, np.nan), close=close, held=pd.DataFrame(close).ffill(limit=GAP).to_numpy(), _spread={})


def _place(e: Exception) -> str:
    """止まった理由と所。会社の番号や日付が混じらないように、ことばの中の数字は 0 に替える。"""
    at = traceback.extract_tb(e.__traceback__)
    ours = [x for x in at if "cfdbot" in Path(x.filename).parts]
    where = " → ".join(dict.fromkeys(f"{Path(x.filename).name}:{x.lineno}" for x in (*ours[-1:], at[-1])))
    return f"{type(e).__name__}: {re.sub('[0-9]', '0', str(e))[:200]}（{where}）"


def memory() -> str:
    """ここまでで、いちばん多く使ったメモリと、この機械のメモリ（本番の前に、足りるかを見るため）。"""
    most = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)      # Mac はバイト・Linux はキロバイト
    try:
        whole = f"{os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9:.1f} GB"
    except (OSError, ValueError):                                                 # 聞き方の名前が無い機械もある。この 1 行のために、済んだ点検を失わない
        whole = "不明"
    return f"{most / 1e9:.1f} GB（この機械のメモリは {whole}）"


def run(r: Ready, found: Found, plans: dict[int, Plan | Switch], log: Log | None = None) -> None:
    """予行をして、点検の行（found）に、動いた番号の 1 行と、止まった番号の ⚠ を足す。plans ＝ 点検で作った組。"""
    try:
        _run(r, found, plans, (lambda x: log(f"  通しの予行（値段の動きは、でたらめな数）:{x}")) if log else None)
    except Exception as e:  # noqa: BLE001  予行のせいで、もう済んだ点検の行まで失わないように
        found.stop((*sorted(plans), U.NUMBER), f"計算の通しの予行の用意が、途中で止まった: {_place(e)}")
    found.say(f"- ここまでで、いちばん多く使ったメモリ: {memory()}")


def _run(r: Ready, found: Found, plans: dict[int, Plan | Switch], say: Log | None) -> None:
    use, r, note = dict(plans), fake(r), ""

    def through(numbers: list[int]) -> dict[int, dict]:
        """numbers を、本番と同じ道（study.compute）で、最後まで動かす。"""
        go = study.Go(date="予行", numbers=tuple(numbers), before=0, last=U.NUMBER in numbers)
        with tempfile.TemporaryDirectory() as folder:
            return study.compute(go, r, use, {n: use[n] for n in numbers if n != U.NUMBER}, Found(), {}, {}, Path(folder) / "added", log=say, least=LEAST)[1]

    def tried(numbers: list[int], those: tuple[int, ...], label: str) -> dict[int, dict] | None:
        try:
            return through(numbers)
        except Exception as e:  # noqa: BLE001  予行は、どの所が止まるかを、先に知るための道具
            found.stop(those, f"{label}計算の通しの予行が、途中で止まった: {_place(e)}")
            return None
    if 39 in use:
        since = learn.start(r.w, use[39])
        if since is None:
            del use[39]
            note = "。39 は、学ぶ月が無いので、動かしていない"
        else:
            try:
                use[39] = learn.jm39(_unreal(r.w), say, since)
            except Exception as e:  # noqa: BLE001
                found.stop((39,), f"JM-39: 計算の通しの予行（機械に学ばせる所）が、途中で止まった: {_place(e)}")
                del use[39]
    every = sorted(use)
    try:
        done = through([*every, U.NUMBER]) if every else {}
    except Exception:  # noqa: BLE001  どの番号で止まったかを、1 つずつ動かして見分ける
        every = [n for n in every if tried([n], (n,), f"JM-{n}: ") is not None]
        done = (tried([*every, U.NUMBER], (U.NUMBER,), "束ねる 40 か、まとめの所で、") or through(every)) if every else {}
    ran, short = [n for n, v in done.items() if v["file"]], [n for n, v in done.items() if not v["file"]]
    many = lambda x: "・".join(map(str, sorted(x)))
    found.say("- 計算の通しの予行（値段の動きは、でたらめな数に置きかえた。成績は出さない・残さない）: "
              + (f"最後まで動いた番号: {many(ran)}" if ran else "最後まで動かせる番号が無い")
              + (f"。月が {LEAST} つに満たないか、組が足りなくて、途中まで動かした番号: {many(short)}" if short else "") + note
              + (f"。データがまだ無いので、動かしていない番号: {many(found.absent)}" if found.absent else ""))
