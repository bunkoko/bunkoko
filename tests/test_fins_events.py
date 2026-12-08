"""財務から「予想の引き上げ」の事象の表を作る部品（cfdbot/fins_events.py。docs/survivorship.md 4.4・8.2 の 6・8.4）の試験。作った行だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot import fins_events as F
from cfdbot import jquants as J

Q1, Q2, Q3, FY = (f"{p}FinancialStatements_Consolidated_JP" for p in ("1Q", "2Q", "3Q", "FY"))
REV = "EarnForecastRevision"
A, B = "10010", "10020"


def row(day: str, doc: str, fy: str = "2021-03-31", fnp="", nx="", np_="", code: str = A, time: str = "15:00:00", **more) -> dict:
    return {"DiscDate": day, "DiscTime": time, "Code": code, "DocType": doc, "CurFYEn": fy, "FNP": str(fnp), "NxFNP": str(nx), "NP": str(np_),
            **more}


def ev(rows: list[dict], **kw) -> pd.DataFrame:
    return F.events(F.table(pd.DataFrame(rows).astype(str)), **kw)


# --------------------------------------------------------------------------- 項目の名前・書類の種類
def test_the_kind_of_a_document_follows_the_registered_table():
    kinds = {FY: 4, Q1: 1, Q2: 2, Q3: 3, REV: 5, "FYFinancialStatements_NonConsolidated_IFRS": 4, " 2qfinancialstatements_consolidated_us ": 2,
             "earnforecastrevision": 5, "DividendForecastRevision": 0, "REITEarnForecastRevision": 0, "EarnForecastRevision_X": 0,
             "OtherPeriodFinancialStatements_Consolidated_JP": 0, "Other1QFinancialStatements_Consolidated_JP": 0, "4QFinancialStatements_Consolidated_JP": 0, "FYSomethingElse": 0, "": 0, "nan": 0}
    assert {k: F.doc_kind(k) for k in kinds} == kinds


def test_field_names_are_looked_up_among_the_candidates():
    short = F.resolve(["DiscDate", "DiscTime", "Code", "DocType", "CurFYEn", "FNP", "NxFNp", "NP", "FNCNP", "NxFNCNP", "NCNP", "DiscNo", "Sales"])
    assert short == {"code": "Code", "date": "DiscDate", "time": "DiscTime", "doc": "DocType", "fy": "CurFYEn", "fnp": "FNP", "nx": "NxFNp",
                     "np": "NP", "fnp_nc": "FNCNP", "nx_nc": "NxFNCNP", "np_nc": "NCNP", "no": "DiscNo"}
    long = F.resolve(["DisclosedDate", "LocalCode", "TypeOfDocument", "CurrentFiscalYearEndDate", "ForecastProfit", "NextYearForecastProfit", "Profit"])
    assert long["fy"] == "CurrentFiscalYearEndDate" and long["nx"] == "NextYearForecastProfit" and long["np"] == "Profit"
    assert long["time"] is None and long["fnp_nc"] is None and long["no"] is None
    assert F.resolve(["NxtFNP", "NxFNP"])["nx"] == "NxFNP"                 # 両方あれば、候補の先のもの
    assert set(F.MUST) <= set(F.FIELDS) and "fy" in F.MUST                # 同じ決算期を見分ける項目が無ければ、作れない（8.2 の 6）


def test_the_rows_are_put_into_one_shape():
    raw = pd.DataFrame([
        row("2020-08-07", Q1, fnp="1,000", nx="", np_="250", DiscNo="7"),
        {"DiscDate": "20200807", "DiscTime": "9:05", "Code": B, "DocType": REV, "CurFYEn": "20210331", "FNP": "", "NxFNP": "", "NP": "",
         "FNCNP": "33", "NxFNCNP": "44", "NCNP": "55", "DiscNo": "8"},
        {"DiscDate": "", "DiscTime": "", "Code": "", "DocType": "DividendForecastRevision", "CurFYEn": "2021-13-31", "FNP": "x"},
        {"DiscDate": "2020-08-11", "DiscTime": "25:00:00", "Code": A, "DocType": FY, "CurFYEn": "", "FNP": "5", "FNCNP": "9", "NP": "-3"},
    ]).astype(object)
    raw = raw.where(raw.notna(), None)
    t = F.table(raw)
    assert list(t.columns) == F.COLUMNS and len(t) == 4                   # 行は減らさない
    assert t["code"].tolist() == [A, B, "", A] and t["kind"].tolist() == [1, 5, 0, 4]
    assert t["date"].iloc[0] == t["date"].iloc[1] == pd.Timestamp("2020-08-07") and pd.isna(t["date"].iloc[2])
    assert t["sec"].iloc[0] == 15 * 3600 and t["sec"].iloc[1] == 9 * 3600 + 5 * 60 and t["sec"].iloc[2:].isna().all()   # 25 時は読めない
    assert t["fy"].tolist()[:2] == [2021 * 12 + 3, 2021 * 12 + 3] and t["fy"].iloc[2:].isna().all()                     # 13 月は読めない
    assert np.isnan(t["fnp"].iloc[0]) and t["np"].iloc[0] == 250.0        # 「1,000」は数として読めない（そのまま欠け）
    assert (t["fnp"].iloc[1], t["nx"].iloc[1], t["np"].iloc[1]) == (33.0, 44.0, 55.0)      # 連結が無ければ単体
    assert (t["fnp"].iloc[3], t["np"].iloc[3]) == (5.0, -3.0)             # 連結があれば連結
    assert t["no"].tolist() == ["7", "8", "", ""]


def test_a_table_without_a_needed_field_stops_and_names_it():
    raw = pd.DataFrame([row("2020-08-07", Q1, fnp=1)]).drop(columns=["CurFYEn"])
    with pytest.raises(J.Stop, match=r"決算期の終わり（CurFYEn）.*ある項目: DiscDate、DiscTime"):
        F.table(raw)
    t = F.table(pd.DataFrame([row("2020-08-07", Q1, fnp=1)]).drop(columns=["DiscTime", "NxFNP", "NP"]))   # 無くても作れる項目
    assert t["sec"].isna().all() and t["nx"].isna().all() and t["np"].isna().all() and t["no"].tolist() == [""]


# --------------------------------------------------------------------------- 変化率（8.2 の 6）
def test_a_forecast_is_compared_with_the_last_one_for_the_same_fiscal_period():
    e = ev([
        row("2020-05-12", FY, fy="2020-03-31", nx=100, np_=80),           # 本決算: 来期の予想 100 ÷ 今期の実績 80
        row("2020-08-07", Q1, fnp=100),                                   # 前の期の本決算の「来期の予想」が、最初の「直前の予想」
        row("2020-09-30", REV, fnp=110),
        row("2020-11-06", Q2, fnp=110),
        row("2021-02-05", Q3, fnp=99),
        row("2021-05-12", FY, fnp=99, nx=120, np_=100),
        row("2021-08-06", Q1, fy="2022-03-31", fnp=126),
    ])
    assert e["kind"].tolist() == [4, 1, 5, 2, 3, 4, 1]
    assert e["rev"].tolist() == pytest.approx([0.25, 0.0, 0.10, 0.0, -0.10, 0.20, 0.05])
    assert (e["why"] == "").all() and not e["corr"].any()
    assert (e["rev"] >= F.UP).tolist() == [True, False, True, False, False, True, True]      # ちょうど 5% は事象


def test_another_fiscal_period_or_another_company_is_never_the_previous_forecast():
    e = ev([
        row("2020-08-07", Q1, fnp=100),
        row("2020-08-07", Q1, fnp=50, code=B),
        row("2020-11-06", Q2, fy="2022-03-31", fnp=200),                  # 別の決算期の予想（比べる相手が無い）
        row("2020-11-06", Q2, fnp=60, code=B),
        row("2021-02-05", Q3, fnp=100),
    ])
    a, b = e[e["code"] == A], e[e["code"] == B]
    assert np.isnan(a["rev"].iloc[0]) and np.isnan(a["rev"].iloc[1]) and a["rev"].iloc[2] == 0.0
    assert a["why"].tolist() == ["直前の予想が無い", "直前の予想が無い", ""]
    assert np.isnan(b["rev"].iloc[0]) and b["rev"].iloc[1] == pytest.approx(0.20)


def test_the_change_is_cut_at_100_percent_and_needs_a_previous_forecast_that_is_not_zero():
    e = ev([
        row("2020-08-07", Q1, fnp=10),
        row("2020-09-01", REV, fnp=50),                                   # +400% → +100%
        row("2020-10-01", REV, fnp=-100),                                 # −300% → −100%
        row("2020-11-06", Q2, fnp=-50),                                   # 赤字が半分に: (−50 − (−100)) ÷ |−100| ＝ +50%
        row("2020-12-01", REV, fnp=0),                                    # 赤字が 0 に: (0 − (−50)) ÷ |−50| ＝ +100%
        row("2021-01-05", REV, fnp=30),                                   # 直前の予想が 0
        row("2021-02-05", Q3, fnp=""),                                    # 今回の予想が無い（直前の予想は 30 のまま）
        row("2021-03-01", REV, fnp=33),
    ])
    assert e["rev"].tolist()[:5] == pytest.approx([np.nan, 1.0, -1.0, 0.5, 1.0], nan_ok=True)
    assert np.isnan(e["rev"].iloc[5]) and np.isnan(e["rev"].iloc[6]) and e["rev"].iloc[7] == pytest.approx(0.10)
    assert e["why"].tolist() == ["直前の予想が無い", "", "", "", "", "直前の予想が 0", "今回の予想が無い", ""]
    both = ev([row("2020-08-07", Q1, fnp=""), row("2020-05-12", FY, fy="2020-03-31", code=B)])
    assert both["why"].tolist() == ["今回の予想が無い", "来期の予想が無い"]   # 今回と直前の両方が無いときは、今回のほうを理由にする


def test_the_annual_statement_compares_the_next_forecast_with_this_years_result():
    e = ev([
        row("2020-05-12", FY, fy="2020-03-31", fnp=70, nx=105, np_=100),
        row("2020-05-13", FY, fy="2020-03-31", nx=90, np_=-60, code=B),   # 赤字から黒字: (90 − (−60)) ÷ 60 → +100% にそろえる
        row("2021-05-12", FY, nx="", np_=100),
        row("2021-05-13", FY, nx=50, np_="", code=B),
        row("2022-05-12", FY, fy="2022-03-31", nx=50, np_=0),
        row("2022-08-05", Q1, fy="2023-03-31", fnp=55),                   # 前の本決算の来期の予想 50 が、直前の予想
    ])
    a, b = e[e["code"] == A], e[e["code"] == B]
    assert a["rev"].iloc[0] == pytest.approx(0.05) and b["rev"].iloc[0] == 1.0     # 本決算の「今期の予想」（70）は使わない
    assert a["why"].tolist() == ["", "来期の予想が無い", "今期の実績が 0", ""] and b["why"].tolist() == ["", "今期の実績が無い"]
    assert a["rev"].iloc[3] == pytest.approx(0.10)


def test_a_missing_next_forecast_does_not_wipe_the_one_already_known():
    e = ev([
        row("2020-05-12", FY, fy="2020-03-31", nx=100, np_=90),
        row("2020-06-01", REV, fnp=120),                                  # 次の期（2021-03）の予想を 120 に
        row("2020-08-07", Q1, fnp=""),                                    # 予想を書かない短信は、直前の予想を消さない
        row("2020-11-06", Q2, fnp=132),
    ])
    assert e["rev"].tolist()[:2] == pytest.approx([1 / 9, 0.20]) and np.isnan(e["rev"].iloc[2]) and e["rev"].iloc[3] == pytest.approx(0.10)
    e = ev([
        row("2020-04-01", REV, fy="2021-03-31", fnp=100),                 # 本決算の前に、次の期の予想が分かっていた
        row("2020-05-12", FY, fy="2020-03-31", nx="", np_=90),            # 来期の予想を書かない本決算も、消さない
        row("2020-08-07", Q1, fnp=110),
    ])
    assert e["rev"].iloc[2] == pytest.approx(0.10)


# --------------------------------------------------------------------------- 訂正（8.2 の 6・8.4 の R2）
def _corrected() -> list[dict]:
    return [
        row("2020-08-07", Q1, fnp=100),
        row("2020-11-06", Q2, fnp=120),
        row("2020-12-01", "1QFinancialStatements_Consolidated_IFRS", fnp=100),    # 第 1 四半期の出し直し（古い予想のまま）
        row("2021-02-05", Q3, fnp=120),
        row("2021-05-12", FY, nx=130, np_=100),
        row("2021-06-01", FY, nx=90, np_=100),                            # 本決算の出し直し
        row("2021-08-06", Q1, fy="2022-03-31", fnp=130),
    ]


def test_a_second_statement_for_the_same_period_is_skipped_as_a_correction():
    e = ev(_corrected())
    assert e["corr"].tolist() == [False, False, True, False, False, True, False]
    assert e["why"].tolist() == ["直前の予想が無い", "", F.SKIPPED, "", "", F.SKIPPED, ""]
    assert np.isnan(e["rev"].iloc[2]) and np.isnan(e["rev"].iloc[5])       # 事象にしない
    assert e["rev"].iloc[3] == 0.0 and e["rev"].iloc[6] == 0.0             # 「直前の予想」にも使わない（古い値に戻さない）


def test_with_corrections_the_rows_are_read_as_they_come():
    e = ev(_corrected(), corrections=True)
    assert e["corr"].tolist() == [False, False, True, False, False, True, False] and not (e["why"] == F.SKIPPED).any()
    assert e["rev"].tolist()[1:] == pytest.approx([0.20, -1 / 6, 0.20, 0.30, -0.10, 130 / 90 - 1])   # 出し直しで戻った予想から、にせの引き上げ


def test_revisions_are_never_corrections_and_other_documents_do_not_count():
    e = ev([
        row("2020-08-07", Q1, fnp=100),
        row("2020-09-01", REV, fnp=110),
        row("2020-09-02", "DividendForecastRevision", fnp=999),           # 配当予想の修正は、事象にも「直前の予想」にも使わない
        row("2020-09-03", "OtherPeriodFinancialStatements_Consolidated_JP", fnp=999),   # 変則決算も
        row("2020-10-01", REV, fnp=121),                                  # 同じ決算期の 2 つ目の修正は、訂正ではない
        row("2020-11-06", Q2, fnp=121),
    ])
    assert e["kind"].tolist() == [1, 5, 5, 2] and not e["corr"].any()
    assert e["rev"].tolist()[1:] == pytest.approx([0.10, 0.10, 0.0])


def test_rows_without_a_readable_fiscal_period_or_day_are_left_out():
    e = ev([
        row("2020-08-07", Q1, fnp=100),
        row("2020-09-01", REV, fy="", fnp=200),                           # 決算期が読めない: 事象にも「直前の予想」にもならない
        row("", REV, fnp=300),                                            # 開示日が読めない: 表に入れない
        row("2020-09-03", REV, fnp=400, code=""),
        row("2020-10-01", REV, fnp=105),
    ])
    assert len(e) == 3 and e["why"].tolist() == ["直前の予想が無い", "決算期が読めない", ""]
    assert e["rev"].iloc[2] == pytest.approx(0.05)


# --------------------------------------------------------------------------- 読む順（開示の日・時刻）
def test_rows_are_read_by_day_and_time_whatever_the_order_in_the_files():
    rows = [
        row("2020-11-06", Q2, fnp=130, time="15:00:00"),
        row("2020-11-06", REV, fnp=120, time="11:00:00"),
        row("2020-08-07", Q1, fnp=100),
        row("2020-11-06", REV, fnp=110, time=""),                         # 時刻なしは、その日の最後
        row("2020-11-05", REV, fnp=100, time="16:00:00"),
    ]
    e = ev(rows)
    assert e["fnp"].tolist() == [100.0, 100.0, 120.0, 130.0, 110.0]
    assert e["rev"].tolist()[1:] == pytest.approx([0.0, 0.20, 130 / 120 - 1, 110 / 130 - 1])
    assert ev(rows[::-1])["rev"].tolist()[1:] == pytest.approx(e["rev"].tolist()[1:])


def test_at_the_same_time_the_revision_is_read_before_the_statement():
    rows = [row("2020-08-07", Q1, fnp=100), row("2020-11-06", Q2, fnp=110, DiscNo="1"), row("2020-11-06", REV, fnp=110, DiscNo="2")]
    for order in (rows, rows[::-1]):
        e = ev(order)
        assert e["kind"].tolist() == [1, 5, 2] and e["rev"].tolist()[1:] == pytest.approx([0.10, 0.0])   # 引き上げは、修正の開示に付く
    two = ev([rows[0], row("2020-11-06", REV, fnp=120, DiscNo="9"), row("2020-11-06", REV, fnp=110, DiscNo="3")])
    assert two["fnp"].tolist() == [100.0, 110.0, 120.0]                   # 同じ種類どうしは、開示の番号の順


# --------------------------------------------------------------------------- 判断の日（8.2 の 6）
def test_the_decision_day_is_that_day_until_1300_and_the_next_trading_day_after():
    index = pd.DatetimeIndex(["2020-08-06", "2020-08-07", "2020-08-11", "2020-08-12"])           # 8・9 日は週末、10 日は祝日
    times = {"09:00:00": 1, "13:00:00": 1, "13:00:01": 2, "15:30:00": 2, "": 2, "x": 2}
    e = ev([row("2020-08-07", REV, fnp=i + 1, time=t, code=f"{i}0") for i, t in enumerate(times)])
    d = F.decide(e, index, [f"{i}0" for i in range(len(times))])
    assert d["pos"].tolist() == list(times.values()) and d["j"].tolist() == list(range(len(times)))
    assert d["late"].tolist() == [False, False, True, True, True, True] and d["next"].tolist() == d["late"].tolist()
    e = ev([row("2020-08-08", REV, fnp=1, time="10:00:00"), row("2020-08-10", REV, fnp=2, time="15:00:00", code=B),
            row("2020-08-12", REV, fnp=3, time="12:00:00", code="30"), row("2020-08-12", REV, fnp=4, time="13:30:00", code="40"),
            row("2020-08-05", REV, fnp=5, time="18:00:00", code="50"), row("2020-08-07", REV, fnp=6, code="99")])
    d = F.decide(e, index, [A, B, "30", "40", "50"])
    assert d["code"].tolist() == [A, B, "30", "50"]                       # 先の営業日が無い開示・表に無い会社は除く
    assert d["pos"].tolist() == [2, 2, 3, 0] and d["late"].tolist() == [False, True, False, True]
    assert d["next"].tolist() == [True, True, False, True]                # 休みの日の朝の開示も、買えるのは次の営業日（R1 に入る）
    assert not d["cross"].any()
    index = pd.DatetimeIndex(["2020-12-30", "2021-01-04", "2021-01-29", "2021-02-01"])
    e = ev([row("2020-12-30", REV, fnp=1, time="12:00:00"),               # その日（同じ月）
            row("2020-12-30", REV, fnp=2, code=B),                        # 15:00 → 次の営業日は、次の年の 1 月
            row("2021-01-29", REV, fnp=3, code="30"),                     # 15:00 → 2 月 1 日
            row("2021-01-30", REV, fnp=4, time="10:00:00", code="40"),    # 土曜の朝 → 2 月 1 日
            row("2021-01-04", REV, fnp=5, code="50")])                    # 15:00 → 次の営業日も 1 月
    d = F.decide(e, index, [A, B, "30", "40", "50"])
    assert d["pos"].tolist() == [0, 1, 3, 3, 2] and d["cross"].tolist() == [False, True, True, True, False]   # 判断の日が、開示の日とは別の月


def test_the_first_day_a_statement_can_move_the_price_follows_the_close_of_that_day():
    index = pd.DatetimeIndex(["2024-10-31", "2024-11-01", "2024-11-05", "2024-11-06", "2024-11-07", "2024-11-08"])   # 2・3 日は週末、4 日は祝日
    cases = [("2024-11-01", "14:59:59", 1, False), ("2024-11-01", "15:00:00", 2, True), ("2024-11-01", "15:29:00", 2, True),   # 引けが 15:00 の日
             ("2024-11-05", "15:00:00", 2, False), ("2024-11-05", "15:29:59", 2, False), ("2024-11-05", "15:30:00", 3, True),  # 引けが 15:30 になった日から
             ("2024-11-02", "10:00:00", 2, False), ("2024-11-04", "16:00:00", 2, True), ("2024-11-07", "10:00", 4, False),      # 休みの日の開示は、次の取引の日
             ("2024-11-06", "09:00:00", 3, False)]
    codes = [f"{i}0" for i in range(len(cases))]
    e = ev([row(day, Q2, fy="2025-03-31", fnp=1, time=time, code=c) for (day, time, _, _), c in zip(cases, codes)])
    s = F.statements(e, index, codes)
    assert s["code"].tolist() == codes and s["j"].tolist() == list(range(len(cases))) and (s["drop"] == "").all()
    assert s["t0"].tolist() == [c[2] for c in cases] and s["after"].tolist() == [c[3] for c in cases]
    assert {"date", "sec", "kind"} <= set(s.columns) and s["kind"].eq(2).all()


def test_statements_that_cannot_be_used_say_why():
    index = pd.DatetimeIndex(["2024-10-31", "2024-11-01", "2024-11-05", "2024-11-06", "2024-11-07", "2024-11-08"])
    fy = "2025-03-31"
    e = ev([
        row("2024-11-05", Q2, fy=fy, fnp=1, time="10:00:00", code="10"),                      # 使う
        row("2024-11-06", Q2, fy=fy, fnp=2, time="10:00:00", code="10"),                      # 同じ決算期・同じ四半期の 2 つ目: 訂正とみなす
        row("2024-11-05", REV, fy=fy, fnp=3, time="10:00:00", code="20"),                     # 業績予想の修正は、決算短信ではない（表に入れない）
        row("2024-11-05", "DividendForecastRevision", fy=fy, fnp=3, time="10:00:00", code="20"),
        row("2024-11-05", Q2, fy="", fnp=4, time="10:00:00", code="30"),                      # 決算期が読めない
        row("2024-11-05", Q2, fy=fy, fnp=5, time="", code="40"),                              # 時刻が無い
        row("2024-11-05", Q2, fy=fy, fnp=5, time="x", code="41"),                             # 時刻が読めない
        row("2024-11-05", Q2, fy=fy, fnp=6, time="10:00:00", code="99"),                      # 表に無い会社
        row("2024-10-31", Q2, fy=fy, fnp=7, time="09:00:00", code="50"),                      # 買う日（前の取引の日）が表に無い
        row("2024-11-07", Q2, fy=fy, fnp=8, time="16:00:00", code="60"),                      # t0 は最後の日: 売る日が表に無い
        row("2024-11-08", Q2, fy=fy, fnp=8, time="16:00:00", code="61"),                      # t0 が表の後
        row("2024-11-07", Q2, fy=fy, fnp=9, time="14:00:00", code="70"),                      # 使う（t0 は最後の 1 つ前）
        row("2024-11-01", Q2, fy=fy, fnp=1, time="15:10:00", code="80"),                      # 15:00 の後 → 11/05
        row("2024-11-05", FY, fy="2024-09-30", nx=1, np_=1, time="09:00:00", code="80"),      # 同じ会社・同じ t0 の 2 つ目（別の決算期の本決算）
        row("2024-11-01", Q1, fy="2026-03-31", fnp=1, time="15:05:00", code="80"),            # 同じ会社・同じ t0 の 3 つ目: 使うのは、先に出たもの
    ])
    codes = ["10", "20", "30", "40", "41", "50", "60", "61", "70", "80"]
    s = F.statements(e, index, codes)
    got = {(c, k, d): (why, t0) for c, k, d, why, t0 in zip(s["code"], s["kind"], s["date"].dt.strftime("%m-%d"), s["drop"], s["t0"])}
    assert got == {("10", 2, "11-05"): ("", 2), ("10", 2, "11-06"): (F.SKIPPED, -1), ("30", 2, "11-05"): (F.NO_FY, -1),
                   ("40", 2, "11-05"): (F.NO_TIME, -1), ("41", 2, "11-05"): (F.NO_TIME, -1), ("99", 2, "11-05"): (F.NO_NAME, -1),
                   ("50", 2, "10-31"): (F.NO_DAYS, -1), ("60", 2, "11-07"): (F.NO_DAYS, -1), ("61", 2, "11-08"): (F.NO_DAYS, -1),
                   ("70", 2, "11-07"): ("", 4), ("80", 1, "11-01"): ("", 2), ("80", 2, "11-01"): (F.TWICE, 2), ("80", 4, "11-05"): (F.TWICE, 2)}
    assert len(s) == 13 and s["j"].tolist().count(-1) == 1                 # 業績予想の修正と、使わない種類の行は入らない
    assert (F.NO_FY, F.NO_TIME, F.NO_NAME, F.NO_DAYS, F.TWICE) == ("決算期が読めない", "時刻が無い", "表に無い会社", "前後の取引の日が表に無い", "同じ会社・同じ日の 2 つ目")
    both = ev([row("2024-11-05", Q2, fy="", fnp=4, time="", code="30"), row("2024-11-05", Q2, fy=fy, fnp=4, time="", code="99"),
               row("2024-10-31", Q2, fy=fy, fnp=4, time="09:00:00", code="98")])
    b = F.statements(both, index, codes)
    assert dict(zip(b["code"], b["drop"])) == {"30": F.NO_FY, "99": F.NO_TIME, "98": F.NO_NAME}   # 理由が 2 つあるときは、先に見る方（決算期 → 時刻 → 会社 → 日）
    with_corr = F.events(F.table(pd.DataFrame([row("2024-11-05", Q2, fy=fy, fnp=1, time="10:00:00", code="10"),
                                               row("2024-11-06", Q2, fy=fy, fnp=2, time="10:00:00", code="10")]).astype(str)), corrections=True)
    assert F.statements(with_corr, index, codes)["drop"].tolist() == ["", ""]           # 訂正を飛ばさずに読んだ表を渡せば、訂正も使う（S-J7 では渡さない）
    assert len(F.statements(e.iloc[:0], index, codes)) == 0


def test_the_day_tables_mark_what_happened_for_each_company_and_decision_day():
    index = pd.bdate_range("2020-08-03", "2021-06-30")
    e = ev([
        row("2020-08-07", Q1, fnp=100, time="12:00:00"),
        row("2020-08-31", REV, fnp=100),                                  # 月末の 15:00 の修正だが、0%（引き上げではない: cross に入れない）
        row("2020-11-06", Q2, fnp=110, time="12:00:00"),                  # 期中の短信で +10%（その日の判断）
        row("2020-12-01", "1QFinancialStatements_Consolidated_IFRS", fnp=300, time="12:00:00"),   # 訂正とみなす: どの表にも入らない
        row("2021-01-12", REV, fnp=121),                                  # 修正で +10%（次の日の判断）
        row("2021-05-12", FY, nx=200, np_=100, time="12:00:00"),          # 本決算で +100%
        row("2021-05-12", REV, fnp=121, time="12:00:00"),                 # 同じ日の修正は 0%（引き上げではない）
        row("2020-08-07", Q1, fnp=80, code=B),
        row("2020-11-06", Q2, fnp=84, code=B, time="12:00:00"),           # ちょうど +5% は事象
        row("2021-02-05", Q3, fnp=87, code=B, time="12:00:00"),           # +3.6% は事象ではない
        row("2021-03-31", REV, fnp=100, code=B),                          # 月末の 15:00 の修正で +15%（判断は 4 月 1 日）
    ])
    d = F.decide(e, index, [A, B])
    T = F.day_tables(d, (len(index), 2))
    at = lambda day: index.get_loc(pd.Timestamp(day))
    cells = lambda m: sorted(zip(*map(list, np.nonzero(m))))
    assert set(T) == {"has", "up", "annual", "interim", "revision", "next", "cross"} and all(v.shape == (len(index), 2) for v in T.values())
    assert cells(T["has"]) == sorted([(at("2020-08-07"), 0), (at("2020-09-01"), 0), (at("2020-11-06"), 0), (at("2021-01-13"), 0), (at("2021-05-12"), 0),
                                      (at("2020-08-10"), 1), (at("2020-11-06"), 1), (at("2021-02-05"), 1), (at("2021-04-01"), 1)])
    assert cells(T["up"]) == [(at("2020-11-06"), 0), (at("2020-11-06"), 1), (at("2021-01-13"), 0), (at("2021-04-01"), 1), (at("2021-05-12"), 0)]
    assert cells(T["annual"]) == [(at("2021-05-12"), 0)]
    assert cells(T["interim"]) == [(at("2020-11-06"), 0), (at("2020-11-06"), 1), (at("2021-01-13"), 0), (at("2021-04-01"), 1)]
    assert cells(T["revision"]) == [(at("2021-01-13"), 0), (at("2021-04-01"), 1)] and cells(T["next"]) == cells(T["revision"])
    assert cells(T["cross"]) == [(at("2021-04-01"), 1)]                   # 引き上げのうち、判断の日が開示の次の月になったもの
    assert (at("2021-02-05"), 1) in cells(F.day_tables(d, (len(index), 2), up=0.03)["up"])     # 線を下げれば、+3.6% も入る


# --------------------------------------------------------------------------- 取ったファイルから
def test_the_fetched_files_are_read_for_one_plan_and_only_the_recorded_days(tmp_path):
    from tests import test_survivorship as T

    w = T.Files(tmp_path, "premium")
    w.put("fins", "2020-08-07", [row("2020-08-07", Q1, fnp=100, Sales="1"), row("2020-08-07", Q1, fnp=50, code=B, Sales="2")])
    w.put("fins", "2020-11-06", [{"DisclosedDate": "2020-11-05", "LocalCode": A, "TypeOfDocument": Q2, "CurrentFiscalYearEndDate": "2021-03-31",
                                   "ForecastProfit": "110"},
                                  {"DisclosedDate": "2020-11-06", "LocalCode": B, "TypeOfDocument": Q2, "CurrentFiscalYearEndDate": "2021-03-31",
                                   "ForecastProfit": "50"}])
    w.empty("fins", "2020-11-09")
    w.save()
    J._write_day(tmp_path, "fins", "2020-12-01", [row("2020-12-01", REV, fnp=999)])           # 記録に無いファイル
    said: list[str] = []
    t, info = F.load(tmp_path, log=said.append)
    assert len(t) == 4 and list(t.columns) == F.COLUMNS and info["plan"] == "premium" and info["days"] == 2
    assert info["names"]["fy"] == "CurFYEn" and info["names"]["time"] == "DiscTime" and info["names"]["fnp_nc"] is None
    assert info["odd_dates"] == ["2020-11-06"]                            # 行の開示日が、ファイルの日と違う行が 1 つでもある日
    assert F.events(t)["rev"].tolist()[1] == pytest.approx(0.10)          # 項目の名前が日によって違っても、同じ形になる
    w.put("fins", "2021-02-05", [{"DiscDate": "2021-02-05", "Code": A, "DocType": Q3, "FNP": "1"}])
    w.save()
    with pytest.raises(J.Stop, match=r"2021-02-05 の財務に、要る項目が無い: 決算期の終わり"):
        F.load(tmp_path)
    w.put("fins", "2021-02-05", [row("2021-02-05", Q3, fnp=1)], plan="free")
    w.save()
    with pytest.raises(J.Stop, match="プラン"):
        F.load(tmp_path)
    assert len(F.load(tmp_path, plan="premium")[0]) == 4
