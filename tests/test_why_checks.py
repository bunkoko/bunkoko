"""「なぜ」の回の台本の、プログラムの検査。わざとこわした台本で、見つけることを確かめる。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from koten.sayings import write_sayings
from koten.script.writer import ScriptConfig
from koten.why.run import check
from tests.why_fixture import (
    ANSWER,
    STUDY_CARD,
    STUDY_TALK,
    WHY,
    WORDS,
    why_config,
    with_study,
    words_row,
    write_why,
)

SHORT = ScriptConfig(min_sec=60, max_sec=900)
QUESTION = "残業は減ったのに、なぜ息つくひまもないのか"
LINE = "仕事の量は、働く時間ほどには減っていないのだろう。"
HOURS = "毎月勤労統計調査では、働く時間も短くなった。"
TEA = "お茶一杯の分だけ先に取っておくのがいいのではないだろうか。"
PEOPLE = ("plain:\n", "people:\n  Bさん: 半年で辞めた新人\nplain:\n")


@pytest.fixture(scope="module")
def config(tmp_path_factory):
    return why_config(tmp_path_factory.mktemp("why"))


def problems(config, *pairs, cfg=SHORT) -> str:
    text = WHY
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new, 1)
    write_why(config, text)
    return "\n".join(check(config, "test", cfg).problems)


def test_the_sample_has_no_problem(config):
    assert problems(config) == ""


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (LINE, "{{question:t_after}}", "使えない記号（{{question:t_after}}）"),
        (HOURS, "毎月勤労統計調査では、働く時間も三割短くなった。", "「三割」を直接書いている"),
        ("雇われて働く人のうちの割合", "雇われて働く30人の割合", "「30人」を直接書いている"),
        ("働く時間は短くなったのか\n", "三倍の忙しさ\n", "「三倍」を直接書いている"),
        ("空いた時間は、どこへ", "二時間は、どこへ", "題名の案：「二時間」は plain に理由を書く"),
        ("say: 七時間}", "say: 九時間}", "「九時間」"),
        ("  百年前: 1906年の言葉から、いままで", "  百年前: cut_day", "plain：「百年前」"),
        ("毎月勤労統計調査では、", "", "どこの調査の数か言っていない（毎月勤労統計調査）"),
        ("÷ {{val:days}}　", "÷ 日数　", "仮定 {{val:days}} が、画面の式に出ていない"),
        ("@2018~2025\n", "@2018~2025\n> 注：いまの数\n", "グラフの段落に、ほかの画面の文字"),
        ("lfs_x@2018~2025\n", "lfs_x@2018~2023\n", "lfs_x@2023"),
        (f"> 問い：{QUESTION}\n> 答え", "> 答え", "答えの画面には、問い"),
        ("> 注：雇われて働く人のうちの割合", "> 出典：総務省", "出典は記号だけで書く"),
        ("> 出来事：{{fact:F-x-cap}}", "> 出来事：上限ができた", "出来事は、台帳の"),
        ("> 提案：お茶一杯の分だけ", "> 提案：お菓子の分だけ", "proposals の text と同じ"),
        (f"> 答え：{ANSWER}", "> 答え：すき間が消えたから", "answer と同じにする"),
        ("働いた人　{{stat_value", "働いた人{{stat_value", "全角の空白を置く"),
        ("（{{stat_year:lfs_x@2025}}）", "", "いつの数か（年）が無い"),
        (
            "> 注：雇われて働く人のうちの割合",
            "> 注：ある調査の割合",
            "あいまいな言い方（ある調査）",
        ),
        ("短くなったのは時間だけ\n", "その理由\n", "章の題に、前後を指す言い方（その）"),
        ("「そろそろ帰ろう」", "「もう帰ろうか」", "「もう帰ろうか」が、台帳の行にも"),
        (TEA, TEA + "夜もよく眠れる。", "効き目を約束する言い方（眠れる）"),
        ("少しずつ減ってきたのだ", "年々減ってきたのだ", "続きのように言わない（年々）"),
        (LINE, "海外の研究では、仕事の量は減っていない。", "研究・実験・論文の話は"),
        (LINE, "多くの人が、いまも忙しいと思っている。", "どれだけの人かの言い方は"),
        (LINE, "百人のうち、ひとりは休めない。", "割合はパーセントで言う（百人のうち）"),
        (LINE, "百人に、ひとりは休めない。", "割合はパーセントで言う（百人に）"),
        (LINE, "仕事の量は減っていないと言われている。", "言い伝えの言い方"),
        (
            LINE,
            "仕事の量は、働く時間が短くなったほどにはちっとも減っていないように私にはどうしても見えてしまう。",
            "「、」",
        ),
        ("猫：残業は減ったのに？", "猫：残業は減りましたよね？", "です・ますで話さない"),
        ("猫：残業は減ったのに？", "猫：え？　ほんと？　なんで？", "一言は 2 文まで"),
        ("猫：残業は減ったのに？", "猫：先に休むのがいいよ。", "提案をしない"),
        ("猫：残業は減ったのに？", "猫：夏目漱石も言ってたよね？", "昔の人の名前"),
        ("猫：残業は減ったのに？", "猫：ぼくは、ひなたで寝てていい？", "自分の話をしない（ぼく）"),
        ("猫：残業は減ったのに？", "猫：ひなたで寝てていい？", "自分の話をしない（ひなた）"),
        (
            "猫：残業は減ったのに？",
            "猫：残業は減ったね。",
            "ほとんどを問いにする（いま 2 のうち 1）",
        ),
        (
            "ここからは、私の推定で話す。",
            "ここからは、数字を足し引きする。",
            "調査の数字でなく考えだと、声で言っていない",
        ),
        ("私の推定を足すと、短く", "短く", "推定を足した答えだと、声と画面"),
        (
            "Aさんの足取りは、早く帰れるのに重い。",
            "足取りは、早く帰れるのに重い。",
            "Aさんが出ていない",
        ),
        ("これは私の考えだが、", "", "「これは私の考えだが、〜」の形"),
        ("明日、仕事を始める前に、お茶", "仕事を始める前に、お茶", "呼びかけが無い"),
        (f"\n{QUESTION}。\n> 問い", "\nなぜだろう。\n> 問い", "はじめの章：回の問い"),
        ("空いた時間は、どこへ消えたのか", "夏目漱石が見たゆとり", "「夏目漱石」を使わない"),
        ("*[息つくひま]も", "息つくひまも", "大きい行の頭に * を 1 つ"),
        ("*[息つくひま]も", "息つく*[ひま]も", "大きい行の頭に * を 1 つ"),
        ("plain:\n", "  spare: {assume: 3, unit: 日, why: x}\nplain:\n", "spare を使っていない"),
        ("plain:\n", "plain:\n  三つ星: x\n", "「三つ星」を使っていない"),
        ("[そろそろ帰ろう]", "[そろそろ帰ろう, またあした]", "「またあした」を使っていない"),
    ],
)
def test_a_broken_script_is_found(config, old, new, message):
    assert message in problems(config, (old, new))


def test_my_own_thought_is_enough_to_open_the_estimate(config):
    """2027-01-01 オーナー「「ここから先は私の考えだが」と言うだけで良い」"""
    here = ("ここからは、私の推定で話す。ひと月に", "ここから先は私の考えだが、ひと月に")
    close = ("私の推定を足すと、短く", "私の考えでは、短く")
    assert problems(config, here, close) == ""


def test_the_estimate_is_not_announced_in_the_first_chapter(config):
    """2027-01-01 オーナー「事前に予告しなくて良い」"""
    line = "Aさんの足取りは、早く帰れるのに重い。"
    found = problems(config, (line, line + "途中からは、私の推定も話す。"))
    assert "はじめの章：推定を話すことを、前もって言わない" in found


def test_the_cat_may_ask_who_was_handed_the_paper(config):
    """「わたした」（渡した）は、猫の「わたし」ではない。"""
    assert problems(config, ("猫：残業は減ったのに？", "猫：その紙、だれにわたしたの？")) == ""


def test_another_person_is_named_only_with_a_line_in_people(config):
    said = (LINE, LINE + "Bさんの席は、きょうから空いている。")
    assert "ほかの呼び名（「Bさん」）を使わない" in problems(config, said)
    assert problems(config, PEOPLE, said) == ""
    two = (LINE, LINE + "Bさんの席も、Cさんの席も空いている。")
    assert "ほかの呼び名（「Cさん」）を使わない" in problems(config, PEOPLE, two)
    assert "people：Bさん を使っていない" in problems(config, PEOPLE)


def test_a_number_said_aloud_must_be_on_the_screen(config):
    line = next(x for x in WHY.splitlines() if x.startswith("> 数字：フルタイム"))
    found = problems(config, (line + "\n", ""))
    assert "{{num:cut}} のもとの数 hours_2018 が、画面に出ていない" in found
    assert "{{num:cut}} のもとの数 hours_2025 が、画面に出ていない" in found


def test_the_office_that_made_the_survey_is_enough(config):
    assert problems(config, ("毎月勤労統計調査では、", "厚生労働省の調べでは、")) == ""


def test_words_people_say_are_not_a_claim_about_people(config):
    said = "上司は「最近の若者は」と言いかけた。"
    assert "どれだけの人かの言い方" in problems(config, (LINE, LINE + said))
    speech = ("speech: [", "speech: [最近の若者は, ")
    assert problems(config, (LINE, LINE + said), speech) == ""
    claim = LINE + said + "最近の若者は、すぐに帰る。"
    assert "どれだけの人かの言い方" in problems(config, (LINE, claim), speech)


def test_a_study_told_aloud_needs_its_card(tmp_path):
    found = "\n".join(check(with_study(why_config(tmp_path), card=""), "test", SHORT).problems)
    assert "FN-s-study1 の研究の画面（> 研究：FN-s-study1）が、同じ章に無い" in found


def test_a_study_card_needs_the_talk(tmp_path):
    talk = "仕事が多い日ほど、帰り道まで仕事のことを考えてしまう。\n"
    config = with_study(why_config(tmp_path), talk=talk, card=STUDY_CARD)
    found = "\n".join(check(config, "test", SHORT).problems)
    assert "FN-s-study1 の研究を、語りで話していない" in found


@pytest.mark.parametrize(
    ("old", "new", "heard"),
    [
        (LINE, LINE + "一日に十五分だけ空いた。", "に十五分"),
        ("猫：残業は減ったのに？", "猫：机のまわりに十七人いるの？", "に十七人"),
    ],
)
def test_ten_after_ni_sounds_like_twenty(config, old, new, heard):
    # 「百人に十三人」は、耳では「百人、二十三人」に聞こえる
    found = problems(config, (old, new))
    assert f"「{heard}」は、耳では「二{heard[1:]}」に聞こえる" in found


@pytest.mark.parametrize(
    "line",
    ["一日のうち十五分だけ空いた。", "ひと月に十日は早く帰る。", "一日に、十五分だけ空いた。"],
)
def test_other_ways_to_say_ten_are_heard_right(config, line):
    assert "耳では" not in problems(config, (LINE, LINE + line))


def test_who_published_a_study_ends_its_own_sentence(tmp_path):
    # 「…らが、2023年に発表した」のすぐあとに次の文を続けると、「発表した仕事のあとの…」と
    # つながって聞こえる
    talk = STUDY_TALK.replace("ものだ。", "")
    assert talk != STUDY_TALK
    found = "\n".join(check(with_study(why_config(tmp_path), talk=talk), "test", SHORT).problems)
    assert "{{finding_by:FN-s-study1}} のあとは「ものだ。」で文を終える" in found


def test_the_study_talk_passes(tmp_path):
    found = "\n".join(check(with_study(why_config(tmp_path)), "test", SHORT).problems)
    assert "finding_by" not in found


def test_only_two_number_sentences_in_a_row_but_three_in_the_estimate(config):
    more = "ひと月では{{num:cut}}。くり返すと{{num:cut}}。"
    old = "ひと月あたりの差は{{num:cut}}になる。"
    assert "数を言う文が 3 つ続く（2 つまで）" in problems(config, (old, old + more))
    old = "一日の分は{{num:cut_day}}だ。"
    assert "数を言う文" not in problems(config, (old, old + more))


def test_the_same_ending_is_a_repeat_but_the_question_is_not(config):
    found = problems(config, (LINE, "職場の人も、少しずつ減ってきたのだ。"))
    assert "同じ言い方で文を終えている" in found


def test_the_length_must_fit(config):
    assert "長さ：見積もりが 1分" in problems(config, cfg=ScriptConfig())


def test_old_words_must_match_the_excerpt(config):
    path = config / "whys" / "test-words.txt"
    path.write_text(WORDS.replace("楽に", "らくに"), "utf-8")
    try:
        assert "MG-test-words の言葉が、抜き書きに一字ずつは無い" in problems(config)
    finally:
        path.write_text(WORDS, "utf-8")


def test_old_words_come_from_one_work(tmp_path):
    config = why_config(tmp_path)
    other = replace(words_row(), saying_id="MG-test-other", person_ja="森鴎外", author_ja="森鴎外")
    other = replace(other, about_ja=other.about_ja.replace("夏目漱石", "森鴎外"))
    other = replace(other, source_ja=other.source_ja.replace("夏目漱石", "森鴎外"))
    write_sayings(config, [words_row(), replace(other, text_ja="けれども実際はどうか？")])
    quote = "{{saying:MG-test-words}}\n"
    text = WHY.replace(f"\n{quote}", f"\n{quote}\n{{{{saying:MG-test-other}}}}\n")
    write_why(config, text)
    assert "一人の、同じ作品から引く" in "\n".join(check(config, "test", SHORT).problems)


def test_what_the_owner_has_not_answered_is_waited_for(tmp_path):
    config = why_config(tmp_path, accepted=False)
    text = WHY.replace("title: {pick: 1, by: オーナー, at: 2026-12-30}\n", "")
    write_why(config, text.replace("取っておく, by: オーナー, at: 2026-12-30}", "取っておく}"))
    got = check(config, "test", SHORT)
    assert got.problems == []  # 返事を待つことは、直すことと分ける
    assert got.waiting == [
        "題名を選んでもらう（title）",
        "提案を確かめてもらう：お茶一杯の分だけ先に取っておく",
        "昔の人の言葉を確かめてもらう：昔よりも生活が楽になっていなければならないはずであります。"
        "（MG-test-words）",
    ]
