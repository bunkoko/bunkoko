"""足す検証の、判定と「偶然でもいくつ通るか」（docs/jquants_added.md 1.7〜1.9）の試験。値段は使わない。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import judge as G


def months(n: int, start: str = "2009-07") -> pd.PeriodIndex:
    return pd.period_range(start, periods=n, freq="M")


def wave(n: int, mean: float, size: float = 0.01) -> np.ndarray:
    """平均が mean で、上下に size ずつふれる並び（t 値は、およそ mean ÷ size × √n）。"""
    return mean + size * np.where(np.arange(n) % 2, 1.0, -1.0)


def none(n: int, draws: int = 300) -> np.ndarray:
    return np.zeros((draws, n))


# --------------------------------------------------------------------------- 判定（1.8）
def test_a_test_that_meets_all_four_lines_looks_usable():
    d = wave(120, 0.003)
    j = G.judge(months(120), d, d, none(120))
    assert (j["verdict"], j["n"]) == ("使えそう", 120)
    assert j["year"] == pytest.approx(0.036) and j["t"] == pytest.approx(3.27, abs=0.02) and j["t2"] == pytest.approx(2.30, abs=0.02)
    assert str(j["start"]) == "2009-07" and str(j["split"]) == "2014-07" and str(j["end"]) == "2019-06" and j["better"] == 1


def test_an_odd_number_of_months_gives_the_later_half_one_more():
    d = np.array([-0.01] + [0.02] * 0 + [0.02] * 60)
    j = G.judge(months(61), d, d, none(61))
    assert str(j["split"]) == "2012-01" and j["first"] == pytest.approx((-0.01 + 0.02 * 29) / 30) and j["second"] == pytest.approx(0.02)


def test_a_weak_later_half_leaves_it_undecided():
    d = np.concatenate([wave(60, 0.006), wave(60, 0.0005)])
    j = G.judge(months(120), d, d, none(120))
    assert j["t"] > 1.65 > j["t2"] and j["second"] > 0 and j["verdict"] == "まだ判断できない"


@pytest.mark.parametrize("d", [np.concatenate([wave(60, -0.0005), wave(60, 0.01)]), wave(120, 0.001)], ids=["前半がマイナス", "全期間の t 値が足りない"])
def test_missing_the_first_or_the_whole_period_line_is_not_usable(d):
    assert G.judge(months(120), d, d, none(120))["verdict"] == "使えない"


def test_the_random_picks_are_compared_before_costs_and_need_ninety_five_percent():
    n = 120
    net, gross = wave(n, 0.003), wave(n, 0.004)
    rand = lambda lower: np.vstack([np.full((lower, n), 0.0039), np.full((300 - lower, n), 0.0041)])
    assert G.judge(months(n), net, gross, rand(285))["verdict"] == "使えそう"
    j = G.judge(months(n), net, gross, rand(284))
    assert j["verdict"] == "使えない" and j["better"] == pytest.approx(284 / 300)
    weak = np.concatenate([wave(60, 0.006), wave(60, 0.0005)])
    assert G.judge(months(n), weak, gross, rand(284))["verdict"] == "使えない"            # 後半も、でたらめとの比べも足りない


def test_the_reference_column_raises_only_the_whole_period_line():
    n = 120
    j = G.judge(months(n), wave(n, 0.002), wave(n, 0.002), none(n))
    assert 1.65 < j["t"] < 2.681 and j["verdict"] == "まだ判断できない"
    strong = np.concatenate([wave(60, 0.001), wave(60, 0.003)])
    j = G.judge(months(n), strong, strong, none(n))
    assert (j["verdict"], j["verdict_ref"]) == ("使えそう", "まだ判断できない") and 1.65 < j["t"] < 2.681


def test_too_few_months_are_not_judged_and_show_no_result():
    d = wave(59, 0.01)
    j = G.judge(months(59), d, d, none(59))
    assert j["verdict"] == j["verdict_ref"] == G.SHORT and j["n"] == 59
    assert all(np.isnan(j[k]) for k in ("year", "first", "second", "t", "t2", "better"))


# --------------------------------------------------------------------------- JM-21（1 回を 1 つと数える）
def test_the_year_end_test_is_counted_once_a_year_with_its_selling_cost():
    m = pd.period_range("2010-01", "2013-02", freq="M")
    x = pd.Series(0.0, index=m)
    x[["2010-01", "2010-02", "2010-12", "2011-01", "2011-02", "2011-12", "2012-01", "2012-02", "2012-12", "2013-01", "2013-02"]] = [1, 10, 2, 20, 200, 3, 30, 300, 4, 40, 400]
    at, rows = G.yearly(m, x.to_numpy(), np.vstack([x.to_numpy()] * 2))
    assert [str(p) for p in at] == ["2010-01", "2011-01", "2012-01", "2013-01"]
    assert rows[0].tolist() == [11, 222, 333, 444] and rows[1].shape == (2, 4) and rows[1][1].tolist() == [11, 222, 333, 444]


def test_the_months_after_the_last_round_do_not_make_another_round():
    m = pd.period_range("2009-12", "2027-03", freq="M")                                # 組は 2025 年の終わりまで。データは、その後もある
    at, (one, many) = G.yearly(m, np.ones(len(m)), np.ones((2, len(m))))
    assert len(at) == len(one) == 17 and [str(at[0]), str(at[-1])] == ["2010-01", "2026-01"] and set(one) == {12} and many.shape == (2, 17)


def test_the_year_end_test_needs_fifteen_years_and_is_shown_per_year():
    d = np.where(np.arange(17) % 2, 0.03, 0.01)
    at = pd.PeriodIndex([f"{y}-01" for y in range(2010, 2027)], freq="M")
    j = G.judge(at, d, d, none(17), least=G.LEAST_YEARS, times=1)
    assert j["verdict"] == "使えそう" and j["year"] == pytest.approx(d.mean()) and str(j["split"]) == "2018-01"
    assert G.judge(at[:14], d[:14], d[:14], none(14), least=G.LEAST_YEARS, times=1)["verdict"] == G.SHORT


# --------------------------------------------------------------------------- 偶然でもいくつ通るか（1.8）
def series(**kw) -> dict[int, pd.Series]:
    return {int(k[1:]): pd.Series(v, index=months(len(v))) for k, v in kw.items()}


def test_every_test_shares_the_same_flipped_months():
    d = np.random.default_rng(1).normal(0, 0.01, 100)
    got = G.flips(series(n1=d, n2=d * 3, n3=-d, n7=d[:80]), n=2000)
    assert list(got.columns) == [1, 2, 3, 7] and len(got) == 2000 and got.dtypes.eq(bool).all()
    assert (got[1] == got[2]).all() and not (got[1] & got[3]).any() and 0 < got[1].mean() < 0.06
    assert G.flips(series(n7=d[:80], n1=d), n=2000)[1].equals(got[1])                    # 並べ方で変わらない


def test_passes_are_counted_by_kind_and_the_first_eight_are_counted_apart():
    p = pd.DataFrame({1: [1, 1, 0, 0], 2: [1, 0, 0, 0], 13: [1, 0, 1, 0], 14: [1, 0, 0, 0], 16: [1, 0, 0, 0], 40: [0, 1, 0, 0]}, dtype=bool)
    got = G.by_chance(p, {1, 2, 13, 40})
    assert (got["real"], got["real_kinds"], got["real_eight"]) == (4, 2, 3)               # 安い会社（1・2）と発表（13）。40 は、種類に数えない
    assert got["mean"] == pytest.approx((5 + 2 + 1 + 0) / 4) and got["any"] == pytest.approx(0.75) and got["atleast"] == pytest.approx(0.25)
    assert got["any_kinds"] == pytest.approx(0.75) and got["three_kinds"] == pytest.approx(0.25)
    assert got["any_eight"] == pytest.approx(0.5) and got["mean_eight"] == pytest.approx((3 + 2) / 4)


def test_the_quiet_test_joins_the_cheap_kind_when_they_overlap_and_the_buyout_test_can_be_left_out():
    p = pd.DataFrame({1: [True], 20: [True], 34: [True]})
    assert G.by_chance(p, {1, 20, 34})["real_kinds"] == 3
    assert G.by_chance(p, {1, 20, 34}, joined=True)["real_kinds"] == 2
    assert G.by_chance(p, {1, 20, 34}, market_only=True)["real_kinds"] == 2


@pytest.mark.parametrize(("kinds", "words"), [(0, "使えるものは見つからなかった"), (1, "まぐれと見分けられない"), (2, "まぐれと見分けられない"), (3, "まぐれだけでは起きにくい")])
def test_the_number_of_kinds_decides_the_words(kinds, words):
    assert G.reading(kinds) == words


def test_all_thirty_nine_numbers_have_a_name_and_a_kind():
    assert set(G.NAMES) == set(range(1, 41)) - {25} and len(G.NAMES) == 39
    kinds = {n: G.kind(n) for n in G.NAMES if n != 40}
    assert len(set(kinds.values())) == 15 and G.kind(40) is None
    assert {n for n, k in kinds.items() if k == kinds[1]} == {1, 2, 3, 4, 5, 6, 38, 39}
    assert {n for n, k in kinds.items() if k == kinds[7]} == {7, 8, 9, 27} and {n for n, k in kinds.items() if k == kinds[10]} == {10, 11, 12, 13, 14, 15}
    assert {n for n, k in kinds.items() if k == kinds[17]} == {17, 18, 19, 21} and {n for n, k in kinds.items() if k == kinds[20]} == {20, 22, 26, 28}
    assert kinds[31] == kinds[32] and kinds[29] == kinds[37]


def test_the_best_of_all_is_compared_with_the_best_of_random_worlds():
    rng = np.random.default_rng(3)
    noise = {n: pd.Series(rng.normal(0, 0.01, 120), index=months(120)) for n in (1, 2, 3, 9)}
    best = noise | {16: pd.Series(rng.normal(0.006, 0.01, 120), index=months(120)), 40: pd.Series(rng.normal(0.05, 0.01, 120), index=months(120))}
    number, t, p = G.best_of(best, n=2000)
    assert number == 16 and t == pytest.approx(G.t_value(best[16])) and p < 0.01          # 40 は、入れない
    assert G.best_of(noise, n=2000)[2] > 0.1
