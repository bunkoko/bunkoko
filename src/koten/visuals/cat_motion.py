"""聞き手の猫のしっぽと歩き（2026-12-28 オーナー「3.よいです」。docs/m6_design.md）。

place_cat が置いた、じっと座る猫（overlays）の一部を、動く重ね絵に差しかえる。常には動かさない。

- しっぽ：黙って隅に座るあいだ、30 秒に 1 回くらい、2.4 秒だけしっぽの先を上げて下ろす。語りの絵
  の画面だけ。数字・昔の文章・題などのカードの画面では振らない
- 歩き：1 本に 3 回まで。章の題の画面で画面の外から入り、いちばん下を 9 秒ほどで横切って、その章の
  隅に座る。題の画面が先に終われば、続く語りの絵の画面にまたがって歩く。途中にカードか猫の言葉が
  ある章では歩かない

動く重ね絵は、overlays の {"image", "start", "end"} に "rate" などを足したもの（render の
_moving_input が読む）。絵の線は config/assets/cat/motion.json（しっぽ 13 コマ・歩き 24 コマ）。
1 コマは [体, ひげ]。歩きは [奥の足, 体と手前の足, ひげ] で、奥の足を後ろに描く（足が交差しても、
つながって見えないように。2026-12-28 オーナー「歩いてる時の猫の足が繋がって見える」）。
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from koten.media.model import ChapterTiming, Shot, ShotList, VoiceManifest
from koten.visuals.listener import CORNERS, IDLE, CatFrame
from koten.visuals.shots import LISTENER_KIND

MOTION_FILE = "motion.json"  # 猫の絵のフォルダの中
CALM_KINDS = ("scene", "photo")  # 文字の出ない語りの画面
UNIT = 170 / 190  # 絵の 1 目盛りの大きさ（px）。座った絵（幅 190 目盛り）を幅 170 で出すのと同じ
SIT_X = 6 + 104 * UNIT  # 左の隅に座った猫の、絵の原点
FLOOR_Y = 1074 - 10 * UNIT

TAIL_SEC = 2.4
TAIL_EVERY = 30.0  # 前に動いてからあける秒数
TAIL_MARGIN = 0.5  # しっぽと画面の切り替え・猫の言葉とのあいだ
TAIL_RATE = 15

CYCLE = 0.64  # 歩き 1 周の秒数
SPEED = 148 * UNIT / CYCLE  # 1 周で 148 目盛り進む（足が床をすべらない速さ）
WALK_FROM, WALK_TO = 2080.0, 185.0  # 左の隅へ歩くときの、絵の原点の始めと終わり
WALK_SEC = (WALK_FROM - WALK_TO) / SPEED
FADE = 0.26  # 歩く姿から座った姿へ替わる秒数
WALK_MAX = 3
WALK_GAP = 120.0
WALK_DELAYS = (0.0, 0.5, 1.0, 1.5)  # 座る所が画面の切り替えと重なるときに、歩き出しを遅らせる
WALK_BOX = (-200, -266, 400, 276)  # 歩くコマを切り抜く枠（絵の目盛り）
WALK_FRAMES = 24
INK, RIM = "#161616", "#f6f1e4"  # 座った絵（config/assets/cat）と同じ色
FAR_RIM = "#a39d90"  # 奥の足のふち（手前の足より暗くして、前後が分かるように）


def tail_lift(p: float) -> float:
    """しっぽの先の上がり（0〜1）。p は 0〜1 の進み。上げる → 少し下ろす → また上げる → 戻す。"""

    def ease(x: float) -> float:
        return x * x * (3 - 2 * x)

    if p < 0.3:
        return ease(p / 0.3)
    if p < 0.5:
        return 1 - 0.55 * ease((p - 0.3) / 0.2)
    if p < 0.68:
        return 0.45 + 0.4 * ease((p - 0.5) / 0.18)
    return 0.85 * (1 - ease((p - 0.68) / 0.32))


def add_motion(
    shots: ShotList, manifest: VoiceManifest, *, title_cards: Collection[str]
) -> tuple[list[CatFrame], list[str]]:
    """shots の overlays の一部を動く重ね絵にする。（足りない座った絵・要る動きの名前）を返す。"""
    by_chapter = {
        ch.chapter_id: sorted(
            (s for s in shots.shots if s.chapter_id == ch.chapter_id and s.duration > 0),
            key=lambda s: s.start,
        )
        for ch in manifest.chapters
    }
    scale = shots.height / 1080
    clips: list[str] = []
    frames: dict[str, CatFrame] = {}
    busy: list[tuple[float, float]] = []  # 歩いているあいだ（回の頭から）
    for ch, place, at in _pick_walks(manifest, by_chapter, title_cards):
        rest = CatFrame(f"{IDLE}-{place}", IDLE, place)
        frames[rest.name] = rest
        clips.append(f"walk-{place}")
        busy.append((ch.offset + at, ch.offset + at + WALK_SEC + FADE))
        for shot in by_chapter[ch.chapter_id]:
            if shot.start < at + WALK_SEC + FADE and shot.start + shot.duration > at:
                _walk_over(shot, at, place, rest, scale, shots.width)
    last = 0.0
    for ch in manifest.chapters:
        for shot in by_chapter[ch.chapter_id]:
            if shot.kind not in CALM_KINDS:
                continue
            for o in list(shot.overlays):
                place = next((p for p in CORNERS if o["image"] == _rest_image(p)), None)
                if place is None or "rate" in o:
                    continue
                base = ch.offset + shot.start
                walked = max((b for _, b in busy if b <= base + o["end"]), default=0.0)
                t = max(base + o["start"] + TAIL_MARGIN, max(last, walked) + TAIL_EVERY)
                if t + TAIL_SEC + TAIL_MARGIN > base + o["end"]:
                    continue
                if any(t < b and t + TAIL_SEC + 10 > a for a, b in busy):
                    continue
                _tail_over(shot, o, round(t - base, 3), place)
                clips.append(f"tail-{place}")
                last = t + TAIL_SEC
    return list(frames.values()), list(dict.fromkeys(clips))


def _rest_image(place: str) -> str:
    return CatFrame(f"{IDLE}-{place}", IDLE, place).image


def _pick_walks(
    manifest: VoiceManifest, by_chapter: dict[str, list[Shot]], title_cards: Collection[str]
) -> list[tuple[ChapterTiming, str, float]]:
    """歩く章を、回の中で散らして WALK_MAX 個まで選ぶ。（章・座る隅・歩き出し（章の頭から））"""
    found = []
    for n, ch in enumerate(manifest.chapters):
        at = _walk_start(ch, by_chapter[ch.chapter_id], title_cards)
        if at is not None:
            found.append((ch, CORNERS[n % len(CORNERS)], at))
    if len(found) > WALK_MAX:
        step = (len(found) - 1) / (WALK_MAX - 1)
        found = [found[round(i * step)] for i in range(WALK_MAX)]
    out: list[tuple[ChapterTiming, str, float]] = []
    for ch, place, at in found:
        if not out or ch.offset + at - (out[-1][0].offset + out[-1][2]) >= WALK_GAP:
            out.append((ch, place, at))
    return out


def _walk_start(ch: ChapterTiming, shots: list[Shot], titles: Collection[str]) -> float | None:
    """章の題の画面から歩き始められる時刻（章の頭から）。歩けない章は None。"""
    first = next((i for i, s in enumerate(shots) if set(s.seg_ids) & set(titles)), None)
    if first is None:
        return None
    for delay in WALK_DELAYS:
        at = shots[first].start + delay
        done = at + WALK_SEC + FADE
        for shot in shots[first:]:
            end = shot.start + shot.duration
            if shot is not shots[first] and shot.kind not in CALM_KINDS:
                break  # 途中にカード（数字・昔の文章など）がある
            if end >= done + TAIL_MARGIN:
                if shot.start > at + WALK_SEC:
                    break  # 座る所が画面の切り替えと重なる
                # 猫が話す画面では歩かない（題の画面で歩き終わるなら、その画面の終わりまで見る）
                quiet = end if shot is shots[first] else done + TAIL_MARGIN
                talks = (s for s in ch.segments if s.kind == LISTENER_KIND)
                if any(s.start < quiet and s.end > shots[first].start for s in talks):
                    return None
                return at
    return None


def _walk_over(shot: Shot, at: float, place: str, rest: CatFrame, scale: float, width: int) -> None:
    """1 つの画面の、歩き終わるまでの重ね絵を、歩く猫に替える（題の線の上に座る猫も替える）。"""
    walked = at + WALK_SEC - shot.start  # 歩き終わり（ショットの頭から）
    done = walked + FADE
    begin = max(at - shot.start, 0.0)
    skip = max(shot.start - at, 0.0)  # 前の画面までに歩いた秒数
    x, y, w, _ = (v * UNIT for v in WALK_BOX)
    left = WALK_FROM - SPEED * skip + x
    if place == "right":
        left = width / scale - left - w
    kept = [o for o in shot.overlays if o["start"] >= done]
    walk: dict[str, Any] = {
        "image": f"overlays/walk-{place}/%02d.png",
        "start": round(begin, 3),
        "end": round(min(done, shot.duration), 3),
        "rate": WALK_FRAMES / CYCLE,
        "loop": True,
        "skip": round(skip % CYCLE, 4),
        "x": round(left * scale, 2),
        "y": round((FLOOR_Y + y) * scale),
        "dx": round((-SPEED if place == "left" else SPEED) * scale, 3),
        "stop": round(max(walked - begin, 0.0), 3),
    }
    out = [walk]
    if done <= shot.duration:
        walk["fade_out"] = FADE
        sit = {"image": rest.image, "start": round(walked, 3), "end": round(done, 3)}
        out.append(sit | {"rate": 30, "fade_in": FADE})
    if done < shot.duration:
        # 題の画面でも、歩いたあとは隅に座ったまま（線の上へ飛び上がらせない）
        until = min((o["start"] for o in kept), default=shot.duration)
        out.append({"image": rest.image, "start": round(done, 3), "end": round(until, 3)})
    shot.overlays[:] = [o for o in out + kept if o["end"] > o["start"]]


def _tail_over(shot: Shot, idle: dict[str, Any], t: float, place: str) -> None:
    i = shot.overlays.index(idle)
    end = round(t + TAIL_SEC, 3)
    tail = {"image": f"overlays/tail-{place}/%02d.png", "start": t, "end": end, "rate": TAIL_RATE}
    shot.overlays[i : i + 1] = [idle | {"end": t}, tail, idle | {"start": end}]


# --- 絵 -------------------------------------------------------------------------


def _svg(line: list[str], x: float, y: float, flip: bool, size: tuple[float, float]) -> str:
    """1 コマ（奥の足・体・ひげ）を、原点を (x, y) に置いた透明な絵にする。"""
    *far, body, whisk = (f'<path fill-rule="evenodd" d="{d}"/>' for d in line)
    sx = -UNIT if flip else UNIT
    # ふち（紙の色）を先に全部描き、その上に黒い体とひげ。座った絵と同じ重なり
    return (
        "<style>*{margin:0}html,body{background:transparent;overflow:hidden}svg{display:block}"
        f'</style><svg xmlns="http://www.w3.org/2000/svg" width="{size[0]}" height="{size[1]}">'
        f'<g transform="translate({x:.3f} {y:.3f}) scale({sx:.6f} {UNIT:.6f})" fill="{INK}">'
        f'<g fill="{FAR_RIM}" stroke="{FAR_RIM}" stroke-width="8" stroke-linejoin="round">'
        f"{''.join(far)}</g>{''.join(far)}"
        f'<g fill="{RIM}" stroke="{RIM}" stroke-linejoin="round"><g stroke-width="10">{body}'
        f'</g><g stroke-width="4.5">{whisk}</g></g>{body}{whisk}</g></svg>'
    )


def render_motion(
    clips: Collection[str],
    media: Path,
    *,
    motion: Path,
    width: int = 1920,
    height: int = 1080,
    log: Callable[[str], None] = print,
) -> None:
    """要る動き（tail-left など）のコマを media/overlays/<名前>/00.png … に書く。"""
    if not clips:
        return
    from koten.visuals.cards import DESIGN_HEIGHT, _browser, _new_page, _write

    lines = json.loads(motion.read_text("utf-8"))
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        full = (round(width * DESIGN_HEIGHT / height), DESIGN_HEIGHT)
        for clip in clips:
            kind, place = clip.split("-")
            flip = place == "right"
            folder = media / "overlays" / clip
            shutil.rmtree(folder, ignore_errors=True)
            shot: dict[int, bytes] = {}
            if kind == "tail":
                n = round(TAIL_SEC * TAIL_RATE)
                order = [round(tail_lift(i / n) * (len(lines["tail"]) - 1)) for i in range(n)]
                size, at = full, (full[0] - SIT_X if flip else SIT_X, FLOOR_Y)
            else:
                order = list(range(len(lines["walk"])))
                bx, by, bw, bh = (v * UNIT for v in WALK_BOX)
                size, at = (bw, bh), (bw + bx if flip else -bx, -by)
            for i, k in enumerate(order):
                if k not in shot:
                    page.set_content(_svg(lines[kind][k], *at, flip, size), wait_until="load")
                    box = {"x": 0, "y": 0, "width": round(size[0]), "height": round(size[1])}
                    shot[k] = page.screenshot(type="png", omit_background=True, clip=box)
                _write(folder / f"{i:02d}.png", shot[k])
    log(f"猫の動き {len(clips)} 種類")
