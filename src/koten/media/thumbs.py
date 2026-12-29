"""サムネイルの中身と、ChatGPT に絵を頼む指示文（2026-12-29 オーナーの制作方針。
docs/chatgpt_thumbnails.md）。

- 絵は ChatGPT に描いてもらう。場面は指定せず、動画の中身・見る人の悩み・伝えたい気持ち・ブランドの
  決まりを渡す（thumb_prompt。文は templates/thumb_head.txt）。受け取った絵は
  config/screens/<回>/thumb_<番号>.png に置く（koten scenes put --thumb）
- 主役は「数字」「悩みの言葉」「回の問い」の 3 通り。絵が 1 枚なら 3 枚、2 枚なら 6 枚を作り、
  オーナーが目で 1 枚を選ぶ。絵がまだ無い回は、プログラムの場面の絵で、明るい地と黒地の 6 枚
- 文と数は、確かめ済みの台帳のものを記号と同じ読み方（Resolver）で入れる。ここで文を作らない・
  縮めない。数字の 1 枚には、誰の何の数か・年・出典も一緒に出す
- 行の区切りと大きさ・色を付ける言葉・伝えたい気持ちは config/thumbs.yaml。無い回は、改行は
  自動・色なしにして、確認画面の「注意」に出す
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from koten.llm import fill
from koten.media.model import ThumbSpec
from koten.script.placeholders import Resolver, UnresolvedPlaceholder, index_base, marks
from koten.visuals.drawn import SCREENS_DIR, take_in

THUMBS_FILE = "thumbs.yaml"
PROMPT_FILE = "thumb_head.txt"  # templates の下。ChatGPT に貼る指示文
PLAIN = "plain"  # 場面の絵の無いテーマ：何も無い台と猫
GROUNDS = ("#f2f2f0", "#161616")  # 明るい地と黒地
CLEAR = {"右下の角（一覧で、動画の長さの表示に隠れる所）": (0.87, 0.87, 1.0, 1.0)}
_MARKS = re.compile(r"[/\[\]*]")


def read_thumbs(config_dir: Path) -> dict[str, Any]:
    """config/thumbs.yaml。無ければ空（どの回も猫だけの絵・改行は自動）。"""
    path = config_dir / THUMBS_FILE
    data = yaml.safe_load(path.read_text("utf-8")) if path.exists() else None
    return data if isinstance(data, dict) else {}


def thumb_pictures(config_dir: Path, episode_id: str) -> list[Path]:
    """この回のサムネイルのために、ChatGPT に描いてもらった絵（番号の順）。"""
    folder = config_dir / SCREENS_DIR / episode_id
    found = [
        (int(m[1]), p)
        for p in folder.glob("thumb_*.png")
        if (m := re.fullmatch(r"thumb_(\d+)", p.stem))
    ]
    return [p for _, p in sorted(found)]


def put_thumb(
    config_dir: Path, episode_id: str, source: Path, n: int = 0
) -> tuple[Path, list[str]]:
    """オーナーが保存した絵をそろえて置く（n を省くと、いちばん後ろの番号）。置いた場所と、注意。"""
    last = thumb_pictures(config_dir, episode_id)[-1:]
    n = n or (int(last[0].stem.removeprefix("thumb_")) if last else 0) + 1
    dest = config_dir / SCREENS_DIR / episode_id / f"thumb_{n}.png"
    return dest, take_in(source, dest, grounds=GROUNDS, text_left=True, clear=CLEAR)


def thumb_specs(
    script: dict[str, Any],
    plan: dict[str, Any],
    resolver: Resolver,
    config_dir: Path,
    warnings: list[str],
    pictures: Sequence[Path] = (),
) -> list[ThumbSpec]:
    """回のサムネイルの中身。絵ごとに、数字・悩みの言葉・回の問いの順。

    pictures は ChatGPT の絵。無い回は、プログラムの場面の絵で、明るい地と黒地。"""
    conf = read_thumbs(config_dir)
    words = thumb_words(script, plan, resolver, conf, warnings)
    if pictures:
        return on_pictures(words, pictures)
    scene = _scene(list(script.get("theme") or []), conf, warnings)
    return [
        ThumbSpec(**{**vars(w), "scene": scene, "dark": dark})
        for w in words
        for dark in (False, True)
    ]


def on_pictures(words: Sequence[ThumbSpec], pictures: Sequence[Path]) -> list[ThumbSpec]:
    """絵ごとに、同じ文字を重ねる。"""
    return [ThumbSpec(**{**vars(w), "picture": str(p)}) for p in pictures for w in words]


def thumb_words(
    script: dict[str, Any],
    plan: dict[str, Any],
    resolver: Resolver,
    conf: dict[str, Any],
    warnings: list[str],
) -> list[ThumbSpec]:
    """サムネイルの文字（絵はまだ決めない）。数字・悩みの言葉・回の問いの順。

    形式 A〜D の回は、的も短い言い方も無いので、悩みの言葉だけ。"""
    thesis = plan.get("thesis") or {}
    words: list[ThumbSpec] = []
    if number := _number(script, resolver, conf):
        words.append(number)
    elif thesis:
        warnings.append("サムネイル：画面に出す数字が無いので、「数字」のサムネイルは作りません")
    if thesis:
        words += [_words(conf, _main(thesis), kind, warnings) for kind in ("worry", "question")]
    elif worry := next(iter(resolver.worries.values()), ""):
        words.append(ThumbSpec("worry", worry))
    return words


def _main(thesis: dict[str, Any]) -> dict[str, Any]:
    """絵と文字の元にする的：仕事の面の的があれば、そちら（動画で先に話す、具体的なほう）。"""
    return thesis.get("work") or thesis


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
    by_id = (conf.get("targets") or {}).get(target.get("target_id")) or {}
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
    """行の区切り・大きい行・色の印を取った文。"""
    return _MARKS.sub("", lines)


def _number(script: dict[str, Any], resolver: Resolver, conf: dict[str, Any]) -> ThumbSpec | None:
    """画面に最初に出る数字。比べる行は新しいほうの年の数。それだけでは正しく伝わらない数字
    （指数と、「兵庫県を除く」のような年の注の要る数）は飛ばす。

    config/thumbs.yaml の numbers に確かめた言い方があれば、数をその文に入れて出す。"""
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
                value = resolver.value("stat_value", key)
                phrase = (conf.get("numbers") or {}).get(key) or ""
                return ThumbSpec(
                    "number",
                    value,
                    fill(phrase, value=value),
                    label=resolver.value("stat_name", names[0]),
                    year=resolver.value("stat_year", key),
                    source=resolver.value("stat_src", key),
                )
            except UnresolvedPlaceholder:
                continue
    return None


# --- ChatGPT に貼る指示文 -------------------------------------------------------


def thumb_prompt(head: str, thesis: dict[str, Any], conf: dict[str, Any]) -> str:
    """企画の的から、ChatGPT に貼る指示文を作る。文は的の一覧のまま、気持ちは config/thumbs.yaml。

    「動画で話すこと」は、語る順（仕事の面 → 気持ちの面 → もう一つ）の、悩みと答えの組。"""
    main = _main(thesis)
    known = (conf.get("targets") or {}).get(main.get("target_id")) or {}
    order = [t for t in (thesis.get("work"), thesis, thesis.get("extra")) if t]
    talk = [
        f"　{n}. 「{t['target']}」には、「{t['answer']}」と答える" for n, t in enumerate(order, 1)
    ]
    return fill(
        head,
        worry=main["target"],
        feel=known.get("feel") or "この悩みの重さと、少し笑って肩の力が抜ける感じ",
        talk="\n".join(talk),
    ).strip()


def thumb_markdown(title: str, prompt: str, *, day: str) -> str:
    """docs/screens に書く、台本ごとの指示文のページ。"""
    return f"""# サムネイルの指示文：{title}

- 書いた日：{day}
- 使い方：ChatGPT で新しいチャットを開き、絵 2 枚を順に添付して、枠の中を貼る。
  - 1 枚目：`docs/brand/img/thumb_success_art.png`
  - 2 枚目：`docs/brand/img/cat_poses.png`
- 別の絵の出し方・直しの頼み方・保存する前に見る所は、`docs` フォルダの chatgpt_thumbnails にある。

```text
{prompt}
```
"""
