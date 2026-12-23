"""フィリップと Yahoo の食い違いを、段に分ける表（総点検 A2 の続き）。docs/arxiv_calc.md 3.3。どれも作ったデータ。"""

import json

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import cuts as C
from cfdbot.ax import rolls as R
from cfdbot.instruments import get_instruments
from cfdbot.study import load_picks
from cfdbot.train.dataset import Dataset

from .test_ax_rolls import close_bars, hourly, plain, two_clocks, write_files

SPAN = {"start": "2021-01-04", "end": "2023-03-31"}
SEED = 3


def utc(frames):
    return {k: f.set_axis(f.index.tz_convert("UTC")) for k, f in frames.items()}


def compare(yahoo=None, hours=(0, 12), seed=SEED, span=SPAN):
    broker, same = two_clocks(seed, **span)
    insts = {k: v for k, v in get_instruments("phillip").items() if k in broker}
    return C.compare(broker, yahoo or same, utc(hourly(seed, **span)), dict.fromkeys(broker, 0.001), load_picks(R.FINAL), insts, R.account(),
                     pd.Timestamp("2021-06-01"), hours=hours)


def afternoon(seed, span):
    """中身が同じ Yahoo の日足の、終わりの値段だけを、ニューヨークの午後の値段（金・銀は 14 時、原油の 2 つは 15 時）にしたもの。清算値の形。"""
    _, yahoo = two_clocks(seed, **span)
    for k, b in hourly(seed, **span).items():
        end = b["close"][b.index.hour == (13 if k in ("GOLD", "SILVER") else 14)]
        end.index = (end.index + pd.Timedelta(hours=6)).normalize().tz_localize(None)
        new = end.reindex(R.bar_days(yahoo[k].index)).to_numpy()
        yahoo[k]["close"] = np.where(np.isnan(new), yahoo[k]["close"], new)
    return yahoo


@pytest.fixture(scope="module")
def same_goods():
    return compare(hours=(0, 7, 12))


# --------------------------------------------------------------------------- 切り方
def test_the_new_york_cut_has_the_same_days_as_yahoo():
    _, yahoo = two_clocks(SEED, **SPAN)
    for k, f in utc(hourly(SEED, **SPAN)).items():
        pd.testing.assert_frame_equal(C.new_york(f), yahoo[k], check_freq=False, check_names=False)


def test_an_hour_after_five_in_new_york_stays_in_the_day_that_is_ending():
    """ニューヨークの 17 時台に足があっても、Yahoo と同じ 18 時で切る（17 時で切ると、次の日に入り、金曜の後に 1 本だけの足ができる）。"""
    h = hourly(SEED, **SPAN)["WTI"]
    late = h[h.index.hour == 16]                                                              # 17 時台に、前の値段のままの足を足す（中身は何も変わらない）
    late = late.assign(**dict.fromkeys(("open", "high", "low"), late["close"])).set_axis(late.index + pd.Timedelta(hours=1))
    both = pd.concat([h, late]).sort_index()
    a, b = (C.new_york(f.set_axis(f.index.tz_convert("UTC"))) for f in (h, both))
    pd.testing.assert_frame_equal(a, b, check_freq=False)


def test_a_bar_just_before_the_sunday_start_goes_into_monday():
    """日曜の 17 時台（冬の、日本時間の月曜 7 時台）に足があっても、1 本だけの日（金曜がもう 1 本ある形）を作らず、月曜の始まりに入れる。"""
    h = hourly(SEED, **SPAN)["WTI"]
    start = h[(h.index.dayofweek == 6) & (h.index.hour == 18)]
    for minutes in ((60,), (60, 45, 30, 15)):                                                 # 1 時間足でも、それより細かい足でも
        early = [start.assign(**dict.fromkeys(("high", "low", "close"), start["open"])).set_axis(start.index - pd.Timedelta(minutes=m)) for m in minutes]
        both = pd.concat([h, *early]).sort_index()
        a, b = (C.new_york(f.set_axis(f.index.tz_convert("UTC"))) for f in (h, both))
        assert len(both) > len(h) + 100 * len(minutes)
        pd.testing.assert_frame_equal(a, b, check_freq=False)


def test_the_cut_at_midnight_is_the_one_in_use_and_the_others_start_at_their_hour():
    broker, _ = two_clocks(SEED, **SPAN)
    f = utc(hourly(SEED, **SPAN))["WTI"]
    pd.testing.assert_frame_equal(C.cut(f, 0), broker["WTI"], check_freq=False, check_names=False)
    for h in (1, 9, 23):
        g = C.cut(f, h)
        assert set(g.index.tz_convert("Asia/Tokyo").hour) == {h}
        assert g["high"].max() == f["high"].max() and g["close"].iloc[-1] == f["close"].iloc[-1]
        assert R.bar_days(g.index).dayofweek.max() == 4                                       # どの切り方でも、週末の足は、金曜の続き


# --------------------------------------------------------------------------- 段ごとのちがい
def test_with_the_same_goods_only_the_clock_step_can_move(same_goods):
    s = same_goods["steps"]
    assert list(s) == ["broker", "clock", "close", "yahoo"] and list(s["broker"]) == ["all", "GOLD", "SILVER", "WTI", "BRENT"]
    for k in s["broker"]:
        assert s["clock"][k]["trades"] == s["close"][k]["trades"] == s["yahoo"][k]["trades"]
        assert s["clock"][k]["strength"] == pytest.approx(s["close"][k]["strength"], abs=1e-6) == pytest.approx(s["yahoo"][k]["strength"], abs=1e-6)
    assert s["broker"]["all"] != s["clock"]["all"]
    for r in same_goods["rows"]:
        assert r["alike"] == pytest.approx(1) and r["width"] == pytest.approx(1) and r["narrow"] == r["wide"] == 0


def test_the_first_and_last_steps_are_those_of_the_third_table(same_goods):
    broker, yahoo = two_clocks(SEED, **SPAN)
    insts = {k: v for k, v in get_instruments("phillip").items() if k in broker}
    t = R.side_by_side(broker, yahoo, dict.fromkeys(broker, 0.001), load_picks(R.FINAL), insts, R.account(), pd.Timestamp("2021-06-01"))
    assert same_goods["steps"]["broker"]["all"] == t["all"]["broker"] and same_goods["steps"]["yahoo"]["all"] == t["all"]["yahoo"]
    assert (same_goods["first"], same_goods["last"]) == (t["first"], t["last"])
    assert same_goods["cuts"][0] == same_goods["steps"]["broker"]["all"]                      # 0 時の切り方 ＝ 今の切り方
    assert len({x["strength"] for x in same_goods["cuts"]}) == 3


def test_narrow_days_in_yahoo_move_only_the_last_step(same_goods):
    _, yahoo = two_clocks(SEED, **SPAN)
    for f in yahoo.values():                                                                  # 高値・安値が、始値・終値のすぐ外までしか無い足
        top, low = f[["open", "close"]].max(axis=1), f[["open", "close"]].min(axis=1)
        f["high"], f["low"] = top + 0.2 * (f["high"] - top), low - 0.2 * (low - f["low"])
    got = compare(yahoo)["steps"]
    assert got["clock"]["all"]["trades"] == got["close"]["all"]["trades"]
    assert got["clock"]["all"]["strength"] == pytest.approx(got["close"]["all"]["strength"], abs=1e-6)
    assert got["yahoo"]["all"]["strength"] != pytest.approx(got["close"]["all"]["strength"], abs=0.01)
    r = C.widths(C.new_york(utc(hourly(SEED, **SPAN))["WTI"]), yahoo["WTI"], pd.Timestamp("2021-06-01"))
    assert 0.5 < r["width"] < 0.75 and r["narrow"] > 0.2 and r["wide"] == 0


def test_gaps_in_the_end_prices_move_only_the_middle_step():
    _, yahoo = two_clocks(SEED, **SPAN)
    for k, f in yahoo.items():
        month = (R.bar_days(f.index) - pd.Timedelta(days=19)).to_period("M").astype("int64")
        step = np.exp(-0.02 * (month - month[0]).to_numpy())                                  # 毎月 20 日に、2% ずつ下がる段差
        yahoo[k] = f.mul(step, axis=0)
    got = compare(yahoo)["steps"]
    assert got["close"]["all"]["trades"] == got["yahoo"]["all"]["trades"]
    assert got["close"]["all"]["strength"] == pytest.approx(got["yahoo"]["all"]["strength"], abs=1e-6)
    assert abs(got["close"]["all"]["strength"] - got["clock"]["all"]["strength"]) > 0.05


def test_when_only_the_end_price_differs_the_third_step_is_already_yahoo():
    """Yahoo の終わりの値段だけが、別の時刻（午後の清算値など）の値段のとき。日中の値段は同じなので、ちがいは、全部 3 段目に出る。"""
    _, yahoo = two_clocks(SEED, **SPAN)
    for k, f in yahoo.items():
        end = f["close"].to_numpy(copy=True)
        end[2::10] *= 1.012
        end[7::10] *= 0.988
        g = f.assign(close=end)
        yahoo[k] = g.assign(high=g.max(axis=1), low=g.min(axis=1))
    got = compare(yahoo)["steps"]
    for k in got["close"]:
        assert got["close"][k]["trades"] == got["yahoo"][k]["trades"] and got["close"][k]["strength"] == pytest.approx(got["yahoo"][k]["strength"], abs=1e-6)
    assert abs(got["close"]["all"]["strength"] - got["clock"]["all"]["strength"]) > 0.01


def test_the_end_price_is_replaced_and_only_the_level_moves_the_rest_of_the_day():
    days = pd.bdate_range("2024-03-04", periods=12)
    bars = close_bars(pd.Series(100.0, index=days))
    bars["high"], bars["low"] = 102.0, 98.0
    end = np.full(12, 100.0)
    end[3], end[5] = 101.0, 103.0                                                             # 1 日だけのちがい（終わりの時刻がちがう分）
    end[8:] = 97.0                                                                            # ここから後は、別の契約の値段（水準のちがい）
    f = C.other_end(pd.Series(end, index=days).drop(days[10]), bars)
    want = np.tile([100.0, 102.0, 98.0, 100.0], (8, 1))
    want[3, 3], want[5, 1], want[5, 3] = 101.0, 103.0, 103.0                                  # 終わりの値段が日中の幅の外なら、幅を広げる
    np.testing.assert_allclose(f.to_numpy(), np.vstack([want, np.tile([97.0, 98.94, 95.06, 97.0], (3, 1))]))
    assert R.bar_days(f.index).tolist() == [d for d in days if d != days[10]]                 # 両方にある日だけ


def test_the_widths_by_hand():
    days = pd.bdate_range("2024-03-04", periods=4)
    _, y = two_clocks(SEED, start="2024-02-26", end="2024-03-08")
    f = y["WTI"][R.bar_days(y["WTI"].index).isin(days)].copy()
    f[["open", "high", "low", "close"]] = [[100, 101, 99, 100]] * 4
    g = f.copy()
    g[["high", "low"]] = [[101, 99], [100.4, 99.8], [103, 98], [101, 99]]                     # 値幅は 2・0.6・5・2（フィリップは、いつも 2）
    r = C.widths(f, g, days[0])
    assert r == {"width": pytest.approx(9.6 / 8), "narrow": 0.25, "wide": 0.25}
    assert C.widths(f, g, days[2])["narrow"] == 0


# --------------------------------------------------------------------------- 読み方
@pytest.mark.parametrize("values, want", [
    ((0.77, 0.10, 0.00, -0.31), "「足を切る時刻」"),
    ((0.77, 0.70, 0.60, -0.31), "「日中の始値・高値・安値」"),
    ((0.77, 0.80, -0.20, -0.31), "「1 日の終わりの値段」"),
    ((0.77, 0.40, 0.05, -0.31), "どれか 1 つの理由には、しぼれない"),                             # いちばん大きい段でも、食い違いの半分に届かない
    ((0.77, 1.40, 1.30, 0.40), "「日中の始値・高値・安値」"),                                    # 逆向きの段は、理由に数えない
    ((0.77, 1.77, 1.00, 0.40), "「1 日の終わりの値段」"),
    ((0.77, 0.52, 0.45, 0.37), "どれか 1 つの理由には、しぼれない"),                             # 食い違いの半分をこえても、0.3 に届かない
    ((0.40, 0.65, 0.35, 0.15), "0.3 より小さい"),
    ((0.77, None, 0.1, 0.0), "数えられない"),
])
def test_the_reading_of_the_steps(values, want):
    text = C.step_word(dict(zip(C.STEPS, values)))
    assert want in text
    assert text.count("「") <= 1


def test_the_line_for_a_main_reason_is_just_as_stated():
    assert "いちばんの理由と読む" in C.step_word(dict(zip(C.STEPS, (0.6, 0.3, 0.15, 0.0))))      # ちょうど 0.3 で、ちょうど半分
    assert "しぼれない" in C.step_word(dict(zip(C.STEPS, (0.6, 0.31, 0.15, 0.0))))


def test_a_main_reason_that_luck_alone_could_make_says_so():
    assert "運だけかもしれない" in C.step_word(dict(zip(C.STEPS, (0.77, 0.27, 0.20, 0.0))))      # 時刻の段は、運だけで 0.55 くらいまで動く
    assert "運だけかもしれない" not in C.step_word(dict(zip(C.STEPS, (0.77, 0.10, 0.0, -0.31))))
    assert "運だけかもしれない" in C.step_word(dict(zip(C.STEPS, (0.77, 0.70, 0.30, 0.0))))      # 終わりの値段の段は 0.41 くらいまで
    assert "運だけかもしれない" not in C.step_word(dict(zip(C.STEPS, (0.77, 0.70, 0.25, 0.0))))
    edge = C.step_word(dict(zip(C.STEPS, (0.77, 0.77, 0.3551, 0.3))))                          # 目安のすぐ外は、同じ 0.41 に見えないように
    assert "（0.4149）" in edge and "運だけかもしれない" not in edge
    assert "運だけかもしれない" in C.step_word(dict(zip(C.STEPS, (0.77, 0.77, 0.36, 0.3))))      # ちょうど 0.41 は、目安の内側


def test_a_step_bigger_than_the_whole_says_why():
    """逆向きの段があると、いちばん大きい段は、全体より大きくなる。数えまちがいに見えないように、理由を添える。"""
    assert "（1.50。逆向きの段もあるので、全体より大きい）" in C.step_word(dict(zip(C.STEPS, (0.77, 1.90, 0.40, 0.37))))
    assert "逆向き" not in C.step_word(dict(zip(C.STEPS, (0.77, 0.10, 0.0, -0.31))))


def test_the_stated_luck_of_the_steps_comes_from_the_same_made_up_goods():
    """報告に書いた数字は、afternoon(1000)〜(1199) の 200 回で出した（3 分ほどかかるので、ここでは 1 回だけ、同じ数が出るかを見張る）。"""
    assert C.STEP_LUCK == {"worlds": 200, "clock": 0.55, "close": 0.41, "yahoo": 0.31, "apart": 71, "most": 0.89, "named": 50, "past": 20}
    got = compare(afternoon(1000, {}), hours=(0,), seed=1000, span={})["steps"]
    assert [got[s]["all"]["strength"] for s in C.STEPS] == pytest.approx([0.8407, 0.8808, 0.7566, 0.4991], abs=1e-4)


def test_a_size_that_would_round_onto_the_other_side_of_the_line_is_written_in_full():
    assert "食い違いは 0.2970 で、0.3 より小さい" in C.step_word(dict(zip(C.STEPS, (0.6, 0.5, 0.4, 0.303))))
    assert "いちばん大きい段でも 0.2985。" in C.step_word(dict(zip(C.STEPS, (0.6, 0.3015, 0.15, 0.0))))
    assert "低い時刻の差は 0.9130。" in C.spread_word([0.0, 0.913]) and "低い時刻の差は 0.91。" in C.spread_word([0.0, 0.91])


def test_the_reading_of_the_hours():
    text = C.hour_word([0.7, 0.1, 0.2, 0.4])
    assert "平均 0.35" in text and "上から 1 番目" in text and "0.35 高い" in text
    assert "上から 2 番目" in C.hour_word([0.3, 0.1, 0.4]) and "0.10 低い" in C.hour_word([0.1, 0.2, 0.3])
    assert "数えられない" in C.hour_word([0.7, None])
    assert "平均 0.35 と、ほぼ同じ。" in C.hour_word([0.352, 0.35, 0.35])


@pytest.mark.parametrize("values, want", [((0.2, 1.11, 0.5), "運と見分けられない"), ((0.2, 1.12, 0.5), "運だけでは出にくい幅"), ((0.2, None), "数えられない")])
def test_the_reading_of_how_far_apart_the_hours_are(values, want):
    text = C.spread_word(list(values))
    assert want in text and ("0.40〜0.91" in text or want == "数えられない")
    assert "いちばん大きかった回をこえないので" in C.spread_word([1.0, 1.2])                       # 0.20 は「0.40〜0.91 の幅の中」ではない


def test_a_step_that_does_not_move_says_so():
    assert (C.move(0.004), C.move(-0.004), C.move(-0.006), C.move(0.31)) == ("ほぼ同じ", "ほぼ同じ", "0.01 低い", "0.31 高い")


# --------------------------------------------------------------------------- 報告
def test_the_report(same_goods):
    whole = "\n".join(C.lines(json.loads(json.dumps(same_goods))))
    plain(whole)
    assert [t for t in whole.splitlines() if t.startswith("**表")] == [
        "**表 4: 値段の作りを、1 つずつ Yahoo に替えていく**", "**表 4 の続き: 切る時刻をそろえたときの、2 つの値段の似ぐあい**", "**表 5: 足を切る時刻だけを、24 通りに変える（フィリップの値段）**"]
    assert "いちばん良い時刻を選ばない" in whole and "EA の設定は変えない" in whole and "本番に進む条件も変えない" in whole
    assert "ふつう 0.71" in whole and "0.40〜0.91" in whole and "0.17" in whole and "0.35" in whole
    assert "0 時 " in whole and "12 時 " in whole
    assert "土曜の朝の短い足も無くなり" in whole and "2 割" in whole                              # 2 段目で変わるのは、時刻だけではない
    assert "前に書き写した 8.3.2 とは、少しちがう" in whole                                       # 値段の控えが新しくなったとき
    assert "20 回に 19 回は、足を切る時刻 0.55、1 日の終わりの値段 0.41、日中の始値・高値・安値 0.31 より小さい" in whole and "200 回のうち 71 回" in whole
    assert "いちばん大きい回で 0.89" in whole and "うち 50 回は、どれかの段が「いちばんの理由」と出た（その 20 回は、上の目安もこえていた）" in whole


def test_the_stated_luck_of_the_hours_comes_from_the_same_made_up_goods():
    """報告に書いた数字は、hourly(0)〜(19) を 24 通りに切って出した（5 分ほどかかるので、ここでは 1 回の 2 つの時刻だけ、同じ数が出るかを見張る）。"""
    assert C.HOUR_LUCK == {"worlds": 20, "usual": 0.71, "least": 0.40, "most": 0.91, "off": 0.17, "far": 0.35}
    f = utc(hourly(0))
    insts = {k: v for k, v in get_instruments("phillip").items() if k in f}
    on = R.Bench(load_picks(R.FINAL), insts, R.account(), dict.fromkeys(f, 0.001), dict.fromkeys(f, pd.Timestamp("2021-01-01")), pd.Timestamp("2026-10-12"), pd.Timestamp("2021-06-01"))
    got = [R.score(on.run(on.prices({k: C.cut(x, h) for k, x in f.items()}), on.picks))["strength"] for h in (0, 12)]
    assert got == pytest.approx([-0.0749813, 0.0906549], abs=1e-6)


# --------------------------------------------------------------------------- 手元のファイルから
def test_the_tables_from_files(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "HOURS", (0, 7))
    data = write_files(tmp_path)
    got = C.compute(data)
    third = R.compute_sides(data)
    assert got["steps"]["broker"]["all"] == third["all"]["broker"] and got["steps"]["yahoo"]["all"] == third["all"]["yahoo"]
    assert got["cuts"][0] == third["all"]["broker"] and got["hours"] == [0, 7]
    plain("\n".join(C.lines(got)))


def test_without_hourly_prices_it_says_so():
    days = pd.date_range("2024-01-01", periods=5, freq="1D", tz="UTC")
    f = pd.DataFrame({c: 1.0 for c in ("open", "high", "low", "close")}, index=days)
    fine = f.set_axis(pd.date_range("2024-01-01", periods=5, freq="5min", tz="UTC"))
    ds = Dataset({"GOLD": {"D1": f, "H4": f}, "WTI": {"M5": fine, "H1": f, "D1": f}}, None, ["D1"])
    assert C.fine_prices(ds, "WTI") is f                                                      # 1 時間足があれば、それ（今の日足の作り方と同じ）
    with pytest.raises(A.NotReady, match="金の 1 時間足が無い"):
        C.fine_prices(ds, "GOLD")


def test_the_part_is_ready_for_the_script():
    assert [(p.number, p.item) for p in C.PARTS] == [("3.3", "総点検 A2 の続き")]
