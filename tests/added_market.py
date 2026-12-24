"""足す検証の試験で使う、作った市場（値段・月末の一覧・決算短信）。本物のデータは使わない。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot import survivorship as S
from cfdbot.added import company as C
from cfdbot.added import payouts
from cfdbot.added import prices as P
from cfdbot.added import world as W

SECTORS = ("0050", "2050", "3200", "3650", "5250", "6050", "6100", "7050", "8050", "9050")
NAMES = {"7050": "銀行業"}


def code(i: int) -> str:
    return f"{1000 + i}0"


def month_ends(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    per = index.to_period("M")
    return [d for k, d in enumerate(index) if k + 1 == len(index) or per[k + 1] != per[k]]


def lists_of(index, codes, size="TOPIX Small 1", market="0101", sector="3650", name=None, edit=None) -> dict[str, pd.DataFrame]:
    """月末の一覧。size・market・sector・name は、1 つの値か、会社ごとの並び。edit(日, 表) で、日ごとに書き換える（None を返せば、その日の一覧は無い）。"""
    out = {}
    for day in month_ends(index):
        df = pd.DataFrame({"code": list(codes), "scale": size, "market": market, "sector": sector,
                           "name": [f"会社{c}" for c in codes] if name is None else name})
        df = edit(day, df) if edit else df
        if df is not None:
            out[f"{day:%Y-%m-%d}"] = df.reset_index(drop=True)
    return out


def panel_of(raw_open: pd.DataFrame, raw: pd.DataFrame, factor: pd.DataFrame | None = None, value=None, volume=None) -> S.Panel:
    """実際の始値・終値と係数（1 株を k 株にする日は 1/k）から、日足の表。調整後の値も作る。"""
    factor = pd.DataFrame(1.0, index=raw.index, columns=raw.columns) if factor is None else factor
    f = factor.to_numpy()
    later = np.vstack([np.cumprod(f[::-1], axis=0)[::-1][1:], np.ones((1, f.shape[1]))])
    full = lambda x, default: pd.DataFrame(default if x is None else x, index=raw.index, columns=raw.columns).where(raw.notna()).astype(np.float32)
    return S.Panel(plan="premium", open=raw_open * later, close=raw * later, raw_open=raw_open, raw=raw, factor=factor,
                   volume=full(volume, 1e6), value=full(value, 1e9))


def world_of(raw_open, raw, *, factor=None, value=None, volume=None, high=None, low=None, up=None, down=None, lists=None, docs=None, **kw) -> W.World:
    panel = panel_of(raw_open, raw, factor, value, volume)
    fill = lambda x, d: d if x is None else np.asarray(x, dtype=float)
    top, bottom = np.fmax(raw_open, raw).to_numpy(), np.fmin(raw_open, raw).to_numpy()
    flag = lambda x: np.zeros(raw.shape, dtype=bool) if x is None else np.asarray(x, dtype=bool)
    extra = P.Extra(high=fill(high, top), low=fill(low, bottom), up=flag(up), down=flag(down), cap=np.full(raw.shape, np.nan), names={})
    t = C.table(blank(docs))
    com = C.build(t, panel.raw, panel.factor)
    div, _ = payouts.table(com)
    return W.build(panel, extra, lists or lists_of(raw.index, raw.columns), com, P.of(panel, extra, div, adjusted=(panel.open, panel.close)), **kw)


def blank(docs) -> pd.DataFrame:
    raw = pd.DataFrame(docs if docs is not None else [])
    for c in C.WANTED:
        if c not in raw:
            raw[c] = ""
    return raw.fillna("").astype(str)


def flat(index, codes, close: float = 1000.0) -> pd.DataFrame:
    return pd.DataFrame(close, index=index, columns=list(codes), dtype=float)


def known(w: W.World, s: int, **values) -> None:
    """s の夜に分かっている会社の数字を、置きかえる（選び方だけを試すため）。書かなかった数字は、前のまま。"""
    k = w.company.as_of(s)
    for name, x in values.items():
        if name not in k.v:
            raise KeyError(name)
        k.v[name] = np.broadcast_to(np.asarray(x, dtype=float), (len(w.codes),)).copy()
