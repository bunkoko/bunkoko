"""暗号資産の「1 年のふれ」（AX-11 の続き）。決まりは docs/arxiv_calc.md 3.6。

今の決まり（cfdbot/crypto.py。BTC と ETH を 1 つの口座で）を、GMO コインの日足の始まりから当て、口座の 1 日の変化のばらつきだけを見る。
儲けは出さない: 報告にも、数字の控えにも、入れない。値段は取りに行かない（毎朝の記録が置いた日足を読むだけ）。
"""

from __future__ import annotations

from dataclasses import replace
from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import ax as A
from cfdbot import crypto as C
from cfdbot.ax import stopline as S
from cfdbot.backtest import BacktestConfig, Sleeve, run_backtest
from cfdbot.risk import RiskConfig
from cfdbot.strategies import make_strategy

START = 1_000_000.0                            # 毎朝の記録（paper_run）の、始めの資金と同じ
YEAR = 365                                     # 暗号資産は、毎日動く
MIN_BARS = 130                                 # decide が向きを決めるのに要る足の数
MIN_DAYS = 200                                 # 1 年分として出すのに要る日の数
OWNER = "暗号資産"


def account(frames: dict[str, pd.DataFrame]) -> pd.Series:
    """口座の 1 日の変化（建てたものを初めて持てる日から）。日づけは、足の始まりの、日本時間の日。

    渡すものは crypto.decide と同じ（試験で、同じことを確かめている）。最後の 1 本は decide と同じ「値の動かない足」で、数えない。
    """
    data, insts = {}, {}
    for sym, f in frames.items():
        last = f.iloc[-1]
        still = pd.DataFrame({c: last["spread" if c == "spread" else "close"] for c in f.columns}, index=[f.index[-1] + C.BAR])
        insts[sym] = C.instrument(sym)
        data[insts[sym].symbol] = pd.concat([f, still])
    cfg = BacktestConfig(initial_equity=START, fx_rate=1.0, timeframe=C.BAR, risk=replace(RiskConfig(), max_drawdown_halt=1.0, cluster_max_risk={"crypto": 0.02}))
    cfg = replace(cfg, filters=replace(cfg.filters, no_entry_after_fri_et=None, max_spread_mult=float("inf"), oil_events=False))
    sleeves = [Sleeve(i.symbol, make_strategy(C.STRATEGY[0], **C.STRATEGY[1])) for i in insts.values()]
    equity = run_backtest(data, {i.symbol: i for i in insts.values()}, sleeves, cfg).equity
    # ならしの足が warmup 本。その次の足の終わりに初めて決めて、さらに次の足から持てる（先に始まったほうの通貨で数える）
    first = min(f.index[s.strategy.warmup_bars() + 1] for f, s in zip(frames.values(), sleeves))
    change = equity.pct_change()
    change.index = change.index - C.BAR                        # 足の終わり → 足の始まり
    change = change[(change.index >= first) & (change.index <= max(f.index[-1] for f in frames.values()))]
    change.index = change.index.tz_convert("Asia/Tokyo").tz_localize(None).normalize()
    return change


def swing(change: pd.Series) -> float:
    """1 年のふれ ＝ 1 日の変化のばらつき × √365。"""
    return float(change.std(ddof=1) * sqrt(YEAR))


def years(change: pd.Series) -> dict[str, float]:
    """年ごとのふれ（日本時間の 1〜12 月。200 日以上ある年だけ）。"""
    return {str(y): swing(g) for y, g in change.groupby(change.index.year) if len(g) >= MIN_DAYS}


def compute(data, paths: int = S.PATHS, now: pd.Timestamp | None = None) -> dict:
    store = C.PaperStore(Path(data) / "crypto")
    now = now or pd.Timestamp.now(tz="UTC")
    klines = {sym: store.load_klines(sym) for sym in C.SYMBOLS}
    frames = {sym: C.frame(k, now) for sym, k in klines.items() if len(k)}
    short = [f"{sym} は {len(frames.get(sym, ()))} 本" for sym in C.SYMBOLS if len(frames.get(sym, ())) < MIN_BARS]
    if short:
        raise A.NotReady(f"暗号資産の日足が足りない（{'・'.join(short)}。{MIN_BARS} 本から）。`./cfd crypto paper` が取ってくる（毎朝 6:30 の自動実行と同じもの）")
    change = account(frames)
    whole, by_year = swing(change), years(change)
    top = max(by_year, key=by_year.get) if by_year else None
    line, look = S.OWNERS[OWNER][0], [whole] + ([by_year[top]] if top else [])
    reach = S.touch([(line, v, s) for v in look for s in S.PAIR], (S.LOOK,), paths)
    return {"start": f"{change.index[0]:%Y-%m-%d}", "end": f"{change.index[-1]:%Y-%m-%d}", "days": len(change), "paths": paths,
            "whole": whole, "years": by_year, "top": top, "reach": reach.reshape(len(look), len(S.PAIR))}


def lines(got: dict) -> list[str]:
    line = A.pct(S.OWNERS[OWNER][0])
    text = [f"今の決まり（BTC と ETH を、1 つの口座で）を、GMO コインの日足に当てたときの、口座の 1 日の変化のばらつき（1 年に直した。{got['start']}〜{got['end']} の {got['days']:,} 日。何も持っていない日も入る）。成績は出さない。", "",
            "**表 1: 口座の 1 年のふれ**", ""]
    text += A.table(["期間", "1 年のふれ"], [["全体", A.pct(got["whole"], 1)], *([f"{y} 年" + ("（いちばん大きい）" if y == got["top"] else ""), A.pct(v, 1)] for y, v in got["years"].items())])
    text += ["", f"**表 2: そのふれで、{line} の線に {S.LOOK} 年のうちに届く確率（作った世界の {got['paths']:,} 本の道で数えた）**", ""]
    reach = np.asarray(got["reach"])
    names, swings = ["全体のふれ"], [got["whole"]]
    if got["top"]:
        names, swings = names + [f"いちばん大きい年（{got['top']} 年）のふれ"], swings + [got["years"][got["top"]]]
    reads = [(S.silent(none), S.telling(none, works)) for none, works in reach]
    text += A.table(["どのふれで", "1 年のふれ", "強さ 0（もう効いていない）", "強さ 0.5（ちゃんと効いている）", "読み方 ①", "読み方 ②"],
                    [[n, A.pct(v, 1), A.pct(r[0]), A.pct(r[1]), "教えてくれる線ではない" if quiet else "10 回に 1 回以上は届く",
                      "届いたら、おかしいの印になる" if sign else "印としては弱い" + ("（1 本も届かない）" if r[0] == 0 else "")] for n, v, r, (quiet, sign) in zip(names, swings, reach, reads)])
    text += ["", "①の「教えてくれる線ではない」＝ 効き目が無くなっても、めったに届かないので、届かないことを「効いている」と読めない。②は、効き目が無いときに、効いているときの 3 倍以上届くか。"]
    if (reach == 0).any():
        text += ["", S.nobody(got["paths"])]
    if got["top"]:
        text += ["", f"下の行は、いちばん荒れた 1 年と同じふれが、{S.LOOK} 年続くとしたときの数字（高めの見当）。"]
    if not got["top"]:
        text += ["", "200 日以上ある年が、まだ無いので、年ごとの行は出さない。"]
    elif reads[0] != reads[1]:
        text += ["", "ふれの大きさで、読みが変わる: ふつうの年と荒れた年では、この線の意味が違う。"]
    text += ["", f"{line} の線が見ている「記録上の資産」は、始めた日の 100 万円から数えるが、量のほうは、2018 年から当て直した「仮の資産」の大きさで決まる。だから、線にとってのふれは、この表の 0.75〜2.3 倍ほどになることがある"
             "（docs/crypto.md 8 章の例）。仮の資産が増えているほど、線に届きやすく、印としては弱くなり、上の読みが変わることもある。"]
    text += ["", f"線（{line}）も、金額も、この表では変えない（決めるのは利用者）。"]
    return text


PARTS = (A.Part("6", "暗号資産の「1 年のふれ」", "AX-11（ふれ）", compute, lines),)
