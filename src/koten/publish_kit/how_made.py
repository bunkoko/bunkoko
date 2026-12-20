"""説明欄とチャンネルの概要に書く「作り方」の決まった文（config/how_made.yaml）。

2026-12-20 オーナー（質問4）：数字と研究の確かめ・語りの声・助言ではないこと（写真の行は、その
あとの返事で外した）を、オーナーが確かめた決まった文で書く。AI に毎回書かせない。文を変えたら、
オーナーが確かめ直すまで回を承認できない（checked_sha が今の文の sha と合わない）。
指すものがあいまいな言い方（「元の資料」など）と、前後や置き場所で指す言い方（「すぐ下の」
「次の」・こそあど言葉。「この動画」「このチャンネル」と「」の中は除く）は、読み込みで止める
（koten.vague。2026-12-20 オーナー）。
lines は説明欄（回ごと）、about_lines はチャンネルの概要（一度だけ貼る。無ければ lines と同じ）。
take_line は、作り手が自分の声で録った一言を入れた回だけ、説明欄の lines の最後の行の前に入る
（2026-12-20 オーナー「最後の一言をない場合でも動画が作成できるように」）。{chapter} に、一言を
入れた章の題（説明欄の「▼目次」と同じ題）が入る。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

from koten.vague import pointing_phrases, vague_phrases

HOW_MADE_FILE = "how_made.yaml"
OWNER = "オーナー"
LINE_MAX = 120  # 1 行の字数の上限（説明欄で読める長さ）
CHAPTER_SLOT = "{chapter}"  # take_line の、一言を入れた章の題が入る所


class HowMadeError(ValueError):
    pass


@dataclass(frozen=True)
class HowMade:
    heading: str  # 説明欄の見出し（「▼この動画の作り方」）
    about_heading: str  # チャンネルの概要の見出し
    lines: tuple[str, ...]  # 説明欄の行
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""
    about_lines: tuple[str, ...] = ()  # チャンネルの概要の行（空なら lines と同じ）
    take_line: str = ""  # 作り手の声の一言を入れた回だけの行（{chapter} に章の題）

    @property
    def sha(self) -> str:
        return how_made_sha(
            self.heading, self.about_heading, self.lines, self.about_lines, self.take_line
        )

    @property
    def checked(self) -> bool:
        """オーナーが確かめた文のままか。"""
        return self.checked_by == OWNER and self.checked_sha == self.sha

    def description_lines(self, take_chapter: str = "") -> list[str]:
        """説明欄の節（見出しと「・」の行）。take_chapter（作り手の声の一言を入れた章の題）が
        あれば、take_line をその題で lines の最後の行の前に入れる。"""
        lines = list(self.lines)
        if take_chapter.strip() and self.take_line:
            line = self.take_line.replace(CHAPTER_SLOT, take_chapter.strip())
            lines.insert(max(len(lines) - 1, 0), line)
        return [self.heading, *(f"・{x}" for x in lines)]

    def about_text(self) -> str:
        """チャンネルの概要に貼る文。"""
        about = self.about_lines or self.lines
        return "\n".join([self.about_heading, *(f"・{x}" for x in about)])


def how_made_sha(
    heading: str,
    about_heading: str,
    lines: tuple[str, ...],
    about_lines: tuple[str, ...] = (),
    take_line: str = "",
) -> str:
    raw = "\n".join([heading, about_heading, *lines])
    if about_lines:  # 概要の行も確かめの対象（無い文の sha は前と同じ）
        raw += "\n\n" + "\n".join(about_lines)
    if take_line:  # 一言の行も確かめの対象
        raw += "\n\n" + take_line
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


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


def _text_lines(name: str, key: str, raw: object, *, required: bool) -> tuple[str, ...]:
    """lines・about_lines の行。空・改行・記号・長すぎる行・あいまいな言い方は HowMadeError。"""
    if raw is None and not required:
        return ()
    if not isinstance(raw, list) or not raw:
        raise HowMadeError(f"{name} の {key} に、作り方の文を 1 行ずつ書いてください")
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


def _take_line(name: str, raw: object) -> str:
    """take_line（無くてよい）。{chapter} がちょうど 1 つ・行の決まり（_text_lines と同じ）。"""
    if raw is None or raw == "":
        return ""
    line = str(raw).strip()
    if line.count(CHAPTER_SLOT) != 1:
        raise HowMadeError(
            f"{name} の take_line に、一言を入れた章の題の入る所 {CHAPTER_SLOT} を"
            " 1 つ書いてください"
        )
    _text_lines(name, "take_line", [line.replace(CHAPTER_SLOT, "章の題")], required=True)
    return line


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
    if not heading or not about:
        raise HowMadeError(f"{path.name} に heading と about_heading が要ります")
    for h in (heading, about):
        if err := _wording_error(f"{path.name} の見出し", h):
            raise HowMadeError(err)
    return HowMade(
        heading=heading,
        about_heading=about,
        lines=_text_lines(path.name, "lines", raw.get("lines"), required=True),
        about_lines=_text_lines(path.name, "about_lines", raw.get("about_lines"), required=False),
        take_line=_take_line(path.name, raw.get("take_line")),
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
