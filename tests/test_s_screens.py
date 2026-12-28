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
    assert [x["kind"] for x in c.lines] == ["finding"] * 3 + ["source"]
    # 分かったこと（語りと同じ短い一文）・調べた人・注意・出典
    assert [x["text"] for x in c.lines] == [
        ep.resolver.resolve(t)
        for t in (
            "{{finding_say:FN-s-study1}}",
            "調べた人：{{finding_pop_point:FN-s-study1}}",
            "注意：{{finding_limits_point:FN-s-study1}}",
            "出典：{{finding_src:FN-s-study1}}",
        )
    ]


def test_senjin_and_thesis_screens(cards):
    _, by = cards
    assert [x["kind"] for x in by["ch4-s5"].lines] == ["senjin", "senjin", "source"]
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
    assert warnings == [
        "nowhere の画面の文字『"
        + ep.resolver.resolve("{{finding_src:FN-s-study1}}の研究")
        + "』が、どの画面にも出ていません（台本の画面の文字と段落の対応を見直す）"
    ]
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
    (w,) = warnings
    assert w.startswith("ch7-s3 の画面の文字『") and "の研究』が、どの画面にも出ていません" in w
    assert "{{" not in w and "finding" not in w


def _chapter_of(ep, seg_id):
    return next(
        c for c in ep.script["chapters"] if any(x["seg_id"] == seg_id for x in c["segments"])
    )


def test_two_stat_card_carries_its_own_sources_when_source_item_is_elsewhere(cards):
    """二つの数字の段落が、章の出典の項目をもつ段落より前でも、画面に出典が出る。"""
    ep, by = cards
    ch = _chapter_of(ep, "ch2-s3")
    later = next(
        x["seg_id"] for x in ch["segments"] if x["seg_id"] > "ch2-s3" and x["kind"] != "transition"
    )
    for i in ch["screen"]:
        if i["kind"] == "source" and i["seg_id"] == "ch2-s3":
            i["seg_id"] = later  # 出典の項目を、あとの段落へ
    c = {x.seg_id: x for x in s_card_specs(ep.script, ep.resolver)}["ch2-s3"]
    assert [x["kind"] for x in c.lines] == ["stat", "stat", "source"]
    want = [ep.resolver.resolve(f"{{{{stat_src:{k}}}}}") for k in ("s_week@2025", "s_over@2025")]
    src = c.lines[-1]["text"]
    assert src.startswith("出典：") and "{{" not in src
    for w in dict.fromkeys(want):
        assert w in src


def test_a_number_screen_names_only_the_surveys_of_its_own_numbers(cards):
    """章の数字をまとめた出典の項目に、声で読んだ別の調査が入っていても、この画面には出さない。"""
    ep, _ = cards
    named = "{{stat_name:s_week@2025}}　{{stat_value:s_week@2025}}（{{stat_year:s_week@2025}}）"
    both = "出典：{{stat_src:s_stress@2025}}・{{stat_src:s_week@2025}}"
    script = _script(
        ["x1"],
        [
            {"seg_id": "x1", "kind": "stat", "text": named},
            {"seg_id": "x1", "kind": "stat", "text": named},
            {"seg_id": "x1", "kind": "source", "text": both},
        ],
    )
    (c,) = s_card_specs(script, ep.resolver)
    own, other = (ep.resolver.resolve(f"{{{{stat_src:{k}@2025}}}}") for k in ("s_week", "s_stress"))
    assert own != other
    assert [x["text"] for x in c.lines if x["kind"] == "source"] == [f"出典：{own}"]


def test_an_old_script_shows_the_source_of_a_person_as_a_source(cards):
    """2026-12-27 より前の版の台本は、昔の人の出典を senjin の項目で持つ。大きな字にしない。"""
    ep, _ = cards
    items = [
        {"seg_id": "x1", "kind": "senjin", "text": "{{senjin_name:SJ-m}}：{{senjin_who:SJ-m}}"},
        {"seg_id": "x1", "kind": "senjin", "text": "出典：{{senjin_src:SJ-m}}"},
    ]
    (c,) = s_card_specs(_script(["x1"], items), ep.resolver)
    assert [x["kind"] for x in c.lines] == ["senjin", "source"]


def test_year_notes_go_under_the_source_in_small_type(cards):
    ep, _ = cards
    named = "{{stat_name:s_week@2025}}　{{stat_value:s_week@2025}}（{{stat_year:s_week@2025}}）"
    script = _script(
        ["x1"],
        [
            {"seg_id": "x1", "kind": "stat", "text": named},
            {"seg_id": "x1", "kind": "stat", "text": "※2020年から質問が変わった"},
            {"seg_id": "x1", "kind": "stat", "text": named.replace("week", "over")},
            {"seg_id": "x1", "kind": "source", "text": "出典：{{stat_src:s_week@2025}}"},
        ],
    )
    (c,) = s_card_specs(script, ep.resolver)
    assert [x["kind"] for x in c.lines] == ["stat", "stat", "source", "note"]
    assert c.lines[-1]["text"] == "※2020年から質問が変わった"
    from koten.visuals.cards import screen_lines

    html = screen_lines(c.lines)
    assert html.rindex('class="line note"') > html.index('class="line source"')
