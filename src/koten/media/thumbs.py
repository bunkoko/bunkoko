"""サムネイルの中身（2026-12-22 オーナー「1.はい」：黒い猫と場面の絵。写真と昔の人の名前は無し）。

- 主役は「数字」「悩みの言葉」「回の問い」の 3 通り。それぞれ明るい地と黒地を作る（1 回に 6 枚。
  オーナーが目で選ぶ）
- 文と数は、確かめ済みの台帳のものを記号と同じ読み方（Resolver）で入れる。ここで文を作らない・
  縮めない。数字の 1 枚には、誰の何の数か・年・出典も一緒に出す
- 場面と、行の区切り・色を付ける言葉は config/thumbs.yaml。無い回は、猫だけの絵・改行は自動・
  色なしにして、確認画面の「注意」に出す
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from koten.media.model import ThumbSpec
from koten.script.placeholders import Resolver, UnresolvedPlaceholder, index_base, marks

THUMBS_FILE = "thumbs.yaml"
PLAIN = "plain"  # 場面の絵の無いテーマ：何も無い台と猫


def read_thumbs(config_dir: Path) -> dict[str, Any]:
    """config/thumbs.yaml。無ければ空（どの回も猫だけの絵・改行は自動）。"""
    path = config_dir / THUMBS_FILE
    data = yaml.safe_load(path.read_text("utf-8")) if path.exists() else None
    return data if isinstance(data, dict) else {}


def thumb_specs(
    script: dict[str, Any],
    plan: dict[str, Any],
    resolver: Resolver,
    config_dir: Path,
    warnings: list[str],
) -> list[ThumbSpec]:
    """回のサムネイルの中身。数字・悩みの言葉・回の問いの順に、明るい地と黒地。

    形式 A〜D の回は、的も短い言い方も無いので、悩みの言葉だけ（2 枚）。"""
    conf = read_thumbs(config_dir)
    scene = _scene(list(script.get("theme") or []), conf, warnings)
    thesis = plan.get("thesis") or {}
    words: list[ThumbSpec] = []
    if number := _number(script, resolver):
        words.append(number)
    elif thesis:
        warnings.append("サムネイル：画面に出す数字が無いので、「数字」のサムネイルは作りません")
    if thesis:
        work = thesis.get("work") or thesis  # 仕事の面の的があれば、その悩みの言葉（具体的なほう）
        words.append(_words(conf, work, "worry", warnings))
        words.append(_words(conf, thesis, "question", warnings))
    elif worry := next(iter(resolver.worries.values()), ""):
        words.append(ThumbSpec("worry", worry))
    for w in words:
        w.scene = scene
    return [ThumbSpec(**{**vars(w), "dark": dark}) for w in words for dark in (False, True)]


def _scene(themes: list[str], conf: dict[str, Any], warnings: list[str]) -> str:
    scenes = conf.get("scenes") or {}
    found = next((scenes[t] for t in themes if t in scenes), None)
    if found is None:
        warnings.append(
            f"サムネイル：テーマ「{'・'.join(themes)}」の場面の絵がまだ無いので、猫だけの絵にしました"
        )
    return found or PLAIN


def _words(
    conf: dict[str, Any], target: dict[str, Any], kind: str, warnings: list[str]
) -> ThumbSpec:
    """悩みの言葉か回の問いの 1 枚。文は企画の的の文のまま。行の区切りは config/thumbs.yaml。"""
    by_id = (conf.get("lines") or {}).get(target.get("target_id")) or {}
    if kind == "worry":
        text, lines = target["target"], by_id.get("worry") or ""
    else:
        text, n = target["question_first"], int(target.get("question_no") or 0)
        known = by_id.get("questions") or []
        lines = known[n - 1] if 0 < n <= len(known) else ""
    if plain_text(lines) != text:
        warnings.append(
            f"サムネイル：「{text}」の行の区切りが config/thumbs.yaml に無いので、改行は自動、"
            "色は無しにしました"
        )
        lines = ""
    return ThumbSpec(kind, text, lines)


def plain_text(lines: str) -> str:
    """行の区切りと色の印を取った文。"""
    return re.sub(r"[/\[\]]", "", lines)


def _number(script: dict[str, Any], resolver: Resolver) -> ThumbSpec | None:
    """画面に最初に出る数字。比べる行は新しいほうの年の数。それだけでは正しく伝わらない数字
    （指数と、「兵庫県を除く」のような年の注の要る数）は飛ばす。"""
    for ch in script.get("chapters") or []:
        for item in ch.get("screen") or []:
            if item["kind"] != "stat":
                continue
            found = marks(item["text"])
            names = [k for kind, k in found if kind == "stat_name"]
            values = [k for kind, k in found if kind == "stat_value"]
            if not names or not values:
                continue
            key = values[-1]
            stat = resolver.stats.get(key) or {}
            if index_base(stat.get("unit") or "") is not None or stat.get("year_notes"):
                continue
            try:
                return ThumbSpec(
                    "number",
                    resolver.value("stat_value", key),
                    label=resolver.value("stat_name", names[0]),
                    year=resolver.value("stat_year", key),
                    source=resolver.value("stat_src", key),
                )
            except UnresolvedPlaceholder:
                continue
    return None
