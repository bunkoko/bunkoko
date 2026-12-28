"""猫のしっぽと歩き（koten.visuals.cat_motion と、render の動く重ね絵）。

2026-12-22 オーナー「常に動くのは目障りなのでやめたい」、2026-12-28 オーナー「3.よいです」
（しっぽは 30 秒に 1 回くらい、歩くのは 1 本に 2〜3 回）。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from koten.media.model import Shot, ShotList, VoiceManifest
from koten.render.ffmpeg import _encode_shot
from koten.visuals.cards import render_overlays
from koten.visuals.cat_motion import (
    FADE,
    SPEED,
    TAIL_EVERY,
    TAIL_SEC,
    UNIT,
    WALK_BOX,
    WALK_FRAMES,
    WALK_GAP,
    WALK_MAX,
    WALK_SEC,
    add_motion,
    render_motion,
)
from koten.visuals.listener import IDLE, CatFrame, place_cat
from tests.test_listener_cat import CATS, manifest, needs_ffmpeg
from tests.test_visuals import TEMPLATES, chromium  # noqa: F401  fixture

MOTION = CATS[IDLE].with_name("motion.json")


def shot(ch: str, start: float, end: float, kind: str, sid: str) -> Shot:
    return Shot(ch, start, end - start, f"{sid}.png", "still", kind, [sid])


def video(*chapters: list[tuple[str, float, float, str]]) -> tuple[ShotList, VoiceManifest]:
    """章ごとに、画面の（種類・始め・終わり・段落の ID）。種類 talk は、猫が話す時刻。"""
    m = manifest(
        *(
            (
                max(b for _, _, b, _ in ch),
                [
                    (sid, "listener" if kind == "talk" else "narration", a, b)
                    for kind, a, b, sid in ch
                ],
            )
            for ch in chapters
        )
    )
    shots = [
        shot(f"ch{n}", a, b, "title_card" if kind == "title" else kind, sid)
        for n, ch in enumerate(chapters, start=1)
        for kind, a, b, sid in ch
        if kind != "talk"
    ]
    return ShotList("E1", 1920, 1080, 30, shots), m


def moved(*chapters):
    shots, m = video(*chapters)
    titles = {sid for ch in chapters for kind, _, _, sid in ch if kind == "title"}
    place_cat(shots, m, title_cards=titles, slots={})
    if not any(s.overlays for s in shots.shots):  # 猫の言葉の無い見本でも、座らせておく
        for s in shots.shots:
            n = int(s.chapter_id[2:]) - 1
            place = "top" if set(s.seg_ids) & titles else ("left", "right")[n % 2]
            image = CatFrame(f"{IDLE}-{place}", IDLE, place).image
            s.overlays = [{"image": image, "start": 0.0, "end": s.duration}]
    more, clips = add_motion(shots, m, title_cards=titles)
    offsets = {ch.chapter_id: ch.offset for ch in m.chapters}
    found = [
        (o["image"].split("/")[1], offsets[s.chapter_id] + s.start + o["start"], o, s)
        for s in shots.shots
        for o in s.overlays
        if "%" in o["image"]
    ]
    return shots, more, clips, found


def covered(s: Shot) -> None:
    """重ね絵が、すき間なく続く（歩き終わりの、座った絵と歩く絵の重なりだけは許す）。"""
    at = 0.0
    for o in s.overlays:
        assert o["start"] <= at + 0.002, (o, at)
        at = max(at, o["end"])
    assert at == pytest.approx(s.duration, abs=0.002)


def test_the_tail_moves_about_every_thirty_seconds_and_only_over_narration():
    cards = [("title", 0, 20, "t"), ("quote_card", 20, 70, "q")]
    calm = [("scene", 70 + 8 * i, 78 + 8 * i, f"n{i}") for i in range(14)]
    shots, _, clips, found = moved([*cards, *calm])
    tails = [(t, o, s) for name, t, o, s in found if name.startswith("tail")]
    assert "tail-left" in clips and len(tails) >= 3
    assert all(s.kind == "scene" for _, _, s in tails)
    times = [t for t, _, _ in tails]
    assert all(b - a >= TAIL_EVERY for a, b in zip(times, times[1:], strict=False))
    for _, o, s in tails:
        assert o["end"] - o["start"] == pytest.approx(TAIL_SEC, abs=0.002)
        assert o["start"] > 0 and o["end"] < s.duration
    for s in shots.shots:
        covered(s)


def test_the_cat_walks_across_the_title_and_sits_in_its_corner():
    shots, more, clips, found = moved(
        [("title", 0.0, 4.0, "t"), ("scene", 4.0, 7.0, "a"), ("scene", 7.0, 14.0, "b")]
    )
    walks = [(o, s) for name, _, o, s in found if name == "walk-left"]
    assert clips == ["walk-left"] and [f.name for f in more] == ["idle-left"]
    assert [s.seg_ids for _, s in walks] == [["t"], ["a"], ["b"]]
    # 画面が替わっても、歩く所は続いている
    for (o, s), (p, _) in zip(walks, walks[1:], strict=False):
        assert p["x"] == pytest.approx(o["x"] + o["dx"] * s.duration, abs=0.1)
    assert walks[0][0]["dx"] == pytest.approx(-SPEED, abs=0.01)
    assert not any("top" in o["image"] for s in shots.shots for o in s.overlays)
    end = walks[-1][0]["end"]
    assert end == pytest.approx(WALK_SEC + FADE - 7.0, abs=0.002)
    assert shots.shots[2].overlays[-1] == {
        "image": "overlays/idle-left.png",
        "start": end,
        "end": 7.0,
    }
    covered(shots.shots[2])


def test_the_cat_enters_from_the_left_when_its_corner_is_the_right():
    _, _, clips, found = moved(
        [("chart", 0.0, 5.0, "x")], [("title", 0.0, 4.0, "t"), ("scene", 4.0, 14.0, "a")]
    )
    assert clips == ["walk-right"]
    first = found[0][2]
    assert first["x"] < -300 and first["dx"] == pytest.approx(SPEED, abs=0.01)


@pytest.mark.parametrize(
    "after",
    [
        [("chart", 4.0, 9.0, "c"), ("scene", 9.0, 20.0, "a")],  # 数字の画面をまたがない
        [("scene", 4.0, 20.0, "a"), ("talk", 6.0, 8.0, "l")],  # 猫が話すあいだは歩かない
        [("scene", 4.0, 8.0, "a")],  # 章が短い
    ],
    ids=["card", "talk", "short"],
)
def test_the_cat_does_not_walk_when_something_is_in_the_way(after):
    _, _, clips, _ = moved([("title", 0.0, 4.0, "t"), *after])
    assert not [c for c in clips if c.startswith("walk")]


def test_the_cat_starts_later_when_it_would_sit_on_a_cut():
    """座る所が画面の切り替えと重なるなら、歩き出しを少し遅らせる。"""
    cut = WALK_SEC + FADE / 2
    _, _, clips, found = moved(
        [("title", 0.0, 4.0, "t"), ("scene", 4.0, cut, "a"), ("scene", cut, 30.0, "b")]
    )
    assert "walk-left" in clips
    assert found[0][2]["start"] in (0.5, 1.0)


def test_the_cat_walks_at_most_three_times_and_far_apart():
    ch = lambda n: [("title", 0.0, 4.0, f"t{n}"), ("scene", 4.0, 90.0, f"a{n}")]  # noqa: E731
    _, _, _, found = moved(*(ch(n) for n in range(9)))
    starts = [t for name, t, o, s in found if name.startswith("walk") and s.kind == "title_card"]
    assert len(starts) == WALK_MAX
    assert all(b - a >= WALK_GAP for a, b in zip(starts, starts[1:], strict=False))
    # 歩く前後では、しっぽも休む
    tails = [t for name, t, _, _ in found if name.startswith("tail")]
    assert not any(0 <= t - s < WALK_SEC + TAIL_EVERY for s in starts for t in tails)


def test_motion_is_the_same_every_time():
    ch = [("title", 0.0, 4.0, "t"), ("scene", 4.0, 90.0, "a")]
    assert moved(ch)[0].to_dict() == moved(ch)[0].to_dict()


# --- 絵 ---------------------------------------------------------------------------


def _pixels(path, at: float | None = None) -> bytes:
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *(["-ss", str(at)] if at is not None else [])]
    cmd += ["-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    return subprocess.run(cmd, capture_output=True, check=True).stdout


def _ink(frame: bytes) -> tuple[int, int] | None:
    """白い画面の上の、猫（黒）のある左右の端。"""
    rows = [frame[y * 1920 : (y + 1) * 1920] for y in range(800, 1080, 4)]
    xs = [x for row in rows for x, v in enumerate(row) if v < 90]
    return (min(xs), max(xs)) if xs else None


@needs_ffmpeg
def test_the_moving_cat_matches_the_sitting_cat_and_crosses_the_screen(tmp_path, chromium):  # noqa: F811
    white = tmp_path / "white.png"
    cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=1920x1080", "-frames:v"]
    subprocess.run([*cmd, "1", str(white)], check=True)
    shots, more, clips, _ = moved([("title", 0.0, 13.0, "t"), ("scene", 13.0, 60.0, "a")])
    render_overlays(more, tmp_path, cats=CATS, templates_dir=TEMPLATES, log=lambda _: None)
    render_motion([*clips, "tail-left"], tmp_path, motion=MOTION, log=lambda _: None)

    out = tmp_path / "walk.mp4"
    overlays = [o | {"image": str(tmp_path / o["image"])} for o in shots.shots[0].overlays]
    _encode_shot("ffmpeg", white, "still", 390, shots, "4M", out, overlays)
    early, late, sat = (_ink(_pixels(out, t)) for t in (2.0, 7.0, 12.0))
    assert early and late and sat
    assert early[0] - late[0] == pytest.approx(5.0 * SPEED, abs=25)
    assert sat[1] < 180  # 隅に座っている

    # しっぽを振り始めるときに、体の大きさや場所が変わって見えない
    tail = tmp_path / "tail.mp4"
    idle = str(tmp_path / more[0].image)
    pattern = str(tmp_path / "overlays/tail-left/%02d.png")
    lines = [
        {"image": idle, "start": 0.0, "end": 1.0},
        {"image": pattern, "start": 1.0, "end": 1.0 + TAIL_SEC, "rate": 15},
        {"image": idle, "start": 1.0 + TAIL_SEC, "end": 5.0},
    ]
    _encode_shot("ffmpeg", white, "still", 150, shots, "8M", tail, lines)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(tail), "-vf", "crop=190:340:0:740"]
    raw = subprocess.run(
        [*cmd, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True
    ).stdout
    size = 190 * 340
    frames = [raw[i : i + size] for i in range(0, len(raw), size)]
    ink = [sum(v < 90 for v in f) for f in frames]
    assert len(ink) == 150 and min(ink) > 0.98 * ink[0], ink  # 1 コマも消えない
    differs = lambda a, b: sum(abs(p - q) > 90 for p, q in zip(a, b, strict=True))  # noqa: E731
    assert differs(frames[20], frames[31]) < 40
    assert differs(frames[20], frames[30 + round(0.3 * TAIL_SEC * 30)]) > 200  # しっぽは動いている


@needs_ffmpeg
def test_the_cat_never_blinks_over_a_picture_that_moves_once(tmp_path):
    """1 回だけ動いて止まる絵の上で、座った猫としっぽを振る猫が替わる所でも、1 コマも消えない。"""

    def make(source: str, name: str, *more: str) -> str:
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source]
        subprocess.run([*cmd, *more, str(tmp_path / name)], check=True)
        return str(tmp_path / name)

    w, h = 192, 108
    clip = Path(make(f"color=white:s={w}x{h}:r=30", "once.mp4", "-frames:v", "31"))
    black = "drawbox=x=10:y=70:w=30:h=30:color=black:t=fill:replace=1[a];[a]trim=end_frame=36"
    cat = f"color=white@0:s={w}x{h},format=rgba,{black}"
    sit = make(cat, "sit.png", "-frames:v", "1")
    make(cat, "tail-%02d.png", "-start_number", "0")
    shots = ShotList("E1", w, h, 30, [])
    out = tmp_path / "out.mp4"
    for first in (41, 52):  # 直す前は、41 コマ目と 123 コマ目で消えた
        a = round(first / 30, 3)
        b = round(a + TAIL_SEC, 3)
        cats = [
            {"image": sit, "start": 0.0, "end": a},
            {"image": str(tmp_path / "tail-%02d.png"), "start": a, "end": b, "rate": 15},
            {"image": sit, "start": b, "end": 5.0},
        ]
        _encode_shot("ffmpeg", clip, "play", 150, shots, "2M", out, cats, loop=(30, 1))
        cmd = ["ffmpeg", "-v", "error", "-i", str(out), "-vf", "crop=16:16:16:76", "-f"]
        raw = subprocess.run(
            [*cmd, "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True
        ).stdout
        shown = [sum(raw[i : i + 256]) / 256 < 90 for i in range(0, len(raw), 256)]
        assert len(shown) == 150 and all(shown), [i for i, x in enumerate(shown) if not x]


@needs_ffmpeg
def test_the_legs_of_the_walking_cat_never_run_together(tmp_path, chromium):  # noqa: F811
    """2026-12-28 オーナー「歩いてる時の猫の足が繋がって見える」。黒の幅は、足 1 本の太さまで。"""
    render_motion(["walk-left"], tmp_path, motion=MOTION, log=lambda _: None)
    frames = sorted((tmp_path / "overlays/walk-left").glob("*.png"))
    assert len(frames) == WALK_FRAMES
    width, height = (round(v * UNIT) // 2 * 2 for v in WALK_BOX[2:])
    legs = [round((-y - WALK_BOX[1]) * UNIT) for y in range(16, 42, 4)]  # 床から 16〜40 目盛り
    white = f"color=white:s={width}x{height}[w];[w][0:v]overlay=shortest=1"
    for path in frames:
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-filter_complex", white]
        cmd += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        assert len(raw) == width * height
        for y in legs:
            row = "".join("x" if v < 90 else " " for v in raw[y * width : (y + 1) * width])
            assert max(map(len, row.split()), default=0) <= 32 * UNIT, (path.name, y)
