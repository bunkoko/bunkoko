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

章だけの書き直し（rewrite。koten script --rewrite）：保存した台本のうち、注文のある章だけを、
いまの語りと注文を見せて書き直させる。ほかの章は検査だけを通して今の語りのまま残し（今の決まりに
合わなければ、その問題を渡して書き直させる）、画面の文字・説明欄・記録は全部を作り直す。

状態の確かめ（_check_runnable）・G5/G2/G4（_early_gates）・台本ができたあとの確かめ（_finish：
G6・尺・記録・スキーマ）・保存（_save）は run.py の A〜D と同じ関数（episode list・M6・承認が同じに
読む。A〜D とずれないように）。
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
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
    END_TRIM,
    headline_issues,
    quoted_names,
    repeats_quote,
    s_chapter_issues,
    s_script_issues,
)
from koten.script.s_judge import SJudge
from koten.script.s_layers import description_lines, screen_items
from koten.script.s_listener import CAT_PREFIX, is_listener, plan_slots
from koten.script.s_polish import YOMIYASU_VERSION, SPolisher
from koten.script.s_writer import (
    S_FALLBACK_QUESTION,
    Again,
    SChapterDraft,
    SWriter,
    _previous,
    _resolved,
    _seconds,
    drafted_comment,
    drafted_title,
)
from koten.script.writer import ScriptConfig
from koten.senjin import SenjinError
from koten.shortlines import OPTIONAL_KINDS, ShortLinesError
from koten.why import is_why, made_from_file

MIN_PLAN_VERSION = "1.6"  # 対処法 3 つと答えをまとめる章のある企画（版 1.6）から台本を作る
SHORT_TODO = "uv run koten short todo --episode latest"
SENJIN_HINT = "uv run koten senjin list で確かめるか、企画を作り直す"
POLISH_TRIES = 2  # 推敲した章が検査か判定役で止まったら、問題を渡して 1 回だけ直し直させる
MSG_ISSUES = 3  # 止めたときの状態の文に入れる問題の数
# 章を今の語りのまま残すとき、一緒に残す視聴の注意の頭（題ははじめの章、問いかけはおわりの章が書く）
KEPT_NOTES = {"opening": ("仮のタイトル",), "ending": ("問いかけ",)}
QUOTED = re.compile(r"「([^「」]{8,})」")  # 前の章の言葉を引いたと見る「」（短い言葉は見ない）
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


def read_orders(path: Path, episode_id: str) -> dict[str, list[str]]:
    """章ごとの注文のファイル（koten script --rewrite）を読む。形は
    {"episode_id": 回の ID, "chapters": {章の ID: ["直してほしい所", …]}}。違えば断る。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ScriptStateError(f"注文のファイル {path} を読めません（{e}）") from e
    if not isinstance(raw, dict) or raw.get("episode_id") != episode_id:
        raise ScriptStateError(f"注文のファイル {path} は {episode_id} のものではありません")
    chapters = raw.get("chapters")
    if not isinstance(chapters, dict) or not all(
        isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v)
        for v in chapters.values()
    ):
        raise ScriptStateError(
            f"注文のファイル {path} の chapters には、章の ID ごとに、直してほしい所を並べて書く"
        )
    if not chapters:
        raise ScriptStateError(f"注文のファイル {path} に、書き直す章がありません")
    return chapters


def _told(chapters: Sequence[dict[str, Any]]) -> str:
    """章の語りの文（記号のまま。見出し・引用・猫の言葉は除く）。"""
    return "\n".join(
        s.get("text") or "" for c in chapters for s in c["segments"] if s["kind"] == "narration"
    )


def _stale_quotes(
    chapter: dict[str, Any], before: Sequence[dict[str, Any]], after: Sequence[dict[str, Any]]
) -> list[str]:
    """章（chapter）が「」で引いた言葉のうち、書き直した章から消えたもの（はじめの章の問いを、
    答えをまとめる章が引いているとき など）。before は書き直した章の前の語り、after は今の語り。"""
    old, new = _told(before), _told(after)
    quoted = [q.rstrip(END_TRIM) for q in QUOTED.findall(_told([chapter]))]
    return [q for q in dict.fromkeys(quoted) if q in old and q not in new]


def _stale_issue(quote: str) -> str:
    return (
        f"「{quote}」と引いているが、前の章を書き直したので、その言葉はもう無い。前の章までの"
        "語りに今ある言葉で言い直す"
    )


def _still_quoted(chapter: dict[str, Any], gone: Sequence[str]) -> list[str]:
    """消えた言葉（gone）のうち、章がまだ「」で引いているもの。"""
    told = _told([chapter])
    return [q for q in gone if f"「{q}" in told]


def _saved_drafts(
    episode_id: str,
    script: dict[str, Any] | None,
    plan: dict[str, Any],
    ordered: Collection[str],
) -> dict[str, SChapterDraft]:
    """保存した台本の章を、書き手が書いた形に戻したもの（章の ID → 章）。画面の文字は持たない
    （あとで作り直す）。長さの目安は企画の今の数、猫の言葉は企画の今の置き場所のものだけ。
    章だけを書き直せないとき（台本が無い・企画の章と合わない・注文の章が無い）は断る。"""
    if not script:
        raise ScriptStateError(
            f"{episode_id} の台本がまだありません（先に uv run koten script --episode latest）"
        )
    want = [(c["chapter_id"], c["role"]) for c in plan["chapters"]]
    if [(c["chapter_id"], c["role"]) for c in script["chapters"]] != want:
        raise ScriptStateError(
            f"{episode_id} の台本と企画の章が合いません"
            "（uv run koten script --episode latest --force で、全部を作り直す）"
        )
    if not ordered:
        raise ScriptStateError("書き直す章がありません")
    if unknown := [c for c in ordered if c not in dict(want)]:
        raise ScriptStateError(f"{episode_id} に無い章です：{'、'.join(unknown)}")
    slots = plan_slots(plan)
    out = {}
    for ch, spec in zip(script["chapters"], plan["chapters"], strict=True):
        cid, role = ch["chapter_id"], ch["role"]
        chapter = {k: v for k, v in ch.items() if k != "screen"}
        chapter["target_sec"] = _seconds(spec, 0, 0)[0]
        chapter["segments"] = [
            s for s in ch["segments"] if not is_listener(s) or s["slot"] in slots.get(cid, ())
        ]
        out[cid] = SChapterDraft(
            chapter,
            episode_title=script["title"] if role == "opening" else "",
            comment_prompt=(script.get("comment_prompt") or "") if role == "ending" else "",
        )
    return out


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
    rewrite: Mapping[str, Sequence[str]] | None = None,
    log: Callable[[str], None] = lambda _: None,
    now: datetime | None = None,
) -> ScriptResult:
    """rewrite（章の ID → 直してほしい所）を渡すと、保存した台本の、その章だけを書き直す。"""
    # 1. 回・形式・状態・企画の版（だめなら状態を変えずに断る）
    row = conn.execute(
        "SELECT state, format, plan_json, script_json, verification_json FROM episodes "
        "WHERE episode_id = ?",
        (episode_id,),
    ).fetchone()
    if row is None:
        raise ScriptStateError(f"{episode_id} という回はありません")
    if row["format"] != "S":
        raise ScriptStateError(f"{episode_id} は形式 S の回ではありません（形式 {row['format']}）")
    plan = json.loads(row["plan_json"])
    if is_why(plan):
        raise ScriptStateError(made_from_file(plan))
    _check_runnable(episode_id, row["state"], force or rewrite is not None)
    version = str(plan.get("schema_version") or "")
    if _version(version) < _version(MIN_PLAN_VERSION):
        worry = plan["worries"][0]["worry_id"]
        raise ScriptStateError(
            f"企画が古い版（{version}）。uv run koten plan --worry {worry} で作り直す"
        )
    old_script = json.loads(row["script_json"] or "null") if rewrite is not None else None
    old_checks = json.loads(row["verification_json"] or "{}") if rewrite is not None else {}
    saved: dict[str, SChapterDraft] = {}  # 保存した台本の章（章だけを書き直すとき）
    if rewrite is not None:
        cat = plan.get("listener") if listener is None else listener
        saved = _saved_drafts(episode_id, old_script, {**plan, "listener": cat}, rewrite)

    verification = _start(writer.llm.name, judge.llm.name, now)

    def error(msg: str, review: bool = False) -> ScriptResult:
        if rewrite is None:
            return _save(conn, episode_id, "error", msg, review, None, verification, log)
        # 章だけの書き直しが止まったら、回の状態も前の台本も記録も変えない（前の台本で先へ進める）
        log(f"{episode_id}：書き直しが止まった（前の台本のまま。{msg}）")
        return ScriptResult(episode_id, "error", msg, review, None, verification)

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
        # 安全・ライセンス・再使用の間隔の止めは、章だけの書き直しでも回を止める（前の台本でも
        # 声と動画へ進ませない）
        return _save(conn, episode_id, "error", msg, False, None, verification, log)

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

    # 題と問いかけは A〜D の決まりに加えて、章の見出しと同じ決まり（数字・数の言い方・研究と調査の
    # 言葉・効き目を入れない。s_checks.headline_issues）で見る
    def title_problems(title: str) -> list[str]:
        bad = gates.title_issues(title, data)
        if title:
            # 引用した最近の人の名前と言葉を、動画を見せるための看板にしない（docs/sayings.md）
            bad += headline_issues(title, "タイトル", sorted(quoted_names(data)))
            if repeats_quote(title, data):
                bad.append("タイトルに、引用した言葉を入れない")
        return bad

    def question_problems(question: str) -> list[str]:
        return gates.question_issues(question, data, categories) + headline_issues(
            question, "問いかけ"
        )

    def word_problems(draft: SChapterDraft) -> list[str]:
        """動画のタイトル案（はじめの章）と、コメントへの問いかけ（おわりの章）の問題。書き手に
        伝えて直させるが、直らなくても回は止めない（仮の題・決まった問いにする）。"""
        role = draft.chapter["role"]
        if role == "opening":
            return title_problems(draft.episode_title)
        if role == "ending":
            question = draft.comment_prompt
            return question_problems(question) if question else ["問いかけ（comment_prompt）が無い"]
        return []

    def clashes(chapter: dict[str, Any], later: Sequence[dict[str, Any]]) -> list[str]:
        """この章のせいで、あとの書き直さない章が検査に当たるようになる所（同じ言い方の繰り返し）。
        書き手に伝えて、この章のほうを直させる（直らなければ、あとの章を書き直して進む）。"""
        out = []
        for i, c in enumerate(later):
            if s_chapter_issues(c, data, previous=[*done, *later[:i]]):
                continue  # この章が無くても当たる章は、どのみち書き直す
            bad = s_chapter_issues(c, data, previous=[*done, chapter, *later[:i]])
            out += [
                f"変えない、あとの章（{c['chapter_id']}）とぶつかるので、この章のほうを変える：{x}"
                for x in bad
            ]
        return out

    def attempt(
        chapter: dict[str, Any], again: Again, feedback: list[str], gone: Sequence[str] = ()
    ) -> tuple[SChapterDraft, list[str], list[str], str | None]:
        """（版, 検査の問題, 判定役の問題, 長さの問題）。検査と判定役が通った版があれば、残った問題
        （長さ・題や問いかけやあとの章とのぶつかり）のいちばん少ない版（同じなら新しいほう）。
        書き直しでは、止まった版の語りも書き手に見せる（良い所を残せるように）。gone は、前の章の
        書き直しで消えた言葉（書き直した版でも引いていれば、直させる）。"""
        previous_text = _previous(done, resolver)
        passed: tuple[SChapterDraft, list[str], list[str], str | None] | None = None
        fewest = 0
        for n in range(cfg.retries + 1):
            draft = writer.write_chapter(
                chapter, data, previous=list(done), feedback=feedback, again=again
            )
            # 読めなかった答えは、その問題だけを伝える（要る記号が無いなどの話にしない）
            checks = draft.issues or s_chapter_issues(draft.chapter, data, previous=list(done))
            length, words = None, []
            if not draft.issues:
                length = chapter_length_issue(draft.chapter, resolver, cfg, over=cfg.s_length_over)
                words = word_problems(draft) + clashes(draft.chapter, again.later)
                words += [_stale_issue(q) for q in _still_quoted(draft.chapter, gone)]
                again = replace(again, now=draft)
            judged = [] if checks else judge.judge(draft.chapter, data, previous_text=previous_text)
            if not checks and not judged:
                left = (length is not None) + bool(words)
                if passed is None or left <= fewest:
                    passed, fewest = (draft, [], [], length), left
                if not left:
                    break
            feedback = checks + ([length] if length else []) + words + judged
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

    def keep(draft: SChapterDraft) -> None:
        """保存した台本の章を、今の語りのまま使う。推敲の記録と視聴の注意も、前のものを残す。"""
        cid, role = draft.chapter["chapter_id"], draft.chapter["role"]
        records = (old_checks.get("polish") or {}).get("chapters") or []
        polished_log.extend(x for x in records if x["chapter_id"] == cid)
        heads = (f"{cid} は", *KEPT_NOTES.get(role, ()))
        notes = (old_checks.get("viewing") or {}).get("issues") or []
        viewing.extend(x for x in notes if x.startswith(heads))
        was = next(c for c in (old_script or {})["chapters"] if c["chapter_id"] == cid)
        for seg in was["segments"]:
            if is_listener(seg) and seg not in draft.chapter["segments"]:
                viewing.append(
                    f"{cid} は猫の言葉「{seg['text']}」を外した"
                    "（すぐあとの語りが、その言葉への返事のまま残っていないか読む）"
                )
        if x := chapter_length_issue(draft.chapter, resolver, cfg, over=cfg.s_length_over):
            length_notes.append(f"{cid}：{x}")
        kept.append(cid)
        log(f"  {cid}：今の語りのまま")

    kept: list[str] = []  # 今の語りのまま残した章
    failed: dict[str, str] = {}  # 注文どおりに書き直せなかった章 → わけ
    ids = [c["chapter_id"] for c in data.plan["chapters"]]
    for i, chapter in enumerate(data.plan["chapters"]):
        cid, role = chapter["chapter_id"], chapter["role"]
        orders = list((rewrite or {}).get(cid, ()))
        broken: list[str] = []  # 今の語りの、今の決まりに合わない所
        gone: list[str] = []
        if cid in saved:
            redone = [saved[c].chapter for c in ids[:i] if c not in kept]
            gone = _stale_quotes(saved[cid].chapter, redone, done)
            broken = s_chapter_issues(saved[cid].chapter, data, previous=list(done))
            broken += [_stale_issue(q) for q in gone]
            if not broken and not orders:
                keep(saved[cid])
                drafts.append(saved[cid])
                done.append(saved[cid].chapter)
                continue
            if not orders:
                why = "、".join(broken)[:120]
                log(f"  {cid}：今の語りが今の決まりに合わないので書き直す（{why}）")
        later = [saved[c].chapter for c in ids[i + 1 :] if c in saved and c not in (rewrite or {})]
        again = Again(now=saved.get(cid), orders=orders, later=later)
        draft, checks, judged, length = attempt(chapter, again, broken, gone)
        if checks or judged:
            where = f"{cid}（{role}）"
            why = f"{where}：{'、'.join((checks or judged)[:MSG_ISSUES])}"
            if orders and not broken:
                # 今の語りは今の決まりに合うので、この章だけ残して、ほかの章の書き直しを生かす
                failed[cid] = why
                viewing.append(f"{cid} は注文どおりに書き直せず、前の語りのまま（{why[:120]}）")
                log(f"  {cid}：注文どおりに書き直せなかった（{why[:120]}）")
                keep(saved[cid])
                drafts.append(saved[cid])
                done.append(saved[cid].chapter)
                continue
            # 直らない章があれば回を止める（章を外して進めない。残りの章は書かせない）
            verification["G1"] = gates._gate([f"{where}：{x}" for x in checks])
            verification["G3"] = gates._gate([f"{where}：{x}" for x in judged])
            log(f"  {cid}：検査・判定役の問題が直らないので止めます")
            return error(why)
        if length:
            length_notes.append(f"{cid}：{length}")
            log(f"  {cid}：長さは書き直しても目安に収まらなかった（注にして進む）")
        if polisher is not None:
            polish(draft, length)
        if stay := _still_quoted(draft.chapter, gone):
            viewing.append(
                f"{cid} は、前の章の書き直しでもう無くなった言葉「{'」「'.join(stay)}」を"
                "引いたまま（今の前の章の言葉で言い直すように、注文を付けて書き直す）"
            )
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
    if rewrite is not None:
        if len(kept) == len(ids):  # どの章も書き直せなかった
            return error("、".join(failed.values()))
        asked = {c: list(x) for c, x in rewrite.items()}
        verification["rewrite"] = {"orders": asked, "kept": kept, "failed": failed}

    # 5. 台本にまとめる
    script = writer.assemble(data, drafts)
    if bad := s_script_issues(script["chapters"]):
        verification["G1"] = gates._gate(bad)
        return error("、".join(bad))
    for ch in script["chapters"]:
        ch["screen"] = screen_items(ch, data)
    script["description"] = description_lines(script, data)
    if bad := title_problems(drafted_title(drafts)):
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
        if ids[-1] in kept:  # おわりの章が今のままなら、問いかけも前に推敲したもの
            rec = (old_checks.get("polish") or {}).get("question")
        else:
            script["comment_prompt"], rec = polish_question(question)
        if rec:
            verification["polish"]["question"] = rec
    verification["G1"] = gates._gate([])
    verification["G3"] = gates._gate([])
    review, errors = _finish(
        script,
        data,
        resolver,
        cfg,
        verification,
        viewing=list(dict.fromkeys(viewing)),
        length_notes=length_notes,
        records={"facts": facts_record, "findings": findings_record},
    )
    if errors:
        return error(f"スキーマ：{'、'.join(errors)[:300]}", review)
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
