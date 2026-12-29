"""短い言葉（名言。config/sayings.csv）を、章のはじめに置く形式 S の台本。

企画の選び方は tests/test_plan_s.py、台帳の決まりは tests/test_sayings.py。ここでは、企画に
名言のある回の、記号・書き方・検査・画面・声・説明欄・判定役を見る。
"""

# ruff: noqa: F811
from __future__ import annotations

import copy
from dataclasses import replace

import pytest

from koten.config import REPO_ROOT
from koten.media.prepare import kit_input, prepare_lines, used_ids
from koten.media.s_screens import s_card_specs
from koten.media.screen_brief import card_texts
from koten.publish_kit.kit import _classic_line
from koten.sayings import accept_sayings, saying_sha, write_sayings
from koten.script.data import load_plan_sayings
from koten.script.gates import g2_license, resolver_for
from koten.script.run import schema_errors
from koten.script.s_checks import quoted_names, repeats_quote, s_chapter_issues
from koten.script.s_judge import S_JUDGE_SCHEMA, SJudge
from koten.script.s_layers import description_lines, screen_items
from koten.script.s_marks import allowed_marks, layout_of, needs, saying_of
from koten.script.s_run import render_s
from tests.test_placeholders_s import (  # noqa: F401
    _targets_by_tier,
    load,
    planned,
    s_data,
    s_env,
    say_data,
)
from tests.test_s_checks import GOOD, chapter_with
from tests.test_s_judge import FakeJudge, all_ok
from tests.test_s_writer import FakeSLLM, write_all, writer
from tests.test_sayings import ok, poem, quoted

ROW = ok(1, targets=("t_after",), themes=(), note="例：昔も今も、一日の重さは変わらないのだろう。")
SID = ROW.saying_id
SAID, ABOUT = f"{{{{saying:{SID}}}}}", f"{{{{saying_about:{SID}}}}}"
AFTER = "そう言いたくなる日は、今の私たちにもある。"
OPENING = f"{SAID}\n{ABOUT}{AFTER}\n" + "\n".join(
    (
        "夕方になっても、やることを書いた紙の下半分は、手つかずのまま残っている。"
        "そういう日、私たちはつい、自分の仕事が遅いせいだと思う。",
        "量が多すぎて終わらない日に、私たちには何ができるのか。私の答えを二つ、順番に話していく。",
    )
)


def with_saying(data, role: str, row=ROW):
    """data の企画の章（role）の始めに、名言（row）を置いた回。"""
    plan = copy.deepcopy(data.plan)
    ch = next(c for c in plan["chapters"] if c["role"] == role)
    ch["saying_id"] = row.saying_id
    if role == "opening":
        plan["layout"] = {"opening": "saying", "order": "past_first"}
    else:
        ch["senjin_id"] = None
    plan["saying"] = {row.saying_id: saying_sha(row)}
    return replace(data, plan=plan, sayings={row.saying_id: row})


def coping_text() -> str:
    """答えの章の語り（昔の人の話の段落を除き、名言から始める）。"""
    rest = [p for p in GOOD["coping"].split("\n") if "{{senjin" not in p]
    return "\n".join([SAID, ABOUT + AFTER, *rest])


def chapter(data, role, text):
    """書き手の build を通した章（記号だけの段落は、引用の段になる）。"""
    plan_ch = next(c for c in data.plan["chapters"] if c["role"] == role)
    raw = {"title": "見出し", "paragraphs": text.split("\n")}
    return writer(FakeSLLM()).build(plan_ch, raw, data.candidates)


def issues(data, role, text):
    return s_chapter_issues(chapter(data, role, text), data)


def test_marks_and_needs_only_in_the_chapter_that_has_the_words(s_data):
    data = with_saying(s_data, "opening")
    plan = {c["role"]: c for c in data.plan["chapters"]}
    assert layout_of(data)["opening"] == "saying"
    assert {SAID, ABOUT} <= set(allowed_marks(plan["opening"], data))
    assert [n.kinds for n in needs(plan["opening"], data)] == [("saying",), ("saying_about",)]
    assert not {SAID, ABOUT} & set(allowed_marks(plan["coping"], data))
    data = with_saying(s_data, "coping")
    plan = {c["role"]: c for c in data.plan["chapters"]}
    assert saying_of(plan["coping"], data) == SID
    kinds = [n.kinds for n in needs(plan["coping"], data)]
    assert kinds[:2] == [("saying",), ("saying_about",)] and ("answer",) in kinds
    # 名言の無い回は、今までと同じ
    assert all("saying" not in m for c in s_data.plan["chapters"] for m in allowed_marks(c, s_data))


def test_an_opening_whose_row_lost_the_owners_check_starts_from_the_numbers(s_data):
    data = replace(with_saying(s_data, "opening"), sayings={})
    opening = data.plan["chapters"][0]
    assert layout_of(data)["opening"] == "numbers"
    assert [n.kinds for n in needs(opening, data)] == [
        n.kinds for n in needs(s_data.plan["chapters"][0], s_data)
    ]
    llm = FakeSLLM()
    writer(llm).write_chapter(opening, data, previous=[], feedback=[])
    assert "昔の人の短い言葉から" not in llm.prompts[-1]


def test_plan_rows_are_read_with_the_owners_check(s_env, s_data):
    plan = with_saying(s_data, "opening").plan
    write_sayings(s_env.config_dir, [ROW])
    assert load_plan_sayings(plan, s_env.config_dir) == ({SID: ROW}, [])
    changed = replace(ROW, evidence="もう一度、確かめ直した。")
    for row, message, usable in (
        (changed, "オーナーの確かめ済みでない", False),
        (replace(changed, checked_sha=saying_sha(changed)), "名言の行が変わった", True),
    ):
        write_sayings(s_env.config_dir, [row])
        found, notes = load_plan_sayings(plan, s_env.config_dir)
        assert (SID in found) is usable and len(notes) == 1 and message in notes[0]
    write_sayings(s_env.config_dir, [])
    assert load_plan_sayings(plan, s_env.config_dir)[1] == [
        f"{SID}：名言の台帳に無い（この章は名言なしで書く）"
    ]


@pytest.mark.parametrize("role", ["opening", "coping"])
def test_the_writer_is_told_how_to_start_from_the_words(s_data, role):
    data = with_saying(s_data, role)
    ch = next(c for c in data.plan["chapters"] if c["role"] == role)
    llm = FakeSLLM()
    writer(llm).write_chapter(ch, data, previous=[], feedback=[])
    prompt = llm.prompts[-1]
    assert ("この章は、名言から" if role == "coping" else "名言から入り") in prompt
    assert f"「{ROW.inline}」。言葉の意味：{ROW.meaning_ja}" in prompt
    assert "最近の人の言葉" not in prompt
    assert ROW.example in prompt and "文はそのまま写さない" in prompt
    if role == "coping":
        assert "昔の人の話を足さない" in prompt and "昔の人の話は無い" not in prompt
        assert "この回の一つ目の答えを話す章" in prompt  # 答えの章の書き方はそのまま続く
    else:
        assert "名言から" in prompt.split("この回の入り方：")[1].splitlines()[0]


def test_good_chapters_with_the_words_pass_the_checks(s_data):
    assert issues(with_saying(s_data, "opening"), "opening", OPENING) == []
    data = with_saying(s_data, "coping")
    assert issues(data, "coping", coping_text()) == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (f"夕方になった。\n{SAID}\n{ABOUT}{AFTER}", "章のはじめの段落に、記号だけで一度だけ置く"),
        (f"昔の人は「{SAID}」と書いた。\n{ABOUT}{AFTER}", "章のはじめの段落に、記号だけで"),
        (f"{SAID}\n{AFTER}{ABOUT}", "言葉のすぐ次の段落の頭に"),
        (f"{SAID}\n{AFTER}\n{ABOUT}", "言葉のすぐ次の段落の頭に"),
        (f"{SAID}\n{ABOUT}と、今の私たちも思う。", "言葉のすぐ次の段落の頭に"),
        (f"{SAID}\n{AFTER}", "誰の言葉か"),
        (AFTER, "名言"),
        (f"{SAID}\n{ABOUT}夏目漱石は、毎日が重かったのだろう。", "「夏目漱石」を直接書かない"),
        (f"{SAID}\n{ABOUT}『草枕』の主人公のように歩く。", "「『草枕』」を直接書かない"),
        (f"{SAID}\n{ABOUT}1番目の言葉は、こう続いていた。", "書き写し"),
    ],
)
def test_misplaced_words_are_stopped(s_data, text, message):
    data = with_saying(s_data, "opening")
    rest = OPENING.split("\n", 2)[2]
    found = issues(data, "opening", f"{text}\n{rest}")
    assert any(message in x for x in found), found


def assembled(data, opening: str = OPENING):
    """偽の書き手の台本に、はじめの章だけ名言の語りを入れた台本。"""
    w = writer(FakeSLLM())
    drafts = write_all(data, w)
    drafts[0].chapter = chapter(data, "opening", opening)
    script = w.assemble(data, drafts)
    for ch in script["chapters"]:
        ch["screen"] = screen_items(ch, data)
    script["description"] = description_lines(script, data)
    return script


def test_script_screen_voice_and_description(s_data):
    data = with_saying(s_data, "opening")
    script = assembled(data)
    assert not schema_errors(script)
    seg = script["chapters"][0]["segments"][0]
    assert (seg["kind"], seg["text"], seg["visual"]) == (
        "quote",
        SAID,
        {"type": "quote_card", "ref": SID},
    )
    r = resolver_for(data, script)
    warnings: list[str] = []
    card = next(c for c in s_card_specs(script, r, warnings) if c.seg_id == seg["seg_id"])
    assert (card.type, card.text, card.source) == ("quote_card", ROW.shown, ROW.source_ja)
    assert warnings == []
    assert used_ids(script)["sayings"] == [SID]
    assert SID not in used_ids(script)["quotes"]
    line = prepare_lines(script, r)[0]
    assert (line.kind, line.display, line.reading) == ("quote", ROW.inline, ROW.spoken)
    kit = kit_input(script, r, fact_sources={}, credits=[], hashtags=[])
    assert kit.hook == f"「{ROW.inline}」{ROW.about_ja}{AFTER}"
    # 出典は、物語の一節と同じ「この動画で読んだ古典」に、著者・作品・場所・底本・URL・権利で出す
    classic = next(c for c in kit.classics if c.title == ROW.source_title)
    text = _classic_line(classic)
    for part in (ROW.author_ja, ROW.source_where, ROW.base_book, ROW.source_url, "保護期間"):
        assert part in text
    shown = "\n".join(render_s(script, data))
    assert f"【名言】「{ROW.inline}」" in shown and f"画面：出典：{ROW.source_ja}" in shown


# 権利の残る、最近の人の言葉（引用の行。2026-12-29 オーナー「はい」）。人も講演も、実在しない例
QUOTE = accept_sayings(
    [quoted(targets=("t_after",))], ["MG-sample-road"], day="2026-12-29", read=["MG-sample-road"]
)[0]
THOUGHT = (
    "歩いている途中の私たちには、今の一歩が何につながるのかは分からない。分からないまま歩いた"
    "先に、つながりが見える日もあるのだろう。"
)


def quote_opening(thought: str = THOUGHT) -> str:
    said, about = (f"{{{{{kind}:{QUOTE.saying_id}}}}}" for kind in ("saying", "saying_about"))
    return "\n".join([said, about + thought, *OPENING.split("\n")[2:]])


def test_recent_words_are_talked_about_longer_than_they_are_quoted(s_data):
    data = with_saying(s_data, "opening", QUOTE)
    llm = FakeSLLM()
    writer(llm).write_chapter(data.plan["chapters"][0], data, previous=[], feedback=[])
    assert "最近の人の言葉を、短く引用するもの" in llm.prompts[-1]
    assert "「昔の人」と言わない" in llm.prompts[-1]
    assert issues(data, "opening", quote_opening()) == []
    (found,) = issues(data, "opening", quote_opening("私たちにも、そんな朝がある。"))
    assert f"引用した言葉（{len(QUOTE.text_ja)} 字）より長く" in found
    # 名前は、記号のほか（語り・章の見出し・動画のタイトル）に書かない。姓だけでも止める
    assert quoted_names(data) == {"エマ・サンプル", "サンプル"}
    assert quoted_names(with_saying(s_data, "opening")) == set()
    ch = chapter(data, "opening", quote_opening())
    ch["title"] = "サンプルの見た道"
    assert any("「サンプル」を入れない" in x for x in s_chapter_issues(ch, data))
    # 引用した言葉は、動画のタイトルに出さない（「、」を足しても、途中からでも止める）
    assert repeats_quote("見えるのは夕方に、なってからと思えない日に", data)
    assert not repeats_quote("先が見えない朝に、何から始めるか", data)
    assert not repeats_quote(ROW.inline, with_saying(s_data, "opening"))  # 昔の人の言葉
    assert g2_license(data)["ok"]


def test_recent_words_on_the_card_and_in_the_description(s_data):
    data = with_saying(s_data, "opening", QUOTE)
    script = assembled(data, quote_opening())
    r = resolver_for(data, script)
    card = next(c for c in s_card_specs(script, r) if c.type == "quote_card")
    assert (card.text, card.source, card.label) == (QUOTE.shown, QUOTE.source_ja, "訳は筆者")
    assert (card.note, card.license_note) == (QUOTE.original, "")
    assert card_texts(card, QUOTE.saying_id) == (
        "最近の人の言葉",
        [QUOTE.text_ja, QUOTE.source_ja, "訳は筆者", f"元の言葉：{QUOTE.original}"],
    )
    kit = kit_input(script, r, fact_sources={}, credits=[], hashtags=[])
    assert kit.quoted == [f"{QUOTE.source_ja}　訳は筆者　{QUOTE.source_url}"]
    assert all(c.title != QUOTE.source_title for c in kit.classics)  # 古典には入れない
    # 説明欄の始めの行（検索の一覧に出る）は、言葉と名前ではなく、次の身近な場面にする
    assert kit.hook.startswith("夕方になっても、") and "サンプル" not in kit.hook


def test_verse_breaks_the_lines_on_the_card_and_reads_the_reading(s_data):
    row = replace(poem(), targets=("t_after",), gloss_ja="働いても、暮らしは楽にならない。")
    data = with_saying(s_data, "opening", row)
    said = f"{{{{saying:{row.saying_id}}}}}"
    r = resolver_for(data)
    assert r.resolve(said) == row.inline and "／" not in r.resolve(said) + r.speak(said)
    assert r.speak(said) == row.reading_ja
    seg = {"seg_id": "ch0-s1", "kind": "quote", "text": said, "read_as": "original"}
    seg["visual"] = {"type": "quote_card", "ref": row.saying_id}
    script = {"chapters": [{"segments": [seg], "screen": []}]}
    (card,) = s_card_specs(script, r)
    assert card.text == row.shown and card.text.count("\n") == 2
    assert card.note == row.gloss_ja


def test_the_judge_sees_the_meaning_and_only_there(s_data):
    data = with_saying(s_data, "opening")
    ch = chapter(data, "opening", OPENING)
    answer = all_ok(ch, data)
    answer["sentences"][0]["problems"] = ["saying_overreach"]
    j = FakeJudge(answer)
    found = SJudge(j, REPO_ROOT / "prompts").judge(ch, data, previous_text="")
    assert len(found) == 1 and "名言の意味を変えている" in found[0]
    assert ROW.meaning_ja in j.prompts[-1] and "saying_overreach" in str(j.schemas[-1])
    assert f"{ROW.person_ja}の言葉「{ROW.inline}」から始まります" in j.prompts[-1]
    # 名言の無い章は、今までと同じ schema と文
    j = FakeJudge()
    SJudge(j, REPO_ROOT / "prompts").judge(
        chapter_with(s_data, "study", GOOD["study"]), s_data, previous_text=""
    )
    assert j.schemas[-1] == S_JUDGE_SCHEMA and "saying_overreach" not in j.prompts[-1]
