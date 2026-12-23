"""出来事 1 件に、同じ額（cfdbot/ax/events.py。docs/arxiv_calc.md 2.10）。作った数字だけ。

期待する数字は、手で出したもの・1 件ずつの素直な繰り返しで出したもの・このプロジェクトの判定の道具（cfdbot/wide/core.py）で出したもの。
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import events as V
from cfdbot.wide import core as W

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import arxiv_study as S  # noqa: E402


# --------------------------------------------------------------------------- 決まりの数字と、暦
def test_the_registered_numbers():
    assert (V.YEAR, V.YEARS, V.HOLD, V.PER_SEASON, V.EACH) == (245, 9.9, 5, 123, 0.05)
    assert (V.EFFECT, V.COST, V.SWING, V.LINKS) == (0.0021, 0.0010, 0.06, (0.0, 0.02, 0.05, 0.10))
    assert (V.WORLDS, V.T_MIN, V.APART) == (3000, 1.65, 0.03)
    assert [(p.number, p.item) for p in V.PARTS] == [("10", "AX-19")]


def test_four_busy_seasons_a_year_like_the_earnings_calendar():
    c = V.calendar()
    assert len(c) == 2425                                                             # 245 × 9.9 日
    starts = np.flatnonzero((c > 0) & (np.r_[0, c[:-1]] == 0))
    assert starts[:5].tolist() == [15, 76, 137, 198, 260] and len(starts) == 39       # 61.25 日ごと。9.9 年に 39 回
    for s in starts:
        season = c[s:s + 25]
        assert season.sum() == pytest.approx(123) and season.argmax() == 14 and (c[s + 25:s + 36] == 0).all()
    assert c[29] / c[15] == pytest.approx(1.05 / 0.069841, rel=1e-4)                  # 山の日 1 ＋ 0.05、始まりの日 e^(−14² ÷ 50) ＋ 0.05


# --------------------------------------------------------------------------- お金の分け方
def book(n, **kw):
    n = np.asarray(n)
    own = kw.get("own", np.zeros((int(n.sum()), V.HOLD)))
    return V.books(n, own)


def test_money_by_hand():
    """0 日目に 1 件、2 日目に 3 件、3 日目に 30 件。買った次の日から 5 日持つ。"""
    b = book([[1, 0, 3, 30, 0, 0, 0, 0, 0, 0]])
    assert b["day"]["use"][0].tolist() == pytest.approx([0, .2, .2, .4, .6, .6, .4, .4, .2, 0, 0, 0, 0, 0, 0])               # 一覧 1 つに 5 分の 1
    assert b["event"]["use"][0].tolist() == pytest.approx([0, .05, .05, .20, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0])               # 34 件・33 件・30 件は、合わせて 100% まで
    assert b["held"]["use"][0].tolist() == pytest.approx([0, .20, .20, .80, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0])                # 参考: 持っている株を等分、1 社 20% まで（1 件・4 件のときは、残りを持たない）


def test_trades_by_hand():
    """入れ替え ＝ 持ち高の変わった分の半分（このプロジェクトの数え方）。薄める・戻す分も入る。"""
    b = book([[1, 0, 0, 39, 0, 0, 0, 0]])
    day = [0, .1, 0, 0, .1, 0, .1, 0, 0, .1, 0, 0, 0]
    # 1 件ずつ: 1 日目に 5%。4 日目から 40 件で 2.5% ずつ（39 件が入り、1 件は 5 → 2.5%）。6 日目に、始めの 1 件（2.5%）が抜けて、39 件は 1/39 に。9 日目に全部抜ける
    event = [0, .025, 0, 0, (39 * .025 + .025) / 2, 0, (.025 + 39 * (1 / 39 - .025)) / 2, 0, 0, .5, 0, 0, 0]
    assert b["day"]["trade"][0].tolist() == pytest.approx(day) and b["event"]["trade"][0].tolist() == pytest.approx(event)


def test_every_day_matches_a_plain_loop_over_the_events():
    """1 件ずつ・1 日ずつ足していく、素直な繰り返しと同じ。"""
    g = np.random.default_rng(1)
    n = g.poisson([[.3, 4, 0, 9, 15, 0, 0, 2, 0, 0, 0, 7], [2, 0, 0, 0, 1, 12, 8, 0, 30, 0, 1, 0]])
    own, push = g.standard_normal((n.sum(), 5)), g.standard_normal((2, 17))
    got, row = V.books(n, own), 0
    a, b, net = 0.02, 0.01, 0.003
    slow = {way: np.zeros((2, 17)) for way in ("day", "event", "held")}
    held = {way: [[dict() for _ in range(17)] for _ in range(2)] for way in slow}
    for w in range(2):
        alive = [sum(n[w, t] for t in range(12) if t + 1 <= d <= t + 5) for d in range(17)]
        for t in range(12):
            for _ in range(n[w, t]):
                for j in range(5):
                    d = t + 1 + j
                    move = a * own[row, j] + b * push[w, d] + net / 5
                    held["day"][w][d][row], held["event"][w][d][row], held["held"][w][d][row] = 1 / 5 / n[w, t], min(0.05, 1 / alive[d]), min(0.20, 1 / alive[d])
                    for way in slow:
                        slow[way][w, d] += held[way][w][d][row] * move
                row += 1
    for way in slow:
        fast = a * got[way]["own"] + b * got[way]["use"] * push + net / 5 * got[way]["use"]
        assert fast == pytest.approx(slow[way])
        trade = [[sum(abs(h[d].get(i, 0) - h[d - 1].get(i, 0)) for i in {*h[d], *h[d - 1]}) / 2 if d else 0.0 for d in range(17)] for h in held[way]]
        assert got[way]["trade"] == pytest.approx(np.array(trade))


# --------------------------------------------------------------------------- 動きのそろい方
def test_the_link_is_the_share_of_the_common_move_and_the_swing_stays_six_percent():
    for link in V.LINKS:
        own, common = V.swings(link)
        assert 5 * (own ** 2 + common ** 2) == pytest.approx(0.06 ** 2) and common ** 2 / (own ** 2 + common ** 2) == pytest.approx(link)


def test_single_moves_have_fat_tails_and_a_swing_of_one():
    """自由度 4 の t 分布を √2 で割ったもの: 1.963 の外が 5%、4 の外が 0.48%（釣り鐘なら 0.006%）。"""
    x = np.abs(V.luck(np.random.default_rng(3), 400_000))
    assert x.shape == (400_000, 5) and (x > 1.963).mean() == pytest.approx(0.05, abs=0.001) and (x > 4).mean() == pytest.approx(0.0048, abs=0.0002)


def test_shares_bought_on_different_days_also_move_together():
    """0 日目に 1 件、1 日目に 1 件。2〜5 日目は両方を持つので、そろって動く分は、2 件ぶん。"""
    b = book([[1, 1, 0]])
    assert (b["event"]["use"][0] / 0.05).tolist() == pytest.approx([0, 1, 2, 2, 2, 2, 1, 0])


# --------------------------------------------------------------------------- 月にまとめて、判定の 3 つの条件
def test_a_month_is_a_twelfth_of_245_days():
    """1 か月 ＝ 20.4 日: 0〜20 日目が 1 か月目、21〜40 日目が 2 か月目。終わっていない最後の月は入れない。"""
    x = np.arange(1.0, 2431.0)[None, :]                                               # 2,425 日 ＋ 5 日
    m = V.months(x)
    assert m.shape == (1, 118) and m[0, 0] == sum(range(1, 22)) and m[0, 1] == sum(range(22, 42))
    assert m.sum() == x[0, :2410].sum()                                               # 118 か月 ＝ 2,409.2 日


def test_the_pass_rule_is_the_projects_own():
    g = np.random.default_rng(4)
    m = g.standard_normal((800, 118)) + g.uniform(0, 0.35, (800, 1))
    want = []
    for row in m:
        d = pd.Series(row)
        first, second = W.halves(d)
        want.append(W.label(bool(first.mean() > 0 and second.mean() > 0), W.t_value(d), W.t_value(second), W.T_MIN) == "使えそう")
    assert V.passes(m).tolist() == want and 0.2 < np.mean(want) < 0.8


def test_a_big_effect_always_passes_and_a_loss_never_does():
    p = V.pieces(np.random.default_rng(5), 40)
    for way in V.WAYS:
        assert V.passes(V.result(p[way], link=0.0, effect=0.05)).mean() == 1.0 and V.passes(V.result(p[way], link=0.0, effect=-0.05)).mean() == 0.0


def test_an_effect_equal_to_the_cost_leaves_nothing():
    """動きが 0 なら、効き目 0.10% − コスト 0.10% ＝ ちょうど 0。効き目 0.21% なら、使ったお金 × 0.11% ÷ 5。"""
    p = V.pieces(np.random.default_rng(6), 3)["event"]
    still = {**p, "own": 0 * p["own"], "common": 0 * p["common"]}
    assert np.abs(V.result(still, link=0.05, effect=0.0010)).max() == 0.0
    assert V.result(still, link=0.05, effect=0.0021) == pytest.approx(p["use"] * 0.0011 / 5)
    assert V.result(still, link=0.05, effect=0.0021, every_trade=True) == pytest.approx(p["use"] * 0.0021 / 5 - p["trade"] * 0.0010)


# --------------------------------------------------------------------------- 通しで
@pytest.fixture(scope="module")
def got():
    return V.compute(worlds=400, batch=100)


def test_the_result_can_be_saved_and_is_the_same_every_time(got):
    assert json.dumps(V.compute(worlds=60, batch=30), default=S._plain) == json.dumps(V.compute(worlds=60, batch=30), default=S._plain)
    kept = json.loads(json.dumps(got, default=S._plain))
    assert kept["worlds"] == 400 and [r["link"] for r in kept["links"]] == [0.0, 0.02, 0.05, 0.10]


def test_the_shares_make_sense(got):
    for r in got["links"]:
        for way in V.WAYS:
            assert r["effect"][way] > r["even"][way] >= r["none"][way] and r["even"][way] < 0.06       # コストの後が 0 なら 2% ほど。コストの前が 0 なら、もっと少ない
        assert r["effect"]["gap"] == pytest.approx(r["effect"]["event"] - r["effect"]["day"]) and r["effect"]["gap_held"] == pytest.approx(r["effect"]["event"] - r["effect"]["held"])
        assert 0 < r["effect"]["held"] < 0.5 and r["even"]["held"] < 0.06
        assert 0 < r["effect"]["error"] < 0.03
    first, last = got["links"][0]["effect"], got["links"][-1]["effect"]
    assert first["day"] > last["day"] and first["event"] > last["event"]              # そろって動くほど、見分けにくい


def test_thinning_out_costs_extra_only_when_the_cap_binds(got):
    assert got["trades"]["day"] == pytest.approx(1.0, abs=0.01) and 1.1 < got["trades"]["event"] < 1.3
    assert got["events"] == pytest.approx(4797, rel=0.01)


# --------------------------------------------------------------------------- 報告の行
def made_up(gaps, every=None):
    every = gaps if every is None else every

    def cell(day, gap):
        return {"day": day, "event": day + gap, "gap": gap, "error": 0.007, "held": 0.08, "gap_held": day + gap - 0.08}
    return {"worlds": 3000, "events": 4797.0, "trades": {"day": 1.0, "event": 1.21},
            "links": [{"link": k, "effect": cell(0.10, a), "every": cell(0.10, b), "even": cell(0.02, 0.001), "none": cell(0.001, 0.0)} for k, a, b in zip(V.LINKS, gaps, every)]}


def test_the_reading_follows_the_three_point_rule():
    text = "\n".join(V.lines(made_up([0.04, 0.03, 0.029, -0.01])))
    assert "そろい方が 0・0.02 のときは、1 件に同じ額のほうが通りやすい" in text and "0.05・0.1 のときは、差とは読まない" in text
    text = "\n".join(V.lines(made_up([0.01, 0.0, -0.02, -0.031])))
    assert "そろい方が 0.1 のときは、1 日に同じ額のほうが通りやすい" in text and "0・0.02・0.05 のときは、差とは読まない" in text
    text = "\n".join(V.lines(made_up([0.01, 0.0, -0.02, 0.0])))
    assert "どのそろい方でも、差とは読まない" in text


def test_the_reading_says_what_is_left_after_paying_for_every_trade():
    text = "\n".join(V.lines(made_up([0.04, 0.035, 0.01, 0.0], every=[0.01, 0.0, -0.02, -0.02])))
    assert "薄めたり戻したり" in text and "+4.0" in text and "+1.0" in text and "この分まで数えると、どのそろい方でも、差とは読まない" in text


def test_the_tables_are_in_plain_words():
    text = V.lines(made_up([0.04, 0.03, 0.029, -0.01]))
    said = "\n".join(text)
    assert any(row.startswith("| 0.02 | 10.0% | 13.0% | +3.0 |") for row in text) and "登録済みの決まりは変えない" in said
    assert not [w for w in ("買い", "売り", "シャープ", "ボラティリティ", "中央値", "シミュレーション", "分位", "nan", "None") if w in said]


def test_the_answer_names_the_two_forms_it_compares():
    """「1 日に同じ額」は、E1 の形（その日の分に 5 分の 1）。持っている株を等分する P1〜P3・J7 の形とは、答えがちがうので、同じ答えだと読ませない。"""
    text = V.lines(made_up([0.04, 0.03, 0.029, -0.01]))
    said = "\n".join(text)
    assert "1 日に同じ額（その日に知った分に、お金の 5 分の 1）" in said and "E1 のように" in said and "P1〜P3 や J7 のように、持っている株を等分する形とのくらべは、参考の表" in said
    k = next(i for i, x in enumerate(text) if x.startswith("**参考（決まりの外"))
    assert "点検の後に足した" in text[k] and "読み方は、先に決めていない" in "\n".join(text[k:]) and text[k + 4].startswith("| 0 | 8.0% | 14.0% | +6.0 |")
    assert "0 ＝ ばらばら、1 ＝ まったく同じ" in said and "たまたまでは出にくい度合い" in said and "「でたらめより良いか」は、ここでは見ていない" in said


def test_the_headline_does_not_stop_before_the_cost_of_trading():
    """太字だけを読んでも、「1 件に同じ額が良い」と受け取られない。"""
    text = V.lines(made_up([0.04, 0.01, 0.0, 0.0], every=[0.01, 0.0, -0.02, -0.02]))
    bold = next(x for x in text if x.startswith("**そろい方が"))
    head = bold[: bold.index("**", 2)]
    assert "通りやすい" in head and "この分まで数えると、どのそろい方でも、差とは読まない" in head
