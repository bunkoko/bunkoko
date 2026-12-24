"""計算の前の点検と、止める線（docs/jquants_added.md 5 章）。出すのは数と名前だけで、値動きの成績は、どこにも出さない。

⚠ は、番号を止める印（右はしの番号だけを止めて、指令役が見るまで計算しない。ほかの番号は、進めてよい）。
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import pandas as pd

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
from .found import years as _years
from .funds import Switch
from .judge import LEAST, LEAST_YEARS, NAMES, yearly
from .picks import Plan
from .ready import Ready
from .world import ALL, SMALL, World

PLANS: dict[int, Callable[[World], Plan | Switch]] = {**picks.PLANS, **news.PLANS, **picks_extra.PLANS, **news_extra.PLANS, **funds.PLANS, 39: learn.counted}

# 止める線（数を見る前に決めた。5 章の表）と、止める番号
NEED_CAP = (1, 2, 4, 5, 6, 9, 12, 14, 18, 20, 38, 39)                             # 時価総額を使うもの
NEED_SHARES = (*range(1, 10), 12, 14, 18, 20, 26, 33, 38, 39)                     # 純資産か株の数を使うもの
NEED_DIVIDENDS = tuple(n for n in NAMES if n not in (29, 37))                     # 配当込みで数えるもの
NEED_SECTORS = (2, 4, 5, 6, 7, 8, 9, 18, 24, 33, 38, 39)                          # 金融を除くもの・業種で分けるもの
CAP_LEAST, FILL_LEAST, DIVIDEND_LEAST, LOST_MOST = 0.95, 0.90, 0.90, 0.10
NEAR_CAP, FAR_CAP, NEAR_AMOUNT, NEAR_DAYS = 0.10, 0.30, 0.02, 5
BY_NOTES = {10: ("3 倍以上の引き上げ（0 円からを除く）", "引き上げの 5% を超える", lambda x: x > 0.05),
            16: ("組を作れた権利の月", "権利の月の半分に届かない", lambda x: x < 0.5),
            34: ("印の後の 120 営業日のうちに、上場をやめた", "印の半分に届かない", lambda x: x < 0.5)}
# 株の数が決められないと、仲間から外れる番号の、対象の会社（1.2 と 2 章）
TARGETS = {1: (SMALL, {}), 2: (ALL, {"finance": False}), 9: (SMALL, {"finance": False}), 12: (SMALL, {}), 14: (SMALL, {}), 18: (SMALL, {}), 20: (SMALL, {"median": 1e7}),
           38: (ALL, {"finance": False}), 39: (ALL, {"finance": False}), **X.TARGETS}
FETCH = "./cfd jquants added --fetch"
FINANCE_NAMES = {"7050": "銀行", "7100": "証券", "7150": "保険", "7200": "その他金融"}
SECTORS = ("0050", "1050", "2050", "3050", "3100", "3150", "3200", "3250", "3300", "3350", "3400", "3450", "3500", "3550", "3600", "3650", "3700", "3750", "3800", "4050",
           "5050", "5100", "5150", "5200", "5250", "6050", "6100", *FINANCE_NAMES, "8050", "9050")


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
    out.say("- 決算短信の数: " + _years(t["決算短信"]))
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


# --------------------------------------------------------------------------- 時価総額
def _compared(rows: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]]) -> pd.DataFrame:
    """（年・対象の会社・自分で作った時価総額・くらべる時価総額）の並び → 年ごとの数。ratio ＝ 自分で作ったもの ÷ くらべるもの の、まん中（1 社だけのけた違いに、動かされない）。"""
    parts = [pd.DataFrame({"year": year, "given": given[on] > 0, "ratio": np.where((ours > 0) & (given > 0), ours / given, np.nan)[on]}) for year, on, ours, given in rows]
    x = pd.concat(parts) if parts else pd.DataFrame({"year": [], "given": [], "ratio": []})
    off = (x["ratio"] - 1).abs()
    by = x.assign(near=off <= NEAR_CAP, far=off > FAR_CAP).groupby("year")
    return pd.DataFrame({"target": by.size(), "given": by["given"].sum(), "both": by["ratio"].count(), "near": by["near"].sum(), "far": by["far"].sum(), "ratio": by["ratio"].median()})


def caps(r: Ready) -> pd.DataFrame:
    """月の終わりごとに、自分で作った時価総額（自分の株を引かない数）と、日足に付いているものをくらべた、年ごとの数。"""
    w = r.w
    return _compared([(w.index[s].year, w.target(s + 1, ALL), w.company.as_of(s).v["cap_all"], r.extra.cap[s]) for s in w.ends(str(w.index[0])[:7])])


def valued(r: Ready) -> pd.DataFrame:
    """6 月と 12 月の終わりに、時価総額（自分の株を引いた数）を、割安さの指標のもの（百万円）とくらべた、年ごとの数。"""
    w, rows = r.w, []
    t = w.whole("valuation", "Date", "Code", "MktCap")
    at, j, cap = picks_extra.row_of(w, t["Date"]), w.codes.get_indexer(t["Code"]), picks_extra.numbers(t["MktCap"]) * 1e6
    for s in w.ends(str(w.index[0])[:7], months=(6, 12)):
        given, here = np.full(len(w.codes), np.nan), (at == s) & (j >= 0)
        given[j[here]] = cap[here]
        rows.append((w.index[s].year, w.target(s + 1, ALL), w.company.as_of(s).v["cap"], given))
    return _compared(rows)


def _near(t: pd.DataFrame) -> pd.Series:
    return t["near"] / t["both"].clip(lower=1)


def _agree(t: pd.DataFrame) -> str:
    say = lambda x: f"{x:,.0f}" if x >= 1000 else f"{x:.3g}"                      # 単位がちがうと、100 万倍などになる
    return "・".join(f"{y} {_pct(x)}（まん中の比 {say(t.loc[y, 'ratio'])}）" for y, x in _near(t).items())


def say_caps(r: Ready, out: Found) -> None:
    t, v = caps(r), valued(r)
    seen = t[t["given"] * 2 >= t["target"]]                                       # 日足に、時価総額のある年
    share = _near(seen)
    if len(seen):
        out.say("- 時価総額（自分で作ったもの）が、日足のものと 1 割の内で合う割合: " + _agree(seen))
        out.say("- 3 割より大きくちがう数（会社 × 月）: " + _years(seen["far"], lambda x: f"{x:,}"))
    if (share < CAP_LEAST).any():
        out.stop(NEED_CAP, f"時価総額が 1 割の内で合う割合が {CAP_LEAST:.0%} に届かない年がある: {_low(share, CAP_LEAST)}")
    rest = t.index.difference(seen.index)
    extra = v[v.index.isin(seen.index) & (v["both"] > 0)]                         # 検証が使うのは、自分の株を引いた数なので、こちらも見くらべる（1.4）
    if len(extra):
        out.say("- 日足に時価総額のある年の、割安さの指標の時価総額（自分の株を引いた数。6 月と 12 月の終わり）と、1 割の内で合う割合（見るだけで、止める線は無い）: " + _agree(extra))
    v = v[v.index.isin(rest) & (v["given"] * 2 >= v["target"])]
    share = _near(v)
    if len(v):
        out.say("- 日足に時価総額の無い年の、割安さの指標の時価総額（自分の株を引いた数。6 月と 12 月の終わり）と、1 割の内で合う割合: " + _agree(v))
    if (share < CAP_LEAST).any():
        out.stop(NEED_CAP, f"時価総額が、割安さの指標と 1 割の内で合う割合が {CAP_LEAST:.0%} に届かない年がある: {_low(share, CAP_LEAST)}")
    if len(rest.difference(v.index)):
        out.stop(NEED_CAP, f"日足にも割安さの指標にも時価総額が無くて、見くらべられない年がある: {'・'.join(map(str, rest.difference(v.index)))}（割安さの指標は {FETCH} で取る）")


# --------------------------------------------------------------------------- 配当
def matched(r: Ready) -> pd.DataFrame:
    """2013-02 からの、対象の会社の配当を、自分で作った表と、配当金の表とでくらべた、年ごとの数。片方にしか無い分は「合わない」。"""
    w, n = r.w, len(r.w.index)

    def rows(t: pd.DataFrame) -> pd.DataFrame:
        j, i = w.codes.get_indexer(t["code"]), w.index.searchsorted(t["ex_date"])
        x = pd.DataFrame({"j": j, "row": i.astype(np.int64), "amount": t["amount"].to_numpy(dtype=float)})
        x = x[(j >= 0) & (i >= 1) & (i < n) & (t["ex_date"] >= A.PAID_FROM).to_numpy() & (x["amount"] > 0)]
        on = np.zeros(len(x), dtype=bool)
        for b, at in x.groupby("row").indices.items():
            on[at] = w.target(int(b), ALL)[x["j"].to_numpy()[at]]
        return x[on].sort_values("row", kind="stable").reset_index(drop=True)
    ours, given = rows(r.own), rows(r.paid)
    given["at"] = given.index
    t = pd.merge_asof(ours, given.rename(columns={"row": "there", "amount": "paid"}), left_on="row", right_on="there", by="j", direction="nearest", tolerance=NEAR_DAYS)
    near = (t["amount"] / t["paid"] - 1).abs() <= NEAR_AMOUNT + W.TINY
    alone = given[~given["at"].isin(t["at"])]
    year = lambda x: w.index[x["row"]].year
    parts = {"both": t["paid"].notna().groupby(year(t)).sum(), "same": near.groupby(year(t)).sum(), "ours": t["paid"].isna().groupby(year(t)).sum(),
             "given": alone.groupby(year(alone)).size()}
    out = pd.DataFrame(parts).fillna(0).astype(int)
    return out.assign(all=out["both"] + out["ours"] + out["given"])


def say_dividends(r: Ready, out: Found) -> None:
    ex = r.own["ex_date"].dt.year
    out.say("- 自分で作った配当の表の、行の数: " + _years(ex.groupby(ex).size(), lambda x: f"{x:,}"))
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
    for day in sorted(frames):
        on = frames[day][W.S.market_code(frames[day]["market"]).isin(W.S.STOCK_MARKETS)]
        many = on["sector"].astype(str).str.zfill(4).value_counts()                # 終わりに残るのは、最後の一覧の数
        for code, name in on[["sector", "sector_name"]].drop_duplicates().itertuples(index=False):
            names.setdefault(str(code).zfill(4), set()).add(name)
    out.say("- 業種のコードと名前（最後の一覧での、株の市場の会社の数）: " + "・".join(f"{c} {'か'.join(sorted(names[c]))} {many.get(c, 0):,} 社" for c in sorted(names)))
    wrong = [f"{c} {'か'.join(sorted(names[c]))}" for c, word in FINANCE_NAMES.items() if any(word not in x for x in names.get(c, ()))]
    wrong += [f"知らないコード {c} {'か'.join(sorted(names[c]))}" for c in sorted(set(names) - set(SECTORS))]
    if wrong:
        out.stop(NEED_SECTORS, f"業種のコードと名前が、見込みとちがう: {'・'.join(wrong)}")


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
        out.say("  " + "・".join(f"{k} {v:,}" for k, v in B.run(w.prices, plan.groups, plan.form).counts.items()))
    if len(t):
        year = w.index[t["s"]].year
        if not plan.form.slots:                                                   # 発表のたびに買う形（1.6）
            by = t.groupby(year).agg({"target": "mean", "pool": "sum", "pick": "sum"})
            out.say("  年ごとの、対象の会社（1 日の平均）／同じ種類の発表／選んだ件数: " + "・".join(f"{y} {a:,.0f}／{b:,}／{c:,}" for y, a, b, c in by.itertuples()) + _held(w, plan))
        else:
            mean = t.groupby(year)[["target", "pool", "pick"]].mean()
            out.say("  年ごとの、対象／仲間／選んだ数（1 回の平均）: " + "・".join(f"{y} {a:,.0f}／{b:,.0f}／{c:,.0f}" for y, a, b, c in mean.itertuples()))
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
    return f"。同時に持つ件数: 平均 {held.mean():,.1f}・まん中 {np.median(held):,.0f}・いちばん多い日 {held.max():,.0f}"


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
        those = [n for n in numbers if X.NEEDS.get(n) == name]
        if gap:
            out.stop(those, gap + ("" if name == "filings" else f"（{FETCH}）"))
    general = [("決算短信", NEED_DIVIDENDS, lambda: say_filled(w, out)), ("対象の会社", NEED_DIVIDENDS, lambda: say_targets(w, out)), ("時価総額", NEED_CAP, lambda: say_caps(r, out)),
               ("配当", NEED_DIVIDENDS, lambda: say_dividends(r, out)), ("業種", NEED_SECTORS, lambda: say_sectors(r.frames, out)), ("数字が無い理由", every, lambda: _say_reasons(w, out))]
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
