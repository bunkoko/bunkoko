"""30 の手がかりの重みを機械に学ばせる番号（39）の試験（docs/jquants_added.md 2.5）。作った市場だけを使う。"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import learn as L
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2008-05-07", "2015-03-31")
N = 125
CODES = [M.code(i) for i in range(N)]
UP = np.arange(N, dtype=float)
NUMBERS = dict(cap=2e9, eq=1e9, f_np=1e8, np=8e7, f_sales=5e9, sales=4e9, div_yield=0.02, f_op=2e8, op=1.5e8, debt=3e9, ta=4e9, year_ta=3.8e9, year_eq=9e8,
               cfo=1.2e8, f_div=20, f_eps=50, g_ta=0.1, g_shares=0.01)


def walk(seed: int = 5, drift=0.0):
    """会社ごとに、でたらめに動く値段（始値と終値）。"""
    rng = np.random.default_rng(seed)
    night, day = rng.normal(0, 0.004, (2, len(INDEX), N))
    move = (1 + night) * (1 + day + drift)
    close = 1000 * np.cumprod(move, axis=0)
    frame = lambda x: pd.DataFrame(x, index=INDEX, columns=CODES)
    return frame(close / (1 + day + drift)), frame(close)


def named(w, s: int) -> dict[str, np.ndarray]:
    return dict(zip(L.INPUTS, L.inputs(w, s), strict=True))


# --------------------------------------------------------------------------- 30 個の入力
def test_the_inputs_from_company_figures():
    raw_open, raw = walk()
    docs = [doc("2009-05-08", "FY", "2009-03-31", code=M.code(1), NxFDivAnn=20, NxFNp=100), doc("2009-06-10", "div", "2010-03-31", code=M.code(1), FDivAnn=25),
            doc("2009-06-11", "earn", "2010-03-31", code=M.code(1), FNP=110), doc("2009-05-08", "FY", "2009-03-31", code=M.code(2), NxFDivAnn=0),
            doc("2009-06-10", "div", "2010-03-31", code=M.code(2), FDivAnn=3)]
    w = M.world_of(raw_open, raw, docs=docs)
    s = w.last("2009-06")
    M.known(w, s, **NUMBERS)
    x = named(w, s)
    assert len(L.INPUTS) == 30 == len(set(L.INPUTS))
    want = {"純資産 ÷ 時価総額": 0.5, "予想の純利益 ÷ 時価総額": 0.05, "終わった期の純利益 ÷ 時価総額": 0.04, "予想の売上 ÷ 時価総額": 2.5, "予想の配当 ÷ 株価": 0.02,
            "予想の営業利益 ÷（時価総額 ＋ 負債）": 0.04, "予想の営業利益 ÷ 総資産": 0.05, "終わった期の純利益 ÷ 純資産": 8 / 90, "営業の現金の流れ ÷ 総資産": 12 / 380,
            "（純利益 − 営業の現金の流れ）÷ 総資産": -4 / 380, "純資産 ÷ 総資産": 0.25, "予想の配当 ÷ 予想の 1 株利益": 0.4, "予想の純利益の、前の期からの伸び": 0.25,
            "予想の売上の、前の期からの伸び": 0.25, "総資産の 1 年の伸び": 0.1, "株の数の 1 年の伸び": 0.01, "時価総額": 2e9}
    for name, value in want.items():
        assert x[name] == pytest.approx(np.full(N, value)), name
    assert x["3 か月の、純利益の予想の変化率"][:3] == pytest.approx([0, 0.1, 0])
    assert x["3 か月の、配当の予想の変化率"][:4] == pytest.approx([0, 0.25, 1.0, 0])      # 0 円からは ＋100%


def test_an_empty_operating_forecast_is_replaced_by_the_last_result():
    w = M.world_of(*walk())
    s = w.last("2009-06")
    M.known(w, s, **NUMBERS | {"f_op": np.nan, "f_eps": -5, "f_np": -8e7, "np": -4e7})
    x = named(w, s)
    assert x["予想の営業利益 ÷ 総資産"][0] == pytest.approx(1.5 / 40) and np.isnan(x["予想の配当 ÷ 予想の 1 株利益"]).all()
    assert x["予想の純利益の、前の期からの伸び"][0] == -1.0                         # 赤字が 2 倍: −100%


def test_the_inputs_from_prices_match_a_plain_calculation():
    raw_open, raw = walk()
    value = pd.DataFrame(np.random.default_rng(1).uniform(5e7, 5e8, raw.shape), index=INDEX, columns=CODES)
    w = M.world_of(raw_open, raw, value=value)
    s = w.last("2010-06")
    M.known(w, s, **NUMBERS)
    x, day = named(w, s), raw / raw_open - 1
    night, move = raw_open / raw.shift(1) - 1, raw / raw.shift(1) - 1
    want = {f"この {k} 営業日の値動き": raw.iloc[s] / raw.iloc[s - k] - 1 for k in (5, 20, 60)}
    want |= {"245〜20 営業日前の値動き": raw.iloc[s - 20] / raw.iloc[s - 245] - 1, "1 年の高値への近さ": raw.iloc[s] / raw.iloc[s - 244:s + 1].max(),
             "20 営業日の、昼の間の分": day.iloc[s - 19:s + 1].sum(), "20 営業日の、夜の間の分": night.iloc[s - 19:s + 1].sum(),
             "1 年のふれ": move.iloc[s - 244:s + 1].std(), "60 営業日のふれ": move.iloc[s - 59:s + 1].std(),
             "60 営業日の売買代金 ÷ 時価総額": value.iloc[s - 59:s + 1].sum() / 2e9, "20 営業日 ÷ 120 営業日の売買代金": value.iloc[s - 19:s + 1].sum() / value.iloc[s - 119:s + 1].sum()}
    for name, expected in want.items():
        assert x[name] == pytest.approx(expected.to_numpy(), rel=1e-5), name


def test_the_peers_have_twenty_of_the_thirty():
    w = M.world_of(*walk())
    s = w.last("2010-06")
    gap = lambda i, x: np.where(UP == i, np.nan, x)
    figures = {k: gap(0, v) for k, v in NUMBERS.items()}                             # 0 は、値動きのほうの 10 個と、予想の変化の 2 個だけ
    empty = ("np", "f_sales", "div_yield", "f_op", "op", "cfo")                      # 4 ＋ 2 ＋ 1 ＋ 2 ＋ 0 ＋ 1 ＝ 10 個が空になる
    for i, names in {1: (*empty, "g_ta"), 2: empty}.items():
        figures |= {k: np.where(UP == i, np.nan, figures[k]) for k in names}
    M.known(w, s, **figures)
    pool, x = L.prepared(w, s)
    have = np.isfinite(L.inputs(w, s)).sum(axis=0)
    assert have[:4].tolist() == [12, 19, 20, 30]
    assert np.flatnonzero(~pool).tolist() == [0, 1] and x.shape == (N - 2, 30)
    assert x[0][L.INPUTS.index("予想の売上 ÷ 時価総額")] == 0.5 and 0 < x.min() and x.max() < 1       # 空は、まん中


def test_a_rounding_after_a_merger_of_shares_is_no_change_and_changes_stop_at_double():
    raw_open, raw = M.flat(INDEX, CODES), M.flat(INDEX, CODES)
    factor = M.flat(INDEX, CODES, 1.0)
    for i in (0, 1):                                                                 # 5 株を 1 株に
        factor.loc["2009-09-28", M.code(i)] = 5.0
    docs = [doc("2009-05-08", "FY", "2009-03-31", code=M.code(i), NxFDivAnn=20.4, NxFDivFY=20.4) for i in range(5)]
    docs += [doc("2009-08-07", "div", "2010-03-31", code=M.code(i), FDivAnn=x, FDivFY=x) for i, x in enumerate((100, 90, 20, 100, 0))]
    w = M.world_of(raw_open, raw, factor=factor, docs=docs)
    s = w.last("2009-08")
    M.known(w, s, **NUMBERS)
    got = named(w, s)["3 か月の、配当の予想の変化率"]
    assert got[:6] == pytest.approx([0, 18 / 20.4 - 1, 20 / 20.4 - 1, 1.0, -1.0, 0])      # 100 ÷ 5 ＝ 20 は、丸めの違い（数え方を戻したときだけ）


def test_the_turnover_of_a_company_listed_for_less_than_the_window_is_empty():
    raw_open, raw = walk()
    s = INDEX.get_loc("2010-06-30")
    for i, days in ((1, 119), (2, 120)):                                             # 上場から 119 日目・120 日目
        raw.iloc[:s - days + 1, i] = raw_open.iloc[:s - days + 1, i] = np.nan
    w = M.world_of(raw_open, raw)
    M.known(w, s, **NUMBERS)
    assert np.isfinite(named(w, s)["20 営業日 ÷ 120 営業日の売買代金"][:4]).tolist() == [True, False, True, True]


def test_the_short_windows_need_most_of_their_days():
    raw_open, raw = walk()
    s = INDEX.get_loc("2010-06-30")
    raw_open.iloc[s - 19:s - 14, 1] = np.nan                                         # 夜の分が 15 日ぶん
    raw_open.iloc[s - 19:s - 13, 2] = np.nan                                         # 14 日ぶん
    for i, gap in ((3, 10), (4, 11)):                                                # 値段の無い日が 10・11 日 → ふれに使う値動きは 50・49 個
        raw.iloc[s - 40:s - 40 + gap, i] = raw_open.iloc[s - 40:s - 40 + gap, i] = np.nan
    w = M.world_of(raw_open, raw)
    M.known(w, s, **NUMBERS)
    x = named(w, s)
    assert np.isfinite(x["20 営業日の、夜の間の分"][:3]).tolist() == [True, True, False]
    assert np.isfinite(x["60 営業日のふれ"][:5]).tolist() == [True, True, True, True, False]


# --------------------------------------------------------------------------- 学ぶ月と答え
def test_each_january_learns_from_picks_up_to_the_november_before():
    w = M.world_of(*walk())
    first, second = L.lessons(w, w.last("2014-01")), L.lessons(w, w.last("2015-01"))
    months = lambda rows: [f"{INDEX[s]:%Y-%m}" for s in rows]
    assert months(first)[0] == "2009-06" and months(first)[-1] == "2013-11" and len(first) == 54
    assert months(second)[-1] == "2014-11" and len(second) == 66
    assert max(w.first(int(w.month[s]) + 2) for s in first) <= w.last("2014-01")     # 答えが出そろっている


def test_the_answers_know_only_the_dividends_told_by_that_january():
    docs = [doc("2013-02-08", "FY", "2012-12-31", code=M.code(0), NxFDivAnn=20, NxFDivFY=20), doc("2013-11-08", "3Q", "2013-12-31", code=M.code(0), FDivAnn=30, FDivFY=30),
            doc("2014-02-07", "FY", "2013-12-31", code=M.code(0), DivAnn=50, DivFY=50)]
    flat = M.flat(INDEX, CODES)
    w = M.world_of(flat, flat, docs=docs)
    s = w.last("2013-11")
    assert L.answers(w, w.last("2014-01"), [s])[0][:2] == pytest.approx([0.03, 0.0])
    assert L.answers(w, w.last("2015-01"), [s])[0][:2] == pytest.approx([0.05, 0.0])
    b = w.first("2013-12")
    assert w.prices.grow[w.first("2014-01"), 0] / w.prices.grow[b, 0] - 1 == pytest.approx(0.05)     # 儲けを数えるほうは、実績の金額


# --------------------------------------------------------------------------- 選び方
def test_a_new_lesson_is_used_from_each_january(monkeypatch):
    w, rows = M.world_of(*walk()), []
    for s in w.ends("2009-06"):
        M.known(w, s, **NUMBERS | {"eq": 1e9 + UP * 1e7})

    def fake(x, y):
        rows.append(len(x))
        sign = 1 if len(rows) == 1 else -1                                           # 2 回目に学んだ後は、反対の向き
        return [SimpleNamespace(predict=lambda x: sign * x[:, 0])] * 2
    monkeypatch.setattr(L, "fit", fake)
    plan = L.jm39(w)
    names = {f"{INDEX[g.b]:%Y-%m}": g.pool[g.pick].tolist() for g in plan.groups}
    assert rows == [54 * N, 66 * N]
    assert names["2014-02"] == names["2015-01"] == list(range(100, 125)) and names["2015-02"] == list(range(25))


def test_the_machine_finds_a_mark_that_worked_and_keeps_companies_above_the_line():
    raw_open, raw = walk(drift=(UP - 62) / 62 * 0.0008)                              # 番号の大きい会社ほど、よく上がる
    w = M.world_of(raw_open, raw)
    for s in w.ends("2009-06"):
        M.known(w, s, **NUMBERS | {"eq": 1e9 + UP * 1e7})                            # 純資産の多さが、その目印
    plan = L.jm39(w)
    assert [f"{INDEX[g.b]:%Y-%m-%d}" for g in plan.groups][:2] == ["2014-02-03", "2014-03-03"] and len(plan.groups) == 14
    assert np.mean([np.mean(g.pool[g.pick] >= 75) for g in plan.groups]) > 0.9 and all(g.pick.sum() == 25 for g in plan.groups)
    a, b = (set(g.pool[g.pick]) for g in plan.groups[:2])
    assert len(a & b) >= 15 and plan.form.keep and plan.form.slots == 1
    got = plan.notes.got["純資産 ÷ 時価総額"]
    assert got[2014] == [N * 12, N * 12] and set(L.INPUTS) == set(plan.notes.got)
