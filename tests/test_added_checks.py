"""計算の前の点検と、止める線（docs/jquants_added.md 5 章）の試験。作ったデータだけを使う。"""

from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import book as B
from cfdbot.added import bundle as U
from cfdbot.added import checks as K
from cfdbot.added import checks_extra as KE
from cfdbot.added import company as C
from cfdbot.added import funds as F
from cfdbot.added import ready as A
from cfdbot.added.judge import NAMES
from cfdbot.added.picks import Plan
from cfdbot.added.prices import GAP
from cfdbot.added.world import ALL
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2012-06-01", "2014-12-30")


def market(index=INDEX, **change) -> dict:
    parts = M.lively(index, n=80, seed=3)
    shares = np.cumprod(1 / parts["factor"].to_numpy(), axis=0) * parts["docs"].attrs["shares"]
    return parts | {"cap": parts["raw"].to_numpy() * shares} | change


@pytest.fixture(scope="module")
def r():
    got = M.ready_of(**market())
    got.paid = got.own[["code", "ex_date", "amount"]].copy()
    return got


def year(index, y: int) -> np.ndarray:
    return index.year == y


# --------------------------------------------------------------------------- 埋まっている割合
def test_the_share_of_filled_figures_is_counted_by_year_and_a_low_year_stops(r):
    t = K.filled(r.w)
    assert t.index.tolist() == [2012, 2013, 2014] and (t["決算短信"] > 50).all() and t.loc[2013, "純資産"] == 1 and t.loc[2013, "株の数"] == 1
    assert 0.9 < t.loc[2013, "予想の純利益"] < 1 and t.loc[2013, "営業の現金の流れ"] == 1 and t.loc[2013, "半年分の予想"] > 0.9
    out = K.Found()
    K.say_filled(r.w, out)
    assert not out.stops and any("純資産" in x for x in out.lines)
    parts = market()
    docs = parts["docs"]
    hole = docs["DiscDate"].str.startswith("2013") & docs["DocType"].str.contains("FinancialStatements") & (np.arange(len(docs)) % 8 == 0)
    docs.loc[hole, "ShOutFY"] = np.nan                                                # 8 つに 1 つ、株の数が空
    out = K.Found()
    K.say_filled(M.world_of(**{k: v for k, v in parts.items() if k != "cap"} | {"docs": docs}), out)
    assert [n for n, _ in out.stops] == [K.NEED_SHARES] and "2013" in out.stops[0][1] and "株の数" in out.stops[0][1]
    assert set(K.NEED_SHARES) == {*range(1, 10), 12, 14, 18, 20, 26, 33, 38, 39}


def test_a_year_without_any_result_document_waits_for_the_commander():
    parts = market()
    docs = parts["docs"].copy()
    docs.loc[docs["DiscDate"].str.startswith("2013"), "DocType"] = "知らない書類"
    w, out = M.world_of(**{k: v for k, v in parts.items() if k != "cap"} | {"docs": docs}), K.Found()
    K.say_filled(w, out)
    assert K.filled(w)["決算短信"].loc[2013] == 0 and any(x.startswith("- 決算短信の数（訂正も入れて）: 2012 ") and "・2013 0・2014 " in x for x in out.lines)
    assert [n for n, _ in out.stops] == [K.NEED_DIVIDENDS] and "1 件も無い年がある: 2013" in out.stops[0][1]      # 配当の表も、決算短信から作る


def test_a_year_without_any_target_company_waits_for_the_commander():
    parts = {k: v for k, v in market().items() if k != "cap"}
    w, out = M.world_of(**parts), K.Found()
    K.say_targets(w, out)
    assert not out.stops and out.lines[0].startswith("- 対象の会社（大きい会社も）の数（月の終わりの平均）: 2012 ")      # 始めの 60 営業日は、まだ選べないので、数えない
    value = parts["value"].copy()
    value.loc["2012-10-01":"2014-03-31"] = 0
    w, out = M.world_of(**parts | {"value": value}), K.Found()
    K.say_targets(w, out)
    assert [n for n, _ in out.stops] == [K.NEED_DIVIDENDS] and "1 社もいない年がある: 2013" in out.stops[0][1] and "・2013 0・" in out.lines[0]
    short, out = M.world_of(**{k: v[:40] if k != "docs" and k != "lists" else v for k, v in parts.items()}), K.Found()
    K.say_targets(short, out)
    assert not out.stops                                                              # 60 営業日に満たないデータでは、見る月が無い


# --------------------------------------------------------------------------- 時価総額の見くらべ
def test_our_market_value_is_compared_with_the_given_one_every_month_end(r):
    t = K.caps(r)
    assert t.index.tolist() == [2012, 2013, 2014] and (t["both"] > 300).all() and (t["near"] / t["both"] > 0.97).all()
    out = K.Found()
    K.say_caps(r, out)
    assert not out.stops


def test_a_year_with_too_many_different_market_values_stops_the_numbers_that_use_them():
    parts = market()
    cap = parts["cap"].copy()
    cap[np.ix_(year(INDEX, 2013), np.arange(80) % 10 == 0)] *= 1.5
    r, out = M.ready_of(**parts | {"cap": cap}), K.Found()
    K.say_caps(r, out)
    assert [n for n, _ in out.stops] == [K.NEED_CAP] and "2013" in out.stops[0][1] and "2014" not in out.stops[0][1]
    t = K.caps(r)
    assert t.loc[2012, "far"] == 0 and t.loc[2013, "far"] > 50                        # 3 分の 1 のちがいは、「3 割より大きくちがう」
    line, = [x for x in out.lines if "合わない分の内わけ" in x]                        # 8 社だけの、ずっと続くちがい（自分で作ったほうが小さい）
    off = t["both"] - t["near"]
    assert re.search(r"・2013 0／(\d+)／8・2014 ", line)[1] == str(off[2013]) and off[2013] > 80 and line.startswith("- 合わない分の内わけ（自分で作ったほうが、大きい／小さい／会社の数。会社 × 月）: 2012 ")
    assert set(K.NEED_CAP) == {1, 2, 4, 5, 6, 9, 12, 14, 18, 20, 38, 39}


def test_the_companies_with_a_split_in_the_last_year_are_compared_apart():
    parts = market()
    row, j = np.argwhere((parts["factor"].to_numpy() != 1) & year(INDEX, 2013)[:, None])[0]
    cap = parts["cap"].copy()
    cap[row:, j] *= 2                                                                 # 分割のあった 1 社だけ、分割の後の時価総額が合わない
    r, out = M.ready_of(**parts | {"cap": cap}), K.Found()
    K.say_caps(r, out)
    line, = [x for x in out.lines if x.startswith("- そのうち、前の 1 年に分割・併合のあった会社だけで見た、1 割の内で合う割合／数: 2012 ")]
    t = K.caps(r)
    assert not out.stops and (t["near"] / t["both"] > 0.95).all() and t.loc[2013, "cut_near"] / t.loc[2013, "cut_both"] < 0.95
    assert f"2013 {t.loc[2013, 'cut_near'] / t.loc[2013, 'cut_both']:.1%}／{t.loc[2013, 'cut_both']}" in line


def test_only_comparable_companies_count_among_the_split_ones():
    ours, given, cut = np.array([1.0, 2.0, np.nan, 1.0]), np.ones(4), np.array([True, True, True, False])
    t = K._compared([(2013, np.ones(4, dtype=bool), ours, given, cut)])
    assert t.loc[2013, ["both", "near", "cut_both", "cut_near"]].tolist() == [3, 2, 2, 1]


def test_a_split_marks_the_company_for_one_year():
    days = pd.bdate_range("2012-01-02", "2014-06-30")
    raw = M.flat(days, [M.code(0), M.code(1)])
    factor = raw * 0 + 1
    factor.iloc[100, 0] = 0.5
    w = M.world_of(raw, raw, factor=factor)
    assert [K._cut(w, s).tolist() for s in (99, 100, 344, 345)] == [[False, False], [True, False], [True, False], [False, False]]


def test_the_middle_ratio_shows_the_unit_of_the_given_market_value():
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2013)] /= 1e6                                                     # 2013 年だけ、百万円
    out = K.Found()
    K.say_caps(M.ready_of(**parts | {"cap": cap}), out)
    line, = [x for x in out.lines if "日足のものと 1 割の内で合う割合" in x]
    assert "・2013 0%（まん中の比 1,000,000）・2014 " in line and line.count("（まん中の比 1）") == 2 and [n for n, _ in out.stops] == [K.NEED_CAP]


def test_a_year_without_the_given_market_value_cannot_be_compared():
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2014)] = np.nan
    out = K.Found()
    K.say_caps(M.ready_of(**parts | {"cap": cap}), out)
    assert [n for n, _ in out.stops] == [K.NEED_CAP] and "見くらべられない" in out.stops[0][1] and "2014" in out.stops[0][1]


def half_yearly(r, scale: float = 1.0, only=("2014-06", "2014-12")) -> pd.DataFrame:
    """割安さの指標の表（6 月と 12 月の最後の取引日。時価総額は、自分の株を引いた数で、百万円）。"""
    w, rows = r.w, []
    for m in only:
        s = w.last(m)
        cap = w.company.as_of(s).v["cap"]
        rows += [{"Date": f"{w.index[s]:%Y-%m-%d}", "Code": c, "MktCap": x / 1e6 * scale} for c, x in zip(w.codes, cap, strict=True) if np.isfinite(x)]
    return pd.DataFrame(rows)


@pytest.mark.parametrize(("scale", "stopped", "middle"), [(1.05, False, "0.952"), (1.2, True, "0.833"), (1e-6, True, "1,000,000")])
def test_a_year_without_the_given_market_value_is_compared_with_the_half_yearly_table(scale, stopped, middle):
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2014)] = np.nan
    r, out = M.ready_of(**parts | {"cap": cap}), K.Found()
    r.w.more = M.more(valuation=half_yearly(r, scale, ("2013-06", "2013-12", "2014-06", "2014-12")))
    K.say_caps(r, out)
    there, line = [x for x in out.lines if "割安さの指標" in x]                       # 2013 年は、日足に時価総額があるので、止める線は当てない（見くらべた数だけ出す）
    assert there.startswith("- 日足に時価総額のある年") and "止める線は無い" in there and f"2013 {'100%' if scale == 1.05 else '0%'}（まん中の比 {middle}）" in there and "2014" not in there
    assert "日足に時価総額の無い年" in line and "2014" in line and "2013" not in line and f"まん中の比 {middle}" in line
    for head in ("- 3 割より大きくちがう数（会社 × 半年）: ", "- 合わない分の内わけ（自分で作ったほうが、大きい／小さい／会社の数。会社 × 半年）: "):
        assert [x[len(head):][:4] for x in out.lines if x.startswith(head)] == ["2013", "2014"]       # 内わけは、どちらの年にも出す（契約の前の点検では、日足に時価総額がある年しか無い）
    assert [n for n, _ in out.stops] == ([K.NEED_CAP] if stopped else []) and (not stopped or "割安さの指標" in out.stops[0][1])


def test_the_half_yearly_table_must_cover_half_of_the_companies_and_an_odd_one_does_not_move_the_middle():
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2014)] = np.nan
    r = M.ready_of(**parts | {"cap": cap})
    table, on = half_yearly(r, only=("2014-06",)), r.w.codes[r.w.target(r.w.last("2014-06") + 1, ALL)]
    table = table[table["Code"].isin(on)].reset_index(drop=True)
    table.loc[0, "MktCap"] /= 1000                                                    # 1 社だけ、けたの違う値
    for kept, stopped in (((len(on) + 1) // 2, False), ((len(on) + 1) // 2 - 1, True)):
        out, r.w.more = K.Found(), M.more(valuation=table.iloc[:kept])
        r.w._made.clear()
        K.say_caps(r, out)
        assert ["見くらべられない" in why and "もう取ってある" in why and "--fetch" not in why for _, why in out.stops] == [True] * stopped
        assert any("無い年" in x and "（まん中の比 1）" in x for x in out.lines) != stopped
        thin = [x for x in out.lines if "対象の会社の半分に付いていない年" in x]
        assert len(thin) == stopped and (not stopped or f": 2014 {kept}／{len(on)}・" in thin[0] and "（まん中の比 1）" in thin[0])


def test_the_mismatches_with_the_half_yearly_table_are_broken_down_too():
    parts = market()
    r, out = M.ready_of(**parts | {"cap": np.full_like(parts["cap"], np.nan)}), K.Found()
    table = half_yearly(r, only=("2013-06", "2013-12", "2014-06", "2014-12"))
    odd = table["Date"].str.startswith("2014") & table["Code"].isin(sorted(table["Code"].unique())[:12])
    r.w.more = M.more(valuation=table.assign(MktCap=table["MktCap"] * np.where(odd, 2.0, 1.0)))
    K.say_caps(r, out)
    t = K.valued(r)
    far, parted = ([x for x in out.lines if x.startswith(head)] for head in ("- 3 割より大きくちがう数（会社 × 半年）: ", "- 合わない分の内わけ（自分で作ったほうが、大きい／小さい／会社の数。会社 × 半年）: "))
    assert t.loc[2014, "less"] > 5 and t.loc[2014, "more"] == 0 and any("割安さの指標と 1 割の内で合う割合が" in why for _, why in out.stops)
    assert len(far) == len(parted) == 1 and far[0].endswith(f"2013 0・2014 {t.loc[2014, 'far']}") and parted[0].endswith(f"2013 0／0／0・2014 0／{t.loc[2014, 'less']}／{t.loc[2014, 'firms']}")


def test_a_day_of_the_half_yearly_table_that_is_not_fetched_yet_stops_and_is_not_called_useless_to_fetch(whole):
    r = whole[0]
    kept = r.gaps
    try:
        r.gaps = {"valuation": "割安さの指標の、まだ取っていない日が 1 ある"}
        out, _ = K.check(r, (3, 16, 20))
    finally:
        r.gaps = kept
    assert out.of(20)[0] == "割安さの指標の、まだ取っていない日が 1 ある（./cfd jquants added --fetch）" and not any("割安さの指標の、まだ" in x for n in (3, 16) for x in out.of(n))
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2013)] = np.nan
    r = M.ready_of(**parts | {"cap": cap})
    empty, none = half_yearly(r, only=("2013-06",)).assign(MktCap=np.nan), half_yearly(r, only=("2014-06",))      # 2013 年の行が、空・1 行も無い
    for gap, words, never in (("", "もう取ってあるが、", "--fetch"), ("割安さの指標の、まだ取っていない日が 1 ある", "まだ取っていない日がある。./cfd jquants added --fetch で取ってから、もう一度", "増えない")):
        for table in (empty, none):
            r.gaps, r.w.more, out = {"valuation": gap}, M.more(valuation=table), K.Found()
            r.w._made.clear()
            K.say_caps(r, out)
            ((_, why),) = out.stops
            assert "見くらべられない年がある: 2013（" in why and words in why and never not in why


def test_a_year_whose_comparison_days_have_not_come_yet_is_only_mentioned():
    for until, stopped in (("2015-02-27", False), ("2015-07-31", True)):              # 2015 年は、日足に時価総額が無い。6 月の終わりが、まだ来ていない・もう来た
        index = pd.bdate_range("2012-06-01", until)
        parts = market(index)
        parts["cap"][year(index, 2015)] = np.nan
        out = K.Found()
        K.say_caps(M.ready_of(**parts), out)
        assert ["2015" in why for _, why in out.stops] == [True] * stopped
        assert [x for x in out.lines if "まだ来ていない" in x] == ["- 時価総額を見くらべる日（6 月と 12 月の終わり）が、データにまだ来ていない年: 2015"] * (not stopped)


# --------------------------------------------------------------------------- 財産と予想の金額の、単位の確かめ
def test_the_unit_of_the_figures_is_seen_from_the_middle_company_and_a_wrong_one_stops(r):
    t, out = K.amounts(r.w), K.Found()
    K.say_amounts(r.w, out)
    line, = out.lines
    assert not out.stops and t.index.tolist() == [2013, 2014] and t.notna().all().all() and line.startswith("- 6 月の終わりの、まん中の会社の数字（単位の確かめ。純資産 ÷ 時価総額／負債 ÷ 時価総額／")
    s = r.w.ends("2013-06", "2013-06")[0]
    on, v = r.w.target(s + 1, ALL), r.w.company.as_of(s).v
    assert t.loc[2013, "純資産 ÷ 時価総額"] == np.nanmedian((v["eq"] / v["cap"])[on]) and f": 2013 {t.loc[2013, '純資産 ÷ 時価総額']:.3g}／" in line
    big = v["eq"] / v["cap"] > np.nanmedian(v["eq"] / v["cap"])
    few = M.ready_of(**market(value=np.where(big, 0.0, 1e9) * np.ones((len(INDEX), 1)))).w                          # 比の大きい半分は、売り買いが無くて、対象にいない
    assert K.amounts(few).loc[2013, "純資産 ÷ 時価総額"] < 0.9 * t.loc[2013, "純資産 ÷ 時価総額"]
    parts = market()
    money = [c for c in ("TA", "Eq", "FNP", "NxFNp") if c in parts["docs"]]
    late = parts["docs"]["DiscDate"].str.startswith("2014")
    parts["docs"].loc[late, money] = parts["docs"].loc[late, money].apply(pd.to_numeric, errors="coerce") / 1e6      # 2014 年だけ、百万円
    out = K.Found()
    K.say_amounts(M.world_of(**{k: v for k, v in parts.items() if k != "cap"}), out)
    assert [n for n, _ in out.stops] == [K.NEED_CAP] and "2014" in out.stops[0][1] and "2013" not in out.stops[0][1]


# --------------------------------------------------------------------------- 予想の読み方
def test_the_revisions_are_counted_by_the_kind_of_period_and_by_what_they_say():
    fix = lambda day, kind="FY", code=M.code(0), **values: doc(day, "earn", "2014-03-31", code=code, CurPerType=kind, **values)
    docs = [doc("2013-05-10", "FY", "2013-03-31", code=M.code(0), NxFNp=100), doc("2013-05-10", "FY", "2013-03-31", code=M.code(1), style="_NonConsolidated_JP", NxFNp=100),
            fix("2013-06-03", FNP=110), fix("2013-06-04", FNP=120, FNP2Q=50), fix("2013-06-05", FOP=9, FNP2Q=55), fix("2013-06-06", "2Q", FNP2Q=60), fix("2013-06-07", "2Q", FDivAnn=5),
            fix("2013-06-10", "1Q", FNP=20), fix("2013-06-11", "", FNP=130), fix("2013-06-12", FNP=132),                  # 132 は、130 より 5% に満たない引き上げ
            fix("2013-07-01", code=M.code(1), FNP=105), fix("2013-07-02", code=M.code(1), FNCNP=104), fix("2013-07-03", code=M.code(1), FNCNP=104),
            fix("2014-01-06", code=M.code(1), FNP=103, FNCNP=103)]
    before = [doc("2012-05-10", "FY", "2012-03-31", code=M.code(2), NxFNp=100), doc("2012-06-01", "earn", "2013-03-31", code=M.code(2), CurPerType="FY", FNP=150)]      # 日足の始まりより前の開示は、数えない
    days = pd.bdate_range("2013-01-01", "2014-06-30")
    x, out = M.flat(days, [M.code(0), M.code(1), M.code(2)]), K.Found()
    K.say_revisions(M.world_of(x, x, docs=docs + before), out)
    kinds, halfway, columns, changes = out.lines
    assert halfway == "- 第 2 四半期の種類の修正のうち、通期の純利益があり、半年分の欄が全部空のもの: 0"
    assert kinds == ("- 業績予想の修正の中身（期の種類ごと。通期の純利益がある／通期のほかの数字だけ／半年分だけ／利益の予想が無い）: 空 1／0／0／0・1Q 1／0／0／0・2Q 0／0／1／1・FY 7／1／0／0")
    assert columns == "- 単体の会社の業績予想の修正の、数字のある欄（連結の欄だけ／単体の欄だけ／両方）: 2013 1／2／0・2014 0／0／1"
    assert changes.startswith("- 純利益の予想の変化率を出せた開示と、そのうち 5% 以上の引き上げ: 本決算 2／0・期の途中の短信 0／0・業績予想の修正 5／3")      # 110・120・130 と、5% に満たない 132・変わらない 104（連結と単体は、くらべない）


def test_half_year_figures_written_as_the_forecast_of_the_year_can_be_seen():
    """第 2 四半期の種類の修正に、半年分の数字を通期の欄に書いたものが混じっていれば、大きな引き下げが多くなる。"""
    fix = lambda i, day, kind="2Q", **values: doc(day, "earn", "2014-03-31", code=M.code(i), CurPerType=kind, **values)
    docs = [doc("2013-05-10", "FY", "2013-03-31", code=M.code(i), NxFNp=100) for i in range(8)]
    docs += [fix(0, "2013-10-01", FNP=50), fix(1, "2013-10-01", FNP=70), fix(2, "2013-10-01", FNP=71), fix(3, "2013-10-01", FNP=110)]       # 半年分の欄が空の 4 件のうち、3 割以上の引き下げは 2 件
    docs += [fix(4, "2013-10-01", FNP=40, FNP2Q=20), fix(5, "2013-10-01", "FY", FNP=30), fix(6, "2013-10-01", "FY", FNP=90), fix(7, "2013-10-01", "FY", FNP=120)]
    days = pd.bdate_range("2013-01-01", "2014-06-30")
    x, out = M.flat(days, [M.code(i) for i in range(8)]), K.Found()
    K.say_revisions(M.world_of(x, x, docs=docs), out)
    assert out.lines[1] == ("- 第 2 四半期の種類の修正のうち、通期の純利益があり、半年分の欄が全部空のもの: 4・3 割以上の引き下げの割合 50.0%（ほかの修正は 50.0%。"
                            "半年分の数字を、通期の欄に書いたものが混じっていれば、ずっと高くなる）")
    assert not out.stops



def test_a_year_in_neither_table_still_waits_and_says_what_to_fetch():
    parts = market()
    r, out = M.ready_of(**parts | {"cap": np.full_like(parts["cap"], np.nan)}), K.Found()
    r.w.more = M.more(valuation=half_yearly(r))
    K.say_caps(r, out)
    assert [n for n, _ in out.stops] == [K.NEED_CAP] and "2012・2013" in out.stops[0][1] and "2014" not in out.stops[0][1] and "--fetch" in out.stops[0][1] and "もう取ってある" not in out.stops[0][1]


def test_rows_of_only_one_of_the_two_days_count_as_fetched():
    parts = market()
    cap = parts["cap"].copy()
    cap[year(INDEX, 2013)] = np.nan
    r, out = M.ready_of(**parts | {"cap": cap}), K.Found()
    r.w.more = M.more(valuation=half_yearly(r, only=("2013-06",)).assign(MktCap=np.nan))      # 6 月の分は、取ってあるが、時価総額が空。12 月の分は、無い
    K.say_caps(r, out)
    (_, why), = out.stops
    assert "2013" in why and "もう取ってある" in why and "--fetch" not in why


def test_the_marks_of_the_daily_limits_are_counted_by_year():
    days = pd.bdate_range("2012-10-01", "2013-12-31")
    raw = M.flat(days, [M.code(0), M.code(1)])
    raw.iloc[:, 1] = 500.0
    up, down, high, low, i = np.zeros(raw.shape), np.zeros(raw.shape), raw.to_numpy().copy(), raw.to_numpy().copy(), days.searchsorted(pd.Timestamp("2013-01-01"))
    up[i, 0] = up[i + 1, 0] = up[i + 2, 0] = down[i + 3, 1] = 1
    high[i + 1, 0], low[i + 2, 0] = 1100, 900                                         # 当たっただけで、張り付いてはいない日
    high[i + 5, 1] = low[i + 6, 1] = np.nan                                           # 高値か安値の無い日
    raw.iloc[i + 7, 1] = high[i + 7, 1] = np.nan                                      # 値段の無い日は、数えない
    up[i + 7, 1] = 1
    out = K.Found()
    K.say_limits(M.ready_of(raw, raw, high=high, low=low, up=up, down=down), out)
    line, none = out.lines
    head = "- 値幅の上限の印（そのうち、朝から引けまで張り付いていて、買えなかったとみなす）／下限の印（同じく、売れなかったとみなす）／始値のある日のうち、高値か安値の無い割合: "
    assert not out.stops and line == head + f"2012 0（0）／0（0）／0%・2013 3（1）／1（1）／{2 / (2 * year(days, 2013).sum() - 1):.2%}"
    assert none == "- 値幅の印が 1 つも無い年（張り付いていた日も、買えた・売れたことになる）: 2012"



# --------------------------------------------------------------------------- 配当の見くらべ
def test_the_dividends_are_also_compared_with_the_table_of_large_companies_from_yahoo():
    r = M.ready_of(**market())
    own, last = r.own, len(r.w.index) - 1
    mine = own[own["code"].isin(r.w.codes[:40])].reset_index(drop=True)               # 手元の表には、大きい会社しか無い
    j, row = r.w.codes.get_indexer(mine["code"]), r.w.index.searchsorted(mine["ex_date"])
    later = r.w.company.splits.between(j, row - 1, np.full(len(j), last))[0]
    assert (later != 1).any()
    good = mine.assign(amount=mine["amount"] / later)                                 # Yahoo の額は、後の分割で直してある
    lines = {}
    for name, table in {"same": good, "raw": mine, "half": good.assign(amount=good["amount"].where(good.index % 2 == 0, good["amount"] / 3)),
                        "more": good.assign(amount=good["amount"].where(good.index % 2 == 0, good["amount"] * 3)), "less": good.iloc[::2],
                        "other": good.assign(amount=good["amount"] * 1.3), "short": good[good["ex_date"] < "2014-01-01"]}.items():
        out, r.yahoo = K.Found(), table
        K.say_yahoo(r, out)
        assert not out.stops                                                          # 見るだけ。止める線は無い
        lines[name] = [{int(y): x for y, x in re.findall(r"(\d{4}) ([^・]+)", text.split("）: ")[-1])} for text in out.lines]
        assert out.lines[0].startswith(f"- 手元の Yahoo の配当（大きい会社 {table['code'].nunique()} 社。") and "見るだけ" in out.lines[0]
    share, why = lines["same"]
    assert set(share) == {2012, 2013, 2014} and all(x.startswith("100%／") for x in share.values()) and set(why.values()) == {"0（0）／0／0"}
    seen = {y: int(x.split("／")[1]) for y, x in share.items()}
    assert sum(seen.values()) == len(mine[(row >= 1) & on_target(r.w, j, row)])
    assert any(not x.startswith("100%") for x in lines["raw"][0].values())            # 分割を戻さなければ、合わない
    for y, n in seen.items():
        for name in ("half", "more"):
            differ, clean = map(int, re.match(r"(\d+)（(\d+)）／0／0", lines[name][1][y]).groups())
            assert differ == clean and 0.3 * n < differ < 0.7 * n                     # ちょうど 3 倍のちがいは、データの終わりより後の分割・併合かもしれない
        assert re.match(r"(\d+)（0）／0／0", lines["other"][1][y])[1] == str(n)
        only = int(re.match(r"0（0）／(\d+)／0", lines["less"][1][y])[1])
        assert 0.3 * n < only < 0.7 * n
    assert set(lines["short"][0]) == {2012, 2013} and set(lines["short"][1].values()) == {"0（0）／0／0"}      # 手元の表の終わりより後の配当は、くらべない


def test_a_split_on_the_day_the_dividend_comes_off_is_undone_too():
    parts = market()
    f = parts["factor"].to_numpy()
    r = M.ready_of(**parts)
    i, j = next((i, j) for i, j in zip(*np.nonzero(f != 1)) if i > 130 and r.w.target(int(i), ALL)[j] and (f[i + 1:, j] == 1).all())
    one = lambda amount: pd.DataFrame({"code": [r.w.codes[j]], "ex_date": [INDEX[i]], "amount": [amount]})
    r.own, r.yahoo, out = one(30.0), one(30.0 * f[i, j]), K.Found()                   # 自分の表は、分割の前の 1 株の額・Yahoo は、分割の後の 1 株の額
    K.say_yahoo(r, out)
    assert out.lines[0].endswith(f": {INDEX[i].year} 100%／1")


def test_a_table_of_yahoo_without_any_company_of_ours_is_not_compared(r):
    kept = r.yahoo
    try:
        r.yahoo, out = pd.DataFrame({"code": ["99990"], "ex_date": [pd.Timestamp("2014-03-27")], "amount": [10.0]}), K.Found()
        K.say_yahoo(r, out)
    finally:
        r.yahoo = kept
    line, = out.lines
    assert not out.stops and "くらべられる会社が無い" in line


def on_target(w, j, row) -> np.ndarray:
    return np.array([w.target(int(b), ALL)[k] for k, b in zip(j, row, strict=True)])


def test_without_the_table_of_yahoo_one_line_says_so(r):
    kept = r.yahoo
    try:
        r.yahoo, out = None, K.Found()
        K.say_yahoo(r, out)
    finally:
        r.yahoo = kept
    assert out.lines == ["- 手元の Yahoo の配当の表（data/stocks/jp_div.csv）が無いか、くらべられる会社が無いので、そちらとの見くらべは、していない"] and not out.stops


def test_a_year_without_any_dividend_is_shown_as_zero(r):
    kept = r.own
    try:
        r.own, out = kept[kept["ex_date"].dt.year != 2013], K.Found()
        K.say_dividends(r, out)
    finally:
        r.own = kept
    line, = [x for x in out.lines if "行の数" in x]
    n = dict(x.split() for x in line.split(": ")[1].split("・"))
    assert list(n) == [str(y) for y in sorted(set(r.w.index.year))] and n["2013"] == "0" and n["2014"] != "0"     # 丸ごと抜けた年に、気づけるように


def test_the_dividends_match_when_both_tables_agree(r):
    t = K.matched(r)
    assert t.index.tolist() == [2013, 2014] and (t["all"] > 30).all() and (t["same"] == t["all"]).all()     # 2013-02 より前は、くらべない
    out = K.Found()
    K.say_dividends(r, out)
    assert not out.stops


@pytest.mark.parametrize(("edit", "same"), [
    (lambda x: x.assign(ex_date=x["ex_date"] + pd.offsets.BDay(4)), True), (lambda x: x.assign(ex_date=x["ex_date"] + pd.offsets.BDay(8)), False),
    (lambda x: x.assign(amount=x["amount"] * 1.015), True), (lambda x: x.assign(amount=x["amount"] * 1.05), False), (lambda x: x.iloc[::5], False)],
    ids=["4 営業日のずれは、同じ配当", "8 営業日のずれは、別の配当", "1.5% のちがい", "5% のちがい", "片方の表にしか無い"])
def test_near_days_and_near_amounts_count_as_the_same_dividend(r, edit, same):
    kept = r.paid
    try:
        r.paid = edit(kept)
        t, out = K.matched(r), K.Found()
        K.say_dividends(r, out)
    finally:
        r.paid = kept
    share = t["same"] / t["all"]
    assert (share > 0.95).all() if same else (share < 0.5).all()
    assert [n for n, _ in out.stops] == ([] if same else [K.NEED_DIVIDENDS])
    assert set(K.NEED_DIVIDENDS) == set(range(1, 41)) - {25, 29, 37}


def test_a_dividend_only_in_the_paid_table_and_a_single_bad_year_both_count(r):
    kept = r.own, r.paid
    try:
        r.own = kept[0].iloc[::5]                                                     # 自分の表に、5 件に 1 件しか無い
        t = K.matched(r)
        assert (t["given"] > t["same"] * 2).all() and (t["same"] / t["all"] < 0.4).all()
        r.own, r.paid = kept[0], kept[1][kept[1]["ex_date"].dt.year != 2014]
        out = K.Found()
        K.say_dividends(r, out)
    finally:
        r.own, r.paid = kept
    assert [n for n, _ in out.stops] == [K.NEED_DIVIDENDS] and "2014" in out.stops[0][1] and "2013" not in out.stops[0][1]


def test_a_year_that_only_one_table_has_is_not_left_out(r):
    kept = r.own, r.paid
    try:
        r.own = kept[0][kept[0]["ex_date"].dt.year != 2014]
        only_paid = K.matched(r)
        r.own, r.paid = kept[0], kept[1][kept[1]["ex_date"].dt.year != 2014]
        only_own = K.matched(r)
    finally:
        r.own, r.paid = kept
    for t, side in ((only_paid, "given"), (only_own, "ours")):
        assert t.index.tolist() == [2013, 2014] and t.loc[2014, side] == t.loc[2014, "all"] > 30 and t.loc[2014, "same"] == 0 and t.loc[2013, "same"] == t.loc[2013, "all"]


def test_companies_that_no_test_can_buy_are_not_compared():
    parts = market()
    quiet = np.arange(80) < 16                                                        # 売り買いが少なすぎて、どの検証の対象にもならない会社
    value, cap = parts["value"].to_numpy().copy(), parts["cap"].copy()
    value[:, quiet], cap[:, quiet] = 1000, cap[:, quiet] * 5
    r = M.ready_of(**parts | {"value": value, "cap": cap})
    r.paid = r.own[~r.own["code"].isin(r.w.codes[quiet])].reset_index(drop=True)
    out = K.Found()
    K.say_caps(r, out)
    K.say_dividends(r, out)
    assert not out.stops and (K.caps(r)["far"] == 0).all() and (K.matched(r)["ours"] == 0).all()


def test_the_dividend_of_the_year_is_compared_with_the_sum_of_its_quarters():
    fy = lambda day, end, code=0, **values: doc(day, "FY", end, code=M.code(code), **values)
    docs = [fy("2013-05-10", "2013-03-31", DivAnn=20, Div2Q=10, DivFY=10), fy("2013-05-10", "2013-03-31", 1, DivAnn=20, Div2Q="", DivFY=20), fy("2013-05-10", "2013-03-31", 2, DivAnn=20, Div2Q=10, DivFY=15),
            fy("2013-05-10", "2013-03-31", 3, DivAnn=20), fy("2013-05-10", "2013-03-31", 4, DivAnn=0, Div2Q=0, DivFY=0), fy("2013-05-10", "2013-03-31", 5, DivAnn=15, Div2Q=10, DivFY=10),
            fy("2014-05-09", "2014-03-31", DivAnn=100, Div2Q=49, DivFY=49.5)]
    days = pd.bdate_range("2012-01-02", "2014-06-30")
    x, factor = M.flat(days, [M.code(i) for i in range(6)]), M.flat(days, [M.code(i) for i in range(6)], 1.0)
    factor.loc["2012-10-01", M.code(5)] = 0.5                                         # その期の途中に分割（15 円 ＝ 今の数え方。四半期の合計とは合わない）
    out = K.Found()
    K.say_quarters(M.world_of(x, x, factor=factor, docs=docs), out)
    line, = out.lines
    assert line == ("- 本決算の、年間の配当と、四半期ごとの配当の合計が 2% の内で合う割合／くらべた数／四半期ごとの欄が全部空の数（その期に分割・併合のあった会社を除く）: 2013 66.7%／3／1・2014 100%／1／0")


def test_without_the_paid_table_everything_waits(r):
    kept = r.paid
    try:
        r.paid, out = None, K.Found()
        K.say_dividends(r, out)
    finally:
        r.paid = kept
    assert [n for n, _ in out.stops] == [K.NEED_DIVIDENDS] and "見くらべられない" in out.stops[0][1]


# --------------------------------------------------------------------------- 業種・理由ごとの数・株の数が決められない会社
def test_unknown_industries_and_changed_names_stop_the_numbers_that_split_by_industry():
    frame = lambda *rows: pd.DataFrame(rows, columns=["code", "scale", "market", "sector", "sector_name", "name"])
    good = frame(["10000", "-", "0111", "7050", "銀行業", "あ"], ["10010", "-", "0111", "3650", "電気機器", "い"], ["10020", "-", "0109", "9999", "その他", "投資信託"])
    out = K.Found()
    K.say_sectors({"2024-01-31": good}, out)
    assert not out.stops and any("7050 銀行業 1 社" in x and "9999" not in x for x in out.lines)      # 株の市場にいない投資信託は、見ない
    other = good.assign(market="0112")                                                 # 株の市場にも、業種が「その他」の会社がいる（2026-12-25 の点検で 1 社）
    out = K.Found()
    K.say_sectors({"2024-01-31": other}, out)
    assert not out.stops and any("9999 その他 1 社" in x for x in out.lines)
    many = lambda n: pd.concat([good, pd.DataFrame([[f"2{i:03d}0", "-", "0112", "9999", "その他", "う"] for i in range(n)], columns=good.columns)])
    for n in (10, 11):                                                                # 11 社からは、業種が抜けているのかもしれないので、止める（昔の一覧だけでも）
        out = K.Found()
        K.say_sectors({"2024-01-31": many(n), "2024-02-29": good}, out)
        assert ["9999" in why and "11 社" in why for _, why in out.stops] == [True] * (n == 11) and any(f"9999 その他 0 社（いちばん多い一覧で {n} 社）" in x for x in out.lines)
    for bad in (good.assign(sector=["7050", "3651", "9999"]), good.assign(sector_name=["金融業", "電気機器", "その他"])):
        out = K.Found()
        K.say_sectors({"2024-01-31": good, "2024-02-29": bad}, out)
        assert [n for n, _ in out.stops] == [(2, 4, 5, 6, 7, 8, 9, 18, 24, 33, 38, 39)]


def test_share_classes_are_not_counted_among_the_companies_of_an_industry():
    frame = lambda *rows: pd.DataFrame(rows, columns=["code", "scale", "market", "sector", "sector_name", "name"])
    good = frame(["10000", "-", "0111", "3650", "電気機器", "あ"], ["10005", "-", "0111", "3650", "電気機器", "あ 優先株"], ["83010", "-", "0112", "9999", "その他", "日本銀行"], ["84210", "-", "0112", "7050", "銀行業", "信金中央金庫"])
    out = K.Found()
    K.say_sectors({"2024-01-31": good, "2024-02-29": good.iloc[:2]}, out)
    names, left = out.lines
    assert not out.stops and names.endswith("3650 電気機器 1 社") and "9999" not in names
    assert left == "- 株の市場の一覧にあるが、会社のふつうの株ではないので、対象にしないもの（優先株など・日本銀行・信金中央金庫）: 最後の一覧で 1（いちばん多い一覧で 3）"


def test_a_year_that_loses_too_many_companies_to_unknown_share_counts_stops_that_number():
    days, codes = pd.bdate_range("2012-06-01", "2013-12-30"), [M.code(i) for i in range(22)]
    places = ["0101"] * 20 + ["0109"] * 2                                             # 終わりの 2 つは、株の市場にいない（対象ではない）
    raw, factor = M.flat(days, codes), M.flat(days, codes, 1.0)
    docs = [doc("2013-05-10", "FY", "2013-03-31", code=c, no=f"{i}", ShOutFY="1000000", TA="5e9", Eq="2e9") for i, c in enumerate(codes)]
    for i in range(3):                                                                # 期の終わりの後に分割。前の決算短信が無いので、どちらの数え方か決められない
        factor.iloc[days.get_loc(pd.Timestamp("2013-04-15")), i] = 0.5
    factor.iloc[days.get_loc(pd.Timestamp("2013-04-15")), 20:] = 0.5
    w = M.world_of(raw, raw, factor=factor, docs=docs, lists=M.lists_of(days, codes, market=places))
    seen = lambda *months, since="2012-06", slots=1: Plan(B.Form(slots), rows=[(s, 20, 0, 0) for s in w.ends(since, months=months or range(1, 13))])
    first = B.Group(b=w.first("2013-03"), e=len(days), pool=np.arange(3), pick=np.ones(3, dtype=bool))      # 発表の後に買う形は、最初の 1 件の月から、月の終わりごとに見る
    plans = {n: seen() for n in (18, 20, 26, 38, 39)} | {n: seen(6) for n in (1, 2, 4, 5, 6)} | {9: seen(2, 5, 8, 11), 12: Plan(B.Form(0), [first]), 14: Plan(B.Form(0), [first]), 33: seen(7, since="2021-07")}
    got = K.undecided(w, plans)
    assert set(got) == set(plans) - {33} and got[1].to_dict() == {2013: pytest.approx(3 / 20)}      # 33 は、選ぶ日がまだ無い。2012 年の 6 月は、日足が 60 日に足りず、対象の会社がいない
    assert got[20].loc[2012] == 0 and got[20].loc[2013] == pytest.approx(3 / 20 * 6 / 11)      # 5〜10 月の終わりの 6 回（11 月は書類が古くて、もう使わない。12 月は次の営業日が無い）
    assert got[9].loc[2013] == pytest.approx(3 / 20 * 2 / 4) and got[12].to_dict() == {2013: pytest.approx(3 / 20 * 6 / 9)}
    out = K.Found()
    K.say_undecided(w, plans, out)
    assert [n for n, _ in out.stops] == [(1, 2, 4, 5, 6)] and "JM-1 は 2013 15.0%" in out.stops[0][1]
    for i in range(3, 6):
        factor.iloc[days.get_loc(pd.Timestamp("2013-04-15")), i] = 0.5
    out = K.Found()
    w = M.world_of(raw, raw, factor=factor, docs=docs, lists=M.lists_of(days, codes, market=places))
    K.say_undecided(w, plans | {3: seen()}, out)                                      # 3 は、株の数を使わない
    assert [n for n, _ in out.stops] == [(1, 2, 4, 5, 6, 9, 12, 14, 18, 20, 26, 38, 39)] and "2013" in out.stops[0][1] and len(out.lines) == 13


def test_the_reasons_for_missing_figures_are_counted_at_the_end_of_june(r):
    t = K.reasons(r.w)
    assert t.index.tolist() == [2012, 2013, 2014] and {"対象の会社", "今期が分からない（書類が無い・12 か月でない期）", "予想の純利益が空", *C.NOTES.values()} <= set(t.columns)
    s = r.w.ends("2013-06", "2013-06")[0]
    on, v = r.w.target(s + 1, "all"), r.w.company.as_of(s).v
    assert t.loc[2013, "対象の会社"] == on.sum() and t.loc[2013, "予想の純利益が空"] == (on & v["ok"] & np.isnan(v["f_np"])).sum()
    assert all(t.loc[2013, words] == (on & (v["div_note"] == n)).sum() for n, words in C.NOTES.items()) and t[list(C.NOTES.values())].to_numpy().sum() > 0


# --------------------------------------------------------------------------- 番号ごと
def plan_with(label: str, n: int, of: int) -> Plan:
    plan = Plan(B.Form(0))
    plan.notes.add(label, 2013, n, of)
    return plan


@pytest.mark.parametrize(("number", "label", "ok", "bad"), [
    (10, "3 倍以上の引き上げ（0 円からを除く）", (50, 1000), (51, 1000)), (16, "組を作れた権利の月", (50, 100), (49, 100)),
    (34, "印の後の 120 営業日のうちに、上場をやめた", (50, 100), (49, 100))])
def test_the_lines_of_single_numbers(number, label, ok, bad):
    for (n, of), stops in ((ok, []), (bad, [(number,)])):
        out = K.Found()
        K.stop_by_notes(number, plan_with(label, n, of), out)
        assert [x for x, _ in out.stops] == stops


def test_the_overlap_is_the_share_of_the_quiet_picks_that_are_also_cheap():
    pool = np.arange(10)
    pick = lambda *on: np.isin(pool, on)
    one = Plan(B.Form(1), [B.Group(b=100, e=200, pool=pool, pick=pick(0, 1)), B.Group(b=300, e=400, pool=pool[:8], pick=pick(0, 1)[:8])])
    quiet = Plan(B.Form(12), [B.Group(b=100, e=200, pool=pool, pick=pick(0, 1, 2, 3)), B.Group(b=150, e=300, pool=pool, pick=pick(5)),
                              B.Group(b=300, e=400, pool=pool, pick=pick(0, 1, 2, 9))])
    assert K.overlap(quiet, one) == {100: pytest.approx(0.5), 300: pytest.approx(2 / 3)}   # 9 は、JM-1 の点数の無い会社なので、数えない
    assert K.overlap(one, quiet) == {100: 1.0, 300: 1.0}


def test_a_number_compared_with_cash_shows_only_its_marks(r):
    w, pool, picked = r.w, np.arange(30), np.arange(30) < 3
    for cash in (True, False):
        plan, out = Plan(B.Form(0, cash=cash), [B.Group(b=200, e=230, pool=pool, pick=picked)], [(199, 0, 3, 3)]), K.Found()
        K.say_number(w, 34, plan, out)
        line, = [x for x in out.lines if "同時に持つ件数" in x]
        year = w.index[200].year
        assert line.startswith(f"  年ごとの、選んだ件数（くらべる相手は現金なので、対象の会社は数えない）: {year} 3。" if cash else f"  年ごとの、対象の会社（選んだ会社のいた日の平均）／その日の、同じ種類の発表／選んだ件数: {year} 0／3／3。")
        counts, = [x for x in out.lines if "買えなかった（選んだ側）" in x]
        assert "もう値段が付かず" not in counts and ("買えなかった（くらべる側）" in counts) == (not cash)       # いつも 0 の数と、選んだ側と同じになる数は、出さない


def test_the_year_of_an_event_is_the_year_of_the_buying_day(r):
    w = r.w
    b, out = w.first("2013-01"), K.Found()
    K.say_number(w, 10, Plan(B.Form(0), [B.Group(b=b, e=b + 30, pool=np.arange(30), pick=np.arange(30) < 3)], [(b - 1, 30, 5, 3)]), out)
    assert any("選んだ件数: 2013 30／5／3。" in x for x in out.lines)
    out = K.Found()
    K.say_number(w, 20, Plan(B.Form(12), [B.Group(b=b, e=b + 240, pool=np.arange(30), pick=np.arange(30) < 6)], [(b - 1, 40, 30, 6)]), out)
    assert any("1 回の平均）: 2012 40／30／6" in x for x in out.lines)                   # 月ごとの組は、選ぶ日の年


def test_a_number_without_any_group_in_a_year_waits_for_the_commander(r):
    w, pool = r.w, np.arange(30)
    group = lambda b: B.Group(b=b, e=b + 5, pool=pool, pick=pool < 20)
    ends = w.ends("2012-10")
    every = Plan(B.Form(1), [group(s + 1) for s in ends], [(s, 30, 30, 20) for s in ends])
    assert K.empty_years(w, 7, every) == []
    assert K.empty_years(w, 7, Plan(B.Form(1), [g for g in every.groups if w.index[g.b].year != 2013], every.rows)) == [2013]
    late = Plan(B.Form(1), every.groups[-1:], every.rows)
    assert K.empty_years(w, 7, late) == [2012, 2013] and K.empty_years(w, 35, late) == []      # 35 は、10 社そろった月から始まる
    less = lambda y: Plan(B.Form(1), [], [(s, 100, 100 if w.index[s + 1].year != y else 99, 0) for s in ends])
    assert K.empty_years(w, 39, less(2014)) == [2014] and K.empty_years(w, 39, less(2013)) == []      # 39 は、点検では学ばせないので、仲間のそろう月で（選び始める 2014-01 より前は、見ない）
    news = lambda *days: Plan(B.Form(0), [group(w.index.searchsorted(pd.Timestamp(d))) for d in days])
    assert K.empty_years(w, 10, news("2012-09-03", "2013-02-01", "2014-02-03")) == [] and K.empty_years(w, 10, news("2012-09-03", "2014-02-03")) == [2013]
    assert K.empty_years(w, 10, news("2012-09-03", "2013-02-01")) == [2014]           # 終わりの年も、まるごと入っていれば見る（12-30 まで）
    assert K.empty_years(w, 36, Plan(B.Form(0, last=pd.Period("2013-12", "M")), news("2012-09-03", "2013-02-01").groups)) == []      # 数え終えた後の年は、見ない
    for plan, words in ((Plan(B.Form(1), [], every.rows), "組が 1 つも作れない"), (Plan(B.Form(1), every.groups[-1:], every.rows), "組が 1 つも無い年がある: 2012・2013")):
        out = K.Found()
        K.say_empty(w, 7, plan, out)
        assert [n for n, _ in out.stops] == [(7,)] and out.stops[0][1].startswith(f"JM-7: {words}")
    out = K.Found()
    K.say_empty(w, 7, every, out)
    assert not out.stops


def test_the_year_end_test_shows_rounds_instead_of_months():
    index = pd.bdate_range("2020-06-01", "2027-01-29")
    w = M.ready_of(**M.lively(index, n=130, seed=2)).w
    plan, out = K.PLANS[21](w), K.Found()
    assert [w.index[g.b].year for g in plan.groups] == [2021, 2022, 2023, 2024, 2025]
    K.say_number(w, 21, plan, out)
    assert "・回 5（1 回は、12 月〜次の 11 月。後半は 2024-01 の回から）・" in out.lines[0] and "月 " not in out.lines[0].split("回 5")[0]
    assert K.few(w, {21: plan}) == [21] and K.few(w, {20: Plan(B.Form(1), [B.Group(b=len(index) - k, e=len(index), pool=np.arange(3), pick=np.arange(3) < 1)]) for k in (1,)}) == [20]


def test_the_numbers_with_too_few_months_are_named_in_one_line(r):
    n = len(r.w.index)                                                                # 2012-06〜2014-12 の 31 か月
    one = Plan(B.Form(1), [B.Group(b=0, e=n, pool=np.arange(3), pick=np.arange(3) < 1)])
    assert K.few(r.w, {7: one, 29: F.Switch(A.FUND, np.ones(n, dtype=bool), np.zeros(0, dtype=int), 0)}) == [7, 29]


def test_the_number_of_companies_held_at_the_same_time_is_counted_day_by_day(r):
    n, pool = len(r.w.index), np.arange(5)
    one = lambda b, e, k: B.Group(b=b, e=e, pool=pool, pick=pool < k)
    text = K._held(r.w, Plan(B.Form(0), [one(n - 20, n - 10, 2), one(n - 15, n - 5, 1), one(n - 5, n + 30, 1)]))
    held = [2] * 5 + [3] * 5 + [1] * 5 + [1] * 5                                      # データの終わりで途中のものは、終わりまで
    assert text == f"。同時に持つ件数（買えなかった分も入れて）: 平均 {np.mean(held):.1f}・まん中 {np.median(held):.0f}・いちばん多い日 3"
    last, b = pd.Period("2013-06", "M"), r.w.first("2013-06") - 5                     # 数え終える月があれば、その後の日は入れない（36）
    days = r.w.first("2013-07") - b
    text = K._held(r.w, Plan(B.Form(0, last=last), [one(b, b + 10, 4)]))
    assert text == f"。同時に持つ件数（買えなかった分も入れて）: 平均 {40 / days:.1f}・まん中 {0 if days > 20 else 4}・いちばん多い日 4"


# --------------------------------------------------------------------------- 投資信託（1306・1321）
def test_the_index_funds_are_told_in_one_line_each_and_a_doubtful_one_stops_those_that_use_it(r):
    n = len(r.w.index)
    line = np.append(np.full(30, np.nan), np.ones(n - 29))
    fine = A.Fund(line, line, pd.DatetimeIndex(["2013-07-08", "2014-07-08"]), splits=1, blank=2)
    out = K.Found()
    K.say_funds(replace(r, funds={A.FUND: fine, A.NIKKEI: fine}), out)
    start = f"{r.w.index[30]:%Y-%m-%d}"
    assert not out.stops and out.lines[1:] == [f"  {t}: 値段は {start} から（終値の無い日 2）・分割か併合の日 1・分配金 2 回（2013-07-08〜2014-07-08）・昼か夜のうちに ±30% を超えて動いた所 0" for t in (A.FUND, A.NIKKEI)]
    out = K.Found()
    K.say_funds(replace(r, funds={A.FUND: replace(fine, over=3), A.NIKKEI: replace(fine, over=1, paid=fine.paid[:0])}), out)
    assert "動いた所 3" in out.lines[1] and "分配金 0 回・" in out.lines[2]
    assert [those for those, _ in out.stops] == [tuple(NAMES), (37,)] and all("±30% を超えて動いた所が" in why and "分割か単位の誤り" in why for _, why in out.stops)
    for change, words in (({"late": 1}, "終わりの 1 日に、終値が無い"), ({"hole": GAP + 1}, f"続けて {GAP + 1} 日、終値が無い")):      # 毎日取引のある投資信託なので、日足の抜けの印
        out = K.Found()
        K.say_funds(replace(r, funds={A.FUND: fine, A.NIKKEI: replace(fine, **change)}), out)
        ((those, why),) = out.stops
        assert those == (37,) and why.startswith("1321.T の値段が、") and words in why
    out = K.Found()
    K.say_funds(replace(r, funds={A.FUND: replace(fine, hole=GAP), A.NIKKEI: fine}), out)
    assert not out.stops
    out = K.Found()
    K.say_funds(replace(r, funds={}), out)                                            # 1306 は、全部の番号の参考の列が使う・1321 は、37 だけ
    assert [those for those, _ in out.stops] == [tuple(NAMES), (37,)] and all("J-Quants の日足の中に無い" in why for _, why in out.stops)


# --------------------------------------------------------------------------- 全部
def by_event(lines) -> set[int]:
    """「同時に持つ件数」の行のある番号（発表のたびに買う形だけに出す）。"""
    now, out = None, set()
    for x in lines:
        now = int(m[1]) if (m := re.match(r"- JM-(\d+) ", x)) else now
        out |= {now} if "同時に持つ件数" in x else set()
    return out


@pytest.fixture(scope="module")
def whole():
    r = M.ready_of(**M.lively(pd.bdate_range("2024-12-24", "2026-09-25"), n=300, seed=5))
    r.lines.append("- 材料を作るときの行の見本")
    return r, *K.check(r, (1, 3, 10, 16, 20, 21, 35, 36))


def test_the_whole_check_runs_on_a_short_data_set_and_lists_every_number(whole):
    r, out, plans = whole
    text = "\n".join(out.lines)
    assert set(plans) == {1, 3, 10, 16, 20, 21, 35, 36} and all(f"JM-{n} " in text for n in plans)
    assert "後半は" in text and "買えなかった" in text and "同時に持つ" in text
    assert not any(word in text + "\n".join(out.warns) for word in ("t 値", "儲け", "nan", "途中で止まった"))   # 成績は、1 つも出さない
    assert not any(line.rstrip().endswith(":") for line in out.lines)                                             # 中身の無い行は、出さない
    assert any("権利の月の半分" in why for why in out.of(16)) and not any("権利の月の半分" in why for why in out.of(1))
    assert by_event(out.lines) == {10}                                                                            # 36 も発表の形だが、この期間には、移った会社がいない
    sizes = plans[10].sizes.groupby(r.w.index[plans[10].sizes["s"] + 1].year)
    line, = [x for x in out.lines if "同じ種類の発表／選んだ件数" in x]
    for words in ("業績予想の修正の中身", "純利益の予想の変化率を出せた開示", "まん中の会社の数字（単位の確かめ", "四半期ごとの配当の合計", "会社のふつうの株ではない", "1306.T: 値段は", "1321.T: 値段は",
                  "値幅の上限の印", "手元の Yahoo の配当"):
        assert sum(words in x for x in out.lines) == 1, words
    assert all(f"{y} {t['target'].mean():,.0f}／{t['pool'].sum():,}／{t['pick'].sum():,}" in line for y, t in sizes)
    few, = [x for x in out.lines if "「数が足りない（判定しない）」になる番号" in x]
    none = [n for n in plans if not plans[n].groups]
    assert {36} <= set(none) != set(plans) and few.endswith(": " + "・".join(str(n) for n in plans if n not in none))      # 2 年分しか無いので、組のある番号は、どれも
    assert [those for those, why in out.stops if "組が 1 つも作れない" in why] == [(n,) for n in none]
    assert "- 材料を作るときの行の見本" in out.lines
    marked = {int(j) for g in plans[16].groups for j in g.pool[g.pick]}
    line = next(x for x in out.lines if x.startswith("- JM-16 印の付いた会社の"))
    assert sum(int(x) for x in re.findall(r" (\d+)(?=・|$)", line)) == len(marked) > 0


# --------------------------------------------------------------------------- 別に取るデータを使う番号
EXTRA = sorted(KE.NEEDS)


def test_numbers_whose_data_is_not_there_yet_are_named_once_without_a_warning(whole):
    r = whole[0]
    out, plans = K.check(r, (3, 15, 29, 31))
    line, = [x for x in out.lines if "まだ取っていない" in x]
    assert set(plans) == {3} and set(out.absent) == {15, 29, 31} and "15（決算の予定日）・29（投資家の種類ごとの売り買い）・31（EDINET の届出の文）" in line
    assert not K.check(r, (29,))[0].stops                                             # 点検する番号が 1 つも無ければ、⚠ も無い（配当の止める線は、40 も止めるが、40 だけの行は出さない）
    assert not any(out.of(n) for n in (15, 29, 31)) and not any("JM-15" in x or "JM-29" in x for x in out.lines)
    assert (3, 40) in [those for those, _ in out.stops] and all(set(those) <= {3, 40} for those, _ in out.stops)      # 止める番号に並べるのは、点検した番号と、束ねる 40 だけ


def test_an_unfinished_fetch_stops_only_its_numbers(whole):
    r = whole[0]
    kept = r.gaps, r.w.more
    try:
        r.gaps, r.w.more = {"margin": "信用の残り（番号 26）の、まだ取っていない日が 3 ある"}, M.more(margin=pd.DataFrame({"Date": ["2025-01-10"], "Code": [M.code(0)], "LongVol": [100]}))
        out, plans = K.check(r, (3, 26))
    finally:
        r.gaps, r.w.more = kept
        r.w._made.clear()
    assert set(plans) == {3, 26} and "信用の残り（番号 26）の、まだ取っていない日が 3 ある（./cfd jquants added --fetch）" in out.of(26) and not any("信用の残り" in x for x in out.of(3))


@pytest.fixture(scope="module")
def full():
    """別に取るデータの全部がそろった、短い市場（無料の試しと同じ長さ）。"""
    parts = M.lively(pd.bdate_range("2024-12-24", "2026-09-25"), n=300, seed=5)
    tables, r = M.extras(parts), M.ready_of(**parts)
    r.w.more = lambda name: [tables[name]] if name in tables else []
    r.gaps = dict.fromkeys([*tables], "")
    line = 100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0002, 0.01, len(r.w.index) + 1))
    r.funds = {t: A.Fund(line, line, pd.DatetimeIndex(["2025-07-10", "2026-07-10"])) for t in (A.FUND, A.NIKKEI)}
    return r, *K.check(r, EXTRA)


def test_every_number_with_extra_data_goes_through_the_same_check(full):
    r, out, plans = full
    text = "\n".join([*out.lines, *out.warns])
    assert set(plans) == set(EXTRA) and not out.absent and all(f"- JM-{n} " in text for n in EXTRA)
    assert not any(word in text for word in ("途中で止まった", "nan", "t 値", "儲け")) and not any(line.rstrip().endswith(":") for line in out.lines)
    for label in ("くわしい決算（番号 4・5・6）", "決算の予定日（番号 15）", "信用の残り（番号 26）", "空売りの報告（番号 27）", "売り買いの内わけ（番号 28）", "投資家の種類ごとの売り買い（番号 29）",
                  "大株主（番号 30）", "大量保有の届出の文（番号 31）", "大量保有（番号 32）", "持ち合い（番号 33）", "日経 225 オプション（番号 37）"):
        assert sum(x.startswith(f"- {label}") for x in out.lines) == 1, label
    assert not any(why.startswith("（") for _, why in out.stops)                       # 全部そろっているデータは、「まだ取っていない」と言わない
    assert by_event(out.lines) == {15, 31, 32}
    assert {4, 5, 6, 26, 33} <= {int(n) for n in re.findall(r"- JM-(\d+) の対象のうち、株の数が決められない会社の割合", text)}


def test_the_months_before_the_data_starts_are_not_missing_months(full):
    assert not [why for _, why in full[1].stops if any(f"{y}-" in why for y in range(2013, 2025))]


@pytest.mark.parametrize("n", [29, 37])
def test_the_forms_that_hold_or_wait_show_how_often_they_change(full, n):
    r, out, plans = full
    line, more = (lambda k: out.lines[k:k + 2])(next(i for i, x in enumerate(out.lines) if x.startswith(f"- JM-{n} ")))
    first = plans[n].first
    hold = plans[n].hold[first:]
    months = pd.period_range(f"{r.w.index[first]:%Y-%m}", "2026-09", freq="M")
    assert f"数える日 {r.w.index[first]:%Y-%m-%d}〜2026-09-25・月 {len(months)}（後半は {months[len(months) // 2]} から）" in line and f"持っている日の割合 {hold.mean():.1%}" in line
    many = int((hold[1:] != hold[:-1]).sum()) + int(not hold[0])
    assert "持つと待つの、入れ替えの回数: " in more and sum(int(x) for x in re.findall(r"20\d\d (\d+)", more)) == many > 5


def test_a_form_that_can_never_begin_is_told_in_one_line(full):
    w, out = full[0].w, K.Found()
    K.say_number(w, 29, F.Switch(A.FUND, np.ones(len(w.index), dtype=bool), np.zeros(0, dtype=int), len(w.index)), out)
    assert len(out.lines) == 1 and out.lines[0].endswith("数え始められない（決めるための数字が、始めから足りない）")


def test_a_gap_stops_only_the_numbers_that_use_that_data(full):
    r = full[0]
    kept = r.gaps
    try:
        r.gaps = kept | {"margin": "信用の残り（番号 26）の、まだ取っていない日が 3 ある"}
        out, _ = K.check(r, (15, 26, 29, 37))
    finally:
        r.gaps = kept
    assert [those for those, why in out.stops if "まだ取っていない" in why] == [(26,)]
    assert (40,) not in [those for those, _ in out.stops]


def test_the_years_before_the_prices_are_not_shown():
    out, _ = K.check(M.ready_of(**market()), (12,))
    assert not any("2011" in x or "2010" in x for x in out.lines)


def test_a_part_that_breaks_is_reported_and_stops_only_its_numbers(whole, monkeypatch):
    r = whole[0]
    monkeypatch.setitem(K.PLANS, 21, lambda w: 1 / 0)
    out, plans = K.check(r, (3, 21))
    assert 21 not in plans and 3 in plans
    broken = [(n, why) for n, why in out.stops if "ZeroDivisionError" in why]
    assert [n for n, _ in broken] == [(21,)] and out.of(21) and not any("ZeroDivisionError" in x for x in out.of(3))
    assert any(x.startswith("⚠") and "21" in x for x in out.warns)


def test_the_start_of_the_bundle_is_told_before_any_computation(whole):
    r, out, plans = whole
    line, = [x for x in out.lines if x.startswith("- JM-40 ")]
    first = {n: B.Months(r.w.index, min(g.b for g in plans[n].groups), plans[n].form.last).names[0] for n in (1, 3, 10, 16, 20, 21) if plans[n].groups}
    late = max(first.values())
    assert f"始まりは {late}（いちばん遅い番号: {'・'.join(str(n) for n in first if first[n] == late)}）・月 {len(pd.period_range(late, '2026-09', freq='M'))}。" in line
    assert line.endswith("組の無い番号: " + "・".join(str(n) for n in (1, 2, 3, 4, 10, 13, 14, 16, 17, 20, 21, 38) if n not in first))
    assert U.foresee(r.w, plans | {22: Plan(plans[16].form, plans[16].groups[-1:])}) == line                             # 束ねない番号が遅く始まっても、変わらない
    assert not any("JM-40" in x for x in K.check(r, (22, 35))[0].lines)                # 束ねる番号を、1 つも見ない点検では、出さない


def test_a_line_that_cannot_be_made_is_told_and_waits_for_the_commander(whole, monkeypatch):
    monkeypatch.setattr(U, "foresee", lambda w, plans: 1 / 0)
    out, _ = K.check(whole[0], (3, 21))
    assert [(those, "束ねる形の点検が途中で止まった" in why) for those, why in out.stops if "ZeroDivisionError" in why] == [((3, 21), True)]


def test_the_learning_test_only_counts_its_inputs_in_the_check(whole):
    r = whole[0]
    out, plans = K.check(r, (39,))
    text = "\n".join(out.lines)
    assert "JM-39 " in text and "純資産 ÷ 時価総額" in text and not plans[39].groups            # 学ばない・選ばない（数だけ）
    line = next(x for x in out.lines if x.startswith("- JM-39 30 の手がかり"))
    assert "学ばせるのは、計算のときだけ" in line and "買う日 2025-04-01〜2026-09-01・月 18（後半は 2026-01 から）" in line
