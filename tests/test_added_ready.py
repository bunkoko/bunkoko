"""取ったファイルから、足す検証の材料を作る所（docs/jquants_added.md 1 章）の試験。作ったファイルだけを使う。"""

from __future__ import annotations

import sys
import types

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
    assert ready.plan == "premium" and list(w.codes) == list(made.codes) and F.FUND not in w.codes          # 投資信託は、使わない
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
    F.write(tmp_path, F.cut(market, 160), flip=True)                                  # 係数が、逆数で書いてあるデータ
    got, there = A.prepare(tmp_path), M.world_of(**F.cut(market, 160))
    assert got.info["first"]["way"] == "1/f" and got.info["first"]["splits"] >= 3
    pd.testing.assert_series_equal(pd.Series(got.w.company.counts), pd.Series(there.company.counts))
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


def test_the_funds_already_fetched_come_along_without_connecting(tmp_path, market, monkeypatch):
    root = F.write(tmp_path, F.cut(market, 45))
    monkeypatch.setattr(A, "yahoo", lambda *a: (_ for _ in ()).throw(AssertionError("つなごうとした")))
    assert A.prepare(root).funds == {}
    days = [f"{d:%Y-%m-%d}" for d in INDEX[:45]]
    yahoo(days, 100.0, 101.0).to_csv(root / "added_1321.csv", index=False)
    yahoo(days[:-1], 100.0, 101.0).to_csv(root / "added_1306.csv", index=False)       # 終わりの日が足りないものは、入れない
    got = A.prepare(root).funds
    assert list(got) == ["1321.T"] and got["1321.T"].morning.tolist() == [100.0] * 45 + [101.0]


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


# --------------------------------------------------------------------------- 1306
def yahoo(days, opens, closes, paid=0.0):
    return pd.DataFrame({"date": days, "open": opens, "close": closes, "paid": paid})


def test_the_fund_is_read_once_and_lined_up_with_the_market_days(tmp_path):
    index, asked = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-09", "2024-01-10"]), []

    def fetch(ticker, since):
        asked.append((ticker, since))
        return yahoo(["2024-01-04", "2024-01-05", "2024-01-10"], [100.0, np.nan, 110.0], [101.0, 104.0, 111.0], [0, np.nan, 2.5])
    assert A.stored(tmp_path, index) is None                                         # 点検は、つながない
    got = A.fund(tmp_path, index, fetch=fetch)
    assert got.morning.tolist() == [100, 101, 104, 110, 111]                         # 朝の値段の無い日は、前の引け。最後は、データの最後の日の引け
    assert got.evening.tolist() == [101, 104, 104, 111, 111]                         # 引けの値打ち。値段の無い日は、前の引けのまま
    assert got.paid.tolist() == [pd.Timestamp("2024-01-10")]
    assert asked == [("1306.T", A.SINCE)] and A.SINCE < "2008-05-07"                 # 始まりは、いつも同じ（短い試しのデータのときに取ったファイルを、後で長いデータに使い回すため）
    assert A.fund(tmp_path, index, fetch=fetch).morning.tolist() == got.morning.tolist() and len(asked) == 1
    assert A.stored(tmp_path, index).evening.tolist() == got.evening.tolist() and A.stored(tmp_path, index, "1321.T") is None
    later = index.append(pd.DatetimeIndex(["2024-01-11"]))
    assert A.stored(tmp_path, later) is None
    with pytest.raises(J.Stop, match="2024-01-11"):
        A.fund(tmp_path, later, fetch=fetch)                                         # 新しい日が足りなければ、取り直す。取り直しても足りなければ、止める
    assert len(asked) == 2
    assert A.fund(tmp_path, later, fetch=lambda *a: yahoo(["2024-01-10", "2024-01-11"], [110.0, 112.0], [111.0, 113.0])).morning.tolist()[-3:] == [110, 112, 113]


def test_the_prices_from_yahoo_are_adjusted_and_dated_in_japan(monkeypatch):
    asked = []

    class Ticker:
        def __init__(self, name):
            self.name = name

        def history(self, **kw):
            asked.append((self.name, kw["start"], kw["interval"], kw["auto_adjust"], kw["actions"], kw["raise_errors"]))
            days = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-05"], tz="Asia/Tokyo")
            return pd.DataFrame({"Open": [1.0, 2, 3], "Close": [4.0, 5, 6], "Dividends": [0.0, 0, 7]}, index=days) if self.name == "1306.T" else pd.DataFrame()
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    got = A.yahoo("1306.T", "2008-01-01")
    assert got.to_dict("list") == {"date": ["2024-01-04", "2024-01-05"], "open": [1, 3], "close": [4, 6], "paid": [0, 7]}
    assert asked == [("1306.T", "2008-01-01", "1d", True, True, True)]                 # 配当と分割を直した値段
    with pytest.raises(RuntimeError, match="1321.T のデータが空"):
        A.yahoo("1321.T", "2008-01-01")


def test_an_old_file_without_the_distributions_is_read_again(tmp_path):
    index = pd.DatetimeIndex(["2024-01-04", "2024-01-05"])
    table = yahoo(["2024-01-04", "2024-01-05"], [100.0, 101.0], [101.0, 102.0])
    table.drop(columns="paid").to_csv(tmp_path / "added_1306.csv", index=False)
    assert A.stored(tmp_path, index) is None and A.fund(tmp_path, index, fetch=lambda *a: table).paid.empty and A.stored(tmp_path, index) is not None


def test_the_fund_is_empty_before_it_starts_and_a_failure_is_explained(tmp_path):
    index = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-09"])
    got = A.fund(tmp_path, index, fetch=lambda ticker, since: yahoo(["2024-01-05", "2024-01-09"], [102.0, 103.0], [104.0, 105.0]))
    assert np.isnan(got.morning[0]) and got.morning[1:].tolist() == [102, 103, 105]

    def broken(ticker, since):
        raise RuntimeError("no route")
    with pytest.raises(J.Stop, match="1306"):
        A.fund(tmp_path / "other", index, fetch=broken)
