"""配当金のデータの読み方と、「取れた」と読む 3 つの線（docs/survivorship.md 8.2 の 4・8.8 の 68・69）。作ったデータだけ。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot import dividends as D
from tests import test_survivorship as T


def row(code: str, ex: str, rate, fr: str = "1", stat: str = "1", ref: str = "", ca: str | None = None, time: str = "15:00",
        day: str = "2024-02-01") -> dict:
    return {"PubDate": day, "PubTime": time, "Code": code, "RefNo": ref, "StatCode": stat, "FRCode": fr, "DivRate": rate,
            "RecDate": ex, "ExDate": ex, "CARefNo": ref if ca is None else ca, "PayDate": "-"}


def _table(rows: list[dict], drop: tuple[str, ...] = ()) -> tuple[pd.DataFrame, dict]:
    parts = [D.rows(part.drop(columns=list(drop)), day) for day, part in pd.DataFrame(rows, dtype=str).groupby("PubDate")]
    return D.table(pd.concat(parts, ignore_index=True))


# --------------------------------------------------------------------------- 読み込み
def test_only_the_days_of_the_plan_are_read_and_the_names_are_reported(tmp_path):
    w = T.Files(tmp_path, "premium")
    w.put(D.KIND, "2024-02-01", [row("10010", "2024-03-28", "25.5", ref="R1"), row("10020", "20240328", "-", fr="2", ref="R2", time="9:05")])
    w.put(D.KIND, "2024-02-02", [row(" 10010 ", "2024-09-27", "", ref=" R3 ", day="2024-02-02")])     # 前後の空白は落とす
    w.put(D.KIND, "2024-02-05", [row("99990", "2024-03-28", "1", ref="R9", day="2024-02-05")], plan="free")      # 別のプランの残りは読まない
    w.empty(D.KIND, "2024-02-06")
    w.put("bars", "2024-02-01", [T.bar("2024-02-01", "10010", 100.0)])
    t, info = D.load(w.save(), plan="premium")
    assert list(t.columns) == D.COLUMNS and len(t) == 3 and info["days"] == 2 and info["rows"] == 3 and info["plan"] == "premium"
    assert t["code"].tolist() == ["10010", "10020", "10010"] and t["day"].tolist() == [pd.Timestamp("2024-02-01")] * 2 + [pd.Timestamp("2024-02-02")]
    assert t["ex"].tolist()[:2] == [pd.Timestamp("2024-03-28")] * 2 and t["sec"].tolist()[:2] == [15 * 3600, 9 * 3600 + 300]
    assert t["amount"].iloc[0] == 25.5 and t["amount"].iloc[1:].isna().all()                # 「-」（未定）と空は、金額が無い
    assert t["ref"].tolist() == ["R1", "R2", "R3"] and t["ca"].tolist() == ["R1", "R2", "R3"]
    assert info["names"] == {"code": "Code", "ex": "ExDate", "amount": "DivRate", "fr": "FRCode", "stat": "StatCode", "ref": "RefNo",
                             "ca": "CARefNo", "time": "PubTime", "pub": "PubDate"}
    assert info["missing"] == [] and info["odd_dates"] == []
    assert "2 日分・3 行" in D.names_line(info) and "会社 Code・権利落ちの日 ExDate・1 株の金額 DivRate" in D.names_line(info)
    assert "見つからない" not in D.names_line(info)


def test_the_long_names_are_read_too_and_missing_fields_are_named(tmp_path):
    w = T.Files(tmp_path, "premium")
    long = {"AnnouncementDate": "2024-02-02", "AnnouncementTime": "15:30", "LocalCode": "10010", "ReferenceNumber": "R1", "StatusCode": "01",
            "ForecastResultCode": "02", "GrossDividendRate": "30", "ExDividendDate": "2024-03-28", "CAReferenceNumber": "R1"}
    w.put(D.KIND, "2024-02-01", [long])
    w.put(D.KIND, "2024-02-02", [{"Code": "10020", "Amount": "5"}])                             # 権利落ちの日も金額も、知らない名前
    t, info = D.load(w.save())
    assert info["names"]["amount"] == "GrossDividendRate" and info["names"]["ca"] == "CAReferenceNumber" and info["missing"] == []
    assert info["names"]["time"] == "AnnouncementTime" and t.iloc[0]["sec"] == 15 * 3600 + 1800
    assert info["names"]["code"] == "LocalCode"                                                 # 名前は、最初に見つかったものを出す
    assert info["odd_dates"] == ["2024-02-01"]                                                  # 行の開示の日が、取った日と違う
    assert t.iloc[0][["code", "amount", "fr", "stat", "ref", "ca"]].tolist() == ["10010", 30.0, "2", "1", "R1", "R1"]   # 区分の "01" は "1"
    assert t.iloc[1]["code"] == "10020" and pd.isna(t.iloc[1]["ex"]) and np.isnan(t.iloc[1]["amount"]) and pd.isna(t.iloc[1]["ca"])
    w2 = T.Files(tmp_path / "b", "premium")
    w2.put(D.KIND, "2024-02-01", [{"Code": "10020", "ExDate": "2024-03-28", "PubTime": "15:00"}])
    info2 = D.load(w2.save())[1]
    assert info2["missing"] == ["amount"] and "見つからない項目: 1 株の金額・決定か予想か" in D.names_line(info2)
    w4 = T.Files(tmp_path / "d", "premium")                                                     # 1 行でも開示の日が違えば、その日を数える
    w4.put(D.KIND, "2024-02-01", [row("10010", "2024-03-28", "1", ref="R1"), row("10020", "2024-03-28", "1", ref="R2", day="2024-01-31")])
    w4.put(D.KIND, "2024-02-02", [row("10010", "2024-09-27", "1", ref="R3", day="2024-02-02")])
    assert D.load(w4.save())[1]["odd_dates"] == ["2024-02-01"]
    w3 = T.Files(tmp_path / "c", "premium")
    w3.put("bars", "2024-02-01", [T.bar("2024-02-01", "10010", 100.0)])
    t3, info3 = D.load(w3.save())
    assert len(t3) == 0 and list(t3.columns) == D.COLUMNS and info3["days"] == 0 and info3["missing"] == list(D.MUST)
    assert "項目の実際の名前: 無い" in D.names_line(info3)


# --------------------------------------------------------------------------- 足す配当の表（8.8 の 68）
def test_a_revision_replaces_its_notice_and_a_deletion_removes_it():
    div, c = _table([
        row("10010", "2024-03-28", "20", ref="A1", time="16:00"),                                # 元の通知
        row("10010", "2024-03-28", "25", stat="2", ref="A2", ca="A1", time="09:00", day="2024-02-05"),   # 訂正（後の日。時刻は早い）→ こちらを使う
        row("10020", "2024-03-28", "10", ref="B1"),
        row("10020", "2024-03-28", "10", stat="3", ref="B2", ca="B1", day="2024-02-06"),         # 削除 → 無かったものにする
        row("10030", "2024-03-28", "7", ref="C2", time="15:00"),                                 # 同じ日の中は、時刻の順
        row("10030", "2024-03-28", "8", stat="2", ref="C1", ca="C2", time="16:00"),
        row("10040", "2024-03-28", "4", stat="2", ref="D2", ca="D1", time=""),                   # 時刻が同じ（無い）なら、番号の順（並びの順ではない）
        row("10040", "2024-03-28", "3", ref="D1", time=""),
        row("10050", "2024-03-28", "9", stat="3", ref="E2", ca="E1", day="2024-01-31"),          # 削除の後に、同じまとまりで出し直し → 後の行を使う
        row("10050", "2024-03-28", "6", stat="2", ref="E3", ca="E1", day="2024-02-01"),
    ])
    assert div[["code", "amount"]].values.tolist() == [["10010", 25.0], ["10030", 8.0], ["10040", 4.0], ["10050", 6.0]]
    assert div["ex_date"].tolist() == [pd.Timestamp("2024-03-28")] * 4 and div["result"].all() and div["amount"].dtype == float
    assert c == {"rows": 10, "threads": 5, "deleted": 1, "usable": 4, "keys": 4, "with_result": 4, "forecast_only": 0, "summed": 0,
                 "many_forecasts": 0, "first": pd.Timestamp("2024-03-28"), "last": pd.Timestamp("2024-03-28")}


def test_results_on_one_day_are_added_and_forecasts_are_not():
    div, c = _table([
        row("10010", "2024-03-28", "20", ref="A1"), row("10010", "2024-03-28", "5", ref="A2"),   # 期末と記念: 決定が 2 つ → 足す
        row("10010", "2024-03-28", "99", fr="2", ref="A3", day="2024-02-05"),                    # 決定があれば、予想は使わない（後から届いても）
        row("10010", "2024-03-28", "98", fr="2", ref="A4", day="2024-02-06"),                    # （予想が 2 つあっても、「予想が 2 つ以上あった組」に数えない）
        row("10020", "2024-03-28", "10", fr="2", ref="B1"),                                      # 予想だけ: いちばん後の 1 つ
        row("10020", "2024-03-28", "12", fr="2", ref="B2", day="2024-02-05"),
        row("10020", "2024-09-27", "11", fr="2", ref="B3"),                                      # 別の権利落ちの日は、別の組
        row("10030", "2024-03-28", "-", ref="C1"), row("10030", "2024-03-28", "", ref="C2"),     # 未定・空は使わない
        row("10030", "未定", "5", ref="C3"), row("", "2024-03-28", "5", ref="C4"),               # 日が読めない・会社が無い行も使わない
        row("10030", "2024-03-28", "-3", ref="C5"),                                              # 負の数は、金額として読まない
        row("10040", "2024-03-28", "0", ref="D1"),                                               # 0 円は使う（足しても変わらない）
        row("10050", "2024-03-28", "4", fr="", ref="E1"),                                        # 区分が空の行は、決定ではない
    ])
    assert div.values.tolist() == [["10010", pd.Timestamp("2024-03-28"), 25.0, True], ["10020", pd.Timestamp("2024-03-28"), 12.0, False],
                                   ["10020", pd.Timestamp("2024-09-27"), 11.0, False], ["10040", pd.Timestamp("2024-03-28"), 0.0, True],
                                   ["10050", pd.Timestamp("2024-03-28"), 4.0, False]]
    assert (c["threads"], c["deleted"], c["usable"], c["keys"]) == (14, 0, 9, 5)
    assert (c["with_result"], c["forecast_only"], c["summed"], c["many_forecasts"]) == (2, 3, 1, 1)
    assert (c["first"], c["last"]) == (pd.Timestamp("2024-03-28"), pd.Timestamp("2024-09-27"))


def test_without_the_linking_fields_every_row_stands_alone():
    rows = [row("10010", "2024-03-28", "20", ref="A1"), row("10010", "2024-03-28", "25", stat="2", ref="A2", ca="A1", day="2024-02-05"),
            row("10020", "2024-03-28", "10", fr="2", ref="B1"), row("10020", "2024-03-28", "10", stat="3", fr="2", ref="B2", ca="B1", day="2024-02-06")]
    div, c = _table(rows, drop=("CARefNo",))                     # 元の通知の番号が無い: 訂正をつなげない（決定は 2 つとも足す）。削除は、その行だけ
    assert div[["code", "amount", "result"]].values.tolist() == [["10010", 45.0, True], ["10020", 10.0, False]]
    assert (c["threads"], c["deleted"], c["summed"]) == (4, 1, 1)
    same = [row("10010", "2024-03-28", "20", ref="A1"), row("10010", "2024-03-28", "5", ref="A1")]
    div, c = _table(same, drop=("CARefNo",))                     # （自分の番号が同じでも、つなげない）
    assert div["amount"].tolist() == [25.0] and c["threads"] == 2
    div, c = _table(rows, drop=("StatCode",))                    # 新規・訂正・削除の項目が無い: 削除を見分けない（後の行を使う）
    assert div[["code", "amount"]].values.tolist() == [["10010", 25.0], ["10020", 10.0]] and (c["threads"], c["deleted"]) == (2, 0)
    div, c = _table(rows[:2] + [row("10030", "2024-03-28", "8", fr="2", ref="C1"), row("10030", "2024-03-28", "9", fr="2", ref="C2", day="2024-02-05")],
                    drop=("FRCode",))                            # 決定か予想かの項目が無い: 組ごとに、いちばん後の 1 つ
    assert div.values.tolist() == [["10010", pd.Timestamp("2024-03-28"), 25.0, False], ["10030", pd.Timestamp("2024-03-28"), 9.0, False]]
    div, c = _table([row("10010", "2024-03-28", "20", ref="", ca=""), row("10010", "2024-03-28", "5", ref="", ca="")])   # 番号が空の行も、1 行ずつ
    assert div["amount"].tolist() == [25.0] and c["threads"] == 2
    div, c = _table([row("10010", "2024-03-28", "20", ref="A1", ca=""), row("10010", "2024-03-28", "5", stat="2", ref="A1", ca="")])   # 空なら自分の番号
    assert div["amount"].tolist() == [5.0] and c["threads"] == 1


def test_an_empty_table_and_a_table_without_any_usable_row():
    div, c = D.table(pd.DataFrame(columns=D.COLUMNS))
    assert list(div.columns) == ["code", "ex_date", "amount", "result"] and len(div) == 0
    assert c["rows"] == 0 and c["keys"] == 0 and c["first"] is None
    div, c = _table([row("10010", "2024-03-28", "-", ref="A1"), row("10020", "2024-03-28", "5", stat="3", ref="B1")])
    assert list(div.columns) == ["code", "ex_date", "amount", "result"] and len(div) == 0 and div["ex_date"].dtype.kind == "M"
    assert (c["rows"], c["threads"], c["deleted"], c["usable"], c["keys"], c["first"], c["last"]) == (2, 2, 1, 0, 0, None, None)


# --------------------------------------------------------------------------- 「取れた」の線（8.2 の 4・8.8 の 69）
CODES = [f"{i:04d}0" for i in range(1, 21)]                      # 20 社。前の 10 社が「今の 490 社に入る会社」
NOW = np.array([True] * 10 + [False] * 10)


def _pit(first: str = "2008-05-01", last: str = "2011-03-31") -> pd.DataFrame:
    idx = pd.bdate_range(first, last)
    return pd.DataFrame(True, index=idx, columns=CODES)


def _good(pit: pd.DataFrame, skip: tuple = ()) -> pd.DataFrame:
    """どの会社も、毎年 3・6・9・12 月の 25 日に配当（決定）。通知は、その 20 日前。skip ＝ 配当の無い（会社, 権利落ちの年）。"""
    rows = []
    for y in range(pit.index[0].year, pit.index[-1].year + 1):
        for m in (3, 6, 9, 12):
            ex = pd.Timestamp(year=y, month=m, day=25)
            if not pit.index[0] <= ex <= pit.index[-1]:
                continue
            day = f"{ex - pd.Timedelta(days=20):%Y-%m-%d}"
            rows += [{**row(c, f"{ex:%Y-%m-%d}", "10", ref=f"{c}-{y}-{m}", day=day)} for c in CODES if (c, y) not in skip]
    return pd.DataFrame(rows, dtype=str)


def _reach(raw: pd.DataFrame, pit: pd.DataFrame, now=NOW) -> dict:
    t = pd.concat([D.rows(part, day) for day, part in raw.groupby("PubDate")], ignore_index=True)
    return D.reach(t, D.table(t)[0], pit, now)


def test_all_three_lines_are_met_by_a_complete_set():
    pit = _pit()
    got = _reach(_good(pit), pit)
    assert got["ok"] and got["one"] and got["two"] and got["three"]
    assert got["rows"] == {2008: (60, 60), 2009: (80, 80), 2010: (80, 80), 2011: (20, 20)}
    assert got["names"] == {2009: (10, 10, 10, 10), 2010: (10, 10, 10, 10)}         # 12 か月そろった年だけ（2008 年は 5 月から、2011 年は 3 月まで）
    assert (got["first"], got["last"]) == (pd.Timestamp("2008-06-25"), pd.Timestamp("2011-03-25"))


def test_the_first_line_counts_the_rows_of_the_members_of_that_year():
    pit = _pit()
    raw = _good(pit)
    bad = raw.copy()
    y09 = bad["PubDate"].str.startswith("2009")
    bad.loc[bad.index[y09][:4], "DivRate"] = "-"                                    # 2009 年の 80 行のうち 4 行が未定: 95% ちょうど → 届く
    got = _reach(bad, pit)
    assert got["rows"][2009] == (80, 76) and got["one"] and got["ok"]
    member = pit.copy()
    member.loc[member.index.year == 2009, CODES[5]] = False                         # その年に対象でなかった会社の行は、数えない（4 行とも読める行）
    got = _reach(bad, member)
    assert got["rows"][2009] == (76, 72) and not got["one"]                         # 72/76 ＝ 94.7% → 届かない
    bad.loc[bad.index[y09][4], "ExDate"] = ""                                       # 5 行目: 75/80 ＝ 93.75% → 届かない
    got = _reach(bad, pit)
    assert got["rows"][2009] == (80, 75) and not got["one"] and not got["ok"] and got["two"] and got["three"]
    out = raw.copy()                                                                # 対象でない会社の行は、数えない（中身が読めなくても）
    extra = pd.DataFrame([row("99990", "", "-", ref=f"X{i}", day="2009-03-05") for i in range(30)], dtype=str)
    assert _reach(pd.concat([out, extra], ignore_index=True), pit)["one"]
    member.loc[member.index.year == 2009, CODES[5]] = True
    member.loc[member.index.year == 2009, CODES[0]] = False                         # 読めない行のある会社を外すと、その行も数えない
    assert _reach(bad, member)["rows"][2009] == (76, 72)
    none = raw[~raw["PubDate"].str.startswith("2010")]                              # 1 年でも行が無ければ、届かない
    got = _reach(none, pit)
    assert got["rows"][2010] == (0, 0) and not got["one"]
    late = _pit("2009-01-01")                                                       # 表が 2009 年から: 2008 年の行が無い → 届かない
    assert _reach(_good(late), late)["rows"][2008] == (0, 0) and not _reach(_good(late), late)["one"]
    deleted = pd.concat([raw, pd.DataFrame([row(CODES[0], "2009-03-25", "10", stat="3", ref="DEL", ca=f"{CODES[0]}-2009-3", day="2009-03-06")],
                                           dtype=str)], ignore_index=True)
    assert _reach(deleted, pit)["rows"][2009] == (81, 81)                            # 訂正・削除の行も、返ってきた行として数える


def test_the_second_line_compares_the_two_groups_of_companies():
    pit = _pit()
    skip = {(c, 2010) for c in CODES[:2]} | {(c, 2010) for c in CODES[10:11]}       # 2010 年: 今の会社 8/10、ほかの会社 9/10 → 80%・差 10 ポイント
    got = _reach(_good(pit, skip), pit)
    assert got["names"][2010] == (10, 8, 10, 9) and got["two"] and got["ok"]
    got = _reach(_good(pit, skip | {(CODES[2], 2010)}), pit)                        # 今の会社 7/10 → 届かない
    assert got["names"][2010] == (10, 7, 10, 9) and not got["two"] and not got["ok"] and got["one"] and got["three"]
    got = _reach(_good(pit, {(c, 2010) for c in CODES[:3] + CODES[10:12]}), pit)    # 7/10 と 8/10: 差は 10 ポイントでも、80% に届かない
    assert got["names"][2010] == (10, 7, 10, 8) and not got["two"]
    got = _reach(_good(pit, {(c, 2010) for c in CODES[:2] + CODES[10:13]}), pit)    # 8/10 と 7/10: 入らない会社の側でも同じ
    assert got["names"][2010] == (10, 8, 10, 7) and not got["two"]
    got = _reach(_good(pit, {(c, 2010) for c in CODES[10:12]}), pit)                # 10/10 と 8/10: 差 20 ポイント → 届かない
    assert got["names"][2010] == (10, 10, 10, 8) and not got["two"]
    got = _reach(_good(pit, {(CODES[10], 2010)}), pit)                              # 10/10 と 9/10: 差 10 ポイントちょうど → 届く
    assert got["names"][2010] == (10, 10, 10, 9) and got["two"]
    got = _reach(_good(pit, {(c, 2010) for c in CODES[:2]}), pit)                   # 8/10 と 10/10: 差 20 ポイント（向きが逆でも）→ 届かない
    assert not got["two"]
    assert not _reach(_good(pit), pit, now=np.array([True] * 20))["two"]            # どちらかの会社が 1 社も無い年は、届かない
    assert not _reach(_good(pit), pit, now=np.array([False] * 20))["two"]
    short = _pit("2008-05-01", "2009-09-30")                                        # 12 か月そろった年が無い → 届かない
    got = _reach(_good(short), short)
    assert got["names"] == {} and not got["two"] and got["one"] and got["three"]
    eleven = _pit("2008-05-01", "2010-11-30")                                       # 11 か月の年は、そろった年に数えない
    assert list(_reach(_good(eleven), eleven)["names"]) == [2009]
    early = _pit("2008-01-01", "2011-03-31")                                        # 2008 年は、12 か月あっても見ない（2009 年から）
    assert list(_reach(_good(early), early)["names"]) == [2009, 2010]
    member = pit.copy()
    member.loc[member.index.year == 2010, CODES[:2]] = False                        # その年に対象でなかった会社は、母数に入れない
    got = _reach(_good(pit, {(c, 2010) for c in CODES[:2]}), member)
    assert got["names"][2010] == (8, 8, 10, 10) and got["two"]
    member = pit.copy()
    member.loc[member.index.year == 2010, CODES[10:12]] = False                     # （入らない会社の側でも同じ）
    got = _reach(_good(pit, {(c, 2010) for c in CODES[10:12]}), member)
    assert got["names"][2010] == (10, 10, 8, 8) and got["two"]
    fc = _good(pit)                                                                 # 予想だけの配当も、「ある」と数える。未定は数えない
    m = (fc["Code"] == CODES[0]) & fc["PubDate"].str.startswith("2010")
    fc.loc[m, "FRCode"] = "2"
    assert _reach(fc, pit)["names"][2010] == (10, 10, 10, 10)
    fc.loc[m, "DivRate"] = "-"
    assert _reach(fc, pit)["names"][2010] == (10, 9, 10, 10)


def test_the_third_line_needs_the_whole_period():
    pit = _pit()
    raw = _good(pit)
    late = raw[raw["ExDate"] >= "2009-01-01"]                                       # 途中からしか無い → 届かない（2008 年の行も無いので、線 1 も）
    got = _reach(late, pit)
    assert not got["three"] and got["first"] == pd.Timestamp("2009-03-25")
    pit2 = _pit("2008-05-01", "2011-04-28")                                         # 最後の月（2011-04）に権利落ちの日が無い → 届かない
    got = _reach(_good(pit2), pit2)
    assert not got["three"] and got["one"] and got["two"] and not got["ok"] and got["last"] == pd.Timestamp("2011-03-25")
    edge = pd.concat([raw, pd.DataFrame([row(CODES[0], "2008-07-01", "1", ref="EDGE", day="2008-06-20")], dtype=str)], ignore_index=True)
    edge = edge[~(edge["ExDate"] < "2008-07-01")]                                   # 最初が 2008-07-01 ちょうど: 「より前」ではない → 届かない
    assert _reach(edge, pit)["first"] == pd.Timestamp("2008-07-01") and not _reach(edge, pit)["three"]
    early = pd.DataFrame([row("99990", "2008-06-25", "1", ref="OUT", day="2008-06-05")], dtype=str)
    got = _reach(pd.concat([edge, early], ignore_index=True), pit)                  # 対象でない会社の古い行では、届かない
    assert not got["three"] and got["first"] == pd.Timestamp("2008-07-01")
    early["Code"] = CODES[0]
    assert _reach(pd.concat([edge, early], ignore_index=True), pit)["three"]         # 対象の会社の 2008-06 の行があれば、届く
    first = pd.concat([raw, pd.DataFrame([row(CODES[0], "2011-03-01", "1", ref="M1", day="2011-02-20")], dtype=str)], ignore_index=True)
    first = first[first["ExDate"] <= "2011-03-01"]                                  # 最後が、最後の月の 1 日ちょうど → 届く
    assert _reach(first, pit)["three"] and _reach(first, pit)["last"] == pd.Timestamp("2011-03-01")
    nothing = D.reach(pd.DataFrame(columns=D.COLUMNS), D.table(pd.DataFrame(columns=D.COLUMNS))[0], pit, NOW)
    assert not nothing["ok"] and not nothing["one"] and not nothing["two"] and not nothing["three"] and nothing["first"] is None


# --------------------------------------------------------------------------- 点検に出す行
def test_the_lines_show_counts_and_the_weakest_year():
    pit = _pit()
    raw = _good(pit, {(c, 2010) for c in CODES[:2]})
    t = pd.concat([D.rows(part, day) for day, part in raw.groupby("PubDate")], ignore_index=True)
    div, c = D.table(t)
    info = {"days": 6, "rows": len(t), "names": D.resolve(raw.columns), "missing": [], "odd_dates": []}
    L, W = D.describe(info, c, D.reach(t, div, pit, NOW))
    assert W == [] and len(L) == 5 and L[0] == D.names_line(info)
    assert L[1] == ("- 読み方（8.8 の 68）: 通知のまとまり 232（うち削除 0）・使う行 232・会社と権利落ちの日の組 232（決定のある組 232・予想だけの組 0・"
                    "決定が 2 つ以上あって足した組 0・予想が 2 つ以上あった組 0）。権利落ちの日: 2008-06-25〜2011-03-25")
    assert L[2].endswith("どの年も 95% 以上）: 届く。いちばん低い年 2008: 100.0%")
    assert L[3].endswith("差が 10 ポイント以内）: 届かない。そろった年 2009〜2010。いちばん低い年 2010: 今の 490 社に入る会社 80.0%（8／10）・入らない会社 100.0%（10／10）")
    assert L[4] == "- 「取れた」の線 3（期間。対象の会社の権利落ちの日が、2008-07 より前から最後の月まである）: 届く。2008-06-25〜2011-03-25"
    late = raw[~raw["PubDate"].str.startswith(("2008", "2009"))]
    t2 = pd.concat([D.rows(part, day) for day, part in late.groupby("PubDate")], ignore_index=True)
    L2, _ = D.describe(info, D.table(t2)[1], D.reach(t2, D.table(t2)[0], pit, NOW))
    assert "届かない。いちばん低い年 2010: 100.0%。行の無い年 2（2008〜2009）" in L2[2]
    short = _pit("2008-05-01", "2009-09-30")
    L3, _ = D.describe(info, c, D.reach(t, div, short, NOW))
    assert L3[3].endswith("届かない。12 か月そろった年（2009 年から）が無い")
    none = D.reach(pd.DataFrame(columns=D.COLUMNS), D.table(pd.DataFrame(columns=D.COLUMNS))[0], pit, NOW)
    L4, W4 = D.describe(info, D.table(pd.DataFrame(columns=D.COLUMNS))[1], none)
    assert "権利落ちの日: –〜–" in L4[1] and L4[4].endswith("届かない。–〜–") and "行の無い年 4（2008〜2011）" in L4[2] and W4 == []


def test_the_lines_warn_about_double_counting_and_odd_days():
    info = {"days": 1, "rows": 1, "names": dict.fromkeys(D.FIELDS, "x"), "missing": [], "odd_dates": []}
    got = {"ok": False, "one": False, "two": False, "three": False, "rows": {}, "names": {}, "first": None, "last": None}
    c = {"rows": 0, "threads": 0, "deleted": 0, "usable": 0, "keys": 40, "with_result": 40, "forecast_only": 0, "summed": 2, "many_forecasts": 0,
         "first": None, "last": None}
    assert D.describe(info, c, got)[1] == []                                        # 40 組のうち 2 組: 5% ちょうど → ⚠ は出ない
    W = D.describe(info, {**c, "summed": 3}, got)[1]
    assert len(W) == 1 and W[0].startswith("⚠ 決定が 2 つ以上あって足した組が、決定のある組の 5% より多い（3／40）")
    L = D.describe(info, {**c, "threads": 1234, "deleted": 2, "usable": 7, "keys": 6, "with_result": 5, "forecast_only": 4, "summed": 0,
                          "many_forecasts": 1}, {**got, "one": True, "rows": {2008: (10, 10)}})[0]
    assert L[1] == ("- 読み方（8.8 の 68）: 通知のまとまり 1,234（うち削除 2）・使う行 7・会社と権利落ちの日の組 6（決定のある組 5・予想だけの組 4・"
                    "決定が 2 つ以上あって足した組 0・予想が 2 つ以上あった組 1）。権利落ちの日: –〜–")
    assert "）: 届く。いちばん低い年 2008: 100.0%" in L[2] and "）: 届かない。" in L[3] and "）: 届かない。" in L[4]      # 線ごとに、その線の届く・届かない
    L = D.describe(info, c, {**got, "three": True})[0]
    assert "）: 届かない" in L[2] and "）: 届かない。" in L[3] and "）: 届く。" in L[4]
    L = D.describe(info, c, {**got, "two": True})[0]
    assert "）: 届かない" in L[2] and "）: 届く。" in L[3] and "）: 届かない。" in L[4]
    odd = [f"2024-02-{d:02d}" for d in range(1, 8)]
    W = D.describe({**info, "odd_dates": odd}, c, got)[1]
    assert len(W) == 1 and "配当金のファイル 7 日（2024-02-01、2024-02-02、2024-02-03、2024-02-04、2024-02-05 ほか）" in W[0]
    assert " ほか" not in D.describe({**info, "odd_dates": odd[:5]}, c, got)[1][0]
