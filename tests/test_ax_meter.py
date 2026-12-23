"""証拠のメーターと、うその警報の数を約束する見張り（cfdbot/ax/meter.py）。docs/arxiv_calc.md 2.11・2.12。

期待する数字は、手の計算・別の式・1 つずつ足す素直なくり返しで出したもの。
"""

from math import erf, exp, pi, sqrt
from statistics import NormalDist, mean, stdev

import numpy as np
import pytest

from cfdbot.ax import meter as M

TAU = 2 / sqrt(52)                                               # 決まり（2.11）


def bell(x):
    return np.exp(-np.square(x) / 2) / sqrt(2 * pi)


# --------------------------------------------------------------------------- 2.11 メーター
def test_the_meter_starts_at_one():
    assert M.meter(0.0, 0) == pytest.approx(1.0)


def test_the_meter_can_be_computed_by_hand():
    """1 週目の値が 2 なら: 週の数 ＋ 1/τ² ＝ 14、u ＝ 2 ÷ √14。"""
    u = 2 / sqrt(14)
    by_hand = 2 * (0.5 + erf(u / sqrt(2)) / 2) * exp(u**2 / 2) / (2 / sqrt(52) * sqrt(14))
    assert M.meter(2.0, 1) == pytest.approx(by_hand)


@pytest.mark.parametrize("total, weeks", [(0.0, 52), (12.0, 52), (-8.0, 156), (90.0, 520)])
def test_the_meter_is_how_much_likelier_the_record_is_if_there_is_an_effect(total, weeks):
    """式を使わない確かめ: 1 週ごとの効き目 m を細かく刻み、「m が本当なら、何倍出やすい記録か」を、釣り鐘の右半分（幅 τ）の重みで平均する。"""
    step = 1e-5
    m = np.arange(step / 2, 3, step)
    direct = (2 * bell(m / TAU) / TAU * np.exp(m * total - weeks * m**2 / 2)).sum() * step
    assert M.meter(total, weeks) == pytest.approx(direct, rel=1e-6)


@pytest.mark.parametrize("total, weeks", [(0.0, 0), (5.0, 10), (-20.0, 155), (60.0, 519)])
def test_with_no_effect_the_meter_does_not_grow_on_average(total, weeks):
    """効き目 0 なら、次の週のメーターの平均は、今のメーターと同じ（だから、いつまでも平均 1）。週の数を 1 つまちがえると、合わなくなる。"""
    z = np.arange(-12, 12, 0.001)
    following = (M.meter(total + z, weeks + 1) * bell(z)).sum() * 0.001
    assert following == pytest.approx(M.meter(total, weeks), rel=1e-6)


def test_the_line_is_the_total_where_the_meter_reads_twenty():
    weeks = np.array([1, 26, 156, 520])
    assert M.meter(M.line(weeks), weeks) == pytest.approx(np.full(4, 20.0))


def test_the_running_t_value_is_the_ordinary_one():
    z = np.random.default_rng(1).normal(0.1, 1.3, (2, 40))
    got = M.running_t(z)
    for path in range(2):
        for weeks in (3, 17, 40):
            seen = z[path, :weeks].tolist()
            assert got[path, weeks - 1] == pytest.approx(mean(seen) / (stdev(seen) / sqrt(weeks)))


def one_path(*, high_until, weeks=520):
    """high_until 週までは t 値がとても大きく、その次の週の大負けの後は、ずっと下にいる道。"""
    z = np.tile([1.0, 1.2], weeks // 2)
    z[high_until] = -500.0
    return z[None, :]


def test_the_weekly_reader_waits_half_a_year():
    """始めて見るのは 26 週目の終わり。25 週目までしか良くなかった道は、合格にしない。"""
    assert not M.passes(one_path(high_until=25), (3,))["weekly"].any()
    assert M.passes(one_path(high_until=26), (3,))["weekly"].all()


def test_the_meter_counts_only_the_weeks_up_to_the_end_of_the_year():
    """0 が続き、1 週だけとても良い道: その週に 20 を超える。3 年 ＝ 156 週まで。"""
    z = np.zeros((2, 520))
    z[0, 155] = z[1, 156] = 60.0                                 # 156 週目・157 週目
    assert M.passes(z, (3, 5, 10))["meter"].tolist() == [[True, True, True], [False, True, True]]


def simple_t(seen):
    middle = sum(seen) / len(seen)
    return middle / sqrt(sum((x - middle) ** 2 for x in seen) / (len(seen) - 1) / len(seen))


def test_every_reader_agrees_with_a_simple_loop():
    z = np.random.default_rng(2).normal(0.12, 1.0, (30, 520))
    t = [[simple_t(p[:n]) if n >= 26 else -9.0 for n in range(1, 521)] for p in z.tolist()]
    got = M.passes(z, (3, 5, 10))
    for i, row in enumerate(t):
        assert got["weekly"][i].tolist() == [any(x >= 1.65 for x in row[25:52 * y]) for y in (3, 5, 10)]
        assert got["three"][i].tolist() == [any(row[52 * k - 1] >= 1.65 for k in (1, 2, 3))] * 3
        assert got["once"][i].tolist() == [row[52 * y - 1] >= 1.65 for y in (3, 5, 10)]
    assert 0 < got["three"].mean() < 1 and got["three"][:, 0].tolist() != got["once"][:, 0].tolist()


def crossing(strength, years, scatter=1.0):
    """くじを使わない確かめ: 合計の分布を 1 週ずつ進め、線を越えた分を取り除いて足していく。"""
    step, weeks = 0.05, 52 * years
    grid = np.arange(-120, 120 + step / 2, step)
    jump = bell((np.arange(-7, 7 + step / 2, step) - strength / sqrt(52)) / scatter) / scatter * step
    mass, out = np.zeros(len(grid)), 0.0
    mass[len(grid) // 2] = 1.0
    for n in range(1, weeks + 1):
        mass = np.convolve(mass, jump, mode="same")
        over = grid > M.line(np.array([n]))[0]
        out += mass[over].sum()
        mass[over] = 0.0
    return out


@pytest.fixture(scope="module")
def small():
    return M.compute(paths=8000)


@pytest.mark.parametrize("strength, years", [("0", 3), ("0", 10), ("0.5", 5), ("1", 3)])
def test_the_share_that_passes_twenty_matches_a_calculation_without_dice(small, strength, years):
    exact = crossing(float(strength), years)
    got = small["bell"][strength]["meter"][str(years)]
    assert got == pytest.approx(exact, abs=4 * sqrt(exact * (1 - exact) / 8000))
    if strength == "0":
        assert exact < 0.05                                      # 約束: いつまで見ても 5% 以下


def test_the_promise_breaks_when_the_scatter_was_set_too_small(small):
    """先に決めたふれより、本当のふれが 1.2 倍大きい世界。"""
    exact = crossing(0.0, 10, scatter=1.2)
    assert small["wider"]["1.2"] == pytest.approx(exact, abs=4 * sqrt(exact * (1 - exact) / 8000))
    assert 0.05 < exact and small["wider"]["1.2"] < small["wider"]["1.5"]


def test_a_scatter_set_too_large_keeps_the_promise_but_hides_the_real_thing(small):
    """先に決めたふれが、本当の 1.2 倍だったとき: 見える値は、ふれが 1 ÷ 1.2、強さも 1 ÷ 1.2 になる。"""
    for years in (3, 10):
        exact = crossing(1.0 / 1.2, years, scatter=1 / 1.2)
        assert small["larger"]["1.2"][str(years)] == pytest.approx(exact, abs=4 * sqrt(exact * (1 - exact) / 8000))
    assert crossing(0.0, 10, scatter=1 / 1.2) < 0.03 and small["larger"]["1.2"]["10"] < small["bell"]["1"]["meter"]["10"]


def test_weeks_that_resemble_the_week_before_have_the_same_scatter():
    z = M.resembling(np.random.default_rng(9).standard_normal((400, 1000)), 0.2)
    assert z.std() == pytest.approx(1, abs=0.01) and z[:, 0].std() == pytest.approx(1, abs=0.1)
    assert np.mean(z[:, 1:] * z[:, :-1]) == pytest.approx(0.2, abs=0.01) and np.mean(z[:, 2:] * z[:, :-2]) == pytest.approx(0.04, abs=0.01)
    by_hand = M.resembling(np.array([[1.0, 2.0, -1.0]]), 0.6)
    assert by_hand[0] == pytest.approx([1.0, 0.6 + 0.8 * 2, 0.6 * 2.2 - 0.8])


def test_the_promise_breaks_when_weeks_resemble_each_other(small):
    assert small["bell"]["0"]["meter"]["10"] < small["alike"]["0.1"] < small["alike"]["0.2"] and small["alike"]["0.2"] > 0.05


@pytest.mark.parametrize("strength", ["0", "0.5", "1"])
def test_one_look_matches_the_closed_formula(small, strength):
    """決めた日に 1 回だけ見るなら、合格の割合 ＝ Φ(強さ × √年数 − 1.65)。"""
    for years in (3, 5, 10):
        assert small["bell"][strength]["once"][str(years)] == pytest.approx(NormalDist().cdf(float(strength) * sqrt(years) - 1.65), abs=0.022)


def test_three_looks_match_a_calculation_without_dice(small):
    """1・2・3 年目の終わりの合計は、1 年ごとに同じ大きさのくじを足したもの。どれも線より下の割合を、細かい足し算で出す。"""
    step = 0.01
    x = np.arange(-900, 901) * step                              # まん中が、ちょうど 0
    under = bell(x) * (x < 1.65)
    for years in (2, 3):
        under = np.convolve(under, bell(x), mode="same") * step * (x < 1.65 * sqrt(years))
    assert small["bell"]["0"]["three"]["3"] == pytest.approx(1 - under.sum() * step, abs=0.012)


def test_wild_draws_have_the_same_yearly_scatter_as_the_bell():
    """自由度 4 の t 分布は、ばらつきが 2（4 ÷ 2）なので √2 で割る。端から 2.5% の所は、表の 2.776 ÷ √2 ＝ 1.963。"""
    z = M.draws(np.random.default_rng(3), "jumpy", (400, 1000))
    assert np.quantile(z, [0.025, 0.975]) == pytest.approx([-1.963, 1.963], abs=0.025)
    assert np.mean(np.abs(z) > 5) > 100 * np.mean(np.abs(M.draws(np.random.default_rng(3), "bell", (400, 1000))) > 5)


def shares(meter0, meter3, once3):
    """報告の行を試すための、作った数字。"""
    def reader(x):
        return {"3": x, "5": x, "10": x}
    row = {s: {"meter": reader(m), "weekly": reader(0.2), "three": reader(0.1), "once": reader(o)} for s, m, o in (("0", meter0, 0.05), ("0.5", 0.1, 0.2), ("1", meter3, once3))}
    return {"paths": 100, "bell": row, "jumpy": row, "wider": {"1.2": 0.09, "1.5": 0.22}, "larger": {"1.2": {"3": 0.11, "10": 0.5}}, "alike": {"0.1": 0.054, "0.2": 0.096}}


def test_the_reading_was_decided_before_the_numbers():
    kept, broken = "\n".join(M.lines(shares(0.03, 0.27, 0.53))), "\n".join(M.lines(shares(0.06, 0.27, 0.53)))
    assert "約束どおり。" in kept and "約束どおりではない" not in kept
    assert "約束どおりではない" in broken
    assert "動いている記録には足さない" in kept and "動いている記録には足さない" in broken
    assert "27%" in kept and "53%" in kept
    assert "1.2 倍なら 9%、1.5 倍なら 22%" in kept and "0.1 なら 5%、0.2 なら 10%" in kept
    assert "お金を入れてよいという意味ではない" in kept and "本物の相場の数字ではない" in kept                  # はじめに、何の表かを言う
    assert "強さ 1.0 の本物が、10 年のうちに 20 を超えるのは、27% から 50% に下がる" in kept and "大きめに決めておく" not in kept


# --------------------------------------------------------------------------- 2.12 見張り
BETS = (0.03, 0.06, 0.12, 0.2)                                   # 決まり（2.12）


class Fixed:
    """決まった並びを、くじの代わりに 1 つずつ出す（道 1 本ずつ試すため）。"""

    def __init__(self, values):
        self.values = iter(values)

    def standard_normal(self, size):
        assert size == 1
        return np.array([next(self.values)])


def by_loop(values, line, start=(0.0, 0.0, 0.0, 0.0), restart=False):
    """1 つずつ足す素直な形。鳴った回（1 から数える）の一覧と、最後の D を返す。"""
    d, rings = list(start), []
    for n, v in enumerate(values, 1):
        v = max(-4.5, min(4.5, v))
        d = [(x + 1) * (1 + b * v) for x, b in zip(d, BETS)]
        if sum(d) / 4 > line:
            rings.append(n)
            if not restart:
                break
            d = [0.0] * 4
    return rings, d


def test_the_watcher_can_be_followed_by_hand():
    d = M.advance(np.zeros((1, 4)), np.array([1.0]))
    assert d[0] == pytest.approx([1.03, 1.06, 1.12, 1.2])
    d = M.advance(d, np.array([-9.0]))                           # −4.5 で切る
    assert d[0] == pytest.approx([2.03 * 0.865, 2.06 * 0.73, 2.12 * 0.46, 2.2 * 0.1])
    d = M.advance(np.zeros((1, 4)), np.array([30.0]))            # ＋4.5 で切る
    assert d[0] == pytest.approx([1.135, 1.27, 1.54, 1.9])


@pytest.mark.parametrize("shift, line", [(0.0, 40), (0.5, 40), (1.0, 500), (2.0, 100)])
def test_the_alarm_rings_on_the_same_record_as_a_simple_loop(shift, line):
    rng = np.random.default_rng(4)
    for _ in range(12):
        values = rng.standard_normal(6000).tolist()
        want = by_loop([v + shift for v in values], line)[0][0]
        assert M.until_alarm(Fixed(values), np.zeros((1, 4)), shift, line).tolist() == [want]


def test_each_path_keeps_its_own_count():
    start = np.array([[0.0] * 4, [1e6] * 4, [0.0] * 4])
    n = M.until_alarm(np.random.default_rng(5), start, 1.0, 40)
    assert n[1] == 1 and n[0] > 1 and n[2] > 1
    assert start[1, 0] == 1e6                                    # 渡したものは書きかえない


def test_a_false_alarm_in_the_quiet_year_starts_the_count_again():
    rng, rang = np.random.default_rng(6), 0
    for _ in range(40):
        values = rng.standard_normal(100).tolist()
        rings, want = by_loop(values, 20, restart=True)
        rang += len(rings)
        assert M.quiet(Fixed(values), 1, 100, 20)[0] == pytest.approx(want)
    assert rang > 20                                             # 鳴った場合も、たしかに試している


def test_false_alarms_come_less_often_than_promised():
    """ずれが無ければ、「鳴るまでの記録の数」の平均 ＝「鳴った時の値」の平均で、線（約束の数）より必ず大きい。線 40 は、1 年に 20 回・2 年ぶん。"""
    n = M.until_alarm(np.random.default_rng(7), np.zeros((20_000, 4)), 0.0, 40)
    rings = by_loop(np.random.default_rng(8).standard_normal(200_000).tolist(), 40, restart=True)[0]
    gaps = np.diff([0, *rings])                                  # 鳴るたびに 0 から数え直す、1 本の長い記録
    assert n.mean() == pytest.approx(gaps.mean(), rel=0.05)
    assert 40 < n.mean() < 60


def test_months_come_from_the_number_of_records_in_a_year():
    """1 年に 20 回なら、記録 1 回が 0.6 か月。ずれが 4.5 倍より大きければ、切った後の値はいつも 4.5。"""
    big = by_loop([4.5] * 100, 40)[0][0]
    got = M.compute_watch(paths=50, rates=(20,), shifts=(50.0,))["20"]
    assert got["first"]["50"] == pytest.approx(big * 0.6)
    assert got["later"]["50"] <= got["first"]["50"]              # 静かな 1 年の分だけ、もう温まっている
    assert got["gap"] > 2.0                                      # うその警報の間隔（年）
    assert 0.5 < got["in_three_years"] <= 1.0                    # 平均が 2 年あまりなら、3 年のうちに鳴るほうが多い


def test_the_alarm_rings_too_often_when_the_usual_average_was_set_too_low():
    """ふだんの平均を 0.1 倍ぶん低く決めていると、いつも +0.1 ずれて見える。"""
    got = M.compute_watch(paths=4000, rates=(250,), shifts=(1.0,))["250"]
    rings = by_loop((np.random.default_rng(10).standard_normal(120_000) + 0.1).tolist(), 500, restart=True)[0]
    assert got["low"] == pytest.approx(np.diff([0, *rings]).mean() / 250, rel=0.12) and got["low"] < 1.2 < 2 < got["gap"]


def watch(gap, other=None):
    row = {"gap": gap, "in_three_years": 0.8, "first": {"0.5": 6.0, "1": 3.0, "2": 1.8}, "later": {"0.5": 5.0, "1": 2.4, "2": 1.2}}
    return {"paths": 100, "250": {**row, "low": 0.9}, "50": {**row, "low": 1.5}, "20": {**row, "gap": other or gap, "low": 1.8}}


def test_the_watchers_reading_was_decided_before_the_numbers():
    kept, broken = "\n".join(M.lines_watch(watch(2.4))), "\n".join(M.lines_watch(watch(1.8)))
    assert "約束どおり。" in kept and "約束より多く" not in kept
    assert "約束より多く" in broken
    assert "M2 などの警報は変えない" in kept and "M2 などの警報は変えない" in broken
    assert "平均して 2.4 年に 1 回" in kept and "平均して 2.1〜2.4 年に 1 回" in "\n".join(M.lines_watch(watch(2.4, other=2.1)))
    assert "下へのずれでは鳴らない" in kept and "本物の記録の数字ではない" in kept and "docs/all_means.md の SM-9" in kept
    assert "0.1 倍だけ低く決めていると" in kept and "0.9 年に 1 回（1 年に 250 回の記録）・1.5 年に 1 回（50 回）・1.8 年に 1 回（20 回）" in kept


def test_the_parts_have_their_numbers():
    assert [(p.number, p.item) for p in M.PARTS] == [("11", "AX-15"), ("12", "AX-21")]
