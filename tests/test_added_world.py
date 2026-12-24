"""対象の会社・月の区切り・順位・印に使う値動き（docs/jquants_added.md 1.1・1.2・2 章の頭）の試験。"""

from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import recheck as R
from cfdbot.added import world as W
from tests import added_market as M

INDEX = pd.bdate_range("2008-05-07", "2009-06-30")
CODES = [M.code(i) for i in range(6)]


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def plain(**kw) -> W.World:
    x = M.flat(INDEX, CODES)
    return M.world_of(kw.pop("raw_open", x), kw.pop("raw", x), **kw)


# --------------------------------------------------------------------------- 月の区切り
def test_the_day_of_choosing_is_the_last_business_day_of_a_month_that_has_a_next_day():
    w = plain()
    assert w.last("2008-06") == row("2008-06-30") and w.first("2008-07") == row("2008-07-01")
    assert w.first("2009-07") == len(INDEX) and w.first("2030-01") == len(INDEX)
    got = [INDEX[s] for s in w.ends("2009-04")]
    assert got == [pd.Timestamp("2009-04-30"), pd.Timestamp("2009-05-29")]          # 6 月の終わりは、次の朝がデータに無い
    assert [INDEX[s].month for s in w.ends("2008-08", months=(2, 5, 8, 11))] == [8, 11, 2, 5]


# --------------------------------------------------------------------------- 1.2 対象の会社
def test_who_can_be_chosen_follows_the_list_of_the_month_before():
    sizes = ["TOPIX Core30", "TOPIX Mid400", "TOPIX Small 1", "-", "知らない区分", "TOPIX Small 2"]
    market = ["0101", "0111", "0113", "0104", "0101", "0109"]
    sector = ["3650", "7050", "7200", "50", "3650", "3650"]
    w = plain(lists=M.lists_of(INDEX, CODES, size=sizes, market=market, sector=sector))
    b = row("2008-10-01")
    show = lambda on: "".join(str(j) for j in np.flatnonzero(on))
    assert show(w.target(b, W.ALL)) == "0123" and show(w.target(b, W.SMALL)) == "23"      # 知らない区分・株でない市場は、どちらにも入れない
    assert show(w.target(b, W.ALL, finance=False)) == "03" and show(w.target(b, W.SMALL, finance=False)) == "3"
    assert w.lists.sector[w.lists.use[b]].tolist() == [3650, 7050, 7200, 50, 3650, 3650]


def test_share_classes_and_the_two_banks_that_are_not_companies_are_left_out():
    codes = ["25930", "25935", "83010", "84210", "130A0", "84250", "94346"]         # ふつうの株・優先株・日本銀行・信金中央金庫・英字の入った会社・ふつうの株・2 つ目の優先株
    x = M.flat(INDEX, codes)
    w = M.world_of(x, x, lists=M.lists_of(INDEX, codes, market="0112"))
    assert W.ordinary(pd.Index(codes)).tolist() == [True, False, False, False, True, True, False]
    assert w.target(row("2008-10-01"), W.ALL).tolist() == W.ordinary(w.codes).tolist() and w.lists.stock.any(axis=0).tolist() == W.ordinary(w.codes).tolist()


def test_the_list_tells_whether_a_company_already_has_a_size_in_the_index():
    sizes = ["TOPIX Core30", "TOPIX Mid400", "TOPIX Small 1", "-", "知らない区分", "TOPIX Small 2"]
    assert plain(lists=M.lists_of(INDEX, CODES, size=sizes)).lists.sized[0].tolist() == [True, True, True, False, False, True]


def test_a_change_in_the_list_counts_from_the_first_day_of_the_next_month():
    def edit(day, df):
        if day >= pd.Timestamp("2008-09-30"):
            df.loc[0, "scale"] = "TOPIX Mid400"
        return None if day == pd.Timestamp("2008-11-28") else df
    w = plain(lists=M.lists_of(INDEX, CODES, edit=edit))
    assert w.target(row("2008-09-30"), W.SMALL)[0] and not w.target(row("2008-10-01"), W.SMALL)[0]
    assert w.lists.use[row("2008-12-01")] == w.lists.use[row("2008-11-04")]          # その月の一覧が無ければ、1 つ前のもの
    assert w.lists.use[row("2008-05-30")] == -1 and not w.target(row("2008-05-30"), W.ALL).any()
    month = lambda b: int(w.month[row(b)])
    assert w.lists.of(month("2008-10-31")) == w.lists.use[row("2008-11-04")] and w.lists.of(month("2008-11-28")) == -1      # その月ちょうどの一覧


def test_the_trading_line_uses_the_sixty_days_before_the_purchase_only():
    value = pd.DataFrame(3e7, index=INDEX, columns=CODES)
    b = row("2008-10-01")
    value.iloc[b - 60:b - 54, 1] = 0.0                                               # 60 日のうち 6 日に売買が無い
    value.iloc[b - 60:b - 55, 2] = 0.0                                               # 5 日なら、よい
    value.iloc[b - 60:b - 29, 3] = 2.9e7                                             # まん中が線に届かない
    value.iloc[b, 4] = 0.0
    value.iloc[b - 61, 5] = 0.0
    w = plain(value=value)
    assert w.target(b, W.ALL).tolist() == [True, False, True, False, True, True]
    assert w.target(b, W.ALL, median=1e7).tolist() == [True, False, True, True, True, True]
    assert w.target(b, W.ALL, median=3e6, traded=50).all() and not w.target(b, W.ALL, median=1e8).any()
    assert not w.target(row("2008-05-07") + 59, W.ALL).any() and w.target(row("2008-05-07") + 60, W.ALL).any()


def test_the_trading_line_is_the_same_as_the_one_of_the_registered_tests():
    rng = np.random.default_rng(1)
    value = pd.DataFrame(np.where(rng.random((len(INDEX), 6)) < 0.08, np.nan, rng.lognormal(17.2, 0.5, (len(INDEX), 6))), index=INDEX, columns=CODES)
    w = plain(value=value)
    old = R.liquid(value.astype(np.float32)).to_numpy()
    got = np.array([w.target(b, W.ALL) for b in range(len(INDEX))])
    listed = w.lists.use >= 0
    assert (got[listed] == old[listed]).all() and 0.05 < got[listed].mean() < 0.95


# --------------------------------------------------------------------------- 印に使う値動き
def test_a_change_is_the_ratio_of_adjusted_closes_and_waits_for_the_next_price():
    raw = M.flat(INDEX, CODES)
    factor = M.flat(INDEX, CODES, 1.0)
    raw.iloc[100:, 0] = 500.0
    factor.iloc[100, 0] = 0.5                                                        # 1 株を 2 株に
    raw.iloc[100:, 1] = 1100.0
    raw.iloc[110, 1] = np.nan
    raw.iloc[90:152, 2] = np.nan                                                     # 60 営業日を超えて、値段が無い（別の会社）
    raw.iloc[90:150, 3] = np.nan
    raw.iloc[152:, 2], raw.iloc[150:, 3] = 5000.0, 1100.0
    w = plain(raw_open=raw, raw=raw, factor=factor)
    assert w.change(90, 110)[:2] == pytest.approx([0.0, 0.1])                        # 値段の無い日は、最後の終値のまま
    assert np.isnan(w.change(90, 110, exact=True)[1]) and w.change(90, 111, exact=True)[1] == pytest.approx(0.1)
    assert np.isnan(w.change(80, 160)[2]) and w.change(80, 160)[3] == pytest.approx(0.1)
    day = w.moves(160, 20)                                                           # 141〜160 の、1 日の値動き
    assert np.isnan(day[:12, 2]).all() and (day[12:, 2] == 0).all() and day[9, 3] == pytest.approx(0.1)     # 前の会社の値段とは、くらべない
    assert np.isnan(w.change(-1, 50)).all()


def test_the_spread_of_daily_moves_needs_enough_days():
    rng = np.random.default_rng(2)
    raw = pd.DataFrame(1000 * np.exp(np.cumsum(rng.normal(0, 0.02, (len(INDEX), 6)), axis=0)), index=INDEX, columns=CODES)
    s = 280
    raw.iloc[s - 60:s - 15, 1] = np.nan                                              # 45 日ぬける → 200 日
    raw.iloc[s - 60:s - 14, 2] = np.nan                                              # 46 日 → 199 日
    w = plain(raw_open=raw, raw=raw)
    moves = raw[CODES[0]].pct_change(fill_method=None).iloc[s - 244:s + 1]
    got = w.spread(s)
    assert len(moves) == 245 and got[0] == pytest.approx(moves.std()) and np.isfinite(got[1]) and np.isnan(got[2])
    assert np.isnan(w.spread(199)).all() and np.isfinite(w.spread(200)[0])           # 始まりのころは、ある分だけで（200 日から）


def test_volume_and_highs_are_put_on_the_same_share_count():
    raw = M.flat(INDEX, CODES)
    factor = M.flat(INDEX, CODES, 1.0)
    raw.iloc[100:, 0], factor.iloc[100, 0] = 500.0, 0.5
    volume = pd.DataFrame(1000.0, index=INDEX, columns=CODES)
    volume.iloc[100:, 0] = 2000.0
    w = plain(raw_open=raw, raw=raw, factor=factor, volume=volume, high=raw * 1.02, low=raw * 0.99)
    assert w.volume[[99, 100], 0] == pytest.approx([2000, 2000]) and w.high[[99, 100], 0] == pytest.approx([510, 510]) and w.low[99, 0] == pytest.approx(495)


# --------------------------------------------------------------------------- 2 章の頭: 順位・同点・四捨五入
def test_places_run_from_zero_to_one_and_ties_share_the_mean():
    on = np.array([True, True, True, True, True, False])
    x = np.array([3.0, 1.0, 1.0, np.nan, np.inf, 9.0])
    assert W.place(x, on)[:5] == pytest.approx([(3 - 0.5) / 4, 1 / 4, 1 / 4, np.nan, 3.5 / 4], nan_ok=True)
    assert np.isnan(W.place(x, on)[5])


def test_the_mean_place_uses_only_the_marks_a_company_has():
    marks = np.array([[1.0, 2, 3, 4], [4.0, np.nan, 2, 1]])
    got = W.mean_place(marks, np.ones(4, dtype=bool))
    assert got == pytest.approx([(1 / 8 + 5 / 6) / 2, 3 / 8, (5 / 8 + 3 / 6) / 2, (7 / 8 + 1 / 6) / 2])


def test_shares_round_half_up_and_ties_go_to_the_smaller_code():
    assert [W.share(n, 20) for n in (100, 102, 103, 7)] == [20, 20, 21, 1]
    assert W.share(25, 10) == 3 and W.share(5, 50) == 3 and W.share(15, 30) == 5
    on = np.array([True, True, False, True, True])
    x = np.array([1.0, 2.0, 9.0, 2.0, 2.0])
    assert W.top(x, on, 2).tolist() == [False, True, False, True, False]
    assert W.top(x, on, 2, low=True).tolist() == [True, True, False, False, False]


def test_the_sell_line_keeps_what_is_still_good_and_fills_the_rest_from_the_top():
    pool = np.ones(20, dtype=bool)
    score = np.arange(20)[::-1].astype(float)                                        # 0 番がいちばん良い
    held = np.zeros(20, dtype=bool)
    held[[3, 7, 8]] = True                                                           # 7 番は 8 位（上位 40% の内）・8 番は 9 位（外）
    assert np.flatnonzero(W.sell_line(score, pool, held)).tolist() == [0, 1, 3, 7]
    assert np.flatnonzero(W.sell_line(score, pool, None)).tolist() == [0, 1, 2, 3]
    held[:8] = True
    assert np.flatnonzero(W.sell_line(score, pool, held)).tolist() == [0, 1, 2, 3]   # 残す会社が多すぎれば、低い順に外す
    out = pool.copy()
    out[3] = False                                                                   # もう仲間でない会社は、残さない
    assert 3 not in np.flatnonzero(W.sell_line(score, out, held))


# --------------------------------------------------------------------------- 一覧の読み込み
def write(root, day: str, rows: list[dict]) -> None:
    f = J.day_file(root, "master", day)
    f.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(f, "wt") as g:
        pd.DataFrame(rows).to_csv(g, index=False)


def state(root, days) -> None:
    J.save_state(root, {"version": 1, "items": {"master": {d: {"status": 200, "rows": 2, "plan": "premium"} for d in days}}})


def test_the_monthly_lists_are_read_with_industry_and_name(tmp_path):
    line = {"Date": "2008-05-30", "Code": "13010", "CoName": "極洋", "S33": "0050", "S33Nm": "水産・農林業", "ScaleCat": "TOPIX Small 2", "Mkt": "0101"}
    write(tmp_path, "2008-05-30", [line, line | {"Code": "72030", "S33": "3700", "S33Nm": "輸送用機器"}])
    write(tmp_path, "2008-06-30", [line])                                             # 行の日付が違う一覧は使わない
    state(tmp_path, ["2008-05-30", "2008-06-30"])
    assert json.loads((tmp_path / J.STATE_FILE).read_text())["items"]["master"]
    got, skipped = W.read_lists(tmp_path, "premium")
    assert skipped == ["2008-06-30"] and list(got) == ["2008-05-30"]
    assert got["2008-05-30"].iloc[0].to_dict() == {"code": "13010", "scale": "TOPIX Small 2", "market": "0101", "sector": "0050", "sector_name": "水産・農林業", "name": "極洋"}


def test_a_list_without_the_industry_stops_with_the_names(tmp_path):
    write(tmp_path, "2008-05-30", [{"Date": "2008-05-30", "Code": "13010", "CoName": "極洋", "ScaleCat": "-", "Mkt": "0101"}])
    state(tmp_path, ["2008-05-30"])
    with pytest.raises(J.Stop, match="S33"):
        W.read_lists(tmp_path, "premium")


# --------------------------------------------------------------------------- 別に取るデータ
def test_a_heavy_table_is_made_once_for_each_world():
    index = pd.bdate_range("2024-01-04", periods=5)
    x = M.flat(index, "a")
    one, two, made = M.world_of(x, x), M.world_of(x, x), []

    @W.once
    def table(w):
        """重い表"""
        made.append(w)
        return pd.DataFrame({"n": [len(made)]})
    assert table(one) is table(one) and table(two)["n"].tolist() == [2] and len(made) == 2 and table.__doc__ == "重い表"

    @W.once
    def other(w):
        return "別の表"
    assert other(one) == "別の表" and table(one)["n"].tolist() == [1]
