"""確かめ直しの計算の部品（docs/survivorship.md 8.7 の 1〜4）の試験。J-Quants にはつながず、同じ形の作り物のファイルだけを使う。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import survivorship as S

ROOT = Path(__file__).resolve().parents[1]
HOLIDAY, SPLIT, LAST_C, NO_TRADE, FIRST_F = "2024-02-12", "2024-02-15", "2024-02-20", "2024-01-18", "2024-02-01"
LISTS = ("2024-01-31", "2024-02-29", "2024-03-29")
A, B, C, D, E, F, G = "10010", "10020", "10030", "10040", "10050", "130A0", "25935"
SCALE = {"2024-01-31": {A: "TOPIX Core30", B: "TOPIX Large70", C: "TOPIX Mid400", D: "TOPIX Small 1", E: "-", G: "-"},
         "2024-02-29": {A: "TOPIX Core30", B: "TOPIX Large70", D: "TOPIX Mid400", E: "-", F: "TOPIX Mid400", G: "-"},
         "2024-03-29": {A: "TOPIX Core30", B: "TOPIX Large70", D: "TOPIX Mid400", E: "-", F: "TOPIX Mid400", G: "-"}}


class Files:
    """取得の道具と同じ形（<種類>/<日>.csv.gz と state.json）で、作り物を置く。"""

    def __init__(self, root: Path, plan: str = "premium"):
        self.root, self.plan, self.state = Path(root), plan, {"version": 1, "items": {}}

    def put(self, kind: str, day: str, rows: list[dict], plan: str | None = None, dates: list[str] | None = None) -> None:
        J._write_day(self.root, kind, day, rows)
        self.state["items"].setdefault(kind, {})[day] = {"status": 200, "rows": len(rows), "pages": 1, "plan": plan or self.plan,
                                                         "dates": dates or [day]}

    def empty(self, kind: str, day: str) -> None:
        self.state["items"].setdefault(kind, {})[day] = {"status": 200, "rows": 0, "pages": 1, "plan": self.plan}

    def save(self) -> Path:
        J.save_state(self.root, self.state)
        return self.root


def bar(day: str, code: str, close: float | None, factor: float = 1.0, adj: float | None = None, volume: float = 1000.0) -> dict:
    """日足の 1 行。始値は終値より 1 円安い。値段の無い日（取引なし）は close=None。"""
    if close is None:
        return {"Date": day, "Code": code, "O": None, "H": None, "L": None, "C": None, "Vo": 0, "Va": 0, "AdjFactor": factor,
                "AdjO": None, "AdjH": None, "AdjL": None, "AdjC": None, "AdjVo": 0}
    k = (close if adj is None else adj) / close
    return {"Date": day, "Code": code, "O": close - 1, "H": close, "L": close - 1, "C": close, "Vo": volume, "Va": close * volume,
            "AdjFactor": factor, "AdjO": (close - 1) * k, "AdjH": close * k, "AdjL": (close - 1) * k, "AdjC": close * k, "AdjVo": volume / k}


def world(root: Path, plan: str = "premium", adjusted: bool = True) -> Files:
    """7 社・3 か月。B は 2 月 15 日に 1 株を 2 株に分ける。C は 2 月 20 日を最後に消える。D は 2 月末の一覧から TOPIX500 に入る。
    E は 1 月 18 日に取引が無い。F は 2 月 1 日に上場する。G は末尾が 0 でないコード。2 月 12 日は休み。"""
    w = Files(root, plan)
    days = [f"{t:%Y-%m-%d}" for t in pd.bdate_range("2024-01-04", "2024-03-29")]
    for i, day in enumerate(days):
        if day == HOLIDAY:
            w.empty("bars", day)
            w.empty("fins", day)
            continue
        rows = [bar(day, A, 1000.0 + i)]
        pre = 2000.0 + 2 * i                                           # B の、分ける前の株で見た値段
        rows.append(bar(day, B, pre if day < SPLIT else pre / 2, factor=0.5 if day == SPLIT else 1.0, adj=pre / 2 if adjusted else None))
        if day <= LAST_C:
            rows.append(bar(day, C, 300.0 - i))
        rows.append(bar(day, D, 500.0 + i))
        rows.append(bar(day, E, None if day == NO_TRADE else 800.0 + i))
        if day >= FIRST_F:
            rows.append(bar(day, F, 1500.0 + i))
        rows.append(bar(day, G, 700.0))
        w.put("bars", day, rows)
        w.put("fins", day, [{"DiscDate": day, "DiscTime": "15:00:00", "Code": A, "DocType": "FYFinancialStatements_Consolidated_JP",
                             "CurFYEn": "2024-03-31", "NP": "100", "FNP": "110", "NxFNP": "", "FSales": "1", "FOP": "1", "FEPS": "1"},
                            {"DiscDate": day, "DiscTime": "11:30:00", "Code": D, "DocType": "EarnForecastRevision",
                             "CurFYEn": "2024-03-31", "NP": "", "FNP": "55", "NxFNP": "", "FSales": "1", "FOP": "1", "FEPS": "1"}])
    for day in LISTS:
        w.put("master", day, [{"Date": day, "Code": c, "CoName": f"会社{c}", "ScaleCat": s, "Mkt": "0111", "MktNm": "プライム"}
                              for c, s in SCALE[day].items()])
    w.save()
    return w


# --------------------------------------------------------------------------- 読み込み
def test_the_panel_has_one_row_per_trading_day_and_one_column_per_company(tmp_path):
    p = S.load_panel(world(tmp_path).root, log=None)
    assert p.plan == "premium"
    assert pd.Timestamp(HOLIDAY) not in p.close.index and p.close.index[0] == pd.Timestamp("2024-01-04")
    assert len(p.close) == len(pd.bdate_range("2024-01-04", "2024-03-29")) - 1
    assert list(p.close.columns) == sorted([A, B, C, D, E, F, G])                 # コードは文字のまま（英字つきも）
    assert p.close.at[pd.Timestamp("2024-01-04"), A] == 1000.0 and p.open.at[pd.Timestamp("2024-01-04"), A] == 999.0
    before = pd.Timestamp("2024-02-14")
    assert p.raw.at[before, B] == pytest.approx(2 * p.close.at[before, B])       # 調整前は分ける前の値段、調整後は半分
    assert p.factor.at[pd.Timestamp(SPLIT), B] == 0.5 and p.factor.at[before, B] == 1.0
    assert np.isnan(p.close.at[pd.Timestamp("2024-02-21"), C]) and np.isfinite(p.close.at[pd.Timestamp(LAST_C), C])
    assert np.isnan(p.close.at[pd.Timestamp(NO_TRADE), E]) and np.isnan(p.close.at[pd.Timestamp("2024-01-31"), F])
    assert p.value.at[pd.Timestamp("2024-01-04"), A] == pytest.approx(1000.0 * 1000.0)
    assert p.closed == [] and p.doubles == 0


def test_the_panel_reads_only_the_days_the_record_lists_and_only_one_plan(tmp_path):
    w = world(tmp_path)
    J._write_day(w.root, "bars", "2024-04-01", [bar("2024-04-01", A, 9999.0)])    # 記録に無いファイル（前のプランの残りなど）
    p = S.load_panel(w.root, log=None)
    assert p.close.index[-1] == pd.Timestamp("2024-03-29")
    w.put("bars", "2024-04-01", [bar("2024-04-01", A, 9999.0)], plan="free")      # プランの違う回が混ざった
    w.save()
    with pytest.raises(J.Stop, match="プラン"):
        S.load_panel(w.root, log=None)
    assert S.load_panel(w.root, plan="premium", log=None).close.index[-1] == pd.Timestamp("2024-03-29")


def test_the_panel_is_kept_and_read_again_when_the_record_changes(tmp_path, monkeypatch):
    w = world(tmp_path)
    first = S.load_panel(w.root, log=None)
    read = J.read_day
    monkeypatch.setattr(J, "read_day", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ファイルを読み直した")))
    again = S.load_panel(w.root, log=None)
    pd.testing.assert_frame_equal(first.close, again.close)
    pd.testing.assert_frame_equal(first.volume, again.volume)
    assert again.plan == "premium" and again.closed == []
    monkeypatch.setattr(J, "read_day", read)
    w.put("bars", "2024-04-01", [bar("2024-04-01", A, 1234.0)])
    w.save()
    assert S.load_panel(w.root, log=None).close.at[pd.Timestamp("2024-04-01"), A] == 1234.0


def test_the_kept_panel_is_built_again_when_the_way_of_building_changes(tmp_path, monkeypatch):
    w = world(tmp_path)
    S.load_panel(w.root, log=None)
    monkeypatch.setattr(S, "PANEL_VERSION", S.PANEL_VERSION + 1)                   # 作り方を変えたら、古い置き場は使わない
    monkeypatch.setattr(J, "read_day", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("読み直した")))
    with pytest.raises(RuntimeError, match="読み直した"):
        S.load_panel(w.root, log=None)


def test_a_day_when_almost_nothing_traded_is_left_out_and_double_rows_are_counted(tmp_path):
    w = world(tmp_path)
    day = "2024-03-05"
    w.put("bars", day, [bar(day, c, None) for c in (A, B, D, E, F)] + [bar(day, G, 700.0), bar(day, G, 700.0)])
    w.save()
    p = S.load_panel(w.root, log=None)
    assert pd.Timestamp(day) not in p.close.index and p.closed == [day]
    assert p.doubles == 1


def test_a_missing_price_column_stops_with_the_names_it_found(tmp_path):
    w = world(tmp_path)
    day = "2024-03-29"
    w.put("bars", day, [{"Date": day, "Code": A, "C": 1.0, "O": 1.0}])
    w.save()
    with pytest.raises(J.Stop, match="AdjC"):
        S.load_panel(w.root, log=None)


# --------------------------------------------------------------------------- その時点の対象
def _members(root: Path):
    p = S.load_panel(root, log=None)
    lists, skipped = S.month_lists(root)
    return p, lists, skipped, S.topix500(lists, p.close.index, p.close.columns)


def test_a_list_is_used_from_the_first_trading_day_of_the_next_month(tmp_path):
    _, lists, skipped, m = _members(world(tmp_path).root)
    assert sorted(lists) == list(LISTS) and skipped == []
    assert not m[m.index < "2024-02-01"].to_numpy().any()                         # 最初の一覧（1 月末）より前は、対象が無い
    feb, mar = m[(m.index >= "2024-02-01") & (m.index < "2024-03-01")], m[m.index >= "2024-03-01"]
    assert feb[[A, B, C]].to_numpy().all() and not feb[[D, E, F, G]].to_numpy().any()
    assert mar[[A, B, D, F]].to_numpy().all() and not mar[[C, E, G]].to_numpy().any()
    # 2 月末の一覧で入った D は、2 月の最後の日（一覧の日）にはまだ対象でない。次の月の一覧を先に使うと、ここが変わる
    assert not m.at[pd.Timestamp("2024-02-29"), D] and m.at[pd.Timestamp("2024-03-01"), D]
    assert m.at[pd.Timestamp("2024-02-28"), C]                                    # 消えた後も、その月の間は一覧のとおり対象のまま


def test_a_month_without_a_usable_list_keeps_the_one_before(tmp_path):
    w = world(tmp_path)
    w.put("master", "2024-02-29", [{"Date": "2024-03-01", "Code": c, "ScaleCat": s} for c, s in SCALE["2024-02-29"].items()],
          dates=["2024-03-01"])                                                    # 返ってきた行の日付が指定と違う一覧は使わない
    w.save()
    _, lists, skipped, m = _members(w.root)
    assert skipped == ["2024-02-29"] and sorted(lists) == ["2024-01-31", "2024-03-29"]
    mar = m[m.index >= "2024-03-01"]
    assert mar[[A, B, C]].to_numpy().all() and not mar[[D, F]].to_numpy().any()


def test_the_current_companies_are_matched_by_dropping_the_last_zero():
    got = S.current_members([A, F, G, "99990"], ["1001.T", "130A.T", "2593.T", "7203.T"])
    assert got.tolist() == [True, True, False, False]


def test_list_sizes_count_each_category_and_the_500(tmp_path):
    _, lists, _, _ = _members(world(tmp_path).root)
    sizes = S.list_sizes(lists)
    assert sizes.loc["2024-01-31", "topix500"] == 3 and sizes.loc["2024-02-29", "topix500"] == 4
    assert sizes.loc["2024-01-31", "TOPIX Small 1"] == 1 and sizes.loc["2024-02-29", "-"] == 2


# --------------------------------------------------------------------------- リターン
def _frame(values: dict[str, list]) -> pd.DataFrame:
    return pd.DataFrame(values, index=pd.bdate_range("2024-01-08", periods=len(next(iter(values.values())))), dtype=float)


def test_a_day_without_trade_counts_as_no_move_and_a_share_that_left_as_cash():
    n = np.nan
    close = _frame({"x": [100, 110, n, 121, 121], "gone": [50, 55, n, n, n], "new": [n, n, 10, 11, 12]})
    open_ = _frame({"x": [99, 105, n, 115, 121], "gone": [50, 52, n, n, n], "new": [n, n, 9, 10, 12]})
    r = S.returns(open_, close)
    assert r["cc"]["x"].tolist()[1:] == pytest.approx([0.10, 0.0, 0.10, 0.0])     # 取引の無い日は 0、次の日は前の終値から
    assert r["night"]["x"].tolist()[1:] == pytest.approx([0.05, 0.0, 115 / 110 - 1, 0.0])
    assert r["day"]["x"].tolist() == pytest.approx([100 / 99 - 1, 110 / 105 - 1, 0.0, 121 / 115 - 1, 0.0])
    assert r["cc"]["gone"].tolist()[1:] == pytest.approx([0.10, 0.0, 0.0, 0.0])    # 最後の終値で手仕舞い、その後は現金
    assert np.isnan(r["cc"]["x"].iloc[0]) and r["cc"]["new"].isna().tolist() == [True, True, True, False, False]
    assert r["priced"]["x"].tolist() == [False, True, False, True, True]          # その日に本物の値段があり、前の終値もある日
    assert not r["priced"]["gone"].iloc[2:].any() and r["priced"]["new"].tolist() == [False, False, False, True, True]


def test_a_code_that_comes_back_after_a_long_silence_is_a_different_company():
    """同じコードが、長い空きの後に別の会社に使われることがある。前の会社の値段とは、つなげない。"""
    n = np.nan
    gap = S.GAP
    reused = [100.0, 101.0] + [n] * (gap + 1) + [500.0, 505.0]                   # 空きが GAP より 1 日長い → 別の会社
    halted = [100.0, 101.0] + [n] * gap + [111.1, 111.1, 111.1]                  # 空きがちょうど GAP → 同じ会社（前の終値からの値動き）
    close = _frame({"reused": reused, "halted": halted})
    r = S.returns(close, close)
    back = gap + 3                                                                 # reused に値段が戻った行
    assert np.isnan(r["cc"]["reused"].iloc[back]) and not r["priced"]["reused"].iloc[back]      # 戻った日は「初めての日」と同じ
    assert r["cc"]["reused"].iloc[back + 1] == pytest.approx(0.01) and r["priced"]["reused"].iloc[back + 1]
    assert r["cc"]["reused"].iloc[2:gap + 2].eq(0).all() and r["cc"]["reused"].iloc[gap + 2:back].isna().all()   # GAP 日は現金、その先は無い
    assert r["cc"]["halted"].iloc[gap + 2] == pytest.approx(0.10) and r["priced"]["halted"].iloc[gap + 2]
    start = S.spell_starts(close)
    assert start[:, 0].tolist() == [0] * back + [back, back] and set(start[:, 1]) == {0}
    assert S.spell_starts(_frame({"late": [n, n, 5.0, n, 6.0]}))[:, 0].tolist() == [-1, -1, 2, 2, 2]
    div = pd.DataFrame({"code": ["reused"], "ex_date": [close.index[back]], "amount": [5.0]})
    assert S.returns(close, close, close, div)["unplaced"] == 1                    # 配当を割る相手に、前の会社の値段を使わない


def test_a_dividend_goes_into_the_night_and_the_close_to_close_of_the_ex_day_only():
    close = _frame({"x": [100, 100, 98, 98], "y": [200, 200, 200, 200], "z": [np.nan, np.nan, 50, 50]})
    open_ = _frame({"x": [100, 100, 97, 98], "y": [200, 200, 200, 200], "z": [np.nan, np.nan, 50, 50]})
    raw = close * 2                                                                 # 調整前の値段は 2 倍（後で 1 株を 2 株に分けた）
    div = pd.DataFrame({"code": ["x", "x", "y", "zz", "z"], "amount": [4.0, 2.0, 1.0, 1.0, 1.0],
                        "ex_date": ["2024-01-10", "2024-01-10", "2024-01-13", "2024-01-10", "2024-01-10"]})
    r = S.returns(open_, close, raw, div)
    t = pd.Timestamp("2024-01-10")
    assert r["yield"].at[t, "x"] == pytest.approx(6.0 / 200.0)                     # 同じ日の配当は足す。割る相手は前の日の調整前の終値
    assert r["cc_div"].at[t, "x"] == pytest.approx(-0.02 + 0.03) and r["night_div"].at[t, "x"] == pytest.approx(-0.03 + 0.03)
    assert r["cc"].at[t, "x"] == pytest.approx(-0.02) and r["night"].at[t, "x"] == pytest.approx(-0.03)   # 入力に使う列には足さない
    assert (r["yield"].drop(index=t) == 0).all().all() and r["yield"].at[t, "y"] == 0
    assert r["unplaced"] == 3                                                      # 営業日でない権利落ちの日・知らないコード・前の終値が無い
    assert r["yield"].at[t, "z"] == 0 and r["cc_div"]["z"].iloc[3] == 0            # 置けなかった配当で、表をこわさない


def test_the_clip_comes_after_the_dividend_and_the_unclipped_column_is_kept():
    close = _frame({"x": [100, 60, 60], "y": [100, 128, 128]})
    raw = close.copy()
    div = pd.DataFrame({"code": ["y"], "ex_date": ["2024-01-09"], "amount": [5.0]})
    r = S.returns(close, close, raw, div)
    t = pd.Timestamp("2024-01-09")
    assert r["cc"].at[t, "x"] == pytest.approx(-0.30) and r["cc_raw"].at[t, "x"] == pytest.approx(-0.40)
    assert r["cc_div"].at[t, "y"] == pytest.approx(0.30) and r["cc_div_raw"].at[t, "y"] == pytest.approx(0.33)


def test_the_days_left_out_when_dividends_cannot_be_used():
    idx = pd.bdate_range("2024-03-01", "2024-10-31")
    out = S.ex_window(idx)
    days = [f"{t:%m-%d}" for t in idx[out]]
    assert days == ["03-25", "03-26", "03-27", "03-28", "03-29", "04-01", "04-02",
                    "09-24", "09-25", "09-26", "09-27", "09-30", "10-01", "10-02"]


def test_a_table_that_ends_or_starts_inside_the_month_leaves_out_only_the_real_days():
    days = lambda idx: [f"{t:%m-%d}" for t in idx[S.ex_window(idx)]]
    assert days(pd.bdate_range("2026-08-03", "2026-09-04")) == []           # 9 月の途中で終わる表: 最後の 4 行は、月の最後の 5 営業日ではない
    assert days(pd.bdate_range("2026-08-03", "2026-09-28")) == ["09-24", "09-25", "09-28"]   # 平日で数えた最後の 5 日のうち、表にある日だけ
    assert days(pd.bdate_range("2026-08-03", "2026-09-30")) == ["09-24", "09-25", "09-28", "09-29", "09-30"]
    assert days(pd.bdate_range("2026-10-05", "2026-11-30")) == []           # 10 月の途中から始まる表: 最初の 2 行は、月の最初の 2 営業日ではない
    assert days(pd.bdate_range("2026-10-02", "2026-11-30")) == ["10-02"]
    holiday = pd.bdate_range("2018-09-03", "2018-10-31").drop(pd.Timestamp("2018-09-24"))   # 月がそろっていれば、休みの日を飛ばして 5 営業日
    assert days(holiday) == ["09-21", "09-25", "09-26", "09-27", "09-28", "10-01", "10-02"]
    closed = pd.bdate_range("2018-09-03", "2018-10-31").drop(pd.Timestamp("2018-10-02"))    # 月の 2 日目に取引が無ければ、その次の日まで
    assert days(closed)[-2:] == ["10-01", "10-03"]


# --------------------------------------------------------------------------- 調整後の値の向き
def test_adjusted_prices_that_are_right_are_used_as_they_are(tmp_path):
    p = S.load_panel(world(tmp_path).root, log=None)
    got = S.adjust_check(p.raw, p.close, p.factor)
    assert got["splits"] == 1 and got["rate1"] == 1.0 and got["way"] == "f" and got["rate2"] == 1.0 and got["drift"] == 0 and got["ok"]
    open_, close, info = S.adjusted(p)
    assert not info["rebuilt"] and close is p.close and open_ is p.open


def test_adjusted_prices_that_are_wrong_are_built_again_from_the_factor(tmp_path):
    p = S.load_panel(world(tmp_path, adjusted=False).root, log=None)               # 調整後の値が、調整前のまま入っている
    first = S.adjust_check(p.raw, p.close, p.factor)
    assert first["rate1"] == 0.0 and not first["ok"]
    open_, close, info = S.adjusted(p)
    assert info["rebuilt"] and info["way"] == "掛ける" and info["again"]["rate1"] == 1.0
    day, before = pd.Timestamp(SPLIT), pd.Timestamp("2024-02-14")
    assert close.at[before, B] == pytest.approx(p.raw.at[before, B] / 2) and close.at[day, B] == pytest.approx(p.raw.at[day, B])
    assert abs(close.at[day, B] / close.at[before, B] - 1) < 0.01 and open_.at[before, B] == pytest.approx(p.raw_open.at[before, B] / 2)
    assert close[A].equals(p.raw[A])                                               # 分割の無い会社は、調整前のまま


def test_a_factor_written_the_other_way_round_is_recognised(tmp_path):
    p = S.load_panel(world(tmp_path, adjusted=False).root, log=None)
    factor = p.factor.copy()
    factor.at[pd.Timestamp(SPLIT), B] = 2.0
    _, close, way = S.rebuild(p.raw_open, p.raw, factor)
    assert way == "割る" and close.at[pd.Timestamp("2024-02-14"), B] == pytest.approx(p.raw.at[pd.Timestamp("2024-02-14"), B] / 2)
    good = S.load_panel(world(tmp_path / "good").root, log=None)                   # 調整後の値は正しく、係数だけ逆向きに書いてある
    got = S.adjust_check(good.raw, good.close, factor)
    assert got["way"] == "1/f" and got["rate1"] == 1.0 and got["ok"]


def test_a_drift_on_a_day_without_a_split_fails_the_check_and_a_hopeless_factor_stops(tmp_path):
    p = S.load_panel(world(tmp_path).root, log=None)
    adj = p.close.copy()
    adj.loc[adj.index >= "2024-03-01", A] *= 1.02                                  # 分割の無い日に、調整後の値だけがずれた
    got = S.adjust_check(p.raw, adj, p.factor)
    assert got["drift"] == 1 and not got["ok"]
    half = p.close.copy()
    half[[A, D]] = half[[A, D]] / 2                                                # 基準の日が違う（最後の日でも、調整後 ≠ 調整前）
    got = S.adjust_check(p.raw, half, p.factor)
    assert got["rate1"] == 1.0 and got["drift"] == 0 and got["rate2"] == pytest.approx(4 / 6) and not got["ok"]
    bad = S.Panel(**{**p.__dict__, "close": p.raw.copy(), "open": p.raw_open.copy(),
                     "factor": p.factor.mask(p.factor == 0.5, 0.9)})                  # 係数が、値段の飛び（半分）と合わない
    with pytest.raises(J.Stop, match="判定しない"):
        S.adjusted(bad)


def _splits(n: int, big: int = 0, wrong: int = 0) -> S.Panel:
    """n 社が、どれも 3 日目に 1 株を 2 株に分ける（調整後の値は、調整前のまま入っている）。big 社は、その日に本当に 4 割下がり、
    wrong 社は、係数だけがあって、値段は飛んでいない。"""
    days, cols = pd.bdate_range("2024-01-04", periods=5), [f"{10000 + 10 * i}" for i in range(n)]
    raw, factor = np.full((5, n), 1000.0), np.ones((5, n))
    raw[2:], factor[2] = 500.0, 0.5
    raw[2:, :big] = 300.0
    raw[2:, big:big + wrong] = 1000.0
    f = lambda x: pd.DataFrame(x, index=days, columns=cols)
    return S.Panel(plan="premium", open=f(raw), close=f(raw), raw_open=f(raw), raw=f(raw), volume=f(raw), value=f(raw), factor=f(factor))


def test_big_moves_on_split_days_are_told_apart_from_wrong_factors():
    _, close, info = S.adjusted(_splits(200, big=3, wrong=1))
    a = info["again"]
    assert info["rebuilt"] and a["splits"] == 200 and a["rate1"] == pytest.approx(0.98)
    assert a["beyond"] == 4 and a["shrunk"] == 3                                    # 調整で値動きが縮んだ（本当の大きな値動き）3・縮まない（係数か日付の誤り）1
    assert S._splits_note(a) == "分割・併合の日に ±30% を超えて動いた 4 日のうち、調整で値動きが縮んだ 3 日・縮まない 1 日（縮まない日は、係数か日付の誤りのおそれ）"
    assert S._splits_note(S.adjusted(_splits(10))[2]["again"]) == ""


def test_between_the_two_lines_the_calculation_waits_for_a_look_and_below_the_lower_one_it_stops():
    assert S.ADJ_STOP == 0.95 and S.ADJ_OK == 0.99
    assert S.caution(S.adjusted(_splits(200, big=2))[2]) == []                      # 99% ちょうどは、今までどおり通る
    got = S.caution(S.adjusted(_splits(200, big=2, wrong=1))[2])                    # 98.5%: 止めずに、指令役が見る（予行の ⚠）
    assert len(got) == 1 and got[0].startswith("⚠ 調整後の値: 係数から作り直した後の「成り立つ割合」が 98.5% で、99.0% に届かない（95.0% には届いているので、止めない。8.8 の 72）")
    assert got[0].endswith("調整で値動きが縮んだ 2 日・縮まない 1 日（縮まない日は、係数か日付の誤りのおそれ）")
    assert len(S.caution(S.adjusted(_splits(200, wrong=10))[2])) == 1               # 95% ちょうどまでは、止めない
    with pytest.raises(J.Stop, match="94.5%.*95.0% に届かない.*判定しない"):
        S.adjusted(_splits(200, wrong=11))


def test_prices_used_as_they_are_need_no_second_look(tmp_path):
    p = S.load_panel(world(tmp_path).root, log=None)
    assert S.caution(S.adjusted(p)[2]) == []


# --------------------------------------------------------------------------- 点検（数と期間だけ。成績は出さない）
def test_the_check_prints_counts_and_names_only(tmp_path):
    w = world(tmp_path)
    uni = tmp_path / "universe_jp.csv"
    pd.DataFrame({"ticker": ["1001.T", "1002.T", "1004.T", "7203.T"], "name": list("abcd")}).to_csv(uni, index=False)
    lines, warns = S.check(w.root, universe=uni, log=None)
    text = "\n".join(lines)
    assert "プラン premium" in text and "会社 7" in text and "2024-01-04〜2024-03-29" in text
    assert "分割・併合の日 1" in text and "そのまま使う" in text
    assert "TOPIX Mid400" in text and "CurFYEn" in text and "EarnForecastRevision" in text
    assert "今の 490 社" in text and "見つからない 1 社" in text
    assert not any(w in text for w in ("年率", "t 値", "シャープ", "リターン"))               # 成績は出さない
    assert any("TOPIX500 の数" in x for x in warns)                                # 作り物は 3〜4 社なので、500 から大きく外れる
    assert any("取得の記録" in x for x in warns)                                   # 行なしの平日を、別の出所とまだ突き合わせていない


def test_the_check_warns_when_a_member_of_the_500_has_no_price_at_all(tmp_path):
    w = world(tmp_path)
    day = "2024-03-29"
    w.put("master", day, [{"Date": day, "Code": c, "ScaleCat": s} for c, s in {**SCALE[day], "88880": "TOPIX Mid400"}.items()])
    w.save()
    lines, warns = S.check(w.root, universe=tmp_path / "none.csv", log=None)
    assert any("日足に 1 行も無い" in x and "88880" in x for x in warns)
    assert any("戻ってきたコード: 0" in x for x in lines)


def test_the_check_warns_about_double_rows_and_missing_companies_file(tmp_path):
    w = world(tmp_path)
    day = "2024-03-05"
    w.put("bars", day, [bar(day, c, 100.0) for c in (A, A, B, D, E, F, G)])
    w.save()
    _, warns = S.check(w.root, universe=tmp_path / "none.csv", log=None)
    assert any("2 行以上" in x for x in warns) and any("今の 490 社の一覧" in x for x in warns)


# --------------------------------------------------------------------------- コマンド
def _script(name: str = "jq_recheck"):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "jquants.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_command_checks_without_any_network_and_does_not_calculate_yet(tmp_path, capsys, monkeypatch):
    w = world(tmp_path / "jq")
    m = _script()
    monkeypatch.setattr(m, "_getter", lambda: (_ for _ in ()).throw(AssertionError("ネットにつなごうとした")))
    with pytest.raises(SystemExit) as e:
        m.main(["recheck", "--check", "--dir", str(w.root), "--universe", str(tmp_path / "none.csv")])
    out = capsys.readouterr().out
    assert "確かめ直しの点検" in out and "⚠" in out and "⚠" in str(e.value)
    with pytest.raises(SystemExit, match="まだ"):
        m.main(["recheck", "--dir", str(w.root)])
