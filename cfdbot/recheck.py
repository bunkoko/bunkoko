"""生存者バイアスを取り除いて確かめ直す計算の部品: S-M2・S-F1（docs/survivorship.md 4.1〜4.3・8.2・8.3・8.8。段階 3 の 5〜7）。

cfdbot/survivorship.py が作る表（調整後の値段・その時点の TOPIX500・リターン）を受け取って、元の M2・F1 と同じ学び方・同じ売買の形で数える。
元（cfdbot/stocks_short.py・cfdbot/agents）と違うのは、順位・学習の行・上位 10%・比べる相手・でたらめな選び直しを、
「その日の対象のうち、その日に売買できる会社」の中で取ること（8.2 の 1）。入力の窓は、対象に入る前の値段も使う（8.2 の 2）。
持っている株は、対象から外れても・上場をやめても、決めた日数のあいだ帳に残す（4.1）。
ネットにはつながない。ここは部品で、判定の計算を 1 回だけ動かす入口と報告は、この後に足す。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from . import stocks as ST
from . import stocks_short as H
from . import survivorship as S
from .agents import evaluator as E
from .agents import extra as X

START, SPLIT = "2010-01-01", "2018-01-01"   # 判定の期間の始まりと、前半・後半の境（4.2・4.3）
HOLD, COST = H.HOLD, H.COST                 # 5 日持つ・往復 0.10%（元のまま）
DRAWS, SEED, PASS = 300, 11, 0.95           # でたらめな選び直しの回数・乱数の種・「偶然より良い割合」の線
MIN_DAYS, MIN_NAMES = 500, 30               # 使っていない会社での確認の最低件数（4.1。延べと会社の数）
LAST_DAYS, NEAR_END = 5, 20                 # 参考: 上場をやめる前の最後の 5 取引日を除く（4.1）・±30% を超えた日のうち最後の 20 取引日の内（8.3）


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


def build(panel: S.Panel, lists: dict[str, pd.DataFrame], tickers, dividends: pd.DataFrame | None = None,
          use_dividends: bool | None = None) -> World:
    """取ったファイルの表（S.load_panel）と月末の一覧から、計算に使う表を作る。

    dividends（code・ex_date・amount）を渡さなければ、代わりの主（4.1）。渡しても、8.2 の 4 の「取れた」の線に届かなければ
    use_dividends=False で代わりの主にする（配当込みの列は、参考のために残る）。
    """
    open_, close, _ = S.adjusted(panel)
    pit = S.topix500(lists, close.index, close.columns)
    now = control_members(close, S.current_members(close.columns, tickers), pit.to_numpy().any(axis=1))
    cols = close.columns[pit.to_numpy().any(axis=0) | now.to_numpy().any(axis=0)]
    o, c, raw = open_[cols], close[cols], panel.raw[cols]
    div = None if dividends is None else dividends[dividends["code"].astype(str).isin(set(cols))]
    ratio = (raw / c).where((raw > 0) & (c > 0))                 # 分割・併合の前の出来高を、今の株数の単位にそろえる
    return World(open=o, close=c, ret=S.returns(o, c, raw, div), pit=pit[cols], now=now[cols], volume=panel.volume[cols] * ratio,
                 value=panel.value[cols], dividends=(dividends is not None) if use_dividends is None else bool(use_dividends))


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


def confirm(w: World, sel: np.ndarray, elig: pd.DataFrame | np.ndarray, draws: int = DRAWS, seed: int = SEED + 1) -> dict:
    """使っていない会社での確認（4.1）。時点ごとの版が選んだ株のうち、今の 490 社に入っていない会社の株（選び直さない）の、
    その後 5 日の「株 − 対象の平均」の平均を、同じ日に同じ数を、今の 490 社に入っていない対象の会社からでたらめに選んだ場合と比べる。"""
    e = np.asarray(elig, dtype=bool)
    fx = forward_excess(w.r, bench(w.r, e), HOLD, w.skip)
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
        return {"n": len(d), "verdict": "判定できない", "verdict_first": "判定できない", "placebo": placebo}
    j = ST.judge(d, split, n_trials, placebo)
    c1 = bool(np.isfinite(j["mean1"]) and np.isfinite(j["mean2"]) and j["mean1"] > 0 and j["mean2"] > 0)
    c4 = placebo is None or placebo >= PASS
    if c1 and c4 and j["t2"] >= ST.T_MIN and j["t"] >= ST.T_MIN:
        first = "使えそう"
    else:
        first = "まだ判断できない" if c1 and c4 and j["t"] >= ST.T_MIN else "使えない"
    return {**j, "verdict_first": first}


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


def reference_d(w: World, a: dict, base: dict | None = None, r: np.ndarray | None = None, rule: World | None = None) -> pd.Series:
    """同じ点数のまま、損益の数え方だけを替えた d（月ごと）。base を渡すと、差（入力を足した版 − 今の版）で数える。

    r: 値動きの列を替える（切り捨てない列など。比べる相手も同じ列から作る）。rule: 配当の扱いを替えた World（除く日が変わる）。
    """
    u = rule or w
    r = u.r if r is None else r

    def daily(x: dict) -> pd.Series:
        sel = entries(u, E.top_k(x["score"], H.TOP_SHARE, H.MIN_VALID))
        return book(u, sel, x["elig"], COST, r)["d"]

    if base is None:
        return ST.month_sum(daily(a)[w.index >= START])
    diff = daily(a) - daily(base)
    return diff[diff.index >= START].resample("ME").sum()


def references(w: World, a: dict, base: dict | None = None) -> dict:
    """参考の数字（判定しない・試した数に入れない）。

    - unclipped: ±30% にそろえない版（8.3）。big は、持っていた株の延べのうち ±30% を超えた日の数（うち下側・うち上場をやめる前の 20 営業日の内）
    - last_days: 上場をやめた会社の最後の 5 営業日の値動きを数えない版（4.1）
    - other_dividends: 配当のもう一方の作り方（4.1）。配当金のデータが無いときは None
    """
    def stat(d: pd.Series) -> dict:
        d = d.dropna()
        return {"n": len(d), "mean": float(d.mean()) if len(d) else float("nan"), "t": ST.t_value(d)}

    raw = w.r_raw
    held = np.vstack([np.zeros((1, raw.shape[1]), dtype=bool), H.cohort_weights(a["sel"], HOLD)[:-1] > 0]) & np.asarray(w.index >= START)[:, None]
    with np.errstate(invalid="ignore"):
        over = held & (np.abs(raw) > ST.CLIP)
        down = over & (raw < 0)
    out = {"unclipped": stat(reference_d(w, a, base, r=raw)),
           "big": {"held": int(held.sum()), "over": int(over.sum()), "down": int(down.sum()),
                   "near_end": int((over & last_days(w.close, NEAR_END)).sum())},
           "last_days": stat(reference_d(w, a, base, r=np.where(last_days(w.close, LAST_DAYS), 0.0, w.r))), "other_dividends": None}
    if not w.dividends and not np.asarray(w.ret["yield"]).any():
        return out                                                               # 配当金のデータが無い: 配当込みの版は作れない
    out["other_dividends"] = stat(reference_d(w, a, base, rule=replace(w, dividends=not w.dividends)))
    return out
