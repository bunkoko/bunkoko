"""その台本のために描いた場面の絵（2026-12-28 オーナー「台本ごとに毎回描き直す想定です。」）。

1. `koten scenes todo` が、台本の語りのうち画面に文字の出ない所を文の切れ目で区切り、
   config/pictures/<回>/index.json に書く。声を作る前でもよい（秒は字数からの見積もり）
2. Claude が区切りごとに絵を描いて 01.svg・02.svg … に置き、index.json の title に何の絵かを書く
3. `koten scenes page` が、語りの文と絵を順に並べたページを作る。オーナーが「はい」と言った絵に
   `koten scenes accept --episode` で印を付ける。描き直した絵は、もう一度確かめるまで使わない
4. `koten visuals` が、印のある絵を、決めた文から出す

絵は「段落の ID#何番目の文」で語りにつなぐので、本物の声の時刻が見積もりと違ってもずれない。
語りが変わった絵は使わない（別の文の絵になるため）。使えない絵の所には、いつも使う場面の絵を
当てるか、短ければ前の絵を続ける（koten.visuals.scenes.fill_gaps）。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Self
from xml.etree import ElementTree

from koten.media.model import (
    ChapterTiming,
    Line,
    SegmentTiming,
    Sentence,
    VoiceManifest,
    pair_sentences,
)
from koten.visuals.listener import cat_corners
from koten.visuals.moving import read_motion
from koten.visuals.shots import LISTENER_KIND, Beat, narration_beats, picture_beats

PICTURES_DIR = "pictures"  # config の下
INDEX = "index.json"
OLD_DIR = "old"  # 台本が変わって合わなくなった絵の置き場所
OWNER = "オーナー"
CHARS_PER_SEC = 7.0  # 語りの速さの見積もり（1 分 420 字）
MIN_SEC = 9.0  # 1 枚の絵を出す短いほうの秒数（区間が短ければ、これより短い）
MAX_BYTES = 400_000
NOT_DRAWN = "まだ描いていない"

_TAGS = {
    "svg", "defs", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path",
    "radialGradient", "linearGradient", "stop", "clipPath", "animate", "animateTransform",
}  # fmt: skip
_ATTRS = {
    "xmlns", "viewBox", "width", "height", "data-play", "data-loop", "id", "x", "y", "x1", "y1",
    "x2", "y2", "cx", "cy", "r", "rx", "ry", "fx", "fy", "d", "points", "offset", "transform",
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-linecap",
    "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "stroke-opacity", "opacity",
    "stop-color", "stop-opacity", "clip-path", "clip-rule", "gradientUnits", "gradientTransform",
    "attributeName", "type", "values", "from", "to", "by", "dur", "begin", "repeatCount",
    "additive", "accumulate", "calcMode", "keyTimes", "keySplines",
}  # fmt: skip
_SVG = "{http://www.w3.org/2000/svg}"


class PicturesError(RuntimeError):
    pass


@dataclass
class Picture:
    n: int
    chapter_id: str
    chapter: str  # 章の題
    seconds: float  # 見積もり
    lines: list[str]  # 中の文の鍵。初めの文から出す
    text: str  # この絵が出ているあいだの語り
    before: str = ""  # すぐ前に、画面の文字と一緒に読む語り（描くときの手がかり）
    starts: list[float] = field(default_factory=list)  # 中の文の始まり（絵の始まりから。見積もり）
    cat: str = ""  # 猫が座る隅（left・right。猫のいない回は空）
    title: str = ""  # 何の絵か
    checked_by: str = ""
    checked_at: str = ""
    checked_sha: str = ""

    @property
    def name(self) -> str:
        return f"{self.n:02d}"

    @property
    def label(self) -> str:
        return f"{self.n} 枚目"

    @property
    def layout(self) -> str:
        """文字の置き方。この絵には文字を重ねない（重ねる絵は koten.visuals.screens）。"""
        return ""


@dataclass
class PictureSet:
    ITEM: ClassVar[type[Picture]] = Picture
    SUFFIX: ClassVar[str] = ".svg"

    episode_id: str
    made: str
    folder: Path
    pictures: list[Picture] = field(default_factory=list)
    persona: str = ""  # 例え話の人物（呼び名・仕事・暮らし）。どの絵でも同じ人に描くため

    def path(self, p: Picture) -> Path:
        return self.folder / f"{p.name}{self.SUFFIX}"

    def issues(self, p: Picture) -> list[str]:
        """絵の問題。空なら使える。"""
        path = self.path(p)
        return picture_issues(path.read_text("utf-8")) if path.is_file() else [NOT_DRAWN]

    def sha(self, p: Picture) -> str:
        """いまの絵の指紋。まだ描いていなければ空。"""
        path = self.path(p)
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else ""

    def mark(self, p: Picture) -> str:
        """いまの絵と、その絵が出ているあいだの語り（と文字の置き方）の指紋。オーナーの答えと印は、
        これに付ける。絵を描き直しても、語りが変わっても、番号がずれても、前の「はい」は使わない。"""
        body = "\n".join((self.sha(p), p.layout, p.text))
        return hashlib.sha256(body.encode()).hexdigest()[:16]

    def checked(self, p: Picture) -> bool:
        """オーナーが確かめた絵で、そのあと、絵も語りも変わっていない。"""
        return p.checked_by == OWNER and p.checked_sha == self.mark(p)

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "made": self.made,
            "persona": self.persona,
            "pictures": [asdict(p) for p in self.pictures],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], folder: Path) -> Self:
        found = [cls.ITEM(**x) for x in data["pictures"]]
        about = (str(data[k]) for k in ("episode_id", "made"))
        return cls(*about, folder, found, str(data.get("persona") or ""))

    @classmethod
    def load(cls, folder: Path, episode_id: str) -> Self | None:
        """回の絵の一覧。まだ作っていない回は None。"""
        path = folder / INDEX
        if not path.is_file():
            return None
        try:
            out = cls.from_dict(json.loads(path.read_text("utf-8")), folder)
        except (ValueError, KeyError, TypeError) as e:
            raise PicturesError(f"{path} を読めません（{e}）") from e
        if out.episode_id != episode_id:
            raise PicturesError(f"{path} は別の回（{out.episode_id}）の絵の一覧です")
        if [p.n for p in out.pictures] != list(range(1, len(out.pictures) + 1)):
            raise PicturesError(f"{path} の番号 n が、1 からの続き番号になっていません")
        return out

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f"{INDEX}.tmp"
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1) + "\n", "utf-8")
        tmp.replace(self.folder / INDEX)


def pictures_dir(config_dir: Path, episode_id: str) -> Path:
    return config_dir / PICTURES_DIR / episode_id


def load_pictures(config_dir: Path, episode_id: str) -> PictureSet | None:
    return PictureSet.load(pictures_dir(config_dir, episode_id), episode_id)


# --- 区切り -------------------------------------------------------------------


def estimate_timing(
    lines: Sequence[Line],
    episode_id: str,
    *,
    pause_sentence: float = 0.25,
    pause_segment: float = 0.6,
    pause_chapter: float = 1.2,
) -> VoiceManifest:
    """声を作る前の、字数からの時刻の見積もり（koten.voice.synth の manifest と同じ形）。"""
    chapters: list[ChapterTiming] = []
    offset = 0.0
    for chapter_id in dict.fromkeys(x.chapter_id for x in lines):
        group = [x for x in lines if x.chapter_id == chapter_id]
        now = 0.0
        segments: list[SegmentTiming] = []
        for line in group:
            pairs = pair_sentences(line.display, line.reading) or [(line.display, line.reading)]
            start = now
            sents: list[Sentence] = []
            for display, reading in pairs:
                sec = max(len(display) / CHARS_PER_SEC - pause_sentence, 0.5)
                sents.append(Sentence(display, reading, now, now + sec))
                now += sec + pause_sentence
            end = now - pause_sentence
            seg = SegmentTiming(
                line.seg_id, line.kind, start, end, line.display, line.reading, line.visual, sents
            )
            segments.append(seg)
            now = max(end + pause_segment, start + line.hold_sec)
        duration = now - pause_segment + pause_chapter
        chapters.append(
            ChapterTiming(
                chapter_id, group[0].role, group[0].chapter_title, "", offset, duration, segments
            )
        )
        offset += duration
    return VoiceManifest(episode_id, 0, 1.0, "", 0, chapters)


def split_narration(
    manifest: VoiceManifest, cards: Mapping[str, str], *, min_sec: float = MIN_SEC
) -> list[Picture]:
    """文字の出ない語りを min_sec 秒以上に区切り、区切りごとの、まだ描いていない絵にする。"""
    order = [
        (seg.seg_id, seg.display)
        for ch in manifest.chapters
        for seg in ch.segments
        if seg.kind != LISTENER_KIND
    ]
    place = {sid: i for i, (sid, _) in enumerate(order)}
    begins = {
        f"{seg.seg_id}#{i}": sent.start
        for ch in manifest.chapters
        for seg in ch.segments
        for i, sent in enumerate(seg.sentences)
    }
    corner = cat_corners(manifest)
    out: list[Picture] = []
    for beat in narration_beats(manifest, dict(cards), min_shot=min_sec):
        if not beat.lines:
            continue
        before: list[str] = []
        if beat.lines[0].endswith("#0"):
            i = place[beat.seg_ids[0]] - 1
            while i >= 0 and order[i][0] in cards:
                before.insert(0, order[i][1])
                i -= 1
        out.append(
            Picture(
                n=len(out) + 1,
                chapter_id=beat.chapter_id,
                chapter=beat.chapter,
                seconds=round(beat.seconds, 1),
                lines=list(beat.lines),
                text=beat.text,
                before="".join(before),
                starts=[round(begins[x] - beat.start, 1) for x in beat.lines],
                cat=corner[beat.chapter_id],
            )
        )
    return out


def same_place(a: Picture, b: Picture) -> bool:
    """同じ語りで、文字の置き方も同じか（描いた絵を、そのまま使えるか）。"""
    return (a.text, a.layout) == (b.text, b.layout)


def put_aside(found: PictureSet, p: Picture, body: bytes) -> None:
    """使わなくなった絵を、old フォルダに残す。"""
    (found.folder / OLD_DIR).mkdir(exist_ok=True)
    name = f"{p.name}-{hashlib.sha256(body).hexdigest()[:8]}{found.SUFFIX}"
    (found.folder / OLD_DIR / name).write_bytes(body)


def renew(old: PictureSet | None, new: PictureSet) -> tuple[int, int]:
    """新しい区切りを書く。語りと文字の置き方が同じ絵は、描いた絵と印を持ち越す。

    語りが変わって合わなくなった絵は old フォルダに残す。（持ち越した数, 残した数）を返す。
    """
    drawn: list[tuple[Picture, bytes]] = []
    for p in old.pictures if old else []:
        if old.path(p).is_file():
            drawn.append((p, old.path(p).read_bytes()))
    new.folder.mkdir(parents=True, exist_ok=True)
    left = list(drawn)
    kept: list[tuple[Picture, bytes]] = []
    for p in new.pictures:
        found = next((x for x in left if same_place(x[0], p)), None)
        if found is None:
            continue
        left.remove(found)
        was = found[0]
        p.title, p.checked_by = was.title, was.checked_by
        p.checked_at, p.checked_sha = was.checked_at, was.checked_sha
        kept.append((p, found[1]))
    for was, body in left:
        put_aside(new, was, body)
    for was, _ in drawn:
        old.path(was).unlink()
    for p, body in kept:
        new.path(p).write_bytes(body)
    new.save()
    return len(kept), len(left)


# --- 絵の確かめ ---------------------------------------------------------------


def _seconds(value: str) -> float | None:
    got = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)s", value.strip())
    return float(got.group(1)) if got else None


def picture_issues(svg: str) -> list[str]:
    """絵の問題。空なら使える。線と形だけの絵で、外を読まず、動きが動画にしたときと同じになること。"""
    if len(svg.encode("utf-8")) > MAX_BYTES:
        return [f"大きすぎる（{MAX_BYTES // 1000} KB まで）"]
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as e:
        return [f"SVG として読めない（{e}）"]
    out: list[str] = []
    if root.tag != f"{_SVG}svg" or root.get("viewBox") != "0 0 1920 1080":
        out.append('根の要素が <svg viewBox="0 0 1920 1080"> でない')
    tags = {x.tag.removeprefix(_SVG) for x in root.iter()}
    if odd := sorted(tags - _TAGS):
        out.append(f"使えない要素：{'・'.join(odd)}")
    attrs = {k for x in root.iter() for k in x.keys()}
    if odd := sorted(attrs - _ATTRS):
        out.append(f"使えない属性：{'・'.join(odd)}")
    for x in root.iter():
        for value in x.attrib.values():
            if "url(" in value and not re.fullmatch(r"url\(#[\w-]+\)", value.strip()):
                out.append(f"外を読む指定：{value[:40]}")
    if any((x.text or "").strip() or (x.tail or "").strip() for x in root.iter()):
        out.append("文字が入っている")
    return out + _motion_issues(svg, root)


def _motion_issues(svg: str, root: ElementTree.Element) -> list[str]:
    """動きの長さが data-play・data-loop と合うか。合わないと、動画で途中で切れたり飛んだりする。"""
    try:
        motion = read_motion(svg)
    except ValueError as e:
        return [str(e)]
    moves = [x for x in root.iter() if x.tag.removeprefix(_SVG).startswith("animate")]
    if motion is None:
        return ["動きがあるのに、根の要素に data-play・data-loop が無い"] if moves else []
    if not moves:
        return ["data-play・data-loop があるのに、動きが無い"]
    out: list[str] = []
    for x in moves:
        what = f"{x.get('attributeName')} の動き"
        begin, dur = _seconds(x.get("begin", "0s")), _seconds(x.get("dur", ""))
        if begin is None or not dur:
            out.append(f"{what}：begin と dur は「1.5s」の形で書く")
            continue
        count = x.get("repeatCount", "1")
        if count == "indefinite":
            if not motion.loop:
                out.append(f"{what}：くり返すのに data-loop が無い")
            elif begin > motion.play + 1e-6:
                out.append(f"{what}：くり返しの始めが data-play より遅い")
            elif abs(round(motion.loop / dur) * dur - motion.loop) > 1e-3:
                out.append(f"{what}：data-loop が、くり返しの長さ（{dur:g} 秒）で割り切れない")
            continue
        try:
            end = begin + dur * float(count)
        except ValueError:
            out.append(f"{what}：repeatCount が数でない")
            continue
        if end > motion.play + 1e-6:
            out.append(f"{what}：{end:g} 秒まで動くのに data-play が {motion.play:g} 秒")
        if x.get("fill") != "freeze":
            out.append(f'{what}：1 回だけの動きに fill="freeze" が無い（終わると元に戻る）')
    return list(dict.fromkeys(out))


def accept_pictures(found: PictureSet, numbers: Sequence[int], *, day: str) -> list[Picture]:
    """オーナーが「はい」と言った絵に印を付ける。描いていない・問題のある絵があれば何も書かない。"""
    by_n = {p.n: p for p in found.pictures}
    bad: list[str] = []
    for n in numbers:
        p = by_n.get(n)
        if p is None:
            bad.append(f"{n} 番は無い")
        elif issues := found.issues(p):
            bad.append(f"{p.label}：{'／'.join(issues)}")
    if bad:
        raise PicturesError("印を付けられない絵があります（" + "、".join(bad) + "）")
    got = [by_n[n] for n in dict.fromkeys(numbers)]
    for p in got:
        p.checked_by, p.checked_at, p.checked_sha = OWNER, day, found.mark(p)
    found.save()
    return got


# --- 動画で使う ---------------------------------------------------------------


def usable_pictures(found: PictureSet, manifest: VoiceManifest) -> tuple[list[Picture], list[str]]:
    """使える絵と、使えない絵の理由。"""
    said = {
        f"{seg.seg_id}#{i}": x.display
        for ch in manifest.chapters
        for seg in ch.segments
        for i, x in enumerate(seg.sentences)
    }
    good: list[Picture] = []
    why: dict[str, list[int]] = {}
    for p in found.pictures:
        issues = found.issues(p)
        if issues == [NOT_DRAWN]:
            reason = NOT_DRAWN
        elif not found.checked(p):
            reason = "オーナーがまだ確かめていない"
        elif "".join(said.get(k, "") for k in p.lines) != p.text:
            reason = "描いたあとで語りが変わった"
        elif issues:
            reason = "絵のファイルに問題がある"
        else:
            good.append(p)
            continue
        why.setdefault(reason, []).append(p.n)
    return good, [f"{r}（{'・'.join(map(str, ns))} 枚目）" for r, ns in why.items()]


def place_pictures(
    found: PictureSet,
    good: Sequence[Picture],
    manifest: VoiceManifest,
    cards: Mapping[str, str],
) -> tuple[list[Beat], list[str | None]]:
    """本物の声の時刻での、語りの区切りと、区切りごとの絵の名前（good に無い絵の所は None）。"""
    usable = {p.n for p in good}
    first = {p.lines[0]: p.name if p.n in usable else None for p in found.pictures}
    return picture_beats(manifest, dict(cards), first)


def unlisted(found: PictureSet, beats: Sequence[Beat]) -> list[Beat]:
    """絵の一覧に無い語りのある区切り（一覧を作ったあとで足した語りなど）。"""
    known = {k for p in found.pictures for k in p.lines}
    return [b for b in beats if any(k not in known for k in b.lines)]
