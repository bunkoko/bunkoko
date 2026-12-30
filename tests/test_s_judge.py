"""形式 S の判定役（koten.script.s_judge と prompts/judge_v14.md）。

決まりの文は、s_data の企画の例え話の人物（台帳の先頭 P01）を差し込んだ system（SYSTEM）で見る。
"""

# ruff: noqa: F811
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.llm import fill, load_prompt
from koten.plan.persona import load_personas, persona_line
from koten.script.gates import resolver_for
from koten.script.s_judge import (
    BASE_PROBLEMS,
    JUDGE,
    PROBLEMS,
    S_JUDGE_SCHEMA,
    SJudge,
    s_verdict,
)
from koten.script.s_marks import sentences
from koten.script.s_writer import PREVIOUS_MAX, _previous
from tests.test_placeholders_s import _targets_by_tier, load, planned, s_data, s_env  # noqa: F401
from tests.test_s_checks import GOOD, chapter_with

PROMPTS = REPO_ROOT / "prompts"
PERSONA = load_personas(DEFAULT_CONFIG_DIR)[0]  # s_data の企画の例え話の人物（P01）
NAME = PERSONA["name"]
RAW_SYSTEM = load_prompt(PROMPTS, "judge_v14")[0]
SYSTEM = fill(RAW_SYSTEM, persona_name=NAME, persona_job=PERSONA["job"])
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
    assert set(items["enum"]) == set(BASE_PROBLEMS) and len(BASE_PROBLEMS) == 15
    assert set(PROBLEMS) - set(BASE_PROBLEMS) == {
        "listener_claim",
        "listener_off",
        "saying_overreach",
    }


@pytest.mark.parametrize(
    "word",
    ["研究でも確かめられた", "漱石は見抜いていた", "興味深い研究だ", "それでも", "私の考え"],
)
def test_system_prompt_has_stop_examples(word):
    assert word in SYSTEM


def test_system_prompt_has_broader_group_example():
    s = SYSTEM
    assert "見出しが" in s and "多くの日本人" in s


def test_nameless_people_around_the_parable_person_are_not_a_problem():
    """あとの章で初めて出す人物には断りを足せない（検査が、いまの数字の章のほかで止める）。
    書き手は例え話の人物のまわりの名前の無い人で描くので、判定役はそれを止めない。"""
    s = SYSTEM
    allowed = s.split("問題としないもの")[1].split("迷うときは")[0]
    assert (
        "- 例え話の人物を出した章（いまの数字の章か、人の一場面から入る回のはじめの章）で出した、"
        "その人のまわりの名前の無い人（上司・同僚・家族など）を出す文" in allowed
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
    assert f"{NAME}という{PERSONA['job']}がいるとしよう" in j.prompts[-1]


# --- 例え話の人物の場面の食い違い（オーナーの見直し④） ------------------------------------------


def test_judge_prompt_lists_scene_mismatch(s_data):
    """判定役は、例え話の人物の場所・時・したことが前の章と食い違うかを、渡した前の章までの語りと
    比べて見る（前の章で「台所で食器を洗っているとき」の声を、おわりの章で「帰りの電車で」と
    言うなど）。"""
    assert PROBLEMS["scene_mismatch"] == (
        "例え話の人物の場所・時・したことが、前の章で描いたことと食い違う"
    )
    system = SYSTEM
    assert "- scene_mismatch：例え話の人物の場所・時・したことが、前の章で描いたことと食い違う" in (
        system
    )
    assert "台所で食器を洗っているとき" in system and "帰りの電車で" in system
    j = FakeJudge()
    prev = f"{NAME}は、台所で食器を洗っているとき、自分を責める声を聞いた。"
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
        f"{JUDGE}1文目「{NAME}の次の月曜日は、紙に書き出すところから始まる。」："
        "例え話の人物の場所・時・したことが、前の章で描いたことと食い違う"
    ]


def test_judge_v9_stops_a_hypothetical_retold_as_done():
    """前の章の「（呼び名）なら〜」をその日にしたことのように書く文は scene_mismatch、提案で物事が
    うまく運んだと書く文は promise（Mac の報告 2026-12-14）。"""
    s = SYSTEM
    mismatch = next(line for line in s.splitlines() if line.startswith("- scene_mismatch"))
    assert f"{NAME}なら" in mismatch and "場所・時の食い違いは" in mismatch
    assert "次の日にその提案を実際にする場面は、この仮の話の問題にはしない" in mismatch
    promise = next(line for line in s.splitlines() if line.startswith("- promise"))
    assert "手が動いた" in promise and "仕事が片づいた" in promise
    assert "プログラムの検査が止める" in s.split("問題としないもの")[1]


def test_judge_v9_names_era_additions_and_passes_word_reuse_bridges():
    """橋渡しは記号の文の言葉だけなら通し、時代・物の言い足しは止める（Mac の報告 2026-12-15）。"""
    s = SYSTEM
    fact = next(line for line in s.splitlines() if line.startswith("- fact_unsupported"))
    assert "ずいぶん昔に生きた一人" in fact
    assert "似た紙が、遠い昔の机の上にもあった" in fact
    allowed = s.split("問題としないもの")[1].split("迷うときは")[0]
    assert f"{NAME}の手元にも、よく似た帳面がある。" in allowed
    assert "名前の記号で人を出すと言うだけの前置き" in s
    assert "昔の人の時代・場所・持ち物・行いを、記号の文に無い言葉で足していれば" in s


# --- 例え話の人物（2026-12-20 オーナー 質問3。judge_v9） -----------------------------------------


def test_judge_gets_the_persona_and_a_filled_system(s_data):
    persona = s_data.plan["persona"]
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(
        chapter_with(s_data, "ending", GOOD["ending"]), s_data, previous_text=""
    )
    assert f"\nこの回の例え話の人物：{persona_line(persona)}\n" in j.prompts[-1]
    assert persona["age"] not in j.prompts[-1]  # 年代は渡さない
    assert j.systems[-1] == SYSTEM and "{persona_" in RAW_SYSTEM
    assert "{persona_" not in SYSTEM and "会社員" not in SYSTEM
    assert f"今回は、ある{PERSONA['job']}の一日を思い浮かべながら考える。" in SYSTEM


def test_judge_v9_scene_mismatch_and_allowed_details():
    mismatch = next(x for x in SYSTEM.splitlines() if x.startswith("- scene_mismatch"))
    assert (
        "この回の例え話の人物（user の「この回の例え話の人物」）の仕事・暮らしの様子と" in mismatch
    )
    assert "人物が保育士なのに、会社の会議の場面を、その人の仕事として描く" in mismatch
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert (
        "- この回の例え話の人物の行に書いていない家族・持ち物・場面を、その人の仕事と暮らしの様子に"
        "食い違わない範囲で描く文。" in allowed
    )
    assert load_prompt(PROMPTS, "judge_v9")[1].startswith(
        "章：「{chapter_title}」（{role}）\n\nこの回の例え話の人物：{persona}\n"
    )


def test_judge_refuses_a_plan_without_persona(s_data):
    from dataclasses import replace

    bare = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "persona"})
    j = FakeJudge()
    with pytest.raises(ValueError, match="例え話の人物"):
        SJudge(j, PROMPTS).judge(
            chapter_with(bare, "ending", GOOD["ending"]), bare, previous_text=""
        )
    assert j.prompts == []


# --- 入り方とあいまいな言い方（2026-12-20 オーナー。judge_v10） -----------------------------------


def test_judge_v10_names_vague_references_and_early_answers():
    vague = next(x for x in SYSTEM.splitlines() if x.startswith("- vague_reference"))
    assert "「元の資料」「ある調査」「いろいろな調査で」「昔からよく言われるように」" in vague
    assert "押しつけない言い方（「〜のではないだろうか」）" in vague
    assert "例え話の入り（「たとえば〜がいるとしよう」）は問題でない" in vague
    early = next(x for x in SYSTEM.splitlines() if x.startswith("- early_answer"))
    assert "はじめの章で、この回の問いの答え" in early
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert "入り方が「人の一場面から」の回は、はじめの章で例え話の断りとともに人物を出す" in allowed
    assert "断りが無くても parable_unmarked ではない" in allowed
    for key in BASE_PROBLEMS:  # 猫の 2 つはコードの文（S_LISTENER_JUDGE_NOTE）が説明する
        assert f"- {key}：" in SYSTEM, key  # どの問題の鍵も判定役に説明してある


def test_opening_judge_sees_the_answers_and_the_layout(s_data):
    """はじめの章は、答えを先に言っていないか（early_answer）を見るため、回の答えと提案を一覧に
    載せる。判定役には、この回の入り方も渡す（人の一場面から入る回の人物の出し方を見るため）。"""
    data = replace(
        s_data, plan={**s_data.plan, "layout": {"opening": "scene", "order": "now_first"}}
    )
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(chapter_with(data, "opening", GOOD["opening"]), data, previous_text="")
    prompt = j.prompts[-1]
    listing = prompt.split("差し込まれる文の一覧（確かめ済みの本文）：")[1]
    listing = listing.split("物語の原文と前後の文脈：")[0]
    coping = [
        c for c in data.plan["chapters"] if c["role"] in ("coping_work", "coping", "coping_extra")
    ]
    for c in coping:
        assert f"- 回の答え：{data.targets[c['target_id']]['answer']}" in listing
        assert f"- 回の提案：{data.targets[c['target_id']]['proposal']['text']}" in listing
    assert "\nこの回の入り方：人の一場面から／数字の順：今を見てから昔と比べる\n" in prompt
    assert "{layout}" not in prompt
    # ほかの章（いまの数字の章）には回の答えを載せない
    SJudge(j, PROMPTS).judge(
        chapter_with(data, "stats_now", GOOD["stats_now"]), data, previous_text=""
    )
    assert "回の答え：" not in j.prompts[-1]


def test_judge_v10_does_not_call_the_guide_examples_vague():
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert "「数字と、昔の人の言葉と、一つの物語で考えていく。」" in allowed
    assert "「ここで、ある一日を思い浮かべてみてほしい。」" in allowed


@pytest.mark.parametrize(
    ("key", "words"),
    [
        ("vague_reference", "指すものがあいまいな言い方がある（何を指すかを名前で書く）"),
        ("early_answer", "はじめの章で答えを先に言っている"),
        (
            "expert_advice",
            "健康・お金・法律・政治の助言をしているか、語り手が専門家や経験者のふりをしている",
        ),
        (
            "unsupported_claim",
            "語り手の考えの文が、確かめていない事実（人の体や心の仕組み・会社・世の中・時代）を事実として"
            "言い切っている（考えだと分かる言い方にするか、見る人が手元で確かめられることに変える）",
        ),
    ],
)
def test_new_problems_are_issues(s_data, key, words):
    ch = chapter_with(s_data, "ending", GOOD["ending"])
    ans = all_ok(ch, s_data)
    ans["sentences"][0]["problems"] = [key]
    issues = SJudge(FakeJudge(ans), PROMPTS).judge(ch, s_data, previous_text="")
    assert issues == [
        f"{JUDGE}1文目「{NAME}の次の月曜日は、紙に書き出すところから始まる。」：{words}"
    ]


def test_judge_v11_names_expert_advice():
    """2026-12-27 オーナー 質問3：健康・お金・法律・政治の助言と、専門家のふりを止める。
    確かめ済みの文の紹介・提案・人物の暮らしの描写は止めない。"""
    advice = SYSTEM.split("- expert_advice：")[1].split("問題としないもの")[0]
    for word in ("健康", "お金", "法律", "政治", "病名や体の状態を言い当てる", "ふりをする"):
        assert word in advice, word
    assert "「これは私の考えだが」のような押しつけない言い方を付けても" in advice
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert allowed.count("expert_advice にしない") == 2
    assert "一覧の提案を語り手の考えとして話す文" in allowed
    assert "見る人に勧めずに描くだけの文" in allowed


def test_judge_stops_unchecked_facts_but_not_thoughts():
    """2026-12-28 オーナーが「はい」と言った話し方（語り手の考えを三割ほどに）に合わせる：考えに
    混ざった、確かめていない事実を止め、考え・身近な例・反対の声への答え・道しるべは止めない。"""
    claim = next(x for x in SYSTEM.splitlines() if x.startswith("- unsupported_claim："))
    for word in ("人の体や心の仕組み", "会社", "世の中", "時代の移り変わり"):
        assert word in claim, word
    assert "「人の頭は、終わっていないことほど覚えている。」" in claim
    assert "誰でも手元で確かめられること" in claim
    assert "考えの言い方を付けても、体や心の仕組みを説明する文" in claim
    opinion = next(x for x in SYSTEM.splitlines() if x.startswith("- research_opinion："))
    assert "研究のあとで、私たちの毎日について話す文は、これに当たらない" in opinion
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert "「私たち」で話す、語り手の考えの文" in allowed
    assert "毎日の場面で思い浮かべる身近な例" in allowed
    assert "見る人が言いたくなる反対の声を先に言い、認めてから答える文" in allowed
    assert "はじめの章で答えの数だけを言うのは early_answer にしない" in allowed
    assert "同じ向きで、動きを短く言い直す文" in allowed


def test_the_approved_sample_uses_only_what_the_judge_allows():
    """判定役が「問題としない」と挙げる文の例は、オーナーが「いい感じ」と言った見本にある文。"""
    sample = (REPO_ROOT / "docs/research/2026-12-28-script-compare/sample.md").read_text("utf-8")
    for text in (
        "思い当たる人もいるだろう。",
        "私の答えを三つ、順番に話していく。",
        "一つ目の答えはこうだ。",
        "長く働く人は減った。",
    ):
        assert text in SYSTEM and text in sample, text


def test_judge_stops_changed_conditions_and_meanings():
    """2026-12-30 の読み直し：提案の条件が似た別の言葉に替わる文と、昔の人のしたことを別の意味で使う
    文を止める。昔の人の話と答えのつながりを言う文・原文を読むと知らせる文は止めない。"""
    action = next(x for x in SYSTEM.splitlines() if x.startswith("- adds_action："))
    assert "似た別の言葉に替え" in action and "「外してよい分だけ外す」" in action
    fact = next(x for x in SYSTEM.splitlines() if x.startswith("- fact_unsupported："))
    assert "別の意味で使う" in fact and "立ち戻る" in fact
    allowed = SYSTEM.split("問題としないもの")[1].split("迷うときは")[0]
    assert "どこでつながるのかを" in allowed
    assert "そのときの場面を、原文のまま読む。" in allowed
    assert "ここまでが、小説の文である。" in allowed


def test_script_defaults_are_v18_and_judge_v14():
    from koten.config import load_settings
    from koten.script.writer import ScriptConfig

    assert ScriptConfig().s_prompt == "script_v18"
    assert ScriptConfig().s_judge_prompt == "judge_v14"
    script = load_settings(DEFAULT_CONFIG_DIR / "settings.toml").section("script")
    assert script["s_prompt"] == "script_v18" and script["s_judge_prompt"] == "judge_v14"
    j = FakeJudge()
    assert SJudge(j, PROMPTS).system == RAW_SYSTEM  # SJudge の既定も judge_v14


# ---- 聞き手の猫の文（listener）。猫の文を番号つきで見せる ----
def _with_cat(ch, text="えっ、そうなの？"):
    """語り・猫・語りの並びにした章（猫の段を 2 つ目の語りの前に差し込む）。"""
    segs = list(ch["segments"])
    idx = next(i for i, s in enumerate(segs) if s["kind"] == "narration")
    cat = {"seg_id": f"{ch['chapter_id']}-l1", "kind": "listener", "slot": "open", "text": text}
    return {**ch, "segments": segs[: idx + 1] + [cat] + segs[idx + 1 :]}


def _cat_chapter(s_data):
    ch = chapter_with(s_data, "study", "仕事が終わらない日は続く。\n帰る時間が遅くなる。")
    return _with_cat(ch)  # 語り 1 文・猫 1 文・語り 1 文


def test_judge_input_unchanged_without_listener(s_data):
    from koten.script.s_judge import S_LISTENER_JUDGE_NOTE

    ch = chapter_with(s_data, "study", GOOD["study"] + "\n" + EXTRA)
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(ch, s_data, previous_text="")
    assert S_LISTENER_JUDGE_NOTE not in j.prompts[-1] and "猫：" not in j.prompts[-1]
    assert j.schemas[-1] == S_JUDGE_SCHEMA
    enum = j.schemas[-1]["properties"]["sentences"]["items"]["properties"]["problems"]["items"][
        "enum"
    ]
    assert not [k for k in enum if k.startswith("listener_")]


def test_judge_numbers_listener_lines(s_data):
    from koten.script.s_judge import S_LISTENER_JUDGE_NOTE

    ch = _cat_chapter(s_data)
    before = json.dumps(S_JUDGE_SCHEMA, sort_keys=True)
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(ch, s_data, previous_text="")
    p = j.prompts[-1]
    assert "\n2. 猫：えっ、そうなの？\n3. " in p
    assert p.endswith(S_LISTENER_JUDGE_NOTE) or S_LISTENER_JUDGE_NOTE in p
    enum = j.schemas[-1]["properties"]["sentences"]["items"]["properties"]["problems"]["items"][
        "enum"
    ]
    assert "listener_claim" in enum and "listener_off" in enum
    assert json.dumps(S_JUDGE_SCHEMA, sort_keys=True) == before  # 元の schema は変えない


def test_listener_problem_only_on_cat_lines(s_data):
    ch = _cat_chapter(s_data)
    ans = {
        "sentences": [
            {"n": 1, "problems": ["listener_claim"]},
            {"n": 2, "problems": ["listener_off"]},
            {"n": 3, "problems": []},
        ]
    }
    issues = SJudge(FakeJudge(ans), PROMPTS).judge(ch, s_data, previous_text="")
    assert issues == [f"{JUDGE}2文目「えっ、そうなの？」：{PROBLEMS['listener_off']}"]


def test_narration_problems_are_dropped_on_cat_lines():
    from koten.script.s_marks import Sentence

    sents = [Sentence(raw="えっ。", ai="えっ。")]
    got = {"sentences": [{"n": 1, "problems": ["promise", "listener_claim"]}]}
    assert s_verdict(sents, got, listener=frozenset({1})) == [
        f"{JUDGE}1文目「えっ。」：{PROBLEMS['listener_claim']}"
    ]


def test_narration_keys_on_cat_lines_become_listener_claim():
    from koten.script.s_marks import Sentence

    sents = [Sentence(raw="えっ。", ai="えっ。")]
    got = {"sentences": [{"n": 1, "problems": ["promise", "fact_unsupported", "listener_off"]}]}
    assert s_verdict(sents, got, listener=frozenset({1})) == [
        f"{JUDGE}1文目「えっ。」：{PROBLEMS['listener_claim']}",
        f"{JUDGE}1文目「えっ。」：{PROBLEMS['listener_off']}",
    ]
    from koten.script.s_judge import S_LISTENER_JUDGE_NOTE

    assert "効き目を約束" in S_LISTENER_JUDGE_NOTE
