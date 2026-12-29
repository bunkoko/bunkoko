"""ChatGPT の画面の絵に、確かめた文字を重ねて動画に出す（使い方は docs/chatgpt_screens.md）。

2026-12-29 オーナー「質問3:はい」：絵だけを ChatGPT に描いてもらい、数字・引用・出典の文字は
プログラムで重ねる。

1. `koten scenes brief` が、台本の画面の一覧を config/screens/<回>/index.json に書く
2. ChatGPT の絵を、`koten scenes put` がそろえて 01.png・02.png … に置く（koten.visuals.drawn）
3. `koten scenes page` が、文字と黒い猫を重ねた姿のページを作る。オーナーが「はい」と言った絵に、
   `koten scenes accept --episode` で印を付ける
4. `koten visuals` が、印のある絵に、いまの台帳の文字を重ねて動画に出す

画面は語りの文につなぐので、本物の声の時刻が見積もりと違ってもずれない。語りが変わった画面の絵は
使わない。「はい」の絵が無い画面は、文字だけの画面か、いつも使う場面の絵で埋める（koten.media.produce）。
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self

import numpy as np

from koten.media.model import (
    CardSpec,
    ChapterTiming,
    Shot,
    ThumbSpec,
    VoiceManifest,
    split_sentences,
)
from koten.visuals.cards import (
    CARD_TEMPLATES,
    DESIGN_HEIGHT,
    _browser,
    _new_page,
    _read_template,
    _shoot,
    _warn,
    _write,
    card_page,
    photo_data_uri,
    render_overlays,
)
from koten.visuals.drawn import PICTURE_SIZE, SCREENS_DIR, left_edge, look, read_rgb, take_in
from koten.visuals.listener import IDLE, CatFrame, cat_corners
from koten.visuals.pictures import (
    NOT_DRAWN,
    Picture,
    PicturesError,
    PictureSet,
    put_aside,
    same_place,
)
from koten.visuals.shots import HOLD_CARD, LISTENER_KIND, Beat, card_kinds

if TYPE_CHECKING:
    from koten.media.screen_brief import Screen

STYLE = "on_picture.css"  # templates の下。文字を絵に重ねるときの見た目
GROUND = "#1c2024"  # 決まりの背景の色
BAND = (0.09, 0.74)  # 文字を重ねる高さ（画面の高さとの比。on_picture.css の #fit と同じ）
SIDE, GAP = 120, 40  # 文字の左の余白・文字と絵のあいだ（px。幅 1920 のとき）
ROOM_MIN, ROOM_MAX = 700, 1040  # 文字を置く幅
CAT_BOX = {  # 黒い猫が座る隅（koten.visuals.listener）
    "left": ("左下のすみ（黒い猫が座る所）", (0.0, 0.75, 0.1, 1.0)),
    "right": ("右下のすみ（黒い猫が座る所）", (0.9, 0.75, 1.0, 1.0)),
}
TITLE_BOX = ("上の 2 割（章の題を置く所）", (0.0, 0.0, 1.0, 0.18))
NOT_CHECKED = "オーナーがまだ確かめていない"
CHANGED = "一覧を作ったあとで語りが変わった"

_BLANK = (
    '<!DOCTYPE html><html lang="ja"><head><style>html,body{margin:0;height:100%}</style></head>'
    "<body></body></html>"
)


@dataclass
class ScreenPicture(Picture):
    """画面 1 枚。lines に、章の題の段落は入らない。"""

    title_card: str = ""  # 章の題の段落の ID（題を出す画面だけ）
    text_card: str = ""  # 文字の段落の ID（文字のある画面だけ）

    @property
    def label(self) -> str:
        return f"画面{self.n}"

    @property
    def layout(self) -> str:
        """文字の置き方：text（左に文字）・title（上に章の題だけ）・talk（絵だけ）。"""
        return "text" if self.text_card else "title" if self.title_card else "talk"

    @property
    def frames(self) -> list[tuple[str, str]]:
        """画面の中で順に出る姿と、出す文字の段落の ID。"""
        found = [("title", self.title_card), ("text", self.text_card)]
        return [(k, v) for k, v in found if v] or [("talk", "")]


@dataclass
class ScreenSet(PictureSet):
    ITEM: ClassVar[type[Picture]] = ScreenPicture
    SUFFIX: ClassVar[str] = ".png"

    # 一覧を書いたときの文字（段落の ID → 中身）と、サムネイルの文字。DB の無い所で、文字を重ねた
    # 見本を作るため。動画には、いまの台帳の文字を使う
    specs: dict[str, CardSpec] = field(default_factory=dict)
    thumbs: list[ThumbSpec] = field(default_factory=list)
    looks: dict[str, str] = field(default_factory=dict)  # くり返し出る人の姿（ChatGPT に渡した文）

    def issues(self, p: Picture) -> list[str]:
        path = self.path(p)
        if not path.is_file():
            return [NOT_DRAWN]
        head = path.read_bytes()[:24]  # PNG の印・IHDR・幅・高さ
        size = tuple(int.from_bytes(head[i : i + 4]) for i in (16, 20))
        if not head.startswith(b"\x89PNG") or size != PICTURE_SIZE:
            return ["そろえていない絵（uv run koten scenes put で置く）"]
        return []

    def to_dict(self) -> dict[str, Any]:
        return super().to_dict() | {
            "specs": {k: asdict(v) for k, v in self.specs.items()},
            "thumbs": [asdict(x) for x in self.thumbs],
            "looks": self.looks,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], folder: Path) -> Self:
        out = super().from_dict(data, folder)
        out.specs = {k: CardSpec(**v) for k, v in data["specs"].items()}
        out.thumbs = [ThumbSpec(**x) for x in data["thumbs"]]
        out.looks = data.get("looks") or {}
        return out


def screens_dir(config_dir: Path, episode_id: str) -> Path:
    return config_dir / SCREENS_DIR / episode_id


def load_screens(config_dir: Path, episode_id: str) -> ScreenSet | None:
    return ScreenSet.load(screens_dir(config_dir, episode_id), episode_id)


def screen_pictures(screens: Sequence[Screen], corners: Mapping[str, str]) -> list[ScreenPicture]:
    """画面の一覧（koten.media.screen_brief）から、まだ描いていない絵の並び。"""
    return [
        ScreenPicture(
            n=x.n,
            chapter_id=x.chapter_id,
            chapter=x.chapter,
            seconds=round(x.seconds, 1),
            lines=x.lines,
            text=x.talk,
            cat=corners.get(x.chapter_id, ""),
            title_card=x.title_card,
            text_card=x.text_card,
        )
        for x in screens
    ]


def put_screen(found: ScreenSet, n: int, source: Path) -> tuple[Path, list[str]]:
    """オーナーが保存した絵をそろえて、画面 n の絵として置く。置いた場所と、気になる所。"""
    p = next((x for x in found.pictures if x.n == n), None)
    if p is None:
        raise PicturesError(f"画面{n} はありません（1〜{len(found.pictures)}）")
    boxes = [CAT_BOX[p.cat]] if p.cat else []
    boxes += [TITLE_BOX] if p.layout == "title" else []
    dest = found.path(p)
    before = dest.read_bytes() if dest.is_file() else b""
    checked = found.checked(p)
    notes = take_in(
        source,
        dest,
        grounds=(GROUND,),
        text_left=p.layout == "text",
        text_band=BAND,
        clear=dict(boxes),
    )
    if before and before != dest.read_bytes():
        if checked:
            put_aside(found, p, before)
        lost = "オーナーの「はい」は外れる。前の絵は old に残した"
        notes.insert(0, f"前の絵を置き換えた（{lost if checked else '番号は合っているか'}）")
    same = [x.n for x in found.pictures if x is not p and found.sha(x) == found.sha(p)]
    if same:
        notes.append(f"画面{spans(same)} と同じ絵（同じ絵は 1 本の動画で 1 か所だけ）")
    return dest, notes


def spans(numbers: Sequence[int]) -> str:
    """番号の並び。続いた番号はまとめる（1〜3・7）。"""
    out: list[list[int]] = []
    for n in sorted(numbers):
        if out and n == out[-1][-1] + 1:
            out[-1].append(n)
        else:
            out.append([n])
    return "・".join(f"{x[0]}〜{x[-1]}" if len(x) > 1 else f"{x[0]}" for x in out)


def ready_screens(found: ScreenSet, now: ScreenSet) -> tuple[dict[int, Path], list[str]]:
    """いまの台本の画面の番号 → 使ってよい絵。絵を使えない画面の理由も返す。

    理由に書く番号は、絵がある画面では、一覧（オーナーのページと、絵のファイル）の番号。語りが
    変わって一覧に無い画面だけ、いまの台本で数えた番号。"""
    left = list(found.pictures)
    ready: dict[int, Path] = {}
    why: dict[str, list[int]] = {}
    for p in now.pictures:
        was = next((x for x in left if same_place(x, p)), None)
        n = was.n if was else p.n
        if was is None:
            reason = CHANGED
        else:
            left.remove(was)
            if issues := found.issues(was):
                reason = issues[0]
            elif not found.checked(was):
                reason = NOT_CHECKED
            else:
                ready[p.n] = found.path(was)
                continue
        why.setdefault(reason, []).append(n)
    return ready, [f"{reason}：画面{spans(ns)}" for reason, ns in why.items()]


# --- 時刻 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """画面の中で、同じ姿が続くあいだ。"""

    chapter_id: str
    start: float  # 章の頭から
    end: float
    screen: ScreenPicture
    frame: str  # title（章の題）・text（文字）・talk（文字の無い語り）
    card: str  # 出す文字の段落の ID。talk は空

    @property
    def shown(self) -> str:
        """ChatGPT の絵で出す姿。章の題だけの画面は、語りのあいだも題を出したままにする。"""
        return "title" if self.screen.layout == "title" else self.frame


def _line_starts(ch: ChapterTiming) -> dict[str, float]:
    """文の鍵 → その文が始まる時刻（章の頭から）。段落の初めの文は、段落の始まり。

    読みの句点の数が画面の文とちがう段落は、声が 1 つながりなので、字数の割合で分ける。"""
    out: dict[str, float] = {}
    for seg in ch.segments:
        if seg.kind == LISTENER_KIND:
            continue  # 猫の一言のあいだは、前の画面を出したまま
        times = [x.start for x in seg.sentences[1:]]
        said = [len(x) for x in split_sentences(seg.display)]
        if len(seg.sentences) == 1 and len(said) > 1:
            pace = (seg.end - seg.start) / sum(said)
            times = [seg.start + pace * n for n in accumulate(said[:-1])]
        for i, at in enumerate([seg.start, *times]):
            out[f"{seg.seg_id}#{i}"] = min(max(at, 0.0), ch.duration)
    return out


def take_screens(manifest: VoiceManifest) -> list[ScreenPicture]:
    """人の一言のあいだの画面（番号は 0）。一覧のあとで録るので ChatGPT の絵は無く、いつも使う場面の
    絵を当てる。短い一言のあいだは、前の画面を出したままにする。"""
    from koten.media.screen_brief import build_screens

    out: list[ScreenPicture] = []
    for ch in manifest.chapters:
        for seg in ch.segments:
            if seg.kind != "human_take" or seg.end - seg.start < HOLD_CARD:
                continue
            only = replace(manifest, chapters=[replace(ch, offset=0.0, segments=[seg])])
            found = screen_pictures(build_screens(only, []), cat_corners(manifest))
            out += [replace(p, n=0) for p in found]
    return out


def screen_parts(screens: Sequence[ScreenPicture], manifest: VoiceManifest) -> list[Part]:
    """声の時刻での、画面の切り替え。どの章も、頭から終わりまで、すき間なく並べる。"""
    out: list[Part] = []
    for ch in manifest.chapters:
        starts = _line_starts(ch)
        cuts: list[tuple[float, ScreenPicture, str, str]] = []
        for p in screens:
            frames = [(f"{sid}#0", frame, sid) for frame, sid in p.frames if sid]
            if not p.text_card:
                frames.append((p.lines[0], "talk", ""))
            cuts += [(starts[k], p, frame, sid) for k, frame, sid in frames if k in starts]
        if not cuts:
            raise PicturesError(f"章「{ch.title}」の声が、台本と合いません（koten voice が先）")
        cuts.sort(key=lambda x: x[0])
        times = [0.0, *(x[0] for x in cuts[1:]), ch.duration]
        out += [
            Part(ch.chapter_id, a, b, *cut[1:])
            for cut, a, b in zip(cuts, times, times[1:], strict=False)
            if b > a
        ]
    return out


def talk_beats(parts: Sequence[Part], ready: Collection[int]) -> list[Beat]:
    """ChatGPT の絵の無い画面のうち、文字の出ない語り（いつも使う場面の絵を当てる所）。"""
    out: list[Beat] = []
    run, last = 0, -2
    for i, x in enumerate(parts):
        if x.screen.n in ready or x.frame != "talk":
            continue
        if last != i - 1 or parts[last].chapter_id != x.chapter_id:
            run += 1  # あいだに別の画面が入ったら、続きと数えない
        last = i
        said = x.screen
        out.append(Beat(x.chapter_id, said.chapter, f"{run}", x.start, x.end, said.text, ()))
    return out


def part_shots(
    parts: Sequence[Part],
    images: Sequence[str],
    ready: Collection[int],
    manifest: VoiceManifest,
    *,
    loops: Mapping[str, tuple[int, int]],
) -> list[Shot]:
    """姿ごとの画像から、ショットの並び。続けて同じ画像なら 1 つにまとめる。

    ready は、ChatGPT の絵を使う画面の番号。loops は動く絵だけ（build_scene_shots と同じ）。"""
    kinds = card_kinds(manifest)
    segs = {ch.chapter_id: ch.segments for ch in manifest.chapters}
    out: list[Shot] = []
    for part, image in zip(parts, images, strict=True):
        here = [
            seg.seg_id
            for seg in segs[part.chapter_id]
            if seg.start < part.end and seg.end > part.start
        ]
        last = out[-1] if out else None
        if last and (last.chapter_id, last.image) == (part.chapter_id, image):
            last.duration = part.end - last.start
            last.seg_ids = list(dict.fromkeys([*last.seg_ids, *here]))
            continue
        # 絵に章の題だけを重ねた画面は、語りの画面と数える（猫がしっぽを振ってよい）
        calm = part.frame == "talk" or (part.screen.n in ready and part.screen.layout == "title")
        loop = loops.get(image)
        out.append(
            Shot(
                chapter_id=part.chapter_id,
                start=part.start,
                duration=part.end - part.start,
                image=image,
                motion="play" if loop else "still",
                kind="scene" if calm else kinds[part.card],
                seg_ids=here,
                loop_from=loop[0] if loop else 0,
                loop_len=loop[1] if loop else 0,
            )
        )
    return out


# --- 絵に文字を重ねる -----------------------------------------------------------


def text_room(rgb: np.ndarray) -> int:
    """文字を置ける幅（px）：絵のいちばん左の手前まで。"""
    return min(max(round(left_edge(rgb, BAND) * 1920) - SIDE - GAP, ROOM_MIN), ROOM_MAX)


def _page(
    spec: CardSpec | None, template: str, style: str, *, top: bool, over: Path | None
) -> tuple[str, tuple[int, ...]]:
    """カードの HTML を、絵に重ねる見た目にしたもの。spec が無ければ、絵だけ。

    over は、いちばん上に重ねる、画面と同じ大きさの画像（黒い猫）。"""
    page, sizes = card_page(spec, template) if spec else (_BLANK, (40,))
    page = page.replace("</head>", f"<style>{style}</style></head>", 1)
    names = [spec.type if spec else "blank", *(["top"] if top else [])]
    page = page.replace("<html ", f'<html class="{" ".join(names)}" ', 1)
    if over:
        cover = "position:fixed;left:0;top:0;width:100%;height:100%"
        cat = f'<img alt="" style="{cover}" src="{photo_data_uri(over)}">'
        page = page.replace("</body>", f"{cat}</body>", 1)
    return page, sizes


def look_screens(
    found: ScreenSet,
    out: Path,
    *,
    cats: Mapping[str, Path],
    templates_dir: Path,
    log: Callable[[str], None] = print,
) -> dict[int, list[str]]:
    """受け取った絵に、一覧の文字と、座った猫を重ねた姿を out に書く（動画より小さい）。

    画面の番号 → 画像（out からの相対パス）を返す。cats は猫の姿 → 絵（無ければ猫を重ねない）。"""
    drawn = [p for p in found.pictures if not found.issues(p)]
    places = sorted({p.cat for p in drawn if p.cat}) if cats else []
    sits = [CatFrame(f"{IDLE}-{x}", IDLE, x) for x in places]
    render_overlays(sits, out, cats=cats, templates_dir=templates_dir, log=log)
    images: dict[int, list[str]] = {p.n: [] for p in drawn}
    shown = render_screens(
        drawn,
        {p.n: found.path(p) for p in drawn},
        found.specs,
        out,
        width=1280,
        height=720,
        templates_dir=templates_dir,
        cats={x.place: out / x.image for x in sits},
        log=log,
    )
    for (n, _), rel in shown.items():
        images[n].append(rel)
    return images


def render_screens(
    screens: Sequence[ScreenPicture],
    art: Mapping[int, Path],
    specs: Mapping[str, CardSpec],
    out: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    templates_dir: Path,
    cats: Mapping[str, Path] | None = None,
    warnings: list[str] | None = None,
    log: Callable[[str], None] = print,
) -> dict[tuple[int, str], str]:
    """絵に文字を重ねて screens/<番号>-<姿>.png を書き、（番号, 姿）→ out からの相対パスを返す。

    art は画面の番号 → 絵、specs は段落の ID → 文字。cats（隅 → 猫の重ね絵）は、見本とページで、
    猫も重ねて見せるとき。動画では、猫はショットの重ね絵で出す。"""
    cache: dict[str, str] = {}
    looks = _read_template(templates_dir, STYLE, cache)
    done: dict[tuple[int, str], str] = {}
    if not screens:
        return done
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        for p in screens:
            rgb = read_rgb(art[p.n])
            top = p.layout == "title"
            room = 1920 - 2 * SIDE if top else text_room(rgb)
            style = (
                f"{looks}\n:root{{--bg:{look(rgb).ground};--art:url({photo_data_uri(art[p.n])});"
                f"--side:{SIDE}px;--room:{room}px}}"
            )
            for frame, sid in p.frames:
                spec = specs[sid] if sid else None
                name = CARD_TEMPLATES[spec.type] if spec else ""
                content, sizes = _page(
                    spec,
                    _read_template(templates_dir, name, cache) if name else "",
                    style,
                    top=top,
                    over=(cats or {}).get(p.cat),
                )
                png, fitted = _shoot(page, content, sizes)
                rel = f"screens/{p.name}-{frame}.png"
                _write(out / rel, png)
                done[p.n, frame] = rel
                if not fitted:
                    _warn(
                        f"{p.label}（章「{p.chapter}」）：文字をいちばん小さくしても、絵の左に"
                        f"収まりません。{rel} を見て、はみ出していれば絵を描き直してください",
                        warnings,
                        log,
                    )
    return done
