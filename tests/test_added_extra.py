"""別に取るデータの取得（docs/jquants_added.md 5・6 章）の試験。ネットにはつながず、作り物の応答だけを使う。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot.added import extra as E

NOW = pd.Timestamp("2027-01-20 21:00")
DAYS = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2026-05-11", "2026-06-05") if f"{d:%m-%d}" != "05-20"]      # 5-20 は、平日だが取引の無い日
SECRET = "987654321"                        # 値の目印（画面に出てはいけない）


def basis(root: Path, days=DAYS, plan="premium", more=()) -> Path:
    """もとのデータの取得の記録（取引のあった日と、行なしの平日）だけを置く。"""
    bars = {d: {"status": 200, "rows": 4000, "pages": 1, "plan": plan} for d in days}
    bars |= {f"{d:%Y-%m-%d}": {"status": 200, "rows": 0, "pages": 1, "plan": plan} for d in pd.bdate_range(days[0], days[-1]) if f"{d:%Y-%m-%d}" not in bars}
    J.save_state(root, {"version": 1, "items": {"bars": bars | dict(more)}})
    return root


def answer(path: str, day: str) -> list[dict]:
    """その入口の、その日の応答（使わない項目・使わない行も混ぜる）。"""
    code, who = {"Code": "13010"}, {"CoName": "会社の名前", "Other": SECRET}
    if path == "/fins/details":
        head = {"DiscDate": day, "DiscTime": "15:00:00", **code}
        return [{**head, "DiscNo": "1", "DocType": "FYFinancialStatements_Consolidated_JP",
                 "FS": {"Current assets": SECRET, "Total assets": "5", "Current liabilities": "3", "Gross profit": "2", "Investment securities": "1", "Goodwill": "9"}},
                {**head, "DiscNo": "2", "DocType": "1QFinancialStatements_Consolidated_JP", "FS": {"Current assets": "8"}},
                {**head, "DiscNo": "3", "DocType": "FYFinancialStatements_Consolidated_IFRS", "FS": {"Current assets (IFRS)": "7", "Equity (IFRS)": "1"}}]
    if path == "/fins/earnings-date":
        return [{"PubDate": day, "SchDate": "2026-08-07", "FQName": "1Q", "FYE": "2027-03-31", **code, **who}]
    if path == "/markets/margin-interest":
        return [{"Date": day, **code, "LongVol": 1000.0, "ShrtVol": 5.0, **who}]
    if path == "/markets/short-sale-report":
        return [{"DiscDate": day, "CalcDate": day, **code, "SSName": "A", "SSAddr": "住所", "DICName": "", "DICAddr": "", "FundName": "", "ShrtPosToSO": 0.006,
                 "ShrtPosShares": 1.0, "Notes": "", **who}]
    if path == "/markets/breakdown":
        return [{"Date": day, **code, "LongBuyVa": 3.0, "MrgnBuyNewVa": 2.0, "MrgnBuyCloseVa": 1.0, "LongSellVa": 9.0, **who}]
    if path == "/equities/investor-types":
        return [{"PubDate": "2026-05-14", "StDate": "2026-05-07", "EnDate": "2026-05-08", "Section": s, "FrgnBal": b, "FrgnTot": 9.0}
                for s, b in (("TSEPrime", 5.0), ("TSEStandard", 1.0), ("TokyoNagoya", 7.0))]
    doc = {"DocId": f"S{day}", **code, "EdinetCode": "E1", "DocTypeCode": "120", "SubDate": day, "SubTime": "10:00:00", "PerSt": "2025-04-01", "PerEn": "2026-03-31"}
    if path == "/edinet/major-shareholders":
        hold = [{"Rank": n, "HldrName": f"株主{n}", "HldrAddr": "住所", "ShsHeld": 5, "ShsRatio": 0.6 / n} for n in (1, 2, 3)]
        return [doc | {"FilerName": "会社", "Hldrs": hold}, doc | {"DocId": "half", "DocTypeCode": "160", "Hldrs": hold}, doc | {"DocId": "none", "Hldrs": []}]
    if path == "/edinet/cross-shareholdings":
        part = lambda n, v: {"ListedIss": n, "ListedBookVal": v, "ListedDecIss": 1, "Spec": [{"Name": "相手"}]}
        return [doc | {"Report": part(10, 500), "Largest": part(2, 30), "SecondLargest": None}]
    if path == "/edinet/large-volume-shareholders":
        return [{**doc, "DocTypeCode": "350", "IsrName": "会社", "LargeHldgTypeCode": "1", "DocTitle": title, "ChgRsn": "", "TotalShsRatio": 0.06, "TotalShsRatioLast": None,
                 "Hldrs": [{"HldrName": "株主1", "HldrAddr": "住所"}, {"HldrName": "株主2", "HldrAddr": "住所"}]} for title in ("大量保有報告書", "変更報告書No.3")]
    if path == "/derivatives/bars/daily/options/225":
        return [{"Date": day, "Code": "1", "CM": "2026-06", "Strike": 38000.0, "EmMrgnTrgDiv": "002", "PCDiv": pc, "LTD": "2026-06-11", "SQD": "2026-06-12", "Settle": 100.0,
                 "Theo": 1.0, "IV": 20.0, "UnderPx": 40000.0, "IR": 0.1} for pc in ("1", "2")]
    if path == "/equities/valuation":
        return [{"Date": day, **code, "PER": 10.0, "MktCap": 100.0}]
    raise AssertionError(path)


class Site:
    """作り物の相手。calls ＝ 呼ばれた入口と引数。change で、入口ごとに応答を替える（返り値が None なら、そのまま）。"""

    def __init__(self, change=None):
        self.calls, self.change = [], change

    def __call__(self, path, params):
        self.calls.append((path, dict(params)))
        got = self.change(path, params) if self.change else None
        if got is not None:
            return got
        return 200, json.dumps({"data": answer(path, next(iter(params.values())))}).encode()

    def of(self, name: str) -> list[dict]:
        return [p for path, p in self.calls if path == E.KINDS[name].path]


def client(site) -> J.Client:
    return J.Client(site, interval=J.PLAN_INTERVAL["premium"], sleep=lambda s: None, log=lambda x: None)


def fetch(site, tmp_path, **kw) -> dict:
    main = tmp_path / "main"
    if not main.exists():
        basis(main)
    return E.fetch(client(site), main, tmp_path / "more", now=NOW, log=kw.pop("log", lambda x: None), **kw)


# --------------------------------------------------------------------------- どの日を、どう頼むか
def test_each_kind_asks_its_own_entrance_for_the_right_days(tmp_path):
    site = Site()
    fetch(site, tmp_path)
    weekdays = [f"{d:%Y-%m-%d}" for d in pd.bdate_range(DAYS[0], DAYS[-1])]
    for name in ("details", "earnings", "holders", "cross", "large"):                 # 開示・届出は、平日の全部（取引の無い平日も）
        assert site.of(name) == [{"date": d} for d in weekdays], name
    assert site.of("shorts") == [{"disc_date": d} for d in weekdays]                   # 空売りの報告だけは、引数の名前が違う
    assert site.of("breakdown") == [{"date": d} for d in DAYS]                         # 取引のあった日だけ
    assert site.of("margin") == site.of("options") == [{"date": d} for d in ("2026-05-15", "2026-05-22", "2026-05-29")]   # 週の最後の取引日。データの最後の週は、使わないので取らない
    assert site.of("investors") == [{"from": "2025-12-01", "to": "2026-06-05"}]        # 年に 1 回、期間で
    assert site.of("valuation") == []                                                  # 6 月と 12 月の最後の取引日だけ（このデータには、まだ無い）
    assert {p for p, _ in site.calls} <= {k.path for k in E.KINDS.values()}


def test_the_days_begin_where_each_kind_begins(tmp_path):
    main = basis(tmp_path / "main", [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2008-05-07", "2016-12-30")])
    todo = {name: E.asked(E.KINDS[name], E.traded(main)) for name in E.KINDS}
    assert {k: v[0] for k, v in todo.items() if v} == {"details": "2009-01-13", "earnings": "2014-09-01", "margin": "2012-02-10", "shorts": "2013-11-07", "breakdown": "2015-04-01",
                                                      "investors": "2008", "holders": "2016-06-01", "options": "2016-07-22", "valuation": "2008-12-31"}
    assert todo["cross"] == todo["large"] == [] and todo["valuation"][:3] == ["2008-12-31", "2009-06-30", "2009-12-31"] and todo["investors"][-1] == "2016"
    assert E.params(E.KINDS["investors"], "2008", "2016-12-30") == {"from": "2008-01-16", "to": "2009-01-31"}       # 始まりより前と、データの終わりより後は、頼まない
    assert "2014-12-31" in todo["earnings"] and "2016-12-23" in todo["margin"] and "2016-12-30" not in todo["margin"]


# --------------------------------------------------------------------------- 何を残すか
def test_only_the_items_in_use_are_kept(tmp_path):
    fetch(Site(), tmp_path)
    got = {name: E.load(name, tmp_path / "more", "premium") for name in E.KINDS if name != "valuation"}
    for name, t in got.items():
        assert "Other" not in t and "CoName" not in t and "HldrAddr" not in t and "FilerName" not in t, name
    d = got["details"]
    assert d["DocType"].unique().tolist() == ["FYFinancialStatements_Consolidated_JP", "FYFinancialStatements_Consolidated_IFRS"]      # 本決算だけ
    assert set(json.loads(d["FS"][0])) == {"Current assets", "Current liabilities", "Gross profit", "Investment securities"}
    assert list(got["margin"]) == ["Date", "Code", "LongVol"] and got["margin"]["Code"][0] == "13010"
    h = got["holders"]
    assert h["HldrName"].dropna().unique().tolist() == ["株主1"] and float(h["ShsRatio"][0]) == 0.6 and not h["DocId"].isin(["half"]).any()      # 年の報告書の、いちばん大きい株主だけ
    c = got["cross"].iloc[0]
    assert (c["Report_n"], c["Report_v"], c["Largest_n"], c["Largest_v"]) == ("10", "500", "2", "30") and pd.isna(c["SecondLargest_n"])
    a = got["large"].iloc[0]
    assert json.loads(a["Names"]) == ["株主1", "株主2"] and set(got["large"]) == {"DocId", "Code", "SubDate", "SubTime", "DocTypeCode", "DocTitle", "Names"}
    assert got["investors"]["Section"].tolist() == ["TSEPrime", "TSEStandard", "TokyoNagoya"] and "FrgnTot" not in got["investors"]   # どの市場を使うかは、読むときに決める
    assert set(got["options"]) == {"Date", "Code", "Strike", "EmMrgnTrgDiv", "PCDiv", "LTD", "IV", "UnderPx"}


def test_the_big_tables_can_be_read_one_asked_day_at_a_time(tmp_path):
    fetch(Site(), tmp_path)
    root = tmp_path / "more"
    days = list(E.parts("breakdown", root, "premium"))
    assert len(days) > 5 and all(t["Date"].nunique() == 1 for t in days) and pd.concat(days, ignore_index=True).equals(E.load("breakdown", root, "premium"))
    assert list(E.parts("breakdown", root, "free")) == [] and list(E.parts("breakdown", tmp_path / "none", "premium")) == []


def test_what_is_not_there_yet_is_told_for_each_kind(tmp_path):
    main = basis(tmp_path / "jq")
    assert E.gaps(main, NOW) == {}                                                    # まだ 1 日も取っていない種類は、出さない
    J.save_state(E.beside(main), {"version": 1, "items": {}})
    E.fetch(client(Site()), main, E.beside(main), NOW, log=lambda x: None)
    assert E.gaps(main, NOW) == {name: "" for name in E.KINDS if name != "valuation"}   # この 1 か月に、6 月・12 月の終わりは無いので、頼む日も無い
    day = E.traded(main)[3]
    J.day_file(E.beside(main), "breakdown", day).unlink()
    got = E.gaps(main, NOW)
    assert got["margin"] == "" and got["breakdown"] == "売り買いの内わけ（番号 28）の、まだ取っていない日が 1 ある"


def test_the_rank_of_the_holder_may_be_written_as_a_number_with_a_point(tmp_path):
    def pointed(path, p):
        if path != "/edinet/major-shareholders":
            return None
        rows = answer(path, p["date"])
        return 200, json.dumps({"data": [r | {"Hldrs": [h | {"Rank": f"{h['Rank']}.0"} for h in r["Hldrs"]]} for r in rows]}).encode()
    fetch(Site(pointed), tmp_path)
    assert E.load("holders", tmp_path / "more", "premium")["HldrName"].dropna().unique().tolist() == ["株主1"]


def test_an_annual_report_without_a_holder_is_kept_as_an_empty_row(tmp_path):
    fetch(Site(), tmp_path)
    t = E.load("holders", tmp_path / "more", "premium")
    empty = t[t["DocId"] == "none"]                                                    # いちばん新しい報告書に表が無い会社を、古い報告書で数えないため
    assert len(empty) == 20 and empty["HldrName"].isna().all() and empty["ShsRatio"].isna().all()


def test_only_the_option_months_that_can_be_used_are_kept(tmp_path):
    def many(path, p):
        if path != "/derivatives/bars/daily/options/225":
            return None
        rows = [answer(path, p["date"])[0] | {"LTD": f"{pd.Timestamp(p['date']) + pd.Timedelta(days=d):%Y-%m-%d}"} for d in (0, 13, 14, 75, 76)]
        return 200, json.dumps({"data": rows}).encode()
    fetch(Site(many), tmp_path)
    t = E.load("options", tmp_path / "more", "premium")
    assert sorted((pd.to_datetime(t["LTD"]) - pd.to_datetime(t["Date"])).dt.days.unique()) == [14, 75]


def test_an_unreadable_last_day_of_the_options_is_told_not_thrown_away(tmp_path):
    odd = lambda path, p: (200, json.dumps({"data": [r | {"LTD": "SQ の前の日"} for r in answer(path, p["date"])]}).encode()) if path.endswith("options/225") else None
    out = fetch(Site(odd), tmp_path)
    assert "LTD" in out["kinds"]["options"]["why"] and "SQ の前の日" not in str(out)


# --------------------------------------------------------------------------- 続きから・止まり方
def test_a_second_run_goes_on_from_where_it_stopped(tmp_path):
    one, two, three = Site(), Site(), Site()
    out = fetch(one, tmp_path, max_calls=7)
    assert len(one.calls) == 7 and "7 回" in out["stopped"]
    fetch(two, tmp_path)
    assert not [c for c in one.calls if c in two.calls]                                # 取った日は、もう頼まない
    fetch(three, tmp_path)
    assert three.calls == []


def test_the_year_that_was_cut_at_the_end_is_asked_again_when_the_data_grew(tmp_path):
    fetch(Site(), tmp_path)
    more = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2026-06-08", "2026-07-03")]
    basis(tmp_path / "main", DAYS + more)
    again = Site()
    fetch(again, tmp_path)
    assert again.of("investors") == [{"from": "2025-12-01", "to": "2026-07-03"}] and again.of("details")[0] == {"date": "2026-06-08"}


def test_a_day_with_nothing_to_keep_is_remembered(tmp_path):
    quarter = lambda path, p: (200, json.dumps({"data": answer(path, p["date"])[1:2]}).encode()) if path == "/fins/details" else None
    fetch(Site(quarter), tmp_path)                                                     # 四半期の決算しか無い日
    again = Site(quarter)
    fetch(again, tmp_path)
    assert again.calls == [] and len(E.load("details", tmp_path / "more", "premium")) == 0


def test_a_new_day_without_rows_is_asked_once_more_a_week_later(tmp_path):
    main, more, soon = basis(tmp_path / "main"), tmp_path / "more", ("2026-06-04", "2026-06-05")
    none = lambda path, p: (200, b'{"data": []}') if path == "/fins/details" and p["date"] in soon else None
    run = lambda site, now: E.fetch(client(site), main, more, now=pd.Timestamp(now), log=lambda x: None)
    run(Site(none), "2026-06-08 21:00")                                               # データの終わりから、まだ 3 日
    lines = E.status_lines(main, more, pd.Timestamp("2026-06-08 21:30"))
    assert "残り 2" in next(x for x in lines if x.startswith("- くわしい決算")) and any("新しい日で、行がまだ無い日 2" in x for x in lines)
    assert "まだ取っていない分がある" not in lines[-1] and "2026-06-12 から後に、同じコマンドをもう一度" in lines[-1] and "待つ" in lines[-1]
    late = Site()                                                                     # 1 週間たった。前に空だった日に、行が出ていた
    run(late, "2026-06-12 09:00")
    assert late.of("details") == [{"date": d} for d in soon]
    lines = E.status_lines(main, more, pd.Timestamp("2026-06-12 09:30"))
    assert "⚠ は無い" in lines[-1] and set(soon) <= set(E.load("details", more, "premium")["DiscDate"])


def test_a_refused_day_is_not_called_a_new_day(tmp_path):
    main, more = basis(tmp_path / "main"), tmp_path / "more"
    refuse = lambda path, p: (403, b"{}") if path == "/fins/details" and p["date"] == "2026-06-05" else (200, b'{"data": []}') if path == "/fins/details" and p["date"] == "2026-06-04" else None
    E.fetch(client(Site(refuse)), main, more, now=pd.Timestamp("2026-06-08"), log=lambda x: None)
    assert "まだ取っていない分がある: 残り 2 日" in E.status_lines(main, more, pd.Timestamp("2026-06-08"))[-1]      # 断られた日があれば、待つだけでは済まない


def test_an_old_file_does_not_stay_when_the_day_is_asked_again(tmp_path):
    fetch(Site(), tmp_path)
    more = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2026-06-08", "2026-07-03")]
    basis(tmp_path / "main", DAYS + more)
    fetch(Site(lambda path, p: (200, b'{"data": []}') if path == "/equities/investor-types" else None), tmp_path)
    assert E.load("investors", tmp_path / "more", "premium").empty and not J.day_file(tmp_path / "more", "investors", "2026").exists()


def test_a_few_failures_here_and_there_do_not_stop_anything(tmp_path):
    every_third = lambda path, p: (500, b"") if path == "/markets/breakdown" and DAYS.index(p["date"]) % 3 != 0 else None
    out = fetch(Site(every_third), tmp_path)
    assert out["kinds"]["breakdown"]["failed"] == 12 and out["kinds"]["breakdown"]["saved"] == 7 and out["kinds"]["breakdown"]["why"] is None and out["stopped"] is None


def test_a_new_name_skips_only_that_kind_and_shows_the_names_not_the_values(tmp_path):
    def renamed(path, p):
        rows = answer(path, next(iter(p.values())))
        return (200, json.dumps({"data": [{("LongVolume" if k == "LongVol" else k): v for k, v in r.items()} for r in rows]}).encode()) if path == "/markets/margin-interest" else None
    site, said = Site(renamed), []
    out = fetch(site, tmp_path, log=said.append)
    assert len(site.of("margin")) == 1 and len(site.of("options")) == 3 and out["stopped"] is None
    assert "LongVol" in out["kinds"]["margin"]["why"] and "LongVolume" in out["kinds"]["margin"]["why"] and SECRET not in " ".join(said) + str(out)
    assert not (tmp_path / "more" / "margin").exists()                                 # 名前の違うものは、残さない（直した後で、取り直す）
    again = Site()
    fetch(again, tmp_path)
    assert len(again.of("margin")) == 3


def test_a_changed_name_inside_a_list_is_noticed_too(tmp_path):
    def renamed(path, p):
        rows = answer(path, next(iter(p.values())))
        if path != "/edinet/major-shareholders":
            return None
        return 200, json.dumps({"data": [r | {"Hldrs": [{"Rank": h["Rank"], "Name": h["HldrName"], "ShsRatio": h["ShsRatio"]} for h in r["Hldrs"]]} for r in rows]}).encode()
    out = fetch(Site(renamed), tmp_path)
    assert "HldrName" in out["kinds"]["holders"]["why"] and "Name" in out["kinds"]["holders"]["why"]


def test_three_refusals_stop_that_kind_and_many_stop_everything(tmp_path):
    refuse = lambda *those: lambda path, p: (403, b'{"message": "not in your plan"}') if path in those else None
    one = Site(refuse("/fins/details"))
    out = fetch(one, tmp_path)
    assert len(one.of("details")) == 3 and len(one.of("earnings")) == 20 and "403" in out["kinds"]["details"]["why"] and out["stopped"] is None
    every = Site(refuse(*(k.path for k in E.KINDS.values())))
    out = fetch(every, tmp_path / "b")
    assert len(every.calls) == 3 * E.MAX_KINDS and "断られ" in out["stopped"]            # キーやプランの誤りなら、全部の入口をたたき続けない


def test_a_server_failure_in_the_added_download_is_not_called_a_refusal(tmp_path):
    """500 番台は J-Quants の側の誤り: 「断られた」と言うと、手順が「試し直さずに指令役へ」になり、待てば直るのに 1 日止まる。"""
    down = lambda *those: lambda path, p: (503, b"<html>") if path in those else None
    why = fetch(Site(down("/fins/details")), tmp_path)["kinds"]["details"]["why"]
    assert "J-Quants の側の誤り（503）" in why and "続きから取れる" in why and "断られた" not in why
    out = fetch(Site(down(*(k.path for k in E.KINDS.values()))), tmp_path / "b")
    assert "J-Quants の側の誤り（503）" in out["stopped"] and "続きから取れる" in out["stopped"] and "断られた" not in out["stopped"] and "キー" not in out["stopped"]


def test_a_lost_connection_stops_and_keeps_what_was_taken(tmp_path):
    def lost(path, p):
        if len(site.calls) == 12:
            raise J.Stop("つながらない")
    site = Site(lost)
    out = fetch(site, tmp_path)
    assert "つながらない" in out["stopped"] and len(site.calls) == 12
    again = Site()
    fetch(again, tmp_path)
    assert not [c for c in site.calls[:11] if c in again.calls] and site.calls[11] in again.calls


def test_a_page_that_was_cut_is_not_kept(tmp_path):
    def cut(path, p):
        if path != "/markets/breakdown" or p["date"] != DAYS[3]:
            return None
        return (500, b"") if "pagination_key" in p else (200, json.dumps({"data": answer(path, p["date"]), "pagination_key": "x"}).encode())
    out = fetch(Site(cut), tmp_path)
    assert out["kinds"]["breakdown"]["failed"] == 1 and DAYS[3] not in E.load("breakdown", tmp_path / "more", "premium")["Date"].tolist()
    again = Site()
    fetch(again, tmp_path)
    assert again.calls == [("/markets/breakdown", {"date": DAYS[3]})]


def test_a_day_with_too_many_pages_is_not_taken_as_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "FETCH_MAX_PAGES", 3)
    endless = lambda path, p: (200, json.dumps({"data": answer(path, p["date"]), "pagination_key": "x"}).encode()) if path == "/markets/margin-interest" else None
    out = fetch(Site(endless), tmp_path)
    assert out["kinds"]["margin"]["failed"] == 3 and out["kinds"]["margin"]["saved"] == 0 and E.load("margin", tmp_path / "more", "premium").empty


# --------------------------------------------------------------------------- プラン
def test_the_free_plan_takes_only_what_it_may(tmp_path):
    days = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2024-12-13", "2026-09-24")]
    basis(tmp_path / "main", days, plan="free")
    assert "残り 441 日（少なくとも 1.6 時間" in E.status_lines(tmp_path / "main", tmp_path / "more", NOW)[-1]      # 13 秒に 1 件
    site = Site()
    fetch(site, tmp_path)
    assert {p for p, _ in site.calls} == {"/fins/earnings-date", "/equities/valuation"}
    assert site.of("earnings")[0] == {"date": "2025-01-21"} and site.of("earnings")[-1] == {"date": "2026-09-24"}       # 2 年前より古い日は、もう断られる


def test_a_mixed_or_missing_basis_is_refused(tmp_path):
    with pytest.raises(J.Stop, match="まだ無い"):
        E.fetch(client(Site()), tmp_path / "none", tmp_path / "more", now=NOW)
    basis(tmp_path / "main", more={"2026-06-08": {"status": 200, "rows": 9, "pages": 1, "plan": "free"}})
    with pytest.raises(J.Stop, match="混ざっている"):
        fetch(Site(), tmp_path)


# --------------------------------------------------------------------------- はじめの確かめ（見本）
def test_the_sample_takes_an_old_and_a_new_day_and_shows_only_names_and_numbers(tmp_path):
    site = Site()
    basis(tmp_path / "main", [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2022-01-04", "2026-06-05")])
    lines = "\n".join(E.sample(client(site), tmp_path / "main", tmp_path / "more", now=NOW, log=lambda x: None))
    assert site.of("details") == [{"date": "2022-05-13"}, {"date": "2026-05-14"}]      # 決算の多い日（5-14 か、その前の平日）
    assert site.of("margin") == [{"date": "2022-01-07"}, {"date": "2026-05-29"}] and len(site.of("investors")) == 2
    for word in ("Current assets", "Current assets (IFRS)", "LongVol", "TSEStandard", "大量保有報告書", "変更報告書No.0", "HldrName", "ListedIss",
                 "- SchDate の書き方（数字は、どれも 0 に替えて出す）: 0000-00-00 ", "- FYE の書き方（数字は、どれも 0 に替えて出す）: 0000-00-00 ", "- FQName の書き方: "):
        assert word in lines, word
    for word in (SECRET, "会社の名前", "株主1", "住所", "987", "38000"):
        assert word not in lines, word
    assert lines.count("⚠") == 0 and "続きを取ってよい" in lines
    many, days = E.left(tmp_path / "main", tmp_path / "more", NOW)["details"]
    assert len(days) == many - 2 and "2026-05-14" not in days                          # 見本に取った日も、取ったうちに入る


# --------------------------------------------------------------------------- 様子
def test_the_status_counts_what_is_there_and_what_is_left(tmp_path):
    refuse = Site(lambda path, p: (403, b"{}") if path == "/fins/details" else None)
    fetch(refuse, tmp_path)
    lines = E.status_lines(tmp_path / "main", tmp_path / "more", NOW)
    at = {name: next(x for x in lines if x.startswith(f"- {k.label}")) for name, k in E.KINDS.items()}
    assert "頼む日 19・行のあった日 19（残した行 19）・行の無かった日 0・残り 0" in at["breakdown"] and "残り 20" in at["details"] and "番号 4・5・6" in at["details"]
    assert any("⚠" in x and "2026-05-11" in x and "403" in x for x in lines) and "残り 20 日（少なくとも 0.0 時間" in lines[-1] and "⚠" in lines[-1]
    fetch(Site(), tmp_path)
    lines = E.status_lines(tmp_path / "main", tmp_path / "more", NOW)
    assert not any("⚠" in x for x in lines[:-1]) and "⚠ は無い" in lines[-1]


def test_the_sample_warns_about_a_kind_it_could_not_read(tmp_path):
    site = Site(lambda path, p: (403, b'{"message": "no"}') if path == "/markets/breakdown" else None)
    basis(tmp_path / "main")
    lines = E.sample(client(site), tmp_path / "main", tmp_path / "more", now=NOW, log=lambda x: None)
    assert any("⚠" in x and "28" in x and "403" in x for x in lines) and "続きを取ってよい" not in lines[-1] and len(site.of("breakdown")) <= 3


def test_the_sample_goes_back_when_a_day_has_no_rows(tmp_path):
    site = Site(lambda path, p: (200, b'{"data": []}') if path == "/edinet/cross-shareholdings" and p["date"] == DAYS[-1] else None)
    basis(tmp_path / "main")
    E.sample(client(site), tmp_path / "main", tmp_path / "more", now=NOW, log=lambda x: None)
    assert {"date": DAYS[-1]} in site.of("cross") and {"date": DAYS[-2]} in site.of("cross")


def test_the_sample_warns_when_no_day_had_a_row(tmp_path):
    basis(tmp_path / "main")
    site = Site(lambda path, p: (200, b'{"data": []}') if path == "/markets/short-sale-report" else None)
    lines = E.sample(client(site), tmp_path / "main", tmp_path / "more", now=NOW, log=lambda x: None)
    assert any("⚠" in x and "行が無かった" in x and "27" in x for x in lines) and "⚠" in lines[-1]
