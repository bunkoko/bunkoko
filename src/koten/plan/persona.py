"""例え話の人物の台帳（config/personas.yaml）と、回ごとの選び方（2026-12-20 オーナー 質問3）。

形式 S の回は、例え話の人物（実在しない人）の一日を通して話す。毎回同じ人物が同じ状況に
置かれるように見えないよう（YouTube の収益化の決まり。
docs/research/2026-12-20-youtube-ai-policy-check.md ①）、台帳から最近の回と違う人を選び、企画
（plan_json の persona）に写す。書き手・プログラムの検査（s_checks）・判定役は、企画の persona を
使う。呼び名は、どの人も「Aさん」（2026-12-28 オーナー）。

- load_personas：台帳を読み、形と言葉を確かめる（だめなら PersonaError。全部の問題を 1 行に）
- choose_persona：最近の形式 S の企画の persona から、次の回の人を選ぶ
- current_name：企画の人物の、台帳の今の呼び名（呼び名を変えたあとの、前の企画のため）
- persona_line：dry-run・書き手の材料・判定役に出す 1 行（年代は出さない）
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

PERSONAS_FILE = "personas.yaml"
RECENT_BLOCK = 5  # 直近この回数の形式 S の回で使った人は選ばない
PERSONA_KEYS = ("id", "name", "job", "age", "stage", "scenes")
SCENES_MIN, SCENES_MAX = 2, 4
NAME = re.compile(r"[A-Z]さん")  # 本当にいそうな名前にしない（2026-12-28 オーナー）
# 書き手が台帳の文を写すので、数を書かない（例えの中の数は統計と紛れる。年代も語りで言わない）
BANNED = re.compile(r"[0-9０-９]|数年|何年|何人")
# 医療・お金・法律の助言をする仕事と公務員（今の統計の多くは民間の働く人を調べたもの）
ADVICE_JOBS = (
    "医師",
    "看護師",
    "薬剤師",
    "弁護士",
    "司法書士",
    "税理士",
    "銀行",
    "証券",
    "保険",
    "公務員",
    "役所",
    "市役所",
)


class PersonaError(ValueError):
    """例え話の人物の台帳に問題がある（ファイルの名前と、何がだめかの 1 行）。"""


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _row_problems(where: str, row: Any) -> list[str]:
    """1 行の問題（項目・型・数の言葉・助言の仕事）。id は鍵なので数の言葉を見ない。"""
    if not isinstance(row, dict):
        return [f"{where}：id・name・job・age・stage・scenes の形で書く"]
    out = []
    if missing := [k for k in PERSONA_KEYS if k not in row]:
        out.append(f"{where}：項目が無い（{'・'.join(missing)}）")
    if extra := sorted(str(k) for k in row if k not in PERSONA_KEYS):
        out.append(f"{where}：知らない鍵（{'・'.join(extra)}）")
    texts = {k: row.get(k) for k in PERSONA_KEYS if k != "scenes" and k in row}
    for k, v in texts.items():
        if _text(v) is None:
            out.append(f"{where}：{k} は空でない文字列で書く")
    scenes = row.get("scenes")
    if "scenes" in row and (
        not isinstance(scenes, list)
        or not SCENES_MIN <= len(scenes) <= SCENES_MAX
        or any(_text(s) is None for s in scenes)
    ):
        out.append(f"{where}：scenes は {SCENES_MIN}〜{SCENES_MAX} 個の文字列で書く")
    words = [(k, v) for k, v in texts.items() if k != "id" and isinstance(v, str)]
    if isinstance(scenes, list):
        words += [("scenes", s) for s in scenes if isinstance(s, str)]
    for k, v in words:
        if m := BANNED.search(v):
            out.append(f"{where}：{k} に数の言葉（「{m.group(0)}」）を書かない（「{v}」）")
    name = row.get("name")
    if isinstance(name, str) and _text(name) and not NAME.fullmatch(name.strip()):
        out.append(
            f"{where}：name は「Aさん」のように、ローマ字の大文字一文字＋さんで書く（「{name}」）"
        )
    job = row.get("job")
    if isinstance(job, str) and (w := next((w for w in ADVICE_JOBS if w in job), None)):
        out.append(
            f"{where}：job に医療・お金・法律の助言をする仕事や公務員（「{w}」）を使わない"
            f"（「{job}」）"
        )
    return out


def load_personas(config_dir: Path) -> list[dict[str, Any]]:
    """config/personas.yaml を読む。項目・型・数の言葉・助言の仕事・呼び名の形・id の重なりの
    どれかがだめなら PersonaError（全部の問題を 1 行に）。行は台帳の順。呼び名は重なってよい。"""
    path = config_dir / PERSONAS_FILE
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
    except FileNotFoundError as e:
        raise PersonaError(f"{PERSONAS_FILE} が無い（{path}）") from e
    except yaml.YAMLError as e:
        raise PersonaError(f"{PERSONAS_FILE} を YAML として読めない（{e}）") from e
    rows = data.get("personas") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise PersonaError(f"{PERSONAS_FILE} は personas: の下に人物の行を並べて書く")
    problems: list[str] = []
    for i, row in enumerate(rows, start=1):
        rid = row.get("id") if isinstance(row, dict) else None
        problems += _row_problems(f"{rid}" if _text(rid) else f"{i} 行目", row)
    ids = [r.get("id") for r in rows if isinstance(r, dict) and _text(r.get("id"))]
    if dup := sorted({v for v in ids if ids.count(v) > 1}):
        problems.append(f"id が重なっている（{'・'.join(dup)}）")
    if problems:
        raise PersonaError(f"{PERSONAS_FILE} に問題があります：" + "、".join(problems))
    return [{k: row[k] for k in PERSONA_KEYS} for row in rows]


def choose_persona(
    personas: Sequence[dict[str, Any]], recent: Sequence[dict[str, Any] | None]
) -> dict[str, Any]:
    """次の回の例え話の人物（台帳の行の写し）。recent は最近の形式 S の企画の persona（新しい順。
    人物の無い企画は None）。直前の人は、recent でいちばん新しい人物。

    1. 直近 RECENT_BLOCK 回で使った人を外す（全部外れたら、直前の 1 人だけ外す）
    2. 残りを、直前の人と年代が同じでないもの → 仕事が同じでないもの → 使ったことが無いもの
       （台帳の順）→ 使ったのが古いもの、の順に並べ、先頭を返す"""
    if not personas:
        raise PersonaError(f"{PERSONAS_FILE} に人物がいない")
    ids = [p.get("id") if isinstance(p, dict) else None for p in recent]
    last = next((p for p in recent if isinstance(p, dict)), None) or {}
    blocked = {i for i in ids[:RECENT_BLOCK] if i}
    pool = [p for p in personas if p["id"] not in blocked]
    pool = pool or [p for p in personas if p["id"] != last.get("id")] or list(personas)
    order = {p["id"]: n for n, p in enumerate(personas)}

    def rank(p: dict[str, Any]) -> tuple[bool, bool, bool, int]:
        used = p["id"] in ids
        # 使ったことが無いものは台帳の順。使ったものは、最後に使ったのが古い順（新しい順の並びの
        # 位置が大きい順）
        when = -ids.index(p["id"]) if used else order[p["id"]]
        return (p["age"] == last.get("age"), p["job"] == last.get("job"), used, when)

    best = min(pool, key=rank)
    return {**best, "scenes": list(best["scenes"])}


def current_name(personas: Sequence[dict[str, Any]], persona: dict[str, Any]) -> str:
    """企画の人物の、台帳の今の呼び名（台帳に無い人なら、企画の呼び名のまま）。"""
    row = next((p for p in personas if p["id"] == persona.get("id")), None)
    return row["name"] if row else persona["name"]


def persona_line(p: dict[str, Any]) -> str:
    """dry-run・書き手の材料・判定役に出す 1 行。年代（age）は出さない（語りで言わない）。"""
    return f"{p['name']}（{p['job']}。{p['stage']}。暮らしの場面：{'・'.join(p['scenes'])}）"
