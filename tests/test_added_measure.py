"""番号ごとの、本物の成績と参考の列（docs/jquants_added.md 1.6〜1.9・2 章の「参考の列を足す」）の試験。作った市場だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import book as B
from cfdbot.added import funds as F
from cfdbot.added import measure as X
from cfdbot.added import news, news_extra, picks, picks_extra
from cfdbot.added import ready as A
from cfdbot.added.judge import judge, yearly
from cfdbot.wide.core import t_value
from tests import added_market as M

INDEX = pd.bdate_range("2017-06-01", "2025-06-30")
NUMBERS = (1, 10, 16, 21, 22, 34, 38)
PLANS = {**picks.PLANS, **news.PLANS}


@pytest.fixture(scope="module")
def r():
    got = M.ready_of(**M.lively(INDEX, n=260, seed=5))
    got.paid = got.own[["code", "ex_date", "amount"]].assign(amount=lambda x: x["amount"] * 1.5)
    return got


@pytest.fixture(scope="module")
def plans(r):
    return {n: PLANS[n](r.w) for n in NUMBERS}


@pytest.fixture(scope="module")
def fund():
    rng = np.random.default_rng(1)
    line, other = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, (2, len(INDEX) + 1)), axis=1)
    line[:400] = np.nan                                                               # 投資信託の記録は、途中から
    none = pd.DatetimeIndex([])
    return {A.FUND: A.Fund(line, line * (1 + rng.normal(0, 0.005, len(line))), none), A.NIKKEI: A.Fund(other, other * (1 + rng.normal(0, 0.005, len(other))), none)}


@pytest.fixture(scope="module")
def got(r, plans, fund):
    with pytest.MonkeyPatch.context() as change:
        change.setattr(X.Q, "LEAST_YEARS", 5)                                         # 作った市場は 7 年分だけなので、21 も数えられるように、線を下げる
        out = X.measure(r, plans, fund)
    return out


def net_of(p, plan, side=0.0005, **kw) -> pd.Series:
    x = B.run(p, plan.groups, plan.form, **kw)
    return pd.Series(x.gross - side * x.turn, index=x.months)


def same(stat: dict, number: int, series: pd.Series) -> None:
    """stat が、月ごとの差の並びの、1 年の平均と t 値か。"""
    s = series.dropna()
    if number == 21:
        months, (x,) = yearly(pd.PeriodIndex(s.index), s.to_numpy())
        want = x.mean(), t_value(x), len(x)
    else:
        want = s.mean() * 12, t_value(s.to_numpy()), len(s)
    assert (stat["year"], stat["t"], stat["n"]) == pytest.approx(want, nan_ok=True)


# --------------------------------------------------------------------------- 本物
def test_the_real_numbers_come_from_the_counting_engine_with_a_fixed_seed(r, plans, got):
    assert list(got) == sorted(NUMBERS)
    for n in NUMBERS:
        x = B.run(r.w.prices, plans[n].groups, plans[n].form, seed=X.SEED + n)
        net = x.gross - 0.0005 * x.turn
        assert np.array_equal(got[n].result.rand, x.rand) and np.allclose(got[n].net.to_numpy(), net, atol=1e-15) and got[n].net.index.equals(x.months)
        want = judge(x.months, net, x.gross, x.rand) if n != 21 else None
        if want:
            assert {k: got[n].judged[k] for k in ("n", "verdict", "verdict_ref")} == {k: want[k] for k in ("n", "verdict", "verdict_ref")}
    assert got[10].judged["n"] >= 60 and np.isfinite(got[10].judged["t"])


def test_the_year_end_test_is_judged_once_a_year(got):
    months, (net,) = yearly(got[21].result.months, got[21].net.to_numpy())
    assert got[21].judged["n"] == len(months) == 7 and got[21].judged["year"] == X.stat(21, got[21].net)["year"] == pytest.approx(net.mean())


def test_a_number_with_too_few_months_gets_no_reference_at_all(r, plans, fund):
    got = X.measure(r, {21: plans[21]}, fund)[21]                                     # 本物の線（15 回）には、届かない
    assert got.judged["verdict"] == X.Q.SHORT and not (got.common or got.own or got.more or got.big or got.overs)


def test_two_numbers_never_share_the_same_random_picks_and_a_second_run_is_equal(r, plans, fund):
    a, b = (X.measure(r, {1: plans[1], 2: plans[1]}, fund) for _ in range(2))
    assert not np.array_equal(a[1].result.rand, a[2].result.rand)
    assert np.array_equal(a[1].result.rand, b[1].result.rand) and a[2].judged == b[2].judged


def test_the_costs_of_the_tiny_company_test_are_fifteen_times_as_large(r, plans, fund):
    assert [X.side(n) for n in (1, 5, 40)] == [0.0005, 0.0075, 0.0005] and [X.wide(n) for n in (1, 5)] == [0.0025, 0.015]
    a = X.measure(r, {1: plans[1], 5: plans[1]}, fund)
    assert (a[1].net - a[5].net).to_numpy() == pytest.approx(0.007 * a[1].result.turn)
    same(a[5].common[X.COSTLY], 5, net_of(r.w.prices, plans[1], 0.015))


# --------------------------------------------------------------------------- どの番号にも付ける、参考の列
def test_the_common_references(r, plans, got, fund):
    p = r.w.prices
    for n in NUMBERS:
        common, plan = got[n].common, plans[n]
        assert list(common) == [X.COSTLY, X.INDEX, X.BEFORE, X.AFTER, *A.VARIANTS.values()]
        same(common[X.COSTLY], n, net_of(p, plan, 0.0025))
        if n == 34:
            assert common[X.INDEX] is None and common[A.VARIANTS["last"]] is None
        else:
            same(common[X.INDEX], n, net_of(p, plan, bench=fund[A.FUND].morning))
        for name, words in A.VARIANTS.items():
            if (n, name) != (34, "last"):
                same(common[words], n, net_of(r.variant(name), plan))
        s = X.counted(n, got[n].net)                                                  # 21 は、1 回（12 月〜次の 11 月）を、途中で切らない
        same(common[X.BEFORE], n, s[s.index <= pd.Period("2024-10", "M")])
        same(common[X.AFTER], n, s[s.index >= pd.Period("2024-11", "M")])
    assert [got[21].common[k]["n"] for k in (X.BEFORE, X.AFTER)] == [6, 1]
    assert got[10].common[X.INDEX]["start"] > got[10].common[X.COSTLY]["start"]                             # 投資信託の記録が始まるまでの月は、数えない


def test_holding_or_waiting_with_a_fund_is_counted_against_always_holding_it(r, fund):
    rng, first = np.random.default_rng(3), INDEX.get_loc(pd.Timestamp("2018-01-04"))
    weeks = np.flatnonzero(INDEX.weekday == 0)
    hold = np.repeat(rng.random(len(INDEX) // 5 + 1) < 0.5, 5)[:len(INDEX)]
    plan = F.Switch(A.NIKKEI, hold, weeks, first)
    got = X.measure(r, {37: plan}, fund)[37]
    want = B.timing(INDEX, fund[A.NIKKEI].morning, hold, first, weeks, seed=X.SEED + 37)
    net = pd.Series(want.gross - 0.0005 * want.turn, index=want.months)
    assert np.array_equal(got.result.rand, want.rand) and np.allclose(got.net, net) and got.judged["verdict"] == judge(want.months, net.to_numpy(), want.gross, want.rand)["verdict"]
    common = got.common
    assert list(common) == [X.COSTLY, X.INDEX, X.BEFORE, X.AFTER, *A.VARIANTS.values()]
    same(common[X.COSTLY], 37, pd.Series(want.gross - 0.0025 * want.turn, index=want.months))
    same(common[X.AFTER], 37, net[net.index >= pd.Period("2024-11", "M")])
    late = B.timing(INDEX, fund[A.NIKKEI].evening, hold, first)
    same(common[A.VARIANTS["close"]], 37, pd.Series(late.gross - 0.0005 * late.turn, index=late.months))
    assert [k for k, v in common.items() if v is None] == [X.INDEX, *(A.VARIANTS[k] for k in ("wide", "last", "plain", "paid"))]
    assert not (got.own or got.more or got.big or got.overs)


def test_the_references_of_the_extra_data_numbers_come_from_their_own_lists(r, plans, fund, monkeypatch):
    other = plans[22]
    for part, n in ((picks_extra, 33), (news_extra, 31)):
        monkeypatch.setattr(part, "refs", lambda w, number, of, n=n: {f"{number} の作った参考の列": other} if (number, of) == (n, plans[16]) else {})
    got = X.measure(r, {33: plans[16], 31: plans[16], 26: plans[16]}, fund)
    assert {n: list(g.own) for n, g in got.items()} == {26: [], 31: ["31 の作った参考の列"], 33: ["33 の作った参考の列"]}
    same(got[33].own["33 の作った参考の列"], 33, net_of(r.w.prices, other))


def test_without_the_paid_dividends_that_column_is_empty(r, plans, fund):
    kept, r.paid = r.paid, None
    try:
        got = X.measure(r, {22: plans[22]}, fund)
    finally:
        r.paid = kept
    assert got[22].common[A.VARIANTS["paid"]] is None and got[22].common[A.VARIANTS["plain"]] is not None


def test_moves_beyond_thirty_percent_are_counted_only_while_the_chosen_companies_are_held(r, got):
    p = r.w.prices
    for n in (10, 22, 34):
        items = got[n].result.items
        assert got[n].overs == sum(int(p.over[b:until, c].sum()) for b, c, until in zip(items["b"], items["company"], items["until"], strict=True))
    kept, p.over = p.over, np.zeros_like(p.over)
    try:
        p.over[99:121, :3] = 1                                                        # 99〜120 行目の、始めの 3 社に印
        items = lambda *rows: pd.DataFrame(rows, columns=["b", "company", "until"])
        assert X.overs(p, items((100, 0, 110), (100, 1, 118))) == 10 + 18             # 買った朝から、本当に売れた朝の前まで
        assert X.overs(p, items((100, 0, 110), (105, 0, len(INDEX)))) == 10 + 16      # 重ねて買った分は、別に数える。データの終わりまで持つ分も
        assert X.overs(p, items()) == 0
    finally:
        p.over = kept


def test_the_year_table_adds_the_months_of_each_calendar_year(got):
    t = X.years(got[10])
    s = got[10].net
    assert t.loc[2022] == pytest.approx(s[s.index.year == 2022].sum()) and t.index.tolist() == sorted(set(s.index.year))


def test_the_year_table_of_the_year_end_test_shows_one_round_a_year(got):
    s, t = got[21].net, X.years(got[21])                                              # 1 回 ＝ 12 月〜次の 11 月。年は、その 1 月の年
    assert t.index.tolist() == list(range(2019, 2026)) and t.loc[2024] == pytest.approx(s["2023-12":"2024-11"].sum())


# --------------------------------------------------------------------------- 少数の大当たり
def test_the_share_of_the_largest_items_and_its_yardstick():
    x = np.array([1.0] * 99 + [101.0])
    got = X.big(x)
    assert (got["n"], got["k"]) == (100, 1) and got["top"] == pytest.approx(101 / 200) and got["low"] == pytest.approx(1 / 200)
    assert 0.12 < got["ruler"] < 0.15                                                 # 平均 2・ばらつき 10 の 100 件の、いちばん大きい 1 件の見当は 27
    assert X.big(np.array([1.0] * 250))["k"] == 3 and X.big(np.array([1.0] * 249))["k"] == 2
    for bad in (np.array([1.0, -2.0]), np.array([]), np.array([3.0])):
        assert np.isnan(X.big(bad)["top"])                                            # 儲けの合計が 0 以下・2 件に足りないときは、出さない


def test_the_largest_items_are_shown_for_the_event_forms_and_the_rights_days(got):
    assert {n for n in NUMBERS if got[n].big} == {10, 16, 34}
    x = got[10].result.items
    assert got[10].big["n"] == len(x) and got[10].big["top"] == pytest.approx(X.big((x["money"] * x["excess"]).to_numpy())["top"], nan_ok=True)


# --------------------------------------------------------------------------- 番号ごとの、参考の列
def test_each_number_has_the_references_written_in_the_rules(r, plans, got):
    for n in NUMBERS:
        part = picks if n in picks.PLANS else news
        want = part.refs(r.w, n, plans[n])
        assert list(got[n].own) == list(want)
        for label, plan in want.items():
            if plan.groups:
                same(got[n].own[label], n, net_of(r.w.prices, plan))
            else:
                assert got[n].own[label] is None
    assert len(got[10].own) == 3 and len(got[16].own) == 2 and len(got[1].own) == len(got[34].own) == len(got[38].own) == 1


def test_the_quiet_stocks_show_the_yearly_swing_and_the_deepest_fall_of_both_sides(got):
    sides = got[22].result.sides
    for label, x in zip(("選んだ側", "くらべる組"), sides, strict=True):
        line = np.cumprod(1 + x)
        assert got[22].more[f"{label}の、1 年のふれ"] == pytest.approx(np.std(x, ddof=1) * np.sqrt(12))
        assert got[22].more[f"{label}の、いちばん深い下げ"] == pytest.approx(min(line / np.maximum.accumulate(np.maximum(line, 1)) - 1))
    assert X.fall(np.array([-0.5, 0.2])) == pytest.approx(-0.5)                       # 始めの月からの下げも、数える


def test_the_market_part_is_taken_out_with_a_straight_line():
    months = pd.period_range("2010-01", periods=120, freq="M")
    rng = np.random.default_rng(3)
    m, noise = rng.normal(0.005, 0.04, 120), rng.normal(0, 0.01, 120)
    d = 0.002 + 0.6 * m + noise
    got = X.remainder(pd.Series(d, index=months), pd.Series(m, index=months))
    x = np.column_stack([np.ones(120), m])
    a, b = np.linalg.solve(x.T @ x, x.T @ d)
    left = d - a - b * m
    error = np.sqrt((left @ left) / 118 * np.linalg.inv(x.T @ x)[0, 0])
    assert (got["year"], got["t"], got["slope"]) == pytest.approx((a * 12, a / error, b))


def test_the_market_line_is_the_average_of_every_target_company_month_by_month(r, plans, got):
    w, first = r.w, min(g.b for g in plans[34].groups)
    line = X.market(w, first)
    assert line.index.equals(got[34].result.months)
    month = pd.Period("2021-05", "M")
    b, e = w.first(month.ordinal), w.first(month.ordinal + 1)
    on = w.target(b, "all") & w.prices.can_buy[b]
    assert line.loc[month] == pytest.approx((w.prices.grow[np.minimum(w.prices.sell_at[e, on], w.prices.stop[b, on]), on] / w.prices.grow[b, on]).mean() - 1, abs=1e-12)
    want = X.remainder(got[34].net, line)
    assert got[34].more["市場の動きを除いた残り"] == pytest.approx(want) and got[34].big["low"] <= got[34].big["top"] or np.isnan(got[34].big["top"])


def test_the_learning_test_is_put_next_to_the_mixed_test(r, plans, got, fund):
    late = picks.Plan(plans[38].form, plans[38].groups[10:])
    both = X.measure(r, {38: plans[38], 39: late}, fund)
    d = (both[39].net - both[38].net).dropna()
    label = "JM-38 との差（同じ月だけ）"
    assert len(d) > 12 and d.abs().max() > 1e-6
    same(both[39].more[label], 38, d)
    alone = X.measure(r, {39: late}, fund, before={38: got[38].net})                  # 前の回に計算した 38 を、読んでくる
    same(alone[39].more[label], 38, d)
    assert X.measure(r, {39: late}, fund)[39].more == {}
