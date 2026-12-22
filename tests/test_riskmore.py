"""リスクの点検の足した分（cfdbot/riskmore.py）。docs/risk_plan.md 8.5〜8.7。作ったデータだけ。期待する数字は手で出したもの。"""

import numpy as np
import pandas as pd
import pytest

from cfdbot import riskmore as M
from cfdbot.wide import base


def ends(n, start="2000-01-31"):
    return pd.date_range(start, periods=n, freq="ME")


# --------------------------------------------------------------------------- 8.5 ありえた別の道
def test_the_registered_numbers():
    assert M.SHARES == (0.5, 0.6, 0.7, 0.8, 1.0) and M.BLOCKS == (12, 36, 60) and M.MAIN == 36
    assert (M.YEARS, M.PATHS, M.SEED, M.SHIFT) == (20, 10_000, 20261222, 0.02)
    assert (M.SOURCES, M.SOURCE_BLOCK, M.SOURCE_PATHS) == (200, 60, 1_000)


def test_block_paths_are_runs_of_consecutive_months_that_wrap_around():
    r = np.arange(10, dtype=float)                                # 月の番号そのもの
    p = M.block_paths(r, months=12, block=5, n=200, rng=np.random.default_rng(1))
    assert p.shape == (200, 12)
    for row in p[:50]:
        for s in (0, 5):                                          # 5 か月ずつのかたまりの中は、続いた月（9 の次は 0）
            assert np.array_equal(row[s:s + 5], (row[s] + np.arange(5)) % 10)
        assert row[11] == (row[10] + 1) % 10                      # 最後のかたまりは途中で切れる
    assert set(np.unique(p[:, 0])) == set(range(10))              # かたまりの始まりは、どの月も選ばれる


def test_share_paths_go_back_to_the_share_every_twelve_months():
    paths = np.zeros((1, 25))
    paths[0, 0], paths[0, 12] = 1.0, -0.5                         # 1 か月目に株が 2 倍、13 か月目に半分
    v = M.share_paths(paths, 0.5)[0]
    # 1 か月目: 株 1.0・預金 0.5 = 1.5。12 か月目の終わりに 0.75 ずつに戻す。13 か月目: 0.375 + 0.75 = 1.125
    assert v[0] == pytest.approx(1.5) and v[11] == pytest.approx(1.5) and v[12] == pytest.approx(1.125) and v[24] == pytest.approx(1.125)
    # 戻さなければ 13 か月目は 0.5 + 0.5 = 1.0 になる
    assert M.share_paths(paths, 1.0)[0, 12] == pytest.approx(1.0)
    paths[0, 1] = -0.5                                            # 半分になるのが 2 か月目なら、まだ戻していないので 0.5 + 0.5 = 1.0（毎月戻していれば 1.125）
    assert M.share_paths(paths, 0.5)[0, 1] == pytest.approx(1.0)


def test_deepest_fall_counts_the_starting_value_as_a_peak():
    v = np.array([[0.8, 1.2, 0.6, 0.9], [1.1, 1.2, 1.3, 1.4], [0.5, 0.7, 0.9, 1.0]])
    assert M.deepest(v).tolist() == pytest.approx([0.5, 0.0, 0.5])


def test_other_ways_of_a_market_that_never_moves_never_fall():
    t = M.other_ways(np.zeros(120), n=50)
    assert set(t) == set(M.SHARES)
    assert t[0.7] == {"mid": 0.0, "bad": 0.0, "over50": 0.0, "half": 0.0, "left": 0.0, "below": 0.0}


def test_share_paths_can_be_left_alone():
    paths = np.zeros((1, 25))
    paths[0, 0], paths[0, 12] = 1.0, -0.5
    v = M.share_paths(paths, 0.5, back=False)[0]                  # 戻さないので、13 か月目は株 0.5・預金 0.5
    assert v[0] == pytest.approx(1.5) and v[11] == pytest.approx(1.5) and v[12] == pytest.approx(1.0)


def test_half_of_the_start_is_not_the_same_as_half_from_the_top():
    r = np.r_[np.full(120, 0.02), -0.6, np.zeros(119)]            # 大きく増えた後に 6 割下がる
    t = M.other_ways(np.r_[r], n=400, shares=(1.0,))[1.0]
    assert t["over50"] > 0.5 > t["half"]                          # 高い所からは半分になっても、始めの額の半分は割らない道が多い


def test_left_alone_falls_deeper_after_a_long_rise():
    r = np.r_[np.full(200, 0.01), np.full(20, -0.05), np.zeros(20)]
    t = M.other_ways(r, n=400, shares=(0.6,))[0.6]
    assert t["left"] > t["over50"]


def test_the_band_comes_from_redrawing_the_history_itself():
    rng = np.random.default_rng(3)
    r = rng.normal(0.004, 0.05, 600)
    b = M.band(r, shares=(0.7, 1.0), sources=40, n=100)
    assert set(b) == {0.7, 1.0} and all(0 <= lo <= hi <= 1 for lo, hi in b.values()) and b[1.0][0] < b[1.0][1]
    assert b == M.band(r, shares=(0.7, 1.0), sources=40, n=100)   # 種は固定
    flat = M.band(np.zeros(600), shares=(0.7,), sources=40, n=50)
    assert flat[0.7] == (0.0, 0.0)


def test_the_band_leaves_out_one_in_twenty_on_each_side():
    assert M.edges(np.arange(1, 201)) == (10, 191)                # 小さいほうから 10 番目と、大きいほうから 10 番目


def test_other_ways_get_deeper_with_more_stock_and_are_repeatable():
    rng = np.random.default_rng(3)
    r = rng.normal(0.004, 0.05, 600)
    a, b = M.other_ways(r, n=400), M.other_ways(r, n=400)
    assert a == b                                                 # 乱数の種は固定
    mids = [a[s]["mid"] for s in M.SHARES]
    assert mids == sorted(mids) and a[1.0]["over50"] >= a[0.5]["over50"]
    assert all(a[s]["bad"] >= a[s]["mid"] for s in M.SHARES)


def test_the_first_table_counts_what_its_headings_say(monkeypatch):
    """100 本の道: 1 か月目に 0.5%・1.5%・…・99.5% 下がり、1 本おきに、2 か月目に元の高さへ戻る。"""
    fall = (np.arange(100) + 0.5) / 100
    paths = np.zeros((100, 240))
    paths[:, 0] = -fall
    paths[::2, 1] = 1 / (1 - fall[::2]) - 1
    monkeypatch.setattr(M, "block_paths", lambda *a, **k: paths)
    t = M.other_ways(np.zeros(12), shares=(1.0,))[1.0]
    assert t["mid"] == pytest.approx(0.50) and t["bad"] == pytest.approx(0.9455)   # 悪いほうから 20 本に 1 本（94.5% と 95.5% の間）
    assert (t["over50"], t["half"]) == pytest.approx((0.50, 0.50))
    assert t["below"] == pytest.approx(0.50)                      # 20 年後に元本を割っている道だけ。途中で割って、戻った道は入れない


def test_the_band_is_wide_when_the_history_has_only_one_big_fall():
    r = np.r_[np.full(300, 0.005), np.full(12, -0.08), np.full(348, 0.005)]        # 55 年に 1 回だけの大きな下げ
    lo, hi = M.band(r, shares=(1.0,), sources=40, n=200)[1.0]
    assert lo < 0.05 and hi > 0.45                                # 引き直した記録には、1 回も入らないことも、何回も入ることもある


# --------------------------------------------------------------------------- 8.6 混ぜた形
def test_mix_value_starts_at_one_and_goes_back_at_the_end_of_december():
    idx = pd.to_datetime(["2001-11-30", "2001-12-31", "2002-01-31"])
    r = pd.DataFrame({"株": [1.0, 0.0, -0.5], "金": [0.0, 1.0, 0.0]}, index=idx)
    v, held = M.mix_value(r, pd.Timestamp("2001-10-31"), lambda when: {"株": 0.5, "金": 0.25})
    # 始め: 株 0.5・金 0.25・預金 0.25。11 月: 株 1.0 → 1.5。12 月: 金 0.5 → 1.75 → 戻す（株 0.875・金 0.4375・預金 0.4375）。1 月: 株 0.4375 → 1.3125
    assert v.tolist() == pytest.approx([1.0, 1.5, 1.75, 1.3125]) and v.index[0] == pd.Timestamp("2001-10-31")
    assert [w["株"] for w in held] == [0.5, 0.5]                  # 始めと 12 月末の 2 回決めた


def test_every_form_is_named_after_its_weights():
    for name, w in (*M.MIX_GOLD, *M.MIX_BOND):
        if w is not None:
            said = {k: int(n) / 100 for k, n in (part.split(" ") for part in name.split("・"))}
            assert {k: x for k, x in said.items() if k != "預金"} == w and sum(said.values()) == pytest.approx(1.0), name


def test_the_mixes_are_seen_in_yen():
    day = pd.bdate_range("2020-01-01", "2020-03-31")
    rate = pd.Series(np.where(day.month == 1, 100.0, 110.0), index=day)
    r = M._yen_changes({"株": pd.Series(50.0, index=day)}, rate)
    assert r["株"].dropna().tolist() == pytest.approx([0.10])     # ドルで動かなくても、1 ドルが 1 割高くなれば、円では 1 割増える


def test_the_gap_between_the_two_golds_is_yearly():
    fund = pd.Series(1.01 ** np.arange(38) * np.resize([1.0, 1.02], 38), index=ends(38))      # 終わりの月は数えないので、変化率は 36 か月 ＝ 3 年
    gold = fund * 1.001 ** np.arange(38)                          # 先物のほうが、月に 0.1% ずつ多く上がる
    assert M._gold_check(gold, fund)["gap"] == pytest.approx(1.01 ** 12 * (1.001 ** 12 - 1))


def test_the_registered_numbers_of_the_mixes_and_the_leverage():
    """8.6・8.7 の決めた数。変えるときは、文書を先に直す。"""
    assert (M.START_GOLD, M.START_BOND, M.GOLD_LINK, M.VOL_WINDOW, M.CLOSE) == ("2000-08", "2005-12", 0.95, 36, 0.05)
    assert (M.TIMES, M.SPREAD, M.TRADING_DAYS, M.APART_MIN) == ((1.0, 1.5, 2.0), 0.005, 252, 2.0)
    assert list(M.EPISODES.values()) == [("2000-09", "2003-12"), ("2007-06", "2009-12"), ("2020-01", "2020-12"), ("2022-01", "2022-12")]


def test_worst_fall_names_the_top_and_the_bottom():
    v = pd.Series([1.0, 1.5, 1.2, 1.6, 0.8, 2.0], index=ends(6))
    w = M.worst_fall(v)
    assert w["depth"] == pytest.approx(0.5) and w["peak"] == ends(6)[3] and w["trough"] == ends(6)[4]


def test_worst_fall_of_a_rising_series_is_zero():
    assert M.worst_fall(pd.Series([1.0, 1.1, 1.2], index=ends(3)))["depth"] == 0.0


def test_episode_looks_only_inside_the_window_and_counts_the_month_before_as_a_peak():
    v = pd.Series([2.0, 1.0, 1.0, 0.8, 0.9, 0.1], index=ends(6))  # 2000-01〜06
    assert M.episode(v, "2000-03", "2000-05") == pytest.approx(0.2)            # 2 月末の 1.0 から 4 月末の 0.8
    assert np.isnan(M.episode(v, "1999-01", "1999-12"))                       # 値の無い時期
    assert np.isnan(M.episode(v, "1999-06", "2000-03"))                       # 途中から始まる時期は出さない


def test_inverse_vol_gives_less_to_what_moves_more_and_uses_only_the_past():
    idx = ends(48)
    s = np.tile([1.0, -1.0], 24)
    r = pd.DataFrame({"株": 0.04 * s, "金": 0.02 * s, "米国債": 0.01 * s}, index=idx)
    w = M.inverse_vol(r, idx[40], window=36)
    assert sum(w.values()) == pytest.approx(1.0) and w["金"] == pytest.approx(2 * w["株"]) and w["米国債"] == pytest.approx(4 * w["株"])
    later = r.copy()
    later.iloc[41:] = 0.5                                         # 決める日より後の値を変えても、割合は変わらない
    assert M.inverse_vol(later, idx[40], window=36) == pytest.approx(w)
    with pytest.raises(base.NotReady):
        M.inverse_vol(r, idx[30], window=36)                      # 36 か月に届かない


# --------------------------------------------------------------------------- 8.7 借りて大きく持つ
def test_lever_multiplies_each_day_and_takes_the_borrowing_cost():
    d = pd.Series([100.0, 110.0, 99.0], index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]))
    one = M.lever(d, 1.0, 0.05)
    two = M.lever(d, 2.0, 0.252)                                  # 1 日 0.1% の費用が、借りた 1 倍分にかかる
    assert one.tolist() == pytest.approx([1.0, 1.1, 0.99])       # 借りていなければ費用は無い
    assert two.tolist() == pytest.approx([1.0, 1.199, 1.199 * (1 - 0.2 - 0.001)])


def test_lever_takes_a_rate_for_each_day():
    d = pd.Series([100.0, 100.0, 100.0], index=pd.to_datetime(["2020-01-31", "2020-02-03", "2020-02-04"]))
    cost = pd.Series([0.0, 0.252, 0.0], index=d.index)
    assert M.lever(d, 2.0, cost).tolist() == pytest.approx([1.0, 0.999, 0.999])


def test_a_leveraged_value_never_goes_below_zero():
    d = pd.Series([100.0, 40.0, 80.0], index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]))
    assert M.lever(d, 2.0, 0.0).tolist() == pytest.approx([1.0, 0.0, 0.0])      # −60% の 2 倍は −120% → 0 で終わり


def test_the_exchange_rate_counts_once_whatever_the_leverage():
    day = pd.bdate_range("2020-01-01", "2020-03-31")
    rate = pd.Series(np.where(day.month == 1, 100.0, 80.0), index=day)
    b = M._lever_block("x", pd.Series(50.0, index=day), rate, 0.0)
    assert [x["depth"] for x in b["rows"].values()] == pytest.approx([0.2, 0.2, 0.2])      # 円が 2 割高くなれば、どの倍率でも 2 割の下げ


def test_years_to_recover_counts_from_the_top_before_the_deepest_fall():
    v = pd.Series([1.0, 2.0, 0.5, 1.0, 1.5, 2.0, 3.0], index=ends(7))
    assert M.years_to_recover(v) == pytest.approx(4 / 12)         # 2000-02 の 2.0 に 2000-06 に戻った
    assert M.years_to_recover(v.iloc[:5]) is None                 # まだ戻っていない


# --------------------------------------------------------------------------- 手元のファイルから
def write_data(root, seed=1, gold_end="2026-10-05"):
    """手元にあるはずの 5 つのファイルを、作り物で置く（始まりは本物に合わせる）。"""
    rng = np.random.default_rng(seed)
    data = root / "data"
    for d in ("stocks", "wide/fred", "context/yahoo"):
        (data / d).mkdir(parents=True, exist_ok=True)

    def walk(start, end, vol, drift=0.0003):
        idx = pd.bdate_range(start, end)
        return pd.Series(100 * np.exp(np.cumsum(rng.normal(drift, vol, len(idx)))), index=idx)

    spx, nk = walk("1950-01-03", "2026-11-17", 0.01), walk("1965-01-05", "2026-11-17", 0.012)
    pd.DataFrame({"^GSPC": spx, "^N225": nk}).to_csv(data / "stocks" / "misc_close.csv")
    fx = walk("1971-01-04", "2026-11-13", 0.006, 0.0)
    pd.DataFrame({"observation_date": fx.index.strftime("%Y-%m-%d"), "DEXJPUS": fx.to_numpy()}).to_csv(data / "wide/fred/DEXJPUS.csv", index=False)
    months = pd.date_range("1964-06-01", "2026-10-01", freq="MS")
    pd.DataFrame({"observation_date": months.strftime("%Y-%m-%d"), "IR3TIB01USM156N": 4.0}).to_csv(data / "wide/fred/IR3TIB01USM156N.csv", index=False)
    gold = walk("2000-08-30", "2026-11-17", 0.011)
    starts = {"SPY": "1993-01-29", "EFA": "2001-08-27", "IEF": "2002-07-30", "VNQ": "2004-09-29"}
    etf = {k: walk(s, "2026-11-17", 0.01 if k != "IEF" else 0.004) for k, s in starts.items()}
    etf["GLD"] = gold["2004-11-18":] / 10
    t = pd.DataFrame(etf)[["SPY", "EFA", "IEF", "GLD", "VNQ"]]
    t["^IRX"] = 3.0
    t.index.name = "date"
    t.to_csv(data / "wide" / "w1_close.csv")
    g = gold[:gold_end]
    pd.DataFrame({"date": g.index.strftime("%Y-%m-%d"), "open": g.to_numpy(), "high": g.to_numpy(), "low": g.to_numpy(),
                  "close": g.to_numpy(), "volume": 1, "tz": "America/New_York"}).to_csv(data / "context/yahoo/fut_gold.csv", index=False)
    return data


@pytest.fixture()
def few_paths(monkeypatch):
    monkeypatch.setattr(M, "PATHS", 200)
    monkeypatch.setattr(M, "SOURCES", 20)
    monkeypatch.setattr(M, "SOURCE_PATHS", 50)


def test_run_fills_the_three_parts_with_the_registered_periods(tmp_path, few_paths):
    res = M.run(write_data(tmp_path))
    w = res["ways"]
    assert w["start"] == pd.Timestamp("1971-02-28") and w["end"] == pd.Timestamp("2026-10-31")      # 変化率は 2 か月目から
    assert set(w["main"]) == set(M.SHARES) and set(w["real"]) == set(M.SHARES)
    assert list(w["others"]) == [12, 36, 60, "lower", "higher", "left"] and w["others"][36] == {s: w["main"][s]["over50"] for s in M.SHARES}
    assert w["others"]["left"] == {s: w["main"][s]["left"] for s in M.SHARES}
    assert all(w["others"]["lower"][s] >= w["others"]["higher"][s] for s in M.SHARES)
    assert set(w["band"]) == set(M.SHARES)
    assert all(0 < w["real"][s]["mid"] <= w["real"][s]["worst"] and w["real"][s]["n"] == 35 for s in M.SHARES)   # 1972〜2006 年の初めに持ち始めた回
    assert all(w["nikkei"][s]["n"] == 41 and 0 <= w["nikkei"][s]["over50"] <= 1 and w["nikkei"][s]["worst"] > 0 for s in M.SHARES)
    one, two = res["mixes"]
    assert one["start"] == pd.Timestamp("2000-08-31") and two["start"] == pd.Timestamp("2005-12-31")
    assert one["end"] == two["end"] == pd.Timestamp("2026-09-30")                                  # 金の先物が 10-05 までなので、9 月末まで
    assert len(one["rows"]) == 7 and len(two["rows"]) == 9 and "株 60・米国債 10・預金 30" in two["rows"]
    g = res["gold"]
    assert abs(g["gap"]) < 1e-9 and abs(g["most"][1]) < 1e-9 and g["link"] == pytest.approx(1.0)                 # 作り物の金の ETF は、先物の 10 分の 1 そのもの
    assert g["low"][1] < 0 < g["high"][1] and g["high"][0] < pd.Timestamp("2004-11-01") > g["low"][0]
    names = [b["name"] for b in res["lever"]]
    assert names == ["① 配当込みの米国株", "② 配当なしの S&P500", "③ 日経平均", M.SAME_SPAN]
    assert all(set(b["rows"]) == {1.0, 1.5, 2.0} for b in res["lever"])
    a, c, d, b = res["lever"]
    assert a["start"] == b["start"] == pd.Timestamp("1993-01-31") and c["start"] == pd.Timestamp("1971-01-31")   # 配当の大きさを見る分は、① と同じ期間
    assert all(x["short"] is None for y in (a, b) for x in y["rows"].values())                                    # 33 年ぶんでは、20 年の回は数えない
    assert all(x["short"]["n"] > 400 for y in (c, d) for x in y["rows"].values()) and a["apart"] is None
    assert c["apart"] == pytest.approx(55.75 / 20, abs=0.02) and d["apart"] == pytest.approx(61.8 / 20, abs=0.02)
    assert res["skipped"] == {}


def test_a_missing_file_only_drops_its_own_part(tmp_path, few_paths):
    data = write_data(tmp_path)
    (data / "context/yahoo/fut_gold.csv").unlink()
    res = M.run(data)
    assert res["ways"] and res["lever"] and list(res["skipped"]) == ["金を混ぜた形"]
    one, two = res["mixes"]                                                                          # 金の入らない形は、どちらの表も出る
    assert list(one["rows"]) == ["株 70・預金 30", "株 60・預金 40", "株 100"] and one["start"] == pd.Timestamp("2000-08-31")
    assert list(two["rows"]) == ["株 70・預金 30", "株 70・米国債 10・預金 20", "株 70・米国債 20・預金 10", "株 60・預金 40", "株 60・米国債 10・預金 30", "株 100"]


def test_gold_that_starts_too_late_for_one_table_is_kept_in_the_other(tmp_path, few_paths):
    data = write_data(tmp_path)
    p = data / "context/yahoo/fut_gold.csv"
    g = pd.read_csv(p)
    g[g["date"] >= "2001-03-01"].to_csv(p, index=False)
    res = M.run(data)
    assert len(res["mixes"][0]["rows"]) == 3 and len(res["mixes"][1]["rows"]) == 9 and "2000-08" in res["skipped"]["金を混ぜた形"]


def test_the_ways_are_in_yen_and_the_real_path_is_the_one_of_chapter_two(tmp_path, few_paths):
    from cfdbot import riskcheck as R
    data = write_data(tmp_path)
    w, two = M._ways_part(data), R.run(data)["mix"][R.VIEWS["yen"]]["rows"]
    for s in M.SHARES:                                            # 「実際の道」は、2 章の「円で見た場合・年 1 回、12 月末に必ず戻す」と同じ数字
        assert (w["real"][s]["mid"], w["real"][s]["worst"]) == pytest.approx((two[s]["yearly"]["dd_median"], two[s]["yearly"]["dd_worst"]))
    x = R.in_yen(R.month_ends(R.read_index(data, R.STOCK)["1971-01-01":]), R.read_usdjpy(data)).pct_change().dropna().to_numpy()
    for key, r in (("lower", x - 0.02 / 12), ("higher", x + 0.02 / 12)):      # 年 2 ポイントを、12 か月に割って足し引きする
        assert w["others"][key] == {s: t["over50"] for s, t in M.other_ways(r).items()}
    nk = R.month_ends(R.read_index(data, "^N225")["1965-01-01":])
    assert [w["nikkei"][s]["over50"] for s in M.SHARES] == [(R.windows(nk, s, "yearly")["max_dd"] >= 0.5).mean() for s in M.SHARES]


def test_the_borrowing_cost_is_the_rate_plus_half_a_point(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(M, "_lever_block", lambda name, daily, usdjpy, cost: got.append((name, cost)))
    M._lever_part(write_data(tmp_path))
    assert len(got) == 4 and all((c == 0.0) if "日経平均" in name else (c.to_numpy() == pytest.approx(0.045)) for name, c in got)      # 作り物の金利は年 4.0%。日経平均は 0 と置く


def test_gold_that_does_not_move_with_the_gold_fund_is_not_used(tmp_path, few_paths):
    data = write_data(tmp_path)
    p = data / "context/yahoo/fut_gold.csv"
    g = pd.read_csv(p)
    g["close"] = 100 * np.exp(np.cumsum(np.random.default_rng(9).normal(0, 0.01, len(g))))         # 別の値動き
    g.to_csv(p, index=False)
    res = M.run(data)
    assert "0.95" in res["skipped"]["金を混ぜた形"]


def test_the_steady_mix_holds_less_of_what_moves_more(tmp_path, few_paths):
    two = M.run(write_data(tmp_path))["mixes"][1]
    w = two["weights"]
    assert sum(w.values()) == pytest.approx(1.0) and w["米国債"] > w["金"]                          # 作り物の米国債は、ふれが小さい


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_under(lines, head):
    """head で始まる見出しの行と、その下の行（区切りの行のほか）。"""
    k = next(k for k, x in enumerate(lines) if x.startswith(head))
    n = next(n for n in range(k, len(lines)) if not lines[n].startswith("|"))
    return cells(lines[k]), [cells(x) for x in lines[k + 2:n]]


def test_report_shows_the_three_parts_and_judges_nothing(tmp_path, few_paths):
    text = "\n".join(M.report_lines(M.run(write_data(tmp_path))))
    for head in ("## 4. 下げの深さを「ありえた別の道」で見る", "## 5. 金・米国債を混ぜた形", "## 6. 借りて大きく持った形の下げ"):
        assert head in text
    assert "持つことは勧めない" in text and "使えそう" not in text and "使えない" not in text and "nan" not in text
    assert sum(t.startswith("| 株 60% |") for t in text.splitlines()) == 3                          # 表 1・表 2 と、日経平均の実際の道
    for must in ("これから起きる確率ではない", "それまでのいちばん高い所から", "切れて", "5 ポイントより小さければ", "円高に弱く", "預金は混ぜない", "だいぶ多めに出る", "甘め"):
        assert must in text, must
    assert not any(t.startswith("| 60% |") for t in text.splitlines())                               # 2 章の行と混ざらない


def test_chapter_four_says_where_to_look_and_never_tells_to_sell(tmp_path, few_paths):
    res = M.run(write_data(tmp_path))
    for n, key in enumerate((12, 36, 60, "lower", "higher", "left")):
        res["ways"]["others"][key] = {s: 0.11 + n / 100 for s in M.SHARES}
    res["ways"]["main"][0.5].update(mid=0.31, bad=0.41, over50=0.11, half=0.21, below=0.22)
    res["ways"]["band"][0.5], res["ways"]["real"][0.5] = (0.001, 0.34), {"n": 35, "mid": 0.28, "worst": 0.44, "over50": 0.0}
    lines = M.report_lines(res)
    four = "\n".join(lines[: next(k for k, x in enumerate(lines) if x.startswith("## 5."))])
    assert four.index("**見る所**") < four.index("| 株の割合 |") and "全体が 5 割減るまで" in four and "右はし" in four and "この 2 つの間" in four
    head, rows = table_under(lines, "| 株の割合 | いちばん深い下げ: ")
    assert head == ["株の割合", *("いちばん深い下げ: " + x for x in ("実際の道（20 年の回）のまん中", "実際の道の最悪", "並べ替えた道のまん中", "悪いほうから 20 本に 1 本の道")),
                    "**全体が 5 割以上減る道**（材料の記録しだいで動く幅）", "途中で、始めの額の半分を割った道", "20 年後に元本を割っている道"]
    assert rows[0] == ["株 50%", "28%", "44%", "31%", "41%", "**11%**（1% 未満〜34%）", "21%", "22%"] and len(rows) == 5
    head, rows = table_under(lines, "| 株の割合 | かたまり")
    assert head == ["株の割合", "かたまりの長さを 12・36・60 か月に変えると", "株の値上がりが、過去よりさらに年 2 ポイント低かったら",
                    "年 2 ポイント高かったら（配当を入れた場合の、控えめの目安）", "1 度も戻さなかったら"]
    assert rows[0] == ["株 50%", "11%〜13%", "14%", "15%", "16%"]
    for must in ("深さ", "10 回に 6〜8 回", "本当のほうが大きい側", "「悪くてもここまで」と読まない", "上げない", "持っている株は売らない", "新しく入れるお金を、預金のほうに回す", "NISA の個別株は入っていない",
                 "「起きない」という意味ではない"):
        assert must in four, must
    assert "考える材料" not in four and "4 割以上" not in four
    look = next(x for x in lines if x.startswith("**見る所**"))
    assert "米国の指数だけなら" in look and "個別株" in look and "悪くなることがある" in look           # 自分の数字を、指数だけの表より安心に読まない
    assert "「いちばん深い下げ」の 4 列" in four and "太字から右の 3 列" in four and "左の 4 列" not in four
    ways = next(x for x in lines if x.startswith("- 「20 年後に元本を割っている道」"))
    assert "1 章・6 章" in ways and "数え方が違う" in ways and "どちらかが間違いなのではない" in ways and "安心" in ways and "「20 年持って元本を割った」" not in ways                             # 1 章の 0% と、4 章の 0% でない数字が、食い違って見える


def test_chapter_five_answers_in_one_line_and_shows_no_gains(tmp_path, few_paths):
    res = M.run(write_data(tmp_path))
    one, two = res["mixes"]
    for name, x in one["rows"].items():
        x["depth"] = {"株 70・預金 30": 0.210, "株 70・金 10・預金 20": 0.224, "株 70・金 20・預金 10": 0.252, "株 60・預金 40": 0.19, "株 60・金 10・預金 30": 0.20, "株 60・金 20・預金 20": 0.25}.get(name, 0.5)
    lines = M.report_lines(res)
    five = lines[next(k for k, x in enumerate(lines) if x.startswith("## 5.")): next(k for k, x in enumerate(lines) if x.startswith("## 6."))]
    text = "\n".join(five)
    assert "年率（参考）" not in text and "1 年のふれ" not in text and "儲けの数字は出さない" in text and "sd" not in one["rows"]["株 100"] and "annual" not in one["rows"]["株 100"]
    answer = next(x for x in five if x.startswith("- **株 70 の形どうし"))
    assert "いちばん大きくて 4.2 ポイント" in answer and "差は無いと読む" in answer
    answer = next(x for x in five if x.startswith("- **株 60 の形どうし"))
    assert "いちばん大きくて 6.0 ポイント" in answer and "差は無い" not in answer and "替える、の勧めではない" in answer
    heads = [cells(x) for x in five if x.startswith("| 形 |")]
    assert len(heads) == 2 and all("下げ" in c for h in heads for c in h[1:])                          # % だけの列が「その年に増えた割合」に見えないように、どの列の名前にも「下げ」
    deep = next(x for x in five if x.startswith("表の % は、どれも"))
    assert "山から底まで" in deep and "増えた割合ではない" in deep and "右の列は、その時期の中だけ" in deep and text.index(deep) < text.index("| 形 |")      # 左の列は、全部の期間で見た深さ
    steady = next(x for x in five if x.startswith(f"- {M.STEADY}"))
    assert "値動きの小さいものほど多く持つ" in steady and "株が少ない" in steady and "良いとは読まない" in steady
    assert "月末の値" in text and "月の途中の下げは入っていない" in text and "2020 年は、とくに浅く出る" in text      # 短い間に大きく下げて、月末までに少し戻した年
    gold = next(k for k, x in enumerate(five) if x.startswith("- 金の先物の点検"))
    assert not any(x.startswith("- ") for x in five[gold + 1:]) and "ドルで見て" in five[gold]            # 指令役が見る行は、章の終わりに


def test_the_answer_agrees_with_the_number_it_shows():
    def answer(gap):
        return M._answers({"株 70・預金 30": {"depth": 0.2}, "株 70・金 10・預金 20": {"depth": 0.2 + gap}, "株 100": {"depth": 0.9}})
    assert "4.9 ポイント" in answer(0.049)[0] and "差は無いと読む" in answer(0.049)[0]
    assert "5.0 ポイント" in answer(0.04996)[0] and "差は無い" not in answer(0.04996)[0]              # 「5.0 ポイント」と出しながら「5 より小さい」とは言わない
    assert len(answer(0.1)) == 1                                                                      # 1 つしか無い割合（株 100）は、くらべない


def test_chapter_six_says_that_zero_is_not_a_comfort(tmp_path, few_paths):
    lines = M.report_lines(M.run(write_data(tmp_path)))
    head, rows = table_under(lines, "| 株 | 倍率 |")
    assert len(rows) == 9 and {r[0][:1] for r in rows} == {"①", "②", "③"} and all(r[4] == "数えない" for r in rows[:3])
    assert all("（別々の 20 年は 3 つ分ほどしか無い）" in r[4] and "回。" not in r[4] for r in rows[3:])
    six = "\n".join(lines[next(k for k, x in enumerate(lines) if x.startswith("## 6.")):])
    assert "安心の印ではない" in six and "20 年持てば安心" in six and "どの回も 2013 年以降に終わる" in six
    assert "月末の値で測った深さ" in six and "月の途中は、もっと深い" in six
    size = next(x for x in lines if x.startswith("- 配当の大きさ"))
    assert size.count("%") == 6 and "S&P500 で数えると" in size                                                                       # 1・1.5・2 倍の、配当なしと配当込み


def test_report_says_what_could_not_be_counted(tmp_path, few_paths):
    data = write_data(tmp_path)
    for f in ("wide/w1_close.csv", "context/yahoo/fut_gold.csv", "wide/fred/IR3TIB01USM156N.csv"):
        (data / f).unlink()
    text = "\n".join(M.report_lines(M.run(data)))
    assert text.count("数えられなかった") >= 2 and "日経平均" in text


def test_shares_of_paths_are_shown_in_words_a_person_can_picture():
    assert M._ways(0.0) == "0%" and M._ways(0.0004) == M._ways(0.005) == "1% 未満" and M._ways(0.0051) == "1%" and M._ways(0.034) == "3%" and M._ways(1.0) == "100%"


# --------------------------------------------------------------------------- ./cfd riskcheck につなぐ
def test_the_tool_adds_the_new_parts_after_the_old_ones(tmp_path, few_paths, capsys):
    from tests.test_riskcheck import load_script
    data = write_data(tmp_path)
    path = load_script().main(["--data", str(data), "--out", str(tmp_path / "out")])
    text = path.read_text(encoding="utf-8")
    heads = [t for t in text.splitlines() if t.startswith("## ")]
    assert [h[:5] for h in heads] == ["## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6."]
    assert "ありえた別の道" in capsys.readouterr().out


def test_the_tool_still_works_with_only_the_old_files(tmp_path, few_paths):
    import shutil
    from tests.test_riskcheck import load_script
    data = write_data(tmp_path)
    shutil.rmtree(data / "wide")
    shutil.rmtree(data / "context")
    text = load_script().main(["--data", str(data), "--out", str(tmp_path / "out")]).read_text(encoding="utf-8")
    assert "## 1. 持つ年数ごとの元本割れ" in text and "数えられなかった" in text and "| ③ 日経平均 " in text
