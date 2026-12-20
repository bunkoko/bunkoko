"""聞き手の猫の置き場所（s_listener）と台本の形（版 1.6）。"""

from __future__ import annotations

import copy

from koten.script.run import schema_errors
from koten.script.s_listener import (
    CAT_PREFIX,
    LISTENER_KIND,
    LISTENER_MAX,
    LISTENER_SLOTS,
    is_listener,
    listener_on,
    place,
    plan_slots,
)


def _plan(listener=True):
    return {
        "listener": listener,
        "chapters": [
            {"chapter_id": "ch0", "role": "opening"},
            {"chapter_id": "ch1", "role": "stats_past"},
            {"chapter_id": "ch2", "role": "stats_now"},
            {"chapter_id": "ch3", "role": "study"},
            {"chapter_id": "ch4", "role": "coping_work"},
            {"chapter_id": "ch5", "role": "coping"},
            {"chapter_id": "ch6", "role": "recap"},
            {"chapter_id": "ch7", "role": "story"},
            {"chapter_id": "ch8", "role": "ending"},
        ],
    }


def test_constants():
    assert LISTENER_KIND == "listener" and CAT_PREFIX == "猫："
    assert LISTENER_SLOTS == ("open", "after_stat", "after_story") and LISTENER_MAX == 8
    assert listener_on({"listener": True}) and not listener_on({"listener": 1})
    assert not listener_on({})


def test_plan_slots_by_role():
    plan = _plan()
    assert plan_slots(plan) == {
        "ch1": ("open", "after_stat"),
        "ch2": ("open", "after_stat"),
        "ch3": ("open",),
        "ch4": ("open",),
        "ch7": ("open", "after_story"),
    }
    assert sum(map(len, plan_slots(plan).values())) <= LISTENER_MAX
    assert plan_slots({**plan, "listener": False}) == {} and plan_slots({"chapters": []}) == {}


def test_plan_slots_first_and_last_chapter_get_none_and_cap_drops_latest():
    plan = {
        "listener": True,
        "chapters": [{"chapter_id": "ch0", "role": "study"}]
        + [{"chapter_id": f"ch{i}", "role": "stats_now"} for i in range(1, 6)]
        + [{"chapter_id": "ch6", "role": "story"}],
    }
    out = plan_slots(plan)
    assert "ch0" not in out and "ch6" not in out
    assert sum(map(len, out.values())) == LISTENER_MAX
    assert out["ch1"] == ("open", "after_stat") and out["ch4"] == ("open", "after_stat")
    assert "ch5" not in out


def test_plan_slots_cap_drops_last_key_of_last_chapter_first():
    chapters = [{"chapter_id": "ch0", "role": "opening"}]
    chapters += [{"chapter_id": f"ch{i}", "role": "stats_now"} for i in range(1, 5)]
    chapters += [{"chapter_id": "ch5", "role": "study"}, {"chapter_id": "ch6", "role": "story"}]
    chapters += [{"chapter_id": "ch7", "role": "ending"}]
    # 2*4 + 1 + 2 = 11 > 8：後ろの章から外す
    out = plan_slots({"listener": True, "chapters": chapters})
    assert sum(map(len, out.values())) == 8
    assert "ch6" not in out and "ch5" not in out
    assert out["ch3"] == ("open", "after_stat") and out["ch4"] == ("open", "after_stat")
    assert out["ch1"] == ("open", "after_stat")


def test_place_open_after_title_and_after_stat():
    segs = [
        {"kind": "transition", "text": "いま"},
        {"kind": "narration", "text": "{{stat_value:k@2025}}だった。"},
        {"kind": "narration", "text": "では、どうするか。"},
    ]
    out = place(
        segs,
        "stats_now",
        ("open", "after_stat"),
        {"open": "ほかにもいるのかな。", "after_stat": "へえ、そうなんだ。"},
        take_chapter=False,
    )
    assert [s["kind"] for s in out] == [
        "transition",
        "listener",
        "narration",
        "listener",
        "narration",
    ]
    assert [s.get("slot") for s in out if is_listener(s)] == ["open", "after_stat"]
    assert len(segs) == 3 and not any(is_listener(s) for s in segs)  # 入力は変えない


def test_place_open_at_head_without_transition():
    segs = [{"kind": "narration", "text": "a。"}]
    out = place(segs, "study", ("open",), {"open": "ふむ。"}, take_chapter=False)
    assert [s["kind"] for s in out] == ["listener", "narration"]


def test_place_open_before_proposal_not_before_question():
    segs = [
        {"kind": "transition", "text": "どうすれば"},
        {"kind": "narration", "text": "{{question:t}}"},
        {"kind": "narration", "text": "{{answer:t}}。{{proposal:t}}"},
    ]
    out = place(
        segs, "coping_work", ("open",), {"open": "でも、怒られそうだな。"}, take_chapter=False
    )
    assert [s["kind"] for s in out] == ["transition", "narration", "listener", "narration"]
    same = [segs[0], {"kind": "narration", "text": "{{question:t}}{{proposal:t}}"}]
    got = place(same, "coping_work", ("open",), {"open": "x"}, take_chapter=False)
    assert not any(is_listener(s) for s in got)
    nothing = [segs[0], {"kind": "narration", "text": "ただの語り。"}]
    got = place(nothing, "coping_work", ("open",), {"open": "x"}, take_chapter=False)
    assert not any(is_listener(s) for s in got)


def test_place_after_story_skips_last_paragraph_of_take_chapter():
    segs = [
        {"kind": "transition", "text": "物語"},
        {"kind": "quote", "text": "{{quote:c}}"},
        {"kind": "narration", "text": "庄造はリリーを待つ。"},
    ]
    lines = {"after_story": "わかる気がする。"}
    got = place(segs, "story", ("after_story",), lines, take_chapter=False)
    assert [s["kind"] for s in got] == ["transition", "quote", "narration", "listener"]
    assert not any(
        is_listener(s) for s in place(segs, "story", ("after_story",), lines, take_chapter=True)
    )
    assert not any(
        is_listener(s)
        for s in place(segs[:2], "story", ("after_story",), lines, take_chapter=False)
    )
    more = [*segs, {"kind": "narration", "text": "つづき。"}]
    got = place(more, "story", ("after_story",), lines, take_chapter=True)
    assert [s["kind"] for s in got] == ["transition", "quote", "narration", "listener", "narration"]


def test_place_after_stat_none_without_stat_mark():
    segs = [{"kind": "transition", "text": "t"}, {"kind": "narration", "text": "数字なし。"}]
    got = place(segs, "stats_now", ("after_stat",), {"after_stat": "へえ"}, take_chapter=False)
    assert got == segs


def test_place_ignores_empty_and_unknown_keys():
    segs = [{"kind": "transition", "text": "t"}, {"kind": "narration", "text": "a。"}]
    out = place(segs, "study", ("open",), {"open": "  ", "after_story": "x"}, take_chapter=False)
    assert out == segs
    out = place(segs, "study", (), {"open": "ある"}, take_chapter=False)
    assert out == segs


def _script(segments, version="1.6"):
    return {
        "schema_version": version,
        "episode_id": "E20261220-01",
        "format": "S",
        "title": "題",
        "theme": [],
        "worries": [{"worry_id": "W1", "text": "悩み"}],
        "chapters": [
            {
                "chapter_id": f"ch{i}",
                "role": "study",
                "title": "見出し",
                "target_sec": 30,
                "segments": segments
                if i == 1
                else [
                    {
                        "seg_id": f"ch{i}-s1",
                        "kind": "narration",
                        "text": "a",
                        "visual": {"type": "photo", "ref": None},
                    }
                ],
            }
            for i in range(1, 4)
        ],
        "human_take": {"chapter_id": "ch3", "text": None, "audio_path": None},
        "comment_prompt": "q",
        "featured_books": [],
        "ad_break_candidates_sec": None,
        "review_required": True,
        "verification": None,
        "timings": None,
    }


NARR = {
    "seg_id": "ch1-s1",
    "kind": "narration",
    "text": "a",
    "visual": {"type": "photo", "ref": None},
}
CAT = {"seg_id": "ch1-l1", "kind": "listener", "slot": "open", "text": "ふむ"}


def test_schema_accepts_listener_segment_and_old_scripts():
    assert schema_errors(_script([NARR, CAT])) == []
    assert schema_errors(_script([NARR], version="1.5")) == []
    assert schema_errors(_script([NARR], version="1.0")) == []
    # listener でない段に visual が無ければ通らない
    bare = {k: v for k, v in NARR.items() if k != "visual"}
    assert schema_errors(_script([bare]))
    # listener に visual があれば通らない・slot が無ければ通らない
    assert schema_errors(_script([NARR, {**CAT, "visual": copy.deepcopy(NARR["visual"])}]))
    assert schema_errors(_script([NARR, {k: v for k, v in CAT.items() if k != "slot"}]))
    assert schema_errors(_script([NARR, {**CAT, "slot": "other"}]))
    # 猫の段の seg_id は ch数字-l数字、語りの段の seg_id に l は使えない
    assert schema_errors(_script([NARR, {**CAT, "seg_id": "ch1-s9"}])) == []
    assert schema_errors(_script([{**NARR, "kind": "narration", "seg_id": "ch1-x1"}]))


def test_after_stat_waits_for_the_number_not_just_the_name():
    """名前・出典だけの段落のあとには置かない。数（値・年）の段落のあとに置く。"""
    segs = [
        {"kind": "transition", "text": "いま"},
        {"kind": "narration", "text": "{{stat_name:k}}の調べがある。{{stat_src:k}}。"},
        {"kind": "narration", "text": "{{stat_value:k@2025}}だった。"},
        {"kind": "narration", "text": "では。"},
    ]
    out = place(segs, "stats_now", ("after_stat",), {"after_stat": "へえ。"}, take_chapter=False)
    assert [s["kind"] for s in out] == [
        "transition",
        "narration",
        "narration",
        "listener",
        "narration",
    ]
    only_name = segs[:2] + segs[3:]
    out = place(
        only_name, "stats_now", ("after_stat",), {"after_stat": "へえ。"}, take_chapter=False
    )
    assert not any(is_listener(s) for s in out)  # 数が出ない章には置かない
    year = [{"kind": "narration", "text": "{{stat_year:k}}のことだ。"}]
    out = place(year, "stats_now", ("after_stat",), {"after_stat": "へえ。"}, take_chapter=False)
    assert [s["kind"] for s in out] == ["narration", "listener"]
