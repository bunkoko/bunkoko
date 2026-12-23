"""引き出し方の表（cfdbot/ax/payout.py）。docs/arxiv_calc.md 3.2。作ったデータだけ。

期待する数字は、手で出したものか、ここに別に書いた「1 本ずつ・その時のお金の額で」の素直な計算から。
"""

import json
import re

import numpy as np
import pytest

from cfdbot import ax as A
from cfdbot import riskmore as M
from cfdbot.ax import payout as P
from tests.test_ax_newmoney import table_under, write_yen


def still(growth: float = 1.0, n: int = 1) -> np.ndarray:
    return np.full((n, 30), growth)


# --------------------------------------------------------------------------- 1 年の増え方
def test_a_year_is_twelve_months_and_the_share_is_set_at_its_start():
    p = np.zeros((1, 24))
    p[0, 0], p[0, 11], p[0, 12] = 1.0, 0.5, -0.5                                      # 1・12 か月目は 1 年目、13 か月目は 2 年目
    # 1 年目: 株 2 × 1.5 = 3 倍。株 4 割なら 0.4 × 3 + 0.6 = 1.8。2 年目: 割合を戻してから半分なので 0.4 × 0.5 + 0.6 = 0.8
    assert P.yearly(p, 0.4)[0] == pytest.approx([1.8, 0.8])


# --------------------------------------------------------------------------- 引き出し方
def test_four_a_year_lasts_twenty_five_years_when_nothing_moves():
    paid, left, short = P.draw(still(), "fixed", 0.0)
    assert paid[0] == pytest.approx([4.0] * 25 + [0.0] * 5) and left[0] == pytest.approx(0.0, abs=1e-9) and short[0]


def test_prices_eat_the_money_that_does_not_grow():
    """物価の向きを間違えると気づく形。値上がりが無く、物価が年 2% なら、4 ずつ（今の値打ち）は 25 年もたない。"""
    paid, _, short = P.draw(still(), "fixed", 0.02)
    # 今のお金で x 年もつ条件: 4 × (1 + 1.02 + … + 1.02^(x−1)) ≦ 100 → 1.02^x ≦ 1.5 → x = 20.4。20 年は全部もらえて、21 年目は残りだけ
    rest = (100 - 4 * (1.02 ** 20 - 1) / 0.02) / 1.02 ** 20
    assert 0 < rest < 4 and short[0]
    assert paid[0] == pytest.approx([4.0] * 20 + [rest] + [0.0] * 9)


def test_growth_equal_to_prices_is_the_world_without_prices():
    for way in P.WAYS:
        got, want = P.draw(still(1.02), way, 0.02), P.draw(still(), way, 0.0)
        assert got[0] == pytest.approx(want[0]) and got[1] == pytest.approx(want[1], abs=1e-9)


def test_dividing_by_the_years_left_is_even_when_nothing_moves():
    for way in ("limits", "free"):                                                    # 100/30、96.7/29、… はどれも 3.33（下限 3 と上限 8 の間）
        paid, left, short = P.draw(still(), way, 0.0)
        assert paid[0] == pytest.approx([100 / 30] * 30) and left[0] == pytest.approx(0.0, abs=1e-9) and not short[0]


def test_the_upper_limit_is_eight():
    # 始めの残り 100 から 3.33。2 倍になって 193.3 ÷ 29 = 6.67。また 2 倍で 373.3 ÷ 28 = 13.3 → 上限の 8
    g = still()
    g[0, :2] = 2.0
    assert P.draw(g, "limits", 0.0)[0][0, :3] == pytest.approx([100 / 30, 20 / 3, 8.0])
    assert P.draw(g, "free", 0.0)[0][0, :3] == pytest.approx([100 / 30, 20 / 3, 40 / 3])


def test_the_lower_limit_is_three_until_the_money_runs_out():
    # 半分ずつに減る: 96.67 → 48.33（÷29 = 1.67 → 3）→ 22.67 → 9.83 → 3.4167 → 3 を引いて 0.4167 → 0.2083 しか無いので、それだけ → 0
    paid, left, short = P.draw(still(0.5), "limits", 0.0)
    assert paid[0, :7] == pytest.approx([100 / 30, 3, 3, 3, 3, 0.625 / 3, 0]) and paid[0, 7:].sum() == 0 and left[0] == 0 and short[0]
    free, _, short = P.draw(still(0.5), "free", 0.0)
    assert free[0, 1] == pytest.approx(48.3333333 / 29) and (free > 0).all() and not short[0]     # 限りなしは、減っても、尽きない


def by_hand(path, share: float, way: str, prices: float) -> tuple[list[float], float, bool]:
    """1 本の道を、その時のお金の額のまま（道具は今のお金の値打ちで数える）、月ごとに素直に計算する。"""
    pot, level, paid, short = 100.0, 1.0, [], False
    for year in range(30):
        want = {"fixed": 4 * level, "limits": min(max(pot / (30 - year), 3 * level), 8 * level), "free": pot / (30 - year)}[way]
        short |= want > pot + 1e-9
        out = min(want, pot)
        paid.append(out / level)
        stock, cash = share * (pot - out), (1 - share) * (pot - out)
        for r in path[12 * year:12 * year + 12]:
            stock *= 1 + r
        pot, level = stock + cash, level * (1 + prices)
    return paid, pot / level, short


@pytest.mark.parametrize("prices", [0.02, 0.0])
@pytest.mark.parametrize("way", ["fixed", "limits", "free"])
def test_the_tool_agrees_with_a_plain_loop_over_single_paths(way, prices):
    paths = np.random.default_rng(3).normal(0.003, 0.06, (12, 360))
    paid, left, short = P.draw(P.yearly(paths, 0.6), way, prices)
    want = [by_hand(p, 0.6, way, prices) for p in paths]
    assert paid == pytest.approx(np.array([w[0] for w in want])) and left == pytest.approx([w[1] for w in want], abs=1e-9)
    assert short.tolist() == [w[2] for w in want]
    assert way == "free" or 0 < short.sum() < 12                                      # 尽きる道と尽きない道が、両方ある


# --------------------------------------------------------------------------- 手元のファイルから
@pytest.fixture(scope="module")
def made_up(tmp_path_factory):
    data, r = write_yen(tmp_path_factory.mktemp("payout"))
    return data, r, P.compute(data, n=300)


def test_each_cell_is_its_own_thirty_years(made_up):
    _, r, got = made_up
    paths = M.block_paths(r.to_numpy(), 360, 36, 300, A.rng("引き出し方"))
    assert (got["start"], got["end"], got["paths"]) == ("1971-02", "2026-10", 300) and list(got["prices"]) == ["2", "0"]
    for key, prices in (("2", 0.02), ("0", 0.0)):
        assert [(x["way"], x["share"]) for x in got["prices"][key]] == [(w, s) for w in ("fixed", "limits", "free") for s in (0.4, 0.6, 0.7)]
        for x in got["prices"][key]:
            paid, left, short = P.draw(P.yearly(paths, x["share"]), x["way"], prices)
            low = np.sort(paid.min(axis=1))
            assert x["short"] == short.mean() and x["mean"] == pytest.approx(np.median(paid.mean(axis=1))) and x["left"] == pytest.approx(np.median(left))
            assert low[13] - 1e-12 <= x["worst"] <= low[15] + 1e-12                   # 300 本のうち、少ないほうから 15 番目のあたり


def test_the_registered_numbers():
    assert (P.TERM, P.SHARES, P.POT, P.FIXED, P.LOW, P.HIGH, P.PRICES) == (30, (0.4, 0.6, 0.7), 100.0, 4.0, 3.0, 8.0, (0.02, 0.0))
    assert P.compute.__defaults__ == (10_000,) and M.MAIN == 36


def test_a_missing_file_says_which_command_makes_it(tmp_path):
    data, _ = write_yen(tmp_path)
    (data / "wide/fred/DEXJPUS.csv").unlink()
    with pytest.raises(A.NotReady, match="./cfd wide --fetch"):
        P.compute(data, n=10)


# --------------------------------------------------------------------------- 報告の行
def fake() -> dict:
    def rows(short):
        return [{"way": w, "share": s, "short": sh, "mean": m, "worst": worst, "left": left}
                for w, shs, m, worst, left in (("fixed", short, 4.0, 0.0, 41.6), ("limits", (0.05, 0.03, 0.04), 4.6, 2.1, 12.0), ("free", (0.0, 0.0, 0.0), 4.9, 1.23, 0.0))
                for s, sh in zip((0.4, 0.6, 0.7), shs)]
    return {"start": "1971-02", "end": "2026-10", "paths": 10_000, "prices": {"2": rows((0.31, 0.25, 0.24)), "0": rows((0.05, 0.035, 0.03))}}


HEAD = ["引き出し方・株の割合", "途中で尽きる道", "1 年に受け取る額", "いちばん少ない年", "30 年後の残り"]


def test_the_two_tables():
    text = P.lines(fake())
    head, rows = table_under(text, "**表 1: ")
    assert head == HEAD and [r[0] for r in rows] == [f"{w}・{s}%" for w in "①②③" for s in (40, 60, 70)]
    assert rows[0] == ["①・40%", "31%", "4.0", "0.0", "42"] and rows[8] == ["③・70%", "0%", "4.9", "1.2", "0"]
    head, rows = table_under(text, "**表 2: ")
    assert head == HEAD and rows[1][1] == "4%" and "物価が上がらない" in next(x for x in text if x.startswith("**表 2: "))


def test_the_reading_comes_from_the_numbers():
    text = P.lines(fake())
    assert "- ① 途中で尽きる道は 24〜31%。尽きるまでは、いつも 4" in text
    assert "- ② 途中で尽きる道は 3〜5% で、どの株の割合でも、① より 2 ポイント以上少ない。そのかわり、受け取る額は年によって変わり、悪い道のいちばん少ない年は 2.1" in text
    assert "- ③ 決まりの作りで、途中では尽きない（最後の年に、残りを全部使う）。そのかわり、下の限りが無いので、悪い道のいちばん少ない年は 1.2" in text
    got = fake()
    got["prices"]["2"][3]["short"] = 0.30                                             # 株 40% だけ、差が 2 ポイントに届かない
    assert any(x.startswith("- ② 途中で尽きる道は 3〜30% で、① より 2 ポイント以上少ないのは、3 つの割合のうち 2 つ。") for x in P.lines(got))


def test_the_words_the_rule_asks_for_are_there(made_up):
    text = "\n".join(P.lines(made_up[2]))
    for must in ("先の話", "今は何もしない", "引き出す時期が近づいたら", "割合や額を選ぶための表ではない", "今のお金の値打ち", "これから起きる確率ではない", "「起きない」という意味ではない",
                 "配当・税・費用は入っていない", "1971-02〜2026-10", "手元に物価の記録が無い"):
        assert must in text, must
    for never in ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "買い", "売り", "勧め", "nan", "None", "安全", "安心"):
        assert never not in text, never
    assert not re.findall(r"[A-Za-z]{2,}", text)


def test_the_lines_also_come_out_of_the_saved_numbers(made_up):
    assert P.lines(json.loads(json.dumps(made_up[2]))) == P.lines(made_up[2])


def test_the_part_is_ready_for_the_script():
    part, = P.PARTS
    assert (part.number, part.title, part.item, part.compute, part.lines) == ("2", "引き出し方（先の話）", "AX-29", P.compute, P.lines)
