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
from cfdbot.added import report as P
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


def last(monkeypatch, numbers, before: int, **kw) -> None:
    """「これで全部」の合図。計算しない番号は、どれも「計算できないと決めた番号」に書く。"""
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", numbers, before=before, last=True, **{"without": tuple(n for n in Q.NAMES if n not in numbers)} | kw))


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
    go(monkeypatch, (*NUMBERS, 7))                                                    # 道具には結果があるのに、印に無い ＝ 印のファイルが消えたか、古い
    assert "印に無い番号がある: 10（" in T.refuse(tmp_path)
    monkeypatch.setattr(T, "RESULT", {})
    (tmp_path / T.MARKER).write_text("{こわれた", encoding="utf-8")
    assert "読めない" in T.refuse(tmp_path)                                           # 印がこわれていたら、済んだ番号が分からないので、動かさない


def test_a_wrong_order_or_an_unknown_number_is_refused(root, monkeypatch):
    go(monkeypatch, (10, 25))
    assert "25" in T.refuse(root)
    go(monkeypatch, (10, 40))
    assert "40 は、いちばん最後" in T.refuse(root)
    go(monkeypatch, (10, 10))
    assert "2 回" in T.refuse(root)
    monkeypatch.setattr(T, "GO", T.Go("すぐ", (10,), before=116))
    assert "日付" in T.refuse(root)


def test_the_last_signal_must_say_what_happens_to_every_number(root, monkeypatch):
    done = {n: {"trial": 117 + i} for i, n in enumerate(sorted(Q.NAMES)[:30])}
    (root / T.MARKER).write_text(json.dumps(done), encoding="utf-8")
    rest = sorted(Q.NAMES)[30:]
    last(monkeypatch, (39, 40), 146, without=())
    assert f"どうするかの書いていない番号がある: {'・'.join(str(n) for n in rest if n < 39)}（" in T.refuse(root)
    last(monkeypatch, (39, 40), 146, without=tuple(n for n in rest if n < 39))
    assert T.refuse(root) is None
    monkeypatch.setattr(T, "RESULT", {rest[0]: "2027-01-10 使えない"})
    last(monkeypatch, (39, 40), 146, without=tuple(n for n in rest[1:] if n < 39))
    assert f"印に無い番号がある: {rest[0]}（" in T.refuse(root)                         # 月ごとの数字が無いまま、束ねる 40 とまとめを作らない
    (root / T.MARKER).write_text(json.dumps(done | {rest[0]: {"trial": 146}}), encoding="utf-8")
    assert T.refuse(root) is None
    last(monkeypatch, (rest[1], 39, 40), 146, without=tuple(rest[1:-2]))
    assert f"計算する番号と、計算できないと決めた番号の、両方に書いてある: {rest[1]}" in T.refuse(root)


def test_the_first_trial_number_follows_the_six_tests_and_ends_where_the_line_was_drawn(root, monkeypatch):
    six = lambda before, done: (root / recheck.MARKER).write_text(json.dumps({"before": before, "done": done}), encoding="utf-8")
    six(110, ["S-E1", "S-F1", "S-J7", "S-M2b", "S-C3", "S-E1s"])
    go(monkeypatch)                                                                   # 116 ＋ 39 個 ＝ 155（参考の線 2.681 を引いた数）
    assert T.refuse(root) is None
    monkeypatch.setattr(T, "GO", replace(T.GO, before=115))                           # 登録済みの 6 つが、116 まで使った
    assert "もう使った通し番号（116）より小さい" in T.refuse(root)
    six(109, ["S-E1", "S-F1"])
    assert T.refuse(root) is None                                                     # 前の検証が計算されずに、番号が若くなっても（154 で終わる）、線は下げない
    monkeypatch.setattr(T, "GO", replace(T.GO, before=117))
    assert "最後の番号が 156" in T.refuse(root) and "judge.py" in T.refuse(root)        # 線を引いた数を超えるなら、計算の前に、線を上げる
    monkeypatch.setattr(Q, "LAST", 156)
    assert T.refuse(root) is None
    monkeypatch.setattr(Q, "LAST", 155)
    (root / T.MARKER).write_text(json.dumps({"1": {"trial": 115}}), encoding="utf-8")  # 始めの回を計算した後は、線を動かさない
    assert T.refuse(root) is None
    (root / recheck.MARKER).write_text("{こわれた", encoding="utf-8")
    assert "登録済みの 6 つの印" in T.refuse(root) and "読めない" in T.refuse(root)


def test_the_reference_line_is_the_one_of_the_last_planned_number():
    from cfdbot.stats import expected_max_z
    assert round(expected_max_z(Q.LAST), 3) == Q.LINE and len(Q.NAMES) == 39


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
        lost = {"ref_paid"} | ({"ref_index", "ref_last"} if n == 34 else set())       # 後で束ねるときに要る、参考の列の、月ごとの数字も残す
        assert set(got) == {"months", "gross", "turn", "net", "rand", *(f"ref_{k}" for k in T.X.KEYS.values())} - lost
        table = {x.split("|")[1].strip(): x.split("|") for x in text.split("## 2.")[1].splitlines() if x.startswith("| ")}
        assert table[f"JM-{n}"][table["番号"].index(f" {A.VARIANTS['plain']} ")].strip() == P.cell(T.X.stat(n, pd.Series(got["ref_plain"], index=pd.PeriodIndex.from_ordinals(got["months"], freq="M"))))
    assert marks["21"]["file"] is None and marks["21"]["verdict"] == Q.SHORT
    assert "## 1. 判定" in text and "お金は入れない" in text and "4〜5 割" in text and "全部の計算が済んだ後" in text
    assert "`docs/review.md` に書く試した数: **121**（計算の前の 116 ＋ 計算した 5 個。計算しなかった番号・数の足りない番号は、数えない）" in text.split("## 1.")[0]
    assert "### 1.4" not in text                                                      # 前の回が無い・まとめを出さない回
    with pytest.raises(J.Stop, match="もう 1 回計算した"):
        compute(parts, root, made="20270111-2100")
    assert not (root.parent / "out" / "20270111-2100").exists()


def test_a_number_with_too_few_months_shows_no_result_at_all(parts, root, monkeypatch):
    go(monkeypatch, (21, 22))
    text = compute(parts, root).read_text(encoding="utf-8")
    rows = [x for x in text.splitlines() if x.startswith("| JM-21")]
    assert "試した数: **117**（計算の前の 116 ＋ 計算した 1 個" in text
    assert len(rows) == 1 and Q.SHORT in rows[0] and "%" not in rows[0].replace("（1 年）", "") and "JM-21" not in text.split("## 2.")[1].split("## 5.")[0]


def test_a_stopped_number_waits_and_is_not_marked(parts, root, monkeypatch):
    found = K.Found()
    found.stop((16, 22), "作った止める理由")
    go(monkeypatch, (10, 16, 22), seen={"作った止める理由": (22,)})
    text = compute(parts, root, found).read_text(encoding="utf-8")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert set(marks) == {"10", "22"} and "JM-16" in text.split("### 1.2")[1].split("###")[0] and "作った止める理由" in text
    assert T.left(root) == [16]                                                       # 後で、合図を書き直せば、計算できる
    go(monkeypatch, (16,), seen={"作った止める理由": (16,)})
    monkeypatch.setattr(T, "GO", replace(T.GO, before=118))
    compute(parts, root, found, made="20270112-2100")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert set(marks) == {"10", "16", "22"} and marks["16"]["trial"] == 119 and marks["10"]["trial"] == 117


def test_a_warning_that_came_after_the_signal_makes_the_number_wait_again(parts, root, monkeypatch):
    found = K.Found()
    found.stop((16, 22), "指令役が見た理由")
    found.stop((16,), "その後に出た理由")
    go(monkeypatch, (10, 16, 22), seen={"指令役が見た": (16, 22), "": (16,)})              # ⚠ の始めの言葉 → 進めてよい番号（空の言葉は、数えない）
    text = compute(parts, root, found).read_text(encoding="utf-8")
    assert T.left(root) == [16] and "- JM-16 優待・配当の権利の日の前に持つ: 指令役が見た理由／その後に出た理由" in text.split("### 1.2")[1]


def test_words_of_the_commander_that_stop_before_the_years_never_count_as_seen(monkeypatch):
    why = "見くらべられない年がある: 2008・2009・2010（もう取ってある）"
    count = "組が 1 つも無い年がある（1／8）"
    for word, new in (("見くらべられない年がある", True), ("見くらべられない年がある:", True), ("見くらべられない年がある: ", True), ("見くらべられない年がある: 2008", True),
                      ("見くらべられない年がある: 2008・2009・2010", False), (why, False), (count[:-5], True), (count[:-4], True), (count, False)):
        go(monkeypatch, (1,), seen={word: (1,)})
        found, text = K.Found(), count if word[0] == "組" else why
        found.stop((1,), text)
        assert T.unseen(found, 1) == [text] * new, word                                 # 短く切ったことばを通すと、後から増えた年まで、黙って通してしまう


def test_a_year_added_after_the_commander_looked_is_a_new_warning(monkeypatch):
    seen = "見くらべられない年がある: 2008・2009・2010"
    go(monkeypatch, (1,), seen={seen: (1,), "合う割合が届かない年がある: 2016 93": (1,)})
    for why, new in ((f"{seen}（もう取ってある）", False), (seen, False), (f"{seen}・2016（もう取ってある）", True), (f"{seen[:-1]}1（もう取ってある）", True),
                     ("合う割合が届かない年がある: 2016 93%", False), ("合う割合が届かない年がある: 2016 93.2%", True), ("合う割合が届かない年がある: 2016 930%", True)):
        found = K.Found()
        found.stop((1,), why)
        assert T.unseen(found, 1) == [why] * new, why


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


def test_the_learning_test_waits_until_the_mixed_test_can_be_compared(parts, root, monkeypatch):
    r, plans, fund = parts
    monkeypatch.setattr(T.learn, "jm39", lambda w, log: replace(plans[38], groups=plans[38].groups[10:]))
    both, found = (r, {10: plans[10], 38: plans[38], 39: plans[38]}, fund), K.Found()
    go(monkeypatch, (10, 39))                                                         # 38 が、まだ計算されていない・この回にも無い
    text = compute(both, root).read_text(encoding="utf-8")
    assert f"- JM-39 {Q.NAMES[39]}: くらべる相手の JM-38 が、まだ計算できていない\n" in text and T.left(root) == [39]
    found.stop((38,), "作った止める理由")
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (38, 39), before=117))
    with pytest.raises(J.Stop, match="どれも、止める線に当たっている"):                   # 38 が止まれば、39 も待つ
        compute(both, root, found, made="20270112-2100")
    monkeypatch.setattr(T, "GO", T.Go("2027-01-12", (39,), before=117, without=(38,)))      # 38 は計算できないと決めたなら、くらべずに計算する
    text = compute(both, root, found, made="20270113-2100").read_text(encoding="utf-8")
    assert "| JM-39 " in text and "- JM-39: JM-38 との差" not in text and "計算できないと決めた番号（理由は docs/jquants_added.md 11 章）: 38\n" in text
    (root / T.MARKER).unlink()
    go(monkeypatch, (38, 39))                                                         # 同じ回なら、番号の順に計算するので、くらべられる
    assert "- JM-39: JM-38 との差（同じ月だけ）: " in compute(both, root, made="20270114-2100").read_text(encoding="utf-8")


def test_the_series_of_the_earlier_run_must_still_be_there(parts, root, monkeypatch):
    go(monkeypatch, (10,))
    compute(parts, root)
    mark = json.loads((root / T.MARKER).read_text(encoding="utf-8"))["10"]
    last(monkeypatch, (22,), 117)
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
    last(monkeypatch, (22,), 117)
    text = compute(parts, root, made="20270112-2100").read_text(encoding="utf-8")
    part = text.split("### 1.4")[1].split("## 2.")[0]
    assert "JM-10" in part and marks["10"]["report"] in part and "次の段を勧めない" in part and "通ったのが 1〜2 種類だけ" in part   # 通ったのは 1 種類で、t 値も低い
    assert "まぐれと見分けられない" in text.split("### 1.3")[1].split("### 1.4")[0]


def test_the_last_run_adds_the_chance_table_over_every_number(parts, root, monkeypatch):
    go(monkeypatch, (10, 16, 21, 22))
    compute(parts, root)
    last(monkeypatch, (34, 38), 119)
    text = compute(parts, root, made="20270112-2100").read_text(encoding="utf-8")
    part = text.split("### 1.3")[1].split("### 1.4")[0]
    assert "10,000 回" in part and "はじめからのおすすめ 8 個" in part and "種類" in part
    assert any(w in part for w in ("使えるものは見つからなかった", "まぐれと見分けられない", "まぐれだけでは起きにくい"))
    assert "数えた番号: 10・16・22・34・38" in part                                    # 前の回の分も、一緒に数える。数の足りない 21 は入れない


# --------------------------------------------------------------------------- 束ねる 40（いちばん最後）
def test_the_bundle_comes_last_and_uses_the_numbers_of_every_run(parts, root, monkeypatch):
    go(monkeypatch, (10, 16))
    compute(parts, root)
    last(monkeypatch, (22, 38, 40), 118)
    text = compute(parts, root, made="20270112-2100").read_text(encoding="utf-8")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert [marks[n]["trial"] for n in ("10", "16", "22", "38", "40")] == [117, 118, 119, 120, 121] and T.left(root) == []
    each = pd.DataFrame({n: T.series(n, marks[str(n)]) for n in (10, 16, 38)}).dropna()
    got = T.series(40, marks["40"])
    assert np.allclose(got, each.mean(axis=1)) and got.index.equals(each.index)       # 同じ種類のものが 1 つずつなので、ただの平均
    assert "| JM-40 " in text and "- JM-40: 束ねた番号: 38／10／16（" in text and "数えた番号: 10・16・22・38・40" in text
    assert text.index("| JM-38 ") < text.index("| JM-40 ")


def test_the_bundle_can_be_computed_alone(parts, root, monkeypatch):
    go(monkeypatch, (10, 16))
    compute(parts, root)
    last(monkeypatch, (40,), 118)
    r, _, funds = parts
    text = compute((r, {}, funds), root, made="20270112-2100").read_text(encoding="utf-8")
    assert json.loads((root / T.MARKER).read_text(encoding="utf-8"))["40"]["trial"] == 119 and "- JM-40: 束ねた番号: 10／16（" in text


def test_the_bundle_waits_while_any_other_number_is_stopped(parts, root, monkeypatch):
    found = K.Found()
    found.stop((16, 22), "作った止める理由")
    last(monkeypatch, (10, 16, 22, 38, 40), 116)
    text = compute(parts, root, found).read_text(encoding="utf-8")
    marks = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert set(marks) == {"10", "38"} and T.left(root) == [16, 22, 40]
    assert f"- JM-40 {Q.NAMES[40]}: ほかの番号（16・22）が、まだ計算できていない\n" in text.split("### 1.2")[1]
    assert "全部の計算が済んだ後に、まとめて出す" in text and "数えた番号" not in text       # 待っている番号があれば、まとめも、次の回
    last(monkeypatch, (22, 40), 118, seen={"作った止める理由": (22,)})                   # 16 は、計算できないと決めた
    assert "数えた番号: 10・22・38・40" in compute(parts, root, found, made="20270113-2100").read_text(encoding="utf-8")
    assert set(json.loads((root / T.MARKER).read_text(encoding="utf-8"))) == {"10", "22", "38", "40"}


def test_the_bundle_itself_can_be_stopped_by_the_check(parts, root, monkeypatch):
    go(monkeypatch, (10, 16))
    compute(parts, root)
    found = K.Found()
    found.stop((40,), "配当の金額が合わない")
    last(monkeypatch, (40,), 118)
    with pytest.raises(J.Stop, match="どれも、止める線に当たっている.*配当の金額が合わない"):
        compute(parts, root, found, made="20270112-2100")
    assert "計算は" not in T.next_step(found, root, Path("x"))
    last(monkeypatch, (40,), 118, seen={"配当の金額が合わない": (40,)})
    assert "計算は ./cfd jquants added --trading-days data/jquants_days.csv（1 回だけ）" in T.next_step(found, root, Path("x"))
    compute(parts, root, found, made="20270112-2100")
    assert "40" in json.loads((root / T.MARKER).read_text(encoding="utf-8"))


def test_a_bundle_of_one_group_is_not_made_and_not_asked_again(parts, root, monkeypatch):
    last(monkeypatch, (22, 38, 40), 116)
    text = compute(parts, root).read_text(encoding="utf-8")
    mark = json.loads((root / T.MARKER).read_text(encoding="utf-8"))["40"]
    assert mark["trial"] is None and mark["file"] is None and "作らない" in mark["verdict"] and T.left(root) == []
    assert f"- JM-40 {Q.NAMES[40]}: 残ったまとまりが 2 つに満たないので、作らない\n" in text.split("### 1.2")[1] and "| JM-40 " not in text


def test_the_quiet_form_joins_the_cheap_ones_when_they_overlap(parts, root, monkeypatch):
    r, plans, funds = parts
    for share, words in ((0.62, "20・38／10（"), (0.5, "38／10／20（")):
        monkeypatch.setattr(T.K, "joins", lambda p, share=share: share)
        last(monkeypatch, (10, 20, 38, 40), 116)
        text = compute((r, {**plans, 20: plans[22]}, funds), root, made=f"20270112-2{share * 100:.0f}").read_text(encoding="utf-8")
        assert f"- JM-40: 束ねた番号: {words}" in text
        (root / T.MARKER).unlink()
    monkeypatch.setattr(T.K, "joins", lambda p: 0.62)                                  # 前の回に計算した 20 の重なりは、印から読む
    go(monkeypatch, (20,))
    compute((r, {20: plans[22]}, funds), root, made="20270113-2100")
    last(monkeypatch, (10, 38, 40), 117)
    assert "- JM-40: 束ねた番号: 20・38／10（" in compute(parts, root, made="20270114-2100").read_text(encoding="utf-8")
