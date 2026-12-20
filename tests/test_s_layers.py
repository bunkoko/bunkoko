"""形式 S の台本の画面の文字と説明欄（koten.script.s_layers）。

台本は tests/test_s_writer.py の偽の書き手（GOOD の段落）で組む。鍵は fixture の鍵
（s_long@2018~2025 など）。
"""

# ruff: noqa: F811
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from koten.script.placeholders import marks
from koten.script.run import schema_errors
from koten.script.s_layers import description_lines, screen_items
from tests.test_placeholders_s import _targets_by_tier, load, planned, s_data, s_env  # noqa: F401
from tests.test_s_checks import chapter_with
from tests.test_s_writer import FakeSLLM, write_all, writer

COMPARE = (
    "{{stat_name:s_long@2025}}　{{stat_value:s_long@2018}}（{{stat_year:s_long@2018}}）"
    "→ {{stat_value:s_long@2025}}（{{stat_year:s_long@2025}}）"
)


@pytest.fixture
def s_script(s_data):
    w = writer(FakeSLLM())
    return w.assemble(s_data, write_all(s_data, w))


def by_role(script, role):
    return next(c for c in script["chapters"] if c["role"] == role)


def test_every_finding_on_screen_and_description(s_script, s_data):
    used = {
        k
        for ch in s_script["chapters"]
        for seg in ch["segments"]
        for kind, k in marks(seg["text"])
        if kind == "finding_say"
    }
    assert used
    texts = [i["text"] for ch in s_script["chapters"] for i in screen_items(ch, s_data)]
    lines = description_lines(s_script, s_data)
    for fid in used:
        assert f"{{{{finding_src:{fid}}}}}の研究" in texts
        assert f"{{{{finding_pop_point:{fid}}}}}" in texts
        assert f"{{{{finding_limits_point:{fid}}}}}" in texts
        assert f"{{{{finding_src:{fid}}}}}：{{{{finding:{fid}}}}}" in lines
        assert f"調べた人：{{{{finding_pop:{fid}}}}}" in lines
        assert f"限界：{{{{finding_limits:{fid}}}}}" in lines


def test_compare_on_one_screen_line(s_script, s_data):
    items = screen_items(by_role(s_script, "stats_past"), s_data)
    assert items[0]["text"] == COMPARE
    assert items[0]["kind"] == "stat" and items[0]["seg_id"] == "ch1-s2"
    # 2 つ目の比べる記号（休み）も 1 行。点ごとの行は足さない
    assert sum(i["text"].startswith("{{stat_name:s_leave@2025}}") for i in items) == 1
    assert not any(i["text"].startswith("{{stat_name:s_long@2018}}") for i in items)


def test_source_line_comes_last_with_the_last_stat_paragraph(s_script, s_data):
    items = screen_items(by_role(s_script, "stats_past"), s_data)
    last = items[-1]
    assert last["kind"] == "source"
    assert last["text"] == "出典：{{stat_src:s_long@2018~2025}}・{{stat_src:s_leave@2015~2025}}"
    stat_segs = [i["seg_id"] for i in items if i["kind"] == "stat"]
    assert last["seg_id"] == stat_segs[-1]


def test_now_stats_are_point_lines(s_script, s_data):
    items = screen_items(by_role(s_script, "stats_now"), s_data)
    assert items[0]["text"] == (
        "{{stat_name:s_stress@2025}}　{{stat_value:s_stress@2025}}（{{stat_year:s_stress@2025}}）"
    )


def test_year_notes_follow_the_line(s_script, s_data):
    stats = dict(s_data.stats)
    stats["s_long@2018~2025"] = {
        **stats["s_long@2018~2025"],
        "screen_year_notes": ["2020年から、設問が変わった"],
    }
    data = replace(s_data, stats=stats)
    items = screen_items(by_role(s_script, "stats_past"), data)
    assert [i["text"] for i in items[:2]] == [COMPARE, "2020年から、設問が変わった"]


def test_break_sentence_in_description(s_script, s_data):
    brk = s_data.plan["storyline"]["breaks"][0]
    lines = description_lines(s_script, s_data)
    assert brk["text"] in lines
    assert lines[lines.index("{{stat:s_stress@2025}}") + 1] == brk["text"]
    assert "{{stat:s_long@2018~2025}}" in lines and "{{stat:s_long@2018}}" not in lines


def test_description_has_no_duplicates_and_senjin_story(s_script, s_data):
    lines = description_lines(s_script, s_data)
    assert len(lines) == len(set(lines))
    assert "{{senjin_name:SJ-m}}：{{senjin:SJ-m}}（{{senjin_src:SJ-m}}）" in lines
    assert "{{source:aozora:101#1/q1}}" in lines


def test_senjin_answer_and_question_on_screen(s_script, s_data):
    coping = [i["text"] for i in screen_items(by_role(s_script, "coping"), s_data)]
    assert "{{senjin_name:SJ-m}}：{{senjin_who:SJ-m}}" in coping
    assert "出典：{{senjin_src:SJ-m}}" in coping
    # 答えの画面は、問いと「答え：」の頭つき（その画面だけで分かるように。2026-12-20 オーナー）
    at = coping.index("答え：{{answer:t_after}}")
    assert coping[at - 1] == "問い：{{question:t_after}}"
    assert [t for t in coping if t.startswith("問い：")] == ["問い：{{question:t_after}}"]
    recap = [i["text"] for i in screen_items(by_role(s_script, "recap"), s_data)]
    assert "問い：{{question:t_after}}" in recap and "答え：{{answer:t_other}}" in recap
    assert recap.index("問い：{{question:t_other}}") == recap.index("答え：{{answer:t_other}}") - 1


def test_story_screen(s_script, s_data):
    items = screen_items(by_role(s_script, "story"), s_data)
    assert [(i["kind"], i["text"]) for i in items] == [
        ("story", "{{title:aozora:101#1/q1}}"),
        ("source", "出典：{{source:aozora:101#1/q1}}"),
    ]


def test_unread_fact_goes_to_story_screen(s_data):
    plan = {
        **s_data.plan,
        "chapters": [
            {**c, "fact_ids": ["F-1", "F-2"]} if c["role"] == "story" else c
            for c in s_data.plan["chapters"]
        ],
    }
    data = replace(s_data, plan=plan, facts={"F-1": SimpleNamespace(), "F-2": SimpleNamespace()})
    text = "最後に。\n{{quote:aozora:101#1/q1}}\n{{fact:F-1.person}}のことだ。"
    ch = chapter_with(data, "story", text)
    facts = [i for i in screen_items(ch, data) if i["kind"] == "fact"]
    assert facts == [{"seg_id": "ch7-s3", "kind": "fact", "text": "{{fact:F-2}}"}]


def test_items_are_unique_and_keep_first_seg_id(s_data):
    text = (
        "{{finding_src:FN-s-study1}}の研究によると、{{finding_say:FN-s-study1}}\n"
        "{{finding_src:FN-s-study1}}の研究は、{{finding_say:FN-s-study1}}"
    )
    items = screen_items(chapter_with(s_data, "study", text), s_data)
    assert [i["seg_id"] for i in items] == ["ch3-s2"] * 3


def test_schema_accepts_layers(s_script, s_data):
    for ch in s_script["chapters"]:
        ch["screen"] = screen_items(ch, s_data)
    s_script["description"] = description_lines(s_script, s_data)
    assert schema_errors(s_script) == []
    s_script["chapters"][0]["screen"] = [{"seg_id": "x", "kind": "stat", "text": "t"}]
    assert schema_errors(s_script)


def test_schema_keeps_older_versions_valid(s_script):
    assert schema_errors({**s_script, "schema_version": "1.4"}) == []


def test_source_line_names_a_survey_once_when_two_series_share_it():
    """同じ調査（調査名と作成者が同じ）の系列が 2 つ → 出典の記号は 1 つ。"""
    anzen = {"survey": "労働安全衛生調査（実態調査）", "publisher": "厚生労働省"}
    data = SimpleNamespace(
        stats={
            "a@2020": dict(anzen),
            "b@2020": dict(anzen),
            "c@2020": {"survey": "労働力調査", "publisher": "総務省"},
        },
        plan={},
    )
    chapter = {
        "chapter_id": "ch2",
        "role": "stats_now",
        "segments": [
            {"seg_id": f"ch2-s{i}", "kind": "say", "text": f"{{{{stat_value:{k}@2020}}}}"}
            for i, k in enumerate("abc", 1)
        ],
    }
    items = screen_items(chapter, data)
    last = items[-1]
    assert last["kind"] == "source"
    assert last["text"] == "出典：{{stat_src:a@2020}}・{{stat_src:c@2020}}"


def test_question_opening_shows_the_question_on_screen(s_data):
    """入り方が「回の問いから」の回は、はじめの章の問いを答えをまとめる章と同じ形で画面に出す
    （問いの続きは、そのすぐ下の行）。"""
    data = replace(
        s_data, plan={**s_data.plan, "layout": {"opening": "question", "order": "past_first"}}
    )
    text = (
        "今回は、この問いから始めたい。{{question:t_after}}。{{question2:t_after}}。\n"
        "数字と、昔の人の言葉と、一つの物語で考えていく。"
    )
    ch = chapter_with(data, "opening", text)
    items = [(i["kind"], i["text"]) for i in screen_items(ch, data)]
    assert items == [("thesis", "問い：{{question:t_after}}"), ("thesis", "{{question2:t_after}}")]
