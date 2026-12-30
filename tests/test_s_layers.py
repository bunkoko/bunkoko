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
from koten.script.s_layers import description_lines, screen_items, unread_units
from tests.test_placeholders_s import (  # noqa: F401
    _targets_by_tier,
    load,
    planned,
    s_data,
    s_env,
    say_data,
)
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
        # 画面だけで分かるように、分かったこと・調べた人・注意・出典を続けて出す
        at = texts.index(f"{{{{finding_say:{fid}}}}}")
        assert texts[at + 1 : at + 4] == [
            f"調べた人：{{{{finding_pop_point:{fid}}}}}",
            f"注意：{{{{finding_limits_point:{fid}}}}}",
            f"出典：{{{{finding_src:{fid}}}}}",
        ]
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
    survey = stats["s_long@2018~2025"]["survey"]
    assert [i["text"] for i in items[:2]] == [COMPARE, f"{survey}：2020年から、設問が変わった"]


def test_break_sentence_in_description(s_script, s_data):
    brk = s_data.plan["storyline"]["breaks"][0]
    lines = description_lines(s_script, s_data)
    # 「この数は」と置き場所で指さず、統計の名前で言う（説明欄だけを読む人にも分かるように）
    assert brk["text"].startswith("この数は、") and brk["text"] not in lines
    text = brk["text"].replace("この数は、", "「{{stat_name:s_stress@2025}}」は、")
    assert lines[lines.index("{{stat:s_stress@2025}}") + 1] == text
    assert "{{stat:s_long@2018~2025}}" in lines and "{{stat:s_long@2018}}" not in lines


def test_a_break_for_two_stats_comes_once_after_both(s_script, s_data):
    """二つの統計に当たる断りは、二つの文を出したあとに一度だけ。どの数のことかを名前で言う。"""
    keys = ["s_long@2018~2025", "s_stress@2025"]
    brk = {"keys": keys, "text": "この2つの割合は、同じ調査の別の問いなので、足し合わせない"}
    line = {**s_data.plan["storyline"], "breaks": [brk]}
    data = replace(s_data, plan={**s_data.plan, "storyline": line})
    lines = description_lines(s_script, data)
    said = [x for x in lines if "足し合わせない" in x]
    names = "「{{stat_name:s_long@2018~2025}}」と「{{stat_name:s_stress@2025}}」は、"
    assert said == [names + "同じ調査の別の問いなので、足し合わせない"]
    at = [lines.index(f"{{{{stat:{k}}}}}") for k in keys]
    assert lines.index(said[0]) == max(at) + 1
    # 説明欄に出ない統計だけの断りは出さない
    gone = {**line, "breaks": [{**brk, "keys": ["s_none@2020"]}]}
    data = replace(s_data, plan={**s_data.plan, "storyline": gone})
    assert not [x for x in description_lines(s_script, data) if "足し合わせない" in x]


def test_description_has_no_duplicates_and_senjin_story(s_script, s_data):
    lines = description_lines(s_script, s_data)
    assert len(lines) == len(set(lines))
    assert "{{senjin_name:SJ-m}}：{{senjin:SJ-m}}（{{senjin_src:SJ-m}}）" in lines
    assert "{{source:aozora:101#1/q1}}" in lines


def test_senjin_answer_and_question_on_screen(s_script, s_data):
    coping = [i["text"] for i in screen_items(by_role(s_script, "coping"), s_data)]
    at = coping.index("{{senjin_name:SJ-m}}：{{senjin_who:SJ-m}}")
    assert coping[at + 1 : at + 3] == ["{{senjin:SJ-m}}", "出典：{{senjin_src:SJ-m}}"]
    # 答えの画面は、問い（続きまで。答えは続きの問いへの答え）と「答え：」の頭つき（その画面だけで
    # 分かるように。2026-12-20 オーナー）
    at = coping.index("答え：{{answer:t_after}}")
    asked = "問い：{{question:t_after}}。{{question2:t_after}}"
    assert coping[at - 1] == asked
    assert [t for t in coping if t.startswith("問い：")] == [asked]
    recap = [i["text"] for i in screen_items(by_role(s_script, "recap"), s_data)]
    assert recap == [
        asked,
        "答え：{{answer:t_after}}",
        "問い：{{question:t_other}}。{{question2:t_other}}",
        "答え：{{answer:t_other}}",
    ]


def test_question_and_answer_lines_are_not_repeated_in_a_paragraph(s_data):
    """問いと答えと提案を一つの段落で言っても、画面の行は一度ずつ（まとめの章の問いの記号も）。"""
    text = "{{answer:t_after}}。{{proposal:t_after}}のは、どうだろうか。"
    ch = chapter_with(s_data, "coping", text)
    said = [i["text"] for i in screen_items(ch, s_data) if i["kind"] == "thesis"]
    asked = "問い：{{question:t_after}}。{{question2:t_after}}"
    assert said == [asked, "答え：{{answer:t_after}}", "提案：{{proposal:t_after}}"]
    data = replace(
        s_data, plan={**s_data.plan, "layout": {"opening": "question", "order": "past_first"}}
    )
    text = "「{{question:t_after}}。{{question2:t_after}}」だった。{{answer:t_after}}。"
    ch = chapter_with(data, "recap", text)
    assert [i["text"] for i in screen_items(ch, data)] == [asked, "答え：{{answer:t_after}}"]


def test_a_question_without_a_second_half_is_shown_alone(s_data):
    targets = {**s_data.targets, "t_after": {**s_data.targets["t_after"], "question_second": ""}}
    data = replace(s_data, targets=targets)
    items = screen_items(chapter_with(data, "coping", "{{answer:t_after}}。"), data)
    assert items[0]["text"] == "問い：{{question:t_after}}"


def test_a_person_from_an_old_translation_names_the_translator(s_data):
    """古い訳から取った昔の人の話は、画面の出典に訳した人と年も出す（SPEC R5・R7）。"""
    row = replace(s_data.senjin["SJ-m"], edition="George Long 訳（1862）、Standard Ebooks 版")
    data = replace(s_data, senjin={**s_data.senjin, "SJ-m": row})
    ch = chapter_with(data, "coping", "{{senjin_name:SJ-m}}は、{{senjin:SJ-m}}")
    said = [i["text"] for i in screen_items(ch, data) if i["kind"] == "source"]
    assert said == ["出典：{{senjin_src:SJ-m}}（George Long 訳、1862年）"]


def test_a_person_told_in_two_paragraphs_is_shown_in_both(s_data):
    """どんな人かを先に、したことを次の段落で話しても、どちらの画面にも出典が付く。"""
    text = "{{senjin_name:SJ-m}}は、{{senjin_who:SJ-m}}\n{{senjin:SJ-m}}\n{{senjin:SJ-m}}"
    ch = chapter_with(s_data, "coping", text)
    items = [(i["seg_id"][-2:], i["kind"], i["text"]) for i in screen_items(ch, s_data)]
    first, second = [s["seg_id"][-2:] for s in ch["segments"] if "{{" in s["text"][:9]][:2]
    assert items == [
        (first, "senjin", "{{senjin_name:SJ-m}}：{{senjin_who:SJ-m}}"),
        (first, "source", "出典：{{senjin_src:SJ-m}}"),
        (second, "senjin", "{{senjin:SJ-m}}"),
        (second, "source", "出典：{{senjin_src:SJ-m}}"),
    ]


def test_a_proposal_is_on_screen_with_its_answer(s_script, s_data):
    """提案の文は長いので、語りが読む段落で、答えと一緒に画面にも出す。"""
    ch = by_role(s_script, "coping_extra")
    said = next(s["seg_id"] for s in ch["segments"] if "{{proposal:t_other}}" in s["text"])
    items = [(i["kind"], i["text"]) for i in screen_items(ch, s_data) if i["seg_id"] == said]
    assert items == [
        ("thesis", "答え：{{answer:t_other}}"),
        ("thesis", "提案：{{proposal:t_other}}"),
    ]
    # 短い文に分けた言い方なら、その文を出す
    data = say_data(s_data)
    ch = chapter_with(data, "coping", "私なら、こうしてみたい。{{proposal_say:t_after}}")
    assert [i["text"] for i in screen_items(ch, data)] == [
        "答え：{{answer:t_after}}",
        "提案：{{proposal_say:t_after}}",
    ]


def test_story_screen(s_script, s_data):
    items = screen_items(by_role(s_script, "story"), s_data)
    assert [(i["kind"], i["text"]) for i in items] == [
        ("story", "{{author:aozora:101#1/q1}}{{title:aozora:101#1/q1}}"),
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
    assert [i["seg_id"] for i in items] == ["ch3-s2"] * 4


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


# --- 語りが数を読まなかった統計も、画面と説明欄に出す（2026-12-28 オーナー） ----------------------

LEAVE = (
    "{{stat_name:s_leave@2025}}　{{stat_value:s_leave@2015}}（{{stat_year:s_leave@2015}}）"
    "→ {{stat_value:s_leave@2025}}（{{stat_year:s_leave@2025}}）"
)
LEAD = (
    "{{stat_name:s_long@2018~2025}}は、{{stat_year:s_long@2018}}の{{stat_value:s_long@2018}}から、"
    "{{stat_year:s_long@2025}}には{{stat_value:s_long@2025}}に{{stat_move:s_long@2018~2025}}。"
)


def stat_rows(chapter, data):
    """画面の数の行（seg_id と、行の頭の統計の名前の記号）。"""
    return [
        (i["seg_id"].split("-")[1], i["text"].split("　")[0])
        for i in screen_items(chapter, data)
        if i["kind"] == "stat"
    ]


def test_a_stat_told_only_by_its_name_is_shown_there(s_data):
    """名前と動きだけを読んだ統計の数・年は、その段落の画面に出る。"""
    text = f"{LEAD}\n休みのほうも見てみる。{{{{stat_name:s_leave@2015~2025}}}}は上がった。"
    ch = chapter_with(s_data, "stats_past", text)
    items = screen_items(ch, s_data)
    assert ("ch1-s3", LEAVE) in [(i["seg_id"], i["text"]) for i in items]
    unit = ("compare", "s_leave@2025", "s_leave@2015~2025")
    assert unread_units(ch, s_data) == {"ch1-s3": [unit]}


def test_a_stat_never_told_is_shown_on_the_next_plain_paragraph(s_data):
    """まったく読まなかった統計は、数を読んだ段落のすぐあとの、記号の無い段落の画面に出す（数を
    読んだ画面のグラフは崩さない）。続く段落が無ければ、数を読んだ段落に出す。"""
    ch = chapter_with(s_data, "stats_past", LEAD + "\n数字の上では、働き方は昔と同じではない。")
    assert stat_rows(ch, s_data) == [
        ("s2", "{{stat_name:s_long@2025}}"),
        ("s3", "{{stat_name:s_leave@2025}}"),
    ]
    alone = chapter_with(s_data, "stats_past", LEAD)
    assert [seg for seg, _ in stat_rows(alone, s_data)] == ["s2", "s2"]


def test_unread_now_stats_are_shown_and_described(s_data):
    text = (
        "{{stat_name:s_stress@2025}}は{{stat_value:s_stress@2025}}だ。\n"
        "ある人の一日を思い浮かべてみる。\n夕方、紙の下のほうは、まだ残っている。"
    )
    ch = chapter_with(s_data, "stats_now", text)
    assert stat_rows(ch, s_data) == [
        ("s2", "{{stat_name:s_stress@2025}}"),
        ("s3", "{{stat_name:s_week@2025}}"),
        ("s3", "{{stat_name:s_over@2025}}"),
    ]
    # 出典は、数の項目のある最後の段落に、読まなかった統計の分も
    src = [i for i in screen_items(ch, s_data) if i["kind"] == "source"]
    assert [i["seg_id"] for i in src] == ["ch2-s3"]
    lines = description_lines({"chapters": [ch]}, s_data)
    assert [x for x in lines if x.startswith("{{stat:")] == [
        "{{stat:s_stress@2025}}",
        "{{stat:s_week@2025}}",
        "{{stat:s_over@2025}}",
    ]


def test_unread_stats_are_not_shown_over_the_persona_scene(s_data):
    """数を読んだ段落のすぐあとが例え話の人物の場面なら、読まなかった統計は数を読んだ段落に出す
    （人物の場面の語りに、関わりの無い数字の画面を重ねない）。"""
    name = s_data.plan["persona"]["name"]
    text = f"{{{{stat_name:s_stress@2025}}}}は{{{{stat_value:s_stress@2025}}}}だ。\n夕方の{name}。"
    ch = chapter_with(s_data, "stats_now", text)
    assert [seg for seg, _ in stat_rows(ch, s_data)] == ["s2", "s2", "s2"]


def test_other_chapters_have_no_unread_stats(s_data):
    ch = chapter_with(s_data, "opening", "{{stat_name:s_long@2018~2025}}は減った。")
    assert unread_units(ch, s_data) == {}
    assert unread_units({**ch, "role": "stats_past", "segments": []}, s_data) == {}


def test_a_study_told_in_three_sentences_is_on_screen_and_in_the_description(s_data):
    text = (
        "{{finding_how:FN-s-study1}}{{finding_by:FN-s-study1}}ものだ。{{finding_say:FN-s-study1}}"
    )
    ch = chapter_with(s_data, "study", text)
    items = [i["text"] for i in screen_items(ch, s_data)]
    assert items[0] == "{{finding_say:FN-s-study1}}" and len(items) == 4
    assert "{{finding_src:FN-s-study1}}：{{finding:FN-s-study1}}" in description_lines(
        {"chapters": [ch]}, s_data
    )
