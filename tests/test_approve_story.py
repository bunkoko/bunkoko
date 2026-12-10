"""承認の止め：回で使った事実・あらすじ・人物の状況・的・この回の筋のうち、人がまだスマホで
確かめていない行（koten.media.produce.unchecked_story・blockers_for。段3-4 作業 9）。

回は tests/test_sources_story.py の s_story_done（形式 S の回を台本まで作ったもの。あらすじ・状況は
AI が確かめた行、的 t_other と筋は未確認）。本物の blockers_for を呼ぶ。
"""

# ruff: noqa: F811
from __future__ import annotations

import csv
from dataclasses import replace

from typer.testing import CliRunner

from koten.cli import app
from koten.config import load_settings
from koten.db import AI_CHECKER, HUMAN_CHECKER, connect
from koten.facts.store import Fact
from koten.media.produce import blockers_for, load_episode, unchecked_story
from koten.plan.targets import TARGETS_FILE, accept_targets
from koten.shortlines import DELEGATED_CHECKER
from koten.story.ledger import build_story
from koten.story.thesis import (
    EPISODE_CHECK_COLUMNS,
    EPISODE_CHECKS_FILE,
    thesis_card,
)
from tests.test_placeholders_s import _targets_by_tier, s_env  # noqa: F401
from tests.test_script_s_story import SCENE, SYN
from tests.test_sources_story import s_story_done  # noqa: F401
from tests.test_story_ledger import put_scene, put_syn, scene, syn, verified

PREFIX = "人がまだスマホで確かめていない："


def _ep(st):
    return load_episode(connect(st.env.ssd_root), st.env.ssd_root, st.eid)


def check(st, tmp_path, ep=None):
    s = load_settings(st.env.path)
    return blockers_for(s, ep or _ep(st), holds=[], media=tmp_path / "media")


def story_blocker(blockers):
    return next((b for b in blockers if b.startswith(PREFIX)), None)


def settle(st, by, *, target_and_thesis=True):
    """あらすじ・状況・的・筋を、by（オーナーか任せた Claude）が確かめた形にする。"""
    cfg = st.env.config_dir
    ep = _ep(st)
    syn_row = ep.data.story[st.sid]
    put_syn(cfg, syn(syn_row.work_id, SYN, **verified(by, text=SYN)))
    put_scene(cfg, scene(st.cid, SCENE, **verified(by, text=SCENE)))
    build_story(connect(st.env.ssd_root), cfg)
    if target_and_thesis:
        accept_targets(cfg, ["t_other"], day="2026-12-10", checker=by)
        press_thesis(st, "ok", by)


def press_thesis(st, verdict, by, note=""):
    cfg = st.env.config_dir
    plan = _ep(st).data.plan
    path = cfg / EPISODE_CHECKS_FILE
    with path.open("a", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerow(
            [st.eid, thesis_card(plan, {}).sha, verdict, note, by, "2026-12-10"]
        )
    assert tuple(next(csv.reader(path.open(encoding="utf-8")))) == EPISODE_CHECK_COLUMNS


def with_fact(ep, fid, by, *, auto=False):
    """台本の最初の章の最初の段落で、事実 fid を使った形にする。"""
    kw = {"origin": "auto", "status": "auto"} if auto else {"checked_by": by}
    f = Fact(fid, "person", "p", "person", "life_event", "文。", {"year": "1"}, **kw)
    ep.data.facts[fid] = f
    ep.script["chapters"][0]["segments"][0].setdefault("facts", []).append(fid)
    return ep


def test_episode_with_ai_fact_cannot_be_approved(s_story_done, tmp_path):  # §7.6 のテスト
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    blockers, _ = check(st, tmp_path, with_fact(_ep(st), "F-ai", AI_CHECKER))
    assert any(b.startswith(PREFIX + "事実 F-ai") for b in blockers)
    assert unchecked_story(with_fact(_ep(st), "F-ai", AI_CHECKER), st.env.config_dir) == [
        "事実 F-ai"
    ]


def test_owner_fact_and_auto_fact_do_not_block(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    ep = with_fact(_ep(st), "F-owner", HUMAN_CHECKER)
    ep = with_fact(ep, "F-deleg", DELEGATED_CHECKER)
    ep = with_fact(ep, "A-auto-1", None, auto=True)
    assert unchecked_story(ep, st.env.config_dir) == []
    assert story_blocker(check(st, tmp_path, ep)[0]) is None


def test_ai_checked_synopsis_blocks_until_verified(s_story_done, tmp_path):
    st = s_story_done
    # 回の最初：あらすじ・状況は AI が確かめた行、的 t_other と筋は未確認（順に並ぶ）
    assert unchecked_story(_ep(st), st.env.config_dir) == [
        f"あらすじ {st.sid}",
        f"人物の状況 {st.scid}",
        "的 t_other",
        "この回の筋",
    ]
    settle(st, HUMAN_CHECKER)
    assert unchecked_story(_ep(st), st.env.config_dir) == []
    assert story_blocker(check(st, tmp_path)[0]) is None


def test_unconfirmed_target_and_unpressed_thesis_block(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER, target_and_thesis=False)  # 的 t_other と筋だけが未確認
    assert unchecked_story(_ep(st), st.env.config_dir) == ["的 t_other", "この回の筋"]
    blockers, _ = check(st, tmp_path)
    assert (
        PREFIX + "的 t_other・この回の筋"
        f"（koten sources todo --episode {st.eid} で GitHub に入れ、"
        "Claude に確かめのページを頼む。確かめ済みなら、git pull のあと koten db init・"
        "findings build・facts build・story build で SSD に入れる）"
    ) in blockers


def test_thesis_ng_blocks_with_the_note(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    press_thesis(st, "ng", HUMAN_CHECKER, "答えが違う")
    blockers, _ = check(st, tmp_path)
    assert (
        "この回の筋に「違う」が押された（答えが違う）：台本を作り直す"
        "（筋そのものが違えば企画から：koten plan --question … か物語を選び直す）。"
        f"作り直したら koten sources todo --episode {st.eid} で「この回の筋」を確かめ直す"
    ) in blockers
    # 筋は「違う」なので確かめていない扱いにもなる
    assert "この回の筋" in story_blocker(blockers)


def test_empty_canon_scene_does_not_block(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    # 古典の一節の空の人物の状況（AI が確かめた行のまま）。承認の止めに数えない
    ep = _ep(st)
    ep.data.story[st.scid] = replace(ep.data.story[st.scid], text_ja="", status="ai_checked")
    assert ep.data.story[st.scid].empty and not ep.data.story[st.scid].owner_ok
    assert unchecked_story(ep, st.env.config_dir) == []
    assert story_blocker(check(st, tmp_path, ep)[0]) is None


def test_story_row_gone_after_script_blocks(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    hint = "uv run koten story draft --episode latest"
    # 台本のあとで、あらすじの行が下書きに戻った
    work = _ep(st).data.story[st.sid].work_id
    put_syn(st.env.config_dir, syn(work, SYN, status="draft", issues="2文目が本文に無い"))
    build_story(connect(st.env.ssd_root), st.env.config_dir)
    blockers, _ = check(st, tmp_path)
    assert (
        f"台本のあとで使えなくなった：{st.sid}：使えない（draft。{hint}）"
        "（差し戻して koten script で作り直す）"
    ) in blockers


def test_changed_row_is_only_a_warning(s_story_done, tmp_path):
    st = s_story_done
    settle(st, HUMAN_CHECKER)
    new = "勤め人の男が、夜ふけまで帳簿を閉じられずにいる話である。男は、灯りを消せない。"
    work = _ep(st).data.story[st.sid].work_id
    put_syn(st.env.config_dir, syn(work, new, **verified(text=new)))
    build_story(connect(st.env.ssd_root), st.env.config_dir)
    blockers, warnings = check(st, tmp_path)
    changed = f"{st.sid}：企画のあとで文が変わった（今の文を使う）"
    assert f"台本のあとで変わった：{changed}" in warnings
    assert not any(changed in b for b in blockers)


def test_delegated_checks_do_not_block(s_story_done, tmp_path):
    st = s_story_done
    settle(st, DELEGATED_CHECKER)
    ep = with_fact(_ep(st), "F-deleg", DELEGATED_CHECKER)
    assert unchecked_story(ep, st.env.config_dir) == []
    blockers, _ = check(st, tmp_path, ep)
    assert story_blocker(blockers) is None
    assert not any("「違う」が押された" in b for b in blockers)


def test_broken_ledger_stops_approve_with_one_red_line(s_story_done):
    st = s_story_done
    cfg = st.env.config_dir
    approve = ["episode", "approve", "--episode", st.eid, "--settings", str(st.env.path)]
    # この回の筋の台帳に、決まりに合わない行が 2 つ（問題は行ごとに出る）
    path = cfg / EPISODE_CHECKS_FILE
    bad = [st.eid, "sha", "maybe", "", "誰か", "2026-12-10"]
    path.write_text(",".join(EPISODE_CHECK_COLUMNS) + "\n" + (",".join(bad) + "\n") * 2, "utf-8")
    r = CliRunner().invoke(app, approve)
    assert r.exit_code == 2, r.output
    (line,) = [x for x in r.output.splitlines() if x.strip()]
    assert line.startswith(f"{path} を読めません") and "2行目" in line and "3行目" in line
    assert "Traceback" not in r.output
    # 的の一覧が YAML として読めない
    path.write_text(",".join(EPISODE_CHECK_COLUMNS) + "\n", "utf-8")
    (cfg / TARGETS_FILE).write_text("targets: [\n", "utf-8")
    r = CliRunner().invoke(app, approve)
    assert r.exit_code == 2, r.output
    (line,) = [x for x in r.output.splitlines() if x.strip()]
    assert line.startswith(f"{cfg / TARGETS_FILE} を読めません")
