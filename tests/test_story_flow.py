"""あらすじ・人物の状況の下書きと判定（段3-4。設計 §7.2）：コードの確かめ・結果の決め方・流れ。

偽の LLM は、呼ばれた system と user を残し、決めた答えを順に返す（本物の AI は呼ばない）。
"""

import json
import re
from dataclasses import replace

import pytest

from koten.check.compare import CLOSE_RUN, CLOSE_SHARE, wording
from koten.config import DEFAULT_CONFIG_DIR, load_settings
from koten.llm import load_prompt
from koten.script.gates import split_sentences
from koten.story.checks import SHORT_WORK, listening_issues, story_issues, support_issues
from koten.story.flow import (
    CANON_RULES,
    EVIDENCE_MAX,
    KIND_RULES,
    StoryFlowConfig,
    StoryLLMError,
    draft_row,
    story_verdict,
)
from koten.story.ledger import StoryError
from koten.story.material import Block, StoryMaterial, Window

PROMPTS = DEFAULT_CONFIG_DIR.parent / "prompts"
PROMPT_NAMES = ("story_draft_v3", "story_notes_v1", "story_judge_v1")
CFG = StoryFlowConfig()

B1 = "港町の坂の上に古い下宿があり、若い男がひとりで住んでいた。男は毎朝、坂を下りて役所へ通った。"
B2 = (
    "ある雨の日、男は役所の窓口で旧友の健吉に会った。健吉は昔と同じ笑い方をして、今夜いっしょに"
    "飯を食おうと言った。男は返事をためらったが、結局は断れなかった。その晩、二人は港の近くの小さな"
    "店で酒を飲み、学生のころの話をした。健吉はしきりに男の暮らしを尋ねたが、男は自分のことをあまり"
    "話さなかった。店を出ると、雨はもうやんでいた。男はひとりで坂を上って下宿へ帰った。"
)
B3 = "冬になると、男は役所を辞めて郷里の村へ戻った。村の家では年老いた母が待っていた。"
GOOD = (
    "港町の下宿に暮らす若い男は、毎日役所に勤めている。"
    "ある日、男は旧友の健吉と再会し、港の店で昔話をする。"
)
SCENE = "雨の日、男は勤め先で学生のころの友人と出会う。"
COPIED = B1  # 本文をそのまま写した
BLOCKED = {"医療": ["病院"]}
S4 = ["架空心理学入門"]


def check(text, material, kind="synopsis", names=(), support=None):
    if support is None:  # 文ごとに、渡したチャンクをぜんぶ根拠にした
        every = [b.n for w in material.windows for b in w.blocks]
        support = [every for _ in split_sentences(text)]
    return story_issues(
        text,
        kind,
        material,
        support=support,
        s4_titles=S4,
        names=list(names),
        categories=BLOCKED,
    )


def synopsis(*windows, title="架空の港"):
    return StoryMaterial(
        row_id="SY-aozora-101",
        part="synopsis",
        kind="synopsis",
        work_id="aozora:101",
        candidate_id="",
        title=title,
        windows=tuple(Window(tuple(bs)) for bs in windows),
        source_sha="sha",
        span="",
    )


@pytest.fixture
def material():
    return synopsis([Block(1, "", B1), Block(2, "", B2)])


@pytest.fixture
def two_windows():
    return synopsis([Block(1, "", B1), Block(2, "", B2)], [Block(3, "", B3)])


@pytest.fixture
def canon_scene():
    return StoryMaterial(
        row_id="SC-canon-lunyu-1.1",
        part="scene",
        kind="scene",
        work_id="canon:lunyu",
        candidate_id="canon:lunyu:1.1",
        title="論語",
        windows=(Window((Block(1, "本文（I-orig-1.1）", "子曰學而時習之不亦説乎"),)),),
        source_sha="sha",
        span="lunyu:1.1",
        passage="子曰學而時習之不亦説乎",
        english="The Master said, Is it not pleasant to learn?",
        canon=True,
    )


class FakeLLM:
    def __init__(self, name, *answers):
        self.name = name
        self.answers = list(answers)
        self.seen: list[tuple[str, str]] = []

    @property
    def calls(self):
        return len(self.seen)

    @property
    def prompts_used(self):
        systems = {load_prompt(PROMPTS, n)[0]: n for n in PROMPT_NAMES}
        return [systems.get(s, "?") for s, _ in self.seen]

    def complete(self, system, user, schema=None):
        self.seen.append((system, user))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return json.dumps(a, ensure_ascii=False)


def drafter(*answers):
    return FakeLLM("claude-cli:opus@xhigh", *answers)


def judge(*answers):
    return FakeLLM("claude-cli:sonnet@high", *answers)


def draft(text, support, safety="", names=None):
    """下書き役の答え。names は、文で使った名前（この本文の名前は「健吉」だけ）。"""
    if names is None:
        names = [n for n in ("健吉",) if n in text]
    return {"text": text, "names": list(names), "support": support, "safety": safety}


def answer(n=1, verdict="supported", evidence=("港町の坂の上に古い下宿",), problem="", problems=()):
    ns = [n] if isinstance(n, int) else list(n)
    return {
        "sentences": [
            {"n": i, "verdict": verdict, "evidence": list(evidence), "problem": problem} for i in ns
        ],
        "problems": list(problems),
    }


def many(n, *, kind="synopsis"):
    """チャンクが n 個の作品の材料（1 つの区切り）。"""
    blocks = [Block(i, "", f"{i}番目の場面で、男は町の中を歩いた。") for i in range(1, n + 1)]
    return replace(synopsis(blocks), kind=kind)


def heard(text, material, kind="synopsis", support=(), names=()):
    return listening_issues(text, kind, material, support=support, names=names)


def run(material, d, j, **kw):
    return draft_row(
        material, d, j, PROMPTS, CFG, s4_titles=S4, names=["太宰治"], categories=BLOCKED, **kw
    )


# --- コードの確かめ ---------------------------------------------------------------


def test_good_text_has_no_issues(material):
    assert check(GOOD, material) == []


@pytest.mark.parametrize(
    "text,word",
    [
        ("男は町に住む。男は働きます。", "です・ます"),
        ("男は「帰る」と言う。男は帰る。", "「」"),
        ("男は『港』を読む。男は帰る。", "「」『』を使わない"),
        ("男は3人と住む。男は働く。", "数「3」が本文に無い"),
        ("男は自殺を考える。男は働く。", "安全：死因・亡くなり方の言葉（自殺）"),
        ("男は病院へ行く。男は働く。", "安全：除外カテゴリ「医療」の言葉（病院）"),
        ("男は町に住む。", "文の数が1（2〜3文にする）"),
        ("男は町に住む。" * 4, "文の数が4（2〜3文にする）"),
        ("男は町に住む。" * 40, "長すぎる（280字。120字まで）"),
        (COPIED, "近すぎる"),
        ("男は町に住む※。男は働く。", "記号や注を書かない（※）"),
        ("男は{{fact:F1.year}}に住む。男は働く。", "記号や注を書かない（{{"),
        ("男はAIと話す。男は働く。", "記号や注を書かない（AI）"),
        ("男は架空心理学入門を読む。男は働く。", "今の本の書名「架空心理学入門」を書かない（R8）"),
        ("", "文が空"),
    ],
)
def test_story_issues_catch_each_rule(material, text, word):
    issues = check(text, material)
    assert any(word in x for x in issues), issues


def test_first_person_in_a_story_row_is_stopped(material):
    text = "若い作家の名をかたっていた二十一歳の私は、女を連れて鎌倉をめぐっていた。男は歩く。"
    issues = check(text, material)
    assert any("一人称の「私」" in x for x in issues), issues


def test_words_containing_watashi_kanji_pass(material):
    for text in ("男は私立の学校に通う。男は働く。", "男は私的な手紙を書く。男は働く。"):
        assert not any("一人称" in x for x in check(text, material)), text


@pytest.mark.parametrize(
    "text",
    [
        "それが私である。男は働く。",
        "残ったのは私だけだった。男は働く。",
        "私自身も歩いた。男は働く。",
        "わたくしは町に住む。男は働く。",
    ],
)
def test_more_first_person_forms_are_stopped(material, text):
    assert any("一人称の「私」" in x for x in check(text, material)), text


@pytest.mark.parametrize(
    "text",
    [
        "男は公私の区別をつける。男は働く。",
        "男は私立の学校に通う。男は働く。",
        "男は私的な手紙を書く。男は働く。",
        "男は私語を慎む。男は働く。",
    ],
)
def test_words_with_watashi_kanji_are_not_first_person(material, text):
    assert not any("一人称" in x for x in check(text, material)), text


def test_story_draft_v2_rules():
    system = load_prompt(PROMPTS, "story_draft_v2")[0]
    assert "一人称の「私」" in system and "誰がしたことか" in system
    assert "すぐ前後" in system and "心中" in system


def test_story_draft_v3_keeps_the_v2_rules_and_adds_the_listening_rules():
    v2, v3 = (load_prompt(PROMPTS, n)[0] for n in ("story_draft_v2", "story_draft_v3"))
    # v2 の「必ず守ること」「support」「safety」の行は、1 行も落とさない
    missing = [x for x in v2.splitlines() if x.startswith("- ") and x not in v3]
    assert missing == []
    for word in (
        "する人を文の初めに置く",
        "別の人のする文をはさまない",
        "名前（人と、名前のある動物）は、あらすじで 2 つまで、人物の状況でも 2 つまで",
        "話の後ろ半分の出来事は書かない",
        "どんな人かを添える",
        '"names"',
    ):
        assert word in v3 and word not in v2, word
    # 人物の状況の下書き役には、すぐ前に読むあらすじを見せる
    assert "{synopsis}" in load_prompt(PROMPTS, "story_draft_v3")[1]


def test_settings_and_the_default_use_the_same_draft_prompt():
    conf = load_settings(DEFAULT_CONFIG_DIR / "settings.toml").section("story_ledger")
    assert conf["draft_prompt"] == StoryFlowConfig().draft_prompt == "story_draft_v3"
    assert conf["judge_prompt"] == StoryFlowConfig().judge_prompt == "story_judge_v1"


def test_synopsis_rules_start_with_who_the_hero_is():
    """あらすじは耳で聞くので、一文目で主人公が何をしている人かを言い、話の始まりで止める。"""
    assert "一文目で、主人公が何をしている人かを言う" in KIND_RULES["synopsis"]
    assert "話の始まりの状況" in KIND_RULES["synopsis"]
    assert "話の後ろ半分の出来事" in KIND_RULES["synopsis"]


def test_limits_follow_the_kind(material):
    about = "港町の下宿の話である。男は役所に通う。男は旧友と会う。男は郷里へ帰る。男は母と住む。"
    assert any("文の数が5（2〜4文にする）" in x for x in check(about, material, "about"))
    assert any("150字まで" in x for x in check("男は町に住む。" * 22, material, "about"))
    three = check("男は住む。男は通う。男は会う。", material, "scene")
    assert any("文の数が3（1〜2文にする）" in x for x in three)
    assert check(SCENE, material, "scene") == []


def test_numbers_in_the_text_are_allowed_but_chunk_marks_do_not_count(material):
    with_number = synopsis([Block(1, "", B1 + "男は3年そこに住んだ。"), Block(2, "", B2)])
    text = "男は3年港町に住む。男は役所に通う。"
    assert not any("数「3」" in x for x in check(text, with_number))
    # ［c2］の印の「2」は本文の数ではない
    assert any("数「2」" in x for x in check("男は2年港町に住む。男は役所に通う。", material))


def test_number_check_uses_normalized_text():
    full_width = synopsis([Block(1, "", B1 + "男は３年そこに住んだ。"), Block(2, "", B2)])
    assert not any("数「3」" in x for x in check("男は3年港町に住む。男は役所に通う。", full_width))
    half_width = synopsis([Block(1, "", B1 + "男は3年そこに住んだ。"), Block(2, "", B2)])
    assert not any(
        "数「3」" in x for x in check("男は３年港町に住む。男は役所に通う。", half_width)
    )
    assert any("数「4」" in x for x in check("男は４年港町に住む。男は役所に通う。", half_width))


def test_person_name_only_when_in_text(material):
    text = "太宰治は港町の下宿に暮らす。太宰治は毎日役所に勤めている。"
    assert any(
        "人名「太宰治」が本文に無い（作者や実在の人の話は事実の台帳で話す。R6）" in x
        for x in check(text, material, names=["太宰治"])
    )
    with_name = synopsis([Block(1, "", "太宰治は手紙を書いた。" + B1), Block(2, "", B2)])
    assert not any("人名" in x for x in check(text, with_name, names=["太宰治"]))


def test_empty_canon_scene_text_is_not_an_issue(canon_scene, material):
    assert check("", canon_scene, "scene") == []
    scene = replace(material, part="scene", kind="scene")
    assert check("", scene, "scene") == ["文が空"]


# 長い作品の本文：同じ人物・同じ場所の言葉がくり返し出てくる（自分の言葉の要約でも、本文の
# まるごとと比べると 4 字の並びの多くがどこかにある）
WORK_LIKE = (
    "港町の下宿の窓から、健吉は夜の海を見ていた。",
    "健吉は役所に勤めている兄の話をした。",
    "毎日役所へ通う道で、男は母の手紙を読んだ。",
    "坂の上の下宿に暮らす者は、みな港で働いた。",
    "雨の晩、若い男は黙って酒を飲んだ。",
    "郷里の村に暮らす若い女から、手紙が届いた。",
    "男は、毎晩のように坂を下りて港へ行った。",
    "ある日、母は村の店で古い着物を買った。",
    "旧友の健吉と会うと、男はいつも昔話をする。",
    "健吉と再会してから、男は少し変わった。",
    "港の店で、二人は遅くまで飲んだ。",
    "店で昔話をするのが、健吉の癖だった。",
)
CLOSE_WORDS = "言い回しに近すぎる"


def long_work():
    blocks = [Block(1, "", B1), Block(2, "", B2)]
    n = 3
    while sum(len(b.text) for b in blocks) < 60_000:
        k = n % len(WORK_LIKE)
        blocks.append(Block(n, "", "".join(WORK_LIKE[k:] + WORK_LIKE[:k])))
        n += 1
    return synopsis(*(blocks[i : i + 100] for i in range(0, len(blocks), 100)))


def close_issues(issues):
    return [x for x in issues if CLOSE_WORDS in x]


def test_long_body_honest_summary_is_not_too_close():
    work = long_work()
    body = "".join(b.text for w in work.windows for b in w.blocks)
    assert len(body) >= 60_000 and len(work.windows) > 1
    # 本文のまるごとと比べると、4 字の並びの多くが本文のどこかにある（これでは書き直せない）
    run, share = wording(GOOD, body)
    assert run < CLOSE_RUN and share >= CLOSE_SHARE
    # 文ごとに、その文の根拠のチャンクの本文と比べる
    assert close_issues(check(GOOD, work, support=[[1], [2]])) == []


def test_copied_run_anywhere_in_the_body_is_too_close():
    work = long_work()
    # 2 文目は、根拠にしていないチャンクの文を写した（12 字以上同じ並び）
    text = "港町の下宿に暮らす若い男は、毎日役所に勤めている。" + WORK_LIKE[3]
    assert WORK_LIKE[3] == "坂の上の下宿に暮らす者は、みな港で働いた。"
    assert close_issues(check(text, work, support=[[1], [2]])) == [
        "本文の言い回しに近すぎる（22字が同じ並び）"
    ]


def test_sentence_reusing_its_chunk_wording_is_too_close(material):
    # 2 文目は 12 字の並びは無いが、根拠のチャンク［c2］の 4 字の並びの多くを使っている
    second = "男は役所で旧友の健吉に会い、その晩、港の近くの店で学生のころの話をする。"
    run, share = wording(second, B2)
    assert run < CLOSE_RUN and share >= CLOSE_SHARE
    text = "港町の下宿に暮らす若い男は、毎日役所に勤めている。" + second
    assert close_issues(check(text, material, support=[[1], [2]])) == [
        f"文 2 が根拠の本文の言い回しに近すぎる（4字の並びの{share:.0%}が同じ）"
    ]
    # 根拠が空・渡していない番号の文は、近さを数えない（根拠の問題として書き直させる）
    assert close_issues(check(text, material, support=[[1], []])) == []
    assert close_issues(check(text, material, support=[[1], [9]])) == []


def test_support_across_windows_is_an_issue(two_windows):  # Review Focus 1
    assert any(
        "文 1 の根拠が 2 つの区切りにまたがる（1 つの区切りの中の出来事ごとに文を分ける）" == x
        for x in support_issues([[1, 3], [3]], 2, two_windows)
    )
    assert any(
        "文 1 の根拠［c9］は渡した本文に無い（作品の終わりは渡していない）" == x
        for x in support_issues([[9], [1]], 2, two_windows)
    )
    assert support_issues([[1, 2], [3]], 2, two_windows) == []


def test_support_count_and_empty(two_windows):
    assert support_issues([[1]], 2, two_windows) == ["文の数と根拠の数が合わない（文 2・根拠 1）"]
    assert support_issues([[], [1]], 2, two_windows) == ["文 1 に根拠のチャンクが無い"]


# --- 声で聞くだけで分かるための決まり（2026-12-30） -------------------------------


def test_good_text_has_no_listening_issues(material):
    assert heard(GOOD, material, support=[[1], [2]], names=["健吉"]) == []


@pytest.mark.parametrize("kind", ["synopsis", "scene"])
def test_a_sentence_is_at_most_fifty_characters(material, kind):
    fifty = "男は" + "と" * 47 + "。"
    assert len(fifty) == 50 and heard(fifty, material, kind) == []
    long = "男は" + "と" * 48 + "。"
    assert heard("男は歩く。" + long, material, kind) == [
        "文 2 が長い（51字。1 文は 50 字まで。文を分ける）"
    ]


@pytest.mark.parametrize("kind", ["synopsis", "scene"])
def test_at_most_two_names(material, kind):
    text = "一郎は次郎と歩く。猫のタマは三郎を待つ。"
    assert heard("一郎は次郎と歩く。", material, kind, names=["一郎", "次郎"]) == []
    # 同じ名前は 1 つに数える
    assert heard("一郎は次郎と歩く。", material, kind, names=["一郎", "次郎", "一郎"]) == []
    # 名前のある動物も数える
    assert heard(text, material, kind, names=["一郎", "次郎", "タマ", "三郎"]) == [
        "名前が 4 つ（一郎・次郎・タマ・三郎）。名前は 2 つまで"
        "（ほかは「今の妻」「母」のように、関係や仕事で呼ぶ）"
    ]


def test_the_list_of_names_must_match_the_text(material):
    assert heard(GOOD, material, names=["健吉", "次郎"]) == [
        "names の「次郎」が文に無い（文で使った名前を、文に書いたとおりに並べる）"
    ]
    # 一覧の無い答えでは、名前の数を確かめられない
    assert heard(GOOD, material, names=None) == ["names（文で使った名前の一覧）が無い"]


def test_the_synopsis_stays_in_the_first_half():
    twelve = many(12)
    text = "男は町を歩く。男は店に入る。"
    assert heard(text, twelve, support=[[1, 2], [6]]) == []
    assert heard(text, twelve, support=[[1, 2], [6, 7, 9]]) == [
        "文 2 の根拠［c7］［c9］は話の後ろ半分（［c7］から）。あらすじは話の始まりの状況だけにする"
    ]
    # チャンクの数が奇数なら、まん中のチャンクまでを前の半分にする
    assert heard(text, many(13), support=[[1], [7]]) == []
    assert "［c8］から" in heard(text, many(13), support=[[1], [8]])[0]


def test_short_works_and_scenes_are_not_checked_by_half():
    text = "男は町を歩く。男は店に入る。"
    short = many(SHORT_WORK - 1)
    assert heard(text, short, support=[[1], [SHORT_WORK - 1]]) == []
    assert heard(text, many(SHORT_WORK), support=[[1], [SHORT_WORK]]) != []
    # 人物の状況は、引いた一節の場面のこと（話のどこにあってもよい）
    assert heard(text, many(12, kind="scene"), "scene", support=[[11], [12]]) == []


def test_listening_rules_do_not_touch_about_and_canon(canon_scene):
    text = "男は" + "と" * 60 + "。"
    names = ["一郎", "次郎", "三郎"]
    assert heard(text, many(12, kind="about"), "about", support=[[12]], names=names) == []
    assert heard(text, canon_scene, "scene", support=[[1]], names=names) == []
    assert heard(text, canon_scene, "about", support=[[1]], names=None) == []
    for rule in (KIND_RULES["about"], *CANON_RULES.values()):
        assert "名前（人と" not in rule and "する人を文の初めに" not in rule


@pytest.mark.parametrize("kind", ["synopsis", "scene"])
def test_the_judge_also_sees_the_listening_rules(kind):
    """下書き役が一覧に書かなかった名前と、文の組み立ては、判定役が「書き方の決まり」で見る。"""
    rule = KIND_RULES[kind]
    assert "名前（人と、名前のある動物）は 2 つまで" in rule
    assert "する人を文の初めに置き" in rule and "別の人のする文をはさまない" in rule
    # 字数は数えまちがえるので、判定役には言わない（コードが数える）
    assert "50 字" not in rule and "120 字" not in rule


# --- 結果の決め方 ---------------------------------------------------------------


def test_judge_evidence_not_in_text_is_unsupported(material):  # Review Focus 4
    issues, ev = story_verdict(material, 1, [[1]], {0: answer(evidence=["本文に無い作り話"])})
    assert issues == ["文 1 の根拠の抜き出しが本文に見つからない"] and ev == [[]]


def test_evidence_is_cut_checked_and_kept(material):
    long = B2  # 160 字より長い
    a = answer(n=[1, 2], evidence=[long, "作り話", "［c1］港町の坂の上"])
    issues, ev = story_verdict(material, 2, [[1], [2]], {0: a})
    assert issues == []
    # 2 つまで・160 字で切る・本文に無い抜き出しは落とす
    assert ev[1] == [long[:EVIDENCE_MAX]] and len(ev[1][0]) == EVIDENCE_MAX == 160
    # 区切りの［c番号］の印は抜き出しに残さない（本文と照らせればよい）
    a = answer(evidence=["［c1］港町の坂の上", "下宿があり、若い男"])
    assert story_verdict(material, 1, [[1]], {0: a}) == (
        [],
        [["港町の坂の上", "下宿があり、若い男"]],
    )


def test_verdict_divided_and_problems_are_issues(material):
    issues, _ = story_verdict(
        material, 1, [[1]], {0: answer(verdict="divided", problem="言い過ぎ")}
    )
    assert issues == ["文 1：言い過ぎ（divided）"]
    issues, _ = story_verdict(material, 1, [[1]], {0: answer(verdict="unsupported")})
    assert issues == ["文 1：本文から言えない（unsupported）"]
    issues, ev = story_verdict(
        material, 2, [[1], [2]], {0: answer(n=1, problems=["結末を書いている", " "])}
    )
    assert issues == ["文 2 の判定が無い", "判定役：結末を書いている"] and len(ev) == 2


def test_verdict_reads_the_answer_of_each_window(two_windows):
    answers = {0: answer(n=1), 1: answer(n=2, evidence=["郷里の村へ戻った"])}
    issues, ev = story_verdict(two_windows, 2, [[1], [3]], answers)
    assert issues == [] and ev == [["港町の坂の上に古い下宿"], ["郷里の村へ戻った"]]
    # 区切り 2 の文の抜き出しは、区切り 2 の本文にだけ探す
    answers = {0: answer(n=1), 1: answer(n=2)}
    issues, _ = story_verdict(two_windows, 2, [[1], [3]], answers)
    assert issues == ["文 2 の根拠の抜き出しが本文に見つからない"]


# --- 流れ -------------------------------------------------------------------------


def test_flow_passes_and_records_models(material):
    d = drafter(draft(GOOD, [[1], [2]]))
    j = judge(answer(n=[1, 2], evidence=[B2]))
    out = run(material, d, j)
    assert out.status == "ai_checked" and out.issues == []
    assert out.text == GOOD and out.support == [[1], [2]]
    assert out.evidence == [[B2[:EVIDENCE_MAX]], [B2[:EVIDENCE_MAX]]]
    assert all(len(x) <= EVIDENCE_MAX for ev in out.evidence for x in ev)
    assert out.drafter == "claude-cli:opus@xhigh" and out.judge == "claude-cli:sonnet@high"
    assert d.prompts_used == ["story_draft_v3"] and j.prompts_used == ["story_judge_v1"]
    # 区切りが 1 つなら本文をまるごと渡す。判定役には区切りの本文と、番号つきの文と根拠
    assert material.windows[0].text in d.seen[0][1]
    user = j.seen[0][1]
    assert material.windows[0].text in user
    assert "港町の下宿に暮らす若い男は、毎日役所に勤めている。" in user and "c1" in user


def test_flow_rewrites_when_the_listening_rules_are_broken(material):
    text = "港町に住む一郎は次郎と暮らす。ある日、一郎は旧友の健吉と再会し、昔話をする。"
    d = drafter(draft(text, [[1], [2]], names=["一郎", "次郎", "健吉"]), draft(GOOD, [[1], [2]]))
    j = judge(answer(n=[1, 2]))
    out = run(material, d, j)
    assert out.status == "ai_checked" and out.text == GOOD
    assert d.calls == 2 and j.calls == 1  # 決まりに合わない下書きは、判定役に見せない
    assert "名前が 3 つ（一郎・次郎・健吉）" in d.seen[1][1]
    # 名前の一覧の無い答えも、書き直させる
    without = {k: v for k, v in draft(GOOD, [[1], [2]]).items() if k != "names"}
    d = drafter(without, draft(GOOD, [[1], [2]]))
    assert run(material, d, j).status == "ai_checked" and d.calls == 2
    assert "names（文で使った名前の一覧）が無い" in d.seen[1][1]


def test_drafter_is_told_the_limits_of_the_kind(material, canon_scene):
    j = judge(answer(n=[1, 2]))
    d = drafter(draft(GOOD, [[1], [2]]))
    run(material, d, j)
    assert "文の数と字数：2〜3 文、合わせて 120 字まで。1 文は 50 字まで\n" in d.seen[0][1]
    scene = replace(material, part="scene", kind="scene", passage="酒を飲み")
    d = drafter(draft(SCENE, [[2]]))
    run(scene, d, judge(answer()))
    assert "文の数と字数：1〜2 文、合わせて 120 字まで。1 文は 50 字まで\n" in d.seen[0][1]
    # 紹介（about）と古典の決まりは変えない
    d = drafter(draft(GOOD, [[1], [2]]))
    run(replace(material, kind="about"), d, j)
    assert "文の数と字数：2〜4 文、150 字まで\n" in d.seen[0][1]
    d = drafter(draft("", []))
    run(canon_scene, d, j)
    assert "文の数と字数：1〜2 文、120 字まで\n" in d.seen[0][1]


def test_scene_drafter_sees_the_synopsis_read_just_before(material, canon_scene):
    scene = replace(material, part="scene", kind="scene", passage="酒を飲み")
    good = draft(SCENE, [[2]])
    head = "すぐ前に読むあらすじ（人物の状況を書くとき。根拠にしない）：\n"
    d, j = drafter(good), judge(answer())
    assert run(scene, d, j, synopsis="若い男は港町の下宿に暮らす。").status == "ai_checked"
    assert head + "若い男は港町の下宿に暮らす。\n" in d.seen[0][1]
    # 判定役は本文だけで照らす（あらすじを根拠にさせない）。あらすじのあとに読むことは知らせる
    # （「その後」「前の妻」を、何のあとか・誰の妻か分からないと言って止めないように）
    assert "若い男は港町の下宿に暮らす。" not in j.seen[0][1]
    assert "あらすじ（随筆などでは、どんな本かの文）のすぐあとに続けて読む" in j.seen[0][1]
    assert "聞く人は、あらすじに出た人と出来事を、もう知っている" in j.seen[0][1]
    d = drafter(good)
    run(scene, d, judge(answer()))
    assert head + "（なし）\n" in d.seen[0][1]
    # 古典は今までどおり（あらすじを見せない）
    d = drafter(draft("", []))
    run(canon_scene, d, judge(answer()), synopsis="孔子の言葉をまとめた本。")
    assert head + "（なし）\n" in d.seen[0][1]


def test_flow_refuses_the_same_model(material):
    d = drafter(draft(GOOD, [[1], [2]]))
    j = FakeLLM("claude-cli:opus@high", answer())
    with pytest.raises(StoryError, match="同じモデル（claude-cli:opus）") as e:
        run(material, d, j)
    assert "llm.story_judge" in str(e.value) and "D-023" in str(e.value)
    assert d.calls == 0 and j.calls == 0


def test_flow_rewrites_with_feedback_then_drafts(material):
    bad_drafter = drafter(draft("男は港町に住む。", [[1]]))
    j = judge(answer())
    d = run(material, bad_drafter, j)
    assert d.status == "draft" and bad_drafter.calls == 3 and "文の数" in bad_drafter.seen[1][1]
    assert d.issues == ["文の数が1（2〜3文にする）"] and j.calls == 0
    assert "男は港町に住む。" in bad_drafter.seen[1][1]  # 前の下書きも見せる
    # 台帳に書ける形（文の数と根拠・抜き出しの数が同じ）
    assert d.text == "男は港町に住む。" and d.support == [[1]] and d.evidence == [[]]


def test_flow_rewrites_after_the_judge_then_passes(material):
    d = drafter(draft(GOOD, [[1], [2]]))
    j = judge(answer(n=[1, 2], verdict="unsupported", problem="旧友の名が違う"), answer(n=[1, 2]))
    out = run(material, d, j)
    assert out.status == "ai_checked" and d.calls == 2 and j.calls == 2
    assert "文 1：旧友の名が違う（unsupported）" in d.seen[1][1]


def test_draft_with_bad_support_is_fitted_to_the_sentences(material):
    d = run(material, drafter(draft(GOOD, [[1]])), judge(answer()))
    assert d.status == "draft" and any("文の数と根拠の数" in x for x in d.issues)
    assert d.support == [[1], []] and d.evidence == [[], []]


def test_owner_feedback_reaches_the_first_draft(material):
    note = "オーナーのひとこと：主人公は作家ではない"
    d = drafter(draft("男は港町に住む。", [[1]]), draft(GOOD, [[1], [2]]))
    out = run(material, d, judge(answer(n=[1, 2])), feedback=[note])
    assert out.status == "ai_checked"
    assert note in d.seen[0][1]
    assert note in d.seen[1][1] and "文の数" in d.seen[1][1]  # 前の回の問題と一緒に渡す


def test_safety_answer_stops_without_judge(material):
    safety_drafter = drafter(draft("", [], safety="主な出来事が自死の話で避けられない"))
    j = judge(answer())
    d = run(material, safety_drafter, j)
    assert d.status == "draft" and d.issues[0].startswith("安全：") and j.calls == 0
    assert d.issues == ["安全：主な出来事が自死の話で避けられない"] and safety_drafter.calls == 1
    assert d.judge == ""


def test_long_work_notes_then_combine_and_judge_per_window(two_windows):
    notes1 = {
        "notes": [
            {"text": "港町の下宿に住む男が役所に通う", "support": [1]},
            {"text": "区切りの外の番号だけの覚え書き", "support": [3]},
        ]
    }
    notes2 = {"notes": [{"text": "男は郷里の村へ戻る", "support": [3]}]}
    text = "港町の下宿に暮らす男は、毎日役所に勤めている。冬になり、男は郷里の村の母のもとへ戻る。"
    d = drafter(notes1, notes2, draft(text, [[1], [3]]))
    j = judge(answer(n=1), answer(n=2, evidence=["郷里の村へ戻った"]))
    out = run(two_windows, d, j)
    assert d.prompts_used == ["story_notes_v1", "story_notes_v1", "story_draft_v3"]
    assert j.prompts_used == ["story_judge_v1", "story_judge_v1"]
    assert all(w.text in j.seen[i][1] for i, w in enumerate(two_windows.windows))
    w1, w2 = (w.text for w in two_windows.windows)
    # 覚え書きは区切りごとに、その区切りの本文だけで作る
    assert w1 in d.seen[0][1] and w2 not in d.seen[0][1] and w2 in d.seen[1][1]
    # 下書きには本文の代わりに覚え書き（根拠の番号つき）を渡す。区切りの外の番号の覚え書きは渡さない
    final = d.seen[2][1]
    assert w1 not in final and w2 not in final
    assert "港町の下宿に住む男が役所に通う" in final and "c1" in final and "c3" in final
    assert "区切りの外の番号だけの覚え書き" not in final
    # 判定役は、その区切りに根拠のある文だけを見る
    assert "冬になり" not in j.seen[0][1] and "冬になり" in j.seen[1][1]
    assert out.status == "ai_checked"
    assert out.evidence == [["港町の坂の上に古い下宿"], ["郷里の村へ戻った"]]


def test_long_work_judges_only_the_windows_used(two_windows):
    notes = {"notes": [{"text": "覚え書き", "support": [1]}]}
    notes2 = {"notes": [{"text": "覚え書き 2", "support": [3]}]}
    d = drafter(notes, notes2, draft(GOOD, [[1], [2]]))
    j = judge(answer(n=[1, 2]))
    out = run(two_windows, d, j)
    assert out.status == "ai_checked" and j.calls == 1


def test_support_across_windows_is_rewritten_without_judge(two_windows):  # Review Focus 1
    notes = {"notes": [{"text": "覚え書き", "support": [1]}]}
    d = drafter(notes, notes, draft(GOOD, [[1, 3], [3]]))
    j = judge(answer())
    out = run(two_windows, d, j)
    assert out.status == "draft" and j.calls == 0 and d.calls == 2 + 3
    assert any("2 つの区切りにまたがる" in x for x in out.issues)


def test_empty_canon_scene_is_ai_checked_without_judge(canon_scene):
    d = drafter(draft("", []))
    j = judge(answer())
    out = run(canon_scene, d, j)
    assert out.status == "ai_checked" and out.text == "" and j.calls == 0
    assert out.support == [] and out.evidence == [] and out.issues == []
    assert out.judge == "" and out.drafter == "claude-cli:opus@xhigh"
    user = d.seen[0][1]
    # 古典は、一節と、取り込んだ英訳（参考。根拠にしない）を見せる
    assert canon_scene.windows[0].text in user and canon_scene.english in user
    # どのチャンクが引いた節か（前の節・訓読か）は、チャンクの見出しで見せる
    assert "c1：本文（I-orig-1.1）" in user


def test_llm_error_is_story_llm_error(material):
    class Broken:
        name = "claude-cli:opus@xhigh"

        def complete(self, system, user, schema=None):
            return "JSON ではない"

    with pytest.raises(StoryLLMError, match="下書き"):
        run(material, Broken(), judge(answer()))


def test_wikipedia_never_in_prompts(material, two_windows):
    d1 = drafter(draft(GOOD, [[1], [2]]))
    j1 = judge(answer(n=[1, 2]))
    run(material, d1, j1)
    notes = {"notes": [{"text": "覚え書き", "support": [1]}]}
    notes2 = {"notes": [{"text": "覚え書き 2", "support": [3]}]}
    d2 = drafter(notes, notes2, draft(GOOD, [[1], [2]]))
    j2 = judge(answer(n=[1, 2]))
    run(two_windows, d2, j2)
    seen = d1.seen + j1.seen + d2.seen + j2.seen
    assert {n for llm in (d1, j1, d2, j2) for n in llm.prompts_used} == set(PROMPT_NAMES)
    for system, user in seen:
        for part in (system, user):
            assert "wikipedia" not in part.lower() and "ウィキペディア" not in part
        assert not re.search(r"\{[a-z_]+\}", user)  # 埋め残しの差し込み口が無い
        # どの役にも、渡した本文の外の知識（百科事典・解説など）を使わせない
        assert "本文の外の知識" in system and "百科事典" in system
