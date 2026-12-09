"""形式 S の台本の書き手（koten.script.s_writer と prompts/script_v6.md）。

企画と鍵は tests/test_placeholders_s.py の s_data（ch0 opening・ch1 stats_past・ch2 stats_now・
ch3 study・ch4 coping：t_after・ch5 coping_extra：t_other・ch6 recap・ch7 story・ch8 ending）。
計画の見本の鍵（ch5・t_other・c1・T_OTHER）は、fixture の鍵に置き換えた。偽の書き手は、プロンプトの
「これから書く章：chN（役）」を読み、役ごとに tests/test_s_checks.py の GOOD の段落を返す。
"""

# ruff: noqa: F811
from __future__ import annotations

import json
import re
from dataclasses import replace

from koten.config import REPO_ROOT
from koten.script.gates import resolver_for
from koten.script.run import schema_errors
from koten.script.s_checks import CALL_TO_TRY, s_chapter_issues
from koten.script.s_marks import needs
from koten.script.s_writer import (
    S_FALLBACK_QUESTION,
    S_ROLE_GUIDE,
    S_ROLE_TITLES,
    S_SCHEMA_VERSION,
    SWriter,
)
from koten.script.writer import ScriptConfig
from tests.s_fixture import T_OTHER, TRY_TEXT
from tests.test_placeholders_s import _targets_by_tier, load, planned, s_data, s_env  # noqa: F401
from tests.test_s_checks import GOOD, QUOTE, chapter_with

PROMPTS = REPO_ROOT / "prompts"
CID = "aozora:101#1/q1"  # 物語の候補（QUOTE の鍵）
TITLES = {  # 見本 5 版の見出し（偽の書き手が返す）
    "opening": "仕事が終わらないのはなぜか",
    "stats_past": "時間は本当に減ったのか",
    "stats_now": "それでも「量」は重い",
    "study": "終わらなかった日の夜",
    "coping": "家に帰ってから",
    "coping_extra": "どれからではなく、どこまで",
    "recap": "答えをまとめる",
    "story": "物語で振り返る",
    "ending": "次の月曜日",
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
    assert S_ROLE_GUIDE["coping_extra"] in p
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
    assert "もちろん、これは小説で" in p and "背景の事実の記号は無い" in p
    w.write_chapter(chapter(s_data, "ending"), s_data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert TRY_TEXT in p and T_OTHER["proposal"]["untested"] in p  # 対処法の章の提案
    assert "（なし。記号を使わずに書く）" in p


def test_length_from_seconds(s_data):
    """目安の字数は target_sec × 1 分あたりの字数 / 60。範囲は、秒が数なら長さの検査と同じ ±30%、
    [下, 上] ならその範囲。"""
    fake = FakeSLLM()
    w = writer(fake)
    coping = chapter(s_data, "coping")
    w.write_chapter({**coping, "target_sec": 100}, s_data, previous=[], feedback=[])
    assert "約500字（読み上げて約100秒。350〜650字に収める）" in fake.prompts[-1]
    w.write_chapter({**coping, "target_sec": [100, 140]}, s_data, previous=[], feedback=[])
    assert "約600字（読み上げて約120秒。500〜700字に収める）" in fake.prompts[-1]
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
    ch = writer().build(story, raw)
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


def test_guide_examples_pass_the_checks(s_data):
    """書き方の手本の文（記号の無い文）は、その役の章のプログラムの検査を通る（手本が決まりに
    背かない。見本 5 版の「〜と重なる研究がある」「長く働く人は、はっきり減っている」は直した）。"""
    examples = 0
    for role, guide in S_ROLE_GUIDE.items():
        base = GOOD.get(role)  # coping_work は s_data の企画に無い（書き方は coping と同じ）
        if base is None:
            continue
        for ex in EXAMPLE.findall(guide):
            if "{{" in ex or not ex.endswith("。"):
                continue
            head = base.split("\n")[0] if CALL_TO_TRY.search(ex) else base  # 呼びかけは一度だけ
            assert s_chapter_issues(chapter_with(s_data, role, head + "\n" + ex), s_data) == [], ex
            examples += 1
    assert examples >= 15


def test_unreadable_output_gives_a_title_only_chapter(s_data):
    broken = BrokenLLM()
    d = writer(broken).write_chapter(chapter(s_data, "study"), s_data, previous=[], feedback=[])
    assert broken.calls == 3
    assert d.chapter["title"] == S_ROLE_TITLES["study"]
    assert [s["kind"] for s in d.chapter["segments"]] == ["transition"]
    assert s_chapter_issues(d.chapter, s_data)  # 要る記号が無いので、書き直しに回る


def test_assemble_is_s_15(s_data):
    w = writer()
    drafts = write_all(s_data, w)
    sc = w.assemble(s_data, drafts)
    assert sc["schema_version"] == S_SCHEMA_VERSION == "1.5" and sc["format"] == "S"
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
