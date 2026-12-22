"""リスクの点検の足した分（docs/risk_plan.md 8.5〜8.7。計算する前に決めたもの）。判定はしない・試した数に入れない。

8.5 下げの深さを「ありえた別の道」で見る: 円で見た S&P500 の月を、続いたかたまりごとに並べ替えた 20 年の道を 10,000 本。
8.6 金・米国債を混ぜた形と、ふれの大きさで分ける形の、円で見た下げ。
8.7 借りて 1.5 倍・2 倍に持った形の下げ（持つことは勧めない）。
値段は取りに行かない（./cfd stocks --fetch・./cfd wide --fetch・./cfd context が取ったものを読む）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import riskcheck as R
from .wide import base, w1, w7

# 8.5
SHARES = (0.5, 0.6, 0.7, 0.8, 1.0)             # 株の割合（残りは利息 0 の預金）
BLOCKS, MAIN = (12, 36, 60), 36                # かたまりの長さ（月）と、表 1 で使う長さ
YEARS, PATHS, SEED = 20, 10_000, 20261222
SHIFT = 0.02                                   # 「伸びが年 2 ポイント低かったら・高かったら」
SOURCES, SOURCE_BLOCK, SOURCE_PATHS = 200, 60, 1_000          # 幅の出し方: 材料の記録そのものを、60 か月のかたまりで 200 通り引き直す（道は 1,000 本ずつ）
REAL = "yearly"                                # 実際の道とくらべるときの戻し方（8.2 の ②。12 月末に必ず戻す）
# 8.6
GOLD_FILE = Path("context") / "yahoo" / "fut_gold.csv"         # data の下（./cfd context が取る金の先物）
START_GOLD, START_BOND = "2000-08", "2005-12"  # 表 1・表 2 の持ち始め（その月の終わり）
GOLD_LINK = 0.95                               # 金の先物と金の ETF の月の変化率の相関が、これに届かなければ金の形は出さない
VOL_WINDOW = 36                                # ふれの大きさを測る月の数
STEADY = "ふれの大きさで分ける形"
MIX_GOLD = (("株 70・預金 30", {"株": 0.7}), ("株 70・金 10・預金 20", {"株": 0.7, "金": 0.1}), ("株 70・金 20・預金 10", {"株": 0.7, "金": 0.2}),
            ("株 60・預金 40", {"株": 0.6}), ("株 60・金 10・預金 30", {"株": 0.6, "金": 0.1}), ("株 60・金 20・預金 20", {"株": 0.6, "金": 0.2}),
            ("株 100", {"株": 1.0}))
MIX_BOND = (("株 70・預金 30", {"株": 0.7}), ("株 70・米国債 10・預金 20", {"株": 0.7, "米国債": 0.1}), ("株 70・米国債 20・預金 10", {"株": 0.7, "米国債": 0.2}),
            ("株 70・金 10・米国債 10・預金 10", {"株": 0.7, "金": 0.1, "米国債": 0.1}), ("株 60・預金 40", {"株": 0.6}),
            ("株 60・米国債 10・預金 30", {"株": 0.6, "米国債": 0.1}), ("株 60・金 10・米国債 10・預金 20", {"株": 0.6, "金": 0.1, "米国債": 0.1}),
            (STEADY, None), ("株 100", {"株": 1.0}))
EPISODES = {"IT の株の下げ（2000-09〜2003-12）": ("2000-09", "2003-12"), "2008 年の前後（2007-06〜2009-12）": ("2007-06", "2009-12"),
            "2020 年": ("2020-01", "2020-12"), "2022 年": ("2022-01", "2022-12")}
# 8.7
TIMES = (1.0, 1.5, 2.0)                        # 倍率
SPREAD = 0.005                                 # 米国の 3 か月の金利に足す、借りる費用（年）
TRADING_DAYS = 252                             # 借りる費用を 1 日分に割る日の数
APART_MIN = 2.0                                # 重ならない 20 年が 2 つに届かない期間では、20 年持った回を数えない


# --------------------------------------------------------------------------- 8.5 ありえた別の道
def block_paths(r: np.ndarray, months: int, block: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """続いた block か月のかたまりをでたらめに選んでつないだ、n 本 × months か月の月の変化率。最後の月の次は、最初の月に続ける。"""
    r = np.asarray(r, dtype=float)
    k = -(-months // block)                                      # かたまりの数（切り上げ）
    starts = rng.integers(0, len(r), size=(n, k))
    where = (starts[:, :, None] + np.arange(block)) % len(r)
    return r[where.reshape(n, k * block)[:, :months]]


def share_paths(paths: np.ndarray, share: float, back: bool = True) -> np.ndarray:
    """株 share・残りは利息 0 の預金で持ち始めたときの、月末ごとの資産（始め 1）。12 か月ごとに share に戻す（back=False なら、1 度も戻さない）。"""
    stock = np.full(len(paths), float(share))
    cash = 1.0 - stock
    out = np.empty_like(paths)
    for t in range(paths.shape[1]):
        stock = stock * (1.0 + paths[:, t])
        total = stock + cash
        out[:, t] = total
        if back and t % 12 == 11:
            stock, cash = total * share, total * (1.0 - share)
    return out


def deepest(values: np.ndarray) -> np.ndarray:
    """道ごとの、いちばん深い下げ（山からの落ち込みの割合。始めの 1 も山に数える）。"""
    peak = np.maximum(np.maximum.accumulate(values, axis=1), 1.0)
    return (1.0 - values / peak).max(axis=1)


def other_ways(r: np.ndarray, block: int = MAIN, n: int | None = None, seed: int = SEED, shares=SHARES) -> dict:
    """株の割合ごとの、20 年の道のいちばん深い下げ（まん中 mid・悪いほうから 20 本に 1 本 bad）と、道の割合:
    高い所から 4 割・5 割以上減る over40・over50、始めの額の半分を割る half、1 度も戻さずに 5 割以上減る left、元本を割って終わる below。"""
    paths = block_paths(r, 12 * YEARS, block, PATHS if n is None else n, np.random.default_rng(seed))
    out = {}
    for s in shares:
        v = share_paths(paths, s)
        d = deepest(v)
        out[s] = {"mid": float(np.median(d)), "bad": float(np.quantile(d, 0.95)), "over40": float((d >= 0.4).mean()),
                  "over50": float((d >= 0.5).mean()), "half": float((v.min(axis=1) < 0.5).mean()),
                  "left": float((deepest(share_paths(paths, s, back=False)) >= 0.5).mean()), "below": float((v[:, -1] < 1.0 - 1e-12).mean())}
    return out


def edges(x) -> tuple[float, float]:
    """小さいほうから 20 分の 1 番目と、大きいほうから 20 分の 1 番目（200 個なら、10 番目ずつ）。"""
    x = np.sort(np.asarray(x))
    k = len(x) // 20
    return x[k - 1].item(), x[-k].item()


def band(r: np.ndarray, shares=SHARES, sources: int | None = None, n: int | None = None, seed: int = SEED) -> dict:
    """「5 割以上減る道の割合」の幅: 材料の記録そのものを、続いたかたまりで引き直してから、同じ計算をしたときの edges。"""
    r = np.asarray(r, dtype=float)
    rng = np.random.default_rng(seed)
    got = {s: [] for s in shares}
    for _ in range(SOURCES if sources is None else sources):
        paths = block_paths(block_paths(r, len(r), SOURCE_BLOCK, 1, rng)[0], 12 * YEARS, MAIN, SOURCE_PATHS if n is None else n, rng)
        for s in shares:
            got[s].append(float((deepest(share_paths(paths, s)) >= 0.5).mean()))
    return {s: edges(x) for s, x in got.items()}


# --------------------------------------------------------------------------- 8.6 混ぜた形
def mix_value(r: pd.DataFrame, start: pd.Timestamp, weights) -> tuple[pd.Series, list[dict]]:
    """r（資産ごとの月の変化率）を weights(決める日) の割合で持ち、12 月末ごとに決め直す。残りは利息 0 の預金。

    戻り値: 始め（start。値 1）からの月末の値と、決めた割合の並び。
    """
    held = [weights(start)]
    part = {k: held[0][k] for k in held[0]}
    cash = 1.0 - sum(part.values())
    values = [1.0]
    for when, row in r.iterrows():
        part = {k: x * (1.0 + row[k]) for k, x in part.items()}
        total = cash + sum(part.values())
        values.append(total)
        if when.month == 12 and when != r.index[-1]:
            held.append(weights(when))
            part = {k: total * w for k, w in held[-1].items()}
            cash = total * (1.0 - sum(held[-1].values()))
    return pd.Series(values, index=[start, *r.index]), held


def worst_fall(v: pd.Series) -> dict:
    """いちばん深い下げと、その山の月・底の月。"""
    peak = v.cummax()
    dd = 1.0 - v / peak
    trough = dd.idxmax()
    return {"depth": float(dd.max()), "peak": v[:trough].idxmax(), "trough": trough}


def episode(v: pd.Series, start: str, end: str) -> float:
    """start〜end（月）の中の、山からの落ち込み。始まりの前の月末の値も山に数える。その値が無ければ NaN。"""
    first, last = pd.Period(start, "M"), pd.Period(end, "M")
    per = v.index.to_period("M")
    x = v[(per >= first - 1) & (per <= last)]
    if x.empty or x.index[0].to_period("M") != first - 1:
        return float("nan")
    return float((1.0 - x / x.cummax()).max())


def inverse_vol(r: pd.DataFrame, when: pd.Timestamp, window: int = VOL_WINDOW) -> dict:
    """when までの window か月の月の変化率の標準偏差の、逆数に比例した割合（合わせて 1）。"""
    past = r[r.index <= when].tail(window)
    if len(past) < window:
        raise base.NotReady(f"ふれの大きさを測る月が {window} に届かない（{len(past)} か月）")
    inv = 1.0 / past.std(ddof=1)
    return {k: float(x) for k, x in (inv / inv.sum()).items()}


# --------------------------------------------------------------------------- 8.7 借りて大きく持つ
def lever(daily: pd.Series, k: float, yearly_cost) -> pd.Series:
    """毎日 k 倍に合わせ直したときの値（始め 1）。借りた k − 1 倍分に、年 yearly_cost（割合。日ごとの系列でもよい）の費用。0 を割れば 0 のまま。"""
    r = daily.pct_change()
    cost = yearly_cost.reindex(daily.index) if isinstance(yearly_cost, pd.Series) else yearly_cost
    g = 1.0 + k * r - (k - 1.0) * cost / TRADING_DAYS
    g.iloc[0] = 1.0
    return g.clip(lower=0.0).cumprod()


def years_to_recover(v: pd.Series) -> float | None:
    """いちばん深い下げの、山の高さに戻るまでの年数。戻っていなければ None。"""
    w = worst_fall(v)
    after = v[w["trough"]:]
    back = after[after >= v[w["peak"]]]
    if back.empty:
        return None
    return ((back.index[0].year - w["peak"].year) * 12 + back.index[0].month - w["peak"].month) / 12


# --------------------------------------------------------------------------- 手元のファイルから
def read_gold(data) -> pd.Series:
    """金の先物の日ごとの終値（ドル）。無い・形が違うなら NotReady（取りに行かない）。"""
    p = Path(data) / GOLD_FILE
    if not p.exists():
        raise base.NotReady(f"{p} が無い（./cfd context）")
    try:
        t = pd.read_csv(p, usecols=["date", "close"]).dropna()
        c = pd.Series(t["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(pd.to_datetime(t["date"]))).sort_index()
    except Exception as e:
        raise base.NotReady(f"{p} を読めない（{type(e).__name__}）") from e
    if c.empty or not c.index.is_unique or (c <= 0).any():
        raise base.NotReady(f"{p} が空・同じ日が 2 回ある・0 以下の値がある、のどれか")
    return c


def _yen_changes(prices: dict[str, pd.Series], usdjpy: pd.Series) -> pd.DataFrame:
    """ドルの日ごとの値段 → 円で見た月の変化率（資産ごとの列。どれかが無い月は NaN のまま）。"""
    return pd.DataFrame({k: R.in_yen(R.month_ends(p), usdjpy).pct_change() for k, p in prices.items()})


def _real(m: pd.Series) -> dict:
    """実際の道: 20 年の回（1 年ずつずらす。12 月末に必ず戻す）の、いちばん深い下げのまん中・最悪と、5 割以上減った回の割合。"""
    out = {}
    for s in SHARES:
        w = R.windows(m, s, REAL)["max_dd"]
        out[s] = {"n": len(w), "mid": float(w.median()), "worst": float(w.max()), "over50": float((w >= 0.5).mean())} if len(w) else {"n": 0}
    return out


def _ways_part(data) -> dict:
    """8.5 の 3 つの表。"""
    usdjpy = R.read_usdjpy(data)[R.YEN_SINCE:]
    m = R.in_yen(R.month_ends(R.read_index(data, R.STOCK)[R.INDEXES[R.STOCK][1]:]), usdjpy)
    r = m.pct_change().dropna()
    if len(r) < 12 * YEARS:
        raise base.NotReady(f"円で見た S&P500 の月が、{YEARS} 年ぶんに届かない（{len(r)} か月）")
    x = r.to_numpy()

    def over50(t: dict) -> dict:
        return {s: row["over50"] for s, row in t.items()}

    main = other_ways(x)
    over = {b: over50(main if b == MAIN else other_ways(x, block=b)) for b in BLOCKS}
    over["lower"], over["higher"] = over50(other_ways(x - SHIFT / 12)), over50(other_ways(x + SHIFT / 12))
    nikkei = None
    try:
        nk = R.month_ends(R.read_index(data, "^N225")[R.INDEXES["^N225"][1]:])
        over["nikkei"], nikkei = over50(other_ways(nk.pct_change().dropna().to_numpy())), _real(nk)
    except base.NotReady:
        over["nikkei"] = {s: float("nan") for s in SHARES}
    over["left"] = {s: t["left"] for s, t in main.items()}
    return {"start": r.index[0], "end": r.index[-1], "main": main, "band": band(x), "others": over, "real": _real(m), "nikkei": nikkei}


def _mix_table(key: str, r: pd.DataFrame, start: str, forms) -> dict:
    """形ごとの、いちばん深い下げ・時期ごとの下げ・1 年のふれ・年率（参考）。start の月の終わりから。"""
    first = pd.Period(start, "M").to_timestamp(how="end").normalize()
    use = sorted({k for _, w in forms if w for k in w} | (set(r.columns) if any(w is None for _, w in forms) else set()))
    have = r[use].dropna()
    held = have[have.index > first]
    if len(held) < 12 or held.index[0] != base.month_end(first + pd.DateOffset(days=1)) or len(held) != len(pd.period_range(held.index[0], held.index[-1], freq="M")):
        raise base.NotReady(f"{start} の終わりから続けて数えられる月が無い（{'・'.join(use)}）")
    rows, steady = {}, None
    for name, w in forms:
        v, parts = mix_value(held, first, (lambda when, w=w: w) if w is not None else (lambda when: inverse_vol(have, when)))
        change = v.pct_change().dropna()
        rows[name] = {**worst_fall(v), "episodes": {k: episode(v, *span) for k, span in EPISODES.items()}, "sd": float(change.std(ddof=1) * np.sqrt(12)),
                      "annual": float(v.iloc[-1] ** (12 / len(held)) - 1.0)}
        if w is None:
            steady = {k: float(np.mean([p[k] for p in parts])) for k in parts[0]}
    return {"key": key, "start": first, "end": held.index[-1], "rows": rows, "weights": steady}


def _gold_check(gold: pd.Series, fund: pd.Series) -> dict:
    """金の先物の値が、金の ETF とずれていないか: 相関・年率の差・月の変化率の差がいちばん大きい月と、ETF が始まる前の、いちばん大きい月と小さい月（目で見る分）。"""
    g, f = R.month_ends(gold).pct_change().dropna(), R.month_ends(fund).pct_change().dropna()
    both = pd.concat([g, f], axis=1, join="inner").dropna()
    if len(both) < 24:
        raise base.NotReady(f"金の先物と金の ETF の、重なる月が 24 に届かない（{len(both)} か月）")
    apart = both.iloc[:, 0] - both.iloc[:, 1]
    yearly = (1.0 + both).prod() ** (12 / len(both)) - 1.0
    early = g[g.index < both.index[0] - pd.DateOffset(months=1)]                     # ETF の 1 か月目は、月の途中からなので変化率が無い
    most = apart.abs().idxmax()
    return {"link": float(both.iloc[:, 0].corr(both.iloc[:, 1])), "gap": float(yearly.iloc[0] - yearly.iloc[1]), "most": (most, float(apart[most])),
            "high": (early.idxmax(), float(early.max())) if len(early) else None, "low": (early.idxmin(), float(early.min())) if len(early) else None}


def _mixes_part(data) -> tuple[list[dict], dict | None, dict]:
    """8.6 の 2 つの表と、金の点検。金の先物が使えなければ、金の入る形を抜いて、理由を返す。"""
    usdjpy = R.read_usdjpy(data)
    etf = w1._load(Path(data))
    prices, skipped, check = {"株": etf["SPY"].dropna(), "米国債": etf["IEF"].dropna()}, {}, None
    try:
        gold = read_gold(data)
        check = _gold_check(gold, etf["GLD"].dropna())
        if not check["link"] >= GOLD_LINK:
            raise base.NotReady(f"金の先物と金の ETF の月の変化率の相関が {check['link']:.2f} で、{GOLD_LINK} に届かない")
        prices["金"] = gold
    except base.NotReady as e:
        skipped["金を混ぜた形"] = str(e)
    r = _yen_changes(prices, usdjpy)
    tables = []
    if "金" in prices:
        tables.append(_mix_table("gold", r[["株", "金"]], START_GOLD, MIX_GOLD))
    forms = tuple((n, w) for n, w in MIX_BOND if "金" in prices or (w is not None and "金" not in w))
    tables.append(_mix_table("bond", r, START_BOND, forms))
    return tables, check, skipped


def _lever_block(name: str, daily: pd.Series, usdjpy: pd.Series | None, cost) -> dict:
    """倍率ごとの、いちばん深い下げ・元に戻るまでの年数・20 年持って元本を割った割合（重ならない 20 年が 2 つに届かない期間では、数えない）。"""
    rows, span, apart = {}, None, None
    for k in TIMES:
        m = R.month_ends(lever(daily, k, cost))
        v = R.in_yen(m, usdjpy) if usdjpy is not None else m
        apart = (len(v) - 1) / (12 * YEARS)
        rows[k] = {**worst_fall(v), "years": years_to_recover(v), "short": R.shortfall(R.lump(v, YEARS)) if apart >= APART_MIN else None}
        span = (v.index[0], v.index[-1])
    return {"name": name, "start": span[0], "end": span[1], "rows": rows, "apart": apart if apart >= APART_MIN else None}


def _lever_part(data) -> tuple[list[dict], dict]:
    """8.7 の 4 つのかたまり。"""
    blocks, skipped = [], {}

    def add(name, make):
        try:
            blocks.append(_lever_block(name, *make()))
        except base.NotReady as e:
            skipped[name] = str(e)

    def cost_for(idx: pd.DatetimeIndex) -> pd.Series:
        rate = w7._rate_month(w7._read(Path(data), w7.US))                      # 年率 %。月末の日付
        by_month = pd.Series(rate.to_numpy(), index=rate.index.to_period("M"))
        got = by_month.reindex(idx.to_period("M")).ffill()
        if got.isna().any():
            raise base.NotReady(f"米国の 3 か月の金利が、{idx[got.isna().to_numpy()][0]:%Y-%m} に無い")
        return pd.Series(got.to_numpy() / 100 + SPREAD, index=idx)

    def spy():
        c = w1._load(Path(data))["SPY"].dropna()
        return c, R.read_usdjpy(data), cost_for(c.index)

    def spx(since):
        c = R.read_index(data, R.STOCK)[since:]
        return c, R.read_usdjpy(data)[R.YEN_SINCE:], cost_for(c.index)

    add("① 配当込みの米国株", spy)
    add("② 配当なしの S&P500（① と同じ期間）", lambda: spx(w1._load(Path(data))["SPY"].dropna().index[0]))
    add("③ 配当なしの S&P500", lambda: spx(R.YEN_SINCE))
    add("④ 日経平均", lambda: (R.read_index(data, "^N225")[R.INDEXES["^N225"][1]:], None, 0.0))
    return blocks, skipped


def run(data) -> dict:
    """8.5〜8.7 を計算する。ファイルの無い部分は、理由だけ返して先へ進む。"""
    out: dict = {"ways": None, "mixes": [], "gold": None, "lever": [], "skipped": {}}
    try:
        out["ways"] = _ways_part(data)
    except base.NotReady as e:
        out["skipped"]["ありえた別の道"] = str(e)
    try:
        out["mixes"], out["gold"], more = _mixes_part(data)
        out["skipped"].update(more)
    except base.NotReady as e:
        out["skipped"]["金・米国債を混ぜた形"] = str(e)
    out["lever"], more = _lever_part(data)
    out["skipped"].update(more)
    return out


# --------------------------------------------------------------------------- 報告
def _ways(x: float) -> str:
    """道の割合。0 ではないのに四捨五入で 0% になるときは「1% 未満」。"""
    if np.isfinite(x) and 0 < x < 0.005:
        return "1% 未満"
    return R._pct(x)


def _when(w: dict) -> str:
    return f"{R._pct(w['depth'])}（{w['peak']:%Y-%m} → {w['trough']:%Y-%m}）" if w["depth"] > 0 else "下げなし"


def _span(lo_hi) -> str:
    lo, hi = lo_hi
    return f"{_ways(lo)}〜{_ways(hi)}"


def _signed(x: float, digits: int = 1) -> str:
    return f"{x * 100:+.{digits}f}".replace("-", "−")


def report_lines(res: dict) -> list[str]:
    """報告の 4〜6 章（1〜3 章は cfdbot/riskcheck.py）。読むときの注意は docs/risk_plan.md 8.5〜8.7 と同じ。"""
    skipped = dict(res["skipped"])

    def why(*names) -> list[str]:
        return [f"- {n}: 数えられなかった（{skipped.pop(n)}）" for n in names if n in skipped]

    L = ["## 4. 下げの深さを「ありえた別の道」で見る", ""]
    w = res["ways"]
    if w:
        L += [f"円で見た S&P500（{w['start']:%Y-%m}〜{w['end']:%Y-%m}。配当なし）の月を、続いた {MAIN} か月のかたまりごとに並べ替えて、{YEARS} 年の道を {PATHS:,} 本作った。"
              "残りは円の預金（利息 0）で、12 か月ごとに決めた割合に戻す。**出る割合は、過去の月を並べ替えた道の中での割合で、これから起きる確率ではない。**", "",
              f"| 株の割合 | 実際の道（{YEARS} 年の回）のまん中 | 実際の道の最悪 | 並べ替えた道のまん中 | 悪いほうから 20 本に 1 本の道 | 全体が 4 割以上減る道 | **全体が 5 割以上減る道**（材料の記録しだいで動く幅） "
              f"| 途中で、始めの額の半分を割った道 | {YEARS} 年後に元本を割っている道 |", "|---|---|---|---|---|---|---|---|---|"]
        for s, t in w["main"].items():
            real = w["real"][s]
            L.append(f"| 株 {R._pct(s)} | {R._pct(real.get('mid'))} | {R._pct(real.get('worst'))} | {R._pct(t['mid'])} | {R._pct(t['bad'])} | {_ways(t['over40'])} "
                     f"| **{_ways(t['over50'])}**（{_span(w['band'][s])}） | {_ways(t['half'])} | {_ways(t['below'])} |")
        o = w["others"]
        L += ["", "**見方を変えたときの「全体が 5 割以上減る道」の割合**", "",
              "| 株の割合 | " + " | ".join(f"かたまり {b} か月" for b in BLOCKS)
              + " | 株の値上がりが、過去よりさらに年 2 ポイント低かったら | 年 2 ポイント高かったら（配当を入れた場合の、控えめの目安） | 株が、日経平均のようだったら | 1 度も戻さなかったら |", "|---|---|---|---|---|---|---|---|"]
        L += [f"| 株 {R._pct(s)} | " + " | ".join(_ways(o[k][s]) for k in (*BLOCKS, "lower", "higher", "nikkei", "left")) + " |" for s in SHARES]
        if w["nikkei"]:
            n = max(x["n"] for x in w["nikkei"].values())
            L += ["", f"**日経平均の、実際の道**（1965 年から。配当なし。{YEARS} 年の回を 1 年ずつずらした {n} 回。毎年 12 月末に戻す）", "",
                  "| 株の割合 | いちばん深い下げのまん中 | いちばん深い下げの最悪 | 5 割以上減った回 |", "|---|---|---|---|"]
            L += [f"| 株 {R._pct(s)} | {R._pct(x.get('mid'))} | {R._pct(x.get('worst'))} | {_ways(x.get('over50', float('nan')))} |" for s, x in w["nikkei"].items()]
            L += ["", "（並べ替えると、1990 年からの長く続いた下げは切れてしまうので、上の表の「日経平均のようだったら」は小さめに出る。この表のほうを見る）"]
        L += ["", "- 「5 割以上減る」は、それまでのいちばん高い所からの減り方。入れたお金が半分になる、という意味ではない（それは「始めの額の半分を割った道」の列）",
              "- 幅は、材料の記録そのものを引き直したときに、20 回に 18 回が入る範囲。大きな下げは 3〜4 回しか記録に無いので、とても広い。かたまりの長さを変えた 3 つの数字が近くても、確かだという意味ではない",
              "- 実際の道とくらべるときは、まん中どうしで見る（最悪は、いちばん悪かった 1 回）",
              "- 道の材料は、過去に実際にあった月だけ。それより悪い月は出てこない。月の途中の下げも入っていない。だから、0% と出ても「起きない」という意味ではない",
              "- 配当を入れていないので、5 割以上減る道と、元本を割っている道は、だいぶ多めに出る",
              "- NISA の中の株は、売って戻さない決まり。新しく入れるお金が止まった後は、「1 度も戻さなかったら」に近づく",
              "- 米国株は、過去 50 年にうまくいった国の株。先も同じとは限らない",
              "- **この表だけを理由に、株の割合の目安（7 割まで）を上げない。** 下げるかどうかを考える材料にする", ""]
    L += why("ありえた別の道") + ([""] if not w else [])
    L += ["## 5. 金・米国債を混ぜた形", ""]
    if res["mixes"]:
        L += ["円で見た数字（為替の守りなし）。株と米国債は配当・利息込み。毎年 12 月末に、決めた割合に戻す。**見るのは下げ。年率は参考**（どれが儲かるかを選ぶ表ではない）。"
              "**金や米国債を買う・持っている株や預金を替える、の勧めではない。** ここの「預金」は、生活費として手を付けない分を除いた、長く持つお金の中の預金。", ""]
    for t in res["mixes"]:
        spans = [k for k in EPISODES if any(np.isfinite(x["episodes"][k]) for x in t["rows"].values())]
        L += [f"### {t['start']:%Y-%m} の終わりから {t['end']:%Y-%m} まで", "",
              "| 形 | いちばん深い下げ（山の月 → 底の月） | " + " | ".join(spans) + " | 1 年のふれ | 年率（参考） |", "|---|---|" + "---|" * (len(spans) + 2)]
        L += [f"| {n} | {_when(x)} | " + " | ".join(R._pct(x["episodes"][k]) for k in spans) + f" | {R._pct(x['sd'])} | {R._pct(x['annual'], 1)} |"
              for n, x in t["rows"].items()]
        if t["weights"]:
            L += ["", f"- {STEADY}: 平均の割合は、" + "・".join(f"{k} {R._pct(v)}" for k, v in t["weights"].items()) + "（預金なし）"]
        L += [""]
    L += why("金を混ぜた形", "金・米国債を混ぜた形")
    if res["mixes"]:
        g = res["gold"]
        if g:
            L += [f"- 金の先物の点検（金の ETF とくらべて。目で見るだけ）: 月の動きの相関 {g['link']:.3f}・年率の差 {_signed(g['gap'])} ポイント・差がいちばん大きい月 {g['most'][0]:%Y-%m}（{_signed(g['most'][1])} ポイント）"
                  + (f"。くらべられない時期の、いちばん上げた月 {g['high'][0]:%Y-%m}（{_signed(g['high'][1])}%）・いちばん下げた月 {g['low'][0]:%Y-%m}（{_signed(g['low'][1])}%）" if g["high"] else "")]
        L += ["- 大きな下げは 3〜4 回しか入っていない。形どうしの下げの差が 5 ポイントより小さければ、差とは読まない",
              "- 金がとても大きく値上がりし、円も安くなった期間なので、年率も、下げの浅さも、先の目安にならない",
              "- 預金を金や米国債に替えるほど、外貨の割合が増えて、円高に弱くなる。2022 年は円が大きく安くなった年なので、株と債券が一緒に下がった分が、円では小さく見える",
              "- 1〜4 章の表は配当なし、この章は配当込みなので、数字をそのままくらべない。投資信託の費用と税は入れていない", ""]
    L += ["## 6. 借りて大きく持った形の下げ（**持つことは勧めない**）", ""]
    if res["lever"]:
        L += ["お金の全部を、その形で持った場合（預金は混ぜない）。毎日、決めた倍率に合わせ直す（レバレッジ型の投資信託と同じ形）。倍率をかけるのはドルで見た株の動きだけで、為替は 1 倍のまま。"
              "借りる分の費用は、米国の 3 か月の金利 ＋ 年 0.5%。投資信託の手数料と税は入れていない。", "",
              f"| 株 | 倍率 | いちばん深い下げ（山の月 → 底の月） | 山の月から、その高さに戻るまで | {YEARS} 年持って元本を割った回 |", "|---|---|---|---|---|"]
        for b in res["lever"]:
            for k, x in b["rows"].items():
                back = "まだ戻っていない" if x["years"] is None else f"{x['years']:.1f} 年"
                s = x["short"]
                share = "数えない" if not s else f"{R._share(s)}（{s['n']} 回。{b['apart']:.1f} 個分）"
                L.append(f"| {b['name']} {b['start']:%Y-%m}〜{b['end']:%Y-%m} | {k:g} 倍 | {_when(x)} | {back} | {share} |")
        L += ["", "- ①〜③ は、円で見た数字。② は、① とくらべて、配当の大きさを見る行。④ は、配当なしの分は厳しめ、借りる費用を 0 と置いた分は甘めの数字",
              f"- 右の列: 始める月を 1 か月ずつずらして、まとめて買った回。「個分」は、重ならない {YEARS} 年がいくつ分か。①② は 2 つに届かない（どの回も 2013 年以降に終わる）ので、数えない",
              f"- ③④ も、重ならない {YEARS} 年は 3 つほどしか無い。0% と出ても「起きない」という意味ではない",
              "- 日ごとに倍率を合わせ直す形は、上げ下げをくり返すだけで減っていく。長く持つほど、「指数の 2 倍」からずれる",
              "- 配当なしの行では、抜けた配当が倍率のぶん大きく効くので、伸びは小さめに、元本を割った割合と戻るまでの年数は悪めに出る",
              "- 実際の 2 倍の商品は、為替の扱いも費用も、商品ごとに違う", ""]
    L += why(*list(skipped))
    return [*L, ""] if L[-1] else L
