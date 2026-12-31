"""日本株の予行演習（docs/stocks_live.md、./cfd agents orders）の試験。作ったデータだけを使う。注文は出さない。"""

from __future__ import annotations

import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot.agents import decider as D
from cfdbot.agents import live as L

ROOT = Path(__file__).resolve().parents[1]
TODAY = pd.Timestamp("2026-11-04")          # 水曜


def _script():
    spec = importlib.util.spec_from_file_location("agents_live", ROOT / "scripts" / "agents.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ns(tmp_path, **kw):
    base = dict(root=str(tmp_path / "agents"), data=str(tmp_path / "stocks"), out=str(tmp_path / "out"), now=f"{TODAY:%Y-%m-%d} 13:10",
                setup=False, equity=None, deadline=None, real=False, fill=None, fee=0.0, status="約定", at="引け", on=None, error=None,
                memo=None, void=None, import_csv=None, report=False, no_fetch=True, sells_only=False, notify=False, notify_test=False,
                exclude=None)
    base.update(kw)
    return Namespace(**base)


def _index():
    idx = pd.bdate_range("2026-08-03", TODAY)
    return idx[idx != pd.Timestamp("2026-10-12")]          # スポーツの日（値段の無い平日）


def _prices(tmp_path, levels=None):
    idx = _index()
    cols = [f"{1000 + i}.T" for i in range(30)]
    lv = np.full(30, 2000.0) if levels is None else np.asarray(levels, dtype=float)
    rng = np.random.default_rng(0)
    close = pd.DataFrame(lv * np.exp(np.cumsum(rng.normal(0, 0.005, (len(idx), 30)), axis=0)), index=idx, columns=cols)
    d = tmp_path / "stocks"
    d.mkdir(parents=True, exist_ok=True)
    close.to_csv(d / "jp_close.csv")
    close.shift(1).bfill().to_csv(d / "jp_open.csv")
    return idx, cols, close


def _ledger_extra(tmp_path, days_tickers: dict, decided="13:05:30"):
    rows = []
    for day, tickers in days_tickers.items():
        rows.append((f"{day:%Y-%m-%d} {decided}", f"{day:%Y-%m-%d}", "1029.T", "random", 0.0, np.nan, np.nan, "会社R", "でたらめ"))
        for t in tickers:
            rows.append((f"{day:%Y-%m-%d} {decided}", f"{day:%Y-%m-%d}", t, "e1", 0.0, np.nan, np.nan, f"会社{t[:4]}",
                         "通期の純利益の会社予想 +12%（E1: 5% 以上の引き上げ）"))
    root = tmp_path / "agents"
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["decided_at", "date", "ticker", "book", "selector", "ir", "combined", "name", "reason"]).to_csv(
        root / "ledger_extra.csv", index=False)


def _e1(tickers):
    return pd.DataFrame({"ticker": tickers, "name": [f"会社{t}" for t in tickers], "reason": "E1"})


def test_business_days_follow_the_price_data_and_skip_holidays():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    assert L.bday_add(cal, pd.Timestamp("2026-10-09"), 1) == pd.Timestamp("2026-10-13")    # 10-12 は値段が無い（祝日）→ 飛ばす
    assert L.bday_add(cal, pd.Timestamp("2026-10-30"), 5) == pd.Timestamp("2026-11-06")    # 金曜に買えば翌週の金曜（土日を数えない）
    assert L.bday_add(cal, TODAY, 5) == pd.Timestamp("2026-11-11")                         # 値段の無い先は平日で数える（目安）
    assert L.bdays_after(cal, pd.Timestamp("2026-10-09"), pd.Timestamp("2026-10-14")) == 2
    assert L.bdays_after(cal, TODAY, TODAY) == 0


def test_plan_picks_five_by_date_seed_and_skips_expensive_cheap_and_held():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    cfg = {"equity_jpy": 300_000, "mode": "real", "deadline": "14:00"}
    now = TODAY + pd.Timedelta(hours=13, minutes=10)
    prev = pd.Series({"A": 2000.0, "B": 3000.0, "C": 4000.0, "D": 1500.0, "E": 2500.0, "F": 900.0, "G": 5000.0})
    close = pd.DataFrame([prev, prev * 1.01], index=[idx[-2], TODAY])
    rows = L.make_plan(TODAY, now, cfg, _e1(list("ABCDEFG")), "x", close, cal, {}, 300_000, None)
    df = pd.DataFrame(rows)
    chosen = D.random_pick(list("ABCDEFG"), 5, TODAY)
    assert sorted(df.loc[df["side"] == "買い", "ticker"]) == chosen                       # 7 社 → 日付を種にしたでたらめで 5 社
    assert sorted(df.loc[df["note"].str.contains("でたらめで外した", na=False), "ticker"]) == sorted(set("ABCDEFG") - set(chosen))
    b = df[df["side"] == "買い"].set_index("ticker")
    per = L.daily_budget(300_000) // 5
    assert L.daily_budget(300_000) == 42_857 and per == 8_571                            # D = X ÷ 7、1 銘柄 = D ÷ 5
    assert (b["shares"] == (per // prev[b.index]).astype(int)).all()                      # 前の終値で切り捨て
    assert (b["due"] == pd.Timestamp("2026-11-11")).all() and (b["margin_min"] == 50.0).all()

    prev2 = pd.Series({"X": 60_000.0, "Y": 120.0, "Z": 2000.0, "H": 2000.0})          # 高い・安い（100 株以上）・持っている株・ふつう
    close2 = pd.DataFrame([prev2, prev2], index=[idx[-2], TODAY])
    held = {"Z": L.Lot("Z", 5, idx[-6], idx[-6], 10_000.0, due=TODAY), "H": L.Lot("H", 4, idx[-6], idx[-6], 8_000.0, due=TODAY)}
    df2 = pd.DataFrame(L.make_plan(TODAY, now, cfg, _e1(["X", "Y", "Z"]), "x", close2, cal, held, 300_000, None)).set_index("ticker")
    assert "高くて買えない" in df2.loc["X", "note"] and "99 株を超える" in df2.loc["Y", "note"]
    assert df2.loc["Z", "side"] == "延長" and df2.loc["Z", "due"] == pd.Timestamp("2026-11-11") and df2.loc["Z", "shares"] == 5   # 売らず・買い足さず
    assert df2.loc["H", "side"] == "売り" and df2.loc["H", "shares"] == 4                  # 5 営業日たった株は売る
    assert not (df2["side"] == "買い").any()


def test_plan_without_buys_when_stopped_late_or_not_judged():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    cfg = {"equity_jpy": 300_000, "mode": "real", "deadline": "14:00"}
    prev = pd.Series({"A": 2000.0})
    close = pd.DataFrame([prev, prev], index=[idx[-2], TODAY])
    lot = {"S": L.Lot("S", 3, idx[-6], idx[-6], 6_000.0, due=TODAY)}
    early, late = TODAY + pd.Timedelta(hours=13, minutes=10), TODAY + pd.Timedelta(hours=13, minutes=40)
    stopped = pd.DataFrame(L.make_plan(TODAY, early, cfg, _e1(["A"]), "x", close, cal, lot, 300_000, "STOP（手で置いた）"))
    assert stopped.set_index("ticker").loc["A", "side"] == "買わない" and "STOP" in stopped.set_index("ticker").loc["A", "note"]
    assert stopped.set_index("ticker").loc["S", "side"] == "売り"                          # STOP でも、持っている株は予定の日に売る
    tardy = pd.DataFrame(L.make_plan(TODAY, late, cfg, _e1(["A"]), "x", close, cal, {}, 300_000, None))
    assert tardy["note"].iloc[0].startswith("間に合わない（受付の終わりまで 20 分")
    none = pd.DataFrame(L.make_plan(TODAY, early, cfg, None, None, close, cal, {}, 300_000, None))
    assert none["side"].tolist() == ["なし"] and "判断が無い日" in none["reason"].iloc[0]


def test_stop_rules_drawdown_mistakes_unsold_and_missing_prices():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    cfg = {"equity_jpy": 300_000}
    close = pd.DataFrame({"A": 1000.0, "B": 1000.0}, index=idx)
    assert L.stop_checks(cfg, (0, 241_000), [], {}, close, cal, TODAY, None) == []
    assert "80% を下回った" in L.stop_checks(cfg, (0, 239_000), [], {}, close, cal, TODAY, None)[0]
    errs = [(idx[-3], "x"), (idx[-25], "古い誤り")]
    assert L.stop_checks(cfg, (0, 300_000), errs, {}, close, cal, TODAY, None) == []      # 20 営業日より前の誤りは数えない
    errs.append((idx[-1], "y"))
    assert "誤りが 2 回" in L.stop_checks(cfg, (0, 300_000), errs, {}, close, cal, TODAY, None)[0]
    lot = {"A": L.Lot("A", 3, idx[-12], idx[-12], 3_000.0, due=idx[-7])}                   # 予定から 6 営業日売れていない
    assert "6 営業日売れていない" in L.stop_checks(cfg, (0, 300_000), [], lot, close, cal, TODAY, None)[0]
    close.loc[idx[-2]:, "B"] = np.nan
    lot = {"B": L.Lot("B", 3, idx[-3], idx[-3], 3_000.0, due=TODAY + pd.Timedelta(days=7))}
    assert "売買停止・上場廃止の恐れ" in L.stop_checks(cfg, (0, 300_000), [], lot, close, cal, TODAY, None)[0]
    assert "E1 の帳が閉じた" in L.stop_checks(cfg, (0, 300_000), [], {}, close, cal, TODAY, "閉じる（250 日）")[0]


def test_held_stock_missing_from_the_price_table_counts_as_no_price_and_nothing_crashes():
    """2026-11-10（総点検 A7）: 持っている株の列が値段の表に無い日（一覧から外れた・上場廃止・取り直しで落ちた）も、落ちずに決まり 3.3 を確かめる。"""
    idx = _index()
    cal = L.calendar(idx, TODAY)
    cfg = {"equity_jpy": 300_000, "mode": "dry", "deadline": "13:50"}
    now = TODAY + pd.Timedelta(hours=13, minutes=10)
    full = pd.DataFrame({"A": 1000.0, "B": 2000.0}, index=idx)
    lots = {"A": L.Lot("A", 3, idx[-6], idx[-6], 3_300.0, due=TODAY),                      # 売る日は今日
            "B": L.Lot("B", 2, idx[-3], idx[-3], 4_000.0, due=L.bday_add(cal, idx[-3], 5))}
    no_ev = pd.DataFrame(columns=["date", "ticker", "side", "shares", "price", "fee"])

    for close in (full.drop(columns="A"), full.iloc[:-1].drop(columns="A")):               # 列が無い（今日の行がまだ無い日も同じ）
        hits = L.stop_checks(cfg, (0, 300_000), [], lots, close, cal, TODAY, None)        # 前はここで TypeError になり、一覧も知らせも出なかった
        assert len(hits) == 1 and hits[0].startswith("A の値段が表に無い") and "2 営業日続けて無いのと同じ" in hits[0]
        assert "利用者に相談する" in hits[0]                                              # 日数を渡さない呼び方は、安全な側（当たる）
        one = L.gap_days(pd.DataFrame(columns=L.GAP_COLUMNS), lots, close, cal, TODAY)     # 記録が無い = 今日が 1 日目
        assert one == {"A": 1} and L.stop_checks(cfg, (0, 300_000), [], lots, close, cal, TODAY, None, gap_n=one) == []   # 1 日だけでは止めない（3.3 は 2 営業日続けて）
        watch = L.price_watch(lots, close, TODAY, one)
        assert len(watch) == 1 and watch[0].startswith("A の値段が今日は表に無い（確かめられた範囲で 1 営業日目。2 営業日続けて無ければ止める")
        day = L.price_day(close, TODAY)                                                   # 数え始めは、値段の表の最後の行の日（開いた日ではない）
        assert day == close.index[-1] and L.no_price_today(lots, close, TODAY) == ["A"]
        d1, d2, d3 = (L.bday_add(cal, day, -k) for k in (1, 2, 3))
        seen = pd.DataFrame({"date": [d1, d3], "ticker": ["A", "A"]})                      # 前の営業日も無かった（その前は 1 日あいている）
        two = L.gap_days(seen, lots, close, cal, TODAY)
        hits = L.stop_checks(cfg, (0, 300_000), [], lots, close, cal, TODAY, None, gap_n=two)
        assert two == {"A": 2} and len(hits) == 1 and hits[0].startswith("A の値段が表に無い（2 営業日続けて無い。") and "利用者に相談する" in hits[0]
        assert L.price_watch(lots, close, TODAY, two) == []
        assert L.gap_days(seen.iloc[1:], lots, close, cal, TODAY) == {"A": 1}              # 前の営業日の記録が無ければ、数え直し
        assert L.gap_days(pd.DataFrame({"date": [d1, d2], "ticker": ["A", "A"]}), lots, close, cal, TODAY) == {"A": 3}
        assert L.gap_days(pd.DataFrame({"date": [day], "ticker": ["A"]}), lots, close, cal, TODAY) == {"A": 1}   # 同じ表のまま開き直しても増えない
        assert L.price_gap(close, "A", TODAY) == L.NO_PRICE and L.price_gap(close, "B", TODAY) is None
        assert L.valued_at_cost(lots, close) == ["A"]
        assert L.cash_and_equity(300_000, no_ev, lots, close) == (300_000, 300_000 + 3_300 + 2 * 2000.0)   # 値段の無い株は買った値段で
        rows = L.make_plan(TODAY, now, cfg, _e1([]), "x", close, cal, lots, 300_000, None)
        assert [(r["ticker"], r["side"], r["shares"]) for r in rows] == [("A", "売り", 3)]   # 売りの予定は一覧に残る
        assert rows[0]["note"].startswith("値段が表に無い（Claude の値段の記録に、この株の値段が無い")
        assert rows[0]["note"].endswith("空運転なので、することは無い")                        # 読むのは利用者。空運転では SBI に持っていない株
        real = L.make_plan(TODAY, now, {**cfg, "mode": "real"}, _e1([]), "x", close, cal, lots, 300_000, None)
        assert real[0]["note"].endswith("SBI の画面で売れるかを見て、結果を Claude に伝える")    # 本物では、することを書く
        text = L.notice_text(rows, cfg, now)[1]
        assert "売り A 3 株（値段が表に無い" in text                                       # 知らせにも、値段が無いことが出る

    part = full.copy()
    part["A"] = 900.0
    part.loc[idx[-1]:, "A"] = np.nan                                                      # 列はあるが、最後の 1 日だけ無い → まだ当たらない
    assert L.price_gap(part, "A", TODAY) is None and L.stop_checks(cfg, (0, 300_000), [], lots, part, cal, TODAY, None) == []
    assert L.no_price_today(lots, part, TODAY) == ["A"]                                   # 値が空の日も書き留める（次の日に列が消えたら、続けて数える）
    assert L.price_day(pd.DataFrame(), TODAY) is None and L.no_price_today(lots, pd.DataFrame(), TODAY) == []
    part.loc[idx[-2]:, "A"] = np.nan                                                      # 2 営業日続けて無い → 当たる（今までどおりの文）
    assert L.price_gap(part, "A", TODAY) == "値段が 2 営業日続けて無い"
    assert "売買停止・上場廃止の恐れ" in L.stop_checks(cfg, (0, 300_000), [], lots, part, cal, TODAY, None)[0]
    assert L.cash_and_equity(300_000, no_ev, lots, part)[1] == 300_000 + 3 * 900.0 + 2 * 2000.0   # 最後に分かっている終値で数える
    assert L.valued_at_cost(lots, part) == []
    late = pd.DataFrame(L.make_plan(TODAY, now, cfg, None, None, part, cal, {"A": L.Lot("A", 3, idx[-9], idx[-9], 3_300.0, due=idx[-2])},
                                    300_000, None))
    assert late["note"].iloc[0].startswith("売りの遅れ 1 日目（5 日を超えたら止める）。値段が 2 営業日続けて無い")
    assert L.price_gap(full.iloc[:-1], "A", TODAY) is None                                # 今日の行がまだ無いだけなら当たらない

    fills = pd.DataFrame([{"id": "1", "recorded_at": "1", "mode": "real", "date": idx[-8], "ticker": "A", "side": "買い", "shares": 3, "price": 0.0,
                           "fee_yen": 0.0, "status": "不成立", "at": "引け"}])
    for empty in (pd.DataFrame(), full.iloc[:0], pd.DataFrame(index=idx)):                # 値段の表が空でも落ちない（どの株も「表に無い」）
        hits = L.stop_checks(cfg, (0, 300_000), [], lots, empty, L.calendar(empty.index, TODAY), TODAY, None)
        assert len(hits) == 2 and all("値段が表に無い" in h for h in hits)
        assert L.cash_and_equity(300_000, no_ev, lots, empty) == (300_000, 300_000 + 3_300 + 4_000)
        rows = pd.DataFrame(L.make_plan(TODAY, now, cfg, _e1(["C"]), "x", empty, cal, lots, 300_000, None)).set_index("ticker")
        assert rows.loc["A", "side"] == "売り" and rows.loc["C", "note"] == "前の営業日の値段が無い"
        rt = L.round_trips(fills, pd.DataFrame(columns=L.PLAN_COLUMNS), pd.DataFrame(columns=L.REF_COLUMNS), empty, cal)
        assert rt["status"].tolist() == ["不成立"] and not rt["done"].iloc[0]

    plan = pd.DataFrame([{"mode": "dry", "date": idx[-6], "ticker": "A", "side": "買い", "shares": 3, "prev_close": 1100.0},
                         {"mode": "dry", "date": TODAY, "ticker": "A", "side": "売り", "shares": 3, "prev_close": np.nan}])
    ev = L.events("dry", plan, pd.DataFrame(), full.drop(columns="A"))                    # 空運転の売り: 値段が表に無ければ、買った値段で売ったとみなす
    assert ev["price"].tolist() == [1100.0, 1100.0]                                       # 前は値段なしで、売りの代金が 0 円と数えられた
    assert L.cash_and_equity(300_000, ev, L.open_lots(ev, plan, pd.DataFrame(), "dry", cal), full.drop(columns="A")) == (300_000, 300_000)
    assert L.events("dry", plan, pd.DataFrame(), full)["price"].tolist() == [1100.0, 1000.0]   # 値段があれば、その日の終値（今までどおり）


def test_orders_command_dry_run_then_real_with_mistakes_and_stop(tmp_path, capsys):
    idx, cols, _ = _prices(tmp_path)
    mod = _script()
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path))                                                     # 設定が無ければ何もしない
    mod.cmd_orders(_ns(tmp_path, setup=True, equity=300_000))
    files = L.LiveFiles(tmp_path / "agents" / "live")
    assert files.config()["mode"] == "dry" and files.config()["deadline"] is None
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path, setup=True, equity=900_000))                         # 50 万円を超える金額は断る
    mod.cmd_orders(_ns(tmp_path, import_csv="x.csv"))
    assert "未対応" in capsys.readouterr().out

    days = list(idx[-11:])
    mod.cmd_orders(_ns(tmp_path, now=f"{days[0]:%Y-%m-%d} 13:10"))                       # 判断がまだ → 書かない
    assert not files.plan_path.exists()
    _ledger_extra(tmp_path, {d: cols[:7] if d == days[-1] else cols[10:12] for d in days})
    mod.cmd_orders(_ns(tmp_path, setup=True, deadline="14:00"))                          # 公式の締め 14:00 は通る（注意も出ない）
    assert "13:35 より前" not in capsys.readouterr().out and files.config()["deadline"] == "14:00"
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path, setup=True, deadline="14:30"))                       # 14:00 より後は翌日の寄りになるので断る
    mod.cmd_orders(_ns(tmp_path, setup=True, deadline="13:50"))                           # 決まりは 13:50（docs/stocks_live.md 4.1）
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path, setup=True, real=True))                              # 空運転が足りない
    for d in days[:-1]:
        mod.cmd_orders(_ns(tmp_path, now=f"{d:%Y-%m-%d} 13:10"))
    n = len(files.plan())
    mod.cmd_orders(_ns(tmp_path, now=f"{days[-2]:%Y-%m-%d} 13:20"))                      # 同じ日は二度書かない
    assert len(files.plan()) == n
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path, fill=["1010", "買い", "5", "2000"]))                 # 空運転の間は約定を書かない
    st = L.dry_run_status(files.plan(), files.config())
    assert st["days"] == 10 and st["e1_rows"] == 20 and st["margin_share"] == 1.0 and st["ok"]
    mod.cmd_orders(_ns(tmp_path, setup=True, real=True, now=f"{days[-1]:%Y-%m-%d} 09:00"))
    assert files.config()["mode"] == "real" and files.config()["started"] == f"{days[-1]:%Y-%m-%d}"
    with pytest.raises(SystemExit):
        mod.cmd_orders(_ns(tmp_path, setup=True, equity=200_000))                         # 始めた後は金額を変えない

    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path))                                                         # 本物の 1 日目: 7 社 → 5 社を買う
    out = capsys.readouterr().out
    plan = files.plan()
    real = plan[(plan["mode"] == "real") & (plan["side"] == "買い")]
    assert len(real) == 5 and "預り区分は「特定」" in out and "株**" in out
    t0, s0 = real["ticker"].iloc[0], int(real["shares"].iloc[0])
    mod.cmd_orders(_ns(tmp_path, fill=[t0, "買い", str(s0), "2000"]))
    assert files.fills()["error"].isna().all()                                           # 計画どおりなら誤りではない
    t1 = real["ticker"].iloc[1]
    mod.cmd_orders(_ns(tmp_path, fill=[t1, "買い", "7", "2000"]))                         # 株数が計画と違う → 誤り
    assert "株数が計画" in str(files.fills()["error"].iloc[-1])
    mod.cmd_orders(_ns(tmp_path, fill=["1029", "買い", "3", "2000"]))                     # 計画に無い買い → 誤り（2 回目）
    assert not files.stop_path.exists()
    mod.cmd_orders(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 15:40"))                         # 次に開いたとき、2 回で STOP を置く
    assert files.stop_path.exists() and "誤りが 2 回" in files.stop_reason()

    files.stop_path.unlink()
    stamp = str(files.fills()["id"].iloc[-1])
    mod.cmd_orders(_ns(tmp_path, void=stamp))                                             # 取り消しは行を足すだけ（元の行は残る）
    assert len(files.fills()) == 2 and len(files.fills(include_voided=True)) == 4
    mod.cmd_orders(_ns(tmp_path, fill=[real["ticker"].iloc[2], "買い", "40", "2000"]))    # 8 万円 > 42,857 円 × 1.5 → すぐ STOP
    assert files.stop_path.exists() and "大きすぎる約定" in files.stop_reason()
    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path, report=True))
    text = next((tmp_path / "out" / "live").glob("*.md")).read_text(encoding="utf-8")
    assert "## 3. 空運転の進み具合" in text and "出した買いの注文 3 回" in text and "まだ決めない" in text


def test_sell_day_and_mistakes_for_late_or_early_sells():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    buy_day = pd.Timestamp("2026-10-09")                                                  # 金曜。10-12 は祝日
    fills = pd.DataFrame([{"id": "1", "recorded_at": "a", "mode": "real", "date": buy_day, "ticker": "A", "side": "買い", "shares": 4, "price": 1000.0,
                           "fee_yen": 0.0, "status": "約定", "at": "引け", "error": np.nan, "voids": np.nan, "memo": np.nan}])
    ev = L.events("real", pd.DataFrame(columns=L.PLAN_COLUMNS), fills, pd.DataFrame())
    lots = L.open_lots(ev, pd.DataFrame(columns=L.PLAN_COLUMNS), fills, "real", cal)
    assert lots["A"].due == pd.Timestamp("2026-10-19")                                    # 祝日を飛ばして 5 営業日
    cfg = {"equity_jpy": 300_000}
    early = L.check_fill(cfg, pd.DataFrame(columns=L.PLAN_COLUMNS), lots, pd.Timestamp("2026-10-16"), "A", "売り", 4, 1000.0, "約定", "引け", None)
    assert "より前の売り" in early[0]
    late = L.check_fill(cfg, pd.DataFrame(columns=L.PLAN_COLUMNS), lots, pd.Timestamp("2026-10-20"), "A", "売り", 4, 1000.0, "約定", "引け", None)
    assert "売りを出さなかった" in late[0]
    ok = L.check_fill(cfg, pd.DataFrame(columns=L.PLAN_COLUMNS), lots, pd.Timestamp("2026-10-19"), "A", "売り", 4, 1000.0, "約定", "寄り", None)
    assert ok == ("", False)                                                              # 予定の日の朝の売りは誤りではない
    assert "株を超える" not in ok[0]
    big = L.check_fill(cfg, pd.DataFrame(columns=L.PLAN_COLUMNS), lots, pd.Timestamp("2026-10-19"), "A", "売り", 120, 1000.0, "約定", "引け", None)
    assert "S 株は 99 株まで" in big[0]
    errs = L.mistakes("real", pd.DataFrame(columns=L.PLAN_COLUMNS), fills, lots, cal, pd.Timestamp("2026-10-21"))
    assert len(errs) == 1 and "売りの出し忘れ" in errs[0][1]                               # 予定の翌々営業日になっても記録が無い


def _rt(n, c=0.0, t=0.0, status="約定", m=np.nan, done=True, excluded=""):
    return pd.DataFrame({"date": pd.bdate_range("2026-11-02", periods=n), "ticker": "A", "status": status, "done": done,
                         "c": c if status == "約定" and not excluded else np.nan, "t": t if status == "約定" and not excluded else np.nan,
                         "m": m, "excluded": excluded})


def test_c_star_fixes_once_at_sixty_orders_with_floor_nonfills_and_give_up():
    assert not L.c_star(_rt(59))["fixed"]
    cs = L.c_star(_rt(70))
    assert cs["fixed"] and cs["k"] == 60 and cs["c_star"] == L.C_FLOOR and cs["ok6"]     # 手数料 0・公式の値段どおり → 下限 0.02%
    rt = pd.concat([_rt(57, c=0.0003), _rt(3, status="不成立", m=0.04)], ignore_index=True)
    cs = L.c_star(rt)
    assert cs["p_nf"] == 0.05 and "不成立の株" in cs["rule"] and cs["c_star"] > 0.001        # 5% 以上 → 不成立の株の紙の上の差を足す
    rt = pd.concat([_rt(58, c=0.0003), _rt(2, status="不成立", m=0.04)], ignore_index=True)
    cs = L.c_star(rt)
    assert "約定した往復" in cs["rule"] and abs(cs["c_star"] - 0.0003) < 1e-9
    cs = L.c_star(_rt(60, c=0.0, t=0.002))
    assert cs["c6"] > L.LIMIT_6 and not cs["ok6"]                                         # 6 章の判定は、コスト＋時刻のずれ
    few = pd.concat([_rt(25), _rt(95, excluded="後場始値")], ignore_index=True)             # 往復が 30 回に届かない
    cs = L.c_star(few)
    assert not cs["fixed"] and cs["gave_up"]
    wait = _rt(60)
    wait.loc[10, "done"] = False
    assert not L.c_star(wait)["fixed"]                                                    # 最初の 60 回が片づくまで決めない


def test_round_trip_cost_and_timing_against_unadjusted_reference_prices(tmp_path):
    idx = _index()
    cal = L.calendar(idx, TODAY)
    d0, d5 = idx[-12], idx[-7]
    base = {"mode": "real", "fee_yen": 0.0, "error": np.nan, "voids": np.nan, "memo": np.nan}
    fills = pd.DataFrame([
        {**base, "recorded_at": "1", "date": d0, "ticker": "A", "side": "買い", "shares": 4, "price": 1000.0, "status": "約定", "at": "引け"},
        {**base, "recorded_at": "2", "date": d5, "ticker": "A", "side": "売り", "shares": 4, "price": 1010.0, "status": "約定", "at": "寄り",
         "fee_yen": 11.0},
        {**base, "recorded_at": "3", "date": d0, "ticker": "B", "side": "買い", "shares": 2, "price": 0.0, "status": "不成立", "at": "引け"},
    ])
    refs = pd.DataFrame([{"date": d0, "ticker": "A", "open": 990.0, "close": 1000.0, "fetched_at": "x", "source": "yahoo"},
                         {"date": d5, "ticker": "A", "open": 1010.0, "close": 1020.0, "fetched_at": "x", "source": "yahoo"}])
    close = pd.DataFrame({"A": 100.0, "B": 100.0, "C": 100.0}, index=idx)
    close.loc[d5:, "B"] = 110.0                                                           # 買えなかった B は、その後 5 日で +10%
    rt = L.round_trips(fills, pd.DataFrame(columns=L.PLAN_COLUMNS), refs, close, cal).set_index("ticker")
    assert np.isclose(rt.loc["A", "c"], 0.0 + 0.0 + 11.0 / (4 * 1000.0))                   # 公式の値段どおり → 手数料の分だけ
    assert np.isclose(rt.loc["A", "t"], (1020.0 - 1010.0) / 1020.0)                       # 朝に売った分の時刻のずれ（c には入れない）
    assert np.isclose(rt.loc["B", "m"], 0.10 - 0.10 / 3) and rt.loc["B", "done"]          # 株 − 全銘柄の平均

    files = L.LiveFiles(tmp_path / "live")
    calls = []

    def fake(tickers, start, end):
        calls.append((tuple(tickers), start, end))
        return pd.DataFrame([{"date": d0, "ticker": "A", "open": 990.0, "close": 1000.0}, {"date": d5, "ticker": "A", "open": 1010.0, "close": 1020.0}])

    msgs = L.update_refs(files, fills, pd.DataFrame(columns=L.PLAN_COLUMNS), TODAY, TODAY + pd.Timedelta(hours=16), cal, fetch=fake)
    got = files.refs()
    assert len(got) == 2 and calls[0][0] == ("A",) and "6 営業日後に取った" in got["source"].iloc[1]
    assert any("3 営業日以内の決まり" in m for m in msgs)
    assert L.update_refs(files, fills, pd.DataFrame(columns=L.PLAN_COLUMNS), TODAY, TODAY, cal, fetch=fake) == []   # 取ってあれば取らない


def test_sells_only_duplicate_buy_early_cost_and_early_deadline(tmp_path, capsys):
    idx, cols, _ = _prices(tmp_path)
    mod = _script()
    mod.cmd_orders(_ns(tmp_path, setup=True, equity=300_000, deadline="13:30"))
    assert "13:35 より前" in capsys.readouterr().out                                     # 13:05 の判断の後に 30 分の余裕が取れない
    files = L.LiveFiles(tmp_path / "agents" / "live")
    mod.cmd_orders(_ns(tmp_path, sells_only=True))                                        # 判断が無い日は、売りだけの一覧を書く
    plan = files.plan()
    assert plan["side"].tolist() == ["なし"] and "判断が無い日" in plan["reason"].iloc[0]
    mod.cmd_orders(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 13:20"))                         # 同じ日は後から買いを足さない
    assert len(files.plan()) == 1

    cfg = {"equity_jpy": 300_000}
    plan = pd.DataFrame([{"mode": "real", "date": TODAY, "ticker": "A", "side": "買い", "shares": 4}])
    before = pd.DataFrame([{"mode": "real", "date": TODAY, "ticker": "A", "side": "買い", "status": "約定"}])
    err, _ = L.check_fill(cfg, plan, {}, TODAY, "A", "買い", 4, 2000.0, "約定", "引け", None, before)
    assert "二度" in err

    rt = pd.DataFrame({"c": [0.002] * 10 + [0.0] * 5, "status": "約定", "done": True})
    assert "最初の 10 往復" in L.early_cost(rt)                                           # 差が大きければ早めに止める
    assert L.early_cost(rt.iloc[:9]) is None and L.early_cost(pd.DataFrame({"c": [0.0005] * 10})) is None
    cal = L.calendar(idx, TODAY)
    hits = L.stop_checks(cfg, (0, 300_000), [], {}, pd.DataFrame(index=idx), cal, TODAY, None, rt)
    assert hits and "4.5 の 3" in hits[0]


def test_price_limits_reserve_buying_power_and_skip_outside_holdings():
    assert L.price_limit(150) == 50 and L.price_limit(2_500) == 500 and L.price_limit(9_999) == 1_500 and L.price_limit(200_000) == 60_000
    assert L.reserve_price(2_500) == 3_000
    idx = _index()
    cal = L.calendar(idx, TODAY)
    now = TODAY + pd.Timedelta(hours=13, minutes=10)
    prev = pd.Series({"A": 2000.0, "B": 2000.0})
    close = pd.DataFrame([prev, prev], index=[idx[-2], TODAY])
    cfg = {"equity_jpy": 300_000, "mode": "real", "deadline": "13:50", "exclude": ["1001"]}
    df = pd.DataFrame(L.make_plan(TODAY, now, cfg, _e1(["A", "B"]), "x", close, cal, {}, 30_000, None)).set_index("ticker")
    assert df.loc["A", "shares"] == 10 and df.loc["A", "side"] == "買い"                    # 10 株 × 2,500 円 = 25,000 円を拘束
    assert df.loc["B", "side"] == "買わない" and "買付余力" in df.loc["B", "note"]          # 残り 5,000 円では足りない
    df2 = pd.DataFrame(L.make_plan(TODAY, now, cfg, _e1(["1001.T", "A"]), "x",
                                   pd.DataFrame([{"1001.T": 2000.0, "A": 2000.0}] * 2, index=[idx[-2], TODAY]), cal, {}, 300_000, None)).set_index("ticker")
    assert df2.loc["1001.T", "side"] == "買わない" and "すでに持っている株" in df2.loc["1001.T", "note"]
    assert 5 * L.daily_budget(300_000) + L.daily_budget(300_000) * 1.5 <= 300_000           # 5 日分を持ったまま、値幅 5 割の拘束でも足りる


def test_order_stop_is_neither_mistake_nor_nonfill():
    idx = _index()
    cal = L.calendar(idx, TODAY)
    day = idx[-12]
    base = {"mode": "real", "fee_yen": 0.0, "error": np.nan, "voids": np.nan, "memo": np.nan, "at": "引け"}
    plan = pd.DataFrame([{"mode": "real", "date": day, "ticker": t, "side": "買い", "shares": 4} for t in ("A", "B")])
    fills = pd.DataFrame([{**base, "id": "1", "recorded_at": "1", "date": day, "ticker": "A", "side": "買い", "shares": 4, "price": 1000.0, "status": "約定"},
                          {**base, "id": "2", "recorded_at": "2", "date": day, "ticker": "B", "side": "買い", "shares": 4, "price": 0.0, "status": "受注停止"}])
    ev = L.events("real", plan, fills, pd.DataFrame())
    lots = L.open_lots(ev, plan, fills, "real", cal)
    due = lots["A"].due
    fills2 = pd.concat([fills, pd.DataFrame([{**base, "id": "3", "recorded_at": "3", "date": due, "ticker": "A", "side": "売り", "shares": 4,
                                              "price": 0.0, "status": "受注停止"}])], ignore_index=True)
    lots2 = L.open_lots(ev, plan, fills2, "real", cal)
    assert L.mistakes("real", plan, fills2, lots2, cal, TODAY) == []                    # 受注停止は、一部だけ出さなかった・出し忘れにならない
    nxt = L.bday_add(cal, due, 1)
    assert L.check_fill({"equity_jpy": 300_000}, plan, lots2, nxt, "A", "売り", 4, 1000.0, "約定", "寄り", None) == ("", False)
    rt = L.round_trips(fills2, plan, pd.DataFrame(columns=L.REF_COLUMNS), pd.DataFrame({"A": 1.0}, index=idx), cal)
    assert rt["status"].tolist() == ["約定"]                                              # 出した買い・不成立に数えない


def test_e1_preview_is_the_same_as_the_ledger_e1_book():
    idx = _index()
    cols = [f"{2000 + i}.T" for i in range(8)]
    rng = np.random.default_rng(4)
    close = pd.DataFrame(1000 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(idx), 8)), axis=0)), index=idx, columns=cols)
    open_ = close.shift(1)
    close.loc[TODAY, cols[1]] = np.nan                                                    # 今日の終値が無い株
    open_.loc[TODAY, cols[2]] = np.nan                                                    # 今日の寄りが無い株
    rev = pd.DataFrame({"date": TODAY, "ticker": cols[:4], "fc_rev": [0.2, 0.3, 0.1, 0.01], "kind": 5})
    day, e1 = D.e1_preview(open_, close, rev, {cols[0]: "会社0"})
    assert day == TODAY and e1["ticker"].tolist() == [cols[0]] and e1["name"].iloc[0] == "会社0"
    from cfdbot import stocks_short as H

    tradable = close.notna() & H.parts(open_, close)["night"].notna()                     # 銘柄選定が点数を付ける所
    sel_row = pd.Series(np.where(tradable.loc[TODAY], 0.0, np.nan), index=cols)
    rows = D.extra_rows(TODAY, sel_row, 2, rev, {})
    assert rows.loc[rows["book"] == "e1", "ticker"].tolist() == e1["ticker"].tolist()


def test_notify_sends_nothing_without_settings_and_retries_once(tmp_path):
    from cfdbot import notify as N

    assert N.notify("t", "x", path=tmp_path / "none.json")[0][1] is False
    bad = tmp_path / "bad.json"
    bad.write_text('{"channels": [{"type": "ntfy", "topic": "x"}]}', encoding="utf-8")
    assert N.load_settings(bad)[0] is None                                                # ntfy の公開サーバーは使わない
    calls, waits = [], []

    class R:
        def __init__(self, code):
            self.returncode, self.stderr, self.stdout = code, "error -1743", ""

    def flaky(args, **kw):
        calls.append(args)
        return R(1 if len(calls) == 1 else 0)

    s = {"channels": [{"type": "imessage", "to": "me@example.com"}, {"type": "mailapp", "to": "me@example.com"}]}
    rec = tmp_path / "notify.log"
    out = N.notify("題", "本文", settings=s, runner=flaky, sleep=waits.append, record=rec)
    assert [o[1] for o in out] == [True, True] and len(calls) == 3 and waits == [N.RETRY_WAIT]   # 1 回目に失敗 → 1 回だけやり直す
    assert calls[0][0] == "osascript" and calls[0][-2:] == ["題\n本文", "me@example.com"] and calls[2][-3:] == ["題", "本文", "me@example.com"]
    assert len(rec.read_text(encoding="utf-8").splitlines()) == 2

    def hang(args, **kw):
        import subprocess

        raise subprocess.TimeoutExpired(args, kw.get("timeout"))

    out = N.notify("題", "本文", settings={"channels": [{"type": "imessage", "to": "x"}]}, runner=hang, sleep=lambda s: None)
    assert out[0][1] is False and "TimeoutExpired" in out[0][2]                         # 止まっても例外を出さない

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = []

    def opener(req, timeout):
        seen.append((req.full_url, req.data))
        return Resp()

    out = N.notify("題", "本文", settings={"channels": [{"type": "pushover", "token": "T", "user": "U"}]}, opener=opener)
    assert out[0][1] and seen[0][0].startswith("https://api.pushover.net/") and b"token=T" in seen[0][1]


def test_notice_text_marks_dry_run_and_lists_orders():
    rows = [{"ticker": "1001.T", "name": "会社A", "side": "買い", "shares": 4, "prev_close": 2000.0, "note": ""},
            {"ticker": "1002.T", "name": "会社B", "side": "売り", "shares": 3, "prev_close": np.nan, "note": ""},
            {"ticker": "1003.T", "name": "会社C", "side": "買わない", "shares": 0, "prev_close": np.nan, "note": "高くて買えない"}]
    title, text, has = L.notice_text(rows, {"mode": "dry", "deadline": "13:50"}, TODAY + pd.Timedelta(hours=13))
    assert "空運転: 出すはずの注文" in title and has and "買い 1001 会社A 4 株（約 8,000 円）" in text and "売り 1002 会社B 3 株" in text
    assert "13:30 までを目安" in text and "「特定」" in text and "買わない 1 社" in text
    title, text, has = L.notice_text([{"ticker": "", "name": "", "side": "なし", "shares": 0, "prev_close": np.nan, "note": ""}],
                                     {"mode": "real"}, TODAY)
    assert title.startswith("株の予行演習（今日の注文）") and not has and "注文なし" in text


def test_run_writes_the_list_before_the_slow_steps_and_ledger_survives_failures(tmp_path, monkeypatch, capsys):
    idx, cols, close = _prices(tmp_path)
    mod = _script()
    order = []
    for name in ("cmd_numbers", "cmd_collect", "cmd_ir", "cmd_select", "cmd_decide", "cmd_evaluate"):
        monkeypatch.setattr(mod, name, lambda a, n=name: order.append(n))

    def boom(a):
        order.append("live_early")
        raise RuntimeError("作り物の失敗")

    monkeypatch.setattr(mod, "live_early", boom)
    monkeypatch.setattr(mod, "live_after_decide", lambda a: order.append("live_after"))
    mod.cmd_run(_ns(tmp_path, prices=False))
    assert order == ["cmd_numbers", "live_early", "cmd_collect", "cmd_ir", "cmd_select", "cmd_decide", "live_after", "cmd_evaluate"]
    out = capsys.readouterr().out
    assert "先に作る一覧は作れなかった（RuntimeError" in out                               # 失敗しても台帳（判断）まで進む
    log = tmp_path / "run.log"
    log.write_text("古い行\n[2026-11-03 13:05:00] 自動実行: 始め\n[2026-11-04 13:05:01] 自動実行: 始め\n"
                   "[2026-11-04 13:07:31] 自動実行: 値段\n[2026-11-04 13:08:01] 自動実行: E1 の一覧と注文の一覧\n"
                   "[2026-11-04 13:20:01] 自動実行: 判断（台帳）\n", encoding="utf-8")
    steps = mod.run_timeline(log)
    assert [s[0] for s in steps] == ["始め", "値段", "E1 の一覧と注文の一覧", "判断（台帳）"]       # 最後の実行だけ
    assert "E1 の一覧と注文の一覧 3.0 分（13:08）" in mod.timeline_text(steps) and "判断（台帳） 15.0 分" in mod.timeline_text(steps)


def test_live_early_writes_the_plan_notifies_and_checks_against_the_ledger(tmp_path, monkeypatch):
    from cfdbot import notify as N

    idx, cols, close = _prices(tmp_path)
    pd.DataFrame({"ticker": cols, "name": [f"会社{c[:4]}" for c in cols], "sector": "x"}).to_csv(tmp_path / "stocks" / "universe_jp.csv", index=False)
    root = tmp_path / "agents"
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"date": [TODAY] * 3, "ticker": cols[:3], "fc_rev": [0.2, 0.06, 0.01], "kind": 5}).to_csv(root / "revisions_recent.csv", index=False)
    mod = _script()
    assert mod.live_early(_ns(tmp_path)) is False                                         # 設定が無ければ何もしない
    mod.cmd_orders(_ns(tmp_path, setup=True, equity=300_000, deadline="13:50"))
    conf = tmp_path / "notify.json"
    conf.write_text('{"channels": [{"type": "imessage", "to": "me@example.com"}]}', encoding="utf-8")
    monkeypatch.setattr(N, "NOTIFY_FILE", conf)
    sent = []
    monkeypatch.setattr(N, "notify", lambda title, text, **kw: sent.append((title, text)) or [("imessage", True, "送った")])
    assert mod.live_early(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 13:08"))
    files = L.LiveFiles(root / "live")
    plan = files.plan()
    assert set(plan.loc[plan["side"].isin(L.E1_SIDES), "ticker"]) == set(cols[:2]) and (plan["source"] == "先に作った E1 の一覧").all()
    assert len(sent) == 1 and "空運転: 出すはずの注文" in sent[0][0]
    _ledger_extra(tmp_path, {TODAY: cols[:2]})
    mod.live_after_decide(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 13:20"))                  # 台帳の E1 と同じ → 知らせない
    assert len(sent) == 1 and len(files.plan()) == len(plan)
    _ledger_extra(tmp_path, {TODAY: cols[:3]})
    mod.live_after_decide(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 13:20"))                  # 違えば、知らせて記録に残す
    assert len(sent) == 2 and "違いました" in sent[1][1] and cols[2] in sent[1][1]


def _drop_column(tmp_path, ticker):
    """値段の取り直しで、この株の列だけが表から落ちた（Yahoo の 1 銘柄だけの不調・上場廃止・一覧から外れた）。"""
    for name in ("jp_close.csv", "jp_open.csv"):
        path = tmp_path / "stocks" / name
        pd.read_csv(path, index_col=0, parse_dates=True).drop(columns=ticker).to_csv(path)


def test_orders_command_keeps_working_when_a_held_stock_vanishes_from_the_price_table(tmp_path, capsys):
    """2026-11-10（総点検 A7）: 空運転で持っている株の列が消えても、コマンドは落ちず、売りの予定が一覧に出て、資産の数字も狂わない。"""
    idx, cols, close = _prices(tmp_path)
    mod = _script()
    mod.cmd_orders(_ns(tmp_path, setup=True, equity=300_000, deadline="13:50"))
    files = L.LiveFiles(tmp_path / "agents" / "live")
    d0, mid, gone, other = idx[-6], idx[-3], cols[3], cols[5]
    _ledger_extra(tmp_path, {d0: [gone], mid: [other], TODAY: []})
    mod.cmd_orders(_ns(tmp_path, now=f"{d0:%Y-%m-%d} 13:10"))                            # 空運転で買う（売る日は 5 営業日後の今日）
    plan = files.plan()
    b0 = plan[plan["side"] == "買い"].iloc[0]
    assert b0["ticker"] == gone and b0["due"] == TODAY and b0["shares"] > 0
    cost0 = int(b0["shares"]) * float(b0["prev_close"])

    _drop_column(tmp_path, gone)
    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path, now=f"{mid:%Y-%m-%d} 13:10"))                           # 売る日の前（前は TypeError で止まった）
    out = capsys.readouterr().out
    assert "本物なら止める" not in out and not files.stop_path.exists()                       # 1 日目は止めない（3.3 は「2 営業日続けて無い」）
    assert f"（まだ止めない。見ておくこと）: {gone} の値段が今日は表に無い（確かめられた範囲で 1 営業日目。2 営業日続けて無ければ止める" in out
    gaps = files.gaps()
    assert gaps["ticker"].tolist() == [gone] and gaps["date"].tolist() == [mid]             # 無かった日を書き留める（同じ日は 1 行だけ）
    assert "記録上の資産 300,000 円" in out and f"現金 {300_000 - cost0:,.0f} 円、持っている株 1 銘柄（うち {gone} は値段が表に無いので、買った値段で数えた）" in out
    plan = files.plan()
    b1 = plan[(plan["side"] == "買い") & (plan["date"] == mid)].iloc[0]                    # その日の買いの一覧も作れている
    assert b1["ticker"] == other
    cost1 = int(b1["shares"]) * float(b1["prev_close"])
    worth = 300_000 - cost1 + int(b1["shares"]) * float(close[other].iloc[-1])            # 消えた株は買った値段で（差し引き 0）、残りは最新の終値で

    mod.cmd_orders(_ns(tmp_path, report=True, now=f"{mid:%Y-%m-%d} 16:00"))              # 様子（--report）も落ちない
    text = next((tmp_path / "out" / "live").glob("*.md")).read_text(encoding="utf-8")
    assert "止める決まりに当たっているもの: 無し" in text and "。**値段が表に無い**）" in text
    assert f"まだ止めないが、見ておくこと: {gone} の値段が今日は表に無い（確かめられた範囲で 1 営業日目" in text
    assert f"（{gone} は値段が表に無いので、買った値段で数えた）" in text
    assert len(files.gaps()) == 1                                                           # --report は書き留めない

    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path, now=f"{idx[-2]:%Y-%m-%d} 13:10"))                       # 次の営業日も無い → 2 営業日続けて無い（空運転なので置かない）
    out = capsys.readouterr().out
    assert f"（空運転なので STOP は置かない。本物なら止める）: {gone} の値段が表に無い（2 営業日続けて無い。" in out
    assert not files.stop_path.exists() and files.gaps()["date"].tolist() == [mid, idx[-2]]
    mod.cmd_orders(_ns(tmp_path, now=f"{idx[-2]:%Y-%m-%d} 14:00"))
    assert len(files.gaps()) == 2                                                           # 同じ日にもう一度開いても増えない

    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path))                                                         # 売る日: 売りの行が一覧に出る
    out = capsys.readouterr().out
    today_rows = files.plan()
    today_rows = today_rows[today_rows["date"] == TODAY]
    assert today_rows["side"].tolist() == ["売り"] and today_rows["ticker"].iloc[0] == gone
    assert int(today_rows["shares"].iloc[0]) == int(b0["shares"]) and today_rows["note"].iloc[0].startswith("値段が表に無い（Claude の値段の記録に")
    assert f"本物なら止める）: {gone} の値段が表に無い（3 営業日続けて無い。" in out
    assert "## 売る（5 営業日たった株）" in out and f"- {gone} 会社{gone[:4]} **{int(b0['shares'])} 株**（値段が表に無い" in out
    assert f"記録上の資産 {worth:,.0f} 円" in out and f"現金 {300_000 - cost0 - cost1:,.0f} 円、持っている株 2 銘柄（うち {gone} は" in out

    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path, now=f"{TODAY:%Y-%m-%d} 15:40"))                         # 売った後: 売りの代金は買った値段で数える（前は 0 円）
    out = capsys.readouterr().out
    assert "今日の一覧は" in out and "値段が表に無いので" not in out and "本物なら止める" not in out
    assert f"現金 {300_000 - cost1:,.0f} 円、持っている株 1 銘柄" in out and f"記録上の資産 {worth:,.0f} 円" in out


def test_auto_run_lists_the_sell_notifies_and_places_stop_when_a_held_stock_has_no_prices(tmp_path, monkeypatch, capsys):
    """2026-11-10（総点検 A7）: 本物で持っている株の列が 2 営業日続けて無い日の 13:05 の自動実行。先に作る一覧が作れて、知らせが出て、決まり 3.3 のとおり STOP が置かれる。"""
    from cfdbot import notify as N

    idx, cols, _ = _prices(tmp_path)
    gone = cols[7]
    pd.DataFrame({"ticker": cols, "name": [f"会社{c[:4]}" for c in cols], "sector": "x"}).to_csv(tmp_path / "stocks" / "universe_jp.csv", index=False)
    root = tmp_path / "agents"
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"date": [TODAY] * 2, "ticker": cols[:2], "fc_rev": [0.2, 0.06], "kind": 5}).to_csv(root / "revisions_recent.csv", index=False)
    files = L.LiveFiles(root / "live")
    files.save_config({"equity_jpy": 300_000, "mode": "real", "started": f"{idx[-8]:%Y-%m-%d}", "deadline": "13:50", "exclude": []})
    files.append(files.fills_path, [{"id": "1", "recorded_at": "x", "mode": "real", "date": idx[-6], "ticker": gone, "side": "買い", "shares": 4,
                                     "price": 2000.0, "fee_yen": 0.0, "status": "約定", "at": "引け"}], L.FILL_COLUMNS)   # 売る日は今日
    _drop_column(tmp_path, gone)
    files.append(files.gaps_path, [{"date": idx[-2], "ticker": gone}], L.GAP_COLUMNS)     # 前の営業日も、この株の列は表に無かった
    conf = tmp_path / "notify.json"
    conf.write_text('{"channels": [{"type": "imessage", "to": "me@example.com"}]}', encoding="utf-8")
    monkeypatch.setattr(N, "NOTIFY_FILE", conf)
    sent = []
    monkeypatch.setattr(N, "notify", lambda title, text, **kw: sent.append((title, text)) or [("imessage", True, "送った")])
    mod = _script()
    for name in ("cmd_numbers", "cmd_collect", "cmd_ir", "cmd_select", "cmd_decide", "cmd_evaluate"):
        monkeypatch.setattr(mod, name, lambda a: None)
    mod.cmd_run(_ns(tmp_path, prices=False, now=f"{TODAY:%Y-%m-%d} 13:08"))
    out = capsys.readouterr().out
    assert "作れなかった" not in out and "確かめができなかった" not in out and "自動実行: E1 の一覧と注文の一覧" in out
    assert files.stop_path.exists() and f"{gone} の値段が表に無い（2 営業日続けて無い。" in files.stop_reason() and "利用者に相談する" in files.stop_reason()
    plan = files.plan()
    sell = plan[plan["side"] == "売り"]
    assert sell["ticker"].tolist() == [gone] and int(sell["shares"].iloc[0]) == 4 and sell["note"].iloc[0].startswith("値段が表に無い")
    skip = plan[plan["side"] == "買わない"]
    assert set(skip["ticker"]) == set(cols[:2]) and skip["note"].str.startswith("STOP").all()   # STOP: 新しく買わない。持っている株は予定の日に売る
    assert len(sent) == 1 and sent[0][0].startswith("株の予行演習（止まりました）") and f"売り {gone[:4]} 4 株（値段が表に無い" in sent[0][1]
    assert sent[0][1].startswith(f"止める決まりに当たったので、新しく買うのを止めました（STOP）: {gone[:4]} の値段が表に無い")   # 止まった理由が知らせの頭に出る
    assert "利用者に相談する" not in sent[0][1].split("\n")[0] and "値段を取る銘柄の一覧から外れた" in sent[0][1]            # 読む本人あての言い方にする
    assert "記録上の資産 300,000 円" in out and f"（うち {gone} は値段が表に無いので、買った値段で数えた）" in out

    mod.cmd_orders(_ns(tmp_path, report=True, now=f"{TODAY:%Y-%m-%d} 16:00"))            # 本物の様子（c* の章も通る）
    text = next((tmp_path / "out" / "live").glob("*.md")).read_text(encoding="utf-8")
    assert f"止める決まりに当たっているもの: {gone} の値段が表に無い" in text and "出した買いの注文 1 回" in text


def test_notify_test_works_before_setup_and_sends_nothing_without_settings(tmp_path, monkeypatch, capsys):
    from cfdbot import notify as N

    _prices(tmp_path)
    monkeypatch.setattr(N, "NOTIFY_FILE", tmp_path / "no_such.json")
    _script().cmd_orders(_ns(tmp_path, notify_test=True))
    out = capsys.readouterr().out
    assert "設定が無いので送らない" in out and not (tmp_path / "agents" / "live" / "notify.log").exists()   # 何も送らず、何も書かない


def test_core_mark_from_the_e1_reason():
    assert D.e1_reason(0.12, 0.08).endswith("【本業: 営業利益の予想も +8%】") and L.core_mark(D.e1_reason(0.12, 0.08)) == "本業"
    assert L.core_mark(D.e1_reason(0.12, 0.01)) == "本業以外" and L.core_mark(D.e1_reason(0.12, float("nan"))) == ""
    rows = [{"ticker": "1001.T", "name": "会社A", "side": "買い", "shares": 4, "prev_close": 2000.0, "note": "", "reason": D.e1_reason(0.2, 0.3)}]
    assert "約 8,000 円・本業）" in L.notice_text(rows, {"mode": "real"}, TODAY)[1]


def test_price_fetch_waits_for_the_line_until_15_05(monkeypatch):
    """2026-11-19・11-26・12-17・12-28 は、13:05 に動いたが回線が無く（名前が引けない）、台帳が抜けた。つながったら、すぐ取る。"""
    from cfdbot import netwait as W

    mod, calls, t, up_at, awake = _script(), [], [pd.Timestamp("2026-12-28 14:01")], [pd.Timestamp("2026-12-28 14:03")], []

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(t[0])
            return "値段"

    def sleep(s):
        t[0] += pd.Timedelta(seconds=s)

    monkeypatch.setattr(W, "reachable", lambda host: t[0] >= up_at[0])
    monkeypatch.setattr(W, "stay_awake", awake.append)
    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep) == "値段"
    assert calls == [pd.Timestamp("2026-12-28 14:03")] and awake == [900, 900]          # 10 分待たない。台帳を書き終わるまで眠らせない
    calls.clear()
    t[0], up_at[0] = pd.Timestamp("2026-11-19 13:05"), pd.Timestamp("2026-11-19 23:00")
    with pytest.raises(RuntimeError, match="15:05 まで待ったが、回線がつながらなかった"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert calls == [] and t[0] == pd.Timestamp("2026-11-19 15:05")                      # 15:25 までに書けないので、ここでやめる
    t[0] = pd.Timestamp("2026-12-29 22:22")                                              # 夜に手で動かしたとき（15:05 より後）も、つながっていれば取る
    up_at[0] = t[0]
    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep) == "値段"
    up_at[0] = t[0] + pd.Timedelta(hours=1)
    with pytest.raises(RuntimeError, match="回線がつながっていない（名前が引けない）。もう 15:05 を過ぎているので、待たない"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)


def test_a_run_that_slept_into_the_next_day_does_not_decide_too_early(monkeypatch):
    """13:05 の回が、回線を待つ間（か、値段を取る途中）に眠って、次の日の朝に起きたとき: 取った値段は次の日の分になり、13:00 の締めより前に、
    その日の正式な判断が台帳に入ってしまう。書かずに止まり、その日の 13:05 の回に任せる。"""
    from cfdbot import netwait as W

    mod, calls, t, up = _script(), [], [pd.Timestamp("2026-12-28 13:05")], [False]

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(t[0])
            if len(calls) == 1:
                t[0] = pd.Timestamp("2026-12-29 09:40")                                 # 取っている途中で眠った
            return "値段"

    def sleep(s):
        t[0], up[0] = pd.Timestamp("2026-12-29 09:40"), True

    monkeypatch.setattr(W, "reachable", lambda host: up[0])
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    with pytest.raises(RuntimeError, match="日が変わった"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert calls == []
    t[0], up[0] = pd.Timestamp("2026-12-28 13:05"), True
    with pytest.raises(RuntimeError, match="日が変わった"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert len(calls) == 1


def test_a_run_that_slept_until_the_next_afternoon_takes_over_that_day(monkeypatch):
    """前の日の回がまだ動いている間に来た 13:05 の合図は、捨てられることがある。平日の 13:00〜15:05 に起きたら、今日の回として続ける。"""
    from cfdbot import netwait as W

    mod, calls, t, up_at = _script(), [], [pd.Timestamp("2026-12-28 13:06")], [pd.Timestamp("2026-12-29 13:40")]

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(t[0])
            if len(calls) == 1 and t[0].day == 28:
                t[0] = pd.Timestamp("2026-12-29 13:30")                                 # 取っている途中で眠った: 前の日の値段は使わずに、取り直す
                return "きのうの値段"
            return "値段"

    def sleep(s):
        t[0] = pd.Timestamp("2026-12-29 13:30") if t[0].day == 28 else t[0] + pd.Timedelta(seconds=s)

    monkeypatch.setattr(W, "reachable", lambda host: t[0] >= up_at[0])
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep) == "値段"
    assert calls == [pd.Timestamp("2026-12-29 13:40")]
    calls.clear()
    t[0], up_at[0] = pd.Timestamp("2026-12-28 13:06"), pd.Timestamp("2026-12-28 13:00")
    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep) == "値段"
    assert calls == [pd.Timestamp("2026-12-28 13:06"), pd.Timestamp("2026-12-29 13:30")]
    t[0], up_at[0] = pd.Timestamp("2026-12-28 13:06"), pd.Timestamp("2027-01-01")        # 起きた後も、ずっと回線が無い: 今日の 15:05 まで待って、あきらめる
    with pytest.raises(RuntimeError, match="15:05 まで待ったが"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert t[0] == pd.Timestamp("2026-12-29 15:05")
    naps = [pd.Timestamp("2026-12-29 13:30"), pd.Timestamp("2026-12-30 14:00")]          # 2 日続けて眠っても、起きた日の 15:05 まで待つ
    calls.clear()
    t[0], up_at[0] = pd.Timestamp("2026-12-28 13:06"), pd.Timestamp("2026-12-30 14:10")

    def nap(s):
        t[0] = naps.pop(0) if naps else t[0] + pd.Timedelta(seconds=s)

    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=nap) == "値段"
    assert calls == [pd.Timestamp("2026-12-30 14:10")]


def test_a_missed_run_that_starts_early_next_morning_does_not_touch_the_day(monkeypatch):
    """8:10 に Mac を開けると、逃した前の日の回が始まる。回線が 9:40 につながっても、今日の値段で一覧や注文を作らない（今日の 13:05 の回が作る）。"""
    from cfdbot import netwait as W

    mod, t = _script(), [pd.Timestamp("2026-12-29 08:10")]

    class FakeM:
        fetch_daily = staticmethod(lambda tickers, start: pytest.fail("取らない"))

    def sleep(s):
        t[0] += pd.Timedelta(seconds=s)

    monkeypatch.setattr(W, "reachable", lambda host: t[0] >= pd.Timestamp("2026-12-29 09:40"))
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    with pytest.raises(mod.LeaveToAutoRun, match="次の自動実行（平日の 13:05）に任せる"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)


def test_a_fetch_that_slept_across_13_00_is_thrown_away_and_done_again(monkeypatch):
    """朝早くに始まった回が、値段を取っている途中で眠り、同じ日の 13:00 を過ぎて起きると、古い分と新しい分が混ざった値段になる。使わずに取り直す。"""
    from cfdbot import netwait as W

    mod, calls, t, wake = _script(), [], [None], [None]

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(t[0])
            t[0] = wake.pop(0) if wake else t[0] + pd.Timedelta(minutes=4)
            return f"{calls[-1]:%H:%M} に取った値段"

    monkeypatch.setattr(W, "reachable", lambda host: True)
    monkeypatch.setattr(W, "stay_awake", lambda s: None)

    def run(began, *woke):
        calls.clear()
        t[0], wake[:] = pd.Timestamp(began), [pd.Timestamp(w) for w in woke]
        return mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=lambda s: None)

    assert run("2026-12-29 02:00", "2026-12-29 13:01") == "13:01 に取った値段" and len(calls) == 2
    assert run("2026-12-29 08:10", "2026-12-29 13:10") == "13:10 に取った値段" and len(calls) == 2
    with pytest.raises(mod.LeaveToAutoRun, match="13:00 を過ぎた"):                       # 起きたのが 15:05 より後なら、間に合わないので作らない
        run("2026-12-29 08:10", "2026-12-29 15:30")
    assert run("2026-12-29 08:10") == "08:10 に取った値段" and len(calls) == 1             # 眠らなければ、今までどおり（前の日の分）
    assert run("2026-12-29 13:06") == "13:06 に取った値段" and len(calls) == 1
    assert run("2026-12-26 12:58") == "12:58 に取った値段" and len(calls) == 1             # 土曜に手で動かした回は、13:00 をまたいでもよい


def test_the_official_run_cannot_be_given_a_made_up_time(monkeypatch, capsys):
    """--now は、点検と注文の一覧を試すためのもの。判断を書く道で使うと、台帳の「書いた時刻」がうそになる。"""
    mod = _script()
    for name in ("run", "decide"):
        monkeypatch.setattr(mod, f"cmd_{name}", lambda args: pytest.fail("動かさない"))
        monkeypatch.setattr(sys, "argv", ["agents.py", name, "--now", "2026-12-29 14:00"])
        with pytest.raises(SystemExit) as e:
            mod.main()
        assert e.value.code == 2 and "--now" in capsys.readouterr().err


def test_the_stop_notice_does_not_ask_for_a_hand_run_that_would_be_refused(tmp_path, monkeypatch):
    mod, sent = _script(), []
    monkeypatch.setattr(mod, "notify_send", lambda files, title, text: sent.append(text) or [])
    mod.notify_stopped(_ns(tmp_path), "値段", mod.LeaveToAutoRun("動いている間に日が変わった。判断は、次の自動実行（平日の 13:05）に任せる"))
    mod.notify_stopped(_ns(tmp_path), "値段", RuntimeError("回線がつながらなかった"))
    assert "次の自動実行（平日の 13:05）に任せる" in sent[0] and "動かせば" not in sent[0] and "始めれば" not in sent[0]
    assert "15:10 までに ./cfd agents run --prices を始めれば、今日の分になる" in sent[1]    # 書き終わるまで 4〜9 分。15:25 より後に書いた日は数えない


def test_the_day_is_not_decided_before_the_13_00_cutoff(tmp_path, capsys):
    """平日の朝に手で `run --prices` を動かすと、今日の寄りの後の値段で、13:00 の開示の締めより前に、今日の正式な判断が台帳に入ってしまう。"""
    mod = _script()
    with pytest.raises(SystemExit, match="13:00 より前"):
        mod.cmd_run(_ns(tmp_path, prices=True, now="2026-12-29 09:45"))
    assert "自動実行: 始め" not in capsys.readouterr().out                                # 止まった印（点検の 1 章）も、知らせも残さない
    early = lambda t: mod.before_cutoff(pd.Timestamp(t))                                 # noqa: E731
    assert early("2026-12-29 08:30") and early("2026-12-29 12:59") and not early("2026-12-29 13:00") and not early("2026-12-29 22:00")
    assert not early("2026-12-29 07:00") and not early("2027-01-09 10:00")               # 寄りより前・土日は、今日の値段がまだ無い


def test_the_last_retry_is_the_one_at_15_05(monkeypatch):
    from cfdbot import netwait as W

    mod, calls, t = _script(), [], [pd.Timestamp("2026-10-20 13:05")]

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(t[0])
            raise RuntimeError("Yahoo の不調")

    def sleep(s):
        t[0] += pd.Timedelta(seconds=s)

    monkeypatch.setattr(W, "reachable", lambda host: True)
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    with pytest.raises(RuntimeError, match="13 回目"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert calls[-1] == pd.Timestamp("2026-10-20 15:05")


def test_price_fetch_is_retried_until_15_05_and_a_stop_before_the_ledger_is_notified(tmp_path, monkeypatch):
    """2026-10-19・10-20 は値段の取得が止まって台帳が抜けた。15:05 までは 10 分おきに取り直し、それでも止まれば知らせる。"""
    from cfdbot import netwait as W

    monkeypatch.setattr(W, "reachable", lambda host: True)
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    mod = _script()
    calls, waits, t = [], [], [pd.Timestamp("2026-10-19 13:25")]

    class FakeM:
        @staticmethod
        def fetch_daily(tickers, start):
            calls.append(start)
            if len(calls) < 3:
                raise RuntimeError("名前が引けない")
            return "値段"

    def sleep(s):
        waits.append(s)
        t[0] += pd.Timedelta(seconds=s)

    assert mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep) == "値段"
    assert waits == [600, 600] and calls == ["2000-01-01"] * 3                         # Mac が起きた直後の不調は、待てば取れる
    calls.clear(), waits.clear()
    t[0] = pd.Timestamp("2026-10-19 15:00")
    with pytest.raises(RuntimeError, match="1 回目。RuntimeError: 名前が引けない。空き容量"):
        mod.fetch_prices_patiently(FakeM, ["7203.T"], clock=lambda: t[0], sleep=sleep)
    assert waits == []                                                                  # 15:05 を過ぎるなら待たない

    sent = []
    monkeypatch.setattr(mod, "notify_send", lambda files, title, text: sent.append((title, text)) or [("メッセージ", True, "送った")])

    def full(a):
        raise OSError("No space left on device")

    monkeypatch.setattr(mod, "cmd_numbers", full)
    with pytest.raises(OSError):
        mod.cmd_run(_ns(tmp_path, prices=False))
    assert sent[0][0] == "株の自動実行が止まった" and "「決算の数字の表」で止まった（OSError: No space left on device）" in sent[0][1]
    assert "15:10 までに ./cfd agents run --prices" in sent[0][1]

    def no_parts(a):                                                                       # 2026-10-22〜28 はこの形で止まり、知らせも出なかった
        raise SystemExit("埋め込みの部品が無い。先に ./cfd news setup を実行する")

    sent.clear()
    monkeypatch.setattr(mod, "cmd_numbers", lambda a: None)
    monkeypatch.setattr(mod, "live_early", lambda a: False)
    monkeypatch.setattr(mod, "cmd_collect", no_parts)
    with pytest.raises(SystemExit):
        mod.cmd_run(_ns(tmp_path, prices=False))
    assert "「情報収集」で止まった（埋め込みの部品が無い。先に ./cfd news setup を実行する）" in sent[0][1] and "./cfd update" in sent[0][1]
    sent.clear()
    monkeypatch.setattr(mod, "cmd_collect", lambda a: (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        mod.cmd_run(_ns(tmp_path, prices=False))
    assert sent == []                                                                     # ふつうの終わり方（0）では知らせない


def test_fetch_daily_says_why_when_yahoo_returns_nothing(monkeypatch):
    import sys
    import types

    spec = importlib.util.spec_from_file_location("stocks_study_t", ROOT / "scripts" / "stocks_study.py")
    M = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(M)
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(download=lambda *a, **k: pd.DataFrame()))
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="Yahoo から値段が取れない（7203.T からの 2 銘柄。3 回試した）"):
        M.fetch_daily(["7203.T", "6758.T"], "2000-01-01")                             # 前は KeyError: 'Dividends' で落ちた


def test_one_day_without_prices_does_not_stop_but_two_business_days_do_and_the_stop_is_notified(tmp_path, monkeypatch, capsys):
    """2026-11-10（総点検 A7 の点検で）: 決まり 3.3 は「2 営業日続けて無い」。本物で、1 日だけ値段を取れなかった日は止めずに知らせ、
    次の営業日も無ければ STOP を置く。STOP を置いた日は、出す注文が無くても iPhone に理由を知らせる。値段が戻れば数え直す。"""
    from cfdbot import notify as N

    conf = tmp_path / "notify.json"
    conf.write_text('{"channels": [{"type": "imessage", "to": "me@example.com"}]}', encoding="utf-8")
    monkeypatch.setattr(N, "NOTIFY_FILE", conf)
    sent = []
    monkeypatch.setattr(N, "notify", lambda title, text, **kw: sent.append((title, text)) or [("imessage", True, "送った")])
    mod = _script()

    def start(base):
        idx, cols, _ = _prices(base)
        files = L.LiveFiles(base / "agents" / "live")
        files.save_config({"equity_jpy": 300_000, "mode": "real", "started": f"{idx[-8]:%Y-%m-%d}", "deadline": "13:50", "exclude": []})
        files.append(files.fills_path, [{"id": "1", "recorded_at": "x", "mode": "real", "date": idx[-3], "ticker": cols[7], "side": "買い", "shares": 4,
                                         "price": 2000.0, "fee_yen": 0.0, "status": "約定", "at": "引け"}], L.FILL_COLUMNS)   # 売る日はまだ先
        return idx, cols[7], files

    def table(base, upto=None, drop=None, blank=None):
        """値段の表を書き直す: upto の日まで／drop の列を落とす／blank の日のその列を空にする。"""
        for name in ("jp_close.csv", "jp_open.csv"):
            d = pd.read_csv(pd.io.common.StringIO(full[name]), index_col=0, parse_dates=True)
            d = d.loc[:upto] if upto is not None else d
            if blank is not None:
                d.loc[blank[0], blank[1]] = np.nan
            (d.drop(columns=drop) if drop else d).to_csv(base / "stocks" / name)

    idx, gone, files = start(tmp_path / "a")
    full = {name: (tmp_path / "a" / "stocks" / name).read_text(encoding="utf-8") for name in ("jp_close.csv", "jp_open.csv")}
    table(tmp_path / "a", upto=idx[-2], drop=gone)
    mod.cmd_orders(_ns(tmp_path / "a", now=f"{idx[-2]:%Y-%m-%d} 13:10"))                 # 1 日目: 止めない・知らせも送らない（注文が無い）
    out = capsys.readouterr().out
    assert not files.stop_path.exists() and sent == [] and "STOP を置いた" not in out
    assert f"（まだ止めない。見ておくこと）: {gone} の値段が今日は表に無い（確かめられた範囲で 1 営業日目" in out
    mod.cmd_orders(_ns(tmp_path / "a", now=f"{TODAY:%Y-%m-%d} 09:00"))                   # 値段を取り直さないまま次の日に開いても、数は増えない
    out = capsys.readouterr().out
    assert not files.stop_path.exists() and sent == [] and "確かめられた範囲で 1 営業日目" in out
    assert files.gaps()["date"].tolist() == [idx[-2]]                                    # 書き留める日は、値段の表の最後の行の日
    table(tmp_path / "a", drop=gone)
    mod.cmd_orders(_ns(tmp_path / "a"))                                                  # 取り直しても無い（次の営業日）: STOP を置き、注文が無くても知らせる
    out = capsys.readouterr().out
    assert f"**止める決まりに当たったので STOP を置いた**: {gone} の値段が表に無い（2 営業日続けて無い。" in out
    assert files.stop_path.exists() and len(sent) == 1 and sent[0][0] == f"株の予行演習（止まりました）{TODAY:%m/%d}"
    assert "新しく買うのを止めました（STOP）" in sent[0][1] and "Claude に「予行演習の様子は？」と聞いてください" in sent[0][1]
    mod.cmd_orders(_ns(tmp_path / "a", now=f"{TODAY:%Y-%m-%d} 14:00"))                   # もう一度開いても、知らせは 1 回だけ
    out = capsys.readouterr().out
    assert len(sent) == 1 and f"止める決まりに当たっているもの（STOP はもうある）: {gone} の値段が表に無い" in out

    sent.clear()
    idx, gone, files = start(tmp_path / "d")                                             # 値が空の日の次の営業日に、列ごと消えた: 続けて 2 営業日と数える
    table(tmp_path / "d", upto=idx[-2], blank=(idx[-2], gone))
    mod.cmd_orders(_ns(tmp_path / "d", now=f"{idx[-2]:%Y-%m-%d} 13:10"))
    out = capsys.readouterr().out
    assert "表に無い" not in out and not files.stop_path.exists() and files.gaps()["date"].tolist() == [idx[-2]]
    table(tmp_path / "d", drop=gone)
    mod.cmd_orders(_ns(tmp_path / "d"))
    assert files.stop_path.exists() and "2 営業日続けて無い" in files.stop_reason() and len(sent) == 1

    sent.clear()
    idx, gone, files = start(tmp_path / "b")                                             # 1 日だけ取れなかった（次の営業日に値段が戻る）
    table(tmp_path / "b", upto=idx[-2], drop=gone)
    mod.cmd_orders(_ns(tmp_path / "b", now=f"{idx[-2]:%Y-%m-%d} 13:10"))
    table(tmp_path / "b")
    capsys.readouterr()
    mod.cmd_orders(_ns(tmp_path / "b"))
    out = capsys.readouterr().out
    assert not files.stop_path.exists() and sent == [] and "表に無い" not in out and len(files.gaps()) == 1

    idx, gone, files = start(tmp_path / "c")                                             # 値段の表が見出しだけ（1 行も無い）: 売る日を数えられないので止まる
    for name in ("jp_close.csv", "jp_open.csv"):
        path = tmp_path / "c" / "stocks" / name
        pd.read_csv(path, index_col=0, parse_dates=True).iloc[:0].to_csv(path)
    with pytest.raises(SystemExit, match="1 行も無い"):
        mod.cmd_orders(_ns(tmp_path / "c"))
    for name in ("jp_close.csv", "jp_open.csv"):                                         # 書きかけで 0 バイトになったファイルでも、同じ案内で止まる
        (tmp_path / "c" / "stocks" / name).write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="1 行も無い"):
        mod.cmd_orders(_ns(tmp_path / "c"))
    empty = pd.DataFrame(columns=[gone], index=pd.DatetimeIndex([]))
    r = mod.orders_today(mod.paths(str(tmp_path / "c" / "agents")), files, files.config(), empty, L.calendar(empty.index, TODAY),
                         TODAY + pd.Timedelta(hours=13, minutes=10))
    out = capsys.readouterr().out
    assert r["rows"] == [] and not r["written"] and r["stop_placed"] is None and "**値段の表が空**" in out
    assert not files.stop_path.exists() and not files.plan_path.exists() and sent == []   # 一覧も STOP も書かない（前は売りの行が消え、STOP が置かれた）

