"""別に取るデータを使う 13 個の、計算の前の点検と、止める線（docs/jquants_added.md 5 章）の試験。作った市場だけを使う。"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import checks_extra as K
from cfdbot.added import funds, news_extra, picks_extra
from cfdbot.added import holdings as H
from cfdbot.added import ready as A
from cfdbot.added.found import Found
from tests import added_market as M
from tests import test_added_funds as F
from tests import test_added_news_extra as E
from tests import test_added_picks_extra as X


def run(fn, w, *numbers, prices=None) -> tuple[Found, str]:
    """点検の 1 つを動かす。返り値: 点検の答えと、行をつないだ文字。"""
    out = Found()
    plans = {n: (picks_extra.PLANS | news_extra.PLANS | funds.PLANS)[n](w) for n in numbers}
    fn(SimpleNamespace(w=w, funds=prices or {}), plans, out)
    return out, "\n".join(out.lines)


def test_only_the_months_wholly_inside_the_data_are_counted():
    of = lambda a, z, since="2013-12": K.whole_months(M.world_of(*[M.flat(pd.bdate_range(a, z), ["10000"])] * 2), since).astype(str).tolist()
    assert of("2024-12-24", "2025-03-14") == ["2025-01", "2025-02"] and of("2025-01-02", "2025-02-27") == ["2025-01", "2025-02"]      # 端の平日が 1 日だけ欠けるのは、休み
    assert of("2025-01-03", "2025-02-26") == [] and of("2024-12-24", "2025-03-31", "2025-03") == ["2025-03"] and of("2024-12-24", "2025-03-31", "2025-06") == []


def stops(out: Found) -> list[tuple[int, ...]]:
    return [n for n, _ in out.stops]


# --------------------------------------------------------------------------- くわしい決算（4・5・6）
def books(less: float = 0.0, ifrs: int = 0):
    """3 年分の本決算。2009 年は、くわしい決算が半分しか無い。2011 年は、less の割合の会社で、流動資産が空。始めの ifrs 社は、国際会計基準。"""
    n, docs, details = X.N, [], []
    for y in (2009, 2010, 2011):
        for i in range(n):
            docs.append(X.annual(i, y, TA=4e9, Eq=3e9, NP=100, CFO=150, Sales=2000 + y))
            if y == 2009 and i % 2:
                continue
            ca = {} if y == 2011 and i < less * n else {"Current_assets": 1e9 + i * 1.3e7}
            if i < ifrs:
                x = X.book(i, y, "FYFinancialStatements_Consolidated_IFRS", **{f"{k}_(IFRS)": v for k, v in ca.items()}, **{"Liabilities_(IFRS)": 1})
            else:
                x = X.book(i, y, **ca, Current_liabilities=5e8, Noncurrent_liabilities=5e8, Investment_securities=1, Other_securities=3)
            details.append(x)
    return X.world(X.YEARS, docs=docs, tables={"details": pd.DataFrame(details)})


def test_the_detailed_accounts_are_counted_by_year_and_by_accounting_rule():
    out, text = run(K.books, books(ifrs=20), 4, 5, 6)
    assert "行のある割合: 2009 50.4%・2010 100%・2011 100%" in text and not out.stops
    assert "流動資産の、埋まっている割合: 2009 50.4%・2010 100%・2011 100%（会計の決まりごと: 日本 100%・IFRS 100%）" in text
    assert "固定負債の、埋まっている割合: 2009 42.4%・2010 84.0%・2011 84.0%（会計の決まりごと: 日本 100%・IFRS 0%）" in text
    assert "売上総利益の、埋まっている割合: 2009 0%・2010 0%・2011 0%" in text
    assert "流動資産 ← Current assets 263・Current assets (IFRS) 50" in text and "使わなかった名前: Other securities 263" in text
    assert "投資有価証券の科目のある会社の割合: 2009 84.1%・2010 84.0%・2011 84.0% → 足す" in text
    assert "比が 1 を超えた会社の数: 2009 24・2010 48・2011 48（20 社まで足した年: 無い）" in text       # 比 ＝ 0.013 × 番号
    assert "数えられた項目の数（7 つに満たなければ、選ばない）: 6 が 42・8 が 8" in text                # 安い 25 社 ＝ 始めの 25 社: 20 社は国際会計基準・2 社は 2009 年の分が無い


def test_a_year_with_too_few_current_assets_stops_the_three_numbers():
    out, text = run(K.books, books(less=0.31), 4, 5, 6)
    assert stops(out) == [(4, 5, 6)] and "2011 68.8%" in out.stops[0][1] and "2009" not in out.stops[0][1]
    assert not run(K.books, books(less=0.29), 4, 5, 6)[0].stops


# --------------------------------------------------------------------------- 決算の予定日（15）
def test_the_time_from_the_first_schedule_to_the_result_is_counted_in_business_days():
    docs, tables = E.early({0: E.plan_of(0, "2015-01-20", "2015-02-05"), 1: None}, {0: "2015-02-05", 2: ""})
    out, text = run(K.schedules, E.world(docs, tables=tables), 15)
    assert not out.stops and "最初の予定の数: 2015 29" in text and "実際の発表と結べた割合: 2015 96.6%" in text and "去年の同じ四半期の発表と結べた割合: 2015 100%" in text
    assert "公表から予定の日まで（営業日）: 1 割目 17・まん中 17・9 割目 17" in text and "公表から実際の発表まで（営業日）: 1 割目 17・まん中 17・9 割目 17" in text
    assert "早さ（同じ四半期の会社のまん中との差）: 7 日以上早い 1・1〜6 日早い 0・同じ 28・1〜6 日遅い 0・7 日以上遅い 0・決められない 0" in text
    docs, tables = E.early({}, day="2015-01-29")
    assert not run(K.schedules, E.world(docs, tables=tables), 15)[0].stops                 # 02-12 まで、ちょうど 10 営業日
    docs, tables = E.early({}, day="2015-01-30")
    out, _ = run(K.schedules, E.world(docs, tables=tables), 15)
    assert stops(out) == [(15,)] and "まん中が 9 営業日" in out.stops[0][1]


# --------------------------------------------------------------------------- 信用の残り（26）・売り買いの内わけ（28）
def test_a_year_with_too_few_margin_records_stops_that_number():
    def some(d):
        x = X.UP + 1
        x[:25 if d.year != 2013 else 26] = np.nan                                     # 125 社のうち 25 社（8 割は届く）・2013 年は 26 社
        return x
    w = X.world(tables={"margin": X.margin(some)})
    X.shares(w)
    out, text = run(K.margins, w, 26)
    assert stops(out) == [(26,)] and "2013 79.2%" in out.stops[0][1] and "2012" not in out.stops[0][1]
    assert "週の数: 2011 13・2012 52・2013 52・2014 53" in text and "記録のある割合: 2012 80.0%・2013 79.2%・2014 80.0%" in text


def test_a_year_with_too_few_daily_breakdowns_stops_that_number():
    w = X.world(X.LATER)
    have = np.ones((len(X.LATER), X.N), dtype=bool)
    have[:, :25] = False
    have[w.first("2016-01"):, 25] = False
    w.more = M.more(breakdown=X.trades(w, 20.0, have=have))
    out, text = run(K.breakdowns, w, 28)
    assert stops(out) == [(28,)] and "2016" in out.stops[0][1] and "2015" not in out.stops[0][1] and "記録のある日の数: 2015 259・2016 130" in text


# --------------------------------------------------------------------------- 空売りの報告（27）
def short_world(ratio=0.006, skip: str = "", notes: str = "", many: int = 3):
    months = pd.period_range("2013-11", "2014-12", freq="M").astype(str)
    rows = [X.short(i, f"{m}-08", f"{m}-12", ratio + i * 0.001, notes=notes) for m in months if m != skip for i in range(many)]
    return X.world(tables={"shorts": pd.DataFrame(rows)})


def test_the_short_reports_must_come_every_month_and_be_written_in_a_known_way():
    out, text = run(K.shorts, short_world(notes="山田ファンドの報告を訂正（取消）"), 27)
    assert not out.stops and "報告の数: 2013 6・2014 36" in text and "まん中 0.007・いちばん小さい値 0.006 → 0.5% は 0.005 と書いてある" in text
    assert "書き込みのある報告 42。言葉ごとの数: 取消 42・訂正 42" in text and "どの言葉も無い書き込み 0" in text and "山田" not in text
    out, text = run(K.shorts, short_world(ratio=0.6, notes="ふつうの言葉"), 27)
    assert not out.stops and "0.5 と書いてある" in text and "どの言葉も無い書き込み 42" in text
    out, _ = run(K.shorts, short_world(ratio=0.1), 27)
    assert stops(out) == [(27,)] and "どちらの書き方とも言えない" in out.stops[0][1]
    out, _ = run(K.shorts, short_world(skip="2014-07"), 27)
    assert stops(out) == [(27,)] and "1 件も無い月がある: 2014-07" in out.stops[0][1]


# --------------------------------------------------------------------------- 投資信託（29・37）
def fund_of(index, paid=(), start: int = 0) -> A.Fund:
    line = np.full(len(index) + 1, 100.0)
    line[:start] = np.nan
    return A.Fund(line, line, pd.DatetimeIndex(paid))


LONG = pd.bdate_range("2008-05-07", "2010-06-30")


def test_the_weeks_without_a_foreign_purchase_are_counted_by_year():
    values = [10] * 116                                                               # 2008-04-07 の週から。いちばん後ろの週の公表は、2010-07-01
    for k in (50, 55, 60):
        values[k] = None
    paid = {A.FUND: fund_of(LONG, ["2008-07-10", "2009-07-09"])}
    names = F.weeks("2008-04-07", [1] * 5, section="TSEMothers")
    out, text = run(K.investors, F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", values) + names)), 29, prices=paid)
    assert not out.stops and "抜けた週: 2008 0・2009 3・2010 0" in text and "TSE1st 113" in text and "TSEMothers 5" in text and "1306.T の分配金の回数: 2008 1・2009 1・2010 0" in text
    values[65] = None
    out, _ = run(K.investors, F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", values))), 29, prices=paid)
    assert stops(out) == [(29,)] and "2009 4" in out.stops[0][1]


def test_a_fund_without_its_distribution_or_its_price_stops_its_number():
    w = F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", [10] * 116)))
    for prices, words in (({A.FUND: fund_of(LONG, ["2008-07-10"])}, "分配金の記録が 1 回も無い年がある: 2009"), ({}, "1306.T の日足がまだ無くて"),
                          ({A.FUND: fund_of(LONG, ["2008-07-10", "2009-07-09"], start=40)}, "数え始める日（2008-06-02）に、まだ 1306.T の値段が無い")):
        out, _ = run(K.investors, w, 29, prices=prices)
        assert stops(out) == [(29,)] and words in out.stops[0][1]


def test_the_weeks_without_an_option_price_are_counted_by_year():
    prices = {A.NIKKEI: fund_of(F.NEW, ["2017-07-10", "2017-10-10"])}                 # 数え始めるのは 2017-08-07
    bad = {f"{d:%Y-%m-%d}": ("", 20) if k % 2 else (25, 0) for k, d in enumerate(d for d in F.FRIDAYS if d.year == 2017)}
    five, six = (dict(list(bad.items())[10:10 + n]) for n in (5, 6))
    table = F.options(five)
    out, text = run(K.options, F.world(F.NEW, options=table), 37, prices=prices)
    assert not out.stops and "空か 0 の週: 2016 0・2017 5・2018 0" in text and "90% から離れている大きさ: まん中 0.00 ポイント・いちばん大きいもの 0.00 ポイント" in text
    assert "100% から離れている大きさ: まん中 0.62 ポイント" in text and "1321.T の分配金の回数: 2017 1・2018 0" in text
    out, _ = run(K.options, F.world(F.NEW, options=F.options(six)), 37, prices=prices)
    assert stops(out) == [(37,)] and "2017 6" in out.stops[0][1]
    gone = table[~table["Date"].isin(list(bad)[20:21])]                                # その週の行そのものが無くても、数える
    assert stops(run(K.options, F.world(F.NEW, options=gone), 37, prices=prices)[0]) == [(37,)]


# --------------------------------------------------------------------------- 大株主（30）・大量保有（31・32）・持ち合い（33）
@pytest.mark.parametrize(("matched", "stopped"), [(50, False), (49, True)])
def test_too_few_listed_parents_stop_the_number(matched, stopped):
    rows = [X.held_by(i, "親の会社" if i < matched else "だれか", 0.6 if i < matched + 10 else 0.2, sub=f"{y}-06-28", per=f"{y}-03-31") for y in (2016, 2017, 2018) for i in range(X.N - 5)]
    lists = M.lists_of(X.AGES, [M.code(i) for i in range(X.N)], edit=lambda day, df: df.assign(name=["親の会社" if i == 124 else x for i, x in enumerate(df["name"])]))
    value = np.full((len(X.AGES), X.N), 1e9)
    value[:, 0] = 0                                                                   # 売り買いの無い会社も、数に入れる（売買代金の線を当てる前）
    out, text = run(K.holders, X.world(X.AGES, tables={"holders": pd.DataFrame(rows)}, lists=lists, value=value), 30)
    assert "大株主の表がある会社: 2016 120・2017 120・2018 120" in text and f"半分以上を持つ株主がいる会社: 2016 {matched + 10}" in text
    assert f"そのうち、上場会社の名前と合った会社: 2016 {matched}（" in text
    assert stops(out) == ([(30,)] if stopped else []) and (not stopped or "2016 49" in out.stops[0][1])


def reports(row, months: dict[str, int], days: int = 20) -> list[dict]:
    """月ごとに、同じ数の報告書。"""
    return [row(i % E.N, f"{m}-{1 + i % days:02d}") for m, n in months.items() for i in range(n)]


SHORT = pd.bdate_range("2021-03-01", "2022-06-15")
MONTHS = [str(m) for m in pd.period_range("2021-08", "2022-05", freq="M")]


def test_the_filings_are_counted_by_month_with_their_marks():
    many = dict.fromkeys(MONTHS, 40) | {"2022-06": 5}                                 # 終わりの月は、まだ途中
    rows = [E.told(0, "2021-07-05", status="gone")] * 3 + reports(lambda i, d: E.told(i, d, proposal=[H.SIGN, H.DENIED, H.NONE][min(i, 2)], purpose=[H.NONE, H.SIGN, H.DENIED, H.NONE][min(i, 3)]), many)
    out, text = run(K.texts, E.world(index=SHORT, tables={"filings": pd.DataFrame(rows)}), 31)
    assert not out.stops and "新しい報告書の数: 2021-07 3・2021-08 40" in text and "読めなかった数: 2021-07 3" in text and "数え始める月: 2021-08" in text
    assert "重要提案行為等の欄: 印 21・打ち消し 21・書き込みなし 363" in text and "保有目的の欄: 印 21・打ち消し 21・書き込みなし 363" in text and "どちらかに印のある報告書: 2021 20・2022 22" in text
    rows += [E.told(3, "2022-03-07", status="bad")] * 3
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": pd.DataFrame(rows)}), 31)
    assert stops(out) == [(31,)] and "95% に届かない月がある: 2022-03 40／43" in out.stops[0][1]
    few = pd.DataFrame(reports(lambda i, d: E.told(i, d), many | {"2022-02": 29}))
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": few}), 31)
    assert stops(out) == [(31,)] and "30 件に届かない月がある: 2022-02 29" in out.stops[0][1]
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": few.assign(Status="bad")}), 31)
    assert stops(out) == [(31,)] and "本文のそろっている月が無い" in out.stops[0][1]


def test_the_large_holdings_are_counted_by_month_with_the_named_owners():
    who = lambda i, d: E.large(i, d, "エフィッシモ" if i == 0 else "だれか") | {"DocId": f"{d}{i}"}
    many = dict.fromkeys(MONTHS, 30) | {"2021-07": 2, "2022-06": 5}
    out, text = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, many))}), 32)
    assert not out.stops and "新しい報告書の数: 2021-07 2・2021-08 30" in text and "一覧の名前の株主の報告書: 2021 6・2022 6" in text
    out, _ = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, many | {"2021-12": 29}))}), 32)
    assert stops(out) == [(32,)] and "2021-12 29" in out.stops[0][1]
    none = {m: n for m, n in many.items() if m != "2022-01"}
    out, _ = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, none))}), 32)
    assert stops(out) == [(32,)] and "2022-01 0" in out.stops[0][1]


@pytest.mark.parametrize(("ready", "stopped"), [(38, False), (37, True)])
def test_too_few_companies_with_two_years_of_cross_holdings_stop_the_number(ready, stopped):
    rows = {i: [] for i in range(ready + 5, X.N)}
    rows |= {i: [X.crossed(i, 2020, (10, 5), (3, 1)), X.crossed(i, 2021, (9, 100))] for i in range(ready, ready + 5)}      # 子会社の欄が、片方の年だけ
    w = X.cross_world(rows)
    out, text = run(K.cross, w, 33)
    assert f"報告書の数: 2020 {ready + 5}・2021 {ready + 5}" in text and f"2 年つづけて表のある会社: 2021 {ready + 5}" in text and "片方の年だけ空の欄がある会社: 2021 5" in text
    assert (stops(out) == [(33,)] and "2021" in out.stops[0][1]) if stopped else ("2021" not in "".join(why for _, why in out.stops))
