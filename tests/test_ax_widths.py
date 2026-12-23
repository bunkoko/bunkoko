"""ふれの少ない答え合わせ（cfdbot/ax/widths.py）。docs/arxiv_calc.md 2.14。

期待する数字は、手の計算・素直なくり返し・別の道具（cfdbot/news.py の、本番の geo_vol の計算）で出したもの。
"""

from math import pi, sqrt

import numpy as np
import pandas as pd
import pytest

from cfdbot import news
from cfdbot.ax import widths as W


# --------------------------------------------------------------------------- 1 日の物差し 2 つ
def test_the_two_yardsticks_by_hand():
    """道は、前の日の終値を 0 と見たもの。幅には、前の日の終値も入れる（ずっと上にいた日は、下のはしが 0）。"""
    path = np.array([[0.3, 1.0, 0.4], [-0.5, 0.7, -0.2], [-0.1, -0.9, -0.6]])[:, :, None]      # 3 日 × 3 歩 × 1 商品
    close, span = W.yardsticks(path)
    assert close[:, 0] == pytest.approx([0.4, 0.2, 0.6])
    assert span[:, 0] == pytest.approx([1.0, 1.2, 0.9])


def test_the_width_of_a_day_swings_less_than_its_close():
    """1 日のふれが 1 の道: |終値の動き| の平均は √(2/π)、幅の平均は √(8/π) から、48 歩ごとにしか見ない分（両はしで 0.5826/√48 ずつ）を引いたもの。"""
    path = W.paths(np.random.default_rng(1), 20_000)
    close, span = W.yardsticks(path)
    assert close.mean() == pytest.approx(sqrt(2 / pi), rel=0.02)
    assert span.mean() == pytest.approx(sqrt(8 / pi) - 2 * 0.5826 / sqrt(48), rel=0.02)
    assert span.std() / span.mean() < 0.5 * close.std() / close.mean()


def test_two_products_move_almost_together_and_one_does_not():
    last = W.paths(np.random.default_rng(2), 20_000)[:, -1]
    assert np.corrcoef(last.T)[np.triu_indices(3, 1)] == pytest.approx([0.95, 0.2, 0.2], abs=0.025)


# --------------------------------------------------------------------------- ふだんの何倍か
def test_the_usual_size_uses_only_the_sixty_days_before():
    y = np.random.default_rng(3).random((312, 3)) + 0.5
    got = W.ratios(y)
    assert got.shape == (252, 3)
    for t in (60, 61, 200, 311):
        for k in range(3):
            assert got[t - 60, k] == pytest.approx(y[t, k] / (sum(y[t - 60:t, k].tolist()) / 60))


def test_the_answer_matches_the_real_tool():
    """本番の道具（cfdbot/news.py）に、同じ値動きの終値を渡す。印は「決めた日」に付き、次の日を見る。ここの印は「次の日」に付くので、1 日ずれる。"""
    rng = np.random.default_rng(4)
    moves = rng.standard_normal((313, 3)) * 0.01
    after = np.zeros(252, bool)
    after[[5, 6, 90, 251]] = True
    real = []
    for k in range(3):
        close = pd.Series(100 * np.exp(moves[:, k].cumsum()), pd.bdate_range("2030-01-01", periods=313))
        m = news.MarketDaily.from_close("x", close, "America/New_York")
        decided = np.zeros(313, bool)
        decided[np.flatnonzero(after) + 61 - 1] = True           # 61 日目からが、数える 1 年
        real.append(news.vol_ratios(m, decided))
    value, _ = W.judge(W.ratios(np.abs(moves[1:])), after, np.array([30]))
    assert value == pytest.approx(np.concatenate(real).mean())


# --------------------------------------------------------------------------- 時期をずらした偶然
def test_the_shifts_wrap_around_the_year_and_pool_the_products():
    """印を k 日あとにずらす（はみ出た分は年の始めへ）。割合だけを見るので、向きのまちがいが隠れないよう、たくさんの並びで試す。"""
    rng = np.random.default_rng(5)
    for _ in range(40):
        q, after, shifts = rng.random((252, 3)), rng.random(252) < 0.1, rng.integers(30, 223, 7)
        value, better = W.judge(q, after, shifts)
        days = np.flatnonzero(after).tolist()
        by_hand = [np.mean([q[(d + k) % 252, j] for d in days for j in range(3)]) for k in shifts.tolist()]
        assert value == pytest.approx(np.mean([q[d, j] for d in days for j in range(3)]))
        assert better == pytest.approx(np.mean([x < value for x in by_hand]))


@pytest.mark.parametrize("value, better, word", [(1.01, 0.90, True), (1.00, 0.99, False), (1.30, 0.895, False), (0.97, 1.0, False)])
def test_it_lasted_only_above_one_and_better_than_nine_in_ten(value, better, word):
    assert W.lasted(value, better) is word


def test_surges_come_in_runs_and_add_up_to_about_twenty_days():
    rng, days, starts = np.random.default_rng(6), [], []
    for _ in range(400):
        f = W.surges(rng)
        days.append(int(f.sum()))
        starts.append(int(f[0]) + int((f[1:] & ~f[:-1]).sum()))
    assert min(days) >= 20 and np.mean(days) < 22
    assert 1.6 < np.sum(days) / np.sum(starts) < 2.4             # 続く長さは、平均 2 日くらい


# --------------------------------------------------------------------------- 通しで
@pytest.fixture(scope="module")
def small():
    return W.compute(worlds=300, effects=(1.0, 1.17, 3.0))


def test_with_no_effect_a_little_more_than_one_in_ten_passes_by_luck(small):
    """効き目が無ければ、急増の時期は、ずらした時期と同じくじ引き。90% より上に来るのは 10 回に 1 回くらい。

    近い時期（30 日以内。1 年の 4 分の 1 ほど）は荒さが似ているのに、くらべる中に入らないので、少し多くなる（多くても 0.1 × 0.75 ＋ 0.25 まで）。
    """
    for ruler in ("close", "span"):
        assert 0.05 < small["1"][ruler]["lasted"] < 0.20
        assert small["1"][ruler]["ratio"] == pytest.approx(1.0, abs=0.05)


def test_a_huge_effect_is_always_seen_and_the_ratio_grows_with_it(small):
    """3 倍の日が、ふだんの平均にも混ざる（60 日のうち 5 日ほど）ので、見える倍率は 3 より小さい: およそ 3 ÷（1 ＋ 2 × 20 ÷ 252）＝ 2.6。"""
    for ruler in ("close", "span"):
        assert small["3"][ruler]["lasted"] == 1.0
        assert small["3"][ruler]["ratio"] == pytest.approx(3 / (1 + 2 * 20 / 252), rel=0.06)
        assert small["1"][ruler]["lasted"] < small["1.17"][ruler]["lasted"]


def made_up(close, span):
    def row(c, s, r):
        return {"close": {"lasted": c, "ratio": r, "spread": 0.12}, "span": {"lasted": s, "ratio": r, "spread": 0.08}}
    return {"worlds": 400, "1": row(0.11, 0.1, 1.05), "1.1": row(0.25, 0.33, 1.09), "1.17": row(close, span, 1.15)}


def test_the_reading_follows_the_numbers():
    better, same = "\n".join(W.lines(made_up(0.38, 0.52))), "\n".join(W.lines(made_up(0.52, 0.52)))
    assert "38% から 52% に上がる" in better and "上がらなかった" in same
    assert "効き目が無くても、「続いた」になることが 11%" in better and "10 回に 1 回ほどは、まぐれで通る" in better and "運の幅" in better
    assert "1 より少し上（1.05 倍）" in better and "この作った世界では" in better and "本物の相場で" in better
    assert "1.10 倍" in better and "25%" in better and "33%" in better
    for text in (better, same):
        assert "docs/news.md" in text and "何も足さない" in text


def test_the_part_has_its_number():
    assert [(p.number, p.item) for p in W.PARTS] == [("14", "AX-23")]
