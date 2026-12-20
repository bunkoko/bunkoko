"""チャンネルの概要に一度だけ書く「作り方」の決まった文（config/how_made.yaml）。

2026-12-20 オーナー 質問1「はい」：動画ごとの説明欄の「▼この動画の作り方」の節はやめ、
チャンネルの概要にだけ書く（説明欄の「医療・お金・法律の助言ではない」の 1 行は、注意書きに
移した。koten.media.prepare.NOTICE_ADVICE）。概要はオーナーが貼る前に確かめる文で、回の承認は
止めない。AI に毎回書かせない。
指すものがあいまいな言い方（「元の資料」など）と、前後や置き場所で指す言い方（「すぐ下の」
「次の」・こそあど言葉。「この動画」「このチャンネル」と「」の中は除く）は、読み込みで止める
（koten.vague。2026-12-20 オーナー）。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

from koten.vague import pointing_phrases, vague_phrases

HOW_MADE_FILE = "how_made.yaml"
OWNER = "オーナー"
LINE_MAX = 120  # 1 行の字数の上限（概要で読める長さ）
# 前の形（説明欄の節）の鍵。残っていたら、やめたことを言って止める
OLD_KEYS = ("heading", "about_heading", "lines", "take_line")


class HowMadeError(ValueError):
    pass


@dataclass(frozen=True)
class HowMade:
    about_lines: tuple[str, ...]  # チャンネルの概要の行
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""

    @property
    def sha(self) -> str:
        raw = "\n".join(self.about_lines)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    @property
    def checked(self) -> bool:
        """オーナーが確かめた文のままか。"""
        return self.checked_by == OWNER and self.checked_sha == self.sha

    def about_text(self) -> str:
        """チャンネルの概要に貼る文。"""
        return "\n".join(self.about_lines)


def _wording_error(name: str, line: str) -> str | None:
    """あいまいな言い方・前後や置き場所で指す言い方があれば、直し方つきの 1 文。"""
    if vague := vague_phrases(line):
        return (
            f"{name} の行「{line[:30]}」に、指すものがあいまいな言い方"
            f"（{'・'.join(vague)}）があります。何を指すかを名前で書いてください"
            "（説明欄の欄は見出しの名前で）"
        )
    if pointing := pointing_phrases(line, allow_self=True):
        return (
            f"{name} の行「{line[:30]}」に、前後や置き場所で指す言い方"
            f"（{'・'.join(pointing)}）があります。指すものを名前で書いてください"
            "（説明欄の欄は見出しの名前、行は「「音声：」で始まる行」のように）"
        )
    return None


def _text_lines(name: str, raw: object) -> tuple[str, ...]:
    """about_lines の行。空・改行・記号・長すぎる行・あいまいな言い方は HowMadeError。"""
    if not isinstance(raw, list) or not raw:
        raise HowMadeError(f"{name} の about_lines に、作り方の文を 1 行ずつ書いてください")
    out: list[str] = []
    for x in raw:
        line = str(x or "").strip()
        if not line or "\n" in line or "{{" in line or len(line) > LINE_MAX:
            raise HowMadeError(
                f"{name} の行「{line[:30]}」は書けません（空・改行・記号 {{{{ ・"
                f"{LINE_MAX} 字より長い行は使えない）"
            )
        if err := _wording_error(name, line):
            raise HowMadeError(err)
        out.append(line)
    return tuple(out)


def load_how_made(config_dir: Path) -> HowMade | None:
    """config/how_made.yaml を読む。ファイルが無ければ None。形がおかしければ HowMadeError。"""
    path = config_dir / HOW_MADE_FILE
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(path.read_text("utf-8")) or {}
    except yaml.YAMLError as e:
        raise HowMadeError(f"{path.name} が読めません（{e}）") from e
    if not isinstance(raw, dict):
        raise HowMadeError(f"{path.name} の形が違います（about_lines などの鍵が要ります）")
    if old := [k for k in OLD_KEYS if k in raw]:
        raise HowMadeError(
            f"{path.name} に前の形の鍵（{'・'.join(old)}）があります。説明欄の作り方の節は"
            "やめたので（2026-12-20 オーナー）、チャンネルの概要の about_lines だけを書いてください"
        )
    return HowMade(
        about_lines=_text_lines(path.name, raw.get("about_lines")),
        checked_by=str(raw.get("checked_by") or "").strip(),
        checked_at=str(raw.get("checked_at") or "").strip(),
        checked_sha=str(raw.get("checked_sha") or "").strip(),
    )
