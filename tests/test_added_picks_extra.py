"""別に取るデータを使って、暦のとおりに選ぶ番号（4〜6・26〜28・30・33）の選び方の試験（docs/jquants_added.md 2.1・2.4）。作った市場だけを使う。"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import picks_extra as K
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2011-10-03", "2014-12-30")
N = 125
CODES = [M.code(i) for i in range(N)]
UP = np.arange(N, dtype=float)


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def world(index=INDEX, n: int = N, tables: dict | None = None, **kw):
    codes = [M.code(i) for i in range(n)]
    raw, factor = M.flat(index, codes), M.flat(index, codes, 1.0)
    for i, when, k in kw.pop("splits", ()):                                          # 1 株を k 株に
        raw.loc[when:, M.code(i)] /= k
        factor.loc[when, M.code(i)] = 1 / k
    w = M.world_of(raw, raw, factor=factor, **kw)
    w.more = M.more(**(tables or {}))
    return w


def picked(g) -> list[int]:
    return g.pool[g.pick].tolist()


def by_day(plan, w) -> dict:
    """買う日 → 組。"""
    return {f"{w.index[g.b]:%Y-%m-%d}": g for g in plan.groups}


def week_ends(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    return pd.Series(index, index=index).groupby(index.to_period("W")).max().tolist()


# --------------------------------------------------------------------------- JM-26
def margin(left, days=None) -> pd.DataFrame:
    """週の最後の営業日ごとの、信用買いの残り。left(日, 会社の番号の並び) → 残り（欠けなら、記録が無い）。"""
    out = []
    for d in days or week_ends(INDEX):
        x = np.broadcast_to(np.asarray(left(d), dtype=float), (N,))
        out.append(pd.DataFrame({"Date": f"{d:%Y-%m-%d}", "Code": CODES, "LongVol": x})[np.isfinite(x)])
    return pd.concat(out, ignore_index=True)


def shares(w, value=1e6) -> None:
    for s in w.ends("2012-01"):
        M.known(w, s, shares=value)


SIZES = ["TOPIX Core30"] * 10 + ["TOPIX Large70"] * 10 + ["TOPIX Mid400"] * 30 + ["TOPIX Small 1"] * 40 + ["TOPIX Small 2"] * 35


def test_jm26_ranks_the_margin_buying_inside_three_sizes_of_companies():
    def edit(day, df):
        if day >= pd.Timestamp("2012-02-29"):                                         # 選ぶその月の終わりの一覧で、まん中の会社から、小さい会社に
            df.loc[49, "scale"] = "TOPIX Small 1"
        return df
    lists = M.lists_of(INDEX, CODES, size=SIZES, edit=edit)
    w = world(tables={"margin": margin(lambda d: (UP + 1) * 1e3)}, lists=lists)       # 大きい会社ほど少ない
    shares(w)
    plan = K.plan(w, 26)
    g = by_day(plan, w)["2012-03-01"]
    assert picked(g) == [*range(4), *range(20, 26), *range(49, 64)] and len(g.pool) == N
    assert plan.groups[0] is g and (plan.form.slots, plan.form.keep) == (1, True) and g.e == row("2012-04-02")
    shares(w, np.where(UP == 110, 1e9, 1e6))                                          # 株の数で割る
    assert picked(by_day(K.plan(w, 26), w)["2012-03-01"]) == [*range(4), *range(20, 26), *range(49, 63), 110]


def test_jm26_uses_a_week_only_after_the_second_business_day_of_the_next_week():
    late = pd.Timestamp("2012-04-27")                                                 # 4 月の終わり（月曜）には、まだ公表されていない
    w = world(tables={"margin": margin(lambda d: (UP + 1) if d < late else (N - UP))})
    shares(w)
    got = by_day(K.plan(w, 26), w)
    assert picked(got["2012-05-01"]) == list(range(25))
    assert picked(got["2012-06-01"]) == list(range(100, 125))                         # 売る線の外に落ちた会社は、全部入れ替わる
    edge = pd.Timestamp("2012-07-27")                                                 # 7 月の終わり（火曜）は、公表の日
    w = world(tables={"margin": margin(lambda d: (UP + 1) if d < edge else (N - UP))})
    shares(w)
    assert picked(by_day(K.plan(w, 26), w)["2012-08-01"]) == list(range(100, 125))


def test_jm26_drops_old_records_missing_ones_and_companies_that_split_since():
    def left(d):
        x = UP + 1
        x[0] = np.nan                                                                 # 記録が無い
        x[1] = 1 if d <= pd.Timestamp("2012-05-11") else np.nan                       # 5 月の終わりの 14 営業日前（5-11）まで
        x[2] = 1 if d <= pd.Timestamp("2012-05-04") else np.nan                       # 19 営業日前まで
        return x
    w = world(tables={"margin": margin(left)}, splits=[(3, "2012-05-28", 2), (4, "2012-05-25", 2)])      # 残りの日（5-25）の後の分割・その日の分割
    shares(w)
    g = by_day(K.plan(w, 26), w)["2012-06-01"]
    assert [i for i in range(6) if i not in g.pool] == [0, 2, 3] and {1, 4, 5} <= set(picked(g))


def test_jm26_uses_a_record_up_to_fifteen_business_days_old():
    def left(d):
        x = UP + 1
        x[1] = 1 if d <= pd.Timestamp("2012-08-10") else np.nan                       # 8 月の終わり（金曜）の、ちょうど 15 営業日前
        x[2] = 1 if d <= pd.Timestamp("2012-12-07") else np.nan                       # 12 月の終わり（月曜）の、16 営業日前
        return x
    w = world(tables={"margin": margin(left)})
    shares(w)
    got = by_day(K.plan(w, 26), w)
    assert 1 in picked(got["2012-09-03"]) and 2 in picked(got["2012-12-03"]) and 2 not in got["2013-01-01"].pool


def test_jm26_keeps_whoever_is_still_inside_forty_percent():
    turn = pd.Timestamp("2012-03-05")                                                 # 3 月から: 0〜24 番は 30〜54 番目に、95 番からが、いちばん前に
    w = world(tables={"margin": margin(lambda d: UP + 1 if d < turn else np.roll(UP, -30) + 1)})
    shares(w)
    got = by_day(K.plan(w, 26), w)
    assert picked(got["2012-03-01"]) == list(range(25))
    assert picked(got["2012-04-02"]) == [*range(20), *range(95, 100)]


def test_jm26_keeps_the_sell_line_inside_each_size():
    turn = pd.Timestamp("2012-03-05")
    first = UP + 1                                                                    # 2 月: どの大きさも、番号の若いほうから 20%（大 4・中 6・小 15）
    later = np.concatenate([np.roll(np.arange(20), -4), np.roll(np.arange(30), -6), np.roll(np.arange(75), -40)]).astype(float) + 1     # 3 月: 前の 4・6 社は上位 40% の中。小の 15 社は、41〜55 番目
    w = world(tables={"margin": margin(lambda d: first if d < turn else later)}, lists=M.lists_of(INDEX, CODES, size=SIZES))
    shares(w)
    got = by_day(K.plan(w, 26), w)
    assert picked(got["2012-03-01"]) == [*range(4), *range(20, 26), *range(50, 65)]
    assert picked(got["2012-04-02"]) == [*range(4), *range(20, 26), *range(85, 100)]        # 大・中は残り、小だけが、小の中で入れ替わる


# --------------------------------------------------------------------------- JM-27
def short(i: int, calc: str, disc: str, ratio: float, who: str = "甲", notes: str = "") -> dict:
    return {"DiscDate": disc, "CalcDate": calc, "Code": M.code(i), "SSName": who, "DICName": "", "FundName": "", "ShrtPosToSO": ratio, "Notes": notes}


REPORTS = [
    short(0, "2013-12-10", "2013-12-12", 0.006),
    short(1, "2013-12-10", "2013-12-12", 0.006), short(1, "2013-12-16", "2013-12-18", 0.004),       # 減って、0.5% を割った
    short(2, "2013-12-30", "2014-01-06", 0.006),                                                    # 計算の日は s より前でも、公表は後
    short(3, "2012-12-28", "2013-01-04", 0.006),                                                    # 1 年より前（s は 2013-12-31）
    short(4, "2013-12-10", "2013-12-12", 0.004), short(4, "2013-06-10", "2013-06-12", 0.007, "乙"),  # 別の人の分は、まだある
    short(5, "2013-12-10", "2013-12-12", 0.009), short(5, "2013-12-10", "2013-12-13", 0.003),       # 同じ計算の日なら、公表の新しいほう
    short(6, "2013-12-10", "2013-12-12", 0.0055), short(6, "2013-12-10", "2013-12-12", 0.0045),     # それも同じなら、大きいほう
    short(7, "2013-12-10", "2013-12-12", 0.009), short(7, "2013-12-10", "2013-12-16", 0.009, notes="12/12 公表分の取消し"),
    short(8, "2013-12-10", "2013-12-12", 0.009), short(8, "2013-12-10", "2013-12-16", 0.009, notes="取り下げ"), short(8, "2013-12-10", "2013-12-17", 0.008),
    short(9, "2013-12-10", "2013-12-12", 0.005),                                                    # ちょうど 0.5%
    short(10, "2013-12-10", "2013-12-12", 0.009), short(10, "2013-12-10", "2014-01-07", 0.009, notes="撤回"),        # 取り消しは、s より後
    short(11, "2013-11-10", "2013-11-12", 0.007), short(11, "2013-12-10", "2013-12-12", 0.003), short(11, "2013-12-10", "2013-12-16", 0.003, notes="取消"),
    short(12, "2013-12-02", "2013-12-04", 0.006) | {"FundName": "A"}, short(12, "2013-12-10", "2013-12-12", 0.003) | {"FundName": "B"},       # 別の投資信託の分は、別に数える
    short(13, "2013-12-02", "2013-12-04", 0.006) | {"DICName": "A"}, short(13, "2013-12-10", "2013-12-12", 0.003) | {"DICName": "B"},         # 運用を任せた人が別でも、同じ
    short(14, "2013-01-31", "2013-02-04", 0.006), short(15, "2013-01-30", "2013-02-04", 0.006),     # 次の s（2014-01-31）の、ちょうど 1 年前・それより 1 日前
    short(16, "2013-12-10", "2013-12-12", 0.009), short(16, "2013-12-10", "2013-12-16", 0.009, notes="取消"), short(16, "2013-12-10", "2013-12-16", 0.008),       # 取り消したその日に、出し直した
]


def test_jm27_drops_companies_with_a_large_short_position_still_in_place():
    w = world(tables={"shorts": pd.DataFrame(REPORTS)})
    plan = K.plan(w, 27)
    got = by_day(plan, w)
    dropped = lambda g: sorted(set(g.pool.tolist()) - set(picked(g)))
    assert plan.groups[0] is got["2014-01-01"] and len(got["2014-01-01"].pool) == N
    assert dropped(got["2014-01-01"]) == [0, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    assert dropped(got["2014-02-03"]) == [0, 2, 4, 6, 8, 9, 11, 12, 13, 14, 16]
    assert (plan.form.slots, plan.form.keep) == (1, True) and got["2014-01-01"].e == row("2014-02-03")


def test_jm27_uses_a_report_without_a_readable_share():
    rows = [*REPORTS,
            short(20, "2013-12-10", "2013-12-12", 0.009), short(20, "2013-12-10", "2013-12-16", "", notes="12/12 公表分の取消し"),      # 割合が空の取り消しも、取り消し
            short(21, "2013-12-10", "2013-12-12", 0.009), short(21, "2013-12-16", "2013-12-18", "－", notes="報告義務の消失"),          # いちばん新しい報告は、0.5% 以上ではない
            short(22, "2013-12-10", "2013-12-12", 0.009), short(22, "2013-12-10", "2013-12-12", "")]                                    # 同じ計算の日・同じ公表の日なら、数字のあるほう
    w = world(tables={"shorts": pd.DataFrame(rows)})
    g = by_day(K.plan(w, 27), w)["2014-01-01"]
    assert sorted(set(g.pool.tolist()) - set(picked(g))) == [0, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16, 22]


def test_jm27_counts_one_year_by_the_calendar():
    days = pd.bdate_range("2014-06-02", "2017-06-30")
    rows = [short(0, "2015-03-31", "2015-04-02", 0.009), short(1, "2015-03-30", "2015-04-02", 0.009), short(2, "2016-03-31", "2016-04-04", 0.009)]
    w = world(days, tables={"shorts": pd.DataFrame(rows)})
    got = by_day(K.plan(w, 27), w)
    dropped = lambda day: sorted(set(got[day].pool.tolist()) - set(picked(got[day])))
    assert dropped("2016-04-01") == [0]                                               # s は 2016-03-31。ちょうど 1 年前（うるう日をはさんで 366 日）は見る・それより 1 日前は見ない
    assert dropped("2017-04-03") == [2]                                               # s は 2017-03-31（365 日）


def test_jm27_reads_the_share_written_as_a_percentage_too():
    t = pd.DataFrame(REPORTS)
    a, b = (K.plan(world(tables={"shorts": x}), 27) for x in (t, t.assign(ShrtPosToSO=t["ShrtPosToSO"] * 100)))
    assert [picked(g) for g in a.groups] == [picked(g) for g in b.groups]


# --------------------------------------------------------------------------- JM-28
def trades(w, new, every=100.0, have=None) -> pd.DataFrame:
    """売り買いの内わけ。new ＝ 信用の新しい買い（日 × 会社）・every ＝ 買いの合計。"""
    n, m = len(w.index), len(w.codes)
    new, every = np.broadcast_to(np.asarray(new, dtype=float), (n, m)), np.broadcast_to(np.asarray(every, dtype=float), (n, m))
    on = np.ones((n, m), dtype=bool) if have is None else have
    i, j = np.nonzero(on)
    close = every[i, j] * 0.1
    return pd.DataFrame({"Date": [f"{w.index[k]:%Y-%m-%d}" for k in i], "Code": np.asarray(w.codes)[j], "LongBuyVa": every[i, j] - new[i, j] - close,
                         "MrgnBuyNewVa": new[i, j], "MrgnBuyCloseVa": close})


LATER = pd.bdate_range("2015-01-05", "2016-06-30")


def test_jm28_compares_the_last_twenty_days_with_the_hundred_and_twenty_before():
    w = world(LATER)
    s = w.last("2015-10")
    new = np.full((len(LATER), N), 20.0)
    new[s - 19:s + 1] = 20 + UP / 10                                                  # 0 番が、いちばん増えていない
    new[s - 19:s + 1, 124] = 10
    table = trades(w, new)
    table.loc[(table["Code"] == CODES[123]) & (table["Date"] == f"{w.index[s]:%Y-%m-%d}"), "MrgnBuyCloseVa"] += 9000      # 信用の返済の買いも、買いの合計に入る
    w.more = M.more(breakdown=table)
    plan = K.plan(w, 28)
    g = by_day(plan, w)["2015-11-02"]
    assert plan.groups[0] is g and picked(g) == [*range(23), 123, 124] and w.index[g.e] == pd.Timestamp("2016-02-01")
    assert (plan.form.slots, plan.form.ramp, plan.form.keep) == (3, True, True)


def test_jm28_divides_the_sums_and_wants_enough_days():
    w = world(LATER)
    s = w.last("2015-10")
    new, every, have = np.full((len(LATER), N), 20.0), np.full((len(LATER), N), 100.0), np.ones((len(LATER), N), dtype=bool)
    new[s - 19:s + 1] = 21 + UP / 10
    new[s - 19:s + 1, 1], new[s, 1], every[s, 1] = 5, 9000, 10000                     # 日ごとの割合の平均なら低い。合計どうしなら高い
    have[s - 19:s - 13, 2] = False                                                    # 20 日のうち 14 日
    have[s - 19:s - 14, 3] = False                                                    # 15 日
    have[s - 139:s - 108, 4] = False                                                  # 120 日のうち 89 日
    have[s - 139:s - 109, 5] = False                                                  # 90 日
    table = trades(w, new, every, have)
    table.loc[(table["Code"] == CODES[8]) & (table["Date"] == f"{w.index[s]:%Y-%m-%d}"), "LongBuyVa"] = np.nan       # 1 日だけ、空の欄がある（その日を数えないだけ）
    w.more = M.more(breakdown=table)
    g = by_day(K.plan(w, 28), w)["2015-11-02"]
    assert [i for i in range(9) if i not in g.pool] == [2, 4] and 1 not in picked(g) and {0, 3, 5, 6, 7, 8} <= set(picked(g))


# --------------------------------------------------------------------------- くわしい決算（JM-4〜6）
YEARS = pd.bdate_range("2008-05-07", "2011-12-30")


def annual(i: int, year: int, **values) -> dict:
    """year 年 3 月期の本決算（5 月 8 日）。株は 100 万株（株価 1,000 円なら、時価総額 10 億円）。"""
    return doc(f"{year}-05-08", "FY", f"{year}-03-31", code=M.code(i), no=f"{year}{i}", **{"ShOutFY": 1e6, "TA": 3e9, "Eq": 1e9} | values)


def book(i: int, year: int, kind: str = "FYFinancialStatements_Consolidated_JP", **accounts) -> dict:
    """その本決算の、くわしい決算。accounts ＝ 科目の名前（_ は空白）→ 金額。"""
    return {"DiscDate": f"{year}-05-08", "DiscTime": "15:00:00", "Code": M.code(i), "DiscNo": f"{year}{i}", "DocType": kind,
            "FS": json.dumps({k.replace("_", " "): str(v) for k, v in accounts.items()})}


def test_account_names_are_matched_whatever_the_accounting_rules():
    read = lambda **kw: K.accounts({k: str(v) for k, v in kw.items()})
    got = read(**{"Current assets": 5, "Other current assets": 9, "Noncurrent assets": 9, "Total liabilities": 8, "Current liabilities": 3, "Non-current liabilities": 4,
                  "Gross profit (loss)": -2, "Investment securities": 1, "Short-term investment securities": 9})
    assert got == {"ca": 5, "cl": 3, "ncl": 4, "gp": -2, "inv": 1, "debt": 8}
    got = read(**{"Current assets (IFRS)": 5, "Current assets excluding assets held for sale (IFRS)": 4, "Liabilities (IFRS)": 8, "Current liabilities (IFRS)": 3,
                  "Gross profit - PL (IFRS)": 2, "Current  Assets": 6})
    assert got["ca"] == 6 and got["debt"] == 8 and got["gp"] == 2 and np.isnan(got["inv"])       # 同じ科目に 2 つ以上あれば、大きいほう
    assert got["ncl"] == 5                                                            # 固定負債の科目が無ければ、負債 − 流動負債
    assert all(np.isnan(x) for x in read(**{"Current assets": "", "Liabilities": "－"}).values())
    assert read(**{"Current assets": 5, "Total current assets": ""})["ca"] == read(**{"Total current assets": "", "Current assets": 5})["ca"] == 5      # 片方が空なら、数字のあるほう


def test_jm4_takes_the_small_companies_richest_in_money_after_paying_every_debt():
    docs = [annual(i, 2009, **({"TrShFY": 9e5} if i == 99 else {})) for i in range(N)] + [annual(5, 2008)]        # 99 は、9 割が自分の株（時価総額が 10 分の 1 なので、足りない分の重さが 10 倍）
    docs += [doc("2009-06-10", "1Q", "2010-03-31", code=M.code(i), no=f"q{i}", TA=x, Eq=x - 1e8, ShOutFY=1e6) for i, x in ((50, 9e9), (51, 1e9))]      # 四半期の財産は、使わない
    money = {i: 1e9 + i * 1e7 for i in range(N)} | {122: 3e9, 124: 3.1e9}             # 122 は、流動資産が総資産とちょうど同じ・124 は、総資産より多い
    details = [book(i, 2009, Current_assets=x) for i, x in money.items() if i != 123]     # 123 は、くわしい決算が無い
    details += [book(5, 2008, Current_assets=2.9e9)]                                 # いちばん新しい本決算の分だけを見る
    lists = M.lists_of(YEARS, CODES, size=["TOPIX Mid400" if i == 121 else "TOPIX Small 1" for i in range(N)], sector=["7050" if i == 120 else "3650" for i in range(N)])
    w = world(YEARS, docs=docs, tables={"details": pd.DataFrame(details)}, lists=lists)
    plan = K.plan(w, 4)
    g = by_day(plan, w)["2009-07-01"]
    assert [i for i in range(N) if i not in g.pool] == [120, 121, 123, 124]            # 銀行・大きい会社・くわしい決算の無い会社・流動資産が多すぎる会社
    assert picked(g) == [*range(96, 99), *range(100, 120), 122] and w.index[g.e] == pd.Timestamp("2010-07-01")
    assert plan.form.slots == 1 and not plan.form.keep and plan.groups[0] is g


@pytest.mark.parametrize(("with_shares", "used"), [(75, True), (74, False)])
def test_jm4_counts_shares_held_only_if_sixty_percent_report_them_every_year(with_shares, used):
    docs = [annual(i, y) for i in range(N) for y in (2009, 2010)]
    details = [book(i, 2009, Current_assets=1e9, Investment_securities=1) for i in range(N)]
    details += [book(i, 2010, Current_assets=1e9 + i * 1e6, **({"Investment_securities": 1e9 if i < 10 else 0} if i < with_shares else {})) for i in range(N)]
    got = by_day(K.plan(world(YEARS, docs=docs, tables={"details": pd.DataFrame(details)}), 4), world(YEARS))
    assert picked(got["2010-07-01"]) == ([*range(10), *range(110, 125)] if used else list(range(100, 125)))      # 7 割は、流動資産の差（1.2 億円）より大きい


def test_jm4_counts_who_reports_shares_held_among_the_companies_it_looks_at():
    kinds = [("TOPIX Small 1", "3650", 1, 1)] * 3 + [("TOPIX Small 1", "3650", 1, "")] * 2                    # 5 社のうち 3 社に、投資有価証券がある
    kinds += [("TOPIX Small 1", "3650", "", 1), ("TOPIX Small 1", "7050", 1, ""), ("TOPIX Mid400", "3650", 1, "")]      # 流動資産の無い会社・銀行・大きい会社は、数えない
    n = len(kinds)
    size, sector, ca, inv = zip(*kinds, strict=True)
    details = [book(i, 2009, Current_assets=ca[i], Investment_securities=inv[i]) for i in range(n)]
    w = world(YEARS, n=n, docs=[annual(i, 2009) for i in range(n)], tables={"details": pd.DataFrame(details)}, lists=M.lists_of(YEARS, CODES[:n], size=list(size), sector=list(sector)))
    assert K.reported(w, K.books(w).rows) == {2009: 0.6} and K.with_shares(w)


def test_jm4_weighs_the_shares_held_at_seventy_percent():
    docs = [annual(i, 2009) for i in range(N)]
    more = {**{i: (1e9 + i * 1e6, 0) for i in range(N)}, 0: (1e9, 1.8e8), 1: (1e9, 1.3e8)}       # 0.7 倍なら 1.26 億円・0.91 億円（線は 1 億円）
    details = [book(i, 2009, Current_assets=a, Investment_securities=b) for i, (a, b) in more.items()]
    g = K.plan(world(YEARS, docs=docs, tables={"details": pd.DataFrame(details)}), 4).groups[0]
    assert 0 in picked(g) and 1 not in picked(g)


def test_jm5_takes_every_company_worth_less_than_its_spare_money():
    docs = [annual(i, 2009, TA=4e9, Eq=2e9) for i in range(N)] + [annual(i, 2010) for i in range(N)]
    first = [3.01e9] * 25 + [3e9] * 5 + [2.5e9] * 95                                  # 時価総額 10 億円・負債 20 億円: 比は 1.01・1 ちょうど・0.5
    second = [2e9 + i * 1e6 for i in range(N)]                                        # 1 を超える会社は無い
    details = [book(i, y, Current_assets=x) for y, xs in ((2009, first), (2010, second)) for i, x in enumerate(xs)]
    value = np.full((len(YEARS), N), 1e9)
    value[:, 0] = 3e6
    value[np.arange(len(YEARS)) % 6 == 0, 0] = 0                                      # 60 日のうち 50 日・1 日のまん中 300 万円
    value[:, 1] = 2.9e6
    w = world(YEARS, docs=docs, tables={"details": pd.DataFrame(details)}, value=value)
    got = by_day(K.plan(w, 5), w)
    assert picked(got["2009-07-01"]) == [0, *range(2, 25)] and 1 not in got["2009-07-01"].pool and 25 in got["2009-07-01"].pool
    assert picked(got["2010-07-01"]) == list(range(105, 125))                         # 20 社に満たない年は、比の大きい順に 20 社
    (label, plan), = K.refs(w, 5).items()
    assert "3 分の 2" in label and plan.groups == []


def test_jm5_reference_keeps_those_worth_less_than_two_thirds():
    docs = [annual(i, 2009, TA=9e9, Eq=7e9) for i in range(N)]
    details = [book(i, 2009, Current_assets=3.4e9 + i * 1e7) for i in range(N)]       # 比は 1.4〜2.64。1.5 を超えるのは 11 番から
    w = world(YEARS, docs=docs, tables={"details": pd.DataFrame(details)})
    (_, plan), = K.refs(w, 5).items()
    assert picked(plan.groups[0]) == list(range(11, 125)) and len(picked(K.plan(w, 5).groups[0])) == N


GOOD = dict(NP=100, CFO=150, Sales=2000, TA=3000, ShOutFY=1000)
WAS = dict(NP=80, CFO=90, Sales=1900, TA=3000, ShOutFY=1000)
RICH = dict(Current_assets=1500, Current_liabilities=1000, Noncurrent_liabilities=500, Gross_profit=600)
POOR = dict(Current_assets=1400, Current_liabilities=1000, Noncurrent_liabilities=500, Gross_profit=560)


def quality(cases: list[tuple[dict, dict, dict, dict]], older: tuple[dict, dict] = ({}, {}), docs: tuple = ()):
    """cases ＝ 会社ごとの（今年の短信・前の年の短信・今年のくわしい決算・前の年の）。older ＝ もう 1 つ前の年の、短信とくわしい決算（どの会社も同じ）。"""
    docs = [*docs, *(annual(i, y, **{"Eq": 1000} | v) for i, (a, b, _, _) in enumerate(cases) for y, v in ((2008, older[0]), (2009, b), (2010, a)) if v)]
    details = [book(i, y, **v) for i, (_, _, a, b) in enumerate(cases) for y, v in ((2008, older[1]), (2009, b), (2010, a))]
    w = world(YEARS, n=max(len(cases), 2), docs=docs, tables={"details": pd.DataFrame(details)})
    return w, K.nine(w, w.last("2010-06"), K.books(w).rows)


def test_the_nine_questions_about_the_annual_result():
    cases = [(GOOD, WAS, RICH, POOR),
             (GOOD | {"NP": -1}, WAS | {"NP": -80}, RICH, POOR),                      # ① 純利益がマイナス
             (GOOD | {"CFO": 0, "NP": -2}, WAS | {"NP": -80}, RICH, POOR),            # ①② 営業の現金の流れが 0
             (GOOD | {"NP": 79}, WAS, RICH, POOR),                                    # ③ 純利益 ÷ 総資産
             (GOOD | {"CFO": 100}, WAS, RICH, POOR),                                  # ④ 現金の流れ ＝ 純利益
             (GOOD, WAS, RICH | {"Noncurrent_liabilities": 501}, POOR),               # ⑤
             (GOOD, WAS, RICH | {"Current_assets": 1400}, POOR),                      # ⑥ 同じ
             (GOOD | {"ShOutFY": 1011}, WAS, RICH, POOR),                             # ⑦ 1.1% 増えた
             (GOOD | {"ShOutFY": 1010}, WAS, RICH, POOR),                             # ⑦ ちょうど 1% は、よい
             (GOOD, WAS, RICH | {"Gross_profit": 580}, POOR),                         # ⑧ 29% ＜ 29.5%
             (GOOD | {"Sales": 1900}, WAS, RICH, POOR),                               # ⑨ 同じ（⑧ は上がる）
             (GOOD | {"TA": 3200}, WAS, RICH, POOR),                                  # ⑨ 売上より、総資産のほうが増えた
             (GOOD, WAS | {"TA": 2000}, RICH, POOR),                                  # ③⑨ 前の年の総資産が小さかった
             (GOOD, WAS | {"TA": 4000}, RICH, POOR),                                  # ⑤ 前の年の総資産が大きかった
             (GOOD, WAS, RICH, POOR | {"Current_liabilities": 900})]                  # ⑥ 前の年の流動負債が少なかった
    _, (hits, counted) = quality(cases)
    assert counted.tolist() == [9] * 15 and hits.tolist() == [9, 8, 7, 8, 8, 8, 8, 8, 9, 8, 8, 8, 7, 8, 8]


def test_questions_without_numbers_are_not_counted():
    less = lambda x, *names: {k: v for k, v in x.items() if k not in names}
    cases = [(GOOD, WAS, less(RICH, "Gross_profit"), POOR), (GOOD, WAS, less(RICH, "Gross_profit", "Current_liabilities"), POOR),
             (GOOD, WAS, {}, {}), (GOOD | {"CFO": ""}, WAS, RICH, POOR)]
    _, (hits, counted) = quality(cases)
    assert counted.tolist() == [8, 7, 6, 7] and hits.tolist() == counted.tolist()


def test_jm6_keeps_the_cheap_companies_with_a_better_result():
    n = 150
    a = [GOOD | {"Eq": 1000 + i} for i in range(n)]                                   # 番号の大きいほうが安い
    cases = [(x, WAS, RICH, POOR) for x in a]
    cases[149] = (a[149] | {"NP": 79, "CFO": 79}, WAS, RICH | {"Current_assets": 1300}, POOR)     # ③④⑥ が外れて 6 つ
    cases[148] = (a[148] | {"NP": 79}, WAS, RICH | {"Current_assets": 1300}, POOR)                # ③⑥ が外れて 7 つ
    cases[147] = (a[147], WAS, {}, {})                                                # 数えられるのは 6 つ
    quarter = doc("2010-06-10", "1Q", "2011-03-31", code=M.code(5), no="q", TA=3000, Eq=2900, ShOutFY=1000)       # 四半期の純資産は、使わない
    w, _ = quality(cases, older=(WAS | {"NP": 70, "CFO": 80, "Sales": 1800}, POOR | {"Current_assets": 1300, "Gross_profit": 500}), docs=(quarter,))      # 2009 年も、9 つとも数えられる
    plan = K.plan(w, 6)
    g = plan.groups[0]
    assert picked(g) == [*range(120, 147), 148] and len(g.pool) == n and w.index[g.b] == pd.Timestamp("2010-07-01") and len(plan.groups) == 1
    (label, other), = K.refs(w, 6, plan).items()
    assert "安い 20% の全部" in label and other.groups[0].pool.tolist() == list(range(120, 150)) and picked(other.groups[0]) == picked(g)


# --------------------------------------------------------------------------- JM-30
def filed(i: int, sub: str, per: str, **values) -> dict:
    return {"DocId": f"S{sub}{i}", "Code": M.code(i), "SubDate": sub, "SubTime": values.pop("time", "15:00"), "PerEn": per, **values}


def held_by(i: int, name: str, share, sub: str = "2016-06-28", per: str = "2016-03-31") -> dict:
    return filed(i, sub, per, HldrName=name, ShsRatio=share)


AGES = pd.bdate_range("2015-05-01", "2018-12-28")


def test_company_names_are_compared_without_their_forms():
    same = ["株式会社親ホールディングス", "（株）親　ホールディングス", "親ホールディングス㈱", "親ホールディングス 株式会社（常任代理人　株式会社みずほ銀行（決済営業部））"]
    assert {K.plain(x) for x in same} == {"親ホールディングス"} and K.plain("ＡＢＣ商事") == "ABC商事"
    apart = ["株　式　会　社　親ホールディングス", "親ホール\nディングス株式\n会社", "( 株 ) 親ホールディングス", "親ホールディングス ( 常任 代理人 みずほ銀行 )"]      # 言葉の中に、空白や改行がある
    assert {K.plain(x) for x in apart} == {"親ホールディングス"}


def test_jm30_holds_every_company_more_than_half_owned_by_a_listed_one():
    parent = "親ホールディングス"
    rows = [held_by(i, f"（株）{parent}", 0.51) for i in range(20)]
    rows += [held_by(20, f"株式会社{parent}", 0.4999), held_by(21, f"株式会社{parent}", 0.5), held_by(22, "上場していない親", 0.9), held_by(23, "会社10230", 0.9),
             held_by(24, "", ""), held_by(24, f"株式会社{parent}", 0.6, "2015-07-28", "2015-03-31"),       # いちばん新しい報告書に、表が無い
             held_by(25, parent, 0.6, "2015-06-24", "2015-03-31"),                                       # 401 日前
             held_by(26, parent, 0.6, "2015-06-26", "2015-03-31"),                                       # 399 日前
             held_by(27, parent, 0.3), held_by(27, parent, 0.6, "2015-07-28", "2015-03-31"),
             held_by(28, parent, 0.3, "2016-08-01"), held_by(28, parent, 0.6, "2015-07-28", "2015-03-31"),      # 新しい報告書は、s より後
             held_by(29, "前の親", 0.6), held_by(30, "もっと前の親", 0.6), held_by(32, parent, 0.6, "2016-07-29") | {"SubTime": "20:30"}]
    rows += [held_by(33, parent, 0.6, "2015-06-25", "2015-03-31"),                       # ちょうど 400 日前
             held_by(34, parent, 0.6, "2016-07-29"),                                     # s のその日（20 時より前）
             held_by(35, parent, 0.6) | {"SubTime": "", "DocId": "S1"}, held_by(35, parent, 0.3) | {"DocId": "S2"},     # 同じ日の、時刻の無いほうが後
             held_by(36, "後の親", 0.6)]
    rows += [held_by(i, "だれか", 0.1) for i in range(37, N)]                          # 31 には、報告書が無い

    def edit(day, df):
        df.loc[100, "name"] = parent
        df.loc[101, "name"] = "前の親" if day <= pd.Timestamp("2015-08-31") else "会社"      # 12 か月前の一覧（2015-08）には、まだいる
        df.loc[102, "name"] = "もっと前の親" if day <= pd.Timestamp("2015-07-31") else "会社"
        df.loc[103, "name"] = "後の親" if day >= pd.Timestamp("2016-08-31") else "会社"      # s の一覧（2016-07）には、まだいない
        return df
    codes = [M.code(i) for i in range(N)]
    w = world(AGES, tables={"holders": pd.DataFrame(rows)}, lists=M.lists_of(AGES, codes, edit=edit))
    plan = K.plan(w, 30)
    g = by_day(plan, w)["2016-08-01"]
    assert [i for i in range(N) if i not in g.pool] == [24, 25, 31, 32]
    assert picked(g) == [*range(20), 21, 26, 28, 29, 33, 34, 35]
    assert plan.groups[0] is g and w.index[g.e] == pd.Timestamp("2017-08-01") and plan.form.slots == 1 and not plan.form.keep


# --------------------------------------------------------------------------- JM-33
def crossed(i: int, year: int, own: tuple, first: tuple = ("", ""), second: tuple = ("", ""), sub: str | None = None, per: str | None = None, **values) -> dict:
    """year 年 3 月期の報告書。own・first・second ＝ 会社自身・1 番目・2 番目の子会社の、（銘柄の数, 帳簿の額）。"""
    parts = {f"{p}_{k}": x for p, pair in (("Report", own), ("Largest", first), ("SecondLargest", second)) for k, x in zip("nv", pair, strict=True)}
    return filed(i, sub or f"{year}-06-25", per or f"{year}-03-31", **parts, **values)


NEW = pd.bdate_range("2019-04-01", "2022-12-30")


def cross_world(rows: dict[int, list[dict]], eq: dict[int, float] | None = None, same: int = N, docs: tuple = (), index=NEW, **kw):
    """どの会社も、2020 年に 10 銘柄・2021 年に 9 銘柄（帳簿の額は番号の順。same 番からは、銘柄の数が減っていない）。rows で、会社ごとに置きかえる。"""
    gone = {(d["Code"], d["CurFYEn"][:4]) for d in docs}                               # docs にある会社の短信は、置きかえる
    table = [r for i in range(N) for r in rows.get(i, [crossed(i, 2020, (10, 5)), crossed(i, 2021, (9 + (i >= same), 100 + i))])]
    docs = [*docs, *(annual(i, y, Eq=(eq or {}).get(i, 1e4)) for i in range(N) for y in (2020, 2021) if (M.code(i), str(y)) not in gone)]
    return world(index, docs=docs, tables={"cross": pd.DataFrame(table)}, **kw)


def test_jm33_holds_companies_with_many_cross_holdings_that_cut_their_number():
    w = cross_world({123: [crossed(123, 2020, (10, 5), (5, 1)), crossed(123, 2021, (9, 100), (5, 900))],    # 子会社の分も足す（15 → 14）
                     122: [crossed(122, 2020, (10, 5), (5, 1)), crossed(122, 2021, (9, 100), (6, 900))],    # 15 → 15
                     0: [crossed(0, 2020, (10, 5)), crossed(0, 2021, (0, ""))]}, same=104)                  # 全部手放した（額が空でも、0 とみる）
    plan = K.plan(w, 33)
    g = by_day(plan, w)["2021-08-02"]
    assert len(g.pool) == N and picked(g) == [*range(83, 104), 123]                   # 上位 3 分の 1（42 社）のうち、減らした会社
    assert plan.groups[0] is g and w.index[g.e] == pd.Timestamp("2022-08-01") and plan.form.slots == 1
    (label, other), = K.refs(w, 33, plan).items()
    assert "減らしていない" in label and picked(other.groups[0]) == [*range(104, 123), 124] and len(other.groups[0].pool) == N


def test_jm33_compares_only_reports_with_the_same_columns():
    rows = {0: [crossed(0, 2020, (10, 5), (5, 1)), crossed(0, 2021, (9, 900))],       # 子会社の欄が、片方の年だけ
            1: [crossed(1, 2020, (10, 5), ("", ""), (3, 1)), crossed(1, 2021, (9, 900), (3, 1))],       # 欄の数は同じでも、組み合わせが違う
            2: [crossed(2, 2020, ("", ""), (5, 1)), crossed(2, 2021, ("", ""), (4, 900))],              # 会社自身の欄が空
            3: [crossed(3, 2021, (9, 900))],                                          # 前の年が無い
            4: [crossed(4, 2019, (10, 5)), crossed(4, 2021, (9, 900))],               # 2 年前しか無い
            5: [crossed(5, 2020, (10, 5)), crossed(5, 2021, (9, 900), sub="2021-08-02")],               # s より後（前の年の報告書も、もう古い）
            6: [crossed(6, 2020, (10, 5)), crossed(6, 2021, (9, ""))],                # 銘柄はあるのに、額が無い
            7: [crossed(7, 2019, (10, 5)), crossed(7, 2020, (9, 900), sub="2020-06-26")],               # いちばん新しいのは 399 日前（短信は 400 日より前でもよい）
            8: [crossed(8, 2019, (10, 5)), crossed(8, 2020, (9, 900), sub="2020-06-24")]}               # 401 日前
    w = cross_world(rows)
    g = by_day(K.plan(w, 33), w)["2021-08-02"]
    assert [i for i in range(N) if i not in g.pool] == [0, 1, 2, 3, 4, 5, 6, 8] and 7 in picked(g)


def test_jm33_leaves_out_banks_and_reads_the_newest_report_of_each_year():
    rows = {i: [crossed(i, 2020, (10, 5)), crossed(i, 2021, (9, 900))] for i in range(4)}
    rows[1].insert(1, crossed(1, 2020, (9, 5), sub="2020-07-10"))                     # 前の年の報告書が 2 つ: 新しいほう（9 銘柄）とくらべる
    docs = (annual(2, 2021, Eq=1e4, DiscDate="2021-08-05"),                           # 本決算の発表が、s より後
            annual(3, 2021, Eq=1e4), annual(3, 2021, Eq=1e9, DiscDate="2021-05-20", DiscNo="後"))      # 同じ期の本決算が 2 つ: 始めのほうの純資産
    w = cross_world(rows, docs=docs, lists=M.lists_of(NEW, CODES, sector=["7050" if i == 0 else "3650" for i in range(N)]))
    g = by_day(K.plan(w, 33), w)["2021-08-02"]
    assert [i for i in range(N) if i not in g.pool] == [0, 2] and [i for i in picked(g) if i < 4] == [3]


def test_jm33_divides_by_the_net_assets_of_the_same_year():
    w = cross_world({}, {0: 1e2, 1: -1, 103: 1e6})
    g = by_day(K.plan(w, 33), w)["2021-08-02"]
    assert 0 in picked(g) and 103 not in picked(g) and 103 in g.pool and 1 not in g.pool      # 純資産がマイナスの会社は、割合が出ない
