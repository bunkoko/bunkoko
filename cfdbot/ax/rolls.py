"""先物のつなぎ目の段差（AX-6）と、フィリップと Yahoo の突き合わせ（総点検 A2）。決まりは docs/arxiv_calc.md 3.3。

見るだけ。原油の、契約ごとの清算値（data/carry/wti_curve.csv）・Yahoo の先物・フィリップの日足を読む（値段は取りに行かない）。
EA の決まりは、今までの検証と同じ道具（cfdbot/backtest.py・study.py）で動かす。
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from cfdbot import ax as A
from cfdbot.backtest import BacktestConfig, Sleeve, run_backtest
from cfdbot.carry import curve_path, load_curve, switch_days
from cfdbot.context import FUTURES_FOR, SPECS, ContextStore, yahoo_frame
from cfdbot.costnow import RECENT_DAYS, recent_levels
from cfdbot.events import trading_day_keys
from cfdbot.strategies import make_strategy
from cfdbot.study import Period, Setup, build_setup, load_picks, run_frames
from cfdbot.train.config import load_train_config, local_config_path
from cfdbot.train.dataset import _parse_name
from cfdbot.train.pipeline import _account_config
from cfdbot.universe import BY_KEY, GROUPS, market_instrument, sharpe, with_costs

ROOT = Path(__file__).resolve().parents[2]
FINAL = ROOT / "config" / "baselines" / "turtle55_d1_ext.json"
CONFIG = ROOT / "config" / "train.toml"
EQUITY = 10_000_000.0                          # scripts/costnow_study.py・universe_study.py と同じ
DAY = pd.Timedelta("1D")
ERAS = ((1983, 2000), (2001, 2010), (2011, 2020), (2021, 9999))
SPANS = (1, 5, 20, 55)
STARTS = ("2001-01", "2021-06")
SPLIT = "2021-06-01"
GAP_LINE, SIDE_LINE = 0.2, 0.3                 # 読み方の線（計算の前に決めた）
FAR = 0.02
SAME = 0.005                                   # Yahoo と EIA が、同じ契約の値段だったと見なす、終わりの値段のちがい（点検だけ）
# 中身がまったく同じ値段を、足の終わる時刻だけ変えて切ったとき（作った 80 回）の、4 商品まとめた強さのちがい: 平均・10 回に 9 回が収まる所・SIDE_LINE 以上の回数。
# 作り方と見張りは tests/test_ax_rolls.py の two_clocks（種 0〜79。2026-12-23）
CLOCKS = {"worlds": 80, "usual": 0.28, "most": 0.51, "over": 32}
# 替わった日の決め方（値段から見つける・取引所の決まりの日）がちがうだけで、表 2 の差が動く大きさ（散らばり。作った 200 回。どちら側にも、かたよりは無い。2026-12-23）
WAYS = {"worlds": 200, "long": 0.1, "short": 0.2}
NAMES = {"GOLD": "金", "SILVER": "銀", "WTI": "WTI", "BRENT": "ブレント"}


# --------------------------------------------------------------------------- 日づけと強さ
def bar_days(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """日足の始まりの時刻 → 取引日。

    足の終わりの 2 時間前の時刻で決める。Yahoo（18 時に終わる）でもフィリップ（日本時間の 0 時に終わる）でも、暦の日と同じになる。
    フィリップの土曜の朝の短い足は、金曜の続きにする。
    """
    return trading_day_keys(index + DAY - pd.Timedelta(hours=2))


def by_day(index: pd.DatetimeIndex, values) -> pd.Series:
    """取引日ごとの、最後の値。"""
    return pd.Series(np.asarray(values), index=bar_days(index)).groupby(level=0).last()


def strength(equity: pd.Series) -> float | None:
    """資産の 1 日の変化の、平均 ÷ ばらつき × √252。equity の時刻は、足の終わり。数えられなければ None。"""
    if equity.empty:
        return None
    s = sharpe(by_day(equity.index - DAY, equity).pct_change())
    return s if np.isfinite(s) else None


def luck(a: pd.Series, b: pd.Series) -> float | None:
    """2 つの資産の強さの差が、運だけで（20 回に 1 回は）これより大きくなる、という幅 ＝ 1.96 × √(2 × (1 − 似ぐあい) ÷ 年数)。

    似ぐあいは、5 日ごとの変化で測る（足の終わりの時刻のちがいを、ならすため）。
    """
    if a.empty or b.empty:
        return None
    c = pd.DataFrame({"a": by_day(a.index - DAY, a), "b": by_day(b.index - DAY, b)}).dropna()
    rho = c.iloc[::5].pct_change()[["a", "b"]].corr().iloc[0, 1]
    return float(1.96 * np.sqrt(2 * (1 - rho) / (len(c) / A.DAYS))) if np.isfinite(rho) else None


def account() -> BacktestConfig:
    """今の口座の決まり（下げで止める決まりは使わない）。先物の期間（build_setup の bt_a）と同じ形。"""
    cfg = load_train_config(CONFIG)
    bt = replace(_account_config(cfg, float(cfg.data.fx), []), initial_equity=EQUITY)
    return replace(bt, risk=replace(bt.risk, max_drawdown_halt=1.0), filters=replace(bt.filters, max_spread_mult=float("inf"), extra_events=()))


# --------------------------------------------------------------------------- 表 1・2（原油のつなぎ目）
def book_days(index: pd.DatetimeIndex) -> pd.Series:
    """取引所の決まりで、契約が替わるはずの日（最後の取引日の、次の日）。値段から見つけた日の点検に使う。"""
    # carry.rule_expiry と同じ日（25 日か、その前の営業日の、3 営業日前）を、まとめて速く出す
    off = USFederalHolidayCalendar().holidays(index[0] - 40 * DAY, index[-1] + 40 * DAY).to_numpy().astype("datetime64[D]")
    d25 = pd.period_range(index[0], index[-1], freq="M").to_timestamp().to_numpy().astype("datetime64[D]") + np.timedelta64(24, "D")
    end = np.busday_offset(np.busday_offset(d25, 0, roll="backward", holidays=off), -3, holidays=off)
    at = index.searchsorted(end.astype("datetime64[ns]"), side="right")
    out = pd.Series(False, index=index)
    out.iloc[at[(at > 0) & (at < len(index))]] = True
    return out


def join(curve: pd.DataFrame, book: bool = False) -> pd.DataFrame:
    """2 つのつなぎ値段（spliced・same）・契約が替わった日（switch）・そのときの段差（gap。替わる前の日の値段で測る）。

    替わった日は carry.switch_days（値段から見つける）。book なら、取引所の決まりの日（点検だけに使う）。
    """
    c = curve[(curve["c1"] > 0) & (curve["c2"] > 0)]
    sw = book_days(c.index) if book else switch_days(c)
    on = sw.to_numpy(bool).copy()
    on[0] = False                                              # 前の日が無い
    c1, c2 = c["c1"].to_numpy(float), c["c2"].to_numpy(float)
    before = np.where(on[1:], c2[:-1], c1[:-1])                # 前の日の、今日と同じ契約の値段
    gap = np.r_[np.nan, np.where(on[1:], np.log(c2[:-1] / c1[:-1]), np.nan)]
    out = pd.DataFrame({"spliced": c1, "same": c1[0] * np.cumprod(np.r_[1.0, c1[1:] / before]), "switch": on, "gap": gap}, index=c.index)
    return out


def straddle(switch: np.ndarray, h: int) -> np.ndarray:
    """その日に終わる h 日の動きが、乗り換えをまたぐか（1・0。h 日たっていない所は nan）。"""
    n = np.r_[0, np.cumsum(switch)]
    out = np.full(len(switch), np.nan)
    out[h:] = n[h + 1:] > n[1: len(switch) - h + 1]
    return out


def gaps(j: pd.DataFrame) -> list[dict]:
    """表 1。区切りの年ごと。h 日の動きは、終わりの日で区切る。"""
    year, move = j.index.year, np.log(j["same"]).diff().abs()
    cross = {str(h): straddle(j["switch"].to_numpy(), h) for h in SPANS}
    rows = []
    for a, b in ERAS:
        m = (year >= a) & (year <= b)
        if not m.any():
            continue
        g = j["gap"][m].dropna()
        size = float(g.abs().mean())
        rows.append({"years": f"{year[m].min()}〜{year[m].max()} 年", "count": len(g), "mean": float(g.mean()), "size": size,
                     "per_year": float(g.sum() / (m.sum() / A.DAYS)), "times": size / float(move[m].mean()),
                     "share": {h: float(np.nanmean(x[m])) for h, x in cross.items()}})
    return rows


def shaped(close: pd.Series, bars: pd.DataFrame) -> pd.DataFrame:
    """終わりの値段を close（取引日ごと）に替えた日足。始値・高値・安値は、bars の、終わりの値段に対する割合のまま。両方にある日だけ。

    終わりの値段だけの足（始値 ＝ 前の日の終わり）は使わない。止める線を越えた日も、いつも線の値段ちょうどで出られたことになり、
    日中に線に届いて戻った日も見えないので、流れの無い作った値段でも、強さが +0.5 ほど出る（docs/arxiv_calc.md 3.8）。
    """
    day = bar_days(bars.index)
    b = bars.loc[day.isin(close.index) & ~day.duplicated(keep="last"), ["open", "high", "low", "close"]]
    return b.mul(close.reindex(bar_days(b.index)).to_numpy(float) / b["close"].to_numpy(float), axis=0)


def oil_line(bars: pd.DataFrame, start: pd.Timestamp) -> tuple[dict, pd.Series]:
    """EA の決まりの原油の行を、日足に当てる（docs/universe.md と同じ道具・コスト）。"""
    p = next(x for x in load_picks(FINAL) if x.symbol == "WTI")
    m = BY_KEY["WTI"]
    sleeve = Sleeve(m.key, make_strategy(p.strategy, **p.params), dict(p.exit), risk_weight=p.multiplier)
    res = run_backtest({m.key: with_costs(bars, m)}, {m.key: market_instrument(m)}, [sleeve], replace(account(), trade_start=start))
    return {"strength": strength(res.equity), "trades": len(res.trades)}, res.equity


def compute_gaps(data) -> dict:
    root = Path(data) / "carry"
    if not curve_path(root).exists():
        raise A.NotReady("原油の、契約ごとの値段が無い（`./cfd carry --fetch` で取れる。数分）")
    yahoo = yahoo_frame(ContextStore(Path(data) / "context"), FUTURES_FOR["WTI"])
    if yahoo is None:
        raise A.NotReady("Yahoo の原油の日足が無い（`./cfd context` で取れる）")
    curve = load_curve(root)
    j, b = join(curve), join(curve, book=True)
    price = {k: shaped(x, yahoo) for k, x in (("spliced", j["spliced"]), ("same", j["same"]), ("book", b["same"]))}
    days = bar_days(price["spliced"].index)
    far = np.log(by_day(yahoo.index, yahoo["close"]).reindex(days) / j["spliced"].reindex(days)).abs()
    rule = []
    for s in STARTS:
        runs = {k: oil_line(x, pd.Timestamp(f"{s}-01", tz="UTC")) for k, x in price.items()}
        rule.append({"start": s, "runs": {k: x for k, (x, _) in runs.items()}, "luck": luck(runs["spliced"][1], runs["same"][1])})
    return {"first": f"{j.index[0]:%Y-%m-%d}", "last": f"{j.index[-1]:%Y-%m-%d}", "dropped": len(curve) - len(j), "agree": float(b["switch"][j["switch"]].mean()),
            "size": {k: float(x["gap"].abs().mean()) for k, x in (("found", j), ("book", b))},
            "yahoo": {"first": f"{days[0]:%Y-%m-%d}", "days": len(days), "lost": int((j.index >= days[0]).sum()) - len(days), "close": float((far < SAME).mean())},
            "table": gaps(j), "rule": rule, "cost": GROUPS["core"].cost, "holding": GROUPS["core"].financing}


def signed(x: float, digits: int = 1) -> str:
    """符号つきの %。"""
    t = f"{100 * x:+.{digits}f}%"
    return (t[1:] if not float(t[:-1]) else t).replace("-", "−")


def num(x: float | None, digits: int = 2) -> str:
    return "数えられない" if x is None else f"{x:.{digits}f}".replace("-", "−")


def size(x: float, line: float) -> str:
    """大きさを小数 2 桁で。丸めると、線（line）のどちら側かが変わって見えるときだけ、4 桁か 6 桁で書く。"""
    said = [f"{x:.{d}f}" for d in (2, 4, 6)]
    return next((t for t in said if np.sign(float(t) - line) == np.sign(x - line)), said[-1])


def chance(x: float | None) -> str:
    return "" if x is None else f"。運だけでも、20 回に 1 回は {x:.1f} より大きくちがう"


def gap_word(same: float | None, spliced: float | None) -> str:
    if same is None or spliced is None:
        return "強さを数えられないので、読まない"
    d = round(same - spliced, 6)
    if d >= GAP_LINE:
        return f"段差の入った値段のほうが {size(d, GAP_LINE)} 低い。原油では、段差が Yahoo の成績を悪く見せている"
    if d <= -GAP_LINE:
        return f"段差の入ったほうが、良く見える（{size(-d, GAP_LINE)} 高い）。Yahoo の成績が悪い理由は、段差ではない"
    return f"差は {size(abs(d), GAP_LINE)} で、{GAP_LINE} より小さい。段差は、食い違いの主な理由ではない"


def gap_check(rule: list[dict]) -> str:
    """替わった日を、取引所の決まりの日にしたときの差。線（0.2）のどちら側かが gap_word とちがえば、そう書く（gap_word の読み方は変えない）。"""
    said, split, known = [], [], 0
    for r in rule:
        x = [r["runs"][k]["strength"] for k in ("spliced", "same", "book")]
        if None in x:
            said.append(f"{r['start']} から 数えられない")
            continue
        known += 1
        found, book = (round(v - x[0], 6) for v in x[1:])
        said.append(f"{r['start']} から {size(abs(book), GAP_LINE)} {'低い' if book >= 0 else '高い'}")
        if len({(d >= GAP_LINE) - (d <= -GAP_LINE) for d in (found, book)}) > 1:
            split.append(f"{r['start']} から")
    if split:
        end = f"{'・'.join(split)}の行は、上の読みと分かれる（線 {GAP_LINE} の、ちがう側になる）ので、「はっきりしない」と、弱めて受け取る"
    else:
        end = "上の読みとは、くらべられない" if not known else "どの行も、上の読みと同じ" if known == len(rule) else "数えられた行は、上の読みと同じ"
    return (f"- 点検（決まりの外。2026-12-23 に足した）: 替わった日を、値段から見つけた日ではなく、取引所の決まりの日にすると、段差の入った値段は、{'・'.join(said)}。{end}。"
            f"替わった日の決め方がちがうだけで、差は、ふつう {STARTS[0]} からで {WAYS['long']:.1f}、{STARTS[1]} からで {WAYS['short']:.1f} ほど動く（作ったデータ {WAYS['worlds']} 回）")


def gap_lines(got: dict) -> list[str]:
    head = ["期間", "回数", "段差の平均", "段差の大きさ", "1 年に足すと", "ふだんの 1 日の動きの", *(f"{h} 日の動きがまたぐ割合" for h in SPANS)]
    rows = [[r["years"], str(r["count"]), signed(r["mean"]), A.pct(r["size"], 1), signed(r["per_year"]), f"{r['times']:.1f} 倍",
             *(A.pct(r["share"][str(h)]) for h in SPANS)] for r in got["table"]]
    ways = ("spliced", "same", "book")
    text = [f"原油（WTI）だけ。EIA の、契約ごとの 1 日の終わりの値段（{got['first']}〜{got['last']}。0 以下の値段の {got['dropped']} 日は外した）。", "",
            "**表 1: 乗り換えの回数と、段差の大きさ**", "", *A.table(head, rows), "",
            "- 段差は、値段が動いたのではなく、別の月の契約に替わっただけの差。プラスは「次の契約のほうが高い」。ふだんの 1 日の動きは、同じ契約どうしの動きの大きさの平均",
            f"- 替わった日は、値段の並びから見つけた。取引所の決まりの日と同じだったのは {A.pct(got['agree'])}（段差が、1 日の値動きとくらべて小さい月は、数日ずれて見つかることが多い）。段差の大きさの平均は、見つけた日で {A.pct(got['size']['found'], 2)}・決まりの日で {A.pct(got['size']['book'], 2)}（段差の大きい日を選びやすいので、見つけた日のほうが、少し大きめに出る）", "",
            "**表 2: EA の決まり（原油の行）を、2 つのつなぎ値段に当てる**", "",
            *A.table(["始まり", "段差の入った値段", "同じ契約でつなぐ: 値段から見つけた日", "同じ契約でつなぐ: 取引所の決まりの日", "取引の数（左の順）"],
                     [[f"{r['start']} から", *(num(r["runs"][k]["strength"]) for k in ways), "・".join(str(r["runs"][k]["trades"]) for k in ways)] for r in got["rule"]]), ""]
    text += [f"- {r['start']} から: {gap_word(r['runs']['same']['strength'], r['runs']['spliced']['strength'])}{chance(r['luck'])}" for r in got["rule"]]
    text += [gap_check(got["rule"])]
    y = got["yahoo"]
    return text + ["- 使ったのは、Yahoo の値段そのものではなく、Yahoo と同じつなぎ方をした EIA の値段（2024-04 まで）。2021-06 からの行は 3 年足らずなので、運のふれが大きい",
                   f"- 始値・高値・安値は、Yahoo の原油の日足の形（終わりの値段に対する割合）を、2 つの値段の両方に、同じように付けた。Yahoo の日足の始まり（{y['first']}）から使い、Yahoo に足の無い {y['lost']} 日は、使っていない。"
                   f"Yahoo の終わりの値段と EIA のいちばん近い契約の値段が、同じ契約の値段だった（ちがいが {A.pct(SAME, 1)} より小さい）日は {A.pct(y['close'], 1)}",
                   f"- 往復のコスト {A.pct(got['cost'], 2)}・持ち越し年 {A.pct(got['holding'])}。見るのは、2 つの差だけ（原油 1 つだけの成績なので、強さそのものは、運のふれが大きい）",
                   "- 金・銀・ブレントの段差は、契約ごとの値段が無いので分からない。この表で、EA の設定は変えない"]


# --------------------------------------------------------------------------- 表 3（フィリップと Yahoo）
def held(trades: pd.DataFrame, ends: pd.DatetimeIndex) -> np.ndarray:
    """足の終わりごとの、持っている向き（1・−1・0）。その時刻に約定した分は、次の足から数える。"""
    out = np.zeros(len(ends), int)
    for t in trades.itertuples() if len(trades) else ():
        out[(ends > t.entry_time) & (ends <= t.exit_time)] = t.side
    return out


def _cut(f: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp) -> pd.DataFrame:
    d = bar_days(f.index)
    return f[(d >= first) & (d <= last)]


def alike(broker: pd.DataFrame, yahoo: pd.DataFrame, start: pd.Timestamp) -> dict:
    """値段の似ぐあい。両方にある日の終値だけで、1 日の動きを作る。"""
    c = pd.DataFrame({k: by_day(f.index, f["close"]) for k, f in (("b", broker), ("y", yahoo))}).dropna()
    r, five = (c.pct_change(n)[lambda x: x.index >= start].dropna() for n in (1, 5))
    d = r["y"] - r["b"]
    only = (d.abs() >= FAR) & (r["y"].abs() > r["b"].abs())    # 大きく動いたのは、Yahoo のほう
    stay = only & ((d + d.shift(-1).fillna(0.0)).abs() >= FAR) & ((d + d.shift(1).fillna(0.0)).abs() >= FAR)  # となりの日と足しても、ちがいが残る
    return {"alike": float(r["y"].corr(r["b"])), "alike5": float(five["y"].corr(five["b"])), "days": len(r), "only": int(only.sum()), "stay": int(stay.sum())}


@dataclass(frozen=True)
class Bench:
    """同じ期間・同じコスト・同じ決まりで、値段の作りだけを替えて当てるための台。"""
    picks: list
    instruments: dict
    bt: BacktestConfig
    rel: dict                                  # 商品ごとの、往復のコスト（値段に対する割合）
    first: dict                                # 商品ごとの、使い始めの日（2 つの値段の両方にある、最初の日）
    last: pd.Timestamp
    begin: pd.Timestamp                        # 数え始めの日

    def prices(self, frames: dict) -> dict:
        out = {}
        for p in self.picks:
            k = p.symbol
            f = _cut(frames[k], self.first[k], self.last)
            out[k] = f.assign(spread=self.rel[k] * f["close"] / self.instruments[k].point_size)
        return out

    def run(self, prices: dict, picks: list) -> dict:
        flat = {k: replace(v, spread=0.0, slippage=0.0) for k, v in self.instruments.items()}
        at = self.begin.tz_localize("UTC")
        period = Period("bench", "bench", prices, dict.fromkeys(prices, DAY), flat, self.bt, at, self.last.tz_localize("UTC") + 2 * DAY, lambda *_: None, run_frames)
        return run_frames(period, picks, {}, at)

    def runs(self, prices: dict) -> dict:
        """全部まとめて（all）と、商品 1 つずつ。"""
        return {k: self.run(prices, some) for k, some in [("all", self.picks), *((p.symbol, [p]) for p in self.picks)]}


def bench(broker: dict, yahoo: dict, rel: dict, picks, instruments: dict, bt: BacktestConfig, start: pd.Timestamp) -> Bench:
    """2 つの値段とも、商品ごとに「両方にある最初の日」から後だけを使う（ならしの長さをそろえる）。

    数え始めは start か、全部の商品が両方の値段で決められるようになる日（ならしの足の次）の、おそいほう。
    """
    span = {p.symbol: (max(bar_days(f[p.symbol].index)[0] for f in (broker, yahoo)), min(bar_days(f[p.symbol].index)[-1] for f in (broker, yahoo))) for p in picks}
    last, begin = min(b for _, b in span.values()), pd.Timestamp(start)
    for frames in (broker, yahoo):
        for p in picks:
            first = span[p.symbol][0]
            f = _cut(frames[p.symbol], first, last)
            warm = make_strategy(p.strategy, **p.params).warmup_bars()
            if len(f) <= warm + 1:
                raise A.NotReady(f"{NAMES[p.symbol]}の値段が短すぎる（両方にあるのは {first:%Y-%m-%d}〜{last:%Y-%m-%d}）")
            begin = max(begin, bar_days(f.index)[warm])
    return Bench(list(picks), instruments, bt, rel, {k: a for k, (a, _) in span.items()}, last, begin)


def score(res: dict) -> dict:
    return {"strength": strength(res["equity"]), "trades": len(res["trades"])}


def side_by_side(broker: dict, yahoo: dict, rel: dict, picks, instruments: dict, bt: BacktestConfig, start: pd.Timestamp) -> dict:
    """同じ期間・同じコスト・同じ決まりで、2 つの値段に当てる。"""
    on = bench(broker, yahoo, rel, picks, instruments, bt, start)
    begin, last = on.begin, on.last
    data = {"broker": on.prices(broker), "yahoo": on.prices(yahoo)}
    res = {side: on.runs(frames) for side, frames in data.items()}
    rows = []
    for k in on.first:
        side = pd.DataFrame({s: by_day(f[k].index, held(res[s][k]["trades"], f[k].index + DAY)) for s, f in data.items()}).dropna()
        side = side[side.index >= begin]
        some = (side != 0).any(axis=1)
        rows.append({"key": k, "cost": float(rel[k]), **{s: score(res[s][k]) for s in data}, "held": float((side["broker"] == side["yahoo"])[some].mean()) if some.any() else None,
                     **alike(data["broker"][k], data["yahoo"][k], begin)})
    year = {s: float(np.mean([len(f[bar_days(f.index) >= begin]) for f in fs.values()])) / ((last - begin).days / 365.25) for s, fs in data.items()}
    return {"first": f"{begin:%Y-%m-%d}", "last": f"{last:%Y-%m-%d}", "all": {s: score(res[s]["all"]) for s in data}, "rows": rows, "bars": year,
            "luck": luck(res["broker"]["all"]["equity"], res["yahoo"]["all"]["equity"])}


@lru_cache(maxsize=1)
def broker_setup(data: str) -> Setup:
    """フィリップの日足と設定（今までの検証の道具のまま。値段の置き場だけ、渡されたフォルダにする）。無ければ NotReady。"""
    root = Path(data).resolve()
    store = ContextStore(root / "context")
    lost = [NAMES[k] for k, f in FUTURES_FOR.items() if not store.path(SPECS[f]).exists()]
    if lost:
        raise A.NotReady(f"Yahoo の先物の日足が無い（{'・'.join(lost)}。`./cfd context` で取れる）")
    names = load_train_config(CONFIG).data.symbol_map
    have = {_parse_name(p, names)[0] for p in root.glob("*.csv")}
    lost = [p.symbol for p in load_picks(FINAL) if p.symbol not in have]
    if lost:
        raise A.NotReady(f"フィリップの値段が無い（{'・'.join(lost)}）。Mac の前で、MT5 の書き出し（CfdExportBars）の後に `./cfd data`")
    with tempfile.TemporaryDirectory() as tmp:                 # 設定の写し。値段の置き場と、設定のファイルの場所だけを書きかえる
        copy = Path(tmp) / CONFIG.name
        for src, dst in ((CONFIG, copy), (local_config_path(CONFIG), local_config_path(copy))):
            if src.exists():
                t = re.sub(r'(?m)^dir\s*=.*$', lambda _: f"dir = {json.dumps(str(root), ensure_ascii=False)}", src.read_text(encoding="utf-8"))
                dst.write_text(t.replace('= "config/', f'= "{ROOT}/config/'), encoding="utf-8")
        try:
            return build_setup(str(FINAL), str(copy), str(root / "context"), EQUITY, "2001-01-01", SPLIT)
        except (SystemExit, FileNotFoundError, ValueError) as e:
            raise A.NotReady(f"フィリップの日足を読めない（{e}）") from None


def costs(setup: Setup) -> dict[str, float]:
    """商品ごとの、今の往復のコスト（値段に対する割合）: 最後の 90 日のスプレッドのまん中と、約定のずれの見込み 2 回分。

    設定に書いてあるスプレッド（全部の期間のまん中）は使わない。銀のように、最近になって広がった商品で、少なく見すぎるため。
    """
    out = {}
    for k in FUTURES_FOR:
        inst = setup.period_b.instruments[k]
        now = recent_levels(setup.ds.frames[k][setup.ds.file_timeframes(k)[0]], setup.period_b.frames[k], inst.point_size, inst.slippage)
        out[k] = now["rel"] + 2 * inst.slippage / now["price"]
    return out


def compute_sides(data) -> dict:
    s = broker_setup(str(data))
    yahoo = {k: yahoo_frame(s.store, FUTURES_FOR[k]) for k in s.symbols}
    return side_by_side(s.period_b.frames, yahoo, costs(s), s.picks, s.period_b.instruments, s.bt_a, pd.Timestamp(SPLIT))


def side_word(broker: float | None, yahoo: float | None) -> str:
    if broker is None or yahoo is None:
        return "強さを数えられないので、読まない"
    d = round(abs(broker - yahoo), 6)
    if d >= SIDE_LINE:
        return f"4 商品まとめた強さは {size(d, SIDE_LINE)} ちがう（線は {SIDE_LINE}）。データの違いが残る（どちらが本物に近いかは、デモの記録でしか分からない）"
    return f"4 商品まとめた強さの差は {size(d, SIDE_LINE)} で、{SIDE_LINE} より小さい。食い違いの多くは、期間とコストの違いだった"


def side_lines(got: dict) -> list[str]:
    a, rows = got["all"], got["rows"]
    late = [] if got["first"] <= "2021-06-02" else [f"- ⚠ 決まりは 2021-06-01 からだが、値段の始まりが新しく、55 日の線などのならしに足りないので、両方とも {got['first']} から数えた"]

    def out(name, x, cost):
        return [name, cost, num(x["broker"]["strength"]), num(x["yahoo"]["strength"]), str(x["broker"]["trades"]), str(x["yahoo"]["trades"])]

    return [f"期間は、どちらも {got['first']}〜{got['last']}。往復のコストも、どちらも同じ割合（フィリップの、最後の {RECENT_DAYS} 日のスプレッドのまん中と、約定のずれの見込み ÷ 値段）。昔はもっとせまい商品もあるので、この期間のコストとしては多め。", "",
            "今までの数字は、フィリップ 0.82（2021-06 から・そのときどきのスプレッド）と、Yahoo の先物 0.05（2020-07 から・目安のコスト）。この表は、期間とコストをそろえて、数え直したもの。"
            "日の数え方も直した（前の道具は、Yahoo の木曜と金曜を 1 日に数えていて、強さが 1 割ほど大きく出ていた）ので、前の数字と、同じにはならない。", "",
            "**表 3: 同じ期間・同じコストで並べた、EA の決まりの成績**", "",
            *A.table(["商品", "往復のコスト", "強さ: フィリップ", "強さ: Yahoo", "取引の数: フィリップ", "取引の数: Yahoo"],
                     [out("4 商品まとめて", a, "下のとおり"), *(out(NAMES[r["key"]], r, A.pct(r["cost"], 2)) for r in rows)]), "",
            f"- {side_word(a['broker']['strength'], a['yahoo']['strength'])}{chance(got['luck'])}",
            f"- 点検（決まりの外。2026-12-23 に足した）: 中身がまったく同じ値段でも、足の終わる時刻がちがうだけで、4 商品まとめた強さは平均 {CLOCKS['usual']:.2f} ちがい、{CLOCKS['worlds']} 回のうち {CLOCKS['over']} 回は {SIDE_LINE} 以上ちがった"
            f"（作ったデータ。10 回に 9 回は {CLOCKS['most']:.2f} より小さい）。だから、{SIDE_LINE} を少し超えただけでは、値段の中身がちがうとは言えない", *late, "",
            "**表 3 の続き: 2 つの値段の似ぐあい**", "",
            *A.table(["商品", "同じ向きを持っていた日", "1 日の動きの似ぐあい", "5 日の動きの似ぐあい", "Yahoo だけが 2% 以上ちがう動きをした日", "うち、となりの日と足しても残る日"],
                     [[NAMES[r["key"]], "持った日が無い" if r["held"] is None else A.pct(r["held"]), num(r["alike"]), num(r["alike5"]), f"{r['only']} 日（{r['days']} 日のうち）", f"{r['stay']} 日"]
                      for r in rows]), "",
            "- 同じ向きを持っていた日は、どちらかが持っていた日のうちの割合。似ぐあいは、1 なら同じ動き、0 なら関係なし",
            "- フィリップの日足は日本時間の夜中に終わり、Yahoo より 7〜8 時間早い。その間の動きは、フィリップでは次の日に入るので、1 日の似ぐあいは低めに出る。時刻のずれだけなら、5 日の似ぐあいは高く、となりの日と足せば、ちがいの多くは消える（全部ではない。下の例を見る）。金曜や原油の発表の前後に新しく入らない決まりも、足の終わる時刻がちがうので、止まる日がちがう",
            "- 「2% 以上ちがう日」は、時刻のずれだけでも出る（中身がまったく同じ作ったデータで、1 日に 2% ほど動く商品だと、473 日のうち 80 日。となりの日と足しても 17 日残った）",
            f"- フィリップには土曜の朝の短い足があり、日足は 1 年に {got['bars']['broker']:.0f} 本（Yahoo は {got['bars']['yahoo']:.0f} 本）。同じ「55 本」でも、見ている長さが少しちがう。これも「データの違い」に入る",
            "- どの結果でも、EA の設定は変えない・本番に進む条件も変えない"]


PARTS = (A.Part("3.1", "先物のつなぎ目の段差（原油）", "AX-6", compute_gaps, gap_lines),
         A.Part("3.2", "フィリップと Yahoo を、同じ期間・同じコストで並べる", "総点検 A2", compute_sides, side_lines))
