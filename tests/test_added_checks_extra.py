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
from tests.test_added_company import doc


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
def books(less: float = 0.0, ifrs: int = 0, year: int = 2011, most: int = 125, **kw):
    """3 年分の本決算。2009 年は、くわしい決算が半分（番号の most まで）しか無い。year 年は、less の割合の会社で、流動資産が空。始めの ifrs 社は、国際会計基準。"""
    n, details = X.N, []
    docs = [doc("2010-08-05", "1Q", "2011-03-31", code=M.code(i), no=f"q{i}", ShOutFY=1e6, TA=4e9, Eq=3e9) for i in range(n)]      # 四半期の短信は、数えない
    for y in (2009, 2010, 2011):
        for i in range(n):
            docs.append(X.annual(i, y, TA=4e9, Eq=3e9, NP=100, CFO=150, Sales=2000 + y))
            if y == 2009 and (i % 2 or i > most):
                continue
            ca = {} if y == year and i < less * n else {"Current_assets": 1e9 + i * 1.3e7}
            if i < ifrs:
                x = X.book(i, y, "FYFinancialStatements_Consolidated_IFRS", **{f"{k}_(IFRS)": v for k, v in ca.items()}, **{"Liabilities_(IFRS)": 1})
            else:
                x = X.book(i, y, **ca, Current_liabilities=5e8, Noncurrent_liabilities=5e8, Investment_securities=1, Other_securities=3, **({f"Item_{k}": 1 for k in range(45)} if (i, y) == (99, 2010) else {}))
            details.append(x)
    return X.world(X.YEARS, docs=docs, tables={"details": pd.DataFrame(details)}, **kw)


def test_the_detailed_accounts_are_counted_by_year_and_by_accounting_rule():
    out, text = run(K.books, books(ifrs=20), 4, 5, 6)
    assert "行のある割合: 2009 50.4%・2010 100%・2011 100%" in text and not out.stops
    assert "流動資産の、埋まっている割合: 2009 50.4%・2010 100%・2011 100%（会計の決まりごと: 日本 100%・IFRS 100%）" in text
    assert "固定負債の、埋まっている割合: 2009 42.4%・2010 84.0%・2011 84.0%（会計の決まりごと: 日本 100%・IFRS 0%）" in text
    assert "売上総利益の、埋まっている割合: 2009 0%・2010 0%・2011 0%" in text
    assert "流動資産 ← Current assets 263・Current assets (IFRS) 50" in text and "使わなかった名前: Other securities 263・Item 0 1・" in text
    assert "Item 38 1・ほか 6 種類" in text                                            # 40 種類まで
    assert "投資有価証券の科目のある会社の割合: 2009 84.1%・2010 84.0%・2011 84.0% → 足す" in text
    assert "JM-4 仲間に入れない会社の数（流動資産が空か、書類が無い／流動資産が総資産より多い）: 2009 62／0・2010 0／0・2011 0／0" in text
    assert "比が 1 を超えた会社の数: 2009 24・2010 48・2011 48（20 社まで足した年: 無い）" in text       # 比 ＝ 0.013 × 番号
    assert "数えられた項目の数（7 つに満たなければ、選ばない）: 6 が 42・8 が 8" in text                # 安い 25 社 ＝ 始めの 25 社: 20 社は国際会計基準・2 社は 2009 年の分が無い
    assert "比が 1 を超えた会社の数: 2009 20・" in (text := run(K.books, books(most=116), 5)[1]) and "足した年: 無い" in text
    assert "比が 1 を超えた会社の数: 2009 19・" in (text := run(K.books, books(most=115), 5)[1]) and "足した年: 2009）" in text


def test_companies_with_more_current_assets_than_total_assets_are_counted():
    docs = [X.annual(i, 2010, TA=4e9 if i % 5 else 1e9, Eq=5e8) for i in range(X.N)]
    details = [X.book(i, 2010, **({} if i < 3 else {"Current_assets": 1e9 + (i == 4 or i % 5 == 0)})) for i in range(X.N)]
    w = X.world(X.YEARS, docs=docs, tables={"details": pd.DataFrame(details)})
    assert "（流動資産が空か、書類が無い／流動資産が総資産より多い）: 2009 125／0・2010 3／24・" in run(K.books, w, 4)[1]      # 総資産 10 億円の 25 社のうち、始めの 1 社は空


def test_a_year_with_too_few_current_assets_stops_the_three_numbers():
    out, text = run(K.books, books(less=0.31), 4, 5, 6)
    assert stops(out) == [(4, 5, 6)] and "2011 68.8%" in out.stops[0][1] and "2009" not in out.stops[0][1]
    assert not run(K.books, books(less=0.29), 4, 5, 6)[0].stops
    assert "2010 68.8%" in run(K.books, books(less=0.31, year=2010), 4, 5, 6)[0].stops[0][1]
    banks = M.lists_of(X.YEARS, X.CODES, sector=["7050"] * 39 + ["3650"] * (X.N - 39))      # 流動資産の無いのが、対象でない銀行だけ
    assert not run(K.books, books(less=0.31, lists=banks), 4, 5, 6)[0].stops
    large = M.lists_of(X.YEARS, X.CODES, size=["TOPIX Mid400"] * 39 + ["TOPIX Small 1"] * (X.N - 39))      # 流動資産の無いのが、大きい会社だけ・売買の少ない会社だけ
    assert run(K.books, books(less=0.31, lists=large), 4, 5, 6)[0].stops[0][1].endswith("届かない年がある: JM-6 は 2011 68.8%")
    quiet = np.full((len(X.YEARS), X.N), 1e9)
    quiet[:, :39] = 1e7
    assert run(K.books, books(less=0.31, value=quiet), 4, 5, 6)[0].stops[0][1].endswith("届かない年がある: JM-5 は 2011 68.8%")
    late = X.world(X.YEARS[X.YEARS >= "2010-05-03"], docs=[X.annual(i, 2010) for i in range(X.N)])                 # 2010 年の 6 月は、日足が 60 日に足りず、対象の会社が無い
    assert "2010" not in run(K.books, late, 4, 5, 6)[0].stops[0][1]


# --------------------------------------------------------------------------- 決算の予定日（15）
def test_the_time_from_the_first_schedule_to_the_result_is_counted_in_business_days():
    docs, tables = E.early({0: E.plan_of(0, "2015-01-20", "2015-02-05"), 1: None, 3: E.plan_of(3, "2015-01-20", "2015-02-19")}, {0: "2015-02-05", 2: ""})
    tables["earnings"] = pd.concat([tables["earnings"], pd.DataFrame([E.plan_of(9, "2014-09-30", "2014-11-12", "2Q"),      # 使う始まりの日より前の公表は、数えない
                                                                      E.plan_of(9, "2015-01-21", ""), E.plan_of(9, "2015-01-21", "2015-02-12") | {"FYE": "月末"}])])
    out, text = run(K.schedules, E.world(docs, tables=tables), 15)
    assert not out.stops and "最初の予定の数: 2015 29" in text and "実際の発表と結べた割合: 2015 96.6%" in text and "去年の同じ四半期の発表と結べた割合: 2015 100%" in text
    assert "公表から予定の日まで（営業日）: 1 割目 17・まん中 17・9 割目 17" in text and "公表から実際の発表まで（営業日）: 1 割目 17・まん中 17・9 割目 17" in text
    assert f"  取った行 {len(tables['earnings'])}・予定の日が空の行 {(tables['earnings']['SchDate'] == '').sum()}・四半期の終わりを読めない行 1\n" in text and (tables["earnings"]["SchDate"] == "").sum() > 0
    assert "早さ（同じ四半期の会社のまん中との差）: 7 日以上早い 1・1〜6 日早い 0・同じ 27・1〜6 日遅い 0・7 日以上遅い 1・決められない 0" in text
    assert "  同じ会社が、同じ日に、2 つ以上の四半期の最初の予定を出した数: 無い" in text
    more = [E.plan_of(i, "2015-01-20", "2015-05-13", "FY") for i in (5, 6)] + [E.plan_of(7, "2015-01-21", "2015-05-13", "FY")]      # 7 は、別の日
    text = run(K.schedules, E.world(docs, tables={"earnings": pd.concat([tables["earnings"], pd.DataFrame(more)])}), 15)[1]
    assert "  同じ会社が、同じ日に、2 つ以上の四半期の最初の予定を出した数: 2015 2" in text


def test_too_short_a_notice_stops_the_number():
    of = lambda day, done: run(K.schedules, E.world(*(lambda docs, tables: (docs, E.INDEX, tables))(*E.early({}, done, day))), 15)[0]
    every = range(E.N)
    assert not of("2015-01-30", dict.fromkeys(every, "2015-02-13")).stops              # 予定（02-12）ではなく、実際の発表まで。ちょうど 10 営業日
    out = of("2015-01-30", dict.fromkeys(every, "2015-02-12"))
    assert stops(out) == [(15,)] and "まん中が 9 営業日" in out.stops[0][1]
    assert not of("2015-01-20", dict.fromkeys(range(16), "")).stops                    # まだ発表の無い会社は、数に入れない
    out = of("2015-01-20", dict.fromkeys(every, ""))
    assert stops(out) == [(15,)] and "まん中が 0 営業日" in out.stops[0][1]


# --------------------------------------------------------------------------- 信用の残り（26）・売り買いの内わけ（28）
def test_a_year_with_too_few_margin_records_stops_that_number():
    value = np.full((len(X.INDEX), X.N), 1e9)
    value[:, 120:] = 0                                                                # 後ろの 5 社は、対象ではない（記録はある）。始めの 30 社は、大きい会社
    lists = M.lists_of(X.INDEX, X.CODES, size=["TOPIX Mid400"] * 30 + ["TOPIX Small 1"] * (X.N - 30))

    def of(lost, since: str = "2011-10-01"):
        def some(d):
            x = X.UP + 1
            x[:lost(d)] = np.nan
            return x
        w = X.world(tables={"margin": X.margin(some, [d for d in X.week_ends(X.INDEX) if d >= pd.Timestamp(since)])}, value=value, lists=lists)
        X.shares(w)
        return run(K.margins, w, 26)
    out, text = of(lambda d: 24 if d.year != 2013 else 25)                            # 120 社のうち 24 社（8 割は届く）・2013 年は 25 社
    assert stops(out) == [(26,)] and "2013 79.2%" in out.stops[0][1] and "2012" not in out.stops[0][1]
    assert "週の数: 2011 13・2012 52・2013 52・2014 53" in text and "記録のある割合: 2012 80.0%・2013 79.2%・2014 80.0%" in text
    assert not of(lambda d: 24)[0].stops
    assert "記録のある割合: 2012 90.9%・2013 100%" in of(lambda d: 0, "2012-03-01")[1]        # 2012-02 の終わりから見る（11 か月のうち 10 か月）


def test_a_year_with_too_few_daily_breakdowns_stops_that_number():
    w = X.world(pd.bdate_range("2014-10-01", "2016-06-30"))
    have = np.ones((len(w.index), X.N), dtype=bool)
    have[:, :25] = have[:w.first("2015-01")] = False
    have[w.first("2016-01"):, 25] = False
    w.more = M.more(breakdown=X.trades(w, 20.0, have=have))
    out, text = run(K.breakdowns, w, 28)
    assert stops(out) == [(28,)] and "2016" in out.stops[0][1] and "2015" not in out.stops[0][1] and "記録のある日の数: 2015 261・2016 130" in text


# --------------------------------------------------------------------------- 空売りの報告（27）
def short_world(ratio=0.006, skip: str = "", notes: str = "", many: int = 3):
    months = pd.period_range("2013-11", "2014-12", freq="M").astype(str)
    rows = [X.short(i, f"{m}-08", f"{m}-12", ratio + i * 0.001, notes=notes) for m in months if m != skip for i in range(many)]
    return X.world(tables={"shorts": pd.DataFrame(rows)})


def test_the_short_reports_must_come_every_month_and_be_written_in_a_known_way():
    out, text = run(K.shorts, short_world(notes="山田ファンドの報告を訂正（取消）"), 27)
    assert not out.stops and "報告の数: 2013 6・2014 36" in text and "まん中 0.007・いちばん小さい値 0.006 → 0.5% は 0.005 と書いてある" in text
    assert "書き込みのある報告 42。言葉ごとの数: 取消 42・訂正 42" in text and "どの言葉も無い書き込み 0" in text and "山田" not in text
    out, text = run(K.shorts, short_world(ratio=0.4, notes="ふつうの言葉", many=1), 27)      # まん中 0.4 からは、0.5 の書き方。月に 1 件でもあればよい
    assert not out.stops and "0.5 と書いてある" in text and "どの言葉も無い書き込み 14" in text
    assert not run(K.shorts, short_world(ratio=0.049, many=1), 27)[0].stops
    for ratio in (0.05, 0.399):
        out, _ = run(K.shorts, short_world(ratio=ratio, many=1), 27)
        assert stops(out) == [(27,)] and "どちらの書き方とも言えない" in out.stops[0][1]
    for month in ("2013-12", "2014-07"):
        out, _ = run(K.shorts, short_world(skip=month), 27)
        assert stops(out) == [(27,)] and f"1 件も無い月がある: {month}" in out.stops[0][1]


def test_reports_without_a_readable_share_are_counted():
    t = pd.concat(short_world().pieces("shorts"))
    blank = pd.DataFrame([X.short(1, "2014-03-08", "2014-03-12", "", notes=n) for n in ("取消", "", "義務消失")])
    out, text = run(K.shorts, X.world(tables={"shorts": pd.concat([t, blank], ignore_index=True)}), 27)
    assert not out.stops and "割合が読めない報告 3（うち、取り消す記録 1）" in text and "まん中 0.007・いちばん小さい値 0.006" in text
    out, _ = run(K.shorts, X.world(tables={"shorts": blank}), 27)
    assert stops(out) == [(27,)] and "読める割合が 1 件も無い" in out.stops[0][1]


def test_a_month_with_only_unreadable_short_reports_stops_the_number():
    t = pd.concat(short_world().pieces("shorts"), ignore_index=True)
    july = t["DiscDate"].str.startswith("2014-07")
    out, _ = run(K.shorts, X.world(tables={"shorts": t.assign(ShrtPosToSO=t["ShrtPosToSO"].astype(object).mask(july, ""))}), 27)
    assert july.any() and stops(out) == [(27,)] and "割合の読める空売りの報告が 1 件も無い月がある: 2014-07" in out.stops[0][1]


def test_the_share_of_companies_with_a_recent_short_report_is_shown_by_year():
    rows = [X.short(i, "2013-12-10", "2013-12-12", 0.006) for i in range(25)] + [X.short(i, "2014-06-10", "2014-07-01", 0.006) for i in range(50)]
    value = np.full((len(X.INDEX), X.N), 1e9)
    value[:, 100:] = 0                                                                # 対象は 100 社
    out, text = run(K.shorts, X.world(tables={"shorts": pd.DataFrame([*rows, X.short(110, "2014-06-10", "2014-07-01", 0.006)])}, value=value), 27)
    months = [25] * 6 + [50] * 4 + [50]                                               # 2014 年の 1〜11 月の終わり（7 月からは、50 社）
    assert f"対象の会社のうち、この 1 年に報告のある会社の割合: 2013 25.0%・2014 {sum(months) / len(months):.1f}%" in text


def test_only_the_notes_that_many_reporters_share_are_shown():
    said = [(k, f"2014/0{k + 1}/05 提出分を訂正") for k in range(5)] + [(k, "義務消失") for k in range(5)] + [(k, "4 人だけの書き込み") for k in range(4)] + [(0, "1 人だけの書き込み")] * 9
    rows = [X.short(1, "2014-03-08", "2014-03-12", 0.006, who=f"売り手{k}", notes=text) for k, text in said]
    out, text = run(K.shorts, X.world(tables={"shorts": pd.DataFrame(rows)}), 27)
    assert "5 人以上に共通する書き込み（数字は 0 にそろえた）: 「義務消失」 5・「0000/00/00 提出分を訂正」 5\n" in text and "だけの" not in text


# --------------------------------------------------------------------------- 投資信託（29・37）
def fund_of(index, paid=(), start: int = 0) -> A.Fund:
    line = np.full(len(index) + 1, 100.0)
    line[:start] = np.nan
    return A.Fund(line, line, pd.DatetimeIndex(paid))


LONG = pd.bdate_range("2008-05-07", "2010-06-30")


def test_the_weeks_without_a_foreign_purchase_are_counted_by_year():
    values = [10] * 114                                                               # 2008-04-07 の週から。終わりの 2 週（06-14 と 06-21 の週）は、まだ公表されていない
    for k in (50, 55, 60):
        values[k] = None
    paid = {A.FUND: fund_of(LONG, ["2008-07-10", "2009-07-09", "2010-07-08"])}        # 日足の終わりより後の分配金は、数えない
    names = F.weeks("2008-04-07", [1] * 5, section="TSEMothers")
    out, text = run(K.investors, F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", values) + names)), 29, prices=paid)
    assert not out.stops and "抜けた週: 2008 0・2009 3・2010 0" in text and "TSE1st 111" in text and "TSEMothers 5" in text and "1306.T の分配金の回数: 2008 1・2009 1・2010 0" in text
    values[65] = None
    out, _ = run(K.investors, F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", values))), 29, prices=paid)
    assert stops(out) == [(29,)] and "2009 4" in out.stops[0][1]


def test_a_fund_without_its_distribution_or_its_price_stops_its_number():
    w = F.world(LONG, investors=pd.DataFrame(F.weeks("2008-04-07", [10] * 116)))
    for prices, words in (({A.FUND: fund_of(LONG, ["2008-07-10"])}, "分配金の記録が 1 回も無い年がある: 2009"),
                          ({A.FUND: fund_of(LONG, ["2008-07-10", "2009-07-09"], start=40)}, "数え始める日（2008-06-02）に、まだ 1306.T の値段が無い")):
        out, _ = run(K.investors, w, 29, prices=prices)
        assert stops(out) == [(29,)] and words in out.stops[0][1]
    assert not run(K.investors, w, 29, prices={})[0].stops                            # 日足そのものが無いことは、投資信託の行（checks.say_funds）が言う


@pytest.mark.parametrize(("first", "last", "since", "words"), [
    ("2008-07-01", "2010-06-30", 0, "1 回も無い年がある: 2008"), ("2008-07-02", "2010-06-30", 0, ""),                # 7 月が、まるごと入っている年だけ
    ("2009-08-03", "2010-07-30", 0, ""), ("2009-08-03", "2010-08-02", 0, "1 回も無い年がある: 2010"),
    ("2008-07-02", "2010-06-30", 1, "まだ 1306.T の値段が無い"), ("2008-07-02", "2010-06-30", -1, ""), ("", "2010-06-30", 0, "数え始められない")])
def test_what_is_asked_of_a_fund(first, last, since, words):
    """since ＝ 数え始める日から、何営業日後に、はじめて値段があるか（負なら、前から）。"""
    index = pd.bdate_range("2008-05-07", last)
    row = int(index.searchsorted(pd.Timestamp(first))) if first else len(index)
    out, plan = Found(), funds.Switch(A.FUND, np.zeros(len(index), dtype=bool), np.zeros(0, dtype=np.int64), row)
    K.prices(SimpleNamespace(w=SimpleNamespace(index=index), funds={A.FUND: fund_of(index, ["2009-07-09"], start=row + since)}), 29, plan, out)
    assert stops(out) == ([(29,)] if words else []) and (not words or words in out.stops[0][1])


def test_the_weeks_without_an_option_price_are_counted_by_year():
    prices = {A.NIKKEI: fund_of(F.NEW, ["2017-07-10", "2017-10-10"])}                 # 数え始めるのは 2017-08-07
    bad = {f"{d:%Y-%m-%d}": ("", 20) if k % 2 else (25, 0) for k, d in enumerate(d for d in F.FRIDAYS if d.year == 2017)}
    five, six = (dict(list(bad.items())[10:10 + n]) for n in (5, 6))
    table = F.options(five)
    longer = pd.bdate_range(F.NEW[0], "2018-07-03")                                    # 終わりの週は、まだ途中（この週の分は、まだ無い）
    out, text = run(K.options, F.world(longer, options=table), 37, prices={A.NIKKEI: fund_of(longer, prices[A.NIKKEI].paid)})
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
    def edit(day, df):
        df["name"] = ["親の会社" if i == 124 else x for i, x in enumerate(df["name"])]
        return df.drop(index=119) if day >= pd.Timestamp("2017-07-31") else df        # 2017 年の 7 月に、上場をやめた会社
    lists = M.lists_of(X.AGES, X.CODES, edit=edit)
    value = np.full((len(X.AGES), X.N), 1e9)
    value[:, 0] = 0                                                                   # 売り買いの無い会社も、数に入れる（売買代金の線を当てる前）
    out, text = run(K.holders, X.world(X.AGES, tables={"holders": pd.DataFrame(rows)}, lists=lists, value=value), 30)
    assert "大株主の表がある会社: 2016 120・2017 119・2018 119" in text and f"半分以上を持つ株主がいる会社: 2016 {matched + 10}" in text
    assert f"そのうち、上場会社の名前と合った会社: 2016 {matched}（" in text and "20 時より後なので、次の日に回した報告書: 無い" in text
    assert stops(out) == ([(30,)] if stopped else []) and (not stopped or "2016 49" in out.stops[0][1])
    out, _ = run(K.holders, X.world(X.AGES[X.AGES < "2016-07-01"], tables={"holders": pd.DataFrame(rows)}), 30)
    assert stops(out) == [(30,)] and "見る年が無い" in out.stops[0][1]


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
    assert "20 時より後なので、次の日に回した報告書: 無い" in text
    late = pd.DataFrame([r | {"SubTime": "20:30" if k % 4 == 0 else "20:00"} for k, r in enumerate(rows)])
    assert f"20 時より後なので、次の日に回した報告書: {(len(rows) + 3) // 4}" in run(K.texts, E.world(index=SHORT, tables={"filings": late}), 31)[1]
    assert "重要提案行為等の欄: 印 21・打ち消し 21・書き込みなし 363" in text and "保有目的の欄: 印 21・打ち消し 21・書き込みなし 363" in text and "どちらかに印のある報告書: 2021 20・2022 22" in text
    assert "うち、会社を丸ごと買い取る人の届出（非公開化・完全子会社化が目的）: 無い" in text
    bids = pd.DataFrame([r | {"Bid": H.BID if k % 2 else ""} for k, r in enumerate(rows)])
    want = bids[(bids["Bid"] == H.BID) & ((bids["Proposal"] == H.SIGN) | (bids["Purpose"] == H.SIGN))]["SubDate"].str[:4].value_counts()
    assert f"（非公開化・完全子会社化が目的）: 2021 {want['2021']}・2022 {want['2022']}" in run(K.texts, E.world(index=SHORT, tables={"filings": bids}), 31)[1]
    lost = lambda n: pd.DataFrame(reports(lambda i, d: E.told(i, d), many | {"2022-03": 38}) + [E.told(3, "2022-03-07", status="bad")] * n)
    assert not run(K.texts, E.world(index=SHORT, tables={"filings": lost(2)}), 31)[0].stops        # ちょうど 95%
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": lost(3)}), 31)
    assert stops(out) == [(31,)] and "95% に届かない月がある: 2022-03 38／41" in out.stops[0][1]
    after = lambda day: pd.DataFrame(reports(lambda i, d: E.told(i, d), many) + [E.told(3, day, status="bad")] * 3)      # 日足の終わり（2022-06-15）の月までを見る
    assert not run(K.texts, E.world(index=SHORT, tables={"filings": after("2022-07-01")}), 31)[0].stops
    assert "2022-06 5／8" in run(K.texts, E.world(index=SHORT, tables={"filings": after("2022-06-30")}), 31)[0].stops[0][1]
    few = pd.DataFrame(reports(lambda i, d: E.told(i, d), many | {"2021-10": 29}))
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": few}), 31)
    assert stops(out) == [(31,)] and "30 件に届かない月がある: 2021-10 29" in out.stops[0][1]
    out, _ = run(K.texts, E.world(index=SHORT, tables={"filings": few.assign(Status="bad")}), 31)
    assert stops(out) == [(31,)] and "本文のそろっている月が無い" in out.stops[0][1]


def test_the_large_holdings_are_counted_by_month_with_the_named_owners():
    who = lambda i, d: E.large(i, d, "エフィッシモ" if i == 0 else "だれか") | {"DocId": f"{d}{i}"}
    many = dict.fromkeys(MONTHS, 30) | {"2021-07": 2, "2022-06": 5}
    out, text = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, many))}), 32)
    assert not out.stops and "新しい報告書の数: 2021-07 2・2021-08 30" in text and "一覧の名前の株主の報告書: 2021 6・2022 6" in text and "次の日に回した報告書: 無い" in text
    assert "うち、同じ株主 × 同じ会社の最初の 1 回（印を付けるもの）: 2021 1" in text and "最初の 1 回（印を付けるもの）: 2021 1・2022" not in text
    late = pd.DataFrame(reports(who, many)).assign(SubTime="21:00")
    assert f"次の日に回した報告書: {len(late)}" in run(K.large, E.world(index=SHORT, tables={"large": late}), 32)[1]
    for month in ("2021-08", "2021-12"):
        out, _ = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, many | {month: 29}))}), 32)
        assert stops(out) == [(32,)] and f"{month} 29" in out.stops[0][1]
    none = {m: n for m, n in many.items() if m != "2022-01"}
    out, _ = run(K.large, E.world(index=SHORT, tables={"large": pd.DataFrame(reports(who, none))}), 32)
    assert stops(out) == [(32,)] and "2022-01 0" in out.stops[0][1]


@pytest.mark.parametrize(("ready", "stopped"), [(36, False), (35, True)])
def test_too_few_companies_with_two_years_of_cross_holdings_stop_the_number(ready, stopped):
    rows = {i: [] for i in range(ready + 5, X.N)}
    rows |= {i: [X.crossed(i, 2020, (10, 5), (3, 1)), X.crossed(i, 2021, (9, 100))] for i in range(ready, ready + 5)}      # 子会社の欄が、片方の年だけ
    index = X.NEW[X.NEW < "2022-07-01"]
    value = np.full((len(index), X.N), 1e9)
    value[:, 120:] = 0                                                                # 対象の会社は 120 社（36 社で、ちょうど 3 割）
    w = X.cross_world(rows, index=index, value=value)
    out, text = run(K.cross, w, 33)
    assert f"報告書の数: 2020 {ready + 5}・2021 {ready + 5}" in text and f"2 年つづけて表のある会社: 2021 {ready + 5}" in text and "片方の年だけ空の欄がある会社: 2021 5" in text
    assert (stops(out) == [(33,)] and "2021 29.2%" in out.stops[0][1]) if stopped else not out.stops


def test_companies_without_a_figure_of_their_own_are_counted_among_the_pairs():
    rows = {i: [X.crossed(i, 2020, ("", ""), (3, 1)), X.crossed(i, 2021, ("", ""), (2, 1))] for i in range(30)}                # 2 年とも、会社自身の欄が空
    rows |= {i: [X.crossed(i, 2020, (10, 5), (3, 1)), X.crossed(i, 2021, (9, 100), time="20:30")] for i in range(30, 35)}
    out, text = run(K.cross, X.cross_world(rows, index=X.NEW[X.NEW < "2022-07-01"]), 33)
    assert "2 年つづけて表のある会社: 2021 125・そのうち、片方の年だけ空の欄がある会社: 2021 5・会社自身の欄が空の会社: 2021 30・同じ欄に数字のある割合: 2021 72.0%" in text
    assert "20 時より後なので、次の日に回した報告書: 5" in text and not out.stops


def test_the_size_of_cross_holdings_against_equity_is_shown_so_that_a_mixed_unit_can_be_seen():
    rows = {i: [X.crossed(i, 2020, (10, 5)), X.crossed(i, 2021, (9, 500 if i < 100 else 5e5))] for i in range(X.N)}           # 純資産は 1 万。100 社は 5%・25 社は、単位のちがいで 50 倍
    index = X.NEW[X.NEW < "2022-07-01"]
    value = np.full((len(index), X.N), 1e9)
    value[:, 120:] = 0                                                                # 対象でない会社（単位のちがう 5 社）は、数えない
    out, text = run(K.cross, X.cross_world(rows, index=index, value=value), 33)
    assert "持ち合いの額 ÷ 純資産（単位が混ざっていれば、けたの離れた値が並ぶ）: 2021 下から 1 割 0.05・まん中 0.05・上から 1 割 50・1 を超える会社 20" in text and not out.stops
