"""買う線と売る線を離す（cfdbot/ax/band.py。AX-1）。docs/arxiv_calc.md 2.5。期待する数字は、手の計算・式・別に書いた素直な数え方から。"""

from statistics import NormalDist

import numpy as np
import pytest

from cfdbot import ax as A
from cfdbot.ax import band as B

N = NormalDist()
TOP = N.pdf(N.inv_cdf(0.9)) / 0.1                                  # 釣り鐘の、上位 1 割の平均（1.755）


def both_top(like: float) -> float:
    """関係の強さが like の 2 つの点数が、両方とも上位 1 割に入る確率（細かい足し算で）。"""
    z, u = N.inv_cdf(0.9), np.linspace(N.inv_cdf(0.9), 9.0, 20_001)
    f = np.array([N.pdf(x) * N.cdf((like * x - z) / np.sqrt(1 - like ** 2)) for x in u])
    return float((f[1:] + f[:-1]).sum() / 2 * (u[1] - u[0]))


# --------------------------------------------------------------------------- 決めた数字と、作った世界
def test_the_registered_numbers():
    assert (B.NAMES, B.SLOTS, B.YEARS, B.YEAR, B.CARRY, B.LAYERS) == (490, 49, 16, 245, 0.87, 5)
    assert B.LINES == (10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80)
    assert B.POWERS == (0.037, 0.074, 0.148) and B.COSTS == (0.0005, 0.0010, 0.0020) and B.NEAR == 0.003


def test_scores_carry_087_of_the_day_before_and_are_level_every_day():
    s = B.scores(3000, 490, np.random.default_rng(1))
    assert s.shape == (3000, 490) and np.allclose(s.mean(axis=1), 0) and np.allclose(s.std(axis=1), 1)
    assert (s[1:] * s[:-1]).mean() == pytest.approx(0.87, abs=0.005)
    assert (s[5:] * s[:-5]).mean() == pytest.approx(0.87 ** 5, abs=0.01)


def test_the_first_day_is_already_an_ordinary_day():
    first = np.array([B.scores(2, 490, np.random.default_rng(i)) for i in range(300)])
    assert (first[:, 0] * first[:, 1]).mean() == pytest.approx(0.87, abs=0.01)


# --------------------------------------------------------------------------- 2 つの持ち方（手の計算）
#            A  B  C  D  E  F
DAYS = [[6, 5, 4, 3, 2, 1],                                        # A B C D E F の順
        [5, 3, 6, 4, 2, 1],                                        # C A D B E F
        [3, 2, 6, 5, 4, 1],                                        # C D E A B F
        [1, 2, 3, 4, 5, 6]]                                        # F E D C B A


def test_names_stay_until_they_fall_below_the_sell_line_by_hand():
    """2 銘柄だけ持つ。売る線が 2 番: AB → AC → CD → FE。売る線が 4 番: AB → AB（B は 4 番なので残る）→ AC（B は 5 番）→ CF（C は 4 番で残る）。"""
    gain, replaced = B.apart(np.array(DAYS, float), 2, [2, 4])
    assert gain.tolist() == [[5.5, 5.5], [5.5, 4.0], [5.5, 4.5], [5.5, 4.5]]                  # その日の点数の平均。前の日・次の日の点数ではない
    assert replaced[1:].tolist() == [[0.5, 0.0], [0.5, 0.5], [1.0, 0.5]]


def test_the_present_form_holds_each_pick_for_its_days_by_hand():
    """1 銘柄を 2 日ずつ: A → AB → AC では無く BC …。日ごとの 1 番は A・C・C・F なので、重みは A½ → A½C½ → C1 → C½F½。"""
    gain, replaced = B.present(np.array(DAYS, float), 1, layers=2)
    assert gain.tolist() == [3.0, 5.5, 6.0, 4.5]                                               # 6/2、(5+6)/2、6、(3+6)/2
    assert replaced[1:].tolist() == [0.25, 0.5, 0.5]                                           # 1 日めは、空きに入れただけ（売りが無いので半分）


def slow(s, slots, keep):
    """集合だけで書いた、別の数え方。"""
    held, out = set(), []
    for row in s:
        order = [int(i) for i in np.argsort(-row)]
        stay = [i for i in order[:keep] if i in held]
        now = set(stay) | set([i for i in order if i not in stay][:slots - len(stay)])
        out.append((np.mean([row[i] for i in now]), len(now ^ held) / 2 / slots, len(now)))    # 入れ替えは、出た分と入った分の合計の半分
        held = now
    return np.array(out)


def test_the_fast_way_agrees_with_plain_sets():
    s = B.scores(120, 60, np.random.default_rng(3))
    keep = [6, 9, 24, 48]
    gain, replaced = B.apart(s, 6, keep)
    for j, k in enumerate(keep):
        want = slow(s, 6, k)
        assert (want[:, 2] == 6).all()                                                         # いつも同じ数を持つ
        assert np.allclose(gain[:, j], want[:, 0]) and np.allclose(replaced[1:, j], want[1:, 1])


def test_the_other_two_ways_to_buy_by_hand():
    """2 銘柄・売る線 4 番。全部買う形は、2 番までに入った株を全部買う: AB → ABC（3 銘柄。C は 1 番で入る）→ ACD（B は 5 番で落ち、D が 2 番で入る）→ CDEF（A は 6 番で落ち、F・E が入る）。"""
    gain, replaced, held = B.every(np.array(DAYS, float), 2, 4)
    assert held.tolist() == [2, 3, 3, 4]
    assert gain.tolist() == [5.5, pytest.approx(14 / 3), pytest.approx(14 / 3), 4.5]             # (5+3+6)/3、(3+6+5)/3、(3+4+5+6)/4
    assert replaced[1:].tolist() == [pytest.approx(1 / 3), pytest.approx(1 / 3), pytest.approx(0.5)]  # 重みの変化の、合計の半分


def test_filling_at_random_uses_only_the_names_inside_the_buy_line():
    s = B.scores(400, 60, np.random.default_rng(4))
    gain, replaced = B.drawn(s, 6, 24, np.random.default_rng(1))
    best, quick = (x[:, 0] for x in B.apart(s, 6, [24]))
    assert gain[50:].mean() < best[50:].mean() - 0.03 and replaced[50:].mean() > quick[50:].mean()     # 上から入れるより、点数が低く、早く落ちる
    same, turned = B.drawn(s, 6, 6, np.random.default_rng(1))                                      # 売る線も 6 番なら、空きの数と、入れてよい株の数が同じ: くじの出番が無い
    want = [x[:, 0] for x in B.apart(s, 6, [6])]
    assert np.allclose(same, want[0]) and np.allclose(turned[1:], want[1][1:])


# --------------------------------------------------------------------------- 式とくらべる
@pytest.fixture(scope="module")
def world():
    s = B.scores(3000, 490, np.random.default_rng(5))
    return s, [x[245:] for x in B.present(s, 49)], [x[245:] for x in B.apart(s, 49, [49, 196, 490])]


def test_five_layers_earn_and_replace_what_the_formulas_say(world):
    gain, replaced = world[1]
    assert gain.mean() == pytest.approx(TOP * sum(0.87 ** d for d in range(5)) / 5, abs=0.015)  # 今日〜4 日前の選択の平均。4 層や 6 層なら 0.05 以上ずれる
    assert replaced.mean() == pytest.approx((1 - both_top(0.87 ** 5) / 0.1) / 5, abs=0.001)     # 毎日 1/5 だけ、5 日前の選択から今日の選択へ
    assert replaced.mean() == pytest.approx(0.14, abs=0.005)                                    # 決まりの「1 日 14%」は丸めた数（0.87 倍なら 13.6%）


def test_a_sell_line_at_the_buy_line_is_a_new_list_every_day(world):
    gain, replaced = (x[:, 0] for x in world[2])
    assert gain.mean() == pytest.approx(TOP, abs=0.015)
    assert replaced.mean() == pytest.approx(1 - both_top(0.87) / 0.1, abs=0.004)


def test_a_line_nobody_can_cross_never_trades(world):
    gain, replaced = (x[:, 2] for x in world[2])
    assert (replaced == 0).all() and abs(gain.mean()) < 0.05                                    # 持ちっぱなし。始めの 49 銘柄の点数は、平均に戻る


def test_a_lower_line_trades_less_and_earns_less_before_cost(world):
    gain, replaced = (x.mean(axis=0) for x in world[2])
    assert gain[0] > gain[1] > gain[2] and replaced[0] > replaced[1] > replaced[2]


# --------------------------------------------------------------------------- 1 年の儲けと、いちばん良い線
def test_the_cost_of_a_year_is_replaced_times_round_trip_times_245():
    assert B.after(1.0, 0.14, power=0.074, cost=0.001) == pytest.approx(0.074 - 0.0343)         # 14% × 0.10% × 245 日 ＝ 3.43%
    assert B.after(1.2, 0.10, power=0.037, cost=0.002) == pytest.approx(0.0444 - 0.049)


def test_the_best_line_and_the_lines_that_are_almost_as_good_by_hand():
    """今の形を 1 とした儲けと、1 日の入れ替え。M2 くらいの力・往復 0.10% なら、コストの後は 10%: −0.25%・20%: 3.70%・30%: 3.95%・40%: 3.66%。"""
    got = B.cases(np.array([1.29, 1.10, 1.00, 0.90]), np.array([0.40, 0.18121, 0.14082, 0.12245]), 0.14, lines=(10, 20, 30, 40))
    mid = next(c for c in got if (c["power"], c["cost"]) == (0.074, 0.001))
    assert mid["line"] == 30 and mid["near"] == [20, 40] and mid["replaced"] == pytest.approx(0.14082)
    assert mid["now"] == pytest.approx(0.0397) and mid["better"] == pytest.approx(0.0395 - 0.0397, abs=1e-6)
    assert len(got) == 9 and [(c["power"], c["cost"]) for c in got][:4] == [(0.037, 0.0005), (0.037, 0.001), (0.037, 0.002), (0.074, 0.0005)]


def test_lines_exactly_03_points_behind_are_not_almost_as_good():
    got = B.cases(np.array([1.0, 1.0]), np.array([0.0, 0.02]), 0.14, lines=(10, 20), powers=(0.074,), costs=(0.000625, 0.0006))
    assert got[1]["near"] == [10, 20] and 0.02 * 0.000625 * 245 > 0.003 and got[0]["near"] == [10, 10]


def test_only_power_over_cost_decides_the_best_line():
    got = B.compute(years=3, warm=60)
    line = {(c["power"], c["cost"]): c["line"] for c in got["cases"]}
    assert line[0.037, 0.0005] == line[0.074, 0.0010] == line[0.148, 0.0020]                    # 力もコストも 2 倍なら、差し引きも 2 倍になるだけ
    assert line[0.037, 0.0010] == line[0.074, 0.0020] and line[0.074, 0.0005] == line[0.148, 0.0010]


def test_the_present_form_earns_exactly_what_was_registered_before_cost():
    got = B.compute(years=2, warm=30)
    for c in got["cases"]:
        assert c["now"] == pytest.approx(c["power"] - got["now_replaced"] * c["cost"] * 245)
    assert got["now_replaced"] == pytest.approx(0.14, abs=0.005) and got["lines"] == list(B.LINES)


def test_the_warm_up_is_not_counted_and_the_same_numbers_come_back():
    a, b = B.compute(names=60, slots=6, years=1, warm=20), B.compute(names=60, slots=6, years=1, warm=20)
    assert a == b
    s = B.scores(265, 60, A.rng("買う線と売る線を離す"))
    assert a["now_replaced"] == pytest.approx(B.present(s, 6)[1][20:].mean())
    assert a["replaced"] == pytest.approx(B.apart(s, 6, [6 * x // 10 for x in B.LINES])[1][20:].mean(axis=0).tolist())


def test_a_share_of_the_names_is_cut_down_to_whole_names():
    assert B.keep_counts(490, (10, 15, 25, 80)) == [49, 73, 122, 392]                            # 73.5・122.5 番は無い: 線の中にいるのは 73 番・122 番まで


# --------------------------------------------------------------------------- 報告
def case(power, cost, line, near, replaced=0.10, now=0.0397, better=0.012):
    return {"power": power, "cost": cost, "line": line, "near": near, "replaced": replaced, "now": now, "better": better}


def got(**change):
    lines = {(0.037, 0.0005): 40, (0.037, 0.001): 60, (0.037, 0.002): 80, (0.074, 0.0005): 25, (0.074, 0.001): 40, (0.074, 0.002): 60,
             (0.148, 0.0005): 20, (0.148, 0.001): 25, (0.148, 0.002): 40}
    lines.update(change.get("lines", {}))
    return {"lines": list(B.LINES), "now_replaced": 0.1401, "names": 490, "slots": 49, "years": 16,
            "other": {"line": 40, "drawn": 0.008, "every": 0.0007, "held": 96.2},
            "cases": [case(p, c, x, [max(x - 10, 10), min(x + 10, 80)]) for (p, c), x in lines.items()]}


def test_the_report_has_both_tables_and_the_reading():
    text = B.PARTS[0].lines(got())
    assert "| M2 くらい（年 7.4%） | 0.10% | **上位 40%** | 10.0% | +1.2% | 5.2% | 30〜50% |" in text   # 今の形 3.97% ＋ 差 1.2% ＝ 5.17%
    assert any(t.startswith("**表 1: ") for t in text) and any(t.startswith("**表 2: ") for t in text)
    assert "| M2 くらい（年 7.4%） | 7.4% | 4.0% | 4.0% | 4.0% |" in text
    read = next(t for t in text if t.startswith("**読み方**"))
    assert "上位 40%" in read and "30〜50%" in read and "14.0% から 10.0% に" in read and "済んだ検証（M2・E1・T1 など）には当てはめない" in read
    assert "印の力が弱いほど、コストが高いほど、売る線はゆるく（" in read


def test_the_report_names_the_buying_rule_that_was_counted():
    """文章どおりに作り直すと、同じ数字になるように: いつも 49 銘柄・空きが無ければ買わない・空いた所には順位の高い順。"""
    text = "\n".join(B.PARTS[0].lines(got()))
    assert "いつも 49 銘柄を持つ" in text and "空きが無ければ買わない" in text and "順位の高い順に入れる" in text
    assert "上位 49 番に入った株を全部買う形（持つ数は、平均 96 銘柄に増える。毎日、等分に直す）なら、年 +0.1%" in text and "くじで入れる形なら、年 +0.8%" in text
    assert "参考（決まりの外" in text and "docs/stocks_short.md の Q1" in text


def test_the_report_splits_the_gain_into_saved_cost_and_better_names():
    read = next(t for t in B.PARTS[0].lines(got()) if t.startswith("**読み方**"))
    assert "1.0 ポイントは、コストが減った分" in read and "0.2 ポイントは、空いた所に、順位のいちばん高い株から入れる分" in read   # (14.01 − 10)% × 0.10% × 245 ＝ 0.98
    assert "早く外せる" not in read and "5 日たつ前" not in read


def test_what_the_other_ways_earn_comes_from_the_same_world():
    got = B.compute(names=100, slots=10, years=1, warm=30)
    s = B.scores(30 + 245, 100, A.rng("買う線と売る線を離す"))
    now = B.present(s, 10)
    base = B.after(1.0, now[1][30:].mean(), 0.074, 0.001)
    gain, replaced, held = B.every(s, 10, 100 * got["other"]["line"] // 100)
    assert got["other"]["every"] == pytest.approx(B.after(gain[30:].mean() / now[0][30:].mean(), replaced[30:].mean(), 0.074, 0.001) - base)
    assert got["other"]["held"] == pytest.approx(held[30:].mean())
    assert got["other"]["line"] == next(c["line"] for c in got["cases"] if (c["power"], c["cost"]) == (0.074, 0.001))


def test_the_report_says_when_the_best_line_is_the_last_one_looked_at():
    assert "| 半分（年 3.7%） | 0.20% | **上位 80%**（調べた端） | 10.0% | +1.2% | 5.2% | 70〜80% |" in B.PARTS[0].lines(got())


def test_the_report_does_not_claim_a_pattern_the_numbers_do_not_show():
    read = next(t for t in B.PARTS[0].lines(got(lines={(0.148, 0.002): 15})) if t.startswith("**読み方**"))
    assert "弱いほど" not in read


def test_the_part_is_registered_under_its_number():
    p, = B.PARTS
    assert (p.number, p.title, p.item) == ("5", "買う線と売る線を離す", "AX-1") and p.compute is B.compute
