"""決算短信から作る配当の表（docs/jquants_added.md 1.5）の試験。作った開示だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import company as C
from cfdbot.added import payouts as D
from tests.test_added_company import DAYS, FY13, company, doc

Q2 = doc("2013-11-08", "2Q", "2014-03-31", Div2Q=10, FDivFY=12, FDivAnn=22)
FY14 = doc("2014-05-09", "FY", "2014-03-31", Div2Q=10, DivFY=12, DivAnn=22, NxFDiv2Q=11, NxFDivFY=13, NxFDivAnn=24)


def paid(docs: list[dict], until: str | None = None, **kw) -> tuple[dict[str, float], dict[str, int], pd.DataFrame]:
    """作った配当の表（権利落ちの日 → 金額）・数・表そのもの。"""
    c = company(docs, **kw)
    t, counts = D.table(c, None if until is None else DAYS.get_loc(pd.Timestamp(until)))
    return {f"{r.ex_date:%Y-%m-%d}": r.amount for r in t.itertuples()}, counts, t


@pytest.mark.parametrize(("record", "ex"), [
    ("2009-09-30", "2009-09-25"), ("2009-11-30", "2009-11-26"), ("2009-11-20", "2009-11-18"),   # 3 営業日前 → 2 営業日前
    ("2019-03-31", "2019-03-27"), ("2019-06-28", "2019-06-26"), ("2019-07-31", "2019-07-30"),   # 日曜の月末・2 営業日前 → 1 営業日前
])
def test_the_ex_rights_day_follows_the_settlement_rules_of_its_time(record, ex):
    index = pd.bdate_range("2008-01-01", "2020-12-31")
    assert index[D.ex_rows(index, np.array([(pd.Timestamp(record) - pd.Timestamp(0)).days]))[0]] == pd.Timestamp(ex)


def test_the_half_year_and_year_end_amounts_land_on_their_ex_rights_days():
    got, counts, t = paid([Q2, FY14], until="2014-05-30")
    assert got == {"2013-09-26": 10, "2014-03-27": 12}
    assert t["how"].tolist() == [D.ACTUAL, D.ACTUAL] and t["code"].tolist() == ["a", "a"]


def test_the_amount_that_came_out_first_is_kept():
    assert paid([Q2, FY14 | {"Div2Q": 99}], until="2014-05-30")[0]["2013-09-26"] == 10
    late = [Q2 | {"Div2Q": ""}, doc("2014-02-07", "3Q", "2014-03-31", Div2Q=9), FY14]
    assert paid(late, until="2014-05-30")[0]["2013-09-26"] == 9                      # その四半期の短信で空でも、後の短信にあればそれ
    again = [Q2 | {"Div2Q": ""}, Q2 | {"DiscDate": "2013-11-20", "Div2Q": 99}, FY14]
    assert paid(again, until="2014-05-30")[0]["2013-09-26"] == 10                    # 2 つ目の短信（訂正）は読まない


def test_an_empty_result_means_no_dividend_even_when_one_was_expected():
    first = doc("2013-08-09", "1Q", "2014-03-31", FDiv2Q=10, FDivFY=12, FDivAnn=22)
    got, counts, _ = paid([first, Q2 | {"Div2Q": ""}, FY14 | {"Div2Q": ""}], until="2014-05-30")
    assert got == {"2014-03-27": 12} and counts[D.EMPTY_N] == 1
    none, counts, _ = paid([Q2 | {"Div2Q": ""}, FY14 | {"Div2Q": "", "DivFY": ""}], until="2014-05-30")
    assert none == {} and counts[D.EMPTY_N] == 1                                     # 期末だけ、予想（12 円）があった
    assert paid([Q2 | {"Div2Q": 0}, FY14 | {"Div2Q": 0, "DivFY": 0}], until="2014-05-30")[0] == {}


def test_only_amounts_that_have_not_come_out_yet_use_the_newest_forecast():
    first = doc("2013-08-09", "1Q", "2014-03-31", FDiv2Q=10, FDivFY=12, FDivAnn=22)
    more = doc("2014-02-14", "div", "2014-03-31", FDivFY=15, FDivAnn=25)
    assert paid([first], until="2013-10-31")[0] == {"2013-09-26": 10}
    got, counts, t = paid([first, Q2, more], until="2014-04-30")
    assert got == {"2013-09-26": 10, "2014-03-27": 15} and t["how"].tolist() == [D.ACTUAL, D.FORECAST] and counts[D.FORECAST_N] == 1
    assert paid([first, Q2, more, FY14], until="2014-04-30")[0] == got               # s より後の開示は見ない
    assert paid([FY14], until="2014-10-31")[0] == {"2013-09-26": 10, "2014-03-27": 12, "2014-09-26": 11}    # 来期の予想
    empty = doc("2014-02-14", "div", "2014-03-31")
    assert paid([first, Q2, empty], until="2014-04-30")[0] == {"2013-09-26": 10}      # 「未定」になった


def test_a_late_statement_of_an_older_year_does_not_bring_back_the_old_forecast():
    first = doc("2013-08-09", "1Q", "2014-03-31", FDiv2Q=10, FDivFY=12, FDivAnn=22)
    old = doc("2013-09-10", "FY", "2013-03-31", DivFY=9, NxFDiv2Q=3, NxFDivAnn=3)                    # 元の書類がデータの始まりより前にある、前の期の本決算の訂正
    got, _, t = paid([first, old], until="2013-10-31")
    assert got == {"2013-03-27": 9, "2013-09-26": 10} and t["how"].tolist() == [D.ACTUAL, D.FORECAST]


def test_the_forecast_of_a_year_that_was_replaced_is_not_paid():
    short = {"CurFYSt": "2013-04-01"}                                                # 3 月決算 → 12 月決算に変えた
    docs = [FY13 | {"NxFDiv2Q": 10, "NxFDivFY": 12}, doc("2013-11-08", "2Q", "2013-12-31", Div2Q=8, FDivFY=9, **short),
            doc("2014-02-14", "FY", "2013-12-31", Div2Q=8, DivFY=9, NxFDivFY=20, **short)]
    got, _, _ = paid(docs, until="2014-06-30")
    assert {k: v for k, v in got.items() if k > "2013-06-01"} == {"2013-09-26": 8, "2013-12-27": 9}


@pytest.mark.parametrize(("half", "amount"), [(10, 10), (7, 7), ("", 9)])
def test_a_half_year_told_under_both_the_old_and_the_new_fiscal_year_is_paid_once(half, amount):
    changed = doc("2014-02-14", "FY", "2013-12-31", CurFYSt="2013-04-01", Div2Q=9, DivFY=8)    # 第 2 四半期の短信（3 月決算）の後で、12 月決算に変えた
    got, counts, t = paid([Q2 | {"Div2Q": half}, changed], until="2014-05-30")
    assert got == {"2013-09-26": amount, "2013-12-27": 8} and len(t) == 2 and counts[D.EMPTY_N] == 0      # はじめに「実績」として出た金額だけ


@pytest.mark.parametrize("day", ["2013-09-10", "2013-09-26"])
def test_a_forecast_with_a_split_before_the_ex_rights_day_is_not_paid(day):
    first = doc("2013-08-09", "1Q", "2014-03-31", FDiv2Q=10, FDivAnn=22)
    got, counts, _ = paid([first], until="2013-10-31", splits={"a": [(day, 2)]})
    assert got == {} and counts[D.SPLIT_FORECAST_N] == 1


def test_a_forecast_told_after_the_ex_rights_day_and_a_split_is_not_paid():
    docs = [doc("2013-08-09", "1Q", "2014-03-31", FDiv2Q=10), doc("2013-10-15", "div", "2014-03-31", FDiv2Q=5)]
    assert paid(docs, until="2013-10-31")[0] == {"2013-09-26": 5}
    assert paid(docs, until="2013-10-31", splits={"a": [("2013-10-01", 2)]})[0] == {}


@pytest.mark.parametrize("day", ["2014-03-27", "2014-04-02"])
@pytest.mark.parametrize(("said", "real"), [(6, 12), (12, 12), (13, 13), (7, 14)])
def test_an_amount_told_after_a_split_is_read_by_the_year_before(day, said, real):
    docs = [FY13 | {"DivFY": 12}, FY14 | {"Div2Q": "", "DivFY": said}]
    got, counts, _ = paid(docs, until="2014-05-30", splits={"a": [(day, 2)]})
    assert got == {"2013-03-27": 12, "2014-03-27": real} and counts[D.RESTORED_N] == int(said < 12) and counts[D.KEPT_N] == int(said >= 12)


def test_an_ex_rights_day_before_the_prices_is_not_counted_as_judged():
    docs = [doc("2011-02-10", "FY", "2010-12-31", DivFY=12), doc("2012-02-10", "FY", "2011-12-31", DivFY=12)]
    got, counts, _ = paid(docs, until="2012-05-30", splits={"a": [("2012-01-10", 2)]})
    assert got == {} and counts[D.KEPT_N] == counts[D.RESTORED_N] == counts[D.UNKNOWN_N] == 0


def test_a_clear_split_between_the_two_years_is_taken_into_account():
    docs = [FY13 | {"DivFY": 12}, FY14 | {"Div2Q": "", "DivFY": 3}]
    got, _, _ = paid(docs, until="2014-05-30", splits={"a": [("2013-10-01", 2), ("2014-04-02", 2)]})
    assert got["2014-03-27"] == 6                                                    # 去年の 12 円は、今の数え方で 6 円


def test_the_year_before_is_known_even_when_its_rights_day_is_before_the_first_price():
    first = doc("2012-05-10", "FY", "2012-03-31", Div2Q=10, DivFY=12)                 # 日足は 2012-01-02 から。去年の 9 月の分は、書類だけにある
    half = doc("2012-11-08", "2Q", "2013-03-31", Div2Q=5)
    got, counts, t = paid([first, half], until="2012-12-28", splits={"a": [("2012-09-26", 2)]})
    assert got == {"2012-03-28": 12, "2012-09-26": 10} and len(t) == 2 and counts[D.UNKNOWN_N] == 0 and counts[D.RESTORED_N] == 1
    _, counts, t = paid([first | {"Div2Q": ""}, half], until="2012-12-28", splits={"a": [("2012-09-26", 2)]})
    assert len(t) == 1 and counts[D.UNKNOWN_N] == 1                                   # 数えるのは、日足の中の権利落ちの分だけ


@pytest.mark.parametrize("before", ["", 0])
def test_without_a_dividend_the_year_before_the_amount_after_a_split_is_dropped(before):
    docs = [FY13 | {"DivFY": before}, FY14 | {"Div2Q": "", "DivFY": 6}]
    got, counts, _ = paid(docs, until="2014-05-30", splits={"a": [("2014-04-02", 2)]})
    assert got == {} and counts[D.UNKNOWN_N] == 1


def test_a_dividend_of_a_fifth_of_the_price_is_a_mistake():
    got, counts, _ = paid([Q2 | {"Div2Q": 100}, FY14 | {"DivFY": 99}], until="2014-05-30")
    assert got == {"2014-03-27": 99} and counts[D.HUGE_N] == 1


def test_every_quarter_is_read_and_odd_periods_are_not():
    q1 = doc("2013-08-09", "1Q", "2014-03-31", Div1Q=5)
    q3 = doc("2014-02-07", "3Q", "2014-03-31", Div1Q=5, Div2Q=5, Div3Q=5)
    assert paid([q1, q3, FY14 | {"DivFY": 5}], until="2014-05-30")[0] == {"2013-06-26": 5, "2013-09-26": 5, "2013-12-27": 5, "2014-03-27": 5}
    odd = doc("2014-02-07", "3Q", "2013-12-31", DocType="OtherPeriodFinancialStatements_Consolidated_JP", Div3Q=77)
    assert "2013-12-27" not in paid([Q2, odd], until="2014-01-31")[0]


def test_two_companies_do_not_mix():
    docs = [Q2, FY14, Q2 | {"Code": "b", "Div2Q": 3}, FY14 | {"Code": "b", "Div2Q": 3, "DivFY": ""}]
    t = paid(docs, until="2014-05-30")[2]
    assert sorted(zip(t["code"], t["amount"], strict=True)) == [("a", 10), ("a", 12), ("b", 3)]


def test_the_table_reaches_the_group_that_held_the_night_before():
    from cfdbot.added import prices as P

    c = company([Q2, FY14])
    t, _ = D.table(c)
    flat = pd.DataFrame(500.0, index=DAYS, columns=["a"])
    p = P.build(flat, flat, raw=flat, dividends=t)
    ex = DAYS.get_loc(pd.Timestamp("2013-09-26"))
    assert p.grow[ex, 0] / p.grow[ex - 1, 0] == pytest.approx(1 + 10 / 500) and p.grow[ex + 1, 0] == p.grow[ex, 0]
    assert C.ANNUAL == 4


def test_without_a_single_disclosure_the_table_is_empty():
    empty = pd.DataFrame(columns=list(C.WANTED), dtype=str)
    x = pd.DataFrame(500.0, index=DAYS, columns=["a"])
    t, counts = D.table(C.build(C.table(empty), x, x * 0 + 1))
    assert t.empty and list(t.columns) == ["code", "ex_date", "amount", "how"] and not any(counts.values())
