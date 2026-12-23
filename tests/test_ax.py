"""論文の手法の計算（cfdbot/ax・scripts/arxiv_study.py）の入れ物。docs/arxiv_calc.md。作った部品だけで試す。"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from cfdbot import ax as A

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import arxiv_study as S  # noqa: E402


# --------------------------------------------------------------------------- 書き方
@pytest.mark.parametrize("x, want", [(0.0, "0%"), (0.004, "1% 未満"), (0.0051, "1%"), (0.1249, "12%"), (0.998, "99% より上"), (1.0, "100%")])
def test_shares_never_look_like_zero_or_all_when_they_are_not(x, want):
    assert A.pct(x) == want


def test_shares_can_show_one_more_digit():
    assert A.pct(0.1249, 1) == "12.5%"
    assert A.pct(0.0004, 1) == "0.1% 未満"


def test_minus_signs_are_the_same_everywhere():
    """文書と同じ「−」で書く。丸めて 0 になる数には、マイナスを付けない。"""
    assert A.pct(-0.011, 1) == "−1.1%" and A.pct(-1.5) == "−150%" and A.pct(-0.0001, 1) == "0.0%" and A.pct(-0.0) == "0%"


def test_a_table_is_markdown_with_a_rule_line():
    assert A.table(["線", "割合"], [["40%", "3%"], ["20%", "13%"]]) == ["| 線 | 割合 |", "|---|---|", "| 40% | 3% |", "| 20% | 13% |"]


def test_a_table_refuses_rows_of_a_different_width():
    with pytest.raises(ValueError):
        A.table(["線", "割合"], [["40%"]])


def test_random_streams_depend_only_on_the_name():
    a, b = A.rng("止める線").random(3), A.rng("止める線").random(3)
    assert np.array_equal(a, b)
    assert not np.array_equal(a, A.rng("ほかの項目").random(3))


# --------------------------------------------------------------------------- 並べて動かす
def part(number, item, compute, lines=lambda got: [f"値 {got['x']}"]):
    return A.Part(number, f"題 {item}", item, compute, lines)


def test_every_part_gets_a_heading_its_lines_and_its_numbers():
    text, numbers = S.gather([part("1", "AX-1", lambda: {"x": 1}), part("2", "AX-2", lambda: {"x": 2})], "7", ())
    assert text == ["### 7.1 題 AX-1（AX-1）", "", "値 1", "", "### 7.2 題 AX-2（AX-2）", "", "値 2", ""]
    assert numbers == {"AX-1": {"x": 1}, "AX-2": {"x": 2}}


def test_a_part_without_its_data_says_why_and_the_next_part_still_runs():
    def missing(data):
        raise A.NotReady("原油の限月ごとの値段が無い（./cfd carry --fetch）")
    text, numbers = S.gather([part("1", "AX-6", missing), part("2", "AX-7", lambda data: {"x": data})], "8", ("d",))
    assert "出せなかった: 原油の限月ごとの値段が無い（./cfd carry --fetch）" in text
    assert "値 d" in text and list(numbers) == ["AX-7"]


def test_a_part_that_breaks_is_named_and_the_next_part_still_runs():
    def broken(data):
        raise ZeroDivisionError("division by zero")
    text, numbers = S.gather([part("1", "AX-6", broken), part("2", "AX-7", lambda data: {"x": 7})], "8", ("d",))
    assert any(t.startswith("⚠ 途中で止まった: ZeroDivisionError") for t in text)
    assert "値 7" in text and list(numbers) == ["AX-7"]


def test_the_cloud_tables_must_not_hide_a_break():
    """クラウドの表は、文書の数字と乱数だけなので、止まったら、そのまま止まる。"""
    with pytest.raises(ZeroDivisionError):
        S.gather([part("1", "AX-1", lambda: 1 / 0)], "7", (), strict=True)


def test_numbers_are_saved_next_to_the_report(tmp_path):
    path = S.save(["### 7.1 題", "", "値 1"], {"AX-1": {"x": np.float64(0.5), "v": np.arange(2)}}, tmp_path, "calc", "2026-12-22 19:00")
    assert path.name == "calc.md" and "値 1" in path.read_text(encoding="utf-8")
    assert json.loads((path.parent / "calc.json").read_text(encoding="utf-8")) == {"AX-1": {"x": 0.5, "v": [0, 1]}}


# --------------------------------------------------------------------------- 1 つずつ選ぶ
SOME = [part("3.1", "AX-6", dict), part("3.2", "総点検 A2", dict), part("3.3", "総点検 A2 の続き", dict), part("4", "AX-7", dict)]


@pytest.mark.parametrize("only, want", [("", ["3.1", "3.2", "3.3", "4"]), ("AX-6", ["3.1"]), ("8.3.1,8.3.3", ["3.1", "3.3"]), (" 8.3.3 , AX-7 ", ["3.3", "4"]), ("8.4,8.4", ["4"])])
def test_tables_are_picked_by_item_or_by_their_number_in_the_report(only, want):
    assert [p.number for p in S.pick(SOME, only, "8")] == want


def test_an_unknown_name_is_told_with_the_ones_that_exist():
    with pytest.raises(ValueError, match=r"知らない番号: 7\.3\.1, AX-99（あるのは 8\.3\.1 AX-6・8\.3\.2 総点検 A2・"):
        S.pick(SOME, "8.3.1,7.3.1,AX-99", "8")


def test_the_tables_for_the_mac_can_be_asked_by_the_numbers_written_in_the_steps():
    """手順（CLAUDE.md・docs/arxiv_calc.md 6 章）に書いた番号が、道具の表と合っている。"""
    assert [p.item for p in S.pick(S.parts(S.MAC), "8.3.1,8.3.3", "8")] == ["AX-6", "総点検 A2 の続き"]
