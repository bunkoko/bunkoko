"""koten story draft（段3-4）：回の物語の章のあらすじ・人物の状況を 1 行ずつ作り、台帳に書く。

偽の LLM は、呼ばれた system と user を残し、下書きと判定の答えを返す（本物の AI は呼ばない）。
"""

import json
import re
from dataclasses import replace

import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.db import connect
from koten.llm import LLMError
from koten.parquet import write_rows
from koten.story.draft import (
    reset_story,
    rows_to_make,
    run_story_draft,
)
from koten.story.flow import StoryFlowConfig
from koten.story.ledger import (
    StoryError,
    read_scenes,
    read_synopses,
    scene_id,
    synopsis_id,
    write_story,
)
from koten.story.material import StoryMaterial, Window
from tests.test_plan import NOW, make_planner
from tests.test_plan_s import S_CFG
from tests.test_story_ledger import syn
from tests.test_story_material import put_texts
from tests.test_story_material import s_env as s_env  # noqa: F401

SYN_TEXT = (
    "仕事を家に持ち帰った人が、夜になっても机の前で気がかりを抱えている。"
    "その人は遅い時間まで、明日の段取りをあれこれと思い巡らせている。"
)
SCENE_TEXT = "主人公は勤めから戻ったあとも、机に残した仕事が頭を離れずにいる。"


class RouterLLM:
    """下書き役：プロンプトが人物の状況なら SCENE_TEXT、ほかは SYN_TEXT を返す。"""

    def __init__(self, name="claude-cli:opus@xhigh", *, fail_scene=False, safety=""):
        self.name = name
        self.fail_scene = fail_scene
        self.safety = safety
        self.seen: list[tuple[str, str]] = []

    def complete(self, system, user, schema=None):
        self.seen.append((system, user))
        scene = "書くもの：人物の状況" in user
        if scene and self.fail_scene:
            raise LLMError("利用枠が切れた")
        text = SCENE_TEXT if scene else SYN_TEXT
        n = text.count("。")
        return json.dumps(
            {
                "text": text,
                "names": [],
                "support": [[1]] * n,
                "safety": "" if scene else self.safety,
            },
            ensure_ascii=False,
        )


class JudgeLLM:
    """判定役：どの文も supported、抜き出しは材料の［c1］の頭の文字。"""

    def __init__(self):
        self.name = "claude-cli:sonnet@high"
        self.seen: list[tuple[str, str]] = []

    def complete(self, system, user, schema=None):
        self.seen.append((system, user))
        m = re.search(r"［c1］(.{12})", user)
        ev = m.group(1) if m else ""
        return json.dumps(
            {
                "sentences": [
                    {"n": i, "verdict": "supported", "evidence": [ev], "problem": ""}
                    for i in (1, 2)
                ],
                "problems": [],
            },
            ensure_ascii=False,
        )


@pytest.fixture
def eid(s_env):  # noqa: F811
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    put_texts(s_env.require_hdd())
    return p.save(plan, now=NOW)


def plan_of(s, eid):
    conn = connect(s.ssd_root)
    return json.loads(
        conn.execute("SELECT plan_json FROM episodes WHERE episode_id=?", (eid,)).fetchone()[0]
    )


def story_ch(plan):
    return next(c for c in plan["chapters"] if c["role"] == "story")


def run(s, eid, drafter=None, judge=None, **kw):
    conn = connect(s.ssd_root)
    d = drafter or RouterLLM()
    return run_story_draft(
        conn,
        s.ssd_root,
        s.require_hdd(),
        s.config_dir,
        s.config_dir.parent / "prompts",
        eid,
        d,
        judge or JudgeLLM(),
        StoryFlowConfig(),
        **kw,
    )


def ledger(s):
    return {**read_synopses(s.config_dir), **read_scenes(s.config_dir)}


def test_draft_makes_rows_and_refreshes_plan(s_env, eid):
    r = run(s_env, eid)
    rows = ledger(s_env)
    assert len(rows) == 2 and {x.state for x in rows.values()} == {"ai_checked"}
    assert r.plan_refreshed and sorted(r.made) == sorted(rows) and not r.failed and not r.left
    plan = plan_of(s_env, eid)
    assert plan["synopses"] == {sid: rows[sid].text_sha for sid in plan["synopses"]}
    assert plan["scenes"] == {sid: rows[sid].text_sha for sid in plan["scenes"]}
    from koten.story.ledger import load_story

    assert len(load_story(connect(s_env.ssd_root), list(rows))) == 2  # build_story も済む


def test_prompt_has_the_real_title(s_env, eid):
    plan = plan_of(s_env, eid)
    cid = story_ch(plan)["candidate_ids"][0]
    title = next(x["title"] for x in plan["selection"] if x["candidate_id"] == cid)
    assert title
    d = RouterLLM()
    run(s_env, eid, d)
    assert d.seen and all(title in user for _, user in d.seen)
    assert not any("題名は渡していない" in user for _, user in d.seen)


BEFORE = "すぐ前に読むあらすじ（人物の状況を書くとき。根拠にしない）：\n"


def test_scene_is_drafted_after_reading_the_synopsis(s_env, eid):
    """あらすじと人物の状況は続けて読むので、人物の状況の下書き役に、使えるあらすじの文を見せる。"""
    d = RouterLLM()
    run(s_env, eid, d)
    (syn_user, scene_user) = (user for _, user in d.seen)
    assert BEFORE + "（なし）\n" in syn_user
    assert BEFORE + SYN_TEXT + "\n" in scene_user  # いま作ったあらすじ
    # あらすじを作り直さない回でも、台帳のあらすじを見せる
    rows = read_synopses(s_env.config_dir)
    sid, row = next(iter(rows.items()))
    cid = next(iter(read_scenes(s_env.config_dir)))
    rows[sid] = replace(row, text_ja="前の決まりで書いた文。" * 2)
    write_story(s_env.config_dir, "synopsis", rows)
    d = RouterLLM()
    run(s_env, eid, d, redo=True, ids=[cid])
    assert BEFORE + rows[sid].text_ja + "\n" in d.seen[0][1]
    # 使えないあらすじ（下書きのまま）は見せない（読まれない文に合わせない）
    rows[sid] = replace(rows[sid], status="draft")
    write_story(s_env.config_dir, "synopsis", rows)
    d = RouterLLM()
    run(s_env, eid, d, redo=True, ids=[cid])
    assert BEFORE + "（なし）\n" in d.seen[0][1]


def test_new_synopsis_says_to_read_the_kept_scene_again(s_env, eid):
    """あらすじだけを作り直すと、前のあらすじに合わせた人物の状況が残る。続けて読むよう知らせる。"""
    run(s_env, eid)
    sid, cid = (
        next(iter(read_synopses(s_env.config_dir))),
        next(iter(read_scenes(s_env.config_dir))),
    )
    told = f"あらすじ {sid} が新しくなった。人物の状況 {cid} と続けて読み"
    r = run(s_env, eid, RouterLLM(), redo=True, ids=[sid])
    assert r.made == [sid] and any(n.startswith(told) for n in r.notes)
    # 人物の状況も一緒に作れば言わない。人物の状況だけのときも言わない
    for kw in ({}, {"ids": [cid]}):
        assert not any("が新しくなった" in n for n in run(s_env, eid, redo=True, **kw).notes)


def test_draft_skips_good_rows_and_redoes_changed_source(s_env, eid):
    run(s_env, eid)
    d = RouterLLM()
    r = run(s_env, eid, d)
    assert d.seen == [] and r.made == [] and len(r.kept) == 2
    # HDD の本文が変わると、作り直す
    hdd = s_env.require_hdd()
    path = hdd / "clean" / "aozora" / "texts.parquet"
    table = pq.read_table(path)
    rows = table.to_pylist()
    for x in rows:
        x["text_orig"] = "春" + x["text_orig"][1:]
    write_rows(path, rows, table.schema)
    d = RouterLLM()
    r = run(s_env, eid, d)
    assert len(r.made) == 2 and d.seen
    # --redo
    d = RouterLLM()
    r = run(s_env, eid, d, redo=True)
    assert len(r.made) == 2 and d.seen
    # --id は、その行だけ
    d = RouterLLM()
    sid = synopsis_id(story_ch(plan_of(s_env, eid))["candidate_ids"][0].split("#")[0])
    r = run(s_env, eid, d, redo=True, ids=[sid])
    assert r.made == [sid]
    with pytest.raises(StoryError, match="この回の物語の行ではない"):
        run(s_env, eid, ids=["SY-aozora-999"])


def test_verified_row_is_kept_even_if_later_run_has_other_state(s_env, eid):
    run(s_env, eid)
    from koten.shortlines import DELEGATED_CHECKER

    rows = read_synopses(s_env.config_dir)
    sid, row = next(iter(rows.items()))
    rows[sid] = replace(
        row,
        status="verified",
        checked_by=DELEGATED_CHECKER,
        checked_at="2026-12-10",
        checked_sha=row.text_sha,
    )
    write_story(s_env.config_dir, "synopsis", rows)
    d = RouterLLM()
    r = run(s_env, eid, d)
    assert d.seen == [] and sid in r.kept
    assert read_synopses(s_env.config_dir)[sid].state == "verified"


def test_story_draft_passes_owner_note(s_env, eid):
    run(s_env, eid)
    rows = read_synopses(s_env.config_dir)
    sid, row = next(iter(rows.items()))
    rows[sid] = replace(row, status="draft", note="オーナー：主人公は作家ではない")
    write_story(s_env.config_dir, "synopsis", rows)
    d = RouterLLM()
    run(s_env, eid, d)
    assert "主人公は作家ではない" in d.seen[0][1]
    assert read_synopses(s_env.config_dir)[sid].note == ""


def test_story_draft_passes_delegated_note_from_the_check_page(s_env, eid):
    # 確かめのページで、オーナーが任せた Claude が「違う」を押した行（sources merge --delegated）。
    # そのひとことは、次の下書きに「確かめ役のひとこと」として渡る
    from koten.shortlines import DELEGATED_CHECKER
    from koten.sources.check import merge_checks, page_items, todo_drafts

    run(s_env, eid)
    sid = next(iter(read_synopses(s_env.config_dir)))
    empty = {"made": "", **{p: [] for p in ("stats", "findings", "leads", "series", "senjin")}}
    todo = {
        "episode_id": eid,
        "made": "2026-12-10",
        **{p: [] for p in ("stats", "series", "findings", "facts", "scenes", "targets")},
        "keys": {},
        "synopses": [{"id": sid, "title": "", "author": ""}],
        "thesis": None,
    }
    drafts = todo_drafts({**empty, "short": [], "facts": []}, todo, s_env.config_dir)
    (k,) = [it["k"] for it in page_items(drafts) if it["kind"] == "synopsis"]
    press = {k: {"k": k, "kind": "synopsis", "v": "ng", "note": "主人公は作家ではない"}}
    res = merge_checks(drafts, press, s_env.config_dir, checker=DELEGATED_CHECKER)
    assert res.synopses_back == [sid]
    row = read_synopses(s_env.config_dir)[sid]
    assert row.status == "draft" and row.note == f"{DELEGATED_CHECKER}：主人公は作家ではない"
    d = RouterLLM()
    run(s_env, eid, d)
    assert "確かめ役のひとこと：主人公は作家ではない" in d.seen[0][1]
    assert "オーナーのひとこと" not in d.seen[0][1]
    assert read_synopses(s_env.config_dir)[sid].note == ""


def test_old_plan_without_ids_is_drafted(s_env, eid):
    plan = plan_of(s_env, eid)
    ch = story_ch(plan)
    ch["synopsis_ids"], ch["scene_ids"] = [], []
    plan["synopses"], plan["scenes"] = {}, {}
    conn = connect(s_env.ssd_root)
    with conn:
        conn.execute("UPDATE episodes SET plan_json=? WHERE episode_id=?", (json.dumps(plan), eid))
    r = run(s_env, eid)
    assert len(r.made) == 2
    again = story_ch(plan_of(s_env, eid))
    assert again["synopsis_ids"] and again["scene_ids"]


def test_llm_failure_keeps_other_rows(s_env, eid):
    r = run(s_env, eid, RouterLLM(fail_scene=True))
    assert len(r.failed) == 1 and r.failed[0].startswith("SC-")
    assert len(read_synopses(s_env.config_dir)) == 1 and not read_scenes(s_env.config_dir)
    assert len(r.made) == 1


def test_unsafe_work_is_reported(s_env, eid):
    r = run(s_env, eid, RouterLLM(safety="作中で人が亡くなる"))
    assert any(x.startswith("SY-") and "安全：" in x for x in r.left)
    row = next(iter(read_synopses(s_env.config_dir).values()))
    assert row.status == "draft" and row.unsafe
    assert r.unsafe_works == [row.work_id]


SOURCE_SAFETY = "安全：一節のすぐあとが、二人で毒を呑んで死のうとする場面（人が本文で確かめた）"


def mark_scene_unsafe(s, eid):
    """企画の一節の人物の状況の行に、人（か任せた確かめ）が本文で確かめた安全の理由を付ける。"""
    run(s, eid)
    rows = read_scenes(s.config_dir)
    rid = scene_id(story_ch(plan_of(s, eid))["candidate_ids"][0])
    rows[rid] = replace(
        rows[rid],
        status="draft",
        issues=["Claude（オーナーが任せた）：違う（誰が誘ったか分からない）", SOURCE_SAFETY],
        note="Claude（オーナーが任せた）：誰が誘ったか分からない",
    )
    write_story(s.config_dir, "scene", rows)
    return rid, rows[rid]


def test_unsafe_draft_row_is_not_redrafted_and_is_reported(s_env, eid):
    rid, before = mark_scene_unsafe(s_env, eid)
    d = RouterLLM()
    r = run(s_env, eid, d)
    assert not any("書くもの：人物の状況" in user for _, user in d.seen)  # 作り直さない
    assert read_scenes(s_env.config_dir)[rid] == before  # 行はそのまま
    assert r.unsafe_works == [before.work_id] and rid not in r.made and rid not in r.kept
    assert any(x.startswith(rid) and SOURCE_SAFETY in x for x in r.left), r.left


def test_redo_redrafts_an_unsafe_row_and_keeps_the_safety_reason(s_env, eid):
    rid, before = mark_scene_unsafe(s_env, eid)
    d = RouterLLM()
    r = run(s_env, eid, d, redo=True)
    assert any("書くもの：人物の状況" in user for _, user in d.seen)  # 作り直した
    row = read_scenes(s_env.config_dir)[rid]
    assert row.text_ja == SCENE_TEXT
    assert SOURCE_SAFETY in row.issues and row.unsafe and row.status == "draft"
    assert rid not in r.made and r.unsafe_works == [row.work_id]
    assert any(rid in n and "安全の理由を残した" in n for n in r.notes), r.notes


def test_redo_keeps_both_safety_reasons_when_the_new_draft_is_unsafe(s_env, eid):
    run(s_env, eid)
    rows = read_synopses(s_env.config_dir)
    sid, row = next(iter(rows.items()))
    rows[sid] = replace(row, status="draft", issues=[SOURCE_SAFETY])
    write_story(s_env.config_dir, "synopsis", rows)
    run(s_env, eid, RouterLLM(safety="作中で人が亡くなる"), redo=True, ids=[sid])
    got = read_synopses(s_env.config_dir)[sid]
    assert got.issues == ["安全：作中で人が亡くなる", SOURCE_SAFETY] and got.status == "draft"


def test_not_a_format_s_plan_is_refused(s_env, eid):
    conn = connect(s_env.ssd_root)
    with conn:
        conn.execute("UPDATE episodes SET format='A' WHERE episode_id=?", (eid,))
    with pytest.raises(StoryError):
        run(s_env, eid)


def test_old_state_plan_is_not_refreshed(s_env, eid):
    conn = connect(s_env.ssd_root)
    with conn:
        conn.execute("UPDATE episodes SET state='script_done' WHERE episode_id=?", (eid,))
    r = run(s_env, eid)
    assert not r.plan_refreshed and any("--force" in n for n in r.notes)
    r = run(s_env, eid, force=True)
    assert r.plan_refreshed


def test_rows_to_make():
    def mat(sha):
        return StoryMaterial("SY-a", "synopsis", "synopsis", "w", "", "t", (Window(()),), sha, "")

    base = syn("aozora:1", source_sha="s1")
    from koten.story.ledger import _row_problems

    row, probs = _row_problems("synopsis", {**base, "source_sha": "s1"})
    assert not probs
    ok = {"SY-aozora-1": row}
    m = {"SY-aozora-1": mat("s1"), "SY-aozora-2": mat("s2")}
    ids = ["SY-aozora-1", "SY-aozora-2"]
    assert rows_to_make(ids, ok, m, redo=False) == ["SY-aozora-2"]
    assert rows_to_make(ids, ok, m, redo=True) == ids
    assert rows_to_make(["SY-aozora-1"], ok, {"SY-aozora-1": mat("s9")}, redo=False) == [
        "SY-aozora-1"
    ]
    dr = {"SY-aozora-1": replace(row, status="draft")}
    assert rows_to_make(["SY-aozora-1"], dr, m, redo=False) == ["SY-aozora-1"]
    # 安全の理由のある行は、redo のときだけ作り直す（本文の指紋が変わっても作らない）
    unsafe = {"SY-aozora-1": replace(row, status="draft", issues=["安全：心中の場面"])}
    assert rows_to_make(["SY-aozora-1"], unsafe, m, redo=False) == []
    changed = {"SY-aozora-1": mat("s9")}
    assert rows_to_make(["SY-aozora-1"], unsafe, changed, redo=False) == []
    assert rows_to_make(["SY-aozora-1"], unsafe, m, redo=True) == ["SY-aozora-1"]


def test_cli_story_draft_needs_hdd(s_env, eid, tmp_path):
    text = s_env.path.read_text("utf-8")
    text = text.replace(str(s_env.hdd_root), str(tmp_path / "nowhere" / "koten"))
    bad = tmp_path / "bad.toml"
    bad.write_text(text, "utf-8")
    r = CliRunner().invoke(app, ["story", "draft", "--episode", eid, "--settings", str(bad)])
    assert r.exit_code == 2 and "HDD が要る（Mac で動かす）" in r.output


def test_forget_works_resets_story_rows(s_env, eid):
    from koten.shortlines import DELEGATED_CHECKER

    run(s_env, eid)
    rows = read_synopses(s_env.config_dir)
    sid, row = next(iter(rows.items()))
    rows[sid] = replace(
        row,
        status="verified",
        checked_by=DELEGATED_CHECKER,
        checked_at="2026-12-10",
        checked_sha=row.text_sha,
    )
    write_story(s_env.config_dir, "synopsis", rows)
    back = reset_story(s_env.config_dir, {row.work_id}, day="2026-12-11")
    assert sorted(back) == sorted(
        [sid, scene_id(story_ch(plan_of(s_env, eid))["candidate_ids"][0])]
    )
    got = ledger(s_env)
    for x in got.values():
        assert (
            x.status == "draft"
            and x.checked_by == ""
            and x.checked_at == ""
            and x.checked_sha == ""
        )
        assert x.note == "本文が変わった（2026-12-11）"
    assert reset_story(s_env.config_dir, {"aozora:nothing"}, day="2026-12-11") == []


def test_reset_story_keeps_owner_and_delegated_notes(s_env, eid):
    from koten.shortlines import DELEGATED_CHECKER

    run(s_env, eid)
    syns, scenes = read_synopses(s_env.config_dir), read_scenes(s_env.config_dir)
    (sid, srow), (cid, crow) = next(iter(syns.items())), next(iter(scenes.items()))
    syns[sid] = replace(srow, note=f"{DELEGATED_CHECKER}：主人公は作家ではない")
    scenes[cid] = replace(crow, note="オーナー：場面が違う")
    write_story(s_env.config_dir, "synopsis", syns)
    write_story(s_env.config_dir, "scene", scenes)
    assert sorted(reset_story(s_env.config_dir, {srow.work_id}, day="2026-12-11")) == sorted(
        [sid, cid]
    )
    assert read_synopses(s_env.config_dir)[sid].note == f"{DELEGATED_CHECKER}：主人公は作家ではない"
    assert read_scenes(s_env.config_dir)[cid].note == "オーナー：場面が違う"


def test_cli_story_draft_runs_and_prints_next(s_env, eid, monkeypatch):
    llms = iter([RouterLLM(), JudgeLLM()])
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: next(llms))
    r = CliRunner().invoke(
        app, ["story", "draft", "--episode", "latest", "--settings", str(s_env.path)]
    )
    assert r.exit_code == 0, r.output
    assert "作った（AI が確かめた）：" in r.output
    assert "次：uv run koten script --episode latest" in r.output
    assert len(ledger(s_env)) == 2


def test_cli_story_draft_still_prints_the_safety_line_for_a_kept_row(s_env, eid, monkeypatch):
    mark_scene_unsafe(s_env, eid)
    llms = iter([RouterLLM(), JudgeLLM()])
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: next(llms))
    r = CliRunner().invoke(
        app, ["story", "draft", "--episode", "latest", "--settings", str(s_env.path)]
    )
    assert r.exit_code == 0, r.output
    assert "は使えない。uv run koten plan --worry W0007 --force" in r.output
    assert "下書きのまま：SC-" in r.output and SOURCE_SAFETY in r.output
