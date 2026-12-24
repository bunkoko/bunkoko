"""その日までに発表された、いちばん新しい会社の数字（docs/jquants_added.md 1.3・1.4）の試験。作った開示だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot.added import company as C

DAYS = pd.bdate_range("2012-01-02", "2016-12-30")
KINDS = {"1Q": 3, "2Q": 6, "3Q": 9, "FY": 12}
NAMES = {"earn": "EarnForecastRevision", "div": "DividendForecastRevision"}
AMOUNTS = {"NP": 100, "OP": 150, "Sales": 2000, "CFO": 120, "EPS": 10, "TA": 3000, "Eq": 1000, "ShOutFY": 1000, "TrShFY": 0}


def doc(day: str, kind: str, fy: str, time: str = "15:00:00", code: str = "a", no: str = "", style: str = "_Consolidated_JP", **values) -> dict:
    """開示 1 つ（取ったままの形）。kind は 1Q・2Q・3Q・FY・earn（業績予想の修正）・div（配当予想の修正）、fy は決算期の終わりの日。"""
    end = pd.Timestamp(fy)
    start = end + pd.Timedelta(days=1) - pd.DateOffset(years=1)
    row = {"DiscDate": day, "DiscTime": time, "Code": code, "DiscNo": no, "CurFYSt": f"{start:%Y-%m-%d}", "CurFYEn": fy,
           "DocType": NAMES.get(kind) or f"{kind}FinancialStatements{style}"}
    if kind in KINDS:
        last = start + pd.DateOffset(months=KINDS[kind]) - pd.Timedelta(days=1)
        row |= {"CurPerType": kind, "CurPerSt": f"{start:%Y-%m-%d}", "CurPerEn": f"{last:%Y-%m-%d}", **AMOUNTS}
    if kind == "FY":
        row |= {"NxtFYSt": f"{end + pd.Timedelta(days=1):%Y-%m-%d}", "NxtFYEn": f"{end + pd.Timedelta(days=1) + pd.DateOffset(years=1) - pd.Timedelta(days=1):%Y-%m-%d}"}
    return row | values


def frame(docs: list[dict]) -> pd.DataFrame:
    raw = pd.DataFrame(docs)
    for c in C.WANTED:
        if c not in raw:
            raw[c] = ""
    return C.table(raw.fillna("").astype(str))


def market(codes, close: float = 500.0, splits: dict | None = None, gaps: dict | None = None):
    """実際の終値と、分割・併合の係数（1 株を k 株にする日は 1/k）。"""
    raw = pd.DataFrame(close, index=DAYS, columns=list(codes))
    factor = pd.DataFrame(1.0, index=DAYS, columns=list(codes))
    for code, items in (splits or {}).items():
        for day, k in items:
            raw.loc[day:, code] /= k
            factor.loc[day, code] = 1 / k
    for code, (a, b) in (gaps or {}).items():
        raw.loc[a:b, code] = np.nan
    return raw, factor


def company(docs: list[dict], **kw) -> C.Company:
    codes = sorted({d["Code"] for d in docs})
    return C.build(frame(docs), *market(codes, **kw))


def at(c: C.Company, day: str, code: str = "a") -> dict[str, float]:
    j = c.codes.get_loc(code)
    return {k: v[j] for k, v in c.as_of(c.index.get_loc(pd.Timestamp(day))).v.items()}


FY13 = doc("2013-05-10", "FY", "2013-03-31", NP=90, DivAnn=20, NxFNp=110, NxFOP=170, NxFSales=2200, NxFDivAnn=22, NxFEPS=11, NxFNp2Q=50)


# --------------------------------------------------------------------------- 1.3 今期と予想
def test_after_the_annual_result_the_next_year_is_the_current_one():
    got = at(company([FY13]), "2013-06-28")
    assert got["np"] == 90 and got["f_np"] == 110 and got["f_op"] == 170 and got["f_sales"] == 2200 and got["f_eps"] == 11
    assert got["f_div"] == 22 and got["div"] == 20
    assert pd.Timestamp("1970-01-01") + pd.Timedelta(days=int(got["fy_end"])) == pd.Timestamp("2014-03-31")
    empty = at(company([FY13 | {"NxtFYSt": "", "NxtFYEn": ""}]), "2013-06-28")
    assert empty["fy_end"] == got["fy_end"]                          # 次の期の終わりの日が空なら、12 か月後


def test_nothing_is_known_before_the_day_of_the_disclosure():
    c = company([FY13])
    assert np.isnan(at(c, "2013-05-09")["np"]) and at(c, "2013-05-10")["np"] == 90


def test_a_disclosure_after_twenty_oclock_counts_from_the_next_day():
    late, exact, none = (company([FY13 | {"DiscTime": t}]) for t in ("20:00:01", "20:00:00", ""))
    assert np.isnan(at(late, "2013-05-10")["np"]) and at(late, "2013-05-13")["np"] == 90
    assert at(exact, "2013-05-10")["np"] == 90 and at(none, "2013-05-10")["np"] == 90
    assert late.counts["次の日に回した開示"] == 1 and exact.counts["次の日に回した開示"] == 0


def test_the_newest_document_decides_the_forecast_and_an_empty_one_means_none():
    more = [FY13, doc("2013-08-09", "1Q", "2014-03-31", FNP=130, FDivAnn=24)]
    assert at(company(more), "2013-08-30")["f_np"] == 130 and at(company(more), "2013-08-30")["f_div"] == 24
    assert at(company(more), "2013-08-08")["f_np"] == 110
    gone = [*more, doc("2013-10-01", "earn", "2014-03-31", FSales=2300)]          # 純利益の予想を取り下げた
    assert np.isnan(at(company(gone), "2013-10-31")["f_np"]) and at(company(gone), "2013-10-31")["f_sales"] == 2300
    assert at(company(gone), "2013-10-31")["f_div"] == 24                          # 配当の欄の無い修正は、配当の予想を消さない


def test_a_revision_of_only_the_half_year_does_not_touch_the_full_year_and_the_other_way_round():
    c = company([FY13, doc("2013-09-10", "earn", "2014-03-31", FNP2Q=60), doc("2013-09-20", "earn", "2014-03-31", FNP=140)])
    assert at(c, "2013-09-30")["f_np"] == 140 and at(c, "2013-09-30")["f_np_half"] == 60
    assert at(c, "2013-09-10")["f_np"] == 110


def test_a_dividend_revision_changes_the_dividend_only_and_zero_is_a_number():
    c = company([FY13, doc("2013-09-10", "div", "2014-03-31", FDivAnn=0)])
    got = at(c, "2013-09-30")
    assert got["f_div"] == 0 and got["f_np"] == 110
    empty = at(company([FY13, doc("2013-09-10", "div", "2014-03-31")]), "2013-09-30")
    assert np.isnan(empty["f_div"])                                                # 「未定」
    both = at(company([FY13, doc("2013-09-10", "earn", "2014-03-31", FNP=120, FDivAnn=25)]), "2013-09-30")
    assert both["f_div"] == 25                                                     # 業績予想の修正に、配当の欄が入っていれば使う


def test_a_revision_of_the_year_that_ended_leaves_the_current_year_alone():
    c = company([FY13, doc("2013-05-20", "div", "2013-03-31", FDivAnn=99), doc("2013-05-20", "earn", "2013-03-31", FNP=77)])
    got = at(c, "2013-06-28")
    assert got["f_div"] == 22 and got["f_np"] == 110


def test_documents_of_the_same_moment_are_read_revision_first_whatever_their_numbers():
    for a, b in (("1", "2"), ("2", "1")):
        docs = [FY13, doc("2013-08-09", "1Q", "2014-03-31", FNP=130, no=a), doc("2013-08-09", "earn", "2014-03-31", FNP=120, no=b)]
        assert at(company(docs), "2013-08-30")["f_np"] == 130
        assert at(company(docs[::-1]), "2013-08-30")["f_np"] == 130
    later = [FY13, doc("2013-08-09", "1Q", "2014-03-31", FNP=130, time="13:00:00"), doc("2013-08-09", "earn", "2014-03-31", FNP=120, time="15:00:00")]
    assert at(company(later), "2013-08-30")["f_np"] == 120                         # 時刻が違えば、時刻の順
    blank = [FY13, doc("2013-08-09", "1Q", "2014-03-31", FNP=130, time=""), doc("2013-08-09", "earn", "2014-03-31", FNP=120, time="15:00:00")]
    assert at(company(blank), "2013-08-30")["f_np"] == 130                         # 時刻の無いものは、その日の終わり
    night = [*blank[:2], doc("2013-08-09", "earn", "2014-03-31", FNP=120, time="21:00:00")]
    assert at(company(night), "2013-08-09")["f_np"] == 130 and at(company(night), "2013-08-12")["f_np"] == 120


def test_a_company_whose_year_is_too_old_or_too_far_is_not_used():
    c = company([FY13])
    assert at(c, "2014-07-31")["ok"] and not at(c, "2014-08-01")["ok"]             # 今期の終わり（2014-03-31）から 4 か月まで
    odd = company([doc("2013-05-10", "FY", "2014-10-31", NP=90)])                  # 日付の誤り: 今期の終わりが 2015-10-31
    assert not at(odd, "2013-06-28")["ok"]


def test_second_statements_trusts_and_odd_periods_are_not_used():
    again = company([FY13, doc("2013-05-31", "FY", "2013-03-31", NP=55, NxFNp=66)])
    assert at(again, "2013-06-28")["np"] == 90 and again.counts["訂正とみなした決算短信"] == 1
    trust = company([doc("2013-05-10", "FY", "2013-03-31", style="_Consolidated_REIT", NP=90)])
    assert not at(trust, "2013-06-28")["ok"]
    short = doc("2013-12-10", "3Q", "2013-12-31", CurFYSt="2013-04-01", NP=70, FNP=80)
    c = company([FY13, short, doc("2014-05-09", "1Q", "2014-12-31", FNP=140, CurFYSt="2014-01-01", CurPerEn="2014-03-31")])
    assert at(c, "2013-11-29")["ok"] and not at(c, "2013-12-30")["ok"]             # 決算期を変えた会社は、12 か月の期に戻るまで使わない
    assert at(c, "2014-05-30")["ok"] and at(c, "2014-05-30")["f_np"] == 140
    change = company([FY13 | {"NxtFYEn": "2013-12-31"}])                           # 次の期が 9 か月
    assert not at(change, "2013-06-28")["ok"]


def test_consolidated_figures_come_first_and_the_single_company_ones_fill_the_blank():
    c = company([FY13 | {"NP": "", "NCNP": 44, "NxFNp": "", "NxFNCNP": 55, "TA": 3000, "NCTA": 9999}])
    got = at(c, "2013-06-28")
    assert got["np"] == 44 and got["f_np"] == 55 and got["ta"] == 3000


# --------------------------------------------------------------------------- 1.3 実績・財産・1 年の伸び
FY12 = doc("2012-05-10", "FY", "2012-03-31", NP=80, DivAnn=18, TA=2500, Eq=900, ShOutFY=950)
Q13 = doc("2013-08-09", "1Q", "2014-03-31", FNP=130, TA=3300, Eq=1100)


def test_annual_figures_are_dropped_after_400_days_and_assets_after_200():
    c = company([FY13])
    assert at(c, "2014-06-13")["np"] == 90 and np.isnan(at(c, "2014-06-16")["np"])          # 2013-05-10 から 400 日 ＝ 2014-06-14
    assert at(c, "2013-11-26")["ta"] == 3000 and np.isnan(at(c, "2013-11-27")["ta"])        # 200 日 ＝ 2013-11-26


def test_the_newest_statement_gives_assets_and_the_newest_annual_one_gives_results():
    got = at(company([FY12, FY13, Q13]), "2013-08-30")
    assert got["ta"] == 3300 and got["eq"] == 1100 and got["np"] == 90
    assert got["year_ta"] == 3000                                                  # 終わった期の数字を割るときの総資産は、同じ本決算の値
    assert got["before_np"] == 80 and got["before_ta"] == 2500


def test_the_year_before_is_the_one_that_ended_twelve_months_earlier():
    old = doc("2011-05-10", "FY", "2011-03-31", NP=70)
    got = at(company([old, FY13]), "2013-06-28")
    assert got["np"] == 90 and np.isnan(got["before_np"])


def test_growth_compares_with_the_quarter_that_ended_exactly_twelve_months_ago():
    got = at(company([FY12, FY13]), "2013-06-28")
    assert got["g_ta"] == pytest.approx(3000 / 2500 - 1) and got["g_shares"] == pytest.approx(1000 / 950 - 1)
    after = at(company([FY12, FY13, Q13]), "2013-08-30")                           # 去年の第 1 四半期の短信が無い
    assert np.isnan(after["g_ta"]) and np.isnan(after["g_shares"])
    split = company([FY12, FY13], splits={"a": [("2012-10-01", 2)]})                # 途中で 1 株が 2 株に。発表の数は 950 → 1000 のまま
    assert at(split, "2013-06-28")["g_shares"] == pytest.approx(1000 / 1900 - 1)


# --------------------------------------------------------------------------- 1.4 時価総額と分割
def test_market_value_is_the_real_price_times_the_shares_outside_the_company():
    got = at(company([FY13 | {"TrShFY": 100}]), "2013-06-28")
    assert got["cap"] == 500 * 900 and got["price"] == 500
    blank = company([FY13 | {"TrShFY": ""}])
    assert at(blank, "2013-06-28")["cap"] == 500 * 1000 and blank.counts["自分の株の数が空（0 とみなした）"] == 1
    assert at(blank, "2013-06-28")["cap_all"] == 500 * 1000


def test_a_split_after_the_disclosure_multiplies_the_shares():
    c = company([FY13], splits={"a": [("2013-06-20", 2)]})
    assert at(c, "2013-06-19")["cap"] == 500 * 1000 and at(c, "2013-06-20")["cap"] == 250 * 2000


@pytest.mark.parametrize(("printed", "cap"), [(2000, 250 * 2000), (1000, 250 * 2000), (1500, np.nan)])
def test_a_split_between_the_quarter_end_and_the_disclosure_is_judged_by_the_number_before(printed, cap):
    docs = [doc("2013-02-08", "3Q", "2013-03-31"), FY13 | {"ShOutFY": printed}]    # 4 月 2 日に 1 株が 2 株に。書いてある数が、もう新しいか・古いか
    c = company(docs, splits={"a": [("2013-04-02", 2)]})
    assert at(c, "2013-06-28")["cap"] == pytest.approx(cap, nan_ok=True)
    assert at(c, "2013-04-30")["cap"] == 250 * 2000
    assert c.counts["株の数が決められない決算短信"] == (1 if np.isnan(cap) else 0)
    assert c.counts["分割をはさんで株の数を直した決算短信"] == (1 if printed == 1000 else 0)
    assert c.counts["分割をはさんだが、もう分割の後の株の数だった決算短信"] == (1 if printed == 2000 else 0)


def test_a_blank_number_of_own_shares_is_counted_apart_when_the_next_statement_shows_many():
    q = lambda day, kind, own: doc(day, kind, "2014-03-31", TrShFY=own)
    for own, gaps in ((["", 50, ""], 2), (["", 5, ""], 0), (["", "", ""], 0), ([50, 50, ""], 1)):     # 発行した株は 1000
        c = company([q(d, k, x) for d, k, x in zip(("2013-08-09", "2013-11-08", "2014-02-07"), ("1Q", "2Q", "3Q"), own, strict=True)])
        assert c.counts["自分の株の数が空（0 とみなした）"] == own.count("") and c.counts["自分の株の数が空だが、前か後の短信では、発行した株の 1% より多かったもの"] == gaps


def test_without_an_earlier_number_a_split_before_the_disclosure_cannot_be_judged():
    c = company([FY13], splits={"a": [("2013-03-27", 2)]})                         # 期の終わりの 2 営業日前
    assert np.isnan(at(c, "2013-06-28")["cap"])
    older = company([FY13], splits={"a": [("2013-03-21", 2)]})                     # 5 営業日前（3/22）より前: 何もしない
    assert at(older, "2013-06-28")["cap"] == 250 * 1000
    edge = company([FY13], splits={"a": [("2013-03-22", 2)]})
    assert np.isnan(at(edge, "2013-06-28")["cap"])


def test_two_splits_in_a_row_do_not_double_the_shares():
    docs = [doc("2013-02-08", "3Q", "2013-03-31"),                                  # 1000 株
            FY13 | {"ShOutFY": 1000},                                               # 4/2 に 2 株へ。書いてある数は、まだ古い
            doc("2013-08-09", "1Q", "2014-03-31", ShOutFY=6000, FNP=1)]             # 7/2 に 3 株へ。書いてある数は、もう新しい（1000 × 2 × 3）
    c = company(docs, splits={"a": [("2013-04-02", 2), ("2013-07-02", 3)]})
    assert at(c, "2013-06-28")["cap"] == pytest.approx(250 * 2000)
    assert at(c, "2013-07-31")["cap"] == pytest.approx(500 / 6 * 6000)
    assert at(c, "2013-08-30")["cap"] == pytest.approx(500 / 6 * 6000)
    between = [doc("2013-02-08", "3Q", "2013-03-31"), doc("2013-08-09", "1Q", "2014-03-31", ShOutFY=2000)]
    far = company(between, splits={"a": [("2013-05-20", 2), ("2013-07-02", 3)]})    # 5 月の分は、前の短信の後・6 月の終わりより前: 先に掛けておく
    assert at(far, "2013-08-30")["cap"] == pytest.approx(500 / 6 * 6000)            # 2000 は、7 月の分割の前の数


def test_a_late_statement_that_already_counts_the_split_does_not_double_the_next_one():
    docs = [doc("2012-11-09", "2Q", "2013-03-31"),
            doc("2013-04-10", "3Q", "2013-03-31"),                                  # 遅れて出た短信（4/2 の分割の後）。書いてある数は、12 月の終わりの 1000 株
            FY13 | {"ShOutFY": 2000}]                                               # 本決算の数は、もう新しい
    c = company(docs, splits={"a": [("2013-04-02", 2)]})
    assert at(c, "2013-04-30")["cap"] == 250 * 2000 and at(c, "2013-06-28")["cap"] == 250 * 2000


@pytest.mark.parametrize(("k", "printed"), [(2, 1000), (2, 2000), (0.1, 1000), (0.1, 100)])
def test_a_price_older_than_the_statement_is_multiplied_by_the_shares_of_its_own_day(k, printed):
    docs = [doc("2013-02-08", "3Q", "2013-03-31"), FY13 | {"DiscDate": "2013-05-13", "ShOutFY": printed}]      # 値段の無い間に、分割・併合と本決算の両方がある
    c = company(docs, splits={"a": [("2013-05-10", k)]}, gaps={"a": ("2013-05-09", "2013-05-15")})
    for day in ("2013-05-10", "2013-05-14"):
        assert at(c, day)["cap"] == at(c, day)["cap_all"] == pytest.approx(500 * 1000)                       # 最後の値段（5/8）の日の、株の数え方で
    assert at(c, "2013-05-16")["cap"] == pytest.approx(500 / k * 1000 * k)


@pytest.mark.parametrize("told", [1 / 3, 0.333333, 0.3333])
def test_a_split_alone_does_not_change_the_number_of_shares(told):
    docs = [doc("2013-08-09", "1Q", "2014-03-31"), doc("2014-08-08", "1Q", "2015-03-31", ShOutFY=3000)]
    raw, factor = market(["a"], splits={"a": [("2013-10-01", 3)]})
    factor.loc["2013-10-01", "a"] = np.float32(told)                                 # 係数は、桁を丸めて届く
    assert at(C.build(frame(docs), raw, factor), "2014-08-29")["g_shares"] == 0
    few = [doc("2013-08-09", "1Q", "2014-03-31", ShOutFY=1_000_000), doc("2014-08-08", "1Q", "2015-03-31", ShOutFY=1_000_005)]
    assert at(company(few), "2014-08-29")["g_shares"] == pytest.approx(5e-6)          # 分割が無ければ、小さな違いも、違い
    more = [docs[0], docs[1] | {"ShOutFY": 3003}]
    assert at(C.build(frame(more), raw, factor), "2014-08-29")["g_shares"] == pytest.approx(0.001, abs=2e-4)


def test_a_day_without_a_price_uses_the_last_one_of_ten_days_with_the_splits_up_to_then():
    c = company([FY13], gaps={"a": ("2013-06-17", "2013-07-31")}, splits={"a": [("2013-06-20", 2)]})
    assert at(c, "2013-06-27")["cap"] == 500 * 1000                                 # 最後の値段は 6/14。その日までの株の数で
    assert np.isnan(at(c, "2013-06-28")["cap"])                                     # 6/14 は、もう 10 営業日の中に入らない


# --------------------------------------------------------------------------- 1.4 予想の配当と分割・併合
def dividend(docs, day="2013-06-28", **kw):
    c = company(docs, **kw)
    known = c.as_of(c.index.get_loc(pd.Timestamp(day)))
    return known.v["div_yield"][0] * known.v["price"][0], known


def test_the_dividend_forecast_is_empty_when_the_count_changed_within_the_year_unless_it_is_zero():
    inside = {"a": [("2013-06-20", 2)]}
    lost, known = dividend([FY13], splits=inside)
    assert np.isnan(lost) and known.count("今期の途中に分割・併合があり、予想の配当を空にした") == 1
    assert dividend([FY13 | {"NxFDivAnn": 0}], splits=inside)[0] == 0
    before = {"a": [("2013-03-27", 2)]}                                             # 期が始まる前の分割は、今期の配当の数え方を変えない
    assert dividend([FY13], splits=before)[0] == pytest.approx(22)
    assert dividend([FY13])[0] == pytest.approx(22)


def test_a_forecast_that_already_counts_a_coming_merger_is_put_back():
    merge = {"a": [("2013-09-26", 0.2)]}                                            # 9 月の終わりに 5 株を 1 株に
    done, known = dividend([FY13 | {"NxFDivAnn": 100}], splits=merge)                   # 実績 20 円・予想 100 円 ＝ もう 5 倍で書いてある
    assert done == pytest.approx(20) and known.count("これからの分割・併合を織り込んだ予想の配当を、割って戻した") == 1
    assert dividend([FY13 | {"NxFDivAnn": 22}], splits=merge)[0] == pytest.approx(22)       # まだ織り込んでいない
    lost, known = dividend([FY13 | {"NxFDivAnn": 100, "DivAnn": ""}], splits=merge)
    assert np.isnan(lost) and known.count("これから併合する会社で、決められず、予想の配当を空にした") == 1
    assert dividend([FY13 | {"NxFDivAnn": 0, "DivAnn": ""}], splits=merge)[0] == 0          # 無配は、0 円のまま


def test_a_coming_split_is_put_back_when_it_is_counted_and_never_empties_the_forecast():
    split = {"a": [("2013-09-26", 2)]}
    assert dividend([FY13 | {"NxFDivAnn": 11}], splits=split)[0] == pytest.approx(22)
    assert dividend([FY13 | {"NxFDivAnn": 22}], splits=split)[0] == pytest.approx(22)
    kept, known = dividend([FY13 | {"NxFDivAnn": 11, "DivAnn": 0}], splits=split)
    assert kept == pytest.approx(11) and known.count("これから分割する会社で、決められず、予想の配当をそのまま使った") == 1


def test_a_split_at_the_very_end_of_this_year_is_not_looked_at():
    late = {"a": [("2014-03-27", 2)]}                                               # 今期の終わりの 2 営業日前
    assert dividend([FY13 | {"NxFDivAnn": 11}], splits=late)[0] == pytest.approx(11)
    five = {"a": [("2014-03-24", 2)]}                                               # 5 営業日前までは見る
    assert dividend([FY13 | {"NxFDivAnn": 11}], splits=five)[0] == pytest.approx(22)


def test_the_result_is_counted_in_the_new_shares_when_the_count_changed_at_the_year_end():
    both = {"a": [("2013-03-27", 2), ("2013-09-26", 0.2)]}                          # 期末に 2 株へ。その後 5 株を 1 株に
    assert dividend([FY13 | {"DivAnn": 40, "NxFDivAnn": 100}], splits=both)[0] == pytest.approx(20)       # 実績は、新しい数え方で 20 円
    middle = {"a": [("2012-10-01", 2), ("2013-09-26", 0.2)]}                        # 前の期の途中にもあった: 決められない
    assert np.isnan(dividend([FY13 | {"DivAnn": 20, "NxFDivAnn": 100}], splits=middle)[0])


# --------------------------------------------------------------------------- 項目の名前・読み込み
@pytest.mark.parametrize("ends", [("2026-12-30", "2027-01-29", "2027-02-26", "2027-03-03"), ("2028-12-27", "2028-12-29", "2029-01-31")])
def test_days_after_the_data_are_counted_as_the_calendar_will_be(ends):
    days = pd.date_range("2026-10-01", "2029-06-30")
    index = days[(days.dayofweek < 5) & ~days.strftime("%m-%d").isin(["12-31", "01-01", "01-02", "01-03"])]
    number = lambda t: (t - pd.Timestamp(0)).days
    for end in ends:
        look = np.arange(number(pd.Timestamp(end)) - 30, number(pd.Timestamp(end)) + 75)
        assert (C.rows_of(index[index <= end], look) == C.rows_of(index, look)).all()     # 休みに当たる月の終わり（土日・大みそか）でも、ずれない


def rows(c: C.Company, code: str = "a") -> pd.DataFrame:
    """発表の表の、その会社の分。"""
    return c.events[c.events["j"] == c.codes.get_loc(code)].reset_index(drop=True)


def test_a_revision_of_only_the_single_company_figures_leaves_the_consolidated_forecast():
    alone = {"FNP": "", "FNCNP": 60}
    docs = [doc("2013-08-09", "1Q", "2014-03-31", FNP=110, FNCNP=70, FNP2Q=50, FDivAnn=20),
            doc("2013-09-10", "earn", "2014-03-31", **alone, FNCNP2Q=30, FDivAnn=25),                    # 連結の予想を出している会社の、単体だけの修正（配当の欄は読む）
            doc("2013-10-10", "earn", "2014-03-31", FNP=121, FNCNP=80), doc("2013-11-08", "2Q", "2014-03-31", FNP=121),
            doc("2013-08-09", "1Q", "2014-03-31", code="b", **alone), doc("2013-09-10", "earn", "2014-03-31", code="b", **alone | {"FNCNP": 75}),     # 単体だけの会社
            doc("2013-09-10", "earn", "2014-03-31", code="c", **alone)]                                                                    # まだ決算短信の無い会社
    c = company(docs)
    got = at(c, "2013-09-30")
    assert c.counts[C.SOLO_N] == 1 and c.counts[C.MIXED_N] == 0 and got["f_np"] == 110 and got["f_np_half"] == 50 and got["f_div"] == 25
    assert at(c, "2013-09-30", "b")["f_np"] == 75 and at(c, "2013-09-30", "c")["f_np"] == 60
    np.testing.assert_allclose(rows(c)["rev"], [np.nan, np.nan, 0.10, 0.0])
    np.testing.assert_allclose(rows(c, "b")["rev"], [np.nan, 0.25])
    assert rows(c)["ago_half"][3] == 50 and rows(c)["div_new"][1] == 25 and rows(c)["div_old"][1] == 20
    assert np.datetime64(int(rows(c)["div_told"][1]), "D") == np.datetime64("2013-08-09")          # 前の配当の予想の出た日


def test_each_half_of_a_revision_is_read_on_its_own_basis():
    first = {"FNP": 110, "FNP2Q": 50, "FNCNP": 70, "FNCNP2Q": 30}
    docs = [doc("2013-08-09", "1Q", "2014-03-31", code=x, **first) for x in "ab"]
    docs += [doc("2013-10-10", "earn", "2014-03-31", FNP2Q=60, FNCNP=75), doc("2013-10-10", "earn", "2014-03-31", code="b", FNP=121, FNCNP2Q=20)]      # 半年分は連結・通期は単体だけ、と、その逆
    docs += [doc("2013-11-08", "2Q", "2014-03-31", code=x, FNP=121) for x in "ab"]
    c = company(docs)
    a, b = at(c, "2013-10-31"), at(c, "2013-10-31", "b")
    assert (a["f_np"], a["f_np_half"], b["f_np"], b["f_np_half"]) == (110, 60, 121, 50) and c.counts[C.SOLO_N] == 2 and c.counts[C.MIXED_N] == 0
    np.testing.assert_allclose(rows(c)["rev"], [np.nan, np.nan, 0.10])
    np.testing.assert_allclose(rows(c, "b")["rev"], [np.nan, 0.10, 0.0])
    assert rows(c)["ago_half"][2] == 60 and rows(c, "b")["ago_half"][2] == 50


def test_a_stand_alone_statement_is_stand_alone_whichever_column_it_fills():
    alone = {"style": "_NonConsolidated_JP"}
    docs = [doc("2013-08-09", "1Q", "2014-03-31", FNP=100), doc("2013-11-08", "2Q", "2014-03-31", FNP=130, **alone),                                   # 連結をやめた会社
            doc("2013-08-09", "1Q", "2014-03-31", code="b", FNP=110, **alone), doc("2013-10-15", "earn", "2014-03-31", code="b", FNCNP=121),              # 決算短信は連結の欄・修正は単体の欄
            doc("2013-08-09", "1Q", "2014-03-31", code="c", FNP=110, **alone), doc("2013-10-15", "earn", "2014-03-31", code="c", FNP=121),               # 修正の連結の欄は、連結の予想（連結を始める）
            doc("2013-08-09", "1Q", "2014-03-31", code="d", FNCNP=110, **alone), doc("2013-10-15", "earn", "2014-03-31", code="d", FNP=121)]             # 単体の欄を使う会社の、連結の予想（連結を始める）
    c = company(docs)
    got = {x: rows(c, x)["rev"].tolist() for x in "abcd"}
    assert np.isnan(got["a"][1]) and got["b"][1] == pytest.approx(0.10) and np.isnan(got["c"][1]) and np.isnan(got["d"][1])
    assert [at(c, "2013-10-31", x)["f_np"] for x in "bcd"] == [121, 121, 121] and c.counts[C.SOLO_N] == 0 and c.counts[C.MIXED_N] == 3
    assert c.counts[C.TYPED_N[0]] == 3 and c.counts[C.TYPED_N[1]] == 1                             # 単体の決算短信の予想が、連結の欄にある数と、単体の欄だけにある数


def test_a_revision_with_both_kinds_from_a_single_company_is_read_as_consolidated():
    alone = {"style": "_NonConsolidated_JP"}
    docs = [doc("2013-08-09", "1Q", "2014-03-31", FNP=110, FNP2Q=60, **alone), doc("2013-10-15", "earn", "2014-03-31", FNP=150, FNCNP=121, FNP2Q=80, FNCNP2Q=66),
            doc("2013-11-08", "2Q", "2014-03-31", FNP=150, NP=70)]                                 # 次の短信から、連結
    c = company(docs)
    e = rows(c)
    assert np.isnan(e["rev"][1]) and e["rev"][2] == 0 and e["ago_half"][2] == 80 and at(c, "2013-10-31")["f_np"] == 150 and c.counts[C.MIXED_N] == 1


def test_a_statement_without_a_forecast_still_tells_whether_the_company_is_single():
    blank = {"FNP": "", "FNP2Q": ""}
    ended = [doc("2013-08-09", "1Q", "2014-03-31", FNP=100), doc("2013-11-08", "2Q", "2014-03-31", style="_NonConsolidated_JP", **blank),      # 連結をやめた会社（予想は、まだ空）
             doc("2013-12-10", "earn", "2014-03-31", FNCNP=110), doc("2014-01-10", "earn", "2014-03-31", FNCNP=121)]
    begun = [doc("2013-08-09", "1Q", "2014-03-31", code="b", FNP=100, style="_NonConsolidated_JP"), doc("2013-11-08", "2Q", "2014-03-31", code="b", **blank),      # 連結を始めた会社
             doc("2013-12-10", "earn", "2014-03-31", code="b", FNP=130)]
    c = company([*ended, *begun])
    got = {x: rows(c, x)["rev"].tolist() for x in "ab"}
    assert c.counts[C.SOLO_N] == 0 and at(c, "2013-12-30")["f_np"] == 110 and at(c, "2014-01-31")["f_np"] == 121 and at(c, "2013-12-30", "b")["f_np"] == 130
    assert np.isnan(got["a"][2]) and got["a"][3] == pytest.approx(0.10) and np.isnan(got["b"][2])


def test_a_consolidated_statement_without_a_forecast_does_not_make_the_company_single():
    docs = [doc("2013-08-09", "1Q", "2014-03-31", FNP=100), doc("2013-11-08", "2Q", "2014-03-31", FNP=""), doc("2013-12-10", "earn", "2014-03-31", FNCNP=60)]
    c = company(docs)
    assert c.counts[C.SOLO_N] == 1 and np.isnan(at(c, "2013-12-30")["f_np"])


@pytest.mark.parametrize("quarter", ["1Q", "3Q", "4Q", "5Q"])
def test_a_quarter_told_early_as_a_revision_is_not_the_forecast_of_the_year(quarter):
    early = doc("2013-07-22", "earn", "2014-03-31", CurPerType=quarter, FNP=25, FNP2Q=25, FDivAnn=24)      # 途中までの実績が、通期の欄に入っている
    c = company([FY13, early, doc("2013-08-09", "1Q", "2014-03-31", FNP=110, FDivAnn=24), doc("2013-10-15", "earn", "2014-03-31", CurPerType="2Q", FNP=121)])
    got = at(c, "2013-07-31")
    assert got["f_np"] == 110 and got["f_np_half"] == 50 and got["f_div"] == 24 and c.counts[C.EARLY_N] == 1 and c.counts[C.SOLO_N] == 0
    np.testing.assert_allclose(rows(c)["rev"], [110 / 90 - 1, np.nan, 0.0, 0.10])                  # 2Q・FY の修正は、今までどおり


def test_an_early_quarter_of_single_company_figures_is_counted_once():
    c = company([doc("2013-05-10", "FY", "2013-03-31", NxFNp=110), doc("2013-07-22", "earn", "2014-03-31", CurPerType="1Q", FNCNP=25)])
    assert c.counts[C.EARLY_N] == 1 and c.counts[C.SOLO_N] == 0 and at(c, "2013-07-31")["f_np"] == 110


def test_the_second_correction_of_an_older_period_is_only_a_correction():
    docs = [doc("2013-08-09", "1Q", "2014-03-31"), doc("2013-09-10", "FY", "2013-03-31", NP=90), doc("2013-10-10", "FY", "2013-03-31", NP=95)]
    c = company(docs)
    assert c.counts[C.OLD_N] == 1 and c.counts[C.AGAIN_N] == 1 and at(c, "2013-10-31")["np"] == 90


def test_a_late_statement_of_an_older_period_changes_neither_assets_nor_forecasts():
    q1 = doc("2013-08-09", "1Q", "2014-03-31", FNP=130, TA=1500, Eq=700, ShOutFY=2000)
    old = doc("2013-09-10", "FY", "2013-03-31", TA=1000, Eq=400, ShOutFY=900, NP=90, NxFNp=100, DivAnn=20)      # 元の書類がデータの始まりより前にある、前の期の本決算の訂正
    older = doc("2013-09-11", "FY", "2012-03-31", TA=700, Eq=250, NP=80, NxFNp=95)
    c = company([q1, old, older, doc("2013-11-08", "2Q", "2014-03-31", FNP=130, TA=1500, Eq=700, ShOutFY=2000)])
    got = at(c, "2013-09-30")
    assert (got["ta"], got["eq"], got["shares"], got["f_np"]) == (1500, 700, 2000, 130) and c.counts[C.OLD_N] == 2 and c.counts[C.AGAIN_N] == 0
    assert (got["np"], got["before_np"], got["year_ta"]) == (90, 80, 1000)                         # 終わった期の数字は、使う
    assert rows(c)["kind"].tolist() == [1, 2] and rows(c)["rev"][1] == 0                            # 発表としては数えない
    both = company([doc("2013-08-09", "1Q", "2014-03-31", no="1", FNP=130, TA=1500), FY13 | {"DiscDate": "2013-08-09", "DiscNo": "2", "TA": 1000}])      # 遅れた本決算と、次の 1Q が、同じ時に出た
    got = at(both, "2013-08-30")
    assert (got["ta"], got["f_np"], got["np"]) == (1500, 130, 90)


def test_a_period_typed_too_late_does_not_make_the_next_statements_old():
    wrong = doc("2013-08-09", "1Q", "2014-03-31", CurPerEn="2014-06-30", TA=1400)
    c = company([wrong, doc("2013-11-08", "2Q", "2014-03-31", TA=1500), doc("2014-02-07", "3Q", "2014-03-31", TA=1600)])
    assert at(c, "2013-11-29")["ta"] == 1500 and at(c, "2014-02-28")["ta"] == 1600 and c.counts[C.OLD_N] == 0
    same = company([doc("2013-08-09", "1Q", "2014-03-31", TA=1400), doc("2013-11-08", "2Q", "2014-03-31", CurPerEn="2013-06-30", TA=1500)])      # 前の四半期の日付のままの短信も、古い期とはみなさない
    assert at(same, "2013-11-29")["ta"] == 1500 and same.counts[C.OLD_N] == 0


def test_consolidated_and_single_company_figures_are_not_compared():
    solo = lambda x: {"FNP": "", "FNCNP": x}
    ended = [FY13, doc("2013-08-09", "1Q", "2014-03-31", **solo(130)), doc("2013-11-08", "2Q", "2014-03-31", NP="", NCNP=60, **solo(143))]      # 連結をやめた会社
    kept = [doc("2013-02-08", "3Q", "2013-03-31", code="b", **solo(40)), FY13 | {"Code": "b", "NxFNp": "", "NxFNCNP": 60}]                     # 予想は単体だけ・実績は連結
    half = [doc("2013-08-09", "1Q", "2014-03-31", code="c", FNP=100, FNP2Q="", FNCNP2Q=5), doc("2013-11-08", "2Q", "2014-03-31", code="c", FNP=100, NP=40)]
    same = [doc("2013-02-08", "3Q", "2013-03-31", code="d", **solo(40)), FY13 | {"Code": "d", "NP": "", "NCNP": 50, "NxFNp": "", "NxFNCNP": 60}]
    c = company([*ended, *kept, *half, *same])
    a, b, h, d = (rows(c, x) for x in "abcd")
    np.testing.assert_allclose(a["rev"], [110 / 90 - 1, np.nan, 0.10])
    assert np.isnan(b["rev"][1]) and np.isnan(b["ago_np"][1]) and np.isnan(b["next_np"][1]) and b["act"][1] == 90
    assert np.isnan(h["ago_half"][1]) and h["ago_np"][1] == 100 and h["rev"][1] == 0
    assert d["ago_np"][1] == 40 and d["next_np"][1] == 60 and d["rev"][1] == pytest.approx(0.20)
    assert c.counts[C.MIXED_N] == 3                                               # くらべなかった書類の数（a の第 1 四半期・b の本決算・c の第 2 四半期）


def test_a_next_year_that_is_not_twelve_months_is_not_compared_with_the_year_that_ended():
    before = doc("2013-02-08", "3Q", "2013-03-31", FNP=80)
    for end, whole in (("2013-12-31", False), ("2014-06-30", False), ("2014-03-31", True), ("", True)):
        e = rows(company([before, FY13 | {"NxtFYEn": end}]))
        assert e["ago_np"][1] == 80 and e["act"][1] == 90 and e["whole"].tolist() == [True, whole]
        assert np.isfinite(e["next_np"][1]) == np.isfinite(e["rev"][1]) == whole


# --------------------------------------------------------------------------- 日付の誤り
Q1 = doc("2013-08-09", "1Q", "2014-03-31", FNP=130)


def test_a_statement_of_a_twelve_month_year_ends_the_absence_after_a_wrong_date():
    wrong = doc("2013-10-15", "earn", "2014-03-31", FNP=150, CurFYSt="2013-10-01")                 # 始まりの日だけ、まちがい
    c = company([FY13, Q1, wrong, doc("2013-10-21", "div", "2014-03-31", FDivAnn=20), doc("2013-11-08", "2Q", "2014-03-31", FNP=140)])      # 戻すのは、決算短信だけ
    assert at(c, "2013-09-30")["ok"] and not at(c, "2013-10-31")["ok"] and at(c, "2013-11-29")["ok"] and at(c, "2013-11-29")["f_np"] == 140
    c = company([FY13 | {"NxtFYEn": "2013-09-30"}, Q1])                                            # 次の期の終わりだけ、まちがい
    assert not at(c, "2013-07-31")["ok"] and at(c, "2013-08-30")["ok"] and at(c, "2013-08-30")["f_np"] == 130


def test_a_company_that_really_changes_its_year_stays_away_until_the_new_twelve_months():
    told = doc("2013-05-01", "earn", "2013-12-31", FNP=80, CurFYSt="2013-04-01")                   # 本決算より先に、9 か月の期の予想
    c = company([told, FY13 | {"NxtFYSt": "", "NxtFYEn": ""}, doc("2013-08-09", "1Q", "2013-12-31", CurFYSt="2013-04-01", CurPerEn="2013-06-30"),
                 doc("2014-05-09", "1Q", "2014-12-31", FNP=140, CurFYSt="2014-01-01", CurPerEn="2014-03-31")])
    assert not any(at(c, day)["ok"] for day in ("2013-05-31", "2013-08-30", "2014-04-30")) and at(c, "2014-05-30")["ok"]


def test_a_year_end_typed_too_late_ends_with_the_next_right_statement():
    end = lambda got: np.datetime64(int(got["fy_end"]), "D")
    c = company([FY13 | {"NxtFYEn": "2014-06-30"}, Q1])                                            # 次の期の終わりが、3 か月あと
    assert not at(c, "2013-07-31")["ok"] and at(c, "2013-08-30")["ok"] and at(c, "2013-08-30")["f_np"] == 130 and end(at(c, "2013-08-30")) == np.datetime64("2014-03-31")
    wrong = doc("2014-02-07", "3Q", "2015-03-31", FNP=150, CurFYSt="2013-04-01", CurPerEn="2013-12-31")      # 期の終わりが、1 年あと
    c = company([FY13, Q1, wrong, doc("2014-02-12", "3Q", "2014-03-31", FNP=140)])
    assert not at(c, "2014-02-10")["ok"] and at(c, "2014-02-28")["ok"] and at(c, "2014-02-28")["f_np"] == 140 and end(at(c, "2014-02-28")) == np.datetime64("2014-03-31")
    ended, old = doc("2014-05-12", "FY", "2014-03-31", NP=135, NxFNp=145), doc("2014-08-20", "3Q", "2014-03-31", FNP=139)
    c = company([FY13, Q1, ended, doc("2014-08-08", "1Q", "2015-03-31", FNP=150, CurFYSt="2012-04-01"), old, doc("2014-11-07", "2Q", "2015-03-31", FNP=148)])      # まちがいの後に、前の期の決算短信が、遅れて出る
    got = at(c, "2014-11-28")
    assert not at(c, "2014-08-15")["ok"] and not at(c, "2014-08-29")["ok"] and got["ok"] and got["f_np"] == 148 and end(got) == np.datetime64("2015-03-31")      # 前の期の短信では、戻らない
    late = doc("2013-10-15", "earn", "2014-03-31", FNP=150, CurFYSt="2014-04-01")                  # 始まりの日が、1 年あと
    c = company([FY13, Q1, late, doc("2013-11-08", "2Q", "2014-03-31", FNP=140)])
    assert not at(c, "2013-10-31")["ok"] and at(c, "2013-11-29")["ok"]


def test_a_late_document_of_the_short_year_does_not_take_the_company_out_again():
    short = {"CurFYSt": "2013-04-01", "CurPerEn": "2013-12-31", "NxFNp": 130}
    docs = [FY13 | {"NxtFYEn": "2013-12-31"}, doc("2014-02-10", "FY", "2013-12-31", **short), doc("2014-05-09", "1Q", "2014-12-31", FNP=140, CurFYSt="2014-01-01", CurPerEn="2014-03-31"),
            doc("2014-06-13", "FY", "2013-12-31", **short), doc("2014-08-08", "2Q", "2014-12-31", FNP=150, CurFYSt="2014-01-01", CurPerEn="2014-06-30")]      # 9 か月の期の、直した本決算が、後から出る
    c = company(docs)
    assert not at(c, "2014-04-30")["ok"] and all(at(c, day)["ok"] for day in ("2014-05-30", "2014-06-30", "2014-07-31", "2014-08-29"))
    assert at(c, "2014-06-30")["f_np"] == 140


def test_a_year_of_up_to_eighteen_months_is_a_change_of_year_not_a_wrong_date():
    def annual(end):
        return doc("2013-02-08", "FY", "2012-12-31", NP=80, NxFNp=78, NxtFYSt="2013-01-01", NxtFYEn=end)
    said = doc("2013-02-20", "earn", "2014-06-30", FNP=77, CurFYSt="2013-01-01")                   # 開示の日から 15 か月より後だが、18 か月の期
    c = company([annual("2014-06-30"), said, doc("2013-05-10", "1Q", "2014-06-30", CurFYSt="2013-01-01", CurPerEn="2013-03-31"),
                 doc("2014-11-10", "1Q", "2015-06-30", FNP=90, CurFYSt="2014-07-01", CurPerEn="2014-09-30")])
    assert c.counts[C.FAR_N] == 0 and not rows(c)["whole"][0] and not any(at(c, day)["ok"] for day in ("2013-02-28", "2013-04-30", "2013-06-28", "2014-10-31")) and at(c, "2014-11-28")["ok"]
    alone = company([doc("2013-02-08", "FY", "2012-12-31", NP=80, NxFNp=78, NxtFYSt="", NxtFYEn=""), said])      # 本決算に書いてなくても、修正が 18 か月の期と言えば
    assert at(alone, "2013-02-15")["ok"] and not at(alone, "2013-02-28")["ok"]
    longer = company([annual("2014-07-31")])                                                       # 18 か月より長い期は、法律の上で無い: 日付の誤り
    assert longer.counts[C.FAR_N] == 1 and at(longer, "2013-02-28")["ok"] and at(longer, "2013-02-28")["f_np"] == 78


def test_a_document_pointing_more_than_fifteen_months_ahead_is_left_out_alone():
    far = doc("2013-10-15", "earn", "2024-03-31", FNP=150)                                         # 決算期を、10 年まちがえた修正
    c = company([FY13, Q1, far, doc("2014-05-12", "FY", "2014-03-31", NP=135, NxFNp=145)])
    assert c.counts[C.FAR_N] == 1 and at(c, "2013-10-31")["f_np"] == 130 and at(c, "2016-06-30")["ok"] == False and at(c, "2014-06-30")["f_np"] == 145      # noqa: E712
    ahead = company([FY13 | {"NxtFYEn": "2024-03-31"}])                                            # 次の期の終わりのほうなら、空とみなす（12 か月後）
    got = at(ahead, "2013-06-28")
    assert ahead.counts[C.FAR_N] == 1 and got["ok"] and got["f_np"] == 110 and rows(ahead)["next_np"][0] == 110
    edge = [doc("2013-01-04", "earn", day, code=code, FNP=150) for code, day in (("a", "2014-04-04"), ("b", "2014-04-05"))]      # ちょうど 15 か月後までは使う
    assert company(edge).counts[C.FAR_N] == 1


def test_a_missing_column_stops_with_its_name():
    with pytest.raises(J.Stop, match="NxFNp"):
        C.table(pd.DataFrame([{c: "" for c in C.WANTED if c != "NxFNp"}]))


def test_the_documents_are_read_from_the_fetched_files(tmp_path):
    from tests.test_survivorship import Files

    w = Files(tmp_path)
    for d in (FY13, Q13):
        w.put("fins", d["DiscDate"], [dict.fromkeys(C.WANTED, "") | d])
    w.put("fins", "2013-08-12", [dict.fromkeys(C.WANTED, "") | Q13 | {"DiscDate": "2013-08-12", "Code": "b"}], plan="free")
    w.save()
    t = C.load(tmp_path, "premium")
    assert len(t) == 2 and t["code"].tolist() == ["a", "a"]                          # 別のプランで取った日は混ぜない
