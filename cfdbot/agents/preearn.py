"""決算を、選んでまたぐ検証 P1〜P3（J18。docs/pre_earnings.md。事前登録の案 2026-12-01。通し番号は、計算した順に付ける）。

決算短信の発表が値段に入る最初の日 t0 の、前の営業日の引けで買い、次の営業日の引けで売る（2 日。J7 と同じ持ち方）。
またぐ決算を、発表の前に分かっていることで選ぶ:
P1: 過去 3 年に、通期の利益の予想を引き上げることが多かった会社（四半期の決算だけ）。
P2: 前の四半期の決算で、利益の進み具合が前の年より 5 ポイント以上進んでいて、予想を据え置いたままの会社。
P3: 同じ業種で先に発表した会社の、決算への値動きが良かった業種の会社。
選ぶのに使うのは、t0−1 の 13:00 までの開示と、t0−2 の引けまでの値段だけ。1 社は資金の 20% まで。
設定はすべて決め打ち。結果を見て変えない・作り直さない。1 回だけ（MARKER・RESULT）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .. import earnings_premium as EP
from .. import stocks_short as H
from ..stats import expected_max_z
from ..wide import core as W
from ..wide.base import MIN_MONTHS
from . import earnings as N
from . import evaluator as E

KEYS = ("P1", "P2", "P3")
NAMES = {"P1": "P1 予想を引き上げることが多い会社の、四半期の決算をまたぐ", "P2": "P2 前の決算で利益が例年より進んでいた会社の、次の決算をまたぐ",
         "P3": "P3 同じ業種の先の決算への値動きが良かった会社の、決算をまたぐ"}
START = {"P1": "2019-11-01", "P2": "2017-10-01", "P3": "2017-01-01"}   # P1 は 3 年分の過去がそろってから
CAP = 5                              # 1 社は資金の 1/5 まで（持つ株が 5 社に満たない日は、残りは持たない）
TOP, MIN_NAMES = E.IR_TOP, E.IR_MIN  # 上位 20%・点数のある決算が 5 社以上の日だけ（A1・E2・T1 と同じ）
HABIT_DAYS, HABIT_MIN = 1095, 4      # P1: 過去 1,095 日の、予想の変化率が 4 つ以上
PROGRESS_UP, KEEP = N.PROGRESS_UP, N.UP_REVISION   # P2: 進捗率の差 +0.05 以上・予想の変化 ±5% 未満（F3 と同じ物差し）
PREV_MAX = 80                        # P2: 前の決算短信がこれより前（営業日）なら、間の決算が抜けているとみなして、印も比べる相手も作らない
PEER_FAR, PEER_NEAR, PEER_MIN = 12, 3, 3   # P3: t0 の 12〜3 営業日前に発表した同業が 3 社以上
QUARTERS, REPORTS, REVISION = (1, 2, 3), (1, 2, 3, 4), 5          # 決算の種類（earnings.py の kind）
COST, COST_LOW = E.COST, 0.0002      # 判定は往復 0.10%。参考に 0.02%（予行演習で測るコストの下限）
PLACEBO, FLIPS, SEED = 300, 10_000, 20261201
TRIALS = 109                         # 参考の列だけが使う数: 今までの 105 ＋ 流れの強さの 1 つ（docs/trend_vol.md。先に済むと見て）＋ この 3 つ。先でなければ、厳しい側になるだけ
THRESHOLD = expected_max_z(TRIALS)   # 参考の列の全期間の線 2.561
T_MIN, PLACEBO_MIN, SHORT = W.T_MIN, 95.0, W.SHORT
MIN_CHOSEN = 500                     # 点検: 選ばれる決算がこれより少なければ ⚠
MARKER = Path("data") / "agents" / "P_DONE.json"   # 1 回だけの印（リポジトリの根から）
RESULT: dict = {"date": "2026-12-24", "verdicts": {"P1": "使えない", "P2": "使えない", "P3": "使えない"}, "trials": 109}  # 1 回計算して docs/pre_earnings.md 9 章に書いた（{"date":…, "verdicts": {...}, "trials": 計算した後の試した数}）。
#                                      書いてあれば、印のファイルが無い別の機械でも動かさない


# --------------------------------------------------------------------------- 決算ごとの、発表の前に分かっていること
@dataclass
class Prepared:
    events: pd.DataFrame             # 決算短信ごと: ticker・j・t0・time・kind・x（2 日の差）・p1・p2・p2_low・p2_pool・p3・peers
    chosen: dict[str, np.ndarray]    # 仮説ごとに、またぐ決算（events と同じ並び）
    pool: dict[str, np.ndarray]      # 仮説ごとに、でたらめに選ぶときの相手
    cc: pd.DataFrame                 # 日 × 株の値動き（±30% にそろえたもの）
    index: pd.DatetimeIndex

    def matrix(self, mask: np.ndarray) -> np.ndarray:
        """決算の印 → 日（t0）× 株の表。"""
        m = np.zeros(self.cc.shape, dtype=bool)
        m[self.events["t0"].to_numpy()[mask], self.events["j"].to_numpy()[mask]] = True
        return m


def _numbers(feat: pd.DataFrame, index: pd.DatetimeIndex) -> dict[str, dict[str, np.ndarray]]:
    """会社ごとの、決算の数字の表（時刻の順）。pos は、その開示を初めて使える営業日の位置（13:00 までならその日、後なら次の営業日）。"""
    if feat is None or feat.empty:
        return {}
    f = feat.copy()
    f["ts"] = pd.to_datetime(f["time"], errors="coerce")
    f = f[f["ts"].notna()]
    if f.empty:
        return {}
    f["pos"] = E.decision_pos(f["time"], index)
    for col in ("fc_rev", "prog_diff"):
        f[col] = pd.to_numeric(f[col], errors="coerce") if col in f else np.nan
    f = f.sort_values(["ticker", "ts"], kind="stable")
    return {t: {"ts": g["ts"].to_numpy(), "pos": g["pos"].to_numpy(int), "kind": pd.to_numeric(g["kind"], errors="coerce").to_numpy(float),
                "rev": g["fc_rev"].to_numpy(float), "prog": g["prog_diff"].to_numpy(float)} for t, g in f.groupby("ticker", sort=False)}


def _own(rows: dict[str, np.ndarray] | None, time: np.datetime64) -> int | None:
    """その決算短信そのものの数字の行（同じ時刻の、決算短信の種類の行）。無ければ None。"""
    if rows is None:
        return None
    hit = np.flatnonzero((rows["ts"] == time) & np.isin(rows["kind"], REPORTS))
    return int(hit[0]) if len(hit) else None


def _company(g: pd.DataFrame, rows: dict[str, np.ndarray] | None, index: pd.DatetimeIndex, out: dict[str, np.ndarray]) -> None:
    """1 社ぶん（t0 の順）。P1 の点数と、P2 の印を作る。使うのは、t0−1 の 13:00 までに出ていた開示だけ。"""
    order = g.index.to_numpy()
    t0s, times = g["t0"].to_numpy(), g["time"].to_numpy()
    for n, (i, t0, time) in enumerate(zip(order, t0s, times)):
        own = _own(rows, time)
        if own is not None:
            out["kind"][i] = rows["kind"][own]
        if rows is None:
            continue
        known = rows["pos"] <= t0 - 1                               # 注文（t0−1 の日）までに使える開示
        since = index[t0 - 1] + pd.Timedelta(hours=E.CUTOFF_HOUR) - pd.Timedelta(days=HABIT_DAYS)
        habit = known & np.isin(rows["kind"], (*QUARTERS, REVISION)) & np.isfinite(rows["rev"]) & (rows["ts"] >= np.datetime64(since))
        if habit.sum() >= HABIT_MIN:
            out["p1"][i] = float(rows["rev"][habit].mean())
        if n == 0 or t0 - t0s[n - 1] > PREV_MAX:
            continue
        prev = _own(rows, times[n - 1])                             # いちばん新しい決算短信（1 つ前の決算）の数字
        if prev is None or not known[prev] or rows["kind"][prev] not in QUARTERS or not np.isfinite(rows["prog"][prev]):
            continue
        out["p2_pool"][i] = True
        kept = np.isfinite(rows["rev"][prev]) and abs(rows["rev"][prev]) < KEEP
        moved = known & (rows["kind"] == REVISION) & (rows["ts"] > rows["ts"][prev]) & (np.abs(np.nan_to_num(rows["rev"])) >= KEEP)
        if kept and not moved.any():
            out["p2"][i] = rows["prog"][prev] >= PROGRESS_UP
            out["p2_low"][i] = rows["prog"][prev] <= -PROGRESS_UP


def _peers(ev: pd.DataFrame, sector: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """P3 の点数: 同じ業種のほかの会社で、t0 が 12〜3 営業日前の決算の、2 日の差の平均（と、その数）。"""
    score, count = np.full(len(ev), np.nan), np.zeros(len(ev), dtype=int)
    group = ev["ticker"].map(sector)
    for _, g in ev[group.notna().to_numpy()].groupby(group[group.notna()], sort=False):
        g = g.sort_values("t0", kind="stable")
        t0s, js, xs, where = g["t0"].to_numpy(), g["j"].to_numpy(), g["x"].to_numpy(), g.index.to_numpy()
        lo = np.searchsorted(t0s, t0s - PEER_FAR, side="left")
        hi = np.searchsorted(t0s, t0s - PEER_NEAR, side="right")
        for k in range(len(g)):
            x = xs[lo[k]:hi[k]][js[lo[k]:hi[k]] != js[k]]
            x = x[np.isfinite(x)]
            count[where[k]] = len(x)
            if len(x) >= PEER_MIN:
                score[where[k]] = float(x.mean())
    return score, count


def _top(prep_events: pd.DataFrame, score: np.ndarray, ok: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """同じ t0 の、点数のある決算のうち上位 20%（5 社以上の日だけ）。返すのは、決算ごとの印。"""
    t0, j = prep_events["t0"].to_numpy(), prep_events["j"].to_numpy()
    s = np.full(shape, np.nan)
    s[t0[ok], j[ok]] = score[ok]
    return E.top_k(s, TOP, MIN_NAMES)[t0, j] & ok


def prepare(disc: pd.DataFrame, feat: pd.DataFrame, close: pd.DataFrame, sector: pd.Series) -> Prepared:
    """開示の一覧・決算の数字の表（earnings.build）・値段・業種から、決算ごとの点数と、またぐ決算を作る。値動きの成績は作らない。"""
    cc = E.returns(close)
    index = cc.index
    ev = EP.events(disc, index, cc.columns).reset_index(drop=True)
    n = len(ev)
    a = cc.sub(cc.mean(axis=1), axis=0).to_numpy()
    t0, j = ev["t0"].to_numpy(int), ev["j"].to_numpy(int)
    ev["x"] = a[t0, j] + a[t0 + 1, j] if n else np.zeros(0)        # t0 と t0+1 の「株 − 全銘柄の平均」。その決算をまたいだ後にしか分からない
    out = {"kind": np.full(n, np.nan), "p1": np.full(n, np.nan), "p2": np.zeros(n, dtype=bool), "p2_low": np.zeros(n, dtype=bool),
           "p2_pool": np.zeros(n, dtype=bool)}
    rows = _numbers(feat, index)
    for ticker, g in ev.groupby("ticker", sort=False):
        _company(g, rows.get(ticker), index, out)
    for key, values in out.items():
        ev[key] = values
    ev["p3"], ev["peers"] = _peers(ev, sector)
    first = {key: index.searchsorted(pd.Timestamp(START[key])) for key in KEYS}
    quarterly = np.isin(ev["kind"].to_numpy(), QUARTERS)
    pool = {"P1": quarterly & np.isfinite(ev["p1"].to_numpy()) & (t0 >= first["P1"]),
            "P2": ev["p2_pool"].to_numpy() & (t0 >= first["P2"]),
            "P3": np.isfinite(ev["p3"].to_numpy()) & (t0 >= first["P3"])}
    chosen = {"P1": _top(ev, ev["p1"].to_numpy(), pool["P1"], cc.shape), "P2": ev["p2"].to_numpy() & pool["P2"],
              "P3": _top(ev, ev["p3"].to_numpy(), pool["P3"], cc.shape)}
    return Prepared(ev, chosen, pool, cc, index)


# --------------------------------------------------------------------------- 持ち方と、月の系列・判定
def weights(chosen: np.ndarray) -> np.ndarray:
    """t 日の引けの後の重み。chosen は 日（t0）× 株 の印で、t0−1 と t0 の引けの後に持つ（t0 と t0+1 の値動きを受ける）。

    その日に持つ株を等分。ただし 1 社は 1/CAP まで（持つ株が CAP 社に満たない日は、残りは持たない）。
    """
    flag = chosen.copy()
    flag[:-1] |= chosen[1:]
    return flag / np.maximum(flag.sum(axis=1, keepdims=True), CAP)


def months_of(daily: pd.Series, start: str) -> pd.Series:
    """月ごとの合計（月末の日付）。start の月から。値段のある最後の月は、終わっているか分からないので入れない。"""
    m = daily.resample("ME").sum()
    return m[(m.index >= pd.Timestamp(start)) & (m.index < m.index[-1])] if len(m) else m


def judge(d: pd.Series, placebo: float, ref: float = THRESHOLD) -> dict:
    """4 つの条件から判定の言葉を出す（1 回目として）。verdict_ref は、全期間の線を通し番号の基準にした参考の読み。"""
    d = d.dropna()
    out = {"n": len(d), "start": d.index[0] if len(d) else None, "end": d.index[-1] if len(d) else None, "placebo": float(placebo)}
    if len(d) < MIN_MONTHS:                                      # 判定しないときは、成績も出さない
        return {**out, "verdict": SHORT, "verdict_ref": SHORT, "mean": np.nan, "mean1": np.nan, "mean2": np.nan, "t": np.nan, "t2": np.nan,
                "pass3": False}
    a, b = W.halves(d)
    t_all, t2 = W.t_value(d), W.t_value(b)
    c1, c4 = bool(a.mean() > 0 and b.mean() > 0), bool(placebo >= PLACEBO_MIN)

    def label(bar: float) -> str:
        if c1 and c4 and t2 >= T_MIN and t_all >= bar:
            return "使えそう"
        return "まだ判断できない" if c1 and c4 and t_all >= T_MIN else "使えない"

    return {**out, "verdict": label(T_MIN), "verdict_ref": label(ref), "mean": float(d.mean()), "mean1": float(a.mean()),
            "mean2": float(b.mean()), "t": t_all, "t2": t2, "pass3": bool(c1 and t2 >= T_MIN and t_all >= T_MIN)}


def _pnl(chosen: np.ndarray, cc: pd.DataFrame, cost: float) -> pd.DataFrame:
    return H.weights_pnl(cc, weights(chosen), cost)


def _book(prep: Prepared, key: str, placebo: int, rng: np.random.Generator) -> tuple[pd.Series, float, float, float]:
    """選んだ決算をまたぐ帳の、月の系列 d・偶然より良い割合（%。コストの前どうし）・コストの前の月の平均・コスト 0.02% のときの月の平均。"""
    start = START[key]
    lo = max(int(prep.index.searchsorted(pd.Timestamp(start))) - 2, 0)        # 始まりより前は、持つ株が無い。計算は始まりの少し前から
    cc = prep.cc.iloc[lo:]
    chosen, pool = prep.matrix(prep.chosen[key])[lo:], prep.matrix(prep.pool[key])[lo:]
    pnl = _pnl(chosen, cc, COST)
    span = np.asarray(cc.index >= pd.Timestamp(start))
    real = float(pnl["gross"][span].mean()) if span.any() else np.nan
    k = chosen.sum(axis=1)
    null = np.array([float(_pnl(E.random_among(pool, k, rng), cc, 0.0)["gross"][span].mean()) for _ in range(placebo)])
    pct = 100.0 * float((real > null).mean()) if placebo and span.any() else np.nan
    gross = months_of(pnl["gross"], start)
    low = months_of(_pnl(chosen, cc, COST_LOW)["d"], start)
    return months_of(pnl["d"], start), pct, float(gross.mean()) if len(gross) else np.nan, float(low.mean()) if len(low) else np.nan


def _gross(prep: Prepared, mask: np.ndarray, start: str) -> float:
    """参考の帳の、コストの前の月の平均（月が足りなければ出さない）。"""
    lo = max(int(prep.index.searchsorted(pd.Timestamp(start))) - 2, 0)
    g = months_of(_pnl(prep.matrix(mask)[lo:], prep.cc.iloc[lo:], 0.0)["gross"], start)
    return float(g.mean()) if len(g) >= MIN_MONTHS else np.nan


def study(disc: pd.DataFrame, feat: pd.DataFrame, close: pd.DataFrame, sector: pd.Series, placebo: int | None = None, flips: int | None = None,
          log: Callable[[str], None] = print) -> dict:
    """P1〜P3 を計算して、判定と参考の数字を返す（docs/pre_earnings.md 2〜4 章）。"""
    placebo, flips = PLACEBO if placebo is None else placebo, FLIPS if flips is None else flips
    rng = np.random.default_rng(SEED)
    log("決算ごとに、発表の前に分かっていることを数える…")
    prep = prepare(disc, feat, close, sector)
    ev = prep.events
    out: dict = {}
    series = {}
    for key in KEYS:
        log(f"{key}: 選んだ決算をまたぐ帳と、でたらめに選ぶ帳を作る…")
        d, pct, gross, low = _book(prep, key, placebo, rng)
        j = judge(d, pct)
        shown = j["verdict"] != SHORT                             # 判定しないときは、コストの前の成績も出さない
        out[key] = {**j, "gross": gross if shown else np.nan, "low": low if shown else np.nan, "events": int(prep.chosen[key].sum())}
        if shown:
            series[key] = d
    real = sum(out[k]["pass3"] for k in series)
    out["chance"] = W.chance(real, W.flip_counts(series, n=flips, seed=SEED)) if series else {"real": 0, "mean": np.nan, "any": np.nan, "atleast": np.nan}
    out["counts"] = counts(prep)
    # ---- 参考（判定しない。4 章）
    t0 = ev["t0"].to_numpy()
    first = {key: prep.index.searchsorted(pd.Timestamp(START[key])) for key in KEYS}
    kind, p1, p3, x = ev["kind"].to_numpy(), ev["p1"].to_numpy(), ev["p3"].to_numpy(), ev["x"].to_numpy()
    annual = (kind == 4) & np.isfinite(p1) & (t0 >= first["P1"])
    extras = {f"選ばずに全部またぐ（{key} の期間）": _gross(prep, t0 >= first[key], START[key]) for key in KEYS}
    extras["P1 の下位 20%（予想を引き下げることが多い会社）"] = _gross(prep, _top(ev, -p1, prep.pool["P1"], prep.cc.shape), START["P1"])
    extras["P1 を本決算に当てた場合（上位 20%）"] = _gross(prep, _top(ev, p1, annual, prep.cc.shape), START["P1"])
    extras["P2 の逆（進捗率の差が −0.05 以下で、予想を据え置き）"] = _gross(prep, ev["p2_low"].to_numpy() & prep.pool["P2"], START["P2"])
    extras["P3 の下位 20%（同業の決算への値動きが悪かった業種）"] = _gross(prep, _top(ev, -p3, prep.pool["P3"], prep.cc.shape), START["P3"])
    out["extras"] = {k: (v if all(out[key]["verdict"] != SHORT for key in KEYS if key in k) else np.nan) for k, v in extras.items()}
    out["per_event"] = {key: ({"chosen": (float(np.nanmean(x[prep.chosen[key]])), float(np.nanmedian(x[prep.chosen[key]]))),
                               "others": (float(np.nanmean(x[prep.pool[key] & ~prep.chosen[key]])), float(np.nanmedian(x[prep.pool[key] & ~prep.chosen[key]])))}
                              if out[key]["verdict"] != SHORT and prep.chosen[key].any() and (prep.pool[key] & ~prep.chosen[key]).any() else None) for key in KEYS}
    return out


# --------------------------------------------------------------------------- 計算の前の点検（成績は出さない。5 章）
def counts(prep: Prepared) -> pd.DataFrame:
    """年ごとの数: 決算・数字のある決算・仮説ごとの「比べる相手」と「選ばれる決算」。"""
    ev = prep.events
    f = pd.DataFrame({"year": prep.index[ev["t0"].to_numpy()].year if len(ev) else [], "events": 1, "numbers": np.isfinite(ev["kind"].to_numpy()).astype(int)})
    for key in KEYS:
        f[f"{key}_pool"], f[f"{key}_chosen"] = prep.pool[key].astype(int), prep.chosen[key].astype(int)
    return f.groupby("year").sum().astype(int).reset_index()


def spans(index: pd.DatetimeIndex) -> dict[str, tuple[str, str, int]]:
    """P1〜P3 の期間（始まりの月・終わりの月・月の数）。値動きは見ない。"""
    zero = pd.Series(0.0, index=index)
    out = {}
    for key in KEYS:
        m = months_of(zero, START[key])
        out[key] = (f"{m.index[0]:%Y-%m}" if len(m) else "無い", f"{m.index[-1]:%Y-%m}" if len(m) else "無い", len(m))
    return out


def check(disc: pd.DataFrame, feat: pd.DataFrame, close: pd.DataFrame, sector: pd.Series) -> tuple[list[str], list[str]]:
    """計算の前の点検: 年ごとの数と、期間・月の数。値動き・成績・判定は出さない。返すのは、見せる行と、⚠ の行。"""
    prep = prepare(disc, feat, close, sector)
    table = counts(prep)
    span = spans(prep.index)
    ev = prep.events
    lines = [f"値段: {prep.index[0]:%Y-%m-%d}〜{prep.index[-1]:%Y-%m-%d}・{prep.cc.shape[1]} 銘柄。決算短信 {len(ev):,} 回（うち数字のある決算 {int(np.isfinite(ev['kind']).sum()):,} 回）"]
    lines += [f"{key}: {span[key][0]}〜{span[key][1]} の {span[key][2]} か月。比べる相手 {int(prep.pool[key].sum()):,} 回・選ばれる決算 {int(prep.chosen[key].sum()):,} 回" for key in KEYS]
    lines += ["（P1・P3 は、同じ日に点数のある決算が 5 社以上の日の、上位 2 割。P2 は、印の付いた決算を全部）", "",
              "| 年 | 決算 | 数字のある決算 | P1 比べる相手 | P1 選ばれる | P2 比べる相手 | P2 選ばれる | P3 比べる相手 | P3 選ばれる |", "|---|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r.year} | {r.events:,} | {r.numbers:,} | {r.P1_pool:,} | {r.P1_chosen:,} | {r.P2_pool:,} | {r.P2_chosen:,} | {r.P3_pool:,} | {r.P3_chosen:,} |"
              for r in table.itertuples(index=False)]
    warns = [f"⚠ {key} の月が {span[key][2]} か月で、{MIN_MONTHS} か月に届かない（判定しないことになる）" for key in KEYS if span[key][2] < MIN_MONTHS]
    for key in KEYS:
        total = int(prep.chosen[key].sum())
        if total < MIN_CHOSEN:
            warns.append(f"⚠ {key} で選ばれる決算が {total:,} 回しか無い（{MIN_CHOSEN:,} 回は要る）")
        first, last = pd.Timestamp(START[key]).year, prep.index[-1].year if len(prep.index) else 0
        inner = table[(table["year"] > first) & (table["year"] < last)]
        if len(inner) >= 3:
            usual = float(inner[f"{key}_chosen"].median())
            for r in inner.itertuples(index=False):
                if getattr(r, f"{key}_chosen") < 0.2 * usual:
                    warns.append(f"⚠ {key} の {r.year} 年に選ばれる決算が {getattr(r, f'{key}_chosen'):,} 回で、ほかの年（まん中 {usual:,.0f} 回）より極端に少ない")
    return lines, warns


# --------------------------------------------------------------------------- 報告
def _pct(x: float, digits: int = 1) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x * 100:+.{digits}f}%"


def _num(x: float, digits: int = 2) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x:.{digits}f}"


def report(r: dict) -> str:
    """報告（markdown）。1 章が判定。"""
    out = ["# 決算を、選んでまたぐ検証 P1〜P3（docs/pre_earnings.md。事前登録の案 2026-12-01）", "",
           "**今残っている会社（生き残った会社）だけの検証で、結果は参考の扱い。どの結果でも、お金は入れない。計算は 1 回だけ。**", "",
           "## 1. 判定（どれも「1 回目として」）", "",
           "| 記号 | 期間 | 月の数 | またいだ決算 | 差（年率・コストの後） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 判定 | 参考: 通し番号で数えた場合 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for key in KEYS:
        j = r[key]
        span = f"{j['start']:%Y-%m}〜{j['end']:%Y-%m}" if j["start"] is not None else "—"
        out.append(f"| {NAMES[key]} | {span} | {j['n']} | {j['events']:,} | {_pct(j['mean'] * 12)} | {_pct(j['mean1'] * 12)} | {_pct(j['mean2'] * 12)} | {_num(j['t'])} | {_num(j['t2'])} | "
                   + f"{_num(j['placebo'], 1)}% | **{j['verdict']}** | {j['verdict_ref']} |")
    c = r["chance"]
    out += ["",
            (f"- 条件: ①前半・後半とも平均がプラス ②後半だけで t 値 {T_MIN} 以上 ③全期間の t 値 {T_MIN} 以上 ④同じ日に決算を出す会社からでたらめに選ぶより良い割合 {PLACEBO_MIN:.0f}% 以上。"
             "「使えそう」＝ 4 つとも。「まだ判断できない」＝ ①③④ を満たし ② に届かない。それ以外は「使えない」"),
            f"- 参考の列（判定ではない）: ③ の線を、通し番号 {TRIALS} 個の基準 {THRESHOLD:.3f} にしたもの",
            (f"- **偶然でもいくつ通るか**（判定は変えない）: 条件 ①〜③ を本物で満たしたのは {c['real']} つ。月ごとの符号をでたらめに入れ替えると、平均 {_num(c['mean'], 3)} つが通り、"
             f"1 つ以上通る割合は {_num(c['any'] * 100, 1)}%、本物の数以上が通る割合は {_num(c['atleast'] * 100, 1)}%"),
            "- コストの前の差（年率）: " + "・".join(f"{key} {_pct(r[key]['gross'] * 12)}" for key in KEYS),
            "", "## 2. 参考（判定しない。ここから良いものを選んで作り直さない）", "",
            "### 2.1 ほかの帳（全銘柄の平均との差。年率・コストの前。同じ重みの決まり）", ""]
    out += [f"- {k}: {_pct(v * 12)}" for k, v in r["extras"].items()]
    out += ["", "### 2.2 1 回（2 日）あたりの「株 − 全銘柄の平均」（コストの前。平均／まん中）", ""]
    for key in KEYS:
        e = r["per_event"][key]
        out.append(f"- {key}: 選んだ決算 {_pct(e['chosen'][0], 2)}／{_pct(e['chosen'][1], 2)}・選ばなかった決算（比べる相手の残り）{_pct(e['others'][0], 2)}／{_pct(e['others'][1], 2)}" if e
                   else f"- {key}: 出さない")
    out += ["", f"### 2.3 コストを往復 {COST_LOW * 100:.2f}% としたときの差（年率。予行演習で測るコストの下限。判定は {COST * 100:.2f}% のまま）", "",
            "- " + "・".join(f"{key} {_pct(r[key]['low'] * 12)}" for key in KEYS),
            "", "## 3. データの数", "",
            "| 年 | 決算 | 数字のある決算 | P1 比べる相手 | P1 選ばれる | P2 比べる相手 | P2 選ばれる | P3 比べる相手 | P3 選ばれる |", "|---|---|---|---|---|---|---|---|---|"]
    out += [f"| {x.year} | {x.events:,} | {x.numbers:,} | {x.P1_pool:,} | {x.P1_chosen:,} | {x.P2_pool:,} | {x.P2_chosen:,} | {x.P3_pool:,} | {x.P3_chosen:,} |"
            for x in r["counts"].itertuples(index=False)]
    out += ["", "## 4. 決まり（docs/pre_earnings.md の要約）", "",
            "- 決算短信の発表が値段に入る最初の日 t0 の、前の営業日の引けで買い、次の営業日の引けで売る（2 日）。選ぶのに使うのは、t0−1 の 13:00 までの開示と、t0−2 の引けまでの値段",
            f"- その日に持つ株を等分。1 社は資金の {100 // CAP}% まで。コストは往復 {COST * 100:.2f}%。月ごとに、日ごとの差を足す",
            f"- P1: 過去 {HABIT_DAYS:,} 日の、通期の純利益の予想の変化率の平均（{HABIT_MIN} つ以上）。四半期の決算で、同じ日の上位 20%（5 社以上の日）。{START['P1'][:7]} から",
            f"- P2: 前の四半期の決算で進捗率の差が +{PROGRESS_UP:.2f} 以上・予想の変化が ±{KEEP * 100:.0f}% 未満・その後に修正なし、の会社を全部。{START['P2'][:7]} から",
            f"- P3: 同じ業種で {PEER_FAR}〜{PEER_NEAR} 営業日前に発表した {PEER_MIN} 社以上の、決算への 2 日の値動きの平均。同じ日の上位 20%（5 社以上の日）。{START['P3'][:7]} から",
            "- 選ばずに全部またぐ形（J7）の成績は、docs/earnings_premium.md。これからの記録を 2026-10-21 から付けている", ""]
    return "\n".join(out)
