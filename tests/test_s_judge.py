"""形式 S の判定役（koten.script.s_judge と prompts/judge_v8.md）。"""

# ruff: noqa: F811
from __future__ import annotations

import json

import pytest

from koten.config import REPO_ROOT
from koten.llm import load_prompt
from koten.script.gates import resolver_for
from koten.script.s_judge import JUDGE, PROBLEMS, S_JUDGE_SCHEMA, SJudge, s_verdict
from koten.script.s_marks import sentences
from koten.script.s_writer import PREVIOUS_MAX, _previous
from tests.test_placeholders_s import _targets_by_tier, load, planned, s_data, s_env  # noqa: F401
from tests.test_s_checks import GOOD, chapter_with

PROMPTS = REPO_ROOT / "prompts"
EXTRA = "仕事が終わらない日は、夜まで続くのかもしれない。"


class FakeJudge:
    name = "fake-judge"

    def __init__(self, answer=None, raw=None):
        self.answer = answer
        self.raw = raw
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.schemas: list = []

    def complete(self, system, user, schema=None):
        self.systems.append(system)
        self.prompts.append(user)
        self.schemas.append(schema)
        if self.raw is not None:
            return self.raw
        return json.dumps(self.answer or {"sentences": []}, ensure_ascii=False)


def ai_count(ch, data):
    r = resolver_for(data)
    return sum(
        1
        for s in ch["segments"]
        if s["kind"] == "narration"
        for x in sentences(s["text"], r)
        if x.ai
    )


def all_ok(ch, data):
    return {"sentences": [{"n": n, "problems": []} for n in range(1, ai_count(ch, data) + 1)]}


def test_judge_sends_only_ai_sentences(s_data):
    ch = chapter_with(s_data, "study", GOOD["study"] + "\n" + EXTRA)
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(ch, s_data, previous_text="")
    p = j.prompts[-1]
    assert f"{ai_count(ch, s_data)}. {EXTRA}" in p
    assert f"{ai_count(ch, s_data) + 1}." not in p
    assert j.schemas[-1] == S_JUDGE_SCHEMA


def test_inserted_text_is_bracketed(s_data):
    ch = chapter_with(s_data, "study", GOOD["study"])
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(ch, s_data, previous_text="")
    assert "〔" in j.prompts[-1] and "{{" not in j.prompts[-1].split("番号つきの文")[1]


def test_judge_lists_marks_findings_and_stats(s_data):
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(chapter_with(s_data, "study", GOOD["study"]), s_data, previous_text="")
    assert "差し込まれる文の一覧" in j.prompts[-1]
    r = resolver_for(s_data)
    for kind in ("finding", "finding_pop", "finding_limits"):
        assert r.resolve(f"{{{{{kind}:FN-s-study1}}}}") in j.prompts[-1]
    SJudge(j, PROMPTS).judge(
        chapter_with(s_data, "stats_now", GOOD["stats_now"]), s_data, previous_text=""
    )
    assert resolver_for(s_data).resolve("{{stat:s_stress@2025}}") in j.prompts[-1]


def test_judge_sends_original_for_story(s_data):
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(chapter_with(s_data, "story", GOOD["story"]), s_data, previous_text="")
    c = s_data.candidates["aozora:101#1/q1"]
    assert c["quote_text"] in j.prompts[-1] and c["context_text"] in j.prompts[-1]


def test_previous_is_capped(s_data):
    """前の章までの語りは、書き手と同じ字数（s_writer.PREVIOUS_MAX）まで、古い方から切る。"""
    j = FakeJudge()
    prev = "古" * 7000 + "新"
    SJudge(j, PROMPTS).judge(
        chapter_with(s_data, "ending", GOOD["ending"]), s_data, previous_text=prev
    )
    p = j.prompts[-1]
    assert "新" in p and p.count("古") == PREVIOUS_MAX - 2  # 頭の「…」と終わりの「新」の分


def test_all_ok_passes(s_data):
    ch = chapter_with(s_data, "coping", GOOD["coping"])
    assert SJudge(FakeJudge(all_ok(ch, s_data)), PROMPTS).judge(ch, s_data, previous_text="") == []


def test_adds_action_is_an_issue(s_data):
    ch = chapter_with(s_data, "coping", GOOD["coping"])
    ans = all_ok(ch, s_data)
    ans["sentences"][0]["problems"] = ["adds_action"]
    issues = SJudge(FakeJudge(ans), PROMPTS).judge(ch, s_data, previous_text="")
    first = next(x for x in sentences(ch["segments"][1]["text"], resolver_for(s_data)) if x.ai)
    head = resolver_for(s_data).resolve(first.raw)[:40]
    assert issues == [f"{JUDGE}1文目「{head}」：提案に無い行いを足している"]


def test_missing_answer_is_an_issue(s_data):
    ch = chapter_with(s_data, "coping", GOOD["coping"])
    ans = all_ok(ch, s_data)
    ans["sentences"] = ans["sentences"][1:]
    assert SJudge(FakeJudge(ans), PROMPTS).judge(ch, s_data, previous_text="") == [
        f"{JUDGE}1文目の答えが無い"
    ]


def test_unreadable_answer_is_an_issue(s_data):
    ch = chapter_with(s_data, "coping", GOOD["coping"])
    j = FakeJudge(raw="JSON ではない")
    assert SJudge(j, PROMPTS).judge(ch, s_data, previous_text="") == [
        f"{JUDGE}判定役の答えを読めなかった"
    ]
    assert len(j.prompts) == 3


def test_verdict_ignores_unknown_problem_and_formats_all():
    from koten.script.s_marks import Sentence

    sents = [Sentence(raw="{{x}}", ai=""), Sentence(raw="あ。", ai="あ。")]
    got = {"sentences": [{"n": 1, "problems": ["promise", "bogus"]}]}
    assert s_verdict(sents, got) == [f"{JUDGE}1文目「あ。」：{PROBLEMS['promise']}"]


def test_problems_match_schema():
    items = S_JUDGE_SCHEMA["properties"]["sentences"]["items"]["properties"]["problems"]["items"]
    assert set(items["enum"]) == set(PROBLEMS) and len(PROBLEMS) == 11


@pytest.mark.parametrize(
    "word",
    ["研究でも確かめられた", "漱石は見抜いていた", "興味深い研究だ", "それでも", "私の考え"],
)
def test_system_prompt_has_stop_examples(word):
    assert word in load_prompt(PROMPTS, "judge_v8")[0]


def test_system_prompt_has_broader_group_example():
    s = load_prompt(PROMPTS, "judge_v8")[0]
    assert "見出しが" in s and "多くの日本人" in s


def test_nameless_people_around_the_parable_person_are_not_a_problem():
    """あとの章で初めて出す人物には断りを足せない（検査が、いまの数字の章のほかで止める）。
    書き手は例え話の人物のまわりの名前の無い人で描くので、判定役はそれを止めない。"""
    s = load_prompt(PROMPTS, "judge_v8")[0]
    allowed = s.split("問題としないもの")[1].split("迷うときは")[0]
    assert (
        "- いまの数字の章で出した例え話の人物のまわりの、名前の無い人（上司・同僚・家族など）"
        "を出す文" in allowed
    )


# --- 最後の見直しの直し（I1・M2） -------------------------------------------------------------


@pytest.mark.parametrize("role", ["ending", "story"])
def test_ending_and_story_judge_sees_the_proposals(s_data, role):
    """おわりの章と物語の章は使える記号が無くても、判定役の一覧に回の提案を載せる（例え話の人物が
    提案どおりにする場面と「私の考え」を、提案に無い行いの足しで見られるように）。"""
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(chapter_with(s_data, role, GOOD[role]), s_data, previous_text="")
    listing = j.prompts[-1].split("差し込まれる文の一覧（確かめ済みの本文）：")[1]
    listing = listing.split("物語の原文と前後の文脈：")[0]
    proposals = [
        s_data.targets[c["target_id"]]["proposal"]["text"]
        for c in s_data.plan["chapters"]
        if c["role"] in ("coping_work", "coping", "coping_extra")
    ]
    assert len(proposals) == 2
    for p in proposals:
        assert f"- 回の提案：{p}" in listing
    assert listing.index(proposals[0]) < listing.index(proposals[1])  # 章の順
    assert "（なし）" not in listing


def test_judge_keeps_the_parable_introduction_the_writer_saw(s_data):
    """書き手が読んだ前の章（例え話の人物を出した章）は、判定役にも渡す（4,000 字で切ると、
    おわりの章で例え話の人物が「例え話と分からない形」に見えてしまう）。"""
    r = resolver_for(s_data)
    intro = chapter_with(s_data, "stats_now", GOOD["stats_now"])
    later = chapter_with(s_data, "study", GOOD["study"] + "\n" + "夜の場面が続く。" * 600)
    previous = _previous([intro, later], r)
    assert 4000 < len(previous) <= PREVIOUS_MAX
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(
        chapter_with(s_data, "ending", GOOD["ending"]), s_data, previous_text=previous
    )
    assert "Aさんという会社員がいるとしよう" in j.prompts[-1]


# --- 例え話の人物の場面の食い違い（オーナーの見直し④） ------------------------------------------


def test_judge_prompt_lists_scene_mismatch(s_data):
    """判定役は、例え話の人物の場所・時・したことが前の章と食い違うかを、渡した前の章までの語りと
    比べて見る（前の章で「台所で食器を洗っているとき」の声を、おわりの章で「帰りの電車で」と
    言うなど）。"""
    assert PROBLEMS["scene_mismatch"] == (
        "例え話の人物の場所・時・したことが、前の章で描いたことと食い違う"
    )
    system = load_prompt(PROMPTS, "judge_v8")[0]
    assert "- scene_mismatch：例え話の人物の場所・時・したことが、前の章で描いたことと食い違う" in (
        system
    )
    assert "台所で食器を洗っているとき" in system and "帰りの電車で" in system
    j = FakeJudge()
    prev = "Aさんは、台所で食器を洗っているとき、自分を責める声を聞いた。"
    SJudge(j, PROMPTS).judge(
        chapter_with(s_data, "ending", GOOD["ending"]), s_data, previous_text=prev
    )
    assert prev in j.prompts[-1]
    assert "場面が食い違わないか" in j.prompts[-1]


def test_scene_mismatch_is_an_issue(s_data):
    ch = chapter_with(s_data, "ending", GOOD["ending"])
    ans = all_ok(ch, s_data)
    ans["sentences"][0]["problems"] = ["scene_mismatch"]
    issues = SJudge(FakeJudge(ans), PROMPTS).judge(ch, s_data, previous_text="")
    assert issues == [
        f"{JUDGE}1文目「Aさんの次の月曜日は、紙に書き出すところから始まる。」："
        "例え話の人物の場所・時・したことが、前の章で描いたことと食い違う"
    ]


def test_judge_v8_stops_a_hypothetical_retold_as_done():
    """前の章の「Aさんなら〜」をその日にしたことのように書く文は scene_mismatch、提案で物事が
    うまく運んだと書く文は promise（Mac の報告 2026-12-14）。"""
    s = load_prompt(PROMPTS, "judge_v8")[0]
    mismatch = next(line for line in s.splitlines() if line.startswith("- scene_mismatch"))
    assert "Aさんなら" in mismatch and "場所・時の食い違いは" in mismatch
    assert "次の日にその提案を実際にする場面は、この仮の話の問題にはしない" in mismatch
    promise = next(line for line in s.splitlines() if line.startswith("- promise"))
    assert "手が動いた" in promise and "仕事が片づいた" in promise
    assert "プログラムの検査が止める" in s.split("問題としないもの")[1]


def test_judge_v8_names_era_additions_and_passes_word_reuse_bridges():
    """橋渡しは記号の文の言葉だけなら通し、時代・物の言い足しは止める（Mac の報告 2026-12-15）。"""
    s = load_prompt(PROMPTS, "judge_v8")[0]
    fact = next(line for line in s.splitlines() if line.startswith("- fact_unsupported"))
    assert "ずいぶん昔に生きた一人" in fact
    assert "似た紙が、遠い昔の机の上にもあった" in fact
    allowed = s.split("問題としないもの")[1].split("迷うときは")[0]
    assert "Aさんの手元にも、よく似た帳面がある。" in allowed
    assert "名前の記号で人を出すと言うだけの前置き" in s
    assert "昔の人の時代・場所・持ち物・行いを、記号の文に無い言葉で足していれば" in s
