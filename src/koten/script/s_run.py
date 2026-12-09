"""形式 S（統計から考える回）の台本づくりの流れ（段3-2）：planned → script_done（だめなら error）。

1. 回・形式・状態・企画の版を確かめる（だめなら ScriptStateError。状態は変えない）
2. 台本で使うデータを読み（config の短い言い方・先人・的も）、G5（安全）・G2（ライセンス）・
   G4（再使用間隔）を確かめる（今の A〜D と同じ。だめなら error）
3. AI を呼ぶ前の止め：回に要る確かめた短い言い方が足りない・企画の統計か研究が使えなくなった
   （無い・使えない）。文が変わっただけの注は止めず、G6 の人の確かめに回す（A〜D と同じ）。
   先人の行の問題は止めない（その章は先人なしで書く。Ruling R17）
4. 章ごとに（企画の章の順）、書き手（s_writer）→ プログラムの検査（s_checks）→ 長さ → 判定役
   （s_judge。検査の問題が無いときだけ）。問題があれば次の回に渡して書き直させる（1 + retries 回
   まで）。検査か判定役の問題が直らなければ回を error にする（章を外して進めない）。長さだけが
   残ったら注にして進む。書き直しで検査か判定役に止められたら、通った前の版に戻す（悪くしない）
5. 台本にまとめ、回をまたぐ検査・画面の文字（章の screen）・説明欄（description）・題と問いかけ・
   G6・長さの見積もり・研究と事実の記録・スキーマを通して script_done で保存する

状態・verification_json・台本の保存は run.py の _save（A〜D と同じ形。episode list・M6・承認が
同じに読む）。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from koten.plan.targets import TargetsError
from koten.script import gates
from koten.script.data import EpisodeData
from koten.script.run import (
    RUNNABLE_STATES,
    ScriptResult,
    ScriptStateError,
    _mmss,
    _save,
    chapter_length_issue,
    facts_record,
    findings_record,
    length_estimate,
    schema_errors,
)
from koten.script.s_checks import s_chapter_issues, s_script_issues
from koten.script.s_judge import SJudge
from koten.script.s_layers import description_lines, screen_items
from koten.script.s_writer import S_FALLBACK_QUESTION, SChapterDraft, SWriter, _previous, _resolved
from koten.script.writer import ScriptConfig
from koten.senjin import SenjinError
from koten.shortlines import ShortLinesError

MIN_PLAN_VERSION = "1.6"  # 対処法 3 つと答えをまとめる章のある企画（版 1.6）から台本を作る
SHORT_TODO = "uv run koten short todo --episode latest"
SENJIN_HINT = "uv run koten senjin list で確かめるか、企画を作り直す"
MSG_ISSUES = 3  # 止めたときの状態の文に入れる問題の数


def _version(v: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def _changed(issue: str) -> bool:
    """企画のあとで文が変わっただけの注（「{ID}：企画のあとで…が変わった（今の…を使う）」。M6 の
    承認の止めと同じ分け方）。ほかは使えなくなった（無い・使えない）問題。"""
    return issue.partition("：")[2].startswith("企画のあとで")


def _needed_short(data: EpisodeData) -> list[dict[str, str]]:
    """回に要るのに確かめ済みでない短い言い方。台本で使わない先人の行（オーナーの確かめ済みでない・
    台帳に無い。Ruling R6・R17）の短い言い方は要らない。"""
    return [m for m in data.short_missing if m["kind"] != "senjin" or m["ref_id"] in data.senjin]


def run_s_script(
    conn: sqlite3.Connection,
    ssd_root: Path,
    config_dir: Path,
    episode_id: str,
    writer: SWriter,
    judge: SJudge,
    categories: dict[str, list[str]],
    cfg: ScriptConfig,
    *,
    work_episodes: int = 10,
    author_episodes: int = 5,
    force: bool = False,
    log: Callable[[str], None] = lambda _: None,
    now: datetime | None = None,
) -> ScriptResult:
    # 1. 回・形式・状態・企画の版（だめなら状態を変えずに断る）
    row = conn.execute(
        "SELECT state, format, plan_json FROM episodes WHERE episode_id = ?", (episode_id,)
    ).fetchone()
    if row is None:
        raise ScriptStateError(f"{episode_id} という回はありません")
    if row["format"] != "S":
        raise ScriptStateError(f"{episode_id} は形式 S の回ではありません（形式 {row['format']}）")
    if row["state"] not in RUNNABLE_STATES and not force:
        raise ScriptStateError(
            f"{episode_id} は {row['state']} です（台本を作れるのは planned か error。"
            "作り直すときは --force）"
        )
    plan = json.loads(row["plan_json"])
    version = str(plan.get("schema_version") or "")
    if _version(version) < _version(MIN_PLAN_VERSION):
        worry = plan["worries"][0]["worry_id"]
        raise ScriptStateError(
            f"企画が古い版（{version}）。uv run koten plan --worry {worry} で作り直す"
        )

    verification: dict[str, Any] = {
        "created_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "llm": writer.llm.name,
        "judge": judge.llm.name,
    }

    def error(msg: str) -> ScriptResult:
        return _save(conn, episode_id, "error", msg, False, None, verification, log)

    # 2. データと、LLM を呼ぶ前のゲート（今の A〜D と同じ）
    try:
        data = EpisodeData.load(conn, ssd_root, episode_id, config_dir=config_dir)
    except (ShortLinesError, SenjinError, TargetsError) as e:
        return error(f"台帳を読めない：{e}")
    verification["G5"] = gates.g5_safety(data, categories)
    verification["G2"] = gates.g2_license(data)
    verification["G4"] = gates.g4_recency(conn, data, work_episodes, author_episodes)
    early = [g for g in ("G5", "G2", "G4") if not verification[g]["ok"]]
    if early:
        msg = "；".join(f"{g}：{'、'.join(verification[g]['issues'])}" for g in early)
        if "G5" in early:
            msg = "回ごと中止（安全）。" + msg
        else:
            msg += "（企画からやり直す：koten plan）"
        return error(msg)

    # 3. AI を呼ぶ前の止め：記号が解けなくなるもの
    if missing := _needed_short(data):
        lines = "、".join(f"{m['short_id']}（{m['state']}）" for m in missing)
        msg = f"確かめた短い言い方が足りない：{lines}（{SHORT_TODO}）"
        verification["G1"] = gates._gate([msg])
        return error(msg)
    unusable = [f"統計 {x}" for x in data.stat_issues if not _changed(x)]
    unusable += [f"研究の一文 {x}" for x in data.finding_issues if not _changed(x)]
    if unusable:
        worry = data.plan["worries"][0]["worry_id"]
        verification["G1"] = gates._gate(unusable)
        return error(
            f"企画の記号が使えなくなった：{'、'.join(unusable)}"
            f"（企画を作り直す：uv run koten plan --worry {worry}）"
        )
    for x in data.senjin_issues:
        log(f"  先人の注：{x}")
    if data.senjin_issues:
        log(f"  （{SENJIN_HINT}）")
    verification["senjin"] = {
        "issues": list(data.senjin_issues),
        **({"hint": SENJIN_HINT} if data.senjin_issues else {}),
    }

    # 4. 章ごとに書かせ、検査・長さ・判定役に通す
    resolver = gates.resolver_for(data)
    done: list[dict[str, Any]] = []  # 書き終えた章（次の章の書き手と判定役に渡す）
    drafts: list[SChapterDraft] = []
    length_notes: list[str] = []
    viewing: list[str] = []

    def attempt(chapter: dict[str, Any]) -> tuple[SChapterDraft, list[str], list[str], str | None]:
        """（版, 検査の問題, 判定役の問題, 長さの問題）。検査と判定役が通った版があれば、いちばん
        新しいその版。"""
        previous_text = _previous(done, resolver)
        feedback: list[str] = []
        passed: tuple[SChapterDraft, list[str], list[str], str | None] | None = None
        for n in range(cfg.retries + 1):
            draft = writer.write_chapter(chapter, data, previous=list(done), feedback=feedback)
            # 読めなかった答えは、その問題だけを伝える（要る記号が無いなどの話にしない）
            checks = draft.issues or s_chapter_issues(draft.chapter, data)
            length = None if draft.issues else chapter_length_issue(draft.chapter, resolver, cfg)
            judged = [] if checks else judge.judge(draft.chapter, data, previous_text=previous_text)
            if not checks and not judged:
                passed = (draft, [], [], length)
                if length is None:
                    break
            feedback = checks + ([length] if length else []) + judged
            if n < cfg.retries:
                log(
                    f"  {chapter['chapter_id']}：書き直し（{n + 1}回目）{'、'.join(feedback)[:120]}"
                )
        return passed or (draft, checks, judged, length)

    for chapter in data.plan["chapters"]:
        cid, role = chapter["chapter_id"], chapter["role"]
        draft, checks, judged, length = attempt(chapter)
        if checks or judged:
            # 直らない章があれば回を止める（章を外して進めない。残りの章は書かせない）
            where = f"{cid}（{role}）"
            verification["G1"] = gates._gate([f"{where}：{x}" for x in checks])
            verification["G3"] = gates._gate([f"{where}：{x}" for x in judged])
            log(f"  {cid}：検査・判定役の問題が直らないので止めます")
            return error(f"{where}：{'、'.join((checks or judged)[:MSG_ISSUES])}")
        if length:
            length_notes.append(f"{cid}：{length}")
            log(f"  {cid}：長さは書き直しても目安に収まらなかった（注にして進む）")
        drafts.append(draft)
        done.append(draft.chapter)
        log(f"  {cid} {draft.chapter['title']}（{len(draft.chapter['segments'])}段落）")

    # 5. 台本にまとめる
    script = writer.assemble(data, drafts)
    if bad := s_script_issues(script["chapters"]):
        verification["G1"] = gates._gate(bad)
        return error("、".join(bad))
    for ch in script["chapters"]:
        ch["screen"] = screen_items(ch, data)
    script["description"] = description_lines(script, data)
    title = next((d.episode_title for d in drafts if d.chapter["role"] == "opening"), "")
    if bad := gates.title_issues(title, data):
        # 直らないタイトル案は使わず、悩みの文を仮のタイトルにする（確認のときに人が直す）
        script["title"] = data.plan["worries"][0]["text"]
        viewing.append(f"仮のタイトルにした（{'、'.join(bad)}）")
    question = next((d.comment_prompt for d in drafts if d.chapter["role"] == "ending"), "")
    if not question:
        viewing.append("問いかけが無かったので決まった問いにした")
    elif bad := gates.question_issues(question, data, categories):
        script["comment_prompt"] = S_FALLBACK_QUESTION
        viewing.append(f"問いかけを決まった問いにした（{'、'.join(bad)}）")
    verification["G1"] = gates._gate([])
    verification["G3"] = gates._gate([])
    verification["G6"] = gates.g6_review(data, script)
    est = length_estimate(script, resolver, cfg.chars_per_min)
    est["notes"] = length_notes  # 書き直しても目安に収まらなかった章
    verification["length_estimate"] = est
    if not cfg.min_sec <= est["est_sec"] <= cfg.max_sec:
        span = f"{_mmss(cfg.min_sec)}〜{_mmss(cfg.max_sec)}"
        viewing.append(f"尺の見積もり {_mmss(est['est_sec'])} が {span} の外")
    verification["viewing"] = gates._gate(viewing)
    verification["facts"] = facts_record(script, data)
    verification["findings"] = findings_record(script, data)
    review = bool(script["review_required"] or verification["G6"]["review_required"])
    script["review_required"] = review
    script["verification"] = {
        k: v for k, v in verification.items() if k in ("G1", "G2", "G3", "G4", "G5", "G6")
    }
    errors = schema_errors(script)
    verification["schema"] = gates._gate(errors)
    if errors:
        msg = f"スキーマ：{'、'.join(errors)[:300]}"
        return _save(conn, episode_id, "error", msg, review, None, verification, log)
    msg = gates.summarize(verification)
    return _save(conn, episode_id, "script_done", msg, review, script, verification, log)


def render_s(script: dict[str, Any], data: EpisodeData) -> list[str]:
    """確認用（koten script --show）に、形式 S の台本の 3 つの層を行の並びにする：章ごとに見出し・
    語り（記号を差し込んだ文）・その段落の画面の文字（「画面：」）、最後に説明欄（「説明欄：」）。
    差し込めない記号は記号のまま出す。data は config_dir を渡して読んだもの。"""
    resolver = gates.resolver_for(data)

    def r(text: str) -> str:
        return _resolved(text, resolver)

    lines = [f"# {r(script['title'])}（{script['episode_id']}・形式{script['format']}）"]
    human = (script.get("human_take") or {}).get("chapter_id")
    for ch in script["chapters"]:
        lines.append(f"\n## {ch['chapter_id']} {ch['title']}（目安 {ch['target_sec']}秒）")
        screen = ch.get("screen") or []
        shown: set[int] = set()
        for seg in ch["segments"]:
            if seg["kind"] == "transition":
                continue  # 見出しは上の行
            text = r(seg["text"])
            lines.append(f"  【物語の一節】「{text}」" if seg["kind"] == "quote" else f"  {text}")
            for i, item in enumerate(screen):
                if item["seg_id"] == seg["seg_id"]:
                    lines.append(f"    画面：{r(item['text'])}")
                    shown.add(i)
        lines += [f"    画面：{r(x['text'])}" for i, x in enumerate(screen) if i not in shown]
        if ch["chapter_id"] == human:
            lines.append("  【人の一言】（確認のときに入れる。省略もできる）")
    if script.get("comment_prompt"):
        lines.append(f"\nコメントへの問いかけ：{script['comment_prompt']}")
    lines.append("")
    lines += [f"説明欄：{r(x)}" for x in script.get("description") or []]
    return lines
