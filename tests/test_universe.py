import numpy as np
import pandas as pd
import pytest

from cfdbot.backtest import BacktestConfig, FilterConfig, Sleeve, run_backtest
from cfdbot.context import yahoo_csv_frame
from cfdbot.strategies import make_strategy
from cfdbot.universe import (BY_KEY, GROUPS, UNIVERSE, at_vol, day_returns, group_portfolio, hold_returns,
                             market_instrument, portfolio, rank_corr, selection_test, sharpe, timeframe_costs,
                             with_costs)


def test_universe_is_well_formed():
    assert len(UNIVERSE) == 59
    assert len(BY_KEY) == len(UNIVERSE)                       # キーが重ならない
    assert len({m.ticker for m in UNIVERSE}) == len(UNIVERSE)
    assert all(m.group in GROUPS for m in UNIVERSE)
    assert [m.key for m in UNIVERSE if m.group == "core"] == ["GOLD", "SILVER", "WTI", "BRENT"]


def test_yahoo_frame_drops_isolated_bad_closes_and_cuts_broken_data(tmp_path):
    p = tmp_path / "x.csv"
    pd.DataFrame({"date": ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"],
                  "open": [0.0, 10.0, 10.0, -14.0], "high": [11, 11, 11, 11], "low": [9, 9, 9, -16.0],
                  "close": [10.0, 10.5, -37.0, 11.0]}).to_csv(p, index=False)
    f = yahoo_csv_frame(p, repair=True)
    assert len(f) == 3 and f["open"].iloc[0] == 10.0           # 終値が負の 1 日だけ省く（WTI の 2020-04-20 の形）
    assert f["open"].iloc[-1] == 11.0 and f["low"].iloc[-1] == 11.0   # 終値が正の日の負の始値・安値は終値で埋める
    assert len(yahoo_csv_frame(p)) == 3                        # 既定でも同じ
    q = tmp_path / "broken.csv"
    pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=12).strftime("%Y-%m-%d"),
                  "open": 10.0, "high": 11.0, "low": 9.0,
                  "close": [10.0, 10.0, 10.0] + [0.0] * 9}).to_csv(q, index=False)
    assert len(yahoo_csv_frame(q)) == 3                        # 0 の日が多ければ壊れたデータ: 最初の 0 の日から先を使わない


def test_costs_scale_with_price_and_run_in_backtest(oil_df):
    m = BY_KEY["SP500"]
    frame = oil_df.iloc[:400][["open", "high", "low", "close"]]
    f = with_costs(frame, m)
    inst = market_instrument(m)
    assert f["spread"].iloc[0] * inst.point_size == pytest.approx(GROUPS["index"].cost * frame["close"].iloc[0])
    strat = make_strategy("donchian", entry_period=20, exit_period=10, trend_ema=0)
    # 研究と同じく、スプレッドはデータの列（仕様値 0 との比較で止めない）
    cfg = BacktestConfig(initial_equity=10_000_000, filters=FilterConfig(oil_events=False, no_entry_after_fri_et=None,
                                                                         max_spread_mult=float("inf")))
    res = run_backtest({m.key: f}, {m.key: inst}, [Sleeve(m.key, strat)], cfg)
    assert len(res.trades) > 0
    assert (res.trades["qty"] % 1 != 0).any()                 # 数量はほぼ連続（最小単位の影響を受けない）
    r = day_returns(res.equity)
    assert len(r) > 50 and r.index.tz is None             # H4 の 400 本 ≒ 66 取引日


def _returns(n=2000, k=6, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2005-01-03", periods=n)
    return pd.DataFrame(rng.normal(0.0002, 0.01, (n, k)), index=idx, columns=[f"M{i}" for i in range(k)])


def test_portfolios_average_members_and_groups():
    r = _returns()
    p = portfolio(r, ["M0", "M1", "missing"])
    assert p.to_numpy() == pytest.approx(r[["M0", "M1"]].mean(axis=1).to_numpy())
    g = group_portfolio(r, {"a": ["M0"], "b": ["M1", "M2", "M3"]}, ["a", "b"])
    assert g.to_numpy() == pytest.approx(((r["M0"] + r[["M1", "M2", "M3"]].mean(axis=1)) / 2).to_numpy())
    assert sharpe(p) > sharpe(r["M0"]) - 1                    # 計算できる
    cagr, mdd = at_vol(r["M0"], 0.10)
    assert 0 < mdd < 1 and np.isfinite(cagr)


def test_selection_test_detects_persistence_only_when_present():
    rng = np.random.default_rng(1)
    n, k = 2500, 24
    idx = pd.bdate_range("2001-01-01", periods=n)
    skill = np.linspace(-0.5, 1.5, k) / np.sqrt(252) * 0.01   # 市場ごとに本当の差がある
    r = pd.DataFrame(rng.normal(skill, 0.01, (n, k)), index=idx, columns=[f"M{i}" for i in range(k)])
    split = idx[n // 2]
    h1, h2 = r[r.index < split], r[r.index >= split]
    sr1 = pd.Series({c: sharpe(h1[c]) for c in r})
    sr2 = pd.Series({c: sharpe(h2[c]) for c in r})
    sel = selection_test(sr1, h2, sr2, draws=500)
    assert sel.rho > 0.5 and sel.rho_p <= 0.05 and sel.pct_vs_random >= 0.95
    noise = pd.DataFrame(rng.normal(0.0001, 0.01, (n, k)), index=idx, columns=r.columns)
    h1, h2 = noise[noise.index < split], noise[noise.index >= split]
    sel0 = selection_test(pd.Series({c: sharpe(h1[c]) for c in r}), h2,
                          pd.Series({c: sharpe(h2[c]) for c in r}), draws=500)
    assert sel0.rho_p > 0.05 or sel0.pct_vs_random < 0.95
    assert rank_corr(np.arange(10.0), np.arange(10.0)) == pytest.approx(1.0)


def _crypto_days(n=120, seed=3):
    """土日も含む日足（Yahoo の暗号資産と同じ並び）を yahoo_csv_frame の形にしたもの。"""
    rng = np.random.default_rng(seed)
    d = pd.date_range("2024-01-01", periods=n, freq="D")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    o = np.r_[c[0], c[:-1]]
    opens = (d - pd.Timedelta(hours=6)).tz_localize("America/New_York").tz_convert("UTC")
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99, "close": c},
                        index=opens)


def test_hold_returns_match_close_to_close_on_strategy_dates():
    f = _crypto_days()
    r = hold_returns(f)
    assert r.iloc[0] == pytest.approx(f["close"].iloc[1] / f["close"].iloc[0] - 1)
    # 戦略の日ごとの資産と同じ日付（土日の分は金曜にまとまる）
    assert all(d.weekday() < 5 for d in r.index)
    week = f.iloc[:10]
    eq = pd.Series(week["close"].to_numpy(), index=week.index + pd.Timedelta(days=1))
    assert list(day_returns(eq).index) == list(hold_returns(week).index)


def test_yahoo_weekday_bars_count_four_days_a_week_and_crypto_five(tmp_path):
    """知っている、数え方のくせ（docs/universe.md 7 章の終わり）。今までの文書の数字とくらべられるように、変えない。"""
    g = np.random.default_rng(3)
    for days, week in ((pd.bdate_range("2015-01-05", "2020-12-31"), 4), (pd.date_range("2015-01-05", "2020-12-31"), 5)):
        close = 100 * np.cumprod(1 + 0.0002 + 0.01 * g.standard_normal(len(days)))
        p = tmp_path / f"{week}.csv"
        pd.DataFrame({"date": days.strftime("%Y-%m-%d"), **{c: close for c in ("open", "high", "low", "close")}}).to_csv(p, index=False)
        f = yahoo_csv_frame(p)
        r = day_returns(pd.Series(close, index=f.index + pd.Timedelta(days=1)))
        assert len(r) / ((days[-1] - days[0]).days / 7) == pytest.approx(week, abs=0.02)
        assert (1 + r).prod() == pytest.approx(close[-1] / close[0]) and r.tolist() == pytest.approx(hold_returns(f).tolist())
        if week == 4:                                          # 1 日ずつ数えたときの 1.12 倍
            each = pd.Series(close).pct_change().dropna()
            assert sharpe(r) / sharpe(each) == pytest.approx(1.12, abs=0.03)


def test_weekend_bars_can_enter_when_the_friday_rule_is_off():
    from .conftest import FixedSignals

    f = _crypto_days()
    sat = int(np.flatnonzero((f.index + pd.Timedelta(days=1)).tz_convert("America/New_York").weekday == 5)[0])
    m = BY_KEY["BTC"]
    inst = market_instrument(m)
    strat = FixedSignals(entries={sat: 1}, stop_dist=5.0)
    off = BacktestConfig(initial_equity=10_000_000,
                         filters=FilterConfig(oil_events=False, no_entry_after_fri_et=None, max_spread_mult=float("inf")))
    on = replace_filters(off, 12.0)
    assert len(run_backtest({m.key: with_costs(f, m)}, {m.key: inst}, [Sleeve(m.key, strat)], off).trades) == 1
    res = run_backtest({m.key: with_costs(f, m)}, {m.key: inst}, [Sleeve(m.key, strat)], on)
    assert res.trades.empty and set(res.rejections["reason"]) == {"weekend"}


def replace_filters(cfg, fri):
    from dataclasses import replace
    return replace(cfg, filters=replace(cfg.filters, no_entry_after_fri_et=fri))


def test_timeframe_costs_shrink_with_longer_bars():
    rng = np.random.default_rng(5)
    t = pd.date_range("2025-01-01", periods=24 * 200, freq="h", tz="UTC")
    c = 50000 * np.exp(np.cumsum(rng.normal(0, 0.006, len(t))))
    o = np.r_[c[0], c[:-1]]
    h = pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.001, "low": np.minimum(o, c) * 0.999, "close": c},
                     index=t)
    tc = timeframe_costs(h, {"x": 0.002})
    assert list(tc["timeframe"]) == ["1 時間足", "4 時間足", "日足"]
    assert tc["x"].is_monotonic_decreasing
    assert tc["x"].iloc[0] == pytest.approx(0.002 / (2.5 * tc["atr_pct"].iloc[0]))
    assert GROUPS["crypto"].weekend and not GROUPS["core"].weekend


def test_crypto_venues_follow_the_documented_fees():
    from cfdbot.universe import CRYPTO_JUDGED, CRYPTO_VENUES

    assert CRYPTO_VENUES["guide"].cost == GROUPS["crypto"].cost                   # 前回の目安と同じ
    assert CRYPTO_VENUES["guide"].financing == GROUPS["crypto"].financing
    assert CRYPTO_VENUES["gmo"].financing == pytest.approx(0.0004 * 365)          # 0.04%/日
    assert CRYPTO_VENUES["bitflyer"].financing == pytest.approx(0.0007 * 365)     # ＋ファンディング 0.01% × 3 回
    assert all(g.weekend and g.margin == 0.5 for g in CRYPTO_VENUES.values())     # 土日も動く・2 倍まで
    assert set(CRYPTO_JUDGED) == {"gmo", "bitflyer"}


def test_crypto_study_writes_a_verdict_for_each_venue(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path

    rng = np.random.default_rng(3)
    for key, days, freq in (("GOLD", 2600, "B"), ("SILVER", 2600, "B"), ("WTI", 2600, "B"), ("BRENT", 2600, "B"),
                            ("BTC", 3600, "D"), ("ETH", 3000, "D")):
        idx = pd.date_range("2014-09-17" if freq == "D" else "2015-01-01", periods=days, freq=freq)
        close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, days)))
        pd.DataFrame({"date": idx.strftime("%Y-%m-%d"), "open": close, "high": close * 1.01, "low": close * 0.99,
                      "close": close, "volume": 1.0}).to_csv(tmp_path / f"{key}.csv", index=False)
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("crypto_study", root / "scripts" / "crypto_study.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["crypto_study.py", "--data", str(tmp_path), "--out", str(tmp_path / "out")])
    mod.main()
    md = next((tmp_path / "out").glob("*/report.md")).read_text(encoding="utf-8")
    assert "GMOコイン 取引所（レバレッジ）: **" in md and "bitFlyer Crypto CFD: **" in md
    assert "選ぶ業者: **" in md
    # 束ねる検証（docs/bundle.md）が使う、業者ごとの「暗号資産だけ」の日ごとの成績も残す
    out = next((tmp_path / "out").glob("*/report.md")).parent
    gmo = pd.read_csv(out / "returns_crypto_gmo.csv", index_col=0)["ret"]
    bit = pd.read_csv(out / "returns_crypto_bitflyer.csv", index_col=0)["ret"]
    assert len(gmo) > 2000 and len(gmo) == len(bit)
    assert not np.allclose(gmo, bit) and np.corrcoef(gmo, bit)[0, 1] > 0.99      # 同じ売買で、コストだけが違う
