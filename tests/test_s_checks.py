"""形式 S の台本のプログラムの検査（koten.script.s_checks）。

企画と鍵は tests/test_placeholders_s.py の s_data（ch3 study：FN-s-study1・FN-s-study2、
ch4 coping：t_after・研究 FN-s-why と試した研究 FN-s-try・先人 SJ-m、ch5 coping_extra：t_other、
ch6 recap、ch7 story：aozora:101#1/q1、統計 s_long@2018~2025 など）。計画の見本の鍵（FN-a・
t_after・lfs_x@2025・anzen_y・c1）は、fixture の鍵に置き換えた（文と、問題に含まれる言葉は
そのまま）。GOOD の段落は、その章の要る記号（研究・先人の記号も）をすべて含む。BAD の「…」は
GOOD の要る記号で、問題がその決まりの 1 つだけになるようにした。
"""

# ruff: noqa: F811
from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from koten.script.gates import resolver_for
from koten.script.s_checks import (
    CALL_TO_TRY,
    CHECK,
    OLD_TIME,
    _inference_issues,
    _old_time_issues,
    _parable_issues,
    _proposal_say_issues,
    _say_issues,
    _senjin_lead_issues,
    s_chapter_issues,
    s_script_issues,
)
from koten.script.s_marks import sentences
from tests.s_fixture import T_AFTER
from tests.test_placeholders_s import (  # noqa: F401
    _targets_by_tier,
    load,
    planned,
    s_data,
    s_env,
    say_data,
)

QUOTE = "{{quote:aozora:101#1/q1}}"
QUOTE_ONLY = re.compile(r"\{\{quote:[^{}]+\}\}")


def chapter_with(data, role, text, title="見出し"):
    """台本の章（Task 5 の build と同じ形：頭に見出しの段落、1 行が 1 段落、記号だけの段落は
    quote）。"""
    plan_ch = next(c for c in data.plan["chapters"] if c["role"] == role)
    cid = plan_ch["chapter_id"]
    segs = [
        {
            "seg_id": f"{cid}-s1",
            "kind": "transition",
            "text": title,
            "visual": {"type": "title_card", "ref": None},
        }
    ]
    for i, p in enumerate((p.strip() for p in text.split("\n") if p.strip()), start=2):
        kind = "quote" if QUOTE_ONLY.fullmatch(p) else "narration"
        segs.append(
            {
                "seg_id": f"{cid}-s{i}",
                "kind": kind,
                "text": p,
                "visual": {"type": "photo", "ref": None},
            }
        )
    return {
        "chapter_id": cid,
        "role": role,
        "title": title,
        "target_sec": plan_ch["target_sec"],
        "segments": segs,
    }


def heads(issues):
    """問題の行の、決まりの頭（「検査：数字：…」の「数字」）。"""
    assert all(i.startswith(CHECK) for i in issues), issues
    return {i.removeprefix(CHECK).split("：")[0] for i in issues}


STUDY2 = "\n{{finding_src:FN-s-study2}}の研究によると、{{finding_say:FN-s-study2}}"
# 対処法の章の、提案より前の段落（問い・研究・答え・先人・試した研究）
COPING_PRE = (
    "{{question:t_after}}。{{question2:t_after}}。\n"
    "{{finding_src:FN-s-why}}の研究によると、{{finding_say:FN-s-why}}\n"
    "一つ目の答えはこうだ。{{answer:t_after}}。\n"
    "ここで、{{senjin_name:SJ-m}}という人の話をしよう。{{senjin_who:SJ-m}}"
    "{{senjin:SJ-m}}\n"
    "{{finding_src:FN-s-try}}の研究によると、{{finding_say:FN-s-try}}"
)
PROPOSAL = "{{proposal:t_after}}のは、どうだろうか。"
# 頭の統計（s_long@2018~2025）のほかの、昔と比べる統計は、名前と動きだけを読む
PAST_LEAVE = "{{stat_name:s_leave@2015~2025}}は{{stat_move:s_leave@2015~2025}}。"
NOW_REST = "\n{{stat_name:s_week@2025}}は{{stat_value:s_week@2025}}だ。"  # 数を読む統計は 2 つまで
SIGNPOST = "\n私の答えを二つ、順番に話していく。"  # 企画の対処法の章は 2 つ
# 答えが二つ以上の回の、答え全部にかかる問いかけ（はじめの章で立て、まとめの章で同じ言葉で言う）
ASKED = "この回の問いは、「量が多すぎて終わらない日に、私たちには何ができるのか」だった。"
# 問いの記号で言う回（入り方が「回の問いから」・答えが一つ）のまとめの章の問い
ASKED_MARKS = "この回の問いは、「{{question:t_after}}。{{question2:t_after}}」だった。"

GOOD = {  # 役 → 段落（通すべき文は見本 5 版の語りから）
    "opening": (
        "{{stat_name:s_long@2018~2025}}は{{stat_move:s_long@2018~2025}}。\n"
        "それなのに、なぜ仕事が終わらないと感じるのか。数字は、このあと一つずつ見ていく。"
        "今回は、ある物流会社の事務員の一日を思い浮かべながら考える。" + SIGNPOST
    ),
    "stats_past": (
        "まず、時間の数字から見る。{{stat_name:s_long@2018~2025}}は、{{stat_year:s_long@2018}}の"
        "{{stat_value:s_long@2018}}から、{{stat_year:s_long@2025}}には{{stat_value:s_long@2025}}に"
        "{{stat_move:s_long@2018~2025}}。\n休みのほうも見てみる。" + PAST_LEAVE + "\n"
        "数字の上では、働き方は昔と同じではない。"
    ),
    "stats_now": (
        "では、仕事の重さはどうか。{{stat_name:s_stress@2025}}は、{{stat_year:s_stress@2025}}で"
        "{{stat_value:s_stress@2025}}だ。" + NOW_REST + "\n"
        "ここで、ある一日を思い浮かべてみてほしい。たとえば、Aさんという物流会社の事務員がいるとしよう。"
        "夕方、紙の下のほうは、まだ手つかずのまま残っている。"
    ),
    "study": "{{finding_src:FN-s-study1}}の研究によると、{{finding_say:FN-s-study1}}" + STUDY2,
    "coping": COPING_PRE + "\n" + PROPOSAL,
    "coping_extra": (
        "{{question:t_other}}。{{question2:t_other}}。\n二つ目の答えはこうだ。{{answer:t_other}}。\n"
        "私なら、{{proposal:t_other}}ようにしてみたい。"
    ),
    "recap": (
        "ここまでを、まとめておく。\n" + ASKED + "私の答えはこうだ。{{answer:t_after}}。"
        "そして、{{answer:t_other}}。"
    ),
    "story": (
        "最後に、小説の一場面を読む。{{title:aozora:101#1/q1}}という短い小説だ。\n"
        + QUOTE
        + "\nここまでが、小説の文である。夜の机に残した仕事を考えてしまう、あの夜のAさんと同じ"
        "向きの話に、私には見える。\n"
        "もちろん、{{title:aozora:101#1/q1}}は小説で、何かを確かめたものではない。"
    ),
    "ending": (
        "Aさんの次の月曜日は、紙に書き出すところから始まる。\n"
        "あなたも、明日、この中のどれか一つを試してみてほしい。"
    ),
}
BAD = [  # (役, 段落, 問題に含まれる言葉)。止めるべき文は 1〜4 版で出た文から
    (
        "study",
        "Aさんの帰り道と重なる研究がある。{{finding_src:FN-s-study1}}の研究によると、"
        "{{finding_say:FN-s-study1}}" + STUDY2,
        "研究",
    ),
    (
        "stats_now",
        "ある一日を思い浮かべてみてほしい。入社3年目のAさんの、月曜日だ。"
        "{{stat_name:s_stress@2025}}は{{stat_value:s_stress@2025}}だ。" + NOW_REST,
        "数字",
    ),
    (
        "stats_past",
        "{{stat_year:s_long@2018}}には{{stat_value:s_long@2018}}だった。"
        "{{stat_name:s_long@2025}}は、{{stat_year:s_long@2025}}には{{stat_value:s_long@2025}}だ。"
        "長く働く人は、はっきり減っている。\n" + PAST_LEAVE,
        "動き",
    ),
    (
        "story",
        "家に帰ってからの部分で話した、仕事でないことに頭を向けることと同じだ。\n" + QUOTE,
        "名前で指さない",
    ),
    (
        "coping",
        COPING_PRE + "\n{{proposal:t_after}}。提案を試した日と、試さない日で、時間を一言ずつ"
        "書いて比べてほしい。",
        "確かめ方",
    ),
    ("coping", COPING_PRE + "\n{{proposal:t_after}}。こうすれば、気持ちが楽になる。", "効き目"),
    (
        "coping",
        "{{finding_src:FN-s-why}}の研究によると、{{finding_say:FN-s-why}}\n"
        "一つ目の答えはこうだ。{{answer:t_after}}。\n"
        "{{senjin_name:SJ-m}}という人だ。{{senjin_who:SJ-m}}{{senjin:SJ-m}}\n"
        "{{finding_src:FN-s-try}}の研究によると、{{finding_say:FN-s-try}}\n"
        "{{proposal:t_after}}。\n{{question:t_after}}。{{question2:t_after}}。",
        "順",
    ),
    (
        "coping",
        GOOD["coping"]
        + "\n私の答えは、仕事は終わらなくても、仕事の終わりは決められる、ということだ。",
        "書き写し",
    ),
    (
        "study",
        "{{finding_src:FN-s-study1}}の研究によると、{{finding_say:FN-s-study1}}と分かっている。"
        + STUDY2,
        "研究",
    ),
    ("recap", "{{answer:t_after}}。", "t_other"),
    ("ending", "Aさんは、次の月曜日も働く。", "呼びかけ"),
]
HEAD = {"t_other": "要る記号"}  # 問題に含まれる言葉が決まりの頭でない行


@pytest.mark.parametrize("role", GOOD)
def test_good_paragraphs_pass(s_data, role):
    assert s_chapter_issues(chapter_with(s_data, role, GOOD[role]), s_data) == []


@pytest.mark.parametrize("role,text,word", BAD)
def test_bad_paragraphs_fail(s_data, role, text, word):
    issues = s_chapter_issues(chapter_with(s_data, role, text), s_data)
    assert any(word in i for i in issues)
    assert heads(issues) == {HEAD.get(word, word)}  # ほかの決まりには当たらない


def test_issue_quotes_the_sentence(s_data):
    issues = s_chapter_issues(chapter_with(s_data, "stats_now", BAD[1][1]), s_data)
    assert issues == ["検査：数字：AI の文に数字を書かない（「入社3年目のAさんの、月曜日だ。」）"]


def test_recap_asks_the_opening_question_in_its_own_words(s_data):
    """答えが二つ以上の回のまとめの章は、はじめの章で立てた問いかけを自分の言葉で言う。どの的の問いの
    記号も使えない（的の問いは、答えの一つにしかかからない）。"""
    assert s_chapter_issues(chapter_with(s_data, "recap", GOOD["recap"]), s_data) == []
    marked = GOOD["recap"].replace(ASKED, ASKED_MARKS)
    issues = s_chapter_issues(chapter_with(s_data, "recap", marked), s_data)
    assert heads(issues) == {"記号"} and any("{{question:t_after}}" in i for i in issues)


def test_recap_with_another_targets_question_fails(s_data):
    """問いの記号で言う回（入り方が「回の問いから」）は、回の問い（t_after）でなく別の的（t_other）の
    問いを読んだら、使えない記号と、要る記号（回の問い）の問題になる（オーナーの見直し③）。"""
    data = with_layout(s_data, "question")
    right = GOOD["recap"].replace(ASKED, ASKED_MARKS)
    assert s_chapter_issues(chapter_with(data, "recap", right), data) == []
    text = right.replace("{{question:t_after}}", "{{question:t_other}}")
    issues = s_chapter_issues(chapter_with(data, "recap", text), data)
    assert heads(issues) == {"記号", "要る記号"}
    assert any(i.startswith("検査：要る記号：") and "{{question:t_after}}" in i for i in issues)
    assert any("{{question:t_other}}" in i for i in issues if i.startswith("検査：記号："))
    # 答えは続きの問いへの答えなので、続きも要る
    half = right.replace("。{{question2:t_after}}", "")
    issues = s_chapter_issues(chapter_with(data, "recap", half), data)
    assert heads(issues) == {"要る記号"} and "{{question2:t_after}}" in issues[0]


def test_opening_with_numbers_fails(s_data):
    """はじめの章で数・年を読むと、使えない記号の問題になる（数と年は次の章で読む）。"""
    text = (
        "{{stat_name:s_long@2018~2025}}は、{{stat_year:s_long@2018}}には"
        "{{stat_value:s_long@2018}}だった。\nそれなのに、なぜ仕事が終わらないと感じるのか。"
        + SIGNPOST
    )
    issues = s_chapter_issues(chapter_with(s_data, "opening", text), s_data)
    assert heads(issues) == {"記号", "要る記号"}
    assert any("{{stat_value:s_long@2018}}" in i for i in issues)


def test_copied_thesis_text_is_an_issue(s_data):
    row = next(text for _, text, word in BAD if word == "書き写し")
    issues = s_chapter_issues(chapter_with(s_data, "coping", row), s_data)
    assert any("{{answer:t_after}}" in i for i in issues)
    # 答えの 12 字の一部（句読点を除いて比べる）
    assert T_AFTER["answer"].endswith("仕事の終わりは決められる")
    part = GOOD["coping"] + "\nだから、仕事の終わりは、決められるのだと思う。"
    assert heads(s_chapter_issues(chapter_with(s_data, "coping", part), s_data)) == {"書き写し"}
    # 提案の一部も
    prop = GOOD["coping"] + "\nAさんは、仕事の作業ややりとりをしない時間を作る。"
    issues = s_chapter_issues(chapter_with(s_data, "coping", prop), s_data)
    assert heads(issues) == {"書き写し"} and "{{proposal:t_after}}" in issues[0]
    # 11 字までの重なりは通す
    short = GOOD["coping"] + "\n仕事の終わりは決めてよい。"
    assert s_chapter_issues(chapter_with(s_data, "coping", short), s_data) == []
    # 先人の「どんな人か」も（その章で使える記号の文）
    who = GOOD["coping"] + "\n彼は、その日の行いを振り返って書き留めた。"
    issues = s_chapter_issues(chapter_with(s_data, "coping", who), s_data)
    assert heads(issues) == {"書き写し"} and "{{senjin_who:SJ-m}}" in issues[0]


@pytest.mark.parametrize(
    "role,text,name",
    [
        (
            "ending",
            GOOD["ending"] + "\nAさんは、仕事の作業ややりとりをしない時間を決めた。",
            "{{proposal:t_after}}",
        ),
        (
            "recap",
            GOOD["recap"] + "\nつまり、朝のうちに、その日に手をつける仕事を書き出してから始める。",
            "{{proposal:t_other}}",
        ),
    ],
)
def test_thesis_copied_into_any_chapter_is_an_issue(s_data, role, text, name):
    """書き写しは、回のすべての的・研究・先人の文と比べる（その章で使えない記号の文も。R10）。"""
    issues = s_chapter_issues(chapter_with(s_data, role, text), s_data)
    assert heads(issues) == {"書き写し"}
    assert name in issues[0] and "置けない" in issues[0]
    assert "落とさず" in issues[0]  # 提案の条件まで消させない


def test_story_says_where_the_quotation_ends(s_data):
    """原文と語りは同じ声で続くので、原文がここで終わったと知らせる文が要る。"""
    over = "ここまでが、小説の文である。"
    assert over in GOOD["story"]

    def issues(said):
        text = GOOD["story"].replace(over, said)
        return s_chapter_issues(chapter_with(s_data, "story", text), s_data)

    assert heads(issues("")) == {"原文の終わり"} and over in issues("")[0]
    assert issues("小説の文は、ここで途切れている。") == issues("と、小説は続いていく。") == []


def test_answer_copied_into_the_opening_is_taken_out(s_data):
    """はじめの章は、答えをまだ言わない。言い方を変えて残させず、外させる。"""
    text = GOOD["opening"] + "\nだから、仕事の終わりは、決められるのだと思う。"
    issues = s_chapter_issues(chapter_with(s_data, "opening", text), s_data)
    assert heads(issues) == {"書き写し"} and "置けないので外す" in issues[0]


SPLIT = "{{proposal_say:t_after}}"  # 提案を短い文に分けた言い方


def split_coping(data, text):
    """提案を短い文に分けた言い方で読む、対処法の章の問題。"""
    ch = chapter_with(data, "coping", GOOD["coping"].replace(PROPOSAL, text))
    return s_chapter_issues(ch, data)


@pytest.mark.parametrize(
    "text",
    [
        "だから、私ならこうしてみたい。" + SPLIT,
        "私なら、" + SPLIT,
        "私なら、こうしてみたい。" + SPLIT + "そのくらいの始め方で、いいのではないだろうか。",
        "これは私の考えだが、こういうやり方はどうだろうか。" + SPLIT + "ところが、朝は忙しい。",
        # 提案のあとの、新しい文の頭（「ようは」「ようやく」「ことによると」）
        "私なら、こうしてみたい。" + SPLIT + "ようは、終わりを先に決めるのだ。",
        "私なら、こうしてみたい。" + SPLIT + "ようやく、夜が始まる。",
        "私なら、こうしてみたい。" + SPLIT + "ことによると、朝のほうが向く人もいる。",
    ],
)
def test_a_split_proposal_passes(s_data, text):
    assert split_coping(say_data(s_data), text) == []


@pytest.mark.parametrize(
    "text",
    [
        SPLIT + "のは、どうだろうか。",
        "私なら、" + SPLIT + "ようにしてみたい。",
        "これは私の考えだが、" + SPLIT + "のがいいのではないだろうか。",
        "私なら、" + SPLIT + "ことから始めたい。".replace("こと", "ことを", 1),
        SPLIT + "と、私は思う。",
        SPLIT + "。",
        "私なら、「" + SPLIT + "」。",
    ],
)
def test_a_split_proposal_is_not_continued(s_data, text):
    """「。」で終わる文に、続きの言葉を付けない・「」で括らない。"""
    assert "提案の文" in heads(split_coping(say_data(s_data), text))


def test_the_split_proposal_is_the_only_mark(s_data):
    """短い文に分けた言い方のある的では、もとの提案の記号は使えない（無い的では、その逆）。"""
    issues = split_coping(say_data(s_data), PROPOSAL)
    assert heads(issues) == {"記号", "要る記号"}
    assert heads(split_coping(s_data, "私なら、こうしてみたい。" + SPLIT)) == {"記号", "要る記号"}
    # 順（答え → 提案）と、書き写しの決まりは、分けた言い方でも同じ
    data = say_data(s_data)
    early = "私なら、こうしてみたい。" + SPLIT + "\n" + COPING_PRE
    assert heads(s_chapter_issues(chapter_with(data, "coping", early), data)) == {"順"}
    copied = split_coping(
        data, "私なら、" + SPLIT + "\n仕事でないことに頭を向ける。それだけでいい。"
    )
    assert heads(copied) == {"書き写し"}


def test_call_to_try_only_once(s_data):
    call = "あなたも、明日、これを試してみてほしい。"
    coping_with_call = chapter_with(s_data, "coping", GOOD["coping"] + "\n" + call)
    ending_with_call = chapter_with(s_data, "ending", GOOD["ending"])
    issues = s_script_issues([coping_with_call, ending_with_call])
    assert issues and heads(issues) == {"呼びかけ"} and "ch4（coping）" in issues[0]
    assert s_script_issues([chapter_with(s_data, "coping", GOOD["coping"]), ending_with_call]) == []
    assert s_script_issues([chapter_with(s_data, "ending", "Aさんは働く。")])  # 1 回も無い
    # 章の検査も、おわりの章のほかの呼びかけを止める
    assert heads(s_chapter_issues(coping_with_call, s_data)) == {"呼びかけ"}
    twice = chapter_with(s_data, "ending", GOOD["ending"] + "\n" + call)
    assert heads(s_chapter_issues(twice, s_data)) == {"呼びかけ"}
    assert CALL_TO_TRY.search("試してほしい") and not CALL_TO_TRY.search("思い浮かべてみてほしい")


EXTRA = [  # (役, 段落, 決まりの頭)。どれも GOOD に 1 つだけ足すか変えたもの
    # 1 記号：その章で使えない記号・解けない記号
    ("study", GOOD["study"] + "\n{{answer:t_after}}。", "記号"),
    ("stats_past", GOOD["stats_past"] + "\n{{stat_value:s_long@2019}}だった。", "記号"),
    ("coping_extra", GOOD["coping_extra"] + "\n{{howto:t_other}}。", "記号"),
    # 3 研究
    ("study", GOOD["study"] + "\nここで、研究を二つ紹介した。", "研究"),
    (
        "study",
        "{{finding_src:FN-s-study1}}の研究によると、科学的に{{finding_say:FN-s-study1}}" + STUDY2,
        "研究",
    ),
    (
        "study",
        "{{finding_say:FN-s-study1}}\n{{finding_src:FN-s-study1}}の話だ。" + STUDY2,
        "研究",
    ),
    (
        "study",
        "{{finding_src:FN-s-study1}}の研究によると、{{finding_say:FN-s-study1}}、だから夜も続く。"
        + STUDY2,
        "研究",
    ),
    (
        "study",
        "{{finding_src:FN-s-study1}}の研究によると、「{{finding_say:FN-s-study1}}」" + STUDY2,
        "研究",
    ),
    # 4 調査
    ("stats_now", GOOD["stats_now"] + "\n調査によると、Aさんのような人は少なくない。", "調査"),
    ("stats_now", GOOD["stats_now"] + "\n多くの会社員が、同じ夜を過ごす。", "調査"),
    (
        "stats_now",
        GOOD["stats_now"].replace("では、仕事の重さはどうか。", "最新の調査を見る。"),
        "調査",
    ),
    ("ending", GOOD["ending"] + "\n仕事は持ち帰るなと、よく言われる。", "調査"),
    # 4 調査：である調の言い伝えと「分かった」「アンケート」「調べたところ」（Ruling R11）
    ("ending", GOOD["ending"] + "\n仕事を持ち帰る人は多いと言われている。", "調査"),
    ("ending", GOOD["ending"] + "\n夜も働くのは体に悪いと考えられている。", "調査"),
    ("ending", GOOD["ending"] + "\n夜に仕事を考える人は多いそうだ。", "調査"),
    ("ending", GOOD["ending"] + "\n夜に仕事を考えると眠りが浅くなることが分かった。", "調査"),
    ("ending", GOOD["ending"] + "\nアンケートを取ると、Aさんのような人が多い。", "調査"),
    ("ending", GOOD["ending"] + "\nある大学が調べたところ、夜に働く人は多い。", "調査"),
    # 5 数字
    ("stats_now", GOOD["stats_now"] + "\nAさんの同期の半数は、もう帰った。", "数字"),
    ("ending", GOOD["ending"].replace("次の", "３日後の"), "数字"),
    # 6 動き
    ("story", GOOD["story"] + "\n夜まで仕事を考える人は、増え続けている。", "動き"),
    (
        "stats_past",
        GOOD["stats_past"].replace("休みのほうも見てみる。", "休みは今も足りない。"),
        "動き",
    ),
    # 7 効き目
    ("coping", COPING_PRE + "\n" + PROPOSAL + "夜の眠りも深くなる。", "効き目"),
    ("ending", GOOD["ending"] + "\nそれで、仕事が頭から離れる。", "効き目"),
    # 8 である調
    ("ending", GOOD["ending"] + "\nAさんは、席を立ちます。", "である調"),
    ("story", GOOD["story"] + "\n「あの。Aさんは、もう帰りました。", "である調"),
    # 10 順：試した研究は提案より前
    (
        "coping",
        "{{question:t_after}}。{{question2:t_after}}。\n{{finding_src:FN-s-why}}の研究によると、"
        "{{finding_say:FN-s-why}}\n"
        "一つ目の答えはこうだ。{{answer:t_after}}。\n"
        "{{senjin_name:SJ-m}}という人だ。{{senjin_who:SJ-m}}"
        "{{senjin:SJ-m}}\n" + PROPOSAL + "\n"
        "{{finding_src:FN-s-try}}の研究によると、{{finding_say:FN-s-try}}",
        "順",
    ),
    # 11 研究の所
    ("study", GOOD["study"] + "私は、これを大事な話だと思う。", "研究の所"),
    (
        "coping",
        GOOD["coping"].replace(
            "の研究によると、{{finding_say:FN-s-why}}",
            "の研究によると、{{finding_say:FN-s-why}}私の考えでは、ここが要だ。",
        ),
        "研究の所",
    ),
    # 12 名前で指さない
    ("ending", "前の章で見たAさんの、次の月曜日だ。\n" + GOOD["ending"], "名前で指さない"),
    # 13 確かめ方
    ("ending", GOOD["ending"] + "\n試した日と試さない日を見比べてほしい。", "確かめ方"),
    # 14 物語
    ("story", GOOD["story"].replace("\n" + QUOTE, "ここで読む。" + QUOTE), "物語"),
    ("story", GOOD["story"] + "\n{{answer:t_after}}。", "物語"),
    ("story", GOOD["story"] + "\n{{stat_value:s_long@2018}}だった。", "物語"),
    # 15 提案の場所
    ("recap", GOOD["recap"] + "\n{{proposal:t_after}}。", "提案の場所"),
    ("ending", GOOD["ending"] + "\n{{proposal:t_other}}。", "提案の場所"),
]


@pytest.mark.parametrize("role,text,head", EXTRA)
def test_each_rule_fails_alone(s_data, role, text, head):
    assert heads(s_chapter_issues(chapter_with(s_data, role, text), s_data)) == {head}


def test_unresolvable_mark_is_an_issue(s_data):
    """章で使える記号でも、差し込めなければ問題（確かめた短い言い方が無い研究）。"""
    issues = s_chapter_issues(
        chapter_with(s_data, "study", GOOD["study"]), replace(s_data, short={})
    )
    assert heads(issues) == {"記号"}
    assert any("{{finding_say:FN-s-study1}}" in i and "short todo" in i for i in issues)


@pytest.mark.parametrize(
    "role,text",
    [
        # 会話の「」の中の丁寧な言い方は通す（文末は括弧の外で見る）
        ("ending", GOOD["ending"] + "\nAさんは「お先に失礼します。」と言って、席を立った。"),
        ("story", GOOD["story"] + "\n「私」は、「もう帰ります。」とだけ言った。"),
        # 自分のことの増え方（PERSONAL_TREND）と、言った人がいる「言われる」（TOLD_BY）
        ("ending", GOOD["ending"] + "\nあなたの仕事が増えてきて、夜も考えてしまう。"),
        ("ending", GOOD["ending"] + "\nAさんは、上司によく言われる。"),
        ("ending", GOOD["ending"] + "\nAさんは、上司に「まだか」と言われている。"),
        # 様子の「そうだ」と、会話の「そうだ」は言い伝えではない
        ("ending", GOOD["ending"] + "\n帰りの空は、雨が降りそうだ。"),
        ("ending", GOOD["ending"] + "\nAさんは帰りたそうだ。課長は、まだ会社にいそうだ。"),
        ("ending", GOOD["ending"] + "\nAさんは「そうだ、紙に書こう。」と思った。"),
        # 統計の記号の無い段落の「今も」・提案の記号の無い段落の「眠り」
        ("stats_now", GOOD["stats_now"] + "\nAさんは、今も机に向かっている。"),
        ("coping", GOOD["coping"] + "\nAさんは、その夜はよく眠りについた。"),
        # 研究の無い段落の「私は」（対処法の章も、研究の章も）
        ("coping", GOOD["coping"] + "\n私は、この方法がいいと思う。"),
        ("study", GOOD["study"] + "\n私は、これを大事な話だと思う。"),
    ],
)
def test_allowed_exceptions_pass(s_data, role, text):
    assert s_chapter_issues(chapter_with(s_data, role, text), s_data) == []


@pytest.mark.parametrize(
    "title",
    [
        "{{stat_value:s_long@2018}}の重さ",
        "3つの答え",
        "研究が示す夜",
        "調査によると",
        "半数が持ち帰る",
        "仕事が頭から離れる夜",
    ],
)
def test_title_is_checked(s_data, title):
    """見出しは AI が書く。記号・数字・研究と調査の言葉・効き目を入れない（Ruling R2）。"""
    issues = s_chapter_issues(chapter_with(s_data, "study", GOOD["study"], title=title), s_data)
    assert issues and heads(issues) == {"見出し"}
    ok = chapter_with(s_data, "stats_now", GOOD["stats_now"], title="それでも「量」は重い")
    assert s_chapter_issues(ok, s_data) == []


def test_chapter_title_field_is_checked_too(s_data):
    ch = chapter_with(s_data, "study", GOOD["study"])
    ch["title"] = "研究で分かったこと"
    assert heads(s_chapter_issues(ch, s_data)) == {"見出し"}


# --- 最後の見直しの直し（I3・M1・M10） ------------------------------------------------------


def test_work_title_typed_directly_is_an_issue(s_data):
    """作品名・著者名は記号で入れる（A〜D の G1 と同じ _names と fact_leaks）。記号で書けば通る。"""
    typed = GOOD["story"] + "\nこの小説は、午が書いた『夜の机』だ。"
    issues = s_chapter_issues(chapter_with(s_data, "story", typed), s_data)
    assert heads(issues) == {"名前"} and any("『夜の机』" in i for i in issues)
    marked = (
        GOOD["story"]
        + "\nこの小説は、{{author:aozora:101#1/q1}}が書いた{{title:aozora:101#1/q1}}だ。"
    )
    assert s_chapter_issues(chapter_with(s_data, "story", marked), s_data) == []


def test_senjin_name_typed_directly_is_an_issue(s_data):
    name = s_data.senjin["SJ-m"].person_ja
    typed = GOOD["coping"] + f"\n{name}のように、Aさんも書き留める。"
    issues = s_chapter_issues(chapter_with(s_data, "coping", typed), s_data)
    assert heads(issues) == {"名前"} and any(f"「{name}」" in i for i in issues)
    marked = GOOD["coping"] + "\n{{senjin_name:SJ-m}}のように、Aさんも書き留める。"
    assert s_chapter_issues(chapter_with(s_data, "coping", marked), s_data) == []
    # 先人の名前は、ほかの章（先人の記号の無い章）でも直接書かない
    ending = chapter_with(s_data, "ending", GOOD["ending"] + f"\n{name}だ。")
    issues = s_chapter_issues(ending, s_data)
    assert heads(issues) == {"名前"}


def test_book_person_and_year_typed_directly_are_issues(s_data):
    """書誌の人名（person_names）と、背景の年（漢数字の和暦も）は fact_leaks が止める。"""
    data = replace(s_data, person_names=["夏目金之助"])
    typed = GOOD["story"] + "\n書いたのは、夏目金之助という人だ。"
    issues = s_chapter_issues(chapter_with(data, "story", typed), data)
    assert heads(issues) == {"背景"} and any("夏目金之助" in i for i in issues)
    year = GOOD["story"] + "\nこの小説は、明治三十九年に出た。"
    issues = s_chapter_issues(chapter_with(s_data, "story", year), s_data)
    assert heads(issues) == {"背景"} and any("明治三十九年" in i for i in issues)


def test_names_in_the_heading_are_an_issue(s_data):
    """見出しには記号を置けないので、作品名・昔の人の名前も入れない。"""
    name = s_data.senjin["SJ-m"].person_ja
    for title in ("『夜の机』を読む", f"{name}の夜"):
        ch = chapter_with(s_data, "story", GOOD["story"], title=title)
        assert heads(s_chapter_issues(ch, s_data)) == {"見出し"}, title


SOUDA = "「〜そうだ」は書かない"


@pytest.mark.parametrize(
    "line",
    [
        "Aさんは、何か言いたそうだ。",
        "Aさんは、上司に会いたそうだ。",
        "Aさんは、話したそうだ。",
        "Aさんは、何か言いそうだ。",
        "Aさんは、笑いそうだ。",
        "Aさんは、疲れたそうだ。",  # 伝え聞き（過去形＋そうだ）
        "Aさんは、もう寝たそうだ。",
        "夜に仕事を考える人は多いそうだ。",
        "上司から、明日は休みだそうだ。",  # 言った人がいても「そうだ」は書かない
    ],
)
def test_souda_has_the_prompt_message(s_data, line):
    """「〜そうだ」は、プロンプトのとおり伝え聞きでも様子でも書かない。問題の文は言い伝えの
    「誰が言ったかを示せない」ではなく、プロンプトと同じ言い方（M1）。"""
    issues = s_chapter_issues(chapter_with(s_data, "ending", GOOD["ending"] + "\n" + line), s_data)
    assert heads(issues) == {"調査"}
    assert len(issues) == 1 and SOUDA in issues[0] and "ように見える" in issues[0], issues
    assert "誰が言ったか" not in issues[0]


def test_hearsay_keeps_the_hearsay_message(s_data):
    line = "仕事を持ち帰る人は多いと言われている。"
    issues = s_chapter_issues(chapter_with(s_data, "ending", GOOD["ending"] + "\n" + line), s_data)
    assert len(issues) == 1 and "誰が言ったかを示せない" in issues[0] and SOUDA not in issues[0]


@pytest.mark.parametrize(
    "line,ok",
    [
        # 名前・出典・年・動きの記号だけの文では、量の言い方を使わない（数の記号と同じ文で）
        ("多くの会社員が、{{stat_name:s_stress@2025}}に当てはまる。", False),
        ("多くの会社員が、{{stat_src:s_stress@2025}}に答えた。", False),
        ("多くの会社員が、{{stat_year:s_stress@2025}}に答えた。", False),
        (
            "{{stat_name:s_stress@2025}}は{{stat_value:s_stress@2025}}で、多くの会社員が答えた。",
            True,
        ),
    ],
)
def test_quantity_words_need_a_value_mark(s_data, line, ok):
    """M10：「多くの人が」のような量の言い方は、数の記号（stat_value）と同じ文でだけ通す。"""
    ch = chapter_with(s_data, "stats_now", GOOD["stats_now"] + "\n" + line)
    issues = s_chapter_issues(ch, s_data)
    if ok:
        assert issues == []
    else:
        assert heads(issues) == {"調査"} and "{{stat_value:鍵}}" in issues[0], issues


def test_quantity_words_with_only_a_move_mark_are_an_issue(s_data):
    line = (
        "多くの会社員が、{{stat_name:s_long@2018~2025}}の{{stat_move:s_long@2018~2025}}ことを知る。"
    )
    ch = chapter_with(s_data, "stats_past", GOOD["stats_past"] + "\n" + line)
    assert heads(s_chapter_issues(ch, s_data)) == {"調査"}


# --- 2026-12-12 Mac の報告：先人の主語・「〜た、と言える」・例え話の断り -------------------------


def _sents(data, text):
    return sentences(text, resolver_for(data))


def _lead(data, text):
    return [i for s in _sents(data, text) for i in _senjin_lead_issues(s)]


def test_senjin_after_its_name_is_a_double_subject(s_data):
    issues = _lead(s_data, "{{senjin_name:SJ-m}}は、{{senjin:SJ-m}}")
    assert len(issues) == 1 and "主語が二重" in issues[0]


def test_senjin_after_a_subject_word_is_a_double_subject(s_data):
    assert any("主語が二重" in i for i in _lead(s_data, "フランクリンは、{{senjin:SJ-m}}"))


@pytest.mark.parametrize(
    "text", ["{{senjin:SJ-m}}", "たとえば、{{senjin:SJ-m}}", "では、{{senjin:SJ-m}}"]
)
def test_senjin_at_the_head_or_after_a_lead_in_passes(s_data, text):
    assert not any("主語が二重" in i for i in _lead(s_data, text))


@pytest.mark.parametrize(
    "lead",
    [
        "だが、",
        "ところが、",
        "けれども、",
        "もっとも、",
        "まずは、",
        "昔も、",
        "それでも、",
        "でも、",
        "では、",
        "それでは、",
        "ここでは、",
        "しかし、それでも、",  # つなぎの言葉が 2 つ続いても、最後の 1 つで見る
    ],
)
def test_senjin_after_a_conjunction_passes(s_data, lead):
    assert _lead(s_data, lead + "{{senjin:SJ-m}}") == []


@pytest.mark.parametrize(
    "text",
    [
        "これは、{{senjin:SJ-m}}",
        "フランクリンは、{{senjin:SJ-m}}",
        "フランクリンが、{{senjin:SJ-m}}",
        "フランクリンでも、{{senjin:SJ-m}}",  # 「でも」で終わっても、名前のあとなら止める
        "{{senjin_name:SJ-m}}も、{{senjin:SJ-m}}",
    ],
)
def test_senjin_after_a_subject_still_stops(s_data, text):
    assert any("主語が二重" in i for i in _lead(s_data, text))


@pytest.mark.parametrize(
    "text",
    [
        "片づいたかどうかではなく、時刻のほうで、その日の仕事の終わりを決めていた、と言える。",
        "手を動かす前に考える時間を、はじめから一日の中に取っていた、と言える。",
        "失敗を、書き留めて正すものとして扱った、と言える。",
    ],
)
def test_past_inference_about_a_person_is_stopped(s_data, text):
    issues = [i for s in _sents(s_data, text) for i in _inference_issues(s)]
    assert len(issues) == 1 and "と言える" in issues[0]


@pytest.mark.parametrize(
    "text",
    [
        "仕事の終わりを時刻で決めたといえる。",
        "仕事の終わりを時刻で決めていた、とも言える。",
        "仕事の終わりを時刻で決めていた、と言えそうだ。",
        "仕事の終わりを時刻で決めていた、と言えよう。",
        "仕事の終わりを時刻で決めた、と言ってよい。",
        "仕事の終わりを時刻で決めた、と言っていい。",
        "仕事の終わりを時刻で決めていた、と言ってもよい。",
        "毎晩、帳面を読んでいたといえる。",
    ],
)
def test_other_past_inference_forms_are_stopped(s_data, text):
    issues = [i for s in _sents(s_data, text) for i in _inference_issues(s)]
    assert len(issues) == 1 and "と言える" in issues[0], text


def test_inference_message_fits_story_and_parable_sentences(s_data):
    # 物語の人や例え話の文でも出るので、昔の人だけの言い方にしない
    (issue,) = _inference_issues(_sents(s_data, "主人公は、時刻で決めていた、と言える。")[0])
    assert issue.startswith(f"{CHECK}言い直し：人がしたことを「〜た、と言える」のように")
    assert "昔の人・物語の人のしたことは記号の文だけで言い" in issue


def test_present_inference_passes(s_data):
    text = "これは、今の私たちの一日にも同じことが言える。"
    assert [i for s in _sents(s_data, text) for i in _inference_issues(s)] == []


def _parable(data, text, role):
    return [i for s in _sents(data, text) for i in _parable_issues(s, role)]


def test_parable_intro_only_in_stats_now(s_data):
    text = "たとえば、Aさんという物流会社の事務員がいるとしよう。"
    assert _parable(s_data, text, "stats_now") == []
    issues = _parable(s_data, text, "opening")
    assert len(issues) == 1 and "人物を初めて出す章（いまの数字の章）で一度だけ" in issues[0]
    # あとの章で初めて出す人物は、断りを足すのではなく、出さずに描かせる（判定役 judge_v7 と同じ）
    assert (
        "この章で初めて出す人物がいるなら、その人を出さず、いまの数字の章の人物と、"
        "そのまわりの名前の無い人（上司・同僚・家族）で描く"
    ) in issues[0]
    assert _parable(s_data, "実在しない一人の会社員を例え話として思い浮かべてみる。", "opening")


def test_shall_we_is_not_a_parable_intro(s_data):
    assert _parable(s_data, "では、数字を見ていくとしよう。", "opening") == []


def test_chapter_check_calls_the_three_new_checks(s_data):
    text = (
        GOOD["opening"] + "\n実在しない会社員を思い浮かべる。\n仕事の終わりを決めていた、と言える。"
    )
    heads_ = heads(s_chapter_issues(chapter_with(s_data, "opening", text), s_data))
    assert {"例え話", "言い直し"} <= heads_
    coping = GOOD["coping"] + "\n{{senjin_name:SJ-m}}は、{{senjin:SJ-m}}"
    assert any(
        "主語が二重" in i for i in s_chapter_issues(chapter_with(s_data, "coping", coping), s_data)
    )


def prev_chapter(data, role, text, cid):
    """前の章（chapter_id を差し替えた章）。"""
    ch = chapter_with(data, role, text)
    return {**ch, "chapter_id": cid}


BRIDGE = "これは、今の私たちの一日にも重なるところがある。"


def test_a_bridge_ending_repeated_from_an_earlier_chapter_is_stopped(s_data):
    before = prev_chapter(s_data, "stats_now", BRIDGE, "ch4")
    text = GOOD["coping"] + "\nこれは、Aさんの朝にも重なるところがある。"
    now = chapter_with(s_data, "coping", text)
    issues = [i for i in s_chapter_issues(now, s_data, previous=[before]) if "繰り返し" in i]
    assert len(issues) == 1 and "検査：繰り返し" in issues[0] and "ch4" in issues[0]
    assert "重なるところがある" in issues[0]


def test_repeat_check_ignores_marks_quotes_headings_and_short_endings(s_data):
    def repeats(prev_text, text, title="見出し", prev_title="見出し"):
        before = prev_chapter(s_data, "stats_now", prev_text, "ch4")
        before["segments"][0]["text"] = prev_title
        now = chapter_with(s_data, "coping", GOOD["coping"] + "\n" + text, title=title)
        return [i for i in s_chapter_issues(now, s_data, previous=[before]) if "繰り返し" in i]

    mark_end = "今の私たちの一日にも重なる話として、{{finding_say:FN-s-why}}"
    assert repeats(mark_end, mark_end) == []  # 記号で終わる文は比べない
    assert repeats(mark_end + "。", mark_end + "。") == []  # 記号と「。」で終わる文も
    tail = "{{quote:aozora:101#1/q1}}"
    assert repeats(tail + "\nあの夜の机に残した仕事を考えている。", tail) == []
    long_head = "遠い昔の話だが今の職場から遠い話でもない"
    assert repeats("関係のない話。", "あ。", title=long_head, prev_title=long_head) == []
    assert repeats("Aさんは考える。", "Aさんは考える。") == []  # 10 字に満たない
    now = chapter_with(s_data, "coping", GOOD["coping"] + "\n" + BRIDGE)
    assert [i for i in s_chapter_issues(now, s_data) if "繰り返し" in i] == []
    twice = chapter_with(s_data, "coping", GOOD["coping"] + "\n" + BRIDGE + "\n" + BRIDGE)
    assert [i for i in s_chapter_issues(twice, s_data) if "繰り返し" in i] == []  # 同じ章の中


def _opinion(data, prev_texts, text):
    prev = [prev_chapter(data, "stats_now", t, f"ch{4 + i}") for i, t in enumerate(prev_texts)]
    now = chapter_with(data, "coping", GOOD["coping"] + "\n" + text)
    return [i for i in s_chapter_issues(now, data, previous=prev) if "考えの言い方" in i]


def test_opinion_end_repeat_across_chapters(s_data):
    issues = _opinion(
        s_data,
        ["早めに切り上げても遅くないと私は思う。"],
        "その記録は判決ではなく記録だと私は思う。",
    )
    assert len(issues) == 1 and "と私は思う" in issues[0] and "前の章（" in issues[0]


def test_opinion_end_repeat_same_chapter(s_data):
    text = "朝の記録は判決ではないと私は思う。\n夜の記録も判決ではないと私は思う。"
    issues = _opinion(s_data, [], text)
    assert len(issues) == 1 and "この章の前の文" in issues[0] and "夜の記録" in issues[0]


def test_opinion_end_without_watashi_counts(s_data):
    prev = ["早めに切り上げても遅くないと思う。"]
    issues = _opinion(s_data, prev, "記録は判決ではないと私は思う。")
    assert len(issues) == 1


def test_opinion_end_kangaeru_family(s_data):
    issues = _opinion(s_data, ["遅くないと私は考える。"], "記録は判決ではないと私は考えている。")
    assert len(issues) == 1 and "と私は考えている" in issues[0]


def test_opinion_end_different_forms_pass(s_data):
    prev = [
        "遅くないと私は思う。",
        "切り上げてよいのではないか。",
    ]
    text = "私なら、早めに帰ってみたい。\n記録を見返すのは、どうだろうか。"
    assert _opinion(s_data, prev, text) == []


def test_opinion_end_inside_quote_ignored(s_data):
    prev = ["彼は「遅くないと思う」と言った。"]
    assert _opinion(s_data, prev, "記録は判決ではないと私は思う。") == []


def test_opinion_end_after_mark(s_data):
    issues = _opinion(
        s_data,
        ["私の答えはこうだ。{{answer:t_after}}と私は思う。"],
        "記録は判決ではないと私は思う。",
    )
    assert len(issues) == 1


def test_opinion_end_dearoka_repeat_across_chapters(s_data):
    prev = ["遅くてもよいのではないだろうか。"]
    issues = _opinion(s_data, prev, "記録は判決ではないのではないだろうか。")
    assert len(issues) == 1 and "のではないだろうか" in issues[0]


def test_opinion_end_dewanaika_repeat_across_chapters(s_data):
    prev = ["遅くてもよいのではないか。"]
    issues = _opinion(s_data, prev, "記録は判決ではないのではないか。")
    assert len(issues) == 1 and "のではないか" in issues[0]


def test_opinion_end_may_come_back_after_a_chapter_but_only_twice(s_data):
    """同じ形の文末は、回で 2 回まで。間に 1 章あれば、もう 1 回だけ使える。"""
    one = ["遅くないと私は思う。", "切り上げてよいのではないか。"]
    assert _opinion(s_data, one, "記録は判決ではないと私は思う。") == []
    two = ["遅くないと私は思う。", "切り上げてよいと私は思う。", "切り上げてよいのではないか。"]
    issues = _opinion(s_data, two, "記録は判決ではないと私は思う。")
    assert len(issues) == 1 and "前の章までに 2 回使った" in issues[0]


def test_maybe_sentences_have_a_limit(s_data):
    """「〜かもしれない」で終わる文は、章で 2 回・回で 5 回まで。"""
    one = "遅くてもよいのかもしれない。"
    assert _opinion(s_data, [], one + one) == []
    issues = _opinion(s_data, [], one * 3)
    assert len(issues) == 1 and "この章で 3 回" in issues[0]
    issues = _opinion(s_data, [one * 2, one * 2], one * 2)
    assert len(issues) == 1 and "回で 6 回" in issues[0]
    assert _opinion(s_data, [one * 2, one * 2], one) == []
    assert _opinion(s_data, [one * 5], "記録は、朝に見返す。") == []  # この章に無ければ見ない


# --- 道しるべ（答えの数と番号。2026-12-28 オーナー） ----------------------------------------------


def _sign(data, role, text):
    issues = s_chapter_issues(chapter_with(data, role, text), data)
    return [i for i in issues if i.startswith(f"{CHECK}道しるべ")]


def test_the_opening_says_how_many_answers_come(s_data):
    """答えが 2 つ以上の回は、はじめの章で答えの数を言う。数は企画の対処法の章の数。"""
    assert _sign(s_data, "opening", GOOD["opening"]) == []
    silent = GOOD["opening"].replace(SIGNPOST, "")
    issues = _sign(s_data, "opening", silent)
    assert len(issues) == 1 and "答えの数を言う" in issues[0] and "二つ" in issues[0]
    wrong = GOOD["opening"].replace("二つ", "三つ")
    issues = _sign(s_data, "opening", wrong)
    assert len(issues) == 1 and "答えの数が合わない（「三つ」" in issues[0]
    assert wrong.split("\n")[-1] in issues[0]  # どの文のことかを引く
    # 「答え」と同じ段落に無い数は、答えの数と読まない
    other = GOOD["opening"] + "\n机の上には、紙が三つに折れて残っている。"
    assert _sign(s_data, "opening", other) == []
    # 正しい数と同じ文にある別の数と、「一つ」（「一つの物語」「どれか一つ」）は、答えの数と読まない
    for line in (
        "三つの数字と、二つの答えを、順番に話していく。",
        "私の答えを二つと、答えに似た一つの物語を、順番に話していく。",
    ):
        text = GOOD["opening"].replace(SIGNPOST.strip(), line)
        assert _sign(s_data, "opening", text) == [], line
    # 「一つ」だけでは、答えの数を言ったことにならない
    one = GOOD["opening"].replace(SIGNPOST.strip(), "答えは一つではない。")
    assert len(_sign(s_data, "opening", one)) == 1


def test_each_coping_chapter_says_which_answer_it_is(s_data):
    for role, right, wrong in (
        ("coping", "一つ目の答え", "二つ目の答え"),
        ("coping_extra", "二つ目の答え", "一つ目の答え"),
    ):
        assert right in GOOD[role] and _sign(s_data, role, GOOD[role]) == []
        issues = _sign(s_data, role, GOOD[role].replace(right, wrong))
        assert len(issues) == 1 and right in issues[0], role
        issues = _sign(s_data, role, GOOD[role].replace(right, "私の答え"))
        assert len(issues) == 1 and "何番目かを言う" in issues[0], role
    # 前の答えを振り返るのはよい。最後の章だけは「最後の答え」でもよい
    back = GOOD["coping_extra"] + "\n一つ目の答えと合わせて、覚えておきたい。"
    assert _sign(s_data, "coping_extra", back) == []
    last = GOOD["coping_extra"].replace("二つ目の答え", "最後の答え")
    assert _sign(s_data, "coping_extra", last) == []
    early = _sign(s_data, "coping", GOOD["coping"].replace("一つ目の答え", "最後の答え"))
    assert len(early) == 1 and "答えの番号が合わない" in early[0]


def test_the_recap_may_say_the_number_but_not_a_wrong_one(s_data):
    assert _sign(s_data, "recap", GOOD["recap"]) == []
    right = GOOD["recap"].replace("私の答えはこうだ。", "私の答えは二つあった。")
    assert _sign(s_data, "recap", right) == []
    assert len(_sign(s_data, "recap", right.replace("二つ", "三つ"))) == 1


def test_an_episode_with_one_answer_needs_no_signposts(s_data):
    chs = [c for c in s_data.plan["chapters"] if c["role"] != "coping_extra"]
    data = replace(s_data, plan={**s_data.plan, "chapters": chs})
    assert _sign(data, "opening", GOOD["opening"].replace(SIGNPOST, "")) == []
    assert _sign(data, "coping", GOOD["coping"].replace("一つ目の答え", "私の答え")) == []
    assert _sign(data, "coping", GOOD["coping"].replace("一つ目の答え", "一つの答え")) == []
    # 番号と、二つ以上の数は言わない（ほかの答えがあるように聞こえる）
    issues = _sign(data, "coping", GOOD["coping"])
    assert len(issues) == 1 and "この回の答えは一つ" in issues[0] and "一つ目の答え" in issues[0]
    for text in ("私の答えを二つ、順番に話していく。", "二つの答えを、順番に話していく。"):
        assert len(_sign(data, "opening", GOOD["opening"].replace(SIGNPOST.strip(), text))) == 1


# --- 研究を三つの短い文で話す（2026-12-28 オーナー） ----------------------------------------------

THREE = "{{finding_how:FN-s-study1}}{{finding_by:FN-s-study1}}ものだ。{{finding_say:FN-s-study1}}"


def three_data(data, **vals):
    """研究 FN-s-study1 の「誰に何をしたか」の一文が確かめ済みの回。"""
    say = "オランダで働く人に、毎晩その日のことをたずねた研究がある。"
    row = {**data.findings["FN-s-study1"], **vals}
    return replace(
        data,
        short={**data.short, "finding_how:FN-s-study1": SimpleNamespace(say_ja=say)},
        findings={**data.findings, "FN-s-study1": row},
    )


@pytest.mark.parametrize(
    "text,ok",
    [
        (THREE, True),
        # 三つ目の文の前には、決まった言葉だけを置ける
        (THREE.replace("ものだ。", "ものだ。それによると、"), True),
        (THREE.replace("ものだ。", "ものだ。結果はこうだ。"), True),
        ("夜の話から始めたい。" + THREE, True),
        (THREE.replace("ものだ。", "ものだ。驚いたことに、"), False),
        (THREE.replace("ものだ。", "。"), False),
        # 順が違う・足りない・二度言う
        (
            "{{finding_say:FN-s-study1}}{{finding_how:FN-s-study1}}{{finding_by:FN-s-study1}}ものだ。",
            False,
        ),
        (THREE + "\n{{finding_say:FN-s-study1}}", False),
        # 一つの文の形（出典の記号）は、この研究では使えない
        ("{{finding_src:FN-s-study1}}の研究によると、{{finding_say:FN-s-study1}}", False),
    ],
)
def test_a_study_told_in_three_sentences(s_data, text, ok):
    data = three_data(s_data)
    issues = s_chapter_issues(chapter_with(data, "study", text + STUDY2), data)
    if ok:
        assert issues == []
    else:
        assert any(i.startswith(f"{CHECK}研究") for i in issues), issues


def test_the_everyday_example_after_the_study_is_allowed(s_data):
    """研究のあとに、段落を変えて身近な例と語り手の考えを書いてよい（研究の記号の無い段落）。"""
    data = three_data(s_data)
    after = (
        "\n思い当たる人もいるだろう。湯船の中で、明日の返事の文を考えている夜がある。\n"
        "私は、この夜がいちばん長いと思う。"
    )
    assert s_chapter_issues(chapter_with(data, "study", THREE + after + STUDY2), data) == []


# --- 漢数字で言う量（数は記号でだけ入る。小さな数と大げさな言い方は書いてよい） ----------------


@pytest.mark.parametrize(
    "text,word",
    [
        ("私たちは、週に六十時間も机に向かっている。", "六十時間"),
        ("三十年前の職場には、静かな夕方があった。", "三十年前"),
        ("一日に百通の返事を書いて、日が暮れる。", "百通"),
        ("昔の倍は、返事を書いている。", "の倍"),
        ("二倍の速さで片づけても、束は減らない。", "二倍"),
        ("十五回も書き直した朝がある。", "十五回"),
    ],
)
def test_amounts_in_kanji_are_stopped(s_data, text, word):
    issues = s_chapter_issues(chapter_with(s_data, "study", GOOD["study"] + "\n" + text), s_data)
    assert heads(issues) == {"数字"} and f"「{word}」" in issues[0], issues


@pytest.mark.parametrize(
    "text",
    [
        "一時間だけ、机に向かう日がある。",
        "一年前の私たちは、同じ束の前にいた。",
        "人一倍ていねいな人ほど、束の前で手が止まる。",
        "二、三通の返事で、朝が終わる日がある。",
        "同じ文を、二回読み返す。",
        "何十回も書き直した返事が、まだ机にある。",
        "束の片づけ方は、三通りも四通りもある。",
    ],
)
def test_small_and_loose_amounts_pass(s_data, text):
    chapter = chapter_with(s_data, "study", GOOD["study"] + "\n" + text)
    assert s_chapter_issues(chapter, s_data) == []


@pytest.mark.parametrize("mark", ["{{finding_say:FN-s-study1}}", "{{proposal_say:1}}"])
@pytest.mark.parametrize(
    "tail,stops",
    [
        ("、そう聞くと身に覚えがある。", True),
        ("という話だ。", True),
        ("とのことだ。", True),
        ("といっても、束は薄くならない。", False),
        ("ところが、朝はそうもいかない。", False),
        ("とはいえ、朝はそうもいかない。", False),
        ("ときどき、手が止まる。", False),
    ],
)
def test_a_new_sentence_after_a_whole_sentence_mark_passes(mark, tail, stops):
    """文ごと入る記号のすぐあとは、続きの言葉だけを止める（新しい文の頭の「と」は止めない）。"""
    issues = (_say_issues if "finding" in mark else _proposal_say_issues)(mark + tail)
    assert bool(issues) is stops, issues


# --- 読む数は 3〜4 個（2026-12-28 オーナー） ------------------------------------------------------


def test_stats_now_reads_two_numbers_at_most(s_data):
    third = "\n{{stat_name:s_over@2025}}は{{stat_value:s_over@2025}}だ。"
    issues = s_chapter_issues(chapter_with(s_data, "stats_now", GOOD["stats_now"] + third), s_data)
    assert heads(issues) == {"読む数"} and "2 個まで（今は 3 個）" in issues[0]
    # 頭の統計 1 つだけでもよい。頭の統計が無いのは止める
    one = GOOD["stats_now"].replace(NOW_REST, "")
    assert s_chapter_issues(chapter_with(s_data, "stats_now", one), s_data) == []
    rest = GOOD["stats_now"].replace("s_stress@2025", "s_over@2025")
    issues = s_chapter_issues(chapter_with(s_data, "stats_now", rest), s_data)
    assert heads(issues) == {"要る記号"} and any("s_stress@2025" in i for i in issues)


def test_stats_past_reads_only_the_lead_numbers(s_data):
    """昔と比べる章は、頭の統計だけでよい。ほかの統計の数は、記号が使えない。"""
    one = GOOD["stats_past"].replace("休みのほうも見てみる。" + PAST_LEAVE + "\n", "")
    assert "s_leave" not in one
    assert s_chapter_issues(chapter_with(s_data, "stats_past", one), s_data) == []
    more = GOOD["stats_past"] + "\n{{stat_value:s_leave@2025}}だ。"
    assert heads(s_chapter_issues(chapter_with(s_data, "stats_past", more), s_data)) == {"記号"}


def test_a_coping_chapter_may_skip_the_question_but_not_its_second_half(s_data):
    """対処法の章は、答えから入ってよい。問いの前半を読んだら、続き（答えが答える問い）も読む。"""
    answer_first = GOOD["coping"].replace("{{question:t_after}}。{{question2:t_after}}。\n", "")
    assert s_chapter_issues(chapter_with(s_data, "coping", answer_first), s_data) == []
    half = GOOD["coping"].replace("{{question2:t_after}}。", "")
    issues = s_chapter_issues(chapter_with(s_data, "coping", half), s_data)
    assert heads(issues) == {"問い"} and "{{question2:t_after}}" in issues[0]


def test_opinion_end_dewanaika_then_dodarouka_passes(s_data):
    prev = ["遅くてもよいのではないか。"]
    assert _opinion(s_data, prev, "記録を見返すのは、どうだろうか。") == []


def test_opinion_end_futo_omou_not_counted(s_data):
    assert _opinion(s_data, ["遅くないとふと思う。"], "記録は判決ではないと私は思う。") == []


@pytest.mark.parametrize(
    "text",
    ["私の答えは、{{answer:t_after}}。", "答えは、{{answer:t_after}}だ。"],
)
def test_an_answer_mark_right_after_kotae_wa_is_stopped(s_data, text):
    now = chapter_with(s_data, "recap", GOOD["recap"] + "\n" + text)
    issues = [i for i in s_chapter_issues(now, s_data) if "答えの文" in i]
    assert len(issues) == 1 and issues[0].startswith("検査：答えの文：")


@pytest.mark.parametrize(
    "text",
    [
        "私の答えはこうだ。{{answer:t_after}}。",
        "まず、{{answer:t_after}}。",
        "私の答えは、{{answer:t_after}}、ということだ。",
    ],
)
def test_other_answer_sentences_pass(s_data, text):
    now = chapter_with(s_data, "recap", GOOD["recap"] + "\n" + text)
    assert [i for i in s_chapter_issues(now, s_data) if "答えの文" in i] == []


# --- 2026-12-15 Mac の報告：昔の人の前置き・橋渡しの文は時代を言わない --------------------------


def _era(data, role, text):
    issues = s_chapter_issues(chapter_with(data, role, text), data)
    return [i for i in issues if "昔の人の時代" in i]


@pytest.mark.parametrize(
    "role,text,word",
    [
        ("coping", "ここで、ずいぶん昔に生きた一人の名前を挙げたい。", "ずいぶん昔"),
        ("coping", "Aさんが開く手帳と、どこか似た紙が、遠い昔の机の上にもあった。", "遠い昔"),
    ],
)
def test_era_words_outside_marks_stop_in_coping(s_data, role, text, word):
    issues = _era(s_data, role, text)
    assert issues and word in issues[0]


def test_era_word_only_inside_a_mark_passes(s_data):
    from koten.script.s_marks import sentences as _sentences

    row = replace(s_data.senjin["SJ-m"], text_ja="名前は、当時の町で、毎晩書き留めた。")
    data = replace(s_data, senjin={**s_data.senjin, "SJ-m": row})
    ss = _sentences("{{senjin_who:SJ-m}}{{senjin:SJ-m}}", resolver_for(data))
    assert [i for s in ss for i in _old_time_issues(s, "coping_work")] == []


def test_era_word_in_the_story_chapter_passes(s_data):
    ss = _sents(s_data, "当時の庄造は、猫を手放せなかった。")
    assert all(_old_time_issues(s, "story") == [] for s in ss)
    assert any(_old_time_issues(s, "coping_work") for s in ss)


def test_old_time_pattern_words():
    assert OLD_TIME.pattern == "遠い昔|ずいぶん昔|大昔|昔に生き|当時(?!間)|何百年|世紀"


def test_aiming_time_words_like_soutou_jikan_are_not_era(s_data):
    text = "Aさんなら、見積もりの直しに相当時間がかかりそうでも、昼までと決めて手を止める。"
    assert _era(s_data, "coping", text) == []


def test_tojin_still_stops_and_hints_at_parable_wording(s_data):
    issues = _era(s_data, "coping", "入社した当時のことを思い出す。")
    assert issues and "当時" in issues[0]
    assert "入社したころ" in issues[0]


# --- 例え話の人物（2026-12-20 オーナー 質問3） ---------------------------------------------------

PERSONA_HEAD = f"{CHECK}例え話の人物："


def persona_issues(issues):
    return [i for i in issues if i.startswith(PERSONA_HEAD)]


def test_fixture_persona_is_the_first_of_the_ledger(s_data):
    """GOOD の段落の呼び名「Aさん」は、s_data の企画の例え話の人物（台帳の先頭 P01）。"""
    p = s_data.plan["persona"]
    assert (p["id"], p["name"], p["job"], p["age"]) == (
        "P01",
        "Aさん",
        "物流会社の事務員",
        "二十代",
    )
    assert s_data.persona_names == ["Aさん"] * 12


def test_stats_now_needs_the_persona_name(s_data):
    text = GOOD["stats_now"].replace("Aさんという物流会社の事務員", "ひとりの働く人")
    issues = s_chapter_issues(chapter_with(s_data, "stats_now", text), s_data)
    assert issues == [
        f"{PERSONA_HEAD}いまの数字の章で、例え話の人物を『Aさん』の呼び名で出す"
        "（「たとえば、Aさんという物流会社の事務員がいるとしよう。」）"
    ]
    # ほかの章では、呼び名が無くても止めない
    assert s_chapter_issues(chapter_with(s_data, "study", GOOD["study"]), s_data) == []


@pytest.mark.parametrize("other", ["Bさん", "Ｂさん", "kさん", "森さん", "佐々木さん"])
@pytest.mark.parametrize("role", ["stats_now", "coping", "story", "ending"])
def test_other_names_are_stopped_in_every_chapter(s_data, other, role):
    line = f"{other}は、まだ机に向かっている。"
    issues = s_chapter_issues(chapter_with(s_data, role, GOOD[role] + "\n" + line), s_data)
    assert persona_issues(issues) == [
        f"{PERSONA_HEAD}ほかの呼び名（「{other}」）を使わない。この回の例え話の人物は『Aさん』"
        f"（ほかの人は、上司・同僚・家族のような名前の無い人で描く）（「{line}」）"
    ]


def test_the_persona_age_is_stopped(s_data):
    line = "二十代のAさんは、少し早く家を出る。"
    issues = s_chapter_issues(chapter_with(s_data, "ending", GOOD["ending"] + "\n" + line), s_data)
    assert persona_issues(issues) == [
        f"{PERSONA_HEAD}年代（「二十代」）を語りで言わない（年代は暮らしの様子で分かるように"
        f"する）（「{line}」）"
    ]


def test_this_name_and_nameless_people_pass(s_data):
    text = (
        GOOD["ending"] + "\n上司も同僚も、もう帰った。Aさんは、お客さんの電話のあと、家族に"
        "電話をかける。"
    )
    assert s_chapter_issues(chapter_with(s_data, "ending", text), s_data) == []


def test_everyday_san_words_are_not_surnames(s_data):
    """本当にいそうな名字は止めるが、ふだんの「〜さん」は止めない。"""
    text = GOOD["ending"] + "\n店員さんもお母さんも看護師さんも、皆さんも、帰っていく。"
    assert persona_issues(s_chapter_issues(chapter_with(s_data, "ending", text), s_data)) == []


def test_overlapping_names_and_plans_without_persona(s_data):
    """ほかの人の呼び名の一部がこの回の呼び名なら、この回の呼び名を除いて見る。人物の無い企画は
    見ない（koten script が先に補う）。"""
    kobayashi = {**s_data.plan["persona"], "name": "小林さん"}
    data = replace(
        s_data,
        plan={**s_data.plan, "persona": kobayashi},
        persona_names=["小林さん", "林さん"],
    )
    ok = "小林さんは、まだ机に向かっている。"
    ch = chapter_with(data, "ending", GOOD["ending"].replace("Aさん", "小林さん") + "\n" + ok)
    assert s_chapter_issues(ch, data) == []
    bad = chapter_with(data, "ending", GOOD["ending"] + "\n林さんは、もう帰った。")
    assert any("（「林さん」）" in i for i in persona_issues(s_chapter_issues(bad, data)))
    bare = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "persona"})
    text = GOOD["stats_now"].replace("Aさん", "Bさん")
    assert s_chapter_issues(chapter_with(bare, "stats_now", text), bare) == []


# --- 入り方（2026-12-20 オーナー 質問2。koten.plan.layout） ---------------------------------------


def with_layout(data, opening, order="past_first"):
    return replace(data, plan={**data.plan, "layout": {"opening": opening, "order": order}})


QUESTION_OPENING = (
    "今回は、この問いから始めたい。{{question:t_after}}。{{question2:t_after}}。\n"
    "数字と、昔の人の言葉と、一つの物語で考えていく。"
    "今回は、ある物流会社の事務員の一日を思い浮かべながら考える。" + SIGNPOST
)


def test_question_opening_needs_the_question_and_refuses_the_answer(s_data):
    data = with_layout(s_data, "question")
    assert s_chapter_issues(chapter_with(data, "opening", QUESTION_OPENING), data) == []
    missing = s_chapter_issues(chapter_with(data, "opening", GOOD["opening"]), data)
    assert heads(missing) == {"要る記号"} and any("{{question:t_after}}" in i for i in missing)
    early = s_chapter_issues(
        chapter_with(
            data, "opening", QUESTION_OPENING + "\n私の答えはこうだ。{{answer:t_after}}。"
        ),
        data,
    )
    assert any("この章で使えない記号 {{answer:t_after}}" in i for i in early)


def test_scene_opening_needs_no_stat_marks(s_data):
    data = with_layout(s_data, "scene", "now_first")
    text = (
        "たとえば、Aさんという物流会社の事務員がいるとしよう。夕方、紙の下のほうは、まだ手つかずの"
        "まま残っている。\nこの人だけだろうか。数字で見てみる。"
    )
    issues = s_chapter_issues(chapter_with(data, "opening", text), data)
    assert not [i for i in issues if "要る記号" in i], issues


INTRO = "たとえば、Aさんという物流会社の事務員がいるとしよう。"
SCENE_OPENING = (
    INTRO
    + "夕方、紙の下のほうは、まだ手つかずのまま残っている。\nこの人だけだろうか。数字で見てみる。"
    + SIGNPOST
)
NOW_NUMBERS = GOOD["stats_now"].rsplit("\n", 1)[0]  # いまの数字の章の、数を読む段落だけ
# いまの数字の章で、はじめの章の人物に戻る（紹介し直さない）
NOW_BACK = NOW_NUMBERS + "\nAさんの一日に戻ってみる。"


def parable_heads(data, role, text):
    return [
        i
        for i in s_chapter_issues(chapter_with(data, role, text), data)
        if i.startswith(f"{CHECK}例え話")
    ]


def test_scene_layout_moves_the_parable_intro_to_the_opening(s_data):
    data = with_layout(s_data, "scene", "now_first")
    assert s_chapter_issues(chapter_with(data, "opening", SCENE_OPENING), data) == []
    assert s_chapter_issues(chapter_with(data, "stats_now", NOW_BACK), data) == []
    # いまの数字の章で断り直すと止まる（人物を初めて出す章は、はじめの章）
    again = parable_heads(data, "stats_now", GOOD["stats_now"])
    assert len(again) == 1 and "人物を初めて出す章（はじめの章）で一度だけ" in again[0]
    assert "はじめの章の人物と、そのまわりの名前の無い人" in again[0]
    # はじめの章に呼び名が無いと止まる
    nameless = SCENE_OPENING.replace("Aさん", "ある人")
    issues = s_chapter_issues(chapter_with(data, "opening", nameless), data)
    assert any("はじめの章で、例え話の人物を『Aさん』の呼び名で出す" in i for i in issues)
    # いまの数字の章に呼び名が無いと止まる（人物に戻っていない）
    bare = NOW_NUMBERS
    issues = s_chapter_issues(chapter_with(data, "stats_now", bare), data)
    assert [i for i in issues if "例え話の人物" in i] == [
        f"{CHECK}例え話の人物：いまの数字の章で、Aさんの一日に戻っていない（数を読み終えたら、"
        "はじめの章のAさんの場面に呼び名で戻る。紹介し直さない）"
    ]


@pytest.mark.parametrize("layout", [None, "numbers", "question"])
def test_other_layouts_keep_the_parable_intro_in_stats_now(s_data, layout):
    if layout is None:
        data = replace(s_data, plan={k: v for k, v in s_data.plan.items() if k != "layout"})
    else:
        data = with_layout(s_data, layout)
    assert parable_heads(data, "opening", INTRO)
    assert s_chapter_issues(chapter_with(data, "stats_now", GOOD["stats_now"]), data) == []
    issues = s_chapter_issues(chapter_with(data, "stats_now", NOW_NUMBERS), data)
    assert any("いまの数字の章で、例え話の人物を『Aさん』の呼び名で出す" in i for i in issues)


@pytest.mark.parametrize("text", ["ある研究によると、眠りは大事だ。", "元の資料を見てほしい。"])
def test_vague_references_are_stopped(s_data, text):
    issues = s_chapter_issues(chapter_with(s_data, "ending", GOOD["ending"] + "\n" + text), s_data)
    vague = [i for i in issues if "あいまい" in i]
    assert len(vague) == 1 and vague[0].startswith(f"{CHECK}（「{text}」）に、指すものが"), issues
    assert "調査や研究は記号で名前を出し" in vague[0]


@pytest.mark.parametrize(
    "text",
    [
        "悩みがある人たちは多い。",
        "これは私の考えだが、早めに帰るのがいいのではないだろうか。",
        "今回は、ある物流会社の事務員の一日を思い浮かべながら考える。",
    ],
)
def test_ordinary_sentences_are_not_vague(s_data, text):
    issues = s_chapter_issues(
        chapter_with(s_data, "opening", GOOD["opening"] + "\n" + text), s_data
    )
    assert not [i for i in issues if "あいまい" in i], issues


def test_vague_headline_is_stopped(s_data):
    from koten.script.s_checks import headline_issues

    issues = s_chapter_issues(
        chapter_with(s_data, "ending", GOOD["ending"], title="ある調査の話"), s_data
    )
    assert any(
        i.startswith(f"{CHECK}見出し：見出しに、指すものがあいまいな言い方（ある調査）")
        for i in issues
    )
    assert headline_issues("元の資料を見る前に", "タイトル") == [
        "タイトルに、指すものがあいまいな言い方（元の資料）を入れない（何を指すかを名前で書く）"
        "（「元の資料を見る前に」）"
    ]


# ---- 聞き手の猫の文（listener）。猫の段は語りに数えない ----
LISTENER_PASS = [
    "仕事が終わらないのって、段取りが下手なせいなのかな。",
    "へえ。自分だけかと思ってた。",
    "でも、全部ちゃんとやらないと、怒られる気がするんだけど……。",
    "昔の人も、何かを手放せなくて困ったりしたのかな。",
    "なんだか、わかる気がする。",
    "一人じゃなかったんだ。",
    "十分がんばってるよね。",
    "といいつつ、やっぱり気になるな。",
    "うまくいくといいな。",
]
LISTENER_STOP = [
    "4割もいるんだね。",
    "多いね。",
    "研究でもそう言われてるよね。",
    "先に決めれば、きっと楽になるよ。",
    "庄造も手放せなかったんだね。",
    "さっきの数字、すごかったね。",
    "それって本当かな。",
    "{{stat_value:k@2025}}なんだ。",
    "そうなんですね。",
    "へえ。そうなんだ。知らなかった。",
    "三つもあるんだね。",
    "二人もいるんだね。",
    "半分くらいかな。",
    "百人もいるの？",
    "やってみるといいよ。",
    "私はそう思う。",
    "ある調査ではそうらしい。",
    "そうなんですね……。",
    "そうなんですね‥。",
    "すごい。",
]


def listener_seg(text, cid="ch2", n=1):
    return {"seg_id": f"{cid}-l{n}", "kind": "listener", "slot": "open", "text": text}


@pytest.mark.parametrize("text", LISTENER_PASS)
def test_listener_lines_that_pass(s_data, text):
    from koten.script.s_checks import listener_issues

    assert listener_issues(listener_seg(text), s_data, ["庄造"]) == []


@pytest.mark.parametrize("text", LISTENER_STOP)
def test_listener_lines_that_stop(s_data, text):
    from koten.script.s_checks import listener_issues

    issues = listener_issues(listener_seg(text), s_data, ["庄造"])
    assert issues, text
    assert all(i.startswith(CHECK + "猫：") for i in issues)
    assert any(text[:6] in i for i in issues)


def test_listener_segments_are_not_narration(s_data):
    from koten.script.run import chapter_length_issue
    from koten.script.s_checks import _call_count
    from koten.script.writer import ScriptConfig

    base = chapter_with(s_data, "coping", GOOD["coping"])
    cat = listener_seg("なんだか、わかる気がする。", "ch4")
    with_cat = {**base, "segments": [*base["segments"], cat]}
    assert s_chapter_issues(with_cat, s_data) == s_chapter_issues(base, s_data)
    # 猫の段は「試してみてほしい」を数えない・繰り返しの検査に入らない
    call = {**cat, "text": "明日、試してみてほしい。"}
    assert _call_count({"segments": [call]}) == 0
    prev = chapter_with(s_data, "stats_now", "遠い昔の話だが今の職場から遠い話でもない。", "ch3")
    twin = {**cat, "text": "遠い昔の話だが今の職場から遠い話でもない。"}
    again = {**base, "segments": [*base["segments"], twin]}
    assert not [i for i in s_chapter_issues(again, s_data, previous=[prev]) if "繰り返し" in i]
    # 通らない猫の文は、猫の問題として返る
    bad = {**base, "segments": [*base["segments"], listener_seg("多いね。", "ch4")]}
    extra = [i for i in s_chapter_issues(bad, s_data) if i not in s_chapter_issues(base, s_data)]
    assert extra and all(i.startswith(CHECK + "猫：") for i in extra)
    # 章の字数に猫の文が入らない
    cfg = ScriptConfig()
    r = resolver_for(s_data)
    ch = {
        "chapter_id": "ch1",
        "target_sec": 60,
        "segments": [
            {"seg_id": "ch1-s1", "kind": "narration", "text": "あ" * 300},
            {"seg_id": "ch1-l1", "kind": "listener", "text": "い" * 200},
        ],
    }
    assert chapter_length_issue(ch, r, cfg) is None


def test_listener_name_feedback_does_not_ask_for_marks(s_data):
    from koten.script.s_checks import listener_issues

    got = listener_issues(listener_seg("庄造も困ったのかな。"), s_data, ["庄造"])
    assert f"{CHECK}猫：名前を言わない「庄造」" in got[0]
    assert all("記号" not in i for i in got)
    # 名前の一覧が空でも、背景の年などは見る
    leak = listener_issues(listener_seg("明治三十五年のことかな。"), s_data, [])
    assert leak == [] or all(i.startswith(f"{CHECK}猫：") and "記号" not in i for i in leak)


def test_long_run_without_a_comma_is_stopped(s_data):
    """記号の外で、区切りの無いまま 35 字を超えて続く文は止める（声で一回では取れない。2026-12-30 の
    読み直し：1 本目の台本のはじめの章にあった 42 字の文）。記号で入る文の長さは数えない。"""
    long = "迷っているのは弁当のことではなく机に残してきた伝票のどれを明日の朝に片づけるかである。"
    split = "迷っているのは、弁当のことではない。机に残した伝票のどれを、明日の朝に片づけるかだ。"

    def issues(text, role="stats_now"):
        found = s_chapter_issues(chapter_with(s_data, role, GOOD[role] + "\n" + text), s_data)
        return [i for i in found if "読点" in i]

    (issue,) = issues(long)
    assert issue.startswith(f"{CHECK}読点：") and "42字" in issue and "35字" in issue
    assert issues(split) == []
    # 「」の中も声に出る。区切りに「」も数える
    assert issues("Aさんは「" + long.rstrip("。") + "」と考えた。")
    assert issues("あ" * 35 + "。") == [] and len(issues("あ" * 36 + "。")) == 1
    # 記号の前後は別に数える（差し込まれる文は、台帳の確かめた文）
    assert issues("あ" * 30 + "{{stat_name:s_stress@2025}}" + "い" * 30 + "。") == []
