"""「先に動く・後から動く」の見える限界（cfdbot/ax/leadlag.py）。docs/arxiv_calc.md 2.13。

期待する数字は、1 組ずつの素直なくり返し・別の式・くじを使わない式で出したもの。
"""

from math import sqrt
from statistics import NormalDist, mean, pstdev

import numpy as np
import pytest

from cfdbot.ax import leadlag as L


def world(days, markets, seed=1):
    return np.random.default_rng(seed).standard_normal((days, markets))


# --------------------------------------------------------------------------- いちばん良い 1 組
def test_the_best_pair_is_the_largest_of_every_pair_counted_one_by_one():
    moves = world(300, 4)
    r = moves.tolist()
    strengths = []
    for i in range(4):
        for j in range(4):                                       # 同じ市場どうし（自分の昨日と今日）も 1 組に数える
            daily = [r[t - 1][i] * r[t][j] for t in range(1, 300)]
            strengths.append(abs(mean(daily) / pstdev(daily) * sqrt(252)))
    assert L.best_pair(moves) == pytest.approx(max(strengths))


@pytest.mark.parametrize("lag, seen", [(0, False), (1, True), (2, False)])
def test_only_a_lead_of_exactly_one_day_stands_out(lag, seen):
    """市場 0 の動きを、市場 1 が lag 日あとにまねる。見えてよいのは、ちょうど 1 日のときだけ（同じ日の動きを使うと、先の値を見たことになる）。"""
    moves = world(2520, 3)
    copied = moves.copy()
    copied[lag:, 1] = moves[: 2520 - lag, 0]
    assert (L.best_pair(copied) > 5) == seen
    assert (L.best_mix(copied) > 5) == seen


def test_a_lead_in_the_opposite_direction_counts_as_well():
    moves = world(2520, 3)
    moves[1:, 1] = -moves[:-1, 0]
    assert L.best_pair(moves) > 5


# --------------------------------------------------------------------------- いちばん良い混ぜ方
def test_no_mixture_beats_the_best_mixture_and_one_reaches_it():
    """混ぜ方 ＝ 昨日の動きを重み u で混ぜた 1 つの合図 × 今日の動きを重み v で混ぜた 1 つの束（重みは 2 乗の合計が 1）。"""
    moves, rng = world(1000, 5), np.random.default_rng(2)
    before, after = moves[:-1], moves[1:]

    def shown(u, v):
        return np.mean((before @ u) * (after @ v)) * sqrt(252)

    def unit(x):
        return x / np.linalg.norm(x)

    best = L.best_mix(moves)
    assert max(shown(unit(rng.standard_normal(5)), unit(rng.standard_normal(5))) for _ in range(3000)) <= best
    u = unit(np.ones(5))
    for _ in range(500):                                         # 片方ずつ、いちばん良い重みに直していく
        v = unit(after.T @ (before @ u))
        u = unit(before.T @ (after @ v))
    assert shown(u, v) == pytest.approx(best)
    assert np.std((before @ u) * (after @ v)) == pytest.approx(1, abs=0.1)       # 1 日のふれは、ほぼ 1（だから、平均がそのまま強さ）


def test_free_weights_on_every_pair_reach_even_further():
    """どの組にも好きな重みを付けてよい（2 乗の合計が 1）なら、いちばん良いのは、重みを平均の儲けに比例させたとき。"""
    moves = world(700, 4)
    gains = np.array([[np.mean(moves[:-1, i] * moves[1:, j]) for j in range(4)] for i in range(4)])
    weights = gains / sqrt((gains**2).sum())
    assert L.all_pairs(moves) == pytest.approx((weights * gains).sum() * sqrt(252))
    assert L.all_pairs(moves) >= L.best_mix(moves)


# --------------------------------------------------------------------------- 通しで
@pytest.fixture(scope="module")
def small():
    return L.compute(worlds=60, markets=(10, 25), years=(5, 10))


@pytest.mark.parametrize("n, years", [(10, 5), (10, 10), (25, 5), (25, 10)])
def test_luck_alone_looks_as_strong_as_theory_says(small, n, years):
    """1 組ずつの見かけの強さは、ばらつき 1/√年数 の釣り鐘。n² 個のうちのいちばん大きいものの、まん中と 20 回に 1 回。"""
    got = small[str(n)][str(years)]
    for q, name, slack in ((0.5, "middle", 0.05), (0.95, "rare", 0.16)):
        want = NormalDist().inv_cdf((1 + q ** (1 / n**2)) / 2) / sqrt(years)
        assert got["pair"][name] == pytest.approx(want, rel=slack)
    assert got["mix"]["middle"] == pytest.approx(2 * sqrt(n / years), rel=0.12)  # 大きな表の、いちばん大きい値の式（はし）
    assert got["all"]["middle"] == pytest.approx(n / sqrt(years), rel=0.05)


def test_every_pair_is_counted(small):
    assert small["10"]["5"]["pairs"] == 100 and small["25"]["5"]["pairs"] == 625


def made_up(pair, mix):
    cell = {"pairs": 3481, "pair": {"middle": pair, "rare": pair + 0.1}, "mix": {"middle": mix, "rare": mix + 0.2}, "all": {"middle": 11.8, "rare": 12.0}}
    return {"worlds": 200, "10": {"5": cell, "25": cell}, "59": {"5": cell, "25": {**cell, "pair": {"middle": 0.76, "rare": 0.91}}}}


def test_the_reading_quotes_the_widest_search():
    text = "\n".join(L.lines(made_up(1.4, 3.1)))
    assert "0.76（0.91）" in text and "1.40（1.50）" in text and "3.10（3.30）" in text
    assert "0.91 より弱い関係は、総当たりでは見分けられない（1 つの合図と 1 つの束に混ぜるところまで探すなら 3.30、どの組にも好きな重みを付けるなら 12.0）" in text
    assert "必ず見つかる、という意味ではない" in text and "半分ほど" in text
    assert "この表の数字を先に書く" in text


def test_the_part_has_its_number():
    assert [(p.number, p.item) for p in L.PARTS] == [("13", "AX-22")]
