"""J-Quants の確認（docs/survivorship.md の段階 1）の試験。ネットにはつながず、作り物の応答だけを使う。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import jquants as J

ROOT = Path(__file__).resolve().parents[1]
TODAY = pd.Timestamp("2026-10-15")


@pytest.fixture(autouse=True)
def _lock_outside_home(tmp_path, monkeypatch):
    """同時に 1 本の印（~/.bunkoko/jquants.lock）を、試験では本物の場所に置かない。"""
    monkeypatch.setattr(J, "LOCK_FILE", tmp_path / "home" / "jquants.lock")


def _fake(gone_listed_in_bars=True, revision=True, pages=True):
    """2 年前の一覧には 6 社、新しい一覧には 4 社（TOPIX500 の 1003 と小型の 1009 が消えた）。"""
    d = J.check_dates(TODAY)
    old = f"{d['old']:%Y-%m-%d}"
    master_old = [{"Date": old, "Code": c, "CoName": f"会社{c}", "ScaleCat": s, "Mkt": "0111", "MktNm": "プライム"}
                  for c, s in (("1001", "TOPIX Core30"), ("1002", "TOPIX Large70"), ("1003", "TOPIX Mid400"), ("1004", "TOPIX Mid400"),
                               ("1005", "TOPIX Small 1"), ("1009", "-"))]
    master_new = [r for r in master_old if r["Code"] not in ("1003", "1009")]
    calls = []

    def get(path, params):
        calls.append((path, dict(params)))
        if path == "/equities/master":
            rows = master_old if params["date"] == old else master_new
            if pages and params["date"] == old and "pagination_key" not in params:
                return 200, json.dumps({"data": rows[:3], "pagination_key": "p2"}).encode()
            if pages and params["date"] == old:
                return 200, json.dumps({"data": rows[3:]}).encode()
            return 200, json.dumps({"data": rows}).encode()
        if path == "/equities/bars/daily" and "code" not in params:
            codes = [r["Code"] for r in master_old if gone_listed_in_bars or r["Code"] not in ("1003", "1009")]
            return 200, json.dumps({"data": [{"Date": old, "Code": c, "O": 1.0, "C": 1.0, "AdjC": 1.0, "AdjFactor": 1.0} for c in codes]}).encode()
        if path == "/equities/bars/daily":
            return (200, json.dumps({"data": [{"Date": old, "Code": params["code"], "C": 1.0}] * 5}).encode()) if gone_listed_in_bars \
                else (210, json.dumps({"message": "no data"}).encode())
        if path == "/fins/summary" and "code" in params:                                   # その会社の開示（前の短信 → 今回の修正）
            day = J.check_dates(TODAY)["fins"][-1]
            rows = [{"Code": params["code"], "DiscDate": f"{day - pd.Timedelta(days=60):%Y-%m-%d}", "DiscTime": "15:00:00",
                     "DocType": "1QFinancialStatements_Consolidated_JP", "FNP": "100", "CurFYEn": "2026-03-31"},
                    {"Code": params["code"], "DiscDate": f"{day:%Y-%m-%d}", "DiscTime": "15:00:00", "DocType": "EarnForecastRevision",
                     "FNP": "120" if revision else "100", "CurFYEn": "2026-03-31"}]
            return 200, json.dumps({"data": rows}).encode()
        if path == "/fins/summary":
            kinds = ["2QFinancialStatements_Consolidated_JP"] * 3 + ["EarnForecastRevision"]
            return 200, json.dumps({"data": [{"Code": f"20{i:02d}", "DiscDate": params["date"], "DiscTime": "15:00:00", "DocType": k, "FNP": "1",
                                               "FSales": "2", "FOP": "3"} for i, k in enumerate(kinds)]}).encode()
        return 400, b'{"message": "bad"}'
    return get, calls


def test_check_dates_stay_inside_the_free_window():
    d = J.check_dates(TODAY)
    assert d["old"] >= TODAY - pd.DateOffset(years=2) and d["new"] <= TODAY - pd.Timedelta(weeks=12)
    assert d["old"].weekday() < 5 and d["new"].weekday() < 5 and 1 <= len(d["fins"]) <= 3
    assert all(d["old"] <= t <= d["new"] for t in d["fins"])


def test_records_finds_the_container_and_pick_ignores_case():
    assert J.records({"data": [{"a": 1}]}) == ([{"a": 1}], "data")
    assert J.records({"info": [{"a": 1}], "pagination_key": "x"}) == ([{"a": 1}], "info")      # 名前が違っても報告できる
    assert J.records({"message": "x"}) == ([], None) and J.records([{"a": 2}])[1] == "(配列そのもの)"
    assert J.pick(["code", "ScaleCat"], "Code") == "code" and J.pick(["x"], "Code") is None


def test_client_waits_between_calls_and_waits_longer_each_time_it_is_told_to_slow_down():
    said, slept = [], []
    seq = iter([(429, b""), (429, b""), (200, b'{"data": [{"a": 1}]}'), (429, b""), (200, b'{"data": []}')])
    c = J.Client(lambda p, q: next(seq), interval=13.0, sleep=slept.append, log=said.append)
    r = c.get("/x", {})
    assert r.ok and len(r.rows) == 1 and slept == [120.0, 13.0, 360.0, 13.0]            # 最初の呼び出しの前は待たない。429 の後は 2 分、続けば 6 分
    assert c.get("/x", {}).ok and slept[4:] == [13.0, 120.0, 13.0]                      # 取れたら、次は、また 2 分から
    assert said == ["  回数の上限（429）。120 秒待って、やり直す", "  回数の上限（429）。360 秒待って、やり直す", "  回数の上限（429）。120 秒待って、やり直す"]
    waits, calls = [], []
    c2 = J.Client(lambda p, q: calls.append(p) or (429, b""), interval=1.2, sleep=waits.append, log=lambda s: None)
    with pytest.raises(J.Stop, match="回数の上限（429）が続いた"):
        c2.get("/x", {})
    assert len(calls) == 4 and waits == [120.0, 1.2, 360.0, 1.2, 600.0, 1.2]            # 20 分近く続いたら、止まる
    r403 = J.Client(lambda p, q: calls.append(p) or (403, b'{"message": "not in your plan"}'), sleep=lambda s: None, log=lambda s: None).get("/x", {})
    assert r403.status == 403 and "not in your plan" in r403.message and len(calls) == 5      # 権限の断りは、待っても直らないので、やり直さない


def test_client_waits_out_a_short_failure_of_the_server():
    for codes, status, waited in (((503, 200), 200, [30.0]), ((500, 502, 503, 200), 200, [30.0, 120.0, 300.0]), ((500,) * 9, 500, [30.0, 120.0, 300.0])):
        seq, waits, said = iter(codes), [], []
        c = J.Client(lambda p, q, seq=seq: (next(seq), b'{"data": [], "message": "busy"}'), interval=1.2, sleep=waits.append, log=said.append)
        r = c.get("/x", {})
        assert r.status == status and [w for w in waits if w != 1.2] == waited          # 続けば、その日は「取れなかった」（次の回に、また頼む）
        assert said[0] == f"  サーバーの誤り（{codes[0]}）。30 秒待って、やり直す"


def test_check_finds_gone_companies_their_prices_and_revision_documents(tmp_path):
    get, calls = _fake()
    res = J.run_check(J.Client(get, sleep=lambda s: None, log=lambda s: None), TODAY, log=lambda s: None)
    assert res["n_old"] == 6 and res["n_new"] == 4 and res["n_gone"] == 2 and res["gone_t500"] == ["1003"]
    assert res["n_t500_old"] == 4 and res["gone_with_bars_by_date"] == 2 and res["bars_adj"] == {"AdjC": True, "AdjFactor": True}
    assert res["gone_by_code"]["1003"] == (200, 5)
    assert any("EarnForecastRevision" in f["doc_types"] for f in res["fins"]) and res["fins"][0]["forecast"]["FNP"]
    pr = res["e1_probe"]
    assert pr["non_fs"] == len(res["fins"]) and pr["checked"] >= 1 and pr["changed"] >= 1 and pr["fy_field"] == "CurFYEn"   # 操作で決める
    assert ("/equities/master", {"date": f"{J.check_dates(TODAY)['old']:%Y-%m-%d}", "pagination_key": "p2"}) in calls   # 続きを取る
    text = "\n".join(J.report(res, TODAY))
    assert "**入る**" in text and "TOPIX500 だった会社 1 社" in text and "EarnForecastRevision" in text and "AdjC）あり" in text
    assert "変わっていたもの **" in text and "機械では決めない" in text


def test_check_reports_when_gone_companies_or_revisions_are_missing():
    get, _ = _fake(gone_listed_in_bars=False, revision=False, pages=False)
    res = J.run_check(J.Client(get, sleep=lambda s: None, log=lambda s: None), TODAY, log=lambda s: None)
    text = "\n".join(J.report(res, TODAY))
    assert res["gone_with_bars_by_date"] == 0 and res["gone_by_code"]["1003"][0] == 210
    assert res["e1_probe"]["changed"] == 0 and "変わっていたもの **0 件**" in text                 # 予想が動かなければ 0 件と出す
    bad = J.run_check(J.Client(lambda p, q: (403, b'{"message": "invalid key"}'), sleep=lambda s: None, log=lambda s: None), TODAY,
                      log=lambda s: None)
    assert "上場銘柄一覧が取れない（403" in bad["stopped"] and "止めた" in "\n".join(J.report(bad, TODAY))


def test_command_writes_report_without_network(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("jquants_script", ROOT / "scripts" / "jquants.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    get, _ = _fake()
    out = mod.main(["check", "--today", "2026-10-15", "--out", str(tmp_path)], getter=get, sleep=lambda s: None)
    assert (out / "check.md").exists() and json.loads((out / "check.json").read_text(encoding="utf-8"))["n_gone"] == 2
    monkeypatch.setenv("JQUANTS_API_KEY", "")
    key_file = tmp_path / "k" / "jquants.json"
    J.save_key(" abc ", key_file)
    assert J.load_key(key_file) == "abc" and oct(key_file.stat().st_mode)[-3:] == "600"


# --------------------------------------------------------------------------- 取得（docs/survivorship.md 8.6）。作り物の応答だけ
HOLIDAYS = {"2025-01-01", "2025-01-02", "2025-01-03", "2025-01-13", "2025-02-11", "2025-02-24"}


def _fake_fetch(fail=None, refuse_before=None, wrong_master_date=False, page_bars=True, endless=False):
    """平日のうち HOLIDAYS は行なし。日足は 3 社（2 ページに分かれる）、財務は 1 行、一覧は 3 社。"""
    calls, fail = [], dict(fail or {})

    def get(path, params):
        calls.append((path, dict(params)))
        day = params["date"]
        if (path, day) in fail and fail[(path, day)] > 0:
            fail[(path, day)] -= 1
            return 500, b'{"message": "oops"}'
        if refuse_before and day < refuse_before:
            return 403, b'{"message": "out of plan"}'
        if day in HOLIDAYS:
            return 200, b'{"data": []}'
        if path == "/equities/bars/daily":
            rows = [{"Date": day, "Code": c, "O": 10.0, "C": 11.0, "AdjC": 11.0, "AdjFactor": 1.0, "Vo": 100} for c in ("13010", "0130A", "99840")]
            if endless:
                return 200, json.dumps({"data": rows[:1], "pagination_key": "again"}).encode()
            if page_bars and "pagination_key" not in params:
                return 200, json.dumps({"data": rows[:2], "pagination_key": "p2"}).encode()
            return 200, json.dumps({"data": rows[2:] if page_bars else rows}).encode()
        if path == "/fins/summary":
            return 200, json.dumps({"data": [{"DiscDate": day, "DiscTime": "15:00:00", "Code": "13010", "DocType": "EarnForecastRevision", "FNP": "1"}]}).encode()
        if path == "/equities/master":
            d = "2099-01-01" if wrong_master_date else day
            return 200, json.dumps({"data": [{"Date": d, "Code": c, "ScaleCat": "TOPIX Mid400"} for c in ("13010", "0130A", "99840")]}).encode()
        if path == "/extra/thing":
            return 200, json.dumps({"data": [{"Date": day, "Code": "13010", "X": 1}]}).encode()
        return 400, b'{"message": "bad"}'
    return get, calls


def _client(get, sleeps=None, interval=13.0):
    return J.Client(get, interval=interval, sleep=(sleeps.append if sleeps is not None else lambda s: None), log=lambda s: None,
                    path_interval=J.PATH_INTERVAL)


NOW = pd.Timestamp("2026-11-11")
F0, F1 = pd.Timestamp("2024-12-23"), pd.Timestamp("2025-02-28")


def test_fetch_saves_by_day_and_picks_last_trading_day_of_each_month(tmp_path):
    get, calls = _fake_fetch()
    res = J.run_fetch(_client(get), F0, F1, ["bars", "fins", "master"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert res["stopped"] is None
    days = J.weekdays(F0, F1)
    assert res["kinds"]["bars"] == {"saved": len(days) - len(HOLIDAYS), "empty": len(HOLIDAYS), "failed": 0, "rows": 3 * (len(days) - len(HOLIDAYS))}
    # 一覧は月ごとの最後の取引日だけ（2024-12 は 12-31 に取引があった作り。2025-01・02 は月末の平日）
    masters = sorted(p["date"] for path, p in calls if path == "/equities/master")
    assert masters == ["2024-12-31", "2025-01-31", "2025-02-28"]
    # 順番: 日足 → 財務 → 一覧（一覧は取引のあった日が分かってから）
    order = [path for path, _ in calls]
    assert order.index("/equities/master") > max(i for i, x in enumerate(order) if x == "/equities/bars/daily")
    df = J.read_day(tmp_path, "bars", "2024-12-23")
    assert list(df["Code"]) == ["13010", "0130A", "99840"] and df["Date"].eq("2024-12-23").all()      # コードは文字のまま・2 ページ分がそろう
    assert not J.day_file(tmp_path, "bars", "2025-01-01").exists()
    st = J.fetch_status(tmp_path)
    assert st["kinds"]["bars"]["days"] == len(days) - len(HOLIDAYS) and st["kinds"]["bars"]["gaps"] == [] and st["kinds"]["master"]["days"] == 3
    assert st["kinds"]["master"]["wrong_date"] == [] and st["bytes"] > 0
    assert any("日足" in x for x in J.status_lines(st))


def test_month_end_steps_back_over_holidays_and_waits_for_unfetched_days(tmp_path):
    hol = HOLIDAYS | {"2025-01-31", "2025-01-30"}
    state = {"items": {"bars": {f"{t:%Y-%m-%d}": {"status": 200, "rows": 0 if f"{t:%Y-%m-%d}" in hol else 3, "plan": "free"}
                                for t in J.weekdays(pd.Timestamp("2025-01-06"), pd.Timestamp("2025-02-26"))}}}
    days, undecided = J.month_end_days(state, pd.Timestamp("2025-01-06"), pd.Timestamp("2025-03-14"))
    assert days == ["2025-01-29"]                      # 月末が休みなら、その前の取引のあった日
    assert undecided == ["2025-02"]                    # 2-27・2-28 をまだ取っていない月は決めない。3 月は月の途中なので数えない


def test_month_end_not_decided_when_empty_run_is_too_long():
    state = {"items": {"bars": {f"{t:%Y-%m-%d}": {"status": 210, "rows": 0, "plan": "free"}
                                for t in J.weekdays(pd.Timestamp("2025-03-17"), pd.Timestamp("2025-03-31"))}}}
    state["items"]["bars"]["2025-03-14"] = {"status": 200, "rows": 3, "plan": "free"}
    assert J.month_end_days(state, pd.Timestamp("2025-03-03"), pd.Timestamp("2025-03-31")) == ([], ["2025-03"])


def test_fetch_resumes_and_skips_done_days(tmp_path):
    get, calls = _fake_fetch()
    r1 = J.run_fetch(_client(get), F0, F1, ["bars", "fins", "master"], "free", root=tmp_path, now=NOW, max_calls=10, log=lambda s: None)
    assert "上限" in r1["stopped"] and r1["calls"] <= 11             # 2 ページ目の分だけ超えることがある
    n1 = len(calls)
    r2 = J.run_fetch(_client(get), F0, F1, ["bars", "fins", "master"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert r2["stopped"] is None
    asked = [(path, p["date"]) for path, p in calls if "pagination_key" not in p]
    assert len(asked) == len(set(asked))                              # 同じ日を 2 度聞かない
    n2 = len(calls)
    r3 = J.run_fetch(_client(get), F0, F1, ["bars", "fins", "master"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert len(calls) == n2 > n1 and r3["calls"] == 0 and r3["stopped"] is None      # 全部済みなら 1 回も呼ばない


def test_fetch_retries_failed_days_and_lost_files_next_time(tmp_path):
    get, calls = _fake_fetch(fail={("/equities/bars/daily", "2024-12-25"): 1 + len(J.SERVER_WAITS)})        # 待っても、サーバーの誤りのまま
    r1 = J.run_fetch(_client(get), F0, pd.Timestamp("2024-12-27"), ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert r1["kinds"]["bars"]["failed"] == 1 and r1["stopped"] is None
    st = J.fetch_status(tmp_path)
    assert st["kinds"]["bars"]["failed"] == ["2024-12-25"] and any("取れなかった日" in x for x in J.status_lines(st))
    J.day_file(tmp_path, "bars", "2024-12-24").unlink()
    assert J.fetch_status(tmp_path)["kinds"]["bars"]["lost"] == ["2024-12-24"]
    n = len(calls)
    r2 = J.run_fetch(_client(get), F0, pd.Timestamp("2024-12-27"), ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert r2["kinds"]["bars"]["saved"] == 2 and sorted({p["date"] for _, p in calls[n:]}) == ["2024-12-24", "2024-12-25"]
    st = J.fetch_status(tmp_path)["kinds"]["bars"]
    assert st["failed"] == [] and st["lost"] == [] and st["days"] == 5


def test_fetch_stops_after_three_refusals_in_a_row(tmp_path):
    get, calls = _fake_fetch(refuse_before="2025-01-10")
    r = J.run_fetch(_client(get), F0, F1, ["bars", "fins"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert len(calls) == J.MAX_REFUSALS and "断られた" in r["stopped"]
    assert not list(tmp_path.glob("bars/*.gz"))


def test_a_long_server_failure_is_not_called_a_refusal(tmp_path):
    """J-Quants の側の誤り（500 番台）が続いて止まったときは、キーやプランを疑わせない（手順の「試し直さずに指令役へ」に当たって、有料の月の 1 日が、待ちで消えるため）。"""
    get, _ = _fake_fetch()
    fetch = lambda g: J.run_fetch(_client(g), F0, F1, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    r = fetch(lambda path, params: (503, b"<html>") if params["date"] >= "2025-01-14" else get(path, params))
    assert "J-Quants の側の誤り（503）" in r["stopped"] and "1 時間" in r["stopped"] and "続きから取れる" in r["stopped"]
    assert "断られた" not in r["stopped"] and "キー" not in r["stopped"] and r["kinds"]["bars"]["failed"] == J.MAX_REFUSALS
    r = fetch(get)                                                                # 直った後は、同じ命令で、取れなかった日も取れる
    assert r["stopped"] is None and J.fetch_status(tmp_path)["kinds"]["bars"]["failed"] == []


def test_fetch_stops_on_429_and_keeps_what_it_has(tmp_path):
    get, _ = _fake_fetch()
    n = {"i": 0}

    def limited(path, params):
        n["i"] += 1
        return (429, b"{}") if n["i"] > 4 else get(path, params)
    r = J.run_fetch(_client(limited), F0, F1, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert "429" in r["stopped"] and r["kinds"]["bars"]["saved"] == 2
    assert J.fetch_status(tmp_path)["kinds"]["bars"]["days"] == 2      # 取れた日は記録に残る（続きから取れる）


def test_fetch_does_not_save_a_day_cut_off_by_too_many_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "FETCH_MAX_PAGES", 3)
    get, _ = _fake_fetch(endless=True)
    r = J.run_fetch(_client(get), F0, F0, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert r["kinds"]["bars"] == {"saved": 0, "empty": 0, "failed": 1, "rows": 0} and not J.day_file(tmp_path, "bars", "2024-12-23").exists()


def test_fetch_keeps_the_pace_per_plan_and_per_path(tmp_path):
    sleeps: list[float] = []
    get, calls = _fake_fetch(page_bars=False)
    J.run_fetch(_client(get, sleeps), F0, pd.Timestamp("2024-12-24"), ["bars", "fins"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert sleeps == [13.0] * (len(calls) - 1)                         # Free は 13 秒に 1 件（最初の 1 回の前だけ待たない）
    sleeps2: list[float] = []
    get, calls = _fake_fetch(page_bars=False)
    J.run_fetch(_client(get, sleeps2, interval=J.PLAN_INTERVAL["premium"]), F0, pd.Timestamp("2024-12-24"), ["bars", "fins"], "premium",
                root=tmp_path / "p", now=NOW, log=lambda s: None)
    assert sleeps2 == [0.15, 1.2, 1.2]                                 # 財務は全プラン 1 分 60 回より速くしない
    assert 60 / J.PLAN_INTERVAL["free"] <= 5 and 60 / J.PLAN_INTERVAL["premium"] <= 500 and 60 / J.PATH_INTERVAL["/fins/summary"] <= 60
    assert all(v >= J.MIN_INTERVAL for v in J.PLAN_INTERVAL.values())


def test_the_progress_is_told_as_it_goes(tmp_path, monkeypatch):
    get, _ = _fake_fetch(page_bars=False)
    said: list[str] = []
    monkeypatch.setattr(J, "EVERY", 20)
    J.run_fetch(_client(get), F0, F1, ["bars", "master"], "premium", root=tmp_path, now=NOW, log=said.append)
    assert said == ["bars: これから取る日 50（2024-12-23〜2025-02-28）", "  2025-01-17 まで（20/50）", "  2025-02-14 まで（40/50）", "master: これから取る日 3（2024-12-31〜2025-02-28）"]
    told = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: told.append((a, k)))
    J.say("様子")                                                       # 記録のファイルにも、その場で届くように、ためずに書き出す
    assert told == [(("様子",), {"flush": True})]
    import inspect
    assert all(inspect.signature(f).parameters["log"].default is J.say for f in (J.http_getter, J.Client.__init__, J.run_fetch, J.run_check))


def test_changing_plan_refetches_and_recent_empty_days_are_asked_again(tmp_path):
    get, calls = _fake_fetch(page_bars=False)
    one = pd.Timestamp("2025-01-01")                                   # 行なしの日
    J.run_fetch(_client(get), F0, F0, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    J.run_fetch(_client(get), one, one, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    n = len(calls)
    J.run_fetch(_client(get), F0, one, ["bars"], "free", root=tmp_path, now=pd.Timestamp("2025-01-03"), log=lambda s: None)
    assert [p["date"] for _, p in calls[n:]] == ["2024-12-24", "2024-12-25", "2024-12-26", "2024-12-27", "2024-12-30", "2024-12-31", "2025-01-01"]
    n = len(calls)                                                     # ↑ 新しい「行なし」（7 日以内）はもう一度聞く
    J.run_fetch(_client(get), F0, F0, ["bars"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert len(calls) == n + 1                                         # プランを替えたら取り直す（調整後の値の基準を混ぜない）
    assert any("プランの違う回" in x for x in J.status_lines(J.fetch_status(tmp_path)))


def test_master_with_wrong_date_is_flagged(tmp_path):
    get, _ = _fake_fetch(wrong_master_date=True)
    J.run_fetch(_client(get), pd.Timestamp("2025-02-03"), F1, ["bars", "master"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    st = J.fetch_status(tmp_path)
    assert st["kinds"]["master"]["wrong_date"] == ["2025-02-28"] and any("日付が指定と違う" in x for x in J.status_lines(st))


def test_cli_fetch_status_dry_run_and_lock(tmp_path, capsys, monkeypatch):
    spec = importlib.util.spec_from_file_location("jq_script2", ROOT / "scripts" / "jquants.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    get, calls = _fake_fetch()
    base = ["fetch", "--from", "2025-02-03", "--to", "2025-02-28", "--dir", str(tmp_path / "jq"), "--today", "2026-11-11"]
    mod.main(base + ["--dry-run"], getter=get, sleep=lambda s: None)
    assert not calls and "これから取る日" in capsys.readouterr().out
    mod.main(base + ["--also", "extra=/extra/thing"], getter=get, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert "頼まれた分は終わった" in out and "上場銘柄一覧（月末）: 1 日分" in out and "extra" in out
    assert not J.LOCK_FILE.exists() and not (tmp_path / "jq" / "fetch.lock").exists()
    assert (tmp_path / "jq" / "extra" / "2025-02-03.csv.gz").exists()
    mod.main(["status", "--dir", str(tmp_path / "jq")])
    assert "日足（全銘柄）" in capsys.readouterr().out
    J.LOCK_FILE.write_text(str(__import__("os").getpid()))                             # 動いている番号の印があれば、2 本目は始めない
    n = len(calls)
    try:
        mod.main(base + ["--retry-empty"], getter=get, sleep=lambda s: None)
        raise AssertionError("止まるはず")
    except SystemExit as e:
        assert "もう 1 本" in str(e) and len(calls) == n
    J.LOCK_FILE.unlink()
    for bad in (["fetch", "--dir", str(tmp_path / "x")], base + ["--what", "bars,nazo"], base + ["--also", "bars=/x"]):
        try:
            mod.main(bad, getter=get, sleep=lambda s: None)
            raise AssertionError("止まるはず")
        except SystemExit:
            pass
    assert J.DATA_DIR == Path("data/jquants") and "data/" in (ROOT / ".gitignore").read_text().split()


# --------------------------------------------------------------------------- 2026-11-11 点検の指摘で足した試験
def _script(name="jq_script3"):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "jquants.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SEP_HOL = {"2026-09-21", "2026-09-22", "2026-09-23"}
S0, S1 = pd.Timestamp("2026-09-01"), pd.Timestamp("2026-09-30")


def _fake_sep(empty_once=(), page2=None, bad=None):
    """2026-09 の作り物。empty_once の日の日足は 1 回だけ行なしを返す。page2[(入口, 日)] は 2 ページ目の状態。bad[(入口, 日)] は 1 ページ目の応答。"""
    calls, once, page2, bad = [], set(empty_once), dict(page2 or {}), dict(bad or {})

    def get(path, params):
        calls.append((path, dict(params)))
        day = params["date"]
        if (path, day) in bad:
            return bad[(path, day)]
        if day in SEP_HOL:
            return 200, b'{"data": []}'
        if path == "/equities/bars/daily":
            if day in once:
                once.discard(day)
                return 200, b'{"data": []}'
            row = {"Date": day, "Code": "13010", "C": 11.0}
            if (path, day) in page2:
                if "pagination_key" in params:
                    return page2[(path, day)], b'{"message": "no data"}'
                return 200, json.dumps({"data": [row], "pagination_key": "p2"}).encode()
            return 200, json.dumps({"data": [row]}).encode()
        if path.startswith("/fins/"):
            return 200, json.dumps({"data": [{"DiscDate": day, "Code": "13010", "FNP": "1"}]}).encode()
        return 200, json.dumps({"data": [{"Date": day, "Code": "13010", "ScaleCat": "TOPIX Mid400"}]}).encode()
    return get, calls


def test_trading_day_remembered_as_empty_is_flagged_and_master_stays_one_per_month(tmp_path):
    get, calls = _fake_sep(empty_once={"2026-09-15", "2026-09-30"})
    kinds = ["bars", "fins", "master"]
    J.run_fetch(_client(get), S0, S1, kinds, "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert [p["date"] for path, p in calls if path == "/equities/master"] == ["2026-09-29"]        # 1 日古い一覧を取ってしまう形
    st = J.fetch_status(tmp_path)
    c = st["checks"]
    assert c["empty_with_fins"] == ["2026-09-15", "2026-09-30"] and "2026-09-15" in c["isolated_empty"]
    text = "\n".join(J.status_lines(st))
    assert "財務に開示のある平日 2: 2026-09-15、2026-09-30" in text and "まだ突き合わせていない" in text and "⚠ は無い" not in text
    # 別の出所の営業日（休みの 3 日を除く平日）と突き合わせると、取引日が混じっていると分かる
    cal = tmp_path / "cal.csv"
    days = [f"{t:%Y-%m-%d}" for t in J.weekdays(pd.Timestamp("2026-08-03"), pd.Timestamp("2026-10-30")) if f"{t:%Y-%m-%d}" not in SEP_HOL]
    pd.DataFrame({"Date": days, "Close": 1}).to_csv(cal, index=False)
    td = J.read_trading_days(cal)
    assert J.fetch_status(tmp_path, td)["checks"]["traded_but_empty"] == ["2026-09-15", "2026-09-30"]
    # 取り直すと、一覧は月に 1 つ（最後の取引日）だけ残る。⚠ は消える
    J.run_fetch(_client(get), S0, S1, kinds, "premium", root=tmp_path, now=NOW, retry_empty=True, log=lambda s: None)
    st = J.fetch_status(tmp_path, td)
    assert st["kinds"]["master"]["days"] == 1 and st["kinds"]["master"]["last"] == "2026-09-30"
    assert not J.day_file(tmp_path, "master", "2026-09-29").exists() and J.day_file(tmp_path, "master", "2026-09-30").exists()
    text = "\n".join(J.status_lines(st))
    assert "⚠ は無い" in text and "休みの日" in text
    # 突き合わせていなければ、行なしの平日が残るかぎり ⚠ は消えない（安全な側）
    assert "まだ突き合わせていない" in "\n".join(J.status_lines(J.fetch_status(tmp_path)))


def test_a_statement_on_a_day_that_the_other_source_also_calls_closed_is_only_told():
    got = {"status": 200, "rows": 5, "pages": 1, "plan": "premium"}
    days = [f"{t:%Y-%m-%d}" for t in J.weekdays(pd.Timestamp("2026-09-14"), pd.Timestamp("2026-10-02"))]
    closed, lost = {"2026-09-21", "2026-09-22", "2026-09-23"}, "2026-09-25"                        # 休みの 3 日と、取引があったのに、行なしと覚えた日
    state = {"items": {"bars": {d: got | {"rows": 0} if d in closed or d == lost else got for d in days},
                       "fins": {d: got for d in ("2026-09-18", "2026-09-22", lost)}}}
    lines = lambda td: [x for x in J.status_lines({"root": "x", "kinds": {}, "bytes": 0, "checks": J._cross_checks(state, td)} | {"kinds": {"bars": KIND}}) if "開示" in x]
    td = set(days) - closed
    c = J._cross_checks(state, td)
    assert (c["empty_with_fins"], c["closed_with_fins"], c["traded_but_empty"]) == ([lost], ["2026-09-22"], [lost])
    warn, told = lines(td)
    assert "⚠" in warn and lost in warn and "2026-09-22" not in warn and "⚠" not in told and "2026-09-22" in told and "別の出所でも休みの日" in told
    for unknown in (None, {d for d in td if d < "2026-09-20"}):                                      # 突き合わせていないか、表がその日まで無ければ、今までどおり ⚠
        c = J._cross_checks(state, unknown)
        assert c["empty_with_fins"] == ["2026-09-22", lost] and c["closed_with_fins"] == [] and len(lines(unknown)) == 1


def test_a_monthly_list_that_came_back_empty_once_is_asked_again_by_the_same_command(tmp_path):
    run = lambda get: J.run_fetch(_client(get), S0, S1, ["bars", "master"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    run(_fake_sep(bad={("/equities/master", "2026-09-30"): (200, b'{"data": []}')})[0])
    assert "月末の一覧が無い月 1（その月の最後の取引日）: 2026-09-30（同じ命令でもう一度）" in "\n".join(J.status_lines(J.fetch_status(tmp_path)))
    get, calls = _fake_sep()
    run(get)                                                                                         # 取引のあった日だけを頼むので、空の答えは、いつも誤り
    assert calls == [("/equities/master", {"date": "2026-09-30"})] and J.fetch_status(tmp_path)["checks"]["master_missing"] == []
    run(get)
    assert len(calls) == 1                                                                           # 取れた後は、頼まない


def test_a_monthly_list_that_came_back_with_another_date_is_asked_again_by_the_same_command(tmp_path):
    run = lambda get, **kw: J.run_fetch(_client(get), S0, S1, ["bars", "master"], "premium", root=tmp_path, now=NOW, log=lambda s: None, **kw)
    wrong = lambda: [x for x in J.status_lines(J.fetch_status(tmp_path)) if "日付が指定と違う日" in x]
    other = lambda path: {(path, "2026-09-30"): (200, json.dumps({"data": [{"Date": "2026-09-29", "Code": "13010", "C": 11.0}]}).encode())}
    run(_fake_sep(bad=other("/equities/master"))[0])
    line, = wrong()
    assert "違う日 1: 2026-09-30" in line and "同じ命令でもう一度" in line
    get, calls = _fake_sep()
    run(get)
    assert calls == [("/equities/master", {"date": "2026-09-30"})] and wrong() == []
    run(get)
    assert len(calls) == 1                                                                           # 直った後は、頼まない
    J.run_fetch(_client(_fake_sep(bad=other("/equities/bars/daily"))[0]), S1, S1, ["bars"], "premium", root=tmp_path / "b", now=NOW, log=lambda s: None)
    again = lambda **kw: J.fetch_plan(J.load_state(tmp_path / "b"), tmp_path / "b", S1, S1, ["bars"], "premium", NOW, **kw)["bars"]
    assert again() == [] and again(retry_empty=True) == ["2026-09-30"]                                # 日足は、--retry-empty を付けたときだけ


def test_a_trading_day_without_any_statement_is_told_with_its_date_but_does_not_stop(tmp_path):
    empty = (200, b'{"data": []}')
    get = _fake_sep(bad={("/fins/summary", "2026-09-01"): empty, ("/fins/summary", "2026-09-15"): empty})[0]
    run = lambda get, kinds, **kw: J.run_fetch(_client(get), S0, S1, kinds, "premium", root=tmp_path, now=NOW, log=lambda s: None, **kw)
    td = {f"{t:%Y-%m-%d}" for t in J.weekdays(S0, S1)} - SEP_HOL

    def told():
        lines = J.status_lines(J.fetch_status(tmp_path, td))
        return [*(x for x in lines if "開示が 1 件も無い" in x), lines[-1]]
    run(get, ["bars", "fins", "master"])
    line, end = told()                                                                               # 休みの 3 日と、財務の始まり（この作り物では 9-02）より前の日は、言わない
    assert line.startswith("- 取引のあった日なのに、財務の開示が 1 件も無い日 1: 2026-09-15（") and "`--what fins --retry-empty`" in line and "⚠" not in line and end == "- ⚠ は無い"
    run(_fake_sep()[0], ["fins"], retry_empty=True)
    assert told() == ["- ⚠ は無い"]


def test_a_closed_day_after_the_end_of_the_table_asks_for_a_newer_table():
    got = {"status": 200, "rows": 5, "pages": 1, "plan": "premium"}
    state = {"items": {"bars": {"2026-12-29": got, "2026-12-30": got, "2026-12-31": got | {"rows": 0}}}}
    line = lambda *td: next((x for x in J.status_lines({"root": "x", "kinds": {"bars": KIND}, "bytes": 0, "checks": J._cross_checks(state, set(td))}) if "期間の外" in x), "")
    assert "⚠" in line("2026-12-29", "2026-12-30") and "2026-12-31" in line("2026-12-29", "2026-12-30") and "./cfd jquants days" in line("2026-12-29", "2026-12-30")
    assert line("2026-12-29", "2026-12-30", "2027-01-04") == ""                                      # 年が明けて、次の営業日が表に入れば、消える


KIND = {"days": 1, "rows": 1, "first": None, "last": None, "empty": 0, "bytes": 0, "plans": ["premium"], "failed": [], "gaps": [], "lost": [], "wrong_date": []}


def test_non_200_after_first_page_is_a_failure_not_an_empty_day(tmp_path):
    get, _ = _fake_sep(page2={("/equities/bars/daily", "2026-09-02"): 210, ("/equities/bars/daily", "2026-09-03"): 500})
    r = J.run_fetch(_client(get), S0, pd.Timestamp("2026-09-04"), ["bars"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert r["kinds"]["bars"] == {"saved": 2, "empty": 0, "failed": 2, "rows": 2}
    st = J.fetch_status(tmp_path)["kinds"]["bars"]
    assert st["failed"] == ["2026-09-02", "2026-09-03"] and st["empty"] == 0
    assert not J.day_file(tmp_path, "bars", "2026-09-02").exists()


def test_status_flags_odd_number_of_empty_weekdays_in_a_year(tmp_path):
    days = [f"{t:%Y-%m-%d}" for t in J.weekdays(pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31"))]
    state = {"items": {"bars": {d: {"status": 200, "rows": 3, "plan": "premium"} for d in days}}}
    c = J._cross_checks(state, None)
    assert c["odd_years"] == ["2025 年（0 日）"]                       # 1 年そろっているのに休みが 0 日
    for d in days[10:40]:
        state["items"]["bars"][d]["rows"] = 0
    assert J._cross_checks(state, None)["odd_years"] == ["2025 年（30 日）"]
    for d in days[10:40]:
        state["items"]["bars"][d]["rows"] = 3
    for d in days[5:230:15]:
        state["items"]["bars"][d]["rows"] = 0
    assert J._cross_checks(state, None)["odd_years"] == []            # 15 日なら見当の内


def test_month_ending_on_weekend_still_gets_its_master_and_missing_months_are_flagged(tmp_path):
    assert f"{J.last_weekday(pd.Period('2026-10', 'M')):%Y-%m-%d}" == "2026-10-30"      # 10-31 は土曜
    get, calls = _fake_sep()
    a, b = pd.Timestamp("2026-09-24"), pd.Timestamp("2026-10-30")
    r = J.run_fetch(_client(get), a, b, ["bars", "master"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert [p["date"] for path, p in calls if path == "/equities/master"] == ["2026-09-30", "2026-10-30"] and r["undecided_months"] == []
    assert J.fetch_status(tmp_path)["checks"]["master_missing"] == []
    st = J.load_state(tmp_path)
    del st["items"]["master"]["2026-09-30"]
    J.save_state(tmp_path, st)
    s2 = J.fetch_status(tmp_path)
    assert s2["checks"]["master_missing"] == ["2026-09-30"] and s2["kinds"]["master"]["stray"] == ["2026-09-30"]
    text = "\n".join(J.status_lines(s2))
    assert "月末の一覧が無い月 1" in text and "記録に無いのにファイルがある日 1" in text


def test_plan_change_removes_old_files_of_days_that_turn_empty_or_fail(tmp_path):
    get, _ = _fake_sep()
    end = pd.Timestamp("2026-09-03")
    J.run_fetch(_client(get), S0, end, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    assert all(J.day_file(tmp_path, "bars", d).exists() for d in ("2026-09-01", "2026-09-02", "2026-09-03"))
    get2, _ = _fake_sep(bad={("/equities/bars/daily", "2026-09-02"): (200, b'{"data": []}'),
                             ("/equities/bars/daily", "2026-09-03"): (500, b'{"message": "oops"}')})
    J.run_fetch(_client(get2), S0, end, ["bars"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert sorted(f.name for f in (tmp_path / "bars").glob("*.gz")) == ["2026-09-01.csv.gz"]       # Free の分は残らない
    assert J.fetch_status(tmp_path)["kinds"]["bars"]["stray"] == []


def test_pace_cannot_be_made_faster_and_unknown_or_fins_paths_are_slow(tmp_path, capsys):
    assert J.plan_interval("free", 0.12) == 13.0 and J.plan_interval("free", 30) == 30 and J.plan_interval("premium", None) == 0.15
    assert J.path_floor("/fins/dividend") == 1.2 and J.path_floor("/fins/summary") == 1.2 and J.path_floor("/markets/whatever") == 1.2
    assert J.path_floor("/equities/bars/daily") == 0.0 and J.path_floor("/equities/master") == 0.0
    mod = _script()
    sleeps: list[float] = []
    get, _ = _fake_sep()
    base = ["fetch", "--from", "2026-09-01", "--to", "2026-09-02", "--dir", str(tmp_path / "a"), "--today", "2026-11-11", "--what", "bars"]
    mod.main(base + ["--plan", "free", "--interval", "0.12"], getter=get, sleep=sleeps.append)
    assert sleeps == [13.0] and "遅くする方にだけ効く" in capsys.readouterr().out          # 速くする指定は使わない
    sleeps.clear()
    mod.main(["fetch", "--from", "2026-09-01", "--to", "2026-09-02", "--dir", str(tmp_path / "b"), "--today", "2026-11-11", "--what", "bars",
              "--plan", "premium", "--also", "dividend=/fins/dividend", "--also", "other=/markets/thing"], getter=get, sleep=sleeps.append)
    assert sleeps == [0.15, 1.2, 1.2, 1.2, 1.2]                       # 財務の仲間・確かめていない入口は 1.2 秒より速くしない
    sleeps.clear()
    mod.main(base[:6] + [str(tmp_path / "c")] + base[7:] + ["--plan", "premium", "--interval", "2"], getter=get, sleep=sleeps.append)
    assert sleeps == [2.0]                                            # 遅くする方には効く
    c = J.Client(get, interval=0.0, sleep=sleeps.append, log=lambda s: None)
    assert c.interval == J.MIN_INTERVAL


def test_one_lock_for_every_dir_and_for_check_and_stale_locks_are_cleared(tmp_path):
    import os
    import time as _time
    mod = _script("jq_script4")
    get, calls = _fake_sep()
    J.LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    J.LOCK_FILE.write_text(str(os.getpid()))                           # 取得が動いている
    for argv in (["fetch", "--from", "2026-09-01", "--to", "2026-09-02", "--dir", str(tmp_path / "other"), "--today", "2026-11-11"],
                 ["check", "--today", "2026-10-15", "--out", str(tmp_path / "out")]):
        with pytest.raises(SystemExit, match="もう 1 本"):
            mod.main(argv, getter=get, sleep=lambda s: None)
    assert not calls and J.LOCK_FILE.exists()
    old = _time.time() - 3600
    for stale in ("", "0", "-5", "abc", "999999999"):                 # 空・0 以下・読めない・もう無い番号の印は古い印として消す
        J.LOCK_FILE.write_text(stale)
        os.utime(J.LOCK_FILE, (old, old))
        mod.main(["fetch", "--from", "2026-09-01", "--to", "2026-09-01", "--dir", str(tmp_path / "jq"), "--today", "2026-11-11", "--what", "bars",
                  "--retry-empty"], getter=get, sleep=lambda s: None)
        assert not J.LOCK_FILE.exists()
    J.LOCK_FILE.write_text("")                                         # いま置かれたばかりの空の印は、書いている途中かもしれないので消さない
    with pytest.raises(SystemExit, match="もう 1 本"):
        mod.main(["fetch", "--from", "2026-09-01", "--to", "2026-09-01", "--dir", str(tmp_path / "jq"), "--today", "2026-11-11"], getter=get,
                 sleep=lambda s: None)


def test_network_exceptions_are_waited_out_for_an_hour_and_fetch_keeps_state(tmp_path):
    import http.client

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"data": []}'

    for exc in (TimeoutError("timed out"), ConnectionResetError("reset"), http.client.IncompleteRead(b"x")):
        n, waits, said = {"i": 0}, [], []

        def opener(req, timeout, exc=exc, n=n):
            n["i"] += 1
            raise exc
        g = J.http_getter("SECRETKEY", sleep=waits.append, opener=opener, log=said.append)
        with pytest.raises(J.Stop) as e:
            g("/x", {"date": "2026-09-01"})
        assert n["i"] == 7 and waits == [30.0, 120.0, 300.0, 600.0, 900.0, 1800.0] and "続きから" in str(e.value)       # 1 時間あまり待って、だめなら止まる
        assert len(said) == 6 and said[1].startswith("  つながらない（") and said[1].endswith("）。120 秒待って、やり直す")
        assert "SECRETKEY" not in str(e.value) + "".join(said) and "2026-09-01" not in "".join(said)
    seq, waits = iter([TimeoutError("t")] * 3 + [None] + [TimeoutError("t")] + [None]), []

    def flaky(req, timeout):
        if next(seq) is not None:
            raise TimeoutError("t")
        return Resp()
    g = J.http_getter("k", sleep=waits.append, opener=flaky, log=lambda s: None)
    assert g("/x", {}) == (200, b'{"data": []}') and waits == [30.0, 120.0, 300.0]     # つながれば、そのまま続ける
    assert g("/x", {}) == (200, b'{"data": []}') and waits[3:] == [30.0]               # 次に切れたときは、また 30 秒から
    get, _ = _fake_sep()

    def dies(path, params):
        if params["date"] == "2026-09-03":
            raise TimeoutError("timed out")
        return get(path, params)
    r = J.run_fetch(_client(dies), S0, S1, ["bars"], "premium", root=tmp_path, now=NOW, log=lambda s: None)
    assert "途中で止まった" in r["stopped"] and J.fetch_status(tmp_path)["kinds"]["bars"]["days"] == 2      # 落ちずに止まり、取れた日は残る


def test_state_file_with_wrong_shape_stops(tmp_path):
    for text in ("[]", "{}", '{"items": []}', '{"items": {"bars": []}}', '{"items": {"bars": {"2026-09-01": 3}}}', "{broken"):
        (tmp_path / J.STATE_FILE).write_text(text, encoding="utf-8")
        with pytest.raises(J.Stop, match="読めない"):
            J.load_state(tmp_path)
        with pytest.raises(J.Stop):
            J.run_fetch(_client(_fake_sep()[0]), S0, S0, ["bars"], "free", root=tmp_path, now=NOW, log=lambda s: None)
    (tmp_path / J.STATE_FILE).unlink()
    assert J.load_state(tmp_path) == {"version": 1, "items": {}}


def test_only_the_added_entrance_can_be_tried_in_another_folder(tmp_path, capsys):
    """配当金の入口だけを、別の置き場所で試す（docs/survivorship.md 8.9 の 2）: 日足・財務・一覧は呼ばない。断られた日は、その置き場所にだけ残る。"""
    mod = _script("jq_probe")
    refused = {("/fins/dividend", d): (400, b'{"message": "out of range"}') for d in ("2026-09-01", "2026-09-02", "2026-09-03")}
    get, calls = _fake_sep(bad=refused)
    probe = ["fetch", "--dir", str(tmp_path / "probe"), "--today", "2026-11-11", "--plan", "premium", "--what", "", "--also", "dividend=/fins/dividend"]
    mod.main([*probe, "--from", "2026-09-07", "--to", "2026-09-09"], getter=get, sleep=lambda s: None)
    assert {p for p, _ in calls} == {"/fins/dividend"} and [q["date"] for _, q in calls] == ["2026-09-07", "2026-09-08", "2026-09-09"]
    out = capsys.readouterr().out
    assert "dividend: 取った 3 日（3 行）、行なし 0 日、取れなかった 0 日" in out and "頼まれた分は終わった" in out
    assert list(J.load_state(tmp_path / "probe")["items"]) == ["dividend"] and not (tmp_path / "probe" / "bars").exists()
    assert J.read_day(tmp_path / "probe", "dividend", "2026-09-07").columns.tolist() == ["DiscDate", "Code", "FNP"]     # 1 行目 ＝ 項目の名前
    mod.main([*probe, "--from", "2026-09-01", "--to", "2026-09-04"], getter=get, sleep=lambda s: None)                  # 古い日が断られる作りのとき
    out = capsys.readouterr().out
    assert "dividend: 取った 0 日（0 行）、行なし 0 日、取れなかった 3 日" in out and "止めた: 続けて 3 回断られたので止めた（最後は 400" in out.splitlines()[-1]      # 止まった理由は、いちばん最後
    assert "⚠ 取れなかった日 3" in out and len(calls) == 6                                                              # 4 日目は呼ばない
    assert [x.name for x in tmp_path.iterdir() if x.name != "home"] == ["probe"]                                                      # ほかの置き場所には、何も書かない


def test_statements_that_are_refused_at_the_start_are_seen_in_the_probe_and_then_asked_from_later(tmp_path, capsys):
    """財務の始まりより前の日が断られる作りのとき（docs/survivorship.md 8.9 の 2）: 試しの置き場所で分かる。本番は、財務だけを後の日から頼めば、⚠ は残らない。"""
    mod = _script("jq_probe_fins")
    refused = {("/fins/summary", d): (400, b'{"message": "out of range"}') for d in ("2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04")}
    get, calls = _fake_sep(bad=refused)
    base = ["fetch", "--today", "2026-11-11", "--plan", "premium"]
    run = lambda *more: (mod.main([*base, *more], getter=get, sleep=lambda s: None), capsys.readouterr().out)[1]  # noqa: E731
    out = run("--dir", str(tmp_path / "probe"), "--what", "fins", "--from", "2026-09-01", "--to", "2026-09-03")
    assert "fins: 取った 0 日（0 行）、行なし 0 日、取れなかった 3 日" in out and {p for p, _ in calls} == {"/fins/summary"}
    real = ["--dir", str(tmp_path / "real"), "--to", "2026-09-30"]
    run(*real, "--what", "bars,master", "--from", "2026-09-01")
    out = run(*real, "--what", "fins", "--from", "2026-09-07")
    assert "取れなかった 0 日" in out and "財務（開示）: 15 日分・15 行（2026-09-07〜2026-09-30）" in out
    days = {f"{t:%Y-%m-%d}" for t in J.weekdays(S0, S1)} - SEP_HOL
    assert J.status_lines(J.fetch_status(tmp_path / "real", trading_days=days))[-1] == "- ⚠ は無い"
    out = run("--dir", str(tmp_path / "wrong"), "--to", "2026-09-30", "--from", "2026-09-01")                   # 試さずに、いっしょに頼むと、そこで止まって、⚠ が残る
    assert "止めた: 続けて 3 回断られたので止めた" in out and "⚠ 取れなかった日 3" in out and not (tmp_path / "wrong" / "master").exists()
