"""あらすじ・人物の状況・的・この回の筋を、確かめのページのカードにし、押した結果を台帳に書く
（check.py から呼ぶ。段3-4 作業 8。設計 §7.3・§6.12）。

流れ：Mac の `koten sources todo` が、回で使った行のうちまだ確かめていない行の ID（あらすじ・人物の
状況・的）と、この回の筋の行と sha を docs/checks/<回>.json に書く。クラウドの `sources page --todo`
は今の台帳（synopses.csv・scenes.csv・coping_targets.yaml）の文でカードを作り、`sources merge
--todo` が押した結果を台帳に書く。

- 文は直さない。「違う」は、あらすじ・人物の状況なら draft に戻してひとことを note に残し
  （次の `story draft` が書き直しに渡す）、的なら rejected に書き（的の一覧を Claude と直す）、
  この回の筋なら episode_checks.csv に 1 行足す（台本を作り直す）
- 鍵に文の指紋が入る（ページを作ったあとで文が変わった行の押した結果は当たらない）
- 押すのはオーナー（HUMAN_CHECKER）か、オーナーが任せた Claude（DELEGATED_CHECKER。2026-12-10
  オーナー「⑧なども独立したOpusが判断して良い」）。任せた確かめは、オーナーの印の行を書き換えない
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from koten.db import HUMAN_CHECKER
from koten.facts.store import text_sha
from koten.plan.targets import (
    HOWTO_SLOT,
    TARGETS_FILE,
    Target,
    TargetsError,
    accept_targets,
    checked_ok,
    read_targets,
    target_sha,
)
from koten.shortlines import CHECKERS
from koten.sources.check import MergeResult, SourcesError, _day, _key, _text
from koten.story.ledger import (
    DELEGATED_NOTE,
    ISSUE_SEP,
    OWNER_NOTE,
    SCENES_FILE,
    SYNOPSES_FILE,
    StoryError,
    StoryRow,
    read_scenes,
    read_synopses,
    write_story,
)
from koten.story.thesis import (
    EPISODE_CHECKS_FILE,
    EpisodeChecksError,
    episode_checks_text,
    read_episode_checks,
)

# ページの項目の種類（kind）と、下書き（todo_drafts の答え）の部分の名前
STORY_KINDS = ("synopsis", "scene", "target", "thesis")
PART_OF = {"synopsis": "synopses", "scene": "scenes", "target": "targets", "thesis": "thesis"}
NOTE_NEEDED = "違うときは、ひとことを書く"
OWNER_KEPT = "オーナーが確かめた行は変えない"
BACK_TO_DRAFT = (
    "下書きに戻った行なので入れない（Mac で uv run koten story draft のあとで確かめ直す）"
)
# 的の一覧を読む・書くのに要るファイル（任せた確かめの印を一時フォルダで試すとき）
TARGET_FILES = (TARGETS_FILE, "findings.csv", "themes.yaml", "blocked_keywords.yaml")


def story_key(part: str, row_id: str, text: str) -> str:
    """あらすじ（part "synopsis"）・人物の状況（"scene"）の鍵：ID と文の指紋。"""
    return _key(part, row_id, text_sha(text))


def target_key(target_id: str, sha: str) -> str:
    """的の鍵：的の鍵と target_sha（文・提案・確かめ方の形のどれかが変われば変わる）。"""
    return _key("target", target_id, sha)


def thesis_key(episode_id: str, sha: str) -> str:
    """この回の筋の鍵：回の ID と筋の sha（thesis_card）。"""
    return _key("thesis", episode_id, sha)


# --- ページの材料 -----------------------------------------------------------------------


def _story_part(kind: str, r: StoryRow, entry: Mapping[str, Any]) -> dict[str, Any]:
    from koten.script.gates import split_sentences  # gates → data → ledger の輪を避ける

    sentences = split_sentences(r.text_ja) if r.text_ja else []
    return {
        "kind": kind,
        "id": r.row_id,
        "title": str(entry.get("title") or ""),
        "author": str(entry.get("author") or ""),
        "quote": str(entry.get("quote") or ""),
        "form": r.kind,
        "text_ja": r.text_ja,
        "sentences": [
            {"text": s, "evidence": list(ev)} for s, ev in zip(sentences, r.evidence, strict=True)
        ],
        "windows": r.windows,
        "state": r.state,
    }


def _target_part(t: Target, forms: tuple[str, ...]) -> dict[str, Any]:
    proposals = [{"text": t.untested, "tested": ""}] if t.untested else []
    proposals += [{"text": x.text, "tested": x.finding} for x in t.tested]
    return {
        "kind": "target",
        "id": t.target_id,
        "sha": target_sha(t, forms),
        "target": t.target,
        "questions": [f"{q.first}。{q.second}。" for q in t.questions],
        "answer": t.answer,
        "proposal": proposals,
        "why": t.why,
        "howto": [f.replace(HOWTO_SLOT, t.howto_note) for f in forms],
        "heading": t.study_heading,
    }


def _thesis_part(episode_id: str, th: Any) -> dict[str, Any]:
    lines = th.get("lines") if isinstance(th, Mapping) else None
    sha = th.get("sha") if isinstance(th, Mapping) else None
    ok = (
        episode_id
        and isinstance(sha, str)
        and sha
        and isinstance(lines, list)
        and all(
            isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
            for x in lines
        )
    )
    if not ok:
        raise SourcesError(
            "この回の筋の形が違う（Mac で uv run koten sources todo --episode latest を作り直す）"
        )
    return {"kind": "thesis", "id": episode_id, "sha": sha, "lines": [list(x) for x in lines]}


def story_todo_parts(
    todo: Mapping[str, Any], config_dir: Path, *, undecided_only: bool = False
) -> dict[str, list[dict[str, Any]]]:
    """todo（koten sources todo の JSON）の synopses・scenes・targets・thesis から、今の台帳
    （synopses.csv・scenes.csv・coping_targets.yaml）の文でページの材料を作る。この回の筋は todo の
    行と sha のまま（クラウドには企画が無い）。台帳に無い ID があれば SourcesError（git pull して
    いない）。

    undecided_only（ページを作るとき）：todo を書いたあとで決まった行は入れない。確かめ済みの
    あらすじ・人物の状況（owner_ok）と下書きに戻った行、確かめ済みの的（checked_ok）、todo の sha
    に「合っている」か「違う」が押されたこの回の筋（任せた確かめのあとのオーナーのページに、決まった
    行を出さない）。押した結果を書くとき（merge）は、決まった行も入れる（古いページの押しを照らす）。
    """
    out: dict[str, list[dict[str, Any]]] = {p: [] for p in PART_OF.values()}
    missing: list[str] = []
    for kind, part, read in (
        ("synopsis", "synopses", read_synopses),
        ("scene", "scenes", read_scenes),
    ):
        entries = [x if isinstance(x, Mapping) else {"id": x} for x in todo.get(part) or []]
        if not entries:
            continue
        try:
            ledger = read(config_dir)
        except StoryError as e:
            raise SourcesError(f"あらすじ・人物の状況の台帳を読めない：{e}") from e
        for x in entries:
            rid = str(x.get("id") or "").strip()
            if (r := ledger.get(rid)) is None:
                missing.append(rid)
            elif not (undecided_only and (r.owner_ok or r.status == "draft")):
                out[part].append(_story_part(kind, r, x))
    tids = [str(x).strip() for x in todo.get("targets") or []]
    if tids:
        try:
            ts = read_targets(config_dir)
        except TargetsError as e:
            raise SourcesError(f"的の一覧を読めない：{e}") from e
        for tid in tids:
            if (t := ts.get(tid)) is None:
                missing.append(tid)
            elif not (undecided_only and checked_ok(t, ts.howto_forms)):
                out["targets"].append(_target_part(t, ts.howto_forms))
    if todo.get("thesis"):
        th = _thesis_part(str(todo.get("episode_id") or ""), todo["thesis"])
        if not (undecided_only and _thesis_pressed(config_dir, th["id"], th["sha"])):
            out["thesis"].append(th)
    if missing:
        raise SourcesError(
            f"台帳に無い行があります（{'・'.join(missing)}）：git pull してから作り直す"
        )
    return out


def _thesis_pressed(config_dir: Path, episode_id: str, sha: str) -> bool:
    """この回の筋の今の答え（いちばん下の行）が、この sha への「合っている」か「違う」か。"""
    try:
        row = read_episode_checks(config_dir).get(episode_id)
    except EpisodeChecksError as e:
        raise SourcesError(f"この回の筋の台帳を読めない：{e}") from e
    return row is not None and row["thesis_sha"] == sha


def _keyed(parts: Mapping[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """（鍵, 種類, 部分の dict）を、あらすじ → 人物の状況 → 的 → この回の筋の順に。"""
    for kind in STORY_KINDS:
        for d in parts.get(PART_OF[kind]) or []:
            if kind in ("synopsis", "scene"):
                yield story_key(kind, d["id"], d["text_ja"]), kind, d
            elif kind == "target":
                yield target_key(d["id"], d["sha"]), kind, d
            else:
                yield thesis_key(d["id"], d["sha"]), kind, d


def story_by_key(parts: Mapping[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """押した結果を照らす鍵 → （種類, 部分の dict）。merge_checks の by_key に足す。"""
    return {k: (kind, d) for k, kind, d in _keyed(parts)}


def story_page_items(parts: Mapping[str, Any]) -> list[dict[str, Any]]:
    """ページの項目（あらすじ → 人物の状況 → 的 → この回の筋）。

    - synopsis／scene：k・kind・id・title・author（synopsis）・quote（scene）・sentences（文ごとの
      text と evidence）・windows（2 以上なら、長い作品を区切って照らしたとカードに出す）・state
    - target：k・kind・id・target・questions・answer・proposal（提案の文と試した研究の ID。試した
      研究の無い提案は tested が ""）・why・howto・heading
    - thesis：k・kind・id（回の ID）・lines（[見出し, 文] の並び）
    """
    out: list[dict[str, Any]] = []
    for k, kind, d in _keyed(parts):
        item: dict[str, Any] = {"k": k, "kind": kind, "id": d["id"]}
        if kind in ("synopsis", "scene"):
            item["title"] = d["title"]
            if kind == "synopsis":
                item.update(author=d["author"], form=d["form"])
            else:
                item["quote"] = d["quote"]
            item.update(sentences=d["sentences"], windows=d["windows"], state=d["state"])
        elif kind == "target":
            item.update({c: d[c] for c in ("target", "questions", "answer", "proposal", "why",
                                           "howto", "heading")})  # fmt: skip
        else:
            item["lines"] = d["lines"]
        out.append(item)
    return out


# --- 押した結果を台帳に書く -------------------------------------------------------------


def _said_ng(issue: str) -> bool:
    """前に押された「違う」の issue（押し直したら新しいほうだけを残す）。"""
    return any(issue.startswith(f"{by}違う（") for by in (OWNER_NOTE, DELEGATED_NOTE))


def _story_text(config_dir: Path, kind: str, rows: Mapping[str, StoryRow]) -> tuple[Path, str]:
    """write_story と同じ文字（一時フォルダで書いて、台帳と同じ決まりで読めるかを確かめる）。"""
    name = SYNOPSES_FILE if kind == "synopsis" else SCENES_FILE
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp)
        write_story(trial, kind, rows)
        try:
            (read_synopses if kind == "synopsis" else read_scenes)(trial)
        except StoryError as e:
            raise SourcesError(f"{name} に問題が出るので書きません：{e}") from e
        text = (trial / name).read_bytes().decode("utf-8")
    return config_dir / name, text


def _checks_text(config_dir: Path, rows: list[dict[str, str]]) -> tuple[Path, str]:
    text = episode_checks_text(config_dir, rows)
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp)
        (trial / EPISODE_CHECKS_FILE).write_text(text, "utf-8")
        try:
            read_episode_checks(trial)
        except EpisodeChecksError as e:
            raise SourcesError(f"{EPISODE_CHECKS_FILE} に問題が出るので書きません：{e}") from e
    return config_dir / EPISODE_CHECKS_FILE, text


def _trial_accept(config_dir: Path, ids: list[str], *, day: str, checker: str) -> None:
    """的の印を、一時フォルダの一覧の写しで先に付けてみる（付けられなければ、どの台帳も書かない）。"""
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp)
        for name in TARGET_FILES:
            if (config_dir / name).exists():
                shutil.copy(config_dir / name, trial / name)
        try:
            accept_targets(trial, ids, day=day, checker=checker)
        except TargetsError as e:
            raise SourcesError(f"{TARGETS_FILE} に印を付けられないので書きません：{e}") from e


def merge_story(
    items: Mapping[str, tuple[str, Mapping[str, Any]]],
    checks: Mapping[str, Any],
    config_dir: Path,
    *,
    day: str,
    res: MergeResult,
    checker: str = HUMAN_CHECKER,
) -> tuple[list[tuple[Path, str]], list[str]]:
    """押した結果（items は鍵 → （種類, 部分の dict））を、書くもの（台帳と文字。書くのは
    check.py の _replace_all の 1 回）と、印を付ける的の ID（merge_checks が _replace_all の
    あとで accept_targets に渡す。付けられるかは先に一時フォルダで試す）にする。

    - あらすじ・人物の状況の「合っている」：status verified・checked_by checker・
      checked_at 押した日・checked_sha 今の文の指紋（下書きに戻った行は入れない）。
      「違う」：ひとことが要る（無ければ skipped）。status draft・note「{頭}ひとこと」・
      issues の頭に「{頭}違う（…）」・確かめの 3 列を空（文は直さない）。頭は ledger の
      OWNER_NOTE か DELEGATED_NOTE（次の story draft が書き直しにひとことを渡す）
    - 的の「合っている」：返す ID に入れる。「違う」：rejected に「的 {ID}：{ひとこと}」
    - この回の筋：「合っている」「違う」（ひとことが要る）とも episode_checks.csv に 1 行足す
    - 任せた確かめ（checker が DELEGATED_CHECKER）は、今の印がオーナーの行（あらすじ・状況・的の
      checked_by、この回の筋は同じ sha のいちばん下の行）と、オーナーが「違う」と書いた
      あらすじ・状況の行（note の頭が OWNER_NOTE）を書き換えない（skipped）。ひとことの頭は
      「Claude（オーナーが任せた）：」
    """
    if checker not in CHECKERS:
        raise SourcesError(f"確かめた人は {'か'.join(CHECKERS)}（{checker}）")
    delegated = checker != HUMAN_CHECKER
    by = DELEGATED_NOTE if delegated else OWNER_NOTE
    pressed = []
    for key, (kind, d) in items.items():
        c = checks.get(key)
        if isinstance(c, Mapping) and c.get("v") in ("ok", "ng"):
            pressed.append((kind, d, c))
    kinds = {kind for kind, _, _ in pressed}
    try:
        story: dict[str, dict[str, StoryRow]] = {
            "synopsis": read_synopses(config_dir) if "synopsis" in kinds else {},
            "scene": read_scenes(config_dir) if "scene" in kinds else {},
        }
        targets = read_targets(config_dir) if "target" in kinds else None
        latest = read_episode_checks(config_dir) if "thesis" in kinds else {}
    except (StoryError, TargetsError, EpisodeChecksError) as e:
        raise SourcesError(f"台帳を読めないので書きません：{e}") from e
    changed: set[str] = set()
    accept: list[str] = []
    new_checks: list[dict[str, str]] = []
    for kind, d, c in pressed:
        rid, v = str(d["id"]), c["v"]
        note = _text(c.get("note"))
        at = _day(c.get("at")) if c.get("at") else day
        if kind in ("synopsis", "scene"):
            ledger = story[kind]
            r = ledger.get(rid)
            if r is None:
                res.skipped.append(f"{rid}：台帳に無い（git pull してから作り直す）")
                continue
            # オーナーが確かめた行も、オーナーが「違う」と書いた行（draft・ひとことの頭が
            # OWNER_NOTE。文は変わらないので鍵は当たる）も、任せた確かめでは変えない
            if delegated and (r.checked_by == HUMAN_CHECKER or r.note.startswith(OWNER_NOTE)):
                res.skipped.append(f"{rid}：{OWNER_KEPT}")
                continue
            synopsis = kind == "synopsis"
            if v == "ok":
                if r.status == "draft":
                    res.skipped.append(f"{rid}：{BACK_TO_DRAFT}")
                    continue
                ledger[rid] = replace(
                    r, status="verified", checked_by=checker, checked_at=at, checked_sha=r.text_sha
                )
                (res.synopses_verified if synopsis else res.scenes_verified).append(rid)
            else:
                if not note:
                    res.skipped.append(f"{rid}：{NOTE_NEEDED}")
                    continue
                said = f"{by}違う（{note.replace(ISSUE_SEP, '、')}）"
                ledger[rid] = replace(
                    r,
                    status="draft",
                    note=by + note,
                    issues=[said, *(i for i in r.issues if not _said_ng(i))],
                    checked_by="",
                    checked_at="",
                    checked_sha="",
                )
                (res.synopses_back if synopsis else res.scenes_back).append(rid)
            changed.add(kind)
        elif kind == "target":
            t = targets.get(rid) if targets is not None else None
            if t is None:
                res.skipped.append(f"{rid}：的の一覧に無い（git pull してから作り直す）")
                continue
            if delegated and t.checked_by == HUMAN_CHECKER:
                res.skipped.append(f"{rid}：{OWNER_KEPT}")
                continue
            if v == "ok":
                accept.append(rid)
            else:
                said = (by if delegated else "") + note
                res.rejected.append(f"的 {rid}：{said}" if note else f"的 {rid}")
        else:  # この回の筋
            if v == "ng" and not note:
                res.skipped.append(f"{rid}：{NOTE_NEEDED}")
                continue
            cur = latest.get(rid)
            if (
                delegated
                and cur
                and cur["checked_by"] == HUMAN_CHECKER
                and cur["thesis_sha"] == d["sha"]
            ):
                res.skipped.append(f"{rid}：{OWNER_KEPT}")
                continue
            said = by + note if delegated and note else note
            row = {"episode_id": rid, "thesis_sha": d["sha"], "verdict": v, "note": said,
                   "checked_by": checker, "checked_at": at}  # fmt: skip
            new_checks.append(row)
            latest[rid] = row
            res.thesis_checked.append(rid)
            if v == "ng":
                res.rejected.append(f"この回の筋 {rid}：{said}")
    writes = [
        _story_text(config_dir, kind, story[kind])
        for kind in ("synopsis", "scene")
        if kind in changed
    ]
    if new_checks:
        writes.append(_checks_text(config_dir, new_checks))
    accept = list(dict.fromkeys(accept))
    if accept:
        _trial_accept(config_dir, accept, day=day, checker=checker)
    return writes, accept
