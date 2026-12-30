"""形式 S の台本の流れ（koten.script.s_run.run_s_script）と、koten script・--show。

企画と鍵は tests/test_placeholders_s.py の planned（ch0 opening・ch1 stats_past・ch2 stats_now・
ch3 study・ch4 coping：t_after・研究 FN-s-why と FN-s-try・先人 SJ-m・ch5 coping_extra：t_other・
ch6 recap・ch7 story・ch8 ending）。計画の見本の鍵（ch2・ROLES）は、この企画の鍵と役の並び。偽の
書き手は役ごとに tests/test_s_checks.py の GOOD の段落を返し（tests/test_s_writer.py の FakeSLLM）、
偽の判定役は番号つきの文のどれにも同じ答え（既定は問題なし）を返す。GOOD の段落は目安の字数より
短いので、どの章も長さの書き直しを使い切り、長さは注になる。
"""

# ruff: noqa: F811
from __future__ import annotations

import csv
import json
import re
import shutil
from collections import Counter

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import REPO_ROOT
from koten.db import connect
from koten.plan.persona import PERSONAS_FILE, load_personas, persona_line
from koten.script.gates import resolver_for
from koten.script.run import ScriptStateError, run_script, schema_errors
from koten.script.s_judge import PROBLEMS, SJudge
from koten.script.s_run import MIN_PLAN_VERSION, render_s, run_s_script
from koten.script.s_writer import S_FALLBACK_QUESTION, SWriter
from koten.script.writer import ScriptConfig
from koten.senjin import SENJIN_COLUMNS, SENJIN_FILE
from koten.worries.master import load_blocked_keywords
from tests.s_fixture import S_FINDINGS
from tests.short_fixture import edit_finding
from tests.short_fixture import write_csv as write_rows
from tests.test_placeholders_s import (  # noqa: F401
    FINDING_SHORT,
    _targets_by_tier,
    load,
    planned,
    s_env,
    write_shorts,
)
from tests.test_plan_s import ROLES
from tests.test_s_checks import BAD, GOOD
from tests.test_s_writer import FakeSLLM
from tests.test_senjin import write_senjin

PROMPTS = REPO_ROOT / "prompts"
CHAPTER = re.compile(r"これから書く章：(ch\d+)（(\w+)）")
BAD_NUMBER = BAD[1][1]  # stats_now：「入社3年目のAさんの、月曜日だ。」（検査の「数字」）


class Writer(FakeSLLM):
    """FakeSLLM に、章ごとの呼んだ数と、役ごとの段落の差し替えを足した偽の書き手。

    over：役 → 段落（"\\n" で分ける）か、呼んだ回数（1 から）を受けて段落を返す関数。
    title・comment：題と問いかけの差し替え。プロンプトが「昔の人の話は無い」と言う章では、先人の
    記号の段落を書かない（書き手のプロンプトに従う）。"""

    def __init__(self, over=None, title=None, comment=None):
        super().__init__()
        self.over = over or {}
        self.title = title
        self.comment = comment
        self.calls: Counter[str] = Counter()

    def complete(self, system, user, schema=None):
        out = json.loads(super().complete(system, user, schema))
        cid, role = CHAPTER.search(user).groups()
        self.calls[cid] += 1
        if role in self.over:
            text = self.over[role]
            text = text(self.calls[cid]) if callable(text) else text
            out["paragraphs"] = [p for p in text.split("\n") if p.strip()]
        if "昔の人の話は無い" in user:
            out["paragraphs"] = [p for p in out["paragraphs"] if "{{senjin" not in p]
        if self.title is not None and role == "opening":
            out["episode_title"] = self.title
        if self.comment is not None and role == "ending":
            out["comment_prompt"] = self.comment
        return json.dumps(out, ensure_ascii=False)

    def calls_for(self, cid):
        return self.calls[cid]

    def prompts_for(self, cid):
        return [p for p in self.prompts if CHAPTER.search(p).group(1) == cid]


class Judge:
    """番号つきの文のどれにも problems を返す偽の判定役（既定は問題なし）。"""

    name = "fake-s-judge"

    def __init__(self, problems=()):
        self.problems = list(problems)
        self.prompts: list[str] = []

    def complete(self, system, user, schema=None):
        self.prompts.append(user)
        user = user.split("\n\n番号つきの文のうち「猫：」")[0]  # 猫の注意書きは番号の外
        body = user.split("番号つきの文")[-1]
        ns = [int(n) for n in re.findall(r"^(\d+)\. ", body, flags=re.M)]
        return json.dumps({"sentences": [{"n": n, "problems": self.problems} for n in ns]})


class Counting:
    """呼んだ数だけを数える LLM（呼ばれてはいけない所で使う）。"""

    name = "counting"

    def __init__(self):
        self.calls = 0

    def complete(self, system, user, schema=None):
        self.calls += 1
        return "{}"


class Broken:
    """いつも JSON でない答えを返す書き手。プロンプトは prompts に残す。"""

    name = "broken"

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, system, user, schema=None):
        self.prompts.append(user)
        return "JSON ではない返事"


def run(s_env, eid, writer=None, judge=None, cfg=None, **kw):
    cfg = cfg or ScriptConfig()
    logs: list[str] = []
    r = run_s_script(
        connect(s_env.ssd_root),
        s_env.ssd_root,
        s_env.config_dir,
        eid,
        SWriter(writer or Writer(), PROMPTS, cfg),
        SJudge(judge or Judge(), PROMPTS, cfg.s_judge_prompt),
        load_blocked_keywords(s_env.config_dir),
        cfg,
        log=logs.append,
        **kw,
    )
    return r, logs


def row_of(s_env, eid):
    return (
        connect(s_env.ssd_root)
        .execute(
            "SELECT state, state_msg, script_json, verification_json FROM episodes "
            "WHERE episode_id = ?",
            (eid,),
        )
        .fetchone()
    )


def state_of(s_env, eid):
    return row_of(s_env, eid)["state"]


def set_plan(s_env, eid, **kw):
    conn = connect(s_env.ssd_root)
    plan = json.loads(
        conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )
    plan.update(kw)
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
            (json.dumps(plan, ensure_ascii=False), eid),
        )


def stale_finding(s_env, fid="FN-s-why"):
    """研究の行（claim_ja）を企画のあとで直す（短い言い方の元の文が変わる）。"""
    claim = next(f["claim_ja"] for f in S_FINDINGS if f["finding_id"] == fid)
    edit_finding(s_env.config_dir, fid, claim_ja=claim + "（企画のあとで直した）")


def drop_series_row(s_env, series_id="s_long"):
    """系列の行を台帳から消す（短い言い方の元の行が無くなる）。"""
    path = s_env.config_dir / "stat_series.csv"
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols, rows = reader.fieldnames, list(reader)
    write_rows(path, cols, [r for r in rows if r["series_id"] != series_id])


def drop_senjin_rows(s_env):
    """先人の台帳を列の行だけにする（SJ-m の元の行が無くなる。台本は先人なしで書く）。"""
    with (s_env.config_dir / SENJIN_FILE).open("w", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=list(SENJIN_COLUMNS)).writeheader()


def sql(s_env, query, *args):
    conn = connect(s_env.ssd_root)
    with conn:
        conn.execute(query, args)


@pytest.fixture
def eid(s_env):
    return planned(s_env)


def test_s_script_reaches_script_done(s_env, eid):
    w, j = Writer(), Judge()
    r, logs = run(s_env, eid, writer=w, judge=j)
    assert r.state == "script_done", r.state_msg
    assert [c["role"] for c in r.script["chapters"]] == ROLES
    assert r.script["schema_version"] == "1.6" and r.script["format"] == "S"
    assert r.script["description"]
    assert all("screen" in c for c in r.script["chapters"])
    assert schema_errors(r.script) == []
    row = row_of(s_env, eid)
    assert row["state"] == "script_done" and json.loads(row["script_json"]) == r.script
    v = json.loads(row["verification_json"])
    assert v["G1"]["ok"] and v["G3"]["ok"] and v["G5"]["ok"]
    assert r.script["verification"]["G1"]["ok"]
    assert {f["finding_id"] for f in v["findings"]["used"]} >= {"FN-s-why", "FN-s-try"}
    # GOOD の段落は短い：長さは書き直させ（1 + retries 回）、直らなくても止めず注にする
    assert w.calls_for("ch0") == 1 + ScriptConfig().retries
    assert "短すぎる" in w.prompts_for("ch0")[1]
    assert any(n.startswith("ch0：短すぎる") for n in v["length_estimate"]["notes"])
    # 判定役には、書き終えた章の語り（記号を差し込んだ文）を渡す
    said = resolver_for(load(s_env, eid)).resolve("{{finding_say:FN-s-study1}}")
    assert said in j.prompts[-1]
    assert r.script["title"] != r.script["worries"][0]["text"]  # 書き手の題を使った
    assert "script_done" in logs[-1]


def test_s_script_stops_on_stale_short(s_env, eid):  # Review Focus 1
    claim = next(f["claim_ja"] for f in S_FINDINGS if f["finding_id"] == "FN-s-why")
    edit_finding(s_env.config_dir, "FN-s-why", claim_ja=claim + "（企画のあとで直した）")
    counting, judge = Counting(), Counting()
    r, logs = run(s_env, eid, writer=counting, judge=judge)
    assert r.state == "error" and "short todo" in r.state_msg
    assert "確かめた短い言い方が足りない：finding:FN-s-why（元の文が変わった）" in r.state_msg
    assert "uv run koten short todo --episode latest" in r.state_msg
    assert counting.calls == 0 and judge.calls == 0
    assert state_of(s_env, eid) == "error" and row_of(s_env, eid)["script_json"] is None
    assert "short todo" in logs[-1]


def test_s_script_refuses_old_plan(s_env, eid):  # Review Focus 2
    set_plan(s_env, eid, schema_version="1.5")
    counting = Counting()
    with pytest.raises(ScriptStateError, match="古い版") as e:
        run(s_env, eid, writer=counting, judge=counting)
    assert str(e.value) == "企画が古い版（1.5）。uv run koten plan --worry W0007 で作り直す"
    assert state_of(s_env, eid) == "planned" and counting.calls == 0
    assert MIN_PLAN_VERSION == "1.6"


def test_s_script_refuses_missing_other_format_and_done(s_env, eid):
    with pytest.raises(ScriptStateError, match="という回はありません"):
        run(s_env, "E20000101-01")
    sql(s_env, "UPDATE episodes SET format = 'A' WHERE episode_id = ?", eid)
    with pytest.raises(ScriptStateError, match="形式 S"):
        run(s_env, eid)
    sql(s_env, "UPDATE episodes SET format = 'S', state = 'script_done' WHERE episode_id = ?", eid)
    with pytest.raises(ScriptStateError, match="--force"):
        run(s_env, eid)
    assert state_of(s_env, eid) == "script_done"
    r, _ = run(s_env, eid, force=True)
    assert r.state == "script_done"


def test_run_script_sends_s_to_run_s_script(s_env, eid):
    from koten.script import gates
    from koten.script.writer import ScriptWriter

    with pytest.raises(ScriptStateError, match="^形式 S は run_s_script で作る$"):
        run_script(
            connect(s_env.ssd_root),
            s_env.ssd_root,
            eid,
            ScriptWriter(Counting(), PROMPTS, ScriptConfig()),
            gates.FaithfulnessJudge(Counting(), PROMPTS),
            {},
            ScriptConfig(),
        )


def test_s_script_retries_then_errors(s_env, eid):  # 書き手がいつも「入社3年目」を書く
    w = Writer(over={"stats_now": BAD_NUMBER})
    r, _ = run(s_env, eid, writer=w, cfg=ScriptConfig(retries=1))
    assert r.state == "error" and "数字" in r.state_msg
    assert r.state_msg.startswith("ch2（stats_now）：")
    assert w.calls_for("ch2") == 2 and w.calls_for("ch3") == 0  # 残りの章は書かせない
    assert "入社3年目" in w.prompts_for("ch2")[1]  # 前の問題を次の回に渡す
    row = row_of(s_env, eid)
    assert row["state"] == "error" and row["script_json"] is None  # 途中の台本は残さない
    v = json.loads(row["verification_json"])
    assert not v["G1"]["ok"] and v["G1"]["issues"][0].startswith("ch2（stats_now）：検査：数字")
    assert v["G3"]["ok"]


def test_judge_problem_blocks(s_env, eid):  # 判定役がいつも adds_action
    w = Writer()
    r, _ = run(s_env, eid, writer=w, judge=Judge(["adds_action"]), cfg=ScriptConfig(retries=1))
    assert r.state == "error" and r.state_msg.startswith("ch0（opening）：判定：")
    assert PROBLEMS["adds_action"] in r.state_msg
    assert w.calls_for("ch0") == 2 and w.calls_for("ch1") == 0
    assert PROBLEMS["adds_action"] in w.prompts_for("ch0")[1]
    v = json.loads(row_of(s_env, eid)["verification_json"])
    assert v["G1"]["ok"] and not v["G3"]["ok"]
    assert v["G3"]["issues"][0].startswith("ch0（opening）：判定：")


def test_scene_mismatch_triggers_a_rewrite(s_env, eid):  # 判定役がいつも scene_mismatch
    """例え話の場面の食い違い（オーナーの見直し④）も、ほかの判定役の問題と同じに書き直させ、
    直らなければ回を止める。"""
    w = Writer()
    r, _ = run(s_env, eid, writer=w, judge=Judge(["scene_mismatch"]), cfg=ScriptConfig(retries=1))
    assert r.state == "error" and PROBLEMS["scene_mismatch"] in r.state_msg
    assert w.calls_for("ch0") == 2 and w.calls_for("ch1") == 0
    assert PROBLEMS["scene_mismatch"] in w.prompts_for("ch0")[1]
    v = json.loads(row_of(s_env, eid)["verification_json"])
    assert v["G1"]["ok"] and not v["G3"]["ok"]


def test_unreadable_writer_output_errors(s_env, eid):
    b = Broken()
    r, _ = run(s_env, eid, writer=b, cfg=ScriptConfig(retries=1))
    assert r.state == "error"
    assert r.state_msg == "ch0（opening）：書き手の答えを読めなかった"
    assert len(b.prompts) == 6  # 1 回の書かせ方で 3 度まで読み直し、それを 2 回
    # 書き直しの指示は、答えを読めなかったことだけ（要る記号が無いなどの話ではない）
    assert b.prompts[3].endswith("前回の語りの問題（必ず直す）：\n- 書き手の答えを読めなかった")


def test_rewrite_keeps_the_version_that_passed(s_env, eid):
    """長さだけで書き直した版が検査に止められたら、検査を通った前の版に戻す（悪くしない）。"""
    from tests.test_s_checks import GOOD

    w = Writer(over={"stats_now": lambda n: GOOD["stats_now"] if n == 1 else BAD_NUMBER})
    r, _ = run(s_env, eid, writer=w, cfg=ScriptConfig(retries=1))
    assert r.state == "script_done", r.state_msg
    ch2 = next(c for c in r.script["chapters"] if c["chapter_id"] == "ch2")
    assert not any("入社3年目" in s["text"] for s in ch2["segments"])
    assert w.calls_for("ch2") == 2


@pytest.mark.parametrize(
    "query,args,word",
    [
        ("UPDATE findings SET usable = 0 WHERE finding_id = ?", ("FN-s-why",), "FN-s-why"),
        ("UPDATE stat_series SET status = '保留' WHERE series_id = ?", ("s_long",), "s_long@"),
    ],
)
def test_unusable_stat_or_finding_stops_before_the_ai(s_env, eid, query, args, word):
    sql(s_env, query, *args)
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and word in r.state_msg and "uv run koten plan" in r.state_msg
    assert counting.calls == 0


def test_changed_text_does_not_stop(s_env, eid):
    sql(s_env, "UPDATE findings SET text_sha = 'old' WHERE finding_id = ?", "FN-s-why")
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    assert r.review_required  # 文が変わっただけの注は、人の確かめ（G6）に回す
    assert any("FN-s-why" in x for x in r.verification["G6"]["reasons"])


@pytest.mark.parametrize("kind", ["unchecked", "missing"])
def test_senjin_issue_is_a_note(s_env, eid, kind):  # Ruling R17
    if kind == "unchecked":
        write_senjin(s_env.config_dir, {"senjin_id": "SJ-m", "targets": "t_after"})
    else:
        with (s_env.config_dir / SENJIN_FILE).open("w", encoding="utf-8", newline="") as f:
            csv.DictWriter(f, fieldnames=list(SENJIN_COLUMNS)).writeheader()
        # 台帳に無い先人の短い言い方は確かめ直しに出るが、台本で使わないので止めない
        assert "senjin:SJ-m" in {m["short_id"] for m in load(s_env, eid).short_missing}
    w = Writer()
    r, logs = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    assert r.verification["senjin"]["issues"]
    assert any("先人" in x for x in logs)
    assert any("uv run koten senjin list で確かめるか、企画を作り直す" in x for x in logs)
    texts = [s["text"] for c in r.script["chapters"] for s in c["segments"]]
    assert not any("{{senjin" in t for t in texts)  # その章は先人なしで書く


def test_ledger_error_is_saved(s_env, eid):
    (s_env.config_dir / SENJIN_FILE).write_text("senjin_id,nothing\nSJ-m,x\n", "utf-8")
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and SENJIN_FILE in r.state_msg and counting.calls == 0
    assert state_of(s_env, eid) == "error"


def test_bad_title_and_question_fall_back(s_env, eid):
    w = Writer(title="仕事が3倍に増えた理由", comment="あなたの年収はいくらだろうか")
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    assert r.script["title"] == r.script["worries"][0]["text"]
    assert r.script["comment_prompt"] == S_FALLBACK_QUESTION
    notes = r.verification["viewing"]["issues"]
    assert any(n.startswith("仮のタイトルにした") for n in notes)
    assert any(n.startswith("問いかけを決まった問いにした") for n in notes)


class BothLLM:
    """CLI の試し：書き手のプロンプトには Writer、判定役のプロンプトには Judge が答える。"""

    name = "fake-both"

    def __init__(self):
        self.writer = Writer()
        self.judge = Judge()

    def complete(self, system, user, schema=None):
        who = self.writer if CHAPTER.search(user) else self.judge
        return who.complete(system, user, schema)


def test_cli_script_and_show(s_env, eid, monkeypatch):
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: BothLLM())
    st = ["--settings", str(s_env.path)]
    r = CliRunner().invoke(app, ["script", "--episode", "latest", *st])
    assert r.exit_code == 0, r.output
    assert "script_done" in r.output and "台本を見る：" in r.output
    out = CliRunner().invoke(app, ["script", "--episode", "latest", "--show", *st]).output
    assert "画面：" in out and "説明欄：" in out
    assert out.index("この回の筋") < out.index("## ch0") < out.index("## ch8")
    assert out.index("## ch8") < out.index("説明欄：")
    # この回の筋：確かめのページの「この回の筋」のカードと同じ行（thesis_card）・同じ並び
    from koten.findings import strength_label
    from koten.story.thesis import thesis_card

    data = load(s_env, eid)
    strengths = {fid: strength_label(f) for fid, f in data.findings.items()}
    card = thesis_card(data.plan, strengths)
    head = out[out.index("この回の筋：") : out.index("## ch0")]
    shown = [x for x in head.splitlines()[1:] if x.startswith("  ")]
    assert shown == [f"  {label}：{text}" for label, text in card.lines]
    assert shown[0].startswith("  問い") and shown[-1].startswith("  この場面が見せること：")
    assert any(x.startswith("  答え") for x in shown) and any("試した研究" in x for x in shown)
    assert FINDING_SHORT["FN-s-why"]["say_ja"] in out  # 語りは記号を差し込んだ文
    assert f"画面：調べた人：{FINDING_SHORT['FN-s-why']['pop_point_ja']}" in out
    assert "{{" not in out


def test_cli_stale_short_prints_the_line_and_command(s_env, eid, monkeypatch):  # Review Focus 1
    counting = Counting()
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: counting)
    st = ["--settings", str(s_env.path)]
    claim = next(f["claim_ja"] for f in S_FINDINGS if f["finding_id"] == "FN-s-why")
    edit_finding(s_env.config_dir, "FN-s-why", claim_ja=claim + "（企画のあとで直した）")
    r = CliRunner().invoke(app, ["script", "--episode", "latest", *st])
    assert r.exit_code == 1
    assert "確かめた短い言い方が足りない：finding:FN-s-why（元の文が変わった）" in r.output
    assert "uv run koten short todo --episode latest" in r.output
    assert counting.calls == 0


# --- 修正 1 回目：元の行が台帳に無い短い言い方・使わない先人の行・止める文の日本語 ---------------


def test_no_base_stops_with_the_replan_hint(s_env, eid):
    drop_series_row(s_env)
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and counting.calls == 0
    assert r.state_msg == (
        "短い言い方の元の行が台帳に無い：series:s_long（git pull で最新にするか、行を消したなら "
        "uv run koten plan --worry W0007 で作り直す）"
    )
    assert "short todo" not in r.state_msg  # short todo は元の行の無い行を扱えない


def test_every_stop_before_the_ai_is_reported_at_once(s_env, eid):
    drop_series_row(s_env)
    stale_finding(s_env)
    sql(s_env, "UPDATE findings SET usable = 0 WHERE finding_id = ?", "FN-s-try")
    r, _ = run(s_env, eid, writer=Counting(), judge=Counting())
    parts = r.state_msg.split("；")
    assert [p.split("：")[0] for p in parts] == [
        "企画の記号が使えなくなった",
        "短い言い方の元の行が台帳に無い",
        "確かめた短い言い方が足りない",
    ]
    assert "FN-s-try" in parts[0] and "uv run koten plan --worry W0007" in parts[0]
    assert parts[2] == (
        "確かめた短い言い方が足りない：finding:FN-s-why（元の文が変わった）"
        "（uv run koten short todo --episode latest）"
    )
    v = json.loads(row_of(s_env, eid)["verification_json"])
    assert v["G1"]["issues"] == parts


def test_missing_short_line_label(s_env):
    eid = planned(s_env, skip=("finding:FN-s-why",))
    r, _ = run(s_env, eid, writer=Counting(), judge=Counting())
    assert "missing" not in r.state_msg  # 状態は日本語で言う
    assert "確かめた短い言い方が足りない：finding:FN-s-why（まだ無い）" in r.state_msg


def test_unused_senjin_no_base_is_not_in_the_stop_show_or_todo(s_env, eid, monkeypatch, tmp_path):
    """先人の台帳から消えた行（台本は先人なしで書く。R17）の短い言い方は、止める文・--show・
    short todo のどれにも出さない（short todo が元の行の無い行で止まらない）。"""
    run(s_env, eid)
    drop_senjin_rows(s_env)
    stale_finding(s_env)
    assert "senjin:SJ-m" in {m["short_id"] for m in load(s_env, eid).short_missing}
    st = ["--settings", str(s_env.path)]
    out = CliRunner().invoke(app, ["script", "--episode", eid, "--show", *st]).output
    assert "※確かめた短い言い方が足りない：finding:FN-s-why（元の文が変わった）" in out
    notes = [x for x in out.splitlines() if x.startswith("※")]
    assert not any("senjin:SJ-m" in x for x in notes)  # 台本の中の記号は、解けないので記号のまま
    r, _ = run(s_env, eid, writer=Counting(), judge=Counting(), force=True)
    assert r.state == "error" and "finding:FN-s-why" in r.state_msg
    assert "senjin:SJ-m" not in r.state_msg and "元の行が台帳に無い" not in r.state_msg
    dest = tmp_path / "short.json"
    todo = CliRunner().invoke(app, ["short", "todo", "--episode", eid, "--out", str(dest), *st])
    assert todo.exit_code == 0, todo.output
    assert needed_short(dest) == ["finding:FN-s-why"]


# --- 最後の見直しの直し（I2・M6・M9） --------------------------------------------------------


@pytest.mark.parametrize(
    "title,word",
    [
        ("週60時間でも仕事が終わらないのはなぜか", "数字"),
        ("仕事が終わらない夜が楽になる考え方", "効き目"),
        ("半数が持ち帰る仕事の悩み", "半数"),
    ],
)
def test_title_with_digits_numbers_or_effects_falls_back(s_env, eid, title, word):
    """AI の題も、章の見出しと同じ決まり（数字・数の言い方・効き目を入れない）で見る。"""
    r, _ = run(s_env, eid, writer=Writer(title=title))
    assert r.state == "script_done", r.state_msg
    assert r.script["title"] == r.script["worries"][0]["text"]
    note = next(n for n in r.verification["viewing"]["issues"] if n.startswith("仮のタイトル"))
    assert word in note and "タイトル" in note


@pytest.mark.parametrize(
    "comment,word",
    [
        ("この3つのうち、明日試したいものはあるだろうか", "数字"),
        ("どれを試せば、夜が楽になるだろうか", "効き目"),
        ("同じ悩みの人の大半は、何を試すだろうか", "大半"),
    ],
)
def test_comment_with_digits_numbers_or_effects_falls_back(s_env, eid, comment, word):
    r, _ = run(s_env, eid, writer=Writer(comment=comment))
    assert r.state == "script_done", r.state_msg
    assert r.script["comment_prompt"] == S_FALLBACK_QUESTION
    note = next(n for n in r.verification["viewing"]["issues"] if n.startswith("問いかけを"))
    assert word in note and "問いかけ" in note


# --- 最後の見直しの直し（I4）：sources todo と e-Stat のクレジットが S の統計を見る -------------


def test_unchecked_parts_list_the_ai_checked_s_series_and_findings(s_env, eid):
    """S の語りは統計を stat_name・stat_value・stat_year・stat_move の記号で読む（{{stat:}} は
    無い）。koten sources todo（unchecked_parts）は、それでも AI が確かめた系列と研究を出す。"""
    from koten.media.produce import load_episode, unchecked_parts

    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    sql(s_env, "UPDATE findings SET status = 'ai' WHERE finding_id = ?", "FN-s-why")
    parts = unchecked_parts(load_episode(connect(s_env.ssd_root), s_env.ssd_root, eid))
    assert set(parts["series"]) == {"s_leave", "s_stress", "s_week", "s_over"}  # s_long はオーナー
    assert parts["keys"]["s_leave"][0] == "s_leave@2015~2025"
    assert "s_leave@2015" in parts["keys"]["s_leave"]
    assert parts["findings"] == ["FN-s-why"]


def test_estat_credit_check_sees_s_stats(s_env, eid, tmp_path):
    from koten.media.produce import estat_credit_blocker, load_episode
    from koten.stats.estat import ESTAT_API_CREDIT

    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    ep = load_episode(connect(s_env.ssd_root), s_env.ssd_root, eid)
    ep.data.stats["s_long@2025"]["uses_api"] = True  # API で取った系列とする
    desc = tmp_path / "description.txt"
    desc.write_text("説明欄\n", "utf-8")
    assert estat_credit_blocker(ep, desc) and "e-Stat" in estat_credit_blocker(ep, desc)
    desc.write_text(f"説明欄\n{ESTAT_API_CREDIT}\n", "utf-8")
    assert estat_credit_blocker(ep, desc) is None


def test_changed_target_does_not_stop_but_needs_review(s_env, eid):  # M5
    from tests.s_fixture import T_AFTER, T_LONELY, T_OTHER, write_targets

    edited = {**T_AFTER, "answer": T_AFTER["answer"] + "（直した）"}
    write_targets(s_env.config_dir, [edited, T_OTHER, T_LONELY], owner=["t_after"])
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    assert r.review_required
    assert (
        "的 t_after：企画のあとで的の文が変わった（企画のときの文を使う）"
        in (r.verification["G6"]["reasons"])
    )
    st = ["--settings", str(s_env.path)]
    out = CliRunner().invoke(app, ["script", "--episode", "latest", "--show", *st]).output
    assert "※的 t_after：企画のあとで的の文が変わった" in out


def test_cli_review_hint_for_s_points_to_show(s_env, eid, monkeypatch):  # M9
    """形式 S は、人の確認はまず --show で台本を読み、確かめが済んだら produce で作るように言う。"""
    sql(s_env, "UPDATE findings SET text_sha = 'old' WHERE finding_id = ?", "FN-s-why")
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: BothLLM())
    st = ["--settings", str(s_env.path)]
    r = CliRunner().invoke(app, ["script", "--episode", "latest", *st])
    assert r.exit_code == 0, r.output
    assert "確認画面で見る" not in r.output
    assert "人の確認が要ります（uv run koten script --episode latest --show で台本を読む。" in (
        r.output
    )
    assert "確かめが済んだら uv run koten produce --episode latest で" in r.output


def test_short_todo_skips_senjin_rows_the_owner_has_not_checked(s_env, tmp_path):  # M8
    """台本は、オーナーが確かめていない先人の行を読まない（R5・R17）。short todo もその行の短い
    言い方を出さず、外したことを 1 行で言う。"""
    eid = planned(s_env, skip=("senjin:SJ-m", "finding:FN-s-why"))
    st = ["--settings", str(s_env.path)]
    dest = tmp_path / "short.json"
    # オーナーが確かめた先人の行（planned の SJ-m）は、今までどおり確かめに出す
    r = CliRunner().invoke(app, ["short", "todo", "--episode", eid, "--out", str(dest), *st])
    assert r.exit_code == 0, r.output
    assert set(needed_short(dest)) == {"finding:FN-s-why", "senjin:SJ-m"}
    assert "外しました" not in r.output
    write_senjin(s_env.config_dir, {"senjin_id": "SJ-m", "targets": "t_after"})  # 印の無い行
    assert "senjin:SJ-m" in {m["short_id"] for m in load(s_env, eid).short_missing}
    r = CliRunner().invoke(app, ["short", "todo", "--episode", eid, "--out", str(dest), *st])
    assert r.exit_code == 0, r.output
    assert needed_short(dest) == ["finding:FN-s-why"]
    assert (
        "先人の行 SJ-m は、オーナーがまだ確かめていないので外しました"
        "（台本でも読みません。確かめるなら uv run koten senjin list）"
    ) in r.output
    # その行だけが足りないとき、台本に要る行は残らない（外したことは言う。残りは、無くてもよい行）
    write_shorts(s_env.config_dir, skip=("senjin:SJ-m",))
    r = CliRunner().invoke(app, ["short", "todo", "--episode", eid, "--out", str(dest), *st])
    assert r.exit_code == 0, r.output
    assert "先人の行 SJ-m は、オーナーがまだ確かめていないので外しました" in r.output
    assert needed_short(dest) == [] and "無くても台本は書けるが" in r.output


# --- 最後の見直しの直し（M6）：仕事面＋気持ちの面＋3 つ目の対処法の回を、本当の企画で ------

COPING = ("coping_work", "coping", "coping_extra")
PROPOSAL_FORMS = {  # 対処法の章ごとに、押しつけない言い方を変える
    "coping_work": "これは私の考えだが、{{{{proposal:{t}}}}}のがいいのではないだろうか。",
    "coping": "私なら、{{{{proposal:{t}}}}}ようにしてみたい。",
    "coping_extra": "{{{{proposal:{t}}}}}のは、どうだろうか。",
}


def say(fid):
    return f"{{{{finding_src:{fid}}}}}の研究によると、{{{{finding_say:{fid}}}}}"


def needed_short(dest):
    """short todo が書き出した行のうち、台本に要る行（無くてもよい、研究の調べ方の一文は除く）。"""
    from koten.shortlines import OPTIONAL_KINDS

    ids = [x["short_id"] for x in json.loads(dest.read_text("utf-8"))["short"]]
    return [i for i in ids if i.split(":", 1)[0] not in OPTIONAL_KINDS]


def plan_paragraphs(ch, prompt, main, plan):
    """企画の章（鍵）から、その章の要る記号をそろえた段落（GOOD と同じ形。統計・物語・おわりの章は
    GOOD のまま）。main は回の問いの的（企画の thesis.target_id。答えが一つの回の、まとめの章だけが
    その問いの記号を読む）。"""
    from koten.script.s_marks import COUNT_WORDS
    from tests.test_s_checks import ASKED, GOOD, SIGNPOST

    role = ch["role"]
    answers = [c["chapter_id"] for c in plan["chapters"] if c["role"] in COPING]
    if role in COPING:
        no = COUNT_WORDS[answers.index(ch["chapter_id"]) + 1]
        t, basis = ch["target_id"], ch.get("basis") or {}
        why, tested = basis.get("why"), basis.get("tested")
        rest = [f for f in ch.get("finding_ids") or [] if f not in (why, tested)]
        paras = [f"{{{{question:{t}}}}}。{{{{question2:{t}}}}}。"]
        paras += [say(f) for f in (why, *rest) if f]
        paras.append(f"{no}つ目の答えはこうだ。{{{{answer:{t}}}}}。")
        sid = ch.get("senjin_id")
        if sid and "昔の人の話は無い" not in prompt:
            paras.append(
                f"ここで、{{{{senjin_name:{sid}}}}}の話をしよう。{{{{senjin_who:{sid}}}}}"
                f"{{{{senjin:{sid}}}}}"
            )
        paras += [say(tested)] if tested else []
        return [*paras, PROPOSAL_FORMS[role].format(t=t)]
    if role == "study":
        return [say(f) for f in ch["finding_ids"]]
    if role == "recap":
        first, *more = ch["target_ids"]
        asked = f"この回の問いは、「{{{{question:{main}}}}}。{{{{question2:{main}}}}}」だった。"
        line = (ASKED if more else asked) + f"私の答えはこうだ。{{{{answer:{first}}}}}。"
        return [
            "ここまでを、まとめておく。",
            line + "".join(f"そして、{{{{answer:{x}}}}}。" for x in more),
        ]
    text = GOOD[role]
    if role == "opening":
        text = text.replace(SIGNPOST, SIGNPOST.replace("二つ", f"{COUNT_WORDS[len(answers)]}つ"))
    return [p for p in text.split("\n") if p.strip()]


class PlanWriter:
    """企画の章の鍵から段落を作る偽の書き手（対処法・研究・まとめの章の鍵が s_data と違う企画）。
    見出し・題・問いかけは FakeSLLM と同じ（coping_work は coping の見出し）。"""

    name = "fake-plan-writer"

    def __init__(self, plan):
        self.chapters = {c["chapter_id"]: c for c in plan["chapters"]}
        self.main = plan["thesis"]["target_id"]
        self.plan = plan
        self.calls: Counter[str] = Counter()

    def complete(self, system, user, schema=None):
        from tests.test_s_writer import COMMENT, EPISODE_TITLE, TITLES

        cid, role = CHAPTER.search(user).groups()
        self.calls[cid] += 1
        out = {
            "title": TITLES.get(role, TITLES["coping"]),
            "paragraphs": plan_paragraphs(self.chapters[cid], user, self.main, self.plan),
            "episode_title": EPISODE_TITLE if role == "opening" else "",
            "comment_prompt": COMMENT if role == "ending" else "",
        }
        return json.dumps(out, ensure_ascii=False)


def test_work_mind_and_extra_coping_reach_script_done(s_env):
    """W0007 の形（仕事面の型 work_a ＋ 気持ちの面の型 mind_a ＋ 3 つ目の t_other）の企画を本当の
    企画づくりで作り、台本が script_done になる（M6）。"""
    from koten.shortlines import base_rows
    from tests.s_fixture import T_OTHER
    from tests.short_fixture import write_short
    from tests.test_placeholders_s import SERIES_SAY, WHO, short_row, without_story
    from tests.test_plan import NOW, make_planner
    from tests.test_plan_s import MIND_A, PAIR_FINDINGS, S_CFG, WORK_A, owned, use_pair

    use_pair(s_env, targets=(MIND_A, WORK_A, T_OTHER), owner=("mind_a", "work_a"))
    series = s_env.config_dir.parent.parent / "series" / "config" / "stat_series.csv"
    shutil.copy(series, s_env.config_dir / "stat_series.csv")
    write_senjin(
        s_env.config_dir,
        owned(senjin_id="SJ-w", targets="work_a"),
        owned(senjin_id="SJ-m", targets="mind_a"),
    )
    bases = base_rows(s_env.config_dir)
    rows = [short_row("series", sid, bases, say_ja=text) for sid, text in SERIES_SAY.items()]
    rows += [  # 試した研究（*-try）は FN-s-try、ほかは FN-s-why と同じ行の写し
        short_row(
            "finding",
            f["finding_id"],
            bases,
            **FINDING_SHORT["FN-s-try" if f["finding_id"].endswith("-try") else "FN-s-why"],
        )
        for f in PAIR_FINDINGS
    ]
    rows += [
        short_row(
            "senjin",
            sid,
            bases,
            who_ja=WHO,
            source_url="https://www.gutenberg.org/ebooks/148",
            source_where="第9章",
            evidence="Gutenberg 版 第9章の本文",
        )
        for sid in ("SJ-w", "SJ-m")
    ]
    write_short(s_env.config_dir, rows)
    p = make_planner(s_env, cfg=S_CFG)
    # 物語の行の無い企画（あらすじ・人物の状況は tests/test_script_s_story.py）
    eid = p.save(without_story(p.plan("S", worry_id="W0007", now=NOW)), now=NOW)
    plan = load(s_env, eid).plan
    roles = [c["role"] for c in plan["chapters"]]
    assert [r for r in roles if r in COPING] == list(COPING)
    targets = {c["role"]: c.get("target_id") for c in plan["chapters"]}
    assert (targets["coping_work"], targets["coping"], targets["coping_extra"]) == (
        "work_a",
        "mind_a",
        "t_other",
    )
    assert {c.get("senjin_id") for c in plan["chapters"]} >= {"SJ-w", "SJ-m"}
    w = PlanWriter(plan)
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    assert roles == [
        "opening",
        "stats_past",
        "stats_now",
        "study",
        "coping_work",
        "coping",
        "coping_extra",
        "recap",
        "story",
        "ending",
    ]
    assert [c["role"] for c in r.script["chapters"]] == roles
    assert set(w.calls) == {c["chapter_id"] for c in plan["chapters"]}  # どの章も書かせた
    texts = "\n".join(s["text"] for c in r.script["chapters"] for s in c["segments"])
    for t in ("work_a", "mind_a", "t_other"):
        assert f"{{{{proposal:{t}}}}}" in texts and f"{{{{answer:{t}}}}}" in texts
    # 答えが二つ以上の回では、まとめの章は、はじめの章の問いかけを言う。的の問いは一つの答えにしか
    # かからないので、記号では読まない（答えは三つとも読む）
    assert plan["thesis"]["target_id"] == "mind_a"
    recap = next(c for c in r.script["chapters"] if c["role"] == "recap")
    said = "\n".join(s["text"] for s in recap["segments"])
    assert "{{question:" not in said and "この回の問いは、" in said
    assert all(f"{{{{answer:{t}}}}}" in said for t in ("work_a", "mind_a", "t_other"))
    assert "{{senjin_name:SJ-w}}" in texts and "{{senjin_name:SJ-m}}" in texts
    assert r.verification["G1"]["ok"] and r.verification["G3"]["ok"]


def test_repeated_ending_across_chapters_triggers_a_rewrite(s_env, eid):
    """前の章と同じ言い方で終える文は、次の章の書き直しの指示になり、直せば通る。"""
    bridge = "これは、今の私たちの一日にも重なるところがある。"

    def coping(n):
        return GOOD["coping"] + "\n" + (bridge if n == 1 else "Aさんの机の上にも、似た迷いがある。")

    w = Writer(over={"study": GOOD["study"] + "\n" + bridge, "coping": coping})
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done"
    prompts = w.prompts_for("ch4")
    assert "検査：繰り返し" in prompts[1] and "ch3" in prompts[1]
    assert "検査：繰り返し" not in prompts[-1]


# --- 例え話の人物（2026-12-20 オーナー 質問3） ---------------------------------------------------


def plan_of(s_env, eid):
    conn = connect(s_env.ssd_root)
    row = conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()
    return json.loads(row[0])


def without_persona(s_env, eid):
    """企画から例え話の人物を外す（人物の無い前の企画と同じ形）。"""
    plan = plan_of(s_env, eid)
    plan.pop("persona")
    sql(
        s_env,
        "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
        json.dumps(plan, ensure_ascii=False),
        eid,
    )


def other_s_episode(s_env, eid, new_id, persona, *, state="planned"):
    """eid の企画を写した、新しい形式 S の回（人物は persona）。"""
    plan = {**plan_of(s_env, eid), "episode_id": new_id, "persona": persona}
    sql(
        s_env,
        "INSERT INTO episodes(episode_id, format, theme, worry_ids, state, plan_json, created_at) "
        "VALUES (?, 'S', '[]', '[\"W0007\"]', ?, ?, '2099-12-31 00:00:00')",
        new_id,
        state,
        json.dumps(plan, ensure_ascii=False),
    )


def test_plan_without_persona_gets_one_before_the_ai(s_env, eid):
    """人物の無い前の企画は、AI を呼ぶ前に企画と同じ選び方で選んで企画に書き足す。--force で
    作り直しても同じ人。"""
    without_persona(s_env, eid)
    r, logs = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    persona = plan_of(s_env, eid)["persona"]
    assert persona == load_personas(s_env.config_dir)[0]  # ほかの形式 S の回が無い
    assert logs.count(f"  例え話の人物：{persona_line(persona)}") == 1
    r, logs = run(s_env, eid, force=True)
    assert r.state == "script_done", r.state_msg
    assert plan_of(s_env, eid)["persona"] == persona
    assert not [x for x in logs if "例え話の人物" in x]  # 選び直さない


def test_backfilled_persona_differs_from_other_s_episodes(s_env, eid):
    ledger = load_personas(s_env.config_dir)
    other_s_episode(s_env, eid, "E20991231-01", ledger[0])
    other_s_episode(s_env, eid, "E20991231-02", ledger[1], state="discarded")  # 数えない
    without_persona(s_env, eid)
    stale_finding(s_env)  # AI の前に止まる回でも、人物は先に書き足す
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and "short todo" in r.state_msg and counting.calls == 0
    # 直前（P01・二十代）と年代の違う、使っていない台帳の先頭（取り消した回の P02 は数えない）
    assert plan_of(s_env, eid)["persona"] == ledger[1]


@pytest.mark.parametrize("has_persona", [False, True])
def test_broken_persona_ledger_is_saved_as_an_error(s_env, eid, has_persona):
    """人物を選ぶときも、検査のために台帳の呼び名を読むときも、台帳が読めなければ AI を呼ぶ前に
    止める（ほかの台帳と同じ「台帳を読めない」）。"""
    if not has_persona:
        without_persona(s_env, eid)
    (s_env.config_dir / PERSONAS_FILE).write_text("personas: []\n", "utf-8")
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and counting.calls == 0
    assert r.state_msg.startswith("台帳を読めない：") and PERSONAS_FILE in r.state_msg
    assert ("persona" in plan_of(s_env, eid)) is has_persona


def test_a_writer_using_another_name_is_rewritten(s_env, eid):
    """書き手がほかの呼び名「Bさん」を書くと、検査が止めて書き直させる（止める文にこの回の呼び名）。"""
    name = plan_of(s_env, eid)["persona"]["name"]

    def stats_now(n):
        return GOOD["stats_now"].replace(name, "Bさん") if n == 1 else GOOD["stats_now"]

    w = Writer(over={"stats_now": stats_now})
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    again = w.prompts_for("ch2")[1]
    assert "検査：例え話の人物：ほかの呼び名（「Bさん」）を使わない。" in again
    assert f"この回の例え話の人物は『{name}』" in again
    assert f"いまの数字の章で、例え話の人物を『{name}』の呼び名で出す" in again


# --- 入り方と数字の章の順（2026-12-20 オーナー 質問2） -----------------------------------------


def without_layout(s_env, eid):
    """企画から入り方と順を外す（layout の無い前の企画と同じ形）。"""
    plan = plan_of(s_env, eid)
    plan.pop("layout")
    sql(
        s_env,
        "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
        json.dumps(plan, ensure_ascii=False),
        eid,
    )
    return plan


def test_plan_without_layout_gets_an_opening_and_keeps_its_chapters(s_env, eid):
    """layout の無い前の企画は、章を並べ替えずに入り方だけ選んで（順は past_first）書き足す。
    ほかの形式 S の回が無ければ今までの形。--force で作り直しても選び直さない。"""
    before = without_layout(s_env, eid)
    r, logs = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    plan = plan_of(s_env, eid)
    assert plan["layout"] == {"opening": "numbers", "order": "past_first"}
    assert plan["chapters"] == before["chapters"]  # 章の ID・並び・付けた事実と語釈は同じ
    assert (
        logs.count(
            "  入り方：数字から／数字の順：昔と比べてから今（入り方を選んで企画に書き足した）"
        )
        == 1
    )
    r, logs = run(s_env, eid, force=True)
    assert r.state == "script_done", r.state_msg
    assert plan_of(s_env, eid)["layout"] == plan["layout"]
    assert not [x for x in logs if "入り方を選んで" in x]


def test_backfilled_opening_differs_from_the_last_s_episode(s_env, eid):
    ledger = load_personas(s_env.config_dir)
    other_s_episode(s_env, eid, "E20991231-01", ledger[1])  # 写した企画は今までの形（数字から）
    before = without_layout(s_env, eid)
    stale_finding(s_env)  # AI の前に止まる回でも、入り方は先に書き足す
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and "short todo" in r.state_msg and counting.calls == 0
    plan = plan_of(s_env, eid)
    assert plan["layout"] == {"opening": "scene", "order": "past_first"}
    assert [c["chapter_id"] for c in plan["chapters"]] == [
        c["chapter_id"] for c in before["chapters"]
    ]
    assert [c["role"] for c in plan["chapters"]] == ROLES


def test_broken_layout_is_saved_as_an_error(s_env, eid):
    plan = plan_of(s_env, eid)
    plan["layout"] = {"opening": "story", "order": "past_first"}
    sql(
        s_env,
        "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
        json.dumps(plan, ensure_ascii=False),
        eid,
    )
    counting = Counting()
    r, _ = run(s_env, eid, writer=counting, judge=counting)
    assert r.state == "error" and "入り方と数字の順の形が違う" in r.state_msg
    assert counting.calls == 0


class CatWriter(Writer):
    """どの章にも猫の言葉を 3 つの鍵ぶん返す偽の書き手（置ける鍵だけが使われる）。"""

    def complete(self, system, user, schema=None):
        out = json.loads(super().complete(system, user, schema))
        out["listener"] = {
            "open": "ほかにもいるのかな。",
            "after_stat": "へえ。",
            "after_story": "そっか。",
        }
        return json.dumps(out, ensure_ascii=False)


def _cat_segments(script):
    return [s for ch in script["chapters"] for s in ch["segments"] if s["kind"] == "listener"]


def test_listener_flag_saves_plan_and_places_lines(s_env, eid):
    r, logs = run(s_env, eid, writer=CatWriter(), listener=True)
    assert r.state == "script_done", r.state_msg
    saved = json.loads(
        connect(s_env.ssd_root)
        .execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,))
        .fetchone()[0]
    )
    assert saved["listener"] is True
    assert _cat_segments(r.script)  # 書き手が読む企画にも反映され、猫の段が実際に入る
    assert any("聞き手の猫：入れる" in x for x in logs)
    # 台本はスキーマを通っている（script_done は G の検査を通った印）
    assert all(s["text"] for s in _cat_segments(r.script))


def test_no_listener_flag_keeps_plan(s_env, eid):
    r, logs = run(s_env, eid, writer=CatWriter())
    assert r.state == "script_done", r.state_msg
    assert not _cat_segments(r.script)
    saved = json.loads(
        connect(s_env.ssd_root)
        .execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (eid,))
        .fetchone()[0]
    )
    assert "listener" not in saved
    assert not any("聞き手の猫" in x for x in logs)


def test_listener_false_turns_it_off(s_env, eid):
    set_plan(s_env, eid, listener=True)
    r, logs = run(s_env, eid, writer=CatWriter(), listener=False)
    assert r.state == "script_done", r.state_msg
    assert not _cat_segments(r.script)
    assert any("聞き手の猫：入れない" in x for x in logs)


def test_render_s_shows_cat_lines(s_env, eid):
    r, _ = run(s_env, eid, writer=CatWriter(), listener=True)
    out = render_s(r.script, load(s_env, eid))
    assert "  猫：ほかにもいるのかな。" in out or "  猫：へえ。" in out or "  猫：そっか。" in out


def test_cli_script_passes_listener(s_env, eid, monkeypatch):
    seen = {}

    def fake(*a, **kw):
        seen.update(kw)
        raise ScriptStateError("止める")

    monkeypatch.setattr("koten.script.s_run.run_s_script", fake)
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: BothLLM())
    st = ["--settings", str(s_env.path)]
    CliRunner().invoke(app, ["script", "--episode", "latest", "--listener", *st])
    assert seen["listener"] is True
    CliRunner().invoke(app, ["script", "--episode", "latest", "--no-listener", *st])
    assert seen["listener"] is False
    CliRunner().invoke(app, ["script", "--episode", "latest", *st])
    assert seen["listener"] is None


# --- 例え話の人物の呼び名を替える（2026-12-28 オーナー） --------------------------------


def old_name(s_env, eid):
    """企画の呼び名を、前の台帳の呼び名（森さん）にする。"""
    set_plan(s_env, eid, persona={**plan_of(s_env, eid)["persona"], "name": "森さん"})


def test_rename_persona_changes_only_the_name(s_env, eid):
    from koten.script.s_run import rename_persona

    r, _ = run(s_env, eid)
    old_name(s_env, eid)
    text = json.dumps(r.script, ensure_ascii=False)
    n = text.count("Aさん")
    assert n > 0
    sql(
        s_env,
        "UPDATE episodes SET state = 'rendered', script_json = ? WHERE episode_id = ?",
        text.replace("Aさん", "森さん"),
        eid,
    )
    conn = connect(s_env.ssd_root)
    assert rename_persona(conn, s_env.config_dir, eid) == ("森さん", "Aさん", n)
    row = row_of(s_env, eid)
    assert json.loads(row["script_json"]) == r.script  # 呼び名のほかは変わらない
    assert row["state"] == "script_done"  # 声と動画を作り直せる
    assert plan_of(s_env, eid)["persona"]["name"] == "Aさん"
    assert rename_persona(conn, s_env.config_dir, eid) == ("Aさん", "Aさん", 0)  # 2 度目


@pytest.mark.parametrize("state", ["planned", "error"])
def test_rename_persona_before_the_script(s_env, eid, state):
    from koten.script.s_run import rename_persona

    old_name(s_env, eid)
    sql(s_env, "UPDATE episodes SET state = ? WHERE episode_id = ?", state, eid)
    conn = connect(s_env.ssd_root)
    assert rename_persona(conn, s_env.config_dir, eid) == ("森さん", "Aさん", 0)
    row = row_of(s_env, eid)
    assert row["state"] == state and row["script_json"] is None


@pytest.mark.parametrize("state", ["published", "discarded"])
def test_rename_persona_refuses_closed_episodes(s_env, eid, state):
    from koten.script.s_run import rename_persona

    old_name(s_env, eid)
    sql(s_env, "UPDATE episodes SET state = ? WHERE episode_id = ?", state, eid)
    with pytest.raises(ScriptStateError, match="呼び名は変えられません"):
        rename_persona(connect(s_env.ssd_root), s_env.config_dir, eid)
    assert plan_of(s_env, eid)["persona"]["name"] == "森さん"


def test_rename_persona_command(s_env, eid):
    old_name(s_env, eid)
    args = ["episode", "rename-persona", "--episode", "latest"]
    args += ["--settings", str(s_env.config_dir / "settings.toml")]
    r = CliRunner().invoke(app, args)
    assert r.exit_code == 0 and "「森さん」→「Aさん」（台本の 0 か所を替えた）" in r.output
    r = CliRunner().invoke(app, args)
    assert r.exit_code == 0 and "もう「Aさん」です" in r.output


def test_script_uses_the_name_of_the_ledger(s_env, eid):
    """前の呼び名の企画から台本を書くと、企画の呼び名を台帳に合わせてから書く。"""
    old_name(s_env, eid)
    r, logs = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    assert "  例え話の人物の呼び名：森さん → Aさん" in logs
    assert plan_of(s_env, eid)["persona"]["name"] == "Aさん"
    assert "森さん" not in json.dumps(r.script, ensure_ascii=False)


# --- 注文を付けて、章だけを書き直す（koten script --rewrite。2026-12-30） ------------------------

ORDER = "昔の人の話のあとに、答えとのつながりを一言足す"


def texts_of(script):
    """章の ID → 語りと猫の文（記号のまま）。"""
    return {c["chapter_id"]: [s["text"] for s in c["segments"]] for c in script["chapters"]}


def test_rewrite_writes_only_the_ordered_chapters(s_env, eid):
    first, _ = run(s_env, eid, writer=CatWriter(), listener=True)
    assert first.state == "script_done", first.state_msg
    new = "私は、紙に一行だけ書く夜があってもいいと思う。"
    w, j = CatWriter(over={"coping": GOOD["coping"] + "\n" + new}), Judge()
    r, logs = run(s_env, eid, writer=w, judge=j, rewrite={"ch4": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert set(w.calls) == {"ch4"}  # 注文の無い章は、AI を呼ばずに今の語りのまま
    assert all("（coping）" in p for p in j.prompts)  # 残した章は、判定役にも通さない
    before, after = texts_of(first.script), texts_of(r.script)
    assert [c for c in before if before[c] != after[c]] == ["ch4"] and new in after["ch4"]
    for key in ("title", "comment_prompt", "worries", "theme"):
        assert r.script[key] == first.script[key]
    assert all(c["screen"] for c in r.script["chapters"] if c["role"] in ("stats_now", "study"))
    assert schema_errors(r.script) == []
    assert any("ch2：今の語りのまま" in x for x in logs)
    # 書き手に見せるもの：この章の今の語り（記号のまま。猫の言葉も）→ 注文 → あとの章の語り
    p = w.prompts_for("ch4")[0]
    parts = [
        "この章の、いまの語り",
        "猫の言葉（open）：ほかにもいるのかな。",  # 猫は、置かれた所（提案の段落の前）に見せる
        "{{proposal:t_after}}",
        "直してほしい所",
        ORDER,
        "この章のあとの章の語り",
        "■ ch7（story）",
    ]
    at = [p.index(x, p.index(parts[0])) for x in parts]
    assert at == sorted(at)
    assert "■ ch3（study）" in p[: p.index("この章の、いまの語り")]  # 前の章は、いつもの所
    assert "■ ch4（" not in p  # 自分の章を、前の章・あとの章として見せない


def test_rewrite_needs_a_script_and_known_chapters(s_env, eid):
    w = Writer()
    with pytest.raises(ScriptStateError, match="台本がまだありません"):
        run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert run(s_env, eid)[0].state == "script_done"
    row = tuple(row_of(s_env, eid))
    for bad, word in (({}, "書き直す章がありません"), ({"ch4": [ORDER], "ch99": ["x"]}, "ch99")):
        with pytest.raises(ScriptStateError, match=word):
            run(s_env, eid, writer=w, rewrite=bad)
    # 企画の章と合わない台本（企画を作り直した など）は、全部を作り直す
    chapters = plan_of(s_env, eid)["chapters"]
    set_plan(s_env, eid, chapters=[c for c in chapters if c["role"] != "coping_extra"])
    with pytest.raises(ScriptStateError, match="章が合いません.*--force"):
        run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert tuple(row_of(s_env, eid)) == row and not w.calls  # 状態も台本も変えない


def test_rewrite_also_fixes_a_kept_chapter_that_breaks_the_rules(s_env, eid):
    """今の決まりに合わない章（決まりが増えた・企画が変わった）は、注文が無くても書き直す。"""
    script = run(s_env, eid)[0].script
    seg = next(c for c in script["chapters"] if c["chapter_id"] == "ch2")["segments"][-1]
    seg["text"] = BAD_NUMBER
    text = json.dumps(script, ensure_ascii=False)
    sql(s_env, "UPDATE episodes SET script_json = ? WHERE episode_id = ?", text, eid)
    w = Writer()
    r, logs = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert set(w.calls) == {"ch2", "ch4"}
    assert "入社3年目" not in json.dumps(r.script, ensure_ascii=False)
    first = w.prompts_for("ch2")[0]
    assert "検査：数字" in first.split("前回の語りの問題（必ず直す）")[1]
    assert BAD_NUMBER in first  # 直す所が分かるように、今の語りも見せる
    assert any("ch2" in x and "今の決まりに合わない" in x for x in logs)


def test_rewrite_that_fails_changes_nothing(s_env, eid):
    """書き直しが止まったら、回の状態・台本・記録・事実の使用履歴は、どれも前のまま（前の台本で
    声と動画を作れる。残した章の視聴の注意も、次の書き直しに残る）。"""
    run(s_env, eid)
    sql(s_env, "UPDATE episodes SET state = 'rendered' WHERE episode_id = ?", eid)
    sql(s_env, "INSERT INTO fact_usage VALUES (?, 'ch7', 'FA-x')", eid)
    row = tuple(row_of(s_env, eid))
    w = Writer(over={"coping": BAD_NUMBER})
    r, logs = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]}, cfg=ScriptConfig(retries=1))
    assert r.state == "error" and r.state_msg.startswith("ch4（coping）：")
    assert any("前の台本のまま" in x for x in logs)
    # AI を呼ぶ前の止まり方でも同じ
    stale_finding(s_env)
    w = Writer()
    r, _ = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert r.state == "error" and not w.calls
    assert tuple(row_of(s_env, eid)) == row
    n = connect(s_env.ssd_root).execute("SELECT COUNT(*) FROM fact_usage").fetchone()[0]
    assert n == 1


def test_rewrite_still_stops_the_episode_for_safety_and_license(s_env, eid, monkeypatch):
    """安全・ライセンスの止めは、章だけの書き直しでも回を止める（前の台本のまま先へ進めない）。"""
    run(s_env, eid)
    script = row_of(s_env, eid)["script_json"]
    bad = {"ok": False, "issues": ["使えない一節がある"]}
    monkeypatch.setattr("koten.script.gates.g2_license", lambda data: bad)
    w = Writer()
    r, _ = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert r.state == "error" and not w.calls
    row = row_of(s_env, eid)
    assert row["state"] == "error" and "使えない一節" in row["state_msg"]
    assert row["script_json"] == script  # 台本は消さない


def test_a_chapter_that_cannot_be_rewritten_stays_and_the_others_go_on(s_env, eid):
    """注文どおりに書けない章が 1 つあっても、ほかの章の書き直しは捨てない（その章は前の語りの
    まま残し、視聴の注意に出す）。前の語りが今の決まりに合わないときは、止まる。"""
    first = run(s_env, eid)[0].script
    new = "私は、紙に一行だけ書く夜があってもいいと思う。"
    over = {"coping": BAD_NUMBER, "coping_extra": GOOD["coping_extra"] + "\n" + new}
    w = Writer(over=over)
    orders = {"ch4": [ORDER], "ch5": [ORDER]}
    r, logs = run(s_env, eid, writer=w, rewrite=orders, cfg=ScriptConfig(retries=1))
    assert r.state == "script_done", r.state_msg
    before, after = texts_of(first), texts_of(r.script)
    assert [c for c in before if before[c] != after[c]] == ["ch5"] and new in after["ch5"]
    assert any(x.startswith("ch4 は注文どおりに") for x in r.verification["viewing"]["issues"])
    assert list(r.verification["rewrite"]["failed"]) == ["ch4"]
    assert "ch4" in r.verification["rewrite"]["kept"]
    assert any("ch4：注文どおりに書き直せなかった" in x for x in logs)

    script = json.loads(row_of(s_env, eid)["script_json"])
    ch4 = next(c for c in script["chapters"] if c["chapter_id"] == "ch4")
    ch4["segments"][-1]["text"] = BAD_NUMBER
    text = json.dumps(script, ensure_ascii=False)
    sql(s_env, "UPDATE episodes SET script_json = ? WHERE episode_id = ?", text, eid)
    w = Writer(over=over)
    r, _ = run(s_env, eid, writer=w, rewrite=orders, cfg=ScriptConfig(retries=1))
    assert r.state == "error" and r.state_msg.startswith("ch4（coping）：")
    # 今の語りの、決まりに合わない所も、注文といっしょに書き手に伝える
    assert "検査：数字" in w.prompts_for("ch4")[0].split("前回の語りの問題（必ず直す）")[1]


def test_rewrite_keeps_the_owners_own_words(s_env, eid):
    """入れてある人の一言（オーナーの声）は、章だけを書き直しても残る。"""
    from koten.media.produce import load_episode
    from koten.review.actions import set_human_take

    run(s_env, eid)
    conn = connect(s_env.ssd_root)
    take = set_human_take(conn, eid, audio_path="voice/human_take.wav", text="私もそうだった。")
    r, _ = run(s_env, eid, rewrite={"ch4": [ORDER]})
    assert r.state == "script_done", r.state_msg
    ep = load_episode(conn, s_env.ssd_root, eid, config_dir=s_env.config_dir)
    assert ep.script["human_take"] == take


def test_kept_chapter_that_quotes_a_rewritten_one_is_rewritten(s_env, eid, monkeypatch):
    """はじめの章の問いが変わったら、その問いを「」で引いていた章も書き直す。"""
    monkeypatch.setattr("koten.script.s_run.chapter_length_issue", lambda *a, **kw: None)
    ask = "量が多すぎて終わらない日に、私たちには何ができるのか"
    assert f"「{ask}」" in GOOD["recap"]
    old = GOOD["opening"].replace("私の答えを二つ", f"{ask}。私の答えを二つ")
    first, _ = run(s_env, eid, writer=Writer(over={"opening": old}))
    assert first.state == "script_done", first.state_msg
    # 同じ問いのままなら、まとめの章には触らない
    w = Writer(over={"opening": old})
    assert run(s_env, eid, writer=w, rewrite={"ch0": [ORDER]})[0].state == "script_done"
    assert set(w.calls) == {"ch0"}
    # 書き直したまとめの章が、消えた問いをまた引いていたら、もう一度直させる
    new = GOOD["recap"].replace(f"「{ask}」", "終わらない仕事をどうするか")
    w = Writer(over={"recap": lambda n: GOOD["recap"] if n == 1 else new})
    r, _ = run(s_env, eid, writer=w, rewrite={"ch0": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert w.calls == {"ch0": 1, "ch6": 2}
    assert all(f"「{ask}」と引いているが" in p for p in w.prompts_for("ch6"))
    assert ask not in "".join(texts_of(r.script)["ch6"])


def test_a_lost_quotation_that_stays_is_reported(s_env, eid, monkeypatch):
    """前の章から消えた問いを、何度書き直しても引いたままなら、視聴の注意で知らせる。その章を
    あとで残しても、注意は消えない。"""
    monkeypatch.setattr("koten.script.s_run.chapter_length_issue", lambda *a, **kw: None)
    ask = "量が多すぎて終わらない日に、私たちには何ができるのか"
    old = GOOD["opening"].replace("私の答えを二つ", f"{ask}。私の答えを二つ")
    assert run(s_env, eid, writer=Writer(over={"opening": old}))[0].state == "script_done"
    w = Writer()  # まとめの章は、いつも消えた問いを引く
    r, _ = run(s_env, eid, writer=w, rewrite={"ch0": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert w.calls == {"ch0": 1, "ch6": ScriptConfig().retries + 1}
    told = [x for x in r.verification["viewing"]["issues"] if ask in x]
    assert [x.startswith("ch6 は") for x in told] == [True]
    r, _ = run(s_env, eid, writer=Writer(), rewrite={"ch4": [ORDER]})
    assert [x for x in r.verification["viewing"]["issues"] if ask in x] == told


def test_rewritten_chapter_does_not_take_a_later_chapters_wording(s_env, eid):
    """あとの、書き直さない章と同じ言い方は、書き直す章のほうで直す（あとの章は残す）。"""
    same = "きれいに片づいた机は、だれのものなのだろうと私は考えている。"
    other = "紙に一行だけ残す夜があってもいいと、私は思う。"
    first, _ = run(
        s_env, eid, writer=Writer(over={"coping_extra": GOOD["coping_extra"] + "\n" + same})
    )
    assert first.state == "script_done", first.state_msg
    w = Writer(over={"coping": lambda n: GOOD["coping"] + "\n" + (same if n == 1 else other)})
    r, _ = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert set(w.calls) == {"ch4"}
    assert other in texts_of(r.script)["ch4"] and same in texts_of(r.script)["ch5"]


def test_dropped_cat_line_is_reported(s_env, eid):
    """猫を外して章を残すと、猫への返事だけが語りに残りうる。視聴の注意で知らせる。"""
    assert run(s_env, eid, writer=CatWriter(), listener=True)[0].state == "script_done"
    w = CatWriter()
    r, _ = run(s_env, eid, writer=w, rewrite={"ch4": [ORDER]}, listener=False)
    assert r.state == "script_done", r.state_msg
    assert not _cat_segments(r.script)
    told = [x for x in r.verification["viewing"]["issues"] if "猫の言葉" in x]
    assert any(x.startswith("ch3 は") for x in told)  # 残した章
    assert not any(x.startswith("ch4 は") for x in told)  # 書き直した章は、猫の無い形で書いた


def test_the_version_with_fewer_problems_wins(s_env, eid, monkeypatch):
    """題のための書き直しで、長さまで悪くなった版を選ばない。"""
    fits = "紙に書いた仕事を、上から順に眺める。"

    def length(ch, *a, **kw):
        told = [s["text"] for s in ch["segments"]]
        return "短すぎる" if ch["role"] == "opening" and fits not in told else None

    monkeypatch.setattr("koten.script.s_run.chapter_length_issue", length)
    w = Writer(
        title="仕事が3倍に増えた理由",  # いつも決まりに合わない題
        over={"opening": lambda n: GOOD["opening"] + ("\n" + fits if n == 1 else "")},
    )
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    assert w.calls["ch0"] == ScriptConfig().retries + 1
    assert fits in texts_of(r.script)["ch0"]


def test_rewrite_of_the_first_and_last_chapters(s_env, eid):
    """はじめの章・おわりの章を書き直すと、題と問いかけも新しくなる。"""
    run(s_env, eid)
    w = Writer(
        title="仕事が終わらない夜に、考えたいこと", comment="あなたは、どの仕事を残すだろうか"
    )
    r, _ = run(s_env, eid, writer=w, rewrite={"ch0": [ORDER], "ch8": [ORDER]})
    assert r.state == "script_done", r.state_msg
    assert r.script["title"] == "仕事が終わらない夜に、考えたいこと"
    assert r.script["comment_prompt"] == "あなたは、どの仕事を残すだろうか"
    first = w.prompts_for("ch0")[0]
    assert "動画のタイトル案：仕事の量が多すぎて終わらないときに、考えたいこと" in first
    assert "コメントへの問いかけ：" in w.prompts_for("ch8")[0]
    assert "この章のあとの章の語り" not in w.prompts_for("ch8")[0]  # 最後の章


def test_retry_shows_the_version_that_failed(s_env, eid):
    """書き直しでは、止まった版の語りも見せる（良い所を残して、問題の所だけを直せる）。"""
    w = Writer(over={"stats_now": lambda n: GOOD["stats_now"] if n > 1 else BAD_NUMBER})
    r, _ = run(s_env, eid, writer=w, cfg=ScriptConfig(retries=1))
    assert r.state == "script_done", r.state_msg
    first, second = w.prompts_for("ch2")
    assert "この章の、いまの語り" not in first and "前回の語りの問題" not in first
    assert BAD_NUMBER in second.split("この章の、いまの語り")[1].split("前回の語りの問題")[0]


def test_title_and_question_problems_go_back_to_the_writer(s_env, eid):
    """題と問いかけの問題も書き手に伝えて直させる（直らなければ、今までどおり仮の題・決まった
    問いにして進む）。"""

    class Fixes(Writer):
        def complete(self, system, user, schema=None):
            cid = CHAPTER.search(user).group(1)
            again = self.calls[cid] > 0
            self.title = "仕事が終わらない日の帰り道" if again else "仕事が3倍に増えた理由"
            self.comment = "あなたが残す仕事はどれだろうか" if again else "その年収はいくらだろうか"
            return super().complete(system, user, schema)

    w = Fixes()
    r, _ = run(s_env, eid, writer=w)
    assert r.state == "script_done", r.state_msg
    assert r.script["title"] == "仕事が終わらない日の帰り道"
    assert r.script["comment_prompt"] == "あなたが残す仕事はどれだろうか"
    assert "タイトル" in w.prompts_for("ch0")[1].split("前回の語りの問題")[1]
    assert "問いかけ" in w.prompts_for("ch8")[1].split("前回の語りの問題")[1]
    assert not any("仮のタイトル" in x for x in r.verification["viewing"]["issues"])


def test_cli_rewrite_reads_the_orders(s_env, eid, monkeypatch, tmp_path):
    seen = {}

    def fake(*a, **kw):
        seen.update(kw)
        raise ScriptStateError("止める")

    monkeypatch.setattr("koten.script.s_run.run_s_script", fake)
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: BothLLM())
    args = ["script", "--episode", "latest", "--settings", str(s_env.path), "--rewrite"]
    path = tmp_path / "orders.json"

    def write(**kw):
        path.write_text(json.dumps({"episode_id": eid, "chapters": {"ch4": [ORDER]}} | kw), "utf-8")
        return CliRunner().invoke(app, [*args, str(path)])

    write()
    assert seen["rewrite"] == {"ch4": [ORDER]}
    seen.clear()
    for bad in (
        {"episode_id": "E20000101-01"},
        {"chapters": {}},
        {"chapters": {"ch4": "x"}},
        {"chapters": {"ch4": [" "]}},
    ):
        r = write(**bad)
        assert r.exit_code == 2 and not seen, bad
    CliRunner().invoke(app, args[:-1])
    assert seen["rewrite"] is None
