"""画面ごとに入れる要素の一覧（koten.media.screen_brief）。

2026-12-28 オーナー「基本的に画面はchatgptに作ってもらうので、含めるべき要素を言ってくれれば
良いです」
"""

from __future__ import annotations

import json
import re

import pytest

from koten.config import REPO_ROOT
from koten.media.model import CardSpec, Line
from koten.media.screen_brief import (
    HEAD_FILE,
    OPEN,
    UNWRITTEN,
    Screen,
    build_screens,
    card_texts,
    describe,
    keep_scenes,
    leave_open,
    same_open,
    same_screens,
    screen_block,
    to_markdown,
)
from koten.visuals.pictures import estimate_timing

COMPARE = {
    "label": "雇われて働く人のうち、週60時間以上働いた人の割合",
    "unit": "%",
    "survey": "労働力調査",
    "publisher": "総務省",
    "value1": "6.9",
    "value2": "4.2",
    "period_label1": "2018年",
    "period_label2": "2020年",
    "year1": "2018",
    "year2": "2020",
    "points": [
        {"period": "2018", "label": "2018年", "value": "6.9"},
        {"period": "2019", "label": "2019年", "value": "6.4"},
        {"period": "2020", "label": "2020年", "value": "4.2"},
    ],
    "cycle": 1,
    "screen_year_notes": ["2019年から、一部の地域ではネットでも答えられる"],
}


def line(sid: str, text: str, kind: str = "narration", ref: str = "") -> Line:
    return Line(sid.split("-")[0], sid, kind, text, text, {"ref": ref}, f"{sid.split('-')[0]}の題")


def long(name: str, n: int) -> str:
    return (name + "あ" * n)[: n - 1] + "。"


LINES = [
    line("ch0-s1", "はたらけどはたらけど", "quote", "MG-takuboku-te"),
    line("ch0-s2", long("そのあとの語り", 60) + long("続き", 60) + long("おわり", 60)),
    line("ch1-s1", "数字の章", "transition"),
    line("ch1-s2", "まず数字だ。"),  # 短い：次の文字の画面と 1 枚
    line("ch1-s3", "割合は下がった。"),
    line("ch1-s4", "へえ。", "listener"),
    line("ch1-s5", "短い語りは、数字を出したまま。"),
    line("ch2-s1", "答えの章", "transition"),
    line("ch2-s2", long("題のあとの長い語り", 50)),
    line("ch2-s3", "答えはこうだ。"),
]
SPECS = [
    CardSpec("ch0-s1", "quote_card", text="はたらけど\nはたらけど", source="石川啄木『一握の砂』",
             note="働いても働いても"),
    CardSpec("ch1-s1", "title_card", title="数字の章"),
    CardSpec("ch1-s3", "line_chart", stat=COMPARE),
    CardSpec("ch2-s1", "title_card", title="答えの章"),
    CardSpec("ch2-s3", "screen_card", lines=[
        {"kind": "thesis", "text": "問い：終わらない日はどうする"},
        {"kind": "thesis", "text": "答え：どこまでやるかを決める"},
    ]),
]  # fmt: skip


def screens():
    return build_screens(estimate_timing(LINES, "E20261228-01"), SPECS)


def test_every_word_is_on_one_screen_in_order():
    got = screens()
    assert [x.n for x in got] == list(range(1, len(got) + 1))
    spoken = "".join(x.display for x in LINES if x.kind not in ("transition", "listener"))
    assert "".join(x.talk for x in got).replace("　", "") == spoken
    for a, b in zip(got, got[1:], strict=False):
        assert abs(a.start + a.seconds - b.start) < 1e-6  # すき間も重なりも無い
    assert got[0].start == 0


def test_titles_and_short_talk_do_not_become_their_own_screens():
    kinds = [x.kind for x in screens()]
    assert kinds == ["昔の人の言葉", "語りだけ", "昔と今の数字", "語りだけ", "答え"]
    number, talk = screens()[2], screens()[3]
    assert number.texts[0] == "章の題：数字の章" and number.talk.startswith("まず数字だ。")
    assert number.talk.endswith("短い語りは、数字を出したまま。")
    assert talk.texts == ["章の題：答えの章"]


def test_each_screen_knows_its_sentences_and_cards():
    """絵を動画に入れるときは、文の鍵から、本物の声の時刻に合わせる（koten.visuals.screens）。"""
    got = screens()
    assert [x.lines for x in got] == [
        ["ch0-s1#0", "ch0-s2#0"],
        ["ch0-s2#1", "ch0-s2#2"],
        ["ch1-s2#0", "ch1-s3#0", "ch1-s5#0"],
        ["ch2-s2#0"],
        ["ch2-s3#0"],
    ]
    assert [(x.title_card, x.text_card) for x in got] == [
        ("", "ch0-s1"), ("", ""), ("ch1-s1", "ch1-s3"), ("ch2-s1", ""), ("", "ch2-s3"),
    ]  # fmt: skip
    assert [x.chapter_id for x in got] == ["ch0", "ch0", "ch1", "ch2", "ch2"]


def test_a_short_end_of_the_talk_joins_the_screen_before():
    parts = [long(name, 105) for name in "甲乙丙"]  # 15 秒ずつ
    lines = [line("ch0-s1", "".join(parts) + "短い終わり。")]
    got = build_screens(estimate_timing(lines, "E20261228-01"), [])
    assert [x.talk for x in got] == [parts[0], parts[1], parts[2] + "短い終わり。"]
    assert [x.lines for x in got] == [["ch0-s1#0"], ["ch0-s1#1"], ["ch0-s1#2", "ch0-s1#3"]]


def test_a_text_screen_stays_until_it_can_be_read():
    lines = [
        line("ch0-s1", "短い歌", "quote", "MG-takuboku-te"),  # 句点で終わらない
        line("ch0-s2", long("誰の歌か", 60) + long("つづき", 60) + long("おわり", 60)),
    ]
    first, second = build_screens(estimate_timing(lines, "E20261228-01"), SPECS[:1])
    assert first.seconds >= 8 and first.talk == "短い歌　" + long("誰の歌か", 60)
    assert second.talk.startswith("つづき") and not second.texts


def test_the_texts_are_the_checked_words_as_they_are():
    texts = screens()[2].texts
    assert texts[1:] == [
        COMPARE["label"],
        "2018年　6.9%",
        "2020年　4.2%",
        "あいだの年（折れ線の点）：2019年 6.4%",
        "出典：「労働力調査」（総務省）を加工して作成",
        "労働力調査：2019年から、一部の地域ではネットでも答えられる",
    ]
    assert screens()[0].texts == [
        "はたらけど／はたらけど",
        "石川啄木『一握の砂』",
        "今の言葉：働いても働いても",
    ]
    story = CardSpec("s", "quote_card", text="一節", source="夏目漱石『道草』", note="注")
    assert card_texts(story, "C-1") == ("物語の原文", ["一節", "夏目漱石『道草』", "注"])
    plans = [{"kind": "thesis", "text": "答え：甲"}, {"kind": "thesis", "text": "提案：乙"}]
    assert card_texts(CardSpec("s", "screen_card", lines=plans))[0] == "提案"
    both = [plans[0], {"kind": "thesis", "text": "答え：丙"}]
    assert card_texts(CardSpec("s", "screen_card", lines=both))[0] == "まとめ"


class DrawLLM:
    name = "draw"
    scene = "机の前に座る人の後ろ姿、窓の外は"

    def __init__(self, *bad: dict, people=()):
        self.bad, self.prompts, self.people = list(bad), [], list(people)

    def complete(self, system, user, schema=None):
        self.prompts.append(user)
        n = len(re.findall(r"^\d+\. （", user, re.M))
        rows = [
            {
                "n": i + 1,
                "scene": f"{self.scene}{'朝昼夜'[i % 3]}",
                "items": ["机"],
            }
            for i in range(n)
        ]
        if self.bad:
            rows[0] = {"n": 1, **self.bad.pop(0)}
        return json.dumps({"people": self.people, "screens": rows}, ensure_ascii=False)


def test_the_ai_writes_only_the_scene_and_never_the_words():
    got, llm = screens(), DrawLLM({"scene": "壁に「締切」と書いた紙が貼ってある", "items": ["紙"]})
    before = [list(x.texts) for x in got]
    answer = describe(got, llm=llm, prompts_dir=REPO_ROOT / "prompts", persona="Aさん")
    assert answer == ({}, [])
    assert len(llm.prompts) == 2 and "絵の中に、字や数字を書かせない" in llm.prompts[1]
    assert "石川啄木『一握の砂』" in llm.prompts[0] and "Aさん" in llm.prompts[0]
    assert all(x.scene for x in got) and [x.texts for x in got] == before


def test_a_screen_the_ai_cannot_write_is_left_blank_and_reported():
    got = screens()
    long_one = {"scene": "机" * 101, "items": ["机"]}
    llm = DrawLLM(long_one, long_one)
    problems = describe(got, llm=llm, prompts_dir=REPO_ROOT / "prompts")[1]
    assert problems == ["画面1：場面が空（もう一度動かすと、書き直す）"]
    assert "（まだ書いていない）" in screen_block(got[0]) and got[1].scene


def script(marked: str = "", role: str = "coping", at: str = "ch0-s2") -> dict:
    """LINES の元の台本。marked は、段落 at（ch0-s2 は、語りだけの画面 2）の頭に足す記号。"""
    chapters: dict[str, list] = {}
    for x in LINES:
        text = (marked if x.seg_id == at else "") + x.display
        chapters.setdefault(x.chapter_id, []).append({"seg_id": x.seg_id, "text": text})
    return {"chapters": [{"role": role, "segments": segs} for segs in chapters.values()]}


def test_chatgpt_invents_the_scene_except_for_facts():
    """2026-12-29 オーナー「はい」：語り・数字・答えの画面は、たとえの場面を ChatGPT が考える。
    研究・提案・昔の人・物語の画面は、事実が変わらないように、場面を書いて渡す。"""

    def left_open(marked="", role="coping", at="ch0-s2"):
        got = screens()
        leave_open(got, script(marked, role, at))
        return [x.n for x in got if x.scene == OPEN]

    assert left_open() == [2, 3, 4, 5]  # 画面1 は、昔の人の言葉
    assert left_open("{{stat_value:anzen@2025}}") == [2, 3, 4, 5]  # 数字は、場面を任せる
    for told in ("finding_say:FN-a", "senjin:SJ-a", "proposal_say:t", "fact:F-a", "title:C-1"):
        assert left_open("{{" + told + "}}") == [3, 4, 5], told  # 語りだけでも、事実の話は書く
    assert left_open(role="story") == [3, 5]  # 物語の章の語りも（文字のある画面は種類で決まる）
    # 引用した人を紹介する文が、語りだけの画面に出るときも書く。あとに続く考えの画面は任せる
    assert left_open("{{saying_about:MG-a}}") == [2, 3, 4, 5]  # 紹介の文は、言葉の画面にある
    assert left_open("{{saying_about:MG-a}}", at="ch2-s2") == [2, 3, 5]


@pytest.mark.parametrize(
    ("kinds", "scene"),
    [
        (("語りだけ", "数字", "昔と今の数字", "問い", "答え", "まとめ"), OPEN),
        (("研究", "提案", "昔の人の言葉", "最近の人の言葉", "昔の人がしたこと"), ""),
        (("物語の紹介", "物語の原文"), ""),
    ],
)
def test_every_kind_of_screen_is_either_left_open_or_told(kinds, scene):
    got = [Screen(i, "章", kind, 0.0, 10.0, "語り。", ["文字"]) for i, kind in enumerate(kinds, 1)]
    leave_open(got, {"chapters": []})
    assert [x.scene for x in got] == [scene] * len(kinds)


def test_the_scenes_where_the_person_tries_a_proposal_are_told():
    """提案を試す場面を任せると、提案に無い行い（書類を切る・捨てる）が絵で足される。"""

    def told(texts: list[str], role: str) -> list[int]:
        lines = [line(f"ch0-s{i}", long(t, 110)) for i, t in enumerate(texts, 1)]
        got = build_screens(estimate_timing(lines, "E1"), [])
        segs = [{"seg_id": x.seg_id, "text": t} for x, t in zip(lines, texts, strict=True)]
        leave_open(got, {"chapters": [{"role": role, "segments": segs}]}, "Aさん")
        return [x.n for x in got if not x.scene]

    talk = ["Aさんは困る", "私なら。{{proposal_say:t}}", "Aさんなら上司に聞く", "先に残りを"]
    assert told(talk, "coping_work") == [2, 3, 4]  # 提案のあとは、その試し方と使い分けの話
    assert told(["私たちは困る", "Aさんは困っていた"], "stats_now") == []
    # おわりの章：名前の出ない段落も、語り手か見る人の話に移るまでは、その人の場面の続き
    day = ["翌朝、Aさんは聞く", "弁当を開けたら仕事をしない", "私たちに選べること", "束は残る"]
    assert told(day, "ending") == [1, 2] and told(day, "recap") == []
    assert told([*day[2:], day[0]], "ending") == [3]
    assert told(day, "close") == [1, 2]  # 「なぜ」の回のおわりの章


def test_why_episodes_tell_the_old_words_and_what_follows_a_proposal():
    """「なぜ」の回の提案は、記号ではなく画面の文字にある。"""
    texts = ["お茶を先に取っておく", "Aさんなら上司に聞く", "店の仕事なら"]
    lines = [line(f"ch0-s{i}", long(t, 110)) for i, t in enumerate(texts, 1)]
    segs = [{"seg_id": x.seg_id, "text": t} for x, t in zip(lines, texts, strict=True)]
    shown = [{"seg_id": "ch0-s1", "kind": "thesis", "text": "提案：お茶を先に取っておく"}]

    def told(role: str, screen: list) -> list[int]:
        got = build_screens(estimate_timing(lines, "E1"), [])
        leave_open(got, {"chapters": [{"role": role, "segments": segs, "screen": screen}]}, "Aさん")
        return [x.n for x in got if not x.scene]

    assert told("tomorrow", shown) == [2, 3] and told("tomorrow", []) == []
    assert told("words", []) == [1, 2, 3]


def test_the_ai_is_asked_only_for_the_scenes_that_are_not_left_open():
    got, llm = screens(), DrawLLM(people=[{"name": "Aさん", "look": "無地の上着"}])
    leave_open(got, script())
    people, problems = describe(got, llm=llm, prompts_dir=REPO_ROOT / "prompts", persona="Aさん")
    assert (people, problems, len(llm.prompts)) == ({}, [], 1)
    assert [x.scene == OPEN for x in got] == [False, True, True, True, True]
    assert got[0].items == ["机"] and not got[1].items  # 頼んでいない画面の答えは使わない
    assert llm.prompts[0].count("・場面を書く）") == 1 and llm.prompts[0].count("・おまかせ）") == 4
    # 任せた画面の語りにだけ名前が出る人も、どの画面でも同じ姿にする
    for x in got:
        x.talk = "Aさんが帰る。"
    assert describe(got, llm=llm, prompts_dir=REPO_ROOT / "prompts", persona="Aさん")[0] == {
        "Aさん": "無地の上着"
    }


def test_the_text_of_the_work_is_given_to_the_ai():
    source = "- 原文の前後：畳屋の前まで乗り着けて行つて、"
    llm = DrawLLM()
    describe(screens(), llm=llm, prompts_dir=REPO_ROOT / "prompts", source=source)
    describe(screens(), llm=llm, prompts_dir=REPO_ROOT / "prompts")
    assert source in llm.prompts[0] and "{source}" not in "".join(llm.prompts)


def test_the_page_says_which_scenes_are_left_open():
    got = screens()
    leave_open(got, script())
    describe(got, llm=DrawLLM(), prompts_dir=REPO_ROOT / "prompts")
    page = to_markdown("題", got, head="{people}", day="2026-12-29")
    assert page.count("\n場面：おまかせ\n") == 4 and "「場面：おまかせ」の 4 枚" in page
    assert same_screens(page, got) and same_open(page, got)
    # 前の決まりで書いた一覧（どの画面にも場面を書いた）は、語りは同じでも、書き直す
    before = page.replace("場面：おまかせ", "場面：机の前に座る人")
    assert same_screens(before, got) and not same_open(before, got)


def test_the_scenes_of_the_same_talk_are_kept():
    """2 つの文を替えただけで、読み直した場面まで書き直され、小説と違う場面が入った（2026-12-30）"""
    old = screens()
    leave_open(old, script())
    old[0].scene, old[0].items = "机の前に座る人", ["机", "人"]
    old[1].scene, old[1].items = UNWRITTEN, []
    page = to_markdown("題", old, head="{people}", day="2026-12-30")
    new = screens()
    new[2].scene = OPEN
    keep_scenes(page, new)
    assert (new[0].scene, new[0].items) == ("机の前に座る人", ["机", "人"])
    assert [x.scene for x in new[1:]] == ["", OPEN, "", ""]  # 空の場面と「おまかせ」は写さない
    new = screens()
    new[0].talk += "足した文。"
    keep_scenes(page, new)
    assert not new[0].scene and not new[0].items


def test_a_person_who_comes_back_has_one_look_for_all_screens():
    looks = [
        {"name": "Aさん", "look": "短い上着を着た、丸い頭の人"},
        {"name": "健三", "look": "着物の人"},  # どの場面にも出てこない
    ]
    llm = DrawLLM(people=looks)
    llm.scene = "机に向かうAさんの後ろ姿、窓の外は"
    prompts = REPO_ROOT / "prompts"
    people, problems = describe(screens(), llm=llm, prompts_dir=prompts, persona="Aさん・会社員")
    assert people == {"Aさん": looks[0]["look"]} and problems == []
    # 絵を受け取ったあとで書き直しても、前の姿のまま（1 本の動画の途中で、服が変わらない）
    before = {"Aさん": "無地の長い上着", "健三": "着物"}
    asked = {"prompts_dir": prompts, "persona": "Aさん・会社員"}
    people, problems = describe(screens(), llm=llm, looks=before, **asked)
    assert people == {"Aさん": "無地の長い上着"} and problems == []
    llm.people = []
    people, problems = describe(screens(), llm=llm, **asked)
    assert not people and problems == ["people に、何枚もの画面に出るAさんの姿が無い"]
    assert problems[0] in llm.prompts[-1]  # 一度は書き直させる


def test_the_page_has_one_block_to_paste_per_chapter():
    got = screens()
    describe(got, llm=DrawLLM(), prompts_dir=REPO_ROOT / "prompts")
    head = (REPO_ROOT / "templates" / HEAD_FILE).read_text("utf-8")
    page = to_markdown("題", got, head=head, day="2026-12-28", people={"Aさん": "無地の上着"})
    blocks = re.findall(r"```text\n(.*?)\n```", page, re.S)
    assert len(blocks) == 1 + 3 and "・Aさん：無地の上着" in blocks[0] and "{" not in blocks[0]
    assert all(f"【画面{x.n}】" in "".join(blocks[1:]) for x in got)
    assert "文字：絵には描かない" in blocks[0]  # 確かめた文字を、AI に書かせない
    assert "5 枚（文字のある画面 3 枚・章の題だけの画面 1 枚・絵だけの画面 1 枚）" in page
