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
    mean, _ = G.discount(G.fit(seen, years), np.array([0.6]), np.array([16.0]))
    assert abs(mean[0]) < 0.1                                     # 見えた 0.6 は、ほぼ全部、偶然


def test_when_the_true_spread_is_wide_little_is_discounted():
    _, seen, years = world(np.random.default_rng(2), 1.0)
    mean, above = G.discount(G.fit(seen, years), np.array([1.5]), np.array([16.0]))
    assert mean[0] == pytest.approx(1.5 * 1 / (1 + 1 / 16), abs=0.06) and above[0] > 0.99      # 残る割合 ＝ 1 ÷ (1 ＋ 1/16)


def test_discounted_values_match_the_truth_on_average_for_what_looked_good():
    rng = np.random.default_rng(3)
    true, seen, years = world(rng, 0.25, n=4000)
    mean, above = G.discount(G.fit(seen, years), seen, years)
    good = seen * np.sqrt(years) >= 1.65
    assert seen[good].mean() > true[good].mean() + 0.12           # 良く見えたものは、本当より大きく見えている
    assert mean[good].mean() == pytest.approx(true[good].mean(), abs=0.02)
    assert above[good].mean() == pytest.approx((true[good] > 0).mean(), abs=0.03)


def test_one_huge_loser_does_not_change_how_the_others_are_read():
    rng = np.random.default_rng(4)
    _, seen, years = world(rng, 0.2, n=80)
    a, _ = G.discount(G.fit(seen, years), np.array([0.6]), np.array([16.0]))
    b, _ = G.discount(G.fit(np.append(seen, -4.1), np.append(years, 33.8)), np.array([0.6]), np.array([16.0]))
    assert b[0] == pytest.approx(a[0], abs=0.03)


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
    near = G.second_look(96, 107, t_full=2.47, t_later=1.41, same=0.9, drop=0.0)
    lower = G.second_look(96, 107, t_full=2.47, t_later=1.41, same=0.9, drop=0.2)
    fixed = G.second_look(96, 107, t_full=2.47, t_later=1.41, same=1.0, drop=0.0)
    assert fixed == 0.0 and 0.2 < near < 0.4 and lower < near
    assert G.second_look(96, 107, t_full=2.47, t_later=2.0, same=1.0, drop=0.0) == 1.0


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
    same = G.fit(seen, years, votes=[1, 1, 1, 1, 1])
    assert same == G.fit(seen, years)                                              # 全部 1 票なら、付けないのと同じ
    twice = G.fit(seen + seen[:2], years + years[:2])                              # 同じものが 2 つずつあるのと、2 票とは、同じ
    votes = G.fit(seen, years, votes=[2, 2, 1, 1, 1])
    assert votes.middle == twice.middle and np.allclose(votes.weights, twice.weights, atol=1e-9)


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


def test_the_yardsticks_are_the_four_written_ones(table):
    y = G.yardsticks(table)
    assert list(y) == ["もとの形", "㋐ 株と開示の検証だけ", "㋑ 数字の残っていない行を「強さ 0」として足す", "㋒ 似た検証は、まとまりごとに 1 票"]
    base, stocks, zeros, groups = y.values()
    assert (base["rows"], stocks["rows"], zeros["rows"], groups["rows"]) == (9, 7, 10, 9)                 # ㋐ は原油と 2 つの商品の差を除く。㋑ は年数の分かる LL-A2 だけ足す
    assert base["good"] == 5 and stocks["good"] == 4                                                       # t 値 1.65 以上: M2・F1・E1・J7・CY-carry
    for v in y.values():
        assert v["seen"] > v["left"] and v["share"] == pytest.approx(v["left"] / v["seen"])


def test_the_waiting_tests_are_written_as_in_the_documents():
    n = {w.key: (w.first, w.later) for w in G.WAITING}
    assert n == {"P1": (42, 42), "P2": (54, 55), "P3": (59, 59), "J14": (59, 60), "S-M2": (96, 107), "S-F1": (96, 107), "S-E1": (99, 122), "S-J7": (110, 111),
                 "S-M2b": (96, 107), "S-E1s": (110, 110)}
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs/reading_aids.md").read_text(encoding="utf-8")
    for w in G.WAITING:
        row = next(t for t in doc.splitlines() if t.startswith(f"| {w.key} ") and "／" in t)
        assert f"| {w.first}／{w.later} |" in row, w.key
    real = G.past(root / "docs/team_20261222/past_results.csv")                                            # 元の t 値が、材料の表と同じか（計算はしない）
    for w in G.WAITING:
        assert w.near in real.index
        if w.again and w.again[0] is not None:
            assert (real.loc[w.near, "t値（全期間）"], real.loc[w.near, "t値（後半）"]) == w.again


def test_a_second_look_with_a_fresh_first_half():
    # S-E1: 後半は元の期間（元の t 値のそば）、前半はまっさら（強さが本当なら、t 値は 強さ × √年数 のまわり、散らばり 1）
    same = G.second_look(99, 122, t_full=None, t_later=2.04, same=1.0, drop=0.0, fresh=0.0)
    need = (1.65 * np.sqrt(221) - 2.04 * np.sqrt(122)) / np.sqrt(99)                                        # 前半に要る t 値（プラスでもあること）
    assert same == pytest.approx(1 - G.phi(max(need, 0.0)), abs=0.004)
    assert G.second_look(99, 122, t_full=None, t_later=2.04, same=1.0, drop=0.0, fresh=0.6) > same


def test_the_power_table(table):
    rows, total = G.power(table, G.yardsticks(table)["もとの形"]["prior"], paths=20_000)
    r = {x["key"]: x for x in rows}
    assert len(rows) == 10 and all(0.01 < x["none"] < 0.03 for x in rows)
    assert r["P1"]["half"] > r["S-E1"]["half"] and r["P1"]["most"] > r["P1"]["half"]                       # 短いほど、強くないと見分けられない
    assert r["P1"]["seen"] == pytest.approx(3.66 / np.sqrt(17.1)) and 0 < r["P1"]["cut"] < r["P1"]["seen"]
    assert r["P1"]["if_cut"] < r["P1"]["if_seen"] and r["J14"]["if_seen"] < 0.02
    lo, hi = r["S-M2"]["range"]
    assert lo < hi and r["S-M2"]["if_seen"] is None and r["P1"]["range"] is None
    assert total[0] == pytest.approx(sum(x["range"][0] if x["range"] else x["none"] if x["key"] == "S-J7" else x["if_cut"] for x in rows))
    assert total[0] < total[1]


def test_the_forward_table(table):
    rows, chance = G.forward(table, G.yardsticks(table)["もとの形"]["prior"], paths=20_000)
    r = {x["name"]: x for x in rows}
    assert len(rows) == 8
    nothing = [x["none"] for x in rows]
    assert r["暗号資産 BTC・ETH"]["none"] == (0.37, 0.37) and r["ニュースの急増（geo_vol）"]["none"] == (0.10, 0.10) and r["株の台帳の 120 日の見直し"]["none"] == (0.34, 0.34)
    assert r["手で買う形（m2_manual）"]["none"][0] == pytest.approx(0.169, abs=0.01)
    assert chance["first"]["mean"] == pytest.approx(sum(a for a, _ in nothing)) and chance["any"]["mean"] == pytest.approx(sum(b for _, b in nothing))
    assert r["夜だけ持つ J2"]["cut_strength"] < 0 and r["束ねた記録 B2"]["cut_strength"] == 0.5
    assert r["決算をまたぐ J7"]["times"] == pytest.approx(r["決算をまたぐ J7"]["cut"][0] / r["決算をまたぐ J7"]["none"][0])


def test_the_reading_report(table):
    text = "\n".join(G.report_lines(table, "2026-12-23 10:00", paths=20_000))
    for must in ("判定はしない", "ここから良いものを選んで、束ねたり、お金を入れたりしない", "## 1. ", "## 2. ", "## 3. ", "「効き目が無い」とは言えない", "10 個のうち", "閉じる割合", "選んだ分は引けていない"):
        assert must in text, must
    assert "nan" not in text and "None" not in text and "使えそう" not in text.replace("「使えそう」", "")
    assert text.count("| S-") == 6 and "9 通り" in text
