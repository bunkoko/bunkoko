"""形式 S の、文字の出ない語りの画面に出す場面の絵（2026-12-27 オーナー「1.はい。私の写真ではなく
AIに作らせたい。」）。

- 絵は Claude が描いた SVG（templates/narration/<scene_id>.svg）。台帳 config/narration_scenes.csv
  に、何の絵か・合う語り・使える人物（only。空なら誰でも）・どの語りにも合うか（neutral）を書く
- 使うのは、オーナーが確かめた絵だけ（checked_by と、確かめたときの SVG の指紋 checked_sha）。
  絵を描き直したら、もう一度確かめるまで使わない
- 語りは koten.visuals.shots.narration_beats が文の切れ目で区切る。区切りごとの絵は AI が台帳の
  名前から選び、ここで名前・同じ絵の続きすぎ・同じ絵の出し直しを確かめる
- 同じ絵は 1 本の動画で 1 か所だけ（2026-12-27 オーナー「同じ絵が出る場面はなくしたい」）。
  選び直しても残った所は、前後の絵を続けるか、まだ出ていない、どの語りにも合う絵を当てる。
  それも無ければ色だけの画面にし、確認画面の「注意」に出す
- 選んだ結果は media/<回>/scenes.json に残し、語りも台帳も同じなら AI を呼び直さない
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from koten.llm import ChatLLM, LLMError, fill, load_prompt, parse_json_object
from koten.visuals.shots import Beat

SCENES_FILE = "narration_scenes.csv"
SCENES_DIR = "narration"  # templates の下
CHOSEN = "scenes.json"  # media/<回> の下
COLUMNS = (
    "scene_id", "title", "use", "only", "neutral", "checked_by", "checked_at", "checked_sha",
)  # fmt: skip
OWNER = "オーナー"
PROMPT = "s_scenes_v2"
RETRIES = 2
MAX_STRETCH = 25.0  # 同じ絵を続けて出す秒数の上限（1 つの区切りだけで超えるのはよい）
PLAIN = ""  # 当てる絵が無い区切り（色だけの画面）
CARD_LINE = "（ここで、文字の画面が入る）"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "id": {"type": "string"}},
                "required": ["n", "id"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scenes"],
    "additionalProperties": False,
}


class ScenesError(RuntimeError):
    pass


@dataclass(frozen=True)
class Scene:
    scene_id: str
    title: str
    use: str
    only: tuple[str, ...]  # 例え話の人物の ID（空なら誰の回でも使える）
    neutral: bool
    path: Path
    sha: str  # いまの SVG の指紋
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""

    @property
    def checked(self) -> bool:
        return self.checked_by == OWNER and self.checked_sha == self.sha


@dataclass
class Choice:
    ids: list[str]  # 区切りごとの絵（PLAIN は色だけの画面）
    filled: int = 0  # AI の答えを使えず、ここで絵を当てた区切りの数
    issues: list[str] = field(default_factory=list)  # 残った問題（承認は止めない）
    answered: bool = True  # AI がすべての区切りに答えた（答えていなければ、次に呼び直す）


def load_scenes(config_dir: Path, templates_dir: Path) -> list[Scene]:
    """台帳のすべての絵。列・名前の重なり・SVG の有無が合わなければ ScenesError。"""
    path = config_dir / SCENES_FILE
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ScenesError(f"{SCENES_FILE} の列が合いません（{','.join(COLUMNS)}）")
        rows = list(reader)
    out: list[Scene] = []
    seen: set[str] = set()
    for row in rows:
        sid = row["scene_id"].strip()
        svg = templates_dir / SCENES_DIR / f"{sid}.svg"
        if not sid or sid in seen:
            raise ScenesError(f"{SCENES_FILE}：scene_id「{sid}」が空か、2 つあります")
        if not row["title"].strip() or not row["use"].strip():
            raise ScenesError(f"{SCENES_FILE}：{sid} の title か use が空です")
        if not svg.is_file():
            raise ScenesError(f"{SCENES_FILE}：{sid} の絵（{svg.name}）がありません")
        seen.add(sid)
        out.append(
            Scene(
                scene_id=sid,
                title=row["title"].strip(),
                use=row["use"].strip(),
                only=tuple(row["only"].split()),
                neutral=row["neutral"].strip() == "1",
                path=svg,
                sha=hashlib.sha256(svg.read_bytes()).hexdigest()[:16],
                checked_by=row["checked_by"].strip(),
                checked_at=row["checked_at"].strip(),
                checked_sha=row["checked_sha"].strip(),
            )
        )
    return out


def usable_scenes(scenes: Sequence[Scene], persona_id: str = "") -> list[Scene]:
    """オーナーが確かめた絵のうち、この回の例え話の人物に合うもの。"""
    return [x for x in scenes if x.checked and (not x.only or persona_id in x.only)]


def accept_scenes(
    config_dir: Path, templates_dir: Path, ids: Sequence[str], *, day: str
) -> list[Scene]:
    """オーナーが確かめた絵に印を付ける（印を付けた絵を返す）。台帳に無い名前があれば何も書かない。"""
    scenes = {x.scene_id: x for x in load_scenes(config_dir, templates_dir)}
    if unknown := [i for i in ids if i not in scenes]:
        raise ScenesError(f"{SCENES_FILE} に無い絵です：{'、'.join(unknown)}")
    path = config_dir / SCENES_FILE
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        sid = row["scene_id"].strip()
        if sid in ids:
            row.update(checked_by=OWNER, checked_at=day, checked_sha=scenes[sid].sha)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    return [scenes[i] for i in dict.fromkeys(ids)]


def _stretches(
    beats: Sequence[Beat], ids: Sequence[str | None]
) -> list[tuple[str | None, list[int]]]:
    """続けて同じ絵が出る区切りをまとめる（あいだにカードが入れば、別の場面と数える）。"""
    out: list[tuple[str | None, list[int]]] = []
    for i, sid in enumerate(ids):
        joined = i > 0 and beats[i - 1].run == beats[i].run
        if out and joined and out[-1][0] == sid:
            out[-1][1].append(i)
        else:
            out.append((sid, [i]))
    return out


def choice_issues(beats: Sequence[Beat], ids: Sequence[str]) -> list[str]:
    """選んだ絵の、続きすぎと出し直し。空なら問題なし。"""
    out: list[str] = []
    places: dict[str, list[int]] = {}
    for sid, at in _stretches(beats, ids):
        if not sid:
            continue
        places.setdefault(sid, []).append(at[0] + 1)
        sec = sum(beats[i].seconds for i in at)
        if len(at) > 1 and sec > MAX_STRETCH:
            out.append(
                f"区切り {at[0] + 1}〜{at[-1] + 1} で「{sid}」が {sec:.0f} 秒続く"
                f"（{MAX_STRETCH:.0f} 秒まで）"
            )
    out += [
        f"「{sid}」が離れた {len(at)} か所（区切り {'、'.join(map(str, at))}）に出る"
        "（1 本の動画で 1 か所だけ）"
        for sid, at in places.items()
        if len(at) > 1
    ]
    return out


def _drop_repeats(beats: Sequence[Beat], got: Sequence[str | None]) -> list[str | None]:
    """同じ絵が離れた所にもう一度出る区切りを空ける（初めの 1 か所だけ残す）。"""
    out = list(got)
    seen: set[str] = set()
    for sid, at in _stretches(beats, got):
        if sid in seen:
            for i in at:
                out[i] = None
        elif sid is not None:
            seen.add(sid)
    return out


def _fill_gaps(beats: Sequence[Beat], got: Sequence[str | None], scenes: list[Scene]) -> list[str]:
    """空いた区切りに絵を当てる。どの絵も、出るのは 1 か所だけにする。

    順に、すぐ前の絵を続ける（合わせて MAX_STRETCH 秒まで）、まだ出ていない、どの語りにも合う絵、
    すぐ前の絵を長く続ける、すぐあとの絵を早めに出す、色だけの画面。"""
    out = list(got)
    used = {x for x in got if x}
    spare = [x.scene_id for x in scenes if x.neutral and x.scene_id not in used]
    held = 0.0  # すぐ前の絵が続いている秒数
    for i, beat in enumerate(beats):
        same_run = i > 0 and beats[i - 1].run == beat.run
        before = out[i - 1] if same_run else None
        if out[i] is None:
            after = next(
                (out[k] for k in range(i + 1, len(beats)) if beats[k].run == beat.run and out[k]),
                None,
            )
            if before and held + beat.seconds <= MAX_STRETCH:
                out[i] = before
            elif spare:
                out[i] = spare.pop(0)
            else:
                out[i] = before or after or PLAIN
        held = beat.seconds + (held if before and out[i] == before else 0.0)
    return [x or PLAIN for x in out]


def _read_answer(raw: str, beats: Sequence[Beat], known: set[str]) -> tuple[list, list[str]]:
    """AI の答えから、区切りごとの絵（無い・知らない名前は None）と、直させる点。"""
    try:
        items = parse_json_object(raw).get("scenes")
    except (ValueError, json.JSONDecodeError):
        items = None
    if not isinstance(items, list):
        return [None] * len(beats), ["答えを JSON として読めない"]
    got: list[str | None] = [None] * len(beats)
    bad: list[str] = []
    for x in items:
        n = x.get("n") if isinstance(x, dict) else None
        sid = x.get("id") if isinstance(x, dict) else None
        if not isinstance(n, int) or not 1 <= n <= len(beats):
            continue
        if sid in known:
            got[n - 1] = sid
        else:
            bad.append(f"区切り {n} の「{sid}」は一覧に無い")
    missing = [str(i + 1) for i, sid in enumerate(got) if sid is None]
    if missing:
        bad.append(f"絵が決まっていない区切り：{'、'.join(missing)}")
    return got, bad


def choose_scenes(
    beats: Sequence[Beat],
    scenes: Sequence[Scene],
    *,
    llm: ChatLLM | None,
    prompts_dir: Path,
    persona: str = "",
    log: Callable[[str], None] = print,
) -> Choice:
    """区切りごとの絵を決める。AI の答えを使えない区切りは、ここで埋める。"""
    scenes = list(scenes)
    if not scenes:
        raise ValueError("使える場面の絵がありません")
    if not beats:
        return Choice([])
    best: list[str | None] = [None] * len(beats)
    problems: list[str] = []
    if llm is None:
        problems = ["AI の設定（settings の [llm.scenes]）が無い"]
    else:
        system, user = load_prompt(prompts_dir, PROMPT)
        known = {x.scene_id for x in scenes}
        listing = "\n".join(f"- {x.scene_id}：{x.title}／{x.use}" for x in scenes)
        lines = "\n".join(
            (f"{CARD_LINE}\n" if i > 1 and beats[i - 2].run != b.run else "")
            + f"{i}. （{b.seconds:.0f}秒・{b.chapter}）{b.text}"
            for i, b in enumerate(beats, 1)
        )
        feedback = ""
        best_rank: tuple[int, int] | None = None
        for _ in range(RETRIES + 1):
            text = fill(
                user, persona=persona or "なし", scenes=listing, beats=lines, feedback=feedback
            )
            try:
                raw = llm.complete(system, text, SCHEMA)
            except LLMError as e:
                problems = problems or [f"AI を呼べなかった（{e}）"]
                log(f"場面の絵：AI を呼べませんでした：{e}")
                break
            got, bad = _read_answer(raw, beats, known)
            soft = [] if None in got else choice_issues(beats, [x for x in got if x])
            rank = (got.count(None), len(soft))
            if best_rank is None or rank < best_rank:
                best, best_rank = got, rank
                problems = [*bad, *soft] if rank != (0, 0) else []
            if rank == (0, 0):
                break
            feedback = "\n前の答えの直す点（ほかの区切りも含めて、全部を答え直す）：\n" + "\n".join(
                f"- {x}" for x in (*bad, *soft)
            )
    kept = _drop_repeats(beats, best)
    return Choice(_fill_gaps(beats, kept, scenes), kept.count(None), problems, None not in best)


def choice_key(beats: Sequence[Beat], scenes: Sequence[Scene], persona: str, model: str) -> str:
    """選んだ結果を使い回してよいかの鍵（語り・時刻・絵の一覧・人物・指示・モデル）。"""
    raw = json.dumps(
        [
            PROMPT,
            model,
            persona,
            [[b.run, round(b.seconds, 1), b.text] for b in beats],
            [[x.scene_id, x.title, x.use, x.neutral] for x in scenes],
        ],
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_choice(media: Path, key: str) -> list[str] | None:
    try:
        data = json.loads((media / CHOSEN).read_text("utf-8"))
        return list(data["ids"]) if data["key"] == key else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_choice(media: Path, key: str, ids: Sequence[str]) -> None:
    (media / CHOSEN).write_text(
        json.dumps({"key": key, "ids": list(ids)}, ensure_ascii=False, indent=1), "utf-8"
    )
