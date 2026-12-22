"""オプションの指数は、次の週の値動きの大きさの予想に足しになるか（cfdbot/optvol.py。docs/option_vol.md）。作った数字だけ。期待する数字は手で出したもの。"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot import optvol as V


# --------------------------------------------------------------------------- 日足と指数を読む（2.2）
def csv(path, rows, head="date,open,high,low,close,volume,tz"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(head + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_a_day_with_a_close_below_zero_is_dropped_and_a_low_below_zero_is_filled(tmp_path):
    """WTI の 2020-04-20（終値 −37 ドル）と、次の日（安値だけマイナス）の形。cfdbot/context.py の yahoo_csv_frame と同じ扱い。"""
    f = csv(tmp_path / "w.csv", ["2020-04-17,19,20,17,18,1,America/New_York", "2020-04-20,17,18,-40,-37,1,America/New_York",
                                 "2020-04-21,-14,12,-16,11,1,America/New_York", "2020-04-22,11,14,10,13,1,America/New_York"])
    b = V.read_bars(f)
    assert list(b.index) == [pd.Timestamp("2020-04-17"), pd.Timestamp("2020-04-21"), pd.Timestamp("2020-04-22")]
    d = V.days(b)
    assert d["range"].iloc[0] == pytest.approx(np.log(18 / 11))                     # 高値 12 と前の終値 18 の高いほう ÷ 安値（終値 11 で埋めた）と 18 の低いほう
    assert d["range"].iloc[1] == pytest.approx(np.log(14 / 10))
    assert d["change"].tolist() == pytest.approx([np.log(11 / 18), np.log(13 / 11)])


def test_the_range_reaches_to_the_close_of_the_day_before(tmp_path):
    f = csv(tmp_path / "g.csv", ["2021-01-04,100,101,99,100,1,x", "2021-01-05,105,106,104,105,1,x", "2021-01-06,95,96,94,95,1,x"])
    d = V.days(V.read_bars(f))
    assert d["range"].tolist() == pytest.approx([np.log(106 / 100), np.log(105 / 94)])


def test_a_day_without_trading_is_taken_out_of_the_row_of_days(tmp_path):
    f = csv(tmp_path / "g.csv", ["2021-01-04,100,101,99,100,1,x", "2021-01-05,100,100,100,100,0,x", "2021-01-06,100.04,100.04,100,100.04,0,x",
                                 "2021-01-07,100,100.06,100,100.04,1,x"])
    d = V.days(V.read_bars(f))
    assert list(d.index) == [pd.Timestamp("2021-01-07")]                            # 0% と 0.04% の日は使わない。0.06% は使う
    assert d.attrs["dropped"] == [pd.Timestamp("2021-01-05"), pd.Timestamp("2021-01-06")]


def test_the_move_after_a_day_without_trading_starts_from_that_day(tmp_path):
    f = csv(tmp_path / "g.csv", ["2021-01-04,100,101,99,100,1,x", "2021-01-05,100,102,99,101,1,x", "2021-01-06,101,101.04,101,101.04,0,x", "2021-01-07,101,103,101,102,1,x"])
    d = V.days(V.read_bars(f))
    assert d["change"].tolist() == pytest.approx([np.log(101 / 100), np.log(102 / 101.04)])      # 1/6 を外した後で、数え直さない


def test_the_index_is_read_with_its_source(tmp_path):
    a = V.read_index(csv(tmp_path / "ovx.csv", ["2008-01-02,30", "2008-01-03,", "2008-01-04,31"], head="date,value"))
    assert a.to_dict() == {pd.Timestamp("2008-01-02"): 30.0, pd.Timestamp("2008-01-04"): 31.0} and a.attrs["via"] == "FRED"
    b = V.read_index(csv(tmp_path / "gvz.csv", ["2008-01-02,30,Yahoo ^GVZ"], head="date,value,via"))
    assert b.attrs["via"] == "Yahoo ^GVZ"


# --------------------------------------------------------------------------- 予想の材料（2.3）
def made(n=400, seed=1, start="2019-01-01"):
    rng = np.random.default_rng(seed)
    day = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"range": np.exp(rng.normal(-4, 0.4, n)), "change": rng.normal(0, 0.01, n)}, index=day)


def test_the_eight_inputs_and_the_constant():
    d = made(100)
    x = V.inputs(d)
    assert x.shape == (100, 9) and np.isnan(x[64]).any() and np.isfinite(x[65]).all()     # 66 日そろってから
    r, c = d["range"].to_numpy(), d["change"].to_numpy()
    k = 80
    mean = lambda a, m: a[k - m + 1:k + 1].mean()                                         # noqa: E731
    small = mean(np.abs(c), 22)
    want = [1.0, np.log(r[k]), np.log(mean(r, 5)), np.log(mean(r, 22)), np.log(mean(r, 66)), np.log(mean(np.abs(c), 5)), np.log(small),
            np.clip(c[k - 4:k + 1].sum() / (small * np.sqrt(5)), -4, 4), np.clip(c[k - 21:k + 1].sum() / (small * np.sqrt(22)), -4, 4)]
    assert x[k] == pytest.approx(want)


def test_the_direction_is_held_within_four():
    d = made(100)
    d.loc[d.index[-1], "change"] = 0.5
    assert V.inputs(d)[-1, 7] == 4.0
    d.loc[d.index[-1], "change"] = -0.5
    assert V.inputs(d)[-1, 7] == -4.0


def test_the_index_of_the_day_itself_is_never_used():
    day = pd.DatetimeIndex(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-13", "2020-01-14"])
    s = pd.Series([20.0, 40.0], index=pd.DatetimeIndex(["2020-01-02", "2020-01-06"]))
    v = V.index_before(day, s)
    assert np.isnan(v[0]) and v[1] == pytest.approx(np.log(20)) and v[2] == pytest.approx(np.log(20))   # 1/6 の値は 1/6 には使わない
    assert v[3] == pytest.approx(np.log(40)) and np.isnan(v[4])                                          # 7 日前まで使う・8 日前は使わない
    same = V.index_before(day, s, same_day=True)
    assert same[0] == pytest.approx(np.log(20)) and same[2] == pytest.approx(np.log(40))


def test_the_target_is_the_mean_range_of_the_five_days_after():
    d = made(20)
    y = V.target(d)
    assert y[3] == pytest.approx(np.log(d["range"].iloc[4:9].mean())) and np.isfinite(y[14]) and np.isnan(y[15:]).all()


# --------------------------------------------------------------------------- 学び方と、外れの比べ方（2.4）
def yearly(n=1500, seed=3, start="2015-01-01"):
    """材料 2 つ（定数と x）と、指数 v、当てるもの y。"""
    rng = np.random.default_rng(seed)
    day = pd.bdate_range(start, periods=n)
    x, v = rng.normal(0, 1, n), rng.normal(0, 1, n)
    y = 2 + 0.5 * x + 0.3 * v
    y[-5:] = np.nan                                                                # 終わりの 5 日は、まだ終わっていない
    return day, np.column_stack([np.ones(n), x]), v, y


def test_the_index_explains_what_the_past_moves_cannot():
    day, x, v, y = yearly()
    e = V.forecast(day, x, v, y)
    assert np.allclose(e["b"], 0, atol=1e-18)                                       # B は、ぴったり当たる
    assert e["a"].mean() == pytest.approx(0.09, abs=0.02)                           # A の外れは 0.3 の 2 乗


def test_it_starts_in_the_year_after_five_hundred_usable_days():
    day, x, v, y = yearly()
    ends = pd.Series(day).shift(-5)
    usable = {year: int((ends < pd.Timestamp(year, 1, 1)).sum()) for year in (2016, 2017, 2018)}
    assert usable[2016] < 500 <= usable[2017]
    assert V.forecast(day, x, v, y).index[0] == day[day.year == 2017][0]
    late = v.copy()
    late[day < "2015-06-01"] = np.nan                                               # 指数の始まりが遅ければ、その分だけ遅い
    assert V.forecast(day, x, late, y).index[0].year == 2018


def test_the_year_before_is_learned_only_up_to_the_days_whose_five_days_are_over():
    day, x, v, y = yearly()
    first = int(np.flatnonzero(day.year == 2018)[0])
    same = V.forecast(day, x, v, y).loc["2018"]
    late = y.copy()
    late[first - 5: first] += 50.0                                                  # 終わりの 5 日が 1 月にかかる日は、学ぶのに使わない
    pd.testing.assert_frame_equal(V.forecast(day, x, v, late).loc["2018"], same)
    late[first - 6] += 50.0                                                         # その 1 つ前の日は、5 日とも年の内に終わっているので、使う
    assert (V.forecast(day, x, v, late).loc["2018"] - same).abs().max().max() > 1e-6


def test_both_forecasts_use_the_same_days():
    day, x, v, y = yearly()
    hole = v.copy()
    hole[700:720] = np.nan
    e = V.forecast(day, x, hole, y)
    assert not e.index.isin(day[700:720]).any()
    filled = y.copy()
    filled[700:720] = 99.0                                                          # 指数の無い日の値は、A が学ぶのにも使わない
    pd.testing.assert_frame_equal(V.forecast(day, x, hole, filled), e)


def test_the_months_are_averaged_and_the_last_unfinished_month_is_left_out():
    day = pd.bdate_range("2020-01-01", "2020-04-10")
    e = pd.DataFrame({"a": np.arange(len(day), dtype=float), "b": 1.0}, index=day)
    e = e.iloc[:-5]                                                                 # 4 月 3 日までは「次の 5 日」が終わっている
    m = V.monthly(e, day, 5)
    assert list(m.index) == [pd.Period("2020-01"), pd.Period("2020-02"), pd.Period("2020-03")]
    jan = e.loc["2020-01"]
    assert m.iloc[0] == pytest.approx((jan["a"] - jan["b"]).mean())
    late = pd.bdate_range("2020-01-01", "2020-05-08")                               # 5 月に 5 日以上あれば、4 月は全部終わっている
    e = pd.DataFrame({"a": 2.0, "b": 1.0}, index=late).iloc[:-5]
    assert V.monthly(e, late, 5).index[-1] == pd.Period("2020-04")


# --------------------------------------------------------------------------- 判定（2.5）
def test_the_t_value_is_the_smaller_of_two():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 4.0, 3.0, 2.0, 1.0, 2.0])                # となりと似た動き: つながりを差し引くと小さくなる
    plain = x.mean() / (x.std(ddof=1) / np.sqrt(10))
    e = x - x.mean()
    s = (e @ e + 2 * sum((1 - k / 4) * (e[k:] @ e[:-k]) for k in (1, 2, 3))) / 10
    assert V.t_value(x) == pytest.approx(x.mean() / np.sqrt(s / 9)) and V.t_value(x) < plain
    y = np.array([1.0, -0.5, 1.2, -0.4, 1.1, -0.6, 1.3, -0.2])                      # 上下に行き来する動き: ふつうの t 値のほうが小さい
    assert V.t_value(y) == pytest.approx(y.mean() / (y.std(ddof=1) / np.sqrt(8)))


def test_the_shifts_are_two_hundred_at_even_steps():
    k = V.shifts(4700)
    assert len(k) == 200 and k[0] == 250 and k[-1] == 4450 and set(np.diff(k)) <= {21, 22}


@pytest.mark.parametrize("m1,m2,t2,t,share,word", [
    (0.1, 0.1, 1.65, 1.65, 95.0, "足しになる"), (0.1, 0.1, 1.64, 1.65, 95.0, "まだ判断できない"), (0.1, 0.1, 1.65, 1.64, 95.0, "足しにならない"),
    (0.1, 0.1, 3.0, 3.0, 94.5, "足しにならない"), (-0.1, 0.3, 3.0, 3.0, 99.0, "足しにならない"), (0.1, -0.1, -1.0, 2.0, 99.0, "足しにならない")])
def test_the_words(m1, m2, t2, t, share, word):
    assert V.word(m1, m2, t2, t, share) == word



def test_a_step_on_a_known_day_goes_into_both_forecasts():
    d, s = market(7, info=1.0)
    x = V.inputs(d, step=pd.Timestamp("2019-05-01"))
    assert x.shape[1] == 10 and set(x[d.index < "2019-05-01", 9]) == {0.0} and set(x[d.index >= "2019-05-01", 9]) == {1.0}
    np.testing.assert_array_equal(x[:, :9], V.inputs(d))
    day, y, v = d.index, V.target(d), V.index_before(d.index, s)
    plain, step = V.forecast(day, V.inputs(d), v, y), V.forecast(day, x, v, y)
    pd.testing.assert_frame_equal(plain.loc[:"2019"], step.loc[:"2019"])            # 段差の日がまだ学ぶ日に入っていない間は、無いのと同じ
    low = v.copy()
    low[day >= pd.Timestamp("2019-05-02")] -= 0.2                                   # 指数の高さが、その日から 2 割低くなっても
    after = V.forecast(day, x, low, y).loc["2020":]
    assert after["b"].mean() < V.forecast(day, V.inputs(d), low, y).loc["2020":]["b"].mean()
    assert after["b"].mean() == pytest.approx(step.loc["2020":]["b"].mean(), rel=0.05)   # 段差を入れておけば、外れはほとんど変わらない


def test_only_oil_has_the_step():
    assert V.PRODUCTS["OI-1a"]["step"] == pd.Timestamp("2020-05-01") and V.PRODUCTS["OI-1b"]["step"] is None


def market(seed, info=0.0, n=2600, start="2012-01-02", stale=0.15):
    """作った商品 1 つ: 値動きの大きさがゆっくり変わる。info は、指数が「まだ値動きに出ていない大きさの変化」を知っている割合。"""
    rng = np.random.default_rng(seed)
    day = pd.bdate_range(start, periods=n)
    slow = np.zeros(n)
    news = rng.normal(0, 0.10, n)
    for k in range(1, n):
        slow[k] = 0.98 * slow[k - 1] + news[k]
    size = 0.012 * np.exp(slow)
    change = size * rng.standard_normal(n)
    reach = np.maximum(size * (1 + 0.3 * rng.standard_normal(n)).clip(0.3), 1e-3)
    d = pd.DataFrame({"range": np.abs(change) + reach, "change": change}, index=day)
    known = np.log(d["range"].rolling(10, min_periods=1).mean().to_numpy())        # 過去の値動きから分かる分
    ahead = np.log(0.012) + 0.95 * slow                                            # 本当の大きさ
    value = np.exp(info * ahead + (1 - info) * known + stale * rng.standard_normal(n) * 0.2) * 1600
    return d, pd.Series(value, index=day)


def test_the_registered_numbers():
    """計算の前に決めた数（docs/option_vol.md 2 章・5 章）。変えるときは、文書を先に直す。"""
    assert (V.TRIALS, V.AHEAD, V.MIN_RANGE, V.MAX_AGE, V.FLOOR, V.CLIP, V.WARMUP) == (115, 5, 0.0005, 7, 1e-4, 4.0, 500)
    assert (V.T_MIN, V.SHARE_MIN, V.SHIFTS, V.EDGE, V.LINK, V.MIN_MONTHS, V.FLIPS) == (1.65, 95.0, 200, 250, 3, 60, 10_000)
    assert (V.FEW, V.OLD, V.UNUSED, V.ODD, V.NO_INDEX, V.LEVELS, V.NARROW, V.NARROW_ODD) == (150, 10, 1.0, 10.0, 1.0, (5.0, 500.0), 1.5, 0.9)


def test_judging_a_world_where_the_index_knows_something_and_one_where_it_does_not():
    good = V.judge(*market(1, info=1.0))
    assert good["word"] == V.GOOD and good["first"] > 0 and good["later"] > 0 and good["share"] == 100.0 and good["t"] > 3
    none = V.judge(*market(2, info=0.0))
    assert none["word"] == V.BAD and none["t"] < 1.65
    for j in (good, none):
        assert j["months"] == len(j["d"]) == j["n1"] + j["n2"] and j["n2"] - j["n1"] in (0, 1)
        assert j["start"] == pd.Period("2014-01") or j["start"] == pd.Period("2015-01")


def test_the_real_dates_are_compared_with_two_hundred_shifted_ones():
    d, s = market(3, info=0.6)
    j = V.judge(d, s)
    assert len(j["shifted"]) == 200 and j["share"] == pytest.approx((np.array(j["shifted"]) < j["mean"]).mean() * 100)
    v = V.index_before(d.index, s)                                                 # 1 つ目のずらし方を、素直に書いた形と見比べる
    rows = np.flatnonzero(np.isfinite(v))
    k = V.shifts(len(rows))[0]
    moved = np.full(len(v), np.nan)
    moved[rows] = np.concatenate([v[rows][-k:], v[rows][:-k]])
    want = V.monthly(V.forecast(d.index, V.inputs(d), moved, V.target(d)), d.index).mean()
    assert j["shifted"][0] == pytest.approx(want, rel=1e-9)


def test_a_record_that_fades_in_the_second_half_is_not_called_useful(monkeypatch):
    """前半が強く後半が弱い記録: 全期間の t 値は線を超え、後半だけでは届かない → 「まだ判断できない」。"""
    months = pd.period_range("2010-01", periods=120, freq="M")
    d = pd.Series(np.r_[np.full(60, 1.0), np.full(60, 0.1)] + np.tile([1.0, -1.0], 60), index=months)
    made = iter([d] + [d - 5.0] * 200)                                              # 日付をずらした 200 回は、どれも悪い
    monkeypatch.setattr(V, "forecast", lambda *a, **k: None)
    monkeypatch.setattr(V, "monthly", lambda *a, **k: next(made))
    j = V.judge(*market(1))
    assert j["t_later"] == pytest.approx(0.1 * np.sqrt(59)) and j["t"] > 1.65 and j["share"] == 100.0      # 後半は、平均 0.1・散らばり 1
    assert j["word"] == V.UNSURE


def test_too_few_months_are_not_judged_and_show_no_number():
    d, s = market(4, info=1.0, n=1700)
    j = V.judge(d, s)
    assert j["word"] == V.SHORT and j["months"] < 60 and "t" not in j and "mean" not in j


def test_the_learning_agrees_with_an_ordinary_fit():
    d, s = market(5, info=0.3)
    x, v, y = V.inputs(d, pd.Timestamp("2016-05-02")), V.index_before(d.index, s), V.target(d)      # 段差の数字も、A と B の両方に入る
    e = V.forecast(d.index, x, v, y)
    both = np.column_stack([x, v])
    ok = np.isfinite(both).all(axis=1) & np.isfinite(y)
    year = 2018
    first = int(np.flatnonzero(d.index.year == year)[0])
    learn = np.flatnonzero(ok[:first - 5])
    ca, cb = (np.linalg.lstsq(m[learn], y[learn], rcond=None)[0] for m in (x, both))
    rows = np.flatnonzero((d.index.year == year) & ok)
    assert e.loc[str(year), "a"].to_numpy() == pytest.approx((y[rows] - x[rows] @ ca) ** 2, rel=1e-5)
    assert e.loc[str(year), "b"].to_numpy() == pytest.approx((y[rows] - both[rows] @ cb) ** 2, rel=1e-5)


# --------------------------------------------------------------------------- 偶然でもいくつ通るか（2.5）
def test_the_flips_count_how_many_pass_by_luck():
    rng = np.random.default_rng(6)
    months = pd.period_range("2010-01", periods=200, freq="M")
    a = pd.Series(rng.normal(0.2, 1.0, 200), index=months)
    b = pd.Series(rng.normal(0.0, 1.0, 190), index=months[10:])
    c = V.flips({"a": a, "b": b}, n=4000)
    assert c.shape == (4000,) and set(np.unique(c)) <= {0, 1, 2}
    assert 0.005 < (c >= 1).mean() < 0.08 and c.mean() == pytest.approx(2 * 0.019, abs=0.02)   # 1 つにつき 2% ほど
    np.testing.assert_array_equal(c, V.flips({"a": a, "b": b}, n=4000))             # 種を決めてあるので、いつも同じ
    twins = V.flips({"a": a, "b": a}, n=2000)
    assert set(np.unique(twins)) <= {0, 2}                                          # 同じ系列は、月ごとに同じ向きに入れ替わる


def test_the_flips_ask_for_the_same_conditions_as_the_judgement():
    x = np.random.default_rng(6).normal(0.0, 1.0, 101)
    c = V.flips({"a": pd.Series(x, index=pd.period_range("2010-01", periods=101, freq="M"))}, n=1000)
    want = []
    for sign in np.random.default_rng(V.SEED).choice((-1.0, 1.0), size=(1000, 101)):
        z = sign * x
        want.append(V.word(z[:50].mean(), z[50:].mean(), V.t_value(z[50:]), V.t_value(z), 100.0) == V.GOOD)      # 奇数なので、後半が 1 つ多い
    assert c.tolist() == want


# --------------------------------------------------------------------------- 手元のファイル・点検（5 章）
END = "2026-12-15"


def write_files(root, seed=1, info=0.0, end=END, thin=False, only=None):
    """手元にあるはずのファイル（原油・金・ブレントの日足と、2 つの指数）を、作り物で置く。"""
    data = root / "data"
    (data / "context/yahoo").mkdir(parents=True, exist_ok=True)
    (data / "context/fred").mkdir(parents=True, exist_ok=True)
    day = pd.bdate_range("2000-08-23", end)
    rng = np.random.default_rng(seed)
    for k, (bars, index, start) in enumerate((("fut_wti", "ovx", "2007-05-10"), ("fut_gold", "gvz", "2008-06-03"), ("fut_brent", None, None))):
        d, s = market(seed + k, info=info, n=len(day), start="2000-08-23")
        close = 60 * np.exp(np.cumsum(d["change"] - d["change"].mean()))
        before = close.shift(1).fillna(60.0)
        spread = d["range"] * (0.55 if thin and bars == "fut_gold" else 1.0)
        spread = spread.where(~((d.index.month % 2 == 0) & (spread < d["range"])), d["range"]) if thin else spread          # 狭いのは、奇数の月だけ
        up = np.maximum(spread - (np.log(close / before)).abs(), 0) * rng.uniform(0, 1, len(day))
        high = np.maximum(close, before) * np.exp(up)
        low = np.minimum(close, before) * np.exp(-(np.maximum(spread - (np.log(close / before)).abs(), 0) - up))
        t = pd.DataFrame({"date": day.strftime("%Y-%m-%d"), "open": before.to_numpy(), "high": high.to_numpy(), "low": low.to_numpy(),
                          "close": close.to_numpy(), "volume": 1, "tz": "America/New_York"})
        t.to_csv(data / f"context/yahoo/{bars}.csv", index=False)
        if index:
            v = s[start:]
            pd.DataFrame({"date": v.index.strftime("%Y-%m-%d"), "value": (2 * v.to_numpy()).round(2)}).to_csv(data / f"context/fred/{index}.csv", index=False)
    return data


TODAY = pd.Timestamp("2026-12-16")


def test_the_check_shows_periods_and_counts_but_no_comparison(tmp_path):
    c = V.check(write_files(tmp_path), TODAY)
    assert c["warnings"] == [] and list(c["rows"]) == ["OI-1a", "OI-1b"]
    a, b = c["rows"]["OI-1a"], c["rows"]["OI-1b"]
    assert (a["from"], a["months"]) == (pd.Period("2010-01"), 203) and (b["from"], b["months"]) == (pd.Period("2011-01"), 191)
    assert a["index_start"] == pd.Timestamp("2007-05-10") and a["via"] == "FRED" and a["bars_end"] == pd.Timestamp(END)
    text = "\n".join(V.check_lines(c))
    assert "203 か月" in text and "191 か月" in text
    for never in ("足しに", "t 値", "外れ", "よく当た"):
        assert never not in text


def test_the_months_promised_by_the_check_are_the_ones_judged(tmp_path):
    data = write_files(tmp_path)
    c = V.check(data, TODAY)
    for key, p in V.PRODUCTS.items():
        d, s = V.load(data, p)
        m = V.monthly(V.forecast(d.index, V.inputs(d, p["step"]), V.index_before(d.index, s), V.target(d)), d.index)
        assert (len(m), m.index[0], m.index[-1]) == (c["rows"][key]["months"], c["rows"][key]["from"], c["rows"][key]["to"])


def edit(data, name, change):
    p = data / "context" / name
    t = pd.read_csv(p)
    change(t).to_csv(p, index=False)


def spoiled(t, rows, cols, value):
    t.loc[rows, cols] = value
    return t


@pytest.mark.parametrize("n,spoil,word", [
    (1, lambda d: edit(d, "fred/gvz.csv", lambda t: t[t["date"] >= "2010-03-01"]), "予想を始める年が 2013 年"),
    (1, lambda d: edit(d, "fred/ovx.csv", lambda t: t[t["date"] >= "2014-06-01"]), "150 に届かない"),
    (2, lambda d: edit(d, "fred/gvz.csv", lambda t: t[t["date"] < "2026-12-01"]), "古い"),
    (3, lambda d: edit(d, "yahoo/fut_gold.csv", lambda t: spoiled(t.assign(close=t["close"].where(t.index % 50 != 0, t["close"].shift(1))), t.index % 50 == 0,
                                                                  ["open", "high", "low"], np.nan)), "取引の記録が無い"),
    (4, lambda d: edit(d, "yahoo/fut_gold.csv", lambda t: spoiled(t, t.index % 7 == 0, ["open", "high", "low"], np.nan)), "高値と安値"),
    (5, lambda d: edit(d, "fred/ovx.csv", lambda t: t[(t["date"] < "2015-01-01") | (t["date"] > "2015-05-01")]), "指数の無い日"),
    (6, lambda d: edit(d, "fred/ovx.csv", lambda t: spoiled(t, t.index == 900, "value", 0.4)), "5〜500"),
    (2, lambda d: edit(d, "yahoo/fut_wti.csv", lambda t: t[t["date"] < "2026-12-01"]), "日足の終わりが 2026-11-30"),
    (6, lambda d: edit(d, "fred/gvz.csv", lambda t: spoiled(t, t.index == 900, "value", 5000)), "5〜500")])
def test_each_warning_stops_the_run(tmp_path, n, spoil, word):
    data = write_files(tmp_path)
    spoil(data)
    c = V.check(data, TODAY)
    codes = [code for r in c["rows"].values() for code in r["codes"]]
    assert codes and set(codes) <= set(V.WARNINGS) and {code.split(":")[1] for code in codes} >= {str(n)}      # 指令役が名指しで通せる名前（どの ⚠ にもある）
    assert any(w.startswith(f"⚠ {n}.") and word in w for w in c["warnings"]), c["warnings"]


def test_narrow_records_are_noted_but_do_not_stop_the_run(tmp_path):
    clean, thin = V.check(write_files(tmp_path / "a"), TODAY), V.check(write_files(tmp_path / "b", thin=True), TODAY)
    assert not clean["rows"]["OI-1a"]["narrow"] and not clean["rows"]["OI-1b"]["narrow"]
    assert thin["rows"]["OI-1b"]["narrow"] and not thin["rows"]["OI-1a"]["narrow"] and thin["warnings"] == []
    assert "狭く記録されている" in "\n".join(V.check_lines(thin)) and "狭く記録されている" not in "\n".join(V.check_lines(clean))


def test_only_the_days_after_the_index_began_are_counted(tmp_path):
    """指数の始まる前の記録の穴（ここでは 10 日に 1 日）は、点検の割合に入れない（5 章の 3「指数の始まりの後で」）。"""
    data = write_files(tmp_path)
    def holes(t):
        old = (t.index % 10 == 5) & (t["date"] < "2007-01-01")
        return spoiled(t.assign(close=t["close"].where(~old, t["close"].shift(1))), old, ["open", "high", "low"], np.nan)
    edit(data, "yahoo/fut_wti.csv", holes)
    c = V.check(data, TODAY)
    assert c["rows"]["OI-1a"]["unused"] == 0 and c["warnings"] == []


@pytest.mark.parametrize("part,share", [(7, 10.0), (4, 0.0)])
def test_a_day_is_called_very_narrow_below_a_fifth_of_the_usual(tmp_path, part, share):
    """ふだんの幅は 2%。10 日に 1 日だけ、その 7 分の 1（数える）か、4 分の 1（数えない）にする。"""
    data = write_files(tmp_path)
    def bars(t):
        half = np.exp(np.where(t.index % 10 == 0, 0.02 / part, 0.02) / 2)
        close = 60.0 * np.exp(0.001 * (t.index % 2))
        return t.assign(open=close, close=close, high=close * half, low=close / half)
    edit(data, "yahoo/fut_wti.csv", bars)
    assert V.check(data, TODAY)["rows"]["OI-1a"]["odd_share"] == pytest.approx(share, abs=0.1)


def test_odd_months_that_are_narrower_are_noted_even_when_every_year_is_wide_enough():
    day = pd.bdate_range("2019-01-01", "2020-12-31")
    for ratio, said in ((1.7, True), (1.9, False)):                                 # 偶数の月の比は 2.0。奇数の月が 1.8（9 割）に届かなければ、注を出す
        d = pd.DataFrame({"range": np.where(day.month % 2 == 1, ratio, 2.0) * 0.01, "change": 0.01}, index=day)
        assert V._narrow(d, V._width(d)) == said


def test_a_missing_file_stops_with_its_name(tmp_path):
    data = write_files(tmp_path)
    (data / "context/fred/gvz.csv").unlink()
    with pytest.raises(V.NotReady, match="gvz.csv"):
        V.check(data, TODAY)


# --------------------------------------------------------------------------- 参考の表（4 章）・読み方（7 章）・報告
def test_the_cut_is_how_much_smaller_the_misses_became():
    day = pd.bdate_range("2020-01-01", "2021-12-31")
    e = pd.DataFrame({"a": 1.0, "b": np.where(day.year == 2020, 0.9, 0.7)}, index=day).iloc[:-5]
    c = V.cuts(e, day, 5)
    assert c["months"] == 23 and c["years"] == {2020: pytest.approx(10.0), 2021: pytest.approx(30.0)}
    assert c["first"] == pytest.approx(10.0) and 27 < c["later"] < 30 and c["first"] < c["all"] < c["later"]
    no2020 = V.cuts(e, day, 5, without=2020)
    assert no2020["months"] == 11 and no2020["all"] == pytest.approx(30.0)


def test_the_cut_compares_the_means_and_the_usual_miss_is_in_percent():
    day = pd.bdate_range("2020-01-01", "2020-04-30")
    jan = day.month == 1
    c = V.cuts(pd.DataFrame({"a": np.where(jan, 4.0, 1.0), "b": np.where(jan, 2.0, 1.0)}, index=day).iloc[:-5], day)
    assert c["months"] == 3 and c["all"] == pytest.approx((1 - 4 / 6) * 100)        # 月の外れは A が 4・1・1、B が 2・1・1（比を先に出すと 16.7% になる）
    c = V.cuts(pd.DataFrame({"a": np.where(jan, 0.09, 0.04), "b": 0.01}, index=day).iloc[:-5], day)
    assert c["usual"] == pytest.approx([(np.exp(0.2) - 1) * 100, (np.exp(0.1) - 1) * 100])      # 外れの 2 乗のまん中 0.04・0.01 → 22.1%・10.5%


def test_the_usual_miss_looks_only_at_the_judged_months():
    day = pd.bdate_range("2020-01-01", "2020-03-31")                                # 判定するのは 1 月と 2 月（3 月は、終わりの 5 日がまだ終わっていない）
    a = np.where(day.month == 3, 0.0025, np.where(np.arange(len(day)) < 23, 0.04, 0.0025))
    c = V.cuts(pd.DataFrame({"a": a, "b": 0.01}, index=day).iloc[:-5], day)
    assert c["months"] == 2 and c["usual"][0] == pytest.approx((np.exp(0.2) - 1) * 100)      # 43 日のうち 23 日が 0.04。3 月も入れると、まん中は 0.0025


def test_the_reference_forms(tmp_path):
    d, s = market(11, info=0.5)
    r = V.references(d, s, None)
    assert list(r) == ["判定した形（次の 5 日）", "1 日先を当てる形", "案の一覧に書いた弱い相手とくらべた形", "指数の、その日の値を使った形", "2020 年を除いた形"]
    main, day1, weak, same, no2020 = r.values()
    assert main["months"] == V.judge(d, s)["months"] and weak["all"] > main["all"]          # 弱い相手とくらべると、良く見える
    assert no2020["months"] == main["months"] - 12
    x = V.weak_inputs(d)
    assert x.shape[1] == 4 and x[30, 1] == pytest.approx(np.log(max(abs(d["change"].iloc[30]), 0.001)))
    assert x[30, 2] == pytest.approx(np.log(np.maximum(d["change"].iloc[26:31].abs(), 0.001).mean()))


def test_each_reference_form_is_its_own_calculation():
    d, s = market(11, info=0.5)
    main, day1, weak, same, _ = V.references(d, s, None).values()
    day, x = d.index, V.inputs(d)
    assert day1["all"] == pytest.approx(V.cuts(V.forecast(day, x, V.index_before(day, s), V.target(d, 1), 1), day, 1)["all"])
    assert same["all"] == pytest.approx(V.cuts(V.forecast(day, x, V.index_before(day, s, same_day=True), V.target(d)), day)["all"])
    assert len({round(r["all"], 3) for r in (main, day1, weak, same)}) == 4          # どれも、判定した形とは別の数字


@pytest.mark.parametrize("words,start", [
    ((V.GOOD, V.GOOD), "2 つとも"), ((V.GOOD, V.UNSURE), "片方だけ"), ((V.BAD, V.GOOD), "片方だけ"), ((V.SHORT, V.GOOD), "片方だけ"),
    ((V.UNSURE, V.UNSURE), "1 つも無い"), ((V.UNSURE, V.BAD), "1 つも無い"), ((V.BAD, V.BAD), "1 つも無い"), ((V.BAD, V.SHORT), "1 つも無い"),
    ((V.SHORT, V.SHORT), "数が足りない")])
def test_every_pair_of_words_has_a_reading_written_beforehand(words, start):
    head, read, after = V.reading(list(words))
    assert start in head and read and "お金は入れない" in after
    assert "OI-2" not in after or "荒れ具合で売り買いの量を変える検証（OI-2）" in after                             # 記号だけで話さない


def test_the_readings_are_the_sentences_written_in_the_document():
    """7 章の表と、道具の出す言葉が、同じか（文書に「道具も、この言葉をそのまま出す」と書いた）。"""
    import re
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[1] / "docs" / "option_vol.md").read_text(encoding="utf-8")
    part = doc[doc.index("## 7. 結果の読み方"):doc.index("## 8. 手順")]
    for words in ((V.GOOD, V.GOOD), (V.GOOD, V.BAD), (V.BAD, V.UNSURE), (V.SHORT, V.OUT)):
        for said in V.reading(list(words)):
            for piece in re.split("[。（）]", said.replace("足しになった商品では、", "")):
                assert piece in part, piece


def result_of(tmp_path, info):
    data = write_files(tmp_path, info=info)
    return V.run(data), V.check(data, TODAY)


def test_the_report_puts_the_words_the_chance_and_the_reading_together(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 500)
    res, c = result_of(tmp_path, 1.0)
    text = "\n".join(V.report_lines(res, c, "2026-12-23 10:00"))
    for must in ("## 1. 判定", "## 2. 参考", "偶然でもいくつ通るか", "1 回目として", "通し番号", "先を読んでいるのか", "お金は入れない", "ほぼ必ず 95% を超える", "ここから良いものを選ばない"):
        assert must in text, must
    assert text.count("**足しになる**") == 2 and "使えそう" not in text and "nan" not in text and "2.58" in text
    assert "| 年 | 原油 | 金 |" in text and "| 2020 |" in text
    assert "株の指数ではない" in text[: text.index("## 1. 判定")]                                                  # 報告だけを読んでも「指数」が分かるように
    two = text[text.index("## 2. 参考"): text.index("**年ごとの")]
    assert "「弱い相手」の行は、% が大きく出やすい" in two and "下手なため" in two and "大きくても、指数が良い証拠ではない" in two                      # いちばん大きく出る行を、本当の強さと読まない


@pytest.mark.parametrize("t, reads", [(2.0, V.BAD), (2.6, V.UNSURE)])
def test_the_row_of_the_judgement_table(tmp_path, monkeypatch, t, reads):
    monkeypatch.setattr(V, "FLIPS", 200)
    res, c = result_of(tmp_path, 1.0)
    j, r = res["judged"]["OI-1a"], res["refs"]["OI-1a"][V.MAIN]
    j.update(t=t, t_later=1.23, share=98.5, word=V.UNSURE)
    r["usual"], res["refs"]["OI-1b"][V.MAIN]["usual"] = [19.94, 18.91], [19.6, 19.2]
    lines = V.report_lines(res, c, "x")
    k = next(k for k, x in enumerate(lines) if x.startswith("| 原油（OI-1a） |"))
    cells = [x.strip() for x in lines[k].strip("| ").split("|")]
    assert cells == ["原油（OI-1a）", "OVX", V._s(r["all"]) + "%", V._s(t, 2), "+1.23", "98.5%", "**まだ判断できない**", reads]      # 参考の列は、全期間の線だけを 2.58 にして読んだ言葉
    head = [x.strip() for x in lines[k - 2].strip("| ").split("|")]
    assert head[:7] == ["商品", "足した指数", "外れが何 % 小さくなったか（2 乗でくらべて）", "t 値（全期間）", "t 値（後半）", "日付をずらした偶然より良い割合", "**判定**"]
    assert head[7].startswith("参考: 今までの数え方で読んだ場合") and "2.58" in head[7] and len(head) == 8
    said = next(x for x in lines if x.startswith("- ふつうの言い方だと"))
    note = lines[lines.index(said) + 1]
    assert "2 乗して平均" in note and "まん中の日" in note and "向きが食い違うこともある" in note and "わずかなとき" not in note and "判定は、上の表" in note and "−" in note and "差はわずか" in note      # 表の % と、ふつうの言い方の差が、違って見える
    assert "原油で 19.9% → 18.9%" in said and "金で 19.6% → 19.2%" in said and lines.index(said) < next(n for n, x in enumerate(lines) if "偶然でもいくつ通るか" in x)
    luck = next(x for x in lines if "偶然でもいくつ通るか" in x)
    assert "今回「足しになる」と出たのは 1 つ" in luck and "先を読んでいるという意味ではない" in luck                      # 「まだ判断できない」は、通った数に入れない（金だけが通った）
    text = "\n".join(lines)
    assert "本物は" not in text and "偶然ではなさそう" not in text and "たまたまのことも多い" not in text                 # 食い違って見える言葉を並べない


def test_the_report_of_an_index_that_knows_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 500)
    res, c = result_of(tmp_path, 0.0)
    text = "\n".join(V.report_lines(res, c, "2026-12-23 10:00"))
    assert "**足しになる**" not in text and "証拠ではない" in text and "- 次: 荒れ具合で売り買いの量を変える検証（OI-2）は、閉じる（しない）" in text
    assert "今回「足しになる」と出たのは 0 つ" in text and "先を読んでいるという意味ではない" not in text


def test_a_product_with_too_few_months_shows_no_number_in_the_report(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=1.0)
    edit(data, "fred/gvz.csv", lambda t: t[t["date"] >= "2020-06-01"])
    res = V.run(data)
    assert res["judged"]["OI-1b"]["word"] == V.SHORT and list(res["refs"]) == ["OI-1a"]
    text = "\n".join(V.report_lines(res, V.check(data, TODAY), "x"))
    assert "\n| 金 | " not in text and "金は、過去の値動きだけで" not in text              # 参考の表にも出さない


def test_the_names_of_the_warnings_are_the_ones_in_the_rules():
    """⚠ の名前は、文書 5 章に番号つきで書いてある 6 つ × 2 つの商品だけ（書き間違いを、道具が断れるように）。"""
    rules = (Path(__file__).resolve().parents[1] / "docs" / "option_vol.md").read_text(encoding="utf-8")
    part = rules[rules.index("- **⚠（あれば計算しない"): rules.index("- **片方の商品だけに ⚠ が残り")]
    numbers = re.findall(r"^  (\d)\. ", part, re.M)
    assert numbers == list("123456") and set(V.WARNINGS) == {f"{key}:{n}" for key in ("OI-1a", "OI-1b") for n in numbers}


@pytest.mark.parametrize("start", ("2020-01-02", "2021-01-04", "2025-06-02"))
@pytest.mark.filterwarnings("error")
def test_too_few_oil_months_drop_brent_and_never_crash(tmp_path, monkeypatch, start):
    """原油が「数が足りない」のときは、当てはめもしない（2020-05 より後から始まる指数だと、段差の列が定数と同じになって、解けない）。ブレントも出さない。金は、いつもどおり。"""
    monkeypatch.setattr(V, "FLIPS", 100)
    data = write_files(tmp_path, seed=5, info=0.7)
    edit(data, "fred/ovx.csv", lambda t: t[t["date"] >= start])
    res, seen = V.run(data), V.check(data, TODAY)
    text = "\n".join(V.report_lines(res, seen, "x"))
    assert res["judged"]["OI-1a"]["word"] == V.SHORT and res["judged"]["OI-1b"]["word"] == V.GOOD
    assert res["judged"]["OI-1a"]["months"] == seen["rows"]["OI-1a"]["months"] < 60                         # 点検と、同じ数え方
    assert res["brent"] is None and "ブレント" not in text and "nan" not in text


@pytest.mark.parametrize("start", ("2020-06-01", "2022-01-03", "2025-06-02"))
@pytest.mark.filterwarnings("error")
def test_a_short_brent_file_only_drops_its_own_row(tmp_path, monkeypatch, start):
    """点検はブレントを見ない。ブレントだけが短くても、判定まで止めず、おかしな数字も出さない。"""
    monkeypatch.setattr(V, "FLIPS", 100)
    data = write_files(tmp_path, seed=5, info=0.7)
    edit(data, "yahoo/fut_brent.csv", lambda t: t[t["date"] >= start])
    res = V.run(data)
    text = "\n".join(V.report_lines(res, V.check(data, TODAY), "x"))
    assert "ブレント: 計算できなかった（予想できる月が" in text and "| ブレント |" not in text and "nan" not in text
    assert res["judged"]["OI-1a"]["word"] == V.GOOD


def test_a_missing_brent_file_only_drops_its_own_row(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path)
    (data / "context/yahoo/fut_brent.csv").unlink()
    text = "\n".join(V.report_lines(V.run(data), V.check(data, TODAY), "x"))
    assert "ブレント: 計算できなかった" in text and "| 原油（OI-1a） |" in text


def test_the_step_is_used_in_the_judgement_the_table_and_brent(tmp_path, monkeypatch):
    """段差の日を渡し忘れても、数字はふつうに出てしまう。2.3 の決まりどおりの材料で計算したものと見比べる。"""
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=0.6)
    res, step = V.run(data), pd.Timestamp("2020-05-01")
    for bars, got in (("fut_wti", res["refs"]["OI-1a"][V.MAIN]), ("fut_brent", res["brent"])):
        d, s = V.load(data, {"bars": bars, "index": "ovx"})
        e, plain = (V.forecast(d.index, x, V.index_before(d.index, s), V.target(d)) for x in (V.inputs(d, step), V.inputs(d)))
        want, without = (V.cuts(k, d.index)["all"] for k in (e, plain))
        assert got["all"] == pytest.approx(want) and got["all"] != pytest.approx(without)
        if bars == "fut_wti":
            pd.testing.assert_series_equal(res["judged"]["OI-1a"]["d"], V.monthly(e, d.index))


def test_brent_is_left_out_together_with_oil(tmp_path, monkeypatch):
    """ブレントも OVX を使うので、原油を外したときは出さない（4 章）。"""
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=1.0)
    res = V.run(data, without="OI-1a")
    assert res["brent"] is None and "ブレント" not in "\n".join(V.report_lines(res, V.check(data, TODAY), "x"))


def test_a_narrow_record_is_said_next_to_the_words(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=1.0, thin=True)
    text = "\n".join(V.report_lines(V.run(data), V.check(data, TODAY), "x"))
    assert V.NARROW_NOTE in text


def test_a_product_left_out_is_not_computed_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=1.0)
    monkeypatch.setattr(V, "judge", lambda d, index, step=None, real=V.judge: pytest.fail("外した商品を計算した") if step is None else real(d, index, step))
    res = V.run(data, without="OI-1b")
    assert res["judged"]["OI-1b"] == {"word": V.OUT} and "OI-1b" not in res["refs"] and res["judged"]["OI-1a"]["word"] == V.GOOD
    text = "\n".join(V.report_lines(res, V.check(data, TODAY), "2026-12-23 10:00"))
    assert f"| 金（OI-1b） | GVZ | – | – | – | – | **{V.OUT}** | – |" in text
    assert "片方だけが「足しになる」" in text and "試した数は 1 つ増える" in text


def test_the_report_says_how_many_trials_were_spent(tmp_path, monkeypatch):
    assert "試した数は 2 つ増える" in "\n".join(result_of_lines(tmp_path, monkeypatch))


def test_a_product_that_is_not_judged_is_not_counted_as_a_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=1.0)
    edit(data, "fred/gvz.csv", lambda t: t[t["date"] >= "2020-06-01"])
    text = "\n".join(V.report_lines(V.run(data), V.check(data, TODAY), "x"))
    assert f"| 金（OI-1b） | GVZ | – | – | – | – | **{V.SHORT}**（" in text and "試した数は 1 つ増える" in text
    edit(data, "fred/ovx.csv", lambda t: t[t["date"] >= "2019-06-03"])               # 2022 年から当てるので 59 か月
    text = "\n".join(V.report_lines(V.run(data), V.check(data, TODAY), "x"))
    assert "試した数は増えない" in text and "何も言えない" in text


def result_of_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    data = write_files(tmp_path, info=0.0)
    return V.report_lines(V.run(data), V.check(data, TODAY), "2026-12-23 10:00")


@pytest.mark.parametrize("words, start", [([V.GOOD, V.OUT], "片方だけ"), ([V.BAD, V.OUT], "「足しになる」が 1 つも無い"), ([V.OUT, V.SHORT], "計算できたものが 1 つも無い"), ([V.SHORT, V.SHORT], "計算できたものが 1 つも無い")])
def test_the_reading_when_a_product_was_left_out(words, start):
    assert V.reading(words)[0].startswith(start)
