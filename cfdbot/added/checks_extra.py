"""別に取るデータを使う 13 個（4・5・6・15・26〜33・37）の、計算の前の点検と、止める線（docs/jquants_added.md 5 章の「番号ごと」）。

出すのは数と名前だけ。会社や、報告した人の名前は出さない（書き込みは、何人もに共通する言い方だけを出す）。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable

import numpy as np
import pandas as pd

from . import company as C
from . import extra as E
from . import funds as F
from . import holdings as H
from . import news_extra as N
from . import picks_extra as X
from .found import Found, low, pct, year_of, years
from .picks import LEAST, june
from .ready import Ready
from .world import ALL, SMALL, World

# 番号 → 使うデータ（extra.KINDS の名前。filings ＝ EDINET から取った届出の文）
NEEDS = {4: "details", 5: "details", 6: "details", 15: "earnings", 26: "margin", 27: "shorts", 28: "breakdown", 29: "investors", 30: "holders", 31: "filings", 32: "large", 33: "cross",
         37: "options"}
# 株の数が決められないと、仲間から外れる番号の、対象の会社（checks.TARGETS に足す）
TARGETS = {4: (SMALL, {"finance": False}), 5: (SMALL, {"finance": False, "median": 3e6, "traded": 50}), 6: (ALL, {"finance": False}), 26: (ALL, {}), 33: (ALL, {"finance": False})}

# 止める線（数を見る前に決めた。5 章の表）
ASSETS_LEAST, ASSETS_SINCE = 0.70, "2010"   # 4〜6: 流動資産の埋まっている割合・見始める年
NOTICE_LEAST = 10                           # 15: 最初の予定から発表までの、営業日のまん中
RECORDS_LEAST = 0.80                        # 26・28: 記録のある会社の割合
WEEKS_LOST, WEEKS_EMPTY = 3, 5              # 29: 抜けてよい週の数・37: IV が空か 0 でよい週の数（どちらも 1 年に）
PARENTS_LEAST = 50                          # 30: 名前の合った会社の数
REPORTS_LEAST = 30                          # 31・32: ひと月の、新しい大量保有報告書の数
PAIRS_LEAST = 0.30                          # 33: 2 年つづけて、同じ欄に数字のある会社の割合
FRACTION, PERCENT = 0.05, 0.4               # 27: 割合のまん中が、これより小さければ 0.005 の書き方・これ以上なら 0.5 の書き方

ACCOUNT_NAMES = {"ca": "流動資産", "cl": "流動負債", "ncl": "固定負債", "gp": "売上総利益", "inv": "投資有価証券"}
RULES = {"JP": "日本", "US": "米国", "JMIS": "修正国際基準"}
SHARED = 5                                  # 27: これより少ない人しか使っていない書き込みは、中身を出さない
LATE_WEEKS = 10                             # 29: 週の終わりから、これだけ営業日がたっていれば、公表されているはず
OPTIONS_SINCE = "2016-07-20"


def _count(x: float) -> str:
    return f"{x:,.0f}"


def _by_year(w: World, rows: list[tuple]) -> pd.DataFrame:
    """（選ぶ日の行, 数, 数, …）の並び → 年ごとの合計。"""
    t = pd.DataFrame(rows)
    return t.drop(columns=0).groupby(w.index[t[0].to_numpy(dtype=np.int64)].year).sum() if len(t) else pd.DataFrame(columns=[1, 2, 3], dtype=float)


def _late(on) -> str:
    """20 時より後に出たので、次の日に知ったことにした報告書の数（1.3）。"""
    return f"  20 時より後なので、次の日に回した報告書: {np.sum(on) or '無い'}"


def _share(t: pd.DataFrame, k: int) -> pd.Series:
    """年ごとの、対象の会社（1 番目の数）のうちの、k 番目の数の割合。対象の会社が無い年は、出さない。"""
    return (t[k] / t[1]).dropna()


def whole_months(w: World, since: str) -> pd.PeriodIndex:
    """since（データが後から始まるなら、その最初の月）から、最後の月まで。データの中に、まるごと入っている月だけ（端の平日が 1 日だけ欠けるのは、休みとみる）。"""
    a, z = w.index[0], w.index[-1]
    before = len(pd.bdate_range(a.replace(day=1), a)) - 1
    after = len(pd.bdate_range(z, z + pd.offsets.MonthEnd(0))) - 1
    return pd.period_range(max(pd.Period(since, "M"), a.to_period("M") + int(before > 1)), z.to_period("M") - int(after > 1), freq="M")


def _monthly(days: Iterable[str]) -> pd.Series:
    """日付の文字の並び → 月ごとの数。"""
    m = pd.Series(list(days), dtype=object).str.slice(0, 7)
    return m[m != ""].value_counts().sort_index()


def _few_months(w: World, count: pd.Series, since: str, least: int) -> str:
    """線に届かない月と、その数（0 の月も）。"""
    t = count.reindex(whole_months(w, since).astype(str), fill_value=0)
    return years(t[t < least], _count)


# --------------------------------------------------------------------------- くわしい決算（4・5・6）
def books(r: Ready, plans: dict, out: Found) -> None:
    w, b, d = r.w, X.books(r.w), r.w.company.docs
    year = year_of(d["day"])
    on = (d["kind"] == C.ANNUAL) & (year >= max(w.index[0].year, 2009))
    share = lambda x, by: pd.Series(x[on]).groupby(by[on]).mean()
    out.say("- くわしい決算（番号 4・5・6）: 本決算の決算短信のうち、くわしい決算の行のある割合: " + years(share(b.rule != "", year), pct))
    rules = [k for k in pd.Series(b.rule[on]).value_counts().index if k]
    for key, name in ACCOUNT_NAMES.items():
        x = np.isfinite(b.rows[key])
        rule = share(x, b.rule)
        out.say(f"  {name}の、埋まっている割合: {years(share(x, year), pct)}（会計の決まりごと: " + "・".join(f"{RULES.get(k, k)} {pct(rule[k])}" for k in rules) + "）")
    used: dict[str, list[str]] = {}
    for name, many in b.names.most_common():
        used.setdefault(X.account(name) or "", []).append(f"{name} {many:,}")
    show = {**ACCOUNT_NAMES, "debt": "負債"}
    out.say("  使った科目の名前と、書類の数: " + "／".join(f"{show[k]} ← {'・'.join(v)}" for k, v in used.items() if k))
    rest = used.get("", [])
    out.say(f"  使わなかった名前: {'・'.join(rest[:40]) or '無い'}" + (f"・ほか {len(rest) - 40} 種類" if len(rest) > 40 else ""))
    a = b.rows
    if 4 in plans:
        out.say(f"  JM-4 投資有価証券の科目のある会社の割合: {years(pd.Series(X.reported(w, a)), pct)} → " + ("足す" if X.with_shares(w) else f"{X.REPORTED:.0%} に届かない年があるので、足さない"))
        lost = {}
        for s in june(w, 2009):
            on_, k = w.target(s + 1, SMALL, **TARGETS[4][1]), w.company.as_of(s)
            near = a["ca"][k.at["year0"]]
            lost[w.index[s].year] = f"{(on_ & np.isnan(near)).sum():,}／{(on_ & (near > k.v['year_ta'])).sum():,}"
        out.say(f"  JM-4 仲間に入れない会社の数（流動資産が空か、書類が無い／流動資産が総資産より多い）: {years(pd.Series(lost), str)}")
    if 5 in plans:
        many = {}
        for s in june(w, 2009):
            x = X.spare(w, s, a)
            many[w.index[s].year] = int((w.target(s + 1, SMALL, **TARGETS[5][1]) & (np.nan_to_num(x, nan=0.0) > 1)).sum())
        out.say(f"  JM-5 比が 1 を超えた会社の数: {years(pd.Series(many), _count)}（{LEAST} 社まで足した年: {'・'.join(str(y) for y, x in many.items() if x < LEAST) or '無い'}）")
    if 6 in plans:
        got = Counter()
        for s in june(w, 2010):
            got.update(X.nine(w, s, a)[1][X.cheap_fifth(w, s)[2]].tolist())
        out.say(f"  JM-6 安い 20% の会社の、数えられた項目の数（{X.ENOUGH} つに満たなければ、選ばない）: " + "・".join(f"{k} が {got[k]:,}" for k in sorted(got)))
    bad = {}
    for n in (4, 5, 6):
        size, more = TARGETS[n]
        rows = []
        for s in june(w, int(ASSETS_SINCE)):
            on_, have = w.target(s + 1, size, **more), np.isfinite(a["ca"][w.company.as_of(s).at["year0"]])
            rows.append((s, on_.sum(), (on_ & have).sum()))
        filled = _share(_by_year(w, rows), 2)
        if (filled < ASSETS_LEAST).any():
            bad[n] = low(filled, ASSETS_LEAST)
    if bad:
        out.stop((4, 5, 6), f"くわしい決算の、流動資産の埋まっている割合が、対象の会社の {ASSETS_LEAST:.0%} に届かない年がある: " + "／".join(f"JM-{n} は {x}" for n, x in bad.items()))


# --------------------------------------------------------------------------- 決算の予定日（15）
def schedules(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, N.schedules(r.w)
    t = t[t["pub"] >= (pd.Timestamp(N.SCHEDULED) - pd.Timestamp(0)).days]
    if t.empty:
        out.stop((15,), "決算の予定日の表に、使える行が無い")
        return
    year, told = year_of(t["pub"]), (t["out"] > C.NEVER).to_numpy()
    row = lambda name: C.rows_of(w.index, t[name].to_numpy())
    spread = lambda x: "・".join(f"{name} {v:,.0f}" for name, v in zip(("1 割目", "まん中", "9 割目"), np.quantile(x, (0.1, 0.5, 0.9)), strict=True)) if len(x) else "無い"
    share = lambda on: years(pd.Series(np.asarray(on)).groupby(year).mean(), pct)
    out.say("- 決算の予定日（番号 15）: 最初の予定の数: " + years(pd.Series(year).value_counts().sort_index()))
    raw = w.whole("earnings", "PubDate", "SchDate", "FQName", "FYE", "Code")
    dated = X.day_of(raw["SchDate"]) > C.NEVER
    out.say(f"  取った行 {len(raw):,}・予定の日が空の行 {(~dated).sum():,}・四半期の終わりを読めない行 {(dated & (N.quarter_ends(raw) == C.NEVER)).sum():,}")
    out.say(f"  実際の発表と結べた割合: {share(told)}（まだ発表の無い、終わりの年は、低くてよい）")
    out.say("  去年の同じ四半期の発表と結べた割合: " + share(np.isfinite(t["early"])))
    wait = (row("out") - row("pub"))[told]
    out.say("  公表から予定の日まで（営業日）: " + spread(row("sch") - row("pub")))
    out.say("  公表から実際の発表まで（営業日）: " + spread(wait))
    x = N.sooner(t.reset_index(drop=True))
    cut = N.SOONER
    parts = {f"{cut} 日以上早い": x >= cut, f"1〜{cut - 1} 日早い": (x > 0) & (x < cut), "同じ": x == 0, f"1〜{cut - 1} 日遅い": (x < 0) & (x > -cut), f"{cut} 日以上遅い": x <= -cut, "決められない": np.isnan(x)}
    out.say("  早さ（同じ四半期の会社のまん中との差）: " + "・".join(f"{k} {on.sum():,}" for k, on in parts.items()))
    twice = t.groupby(["j", "pub"]).size().loc[lambda n: n > 1].index.get_level_values("pub").to_numpy()
    out.say("  同じ会社が、同じ日に、2 つ以上の四半期の最初の予定を出した数: " + (years(pd.Series(year_of(twice)).value_counts().sort_index()) or "無い"))
    if not len(wait) or np.median(wait) < NOTICE_LEAST:
        out.stop((15,), f"最初の予定から発表までの日数のまん中が {np.median(wait) if len(wait) else 0:,.0f} 営業日で、{NOTICE_LEAST} 営業日より短い")


# --------------------------------------------------------------------------- 信用の残り（26）・売り買いの内わけ（28）
def _records(w: World, number: int, share: pd.Series, out: Found) -> None:
    if (share < RECORDS_LEAST).any():
        out.stop((number,), f"JM-{number}: 記録のある会社が、対象の {RECORDS_LEAST:.0%} に届かない年がある: {low(share, RECORDS_LEAST)}")


def margins(r: Ready, plans: dict, out: Found) -> None:
    w = r.w
    weeks, rows = np.array(list(X.margin(w)), dtype=np.int64), []
    for s in w.ends("2012-02"):
        on = w.target(s + 1, ALL)
        rows.append((s, on.sum(), (on & (X.remaining(w, s)[1] >= 0)).sum()))
    share = _share(_by_year(w, rows), 2)
    out.say(f"- 信用の残り（番号 26）: 週の数: {years(pd.Series(w.index[weeks].year).value_counts().sort_index())}・対象の会社のうち、記録のある割合: {years(share, pct)}")
    _records(w, 26, share, out)


def breakdowns(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, plans[28].sizes
    days = pd.Series(X.buying(w)[2].any(axis=1)).groupby(w.index.year).sum()
    share = _share(_by_year(w, t[["s", "target", "pool"]].to_records(index=False).tolist()), 2)
    out.say(f"- 売り買いの内わけ（番号 28）: 記録のある日の数: {years(days[days > 0])}・対象の会社のうち、要る日の数の記録がある割合: {years(share, pct)}")
    _records(w, 28, share, out)


# --------------------------------------------------------------------------- 空売りの報告（27）
def shorts(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, X.shorts(r.w)
    if not len(t["share"]):
        out.stop((27,), "空売りの報告が 1 件も無い")
        return
    share = t["share"][np.isfinite(t["share"])]
    if not len(share):
        out.stop((27,), "空売りの報告に、読める割合が 1 件も無い")
        return
    middle = float(np.median(share))
    known = middle < FRACTION or middle >= PERCENT
    out.say("- 空売りの報告（番号 27）: 報告の数: " + years(pd.Series(year_of(t["disc"])).value_counts().sort_index()))
    blank = np.isnan(t["share"])
    out.say(f"  割合のまん中 {middle:g}・いちばん小さい値 {share.min():g} → " + (f"0.5% は {X.short_line(share):g} と書いてあるとみる" if known else "どちらの書き方とも言えない")
            + f"。割合が読めない報告 {blank.sum():,}（うち、取り消す記録 {(blank & t['gone']).sum():,}）")
    notes = t["notes"]
    words = {k: sum(n for text, (n, _) in notes.items() if k in text) for k in X.NOTE_WORDS}
    none = sum(n for text, (n, _) in notes.items() if not any(k in text for k in X.NOTE_WORDS))
    out.say(f"  書き込みのある報告 {sum(n for n, _ in notes.values()):,}。言葉ごとの数: " + ("・".join(f"{k} {n:,}" for k, n in words.items() if n) or "無い") + f"・どの言葉も無い書き込み {none:,}")
    shared = sorted(((n, text) for text, (n, who) in notes.items() if len(who) >= SHARED), reverse=True)[:20]
    out.say(f"  {SHARED} 人以上に共通する書き込み（数字は 0 にそろえた）: " + ("・".join(f"「{text}」 {n:,}" for n, text in shared) or "無い"))
    out.say(f"  前の報告を取り消す記録とみなした数: {int(t['gone'].sum()):,}")
    rows = []
    for s in w.ends("2013-12"):                                                   # 上の会社の割合。減れば、外す会社が減るだけで、検証は止まらないので、数を見る
        on = w.target(s + 1, ALL)
        rows.append((s, on.sum(), (on & np.isin(np.arange(len(on)), t["j"][X.lately(w, t, s)])).sum()))
    if told := years(_share(_by_year(w, rows), 2), pct):
        out.say(f"  対象の会社のうち、この 1 年に報告のある会社の割合: {told}")
    if not known:
        out.stop((27,), f"空売りの割合のまん中が {middle:g} で、0.005 と 0.5 の、どちらの書き方とも言えない")
    month = pd.Series(pd.PeriodIndex(t["disc"][~blank].astype("datetime64[D]"), freq="M").astype(str)).value_counts()
    lost = _few_months(w, month, "2013-12", 1)
    if lost:
        out.stop((27,), "割合の読める空売りの報告が 1 件も無い月がある: " + "・".join(x.split()[0] for x in lost.split("・")))


# --------------------------------------------------------------------------- 投資信託（29・37）
def prices(r: Ready, number: int, plan: F.Switch, out: Found) -> None:
    """分配金の回数と、数え始める日に値段があるか（どちらの投資信託も、分配はふつう年に 1 回、7 月の上旬）。"""
    w, name, fund = r.w, plan.ticker, r.funds.get(plan.ticker)
    if plan.first >= len(w.index):
        out.stop((number,), f"JM-{number}: 数え始められない（決めるための数字が、始めから足りない）")
        return
    if fund is None:                                                              # 日足が無いことは、checks.say_funds が ⚠ にしている
        return
    first, last = w.index[plan.first], w.index[-1]
    paid = fund.paid[(fund.paid >= first) & (fund.paid <= last)].year.value_counts()
    paid = paid.reindex(range(first.year, last.year + 1), fill_value=0)
    out.say(f"  {name} の分配金の回数: {years(paid)}（数える期間の中だけ）")
    lost = [str(y) for y, n in paid.items() if not n and first <= pd.Timestamp(y, 7, 1) and pd.Timestamp(y, 7, 31) <= last]
    if lost:
        out.stop((number,), f"{name} の、分配金の記録が 1 回も無い年がある: {'・'.join(lost)}")
    if not np.isfinite(fund.morning[plan.first:]).all():
        out.stop((number,), f"数え始める日（{first:%Y-%m-%d}）に、まだ {name} の値段が無い")


def _weeks(w: World) -> pd.Series:
    """週（月曜の日付）→ その週の、最後の営業日の行。"""
    return pd.Series(np.arange(len(w.index))).groupby((w.index - pd.to_timedelta(w.index.weekday, unit="D")).to_numpy()).max()


def investors(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, F.foreign(r.w)
    names = w.whole("investors", "Section")["Section"].value_counts()
    ends = pd.DatetimeIndex(t["end"].to_numpy().astype("datetime64[D]"))
    have = set(ends - pd.to_timedelta(ends.weekday, unit="D"))
    weeks = _weeks(w)
    weeks = weeks[weeks + LATE_WEEKS < len(w.index)]                              # 終わりの週は、まだ公表されていないことがある
    year, lost = w.index[weeks.to_numpy()].year, ~weeks.index.isin(have)
    missing = pd.Series(lost).groupby(year).sum()
    out.say(f"- 投資家の種類ごとの売り買い（番号 29）: 週の数: {years(pd.Series(~lost).groupby(year).sum())}・抜けた週: {years(missing)}")
    out.say("  市場の区分の名前と、行の数: " + "・".join(f"{k} {n:,}" for k, n in names.items()))
    if (missing > WEEKS_LOST).any():
        out.stop((29,), f"海外の投資家の数字の無い週が、1 年に {WEEKS_LOST} 週より多い年がある: {years(missing[missing > WEEKS_LOST])}")
    prices(r, 29, plans[29], out)


def options(r: Ready, plans: dict, out: Found) -> None:
    w, x = r.w, F.fear(r.w)
    rows = _weeks(w).to_numpy()[:-1]                                              # 終わりの週は、まだ途中かもしれない
    rows = rows[w.index[rows] >= pd.Timestamp(OPTIONS_SINCE)]
    empty = pd.Series(~np.isfinite(x["value"].reindex(rows).to_numpy(dtype=float))).groupby(w.index[rows].year).sum()
    out.say(f"- 日経 225 オプション（番号 37）: 見る週の数: {years(pd.Series(rows).groupby(w.index[rows].year).size())}・IV が空か 0 の週: {years(empty)}")
    for name, want in (("out", F.OUT), ("at", F.AT)):
        off = np.abs(x[name].to_numpy(dtype=float) - want) * 100
        out.say(f"  選んだ行使価格が、もとの指数の {want:.0%} から離れている大きさ: " + (f"まん中 {np.median(off):.2f} ポイント・いちばん大きいもの {off.max():.2f} ポイント" if len(off) else "無い"))
    if (empty > WEEKS_EMPTY).any():
        out.stop((37,), f"IV が空か 0 の週が、1 年に {WEEKS_EMPTY} 週より多い年がある: {years(empty[empty > WEEKS_EMPTY])}")
    prices(r, 37, plans[37], out)


# --------------------------------------------------------------------------- 大株主（30）・持ち合い（33）
def holders(r: Ready, plans: dict, out: Found) -> None:
    w, rows = r.w, []
    t = X.holders(w)
    for s in w.ends("2016-07", months=(7,)):
        stock = w.lists.stock[w.lists.use[s + 1]]                                 # 東証の株の全部（売買代金の線を当てる前）
        rows.append((s, *((stock & on).sum() for on in X.children(w, t, s))))
    n = _by_year(w, rows)
    out.say(f"- 大株主（番号 30）: 報告書の数: {years(pd.Series(year_of(t['day'])).value_counts().sort_index())}")
    out.say(_late(t.drop_duplicates("DocId")["late"]))
    out.say(f"  7 月の終わりに、大株主の表がある会社: {years(n[1], _count)}・半分以上を持つ株主がいる会社: {years(n[2], _count)}")
    out.say("  そのうち、上場会社の名前と合った会社: " + "・".join(f"{y} {c:,.0f}（{pct(c / max(b, 1))}）" for y, b, c in zip(n.index, n[2], n[3], strict=True)))
    if (n[3] < PARENTS_LEAST).any() or n.empty:
        out.stop((30,), f"上場会社の名前と合った会社が {PARENTS_LEAST} 社に届かない年がある: {years(n[3][n[3] < PARENTS_LEAST], _count) or '見る年が無い'}")


def cross(r: Ready, plans: dict, out: Found) -> None:
    w, t, rows, size = r.w, X.crossed(r.w), [], {}
    for s in w.ends("2021-07", months=(7,)):
        on = w.target(s + 1, ALL, finance=False)
        ratio, _, same, differ, blank = X.holdings(w, t, s)
        rows.append((s, *((on & x).sum() for x in (on, same | differ | blank, differ, same, blank))))
        x = ratio[on & np.isfinite(ratio)]
        if len(x):
            few, middle, many = np.quantile(x, (0.1, 0.5, 0.9))
            size[w.index[s].year] = f"下から 1 割 {few:.3g}・まん中 {middle:.3g}・上から 1 割 {many:.3g}・1 を超える会社 {(x > 1).sum():,}"
    n = _by_year(w, rows)
    out.say(f"- 持ち合い（番号 33）: 報告書の数: {years(pd.Series(year_of(t['day'])).value_counts().sort_index())}")
    out.say(_late(t.drop_duplicates("DocId")["late"]))
    if n.empty:
        out.stop((33,), "持ち合いの表をくらべる年が無い")
        return
    share = _share(n, 4)
    out.say(f"  対象の会社のうち、2 年つづけて表のある会社: {years(n[2], _count)}・そのうち、片方の年だけ空の欄がある会社: {years(n[3], _count)}・会社自身の欄が空の会社: {years(n[5], _count)}"
            f"・同じ欄に数字のある割合: {years(share, pct)}")
    if size:                                                                      # 帳簿の額の単位が、公式の案内に書いていないため（順位だけを使うので、全部が同じ単位なら、何でもよい）
        out.say(f"  持ち合いの額 ÷ 純資産（単位が混ざっていれば、けたの離れた値が並ぶ）: {'／'.join(f'{y} {x}' for y, x in size.items())}")
    if (share < PAIRS_LEAST).any():
        out.stop((33,), f"2 年つづけて、同じ欄に数字のある会社が、対象の {PAIRS_LEAST:.0%} に届かない年がある: {low(share, PAIRS_LEAST)}")


# --------------------------------------------------------------------------- 大量保有（31・32）
def texts(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, N.texts(r.w)
    ok, since = t["Status"] == "ok", N.whole_from(t)
    many, bad = _monthly(t["SubDate"]), _monthly(t["SubDate"][~ok])
    out.say(f"- 大量保有の届出の文（番号 31）: 新しい報告書の数: {years(many)}")
    out.say(f"  読めなかった数: {years(bad) or '無い'}・数え始める月: {since or '無い'}（本文の 95% を読めた、最初の月）")
    if since is None:
        out.stop((31,), "本文のそろっている月が無い")
        return
    kinds = lambda col: "・".join(f"{k} {(t.loc[ok, col] == k).sum():,}" for k in (H.SIGN, H.DENIED, H.NONE))
    out.say(f"  重要提案行為等の欄: {kinds('Proposal')}／保有目的の欄: {kinds('Purpose')}（書き込みなし ＝ 該当事項なしの類・重要提案の言葉が無い）")
    mark = N.signed(t)
    of = lambda on: years(t["SubDate"][on].str.slice(0, 4).value_counts().sort_index()) or "無い"
    out.say(f"  どちらかに印のある報告書: {of(mark)}")
    out.say(f"  うち、会社を丸ごと買い取る人の届出（非公開化・完全子会社化が目的）: {of(mark & (t['Bid'] == H.BID).to_numpy(dtype=bool))}（値段が、もうほとんど動かない届出。判定では分けない。参考の列に、除いた版を出す）")
    out.say(_late(N.late(t)))
    few = _few_months(w, many, str(since), REPORTS_LEAST)
    if few:
        out.stop((31,), f"新しい大量保有報告書が {REPORTS_LEAST} 件に届かない月がある: {few}")
    read = (many - bad.reindex(many.index, fill_value=0))[(many.index >= str(since)) & (many.index <= f"{w.index[-1]:%Y-%m}")]      # 日足の終わりより後の月は、計算に使わない
    short = read[read < H.WHOLE * many.reindex(read.index)]
    if len(short):
        out.stop((31,), f"本文を読めた割合が、{H.WHOLE:.0%} に届かない月がある: " + "・".join(f"{m} {n:,}／{many[m]:,}" for m, n in short.items()))


def large(r: Ready, plans: dict, out: Found) -> None:
    w, t = r.w, N.new_large(r.w)
    many = _monthly(t["SubDate"])
    out.say(f"- 大量保有（番号 32）: 新しい報告書の数: {years(many) or '無い'}")
    of = lambda name: years(t["SubDate"][t[name].astype(bool)].str.slice(0, 4).value_counts().sort_index()) or "無い"
    out.say(f"  一覧の名前の株主の報告書: {of('active')}。うち、同じ株主 × 同じ会社の最初の 1 回（印を付けるもの）: {of('first')}")
    out.say(_late(N.late(t)))
    few = _few_months(w, many, N.ACTIVE_SINCE, REPORTS_LEAST)
    if few:
        out.stop((32,), f"新しい大量保有報告書が {REPORTS_LEAST} 件に届かない月がある: {few}")


# --------------------------------------------------------------------------- まとめ
ABOUT: dict[str, Callable[[Ready, dict, Found], None]] = {
    "details": books, "earnings": schedules, "margin": margins, "shorts": shorts, "breakdown": breakdowns, "investors": investors, "holders": holders, "filings": texts, "large": large,
    "cross": cross, "options": options}


def label(name: str) -> str:
    return "EDINET の届出の文" if name == "filings" else E.KINDS[name].label


def absent(numbers: Iterable[int], gaps: dict[str, str]) -> dict[int, str]:
    """データを、まだ 1 日分も取っていない番号 → そのことば。"""
    return {n: f"使うデータ（{label(NEEDS[n])}）を、まだ取っていない" for n in numbers if n in NEEDS and NEEDS[n] not in gaps}


__all__ = ["ABOUT", "NEEDS", "TARGETS", "absent", "label"]
