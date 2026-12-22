"""読み方の材料（cfdbot/reading.py）。docs/reading_aids.md。作った数字だけ。期待する数字は手で出したもの。"""

import numpy as np
import pytest

from cfdbot import reading as G


# --------------------------------------------------------------------------- 割り引き（SM-5）
def test_strength_is_the_yearly_gain_over_the_yearly_scatter():
    assert G.strength(t=3.0, sharpe=None, psr=None, years=9.0) == pytest.approx(1.0)            # t ÷ √年数
    assert G.strength(t=3.0, sharpe=0.2, psr=None, years=9.0) == pytest.approx(1.0)             # t 値があれば、t 値から
    assert G.strength(t=None, sharpe=0.5, psr=None, years=9.0) == pytest.approx(0.5)            # シャープだけなら、そのまま
    assert G.strength(t=None, sharpe=None, psr=97.5, years=4.0) == pytest.approx(0.98, abs=0.001)   # 1.96 ÷ 2


@pytest.mark.parametrize("kw", [dict(t=None, sharpe=None, psr=None, years=9.0), dict(t=2.0, sharpe=None, psr=None, years=None),
                                dict(t=None, sharpe=None, psr=0.0, years=9.0), dict(t=None, sharpe=None, psr=100.0, years=9.0)])
def test_strength_is_none_when_the_records_do_not_have_the_numbers(kw):
    assert G.strength(**kw) is None


def world(rng, spread, n=300, years=16.0, middle=0.0):
    true = rng.normal(middle, spread, n)
    return true, true + rng.normal(0, 1 / np.sqrt(years), n), np.full(n, years)


def test_when_nothing_works_almost_everything_is_discounted():
    _, seen, years = world(np.random.default_rng(1), 0.0)
    assert abs(G.discount(G.fit(seen, years), [0.6], [16.0])[0]) < 0.1                         # 見えた 0.6 は、ほぼ全部、偶然


def test_when_the_true_spread_is_wide_little_is_discounted():
    _, seen, years = world(np.random.default_rng(2), 1.0)
    assert G.discount(G.fit(seen, years), [1.5], [16.0])[0] == pytest.approx(1.5 * 1 / (1 + 1 / 16), abs=0.06)      # 残る割合 ＝ 1 ÷ (1 ＋ 1/16)


def test_discounted_values_match_the_truth_on_average_for_what_looked_good():
    true, seen, years = world(np.random.default_rng(3), 0.25, n=4000)
    good = seen * np.sqrt(years) >= 1.65
    mean = G.discount(G.fit(seen, years), seen, years)
    assert seen[good].mean() > true[good].mean() + 0.12           # 良く見えたものは、本当より大きく見えている
    assert mean[good].mean() == pytest.approx(true[good].mean(), abs=0.02)


@pytest.mark.parametrize("look", [0.6, 1.0, 1.6])
def test_one_huge_loser_does_not_change_how_the_others_are_read(look):
    """大負けは、必ず払うコストのため。良い側の、とても大きな強さがありうる証拠にはならない。"""
    _, seen, years = world(np.random.default_rng(4), 0.2, n=80)
    a = G.discount(G.fit(seen, years), [look], [16.0])[0]
    b = G.discount(G.fit(np.append(seen, -4.1), np.append(years, 33.8)), [look], [16.0])[0]
    assert b == pytest.approx(a, abs=0.03 * look)


def test_many_cost_losers_do_not_make_the_lucky_ones_look_real():
    """半分がコストで負け、残りは効き目がほぼ無い世界。良く見えた行は、ほぼ全部、運。"""
    left, truth = [], []
    for seed in range(12):
        rng = np.random.default_rng(seed)
        true = np.where(rng.random(70) < 0.5, -rng.exponential(0.5, 70), rng.normal(0, 0.1, 70))
        years = rng.choice([8.0, 16.0, 26.0], 70)
        seen = true + rng.normal(0, 1 / np.sqrt(years))
        good = seen * np.sqrt(years) >= 1.65
        left += list(G.discount(G.fit(seen, years), seen[good], years[good]))
        truth += list(true[good])
    assert np.mean(left) == pytest.approx(np.mean(truth), abs=0.09)


def test_the_discount_is_the_average_true_strength_given_what_was_seen():
    """式のとおりか: 良い側の幅 0.4 の山が 7 割・悪い側の幅 0.8 の山が 3 割の世界を、細かい足し算で確かめる。"""
    weights = np.zeros(2 * len(G.WIDTHS))
    weights[G.WIDTHS.index(0.4)], weights[len(G.WIDTHS) + G.WIDTHS.index(0.8)] = 0.7, 0.3
    s = np.linspace(-6, 6, 240_001)
    hill = np.where(s > 0, 0.7 * 2 * np.exp(-(s / 0.4) ** 2 / 2) / 0.4, 0.3 * 2 * np.exp(-(s / 0.8) ** 2 / 2) / 0.8)
    for seen, years in ((0.7, 9.0), (-0.3, 16.0), (0.1, 25.0)):
        near = hill * np.exp(-((seen - s) ** 2) * years / 2)
        assert G.discount(weights, [seen], [years])[0] == pytest.approx((near * s).sum() / near.sum(), abs=1e-4)


def test_a_result_that_can_only_be_a_loser_or_a_winner_is_still_read():
    """とても遠い所でも、数字にならない（nan）ことがない。"""
    w = G.fit([-4.1, 0.3, 0.1, 6.0], [33.8, 10, 10, 30])
    assert np.isfinite(G.discount(w, [-4.1, 6.0], [33.8, 30])).all()


# --------------------------------------------------------------------------- 見分けられる強さ（SM-1）
def test_pass_share_of_nothing_matches_the_integral():
    z = np.linspace(1.65, 9, 200_001)
    need = np.maximum(0.0, 1.65 * np.sqrt(2) - z)                 # 前半に要る大きさ（プラス、かつ全期間で 1.65）
    up = np.array([1 - G.phi(x) for x in need[::100]])
    exact = np.trapezoid(np.interp(z, z[::100], up) * np.exp(-z**2 / 2) / np.sqrt(2 * np.pi), z)
    assert G.pass_share(5000, 5000, 0.0) == pytest.approx(exact, abs=0.002)
    assert 0.015 < exact < 0.025


def test_pass_share_grows_with_the_strength_and_the_length():
    weak, strong = G.pass_share(60, 60, 0.3), G.pass_share(60, 60, 1.0)
    assert weak < strong and G.pass_share(110, 110, 0.6) > G.pass_share(42, 42, 0.6)


def test_pass_share_agrees_with_months_drawn_one_by_one():
    from cfdbot.wide import core as W
    import pandas as pd
    rng, n1, n2, s = np.random.default_rng(5), 42, 43, 0.8
    hit = 0
    for _ in range(3000):
        d = pd.Series(rng.normal(s / np.sqrt(12), 1.0, n1 + n2))
        a, b = W.halves(d)
        hit += a.mean() > 0 and b.mean() > 0 and W.t_value(b) >= 1.65 and W.t_value(d) >= 1.65
    assert G.pass_share(n1, n2, s) == pytest.approx(hit / 3000, abs=0.03)


def test_needed_strength_gives_the_asked_share():
    s = G.needed(59, 60, 0.8)
    assert G.pass_share(59, 60, s) == pytest.approx(0.8, abs=0.01) and G.needed(59, 60, 0.5) < s


def test_second_look_at_the_same_months_depends_on_what_was_already_seen():
    # 後半がもともと 1.41 なら、線 1.65 には、良いほうへ動かないと届かない
    def m2(later=1.41, truth=0.0, same=0.9, drop=0.0):
        return G.second_look(96, 107, t_full=2.47, t_later=later, truth=truth, same=same, drop=drop)

    assert m2(same=1.0) == 0.0 and m2(later=2.0, same=1.0) == 1.0                                          # 相関 1 なら、元の成績のまま
    assert m2() == pytest.approx(1 - G.phi((1.65 - 0.9 * 1.41) / np.sqrt(1 - 0.9 ** 2)), abs=0.004)        # 効き目 0 なら、元の t 値の 0.9 倍のまわりに出る
    assert m2(drop=0.2) < m2() < m2(truth=0.6)


@pytest.mark.parametrize("truth", [0.0, 0.5])
def test_a_second_look_is_what_happens_in_worlds_that_looked_the_same(truth):
    """式を使わずに確かめる: 本当の強さが truth の世界をたくさん作り、元の t 値が M2（2.47・1.41）に似た世界だけを残して、計算し直しが通る割合を数える。"""
    rng, same, drop, months = np.random.default_rng(3), 0.8, 0.15, np.array([96, 107])
    root, seen = np.sqrt(months / 12), np.array([(2.47 * np.sqrt(203) - 1.41 * np.sqrt(107)) / np.sqrt(96), 1.41])
    again = []
    for _ in range(8):
        luck = rng.standard_normal((1_000_000, 2))
        luck = luck[(np.abs(truth * root + luck - seen) < 0.15).all(axis=1)]
        again.append((truth - drop) * root + same * luck + np.sqrt(1 - same ** 2) * rng.standard_normal(luck.shape))
    first, later = np.concatenate(again).T
    whole = (first * np.sqrt(96) + later * np.sqrt(107)) / np.sqrt(203)
    assert len(first) > 3_000
    share = ((first > 0) & (later >= 1.65) & (whole >= 1.65)).mean()
    assert G.second_look(96, 107, 2.47, 1.41, truth=truth, same=same, drop=drop) == pytest.approx(share, abs=0.015)


# --------------------------------------------------------------------------- 先の記録を何度も読む（SM-3 の①）
def test_reads_of_a_record_with_no_effect():
    r = G.reads((12, 24, 36), 0.0)
    # docs/agents.md 12.3 の表（t < −1.0 で閉じる確率: 250 日 16.8%・750 日まで 29%）の、裏返し
    assert r["first"] == pytest.approx(0.169, abs=0.006) and r["any"] == pytest.approx(0.29, abs=0.01) and r["last"] == pytest.approx(0.162, abs=0.006)
    assert r["first"] < r["any"] and r["last"] < r["any"]


def test_reads_of_a_strong_record_are_good_more_often():
    assert G.reads((12, 24, 36), 1.0)["first"] > 2 * G.reads((12, 24, 36), 0.0)["first"]


def test_bundle_reads_ask_for_more_than_a_simple_record():
    b, simple = G.bundle_reads(0.0), G.reads((12, 24, 36), 0.0)
    assert b["any"] < simple["any"] and 0.03 < b["first"] < 0.08 and b["final"] < 0.03           # 60 か月は、後半だけでも 1.65


def test_ledger_closing_agrees_with_the_registered_tables():
    r = G.ledger(0.0, watch=True)
    # docs/agents.md 12.3: 効きが無いとき、警報までの中央値は 2.1 年。t の決まりだけなら 750 日までに 29%
    assert G.ledger(0.0, watch=False)["closed"] == pytest.approx(0.29, abs=0.015)
    assert 0.6 < r["closed"] < 0.8                                # 中央値 2.1 年なので、3 年では半分より多い
    # 強さ 1.0 なら、警報まで平均 12 年（同じ表）→ 3 年のうちに 1 − e^(−2.5/11.5) ≒ 2 割ほど（始めの半年は、まず鳴らない）
    assert G.ledger(1.0, watch=True)["closed"] == pytest.approx(0.195, abs=0.03) and G.ledger(1.0, watch=False)["closed"] < 0.04


def test_the_crypto_record_is_read_again_every_year_until_it_passes():
    """250 日の後に 1 回、届かなければ 1 年ごとに、始めから通しで読む（docs/crypto.md 6 章）。効き目 0 の数は、3 つの正規の角の式で出せる。"""
    r = G.crypto_reads(0.0)
    t = np.array([250 / 365, 250 / 365 + 1, 250 / 365 + 2])
    turn = sum(np.arcsin(np.sqrt(t[i] / t[j])) for i, j in ((0, 1), (0, 2), (1, 2)))
    assert r["first"] == pytest.approx(0.5, abs=0.004) and r["any"] == pytest.approx(1 - 1 / 8 - turn / (4 * np.pi), abs=0.004)
    assert G.crypto_reads(1.0)["first"] == pytest.approx(G.phi(np.sqrt(250 / 365)), abs=0.004)


def test_a_good_word_moves_what_you_believed_only_a_little():
    assert G.after(0.5, 1.5) == pytest.approx(0.6) and G.after(0.2, 1.5) == pytest.approx(0.3 / 1.1) and G.after(0.5, 1.0) == 0.5


def test_how_many_good_words_come_out_by_luck():
    n = G.count([0.5, 0.5, 0.2])
    assert n["mean"] == pytest.approx(1.2) and n["one"] == pytest.approx(1 - 0.5 * 0.5 * 0.8)


# --------------------------------------------------------------------------- 決まりの細かい所（docs/reading_aids.md 2 章）
def test_the_written_chance_is_used_before_the_written_sharpe():
    """先物の日足のシャープは、数え方のくせで 1 割ほど大きい（docs/todo.md の 30）。確率のほうは、行の数で計算してあるので、くせが無い。"""
    assert G.strength(None, 0.23, 85, 25.8) == pytest.approx(1.0364 / np.sqrt(25.8), abs=1e-3)
    assert G.strength(None, -0.63, 0, 18.8) == -0.63                                # 確率が 0% や 100% に丸めてあれば、シャープのほう
    assert G.strength(0.8, 0.28, 80, 7.72) == pytest.approx(0.8 / np.sqrt(7.72))     # t 値があれば、いつも t 値


def test_votes_change_only_how_much_each_result_counts():
    seen, years = [0.6, 0.5, -0.4, -0.5, 0.0], [10, 12, 20, 15, 30]
    assert np.allclose(G.fit(seen, years, votes=[1, 1, 1, 1, 1]), G.fit(seen, years), atol=1e-12)                                              # 全部 1 票なら、付けないのと同じ
    twice = G.fit(seen + seen[:2], years + years[:2])                              # 同じものが 2 つずつあるのと、2 票とは、同じ
    assert np.allclose(G.fit(seen, years, votes=[2, 2, 1, 1, 1]), twice, atol=1e-9)


def test_one_vote_per_group():
    assert G.votes(["あ", "い", "あ", "う", "あ"]) == pytest.approx([1 / 3, 1, 1 / 3, 1, 1 / 3])


# --------------------------------------------------------------------------- 材料の表と、順番待ち・先の記録の一覧（docs/reading_aids.md 2〜4 章）
ROWS = """記号,まとまり,文書,行,確かめたこと,数え方,t値（全期間）,t値（後半）,シャープ（全期間）,0を超える確率（%）,年数,物差しに入れない理由,判定の言葉
short:M2,M2 の仲間,a,1,x,y,2.47,1.41,,,16.8,,まだ判断できない
F1,M2 の仲間,a,1,x,y,1.95,0.81,,,16.8,,まだ判断できない
E1,予想の引き上げ,a,1,x,y,2.27,1.27,,,10.0,,まだ判断できない
F3,決算の後,a,1,x,y,-1.0,-1.85,,,9.3,,使えない
J7,決算をまたぐ,a,1,x,y,3.66,3.0,,,17.1,,使えそう
wide:W3,株のモメンタム,a,1,x,y,-1.38,-1.05,,,25.75,,使えない
CY-carry,原油のキャリー,a,1,x,y,,,0.34,98,38.3,,有望
SP-metal,2 つの商品の差,a,1,x,y,,,-0.63,0,18.8,,効いていない
stocks:N1,夜と昼,a,1,x,y,-23.9,-19.2,,,33.8,,使えない
M2b,M2 の仲間,a,1,x,y,2.11,1.62,,,16.8,同じデータの、良かった結果を見た後に作った形,まだ判断できない
CR-C2-GMO,暗号資産,a,1,x,y,,,0.89,,12.06,何通りも試して、良かったものを選んだ後の数字,足す候補
bundle:B1,束ねたもの,a,1,x,y,6.5,4.09,,,16.0,何通りも試して、良かったものを選んだ後の数字,選んだ分と区別できない
LL-A2,先行指標,a,1,x,y,,,,,18.77,数字が文書に残っていない,有望ではない
LL-A3,先行指標,a,1,x,y,,,,,,数字が文書に残っていない,有望ではない
"""


@pytest.fixture()
def table(tmp_path):
    p = tmp_path / "past.csv"
    p.write_text(ROWS, encoding="utf-8")
    return G.past(p)


def test_the_table_of_past_results(table):
    assert table.loc["short:M2", "強さ"] == pytest.approx(2.47 / np.sqrt(16.8)) and table.loc["SP-metal", "強さ"] == -0.63
    assert table.loc["CY-carry", "強さ"] == pytest.approx(2.0537 / np.sqrt(38.3), abs=1e-3)
    assert table["使う"].sum() == 9 and not table.loc["M2b", "使う"] and np.isnan(table.loc["LL-A2", "強さ"])


def test_a_row_without_a_number_is_named_and_stops_the_reading(tmp_path):
    """物差しに使う行の数字が抜けていると、全部の数字が「nan」になる。黙って続けずに、行の名前を言って止まる。"""
    line = next(x for x in ROWS.splitlines() if x.startswith("E1,"))
    cells = line.split(",")
    cells[6:11] = ["", "", "", "100", cells[10]]                                    # 丸めた 100% は使えない
    p = tmp_path / "past.csv"
    p.write_text(ROWS.replace(line, ",".join(cells)), encoding="utf-8")
    with pytest.raises(ValueError, match="E1"):
        G.past(p)


def test_the_counts_written_in_the_document_are_the_counts_of_the_real_table():
    """2.2 に書いた行の数（成績の計算はしない）。"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    real, doc = G.past(root / G.PAST), (root / "docs/reading_aids.md").read_text(encoding="utf-8")
    why = real["物差しに入れない理由"].value_counts()
    assert real["使う"].sum() == 73 and "**物差し作りに使うのは 73 行。**" in doc and len(real) == 126 and "（126 行）" in doc
    assert why[G.MISSING] == 29 and "数字が文書に残っていない: 29 行" in doc
    assert (why[G.PICKED], why[G.AFTER]) == (9, 4)
    assert real.loc["UV-cls-bond", "強さ"] == pytest.approx((-0.80 - 0.06) / 2)                              # 前半・後半しか書いていない 6 行は、その平均


def test_what_was_picked_as_the_best_of_many_is_not_discounted(table):
    """物差しは「見えた強さ ＝ 本当 ＋ かたよりの無い運」が前提。選んだ後の数字には、当てはまらない。"""
    good, picked = G.looked_good(table, G.fit(table.loc[table["使う"], "強さ"], table.loc[table["使う"], "年数"]))
    assert list(good.index) == ["short:M2", "F1", "E1", "J7", "CY-carry", "M2b"]                             # 表に出てくる順（良い順ではない）
    assert (good["割引"] < good["強さ"]).all() and list(picked.index) == ["CR-C2-GMO", "bundle:B1"]


def test_the_yardsticks_are_the_four_written_ones(table):
    y = G.yardsticks(table)
    assert list(y) == ["もとの形", "㋐ 株と開示の検証だけ", "㋑ 数字の残っていない行を「強さ 0」として足す", "㋒ 似た検証は、まとまりごとに 1 票"]
    base, stocks, zeros, groups = y.values()
    assert (base["rows"], stocks["rows"], zeros["rows"], groups["rows"]) == (9, 7, 10, 9)                 # ㋐ は原油と 2 つの商品の差を除く。㋑ は年数の分かる LL-A2 だけ足す
    assert base["good"] == 5 and stocks["good"] == 4                                                       # t 値 1.65 以上: M2・F1・E1・J7・CY-carry
    use = table[table["使う"]]
    assert np.allclose(zeros["prior"], G.fit([*use["強さ"], 0.0], [*use["年数"], 18.77]))                   # 足した行は、強さ 0 に見えたとみなす
    for v in y.values():
        assert len(v["prior"]) == 2 * len(G.WIDTHS) and v["seen"] > v["left"] and v["share"] == pytest.approx(v["left"] / v["seen"])


def test_the_waiting_tests_are_written_as_in_the_documents():
    n = {w.key: (w.first, w.later) for w in G.WAITING}
    assert n == {"P1": (42, 42), "P2": (54, 55), "P3": (59, 59), "J14": (59, 60), "S-M2": (96, 107), "S-F1": (96, 107), "S-E1": (99, 122), "S-J7": (110, 111),
                 "S-M2b": (96, 107), "S-E1s": (110, 110)}
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs/reading_aids.md").read_text(encoding="utf-8")
    for w in G.WAITING:
        row = next(t for t in doc.splitlines() if t.startswith(f"| {w.key} ") and "／" in t)
        lo, hi = w.scatter
        assert f"| {w.first}／{w.later} | " + (f"{lo}%" if lo == hi else f"{lo}〜{hi}%") in row, w.key
    real = G.past(root / "docs/team_20261222/past_results.csv")                                            # 元の t 値が、材料の表と同じか（計算はしない）
    for w in G.WAITING:
        assert w.near in real.index
        if w.again and w.again[0] is not None:
            assert (real.loc[w.near, "t値（全期間）"], real.loc[w.near, "t値（後半）"]) == w.again


def test_a_second_look_with_a_fresh_first_half():
    # S-E1: 後半は元の期間（元の t 値のそば）、前半はまっさら（強さが本当なら、t 値は 強さ × √年数 のまわり、散らばり 1）
    same = G.second_look(99, 122, t_full=None, t_later=2.04, truth=0.0, same=1.0, drop=0.0)
    need = (1.65 * np.sqrt(221) - 2.04 * np.sqrt(122)) / np.sqrt(99)                                        # 前半に要る t 値（プラスでもあること）
    assert same == pytest.approx(1 - G.phi(max(need, 0.0)), abs=0.004)
    assert G.second_look(99, 122, t_full=None, t_later=2.04, truth=0.6, same=1.0, drop=0.0) > same


def test_the_power_table(table):
    rows, total = G.power(table, G.yardsticks(table)["もとの形"]["prior"], paths=20_000)
    r = {x["key"]: x for x in rows}
    assert len(rows) == 10 and all(0.01 < x["none"] < 0.03 for x in rows)
    assert r["P1"]["half"] > r["S-E1s"]["half"] and r["P1"]["most"] > r["P1"]["half"]                      # 短いほど、強くないと見分けられない
    assert r["P1"]["seen"] == pytest.approx(3.66 / np.sqrt(17.1)) and 0 < r["P1"]["cut"] < r["P1"]["seen"]
    assert r["P1"]["if_cut"] < r["P1"]["if_seen"] and r["J14"]["if_seen"] < 0.02
    assert r["S-E1s"]["seen"] == pytest.approx(2.04 / np.sqrt(10))                                         # E1 は、訂正の開示を除いた t 値（docs/agents.md 10.5）
    # 数え方（低いほう・高いほう）
    assert r["P1"]["count"] == (r["P1"]["none"], r["P1"]["if_cut"])                                         # いちばん近い結果が、当てにならない J7（3.3）
    assert r["J14"]["count"] == (r["J14"]["if_cut"],) * 2 and r["S-J7"]["count"] == (r["S-J7"]["none"],) * 2
    assert r["S-M2"]["count"] == r["S-M2"]["range"] and r["S-M2"]["range"][0] < r["S-M2"]["range"][1]
    hand, paid = ("P1", "P2", "P3", "J14"), ("S-M2", "S-F1", "S-E1", "S-J7", "S-M2b", "S-E1s")
    for name, keys in (("手元", hand), ("J-Quants", paid)):
        for i in (0, 1):
            assert total[name]["hope"][i] == pytest.approx(sum(r[k]["count"][i] for k in keys))
            assert total[name]["zero"][i] == pytest.approx(sum(r[k]["zero"][i] for k in keys))


def test_a_second_look_passes_far_more_often_than_a_fresh_one_even_without_any_effect(table):
    """もう見た期間の計算し直しは、元の成績のそばに出る。効き目が無くても、まっさらな検証（50 回に 1 回）より、ずっと通りやすい。"""
    r = {x["key"]: x for x in G.power(table, G.yardsticks(table)["もとの形"]["prior"], paths=20_000)[0]}
    for k in ("S-M2", "S-F1", "S-E1", "S-M2b"):
        assert r[k]["zero"][1] > 2 * r[k]["none"]
        assert r[k]["cut"] > 0 and r[k]["zero"][0] <= r[k]["range"][0] and r[k]["zero"][1] < r[k]["range"][1]          # 割り引いた強さが本当なら、もう少し通る
    assert r["P1"]["zero"] == (r["P1"]["none"],) * 2


def test_the_forward_table(table):
    rows, chance = G.forward(table, G.yardsticks(table)["もとの形"]["prior"], paths=20_000)
    r = {x["name"]: x for x in rows}
    assert len(rows) == 8 and all(x["word"] for x in rows)
    nothing = [x["none"] for x in rows]
    # 効き目 0 ＝ コストを引いた後が、ちょうど 0
    assert r["暗号資産 BTC・ETH"]["none"][0] == pytest.approx(0.5, abs=0.01) and r["暗号資産 BTC・ETH"]["none"][1] == pytest.approx(0.705, abs=0.01)
    assert r["ニュースの急増（geo_vol）"]["none"] == (0.10, 0.10) and (r["株の台帳の 120 日の見直し"]["none"], r["株の台帳の 120 日の見直し"]["seen"]) == ((0.5, 0.5), (0.64, 0.64))
    assert r["手で買う形（m2_manual）"]["none"][0] == pytest.approx(0.169, abs=0.01)
    assert chance["first"]["mean"] == pytest.approx(sum(a for a, _ in nothing)) and chance["any"]["mean"] == pytest.approx(sum(b for _, b in nothing))
    # 割り引けない・見込みに使わないものは、割り引いた列を出さない
    assert all(r[k]["cut"] is None and r[k]["seen"] is not None for k in ("決算をまたぐ J7", "夜だけ持つ J2", "暗号資産 BTC・ETH"))
    assert r["束ねた記録 B2"]["cut_strength"] == 0.5 and r["手で買う形（m2_manual）"]["cut"][0] > r["手で買う形（m2_manual）"]["none"][0]


def test_the_ledgers_show_both_meanings_of_nothing(table):
    m2, e1 = G.ledgers(table, G.yardsticks(table)["もとの形"]["prior"], paths=4_000)
    assert m2["before"] == pytest.approx(0.70, abs=0.03) and m2["none"] == pytest.approx(0.37, abs=0.03)      # コストを引く前も 0 ／ コストを引くと、ちょうど 0
    assert e1["before"] == pytest.approx(0.29, abs=0.03) and 0.14 < e1["none"] < 0.21
    assert m2["before"] > m2["none"] > m2["cut"] >= m2["seen"]
    assert e1["seen_strength"] == pytest.approx(2.04 / np.sqrt(10) + 2.2 / 6.7)


def test_the_reading_report(table):
    lines = G.report_lines(table, "2026-12-23 10:00", paths=20_000)
    text = "\n".join(lines)
    for must in ("判定はしない", "ここから良いものを選んで、束ねたり、お金を入れたりしない", "### 1. ", "### 2. ", "### 3. ", "閉じる割合", "約 30 年",
                 "通った検証の一覧ではない", "良い順ではない", "見込みには使わない", "上下 20〜40 ポイント",
                 "J-Quants のデータで確かめる 6 個", "手元のデータで確かめる 4 個", "合計だけでは、効き目のあるなしは分からない",
                 "暗号資産の「始めてよい」だけは別", "「使える」の証拠にならない", "60 か月の判定"):
        assert must in text, must
    assert "nan" not in text and "None" not in text and "0 を超える見込み" not in text and " 倍" not in text
    assert "9 通りの置き方" in text and "| 決算をまたぐ（J7）※ |" in text                                     # まとまりの名前を、記号より先に
    row = next(x for x in lines if x.startswith("| 予想の引き上げ（E1）"))
    assert row.endswith("| まだ判断できない |")                                                              # そのときの判定を、右はしに
    picked = next(x for x in lines if "束ねたもの（bundle:B1）" in x)
    assert "+1.62" in picked and "%" not in picked and "割り引けない" in text[: text.index(picked)]            # 選んだ後の数字は、見えた強さだけ
    good = text[text.index("### 1."): text.index("### 2.")]
    kept = next(x for x in lines if x.startswith("**良く見えた数字は"))
    assert "平均で、見えた分の" in kept and "ほどが残る" in kept and "割り引いて読む" not in kept                  # 「75% に割り引く」は「75% 引き」と読める
    assert "1 つずつの残る割合は、下の表のとおり" in kept and "年 " not in kept                                # 年 % のたとえは、先の儲けの見込みに見えるので、書かない
    assert good.index("（short:M2）") < good.index("（E1）") < good.index("（J7）") < good.index("（CY-carry）")      # 表に出てくる順


def test_the_report_says_which_way_is_good_and_what_to_do_next(table):
    lines = G.report_lines(table, "x", paths=20_000)
    text = "\n".join(lines)
    two, three = text[text.index("### 2."): text.index("### 3.")], text[text.index("### 3."):]
    need = next(x for x in lines if x.startswith("「要る儲け」は、儲かる見込みではない"))
    assert two.index(need) < two.index("| 検証 | 月の数 | 効き目 0") and "なら、半々（10 回に 8 回）で通る" in need and "でないと通らない" not in need      # 効き目が無くても 50 回に 1 回は通る
    assert "かっこの中の「強さ」が大きいほど、見分けにくい" in need                                                    # 年 % は、ふれの大きい検証ほど大きいので、くらべられない
    again = next(x for x in lines if x.startswith("| 検証 | 月の数 | 元の t 値"))
    assert again.endswith("| 効き目 0 でも通る | 割り引いた強さが本当なら通る |") and "割り引いていない" not in two and "割り引きは入っていない" not in two
    assert "まっさらな検証より、ずっと通りやすい" in two and "同じくらい通る" not in two
    assert "J-Quants の 6 個では" in two and "手元の 4 個の高いほうは、J7 の割り引いた強さが本当だった場合の数" in two and "この 2 つの数は" not in two      # どの数の話か、分かるように
    assert "訂正の開示を除いた" in two                                               # 1 の表の E1 と、2 の表の E1 で、見えた強さが違って見える
    failed = next(x for x in lines if x.startswith("- 通らなかったら"))
    assert "もう見た期間の 4 つ" in failed and "docs/survivorship.md 4.5 と 8.2 の 8" in failed and "この表の言葉は足さない" in failed and "お金は入れない" in failed
    assert "J-Quants を契約するかは、利用者が決める" in two and "消えた会社" in two
    assert "続いている」がいくつ出ても" in three and "1 つ出ただけ" not in three
    crypto = next(x for x in lines if x.startswith("- 暗号資産の「始めてよい」だけは別"))
    assert "判定を待たずにしてよい" in crypto and "まだ始めていない" in crypto and "合図" not in crypto                    # 「始めてよい」は、登録済みの判定の言葉。意味を書き替えない
    assert "**良い言葉が出た後の、本物である見込み**" in three
    books = three[three.index("閉じる割合"):]
    assert books.index("お金を入れる検討から外すこと（記録は続けてよい）") < books.index("| 帳 |") and "左の 2 列" in books and "効き目が本当にあるなら" in books and "小さいほど良い" in books


def test_the_nearest_past_result_is_named_in_words(table):
    """「wide:W3」とだけ書いても、何のことか分からない。1 章と同じに、まとまりの名前（記号）で書く。"""
    lines = G.report_lines(table, "x", paths=20_000)
    rows = [x for x in lines if x.startswith(("| P1 ", "| J14 ", "| S-E1s "))]
    for row, key in zip(rows, ("J7", "wide:W3", "E1"), strict=True):
        assert f"{table.loc[key, 'まとまり']}（{key}）" in row


def test_only_the_tests_that_are_too_short_get_the_soft_words(table, monkeypatch):
    """3.4: 「10 回に 8 回通るのに要る強さ」が、いちばん近い過去の見えた強さより大きい検証だけに、「長さが足りないだけかもしれない」と添える。"""
    rows, total = G.power(table, G.yardsticks(table)["もとの形"]["prior"], paths=2_000)
    fresh = [r for r in rows if not r["range"]]
    for n, r in enumerate(fresh):
        r["seen"] = r["most"] + (0.1 if n % 2 else -0.1)
    failed = next(x for x in G._chapter2(rows, total) if x.startswith("- 通らなかったら"))
    named = failed.split("ほかの 6 つのうち ")[1].split(" は、")[0].split("・")
    assert named == [r["key"] for r in fresh[::2]] and "長さが足りないだけかもしれず" in failed
    for r in fresh:
        r["seen"] = r["most"] + 0.1
    assert "長さが足りない" not in next(x for x in G._chapter2(rows, total) if x.startswith("- 通らなかったら"))


def test_how_the_kept_share_is_read():
    """2.5: 0.2 を超えて違えば「決めきれない」。近くても「決まった」とは言わない。0 の近くなら「ほぼ全部、運」。"""
    near, far, luck = ("\n".join(G.share_notes(x)) for x in ([0.5, 0.6, 0.45, 0.62], [0.5, 0.6, 0.35, 0.62], [0.1, 0.05, 0.02, 0.12]))
    assert "決めきれない" in "\n".join(G.share_notes([0.50, 0.45, 0.40, 0.29])) and "決めきれない" not in "\n".join(G.share_notes([0.50, 0.45, 0.40, 0.31]))
    assert "決めきれない" not in near and "決まったという意味ではない" in near
    assert "決めきれない" in far and "35〜62%" in far
    assert "ほぼ全部、運だった見込み" in luck and "ほぼ全部" not in near + far


# --------------------------------------------------------------------------- 全部作った表と、作った一覧（年数はどれも 16 年。強さ ＝ t 値 ÷ 4）
MADE = """記号,まとまり,文書,行,確かめたこと,数え方,t値（全期間）,t値（後半）,シャープ（全期間）,0を超える確率（%）,年数,物差しに入れない理由,判定の言葉
J7,あ,a,1,x,y,8.0,6.0,,,16.0,,x
E1,い,a,1,x,y,2.0,1.5,,,16.0,,x
short:M2,い,a,1,x,y,2.4,1.5,,,16.0,,x
CY-carry,う,a,1,x,y,1.2,0.5,,,16.0,,x
wide:W3,う,a,1,x,y,-1.0,-0.5,,,16.0,,x
M2b,い,a,1,x,y,1.9,1.5,,,16.0,同じデータの、良かった結果を見た後に作った形,x
CR-C2-GMO,え,a,1,x,y,2.8,,,,16.0,何通りも試して、良かったものを選んだ後の数字,x
弱い束,え,a,1,x,y,1.0,,,,16.0,何通りも試して、良かったものを選んだ後の数字,x
大きさの話,お,a,1,x,y,5.0,4.0,,,16.0,儲けの検証ではない,x
"""


@pytest.fixture()
def made(tmp_path, monkeypatch):
    ten = (10.0, 10.0)
    monkeypatch.setattr(G, "WAITING", (G.Waiting("あ", "強い過去", 60, 60, ten, "J7"), G.Waiting("い", "弱い過去", 60, 60, ten, "wide:W3"),
                                       G.Waiting("う", "前半がまっさら", 100, 120, ten, "E1", (None, 1.8))))
    monkeypatch.setattr(G, "OVERNIGHT", 0.6)
    monkeypatch.setattr(G, "REVIEW", (0.3, 0.6))
    monkeypatch.setattr(G, "CLEAN", {})
    monkeypatch.setattr(G, "BEFORE_COST", {"M2 の帳": ("short:M2", 0.5, True), "E1 の帳": ("E1", 0.25, False)})
    p = tmp_path / "made.csv"
    p.write_text(MADE, encoding="utf-8")
    return G.past(p)


@pytest.fixture()
def prior(made):
    return G.yardsticks(made)["もとの形"]["prior"]


def test_the_group_votes_reach_the_fourth_yardstick(made, prior):
    use = made[made["使う"]]
    fourth = G.yardsticks(made)["㋒ 似た検証は、まとまりごとに 1 票"]["prior"]
    assert np.allclose(fourth, G.fit(use["強さ"], use["年数"], G.votes(use["まとまり"]))) and not np.allclose(fourth, prior)


def test_the_nine_ways_use_the_discounted_strength_for_a_fresh_half(made, prior):
    r = G.power(made, prior, paths=2_000)[0]
    def nine(truth):
        x = [G.second_look(100, 120, None, 1.8, truth=truth, same=a, drop=b, paths=2_000) for a in (0.95, 0.9, 0.8) for b in (0.0, 0.15, 0.30)]
        return min(x), max(x)
    assert r[2]["cut"] < r[2]["seen"] and r[2]["range"] == nine(r[2]["cut"]) and r[2]["zero"] == nine(0.0)
    assert G.pass_share(60, 60, r[0]["half"]) == pytest.approx(0.5, abs=0.002) and G.pass_share(60, 60, r[0]["most"]) == pytest.approx(0.8, abs=0.002)


def test_the_nights_and_the_crypto_days_use_their_own_length_of_a_year(made, prior):
    r = {x["name"]: x["seen"][0] for x in G.forward(made, prior, paths=20_000)[0] if x["seen"]}
    assert r["夜だけ持つ J2"] == pytest.approx(1 - G.phi(1.0 - 0.6 * np.sqrt(250 / 245)), abs=0.02)      # 強さ 0.6 が、250 夜（1 年は 245 夜）で t 値 1.0 に届く割合
    assert r["暗号資産 BTC・ETH"] == pytest.approx(G.phi(2.8 / 4 * np.sqrt(250 / 365)), abs=0.01)         # 250 日は 0.68 年


def test_the_ledgers_add_the_cost_back(made, prior):
    m2, e1 = G.ledgers(made, prior, paths=200)
    assert (m2["seen_strength"], e1["seen_strength"]) == pytest.approx((2.4 / 4 + 0.5, 2.0 / 4 + 0.25)) and (m2["watch"], e1["watch"]) == (True, False)
    assert e1["cut_strength"] == pytest.approx(G.discount(prior, [0.5], [16.0])[0] + 0.25) and e1["none_strength"] == 0.25


def test_the_report_leaves_out_what_is_not_about_gains_and_shows_the_first_read_first(made):
    lines = G.report_lines(made, "x", paths=2_000)
    assert any("（CR-C2-GMO）: 見えた強さ" in t for t in lines) and not any("大きさの話" in t for t in lines)           # 並べるのは、良く見えた、儲けの検証だけ
    rest = [t for t in lines if "弱い束" in t]                                       # 出さなかった「選んだ後の数字」は、数と記号だけを書く（黙って落とさない）
    assert len(rest) == 1 and "ほかに 1 行" in rest[0] and "+" not in rest[0] and "CR-C2-GMO" not in rest[0]
    ratio = (lambda r: r["cut"][0] / r["none"][0])(G.forward(made, G.yardsticks(made)["もとの形"]["prior"], paths=2_000)[0][0])
    assert f"- 手で買う形（m2_manual）: {G._p(G.after(0.5, ratio))}／{G._p(G.after(0.2, ratio))}" in lines      # 出た後の見込みは、割り引いた強さで
    first, anywhere = (float(x) for x in next(t for t in lines if t.startswith("| 決算をまたぐ J7 |")).split("|")[3].replace("%", "").split("／"))
    assert first < anywhere                                                         # 初めの読み／どこかの読み、の順


# --------------------------------------------------------------------------- 式と、決めた数
def test_a_second_look_turns_yearly_strengths_into_t_values():
    """強さ（年）の下がり方は、t 値では √年数 倍（1 章）。前半・後半とも 10 年。"""
    def look(later, full=5.0, same=1.0, drop=0.2, truth=0.0):
        return G.second_look(120, 120, full, later, truth=truth, same=same, drop=drop)

    edge = 1.65 + 0.2 * np.sqrt(10)                                                 # 強さが年 0.2 下がって、ちょうど線に届く、元の後半の t 値（2.28）
    assert look(edge + 0.01) == 1.0 and look(edge - 0.01) == 0.0
    # まっさらな前半の t 値は、本当の強さ 0.5 × √10 のまわりに、散らばり 1。後半が 2.0 なら、前半に要るのは 1.65√2 − 2.0
    assert look(2.0, full=None, drop=0.0, truth=0.5) == pytest.approx(G.phi(0.5 * np.sqrt(10) - (1.65 * np.sqrt(2) - 2.0)), abs=0.004)
    # 相関 0.9 なら、元の 0.9 倍 ＋ 本当の強さ（年 0.5 → 10 年で 0.5√10）の 0.1 倍 のまわりに、散らばり √(1 − 0.81)
    assert look(1.45, same=0.9, drop=0.0, truth=0.5) == pytest.approx(1 - G.phi((1.65 - 0.9 * 1.45 - 0.1 * 0.5 * np.sqrt(10)) / np.sqrt(0.19)), abs=0.004)
    assert look(2.6, full=1.7, drop=0.0) == 0.0                                     # 全期間 1.7・後半 2.6 なら、前半は 1.7√2 − 2.6 でマイナス
    assert look(5.0, full=4.0, drop=0.0) == 1.0 and look(5.0, full=4.0, drop=0.3) == 0.0                  # 前半（4√2 − 5 ＝ 0.66）も、同じだけ下がる（−0.95）


def test_a_second_look_uses_the_length_of_each_half():
    """前半 5 年・後半 20 年。強さが年 0.2 下がるとき、t 値の下がり方は、前半で 0.2√5、後半で 0.2√20。"""
    def look(first, later):
        full = (first * np.sqrt(60) + later * np.sqrt(240)) / np.sqrt(300)
        return G.second_look(60, 240, full, later, truth=0.0, same=1.0, drop=0.2)

    line, zero = 1.65 + 0.2 * np.sqrt(20), 0.2 * np.sqrt(5)
    assert look(5.0, line + 0.01) == 1.0 and look(5.0, line - 0.01) == 0.0                                 # 後半だけの線
    assert look(zero + 0.01, 5.0) == 1.0 and look(zero - 0.01, 5.0) == 0.0                                 # 前半もプラス


def test_a_losing_first_half_never_passes():
    # 前半が半年・後半が 20 年なら、後半と全期間の線はほぼ必ず超えるので、通る割合は「前半がプラス」の割合になる
    assert G.pass_share(6, 240, 1.2) == pytest.approx(G.phi(1.2 * np.sqrt(0.5)), abs=0.004)


def test_the_low_and_the_high_number_are_both_shown():
    assert (G._many((0.13, 1.58)), G._many((0.31, 0.33))) == ("0.1〜1.6", "0.3") and (G._to((0.004, 0.37)), G._to((0.3, 0.3))) == ("0.4%〜37%", "30%")


def test_the_lists_and_the_numbers_are_the_ones_in_the_document():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[1] / "docs/reading_aids.md").read_text(encoding="utf-8")
    written = doc.split("（除くまとまり: ")[1].split("）")[0]                        # ㋐ で除くまとまりの、全部
    assert "・".join(G.NOT_STOCKS).replace("（", "〈").replace("）", "〉") == written
    assert all(x in doc for x in (G.PICKED, G.AFTER, G.MISSING))
    assert G.SAME == (0.95, 0.9, 0.8) and G.DROP == (0.0, 0.15, 0.30) and "相関 0.95・0.9・0.8 の 3 通り、強さの下がり方は 0・0.15・0.30 の 3 通り" in doc
    assert "M2 は年 3.7% ÷ 6.1% ＝ 0.6、E1 は年 2.2% ÷ 6.7% ＝ 0.33" in doc
    assert G.BEFORE_COST == {"M2 の帳": ("short:M2", 3.7 / 6.1, True), "E1 の帳": ("E1", 2.2 / 6.7, False)}
    assert G.WIDTHS == (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2) and "（幅はどちらも 0.02・0.05・0.1・0.2・0.4・0.8・1.6・3.2）" in doc and G.ROUNDS == 400 and "400 回くり返して" in doc
    assert (G.T_MIN, G.PATHS, G.BUNDLE, G.REVIEW, G.CLEAN) == (1.65, 200_000, (0.5, 1.0), (0.50, 0.64), {"E1": 2.04})
    assert (G.UNSURE, G.AS_NOTHING) == (("P1", "P2", "P3"), "S-J7") and G.OVERNIGHT == pytest.approx(-0.24, abs=0.005) and G.CRYPTO_YEAR == pytest.approx(0.685, abs=0.001)


def test_the_times_of_reading_and_the_nearest_results_are_the_written_ones():
    assert G.YEARS == (12, 24, 36) and (G.NIGHTS, G.NIGHTS_A_YEAR) == ((250, 500, 750), 245)      # 4.1 の「読む時点」
    assert {w.key: w.near for w in G.WAITING} == {"P1": "J7", "P2": "J7", "P3": "J7", "J14": "wide:W3", "S-M2": "short:M2", "S-F1": "F1", "S-E1": "E1", "S-J7": "J7",
                                                  "S-M2b": "M2b", "S-E1s": "E1"}      # 3.1 の表の「いちばん近い過去の結果」
    assert {w.key: w.again for w in G.WAITING if w.again} == {"S-M2": (2.47, 1.41), "S-F1": (1.95, 0.81), "S-E1": (None, 2.04), "S-M2b": (2.11, 1.62)}
