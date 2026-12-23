"""先物のつなぎ目の段差（AX-6）と、フィリップと Yahoo の突き合わせ（総点検 A2）。docs/arxiv_calc.md 3.3。どれも作ったデータ。"""

import json
import re
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import rolls as R
from cfdbot.carry import front_returns, rule_expiry
from cfdbot.instruments import get_instruments
from cfdbot.study import load_picks

GAP = np.log(1.02)
EXPORT = "2026-10-13"


def curve(start="1995-01-02", end="2024-04-05", daily=0.004, seed=0, rate=0.02):
    """中身の値段 base は 1 つ。次の契約はいつも rate だけ高い。毎月 20 日を過ぎた最初の日に、契約が替わる（値段だけが rate 上がる）。"""
    days = pd.bdate_range(start, end)
    base = 50 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, daily, len(days))))
    late = days.day >= 20
    new = np.r_[False, late[1:] & ~late[:-1]]
    c1 = base * (1 + rate) ** np.cumsum(new)
    return pd.DataFrame({"c1": c1, "c2": c1 * (1 + rate)}, index=pd.DatetimeIndex(days, name="date")), base, new


def close_bars(close):
    """終わりの値段だけの足（始値 ＝ 前の日の終わり）。時刻は、Yahoo の日足と同じ並べ方。"""
    c = close.to_numpy(float)
    o = np.r_[c[0], c[:-1]]
    at = (pd.DatetimeIndex(close.index) - pd.Timedelta(hours=6)).tz_localize("America/New_York", nonexistent="shift_forward", ambiguous=False).tz_convert("UTC")
    return pd.DataFrame({"open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c}, index=at)


def real_bars(close, seed=0, steps=240):
    """終わりの値段が close の、日中も動く日足（前の日の終わりから、その日の終わりまで、くじで歩かせる）。"""
    f = close_bars(close)
    a, b = np.log(f["open"].to_numpy()), np.log(f["close"].to_numpy())
    vol = np.diff(np.log(close.to_numpy(float))).std()
    walk = np.cumsum(np.random.default_rng([5, seed]).normal(0, vol / np.sqrt(steps), (len(f), steps)), axis=1)
    u = np.arange(1, steps + 1) / steps
    x = a[:, None] + walk - walk[:, -1:] * u + (b - a)[:, None] * u                           # 終わりが、ちょうど close になる歩き
    return f.assign(high=np.exp(np.maximum(x.max(axis=1), a)), low=np.exp(np.minimum(x.min(axis=1), a)))


def put_yahoo(data, bars, name="fut_wti"):
    out = data / "context" / "yahoo"
    out.mkdir(parents=True, exist_ok=True)
    bars[["open", "high", "low", "close"]].set_axis(R.bar_days(bars.index).strftime("%Y-%m-%d"), axis=0).rename_axis("date").to_csv(out / f"{name}.csv")


# --------------------------------------------------------------------------- 2 つのつなぎ方
def test_the_same_contract_price_moves_only_with_the_goods_and_the_gap_is_the_day_before():
    cv, base, new = curve(end="1999-12-31", daily=0.0015)
    j = R.join(cv)
    assert np.array_equal(j["switch"].to_numpy(), new)
    np.testing.assert_allclose(j["same"] / j["same"].iloc[0], base / base[0], rtol=1e-10)     # 1 日ずれると、毎月 2% の飛びが残る
    np.testing.assert_allclose(j["spliced"], cv["c1"])
    np.testing.assert_allclose(j.loc[j["switch"], "gap"], GAP)                                # 次のほうが高ければプラス
    assert j.loc[~j["switch"], "gap"].isna().all()


def test_the_same_contract_price_agrees_with_the_carry_tool():
    cv, *_ = curve(seed=3)
    want = (1 + front_returns(cv, roll_lead=0)["ret"].fillna(0)).cumprod()                    # 別に書かれた道具（乗り換えを早めない形）
    got = R.join(cv)["same"]
    np.testing.assert_allclose(got / got.iloc[0], want, rtol=1e-9)


def test_days_without_a_positive_price_are_dropped_before_anything_else():
    cv, base, new = curve(end="1999-12-31", daily=0.0015)
    i = int(np.flatnonzero(new)[7])
    cv.iloc[i - 1, 0] = -37.6                                                                 # 替わる前の日が、0 より下
    j = R.join(cv)
    assert len(j) == len(cv) - 1 and np.isfinite(j[["spliced", "same"]].to_numpy()).all()
    assert j["gap"].iloc[i - 1] == pytest.approx(GAP)                                         # 段差は、両方の値段がある、その前の日で測る
    np.testing.assert_allclose(j["same"] / j["same"].iloc[0], np.delete(base, i - 1) / base[0], rtol=1e-10)


def test_a_switch_on_the_very_first_day_is_not_counted():
    cv, *_ = curve(start="1995-01-24", end="1996-12-31")
    assert not R.join(cv)["switch"].iloc[0]


def test_the_exchange_days_are_the_day_after_the_last_trading_day():
    days = R.book_days(pd.bdate_range("2026-04-27", "2026-07-10"))
    assert days.index[days].tolist() == [pd.Timestamp("2026-05-20"), pd.Timestamp("2026-06-23")]   # 最後の取引日は 5/19・6/22（tests/test_carry.py と同じ）
    days = R.book_days(pd.bdate_range("2018-01-02", "2019-12-31"))
    want = [days.index[days.index > rule_expiry(y + m // 12, m % 12 + 1)][0] for y in (2018, 2019) for m in range(1, 13)]
    assert days.index[days].tolist() == want                                                  # 祝日の多い 11〜1 月も


def test_a_switch_found_a_few_days_off_does_not_move_the_later_prices():
    """値動きが段差よりずっと大きいと、替わった日は、よく取りちがえる。それでも、つないだ値段は、その月のうちに元に戻る。"""
    cv, base, new = curve(daily=0.02, seed=4, rate=0.005)
    j = R.join(cv)
    assert (j["switch"].to_numpy() == new).mean() < 0.99
    early = cv.index.day <= 12
    np.testing.assert_allclose((j["same"] / j["same"].iloc[0])[early], (base / base[0])[early], rtol=1e-9)


# --------------------------------------------------------------------------- 表 1
def test_moves_that_straddle_a_switch_are_counted_by_a_plain_loop():
    s = np.random.default_rng(5).random(400) < 0.05
    for h in (1, 5, 20):
        want = [any(s[t - h + 1: t + 1]) for t in range(h, 400)]
        got = R.straddle(s, h)
        assert np.isnan(got[:h]).all() and np.array_equal(got[h:], np.array(want, float))


def test_the_first_table_by_hand():
    cv, *_ = curve(seed=1)
    row = {r["years"]: r for r in R.gaps(R.join(cv))}
    assert list(row) == ["1995〜2000 年", "2001〜2010 年", "2011〜2020 年", "2021〜2024 年"]
    r = row["2001〜2010 年"]
    n = len(pd.bdate_range("2001-01-01", "2010-12-31"))
    assert r["count"] == 120 and r["mean"] == pytest.approx(GAP) and r["size"] == pytest.approx(GAP)
    assert r["per_year"] == pytest.approx(120 * GAP / (n / 252))
    assert r["times"] == pytest.approx(GAP / (0.004 * np.sqrt(2 / np.pi)), rel=0.05)          # ふつうの日の動きの大きさの平均
    assert r["share"]["1"] == pytest.approx(120 / n) and r["share"]["5"] == pytest.approx(600 / n, abs=0.003)
    assert r["share"]["55"] == 1.0


# --------------------------------------------------------------------------- 表 2
def test_the_bars_take_the_end_price_from_one_side_and_the_shape_of_the_day_from_the_other():
    days = pd.to_datetime(["2024-03-06", "2024-03-07", "2024-03-08"])
    bars = close_bars(pd.Series([100.0, 110.0, 99.0], index=days))
    bars[["high", "low"]] = [[103.0, 98.0], [112.0, 97.0], [110.0, 90.0]]
    f = R.shaped(pd.Series([50.0, 11.0, 7.0], index=pd.to_datetime(["2024-03-06", "2024-03-07", "2024-03-11"])), bars)
    assert f.index.tolist() == bars.index[:2].tolist()                                        # 両方にある日だけ
    np.testing.assert_allclose(f.to_numpy(), [[50.0, 51.5, 49.0, 50.0], [10.0, 11.2, 9.7, 11.0]])
    assert R.bar_days(f.index).tolist() == list(days[:2])


def test_every_day_of_a_week_is_its_own_day_on_both_clocks():
    """今までの道具の日づけでは、Yahoo の木曜と金曜が同じ日になる（1 週間が 4 日になり、強さが 1 割ほど大きく出る）。"""
    days = pd.to_datetime(["2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07", "2024-03-08"])
    yahoo = close_bars(pd.Series(1.0, index=days)).index
    assert R.bar_days(yahoo).tolist() == list(days)
    tokyo = pd.DatetimeIndex([*days, pd.Timestamp("2024-03-09")]).tz_localize("Asia/Tokyo").tz_convert("UTC")
    assert R.bar_days(tokyo).tolist() == [*days, days[-1]]                                    # 土曜の朝の短い足は、金曜の続き


def test_strength_is_the_mean_over_the_swing_of_plain_days():
    days = pd.bdate_range("2024-01-01", periods=300)
    r = np.random.default_rng(0).normal(0.001, 0.01, 300)
    ends = close_bars(pd.Series(1.0, index=days)).index + pd.Timedelta("1D")
    eq = pd.Series(100 * np.cumprod(1 + r), index=ends)
    assert R.strength(eq) == pytest.approx(r[1:].mean() / r[1:].std(ddof=1) * np.sqrt(252))
    assert R.strength(eq.iloc[:0]) is None and R.strength(eq * 0 + 1) is None


def test_the_width_of_luck_matches_a_simple_draw():
    """同じ中身を 6 割ほど分け合う 2 つの成績（本当の強さは同じ）を 400 組。差が幅より外に出るのは、20 回に 1 回ほど。"""
    rng = np.random.default_rng(1)
    ends = close_bars(pd.Series(1.0, index=pd.bdate_range("2020-01-01", periods=756))).index + pd.Timedelta("1D")
    out = []
    for _ in range(400):
        x = rng.normal(0, 0.006, (3, 756))
        a, b = (pd.Series(np.cumprod(1 + x[0] + x[i] * 0.8), index=ends) for i in (1, 2))
        out.append(abs(R.strength(a) - R.strength(b)) > R.luck(a, b))
    assert 0.02 < np.mean(out) < 0.09
    assert R.luck(a, a) == pytest.approx(0, abs=1e-6)


@pytest.fixture(scope="module")
def oil(tmp_path_factory):
    data = tmp_path_factory.mktemp("oil") / "data"
    (data / "carry").mkdir(parents=True)
    rng = np.random.default_rng(8)
    cv, *_ = curve(daily=0.015, seed=2, rate=0.02)
    pull = np.repeat(rng.normal(0, 0.004, len(cv) // 60 + 1), 60)[: len(cv)]                  # 60 日ずつ続く向き
    cv = cv.mul(np.exp(np.cumsum(pull)), axis=0)
    y = cv["c1"].loc["2000-08-23":].drop(pd.to_datetime(["2003-07-03", "2011-02-02"]))         # Yahoo は 2000-08 から。2 日だけ、足が無い
    y.iloc[1000:1010] *= 1.03                                                                 # 10 日だけ、別の契約の値段
    put_yahoo(data, real_bars(y))
    cv.loc["2020-04-20", "c1"] = -37.63
    cv.to_csv(data / "carry" / "wti_curve.csv")
    return data, R.compute_gaps(data)


def test_the_two_prices_go_through_the_same_rule(oil):
    got = oil[1]
    assert [(r["start"], sorted(r["runs"])) for r in got["rule"]] == [("2001-01", ["book", "same", "spliced"]), ("2021-06", ["book", "same", "spliced"])]
    for r in got["rule"]:
        assert all(np.isfinite(x["strength"]) and x["trades"] > 3 for x in r["runs"].values())
    assert got["dropped"] == 1
    n = len(pd.bdate_range("2000-08-23", "2024-04-05"))
    assert got["yahoo"]["first"] == "2000-08-23" and got["yahoo"]["days"] == n - 3 and got["yahoo"]["lost"] == 2   # 足の無い 2 日。0 より下の日は、先に外してある
    assert got["yahoo"]["close"] == pytest.approx(1 - 10 / (n - 3))


def test_the_third_column_uses_the_days_of_the_exchange_rule(oil):
    data, got = oil
    yahoo = R.yahoo_frame(R.ContextStore(data / "context"), "fut_wti")
    want = R.oil_line(R.shaped(R.join(R.load_curve(data / "carry"), book=True)["same"], yahoo), pd.Timestamp("2001-01-01", tz="UTC"))[0]
    runs = got["rule"][0]["runs"]
    assert runs["book"] == want and runs["book"] != runs["same"]


def test_a_price_with_no_trend_earns_nothing(monkeypatch):
    """流れの無い、作った値段では、強さの平均は 0 の近く（コストの分だけ、少し下）。

    終わりの値段だけの足（始値 ＝ 前の日の終わり）で数えていた前の道具では、平均 +0.5 と出た: 終わりの値段が止める線を越えた日も、
    いつも、線の値段ちょうどで出られたことになり、日中に線に届いて戻った日は、見えないため（docs/arxiv_calc.md 3.8）。
    """
    out = []
    for seed in range(10):
        days = pd.bdate_range("2012-01-02", "2024-04-05")
        close = pd.Series(50 * np.exp(np.cumsum(np.random.default_rng([6, seed]).normal(0, 0.02, len(days)))), index=days)
        out.append(R.oil_line(R.shaped(close, real_bars(close, seed)), pd.Timestamp("2012-06-01", tz="UTC"))[0]["strength"])
    assert -0.3 < np.mean(out) < 0.2


def test_the_rule_run_has_the_stated_costs(monkeypatch):
    """持ち越しと往復のコストを 0 にすると、必ず良くなる。中身の道具に渡している数字も見る。"""
    seen = {}
    real = R.run_backtest

    def spy(data, insts, sleeves, cfg):
        seen.update(frame=data["WTI"], inst=insts["WTI"], cfg=cfg, sleeve=sleeves[0])
        return real(data, insts, sleeves, cfg)

    monkeypatch.setattr(R, "run_backtest", spy)
    cv, *_ = curve(start="2019-01-01", daily=0.015)
    R.oil_line(real_bars(R.join(cv)["spliced"]), pd.Timestamp("2021-06-01", tz="UTC"))
    np.testing.assert_allclose(seen["frame"]["spread"] * seen["inst"].point_size, 0.0008 * seen["frame"]["close"])
    assert seen["inst"].financing_long == seen["inst"].financing_short == 0.03 and seen["inst"].slippage == 0
    assert seen["cfg"].risk.max_drawdown_halt == 1.0 and seen["cfg"].trade_start == pd.Timestamp("2021-06-01", tz="UTC")
    assert seen["sleeve"].strategy.params["entry_period"] == 55 and seen["sleeve"].strategy.params["max_extension"] == 1.5


def test_the_costs_really_bite(monkeypatch):
    cv, *_ = curve(start="2016-01-01", daily=0.015)
    start, price = pd.Timestamp("2017-06-01", tz="UTC"), real_bars(R.join(cv)["spliced"])
    paid = R.oil_line(price, start)[0]
    monkeypatch.setitem(R.GROUPS, "core", replace(R.GROUPS["core"], cost=0.0, financing=0.0))
    free = R.oil_line(price, start)[0]
    assert free["trades"] == paid["trades"] > 5 and free["strength"] > paid["strength"] + 0.02


@pytest.mark.parametrize("same, spliced, want", [(0.50, 0.30, "段差が Yahoo の成績を悪く見せている"), (0.50, 0.31, "食い違いの主な理由ではない"),
                                                (0.30, 0.50, "段差の入ったほうが、良く見える"), (None, 0.5, "数えられない")])
def test_the_reading_of_the_second_table(same, spliced, want):
    assert want in R.gap_word(same, spliced)


def test_a_difference_just_beside_the_line_does_not_look_like_the_other_side():
    assert "差は 0.1996 で、0.2 より小さい" in R.gap_word(0.4996, 0.30) and "差は 0.19 で" in R.gap_word(0.49, 0.30)
    assert "より 0.20 低い" not in R.gap_word(0.50, 0.30) and "0.20 低い" in R.gap_word(0.50, 0.30)
    assert "差は 0.2960 で、0.3 より小さい" in R.side_word(0.796, 0.5)
    assert (R.size(0.3, 0.3), R.size(0.304, 0.3), R.size(0.2951, 0.3), R.size(0.29, 0.3)) == ("0.30", "0.3040", "0.2951", "0.29")
    assert (R.size(0.29996, 0.3), R.size(0.300004, 0.3)) == ("0.299960", "0.300004")                 # 4 桁でも、まだ線の上に見えるとき


def _rule(*rows):
    return [{"start": s, "runs": {k: {"strength": x} for k, x in zip(("spliced", "same", "book"), v)}} for s, v in rows]


def test_the_check_says_when_the_other_way_of_finding_the_switch_day_reads_differently():
    text = R.gap_check(_rule(("2001-01", (0.30, 0.57, 0.48)), ("2021-06", (0.30, 0.55, 0.60))))
    assert "2001-01 から 0.18 低い・2021-06 から 0.30 低い" in text
    assert "2001-01 からの行は、上の読みと分かれる" in text and "はっきりしない" in text and "2021-06 からの行は" not in text


@pytest.mark.parametrize("found, book, split", [(0.50, 0.55, False), (0.40, 0.12, False), (0.05, 0.02, False), (0.05, 0.20, True), (0.50, 0.49, True), (0.45, 0.05, True)])
def test_the_check_splits_only_across_the_line(found, book, split):
    text = R.gap_check(_rule(("2001-01", (0.30, found, book))))
    assert ("上の読みと分かれる" in text) is split and ("上の読みと同じ" in text) is not split


def test_the_check_with_a_strength_that_cannot_be_counted():
    text = R.gap_check(_rule(("2001-01", (0.30, 0.57, None)), ("2021-06", (0.30, 0.10, 0.05))))
    assert "2001-01 から 数えられない・2021-06 から 0.25 高い" in text and "上の読みと分かれる" not in text
    assert "数えられた行は、上の読みと同じ" in text and "どの行も" not in text
    none = R.gap_check(_rule(("2001-01", (0.30, 0.57, None)), ("2021-06", (None, 0.10, 0.05))))
    assert "上の読みとは、くらべられない" in none and "同じ。" not in none


def test_the_first_report(oil):
    text = R.gap_lines(json.loads(json.dumps(oil[1])))
    assert [t for t in text if t.startswith("**表")] == ["**表 1: 乗り換えの回数と、段差の大きさ**", "**表 2: EA の決まり（原油の行）を、2 つのつなぎ値段に当てる**"]
    whole = "\n".join(text)
    plain(whole)
    assert "段差が、1 日の値動きとくらべて小さい月は、数日ずれて見つかることが多い" in whole and "少し大きめに出る" in whole
    assert "Yahoo の値段そのものではなく" in whole and "2024-04 まで" in whole and "3 年足らず" in whole           # 表 2 の限り
    assert "終値だけの足" not in whole and "見るのは、2 つの差だけ" in whole
    assert "Yahoo の日足の始まり（2000-08-23）から" in whole and "Yahoo に足の無い 2 日は、使っていない" in whole
    assert "同じ契約の値段だった（ちがいが 0.5% より小さい）日は 99.8%" in whole
    assert "| 始まり | 段差の入った値段 | 同じ契約でつなぐ: 値段から見つけた日 | 同じ契約でつなぐ: 取引所の決まりの日 | 取引の数（左の順） |" in whole


def test_the_days_missed_are_those_with_small_gaps():
    """値動きの大きさは同じで、段差だけが月ごとにちがう世界。取りちがえるのは、段差の小さい月で、見つけた日の段差は、本当より大きめ。"""
    rng, days = np.random.default_rng(3), pd.bdate_range("1995-01-02", "2015-12-31")
    base = 50 * np.exp(np.cumsum(rng.normal(0, 0.016, len(days))))
    late = days.day >= 20
    new = np.r_[False, late[1:] & ~late[:-1]]
    size = np.abs(rng.normal(0.011, 0.008, new.sum() + 1)) + 0.0005
    step = np.r_[1.0, np.cumprod(1 + size)]
    n = np.cumsum(new)
    cv = pd.DataFrame({"c1": base * step[n], "c2": base * step[n + 1]}, index=pd.DatetimeIndex(days, name="date"))
    j = R.join(cv)
    hit = j["switch"].to_numpy()[new]
    assert size[:-1][~hit].mean() < 0.85 * size[:-1][hit].mean() and 0.2 < hit.mean() < 0.95
    assert j["gap"].abs().mean() > 1.03 * np.log1p(size[:-1]).mean()


def plain(text):
    for never in ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "買い", "売り", "勧め", "nan", "None", "安全", "安心", "-"):
        assert never not in re.sub(r"\|(---\|)+|^- |\d{4}-\d{2}(-\d{2})?|`[^`]*`|arxiv-calc", "", text, flags=re.M), never
    assert set(re.findall(r"[A-Za-z]{2,}", re.sub(r"`[^`]*`", "", text))) <= {"EA", "EIA", "Yahoo", "WTI"}


def test_a_missing_file_says_how_to_get_it(tmp_path):
    with pytest.raises(A.NotReady, match="carry --fetch"):
        R.compute_gaps(tmp_path)
    (tmp_path / "carry").mkdir()
    curve()[0].to_csv(tmp_path / "carry" / "wti_curve.csv")
    with pytest.raises(A.NotReady, match="cfd context"):
        R.compute_gaps(tmp_path)


# --------------------------------------------------------------------------- 表 3
def frame(close, days, clock):
    """clock: yahoo = 前の日の 18:00（ニューヨーク）から、tokyo = 日本時間の 0 時から。"""
    f = close_bars(pd.Series(close, index=days))
    f[["high", "low"]] = np.c_[f["high"] * 1.004, f["low"] * 0.996]
    if clock == "tokyo":
        f.index = days.tz_localize("Asia/Tokyo").tz_convert("UTC")
    return f


def world(seed=0, start="2020-06-01", end="2024-06-28", kick=()):
    """4 商品の、同じ中身の値段。kick は（商品・何日め・大きさ）で、Yahoo だけに足す飛び。"""
    days = pd.bdate_range(start, end)
    rng = np.random.default_rng(seed)
    broker, yahoo = {}, {}
    for s, p in (("GOLD", 1900.0), ("SILVER", 25.0), ("WTI", 70.0), ("BRENT", 75.0)):
        r = np.repeat(rng.normal(0, 0.003, len(days) // 50 + 1), 50)[: len(days)] + rng.normal(0, 0.006, len(days))
        y = r.copy()
        for k, i, size in kick:
            if k == s:
                y[i] += size
        broker[s], yahoo[s] = (frame(p * np.exp(np.cumsum(x)), days, c) for x, c in ((r, "tokyo"), (y, "yahoo")))
    return broker, yahoo, days


def sides(broker, yahoo, **kw):
    picks = load_picks(R.FINAL)
    insts = {k: v for k, v in get_instruments("phillip").items() if k in broker}
    return R.side_by_side(broker, yahoo, dict.fromkeys(broker, 0.001), picks, insts, R.account(), pd.Timestamp("2021-06-01"), **kw)


@pytest.fixture(scope="module")
def same_goods():
    broker, yahoo, days = world()
    short = {s: f.iloc[:-7] for s, f in yahoo.items()}                                        # Yahoo のほうが早く終わる
    return sides(broker, short), days, sides(yahoo, short)


def test_the_same_goods_on_two_clocks_give_the_same_answer(same_goods):
    got, days, twin = same_goods
    assert got["first"] == "2021-06-01" and got["last"] == f"{days[-8]:%Y-%m-%d}"
    assert [r["key"] for r in got["rows"]] == ["GOLD", "SILVER", "WTI", "BRENT"]
    for r in got["rows"]:
        assert r["alike"] == pytest.approx(1) and r["only"] == r["stay"] == 0
        assert r["held"] > 0.6                                                                # 金曜・発表の前後の決まりは、足の終わりの時刻でちがう
    assert twin["all"]["broker"] == twin["all"]["yahoo"] and twin["all"]["yahoo"]["trades"] > 20
    assert all(r["held"] == 1 and r["broker"] == r["yahoo"] for r in twin["rows"])            # 時計も同じなら、まったく同じ


def test_a_jump_only_in_yahoo_is_counted_once_and_a_late_move_is_not_kept():
    i = 700
    broker, yahoo, days = world(kick=[("WTI", i, 0.05)])
    odd = yahoo["GOLD"]["close"].to_numpy().copy()
    odd[i] *= 1.03                                                                            # 1 日だけのおかしな値
    yahoo["GOLD"] = frame(odd, days, "yahoo")
    late = broker["SILVER"]["close"].to_numpy().copy()
    late[i + 1:] *= 1.04
    soon = yahoo["SILVER"]["close"].to_numpy().copy()
    soon[i:] *= 1.04                                                                          # 同じ動きが、Yahoo では 1 日早く入る ＝ 時刻のずれ
    broker["SILVER"], yahoo["SILVER"] = frame(late, days, "tokyo"), frame(soon, days, "yahoo")
    row = {r["key"]: r for r in sides(broker, yahoo)["rows"]}
    assert (row["WTI"]["only"], row["WTI"]["stay"]) == (1, 1)
    assert row["GOLD"]["stay"] == 0 and row["GOLD"]["only"] == 2 and row["GOLD"]["alike"] < 0.98
    assert (row["SILVER"]["only"], row["SILVER"]["stay"]) == (1, 0)
    assert row["BRENT"]["only"] == 0


def test_a_short_history_starts_both_sides_on_the_same_later_day():
    broker, yahoo, days = world()
    broker["BRENT"] = broker["BRENT"][R.bar_days(broker["BRENT"].index) >= pd.Timestamp("2021-05-03")]
    got = sides(broker, yahoo)
    assert got["first"] == f"{days[days >= '2021-05-03'][60]:%Y-%m-%d}"                       # ならしの 60 本の、次の足から


def test_the_direction_held_on_a_day_comes_from_the_trades():
    ends = pd.date_range("2024-03-04 22:00", periods=5, freq="1D", tz="UTC")
    t = pd.DataFrame({"entry_time": [ends[0], ends[3]], "exit_time": [ends[2], ends[4]], "side": [1, -1]})
    assert R.held(t, ends).tolist() == [0, 1, 1, 0, -1]                                       # 終わりの時刻に約定した分は、次の足から
    assert R.held(pd.DataFrame(), ends).tolist() == [0] * 5


def test_both_sides_pay_the_same_share_and_never_stop(monkeypatch):
    calls = []
    real = R.run_frames

    def spy(period, picks, gates, start):
        calls.append((period, start))
        return real(period, picks, gates, start)

    monkeypatch.setattr(R, "run_frames", spy)
    broker, yahoo, _ = world(end="2022-03-31")
    broker["GOLD"]["spread"] = 999.0                                                          # 実際のスプレッドの列は使わない
    sides(broker, yahoo)
    assert len(calls) == 10                                                                   # 4 商品まとめて 1 回と、1 つずつ 4 回。それぞれ 2 つの値段で
    for period, start in calls:
        assert start == pd.Timestamp("2021-06-01", tz="UTC")
        for s, f in period.frames.items():
            i = period.instruments[s]
            np.testing.assert_allclose(f["spread"] * i.point_size, 0.001 * f["close"])
            assert i.spread == i.slippage == 0


@pytest.mark.parametrize("a, b, want", [(0.8, 0.5, "データの違いが残る"), (0.1, 0.45, "データの違いが残る"), (0.8, 0.51, "食い違いの多くは、期間とコストの違いだった"), (None, 0.5, "数えられない")])
def test_the_reading_of_the_third_table(a, b, want):
    assert want in R.side_word(a, b)


# --------------------------------------------------------------------------- 足の終わる時刻だけがちがうとき
HOW = {"open": "first", "high": "max", "low": "min", "close": "last"}


def hourly(seed, start="2021-01-04", end="2026-10-09"):
    """4 商品の、作った 1 時間足（時刻はニューヨーク）。50 日ずつ続く向きがある。"""
    g = np.random.default_rng([7, seed])
    h = pd.date_range(start, end, freq="1h", tz="America/New_York")
    w, hour = h.dayofweek, h.hour
    h = h[((w == 6) & (hour >= 18)) | ((w < 4) & (hour != 17)) | ((w == 4) & (hour < 17))]
    common, out = g.standard_normal(len(h)), {}
    for s, p, v in (("GOLD", 1900.0, 0.010), ("SILVER", 25.0, 0.018), ("WTI", 70.0, 0.022), ("BRENT", 75.0, 0.021)):
        pull = np.repeat(g.normal(0, 0.1 * v, len(h) // 1150 + 1), 1150)[:len(h)] / 23
        x = p * np.exp(np.cumsum(pull + v / np.sqrt(23) * (0.6 * common + 0.8 * g.standard_normal(len(h)))))
        o = np.r_[x[0], x[:-1]]
        out[s] = pd.DataFrame({"open": o, "high": np.maximum(o, x), "low": np.minimum(o, x), "close": x}, index=h)
    return out


def two_clocks(seed, **span):
    """同じ 1 時間足の値段を、フィリップの日足（日本時間の 0 時に終わり、土曜の朝の短い足がある）と、Yahoo の日足（ニューヨークの 18 時に終わる）に切る。"""
    broker, yahoo = {}, {}
    for s, b in hourly(seed, **span).items():
        y = b.groupby((b.index + pd.Timedelta(hours=6)).normalize().tz_localize(None)).agg(HOW)
        y.index = (y.index - pd.Timedelta(hours=6)).tz_localize("America/New_York").tz_convert("UTC")
        t = b.groupby(b.index.tz_convert("Asia/Tokyo").normalize()).agg(HOW)
        t.index = t.index.tz_convert("UTC")
        broker[s], yahoo[s] = t, y
    return broker, yahoo


def test_the_clock_alone_moves_the_strength_as_much_as_the_report_says():
    """報告に書いた数字は、two_clocks(0)〜(79) の 80 回で出した（1 分ほどかかるので、ここでは 3 回だけ、同じ数が出るかを見張る）。"""
    for seed, want in ((0, 0.24), (8, 0.43), (9, 0.75)):
        a = sides(*two_clocks(seed))["all"]
        assert abs(a["broker"]["strength"] - a["yahoo"]["strength"]) == pytest.approx(want, abs=0.01)
    assert R.CLOCKS == {"worlds": 80, "usual": 0.28, "most": 0.51, "over": 32}


def test_the_second_report(same_goods):
    text = R.side_lines(json.loads(json.dumps(same_goods[0])))
    assert [t for t in text if t.startswith("**表")] == ["**表 3: 同じ期間・同じコストで並べた、EA の決まりの成績**", "**表 3 の続き: 2 つの値段の似ぐあい**"]
    whole = "\n".join(text)
    assert "EA の設定は変えない" in whole and "本番に進む条件も変えない" in whole
    plain(whole)
    assert "フィリップ 0.82" in whole and "Yahoo の先物 0.05" in whole and "1 割ほど大きく出ていた" in whole      # くらべる元の数字
    assert "最後の 90 日のスプレッドのまん中" in whole and "今の設定に入っている" not in whole
    assert whole.index("- 4 商品まとめた強さ") < whole.index("80 回のうち 32 回") and "平均 0.28" in whole and "10 回に 9 回は 0.51 より小さい" in whole
    assert "値段の中身がちがうとは言えない" in whole
    assert "ちがいの多くは消える（全部ではない。下の例を見る）" in whole and "ちがいは消える。" not in whole


# --------------------------------------------------------------------------- 手元のファイルから（フィリップと同じ形の、作ったデータ）
def write_files(root, yahoo_too=True):
    """フィリップの 1 時間足（日本時間・土曜の朝まで）と、同じ中身から作った Yahoo の日足。"""
    from cfdbot.data import load_mt5_csv

    from .test_demo_check_phillip import SYMS, _write_h1

    data = root / "data"
    data.mkdir()
    for name, (sym, price, dvol, digits, mon, seed) in SYMS.items():
        path = data / f"{name}_H1.csv"
        _write_h1(path, mon, price, dvol, digits, seed)
        if yahoo_too:
            h = load_mt5_csv(path, server_tz=9)
            day = h["close"].groupby(h.index.tz_convert("America/New_York").normalize().tz_localize(None)).last()
            day = day[day.index.weekday < 5]
            before = pd.bdate_range("2000-01-03", day.index[0] - pd.Timedelta(days=1))
            noise = np.random.default_rng(seed).normal(0, dvol, len(before))
            old = pd.Series(day.iloc[0] * np.exp(np.cumsum(noise[::-1])[::-1]), index=before)
            c = pd.concat([old, day])
            o = c.shift(1).fillna(c)
            out = data / "context" / "yahoo"
            out.mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"date": c.index.strftime("%Y-%m-%d"), "open": o.to_numpy(), "high": np.maximum(o, c).to_numpy(), "low": np.minimum(o, c).to_numpy(),
                          "close": c.to_numpy()}).to_csv(out / f"fut_{sym.lower()}.csv", index=False)
    return data


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return write_files(tmp_path_factory.mktemp("sides"))


def test_the_third_table_from_files(files):
    got = R.compute_sides(files)
    assert got["bars"]["broker"] > got["bars"]["yahoo"] + 40                                  # 土曜の朝の短い足の分
    assert got["last"] in ("2026-10-13", "2026-10-14") and got["first"] > "2024-12"
    for r in got["rows"]:
        assert 0.3 < r["alike"] < 0.95 < r["alike5"] + 0.15                                   # 足の終わりが 7〜8 時間ちがう分、1 日では似にくく、5 日では似る
        assert 0.0002 < r["cost"] < 0.01
    plain("\n".join(R.side_lines(got)))


def test_the_cost_is_the_last_90_days_and_the_same_in_both_tables(files):
    from cfdbot.ax import trendsplit as T

    here = {r["key"]: r["cost"] for r in R.compute_sides(files)["rows"]}
    there = {r["key"]: r["round"] for r in T.compute(files)["sides"][1]["rows"]}
    assert here == pytest.approx(there)
    s = R.broker_setup(str(files))
    for k, got in here.items():
        fine, inst = s.ds.frames[k][s.ds.file_timeframes(k)[0]], s.period_b.instruments[k]
        last = fine[fine.index >= fine.index[-1] - pd.Timedelta(days=90)]
        assert got == pytest.approx((last["spread"].median() * inst.point_size + 2 * inst.slippage) / last["close"].median())


def test_missing_files_say_what_to_do(tmp_path, files):
    with pytest.raises(A.NotReady, match="cfd context"):
        R.compute_sides(tmp_path)
    ctx = tmp_path / "data" / "context" / "yahoo"
    ctx.mkdir(parents=True)
    for p in (files / "context" / "yahoo").glob("*.csv"):
        (ctx / p.name).write_bytes(p.read_bytes())
    with pytest.raises(A.NotReady, match="フィリップの値段が無い（GOLD・SILVER・WTI・BRENT）"):
        R.compute_sides(tmp_path / "data")


def test_the_parts_are_ready_for_the_script():
    assert [(p.number, p.item) for p in R.PARTS] == [("3.1", "AX-6"), ("3.2", "総点検 A2")]
