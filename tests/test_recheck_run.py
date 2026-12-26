"""配当金のデータの予行・主の決め方・1 回だけの計算の止め・動かすコマンド（docs/survivorship.md 8.8 の 68〜70）。作ったデータだけ。"""
from __future__ import annotations

import json
import os
import re
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cfdbot import dividends as D
from cfdbot import jquants as J
from cfdbot import recheck as R
from cfdbot import survivorship as S
from tests import test_recheck as TR
from tests import test_survivorship as T


def _block(lines: list[str]) -> list[str]:
    return lines[lines.index(R.DIVIDEND_HEAD) + 1:lines.index(R.EVENT_HEAD)]


def _universe(tmp_path):
    uni = tmp_path / "universe.csv"
    uni.write_text("ticker\n1001.T\n1002.T\n9999.T\n")
    return uni


# --------------------------------------------------------------------------- 予行: 配当金のデータと、主
def test_the_rehearsal_shows_the_dividend_data_and_keeps_the_alternate_main(tmp_path):
    root, uni = TR._files(tmp_path)
    lines, warns, p = R.rehearsal(root, universe=uni)
    assert lines.index(R.DIVIDEND_HEAD) > 5 and "値動きの成績は出さない" in R.DIVIDEND_HEAD
    part = _block(lines)
    assert len(part) == 7 and part[0].startswith("- 配当金のデータ: 1 日分・1 行。項目の実際の名前: 会社 Code・権利落ちの日 ExDate・1 株の金額 DivRate・")
    assert "会社と権利落ちの日の組 1（決定のある組 1・予想だけの組 0・" in part[1] and part[1].endswith("権利落ちの日: 2024-03-28〜2024-03-28")
    assert part[2].endswith("届かない。いちばん低い年 2024: 100.0%。行の無い年 16（2008〜2023）")
    assert part[3].endswith("届かない。12 か月そろった年（2009 年から）が無い") and part[4].endswith("届かない。2024-03-28〜2024-03-28")
    assert part[5] == f"- 3 つの線のどれかに届かないので、{R.ALT_MAIN}。配当金のデータは、参考の列（配当のもう一方の作り方）にだけ使う"
    assert part[6] == "- 置けなかった配当（計算に使う表の会社の組のうち、権利落ちの日が営業日でない・前の終値が無い）: 0"
    assert not any("配当" in x for x in warns) and "- 主は、代わりの主（" in "\n".join(lines)
    assert p.root == root and p.w.dividends is False and p.w.skip is not None
    assert p.div.values.tolist() == [[T.A, pd.Timestamp("2024-03-28"), 10.0]] and list(p.div.columns) == ["code", "ex_date", "amount"]
    y = p.w.ret["yield"]                                                         # 配当込みの列は、参考のために残る（権利落ちの日に、金額 ÷ 前の終値）
    assert y.loc["2024-03-28", T.A] == pytest.approx(10 / p.panel.raw.loc["2024-03-27", T.A]) and float(y.to_numpy().sum()) == y.loc["2024-03-28", T.A]
    assert R.rehearse(root, universe=uni) == (lines, warns)


def test_a_premium_set_without_dividend_data_is_warned_and_a_free_one_is_not(tmp_path):
    uni = _universe(tmp_path)
    T.world(tmp_path / "a")
    lines, warns, p = R.rehearsal(tmp_path / "a", universe=uni)
    assert _block(lines) == [f"- 配当金のデータ: 取っていない。{R.ALT_MAIN}"] and p.div is None and p.w.dividends is False
    hit = [x for x in warns if "配当金" in x]
    assert len(hit) == 1 and hit[0].startswith("⚠ 配当金のデータが無い（Premium なら取れるはず: 取得に `--also dividend=/fins/dividend` を足す。")
    T.world(tmp_path / "b", plan="free")
    lines, warns = R.rehearse(tmp_path / "b", universe=uni)
    assert _block(lines) == [f"- 配当金のデータ: 取っていない。{R.ALT_MAIN}"] and not any("配当金" in x for x in warns)


def test_dividend_data_without_a_needed_field_is_not_used(tmp_path):
    w = T.world(tmp_path / "jq")
    w.put("dividend", "2024-02-01", [{"Code": T.A, "ExDate": "2024-03-28", "Amount": "10"}])
    w.save()
    lines, warns, p = R.rehearsal(tmp_path / "jq", universe=_universe(tmp_path))
    part = _block(lines)
    assert len(part) == 2 and "見つからない項目: 1 株の金額・" in part[0] and part[1] == f"- 配当金のデータは使わない。{R.ALT_MAIN}"
    hit = [x for x in warns if "配当金" in x]
    assert len(hit) == 1 and hit[0].startswith("⚠ 配当金のデータに、要る項目が見つからない（1 株の金額）。名前が見込みと違うおそれ")
    assert p.div is None and p.w.dividends is False


def test_reading_that_stops_falls_back_to_the_alternate_main(tmp_path, monkeypatch):
    root, uni = TR._files(tmp_path)
    monkeypatch.setattr(D, "table", lambda t: {}["形"])
    lines, warns, p = R.rehearsal(root, universe=uni)
    assert _block(lines) == [f"- 配当金のデータは使わない。{R.ALT_MAIN}"] and p.div is None and p.w.dividends is False
    assert any(x.startswith("⚠ 配当金のデータを読む所が途中で止まった: KeyError: '形'（test_recheck_run.py:") for x in warns)
    assert R.STRADDLE_HEAD in lines and "延べ 45・会社 3" in "\n".join(lines)      # ほかの予行の行は残る
    monkeypatch.setattr(D, "load", lambda *a, **k: (_ for _ in ()).throw(J.Stop("ファイルがこわれている")))
    lines, warns, p = R.rehearsal(root, universe=uni)
    assert _block(lines) == [f"- 配当金のデータは使わない。{R.ALT_MAIN}"] and "⚠ 配当金のデータは使えない: ファイルがこわれている" in warns
    assert p.div is None and p.w.dividends is False


def test_dividends_become_the_main_only_when_the_three_lines_are_met(tmp_path, monkeypatch):
    root, uni = TR._files(tmp_path)
    seen = {}

    def reach(t, div, pit, current):
        seen.update(t=t, div=div, pit=pit, current=np.asarray(current))
        return {"ok": True, "one": True, "two": True, "three": True, "rows": {2024: (1, 1)}, "names": {2024: (2, 2, 3, 3)},
                "first": pd.Timestamp("2008-06-25"), "last": pd.Timestamp("2024-03-28")}

    monkeypatch.setattr(D, "reach", reach)
    lines, _, p = R.rehearsal(root, universe=uni)
    part = _block(lines)
    assert part[5] == "- 主は、配当込み（3 つの線に、どれも届いた。8.2 の 4）" and "- 主は、配当込み（除く日は無い）" in lines
    assert p.w.dividends is True and p.w.skip is None and len(p.div) == 1
    assert len(seen["t"]) == 1 and seen["div"]["amount"].tolist() == [10.0]
    assert list(seen["pit"].columns) == list(p.panel.close.columns) and seen["pit"].index.equals(p.panel.close.index)   # 線は、取った全部の会社の表で数える
    assert seen["pit"].to_numpy().sum() == S.topix500(p.lists, p.panel.close.index, p.panel.close.columns).to_numpy().sum() > 0
    assert list(np.asarray(seen["pit"].columns)[seen["current"]]) == [T.A, T.B]   # 今の 490 社に入る会社（今の一覧の 1001・1002）
    one = dict(reach(None, None, pit=None, current=[]), ok=False, two=False)      # 3 つのうち 1 つでも届かなければ、代わりの主
    monkeypatch.setattr(D, "reach", lambda *a: one)
    lines, _, p = R.rehearsal(root, universe=uni)
    assert p.w.dividends is False and len(p.div) == 1
    assert _block(lines)[5].startswith("- 3 つの線のどれかに届かないので、") and "- 主は、代わりの主（" in "\n".join(lines)


def test_the_warnings_of_the_dividend_reading_reach_the_rehearsal(tmp_path):
    w = T.world(tmp_path / "jq")
    w.put("dividend", "2024-02-02", [TR.DIVIDEND])                              # 行の開示の日（2024-02-01）が、取った日と違う
    w.save()
    lines, warns, p = R.rehearsal(tmp_path / "jq", universe=_universe(tmp_path))
    hit = [x for x in warns if "配当金" in x]
    assert len(hit) == 1 and hit[0].startswith("⚠ 行の開示の日が、取った日と違う配当金のファイル 1 日（2024-02-02）") and len(p.div) == 1
    assert len(_block(lines)) == 7


def test_a_doubtful_split_check_is_a_warning_of_the_rehearsal_and_not_of_the_check(tmp_path, monkeypatch):
    root, uni = TR._files(tmp_path)
    real = S.adjusted

    def shaky(panel):
        open_, close, info = real(panel)
        a = {**info["first"], "splits": 200, "rate1": 0.98, "beyond": 4, "shrunk": 3}
        return open_, close, {"first": a, "rebuilt": True, "way": "掛ける", "again": a}

    monkeypatch.setattr(S, "adjusted", shaky)
    lines, warns = S.check(root, uni, log=None)
    row = next(x for x in lines if x.startswith("- 調整後の値"))
    assert row.endswith("作り直した後の 1) は 98.0%）。分割・併合の日に ±30% を超えて動いた 4 日のうち、調整で値動きが縮んだ 3 日・縮まない 1 日（縮まない日は、係数か日付の誤りのおそれ）")
    assert not any("調整後の値" in x for x in warns)                                # 点検の ⚠ は何を付けても越えられないので、予行のほうに出す
    hit = [x for x in R.rehearsal(root, universe=uni)[1] if "調整後の値" in x]
    assert len(hit) == 1 and hit[0].startswith("⚠ 調整後の値: 係数から作り直した後の「成り立つ割合」が 98.0% で、99.0% に届かない")
    monkeypatch.setattr(S, "adjusted", real)
    assert not any("調整後の値" in x for x in R.rehearsal(root, universe=uni)[1])
    assert "±30%" not in next(x for x in S.check(root, uni, log=None)[0] if x.startswith("- 調整後の値"))


def test_dividends_that_cannot_be_placed_are_counted(tmp_path):
    root, uni = TR._files(tmp_path)
    w = T.Files(root, "premium")
    w.state = J.load_state(root)
    extra = [{**TR.DIVIDEND, "RefNo": "D2", "CARefNo": "D2", "ExDate": T.HOLIDAY},                    # 営業日でない日
             {**TR.DIVIDEND, "RefNo": "D3", "CARefNo": "D3", "Code": "99990", "ExDate": T.HOLIDAY},   # 計算に使う表に無い会社は、数えない
             {**TR.DIVIDEND, "RefNo": "D4", "CARefNo": "D4", "Code": T.E, "ExDate": T.HOLIDAY}]       # 対象に 1 日も入らない会社も、数えない
    w.put("dividend", "2024-02-01", [TR.DIVIDEND, *extra])
    w.save()
    lines, _, p = R.rehearsal(root, universe=uni)
    assert _block(lines)[6].endswith("前の終値が無い）: 1") and "会社と権利落ちの日の組 4（" in _block(lines)[1] and len(p.div) == 4


def test_without_month_end_lists_nothing_is_prepared(tmp_path):
    w = T.world(tmp_path / "jq")
    for day in list(w.state["items"]["master"]):
        w.empty("master", day)
    w.save()
    with pytest.raises(J.Stop, match="月末の一覧が無い"):
        R.prepare(tmp_path / "jq", _universe(tmp_path))
    lines, warns, p = R.rehearsal(tmp_path / "jq", universe=_universe(tmp_path))
    assert p is None and len(lines) == 1 and warns == ["⚠ 予行はできない: 月末の一覧が無い（その時点の TOPIX500 を作れない）"]


def test_the_statements_are_read_once_and_a_reason_is_kept_when_they_cannot_be_made(tmp_path, monkeypatch):
    root, uni = TR._files(tmp_path)
    p = R.prepare(root, uni)
    assert p.fins is None
    t, info = R.fins_of(p)
    assert len(t) > 0 and info["plan"] == "premium" and R.fins_of(p) is p.fins
    calls = []
    monkeypatch.setattr(R.F, "load", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(J.Stop("財務に、要る項目が無い: 会社")))
    assert R.fins_of(p) is p.fins and calls == []                               # 2 回目は読まない
    q = R.prepare(root, uni)
    assert R.fins_of(q) == "財務に、要る項目が無い: 会社" and R.fins_of(q) == q.fins and len(calls) == 1 and calls[0][:2] == (root, "premium")
    lines, warns, r = R.rehearsal(root, universe=uni)                           # 予行は ⚠ にして、理由を覚える（計算には、その理由を渡す）
    assert "⚠ 予想の引き上げの事象は作れない: 財務に、要る項目が無い: 会社" in warns and r.fins == "財務に、要る項目が無い: 会社"
    assert any("S-J7 の決算は数えない" in x for x in lines) and R.SMALL_HEAD in lines


# --------------------------------------------------------------------------- 計算の前の止め（8.8 の 70）
GO_MISSING = "指令役の「計算してよい」が、まだ道具に書かれていない"
GO_TEXT = (GO_MISSING + "（docs/survivorship.md 8.8 の 71）。有料のデータの点検と予行の行を、指令役が見てから、日付（YYYY-MM-DD）を書く"
           "（Mac では書かない）。今できるのは点検だけ: ./cfd jquants recheck --check")
TWO_MISSING = "利用者の 2 つの決め（8.5 の案 A か B か・判定の読み方）が、まだ道具に書かれていない"


def _decided(monkeypatch, plan_a: bool | None = True, reading: str | None = "first", go: str | None = "2027-01-09") -> None:
    monkeypatch.setattr(R, "PLAN_A", plan_a)
    monkeypatch.setattr(R, "READING", reading)
    monkeypatch.setattr(R, "GO", go)


def test_the_decisions_are_written_and_nothing_is_calculated_in_the_tool_as_it_is_committed():
    assert R.PLAN_A is True and R.READING == "first"                            # 利用者の 2 つの決め（2026-12-08「①入れる ②そろえる」。docs/survivorship.md 9.3）
    assert R.RESULT == {} and R.GO is None                                      # まだ計算していない。指令役の合図も、まだ（8.8 の 71）
    assert R.BEFORE == (103, 110) and R.PLANNED == {True: 6, False: 4} and R.MARKER == "RECHECK_DONE.json"
    assert str(R.M2_SERIES) == "data/bundle/series/M2.csv"


def test_the_calculation_is_refused_until_everything_is_in_place(tmp_path, monkeypatch):
    for before in (104, None):                                                  # コミットした形: 指令役の合図が、まだ（--before より先に言う）
        assert R.refuse(tmp_path, before) == GO_TEXT
    for go in ("", " ", "まだ", "None", "2027-1-9", "20270109", "2027-01-09 ", "２０２７-01-09", True, 20270109):   # 合図は、日付の形の文字だけ
        _decided(monkeypatch, go=go)
        assert R.refuse(tmp_path, 104) == GO_TEXT
    for plan_a, reading in ((True, None), (None, "first"), (False, "二回目")):
        for go in ("2027-01-09", None):                                         # 利用者の決めが読めないときは、そちらを先に言う
            _decided(monkeypatch, plan_a, reading, go)
            assert TWO_MISSING in R.refuse(tmp_path, 104) and GO_MISSING not in R.refuse(tmp_path, 104)
    for plan_a, reading in ((True, "first"), (False, "registered")):
        _decided(monkeypatch, plan_a, reading)
        assert R.refuse(tmp_path, 103) is None and R.refuse(tmp_path, 110) is None          # 上の端: 決算 3・自社株買い 1・オプションの情報 2・流れの強さ 1 が先に済んだとき
        for bad in (None, 102, 111, True):
            assert "--before <計算の前の試した数> が要る" in R.refuse(tmp_path, bad) and f"受け取った数: {bad}" in R.refuse(tmp_path, bad)
    R.marker(tmp_path).write_text("{}")
    assert R.marker(tmp_path) == tmp_path / "RECHECK_DONE.json" and "もう 1 回計算した" in R.refuse(tmp_path, 104)
    _decided(monkeypatch, None, None)
    assert "もう 1 回計算した" in R.refuse(tmp_path, None)                       # 済んだ後は、何を付けても同じ答え
    R.marker(tmp_path).unlink()
    _decided(monkeypatch)
    monkeypatch.setattr(R, "RESULT", {"date": "2027-01-10"})
    assert "もう 1 回計算した" in R.refuse(tmp_path, 104)


def test_the_gate_needs_the_trading_days_and_a_premium_set(tmp_path, monkeypatch):
    T.world(tmp_path / "p")
    T.world(tmp_path / "f", plan="free")
    days = {"2024-01-04"}
    with pytest.raises(J.Stop, match=GO_MISSING):
        R.gate(tmp_path / "p", 104, days)
    _decided(monkeypatch)
    with pytest.raises(J.Stop, match="--before"):
        R.gate(tmp_path / "p", None, days)
    with pytest.raises(J.Stop, match="--trading-days <別の出所の営業日の表> が要る"):
        R.gate(tmp_path / "p", 104, None)
    with pytest.raises(J.Stop, match="Premium のひとそろいではない（プラン free）"):
        R.gate(tmp_path / "f", 104, days)
    assert R.gate(tmp_path / "p", 104, days) is None
    assert R.gate(tmp_path / "p", 104, set()) is None                           # 空でも「渡した」（中身は、点検が見る）


def test_the_original_series_is_read_by_month_end(tmp_path):
    assert R.original_m2(tmp_path / "none.csv") is None
    f = tmp_path / "M2.csv"
    f.write_text("month,d\n2024-02-29,-0.02\n2024-01-31,0.01\n2024-03-01,0.03\n2024-04-30,\n")
    d = R.original_m2(f)
    assert d.to_dict() == {pd.Timestamp("2024-01-31"): 0.01, pd.Timestamp("2024-02-29"): -0.02, pd.Timestamp("2024-03-31"): 0.03}
    assert list(d.index) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-29"), pd.Timestamp("2024-03-31")]      # 月の順に並べる
    f.write_text("date,d\n2024-01-31,0.01\n")
    with pytest.raises(J.Stop, match="列 month・d が無い"):
        R.original_m2(f)


# --------------------------------------------------------------------------- 1 回だけの計算
@pytest.fixture(scope="module")
def result():
    return TR._report_result()


def _fake_study(monkeypatch, result, seen: dict):
    def study(w, before, planned, reading, **kw):
        seen.update(w=w, before=before, planned=planned, reading=reading, **kw)
        return result
    monkeypatch.setattr(R, "study", study)


def test_the_run_calculates_once_with_the_decisions_written_in_the_tool(tmp_path, monkeypatch, result):
    root, uni = TR._files(tmp_path)
    p = R.rehearsal(root, universe=uni)[2]
    seen: dict = {}
    _fake_study(monkeypatch, result, seen)
    series = tmp_path / "M2.csv"
    series.write_text("month,d\n2024-01-31,0.01\n2024-02-29,-0.02\n")
    log = [].append
    with pytest.raises(J.Stop, match=GO_MISSING):                               # 指令役の合図が道具に無ければ、計算しない
        R.run(p, 104, out=tmp_path / "out", series=series, log=log)
    assert seen == {} and not R.marker(root).exists() and not (tmp_path / "out").exists()
    _decided(monkeypatch)
    with pytest.raises(J.Stop, match="--before"):
        R.run(p, 111, out=tmp_path / "out", series=series, log=log)
    assert seen == {}
    f = R.run(p, 104, out=tmp_path / "out", series=series, checks=["- 点検の行"], made="20270110-0930", log=log, draws=7)
    assert f == tmp_path / "out" / "20270110-0930" / "recheck.md"
    assert f.read_text(encoding="utf-8") == R.report(result, ["- 点検の行"], made="20270110-0930")
    assert seen["w"] is p.w and (seen["before"], seen["planned"], seen["reading"], seen["weekly"]) == (104, 6, "first", True)
    assert seen["draws"] == 7 and seen["log"] is log and seen["fins"] is p.fins and isinstance(p.fins, tuple)
    assert seen["original"].to_dict() == {pd.Timestamp("2024-01-31"): 0.01, pd.Timestamp("2024-02-29"): -0.02}
    assert isinstance(seen["small"], R.World) and seen["small"].dividends is False and seen["small"].index.equals(p.w.index)
    assert json.loads(R.marker(root).read_text(encoding="utf-8")) == {
        "date": "20270110-0930", "report": str(f), "before": 104, "planned": result["planned"], "trials": result["trials"], "plan": "A",
        "reading": "first", "go": "2027-01-09", "dividends": bool(result["dividends"]), "done": result["done"]}
    seen.clear()
    with pytest.raises(J.Stop, match="もう 1 回計算した"):                       # 2 回目は、動かしても止まる
        R.run(p, 104, out=tmp_path / "out2", series=series, log=log)
    assert seen == {} and not (tmp_path / "out2").exists()


def test_the_run_follows_the_other_decision_and_passes_reasons_instead_of_tables(tmp_path, monkeypatch, result):
    root, uni = TR._files(tmp_path)
    p = R.prepare(root, uni)
    seen: dict = {}
    _fake_study(monkeypatch, result, seen)
    _decided(monkeypatch, False, "registered")
    args = []
    monkeypatch.setattr(R, "build_small", lambda *a: args.append(a) or (_ for _ in ()).throw(J.Stop("市場区分の項目が無い一覧 3")))
    monkeypatch.setattr(R.F, "load", lambda *a, **k: (_ for _ in ()).throw(J.Stop("財務に、要る項目が無い: 会社")))
    f = R.run(p, 107, out=tmp_path / "out", series=tmp_path / "none.csv", log=TR.quiet)
    assert (seen["before"], seen["planned"], seen["reading"], seen["weekly"]) == (107, 4, "registered", False)
    assert seen["fins"] == "財務に、要る項目が無い: 会社" and seen["small"] == "市場区分の項目が無い一覧 3" and seen["original"] is None
    assert len(args) == 1 and all(x is y for x, y in zip(args[0], (p.panel, p.lists, p.div, p.w.dividends, p.prices), strict=True))
    assert re.fullmatch(r"\d{8}-\d{4}", f.parent.name) and f.parent.parent == tmp_path / "out"       # 日時を渡さなければ、今の日時
    mark = json.loads(R.marker(root).read_text(encoding="utf-8"))
    assert (mark["plan"], mark["reading"], mark["before"], mark["date"], mark["go"]) == ("B", "registered", 107, f.parent.name, "2027-01-09")
    assert f"- 計算した日時: {f.parent.name}" in f.read_text(encoding="utf-8")


def test_the_marker_is_put_only_after_the_report_is_written(tmp_path, monkeypatch, result):
    root, uni = TR._files(tmp_path)
    p = R.prepare(root, uni)
    _fake_study(monkeypatch, result, {})
    _decided(monkeypatch)
    real = R.report
    monkeypatch.setattr(R, "report", lambda *a, **k: {}["報告"])
    with pytest.raises(KeyError):
        R.run(p, 104, out=tmp_path / "out", series=tmp_path / "none.csv", made="a", log=TR.quiet)
    assert not R.marker(root).exists() and not (tmp_path / "out" / "a" / "recheck.md").exists()
    monkeypatch.setattr(R, "report", real)                                      # 途中で止まったとき（印が無い）は、同じコマンドでやり直せる
    f = R.run(p, 104, out=tmp_path / "out", series=tmp_path / "none.csv", made="a", log=TR.quiet)
    assert f.exists() and R.marker(root).exists() and "- （点検の行は、計算の前に画面に出したもの）" in f.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- コマンド（./cfd jquants recheck）
def _command(tmp_path, monkeypatch, result, check_warns: list[str] | None = None, plan: str = "premium", dividends: bool = True):
    """コマンドの試験の用意: 作ったファイル・点検（S.check）の替え玉・計算（R.study）の替え玉。返り値は（スクリプト、引数、計算に渡ったもの）。"""
    if dividends and plan == "premium":
        root, uni = TR._files(tmp_path)
    else:
        T.world(tmp_path / "jq", plan=plan)
        root, uni = tmp_path / "jq", _universe(tmp_path)
    td = tmp_path / "days.csv"
    td.write_text("Date\n" + "\n".join(f"{t:%Y-%m-%d}" for t in pd.bdate_range("2024-01-04", "2024-03-29")) + "\n")
    seen: dict = {}
    _fake_study(monkeypatch, result, seen)
    checked = []
    monkeypatch.setattr(S, "check", lambda root, universe, trading_days: checked.append(trading_days) or (["点検の行"], list(check_warns or [])))
    seen["checked"] = checked
    m = T._script("jq_recheck_run")
    monkeypatch.setattr(m, "_getter", lambda: (_ for _ in ()).throw(AssertionError("ネットにつなごうとした")))
    monkeypatch.setattr(J, "CALC_LOCK", tmp_path / "home" / "recheck.lock")
    return m, ["recheck", "--dir", str(root), "--universe", str(uni), "--trading-days", str(td), "--out", str(tmp_path / "out")], seen


def _soft(monkeypatch, warns: list[str]) -> None:
    """予行の ⚠ を、決まった行にする（作り物は 61 日しか無いので、そのままでは ⚠ が何行も出る）。"""
    real = R.rehearsal

    def rehearsal(*a, **k):
        lines, _, p = real(*a, **k)
        return lines, list(warns), p
    monkeypatch.setattr(R, "rehearsal", rehearsal)


def test_the_command_only_checks_with_the_check_flag(tmp_path, monkeypatch, result, capsys):
    m, args, seen = _command(tmp_path, monkeypatch, result)
    _decided(monkeypatch)
    _soft(monkeypatch, [])
    assert m.main([*args, "--check"]) == tmp_path / "jq"
    out = capsys.readouterr().out
    assert "点検の行" in out and R.DIVIDEND_HEAD in out and out.rstrip().endswith("⚠ は無い") and "w" not in seen
    assert not R.marker(tmp_path / "jq").exists() and not (tmp_path / "out").exists() and len(seen["checked"][0]) > 20
    _soft(monkeypatch, ["⚠ 予行の ⚠"])
    with pytest.raises(SystemExit, match="⚠ が 1 行ある。この行をそのまま利用者に伝えて"):
        m.main([*args, "--check", "--before", "104", "--warnings-seen"])       # 点検だけのときは、何を付けても計算しない
    assert "w" not in seen and not R.marker(tmp_path / "jq").exists()
    _soft(monkeypatch, [])                                                     # 点検の側の ⚠ だけでも、同じ
    monkeypatch.setattr(S, "check", lambda root, universe, trading_days: (["点検の行"], ["⚠ 点検の ⚠"]))
    with pytest.raises(SystemExit, match="⚠ が 1 行ある。この行をそのまま利用者に伝えて"):
        m.main([*args, "--check"])


def test_the_command_stops_before_checking_when_the_calculation_is_not_allowed(tmp_path, monkeypatch, result, capsys):
    m, args, seen = _command(tmp_path, monkeypatch, result)
    _soft(monkeypatch, [])
    with pytest.raises(SystemExit, match="止めた: " + GO_MISSING):               # コミットした形のままでは、何を付けても計算しない
        m.main([*args, "--before", "104", "--warnings-seen"])
    _decided(monkeypatch, None, None)
    with pytest.raises(SystemExit, match="止めた: 利用者の 2 つの決め.*まだ道具に書かれていない"):
        m.main([*args, "--before", "104"])
    _decided(monkeypatch)
    with pytest.raises(SystemExit, match="止めた: --before <計算の前の試した数> が要る"):
        m.main(args)
    with pytest.raises(SystemExit, match="止めた: --before"):
        m.main([*args, "--before", "111"])
    with pytest.raises(SystemExit, match="止めた: --trading-days"):
        m.main([*[a for a in args if a != "--trading-days" and not a.endswith("days.csv")], "--before", "104"])
    nofile = [str(tmp_path / "nofile.csv") if a.endswith("days.csv") else a for a in args]
    with pytest.raises(SystemExit, match="止めた: .*nofile.csv が読めない"):      # 営業日の表が読めないのは、ほかの止めを通った後に言う
        m.main([*nofile, "--before", "104"])
    with pytest.raises(SystemExit, match="止めた: --before"):
        m.main(nofile)
    _decided(monkeypatch, go=None)
    with pytest.raises(SystemExit, match="止めた: " + GO_MISSING):               # 止めを言う順（8.8 の 71）: 合図が無いことを、先に言う
        m.main([*nofile, "--before", "104"])
    _decided(monkeypatch)
    R.marker(tmp_path / "jq").write_text("{}")
    with pytest.raises(SystemExit, match="止めた: 確かめ直しは、もう 1 回計算した"):
        m.main([*nofile, "--before", "104"])
    assert seen["checked"] == [] and "w" not in seen and capsys.readouterr().out == ""       # 点検より前に止まる（何も出さない）


def test_the_command_does_not_calculate_on_a_set_that_is_not_premium(tmp_path, monkeypatch, result):
    m, args, seen = _command(tmp_path, monkeypatch, result, plan="free")
    _decided(monkeypatch)
    _soft(monkeypatch, [])
    with pytest.raises(SystemExit, match="止めた: 取ったデータが Premium のひとそろいではない（プラン free）"):
        m.main([*args, "--before", "104"])
    assert seen["checked"] == [] and "w" not in seen


def test_a_warning_of_the_check_cannot_be_passed_and_one_of_the_rehearsal_needs_the_flag(tmp_path, monkeypatch, result, capsys):
    m, args, seen = _command(tmp_path, monkeypatch, result, check_warns=["⚠ 取得の記録に ⚠ が 1 行ある"])
    _decided(monkeypatch)
    _soft(monkeypatch, [])
    with pytest.raises(SystemExit, match="止めた: 点検に ⚠ が 1 行ある。計算しない（この ⚠ は、--warnings-seen でも越えられない"):
        m.main([*args, "--before", "104", "--warnings-seen"])
    assert "w" not in seen and not R.marker(tmp_path / "jq").exists()
    monkeypatch.setattr(S, "check", lambda root, universe, trading_days: (["点検の行"], []))
    _soft(monkeypatch, ["⚠ 予行の ⚠ 1", "⚠ 予行の ⚠ 2"])
    with pytest.raises(SystemExit, match="止めた: 予行に ⚠ が 2 行ある。計算しない"):
        m.main([*args, "--before", "104"])
    assert "w" not in seen and not R.marker(tmp_path / "jq").exists()
    capsys.readouterr()
    f = m.main([*args, "--before", "104", "--warnings-seen"])                  # 指令役が見た後だけ
    out = capsys.readouterr().out
    assert f.parent.parent == tmp_path / "out" and f.name == "recheck.md" and f"報告: {f}" in out and "1 回だけの計算は済んだ" in out
    assert (seen["before"], seen["planned"], seen["weekly"]) == (104, 6, True)
    text = f.read_text(encoding="utf-8")
    four = text.split("\n## 4. 点検\n")[1]
    assert "点検の行" in four and R.DIVIDEND_HEAD in four and "⚠ 予行の ⚠ 2" in four          # 報告の 4 章に、点検と予行の行を残す
    assert json.loads(R.marker(tmp_path / "jq").read_text(encoding="utf-8"))["report"] == str(f)
    seen.pop("w")
    with pytest.raises(SystemExit, match="止めた: 確かめ直しは、もう 1 回計算した"):
        m.main([*args, "--before", "104", "--warnings-seen"])
    assert "w" not in seen


def test_the_command_calculates_when_nothing_warns_and_stops_when_the_tables_cannot_be_made(tmp_path, monkeypatch, result, capsys):
    m, args, seen = _command(tmp_path, monkeypatch, result)
    _decided(monkeypatch, False, "registered")
    _soft(monkeypatch, [])
    real = R.rehearsal
    monkeypatch.setattr(R, "rehearsal", lambda *a, **k: (["予行の行"], [], None))
    with pytest.raises(SystemExit, match="止めた: 計算に使う表を作れなかった"):
        m.main([*args, "--before", "105"])
    monkeypatch.setattr(R, "rehearsal", lambda *a, **k: {}["予行"])
    for more in ([], ["--warnings-seen"]):                                      # 予行が思わぬ所で止まったら、⚠ を出して、計算しない（何を付けても）
        with pytest.raises(SystemExit, match="止めた: 計算に使う表を作れなかった"):
            m.main([*args, "--before", "105", *more])
        assert "⚠ 道具の 2 つ目の予行が途中で止まった: KeyError: '予行'" in capsys.readouterr().out
    assert "w" not in seen and not R.marker(tmp_path / "jq").exists()
    monkeypatch.setattr(R, "rehearsal", real)
    monkeypatch.setattr(R, "study", lambda *a, **k: (_ for _ in ()).throw(J.Stop("学習に使える日が無い")))
    with pytest.raises(SystemExit, match="^止めた: 学習に使える日が無い"):       # 計算が途中で止まったら、理由を 1 行で出す（印は置かない）
        m.main([*args, "--before", "105"])
    assert not R.marker(tmp_path / "jq").exists() and not list((tmp_path / "out").glob("*/recheck.md"))
    _fake_study(monkeypatch, result, seen)
    f = m.main([*args, "--before", "105"])
    assert f.exists() and (seen["before"], seen["planned"], seen["reading"], seen["weekly"]) == (105, 4, "registered", False)
    assert "1 回だけの計算を始める" in capsys.readouterr().out and len(seen["checked"][-1]) > 20


def test_only_one_calculation_runs_at_a_time(tmp_path, monkeypatch, result, capsys):
    """同じ頼みが、別の会話から重なっても、2 本目は始めない（1 回だけの印は、終わってから置くので、それだけでは止まらない）。取得とは別の印なので、別のデータの取得とは、一緒に動かせる。"""
    m, args, seen = _command(tmp_path, monkeypatch, result)
    monkeypatch.setattr(J, "LOCK_FILE", tmp_path / "home" / "jquants.lock")
    _decided(monkeypatch)
    _soft(monkeypatch, [])
    held, real = [], R.run
    monkeypatch.setattr(R, "run", lambda *a, **k: held.append((J.CALC_LOCK.read_text(), J.LOCK_FILE.exists())) or real(*a, **k))
    J.CALC_LOCK.parent.mkdir(parents=True)
    J.CALC_LOCK.write_text(str(os.getpid()))                                  # もう 1 本が動いている
    with pytest.raises(SystemExit, match="もう 1 本の J-Quants の確かめ直しの計算が動いている.*終わるのを待つ"):
        m.main([*args, "--before", "104"])
    assert held == [] and seen["checked"] == [] and J.CALC_LOCK.exists()
    m.main([*args, "--check"])                                                # 点検は、いつでも動かせる
    J.CALC_LOCK.unlink()
    monkeypatch.setattr(S, "check", lambda *a, **k: (["点検の行"], ["⚠ 点検の ⚠"]))
    with pytest.raises(SystemExit, match="止めた: 点検に ⚠"):
        m.main([*args, "--before", "104"])
    assert not J.CALC_LOCK.exists()                                           # 止まっても、印を残さない
    monkeypatch.setattr(S, "check", lambda *a, **k: (["点検の行"], []))
    m.main([*args, "--before", "104"])
    assert held == [(str(os.getpid()), False)] and not J.CALC_LOCK.exists()


# --------------------------------------------------------------------------- 別の出所の営業日の表（./cfd jquants days。8.2 の 8）
WEEKDAYS = [f"{t:%Y-%m-%d}" for t in pd.bdate_range("2008-01-04", "2009-12-30")]
CLOSED = WEEKDAYS[5::17]                                                     # 休みの平日（2008 年に 15 日・2009 年に 16 日）
OPEN = [d for d in WEEKDAYS if d not in CLOSED]


def _days_command(monkeypatch, tmp_path, nikkei, topix):
    """./cfd jquants days を、Yahoo の替え玉（日付 → 出来高。誤りなら、その誤り）で動かす。"""
    m, asked = T._script("jq_days"), []
    monkeypatch.setattr(m, "_getter", lambda: (_ for _ in ()).throw(AssertionError("J-Quants につなごうとした")))

    def fetch(ticker, since):
        asked.append((ticker, since))
        got = {"^N225": nikkei, "1306.T": topix}[ticker]
        if isinstance(got, Exception):
            raise got
        return pd.DataFrame({"date": list(got), "volume": list(got.values())})
    monkeypatch.setattr(J, "yahoo_volume", fetch)
    f = tmp_path / "days" / "table.csv"
    return f, asked, lambda *more: m.main(["days", "--days-file", str(f), *more])


def test_the_days_with_trades_in_either_source_are_written_without_prices(tmp_path, monkeypatch, capsys):
    late = [d for d in OPEN if d >= "2009-01-05"]                              # 1306 の日足は、2009 年からしか無い
    nikkei = dict.fromkeys(OPEN, 9.0) | {OPEN[30]: float("nan"), OPEN[300]: 0.0, CLOSED[4]: 0.0}       # 本当の営業日なのに、出来高が 0 の日がある
    topix = dict.fromkeys(late, 5.0) | {CLOSED[20]: 0.0, CLOSED[21]: 0.0}      # 休みの日なのに、出来高 0 の行がある
    del nikkei[OPEN[301]]                                                      # 片方に、行の無い日
    f, asked, run = _days_command(monkeypatch, tmp_path, nikkei, topix)
    assert run() == f and asked == [("^N225", "2008-01-01"), ("1306.T", "2008-01-01")]
    want = [d for d in OPEN if d != OPEN[30]]                                  # 2008 年は、日経平均だけで決まる
    assert f.read_text().splitlines() == ["Date", *want] and J.read_trading_days(f) == set(want)
    assert capsys.readouterr().out.splitlines() == [
        f"営業日の表: {f}（Yahoo の日経平均か 1306 に、出来高のある日。{want[0]}〜{want[-1]}・{len(want):,} 日）",
        "平日のうち、表に無い日（休みの日）の数: 2008 19・2009 16"]              # 2008 年は、1 月 1〜3 日と、出来高の空だった 1 日も入れて


def test_the_known_gaps_of_both_sources_are_filled_in(tmp_path, monkeypatch):
    days = dict.fromkeys([d for d in OPEN if d != "2009-09-01"], 9.0)          # 2009-09-01 は火曜で、本当は営業日
    f, _, run = _days_command(monkeypatch, tmp_path, days, days)
    run()
    assert "2009-09-01" in OPEN and J.read_trading_days(f) == set(OPEN)         # 期間の外の、2010 年の 2 日は、足さない


def test_a_table_that_starts_late_or_has_too_many_holes_is_warned(tmp_path, monkeypatch, capsys):
    assert str(T._script("jq_days").DAYS_FILE) == "data/jquants_days.csv"
    f, asked, run = _days_command(monkeypatch, tmp_path, (days := {d: 1.0 for d in OPEN if d >= "2008-05-08"}), days)
    run("--from", "2008-05-01")
    assert asked[0] == ("^N225", "2008-05-01") and "⚠ 表の始まり（2008-05-08）が、確かめ直しの始まり（2008-05-07）より後" in capsys.readouterr().out      # 1 日でも遅ければ知らせる
    assert J.read_trading_days(f) == set(days)                                 # 前の表が無ければ、おかしくても書く（⚠ は出ている）
    days = {d: 1.0 for d in OPEN if not "2009-02-02" <= d <= "2009-03-31"}
    f, _, run = _days_command(monkeypatch, tmp_path, days, days)
    run()
    shown = capsys.readouterr().out.splitlines()
    assert len(shown) == 3 and shown[2].startswith("⚠ 休みの日の数が見当（年 10〜25 日）から外れた年がある: 2009（")
    days = {d: 1.0 for d in WEEKDAYS}                                          # 休みの日にも出来高のある、おかしな表
    f, _, run = _days_command(monkeypatch, tmp_path, days, days)
    run()
    assert capsys.readouterr().out.splitlines()[-1].startswith("⚠ 休みの日の数が見当（年 10〜25 日）から外れた年がある: 2008（")      # 途中までの 2009 年は、少なくてもふつう


def test_a_failure_keeps_the_table_of_the_last_time(tmp_path, monkeypatch):
    days = dict.fromkeys(OPEN, 1.0)
    f, _, run = _days_command(monkeypatch, tmp_path, days, days)
    run()
    before = f.read_text()
    few = dict.fromkeys(OPEN[:19], 1.0)
    for nikkei, topix, words in ((few, few, "営業日の表に 20 日分も無い（19 日）"), (days, RuntimeError("1306.T のデータが空"), "営業日の表を取れなかった（RuntimeError: 1306.T のデータが空）")):
        run = _days_command(monkeypatch, tmp_path, nikkei, topix)[2]
        with pytest.raises(SystemExit, match=f"止めた: {words}"):
            run()
        assert f.read_text() == before


def test_a_doubtful_table_does_not_replace_the_good_one_of_the_last_time(tmp_path, monkeypatch, capsys):
    days = dict.fromkeys(OPEN, 1.0)
    f, _, run = _days_command(monkeypatch, tmp_path, days, days)
    run()
    before, late = f.read_text(), {d: 1.0 for d in OPEN if d >= "2008-05-08"}                        # Yahoo が、始めのほうを返さなかった
    holes = {d: 1.0 for d in OPEN if not "2009-02-02" <= d <= "2009-03-31"}
    capsys.readouterr()
    for bad, more, words in ((late, ("--from", "2008-05-01"), "⚠ 表の始まり（2008-05-08）"), (holes, (), "⚠ 休みの日の数が見当")):
        assert _days_command(monkeypatch, tmp_path, bad, bad)[2](*more) == f and f.read_text() == before
        shown = capsys.readouterr().out.splitlines()
        assert len(shown) == 3                                                 # ⚠ は、どちらも 1 行だけ
        assert shown[0].startswith(f"営業日の表: {f} は、前のまま残した（新しく取れたものは、下の ⚠ のとおり、おかしい。") and f"{min(bad)}〜{max(bad)}・{len(bad):,} 日" in shown[0]
        assert any(x.startswith(words) for x in shown[1:])


def test_only_the_date_and_the_volume_are_taken_from_yahoo(monkeypatch):
    asked = []

    class Ticker:
        def __init__(self, name):
            self.name = name

        def history(self, **kw):
            asked.append((self.name, kw["start"], kw["interval"], kw["raise_errors"]))
            days = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-05"], tz="Asia/Tokyo")
            return pd.DataFrame({"Open": 1.0, "Close": 2.0, "Volume": [5, 6, 0]}, index=days) if self.name == "^N225" else pd.DataFrame()
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=Ticker))
    got = J.yahoo_volume("^N225", "2008-01-01")
    assert got.to_dict("list") == {"date": ["2024-01-04", "2024-01-05", "2024-01-05"], "volume": [5, 6, 0]} and asked == [("^N225", "2008-01-01", "1d", True)]
    with pytest.raises(RuntimeError, match="1306.T のデータが空"):
        J.yahoo_volume("1306.T", "2008-01-01")
