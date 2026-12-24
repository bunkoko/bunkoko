"""会社の発表の後に買う番号（10〜14）と、買い取り（34）・市場の移り替え（36）の選び方の試験（docs/jquants_added.md 2 章）。作った市場だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot import dividends as V
from cfdbot.added import news as E
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2008-05-07", "2011-12-30")
N = 12
CODES = [M.code(i) for i in range(N)]


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def world(docs=None, n: int = N, splits=(), **kw):
    codes = [M.code(i) for i in range(n)]
    raw, factor = M.flat(INDEX, codes), M.flat(INDEX, codes, 1.0)
    for i, when, k in splits:                                                        # 1 株を k 株に
        raw.loc[when:, M.code(i)] /= k
        factor.loc[when, M.code(i)] = 1 / k
    raw = kw.pop("raw", raw)
    return M.world_of(kw.pop("raw_open", raw), raw, factor=factor, docs=docs, **kw)


def bought(plan) -> dict[str, list[int]]:
    return {f"{INDEX[g.b]:%Y-%m-%d}": g.pool[g.pick].tolist() for g in plan.groups}


def total(plan, label: str) -> list[int]:
    return np.sum(list(plan.notes.got[label].values()), axis=0).tolist()


def year(i: int, **kw) -> dict:
    """2009 年 3 月期の本決算（2009-05-08）。"""
    return doc("2009-05-08", "FY", "2009-03-31", code=M.code(i), **{"NxFDivAnn": 20, "DivAnn": 20} | kw)


def told(i: int, day: str, kind: str = "div", fy: str = "2010-03-31", **kw) -> dict:
    return doc(day, kind, fy, code=M.code(i), **kw)


# --------------------------------------------------------------------------- JM-10
def test_jm10_buys_the_day_after_a_raised_dividend_forecast():
    docs = [year(i) for i in range(6)] + [
        told(0, "2009-08-07", "1Q", FDivAnn=22), told(1, "2009-08-07", "1Q", FDivAnn=20), told(2, "2009-08-07", FDivAnn=18),
        told(3, "2009-08-07", "earn", FNP=100), told(3, "2009-09-01", "earn", FNP=100, FDivAnn=21),      # 業績予想の修正に、配当の欄がある
        told(4, "2009-08-08", FDivAnn=25), told(5, "2009-08-07", FDivAnn=25, time="20:30:00")]           # 土曜・20 時より後
    plan = E.plan(world(docs), 10)
    assert bought(plan) == {"2009-08-10": [0, 4, 5], "2009-09-02": [3]}
    g = plan.groups[0]
    assert g.e - g.b == 30 and g.pool.tolist() == list(range(N)) and g.pool[g.draw].tolist() == [0, 1, 2, 3, 4, 5] and plan.form.slots == 0


def test_jm10_compares_with_the_last_forecast_that_had_a_number():
    docs = [year(0, NxFDivAnn=0), told(0, "2009-08-07", FDivAnn=5),                  # 0 円から
            year(1, NxFDivAnn=""), told(1, "2009-08-07", FDivAnn=10), told(1, "2009-09-01", FDivAnn=""), told(1, "2009-10-01", FDivAnn=11),
            year(2, DivAnn=30, NxFDivAnn=40),                                        # 期が替わっただけ
            year(3), told(3, "2009-05-08", fy="2009-03-31", FDivAnn=25)]             # 本決算と同じ日の、終わった期の増配（前の予想が無い）
    before = [doc("2009-02-06", "3Q", "2009-03-31", code=M.code(4), FDivAnn=20), year(4), told(4, "2009-05-08", fy="2009-03-31", FDivAnn=25)]
    plan = E.plan(world(docs + before), 10)
    assert bought(plan) == {"2009-05-11": [4], "2009-08-10": [0], "2009-10-02": [1]}
    assert total(plan, "0 円からの引き上げ") == [1, 0]
    assert total(plan, "3 倍以上の引き上げ（0 円からを除く）") == [0, 3]               # 引き上げの全部のうちの割合（0 円からの 1 件も、分母には入る）


def test_jm10_counts_one_company_once_a_day():
    docs = [year(0), told(0, "2009-08-07", FDivAnn=22, time="13:00:00"), told(0, "2009-08-07", "1Q", FDivAnn=24, time="15:00:00")]
    assert bought(E.plan(world(docs), 10)) == {"2009-08-10": [0]}


def test_jm10_does_not_take_a_split_for_a_raise():
    merge = [(i, "2009-09-28", 0.2) for i in (1, 2, 3, 5)]                           # 5 株を 1 株に（5 の予想は、まだ前の数え方のまま）
    late = [(4, "2010-03-26", 0.2)]                                                  # 決算期の終わりの 3 営業日前（今期の配当の数え方は変わらない）
    docs = [year(i) for i in range(6)] + [told(i, "2009-08-07", FDivAnn=x) for i, x in enumerate((22, 100, 102, 110, 100, 22))]
    plan = E.plan(world(docs, splits=[(0, "2009-07-01", 2), *merge, *late]), 10)
    assert bought(plan) == {"2009-08-10": [3, 4, 5]}                                 # 0 は期の途中で分割・1 は同じ・2 は 2% ちょうど（丸め）
    assert total(plan, "期の途中に分割・併合があり、くらべなかった予想（対象でない会社も入れて）") == [1, 0]
    assert total(plan, "分割・併合を織り込んだ予想とみて、割ってくらべた予想（対象でない会社も入れて）") == [3, 0]
    assert total(plan, "そのうち、丸めの違い（2% 以内）とみなした予想") == [2, 0] and total(plan, "3 倍以上の引き上げ（0 円からを除く）") == [1, 3]


def test_jm10_looks_only_at_small_companies_and_its_references_do_not():
    docs = [year(i) for i in range(4)] + [told(0, "2009-08-07", "1Q", FDivAnn=22, FNP=100), told(1, "2009-08-07", FDivAnn=22),
                                          told(2, "2009-08-07", "earn", FNP=100), told(2, "2009-09-01", "earn", FNP=105, FDivAnn=22)]
    lists = M.lists_of(INDEX, CODES, size=["TOPIX Mid400"] + ["TOPIX Small 1"] * (N - 1))
    w = world(docs, lists=lists)
    plan = E.plan(w, 10)
    assert bought(plan) == {"2009-08-10": [1], "2009-09-02": [2]} and total(plan, "同じ日に、利益の予想も 5% 以上引き上げた") == [1, 2]
    refs = E.refs(w, 10, plan)
    got = {k: bought(v) for k, v in refs.items()}
    assert got["同じ日に、利益の予想も 5% 以上引き上げた発表を除いた版"] == {"2009-08-10": [1]}
    assert got["大きい会社も入れた版"] == {"2009-08-10": [0, 1], "2009-09-02": [2]}
    daily = refs["1 日に同じ額（全体の 30 分の 1）で分けた版"]
    assert daily.form.slots == 30 and all(g.slot == g.b % 30 and g.e == g.b + 30 for g in daily.groups)
    assert not any("特別" in k for k in refs)                                        # 配当金の表が無ければ、作らない
    w.special = pd.DataFrame([special(1, "2009-08-07", 1)], columns=V.COLUMNS)
    assert bought(E.refs(w, 10, plan)["特別・記念の配当で増えた分を除いた版（2022-06 から）"]) == {}
    assert bought(E.jm10(w, ordinary=True)) == {"2009-08-10": [1], "2009-09-02": [2]}


def special(i: int, day: str, amount: float, no: str = "", of: str = "", stat: str = "1", ex: str = "2010-03-29") -> dict:
    """配当金の表の 1 行（予想の通知。金額は、記念・特別の分だけ）。of ＝ 直した元の通知の番号。"""
    no = no or f"{day}-{i}"
    return {"code": M.code(i), "day": pd.Timestamp(day), "sec": 54000.0, "ex": pd.Timestamp(ex), "amount": float(amount), "fr": "2", "stat": stat, "ref": no, "ca": of or no}


def test_jm10_without_the_part_raised_by_special_dividends():
    new = (25, 25, 35, 25, 30, 25, 110, 25, 25, 120)
    docs = [year(i, NxFDivAnn=30 if i in (2, 4) else 20) for i in range(10)] + [told(i, "2009-08-07", FDivAnn=x) for i, x in enumerate(new)]
    w = world(docs, splits=[(6, "2009-09-28", 0.2), (9, "2009-09-28", 0.2)])         # 6・9 は、これから 5 株を 1 株に（110 円は、織り込んだ後の数え方 ＝ 今の 22 円）
    main = E.jm10(w)
    assert bought(main) == {"2009-08-10": [0, 1, 2, 3, 5, 6, 7, 8, 9]}                  # 4 は、合計が同じなので、もとの形でも引き上げではない
    w.special = pd.DataFrame([
        special(0, "2009-08-07", 5),                                                 # 増えた 5 円が、ぜんぶ特別
        special(1, "2009-08-07", 2),                                                 # ふだんの分も 3 円増えた
        special(2, "2009-05-08", 10),                                                # 前の予想にも、同じ特別が入っていた → ふだんの分が 5 円増えた
        special(3, "2009-10-01", 5),                                                 # まだ知らされていない
        special(4, "2009-05-08", 10, no="x"), special(4, "2009-08-07", 10, of="x", stat="3"),      # 特別をやめて、ふだんの分を増やした
        special(6, "2009-08-07", 10), special(9, "2009-08-07", 10),                  # 110 円・120 円のうちの 10 円（今の数え方で 2 円）
        special(7, "2009-08-07", 5, ex="2009-03-27"),                                # 別の決算期の分
        special(8, "2009-05-08", 3, no="y"), special(8, "2009-08-07", 8, of="y")], columns=V.COLUMNS)      # 特別を 3 円から 8 円に直した
    assert bought(E.jm10(w, ordinary=True)) == {"2009-08-10": [1, 2, 3, 5, 7, 9]}
    assert bought(E.jm10(w)) == bought(main)                                         # もとの形は変わらない


def test_the_ordinary_part_is_compared_without_the_dust_of_decimals():
    old, new = (10.1, 10.6, 11.1, 10.1), (20.1, 20.6, 16.1, 20.11)
    w = world([year(i, NxFDivAnn=x) for i, x in enumerate(old)] + [told(i, "2009-08-07", FDivAnn=x) for i, x in enumerate(new)])
    w.special = pd.DataFrame([special(i, "2009-08-07", x) for i, x in enumerate((10, 10, 5, 10))], columns=V.COLUMNS)      # 3 だけ、ふだんの分も 1 銭増えた
    assert bought(E.jm10(w)) == {"2009-08-10": [0, 1, 2, 3]} and bought(E.jm10(w, ordinary=True)) == {"2009-08-10": [3]}


def test_a_special_dividend_added_on_the_day_of_the_first_forecast_is_part_of_the_raise():
    w = world([year(i) for i in range(2)] + [told(i, "2009-05-08", FDivAnn=25, time="15:30:00") for i in range(2)])            # 本決算の 30 分後に、25 円に
    w.special = pd.DataFrame([special(0, "2009-05-08", 5)], columns=V.COLUMNS)
    assert bought(E.jm10(w)) == {"2009-05-11": [0, 1]} and bought(E.jm10(w, ordinary=True)) == {"2009-05-11": [1]}


def test_a_special_dividend_told_after_eight_in_the_evening_is_not_known_that_night():
    w = world([year(i, NxFDivAnn=20) for i in range(4)] + [told(i, "2009-08-07", FDivAnn=25) for i in range(4)])
    w.special = pd.DataFrame([special(i, "2009-08-07", 5) | {"sec": sec} for i, sec in enumerate((54000.0, 73800.0, 72000.0, np.nan))], columns=V.COLUMNS)      # 15:00・20:30・20:00・時刻が無い
    assert bought(E.jm10(w, ordinary=True)) == {"2009-08-10": [1]}


def test_the_version_without_special_dividends_begins_in_june_2022():
    index = pd.bdate_range("2021-06-01", "2022-12-30")
    docs = [doc("2022-05-10", "FY", "2022-03-31", code=M.code(i), NxFDivAnn=20, DivAnn=20) for i in range(3)]
    docs += [doc("2022-05-20", "div", "2023-03-31", code=M.code(0), FDivAnn=25)] + [doc("2022-08-05", "div", "2023-03-31", code=M.code(i), FDivAnn=25) for i in (1, 2)]
    x = M.flat(index, CODES)
    w = M.world_of(x, x, docs=docs)
    w.special = pd.DataFrame([special(1, "2022-08-05", 5, ex="2023-03-30")], columns=V.COLUMNS)
    plan, days = E.plan(w, 10), lambda p: {f"{index[g.b]:%Y-%m-%d}": g.pool[g.pick].tolist() for g in p.groups}
    assert days(plan) == {"2022-05-23": [0], "2022-08-08": [1, 2]}
    assert days(E.refs(w, 10, plan)["特別・記念の配当で増えた分を除いた版（2022-06 から）"]) == {"2022-08-08": [2]}


# --------------------------------------------------------------------------- JM-11
def test_jm11_wants_a_beaten_plan_and_a_modest_new_one():
    def one(i, last=100, act=110, nxt=105, more=()):
        return [doc("2010-02-05", "3Q", "2010-03-31", code=M.code(i), FNP=last), *more, doc("2010-05-10", "FY", "2010-03-31", code=M.code(i), NP=act, NxFNp=nxt)]
    docs = [*one(0), *one(1, act=100), *one(2, nxt=110), *one(3, last=-50, act=-20, nxt=-30), *one(4, nxt=""), *one(5, last=""),
            *one(6, act=101, nxt=100.9), *one(7, more=[told(7, "2010-05-10", "earn", FNP=110, time="12:00:00")]),      # 同じ日の修正は、前の予想に数えない
            *one(8, more=[told(8, "2010-05-07", "earn", FNP=110)]), told(9, "2010-05-10", "earn", FNP=1)]
    plan = E.plan(world(docs), 11)
    assert bought(plan) == {"2010-05-11": [0, 6, 7]}
    g = plan.groups[0]
    assert g.e - g.b == 120 and g.pool[g.draw].tolist() == list(range(9))
    early = [doc("2009-02-06", "3Q", "2009-03-31", code=M.code(0), FNP=100), doc("2009-03-30", "FY", "2009-03-31", code=M.code(0), NP=110, NxFNp=105)]
    assert bought(E.plan(world(early), 11)) == {}                                    # b が 2009-04 から
    early[1] |= {"DiscDate": "2009-03-31"}
    assert bought(E.plan(world(early), 11)) == {"2009-04-01": [0]}


def test_jm11_leaves_out_results_whose_next_year_is_not_twelve_months():
    docs = []
    for i, (end, nxt) in enumerate((("2010-12-31", 90), ("2011-03-31", 90), ("2011-06-30", 130), ("2011-03-31", 130))):
        docs += [doc("2010-02-05", "3Q", "2010-03-31", code=M.code(i), FNP=100), doc("2010-05-10", "FY", "2010-03-31", code=M.code(i), NP=110, NxFNp=nxt, NxtFYEn=end)]
    w = world(docs)
    plan = E.plan(w, 11)
    assert bought(plan) == {"2010-05-11": [1]}
    g = plan.groups[0]
    assert g.pool[g.draw].tolist() == [1, 3]                                         # でたらめに選ぶほうにも入れない
    M.known(w, w.last("2010-04"), cap=1e6)
    x = E.surprise(w)
    assert np.isfinite(x[(w.company.events["kind"] == E.C.ANNUAL).to_numpy()]).all()         # JM-12（終わった 12 か月どうしをくらべる）は、そのまま使う


# --------------------------------------------------------------------------- JM-12
def surprises(n: int, last=None):
    """2008-11 の第 2 四半期・2009-05 の本決算・2009-11 の第 2 四半期。上ぶれは、会社の番号の順に大きい。"""
    docs = []
    for i in range(n):
        c = M.code(i)
        docs += [doc("2008-08-08", "1Q", "2009-03-31", code=c, FNP=100, FNP2Q=50), doc("2008-11-10", "2Q", "2009-03-31", code=c, NP=50 + i - 60, FNP=100),
                 doc("2009-05-11", "FY", "2009-03-31", code=c, NP=100 + i - 60, NxFNp=100, NxFNp2Q=50),
                 doc("2009-11-10", "2Q", "2010-03-31", code=c, NP=50 + i - 60, FNP=100)]
    return docs + (last or [])


def test_jm12_ranks_a_surprise_among_those_of_the_past_year():
    n = 110
    w = world(surprises(n), n=n)
    for s in w.ends("2008-07"):
        M.known(w, s, cap=1e6)
    plan = E.plan(w, 12)
    assert bought(plan) == {"2009-11-11": list(range(88, 110))}                      # 上から 20% より内（88 番より上は 21 社 × 2 回 ÷ 220 ＝ 19%）
    g = plan.groups[0]
    assert g.e - g.b == 60 and g.pool[g.draw].tolist() == list(range(n))
    small = [d for d in surprises(n) if not (d["DiscDate"] == "2008-11-10" and d["Code"] > M.code(89))]
    w = world(small, n=n)
    for s in w.ends("2008-07"):
        M.known(w, s, cap=1e6)
    assert len(E.plan(w, 12).groups) == 1                                            # 200 件ちょうど
    w = world([d for d in small if not (d["DiscDate"] == "2008-11-10" and d["Code"] == M.code(89))], n=n)
    for s in w.ends("2008-07"):
        M.known(w, s, cap=1e6)
    assert E.plan(w, 12).groups == []                                                # 199 件


def test_jm12_does_not_rank_against_companies_that_were_not_eligible():
    n = 170                                                                          # 110〜169 は大きい会社で、上ぶれも大きい
    w = world(surprises(n), n=n, lists=M.lists_of(INDEX, [M.code(i) for i in range(n)], size=["TOPIX Small 1"] * 110 + ["TOPIX Mid400"] * 60))
    for s in w.ends("2008-07"):
        M.known(w, s, cap=1e6)
    assert bought(E.plan(w, 12)) == {"2009-11-11": list(range(88, 110))}


def test_jm12_uses_the_half_year_forecast_for_the_half_year_result():
    n = 110
    more = [told(5, "2009-10-01", "earn", FNP2Q=-200), told(109, "2009-10-01", "earn", FNP=500),       # 半年分だけ・通期だけの直し
            told(6, "2009-11-10", "earn", FNP2Q=-200, time="09:00:00")]                                # 同じ日の修正は、見ない
    w = world(surprises(n, more), n=n)
    for s in w.ends("2008-07"):
        M.known(w, s, cap=np.where(np.arange(n) == 108, 1e9, 1e6))
    got = bought(E.plan(w, 12))["2009-11-11"]
    assert 5 in got and 109 in got and 6 not in got and 108 not in got               # 108 は、時価総額が大きいので、割合では小さい


# --------------------------------------------------------------------------- JM-13・14
def test_jm13_waits_three_days_and_keeps_the_ones_that_rose_more():
    raw = M.flat(INDEX, CODES)
    r = row("2009-09-01")
    raw.iloc[r + 3:, 0], raw.iloc[r + 3:, 1], raw.iloc[r:, 2] = 1050.0, 1001.0, 1100.0
    raw.iloc[r + 4:, 3] = 1100.0
    docs = [year(i, NxFNp=100) for i in range(6)] + [told(i, "2009-09-01", "earn", FNP=105) for i in (0, 1, 2, 3)]
    docs += [told(4, "2009-09-01", "earn", FNP=104.9), told(5, "2009-09-01", FDivAnn=1)]
    plan = E.plan(world(docs, raw=raw), 13)
    g, = plan.groups
    assert bought(plan) == {f"{INDEX[r + 4]:%Y-%m-%d}": [0]} and g.e - g.b == 60     # 対象の平均は (5% ＋ 0.1%) ÷ 12 ＝ 0.4%
    assert g.pool[g.draw].tolist() == [0, 1, 2, 3, 4, 5]


def test_a_new_year_forecast_above_last_years_profit_is_not_a_raise():
    docs = [doc("2009-05-08", "FY", "2009-03-31", code=M.code(0), NP=100, NxFNp=200)]
    raw = M.flat(INDEX, CODES)
    raw.iloc[row("2009-05-13"):, 0] = 1100.0
    w = world(docs, raw=raw)
    assert E.plan(w, 13).groups == [] and E.plan(w, 14).groups == []


def test_jm14_wants_the_raise_from_a_company_that_was_cheap_last_month():
    docs = [year(i, NxFNp=100) for i in range(N)] + [told(i, "2009-09-01", "earn", FNP=110) for i in range(N)]
    w = world(docs)
    up = np.arange(N, dtype=float)
    M.known(w, w.last("2009-08"), cap=1e10, eq=up * 1e9, f_np=np.where(up == 11, np.nan, up * 1e8))
    M.known(w, row("2009-09-01"), cap=1e10, eq=-up * 1e9, f_np=-up * 1e8)            # 開示の月の数字は、見ない
    plan = E.plan(w, 14)
    g, = plan.groups
    assert bought(plan) == {"2009-09-02": [8, 9, 10]} and g.e - g.b == 60 and g.draw.all()    # 両方ある 11 社の 30%
    (label, other), = E.refs(w, 14, plan).items()
    assert "安さの上位 30%" in label and other.groups[0].pool.tolist() == [8, 9, 10]


def test_the_cheap_companies_of_the_reference_are_those_of_the_same_month_end():
    up = np.arange(N, dtype=float)
    def look(late):
        w = world([year(i, NxFNp=100) for i in range(N)] + [told(i, "2009-07-31", "earn", FNP=110, time="21:00:00" if i in late else "15:00:00") for i in range(N)])
        M.known(w, w.last("2009-07"), cap=1e10, eq=up * 1e9, f_np=up * 1e8)                       # 7 月の終わりは 9〜11 が安い・6 月の終わりは 0〜2 が安い
        M.known(w, w.last("2009-06"), cap=1e10, eq=-up * 1e9, f_np=-up * 1e8)
        plan = E.plan(w, 14)
        (_, other), = E.refs(w, 14, plan).items()
        return bought(plan), bought(other), [g.pool.tolist() for g in other.groups]
    assert look(range(N)) == ({"2009-08-03": [8, 9, 10, 11]}, {"2009-08-03": [8, 9, 10, 11]}, [[8, 9, 10, 11]])      # 20 時より後の開示は、8 月 1 日（土）のもの
    assert look(()) == ({"2009-08-03": [0, 1, 2, 3]}, {"2009-08-03": [0, 1, 2, 3]}, [[0, 1, 2, 3]])
    assert look((0, 11)) == ({"2009-08-03": [1, 2, 3, 11]}, {"2009-08-03": [1, 2, 3, 11]}, [[0, 1, 2, 3, 8, 9, 10, 11]])      # 両方あれば、どちらかで安かった会社の全部


def test_news_on_the_last_evening_of_the_data_buys_nothing():
    index = INDEX[INDEX <= "2009-09-30"]                                             # 20 時より後の開示は、10 月 1 日のもの。その営業日は、データに無い
    docs = [year(i, NxFNp=100) for i in range(N)] + [told(i, "2009-09-30", "earn", FNP=110, FDivAnn=30, time="21:00:00") for i in range(N)]
    docs += [doc("2009-09-30", "FY", "2009-07-31", code=M.code(i), NP=10, NxFNp=5, time="21:00:00") for i in range(3)]
    raw = M.flat(index, CODES)
    w = M.world_of(raw, raw, docs=docs)
    assert all(E.plan(w, n).groups == [] for n in (10, 11, 12, 13, 14))


# --------------------------------------------------------------------------- JM-34
def offer(n: int = N, start: int = 300, level: float = 1100.0):
    """0 番に買い取りが出て、start の日から level の近くに張り付く。"""
    raw = M.flat(INDEX, [M.code(i) for i in range(n)])
    raw.iloc[start:, 0] = level
    return raw


def test_jm34_finds_the_first_day_a_stock_is_stuck_ten_percent_higher():
    raw = offer()
    high, low = raw.to_numpy() * 1.005, raw.to_numpy() * 0.9951
    w = world(raw=raw, high=high, low=low)
    plan = E.plan(w, 34)
    g, = plan.groups
    assert (g.b, g.e) == (305, 335) and g.pool.tolist() == [0] and plan.form.cash and plan.form.slots == 0
    raw.iloc[281:300, 0] = 1060.0                                                    # くらべるのは、5 日の始まりの日の 20 営業日前（280）の値段
    assert [g.b for g in E.plan(world(raw=raw, high=high, low=low), 34).groups] == [305]
    raw, wide = offer(), low.copy()
    wide[302, 0] = 1100 * 1.005 / 1.0101                                             # 5 日の幅が 1% を超える間は、待つ
    g, = E.plan(world(raw=raw, high=high, low=wide), 34).groups
    assert g.b == 308
    assert E.plan(world(raw=offer(level=1099.0), high=high, low=low), 34).groups == []


def test_jm34_does_not_count_the_same_offer_twice():
    raw = offer()
    raw.iloc[330, 0] = 1000.0
    again = offer()
    again.iloc[330, 0], again.iloc[345:400, 0], again.iloc[400:, 0] = 1000.0, 1000.0, 1200.0
    assert [g.b for g in E.plan(world(raw=raw), 34).groups] == [305]                 # 途中で 1 日動いても、60 営業日のうちは 1 回
    assert [g.b for g in E.plan(world(raw=again), 34).groups] == [305, 405]


def test_jm34_waits_sixty_days_after_the_last_mark():
    def second(start):                                                               # 1 つ目の印の条件を満たすのは、304〜323
        raw = offer()
        raw.iloc[start:, 0] = 1300.0
        return [g.b for g in E.plan(world(raw=raw), 34).groups]
    assert second(379) == [305] and second(380) == [305, 385]                        # 383 の前の 60 営業日には 323 が入る・384 の前には入らない


def test_jm34_needs_trading_every_day_and_enough_of_it():
    value = pd.DataFrame(1e9, index=INDEX, columns=CODES)
    value.iloc[299:310, 0] = [1e9, 2.9e7, 2.9e7, 2.9e7, 3e7, 3e7, 3e7, 3e7, 0, 3e7, 3e7]
    plan = E.plan(world(raw=offer(), value=value), 34)
    assert [g.b for g in plan.groups] == [306]                                       # 5 日のまん中が 3,000 万円に届いた日
    value.iloc[302:310, 0] = 0
    assert [g.b for g in E.plan(world(raw=offer(), value=value), 34).groups] == [315]


def test_jm34_ends_when_the_company_leaves_and_tells_how_many_left():
    raw = offer(level=1101.0)
    raw.iloc[320:, 0] = np.nan
    w = world(raw=raw)
    plan = E.plan(w, 34)
    g, = plan.groups
    assert g.exits.tolist() == [320] and total(plan, "印の後の 120 営業日のうちに、上場をやめた") == [1, 1]
    assert total(plan, "持っている 30 営業日のうちに、上場をやめた") == [1, 1]
    for gone, inside in ((334, 1), (335, 0)):                                        # 買う日 305・売る日 335
        raw = offer(level=1101.0)
        raw.iloc[gone:, 0] = np.nan
        plan = E.plan(world(raw=raw), 34)
        assert total(plan, "持っている 30 営業日のうちに、上場をやめた") == [inside, 1] and total(plan, "印の後の 120 営業日のうちに、上場をやめた") == [1, 1]
    late = offer(start=len(INDEX) - 60)
    assert "印の後の 120 営業日のうちに、上場をやめた" not in E.plan(world(raw=late), 34).notes.got
    unfinished = E.plan(world(raw=offer(start=len(INDEX) - 20)), 34)                 # 30 営業日が、まだ終わっていない
    assert len(unfinished.groups) == 1 and "持っている 30 営業日のうちに、上場をやめた" not in unfinished.notes.got
    other, = E.refs(w, 34, plan).values()
    assert not other.form.cash and other.groups[0].pool.tolist() == list(range(N)) and other.groups[0].base.all()


# --------------------------------------------------------------------------- JM-36
def test_jm36_holds_the_companies_that_moved_up_for_one_month():
    def edit(day, df):
        if day < pd.Timestamp("2009-06-30"):
            df.loc[[0, 1, 2], "market"] = ["0102", "0106", "0103"]                   # 0103 は、大証・名証など（見ない）
        if day < pd.Timestamp("2008-06-30"):
            df.loc[3, "market"] = "0102"
        df.loc[[4, 5], "market"] = ["0102", "0104"]
        return df
    plan = E.plan(world(lists=M.lists_of(INDEX, CODES, edit=edit)), 36)
    assert bought(plan) == {"2009-07-01": [0, 1]}                                    # 2008-06 の終わりは、数え始める前
    g, = plan.groups
    assert INDEX[g.e] == pd.Timestamp("2009-08-03") and g.pool.tolist() == list(range(N)) and g.pool[g.draw].tolist() == [4, 5]
    assert (str(plan.form.first), str(plan.form.last)) == ("2008-08", "2022-03")     # 最初に移った会社が後の月でも、数えるのは 2008-08 から
