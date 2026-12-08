"""生存者バイアスを取り除いた確かめ直しの計算の部品（docs/survivorship.md 4.1〜4.3・8.2・8.3・8.8）。作ったデータだけで確かめる。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import recheck as R
from cfdbot import stocks as ST
from cfdbot import stocks_short as H
from cfdbot import survivorship as S
from cfdbot.agents import evaluator as E
from cfdbot.agents import extra as X
from cfdbot.agents import selector

FAST = dict(H.GBM_PARAMS, max_iter=30, min_samples_leaf=200)


def quiet(_: str) -> None:
    return None


def plain(days: int = 420, names: int = 60, seed: int = 0, start: str = "2009-01-05") -> tuple[pd.DataFrame, pd.DataFrame]:
    """誰も消えない・毎日値段のある世界（始値・終値）。"""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=days)
    close = 1000 * np.cumprod(1 + 0.015 * rng.standard_normal((days, names)), axis=0)
    before = np.vstack([np.full((1, names), 1000.0), close[:-1]])
    open_ = before * (1 + 0.005 * rng.standard_normal((days, names)))
    cols = [f"{1000 + i}0" for i in range(names)]
    return pd.DataFrame(open_, idx, cols), pd.DataFrame(close, idx, cols)


def make(open_: pd.DataFrame, close: pd.DataFrame, pit=None, now=None, **kw) -> R.World:
    everyone = pd.DataFrame(True, index=close.index, columns=close.columns)
    return R.World(open=open_, close=close, ret=kw.pop("ret", None) or S.returns(open_, close),
                   pit=everyone if pit is None else pit, now=everyone if now is None else now, **kw)


def mask(close: pd.DataFrame, value: bool = False) -> pd.DataFrame:
    return pd.DataFrame(value, index=close.index, columns=close.columns)


# --------------------------------------------------------------------------- 元のプログラムと同じ答えになること
def test_the_inputs_are_the_original_ones_when_everyone_is_a_member_and_nothing_is_missing():
    open_, close = plain(330, 12)
    open_.iloc[:100, 3], close.iloc[:100, 3] = np.nan, np.nan            # 途中から上場した会社
    names, x = R.inputs(make(open_, close), mask(close, True))
    names0, x0 = H.features(open_, close)
    assert names == names0 and x.shape == x0.shape == (330, 12, 24)
    np.testing.assert_allclose(x, x0, atol=1e-6, equal_nan=True)


def test_the_answers_are_the_original_ones_in_the_plain_world():
    open_, close = plain(60, 12)
    w = make(open_, close)
    y = R.answers(w, R.eligible(w, w.pit))
    y0 = H.targets(open_, close)[1]
    np.testing.assert_allclose(y.iloc[1:], y0.iloc[1:], atol=1e-9, equal_nan=True)
    assert y.iloc[0].isna().all() and y.iloc[-5:].isna().all().all()     # 最初の日は売買できない。先が 5 日に足りない所は無い


def test_the_whole_chain_gives_the_original_books_in_the_plain_world():
    open_, close = plain(520, 60)
    w = make(open_, close)
    a = R.arm(w, R.scores(w, w.pit, params=FAST, log=quiet), R.eligible(w, w.pit), draws=3)
    score0 = selector.H.walk_forward(*_original(open_, close), embargo=H.EMBARGO, params=FAST, log=quiet)
    tradable = close.notna() & H.parts(open_, close)["night"].notna()
    sel0 = H.top_share(score0, tradable)
    pnl0 = H.weights_pnl(H.parts(open_, close)["cc"], H.cohort_weights(sel0), H.COST)
    assert sel0.sum() > 500 and (a["sel"] == sel0).all()
    m = pnl0.index >= R.START
    np.testing.assert_allclose(a["pnl"]["d"][m], pnl0["d"][m], atol=1e-12)
    np.testing.assert_allclose(a["d"], ST.month_sum(pnl0["d"][m]), atol=1e-12)
    assert a["real"] == pytest.approx(pnl0["gross"][m].mean()) and len(a["null"]) == 3 and 0 <= a["placebo"] <= 1


def test_scores_are_given_only_to_members_that_can_be_traded_that_day():
    open_, close = plain(330, 60)
    day = close.index.get_loc(pd.Timestamp("2010-03-01"))
    open_.iloc[day, 4], close.iloc[day, 4] = np.nan, np.nan               # 対象の会社に、取引の無い日
    pit = mask(close, True)
    pit.iloc[:, 59] = False
    score = R.scores(make(open_, close, pit=pit), pit, params=FAST, log=quiet)
    year = score.loc["2010"]
    assert score.loc[:"2009"].isna().all().all() and year[close.columns[59]].isna().all()
    assert np.isnan(score.iloc[day, 4]) and year.drop(columns=close.columns[59]).notna().sum().sum() == year.shape[0] * 59 - 1


def _original(open_: pd.DataFrame, close: pd.DataFrame):
    _, x = H.features(open_, close)
    return x, H.targets(open_, close)[1], (close.notna() & H.parts(open_, close)["night"].notna()).to_numpy()


def test_the_profit_is_counted_like_the_original_when_the_benchmark_is_everyone():
    open_, close = plain(80, 9)
    cc = H.parts(open_, close)["cc"]
    sel = np.zeros(close.shape, dtype=bool)
    sel[10:60, :3] = True
    w = H.cohort_weights(sel)
    ours = R.pnl(S.returns(open_, close)["cc"].to_numpy(), w, R.bench(cc.to_numpy(), cc.notna().to_numpy()), H.COST, index=close.index)
    pd.testing.assert_frame_equal(ours, H.weights_pnl(cc, w, H.COST), check_exact=False, atol=1e-12)


def test_the_volume_inputs_are_the_original_ones_when_the_turnover_is_price_times_volume():
    open_, close = plain(320, 8)
    rng = np.random.default_rng(1)
    volume = pd.DataFrame(rng.integers(0, 5000, close.shape).astype(float), close.index, close.columns)
    volume.iloc[5:9, 2] = 0.0                                             # 売買の無い日
    w = make(open_, close, volume=volume, value=close * volume)
    ours, theirs = R.volume_inputs(w), X.volume_features(w.ret["cc"], close, volume)
    assert list(ours) == list(theirs) == ["turnover_60", "vol_shock_1", "vol_shock_5", "amihud_60", "vol_trend"]
    for k in ours:
        pd.testing.assert_frame_equal(ours[k], theirs[k], check_exact=False, rtol=1e-9)
    twice = R.volume_inputs(replace(w, value=2 * close * volume))         # 売買代金は、渡された値をそのまま使う（終値 × 出来高で作り直さない）
    pd.testing.assert_frame_equal(twice["turnover_60"], 2 * ours["turnover_60"], check_exact=False, rtol=1e-9)
    pd.testing.assert_frame_equal(twice["amihud_60"], ours["amihud_60"] / 2, check_exact=False, rtol=1e-9)
    pd.testing.assert_frame_equal(twice["vol_shock_1"], ours["vol_shock_1"], check_exact=False, rtol=1e-9)


# --------------------------------------------------------------------------- その日の対象の中だけで取る（8.2 の 1・2）
def test_ranks_and_market_averages_use_only_that_days_members():
    open_, close = plain(40, 10)
    close.iloc[20:, 9] *= 3.0                                             # 対象の外の会社が大きく動いても
    open_.iloc[21:, 9] *= 3.0
    pit = mask(close, True)
    pit.iloc[:, 9] = False
    names, x = R.inputs(make(open_, close, pit=pit), pit)
    _, x9 = R.inputs(make(open_.iloc[:, :9], close.iloc[:, :9]), pit.iloc[:, :9])
    np.testing.assert_allclose(x[:, :9], x9, atol=1e-6, equal_nan=True)   # 対象の 9 社の入力は、その会社がいない世界と同じ
    assert np.isnan(x[:, 9, :names.index("mkt_gap")]).all()               # 対象の外の会社には、会社ごとの入力（順位）が付かない
    w = make(open_, close, pit=pit)
    y = R.answers(w, R.eligible(w, pit))
    assert y.iloc[:, 9].isna().all() and y.iloc[1:-5, :9].notna().all().all()


def test_prices_from_before_joining_are_used_but_rows_start_at_joining():
    open_, close = plain(300, 12)
    pit = mask(close, True)
    pit.iloc[:280, 0] = False                                             # 280 日目に対象に入る会社
    w = make(open_, close, pit=pit)
    names, x = R.inputs(w, pit)
    i = names.index("ret_250")
    assert np.isnan(x[:280, 0, i]).all() and np.isfinite(x[280:, 0, i]).all()     # 入った日から、250 日の窓がもう使える
    assert not R.eligible(w, pit).iloc[:280, 0].any() and R.eligible(w, pit).iloc[280:, 0].all()


def test_a_day_without_trade_keeps_the_windows_alive_and_takes_the_company_out_for_that_day():
    open_, close = plain(40, 10)
    open_.iloc[30, 4], close.iloc[30, 4] = np.nan, np.nan
    w = make(open_, close)
    names, x = R.inputs(w, w.pit)
    i = names.index("night_5")
    assert np.isnan(x[30, 4, i]) and np.isfinite(x[31:36, 4, i]).all()    # その日は順位に入らない。次の日からは、窓が欠けない
    assert np.isfinite(x[31:38, 4, names.index("ret_5")]).all()           # 前の終値は、取引の無い日をまたいで持ち越す
    assert not R.eligible(w, w.pit).iloc[30, 4]
    assert R.inputs(make(open_, close), w.pit)[1][30, :, names.index("mkt_gap")][0] == pytest.approx(
        float(w.ret["night"].iloc[30].drop(close.columns[4]).mean()))


def test_inputs_never_look_across_a_code_that_was_reused():
    open_, close = plain(430, 10)
    open_.iloc[100:170, 2], close.iloc[100:170, 2] = np.nan, np.nan       # 70 営業日あいて、同じコードに別の会社
    close.iloc[170:, 2] *= 5.0
    open_.iloc[170:, 2] *= 5.0
    w = make(open_, close)
    names, x = R.inputs(w, w.pit)
    for k in H.WINDOWS:
        i = names.index(f"ret_{k}")
        assert np.isnan(x[170:171 + k, 2, i]).all() and np.isfinite(x[171 + k, 2, i])
    assert np.isnan(x[170, 2, names.index("gap")]) and np.isfinite(x[171, 2, names.index("gap")])
    i = names.index("high_dist")
    assert np.isnan(x[170:420, 2, i]).all() and np.isfinite(x[420, 2, i])  # 250 日たつまで、前の会社の高値と比べない


def test_the_benchmark_is_the_mean_of_members_priced_that_day():
    r = np.array([[0.01, 0.03, np.nan, 0.50], [0.02, np.nan, 0.04, 0.50]])
    elig = np.array([[True, True, False, False], [True, False, True, False]])
    np.testing.assert_allclose(R.bench(r, elig), [0.02, 0.03])
    assert R.bench(r, np.zeros_like(elig))[0] == 0.0


def test_a_holding_stays_in_the_book_after_it_leaves_the_universe_or_the_market():
    open_, close = plain(30, 8)
    close.iloc[12:, 0], open_.iloc[12:, 0] = np.nan, np.nan               # 0 番は 12 日目から上場をやめる
    pit = mask(close, True)
    pit.iloc[11:, 1] = False                                              # 1 番は 11 日目に対象から外れる
    w = make(open_, close, pit=pit)
    elig = R.eligible(w, pit).to_numpy()
    sel = np.zeros(close.shape, dtype=bool)
    sel[10, [0, 1]] = True                                                # 10 日目の引けで 2 社を買う（5 日持つ）
    p = R.book(w, sel, elig, cost=0.0)
    r = w.ret["cc_div"].to_numpy()
    b = R.bench(r, elig)
    for t in range(11, 16):
        own = (np.nan_to_num(r[t, 0]) + r[t, 1]) / 2 / 5
        assert p["gross"].iloc[t] == pytest.approx(own - 0.2 * b[t])
    assert r[11, 0] != 0 and np.nan_to_num(r[12:16, 0]).sum() == 0        # 最後の値段の日までは値動きを受け、その後は現金
    assert not elig[11:, 1].any() and p["invested"].iloc[11:16].tolist() == pytest.approx([0.2] * 5)
    assert p["gross"].iloc[16:].abs().sum() == 0 and p["turnover"].iloc[16] == pytest.approx(0.1)


def test_random_books_are_drawn_from_that_days_members_only():
    open_, close = plain(520, 70)
    pit = mask(close, True)
    pit.iloc[:, 60:] = False
    w = make(open_, close, pit=pit)
    elig = R.eligible(w, pit)
    score = pd.DataFrame(np.random.default_rng(3).standard_normal(close.shape), close.index, close.columns).where(elig)
    score.iloc[:260] = np.nan
    seen = []
    orig = H.random_like

    def spy(sel, tradable, rng):
        out = orig(sel, tradable, rng)
        seen.append(out)
        return out

    R.H.random_like, a = spy, None
    try:
        a = R.arm(w, score, elig, draws=4)
    finally:
        R.H.random_like = orig
    assert len(seen) == 4 and all((s.sum(axis=1) == a["sel"].sum(axis=1)).all() and not s[:, 60:].any() for s in seen)
    assert a["sel"].sum(axis=1).max() == 6 and not a["sel"][:, 60:].any()         # 上位 10% は、対象 60 社の中の 6 社


def test_the_monthly_series_starts_with_the_first_month_that_has_a_position():
    open_, close = plain(520, 60)
    w = make(open_, close)
    elig = R.eligible(w, w.pit)
    score = pd.DataFrame(np.random.default_rng(3).standard_normal(close.shape), close.index, close.columns).where(elig)
    score.loc[:"2010-03-09"] = np.nan                                     # 点数は 2010-03-10 から
    a = R.arm(w, score, elig, draws=2)
    assert a["d"].index[0] == pd.Timestamp("2010-03-31") and a["daily"].index[0] == pd.Timestamp("2010-01-01")
    assert a["pnl"]["turnover"].loc[:"2010-03-10"].sum() == 0 and a["pnl"]["turnover"].loc["2010-03-11"] == pytest.approx(0.1)
    assert a["pnl"]["d"].loc["2010-03-11"] == pytest.approx(a["pnl"]["gross"].loc["2010-03-11"] - H.COST * 0.1)   # 往復 0.10% × 入れ替えた割合


# --------------------------------------------------------------------------- 対照（今の 490 社）
def test_the_control_universe_is_the_last_run_of_a_current_code_on_days_that_have_a_universe():
    _, close = plain(200, 5)
    close.iloc[40:120, 1] = np.nan                                        # 1 番のコードは、前に別の会社が使っていた
    close.iloc[150:, 2] = np.nan                                          # 2 番は今の一覧にあるが、途中で値段が無くなった
    current = np.array([True, True, True, False, False])
    days = np.ones(200, dtype=bool)
    days[:10] = False                                                     # その時点の対象がまだ無い日
    now = R.control_members(close, current, days)
    assert not now.iloc[:10].any().any() and now.iloc[10:, 0].all()
    assert not now.iloc[:120, 1].any() and now.iloc[120:, 1].all()
    assert now.iloc[10:, 2].all() and not now.iloc[:, 3:].any().any()


# --------------------------------------------------------------------------- 使っていない会社での確認・偏りの大きさ・判定
def _confirm_world(days: int = 320, names: int = 80):
    open_, close = plain(days, names, start="2010-01-04")
    now = mask(close, True)
    now.iloc[:, 40:] = False                                              # 後ろの 40 社は、今の一覧に無い会社
    return make(open_, close, now=now)


def test_the_confirmation_compares_the_picks_outside_todays_list_with_random_ones_from_the_same_pool():
    w = _confirm_world()
    elig = R.eligible(w, w.pit)
    fx = R.forward_excess(w.r, R.bench(w.r, elig.to_numpy()))
    good = np.zeros(w.close.shape, dtype=bool)
    order = np.argsort(-np.nan_to_num(fx[:, 40:], nan=-9), axis=1)
    np.put_along_axis(good[:, 40:], order[:, :4], True, axis=1)            # 外の会社のうち、その後 5 日が良かった 4 社（答えを見た選び方）
    good[:, :3] = True                                                    # 今の一覧の会社は、選んでいても数えない
    good &= elig.to_numpy()
    c = R.confirm(w, good, elig, draws=40)
    assert c["status"] == "通る" and c["share"] == 1.0 and c["names"] == 40
    assert c["days"] == int((good[:, 40:] & np.isfinite(fx[:, 40:])).sum()) and c["real"] > c["null"].max()
    bad = np.zeros_like(good)
    np.put_along_axis(bad[:, 40:], order[:, -4:], True, axis=1)
    assert R.confirm(w, bad & elig.to_numpy(), elig, draws=40)["status"] == "通らない"


def test_the_random_picks_of_the_confirmation_come_from_outside_todays_list_only():
    open_, close = plain(320, 80, start="2010-01-04")
    drift = 1.004 ** np.arange(320)[:, None]                              # 今の一覧に無い 40 社は、どれも毎日 0.4% ずつ余計に上がる
    close.iloc[:, 40:] *= drift
    open_.iloc[:, 40:] *= np.vstack([np.ones((1, 1)), drift[:-1]])
    now = mask(close, True)
    now.iloc[:, 40:] = False
    w = make(open_, close, now=now)
    elig = R.eligible(w, w.pit)
    sel = np.zeros(close.shape, dtype=bool)
    for i in range(4):
        sel[np.arange(320), 40 + (np.arange(320) + 3 * i) % 40] = True     # 外の会社から、順番に 4 社ずつ（選び方に腕は無い）
    c = R.confirm(w, sel & elig.to_numpy(), elig, draws=60)
    fx = R.forward_excess(w.r, R.bench(w.r, elig.to_numpy()))
    assert np.nanmean(fx[:, 40:]) > 0.008 and np.nanmean(fx[:, :40]) < -0.008
    assert c["status"] == "通らない" and 0.05 < c["share"] < 0.95 and c["names"] == 40   # 全部の会社と比べれば良く見えるが、同じ外の会社と比べれば並


def test_the_confirmation_counts_only_days_in_the_judged_period_and_with_five_days_ahead():
    open_, close = plain(320, 80, start="2009-09-01")                     # 2009 年の 88 営業日を含む
    now = mask(close, True)
    now.iloc[:, 40:] = False
    w = make(open_, close, now=now)
    elig = R.eligible(w, w.pit)
    sel = np.zeros(close.shape, dtype=bool)
    sel[:, 40:44] = True
    first = int(close.index.searchsorted(pd.Timestamp(R.START)))
    c = R.confirm(w, sel & elig.to_numpy(), elig, draws=5)
    assert first == 88 and c["days"] == 4 * (320 - first - 5) and c["pool"] == 40 * (320 - first - 5)


def test_the_confirmation_gives_no_verdict_when_there_are_too_few_picks_or_companies():
    w = _confirm_world()
    elig = R.eligible(w, w.pit)
    few_names = np.zeros(w.close.shape, dtype=bool)
    few_names[:, 40:60] = True                                            # 20 社だけ（30 社に届かない）
    assert R.confirm(w, few_names & elig.to_numpy(), elig, draws=5)["status"] == "判定できない"
    few_days = np.zeros(w.close.shape, dtype=bool)
    few_days[50:60, 40:80] = True                                         # 延べ 400（500 に届かない）
    c = R.confirm(w, few_days & elig.to_numpy(), elig, draws=5)
    assert c["status"] == "判定できない" and c["days"] == 400 and c["names"] == 40
    enough = np.zeros(w.close.shape, dtype=bool)
    enough[50:63, 40:80] = True
    assert R.confirm(w, enough & elig.to_numpy(), elig, draws=5)["status"] in ("通る", "通らない")
    none = R.confirm(w, np.zeros(w.close.shape, dtype=bool), elig, draws=5)
    assert none["status"] == "判定できない" and none["days"] == 0 and np.isnan(none["real"])


def test_picking_everyone_outside_todays_list_is_no_better_than_chance():
    w = _confirm_world()
    elig = R.eligible(w, w.pit)
    everyone = np.zeros(w.close.shape, dtype=bool)
    everyone[:, 40:] = True                                               # 外の会社を全部選ぶ ＝ でたらめに選んだ場合と、いつも同じ
    c = R.confirm(w, everyone & elig.to_numpy(), elig, draws=5)
    assert c["days"] == c["pool"] and (c["null"] == c["real"]).all()
    assert c["share"] == 0.0 and c["status"] == "通らない"                 # 「偶然より良い」は、はっきり上のときだけ数える


def test_the_confirmation_counts_big_moves_the_same_way_as_the_books():
    open_, close = plain(320, 80, start="2010-01-04")
    close.iloc[100:, 45] *= 1.8                                           # 外の会社の 1 つが、1 日で +80%（帳では +30% にそろえる）
    open_.iloc[101:, 45] *= 1.8
    now = mask(close, True)
    now.iloc[:, 40:] = False
    w = make(open_, close, now=now)
    elig = R.eligible(w, w.pit)
    sel = np.zeros(close.shape, dtype=bool)
    sel[:, 44:48] = True
    c = R.confirm(w, sel & elig.to_numpy(), elig, draws=5)
    same = R.forward_excess(w.r, R.bench(w.r, elig.to_numpy()))
    uncut = R.forward_excess(w.r_raw, R.bench(w.r_raw, elig.to_numpy()))
    chosen = sel & elig.to_numpy() & np.isfinite(same)
    assert c["real"] == pytest.approx(same[chosen].mean()) and abs(uncut[chosen].mean() - same[chosen].mean()) > 1e-3


def test_the_forward_excess_is_the_next_five_days_against_the_benchmark():
    r = np.tile(np.array([[0.01, 0.03, np.nan]]), (9, 1))
    b = np.full(9, 0.02)
    fx = R.forward_excess(r, b)
    np.testing.assert_allclose(fx[:4], np.tile([[-0.05, 0.05, -0.10]], (4, 1)))
    assert np.isnan(fx[4:]).all()                                         # 先が 5 日に足りない所は無い
    skip = np.zeros(9, dtype=bool)
    skip[[2, 3]] = True
    np.testing.assert_allclose(R.forward_excess(r, b, skip=skip)[0], [-0.03, 0.03, -0.06])   # 除く日の分は数えない


def test_the_bias_is_the_control_minus_the_point_in_time_version_month_by_month():
    months = pd.date_range("2010-01-31", periods=6, freq="ME")
    pit = pd.Series([0.00, 0.01, -0.01, 0.02, 0.00, 0.01], index=months)
    now = pd.Series([0.01, 0.03, 0.00, 0.02, 0.02], index=months[1:])     # 月がそろう所だけで比べる
    b = R.bias(now, pit)
    diff = np.array([0.00, 0.04, -0.02, 0.02, 0.01])
    assert b["n"] == 5 and b["mean"] == pytest.approx(diff.mean())
    assert b["t"] == pytest.approx(diff.mean() / (diff.std(ddof=1) / np.sqrt(5)))


def _months(first: float, second: float, wobble: float = 0.02) -> pd.Series:
    """192 か月（2010-01〜2025-12。前半・後半 96 か月ずつ）。平均が first・second で、月ごとに ±wobble ずつ振れる系列。"""
    months = pd.date_range("2010-01-31", periods=192, freq="ME")
    return pd.Series(np.r_[np.full(96, first), np.full(96, second)] + wobble * np.tile([1.0, -1.0], 96), index=months)


def test_both_ways_of_reading_the_four_conditions_are_given():
    d = _months(0.003536, 0.003536)                                       # 全期間の t 値 2.44、後半だけで 1.72
    v = R.verdicts(d, 0.99, 97)
    assert v["threshold"] == pytest.approx(2.520, abs=0.001) and v["t"] == pytest.approx(2.444, abs=0.01) and v["t2"] == pytest.approx(1.724, abs=0.01)
    assert v["verdict"] == "まだ判断できない" and v["verdict_first"] == "使えそう"      # 登録の線（97 個の基準）には届かないが、1 回目としては通る
    assert v["n"] == 192 and v["placebo"] == 0.99 and v["mean1"] > 0 and v["mean2"] > 0
    strong = R.verdicts(_months(0.005, 0.005), 0.95, 97)
    assert strong["t"] > 2.52 and strong["verdict"] == strong["verdict_first"] == "使えそう"
    late_weak = R.verdicts(_months(0.008, 0.001), 0.99, 97)               # 後半だけの t 値が 1.65 に届かない
    assert late_weak["t"] > 2.52 and late_weak["t2"] < ST.T_MIN and late_weak["verdict"] == late_weak["verdict_first"] == "まだ判断できない"
    for series, placebo in ((d, 0.9499), (-d, 0.99), (_months(0.01, -0.0001), 0.99), (_months(0.002, 0.002), 0.99)):
        bad = R.verdicts(series, placebo, 97)                             # 偶然との比べ・向き・後半がマイナス・全期間の t 値が 1.65 未満
        assert bad["verdict"] == bad["verdict_first"] == "使えない"
    assert R.verdicts(d, None, 97)["verdict_first"] == "使えそう"          # 偶然との比べが無いとき（参考の列）は、その条件を見ない
    empty = R.verdicts(pd.Series(dtype=float), None, 97)
    assert empty["verdict"] == empty["verdict_first"] == "判定できない" and empty["n"] == 0
    two = R.verdicts(d.iloc[:2], 0.99, 97)                                # 月が 2 つまでなら、t 値が意味を持たないので判定しない
    assert two["verdict"] == two["verdict_first"] == "判定できない" and two["n"] == 2
    assert R.verdicts(d.iloc[:3], 0.99, 97)["verdict"] == "使えない"      # 3 つあれば数える（後半が無いので、通らない）


# --------------------------------------------------------------------------- S-F1（入力を足した版 − 今の版）
def test_adding_inputs_is_judged_like_the_original_f1_in_the_plain_world():
    open_, close = plain(520, 60)
    rng = np.random.default_rng(2)
    w = make(open_, close)
    elig = R.eligible(w, w.pit)
    old = pd.DataFrame(rng.standard_normal(close.shape), close.index, close.columns).where(elig)
    new = (old + 0.5 * rng.standard_normal(close.shape)).where(elig)
    old.iloc[:260], new.iloc[:260] = np.nan, np.nan
    base = R.arm(w, old, elig, draws=0)
    f = R.compare(w, new, base, draws=6, seed=11)
    # 元の数え方（scripts/agents.py の F1 の所）
    cc, sel_w, new_w = H.parts(open_, close)["cc"], old.to_numpy(float), new.to_numpy(float)
    base_book, book = E.top_k(sel_w, E.TOP_SHARE, E.MIN_VALID), E.top_k(new_w, E.TOP_SHARE, E.MIN_VALID)
    i0 = int(close.index.searchsorted(pd.Timestamp(R.START)))
    part = cc.iloc[i0:]
    gross = lambda b: float(E.book_pnl(b, part, 0.0)["gross"].mean())
    rng0 = np.random.default_rng(11)
    diff, base_gross = (new_w - sel_w)[i0:], gross(base_book[i0:])
    null = np.array([gross(E.top_k(sel_w[i0:] + E.shuffle_rows(diff, rng0), E.TOP_SHARE, E.MIN_VALID)) - base_gross for _ in range(6)])
    daily = E.book_pnl(book, cc)["d"] - E.book_pnl(base_book, cc)["d"]
    np.testing.assert_allclose(f["null"], null, atol=1e-12)
    assert f["real"] == pytest.approx(gross(book[i0:]) - base_gross)
    np.testing.assert_allclose(f["d"], daily[daily.index >= R.START].resample("ME").sum(), atol=1e-12)
    assert f["placebo"] == pytest.approx(float(np.mean(null < f["real"])))


def test_the_added_version_starts_no_position_in_the_window_either_when_dividends_cannot_be_used():
    open_, close = plain(520, 60)
    rng = np.random.default_rng(2)
    w = make(open_, close, dividends=False)
    elig = R.eligible(w, w.pit)
    old = pd.DataFrame(rng.standard_normal(close.shape), close.index, close.columns).where(elig)
    new = (old + 0.5 * rng.standard_normal(close.shape)).where(elig)
    old.iloc[:260], new.iloc[:260] = np.nan, np.nan
    base = R.arm(w, old, elig, draws=0)
    seen = []
    orig = R._gross

    def spy(r0, weights, b, skip):
        seen.append((weights, skip))
        return orig(r0, weights, b, skip)

    R._gross = spy
    try:
        f = R.compare(w, new, base, draws=3)
    finally:
        R._gross = orig
    skip = w.skip
    assert skip[260:].sum() >= 14 and not base["sel"][skip].any() and not f["sel"][skip].any() and f["sel"][~skip][260:].any()
    i0 = int(close.index.searchsorted(pd.Timestamp(R.START)))
    part = [(wt, sk) for wt, sk in seen if len(wt) == len(close) - i0]     # 2010-01 からだけの表で数えた帳（今の版・でたらめ 3 回・足した版）
    assert len(part) == 5 and all(sk is not None and (sk == skip[i0:]).all() for _, sk in part)
    for wt, _ in part:
        start = np.diff(wt, axis=0, prepend=np.zeros((1, wt.shape[1]))) > 1e-12          # 重みが増えた日 ＝ 組み入れを始めた日
        assert not start[skip[i0:]].any() and start[~skip[i0:]].any()
    assert (f["pnl"]["gross"][skip] == 0).all()


def test_extra_inputs_are_ranked_among_members_and_come_after_the_24():
    open_, close = plain(330, 12)
    volume = pd.DataFrame(np.random.default_rng(4).integers(1, 9000, close.shape).astype(float), close.index, close.columns)
    pit = mask(close, True)
    pit.iloc[:, 11] = False
    w = make(open_, close, pit=pit, volume=volume, value=close * volume)
    names, x = R.inputs(w, pit, R.volume_inputs(w))
    assert names[:24] == H.features(open_, close)[0] and names[24:] == ["turnover_60", "vol_shock_1", "vol_shock_5", "amihud_60", "vol_trend"]
    assert x.shape[2] == 29 and np.isnan(x[:, 11, 24:]).all() and np.isfinite(x[300, :11, 24:]).all()
    assert np.nanmin(x[300, :, 24]) == pytest.approx(1 / 11 - 0.5) and np.nanmax(x[300, :, 24]) == pytest.approx(0.5)


# --------------------------------------------------------------------------- 配当を使えないときの主（4.1）・参考の列（4.1・8.3）
def test_without_dividends_no_position_starts_in_the_window_and_those_days_are_not_counted():
    open_, close = plain(140, 8, start="2010-01-04")
    w = make(open_, close, dividends=False)
    skip = w.skip
    assert skip is not None and skip.sum() == 7 and make(open_, close).skip is None
    sel = np.zeros(close.shape, dtype=bool)
    sel[:, 0] = True
    kept = R.entries(w, sel)
    assert not kept[skip].any() and kept[~skip].all(axis=0)[0]
    p = R.book(w, kept, R.eligible(w, w.pit).to_numpy())
    assert (p["gross"][skip] == 0).all() and (p["d"][skip] <= 0).all() and (p["d"][skip] < 0).any()   # 値動きは数えない。コストは引く
    assert (R.entries(make(open_, close), sel) == sel).all()


def test_the_dividend_column_is_used_for_profit_and_answers_only_when_dividends_count():
    open_, close = plain(40, 8)
    raw = close.copy()
    div = pd.DataFrame({"code": [close.columns[0]], "ex_date": [close.index[20]], "amount": [float(raw.iloc[19, 0]) * 0.1]})
    ret = S.returns(open_, close, raw, div)
    with_div, without = make(open_, close, ret=ret), make(open_, close, ret=ret, dividends=False)
    assert with_div.r[20, 0] == pytest.approx(without.r[20, 0] + 0.1) and (with_div.r[21:] == without.r[21:]).all()
    assert with_div.r_raw[20, 0] == pytest.approx(without.r_raw[20, 0] + 0.1)
    a, b = R.answers(with_div, R.eligible(with_div, with_div.pit)), R.answers(without, R.eligible(without, without.pit))
    assert a.iloc[17, 0] > b.iloc[17, 0] and a.iloc[22:].equals(b.iloc[22:])
    x1, x2 = R.inputs(with_div, with_div.pit)[1], R.inputs(without, without.pit)[1]
    np.testing.assert_array_equal(x1, x2)                                 # 入力は、どちらでも配当を足さない列から


def test_the_last_days_before_a_company_leaves_the_market_are_marked():
    _, close = plain(200, 4)
    close.iloc[150:, 0] = np.nan                                          # 0 番は 150 日目から無い
    close.iloc[50:120, 1] = np.nan                                        # 1 番のコードは、長い空きの後に別の会社が使う
    close.iloc[100:110, 2] = np.nan                                       # 2 番は 10 日止まっただけ
    last = R.last_days(close, 5)
    assert last[145:150, 0].all() and not last[:145, 0].any() and not last[150:, 0].any()
    assert last[45:50, 1].all() and last[:, 1].sum() == 5
    assert not last[:, 2].any() and not last[:, 3].any()                  # 表の最後の日まで値段のある会社には付かない


def _reference_world(**kw):
    """60 社。5 番は 300 日目（2010-03-01）に −60% して、次の日から上場をやめる。6 番は 330 日目（4 月）に +50%。
    7 番は 345 日目（5 月）に −40% して、その 10 日後を最後に上場をやめる。3 社とも、売買できるあいだは、いつも選ばれる。"""
    open_, close = plain(420, 60)
    close.iloc[300, 5] = close.iloc[299, 5] * 0.4
    close.iloc[301:, 5], open_.iloc[301:, 5] = np.nan, np.nan
    close.iloc[330:, 6] *= 1.5
    open_.iloc[331:, 6] *= 1.5
    close.iloc[345:, 7] *= 0.6
    open_.iloc[346:, 7] *= 0.6
    close.iloc[356:, 7], open_.iloc[356:, 7] = np.nan, np.nan
    w = make(open_, close, **kw)
    elig = R.eligible(w, w.pit)
    score = pd.DataFrame(np.random.default_rng(7).standard_normal(close.shape), close.index, close.columns)
    score.iloc[:, [5, 6, 7]] += 10.0
    score = score.where(elig)
    score.iloc[:262] = np.nan
    return w, elig, score


def test_the_reference_columns_change_only_how_the_profit_is_counted():
    w, elig, score = _reference_world()
    a = R.arm(w, score, elig, draws=0)
    ref = R.references(w, a)
    held = np.zeros(w.close.shape, dtype=bool)
    for t, j in zip(*np.nonzero(a["sel"])):
        held[t + 1:t + 6, j] = True                                       # 買った次の日から 5 日持つ
    assert ref["big"] == {"held": int(held.sum()), "over": 3, "down": 2, "near_end": 2} and held[300, 5] and held[330, 6] and held[345, 7]
    main = a["d"]
    march, april = pd.Timestamp("2010-03-31"), pd.Timestamp("2010-04-30")
    raw_d = R.reference_d(w, a, r=w.r_raw)
    jump = float(w.close.iloc[330, 6] / w.close.iloc[329, 6] - 1)
    assert (raw_d - main)[march] == pytest.approx((1 / 6 - 1 / 60) * (-0.6 + 0.3))          # 帳の 1/6 と、比べる相手（60 社の平均）の両方が動く
    assert (raw_d - main)[april] == pytest.approx((1 / 6 - 1 / 59) * (jump - 0.3)) and jump > 0.4
    assert ref["unclipped"] == {"n": len(raw_d), "mean": pytest.approx(raw_d.mean()), "t": pytest.approx(ST.t_value(raw_d))}
    no_last = R.reference_d(w, a, r=np.where(R.last_days(w.close, R.LAST_DAYS), 0.0, w.r))
    assert (no_last - main)[march] == pytest.approx((1 / 6 - 1 / 60) * 0.3)                 # 最後の 5 日（−30% にそろえた日を含む）を数えない
    assert (no_last - main)[april] == pytest.approx(0.0, abs=1e-15) and ref["last_days"]["mean"] == pytest.approx(no_last.mean())
    may = pd.Timestamp("2010-05-31")
    drop = float(w.close.iloc[345, 7] / w.close.iloc[344, 7] - 1)
    assert (raw_d - main)[may] == pytest.approx((1 / 6 - 1 / 59) * (drop + 0.3)) and drop < -0.35
    assert (no_last - main)[may] == pytest.approx(-(1 / 6 - 1 / 59) * w.r[351:356, 7].sum())   # 最後の 5 日だけ。10 日前の −40% は入らない
    # 配当のもう一方の作り方 ＝ 同じ点数のまま、除く日の決まりで数えた帳
    other = R.arm(make(w.open, w.close, dividends=False), score, elig, draws=0)["d"]
    assert ref["other_dividends"] == {"n": len(other), "mean": pytest.approx(other.mean()), "t": pytest.approx(ST.t_value(other))}
    assert abs(other.mean() - main.mean()) > 1e-6


def test_the_reference_columns_count_only_the_judged_period():
    w, elig, _ = _reference_world()
    score = pd.DataFrame(np.random.default_rng(8).standard_normal(w.close.shape), w.index, w.close.columns).where(elig)
    score.iloc[:200] = np.nan                                             # 点数は 2009-10 からある（判定の期間は 2010-01 から）
    a = R.arm(w, score, elig, draws=0)
    first = int(w.index.searchsorted(pd.Timestamp(R.START)))
    held = np.zeros(w.close.shape, dtype=bool)
    for t, j in zip(*np.nonzero(a["sel"])):
        held[t + 1:t + 6, j] = True
    ref = R.references(w, a)
    assert a["sel"][200:first - 6].any() and ref["big"]["held"] == int(held[first:].sum()) < int(held.sum())
    for d in (R.reference_d(w, a, r=w.r_raw), R.reference_d(w, a, rule=replace(w, dividends=False))):
        assert d.index[0] == a["d"].index[0] == pd.Timestamp("2010-01-31") and len(d) == len(a["d"])
    assert ref["unclipped"]["n"] == ref["last_days"]["n"] == ref["other_dividends"]["n"] == len(a["d"])


def test_the_other_dividend_rule_is_left_out_when_there_is_no_dividend_data_and_given_when_there_is():
    w, elig, score = _reference_world(dividends=False)
    a = R.arm(w, score, elig, draws=0)
    assert R.references(w, a)["other_dividends"] is None and R.references(w, a)["unclipped"]["n"] == len(a["d"])
    raw = w.close.copy()
    div = pd.DataFrame({"code": [w.close.columns[6]], "ex_date": [w.index[290]], "amount": [float(raw.iloc[289, 6]) * 0.05]})
    w2 = make(w.open, w.close, ret=S.returns(w.open, w.close, raw, div), dividends=False)
    a2 = R.arm(w2, score, elig, draws=0)
    with_div = R.arm(replace(w2, dividends=True), score, elig, draws=0)["d"]
    assert R.references(w2, a2)["other_dividends"]["mean"] == pytest.approx(with_div.mean()) and len(with_div) == len(a["d"])


def test_the_reference_columns_of_the_added_inputs_are_differences_of_two_books():
    w, elig, score = _reference_world()
    base = R.arm(w, score, elig, draws=0)
    other = score.copy()
    other.iloc[:, [5, 20]] = other.iloc[:, [20, 5]].to_numpy()             # 入力を足した版は、5 番の代わりに 20 番を選ぶ
    f = R.compare(w, other.where(elig), base, draws=0)
    assert not f["sel"][295:300, 5].any() and f["sel"][295:300, 20].all() and f["placebo"] is None
    march = pd.Timestamp("2010-03-31")
    diff = R.reference_d(w, f, base, r=w.r_raw) - f["d"]
    assert diff[march] == pytest.approx(-(1 / 6) * (-0.6 + 0.3))           # 5 番を持っていたのは今の版だけ（比べる相手の分は、差で消える）
    ref = R.references(w, f, base)
    assert ref["unclipped"]["n"] == len(f["d"]) and ref["big"]["over"] == 2 and ref["big"]["down"] == 1   # 足した版の帳が持っていたのは 6 番と 7 番の日だけ
    later = R.reference_d(w, f, base, start="2010-04-01")                  # 始まりを替えても、差で数える（その日より前の月は入れない）
    whole = R.reference_d(w, f, base)
    assert later.index[0] == pd.Timestamp("2010-04-30") and len(later) == len(whole) - 3 and later.equals(whole[3:])
    assert R.references(w, f, base, start="2010-04-01")["unclipped"]["n"] == len(later)


# --------------------------------------------------------------------------- 作った世界（8.7 の 9）
def toy(seed: int = 0, days: int = 1300, alive: int = 300, sigma: float = 0.012, share: float = 0.08, hazard: float = 0.01,
        crash: float = 0.28, start: str = "2008-06-02"):
    """どの会社も期待リターンが同じで、何も予測できない世界 ＋ 消える会社。

    直近 20 日の下げが大きい会社（下位 share）は、毎日 hazard の確率で −crash して消える。消えなかった日は、その分だけ少し上がる
    （合わせると、ほかの会社と同じ期待リターン）。消えた会社の分は、次の日に新しい会社が上場する。
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=days)
    total = alive + int(days * alive * share * hazard * 1.6) + 60
    close, open_ = np.full((days, total), np.nan), np.full((days, total), np.nan)
    price, live, nxt = np.full(total, 1000.0), np.zeros(total, dtype=bool), alive
    live[:alive] = True
    for t in range(days):
        weak = np.zeros(total, dtype=bool)
        if t >= 21:
            past = close[t - 1] / close[t - 21] - 1
            ok = live & np.isfinite(past)
            weak[ok] = past[ok] <= np.quantile(past[ok], share)
        die = weak & (rng.random(total) < hazard)
        move = np.where(weak, hazard * crash / (1 - hazard), 0.0) + sigma * rng.standard_normal(total)
        move[die] = -crash
        open_[t, live] = (price * (1 + 0.4 * move))[live]
        price = price * (1 + move)
        close[t, live] = price[live]
        live[die] = False
        k = int(die.sum())
        live[nxt:nxt + k] = True
        nxt += k
    cols = [f"{10000 + i}" for i in range(total)]
    open_, close = pd.DataFrame(open_, idx, cols), pd.DataFrame(close, idx, cols)
    per = idx.to_period("M")
    ends = [idx[np.flatnonzero(per == m)[-1]] for m in per.unique()]
    lists = {f"{d:%Y-%m-%d}": pd.DataFrame({"code": close.columns[close.loc[d].notna()], "scale": "TOPIX Mid400", "market": ""}) for d in ends}
    return open_, close, lists


def _toy_gross(w: R.World, member: pd.DataFrame) -> float:
    return R.arm(w, R.scores(w, member, params=dict(FAST, max_leaf_nodes=8), log=quiet), R.eligible(w, member), draws=0)["real"]


def test_in_a_world_where_nothing_can_be_predicted_only_the_wrong_universes_look_good():
    open_, close, lists = toy()
    idx, cols = close.index, close.columns
    pit = S.topix500(lists, idx, cols)
    alive_at_end = close.iloc[-1].notna().to_numpy()
    now = R.control_members(close, alive_at_end, pit.to_numpy().any(axis=1))
    days = sorted(lists)
    ahead = S.topix500({days[i - 1]: lists[days[i]] for i in range(1, len(days))}, idx, cols)     # 先読み: その月の終わりの一覧を、その月に使う
    w = make(open_, close, pit=pit, now=now)
    gone = close.notna().any().to_numpy() & ~alive_at_end
    assert gone.sum() > 200 and alive_at_end.sum() == 300 and R.eligible(w, now).sum(axis=1).iloc[30:].min() >= 50
    right, survivors, peeking = _toy_gross(w, pit), _toy_gross(w, now), _toy_gross(w, ahead)
    # 1 日あたり。種を 4 つ変えて見た大きさ: その時点の対象 +0.3〜+1.6bp、生き残りだけ +13〜+14bp、先読み +11〜+12bp
    assert abs(right) < 0.0005                                            # その時点の対象: 0 の近く
    assert survivors > 0.0008 and peeking > 0.0007                        # 生き残った会社だけ・先読み: 良く見える
    assert survivors > 4 * abs(right) and peeking > 4 * abs(right)


# --------------------------------------------------------------------------- 取ったファイルから、計算に使う表へ
def test_the_tables_are_built_from_the_fetched_files(tmp_path):
    from tests import test_survivorship as T

    T.world(tmp_path)
    panel = S.load_panel(tmp_path, log=quiet)
    lists, _ = S.month_lists(tmp_path)
    members = sorted([T.A, T.B, T.C, T.D, T.F])                           # 1 か月でも TOPIX500 だった会社
    tickers = ["1001.T", "1002.T", "9999.T"]                              # 今の一覧: A・B と、J-Quants に無い会社
    w = R.build(panel, lists, tickers)
    assert list(w.close.columns) == members and list(w.pit.columns) == list(w.now.columns) == list(w.volume.columns) == members
    assert not w.dividends and w.skip is not None                         # 配当金のデータを渡さなければ、代わりの主
    first = w.index.get_loc(pd.Timestamp("2024-02-01"))                   # 1 月末の一覧は、2 月の最初の営業日から
    assert not w.pit.iloc[:first].any().any() and w.pit.iloc[first].tolist() == [True, True, True, False, False]
    assert w.pit.iloc[-1].tolist() == [True, True, False, True, True]
    assert w.now[[T.A, T.B]].iloc[first:].all().all() and not w.now.iloc[:first].any().any() and not w.now[[T.C, T.D, T.F]].any().any()
    day = w.index.get_loc(pd.Timestamp(T.SPLIT))
    assert w.volume[T.B].iloc[day - 1] == pytest.approx(2000.0) and w.volume[T.B].iloc[day] == pytest.approx(1000.0)   # 2 つに分ける前の出来高は 2 倍に
    assert w.volume[T.A].iloc[day - 1] == pytest.approx(1000.0) and w.value.equals(panel.value[members])
    assert w.ret["priced"][T.C].sum() == w.index.get_loc(pd.Timestamp(T.LAST_C)) and np.isnan(w.close[T.F].iloc[first - 1])
    div = pd.DataFrame({"code": [T.A, "00000"], "ex_date": [w.index[30], w.index[30]], "amount": [10.0, 10.0]})
    w2 = R.build(panel, lists, tickers, dividends=div)
    assert w2.dividends and w2.skip is None and w2.ret["unplaced"] == 0   # 対象の外の会社の配当は、数えない
    assert w2.r[30, 0] == pytest.approx(w.r[30, 0] + 10.0 / float(panel.raw[T.A].iloc[29])) and (w2.r[31:] == w.r[31:]).all()
    w3 = R.build(panel, lists, tickers, dividends=div, use_dividends=False)
    assert w3.skip is not None and w3.r[30, 0] == w.r[30, 0] and float(w3.ret["yield"].iloc[30, 0]) > 0


# --------------------------------------------------------------------------- 予行（数だけ。./cfd jquants recheck --check に出る）
DIVIDEND = {"PubDate": "2024-02-01", "PubTime": "15:00", "Code": "10010", "RefNo": "D1", "StatCode": "1", "FRCode": "1", "DivRate": "10",
            "ExDate": "2024-03-28", "CARefNo": "D1"}


def _files(tmp_path):
    from tests import test_survivorship as T

    w = T.world(tmp_path / "jq")
    w.put("dividend", "2024-02-01", [DIVIDEND])                           # 配当金のデータ（1 行。3 つの線には届かないので、代わりの主のまま）
    w.save()
    uni = tmp_path / "universe.csv"
    uni.write_text("ticker\n1001.T\n1002.T\n9999.T\n")                    # 今の一覧: A・B と、J-Quants に無い会社
    return tmp_path / "jq", uni


def test_the_rehearsal_counts_what_the_second_part_would_use(tmp_path):
    root, uni = _files(tmp_path)
    lines, warns = R.rehearse(root, universe=uni)
    text = "\n".join(lines)
    assert "61 日 × 会社 5（その時点の TOPIX500 に 1 日でも入った 5・今の 490 社 2）" in text
    assert "時点ごと 最小 2〜最大 4、対照 最小 2〜最大 2" in text           # 2 月は A・B・C（C は 20 日まで）、3 月は A・B・D・F
    assert "出来高のある割合 100.0%・売買代金のある割合 100.0%" in text
    assert "まん中 1.000" in text and "そろえ直した 29" in text             # B の、2 つに分ける前の 29 日
    assert "2024: 117" in text                                            # 学習に使える行: A・B 36 日ずつ、C 13 日、D・F 16 日ずつ
    assert "延べ 45・会社 3" in text                                       # 今の一覧に無い C・D・F
    assert "- 主は、代わりの主（" in text and "除く日 5 日" in text          # 3 月の最後の 5 営業日（4 月の分は、表に無い）
    never = next(x for x in warns if "1 つも値の無い入力" in x)             # 61 日しか無いので、250 日の窓は作れない
    assert "ret_250" in never and "vol_trend" in never and "night_5、" not in never and "gap" not in never
    assert any("50 社に届かない日" in x and "時点ごと 41 日・対照 41 日" in x for x in warns)
    assert not any("単位" in x or "欠けが多い" in x for x in warns)


def test_the_rehearsal_warns_when_the_turnover_is_not_in_yen_or_is_missing(tmp_path, monkeypatch):
    root, uni = _files(tmp_path)
    panel = S.load_panel(root, log=quiet)
    monkeypatch.setattr(S, "load_panel", lambda *a, **k: replace(panel, value=panel.value / 1000))
    lines, warns = R.rehearse(root, universe=uni)
    assert any("まん中 0.001" in x for x in lines) and any("単位" in x for x in warns)
    monkeypatch.setattr(S, "load_panel", lambda *a, **k: replace(panel, value=panel.value * np.nan))
    lines, warns = R.rehearse(root, universe=uni)
    assert any("売買代金のある割合 0.0%" in x for x in lines) and any("欠けが多い" in x for x in warns)


def test_the_rehearsal_says_whether_the_first_year_can_be_learned(tmp_path, monkeypatch):
    root, uni = _files(tmp_path)
    lines, warns = R.rehearse(root, universe=uni)
    assert any("2010 年より前の日が無い" in x for x in lines) and not any("10,000 行" in x for x in warns)
    monkeypatch.setattr(R, "START", "2025-01-01")                         # 判定の始まりより前の日がある（有料のデータの形）
    lines, warns = R.rehearse(root, universe=uni)
    assert any("最初の年（2025 年）の学習に使える行: 時点ごと 113・対照 70" in x for x in lines)   # 最後の 6 営業日を除く
    assert any("10,000 行に届かない" in x for x in warns)
    open_, close = plain(420, 60)                                         # 2009-01-05 から。2010 年の最初の行は 259 番
    w = make(open_, close)
    elig = R.eligible(w, w.pit)
    y = R.answers(w, elig)
    assert R.learnable(w.index, elig.to_numpy(), y, 2010) == 60 * (259 - 6 - 1)   # 最初の日は、前の終値が無い
    y.iloc[100, :10] = np.nan
    assert R.learnable(w.index, elig.to_numpy(), y, 2010) == 60 * (259 - 6 - 1) - 10   # 答えの無い行は、学習に入らない


def test_the_rehearsal_counts_the_judged_period_only_where_the_rules_say_so(tmp_path, monkeypatch):
    root, uni = _files(tmp_path)
    monkeypatch.setattr(R, "START", "2024-03-01")                         # 表と同じ年に、判定が始まる
    lines, warns = R.rehearse(root, universe=uni)
    assert any("2024 年より前の日が無い" in x for x in lines) and not any("10,000 行" in x for x in warns)
    assert any("延べ 32・会社 2" in x for x in lines)                      # 確認の母集団は、判定の期間（3 月〜）の D・F だけ
    monkeypatch.setattr(H, "MIN_VALID", 3)                                # 時点ごとは 2 月 21〜29 日の 7 日だけ 2 社、対照はいつも 2 社
    lines, warns = R.rehearse(root, universe=uni)
    assert any("時点ごと 7 日・対照 41 日" in x for x in warns)


def test_the_rehearsal_reports_the_24_inputs_and_the_5_volume_inputs_apart():
    open_, close = plain(420, 60)
    rng = np.random.default_rng(3)
    volume = pd.DataFrame(rng.integers(1000, 9000, close.shape).astype(float), close.index, close.columns)
    value = close * volume
    value.iloc[200:, :10] = np.nan                                        # 10 社は、途中から売買代金が無い（出来高の入力だけが欠ける）
    now = mask(close)
    now.iloc[:, :30] = True                                               # 対照は半分の 30 社
    w = make(open_, close, now=now, volume=volume, value=value)
    lines, warns = R.counts(w, close.to_numpy(), volume.to_numpy(), value.to_numpy())
    elig = R.eligible(w, w.pit).to_numpy()
    x24 = np.isfinite(R.inputs(w, w.pit)[1]).all(axis=2) & elig
    x5 = np.isfinite(np.stack([v.to_numpy() for v in R.volume_inputs(w).values()], axis=2)).all(axis=2) & elig
    year = lambda m, y: m[w.index.year == y].sum() / elig[w.index.year == y].sum()
    assert 0 < year(x24, 2009) < year(x5, 2009) < 1 and year(x24, 2010) == 1 and year(x5, 2010) == pytest.approx(50 / 60)
    assert f"- 入力 24 個が全部そろっている割合（その時点の対象 × 日のうち。年ごと）: 2009: {year(x24, 2009):.0%}、2010: 100%" in lines
    assert f"- 出来高の入力 5 個が全部そろっている割合（同じ）: 2009: {year(x5, 2009):.0%}、2010: 83%" in lines
    assert "- 1 つも値の無い入力: 無い" in lines and not any("値の無い入力" in x for x in warns)
    assert any("最初の年（2010 年）の学習に使える行: 時点ごと 15,120・対照 7,560" in x for x in lines)
    assert any("10,000 行に届かない" in x for x in warns) and any("欠けが多い" in x for x in warns)


def test_the_rehearsal_stops_politely_without_lists(tmp_path, monkeypatch):
    root, uni = _files(tmp_path)
    monkeypatch.setattr(S, "month_lists", lambda *a, **k: ({}, []))
    lines, warns = R.rehearse(root, universe=uni)
    assert lines and len(warns) == 1 and "月末の一覧が無い" in warns[0]


def test_the_check_command_also_prints_the_rehearsal_and_survives_when_it_breaks(tmp_path, capsys, monkeypatch):
    from tests import test_survivorship as T

    root, uni = _files(tmp_path)
    m = T._script("jq_recheck_rehearsal")
    with pytest.raises(SystemExit) as e:
        m.main(["recheck", "--check", "--dir", str(root), "--universe", str(uni)])
    out = capsys.readouterr().out
    assert out.index("確かめ直しの点検") < out.index("道具の 2 つ目の予行") and "延べ 45・会社 3" in out
    marks = lambda text: sum(x.startswith("⚠") for x in text.splitlines())
    assert f"⚠ が {marks(out)} 行ある" in str(e.value) and marks(out) >= 3              # 点検の ⚠ と、予行の ⚠ を合わせて数える
    monkeypatch.setattr(R, "rehearsal", lambda *a, **k: (_ for _ in ()).throw(ValueError("形が違う")))
    with pytest.raises(SystemExit) as e:
        m.main(["recheck", "--check", "--dir", str(root), "--universe", str(uni)])
    out = capsys.readouterr().out
    assert "確かめ直しの点検" in out and "⚠ 道具の 2 つ目の予行が途中で止まった: ValueError: 形が違う（test_recheck.py:" in out
    assert f"⚠ が {marks(out)} 行ある" in str(e.value)


# --------------------------------------------------------------------------- S-M2b（週 1 回・10 銘柄・1 日遅れ。docs/agents.md 13.2）
def _weekly_world(days: int = 420, names: int = 60, first: int = 200, drop: str | None = None, **kw):
    open_, close = plain(days, names)
    if drop:                                                              # 休みの日を 1 日作る
        open_, close = open_.drop(pd.Timestamp(drop)), close.drop(pd.Timestamp(drop))
    w = make(open_, close, **kw)
    elig = R.eligible(w, w.pit)
    score = pd.DataFrame(np.random.default_rng(5).standard_normal(close.shape), close.index, close.columns).where(elig)
    score.iloc[:first] = np.nan
    return w, elig, score


def test_the_weekly_form_is_the_original_one_in_the_plain_world():
    from cfdbot.agents import manual as M

    w, elig, score = _weekly_world()
    orig = M.evaluate(score, w.open, w.close, placebo=0)["M2b"]
    a = R.weekly_arm(w, score, elig, draws=12)
    assert np.allclose(a["d"].to_numpy(), ST.month_sum(orig["d_daily"]).to_numpy(), atol=1e-12) and len(a["d"]) == len(ST.month_sum(orig["d_daily"]))
    cc = H.parts(w.open, w.close)["cc"]
    tradable = (w.close.notna() & H.parts(w.open, w.close)["night"].notna()).to_numpy()
    wsel, starts = M.weekly_selection(score, w.close.notna() & H.parts(w.open, w.close)["night"].notna())
    m = np.asarray(cc.index >= pd.Timestamp(M.START))
    null = M._placebo(lambda s: M.weekly_weights(s, starts), wsel, tradable, cc, m, 12, np.random.default_rng(R.SEED))
    assert (a["sel"] == wsel).all() and a["sel"].sum(axis=1).max() == 10 and np.allclose(a["null"], null, atol=1e-12)
    assert a["placebo"] == float(np.mean(null < a["real"])) and a["real"] == pytest.approx(orig["gross_ann"] / 252)


def test_the_weekly_form_picks_among_members_and_keeps_a_holding_that_left():
    open_, close = plain(420, 80)
    pit = mask(close, True)
    pit.iloc[:, 60:] = False                                              # 後ろの 20 社は対象の外
    pit.iloc[300:, 0] = False                                             # 0 番は 300 日目から対象の外
    w = make(open_, close, pit=pit)
    elig = R.eligible(w, w.pit)
    score = pd.DataFrame(np.random.default_rng(5).standard_normal(close.shape), close.index, close.columns)
    score.iloc[:, 60:] += 10.0                                            # 対象の外の会社は、点数が高くても選ばない
    score.iloc[:, 0] += 20.0                                              # 0 番は、対象のあいだはいつも選ばれる
    a = R.weekly_arm(w, score.where(elig), elig, draws=0)
    early = a["starts"][(a["starts"] > 0) & (a["starts"] < 300)]          # 最初の日は、前の終値が無いので選べない
    assert not a["sel"][:, 60:].any() and a["sel"][early, 0].all() and not a["sel"][300:, 0].any() and not a["sel"][0].any()
    last = a["starts"][a["starts"] < 300][-1]                             # 外れる前の最後の週に選んだ分は、次の入れ替えまで持つ
    nxt = a["starts"][a["starts"] >= 300][0]
    assert last == 295 and nxt == 300                                     # 295 番（月曜）に選び、296 番の引けで買い、301 番の引けまで持つ
    weights = np.vstack([np.zeros((1, 80)), R.weekly_book(w, a)[:-1]])
    assert (weights[297:302, 0] == 0.1).all() and weights[302, 0] == 0 and weights[296, 0] == 0.1 and a["placebo"] is None


def test_the_weekly_form_starts_no_basket_on_a_left_out_day_when_dividends_cannot_be_used():
    w, elig, score = _weekly_world(first=30, drop="2009-03-23", dividends=False)   # 3 月 23 日（月）が休み → その週は 24 日（火）に選び、25 日（水）に買う
    skip = w.skip
    a = R.weekly_arm(w, score, elig, draws=0)
    full = R.weekly_arm(replace(w, dividends=True), score, elig, draws=0)
    buys = a["starts"] + 1
    bad = a["starts"][(buys < len(skip)) & skip[np.minimum(buys, len(skip) - 1)]]
    edge = w.index.get_loc(pd.Timestamp("2009-03-24"))
    assert edge in bad and not skip[edge] and skip[edge + 1]              # 選ぶ日は除く日でないが、買う日が除く日（3 月の最後の 5 営業日）
    late = w.index.get_loc(pd.Timestamp("2009-03-30"))                    # 次の週: 30 日（月。除く日）に選び、31 日（除く日）に買う
    after = w.index.get_loc(pd.Timestamp("2009-04-06"))                   # その次の週: 選ぶ日も買う日も、除く日の後
    assert late in bad and after not in bad and len(bad) == 4            # 2009 年 3 月の 2 週と、2009 年 9 月・2010 年 3 月の 1 週ずつ
    assert not a["sel"][bad].any() and full["sel"][bad].sum() == 10 * len(bad) and (a["picks"] == full["picks"]).all()
    rest = np.setdiff1d(a["starts"], bad)
    assert (a["sel"][rest] == full["sel"][rest]).all() and a["sel"][after].sum() == 10
    weights, plain_weights = R.weekly_book(w, a), R.weekly_book(replace(w, dividends=True), a)
    assert (weights[edge + 1:after + 1] == 0).all() and (plain_weights[edge + 1] > 0).sum() == 10   # その 2 週は現金
    assert (weights[after + 1] > 0).sum() == 10 and (a["pnl"]["gross"].to_numpy()[skip] == 0).all()  # 除く日の値動きは数えない


def test_the_weekly_forward_excess_runs_from_the_buy_day_to_the_next_buy_day():
    r = np.zeros((12, 2))
    r[:, 0] = np.arange(12) / 100                                         # 0 番の値動きは、日の番号 %
    b = np.full(12, 0.001)
    starts = np.array([0, 5, 10])
    fx = R.weekly_forward(r, b, starts)
    assert fx[0, 0] == pytest.approx(sum(range(2, 7)) / 100 - 5 * 0.001)   # 0 番の日に選ぶ → 1 番の日の引けで買う → 2〜6 番の日の値動き
    assert fx[0, 1] == pytest.approx(-5 * 0.001) and np.isnan(fx[1:5]).all() and np.isnan(fx[10]).all()   # 選ぶ日の行だけ。次の週が無い最後の週は数えない
    assert fx[5, 0] == pytest.approx(sum(range(7, 12)) / 100 - 5 * 0.001)  # 次の買いの日（11 番）まで表にあれば数える
    assert np.isnan(R.weekly_forward(r[:11], b[:11], starts)[5]).all()    # 次の買いの日が表に無ければ数えない
    skip = np.zeros(12, dtype=bool)
    skip[3] = True
    assert R.weekly_forward(r, b, starts, skip=skip)[0, 0] == pytest.approx((2 + 4 + 5 + 6) / 100 - 4 * 0.001)
    full = R.weekly_forward(r, b, np.array([0, 5, 9]))
    assert full[5, 0] == pytest.approx(sum(range(7, 11)) / 100 - 4 * 0.001)   # 短い週（祝日）は、その週の日数だけ


def test_the_weekly_form_is_confirmed_on_companies_outside_todays_list():
    open_, close = plain(520, 80, start="2010-01-04")
    now = mask(close, True)
    now.iloc[:, 40:] = False
    w = make(open_, close, now=now)
    elig = R.eligible(w, w.pit)
    e = elig.to_numpy()
    starts = R.week_starts(w.index)
    fx = R.weekly_forward(w.r, R.bench(w.r, e), starts)
    good = np.zeros(close.shape, dtype=bool)
    order = np.argsort(-np.nan_to_num(fx[:, 40:], nan=-9), axis=1)
    np.put_along_axis(good[:, 40:], order[:, :6], True, axis=1)            # 外の会社のうち、その週が良かった 6 社（答えを見た選び方）
    good[:, :4] = True
    keep = np.zeros(len(close), dtype=bool)
    keep[starts] = True
    good &= e & keep[:, None]
    c = R.confirm(w, good, elig, draws=40, fx=fx)
    weeks = int(np.isfinite(fx[starts[1:], 40]).sum())                    # 最初の日（前の終値が無い）と、最後の週は数えない
    assert weeks == len(starts) - 2 == 102
    assert c["days"] == 6 * weeks and c["names"] == 40 and c["pool"] == 40 * weeks and c["status"] == "通る" and c["real"] > c["null"].max()
    assert c["real"] == pytest.approx(fx[good & ~now.to_numpy() & np.isfinite(fx)].mean())


def test_the_weekly_reference_columns_use_the_weekly_book():
    open_, close = plain(420, 60)
    close.iloc[330:, 6] *= 1.5                                            # 6 番が 330 日目に +50%
    open_.iloc[331:, 6] *= 1.5
    w = make(open_, close)
    elig = R.eligible(w, w.pit)
    score = pd.DataFrame(np.random.default_rng(7).standard_normal(close.shape), close.index, close.columns)
    score.iloc[:, 6] += 10.0
    score = score.where(elig)
    score.iloc[:262] = np.nan
    a = R.weekly_arm(w, score, elig, draws=0)
    ref = R.references(w, a, weights=R.weekly_book)
    weights = np.vstack([np.zeros((1, 60)), R.weekly_book(w, a)[:-1]])
    assert weights[330, 6] == 0.1 and ref["big"] == {"held": int((weights[262:] > 0).sum()), "over": 1, "down": 0, "near_end": 0}
    raw_d = R.reference_d(w, a, r=w.r_raw, weights=R.weekly_book)
    jump = float(w.close.iloc[330, 6] / w.close.iloc[329, 6] - 1)
    april = pd.Timestamp("2010-04-30")
    assert (raw_d - a["d"])[april] == pytest.approx((1 / 10 - 1 / 60) * (jump - 0.3)) and ref["unclipped"]["mean"] == pytest.approx(raw_d.mean())
    other = R.weekly_arm(replace(w, dividends=False), score, elig, draws=0)["d"]   # 配当のもう一方の作り方も、最後の 5 日を除いた版も、週 1 回の帳で
    assert ref["other_dividends"] == {"n": len(other), "mean": pytest.approx(other.mean()), "t": pytest.approx(ST.t_value(other))}
    assert ref["last_days"]["mean"] == pytest.approx(a["d"].mean()) and abs(other.mean() - a["d"].mean()) > 1e-6   # 消えた会社が無ければ、主と同じ
    five = R.arm(w, score, elig, draws=0)["d"]
    assert abs(five.mean() - a["d"].mean()) > 1e-5                        # 5 日持つ帳とは別の帳


# --------------------------------------------------------------------------- 判定の後の分かれ道（4.5 と 8.2 の 8 の表）
GOOD, MAYBE, BAD = "使えそう", "まだ判断できない", "使えない"
PASS, FAIL, THIN = "通る", "通らない", "判定できない"


@pytest.mark.parametrize("verdict, check, control, row", [
    (GOOD, PASS, GOOD, "候補"), (GOOD, PASS, MAYBE, "候補"), (MAYBE, PASS, GOOD, "続ける"), (MAYBE, PASS, MAYBE, "続ける"),
    (GOOD, PASS, BAD, "候補"), (MAYBE, PASS, BAD, "続ける"),                # 対照の方が弱い: 行は変えず、注を付ける（8.2 の 8）
    (GOOD, THIN, GOOD, "確認できない"), (MAYBE, THIN, BAD, "確認できない"),   # 件数が足りない: 候補にしない・続ける
    (BAD, PASS, GOOD, "偏りの産物"), (BAD, FAIL, MAYBE, "偏りの産物"), (BAD, THIN, GOOD, "偏りの産物"),
    (GOOD, FAIL, GOOD, "偏りの産物"), (MAYBE, FAIL, MAYBE, "偏りの産物"),    # 確認が通らず、対照は効いて見える
    (BAD, PASS, BAD, "頑健でない"), (BAD, FAIL, BAD, "頑健でない"), (BAD, THIN, BAD, "頑健でない"),
    (GOOD, FAIL, BAD, "確かめられなかった"), (MAYBE, FAIL, BAD, "確かめられなかった"),
    (BAD, PASS, None, "閉じる"), (GOOD, FAIL, None, "閉じる"), (BAD, THIN, THIN, "閉じる"),   # 対照を計算できなかった: 理由は決められない
    (GOOD, PASS, None, "候補"), (MAYBE, THIN, None, "確認できない"),
    (THIN, PASS, GOOD, "判定しない"), (THIN, THIN, None, "判定しない"),
])
def test_the_row_of_the_table_after_the_verdict(verdict, check, control, row):
    got = R.outcome(verdict, check, control)
    assert got["row"] == row and got["text"]
    assert got["closed"] == (row in ("偏りの産物", "頑健でない", "確かめられなかった", "閉じる"))
    assert got["money"] == (row == "候補")                                # お金を入れる検討に進めるのは、1 行目だけ


def test_the_table_adds_the_notes_the_rules_ask_for():
    assert "見込みと逆" in R.outcome(GOOD, PASS, BAD)["text"] and "見込みと逆" not in R.outcome(GOOD, PASS, GOOD)["text"]
    assert "見込みと逆" in R.outcome(MAYBE, PASS, BAD)["text"]            # 「続ける」の行にも付く
    assert "見込みと逆" not in R.outcome(GOOD, THIN, BAD)["text"] and "見込みと逆" not in R.outcome(BAD, PASS, BAD)["text"]     # 確認が通った行だけ
    assert "生存者バイアス" in R.outcome(BAD, FAIL, GOOD)["text"] and "生存者バイアス" not in R.outcome(BAD, FAIL, BAD)["text"].replace("生存者バイアスのせいとは書かない", "")
    assert "理由は決められない" in R.outcome(BAD, PASS, None)["text"]
    base = R.outcome(GOOD, PASS, GOOD, base_closed=True)                  # 入力を足す形は、土台の S-M2 が閉じたら候補にしない
    assert base["row"] == "土台が閉じた" and not base["money"] and base["closed"]
    cut = R.outcome(GOOD, PASS, GOOD, unclipped_mean=-0.0001)             # 切り捨てない版の平均が 0 以下なら、候補にしない（8.3）
    assert cut["row"] == "候補" and not cut["money"] and "切り捨てに頼った利益" in cut["text"]
    assert R.outcome(GOOD, PASS, GOOD, unclipped_mean=0.0001)["money"] and R.outcome(MAYBE, PASS, GOOD, unclipped_mean=-1.0)["row"] == "続ける"
    assert not R.outcome(GOOD, PASS, GOOD, unclipped_mean=0.0)["money"] and not R.outcome(GOOD, PASS, GOOD, unclipped_mean=float("nan"))["money"]
    assert "切り捨てに頼った利益" not in R.outcome(BAD, PASS, BAD, unclipped_mean=-1.0)["text"]      # 閉じた行には、足さない
    for row, got in (("土台が閉じた", R.outcome(MAYBE, PASS, GOOD, base_closed=True)), ("土台が閉じた", R.outcome(GOOD, THIN, GOOD, base_closed=True)),
                     ("頑健でない", R.outcome(BAD, PASS, BAD, base_closed=True)), ("偏りの産物", R.outcome(GOOD, FAIL, GOOD, base_closed=True)),
                     ("判定しない", R.outcome(THIN, PASS, GOOD, base_closed=True))):
        assert got["row"] == row and not got["money"]                     # 自分で閉じた行・判定しない行は、その理由のまま
    seen = R.outcome(GOOD, PASS, GOOD, tradable_mean=0.0)                 # S-E1: 運用で買える開示だけの版がプラスでなければ、候補にしない（8.4）
    assert seen["row"] == "候補" and not seen["money"] and "運用で買える形では利益が見えていない" in seen["text"]
    assert R.outcome(GOOD, PASS, GOOD, tradable_mean=0.0001, unclipped_mean=0.0001)["money"]
    assert not R.outcome(MAYBE, PASS, GOOD, tradable_mean=1.0, unclipped_mean=1.0)["money"]            # 続ける行は、どちらが良くてもお金は入れない
    with pytest.raises(ValueError, match="確認の言葉"):
        R.outcome(GOOD, "とおる", GOOD)


# --------------------------------------------------------------------------- 偶然でもいくつ通るか
def test_the_three_conditions_are_given_with_the_verdicts():
    assert R.verdicts(_months(0.005, 0.005), 0.10, 97)["pass3"] is True   # ④（偶然より良い割合）は、ここでは見ない
    assert R.verdicts(_months(0.005, 0.005), 0.10, 97)["verdict_first"] == "使えない"
    assert R.verdicts(_months(0.008, 0.001), 0.99, 97)["pass3"] is False  # ② 後半だけの t 値が足りない
    assert R.verdicts(_months(0.01, -0.0001), 0.99, 97)["pass3"] is False and R.verdicts(_months(0.002, 0.002), 0.99, 97)["pass3"] is False
    late = R.verdicts(_months(0.0005, 0.0036), 0.99, 97)                  # ③ 後半だけなら 1.65 を超えるが、全期間では届かない
    assert late["t2"] > ST.T_MIN > late["t"] > 0 and late["mean1"] > 0 and late["pass3"] is False and late["verdict_first"] == "使えない"
    early = R.verdicts(_months(-0.0001, 0.008), 0.99, 97)                 # ① 前半がマイナス（t 値は、どちらも足りている）
    assert early["t2"] > ST.T_MIN and early["t"] > ST.T_MIN and early["pass3"] is False and early["verdict_first"] == "使えない"
    assert R.verdicts(pd.Series(dtype=float), None, 97)["pass3"] is False


def _flips_by_hand(series: dict, months: pd.DatetimeIndex, n: int, seed: int) -> np.ndarray:
    """符号の入れ替えを 1 回ずつ、元の部品（ST.t_value）で数え直す。"""
    signs = np.random.default_rng(seed).choice((-1.0, 1.0), size=(n, len(months)))
    want = np.zeros(n, dtype=int)
    for i in range(n):
        for d in series.values():
            x = d * pd.Series(signs[i], months).reindex(d.index)
            a, b = x[x.index < R.SPLIT], x[x.index >= R.SPLIT]
            want[i] += bool(len(a) and len(b) and a.mean() > 0 and b.mean() > 0 and ST.t_value(b) >= ST.T_MIN and ST.t_value(x) >= ST.T_MIN)
    return want


def test_counting_how_many_pass_by_chance_flips_whole_months_and_splits_at_the_date():
    rng = np.random.default_rng(5)
    months = pd.date_range("2016-01-31", periods=48, freq="ME")
    base = 0.004 * rng.standard_normal(48)
    series = {"a": pd.Series(0.004 + base, months), "b": pd.Series(0.003 + base + 0.001 * rng.standard_normal(48), months)[6:],
              "c": pd.Series(0.002 + 0.004 * rng.standard_normal(20), months[:20]),             # 後半（2018-01〜）が無い: 通らない
              "d": pd.Series(0.01 + 0.001 * rng.standard_normal(26), months[22:])}              # 前半は 2 か月だけ
    got = R.flip_counts(series, n=300, seed=3)
    assert (got == _flips_by_hand(series, months, 300, 3)).all() and got.max() >= 2 and 0 < got.mean() < 1
    few = pd.date_range("2017-10-31", periods=6, freq="ME")              # 月が少ないとき: t 値は、月の数 − 1 で割るばらつきから（ST.t_value と同じ）
    edge = {"e": pd.Series([0.045, -0.015, 0.01, 0.010, 0.011, 0.012], few)}
    assert 1.51 < ST.t_value(edge["e"]) < ST.T_MIN and ST.t_value(edge["e"]) * np.sqrt(6 / 5) > ST.T_MIN
    by_hand = _flips_by_hand(edge, few, 400, 4)
    signs = np.random.default_rng(4).choice((-1.0, 1.0), size=(400, 6))
    assert (signs > 0).all(axis=1).any() and (R.flip_counts(edge, n=400, seed=4) == by_hand).all() and by_hand.any()
    assert not R.flip_counts({"c": series["c"]}, n=50).any()                                    # 片方の半分が無ければ、1 回も通らない
    two = pd.Series([0.01, 0.011], pd.to_datetime(["2018-01-31", "2018-02-28"]))               # 後半が 2 か月だけ: t 値が無いので通らない
    assert not R.flip_counts({"x": pd.concat([series["a"][:24], two])}, n=200).any()
    assert len(R.flip_counts(series, n=0)) == 0 and len(R.flip_counts(series, n=1001)) == 1001
    late = R.flip_counts(series, split="2019-01-01", n=300, seed=3)
    assert (late != got).any()                                                                  # 境の日付を変えれば、数も変わる


# --------------------------------------------------------------------------- 通しの計算（S-M2・S-F1・S-M2b）
def _study_world(days: int = 330, names: int = 130, seed: int = 0):
    """2017-07 から 15 か月。対象は 90 社（途中で 20 社が入れ替わる）、今の一覧は別の 90 社。出来高・売買代金つき。"""
    open_, close = plain(days, names, seed=seed, start="2017-07-03")
    cols = np.arange(names)
    half = (np.arange(days) >= days // 2)[:, None]
    pit = pd.DataFrame(np.where(half, (cols >= 20) & (cols < 110), cols < 90), close.index, close.columns)
    now = pd.DataFrame(np.broadcast_to(cols >= 40, (days, names)).copy(), close.index, close.columns)
    volume = pd.DataFrame(np.random.default_rng(seed + 1).integers(1_000, 90_000, size=close.shape).astype(float), close.index, close.columns)
    return make(open_, close, pit=pit, now=now, volume=volume, value=close * volume)


def _scorer(noise: float, calls: list | None = None):
    """点数の作り方の替え玉: これから 5 日の値動き ＋ 雑音（noise が小さいほど良く当たる。足す入力があるときは、別の雑音）。"""
    def scorer(u: R.World, member: pd.DataFrame, extra):
        if calls is not None:
            calls.append((bool(member.equals(u.pit)), None if extra is None else sorted(extra)))
        ahead = u.close.shift(-5) / u.close - 1
        rng = np.random.default_rng(7 if extra is None else 8)
        return (ahead.fillna(0.0) + noise * rng.standard_normal(ahead.shape)).where(R.eligible(u, member))
    return scorer


def test_the_study_puts_the_parts_together_for_both_universes():
    w = _study_world()
    calls: list = []
    scorer = _scorer(0.03, calls)
    res = R.study(w, 103, 6, "first", True, scorer=scorer, draws=20, flips=200, log=quiet)
    assert res["trials"] == 109 and res["threshold"] == pytest.approx(2.5608, abs=1e-4) and res["before"] == 103 and res["planned"] == 6
    assert res["reading"] == "first" and res["dividends"] is True and res["names"] == 130 and res["done"] == ["S-M2", "S-F1", "S-M2b"]
    assert (res["first"], res["last"]) == (w.index[0], w.index[-1])
    volume_names = sorted(R.volume_inputs(w))
    assert calls == [(True, None), (True, volume_names), (False, None), (False, volume_names)] and len(volume_names) == 5
    e_pit, e_now = R.eligible(w, w.pit), R.eligible(w, w.now)
    m2, m2c = R.arm(w, scorer(w, w.pit, None), e_pit, 20), R.arm(w, scorer(w, w.now, None), e_now, 20)
    f1, f1c = R.compare(w, scorer(w, w.pit, {"x": 1}), m2, 20), R.compare(w, scorer(w, w.now, {"x": 1}), m2c, 20)
    keys = ("status", "days", "names", "pool", "real", "share")
    for name, a, c, base in (("S-M2", m2, m2c, None), ("S-F1", f1, f1c, m2)):
        t = res["tests"][name]
        assert t["pit"] == R.verdicts(a["d"], a["placebo"], 109) and t["control"] == R.verdicts(c["d"], c["placebo"], 109)
        assert t["pit"]["mean"] != t["control"]["mean"] and t["bias"] == R.bias(c["d"], a["d"]) and t["gross"] == a["real"]
        check = R.confirm(w, a["sel"], e_pit, 20)
        assert t["check"] == {k: check[k] for k in keys} and check["days"] >= R.MIN_DAYS and check["names"] >= R.MIN_NAMES
        assert t["refs"] == R.references(w, a, base=base) and t["d"].equals(a["d"])
    s2 = res["tests"]["S-M2"]
    assert s2["pit"]["verdict_first"] == "使えそう" and s2["check"]["status"] == "通る" and s2["rows"]["verdict_first"]["row"] == "候補"
    assert s2["rows"]["verdict_first"] == R.outcome("使えそう", "通る", s2["control"]["verdict_first"], unclipped_mean=s2["refs"]["unclipped"]["mean"])
    assert s2["rows"]["verdict"] == R.outcome(s2["pit"]["verdict"], "通る", s2["control"]["verdict"], unclipped_mean=s2["refs"]["unclipped"]["mean"])
    b, bc = R.weekly_arm(w, scorer(w, w.pit, None), e_pit, 20), R.weekly_arm(w, scorer(w, w.now, None), e_now, 20)
    t = res["tests"]["S-M2b"]
    assert t["pit"] == R.verdicts(b["d"], b["placebo"], 109) and t["control"] == R.verdicts(bc["d"], bc["placebo"], 109) and t["bias"] == R.bias(bc["d"], b["d"])
    fx = R.weekly_forward(w.r, R.bench(w.r, e_pit.to_numpy()), b["starts"], skip=w.skip)
    check = R.confirm(w, b["sel"], e_pit, 20, fx=fx)
    assert t["check"] == {k: check[k] for k in keys} and t["check"]["days"] > 100 and t["check"] != {k: R.confirm(w, b["sel"], e_pit, 20)[k] for k in keys}
    assert t["refs"] == R.references(w, b, weights=R.weekly_book) and t["refs"] != R.references(w, b)
    series = {n: res["tests"][n]["d"] for n in res["done"]}
    real = sum(res["tests"][n]["pit"]["pass3"] for n in res["done"])
    assert res["chance"] == R.W.chance(real, R.flip_counts(series, n=200)) and res["chance"]["real"] == real >= 1 and res["original"] is None


def test_the_weekly_form_is_not_computed_when_the_base_is_closed_or_not_chosen():
    w = _study_world()
    off = R.study(w, 103, 4, "registered", False, scorer=_scorer(0.03), draws=5, flips=0, log=quiet)
    assert off["done"] == ["S-M2", "S-F1"] and "案 B" in off["tests"]["S-M2b"]["skipped"] and off["trials"] == 107 and off["chance"] is None
    noise = R.study(w, 103, 6, "first", True, scorer=_scorer(50.0), draws=5, flips=50, log=quiet)      # でたらめな点数: S-M2 は「使えない」→ 閉じる
    s2 = noise["tests"]["S-M2"]
    assert s2["pit"]["verdict_first"] == "使えない" and s2["rows"]["verdict_first"]["closed"] and noise["done"] == ["S-M2", "S-F1"]
    assert "S-M2 が閉じた" in noise["tests"]["S-M2b"]["skipped"]
    f1 = noise["tests"]["S-F1"]["rows"]["verdict_first"]
    assert f1["closed"] and not f1["money"]                              # 土台が閉じたら、足した版も候補にしない


def test_a_good_added_version_is_still_no_candidate_when_the_base_is_closed():
    w = _study_world()

    def scorer(u, member, extra):                                         # 今の版はでたらめ、足した版だけ良く当たる
        return _scorer(50.0 if extra is None else 0.005)(u, member, extra)

    res = R.study(w, 103, 6, "first", True, scorer=scorer, draws=20, flips=0, log=quiet)
    f1 = res["tests"]["S-F1"]
    assert res["tests"]["S-M2"]["rows"]["verdict_first"]["closed"] and f1["pit"]["verdict_first"] == "使えそう" and f1["check"]["status"] == "通る"
    assert f1["rows"]["verdict_first"]["row"] == "土台が閉じた" and not f1["rows"]["verdict_first"]["money"]


def test_the_study_refuses_an_unknown_reading_and_a_world_without_volume():
    w = _study_world(days=120)
    with pytest.raises(ValueError, match="読み方"):
        R.study(w, 103, 6, "1 回目", True, scorer=_scorer(1.0), draws=1, flips=0, log=quiet)
    with pytest.raises(ValueError, match="出来高"):
        R.study(replace(w, volume=None), 103, 6, "first", True, scorer=_scorer(1.0), draws=1, flips=0, log=quiet)
    with pytest.raises(ValueError, match="出来高"):
        R.study(replace(w, value=None), 103, 6, "first", True, scorer=_scorer(1.0), draws=1, flips=0, log=quiet)


def test_the_study_learns_with_the_real_scores_unless_told_otherwise(monkeypatch):
    w = _study_world(days=120)
    seen: list = []

    def fake(u, member, extra=None, log=print, **kw):
        seen.append((bool(member.equals(u.pit)), None if extra is None else len(extra), kw))
        log("学んだ")
        return _scorer(1.0)(u, member, extra)

    monkeypatch.setattr(R, "scores", fake)
    said: list = []
    R.study(w, 103, 6, "first", False, draws=1, flips=0, log=said.append)
    assert seen == [(True, None, {}), (True, 5, {}), (False, None, {}), (False, 5, {})] and said.count("学んだ") == 4


def test_the_gap_to_the_original_m2_is_the_control_minus_the_given_series():
    w = _study_world()
    scorer = _scorer(0.03)
    m2c = R.arm(w, scorer(w, w.now, None), R.eligible(w, w.now), 5)["d"]
    original = (m2c - 0.001).iloc[2:]                                     # 元の M2 の月ごとの系列（2 か月短い）
    res = R.study(w, 103, 6, "first", False, scorer=scorer, draws=5, flips=0, original=original, log=quiet)
    assert res["original"]["n"] == len(m2c) - 2 and res["original"]["mean"] == pytest.approx(0.001)


# --------------------------------------------------------------------------- 報告
def _report_result(**kw):
    args = {"before": 103, "planned": 6, "reading": "first", "weekly": True, "scorer": _scorer(0.03), "draws": 20, "flips": 200, "log": quiet}
    return R.study(_study_world(), **{**args, **kw})


def test_the_report_gives_the_verdicts_with_both_readings_and_the_row_of_the_table():
    res = _report_result()
    s2 = res["tests"]["S-M2"]
    s2["pit"]["verdict"] = s2["control"]["verdict"] = "まだ判断できない"    # 登録どおりの読みでは線に届かなかった、という場合（時点ごとの版も、対照も）
    s2["rows"]["verdict"] = R.outcome("まだ判断できない", "通る", s2["control"]["verdict"])
    assert s2["control"]["verdict_first"] == "使えそう"
    text = R.report(res, checks=["- 点検の行 1", "- 点検の行 2"], made="2027-01-10 09:30")
    assert text.count("参考の読みでは") == 1                               # 2 つの読みで行が同じ検証には、書かない
    head, one, two, three, four = text.split("\n## ")
    assert one.startswith("1. 判定") and two.startswith("2. 対照") and three.startswith("3. 参考") and four.startswith("4. 点検")
    assert "nan" not in text and "None" not in text and "NaT" not in text
    assert "計算した日時: 2027-01-10 09:30" in head and "2017-07-03〜2018-10-05" in head and "会社 130" in head
    assert "計算の前 103 ＋ この文書で計画した 6 ＝ 109" in head and "2.561" in head and "計算したのは 3 つ（S-M2・S-F1・S-M2b）" in head
    assert "**`docs/review.md` に書く試した数は 106**（計算の前 103 ＋ 計算した 3。計算しなかった検証は数えない。8.2 の 7）" in head     # 109 ではない
    assert "**配当込み**" in head and "代わりの主" not in head
    assert "判定の読み方**（計算の前に利用者が決めた）: 1 回目として" in head and "もう一方の読み（登録どおり" in head
    row = next(x for x in one.splitlines() if x.startswith("| S-M2（"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    v = s2["pit"]
    assert cells[1] == "**使えそう**" and cells[2] == "まだ判断できない" and cells[3] == str(v["n"]) and len(cells) == 12
    assert cells[4] == f"{v['mean'] * 100:+.2f}%（{v['mean'] * 1200:+.1f}%）" and cells[5] == f"{v['mean1'] * 100:+.2f}%" and cells[6] == f"{v['mean2'] * 100:+.2f}%"
    assert cells[7] == f"{v['t']:.2f}" and cells[8] == f"{v['t2']:.2f}" and cells[9] == f"{v['placebo'] * 100:.1f}%"
    assert cells[10] == "通る" and cells[11] == "使えそう"
    assert "- **S-M2 → 候補**: 少額の本番の候補" in one and "（参考の読みでは「続ける」）" in one
    c = s2["check"]
    assert f"**通る** — 延べ {c['days']:,}（最低 500）・会社 {c['names']:,}（最低 30）" in one and f"でたらめより良い割合 {c['share'] * 100:.1f}%" in one
    assert "お金を入れる検討に進めるもの: " + "・".join(n for n in res["done"] if res["tests"][n]["rows"]["verdict_first"]["money"]) in one
    ch = res["chance"]
    assert f"本物で満たしたのは {ch['real']} つ" in one and f"平均 {ch['mean']:.3f} つ" in one and f"本物の数以上が通る割合は {ch['atleast'] * 100:.1f}%" in one
    assert f"S-M2 {s2['gross'] * 100:+.3f}%" in one
    k, b = s2["control"], s2["bias"]
    crow = [x.strip() for x in next(x for x in two.splitlines() if x.startswith("| S-M2 |")).strip("|").split("|")]
    assert crow[1] == f"{k['mean'] * 100:+.2f}%（{k['mean'] * 1200:+.1f}%）" and crow[2] == f"{k['t']:.2f}" and crow[5] == "使えそう（まだ判断できない）"
    assert crow[6] == f"{b['mean'] * 100:+.2f}%／{b['mean'] * 1200:+.1f}%" and crow[7] == f"{b['t']:.2f}" and crow[8] == str(b["n"])
    assert "元の M2 の月ごとの系列を渡していない" in two
    f = s2["refs"]
    assert f"月の平均 {f['unclipped']['mean'] * 100:+.2f}%（年率 {f['unclipped']['mean'] * 1200:+.1f}%）・t 値 {f['unclipped']['t']:.2f}" in three
    assert f"持っていた株の延べ {f['big']['held']:,} のうち" in three and f"最後の 5 取引日を除いた版（4.1）: 月の平均 {f['last_days']['mean'] * 100:+.2f}%" in three
    assert f"配当のもう一方の作り方（4.1）: 月の平均 {f['other_dividends']['mean'] * 100:+.2f}%" in three
    assert four.splitlines()[2:] == ["- 点検の行 1", "- 点検の行 2"]


def test_the_report_swaps_the_columns_for_the_registered_reading_and_names_what_was_skipped():
    original = pd.Series([0.001, 0.003, 0.002], pd.to_datetime(["2018-03-31", "2018-04-30", "2018-05-31"]))
    res = _report_result(reading="registered", weekly=False, original=original)
    s2 = res["tests"]["S-M2"]
    s2["pit"]["verdict"] = "まだ判断できない"
    s2["rows"]["verdict"] = R.outcome("まだ判断できない", "通る", s2["control"]["verdict"])
    s2["refs"]["other_dividends"] = None
    text = R.report(res)
    row = next(x for x in text.splitlines() if x.startswith("| S-M2（"))
    assert "| **まだ判断できない** | 使えそう |" in row and "- **S-M2 → 続ける**" in text and "（参考の読みでは「候補」）" in text
    assert "判定の読み方**（計算の前に利用者が決めた）: 登録どおり" in text and "もう一方の読み（1 回目として" in text
    assert "- **S-M2b（週 1 回・上位 10 銘柄・次の日の引けで買う）: 計算していない** — 8.5 の案 B" in text and "| S-M2b" not in text
    assert "計算したのは 2 つ（S-M2・S-F1）" in text and "偶然でもいくつ通るか" in text
    assert f"**`docs/review.md` に書く試した数は {res['before'] + 2}**（計算の前 {res['before']} ＋ 計算した 2。" in text
    g = res["original"]
    assert f"対照の S-M2 − 元の M2（Yahoo）の月ごとの差: 平均 {g['mean'] * 100:+.2f}%（年率 {g['mean'] * 1200:+.1f}%）・t 値 {g['t']:.2f}・3 か月" in text
    assert "配当のもう一方の作り方（4.1）: 作れない（配当金のデータが無い）" in text and "計算した日時" not in text
    assert "（点検の行は、計算の前に画面に出したもの）" in text and "nan" not in text and "None" not in text
    res["dividends"], res["chance"] = False, None
    text = R.report(res)
    assert "**代わりの主**" in text and "**配当込み**" not in text and "偶然でもいくつ通るか" not in text


def test_the_report_shows_dashes_when_there_is_no_verdict():
    res = _report_result(scorer=_scorer(50.0), draws=2, flips=20)
    t = res["tests"]["S-F1"]
    t["pit"] = R.verdicts(pd.Series(dtype=float), None, 109)             # 月が足りず、判定の言葉を出せなかった場合
    t["control"] = R.verdicts(pd.Series(dtype=float), None, 109)
    t["bias"] = R.bias(pd.Series(dtype=float), pd.Series(dtype=float))
    t["rows"] = {k: R.outcome("判定できない", "判定できない", "判定できない") for k in ("verdict", "verdict_first")}
    text = R.report(res)
    row = next(x for x in text.splitlines() if x.startswith("| S-F1（"))
    assert "| **判定できない** | 判定できない | 0 | –（–） | – | – | – | – | – |" in row and "- **S-F1 → 判定しない**" in text
    assert "nan" not in text and "None" not in text and "計算していない** — S-M2 が閉じた" in text


def test_the_control_is_judged_with_its_own_numbers_and_decides_the_row():
    w = _study_world()

    def scorer(u, member, extra):                                         # その時点の対象では良く当たり、今の一覧ではでたらめ
        return _scorer(0.03 if member.equals(u.pit) else 50.0)(u, member, extra)

    res = R.study(replace(w, dividends=False), 103, 6, "first", False, scorer=scorer, draws=20, flips=0, log=quiet)
    assert res["dividends"] is False
    t = res["tests"]["S-M2"]
    assert t["pit"]["placebo"] == 1.0 and t["control"]["placebo"] < 0.95 and t["control"]["verdict_first"] == "使えない"
    assert t["pit"]["verdict_first"] == "使えそう" and t["check"]["status"] == "通る"
    assert t["rows"]["verdict_first"]["row"] == "候補" and "見込みと逆" in t["rows"]["verdict_first"]["text"]     # 対照の方が弱い: 行は変えず、注が付く


def test_a_profit_that_needs_the_cut_at_30_percent_is_no_candidate():
    good, weak = _months(0.01, 0.01), _months(0.004, 0.004)
    check = {"status": "通る", "days": 900, "names": 60, "pool": 5000, "real": 0.01, "share": 1.0, "null": np.zeros(3)}
    arm = {"d": good, "placebo": 1.0, "real": 0.0005}

    def refs(mean: float) -> dict:
        return {"unclipped": {"n": 192, "mean": mean, "t": 1.0}}

    cut = R._one(arm, {"d": weak, "placebo": 0.99, "real": 0.0002}, check, refs(-0.0001), 109)
    assert cut["pit"]["verdict_first"] == "使えそう" and cut["rows"]["verdict_first"]["row"] == "候補" and not cut["rows"]["verdict_first"]["money"]
    assert "切り捨てに頼った利益" in cut["rows"]["verdict_first"]["text"] and "null" not in cut["check"] and cut["gross"] == 0.0005
    fine = R._one(arm, {"d": weak, "placebo": 0.99, "real": 0.0002}, check, refs(0.0001), 109)
    assert fine["rows"]["verdict_first"]["money"] and fine["rows"]["verdict"]["money"] and fine["bias"]["mean"] == pytest.approx(-0.006)


def test_in_a_world_where_nothing_can_be_predicted_the_study_closes_m2_as_a_product_of_the_bias():
    """8.7 の 9 の世界を、通しの計算に流す（本物の学習で）: 時点ごとの版は 0 の近く、今残っている会社だけの版は良く見える → 4.5 の 4 行目。"""
    open_, close, lists = toy(days=700, alive=150, start="2016-06-01")
    pit = S.topix500(lists, close.index, close.columns)
    now = R.control_members(close, close.iloc[-1].notna().to_numpy(), pit.to_numpy().any(axis=1))
    volume = pd.DataFrame(np.random.default_rng(0).integers(1_000, 90_000, size=close.shape).astype(float), close.index, close.columns).where(close.notna())
    w = make(open_, close, pit=pit, now=now, volume=volume, value=close * volume)
    res = R.study(w, 103, 6, "first", True, draws=30, flips=200, log=quiet,
                  scorer=lambda u, member, extra: R.scores(u, member, extra, params=dict(FAST, max_leaf_nodes=8), log=quiet))
    m2, f1 = res["tests"]["S-M2"], res["tests"]["S-F1"]
    assert m2["pit"]["verdict_first"] == "使えない" and abs(m2["pit"]["t"]) < 1.65                # 時点ごとの版: 何も見えない
    assert m2["control"]["verdict_first"] == "使えそう" and m2["control"]["t"] > 5                 # 今残っている会社だけの版: 良く見える
    assert m2["bias"]["mean"] * 12 > 0.15 and m2["bias"]["t"] > 3                                  # 偏りの大きさ（年 +15% より大きい世界に作ってある）
    assert m2["check"]["status"] == "通らない" and m2["check"]["days"] >= R.MIN_DAYS and m2["check"]["names"] >= R.MIN_NAMES
    assert m2["rows"]["verdict_first"]["row"] == m2["rows"]["verdict"]["row"] == "偏りの産物" and m2["rows"]["verdict_first"]["closed"]
    assert "S-M2 が閉じた" in res["tests"]["S-M2b"]["skipped"] and res["done"] == ["S-M2", "S-F1"]
    assert f1["rows"]["verdict_first"]["closed"] and not f1["rows"]["verdict_first"]["money"] and res["chance"]["real"] == 0
    assert m2["refs"]["last_days"]["mean"] > m2["refs"]["unclipped"]["mean"] + 0.01               # 消える前の最後の 5 日を除くと、良く見える（参考の列）
    text = R.report(res)
    assert "- **S-M2 → 偏りの産物**: 生存者バイアスの産物として閉じる" in text and "お金を入れる検討に進めるもの: 無い" in text and "nan" not in text
