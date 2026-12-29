"""聞き手の猫の置き場所と姿（2026-12-22 オーナー「常に画面にいても良い。ずっと左下にいる必要も
ない。ただし常に動くのは目障りなのでやめたい」「2.はい」＝話す場面で姿を変える）。

- 猫を入れた回は、どの画面にも猫が座っている。動く絵は使わない（出入りの動きも付けない）
- 置き場所：章の題の画面では題の上の線の上（top）。ほかの画面では、章のあいだずっと同じ隅。
  左下（left）と右下（right）を章ごとに入れかえる。どこも、カードの文字の枠の外
- 姿：黙っているあいだは idle。話すあいだだけ、置き場所はそのままで、台本の slot の姿と吹き出し
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from koten.media.model import ShotList, VoiceManifest
from koten.visuals.cards import safe_name
from koten.visuals.shots import LISTENER_KIND

IDLE = "idle"
POSES = (IDLE, "open", "after_stat", "after_story")  # 絵のファイル名（.png）と同じ
CORNERS = ("left", "right")  # 章ごとに入れかえる
TOP = "top"
SETTLE_SEC = 1.0  # 話し終わりから画面の切り替えまでがこれより短ければ、姿を戻さずに待つ


@dataclass(frozen=True)
class CatFrame:
    """重ね絵 1 枚：ファイルの名前・姿・置き場所・猫の文（黙っている絵は空）。"""

    name: str
    pose: str
    place: str
    text: str = ""

    @property
    def image(self) -> str:
        """media からの相対パス。"""
        return f"overlays/{safe_name(self.name)}.png"


def cat_corners(manifest: VoiceManifest) -> dict[str, str]:
    """章 → 猫が座る隅。章ごとに左右を入れかえる。猫のいない回は、どの章も空の文字。"""
    listens = any(seg.kind == LISTENER_KIND for ch in manifest.chapters for seg in ch.segments)
    return {
        ch.chapter_id: CORNERS[n % len(CORNERS)] if listens else ""
        for n, ch in enumerate(manifest.chapters)
    }


def place_cat(
    shots: ShotList,
    manifest: VoiceManifest,
    *,
    title_cards: Collection[str],
    slots: Mapping[str, str],
    idle: bool = True,
) -> list[CatFrame]:
    """shots の overlays（ショットの頭からの秒）を埋めて、要る重ね絵を返す。猫の無い回は []。

    title_cards は章の題のカードの段落の ID、slots は猫の段の ID → 台本の slot。
    idle が False（猫の絵が無い）なら、話すあいだの吹き出しだけを出す。
    """
    corners = cat_corners(manifest)
    if not any(corners.values()):
        return []
    frames: dict[str, CatFrame] = {}
    for ch in manifest.chapters:
        cats = [seg for seg in ch.segments if seg.kind == LISTENER_KIND]
        for shot in shots.shots:
            if shot.chapter_id != ch.chapter_id:
                continue
            on_title = any(sid in title_cards for sid in shot.seg_ids)
            place = TOP if on_title else corners[ch.chapter_id]
            rest = CatFrame(f"{IDLE}-{place}", IDLE, place)
            at = 0.0
            for seg in cats:
                a = max(seg.start - shot.start, at)
                b = min(seg.end - shot.start, shot.duration)
                if b <= a:
                    continue
                if shot.duration - b < SETTLE_SEC:
                    b = shot.duration
                pose = slots.get(seg.seg_id, IDLE)
                talk = CatFrame(seg.seg_id, pose if pose in POSES else IDLE, place, seg.display)
                if idle:
                    _add(shot.overlays, frames, rest, at, a)
                _add(shot.overlays, frames, talk, a, b)
                at = b
            if idle:
                _add(shot.overlays, frames, rest, at, shot.duration)
    return list(frames.values())


def _add(
    overlays: list[dict], frames: dict[str, CatFrame], frame: CatFrame, a: float, b: float
) -> None:
    if round(b, 3) <= round(a, 3):
        return
    frames[frame.name] = frame
    overlays.append({"image": frame.image, "start": round(a, 3), "end": round(b, 3)})
