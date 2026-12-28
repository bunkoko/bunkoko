"""台本づくりの流れ（SPEC §8.7・§8.8・§7 状態）：planned → script_done（不合格なら error）。

1. G5（安全）・G2（ライセンス）・G4（再使用間隔）を先に確かめる。不合格なら LLM を呼ばずに止める
2. 章ごとに台本を書かせ、G1（差し込み）と G3（忠実さ）に通す。不合格の章は問題を伝えて
   書き直させる（2回まで）。G1 が直らなければ回を error、G3 が直らなければ人の確認へ。
   G1・G3 が通った章は、視聴の確かめ（章の長さ、オープニングなら冒頭30秒とタイトル案）にも通す
3. 台本JSONをスキーマで検証し、G6（要確認ソース）と尺の見積もりを付け、verification_json と
   一緒に保存する
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from koten.facts.store import text_sha
from koten.findings import REPLICATION_JA, allowed_findings
from koten.script import gates
from koten.script.data import EpisodeData
from koten.script.placeholders import Resolver
from koten.script.writer import ChapterDraft, ScriptConfig, ScriptWriter, load_schema

RUNNABLE_STATES = {"planned", "error"}


class ScriptStateError(RuntimeError):
    pass


@dataclass
class ScriptResult:
    episode_id: str
    state: str
    state_msg: str
    review_required: bool
    script: dict[str, Any] | None
    verification: dict[str, Any]


def schema_errors(script: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(load_schema())
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '（全体）'}：{e.message}"
        for e in sorted(validator.iter_errors(script), key=lambda e: list(e.absolute_path))
    ]


def chapter_length_issue(
    chapter: dict[str, Any], resolver: Resolver, cfg: ScriptConfig, *, over: float | None = None
) -> str | None:
    """章の文字数が目安（target_sec × 1分あたりの字数）から大きく外れていれば、直し方を返す。

    一節の長さは書き手が変えられないので、一節だけで上限を超える章は問わない。
    over は長いほうの幅（省くと length_tolerance）。
    """
    target = chapter["target_sec"] * cfg.chars_per_min / 60
    total = quotes = 0
    for seg in chapter["segments"]:
        if seg["kind"] == "listener":  # 猫の段は語りに数えない
            continue
        try:
            n = len(resolver.resolve(seg["text"]))
        except KeyError:
            n = len(seg["text"])
        total += n
        if seg["kind"] == "quote":
            quotes += n
    upper = target * (1 + (cfg.length_tolerance if over is None else over))
    lower = target * (1 - cfg.length_tolerance)
    if total > upper and quotes < upper:
        return (
            f"長すぎる：約{total}字（目安は一節を含めて{int(target)}字）。"
            f"語りを約{int(total - target)}字削って、{int(target)}字前後にする"
        )
    if total < lower:
        return (
            f"短すぎる：約{total}字（目安{int(target)}字）。語りを足して{int(target)}字前後にする"
        )
    return None


def length_estimate(
    script: dict[str, Any], resolver: Resolver, chars_per_min: int
) -> dict[str, Any]:
    """読み上げる文字数から尺を見積もる（実測は音声合成のあと。G7 は M6）。"""
    chapters = {}
    total_chars = 0
    for ch in script["chapters"]:
        chars = 0
        for seg in ch["segments"]:
            try:
                chars += len(resolver.resolve(seg["text"]))
            except KeyError:
                chars += len(seg["text"])
        chapters[ch["chapter_id"]] = {
            "chars": chars,
            "est_sec": round(chars * 60 / chars_per_min),
            "target_sec": ch["target_sec"],
        }
        total_chars += chars
    return {
        "chars": total_chars,
        "est_sec": round(total_chars * 60 / chars_per_min),
        "chars_per_min": chars_per_min,
        "chapters": chapters,
    }


def _mmss(sec: int) -> str:
    return f"{sec // 60}分{sec % 60:02d}秒"


# --- A〜D（run_script）と形式 S（s_run.run_s_script）で同じ所 ----------------------------------

GATE_KEYS = ("G1", "G2", "G3", "G4", "G5", "G6")  # 台本の verification に写すゲート


def _check_runnable(episode_id: str, state: str, force: bool) -> None:
    """台本を作れる状態か（planned か error。作り直すときは --force）。だめなら状態を変えずに
    断る。"""
    if state not in RUNNABLE_STATES and not force:
        raise ScriptStateError(
            f"{episode_id} は {state} です（台本を作れるのは planned か error。"
            "作り直すときは --force）"
        )


def _start(writer_name: str, judge_name: str, now: datetime | None) -> dict[str, Any]:
    """verification_json の頭（作った時・書き手と判定役の LLM）。"""
    return {
        "created_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "llm": writer_name,
        "judge": judge_name,
    }


def _early_gates(
    conn: sqlite3.Connection,
    data: EpisodeData,
    categories: dict[str, list[str]],
    verification: dict[str, Any],
    work_episodes: int,
    author_episodes: int,
) -> str | None:
    """LLM を呼ぶ前に止めるゲート G5（安全）・G2（ライセンス）・G4（再使用間隔）を verification に
    入れる。どれかがだめなら、error にする状態の文を返す（だめでなければ None）。"""
    verification["G5"] = gates.g5_safety(data, categories)
    verification["G2"] = gates.g2_license(data)
    verification["G4"] = gates.g4_recency(conn, data, work_episodes, author_episodes)
    early = [g for g in ("G5", "G2", "G4") if not verification[g]["ok"]]
    if not early:
        return None
    msg = "；".join(f"{g}：{'、'.join(verification[g]['issues'])}" for g in early)
    if "G5" in early:
        return "回ごと中止（安全）。" + msg
    return msg + "（企画からやり直す：koten plan）"


def _finish(
    script: dict[str, Any],
    data: EpisodeData,
    resolver: Resolver,
    cfg: ScriptConfig,
    verification: dict[str, Any],
    *,
    viewing: list[str],
    length_notes: list[str],
    records: dict[str, Callable[[dict[str, Any], EpisodeData], dict[str, Any]]],
    needs_human: bool = False,
) -> tuple[bool, list[str]]:
    """台本ができたあとの確かめ（G1・G3 は呼ぶ側が先に入れる）：G6・尺の見積もり（length_notes は
    書き直しても目安に収まらなかった章）・視聴の注意（viewing。尺の外れも足す）・使った資料の記録
    （records：verification の名前 → 記録を作る関数）・review_required・台本の verification
    （GATE_KEYS）・スキーマ。（人の確認が要るか, スキーマの問題）を返す。"""
    verification["G6"] = gates.g6_review(data, script)
    est = length_estimate(script, resolver, cfg.chars_per_min)
    est["notes"] = length_notes  # 書き直しても目安に収まらなかった章
    verification["length_estimate"] = est
    if not cfg.min_sec <= est["est_sec"] <= cfg.max_sec:
        span = f"{_mmss(cfg.min_sec)}〜{_mmss(cfg.max_sec)}"
        viewing.append(f"尺の見積もり {_mmss(est['est_sec'])} が {span} の外")
    verification["viewing"] = gates._gate(viewing)
    for name, record in records.items():
        verification[name] = record(script, data)
    review = bool(script["review_required"] or verification["G6"]["review_required"] or needs_human)
    script["review_required"] = review
    script["verification"] = {k: v for k, v in verification.items() if k in GATE_KEYS}
    errors = schema_errors(script)
    verification["schema"] = gates._gate(errors)
    return review, errors


def run_script(
    conn: sqlite3.Connection,
    ssd_root: Path,
    episode_id: str,
    writer: ScriptWriter,
    judge: gates.FaithfulnessJudge,
    categories: dict[str, list[str]],
    cfg: ScriptConfig,
    *,
    work_episodes: int = 10,
    author_episodes: int = 5,
    force: bool = False,
    log: Callable[[str], None] = lambda _: None,
    now: datetime | None = None,
) -> ScriptResult:
    row = conn.execute(
        "SELECT state, format FROM episodes WHERE episode_id = ?", (episode_id,)
    ).fetchone()
    if row is None:
        raise ScriptStateError(f"{episode_id} という回はありません")
    if row["format"] == "S":  # 形式 S の書き手・検査・判定役は別（koten.script.s_run）
        raise ScriptStateError("形式 S は run_s_script で作る")
    _check_runnable(episode_id, row["state"], force)
    data = EpisodeData.load(conn, ssd_root, episode_id)
    verification = _start(writer.llm.name, judge.llm.name, now)

    # 1. LLM を呼ぶ前に止めるべきもの
    if msg := _early_gates(conn, data, categories, verification, work_episodes, author_episodes):
        return _save(conn, episode_id, "error", msg, False, None, verification, log)

    # 2. 章ごとに書かせ、G1・G3 に通す
    drafts: list[ChapterDraft] = []
    g1_issues: list[str] = []
    g3_issues: list[str] = []
    resolver = gates.resolver_for(data)
    length_notes: list[str] = []
    viewing: list[str] = []
    used_facts: list[str] = []  # これまでの章で使った背景の事実（あとの章で指してよい）
    used_refs: list[str] = []  # これまでの章で使った語釈・解釈
    used_findings: list[str] = []  # これまでの章で使った研究の一文（D-034）

    # 形式D の問い（企画のときに AI が書いた）は、比べる章の手本にする前に確かめる。
    # 決まりに合わなければ、手本にもコメントへの問いかけにも使わない（data.plan は保存しない）
    plan_q = data.plan.get("question") or ""
    if plan_q and (bad_q := gates.question_issues(plan_q, data, categories)):
        data.plan["question"] = ""
        viewing.append(f"企画の問いを使わなかった（{'、'.join(bad_q)}）")
    plan_q_ok = bool(data.plan.get("question"))

    def attempt_chapter(
        chapter: dict[str, Any],
        use_facts: bool,
        use_refs: bool = True,
        use_findings: bool = True,
    ) -> tuple:
        offered = set(chapter.get("fact_ids") or []) if use_facts else set()
        allowed = set(used_facts) | offered
        offered_r = set(chapter.get("ref_ids") or []) if use_refs else set()
        allowed_r = set(used_refs) | offered_r
        offered_fn = set(chapter.get("finding_ids") or []) if use_findings else set()
        # 研究は脇役。古典の章などでは、前の章で使った研究も指せない（D-034）。形式 S で研究を
        # 指せるのは、今の働く人では（study）と対処法（coping）の章だけ（R2-11）
        allowed_fn = allowed_findings(
            chapter["role"], data.plan["format"], set(used_findings), offered_fn
        )
        # 語りで指せる統計は、企画のこの章に渡した記号だけ（A〜D も。R2-42）
        offered_st = set(chapter.get("stat_ids") or [])
        feedback: list[str] | None = None
        passed: tuple | None = None  # G1・G3 が通ったいちばん新しい版（書き直しで悪くしない）
        for attempt in range(cfg.retries + 1):
            draft = writer.write_chapter(
                data,
                chapter,
                feedback,
                use_facts=use_facts,
                use_refs=use_refs,
                use_findings=use_findings,
            )
            issues1 = gates.g1_chapter(
                draft.chapter,
                data,
                draft.issues,
                allowed,
                offered,
                allowed_r,
                offered_r,
                allowed_fn,
                offered_stats=offered_st,
            )
            issues3: list[str] = []
            if not issues1 and judge.needs_judge(draft.chapter):
                # オープニングは動画のタイトル案も一緒に判定する
                title_text = draft.episode_title if chapter["role"] == "opening" else ""
                issues3 = judge.judge(
                    draft.chapter, data, used_facts, title_text, used_refs, used_findings
                )
            # 長さと視聴の確かめは G1・G3 が通ってから見る（尺の本当の確かめは音声のあとの G7）
            length = None
            hook: list[str] = []
            title: list[str] = []
            if not issues1 and not issues3:
                if use_facts or not chapter.get("fact_ids"):
                    length = chapter_length_issue(draft.chapter, resolver, cfg)
                if chapter["role"] == "opening":
                    hook = gates.opening_issues(draft.chapter, resolver, cfg.chars_per_min)
                    title = gates.title_issues(draft.episode_title, data)
                if chapter["role"] == "ending" and not plan_q_ok:
                    # コメントへの問いかけ（説明欄にも出す）。直らなければ決まった問いにする。
                    # 形式D で企画の問いが使えるときは、そちらを使うので見ない
                    title = [
                        f"問いかけ：{x}"
                        for x in gates.question_issues(draft.comment_prompt, data, categories)
                    ]
                passed = (draft, issues1, issues3, length, hook, title)
            if not issues1 and not issues3 and length is None and not hook and not title:
                break
            feedback = issues1 + issues3 + ([length] if length else []) + hook + title
            log(
                f"  {chapter['chapter_id']}：書き直し（{attempt + 1}回目）"
                f"{'、'.join(feedback)[:120]}"
            )
        if (issues1 or issues3) and passed is not None:
            return passed  # 書き直しで G1・G3 が悪くなったら、通った版に戻す
        return draft, issues1, issues3, length, hook, title

    for chapter in data.plan["chapters"]:
        offered = [f for f in chapter.get("fact_ids") or [] if f in data.facts]
        offered_r = [r for r in chapter.get("ref_ids") or [] if r in data.refs]
        offered_fn = [f for f in chapter.get("finding_ids") or [] if f in data.findings]
        result = attempt_chapter(chapter, True)
        draft, issues1, issues3, length, hook, title = result
        found = issues1 + issues3
        drop_facts = bool(offered) and any(gates.BG in x for x in found)
        drop_refs = bool(offered_r) and any(gates.REF in x for x in found)
        drop_fn = bool(offered_fn) and (
            any(gates.FINDING in x for x in found)
            # 研究を使った版の「この研究では」などの言い方で止まったときも、研究を外して試す
            or (bool(draft.chapter.get("findings")) and any(gates.EVIDENCE in x for x in found))
        )
        if chapter["role"] == "research" and found:
            # 研究の章（形式A。あってもなくてもよい章）は、研究を外すと中身が無いので、
            # G1・G3 が直らなければ章ごと外す（回は止めない。作り話の研究を残さない）
            log(f"  {chapter['chapter_id']}：研究の章が通らないので外します")
            viewing.append(f"{chapter['chapter_id']}：研究の章を外した（{'、'.join(found)[:80]}）")
            continue
        if drop_facts or drop_refs or drop_fn:
            # 背景・語釈・研究のせいで通らない章は、それを外して書き直す（回を止めない。D-012）。
            # 外した版が全部通ったときだけ使い、通らなければ最初の結果のまま（悪くしない）
            kinds = [
                (drop_facts, "背景", "背景の事実", gates.BG),
                (drop_refs, "語釈・解釈", "語釈・解釈", gates.REF),
                (drop_fn, "研究", "研究の一文", gates.FINDING),
            ]
            what = "・".join(k[1] for k in kinds if k[0])
            told = "・".join(k[2] for k in kinds if k[0])
            log(f"  {chapter['chapter_id']}：{told}を外して書き直します")
            marks = [k[3] for k in kinds if k[0]] + [gates.EVIDENCE] * drop_fn
            reason = "、".join(x for x in found if any(m in x for m in marks))[:80]
            plain = attempt_chapter(chapter, not drop_facts, not drop_refs, not drop_fn)
            if not plain[1] and not plain[2]:
                draft, issues1, issues3, length, hook, title = plain
                viewing.append(f"{chapter['chapter_id']}：{what}を外した（{reason}）")
        else:
            if offered and not draft.chapter.get("facts"):
                viewing.append(f"{chapter['chapter_id']}：背景の事実を渡したが使っていない")
            if offered_r and not draft.chapter.get("refs"):
                viewing.append(f"{chapter['chapter_id']}：語釈・解釈を渡したが使っていない")
        used_facts += [f for f in draft.chapter.get("facts", []) if f not in used_facts]
        used_refs += [r for r in draft.chapter.get("refs", []) if r not in used_refs]
        used_findings += [f for f in draft.chapter.get("findings", []) if f not in used_findings]
        if title and chapter["role"] == "ending":
            # 直らない問いかけは使わず、決まった問いにする（確認のときに人が直す）
            viewing.append(f"問いかけを決まった問いにした（{'、'.join(title)}）")
            draft.comment_prompt = gates.FALLBACK_QUESTION
        elif title:
            # 直らないタイトル案は使わず、悩みから作る仮のタイトルにする（確認のときに人が直す）
            viewing.append(f"仮のタイトルにした（{'、'.join(title)}）")
            draft.episode_title = ""
        drafts.append(draft)
        g1_issues += issues1
        g3_issues += [f"{chapter['chapter_id']}：{p}" for p in issues3]
        if length:
            length_notes.append(f"{chapter['chapter_id']}：{length}")
        viewing += [f"{chapter['chapter_id']}：{p}" for p in hook]
        if issues1:
            # 直らない G1 があれば回は error になるので、残りの章は書かせない（利用枠を使わない）
            log(f"  {chapter['chapter_id']}：G1 が直らないので止めます")
            break
        n_seg = len(draft.chapter["segments"])
        log(f"  {chapter['chapter_id']} {draft.chapter['title']}（{n_seg}段落）")

    if g1_issues:
        msg = f"G1：{'、'.join(g1_issues)[:300]}"
        verification["G1"] = gates._gate(g1_issues)
        return _save(conn, episode_id, "error", msg, False, None, verification, log)
    for draft in drafts:
        # G3 が直らなかったオープニングは、書き直しの中でタイトル案を確かめていない。
        # 決まりに合わなければ、悩みから作る仮のタイトルにする（確認のときに人が直す）
        if draft.episode_title and (bad := gates.title_issues(draft.episode_title, data)):
            viewing.append(f"仮のタイトルにした（{'、'.join(bad)}）")
            draft.episode_title = ""
    script = writer.assemble(data, drafts)
    if bad := gates.question_issues(script["comment_prompt"], data, categories):
        # 書き直しの中で確かめられなかった問いかけ（G3 が直らなかった章のもの）。決まった問いにする
        script["comment_prompt"] = gates.FALLBACK_QUESTION
        viewing.append(f"問いかけを決まった問いにした（{'、'.join(bad)}）")
    if not script["comment_prompt"]:
        # 最後の章が問いかけを書かなかったときも、決まった問いにする（説明欄に出す。D-036）
        script["comment_prompt"] = gates.FALLBACK_QUESTION
        viewing.append("問いかけが無かったので決まった問いにした")
    verification["G1"] = gates._gate(g1_issues)
    verification["G3"] = gates._gate(g3_issues, needs_human=bool(g3_issues))
    review, errors = _finish(
        script,
        data,
        resolver,
        cfg,
        verification,
        viewing=viewing,
        length_notes=length_notes,
        records={
            "facts": facts_record,
            "refs": refs_record,
            "findings": findings_record,
            "readings": readings_record,
        },
        needs_human=bool(g3_issues),
    )
    if g1_issues or errors:
        msg = "；".join(
            [f"G1：{'、'.join(g1_issues)[:300]}"] * bool(g1_issues)
            + [f"スキーマ：{'、'.join(errors)[:300]}"] * bool(errors)
        )
        return _save(conn, episode_id, "error", msg, review, script, verification, log)
    msg = gates.summarize(verification)
    return _save(conn, episode_id, "script_done", msg, review, script, verification, log)


def readings_record(script: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    """台本で使った古典の一節の日本語（M8b）：訳の ID・種類・表示・指紋。

    説明欄の「試訳」の明記や、元の訳の出典に使う（M6）。
    """
    used = {}
    for ch in script["chapters"]:
        for seg in ch["segments"]:
            if seg["kind"] == "quote" and seg.get("translation"):
                cid = seg["visual"]["ref"]
                r = data.readings.get(cid)
                if r is not None:
                    pk = data.candidates.get(cid, {}).get("passage_key")
                    used[cid] = {**r.row(), "passage_key": pk}
    return {"used": used}


def findings_record(script: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    """使った研究の一文と、その書誌（説明欄の「この動画で使った研究・データ」と、あとで確かめるため）。"""
    used = []
    for ch in script["chapters"]:
        for fid in ch.get("findings", []):
            f = data.findings.get(fid)
            if f is None:
                continue
            used.append(
                {
                    "finding_id": fid,
                    "chapter_id": ch["chapter_id"],
                    "text_sha": f["text_sha"],
                    "source_label": f["source_label"],
                    "citation": f["citation"],
                    "license": f["license"],
                    "replication": f["replication"],
                    "checked_by": f["checked_by"],
                }
            )
    return {"used": used, "issues": list(data.finding_issues)}


def facts_record(script: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    """使った背景の事実と、その出典（説明欄の「背景の出典」と、あとで確かめるため）。"""
    used = []
    for ch in script["chapters"]:
        for fid in ch.get("facts", []):
            f = data.facts.get(fid)
            if f is None:
                continue
            used.append(
                {
                    "fact_id": fid,
                    "chapter_id": ch["chapter_id"],
                    "text_sha": text_sha(f.text_ja),
                    "status": f.status,
                    "checked_by": f.checked_by,
                    "sources": [
                        {
                            k: s.get(k)
                            for k in (
                                "role",
                                "kind",
                                "title",
                                "url",
                                "locator",
                                "license",
                                "credit",
                            )
                        }
                        for s in data.fact_sources.get(fid, [])
                    ],
                }
            )
    return {"used": used, "issues": list(data.fact_issues)}


def refs_record(script: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    """使った昔の辞書の語釈・時代の解釈と、その資料（説明欄の出典と、あとで確かめるため）。"""
    used = []
    for ch in script["chapters"]:
        for rid in ch.get("refs", []):
            r = data.refs.get(rid)
            if r is None:
                continue
            used.append(
                {
                    "ref": rid,
                    "chapter_id": ch["chapter_id"],
                    "ref_id": r["ref_id"],
                    "text_sha": r["text_sha"],
                    "credit": r["ref_credit"],
                    "locator": r["locator"],
                    "pid": r.get("ref_pid"),
                    "license": r["license"],
                    "checked_by": r.get("checked_by"),
                    "notation_changed": bool(r.get("display_text")),
                }
            )
    return {"used": used, "issues": list(data.ref_issues)}


def _save(
    conn: sqlite3.Connection,
    episode_id: str,
    state: str,
    msg: str,
    review: bool,
    script: dict[str, Any] | None,
    verification: dict[str, Any],
    log: Callable[[str], None],
) -> ScriptResult:
    with conn:
        # 背景の事実の使用履歴（同じ事実を直近10回で繰り返さないため）は、台本ができた回だけ
        conn.execute("DELETE FROM fact_usage WHERE episode_id = ?", (episode_id,))
        if state == "script_done" and script:
            conn.executemany(
                "INSERT INTO fact_usage(episode_id, chapter_id, fact_id) VALUES (?, ?, ?)",
                [
                    (episode_id, ch["chapter_id"], fid)
                    for ch in script["chapters"]
                    for fid in ch.get("facts", [])
                ],
            )
        conn.execute(
            "UPDATE episodes SET state = ?, state_msg = ?, review_required = ?, "
            "script_json = COALESCE(?, script_json), verification_json = ? WHERE episode_id = ?",
            (
                state,
                msg,
                int(review),
                json.dumps(script, ensure_ascii=False) if script else None,
                gates.dumps(verification),
                episode_id,
            ),
        )
    log(f"{episode_id}：{state}（{msg}）")
    return ScriptResult(episode_id, state, msg, review, script, verification)


def render(script: dict[str, Any], resolver: Resolver) -> list[str]:
    """確認用に、プレースホルダを差し込んだ台本を行の並びにする。"""
    try:
        title = resolver.resolve(script["title"])
    except KeyError:
        title = script["title"]
    lines = [f"# {title}（{script['episode_id']}・形式{script['format']}）"]
    for ch in script["chapters"]:
        lines.append(f"\n## {ch['chapter_id']} {ch['title']}（目安 {ch['target_sec']}秒）")
        for seg in ch["segments"]:
            try:
                text = resolver.resolve(seg["text"])
            except KeyError as e:
                text = f"{seg['text']}  ※解決できない：{e}"
            if seg["kind"] == "quote" and seg.get("translation"):
                # 古典の一節（M8b）：画面は原文、読み上げは日本語。表示はコードが付ける
                tr = seg["translation"]
                shown = f"表示：{tr['label']}" if tr["label"] else "表示なし"
                head = f"一節｜画面は原文・読みは日本語｜{shown}｜{tr['ref']}"
                lines.append(f"  【{head}】「{text}」")
                c = resolver.candidates.get(seg["visual"]["ref"])
                if c is not None:
                    lines.append(f"      原文：{c['quote_text']}")
            elif seg["kind"] == "quote":
                how = (
                    "原文を読む" if seg.get("read_as") == "original" else "画面は原文・読みは現代語"
                )
                lines.append(f"  【一節｜{how}】「{text}」")
            elif seg["kind"] == "stat":
                lines.append(f"  【統計】{text}")
            elif seg["kind"] == "transition":
                lines.append(f"  【章タイトル】{text}")
            elif seg.get("facts") or seg.get("refs") or seg.get("findings"):
                tags = []
                if seg.get("facts"):
                    tags.append(f"背景｜{'・'.join(seg['facts'])}")
                if seg.get("refs"):
                    tags.append(f"資料｜{'・'.join(seg['refs'])}")
                if seg.get("findings"):
                    tags.append(f"研究｜{'・'.join(seg['findings'])}")
                lines.append(f"  【{'】【'.join(tags)}】{text}")
            else:
                lines.append(f"  {text}")
        if ch["chapter_id"] == script["human_take"]["chapter_id"]:
            lines.append("  【人の一言】（確認のときに入れる。省略もできる）")
    if script.get("comment_prompt"):
        lines.append(f"\nコメントへの問いかけ：{script['comment_prompt']}")
    used = list(dict.fromkeys(f for ch in script["chapters"] for f in ch.get("facts", [])))
    if used:
        lines.append("\n背景の事実（確認済みの文。語りがこれから外れていないか見る）：")
        for fid in used:
            f = resolver.facts.get(fid)
            lines.append(f"  {fid}：{f.text_ja if f else '（使えなくなった事実）'}")
    refs = list(dict.fromkeys(r for ch in script["chapters"] for r in ch.get("refs", [])))
    if refs:
        lines.append("\n昔の辞書の語釈・時代の解釈（資料のまま。画面では出典とページを出す）：")
        for rid in refs:
            r = resolver.refs.get(rid)
            if r is None:
                lines.append(f"  {rid}：（使えなくなった資料）")
                continue
            lines.append(f"  {rid}：「{r['text']}」（{r['ref_credit']}　{r['locator']}）")
            if r.get("display_text"):
                lines.append(f"      画面の表記：「{r['display_text']}」（表記を改めた）")
            if r.get("reading"):
                lines.append(f"      読み上げ：{r['reading']}")
    fns = list(dict.fromkeys(f for ch in script["chapters"] for f in ch.get("findings", [])))
    if fns:
        lines.append(
            "\n研究の一文（台帳の文。語りが限界を落としていないか、"
            "調べた人より広く言っていないかを見る）："
        )
        for fid in fns:
            f = resolver.findings.get(fid)
            if f is None:
                lines.append(f"  {fid}：（使えなくなった研究）")
                continue
            who = (
                "本文で確かめてある"
                if f.get("status") == "verified"
                else "AI が確かめた。承認の前にオーナーか任せた確かめが確かめる：koten sources todo"
            )
            lines.append(f"  {fid}（{who}）：{f['source_label']}「{f['claim_ja']}」")
            rep = REPLICATION_JA.get(f.get("replication") or "", f.get("replication") or "")
            lines.append(f"      調べた人：{f['population_ja']}　追試：{rep}")
            if f.get("limits_ja"):
                lines.append(f"      限界：{f['limits_ja']}")
            if f.get("effect_ja"):
                lines.append(f"      効果の大きさ：{f['effect_ja']}")
            lines.append(f"      書誌：{f['citation']}")
    return lines
