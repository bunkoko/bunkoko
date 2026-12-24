"""足す検証の、1 回だけの計算・報告・印（docs/jquants_added.md 1.8・5〜7 章）の試験。作った市場だけを使う。"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import recheck
from cfdbot.added import checks as K
from cfdbot.added import funds as W
from cfdbot.added import judge as Q
from cfdbot.added import ready as A
from cfdbot.added import study as T
from tests import added_files as F
from tests import added_market as M

INDEX = pd.bdate_range("2017-06-01", "2025-06-30")
NUMBERS = (10, 16, 21, 22, 34, 38)


@pytest.fixture(scope="module")
def parts():
    r = M.ready_of(**M.lively(INDEX, n=260, seed=5))
    plans = {n: K.PLANS[n](r.w) for n in NUMBERS}
    line = 100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0002, 0.01, len(INDEX) + 1))
    return r, plans, {A.FUND: A.Fund(line, line, pd.DatetimeIndex([]))}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / recheck.MARKER).write_text("{}", encoding="utf-8")
    return tmp_path / "data"


def go(monkeypatch, numbers=NUMBERS, **kw) -> T.Go:
    x = T.Go("2027-01-10", numbers, before=116, **kw)
    monkeypatch.setattr(T, "GO", x)
    return x


def compute(parts, root, found=None, made="20270110-2100"):
    r, plans, funds = parts
    return T.run(replace(r, root=root, funds=funds), found or K.Found(), plans, out=root.parent / "out", made=made, log=None)


# --------------------------------------------------------------------------- 止め
def test_the_reasons_not_to_compute_come_in_order(tmp_path, monkeypatch):
    assert "6 つの計算が、まだ済んでいない" in T.refuse(tmp_path)
    (tmp_path / recheck.MARKER).write_text("{}", encoding="utf-8")
    assert T.GO is None and "「計算してよい」が、まだ道具に書かれていない" in T.refuse(tmp_path) and "--check" in T.refuse(tmp_path)
    go(monkeypatch)
    assert T.refuse(tmp_path) is None
    (tmp_path / T.MARKER).write_text(json.dumps({str(n): {} for n in NUMBERS[1:]}), encoding="utf-8")
    assert T.refuse(tmp_path) is None and T.left(tmp_path) == [10]                    # 済んでいない番号だけが、残る
    monkeypatch.setattr(T, "RESULT", {10: "2027-01-10 使えない"})
    assert "もう 1 回計算した" in T.refuse(tmp_path)
    monkeypatch.setattr(T, "RESULT", {})
    (tmp_path / T.MARKER).write_text("{こわれた", encoding="utf-8")
    assert "読めない" in T.refuse(tmp_path)                                           # 印がこわれていたら、済んだ番号が分からないので、動かさない


def test_a_wrong_order_or_an_unknown_number_is_refused(root, monkeypatch):
    go(monkeypatch, (10, 25))
    assert "25" in T.refuse(root)
    go(monkeypatch, (10, 10))
    assert "2 回" in T.refuse(root)
    monkeypatch.setattr(T, "GO", T.Go("すぐ", (10,), before=116))
    assert "日付" in T.refuse(root)


def test_the_gate_needs_the_paid_plan_the_calendar_and_a_clean_record(tmp_path, monkeypatch):
    market = F.cut(M.lively(pd.bdate_range("2024-01-04", "2025-12-30"), n=30, seed=1), 40)
    go(monkeypatch)
    days = {f"{d:%Y-%m-%d}" for d in market["raw"].index}
    for plan, given, words in (("free", days, "Premium"), ("premium", None, "--trading-days"), ("premium", days | {"2024-02-29"}, "⚠")):
        root = F.write(tmp_path / f"{plan}{given is None}{len(given or ())}", market, plan=plan)
        (root / recheck.MARKER).write_text("{}", encoding="utf-8")
        if "2024-02-29" in (given or ()):
            state = J.load_state(root)                                                # 取引のあった日なのに「行なし」と覚えている
            state["items"]["bars"]["2024-02-29"] = {"status": 200, "rows": 0, "pages": 1, "plan": plan}
            J.save_state(root, state)
        with pytest.raises(J.Stop, match=words):
            T.gate(root, given)


def test_a_clean_record_passes_the_gate(tmp_path, monkeypatch):
    go(monkeypatch)
    traded = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2024-03-01", "2024-03-29") if f"{d:%m-%d}" != "03-20"]
    items: dict = {"bars": {"2024-03-20": {"status": 200, "rows": 0, "pages": 1, "plan": "premium"}}}
    for day in traded:
        F.put(tmp_path, "bars", day, pd.DataFrame({"Code": ["13010"]}), items, "premium")
    F.put(tmp_path, "master", traded[-1], pd.DataFrame({"Code": ["13010"]}), items, "premium")
    J.save_state(tmp_path, {"version": 1, "items": items})
    (tmp_path / recheck.MARKER).write_text("{}", encoding="utf-8")
    assert T.record(tmp_path, set(traded)) == [] and T.gate(tmp_path, set(traded)) is None      # 最後の「⚠ は無い」の行は、数えない
    assert len(T.record(tmp_path, {*traded, "2024-03-20"})) == 1


# --------------------------------------------------------------------------- 計算・報告・印
def test_the_run_writes_a_report_the_series_and_one_mark_for_each_number(parts, root, monkeypatch):
    go(monkeypatch)
    f = compute(parts, root)
    marks, text = json.loads((root / T.MARKER).read_text(encoding="utf-8")), f.read_text(encoding="utf-8")
    assert f == root.parent / "out" / "20270110-2100" / "added.md" and set(marks) == {str(n) for n in NUMBERS}
    assert [marks[str(n)]["trial"] for n in (10, 16, 22, 34, 38)] == [117, 118, 119, 120, 121] and marks["21"]["trial"] is None   # 数が足りない 21 は、試した数に入れない
    for n in (10, 16, 22, 34, 38):
        got = T.saved(marks[str(n)])
        assert marks[str(n)]["verdict"] in (Q.GOOD, Q.UNSURE, Q.BAD) and marks[str(n)]["go"] == "2027-01-10"
        assert len(got["net"]) >= 60 and got["rand"].shape == (300, len(got["net"])) and np.allclose(got["net"], got["gross"] - 0.0005 * got["turn"])
    assert marks["21"]["file"] is None and marks["21"]["verdict"] == Q.SHORT
    assert "## 1. 判定" in text and "お金は入れない" in text and "4〜5 割" in text and "全部の計算が済んだ後" in text
    assert "### 1.4" not in text                                                      # 前の回が無い・まとめを出さない回
    with pytest.raises(J.Stop, match="もう 1 回計算した"):
        compute(parts, root, made="20270111-2100")
    assert not (root.parent / "out" / "20270111-2100").exists()


def test_a_number_with_too_few_months_shows_no_result_at_all(parts, root, monkeypatch):
    go(monkeypatch, (21, 22))
    text = compute(parts, root).read_text(encoding="utf-8")
    rows = [x for x in text.splitlines() if x.startswith("| JM-21")]
    assert len(rows) == 1 and Q.SHORT in rows[0] and "%" not in rows[0].replace("（1 年）", "") and "JM-21" not in text.split("## 2.")[1].split("## 5.")[0]


def test_a_stopped_number_waits_and_is_not_marked(parts, root, monkeypatch):
    found = K.Found()
    found.stop((16, 22), "作った止める理由")
    go(monkeypatch, (10, 16, 22), seen=(22,))
    text = compute(parts, root, found).read_text(encoding="utf-8")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert set(marks) == {"10", "22"} and "JM-16" in text.split("### 1.2")[1].split("###")[0] and "作った止める理由" in text
    assert T.left(root) == [16]                                                       # 後で、合図を書き直せば、計算できる
    go(monkeypatch, (16,), seen=(16,))
    monkeypatch.setattr(T, "GO", replace(T.GO, before=118))
    compute(parts, root, found, made="20270112-2100")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert set(marks) == {"10", "16", "22"} and marks["16"]["trial"] == 119 and marks["10"]["trial"] == 117


def test_the_next_trial_number_must_follow_the_marked_ones(parts, root, monkeypatch):
    go(monkeypatch, (10,))
    compute(parts, root)
    go(monkeypatch, (16,))                                                            # before が 116 のまま（117 は、もう使った）
    assert "117" in T.refuse(root)


def put(root: Path, number: int, net: np.ndarray, start: str = "2010-01", **more) -> dict:
    """計算の済んだ番号の作り物（月ごとの d を置いて、印の中身を返す）。"""
    months, file = pd.period_range(start, periods=len(net), freq="M"), root / f"{number}.npz"
    np.savez_compressed(file, months=months.asi8, gross=net, turn=net * 0, net=net, rand=np.zeros((2, len(net))))
    return {"verdict": Q.BAD, "trial": 117, "file": str(file), "report": "x"} | more


def test_the_series_of_the_year_end_test_is_one_number_a_year(tmp_path):
    x = np.arange(36.0)
    s = T.series(21, put(tmp_path, 21, x))
    assert s.index.astype(str).tolist() == ["2010-01", "2011-01", "2012-01", "2013-01"] and s.iloc[1] == x[11:23].sum()   # 12 月〜次の 11 月で 1 回分
    assert len(T.series(22, put(tmp_path, 22, x))) == 36


def test_the_summary_reads_only_what_passed_and_treats_two_numbers_specially(tmp_path):
    rng = np.random.default_rng(0)
    done = {1: put(tmp_path, 1, rng.normal(0, 1, 180), verdict=Q.GOOD), 16: put(tmp_path, 16, rng.normal(0, 1, 180), verdict=Q.UNSURE),
            20: put(tmp_path, 20, rng.normal(0, 1, 180), verdict=Q.GOOD, joined=0.4), 34: put(tmp_path, 34, rng.normal(0, 1, 180), verdict=Q.GOOD, market_t=2.0),
            21: {"verdict": Q.SHORT, "file": None, "trial": None, "report": "x"}}
    s = T.summary(done)
    assert s["numbers"] == [1, 16, 20, 34] and s["passed"] == [1, 20, 34] and s["chance"]["real_kinds"] == 3 and s["best"][0] in s["numbers"]
    done[20]["joined"] = 0.6                                                          # 20 と 1 の重なりが 50% を超えたら、同じ種類
    assert T.summary(done)["chance"]["real_kinds"] == 2
    done[34]["market_t"] = 1.0                                                        # 34 は、市場が上がっただけかもしれないときは、種類に数えない
    assert T.summary(done)["chance"]["real_kinds"] == 1


def test_what_the_summary_needs_is_kept_in_the_marks(parts, root, monkeypatch):
    r, plans, fund = parts
    monkeypatch.setattr(T.K, "joins", lambda p: 0.62)
    go(monkeypatch, (20, 34))
    text = compute((r, {**plans, 20: plans[22]}, fund), root).read_text(encoding="utf-8")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert marks["20"]["joined"] == 0.62 and "joined" not in marks["34"] and f"（{marks['34']['market_t']:.2f}）" in text.split("市場の動きを除いた残り: ")[1]


def test_a_number_without_groups_from_the_check_is_not_computed(parts, root, monkeypatch):
    r, plans, fund = parts
    go(monkeypatch, (10, 22))
    text = compute((r, {10: plans[10]}, fund), root).read_text(encoding="utf-8")
    assert "- JM-22 値動きの静かな株: 点検で、組を作れなかった" in text and T.left(root) == [22]


def test_a_number_whose_data_is_not_there_waits_with_its_own_reason(parts, root, monkeypatch):
    found = K.Found(absent={26: "使うデータ（信用の残り）を、まだ取っていない"})
    found.stop((26,), "ほかの止める理由")
    go(monkeypatch, (10, 26))
    text = compute(parts, root, found).read_text(encoding="utf-8")
    assert "- JM-26 信用買いの残りが少ない株: 使うデータ（信用の残り）を、まだ取っていない\n" in text and T.left(root) == [26]


def switch(ticker: str = A.FUND) -> W.Switch:
    """2 週ごとに、持つ・待つを替える形。"""
    starts = np.arange(0, len(INDEX), 5)
    return W.Switch(ticker, np.repeat(np.arange(len(starts)) // 2 % 2 == 0, 5)[:len(INDEX)], starts, 40)


def test_a_form_that_holds_a_fund_is_computed_with_the_others(parts, root, monkeypatch):
    r, plans, funds = parts
    go(monkeypatch, (22, 29))
    text = compute((r, plans | {29: switch()}, funds), root).read_text(encoding="utf-8")
    mark = json.loads((root / T.MARKER).read_text(encoding="utf-8"))["29"]
    got = T.saved(mark)
    changes = got["turn"].sum()
    assert mark["trial"] == 118 and got["rand"].shape == (300, len(got["net"])) and changes > 100 and f"- JM-29: 持つと待つを入れ替えた回数 {changes:.0f}" in text


def test_a_fund_that_is_not_there_stops_before_anything_is_computed(parts, root, monkeypatch):
    r, plans, funds = parts
    go(monkeypatch, (22, 37))
    for have, words in ((funds, "1321.T"), ({}, "1306.T・1321.T")):
        with pytest.raises(J.Stop, match=f"投資信託の日足が無い（{words}）"):
            compute((r, plans | {37: switch(A.NIKKEI)}, have), root)
    assert not (root / T.MARKER).exists() and not (root.parent / "out").exists()
    go(monkeypatch, (22,))
    compute((r, plans | {37: switch(A.NIKKEI)}, funds), root)                          # 今は計算しない番号の投資信託は、無くてもよい
    assert T.left(root) == []


@pytest.mark.parametrize(("numbers", "tickers"), [((22,), ["1306.T"]), ((22, 37), ["1306.T", "1321.T"])])
def test_the_funds_are_fetched_before_the_check_only_when_computing(parts, root, monkeypatch, numbers, tickers):
    r, asked, seen = parts[0], [], []
    go(monkeypatch, numbers)
    monkeypatch.setattr(T, "record", lambda *a: [])
    monkeypatch.setattr(A, "prepare", lambda *a, **k: replace(r, root=root, funds={}))
    monkeypatch.setattr(A, "fund", lambda root, index, ticker: asked.append(ticker) or ticker)
    monkeypatch.setattr(K, "check", lambda r, log=None: seen.append(list(r.funds)) or (K.Found(), {}))
    T.look(root, None)
    assert not asked and seen == [[]]
    T.look(root, None, fetch=True)
    assert asked == tickers and seen[1] == tickers


def test_the_learning_test_is_compared_with_the_mixed_test_of_an_earlier_run(parts, root, monkeypatch):
    r, plans, fund = parts
    go(monkeypatch, (38,))
    compute(parts, root)
    monkeypatch.setattr(T.learn, "jm39", lambda w, log: replace(plans[38], groups=plans[38].groups[10:]))
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (39,), before=117))
    kept = json.loads((root / T.MARKER).read_text(encoding="utf-8"))["38"]["file"]
    Path(kept).rename(f"{kept}.moved")
    assert "added_38.npz" in T.refuse(root)                                           # 38 の月ごとの数字が無ければ、始める前に止まる
    Path(f"{kept}.moved").rename(kept)
    text = compute((r, {39: plans[38]}, fund), root, made="20270112-2100").read_text(encoding="utf-8")
    assert "- JM-39: JM-38 との差（同じ月だけ）: " in text


def test_the_series_of_the_earlier_run_must_still_be_there(parts, root, monkeypatch):
    go(monkeypatch, (10,))
    compute(parts, root)
    mark = json.loads((root / T.MARKER).read_text(encoding="utf-8"))["10"]
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (22,), before=117, last=True))
    assert T.refuse(root) is None
    Path(mark["file"]).unlink()                                                       # 前の回の、月ごとの数字を消してしまった
    assert "added_10.npz" in T.refuse(root)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (22,), before=117))
    assert T.refuse(root) is None                                                     # まとめを出さない回なら、要らない


def test_the_passes_of_the_earlier_run_are_read_again_in_the_last_run(parts, root, monkeypatch):
    go(monkeypatch, (10,))
    compute(parts, root)
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    marks["10"]["verdict"] = Q.GOOD
    (root / T.MARKER).write_text(json.dumps(marks), encoding="utf-8")
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (22,), before=117, last=True))
    text = compute(parts, root, made="20270112-2100").read_text(encoding="utf-8")
    part = text.split("### 1.4")[1].split("## 2.")[0]
    assert "JM-10" in part and marks["10"]["report"] in part and "次の段を勧めない" in part and "通ったのが 1〜2 種類だけ" in part   # 通ったのは 1 種類で、t 値も低い
    assert "まぐれと見分けられない" in text.split("### 1.3")[1].split("### 1.4")[0]


def test_the_last_run_adds_the_chance_table_over_every_number(parts, root, monkeypatch):
    go(monkeypatch, (10, 16, 21, 22))
    compute(parts, root)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (34, 38), before=119, last=True))
    text = compute(parts, root, made="20270112-2100").read_text(encoding="utf-8")
    part = text.split("### 1.3")[1].split("### 1.4")[0]
    assert "10,000 回" in part and "はじめからのおすすめ 8 個" in part and "種類" in part
    assert any(w in part for w in ("使えるものは見つからなかった", "まぐれと見分けられない", "まぐれだけでは起きにくい"))
    assert "数えた番号: 10・16・22・34・38" in part                                    # 前の回の分も、一緒に数える。数の足りない 21 は入れない
