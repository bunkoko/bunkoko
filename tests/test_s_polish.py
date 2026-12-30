"""形式 S の語りの推敲（koten.script.s_polish と、流れ s_run の推敲の段）。
2026-12-23 オーナー「台本はyomiyasuで推敲してほしい」。"""

# ruff: noqa: F811
from __future__ import annotations

import json
import re

import pytest

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT, load_settings
from koten.llm import LLMError
from koten.script.s_checks import BREATH_MAX
from koten.script.s_polish import (
    YOMIYASU_VERSION,
    SPolisher,
    change_problem,
    yomiyasu_catalog,
    yomiyasu_rules,
)
from koten.script.writer import ScriptConfig
from tests.test_placeholders_s import _targets_by_tier, planned, s_data, s_env  # noqa: F401
from tests.test_s_checks import GOOD, chapter_with
from tests.test_script_s import Judge, Writer, row_of, run

PROMPTS = REPO_ROOT / "prompts"
MARK = "{{stat_name:s_stress@2025}}"
ROLE = re.compile(r"^章：.*（(\w+)）$", flags=re.M)


class Polish:
    """偽の推敲役。edit は（役, 番号, 段落）を受けて直した段落を返す（None なら直さない）。"""

    name = "fake-polish"

    def __init__(self, edit=lambda role, n, text: None, answer=None, error=None):
        self.edit, self.answer, self.error = edit, answer, error
        self.prompts: list[str] = []

    def complete(self, system, user, schema=None):
        self.prompts.append(user)
        if self.error:
            raise self.error
        if self.answer is not None:
            return self.answer
        role = ROLE.search(user).group(1)
        body = user.split("推敲する段落（番号と、記号のままの段落）：\n")[1]
        changes = []
        for n, text in re.findall(r"^(\d+)\. (.*)$", body, flags=re.M):
            after = self.edit(role, int(n), text)
            if after is not None:
                changes.append({"n": int(n), "text": after, "why": "聞きやすくした"})
        return json.dumps({"changes": changes}, ensure_ascii=False)


def polisher(llm):
    return SPolisher(llm, PROMPTS)


def texts(script, role):
    ch = next(c for c in script["chapters"] if c["role"] == role)
    return [s["text"] for s in ch["segments"] if s["kind"] == "narration"]


def record(s_env, eid):
    return json.loads(row_of(s_env, eid)["verification_json"])["polish"]


def state(rec, cid):
    return next(c for c in rec["chapters"] if c["chapter_id"] == cid)


@pytest.fixture
def eid(s_env):
    return planned(s_env)


# --- 写した yomiyasu と指示文 -------------------------------------------------------------------


def test_system_has_yomiyasu_rules_and_no_open_slots():
    system = polisher(Polish()).system
    assert "最優先ルール: 意味の保持" in system and "情報の不増補" in system
    assert "# エッセイ・小説（essay）" in system and "## 8. 成り立たない比喩" in system
    assert not re.search(r"\{(rules|essay|catalog)\}", system)
    assert "yomiyasu_check.py" not in system  # 手順（道具を使う所）は渡さない
    # 読点を外す yomiyasu の決まりが、検査「読点」に当たる文を作らせない
    assert "三十五字を超える所の読点は残す" in system and BREATH_MAX == 35
    assert len(system.encode()) < 120_000  # claude に渡せる引数の大きさ（koten.llm）


def test_vendored_copy_is_the_recorded_version():
    skill = (PROMPTS / "yomiyasu" / "SKILL.md").read_text("utf-8")
    assert f'version: "{YOMIYASU_VERSION}"' in skill
    assert "MIT License" in (PROMPTS / "yomiyasu" / "LICENSE").read_text("utf-8")
    assert yomiyasu_rules(PROMPTS).startswith("## 1. 基本原則")
    assert [x[:5] for x in re.findall(r"(?m)^## \d+\.", yomiyasu_catalog(PROMPTS))] == [
        "## 1.",
        "## 6.",
        "## 8.",
    ]


def test_settings_turn_polish_on():
    s = load_settings(DEFAULT_CONFIG_DIR / "settings.toml")
    assert s.section("script")["s_polish_prompt"] == ScriptConfig().s_polish_prompt == "s_polish_v2"
    assert s.section("llm.polish")["provider"] == "claude_cli"


# --- 1 段落の直し ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("after", "problem"),
    [
        (f"いまの重さを見る。{MARK}は、高い。", None),
        ("", "空の段落にした"),
        ("いまの重さを見る。", "記号を変えた"),
        (f"{MARK}と{MARK}は、高い。", "記号を変えた"),
        ("{{stat_name:s_stress@2024}}は、高い。", "記号を変えた"),
        (f"{MARK}は、\n高い。", "段落を分けた"),
        (f"{MARK}は、高い。{{{{", "記号の形が崩れた"),
    ],
)
def test_change_problem(after, problem):
    assert change_problem(f"では、重さはどうか。{MARK}は、高い。", after) == problem


def test_polish_changes_only_narration_and_keeps_the_given_chapter(s_data):
    ch = chapter_with(s_data, "story", GOOD["story"])
    before = json.dumps(ch, ensure_ascii=False)
    llm = Polish(lambda role, n, t: t.replace("最後に、", "") if n == 1 else None)
    got = polisher(llm).polish(ch, s_data, previous_text="", feedback=[])
    assert json.dumps(ch, ensure_ascii=False) == before
    assert [c["seg_id"] for c in got.changes] == [f"{ch['chapter_id']}-s2"]
    kinds = [s["kind"] for s in got.chapter["segments"]]
    assert kinds == [s["kind"] for s in ch["segments"]]
    body = llm.prompts[0].split("推敲する段落")[1]
    assert "見出し" not in body and "{{quote:" not in body  # 見出しと原文は渡さない
    # 原文の入る所だけは見せる（「ここまでが、小説の文である。」を、唐突な文として消させない）
    rows = body.splitlines()
    at = next(i for i, x in enumerate(rows) if x.startswith("（ここで、物語の原文を"))
    assert "消さない" in rows[at] and "ここまでが、小説の文である。" in rows[at + 1]


def test_polisher_sees_the_cats_line_where_it_is(s_data):
    """猫への返事を、唐突な文として消させない：猫の言葉を、番号の無い行で置かれた所に見せる。"""
    ch = chapter_with(s_data, "coping_extra", GOOD["coping_extra"])
    cat = {
        "seg_id": "c",
        "kind": "listener",
        "slot": "open",
        "text": "手を抜いてるみたいじゃない？",
    }
    ch["segments"].insert(len(ch["segments"]) - 1, cat)
    llm = Polish()
    polisher(llm).polish(ch, s_data, previous_text="", feedback=[])
    told = llm.prompts[0].split("推敲する段落（番号と、記号のままの段落）：\n")[1].splitlines()
    n = next(i for i, x in enumerate(told) if "手を抜いてるみたいじゃない？" in x)
    assert told[n].startswith("（ここで黒い猫が") and "返事" in told[n]
    numbered = [s["text"] for s in ch["segments"] if s["kind"] == "narration"]
    assert told[n + 1] == f"{len(numbered)}. {numbered[-1]}"  # 番号は語りの段落だけに付く
    assert [x.split(". ", 1)[0] for x in told[:n]] == [str(i + 1) for i in range(n)]


def test_bad_numbers_and_repeats_are_dropped(s_data):
    ch = chapter_with(s_data, "ending", GOOD["ending"])
    first = next(s["text"] for s in ch["segments"] if s["kind"] == "narration")
    answer = {
        "changes": [
            {"n": 99, "text": "無い段落。", "why": ""},
            {"n": 1, "text": first, "why": "同じ"},
            {"n": 1, "text": "二度目。", "why": ""},
        ]
    }
    got = polisher(Polish(answer=json.dumps(answer))).polish(
        ch, s_data, previous_text="", feedback=[]
    )
    assert got.changes == [] and len(got.dropped) == 2 and got.chapter == ch


# --- 流れ ----------------------------------------------------------------------------------------


def test_run_uses_polished_text_and_passes_it_on(s_env, eid):
    llm = Polish(
        lambda role, n, t: (
            t.replace("まず、時間の", "はじめに、時間の") if role == "stats_past" else None
        )
    )
    writer = Writer()
    r, logs = run(s_env, eid, writer=writer, polisher=polisher(llm))
    assert r.state == "script_done", r.state_msg
    assert texts(r.script, "stats_past")[0].startswith("はじめに、時間の数字から見る。")
    # 次の章の書き手は、推敲したあとの語りを読む
    assert "はじめに、時間の数字から見る。" in writer.prompts_for("ch2")[0]
    rec = record(s_env, eid)
    assert rec["tool"] == f"yomiyasu {YOMIYASU_VERSION}"
    assert state(rec, "ch1")["state"] == "polished" and state(rec, "ch0")["state"] == "unchanged"
    change = state(rec, "ch1")["changes"][0]
    assert change["before"].startswith("まず、") and change["after"].startswith("はじめに、")
    assert any("ch1：yomiyasu で推敲した（1段落）" in x for x in logs)


def test_run_retries_once_then_keeps_the_text_before_polish(s_env, eid):
    """推敲した語りが検査で止まる（数字を書いた）→ 問題を渡して直し直させ、だめなら元のまま。"""
    llm = Polish(lambda role, n, t: "3つの数字を見る。" + t if role == "stats_past" else None)
    r, _ = run(s_env, eid, polisher=polisher(llm))
    assert r.state == "script_done", r.state_msg
    assert texts(r.script, "stats_past")[0].startswith("まず、時間の数字から見る。")
    asked = [p for p in llm.prompts if "（stats_past）" in p.splitlines()[0]]
    assert len(asked) == 2 and "台本の検査で止まった" in asked[1] and "数字" in asked[1]
    rec = state(record(s_env, eid), "ch1")
    assert rec["state"] == "kept" and "数字" in rec["problem"]
    viewing = json.loads(row_of(s_env, eid)["verification_json"])["viewing"]["issues"]
    assert any(x.startswith("ch1 は推敲の前の語りのまま") for x in viewing)


def test_run_retry_can_fix_the_polish(s_env, eid):
    class Second(Polish):
        def complete(self, system, user, schema=None):
            bad = "台本の検査で止まった" not in user
            self.edit = lambda role, n, t: (
                (("3つの数字を見る。" if bad else "はじめに見る。") + t)
                if role == "stats_past" and n == 1
                else None
            )
            return super().complete(system, user, schema)

    r, _ = run(s_env, eid, polisher=polisher(Second()))
    assert texts(r.script, "stats_past")[0].startswith("はじめに見る。まず、")
    assert state(record(s_env, eid), "ch1")["state"] == "polished"


def test_run_sends_polished_text_to_the_judge(s_env, eid):
    class Strict(Judge):
        def complete(self, system, user, schema=None):
            self.problems = (
                ["promise"] if "とても大事な時間の" in user.split("番号つきの文")[-1] else []
            )
            return super().complete(system, user, schema)

    llm = Polish(
        lambda role, n, t: (
            t.replace("時間の数字", "とても大事な時間の数字") if role == "stats_past" else None
        )
    )
    r, _ = run(s_env, eid, judge=Strict(), polisher=polisher(llm))
    assert r.state == "script_done", r.state_msg
    assert "とても大事な" not in texts(r.script, "stats_past")[0]
    assert state(record(s_env, eid), "ch1")["problem"].startswith("判定：")


@pytest.mark.parametrize(
    ("llm", "words"),
    [
        (Polish(answer="JSON ではない返事"), "読めなかった"),
        (Polish(error=LLMError("上限に達した")), "上限に達した"),
        (
            Polish(lambda role, n, t: re.sub(r"\{\{.*?\}\}", "", t) if "{{" in t else None),
            "記号を変えた",
        ),
    ],
)
def test_run_goes_on_without_polish_when_it_cannot_be_used(s_env, eid, llm, words):
    r, _ = run(s_env, eid, polisher=polisher(llm))
    assert r.state == "script_done", r.state_msg
    assert texts(r.script, "stats_past")[0].startswith("まず、時間の数字から見る。")
    rec = state(record(s_env, eid), "ch1")
    assert rec["state"] == "kept" and words in rec["problem"]


def test_run_without_polisher_has_no_record(s_env, eid):
    r, _ = run(s_env, eid)
    assert r.state == "script_done"
    assert "polish" not in json.loads(row_of(s_env, eid)["verification_json"])


# --- コメントへの問いかけ（説明欄の終わりに出る） ---


def _question_edit(after):
    return Polish(lambda role, n, t: after if role == "comment_prompt" else None)


def test_run_polishes_the_comment_question(s_env, eid):
    before = run(s_env, eid)[0].script["comment_prompt"]
    after = "動画の提案で、明日やってみたいものはどれだろうか"
    r, logs = run(s_env, eid, polisher=polisher(_question_edit(after)), force=True)
    assert r.state == "script_done", r.state_msg
    assert r.script["comment_prompt"] == after != before
    assert record(s_env, eid)["question"] == {"state": "polished", "before": before, "after": after}
    assert any("問いかけ：yomiyasu" in x for x in logs)


@pytest.mark.parametrize(
    "after", ["調査では 50% の人が試していた。あなたはどうだろうか", "あ" * 200]
)
def test_run_keeps_the_question_when_the_polish_breaks_a_rule(s_env, eid, after):
    before = run(s_env, eid)[0].script["comment_prompt"]
    r, _ = run(s_env, eid, polisher=polisher(_question_edit(after)), force=True)
    assert r.state == "script_done", r.state_msg
    assert r.script["comment_prompt"] == before
    rec = record(s_env, eid)["question"]
    assert rec["state"] == "kept" and rec["problem"]


def test_run_keeps_the_question_when_the_polisher_stops_at_the_end(s_env, eid):
    class Late(Polish):
        def complete(self, system, user, schema=None):
            if ROLE.search(user).group(1) == "comment_prompt":
                raise LLMError("上限に達した")
            return super().complete(system, user, schema)

    r, _ = run(s_env, eid, polisher=polisher(Late()))
    assert r.state == "script_done", r.state_msg
    assert "上限に達した" in record(s_env, eid)["question"]["problem"]
