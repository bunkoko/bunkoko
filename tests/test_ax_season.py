"""季節の癖と乗り換えの段差（cfdbot/ax/season.py）。docs/arxiv_calc.md 2.4。作った数字だけ。期待する数字は、手か、別に書いた素直な計算で出したもの。"""

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import season as S


# --------------------------------------------------------------------------- 決めた数字と、暦
def test_the_registered_numbers():
    assert S.CALENDARS == {"月": (31, (1, 5)), "四半期": (92, (1, 5, 21, 42)), "半年": (183, (1, 5, 21, 42, 63, 84, 105)),
                           "年": (366, (1, 5, 21, 42, 63, 84, 105, 126))}
    assert (S.GOODS, S.YEARS, S.MOVE, S.WORLDS, S.LEARN) == (14, (2001, 2025), 0.015, 40, 10)
    assert S.GAPS == (0.0, 0.005, 0.01, 0.02) and S.ROLL == (3, 18)
    assert (S.WIDTH, S.CLIP, S.LAG, S.EDGE, S.NEAR, S.SEEN) == (0.5, 2.0, 2, 4, 0.1, 0.3)


def test_the_days_are_all_weekdays_of_the_years():
    d = S.weekdays(2001, 2025)
    assert d[0] == pd.Timestamp("2001-01-01") and d[-1] == pd.Timestamp("2025-12-31") and d.dayofweek.max() == 4
    assert len(d) == 6523                                         # 9,131 日 ＝ 1,304 週（6,520 日の平日）＋ 月・火・水


@pytest.mark.parametrize("day, want", [
    ("2021-01-01", (0, 0, 0, 0)),
    ("2024-02-29", (28, 59, 59, 59)),                             # 1 月の 31 日 ＋ 28
    ("2023-06-30", (29, 90, 180, 180)),                           # 4〜6 月は 91 日。前の半年は 181 日
    ("2024-07-01", (0, 0, 0, 182)),                               # うるう年は、前の半年が 182 日
    ("2023-07-03", (2, 2, 2, 183)),
    ("2023-12-29", (28, 89, 181, 362)),
    ("2024-12-30", (29, 90, 182, 364)),
    ("2024-12-31", (30, 91, 182, 365)),                           # 後ろの半年は 184 日あるが、位置は 0〜182 まで
])
def test_where_a_day_is_in_each_calendar(day, want):
    got = S.places(pd.DatetimeIndex([day]))
    assert tuple(int(got[c][0]) for c in S.CALENDARS) == want


# --------------------------------------------------------------------------- 乗り換えの段差
def test_weekdays_are_counted_inside_each_month():
    d = S.weekdays(2021, 2021)
    nth = pd.Series(S.nth_weekday(d), index=d)
    assert nth["2021-02-03"] == 3 and nth["2021-02-24"] == 18     # 2021-02-01 は月曜
    assert nth["2021-05-05"] == 3 and nth["2021-05-26"] == 18     # 2021-05-01 は土曜なので、1 日めは 3 日の月曜
    assert nth.groupby(d.month).max().min() == 20                 # いちばん短い月でも、18 日めはある


def test_one_gap_a_month_fixed_part_plus_a_wave_that_turns_once_a_year():
    d = S.weekdays(2001, 2003)
    g = S.gaps(d, nth=np.array([3, 18]), fixed=np.array([0.7, -1.2]), phase=np.array([0.0, 2.0]))
    assert g.shape == (len(d), 2) and (np.count_nonzero(g, axis=0) == 36).all()
    at = pd.DataFrame(g, index=d)
    assert at.loc["2001-05-03", 0] == pytest.approx(0.7 + math.sqrt(2) * math.sin(2 * math.pi * 123 / 365.25))         # 5 月 3 日は、年の 123 日め
    assert at.loc["2002-02-26", 1] == pytest.approx(-1.2 + math.sqrt(2) * math.sin(2 * math.pi * 57 / 365.25 + 2.0))   # 2002-02-01 は金曜。18 日めは 26 日


def test_the_wave_itself_swings_by_one():
    """「大きさはばらつき g」: 波だけのばらつきが g（いちばん高い所は g の 1.41 倍）。"""
    d = S.weekdays(2001, 2025)
    g = S.gaps(d, nth=np.arange(3, 19), fixed=np.zeros(16), phase=np.linspace(0, 6, 16))
    x = np.array([g[g[:, j] != 0, j] for j in range(16)])
    assert x.shape == (16, 300) and np.allclose(x.std(axis=1), 1.0, atol=0.02) and np.abs(x.mean(axis=1)).max() < 0.05


# --------------------------------------------------------------------------- 学ぶ
K1, K2 = math.exp(-2.0), math.exp(-8.0)                           # 1 日・2 日となりの重み（釣り鐘、幅 0.5 日）
COLUMN = np.arange(1.0, 9.0)[:, None]                             # 1 日めの動きが 1、2 日めが 2、…
ODD_EVEN = np.array([0, 1, 0, 1, 0, 1, 0, 1])


def test_a_place_learns_the_average_of_the_next_day_and_borrows_a_little_from_its_neighbours():
    value, count = S.learned(COLUMN, ODD_EVEN, 3, 1, np.array([5, 7]))
    # 5 番目の日（0 から数えて）に始まる年: 学べるのは 0〜3 日め（次の日が 4 日めまで）。位置 0 は 2 と 4、位置 1 は 3 と 5
    assert count.tolist() == [[2, 2, 0], [3, 3, 0]]
    want = [(6 + 8 * K1) / (2 + 2 * K1), (8 + 6 * K1) / (2 + 2 * K1), (8 * K1 + 6 * K2) / (2 * K1 + 2 * K2)]      # 位置 2 は 1 度も無いので、となりから借りる
    assert value[0, :, 0] == pytest.approx(want, rel=1e-12)
    want = [(12 + 15 * K1) / (3 + 3 * K1), (15 + 12 * K1) / (3 + 3 * K1), (15 * K1 + 12 * K2) / (3 * K1 + 3 * K2)]
    assert value[1, :, 0] == pytest.approx(want, rel=1e-12)


def test_a_longer_look_ahead_averages_more_days_and_stops_learning_earlier():
    value, count = S.learned(COLUMN, ODD_EVEN, 2, 2, np.array([5]))
    # 0 日め → (2 + 3) ÷ 2、1 日め → 3.5、2 日め → (4 + 5) ÷ 2。3 日めは、5 日めの動きが要るので使えない
    assert count.tolist() == [[2, 1]]
    assert value[0, :, 0] == pytest.approx([(7.0 + 3.5 * K1) / (2 + K1), (3.5 + 7.0 * K1) / (1 + 2 * K1)], rel=1e-12)


def test_every_column_learns_by_itself():
    both = np.hstack([COLUMN, -3.0 * COLUMN])
    value, _ = S.learned(both, ODD_EVEN, 3, 1, np.array([5, 7]))
    assert np.allclose(value[:, :, 1], -3.0 * value[:, :, 0], rtol=1e-12)


def test_the_learned_numbers_are_put_on_the_scale_of_the_days_that_were_learned():
    value = np.array([1.0, 2.0, 10.0]).reshape(1, 3, 1)
    # 学んだ日は 1・1・2・10: 平均 3.5、ばらつき √14.25
    assert S.scaled(value, np.array([[2, 1, 1]]))[0, :, 0] == pytest.approx([-2.5 / math.sqrt(14.25), -1.5 / math.sqrt(14.25), 6.5 / math.sqrt(14.25)])


def test_far_away_numbers_are_cut_at_two():
    value = np.array([0.0, 10.0]).reshape(1, 2, 1)
    z = S.scaled(value, np.array([[99, 1]]))[0, :, 0]             # 平均 0.1、ばらつき √0.99。10 は、ばらつき 9.9 個分
    assert z == pytest.approx([-0.1 / math.sqrt(0.99), 2.0])
    assert S.scaled(-value, np.array([[99, 1]]))[0, 1, 0] == -2.0


# --------------------------------------------------------------------------- 毎日の持ち方
def made_up(first, last, goods, seed=1):
    d = S.weekdays(first, last)
    return d, np.random.default_rng(seed).normal(0.0, S.MOVE, (len(d), goods))


def plain_places(day):
    """標準の日付だけで出した、4 つの暦の位置。"""
    q, h = date(day.year, 3 * ((day.month - 1) // 3) + 1, 1), date(day.year, 1 if day.month <= 6 else 7, 1)
    return {"月": day.day - 1, "四半期": (day - q).days, "半年": min((day - h).days, 182), "年": (day - date(day.year, 1, 1)).days}


def plain_rule(r, days, learn):
    """決まりを、そのまま書いたもの: 位置ごとにまとめずに、学んだ日の 1 つずつに重みを付ける（論文の式の形）。日 → 組 → 商品ごとの合図。"""
    days = [d.date() for d in days]
    at = [plain_places(d) for d in days]
    years = sorted({d.year for d in days})
    out = {t: {} for t, d in enumerate(days) if d.year >= years[learn]}
    for y in years[learn:]:
        begin = min(t for t, d in enumerate(days) if d.year == y)
        for name, (_, aheads) in S.CALENDARS.items():
            for m in aheads:
                rows = [t for t in range(begin) if t + m < begin]                  # 先の m 日が、年の始まりより前に終わっている日
                x = np.array([at[t][name] for t in rows])
                later = np.array([r[t + 1:t + m + 1].mean(axis=0) for t in rows])

                def guess(place):
                    w = np.exp(-0.5 * ((x - place) / 0.5) ** 2)
                    return (w[:, None] * later).sum(axis=0) / w.sum()

                seen = {p: guess(p) for p in {*x.tolist(), *(at[t][name] for t in out if days[t].year == y)}}
                past = np.array([seen[p] for p in x.tolist()])
                for t in out:
                    if days[t].year == y:
                        out[t][name, m] = np.clip((seen[at[t][name]] - past.mean(axis=0)) / past.std(axis=0), -2.0, 2.0)
    return out


def test_the_fast_rule_is_the_plain_rule():
    days, r = made_up(2001, 2004, 2)
    want = plain_rule(r, days, learn=2)
    begin, hold = S.held(r, days, learn=2)
    assert begin == min(want) == 522 and days[begin].year == 2003 and all(len(h) == len(days) - begin for h in hold.values())
    assert len(want[begin]) == 21                                 # 2 ＋ 4 ＋ 7 ＋ 8 組
    for t, z in want.items():
        assert hold[S.ALL][t - begin] == pytest.approx(np.mean(list(z.values()), axis=0), abs=1e-9)
        for c in S.CALENDARS:
            assert hold[c][t - begin] == pytest.approx(np.mean([v for (name, _), v in z.items() if name == c], axis=0), abs=1e-9)


def test_what_is_held_in_a_year_knows_nothing_of_that_year():
    days, r = made_up(2001, 2005, 3)
    begin, before = S.held(r, days, learn=2)
    year = days.year[begin:]
    turn = int(np.flatnonzero(days.year == 2004)[0])
    changed = r.copy()
    changed[turn:] += np.random.default_rng(2).normal(0.0, 0.5, changed[turn:].shape)          # 2004 年の最初の平日から後ろを、全部こわす
    _, after = S.held(changed, days, learn=2)
    for name in before:
        assert np.array_equal(before[name][year <= 2004], after[name][year <= 2004])
        assert not np.allclose(before[name][year == 2005], after[name][year == 2005])


def test_the_last_day_before_the_year_is_still_learned():
    days, r = made_up(2001, 2004, 3)
    begin, before = S.held(r, days, learn=2)
    changed = r.copy()
    changed[np.flatnonzero(days.year == 2004)[0] - 1] += 0.5
    _, after = S.held(changed, days, learn=2)
    year = days.year[begin:]
    assert np.array_equal(before[S.ALL][year == 2003], after[S.ALL][year == 2003])
    assert not np.allclose(before[S.ALL][year == 2004], after[S.ALL][year == 2004])


def test_a_number_made_today_earns_the_move_two_days_later():
    hold = np.array([[1.0, 0.0], [0.0, 2.0], [5.0, 5.0], [7.0, 7.0]])
    r = np.array([[9.0, 9.0], [9.0, 9.0], [0.1, 0.2], [0.3, 0.4]])
    assert S.earned(hold, r) == pytest.approx([0.05, 0.4])        # (1 × 0.1 ＋ 0) ÷ 2 と、(0 ＋ 2 × 0.4) ÷ 2


def test_strength_is_the_yearly_mean_over_the_yearly_swing():
    x = np.array([0.01, -0.01, 0.02, 0.0])                        # 平均 0.005、ばらつき √(0.0005 ÷ 3)
    assert S.strength(x) == pytest.approx(0.005 / math.sqrt(0.0005 / 3) * math.sqrt(252))
    assert S.strength(np.column_stack([x, -x])) == pytest.approx([S.strength(x), -S.strength(x)])


# --------------------------------------------------------------------------- 本当の癖なら見つかり、先を見ないと分からない癖は見つからない
BEYOND_LUCK = 3 / math.sqrt(6)                                    # 6 年では、運だけで ±0.41 ほど動く。その 3 倍


def by_calendar(r, days, learn):
    begin, hold = S.held(r, days, learn)
    return {name: S.strength(S.earned(h, r[begin:])) for name, h in hold.items()}


@pytest.mark.parametrize("bump", [0.04, -0.04])
def test_a_true_habit_of_the_month_is_found_whichever_way_it_goes(bump):
    days, r = made_up(2001, 2012, 14)
    r[days.day == 15] += bump                                     # 毎月 15 日だけ、動きが 4% かたよる
    got = by_calendar(r, days, learn=6)
    assert got["月"] > BEYOND_LUCK and got[S.ALL] > BEYOND_LUCK


def test_a_habit_that_is_new_every_year_cannot_be_found_without_looking_ahead():
    days, r = made_up(2001, 2012, 14)
    fresh = np.random.default_rng(3).normal(0.0, 0.01, (12, 31, 14))
    r += fresh[days.year - 2001, days.day - 1]                    # 年ごとに、まったくちがう「月の中の日」の癖
    got = by_calendar(r, days, learn=6)
    assert max(abs(x) for x in got.values()) < BEYOND_LUCK
    # 同じ癖でも、その年の動きを先に見てしまう作りなら、はっきり見える（この試験が、のぞき見を見つけられる印）
    starts = np.array([np.flatnonzero(days.year == y)[0] for y in range(2008, 2013)])          # 本当は 1 年前に使うはずの学び
    place, begin = S.places(days)["月"], np.flatnonzero(days.year == 2007)[0]
    z = S.scaled(*S.learned(r, place, 31, 1, starts))
    use = days.year[begin:starts[-1]].to_numpy() - 2007
    peek = z[use, place[begin:starts[-1]]]
    assert S.strength((peek[:-1] * r[begin + 1:starts[-1]]).mean(axis=1)) > 2 * BEYOND_LUCK


# --------------------------------------------------------------------------- 世界を回す
def test_a_world_has_the_registered_noise_and_one_gap_a_month_between_the_3rd_and_the_18th_weekday():
    d = S.weekdays(2001, 2025)
    noise, shape = S.world(np.random.default_rng(5), d, 200)
    assert noise.shape == shape.shape == (len(d), 200) and noise.std() == pytest.approx(0.015, rel=0.01)
    hit = shape != 0
    assert (hit.sum(axis=0) == 300).all()
    nth = S.nth_weekday(d)
    used = [set(nth[hit[:, j]]) for j in range(200)]
    assert all(len(u) == 1 for u in used) and set().union(*used) == set(range(3, 19))         # 商品ごとに 1 つの日。3 も 18 も出る
    fixed = np.array([shape[hit[:, j], j].mean() for j in range(200)])
    assert abs(fixed.mean()) < 0.22 and fixed.std() == pytest.approx(1.0, abs=0.16)             # 商品ごとに決まった分は、ばらつき 1 のくじ
    # 全部を合わせたばらつきは √(1 ＋ 1)
    assert math.sqrt((shape[hit] ** 2).mean()) == pytest.approx(math.sqrt(2), rel=0.08)


SMALL = dict(worlds=5, years=(2001, 2006), learn=3, goods=3, edge=2)


def test_the_table_is_every_world_done_one_by_one():
    got = S.compute(sizes=(0.0, 0.03), **SMALL)
    gen, days = A.rng("季節の癖"), S.weekdays(2001, 2006)
    want = {name: [] for name in (S.ALL, *S.CALENDARS)}
    size = []
    for _ in range(5):
        noise, shape = S.world(gen, days, 3)
        size.append(np.abs(shape[shape != 0]).mean())
        pair = [by_calendar(noise + g * shape, days, 3) for g in (0.0, 0.03)]
        for name in want:
            want[name].append([p[name] for p in pair])
    assert np.allclose(got["strengths"], want[S.ALL], atol=1e-9)
    for i, row in enumerate(got["rows"]):
        x = sorted(w[i] for w in want[S.ALL])
        assert (row["low"], row["middle"], row["high"]) == pytest.approx((x[1], x[2], x[3]))   # 5 つのうち、下から 2 番目・まん中・上から 2 番目
        assert row["calendars"] == pytest.approx({c: sorted(w[i] for w in want[c])[2] for c in S.CALENDARS})
    assert [r["gap"] for r in got["rows"]] == [0.0, 0.03]
    assert got["rows"][1]["typical"] == pytest.approx(0.03 * np.mean(size)) and got["rows"][0]["typical"] == 0
    assert (got["worlds"], got["edge"], got["learn"], got["used"]) == (5, 2, 3, 3)


def test_the_other_sizes_do_not_change_a_row_and_a_second_run_is_the_same():
    a, b = S.compute(sizes=(0.0, 0.01, 0.02), **SMALL), S.compute(sizes=(0.0, 0.02), **SMALL)
    assert np.allclose(a["strengths"][:, [0, 2]], b["strengths"], atol=1e-9)
    assert S.compute(sizes=(0.0, 0.02), **SMALL)["rows"] == b["rows"]


def test_big_gaps_look_like_a_habit_and_no_gap_does_not():
    got = S.compute(worlds=4, years=(2001, 2014), learn=6, goods=14, sizes=(0.0, 0.05), edge=1)
    none, big = got["rows"]
    assert abs(none["middle"]) < 0.5 and big["low"] > 1.0         # 8 年では、運だけのふれは 0.35 ほど


# --------------------------------------------------------------------------- 報告の行
def made(*pairs):
    return {"worlds": 40, "edge": 4, "learn": 10, "used": 15, "goods": 14, "strengths": np.zeros((40, len(pairs))),
            "rows": [{"gap": g, "typical": 1.1 * g, "times": 1.1 * g / 0.012, "middle": m, "low": m - 0.3, "high": m + 0.3,
                      "calendars": {"月": m / 2, "四半期": m, "半年": m / 3, "年": m / 4}} for g, m in pairs]}


def test_the_reading_names_the_smallest_gap_that_reaches_the_line():
    text = "\n".join(S.lines(made((0.0, -0.02), (0.005, 0.29), (0.01, 0.3), (0.02, 1.2))))
    assert "1 回 1% の段差を入れると" in text and "強さが 0.30 に見えた" in text and "だから計算しない" in text
    assert "| 無し | — | — | −0.02 | −0.32 | 0.28 |" in text and "| 0.5% | 0.6% | 0.5 倍 | 0.29 | −0.01 | 0.59 |" in text
    assert "いちばん強く見えた暦は「四半期」" in text and "2.2 万円（目安 2%）" in text


def test_the_reading_says_what_it_rests_on_and_how_to_place_real_oil():
    """強さを決めるのは、段差の % ではなく、ふだんの 1 日の動きの何倍か。"""
    text = "\n".join(S.lines(made((0.0, 0.0), (0.005, 0.29), (0.01, 0.5), (0.02, 1.2))))
    assert "商品は 14 個、ふだんの 1 日の動きは、大きさの平均で 1.2% ほど" in text
    assert "ただし、これは、1 回 1% 以上の段差が、どの商品にも毎月あると置いた話" in text and "この表では分からない" in text and "まだ測っていない" not in text
    assert "ふだんの 1 日の動きの何倍かは、Mac の表（`docs/arxiv_calc.md` 8.3.1 の表 1）にある" in text
    assert "弱い順に並べたときの 4 番目と、強い順の 4 番目" in text


def test_the_gap_is_also_measured_in_ordinary_days():
    got = S.compute(worlds=2, years=(2001, 2006), learn=3, goods=3, sizes=(0.0, 0.01), edge=1)
    assert got["goods"] == 3 and got["rows"][0]["times"] == 0
    assert got["rows"][1]["times"] == pytest.approx(got["rows"][1]["typical"] / 0.01196827)       # くじの大きさの平均 ＝ 1.5% × √(2 ÷ π)


def test_the_reading_when_gaps_stay_small_or_the_rule_is_crooked():
    small = "\n".join(S.lines(made((0.0, 0.1), (0.02, 0.29))))
    assert "とは言えない" in small and "だから計算しない" not in small
    crooked = "\n".join(S.lines(made((0.0, -0.11), (0.02, 0.9))))
    assert "何も言わない" in crooked and "だから計算しない" not in crooked


def test_the_report_uses_plain_words():
    text = "\n".join(S.lines(made((0.0, 0.0), (0.02, 0.5))))
    for word in ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "ロール", "買い", "売り", "nan", "0.00%"):
        assert word not in text


def test_the_part_is_section_4():
    (p,) = S.PARTS
    assert (p.number, p.item, p.title) == ("4", "AX-9", "季節の癖は、手元の値段では確かめられない")
    assert p.compute is S.compute and p.lines is S.lines
