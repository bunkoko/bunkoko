"""計算の前の点検と、止める線（docs/jquants_added.md 5 章）。出すのは数と名前だけで、値動きの成績は、どこにも出さない。

⚠ は、番号を止める印（右はしの番号だけを止めて、指令役が見るまで計算しない。ほかの番号は、進めてよい）。
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import pandas as pd

from .. import fins_events as F
from . import book as B
from . import bundle as U
from . import checks_extra as X
from . import company as C
from . import funds, learn, news, news_extra, picks, picks_extra
from . import ready as A
from . import world as W
from .found import Found
from .found import low as _low
from .found import pct as _pct
from .found import year_of
from .found import years as _years
from .funds import Switch
from .judge import LEAST, LEAST_YEARS, NAMES, yearly
from .picks import Plan
from .prices import GAP
from .ready import FUND, NIKKEI, Ready
from .world import ALL, SMALL, World

PLANS: dict[int, Callable[[World], Plan | Switch]] = {**picks.PLANS, **news.PLANS, **picks_extra.PLANS, **news_extra.PLANS, **funds.PLANS, 39: learn.counted}

# 止める線（数を見る前に決めた。5 章の表）と、止める番号
NEED_CAP = (1, 2, 4, 5, 6, 9, 12, 14, 18, 20, 38, 39)                             # 時価総額を使うもの
NEED_SHARES = (*range(1, 10), 12, 14, 18, 20, 26, 33, 38, 39)                     # 純資産か株の数を使うもの
NEED_DIVIDENDS = tuple(n for n in NAMES if n not in (29, 37))                     # 配当込みで数えるもの
NEED_SECTORS = (2, 4, 5, 6, 7, 8, 9, 18, 24, 33, 38, 39)                          # 金融を除くもの・業種で分けるもの
CAP_LEAST, FILL_LEAST, DIVIDEND_LEAST, LOST_MOST = 0.95, 0.90, 0.90, 0.10
SPLITS = (1.5, 2, 3, 4, 5, 10, 20, 25, 100)                                          # よくある分割の比（配当の額のちがいが、分割の直しのせいかを見分ける）
UNIT = (0.1, 10)                                                                   # まん中の会社の、純資産 ÷ 時価総額。この外なら、どちらかの単位（円か、百万円か）を取り違えている
FUND_USERS = {FUND: tuple(NAMES), NIKKEI: (37,)}                                      # 1306 は、29 と、全部の番号の参考の列（ふつうの指数との差）が使う
OTHERS_MOST = 10                                                                  # 業種が「その他」の会社が、1 つの一覧でこれより多ければ、業種が抜けているのかもしれない
NEAR_CAP, FAR_CAP, NEAR_AMOUNT, NEAR_DAYS = 0.10, 0.30, 0.02, 5
DEEP = 0.3 - 1e-9                                                                 # 予想の、大きな引き下げ（半年分の数字を、通期の欄に書いたものを見つけるため）
BY_NOTES = {10: ("3 倍以上の引き上げ（0 円からを除く）", "引き上げの 5% を超える", lambda x: x > 0.05),
            16: ("組を作れた権利の月", "権利の月の半分に届かない", lambda x: x < 0.5),
            34: ("印の後の 120 営業日のうちに、上場をやめた", "印の半分に届かない", lambda x: x < 0.5)}
# 株の数が決められないと、仲間から外れる番号の、対象の会社（1.2 と 2 章）
TARGETS = {1: (SMALL, {}), 2: (ALL, {"finance": False}), 9: (SMALL, {"finance": False}), 12: (SMALL, {}), 14: (SMALL, {}), 18: (SMALL, {}), 20: (SMALL, {"median": 1e7}),
           38: (ALL, {"finance": False}), 39: (ALL, {"finance": False}), **X.TARGETS}
FETCH = "./cfd jquants added --fetch"
FINANCE_NAMES = {"7050": "銀行", "7100": "証券", "7150": "保険", "7200": "その他金融"}
SECTORS = ("0050", "1050", "2050", "3050", "3100", "3150", "3200", "3250", "3300", "3350", "3400", "3450", "3500", "3550", "3600", "3650", "3700", "3750", "3800", "4050",
           "5050", "5100", "5150", "5200", "5250", "6050", "6100", *FINANCE_NAMES, "8050", "9050", str(W.OTHERS))      # 33 業種と、「その他」


# --------------------------------------------------------------------------- 決算短信の、埋まっている割合
def filled(w: World) -> pd.DataFrame:
    """年ごとの、決算短信の数と、項目ごとの、空でない割合。予想は、その書類が決める期（本決算なら次の期）のもの。"""
    d = w.company.docs
    kind, last = d["kind"], d["kind"] == C.ANNUAL
    pick = lambda main, first: np.where(last, d[first], d[main])
    on = (kind >= 1) & (kind <= C.ANNUAL)
    year = d["day"].clip(0).astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970
    items = {"純資産": (d["eq"], on), "総資産": (d["ta"], on), "株の数": (d["sh"], on), "自分の株": (d["tr"], on), "予想の純利益": (pick("f_np", "n_np"), on),
             "予想の営業利益": (pick("f_op", "n_op"), on), "予想の配当": (pick("f_div", "n_div"), on), "配当の実績": (d["div"], last),
             "営業の現金の流れ": (d["cfo"], last), "半年分の予想": (pick("h_np", "n_half"), last | (kind == 1))}
    out = {"決算短信": pd.Series(on).groupby(year).sum()}
    for name, (x, among) in items.items():
        out[name] = pd.Series(np.where(among, np.isfinite(x), np.nan)).groupby(year).mean()
    t = pd.DataFrame(out).reindex(range(w.index[0].year, w.index[-1].year + 1))    # 日足のある年だけ
    return t.assign(決算短信=t["決算短信"].fillna(0).astype(int))                      # 1 件も無い年は 0


def say_filled(w: World, out: Found) -> None:
    t = filled(w)
    out.say("- 決算短信の数（訂正も入れて）: " + _years(t["決算短信"]))
    none = t.index[t["決算短信"] == 0]
    if len(none):
        out.stop(NEED_DIVIDENDS, f"決算短信が 1 件も無い年がある: {'・'.join(map(str, none))}")
    for name in t.columns[1:]:
        out.say(f"- {name}の、埋まっている割合: " + (_years(t[name].dropna(), _pct) or "決算短信が無い"))
    low = [f"{name}（{_low(t[name], FILL_LEAST)}）" for name in ("純資産", "株の数") if (t[name] < FILL_LEAST).any()]
    if low:
        out.stop(NEED_SHARES, f"決算短信の、埋まっている割合が {FILL_LEAST:.0%} に届かない年がある: {'・'.join(low)}")


# --------------------------------------------------------------------------- 対象の会社
def targets(w: World) -> pd.Series:
    """年ごとの、対象の会社（大きい会社も）の数。月の終わりの平均（60 営業日に足りない、始めの月は見ない）。"""
    ends = [s for s in w.ends(str(w.index[0])[:7]) if s + 1 >= W.WINDOW]
    return pd.Series([int(w.target(s + 1, ALL).sum()) for s in ends], index=[w.index[s].year for s in ends], dtype=float).groupby(level=0).mean()


def say_targets(w: World, out: Found) -> None:
    t = targets(w)
    if len(t):
        out.say("- 対象の会社（大きい会社も）の数（月の終わりの平均）: " + _years(t))
    if (t == 0).any():
        out.stop(NEED_DIVIDENDS, f"対象の会社が 1 社もいない年がある: {'・'.join(map(str, t.index[t == 0]))}")


# --------------------------------------------------------------------------- 予想と金額の、読み方の確かめ（見るだけ。止めるのは、単位のちがいだけ）
def _since(w: World) -> int:
    """日足の始まりの日（1970-01-01 からの日数）。これより前の開示は、見るだけの行で数えない。"""
    return (w.index[0] - pd.Timestamp(0)).days


def say_revisions(w: World, out: Found) -> None:
    """業績予想の修正に、何が書いてあるか（期の種類ごと・単体の会社の、数字のある欄）と、変化率を出せた数（S-E1 の予行の数と見くらべる）。"""
    d, e = w.company.docs, w.company.events
    fix, any_of = (d["kind"] == C.REVISION) & (d["day"] >= _since(w)), lambda cols: np.logical_or.reduce([np.isfinite(d[c]) for c in cols])
    says = np.select([np.isfinite(d["f_np"]), any_of(C.FULL), any_of(C.HALF)], [0, 1, 2], default=3)
    kinds = pd.crosstab(d["per_type"][fix], says[fix]).reindex(columns=range(4), fill_value=0)
    out.say("- 業績予想の修正の中身（期の種類ごと。通期の純利益がある／通期のほかの数字だけ／半年分だけ／利益の予想が無い）: "
            + ("・".join(f"{k or '空'} " + "／".join(f"{x:,}" for x in row) for k, row in zip(kinds.index, kinds.to_numpy(), strict=True)) or "無い"))
    rate, kind, day = e["rev"].where(e["day"] >= _since(w)).to_numpy(dtype=float), e["kind"].to_numpy(), e["doc"].to_numpy()
    odd = fix & (d["per_type"] == "2Q") & np.isfinite(d["f_np"]) & ~any_of(C.HALF)
    deep = lambda on: _pct((rate[on & np.isfinite(rate)] <= -DEEP).mean()) if (on & np.isfinite(rate)).any() else "無い"
    out.say(f"- 第 2 四半期の種類の修正のうち、通期の純利益があり、半年分の欄が全部空のもの: {odd.sum():,}" + (
        f"・3 割以上の引き下げの割合 {deep(odd[day])}（ほかの修正は {deep((kind == C.REVISION) & ~odd[day])}。半年分の数字を、通期の欄に書いたものが混じっていれば、ずっと高くなる）" if odd.any() else ""))
    own = fix & (d["firm"] == C.SINGLE) & (d["main"] | d["own"])
    where = pd.crosstab(year_of(d["day"][own]), np.select([d["main"] & d["own"], d["main"]], [2, 0], default=1)[own]).reindex(columns=range(3), fill_value=0)
    out.say("- 単体の会社の業績予想の修正の、数字のある欄（連結の欄だけ／単体の欄だけ／両方）: "
            + ("・".join(f"{y} {a:,}／{b:,}／{c:,}" for y, a, b, c in where.itertuples()) or "無い"))
    out.say("- 純利益の予想の変化率を出せた開示と、そのうち 5% 以上の引き上げ: " + "・".join(
        f"{name} {(np.isfinite(rate) & on).sum():,}／{((rate >= F.UP) & on).sum():,}"
        for name, on in (("本決算", kind == C.ANNUAL), ("期の途中の短信", (kind >= 1) & (kind < C.ANNUAL)), ("業績予想の修正", kind == C.REVISION))))


def amounts(w: World) -> pd.DataFrame:
    """毎年 6 月の終わりの、対象の会社（大きい会社も）のまん中の、財産・予想の金額 ÷ 時価総額と、配当の利回り。"""
    rows = {}
    for s in w.ends(str(w.index[0])[:7], months=(6,)):
        on, v = w.target(s + 1, ALL), w.company.as_of(s).v
        got = {f"{name} ÷ 時価総額": picks.over(v[k], v["cap"]) for name, k in (("純資産", "eq"), ("負債", "debt"), ("予想の純利益", "f_np"))} | {"予想の配当 ÷ 株価": v["div_yield"]}
        if on.any():
            rows[w.index[s].year] = {k: pd.Series(x[on]).median() for k, x in got.items()}
    return pd.DataFrame(rows).T


def say_amounts(w: World, out: Found) -> None:
    t = amounts(w)
    if not len(t):
        return
    out.say(f"- 6 月の終わりの、まん中の会社の数字（単位の確かめ。{'／'.join(t.columns)}）: " + "・".join(f"{y} " + "／".join(f"{x:.3g}" for x in row) for y, row in zip(t.index, t.to_numpy(), strict=True)))
    bad = t.index[~t.iloc[:, 0].between(*UNIT)]
    if len(bad):
        out.stop(NEED_CAP, f"まん中の会社の{t.columns[0]}が、{UNIT[0]}〜{UNIT[1]} の外にある年がある（金額の単位のちがい？）: {'・'.join(map(str, bad))}")


# --------------------------------------------------------------------------- 値幅の上限・下限の印（見るだけ）
def say_limits(r: Ready, out: Found) -> None:
    """年ごとの、上限・下限に当たった印の数と、計算が「買えなかった・売れなかった」とみなす数・高値か安値の無い割合。印が無ければ、張り付いた日も買えたことになる。"""
    p, x, year = r.w.prices, r.extra, r.w.index.year
    here = p.priced
    count = lambda on: pd.Series(on.sum(axis=1)).groupby(year).sum()
    t = pd.DataFrame({"up": count(x.up & here), "no_buy": count(here & ~p.can_buy), "down": count(x.down & here), "no_sell": count(here & (p.sell_at != np.arange(len(here))[:, None])),
                      "blank": count(here & ~(np.isfinite(x.high) & np.isfinite(x.low))), "all": count(here)})
    out.say("- 値幅の上限の印（そのうち、朝から引けまで張り付いていて、買えなかったとみなす）／下限の印（同じく、売れなかったとみなす）／始値のある日のうち、高値か安値の無い割合: "
            + "・".join(f"{y} {a:,}（{b:,}）／{c:,}（{d:,}）／{e / max(n, 1):.2%}".replace("0.00%", "0%") for y, a, b, c, d, e, n in t.itertuples()))
    none = t.index[t["up"] + t["down"] == 0]
    if len(none):
        out.say(f"- 値幅の印が 1 つも無い年（張り付いていた日も、買えた・売れたことになる）: {'・'.join(map(str, none))}")


# --------------------------------------------------------------------------- 時価総額
def _compared(rows: list[tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]) -> pd.DataFrame:
    """（年・対象の会社・自分で作った時価総額・くらべる時価総額・前の 1 年に分割・併合のあった会社）の並び → 年ごとの数。

    ratio ＝ 自分で作ったもの ÷ くらべるもの の、まん中（1 社だけのけた違いに、動かされない）。more・less・firms ＝ 合わない分のうち、自分で作ったほうが大きい数・小さい数・会社の数。
    cut_both・cut_near ＝ 分割・併合のあった会社だけで見た、くらべた数と、合う数（全体の割合では、分割の直しの誤りに気づけないため）。
    """
    parts = [pd.DataFrame({"year": year, "j": np.flatnonzero(on), "given": given[on] > 0, "cut": cut[on], "ratio": np.where((ours > 0) & (given > 0), ours / given, np.nan)[on]})
             for year, on, ours, given, cut in rows]
    x = pd.concat(parts) if parts else pd.DataFrame({"year": [], "j": [], "given": [], "cut": np.zeros(0, dtype=bool), "ratio": []})
    off = x["ratio"] - 1
    near = off.abs() <= NEAR_CAP
    by = x.assign(near=near, far=off.abs() > FAR_CAP, more=off > NEAR_CAP, less=off < -NEAR_CAP, firm=x["j"].where(off.abs() > NEAR_CAP),
                  cut_both=x["cut"] & off.notna(), cut_near=x["cut"] & near).groupby("year")
    return pd.DataFrame({"target": by.size(), "given": by["given"].sum(), "both": by["ratio"].count(), "ratio": by["ratio"].median(), "firms": by["firm"].nunique()}
                        | {k: by[k].sum() for k in ("near", "far", "more", "less", "cut_both", "cut_near")})


def _cut(w: World, s: int) -> np.ndarray:
    """s までの 1 年（245 営業日）に、分割・併合のあった会社。"""
    row = lambda x: np.full(len(w.codes), x)
    return w.company.splits.between(np.arange(len(w.codes)), row(s - W.YEAR), row(s))[1] > 0


def caps(r: Ready) -> pd.DataFrame:
    """月の終わりごとに、自分で作った時価総額（自分の株を引かない数）と、日足に付いているものをくらべた、年ごとの数。"""
    w = r.w
    return _compared([(w.index[s].year, w.target(s + 1, ALL), w.company.as_of(s).v["cap_all"], r.extra.cap[s], _cut(w, s)) for s in w.ends(str(w.index[0])[:7])])


def valued(r: Ready) -> pd.DataFrame:
    """6 月と 12 月の終わりに、時価総額（自分の株を引いた数）を、割安さの指標のもの（百万円）とくらべた、年ごとの数。"""
    w, rows = r.w, []
    t = w.whole("valuation", "Date", "Code", "MktCap")
    at, j, cap = picks_extra.row_of(w, t["Date"]), w.codes.get_indexer(t["Code"]), picks_extra.numbers(t["MktCap"]) * 1e6
    many: dict[int, int] = {}
    for s in w.ends(str(w.index[0])[:7], months=(6, 12)):
        given, here = np.full(len(w.codes), np.nan), (at == s) & (j >= 0)
        given[j[here]] = cap[here]
        rows.append((w.index[s].year, w.target(s + 1, ALL), w.company.as_of(s).v["cap"], given, _cut(w, s)))
        many[w.index[s].year] = many.get(w.index[s].year, 0) + int(here.sum())
    return _compared(rows).assign(rows=lambda t: [many[y] for y in t.index])      # rows ＝ 取ってある行の数（値が空のものも）


def _near(t: pd.DataFrame) -> pd.Series:
    return t["near"] / t["both"].clip(lower=1)


def _agree(t: pd.DataFrame) -> str:
    say = lambda x: f"{x:,.0f}" if x >= 1000 else f"{x:.3g}"                      # 単位がちがうと、100 万倍などになる
    return "・".join(f"{y} {_pct(x)}（まん中の比 {say(t.loc[y, 'ratio'])}）" for y, x in _near(t).items())


def _say_near(head: str, t: pd.DataFrame, out: Found) -> None:
    out.say(head + _agree(t))
    cut = t[t["cut_both"] > 0]
    if len(cut):
        out.say("- そのうち、前の 1 年に分割・併合のあった会社だけで見た、1 割の内で合う割合／数: "
                + "・".join(f"{y} {_pct(n / of)}／{of:,}" for y, n, of in cut[["cut_near", "cut_both"]].itertuples()))


def _say_far(t: pd.DataFrame, unit: str, out: Found) -> None:
    out.say(f"- 3 割より大きくちがう数（{unit}）: " + _years(t["far"], lambda x: f"{x:,}"))
    out.say(f"- 合わない分の内わけ（自分で作ったほうが、大きい／小さい／会社の数。{unit}）: " + "・".join(f"{y} {a:,}／{b:,}／{c:,}" for y, a, b, c in t[["more", "less", "firms"]].itertuples()))


def say_caps(r: Ready, out: Found) -> None:
    t, v = caps(r), valued(r)
    seen = t[t["given"] * 2 >= t["target"]]                                       # 日足に、時価総額のある年
    share = _near(seen)
    if len(seen):
        _say_near("- 時価総額（自分で作ったもの）が、日足のものと 1 割の内で合う割合: ", seen, out)
        _say_far(seen, "会社 × 月", out)
    if (share < CAP_LEAST).any():
        out.stop(NEED_CAP, f"時価総額が 1 割の内で合う割合が {CAP_LEAST:.0%} に届かない年がある: {_low(share, CAP_LEAST)}")
    rest = t.index.difference(seen.index)
    extra = v[v.index.isin(seen.index) & (v["both"] > 0)]                         # 検証が使うのは、自分の株を引いた数なので、こちらも見くらべる（1.4）
    if len(extra):
        _say_near("- 日足に時価総額のある年の、割安さの指標の時価総額（自分の株を引いた数。6 月と 12 月の終わり）と、1 割の内で合う割合（見るだけで、止める線は無い）: ", extra, out)
        _say_far(extra, "会社 × 半年", out)
    later = rest.difference(v.index)
    if len(later):
        out.say(f"- 時価総額を見くらべる日（6 月と 12 月の終わり）が、データにまだ来ていない年: {'・'.join(map(str, later))}")
    rest, there = rest.difference(later), v.index[v["rows"] > 0]
    v = v[v.index.isin(rest)]
    full = v["given"] * 2 >= v["target"]
    thin, v = v[~full & (v["both"] > 0)], v[full]
    share = _near(v)
    if len(v):
        _say_near("- 日足に時価総額の無い年の、割安さの指標の時価総額（自分の株を引いた数。6 月と 12 月の終わり）と、1 割の内で合う割合: ", v, out)
        _say_far(v, "会社 × 半年", out)
    if len(thin):
        out.say("- 割安さの指標の時価総額が、対象の会社の半分に付いていない年（付いている数／対象の数・付いている分の、1 割の内で合う割合）: "
                + "・".join(f"{y} {thin.loc[y, 'given']:,}／{thin.loc[y, 'target']:,}・{_agree(thin.loc[[y]]).split(' ', 1)[1]}" for y in thin.index))
    if (share < CAP_LEAST).any():
        out.stop(NEED_CAP, f"時価総額が、割安さの指標と 1 割の内で合う割合が {CAP_LEAST:.0%} に届かない年がある: {_low(share, CAP_LEAST)}")
    lost, left = rest.difference(v.index), r.gaps.get("valuation")                # left ＝ まだ取っていない分のことば（全部取ってあれば ""・取り始めていなければ None）
    had = lost if left == "" else lost[:0] if left else lost.intersection(there)  # もう取ってあるのに、足りない年
    for those, why in ((lost.difference(had), (f"割安さの指標に、まだ取っていない日がある。{FETCH} で取ってから、もう一度見る" if left else f"割安さの指標を、まだ取っていない。{FETCH} で取る")),
                       (had, "割安さの指標は、もう取ってあるが、時価総額の付いている会社が、対象の会社の半分に届かない。取り直しても増えない")):
        if len(those):
            out.stop(NEED_CAP, f"日足にも割安さの指標にも時価総額が足りなくて、見くらべられない年がある: {'・'.join(map(str, those))}（{why}）")


# --------------------------------------------------------------------------- 配当
def _pairs(w: World, own: pd.DataFrame, other: pd.DataFrame, since: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """since からの、対象の会社の配当。1 つ目 ＝ own の行に、近い日の other の額（paid。無ければ欠け）を付けたもの、2 つ目 ＝ other にしか無い行。year ＝ 権利落ちの年。"""
    n = len(w.index)

    def rows(t: pd.DataFrame) -> pd.DataFrame:
        j, i = w.codes.get_indexer(t["code"]), w.index.searchsorted(t["ex_date"])
        x = pd.DataFrame({"j": j, "row": i.astype(np.int64), "amount": t["amount"].to_numpy(dtype=float)})
        x = x[(j >= 0) & (i >= 1) & (i < n) & (t["ex_date"] >= since).to_numpy() & (x["amount"] > 0)]
        on = np.zeros(len(x), dtype=bool)
        for b, at in x.groupby("row").indices.items():
            on[at] = w.target(int(b), ALL)[x["j"].to_numpy()[at]]
        return x[on].sort_values("row", kind="stable").reset_index(drop=True)
    ours, given = rows(own), rows(other)
    given["at"] = given.index
    t = pd.merge_asof(ours, given.rename(columns={"row": "there", "amount": "paid"}), left_on="row", right_on="there", by="j", direction="nearest", tolerance=NEAR_DAYS)
    alone = given[~given["at"].isin(t["at"])]
    year = lambda x: x.assign(year=w.index[x["row"]].year)
    return year(t), year(alone)


def _same(t: pd.DataFrame, alone: pd.DataFrame) -> pd.DataFrame:
    """年ごとの数: both ＝ 両方にある・same ＝ 額も合う・clean ＝ 額のちがいが、ちょうど分割の比・ours／given ＝ 片方にしか無い。"""
    ratio = t["amount"] / t["paid"]
    off = lambda x: (ratio / x - 1).abs() <= NEAR_AMOUNT + W.TINY
    clean = np.logical_or.reduce([off(x) | off(1 / x) for x in SPLITS])
    by = t.assign(both=t["paid"].notna(), same=off(1.0), clean=clean, ours=t["paid"].isna()).groupby("year")[["both", "same", "clean", "ours"]].sum()
    out = by.join(alone.groupby("year").size().rename("given"), how="outer").fillna(0).astype(int)
    return out.assign(all=out["both"] + out["ours"] + out["given"])


def matched(r: Ready) -> pd.DataFrame:
    """2013-02 からの、対象の会社の配当を、自分で作った表と、配当金の表とでくらべた、年ごとの数。片方にしか無い分は「合わない」。"""
    return _same(*_pairs(r.w, r.own, r.paid, A.PAID_FROM))


def say_yahoo(r: Ready, out: Found) -> None:
    """見るだけ: 自分で作った配当の表を、手元の Yahoo の表（今の大きい会社だけ）と見くらべる。配当金の表の無いとき（無料のデータ・2013-02 より前）も、別の出所で確かめるため。"""
    w, last = r.w, len(r.w.index) - 1
    t = None if r.yahoo is None else r.yahoo[r.yahoo["code"].isin(w.codes)]
    if t is None or t.empty:
        out.say("- 手元の Yahoo の配当の表（data/stocks/jp_div.csv）が無いか、くらべられる会社が無いので、そちらとの見くらべは、していない")
        return
    own = r.own[r.own["code"].isin(t["code"]) & (r.own["ex_date"] <= t["ex_date"].max())]
    j, row = w.codes.get_indexer(t["code"]), w.index.searchsorted(t["ex_date"])
    t = t.assign(amount=t["amount"] * w.company.splits.between(j, row - 1, np.full(len(t), last))[0])      # Yahoo の額は、後の分割で直してあるので、その日の 1 株の額に戻す
    x = _same(*_pairs(w, own, t, t["ex_date"].min()))
    out.say(f"- 手元の Yahoo の配当（大きい会社 {t['code'].nunique():,} 社。後の分割を戻した額）と、2% の内で合う割合／くらべた数（見るだけで、止める線は無い）: "
            + "・".join(f"{y} {_pct(a / b)}／{b:,}" for y, a, b in x[["same", "all"]].itertuples()))
    out.say("- そのうち、合わない理由（金額がちがう（うち、ちょうど分割の比。データの終わりより後の分割かもしれない）／自分の表だけ／Yahoo だけ）: "
            + "・".join(f"{y} {both - same:,}（{clean:,}）／{ours:,}／{given:,}" for y, both, same, clean, ours, given, _ in x.itertuples()))


def say_quarters(w: World, out: Found) -> None:
    """配当の表は、四半期ごとの欄（Div1Q〜DivFY）だけから作るので、その合計を、年間の配当（DivAnn）と見くらべる（2013-02 より前は、配当金の表が無いため）。"""
    d = w.company.docs
    on = np.flatnonzero((d["kind"] == C.ANNUAL) & (d["div"] > 0) & (d["day"] >= _since(w)))
    row = lambda k, shift=0: C.rows_of(w.index, d[k][on] + shift)
    on = on[w.company.splits.between(d["j"][on], row("fy_start", -1), row("fy_end"))[1] == 0]
    parts = np.array([d[f"div{k}"][on] for k in (1, 2, 3, 4)])
    some = np.isfinite(parts).any(axis=0)
    by = pd.DataFrame({"some": some, "near": some & (np.abs(np.nansum(parts, axis=0) / d["div"][on] - 1) <= NEAR_AMOUNT + W.TINY)}).groupby(year_of(d["day"][on])).agg(["sum", "size"])
    out.say("- 本決算の、年間の配当と、四半期ごとの配当の合計が 2% の内で合う割合／くらべた数／四半期ごとの欄が全部空の数（その期に分割・併合のあった会社を除く）: "
            + ("・".join(f"{y} {_pct(near / max(have, 1))}／{have:,}／{of - have:,}" for y, have, of, near, _ in by.itertuples()) or "無い"))


def say_dividends(r: Ready, out: Found) -> None:
    many = r.own["ex_date"].dt.year.value_counts()
    out.say("- 自分で作った配当の表の、行の数: " + _years(many.reindex(sorted({*r.w.index.year, *many.index}), fill_value=0), lambda x: f"{x:,}"))      # 1 件も無い年も、0 と出す
    out.say("- 配当の表の、扱いごとの数: " + "・".join(f"{k} {v:,}" for k, v in r.own_counts.items()))
    if r.paid is None:
        if r.plan == "premium":
            out.stop(NEED_DIVIDENDS, "J-Quants の配当金の表が無くて、配当の金額を見くらべられない")
        return
    t = matched(r)
    share = t["same"] / t["all"]
    out.say("- 配当の金額が、J-Quants の配当金の表と 2% の内で合う割合（片方の表にしか無い分は、合わない）: " + _years(share, _pct))
    out.say("- そのうち、合わない理由（金額がちがう／自分の表だけ／配当金の表だけ）: "
            + _years(pd.Series([f"{a:,}／{b:,}／{c:,}" for a, b, c in zip(t["both"] - t["same"], t["ours"], t["given"], strict=True)], index=t.index), str))
    if (share < DIVIDEND_LEAST).any():
        out.stop(NEED_DIVIDENDS, f"配当の金額が合う割合が {DIVIDEND_LEAST:.0%} に届かない年がある: {_low(share, DIVIDEND_LEAST)}")


# --------------------------------------------------------------------------- 業種・理由ごとの数
def say_sectors(frames: dict[str, pd.DataFrame], out: Found) -> None:
    names: dict[str, set[str]] = {}
    others, left = 0, []
    for day in sorted(frames):
        on = frames[day][W.S.market_code(frames[day]["market"]).isin(W.S.STOCK_MARKETS)]
        plain = W.ordinary(on["code"])
        left.append(int((~plain).sum()))
        on = on[plain]
        many = on["sector"].astype(str).str.zfill(4).value_counts()                # 終わりに残るのは、最後の一覧の数
        others = max(others, int(many.get(str(W.OTHERS), 0)))
        for code, name in on[["sector", "sector_name"]].drop_duplicates().itertuples(index=False):
            names.setdefault(str(code).zfill(4), set()).add(name)
    out.say("- 業種のコードと名前（最後の一覧での、株の市場の会社の数）: " + "・".join(f"{c} {'か'.join(sorted(names[c]))} {many.get(c, 0):,} 社" for c in sorted(names))
            + (f"（いちばん多い一覧で {others:,} 社）" if others else ""))
    out.say(f"- 株の市場の一覧にあるが、会社のふつうの株ではないので、対象にしないもの（優先株など・日本銀行・信金中央金庫）: 最後の一覧で {left[-1]:,}（いちばん多い一覧で {max(left):,}）")
    wrong = [f"{c} {'か'.join(sorted(names[c]))}" for c, word in FINANCE_NAMES.items() if any(word not in x for x in names.get(c, ()))]
    wrong += [f"知らないコード {c} {'か'.join(sorted(names[c]))}" for c in sorted(set(names) - set(SECTORS))]
    wrong += [f"{W.OTHERS} の会社が、いちばん多い一覧で {others:,} 社いる（{OTHERS_MOST} 社までのはず）"] if others > OTHERS_MOST else []
    if wrong:
        out.stop(NEED_SECTORS, f"業種のコードと名前が、見込みとちがう: {'・'.join(wrong)}")


def say_funds(r: Ready, out: Found) -> None:
    """投資信託の日足の始まり・分割・分配金の数と、値段の誤りの印（ready.fund）。"""
    out.say("- ふつうの指数の投資信託（J-Quants の日足。分割は係数で直し、分配金は、運用会社の公表した額を足す）")
    for name, those in FUND_USERS.items():
        x = r.funds.get(name)
        if x is None:
            out.say(f"  {name}: 日足が無い")
            out.stop(those, f"{name} の日足が、J-Quants の日足の中に無い")
            continue
        paid = f"（{x.paid[0]:%Y-%m-%d}〜{x.paid[-1]:%Y-%m-%d}）" if len(x.paid) else ""
        out.say(f"  {name}: 値段は {r.w.index[np.isfinite(x.evening).argmax()]:%Y-%m-%d} から（終値の無い日 {x.blank}）・分割か併合の日 {x.splits}・分配金 {len(x.paid)} 回{paid}"
                f"・昼か夜のうちに ±30% を超えて動いた所 {x.over}")
        if x.late or x.hole > GAP:
            gone = f"終わりの {x.late:,} 日に、終値が無い" if x.late else f"続けて {x.hole:,} 日、終値が無い所がある"
            out.stop(those, f"{name} の値段が、{gone}（毎日取引のあるものなので、日足の抜けのおそれ）")
        if x.over:
            out.stop(those, f"{name} の値段が、昼か夜のうちに ±30% を超えて動いた所が {x.over} ある（指数では起きない。分割か単位の誤りのおそれ）")


def _lost(w: World, s: int) -> np.ndarray:
    """s の夜に、株の数が決められない会社（決算短信に株の数はあるが、分割・併合の前か後かが決まらない）。"""
    d, at = w.company.docs, w.company.as_of(s).at["stmt"]
    return np.isfinite(d["sh"][at]) & np.isnan(d["sh_at"][at])


def undecided(w: World, plans: dict[int, Plan]) -> dict[int, pd.Series]:
    """番号ごと・年ごとの、対象の会社のうち、株の数が決められずに外れた割合。

    見るのは、その番号の選ぶ日だけ（年に 1 回の形を、毎月の終わりの平均で見ると、選ぶ日だけ悪い年が隠れる）。発表の後に買う形は、最初の 1 件の月からの、月の終わりごと。
    """
    lost, out = {}, {}
    for number in sorted(set(TARGETS) & set(plans)):
        plan, (size, more) = plans[number], TARGETS[number]
        days = plan.sizes["s"].tolist() if plan.form.slots else w.ends(int(w.month[min(g.b for g in plan.groups)])) if plan.groups else []
        rows = []
        for s in days:
            if s not in lost:
                lost[s] = _lost(w, s)
            on = w.target(s + 1, size, **more)
            rows.append((w.index[s].year, on.sum(), (on & lost[s]).sum()))
        t = pd.DataFrame(rows, columns=["year", "target", "lost"]).groupby("year").sum()
        t = t[t["target"] > 0]
        if len(t):
            out[number] = t["lost"] / t["target"]
    return out


def say_undecided(w: World, plans: dict[int, Plan], out: Found) -> None:
    over = {}
    for number, share in undecided(w, plans).items():
        out.say(f"- JM-{number} の対象のうち、株の数が決められない会社の割合（選ぶ日だけで見て）: " + _years(share, _pct))
        if (share > LOST_MOST).any():
            over[number] = _years(share[share > LOST_MOST], _pct)
    if over:
        out.stop(over, f"対象の会社の {LOST_MOST:.0%} より多くが、株の数を決められずに外れた年がある: " + "／".join(f"JM-{n} は {x}" for n, x in over.items()))


def reasons(w: World) -> pd.DataFrame:
    """毎年 6 月の終わりの、対象の会社（大きい会社も）のうち、数字が無い会社・直した会社の数（理由ごと。1 社が、いくつもの理由に入ることがある）。"""
    rows = {}
    for s in w.ends(str(w.index[0])[:7], months=(6,)):
        on, k = w.target(s + 1, ALL), w.company.as_of(s)
        v, ok = k.v, k.v["ok"]
        rows[w.index[s].year] = {"対象の会社": on, "今期が分からない（書類が無い・12 か月でない期）": on & ~ok, "財産の数字が無い": on & ok & np.isnan(v["eq"]),
                                 "株の数が決められない": on & ok & _lost(w, s), "予想の純利益が空": on & ok & np.isnan(v["f_np"]),
                                 "予想の営業利益が空": on & ok & np.isnan(v["f_op"]), "予想の配当が空": on & ok & np.isnan(v["f_div"]),
                                 "終わった期の本決算が無い": on & ok & (k.at["year0"] < 0)} | {words: on & (v["div_note"] == n) for n, words in C.NOTES.items()}
    return pd.DataFrame({y: {k: int(x.sum()) for k, x in row.items()} for y, row in rows.items()}).T


# --------------------------------------------------------------------------- 番号ごと
def stop_by_notes(number: int, plan: Plan, out: Found) -> None:
    if number not in BY_NOTES:
        return
    label, words, bad = BY_NOTES[number]
    n, of = np.sum([[0, 0], *plan.notes.got.get(label, {}).values()], axis=0)
    if of and bad(n / of):
        out.stop((number,), f"JM-{number}: {label}が、{words}（{n:,}／{of:,}）")


def _able(w: World, number: int, plan: Plan) -> tuple[list[int], list[int]]:
    """選ぶ日の次の日 b の並びと、そのうち組を作れた日。39 は、点検では学ばせないので、選び始める月からの、仲間のそろう日。"""
    t = plan.sizes
    if number == 39 and not plan.groups:
        t = t[w.month[t["s"].to_numpy(dtype=np.int64)] >= W._month(learn.PICK)]
        return (t["s"] + 1).tolist(), (t.loc[t["pool"] >= picks.POOL, "s"] + 1).tolist()
    return (t["s"] + 1).tolist(), [g.b for g in plan.groups]


def empty_years(w: World, number: int, plan: Plan) -> list[int]:
    """組が 1 つも無い年。暦のとおりに選ぶ形は、選ぶ日のある年で見る（35 だけは、10 社そろうまで始まらない決まりなので、最初の組の後で）。

    発表の後に買う形は、まるごとデータに入っている年で見る（別に取るデータの番号は、データの始まりが番号ごとにちがうので、最初の 1 件の次の年から）。
    """
    looked, made = _able(w, number, plan)
    have = {w.index[b].year for b in made}
    if plan.form.slots:
        return sorted({w.index[b].year for b in looked if number != 35 or b >= min(made, default=len(w.index))} - have)
    first = w.index[0] if number in news.PLANS else pd.Timestamp(min(have) + 1, 1, 1) if have else w.index[-1]
    months = X.whole_months(w, str(first)[:7])
    if plan.form.last is not None:
        months = months[months <= plan.form.last]
    whole = pd.Series(months.month, index=months.year).groupby(level=0).size()
    return sorted(set(whole.index[whole == 12]) - have)


def say_empty(w: World, number: int, plan: Plan | Switch, out: Found) -> None:
    if isinstance(plan, Switch):
        return
    if not _able(w, number, plan)[1]:
        out.stop((number,), f"JM-{number}: 組が 1 つも作れない")
    elif lost := empty_years(w, number, plan):
        out.stop((number,), f"JM-{number}: 組が 1 つも無い年がある: {'・'.join(map(str, lost))}")


def span(w: World, number: int, plan: Plan | Switch) -> B.Months | None:
    """その番号で数える月の並び。数えられなければ None。"""
    if isinstance(plan, Switch):
        return B.Months(w.index, plan.first) if plan.first < len(w.index) else None
    made = _able(w, number, plan)[1]
    if not made:
        return None
    return B.counted(w.index, plan.groups, plan.form) if plan.groups else B.Months(w.index, min(made), plan.form.last)


def few(w: World, plans: dict[int, Plan | Switch]) -> list[int]:
    """今の期間のままだと、「数が足りない（判定しない）」になる番号（組の無い番号は、別に ⚠ になる）。"""
    spans = {n: m for n, plan in plans.items() if (m := span(w, n, plan)) is not None}
    return [n for n, m in spans.items() if (len(yearly(m.names)[0]) < LEAST_YEARS if n == 21 else len(m.names) < LEAST)]


def _length(number: int, m: B.Months) -> str:
    """数える月の数（21 だけは、回の数）と、後半の始まり。"""
    names = yearly(m.names)[0] if number == 21 else m.names
    half = names[len(names) // 2]
    return f"回 {len(names)}（1 回は、12 月〜次の 11 月。後半は {half} の回から）" if number == 21 else f"月 {len(names)}（後半は {half} から）"


def _notes(plan: Plan) -> list[str]:
    show = lambda cell: f"{cell[0]:,}" if not cell[1] else f"{cell[0]:,}／{cell[1]:,}（{_pct(cell[0] / cell[1])}）"
    return [f"  {label}: " + "・".join(f"{y} {show(cell)}" for y, cell in sorted(years.items())) for label, years in plan.notes.got.items()]


def _say_switch(w: World, head: str, plan: Switch, out: Found) -> None:
    """投資信託を持つ・待つ形: 数える日・月の数・持っている日の割合・年ごとの入れ替えの回数（始めの日に待つ分も、手放した 1 回と数える。book.timing と同じ）。"""
    if plan.first >= len(w.index):
        out.say(head + "数え始められない（決めるための数字が、始めから足りない）")
        return
    days, hold = w.index[plan.first:], plan.hold[plan.first:]
    flips = pd.Series(np.append(not hold[0], hold[1:] != hold[:-1])).groupby(days.year).sum()
    out.say(head + f"数える日 {days[0]:%Y-%m-%d}〜{days[-1]:%Y-%m-%d}・{_length(0, B.Months(w.index, plan.first))}・持っている日の割合 {_pct(hold.mean())}")
    out.say(f"  持つと待つの、入れ替えの回数: {_years(flips)}")


def say_number(w: World, number: int, plan: Plan | Switch, out: Found) -> None:
    head = f"- JM-{number} {NAMES[number]}: "
    if isinstance(plan, Switch):
        _say_switch(w, head, plan, out)
        return
    t, b = plan.sizes, _able(w, number, plan)[1]
    when = f"買う日 {w.index[min(b)]:%Y-%m-%d}〜{w.index[max(b)]:%Y-%m-%d}・{_length(number, span(w, number, plan))}" if b else ""
    if number == 39 and not plan.groups:                                          # 点検では学ばせないので、組が無い。始まりは、仲間のそろう最初の月
        out.say(head + "学ばせるのは、計算のときだけ（点検では、仲間と入力だけを数える）" + (f"。{when}" if when else ""))
    elif not plan.groups:
        out.say(head + f"組は 0（見た日 {len(t):,}）")
    else:
        out.say(head + f"組 {len(b):,}・{when}・組を作らなかった日 {len(t) - len(b):,}")
        same = () if plan.form.slots else (B.GONE_N, B.NO_BUY_POOL) if plan.form.cash else (B.GONE_N,)      # いつも 0 の数・選んだ側と同じになる数は、出さない
        out.say("  " + "・".join(f"{k} {v:,}" for k, v in B.run(w.prices, plan.groups, plan.form).counts.items() if k not in same))
    if len(t):
        year = w.index[t["s"] if plan.form.slots else t["s"] + 1].year             # 発表の形は、買う日の年
        if plan.form.cash:                                                        # 34: くらべる相手が現金なので、対象の会社は数えていない
            out.say("  年ごとの、選んだ件数（くらべる相手は現金なので、対象の会社は数えない）: " + _years(t.groupby(year)["pick"].sum(), lambda x: f"{x:,}") + _held(w, plan))
        elif not plan.form.slots:                                                 # 発表のたびに買う形（1.6）
            by = t.groupby(year).agg({"target": "mean", "pool": "sum", "pick": "sum"})
            out.say("  年ごとの、対象の会社（選んだ会社のいた日の平均）／その日の、同じ種類の発表／選んだ件数: " + "・".join(f"{y} {a:,.0f}／{b:,}／{c:,}" for y, a, b, c in by.itertuples()) + _held(w, plan))
        else:
            mean = t.groupby(year)[["target", "pool", "pick"]].mean()
            out.say("  年ごとの、対象／仲間／選んだ数（組を作らなかった日も入れた、1 回の平均）: " + "・".join(f"{y} {a:,.0f}／{b:,.0f}／{c:,.0f}" for y, a, b, c in mean.itertuples()))
    for line in _notes(plan):
        out.say(line)


def _held(w: World, plan: Plan) -> str:
    """同時に持つ件数の、平均・まん中・いちばん多い日（数える期間の中だけ）。"""
    n, many = len(w.index), np.zeros(len(w.index) + 1)
    for g in plan.groups:
        ends = np.full(int(g.pick.sum()), min(g.e, n)) if g.exits is None else np.minimum(g.exits[g.pick], n)
        many[g.b] += len(ends)
        np.subtract.at(many, ends, 1)
    if not plan.groups:
        return ""
    m = B.counted(w.index, plan.groups, plan.form)
    held = np.cumsum(many[:n])[m.first:m.end]
    return f"。同時に持つ件数（買えなかった分も入れて）: 平均 {held.mean():,.1f}・まん中 {np.median(held):,.0f}・いちばん多い日 {held.max():,.0f}"


def overlap(a: Plan, b: Plan) -> dict[int, float]:
    """同じ日に始まる組どうしの、a が選んだ会社のうち b にも選ばれた割合（b の仲間にいる会社だけで数える）。買う日 b の行 → 割合。"""
    other, out = {g.b: g for g in b.groups}, {}
    for g in a.groups:
        o = other.get(g.b)
        mine = np.intersect1d(g.pool[g.pick], o.pool) if o is not None else np.zeros(0)
        if len(mine):
            out[g.b] = float(np.isin(mine, o.pool[o.pick]).mean())
    return out


def joins(plans: dict[int, Plan]) -> float | None:
    """JM-20 と JM-1 の重なり（毎年 6 月の終わり。年の平均）。50% を超えたら、JM-20 を、安さの仲間に入れる（JM-20 の所・1.8・JM-40）。"""
    got = overlap(plans[20], plans[1]) if {1, 20} <= set(plans) else {}
    return float(np.mean(list(got.values()))) if got else None


def say_overlaps(w: World, plans: dict[int, Plan], out: Found) -> None:
    for a, b in ((20, 1), (2, 1), (3, 1), (38, 1), (38, 2)):
        if {a, b} <= set(plans):
            got = overlap(plans[a], plans[b])
            out.say(f"- JM-{a} が選ぶ会社のうち、同じ日に JM-{b} も選ぶ割合（JM-{b} の仲間にいる会社の中で）: "
                    + ("・".join(f"{w.index[b_].year} {_pct(x)}" for b_, x in got.items()) + f"。平均 {np.mean(list(got.values())):.1%}" if got else "くらべられる日が無い"))


def say_extra(w: World, plans: dict[int, Plan], out: Found) -> None:
    """番号ごとの、ほかの数（5 章の「番号ごと」）。"""
    if 12 in plans:
        e = w.company.events
        on = (e["kind"] == news.QUARTER2).to_numpy() & (e["day"] >= (w.index[0] - pd.Timestamp(0)).days).to_numpy()
        year = (e["day"].clip(0).to_numpy().astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970)[on]
        share = pd.Series(np.isfinite(e["ago_half"].to_numpy()[on])).groupby(year).mean()
        out.say("- JM-12 第 2 四半期の決算短信のうち、前の日までに半年分の予想のあったもの: " + (_years(share, _pct) or "決算短信が無い"))
    if 16 in plans and w.lists.days:
        size = w.lists.size[-1]
        marked = np.unique(np.concatenate([g.pool[g.pick] for g in plans[16].groups])) if plans[16].groups else np.zeros(0, dtype=int)
        many = np.bincount(size[marked], minlength=5)
        out.say(f"- JM-16 印の付いた会社の、最後の一覧での規模: TOPIX500 {many[1:4].sum():,}・それより小さい会社 {many[4]:,}・一覧にいない（上場をやめた など） {many[0]:,}")


# --------------------------------------------------------------------------- 全部
def _safely(out: Found, numbers: Iterable[int], label: str, fn: Callable[[], object]):
    """途中で止まっても、ほかの点検は続ける。止まった所は、その番号を止める理由にする。"""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001  点検は、どの所が止まったかを出すための道具
        at = traceback.extract_tb(e.__traceback__)[-1]
        out.stop(numbers, f"{label}の点検が途中で止まった: {type(e).__name__}: {e}（{Path(at.filename).name}:{at.lineno}）")
        return None


def check(r: Ready, numbers: Iterable[int] | None = None, log: Callable[[str], None] | None = None) -> tuple[Found, dict[int, Plan]]:
    """点検の行と、番号ごとの組の並び（計算のときに、そのまま使う）。"""
    w, out, plans = r.w, Found(), {}
    numbers = sorted(PLANS) if numbers is None else sorted(numbers)
    out.absent = X.absent(numbers, r.gaps)
    numbers = [n for n in numbers if n not in out.absent]
    every = tuple(numbers)
    first = r.info.get("again", r.info["first"])
    out.say(f"- 日足: {w.index[0]:%Y-%m-%d}〜{w.index[-1]:%Y-%m-%d}・{len(w.index):,} 日・株の会社 {len(w.codes):,}。月末の一覧 {len(r.frames):,}"
            + (f"（行の日付がちがって、使わなかった一覧: {'・'.join(r.skipped)}）" if r.skipped else ""))
    out.say(f"- 調整後の値: 分割・併合の日 {first['splits']:,}・{'係数から作り直した' if r.info['rebuilt'] else 'そのまま使う'}")
    out.lines += r.lines
    out.say("- 開示の読み方ごとの数: " + "・".join(f"{k} {v:,}" for k, v in w.company.counts.items()))
    if out.absent:
        out.say(f"- データをまだ取っていないので、点検も計算もしない番号（取るのは {FETCH}。31 は ./cfd edinet holdings）: " + "・".join(f"{n}（{X.label(X.NEEDS[n])}）" for n in out.absent))
    for name, gap in r.gaps.items():
        those = [n for n in numbers if X.NEEDS.get(n) == name or (name == "valuation" and n in NEED_CAP)]      # 割安さの指標は、時価総額の見くらべに使う
        if gap:
            out.stop(those, gap + ("" if name == "filings" else f"（{FETCH}）"))
    general = [("決算短信", NEED_DIVIDENDS, lambda: say_filled(w, out)), ("予想の修正", every, lambda: say_revisions(w, out)), ("対象の会社", NEED_DIVIDENDS, lambda: say_targets(w, out)),
               ("時価総額", NEED_CAP, lambda: say_caps(r, out)), ("金額の単位", NEED_CAP, lambda: say_amounts(w, out)), ("配当", NEED_DIVIDENDS, lambda: say_dividends(r, out)),
               ("四半期ごとの配当", NEED_DIVIDENDS, lambda: say_quarters(w, out)), ("業種", NEED_SECTORS, lambda: say_sectors(r.frames, out)), ("数字が無い理由", every, lambda: _say_reasons(w, out)),
               ("投資信託", every, lambda: say_funds(r, out)), ("値幅の印", every, lambda: say_limits(r, out)), ("Yahoo の配当", NEED_DIVIDENDS, lambda: say_yahoo(r, out))]
    for label, those, fn in general:
        _safely(out, those, label, fn)
    for n in numbers:
        if log:
            log(f"  JM-{n} を選んでいる…")
        plan = _safely(out, (n,), f"JM-{n} ", lambda n=n: PLANS[n](w))
        if plan is not None:
            plans[n] = plan
            _safely(out, (n,), f"JM-{n} ", lambda n=n, plan=plan: (say_number(w, n, plan, out), stop_by_notes(n, plan, out), say_empty(w, n, plan, out)))
    for name, fn in X.ABOUT.items():
        those = [n for n in plans if X.NEEDS.get(n) == name]
        if those:
            _safely(out, those, X.label(name), lambda fn=fn: fn(r, plans, out))
    _safely(out, TARGETS, "株の数", lambda: say_undecided(w, plans, out))
    _safely(out, every, "月の数", lambda: out.say("- 今の期間のままだと、「数が足りない（判定しない）」になる番号: " + ("・".join(map(str, few(w, plans))) or "無い")))
    if set(U.MEMBERS) & set(plans):
        _safely(out, every, "束ねる形", lambda: out.say(U.foresee(w, plans)))
    _safely(out, every, "重なり", lambda: say_overlaps(w, plans, out))
    _safely(out, every, "番号ごとの、ほかの数", lambda: say_extra(w, plans, out))
    stops = [(tuple(n for n in those if n in every or n not in PLANS), why) for those, why in out.stops]    # 点検していない番号は、止める番号に並べない（束ねる 40 は残す）
    out.stops = [(those, why) for those, why in stops if set(those) & set(every)]
    return out, plans


def _say_reasons(w: World, out: Found) -> None:
    t = reasons(w)
    out.say("- 6 月の終わりに、対象の会社（大きい会社も）のうち、数字が無かった・直した会社の数（理由ごと）")
    for name in t.columns:
        out.say(f"  {name}: " + _years(t[name], lambda x: f"{x:,}"))
