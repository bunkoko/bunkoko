"""形式 S の台本の物語の章：あらすじ（{{synopsis:ID}}）と人物の状況（{{scene:ID}}）の記号（段3-4）。

企画は tests/test_placeholders_s.py の planned（物語の行の無い形）。この企画の物語の候補
（aozora:101#1/q1）の作品と一節に、あらすじ・人物の状況の行を台帳に書いて build_story し、
refresh_story で企画に ID と指紋を入れる（koten story draft のあとと同じ形）。偽の書き手・判定役は
tests/test_script_s.py のもの（本物の AI は呼ばない）。
"""

# ruff: noqa: F811
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import ANY

import pytest

from koten.db import connect
from koten.media.prepare import used_ids
from koten.media.screen_brief import story_source
from koten.plan.planner import refresh_story
from koten.script.data import EpisodeData
from koten.script.gates import resolver_for
from koten.script.placeholders import STORY_KINDS, UnresolvedPlaceholder
from koten.script.s_checks import CHECK, s_chapter_issues
from koten.script.s_judge import SJudge
from koten.script.s_layers import screen_items
from koten.script.s_marks import Need, allowed_marks, mark, needs
from koten.story.ledger import build_story, scene_id, synopsis_id
from tests.test_placeholders_s import _targets_by_tier, load, planned, s_env  # noqa: F401
from tests.test_s_checks import GOOD, QUOTE, chapter_with
from tests.test_s_judge import FakeJudge
from tests.test_s_writer import GUIDE, SYSTEM, FakeSLLM, writer
from tests.test_script_s import PROMPTS, Counting, Judge, Writer, row_of, run
from tests.test_story_ledger import put_scene, put_syn, scene, syn

SYN = (
    "勤め人の男が、家に帰ってからも帳簿の続きを広げる話である。"
    "男は、灯りの下で明日の段取りを繰り返し確かめる。"
)
SCENE = "男は夕食を終えたあと、ひとりで書斎に戻ったところである。"
WHY = "この小説を読むのは、家に帰っても仕事のことを考えてしまう人が出てくるからだ。"
OLD_CONTEXT = "原文の前の場面を、前後の文脈に書いてあることだけで短く言う"


def plan_of(s_env, eid):
    conn = connect(s_env.ssd_root)
    return json.loads(
        conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )


def save_plan(s_env, eid, plan):
    conn = connect(s_env.ssd_root)
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
            (json.dumps(plan, ensure_ascii=False), eid),
        )


def story_of(plan):
    return next(c for c in plan["chapters"] if c["role"] == "story")


def write_rows(s_env, plan, *, syn_kw=None, scene_kw=None, rows=True):
    """企画の物語の候補の作品にあらすじ、一節に人物の状況の行を書き、SSD の表を作り直す。"""
    cid = story_of(plan)["candidate_ids"][0]
    work = next(s["work_id"] for s in plan["selection"] if s["candidate_id"] == cid)
    if rows:
        put_syn(s_env.config_dir, syn(work, SYN, **(syn_kw or {})))
        put_scene(s_env.config_dir, scene(cid, SCENE, **(scene_kw or {})))
        build_story(connect(s_env.ssd_root), s_env.config_dir)
    return cid, synopsis_id(work), scene_id(cid)


def story_env(s_env, **kw):
    """行を書いてから、企画の物語の章に ID と指紋を入れる（story draft のあとと同じ形）。"""
    eid = planned(s_env)
    plan = plan_of(s_env, eid)
    cid, sid, scid = write_rows(s_env, plan, **kw)
    save_plan(s_env, eid, refresh_story(connect(s_env.ssd_root), plan))
    data = load(s_env, eid)
    return SimpleNamespace(
        env=s_env, eid=eid, cid=cid, sid=sid, scid=scid, data=data, ch=story_of(data.plan)
    )


@pytest.fixture
def s_story(s_env):
    return story_env(s_env)


def story_text(st, *, synopsis=None, scene_p=None, order=("syn", "scene", "quote")):
    """物語の章の段落（作品の紹介 → 読むわけ → あらすじ → 状況 → 原文 → 似ている所 →
    ことわり）。order で 3 つの並びを変える。"""
    parts = {
        "syn": synopsis if synopsis is not None else mark("synopsis", st.sid),
        "scene": scene_p if scene_p is not None else mark("scene", st.scid),
        "quote": QUOTE,
    }
    head, rest = GOOD["story"].split("\n" + QUOTE + "\n")
    return "\n".join([head, WHY, *(parts[k] for k in order), rest])


def issues_of(st, text, role="story"):
    return s_chapter_issues(chapter_with(st.data, role, text), st.data)


# --- 差し込み・読み込み -----------------------------------------------------------------


def test_resolver_speaks_synopsis_and_scene(s_story):
    st = s_story
    r = resolver_for(st.data)
    assert STORY_KINDS == ("synopsis", "scene")
    assert r.resolve(mark("synopsis", st.sid)) == r.speak(mark("synopsis", st.sid)) == SYN
    assert r.resolve(mark("scene", st.scid)) == r.speak(mark("scene", st.scid)) == SCENE
    # 種類と行の part が違う・無い行・空の行は入らない（story draft を案内する）
    for text in (mark("synopsis", st.scid), mark("scene", st.sid), mark("synopsis", "SY-none")):
        with pytest.raises(UnresolvedPlaceholder, match="story draft"):
            r.resolve(text)
    empty = replace(st.data, story={st.scid: replace(st.data.story[st.scid], text_ja="")})
    with pytest.raises(UnresolvedPlaceholder, match="あらすじ・人物の状況の行が使えない"):
        resolver_for(empty).resolve(mark("scene", st.scid))


def test_episode_data_loads_story_without_config_dir(s_story):
    st = s_story
    assert st.ch["synopsis_ids"] == [st.sid] and st.ch["scene_ids"] == [st.scid]
    assert set(st.data.story) == {st.sid, st.scid} and st.data.story_issues == []
    bare = EpisodeData.load(connect(st.env.ssd_root), st.env.ssd_root, st.eid)
    assert set(bare.story) == {st.sid, st.scid}  # SSD の表から読む（段3-3 の load_episode）


def test_the_screen_writer_reads_the_text_of_the_work(s_story):
    """画面の場面を書く AI に、原文の前後と、あらすじ・人物の状況の元の文を渡す（乗り物で着いた人を
    「歩いてきた」と書かないように。2026-12-30）。"""
    st = s_story
    source = story_source(st.data)
    assert st.data.candidates[st.cid]["context_text"] in source
    for rid in (st.sid, st.scid):
        assert st.data.story[rid].evidence[0]
        assert all(q in source for quotes in st.data.story[rid].evidence for q in quotes)
    no_story = replace(st.data, plan={"chapters": [{"role": "ending"}]})
    assert story_source(no_story) == "なし"


def test_story_issues_missing_and_unusable(s_env):
    # 行を書かずに企画に ID だけ入れた（story draft の前）
    eid = planned(s_env)
    plan = plan_of(s_env, eid)
    _, sid, scid = write_rows(s_env, plan, rows=False)
    save_plan(s_env, eid, refresh_story(connect(s_env.ssd_root), plan))
    data = load(s_env, eid)
    assert data.story == {}
    hint = "uv run koten story draft --episode latest"
    assert data.story_issues == [
        f"{sid}：あらすじ・人物の状況の台帳に無い（{hint}）",
        f"{scid}：あらすじ・人物の状況の台帳に無い（{hint}）",
    ]
    # 下書きのまま・安全の問題
    plan = plan_of(s_env, eid)
    write_rows(
        s_env,
        plan,
        syn_kw=dict(status="draft", issues="2文目が本文に無い"),
        scene_kw=dict(issues="安全：死因を避けられない"),
    )
    data = load(s_env, eid)
    assert set(data.story) == set()
    assert data.story_issues == [
        f"{sid}：使えない（draft。{hint}）",
        f"{scid}：使えない（ai_checked・安全の問題。{hint}）",
    ]


def test_changed_row_is_a_note_and_uses_the_new_text(s_story):
    st = s_story
    new = "勤め人の男が、夜ふけまで帳簿を閉じられずにいる話である。男は、灯りを消せない。"
    put_syn(st.env.config_dir, syn(st.data.story[st.sid].work_id, new))
    put_scene(st.env.config_dir, scene(st.cid, SCENE))
    build_story(connect(st.env.ssd_root), st.env.config_dir)
    data = load(st.env, st.eid)
    assert data.story_issues == [f"{st.sid}：企画のあとで文が変わった（今の文を使う）"]
    assert resolver_for(data).resolve(mark("synopsis", st.sid)) == new


# --- 使える記号・要る記号 -----------------------------------------------------------------


def test_story_needs_synopsis_and_scene_when_planned(s_story):
    st = s_story
    got = needs(st.ch, st.data)
    assert Need(("synopsis",), st.sid, ANY) in got  # why は問わない
    assert Need(("scene",), st.scid, ANY) in got
    assert any(n.kinds == ("quote",) for n in got)
    allowed = allowed_marks(st.ch, st.data)
    assert allowed[mark("synopsis", st.sid)] == SYN and allowed[mark("scene", st.scid)] == SCENE
    # ほかの章では使えない
    coping = next(c for c in st.data.plan["chapters"] if c["role"] == "coping")
    assert not any(k.startswith(("{{synopsis", "{{scene")) for k in allowed_marks(coping, st.data))


def test_no_story_needs_without_ids(s_env):
    """古い企画（物語の章の ID が []）は、2 つの記号が要らず、書き方も今のまま。"""
    data = load(s_env, planned(s_env))
    ch = story_of(data.plan)
    assert ch["synopsis_ids"] == [] and data.story == {} and data.story_issues == []
    assert not [n for n in needs(ch, data) if set(n.kinds) & set(STORY_KINDS)]
    fake = FakeSLLM()
    writer(fake).write_chapter(ch, data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert OLD_CONTEXT in p and "{{synopsis" not in p and "{{scene" not in p


def test_empty_scene_keeps_the_context_step(s_story):
    """人物の状況が無い章（古典の空の状況）は、あらすじだけを記号で置き、原文の前の場面は今の
    書き方で言う。"""
    st = s_story
    plan = plan_of(st.env, st.eid)
    story_of(plan)["scene_ids"] = []
    plan["scenes"] = {}
    save_plan(st.env, st.eid, plan)
    data = load(st.env, st.eid)
    ch = story_of(data.plan)
    kinds = {k for n in needs(ch, data) for k in n.kinds}
    assert "synopsis" in kinds and "scene" not in kinds
    fake = FakeSLLM()
    writer(fake).write_chapter(ch, data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert mark("synopsis", st.sid) in p and OLD_CONTEXT in p and "{{scene:" not in p


def test_writer_prompt_shows_story_rows(s_story):
    st = s_story
    fake = FakeSLLM()
    writer(fake).write_chapter(st.ch, st.data, previous=[], feedback=[])
    p = fake.prompts[-1]
    assert GUIDE["story"] in p and OLD_CONTEXT not in p  # 例え話の人物を差し込んだ書き方
    g = GUIDE["story"]
    assert g.index("{{synopsis:ID}}") < g.index("{{scene:ID}}") < g.index("{{quote:候補}}")
    assert f"あらすじ（{mark('synopsis', st.sid)}。{len(SYN)}字。語りの字数に入る）：{SYN}" in p
    assert f"人物の状況（{mark('scene', st.scid)}。{len(SCENE)}字。語りの字数に入る）：{SCENE}" in p
    assert "この 2 つは記号だけで 1 文にし、中身を自分の言葉で言い直さない" in p
    assert f"- {mark('synopsis', st.sid)}（あらすじ）＝{SYN}" in p
    assert f"- {mark('scene', st.scid)}（人物の状況）＝{SCENE}" in p
    assert "{{synopsis:ID}}" in SYSTEM and "{{scene:ID}}" in SYSTEM  # プロンプトの物語の章の並び


# --- プログラムの検査 -------------------------------------------------------------------


def test_story_with_marks_passes_the_checks(s_story):
    assert issues_of(s_story, story_text(s_story)) == []


def test_missing_story_marks_are_needed(s_story):
    st = s_story
    issues = issues_of(st, GOOD["story"])
    assert any(
        x.startswith(f"{CHECK}要る記号：あらすじ（{mark('synopsis', st.sid)}）") for x in issues
    )
    assert any(f"人物の状況（{mark('scene', st.scid)}）" in x for x in issues)


def test_synopsis_mark_mid_sentence_is_an_issue(s_story):
    st = s_story
    issues = issues_of(st, story_text(st, synopsis="ある日、" + mark("synopsis", st.sid)))
    assert any("文の頭" in x for x in issues)
    assert (
        f"{CHECK}あらすじ・状況：{mark('synopsis', st.sid)} は文の頭に置き、記号だけで 1 文にする"
        "（前後に言葉を足さない・「」に入れない）"
    ) in issues
    # 記号のあとに続けても同じ
    after = issues_of(st, story_text(st, scene_p=mark("scene", st.scid) + "と書かれている。"))
    assert any(mark("scene", st.scid) in x and "文の頭" in x for x in after)


def test_synopsis_in_brackets_is_an_issue(s_story):
    st = s_story
    issues = issues_of(st, story_text(st, synopsis="「" + mark("synopsis", st.sid) + "」"))
    assert any(mark("synopsis", st.sid) in x and "「」に入れない" in x for x in issues)


def test_synopsis_copied_without_mark_is_an_issue(s_story):
    st = s_story
    issues = issues_of(st, story_text(st, synopsis="ある男が、" + SYN[7:]))
    assert any(
        x.startswith(
            f"{CHECK}書き写し：あらすじの文を書き写さない。記号 {mark('synopsis', st.sid)}"
        )
        for x in issues
    )
    # ほかの章で写しても止める（その章では記号も置けない）
    coping = issues_of(st, GOOD["coping"] + "\n" + SCENE, role="coping")
    assert any("書き写し：人物の状況の文を書き写さない。この章では記号" in x for x in coping)


def test_synopsis_outside_story_is_an_issue(s_story):
    st = s_story
    issues = issues_of(st, GOOD["coping"] + "\n" + mark("synopsis", st.sid), role="coping")
    assert (
        f"{CHECK}物語の材料：あらすじ・人物の状況の記号 {mark('synopsis', st.sid)} は"
        "物語の章でだけ使う"
    ) in issues


def test_story_order_issue(s_story):
    st = s_story
    msg = f"{CHECK}物語の順：あらすじ → 人物の状況 → 一節 の順に置く"
    for order in (("scene", "syn", "quote"), ("syn", "quote", "scene"), ("quote", "syn", "scene")):
        assert msg in issues_of(st, story_text(st, order=order)), order
    assert msg not in issues_of(st, story_text(st))


# --- 判定役・画面 -----------------------------------------------------------------------


def test_judge_listing_shows_story_rows_with_ids(s_story):
    st = s_story
    listing = SJudge(FakeJudge(), PROMPTS)._listing(st.ch, st.data, resolver_for(st.data))
    assert f"〔{st.sid}〕{SYN}" in listing and f"〔{st.scid}〕{SCENE}" in listing
    assert f"- {SYN}" not in listing and f"- {SCENE}" not in listing  # 同じ文を重ねない
    # 記号だけの文は AI の文ではないので、判定役の番号つきの文に出さない
    j = FakeJudge()
    SJudge(j, PROMPTS).judge(
        chapter_with(st.data, "story", story_text(st)), st.data, previous_text=""
    )
    numbered = j.prompts[-1].split("番号つきの文")[1]
    assert f"〔{SYN}〕" not in numbered and f"〔{SCENE}〕" not in numbered


def test_screen_shows_title_at_synopsis(s_story):
    st = s_story
    ch = chapter_with(st.data, "story", story_text(st))
    syn_seg = next(s["seg_id"] for s in ch["segments"] if s["text"] == mark("synopsis", st.sid))
    quote_seg = next(s["seg_id"] for s in ch["segments"] if s["kind"] == "quote")
    items = screen_items(ch, st.data)
    assert [(i["seg_id"], i["kind"], i["text"]) for i in items] == [
        (syn_seg, "story", mark("author", st.cid) + mark("title", st.cid)),
        (quote_seg, "source", f"出典：{mark('source', st.cid)}"),
    ]


# --- 台本の流れ -------------------------------------------------------------------------


def test_draft_synopsis_stops_before_ai(s_env):  # Review Focus 2
    st = story_env(
        s_env, syn_kw=dict(status="draft", note="オーナー：結末まで書いている", issues="")
    )
    counting, judge = Counting(), Counting()
    r, _ = run(s_env, st.eid, writer=counting, judge=judge)
    assert r.state == "error" and "story draft" in r.state_msg and counting.calls == 0
    assert judge.calls == 0
    assert r.state_msg.startswith("物語の材料が使えない：")
    assert f"{st.sid}：使えない（draft。uv run koten story draft --episode latest）" in r.state_msg
    assert row_of(s_env, st.eid)["script_json"] is None


def test_used_ids_counts_story_marks_and_screen_facts():
    script = {
        "chapters": [
            {
                "title": "物語で振り返る",
                "segments": [
                    {"seg_id": "ch7-s2", "kind": "narration", "text": "{{fact:F-1.year}}のことだ。",
                     "facts": ["F-1"]},
                    {"seg_id": "ch7-s3", "kind": "narration", "text": "{{synopsis:SY-a}}"},
                    {"seg_id": "ch7-s4", "kind": "narration", "text": "{{scene: SC-a-1 }}"},
                    {"seg_id": "ch7-s5", "kind": "quote", "text": "{{quote:a#1}}",
                     "visual": {"type": "quote_card", "ref": "a#1"}},
                ],
                "screen": [
                    {"seg_id": "ch7-s5", "kind": "fact", "text": "{{fact:F-2}}"},
                    {"seg_id": "ch7-s5", "kind": "fact", "text": "{{fact:F-1}}"},
                    {"seg_id": "ch7-s3", "kind": "story", "text": "{{title:a#1}}"},
                ],
            }
        ]
    }  # fmt: skip
    ids = used_ids(script)
    assert ids["story"] == ["SY-a", "SC-a-1"]
    assert ids["facts"] == ["F-1", "F-2"]
    assert ids["quotes"] == ["a#1"]


def test_s_script_reaches_script_done_with_story_marks(s_story):
    st = s_story
    w = Writer(over={"story": story_text(st)})
    r, logs = run(st.env, st.eid, writer=w, judge=Judge())
    assert r.state == "script_done", r.state_msg
    story = next(c for c in r.script["chapters"] if c["role"] == "story")
    texts = [s["text"] for s in story["segments"]]
    assert mark("synopsis", st.sid) in texts and mark("scene", st.scid) in texts
    assert used_ids(r.script)["story"] == [st.sid, st.scid]
    assert story["screen"][0]["kind"] == "story"
    assert story["screen"][0]["text"] == mark("author", st.cid) + mark("title", st.cid)
    # 書き手のプロンプトに、物語の章の 2 つの行
    p = w.prompts_for(story["chapter_id"])[0]
    assert f"：{SYN}" in p and f"：{SCENE}" in p
    # あらすじ・状況は説明欄に足さない
    assert not any("synopsis" in x or "scene" in x for x in r.script["description"])


def test_changed_story_row_does_not_stop(s_story):
    st = s_story
    new = "勤め人の男が、夜ふけまで帳簿を閉じられずにいる話である。男は、灯りを消せない。"
    put_syn(st.env.config_dir, syn(st.data.story[st.sid].work_id, new))
    put_scene(st.env.config_dir, scene(st.cid, SCENE))
    build_story(connect(st.env.ssd_root), st.env.config_dir)
    r, logs = run(st.env, st.eid, writer=Writer(over={"story": story_text(st)}), judge=Judge())
    assert r.state == "script_done", r.state_msg
    assert any("企画のあとで文が変わった" in x for x in logs)
