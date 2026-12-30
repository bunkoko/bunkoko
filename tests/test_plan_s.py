"""形式 S の企画（設計 §6.1・§6.6・§6.7・§6.9・§6.12。R2-1〜R2-3・R2-7・R2-28〜R2-32・R2-37・
R2-38・R2-41・R2-43・R2-46、裁き R7-2・R7-3）。

統計の流れ → 回の的と研究 → 物語の順に決め、章は opening・stats_now・stats_past・study（研究が
あるときだけ）・coping・story・ending（版 1.5。1.4 の企画も読める）。dry-run の 4 行と、既定の
形式 S の自動の企画も。2本立て（仕事面の型と気持ちの面の型。2本立ての設計 §6）の回は coping の前に
coping_work の章がある。対処法の章には先人の台帳（config/senjin.csv）の行の senjin_id
（§6.4・§6.5）。試しの作品・統計・研究・的の一覧は tests/s_fixture.py と tests/m4_corpus.py の
もの。
"""

from __future__ import annotations

import copy
import json
import re
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from koten.canon.build import author_id
from koten.cli import _echo_thesis, app
from koten.config import DEFAULT_CONFIG_DIR, load_settings
from koten.db import HUMAN_CHECKER, connect
from koten.findings import build_findings, finding_shas, read_findings
from koten.index.build import cache_path
from koten.plan.persona import load_personas, persona_line
from koten.plan.planner import (
    S_TOTAL_SEC,
    NoTargetError,
    PlanConfig,
    PlanError,
    refresh_facts,
    refresh_story,
    s_range,
    s_total_sec,
    spill_seconds,
    used_target_ids,
)
from koten.plan.targets import Basis, read_targets, target_sha
from koten.ref.texts import load_canon
from koten.sayings import saying_sha, write_sayings
from koten.script.data import EpisodeData
from koten.script.run import schema_errors
from koten.senjin import SENJIN_FILE, Senjin, read_senjin, senjin_sha
from koten.story.ledger import build_story, scene_id, synopsis_id
from tests.m4_corpus import MODEL, FakePlanLLM, build
from tests.s_fixture import (
    PROPOSAL,
    QUESTIONS,
    S_FINDINGS,
    T_AFTER,
    T_LONELY,
    T_OTHER,
    TRY_TEXT,
    target_of,
    write_findings,
    write_targets,
)
from tests.s_fixture import s_env as make_s_env
from tests.test_plan import NOW, make_planner
from tests.test_sayings import ok as ok_saying
from tests.test_sayings import saying as saying_row
from tests.test_senjin import GOOD as SJ_GOOD
from tests.test_senjin import write_senjin

S_CFG = PlanConfig(skip_series=("s_deno",))  # 割合の分母の試しの系列は外す（R2-8）


@pytest.fixture(autouse=True)
def _targets_by_tier(monkeypatch):
    """このファイルの多くの試しは「研究の段・鍵の順」で的が選ばれる前提（t_after が先）。
    HashEncoder の近さは試しの文では意味が無く順を変えてしまうので、近さを 0 にする（近さの並びは
    tests/test_targets.py の偽の encoder で確かめる）。"""
    import koten.plan.planner as planner_mod

    real = planner_mod.choose_target
    monkeypatch.setattr(
        planner_mod, "choose_target", lambda *a, **k: real(*a, **{**k, "encoder": None})
    )


ROLES = [
    "opening",
    "stats_past",
    "stats_now",
    "study",
    "coping",
    "coping_extra",
    "recap",
    "story",
    "ending",
]  # 既定の W0007（的は t_after、3 つ目は t_other。版 1.6）
# schema.json の必須の鍵だけの台本（章 3 つ・段落 1 つずつ）
MINIMAL_SCRIPT = {
    "schema_version": "1.4",
    "episode_id": "E20261101-01",
    "format": "A",
    "title": "仕事の量が多すぎて業務が終わらないとき",
    "theme": ["仕事の量"],
    "worries": [{"worry_id": "W0007", "text": "仕事の量が多すぎて業務が終わらない"}],
    "chapters": [
        {
            "chapter_id": f"ch{i}",
            "role": "opening",
            "title": "はじめ",
            "target_sec": 60,
            "segments": [
                {
                    "seg_id": f"ch{i}-s1",
                    "kind": "narration",
                    "text": "語り",
                    "visual": {"type": "photo", "ref": None},
                }
            ],
        }
        for i in range(3)
    ],
    "human_take": {"chapter_id": "ch1", "text": None, "audio_path": None},
    "comment_prompt": "",
    "featured_books": [],
    "ad_break_candidates_sec": None,
    "review_required": False,
    "verification": None,
    "timings": None,
}


@pytest.fixture
def s_env(settings_file, tmp_path):
    return make_s_env(settings_file, tmp_path)


@pytest.fixture
def env(settings_file):
    """m4 の作品と悩み（嫉妬・比較・孤独。統計の系列は無い）。"""
    s = load_settings(settings_file)
    build(s.require_hdd(), s.ssd_root, DEFAULT_CONFIG_DIR)
    return s


def planned_s(s):
    """W0007 の形式 S の企画（保存しない）。"""
    return make_planner(s, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)


def plan_notes(plan) -> list[str]:
    """企画の注から、あらすじ・人物の状況の注（段3-4）を除いたもの。"""
    return [n for n in plan["notes"] if not n.startswith(("あらすじ SY-", "人物の状況 SC-"))]


def secs(plan) -> dict[str, int]:
    return {c["role"]: c["target_sec"] for c in plan["chapters"]}


def cli_args(path, monkeypatch, llm=None) -> list[str]:
    """settings に test_cli_retrieve_and_plan と同じ書き換え（hash の model・bigram・偽の LLM）と、
    [episode] default_format = "S"・[storyline] skip_series = ["s_deno"] をして、--settings を
    返す。"""
    text = path.read_text("utf-8").replace(
        'model = "intfloat/multilingual-e5-large"', f'model = "{MODEL}"'
    )
    text += (
        '\n[bm25]\ntokenizer = "bigram"\n'
        '\n[episode]\ndefault_format = "S"\n'
        '\n[storyline]\nskip_series = ["s_deno"]\n'
    )
    path.write_text(text, "utf-8")
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: llm or FakePlanLLM())
    return ["--settings", str(path)]


class CountingLLM(FakePlanLLM):
    """OllamaLLM の形の stats（Counter）を持つ偽の LLM。呼ぶたびに calls に 1、prompt_tokens に、
    選ぶ呼び出し（候補の並びがある）なら 100、ほか（言い換え）なら 7 を足す（言い換えを数えると
    1 回あたりが 100 にならない）。"""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.stats: Counter[str] = Counter()

    def complete(self, system, user, schema=None):
        self.stats["calls"] += 1
        self.stats["prompt_tokens"] += 100 if "候補：" in user else 7
        return super().complete(system, user, schema)


class CallsOnlyLLM(FakePlanLLM):
    """ClaudeCLILLM の形の stats：calls だけを数え、prompt_tokens は数えない。"""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.stats: Counter[str] = Counter()

    def complete(self, system, user, schema=None):
        self.stats["calls"] += 1
        return super().complete(system, user, schema)


def test_plan_s_shape(s_env):  # R2-43：物語は最後のまとめの章（2026-12-01 オーナー：a）
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert [c["role"] for c in plan["chapters"]] == ROLES
    assert [c["chapter_id"] for c in plan["chapters"]] == [f"ch{i}" for i in range(9)]
    assert (plan["schema_version"], plan["format"], plan["format_name"]) == (
        "1.6",
        "S",
        "統計から考える",
    )
    sec = secs(plan)
    assert plan["target_total_sec"] == sum(sec.values()) == S_TOTAL_SEC[0]  # 答えが 2 つの回
    assert set(plan["stats"]) == {k for c in plan["chapters"] for k in c["stat_ids"]}
    assert plan["storyline"]["brief"]
    story = next(c for c in plan["chapters"] if c["role"] == "story")
    lo, hi = (105, 130) if story["fact_ids"] else (100, 120)  # 事実が付けば 5〜10 秒足す
    assert lo <= sec["story"] <= hi
    assert len(story["candidate_ids"]) == 1 and story["shows"] and story["kind"]
    assert len(story["synopsis_ids"]) == len(story["scene_ids"]) == 1  # 段3-4：中身は下の試し
    assert set(plan["synopses"]) == set(story["synopsis_ids"])
    keys = {"stat_ids", "candidate_ids", "worry_ids", "finding_ids", "ref_ids"}
    assert all(keys <= set(c) for c in plan["chapters"])
    assert all(c["worry_ids"] == ["W0007"] for c in plan["chapters"])
    # 統計の記号は stats_now と stats_past だけ（物語と対処法は []。設計 §6.7）
    now_keys = [i["key"] for i in plan["storyline"]["items"] if i["kind"] == "now"]
    past_keys = [i["key"] for i in plan["storyline"]["items"] if i["kind"] == "past"]
    stats = {c["role"]: c["stat_ids"] for c in plan["chapters"] if c["stat_ids"]}
    assert stats == {"stats_now": now_keys, "stats_past": past_keys}
    assert story["candidate_ids"] == [plan["selection"][0]["candidate_id"]]
    assert [c["role"] for c in plan["chapters"] if c["candidate_ids"]] == ["story"]
    # summary の章は無く、人の一言の枠は物語の章
    assert [c["role"] for c in plan["chapters"] if c.get("human_take")] == ["story"]
    # 研究・物語・索引の印はそろっている。注は t_other（3 つ目）の、研究が無いことと
    # オーナーの確かめが無いことだけ
    assert plan_notes(plan) == [
        "もう一つの的 t_other：試した研究なし",
        "的 t_other の文は、オーナーがまだ確かめていない（uv run koten targets list）",
    ]


def test_thesis_and_research_come_from_the_list(s_env):  # R2-29〜R2-32・R2-41
    plan = planned_s(s_env)
    th, ch = plan["thesis"], {c["role"]: c for c in plan["chapters"]}
    assert (th["target_id"], th["question_no"], th["howto_no"], th["question_first"]) == (
        "t_after",
        1,
        1,
        QUESTIONS[0]["first"],
    )
    assert (th["target"], th["question_second"], th["answer"]) == (
        T_AFTER["target"],
        QUESTIONS[0]["second"],
        T_AFTER["answer"],
    )
    assert th["proposal"] == {
        "kind": "tested",
        "tested": "FN-s-try",
        "why": "FN-s-why",
        "text": TRY_TEXT,
    }
    assert "{howto_note}" not in th["howto"] and T_AFTER["howto_note"] in th["howto"]
    assert re.fullmatch(r"[0-9a-f]{16}", th["sha"])
    # 答えが 2 つ以上ある回は、章で読む研究を 1 つの答えに 1 つまでにする（根拠の記録は両方）
    assert ch["coping"]["basis"] == {"why": None, "tested": "FN-s-try", "differs": None}
    assert ch["coping"]["finding_ids"] == ["FN-s-try"]
    assert ch["study"]["finding_ids"] == ["FN-s-study1", "FN-s-study2"]
    assert ch["study"]["heading"] == "今の働く人では"
    assert all(
        ch[r]["finding_ids"] == []
        for r in ("opening", "stats_now", "stats_past", "story", "ending")
    )
    assert set(plan["findings"]) == {"FN-s-try", "FN-s-study1", "FN-s-study2"}


def test_study_never_repeats_the_coping_research(s_env):  # §6.6：1 つの研究は 1 回に 1 度だけ
    p = make_planner(s_env, cfg=S_CFG)
    with p.conn:  # 「今の働く人では」の研究を AI が確かめた行に（なぜの研究が並びの先になる）
        p.conn.execute(
            "UPDATE findings SET status = 'ai_checked' WHERE finding_id LIKE 'FN-s-study%'"
        )
    ch = {c["role"]: c for c in p.plan("S", worry_id="W0007", now=NOW)["chapters"]}
    assert ch["coping"]["finding_ids"] == ["FN-s-try"]
    assert ch["study"]["finding_ids"] == ["FN-s-study1", "FN-s-study2"]


def test_coping_without_research_and_the_rest_is_shared(s_env):
    # R2-31・R2-38・R2-43。的は t_other だけ（仕事の量・why 空・tested なし。台帳に行が無い）
    write_targets(s_env.config_dir, [T_OTHER])
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert [c["role"] for c in plan["chapters"]] == [
        r for r in ROLES if r not in ("study", "coping_extra")
    ]
    sec = secs(plan)
    assert "study" not in sec and plan["target_total_sec"] == S_TOTAL_SEC[0]
    # 上の端の和は、事実が付いても合計の下の端に届かない：足りない分は、統計の 2 章と対処法の章に
    # 同じ秒ずつ（端数は stats_now）回る
    over = {r: sec[r] - hi for r, hi in (("stats_past", 60), ("stats_now", 65), ("coping", 100))}
    assert min(over.values()) > 0 and max(over.values()) - min(over.values()) <= 2
    assert plan["thesis"]["proposal"]["kind"] == "untested" and "試した研究なし" in plan["notes"]
    assert plan["thesis"]["proposal"]["text"] == T_OTHER["proposal"]["untested"]
    # 的 t_other はオーナーがまだ確かめていない（注を出し、企画には使う）
    assert (
        "的 t_other の文は、オーナーがまだ確かめていない（uv run koten targets list）"
        in plan["notes"]
    )


def test_coping_keeps_its_range_when_only_the_study_has_research(s_env):  # 裁き R7-2
    """なぜの研究が使えず（SSD の行を使えない状態に）、試した研究の組も無くても、「今の働く人では」
    の章があれば、対処法は target_sec（90〜130 秒）のまま（bare_sec にしない）。refresh_facts も
    同じ。"""
    t_after = {**T_AFTER, "proposal": {**PROPOSAL, "tested": []}}
    write_targets(s_env.config_dir, [t_after], owner=["t_after"])
    p = make_planner(s_env, cfg=S_CFG)
    with p.conn:
        p.conn.execute("UPDATE findings SET usable = 0 WHERE finding_id = 'FN-s-why'")
    plan = p.plan("S", worry_id="W0007", now=NOW)
    assert "なぜの研究 FN-s-why が使えない（台帳で使える行でない）" in plan["notes"]
    for got in (plan, refresh_facts(p.conn, copy.deepcopy(plan), p.formats)):
        ch = {c["role"]: c for c in got["chapters"]}
        assert ch["coping"]["basis"] == {"why": None, "tested": None, "differs": None}
        assert ch["study"]["finding_ids"] == ["FN-s-study1", "FN-s-study2"]
        assert got["target_total_sec"] == S_TOTAL_SEC[0]
        # 答えが 1 つの回：上の端（130 秒）に、足りない分の 3 分の 1 が乗る
        assert ch["coping"]["target_sec"] > 130


def test_s_range_and_spill_seconds():  # R2-38・裁き R7-2
    spec = {
        c["role"]: c
        for c in yaml.safe_load((DEFAULT_CONFIG_DIR / "formats.yaml").read_text("utf-8"))[
            "formats"
        ]["S"]["chapters"]
    }

    def coping(why=None, tested=None):
        return {"role": "coping", "basis": {"why": why, "tested": tested, "differs": None}}

    assert s_range(spec["coping"], coping("W", "T"), study=False) == (105, 150)  # 試した研究
    assert s_range(spec["coping"], coping("W", "T"), study=True) == (105, 150)
    assert s_range(spec["coping"], coping("W"), study=False) == (90, 130)  # なぜの研究
    assert s_range(spec["coping"], coping(), study=True) == (90, 130)  # 今の働く人では の章
    assert s_range(spec["coping"], coping(), study=False) == (70, 100)  # 研究なし（bare_sec）
    extra = {"role": "coping_extra", "basis": {"why": None, "tested": "T", "differs": None}}
    assert s_range(spec["coping_extra"], extra, study=False) == (90, 130)  # 研究 1 つ
    assert s_range(spec["coping_extra"], {**extra, "basis": {}}, study=False) == (90, 130)
    assert s_range(spec["recap"], {"role": "recap"}, study=False) == (25, 35)
    story = {"role": "story", "fact_ids": ["F-1"]}
    assert s_range(spec["story"], story, study=False) == (105, 130)
    assert s_range(spec["story"], {**story, "fact_ids": []}, study=False) == (100, 120)
    assert s_range(spec["stats_now"], {"role": "stats_now"}, study=True) == (45, 65)
    chapters = [
        {"role": r, "target_sec": n}
        for r, n in (("opening", 45), ("stats_now", 180), ("stats_past", 150), ("ending", 30))
    ]
    spill_seconds(chapters, 410)  # 5 秒足りない：半分ずつ、端数は stats_now
    assert [c["target_sec"] for c in chapters] == [45, 183, 152, 30]
    spill_seconds(chapters, 409)  # 丸めで 1 秒多い
    assert [c["target_sec"] for c in chapters] == [45, 182, 152, 30]
    spill_seconds(chapters, 409)
    assert [c["target_sec"] for c in chapters] == [45, 182, 152, 30]
    # 対処法の章があれば、足りない分は統計の 2 章と同じ秒ずつ。多い分は、対処法の章からは引かない
    chapters.append({"role": "coping", "target_sec": 100})
    spill_seconds(chapters, 540)  # 31 秒足りない
    assert [c["target_sec"] for c in chapters] == [45, 193, 162, 30, 110]
    spill_seconds(chapters, 538)
    assert [c["target_sec"] for c in chapters] == [45, 192, 161, 30, 110]


def test_s_total_is_the_middle_of_the_ranges_within_11_to_13_minutes():
    """合計は章の目安の真ん中の和。答えが少ない回は 11 分まで伸ばし、多い回は 13 分までにする。"""
    assert S_TOTAL_SEC == (660, 780)

    def total(*ranges):
        return s_total_sec([{"target_sec": list(r)} for r in ranges])

    assert total((300, 400), (300, 400)) == 700
    assert total((100, 200)) == 660
    assert total((500, 600), (400, 500)) == 780


def test_question_rotates_and_can_be_chosen(s_env):  # R2-30
    # 気持ちの面の的が 3 つ（3 つ目の章の的を除いても、最近の的の入れ替えが見える）
    write_targets(
        s_env.config_dir,
        [T_AFTER, T_OTHER, {**T_OTHER, "id": "t_third"}, T_LONELY],
        owner=["t_after"],
    )
    p = make_planner(s_env, cfg=S_CFG)
    p.save(p.plan("S", worry_id="W0007", now=NOW), now=NOW)  # t_after・言い回し 1・確かめ方 1
    # 最近の 5 回の的（t_after と 3 つ目の t_other）は後ろ
    assert p.plan("S", worry_id="W0007", now=NOW, force=True)["thesis"]["target_id"] == "t_third"
    th = p.plan("S", worry_id="W0007", now=NOW, force=True, question="t_after")["thesis"]
    assert (th["target_id"], th["question_no"], th["howto_no"]) == ("t_after", 2, 2)
    assert th["question_first"] == QUESTIONS[1]["first"]
    th = p.plan("S", worry_id="W0007", now=NOW, force=True, question="3")["thesis"]
    assert (th["target_id"], th["question_no"]) == ("t_third", 3)
    for bad, why in (
        ("4", "1〜3"),
        ("0", "1〜3"),
        ("t_lonely", "テーマ"),
        ("nope", "一覧に無い"),
        ("After", "一覧に無い"),
    ):
        with pytest.raises(PlanError, match=why):  # 鍵の形でない文字も「一覧に無い」
            p.plan("S", worry_id="W0007", now=NOW, force=True, question=bad)
    with pytest.raises(PlanError, match="形式 S だけ"):
        p.plan("A", worry_id="W0001", now=NOW, question="2")
    with p.conn:  # 取り消した回は数えない（言い回しと確かめ方の形は 1 つ目に戻る）
        p.conn.execute("UPDATE episodes SET state = 'discarded'")
    th = p.plan("S", worry_id="W0007", now=NOW, question="t_after")["thesis"]
    assert (th["question_no"], th["howto_no"]) == (1, 1)


def test_question_key_of_work_target_pairs(s_env):  # 設計 §5
    base = {**T_OTHER, "themes": ["仕事の量"]}
    write_targets(
        s_env.config_dir,
        [
            {**base, "id": "mind_a"},
            {**base, "id": "work_a", "side": "work", "with": "mind_a"},
        ],
    )
    planner = make_planner(s_env, cfg=S_CFG)
    ts = read_targets(s_env.config_dir)
    worry = {"text_general": "仕事の量が多すぎて業務が終わらないとき"}
    pick = planner._pick_target(ts, worry, ["仕事の量"], "work_a", recent=set(), blocked={})
    assert pick.mind.target_id == "mind_a" and pick.work.target_id == "work_a"
    pick = planner._pick_target(ts, worry, ["仕事の量"], None, recent=set(), blocked={})
    assert pick.mind.target_id == "mind_a" and pick.work.target_id == "work_a"


def test_recent_counts_both_targets_of_a_pair():
    assert used_target_ids({"thesis": {"target_id": "m", "work": {"target_id": "w"}}}) == ["m", "w"]
    assert used_target_ids({"thesis": {"target_id": "m"}}) == ["m"]  # 版 1.4
    assert used_target_ids({}) == []


def test_no_target_is_refused(s_env):  # R2-30
    write_targets(s_env.config_dir, [T_LONELY])
    with pytest.raises(NoTargetError, match="的が無い") as e:
        make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert "「仕事の量が多すぎて業務が終わらないとき、何ができるのか」" in str(e.value)
    assert "テーマ：仕事の量、時間・忙しさ" in str(e.value)
    assert "config/coping_targets.yaml" in str(e.value) and isinstance(e.value, PlanError)


def test_a_broken_target_list_is_refused(s_env):  # 読み込みは全部か何もしないか（R2-29）
    write_targets(s_env.config_dir, [{**T_AFTER, "answer": "2025年には終わる"}])
    with pytest.raises(PlanError, match="的の一覧に問題がある"):
        make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)


def test_refusals_and_versions(s_env):
    p = make_planner(s_env, cfg=S_CFG)
    p.formats["E"] = p.formats["D"]
    for fmt, wid, why in (("S", "W0001", "統計が足りない"), ("E", "W0007", "形式 E はありません")):
        with pytest.raises(PlanError, match=why):
            p.plan(fmt, worry_id=wid, now=NOW)
    assert refresh_facts(p.conn, planned_s(s_env), p.formats)["schema_version"] == "1.6"
    a_plan = p.plan("A", worry_id="W0001", now=NOW)
    assert refresh_facts(p.conn, a_plan, p.formats)["schema_version"] == "1.3"


def with_two_studies(plan, conn):
    """決まりの前（2026-12-28 より前）に作った企画と同じ形：答えが 2 つ以上あるのに、対処法の章が
    なぜの研究と試した研究の両方を読む。"""
    ch = next(c for c in plan["chapters"] if c["role"] == "coping")
    ch["finding_ids"] = ["FN-s-why", *ch["finding_ids"]]
    ch["basis"] = {**ch["basis"], "why": "FN-s-why"}
    plan["findings"] = {**plan["findings"], **finding_shas(conn, ["FN-s-why"])}
    return plan


def test_refresh_facts_keeps_one_study_per_answer(s_env):
    """前の決まりで作った企画も、付け直すと、研究が 1 つの答えに 1 つまでになる（1 本目の動画の
    企画は、三つ目の答えで研究を 2 つ紹介し、1 つは前の章と同じ論文だった）。"""
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    old = with_two_studies(copy.deepcopy(plan), p.conn)
    after = refresh_facts(p.conn, old, p.formats)
    ch = {c["role"]: c for c in after["chapters"]}
    assert ch["coping"]["basis"] == {"why": None, "tested": "FN-s-try", "differs": None}
    assert ch["coping"]["finding_ids"] == ["FN-s-try"]
    assert set(after["findings"]) == {"FN-s-try", "FN-s-study1", "FN-s-study2"}
    assert after["thesis"] == plan["thesis"]  # 根拠の記録（回の筋）は、両方のまま
    assert secs(after) == secs(plan) and after["target_total_sec"] == plan["target_total_sec"]


def test_refresh_facts_keeps_both_studies_of_a_single_answer(s_env):
    """答えが 1 つの回は、なぜの研究と試した研究の両方を読む（決まりは答えが 2 つ以上の回だけ）。"""
    write_targets(s_env.config_dir, [T_AFTER], owner=["t_after"])
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    ch = next(c for c in plan["chapters"] if c["role"] == "coping")
    assert ch["finding_ids"] == ["FN-s-why", "FN-s-try"]
    after = refresh_facts(p.conn, copy.deepcopy(plan), p.formats)
    got = next(c for c in after["chapters"] if c["role"] == "coping")
    assert (got["finding_ids"], got["basis"]) == (ch["finding_ids"], ch["basis"])
    assert after["findings"] == plan["findings"]


def test_one_paper_is_introduced_once(s_env):
    """同じ論文から書いた 2 つの行は、1 回に 1 度だけ（「〜らが、〜年に発表したものだ」が 2 度出て、
    別の研究のように聞こえるため）。答えの章で読む行と同じ論文の行を、「今の働く人では」の章で
    読まない。その章の 2 つの行どうしも同じ。"""
    p = make_planner(s_env, cfg=S_CFG)

    def studies(**doi):
        with p.conn:
            for fid, d in doi.items():
                p.conn.execute(
                    "UPDATE findings SET doi = ? WHERE finding_id = ?", (d, f"FN-s-{fid}")
                )
        plan = p.plan("S", worry_id="W0007", now=NOW)
        ch = {c["role"]: c["finding_ids"] for c in plan["chapters"]}
        return ch["coping"], ch["study"]

    assert studies(**{"try": "10.1/Same", "study1": "10.1/same"}) == (
        ["FN-s-try"],
        ["FN-s-study2", "FN-s-study3"],
    )
    # 「今の働く人では」の章の中の 2 つ
    assert studies(**{"try": "10.1/other", "study2": "10.1/same"}) == (
        ["FN-s-try"],
        ["FN-s-study1", "FN-s-study3"],
    )
    # 章で読まない「なぜ」の研究と同じ論文でも、紹介は 1 度なので読んでよい
    assert studies(why="10.1/why", study1="10.1/why", study2="10.1/two") == (
        ["FN-s-try"],
        ["FN-s-study1", "FN-s-study2"],
    )


def test_refresh_facts_keeps_the_s_plan(s_env):  # R2-38・R2-43
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    work = plan["selection"][0]["work_id"]
    with p.conn:  # 企画のあとで、物語の作品に事実を足す
        p.conn.execute(
            "INSERT INTO facts(fact_id, subject_type, subject_id, scope, kind, text_ja, slots, "
            "origin, status, interest, text_sha) VALUES ('A-s-story', 'work', ?, 'work', "
            "'first_pub', '試しの作品は、ある年に出た。', '{}', 'auto', 'auto', 2, 'x')",
            (work,),
        )
    after = refresh_facts(p.conn, copy.deepcopy(plan), p.formats)
    for key in ("storyline", "stats", "thesis", "notes", "selection", "synopses", "scenes"):
        assert after[key] == plan[key], key
    assert [c["role"] for c in after["chapters"]] == ROLES
    assert [c["role"] for c in after["chapters"] if c.get("human_take")] == ["story"]
    before, ch = {c["role"]: c for c in plan["chapters"]}, {c["role"]: c for c in after["chapters"]}
    assert ch["coping"]["basis"] == before["coping"]["basis"]
    assert (ch["story"]["shows"], ch["story"]["kind"]) == (
        before["story"]["shows"],
        before["story"]["kind"],
    )
    assert ch["story"]["fact_ids"] == ["A-s-story"] and after["facts"] == {"A-s-story": "x"}
    sec = secs(after)
    assert 105 <= sec["story"] <= 130 and sec["story"] > secs(plan)["story"]
    assert after["target_total_sec"] == sum(sec.values()) == S_TOTAL_SEC[0]
    # 事実があれば、企画のときにも物語の章に付き、105〜130 秒になる
    again = p.plan("S", worry_id="W0007", now=NOW)
    story = next(c for c in again["chapters"] if c["role"] == "story")
    assert story["fact_ids"] == ["A-s-story"] and 105 <= story["target_sec"] <= 130
    assert again["target_total_sec"] == S_TOTAL_SEC[0] and again["facts"] == {"A-s-story": "x"}


def drop_index_marks(s):
    """候補表から ndc と ending の列を外す（作品の終わりと種類の印の無い、古い索引）。"""
    path = cache_path(s.ssd_root)
    pq.write_table(pq.read_table(path).drop_columns(["ndc", "ending"]), path)


def test_notes_come_in_order(s_env):  # R2-31・R2-35・R2-37・R2-41
    write_targets(s_env.config_dir, [T_OTHER])  # 試した研究なし・オーナーがまだ確かめていない
    drop_index_marks(s_env)
    plan = make_planner(s_env, llm=FakePlanLLM(broken_select=True), cfg=S_CFG).plan(
        "S", worry_id="W0007", now=NOW
    )
    assert plan_notes(plan) == [
        "試した研究なし",
        "物語の当たりが弱い（選び役が選べず、検索の 1 位を使った。"
        "作り直すか、悩みを替えるかを決める）",
        "的 t_other の文は、オーナーがまだ確かめていない（uv run koten targets list）",
        "索引に作品の終わり・種類の印が無い（uv run koten index build で作り直す）",
    ]
    story = next(c for c in plan["chapters"] if c["role"] == "story")
    assert plan["selected_by"] == "search_rank" and story["shows"] == "" and story["kind"] == ""


def test_saved_s_plan_reads_in_episode_data(s_env):  # R2-26
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    data = EpisodeData.load(p.conn, s_env.ssd_root, p.save(plan, now=NOW))
    # 比べる記号（系列@年1~年2）は、2 つの年の 1 点の記号も stats に入る（形式 S の語りの数と年）
    assert set(plan["stats"]) <= set(data.stats) and data.stat_issues == []
    assert {"s_long@2018", "s_long@2025"} <= set(data.stats)
    assert set(data.findings) == set(plan["findings"]) and data.finding_issues == []


def test_recent_stat_sources_reads_old_and_new_plans(s_env):  # R2-7
    p = make_planner(s_env, cfg=S_CFG)
    assert p.recent_stat_sources() == set()
    p.save(p.plan("S", worry_id="W0007", now=NOW), now=NOW)
    old = {"schema_version": "1.3", "format": "A", "chapters": [{"stat_ids": ["anzen_r7_amount"]}]}
    bad_key = {"format": "A", "chapters": [{"stat_ids": ["zz_bad@２０２５"]}]}  # 形の違う記号
    gone = {"format": "A", "chapters": [{"stat_ids": ["zz_gone"]}]}
    bodies = (
        (json.dumps(old), "planned"),
        (json.dumps(bad_key), "planned"),
        ("{", "planned"),  # 読めない JSON
        (json.dumps(gone), "discarded"),
    )
    with p.conn:
        for i, (body, state) in enumerate(bodies):
            p.conn.execute(
                "INSERT INTO episodes(episode_id, format, worry_ids, state, plan_json, created_at) "
                "VALUES (?, 'A', '[]', ?, ?, ?)",
                (f"E2026110{i + 2}-01", state, body, f"2026-11-0{i + 2} 00:00:00"),
            )
    got = p.recent_stat_sources()
    assert {"s_long", "s_stress", "anzen_r7_amount"} <= got
    assert not {"zz_bad", "zz_gone"} & got  # 読めない記号と取り消した回は数えない
    # 「最近」は取り消していない回の新しい 3 つ（読めない回も 1 回）。S の企画はその外
    p.cfg = replace(p.cfg, stat_episodes=3)
    assert p.recent_stat_sources() == {"anzen_r7_amount"}


def test_recent_findings_and_kinds_go_back(s_env, monkeypatch):  # R2-32・R2-37
    write_targets(s_env.config_dir, [T_AFTER], owner=["t_after"])
    p = make_planner(s_env, cfg=S_CFG)
    kinds: list = []
    real = p.story_pick

    def spy(*args, recent_kinds=(), **kw):
        kinds.append(recent_kinds)
        return real(*args, recent_kinds=recent_kinds, **kw)

    monkeypatch.setattr(p, "story_pick", spy)
    first = p.plan("S", worry_id="W0007", now=NOW)
    p.save(first, now=NOW)
    second = p.plan("S", worry_id="W0007", now=NOW, force=True)
    study = next(c for c in second["chapters"] if c["role"] == "study")
    assert study["finding_ids"] == ["FN-s-study3", "FN-s-study1"]  # 最近の 5 回で使った研究は後ろ
    kind = next(c for c in first["chapters"] if c["role"] == "story")["kind"]
    assert kind and list(kinds[0]) == [] and list(kinds[1]) == [kind]


def test_recent_story_kinds_are_the_last_two_s_plans(s_env):  # R2-37・裁き R6-7
    p = make_planner(s_env, cfg=S_CFG)

    def plan_of(fmt, kind):
        return {"format": fmt, "chapters": [{"role": "story", "kind": kind}]}

    rows = (  # 古い順
        ("S", plan_of("S", "小説")),
        ("S", plan_of("S", "詩")),  # 3 つ前の S の企画は見ない
        ("S", plan_of("S", "")),  # 種類の分からない物語（古い索引）は入れない
        ("A", plan_of("A", "日記")),  # A〜D の企画は数えない
        ("S", plan_of("S", "随筆")),
    )
    with p.conn:
        for i, (fmt, body) in enumerate(rows):
            p.conn.execute(
                "INSERT INTO episodes(episode_id, format, worry_ids, state, plan_json, created_at) "
                "VALUES (?, ?, '[]', 'planned', ?, ?)",
                (f"E2026110{i + 1}-01", fmt, json.dumps(body), f"2026-11-0{i + 1} 00:00:00"),
            )
    assert p._recent_story_kinds() == ("随筆",)  # 直近 2 つの S の企画（随筆と ""）だけ


def test_cli_default_format_s_and_the_dry_run(s_env, monkeypatch):
    st = cli_args(s_env.path, monkeypatch, llm=CountingLLM())
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    out = r.output
    assert "（保存していません） 形式S 統計から考える" in out
    assert re.search(r"統計の数字 \d+ 個（今の値 \d・昔と比べる組 \d）", out)
    assert "  統計の数字 7 個（今の値 3・昔と比べる組 2）" in out
    assert "s_long@2018~2025　2018年→2025年 減った" in out
    assert (
        "    今の値 s_stress@2025　2025年　強いストレスの内容に仕事の量を挙げた人の割合　理由："
        in out
    )
    assert "区切りの一文：この数は、2024年の調査で問いの形が一部変わったので" in out
    assert "  要約：今の値：強いストレスの内容に仕事の量を挙げた人の割合／今の値：" in out
    assert (
        f"問い：{QUESTIONS[0]['first']}。{QUESTIONS[0]['second']}。"
        f"（答え：{T_AFTER['answer']}。的 t_after・言い回し 1）" in out
    )
    assert "この場面が見せること：" in out and "研究とその強さ：なぜ なし" in out
    assert "／試した方法 FN-s-try（" in out and "／違う結果 なし" in out
    assert (
        "  研究とその強さ：なぜ なし"
        "／試した方法 FN-s-try（テスト大学が、組に分けて試した実験（2019年）。"
        "手：考え方（マインドセット））"
        "／違う結果 なし（台帳に当たる行が無い。§6.6）"
        "／今の働く人では FN-s-study1（テスト大学の、関係を調べた調査（2019年））"
        "・FN-s-study2（テスト大学の、同じ人を長く追いかけて関係を調べた調査（2019年））\n"
    ) in out
    assert f"提案とその根拠：{TRY_TEXT}（試した研究 FN-s-try の手）" in out
    # 章の行と 4 行は、回の章の順（R2-43・R2-46。版 1.6）。物語の章（ch7）に人の一言の枠
    assert (
        out.index("  ch3 study（")
        < out.index("  ch4 coping（")
        < out.index("  ch5 coping_extra（")
        < out.index("  ch6 recap（")
        < out.index("  ch7 story（")
        < out.index("  ch8 ending（")
    )
    assert re.search(r"  ch7 story（\d+秒）.*※人の一言", out) and "summary（" not in out
    assert re.search(r"  ch5 coping_extra（\d+秒）　もう一つの対処法：的 t_other\n", out)
    assert re.search(r"  ch6 recap（\d+秒）　答えをまとめる：t_after・t_other\n", out)
    assert re.search(r"  ch3 study（\d+秒）　研究 FN-s-study1, FN-s-study2\n", out)
    assert re.search(r"  ch4 coping（\d+秒）　研究 FN-s-try\n", out)
    assert (
        out.index("  問い：")
        < out.index("  研究とその強さ：")
        < out.index("  提案とその根拠：")
        < out.index("  この場面が見せること：")
    )
    assert out.index("  ch8 ending（") < out.index("  問い：")
    assert out.index("  提案とその根拠：") < out.index("  研究とその強さ（もう一つの対処法）：")
    assert "（もう一つの対処法）：" in out and "的 t_other）" in out
    assert "  選び役の入力 100 トークン（num_ctx 4096 − 出力 1024 = 3072 まで）" in out
    notes = out.split("  この場面が見せること：")[1]  # 注は 3 つ目の的 t_other のものだけ
    keep = [x for x in notes.splitlines() if "あらすじ" not in x and "人物の状況" not in x]
    notes = "\n".join(keep)
    assert notes.count("※") == 2 and "※的 t_other の文は" in notes and "※物語" not in notes


class HeavySelectLLM(CountingLLM):
    """選ぶ呼び出しの入力を、CountingLLM の 100 に extra だけ足して数える。"""

    def __init__(self, extra: int, **kw):
        super().__init__(**kw)
        self.extra = extra

    def complete(self, system, user, schema=None):
        if "候補：" in user:
            self.stats["prompt_tokens"] += self.extra
        return super().complete(system, user, schema)


OVER_LIMIT = (
    "  ※選び役の入力が上限を超えている（前の部分が切れる）。settings の story_shortlist を減らす"
)


def test_cli_dry_run_warns_when_the_select_input_is_over_the_limit(s_env, monkeypatch):  # M1
    args = ["plan", "--worry", "W0007", "--dry-run"]
    st = cli_args(s_env.path, monkeypatch, llm=HeavySelectLLM(3001))
    r = CliRunner().invoke(app, [*args, *st])
    assert r.exit_code == 0, r.output
    assert (
        "  選び役の入力 3101 トークン（num_ctx 4096 − 出力 1024 = 3072 まで）\n" + OVER_LIMIT + "\n"
    ) in r.output
    # ちょうど上限までなら言わない
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: HeavySelectLLM(2972))
    r = CliRunner().invoke(app, [*args, *st])
    assert r.exit_code == 0, r.output
    assert "  選び役の入力 3072 トークン（" in r.output and OVER_LIMIT not in r.output


def test_cli_question_and_the_notes_of_a_weak_story(s_env, monkeypatch):  # R2-30・R2-35
    drop_index_marks(s_env)
    st = cli_args(s_env.path, monkeypatch, llm=FakePlanLLM(broken_select=True))
    args = ["plan", "--worry", "W0007", "--dry-run", *st]
    r = CliRunner().invoke(app, [*args, "--question", "2"])
    assert r.exit_code == 0, r.output
    assert f"問い：{QUESTIONS[1]['first']}。" in r.output and "的 t_after・言い回し 2）" in r.output
    assert "  この場面が見せること：（無い。物語の当たりが弱い）\n  ※" in r.output
    assert "  ※物語の当たりが弱い（" in r.output
    assert (
        "  ※索引に作品の終わり・種類の印が無い（uv run koten index build で作り直す）" in r.output
    )
    assert "選び役の入力" not in r.output  # stats の無い LLM
    r = CliRunner().invoke(app, [*args, "--question", "4"])
    assert r.exit_code == 2 and r.output.count("--question の番号は 1〜3") == 1
    assert "形式S は作れません" not in r.output  # 形ごとには断らない（裁き R8-1）


def test_cli_auto_plan_refuses_a_malformed_question_once(s_env, monkeypatch):  # 裁き R8-1
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--dry-run", "--question", "4", *st])
    assert r.exit_code == 2 and r.output.count("--question の番号は 1〜3") == 1, r.output
    r = CliRunner().invoke(app, ["plan", "--format", "A", "--question", "2", "--dry-run", *st])
    assert r.exit_code == 2 and r.output.count("--question は形式 S だけ") == 1, r.output


def test_cli_auto_s_moves_on_when_stats_are_short(env, settings_file, monkeypatch):
    # Review Focus 3。m4 の悩み（嫉妬・比較・孤独。系列なし）で default_format = "S" の自動の企画
    st = cli_args(settings_file, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--dry-run", *st])
    assert (
        r.exit_code == 2 and r.output.count("統計が足りない") == 5 and "--worry で渡す" in r.output
    )
    assert "形式S は作れません：統計が足りない" in r.output
    assert "的の一覧に無いテーマの悩みは" not in r.output  # 的が無い悩みは無かった


def test_cli_auto_s_moves_on_when_a_target_is_missing(s_env, monkeypatch):  # Review Focus 3
    write_targets(s_env.config_dir, [T_LONELY])
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--dry-run", *st])
    assert r.exit_code == 2 and "W0007：形式S は作れません：的が無い" in r.output
    assert "config/coping_targets.yaml に的を下書き" in r.output
    assert "--worry で渡す" in r.output and "  的の一覧に無いテーマの悩みは、Claude が" in r.output


def test_cli_theme_without_format_means_format_c(env, settings_file, monkeypatch):  # 裁き R7-3
    # test_cli_auto_s_moves_on_when_stats_are_short と同じ settings
    # （[episode] default_format = "S"）
    st = cli_args(settings_file, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--theme", "孤独", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    assert "形式C" in r.output and "形式A は作れません" not in r.output
    r = CliRunner().invoke(
        app, ["plan", "--worry", "W0001", "--work", "aozora:001", "--dry-run", *st]
    )
    assert r.exit_code == 0 and "（保存していません） 形式B" in r.output, r.output


def test_attach_commands_send_both_plans_to_the_script(s_env):  # Ruling R4（形式 S も台本へ）
    p = make_planner(s_env, cfg=S_CFG)
    s_id = p.save(p.plan("S", worry_id="W0007", now=NOW), now=NOW)
    a_id = p.save(p.plan("A", worry_id="W0001", now=NOW), now=NOW)
    st = ["--settings", str(s_env.path)]
    for eid in (s_id, a_id):
        hint = f"台本を作る：uv run koten script --episode {eid}\n"
        facts = CliRunner().invoke(app, ["facts", "attach", "--episode", eid, *st])
        ch = json.loads(
            p.conn.execute(
                "SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,)
            ).fetchone()[0]
        )["chapters"][0]["chapter_id"]
        ref = CliRunner().invoke(
            app,
            ["ref", "attach", "--episode", eid, "--chapter", ch, "--id", "I-x", "--remove", *st],
        )
        for r in (facts, ref):
            assert r.exit_code == 0, r.output
            assert r.output.endswith(hint), r.output
            assert "段3" not in r.output


def test_story_pick_records_the_select_tokens(s_env):  # R2-10
    p = make_planner(s_env, llm=CountingLLM(), cfg=S_CFG)
    assert p.last_select_tokens is None
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 選ぶ呼び出しの分だけ（言い換えは数えない）
    p = make_planner(s_env, llm=CountingLLM(broken_select=True), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 3 回書き直しても 1 回分
    p = make_planner(s_env, llm=FakePlanLLM(), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens is None  # stats の無い LLM
    p = make_planner(s_env, llm=CallsOnlyLLM(), cfg=S_CFG)  # ClaudeCLILLM の形
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens is None  # prompt_tokens を数えない LLM は 0 でなく None


def test_script_schema_accepts_format_s():
    assert schema_errors(MINIMAL_SCRIPT) == []
    script = {**MINIMAL_SCRIPT, "format": "S"}
    assert not [e for e in schema_errors(script) if e.startswith("format")]
    assert [e for e in schema_errors({**MINIMAL_SCRIPT, "format": "E"}) if e.startswith("format")]


def test_pick_target_passes_the_worry_text_and_encoder(s_env, monkeypatch):  # 設計 §5
    """--question の鍵が無いとき、_pick_target は choose_target に悩みの文・企画の encoder・
    query_prefix を渡す（近さの並び。ファイルの autouse の fixture は encoder を None にするので、
    ここでは choose_target を偽のものに替えて、渡したものだけを見る）。"""
    import koten.plan.planner as planner_mod

    seen: dict = {}

    def fake(conn, targets, themes, **kw):
        seen.update(kw, themes=themes)
        return targets.get("t_after")

    monkeypatch.setattr(planner_mod, "choose_target", fake)
    p = make_planner(s_env, cfg=replace(S_CFG, query_prefix="q: "))
    ts = read_targets(s_env.config_dir)
    worry = {"text_general": "仕事の量が多すぎて業務が終わらない"}
    pick = p._pick_target(ts, worry, ["仕事の量"], None, recent={"t_other"}, blocked={"x": ["y"]})
    assert pick.mind.target_id == "t_after" and pick.work is None
    assert seen["worry_text"] == worry["text_general"]
    assert seen["encoder"] is p.encoder and seen["query_prefix"] == "q: "
    assert (seen["themes"], seen["recent"], seen["blocked"]) == (
        ["仕事の量"],
        {"t_other"},
        {"x": ["y"]},
    )


# --- 2本立て（仕事面の型と気持ちの面の型。2本立ての設計 §6。版 1.5） ------------------------------

PAIR_ROLES = [
    "opening",
    "stats_past",
    "stats_now",
    "study",
    "coping_work",
    "coping",
    "recap",
    "story",
    "ending",
]
W_TRY_TEXT = "朝のうちに、その日に手をつける仕事を書き出し、書いた順に手をつける"
# 気持ちの面の型 mind_a（t_after と同じ文。物語の検索も t_after の回と同じになる）と、組の仕事面の型
# work_a（見出しは「職場では」）。研究は型ごとに、なぜ・試した方法・関係の研究
MIND_A = {
    **T_AFTER,
    "id": "mind_a",
    "proposal": {
        "why": "FN-m-why",
        "untested": PROPOSAL["untested"],
        "tested": [{"finding": "FN-m-try", "text": TRY_TEXT}],
    },
}
WORK_A = {
    **T_OTHER,
    "id": "work_a",
    "side": "work",
    "with": "mind_a",
    "study_heading": "職場では",
    "proposal": {
        "why": "FN-w-why",
        "untested": T_OTHER["proposal"]["untested"],
        "tested": [{"finding": "FN-w-try", "text": W_TRY_TEXT}],
    },
}
_WHY, _TRY = S_FINDINGS[0], S_FINDINGS[1]  # 関係を調べた調査と、組に分けて試した実験の行
PAIR_FINDINGS = [
    {**_WHY, "finding_id": "FN-m-why", "target": "mind_a"},
    {**_TRY, "finding_id": "FN-m-try", "target": "mind_a"},
    {**_WHY, "finding_id": "FN-m-study1", "target": "mind_a"},
    {**_WHY, "finding_id": "FN-w-why", "target": "work_a"},
    {**_TRY, "finding_id": "FN-w-try", "target": "work_a"},
    {**_WHY, "finding_id": "FN-w-study1", "target": "work_a"},
    {**_WHY, "finding_id": "FN-w-study2", "target": "work_a"},
]


def use_pair(s, *, targets=(MIND_A, WORK_A), findings=PAIR_FINDINGS, owner=("mind_a", "work_a")):
    """的の一覧を targets（owner の型にオーナーの印）に、研究の台帳を findings にし、SSD の研究の
    表を作り直す。"""
    write_findings(s.config_dir, findings)
    write_targets(s.config_dir, list(targets), owner=owner)
    conn = connect(s.ssd_root)
    build_findings(conn, read_findings(s.config_dir))
    conn.close()


def add_story_fact(p, plan) -> None:
    """企画の物語の作品に背景の事実を 1 つ足す（物語の章が 150〜200 秒になる）。"""
    with p.conn:
        p.conn.execute(
            "INSERT INTO facts(fact_id, subject_type, subject_id, scope, kind, text_ja, slots, "
            "origin, status, interest, text_sha) VALUES ('A-s-story', 'work', ?, 'work', "
            "'first_pub', '試しの作品は、ある年に出た。', '{}', 'auto', 'auto', 2, 'x')",
            (plan["selection"][0]["work_id"],),
        )


def test_two_part_chapters_in_order(s_env):  # 2本立ての設計 §6.1・§6.5
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    roles = [c["role"] for c in plan["chapters"]]
    assert roles == PAIR_ROLES
    assert [c["chapter_id"] for c in plan["chapters"]] == [f"ch{i}" for i in range(9)]
    assert plan["schema_version"] == "1.6"
    th = plan["thesis"]
    assert th["target_id"] == "mind_a" and th["work"]["target_id"] == "work_a"
    assert "howto" in th and "howto" not in th["work"] and "howto_no" not in th["work"]
    ts = read_targets(s_env.config_dir)
    assert th["work"] == {
        "target_id": "work_a",
        "target": WORK_A["target"],
        "question_no": 1,
        "question_first": WORK_A["questions"][0]["first"],
        "question_second": WORK_A["questions"][0]["second"],
        "answer": WORK_A["answer"],
        "proposal": {"kind": "tested", "tested": "FN-w-try", "why": "FN-w-why", "text": W_TRY_TEXT},
        "sha": target_sha(ts.get("work_a"), ts.howto_forms),
    }
    # 回の問い・答え・確かめ方は気持ちの面の型から（2本立ての設計 §6.2・§6.3）
    assert (th["question_first"], th["answer"]) == (QUESTIONS[0]["first"], MIND_A["answer"])
    assert T_AFTER["howto_note"] in th["howto"]
    assert th["proposal"] == {
        "kind": "tested",
        "tested": "FN-m-try",
        "why": "FN-m-why",
        "text": TRY_TEXT,
    }
    ch = {c["role"]: c for c in plan["chapters"]}
    # 答えが 2 つ以上ある回は、研究を 1 つの答えに 1 つまでにする（試した研究を残す）
    assert ch["coping_work"]["finding_ids"] == ["FN-w-try"]
    assert ch["coping_work"]["basis"] == {"why": None, "tested": "FN-w-try", "differs": None}
    assert ch["coping"]["finding_ids"] == ["FN-m-try"]
    assert ch["coping"]["basis"] == {"why": None, "tested": "FN-m-try", "differs": None}
    keys = {"stat_ids", "candidate_ids", "worry_ids", "finding_ids", "ref_ids"}
    assert all(keys <= set(c) for c in plan["chapters"])
    assert set(plan["findings"]) == {"FN-m-try", "FN-w-try", "FN-m-study1", "FN-w-study1"}
    assert [c["role"] for c in plan["chapters"] if c.get("human_take")] == ["story"]
    assert plan_notes(plan) == [] and used_target_ids(plan) == ["mind_a", "work_a"]
    assert (ch["coping_work"]["target_id"], ch["coping"]["target_id"]) == ("work_a", "mind_a")
    assert ch["recap"]["target_ids"] == ["work_a", "mind_a"] and "extra" not in th
    # 版 1.6 の企画は、事実を付け直しても 1.6 のまま（2本立ての章と回の筋もそのまま）
    after = refresh_facts(p.conn, copy.deepcopy(plan), p.formats)
    assert after["schema_version"] == "1.6" and after["thesis"] == plan["thesis"]
    assert [c["role"] for c in after["chapters"]] == PAIR_ROLES


def test_single_mind_plan_has_no_work(s_env):  # 組の無い気持ちの面の型は、今の 1 つの型の回
    plan = planned_s(s_env)  # t_after（仕事面の型の無い一覧）
    assert [c["role"] for c in plan["chapters"]] == ROLES and "work" not in plan["thesis"]
    assert plan["schema_version"] == "1.6"
    use_pair(
        s_env, targets=(MIND_A,), owner=("mind_a",)
    )  # 研究の台帳に work_a の行はあるが型は無い
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    no_extra = [r for r in ROLES if r != "coping_extra"]  # 気持ちの面の的が 1 つだけ
    assert [c["role"] for c in plan["chapters"]] == no_extra and "work" not in plan["thesis"]
    study = next(c for c in plan["chapters"] if c["role"] == "study")
    assert study["finding_ids"] == ["FN-m-study1"]  # 型の無い work_a の研究は使わない
    assert plan["target_total_sec"] == S_TOTAL_SEC[0]


def test_question_number_is_for_mind(s_env):  # Review Focus 2
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    th = p.plan("S", worry_id="W0007", now=NOW, question="2")["thesis"]
    assert (th["question_no"], th["work"]["question_no"]) == (2, 1)
    assert th["question_first"] == MIND_A["questions"][1]["first"]
    assert (th["work"]["question_first"], th["work"]["question_second"]) == (
        WORK_A["questions"][0]["first"],
        WORK_A["questions"][0]["second"],
    )
    p.save(p.plan("S", worry_id="W0007", now=NOW, question="2"), now=NOW)
    # 仕事面の言い回しは、仕事面の型を使った回の数 % 3 + 1。確かめ方の形は回ごとに 1 つだけ進む
    th = p.plan("S", worry_id="W0007", now=NOW, force=True, question="2")["thesis"]
    assert (th["question_no"], th["work"]["question_no"], th["howto_no"]) == (2, 2, 2)
    assert th["work"]["question_first"] == WORK_A["questions"][1]["first"]
    # --question に仕事面の型の鍵：組になり、問いは気持ちの面の型の言い回し（mind_a の回は 1 つ）
    th = p.plan("S", worry_id="W0007", now=NOW, force=True, question="work_a")["thesis"]
    assert (th["target_id"], th["question_no"]) == ("mind_a", 2)
    assert (th["work"]["target_id"], th["work"]["question_no"]) == ("work_a", 2)
    p.save(p.plan("S", worry_id="W0007", now=NOW, force=True), now=NOW)
    th = p.plan("S", worry_id="W0007", now=NOW, force=True)["thesis"]
    assert (th["question_no"], th["work"]["question_no"]) == (3, 3)
    with p.conn:  # 取り消した回は数えない
        p.conn.execute("UPDATE episodes SET state = 'discarded'")
    th = p.plan("S", worry_id="W0007", now=NOW, question="2")["thesis"]
    assert (th["question_no"], th["work"]["question_no"]) == (2, 1)


def test_study_takes_mind_first_up_to_two(s_env):  # 2本立ての設計 §6.3
    use_pair(s_env)  # mind に関係の研究 1 件、work に 2 件
    study = next(c for c in planned_s(s_env)["chapters"] if c["role"] == "study")
    assert study["finding_ids"] == ["FN-m-study1", "FN-w-study1"]
    assert study["heading"] == "今の働く人では"  # 1 件目（気持ちの面の型）の見出し
    left_out = {"FN-m-study1", "FN-w-study2"}  # mind に 0 件、work に 1 件
    use_pair(s_env, findings=[r for r in PAIR_FINDINGS if r["finding_id"] not in left_out])
    study = next(c for c in planned_s(s_env)["chapters"] if c["role"] == "study")
    assert study["finding_ids"] == ["FN-w-study1"] and study["heading"] == "職場では"


def test_same_why_read_once_in_work_chapter(s_env):  # 2本立ての設計 §6.3
    """2 つの型の「なぜ」が同じ研究なら、仕事面の章で読み、気持ちの面の章では飛ばす（台帳の target
    は 1 つの鍵なので今は起きない。Basis を作って _chapters_s に渡す）。"""
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)  # 索引の行を読む（物語の一節を使う）
    ts = read_targets(s_env.config_dir)
    line = SimpleNamespace(now_keys=lambda: ["k_now"], past_keys=lambda: ["k_past"])

    def chapters(mind_basis, work_basis):
        out = p._chapters_s(
            [{"worry_id": "W0007"}],
            line,
            plan["selection"][0],
            themes=["仕事の量"],
            target=ts.get("mind_a"),
            basis=mind_basis,
            study=[],
            work=ts.get("work_a"),
            work_basis=work_basis,
        )
        return {c["role"]: c for c in out}

    work_b = Basis("FN-x", "FN-w-try", None, "tested", W_TRY_TEXT, ())
    ch = chapters(Basis("FN-x", "FN-m-try", None, "tested", TRY_TEXT, ()), work_b)
    assert ch["coping_work"]["finding_ids"] == ["FN-w-try"]
    assert ch["coping_work"]["basis"] == {"why": None, "tested": "FN-w-try", "differs": None}
    assert ch["coping"]["finding_ids"] == ["FN-m-try"]
    assert ch["coping"]["basis"] == {"why": None, "tested": "FN-m-try", "differs": None}
    # 試した研究を仕事面の章で読むなら、気持ちの面の章は、なぜの研究を読む
    ch = chapters(Basis("FN-x", "FN-w-try", None, "tested", TRY_TEXT, ()), work_b)
    assert ch["coping"]["basis"] == {"why": "FN-x", "tested": None, "differs": None}
    # なぜの研究も無ければ、研究の無い章（bare_sec）
    ch = chapters(Basis(None, "FN-w-try", None, "tested", TRY_TEXT, ()), work_b)
    assert ch["coping"]["finding_ids"] == []
    assert ch["coping"]["basis"] == {"why": None, "tested": None, "differs": None}
    # bare_sec の上の端（100 秒）に、合計に届かない分が少し乗る。研究のある仕事面の章よりは短い
    assert 100 <= ch["coping"]["target_sec"] < ch["coping_work"]["target_sec"]


def test_seconds_floor_keeps_stats(s_env):  # Review Focus 4・2本立ての設計 §6.1
    spec = {
        c["role"]: c
        for c in yaml.safe_load((DEFAULT_CONFIG_DIR / "formats.yaml").read_text("utf-8"))[
            "formats"
        ]["S"]["chapters"]
    }

    def coping_work(**basis):
        return {"role": "coping_work", "basis": basis}

    assert s_range(spec["coping_work"], coping_work(why="W", tested="T"), study=False) == (105, 150)
    assert s_range(spec["coping_work"], coping_work(why="W"), study=False) == (90, 130)
    assert s_range(spec["coping_work"], coping_work(), study=False) == (90, 130)  # bare_sec は無い
    floors = {"stats_now": 150, "stats_past": 120}
    chapters = [
        {"role": r, "target_sec": n}
        for r, n in (("opening", 30), ("stats_now", 153), ("stats_past", 121), ("ending", 20))
    ]
    spill_seconds(chapters, 318, floors=floors)  # 6 秒多い：下の端までだけ引き、2 秒は残す
    assert [c["target_sec"] for c in chapters] == [30, 150, 120, 20]
    chapters[1]["target_sec"], chapters[2]["target_sec"] = 160, 120
    spill_seconds(chapters, 324, floors=floors)  # stats_past は下の端：stats_now から全部引く
    assert [c["target_sec"] for c in chapters] == [30, 154, 120, 20]
    spill_seconds(chapters, 330, floors=floors)  # 足りない分は今までどおり半分ずつ足す
    assert [c["target_sec"] for c in chapters] == [30, 157, 123, 20]
    spill_seconds(chapters, 318)  # floors が無ければ今までどおり（下の端より下げてよい）
    assert [c["target_sec"] for c in chapters] == [30, 151, 117, 20]
    # 1 つの型の回：物語に事実が付いても、合計は 11 分
    p = make_planner(s_env, cfg=S_CFG)
    add_story_fact(p, p.plan("S", worry_id="W0007", now=NOW))
    single = p.plan("S", worry_id="W0007", now=NOW)
    assert single["target_total_sec"] == sum(secs(single).values()) == S_TOTAL_SEC[0]
    # 2本立てで両方に試した研究、物語に事実が付く：章の目安の真ん中の和で、11〜13 分に収まる
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    story = next(c for c in plan["chapters"] if c["role"] == "story")
    assert story["fact_ids"] == ["A-s-story"]  # mind_a は t_after と同じ文なので同じ物語
    for got in (plan, refresh_facts(p.conn, copy.deepcopy(plan), p.formats)):
        sec = secs(got)
        assert S_TOTAL_SEC[0] <= got["target_total_sec"] == sum(sec.values()) <= S_TOTAL_SEC[1]
        assert sec["stats_now"] >= 45 and sec["stats_past"] >= 40
    with p.conn:  # 事実が無くても、下の端は割らない
        p.conn.execute("DELETE FROM facts WHERE fact_id = 'A-s-story'")
    bare = refresh_facts(p.conn, copy.deepcopy(plan), p.formats)["target_total_sec"]
    assert S_TOTAL_SEC[0] <= bare <= plan["target_total_sec"]


def test_old_14_plan_still_reads(s_env, capsys):  # Review Focus 1
    p = make_planner(s_env, cfg=S_CFG)
    plan14 = p.plan("S", worry_id="W0007", now=NOW)  # 1 つの型の回は、版 1.4 の企画と同じ形
    plan14["schema_version"] = "1.4"
    plan14["chapters"] = [  # 版 1.4 の企画には、3 つ目の対処法も答えをまとめる章も無い
        c for c in plan14["chapters"] if c["role"] not in ("coping_extra", "recap")
    ]
    del plan14["thesis"]["extra"]
    for c in plan14["chapters"]:  # 版 1.4 の企画には、章の senjin_id も回の senjin も無い
        c.pop("senjin_id", None)
    del plan14["senjin"]
    assert "work" not in plan14["thesis"]
    assert "coping_work" not in {c["role"] for c in plan14["chapters"]}
    out = refresh_facts(p.conn, copy.deepcopy(plan14), p.formats)
    assert out["schema_version"] == "1.4" and out["target_total_sec"] == S_TOTAL_SEC[0]
    assert out["thesis"] == plan14["thesis"]
    _echo_thesis(p.conn, plan14)
    lines = capsys.readouterr().out.splitlines()
    assert [x.split("：")[0] for x in lines] == [
        "  問い",
        "  研究とその強さ",
        "  提案とその根拠",
        "  この場面が見せること",
    ]
    assert lines[2] == f"  提案とその根拠：{TRY_TEXT}（試した研究 FN-s-try の手）"
    # 版 1.4 の企画を最近の回に持っていても、2本立ての企画が作れる（仕事面の言い回しは 1 から）
    p.save(plan14, now=NOW)
    use_pair(s_env)
    write_senjin(s_env.config_dir, owned(senjin_id="SJ-m", targets="mind_a"))
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW, force=True)
    assert coping_senjin(plan) == {
        "coping_work": None,
        "coping": "SJ-m",
    }  # 1.4 の回は最近に数えない
    th = plan["thesis"]
    assert (th["target_id"], th["work"]["target_id"], th["work"]["question_no"]) == (
        "mind_a",
        "work_a",
        1,
    )
    assert th["howto_no"] == 2  # 版 1.4 の回も確かめ方の形の数に入る


def test_two_part_notes(s_env):  # 仕事面の型の注（オーナーの確かめ・対処法の組）
    work = {**WORK_A, "proposal": {**WORK_A["proposal"], "tested": []}}
    findings = [r for r in PAIR_FINDINGS if r["finding_id"] != "FN-w-try"]
    use_pair(s_env, targets=(MIND_A, work), findings=findings, owner=("mind_a",))
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert plan_notes(plan) == [
        "仕事面の型 work_a：試した研究なし",
        "的 work_a の文は、オーナーがまだ確かめていない（uv run koten targets list）",
    ]
    assert plan["thesis"]["work"]["proposal"] == {
        "kind": "untested",
        "tested": None,
        "why": "FN-w-why",
        "text": T_OTHER["proposal"]["untested"],
    }


def test_dry_run_lines_two_part(s_env, monkeypatch):  # 2本立ての設計 §6.6
    use_pair(s_env)
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    out = r.output
    survey = "テスト大学の、関係を調べた調査（2019年）"
    tried = "テスト大学が、組に分けて試した実験（2019年）。手：考え方（マインドセット）"
    differs = "違う結果 なし（台帳に当たる行が無い。§6.6）"
    assert (
        f"  研究とその強さ（仕事面）：なぜ なし／試した方法 FN-w-try（{tried}）／{differs}\n"
    ) in out
    assert (
        f"  研究とその強さ（気持ちの面）：なぜ なし／試した方法 FN-m-try（{tried}）"
        f"／{differs}／今の働く人では FN-m-study1（{survey}）・FN-w-study1（{survey}）\n"
    ) in out
    assert (
        f"  提案とその根拠（仕事面）：{W_TRY_TEXT}（試した研究 FN-w-try の手。的 work_a）\n" in out
    )
    assert (
        f"  提案とその根拠（気持ちの面）：{TRY_TEXT}（試した研究 FN-m-try の手。的 mind_a）\n"
        in out
    )
    assert "  研究とその強さ：" not in out and "  提案とその根拠：" not in out
    assert (
        out.index("  問い：")
        < out.index("  研究とその強さ（仕事面）：")
        < out.index("  研究とその強さ（気持ちの面）：")
        < out.index("  提案とその根拠（仕事面）：")
        < out.index("  提案とその根拠（気持ちの面）：")
        < out.index("  この場面が見せること：")
    )
    assert "（答え：仕事は終わらなくても、仕事の終わりは決められる。的 mind_a・言い回し 1）" in out
    assert re.search(r"  ch4 coping_work（\d+秒）　研究 FN-w-try\n", out)
    assert re.search(r"  ch5 coping（\d+秒）　研究 FN-m-try\n", out)


def test_story_pick_sees_no_work_target(s_env):  # 2本立ての設計 §6.6：選び役の入力は気持ちの面の型
    use_pair(s_env)
    llm = FakePlanLLM()
    plan = make_planner(s_env, llm=llm, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert plan["thesis"]["work"]["target_id"] == "work_a"
    select = [u for _, u in llm.seen if "候補：" in u]
    assert select and all(MIND_A["target"] in u and MIND_A["answer"] in u for u in select)
    for system, user in llm.seen:  # 物語の検索の言い換えにも、選び役にも、仕事面の型の文は無い
        for text in (WORK_A["target"], WORK_A["answer"], W_TRY_TEXT):
            assert text not in system + user


def test_work_notes_are_not_doubled(s_env):  # 研究の表が古いときの注は 1 度だけ
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    with p.conn:
        p.conn.execute("DROP TABLE findings")
    notes = p.plan("S", worry_id="W0007", now=NOW)["notes"]
    old = [n for n in notes if "研究の表に use の列が無い" in n]
    assert old == [
        "研究の表に use の列が無い（古い表か、表が無い。uv run koten findings build で作り直す）"
    ]


# --- 先人（2本立ての設計 §6.4〜§6.6。版 1.5） ------------------------------------------------


def owned(**kw) -> dict:
    """先人の台帳の 1 行（tests/test_senjin.py の GOOD に kw を当てる）に、今の sha でオーナーの
    印を付ける。"""
    # 人は行ごとに別にする（同じ人は 1 回に 1 度なので、既定の人のままだと 2 つ目の行が外れる）
    row = {**SJ_GOOD, "status": "verified", "person_ja": f"先人{kw.get('senjin_id')}", **kw}
    s = Senjin(**{**row, "targets": tuple(row["targets"].split(";"))})
    return {
        **row,
        "checked_by": HUMAN_CHECKER,
        "checked_at": "2026-12-05",
        "checked_sha": senjin_sha(s),
    }


def coping_senjin(plan) -> dict[str, str | None]:
    """対処法の章（coping_work・coping）の senjin_id。"""
    return {c["role"]: c["senjin_id"] for c in plan["chapters"] if "senjin_id" in c}


def test_senjin_ids_on_chapters(s_env):  # 2本立ての設計 §6.4・§6.5
    use_pair(s_env)
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-w", targets="work_a", era="classic"),
        owned(senjin_id="SJ-m", targets="mind_a", era="classic"),
        owned(senjin_id="SJ-m2", targets="mind_a", era="modern"),
        {"senjin_id": "SJ-a0", "targets": "mind_a", "era": "classic"},  # オーナーの印が無い
    )
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    ch = {c["role"]: c for c in plan["chapters"]}
    assert ch["coping_work"]["senjin_id"] == "SJ-w" and ch["coping"]["senjin_id"] == "SJ-m"
    assert coping_senjin(plan) == {"coping_work": "SJ-w", "coping": "SJ-m"}  # ほかの章には無い
    rows = {r.senjin_id: r for r in read_senjin(s_env.config_dir, target_ids={"mind_a", "work_a"})}
    assert plan["senjin"] == {"SJ-w": senjin_sha(rows["SJ-w"]), "SJ-m": senjin_sha(rows["SJ-m"])}
    # 先人の秒は企画の秒に入れない（台本の G7 だけ）
    assert S_TOTAL_SEC[0] <= plan["target_total_sec"] <= S_TOTAL_SEC[1]
    assert plan_notes(plan) == []
    # 版 1.5 の企画は、事実を付け直しても先人の欄はそのまま
    after = refresh_facts(p.conn, copy.deepcopy(plan), p.formats)
    assert coping_senjin(after) == coping_senjin(plan) and after["senjin"] == plan["senjin"]
    # 最近の回（直近 stat_episodes 回）で使った行は後ろ（仕事面は 1 行だけなので同じ行）
    p.save(plan, now=NOW)
    again = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert coping_senjin(again) == {"coping_work": "SJ-w", "coping": "SJ-m2"}
    # targets が "work_a;mind_a" の 1 行は、1 回の中で 1 度だけ（仕事面の章が先に取る）
    write_senjin(s_env.config_dir, owned(senjin_id="SJ-both", targets="work_a;mind_a"))
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW, force=True)
    assert coping_senjin(plan) == {"coping_work": "SJ-both", "coping": None}
    assert list(plan["senjin"]) == ["SJ-both"]
    # 1 つの型の回は coping の章だけ
    use_pair(s_env, targets=(MIND_A,), owner=("mind_a",))
    write_senjin(s_env.config_dir, owned(senjin_id="SJ-m", targets="mind_a"))
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW, force=True)
    assert coping_senjin(plan) == {"coping": "SJ-m"} and list(plan["senjin"]) == ["SJ-m"]


def test_no_senjin_is_none(s_env):  # 2本立ての設計 §6.4：オーナーの行が無ければ飛ばす
    single = planned_s(s_env)  # config の senjin.csv は列の行だけ
    assert coping_senjin(single) == {"coping": None, "coping_extra": None}
    assert single["senjin"] == {}
    use_pair(s_env)
    none = {"coping_work": None, "coping": None}
    plan = planned_s(s_env)
    assert coping_senjin(plan) == none and plan["senjin"] == {}
    write_senjin(s_env.config_dir, {"senjin_id": "SJ-w", "targets": "work_a"})  # 印が無い
    plan = planned_s(s_env)
    assert coping_senjin(plan) == none and plan["senjin"] == {}
    (s_env.config_dir / SENJIN_FILE).unlink()  # 台帳が無い
    plan = planned_s(s_env)
    assert coping_senjin(plan) == none and plan["senjin"] == {}
    write_senjin(s_env.config_dir, {"era": "old"})  # 台帳に問題があれば企画を作らない
    with pytest.raises(PlanError, match="(?s)先人の台帳に問題がある.*era は classic か modern"):
        planned_s(s_env)


def test_senjin_person_and_work_left_out_of_story(s_env, monkeypatch):  # 2本立ての設計 §6.4
    use_pair(s_env)
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-w", targets="work_a", passage_id="tsurezure:52", person_id=""),
        owned(senjin_id="SJ-m", targets="mind_a", passage_id="", person_id="aozora:person:000081"),
    )
    p = make_planner(s_env, cfg=S_CFG)
    with p.conn:  # 同じ人の別名の ID
        p.conn.execute(
            "INSERT INTO persons(person_id, canonical_id, name) "
            "VALUES ('aozora:person:000082', 'aozora:person:000081', '別名')"
        )
    seen: dict = {}
    real = p.story_pick

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(p, "story_pick", spy)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    kenko = author_id(load_canon(s_env.config_dir)["tsurezure"])
    assert kenko == "canon:person:兼好"
    assert seen["exclude_work_ids"] == ["canon:tsurezure"]
    assert seen["exclude_author_ids"] == sorted(
        [kenko, "aozora:person:000081", "aozora:person:000082"]
    )
    # 最近の回の作品・人の数（usage の表）には入れない
    eid = p.save(plan, now=NOW)
    used = p.conn.execute(
        "SELECT work_id, author_id FROM usage WHERE episode_id = ?", (eid,)
    ).fetchall()
    assert {r[0] for r in used} == {plan["selection"][0]["work_id"]}
    assert not {kenko, "aozora:person:000081", "aozora:person:000082"} & {r[1] for r in used}
    # person_id を書いた行は、passage_id があっても人は person_id（作品は passage_id の作品）
    write_senjin(
        s_env.config_dir,
        owned(
            senjin_id="SJ-m", targets="mind_a", passage_id="hojoki:1", person_id="aozora:person:9"
        ),
    )
    seen.clear()
    p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert seen["exclude_work_ids"] == ["canon:hojoki"]
    assert seen["exclude_author_ids"] == ["aozora:person:9"]


def test_missing_interp_is_noted(s_env):  # 2本立ての設計 §7.1：原文は確かめ済みの解釈を ID で指す
    use_pair(s_env)
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-m", targets="mind_a", interp_id="I-test-52", passage_id="tsurezure:52"),
    )
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    assert coping_senjin(plan)["coping"] == "SJ-m"  # 行は使う
    note = "先人 SJ-m の原文は飛ばす（時代の解釈 I-test-52 が SSD に無い。uv run koten ref build）"
    assert plan_notes(plan) == [note]
    with p.conn:
        p.conn.execute(
            "INSERT INTO renderings(rendering_id, passage_key, ref_id, role, lang, text, locator, "
            "status, text_sha) VALUES ('I-test-52', 'tsurezure:52', 'R-test', 'original', 'ja', "
            "'本文', '第52段', 'verified', 'x')"
        )
    assert plan_notes(p.plan("S", worry_id="W0007", now=NOW)) == []


W_SENJIN = (
    "毎朝、その日に手をつける仕事を紙に書き出し、書いた順に一つずつ片づけ、夜にはその日に"
    "したことを振り返って書き留めた"
)


def test_dry_run_senjin_lines(s_env, monkeypatch):  # 2本立ての設計 §6.6
    use_pair(s_env)
    write_senjin(
        s_env.config_dir,
        owned(
            senjin_id="SJ-w",
            targets="work_a",
            person_ja="先人甲",
            source_ja="甲の自伝",
            text_ja=W_SENJIN,
        ),
        owned(senjin_id="SJ-m", targets="mind_a", person_ja="先人乙", source_ja="乙の日記"),
    )
    assert len(W_SENJIN) > 40
    st = cli_args(s_env.path, monkeypatch)

    def dry_run() -> str:
        r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
        assert r.exit_code == 0, r.output
        return r.output

    out = dry_run()
    assert f"  先人（仕事面）：先人甲（甲の自伝）{W_SENJIN[:40]}\n" in out
    assert f"  先人（気持ちの面）：先人乙（乙の日記）{SJ_GOOD['text_ja']}\n" in out
    assert "  先人：" not in out
    assert (
        out.index("  研究とその強さ（気持ちの面）：")
        < out.index("  先人（仕事面）：")
        < out.index("  先人（気持ちの面）：")
        < out.index("  提案とその根拠（仕事面）：")
    )
    # 2 つの型に当たる 1 行を仕事面の章が使った：気持ちの面の「なし」は、台帳に無いとは言わない
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-both", targets="work_a;mind_a", person_ja="先人丙", source_ja="丙の書"),
    )
    out = dry_run()
    assert f"  先人（仕事面）：先人丙（丙の書）{SJ_GOOD['text_ja']}\n" in out
    assert "  先人（気持ちの面）：なし（オーナーが確かめた行は仕事面の章で使った）\n" in out
    assert "台帳にオーナーが確かめた行が無い" not in out
    # 同じ人の別の行しか無い：気持ちの面の「なし」は、同じ人だからと言う
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-w", targets="work_a", person_ja="先人丙"),
        owned(senjin_id="SJ-m2", targets="mind_a", person_ja="先人丙"),
    )
    out = dry_run()
    same = "なし（オーナーが確かめた行の人は仕事面の章で出る。同じ人は1回に1度）"
    assert f"  先人（気持ちの面）：{same}\n" in out
    nothing = "なし（台帳にオーナーが確かめた行が無い）"
    write_senjin(s_env.config_dir)  # 列の行だけ
    out = dry_run()
    assert f"  先人（仕事面）：{nothing}\n" in out and f"  先人（気持ちの面）：{nothing}\n" in out
    # 1 つの型の回は「先人：」の 1 行
    use_pair(s_env, targets=(MIND_A,), owner=("mind_a",))
    assert f"  先人：{nothing}\n" in dry_run()
    write_senjin(s_env.config_dir, owned(senjin_id="SJ-m", targets="mind_a", person_ja="先人乙"))
    out = dry_run()
    assert f"  先人：先人乙（フランクリンの自伝）{SJ_GOOD['text_ja']}\n" in out
    assert out.index("  研究とその強さ：") < out.index("  先人：") < out.index("  提案とその根拠：")


# --- 版 1.6：見本の並び・3 つ目の対処法（coping_extra）・答えをまとめる章（recap） ---------------


def chapter_of(plan, role):
    return next(c for c in plan["chapters"] if c["role"] == role)


def test_s_plan_order_and_version(s_env):  # 見本 5 版の並び
    plan = planned_s(s_env)
    assert [c["role"] for c in plan["chapters"]] == ROLES
    assert plan["schema_version"] == "1.6"
    assert plan["target_total_sec"] == sum(secs(plan).values()) == S_TOTAL_SEC[0]


def test_extra_target_and_recap(s_env):
    plan = planned_s(s_env)
    ex = chapter_of(plan, "coping_extra")
    assert ex["target_id"] == "t_other" and chapter_of(plan, "coping")["target_id"] == "t_after"
    ts = read_targets(s_env.config_dir)
    th = plan["thesis"]["extra"]
    assert th["target_id"] == "t_other" and th["answer"] == T_OTHER["answer"]
    assert th["sha"] == target_sha(ts.get("t_other"), ts.howto_forms)
    assert "howto" not in th and th["question_no"] == 1
    assert used_target_ids(plan) == ["t_after", "t_other"]
    recap = chapter_of(plan, "recap")
    assert recap["target_ids"] == ["t_after", "t_other"]
    for key in ("stat_ids", "finding_ids", "ref_ids", "candidate_ids"):
        assert recap[key] == []
    assert 25 <= recap["target_sec"] <= 35


def test_extra_question_rotates_with_earlier_episodes(s_env):
    p = make_planner(s_env, cfg=S_CFG)
    p.save(p.plan("S", worry_id="W0007", now=NOW), now=NOW)
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW, force=True)
    assert plan["thesis"]["extra"]["question_no"] == 2


def test_no_extra_without_third_target(s_env):
    write_targets(s_env.config_dir, [T_AFTER, T_LONELY], owner=["t_after"])
    plan = planned_s(s_env)
    assert "coping_extra" not in [c["role"] for c in plan["chapters"]]
    assert "extra" not in plan["thesis"]
    assert chapter_of(plan, "recap")["target_ids"] == ["t_after"]


WORK_B = {**T_OTHER, "id": "work_b", "side": "work", "with": "t_other"}


def test_extra_skips_work_side_targets(s_env):
    use_pair(s_env, targets=(MIND_A, WORK_A, T_OTHER, WORK_B), owner=("mind_a", "work_a"))
    plan = planned_s(s_env)
    ex = chapter_of(plan, "coping_extra")
    assert ex["target_id"] == "t_other"
    assert ex["target_id"] not in {"work_a", "mind_a", "work_b"}
    assert chapter_of(plan, "coping_work")["target_id"] == "work_a"
    assert chapter_of(plan, "recap")["target_ids"] == ["work_a", "mind_a", "t_other"]
    # 仕事面の型と、その組の気持ちの面の型だけの一覧では、3 つ目の的が無い
    use_pair(s_env)
    ts = read_targets(s_env.config_dir)
    p = make_planner(s_env, cfg=S_CFG)
    pick = p._pick_target(ts, {"text_general": "x"}, ["仕事の量"], None, recent=set(), blocked={})
    assert p._pick_extra(ts, ["仕事の量"], pick, recent=set(), blocked={}, worry_text="x") is None


def test_extra_chapter_never_rereads_findings(s_env):
    use_pair(s_env)
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    ts = read_targets(s_env.config_dir)
    line = SimpleNamespace(now_keys=lambda: ["k_now"], past_keys=lambda: ["k_past"])
    out = p._chapters_s(
        [{"worry_id": "W0007"}],
        line,
        plan["selection"][0],
        themes=["仕事の量"],
        target=ts.get("mind_a"),
        basis=Basis("FN-m-why", "FN-m-try", None, "tested", TRY_TEXT, ()),
        study=[],
        work=ts.get("work_a"),
        work_basis=Basis("FN-w-why", "FN-w-try", None, "tested", W_TRY_TEXT, ()),
        extra=target_of(T_OTHER),
        extra_basis=Basis("FN-m-why", "FN-x", None, "tested", TRY_TEXT, ()),
    )
    ch = {c["role"]: c for c in out}
    assert ch["coping_extra"]["finding_ids"] == ["FN-x"]
    assert ch["coping_extra"]["basis"] == {"why": None, "tested": "FN-x", "differs": None}
    read = [
        f
        for c in out
        if c["role"] in ("coping_work", "coping", "coping_extra", "study")
        for f in c["finding_ids"]
    ]
    assert len(read) == len(set(read))


def senjin_person_of(config_dir, senjin_id):
    r = next(
        x
        for x in read_senjin(config_dir, target_ids={"t_after", "t_other"})
        if x.senjin_id == senjin_id
    )
    return r.person_id or r.person_ja


def test_extra_senjin_picked(s_env):
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-test", targets="t_after", person_ja="先人甲"),
        owned(senjin_id="SJ-other-test", targets="t_other", person_ja="先人乙"),
    )
    plan = planned_s(s_env)
    assert chapter_of(plan, "coping")["senjin_id"] == "SJ-after-test"
    assert chapter_of(plan, "coping_extra")["senjin_id"] == "SJ-other-test"
    assert set(plan["senjin"]) == {"SJ-after-test", "SJ-other-test"}
    assert [c["senjin_id"] for c in plan["chapters"] if "senjin_id" in c] == [
        "SJ-after-test",
        "SJ-other-test",
    ]


def test_same_person_not_twice(s_env):  # 同じ人（別の行）は 1 回に 1 度
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-ma", targets="t_after", person_ja="マルクス・アウレリウス"),
        owned(senjin_id="SJ-other-ma", targets="t_other", person_ja="マルクス・アウレリウス"),
    )
    plan = planned_s(s_env)
    assert chapter_of(plan, "coping")["senjin_id"] == "SJ-after-ma"
    assert chapter_of(plan, "coping_extra")["senjin_id"] is None
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-ma", targets="t_after", person_ja="マルクス・アウレリウス"),
        owned(senjin_id="SJ-other-ma", targets="t_other", person_ja="マルクス・アウレリウス"),
        owned(senjin_id="SJ-other-zz", targets="t_other", person_ja="先人乙"),
    )
    plan = planned_s(s_env)
    ids = [c["senjin_id"] for c in plan["chapters"] if c.get("senjin_id")]
    assert ids == ["SJ-after-ma", "SJ-other-zz"]
    people = [senjin_person_of(s_env.config_dir, i) for i in ids]
    assert len(people) == len(set(people))


def test_same_person_moves_so_both_chapters_get_one(s_env):  # W0007：同じ人は 1 回に 1 度でも、
    # 前の章が古典の人を取ったせいで、あとの章が空にならない（前の章は別の人の行にする）
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-ma", targets="t_after", person_ja="マルクス", era="classic"),
        owned(senjin_id="SJ-after-fr", targets="t_after", era="modern"),
        owned(senjin_id="SJ-other-ma", targets="t_other", person_ja="マルクス", era="classic"),
    )
    plan = planned_s(s_env)
    assert chapter_of(plan, "coping")["senjin_id"] == "SJ-after-fr"
    assert chapter_of(plan, "coping_extra")["senjin_id"] == "SJ-other-ma"


def test_old_15_plan_still_reads(s_env, capsys):
    p = make_planner(s_env, cfg=S_CFG)
    plan = p.plan("S", worry_id="W0007", now=NOW)
    old = copy.deepcopy(plan)
    old["schema_version"] = "1.5"
    old["chapters"] = [c for c in old["chapters"] if c["role"] not in ("coping_extra", "recap")]
    del old["thesis"]["extra"]
    out = refresh_facts(p.conn, copy.deepcopy(old), p.formats)
    assert out["schema_version"] == "1.5" and used_target_ids(out) == ["t_after"]
    _echo_thesis(p.conn, old)
    assert "問い" in capsys.readouterr().out


# ---- 段3-4：物語の章のあらすじ・人物の状況の ID と指紋 ----


def story_of(plan):
    return next(c for c in plan["chapters"] if c["role"] == "story")


def put_story_rows(s, plan, *, syn=None, scene=None):
    """企画の物語の一節のあらすじ・人物の状況の行を台帳に書いて、SSD に入れる。"""
    from tests.test_story_ledger import SCENE_COLUMNS, SYNOPSIS_COLUMNS, put
    from tests.test_story_ledger import scene as scene_row
    from tests.test_story_ledger import syn as syn_row

    cid = story_of(plan)["candidate_ids"][0]
    work = cid.split("#")[0]
    cfg = s.config_dir
    put(cfg, "synopses.csv", SYNOPSIS_COLUMNS, *([syn_row(work, **syn)] if syn is not None else []))
    put(cfg, "scenes.csv", SCENE_COLUMNS, *([scene_row(cid, **scene)] if scene is not None else []))
    conn = connect(s.ssd_root)
    build_story(conn, cfg)
    conn.close()
    return cid, work


def test_story_ids_filled_before_draft(s_env):
    plan = planned_s(s_env)
    st = story_of(plan)
    cid = st["candidate_ids"][0]
    assert st["synopsis_ids"] == [synopsis_id(cid.split("#")[0])]
    assert st["scene_ids"] == [scene_id(cid)]
    assert plan["synopses"] == {st["synopsis_ids"][0]: ""}
    assert plan["scenes"] == {st["scene_ids"][0]: ""}
    assert any("まだ無い" in n and "story draft" in n for n in plan["notes"])
    assert any(n.startswith("人物の状況 SC-") and "まだ無い" in n for n in plan["notes"])


def test_story_shas_from_usable_rows(s_env):
    plan = planned_s(s_env)
    cid, work = put_story_rows(s_env, plan, syn={}, scene={})
    p = make_planner(s_env, cfg=S_CFG)
    again = refresh_story(p.conn, plan)
    from koten.story.ledger import load_story

    rows = load_story(p.conn, [synopsis_id(work), scene_id(cid)])
    assert again["synopses"] == {synopsis_id(work): rows[synopsis_id(work)].text_sha}
    assert again["scenes"] == {scene_id(cid): rows[scene_id(cid)].text_sha}
    assert again["synopses"][synopsis_id(work)] != ""
    ai = [n for n in again["notes"] if "AI が確かめただけ" in n]
    assert len(ai) == 2 and all(n.endswith("（台本のあとで確かめる）") for n in ai)


def test_draft_row_sha_is_empty_and_noted(s_env):
    plan = planned_s(s_env)
    put_story_rows(s_env, plan, syn={"status": "draft", "issues": "長さ：長い"}, scene={})
    p = make_planner(s_env, cfg=S_CFG)
    again = refresh_story(p.conn, plan)
    assert list(again["synopses"].values()) == [""]
    assert any("下書きのまま（長さ：長い。uv run koten story draft" in n for n in again["notes"])


def test_owner_checked_rows_have_no_note(s_env):
    from tests.test_story_ledger import T2, verified

    plan = planned_s(s_env)
    put_story_rows(s_env, plan, syn=verified(), scene=verified(by="Claude（オーナーが任せた）"))
    p = make_planner(s_env, cfg=S_CFG)
    again = refresh_story(p.conn, plan)
    assert not [n for n in again["notes"] if n.startswith(("あらすじ SY-", "人物の状況 SC-"))]
    assert list(again["synopses"].values()) == [text_sha_of(T2)]


def text_sha_of(t):
    from koten.facts.store import text_sha

    return text_sha(t)


def test_unsafe_scene_candidate_is_skipped(s_env):
    from koten.plan.planner import unsafe_scene_chunks

    plan = planned_s(s_env)
    cid, _ = put_story_rows(
        s_env, plan, syn={}, scene={"status": "draft", "issues": "安全：死因を避けられない"}
    )
    p = make_planner(s_env, cfg=S_CFG)
    assert unsafe_scene_chunks(p.conn) == {cid.rsplit("/q", 1)[0]}
    assert story_of(p.plan("S", worry_id="W0007", now=NOW))["candidate_ids"] != [cid]


def test_unsafe_scene_row_keeps_its_whole_chunk_out(s_env):
    """安全の理由の人物の状況の行は、同じチャンクのほかの一節も外す（augment は /q の番号を
    振り直す。同じチャンクのほかの一節も、危ない場面に同じくらい近い）。"""
    plan = planned_s(s_env)
    cid = story_of(plan)["candidate_ids"][0]
    chunk = cid.rsplit("/q", 1)[0]
    other = f"{chunk}/q99"  # 振り直したあとの番号（企画が選んだ一節とは別の ID）
    from tests.test_story_ledger import SCENE_COLUMNS, put
    from tests.test_story_ledger import scene as scene_row

    put(
        s_env.config_dir,
        "scenes.csv",
        SCENE_COLUMNS,
        scene_row(other, status="draft", issues="安全：死因を避けられない"),
    )
    conn = connect(s_env.ssd_root)
    build_story(conn, s_env.config_dir)
    conn.close()
    again = story_of(make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW))
    assert again["candidate_ids"][0].rsplit("/q", 1)[0] != chunk


def test_unsafe_scene_chunks_without_table(s_env):
    from koten.plan.planner import unsafe_scene_chunks

    p = make_planner(s_env, cfg=S_CFG)
    p.conn.execute("DROP TABLE IF EXISTS scenes")
    assert unsafe_scene_chunks(p.conn) == set()


def test_empty_canon_scene_is_dropped_from_plan(s_env):
    """古典の一節の空の人物の状況（使える行）は、章の欄にも企画の scenes にも入れない。"""
    from tests.test_story_ledger import SCENE_COLUMNS, put
    from tests.test_story_ledger import scene as scene_row

    plan = planned_s(s_env)
    cid = "canon:lunyu:1.1"
    st = story_of(plan)
    st["candidate_ids"] = [cid]
    plan["selection"][0] = {**plan["selection"][0], "candidate_id": cid, "work_id": "canon:lunyu"}
    plan["selection"] = [plan["selection"][0]]
    put(
        s_env.config_dir,
        "scenes.csv",
        SCENE_COLUMNS,
        scene_row(cid, text="", support="[]", evidence="[]", work_id="canon:lunyu"),
    )
    conn = connect(s_env.ssd_root)
    build_story(conn, s_env.config_dir)
    again = refresh_story(conn, plan)
    assert story_of(again)["scene_ids"] == [] and again["scenes"] == {}
    assert story_of(again)["synopsis_ids"] == [synopsis_id("canon:lunyu")]
    assert not [n for n in again["notes"] if n.startswith("人物の状況")]


def test_refresh_story_keeps_the_passage(s_env):
    plan = planned_s(s_env)
    put_story_rows(s_env, plan, syn={}, scene={})
    p = make_planner(s_env, cfg=S_CFG)
    before = copy.deepcopy(plan)
    again = refresh_story(p.conn, plan)
    assert plan == before  # 元の企画は変えない
    for key in ("selection", "storyline", "stats", "thesis"):
        assert again[key] == plan[key], key
    assert story_of(again)["candidate_ids"] == story_of(plan)["candidate_ids"]
    assert [c["role"] for c in again["chapters"]] == ROLES
    # 2 度作り直しても注は重ならない
    twice = refresh_story(p.conn, again)
    assert twice["notes"] == again["notes"]


# --- 例え話の人物（2026-12-20 オーナー 質問3） ---------------------------------------------------


def test_s_plan_has_a_persona_and_the_next_one_differs(s_env):
    ledger = {x["id"]: x for x in load_personas(s_env.config_dir)}
    p = make_planner(s_env, cfg=S_CFG)
    first = p.plan("S", worry_id="W0007", now=NOW)
    assert first["persona"] == ledger["P01"]  # 前の回が無ければ台帳の先頭（行の写し）
    assert first["schema_version"] == "1.6"  # 企画の版は上げない
    p.save(first, now=NOW)
    second = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert second["persona"]["id"] != first["persona"]["id"]
    assert second["persona"]["age"] != first["persona"]["age"]  # 直前と同じ年代は後ろ
    p.save(second, now=NOW)
    third = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert third["persona"]["id"] not in {first["persona"]["id"], second["persona"]["id"]}
    # 保存した企画から読める（EpisodeData の plan にそのまま入る）
    eid = p.save(third, now=NOW)
    data = EpisodeData.load(p.conn, s_env.ssd_root, eid, s_env.config_dir)
    assert data.plan["persona"] == third["persona"]


def test_a_broken_persona_ledger_is_refused(s_env):
    (s_env.config_dir / "personas.yaml").write_text(
        "personas:\n  - id: P01\n    name: 森\n", "utf-8"
    )
    with pytest.raises(PlanError, match="例え話の人物の台帳に問題がある"):
        make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)


def test_dry_run_shows_the_persona_without_age(s_env, monkeypatch):
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    line = next(x for x in r.output.splitlines() if x.startswith("  例え話の人物："))
    assert line == "  例え話の人物：" + persona_line(load_personas(s_env.config_dir)[0])
    assert "二十代" not in r.output
    # 章の行のあと、回の 4 行（問い → … → この場面が見せること）の前
    assert r.output.index("  ch8 ending（") < r.output.index("  例え話の人物：")
    assert r.output.index("  例え話の人物：") < r.output.index("  問い：")


# --- 入り方と数字の章の順（2026-12-20 オーナー 質問2） -------------------------------------------


def test_first_s_plan_keeps_the_current_layout_and_order(s_env):
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert plan["layout"] == {"opening": "numbers", "order": "past_first"}
    assert plan["schema_version"] == "1.6"  # 企画の版は上げない
    assert [c["role"] for c in plan["chapters"]] == ROLES
    assert plan["chapters"][1]["chapter_id"] == "ch1"


def test_next_s_plan_reads_now_first_and_numbers_the_chapters_in_that_order(s_env):
    p = make_planner(s_env, cfg=S_CFG)
    first = p.plan("S", worry_id="W0007", now=NOW)
    p.save(first, now=NOW)
    second = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert second["layout"] == {"opening": "scene", "order": "now_first"}
    roles = [c["role"] for c in second["chapters"]]
    assert roles[:3] == ["opening", "stats_now", "stats_past"]
    assert [c["chapter_id"] for c in second["chapters"]] == [f"ch{i}" for i in range(len(roles))]
    assert sorted(roles) == sorted(ROLES)
    p.save(second, now=NOW)
    third = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert third["layout"] == {"opening": "question", "order": "past_first"}
    assert [c["role"] for c in third["chapters"]][1] == "stats_past"


def test_now_first_moves_only_the_two_stats_chapters(s_env, monkeypatch):
    """同じ企画を 2 つの順で組むと、章の中身・秒・recap の target_ids は同じ組で、章の ID だけ違う
    （秒の割り振り spill_seconds は章の役で決まる）。"""
    import koten.plan.planner as planner_mod

    def planned(order):
        lay = {"opening": "numbers", "order": order}
        monkeypatch.setattr(planner_mod, "choose_layout", lambda *a, **k: dict(lay))
        return make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)

    past, now = planned("past_first"), planned("now_first")
    assert past["layout"]["order"] == "past_first" and now["layout"]["order"] == "now_first"

    def by_role(plan):
        return {
            c["role"]: {k: v for k, v in c.items() if k != "chapter_id"} for c in plan["chapters"]
        }

    assert by_role(past) == by_role(now)
    assert sum(c["target_sec"] for c in past["chapters"]) == sum(
        c["target_sec"] for c in now["chapters"]
    )
    ids = {p["role"]: p["chapter_id"] for p in past["chapters"]}
    ids_now = {c["role"]: c["chapter_id"] for c in now["chapters"]}
    assert (ids["stats_past"], ids["stats_now"]) == ("ch1", "ch2")
    assert (ids_now["stats_now"], ids_now["stats_past"]) == ("ch1", "ch2")
    assert {r: i for r, i in ids.items() if r not in ("stats_past", "stats_now")} == {
        r: i for r, i in ids_now.items() if r not in ("stats_past", "stats_now")
    }


def test_a_plan_without_a_question_never_opens_with_the_question(s_env, monkeypatch):
    """回の問いの文が無い企画は、「回の問いから」を選ばない（choose_layout に question=False）。"""
    import koten.plan.planner as planner_mod

    seen = []
    real = planner_mod.choose_layout

    def spy(recent, *, question, saying):
        seen.append(question)
        return real(recent, question=question, saying=saying)

    monkeypatch.setattr(planner_mod, "choose_layout", spy)
    p = make_planner(s_env, cfg=S_CFG)
    assert p.plan("S", worry_id="W0007", now=NOW)["layout"]
    assert seen == [True]  # ふつうの企画は回の問いがある
    real_body = planner_mod.thesis_body
    monkeypatch.setattr(
        planner_mod, "thesis_body", lambda *a: {**real_body(*a), "question_first": ""}
    )
    openings = []
    for _ in range(4):
        plan = p.plan("S", worry_id="W0007", now=NOW, force=True)
        openings.append(plan["layout"]["opening"])
        p.save(plan, now=NOW)
    assert seen[1:] == [False] * 4 and "question" not in openings


def owned_saying(n, person=None, make=ok_saying, **kw):
    """オーナーの印のある名言の行（tests/test_sayings.py の ok に kw を当てる）。人は行ごとに別。"""
    who = person or f"言葉の人{'〇甲乙丙'[n]}"  # about_ja の算用数字は、初出の年だけ
    return make(
        n,
        **{
            "person_ja": who,
            "person_id": "",
            "about_ja": f"{who}の小説『草枕』の、はじめに出てくる言葉だ。",
            "source_ja": f"{who}『草枕』",
            **kw,
        },
    )


def saying_chapters(plan) -> dict[str, str]:
    return {c["role"]: c["saying_id"] for c in plan["chapters"] if "saying_id" in c}


def test_a_quotation_opens_an_answer_chapter_or_the_video(s_env):  # 2026-12-28 オーナー 質問4
    """名言は 1 本に 1 つ。入り方が「名言から」の回は動画の始め、ほかの回は答えの章 1 つの始めに
    置き、その章では昔の人の話を置かない。"""
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-test", targets="t_after", person_ja="先人甲"),
        owned(senjin_id="SJ-other-test", targets="t_other", person_ja="先人乙"),
    )
    p = make_planner(s_env, cfg=S_CFG)
    before = p.plan("S", worry_id="W0007", now=NOW)
    assert saying_chapters(before) == {} and "saying" not in before  # 台帳が無い回は今までと同じ
    a = owned_saying(1, targets=("t_after",), themes=())
    b = owned_saying(2, targets=("t_other",), themes=())
    c = owned_saying(3, targets=("t_after",), themes=())
    write_sayings(s_env.config_dir, [a, b, c])
    first = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert first["layout"]["opening"] == "numbers"
    (role, sid), *more = saying_chapters(first).items()
    assert not more and role in ("coping", "coping_extra")
    row = next(x for x in (a, b, c) if x.saying_id == sid)
    assert first["saying"] == {sid: saying_sha(row)}
    # その章の昔の人の話は外れ、ほかの章の話は残る（企画の senjin の印からも外れる）
    assert chapter_of(first, role)["senjin_id"] is None
    left = {c["senjin_id"] for c in first["chapters"] if c.get("senjin_id")}
    assert len(left) == 1 and set(first["senjin"]) == left
    p.save(first, now=NOW)
    second = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert second["layout"]["opening"] == "saying"
    # はじめの章は、回の問いの的（t_after）に合う、まだ使っていない言葉。答えの章の昔の人は残る
    ((role2, sid2),) = saying_chapters(second).items()
    assert role2 == "opening" and sid2 in {a.saying_id, c.saying_id} - {sid}
    assert len([1 for x in second["chapters"] if x.get("senjin_id")]) == 2
    # 的に合う言葉をどれも使ったばかりの回は、「名言から」を飛ばす
    p.save(second, now=NOW)
    write_sayings(s_env.config_dir, [x for x in (a, c)])
    third = p.plan("S", worry_id="W0007", now=NOW, force=True)
    assert third["layout"]["opening"] not in ("saying", "numbers") and "saying" not in third


def test_quotations_of_the_story_author_and_the_same_person_are_left_out(s_env):
    story = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)["selection"][0]
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-after-test", targets="t_after", person_ja="先人甲"),
    )
    both = {"targets": ("t_after", "t_other"), "themes": ()}
    write_sayings(
        s_env.config_dir,
        [
            owned_saying(1, "先人甲", **both),  # 同じ回の昔の人
            owned_saying(2, story["authors"][0], **both),  # 物語の作者
            owned_saying(3, make=saying_row, **both),  # オーナーの印が無い
        ],
    )
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW, force=True)
    assert plan["selection"][0]["authors"] == story["authors"]
    assert saying_chapters(plan) == {}


def test_a_broken_quotation_ledger_is_a_plan_error(s_env):
    write_sayings(s_env.config_dir, [owned_saying(1, text_ja="短い。")])
    with pytest.raises(PlanError, match="名言の台帳に問題がある"):
        make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)


def test_dry_run_shows_the_quotation(s_env, monkeypatch):
    write_sayings(s_env.config_dir, [owned_saying(1, targets=("t_after",), themes=())])
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    words = "「1番目の言葉は、こう続いていた。」（言葉の人甲『草枕』）"
    assert f"  名言：{words}　置く所：気持ちの面の答えの章の始め\n" in r.output
    assert "なし（この章は名言から始めるので、昔の人の話は置かない）" in r.output


def test_broken_layout_in_an_earlier_plan_is_a_plan_error(s_env):
    """前の形式 S の企画の layout が壊れていれば、企画は PlanError で止まる（トレースバックを
    出さない）。"""
    p = make_planner(s_env, cfg=S_CFG)
    first = p.plan("S", worry_id="W0007", now=NOW)
    p.save(first, now=NOW)
    bad = {**first, "layout": {"opening": "story", "order": "past_first"}}
    with p.conn:
        p.conn.execute("UPDATE episodes SET plan_json = ?", (json.dumps(bad, ensure_ascii=False),))
    with pytest.raises(PlanError, match="入り方"):
        p.plan("S", worry_id="W0007", now=NOW, force=True)


def test_dry_run_shows_the_layout(s_env, monkeypatch):
    st = cli_args(s_env.path, monkeypatch)
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    i = next(n for n, x in enumerate(lines) if x.startswith("  例え話の人物："))
    assert lines[i + 1] == "  入り方：数字から／数字の順：昔と比べてから今"
