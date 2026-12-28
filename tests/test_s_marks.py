"""形式 S の章ごとに使える記号と要る記号（koten.script.s_marks）。

企画と鍵は tests/test_placeholders_s.py の s_data（t_after の coping に先人 SJ-m と研究 2 つ、
t_other の coping_extra、研究の章 study、比べる記号 s_long@2018~2025 と s_leave@2015~2025）。"""

# ruff: noqa: F811
from __future__ import annotations

import copy
from dataclasses import replace
from types import SimpleNamespace

from koten.script.gates import resolver_for
from koten.script.placeholders import UNCHANGED
from koten.script.s_marks import (
    Need,
    _chapter_keys,
    allowed_marks,
    finding_kinds,
    how_ready,
    lead_stat,
    needs,
    own_question,
    proposal_kind,
    sentences,
    stat_keys_for,
)
from tests.test_placeholders_s import (  # noqa: F401
    SAY,
    _targets_by_tier,
    load,
    planned,
    s_data,
    s_env,
    say_data,
)


def chapter(data, role):
    return next(c for c in data.plan["chapters"] if c["role"] == role)


def test_coping_extra_allows_its_target_only(s_data):
    allowed = allowed_marks(chapter(s_data, "coping_extra"), s_data)
    assert "{{answer:t_other}}" in allowed and "{{answer:t_after}}" not in allowed
    assert "{{proposal:t_other}}" in allowed and "{{question2:t_other}}" in allowed
    assert not [m for m in allowed if "SJ-m" in m or "finding" in m]  # 先人・研究は章の持つものだけ
    first = allowed_marks(chapter(s_data, "coping"), s_data)
    assert "{{answer:t_after}}" in first and "{{answer:t_other}}" not in first
    assert allowed["{{answer:t_other}}"] == s_data.targets["t_other"]["answer"]


def test_endpoint_only_from_plan_keys(s_data):
    allowed = allowed_marks(chapter(s_data, "stats_past"), s_data)
    assert "{{stat_value:s_long@2018}}" in allowed and "{{stat_value:s_long@2025}}" in allowed
    assert "{{stat_value:s_long@2019}}" not in allowed
    assert "{{stat_year:s_long@2018}}" in allowed
    assert "{{stat_move:s_long@2018~2025}}" in allowed
    # 比べる記号の数・年は差し込めない
    assert "{{stat_value:s_long@2018~2025}}" not in allowed
    assert "{{stat_name:s_stress@2025}}" not in allowed  # 今の値は stats_now の鍵
    assert allowed["{{stat_value:s_long@2018}}"] == "398万人"


def test_stat_keys_for(s_data):
    plan = s_data.plan
    assert stat_keys_for(chapter(s_data, "stats_past"), plan) == [
        "s_long@2018~2025",
        "s_long@2018",
        "s_long@2025",
        "s_leave@2015~2025",
        "s_leave@2015",
        "s_leave@2025",
    ]
    now = stat_keys_for(chapter(s_data, "stats_now"), plan)
    assert now == ["s_stress@2025", "s_week@2025", "s_over@2025"]
    opening = stat_keys_for(chapter(s_data, "opening"), plan)
    assert set(opening) == set(stat_keys_for(chapter(s_data, "stats_past"), plan)) | set(now)
    assert stat_keys_for(chapter(s_data, "recap"), plan) == []


def test_stats_now_may_name_past_keys_only_by_name(s_data):
    allowed = allowed_marks(chapter(s_data, "stats_now"), s_data)
    assert "{{stat_name:s_long@2018~2025}}" in allowed
    assert "{{stat_value:s_long@2018}}" not in allowed
    assert "{{stat_value:s_week@2025}}" in allowed


def test_stat_needs(s_data):
    past = needs(chapter(s_data, "stats_past"), s_data)
    assert Need(("stat_name",), "s_long@2018~2025", past[0].why) == past[0]
    got = {(n.kinds, n.key) for n in past}
    assert (("stat_value",), "s_long@2018") in got and (("stat_year",), "s_long@2025") in got
    assert (("stat_value",), "s_long@2018~2025") not in got
    # 要るのは頭の統計だけ（ほかは、読まなければ画面と説明欄に出る）
    assert {n.key for n in past} == {"s_long@2018~2025", "s_long@2018", "s_long@2025"}
    now = {(n.kinds, n.key) for n in needs(chapter(s_data, "stats_now"), s_data)}
    assert now == {(("stat_name",), "s_stress@2025"), (("stat_value",), "s_stress@2025")}
    assert needs(chapter(s_data, "ending"), s_data) == []
    op = needs(chapter(s_data, "opening"), s_data)
    assert [(n.kinds, n.key) for n in op] == [(("stat_move",), "")]


def test_lead_stat_is_the_first_comparison_that_moved(s_data):
    """昔と比べる章の頭の統計は、いちばん頭の動いた比べる鍵。今の数字の章は頭の鍵。"""
    past = chapter(s_data, "stats_past")
    assert lead_stat(past, s_data) == "s_long@2018~2025"
    assert lead_stat(chapter(s_data, "stats_now"), s_data) == "s_stress@2025"
    stats = {k: dict(v) for k, v in s_data.stats.items()}
    stats["s_long@2018~2025"]["move"] = UNCHANGED
    data = replace(s_data, stats=stats)
    assert lead_stat(past, data) == "s_leave@2015~2025"
    stats["s_leave@2015~2025"]["move"] = UNCHANGED
    assert lead_stat(past, replace(s_data, stats=stats)) == "s_long@2018~2025"
    assert lead_stat({"role": "stats_past", "stat_ids": []}, s_data) is None


def test_the_lead_stat_of_now_comes_from_another_survey(s_data):
    """今の数字の章の頭の統計は、昔と比べる章で数を読んだ統計と別の調査の、いちばん頭の鍵（同じ
    調査の、よく似た数を二つの章で続けて読まない）。どれも同じ調査なら頭の鍵。"""
    now = chapter(s_data, "stats_now")
    assert _chapter_keys(now)[:2] == ["s_stress@2025", "s_week@2025"]

    def surveys(**names):
        stats = {k: dict(v) for k, v in s_data.stats.items()}
        for key, name in names.items():
            for k in stats:
                if k.split("@")[0] == key:
                    stats[k]["survey"] = name
        return replace(s_data, stats=stats)

    same = surveys(s_long="労働力調査", s_stress="労働力調査", s_week="就労条件総合調査")
    assert lead_stat(now, same) == "s_week@2025"
    alike = surveys(**{k.split("@")[0]: "労働力調査" for k in ["s_long", *_chapter_keys(now)]})
    assert lead_stat(now, alike) == "s_stress@2025"
    other = surveys(s_long="労働力調査", s_stress="就労条件総合調査", s_week="労働力調査")
    assert lead_stat(now, other) == "s_stress@2025"


def test_only_the_lead_stat_of_the_past_may_be_read_with_numbers(s_data):
    """昔と比べる章で数と年を読めるのは頭の統計だけ。ほかの統計は、名前と動きだけ。"""
    allowed = allowed_marks(chapter(s_data, "stats_past"), s_data)
    assert "{{stat_value:s_long@2018}}" in allowed
    assert "{{stat_name:s_leave@2015~2025}}" in allowed
    assert "{{stat_move:s_leave@2015~2025}}" in allowed
    assert not [m for m in allowed if "s_leave" in m and m.startswith(("{{stat_value", "{{stat_y"))]


def test_opening_reads_no_numbers_or_years(s_data):
    """はじめの章は数と年を読まない（数と年は次の昔と比べる章で読む。オーナーの見直し①）。使える
    統計の記号は、名前と、比べる鍵の動きだけ（2 つの年の 1 点の鍵も、数・年は使えない）。"""
    allowed = allowed_marks(chapter(s_data, "opening"), s_data)
    kinds = {m.split(":")[0].removeprefix("{{") for m in allowed}
    assert kinds == {"stat_name", "stat_move"}
    for key in ("s_long@2018", "s_long@2025", "s_long@2018~2025", "s_stress@2025"):
        assert f"{{{{stat_value:{key}}}}}" not in allowed
        assert f"{{{{stat_year:{key}}}}}" not in allowed
    assert "{{stat_name:s_long@2018~2025}}" in allowed and "{{stat_name:s_week@2025}}" in allowed
    assert "{{stat_move:s_long@2018~2025}}" in allowed
    assert "{{stat_move:s_leave@2015~2025}}" in allowed
    assert "{{stat_move:s_week@2025}}" not in allowed  # 動きは比べる鍵だけ
    assert allowed["{{stat_move:s_long@2018~2025}}"] == "減った"


def test_opening_needs_a_name_without_compare_keys(s_data):
    """比べる鍵が無い回のはじめの章は、統計の名前を 1 つ以上入れる（動きの記号は無い）。"""
    chs = [
        {**c, "stat_ids": []} if c["role"] == "stats_past" else c for c in s_data.plan["chapters"]
    ]
    data = replace(s_data, plan={**s_data.plan, "chapters": chs})
    op = chapter(data, "opening")
    assert [(n.kinds, n.key) for n in needs(op, data)] == [(("stat_name",), "")]
    assert not [m for m in allowed_marks(op, data) if not m.startswith("{{stat_name:")]


def test_opening_offers_only_compare_keys_that_moved(s_data):
    """2 つの数が同じ比べる鍵の動き（「なり、変わらなかった」）は、はじめの章の「名前は動き。」の形
    で読めないので出さない。どの比べる鍵も動かなかったら、名前を入れる。"""
    stats = {k: dict(v) for k, v in s_data.stats.items()}
    stats["s_long@2018~2025"]["move"] = UNCHANGED
    data = replace(s_data, stats=stats)
    allowed = allowed_marks(chapter(data, "opening"), data)
    assert "{{stat_move:s_long@2018~2025}}" not in allowed
    assert "{{stat_move:s_leave@2015~2025}}" in allowed
    assert [n.kinds for n in needs(chapter(data, "opening"), data)] == [("stat_move",)]
    stats["s_leave@2015~2025"]["move"] = UNCHANGED
    data = replace(s_data, stats=stats)
    assert [n.kinds for n in needs(chapter(data, "opening"), data)] == [("stat_name",)]
    assert not [m for m in allowed_marks(chapter(data, "opening"), data) if "stat_move" in m]


def test_recap_needs_follow_chapters(s_data):
    ns = needs(chapter(s_data, "recap"), s_data)
    assert {n.key for n in ns if n.kinds == ("answer",)} == {"t_after", "t_other"}
    allowed = allowed_marks(chapter(s_data, "recap"), s_data)
    assert "{{answer:t_other}}" in allowed and "{{proposal:t_other}}" not in allowed


def one_answer(data):
    """対処法の章が一つ（t_after）の回。"""
    chs = [
        {**c, "target_ids": ["t_after"]} if c["role"] == "recap" else c
        for c in data.plan["chapters"]
        if c["role"] != "coping_extra"
    ]
    return replace(data, plan={**data.plan, "chapters": chs})


def recap_questions(data):
    """答えをまとめる章で使える問いの記号と、要る問いの記号（種類・鍵）。"""
    recap = chapter(data, "recap")
    asked = {m for m in allowed_marks(recap, data) if m.startswith("{{question")}
    return asked, [(n.kinds[0], n.key) for n in needs(recap, data) if "question" in n.kinds[0]]


def test_recap_of_many_answers_has_no_question_marks(s_data):
    """答えが二つ以上の回の的の問いは、どれも答えの一つにしかかからないので、答えをまとめる章では
    使えず、要らない（はじめの章で立てた問いかけを、同じ言葉で言う）。答えは対処法の章の的すべて。"""
    for data in (s_data, with_layout(s_data, "scene", "now_first")):
        assert own_question(data) and recap_questions(data) == (set(), [])
    allowed = allowed_marks(chapter(s_data, "recap"), s_data)
    assert {"{{answer:t_after}}", "{{answer:t_other}}"} <= set(allowed)


def test_recap_reads_the_episodes_question(s_data):
    """問いの記号で言う回（入り方が「回の問いから」・答えが一つ）の、答えをまとめる章の問いは、回の
    問い（企画の thesis.target_id。ここでは t_after）だけ。続きまで要る（オーナーの見直し③）。"""
    assert s_data.plan["thesis"]["target_id"] == "t_after"
    both = {"{{question:t_after}}", "{{question2:t_after}}"}
    need = [("question", "t_after"), ("question2", "t_after")]
    asked = with_layout(s_data, "question")
    for data in (asked, one_answer(s_data), one_answer(asked)):
        assert not own_question(data) and recap_questions(data) == (both, need)
        why = [n.why for n in needs(chapter(data, "recap"), data) if "question" in n.kinds[0]]
        assert "{{question:t_after}}" in why[0] and "{{question2:t_after}}" in why[1]
    # 回の問いが 2 つ目の的でも、その的の問いだけ
    plan = {**asked.plan, "thesis": {**asked.plan["thesis"], "target_id": "t_other"}}
    marks_, need = recap_questions(replace(asked, plan=plan))
    assert marks_ == {"{{question:t_other}}", "{{question2:t_other}}"}
    assert need == [("question", "t_other"), ("question2", "t_other")]
    # 続きの無い的なら、続きは要らない
    data = copy.deepcopy(asked)
    data.targets["t_after"]["question_second"] = ""
    assert recap_questions(data)[1] == [("question", "t_after")]


def test_coping_needs_and_why(s_data):
    ns = needs(chapter(s_data, "coping"), s_data)
    got = {(n.kinds, n.key) for n in ns}
    assert {
        (("answer",), "t_after"),
        (("proposal",), "t_after"),
        (("finding_say",), "FN-s-why"),
        (("finding_src",), "FN-s-try"),
        (("senjin",), "SJ-m"),
        (("senjin_name",), "SJ-m"),
    } <= got
    answer = next(n for n in ns if n.kinds == ("answer",))
    assert answer.why == "答え（{{answer:t_after}}）をこの章の語りに入れる"
    assert "{{finding_say:FN-s-why}}" in allowed_marks(chapter(s_data, "coping"), s_data)
    extra = needs(chapter(s_data, "coping_extra"), s_data)
    # 先人も研究も無い章は、答えと提案だけ（問いは使ってよいが、要らない）
    assert [(n.kinds, n.key) for n in extra] == [
        (("answer",), "t_other"),
        (("proposal",), "t_other"),
    ]


def test_coping_may_start_from_the_answer(s_data):
    """対処法の章は、問いを読まずに答えから入ってよい（問いは画面の答えのカードに出る）。問いの記号は
    使える。前半を読んだら後半も読む決まりは、s_checks が見る。"""
    for role, tid in (("coping", "t_after"), ("coping_extra", "t_other")):
        ch = chapter(s_data, role)
        assert not [n for n in needs(ch, s_data) if n.kinds in (("question",), ("question2",))]
        allowed = allowed_marks(ch, s_data)
        assert {f"{{{{question:{tid}}}}}", f"{{{{question2:{tid}}}}}"} <= set(allowed)


def test_a_split_proposal_replaces_the_plain_one(s_data):
    """提案を短い文に分けた言い方のある的では、その記号だけを使う（無い的は今までの記号）。"""
    data = say_data(s_data)
    assert proposal_kind("t_after", data) == "proposal_say"
    assert proposal_kind("t_other", data) == proposal_kind("t_after", s_data) == "proposal"
    allowed = allowed_marks(chapter(data, "coping"), data)
    assert allowed["{{proposal_say:t_after}}"] == SAY and "{{proposal:t_after}}" not in allowed
    want = [n for n in needs(chapter(data, "coping"), data) if "提案" in n.why]
    assert [(n.kinds, n.key) for n in want] == [(("proposal_say",), "t_after")]
    assert want[0].why == "提案（{{proposal_say:t_after}}）を語りに入れる"
    extra = allowed_marks(chapter(data, "coping_extra"), data)
    assert "{{proposal:t_other}}" in extra and "{{proposal_say:t_other}}" not in extra
    # 記号の文は「。」で終わるので、そこで文が切れる
    r = resolver_for(data)
    assert len(sentences("こうしてみたい。{{proposal_say:t_after}}これでいい。", r)) == 3


HOW = "ドイツの学生に、残った仕事と週末の気持ちをたずねた研究がある。"


def with_how(data, *fids):
    """研究の「誰に何をしたか」の一文が確かめ済みの回。"""
    short = {**data.short, **{f"finding_how:{f}": SimpleNamespace(say_ja=HOW) for f in fids}}
    return replace(data, short=short)


def test_a_study_with_a_checked_how_line_is_told_in_three_sentences(s_data):
    """調べ方の一文が確かめ済みの研究は、三つの記号（誰に何を・発表した人と年・分かったこと）で話す。
    出典の記号は使えない（1 つの研究に、どちらか片方の話し方だけ）。"""
    ch = chapter(s_data, "study")
    assert finding_kinds("FN-s-study1", s_data) == ("finding_src", "finding_say")
    data = with_how(s_data, "FN-s-study1")
    assert how_ready("FN-s-study1", data) and not how_ready("FN-s-study2", data)
    assert finding_kinds("FN-s-study1", data) == ("finding_how", "finding_by", "finding_say")
    allowed = allowed_marks(ch, data)
    assert {m for m in allowed if "study1" in m} == {
        "{{finding_how:FN-s-study1}}",
        "{{finding_by:FN-s-study1}}",
        "{{finding_say:FN-s-study1}}",
    }
    assert {m for m in allowed if "study2" in m} == {
        "{{finding_src:FN-s-study2}}",
        "{{finding_say:FN-s-study2}}",
    }
    got = [(n.kinds[0], n.key) for n in needs(ch, data)]
    assert got == [
        ("finding_how", "FN-s-study1"),
        ("finding_by", "FN-s-study1"),
        ("finding_say", "FN-s-study1"),
        ("finding_say", "FN-s-study2"),
        ("finding_src", "FN-s-study2"),
    ]
    # 発表した人と年が台帳に無い研究は、一つの文のまま
    row = {**data.findings["FN-s-study1"], "year": ""}
    bare = replace(data, findings={**data.findings, "FN-s-study1": row})
    assert not how_ready("FN-s-study1", bare)


def test_unchecked_senjin_is_not_offered_or_needed(s_data):
    """オーナーが確かめていない先人の行は data.senjin に無い（Task 2）。章は先人の無い章と同じ。"""
    dropped = replace(s_data, senjin={})
    ch = chapter(dropped, "coping")
    assert ch["senjin_id"] == "SJ-m"
    assert not [m for m in allowed_marks(ch, dropped) if "SJ-m" in m]
    assert not [n for n in needs(ch, dropped) if n.key == "SJ-m"]
    kept = allowed_marks(chapter(s_data, "coping"), s_data)
    assert "{{senjin_who:SJ-m}}" in kept


def test_study_needs_each_finding_said_and_sourced(s_data):
    ch = copy.deepcopy(chapter(s_data, "coping_extra"))
    ch.update(role="study", finding_ids=["FN-s-why"])
    got = {(n.kinds, n.key) for n in needs(ch, s_data)}
    assert got == {(("finding_say",), "FN-s-why"), (("finding_src",), "FN-s-why")}
    assert set(allowed_marks(ch, s_data)) == {
        "{{finding_say:FN-s-why}}",
        "{{finding_src:FN-s-why}}",
    }


def test_story_marks(s_data):
    ch = copy.deepcopy(chapter(s_data, "story"))
    cid = ch["candidate_ids"][0]
    allowed = allowed_marks(ch, s_data)
    assert f"{{{{quote:{cid}}}}}" in allowed and f"{{{{title:{cid}}}}}" in allowed
    assert not any(m.startswith(("{{stat", "{{answer", "{{finding")) for m in allowed)
    assert [n.kinds for n in needs(ch, s_data)] == [("quote",)]
    assert allowed_marks(chapter(s_data, "ending"), s_data) == {}


def test_sentences_split_after_finding_say(s_data):
    text = "{{finding_src:FN-s-why}}の研究によると、{{finding_say:FN-s-why}}だから答えはこうだ。"
    ss = sentences(text, resolver_for(s_data))
    assert [s.marks for s in ss] == [
        [("finding_src", "FN-s-why"), ("finding_say", "FN-s-why")],
        [],
    ]
    assert ss[0].ai == "の研究によると、"
    assert ss[1].ai == "だから答えはこうだ。"
    assert ss[0].raw.endswith("{{finding_say:FN-s-why}}")


def test_sentences_punctuation_and_edges(s_data):
    r = resolver_for(s_data)
    ss = sentences("はい。本当？そうだ！\n  ", r)
    assert [s.raw for s in ss] == ["はい。", "本当？", "そうだ！"]
    # 記号の答えが「。」で終わるとき、続く「。」は前の文に付く。閉じ括弧も
    ss = sentences("{{finding_say:FN-s-why}}。（{{senjin_who:SJ-m}}）次へ。", r)
    assert [s.raw for s in ss] == [
        "{{finding_say:FN-s-why}}。",
        "（{{senjin_who:SJ-m}}）",
        "次へ。",
    ]
    assert sentences("", r) == []


def test_sentences_never_split_inside_brackets(s_data):
    """例え話の会話の「」『』の中では切らない（Ruling R8）。記号の答えが「。」で終わっても同じ。"""
    r = resolver_for(s_data)
    ss = sentences("Aさんは「お先に失礼します。」と言った。次だ。", r)
    assert [s.raw for s in ss] == ["Aさんは「お先に失礼します。」と言った。", "次だ。"]
    ss = sentences("そうだ。「{{senjin_who:SJ-m}}」と『本に。』書いた。", r)
    assert [s.raw for s in ss] == ["そうだ。", "「{{senjin_who:SJ-m}}」と『本に。』書いた。"]
    # 括弧が閉じていない段落は、括弧を見ずに切る（閉じ忘れで文を隠さない）
    ss = sentences("「あの。もう帰ります。", r)
    assert [s.raw for s in ss] == ["「あの。", "もう帰ります。"]


def test_sentences_never_split_inside_a_mark(s_data):
    r = resolver_for(s_data)
    # 答えが「。」で終わらない記号（stat_value）のあとでは切らない。解けない記号でも壊れない
    ss = sentences("{{stat_value:s_long@2018}}だった。{{finding_say:FN-nothing}}続く。", r)
    assert [s.raw for s in ss] == [
        "{{stat_value:s_long@2018}}だった。",
        "{{finding_say:FN-nothing}}続く。",
    ]


# --- 入り方（2026-12-20 オーナー 質問2。koten.plan.layout） ---------------------------------------


def with_layout(data, opening, order="past_first"):
    return replace(data, plan={**data.plan, "layout": {"opening": opening, "order": order}})


def test_question_opening_offers_and_needs_the_episodes_question(s_data):
    data = with_layout(s_data, "question")
    op = chapter(data, "opening")
    allowed = allowed_marks(op, data)
    assert "{{question:t_after}}" in allowed and "{{question2:t_after}}" in allowed
    assert allowed["{{question:t_after}}"] == data.targets["t_after"]["question_first"]
    assert "{{stat_move:s_long@2018~2025}}" in allowed  # 統計の名前と動きも使ってよい
    for m in ("{{answer:t_after}}", "{{proposal:t_after}}", "{{question:t_other}}"):
        assert m not in allowed, m
    ns = needs(op, data)
    assert [(n.kinds, n.key) for n in ns] == [
        (("question",), "t_after"),
        (("question2",), "t_after"),
    ]
    assert "{{question:t_after}}" in ns[0].why and "答えはまだ言わない" in ns[0].why


def test_question_opening_needs_no_second_half_when_the_target_has_none(s_data):
    data = copy.deepcopy(with_layout(s_data, "question"))
    data.targets["t_after"]["question_second"] = ""
    op = chapter(data, "opening")
    assert [n.kinds for n in needs(op, data)] == [("question",)]
    assert "{{question2:t_after}}" not in allowed_marks(op, data)


def test_scene_opening_needs_no_marks(s_data):
    data = with_layout(s_data, "scene", "now_first")
    op = chapter(data, "opening")
    assert needs(op, data) == []
    allowed = allowed_marks(op, data)
    assert allowed == allowed_marks(chapter(s_data, "opening"), s_data)  # 名前と動きは使える
    assert not [m for m in allowed if m.startswith("{{question")]


def test_numbers_and_old_plans_keep_the_opening_marks(s_data):
    op = chapter(s_data, "opening")
    assert s_data.plan["layout"] == {"opening": "numbers", "order": "past_first"}
    old = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "layout"})
    for data in (s_data, old, with_layout(s_data, "numbers", "now_first")):
        assert [(n.kinds, n.key) for n in needs(op, data)] == [(("stat_move",), "")]
        assert allowed_marks(op, data) == allowed_marks(op, s_data)
