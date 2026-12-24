"""朝いちばんの値段で売り買いする数え方の土台（docs/jquants_added.md 1.1・1.2・1.5）。

「t の日の分」＝ t の朝いちばんの値段から、次の営業日の朝いちばんの値段まで（昼の分と、その夜の分）。値段の表の作り方と分割の直しは、
登録済みの 6 つ（cfdbot/survivorship.py）のものをそのまま使い、ここでは、高値・安値・上限と下限の印・時価総額を足すだけ。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from .. import jquants as J
from .. import recheck as R
from .. import survivorship as S

GAP = S.GAP                                 # 値段の無いまま待つ営業日（1.5）。これを超えたら、現金とみなす・戻ってきても別の会社
CLIP = S.CLIP                               # 昼の分・夜の分を、それぞれ ±30% にそろえる（1.5）
COLUMNS = {"high": ("H", "High"), "low": ("L", "Low"), "up": ("UL", "UpperLimit"), "down": ("LL", "LowerLimit"), "cap": ("MktCap",)}
MUST = ("high", "low", "up", "down")        # 無いと、買えなかった会社・売れなかった会社を見分けられない（時価総額は、無くなる予定があるので、無くてもよい）
MILLION = 1e6                               # 日足の時価総額は、百万円（1.4。2026-12-25 の点検で、けたを見て決めた）
VERSION = 2                                 # 足し分の表の作り方を変えたら上げる（2 ＝ 時価総額を、円に直して持つ）


@dataclass
class Extra:
    """日足の、足し分の項目（日 × 会社。S.Panel と同じ並び）。"""

    high: np.ndarray
    low: np.ndarray
    up: np.ndarray                          # その日、値幅の上限に当たった
    down: np.ndarray                        # 下限に当たった
    cap: np.ndarray                         # 日足に付いている時価総額（円に直した。点検で見くらべるだけ）
    names: dict[str, str | None]            # 項目の、実際の名前


@dataclass
class Prices:
    """朝から朝までの値打ち。行は営業日（grow だけは、データの最後の日の昼の分の後まで、1 行多い）、列は会社。"""

    index: pd.DatetimeIndex
    codes: pd.Index
    grow: np.ndarray                        # その朝の値打ちの積み上げ（配当込み）。b に買った会社の t の朝の値打ち ＝ grow[t] / grow[b]
    stop: np.ndarray                        # その会社の値打ちが止まる行（後で同じコードを別の会社が使う、その最初の行。無ければ行の数）
    sell_at: np.ndarray                     # その日の朝に売ると、どの行の朝の値段になるか（1.5「売れなかった株」）
    priced: np.ndarray                      # その日の朝の値段がある
    can_buy: np.ndarray                     # その日の朝に買える（1.2「買えなかった会社」に当たらない）
    lives: np.ndarray                       # その日から 60 営業日のうちに値段が付く（1.2「もう値段の付かない会社」に当たらない）
    over: np.ndarray                        # その日の昼・夜の分のうち、±30% を超えた数（0〜2）
    unplaced: int                           # 足せなかった配当の数


# --------------------------------------------------------------------------- 日足の、ほかの項目
def load_extra(root: Path, panel: S.Panel, cache: bool = True, log: Callable[[str], None] | None = None) -> Extra:
    """高値・安値・上限と下限の印・時価総額を、panel と同じ日・同じ会社の並びで読む。`root/added_bars_<プラン>.npz` に置いて、次から使う。"""
    root = Path(root)
    idx, codes = panel.close.index, panel.close.columns
    base = S._signature(panel.plan, J.load_state(root))
    sig = hashlib.sha1(json.dumps([VERSION, sorted(COLUMNS.items()), base, len(idx), list(codes)]).encode()).hexdigest()
    f = root / f"added_bars_{panel.plan}.npz"
    got = _from_cache(f, sig) if cache and f.exists() else None
    if got is not None:
        return got
    shape = (len(idx), len(codes))
    mats = {k: np.zeros(shape, dtype=bool) if k in ("up", "down") else np.full(shape, np.nan) for k in COLUMNS}
    names: dict[str, str | None] = dict.fromkeys(COLUMNS)
    for i, day in enumerate(idx.strftime("%Y-%m-%d")):
        df = J.read_day(root, "bars", day)
        cols = [str(c) for c in df.columns]
        fld = {k: J.pick(cols, *v) for k, v in COLUMNS.items()}
        missing = [COLUMNS[k][0] for k in MUST if fld[k] is None]
        if missing:
            raise J.Stop(f"{day} の日足に、足す検証に要る項目が無い: {'・'.join(missing)}（ある項目: {'、'.join(cols)}）")
        names.update({k: v for k, v in fld.items() if v is not None and names[k] is None})
        j = codes.get_indexer(df[J.pick(cols, "Code", "LocalCode")].astype(str))
        ok = j >= 0
        for k, name in fld.items():
            if name:
                v = pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=float)[ok]
                mats[k][i, j[ok]] = v == 1 if k in ("up", "down") else v * MILLION if k == "cap" else v
        if log and (i + 1) % 500 == 0:
            log(f"  高値・安値などを読んでいる… {i + 1:,}/{len(idx):,} 日")
    tmp = f.with_name(f.stem + ".tmp.npz")
    np.savez_compressed(tmp, sig=np.array(sig), names=np.array(json.dumps(names)), **mats)
    tmp.replace(f)
    return Extra(names=names, **mats)


def _from_cache(f: Path, sig: str) -> Extra | None:
    try:
        with np.load(f, allow_pickle=False) as z:
            if str(z["sig"]) != sig:
                return None
            return Extra(names=json.loads(str(z["names"])), **{k: z[k] for k in COLUMNS})
    except (OSError, ValueError, KeyError):
        return None                         # 壊れた・古い形の置き場は、読み直して作り直す


def narrow(panel: S.Panel, extra: Extra, codes) -> tuple[S.Panel, Extra]:
    """使う会社だけの列にする（投資信託などを落として、メモリと時間を減らす）。"""
    j = panel.close.columns.get_indexer(list(codes))
    if (j < 0).any():
        raise ValueError("値段の表に無い会社がある")
    frames = {k: getattr(panel, k).iloc[:, j] for k in S.BARS}
    return replace(panel, **frames), replace(extra, **{k: getattr(extra, k)[:, j] for k in COLUMNS})


# --------------------------------------------------------------------------- 値打ちの表
def _next(on: np.ndarray, missing: int) -> np.ndarray:
    """その行か、それより後で、最初に on が真になる行（無ければ missing）。"""
    rows = np.arange(len(on), dtype=np.int32)[:, None]
    return np.minimum.accumulate(np.where(on, rows, np.int32(missing))[::-1], axis=0)[::-1]


def _stops(close: pd.DataFrame) -> np.ndarray:
    """その行より後で、同じコードを別の会社が使い始める、最初の行（無ければ行の数）。"""
    start = S.spell_starts(close)
    n = len(start)
    changed = np.zeros(start.shape, dtype=bool)
    changed[1:] = (start[1:] != start[:-1]) & (start[:-1] >= 0)
    nxt = _next(changed, n)
    return np.vstack([nxt[1:], np.full((1, start.shape[1]), n, dtype=np.int32)])


def _yield(dividends: pd.DataFrame | None, raw: pd.DataFrame, close: pd.DataFrame, stop: np.ndarray) -> tuple[np.ndarray, int]:
    """権利落ちの日に足す割合（1 株の配当 ÷ 前の営業日の実際の終値）と、足せなかった数。上場をやめた後（最後の終値の後）の分は足さない（1.5）。"""
    if dividends is None or not len(dividends):
        return np.zeros(raw.shape), 0
    y, unplaced = S.dividend_yield(dividends, raw)
    y = y.to_numpy(copy=True)
    i, j = np.nonzero(y)
    later = _next(close.notna().to_numpy(), len(close))[i, j]                    # 権利落ちの日か、それより後の、最初の終値
    mine = later < stop[np.maximum(i - 1, 0), j]                                  # 前の日に持っていた会社の値段として付いたか
    y[i[~mine], j[~mine]] = 0.0
    return y, unplaced + int((~mine).sum())


def build(open_: pd.DataFrame, close: pd.DataFrame, *, raw: pd.DataFrame, dividends: pd.DataFrame | None = None,
          raw_open: pd.DataFrame | None = None, high=None, low=None, up=None, down=None, clip: float | None = CLIP,
          at: str = "open", drop_last: int = 0) -> Prices:
    """調整後の始値・終値（open_・close）から、朝の値打ちの表を作る。

    raw_open・raw・high・low ＝ その日に実際に付いた値段（上限・下限に張り付いた日を見分ける）。up・down ＝ 上限・下限に当たった印。
    参考の列のために、±clip にそろえない（clip=None）・引けから引けまで（at="close"）・上場をやめる前の最後の drop_last 営業日を除く、もできる。
    """
    n, m = close.shape
    stop = _stops(close)
    held = close.ffill(limit=GAP).to_numpy(dtype=float)
    o, c = open_.to_numpy(dtype=float), close.to_numpy(dtype=float)
    before = np.vstack([np.full((1, m), np.nan), held[:-1]])
    y, unplaced = _yield(dividends, raw, close, stop)
    with np.errstate(divide="ignore", invalid="ignore"):
        night = np.where(np.isfinite(o), o / before - 1, 0.0) + y                 # 前の引け → その朝（権利落ちの分も）
        day = np.where(np.isfinite(o), c / o - 1, c / before - 1)                 # その朝 → その引け（始値の無い日は、前の引けから）
    night, day = np.nan_to_num(night, nan=0.0, posinf=0.0, neginf=0.0), np.nan_to_num(day, nan=0.0, posinf=0.0, neginf=0.0)
    if drop_last:
        out = R.last_days(close, drop_last)                                       # その日の昼と、その夜の分を数えない
        day[out] = 0.0
        night[1:][out[:-1]] = 0.0
    far_n, far_d = np.abs(night) > CLIP, np.abs(day) > CLIP
    if clip is not None:
        night, day = np.clip(night, -clip, clip), np.clip(day, -clip, clip)
    if at == "open":                                                              # t の分 ＝ t の昼 × その夜
        part = (1 + day) * np.vstack([1 + night[1:], np.ones((1, m))])
        over = far_d.astype(np.int8) + np.vstack([far_n[1:], np.zeros((1, m), dtype=bool)])
    else:                                                                         # t の引けから、次の引けまで
        part = np.vstack([(1 + night[1:]) * (1 + day[1:]), np.ones((1, m))])
        over = np.vstack([far_n[1:].astype(np.int8) + far_d[1:], np.zeros((1, m), dtype=np.int8)])
    grow = np.vstack([np.ones((1, m)), np.cumprod(part, axis=0)])
    price = np.isfinite(o if at == "open" else c)
    flat = np.zeros((n, m), dtype=bool)
    if up is not None or down is not None:
        ro, hi, lo, rc = (np.asarray(x, dtype=float) for x in (raw_open, high, low, raw))
        flat = (ro == rc) & (hi == rc) & (lo == rc)                               # 始値・高値・安値・終値が全部同じ
    stuck = lambda flag: flat & (np.nan_to_num(np.asarray(flag, dtype=float)) == 1) if flag is not None else np.zeros((n, m), dtype=bool)
    rows = np.arange(n, dtype=np.int32)[:, None]
    limit = np.minimum(np.minimum(rows + GAP, stop), n)                           # 60 営業日・別の会社になる行・データの終わり、の早いほう
    ordinary, any_price = _next(price & ~stuck(down), 10 * n + GAP), _next(np.isfinite(c) | np.isfinite(o), 10 * n + GAP)
    in_time = (ordinary <= rows + GAP) & (ordinary < stop)
    last = stop - (at != "open")                                                  # 引けの値打ちには、その行の昼の分がもう入っているので、別の会社になる 1 行前まで
    return Prices(index=close.index, codes=close.columns, grow=grow, stop=last, sell_at=np.where(in_time, ordinary, limit),
                  priced=price, can_buy=price & ~stuck(up), lives=(any_price <= rows + GAP) & (any_price < stop), over=over, unplaced=unplaced)


def of(panel: S.Panel, extra: Extra, dividends: pd.DataFrame | None = None,
       adjusted: tuple[pd.DataFrame, pd.DataFrame] | None = None, **kw) -> Prices:
    """取ったファイルの表から作る。adjusted ＝ 調整後の始値・終値（S.adjusted。渡せば、作り直さない）。"""
    open_, close = adjusted or S.adjusted(panel)[:2]
    return build(open_, close, raw=panel.raw, raw_open=panel.raw_open, high=extra.high, low=extra.low, up=extra.up, down=extra.down,
                 dividends=dividends, **kw)


def path(p: Prices, b: int, e: int, cols: np.ndarray, stay: np.ndarray) -> np.ndarray:
    """b の朝に買った会社（cols）の、b〜e の朝の値打ち（買った朝 = 1）。行は b〜e の日、列は cols。

    e の行は、stay（同じ枠の次の組でも続けて持つ）でなければ、実際に売れた朝の値打ち（1.5「売れなかった株」）。
    e がデータの終わり（行の数）なら、まだ売っていないので、最後の日の昼の分まで。
    """
    out = p.grow[b:e + 1][:, cols]                                                # 列を選んだ時点で、写しになる
    stop = p.stop[b, cols]
    for k in np.flatnonzero(stop < e):                                            # 途中で、同じコードが別の会社に使われた
        out[stop[k] - b:, k] = p.grow[stop[k], cols[k]]
    if e < len(p.index):
        sold = np.flatnonzero(~np.asarray(stay, dtype=bool))
        out[-1, sold] = p.grow[np.minimum(p.sell_at[e, cols[sold]], stop[sold]), cols[sold]]
    return out / p.grow[b, cols]
