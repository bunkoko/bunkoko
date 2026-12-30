"""形式 S の台本の書き手（koten.script.s_writer と prompts/script_v18.md）。

企画と鍵は tests/test_placeholders_s.py の s_data（ch0 opening・ch1 stats_past・ch2 stats_now・
ch3 study・ch4 coping：t_after・ch5 coping_extra：t_other・ch6 recap・ch7 story・ch8 ending）。
計画の見本の鍵（ch5・t_other・c1・T_OTHER）は、fixture の鍵に置き換えた。偽の書き手は、プロンプトの
「これから書く章：chN（役）」を読み、役ごとに tests/test_s_checks.py の GOOD の段落を返す。
プロンプトの決まりと章の書き方の手本は、s_data の企画の例え話の人物（台帳の先頭 P01。前の回の無い
企画が選ぶ人）の呼び名と仕事を差し込んだ文で見る（SYSTEM・GUIDE・COPING）。
"""

# ruff: noqa: F811
from __future__ import annotations

import csv
import json
import re
from dataclasses import replace

import pytest
import yaml

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.llm import fill, load_prompt
from koten.plan.persona import load_personas, persona_line
from koten.plan.targets import EFFECT_WORDS, POLITE_END
from koten.script import gates
from koten.script.gates import resolver_for
from koten.script.placeholders import (
    FINDING_KINDS,
    PLACEHOLDER,
    SENJIN_KINDS,
    STAT_KINDS,
    THESIS_KINDS,
    marks,
)
from koten.script.run import schema_errors
from koten.script.s_checks import (
    BREATH_MAX,
    CALL_TO_TRY,
    COPY_PUNCT,
    COPY_RUN,
    NARRATOR,
    OLD_TIME_WORDS,
    PARABLE_INTRO,
    SLEEP_WORDS,
    STILL,
    s_chapter_issues,
)
from koten.script.s_listener import S_LISTENER_GUIDE, listener_guide
from koten.script.s_marks import allowed_marks, episode_answers, mark, needs
from koten.script.s_writer import (
    _COPING,
    FIRST_SCENES,
    OTHER_SCENES,
    OWN_SCENES,
    PROPOSAL_GUIDES,
    S_CHAPTER_SCHEMA,
    S_FALLBACK_QUESTION,
    S_OPENING_GUIDES,
    S_ROLE_GUIDE,
    S_ROLE_TITLES,
    S_SCHEMA_VERSION,
    STORY_GUIDE_WITHOUT_ROWS,
    SWriter,
    recap_guide,
)
from koten.script.writer import ScriptConfig
from koten.shortlines import CHANGE_WORDS
from tests.s_fixture import T_LONELY, T_OTHER, TRY_TEXT
from tests.test_placeholders_s import (  # noqa: F401
    _targets_by_tier,
    load,
    planned,
    s_data,
    s_env,
    say_data,
)
from tests.test_s_checks import (
    ASKED,
    ASKED_MARKS,
    GOOD,
    QUOTE,
    STUDY2,
    THREE,
    chapter_with,
    three_data,
)

PROMPTS = REPO_ROOT / "prompts"
PERSONA = load_personas(DEFAULT_CONFIG_DIR)[0]  # s_data の企画の例え話の人物（P01）
NAME = PERSONA["name"]
NUMERALS = {35: "三十五"}  # プロンプトは数を漢数字で書く
# s_data の企画の答えは 2 つ
ANSWERS_LINE = "まず数字を見て、それから私の答えを二つ、順番に話していく。"
# 対処法の章が何番目の答えか（coping_work は ch4 の役を替えて見る。coping_work_data）
ANSWER_NO = {
    "coping_work": "一つ目の答え",
    "coping": "一つ目の答え",
    "coping_extra": "二つ目の答え",
}


def slots(role=""):
    return {
        "persona_name": NAME,
        "persona_job": PERSONA["job"],
        "answers_line": ANSWERS_LINE,
        "answer_no": ANSWER_NO.get(role, "私の答え"),
        "proposal_guide": "".join(PROPOSAL_GUIDES.values()),  # どちらの話し方の手本も見る
    }


RAW_SYSTEM = load_prompt(PROMPTS, "script_v18")[0]
SYSTEM = fill(RAW_SYSTEM, **slots())  # プロンプトの決まり（system。人物を差し込んだ文）
# 章の書き方（差し込んだ文）
GUIDE = {role: fill(g, **slots(role)) for role, g in S_ROLE_GUIDE.items()}
COPING = fill(_COPING, **slots("coping"))
CID = "aozora:101#1/q1"  # 物語の候補（QUOTE の鍵）
SAY_PROPOSAL = "私なら、こんなふうにしてみたい。{{proposal_say:t_after}}"
TITLES = {  # 見本 5 版の見出し（偽の書き手が返す）
    "opening": "仕事が終わらないのはなぜか",
    "stats_past": "時間は本当に減ったのか",
    "stats_now": "それでも「量」は重い",
    "study": "終わらなかった日の夜",
    "coping": "家に帰ってから",
    "coping_extra": "どれからではなく、どこまで",
    "recap": "答えをまとめる",
    "story": "物語で振り返る",
    "ending": "月曜日の朝に向けて",
}
EPISODE_TITLE = "仕事の量が多すぎて終わらないときに、考えたいこと"
COMMENT = "あなたが仕事を終えるのは、どんなときだろうか"
EXAMPLE = re.compile(r"「((?:[^「」]|「[^「」]*」)*)」")  # 書き方の中の「手本」（入れ子の「」も）


class FakeSLLM:
    """「これから書く章：chN（役）」を読み、役ごとに GOOD の段落を返す偽の書き手。"""

    name = "fake-s-writer"

    def __init__(self):
        self.systems: list[str] = []
        self.prompts: list[str] = []

    def complete(self, system, user, schema=None):
        self.systems.append(system)
        self.prompts.append(user)
        role = re.search(r"これから書く章：ch\d+（(\w+)）", user).group(1)
        out = {
            "title": TITLES[role],
            "paragraphs": [p for p in GOOD[role].split("\n") if p.strip()],
            "episode_title": EPISODE_TITLE if role == "opening" else "",
            "comment_prompt": COMMENT if role == "ending" else "",
        }
        return json.dumps(out, ensure_ascii=False)


class BrokenLLM:
    name = "broken"

    def __init__(self):
        self.calls = 0

    def complete(self, system, user, schema=None):
        self.calls += 1
        return "JSON ではない返事"


def chapter(data, role):
    return next(c for c in data.plan["chapters"] if c["role"] == role)


def writer(llm=None):
    return SWriter(llm or FakeSLLM(), PROMPTS, ScriptConfig())


def resolved_paragraphs(ch, data):
    """書き終えた章の語り（見出しの段落を除き、記号を差し込んだ文）。"""
    r = resolver_for(data)
    return [r.resolve(s["text"]) for s in ch["segments"] if s["kind"] != "transition"]


def write_all(data, w):
    previous, drafts = [], []
    for ch in data.plan["chapters"]:
        d = w.write_chapter(ch, data, previous=previous, feedback=[])
        drafts.append(d)
        previous.append(d.chapter)
    return drafts


def narration(cid, role, text, title="見出し"):
    """前の章（書き終えた章）の形。見出しの段落と、語りの段落 1 つ。"""
    return {
        "chapter_id": cid,
        "role": role,
        "title": title,
        "target_sec": 60,
        "segments": [
            {"seg_id": f"{cid}-s1", "kind": "transition", "text": title},
            {"seg_id": f"{cid}-s2", "kind": "narration", "text": text},
        ],
    }


def test_prompt_lists_marks_needs_and_previous(s_data):
    fake = FakeSLLM()
    w = writer(fake)
    done_stats_now = w.write_chapter(
        chapter(s_data, "stats_now"), s_data, previous=[], feedback=[]
    ).chapter
    extra = chapter(s_data, "coping_extra")
    w.write_chapter(extra, s_data, previous=[done_stats_now], feedback=[])
    p = fake.prompts[-1]
    assert "これから書く章：ch5（coping_extra）" in p
    assert "{{answer:t_other}}" in p and T_OTHER["answer"] in p
    assert "{{proposal:t_other}}" in p and T_OTHER["proposal"]["untested"] in p
    assert "{{answer:t_after}}" not in p  # ほかの章の的は渡さない
    assert all(n.why in p for n in needs(extra, s_data))
    assert all(text in p for text in resolved_paragraphs(done_stats_now, s_data))
    plain = {**slots("coping_extra"), "proposal_guide": PROPOSAL_GUIDES["proposal"]}
    assert fill(S_ROLE_GUIDE["coping_extra"], **plain) in p
    assert f"約{int(extra['target_sec'] * 300 / 60)}字" in p
    assert "それでも「量」は重い" in p  # 回の章の並び（書き終えた章の見出し）
    assert "この章に研究は無い" in p and "昔の人の話は無い" in p  # この章の材料
    # system はプロンプトの決まり（である調・研究の一文の形）
    assert "である調" in fake.systems[-1]
    assert "{{finding_src:ID}}の研究によると、{{finding_say:ID}}" in fake.systems[-1]


def test_prompt_has_feedback_and_no_unfilled_slots(s_data):
    fake = FakeSLLM()
    issue = "検査：数字：AI の文に数字を書かない（「入社3年目のAさんの、月曜日だ。」）"
    writer(fake).write_chapter(chapter(s_data, "study"), s_data, previous=[], feedback=[issue])
    p = fake.prompts[-1]
    assert issue in p
    assert not re.search(r"(?<!\{)\{[a-z_]+\}(?!\})", p)  # 差し込み忘れの {名前} が無い


def test_opening_guide_names_the_move_and_leaves_numbers_to_the_next_chapter(s_data):
    """はじめの章の書き方は、身近な場面から入り、数と年を読まず、名前と動きで問いかけ、答えの数を
    言って終える（2026-12-28 オーナーが「はい」と言った見本の話し方。数と年は次の章で読む）。"""
    g = GUIDE["opening"]
    order = [g.index(w) for w in ("- 身近な場面：", "- 数字：", "- 考え：", "- 道しるべ：")]
    assert order == sorted(order)
    assert any(
        ex.endswith("{{stat_name:比べる鍵}}は{{stat_move:比べる鍵}}。") for ex in examples(g)
    )
    assert "stat_value" not in g and "stat_year" not in g
    assert "数と年を読まない" in g
    assert any(ex.endswith("私たちの速さなのだろうか。") for ex in examples(g))
    assert any(ex.endswith(ANSWERS_LINE) for ex in examples(g))
    fake = FakeSLLM()
    writer(fake).write_chapter(chapter(s_data, "opening"), s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert "{{stat_value:" not in p.split("この章で使える記号")[1]
    assert "{{stat_move:s_long@2018~2025}}（動きの言葉）＝減った" in p
    # 材料：答えの数と、答え全部にかかる問いかけを立てること（的の問いは、答えの一つにしかかから
    # ないので渡さない）
    notes = notes_of(p)
    assert "この回の答えは二つある" in notes and ANSWERS_LINE in notes
    assert "この回の悩み全体にかかる、一つの問いにする" in notes and "同じ言葉で言う" in notes
    first = s_data.targets["t_after"]["question_first"]
    assert first not in notes
    # 答えが一つの回は、その的の問いを、自分の言葉で言う（記号は置けない）
    notes = notes_of(prompt_for(one_answer(s_data), "opening"))
    assert first in notes and "十二字以上続けない" in notes and "答えの数は言わず" in notes
    # 「回の問いから」の回は、問いの記号で始める。その問いは答えの一つにかかる、と伝える
    notes = notes_of(prompt_for(with_layout(s_data, "question"), "opening"))
    assert "はじめの問いは、答えの一つにかかる問いである" in notes and first not in notes


def notes_of(prompt):
    """プロンプトの「この章の材料」の所。"""
    return prompt.split("この章の材料：")[1].split("目安の長さ")[0]


def prompt_for(data, role):
    fake = FakeSLLM()
    writer(fake).write_chapter(chapter(data, role), data, previous=[], feedback=[])
    return fake.prompts[-1]


def test_recap_prompt_says_the_question_of_the_opening(s_data):
    """答えが二つ以上の回のまとめの章は、はじめの章で立てた問いかけを、同じ言葉で言うと伝える。
    的の問いの記号は渡さない。"""
    p = prompt_for(s_data, "recap")
    assert GUIDE["recap"] in p and "{{question" not in p
    assert "同じ言葉を「」に入れて言う" in GUIDE["recap"]
    assert "答えの数を言う前に立てた問いかけ" in notes_of(p)


def test_recap_prompt_names_the_episodes_question(s_data):
    """問いの記号で言う回（入り方が「回の問いから」・答えが一つ）の書き方と材料は、回の問いを続きまで
    読むと言い、その鍵を名前で示す（オーナーの見直し③）。ほかの的の問いの記号は渡さない。"""
    asked = with_layout(s_data, "question")
    for data in (asked, one_answer(s_data)):
        p = prompt_for(data, "recap")
        g = recap_guide(data)
        assert g in p and "{{question:回の鍵}}。{{question2:回の鍵}}" in g
        assert "ほかの問いは読まない" in g and "はじめの章の終わりで" not in g
        notes = notes_of(p)
        assert "回の鍵は t_after" in notes and "{{question:t_after}}" in notes
        assert "{{question:t_other}}" not in p and "{{question2:t_other}}" not in p
        assert "この回の問い（{{question:t_after}}）を入れる" in p
        assert "問いの続き（{{question2:t_after}}）を" in p
    # はじめの章で読んだ問いは答えの一つにかかるので、答えが二つ以上の回は「この回の問い」と言わない
    said = "はじめの問いは、「…」だった。"
    assert said in notes_of(prompt_for(asked, "recap"))
    assert said not in notes_of(prompt_for(one_answer(asked), "recap"))


PLACES = ("電車", "風呂", "台所", "帰り道", "夕食", "駅", "机", "紙")  # 写されうる場所・時・物


def test_ending_guide_has_no_place_to_copy():
    """おわりの章の手本に、写されうる場所・時を書かない。提案は、前の章までの語りでその提案をした
    場面と、同じ場所・同じ時で描く（オーナーの見直し④：手本の「帰りの電車で」を写して、前の章の
    「台所で」と食い違った）。"""
    g = GUIDE["ending"]
    assert "帰りの電車" not in g
    assert not [(p, ex) for ex in examples(g) for p in PLACES if p in ex]
    assert "同じ場所・同じ時" in g and "新しい場所や時を作らない" in g
    assert OWN_SCENES in g


def test_guides_with_places_say_use_this_episodes_scenes():
    """手本に場所・時のある書き方（対処法・物語の章）は、手本の場面は別の回のもので、この回の
    前の章までの場面に合わせると言う。いまの数字の章（場面を初めて描く章）は、ここで描いた場面が
    あとの章のもとになると言う。"""
    with_places = {
        role for role, g in GUIDE.items() for ex in examples(g) if any(p in ex for p in PLACES)
    }
    assert {"opening", "stats_past", "stats_now", "coping", "story"} <= with_places
    for role in with_places - {"opening", "stats_past", "stats_now"}:
        assert OWN_SCENES in GUIDE[role], role
    for role in ("opening", "stats_past"):  # 「私たち」の身近な場面の手本
        assert OTHER_SCENES in GUIDE[role], role
    assert FIRST_SCENES in GUIDE["stats_now"]
    assert "前の章の場面に戻るときは" in SYSTEM  # 前の章の指し方の手本にも


def test_chapter_notes(s_data):
    """章の材料：対処法の研究の使い方と昔の人、物語の作品と前後の文脈、おわりの章の提案。"""
    fake = FakeSLLM()
    w = writer(fake)
    w.write_chapter(chapter(s_data, "coping"), s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert "- {{finding_say:FN-s-try}} は、提案に近いことを試した研究である。提案より前に" in p
    assert "- {{finding_say:FN-s-why}} は、なぜそうなるのかを示す研究である。" in p
    assert "昔の人の話（{{senjin_name:SJ-m}}）を入れる" in p
    story = chapter(s_data, "story")
    w.write_chapter(story, s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert s_data.candidates[CID]["context_text"] in p and story["shows"] in p
    assert f"「もちろん、{{{{title:{CID}}}}}は小説で、何かを確かめたものではない。」" in p
    assert "背景の事実の記号は無い" in p
    w.write_chapter(chapter(s_data, "ending"), s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert TRY_TEXT in p and T_OTHER["proposal"]["untested"] in p  # 対処法の章の提案
    assert "（なし。記号を使わずに書く）" in p


def test_coping_notes_keep_the_answers_apart(s_data):
    """対処法の章の材料：答えが二つ以上の回は、この回の答えの一覧（ほかの答えの言葉を使わせない）。
    答えが一つの回は、一覧の代わりに、番号も数も言わないと伝える。"""
    notes = notes_of(prompt_for(s_data, "coping"))
    assert "この回の答えの一覧" in notes and "この回の答えは一つ。" not in notes
    for a in episode_answers(s_data):
        assert f"  ・{a}" in notes
    notes = notes_of(prompt_for(one_answer(s_data), "coping"))
    assert "この回の答えは一つ。何番目かも、答えの数も言わない" in notes
    assert "この回の答えの一覧" not in notes


def test_stats_notes_say_where_the_unread_numbers_appear(s_data):
    """読まない統計の画面が出る段落で、前に読んだ数を指さない（画面の別の数のことに聞こえる）。"""
    notes = notes_of(prompt_for(s_data, "stats_past"))
    assert "数を読んだ段落のすぐあとの考えの段落に出る" in notes
    assert "「これだけの人が」のように指さない" in notes


def test_story_notes_list_the_episode_answers(s_data):
    """物語の章の材料に、この回の答え（対処法の章の的の答え）を、章の順に並べる。答えが二つの回は
    その二つだけ。三つの回は三つとも。"""
    story = chapter(s_data, "story")
    coping = [
        c for c in s_data.plan["chapters"] if c["role"] in ("coping_work", "coping", "coping_extra")
    ]
    assert len(coping) == 2
    answers = [s_data.targets[c["target_id"]]["answer"] for c in coping]
    assert episode_answers(s_data) == answers
    three = replace(
        s_data,
        plan={
            **s_data.plan,
            "chapters": [*s_data.plan["chapters"], {**coping[0], "role": "coping_extra"}],
        },
    )
    assert episode_answers(three) == [*answers, answers[0]]
    fake = FakeSLLM()
    w = writer(fake)
    w.write_chapter(story, s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert "- この回の答え" in p
    head, tail = p.split("- この回の答え", 1)
    for a in answers:
        assert f"  ・{a}" in tail
    w.write_chapter(story, three, previous=[], feedback=[])
    p3 = fake.prompts[-1]
    assert p3.count(f"  ・{answers[0]}") == 2
    assert T_LONELY["answer"] not in p  # 回に無い的の答えは載せない


def test_story_guide_ties_the_last_line_to_an_answer():
    g = GUIDE["story"]
    assert "この回の答え」のどれか一つ" in g
    assert "答えのどれにもつながらない感想" in g
    assert (
        f"あの人の疲れを忘れさせたのは窓の外の出来事だったが、{NAME}の一日の終わりは、{NAME}"
        "自身が決めていい。"
    ) in examples(g)


def test_opening_guide_forbids_process_words():
    g = GUIDE["opening"]
    bad = [e for e in re.findall(r"「([^「」]*)」", g) if "年と数まで読んでいく" in e]
    assert bad and all("。" not in e and not marks(e) for e in bad)


def test_the_guide_follows_how_the_proposal_is_told(s_data):
    """提案の話し方の手本は、その章の的に、短い文に分けた言い方があるかどうかで替える。"""
    fake = FakeSLLM()
    data = say_data(s_data)
    writer(fake).write_chapter(chapter(data, "coping"), data, previous=[], feedback=[])
    assert PROPOSAL_GUIDES["proposal_say"].strip() in fake.prompts[-1]
    assert PROPOSAL_GUIDES["proposal"].strip() not in fake.prompts[-1]
    assert "- {{proposal_say:t_after}}（提案。いくつかの短い文として入る）" in fake.prompts[-1]
    writer(fake).write_chapter(chapter(data, "coping_extra"), data, previous=[], feedback=[])
    assert PROPOSAL_GUIDES["proposal"].strip() in fake.prompts[-1]
    assert PROPOSAL_GUIDES["proposal_say"].strip() not in fake.prompts[-1]


def test_length_from_seconds(s_data):
    """目安の字数は target_sec × 1 分あたりの字数 / 60。範囲は、秒が数なら長さの検査と同じ −30%〜
    +15%、[下, 上] ならその範囲。記号の文の字数と、書き手の文の字数を分けて言う。"""
    fake = FakeSLLM()
    w = writer(fake)
    coping = chapter(s_data, "coping")
    w.write_chapter({**coping, "target_sec": 100}, s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert "約500字（読み上げて約100秒）。350字より短くせず、575字を超えない。" in p
    # 要る記号の文の字数：答え・提案・研究 2 つの短い一文・昔の人（名前・どんな人か・したこと）
    r = resolver_for(s_data)
    fixed = sum(
        len(r.resolve(m))
        for m in (
            "{{answer:t_after}}",
            "{{proposal:t_after}}",
            "{{finding_say:FN-s-why}}",
            "{{finding_src:FN-s-why}}",
            "{{finding_say:FN-s-try}}",
            "{{finding_src:FN-s-try}}",
            "{{senjin:SJ-m}}",
            "{{senjin_name:SJ-m}}",
            "{{senjin_who:SJ-m}}",
        )
    )
    assert f"記号から入る文が約{fixed}字あるので、あなたの文は全部で約{500 - fixed}字" in p
    w.write_chapter({**coping, "target_sec": [100, 140]}, s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert "約600字（読み上げて約120秒）。500字より短くせず、700字を超えない。" in p
    assert w.build({**coping, "target_sec": [100, 140]}, {})["target_sec"] == 120


def test_previous_keeps_the_newest_chapters(s_data):
    fake = FakeSLLM()
    previous = [
        narration("ch1", "stats_past", "いちばん古い章の語り。" + "あ" * 3000),
        narration("ch2", "stats_now", "真ん中の章の語り。" + "い" * 2500),
        narration("ch3", "study", "いちばん新しい章の語り。" + "う" * 2500),
    ]
    writer(fake).write_chapter(chapter(s_data, "coping"), s_data, previous=previous, feedback=[])
    p = fake.prompts[-1]
    assert "いちばん新しい章の語り" in p and "真ん中の章の語り" in p
    assert "いちばん古い章の語り" not in p  # 6,000 字を超える分は、古い章から切る
    # 1 つの章だけで長すぎても、その章の終わりは残す
    fake2 = FakeSLLM()
    long = narration("ch3", "study", "頭の文。" + "え" * 7000 + "終わりの文。")
    writer(fake2).write_chapter(chapter(s_data, "coping"), s_data, previous=[long], feedback=[])
    assert "終わりの文。" in fake2.prompts[-1] and "頭の文。" not in fake2.prompts[-1]


def test_unresolvable_marks_are_shown_as_such(s_data):
    """確かめた短い言い方が無い記号：使える記号の一覧では差し込めないと書き、前の章の語りでは
    記号のまま残す（止めるのは Task 8 の流れ）。"""
    fake = FakeSLLM()
    data = replace(s_data, short={})
    study = narration("ch3", "study", GOOD["study"].split("\n")[0])
    writer(fake).write_chapter(chapter(data, "coping"), data, previous=[study], feedback=[])
    p = fake.prompts[-1]
    assert "{{finding_say:FN-s-study1}}" in p  # 前の章の語り（記号のまま）
    line = next(x for x in p.splitlines() if x.startswith("- {{finding_say:FN-s-why}}（"))
    assert "差し込めない" in line


def test_build_quote_and_marks(s_data):
    story = chapter(s_data, "story")
    raw = {
        "title": "物語で振り返る",
        "paragraphs": ["最後に、小説の一場面を読む。", QUOTE, "  "],
        "episode_title": "",
        "comment_prompt": "",
    }
    ch = writer().build(story, raw, s_data.candidates)
    assert [s["kind"] for s in ch["segments"]] == ["transition", "narration", "quote"]
    assert ch["segments"][0] == {
        "seg_id": "ch7-s1",
        "kind": "transition",
        "text": "物語で振り返る",
        "visual": {"type": "title_card", "ref": None},
    }
    assert ch["segments"][2]["visual"] == {"type": "quote_card", "ref": CID}
    assert ch["segments"][2]["read_as"] == "original"
    assert [s["seg_id"] for s in ch["segments"]] == ["ch7-s1", "ch7-s2", "ch7-s3"]
    assert ch["segments"][1]["visual"] == {"type": "photo", "ref": None}
    assert ch["chapter_id"] == "ch7" and ch["role"] == "story" and ch["sources"] == [CID]
    assert ch["target_sec"] == story["target_sec"]


def test_build_visual_from_the_first_mark(s_data):
    coping = chapter(s_data, "coping")
    raw = {
        "title": "家に帰ってから",
        "paragraphs": [
            "{{question:t_after}}。{{question2:t_after}}。",
            "夜のことを見る。{{finding_src:FN-s-why}}の研究によると、{{finding_say:FN-s-why}}",
            "{{answer:t_after}}。{{finding_src:FN-s-try}}の研究によると、{{finding_say:FN-s-try}}",
            "{{title:" + CID + "}}は、{{fact:F-x.year}}に出た。{{fact:F-y}}",
            "{{stat_name:s_long@2018~2025}}は、{{stat_value:s_long@2018}}だった。",
        ],
        "episode_title": "",
        "comment_prompt": "",
    }
    segs = writer().build(coping, raw)["segments"]
    assert segs[1]["visual"] == {"type": "photo", "ref": None} and "findings" not in segs[1]
    assert segs[2]["visual"] == {"type": "finding_card", "ref": "FN-s-why"}
    assert segs[2]["findings"] == ["FN-s-why"]
    assert segs[3]["visual"] == {"type": "finding_card", "ref": "FN-s-try"}  # 研究の記号が先
    assert segs[4]["visual"] == {"type": "fact_card", "ref": "F-x"}
    assert segs[4]["facts"] == ["F-x", "F-y"]
    assert segs[5]["visual"] == {"type": "chart", "ref": "s_long@2018~2025"}
    ch = writer().build(coping, raw)
    assert ch["findings"] == ["FN-s-why", "FN-s-try"] and ch["facts"] == ["F-x", "F-y"]
    assert "sources" not in ch


def test_build_opening_and_fallback_title(s_data):
    """はじめの章（ch0）には見出しの段落を置かない（今の A〜D と同じ）。見出しが空なら仮の
    見出し。"""
    opening = chapter(s_data, "opening")
    ch = writer().build(opening, {"title": "", "paragraphs": ["それなのに、なぜか。"]})
    assert ch["title"] == S_ROLE_TITLES["opening"]
    assert [(s["seg_id"], s["kind"]) for s in ch["segments"]] == [("ch0-s1", "narration")]
    study = writer().build(chapter(s_data, "study"), {"title": " ", "paragraphs": []})
    assert study["segments"][0]["text"] == S_ROLE_TITLES["study"] == "今の働く人では"


def test_written_chapters_pass_the_checks(s_data):
    """偽の書き手が見本どおりの段落を返せば、組み立てた章はプログラムの検査を通る。"""
    for d in write_all(s_data, writer()):
        assert s_chapter_issues(d.chapter, s_data) == [], d.chapter["role"]


def examples(text):
    """書き方の中の手本の文：「。」で終わるか、記号を含む「」（書かない言い方の例は「。」で終えず、
    記号を含めない。prompts/script_v15.md の頭の注）。"""
    return [
        ex
        for ex in EXAMPLE.findall(text)
        if "{{" in ex or (ex.endswith("。") and ex.strip("。、？！ 　"))
    ]


def real_ledger_texts():
    """台帳の本物の文（記号に入る文。問い・答え・提案・短い言い方・昔の人のしたこと）。"""
    targets = yaml.safe_load((DEFAULT_CONFIG_DIR / "coping_targets.yaml").read_text("utf-8"))
    found = []

    def walk(x):
        if isinstance(x, str):
            found.append(x)
        for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
            walk(y)

    walk(targets)
    for name, col in (("short_lines.csv", "say_ja"), ("senjin.csv", "text_ja")):
        with (DEFAULT_CONFIG_DIR / name).open(encoding="utf-8", newline="") as f:
            found += [r[col] for r in csv.DictReader(f)]
    return [t for t in found if len(t) >= COPY_RUN]


def test_examples_do_not_copy_the_real_ledger(s_data):
    """手本の文が、本物の回の記号に入る文と COPY_RUN 字以上同じだと、手本どおりに書いた語りが
    「書き写し」で止まる（試験用の的の文とだけ比べていて、気づかなかった。2026-12-30）。"""

    def runs(text):
        plain = COPY_PUNCT.sub("", PLACEHOLDER.sub("／", text))
        return {plain[i : i + COPY_RUN] for i in range(len(plain) - COPY_RUN + 1)}

    ledger = set().union(*(runs(t) for t in real_ledger_texts()))
    assert len(ledger) > 1000
    told = [ex for g in [SYSTEM, *all_guides()] for ex in examples(g)]
    assert len(told) > 60
    assert {ex: hit for ex in told if (hit := runs(ex) & ledger)} == {}


# 手本の記号の鍵の名前 → fixture の鍵（統計は s_data の企画の系列）
STAT_KEYS = {
    "比べる鍵": "s_long@2018~2025",
    "年1の鍵": "s_long@2018",
    "年2の鍵": "s_long@2025",
    "今の鍵": "s_stress@2025",
    "次の比べる鍵": "s_leave@2015~2025",  # 数を読まない統計（名前と動きだけ）
}


def real_key(kind, key, ch, ex, main=None):
    """手本の記号の鍵（「鍵」「ID」「候補」など）を、その章の本当の鍵にする。無ければ None。
    「回の鍵」は回の問いの的（main：企画の thesis.target_id）。"""
    if kind in STAT_KINDS:
        if key == "鍵":  # 年の鍵と並ぶ「鍵」は比べる鍵、ひとりなら今の値の鍵
            key = "比べる鍵" if "年1の鍵" in ex else "今の鍵"
        return STAT_KEYS.get(key)
    if kind in THESIS_KINDS and key == "回の鍵":
        return main
    if kind in THESIS_KINDS:
        tids = [ch["target_id"]] if ch.get("target_id") else list(ch.get("target_ids") or [])
        i = {"鍵": 0, "次の鍵": 1}.get(key)
        return tids[i] if i is not None and i < len(tids) else None
    if kind in FINDING_KINDS and key == "ID":
        return next(iter(ch.get("finding_ids") or []), None)
    if kind in SENJIN_KINDS and key == "ID":
        return ch.get("senjin_id")
    if kind in ("quote", "title", "author") and key in ("候補", "候補の鍵"):
        return next(iter(ch.get("candidate_ids") or []), None)
    return None


def with_real_keys(ex, ch, main=None):
    """手本の記号を、章の本当の鍵の記号にした文。置き換えられない記号があれば None。"""
    keys = [real_key(m.group(1), m.group(2), ch, ex, main) for m in PLACEHOLDER.finditer(ex)]
    if None in keys:
        return None
    return PLACEHOLDER.sub(
        lambda m: mark(m.group(1), real_key(m.group(1), m.group(2), ch, ex, main)), ex
    )


def one_answer(data):
    """対処法の章が一つ（t_after）の回。"""
    chs = [
        {**c, "target_ids": ["t_after"]} if c["role"] == "recap" else c
        for c in data.plan["chapters"]
        if c["role"] != "coping_extra"
    ]
    return replace(data, plan={**data.plan, "chapters": chs})


def test_one_answer_guides_pass_the_checks(s_data):
    """答えが一つの回の、まとめの章の手本の文も検査を通る（番号も数も言わない）。"""
    data = one_answer(s_data)
    ch = chapter(data, "recap")
    text = f"{ASKED_MARKS}私の答えはこうだ。{{{{answer:t_after}}}}。"
    assert s_chapter_issues(chapter_with(data, "recap", text), data) == []
    exs = [with_real_keys(ex, ch, "t_after") for ex in examples(recap_guide(data))]
    assert ASKED_MARKS in exs and "私の答えはこうだ。{{answer:t_after}}。" in exs


def coping_work_data(data):
    """2本立ての回の仕事面の章：s_data の対処法の章（ch4・t_after）の役を coping_work にした
    企画。"""
    chs = [
        {**c, "role": "coping_work"} if c["role"] == "coping" else c for c in data.plan["chapters"]
    ]
    return replace(data, plan={**data.plan, "chapters": chs})


def test_prompt_and_guide_examples_pass_the_checks(s_data):
    """プロンプトの決まり（system）と章の書き方（S_ROLE_GUIDE）の手本の文（例え話の人物を差し込んだ
    文）は、プログラムの検査を
    通る（手本が検査に止められる書き方へ導かない）。手本の文を、その役の章（GOOD）の新しい段落に
    して検査する。記号は、その章の本当の鍵に置き換え、置けない記号のある章では見ない。決まりの
    手本はどの章でも、書き方の手本はその役の章で。「試してみてほしい」はおわりの章だけ、語り手の
    考えは研究の章を除く・例え話の断りはいまの数字の章だけ（どれもプロンプトが決めている）。
    coping_work は ch4 の役を替えて見る。"""
    system = examples(SYSTEM)
    worlds = [(role, s_data, GOOD[role]) for role in GOOD]
    # 回の問いを記号で言う、答えをまとめる章（入り方が「回の問いから」の回）
    marked = GOOD["recap"].replace(ASKED, ASKED_MARKS)
    worlds.append(("recap", with_layout(s_data, "question"), marked))
    worlds.append(("coping_work", coping_work_data(s_data), GOOD["coping"]))
    # 三つの短い文で話せる研究（FN-s-study1）のある回
    worlds.append(("study", three_data(s_data), THREE + STUDY2))
    # 提案を短い文に分けた言い方（t_after）のある回
    say = GOOD["coping"].replace("{{proposal:t_after}}のは、どうだろうか。", SAY_PROPOSAL)
    worlds.append(("coping", say_data(s_data), say))
    checked = {}
    for role, data, base in worlds:
        ch = chapter(data, role)
        allowed = allowed_marks(ch, data)
        guide = fill(recap_guide(data), **slots(role)) if role == "recap" else GUIDE[role]
        for ex in dict.fromkeys(system + examples(guide)):
            if (
                (CALL_TO_TRY.search(ex) and role != "ending")
                or (NARRATOR.search(ex) and role == "study")
                or (PARABLE_INTRO.search(ex) and role != "stats_now")
            ):
                continue
            text = with_real_keys(ex, ch, data.plan["thesis"]["target_id"])
            if text is None or any(mark(k, v) not in allowed for k, v in marks(text)):
                continue
            head = base.split("\n")[0] if CALL_TO_TRY.search(ex) else base
            issues = s_chapter_issues(chapter_with(data, role, head + "\n" + text), data)
            assert issues == [], (role, ex, issues)
            checked.setdefault(ex, []).append(role)
    every = set(system) | {ex for g in GUIDE.values() for ex in examples(g)}
    every |= set(examples(recap_guide(with_layout(s_data, "question"))))
    # どの手本も、どこかの章で見た（答えが三つの手本は、fixture の回の的が二つなので見られない。
    # 同じ形の二つの手本を見ている）
    three = {ex for ex in every if "最後の鍵" in ex}
    assert three and set(checked) == every - three, every - set(checked) - three
    assert len(every) >= 40
    # 記号のある手本も見ている（対処法の 3 つの役・統計の章・研究の章・答えをまとめる章）
    assert {"coping_work", "coping", "coping_extra"} <= set(
        checked["私なら、{{proposal:鍵}}ようにしてみたい。"]
    )
    assert set(checked["{{finding_src:ID}}の研究によると、{{finding_say:ID}}"]) >= {
        "study",
        "coping_work",
        "coping",
    }
    assert (
        "stats_past"
        in checked[
            "{{stat_name:比べる鍵}}は、{{stat_year:年1の鍵}}の{{stat_value:年1の鍵}}から、"
            "{{stat_year:年2の鍵}}には{{stat_value:年2の鍵}}に{{stat_move:比べる鍵}}。"
        ]
    )
    two = "私の答えは、二つある。まず、{{answer:鍵}}。そして、{{answer:次の鍵}}。"
    assert set(checked[two]) == {"recap"}
    assert checked["私の答えはこうだ。{{answer:鍵}}。"]  # 一つのとき
    # はじめの章の「名前は動き。」と、答えをまとめる章の回の問い（オーナーの見直し①③）
    move = "けれど数字を見ると、少し様子が違う。{{stat_name:比べる鍵}}は{{stat_move:比べる鍵}}。"
    assert "opening" in checked[move]
    # 研究の三つの短い文（調べ方の一文のある研究だけ）と、数を読まない統計（名前と動きだけ）
    assert checked["{{finding_how:ID}}{{finding_by:ID}}ものだ。{{finding_say:ID}}"] == ["study"]
    rest = "休みのほうも見てみる。{{stat_name:次の比べる鍵}}は{{stat_move:次の比べる鍵}}。"
    assert checked[rest] == ["stats_past"]
    asked = "この回の問いは、「{{question:回の鍵}}。{{question2:回の鍵}}」だった。"
    assert checked[asked] == ["recap"]
    assert ASKED in checked


def test_title_and_comment_examples_pass_the_checks(s_data):
    """見出しの手本は見出しの検査を、問いかけの手本と決まった問いは問いかけの検査を通る。"""
    line = next(x for x in SYSTEM.splitlines() if x.startswith("- 章の見出しは"))
    titles = EXAMPLE.findall(re.search(r"（手本：(.+)）", line).group(1))
    assert len(titles) >= 5
    for t in titles:
        ch = chapter_with(s_data, "stats_now", GOOD["stats_now"], title=t)
        assert s_chapter_issues(ch, s_data) == [], t
    line = next(x for x in SYSTEM.splitlines() if x.startswith("- comment_prompt は"))
    comments = EXAMPLE.findall(re.search(r"（例：(.+?)）", line).group(1))
    for q in [*comments, S_FALLBACK_QUESTION]:
        assert gates.question_issues(q, s_data) == [] and len(q) <= gates.QUESTION_MAX, q


def listed(pattern):
    """プロンプトの決まりの、ある言葉の一覧（pattern の 1 つ目の組の中の「」か、・で分けた
    言葉）。"""
    part = re.search(pattern, SYSTEM).group(1)
    return EXAMPLE.findall(part) or part.split("・")


def alternatives(regex):
    """「A|B|C」か「(?:A|B|C)続き」の正規表現の言葉（先読みの断りと続きは除く）。"""
    pattern = re.sub(r"\(\?<?[!=][^)]*\)", "", regex.pattern)
    return re.sub(r"^\(\?:([^()]*)\).*$", r"\1", pattern).split("|")


def test_prompt_word_lists_are_the_checks_words():
    """プロンプトが「書かない」と挙げる言葉の一覧は、検査が止める言葉そのもの（「効き目」と書いて
    「効き」を止めると、「効きそう」で止まる）。"""
    assert listed(r"効き目を約束しない。(.+?)を、どの段落にも書かない") == list(EFFECT_WORDS)
    assert listed(r"動きの言葉（(.+?)）") == list(CHANGE_WORDS)
    assert sorted(listed(r"続いていることを言う言葉（(.+?)）")) == sorted(alternatives(STILL))
    assert listed(r"提案の記号のある段落には、(.+?)のことも書かない") == list(SLEEP_WORDS)
    assert listed(r"段落）には、(.+?)と書かない") == alternatives(NARRATOR)
    assert listed(r"文末を(.+?)にしない") == alternatives(POLITE_END)


def test_what_the_prompt_says_is_stopped_is_stopped(s_data):
    """プロンプトが「（〜も止まる）」と挙げる言い方（言葉の一部・例え話の人物の移り変わり）は、
    統計の段落に書くと、本当に検査に止められる。"""
    said = [
        ex for part in re.findall(r"（([^（）]*?)も止まる", SYSTEM) for ex in EXAMPLE.findall(part)
    ]
    assert {f"{NAME}の仕事が増えてきて", "効き目", "効きそう", "電気が消える", "すなおに"} <= set(
        said
    )
    head = GOOD["stats_now"].split("\n")[0]
    for ex in said:
        assert s_chapter_issues(chapter_with(s_data, "stats_now", f"{head}{ex}。"), s_data), ex


def test_unreadable_output_gives_a_title_only_chapter(s_data):
    broken = BrokenLLM()
    d = writer(broken).write_chapter(chapter(s_data, "study"), s_data, previous=[], feedback=[])
    assert broken.calls == 3
    assert d.chapter["title"] == S_ROLE_TITLES["study"]
    assert [s["kind"] for s in d.chapter["segments"]] == ["transition"]
    assert s_chapter_issues(d.chapter, s_data)  # 要る記号が無いので、書き直しに回る
    # 書き直しの指示は「要る記号が無い」でなく、答えを読めなかったこと（流れは検査の問題と同じに
    # 扱う）
    assert d.issues == ["書き手の答えを読めなかった"]
    good = writer().write_chapter(chapter(s_data, "study"), s_data, previous=[], feedback=[])
    assert good.issues == []


def test_assemble_is_s_15(s_data):
    w = writer()
    drafts = write_all(s_data, w)
    sc = w.assemble(s_data, drafts)
    assert sc["schema_version"] == S_SCHEMA_VERSION == "1.6" and sc["format"] == "S"
    assert sc["episode_id"] == s_data.episode_id
    assert sc["title"] == EPISODE_TITLE and sc["comment_prompt"] == COMMENT
    assert sc["human_take"] == {"chapter_id": "ch7", "text": None, "audio_path": None}
    assert [c["chapter_id"] for c in sc["chapters"]] == [
        c["chapter_id"] for c in s_data.plan["chapters"]
    ]
    assert "description" not in sc and not any("screen" in c for c in sc["chapters"])
    assert sc["featured_books"] and sc["featured_books"][0]["work_id"] == "aozora:101"
    # 版 1.5 は Task 7 で台本の形に入る。ほかの形は今の台本の形に合う
    assert schema_errors({**sc, "schema_version": "1.4"}) == []
    # 題と問いかけが無ければ、悩みの文と決まった問い
    bare = [replace(d, episode_title="", comment_prompt="") for d in drafts]
    sc2 = w.assemble(s_data, bare)
    assert sc2["title"] == s_data.plan["worries"][0]["text"]
    assert sc2["comment_prompt"] == S_FALLBACK_QUESTION


def test_title_and_comment_examples_pass_the_headline_rules(s_data):
    """題と問いかけは、章の見出しと同じ決まり（s_checks.headline_issues）でも見る（I2）。プロンプト
    の問いかけの手本・決まった問い・見本の題は、その決まりを通る。"""
    from koten.script.s_checks import headline_issues

    line = next(x for x in SYSTEM.splitlines() if x.startswith("- comment_prompt は"))
    comments = EXAMPLE.findall(re.search(r"（例：(.+?)）", line).group(1))
    for q in [*comments, S_FALLBACK_QUESTION, COMMENT]:
        assert headline_issues(q, "問いかけ") == [], q
    assert headline_issues(EPISODE_TITLE, "タイトル") == []
    assert headline_issues("週60時間でも仕事が終わらないのはなぜか", "タイトル") == [
        "タイトルに数字を書かない（「週60時間でも仕事が終わらないのはなぜか」）"
    ]


def test_writer_senjin_template_is_one_subject(s_data):
    """先人のしたことの記号は「名前は、〜」で始まる一文。書き手の手本は、その前に名前を置かない。"""
    from koten.script import s_writer
    from koten.script.s_checks import _senjin_lead_issues
    from koten.script.s_marks import sentences

    assert "}}は、{{senjin:" not in s_writer._COPING
    assert "}}は、{{senjin:" not in SYSTEM
    resolver = resolver_for(s_data)
    for ex in examples(COPING):
        if "{{senjin:" not in ex:
            continue
        text = ex.replace("ID", "SJ-m")
        assert [i for s in sentences(text, resolver) for i in _senjin_lead_issues(s)] == []
    assert "{{senjin:" in s_writer._COPING


def test_fixed_coping_examples_do_not_repeat_across_coping_chapters(s_data):
    """対処法の 3 つの役が共有する書き方の手本のうち、記号の入る決まった形（答え・問い・昔の人の
    前置き）を、前の対処法の章でも同じに使っても、繰り返しの検査に止められない（考え・反対の声・
    引き寄せる文・提案の言い方は、章ごとに変える決まり）。"""
    ch = chapter(s_data, "coping")
    allowed = allowed_marks(ch, s_data)
    # 前の章（coping_extra の役を借りる）の番号は「二つ目の答え」
    before = examples(fill(_COPING, **slots("coping_extra")))
    n = 0
    for ex, prev in zip(examples(COPING), before, strict=True):
        text = with_real_keys(ex, ch, s_data.plan["thesis"]["target_id"])
        if text is None or not {"answer", "question", "senjin"} & {k for k, _ in marks(ex)}:
            continue
        if any(mark(k, v) not in allowed for k, v in marks(text)):
            continue
        prev = with_real_keys(prev, ch, s_data.plan["thesis"]["target_id"])
        earlier = chapter_with(s_data, "coping_extra", prev)
        earlier["chapter_id"] = "ch3"
        now = chapter_with(s_data, "coping", GOOD["coping"] + "\n" + text)
        issues = s_chapter_issues(now, s_data, previous=[earlier])
        assert [i for i in issues if "繰り返し" in i] == [], ex
        n += 1
    assert n >= 3


def test_ending_examples_do_not_restate_the_coping_scene_ending(s_data):
    """おわりの章の書き方の手本は、対処法の章の書き方の手本「（呼び名）なら〜」と同じ文末で終わらない
    （前の章と同じ文末の文は検査が止める）。"""
    coping = chapter(s_data, "coping")
    scene = next(ex for ex in examples(COPING) if f"{NAME}なら" in ex)
    before = chapter_with(s_data, "coping", scene)
    before["chapter_id"] = coping["chapter_id"]
    ending = chapter(s_data, "ending")
    n = 0
    for ex in examples(GUIDE["ending"]):
        if "{{" in ex or CALL_TO_TRY.search(ex):
            continue
        now = chapter_with(s_data, "ending", GOOD["ending"] + "\n" + ex)
        assert ending["chapter_id"] == now["chapter_id"]
        issues = s_chapter_issues(now, s_data, previous=[before])
        assert [i for i in issues if "繰り返し" in i] == [], ex
        n += 1
    assert n >= 1


def test_prompt_names_every_old_time_word():
    for w in OLD_TIME_WORDS:
        assert w in SYSTEM, w


def test_coping_guide_has_no_era_bridge_example():
    assert "遠い昔の話だが" not in _COPING
    assert f"{NAME}の一日に置きかえてみる。" in COPING
    assert "似た迷い" not in _COPING and "身に覚えのある迷い" not in _COPING
    assert "前置きとこの文では、昔の人の時代" in _COPING


def test_quote_read_as_follows_kana_type(s_data):
    story = chapter(s_data, "story")
    raw = {"title": "", "paragraphs": [QUOTE]}

    def read_as_with(**over):
        cands = {CID: {**s_data.candidates[CID], **over}}
        return writer().build(story, raw, cands)["segments"][-1]["read_as"]

    assert read_as_with(kana_type="新字旧仮名") == "modern"
    assert read_as_with(kana_type="新字新仮名", lang="ja") == "original"


# --- 例え話の人物（2026-12-20 オーナー 質問3。script_v12） --------------------------------------


def guide_part(prompt):
    """user の文のうち、この章の書き方の所。"""
    return prompt.split("この章の書き方（")[1].split("この章の材料：")[0]


def test_every_chapter_prompt_names_the_persona_without_age(s_data):
    persona = s_data.plan["persona"]
    assert persona == PERSONA  # 前の回の無い企画は、台帳の先頭
    fake = FakeSLLM()
    write_all(s_data, writer(fake))
    assert len(fake.prompts) == len(s_data.plan["chapters"])
    for p in fake.prompts:
        assert f"\nこの回の例え話の人物：{persona_line(persona)}\n" in p
        assert persona["age"] not in p  # 年代は書き手に見せない
    assert fake.systems == [SYSTEM] * len(fake.prompts)


def test_system_and_guides_have_no_other_name_or_slot(s_data):
    """差し込んだあとの決まりと手本に「{persona_」が残らず、ほかの呼び名（「Bさん」）は、付けないと
    言う 1 行だけ。手本の仕事も、この回の人物の仕事になる（量の言い方の例の「ほとんどの会社員は」は
    残す）。"""
    assert "Aさん" not in RAW_SYSTEM  # 呼び名は、差し込みだけで入る
    assert "{persona_" in RAW_SYSTEM and "{persona_" not in SYSTEM
    (line,) = [x for x in SYSTEM.splitlines() if "Bさん" in x]
    assert line.startswith(f"- 出てくる人で呼び名があるのは、{NAME}だけである。")
    assert "本当にいそうな名字を付けない" in line  # 2026-12-28 オーナー
    assert [x for x in SYSTEM.splitlines() if "会社員" in x and "ほとんどの会社員は" not in x] == []
    assert f"たとえば、{NAME}という{PERSONA['job']}がいるとしよう。" in SYSTEM
    for role, g in GUIDE.items():
        assert "{persona_" not in g and "Bさん" not in g and "会社員" not in g, role
    assert f"たとえば、{NAME}という{PERSONA['job']}がいるとしよう。" in GUIDE["stats_now"]
    assert "例え話の人物はまだ出さない" in GUIDE["opening"]
    for text in (SYSTEM, *GUIDE.values()):  # 答えの数と番号の差し込みも残らない
        assert "{answer" not in text.replace("{{answer:", "")
    fake = FakeSLLM()
    write_all(s_data, writer(fake))
    for p in fake.prompts:
        part = guide_part(p)
        assert "{persona_" not in part and "Bさん" not in part
    # 例え話の人物の節：台帳の人のまま、年代は言わない、場面は台帳から選ぶ
    section = SYSTEM.split("## 例え話の人物")[1].split("## 前の章の指し方")[0]
    for words in (
        "材料の「この回の例え話の人物」の人である",
        "呼び名・仕事・暮らしの様子を変えない",
        "年代は語りで言わない（「二十代」「三十代」とも書かない）",
        "材料の暮らしの場面の中から",
        "仕事の場面は、その人の仕事に合わせる",
    ):
        assert words in section, words


def test_another_persona_fills_its_own_name_and_job(s_data):
    other = {**load_personas(DEFAULT_CONFIG_DIR)[2], "name": "Cさん"}  # P03（保育士）
    data = replace(s_data, plan={**s_data.plan, "persona": other})
    fake = FakeSLLM()
    writer(fake).write_chapter(chapter(data, "stats_now"), data, previous=[], feedback=[])
    intro = f"たとえば、{other['name']}という{other['job']}がいるとしよう。"
    assert intro in fake.systems[-1] and intro in guide_part(fake.prompts[-1])
    assert NAME not in fake.systems[-1] and NAME not in guide_part(fake.prompts[-1])
    assert f"この回の例え話の人物：{persona_line(other)}" in fake.prompts[-1]


def test_writer_refuses_a_plan_without_persona(s_data):
    bare = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "persona"})
    fake = FakeSLLM()
    with pytest.raises(ValueError, match="例え話の人物"):
        writer(fake).write_chapter(chapter(bare, "stats_now"), bare, previous=[], feedback=[])
    assert fake.prompts == []  # AI を呼ぶ前


# --- 1 本目の台本の読み直し（2026-12-30。script_v17） --------------------------------------


def test_writer_is_told_what_the_review_found():
    """見る人・耳・決まり・事実の四つの見方の読み直しで、直す所になった決まり。"""
    assert f"「、」の無いまま{NUMERALS[BREATH_MAX]}字を超えて続けない" in RAW_SYSTEM
    assert "だれの言葉かを先に言う" in RAW_SYSTEM
    # 提案の条件：「外してよい分だけ外す」が「要らない分を外す」に変わっていた
    assert "条件の言葉を、似た別の言葉に替えない" in RAW_SYSTEM
    for role in ("coping_work", "coping", "coping_extra", "ending"):
        assert "提案の条件を落とさない" in GUIDE[role], role
    # 昔の人の話から答えへ：「重なる」と言うだけで終えず、つながりを説明もしない
    # （はじめの決まり「どこでつながるのかを言う」では「一つ目の答えとつながるのは〜」と書いた）
    for told in ("どこがこの章の答えに当たるのかが", "「答えとつながる所は」のように"):
        assert told in COPING, told
    assert "つながりそのものを説明しない" in RAW_SYSTEM
    vague = "これは、今の私たちの一日にも重なるところがある。"
    assert vague not in RAW_SYSTEM and vague not in COPING
    # 物語：原文の前に一言・ことわりは一文だけの段落にしない
    for guide in (GUIDE["story"], fill(STORY_GUIDE_WITHOUT_ROWS, **slots("story"))):
        told, over = "そのときの場面を、原文のまま読む。", "ここまでが、小説の文である。"
        assert {told, over} <= set(examples(guide)) and over in RAW_SYSTEM
        order = [told, "{{quote:候補}}", over, "もちろん、"]
        assert [guide.index(x) for x in order] == sorted(guide.index(x) for x in order)
        assert "一文だけの段落にしない" in guide


# --- 助言をしない・専門家のふりをしない（2026-12-27 オーナー 質問3。script_v14） ------------------


def test_writer_is_told_not_to_advise_or_pose_as_an_expert():
    assert "健康・医療・服薬・お金・法律・政治の判断や助言をしない" in RAW_SYSTEM
    assert "語り手を、専門家や、多くの人の相談に乗ってきた人のように書かない" in RAW_SYSTEM


# --- 入り方と数字の章の順（2026-12-20 オーナー 質問2。script_v13） -------------------------------


def with_layout(data, opening, order="past_first"):
    return replace(data, plan={**data.plan, "layout": {"opening": opening, "order": order}})


def guide_for(data, role):
    fake = FakeSLLM()
    writer(fake).write_chapter(chapter(data, role), data, previous=[], feedback=[])
    return guide_part(fake.prompts[-1]), fake.prompts[-1]


def test_guides_follow_the_layout(s_data):
    job = PERSONA["job"]
    scene = with_layout(s_data, "scene", "now_first")
    g, _ = guide_for(scene, "opening")
    assert f"たとえば、{NAME}という{job}がいるとしよう。" in examples(g)
    assert "この章で一度だけ言う" in g and "stat_move" not in g
    g, _ = guide_for(scene, "stats_now")
    assert f"{NAME}の一日に戻ってみる。" in examples(g)
    assert not [ex for ex in examples(g) if PARABLE_INTRO.search(ex)]  # 紹介し直さない
    assert "では、昔はどうだったか。" in examples(g)
    question = with_layout(s_data, "question")
    g, _ = guide_for(question, "opening")
    assert "{{question:鍵}}。{{question2:鍵}}。" in examples(g)
    assert "今回は、この問いから始めたい。" in examples(g)
    assert "答えはまだ言わない" in g
    now_first = with_layout(s_data, "numbers", "now_first")
    g, _ = guide_for(now_first, "stats_past")
    assert "昔の数字と並べてみる。" in examples(g) and "例え話の人物はまだ出さない" not in g
    g, _ = guide_for(now_first, "stats_now")
    assert "では、昔はどうだったか。" in examples(g) and "でだけ触れてよい" not in g
    assert f"たとえば、{NAME}という{job}がいるとしよう。" in g
    # layout の無い企画と「数字から・昔と比べてから今」は今までの文
    old = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "layout"})
    for data in (s_data, old):
        for role in ("opening", "stats_past", "stats_now"):
            assert guide_for(data, role)[0].split("：\n", 1)[1].strip() == GUIDE[role], role


def test_scene_opening_owns_the_first_scene(s_data):
    """人の一場面から入る回は、最初の場面ははじめの章で描く（場所と時の決まり FIRST_SCENES は
    はじめの章の書き方に入り、いまの数字の章には入らない）。昔と比べる章は、もう出ている人物を
    「まだ出さない」と書かない。"""
    from koten.script.s_writer import FIRST_SCENES

    for order in ("past_first", "now_first"):
        scene = with_layout(s_data, "scene", order)
        assert FIRST_SCENES in guide_for(scene, "opening")[0]
        assert FIRST_SCENES not in guide_for(scene, "stats_now")[0]
        past = guide_for(scene, "stats_past")[0]
        assert "例え話の人物はまだ出さない" not in past
        assert "例え話の人物の場面はこの章では描かない" in past
    # ほかの入り方は、最初の場面をいまの数字の章で描く
    for opening in ("numbers", "question"):
        data = with_layout(s_data, opening)
        assert FIRST_SCENES in guide_for(data, "stats_now")[0]
        assert FIRST_SCENES not in guide_for(data, "opening")[0]


def test_prompt_names_the_layout(s_data):
    _, p = guide_for(with_layout(s_data, "scene", "now_first"), "opening")
    assert f"\nこの回の例え話の人物：{persona_line(PERSONA)}\n" in p
    assert "\nこの回の入り方：人の一場面から／数字の順：今を見てから昔と比べる\n" in p
    assert not re.search(r"(?<!\{)\{[a-z_]+\}(?!\})", p)  # 差し込み忘れの {名前} が無い
    _, p = guide_for(s_data, "opening")
    assert "\nこの回の入り方：数字から／数字の順：昔と比べてから今\n" in p
    assert "## 指すものをはっきり書く" in RAW_SYSTEM
    assert "人物を初めて出す章で一度だけ言う" in SYSTEM


def all_guides():
    """書き手に見せうる章の書き方（入り方と順のどの組でも。差し込んだ文）。"""
    from koten.script.s_writer import S_NOW_FIRST_GUIDES, S_OPENING_GUIDES, stats_now_guide

    texts = [*S_ROLE_GUIDE.values(), *S_OPENING_GUIDES.values(), *S_NOW_FIRST_GUIDES.values()]
    texts += [
        stats_now_guide({"opening": o, "order": r})
        for o in ("numbers", "scene", "question")
        for r in ("past_first", "now_first")
    ]
    return [fill(t, **slots()) for t in texts]


def test_guides_have_no_vague_references():
    from koten.vague import vague_phrases

    for g in all_guides():
        assert vague_phrases(g) == [], g[:40]
        for ex in examples(g):
            assert vague_phrases(ex) == [], ex


def test_layout_guide_examples_pass_the_checks(s_data):
    """入り方と順で選ぶ書き方の手本の文は、その入り方の回のその章の検査を通る（手本が検査に
    止められる書き方へ導かない）。回の問いの記号の「鍵」は回の問いの的。"""
    from koten.script.s_writer import layout_guide
    from tests.test_s_checks import NOW_BACK, QUESTION_OPENING, SCENE_OPENING

    main = s_data.plan["thesis"]["target_id"]
    cases = [
        (("scene", "now_first"), "opening", SCENE_OPENING),
        (("question", "past_first"), "opening", QUESTION_OPENING),
        (("numbers", "now_first"), "stats_now", GOOD["stats_now"]),
        (("numbers", "now_first"), "stats_past", GOOD["stats_past"]),
        (("scene", "now_first"), "stats_now", NOW_BACK),
        (("scene", "past_first"), "stats_now", NOW_BACK),
    ]
    checked = set()
    for (opening, order), role, base in cases:
        data = with_layout(s_data, opening, order)
        ch = chapter(data, role)
        allowed = allowed_marks(ch, data)
        guide = fill(layout_guide(role, data.plan["layout"]), **slots(role))
        intro = "opening" if opening == "scene" else "stats_now"
        for ex in examples(guide):
            if PARABLE_INTRO.search(ex) and role != intro:
                continue
            key = ex.replace("{{question:鍵}}", "{{question:回の鍵}}")
            key = key.replace("{{question2:鍵}}", "{{question2:回の鍵}}")
            text = with_real_keys(key, ch, main)
            if text is None or any(mark(k, v) not in allowed for k, v in marks(text)):
                continue
            issues = s_chapter_issues(chapter_with(data, role, base + "\n" + text), data)
            assert issues == [], (opening, order, role, ex, issues)
            checked.add(ex)
    assert {
        f"たとえば、{NAME}という{PERSONA['job']}がいるとしよう。",
        "{{question:鍵}}。{{question2:鍵}}。",
        "今回は、この問いから始めたい。",
        "昔の人の言葉と、一つの物語も手がかりにする。",
        "では、昔はどうだったか。",
        "昔の数字と並べてみる。",
        f"{NAME}の一日に戻ってみる。",
    } <= checked
    assert any(ex.startswith("この人だけだろうか。") for ex in checked)
    # どの入り方のはじめの章も、答えの数を言って終える。数字を見る予告は、その文の一度だけ
    for opening in ("numbers", "scene", "question"):
        g = fill(S_OPENING_GUIDES[opening], **slots())
        assert any(ex.endswith(ANSWERS_LINE) for ex in examples(g)), opening
        assert not [ex for ex in examples(g) if "数字で見" in ex], opening


class ListenerLLM(FakeSLLM):
    """猫の合いの手つきで返す偽の書き手。渡された schema も覚える。"""

    def __init__(self, listener=None):
        super().__init__()
        self.schemas = []
        self.listener = listener

    def complete(self, system, user, schema=None):
        self.schemas.append(schema)
        role = re.search(r"これから書く章：ch\d+（(\w+)）", user).group(1)
        if role != "stats_now":
            return super().complete(system, user, schema)
        self.systems.append(system)
        self.prompts.append(user)
        out = {
            "title": "いま",
            "paragraphs": ["{{stat_value:k@2025}}だった。", "では。"],
            "episode_title": "",
            "comment_prompt": "",
        }
        if self.listener is not None:
            out["listener"] = self.listener
        return json.dumps(out, ensure_ascii=False)


def _with_listener(data, on=True):
    return replace(data, plan={**data.plan, "listener": True}) if on else data


def test_listener_guide_and_schema_only_when_on(s_data):
    head = S_LISTENER_GUIDE.splitlines()[0]
    off = ListenerLLM()
    writer(off).write_chapter(chapter(s_data, "stats_now"), s_data, previous=[], feedback=[])
    assert head not in off.prompts[0] and off.schemas[0] == S_CHAPTER_SCHEMA
    on_data = _with_listener(s_data)
    on = ListenerLLM({"open": "a", "after_stat": "b"})
    writer(on).write_chapter(chapter(on_data, "stats_past"), on_data, previous=[], feedback=[])
    assert listener_guide(("open", "after_stat")) in on.prompts[0]
    sch = on.schemas[0]
    assert "listener" in sch["required"]
    assert sch["properties"]["listener"]["required"] == ["open", "after_stat"]
    assert sch["properties"]["listener"]["additionalProperties"] is False
    assert "listener" not in S_CHAPTER_SCHEMA["properties"]  # 元の形は変えない
    # 対処法の章には、提案の前に置く言葉の説明が付く
    writer(on).write_chapter(chapter(on_data, "coping"), on_data, previous=[], feedback=[])
    assert listener_guide(("open",), "coping") in on.prompts[1]
    assert listener_guide(("open",), "coping") != listener_guide(("open",))


def test_build_places_listener_with_own_ids(s_data):
    raw = {
        "title": "いま",
        "paragraphs": ["{{stat_value:k@2025}}だった。", "では。"],
        "episode_title": "",
        "comment_prompt": "",
        "listener": {"open": "ほかにもいるのかな。", "after_stat": "へえ。"},
    }
    ch = writer().build(
        chapter(s_data, "stats_now"), raw, slots=("open", "after_stat"), take_chapter=False
    )
    assert [(s["seg_id"], s["kind"]) for s in ch["segments"]] == [
        ("ch2-s1", "transition"),
        ("ch2-l1", "listener"),
        ("ch2-s2", "narration"),
        ("ch2-l2", "listener"),
        ("ch2-s3", "narration"),
    ]
    cat = [s for s in ch["segments"] if s["kind"] == "listener"]
    assert all(not ({"visual", "facts", "findings"} & set(s)) for s in cat)


def test_build_without_listener_keeps_ids(s_data):
    raw = {
        "title": "いま",
        "paragraphs": ["{{stat_value:k@2025}}だった。", "では。"],
        "episode_title": "",
        "comment_prompt": "",
        "listener": {"open": "ほかにもいるのかな。", "after_stat": "へえ。"},
    }
    ch = writer().build(chapter(s_data, "stats_now"), raw)
    assert [s["seg_id"] for s in ch["segments"]] == ["ch2-s1", "ch2-s2", "ch2-s3"]
    assert not any(s["kind"] == "listener" for s in ch["segments"])


def test_take_chapter_passed_for_human_take_chapter(s_data):
    seen = {}
    w = writer()
    orig = w.build

    def spy(ch, raw, candidates=None, **kw):
        seen[ch["chapter_id"]] = kw.get("take_chapter")
        return orig(ch, raw, candidates, **kw)

    w.build = spy
    chapters = [
        {**c, "human_take": True} if c["role"] == "story" else c for c in s_data.plan["chapters"]
    ]
    data = replace(s_data, plan={**s_data.plan, "listener": True, "chapters": chapters})
    for role in ("story", "study"):
        w.write_chapter(chapter(data, role), data, previous=[], feedback=[])
    assert seen["ch7"] is True and seen["ch3"] is False


def test_previous_labels_cat_lines_and_leaves_catless_text_alone(s_data):
    cat = {"seg_id": "ch1-l1", "kind": "listener", "slot": "open", "text": "へえ、そうなんだ。"}
    ch = narration("ch1", "stats_past", "語りの文。")
    with_cat = {**ch, "segments": [*ch["segments"], cat]}
    fake = FakeSLLM()
    writer(fake).write_chapter(chapter(s_data, "coping"), s_data, previous=[with_cat], feedback=[])
    assert "語りの文。\n猫：へえ、そうなんだ。" in fake.prompts[-1]
    plain = FakeSLLM()
    writer(plain).write_chapter(chapter(s_data, "coping"), s_data, previous=[ch], feedback=[])
    assert "猫：" not in plain.prompts[-1]
