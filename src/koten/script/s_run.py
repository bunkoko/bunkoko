"""形式 S（統計から考える回）の台本づくりの流れ（段3-2）：planned → script_done（だめなら error）。

1. 回・形式・状態・企画の版を確かめる（だめなら ScriptStateError。状態は変えない）。例え話の
   人物の無い企画は、ここで台帳から選んで企画に書き足す（recent_personas。2026-12-20 オーナー）。
   入り方の無い企画は、入り方だけを直前の回と違うものから選んで書き足す（順は昔と比べてから今の
   まま。章は並べ替えない。recent_layouts。2026-12-20 オーナー 質問2）
2. 台本で使うデータを読み（config の短い言い方・先人・的も）、G5（安全）・G2（ライセンス）・
   G4（再使用間隔）を確かめる（今の A〜D と同じ。だめなら error）
3. AI を呼ぶ前の止め（あるものをまとめて 1 度に出す）：企画の統計か研究が使えなくなった（無い・
   使えない。企画の作り直し）・短い言い方の元の行が台帳に無い（git pull か企画の作り直し）・
   確かめた短い言い方がまだ無いか元の文が変わった（short todo）・物語の章のあらすじ・人物の
   状況の行が台帳に無いか使えない（story draft。段3-4）。文が変わっただけの注は止めず、
   G6 の人の確かめに回す（A〜D と同じ。あらすじ・状況はログの注）。先人の行の問題は止めない
   （その章は先人なしで書く。Ruling R17。その先人の短い言い方も要らない）
4. 章ごとに（企画の章の順）、書き手（s_writer）→ プログラムの検査（s_checks）→ 長さ → 判定役
   （s_judge。検査の問題が無いときだけ）。問題があれば次の回に渡して書き直させる（1 + retries 回
   まで）。検査か判定役の問題が直らなければ回を error にする（章を外して進めない）。長さだけが
   残ったら注にして進む。書き直しで検査か判定役に止められたら、通った前の版に戻す（悪くしない）
5. 台本にまとめ、回をまたぐ検査・画面の文字（章の screen）・説明欄（description）・題と問いかけ・
   G6・長さの見積もり・研究と事実の記録・スキーマを通して script_done で保存する

状態の確かめ（_check_runnable）・G5/G2/G4（_early_gates）・台本ができたあとの確かめ（_finish：
G6・尺・記録・スキーマ）・保存（_save）は run.py の A〜D と同じ関数（episode list・M6・承認が同じに
読む。A〜D とずれないように）。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection
from datetime import datetime
from pathlib import Path
from typing import Any

from koten.llm import LLMError
from koten.plan.layout import (
    LayoutError,
    choose_opening,
    has_question,
    layout_line,
    normalize_layout,
)
from koten.plan.persona import (
    PersonaError,
    choose_persona,
    current_name,
    load_personas,
    persona_line,
)
from koten.plan.planner import ACTIVE_STATES
from koten.plan.targets import TargetsError
from koten.sayings import SayingsError
from koten.script import gates
from koten.script.data import EpisodeData
from koten.script.placeholders import is_saying
from koten.script.run import (
    ScriptResult,
    ScriptStateError,
    _check_runnable,
    _early_gates,
    _finish,
    _save,
    _start,
    chapter_length_issue,
    facts_record,
    findings_record,
)
from koten.script.s_checks import (
    headline_issues,
    quoted_names,
    repeats_quote,
    s_chapter_issues,
    s_script_issues,
)
from koten.script.s_judge import SJudge
from koten.script.s_layers import description_lines, screen_items
from koten.script.s_listener import CAT_PREFIX, is_listener
from koten.script.s_polish import YOMIYASU_VERSION, SPolisher
from koten.script.s_writer import (
    S_FALLBACK_QUESTION,
    SChapterDraft,
    SWriter,
    _previous,
    _resolved,
    drafted_comment,
    drafted_title,
)
from koten.script.writer import ScriptConfig
from koten.senjin import SenjinError
from koten.shortlines import OPTIONAL_KINDS, ShortLinesError

MIN_PLAN_VERSION = "1.6"  # 対処法 3 つと答えをまとめる章のある企画（版 1.6）から台本を作る
SHORT_TODO = "uv run koten short todo --episode latest"
SENJIN_HINT = "uv run koten senjin list で確かめるか、企画を作り直す"
POLISH_TRIES = 2  # 推敲した章が検査か判定役で止まったら、問題を渡して 1 回だけ直し直させる
MSG_ISSUES = 3  # 止めたときの状態の文に入れる問題の数
# 短い言い方の確かめの状態（shortlines.line_state）を、止める文と --show で言う言葉
SHORT_STATE_JA = {
    "stale": "元の文が変わった",
    "missing": "まだ無い",
    "no_base": "元の行が台帳に無い",
}


def _version(v: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def _changed(issue: str) -> bool:
    """企画のあとで文が変わっただけの注（「{ID}：企画のあとで…が変わった（今の…を使う）」。M6 の
    承認の止めと同じ分け方）。ほかは使えなくなった（無い・使えない）問題。"""
    return issue.partition("：")[2].startswith("企画のあとで")


def used_short(lines: list[dict[str, str]], senjin: Collection[str]) -> list[dict[str, str]]:
    """短い言い方の行（short_todo の答え）のうち、台本が読むもの。先人の行は、台本で読む先人
    （senjin：オーナーの確かめ済みで台帳にある行の ID。Ruling R5・R6・R17）のものだけ。koten script
    の止めと koten short todo が同じに分ける。"""
    return [m for m in lines if m["kind"] != "senjin" or m["ref_id"] in senjin]


def _needed_short(data: EpisodeData) -> list[dict[str, str]]:
    """回に要るのに確かめ済みでない短い言い方。台本で使わない先人の行（オーナーの確かめ済みでない・
    台帳に無い。Ruling R6・R17）の短い言い方と、無くても台本を書ける種類（OPTIONAL_KINDS。研究の
    「誰に何をしたか」の一文。無い研究は一つの文で話す）は要らない。"""
    lines = used_short(data.short_missing, data.senjin)
    return [m for m in lines if m["kind"] not in OPTIONAL_KINDS]


def short_problems(data: EpisodeData) -> list[str]:
    """回に要るのに確かめ済みでない短い言い方を、直し方ごとの文にする（koten script の止めと
    --show）。元の行が台帳に無い行は git pull か企画の作り直し（short todo は元の行の無い行を扱え
    ない）、まだ無い・元の文が変わった行は short todo。"""
    lines = _needed_short(data)
    gone = [m["short_id"] for m in lines if m["state"] == "no_base"]
    todo = [
        f"{m['short_id']}（{SHORT_STATE_JA.get(m['state'], m['state'])}）"
        for m in lines
        if m["state"] != "no_base"
    ]
    out = []
    if gone:
        worry = data.plan["worries"][0]["worry_id"]
        out.append(
            f"短い言い方の元の行が台帳に無い：{'、'.join(gone)}（git pull で最新にするか、"
            f"行を消したなら uv run koten plan --worry {worry} で作り直す）"
        )
    if todo:
        out.append(f"確かめた短い言い方が足りない：{'、'.join(todo)}（{SHORT_TODO}）")
    return out


def _other_s_plans(conn: sqlite3.Connection, episode_id: str) -> list[dict[str, Any]]:
    """ほかの、取り消していない形式 S の回の企画（新しい順。企画の Planner._recent_plans と同じ
    並び）。読めない企画は飛ばす。"""
    rows = conn.execute(
        f"SELECT plan_json FROM episodes WHERE {ACTIVE_STATES} AND episode_id != ? "
        "ORDER BY created_at DESC, episode_id DESC",
        (episode_id,),
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            plan = json.loads(r[0])
        except (TypeError, ValueError):
            continue
        if isinstance(plan, dict) and plan.get("format") == "S":
            out.append(plan)
    return out


def recent_personas(conn: sqlite3.Connection, episode_id: str) -> list[dict[str, Any] | None]:
    """ほかの、取り消していない形式 S の回の企画の例え話の人物（新しい順。人物の無い企画は None。
    企画の Planner._recent_plans と同じ並び）。読めない企画は飛ばす。"""
    return [p.get("persona") for p in _other_s_plans(conn, episode_id)]


def recent_layouts(conn: sqlite3.Connection, episode_id: str) -> list[dict[str, Any] | None]:
    """ほかの、取り消していない形式 S の回の企画の入り方と順（recent_personas と同じ並び。layout の
    無い企画は None＝今までの形）。"""
    return [p.get("layout") for p in _other_s_plans(conn, episode_id)]


def _swap(value: Any, old: str, new: str) -> tuple[Any, int]:
    """value（台本の入れ子）の中の文字の old を new に替えたものと、替えた数。"""
    if isinstance(value, str):
        return value.replace(old, new), value.count(old)
    if isinstance(value, dict):
        pairs = {k: _swap(v, old, new) for k, v in value.items()}
        return {k: v for k, (v, _) in pairs.items()}, sum(n for _, n in pairs.values())
    if isinstance(value, list):
        items = [_swap(v, old, new) for v in value]
        return [v for v, _ in items], sum(n for _, n in items)
    return value, 0


def rename_persona(
    conn: sqlite3.Connection, config_dir: Path, episode_id: str
) -> tuple[str, str, int]:
    """できている回の例え話の人物の呼び名を、台帳の今の呼び名に合わせる（前の呼び名・今の呼び名・
    台本で替えた数）。AI は呼ばず、企画と台本の呼び名の文字だけを替える。

    台本を替えた回は、声と動画を作り直せるように script_done に戻す。公開した回・取り消した回は
    断る（ScriptStateError）。"""
    row = conn.execute(
        "SELECT state, format, plan_json, script_json FROM episodes WHERE episode_id = ?",
        (episode_id,),
    ).fetchone()
    if row is None:
        raise ScriptStateError(f"{episode_id} という回はありません")
    if row["state"] in ("published", "discarded"):
        raise ScriptStateError(f"{episode_id} は {row['state']} です。呼び名は変えられません")
    plan = json.loads(row["plan_json"])
    persona = plan.get("persona") if row["format"] == "S" else None
    if not persona:
        raise ScriptStateError(f"{episode_id} の企画に例え話の人物がありません")
    old, new = persona["name"], current_name(load_personas(config_dir), persona)
    if old == new:
        return old, new, 0
    persona["name"] = new
    script, count = _swap(json.loads(row["script_json"] or "null"), old, new)
    state = row["state"] if row["state"] in ("planned", "error") or not count else "script_done"
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ?, script_json = ?, state = ?, state_msg = ? "
            "WHERE episode_id = ?",
            (
                json.dumps(plan, ensure_ascii=False),
                json.dumps(script, ensure_ascii=False) if script else row["script_json"],
                state,
                f"例え話の人物の呼び名を替えた（{old} → {new}。元の状態：{row['state']}）",
                episode_id,
            ),
        )
    return old, new, count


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
    listener: bool | None = None,
    polisher: SPolisher | None = None,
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
    _check_runnable(episode_id, row["state"], force)
    plan = json.loads(row["plan_json"])
    version = str(plan.get("schema_version") or "")
    if _version(version) < _version(MIN_PLAN_VERSION):
        worry = plan["worries"][0]["worry_id"]
        raise ScriptStateError(
            f"企画が古い版（{version}）。uv run koten plan --worry {worry} で作り直す"
        )

    verification = _start(writer.llm.name, judge.llm.name, now)

    def error(msg: str) -> ScriptResult:
        return _save(conn, episode_id, "error", msg, False, None, verification, log)

    # 例え話の人物の無い前の企画は、AI を呼ぶ前に企画と同じ選び方で選んで書き足す（--force で
    # 作り直しても同じ人になる。2026-12-20 オーナー 質問3）
    added: list[str] = []  # 書き足したもののログ
    if not plan.get("persona"):
        try:
            plan["persona"] = choose_persona(
                load_personas(config_dir), recent_personas(conn, episode_id)
            )
        except PersonaError as e:
            return error(f"台帳を読めない：{e}")
        added.append(f"  例え話の人物：{persona_line(plan['persona'])}")
    else:  # 台帳の呼び名が変わっていれば、企画の呼び名も合わせる
        try:
            name = current_name(load_personas(config_dir), plan["persona"])
        except PersonaError as e:
            return error(f"台帳を読めない：{e}")
        if name != plan["persona"]["name"]:
            added.append(f"  例え話の人物の呼び名：{plan['persona']['name']} → {name}")
            plan["persona"]["name"] = name
    # 入り方の無い前の企画は、入り方だけを選んで書き足す（順は昔と比べてから今のまま。章は並べ
    # 替えないので、章の ID と付けた事実・語釈は変わらない。2026-12-20 オーナー 質問2）
    if plan.get("layout") is None:
        try:
            plan["layout"] = choose_opening(
                recent_layouts(conn, episode_id), question=has_question(plan)
            )
        except LayoutError as e:
            return error(f"ほかの回の企画の入り方を読めない：{e}")
        added.append(f"  {layout_line(plan['layout'])}（入り方を選んで企画に書き足した）")
    else:
        try:
            normalize_layout(plan["layout"])
        except LayoutError as e:
            return error(str(e))
    # 聞き手の猫の指定（None なら企画のまま）。書き手が読む企画（EpisodeData.load は保存した
    # plan_json を読む）にも届くよう、データを読む前に企画へ書いて保存する
    if listener is not None and plan.get("listener") is not listener:
        plan["listener"] = listener
        added.append(f"  聞き手の猫：{'入れる' if listener else '入れない'}")
    elif listener is not None:
        log(f"  聞き手の猫：{'入れる' if listener else '入れない'}")
    if added:
        with conn:
            conn.execute(
                "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
                (json.dumps(plan, ensure_ascii=False), episode_id),
            )
        for line in added:
            log(line)

    # 2. データと、LLM を呼ぶ前のゲート（今の A〜D と同じ）
    try:
        data = EpisodeData.load(conn, ssd_root, episode_id, config_dir=config_dir)
    except (ShortLinesError, SenjinError, SayingsError, TargetsError, PersonaError) as e:
        return error(f"台帳を読めない：{e}")
    if msg := _early_gates(conn, data, categories, verification, work_episodes, author_episodes):
        return error(msg)

    # 3. AI を呼ぶ前の止め：記号が解けなくなるもの。直し方の違う止めも、まとめて 1 度に出す
    #    （企画の作り直しで直るものを先に）
    stops: list[str] = []
    unusable = [f"統計 {x}" for x in data.stat_issues if not _changed(x)]
    unusable += [f"研究の一文 {x}" for x in data.finding_issues if not _changed(x)]
    if unusable:
        worry = data.plan["worries"][0]["worry_id"]
        stops.append(
            f"企画の記号が使えなくなった：{'、'.join(unusable)}"
            f"（企画を作り直す：uv run koten plan --worry {worry}）"
        )
    stops += short_problems(data)
    story = [x for x in data.story_issues if not _changed(x)]
    if story:
        stops.append(f"物語の材料が使えない：{'、'.join(story)}")
    if stops:
        verification["G1"] = gates._gate(stops)
        return error("；".join(stops))
    for x in data.story_issues:  # 企画のあとで文が変わった行（今の文を使う。止めない）
        log(f"  物語の注：{x}")
    for x in data.senjin_issues:
        log(f"  先人の注：{x}")
    if data.senjin_issues:
        log(f"  （{SENJIN_HINT}）")
    for x in data.saying_issues:
        log(f"  名言の注：{x}")
    if data.saying_issues:
        verification["saying"] = {"issues": list(data.saying_issues)}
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
            checks = draft.issues or s_chapter_issues(draft.chapter, data, previous=list(done))
            length = None
            if not draft.issues:
                length = chapter_length_issue(draft.chapter, resolver, cfg, over=cfg.s_length_over)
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

    polished_log: list[dict[str, Any]] = []  # 章ごとの推敲の記録（verification の polish）

    def polish(draft: SChapterDraft, length: str | None) -> None:
        """検査と判定役を通った章を推敲し、もう一度通った版だけを draft に入れる。"""
        assert polisher is not None
        cid = draft.chapter["chapter_id"]
        previous_text = _previous(done, resolver)
        feedback: list[str] = []
        problem = ""
        try:
            for _ in range(POLISH_TRIES):
                got = polisher.polish(
                    draft.chapter, data, previous_text=previous_text, feedback=feedback
                )
                if got.unreadable:
                    problem = "推敲役の答えを読めなかった"
                    break
                if not got.changes:
                    # 直しがどれも使えなかった（記号を変えた など）のは、直す所が無いのとは違う
                    problem = "、".join(got.dropped)
                    if not problem:
                        polished_log.append({"chapter_id": cid, "state": "unchanged"})
                        log(f"  {cid}：yomiyasu の推敲で直す所は無かった")
                        return
                    feedback = got.dropped
                    continue
                issues = s_chapter_issues(got.chapter, data, previous=list(done))
                after = chapter_length_issue(got.chapter, resolver, cfg, over=cfg.s_length_over)
                if after and not length:  # 推敲で目安の長さから外れた
                    issues = [*issues, after]
                issues = issues or judge.judge(got.chapter, data, previous_text=previous_text)
                if not issues:
                    draft.chapter = got.chapter
                    polished_log.append(
                        {
                            "chapter_id": cid,
                            "state": "polished",
                            "changes": got.changes,
                            "dropped": got.dropped,
                        }
                    )
                    log(f"  {cid}：yomiyasu で推敲した（{len(got.changes)}段落）")
                    return
                problem = "、".join(issues)
                feedback = issues
        except LLMError as e:  # 推敲だけのために、ここまでの章を捨てない
            problem = str(e)
        polished_log.append({"chapter_id": cid, "state": "kept", "problem": problem})
        viewing.append(f"{cid} は推敲の前の語りのまま（{problem[:120]}）")
        log(f"  {cid}：推敲した語りを使えないので、推敲の前の語りのまま（{problem[:120]}）")

    def polish_question(question: str) -> tuple[str, dict[str, str]]:
        """検査を通った問いかけを推敲する。同じ検査で止まる直しは使わず、元の問いかけのまま。"""
        assert polisher is not None
        try:
            got = polisher.polish_question(question, data, previous_text=_previous(done, resolver))
        except LLMError as e:
            return question, {"state": "kept", "problem": str(e)}
        if got.unreadable or got.dropped:
            why = "、".join(got.dropped) or "推敲役の答えを読めなかった"
            return question, {"state": "kept", "problem": why}
        if not got.changes:
            return question, {"state": "unchanged"}
        after = got.changes[0]["after"]
        if bad := question_problems(after):
            return question, {"state": "kept", "problem": "、".join(bad)}
        log("  コメントへの問いかけ：yomiyasu で推敲した")
        return after, {"state": "polished", "before": question, "after": after}

    def question_problems(question: str) -> list[str]:
        return gates.question_issues(question, data, categories) + headline_issues(
            question, "問いかけ"
        )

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
        if polisher is not None:
            polish(draft, length)
        drafts.append(draft)
        done.append(draft.chapter)
        log(f"  {cid} {draft.chapter['title']}（{len(draft.chapter['segments'])}段落）")

    if polisher is not None:
        verification["polish"] = {
            "tool": f"yomiyasu {YOMIYASU_VERSION}",
            "prompt": polisher.prompt,
            "model": polisher.llm.name,
            "chapters": polished_log,
        }

    # 5. 台本にまとめる
    script = writer.assemble(data, drafts)
    if bad := s_script_issues(script["chapters"]):
        verification["G1"] = gates._gate(bad)
        return error("、".join(bad))
    for ch in script["chapters"]:
        ch["screen"] = screen_items(ch, data)
    script["description"] = description_lines(script, data)
    # 題と問いかけは A〜D の決まりに加えて、章の見出しと同じ決まり（数字・数の言い方・研究と調査の
    # 言葉・効き目を入れない。s_checks.headline_issues）で見る
    title = drafted_title(drafts)
    # 引用した最近の人の名前と言葉を、動画を見せるための看板にしない（docs/sayings.md）
    bad = gates.title_issues(title, data)
    bad += headline_issues(title, "タイトル", sorted(quoted_names(data))) if title else []
    if title and repeats_quote(title, data):
        bad.append("タイトルに、引用した言葉を入れない")
    if bad:
        # 直らないタイトル案は使わず、悩みの文を仮のタイトルにする（確認のときに人が直す）
        script["title"] = data.plan["worries"][0]["text"]
        viewing.append(f"仮のタイトルにした（{'、'.join(bad)}）")
    question = drafted_comment(drafts)
    if not question:
        viewing.append("問いかけが無かったので決まった問いにした")
    elif bad := question_problems(question):
        script["comment_prompt"] = S_FALLBACK_QUESTION
        viewing.append(f"問いかけを決まった問いにした（{'、'.join(bad)}）")
    elif polisher is not None:
        script["comment_prompt"], rec = polish_question(question)
        verification["polish"]["question"] = rec
    verification["G1"] = gates._gate([])
    verification["G3"] = gates._gate([])
    review, errors = _finish(
        script,
        data,
        resolver,
        cfg,
        verification,
        viewing=viewing,
        length_notes=length_notes,
        records={"facts": facts_record, "findings": findings_record},
    )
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
            if seg["kind"] == "quote":
                what = "名言" if is_saying(seg) else "物語の一節"
                lines.append(f"  【{what}】「{text}」")
            elif is_listener(seg):
                lines.append(f"  {CAT_PREFIX}{text}")
            else:
                lines.append(f"  {text}")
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
