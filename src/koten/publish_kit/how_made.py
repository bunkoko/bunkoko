"""説明欄とチャンネルの概要に書く「作り方」の決まった文（config/how_made.yaml）。

2026-12-20 オーナー（質問4）：写真・数字と研究の確かめ・語りの声・助言ではないこと、の 4 つだけを、
オーナーが確かめた決まった文で書く。AI に毎回書かせない。文を変えたら、オーナーが確かめ直すまで
回を承認できない（checked_sha が今の文の sha と合わない）。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

HOW_MADE_FILE = "how_made.yaml"
OWNER = "オーナー"
LINE_MAX = 80  # 1 行の字数の上限（説明欄で読める長さ）


class HowMadeError(ValueError):
    pass


@dataclass(frozen=True)
class HowMade:
    heading: str  # 説明欄の見出し（「▼この動画の作り方」）
    about_heading: str  # チャンネルの概要の見出し
    lines: tuple[str, ...]
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""

    @property
    def sha(self) -> str:
        return how_made_sha(self.heading, self.about_heading, self.lines)

    @property
    def checked(self) -> bool:
        """オーナーが確かめた文のままか。"""
        return self.checked_by == OWNER and self.checked_sha == self.sha

    def description_lines(self) -> list[str]:
        """説明欄の節（見出しと「・」の行）。"""
        return [self.heading, *(f"・{x}" for x in self.lines)]

    def about_text(self) -> str:
        """チャンネルの概要に貼る文。"""
        return "\n".join([self.about_heading, *(f"・{x}" for x in self.lines)])


def how_made_sha(heading: str, about_heading: str, lines: tuple[str, ...]) -> str:
    raw = "\n".join([heading, about_heading, *lines])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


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
        raise HowMadeError(f"{path.name} の形が違います（heading・lines などの鍵が要ります）")
    heading = str(raw.get("heading") or "").strip()
    about = str(raw.get("about_heading") or "").strip()
    lines = raw.get("lines")
    if not heading or not about:
        raise HowMadeError(f"{path.name} に heading と about_heading が要ります")
    if not isinstance(lines, list) or not lines:
        raise HowMadeError(f"{path.name} の lines に、作り方の文を 1 行ずつ書いてください")
    out: list[str] = []
    for x in lines:
        line = str(x or "").strip()
        if not line or "\n" in line or "{{" in line or len(line) > LINE_MAX:
            raise HowMadeError(
                f"{path.name} の行「{line[:30]}」は書けません（空・改行・記号 {{{{ ・"
                f"{LINE_MAX} 字より長い行は使えない）"
            )
        out.append(line)
    return HowMade(
        heading=heading,
        about_heading=about,
        lines=tuple(out),
        checked_by=str(raw.get("checked_by") or "").strip(),
        checked_at=str(raw.get("checked_at") or "").strip(),
        checked_sha=str(raw.get("checked_sha") or "").strip(),
    )


def how_made_blocker(h: HowMade | None) -> str | None:
    """承認を止める 1 行（文が無い・オーナーの確かめ前・確かめたあとに文が変わった）。"""
    if h is None:
        return f"説明欄の作り方の文がありません（config/{HOW_MADE_FILE}）"
    if not h.checked:
        return (
            "説明欄の作り方の文を、オーナーがまだ確かめていません"
            f"（config/{HOW_MADE_FILE}。文を変えたときも確かめ直す）"
        )
    return None
