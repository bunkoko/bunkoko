"""別に取るデータを使って、公表のたびに買う番号（15・31・32）の選び方の試験（docs/jquants_added.md 2.2・2.4）。作った市場だけを使う。"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cfdbot.added import holdings as H
from cfdbot.added import news_extra as K
from tests import added_market as M
from tests.test_added_company import doc

INDEX = pd.bdate_range("2013-05-07", "2016-06-30")
N = 30
CODES = [M.code(i) for i in range(N)]


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def world(docs=None, index=INDEX, tables: dict | None = None, **kw):
    x = M.flat(index, CODES)
    w = M.world_of(kw.pop("raw_open", x), kw.pop("raw", x), docs=docs, **kw)
    w.more = M.more(**(tables or {}))
    return w


def bought(plan, w) -> dict[str, list[int]]:
    return {f"{w.index[g.b]:%Y-%m-%d}": g.pool[g.pick].tolist() for g in plan.groups}


def peers(g) -> list[int]:
    return g.pool[g.draw].tolist()


# --------------------------------------------------------------------------- JM-15
def third(i: int, day: str, year: int = 2014, fy: str | None = None, **kw) -> dict:
    """year 年 12 月に終わる第 3 四半期の決算短信。"""
    return doc(day, "3Q", fy or f"{year + 1}-03-31", code=M.code(i), **kw)


def plan_of(i: int, pub: str, sch: str, quarter: str = "3Q", fye: str = "0331") -> dict:
    return {"PubDate": pub, "SchDate": sch, "FQName": quarter, "FYE": fye, "Code": M.code(i)}


def test_the_end_of_the_quarter_is_read_from_the_scheduled_day():
    got = lambda day, quarter, fye: str(K.quarter_ends(pd.DataFrame([plan_of(0, "2015-01-05", day, quarter, fye)])).astype("datetime64[D]")[0])
    assert got("2015-02-10", "3Q", "0331") == "2014-12-31" and got("2015-05-13", "FY", "0331") == "2015-03-31"
    assert got("2015-08-05", "1Q", "0331") == "2015-06-30" and got("2015-01-13", "1Q", "0831") == "2014-11-30"
    assert got("2015-04-10", "FY", "0299") == got("2015-04-10", "FY", "0228") == "2015-02-28" and got("2016-04-08", "FY", "0228") == "2016-02-29"
    assert got("2015-10-09", "2Q", "0299") == "2015-08-31" and got("2015-05-01", "FY", "0320") == "2015-03-20" and got("2014-12-26", "3Q", "0220") == "2014-11-20"
    assert got("2016-05-20", "FY", "0331") == "2016-03-31" and got("2015-03-31", "FY", "0331") == "2014-03-31"      # 予定の日より前の、いちばん近いもの
    assert {got("", "FY", "0331"), got("2015-05-13", "FY", ""), got("2015-05-13", "FY", "1331"), got("2015-05-13", "その他", "0331")} == {str(np.datetime64(K.C.NEVER, "D"))}


BEFORE = [third(i, "2014-02-12", 2013) for i in range(N)]                             # 去年は、みな 43 日後


def early(changes: dict[int, dict | list[dict] | None], done: dict[int, str] | None = None, day: str = "2015-01-20"):
    """どの会社も、2015-01-20 に「2015-02-12（去年と同じ 43 日後）に出す」と公表して、そのとおりに出す。changes・done で、会社ごとに置きかえる。"""
    rows = []
    for i in range(N):
        x = changes.get(i, plan_of(i, day, "2015-02-12"))
        rows += x if isinstance(x, list) else [x] if x else []
    out = {i: "2015-02-12" for i in range(N)} | (done or {})
    return BEFORE + [third(i, x) for i, x in out.items() if x], {"earnings": pd.DataFrame(rows)}


def test_jm15_buys_companies_that_moved_their_results_a_week_forward():
    docs, tables = early({0: plan_of(0, "2015-01-20", "2015-02-05"), 1: plan_of(1, "2015-01-20", "2015-02-06"), 2: plan_of(2, "2015-01-21", "2015-02-03")},
                         {0: "2015-02-05", 1: "2015-02-06", 2: "2015-02-04"})
    docs += [third(4, "2015-02-20", no="直し")] + [d | {"DiscTime": "20:30:00"} for d in docs if d["Code"] == M.code(5) and d["DiscDate"] == "2015-02-12"]
    docs = [d for d in docs if (d["Code"], d["DiscDate"], d["DiscTime"]) != (M.code(5), "2015-02-12", "15:00:00")]           # 5 は、20 時より後に出した
    w = world(docs, tables=tables)
    plan = K.plan(w, 15)
    assert bought(plan, w) == {"2015-01-21": [0], "2015-01-22": [2]}
    a, b = plan.groups
    assert peers(a) == [0, 1, *range(3, N)] and peers(b) == [2] and len(a.pool) == N and plan.form.slots == 0
    out = dict(zip(a.pool.tolist(), a.exits.tolist(), strict=True))
    assert out[0] == row("2015-02-06") and out[1] == row("2015-02-09") and out[3] == out[4] == row("2015-02-13")      # 本当に出た日の、次の営業日の朝（4 の、後の直しは見ない）
    assert out[5] == row("2015-02-16")
    assert b.exits[b.pool.tolist().index(2)] == row("2015-02-05") and a.e == row("2015-02-16")


def test_jm15_measures_the_move_against_companies_with_the_same_quarter_end():
    move = {i: plan_of(i, "2015-01-20", "2015-02-06") for i in range(N)}                                    # 全体が 6 日早い年
    docs, tables = early(move | {0: plan_of(0, "2015-01-20", "2015-02-03"), 1: plan_of(1, "2015-01-20", "2015-01-30")}, {0: "2015-02-03", 1: "2015-01-30"})
    w = world(docs, tables=tables)
    assert bought(K.plan(w, 15), w) == {"2015-01-21": [1]}                                                 # 0 は 3 日・1 は 7 日
    few = {i: None for i in range(19, N)}                                                                  # 19 社だけなら、まん中を決めない
    docs, tables = early(few | {0: plan_of(0, "2015-01-20", "2015-01-30")}, {0: "2015-01-30"})
    assert K.plan(world(docs, tables=tables), 15).groups == []
    docs, tables = early(few | {19: plan_of(19, "2015-01-20", "2015-02-12"), 0: plan_of(0, "2015-01-20", "2015-01-30")}, {0: "2015-01-30"})
    assert bought(K.plan(world(docs, tables=tables), 15), w) == {"2015-01-21": [0]}


def test_jm15_compares_only_companies_with_the_same_last_day_of_the_quarter():
    other = {i: plan_of(i, "2015-02-02", "2015-03-04" if i > 20 else "2015-02-25", fye="0420") for i in range(20, N)}       # 四半期の終わりは 01-20。20 は 7 日早いが、仲間が 10 社しか無い
    docs, tables = early(other, dict.fromkeys(range(20, N)))
    docs = [d for d in docs if int(d["Code"][:4]) - 1000 < 20] + [third(i, day, fy=f"{day[:4]}-04-20") for i in range(20, N) for day in ("2014-03-04", "2015-03-04")]
    w = world(docs, tables=tables)
    assert K.plan(w, 15).groups == [] and K.schedules(w)["early"].tolist() == [0] * 20 + [7] + [0] * 9


def test_jm15_counts_only_schedules_that_were_already_public():
    """まん中は、その日までに公表した会社だけで決める（後の日に、みなが早い予定を出しても、変わらない）。"""
    late = {i: plan_of(i, "2015-01-22", "2015-02-02") for i in range(21, N)}
    docs, tables = early(late | {0: plan_of(0, "2015-01-20", "2015-02-05")}, {0: "2015-02-05"} | {i: "2015-02-02" for i in range(21, N)})
    w = world(docs, tables=tables)
    assert bought(K.plan(w, 15), w) == {"2015-01-21": [0], "2015-01-23": list(range(21, N))}


def test_jm15_looks_only_at_the_first_schedule_of_a_quarter():
    docs, tables = early({0: [plan_of(0, "2015-01-13", "2015-02-12"), plan_of(0, "2015-01-20", "2015-01-28")],       # 早めたのは、2 回目
                          1: [plan_of(1, "2015-01-13", ""), plan_of(1, "2015-01-20", "2015-01-28")],                 # はじめは「未定」
                          2: [plan_of(2, "2015-01-23", "2015-02-12"), plan_of(2, "2015-01-20", "2015-01-28")]},      # 後で遅らせた
                         {0: "2015-01-28", 1: "2015-01-28"})
    w = world(docs, tables=tables)
    plan = K.plan(w, 15)
    assert bought(plan, w) == {"2015-01-21": [1, 2]} and 0 not in peers(plan.groups[0])


def test_jm15_leaves_out_companies_whose_day_has_come():
    docs, tables = early({0: plan_of(0, "2015-01-20", "2015-01-21"), 1: plan_of(1, "2015-01-20", "2015-01-28"), 2: plan_of(2, "2015-01-20", "2015-01-28"),
                          3: plan_of(3, "2015-01-20", "2015-01-22")},
                         {0: "2015-01-21", 1: "2015-01-20", 2: None, 3: "2015-01-22"})               # 1 は、予定より前に、もう出ている
    w = world(docs, tables=tables)
    plan = K.plan(w, 15)
    g, = plan.groups
    assert bought(plan, w) == {"2015-01-21": [2, 3]} and peers(g) == [2, 3, *range(4, N)]
    out = dict(zip(g.pool.tolist(), g.exits.tolist(), strict=True))
    assert out[2] == g.b + 60 and out[3] == row("2015-01-23")                                       # いつまでも出なければ、60 営業日で売る
    assert plan.notes.got == {K.CUT_N: {2015: [1, 2]}}
    just = f"{INDEX[g.b + 59]:%Y-%m-%d}"                                                            # 59 営業日後の夜に出て、60 営業日後の朝に売るのは、数えない
    w = world([d for d in docs] + [third(2, just)], tables=tables)
    assert K.plan(w, 15).notes.got == {K.CUT_N: {2015: [0, 2]}}
    short = INDEX[:g.b + 50]                                                                        # データの終わりまでに 60 営業日たっていなければ、数えない
    plan = K.plan(world(docs, short, tables), 15)
    assert plan.notes.got == {} and plan.groups[0].exits.max() == len(short)


def test_jm15_sells_after_the_results_of_the_marked_quarter():
    """同じ日に 2 つの四半期の予定を出した会社は、印の付いた四半期の発表の、次の朝に売る（印の無い四半期の発表では、売らない）。"""
    annual = lambda i, day, year: doc(day, "FY", f"{year}-03-31", code=M.code(i))
    whole = lambda i, sch: plan_of(i, "2015-01-20", sch, "FY")
    both = {i: [plan_of(i, "2015-01-20", "2015-02-12"), whole(i, "2015-05-13")] for i in range(N)}                       # どの会社も、第 3 四半期と通期の予定を、同じ日に出す
    both[0] = [plan_of(0, "2015-01-20", "2015-02-12"), whole(0, "2015-04-01")]                                           # 0 は、通期だけが早い
    both[1] = [plan_of(1, "2015-01-20", "2015-02-03"), whole(1, "2015-04-15")]                                           # 1 は、2 つとも早い
    both[2] = [plan_of(2, "2015-01-20", "2015-02-03"), whole(2, "2015-05-13")]                                           # 2 は、第 3 四半期だけが早い
    docs, tables = early(both, {1: "2015-02-03", 2: "2015-02-03"})
    docs += [annual(i, "2014-05-13", 2014) for i in range(N)] + [annual(i, {0: "2015-04-01", 1: "2015-04-15"}.get(i, "2015-05-13"), 2015) for i in range(N)]
    w = world(docs, tables=tables)
    plan = K.plan(w, 15)
    g, = plan.groups
    out = dict(zip(g.pool.tolist(), g.exits.tolist(), strict=True))
    assert bought(plan, w) == {"2015-01-21": [0, 1, 2]}
    assert out[0] == row("2015-04-02") and out[1] == out[2] == row("2015-02-04") and out[3] == row("2015-02-13")
    assert plan.notes.got == {K.CUT_N: {2015: [0, 3]}}
    both[0][1]["SchDate"], late = "2015-04-28", [d for d in docs if (d["Code"], d["DiscDate"]) != (M.code(0), "2015-04-01")]        # 60 営業日のうちに、通期の発表が出ない
    w = world([*late, annual(0, "2015-04-28", 2015)], tables={"earnings": pd.DataFrame([x for rows in both.values() for x in rows])})
    g, = (plan := K.plan(w, 15)).groups
    assert g.exits[g.pool.tolist().index(0)] == g.b + 60 and plan.notes.got == {K.CUT_N: {2015: [1, 3]}}


def test_jm15_needs_last_years_result_and_starts_in_october_2014():
    docs, tables = early({0: plan_of(0, "2015-01-20", "2015-01-28")}, {0: "2015-01-28"})
    docs = [d for d in docs if not (d["Code"] == M.code(0) and d["DiscDate"] == "2014-02-12")]
    w = world(docs, tables=tables)
    assert K.plan(w, 15).groups == []
    w = world([*docs, third(0, "2015-01-21", 2013)], tables=tables)                                 # 去年の分が、今年の予定より後に出た
    assert K.plan(w, 15).groups == []
    w = world([*docs, third(0, "2015-01-20", 2013)], tables=tables)                                 # 同じ日の夜なら、もう分かっている
    assert bought(K.plan(w, 15), w) == {"2015-01-21": [0]}
    half = lambda i, day, year: doc(day, "1Q" if i < 0 else "2Q", f"{year}-03-31", code=M.code(i))
    docs = [half(i, "2013-11-13", 2014) for i in range(N)] + [half(i, "2014-11-13", 2015) for i in range(2, N)] + [half(0, "2014-11-05", 2015), half(1, "2014-11-05", 2015)]
    rows = [plan_of(i, "2014-09-30", "2014-11-13", "2Q") for i in range(2, N)] + [plan_of(0, "2014-09-30", "2014-11-05", "2Q"), plan_of(1, "2014-10-01", "2014-11-05", "2Q")]
    w = world(docs, tables={"earnings": pd.DataFrame(rows)})
    assert bought(K.plan(w, 15), w) == {"2014-10-02": [1]}


# --------------------------------------------------------------------------- JM-31・32（大量保有の届出）
def told(i: int, day: str, status: str = "ok", proposal: str = "", purpose: str = "", time: str = "15:00", bid: str = "") -> dict:
    return {"SubDate": day, "SubTime": time, "Code": M.code(i), "Status": status, "Proposal": proposal, "Purpose": purpose, "Bid": bid}


LATE = pd.bdate_range("2021-03-01", "2026-09-30")


def test_jm31_buys_after_a_filing_that_speaks_of_important_proposals():
    rows = [told(0, "2021-12-28", proposal=H.SIGN), *(told(9, "2021-12-29", status="") for _ in range(3)),                      # 12 月は、まだ文がそろっていない
            told(1, "2022-01-05", proposal=H.SIGN), told(2, "2022-01-05", purpose=H.SIGN), told(3, "2022-01-05", proposal=H.DENIED, purpose=H.DENIED), told(4, "2022-01-05", status="gone"),
            told(5, "2022-01-05", proposal=H.SIGN, time="20:30"), told(6, "2022-01-08", purpose=H.SIGN), told(6, "2022-01-08"),     # 20 時より後・土曜。同じ会社に 2 つ
            told(1, "2022-01-05", proposal=H.SIGN) | {"Code": "99990"},                                                         # 知らない会社
            *(told(7, "2022-01-11") for _ in range(20)), told(8, "2026-05-01", proposal=H.SIGN), told(8, "2026-04-30", proposal=H.SIGN)]
    w = world(index=LATE, tables={"filings": pd.DataFrame(rows)})
    plan = K.plan(w, 31)
    assert bought(plan, w) == {"2022-01-06": [1, 2], "2022-01-07": [5], "2022-01-10": [6], "2026-05-01": [8], "2026-05-04": [8]}
    g = plan.groups[0]
    assert peers(g) == [1, 2, 3, 4] and g.e - g.b == 40 and len(g.pool) == N and plan.form.slots == 0
    old, new, _ = K.refs(w, 31, plan).values()
    assert [bought(x, w) for x in (old, new)] == [{"2022-01-06": [1, 2], "2022-01-07": [5], "2022-01-10": [6]}, {"2026-05-01": [8], "2026-05-04": [8]}]


def test_jm31_shows_the_version_without_the_filings_of_buyers_who_take_the_whole_company():
    rows = [*(told(9, "2022-01-04") for _ in range(20)), told(1, "2022-01-05", purpose=H.SIGN, bid=H.BID), told(2, "2022-01-05", purpose=H.SIGN), told(3, "2022-01-06", proposal=H.SIGN, bid=H.BID),
            told(4, "2022-01-07", bid=H.BID), told(5, "2022-01-07", purpose=H.SIGN, bid=H.BID), told(5, "2022-01-07", purpose=H.SIGN)]          # 同じ会社に、買い取りの届出と、別の人の届出
    w = world(index=LATE, tables={"filings": pd.DataFrame(rows)})
    plan = K.plan(w, 31)
    assert bought(plan, w) == {"2022-01-06": [1, 2], "2022-01-07": [3], "2022-01-10": [5]}                 # 判定する形には、買い取りの届出も入る（決まりのまま）
    label, other = list(K.refs(w, 31, plan).items())[-1]
    assert label == "会社を丸ごと買い取る人の届出（非公開化・完全子会社化が目的）を除いた版" and bought(other, w) == {"2022-01-06": [2], "2022-01-10": [5]}
    assert peers(other.groups[0]) == peers(plan.groups[0]) == [1, 2] and other.form == plan.form              # くらべる相手と、でたらめに選ぶ母集団は、そのまま


def test_jm31_without_any_text_makes_no_group():
    assert K.plan(world(index=LATE), 31).groups == []
    w = world(index=LATE, tables={"filings": pd.DataFrame([told(0, "2022-01-05", status="bad"), told(1, "2022-01-05", status=""), told(2, "2022-01-05", proposal=H.SIGN)])})
    assert K.plan(w, 31).groups == []


def large(i: int, day: str, *names: str, title: str = "大量保有報告書", kind: str = "350", time: str = "15:00") -> dict:
    return {"DocId": f"{day}{i}{title}", "Code": M.code(i), "SubDate": day, "SubTime": time, "DocTypeCode": kind, "DocTitle": title,
            "Names": json.dumps(list(names), ensure_ascii=False)}


def test_jm32_follows_a_fixed_list_of_active_owners():
    rows = [large(0, "2021-07-29", "エフィッシモ"), large(1, "2021-08-03", "だれか", "Effissimo Capital Management Pte Ltd"), large(2, "2021-08-03", "株式会社レノ"),
            large(3, "2021-08-03", "レノックス株式会社"), large(4, "2021-08-03", "ｵｱｼｽ･ﾏﾈｼﾞﾒﾝﾄ", title="変更報告書No.3"), large(5, "2021-08-03", "オアシス マネジメント", kind="360"),
            large(6, "2021-08-03", "オアシス マネジメント", title="訂正報告書（大量保有報告書）"), large(1, "2021-08-03", "エフィッシモ") | {"Code": "99990"}, large(7, "2026-05-07", "ダルトン・インベストメンツ", time="21:00")]
    w = world(index=LATE, tables={"large": pd.DataFrame(rows)})
    plan = K.plan(w, 32)
    assert bought(plan, w) == {"2021-08-04": [1, 2], "2026-05-11": [7]}
    g = plan.groups[0]
    assert peers(g) == [1, 2, 3] and g.e - g.b == 20
    assert [bought(x, w) for x in K.refs(w, 32, plan).values()] == [{"2021-08-04": [1, 2]}, {"2026-05-11": [7]}]


def test_jm32_counts_one_owner_and_one_company_only_once():
    owner, other = "エフィッシモ キャピタル マネージメント", "オアシス マネジメント カンパニー リミテッド"
    rows = [large(1, "2022-09-08", owner), large(1, "2022-09-01", "ｴﾌｨｯｼﾓ ｷｬﾋﾟﾀﾙ･ﾏﾈｰｼﾞﾒﾝﾄ"), large(1, "2021-09-01", owner, "だれか"),        # 並びは、ばらばらでよい
            large(1, "2022-09-12", other), large(1, "2022-10-03", owner, other), large(2, "2022-09-08", owner),
            large(3, "2021-07-30", owner), large(3, "2022-09-08", owner),                                       # 数え始める前（2021-07-30 に出て、8 月に買うことになる分）は、使わない・1 回と数えない
            large(4, "2022-09-08", "だれか"), large(4, "2022-09-08", owner, time="15:30"), large(4, "2022-09-08", owner, time="21:00")]
    w = world(index=LATE, tables={"large": pd.DataFrame(rows)})
    plan = K.plan(w, 32)
    assert bought(plan, w) == {"2021-09-02": [1], "2022-09-09": [2, 3, 4], "2022-09-13": [1]}
    assert peers(plan.groups[1]) == [1, 2, 3, 4]                                      # くらべる母集団は、2 回目からの届出も入れたまま


def test_jm32_knows_an_owner_by_the_entry_of_the_list_not_by_the_spelling():
    rows = [large(1, "2021-09-01", "エフィッシモ キャピタル マネージメント ピーティーイー エルティーディー"), large(1, "2022-09-01", "エフィッシモ・キャピタル・マネジメント"),
            large(1, "2022-09-08", "だれか", "Effissimo Capital Management Pte Ltd"),                             # 書き方のちがう、同じ株主
            large(2, "2021-09-01", "シティインデックスイレブンス"), large(2, "2022-09-01", "株式会社 南青山不動産"), large(2, "2022-09-08", "株式会社レノ", "南青山不動産")]      # 一覧の別の名前なら、別の株主
    w = world(index=LATE, tables={"large": pd.DataFrame(rows)})
    assert bought(K.plan(w, 32), w) == {"2021-09-02": [1, 2], "2022-09-02": [2], "2022-09-09": [2]}


def test_the_english_entries_of_the_list_belong_to_the_same_owners():
    at = [K.W6.NAMES.index(K.ENGLISH[x]) for x in K.W6.NAMES if x.isascii()]
    assert len(K.ENGLISH) == len(at) == 14 and at == sorted(set(at))                      # 一覧の英語の名前は、日本語の名前と、同じ順に並んでいる
    assert set(K.W6.NAMES) - set(K.ENGLISH) - set(K.ENGLISH.values()) == {"シティインデックスイレブンス", "南青山不動産", "エスグラントコーポレーション", "タイヨウファンド", "ひびきパース",
                                                                          "カタリスト投資顧問", "シンフォニーフィナンシャル", "いちごアセットマネジメント"}      # 英語の名前の無いもの
    assert all(K.owners(x) == {K.W6.norm(K.ENGLISH.get(x, x))} for x in (*K.W6.NAMES, *K.W6.EXACT))
    for name in ("だれか", "レノックス株式会社", "ＥＦＦＩＳＳＩＭＯ Capital", "株式会社レノ", "オアシス・マネジメント (Oasis Management)"):
        assert bool(K.owners(name)) == K.W6.is_activist(name)
