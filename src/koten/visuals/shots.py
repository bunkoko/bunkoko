"""画面の切り替え（ショットリスト。docs/m6_design.md・SPEC §8.10）。

章ごとに、音声の [0, 章の長さ] を、すき間なく重ならずにショットで覆う。

- 段落の区切りは段落の start（最初の段落は 0 から）。章の終わりの間は最後のショットに含める
- カードのある段落：その段落の区間を、そのカード1枚（still）
- 聞き手の猫の段落（kind が listener）：新しいショットにせず、直前の区間（カードでも写真でも）に
  含める。猫の絵と言葉は、ショットの重ね絵（overlays。koten.visuals.listener.place_cat）で出す
- 写真の段落（photo。author_card・page_image も今は写真）：続く写真の段落をまとめた区間を、
  min_shot〜max_shot 秒（目安 7 秒）の同じ長さに区切り、写真を順に当てる（zoom）。
  同じ長さに割るので、短すぎる端は出ない（端の分は前のショットたちに足される）

形式 S は写真を使わない（2026-12-27 オーナー「私の写真ではなくAIに作らせたい」）。文字の出ない
語りの区間を、文の切れ目で min_shot 秒以上の区切り（Beat）に分け、区切りごとに場面の絵を出す
（build_scene_shots）。隣の区切りが同じ絵なら 1 枚にまとめる。カードのすぐあとの、min_shot 秒に
足りない語りは、カードを出したままにする。その台本のために描いた絵（koten.visuals.pictures）が
ある回は、絵ごとに決めた文から出す（picture_beats）
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from koten.media.model import ChapterTiming, SegmentTiming, Shot, ShotList, VoiceManifest

TARGET_SHOT = 7.0  # 写真を替える目安の秒数
MIN_BEAT = 5.0  # 場面の絵を出す短いほうの秒数
MIN_PICTURE = 3.5  # その台本のために描いた絵を、カードのすぐあとに出す短いほうの秒数
# 描いた絵の無い語りがこれより短ければ、前のカードを出したままにする。絵の一覧
# （koten.visuals.pictures の MIN_SEC。字数からの見積もり）に載らない長さに、声の長さのずれを足した
# 数にして、一覧に無い所で絵が要るようにしない
HOLD_CARD = 12.0
CARD_KINDS = ("quote_card", "title_card", "chart")
LISTENER_KIND = "listener"  # 聞き手の猫の段（koten.script.s_listener.LISTENER_KIND と同じ）


def photo_pieces(length: float, min_shot: float, max_shot: float) -> int:
    """写真の区間をいくつに割るか。どれも min_shot〜max_shot に入り、目安の長さに近い数。

    区間が min_shot より短ければ1つ（それより短いショットは避けられない）。
    """
    if length <= min_shot:
        return 1
    lo = max(1, math.ceil(length / max_shot - 1e-9))
    hi = max(lo, math.floor(length / min_shot + 1e-9))
    return min(hi, max(lo, round(length / TARGET_SHOT)))


Span = tuple[str, float, float]  # 段落の ID・始め・終わり（章の頭から）
Run = tuple[float, float, list[Span], bool]  # 区間の始め・終わり・中の段落・カードか


def _runs(ch: ChapterTiming, cards: dict[str, str]) -> list[Run]:
    """章を、段落の区切りで区間に分ける。続く写真の段落は1つの区間にまとめる。

    段落の区間は、その段落の start から次の段落の start まで
    （最初の段落は 0 から、最後の段落は章の終わりまで）。
    長さが 0 の段落は飛ばす（カードでも映せない。前後の写真の区間は1つにつなぐ）。
    """
    if not ch.segments:
        return [(0.0, ch.duration, [], False)] if ch.duration > 0 else []
    bounds = [0.0]
    for seg in ch.segments[1:]:
        bounds.append(min(max(seg.start, bounds[-1]), ch.duration))
    bounds.append(ch.duration)
    runs: list[Run] = []
    for i, seg in enumerate(ch.segments):
        span = (seg.seg_id, bounds[i], bounds[i + 1])
        if span[2] <= span[1]:
            continue
        is_card = seg.seg_id in cards
        if runs and seg.kind == LISTENER_KIND:
            prev = runs[-1]  # 猫の段は、前の区間（カードでも写真でも）を延ばす
            runs[-1] = (prev[0], span[2], [*prev[2], span], prev[3])
        elif runs and not is_card and not runs[-1][3]:
            prev = runs[-1]
            runs[-1] = (prev[0], span[2], [*prev[2], span], False)
        else:
            runs.append((span[1], span[2], [span], is_card))
    return runs


def card_kinds(manifest: VoiceManifest) -> dict[str, str]:
    """段落の ID → その段落の文字の画面のショットの種類。"""
    kinds = {
        seg.seg_id: (seg.visual or {}).get("type") or ""
        for ch in manifest.chapters
        for seg in ch.segments
    }
    return {k: v if v in CARD_KINDS else "title_card" for k, v in kinds.items()}


def _card_shot(
    ch: ChapterTiming, start: float, end: float, sid: str, cards: dict[str, str], kinds: dict
) -> Shot:
    return Shot(
        chapter_id=ch.chapter_id,
        start=start,
        duration=end - start,
        image=cards[sid],
        motion="still",
        kind=kinds[sid],
        seg_ids=[sid],
    )


def build_shots(
    manifest: VoiceManifest,
    cards: dict[str, str],
    photos: list[str],
    *,
    width: int,
    height: int,
    fps: int,
    min_shot: float = 5.0,
    max_shot: float = 10.0,
) -> ShotList:
    """音声の時刻・カード（seg_id → 画像の相対パス）・写真（media からの相対パス）から ShotList。

    写真は回の中で順に当てる（足りなければ始めに戻る）。photos が空なら ValueError。
    """
    if not photos:
        raise ValueError("写真が0枚です（写真が無いときは、色だけの予備の画像を1枚渡してください）")
    if not 0 < min_shot <= max_shot:
        raise ValueError(f"min_shot（{min_shot}）と max_shot（{max_shot}）の大きさが合いません")
    kinds = card_kinds(manifest)
    shots: list[Shot] = []
    used = 0  # 当てた写真の数（回の中で通しで数える）
    for ch in manifest.chapters:
        for start, end, spans, is_card in _runs(ch, cards):
            if is_card:
                shots.append(_card_shot(ch, start, end, spans[0][0], cards, kinds))
                continue
            k = photo_pieces(end - start, min_shot, max_shot)
            # 区切りの時刻を先に決め、ショットの長さは隣の区切りの差にする（足すと区間の長さになる）
            cuts = [start + (end - start) * j / k for j in range(k)] + [end]
            for j in range(k):
                a, b = cuts[j], cuts[j + 1]
                shots.append(
                    Shot(
                        chapter_id=ch.chapter_id,
                        start=a,
                        duration=b - a,
                        image=photos[used % len(photos)],
                        motion="zoom",
                        kind="photo",
                        seg_ids=[sid for sid, s0, s1 in spans if s0 < b and s1 > a],
                    )
                )
                used += 1
    return ShotList(
        episode_id=manifest.episode_id, width=width, height=height, fps=fps, shots=shots
    )


@dataclass(frozen=True)
class Beat:
    """文字の出ない語りの区切り 1 つ（場面の絵を 1 枚当てる長さ）。"""

    chapter_id: str
    chapter: str  # 章の題
    run: str  # 続いた語りの区間の印（同じなら、あいだにカードが入らない）
    start: float  # 章の頭から
    end: float
    text: str  # この区切りの語り（猫の言葉は入れない）
    seg_ids: tuple[str, ...]
    lines: tuple[str, ...] = ()  # 中の文の鍵（段落の ID#段落の中で何番目の文か。0 から）

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class _Line:
    """語りの 1 文。"""

    start: float
    text: str
    sid: str
    key: str


def _lines(segs: dict[str, SegmentTiming], spans: Sequence[Span]) -> list[_Line]:
    """区間の中の文（猫の言葉は入れない）。文の時刻が無い段落は、段落を 1 文と数える。"""
    out: list[_Line] = []
    for sid, a, _ in spans:
        seg = segs[sid]
        if seg.kind == LISTENER_KIND:
            continue
        found = [_Line(x.start, x.display, sid, f"{sid}#{i}") for i, x in enumerate(seg.sentences)]
        out += found or [_Line(a, seg.display, sid, f"{sid}#0")]
    return out


def _beat(
    ch: ChapterTiming, run_start: float, start: float, end: float, group: list[_Line]
) -> Beat:
    return Beat(
        chapter_id=ch.chapter_id,
        chapter=ch.title,
        run=f"{ch.chapter_id}@{run_start:.3f}",
        start=start,
        end=end,
        text="".join(x.text for x in group),
        seg_ids=tuple(dict.fromkeys(x.sid for x in group)),
        lines=tuple(x.key for x in group),
    )


def _scene_runs(ch: ChapterTiming, cards: dict[str, str], min_shot: float) -> list[Run]:
    """_runs のうち、カードのすぐあとの min_shot 秒に足りない語りを、前のカードに含めたもの。"""
    out: list[Run] = []
    for run in _runs(ch, cards):
        if out and out[-1][3] and not run[3] and run[1] - run[0] < min_shot:
            prev = out[-1]
            out[-1] = (prev[0], run[1], [*prev[2], *run[2]], True)
        else:
            out.append(run)
    return out


def narration_beats(
    manifest: VoiceManifest, cards: dict[str, str], *, min_shot: float = MIN_BEAT
) -> list[Beat]:
    """文字の出ない語りを、文の切れ目で min_shot 秒以上の区切りに分ける。

    区切りは文の始まりで替わる。1 文が長ければ、区切りも長い。区間の終わりで min_shot 秒に
    足りない分は、前の区切りに足す（区間が 1 つの区切りより短いときだけ、短い区切りになる）。"""
    out: list[Beat] = []
    for ch in manifest.chapters:
        segs = {seg.seg_id: seg for seg in ch.segments}
        for start, end, spans, is_card in _scene_runs(ch, cards, min_shot):
            if is_card:
                continue
            groups: list[list[_Line]] = []
            opened = start
            for line in _lines(segs, spans):
                if not groups or line.start - opened >= min_shot:
                    opened = line.start if groups else start
                    groups.append([])
                groups[-1].append(line)
            if len(groups) > 1 and end - groups[-1][0].start < min_shot:
                last = groups.pop()
                groups[-1] += last
            groups = groups or [[]]
            cuts = [start, *(g[0].start for g in groups[1:]), end]
            for g, a, b in zip(groups, cuts, cuts[1:], strict=False):
                out.append(_beat(ch, start, a, b, g))
    return out


def picture_beats(
    manifest: VoiceManifest, cards: dict[str, str], first: Mapping[str, str | None]
) -> tuple[list[Beat], list[str | None]]:
    """その台本のために描いた絵がある回の、語りの区切りと、区切りごとの絵の名前。

    first は、絵を出し始める文の鍵 → 絵の名前（使えない絵は None）。絵は、次の絵の文か、カードまで
    出し続ける。使えない絵の区切りと、出し始める文の無い語りの区切りは、絵の名前が None（カードの
    すぐあとの短い語りは、区切りにせず、カードを出したままにする）。
    """
    beats: list[Beat] = []
    names: list[str | None] = []
    for ch in manifest.chapters:
        segs = {seg.seg_id: seg for seg in ch.segments}
        after_card = False
        for start, end, spans, is_card in _runs(ch, cards):
            if is_card:
                after_card = True
                continue
            groups: list[tuple[str | None, list[_Line]]] = []
            for line in _lines(segs, spans):
                if not groups or line.key in first:
                    groups.append((first.get(line.key), []))
                groups[-1][1].append(line)
            drawn = any(name is not None for name, _ in groups)
            if after_card and end - start < (MIN_PICTURE if drawn else HOLD_CARD):
                continue
            groups = groups or [(None, [])]
            cuts = [start, *(g[0].start for _, g in groups[1:]), end]
            for (name, g), a, b in zip(groups, cuts, cuts[1:], strict=False):
                beats.append(_beat(ch, start, a, b, g))
                names.append(name)
    return beats, names


def build_scene_shots(
    manifest: VoiceManifest,
    cards: dict[str, str],
    images: Sequence[str],
    *,
    width: int,
    height: int,
    fps: int,
    min_shot: float = MIN_BEAT,
    beats: Sequence[Beat] | None = None,
    loops: Mapping[str, tuple[int, int]] | None = None,
) -> ShotList:
    """カードと場面の絵から ShotList（形式 S）。images は区切りごとの画像。

    beats を省くと narration_beats の区切り。区切りの無い語りは、前のカードを出したままにする。
    loops は動く絵だけ：画像（短い動画）→（くり返しの始めのコマ, コマの数）。
    """
    if beats is None:
        beats = narration_beats(manifest, cards, min_shot=min_shot)
    if len(images) != len(beats):
        raise ValueError(f"場面の絵の数（{len(images)}）が、語りの区切り（{len(beats)}）と違います")
    kinds = card_kinds(manifest)
    by_run: dict[str, list[tuple[Beat, str]]] = {}
    for beat, image in zip(beats, images, strict=True):
        by_run.setdefault(beat.run, []).append((beat, image))
    shots: list[Shot] = []
    for ch in manifest.chapters:
        for start, end, spans, is_card in _runs(ch, cards):
            if is_card:
                shots.append(_card_shot(ch, start, end, spans[0][0], cards, kinds))
                continue
            here = by_run.get(f"{ch.chapter_id}@{start:.3f}")
            if here is None:
                shots[-1].duration = end - shots[-1].start  # カードを出したままにする
                continue
            first = len(shots)
            for beat, image in here:
                if len(shots) > first and shots[-1].image == image:
                    prev = shots[-1]
                    prev.duration = beat.end - prev.start
                    prev.seg_ids = list(dict.fromkeys([*prev.seg_ids, *beat.seg_ids]))
                    continue
                loop = (loops or {}).get(image)
                shots.append(
                    Shot(
                        chapter_id=ch.chapter_id,
                        start=beat.start,
                        duration=beat.end - beat.start,
                        image=image,
                        motion="play" if loop else "still",
                        kind="scene",
                        seg_ids=list(beat.seg_ids),
                        loop_from=loop[0] if loop else 0,
                        loop_len=loop[1] if loop else 0,
                    )
                )
    return ShotList(
        episode_id=manifest.episode_id, width=width, height=height, fps=fps, shots=shots
    )
