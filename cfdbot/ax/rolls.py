"""先物のつなぎ目の段差（AX-6）と、フィリップと Yahoo の突き合わせ（総点検 A2）。決まりは docs/arxiv_calc.md 3.3。

見るだけ。原油の、契約ごとの清算値（data/carry/wti_curve.csv）・Yahoo の先物・フィリップの日足を読む（値段は取りに行かない）。
EA の決まりは、今までの検証と同じ道具（cfdbot/backtest.py・study.py）で動かす。
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from cfdbot import ax as A
from cfdbot.backtest import BacktestConfig, Sleeve, run_backtest
from cfdbot.carry import curve_path, load_curve, switch_days
from cfdbot.context import ET, FUTURES_FOR, SPECS, ContextStore, yahoo_frame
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
# 中身がまったく同じ値段を、足の終わる時刻だけ変えて切ったとき（作った 80 回）の、4 商品まとめた強さのちがい: 平均・10 回に 9 回が収まる所・SIDE_LINE 以上の回数。
# 作り方と見張りは tests/test_ax_rolls.py の two_clocks（種 0〜79。2026-12-23）
CLOCKS = {"worlds": 80, "usual": 0.28, "most": 0.51, "over": 32}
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


def close_bars(close: pd.Series) -> pd.DataFrame:
    """終値だけの足（始値 ＝ 前の終値）。時刻は、Yahoo の日足（context.yahoo_csv_frame）と同じ並べ方。"""
    c = close.to_numpy(float)
    o = np.r_[c[0], c[:-1]]
    at = (pd.DatetimeIndex(close.index) - pd.Timedelta(hours=6)).tz_localize(ET, nonexistent="shift_forward", ambiguous=False).tz_convert("UTC")
    return pd.DataFrame({"open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c}, index=at)


def oil_line(price: pd.Series, start: pd.Timestamp) -> tuple[dict, pd.Series]:
    """EA の決まりの原油の行を、終値だけの足に当てる（docs/universe.md と同じ道具・コスト）。"""
    p = next(x for x in load_picks(FINAL) if x.symbol == "WTI")
    m = BY_KEY["WTI"]
    sleeve = Sleeve(m.key, make_strategy(p.strategy, **p.params), dict(p.exit), risk_weight=p.multiplier)
    res = run_backtest({m.key: with_costs(close_bars(price), m)}, {m.key: market_instrument(m)}, [sleeve], replace(account(), trade_start=start))
    return {"strength": strength(res.equity), "trades": len(res.trades)}, res.equity


def compute_gaps(data) -> dict:
    root = Path(data) / "carry"
    if not curve_path(root).exists():
        raise A.NotReady("原油の、契約ごとの値段が無い（`./cfd carry --fetch` で取れる。数分）")
    curve = load_curve(root)
    j, b = join(curve), join(curve, book=True)
    price = {"spliced": j["spliced"], "same": j["same"], "book": b["same"]}
    rule = []
    for s in STARTS:
        runs = {k: oil_line(x, pd.Timestamp(f"{s}-01", tz="UTC")) for k, x in price.items()}
        rule.append({"start": s, "runs": {k: x for k, (x, _) in runs.items()}, "luck": luck(runs["spliced"][1], runs["same"][1])})
    return {"first": f"{j.index[0]:%Y-%m-%d}", "last": f"{j.index[-1]:%Y-%m-%d}", "dropped": len(curve) - len(j), "agree": float(b["switch"][j["switch"]].mean()),
            "size": {k: float(x["gap"].abs().mean()) for k, x in (("found", j), ("book", b))},
            "table": gaps(j), "rule": rule, "cost": GROUPS["core"].cost, "holding": GROUPS["core"].financing}


def signed(x: float, digits: int = 1) -> str:
    """符号つきの %。"""
    t = f"{100 * x:+.{digits}f}%"
    return (t[1:] if not float(t[:-1]) else t).replace("-", "−")


def num(x: float | None, digits: int = 2) -> str:
    return "数えられない" if x is None else f"{x:.{digits}f}".replace("-", "−")


def chance(x: float | None) -> str:
    return "" if x is None else f"。運だけでも、20 回に 1 回は {x:.1f} より大きくちがう"


def gap_word(same: float | None, spliced: float | None) -> str:
    if same is None or spliced is None:
        return "強さを数えられないので、読まない"
    d = round(same - spliced, 6)
    if d >= GAP_LINE:
        return f"段差の入った値段のほうが {d:.2f} 低い。原油では、段差が Yahoo の成績を悪く見せている"
    if d <= -GAP_LINE:
        return f"段差の入ったほうが、良く見える（{-d:.2f} 高い）。Yahoo の成績が悪い理由は、段差ではない"
    return f"差は {abs(d):.2f} で、{GAP_LINE} より小さい。段差は、食い違いの主な理由ではない"


def gap_lines(got: dict) -> list[str]:
    head = ["期間", "回数", "段差の平均", "段差の大きさ", "1 年に足すと", "ふだんの 1 日の動きの", *(f"{h} 日の動きがまたぐ割合" for h in SPANS)]
    rows = [[r["years"], str(r["count"]), signed(r["mean"]), A.pct(r["size"], 1), signed(r["per_year"]), f"{r['times']:.1f} 倍",
             *(A.pct(r["share"][str(h)]) for h in SPANS)] for r in got["table"]]
    text = [f"原油（WTI）だけ。EIA の、契約ごとの 1 日の終わりの値段（{got['first']}〜{got['last']}。0 以下の値段の {got['dropped']} 日は外した）。", "",
            "**表 1: 乗り換えの回数と、段差の大きさ**", "", *A.table(head, rows), "",
            "- 段差は、値段が動いたのではなく、別の月の契約に替わっただけの差。プラスは「次の契約のほうが高い」。ふだんの 1 日の動きは、同じ契約どうしの動きの大きさの平均",
            f"- 替わった日は、値段の並びから見つけた。取引所の決まりの日と同じだったのは {A.pct(got['agree'])}（段差が、1 日の値動きとくらべて小さい月は、数日ずれて見つかることが多い）。段差の大きさの平均は、見つけた日で {A.pct(got['size']['found'], 2)}・決まりの日で {A.pct(got['size']['book'], 2)}（段差の大きい日を選びやすいので、見つけた日のほうが、少し大きめに出る）", "",
            "**表 2: EA の決まり（原油の行）を、2 つのつなぎ値段に当てる**", "",
            *A.table(["始まり", "段差の入った値段: 強さ", "取引の数", "同じ契約でつないだ値段: 強さ", "取引の数"],
                     [[f"{r['start']} から", *(t for k in ("spliced", "same") for t in (num(r["runs"][k]["strength"]), str(r["runs"][k]["trades"])))] for r in got["rule"]]), ""]
    text += [f"- {r['start']} から: {gap_word(r['runs']['same']['strength'], r['runs']['spliced']['strength'])}{chance(r['luck'])}" for r in got["rule"]]
    text += ["- 点検（読み方には使わない）: 替わった日を取引所の決まりの日にして、同じ契約でつなぐと、強さは " + "・".join(f"{r['start']} から {num(r['runs']['book']['strength'])}" for r in got["rule"])]
    return text + ["- 使ったのは、Yahoo の値段そのものではなく、Yahoo と同じつなぎ方をした EIA の値段（2024-04 まで）。2021-06 からの行は 3 年足らずなので、運のふれが大きい",
                   f"- 終値だけの足で、往復のコスト {A.pct(got['cost'], 2)}・持ち越し年 {A.pct(got['holding'])}。日中の値段で出入りする分は入らないので、EA の成績そのものではない",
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


def side_by_side(broker: dict, yahoo: dict, rel: dict, picks, instruments: dict, bt: BacktestConfig, start: pd.Timestamp) -> dict:
    """同じ期間・同じコスト・同じ決まりで、2 つの値段に当てる。

    2 つの値段とも、商品ごとに「両方にある最初の日」から後だけを使う（ならしの長さをそろえる）。
    始まりは start か、全部の商品が両方の値段で決められるようになる日（ならしの足の次）の、おそいほう。
    """
    keys = [p.symbol for p in picks]
    span = {k: (max(bar_days(f[k].index)[0] for f in (broker, yahoo)), min(bar_days(f[k].index)[-1] for f in (broker, yahoo))) for k in keys}
    last = min(b for _, b in span.values())
    begin, data, res = pd.Timestamp(start), {}, {}
    for side, frames in (("broker", broker), ("yahoo", yahoo)):
        data[side] = {}
        for p in picks:
            k = p.symbol
            f = _cut(frames[k], span[k][0], last)
            warm = make_strategy(p.strategy, **p.params).warmup_bars()
            if len(f) <= warm + 1:
                raise A.NotReady(f"{NAMES[k]}の値段が短すぎる（両方にあるのは {span[k][0]:%Y-%m-%d}〜{last:%Y-%m-%d}）")
            data[side][k] = f.assign(spread=rel[k] * f["close"] / instruments[k].point_size)
            begin = max(begin, bar_days(f.index)[warm])
    flat = {k: replace(v, spread=0.0, slippage=0.0) for k, v in instruments.items()}
    at = begin.tz_localize("UTC")
    end = last.tz_localize("UTC") + 2 * DAY
    for side, frames in data.items():
        period = Period(side, side, frames, dict.fromkeys(keys, DAY), flat, bt, at, end, lambda *_: None, run_frames)
        res[side] = {k: run_frames(period, some, {}, at) for k, some in [("all", picks), *((p.symbol, [p]) for p in picks)]}

    def score(r):
        return {"strength": strength(r["equity"]), "trades": len(r["trades"])}

    rows = []
    for k in keys:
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
        return f"4 商品まとめた強さは {d:.2f} ちがう（線は {SIDE_LINE}）。データの違いが残る（どちらが本物に近いかは、デモの記録でしか分からない）"
    return f"4 商品まとめた強さの差は {d:.2f} で、{SIDE_LINE} より小さい。食い違いの多くは、期間とコストの違いだった"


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
