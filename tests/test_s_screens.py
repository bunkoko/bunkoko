"""段3-3：形式 S の画面の文字（章の screen の層）から作るカード（ブラウザは要らない）。"""

from __future__ import annotations

import pytest

from koten.media.s_screens import s_card_specs
from koten.script.placeholders import UnresolvedPlaceholder
from tests.test_placeholders_s import _targets_by_tier, auto_facts  # noqa: F401
from tests.test_produce_s import s_env, s_produce  # noqa: F401


@pytest.fixture
def cards(s_produce):  # noqa: F811
    ep = s_produce.episode()
    return ep, {c.seg_id: c for c in s_card_specs(ep.script, ep.resolver)}


def test_one_compare_stat_is_a_line_chart(cards):
    ep, by = cards
    c = by["ch1-s2"]
    assert c.type == "line_chart"
    assert c.stat["label"] == ep.resolver.resolve("{{stat_name:s_long@2025}}")
    assert "{{" not in c.stat["label"]


def test_one_point_stat_is_a_chart(cards):
    _, by = cards
    assert by["ch2-s2"].type == "chart"


def test_two_stats_in_one_paragraph_show_both(cards):
    ep, by = cards
    c = by["ch2-s3"]
    assert c.type == "screen_card"
    stats = [x for x in c.lines if x["kind"] == "stat"]
    assert len(stats) == 2
    for x, key in zip(stats, ("s_week@2025", "s_over@2025"), strict=True):
        assert ep.resolver.resolve(f"{{{{stat_value:{key}}}}}") in x["text"]
    assert c.lines[-1]["kind"] == "source"


def test_finding_screen(cards):
    ep, by = cards
    c = by["ch3-s2"]
    assert c.type == "screen_card"
    assert [x["kind"] for x in c.lines] == ["finding"] * 3
    assert c.lines[0]["text"].endswith("の研究")
    assert c.lines[1]["text"] == ep.resolver.resolve("{{finding_pop_point:FN-s-study1}}")
    assert c.lines[2]["text"] == ep.resolver.resolve("{{finding_limits_point:FN-s-study1}}")


def test_senjin_and_thesis_screens(cards):
    _, by = cards
    assert [x["kind"] for x in by["ch4-s5"].lines] == ["senjin", "senjin"]
    assert by["ch4-s4"].lines[0]["kind"] == "thesis"


def test_story_title_lines_without_a_quote_make_a_screen_card(cards):
    """物語の作品名・出典の行は、一節の段落に付けば引用カードの出典が同じものを出す。一節で
    ない段落に付いたときは文字のカードになる。"""
    ep, by = cards
    assert by["ch7-s3"].type == "quote_card"
    script = {
        "chapters": [
            {
                "segments": [{"seg_id": "x1", "kind": "narration", "text": "t", "visual": {}}],
                "screen": [
                    {"seg_id": "x1", "kind": "story", "text": "{{title:aozora:101#1/q1}}"},
                    {"seg_id": "x1", "kind": "source", "text": "出典：{{source:aozora:101#1/q1}}"},
                ],
            }
        ]
    }
    (c,) = s_card_specs(script, ep.resolver)
    assert c.type == "screen_card" and [x["kind"] for x in c.lines] == ["story", "source"]


def test_transition_is_a_title_card(cards):
    _, by = cards
    assert by["ch1-s1"].type == "title_card" and by["ch1-s1"].title


def test_quote_card_note_has_fact(s_produce):  # noqa: F811
    ep = s_produce.episode()
    quote = next(
        seg
        for ch in ep.script["chapters"]
        for seg in ch["segments"]
        if (seg.get("visual") or {}).get("type") == "quote_card"
    )
    ch = next(c for c in ep.script["chapters"] if quote in c["segments"])
    ep.resolver.facts = auto_facts()
    fact_id = "A-p000011-lifespan"
    ch["screen"] = [
        *ch.get("screen", []),
        {"seg_id": quote["seg_id"], "kind": "fact", "text": f"{{{{fact:{fact_id}}}}}"},
        {"seg_id": quote["seg_id"], "kind": "fact", "text": f"{{{{fact:{fact_id}}}}}"},
    ]
    by = {c.seg_id: c for c in s_card_specs(ep.script, ep.resolver)}
    c = by[quote["seg_id"]]
    assert c.type == "quote_card"
    assert c.note == "　".join([ep.resolver.resolve(f"{{{{fact:{fact_id}}}}}")] * 2)
    assert c.note and "{{" not in c.note


def test_plain_paragraph_has_no_card(cards):
    _, by = cards
    assert "ch1-s4" not in by and "ch0-s2" not in by


def test_no_marks_left(cards):
    _, by = cards
    assert by
    for c in by.values():
        texts = [c.title, c.text, c.source, c.label, c.note, *(x["text"] for x in c.lines)]
        texts += [str(v) for v in (c.stat or {}).values()]
        assert not any("{{" in t for t in texts), c.seg_id


def _script(segments, screen, kind="narration"):
    return {
        "chapters": [
            {
                "segments": [
                    {"seg_id": s, "kind": kind, "text": "t", "visual": {}} for s in segments
                ],
                "screen": screen,
            }
        ]
    }


def test_compare_without_matching_answer_is_an_error(cards):
    ep, _ = cards
    text = (
        "{{stat_name:s_long@2025}}　{{stat_value:s_long@2018}}（x）"
        "→ {{stat_value:s_leave@2025}}（y）"
    )
    script = _script(["x1"], [{"seg_id": "x1", "kind": "stat", "text": text}])
    with pytest.raises(UnresolvedPlaceholder):
        s_card_specs(script, ep.resolver)
    one_end = "{{stat_name:s_long@2025}}　{{stat_value:s_long@2018}}（x）→ 数"
    script = _script(["x1"], [{"seg_id": "x1", "kind": "stat", "text": one_end}])
    with pytest.raises(UnresolvedPlaceholder):
        s_card_specs(script, ep.resolver)


def test_stat_line_without_name_is_an_error(cards):
    ep, _ = cards
    from koten.media.s_screens import _stat_answer

    with pytest.raises(UnresolvedPlaceholder):
        _stat_answer("注の文", ep.resolver)


def test_unused_screen_items_warn_without_stopping(cards):
    ep, _ = cards
    script = _script(
        ["x1"],
        [{"seg_id": "nowhere", "kind": "finding", "text": "{{finding_src:FN-s-study1}}の研究"}],
    )
    warnings: list[str] = []
    assert s_card_specs(script, ep.resolver, warnings) == []
    assert warnings == ["nowhere の画面の文字（finding）が、どの段落にも出ていません"]
    # 章の頭の段落の項目も出ない
    script = _script(
        ["x1"], [{"seg_id": "x1", "kind": "thesis", "text": "{{answer:t_after}}"}], "transition"
    )
    script["chapters"][0]["segments"][0]["text"] = "題"
    warnings = []
    (c,) = s_card_specs(script, ep.resolver, warnings)
    assert c.type == "title_card" and len(warnings) == 1


def test_quote_paragraph_ignores_story_and_source_rows_silently(cards):
    ep, by = cards
    assert by["ch7-s3"].type == "quote_card"
    ch = next(c for c in ep.script["chapters"] if c["role"] == "story")
    assert {i["kind"] for i in ch["screen"] if i["seg_id"] == "ch7-s3"} == {"story", "source"}
    warnings: list[str] = []
    s_card_specs(ep.script, ep.resolver, warnings)
    assert warnings == []
    ep.script["chapters"][-2]["screen"] = [
        *ch["screen"],
        {"seg_id": "ch7-s3", "kind": "finding", "text": "{{finding_src:FN-s-study1}}の研究"},
    ]
    s_card_specs(ep.script, ep.resolver, warnings)
    assert warnings == ["ch7-s3 の画面の文字（finding）が、どの段落にも出ていません"]
