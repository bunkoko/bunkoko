"""計算の通しの予行（値段の動きは、でたらめな数）の試験。作った市場だけを使う。長さは、無料の試しと同じ 1 年 9 か月。"""

from __future__ import annotations

import re
import tempfile
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import recheck
from cfdbot.added import checks as K
from cfdbot.added import drill as T
from cfdbot.added import learn as L
from cfdbot.added import measure as X
from cfdbot.added import study
from tests import added_market as M

INDEX = pd.bdate_range("2024-12-16", "2026-09-24")


@pytest.fixture(scope="module")
def trial():
    r = M.ready_of(**M.lively(INDEX, n=260, seed=5))
    return r, *K.check(r)


class Flat:
    """学び方の替え玉（この試験は、機械に学ばせる部品の無い所でも動かす。本物は test_added_learn.py が試す）。"""

    def predict(self, x):
        return x.sum(axis=1)


@pytest.fixture(autouse=True)
def learned(monkeypatch):
    seen = []
    monkeypatch.setattr(L, "fit", lambda x, y: seen.append((x, y)) or [Flat(), Flat()])
    return seen


def drill(r, plans, log=None) -> K.Found:
    found = K.Found()
    T.run(r, found, plans, log=log)
    return found


def spy(monkeypatch) -> list:
    """本物の計算（measure）に渡された材料と、その答えを控える。"""
    seen, real = [], X.measure

    def measure(r, plans, *a, **k):
        seen.append((r, real(r, plans, *a, **k)))
        return seen[-1][1]
    monkeypatch.setattr(X, "measure", measure)
    return seen


# --------------------------------------------------------------------------- 最後まで動く・何も残さない
def test_every_number_runs_to_the_end_and_nothing_is_left_behind(trial, tmp_path, monkeypatch):
    r, _, plans = trial
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    prices, made = r.w.prices, (len(r.w._made), len(r.w._line), len(r.w._spread))
    found = drill(r, plans)
    line, used = found.lines
    assert found.stops == [] and line.startswith("- 計算の通しの予行") and "でたらめな数" in line
    most, whole = map(float, re.fullmatch(r"- ここまでで、いちばん多く使ったメモリ: ([\d.]+) GB（この機械のメモリは ([\d.]+) GB）", used).groups())
    assert 0.05 < most < whole < 5000
    ran, short = line.split("最後まで動いた番号: ")[1].split("。")[0].split("・"), line.split("途中まで動かした番号: ")[1].split("・")
    assert {int(n) for n in ran + short} == {*plans, 40} and {"1", "22", "34", "38", "39", "40"} <= set(ran) and "21" in short
    assert "%" not in line and "t 値" not in line and "使えそう" not in line                 # 成績も、判定の言葉も、出さない
    assert not list(tmp_path.iterdir())                                                     # 書いたファイルは、その場で捨てる
    assert r.w.prices is prices and (len(r.w._made), len(r.w._line), len(r.w._spread)) == made     # 本物の材料には、さわらない
    copy = T.fake(r).w
    assert all(getattr(copy, k) is not getattr(r.w, k) for k in ("_made", "_line", "_spread"))     # 覚え書きも、写しに書く


def test_the_real_moves_never_reach_the_numbers(trial, monkeypatch, learned):
    """本物の値動きだけを変えても、予行の中の数字は 1 つも変わらない。"""
    r, _, plans = trial
    use, seen = {n: plans[n] for n in (1, 10, 23, 34, 39)}, spy(monkeypatch)
    noise = np.exp(np.random.default_rng(1).normal(0, 0.3, r.w.close.shape))
    changed = replace(r, w=replace(r.w, prices=replace(r.w.prices, grow=r.w.prices.grow * 3 + 1)), adjusted=tuple(x * noise for x in r.adjusted))
    drill(r, use)
    drill(changed, use)
    (a, one), (b, two) = seen
    assert not np.allclose(a.w.prices.grow, r.w.prices.grow) and np.array_equal(a.w.prices.grow, b.w.prices.grow)
    for n in one:
        assert np.array_equal(one[n].result.gross, two[n].result.gross), n
        assert all((x is None and two[n].lines[k] is None) or x.equals(two[n].lines[k]) for k, x in one[n].lines.items()), n
    half = len(learned) // 2
    assert half and all(np.array_equal(x[1], y[1]) for x, y in zip(learned[:half], learned[half:], strict=True))      # 39 に学ばせる答えも、同じ


def test_the_lessons_of_39_are_made_up_too(trial, learned):
    r, _, plans = trial
    moved = replace(r, w=replace(r.w, open=r.w.open * 2.0, close=np.where(np.arange(len(INDEX))[:, None] % 2, r.w.close, r.w.close * 1.1)))
    drill(r, {39: plans[39]})
    drill(moved, {39: plans[39]})
    (_, y), (_, z) = learned
    assert len(y) and np.array_equal(y, z)


# --------------------------------------------------------------------------- 止まったとき
def test_a_number_that_breaks_is_told_with_the_place_and_the_others_still_run(trial, monkeypatch):
    r, _, plans = trial
    real = X._more

    def more(w, got, others):
        if got.number == 22:
            raise KeyError("13010 の 2026-09-24")
        return real(w, got, others)
    monkeypatch.setattr(X, "_more", more)
    found = drill(r, {n: plans[n] for n in (10, 16, 22, 38)})
    ((numbers, why),) = found.stops
    assert numbers == (22,) and why.startswith("JM-22: 計算の通しの予行が、途中で止まった: KeyError") and "test_added_drill.py:" in why
    assert "13010" not in why and "2026" not in why                                         # 会社の番号や日付は、出さない（数字は 0 に替える）
    assert "最後まで動いた番号: 10・16・38・40" in found.lines[0]


def test_a_break_in_the_bundle_is_told_as_40(trial, monkeypatch):
    r, _, plans = trial
    monkeypatch.setattr(study.U, "make", lambda *a, **k: (_ for _ in ()).throw(ValueError("形が合わない")))
    found = drill(r, {n: plans[n] for n in (10, 16)})
    ((numbers, why),) = found.stops
    assert numbers == (40,) and "束ねる 40 か、まとめ" in why and "ValueError: 形が合わない" in why
    assert "最後まで動いた番号: 10・16。" in found.lines[0] + "。"


def test_a_break_in_the_summary_does_not_blame_the_numbers(trial, monkeypatch):
    r, _, plans = trial
    monkeypatch.setattr(study, "summary", lambda done: (_ for _ in ()).throw(ZeroDivisionError("割れない")))
    found = drill(r, {n: plans[n] for n in (10, 16)})
    assert [numbers for numbers, _ in found.stops] == [(40,)] and "最後まで動いた番号: 10・16" in found.lines[0]


def test_a_number_with_no_group_and_no_number_at_all(trial):
    r, _, plans = trial
    found = drill(r, {})
    assert found.stops == [] and "動かせる番号が無い" in found.lines[0]
    found = drill(r, {10: plans[10], 16: K.Plan(plans[16].form)})
    assert found.stops == [] and "途中まで動かした番号: 16" in found.lines[0]


def test_39_waits_until_there_is_something_to_learn(trial):
    r, _, plans = trial
    assert L.start(r.w, plans[39]) == "2026-01"                                             # 2024-12 から始まるので、学べる最初の 1 月は 2026 年
    none = replace(plans[39], rows=[(s, a, 0, c) for s, a, _, c in plans[39].rows])
    assert L.start(r.w, none) is None
    found = drill(r, {10: plans[10], 39: none})
    assert found.stops == [] and "39 は、学ぶ月が無いので、動かしていない" in found.lines[0]


def test_a_break_before_the_first_number_does_not_stop_the_check(trial, monkeypatch):
    r, _, plans = trial
    monkeypatch.setattr(T, "fake", lambda r: (_ for _ in ()).throw(MemoryError("足りない")))
    found = drill(r, {n: plans[n] for n in (10, 16)})
    ((numbers, why),) = found.stops
    assert numbers == (10, 16, 40) and "用意が、途中で止まった: MemoryError: 足りない" in why and [x for x in found.lines if "メモリ" not in x] == []


def test_the_memory_line_never_loses_the_check(monkeypatch):
    real = T.os.sysconf
    monkeypatch.setattr(T.os, "sysconf", lambda name: (_ for _ in ()).throw(ValueError("unrecognized configuration name")) if name == "SC_PHYS_PAGES" else real(name))
    assert re.fullmatch(r"[\d.]+ GB（この機械のメモリは 不明）", T.memory())


def test_the_numbers_whose_data_is_not_there_yet_are_named(trial):
    r, _, plans = trial
    found = K.Found(absent={26: "まだ取っていない", 4: "まだ取っていない"})
    T.run(r, found, {10: plans[10]})
    assert found.stops == [] and found.lines[0].endswith("。データがまだ無いので、動かしていない番号: 4・26")
    assert "動かしていない番号" not in drill(r, {10: plans[10]}).lines[0]


def test_a_break_while_learning_is_told_as_39(trial, monkeypatch):
    r, _, plans = trial
    monkeypatch.setattr(L, "fit", lambda x, y: (_ for _ in ()).throw(ModuleNotFoundError("No module named 'sklearn'")))
    found = drill(r, {n: plans[n] for n in (10, 16, 39)})
    ((numbers, why),) = found.stops
    assert numbers == (39,) and "機械に学ばせる所" in why and "ModuleNotFoundError: No module named 'sklearn'（learn.py:" in why
    assert "最後まで動いた番号: 10・16・40" in found.lines[0]


# --------------------------------------------------------------------------- 決まりは変えない
def test_the_drill_does_not_touch_the_marks_or_the_real_line_of_months(trial, tmp_path, monkeypatch):
    r, _, plans = trial
    (tmp_path / recheck.MARKER).write_text("{}", encoding="utf-8")
    drill(replace(r, root=tmp_path), {n: plans[n] for n in (10, 16)})
    assert [f.name for f in tmp_path.iterdir()] == [recheck.MARKER] and study.GO is None
    assert X.judged(10, X.B.run(r.w.prices, plans[10].groups, plans[10].form, seed=1))["verdict"] == X.Q.SHORT      # 本物の判定は、今までどおり 60 か月
