"""取ったファイルから、足す検証の材料を作る所（docs/jquants_added.md 1 章）の試験。作ったファイルだけを使う。"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cfdbot import dividends as V
from cfdbot import jquants as J
from cfdbot.added import extra as E
from cfdbot.added import holdings as H
from cfdbot.added import payouts as D
from cfdbot.added import ready as A
from tests import added_files as F
from tests import added_market as M

INDEX = pd.bdate_range("2012-10-01", "2014-03-31")


JUMP = pd.Timestamp("2013-09-10")                                                     # この日に、1 社が 1.6 倍になる（分割ではない）


@pytest.fixture(scope="module")
def market() -> dict:
    parts = M.lively(INDEX, n=60, seed=11)
    one = parts["raw"].columns[parts["raw"].notna().all()][0]
    for k in ("raw", "raw_open"):
        parts[k].loc[JUMP:, one] *= 1.6
    for k in ("high", "low"):
        parts[k][INDEX.get_loc(JUMP):, parts["raw"].columns.get_loc(one)] *= 1.6
    return parts


@pytest.fixture(scope="module")
def made(market):
    return M.world_of(**market)


@pytest.fixture(scope="module")
def root(market, made, tmp_path_factory):
    own, _ = D.table(made.company)
    late = own[own["ex_date"] >= "2013-06-01"].reset_index(drop=True)
    rows = F.paid_rows(late)
    rows.loc[0, ["CommDivRate", "SpecDivRate"]] = ["1.5", "2"]
    return F.write(tmp_path_factory.mktemp("jq"), market, dividends=rows)


@pytest.fixture(scope="module")
def ready(root):
    return A.prepare(root)


def test_the_same_market_comes_out_of_the_fetched_files(ready, made):
    w = ready.w
    assert ready.plan == "premium" and list(w.codes) == list(made.codes) and not set(F.FUNDS) & set(w.codes)      # 投資信託は、会社に数えない
    assert w.index.equals(made.index)
    for name in ("close", "open", "held", "high", "low", "value", "volume"):
        np.testing.assert_allclose(getattr(w, name), getattr(made, name), rtol=1e-5, err_msg=name)
    assert np.array_equal(w.lists.size, made.lists.size) and np.array_equal(w.lists.sector, made.lists.sector) and np.array_equal(w.lists.market, made.lists.market)
    np.testing.assert_allclose(w.prices.grow, made.prices.grow, rtol=1e-5)
    pd.testing.assert_frame_equal(w.company.events, made.company.events)
    pd.testing.assert_frame_equal(ready.own, D.table(made.company)[0])


def test_the_market_value_and_the_paid_dividends_are_kept_for_the_checks(ready):
    v, s = ready.w.company.as_of(300).v, 300
    both = np.isfinite(v["cap_all"]) & np.isfinite(ready.extra.cap[s])
    assert both.sum() > 20 and np.median(np.abs(v["cap_all"][both] / ready.extra.cap[s][both] - 1)) < 1e-3
    assert list(ready.paid.columns) == ["code", "ex_date", "amount"] and ready.paid["ex_date"].min() >= pd.Timestamp("2013-06-01")
    x = ready.w.special                                                                                          # 記念 1.5 円 ＋ 特別 2 円（その会社の行だけを、知らされた日と一緒に）
    assert list(x.columns) == V.COLUMNS and x["code"].nunique() == 1 and x.loc[x["amount"] > 0, "amount"].tolist() == [3.5] and x["day"].is_monotonic_increasing
    assert any("記念・特別の分が書いてあるもの 1 件" in line for line in ready.lines)


def test_a_special_part_taken_back_later_is_kept_as_it_was_told_at_the_time(tmp_path):
    own = pd.DataFrame({"code": ["11110", "22220", "33330", "44440"], "ex_date": pd.Timestamp("2023-03-30"), "amount": 25.0})
    first = F.paid_rows(own).assign(PubDate="2022-08-05", FRCode="2", SpecDivRate=["5", "5", "5", "0"])
    later = first[:3].assign(PubDate="2022-11-10", RefNo=["C1", "C2", "C3"], CARefNo=[*first["RefNo"][:2], "C3"], SpecDivRate=["0", "5", "-"],
                             StatCode=["2", "3", "1"], FRCode=["2", "2", "1"])            # 0 円に直した・取り消した・決定の通知では、特別の分が無い
    items: dict = {}
    for day, df in pd.concat([first, later]).groupby("PubDate"):
        F.put(tmp_path, "dividend", day, df, items, "premium")
    J.save_state(tmp_path, {"version": 1, "items": items})
    _, special, _ = A.paid(tmp_path, "premium")
    assert special is not None and special.groupby("code")["amount"].agg(list).to_dict() == {"11110": [5.0, 0.0], "22220": [5.0, 5.0], "33330": [5.0, 0.0]}


def test_without_the_paid_dividends_the_rest_still_works(tmp_path, market):
    F.write(tmp_path, F.cut(market, 45))
    got = A.prepare(tmp_path)
    assert got.paid is None and got.w.special is None and any("配当金のデータ" in x for x in got.lines)


def test_the_direction_of_the_split_numbers_is_read_from_the_data(tmp_path, market):
    index = INDEX[:160]
    line = np.where(np.arange(160) < 100, 1500.0, 150.0)
    F.write(tmp_path, F.cut(market, 160), flip=True,                                  # 係数が、逆数で書いてあるデータ
            funds={"13060": pd.DataFrame({"open": line, "close": line, "factor": np.where(np.arange(160) == 100, 0.1, 1.0)}, index=index)})
    got, there = A.prepare(tmp_path), M.world_of(**F.cut(market, 160))
    assert got.info["first"]["way"] == "1/f" and got.info["first"]["splits"] >= 3
    pd.testing.assert_series_equal(pd.Series(got.w.company.counts), pd.Series(there.company.counts))
    np.testing.assert_allclose(got.w.company.as_of(150).v["cap"], there.company.as_of(150).v["cap"], rtol=1e-5)
    np.testing.assert_allclose(got.funds[A.FUND].morning, 1)                           # 投資信託の分割も、会社と同じ向きで直す（2 つだけでは、向きを決められないため）
    assert (got.funds[A.FUND].splits, got.funds[A.FUND].over) == (1, 0)


def test_the_direction_is_read_again_when_the_given_adjusted_prices_are_not_adjusted(tmp_path, market):
    F.write(tmp_path, F.cut(market, 160), flip=True, asis=True)                       # 調整後の値が直っていないので、はじめの点検だけでは、向きが決まらない
    got, there = A.prepare(tmp_path), M.world_of(**F.cut(market, 160))
    assert got.info["rebuilt"] and (got.info["first"]["way"], got.info["again"]["way"]) == ("f", "1/f")
    np.testing.assert_allclose(got.w.close, there.close, rtol=1e-5)
    np.testing.assert_allclose(got.w.company.as_of(150).v["cap"], there.company.as_of(150).v["cap"], rtol=1e-5)


def test_the_extra_data_beside_the_main_data_can_be_read(tmp_path, market, monkeypatch):
    root = F.write(tmp_path / "data" / "jq", F.cut(market, 45))
    got = A.prepare(root)
    assert got.gaps == {} and list(got.w.pieces("margin")) == [] and got.w.whole("margin", "Date", "LongVol").columns.tolist() == ["Date", "LongVol"]
    items: dict = {}
    fridays = [f"{d:%Y-%m-%d}" for d in INDEX[:45] if d.weekday() == 4]
    for day in fridays[:3]:
        F.put(E.beside(root), "margin", day, pd.DataFrame({"Date": day, "Code": ["10000", "10010"], "LongVol": ["5", ""]}), items, "premium")
    J.save_state(E.beside(root), {"version": 1, "items": items})
    monkeypatch.setattr(H, "filings", lambda data: pd.DataFrame({"Where": [str(data)]}))
    monkeypatch.setattr(H, "gap", lambda data, end: f"{end:%Y-%m-%d} まで無い")
    got = A.prepare(root)
    assert [t["Date"].tolist() for t in got.w.pieces("margin")] == [[d] * 2 for d in fridays[:3]] and got.w.whole("margin", "LongVol")["LongVol"].tolist() == ["5", ""] * 3
    assert got.w.whole("filings", "Where")["Where"].tolist() == [str(tmp_path / "data")]                      # 届出の文は、もとのデータの 1 つ上の置き場所から
    assert got.gaps == {"margin": f"信用の残り（番号 26）の、まだ取っていない日が {len(E.asked(E.KINDS['margin'], [str(d.date()) for d in INDEX[:45]])) - 3} ある",
                        "filings": f"{INDEX[44]:%Y-%m-%d} まで無い"}                     # 届出の一覧が、日足の最後の日まであるかを見る


def test_the_funds_come_from_the_same_daily_bars_with_the_published_distributions(ready):
    index = ready.w.index
    assert list(ready.funds) == [A.FUND, A.NIKKEI]
    for ticker, day, step in ((A.FUND, "2013-07-08", 19.4 / 1500), (A.NIKKEI, "2013-07-04", 187 / 30000)):        # 決算の日（7-10・7-08）の、2 営業日前が、権利落ちの日
        x, i = ready.funds[ticker], index.get_loc(pd.Timestamp(day))
        want = np.where(np.arange(len(index) + 1) < i, 1, 1 + step)                    # 値段は動かないので、変わるのは、分配金の分だけ
        assert x.paid.tolist() == [pd.Timestamp(day)] and x.splits == x.over == x.blank == 0
        np.testing.assert_allclose(x.morning, want)
        np.testing.assert_allclose(x.evening, want)


def test_a_fund_does_not_get_the_distribution_that_came_off_on_its_first_day():
    for first, paid in (("2013-07-05", ["2013-07-08"]), ("2013-07-08", [])):          # 1306 の、2013 年の権利落ちの日は、7-08
        line = M.flat(pd.bdate_range("2013-06-03", "2013-07-31"), ["13060"], 1500.0)
        line.loc[:pd.Timestamp(first) - pd.Timedelta(days=1)] = np.nan
        x = A.fund(M.panel_of(line, line), A.FUND, "f")
        assert x.paid.tolist() == [pd.Timestamp(d) for d in paid] and x.morning[-1] == pytest.approx(1 + 19.4 / 1500 * len(paid))


def test_a_fund_that_is_not_in_the_daily_bars_is_left_out(tmp_path, market):
    root = F.write(tmp_path, F.cut(market, 45), funds={"13210": None})
    (root / "added_1321.csv").write_text("date,open,close,paid\n2012-10-01,1,1,0\n", encoding="utf-8")            # 前の道具が置いたファイルは、使わない
    assert list(A.prepare(root).funds) == [A.FUND]


def test_the_dividends_of_yahoo_are_read_when_the_table_is_there(tmp_path):
    root = tmp_path / "jquants"
    assert A.yahoo(root) is None
    (tmp_path / "stocks").mkdir()
    file = tmp_path / "stocks" / "jp_div.csv"
    file.write_text("date,ticker,amount\n2024-03-28,7203.T,45.0\n2024-03-28,130A.T,1.5\n壊れた日,8306.T,3\n2024-03-28,8306.T,\n", encoding="utf-8")
    t = A.yahoo(root)
    assert t["code"].tolist() == ["72030", "130A0"] and t["amount"].tolist() == [45.0, 1.5] and (t["ex_date"] == pd.Timestamp("2024-03-28")).all()
    file.write_text("date,ticker\n2024-03-28,7203.T\n", encoding="utf-8")
    assert A.yahoo(root) is None                                                      # 額の列が無ければ、使わない


def test_the_table_of_yahoo_beside_the_data_comes_with_the_materials(tmp_path, market):
    root = F.write(tmp_path / "jquants", market)
    (tmp_path / "stocks").mkdir()
    (tmp_path / "stocks" / "jp_div.csv").write_text("date,ticker,amount\n2013-03-27,1000.T,5\n", encoding="utf-8")
    assert A.prepare(root).yahoo["code"].tolist() == ["10000"]


def test_a_missing_monthly_list_stops(tmp_path, market):
    F.write(tmp_path, F.cut(market, 5) | {"lists": {}})
    with pytest.raises(J.Stop, match="月末の一覧"):
        A.prepare(tmp_path)


def test_the_reference_prices_differ_only_where_they_should(ready):
    p = ready.w.prices
    plain, wide, close, last, paid = (ready.variant(k) for k in ("plain", "wide", "close", "last", "paid"))
    ex = ready.own[ready.own["ex_date"] < "2013-02-01"].iloc[0]
    i, j = p.index.get_loc(ex["ex_date"]), p.codes.get_loc(ex["code"])
    ratio = lambda x: x.grow[i, j] / x.grow[i - 1, j]
    assert ratio(p) > ratio(plain) and ratio(paid) == ratio(p)                                                   # 2013-01 までは、自分で作った表
    only = ready.own[(ready.own["ex_date"] >= "2013-02-01") & (ready.own["ex_date"] < "2013-06-01")].iloc[0]
    i, j = p.index.get_loc(only["ex_date"]), p.codes.get_loc(only["code"])
    assert ratio(p) > ratio(plain) and ratio(paid) == ratio(plain)                                               # 2013-02 からは、配当金の表（この分は、そこに無い）
    assert not np.array_equal(close.grow, p.grow)
    day = p.index.get_loc(JUMP)
    j = int(np.nanargmax(ready.w.close[day] / ready.w.close[day - 1]))
    step = lambda x: x.grow[day + 1, j] / x.grow[day - 1, j]
    assert 1.2 < step(p) < 1.4 and 1.5 < step(wide) < 1.75                                                        # ±30% にそろえる版と、そろえない版
    gone = np.flatnonzero(~np.isfinite(ready.w.close[-61:]).any(axis=0) & np.isfinite(ready.w.close).any(axis=0))
    assert len(gone) and (last.grow[-1, gone] != p.grow[-1, gone]).any()


# --------------------------------------------------------------------------- 投資信託（1306・1321）
WEEK = pd.bdate_range("2025-07-04", "2025-07-14")                                     # 金・月・火・水・木・金・月。1306 の決算の日（7-10）は木曜で、権利落ちの日は水曜


def bars(open_, close, factor=None, index=WEEK, code="13060") -> SimpleNamespace:
    """投資信託の、実際に付いた値段と、分割の係数。"""
    frame = lambda x: pd.DataFrame({code: np.asarray(x, dtype=float)}, index=index)
    return SimpleNamespace(raw_open=frame(open_), raw=frame(close), factor=frame(np.ones(len(index)) if factor is None else factor))


SPLIT = [1, 1, 1, 1, 1, 0.1, 1]                                                       # 金曜に、1 口が 10 口になる


@pytest.mark.parametrize(("factor", "way"), [(SPLIT, "f"), (1 / np.array(SPLIT), "1/f")])
def test_a_split_and_a_distribution_do_not_move_the_value(factor, way):
    line = [1000, 1000, 1000, 930.5, 930.5, 93.05, 93.05]                             # 権利落ちの日に、分配金（69.5 円）の分だけ下がり、分割の日に、10 分の 1 になる
    got = A.fund(bars([800, *line[1:]], line, factor), A.FUND, way)
    np.testing.assert_allclose(got.evening, 1)
    np.testing.assert_allclose(got.morning, [1, *[1.25] * 7])                          # 始めの日の昼に、800 → 1000
    assert got.paid.tolist() == [pd.Timestamp("2025-07-09")] and (got.splits, got.over, got.blank) == (1, 0, 0)


def test_the_morning_value_runs_from_open_to_open_and_the_evening_value_from_close_to_close():
    got = A.fund(bars([100, 104, 110, 100, 100, np.nan, 99], [102, 108, 100, 100, 104, np.nan, 100]), A.FUND, "f")
    paid = 1 + 69.5 / 100                                                              # 水曜の朝に、分配金を足す（前の日の終値に対する割合）
    np.testing.assert_allclose(got.morning, np.array([100, 104, 110, 100 * paid, 100 * paid, 104 * paid, 99 * paid, 100 * paid]) / 100)      # 朝の値段の無い金曜は、前の引け
    np.testing.assert_allclose(got.evening, np.array([102, 108, 100, 100 * paid, 104 * paid, 104 * paid, 100 * paid, 100 * paid]) / 102)     # 引けの値段の無い日は、前の引けのまま
    assert got.blank == 1 and got.over == 0                                            # 分配金を足した分が大きくても、値段の動きではないので、誤りの印にしない


def test_a_split_that_the_numbers_do_not_tell_is_noticed():
    line = [1000, 1000, 1000, 930.5, 930.5, 93.05, 93.05]
    got = A.fund(bars(line, line), A.FUND, "f")
    assert got.over == 1 and got.splits == 0                                           # 夜のうちに、−90%
    assert A.fund(bars(line, [*line[:5], 930.5, 93.05], [1, 1, 1, 1, 1, 1, 0.1]), A.FUND, "f").over == 2      # 朝だけが 10 分の 1 なら、夜の −90% と、昼の 10 倍


def test_the_value_begins_with_the_first_price():
    line = [np.nan, np.nan, np.nan, np.nan, 100, 100, 101]
    got = A.fund(bars(line, line), A.FUND, "f")
    assert np.isnan(got.morning[:4]).all() and np.isnan(got.evening[:4]).all() and got.morning[4:].tolist() == [1, 1, 1.01, 1.01]
    assert got.paid.empty and got.blank == 0                                           # 始まる前の分配金は、受け取れない
    assert A.fund(bars([np.nan] * 7, [np.nan] * 7), A.FUND, "f") is None and A.fund(bars(line, line, code="13210"), A.FUND, "f") is None


def test_the_days_without_a_price_are_counted_in_a_row_and_at_the_end():
    count = lambda line: (lambda x: (x.blank, x.hole, x.late))(A.fund(bars(line, line), A.FUND, "f"))
    gone = np.nan
    assert count([100, 100, 100, 100, 100, 100, 101]) == (0, 0, 0)
    assert count([gone, 100, gone, gone, 100, gone, 101]) == (3, 2, 0)                 # 始まる前の日は、数えない
    assert count([100, 100, gone, 100, gone, gone, gone]) == (4, 3, 3)                 # 最後の日まで値段が無い


def test_the_day_the_price_falls_by_the_distribution_follows_the_rules_of_each_time():
    index = pd.bdate_range("2008-05-07", "2026-12-30")
    line = np.full(len(index), 1500.0)
    topix, nikkei = (A.fund(bars(line, line, index=index, code=code), ticker, "f") for ticker, code in ((A.FUND, "13060"), (A.NIKKEI, "13210")))
    assert topix.paid.year.tolist() == list(range(2008, 2027)) and nikkei.paid.year.tolist() == list(range(2013, 2027))      # JM-37 が数え始めるのは、2017-08
    known = {2008: "2008-07-07", 2010: "2010-07-07", 2016: "2016-07-06", 2018: "2018-07-06", 2019: "2019-07-08", 2021: "2021-07-08", 2022: "2022-07-07", 2025: "2025-07-09"}
    assert {d.year: f"{d:%Y-%m-%d}" for d in topix.paid if d.year in known} == known    # 決算の日が土日の年（2010・2016・2021・2022）は、その前の営業日から数える
    assert {d.year: f"{d:%m-%d}" for d in nikkei.paid if d.year in (2017, 2023, 2026)} == {2017: "07-05", 2023: "07-06", 2026: "07-07"}
    steps = topix.evening[1:] / topix.evening[:-1] - 1
    assert steps[steps > 1e-9].round(6).tolist()[:2] == [round(19.44 / 1500, 6), round(18.8 / 1500, 6)] and len(steps[steps > 1e-9]) == 19
