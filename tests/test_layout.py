"""形式 S の回の入り方と数字の章の順（koten.plan.layout。2026-12-20 オーナー 質問2）。"""

from __future__ import annotations

import pytest

from koten.plan.layout import (
    LAYOUTS,
    LEGACY,
    LayoutError,
    choose_layout,
    choose_opening,
    has_question,
    layout_line,
    normalize_layout,
    order_chapters,
)


def rotate(n, *, question, saying=False):
    """前の結果を recent の頭に足しながら n 回選ぶ（選んだ順）。"""
    recent, out = [], []
    for _ in range(n):
        lay = choose_layout(recent, question=question, saying=saying)
        out.append(lay)
        recent.insert(0, lay)
    return out


def test_first_episode_keeps_the_current_form():
    assert choose_layout([], question=True) == {"opening": "numbers", "order": "past_first"}


def test_legacy_previous_counts_as_numbers_past_first():
    assert choose_layout([None], question=True) == {"opening": "scene", "order": "now_first"}


def test_twelve_episodes_never_repeat_the_last_opening_or_order():
    got = rotate(12, question=True)
    for a, b in zip(got, got[1:], strict=False):
        assert a["opening"] != b["opening"] and a["order"] != b["order"], (a, b)
    first = {(x["opening"], x["order"]) for x in got[:6]}
    # はじめの 6 回は、「名言から」のほかの 6 通り全部（重ならない）
    assert first == {lay for lay in LAYOUTS if lay[0] != "saying"}


def test_with_a_quotation_every_opening_comes_round():
    got = rotate(16, question=True, saying=True)
    for a, b in zip(got, got[1:], strict=False):
        assert a["opening"] != b["opening"] and a["order"] != b["order"], (a, b)
    assert got[1]["opening"] == "saying"  # 名言のある回は、2 回目に「名言から」が来る
    assert {(x["opening"], x["order"]) for x in got[:8]} == set(LAYOUTS)  # はじめの 8 回で 8 通り


def test_no_question_opening_without_a_question():
    got = rotate(12, question=False)
    assert all(x["opening"] != "question" for x in got)
    for a, b in zip(got, got[1:], strict=False):
        assert a["order"] != b["order"], (a, b)


def test_choose_opening_for_old_plans():
    assert choose_opening([None], question=True) == {"opening": "scene", "order": "past_first"}
    assert choose_opening([], question=True) == LEGACY  # ほかの回が無ければ今までの形
    # 直前と違い、使っていないもの → 使ったのが古いもの
    recent = [{"opening": "scene", "order": "now_first"}, None]
    assert choose_opening(recent, question=True)["opening"] == "question"
    assert choose_opening(recent, question=False)["opening"] == "numbers"
    # 名言の無い前の企画に書き足すので、「名言から」は選ばない
    used = [{"opening": o, "order": "past_first"} for o in ("question", "scene", "numbers")]
    assert choose_opening(used, question=True)["opening"] == "numbers"


def test_normalize_layout():
    assert normalize_layout(None) == LEGACY and normalize_layout(None) is not LEGACY
    good = {"opening": "question", "order": "now_first"}
    assert normalize_layout(good) == good and normalize_layout(good) is not good
    for bad in ({"opening": "story"}, {"opening": "story", "order": "past_first"}, "scene", []):
        with pytest.raises(LayoutError):
            normalize_layout(bad)


def test_layout_line():
    assert (
        layout_line({"opening": "scene", "order": "now_first"})
        == "入り方：人の一場面から／数字の順：今を見てから昔と比べる"
    )


def test_has_question():
    assert has_question({"thesis": {"target_id": "t_after", "question_first": "問い"}})
    assert not has_question({"thesis": {"target_id": "t_after"}})
    assert not has_question({})


def test_order_chapters_swaps_only_the_two_stats_chapters():
    specs = [{"role": r} for r in ("opening", "stats_past", "stats_now", "study", "ending")]
    assert order_chapters(specs, "past_first") == specs
    assert [c["role"] for c in order_chapters(specs, "now_first")] == [
        "opening",
        "stats_now",
        "stats_past",
        "study",
        "ending",
    ]
    assert [c["role"] for c in specs][1] == "stats_past"  # 元の並びは変えない
