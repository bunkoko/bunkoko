"""確かめのページの「あらすじ」「人物の状況」「的」「この回の筋」のカードと、任せた確かめ
（koten.sources.story_cards・koten.story.thesis。段3-4 作業 8）。

台帳は試しの config（あらすじ・人物の状況の 1 行ずつ、tests/s_fixture.py の的の一覧と研究の台帳）。
回の流れ（sources todo → ページ → 押す → sources merge）は、tests/test_script_s_story.py の形式 S の
回を台本まで作って確かめる（本物の AI は呼ばない）。
"""

# ruff: noqa: F811
from __future__ import annotations

import csv
import json
import re
import shutil
import time

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import AI_CHECKER, HUMAN_CHECKER, connect
from koten.facts.store import FACT_COLUMNS, SOURCE_COLUMNS, read_curated, text_sha
from koten.findings import strength_label
from koten.media.produce import load_episode, unchecked_parts
from koten.plan.planner import used_target_ids
from koten.plan.targets import accept_targets, checked_ok, owner_ok, read_targets, target_sha
from koten.shortlines import DELEGATED_CHECKER
from koten.sources.check import (
    SourcesError,
    build_page,
    fact_key,
    finding_key,
    merge_checks,
    page_items,
    stat_key,
    todo_drafts,
)
from koten.sources.story_cards import (
    story_key,
    story_page_items,
    story_todo_parts,
    target_key,
    thesis_key,
)
from koten.story.ledger import build_story, read_scenes, read_synopses, scene_id, synopsis_id
from koten.story.thesis import (
    EPISODE_CHECK_COLUMNS,
    EPISODE_CHECKS_FILE,
    read_episode_checks,
    thesis_card,
    thesis_checked,
    thesis_ng_note,
)
from tests.s_fixture import (
    T_AFTER,
    T_LONELY,
    T_OTHER,
    TRY_TEXT,
    config_copy,
    header_only,
    settings_in,
    write_findings,
    write_targets,
)
from tests.test_placeholders_s import _targets_by_tier, planned, s_env  # noqa: F401
from tests.test_script_s import Judge, Writer, run
from tests.test_script_s_story import plan_of, story_env, story_text
from tests.test_sources import FINDING, STAT
from tests.test_story_ledger import put_scene, put_syn, scene, syn, verified

EID = "E20261210-02"
WORK = "aozora:101"
CAND = "aozora:101#2/q1"
SID = synopsis_id(WORK)
SCID = scene_id(CAND)
SYN_TEXT = (
    "勤め人の男が、家に帰ってからも帳簿の続きを広げる話である。"
    "男は、灯りの下で明日の段取りを繰り返し確かめる。"
)
SENTENCES = [
    "勤め人の男が、家に帰ってからも帳簿の続きを広げる話である。",
    "男は、灯りの下で明日の段取りを繰り返し確かめる。",
]
SYN_EVIDENCE = [
    ["帳簿をひらいて、続きを書いた", "家に帰っても"],
    ["灯りの下で、明日の段取りを見た"],
]
SCENE_TEXT = "男は夕食を終えたあと、ひとりで書斎に戻ったところである。"
QUOTE = "家に帰っても、机に残した仕事のことを考えてしまう"
OLD_TEXT = "前の文である。前の二つ目の文である。"
SHOWS = "仕事を終えても、机の上の帳簿から離れられない人の姿"
STRENGTH = "テスト大学が、組に分けて試した実験（2019年）"
EMPTY = {
    "made": "",
    **{p: [] for p in ("stats", "findings", "leads", "series", "senjin", "short", "facts")},
}


def _thesis(t, *, tested=None, text=None):
    """企画の thesis の形（planner.thesis_body）。t は tests/s_fixture.py の的の dict。"""
    q = t["questions"][0]
    return {
        "target_id": t["id"],
        "target": t["target"],
        "question_no": 1,
        "question_first": q["first"],
        "question_second": q["second"],
        "answer": t["answer"],
        "proposal": {
            "kind": "tested" if tested else "untested",
            "tested": tested,
            "why": None,
            "text": text or t["proposal"]["untested"],
        },
    }


def _basis(tested=None):
    return {"why": None, "tested": tested, "differs": None}


# 的が 1 つの回（t_other。試した研究なし）
PLAN_ONE = {
    "format": "S",
    "thesis": _thesis(T_OTHER),
    "chapters": [
        {"role": "coping", "basis": _basis()},
        {"role": "story", "shows": SHOWS},
    ],
}
# 2本立ての回（仕事の面 t_other・気持ちの面 t_after。t_after は FN-s-try を試した提案）
PLAN_TWO = {
    "format": "S",
    "thesis": {**_thesis(T_AFTER, tested="FN-s-try", text=TRY_TEXT), "work": _thesis(T_OTHER)},
    "chapters": [
        {"role": "coping_work", "basis": _basis()},
        {"role": "coping", "basis": _basis("FN-s-try")},
        {"role": "story", "shows": SHOWS},
    ],
}


def _at(day="2026-12-11"):
    return int(time.mktime(time.strptime(day + " 12:00", "%Y-%m-%d %H:%M")) * 1000)


def story_conf(tmp_path):
    """あらすじ・人物の状況の 1 行ずつ（AI が確かめた行）と、的の一覧（t_after はオーナーの印）・
    研究の台帳・事実の台帳（列だけ）・この回の筋の台帳（列だけ）の config。"""
    d = tmp_path / "config"
    d.mkdir()
    for name in ("themes.yaml", "blocked_keywords.yaml", EPISODE_CHECKS_FILE):
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    header_only(d / EPISODE_CHECKS_FILE)  # 実の台帳に回の行が増えても、列の行だけから始める
    write_findings(d)
    write_targets(d, [T_AFTER, T_OTHER, T_LONELY], owner=["t_after"])
    evidence = json.dumps(SYN_EVIDENCE, ensure_ascii=False)
    put_syn(d, syn(WORK, SYN_TEXT, evidence=evidence, windows="2"))
    put_scene(d, scene(CAND, SCENE_TEXT))
    (d / "facts.csv").write_text(",".join(FACT_COLUMNS) + "\n", "utf-8")
    (d / "fact_sources.csv").write_text(",".join(SOURCE_COLUMNS) + "\n", "utf-8")
    (d / "stats.csv").write_text("stat_id,theme,label,value,unit,survey,year,url\n", "utf-8")
    return d


@pytest.fixture
def config_dir(tmp_path):
    return story_conf(tmp_path)


def story_todo(*, targets=("t_other",), plan=PLAN_ONE, thesis=True):
    """koten sources todo が書く形（あらすじ・人物の状況・的・この回の筋の部分）。"""
    card = thesis_card(plan, {})
    return {
        "episode_id": EID,
        "made": "2026-12-10",
        **{p: [] for p in ("stats", "series", "findings", "facts")},
        "keys": {},
        "synopses": [{"id": SID, "title": "夜の机", "author": "午"}],
        "scenes": [{"id": SCID, "title": "夜の机", "quote": QUOTE}],
        "targets": list(targets),
        "thesis": {"sha": card.sha, "lines": [list(x) for x in card.lines]} if thesis else None,
    }


def drafts_now(config_dir, **kw):
    return todo_drafts(dict(EMPTY), story_todo(**kw), config_dir)


def keys_of(drafts):
    return {(it["kind"], it["id"]): it["k"] for it in page_items(drafts)}


def file_text(config_dir, name):
    return (config_dir / name).read_text("utf-8")


def _target(config_dir, tid):
    ts = read_targets(config_dir)
    return ts.get(tid), ts.howto_forms


# --- この回の筋のカード ------------------------------------------------------------


def test_thesis_card_order_and_untested():
    card = thesis_card(PLAN_ONE, {})
    assert [label for label, _ in card.lines] == ["問い", "答え", "提案", "この場面が見せること"]
    q = T_OTHER["questions"][0]
    assert card.lines[0][1] == f"{q['first']}。{q['second']}。"
    assert card.lines[1][1] == T_OTHER["answer"]
    assert card.lines[2][1] == f"{T_OTHER['proposal']['untested']}（試した研究なし）"
    assert card.lines[2][1].endswith("（試した研究なし）")
    assert card.lines[3] == ("この場面が見せること", SHOWS)
    empty = {**PLAN_ONE, "chapters": [{"role": "coping", "basis": _basis()}, {"role": "story"}]}
    assert thesis_card(empty, {}).lines[-1] == (
        "この場面が見せること",
        "（空。物語の当たりが弱い）",
    )


def test_thesis_card_two_targets_have_heads_in_chapter_order():
    card = thesis_card(PLAN_TWO, {"FN-s-try": STRENGTH})
    assert [label for label, _ in card.lines] == [
        "問い（仕事の面）",
        "答え（仕事の面）",
        "提案（仕事の面）",
        "問い（気持ちの面）",
        "答え（気持ちの面）",
        "提案（気持ちの面）",
        "この場面が見せること",
    ]
    lines = dict(card.lines)
    assert lines["提案（仕事の面）"].endswith("（試した研究なし）")
    assert lines["提案（気持ちの面）"] == f"{TRY_TEXT}（試した研究 FN-s-try（{STRENGTH}））"
    # 3 つ目の対処法（もう一つ）は、気持ちの面のあと
    extra = {
        **PLAN_TWO,
        "thesis": {**PLAN_TWO["thesis"], "extra": _thesis(T_LONELY)},
        "chapters": [*PLAN_TWO["chapters"][:2], {"role": "coping_extra", "basis": _basis()},
                     PLAN_TWO["chapters"][2]],
    }  # fmt: skip
    labels = [label for label, _ in thesis_card(extra, {}).lines]
    assert labels[6:] == [
        "問い（もう一つ）",
        "答え（もう一つ）",
        "提案（もう一つ）",
        "この場面が見せること",
    ]


def test_thesis_sha_ignores_strength():
    plain, strong = thesis_card(PLAN_TWO, {}), thesis_card(PLAN_TWO, {"FN-s-try": STRENGTH})
    assert plain.lines != strong.lines and plain.sha == strong.sha
    assert plain.sha == text_sha(json.dumps(plain.lines, ensure_ascii=False))
    # 強さの無いときは、研究の ID だけ
    assert dict(plain.lines)["提案（気持ちの面）"] == f"{TRY_TEXT}（試した研究 FN-s-try）"
    # 答え・物語の場面が変われば、sha も変わる（確かめ直し）
    moved = {**PLAN_TWO, "thesis": {**PLAN_TWO["thesis"], "answer": "別の答え"}}
    assert thesis_card(moved, {}).sha != plain.sha
    story = {**PLAN_TWO, "chapters": [*PLAN_TWO["chapters"][:2], {"role": "story", "shows": "別"}]}
    assert thesis_card(story, {}).sha != plain.sha


# --- 回で使った行（sources todo） --------------------------------------------------------


@pytest.fixture
def s_story_done(s_env):
    """あらすじ・人物の状況の行を書いた形式 S の回を、台本（script_done）まで作る。"""
    st = story_env(s_env)
    r, _ = run(s_env, st.eid, writer=Writer(over={"story": story_text(st)}), judge=Judge())
    assert r.state == "script_done", r.state_msg
    return st


def _strengths(ep):
    return {fid: strength_label(f) for fid, f in ep.data.findings.items()}


def test_todo_writes_story_target_and_thesis_parts(s_story_done, tmp_path):
    st = s_story_done
    conn = connect(st.env.ssd_root)
    ep = load_episode(conn, st.env.ssd_root, st.eid)
    cand = ep.data.candidates[st.cid]
    parts = unchecked_parts(ep, st.env.config_dir)
    author = "・".join(cand["author_names"])
    assert parts["synopses"] == [{"id": st.sid, "title": cand["title"], "author": author}]
    assert parts["scenes"] == [{"id": st.scid, "title": cand["title"], "quote": cand["quote_text"]}]
    assert parts["facts"] == []
    ts = read_targets(st.env.config_dir)
    used = used_target_ids(ep.data.plan)
    assert "t_after" in used and "t_other" in used  # t_after はオーナーの印
    want = [tid for tid in used if not checked_ok(ts.get(tid), ts.howto_forms)]
    assert parts["targets"] == want == ["t_other"]
    card = thesis_card(ep.data.plan, _strengths(ep))
    assert parts["thesis"] == {"sha": card.sha, "lines": [list(x) for x in card.lines]}
    # config が無ければ、的と筋は数えない（あらすじ・状況・事実は SSD だけで決まる）
    bare = unchecked_parts(ep)
    assert bare["targets"] == [] and bare["thesis"] is None
    assert bare["synopses"] == parts["synopses"] and bare["scenes"] == parts["scenes"]

    out = tmp_path / "todo.json"
    st_args = ["--settings", str(st.env.path)]
    r = CliRunner().invoke(
        app, ["sources", "todo", "--episode", st.eid, "--out", str(out), *st_args]
    )
    assert r.exit_code == 0, r.output
    todo = json.loads(out.read_text("utf-8"))
    assert list(todo) == [
        "episode_id", "made", "stats", "series", "keys", "findings", "facts",
        "synopses", "scenes", "targets", "thesis",
    ]  # fmt: skip
    assert todo["synopses"] == parts["synopses"] and todo["thesis"]["sha"] == card.sha
    assert (
        "・あらすじ 1・人物の状況 1・事実 0・的 1・この回の筋 1 件を書きました。"
        "git add docs/checks config/synopses.csv config/scenes.csv → commit → push して、"
        "Claude に「この回の確かめのページを作って」と伝える"
    ) in r.output.replace("\n", "")

    # 独立した Opus がページの 4 つの部分を押し、任せた確かめで入れる（--delegated）
    drafts_file = tmp_path / "drafts.json"
    drafts_file.write_text(json.dumps(EMPTY), "utf-8")
    drafts = todo_drafts(dict(EMPTY), todo, st.env.config_dir)
    pressed = {
        it["k"]: {"k": it["k"], "kind": it["kind"], "v": "ok", "at": _at(), "note": ""}
        for it in page_items(drafts)
        if it["kind"] in ("synopsis", "scene", "target", "thesis")
    }
    assert len(pressed) == 4
    checks = tmp_path / "checks.json"
    checks.write_text(json.dumps(pressed, ensure_ascii=False), "utf-8")
    args = ["sources", "merge", "--todo", str(out), "--from", str(checks)]
    r = CliRunner().invoke(app, [*args, "--drafts", str(drafts_file), "--delegated", *st_args])
    assert r.exit_code == 0, r.output
    assert r.output.startswith("任せた確かめ（Claude（オーナーが任せた））として入れました")
    assert "uv run koten story build" in r.output
    synopsis = read_synopses(st.env.config_dir)[st.sid]
    assert synopsis.checked_by == DELEGATED_CHECKER and synopsis.owner_ok
    t, forms = _target(st.env.config_dir, "t_other")
    assert checked_ok(t, forms) and not owner_ok(t, forms)
    # 任せた確かめを通った行は、次の todo に出ない（的は checked_ok。Ruling R4）
    build_story(conn, st.env.config_dir)
    after = unchecked_parts(load_episode(conn, st.env.ssd_root, st.eid), st.env.config_dir)
    assert after["synopses"] == after["scenes"] == after["targets"] == []
    assert after["thesis"] is None
    assert thesis_checked(st.env.config_dir, st.eid, ep.data.plan)


def test_delegated_target_is_absent_from_unchecked_parts(s_story_done):  # Ruling R4
    st = s_story_done
    accept_targets(st.env.config_dir, ["t_other"], day="2026-12-10", checker=DELEGATED_CHECKER)
    ep = load_episode(connect(st.env.ssd_root), st.env.ssd_root, st.eid)
    assert unchecked_parts(ep, st.env.config_dir)["targets"] == []


def test_story_todo_parts_missing_id_says_git_pull(config_dir):
    todo = {**story_todo(), "synopses": [{"id": "SY-none", "title": "", "author": ""}]}
    with pytest.raises(SourcesError, match=r"台帳に無い行があります（SY-none）：git pull"):
        story_todo_parts(todo, config_dir)
    with pytest.raises(SourcesError, match=r"（t_none）：git pull してから作り直す"):
        story_todo_parts(story_todo(targets=("t_none",)), config_dir)


# --- カード ---------------------------------------------------------------------------


def test_synopsis_card_shows_sentences_with_evidence_and_windows(config_dir):
    items = {it["kind"]: it for it in page_items(drafts_now(config_dir))}
    s = items["synopsis"]
    assert s["k"] == story_key("synopsis", SID, SYN_TEXT)
    assert (s["id"], s["title"], s["author"], s["windows"], s["state"]) == (
        SID, "夜の机", "午", 2, "ai_checked",
    )  # fmt: skip
    assert s["sentences"] == [
        {"text": SENTENCES[0], "evidence": SYN_EVIDENCE[0]},
        {"text": SENTENCES[1], "evidence": SYN_EVIDENCE[1]},
    ]
    c = items["scene"]
    assert c["k"] == story_key("scene", SCID, SCENE_TEXT)
    assert (c["id"], c["title"], c["quote"], c["windows"]) == (SCID, "夜の机", QUOTE, 1)
    assert c["sentences"] == [{"text": SCENE_TEXT, "evidence": ["根拠"]}]
    t = items["target"]
    tt, forms = _target(config_dir, "t_other")
    assert t["k"] == target_key("t_other", target_sha(tt, forms))
    assert t["target"] == T_OTHER["target"] and t["answer"] == T_OTHER["answer"]
    assert t["questions"] == [f"{q['first']}。{q['second']}。" for q in T_OTHER["questions"]]
    assert t["proposal"] == [{"text": T_OTHER["proposal"]["untested"], "tested": ""}]
    th = items["thesis"]
    card = thesis_card(PLAN_ONE, {})
    assert th["k"] == thesis_key(EID, card.sha) and th["id"] == EID
    assert th["lines"] == [list(x) for x in card.lines]
    # story_page_items は部分の dict から（page_items と同じ項目）
    assert story_page_items(story_todo_parts(story_todo(), config_dir)) == [
        items[k] for k in ("synopsis", "scene", "target", "thesis")
    ]


def test_target_card_lists_every_proposal_with_its_study(config_dir):
    drafts = drafts_now(config_dir, targets=("t_after",))
    (t,) = [it for it in page_items(drafts) if it["kind"] == "target"]
    assert t["proposal"] == [
        {"text": T_AFTER["proposal"]["untested"], "tested": ""},
        {"text": TRY_TEXT, "tested": "FN-s-try"},
    ]
    assert t["why"] == "FN-s-why" and len(t["howto"]) == 3


def test_page_has_story_cards(config_dir):
    html = build_page(drafts_now(config_dir))
    for name in ("あらすじ", "人物の状況", "的（回の問い・答え・提案）", "この回の筋"):
        assert name in html
    for word in ("cardStory", "cardTarget", "cardThesis", "違うときは、ひとことを書いてから押す"):
        assert word in html
    for rid in (SID, SCID, "t_other", EID):
        assert rid in html


def test_page_cli_writes_the_items_for_the_delegated_check(config_dir, tmp_path):
    # 任せた確かめは、ページと同じカードの一覧を読み、k を鍵にして答える
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    todo, drafts = tmp_path / "todo.json", tmp_path / "drafts.json"
    todo.write_text(json.dumps(story_todo(), ensure_ascii=False), "utf-8")
    drafts.write_text(json.dumps(EMPTY), "utf-8")
    out, listed = tmp_path / "page.html", tmp_path / "items.json"
    args = ["sources", "page", "--drafts", str(drafts), "--todo", str(todo), "--out", str(out)]
    r = CliRunner().invoke(app, [*args, "--items", str(listed), "--settings", str(settings)])
    assert r.exit_code == 0, r.output
    assert str(listed) in r.output
    embedded = re.search(r"^const ITEMS = (.*);$", out.read_text("utf-8"), re.M)
    page = json.loads(embedded.group(1))
    items = json.loads(listed.read_text("utf-8"))
    assert [(x["kind"], x["k"]) for x in items] == [(x["kind"], x["k"]) for x in page]
    assert {x["kind"] for x in items} == {"synopsis", "scene", "target", "thesis"}
    assert items == page
    assert listed.read_text("utf-8").startswith("[\n {")  # 字のまま・1 字下げ
    # 任せた確かめのあとで作り直したページ（オーナーのページ）には、決まった行が出ない
    key = next(x["k"] for x in items if x["kind"] == "synopsis")
    checks = {key: {"v": "ok"}}
    merge_checks(drafts_now(config_dir), checks, config_dir, checker=DELEGATED_CHECKER)
    r = CliRunner().invoke(app, [*args, "--items", str(listed), "--settings", str(settings)])
    assert r.exit_code == 0, r.output
    assert {x["kind"] for x in json.loads(listed.read_text("utf-8"))} == {
        "scene",
        "target",
        "thesis",
    }


# --- オーナーのページ（sources page --todo）は、今の台帳で決まった行を出さない -------------------


def page_now(config_dir, todo=None):
    """ページの項目の（種類, ID）。merge の材料（todo_drafts の既定）は、決まった行も残す。"""
    drafts = todo_drafts(dict(EMPTY), todo or story_todo(), config_dir, undecided_only=True)
    return {(it["kind"], it["id"]) for it in page_items(drafts)}


def test_todo_page_drops_decided_synopsis(config_dir):
    assert ("synopsis", SID) in page_now(config_dir)  # AI が確かめただけの行は出る
    keys = keys_of(drafts_now(config_dir))
    key = keys[("synopsis", SID)]
    merge_checks(drafts_now(config_dir), {key: {"v": "ok"}}, config_dir, checker=DELEGATED_CHECKER)
    shown = page_now(config_dir)
    assert ("synopsis", SID) not in shown and ("scene", SCID) in shown
    # merge の材料には残る（オーナーが古いページで押した結果も照らせる）
    assert ("synopsis", SID) in keys_of(drafts_now(config_dir))
    # 確かめたあとで文が変わった行は、確かめ直しなので出る
    changed = "勤め人の男が、夜ふけまで帳簿を閉じられずにいる話である。男は、灯りを消せない。"
    row = read_synopses(config_dir)[SID]
    put_syn(config_dir, syn(WORK, changed, **verified(DELEGATED_CHECKER, text=SYN_TEXT)))
    assert read_synopses(config_dir)[SID].state == "ai_checked" and row.owner_ok
    assert ("synopsis", SID) in page_now(config_dir)


def test_todo_page_drops_scene_sent_back_to_draft(config_dir):
    assert ("scene", SCID) in page_now(config_dir)
    keys = keys_of(drafts_now(config_dir))
    checks = {keys[("scene", SCID)]: {"v": "ng", "note": "場所が違う"}}
    merge_checks(drafts_now(config_dir), checks, config_dir, checker=DELEGATED_CHECKER)
    assert read_scenes(config_dir)[SCID].status == "draft"
    shown = page_now(config_dir)
    assert ("scene", SCID) not in shown and ("synopsis", SID) in shown


def test_todo_page_drops_checked_target(config_dir):
    todo = story_todo(targets=("t_after", "t_other"))
    shown = page_now(config_dir, todo)
    # t_after はオーナーが確かめた的。t_other はまだ
    assert ("target", "t_after") not in shown and ("target", "t_other") in shown
    accept_targets(config_dir, ["t_other"], day="2026-12-10", checker=DELEGATED_CHECKER)
    assert ("target", "t_other") not in page_now(config_dir, todo)


def test_todo_page_drops_thesis_pressed_at_this_sha(config_dir):
    assert ("thesis", EID) in page_now(config_dir)
    path = config_dir / EPISODE_CHECKS_FILE
    with path.open("a", encoding="utf-8", newline="") as f:  # 前の筋（別の sha）への押し
        csv.writer(f, lineterminator="\n").writerow(
            [EID, "old-sha", "ng", "前の筋", HUMAN_CHECKER, "2026-12-09"]
        )
    assert ("thesis", EID) in page_now(config_dir)
    for verdict in ("ng", "ok"):
        key = keys_of(drafts_now(config_dir))[("thesis", EID)]
        checks = {key: {"v": verdict, "note": "答えが問いに合わない"}}
        merge_checks(drafts_now(config_dir), checks, config_dir, checker=DELEGATED_CHECKER)
        assert ("thesis", EID) not in page_now(config_dir)


def test_todo_page_drops_decided_and_gone_facts(config_dir):
    from tests.test_sources_facts import FACT

    drafts = {**EMPTY, "made": "2026-12-10", "facts": [FACT]}
    merge_checks(drafts, {}, config_dir, accept_rest=True)  # AI の行として台帳へ
    todo = {**story_todo(), "facts": ["F-dazai-born"]}
    assert ("fact", "F-dazai-born") in page_now(config_dir, todo)
    ok = {fact_key(FACT): {"v": "ok", "at": _at(), "read": True}}
    merge_checks(drafts, ok, config_dir, checker=DELEGATED_CHECKER)
    shown = page_now(config_dir, todo)
    assert ("fact", "F-dazai-born") not in shown and ("synopsis", SID) in shown
    # 「違う」で台帳から外れた事実も出さない（git pull の前の「台帳に無い」で止めない）
    merge_checks(drafts, {fact_key(FACT): {"v": "ng", "at": _at()}}, config_dir)
    assert read_curated(config_dir, None)[0] == []
    assert ("fact", "F-dazai-born") not in page_now(config_dir, todo)


def _cli_env(config_dir, tmp_path, todo, drafts):
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    t, d = tmp_path / "todo.json", tmp_path / "drafts.json"
    t.write_text(json.dumps(todo, ensure_ascii=False), "utf-8")
    d.write_text(json.dumps(drafts, ensure_ascii=False), "utf-8")
    return ["--drafts", str(d), "--todo", str(t), "--settings", str(settings)]


def _page_cli(opts, tmp_path):
    listed = tmp_path / "items.json"
    out = tmp_path / "page.html"
    r = CliRunner().invoke(
        app, ["sources", "page", *opts, "--out", str(out), "--items", str(listed)]
    )
    assert r.exit_code == 0, r.output
    return {(x["kind"], x["id"]): x["k"] for x in json.loads(listed.read_text("utf-8"))}


def _merge_cli(opts, tmp_path, checks, *extra):
    path = tmp_path / "checks.json"
    path.write_text(json.dumps(checks, ensure_ascii=False), "utf-8")
    return CliRunner().invoke(app, ["sources", "merge", *opts, "--from", str(path), *extra])


def test_owner_merge_after_delegated_ng_on_fact_and_synopsis(config_dir, tmp_path):
    from tests.test_sources_facts import FACT

    # 回で使った AI の事実（下書きは docs/research にある形）と、あらすじ・人物の状況・的・筋
    drafts = {**EMPTY, "made": "2026-12-10", "facts": [FACT]}
    merge_checks(drafts, {}, config_dir, accept_rest=True)
    todo = {**story_todo(), "facts": ["F-dazai-born"]}
    opts = _cli_env(config_dir, tmp_path, todo, drafts)
    # ア 任せた確かめ：事実とあらすじは「違う」、人物の状況は「合っている」、的と筋は迷って残す
    keys = _page_cli(opts, tmp_path)
    assert set(keys) == {
        ("fact", "F-dazai-born"),
        ("synopsis", SID),
        ("scene", SCID),
        ("target", "t_other"),
        ("thesis", EID),
    }
    delegated = {
        keys[("fact", "F-dazai-born")]: {"v": "ng", "note": "生まれた年が資料と違う", "read": True},
        keys[("synopsis", SID)]: {"v": "ng", "note": "結末を書いている"},
        keys[("scene", SCID)]: {"v": "ok"},
    }
    r = _merge_cli(opts, tmp_path, delegated, "--delegated")
    assert r.exit_code == 0, r.output
    assert read_curated(config_dir, None)[0] == []  # 事実は台帳から外れた
    assert read_synopses(config_dir)[SID].status == "draft"
    assert read_scenes(config_dir)[SCID].checked_by == DELEGATED_CHECKER
    # イ 同じ todo から作り直したオーナーのページ：決まった行は出ない
    keys = _page_cli(opts, tmp_path)
    assert set(keys) == {("target", "t_other"), ("thesis", EID)}
    # ウ オーナーが残りを押して、--delegated なしで取り込む（外れた事実で止まらない）
    owner = {k: {"v": "ok", "at": _at()} for k in keys.values()}
    r = _merge_cli(opts, tmp_path, owner)
    assert r.exit_code == 0, r.output
    t, forms = _target(config_dir, "t_other")
    assert t.checked_by == HUMAN_CHECKER and owner_ok(t, forms)
    assert read_episode_checks(config_dir)[EID]["checked_by"] == HUMAN_CHECKER
    assert thesis_checked(config_dir, EID, PLAN_ONE)
    # 任せた確かめの行はそのまま
    assert read_synopses(config_dir)[SID].note == "Claude（オーナーが任せた）：結末を書いている"
    assert read_scenes(config_dir)[SCID].checked_by == DELEGATED_CHECKER


def test_pressed_fact_gone_from_the_ledger_still_stops(config_dir):
    from tests.test_sources_facts import FACT

    drafts = {**EMPTY, "made": "2026-12-10", "facts": [FACT]}
    merge_checks(drafts, {}, config_dir, accept_rest=True)
    todo = {**story_todo(), "facts": ["F-dazai-born"]}
    key = fact_key(FACT)
    # 事実が台帳から外れた（任せた確かめの「違う」か、git pull していない台帳）
    merge_checks(drafts, {key: {"v": "ng", "at": _at()}}, config_dir, checker=DELEGATED_CHECKER)
    gone = "台帳に無い事実があります（F-dazai-born）：git pull してから作り直す"
    # 古いページで、その事実を押していた：今までどおり止める
    pressed = {key: {"v": "ok", "at": _at(), "read": True}}
    with pytest.raises(SourcesError) as e:
        todo_drafts(dict(drafts), todo, config_dir, pressed=pressed)
    assert str(e.value) == gone
    # 押していなければ、外れた事実は入れずに進む
    other = {keys_of(drafts_now(config_dir))[("synopsis", SID)]: {"v": "ok"}}
    got = todo_drafts(dict(drafts), todo, config_dir, pressed=other)
    assert got["facts"] == [] and [x["id"] for x in got["synopses"]] == [SID]
    # 下書きにも無い事実（鍵が分からない）：知らない事実の鍵の押しがあれば止める
    with pytest.raises(SourcesError, match="git pull"):
        todo_drafts(dict(EMPTY), todo, config_dir, pressed=pressed)
    assert todo_drafts(dict(EMPTY), todo, config_dir, pressed=other)["facts"] == []
    # 押した結果を渡さない呼び方は、今までどおり止める
    with pytest.raises(SourcesError, match="git pull"):
        todo_drafts(dict(drafts), todo, config_dir)


# --- 押した結果を台帳に書く ---------------------------------------------------------------


def test_merge_ok_verifies_synopsis_row(config_dir):
    scenes_before = file_text(config_dir, "scenes.csv")
    key = story_key("synopsis", SID, SYN_TEXT)
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert res.synopses_verified == [SID] and res.scenes_verified == []
    row = read_synopses(config_dir)[SID]
    assert (row.status, row.checked_by, row.checked_at) == ("verified", HUMAN_CHECKER, "2026-12-11")
    assert row.checked_sha == text_sha(SYN_TEXT) and row.state == "verified" and row.owner_ok
    assert file_text(config_dir, "scenes.csv") == scenes_before
    # 人物の状況も同じ
    key = story_key("scene", SCID, SCENE_TEXT)
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert res.scenes_verified == [SCID] and read_scenes(config_dir)[SCID].owner_ok


def test_merge_ng_synopsis_back_to_draft_with_note(config_dir):  # Review Focus 2
    key = story_key("synopsis", SID, SYN_TEXT)
    res = merge_checks(
        drafts_now(config_dir), {key: {"v": "ng", "note": "主人公は作家ではない"}}, config_dir
    )
    assert res.synopses_back == [SID]
    row = read_synopses(config_dir)[SID]
    assert row.status == "draft" and row.note == "オーナー：主人公は作家ではない"
    assert row.issues[0].startswith("オーナー：違う") and "主人公は作家ではない" in row.issues[0]
    assert (row.checked_by, row.checked_at, row.checked_sha) == ("", "", "")
    assert row.text_ja == SYN_TEXT  # 文は直さない


def test_ng_without_note_is_skipped(config_dir):
    before = {n: file_text(config_dir, n) for n in ("synopses.csv", EPISODE_CHECKS_FILE)}
    keys = keys_of(drafts_now(config_dir))
    checks = {
        keys[("synopsis", SID)]: {"v": "ng", "note": "  "},
        keys[("thesis", EID)]: {"v": "ng", "note": ""},
    }
    res = merge_checks(drafts_now(config_dir), checks, config_dir)
    assert f"{SID}：違うときは、ひとことを書く" in res.skipped
    assert f"{EID}：違うときは、ひとことを書く" in res.skipped
    assert {n: file_text(config_dir, n) for n in before} == before


def test_stale_story_press_is_unknown(config_dir):  # Review Focus 3
    key = story_key("synopsis", SID, OLD_TEXT)  # ページのあとで文が変わった
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok"}}, config_dir)
    assert res.unknown == [key] and read_synopses(config_dir)[SID].state == "ai_checked"


def test_ok_on_a_row_gone_back_to_draft_is_skipped(config_dir):
    # ページのあとで本文が変わり、Mac が行を draft に戻した（文は同じなので鍵は当たる）
    evidence = json.dumps(SYN_EVIDENCE, ensure_ascii=False)
    put_syn(config_dir, syn(WORK, SYN_TEXT, evidence=evidence, windows="2", status="draft"))
    key = story_key("synopsis", SID, SYN_TEXT)
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert res.synopses_verified == [] and any(x.startswith(f"{SID}：") for x in res.skipped)
    assert read_synopses(config_dir)[SID].status == "draft"


def test_target_ok_accepts_the_target(config_dir):
    t, forms = _target(config_dir, "t_other")
    key = target_key("t_other", target_sha(t, forms))
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert res.targets_accepted == ["t_other"]
    t, forms = _target(config_dir, "t_other")
    assert t.checked_by == HUMAN_CHECKER and owner_ok(t, forms)
    assert file_text(config_dir, "coping_targets.yaml").startswith("# 的の一覧（試し）")


def test_target_ng_is_rejected(config_dir):
    before = file_text(config_dir, "coping_targets.yaml")
    keys = keys_of(drafts_now(config_dir))
    checks = {keys[("target", "t_other")]: {"v": "ng", "note": "答えが強すぎる"}}
    res = merge_checks(drafts_now(config_dir), checks, config_dir)
    assert res.rejected == ["的 t_other：答えが強すぎる"] and res.targets_accepted == []
    assert file_text(config_dir, "coping_targets.yaml") == before


def test_stale_target_press_is_unknown(config_dir):
    keys = keys_of(drafts_now(config_dir))
    edited = {**T_OTHER, "answer": T_OTHER["answer"] + "とも言える"}
    write_targets(config_dir, [T_AFTER, edited, T_LONELY], owner=["t_after"])
    key = keys[("target", "t_other")]
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok"}}, config_dir)
    assert res.unknown == [key] and res.targets_accepted == []


def test_thesis_press_is_recorded_and_sha_bound(config_dir):
    card = thesis_card(PLAN_ONE, {})
    key = thesis_key(EID, card.sha)
    assert not thesis_checked(config_dir, EID, PLAN_ONE)
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert res.thesis_checked == [EID]
    assert read_episode_checks(config_dir)[EID] == {
        "episode_id": EID,
        "thesis_sha": card.sha,
        "verdict": "ok",
        "note": "",
        "checked_by": HUMAN_CHECKER,
        "checked_at": "2026-12-11",
    }
    assert thesis_checked(config_dir, EID, PLAN_ONE)
    assert thesis_ng_note(config_dir, EID, PLAN_ONE) is None
    # 企画の答えを変えると、確かめは外れる
    moved = {**PLAN_ONE, "thesis": {**PLAN_ONE["thesis"], "answer": "別の答え"}}
    assert not thesis_checked(config_dir, EID, moved)
    # 「違う」も 1 行足す（いちばん下の行が今の答え）
    note = "提案が問いに答えていない"
    res = merge_checks(drafts_now(config_dir), {key: {"v": "ng", "note": note}}, config_dir)
    assert res.thesis_checked == [EID] and f"この回の筋 {EID}：{note}" in res.rejected
    assert not thesis_checked(config_dir, EID, PLAN_ONE)
    assert thesis_ng_note(config_dir, EID, PLAN_ONE) == note
    assert thesis_ng_note(config_dir, EID, moved) is None  # 今の筋に押されたものではない
    with (config_dir / EPISODE_CHECKS_FILE).open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 2


def test_a_plan_without_a_thesis_has_nothing_to_check(config_dir):
    plan = {"format": "A", "chapters": []}
    assert thesis_checked(config_dir, EID, plan) and thesis_ng_note(config_dir, EID, plan) is None


def test_read_episode_checks_all_or_nothing(config_dir):
    assert read_episode_checks(config_dir) == {}
    (config_dir / EPISODE_CHECKS_FILE).unlink()
    assert read_episode_checks(config_dir) == {}
    with (config_dir / EPISODE_CHECKS_FILE).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(EPISODE_CHECK_COLUMNS)
        w.writerow([EID, "abc", "ok", "", HUMAN_CHECKER, "2026-12-10"])
        w.writerow([EID, "abc", "maybe", "", "誰か", "12月10日"])
        w.writerow(["E2", "abc", "ng", "", HUMAN_CHECKER, "2026-12-10"])
    with pytest.raises(ValueError) as e:
        read_episode_checks(config_dir)
    msg = str(e.value)
    assert "3行目" in msg and "4行目" in msg and "2行目" not in msg
    assert "verdict" in msg and "checked_by" in msg and "checked_at" in msg and "note" in msg


# --- 任せた確かめ（2026-12-10 オーナー） ----------------------------------------------------


def test_delegated_press_records_claude_checker(config_dir):
    drafts = drafts_now(config_dir)
    keys = keys_of(drafts)
    checks = {k: {"v": "ok", "at": _at()} for k in keys.values()}
    res = merge_checks(drafts, checks, config_dir, checker=DELEGATED_CHECKER)
    row = read_synopses(config_dir)[SID]
    assert row.status == "verified" and row.checked_by == "Claude（オーナーが任せた）"
    assert row.owner_ok and read_scenes(config_dir)[SCID].checked_by == DELEGATED_CHECKER
    assert res.synopses_verified == [SID] and res.scenes_verified == [SCID]
    assert res.targets_accepted == ["t_other"]
    assert read_episode_checks(config_dir)[EID]["checked_by"] == DELEGATED_CHECKER
    assert thesis_checked(config_dir, EID, PLAN_ONE)


def test_delegated_ng_note_starts_with_claude(config_dir):
    keys = keys_of(drafts_now(config_dir))
    checks = {
        keys[("synopsis", SID)]: {"v": "ng", "note": "結末を書いている"},
        keys[("thesis", EID)]: {"v": "ng", "note": "答えが問いに合わない"},
    }
    res = merge_checks(drafts_now(config_dir), checks, config_dir, checker=DELEGATED_CHECKER)
    row = read_synopses(config_dir)[SID]
    assert row.status == "draft" and row.note == "Claude（オーナーが任せた）：結末を書いている"
    assert row.issues[0].startswith("Claude（オーナーが任せた）：違う")
    assert res.synopses_back == [SID]
    assert thesis_ng_note(config_dir, EID, PLAN_ONE) == (
        "Claude（オーナーが任せた）：答えが問いに合わない"
    )


def test_delegated_does_not_overwrite_owner(config_dir):
    evidence = json.dumps(SYN_EVIDENCE, ensure_ascii=False)
    owner = verified(text=SYN_TEXT)
    put_syn(config_dir, syn(WORK, SYN_TEXT, evidence=evidence, windows="2", **owner))
    card = thesis_card(PLAN_ONE, {})
    thesis = thesis_key(EID, card.sha)
    merge_checks(drafts_now(config_dir), {thesis: {"v": "ok", "at": _at()}}, config_dir)
    before = {
        n: file_text(config_dir, n)
        for n in ("synopses.csv", "coping_targets.yaml", EPISODE_CHECKS_FILE)
    }
    drafts = drafts_now(config_dir, targets=("t_after",))
    keys = keys_of(drafts)
    for v in ("ok", "ng"):
        checks = {
            keys[("synopsis", SID)]: {"v": v, "note": "違う"},
            keys[("target", "t_after")]: {"v": v, "note": "違う"},
            keys[("thesis", EID)]: {"v": v, "note": "違う"},
        }
        res = merge_checks(drafts, checks, config_dir, checker=DELEGATED_CHECKER)
        for rid in (SID, "t_after", EID):
            assert f"{rid}：オーナーが確かめた行は変えない" in res.skipped
        assert res.synopses_verified == res.synopses_back == res.targets_accepted == []
        assert res.rejected == [] and res.thesis_checked == []
        assert {n: file_text(config_dir, n) for n in before} == before
    # オーナーはオーナーの行を押し直せる（任せた確かめの行も、オーナーが押せば上に来る）
    res = merge_checks(drafts, {keys[("synopsis", SID)]: {"v": "ng", "note": "違う"}}, config_dir)
    assert res.synopses_back == [SID]


def test_delegated_does_not_overwrite_an_owner_ng(config_dir):
    # オーナーが「違う」を押した行は draft に戻り、文は変わらないので、同じ todo のページの鍵の
    # まま残る。あとから任せた確かめが「違う」「合っている」を押しても、オーナーのひとことと
    # issue を消さない（次の story draft にオーナーの言葉が渡る）
    drafts = drafts_now(config_dir)
    keys = keys_of(drafts)
    owner = {
        keys[(kind, rid)]: {"v": "ng", "note": f"オーナーの指摘 {rid}", "at": _at()}
        for kind, rid in (("synopsis", SID), ("scene", SCID))
    }
    res = merge_checks(drafts, owner, config_dir)
    assert (res.synopses_back, res.scenes_back) == ([SID], [SCID])
    before = {n: file_text(config_dir, n) for n in ("synopses.csv", "scenes.csv")}
    row = read_synopses(config_dir)[SID]
    assert row.note == f"オーナー：オーナーの指摘 {SID}"
    assert row.issues[0] == f"オーナー：違う（オーナーの指摘 {SID}）"
    for v in ("ng", "ok"):
        checks = {
            keys[(kind, rid)]: {"v": v, "note": "Claude の指摘"}
            for kind, rid in (("synopsis", SID), ("scene", SCID))
        }
        res = merge_checks(drafts, checks, config_dir, checker=DELEGATED_CHECKER)
        assert res.skipped == [
            f"{SID}：オーナーが確かめた行は変えない",
            f"{SCID}：オーナーが確かめた行は変えない",
        ]
        assert res.synopses_back == res.scenes_back == []
        assert res.synopses_verified == res.scenes_verified == []
        assert {n: file_text(config_dir, n) for n in before} == before
    assert read_scenes(config_dir)[SCID].note == f"オーナー：オーナーの指摘 {SCID}"


def test_owner_press_replaces_a_delegated_row(config_dir):
    keys = keys_of(drafts_now(config_dir))
    key = keys[("synopsis", SID)]
    merge_checks(drafts_now(config_dir), {key: {"v": "ok"}}, config_dir, checker=DELEGATED_CHECKER)
    merge_checks(drafts_now(config_dir), {key: {"v": "ok", "at": _at()}}, config_dir)
    assert read_synopses(config_dir)[SID].checked_by == HUMAN_CHECKER


def test_delegated_enters_stats_and_findings_with_the_story_rows(config_dir):
    # 任せた確かめ（2026-12-11 オーナー）：増え方の無い統計と CC BY の研究も、あらすじと一緒に入る。
    # 増え方の印が出る統計も、押しに印があれば増え方ごと入る（tests/test_sources.py）
    write_findings(config_dir)
    plain = {**STAT, "trend": "", "trend_note": "", "replaces": ""}
    drafts = {**drafts_now(config_dir), "stats": [plain, {**STAT, "stat_id": "with_trend"}],
              "findings": [FINDING]}  # fmt: skip
    keys = keys_of(drafts)
    checks = {
        stat_key(plain): {"v": "ok", "at": _at()},
        keys[("stat", "with_trend")]: {"v": "ok", "at": _at(), "trend": True},
        finding_key(FINDING): {"v": "ok", "at": _at(), "read": True, "retr": True},
        keys[("synopsis", SID)]: {"v": "ok", "at": _at()},
    }
    res = merge_checks(drafts, checks, config_dir, checker=DELEGATED_CHECKER)
    assert res.stats_added == [STAT["stat_id"], "with_trend"]
    assert res.findings_added == [FINDING["finding_id"]]
    assert res.synopses_verified == [SID]
    assert res.skipped == []
    with (config_dir / "stats.csv").open(encoding="utf-8") as f:
        rows = {r["stat_id"]: r for r in csv.DictReader(f)}
    assert set(rows) == {STAT["stat_id"], "with_trend"}
    assert (rows[STAT["stat_id"]]["checked_by"], rows[STAT["stat_id"]]["trend"]) == (
        DELEGATED_CHECKER,
        "",
    )
    assert (rows["with_trend"]["checked_by"], rows["with_trend"]["trend"]) == (
        DELEGATED_CHECKER,
        STAT["trend"],
    )
    assert "FN-lonely-2021,孤独" in file_text(config_dir, "findings.csv")
    assert read_synopses(config_dir)[SID].checked_by == DELEGATED_CHECKER


def test_delegated_fact_ok_writes_claude_and_keeps_owner_fact(config_dir):
    from tests.test_sources_facts import FACT, _write_human_row

    drafts = {**EMPTY, "made": "2026-12-10", "facts": [FACT]}
    key = fact_key(FACT)
    res = merge_checks(drafts, {}, config_dir, accept_rest=True)
    assert res.facts_ai == ["F-dazai-born"]
    # 資料を開いた印（read）は任せた確かめにも要る
    res = merge_checks(
        drafts, {key: {"v": "ok", "at": _at()}}, config_dir, checker=DELEGATED_CHECKER
    )
    assert "F-dazai-born：資料を開いて確かめた印が要る" in res.skipped
    ok = {key: {"v": "ok", "at": _at(), "read": True}}
    res = merge_checks(drafts, ok, config_dir, checker=DELEGATED_CHECKER)
    assert res.facts_added == ["F-dazai-born"]
    (fact,) = read_curated(config_dir, None)[0]
    assert fact.checked_by == "Claude（オーナーが任せた）" and fact.checked_at == "2026-12-11"
    # オーナーの行は、任せた確かめでは書き換えない・外さない
    _write_human_row(config_dir)
    before = file_text(config_dir, "facts.csv")
    for v in ("ok", "ng"):
        check = {key: {"v": v, "at": _at(), "read": True}}
        res = merge_checks(drafts, check, config_dir, checker=DELEGATED_CHECKER)
        assert "F-dazai-born：オーナーが確かめた行は変えない" in res.skipped
        assert res.facts_added == res.facts_removed == []
        assert file_text(config_dir, "facts.csv") == before


def test_delegated_fact_keeps_the_ai_source_rules(config_dir):
    from tests.test_sources_facts import BOOK, FACT

    # 任せた確かめの行も Claude の確かめ：今の辞書のウェブ版（kotobank）を確かめた出典にしない
    src = {**BOOK, "kind": "web", "url": "https://kotobank.jp/word/x", "license": "事実のみ"}
    drafts = {**EMPTY, "made": "2026-12-10", "facts": [{**FACT, "sources": [src]}]}
    ok = {fact_key(FACT): {"v": "ok", "at": _at(), "read": True}}
    with pytest.raises(SourcesError, match="kotobank.jp は使えない"):
        merge_checks(drafts, ok, config_dir, checker=DELEGATED_CHECKER)
    assert file_text(config_dir, "facts.csv") == ",".join(FACT_COLUMNS) + "\n"
    # オーナーの行は今までどおり（人の行の決まりは変えない）
    res = merge_checks(drafts, ok, config_dir)
    assert res.facts_added == ["F-dazai-born"]
    assert read_curated(config_dir, None)[0][0].checked_by == HUMAN_CHECKER
    assert AI_CHECKER != DELEGATED_CHECKER


def test_delegated_target_is_checked_but_not_owner_ok(tmp_path, settings_file):
    cfg = config_copy(tmp_path)
    accept_targets(cfg, ["t_other"], day="2026-12-10", checker=DELEGATED_CHECKER)
    t, forms = _target(cfg, "t_other")
    assert t.checked_by == DELEGATED_CHECKER and t.checked_at == "2026-12-10"
    assert checked_ok(t, forms) and not owner_ok(t, forms)
    after, _ = _target(cfg, "t_after")
    assert checked_ok(after, forms) and owner_ok(after, forms)
    lonely, _ = _target(cfg, "t_lonely")
    assert not checked_ok(lonely, forms)
    r = CliRunner().invoke(
        app, ["targets", "list", "--settings", str(settings_in(cfg, settings_file))]
    )
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert any(x.startswith("○ t_after") for x in lines)
    assert any(x.startswith("◇ t_other") for x in lines)
    assert any(x.startswith("△ t_lonely") for x in lines)
    assert "◇ はオーナーが任せた Claude が確かめた行" in r.output
    # 文が変われば、任せた確かめも外れる（印は残る）
    mark = {"checked_by": t.checked_by, "checked_at": t.checked_at, "checked_sha": t.checked_sha}
    edited = {**T_OTHER, "answer": "別の答え", **mark}
    write_targets(cfg, [T_AFTER, edited, T_LONELY], owner=["t_after"])
    t, forms = _target(cfg, "t_other")
    assert t.checked_by == DELEGATED_CHECKER and not checked_ok(t, forms)
    with pytest.raises(ValueError, match="確かめた人"):
        accept_targets(cfg, ["t_other"], day="2026-12-10", checker="誰か")


def test_plan_note_uses_checked_ok(s_env):
    accept_targets(s_env.config_dir, ["t_other"], day="2026-12-10", checker=DELEGATED_CHECKER)
    notes = plan_of(s_env, planned(s_env))["notes"]
    assert not any(n.startswith("的 t_other の文は") for n in notes), notes


def test_merge_cli_refuses_delegated_without_todo(config_dir, tmp_path, settings_file):
    st = ["--settings", str(settings_in(config_dir, settings_file))]
    empty = tmp_path / "empty.json"
    empty.write_text("{}", "utf-8")
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps(EMPTY), "utf-8")
    args = ["sources", "merge", "--from", str(empty), "--drafts", str(drafts), "--delegated"]
    r = CliRunner().invoke(app, [*args, *st])
    assert r.exit_code == 2 and "--todo" in r.output
