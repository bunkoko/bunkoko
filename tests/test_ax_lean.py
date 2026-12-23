"""「でたらめより良い」の物差しの癖（cfdbot/ax/lean.py。docs/arxiv_calc.md 2.9）。作った数字だけ。

期待する数字は、手で出したもの・全部の選び方を数え上げたもの・素直な繰り返しで出したもの。
"""

import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from cfdbot import ax as A
from cfdbot.ax import lean as L

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import arxiv_study as S  # noqa: E402


# --------------------------------------------------------------------------- 決まりの数字
def test_the_registered_numbers():
    assert (L.NAMES, L.PICKS, L.HOLD, L.YEAR, L.YEARS) == (490, 49, 5, 245, 10)
    assert (L.WORLDS, L.SWAPS, L.LINE, L.BETTER) == (200, 300, 1.645, 0.95)
    assert (L.SWING, L.SPREAD, L.PAY_SWING, L.CLASSES, L.RISES, L.RISE_DAYS) == (0.26, 0.35, 0.05, 5, 3, 20)
    assert [(s.keep, s.lean, s.lucky) for s in L.SCENES] == [(0.0, 0.0, 0.0), (0.87, 0.0, 0.0), (0.98, 0.0, 0.0), (0.87, 0.6, 0.0), (0.87, 0.6, 0.02)]
    assert [(p.number, p.item) for p in L.PARTS] == [("9", "AX-14")]


# --------------------------------------------------------------------------- 作った世界
def test_one_day_of_a_name_by_hand():
    """1 日のふれ ＝ 26% × e^(0.35 × 荒さ) ÷ √245。荒い株の儲けは、荒さ 1 つ分で、年 5% のふれ（と、年 2% の平均）。"""
    z = np.array([0.0, 1.0, -2.0])
    quiet = L.moves(own=np.ones((1, 3)), push=np.zeros(1), z=z)
    assert quiet[0] == pytest.approx([0.0166108, 0.0166108 * 1.4190675, 0.0166108 * 0.4965853], rel=1e-5)      # 0.26 ÷ 15.652476
    pushed = L.moves(own=np.zeros((1, 3)), push=np.ones(1), z=z)
    assert pushed[0] == pytest.approx([0.0, 0.00319438, -0.00638877], rel=1e-5)                                # 0.05 ÷ 15.652476


def test_a_score_keeps_its_share_of_yesterday():
    s = L.carry(np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 5.0]]), 0.6)
    assert s == pytest.approx(np.array([[1.0, 0.0], [1.4, 0.0], [1.64, 4.0]]))                                 # 0.6 × 1.4 ＋ 0.8 × 1
    eps = np.random.default_rng(1).standard_normal((4000, 50))
    assert np.array_equal(L.carry(eps, 0.0), eps)
    long = L.carry(eps, 0.87)
    assert long.std() == pytest.approx(1.0, abs=0.02)                                                          # ばらつきは 1 のまま
    assert (long[1:] * long[:-1]).mean() == pytest.approx(0.87, abs=0.02)


def test_a_list_earns_the_next_five_days_and_knows_only_the_last_twenty():
    """1 日のずれを見つける: d 日目の動きを 2 の d 乗にすると、足した日が、合計から分かる。"""
    ex = (2.0 ** np.arange(30))[:, None]
    ahead, rise = L.windows(ex, first=19, lists=6)
    assert ahead.shape == rise.shape == (6, 1)
    assert ahead[0, 0] == sum(2.0 ** d for d in (20, 21, 22, 23, 24)) and ahead[5, 0] == sum(2.0 ** d for d in (25, 26, 27, 28, 29))
    assert rise[0, 0] == sum(2.0 ** d for d in range(0, 20)) and rise[5, 0] == sum(2.0 ** d for d in range(5, 25))


def test_the_list_is_the_top_of_the_score():
    score = np.array([[0.3, 0.9, -1.0, 0.5, 0.1], [2.0, 0.0, 1.0, -3.0, 1.5]])
    assert [sorted(row) for row in L.top(score, 2).tolist()] == [[1, 3], [0, 4]]


def test_the_rise_is_cut_into_three_even_groups_every_day():
    rise = np.array([[5.0, 1.0, 9.0, 3.0, 7.0, 2.0, 8.0], [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]])
    assert L.thirds(rise).tolist() == [[1, 0, 2, 0, 1, 0, 2], [0, 0, 0, 1, 1, 2, 2]]                           # 7 つなら 3・2・2


# --------------------------------------------------------------------------- 物差し 1（毎日、新しくでたらめに選ぶ）
def test_random_picks_of_one_day_match_every_possible_pick():
    """6 つから 2 つの選び方 15 通りを全部数え上げた平均とばらつきと、同じになる。"""
    day = np.array([[0.4, -0.1, 2.0, -0.7, 0.05, 0.3]])
    every = [np.mean([day[0, i], day[0, j]]) for i, j in itertools.combinations(range(6), 2)]
    mean, var = L.fresh(day, 2)
    assert mean == pytest.approx(np.mean(every)) and var == pytest.approx(np.var(every))


def test_the_short_cut_agrees_with_real_random_draws():
    """平均とばらつきの式と、釣り鐘の形の線 1.645 が、本当に選び直した 6,000 の世界と合う。"""
    g = np.random.default_rng(5)
    days, names, picks = 120, 60, 6
    ahead = g.standard_t(3, (days, names)) * np.exp(0.35 * g.standard_normal(names)) + 0.1
    worlds = np.zeros(6000)
    for t in range(days):                                                # 1 日ごとに、6,000 の世界が、別々に、重ねずに 6 つ選ぶ
        worlds += np.take(ahead[t], np.argpartition(g.random((6000, names)), picks, axis=1)[:, :picks]).mean(axis=1)
    mean, var = L.fresh(ahead, picks)
    assert mean == pytest.approx(worlds.mean(), abs=4 * worlds.std() / np.sqrt(6000))
    assert np.sqrt(var) == pytest.approx(worlds.std(), rel=0.04)
    assert (worlds > mean + L.LINE * np.sqrt(var)).mean() == pytest.approx(0.05, abs=0.01)


# --------------------------------------------------------------------------- 物差し 2（荒さと最近の上げ下げをそろえる）
def test_random_picks_inside_the_cells_match_every_possible_pick():
    """まとまり A（3 つ）から 1 つ・B（4 つ）から 2 つ: 18 通りを全部数え上げる。"""
    day = np.array([[0.4, -0.1, 2.0, -0.7, 0.05, 0.3, 1.1]])
    cell = np.array([[0, 1, 0, 1, 1, 0, 1]])
    chosen = np.array([[2, 1, 4]])                                       # A から 1 つ、B から 2 つ
    every = [np.mean([day[0, a], day[0, b], day[0, c]]) for a in (0, 2, 5) for b, c in itertools.combinations((1, 3, 4, 6), 2)]
    mean, var = L.alike(L.tally(day, cell, 2), cell, chosen)
    assert mean == pytest.approx(np.mean(every)) and var == pytest.approx(np.var(every))


def test_one_single_cell_is_the_first_yardstick():
    g = np.random.default_rng(2)
    ahead, cell = g.standard_normal((9, 30)), np.zeros((9, 30), dtype=int)
    chosen = np.array([g.permutation(30)[:4] for _ in range(9)])
    assert L.alike(L.tally(ahead, cell, 3), cell, chosen) == pytest.approx(L.fresh(ahead, 4))                  # 空のまとまりがあってもよい


def test_the_cells_agree_with_real_random_draws():
    g = np.random.default_rng(6)
    days, names = 80, 45
    ahead, cell = g.standard_normal((days, names)) * np.linspace(0.3, 3, names), np.array([g.permutation(np.arange(names) % 6) for _ in range(days)])
    chosen = np.array([g.permutation(names)[:9] for _ in range(days)])
    worlds = np.zeros(3000)
    for t in range(days):
        for c in range(6):
            pool, k = ahead[t, cell[t] == c], int((cell[t, chosen[t]] == c).sum())
            worlds += g.permuted(np.tile(pool, (3000, 1)), axis=1)[:, :k].sum(axis=1) / 9
    mean, var = L.alike(L.tally(ahead, cell, 6), cell, chosen)
    assert mean == pytest.approx(worlds.mean(), abs=4 * worlds.std() / np.sqrt(3000)) and np.sqrt(var) == pytest.approx(worlds.std(), rel=0.05)


# --------------------------------------------------------------------------- 物差し 3（持ち方はそのままで、名前だけ入れ替える）
def test_shuffled_names_stay_in_their_own_group():
    group = np.array([0, 0, 0, 1, 1, 2, 2, 2, 2])
    perms = L.shuffles(group, 400, np.random.default_rng(3))
    assert perms.shape == (400, 9) and all(sorted(p) == list(range(9)) for p in perms.tolist())
    assert np.array_equal(group[perms], np.tile(group, (400, 1)))
    assert {tuple(p) for p in perms[:, :3].tolist()} == set(itertools.permutations(range(3)))                  # どの入れ替え方も出る


def test_swapped_worlds_are_the_same_holdings_under_other_names():
    """素直な繰り返しと同じ: 毎日の一覧の i 番を p[i] 番に読み替えて、5 日先までの動きを足す。"""
    g = np.random.default_rng(4)
    ahead, group = g.standard_normal((30, 12)), np.array([0] * 5 + [1] * 4 + [2] * 3)
    chosen = np.array([g.permutation(12)[:3] for _ in range(30)])
    perms = L.shuffles(group, 7, g)
    slow = [sum(np.mean([ahead[t, p[i]] for i in chosen[t]]) for t in range(30)) for p in perms]
    assert L.swapped(ahead, chosen, group, perms).tolist() == pytest.approx(slow)
    same = np.arange(12)[None, :]
    assert L.swapped(ahead, chosen, group, same)[0] == pytest.approx(L.gain(ahead, chosen))                    # 入れ替えなければ、本物と同じ


# --------------------------------------------------------------------------- 3 つの物差しの向き
def small(seed=8, days=240, names=100):
    g = np.random.default_rng(seed)
    ex = L.excess(L.moves(g.standard_normal((L.RISE_DAYS - 1 + days + L.HOLD, names)), np.zeros(L.RISE_DAYS - 1 + days + L.HOLD), np.zeros(names)))
    ahead, rise = L.windows(ex, L.RISE_DAYS - 1, days)
    group = np.arange(names) * L.CLASSES // names
    return g, ex, ahead, L.scale(ahead, rise, group, 10), group


def test_real_skill_passes_and_the_opposite_never_does():
    g, _, ahead, ruler, group = small()
    perms = L.shuffles(group, 100, g)
    assert L.marks(ruler, L.top(ahead, 10), perms)[0] == [True, True, True]
    assert L.marks(ruler, L.top(-ahead, 10), perms)[0] == [False, False, False]


def test_knowing_only_the_same_day_is_not_skill():
    """1 日の先読みを見つける: 選んだ日の動きは、儲けに入らない。次の日の動きを知っていれば、とても良く見える。"""
    g, ex, _, ruler, group = small()
    first, perms = L.RISE_DAYS - 1, L.shuffles(group, 100, g)
    today, tomorrow = ex[first:first + 240], ex[first + 1:first + 241]
    assert abs(L.marks(ruler, L.top(today, 10), perms)[1]) < 3.5
    assert L.marks(ruler, L.top(tomorrow, 10), perms)[1] > 15


def test_a_lucky_year_for_rough_names_is_the_same_as_adding_it_every_day():
    """荒い株の平均の儲けは、日ごとに足しても、5 日・20 日の合計に足しても、同じ。"""
    g = np.random.default_rng(9)
    own, push, z = g.standard_normal((40, 8)), g.standard_normal(40), np.linspace(-1.5, 1.5, 8)
    slow = L.windows(L.excess(L.moves(own, push, z) + 0.02 / 245 * z), 19, 10)
    ahead, rise = L.windows(L.excess(L.moves(own, push, z)), 19, 10)
    fast = L.lifted(ahead, rise, z, 0.02)
    assert fast[0] == pytest.approx(slow[0]) and fast[1] == pytest.approx(slow[1])


# --------------------------------------------------------------------------- 通しで
SMALL = dict(worlds=120, names=100, picks=10, years=1, swaps=60)


@pytest.fixture(scope="module")
def got():
    return L.compute(**SMALL)


def test_the_result_can_be_saved_and_is_the_same_every_time(got):
    again = json.dumps(L.compute(**{**SMALL, "worlds": 6}), default=S._plain)
    assert again == json.dumps(L.compute(**{**SMALL, "worlds": 6}), default=S._plain)
    kept = json.loads(json.dumps(got, default=S._plain))
    assert kept["worlds"] == 120 and len(kept["scenes"]) == 5


def test_only_the_lists_that_live_long_fool_todays_yardstick(got):
    daily, m2like, slow, leaning, lucky = got["scenes"]
    assert daily["today"] <= 0.12                                                    # 毎日作り直す点数なら、今の形でも、ほぼ約束どおり
    assert m2like["today"] >= 0.12 and slow["today"] >= 0.15                         # 続けて持つ形では、通りすぎる
    assert all(s["swapped"] <= 0.12 for s in (daily, m2like, slow))
    assert daily["width"] == pytest.approx(1.0, abs=0.2) and m2like["width"] > 1.3


def test_how_long_names_stay_and_how_rough_they_are(got):
    """毎日作り直すなら、次の日も残るのは 10 に 1 つ（選ぶ割合と同じ）。寄りが無ければ、荒さの順位はまん中。"""
    daily, m2like, slow, leaning, lucky = got["scenes"]
    assert daily["stay"] == pytest.approx(0.10, abs=0.01) and daily["stay"] < m2like["stay"] < slow["stay"]
    assert daily["rough"] == pytest.approx(50, abs=1.5) and leaning["rough"] > 70
    assert lucky["stay"] == leaning["stay"] and lucky["today"] >= leaning["today"]                             # 点数は同じ。ちがうのは、荒い株の儲けだけ


# --------------------------------------------------------------------------- 報告の行
def made_up(swapped):
    rows = [{"name": s.name, "lean": s.lean, "today": 0.05 + 0.1 * i, "alike": 0.05 + 0.03 * i, "swapped": w, "stay": 0.1 + 0.1 * i, "rough": 50.0 + i, "width": 1.0 + 0.2 * i}
            for i, (s, w) in enumerate(zip(L.SCENES, swapped))]
    return {"worlds": 200, "swaps": 300, "scenes": rows}


def test_the_reading_follows_the_rule_written_before():
    good = "\n".join(L.lines(made_up([0.05, 0.04, 0.055, 0.07, 0.095])))
    assert "この形で作る" in good and "9.5%" in good and "まだ決めない" not in good
    bad = "\n".join(L.lines(made_up([0.05, 0.04, 0.055, 0.07, 0.10])))                                         # ちょうど 10% は「より下」ではない
    assert "まだ決めない" in bad and "この形で作る" not in bad and L.SCENES[4].name in bad


def test_the_tables_show_every_scene_in_plain_words():
    text = L.lines(made_up([0.05] * 5))
    assert all(sum(row.startswith(f"| {s.name} |") for row in text) == 2 for s in L.SCENES)
    assert any(row == f"| {L.SCENES[1].name} | 15.0% | 8.0% | 5.0% |" for row in text)
    said = "\n".join(text)
    assert "済んだ判定は変えない" in said and "誤差" in said
    assert not [w for w in ("買い", "売り", "シャープ", "ボラティリティ", "中央値", "シミュレーション", "分位", "nan", "None") if w in said]


def test_the_text_does_not_let_the_table_be_read_as_how_often_a_bad_method_passes():
    text = L.lines(made_up([0.05, 0.05, 0.065, 0.07, 0.10]))
    said = "\n".join(text)
    assert "「力の無い方法が、この割合で合格する」という意味ではない" in said and "コストを引く前" in said
    assert "同じ世界を使い回す" in said and "ほかも高めに出やすい" in said and "場面ごとに" not in said
    assert "3 つ目の形では、最近の上げ下げは、そろえていない" in said
    assert "荒さ 1 つ分につき年 2%" in L.SCENES[4].name and "続きやすさ 0.87" in L.SCENES[4].name and "続きやすさ 0.87" in L.SCENES[3].name


def test_the_text_says_why_leaning_to_rough_names_widens_the_luck_most():
    got = made_up([0.05, 0.05, 0.065, 0.07, 0.08])
    for s, w in zip(got["scenes"], (1.0, 1.8, 2.1, 3.5, 3.4)):
        s["width"] = w
    said = "\n".join(L.lines(got))
    assert "続けて持つ形では 2.1 倍まで" in said and "荒い株どうしが一緒に動く分も、まとめて受けるので、3.5 倍まで" in said
    assert "力が無くても、運だけで成績が広がる幅（今の形のでたらめを 1 として）" in said
