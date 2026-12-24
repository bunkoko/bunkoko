"""暦のとおりに選ぶ番号（1〜3・7〜9・16〜24・35・38）の選び方の試験（docs/jquants_added.md 2 章）。作った市場だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import payouts
from cfdbot.added import picks as K
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2008-05-07", "2013-12-30")
N = 125
CODES = [M.code(i) for i in range(N)]
UP = np.arange(N, dtype=float)                                                       # 会社 0 がいちばん低く、124 がいちばん高い


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def world(n: int = N, **kw):
    x = M.flat(INDEX, [M.code(i) for i in range(n)])
    return M.world_of(kw.pop("raw_open", x), kw.pop("raw", x), **kw)


def full(value) -> np.ndarray:
    return np.full(N, float(value))


def day(w, r: int) -> str:
    return f"{w.index[r]:%Y-%m-%d}" if r < len(w.index) else "終わり"


def picked(g) -> list[int]:
    return g.pool[g.pick].tolist()


def only(plan, when: str):
    """買う日が when の組（1 つだけのはず）。"""
    got = [g for g in plan.groups if INDEX[g.b] == pd.Timestamp(when)]
    assert len(got) == 1, [str(INDEX[g.b].date()) for g in plan.groups]
    return got[0]


def june(w, year: int = 2009) -> int:
    return w.last(f"{year}-06")


# --------------------------------------------------------------------------- JM-1
def cheap(w, s, **kw) -> None:
    M.known(w, s, **{"cap": full(1e10), "eq": UP * 1e8, "f_np": UP * 1e7, "div_yield": UP / 1e4} | kw)


def test_jm1_takes_the_cheapest_fifth_every_july_and_holds_a_year():
    w = world()
    for y in range(2009, 2014):
        cheap(w, june(w, y))
    plan = K.plan(w, 1)
    assert [(day(w, g.b), day(w, g.e)) for g in plan.groups] == [
        ("2009-07-01", "2010-07-01"), ("2010-07-01", "2011-07-01"), ("2011-07-01", "2012-07-02"), ("2012-07-02", "2013-07-01"), ("2013-07-01", "終わり")]
    assert picked(plan.groups[0]) == list(range(100, 125)) and len(plan.groups[0].pool) == N and (plan.form.slots, plan.form.keep) == (1, False)


def test_jm1_needs_two_of_the_three_marks_and_averages_the_ones_there_are():
    w = world()
    s = june(w)
    eq, f_np, div = UP * 1e8, UP * 1e7, UP / 1e4
    eq[[5, 6]], f_np[5], div[7] = np.nan, np.nan, np.nan                             # 5 は 1 つだけ・6 と 7 は 2 つ
    eq[8], eq[124] = -1e10, -1e10                                                    # 純資産がマイナスなら、いちばん低い順位
    cheap(w, s, eq=eq, f_np=f_np, div_yield=div)
    g = K.plan(w, 1).groups[0]
    assert 5 not in g.pool and {6, 7, 8} <= set(g.pool.tolist()) and len(g.pool) == 124
    assert 124 not in picked(g) and picked(g) == list(range(99, 124))                # 3 つのうち 1 つが最低なら、平均で外れる


def test_a_year_with_too_few_companies_makes_no_group():
    w = world()
    a, b, c = june(w), june(w, 2010), june(w, 2011)
    cheap(w, a, eq=np.where(UP < 26, np.nan, UP), f_np=np.where(UP < 26, np.nan, UP))    # 99 社
    cheap(w, b, eq=np.where(UP < 25, np.nan, UP), f_np=np.where(UP < 25, np.nan, UP))    # 100 社
    plan = K.plan(w, 1)
    assert [day(w, g.b) for g in plan.groups] == ["2010-07-01"]
    assert plan.sizes.loc[plan.sizes["s"] == a, ["target", "pool", "pick"]].to_numpy().tolist() == [[125, 99, 20]]
    assert plan.sizes.loc[plan.sizes["s"] == c, ["target", "pool", "pick"]].to_numpy().tolist() == [[125, 0, 0]]


def test_jm1_reference_drops_the_companies_that_grew_fast_or_issued_shares():
    w = world()
    s = june(w, 2010)
    cheap(w, june(w))
    grown, issued = np.linspace(0.5, 0.0, N), np.zeros(N)
    grown[124], issued[[122, 123]] = 0.9, [0.05, 0.0499]
    cheap(w, s, g_ta=grown, g_shares=issued)
    (label, other), = K.refs(w, 1).items()
    assert "外した版" in label and [day(w, g.b) for g in other.groups] == ["2010-07-01"]
    assert picked(other.groups[0]) == [*range(100, 122), 123]


# --------------------------------------------------------------------------- JM-2
def test_jm2_takes_a_tenth_by_two_marks_and_falls_back_to_the_actual_profit():
    n = 210
    w = world(n)
    s, up = w.last("2009-06"), np.arange(n, dtype=float)
    f_op, op = up * 1e7, np.zeros(n)
    f_op[[3, 4]], op[3], op[4] = np.nan, 1e12, np.nan                                # 3 は実績で・4 はどちらも無い
    M.known(w, s, cap=1e10, debt=1e10, ta=3e10, f_op=f_op, op=op)
    g = K.plan(w, 2).groups[0]
    assert 4 not in g.pool and len(g.pool) == 209 and picked(g) == [3, *range(190, 210)]
    M.known(w, s, debt=np.where(up == 209, -2e10, 1e10))                             # 時価総額 ＋ 負債が 0 以下なら、印が空
    assert 209 not in K.plan(w, 2).groups[0].pool


def test_jm2_looks_at_large_companies_too_but_not_at_finance():
    n = 210
    w = world(n, lists=M.lists_of(INDEX, [M.code(i) for i in range(n)], size=["TOPIX Core30"] * 5 + ["TOPIX Small 1"] * 205, sector=["3650"] * 4 + ["7050"] + ["3650"] * 205))
    M.known(w, w.last("2009-06"), cap=1e10, debt=1e10, ta=3e10, f_op=np.arange(n)[::-1] * 1e7)
    g = K.plan(w, 2).groups[0]
    assert 4 not in g.pool and {0, 1, 2, 3} <= set(picked(g))


# --------------------------------------------------------------------------- JM-3
def paid(code: int, year: int, amount, **kw) -> dict:
    """year 年 3 月期の本決算（5 月）。amount ＝ 年間の配当。"""
    return doc(f"{year}-05-10", "FY", f"{year}-03-31", code=M.code(code), DivAnn=amount, **kw)


def test_jm3_drops_whoever_cut_the_dividend_in_the_last_three_years():
    history = {120: [30, 20, 20, 20],                                                # 2010 → 2011 に減らした（3 回目のくらべ）
               121: [20, 20, 20, 20], 122: [20, 20, 10, 20], 123: [20, "", 20, 20], 124: [20, 20, 20, 20]}
    docs = [paid(c, y, a, NxFDivAnn=20 if c != 124 else 19) for c, v in history.items() for y, a in zip(range(2010, 2014), v, strict=True)]
    docs += [paid(121, 2009, 50)]                                                    # 4 回前のことは、見ない
    w = world(docs=docs)
    M.known(w, june(w, 2013), div_yield=UP / 1e4)
    g = only(K.plan(w, 3), "2013-07-01")
    assert len(g.pool) == N and picked(g) == [*range(100, 120), 121, 123]


def test_jm3_does_not_call_a_split_or_a_rounding_a_cut():
    k = {c: [("2012-10-01", 2)] for c in (120, 121)} | {122: [("2013-09-26", 0.2)], 123: [("2013-09-26", 0.2)], 119: [("2011-10-03", 2)]}
    raw, factor = M.flat(INDEX, CODES), M.flat(INDEX, CODES, 1.0)
    for c, items in k.items():
        for when, times in items:
            raw.loc[when:, M.code(c)] /= times
            factor.loc[when, M.code(c)] = 1 / times
    docs = [paid(120, 2012, 20), paid(120, 2013, 11, NxFDivAnn=11),                  # 期の途中で 1 株を 2 株に: 20 → 11 は、減らしたと数えない
            paid(121, 2012, 20), paid(121, 2013, 11, NxFDivAnn=10),                  # 今期の予想（11 → 10）も、その期の実績とは、くらべない
            paid(119, 2012, 20), paid(119, 2013, 11, NxFDivAnn=11),                  # くらべる前の期の途中で分割: 20 → 11 は、数えない
            paid(122, 2013, 20.3, NxFDivAnn=100), paid(123, 2013, 20.5, NxFDivAnn=100)]   # 5 株を 1 株に: 100 ÷ 5 ＝ 20（1.5% 少ない・2.4% 少ない）
    w = world(raw_open=raw, raw=raw, factor=factor, docs=docs, lists=M.lists_of(INDEX, CODES))
    M.known(w, june(w, 2013), div_yield=UP / 1e4)
    plan = K.plan(w, 3)
    assert picked(only(plan, "2013-07-01")) == [*range(100, 123), 124]
    assert plan.notes.got["数え方を戻した予想が、実績より少ないが、丸めの違い（2% 以内）とみなした"][2013] == [1, 0]      # 点検に、数を出す（122 の 1 社）


def test_jm3_ignores_yields_of_a_fifth_and_thinly_traded_companies():
    value = pd.DataFrame(1e8, index=INDEX, columns=CODES)
    value.iloc[:, 3] = 9.9e7
    w = world(value=value)
    M.known(w, june(w), div_yield=np.where(UP == 124, 0.20, np.where(UP == 2, np.nan, UP / 1e4)))
    g = K.plan(w, 3).groups[0]
    assert sorted(set(range(N)) - set(g.pool.tolist())) == [2, 3, 124] and picked(g) == list(range(100, 124))


# --------------------------------------------------------------------------- JM-7・8・9
def test_jm7_holds_everyone_but_the_fifth_with_the_least_cash_behind_the_profit():
    w = world()
    M.known(w, june(w), np=UP * 1e8, cfo=full(5e9), year_ta=full(1e10))
    g = K.plan(w, 7).groups[0]
    assert picked(g) == list(range(100)) and len(g.pool) == N


def test_jm8_drops_fast_growers_and_share_issuers():
    w = world()
    issued = np.zeros(N)
    issued[[0, 1, 2]] = [0.05, 0.0499, np.nan]
    M.known(w, june(w), g_ta=UP / 100, g_shares=issued)
    M.known(w, june(w, 2010), g_ta=np.where(UP == 3, np.nan, UP / 100), g_shares=issued)
    plan = K.plan(w, 8)
    g = plan.groups[0]
    assert day(w, g.b) == "2010-07-01" and 3 not in g.pool
    assert picked(g) == [1, 2, *range(4, 100)]                                       # 124 社の 20% ＝ 25 社（100〜124）を外す


def test_jm9_measures_how_far_a_company_is_from_failing():
    w = world()
    s = w.last("2009-05")
    M.known(w, s, cap=full(1e10), debt=np.where(UP == 0, 0.0, UP * 1e9))
    w._spread[(s, 245)] = full(0.4 / np.sqrt(245))
    far = K.distance(w, s)
    # E = F = 1e10・σE = 0.4 → σD = 0.15・σV = 0.275 → (ln 2 − 0.275² ÷ 2) ÷ 0.275
    assert far[10] == pytest.approx((np.log(2) - 0.275 ** 2 / 2) / 0.275) and np.isinf(far[0])
    plan = K.plan(w, 9)
    g = plan.groups[0]
    assert (day(w, g.b), day(w, g.e)) == ("2009-06-01", "2009-09-01") and picked(g) == list(range(100)) and plan.form.keep
    assert [INDEX[s].strftime("%Y-%m") for s in plan.sizes["s"]][:5] == ["2009-05", "2009-08", "2009-11", "2010-02", "2010-05"]


# --------------------------------------------------------------------------- JM-16
def test_jm16_finds_last_years_rush_before_the_rights_day_and_sells_that_morning():
    rights = {"2009-03": "2009-03-25", "2010-03": "2010-03-26", "2011-03": "2011-03-28"}      # 4 営業日前 → 3 営業日前
    volume = pd.DataFrame(1000.0, index=INDEX, columns=CODES)
    volume.loc["2009-03-25", CODES[:12]] = 5000.0
    volume.loc["2009-03-25", CODES[12]] = 4999.0
    volume.loc["2009-02-20":"2009-03-24", CODES[13]] = 0.0                           # まん中が 0
    volume.loc["2009-03-25", CODES[13]] = 5000.0
    volume.loc["2009-03-24", CODES[14]] = 9000.0                                     # 1 日ちがう
    raw, factor = M.flat(INDEX, CODES), M.flat(INDEX, CODES, 1.0)
    raw.loc["2009-03-25":, CODES[15]], factor.loc["2009-03-25", CODES[15]] = 500.0, 0.5
    volume.loc["2009-03-25", CODES[15]] = 9000.0                                     # 分割で 2 倍に見えているだけ（直すと 4.5 倍）
    w = world(raw_open=raw, raw=raw, factor=factor, volume=volume)
    plan = K.plan(w, 16)
    assert len(plan.groups) == 1 and (plan.form.slots, plan.form.keep) == (3, False)
    g = plan.groups[0]
    assert day(w, g.e) == rights["2010-03"] and g.e - g.b == 59 and picked(g) == list(range(12)) and len(g.pool) == N
    assert len(plan.sizes) == len(pd.period_range("2010-03", "2013-12", freq="M"))
    volume.loc["2010-03-26", CODES[:9]] = 5000.0                                     # 次の年は 9 社 → 組を作らない
    again = world(volume=volume)
    assert [day(again, g.e) for g in K.plan(again, 16).groups] == [rights["2010-03"]]


def test_jm16_counts_the_marks_that_were_made_on_the_day_of_the_results():
    volume = pd.DataFrame(1000.0, index=INDEX, columns=CODES)
    volume.loc["2009-03-25", CODES[:12]] = 5000.0
    told = {0: ("2009-03-25", "earn"), 1: ("2009-03-24", "3Q"), 2: ("2009-03-23", "3Q"), 3: ("2009-03-26", "div"), 20: ("2009-03-25", "earn")}      # 前の日とその日だけ。20 は、印の無い会社
    w = world(volume=volume, docs=[doc(when, kind, "2009-06-30", code=CODES[j]) for j, (when, kind) in told.items()])
    assert K.plan(w, 16).notes.got["印のうち、1 年前の権利の日か、その前の日に、決算か予想の修正が出ていた"][2010] == [2, 12]


def test_jm16_reference_splits_the_big_months_from_the_rest():
    volume = pd.DataFrame(1000.0, index=INDEX, columns=CODES)
    for month in ("2009-03", "2009-04", "2009-09"):
        volume.iloc[K.rights_row(world(), pd.Period(month, "M").ordinal), :12] = 5000.0
    w = world(volume=volume)
    big, rest = K.refs(w, 16).values()
    assert [INDEX[g.e].strftime("%Y-%m") for g in big.groups] == ["2010-03", "2010-09"]
    assert [INDEX[g.e].strftime("%Y-%m") for g in rest.groups] == ["2010-04"] and rest.form == big.form


# --------------------------------------------------------------------------- JM-17・18・19・20
def test_jm17_adds_up_what_happened_between_the_open_and_the_close():
    o, c = M.flat(INDEX, CODES), M.flat(INDEX, CODES)
    s = row("2008-08-29")
    c.iloc[s - 19:s + 1] = 1000 - (N - UP) / 10                                      # 昼に売られる（0 番がいちばん）
    o.iloc[s - 3, 1:7] = np.nan                                                      # 19 日ぶんでもよい
    c.iloc[s - 20, 124] = 500.0                                                      # 21 日前のことは、見ない
    o.iloc[s - 4:s + 1, 123] = np.nan                                                # 15 日ぶんなら数える・14 日ぶんは仲間に入れない
    o.iloc[s - 5:s + 1, 122] = np.nan
    w = world(raw_open=o, raw=c)
    plan = K.plan(w, 17)
    g = only(plan, "2008-09-01")
    assert 123 in g.pool and 122 not in g.pool
    assert picked(g) == list(range(25)) and day(w, g.e) == "2008-12-01" and (plan.form.slots, plan.form.ramp, plan.form.keep) == (3, True, True)
    assert [only(plan, d).slot for d in ("2008-09-01", "2008-10-01", "2008-11-03", "2008-12-01")] == [g.slot, (g.slot + 1) % 3, (g.slot + 2) % 3, g.slot]
    month, = K.refs(w, 17).values()
    assert day(w, only(month, "2008-09-01").e) == "2008-10-01" and month.form.slots == 1 and picked(only(month, "2008-09-01")) == picked(g)


def test_jm18_compares_with_the_same_industry_among_the_quiet_half():
    raw = M.flat(INDEX, CODES)
    s = row("2008-08-29")
    n = 250
    codes = [M.code(i) for i in range(n)]
    sector = np.array(["3650"] * n, dtype=object)
    sector[:4], sector[4:60] = "0050", "2050"                                        # 0050 は 4 社だけ
    raw = M.flat(INDEX, codes)
    move = np.zeros(n)
    move[4:60], move[60:125] = -0.10, 0.0                                            # 業種ごと下がった分は、数えない
    move[[4, 60]] = [-0.12, -0.03]
    raw.iloc[s] = 1000 * (1 + move)
    w = world(n, raw_open=raw, raw=raw, lists=M.lists_of(INDEX, codes, sector=sector))
    M.known(w, s, cap=np.where(np.arange(n) < 125, 1e12, 1e10))                      # 売り買いの少ないほうの半分 ＝ 0〜124
    g = only(K.plan(w, 18), "2008-09-01")
    assert g.pool.tolist() == list(range(4, 125)) and {4, 60} <= set(picked(g)) and len(picked(g)) == 24
    assert set(picked(g)) - {4, 60} <= set(range(5, 60)) | set(range(61, 125))
    sector[4:24] = "9999"                                                            # 「その他」は、33 業種の 1 つではない（20 社いても、仲間にしない）
    w = world(n, raw_open=raw, raw=raw, lists=M.lists_of(INDEX, codes, sector=sector))
    M.known(w, s, cap=np.where(np.arange(n) < 125, 1e12, 1e10))
    assert only(K.plan(w, 18), "2008-09-01").pool.tolist() == list(range(24, 125))


def test_jm19_looks_at_two_years_and_skips_the_last_one():
    raw = M.flat(INDEX, CODES)
    a, t = row("2008-05-30"), row("2010-05-31")
    raw.iloc[a + 1:t + 1] = 1000 * (0.5 + UP / 100)
    raw.iloc[t + 1:] = 1000 * (0.5 + UP / 100) * (2 - UP / 100)                      # この 1 年は、反対向き
    raw.iloc[t, 0] = np.nan                                                          # その日に値段が無い
    raw.iloc[a, 1] = np.nan
    raw.iloc[t + 20:t + 120, 2] = np.nan                                             # 途中で、別の会社に替わった
    w = world(raw_open=raw, raw=raw)
    plan = K.plan(w, 19)
    g = plan.groups[0]
    assert day(w, g.b) == "2011-06-01" and day(w, g.e) == "2012-06-01" and (plan.form.slots, plan.form.ramp, plan.form.keep) == (12, True, True)
    assert sorted(set(range(N)) - set(g.pool.tolist())) == [0, 1, 2] and picked(g) == list(range(3, 27))


def test_jm20_takes_the_least_traded_for_its_size():
    value = pd.DataFrame(1e9, index=INDEX, columns=CODES)
    value.iloc[:, 0] = 1.0e7
    value.iloc[:, 1] = 0.9e7                                                         # 線は 1,000 万円
    w = world(value=value)
    s = w.last("2008-08")
    M.known(w, s, cap=(1 + UP[::-1]) * 1e9)
    M.known(w, w.last("2008-09"), cap=(1 + UP) * 1e9)
    plan = K.plan(w, 20)
    g, nxt = plan.groups
    assert 1 not in g.pool and 0 in g.pool and picked(g) == [0, *range(2, 26)] and day(w, g.e) == "2009-09-01"
    assert picked(nxt) == list(range(100, 125)) and plan.form.slots == 12 and nxt.slot == (g.slot + 1) % 12


# --------------------------------------------------------------------------- JM-21・22・23・24
def test_jm21_buys_after_the_last_day_for_this_years_tax():
    index = pd.bdate_range("2008-05-07", "2026-12-31")
    raw = M.flat(index, CODES)
    start = lambda y: raw.index.searchsorted(pd.Timestamp(f"{y}-01-01"))
    raw.iloc[start(2009):start(2010)] = 1000 * (1 + UP / 1000)
    raw.iloc[start(2019):] = 1000 * (1 + UP[::-1] / 1000)
    raw.iloc[start(2010) - 22:start(2010), 124] = 1.0                                # 12 月の動きは、見ない
    raw.iloc[start(2009) - 1, 7] = np.nan
    w = M.world_of(raw, raw)
    plan = K.plan(w, 21)
    assert len(plan.sizes) == 17 and (plan.form.slots, plan.form.keep) == (1, False)
    g = plan.groups[0]
    assert [day(w, x) for x in (g.b - 1, g.b, g.e)] == ["2009-12-28", "2009-12-29", "2010-02-01"]    # 31 日の 3 営業日前
    assert 7 not in g.pool and picked(g) == [*range(7), *range(8, 26)]
    before = [x for x in plan.groups if w.index[x.b].year == 2018][0]
    assert [day(w, x) for x in (before.b - 1, before.b)] == ["2018-12-26", "2018-12-27"]
    late = [x for x in plan.groups if w.index[x.b].year == 2019][0]
    assert [day(w, x) for x in (late.b - 1, late.b, late.e)] == ["2019-12-27", "2019-12-30", "2020-02-03"]    # 2 営業日前
    assert picked(late) == list(range(100, 125)) and w.index[plan.groups[-1].b].year == 2025


def test_jm22_leaves_out_stocks_stuck_at_an_offer_price_and_keeps_what_is_still_quiet():
    w = world(high=np.where(np.arange(N) == 1, 1010.0, np.where(np.arange(N) == 0, 1011.0, 1050.0)) * np.ones((len(INDEX), 1)), low=np.full((len(INDEX), N), 1000.0))
    for s in w.ends("2009-05"):
        w._spread[(s, 245)] = np.where(UP == 2, np.nan, 0.01 + UP / 1e4)
    second = w.last("2009-06")
    w._spread[(second, 245)] = np.where(UP == 3, 0.01 + 40 / 1e4, np.where(UP == 4, 0.5, 0.01 + UP / 1e4))    # 3 は上位 40% の中・4 は外へ
    third, fourth = w.last("2009-07"), w.last("2009-08")
    w._spread[(third, 245)] = np.where(UP < 50, 0.02, np.nan)                        # 仲間が足りず、組の無い月
    w._spread[(fourth, 245)] = np.where(UP == 3, 0.01 + 40 / 1e4, 0.01 + UP / 1e4)
    plan = K.plan(w, 22)
    a, b, c = plan.groups[:3]
    assert day(w, c.b) == "2009-09-01" and 3 not in picked(c)                        # 間があいたら、前から持っている会社は無い
    assert day(w, a.b) == "2009-06-01" and 1 not in a.pool and 2 not in a.pool and picked(a) == [0, *range(3, 28)][:len(picked(a))]
    assert len(picked(a)) == 25 and plan.form.keep and plan.form.slots == 1
    assert 3 in picked(b) and 4 not in picked(b)


def test_jm23_buys_what_was_strong_in_the_same_month_a_year_ago_with_its_dividend():
    raw = M.flat(INDEX, CODES)
    a, z = row("2008-06-02"), row("2008-07-01")
    o = raw.copy()
    o.iloc[z:] = 1000 * (1 + UP / 1000)
    raw.iloc[z:] = o.iloc[z:]
    o.iloc[a, 124] = np.nan
    o.iloc[z, 123] = np.nan
    w = world(raw_open=o, raw=raw)
    plan = K.plan(w, 23)
    g = plan.groups[0]
    assert (day(w, g.b), day(w, g.e)) == ("2009-06-01", "2009-07-01") and sorted(set(range(N)) - set(g.pool.tolist())) == [123, 124]
    assert picked(g) == list(range(98, 123)) and plan.form.keep
    paid_in = [doc("2008-08-08", "FY", "2008-06-30", code=M.code(5), DivAnn=150, DivFY=150)]
    w = world(raw_open=o, raw=raw, docs=paid_in)
    assert len(payouts.table(w.company)[0]) == 1 and 5 in picked(K.plan(w, 23).groups[0])    # 6 月の終わりの配当 15%


def test_jm23_needs_the_same_month_a_year_ago_to_be_in_the_data():
    days = pd.bdate_range("2024-12-02", "2026-06-30")                                 # 無料の試しと同じくらいの、短いデータ
    codes = [M.code(i) for i in range(N)]
    raw = M.flat(days, codes)
    w = M.world_of(raw, raw)
    plan = K.plan(w, 23)
    assert f"{w.index[plan.groups[0].b]:%Y-%m-%d}" == "2025-12-01"                    # 2024 年 12 月の始めから、2025 年 1 月の始めまでの値動きで選ぶ組から


def industry_world(edit=None, **kw):
    """0〜39 は大きい会社（4 業種に 10 社ずつ）、40〜 は小さい会社（10 業種）。"""
    n = 300
    codes = [M.code(i) for i in range(n)]
    sector = np.array(M.SECTORS, dtype=object)[np.where(np.arange(n) < 100, np.arange(n) // 10, np.arange(n) % 10)]
    size = ["TOPIX Mid400"] * 100 + ["TOPIX Small 1"] * 200
    raw = M.flat(INDEX, codes)
    a, s = row("2008-07-31"), row("2008-08-29")
    raw.iloc[a:s, :] = 1000.0
    raw.iloc[s:, :100] = 1000 * (1 + (np.arange(100) // 10) / 100)
    raw.iloc[s:, 100:] = 1000 * (1 + (9 - np.arange(200) % 10) / 100)
    if edit:
        sector, size = edit(sector, size)
    return M.world_of(raw, raw, lists=M.lists_of(INDEX, codes, size=size, sector=sector), **kw)


def test_jm24_holds_the_small_companies_of_the_industries_whose_large_ones_rose():
    w = industry_world()
    plan = K.plan(w, 24)
    g = only(plan, "2008-09-01")
    assert g.pool.tolist() == list(range(100, 300)) and {int(i) % 10 for i in picked(g)} == set(range(3, 10)) and len(picked(g)) == 140
    assert len(set(g.kind.tolist())) == 10 and all(len(set(g.kind[g.pool % 10 == k].tolist())) == 1 for k in range(10))
    other, = K.refs(w, 24).values()
    assert {int(i) % 10 for i in picked(only(other, "2008-09-01"))} == set(range(7))   # 小さい会社どうしの平均なら、反対の向き
    assert day(w, g.e) == "2008-12-01" and plan.form.ramp and plan.form.keep


def test_jm24_uses_only_industries_with_three_large_companies():
    def edit(sector, size):
        sector = sector.copy()
        sector[92:100] = "0050"                                                      # 9 番目の業種は、大きい会社が 2 社だけ
        return sector, size
    g = only(K.plan(industry_world(edit), 24), "2008-09-01")                          # 0 番目の業種は、足した 8 社のおかげで 4%
    assert {int(i) % 10 for i in g.pool} == set(range(9)) and {int(i) % 10 for i in picked(g)} == {0, 3, 4, 5, 6, 7, 8}


def test_jm24_never_takes_the_code_for_others_as_an_industry():
    def edit(sector, size):
        return np.where(sector == M.SECTORS[9], "9999", sector), size
    plan = K.plan(industry_world(edit), 24)                                          # いちばん上がった 10 社ずつが、業種「その他」
    g = only(plan, "2008-09-01")
    assert {int(i) % 10 for i in g.pool} == set(range(9)) and {int(i) % 10 for i in picked(g)} == set(range(2, 9))


# --------------------------------------------------------------------------- JM-35・38
def test_jm35_holds_companies_listed_half_a_year_to_three_years_ago():
    names = [f"会社{c}" for c in CODES]
    first = {**dict.fromkeys(range(12), "2009-01"), 12: "2013-07", 13: "2009-10", 14: "2009-10", 15: "2009-10", 16: "2009-10"}
    gone = {20: "2009-08", 21: "2009-07", 22: "2009-10", 23: "2009-09"}
    for i, name in {13: "あいホールディングス", 20: "株式会社あい工業", 14: "かき製作所", 21: "かき商店", 15: "さし組", 22: "さし建設", 16: "ＡＢＣ", 23: "ＡＢ商事"}.items():
        names[i] = name

    def edit(d, df):
        m = d.to_period("M")
        keep = [m >= pd.Period(first.get(i, "2000-01"), "M") and m <= pd.Period(gone.get(i, "2100-01"), "M") for i in range(N)]
        return df[keep]
    w = world(lists=M.lists_of(INDEX, CODES, name=names, edit=edit))
    plan = K.plan(w, 35)
    a = plan.groups[0]
    assert day(w, a.b) == "2009-08-03" and picked(a) == list(range(12)) and len(a.pool) == N - 5     # 1 月に初めて出た → 7 月の終わりから
    inside = {day(w, g.b): picked(g) for g in plan.groups}
    assert inside["2010-05-03"] == [*range(12), 14] and inside["2012-02-01"] == [*range(12), 14]      # 13・15・16 は、消えた会社の作り替え
    assert "2012-03-01" not in inside and plan.form.keep                                              # 36 か月後まで。その後は 1 社だけ → 組なし
    assert sum(v[0] for v in plan.notes.got["持株会社などへの作り替えとみて外した"].values()) == 3
    assert sum(v[0] for v in plan.notes.got["2013 年 7 月に初めて出たので外した"].values()) == 1


def test_jm35_tells_how_many_newcomers_already_had_a_size_in_their_first_list():
    first = dict.fromkeys(range(15), "2009-01")

    def edit(d, df):
        m = d.to_period("M")
        df.loc[[*range(12)], "scale"] = "-" if m < pd.Period("2009-03", "M") else "TOPIX Small 2"      # ふつうの上場は、指数に入るまで区分が付かない
        return df[[m >= pd.Period(first.get(i, "2000-01"), "M") for i in range(N)]]
    w = world(lists=M.lists_of(INDEX, CODES, edit=edit))
    plan = K.plan(w, 35)
    label = "作り替えとはみなさなかったが、初めて出た一覧で、もう規模の区分が付いていた会社"
    assert plan.notes.got[label] == {2009: [3, 0]} and plan.notes.got["一覧に初めて出た会社"] == {2009: [15, 0]}
    assert picked(plan.groups[0]) == list(range(15))                                  # 数えるだけで、外さない


def test_jm35_counts_from_the_first_list_even_if_it_was_another_market_and_never_from_the_future():
    names = [f"会社{c}" for c in CODES]
    names[12], names[20] = "あいホールディングス", "あい工業"

    def edit(d, df):
        m = d.to_period("M")
        first = {**dict.fromkeys(range(11), "2009-01"), 11: "2008-08", 12: "2009-02"}
        keep = [m >= pd.Period(first.get(i, "2000-01"), "M") for i in range(N)]
        keep[20] = m <= pd.Period("2009-01", "M") or m >= pd.Period("2012-06", "M")      # 消えて 3 年後に、同じコードの別の会社が出る
        df.loc[11, "market"] = "0105" if m < pd.Period("2009-06", "M") else "0106"       # 東京プロの市場から移ってきた
        return df[keep]
    w = world(lists=M.lists_of(INDEX, CODES, name=names, edit=edit))
    got = {day(w, g.b): picked(g) for g in K.plan(w, 35).groups}
    assert got["2009-08-03"] == list(range(12)) and got["2011-09-01"] == list(range(12)) and got["2011-10-03"] == list(range(11))
    assert 12 not in {i for g in got.values() for i in g}                            # 12 は、消えた 20 の作り替え


def test_jm38_adds_up_the_raised_forecasts_of_three_calendar_months():
    docs = [doc("2009-04-01", "earn", "2010-03-31", code=M.code(0), FNP=100), doc("2009-04-02", "earn", "2010-03-31", code=M.code(0), FNP=200),
            doc("2009-03-31", "earn", "2010-03-31", code=M.code(1), FNP=100), doc("2009-03-31", "earn", "2010-03-31", code=M.code(1), FNP=200, time="16:00:00"),
            doc("2009-05-08", "earn", "2010-03-31", code=M.code(2), FNP=100), doc("2009-06-30", "earn", "2010-03-31", code=M.code(2), FNP=150),
            doc("2009-05-08", "earn", "2010-03-31", code=M.code(3), FNP=100), doc("2009-06-01", "earn", "2010-03-31", code=M.code(3), FNP=120)]
    w = world(docs=docs)
    assert K.raised(w, june(w))[:5] == pytest.approx([1.0, 0.0, 0.5, 0.2, 0.0])      # 4 月 1 日から s まで
    assert K.raised(w, w.last("2009-05"))[:4] == pytest.approx([1.0, 1.0, 0.0, 0.0])      # 3 月 1 日から 5 月 29 日まで（次の営業日の分は見ない）


def test_jm38_scores_by_the_mean_of_three_places_and_keeps_down_to_forty_percent():
    n = 200
    w = world(n)
    up = np.arange(n, dtype=float)
    for s in w.ends("2009-06"):
        w._spread[(s, 245)] = np.where(up == 5, np.nan, np.where(up >= 160, 0.05, 0.02))    # 荒いほうの 20% ＝ 160〜199。5 は 200 日に届かない
        M.known(w, s, cap=1e10, eq=up * 1e8, f_np=up * 1e7, div_yield=np.nan, f_op=up * 1e7, op=np.nan, ta=1e10)
    plan = K.plan(w, 38)
    g = plan.groups[0]
    assert g.pool.tolist() == [*range(5), *range(6, 160)] and picked(g) == list(range(128, 160)) and plan.form.keep
    s = w.last("2009-07")
    order = up.copy()
    order[128], order[129] = 110.5, 30.5                                             # 128 は 50 位くらい（上位 40% の内）・129 は外
    M.known(w, s, eq=order * 1e8, f_np=order * 1e7, f_op=order * 1e7)
    second = K.plan(w, 38).groups[1]
    assert 128 in picked(second) and 129 not in picked(second) and len(picked(second)) == 32
    free, = K.refs(w, 38).values()
    assert 128 not in picked(free.groups[1]) and len(picked(free.groups[1])) == 32
