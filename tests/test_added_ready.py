"""取ったファイルから、足す検証の材料を作る所（docs/jquants_added.md 1 章）の試験。作ったファイルだけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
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
    assert len(ready.w.special) == 1 and ready.w.special["amount"].tolist() == [3.5]                            # 記念 1.5 円 ＋ 特別 2 円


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
def yahoo(days, opens, closes):
    return pd.DataFrame({"date": days, "open": opens, "close": closes})


def test_the_fund_is_read_once_and_lined_up_with_the_market_days(tmp_path):
    index, asked = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-09", "2024-01-10"]), []

    def fetch(ticker, since):
        asked.append((ticker, since))
        return yahoo(["2024-01-04", "2024-01-05", "2024-01-10"], [100.0, np.nan, 110.0], [101.0, 104.0, 111.0])
    got = A.fund(tmp_path, index, fetch=fetch)
    assert got.tolist() == [100, 101, 104, 110, 111]                                 # 朝の値段の無い日は、前の引け。最後は、データの最後の日の引け
    assert asked == [("1306.T", "2024-01-04")] and A.fund(tmp_path, index, fetch=fetch).tolist() == got.tolist() and len(asked) == 1
    later = index.append(pd.DatetimeIndex(["2024-01-11"]))
    A.fund(tmp_path, later, fetch=fetch)
    assert len(asked) == 2                                                           # 新しい日が足りなければ、取り直す


def test_the_fund_is_empty_before_it_starts_and_a_failure_is_explained(tmp_path):
    index = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-09"])
    got = A.fund(tmp_path, index, fetch=lambda ticker, since: yahoo(["2024-01-05", "2024-01-09"], [102.0, 103.0], [104.0, 105.0]))
    assert np.isnan(got[0]) and got[1:].tolist() == [102, 103, 105]

    def broken(ticker, since):
        raise RuntimeError("no route")
    with pytest.raises(J.Stop, match="1306"):
        A.fund(tmp_path / "other", index, fetch=broken)
