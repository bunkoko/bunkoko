"""この回の筋のカード（問い・答え・提案・この場面が見せること）と、押した結果の台帳
（config/episode_checks.csv）。設計 §7.3（2026-11-30 オーナー：提案 2 章）。

カードは、確かめのページの「この回の筋」と `koten script --show` のいちばん上に、同じ行・同じ並びで
出す（回の章の順：対処法の章ごとの問い → 答え → 提案、最後に物語の場面）。

押した結果は、クラウドの `sources merge` が episode_checks.csv に 1 行ずつ足し、Mac が git pull で
読む。1 回に何行でもよく、いちばん下の行が今の答え。行の thesis_sha が今の筋の sha と違えば（企画の
文が変わった）、確かめは外れる。押すのはオーナーか、オーナーが任せた Claude（2026-12-10 オーナー）。
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from koten.facts.store import text_sha

EPISODE_CHECKS_FILE = "episode_checks.csv"
EPISODE_CHECK_COLUMNS = (
    "episode_id",
    "thesis_sha",
    "verdict",
    "note",
    "checked_by",
    "checked_at",
)
VERDICTS = ("ok", "ng")
# 対処法の章の順（章の役・thesis の鍵（None は thesis そのもの）・見出しに付ける名前）
SIDES = (
    ("coping_work", "work", "仕事の面"),
    ("coping", None, "気持ちの面"),
    ("coping_extra", "extra", "もう一つ"),
)
SHOWS_LABEL = "この場面が見せること"
EMPTY_SHOWS = "（空。物語の当たりが弱い）"
UNTESTED = "（試した研究なし）"


class EpisodeChecksError(ValueError):
    pass


@dataclass(frozen=True)
class ThesisCard:
    lines: list[tuple[str, str]]  # （見出し, 文）
    sha: str


def has_thesis(plan: Mapping[str, Any]) -> bool:
    """回の筋のある企画か（形式 S。A〜D の企画には thesis が無い）。"""
    return bool((plan.get("thesis") or {}).get("target_id"))


def _lines(plan: Mapping[str, Any], strengths: Mapping[str, str]) -> list[tuple[str, str]]:
    th = plan.get("thesis") or {}
    chapters = {c.get("role"): c for c in plan.get("chapters") or []}
    sides = []
    for role, key, name in SIDES:
        t = th.get(key) if key else th
        if isinstance(t, Mapping) and t.get("target_id"):
            sides.append((role, t, name))
    out: list[tuple[str, str]] = []
    for role, t, name in sides:
        head = f"（{name}）" if len(sides) >= 2 else ""
        proposal = t.get("proposal") or {}
        tested = ((chapters.get(role) or {}).get("basis") or {}).get("tested")
        if tested:
            strength = strengths.get(tested)
            ground = (
                f"（試した研究 {tested}（{strength}））" if strength else f"（試した研究 {tested}）"
            )
        else:
            ground = UNTESTED
        out += [
            (f"問い{head}", f"{t.get('question_first', '')}。{t.get('question_second', '')}。"),
            (f"答え{head}", str(t.get("answer") or "")),
            (f"提案{head}", f"{proposal.get('text') or ''}{ground}"),
        ]
    shows = str((chapters.get("story") or {}).get("shows") or "").strip()
    out.append((SHOWS_LABEL, shows or EMPTY_SHOWS))
    return out


def thesis_card(plan: Mapping[str, Any], strengths: Mapping[str, str]) -> ThesisCard:
    """この回の筋の行。対処法の章の順（coping_work・coping・coping_extra）に、的ごとに「問い」
    （question_first と question_second をつないだ文）・「答え」・「提案」（試した研究があれば
    `{提案の文}（試した研究 {ID}（{強さ}））`、無ければ `（試した研究なし）`。研究の ID は
    章の basis の tested、強さは strengths（研究の ID → strength_label。無い ID は強さを
    書かない））。的が 2 つ以上なら見出しに（仕事の面）（気持ちの面）（もう一つ）を付ける。
    最後に「この場面が見せること」（物語の章の shows。空なら「（空。物語の当たりが弱い）」）。

    sha は strengths を {} にした行から作る（研究の強さの言い方が変わっても、確かめは外さない。
    Claude の判断）。"""
    return ThesisCard(
        lines=_lines(plan, strengths),
        sha=text_sha(json.dumps(_lines(plan, {}), ensure_ascii=False)),
    )


def _is_date(s: str) -> bool:
    try:
        date.fromisoformat(s)
    except ValueError:
        return False
    return len(s) == 10


def _checkers() -> tuple[str, ...]:
    # shortlines は重い import を引くので、使うときだけ読む
    from koten.shortlines import CHECKERS

    return CHECKERS


def _rows(config_dir: Path) -> list[dict[str, str]]:
    """episode_checks.csv の行（全部か何もしないか。決まりに合わない行が 1 つでもあれば、
    行番号つきの問題を全部出して EpisodeChecksError）。ファイルが無ければ []。"""
    path = config_dir / EPISODE_CHECKS_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != EPISODE_CHECK_COLUMNS:
            raise EpisodeChecksError(
                f"{EPISODE_CHECKS_FILE} の列は {','.join(EPISODE_CHECK_COLUMNS)} にしてください"
            )
        raw = list(reader)
    rows: list[dict[str, str]] = []
    problems: list[str] = []
    for line, r in enumerate(raw, start=2):
        v = {c: (r.get(c) or "").strip() for c in EPISODE_CHECK_COLUMNS}
        if not any(v.values()):
            continue
        bad = []
        if not v["episode_id"]:
            bad.append("episode_id が空")
        if not v["thesis_sha"]:
            bad.append("thesis_sha が空")
        if v["verdict"] not in VERDICTS:
            bad.append("verdict は ok か ng")
        if v["verdict"] == "ng" and not v["note"]:
            bad.append("ng は note（ひとこと）が要る")
        if v["checked_by"] not in _checkers():
            bad.append(f"checked_by は {'か'.join(_checkers())}")
        if not _is_date(v["checked_at"]):
            bad.append("checked_at は日付（YYYY-MM-DD）")
        problems += [f"{EPISODE_CHECKS_FILE} {line}行目（{v['episode_id']}）：{b}" for b in bad]
        rows.append(v)
    if problems:
        raise EpisodeChecksError("\n".join(problems))
    return rows


def read_episode_checks(config_dir: Path) -> dict[str, dict[str, str]]:
    """回の ID → その回のいちばん下の行（今の答え）。全部か何もしないか。"""
    return {r["episode_id"]: r for r in _rows(config_dir)}


def episode_checks_text(config_dir: Path, new_rows: list[Mapping[str, str]]) -> str:
    """今の行のうしろに new_rows を足した episode_checks.csv の文字（書くのは呼ぶ側）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EPISODE_CHECK_COLUMNS)
    for r in [*_rows(config_dir), *new_rows]:
        w.writerow([str(r.get(c) or "") for c in EPISODE_CHECK_COLUMNS])
    return buf.getvalue()


def thesis_checked(config_dir: Path, episode_id: str, plan: Mapping[str, Any]) -> bool:
    """今の筋が確かめ済みか：その回のいちばん下の行が「合っている」で、thesis_sha が今の sha。
    回の筋の無い企画（A〜D）は、確かめるものが無いので真。"""
    if not has_thesis(plan):
        return True
    row = read_episode_checks(config_dir).get(episode_id)
    return row is not None and row["verdict"] == "ok" and row["thesis_sha"] == _sha(plan)


def thesis_ng_note(config_dir: Path, episode_id: str, plan: Mapping[str, Any]) -> str | None:
    """今の筋に「違う」が押されていれば、そのひとこと（いちばん下の行が「違う」で、thesis_sha が
    今の sha）。ほかは None。"""
    if not has_thesis(plan):
        return None
    row = read_episode_checks(config_dir).get(episode_id)
    if row is None or row["verdict"] != "ng" or row["thesis_sha"] != _sha(plan):
        return None
    return row["note"]


def _sha(plan: Mapping[str, Any]) -> str:
    return thesis_card(plan, {}).sha
