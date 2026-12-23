"""止める線に運だけで届く確率（AX-11）と、賭ける割合の式（AX-12）。docs/arxiv_calc.md 2.1・2.2。

期待する数字は、手で出したもの・知られた式・論文の表・別のやり方（乱数を使わない積み上げ）で出したもの。
"""

import copy
import re
from math import exp, log, pi, sqrt
from statistics import NormalDist

import numpy as np
import pytest

from cfdbot.ax import stopline as S

PHI = NormalDist().cdf


def given(z):
    """決めた値を、そのままくじとして使う（日 × 道）。"""
    return lambda paths: iter(np.asarray(z, dtype=float))


# --------------------------------------------------------------------------- 線に届く確率
def by_hand(line, swing, strength, z) -> bool:
    """1 本の道を、決まりの文のとおりに 1 日ずつ進める。"""
    money = best = 1.0
    for x in z:
        money *= 1 + strength * swing / 252 + swing / sqrt(252) * x
        best = max(best, money)
        if money <= best * (1 - line):
            return True
    return False


def test_touch_agrees_with_a_slow_loop_written_from_the_rules():
    z = np.random.default_rng(1).standard_normal((3 * 252, 40))
    cells = [(0.20, 0.10, 0.0), (0.20, 0.15, 0.5), (0.40, 0.30, 1.0)]
    got = S.touch(cells, years=(1, 3), paths=40, luck=given(z))
    want = [[np.mean([by_hand(*c, z[:252 * y, p]) for p in range(40)]) for y in (1, 3)] for c in cells]
    assert got.tolist() == want
    assert 0 < got[0, 1] < 1 and got[1, 0] < got[1, 1]                                         # どの道も同じ答え、ではない


def test_the_last_day_of_the_year_counts_and_the_next_day_does_not():
    z = np.zeros((3 * 252, 2))
    z[251, 0] = z[252, 1] = -80.0                                                              # ふれ 10% なら、1 日で半分。1 本目は 252 日め、2 本目は 253 日め
    assert S.touch([(0.40, 0.10, 0.0)], years=(1, 3), paths=2, luck=given(z)).tolist() == [[0.5, 1.0]]


def test_the_fall_is_measured_from_the_highest_so_far_and_the_start_is_a_high():
    day = 0.10 / sqrt(252)                                                                     # 1 日の動き ＝ day × くじ
    z = np.zeros((252, 4))
    z[0, 0] = -0.21 / day                                                                      # 始めの日に 21% 減る → 届く
    z[0, 1] = -0.19 / day                                                                      # 19% なら届かない
    z[:2, 2] = np.array([0.50, -0.21]) / day                                                   # 1.5 倍に増えてから 21% 減る（始めより多いが、届く）
    z[:3, 3] = np.array([-0.15, 0.10, -0.12]) / day                                            # 0.85 → 0.935 → 0.823（始めの 1 から 17.7% → 届かない）
    assert S.touch([(0.20, 0.10, 0.0)], years=(1,), paths=4, luck=given(z)).tolist() == [[0.5]]


def test_the_lowest_point_is_what_the_line_is_compared_with():
    """「高値から何 % 減ったか」を、道ごとに返す。線に届いた割合は、それを数えただけ。"""
    day = 0.10 / sqrt(252)
    z = np.zeros((252, 3))
    z[:2, 0] = np.array([0.50, -0.21]) / day                                                    # 1.5 倍に増えてから、21% 減る
    z[:3, 1] = np.array([-0.15, 0.10, -0.12]) / day                                             # 1 → 0.85 → 0.935 → 0.8228
    got = S.lowest([(0.10, 0.0)], years=(1,), paths=3, luck=given(z))
    assert got.shape == (1, 1, 3) and got[0, 0] == pytest.approx([0.79, 0.8228, 1.0])           # 上がりも下がりもしなければ 1


def mirror(depth, years) -> float:
    """平均の儲けが 0 の、なめらかな動きが、高値から depth（1 年のふれの何倍か）まで下がる確率（鏡に映す式）。
    下げ ＝ 動きの絶対値と同じ散らばり方をするので、「上下どちらかの depth に届く確率」と同じ。"""
    return 1 - 4 / pi * sum((-1) ** k / (2 * k + 1) * exp(-(((2 * k + 1) * pi) ** 2) * years / (8 * depth**2)) for k in range(60))


@pytest.mark.parametrize("line", [0.001, 0.002])
def test_without_drift_the_share_matches_the_mirror_formula(line):
    """ふれが、とても小さければ、掛け算と足し算は同じ。1 日に 1 回だけ見る分、線は 2 × 0.5826 日ぶん遠くなる（Siegmund の直し）。"""
    got = S.touch([(line, 0.001, 0.0)], years=(1, 3), paths=20_000)[0]
    want = [mirror(line / 0.001 + 2 * 0.5826 / sqrt(252), y) for y in (1, 3)]
    assert got == pytest.approx(want, abs=0.01)


def by_layers(line, swing, strength, years, n=400) -> float:
    """乱数を使わない別のやり方: 「資産 ÷ それまでの最高値」の対数を細かく区切り、1 日ずつ確率を移していく。"""
    floor = log(1 - line)
    edge = np.linspace(0, floor, n + 1)
    at = np.r_[0.0, (edge[1:] + edge[:-1]) / 2]                                               # 0 番 ＝ 最高値の上
    phi = np.vectorize(PHI)
    under = phi((np.exp(edge[None, :] - at[:, None]) - 1 - strength * swing / 252) / (swing / sqrt(252)))
    move = np.column_stack([1 - under[:, 0], under[:, :-1] - under[:, 1:]])
    p = np.r_[1.0, np.zeros(n)]
    for _ in range(252 * years):
        p = p @ move
    return 1 - p.sum()


@pytest.mark.parametrize("cell", [(0.20, 0.10, 0.0), (0.20, 0.10, 0.5), (0.20, 0.20, 0.5), (0.40, 0.20, 0.0)])
def test_with_drift_and_compounding_the_share_matches_a_calculation_without_random_numbers(cell):
    assert S.touch([cell], years=(3,), paths=20_000)[0, 0] == pytest.approx(by_layers(*cell, 3), abs=0.012)


# --------------------------------------------------------------------------- くじの形
def drawn(luck, paths, days) -> np.ndarray:
    return np.array([z for _, z in zip(range(days), luck(paths))])


def test_every_luck_has_mean_zero_and_the_same_yearly_swing():
    for luck, room in ((S.bell, 0.01), (S.jumps, 0.05), (S.storms, 0.05)):
        z = drawn(luck, 4_000, 252)
        assert z.shape == (252, 4_000) and abs(z.mean()) < 0.01
        assert (z**2).mean() == pytest.approx(1.0, abs=room)                                    # 長い目で見た年のふれは同じ


def test_jumps_follow_the_t_table_for_four_degrees():
    z = np.abs(drawn(S.jumps, 20_000, 50)).ravel()
    # t の表（自由度 4）: 大きさが 2.776 を超えるのは 20 回に 1 回、4.604 を超えるのは 100 回に 1 回。√2 で割って、ばらつきを 1 にそろえる
    assert np.quantile(z, [0.95, 0.99]) == pytest.approx([2.776 / sqrt(2), 4.604 / sqrt(2)], rel=0.02)


def test_storms_remember_yesterday_and_start_in_their_usual_state():
    z = drawn(S.storms, 8_000, 400)
    x = np.log(z**2)                                                                            # ＝ 2 × ふれの対数 ＋ くじの分。くじの分は、日ごとにばらばら
    x -= x.mean()
    apart = {k: (x[k:] * x[:-k]).mean() for k in (1, 50)}
    assert apart[1] == pytest.approx(4 * 0.4**2 * 0.98, abs=0.03) and apart[50] == pytest.approx(4 * 0.4**2 * 0.98**50, abs=0.03)
    first = np.log(z[0] ** 2).var()                                                             # 始めの日から、ばらつき 0.4 がある（全部が「ふつう」から始まるのではない）
    assert first == pytest.approx(pi**2 / 2 + 4 * 0.4**2, abs=0.35) and (z[0] ** 4).mean() > 4.5


# --------------------------------------------------------------------------- ふつうの下げの深さと長さ（足し算）
def test_falls_by_hand():
    day = 1 / sqrt(252)
    z = np.zeros((3 * 252, 2))
    z[:6, 0] = np.array([1.0, -0.5, -0.3, 0.2, 0.7, -0.1]) / day                                # 1.0 → 0.5 → 0.2 → 0.4 → 1.1（取り戻した） → 1.0 → ずっと 1.0
    z[:, 1] = 0.001                                                                             # 上がるだけの道
    deep, long = S.falls([0.0], years=(1, 3), paths=2, luck=given(z))
    assert deep.shape == long.shape == (1, 2, 2)                                                # 強さ × 年数 × 道
    assert deep[0, :, 0] == pytest.approx([0.8, 0.8])                                           # 1.0 → 0.2
    # 高値を下回っていた日: 2〜4 日めの 3 日と、6 日めから窓の終わりまで（まだ取り戻していない分も数える）
    assert long[0, :, 0] == pytest.approx([(252 - 5) / 252, (756 - 5) / 252])
    assert deep[0, 1, 1] == 0 and long[0, 1, 1] == 0


def test_a_closed_stretch_is_not_glued_to_the_next_one():
    day = 1 / sqrt(252)
    z = np.zeros((252, 1))
    z[[0, 100, 101, 251], 0] = np.array([-1.0, 1.0, -0.5, 0.5]) / day                           # 1 日めに下がり、101 日めに取り戻し、102 日めにまた下がって、252 日めに取り戻す
    assert S.falls([0.0], years=(1,), paths=1, luck=given(z))[1].item() == pytest.approx(150 / 252)     # 100 日と 150 日の、長いほう


def test_drift_makes_falls_shallower():
    z = np.random.default_rng(5).standard_normal((252, 300))
    deep, long = S.falls([0.0, 1.0], years=(1,), paths=300, luck=given(z))
    assert (deep[1] <= deep[0]).all() and (long[1] <= long[0]).all() and deep[1].mean() < deep[0].mean() - 0.1


PAPER = {   # arXiv 2608.00127 の 7 ページの表 1（まん中, 10 回に 1 回）。強さ × 年数
    "deep": {(0.5, 1): (0.90, 1.57), (0.5, 3): (1.45, 2.45), (0.5, 5): (1.78, 2.96), (1.0, 1): (0.77, 1.32), (1.0, 3): (1.16, 1.89), (1.0, 5): (1.37, 2.16)},
    "long": {(0.5, 1): (0.49, 0.92), (0.5, 3): (1.25, 2.51), (0.5, 5): (1.87, 3.91), (1.0, 1): (0.39, 0.82), (1.0, 3): (0.85, 1.80), (1.0, 5): (1.17, 2.43)}}


def test_falls_match_the_published_table():
    got = dict(zip(("deep", "long"), S.falls([0.5, 1.0], years=(1, 3, 5), paths=20_000)))
    for name, cells in PAPER.items():
        for (strength, y), want in cells.items():
            x = got[name][(0.5, 1.0).index(strength), (1, 3, 5).index(y)]
            assert np.quantile(x, [0.5, 0.9]) == pytest.approx(want, abs=0.05), (name, strength, y)


# --------------------------------------------------------------------------- 「もう効いていない」見込み
def test_belief_by_hand():
    after, quiet = S.belief(0.40, 0.10)                                                         # 半々から始めて、効き目なしなら 40%・効いていれば 10% 届く
    assert after == pytest.approx(0.8) and quiet == pytest.approx(0.6 / 1.5)
    assert S.belief(0.3, 0.3) == pytest.approx((0.5, 0.5))                                      # 同じだけ届くなら、何も分からない
    assert S.belief(0.0, 0.0)[0] is None and S.belief(1.0, 1.0)[1] is None                      # 1 本も届かない（全部届く）なら、出せない


# --------------------------------------------------------------------------- AX-11 の表
@pytest.fixture(scope="module")
def small():
    return S.chances(paths=300)


def test_the_registered_numbers():
    assert S.PATHS == 40_000 and S.YEARS == (1, 3, 5, 10) and S.STRENGTHS == (0.0, 0.15, 0.25, 0.37, 0.5, 1.0)
    assert S.OWNERS == {"EA": (0.40, (0.10, 0.13)), "暗号資産": (0.20, (0.07, 0.10, 0.15, 0.20))}
    assert S.FALL_STRENGTHS == (0.0, 0.25, 0.5, 1.0) and S.PAIR == (0.0, 0.5) and S.AMOUNTS == (1.0, 0.5, 0.25)
    assert (S.LOOK, S.FEW, S.TIMES, S.CARRY, S.SPREAD) == (3, 0.10, 3.0, 0.98, 0.4)


def test_chances_have_every_cell_of_the_rules(small):
    assert small["rows"] == [["EA", 0.40, 0.10], ["EA", 0.40, 0.13], *[["暗号資産", 0.20, v] for v in (0.07, 0.10, 0.15, 0.20)]]
    assert small["reach"].shape == (6, 6, 4)                                                    # 線とふれ × 強さ × 年数
    assert small["jumps"].shape == small["storms"].shape == (6, 2) and small["deep"].shape == small["long"].shape == (4, 4, 3)
    assert small["again"].shape == (4, 2, 3)                                                    # 暗号資産のふれ × 強さ 2 つ × 量 3 つ
    assert (np.diff(small["reach"], axis=2) >= 0).all() and (np.diff(small["reach"], axis=1) <= 0).all()     # 長いほど届き、強いほど届かない（同じくじなので、必ず）


def test_the_three_year_column_is_what_the_other_tables_use(small):
    three = small["reach"][:, [0, 4], 1]                                                        # 強さ 0 と 0.5、3 年
    assert small["after"] == [S.belief(*x)[0] for x in three] and small["quiet"] == [S.belief(*x)[1] for x in three]
    assert small["again"][:, :, 0].tolist() == three[2:].tolist()                               # 元の量で再開 ＝ 表 1 と同じ
    assert small["again"][3, :, 1].tolist() == three[3].tolist()                                # ふれ 20% の半分 ＝ ふれ 10%
    assert small["again"][3, :, 2].tolist() == S.touch([(0.20, 0.05, 0.0), (0.20, 0.05, 0.5)], years=(3,), paths=300)[:, 0].tolist()


def test_the_depth_in_percent_is_counted_by_multiplying_not_by_scaling_the_table(small):
    """表 3 は足し算の世界の倍率。% に直すときは、掛け算の世界で数え直す（ふれ 20% なら、倍率 × 20% より、ずっと浅い）。"""
    low = S.lowest([(v, 0.5) for v in (0.10, 0.20)], years=(3,), paths=300)[:, 0]
    assert small["drop"] == pytest.approx([1 - np.quantile(x, 0.1) for x in low])
    times = small["deep"][2, 1, 1]                                                              # 強さ 0.5・3 年・10 回に 1 回
    assert small["drop"][0] < times * 0.10 and small["drop"][1] < times * 0.20 - 0.05
    text = "\n".join(S.chance_lines(small))
    assert f"ふれ 10% なら、高値から {100 * small['drop'][0]:.0f}% ほど、ふれ 20% なら {100 * small['drop'][1]:.0f}% ほど" in text and "この表だけ、足し算で数えた" in text


def test_the_depth_table_holds_the_middle_the_tenth_and_the_twentieth(small):
    deep, long = S.falls([0.5], years=(3,), paths=300)
    assert small["deep"][2, 1] == pytest.approx(np.sort(deep[0, 0])[[149, 269, 284]], abs=0.05)     # 300 本の、小さいほうから 150・270・285 番め
    assert small["long"][2, 1] == pytest.approx(np.sort(long[0, 0])[[149, 269, 284]], abs=0.05)


# --------------------------------------------------------------------------- 賭ける割合（AX-12）
def test_the_largest_swing_by_hand():
    # 2 × 0.25 ÷ (1 ＋ ln 0.05 ÷ ln 0.6) ＝ 0.5 ÷ (1 ＋ 5.8645) ＝ 0.07284
    assert S.largest(0.25, keep=0.6, chance=0.05) == pytest.approx(0.07284, abs=0.00001)
    # a ＝ 0.5・b ＝ 0.25 なら ln b ÷ ln a ＝ 2 → 強さの 3 分の 2
    assert S.largest(0.6, keep=0.5, chance=0.25) == pytest.approx(0.4)
    assert S.needed(0.4, keep=0.5, chance=0.25) == pytest.approx(0.6)                            # 逆向き


def test_below_without_growth_is_twice_the_chance_of_ending_there():
    """伸びが、ちょうど 0（強さ ＝ ふれの半分）なら、鏡に映す式: 着く確率 ＝ 終わりに、そこより下にいる確率の 2 倍。"""
    assert S.below(0.6, swing=0.2, strength=0.1, years=3) == pytest.approx(2 * PHI(log(0.6) / (0.2 * sqrt(3))))


def test_below_grows_to_the_promise_when_the_wait_is_long():
    for keep, chance in S.PROMISES:
        for strength in (0.15, 1.0):
            v = S.largest(strength, keep, chance)
            now, later, end = (S.below(keep, v, strength, y) for y in (3, 10, 100_000))
            assert now < later < end == pytest.approx(chance, abs=1e-6)                         # いつまでも待つと、約束の確率ちょうど


@pytest.mark.parametrize("swing, strength", [(0.20, 0.25), (0.15, 0.0), (0.13, 0.5)])
def test_below_matches_a_walk_with_fine_steps(swing, strength):
    rng, years, per_year, paths = np.random.default_rng(7), 3, 1_000, 4_000
    x, low = np.zeros(paths), np.zeros(paths)
    for _ in range(years * per_year):
        x += (strength * swing - swing**2 / 2) / per_year + swing / sqrt(per_year) * rng.standard_normal(paths)
        np.minimum(low, x, out=low)
    line = log(0.7) + 0.5826 * swing / sqrt(per_year)                                           # とびとびに見る分、線は少し遠くなる
    assert S.below(0.7, swing, strength, years) == pytest.approx((low <= line).mean(), abs=0.015)


def test_the_chance_of_ever_falling_below_by_hand():
    # 0.6 の（2 × 0.25 ÷ 0.10 − 1）乗 ＝ 0.6 の 4 乗 ＝ 0.1296
    assert S.ever(0.6, swing=0.10, strength=0.25) == pytest.approx(0.1296)
    assert S.ever(0.6, S.largest(0.25, 0.6, 0.05), 0.25) == pytest.approx(0.05)                  # 上限の量なら、約束の確率ちょうど
    assert S.ever(0.6, swing=0.20, strength=0.10) == S.ever(0.6, swing=0.20, strength=0.05) == 1.0      # 増えていかないなら、いつかは必ず


def test_sizes_hold_the_tables_of_the_rules():
    got = S.sizes()
    assert S.PROMISES == ((0.6, 0.05), (0.7, 0.10), (0.5, 0.05)) and S.PROMISE_STRENGTHS == (0.15, 0.25, 0.37, 0.5, 1.0)
    assert got["largest"].shape == (3, 5) and got["largest"][0, 2] == pytest.approx(2 * 0.37 / (1 + log(0.05) / log(0.6)))
    assert [r[:2] for r in got["rows"]] == [["EA", 0.10], ["EA", 0.13], *[["暗号資産", v] for v in (0.07, 0.10, 0.15, 0.20)]]
    who, v, need, low3, low10, high3, high10 = got["rows"][1]                                    # 13%: 要る強さ・強さ 0.25 の 3 年と 10 年・強さ 0.5 の 3 年と 10 年
    assert need == pytest.approx(0.13 * (1 + log(0.05) / log(0.6)) / 2)
    assert [low3, low10, high3, high10] == [S.below(0.6, 0.13, s, y) for s in (0.25, 0.5) for y in (3, 10)]


def test_the_swing_worked_back_from_growth_and_strength_by_hand():
    # ふれ 0.2・強さ 0.5 の口座: 平均の儲け 0.1、掛け算の伸び（対数）は 0.1 − 0.2² ÷ 2 ＝ 0.08
    assert S.implied_swing(exp(0.08) - 1, 0.5) == pytest.approx(0.2)


def test_the_habit_of_counting_thursday_and_friday_as_one_day_is_the_size_we_correct_for():
    """Yahoo の日足（足の終わりが米国の 18 時）で動く口座の強さを、今までの部品で出すと、HABIT 倍に大きく出る。"""
    import pandas as pd

    from cfdbot.events import ET
    from cfdbot.metrics import compute_metrics

    days = pd.bdate_range("2001-01-01", "2021-05-31")
    ends = (days + pd.Timedelta(hours=18)).tz_localize(ET).tz_convert("UTC")
    ratio = []
    for seed in range(12):
        r = np.random.default_rng(seed).normal(0.0006, 0.006, len(days))
        written = compute_metrics(pd.Series(1e6 * np.cumprod(1 + r), index=ends), pd.DataFrame(), 1e6)["sharpe"]
        ratio.append(written / (r.mean() / r.std() * sqrt(252)))
    assert np.mean(ratio) == pytest.approx(S.HABIT, abs=0.01)


def test_the_ea_swing_in_the_table_is_corrected_in_the_reference_line():
    text = words(S.size_lines(S.sizes()))
    # 強さ 0.52 ÷ √1.25 ＝ 0.4651、伸びの対数 ln 1.048 ＝ 0.04688 → ふれ ＝ 0.4651 − √(0.2163 − 0.09377) ＝ 0.115、要る強さ ＝ 0.115 × 3.4323 ＝ 0.39
    assert "参考（決まりの外。2026-12-23 に足した）" in text
    assert "直すと、ふれは 11.5% ほどで、要る強さは 0.39" in text and "範囲の上の端（0.37）を超える" in text


# --------------------------------------------------------------------------- 報告の行
def made(small, none, works, other=None) -> dict:
    """3 年の列（強さ 0 と 0.5）だけを、決めた数字に差し替える。other は、くじの形を替えたときの数字（無ければ同じ）。"""
    got = copy.deepcopy(small) | {"paths": S.PATHS}                                            # 少ない道で作った土台に、本番の本数だと思わせる
    got["reach"][:, 0, 1], got["reach"][:, 4, 1] = none, works
    got["jumps"] = got["storms"] = np.column_stack(other or (none, works)).astype(float)
    got["after"], got["quiet"] = zip(*(S.belief(*x) for x in zip(none, works)))
    return got


def words(lines) -> str:
    return "\n".join(lines)


def test_a_line_that_is_rarely_reached_without_any_edge_does_not_tell_us_it_stopped_working(small):
    got = made(small, [0.01, 0.0999, 0.10, 0.40, 0.75, 0.93], [0.001, 0.01, 0.02, 0.16, 0.51, 0.79])
    text = words(S.chance_lines(got))
    assert "**EA の 40% の線（ふれ 10%・13%）は、「もう効いていないこと」を教えてくれる線ではない**" in text        # 9.99% は、10% より小さい
    assert "暗号資産の 20% の線は、ふれ 7%・10%・15%・20% では、効き目が無ければ 10 回に 1 回以上は届く" in text      # ちょうど 10% は、小さくない
    assert "**暗号資産の" not in text


def test_reaching_the_line_is_a_sign_only_when_it_is_three_times_as_common_without_an_edge(small):
    got = made(small, [0.03, 0.05, 0.30, 0.299, 0.75, 0.93], [0.001, 0.01, 0.10, 0.10, 0.51, 0.79])
    rows = [r for r in S.chance_lines(got) if r.startswith("| ") and ("おかしい" in r or "弱い" in r)]
    assert [("おかしいの印になる" in r) for r in rows] == [True, True, True, False, False, False]       # ちょうど 3 倍は「なる」、2.99 倍は「弱い」
    assert rows[2].startswith("| 暗号資産 20% | 7% | 3.0 倍 | 75% | 44% |")                              # 0.3 ÷ 0.4・0.7 ÷ 1.6
    assert "3 倍以上なら「届いたら、おかしいの印になる」、3 倍に届かなければ「印としては弱い」" in words(S.chance_lines(got))      # 線引きを、表の下に書く


def test_a_ratio_made_from_a_handful_of_paths_is_not_shown_to_a_decimal(small):
    """4 万本のうち 25 本しか届かなければ、倍率は 2 割くらい、くじでふれる。"""
    got = made(small, [0.007, 0.05, 0.13, 0.40, 0.75, 0.93], [25 / 40_000, 0.01, 0.03, 0.16, 0.51, 0.79])
    row = next(r for r in S.chance_lines(got) if r.startswith("| EA 40% | 10% |") and "おかしい" in r)
    assert row.startswith("| EA 40% | 10% | およそ 11 倍（強さ 0.5 で届いたのは 25 本だけ。粗い数字） |")
    assert "| EA 40% | 13% | 5.0 倍 |" in words(S.chance_lines(got))


def test_a_line_nobody_reached_is_not_called_a_sign(small):
    got = made(small, [0.0, 0.05, 0.13, 0.40, 0.75, 0.93], [0.0, 0.01, 0.03, 0.16, 0.51, 0.79])
    row = next(r for r in S.chance_lines(got) if r.startswith("| EA 40% | 10% |") and "弱い" in r)
    assert row == "| EA 40% | 10% | くらべられない | – | 50% | 印としては弱い（1 本も届かない） |"
    assert any("1 本も無かった" in r for r in S.chance_lines(got))


def test_the_report_says_when_another_shape_of_luck_changes_the_reading(small):
    none, works = [0.01, 0.05, 0.13, 0.40, 0.75, 0.93], [0.001, 0.01, 0.03, 0.16, 0.51, 0.79]
    assert "くじの形を替えても、①・② の読みは、どれも同じ" in words(S.chance_lines(made(small, none, works)))
    more = ([0.01, 0.11, 0.13, 0.40, 0.75, 0.93], [0.001, 0.01, 0.05, 0.16, 0.51, 0.79])                  # EA 13% は ①、暗号資産 7% は ② が変わる
    text = words(S.chance_lines(made(small, none, works, more)))
    assert "①・② の読みが変わるもの: EA のふれ 13%・暗号資産のふれ 7%" in text and "どれも同じ" not in text


def test_a_sign_that_is_barely_a_sign_under_another_shape_is_told(small):
    none, works = [0.01, 0.05, 0.13, 0.40, 0.75, 0.93], [0.001, 0.01, 0.03, 0.16, 0.51, 0.79]
    near = ([0.01, 0.05, 0.13, 0.40, 0.75, 0.93], [0.001, 0.01, 0.042, 0.16, 0.51, 0.79])                # 暗号資産 7% が 3.1 倍
    assert "暗号資産のふれ 7% は、くじの形によっては 3.1 倍で、境目の 3 倍すれすれ" in words(S.chance_lines(made(small, none, works, near)))
    assert "すれすれ" not in words(S.chance_lines(made(small, none, works)))


def test_the_bet_size_report_names_only_the_sizes_that_need_more_than_the_likely_strength():
    text = words(S.size_lines(S.sizes()))
    # 要る強さ: 10% → 0.34・13% → 0.45・7% → 0.24・15% → 0.51・20% → 0.69。範囲は 0.15〜0.37
    assert "| EA | 10% | 0.34 | 範囲の中 |" in text and "| EA | 13% | 0.45 | **守れない見込みのほうが高い** |" in text
    assert "守れない見込みのほうが高いのは、EA のふれ 13%・暗号資産のふれ 15%・20%" in text
    assert "| 6 割を下回る確率を 5% 以下 | 4.4% | 7.3% | 10.8% | 14.6% | 29.1% |" in text                 # 0.29136 × 強さ
    assert "「範囲の中」は、「約束を守れる」という意味ではない" in text and "強さが 0.25 のとき、いつか 6 割を下回る確率は 13%" in text


def test_the_likely_strength_is_not_taken_for_the_robots_own_and_both_swings_come_from_one_formula():
    text = words(S.size_lines(S.sizes()))
    assert "ほかの 17 の方法（株・為替や原油のキャリーなど）の成績を、偶然の分だけ割り引いた強さ" in text and "EA や暗号資産そのものを、割り引いた数字ではない" in text
    # フィリップの 5 年分（年 10.5%・強さ 0.80。docs/leverage.md）: ふれ ＝ 0.8 − √(0.64 − 2 × ln 1.105) ＝ 13.6%、要る強さ ＝ 13.6% × 3.432 ＝ 0.47
    assert "13% は、フィリップの 5 年分の、年率 ÷ 強さの、ただの割り算" in text and "13.6% ほどで、要る強さは 0.47" in text


def test_the_bet_size_report_says_the_stop_lines_are_left_out_and_would_come_first():
    """止める線を入れずに数えた確率を、「そうなる見込み」と読み違えないように書いてあるか。"""
    text = words(S.size_lines(S.sizes()))
    assert S.OWNERS["EA"][0] == 0.40 and S.OWNERS["暗号資産"][0] == 0.20
    assert "止める線（いちばん多かった時から、EA は 40%・暗号資産は 20%）は、入れずに数えた" in text
    assert "始めの 6 割より下に減る前に、その線で一度止まる" in text and "量が大きすぎないかを見る目安" in text
    # いちばん多かった時の額は、始めの額より少なくならない。だから、始めの 6 割より下に減るまでに、どちらの線にも必ず届く
    assert all(1 - line >= S.PROMISES[0][0] for line, _ in S.OWNERS.values())


def test_the_stop_line_report_does_not_say_more_than_its_own_tables(small):
    text = words(S.chance_lines(small))
    assert "「1 年のふれ」は、1 年の成績が、平均から上下にどれくらい散らばるか" in text
    assert "「効いている」の印ではない" in text and "どの量で再開するかを勧める表ではない" in text          # 表 5
    assert "この表で計算したものではない" in text                                                  # 深く・長くなりやすい、の根拠は論文


@pytest.mark.parametrize("make", [lambda small: S.chance_lines(small), lambda small: S.size_lines(S.sizes())])
def test_the_report_is_plain_japanese_without_advice(small, make):
    text = words(make(small))
    assert set(re.findall(r"[A-Za-z]+", text)) <= {"EA", "docs", "arxiv", "methods", "md", "AX", "leverage", "universe"}
    for word in ("買い", "売り", "シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "おすすめ", "nan", "None"):
        assert word not in text
    assert text.count("**表 ") == (6 if "表 5" in text else 2)


def test_the_parts_plug_into_the_study():
    assert [(p.number, p.title, p.item) for p in S.PARTS] == [("1", "止める線に、運だけで届く確率", "AX-11"), ("2", "大きく減らない条件をつけた、賭ける割合", "AX-12")]
    assert S.PARTS[0].compute is S.chances and S.PARTS[1].compute is S.sizes
    assert S.PARTS[1].lines(S.PARTS[1].compute()) == S.size_lines(S.sizes())
