"""一方向に強く動いているときほど、その先も荒れやすいか（AX-8。docs/trend_vol.md。2026-12-22 に事前登録）。

儲けの検証ではない（上がるか下がるかは当てない）。1 回だけ計算する。決まりは docs/trend_vol.md 2 章で、ここでは変えない。
くらべる相手（予想 A）と、t 値・言葉の出し方は、原油と金の検証（cfdbot/optvol.py）と同じものを使う。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import optvol as V
from .optvol import AHEAD, BAD, GOOD, SHORT, UNSURE, NotReady
from .stats import expected_max_z

GROUPS: dict[str, tuple[str, ...]] = {                          # docs/universe.md の 59 から、論文の 17 を除いた 42（2.2）
    "商品": ("SILVER", "BRENT", "PLATINUM", "PALLADIUM", "GASOLINE", "CORN", "WHEAT", "COFFEE", "SUGAR"),
    "為替": ("USDCHF", "EURJPY", "GBPJPY", "AUDJPY"),
    "株の指数": ("NASDAQ100", "DOW", "RUSSELL", "STOXX50", "ASX200"),
    "国債": ("UST5Y", "UST30Y"),
    "個別株": ("TOYOTA", "SONY", "NTT", "MUFG", "SOFTBANK", "HITACHI", "HONDA", "CANON", "TAKEDA", "NOMURA",
               "GE", "MSFT", "XOM", "WMT", "CITI", "PFE", "INTC", "IBM", "JNJ", "AIG"),
    "暗号資産": ("BTC", "ETH"),
}
KEYS = tuple(k for g in GROUPS.values() for k in g)
RESULT: dict = {"date": "2026-12-23", "word": "足しになる", "trials": 106}                                               # 1 回計算して docs/trend_vol.md 10 章に書いたら、日付・判定・試した数を書く
DIR = Path("trendvol")                                          # data の下。日足（<市場>.csv）と印
MARKER = Path("data") / DIR / "AX8_DONE.json"                   # 計算した印（消さない）
TRIALS = 116                                                    # 参考の列の線に使う数: 今までの 105 ＋ 順番待ちの 10 ＋ この 1
SPANS = (8, 16, 32, 64)                                         # 流れの日数 T
CAP, JUMP, SETTLE = 2.5, 20.0, 250                              # 流れの上と下の限り・1 日の動きの限り（ばらつきの何倍か）・平均とばらつきに要る日の数
MIN_DAYS, UNUSED, ODD = 1000, 5.0, 10.0                         # 使わない市場の線: 使える日・取引の記録が無い日（%）・高値と安値の幅がとても狭い日（%）
FEWEST = 20                                                     # 値のある市場がこれに満たない月は使わない
LEFT, FEW, OLD, STALE = 30, 150, 10, 3                          # 点検の線: 残った市場・予想できる月・終わりの古さ（日）・古い市場の数
SHIFTS, EDGE = V.SHIFTS, V.EDGE
SIGNED, STRENGTH = 8, 9                                         # 材料の並び: 0〜7 ＝ 原油と金の検証の 8 つ、8 ＝ 流れの向き、9 ＝ 流れの強さ


# --------------------------------------------------------------------------- 流れ（2.3）
def _tame(change: np.ndarray, settle: int) -> np.ndarray:
    """1 日の動きを、前の日までのばらつきの JUMP 倍で切る（前の日までが settle 日に届いてから）。"""
    c = np.array(change, dtype=float)
    n, total, square = 0, 0.0, 0.0
    for t, x in enumerate(c):
        if n >= settle:
            edge = JUMP * np.sqrt(max(square / n - (total / n) ** 2, 0.0))
            c[t] = x = min(max(x, -edge), edge)
        n, total, square = n + 1, total + x, square + x * x
    return c


def _weight(span: int) -> np.ndarray:
    """重み n × e^(−2n ÷ T)（n ＝ 何日前か。5T 日より前は使わない）。2 乗して足すと 1。"""
    n = np.arange(5 * span)
    w = n * np.exp(-2.0 * n / span)
    return w / np.sqrt((w * w).sum())


def waves(change: np.ndarray, spans=SPANS, settle: int = SETTLE, own: bool = False) -> np.ndarray:
    """日 × 日数ごとの「流れ」。own なら、記録の始めからのばらつきではなく、その日数の間の荒れ具合で割る（参考の形）。そろわない日は NaN。"""
    c = _tame(change, settle)
    n = np.arange(1, len(c) + 1)
    mean = np.cumsum(c) / n
    sd = np.sqrt(np.maximum(np.cumsum(c * c) / n - mean * mean, 1e-16))
    out = np.full((len(c), len(spans)), np.nan)
    for j, span in enumerate(spans):
        w = _weight(span)
        total = np.convolve(c, w)[: len(c)]
        got = total / np.exp(_roughness(c, w)) if own else (total - mean * w.sum()) / sd
        got[: max(settle, len(w)) - 1] = np.nan
        out[:, j] = np.clip(got, -CAP, CAP)
    return out


def _roughness(c: np.ndarray, w: np.ndarray) -> np.ndarray:
    """同じ重みで測った、その日数の間の荒れ具合（対数）。"""
    return 0.5 * np.log(np.maximum(np.convolve(c * c, w * w)[: len(c)], 1e-16))


@dataclass(frozen=True)
class Table:
    """1 つの市場の、日ごとの材料 x（予想 A の 9 つ）・流れの強さ v・当てるもの y。"""
    day: pd.DatetimeIndex
    x: np.ndarray
    v: np.ndarray
    y: np.ndarray


def table(d: pd.DataFrame, spans=SPANS, ahead: int = AHEAD, own: bool = False) -> Table:
    """日ごとの値幅と終値の動き（optvol.days）から、材料と当てるものを作る。"""
    w = waves(d["change"].to_numpy(), spans, own=own)
    return Table(d.index, np.column_stack([V.inputs(d)[:, 1:], w.mean(axis=1)]), (w ** 2).mean(axis=1), V.target(d, ahead))


# --------------------------------------------------------------------------- まとめて学び、次の年を当てる（2.4）
class Pool:
    """全部の市場を積み重ねた表。重みは共通で、定数だけ市場ごと。毎年 1 月 1 日に、前の年までで学び直す。"""

    def __init__(self, tables: dict[str, Table], ahead: int = AHEAD):
        self.names, self.ahead = list(tables), ahead
        t = list(tables.values())
        self.day = [q.day for q in t]
        self.start = np.cumsum([0, *(len(q.day) for q in t)])
        self.z = np.vstack([np.column_stack([q.x, q.v]) for q in t])
        self.y = np.concatenate([q.y for q in t])
        years = range(min(d[0].year for d in self.day), max(d[-1].year for d in self.day) + 1)
        begin = pd.DatetimeIndex([pd.Timestamp(y, 1, 1) for y in years])
        self.year = np.concatenate([d.year.to_numpy() for d in self.day]) - years[0]                    # 当てる年の番号
        upto = [np.maximum(np.searchsorted(d, begin) - ahead, 0) for d in self.day]                     # その年の前に「次の ahead 日」が終わっている行の数
        self.since = np.concatenate([np.searchsorted(u, np.arange(len(d)), side="right") for d, u in zip(self.day, upto)])   # 学ぶのに使い始める年の番号
        self.market = np.repeat(np.arange(len(t)), [len(d) for d in self.day])
        self.first_year, self.n_years = years[0], len(years)
        self.month = [d.to_period("M") for d in self.day]

    def with_strength(self, v: np.ndarray) -> "Pool":
        """流れの強さだけを差し替えた表（ほかはそのまま）。"""
        p = object.__new__(Pool)
        p.__dict__.update(self.__dict__)
        p.z = np.column_stack([self.z[:, :-1], v])
        return p

    def of(self, rows: np.ndarray, name: str) -> np.ndarray:
        """1 つの市場の行だけ。"""
        m = self.names.index(name)
        return rows[self.start[m]: self.start[m + 1]]

    def usable(self) -> np.ndarray:
        """材料・流れの強さ・当てるものが、全部そろっている行。"""
        return np.isfinite(self.z).all(axis=1) & np.isfinite(self.y)

    def entered(self, ok: np.ndarray) -> np.ndarray:
        """市場 × 年: 学べる日が WARMUP に届いているか。"""
        n = np.zeros((len(self.names), self.n_years + 1))
        np.add.at(n, (self.market[ok], self.since[ok]), 1)
        return n.cumsum(axis=1)[:, :-1] >= V.WARMUP

    def errors(self, columns) -> np.ndarray:
        """行ごとの、外れの 2 乗（当てない行は NaN）。columns は使う材料の番号。どの columns でも、同じ行で学び、同じ行を当てる。"""
        w, base, ok = self._weights(columns)
        z = self.z[:, list(columns)]
        out = np.full(len(self.y), np.nan)
        out[ok] = (self.y[ok] - base[self.market[ok], self.year[ok]] - (z[ok] * w[self.year[ok]]).sum(axis=1)) ** 2
        return out

    def weights(self, columns) -> dict[int, np.ndarray]:
        """年ごとの、共通の重み。"""
        w, _, _ = self._weights(columns)
        return {self.first_year + k: w[k] for k in range(self.n_years) if np.isfinite(w[k]).all()}

    def _weights(self, columns) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        columns = list(columns)
        ok, k = self.usable(), len(columns)
        zy = np.column_stack([self.z[:, columns], self.y])
        n = np.zeros((len(self.names), self.n_years + 1))
        total = np.zeros((len(self.names), self.n_years + 1, k + 1))
        square = np.zeros((len(self.names), self.n_years + 1, k + 1, k + 1))
        rows = np.flatnonzero(ok)                                                                       # 市場・使い始める年ごとの、続いたかたまりに分ける
        cut = np.flatnonzero(np.diff(self.market[rows]) | np.diff(self.since[rows])) + 1
        for part in np.split(rows, cut) if len(rows) else []:
            m, s, q = self.market[part[0]], self.since[part[0]], zy[part]
            n[m, s] += len(part)
            total[m, s] += q.sum(axis=0)
            square[m, s] += q.T @ q
        n, total, square = n.cumsum(axis=1)[:, :-1], total.cumsum(axis=1)[:, :-1], square.cumsum(axis=1)[:, :-1]
        there = n >= V.WARMUP
        with np.errstate(divide="ignore", invalid="ignore"):
            mean = total / n[..., None]
        w = np.full((self.n_years, k), np.nan)
        for j in np.flatnonzero(there.any(axis=0)):
            on = there[:, j]
            g = (square[on, j] - n[on, j, None, None] * mean[on, j, :, None] * mean[on, j, None, :]).sum(axis=0)      # 市場ごとの平均を引いてから、まとめる
            w[j] = np.linalg.solve(g[:k, :k], g[:k, k])
        base = np.where(there, mean[..., k] - (mean[..., :k] * w[None]).sum(axis=-1), np.nan)
        return w, base, ok & there[self.market, self.year]

    def months(self, rows: np.ndarray) -> pd.DataFrame:
        """月 × 市場の平均。市場ごとに、月の全部の日の「次の ahead 日」が終わっている月まで。"""
        out = {}
        for m, name in enumerate(self.names):
            x = pd.Series(rows[self.start[m]: self.start[m + 1]], index=self.month[m]).dropna().groupby(level=0).mean()
            out[name] = x[x.index < self.day[m][-self.ahead].to_period("M")]
        return pd.DataFrame(out).sort_index()


def join(by: pd.DataFrame, fewest: int = FEWEST) -> pd.Series:
    """市場の平均で、月ごとの 1 本の並びにする。値のある市場が fewest に満たない月は使わない。"""
    return by.mean(axis=1)[by.notna().sum(axis=1) >= fewest]


# --------------------------------------------------------------------------- 判定（2.5）
def moves(n: int, count: int = SHIFTS) -> np.ndarray:
    """1 つの市場の、ずらす日数（EDGE 日から n − EDGE 日までを、等しい間で）。"""
    return np.linspace(EDGE, n - EDGE, count).round().astype(int)


def shifted(tables: dict[str, Table], i: int, count: int = SHIFTS) -> dict[str, Table]:
    """i 回めの、流れの強さだけを、市場ごとに時間の向きにずらした表。"""
    out = {}
    for k, t in tables.items():
        rows, v = np.flatnonzero(np.isfinite(t.v)), t.v.copy()
        v[rows] = np.roll(t.v[rows], moves(len(rows), count)[i])
        out[k] = replace(t, v=v)
    return out


def judge(tables: dict[str, Table], fewest: int = FEWEST, count: int | None = None) -> dict:
    """1 つの答え。月が足りなければ、数字を出さずに SHORT。"""
    count = SHIFTS if count is None else count
    p = Pool(tables)
    n = len(judged_months(p, fewest))
    if n < V.MIN_MONTHS:
        return {"word": SHORT, "months": n}
    a = p.errors(range(STRENGTH))
    d = join(p.months(a - p.errors(range(STRENGTH + 1))), fewest)
    luck = []
    for i in range(count):
        q = p.with_strength(np.concatenate([t.v for t in shifted(tables, i, count).values()]))
        luck.append(float(join(p.months(a - q.errors(range(STRENGTH + 1))), fewest).mean()))
    half = len(d) // 2                                                                                  # 奇数なら、後半が 1 つ多い
    first, later = d.iloc[:half], d.iloc[half:]
    out = {"d": d, "months": len(d), "n1": len(first), "n2": len(later), "start": d.index[0], "end": d.index[-1], "split": later.index[0],
           "mean": float(d.mean()), "first": float(first.mean()), "later": float(later.mean()), "t": V.t_value(d), "t_later": V.t_value(later),
           "shifted": luck, "share": float(np.mean(np.array(luck) < d.mean()) * 100)}
    out["word"] = V.word(out["first"], out["later"], out["t_later"], out["t"], out["share"])
    return out


def judged_months(p: Pool, fewest: int = FEWEST) -> pd.PeriodIndex:
    """予想できる月（当てはめはしない）。"""
    ok = p.usable()
    ok &= p.entered(ok)[p.market, p.year]
    return join(p.months(np.where(ok, 1.0, np.nan)), fewest).index


# --------------------------------------------------------------------------- データ（2.2）と、計算の前の点検（5 章）
def path(data, key: str) -> Path:
    return Path(data) / DIR / f"{key}.csv"


def _look(data, key: str) -> tuple[dict, pd.DataFrame | None]:
    """1 つの市場の、期間と数・使わない理由（out）と、日ごとの表。"""
    p = path(data, key)
    if not p.exists():
        return {"out": "ファイルが無い"}, None
    try:
        b = V.read_bars(p)
    except Exception as e:  # noqa: BLE001  1 つの壊れたファイルで、ほかの市場まで止めない
        return {"out": f"ファイルが読めない（{type(e).__name__}）"}, None
    if len(b) < 2:
        return {"out": "使える日が 1,000 日に満たない", "days": 0}, None
    d = V.days(b)
    hl = np.log(b["high"] / b["low"]).reindex(d.index)
    n = len(d.attrs["dropped"])
    r = {"start": b.index[0], "end": b.index[-1], "days": len(d), "unused": n / (len(d) + n) * 100,
         "odd": float((hl < d["range"].rolling(22).mean() / 5).mean() * 100) if len(d) else 0.0}
    r["out"] = ("使える日が 1,000 日に満たない" if r["days"] < MIN_DAYS else "取引の記録が無い日が 5% を超える" if r["unused"] > UNUSED
                else "高値と安値の幅がとても狭い日が 10% を超える" if r["odd"] > ODD else "")
    return r, d


def load(data) -> dict[str, pd.DataFrame]:
    """使う市場の、日ごとの値幅と終値の動き。"""
    out = {}
    for k in KEYS:
        r, d = _look(data, k)
        if not r["out"]:
            out[k] = d
    return out


def check(data, today: pd.Timestamp | None = None) -> dict:
    """計算の前の点検（外れの比べは出さない）。warnings が 1 つでもあれば、計算しない。codes は ⚠ の番号（同じ並び）。"""
    today = pd.Timestamp.today().normalize() if today is None else today
    rows, days = {}, {}
    for k in KEYS:
        rows[k], d = _look(data, k)
        if not rows[k]["out"]:
            days[k] = d
    left = {g: sum(k in days for k in keys) for g, keys in GROUPS.items()}
    months = judged_months(Pool({k: table(d) for k, d in days.items()})) if days else pd.PeriodIndex([], freq="M")
    warnings, codes = [], []

    def warn(n: int, text: str) -> None:
        warnings.append(f"⚠ {n}. {text}")
        codes.append(str(n))

    if len(days) < LEFT:
        warn(1, f"残った市場が {len(days)} で、{LEFT} に届かない")
    gone = [g for g, n in left.items() if n == 0 and g != "暗号資産"]
    if gone:
        warn(2, f"1 つも残らない組がある: {'・'.join(gone)}")
    if len(months) < FEW:
        warn(3, f"予想できる月が {len(months)} か月で、{FEW} に届かない")
    old = [k for k in days if (today - rows[k]["end"]).days > OLD]
    if len(old) >= STALE:
        warn(4, f"日足の終わりが {OLD} 日を超えて古い市場が {len(old)}（{'・'.join(old[:5])}{' など' if len(old) > 5 else ''}）")
    return {"rows": rows, "left": left, "months": len(months), "from": months[0] if len(months) else None, "to": months[-1] if len(months) else None,
            "warnings": warnings, "codes": codes}


def check_lines(c: dict) -> list[str]:
    """点検の結果（期間と数だけ）。"""
    from .universe import BY_KEY

    L = [f"残った市場: {sum(c['left'].values())}（{'・'.join(f'{g} {n}' for g, n in c['left'].items())}）",
         f"予想できる月: {c['months']} か月" + (f"（{c['from']}〜{c['to']}）" if c["months"] else ""), "",
         "| 市場 | 期間 | 使える日 | 取引の記録が無い日 | 高値と安値の幅がとても狭い日 | 外した理由 |", "|---|---|---|---|---|---|"]
    for k, r in c["rows"].items():
        span = f"{r['start']:%Y-%m-%d}〜{r['end']:%Y-%m-%d} | {r['days']:,} | {r['unused']:.1f}% | {r['odd']:.1f}%" if "start" in r else "– | – | – | –"
        L.append(f"| {BY_KEY[k].label} | {span} | {r['out'] or '–'} |")
    return [*L, "", *(c["warnings"] or ["⚠ は無い"])]


# --------------------------------------------------------------------------- 参考の表（4 章。判定しない）
MAIN = "判定した形（次の 5 日。全部の市場）"


def cuts(p: Pool, a: np.ndarray, b: np.ndarray, fewest: int = FEWEST, names=None, without: tuple[int, ...] = ()) -> dict | None:
    """足すと、外れが何 % 小さくなったか（月ごとの平均どうしで。プラスなら小さくなった）と、t 値・ふつうの外れ。月が足りなければ None。

    names を渡した「組ごと」の行だけは、組の市場の半分以上に値のある月を使う（4 章）。全部の市場の行は、判定と同じ月（値のある市場が fewest 以上）。
    """
    if names is None:
        names = p.names
    else:
        names = [k for k in p.names if k in names]
        fewest = min(fewest, max(1, -(-len(names) // 2)))
    if not names:
        return None
    ma, mb = (join(p.months(e)[names], fewest) for e in (a, b))
    keep = ~ma.index.year.isin(without)
    ma, mb = ma[keep], mb[keep]
    if len(ma) < V.MIN_MONTHS:
        return None
    half = len(ma) // 2

    def cut(k) -> float:
        return float((1 - mb[k].mean() / ma[k].mean()) * 100)

    on = np.isin(p.market, [p.names.index(k) for k in names]) & np.isfinite(a)
    on &= np.concatenate([np.isin(m.asi8, ma.index.asi8) & (m < d[-p.ahead].to_period("M")) for m, d in zip(p.month, p.day)])
    usual = [float(np.exp(np.sqrt(np.median(e[on]))) - 1) * 100 for e in (a, b)]
    return {"months": len(ma), "all": cut(slice(None)), "first": cut(slice(0, half)), "later": cut(slice(half, None)), "t": V.t_value(ma - mb),
            "usual": usual, "years": {int(y): cut(ma.index.year == y) for y in sorted(set(ma.index.year))}}


def references(days: dict[str, pd.DataFrame], tables: dict[str, Table], fewest: int = FEWEST) -> tuple[dict, dict[int, float]]:
    """判定した形と、参考の形。2 つ目の戻り値は、年ごとの、流れの強さの重み。"""
    p, both = Pool(tables), range(STRENGTH + 1)
    a, b = p.errors(range(STRENGTH)), p.errors(both)
    out = {MAIN: cuts(p, a, b, fewest), **{f"組: {g}": cuts(p, a, b, fewest, keys) for g, keys in GROUPS.items()}}
    month = {k: table(d, SPANS[-2:], 22) for k, d in days.items()}
    q = Pool(month, 22)
    out["1 か月先（22 営業日）を当てる形"] = cuts(q, q.errors(range(STRENGTH)), q.errors(both), fewest)
    out["論文と同じ足し方（向きと強さを、2 つとも足す）"] = cuts(p, p.errors(range(SIGNED)), b, fewest)
    rough = {}
    for k, t in tables.items():
        c = _tame(days[k]["change"].to_numpy(), SETTLE)
        rough[k] = replace(t, x=np.column_stack([t.x, np.mean([_roughness(c, _weight(s)) for s in SPANS], axis=0)]))
    q = Pool(rough)
    out["くらべる相手に、同じ重みで測った荒れ具合も入れた形"] = cuts(q, q.errors(range(STRENGTH + 1)), q.errors(range(STRENGTH + 2)), fewest)
    q = Pool({k: table(d, own=True) for k, d in days.items()})
    out["流れを、その日数の間の荒れ具合で割った形"] = cuts(q, q.errors(range(STRENGTH)), q.errors(both), fewest)
    out["2008 年と 2020 年を除いた形"] = cuts(p, a, b, fewest, without=(2008, 2020))
    return out, {y: float(w[STRENGTH]) for y, w in p.weights(both).items()}


def run(data, count: int | None = None, draws: int | None = None) -> dict:
    """判定と参考の表。1 回だけ（止めるのは scripts/trendvol_study.py）。"""
    days = load(data)
    if not days:
        raise NotReady("使える市場が 1 つも無い（./cfd trendvol --fetch で取る）")
    tables = {k: table(d) for k, d in days.items()}
    j = judge(tables, count=count)
    out: dict = {"judged": j, "refs": {}, "weights": {}, "flips": None}
    if j["word"] != SHORT:
        out["refs"], out["weights"] = references(days, tables)
        out["flips"] = V.flips({"AX-8": j["d"]}, draws)
    return out


# --------------------------------------------------------------------------- 読み方（7 章。先に決めたもの）と、報告
def reading(word: str) -> tuple[str, str]:
    """判定の言葉 → 読み方・次にすること。"""
    if word == GOOD:
        return ("「一方向に強く動いた後は、その先も荒れやすい」が、論文の外の市場でも確かめられた。上がるか下がるかは分からない",
                "EA は変えない・お金は入れない。量を変える検証は、指令役の勧めは「しない」（2 回とも、儲けの足しにならなかったため）")
    over = "ここで終わりにする（待っても、形を変えても、もう一度は計算しない。利用者がすることは無い）。EA は変えない・お金は入れない"
    if word == UNSURE:
        return "後半だけでは、はっきりしない", over
    if word == BAD:
        return ("流れの強さを足しても、はっきり良くなったとは言えなかった。力がまったく無いとは言い切れない（論文の 8 分の 1 ほどの小さな力は、この検証では見のがしやすい）", over)
    return "月の数が足りず、何も言えない", over


def _row(name: str, c: dict | None) -> str:
    if c is None:
        return f"| {name} | – | 数が足りない | – | – | – |"
    s = V._s
    return f"| {name} | {c['months']} | {s(c['all'], 2)}% | {s(c['first'], 2)}% | {s(c['later'], 2)}% | {s(c['t'], 2)} |"


def report_lines(res: dict, c: dict, made: str) -> list[str]:
    j, line = res["judged"], expected_max_z(TRIALS)
    s = V._s
    L = ["# 一方向に強く動いているときほど、その先も荒れやすいか（AX-8）", "",
         f"計算した日時: {made}。決まりは docs/trend_vol.md（計算の前に書いたもの）。**儲けの検証ではない**（上がるか下がるかは当てない）。1 回だけの計算で、やり直さない。", "",
         "「流れの強さ」は、上げ下げに関係なく、値段がどれだけ一方向に動いてきたかを、1 つの数字にしたもの。", "",
         "## 1. 判定（1 回目として）", ""]
    if j["word"] == SHORT:
        L += [f"**{SHORT}**（予想できた月 {j['months']} か月）", ""]
    else:
        m = res["refs"][MAIN]
        L += [f"| 市場の数 | 外れが何 % 小さくなったか（2 乗でくらべて） | t 値（全期間） | t 値（後半） | 日付をずらした偶然より良い割合 | **判定** "
              f"| 参考: 今までの数え方で読んだ場合（全期間の t 値の線を、通し番号 {TRIALS} 個の {line:.2f} に） |", "|---|---|---|---|---|---|---|",
              f"| {sum(c['left'].values())} | {s(m['all'], 2)}% | {s(j['t'], 2)} | {s(j['t_later'], 2)} | {j['share']:.1f}% | **{j['word']}** | {j['word'] if j['t'] >= line else BAD} |", "",
              f"- ふつうの言い方だと: 来週の荒れ具合の見込みが、ふつう何 % 外れるか（まん中の日）は、{m['usual'][0]:.1f}% → {m['usual'][1]:.1f}%（流れの強さを足す前 → 足した後）",
              "- 上の表の % は、外れを 2 乗して平均した数字（大きく外れた日ほど、重く数える）。判定は、上の表でする（+ は外れが小さくなった、− は大きくなった印）。ふつうの言い方の数字がほとんど同じなら、「足しになる」と出ても、差はわずか",
              f"- 月の数: {j['months']}（{j['start']}〜{j['end']}。後半は {j['split']} から）",
              f"- 線: 前半・後半とも、外れが小さくなった（2 章の「判定した形」の行）／t 値が全期間・後半とも {V.T_MIN:g} 以上／日付をずらした偶然より良い割合が {V.SHARE_MIN:g}% 以上",
              "- 日付をずらした偶然より良い割合は、流れの強さとは無関係な数字を足した場合とのくらべ。高く出やすい数字なので、100% でも、それだけで確かな証拠とは読まない"]
        f = res["flips"]
        L += [f"- **偶然でもいくつ通るか**: 月ごとに符号をでたらめに入れ替えた {len(f):,} 回のうち、同じ線を通ったのは {f.mean() * 100:.1f}%"]
    L += [f"- `docs/review.md` の試した数は{' 1 つ増える' if j['word'] != SHORT else '増えない'}"]
    read, after = reading(j["word"])
    L += ["", "**読み方（計算の前に決めたもの）**", "", f"- {read}", f"- 次: {after}", "",
          "## 2. 参考（判定しない。ここから良いものを選ばない・作り直さない）", ""]
    if res["refs"]:
        L += ["| 形 | 月の数 | 外れが何 % 小さくなったか（全期間） | 前半 | 後半 | t 値 |", "|---|---|---|---|---|---|", *(_row(k, x) for k, x in res["refs"].items()), "",
              "- 「論文と同じ足し方」の行は、「下げのときのほうが荒れやすい」という、昔から知られた癖の分も入るので、大きく出やすい。大きくても、流れの強さの証拠ではない", "",
              "**年ごと**（判定した形）", "", "| 年 | 外れが何 % 小さくなったか | 流れの強さの重み（プラスなら「強いほど、その先が荒れる」） |", "|---|---|---|"]
        L += [f"| {y} | {s(x, 2)}% | {s(res['weights'][y], 3) if y in res['weights'] else '–'} |" for y, x in res["refs"][MAIN]["years"].items()]
    return [*L, "", "## 3. 計算の前の点検（書き写し）", "", *check_lines(c), ""]


# --------------------------------------------------------------------------- 1 回だけの印
def done(marker: Path) -> dict | None:
    """もう計算してあれば、その記録（無ければ None）。プログラムに書いた RESULT が先。読めない印も「計算した」とみなす。"""
    if RESULT:
        return dict(RESULT)
    if not Path(marker).exists():
        return None
    try:
        rec = json.loads(Path(marker).read_text(encoding="utf-8"))
        return rec if rec["word"] else {"date": "?", "word": "?"}
    except Exception:  # noqa: BLE001
        return {"date": "?", "word": "?"}


def mark(marker: Path, res: dict, lines: list[str], made: str) -> None:
    """判定を出したら、まず印を書く（報告の中身も入れておく。保存の途中で止まっても、結果が残るように）。

    書ききってから、印の名前に替える（空き容量が足りずに途中で止まったとき、欠けた印だけが残って、結果が無いまま二度と計算できなくなるのを防ぐ）。
    """
    marker = Path(marker)
    marker.parent.mkdir(parents=True, exist_ok=True)
    part = marker.with_suffix(".tmp")
    try:
        with open(part, "w", encoding="utf-8") as f:
            f.write(json.dumps({"date": made, "word": res["judged"]["word"], "report": lines}, ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())
        part.replace(marker)
    finally:
        part.unlink(missing_ok=True)
