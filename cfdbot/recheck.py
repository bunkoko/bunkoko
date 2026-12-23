"""生存者バイアスを取り除いて確かめ直す計算の部品: S-M2・S-F1（docs/survivorship.md 4.1〜4.3・8.2・8.3・8.8。段階 3 の 5〜7）。

cfdbot/survivorship.py が作る表（調整後の値段・その時点の TOPIX500・リターン）を受け取って、元の M2・F1 と同じ学び方・同じ売買の形で数える。
元（cfdbot/stocks_short.py・cfdbot/agents）と違うのは、順位・学習の行・上位 10%・比べる相手・でたらめな選び直しを、
「その日の対象のうち、その日に売買できる会社」の中で取ること（8.2 の 1）。入力の窓は、対象に入る前の値段も使う（8.2 の 2）。
持っている株は、対象から外れても・上場をやめても、決めた日数のあいだ帳に残す（4.1）。
ネットにはつながない。ここは部品で、判定の計算を 1 回だけ動かす入口と報告は、この後に足す。
"""

from __future__ import annotations

import json
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd

from . import dividends as D
from . import earnings_premium as EP
from . import fins_events as F
from . import jquants as J
from . import stocks as ST
from . import stocks_short as H
from . import survivorship as S
from .agents import evaluator as E
from .agents import extra as X
from .agents import manual as M
from .stats import expected_max_z
from .wide import core as W

START, SPLIT = "2010-01-01", "2018-01-01"   # 判定の期間の始まりと、前半・後半の境（4.2・4.3）
HOLD, COST = H.HOLD, H.COST                 # 5 日持つ・往復 0.10%（元のまま）
DRAWS, SEED, PASS = 300, 11, 0.95           # でたらめな選び直しの回数・乱数の種・「偶然より良い割合」の線
MIN_DAYS, MIN_NAMES = 500, 30               # 使っていない会社での確認の最低件数（4.1。延べと会社の数）
LAST_DAYS, NEAR_END = 5, 20                 # 参考: 上場をやめる前の最後の 5 取引日を除く（4.1）・±30% を超えた日のうち最後の 20 取引日の内（8.3）
E1_START, E1_SPLIT, E1_MIN = "2008-07-01", "2016-10-01", 300   # S-E1: 判定の始まり・前半（使っていない期間）と後半の境・その期間の事象の最低件数（4.4）
CLOSE_1530 = "2024-11-05"                   # 引けが 15:30 になった日（8.4 の R4）
LIQ_DAYS, LIQ_TRADED, LIQ_MEDIAN = 60, 55, 30_000_000   # S-E1s の売買しやすさの線（9.2・8.8 の 59）: 前の 60 営業日のうち 55 日以上に売買・売買代金のまん中が 3,000 万円以上
SMALL_MIN_MONTHS = 60                       # S-E1s: 月の数がこれに届かなければ、判定しない（8.8 の 61）


@dataclass
class World:
    """計算に使う表のひとそろい。列は、その時点の TOPIX500 か今の 490 社に、1 日でも入る会社。"""

    open: pd.DataFrame                      # 調整後の始値（配当は足さない）
    close: pd.DataFrame                     # 調整後の終値（配当は足さない）
    ret: dict                               # S.returns の返り値（配当を足さない列と、配当込みの列）
    pit: pd.DataFrame                       # その時点の TOPIX500（日 × 会社の真偽）
    now: pd.DataFrame                       # 対照: 今の 490 社（control_members）
    volume: pd.DataFrame | None = None      # 出来高（分割・併合の分をそろえた値）
    value: pd.DataFrame | None = None       # 売買代金
    dividends: bool = True                  # True: 配当込みが主。False: 代わりの主（権利落ちの多い日を除く。4.1）

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def r(self) -> np.ndarray:
        """損益と比べる相手に使う、1 日の値動き（±30% にそろえた列）。"""
        return self.ret["cc_div" if self.dividends else "cc"].to_numpy(dtype=float)

    @property
    def r_raw(self) -> np.ndarray:
        """±30% にそろえない列（答えと、8.3 の参考）。"""
        return self.ret["cc_div_raw" if self.dividends else "cc_raw"].to_numpy(dtype=float)

    @property
    def skip(self) -> np.ndarray | None:
        """配当を使えないときに、帳と比べる相手の両方から除く日（配当込みが主なら、除く日は無い）。"""
        return None if self.dividends else S.ex_window(self.index)


# --------------------------------------------------------------------------- 表を作る
def control_members(close: pd.DataFrame, current, universe_days) -> pd.DataFrame:
    """対照（今の 490 社）の、日 × 会社の真偽の表。

    同じコードを前に別の会社が使っていた分は入れない（最後の続きだけ。8.8 の 12）。時点ごとの版と同じ期間・同じ学習の長さにするため、
    その時点の TOPIX500 がある日だけ（4.1）。
    """
    starts = S.spell_starts(close)
    same = (starts >= 0) & (starts == starts[-1][None, :])
    on = same & np.asarray(current, dtype=bool)[None, :] & np.asarray(universe_days, dtype=bool)[:, None]
    return pd.DataFrame(on, index=close.index, columns=close.columns)


def _world(panel: S.Panel, open_: pd.DataFrame, close: pd.DataFrame, pit: pd.DataFrame, now: pd.DataFrame,
           dividends: pd.DataFrame | None, use_dividends: bool | None) -> World:
    """対象の表（pit・now）に 1 日でも入る会社だけの列で、計算に使う表を作る。"""
    cols = close.columns[pit.to_numpy().any(axis=0) | now.to_numpy().any(axis=0)]
    o, c, raw = open_[cols], close[cols], panel.raw[cols]
    div = None if dividends is None else dividends[dividends["code"].astype(str).isin(set(cols))]
    ratio = (raw / c).where((raw > 0) & (c > 0))                 # 分割・併合の前の出来高を、今の株数の単位にそろえる
    return World(open=o, close=c, ret=S.returns(o, c, raw, div), pit=pit[cols], now=now[cols], volume=panel.volume[cols] * ratio,
                 value=panel.value[cols], dividends=(dividends is not None) if use_dividends is None else bool(use_dividends))


def build(panel: S.Panel, lists: dict[str, pd.DataFrame], tickers, dividends: pd.DataFrame | None = None,
          use_dividends: bool | None = None, prices: tuple[pd.DataFrame, pd.DataFrame] | None = None) -> World:
    """取ったファイルの表（S.load_panel）と月末の一覧から、計算に使う表を作る。

    dividends（code・ex_date・amount）を渡さなければ、代わりの主（4.1）。渡しても、8.2 の 4 の「取れた」の線に届かなければ
    use_dividends=False で代わりの主にする（配当込みの列は、参考のために残る）。prices ＝ 調整後の始値・終値（S.adjusted。渡せば、作り直さない）。
    """
    open_, close = prices or S.adjusted(panel)[:2]
    pit = S.topix500(lists, close.index, close.columns)
    now = control_members(close, S.current_members(close.columns, tickers), pit.to_numpy().any(axis=1))
    return _world(panel, open_, close, pit, now, dividends, use_dividends)


def liquid(value: pd.DataFrame, days: int = LIQ_DAYS, traded: int = LIQ_TRADED, median: float = LIQ_MEDIAN) -> pd.DataFrame:
    """売買しやすさの線（8.8 の 59 の (c)）: 前の営業日までの days 営業日のうち、売買代金が 0 より大きい日が traded 日以上あり、
    かつ、その days 日の 1 日の売買代金のまん中（売買の無い日は 0 円）が median 以上。その日の分は入れない（判断の時刻には、まだ分からない）。
    """
    v = value.fillna(0.0)
    on = (v > 0).astype(float).rolling(days).sum() >= traded
    mid = v.rolling(days).median() >= median
    return (on & mid).shift(1, fill_value=False).astype(bool)


def build_small(panel: S.Panel, lists: dict[str, pd.DataFrame], dividends: pd.DataFrame | None = None, use_dividends: bool | None = None,
                prices: tuple[pd.DataFrame, pd.DataFrame] | None = None) -> World:
    """S-E1s の表（9.2・8.8 の 59）。対象（pit）＝ その時点で TOPIX500 に入っていない株の市場の会社のうち、売買しやすさの線を通った会社。

    列は、1 日でも対象に入る会社。対照（now）は無い（全部が偽）。配当の扱いは build と同じ。
    """
    bare = S.list_oddities(lists)["no_market"]
    if bare:
        raise J.Stop(f"市場区分の項目が無い一覧 {len(bare)}（{'、'.join(bare[:5])}{' ほか' if len(bare) > 5 else ''}）。株の市場の会社を選べない（8.8 の 59）")
    open_, close = prices or S.adjusted(panel)[:2]
    value = panel.value.reindex(index=close.index, columns=close.columns)
    pit = S.small_listed(lists, close.index, close.columns) & liquid(value, LIQ_DAYS, LIQ_TRADED, LIQ_MEDIAN)
    return _world(panel, open_, close, pit, pit & False, dividends, use_dividends)


def eligible(w: World, member: pd.DataFrame) -> pd.DataFrame:
    """その日の対象のうち、その日に売買できる会社（8.2 の 1・8.8 の 2）。順位・学習の行・上位 10%・比べる相手・でたらめな選び直しの母集団。"""
    return member & w.ret["priced"]


# --------------------------------------------------------------------------- 入力と答え（元の H.features・H.targets と同じ作り）
def volume_inputs(w: World) -> dict[str, pd.DataFrame]:
    """出来高の入力 5 個（docs/agents.md 11.4。元の X.volume_features をそのまま使う）。売買代金は J-Quants の値をそのまま。"""
    vol = w.volume.where(w.volume > 0)
    return X.volume_features(w.ret["cc"], w.value.where(w.value > 0) / vol, w.volume)


def inputs(w: World, member: pd.DataFrame, extra: dict[str, pd.DataFrame] | None = None) -> tuple[list[str], np.ndarray]:
    """入力（日 × 会社 × 入力）。元の 24 個（H.features）と同じ作りで、順位と市場の平均だけを、その日の対象の中で取る。

    会社ごとの値は、配当を足さない列から、対象に入る前の値段も使って作る（8.2 の 2・4）。取引の無い日は値動き 0 として窓に入れる。
    同じコードを前に使っていた会社の値段は見ない（8.8 の 12）。extra（名前 → 日 × 会社）は、同じく順位にして、24 個の後ろに足す（F1）。
    """
    elig = eligible(w, member)
    night, day, cc, close = w.ret["night"], w.ret["day"], w.ret["cc"], w.close
    prev = close.ffill(limit=S.GAP).shift(1)
    starts = S.spell_starts(close)
    born = np.vstack([np.full((1, starts.shape[1]), -1), starts[:-1]])            # 前の日の時点での「続きの始まり」
    row = np.arange(len(close))[:, None]

    def stock():
        for k in H.WINDOWS:
            yield f"night_{k}", lambda k=k: night.rolling(k, min_periods=k).mean()
            yield f"day_{k}", lambda k=k: day.shift(1).rolling(k, min_periods=k).mean()
            yield f"ret_{k}", lambda k=k: np.log(prev / prev.shift(k)).where((born >= 0) & (row - 1 - k >= born))
        yield "gap", lambda: night
        yield "day_prev", lambda: day.shift(1)
        yield "vol_20", lambda: cc.shift(1).rolling(20, min_periods=20).std()
        yield "vol_60", lambda: cc.shift(1).rolling(60, min_periods=60).std()
        yield "night_day_vol", lambda: night.rolling(60, min_periods=60).std() / day.shift(1).rolling(60, min_periods=60).std()
        yield "high_dist", lambda: prev / prev.rolling(250, min_periods=250).max() - 1

    m_cc = cc.where(elig).mean(axis=1).shift(1)
    nxt = pd.Series(close.index, index=close.index).shift(-1)
    market = {"mkt_gap": night.where(elig).mean(axis=1), "mkt_ret_5": m_cc.rolling(5).sum(), "mkt_ret_20": m_cc.rolling(20).sum(),
              "mkt_vol_20": m_cc.rolling(20).std(), "weekday": pd.Series(close.index.day_of_week, index=close.index, dtype=float),
              "days_to_next": (nxt - close.index.to_series()).dt.days.fillna(1.0)}
    own = list(stock())
    more = [(k, lambda v=v: v.reindex(index=close.index, columns=close.columns)) for k, v in (extra or {}).items()]
    names = [k for k, _ in own] + list(market) + [k for k, _ in more]
    x = np.empty((len(close), close.shape[1], len(names)), dtype=np.float32)
    for k, make in own + more:
        x[:, :, names.index(k)] = H.rank_pct(make().where(elig)).to_numpy(dtype=np.float32)
    for k, v in market.items():
        x[:, :, names.index(k)] = v.to_numpy(dtype=np.float32)[:, None]
    return names, x


def answers(w: World, elig: pd.DataFrame, hold: int = HOLD) -> pd.DataFrame:
    """答え: これから hold 日のリターンの、その日の対象の中での順位。上場をやめた後は現金として数える（4.1）。

    配当込みが主なら配当込みの列から（8.2 の 4）。元と同じく、±30% にそろえる前の値動きで順位を取る。
    """
    raw = w.ret["cc_div_raw" if w.dividends else "cc_raw"]
    ahead = np.log1p(raw.clip(lower=-0.999999)).rolling(hold, min_periods=hold).sum().shift(-hold)
    return H.rank_pct(ahead.where(elig))


def scores(w: World, member: pd.DataFrame, extra: dict[str, pd.DataFrame] | None = None, first_year: int = H.FIRST_TEST_YEAR,
           params: dict | None = None, log: Callable[[str], None] = print) -> pd.DataFrame:
    """2010 年から毎年、その年より前（直前 6 営業日を除く）の、対象だった会社の行だけで学び直した予測（元の H.walk_forward をそのまま使う）。"""
    elig = eligible(w, member)
    _, x = inputs(w, member, extra)
    return H.walk_forward(x, answers(w, elig), elig.to_numpy(), first_year=first_year, embargo=H.EMBARGO, params=params, log=log)


# --------------------------------------------------------------------------- 損益（元の H.weights_pnl と同じ数え方）
def bench(r: np.ndarray, elig: np.ndarray) -> np.ndarray:
    """比べる相手: その日の対象のうち、その日に売買できる会社の、等金額の平均（1 社も無い日は 0）。"""
    return np.where(elig, np.nan_to_num(r), 0.0).sum(axis=1) / np.maximum(elig.sum(axis=1), 1)


def _gross(r0: np.ndarray, weights: np.ndarray, b: np.ndarray, skip: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    w = np.vstack([np.zeros((1, weights.shape[1])), weights[:-1]])               # 前の日の引けの後の重み
    gross = (w * r0).sum(axis=1) - w.sum(axis=1) * b
    return (gross if skip is None else np.where(skip, 0.0, gross)), w


def pnl(r: np.ndarray, weights: np.ndarray, b: np.ndarray, cost: float = 0.0, skip: np.ndarray | None = None, index=None) -> pd.DataFrame:
    """weights[t]（t 日の引けの後の重み）で t+1 日の値動きを受ける。gross = 持っている株の損益 − 持っている割合 × 比べる相手。

    値の無い株（上場をやめた後）は 0（現金）。対象から外れた株も、重みが残っているあいだは数える。skip の日は値動きを数えない
    （売り買いのコストは、その日の分も引く）。
    """
    gross, w = _gross(np.nan_to_num(r), weights, b, skip)
    turn = 0.5 * np.abs(np.diff(w, axis=0, prepend=np.zeros((1, w.shape[1])))).sum(axis=1)
    return pd.DataFrame({"gross": gross, "d": gross - cost * turn, "turnover": turn, "invested": w.sum(axis=1)}, index=index)


def entries(w: World, sel: np.ndarray) -> np.ndarray:
    """配当を使えないときは、除く日に始まる組み入れを作らない（4.1）。"""
    return sel if w.skip is None else sel & ~w.skip[:, None]


def book(w: World, sel: np.ndarray, elig: np.ndarray, cost: float = COST, r: np.ndarray | None = None) -> pd.DataFrame:
    """選んだ株を 5 日持つ帳（毎日 1/5 ずつ入れ替え）の、日ごとの損益。r を渡すと、その値動きで数える（参考の列）。"""
    r = w.r if r is None else r
    return pnl(r, H.cohort_weights(sel, HOLD), bench(r, elig), cost, w.skip, w.index)


# --------------------------------------------------------------------------- S-M2 と S-F1（片方の対象について）
def arm(w: World, score: pd.DataFrame, elig: pd.DataFrame, draws: int = DRAWS, seed: int = SEED) -> dict:
    """点数の上位 10% を 5 日持つ帳（S-M2）。偶然との比べは、同じ日に同じ数を、その日の対象からでたらめに選ぶ（元の M2 と同じ）。"""
    e = elig.to_numpy()
    sel = entries(w, H.top_share(score, elig))
    m = np.asarray(w.index >= START)
    r0, b, skip = np.nan_to_num(w.r), bench(w.r, e), w.skip
    p = pnl(w.r, H.cohort_weights(sel, HOLD), b, COST, skip, w.index)
    rng = np.random.default_rng(seed)
    null = np.array([_gross(r0, H.cohort_weights(H.random_like(sel, e, rng), HOLD), b, skip)[0][m].mean() for _ in range(draws)])
    real = float(p["gross"].to_numpy()[m].mean())
    return {"elig": e, "score": score.to_numpy(dtype=float), "sel": sel, "pnl": p, "daily": p["d"][m], "d": ST.month_sum(p["d"][m]),
            "real": real, "null": null, "placebo": float(np.mean(null < real)) if draws else None}


def compare(w: World, score: pd.DataFrame, base: dict, draws: int = DRAWS, seed: int = SEED) -> dict:
    """入力を足した版 − 今の版（S-F1）。d は 2 つの帳の d の差。偶然との比べは、2 つの版の点数の差を、その日の会社の間で
    でたらめに付け替えて選び直す（元の F1 と同じ。scripts/agents.py）。"""
    e, old = base["elig"], base["score"]
    new = score.to_numpy(dtype=float)
    out_days = None if w.skip is None else ~w.skip[:, None]

    def top(values: np.ndarray, i0: int = 0) -> np.ndarray:
        s = E.top_k(values, H.TOP_SHARE, H.MIN_VALID)
        return s if out_days is None else s & out_days[i0:]

    sel = top(new)
    r0, b = np.nan_to_num(w.r), bench(w.r, e)
    p = pnl(w.r, H.cohort_weights(sel, HOLD), b, COST, w.skip, w.index)
    i0 = int(w.index.searchsorted(pd.Timestamp(START)))
    skip = None if w.skip is None else w.skip[i0:]

    def gross(bk: np.ndarray) -> float:                                           # START からだけの表にして数える（本物も同じ数え方）
        return float(_gross(r0[i0:], H.cohort_weights(bk, HOLD), b[i0:], skip)[0].mean())

    base_gross, diff = gross(base["sel"][i0:]), (new - old)[i0:]
    rng = np.random.default_rng(seed)
    null = np.array([gross(top(old[i0:] + E.shuffle_rows(diff, rng), i0)) - base_gross for _ in range(draws)])
    real = gross(sel[i0:]) - base_gross
    daily = p["d"] - base["pnl"]["d"]
    daily = daily[daily.index >= START]
    return {"elig": e, "score": new, "sel": sel, "pnl": p, "daily": daily, "d": daily.resample("ME").sum(), "real": real, "null": null,
            "placebo": float(np.mean(null < real)) if draws else None}


# --------------------------------------------------------------------------- 使っていない会社での確認・偏りの大きさ・判定（4.1・8.2 の 7）
def forward_excess(r: np.ndarray, b: np.ndarray, hold: int = HOLD, skip: np.ndarray | None = None) -> np.ndarray:
    """t 日の引けから hold 営業日後の引けまでの「株 − その日の対象の平均」の合計（日 × 会社）。先が足りない所は NaN。

    値の無い日（上場をやめた後）は現金（0）として数える。skip の日の分は数えない。
    """
    ex = np.nan_to_num(r) - b[:, None]
    if skip is not None:
        ex[skip] = 0.0
    cs = np.cumsum(ex, axis=0)
    out = np.full(ex.shape, np.nan)
    out[:-hold] = cs[hold:] - cs[:-hold]
    return out


def confirm(w: World, sel: np.ndarray, elig: pd.DataFrame | np.ndarray, draws: int = DRAWS, seed: int = SEED + 1,
            fx: np.ndarray | None = None) -> dict:
    """使っていない会社での確認（4.1）。時点ごとの版が選んだ株のうち、今の 490 社に入っていない会社の株（選び直さない）の、
    その後 5 日の「株 − 対象の平均」の平均を、同じ日に同じ数を、今の 490 社に入っていない対象の会社からでたらめに選んだ場合と比べる。

    fx を渡すと、その表（選んだ日 × 会社の、持つあいだの「株 − 対象の平均」。数えない所は NaN）で比べる（週 1 回の形）。
    """
    e = np.asarray(elig, dtype=bool)
    fx = forward_excess(w.r, bench(w.r, e), HOLD, w.skip) if fx is None else fx
    pool = e & ~w.now.to_numpy() & np.asarray(w.index >= START)[:, None] & np.isfinite(fx)
    chosen = sel & pool
    days, names = int(chosen.sum()), int(chosen.any(axis=0).sum())
    out = {"days": days, "names": names, "pool": int(pool.sum()), "real": float("nan"), "null": np.array([]), "share": None, "status": "判定できない"}
    if days == 0:
        return out
    k = chosen.sum(axis=1)
    rng = np.random.default_rng(seed)
    real = float(fx[chosen].mean())
    null = np.array([fx[E.random_among(pool, k, rng)].mean() for _ in range(draws)])
    share = float(np.mean(null < real)) if draws else None
    if days >= MIN_DAYS and names >= MIN_NAMES and share is not None:
        out["status"] = "通る" if share >= PASS else "通らない"
    return {**out, "real": real, "null": null, "share": share}


def bias(d_now: pd.Series, d_pit: pd.Series) -> dict:
    """偏りの大きさ: 「対照の版の d − 時点ごとの版の d」の月ごとの差の平均と t 値（4.1。両方にある月だけ）。"""
    x = (d_now - d_pit).dropna()
    return {"n": len(x), "mean": float(x.mean()) if len(x) else float("nan"), "t": ST.t_value(x)}


def verdicts(d: pd.Series, placebo: float | None, n_trials: int, split: str = SPLIT) -> dict:
    """判定の 4 つの条件（docs/stocks.md 5 章）。

    verdict は登録どおり（全期間の t 値の線は、試した数 n_trials の基準。8.2 の 7）、verdict_first は「1 回目として」
    （全期間も 1.65。CLAUDE.md の 2026-11-12 の決め）。どちらを判定にするかは、計算の前に利用者が決める。
    """
    d = d.dropna()
    if len(d) < 3:
        return {"n": len(d), "verdict": "判定できない", "verdict_first": "判定できない", "placebo": placebo, "pass3": False}
    j = ST.judge(d, split, n_trials, placebo)
    c1 = bool(np.isfinite(j["mean1"]) and np.isfinite(j["mean2"]) and j["mean1"] > 0 and j["mean2"] > 0)
    c4 = placebo is None or placebo >= PASS
    pass3 = bool(c1 and j["t2"] >= ST.T_MIN and j["t"] >= ST.T_MIN)             # 条件 ①〜③（「偶然でもいくつ通るか」で数える）
    if pass3 and c4:
        first = "使えそう"
    else:
        first = "まだ判断できない" if c1 and c4 and j["t"] >= ST.T_MIN else "使えない"
    return {**j, "verdict_first": first, "pass3": pass3}


# --------------------------------------------------------------------------- 判定の後の分かれ道（4.5 の表・8.2 の 8 の表・8.3・8.4）
WORDS = ("使えそう", "まだ判断できない", "使えない")            # 判定の言葉（良い順）
CHECKS = ("通る", "通らない", "判定できない")                   # 使っていない会社（期間）での確認
ROWS = {
    "候補": "少額の本番の候補（4.5 の 1 行目）。コスト・約定の決まりを確かめてから、利用者に選択肢として出す",
    "続ける": "先のデータ（台帳）を続ける。お金は入れない（4.5 の 2 行目）",
    "確認できない": "使っていない会社（期間）での確認が、件数が足りず判定できない。候補にはしない。先のデータを続ける（4.5 の 3 行目）",
    "偏りの産物": "生存者バイアスの産物として閉じる（4.5 の 4 行目。同じデータ・同じ学習の長さで、今の 490 社だけなら効いて見え、時点ごとでは消えた）。"
                  "お金を入れる検討から外す（記録は続けてよい）",
    "頑健でない": "閉じる（4.5 の 5 行目）。理由は「データの出所・学習の長さ・配当の扱いを変えただけで消える（頑健でない）」。生存者バイアスのせいとは書かない",
    "確かめられなかった": "候補にしない。お金は入れない（8.2 の 8）。理由は「使っていない会社（期間）で確かめられなかった」。"
                          "対照の版も弱いので、偏りのせいとは言えない。お金を入れる検討から外す（記録は続けてよい）",
    "閉じる": "閉じる（理由は決められない。8.2 の 8: 対照の版を計算できなかったので、4.5 の 4 行目か 5 行目かを決めない）",
    "土台が閉じた": "候補にしない（8.2 の 8・8.5）。土台の S-M2 が閉じたので、その点数を使う形だけでは使えない。結果は記録する",
    "判定しない": "判定しない（月の数が足りず、判定の言葉を出せない）",
}
CLOSED = ("偏りの産物", "頑健でない", "確かめられなかった", "閉じる", "土台が閉じた")   # 「閉じた」と読む行（8.8 の 35）


def outcome(verdict: str, check: str, control: str | None, base_closed: bool = False,
            unclipped_mean: float | None = None, tradable_mean: float | None = None, blocks: tuple[str, ...] = ()) -> dict:
    """判定の後、4.5 の表と 8.2 の 8 の表のどの行に当たるか。

    verdict ＝ 時点ごとの版の判定、check ＝ 使っていない会社（期間）での確認、control ＝ 対照の版の判定（計算できなければ None）。
    base_closed ＝ 入力を足す形（S-F1）で、土台の S-M2 が閉じた。unclipped_mean ＝ 切り捨てない版の全期間の d の平均（8.3）。
    tradable_mean ＝ 運用で買える開示だけの版の全期間の d の平均（S-E1 の R1。8.4）。
    blocks ＝ お金を入れる検討に進めない、ほかの理由（S-J7 の点検の印。8.8 の 66）。判定の言葉と行は変えない。
    返すのは row（行の名前）・text（どうするか）・closed（閉じたと読むか）・money（お金を入れる検討に進めるか）。
    """
    if check not in CHECKS:
        raise ValueError(f"確認の言葉が違う: {check!r}")
    if verdict not in WORDS:
        row = "判定しない"
    elif verdict != WORDS[2] and check == CHECKS[0]:
        row = "候補" if verdict == WORDS[0] else "続ける"
    elif verdict != WORDS[2] and check == CHECKS[2]:
        row = "確認できない"
    elif control not in WORDS:
        row = "閉じる"
    elif control != WORDS[2]:
        row = "偏りの産物"
    else:
        row = "頑健でない" if verdict == WORDS[2] else "確かめられなかった"
    if base_closed and row in ("候補", "続ける", "確認できない"):       # 自分で閉じた行は、その理由のまま書く
        row = "土台が閉じた"
    notes, money = [], row == "候補"
    if row in ("候補", "続ける") and control == WORDS[2]:
        notes.append("偏りの大きさがマイナスに出た（見込みと逆）。データの出所・学習の長さの違いを先に疑う（8.2 の 8）")
    if row in ("候補", "続ける", "確認できない"):
        if unclipped_mean is not None and not unclipped_mean > 0:
            notes.append("切り捨てない版の全期間の平均が 0 以下: 「切り捨てに頼った利益」。少額の本番の候補にはしない（8.3）")
            money = False
        if tradable_mean is not None and not tradable_mean > 0:
            notes.append("運用で買える開示だけの版（R1）の全期間の平均がプラスでない: 「運用で買える形では利益が見えていない」。少額の本番の候補にはしない（8.4）")
            money = False
        if blocks:
            notes += list(blocks)
            money = False
    return {"row": row, "text": "。".join([ROWS[row], *notes]), "closed": row in CLOSED, "money": money}


# --------------------------------------------------------------------------- 参考の列（判定しない。4.1・8.3）
def last_days(close: pd.DataFrame, n: int) -> np.ndarray:
    """上場をやめた会社の、最後の n 営業日（最後に値段のあった日を含む）。表の最後の日まで値段のある会社には付かない。

    同じコードを後で別の会社が使うとき（8.8 の 12）は、前の会社の最後の日にも付く。
    """
    has = close.notna().to_numpy()
    size = len(close)
    far = size + S.GAP + 2
    rows = np.arange(size)[:, None]
    nxt = np.minimum.accumulate(np.where(has, rows, far)[::-1], axis=0)[::-1]      # その日以後で、最初に値段のある行
    after = np.vstack([nxt[1:], np.full((1, has.shape[1]), far)])                 # その日より後で、最初に値段のある行
    end = has & (after - rows > S.GAP + 1) & (rows < size - 1)
    to_end = np.minimum.accumulate(np.where(end, rows, 10 * far)[::-1], axis=0)[::-1] - rows
    return to_end < n


def cohort_book(u: World, x: dict) -> np.ndarray:
    """点数の上位 10% を 5 日持つ帳の重み（u の決まりで。除く日に始まる組み入れは作らない）。"""
    return H.cohort_weights(entries(u, E.top_k(x["score"], H.TOP_SHARE, H.MIN_VALID)), HOLD)


def month_plain(daily: pd.Series) -> pd.Series:
    """日ごとの系列を月ごとに足す。持っていない月も、0 の月として残す（元の E1 と同じ。8.8 の 52）。"""
    return daily.resample("ME").sum()


def _stat(d: pd.Series, split: str | None = None) -> dict:
    """月ごとの系列の、月の数・平均・t 値（split を渡すと、その日より前・その日からの平均も）。"""
    d = d.dropna()
    mean = lambda x: float(x.mean()) if len(x) else float("nan")
    out = {"n": len(d), "mean": mean(d), "t": ST.t_value(d)}
    if split is not None:
        out.update(mean1=mean(d[d.index < pd.Timestamp(split)]), mean2=mean(d[d.index >= pd.Timestamp(split)]))
    return out


def reference_d(w: World, a: dict, base: dict | None = None, r: np.ndarray | None = None, rule: World | None = None,
                weights: Callable[[World, dict], np.ndarray] = cohort_book, start: str = START,
                monthly: Callable[[pd.Series], pd.Series] = ST.month_sum) -> pd.Series:
    """同じ点数のまま、損益の数え方だけを替えた d（月ごと）。base を渡すと、差（入力を足した版 − 今の版）で数える。

    r: 値動きの列を替える（切り捨てない列など。比べる相手も同じ列から作る）。rule: 配当の扱いを替えた World（除く日が変わる）。
    weights: 帳の重みの作り方（既定は 5 日持つ形。週 1 回の形は weekly_book）。start・monthly: 判定の期間の始まりと、月の数え方（検証ごとの決まり）。
    """
    u = rule or w
    r = u.r if r is None else r

    def daily(x: dict) -> pd.Series:
        return pnl(r, weights(u, x), bench(r, x["elig"]), COST, u.skip, u.index)["d"]

    if base is None:
        return monthly(daily(a)[w.index >= start])
    diff = daily(a) - daily(base)
    return diff[diff.index >= start].resample("ME").sum()


def references(w: World, a: dict, base: dict | None = None, weights: Callable[[World, dict], np.ndarray] = cohort_book,
               start: str = START, monthly: Callable[[pd.Series], pd.Series] = ST.month_sum) -> dict:
    """参考の数字（判定しない・試した数に入れない）。

    - unclipped: ±30% にそろえない版（8.3）。big は、持っていた株の延べのうち ±30% を超えた日の数（うち下側・うち上場をやめる前の 20 営業日の内）
    - last_days: 上場をやめた会社の最後の 5 営業日の値動きを数えない版（4.1）
    - other_dividends: 配当のもう一方の作り方（4.1）。配当金のデータが無いときは None
    """
    def ref(**how) -> dict:
        return _stat(reference_d(w, a, base, weights=weights, start=start, monthly=monthly, **how))

    raw = w.r_raw
    held = np.vstack([np.zeros((1, raw.shape[1]), dtype=bool), weights(w, a)[:-1] > 0]) & np.asarray(w.index >= start)[:, None]
    with np.errstate(invalid="ignore"):
        over = held & (np.abs(raw) > ST.CLIP)
        down = over & (raw < 0)
    out = {"unclipped": ref(r=raw),
           "big": {"held": int(held.sum()), "over": int(over.sum()), "down": int(down.sum()),
                   "near_end": int((over & last_days(w.close, NEAR_END)).sum())},
           "last_days": ref(r=np.where(last_days(w.close, LAST_DAYS), 0.0, w.r)), "other_dividends": None}
    if not w.dividends and not np.asarray(w.ret["yield"]).any():
        return out                                                               # 配当金のデータが無い: 配当込みの版は作れない
    out["other_dividends"] = ref(rule=replace(w, dividends=not w.dividends))
    return out


# --------------------------------------------------------------------------- S-M2b: 週 1 回・10 銘柄・1 日遅れ（8.5。docs/agents.md 13.2 の M2b）
week_starts = M.week_starts


def weekly_entries(w: World, picks: np.ndarray, starts: np.ndarray) -> np.ndarray:
    """配当を使えないときは、買う日（選んだ次の営業日）が除く日に当たる週の組み入れを作らない（その週は現金）。"""
    if w.skip is None:
        return picks
    out = picks.copy()
    buys = starts + M.DELAY
    inside = buys < len(w.skip)
    out[starts[inside][w.skip[buys[inside]]]] = False
    return out


def weekly_book(u: World, x: dict) -> np.ndarray:
    """週の最初の営業日に選んだ 10 銘柄を、次の営業日の引けで等分に買い、次の週の買いの日の引けまで持つ帳の重み（元の M.weekly_weights）。"""
    return M.weekly_weights(weekly_entries(u, x["picks"], x["starts"]), x["starts"])


def weekly_forward(r: np.ndarray, b: np.ndarray, starts: np.ndarray, delay: int = M.DELAY, skip: np.ndarray | None = None) -> np.ndarray:
    """週の最初の営業日 s に選んだ株の、持つあいだ（s+delay 日の引け → 次の週の買いの日の引け）の「株 − その日の対象の平均」の合計。

    日 × 会社。値は s の行だけ（ほかの行と、次の買いの日が表に無い最後の週は NaN）。値の無い日は現金（0）、skip の日の分は数えない。
    """
    ex = np.nan_to_num(r) - b[:, None]
    if skip is not None:
        ex[skip] = 0.0
    cs = np.cumsum(ex, axis=0)
    out = np.full(ex.shape, np.nan)
    for s, nxt in pairwise(starts):
        if nxt + delay < len(ex):
            out[s] = cs[nxt + delay] - cs[s + delay]
    return out


def weekly_arm(w: World, score: pd.DataFrame, elig: pd.DataFrame, draws: int = DRAWS, seed: int = SEED) -> dict:
    """S-M2 の点数の、週の最初の営業日の上位 10 銘柄を持つ帳（S-M2b）。偶然との比べは、同じ日に同じ数を、その日の対象からでたらめに選ぶ（元と同じ）。"""
    e = elig.to_numpy()
    picks, starts = M.weekly_selection(score, elig)
    out = {"elig": e, "score": score.to_numpy(dtype=float), "picks": picks, "starts": starts}
    sel = weekly_entries(w, picks, starts)
    m = np.asarray(w.index >= START)
    r0, b, skip = np.nan_to_num(w.r), bench(w.r, e), w.skip
    p = pnl(w.r, M.weekly_weights(sel, starts), b, COST, skip, w.index)
    rng = np.random.default_rng(seed)
    null = np.array([_gross(r0, M.weekly_weights(H.random_like(sel, e, rng), starts), b, skip)[0][m].mean() for _ in range(draws)])
    real = float(p["gross"].to_numpy()[m].mean())
    return {**out, "sel": sel, "pnl": p, "daily": p["d"][m], "d": ST.month_sum(p["d"][m]), "real": real, "null": null,
            "placebo": float(np.mean(null < real)) if draws else None}


# --------------------------------------------------------------------------- S-E1: 予想を 5% 以上引き上げた後に 5 日（4.4・8.2 の 6・8.4）
def event_tables(w: World, ev: pd.DataFrame) -> dict[str, np.ndarray]:
    """事象の表（F.events）→ 株 × 判断の日の真偽の表（w の日と会社の並びで）。"""
    return F.day_tables(F.decide(ev, w.index, w.close.columns), w.close.shape)


def event_book(u: World, x: dict) -> np.ndarray:
    """事象のあった株を 5 日持つ帳の重み（u の決まりで。除く日に始まる組み入れは作らない）。"""
    return H.cohort_weights(entries(u, x["picked"]), HOLD)


def event_arm(w: World, up: np.ndarray, pool: np.ndarray, elig: pd.DataFrame | np.ndarray, draws: int = DRAWS, seed: int = SEED,
              start: str = E1_START) -> dict:
    """引き上げのあった株（up）を、判断の日の引けで買って 5 日持つ帳（毎日 1/5 ずつ入れ替え・往復 0.10%。元の E1 と同じ形）。

    事象にするのは、判断の日に、その日の対象で売買できる会社だけ。偶然との比べは、同じ判断の日に、決算短信か業績予想の修正のあった
    対象の会社（pool）から、同じ数をでたらめに選ぶ（8.2 の 6）。月ごとの d は、元の E1 と同じ（start からの日ごとの d を月ごとに足す。事象の無い月は 0）。
    null_daily は、でたらめの回ごとの、日ごとの「帳 − 比べる相手」（期間を分けた確認に使う）。
    """
    e = np.asarray(elig, dtype=bool)
    picked, pool = up & e, pool & e
    sel = entries(w, picked)
    m = np.asarray(w.index >= start)
    r0, b, skip = np.nan_to_num(w.r), bench(w.r, e), w.skip
    p = pnl(w.r, H.cohort_weights(sel, HOLD), b, COST, skip, w.index)
    rng = np.random.default_rng(seed)
    k = sel.sum(axis=1)
    null = np.array([_gross(r0, H.cohort_weights(E.random_among(pool, k, rng), HOLD), b, skip)[0] for _ in range(draws)]).reshape(draws, len(m))
    daily = p["d"][m]
    real = float(p["gross"].to_numpy()[m].mean()) if m.any() else float("nan")
    means = null[:, m].mean(axis=1) if m.any() else np.array([])
    return {"elig": e, "picked": picked, "pool": pool, "sel": sel, "pnl": p, "daily": daily, "d": month_plain(daily), "real": real,
            "null": means, "null_daily": null, "placebo": float(np.mean(means < real)) if len(means) else None, "start": start}


def period_check(a: dict, index: pd.DatetimeIndex, start: str = E1_START, end: str = E1_SPLIT, minimum: int = E1_MIN) -> dict:
    """使っていない期間での確認（4.4）: start〜end（end は入れない）の d の月の平均がプラス、かつ、その期間だけで数えた「偶然より良い割合」が 95% 以上。

    その期間の事象（株 × 判断の日）が minimum 回に届かなければ「判定できない」。
    """
    m = np.asarray((index >= start) & (index < end))
    d = a["d"][(a["d"].index >= start) & (a["d"].index < end)]
    n = int(a["sel"][m].sum())
    mean = float(d.mean()) if len(d) else float("nan")
    real = float(a["pnl"]["gross"].to_numpy()[m].mean()) if m.any() else float("nan")
    null = a["null_daily"][:, m].mean(axis=1) if m.any() else np.array([])
    share = float(np.mean(null < real)) if len(null) else None
    if n < minimum or share is None:
        status = CHECKS[2]
    else:
        status = CHECKS[0] if mean > 0 and share >= PASS else CHECKS[1]
    return {"status": status, "events": n, "months": len(d), "mean": mean, "real": real, "share": share, "minimum": minimum}


E1_COLUMNS = {"R1": "運用で買える開示だけ（判断の日が、開示の日より後）", "R2": "訂正とみなした開示も使う", "R3a": "本決算の事象だけ",
              "R3b": "期中の事象だけ（四半期の決算短信と、業績予想の修正）", "R3c": "業績予想の修正の開示の事象だけ",
              "R4 前": "引けが 15:30 になる前の判断の日だけ", "R4 以後": "引けが 15:30 になってからの判断の日だけ"}


def event_columns(w: World, t: pd.DataFrame, T: dict[str, np.ndarray], elig: pd.DataFrame | np.ndarray, draws: int = DRAWS,
                  seed: int = SEED) -> dict:
    """S-E1 の参考の列（8.4。判定しない・試した数に入れない・通っても使わない）。t ＝ 財務の表（F.load）、T ＝ 主の事象の表。

    どの列も、その列の事象だけを 5 日持つ帳を作り直して、事象の数・月の数・月の平均・t 値・前半と後半・偶然より良い割合を出す。
    でたらめな選び直しの母集団は、主と同じ（R2 だけは、訂正とみなした開示も読んだ表の母集団）。
    R4 は、判断の日で事象を 2 つに分ける: 「前」の月は境の月まで、「以後」は境の日から数える。
    """
    cut = np.asarray(w.index >= CLOSE_1530)[:, None]
    T2 = event_tables(w, F.events(t, corrections=True))
    spec = {"R1": (T["next"], T["has"], E1_START), "R2": (T2["up"], T2["has"], E1_START), "R3a": (T["annual"], T["has"], E1_START),
            "R3b": (T["interim"], T["has"], E1_START), "R3c": (T["revision"], T["has"], E1_START),
            "R4 前": (T["up"] & ~cut, T["has"], E1_START), "R4 以後": (T["up"] & cut, T["has"], CLOSE_1530)}
    out = {}
    for name, (up, pool, start) in spec.items():
        a = event_arm(w, up, pool, elig, draws, seed, start=start)
        d = a["d"]
        if name == "R4 前":
            d = d[d.index < pd.Timestamp(CLOSE_1530) + pd.offsets.MonthBegin(1)]          # 境の月まで（その後は、持つものが無い月）
        out[name] = {**_stat(d, E1_SPLIT), "events": int(a["sel"][np.asarray(w.index >= start)].sum()), "placebo": a["placebo"]}
    return out


# --------------------------------------------------------------------------- S-E1s: 小さい会社で確かめる形（9.2・8.8 の 59〜62）
SMALL_ROWS = {
    "記録の候補": "お金は入れない。次の段は、記録だけの売買を新しく登録するかを、利用者が決める（8.8 の 61）",
    "何もしない": "何もしない。お金は入れない（追うなら、形を変えずに、新しく登録してから。8.8 の 61）",
    "閉じる": "閉じる（小さい会社でも、偶然を超える利益は見えなかった。8.8 の 61）",
    "判定しない": ROWS["判定しない"],
}


def small_outcome(verdict: str, unclipped_mean: float, tradable_mean: float) -> dict:
    """S-E1s の判定の後（8.8 の 61）。どの結果でも、お金は入れない。

    「使えそう」でも、切り捨てない版の全期間の d の平均が 0 以下（8.3）か、運用で買える開示だけの版（R1）の平均がプラスでない（8.4）なら、次の段を勧めない。
    """
    row = {WORDS[0]: "記録の候補", WORDS[1]: "何もしない", WORDS[2]: "閉じる"}.get(verdict, "判定しない")
    notes = []
    if row == "記録の候補":
        if not unclipped_mean > 0:
            notes.append("切り捨てない版の全期間の平均が 0 以下: 「切り捨てに頼った利益」。次の段を勧めない（8.3）")
        if not tradable_mean > 0:
            notes.append("運用で買える開示だけの版（R1）の全期間の平均がプラスでない: 「運用で買える形では利益が見えていない」。次の段を勧めない（8.4）")
    return {"row": row, "text": "。".join([SMALL_ROWS[row], *notes]), "closed": verdict == WORDS[2], "money": False,
            "recommend": row == "記録の候補" and not notes}


def _annual_note(info: dict) -> list[str]:
    """来期の予想か今期の実績の項目が無いときの注（8.2 の 6）。"""
    if info["names"].get("nx") is None or info["names"].get("np") is None:
        return ["来期の予想か今期の実績の項目が無いので、本決算の事象は作っていない。期中の事象だけで判定した（8.2 の 6）"]
    return []


def first_day(index: pd.DatetimeIndex, elig: np.ndarray) -> str | None:
    """対象の会社（その日に売買できる会社）が 1 社でもある、最初の日（8.8 の 60）。1 日も無ければ None。"""
    on = np.asarray(elig, dtype=bool).any(axis=1)
    return f"{index[int(np.argmax(on))]:%Y-%m-%d}" if on.any() else None


def small_test(u: World, t: pd.DataFrame, info: dict, trials: int, draws: int = DRAWS) -> dict:
    """S-E1s: 予想を 5% 以上引き上げた開示の後に 5 日持つ形を、小さい会社の対象（u.pit。build_small）で数える。t・info ＝ F.load の返り値。

    期間は、対象の会社ができた最初の日から。前半・後半は、月の数で半分（奇数なら、後半が 1 つ多い）。判定は「1 回目として」だけ（verdict_first。
    登録どおりの線の読みは、参考）。対照の版・確認は無い。月が SMALL_MIN_MONTHS に届かなければ、成績を出さずに閉じる。
    """
    T = event_tables(u, F.events(t))
    elig = eligible(u, u.pit)
    start = first_day(u.index, elig.to_numpy())
    if start is None:
        return {"skipped": "対象の会社が 1 社も無い（8.8 の 59）。計算しない・試した数に入れない"}
    a = event_arm(u, T["up"], T["has"], elig, draws, start=start)
    d = a["d"]
    if len(d) < SMALL_MIN_MONTHS:
        return {"skipped": f"数が足りない（判定しない。8.8 の 61）: 月の数 {len(d)}（最低 {SMALL_MIN_MONTHS}）。成績は出さない・試した数に入れない"}
    split = f"{d.index[len(d) // 2]:%Y-%m}-01"
    v = verdicts(d, a["placebo"], trials, split)
    m = np.asarray(u.index >= start)
    r1 = event_arm(u, T["next"], T["has"], elig, draws, start=start)
    col = {**_stat(r1["d"], split), "events": int(r1["sel"][m].sum()), "placebo": r1["placebo"]}
    refs = references(u, a, weights=event_book, start=start, monthly=month_plain)
    row = small_outcome(v["verdict_first"], refs["unclipped"]["mean"], col["mean"])
    members = pd.Series(elig.to_numpy().sum(axis=1), index=u.index)[m]
    facts = {"start": start, "events": int(a["sel"][m].sum()),
             "members": {int(y): float(x) for y, x in members.groupby(members.index.year).mean().items()}}
    return {"pit": v, "control": None, "check": None, "bias": None, "refs": refs, "rows": dict.fromkeys(READINGS.values(), row), "gross": a["real"],
            "d": d, "split": split, "columns": {"R1": col}, "notes": _annual_note(info), "first_only": True, "facts": facts}


# --------------------------------------------------------------------------- S-J7: 決算の発表をまたいで 2 日持つ（8.5 の案 A・8.8 の 63〜67。元は docs/earnings_premium.md）
J7_START, J7_UNUSED_END = E1_START, "2009-10-01"                 # 買う日は 2008-07-01 から・使っていない期間（2008-07〜2009-09）の終わりの次の日
J7_MIN_EVENTS, J7_MIN_MONTHS, J7_MIN_CHECK = EP.MIN_EVENTS, EP.MIN_MONTHS, 300   # 判定に要る決算の数と月の数（元と同じ）・確認に要る決算の数（8.5）
J7_DRAWS = EP.PLACEBO                                            # でたらめにずらす回数（元と同じ 200 回）


def straddle_weights(buy: np.ndarray) -> np.ndarray:
    """買う日の表（日 × 会社）→ 帳の重み。買う日の引けの後と、次の日（t0）の引けの後に持つ（t0 と、その次の日の値動きを受ける）。

    同じ日に持つ株は等分（元の EP.weights と同じ）。
    """
    flag = buy.copy()
    flag[1:] |= buy[:-1]
    n = flag.sum(axis=1, keepdims=True)
    return np.where(n > 0, flag / np.maximum(n, 1), 0.0)


def straddle_book(u: World, x: dict) -> np.ndarray:
    """決算をまたぐ帳の重み（u の決まりで。買う日が除く日に当たる決算は、組み入れを作らない）。"""
    return straddle_weights(entries(u, x["buy"]))


def _buy_table(shape: tuple[int, int], t0: np.ndarray, j: np.ndarray) -> np.ndarray:
    """決算（t0 と会社の位置）→ 買う日（t0 の前の取引の日）× 会社の真偽の表。"""
    out = np.zeros(shape, dtype=bool)
    out[t0 - 1, j] = True
    return out


def straddle_entries(w: World, st: pd.DataFrame, elig: pd.DataFrame | np.ndarray,
                     start: str | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """S-J7 の買う日の表（8.8 の 63）。返すのは（ok・buy・sel。どれも、日 × 会社の真偽の表）。

    ok ＝ 買ってよい所（その日に elig〈その日の対象で売買できる会社〉で、その日が start〈既定は J7_START〉以後）。
    buy ＝ 使える決算短信（st の drop が空）のうち、買う日（t0 の前の取引の日）が ok のもの。sel ＝ そのうち、帳に入るもの
    （配当金のデータを使えないときは、買う日が除く日に当たるものを入れない）。
    """
    e = np.asarray(elig, dtype=bool)
    ok = e & np.asarray(w.index >= (J7_START if start is None else start))[:, None]
    used = st[st["drop"] == ""]
    t0, j = used["t0"].to_numpy(dtype=int), used["j"].to_numpy(dtype=int)
    mine = ok[t0 - 1, j]
    buy = _buy_table(e.shape, t0[mine], j[mine])
    return ok, buy, entries(w, buy)


def straddle_span(index: pd.DatetimeIndex, sel: np.ndarray) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    """期間（8.8 の 64）: 最初の買う日〜最後の売る日（買う日の 2 つ後の取引の日）。決算が 1 つも無ければ（None, None）。"""
    days = np.flatnonzero(sel.any(axis=1))
    if not len(days):
        return None, None
    return index[int(days[0])], index[int(days[-1]) + 2]


def straddle_arm(w: World, st: pd.DataFrame, elig: pd.DataFrame | np.ndarray, draws: int = J7_DRAWS, seed: int = SEED,
                 bench_elig: pd.DataFrame | np.ndarray | None = None, start: str | None = None) -> dict:
    """決算短信の発表をまたいで 2 日持つ帳（S-J7。8.8 の 63・64）。st ＝ 決算短信ごとの t0 の表（F.statements）。

    決算にするのは、買う日（t0 の前の取引の日）に elig（その日の対象で売買できる会社）で、買う日が start（既定は J7_START）以後のものだけ。
    比べる相手は bench_elig（既定は elig）の平均。期間は、最初の買う日〜最後の売る日（元と同じ）。月ごとの d は、その間の日ごとの d を月ごとに足す。
    偶然との比べは、決算ごとに、同じ会社・同じ四半期の中のでたらめな日に t0 をずらす（元の EP.placebo_t0）。ずらした先の買う日でも、同じ条件を見る
    （対象の外・売買できない・start より前・除く日なら、その回の帳に入れない）。null_daily は、回ごとの、日ごとの「帳 − 比べる相手」。
    buy は除く日を見る前の表（参考の列で、配当の扱いを替えるときに使う）、sel は帳に入った決算（買う日 × 会社）。
    """
    e = np.asarray(elig, dtype=bool)
    eb = e if bench_elig is None else np.asarray(bench_elig, dtype=bool)
    ok, buy, sel = straddle_entries(w, st, e, start)
    r0, b, skip = np.nan_to_num(w.r), bench(w.r, eb), w.skip
    p = pnl(w.r, straddle_weights(sel), b, COST, skip, w.index)
    js, buys = np.nonzero(sel.T)                                                  # 会社 → 買う日の順（元の J7 と同じ並び）
    ev = pd.DataFrame({"t0": buys + 1, "j": js})
    out = {"elig": eb, "buy": buy, "sel": sel, "pnl": p, "events": len(ev)}
    if not len(ev):
        return {**out, "daily": p["d"].iloc[:0], "d": pd.Series(dtype=float), "real": float("nan"), "null": np.array([]),
                "null_daily": np.zeros((draws, len(w.index))), "placebo": None, "start": None, "end": None}
    first, last = straddle_span(w.index, sel)
    keep = np.asarray((w.index >= first) & (w.index <= last))
    live = entries(w, ok)                                                         # ずらした先の買う日に見る条件（除く日も入れない）
    rng = np.random.default_rng(seed)
    null = np.zeros((draws, len(w.index)))
    for k in range(draws):
        s = EP.placebo_t0(ev, w.index, rng)
        on = live[s - 1, js]
        null[k] = _gross(r0, straddle_weights(_buy_table(e.shape, s[on], js[on])), b, skip)[0]
    daily = p["d"][keep]
    real, means = float(p["gross"].to_numpy()[keep].mean()), null[:, keep].mean(axis=1)
    return {**out, "daily": daily, "d": ST.month_sum(daily), "real": real, "null": means, "null_daily": null,
            "placebo": float(np.mean(means < real)) if draws else None, "start": first, "end": last}


def straddle_names_check(w: World, st: pd.DataFrame, elig: pd.DataFrame | np.ndarray, draws: int = J7_DRAWS, seed: int = SEED + 1) -> dict:
    """使っていない会社での確認（8.8 の 65）。S-J7 の決算のうち、買う日に、今の 490 社に入っていない会社の決算だけで作った帳
    （等分は、この帳の中で。比べる相手は、その時点の対象の平均）。

    その帳の期間の月ごとの d の平均がプラス、かつ、その帳の決算を同じやり方でずらした場合より良い割合が 95% 以上なら「通る」。
    決算が J7_MIN_CHECK 回に届かなければ「判定できない」。
    """
    e = np.asarray(elig, dtype=bool)
    a = straddle_arm(w, st, e & ~w.now.to_numpy(), draws, seed, bench_elig=e)
    n, d, share = a["events"], a["d"], a["placebo"]
    mean = float(d.mean()) if len(d) else float("nan")
    if n < J7_MIN_CHECK or share is None:
        status = CHECKS[2]
    else:
        status = CHECKS[0] if mean > 0 and share >= PASS else CHECKS[1]
    return {"status": status, "events": n, "months": len(d), "mean": mean, "real": a["real"], "share": share, "minimum": J7_MIN_CHECK}


def both_checks(*status: str) -> str:
    """いくつかの確認を、1 つの言葉にする（8.8 の 65）: 全部「通る」→ 通る。どれかが「通らない」→ 通らない。それ以外 → 判定できない。"""
    if all(s == CHECKS[0] for s in status):
        return CHECKS[0]
    return CHECKS[1] if CHECKS[1] in status else CHECKS[2]


J7_BLOCK = ("点検で「少数の大当たり頼み」の印が出た（決算 1 回ごとの 2 日の「株 − 比べる相手」で、上位 1% を除いた平均が、全部の平均の半分未満）。"
            "少額の本番は勧めない（docs/earnings_premium.md 7.3。8.8 の 66）")


def hit_sign(x: np.ndarray) -> dict:
    """「少数の大当たり頼み」の印（8.8 の 66。docs/earnings_premium.md 7.2）。x ＝ 決算 1 回ごとの、2 日の「株 − 比べる相手」（コストの前）。

    上位 1%（回数 × 0.01 を四捨五入。最低 1 回）を除いた平均が、全部の平均の半分未満なら、印あり。全部の平均が 0 以下なら、印は付けない（頼る利益が無い）。
    """
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n == 0:
        return {"n": 0, "k": 0, "mean": float("nan"), "trim": float("nan"), "sign": False}
    k = max(1, (n + 50) // 100)
    rest = np.sort(x)[:n - k]
    mean, trim = float(x.mean()), float(rest.mean()) if len(rest) else float("nan")
    return {"n": n, "k": k, "mean": mean, "trim": trim, "sign": bool(mean > 0 and trim < 0.5 * mean)}


def straddle_excess(w: World, a: dict) -> np.ndarray:
    """帳に入った決算 1 回ごとの、2 日（t0 と、その次の日）の「株 − 比べる相手」（コストの前。会社 → 買う日の順）。除く日の値動きは数えない。"""
    ex = np.nan_to_num(w.r) - bench(w.r, a["elig"])[:, None]
    if w.skip is not None:
        ex[w.skip] = 0.0
    js, buys = np.nonzero(a["sel"].T)
    return ex[buys + 1, js] + ex[buys + 2, js]


def big_hits(w: World, a: dict) -> dict:
    """S-J7 の点検（8.8 の 66）: 帳に入った決算の、「少数の大当たり頼み」の印。"""
    return hit_sign(straddle_excess(w, a))


def straddle_test(w: World, t: pd.DataFrame, trials: int, draws: int = J7_DRAWS) -> dict:
    """S-J7 を、時点ごとの版と対照の版で数える（8.5 の案 A・8.8 の 63〜66）。t ＝ 財務の表（F.load）。

    決算が J7_MIN_EVENTS 回・月が J7_MIN_MONTHS か月に届かなければ、成績を出さずに閉じる。前半・後半は、月の数で半分（奇数なら、後半が 1 つ多い）。
    確認は 2 つ（使っていない会社・使っていない期間）を、1 つの言葉にする。点検（少数の大当たり頼み）の印が出たら、判定は変えずに、お金を入れる検討に進めない。
    """
    st = F.statements(F.events(t), w.index, w.close.columns)
    e_pit, e_now = eligible(w, w.pit).to_numpy(), eligible(w, w.now).to_numpy()
    pit = straddle_arm(w, st, e_pit, draws)
    d = pit["d"]
    if pit["events"] < J7_MIN_EVENTS or len(d) < J7_MIN_MONTHS:
        return {"skipped": f"数が足りない（判定しない。8.8 の 64）: 決算 {pit['events']:,} 回・{len(d)} か月（最低 {J7_MIN_EVENTS:,} 回・{J7_MIN_MONTHS} か月）。"
                           "成績は出さない・試した数に入れない"}
    split = f"{d.index[len(d) // 2]:%Y-%m}-01"
    con = straddle_arm(w, st, e_now, draws)
    names, period = straddle_names_check(w, st, e_pit, draws), period_check(pit, w.index, J7_START, J7_UNUSED_END, J7_MIN_CHECK)
    check = {"status": both_checks(names["status"], period["status"]), "parts": {"names": names, "period": period}}
    hits, end = big_hits(w, pit), pit["end"]
    refs = references(w, pit, weights=straddle_book, start=pit["start"], monthly=lambda s: ST.month_sum(s[s.index <= end]))
    out = _one(pit, con, check, refs, trials, split=split, blocks=(J7_BLOCK,) if hits["sign"] else ())
    return {**out, "hits": hits,
            "facts": {"start": pit["start"], "end": end, "events": pit["events"], "control_events": con["events"], "draws": draws}}


# --------------------------------------------------------------------------- 予行（数だけ。./cfd jquants recheck --check に出す）
def learnable(index: pd.DatetimeIndex, elig: np.ndarray, y: pd.DataFrame, year: int, embargo: int = H.EMBARGO) -> int:
    """year 年の予測のために学べる行の数（H.walk_forward と同じ数え方: その年より前・直前の embargo 営業日を除く・対象で答えのある行）。"""
    end = max(int(index.searchsorted(pd.Timestamp(f"{year}-01-01"))) - embargo, 0)
    return int((np.asarray(elig, dtype=bool)[:end] & np.isfinite(y.to_numpy(dtype=float)[:end])).sum())


@dataclass
class Prep:
    """計算の前にそろえるもの。予行と、1 回だけの計算が、同じものを使う（同じ主・同じ表。8.8 の 70）。"""

    root: Path
    panel: S.Panel
    lists: dict[str, pd.DataFrame]
    prices: tuple[pd.DataFrame, pd.DataFrame]   # 調整後の始値・終値（S.adjusted）
    w: World
    div: pd.DataFrame | None                    # 足す配当の表（code・ex_date・amount）。使えなければ None
    lines: list[str]                            # 配当金のデータの予行の行（数だけ）
    warns: list[str]                            # ⚠ の行（調整後の値〈S.caution〉と、配当金のデータ）
    fins: tuple[pd.DataFrame, dict] | str | None = None   # 財務の表（F.load）。文字なら、作れなかった理由。None ＝ まだ読んでいない


PREMIUM = "premium"                         # 判定の計算に使えるプラン（8.2 の 5）。配当金の入口も、このプランだけ
ALT_MAIN = "主は「代わりの主」（3 月・9 月の最後の 5 営業日と翌月の最初の 2 営業日を、帳と比べる相手の両方から除く版。4.1）"


def dividend_choice(root: Path, plan: str, pit: pd.DataFrame, current,
                    log: Callable[[str], None] | None = None) -> tuple[pd.DataFrame | None, bool, list[str], list[str]]:
    """配当金のデータを読んで、主（配当込みか、代わりの主か）を決める（8.2 の 4・8.8 の 68・69）。引数では選べない。

    返り値: 足す配当の表（code・ex_date・amount。使えなければ None）・配当込みが主か・出す行・⚠ の行。値動きは 1 つも見ない。
    """
    try:
        t, info = D.load(root, plan, log=log)
        if not info["days"]:
            missing = ("⚠ 配当金のデータが無い（Premium なら取れるはず: 取得に `--also dividend=/fins/dividend` を足す。8.8 の 68）。このまま計算すると、"
                       f"{ALT_MAIN}で、参考の列（配当のもう一方の作り方）は作れない")
            return None, False, [f"- 配当金のデータ: 取っていない。{ALT_MAIN}"], [missing] if plan == PREMIUM else []
        if info["missing"]:
            lost = "・".join(D.LABELS[k] for k in info["missing"])
            return None, False, [D.names_line(info), f"- 配当金のデータは使わない。{ALT_MAIN}"], [
                f"⚠ 配当金のデータに、要る項目が見つからない（{lost}）。名前が見込みと違うおそれ（8.8 の 68。名前の候補を直すのは、値動きを見る前だけ）"]
        div, c = D.table(t)
        got = D.reach(t, div, pit, current)
        L, W = D.describe(info, c, got)
        L.append("- 主は、配当込み（3 つの線に、どれも届いた。8.2 の 4）" if got["ok"] else
                 f"- 3 つの線のどれかに届かないので、{ALT_MAIN}。配当金のデータは、参考の列（配当のもう一方の作り方）にだけ使う")
        return (div[["code", "ex_date", "amount"]] if len(div) else None), got["ok"], L, W
    except J.Stop as e:
        return None, False, [f"- 配当金のデータは使わない。{ALT_MAIN}"], [f"⚠ 配当金のデータは使えない: {e}"]
    except Exception as e:  # noqa: BLE001  読めないときは、決まりどおり代わりの主にして、止まった所を ⚠ で出す（8.2 の 4「迷ったら代わりの主」）
        at = traceback.extract_tb(e.__traceback__)[-1]
        return None, False, [f"- 配当金のデータは使わない。{ALT_MAIN}"], [
            f"⚠ 配当金のデータを読む所が途中で止まった: {type(e).__name__}: {e}（{Path(at.filename).name}:{at.lineno}）"]


def prepare(root: Path = J.DATA_DIR, universe: Path = S.UNIVERSE, plan: str | None = None,
            log: Callable[[str], None] | None = None) -> Prep:
    """取ったファイルから、計算に使う表を作る。配当の扱い（主）は、ここで決まる（dividend_choice）。月末の一覧が無ければ J.Stop。"""
    panel = S.load_panel(root, plan, log=log)
    lists, _ = S.month_lists(root, panel.plan)
    if not lists:
        raise J.Stop("月末の一覧が無い（その時点の TOPIX500 を作れない）")
    tickers = pd.read_csv(universe, dtype=str)["ticker"].dropna().tolist() if Path(universe).exists() else []
    open_, close, info = S.adjusted(panel)
    prices = (open_, close)
    pit = S.topix500(lists, close.index, close.columns)
    div, use, L, W = dividend_choice(Path(root), panel.plan, pit, S.current_members(pit.columns, tickers), log)
    w = build(panel, lists, tickers, dividends=div, use_dividends=use, prices=prices)
    if div is not None:
        L.append(f"- 置けなかった配当（計算に使う表の会社の組のうち、権利落ちの日が営業日でない・前の終値が無い）: {int(w.ret['unplaced']):,}")
    return Prep(root=Path(root), panel=panel, lists=lists, prices=prices, w=w, div=div, lines=L, warns=S.caution(info) + W)


def fins_of(p: Prep, log: Callable[[str], None] | None = None) -> tuple[pd.DataFrame, dict] | str:
    """財務の表と読み込みの記録（F.load）。作れなければ、その理由（文字）。読むのは 1 回だけ（p に覚える）。"""
    if p.fins is None:
        try:
            p.fins = F.load(p.root, p.panel.plan, log=log)
        except J.Stop as e:
            p.fins = str(e)
    return p.fins


def rehearsal(root: Path = J.DATA_DIR, universe: Path = S.UNIVERSE, plan: str | None = None,
              log: Callable[[str], None] | None = None) -> tuple[list[str], list[str], Prep | None]:
    """道具の 2 つ目・3 つ目の予行: 取ったデータから、表・入力・答え・事象を作れるかを、数で見る（値動きの成績は出さない。何度でもよい）。

    返り値は（出す行、⚠ の行、そろえた表）。表は、1 回だけの計算（run）が、そのまま使う（同じ主）。学習・選ぶ・損益は動かさない。
    """
    head = ["道具の 2 つ目の予行（docs/survivorship.md 8.7 の 5〜7。数だけで、値動きの成績は出さない）"]
    try:
        p = prepare(root, universe, plan, log)
    except J.Stop as e:
        return head, [f"⚠ 予行はできない: {e}"], None
    w, panel = p.w, p.panel
    cols = w.close.columns
    L, W = counts(w, *(f[cols].to_numpy(dtype=float) for f in (panel.raw, panel.volume, panel.value)))

    def events() -> tuple[list[str], list[str]]:
        got = fins_of(p, log)
        if isinstance(got, str):
            raise J.Stop(got)
        return event_counts(w, *got)

    L3, W3 = _safely("予想の引き上げの事象", events)
    t = p.fins[0] if isinstance(p.fins, tuple) else None
    L4, W4 = _safely("小さい会社の版（S-E1s）", lambda: small_counts(panel, p.lists, t, p.prices))
    L5, W5 = _safely("決算をまたぐ形（S-J7）", lambda: straddle_counts(w, t) if t is not None else (
        ["- S-J7 の決算は数えない（財務の表を作れなかった。上の ⚠）"], []))
    return (head + L + [DIVIDEND_HEAD] + p.lines + [EVENT_HEAD] + L3 + [SMALL_HEAD] + L4 + [STRADDLE_HEAD] + L5,
            W + p.warns + W3 + W4 + W5, p)


def rehearse(root: Path = J.DATA_DIR, universe: Path = S.UNIVERSE, plan: str | None = None,
             log: Callable[[str], None] | None = None) -> tuple[list[str], list[str]]:
    """予行の（出す行、⚠ の行）だけ（rehearsal と同じもの）。"""
    return rehearsal(root, universe, plan, log)[:2]


DIVIDEND_HEAD = "道具の 3 つ目の予行（配当金のデータ）: 読み方と「取れた」の線（docs/survivorship.md 8.2 の 4・8.8 の 68・69。数だけで、値動きの成績は出さない）"
EVENT_HEAD = "道具の 3 つ目の予行: 予想の引き上げの事象（docs/survivorship.md 8.2 の 6・8.4。数だけで、値動きの成績は出さない）"
SMALL_HEAD = "道具の 3 つ目の予行（小さい会社の版）: S-E1s の対象と事象（docs/survivorship.md 9.2・8.8 の 59〜62。数だけで、値動きの成績は出さない）"
STRADDLE_HEAD = "道具の 3 つ目の予行（決算をまたぐ形）: S-J7 の決算（docs/survivorship.md 8.5 の案 A・8.8 の 63〜67。数だけで、値動きの成績は出さない）"
CORR_MAX, FY_MISSING_MAX = 0.10, 0.01       # 予行の ⚠ の線（データを見る前に決めた見当）: 訂正とみなした決算短信の割合・決算期の読めない行の割合
NO_TIME_MAX = 0.05                          # 予行の ⚠ の線（8.8 の 63）: 時刻の無い決算短信が、残りの決算短信のこの割合より多い
E1_UNUSED = f"{E1_START[:7]}〜{pd.Timestamp(E1_SPLIT) - pd.Timedelta(days=1):%Y-%m}"     # 使っていない期間の書き方（2008-07〜2016-09）
J7_UNUSED = f"{J7_START[:7]}〜{pd.Timestamp(J7_UNUSED_END) - pd.Timedelta(days=1):%Y-%m}"  # S-J7 の使っていない期間の書き方（2008-07〜2009-09）


def _safely(label: str, fn: Callable[[], tuple[list[str], list[str]]]) -> tuple[list[str], list[str]]:
    """予行の 1 つの部分。止まっても、ほかの部分の行は残す（止まった所を ⚠ で出す）。"""
    try:
        return fn()
    except J.Stop as e:
        return [], [f"⚠ {label}は作れない: {e}"]
    except Exception as e:  # noqa: BLE001  予行は診断のためのもの。止まった所を出して、ほかの行は残す
        at = traceback.extract_tb(e.__traceback__)[-1]
        return [], [f"⚠ {label}の予行が途中で止まった: {type(e).__name__}: {e}（{Path(at.filename).name}:{at.lineno}）"]


def event_counts(w: World, t: pd.DataFrame, info: dict) -> tuple[list[str], list[str]]:
    """予想の引き上げの事象の予行（数だけ。値動きは 1 つも見ない）。t・info は F.load の返り値。"""
    L: list[str] = []
    W: list[str] = []
    names = info["names"]
    some = lambda v: "、".join(f"{k} {int(n):,}" for k, n in v.items())
    L.append(f"- 財務の行: {len(t):,}（{info['days']:,} 日分）。使う項目: " + "・".join(f"{F.LABELS[k]} {names[k] or '無い'}" for k in F.FIELDS))
    if names["nx"] is None or names["np"] is None:
        W.append("⚠ 来期の予想か今期の実績の項目が見つからない（本決算の事象を作れず、期中の事象だけになる。8.2 の 6。"
                 "項目の名前が違うだけなら、道具に名前を足す）")
    if names["time"] is None:
        W.append("⚠ 開示の時刻の項目が見つからない（全部が、次の営業日の判断になる）")
    used = t[t["kind"] > 0]
    kinds = used["kind"].value_counts()
    L.append("- 書類の種類: " + "・".join(f"{F.KIND_NAMES[k]} {int(kinds.get(k, 0)):,}" for k in F.KIND_NAMES)
             + f"・使わない種類 {int((t['kind'] == 0).sum()):,}")
    odd = t.loc[(t["kind"] == 0) & t["doc"].str.lower().str.contains("financialstatements"), "doc"].value_counts()
    L.append("- 使わない種類のうち、決算短信なのに FY・1Q・2Q・3Q で始まらないもの: " + (f"{int(odd.sum()):,}（{some(odd)}）" if len(odd) else "無い"))
    share = lambda a: "–" if not len(used) else f"{a / len(used):.0%}"
    early, late, none = int((used["sec"] <= F.CUTOFF).sum()), int((used["sec"] > F.CUTOFF).sum()), int(used["sec"].isna().sum())
    L.append(f"- 開示の時刻（使う種類の行 {len(used):,} のうち）: 13:00:00 まで {early:,}（{share(early)}）・それより後 {late:,}（{share(late)}）・"
             f"時刻なし {none:,}（{share(none)}）")
    no_day, no_fy = int((used["date"].isna() | (used["code"] == "")).sum()), int(used["fy"].isna().sum())
    L.append(f"- 読めない行（使う種類の行のうち）: 開示日か会社 {no_day:,}・決算期の終わり {no_fy:,}。行の開示日がファイルの日と違う日: {len(info['odd_dates']):,}")
    if no_fy > FY_MISSING_MAX * len(used):
        W.append(f"⚠ 決算期の終わりの読めない行が、使う種類の行の {FY_MISSING_MAX:.0%} より多い（同じ決算期を見分けられない行は、事象にも直前の予想にも使えない）")
    ev = F.events(t)
    n_stm, n_corr = int((ev["kind"] != F.REVISION).sum()), int(ev["corr"].sum())
    L.append(f"- 訂正とみなした決算短信（同じ会社・同じ決算期・同じ四半期の 2 つ目から）: {n_corr:,}"
             + (f"（決算短信 {n_stm:,} のうち {n_corr / n_stm:.1%}）" if n_stm else ""))
    if n_corr > CORR_MAX * n_stm:
        W.append(f"⚠ 訂正とみなした決算短信が、決算短信の {CORR_MAX:.0%} より多い（見込みと違う。同じ決算短信が 2 行ずつ返っていないかを確かめる）")
    why = ev.loc[ev["rev"].isna() & (ev["why"] != F.SKIPPED), "why"].value_counts()
    L.append(f"- 変化率を出せた開示: {int(ev['rev'].notna().sum()):,}。出せなかった理由: " + (some(why) if len(why) else "無い"))
    hit = ev[ev["rev"] >= F.UP]
    L.append(f"- 5% 以上の引き上げ（全部の会社。開示の数）: {len(hit):,}（本決算 {int((hit['kind'] == F.ANNUAL).sum()):,}・"
             f"期中の決算短信 {int((hit['kind'] < F.ANNUAL).sum()):,}・業績予想の修正 {int((hit['kind'] == F.REVISION).sum()):,}）。年ごと: "
             + (some(hit["date"].dt.year.value_counts().sort_index()) if len(hit) else "–"))
    T = event_tables(w, ev)
    e_pit, e_now = eligible(w, w.pit).to_numpy(), eligible(w, w.now).to_numpy()
    idx = w.index
    m = np.asarray(idx >= E1_START)[:, None]
    count = lambda a: int((a & e_pit & m).sum())
    up = T["up"] & e_pit & m
    L.append(f"- S-E1 の事象（判断の日に、その時点の対象で売買できる会社。株 × 日。{E1_START[:7]}〜）: {int(up.sum()):,}。年ごと: "
             + (some(pd.Series(up.sum(axis=1), index=idx).groupby(idx.year).sum()) or "–"))
    L.append(f"- そのうち、判断の日が開示の次の月になった事象: {count(T['cross']):,}（対象を、開示の日で見るか判断の日で見るかで変わりうるのは、"
             "多くてもこの数。8.8 の 49）")
    first = np.asarray(idx < E1_SPLIT)
    if first.any():
        L.append(f"- 使っていない期間（{E1_UNUSED}）の事象: {int(up[first].sum()):,}（{E1_MIN} 以上が要る）・その後の事象: {int(up[~first].sum()):,}")
    else:
        L.append(f"- 使っていない期間（{E1_UNUSED}）: このデータに、その期間の日は無い（無料の試しでは当たり前）")
    L.append(f"- でたらめな選び直しの母集団（同じ判断の日に、決算短信か業績予想の修正のあった対象の会社。株 × 日）: {count(T['has']):,}。"
             f"対照（今の 490 社）の事象: {int((T['up'] & e_now & m).sum()):,}")
    cut = np.asarray(idx >= CLOSE_1530)[:, None]
    L.append(f"- 参考の列の事象（8.4）: R1 判断の日が開示の日より後 {count(T['next']):,}・R2 訂正も使う {count(event_tables(w, F.events(t, corrections=True))['up']):,}・"
             f"R3a 本決算 {count(T['annual']):,}・R3b 期中 {count(T['interim']):,}・R3c 修正の開示 {count(T['revision']):,}・"
             f"R4 {CLOSE_1530} の前 {count(T['up'] & ~cut):,}／以後 {count(T['up'] & cut):,}")
    return L, W


def small_counts(panel: S.Panel, lists: dict[str, pd.DataFrame], t: pd.DataFrame | None,
                 prices: tuple[pd.DataFrame, pd.DataFrame] | None = None) -> tuple[list[str], list[str]]:
    """小さい会社の版（S-E1s）の予行（数だけ。値動きは 1 つも見ない）。t は財務の表（F.load。作れなかったときは None: 対象の数だけを出す）。"""
    L: list[str] = []
    W: list[str] = []
    some = lambda v: "、".join(f"{k} {int(n):,}" for k, n in v.items())
    odd = S.list_oddities(lists)
    L.append(f"- 月末の一覧 {len(lists):,} 枚の、見込みに無い名前: 規模の区分 {some(odd['scales']) or '無い'}・市場区分のコード {some(odd['markets']) or '無い'}。"
             f"市場区分の項目の無い一覧: {len(odd['no_market']):,}")
    if odd["scales"]:
        W.append(f"⚠ 規模の区分に、見込みに無い名前がある: {some(odd['scales'])}（その名前の会社は、S-E1s の対象に入れない。8.8 の 59。"
                 "TOPIX500 の区分の名前が変わったのなら、その時点の対象も変わるので、計算の前に確かめる）")
    if odd["markets"]:
        W.append(f"⚠ 市場区分に、見込みに無いコードがある: {some(odd['markets'])}（そのコードの会社は、S-E1s の対象に入れない。8.8 の 59）")
    try:
        u = build_small(panel, lists, prices=prices)
    except J.Stop as e:
        return L, W + [f"⚠ 小さい会社の版（S-E1s）は作れない: {e}"]
    idx = u.index
    elig = eligible(u, u.pit).to_numpy()
    start = first_day(idx, elig)
    if start is None:
        return L, W + ["⚠ 小さい会社の対象（8.8 の 59）が 1 社も無い（S-E1s は計算できない）"]
    L.append(f"- 対象の会社ができた最初の日: {start}（売買代金の線は、前の日までの {LIQ_DAYS} 営業日で見るので、データの始まりから {LIQ_DAYS} 営業日は、対象が無い）")
    m = np.asarray(idx >= start)
    listed = S.small_listed(lists, idx, panel.close.columns).to_numpy().sum(axis=1)
    per_year = lambda a: pd.Series(a[m], index=idx[m]).groupby(idx[m].year)
    before, after = per_year(listed).mean(), per_year(elig.sum(axis=1)).mean()
    L.append("- 対象の会社の数（最初の日からの、1 日あたりの平均。年ごと。左 ＝ 一覧の決まり〈規模・市場〉に合う会社、"
             "右 ＝ そのうち、売買代金の線も通って、その日に売買できる会社）: " + "、".join(f"{y}: {before[y]:,.0f} → {after[y]:,.0f}" for y in before.index))
    if t is None:
        L.append("- S-E1s の事象は数えない（財務の表を作れなかった。上の ⚠）")
    else:
        T = event_tables(u, F.events(t))
        up = T["up"] & elig
        L.append(f"- S-E1s の事象（判断の日に、対象で売買できる会社。株 × 日。{start[:7]}〜）: {int(up.sum()):,}。年ごと: " + some(per_year(up.sum(axis=1)).sum()))
        L.append(f"- でたらめな選び直しの母集団（同じ判断の日に、決算短信か業績予想の修正のあった対象の会社。株 × 日）: {int((T['has'] & elig).sum()):,}。"
                 f"R1（判断の日が開示の日より後）の事象: {int((T['next'] & elig).sum()):,}")
    months = len(month_plain(pd.Series(0.0, index=idx[m])))
    L.append(f"- 判定の月の数: {months}（{SMALL_MIN_MONTHS} か月以上が要る。届かなければ「数が足りない（判定しない）」。無料の試しでは、届かないのが当たり前）")
    return L, W


def straddle_counts(w: World, t: pd.DataFrame) -> tuple[list[str], list[str]]:
    """決算をまたぐ形（S-J7）の予行（8.8 の 67。数だけ。値動きは 1 つも見ない）。t は財務の表（F.load）。"""
    L: list[str] = []
    W: list[str] = []
    st = F.statements(F.events(t), w.index, w.close.columns)
    why = st["drop"].value_counts()
    n = lambda k: int(why.get(k, 0))
    L.append(f"- 決算短信（本決算・第 1〜第 3 四半期）: {len(st):,}。使わないもの: "
             + "・".join(f"{k} {n(k):,}" for k in (F.SKIPPED, F.NO_FY, F.NO_TIME, F.NO_NAME, F.NO_DAYS, F.TWICE)) + f"。使えるもの: {n(''):,}")
    rest = len(st) - n(F.SKIPPED) - n(F.NO_FY)
    if n(F.NO_TIME) > NO_TIME_MAX * rest:
        W.append(f"⚠ 時刻の無い決算短信が、残りの決算短信（訂正とみなしたもの・決算期の読めないものを除く {rest:,}）の {NO_TIME_MAX:.0%} より多い: {n(F.NO_TIME):,}"
                 "（引けの前か後かが分からず、S-J7 に使えない。8.8 の 63。計算の前に、指令役が見る）")
    after = int(st.loc[st["drop"] == "", "after"].sum())
    L.append(f"- 使える決算短信の開示の時刻: 引けより前 {n('') - after:,}（その日が、値段に入る最初の日）・引けちょうどから後 {after:,}（次の取引の日）。"
             f"引けは、{F.CLOSE_CHANGE:%Y-%m-%d} の前は 15:00、その日から 15:30")
    idx = w.index
    _, buy, sel = straddle_entries(w, st, eligible(w, w.pit))
    control = straddle_entries(w, st, eligible(w, w.now))[2]
    years = pd.Series(sel.sum(axis=1), index=idx).groupby(idx.year).sum()
    L.append(f"- S-J7 の決算（買う日に、その時点の対象で売買できる会社。買う日が {J7_START[:7]}〜）: {int(sel.sum()):,}（{J7_MIN_EVENTS:,} 以上が要る）。年ごと: "
             + ("、".join(f"{y} {int(x):,}" for y, x in years[years > 0].items()) or "–")
             + f"。ほかに、買う日が除く日に当たって入れない決算 {int(buy.sum() - sel.sum()):,}（配当金のデータを使えるときは、入る）")
    L.append(f"- そのうち、買う日に、今の 490 社に入っていない会社の決算: {int((sel & ~w.now.to_numpy()).sum()):,}（{J7_MIN_CHECK:,} 以上が要る）")
    m = np.asarray((idx >= J7_START) & (idx < J7_UNUSED_END))
    if m.any():
        L.append(f"- 使っていない期間（{J7_UNUSED}）の決算: {int(sel[m].sum()):,}（{J7_MIN_CHECK:,} 以上が要る）")
    else:
        L.append(f"- 使っていない期間（{J7_UNUSED}）: このデータに、その期間の日は無い（無料の試しでは当たり前）")
    first, last = straddle_span(idx, sel)
    span, months = "–", 0
    if first is not None:
        span = f"{first:%Y-%m-%d}〜{last:%Y-%m-%d}"
        months = len(month_plain(pd.Series(0.0, index=idx[(idx > first) & (idx <= last)])))      # 月は、最初の t0（買う日の次の日）の月から数える
    L.append(f"- 対照（今の 490 社）の決算: {int(control.sum()):,}。期間（最初の買う日〜最後の売る日）: {span}・月の数 {months}"
             f"（{J7_MIN_MONTHS} 以上が要る。無料の試しでは、届かないのが当たり前）")
    return L, W


def counts(w: World, raw: np.ndarray, vo: np.ndarray, va: np.ndarray) -> tuple[list[str], list[str]]:
    """予行の中身（表から数えるだけ）。raw・vo・va は、取ったままの終値・出来高・売買代金（日 × 会社。w と同じ並び）。"""
    L: list[str] = []
    W: list[str] = []
    idx = w.index
    pit, now = w.pit.to_numpy(), w.now.to_numpy()
    L.append(f"- 計算に使う表: {len(idx):,} 日 × 会社 {w.close.shape[1]:,}（その時点の TOPIX500 に 1 日でも入った {int(pit.any(axis=0).sum()):,}・"
             f"今の 490 社 {int(now.any(axis=0).sum()):,}）")
    on = pit.any(axis=1)
    if not on.any():
        return L, ["⚠ 予行はできない: その時点の TOPIX500 のある日が無い"]
    if not now.any():
        W.append("⚠ 今の 490 社が 1 社も見つからない（対照の表が空）")
    e_pit, e_now = eligible(w, w.pit).to_numpy(), eligible(w, w.now).to_numpy()
    cells = int(e_pit.sum())
    share = lambda a: "–" if not cells else f"{int(a.sum()) / cells:.1%}"

    def by_year(part: np.ndarray, base: np.ndarray | None = None) -> str:
        a = pd.Series(part.sum(axis=1), index=idx).groupby(idx.year).sum()
        if base is None:
            return "、".join(f"{y}: {int(v):,}" for y, v in a.items())
        b = pd.Series(base.sum(axis=1), index=idx).groupby(idx.year).sum()
        return "、".join(f"{y}: {a[y] / b[y]:.0%}" for y in a.index if b[y])

    n_pit, n_now = e_pit.sum(axis=1)[on], e_now.sum(axis=1)[on]
    L.append(f"- その日に売買できる対象の会社（1 日あたり。対象のある {int(on.sum()):,} 日）: 時点ごと 最小 {int(n_pit.min())}〜最大 {int(n_pit.max())}、"
             f"対照 最小 {int(n_now.min())}〜最大 {int(n_now.max())}")
    few = int((n_pit < H.MIN_VALID).sum()), int((n_now < H.MIN_VALID).sum())
    if any(few):
        W.append(f"⚠ 売買できる対象の会社が {H.MIN_VALID} 社に届かない日がある（時点ごと {few[0]:,} 日・対照 {few[1]:,} 日。その日は選ばない）")
    names, x = inputs(w, w.pit, volume_inputs(w))
    own = len(names) - 5                                                          # 元の 24 個。後ろの 5 個が出来高の入力
    L.append("- 入力 24 個が全部そろっている割合（その時点の対象 × 日のうち。年ごと）: " + by_year(np.isfinite(x[:, :, :own]).all(axis=2) & e_pit, e_pit))
    L.append("- 出来高の入力 5 個が全部そろっている割合（同じ）: " + by_year(np.isfinite(x[:, :, own:]).all(axis=2) & e_pit, e_pit))
    never = [n for i, n in enumerate(names) if not np.isfinite(x[:, :, i][e_pit]).any()]
    if never:
        W.append("⚠ 1 つも値の無い入力がある（学習では使われない）: " + "、".join(never))
    else:
        L.append("- 1 つも値の無い入力: 無い")
    L.append(f"- 出来高のある割合 {share((vo > 0) & e_pit)}・売買代金のある割合 {share((va > 0) & e_pit)}（その時点の対象 × 日のうち）")
    with np.errstate(divide="ignore", invalid="ignore"):
        unit = va / (raw * vo)
        ratio = raw / w.close.to_numpy(dtype=float)
    unit = unit[e_pit & np.isfinite(unit) & (unit > 0)]
    mid = float(np.median(unit)) if len(unit) else float("nan")
    moved = int(((vo > 0) & np.isfinite(ratio) & (np.abs(ratio - 1) > 1e-6)).sum())
    L.append(f"- 売買代金 ÷（調整前の終値 × 出来高）: まん中 {mid:.3f}（1 の近くなら、出来高は株数・売買代金は円）。"
             f"分割・併合の前の出来高を、今の株数にそろえ直した {moved:,}（会社 × 日）")
    if not 0.8 <= mid <= 1.25:
        W.append("⚠ 売買代金 ÷（調整前の終値 × 出来高）のまん中が 1 から離れている（出来高か売買代金の単位が、見込みと違うおそれ）")
    if min(int(((vo > 0) & e_pit).sum()), int(((va > 0) & e_pit).sum())) < 0.95 * cells:
        W.append("⚠ 出来高か売買代金の欠けが多い（その時点の対象 × 日の 5% より多い）")
    y = answers(w, eligible(w, w.pit))
    has_y = np.isfinite(y.to_numpy(dtype=float)) & e_pit
    L.append(f"- 答え（これから {HOLD} 日の値動きの順位）のある割合: {share(has_y)}。学習に使える行（その時点の対象で、答えのある会社 × 日。年ごと）: " + by_year(has_y))
    first = pd.Timestamp(START).year
    if idx[0].year >= first:
        L.append(f"- 最初の年（{first} 年）の学習: {first} 年より前の日が無いので、このデータでは数えられない（無料の試しでは当たり前）")
    else:
        rows = learnable(idx, e_pit, y, first), learnable(idx, e_now, answers(w, eligible(w, w.now)), first)
        L.append(f"- 最初の年（{first} 年）の学習に使える行: 時点ごと {rows[0]:,}・対照 {rows[1]:,}（10,000 行以上が要る）")
        if min(rows) < 10_000:
            W.append(f"⚠ 最初の年（{first} 年）の学習に使える行が 10,000 行に届かない（その年は予測が出ない）")
    ahead = np.zeros(len(idx), dtype=bool)
    ahead[:-HOLD] = True                                                          # 先が 5 日そろっている日
    pool = e_pit & ~now & (np.asarray(idx >= START) & ahead)[:, None]
    L.append(f"- 使っていない会社での確認の母集団（その時点の対象で、今の 490 社に入っていない会社。{START[:7]}〜）: "
             f"延べ {int(pool.sum()):,}・会社 {int(pool.any(axis=0).sum()):,}")
    L.append("- 主は、配当込み（除く日は無い）" if w.dividends else
             f"- 主は、代わりの主（権利落ちの多い日を、帳と比べる相手の両方から除く形。除く日 {int(S.ex_window(idx).sum()):,} 日）")
    return L, W


# --------------------------------------------------------------------------- 通しの計算（S-M2・S-F1・S-M2b）と報告（8.7 の 8）
FLIPS = 10_000                              # 「偶然でもいくつ通るか」の、符号の入れ替えの回数
READINGS = {"first": "verdict_first", "registered": "verdict"}                   # 判定の読み方（8.8 の 25）→ verdicts の返り値の名前
READING_NAMES = {"first": "1 回目として（全期間の t 値の線も 1.65）", "registered": "登録どおり（全期間の t 値の線は、試した数の基準）"}
LABELS = {"S-M2": "機械学習で選んで 5 日持つ", "S-F1": "出来高の入力 5 個を足す（足した版 − 今の版）", "S-M2b": "週 1 回・上位 10 銘柄・次の日の引けで買う",
          "S-E1": "予想を 5% 以上引き上げた開示の後に 5 日", "S-J7": "決算の発表をまたいで 2 日持つ",
          "S-E1s": "予想を 5% 以上引き上げた開示の後に 5 日。小さい会社"}


def flip_counts(series: dict[str, pd.Series], split: str | dict[str, str] = SPLIT, n: int = FLIPS, seed: int = SEED) -> np.ndarray:
    """偶然でもいくつ通るか: 月ごとに、全部の系列の符号を同じ向きにそろえてでたらめに入れ替え、1 回ごとに、
    条件 ①〜③（前半・後半とも平均がプラス、後半だけ・全期間の t 値が 1.65 以上）を満たす系列の数を返す。

    cfdbot/wide/core.py の flip_counts と同じ考え方で、前半・後半だけを、決めた日付（split）で分ける。
    split に系列ごとの日付を渡すと、検証ごとの境で分ける（8.8 の 39）。
    """
    m = pd.concat(series, axis=1, sort=True)
    x = m.to_numpy(dtype=float)
    mask = np.isfinite(x)
    x0 = np.where(mask, x, 0.0)
    cuts = np.array([pd.Timestamp(split[c] if isinstance(split, dict) else split).to_datetime64() for c in m.columns])
    second = mask & (m.index.to_numpy()[:, None] >= cuts[None, :])
    first = mask & ~second
    xa, xb = np.where(first, x0, 0.0), np.where(second, x0, 0.0)
    cnt, na, nb = mask.sum(0).astype(float), first.sum(0).astype(float), second.sum(0).astype(float)
    s2, s2b = (x0 ** 2).sum(0), (xb ** 2).sum(0)
    rng = np.random.default_rng(seed)
    out = [np.zeros(0, dtype=int)]
    for start in range(0, n, 1000):
        signs = rng.choice((-1.0, 1.0), size=(min(1000, n - start), x.shape[0]))
        with np.errstate(divide="ignore", invalid="ignore"):
            mean, ma, mb = (signs @ x0) / cnt, (signs @ xa) / na, (signs @ xb) / nb
            var, varb = (s2 - cnt * mean ** 2) / (cnt - 1), (s2b - nb * mb ** 2) / (nb - 1)
            t = np.where((var > 0) & (cnt >= 3), mean / np.sqrt(var / cnt), np.nan)        # 3 か月に満たなければ t 値は無い（ST.t_value と同じ）
            t2 = np.where((varb > 0) & (nb >= 3), mb / np.sqrt(varb / nb), np.nan)
            ok = (ma > 0) & (mb > 0) & (t2 >= ST.T_MIN) & (t >= ST.T_MIN)
        out.append(ok.sum(axis=1))
    return np.concatenate(out)


def _one(pit: dict, control: dict, check: dict, refs: dict, trials: int, base: dict | None = None, split: str = SPLIT,
         tradable_mean: float | None = None, blocks: tuple[str, ...] = ()) -> dict:
    """1 つの検証の、判定・確認・対照・偏りの大きさ・参考・表の行（2 つの読み方とも）。base ＝ 土台の検証（S-M2）の結果。

    split ＝ その検証の、前半・後半の境。tradable_mean ＝ 運用で買える開示だけの版の、全期間の d の平均（S-E1 の R1。8.4）。
    blocks ＝ お金を入れる検討に進めない、ほかの理由（S-J7 の点検の印。8.8 の 66）。
    """
    v, k = verdicts(pit["d"], pit["placebo"], trials, split), verdicts(control["d"], control["placebo"], trials, split)
    rows = {key: outcome(v[key], check["status"], k[key], base_closed=bool(base and base["rows"][key]["closed"]),
                         unclipped_mean=refs["unclipped"]["mean"], tradable_mean=tradable_mean, blocks=blocks) for key in READINGS.values()}
    return {"pit": v, "control": k, "check": {x: y for x, y in check.items() if x != "null"},
            "bias": bias(control["d"], pit["d"]), "refs": refs, "rows": rows, "gross": pit["real"], "d": pit["d"], "split": split}


def event_test(w: World, t: pd.DataFrame, info: dict, trials: int, draws: int = DRAWS) -> dict:
    """S-E1 を、時点ごとの版と対照の版で数える（4.4・8.2 の 6・8.4）。t・info ＝ 財務の表と、その読み込みの記録（F.load の返り値）。

    前半（使っていない期間）と後半の境は E1_SPLIT。確認は、使っていない期間での確認（period_check）。columns ＝ 8.4 の参考の列。
    R1 の全期間の平均がプラスでなければ、候補にしない（outcome の tradable_mean）。
    """
    T = event_tables(w, F.events(t))
    e_pit, e_now = eligible(w, w.pit), eligible(w, w.now)
    pit, con = (event_arm(w, T["up"], T["has"], e, draws, start=E1_START) for e in (e_pit, e_now))
    cols = event_columns(w, t, T, e_pit, draws)
    refs = references(w, pit, weights=event_book, start=E1_START, monthly=month_plain)
    out = _one(pit, con, period_check(pit, w.index, E1_START, E1_SPLIT, E1_MIN), refs, trials, split=E1_SPLIT, tradable_mean=cols["R1"]["mean"])
    return {**out, "columns": cols, "notes": _annual_note(info)}


def study(w: World, before: int, planned: int, reading: str, weekly: bool, scorer: Callable | None = None, draws: int = DRAWS,
          flips: int = FLIPS, original: pd.Series | None = None, log: Callable[[str], None] = print,
          fins: tuple[pd.DataFrame, dict] | str | None = None, small: World | str | None = None) -> dict:
    """S-M2・S-F1・（weekly なら）S-M2b・（fins があれば）S-E1・（weekly で fins があれば）S-J7 を、時点ごとの版と対照の版で計算して、
    判定・確認・偏りの大きさ・参考の数字を返す。small（小さい会社の表。build_small）を渡すと、S-E1s も数える（9.2）。

    weekly ＝ 8.5 の案 A（S-M2b と S-J7 を足す）。案 B なら、どちらも計算しない。S-J7 のでたらめにずらす回数は、draws と J7_DRAWS の小さい方（元と同じ 200 回まで）。

    before ＝ 計算の前の試した数、planned ＝ この文書で計画した検証の数（8.2 の 7: 線は、計画した最後の数 before + planned で 1 つ）。
    reading ＝ 判定の読み方（"first" か "registered"。8.8 の 25）。S-M2 がその読み方で閉じたら、S-M2b は計算しない（8.5）。
    scorer(w, 対象, 足す入力) ＝ 点数の作り方（既定は scores。試験では、速いものに替える）。original ＝ 元の M2（Yahoo）の月ごとの d（4.2 の参考）。
    fins ＝ 財務の表と読み込みの記録（F.load の返り値）。文字なら、S-E1 を作れなかった理由（計算しない・試した数に入れない。8.2 の 6）。
    small が文字なら、小さい会社の表を作れなかった理由（S-E1s は計算しない・試した数に入れない。8.8 の 59）。
    """
    if reading not in READINGS:
        raise ValueError(f"判定の読み方が違う: {reading!r}")
    if small is not None and fins is None:
        raise ValueError("S-E1s（小さい会社で確かめる形）には、財務の表が要る")
    if w.volume is None or w.value is None:
        raise ValueError("出来高・売買代金の表が無い（S-F1 を作れない）")
    scorer = scorer or (lambda u, member, extra: scores(u, member, extra, log=log))
    key, trials = READINGS[reading], before + planned
    vol = volume_inputs(w)
    sides = {}
    for side, member, name in (("pit", w.pit, "その時点の TOPIX500"), ("control", w.now, "対照（今の 490 社）")):
        elig = eligible(w, member)
        log(f"{name}: S-M2 の点数を作る（毎年、その年より前だけで学び直す）…")
        score = scorer(w, member, None)
        m2 = arm(w, score, elig, draws)
        log(f"{name}: S-F1 の点数を作る（出来高の入力 5 個を足して、同じように学び直す）…")
        sides[side] = {"elig": elig, "score": score, "S-M2": m2, "S-F1": compare(w, scorer(w, member, vol), m2, draws)}
    pit, con = sides["pit"], sides["control"]
    log("使っていない会社での確認・偏りの大きさ・参考の列を数える…")
    tests = {"S-M2": _one(pit["S-M2"], con["S-M2"], confirm(w, pit["S-M2"]["sel"], pit["elig"], draws), references(w, pit["S-M2"]), trials)}
    tests["S-F1"] = _one(pit["S-F1"], con["S-F1"], confirm(w, pit["S-F1"]["sel"], pit["elig"], draws),
                         references(w, pit["S-F1"], base=pit["S-M2"]), trials, base=tests["S-M2"])
    if not weekly:
        tests["S-M2b"] = {"skipped": "8.5 の案 B（足さない）なので、計算しない"}
    elif tests["S-M2"]["rows"][key]["closed"]:
        tests["S-M2b"] = {"skipped": "S-M2 が閉じたので、計算しない（8.5。試した数に入れない）"}
    else:
        log("S-M2b（週 1 回の形）を、同じ点数で数える…")
        b_pit, b_con = (weekly_arm(w, x["score"], x["elig"], draws) for x in (pit, con))
        fx = weekly_forward(w.r, bench(w.r, b_pit["elig"]), b_pit["starts"], skip=w.skip)
        tests["S-M2b"] = _one(b_pit, b_con, confirm(w, b_pit["sel"], pit["elig"], draws, fx=fx), references(w, b_pit, weights=weekly_book),
                              trials, base=tests["S-M2"])
    if isinstance(fins, str):
        tests["S-E1"] = {"skipped": f"作れない（8.2 の 6。試した数に入れない）: {fins}"}
    elif fins is not None:
        log("S-E1（予想を 5% 以上引き上げた開示の後に 5 日）を、同じ表で数える…")
        tests["S-E1"] = event_test(w, fins[0], fins[1], trials, draws)
    if fins is not None and not weekly:
        tests["S-J7"] = {"skipped": "8.5 の案 B（足さない）なので、計算しない"}
    elif isinstance(fins, str):
        tests["S-J7"] = {"skipped": f"作れない（財務を使えない。8.2 の 6。試した数に入れない）: {fins}"}
    elif fins is not None:
        log("S-J7（決算の発表をまたいで 2 日持つ）を、同じ表で数える…")
        tests["S-J7"] = straddle_test(w, fins[0], trials, min(draws, J7_DRAWS))
    if isinstance(small, str):
        tests["S-E1s"] = {"skipped": f"作れない（8.8 の 59。試した数に入れない）: {small}"}
    elif small is not None and isinstance(fins, str):
        tests["S-E1s"] = {"skipped": f"作れない（財務を使えない。8.2 の 6。試した数に入れない）: {fins}"}
    elif small is not None:
        log("S-E1s（小さい会社で、予想を 5% 以上引き上げた開示の後に 5 日）を数える…")
        tests["S-E1s"] = small_test(small, fins[0], fins[1], trials, draws)
    done = [n for n, t in tests.items() if "skipped" not in t]
    series = {n: tests[n]["d"] for n in done if tests[n]["pit"]["n"] >= 3}
    cuts = {n: tests[n]["split"] for n in series}                                 # 前半・後半の境は、検証ごとの決まりのまま（8.8 の 39）
    chance = W.chance(sum(tests[n]["pit"]["pass3"] for n in series), flip_counts(series, cuts, n=flips)) if series and flips else None
    gap = None
    if original is not None:
        x = (con["S-M2"]["d"] - original).dropna()
        gap = {"n": len(x), "mean": float(x.mean()) if len(x) else float("nan"), "t": ST.t_value(x)}
    return {"tests": tests, "done": done, "before": before, "planned": planned, "trials": trials, "threshold": expected_max_z(trials),
            "reading": reading, "dividends": w.dividends, "first": w.index[0], "last": w.index[-1], "names": int(w.close.shape[1]),
            "chance": chance, "original": gap}


# --------------------------------------------------------------------------- 報告（output/jquants/<日時>/recheck.md）
def _pct(x, digits: int = 1) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x * 100:+.{digits}f}%"


def _num(x, digits: int = 2) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x:.{digits}f}"


def _share(x) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x * 100:.1f}%"


def _straddle_lines(t: dict) -> str:
    """S-J7 の、2 つの確認の行と、点検（少数の大当たり頼み）の行（8.8 の 65・66）。"""
    c, h = t["check"], t["hits"]

    def part(name: str, what: str, p: dict) -> str:
        return (f"    - {name}: **{p['status']}** — {what}決算 {p['events']:,} 回（最低 {p['minimum']:,}）・{p['months']} か月。"
                f"月の平均 {_pct(p['mean'], 2)}（プラスが要る）、コストの前の「帳 − 比べる相手」（1 日あたり）{_pct(p['real'], 3)}、"
                f"でたらめより良い割合 {_share(p['share'])}（線 95%）")

    sign = (f"  - 点検（少数の大当たり頼み。8.8 の 66）: **{'印あり' if h['sign'] else '印なし'}** — 決算 {h['n']:,} 回の、"
            f"2 日の「株 − 比べる相手」（コストの前）の平均 {_pct(h['mean'], 3)}・上位 1%（{h['k']:,} 回）を除いた平均 "
            f"{_pct(h['trim'], 3)}（除いた平均が、全部の平均の半分未満なら、印あり）")
    return "\n".join([f"  - 確認（2 つを 1 つの言葉にしたもの。8.8 の 65）: **{c['status']}**",
                      part("使っていない会社（買う日に、今の 490 社に入っていない会社の決算だけの帳）", "", c["parts"]["names"]),
                      part(f"使っていない期間（{J7_UNUSED}）", "その期間の", c["parts"]["period"]), sign])


def _check_line(t: dict) -> str:
    """確認の行（1 章）。使っていない会社での確認（S-M2 など）か、使っていない期間での確認（S-E1）。確認の無い検証（S-E1s）は、その旨と対象の数。
    確認が 2 つある検証（S-J7）は、2 つの行と、点検（少数の大当たり頼み）の行。"""
    c = t["check"]
    if c is not None and "parts" in c:
        return _straddle_lines(t)
    if c is None:
        f = t["facts"]
        return (f"  - 確認は無い（期間の全部が、使っていないデータ。対照の版も無い。8.8 の 61）。事象の数 {f['events']:,}。"
                "対象の会社の数（その日に売買できる会社。年ごとの平均）: " + "、".join(f"{y}: {x:,.0f}" for y, x in f["members"].items()))
    if "events" in c:
        return (f"  - 使っていない期間（{E1_UNUSED}）での確認: **{c['status']}** — その期間の事象 {c['events']:,}（最低 {c['minimum']}）・{c['months']} か月。"
                f"月の平均 {_pct(c['mean'], 2)}（プラスが要る）、コストの前の「帳 − 比べる相手」（1 日あたり）{_pct(c['real'], 3)}、"
                f"でたらめより良い割合 {_share(c['share'])}（線 95%）")
    return (f"  - 使っていない会社での確認（今の 490 社に入っていない会社の株だけ。選び直さない）: **{c['status']}** — 延べ {c['days']:,}（最低 {MIN_DAYS}）・"
            f"会社 {c['names']:,}（最低 {MIN_NAMES}）。持つあいだの「株 − 対象の平均」の平均 {_pct(c['real'], 3)}、でたらめより良い割合 {_share(c['share'])}（線 95%）")


def report(r: dict, checks: list[str] | None = None, made: str = "") -> str:
    """報告の文。1 章が判定（4.5 と 8.2 の 8 の表のどの行か）、2 章が対照と偏りの大きさ、3 章が参考、4 章が点検。"""
    key, other = READINGS[r["reading"]], READINGS["registered" if r["reading"] == "first" else "first"]
    other_name = READING_NAMES["registered" if r["reading"] == "first" else "first"]
    tests, done = r["tests"], r["done"]
    out = ["# 生存者バイアスを取り除いた確かめ直し（J-Quants。docs/survivorship.md）", ""]
    if made:
        out.append(f"- 計算した日時: {made}")
    out.append(f"- データ: {r['first']:%Y-%m-%d}〜{r['last']:%Y-%m-%d}（計算に使う表の会社 {r['names']:,}）。判定の期間は {START[:7]}〜、前半・後半の境は {SPLIT[:7]}")
    if "S-E1" in done:
        out.append(f"- S-E1 の判定の期間は {E1_START[:7]}〜、前半・後半の境は {E1_SPLIT[:7]}（前半 ＝ 使っていない期間 {E1_UNUSED}）")
    if "S-J7" in done:
        f = tests["S-J7"]["facts"]
        out.append(f"- S-J7 の判定の期間は {f['start']:%Y-%m-%d}〜{f['end']:%Y-%m-%d}（最初の買う日〜最後の売る日）、前半・後半の境は {tests['S-J7']['split'][:7]}"
                   f"（月の数で半分）。決算 {f['events']:,} 回（対照の版 {f['control_events']:,} 回）。偶然との比べは、同じ会社・同じ四半期の中で日をずらす {f['draws']:,} 回")
    if "S-E1s" in done:
        out.append(f"- S-E1s（小さい会社）の判定の期間は {tests['S-E1s']['facts']['start']}〜（対象の会社ができた最初の日）、前半・後半の境は {tests['S-E1s']['split'][:7]}"
                   "（月の数で半分）。判定は「1 回目として」だけ（ほかの検証の読み方に関係なく。8.8 の 61）。対照の版・確認は無い")
    out += ["- 配当の扱い: " + ("**配当込み**（権利落ちの日に 1 株配当を足し戻す。4.1 の主）" if r["dividends"] else
                               "**代わりの主**（配当金のデータを使えないので、3 月・9 月の最後の 5 営業日と翌月の最初の 2 営業日を、帳と比べる相手の両方から除く。4.1）"),
            (f"- 試した数: 計算の前 {r['before']} ＋ この文書で計画した {r['planned']} ＝ {r['trials']}（登録どおりの読みの、全期間の t 値の線は {r['threshold']:.3f}。8.2 の 7）。"
             f"ここで計算したのは {len(done)} つ（{'・'.join(done)}）。**`docs/review.md` に書く試した数は {r['before'] + len(done)}**"
             f"（計算の前 {r['before']} ＋ 計算した {len(done)}。計算しなかった検証は数えない。8.2 の 7）"),
            f"- **判定の読み方**（計算の前に利用者が決めた）: {READING_NAMES[r['reading']]}。もう一方の読み（{other_name}）は、参考の列",
            ("- 条件: ①前半・後半とも平均がプラス ②後半だけで t 値 1.65 以上 ③全期間の t 値が線以上 ④でたらめな選び直しより良い割合 95% 以上。"
             "「使えそう」＝ 4 つとも。「まだ判断できない」＝ ①④ を満たし、全期間の t 値が 1.65 以上。それ以外は「使えない」"),
            "", "## 1. 判定", "",
            "| 検証 | 判定 | 参考: もう一方の読み | 月の数 | 月の平均（年率） | 前半 | 後半 | 全期間の t 値 | 後半だけの t 値 | 偶然より良い割合 | 使っていない会社（期間）での確認 | 対照の版の判定 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for n in done:
        t = tests[n]
        v, k = t["pit"], t["control"]
        mine, alt = (READINGS["first"], READINGS["registered"]) if t.get("first_only") else (key, other)
        out.append(f"| {n}（{LABELS[n]}） | **{v[mine]}** | {v[alt]} | {v['n']} | {_pct(v.get('mean'), 2)}（{_pct(12 * v['mean'] if 'mean' in v else None)}） | "
                   f"{_pct(v.get('mean1'), 2)} | {_pct(v.get('mean2'), 2)} | {_num(v.get('t'))} | {_num(v.get('t2'))} | {_share(v.get('placebo'))} | "
                   f"{t['check']['status'] if t['check'] else '–'} | {k[key] if k else '–'} |")
    out.append("")
    for n in tests:
        t = tests[n]
        if "skipped" in t:
            out.append(f"- **{n}（{LABELS[n]}）: 計算していない** — {t['skipped']}")
            continue
        row, alt = t["rows"][key], t["rows"][other]
        out.append(f"- **{n} → {row['row']}**: {row['text']}" + ("" if alt["row"] == row["row"] else f"（参考の読みでは「{alt['row']}」）"))
        out.append(_check_line(t))
        out += [f"  - 注: {x}" for x in t.get("notes", [])]
    out.append(f"- お金を入れる検討に進めるもの: {'・'.join(n for n in done if tests[n]['rows'][key]['money']) or '無い'}"
               "（「候補」でも、コスト・約定の決まりを確かめてから、利用者が決める）")
    c = r["chance"]
    if c:
        out.append(f"- **偶然でもいくつ通るか**（判定は変えない）: 条件 ①〜③（線は 1.65）を本物で満たしたのは {c['real']} つ。月ごとの符号をでたらめに入れ替えると、"
                   f"平均 {_num(c['mean'], 3)} つが通り、1 つ以上通る割合は {_share(c['any'])}、本物の数以上が通る割合は {_share(c['atleast'])}")
    out.append("- コストの前の「帳 − 比べる相手」（1 日あたり）: " + "・".join(f"{n} {_pct(tests[n]['gross'], 3)}" for n in done))
    out += ["", "## 2. 対照（今の 490 社）と、偏りの大きさ（判定しない・試した数に入れない。対照で条件を満たしても使わない）", "",
            "| 検証 | 対照の版: 月の平均（年率） | 全期間の t 値 | 後半だけの t 値 | 偶然より良い割合 | 対照の版の判定（参考の読み） | 偏りの大きさ（対照 − 時点ごと。月の平均／年率） | t 値 | 月の数 |",
            "|---|---|---|---|---|---|---|---|---|"]
    for n in done:
        k, b = tests[n]["control"], tests[n]["bias"]
        if k is None:                                                             # 対照の版の無い検証（S-E1s）
            continue
        out.append(f"| {n} | {_pct(k.get('mean'), 2)}（{_pct(12 * k['mean'] if 'mean' in k else None)}） | {_num(k.get('t'))} | {_num(k.get('t2'))} | {_share(k.get('placebo'))} | "
                   f"{k[key]}（{k[other]}） | {_pct(b['mean'], 2)}／{_pct(12 * b['mean'])} | {_num(b['t'])} | {b['n']} |")
    g = r["original"]
    out += ["", "- 偏りの大きさがプラスなら、今残っている会社だけで数えた分だけ良く見えていた（生存者バイアスの分。作ったデータの見当では年 +0.7〜3.3%）",
            ("- 参考（4.2）: 対照の S-M2 − 元の M2（Yahoo）の月ごとの差: " + (f"平均 {_pct(g['mean'], 2)}（年率 {_pct(12 * g['mean'])}）・t 値 {_num(g['t'])}・{g['n']} か月"
             "（データの出所・学習の長さ・配当の扱いの違いの大きさ）" if g else "出していない（元の M2 の月ごとの系列を渡していない）")),
            "", "## 3. 参考（判定しない・試した数に入れない。ここから良いものを選んで作り直さない）", ""]
    for n in done:
        f = tests[n]["refs"]
        big, od = f["big"], f["other_dividends"]
        out += [f"- {n}",
                (f"  - ±30% にそろえない版（8.3）: 月の平均 {_pct(f['unclipped']['mean'], 2)}（年率 {_pct(12 * f['unclipped']['mean'])}）・t 値 {_num(f['unclipped']['t'])}。"
                 f"持っていた株の延べ {big['held']:,} のうち、1 日に ±30% を超えた日 {big['over']:,}（うち下げ {big['down']:,}・うち上場をやめる前の {NEAR_END} 取引日の内 {big['near_end']:,}）"),
                f"  - 上場をやめる前の最後の {LAST_DAYS} 取引日を除いた版（4.1）: 月の平均 {_pct(f['last_days']['mean'], 2)}・t 値 {_num(f['last_days']['t'])}",
                "  - 配当のもう一方の作り方（4.1）: " + (f"月の平均 {_pct(od['mean'], 2)}・t 値 {_num(od['t'])}" if od else "作れない（配当金のデータが無い）")]
        if tests[n].get("first_only"):
            c = tests[n]["columns"]["R1"]
            out.append(f"  - 運用で買える開示だけの版（R1。8.4 と同じ読み方）: 事象 {c['events']:,}・{c['n']} か月・月の平均 {_pct(c['mean'], 2)}（年率 {_pct(12 * c['mean'])}）・"
                       f"t 値 {_num(c['t'])}・前半 {_pct(c['mean1'], 2)}・後半 {_pct(c['mean2'], 2)}・偶然より良い割合 {_share(c['placebo'])}")
    cols = tests["S-E1"].get("columns") if "S-E1" in done else None
    if cols:
        out += ["", "### S-E1 の 8.4 の列（先に登録した参考。判定しない・通っても使わない。R1 の全期間の平均がプラスでなければ、少額の本番の候補にしない）", "",
                "| 列 | 事象の数 | 月の数 | 月の平均（年率） | t 値 | 前半 | 後半 | 偶然より良い割合 |", "|---|---|---|---|---|---|---|---|"]
        out += [f"| {k}（{E1_COLUMNS[k]}） | {c['events']:,} | {c['n']} | {_pct(c['mean'], 2)}（{_pct(12 * c['mean'])}） | {_num(c['t'])} | {_pct(c['mean1'], 2)} | "
                f"{_pct(c['mean2'], 2)} | {_share(c['placebo'])} |" for k, c in cols.items()]
    out += ["", "## 4. 点検", ""] + (checks or ["- （点検の行は、計算の前に画面に出したもの）"])
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- 1 回だけの計算（./cfd jquants recheck。8.7 の 10・8.8 の 70）
MARKER = "RECHECK_DONE.json"                # 1 回だけの印（取ったデータの置き場所の中。消さない）
RESULT: dict = {}                           # 計算した後に、指令役が日付と判定を書く（空でなければ、動かしても止まる）
PLAN_A: bool | None = True                  # 利用者の決め ①（2026-12-08「入れる」。8.5・9.3）: True ＝ 案 A（S-J7 と S-M2b を足す）、False ＝ 案 B
READING: str | None = "first"               # 利用者の決め ②（2026-12-08「そろえる」。8.8 の 25・9.3）: "first" ＝ 1 回目として、"registered" ＝ 登録どおり
GO: str | None = None                       # 指令役の合図（8.8 の 71）: 有料のデータの点検と予行の行を見て「計算してよい」と書いた日付（"YYYY-MM-DD"）。None ＝ まだ（動かしても止まる）
BEFORE = (103, 110)                         # 計算の前の試した数の幅（8.8 の 38）: 決算の検証 3・自社株買い 1・オプションの情報 2（docs/option_vol.md）・流れの強さ 1（docs/trend_vol.md。2026-12-23 に足した）が、先に済んでも通る
PLANNED = {True: 6, False: 4}               # この文書で計画した検証の数（案 A ＋ S-E1s ＝ 6、案 B ＋ S-E1s ＝ 4。8.8 の 38）
M2_SERIES = Path("data") / "bundle" / "series" / "M2.csv"   # 元の M2 の月ごとの系列（束ねる検証で書き出したもの。8.8 の 40）


def marker(root: Path) -> Path:
    return Path(root) / MARKER


def refuse(root: Path, before: int | None) -> str | None:
    """計算してはいけない理由（無ければ None）: もう計算した・利用者の決めが道具に無い・指令役の合図がまだ・試した数が違う（8.8 の 70・71）。"""
    if RESULT or marker(root).exists():
        return (f"確かめ直しは、もう 1 回計算した（印 {marker(root)}・道具の RESULT）。動かし直さない（docs/survivorship.md 8.7 の 10）。"
                "結果は、docs/survivorship.md と、印に書いてある報告を見る")
    if PLAN_A is None or READING not in READINGS:
        return ("利用者の 2 つの決め（8.5 の案 A か B か・判定の読み方）が、まだ道具に書かれていない（docs/survivorship.md 9.3）。"
                "決まったら、指令役が道具に書く（Mac では選べない）。今できるのは点検だけ: ./cfd jquants recheck --check")
    if not (isinstance(GO, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", GO)):
        return ("指令役の「計算してよい」が、まだ道具に書かれていない（docs/survivorship.md 8.8 の 71）。"
                "有料のデータの点検と予行の行を、指令役が見てから、日付（YYYY-MM-DD）を書く（Mac では書かない）。今できるのは点検だけ: ./cfd jquants recheck --check")
    if before is None or not BEFORE[0] <= before <= BEFORE[1]:
        return (f"--before <計算の前の試した数> が要る（その時点の docs/review.md の数。{BEFORE[0]}〜{BEFORE[1]} の内。"
                f"docs/survivorship.md 8.8 の 38）。受け取った数: {before}")
    return None


def gate(root: Path, before: int | None, trading_days) -> None:
    """計算の前の、すぐ確かめられる止め（8.8 の 70）。通らなければ J.Stop。点検と予行の ⚠ は、この後で見る。"""
    why = refuse(root, before)
    if why:
        raise J.Stop(why)
    if trading_days is None:
        raise J.Stop("--trading-days <別の出所の営業日の表> が要る（行なしの平日を突き合わせた点検に ⚠ が無いこと。docs/survivorship.md 8.2 の 8）")
    plan = S.only_plan(J.load_state(Path(root)))
    if plan != PREMIUM:
        raise J.Stop(f"取ったデータが Premium のひとそろいではない（プラン {plan}）。判定の計算は、Premium で続けて取ったひとそろいだけ"
                     "（docs/survivorship.md 8.2 の 5）")


def original_m2(path: Path = M2_SERIES) -> pd.Series | None:
    """元の M2（Yahoo）の月ごとの d（束ねる検証で書き出したファイル。列 month・d）。ファイルが無ければ None（「出していない」）。"""
    path = Path(path)
    if not path.exists():
        return None
    df = pd.read_csv(path)
    if not {"month", "d"} <= set(df.columns):
        raise J.Stop(f"{path} に列 month・d が無い（元の M2 の系列として読めない。8.8 の 40）")
    d = pd.Series(pd.to_numeric(df["d"], errors="coerce").to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(df["month"]))).dropna()
    d.index = d.index + pd.offsets.MonthEnd(0)
    return d.sort_index()


def run(p: Prep, before: int, out: Path = Path("output") / "jquants", series: Path = M2_SERIES, checks: list[str] | None = None,
        made: str | None = None, log: Callable[[str], None] = print, **study_args) -> Path:
    """1 回だけの計算（8.8 の 70）。p ＝ 予行でそろえた表（rehearsal の 3 つ目の返り値）。報告を書いてから、印を置く。返り値は報告のファイル。

    案（A か B か）と判定の読み方は、道具に書いてある利用者の決め（PLAN_A・READING）。指令役の合図（GO）が無ければ、計算しない。
    主（配当込みか、代わりの主か）は、p を作ったときに決まっている。
    財務の表・小さい会社の表を作れないときは、その理由を渡して、その検証だけ「作れない」にする。点検と予行の ⚠ を見るのは、呼ぶ側（コマンド）。
    """
    why = refuse(p.root, before)
    if why:
        raise J.Stop(why)
    fins = fins_of(p, log)
    try:
        small: World | str = build_small(p.panel, p.lists, p.div, p.w.dividends, p.prices)
    except J.Stop as e:
        small = str(e)
    r = study(p.w, before, PLANNED[PLAN_A], READING, weekly=PLAN_A, original=original_m2(series), log=log, fins=fins, small=small, **study_args)
    made = made or f"{pd.Timestamp.now(tz='Asia/Tokyo'):%Y%m%d-%H%M}"
    folder = Path(out) / made
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "recheck.md"
    f.write_text(report(r, checks, made=made), encoding="utf-8")
    marker(p.root).write_text(json.dumps({"date": made, "report": str(f), "before": before, "planned": r["planned"], "trials": r["trials"],
                                          "plan": "A" if PLAN_A else "B", "reading": READING, "go": GO, "dividends": bool(r["dividends"]),
                                          "done": r["done"]}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return f
