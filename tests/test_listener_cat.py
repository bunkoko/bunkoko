"""聞き手の猫の画面（koten.visuals.listener・render_overlays・templates/listener_overlay.html）。

2026-12-22 オーナー「常に画面にいても良い。ずっと左下にいる必要もない。ただし常に動くのは
目障りなのでやめたい」。ffmpeg・Playwright が無ければ、それを使うテストは skip する。
"""

from __future__ import annotations

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from koten.media.model import CardSpec, ChapterTiming, SegmentTiming, ShotList, VoiceManifest
from koten.visuals.cards import card_page, fill, render_overlays
from koten.visuals.listener import IDLE, POSES, CatFrame, place_cat
from koten.visuals.shots import build_shots
from tests.test_visuals import PHOTOS, TEMPLATES, chromium  # noqa: F401  fixture

ROOT = TEMPLATES.parent
FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")
CATS = {pose: ROOT / "config" / "assets" / "cat" / f"{pose}.png" for pose in POSES}

Seg = tuple[str, str, float, float]  # 段落の ID・種類・始め・終わり


def manifest(*chapters: tuple[float, list[Seg]]) -> VoiceManifest:
    out = VoiceManifest("E1", 3, 1.0, "0.24.1", 24000)
    offset = 0.0
    for n, (duration, segs) in enumerate(chapters, start=1):
        timings = [
            SegmentTiming(sid, kind, a, b, "へえ。" if kind == "listener" else "", "", {})
            for sid, kind, a, b in segs
        ]
        out.chapters.append(
            ChapterTiming(f"ch{n}", "", "", f"voice/ch{n}.wav", offset, duration, timings)
        )
        offset += duration
    return out


def shots_of(m: VoiceManifest, cards: tuple[str, ...], **kw) -> ShotList:
    images = {sid: f"cards/{sid}.png" for sid in cards}
    return build_shots(m, images, PHOTOS, width=1920, height=1080, fps=30, **kw)


def spans(shot) -> list[tuple[str, float, float]]:
    return [(Path(o["image"]).stem, o["start"], o["end"]) for o in shot.overlays]


def test_the_cat_sits_through_every_shot_and_only_changes_while_talking():
    m = manifest(
        (
            20.0,
            [
                ("t1", "transition", 0.0, 2.0),
                ("ch1-l0", "listener", 2.6, 5.0),
                ("c1", "stat", 5.6, 9.0),
                ("ch1-l1", "listener", 9.6, 11.0),
                ("p1", "narration", 13.0, 19.4),
            ],
        ),
        (8.0, [("t2", "transition", 0.0, 2.0), ("p2", "narration", 2.6, 7.4)]),
    )
    shots = shots_of(m, ("t1", "c1", "t2"), min_shot=100.0, max_shot=200.0)
    frames = place_cat(
        shots,
        m,
        title_cards={"t1", "t2"},
        slots={"ch1-l0": "open", "ch1-l1": "after_stat"},
    )
    title, number, photo, title2, photo2 = shots.shots
    # 題の画面：線の上で黙っている → 話す（切り替えまでの短い間は、姿を戻さない）
    assert spans(title) == [("idle-top", 0.0, 2.6), ("ch1-l0", 2.6, 5.6)]
    # 数字の画面：話し終わって 2 秒あるので、黙った姿に戻る
    assert spans(number) == [("idle-left", 0.0, 4.0), ("ch1-l1", 4.0, 5.4), ("idle-left", 5.4, 7.4)]
    assert spans(photo) == [("idle-left", 0.0, 7.0)]
    # 猫の話さない章でも座っている。隅は章ごとに左右を入れかえる
    assert spans(title2) == [("idle-top", 0.0, 2.6)]
    assert spans(photo2) == [("idle-right", 0.0, 5.4)]
    # どのショットも、猫のいないすき間も、2 枚が重なる時刻も無い
    for x in shots.shots:
        ends = [0.0, *(e for _, _, e in spans(x))]
        assert [a for _, a, _ in spans(x)] == ends[:-1]
        assert ends[-1] == pytest.approx(x.duration, abs=0.001)
    # 話しても、猫の置き場所は同じ
    by_name = {f.name: f for f in frames}
    assert by_name["ch1-l0"] == CatFrame("ch1-l0", "open", "top", "へえ。")
    assert by_name["ch1-l1"] == CatFrame("ch1-l1", "after_stat", "left", "へえ。")
    assert set(by_name) == {"idle-top", "idle-left", "idle-right", "ch1-l0", "ch1-l1"}


def test_a_line_crossing_a_cut_is_in_both_shots():
    m = manifest((12.0, [("p0", "narration", 0.0, 4.5), ("ch1-l1", "listener", 5.0, 7.0)]))
    shots = shots_of(m, (), min_shot=3.0, max_shot=6.0)
    place_cat(shots, m, title_cards=(), slots={})
    assert spans(shots.shots[0]) == [("idle-left", 0.0, 5.0), ("ch1-l1", 5.0, 6.0)]
    assert spans(shots.shots[1]) == [("ch1-l1", 0.0, 1.0), ("idle-left", 1.0, 6.0)]


def test_an_episode_without_a_cat_is_untouched():
    m = manifest((9.0, [("p1", "narration", 0.0, 8.0)]))
    shots = shots_of(m, ())
    assert place_cat(shots, m, title_cards=(), slots={}) == []
    assert not any(x.overlays for x in shots.shots)


def test_without_a_cat_image_only_the_talking_frames_remain():
    m = manifest((20.0, [("c1", "stat", 0.0, 4.0), ("ch1-l1", "listener", 5.0, 7.0)]))
    shots = shots_of(m, ("c1",))
    frames = place_cat(shots, m, title_cards=(), slots={"ch1-l1": "after_stat"}, idle=False)
    assert [f.name for f in frames] == ["ch1-l1"]
    assert spans(shots.shots[0]) == [("ch1-l1", 5.0, 7.0)]


def test_an_unknown_slot_uses_the_quiet_pose():
    m = manifest((9.0, [("p1", "narration", 0.0, 3.0), ("ch1-l1", "listener", 4.0, 5.0)]))
    frames = place_cat(shots_of(m, ()), m, title_cards=(), slots={"ch1-l1": "dance"})
    assert {f.pose for f in frames} == {IDLE}


# --- 絵とテンプレート --------------------------------------------------------------


def test_the_cats_in_the_real_settings_exist_and_are_transparent():
    """config/settings.toml の猫の絵が、姿ごとに、同じ大きさの透ける PNG で置いてある（大きさが
    違うと、話すときに猫が動いて見える）。"""
    settings = tomllib.loads((ROOT / "config" / "settings.toml").read_text("utf-8"))
    folder = ROOT / settings["listener"]["cat_dir"]
    heads = [(folder / f"{pose}.png").read_bytes()[:26] for pose in POSES]
    assert all(h[:8] == b"\x89PNG\r\n\x1a\n" for h in heads)
    assert all(h[25] == 6 for h in heads)  # 色の種類 6：RGB と透け具合
    assert len({h[16:24] for h in heads}) == 1  # 幅と高さ


def test_overlay_template_escapes_text():
    tpl = (TEMPLATES / "listener_overlay.html").read_text("utf-8")
    page = fill(tpl, {"text": "<b>x</b>", "cat": "", "mode": "left no-cat"})
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


def test_the_quote_card_makes_room_for_the_cat():
    tpl = (TEMPLATES / "quote_card.html").read_text("utf-8")
    spec = CardSpec("s", "quote_card", text="一節", source="出典")
    assert "inset: 96px 128px;" in card_page(spec, tpl)[0]  # 猫のいない回は今までと同じ
    assert "inset: 96px 184px;" in card_page(spec, tpl, cat=True)[0]


def _alpha(png: Path) -> bytes:
    """PNG の透け具合だけ（左上から 1920×1080 バイト。0 は透明）。"""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(png), "-vf", "alphaextract"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "gray", "-"]
    return subprocess.run(cmd, capture_output=True, check=True).stdout


LONG = "でも、全部ちゃんとやらないと、怒られる気がするんだけど……。" * 2


@needs_ffmpeg
@pytest.mark.parametrize("cats", [CATS, {}], ids=["cat", "no-cat"])
def test_the_cat_and_its_words_stay_outside_every_card_text(tmp_path, chromium, cats):  # noqa: F811
    """透明でない画素は、隅の列（幅 176）・下の余白（y 984 から）・題の線の上（y 200 まで）だけ。"""
    warnings: list[str] = []
    frames = [
        CatFrame(f"{place}-{pose}", pose, place, text)
        for place in ("left", "right", "top")
        for pose, text in ((IDLE, ""), ("after_stat", "へえ。"), ("open", LONG))
    ]
    out = render_overlays(
        frames, tmp_path, cats=cats, templates_dir=TEMPLATES, warnings=warnings, log=lambda _: None
    )
    assert out == [f.image for f in frames] and not warnings
    for f in frames:
        alpha = _alpha(tmp_path / f.image)
        rows = [alpha[y * 1920 : (y + 1) * 1920] for y in range(1080)]
        inked = {y for y, row in enumerate(rows) if any(row)}
        assert bool(inked) == bool(cats or f.text), f.name  # 絵も言葉も無ければ、まっさら
        if f.place == "top":
            assert not inked or max(inked) < 200, f.name
            continue
        for y in range(984):
            free = rows[y][176:] if f.place == "left" else rows[y][: 1920 - 176]
            assert not any(free), (f.name, y)


@needs_ffmpeg
def test_the_cat_does_not_move_when_it_talks(tmp_path, chromium):  # noqa: F811
    """黙った姿と話す姿で、体（しっぽと足もと）の画素の場所が同じ。"""
    frames = [CatFrame("a", IDLE, "left"), CatFrame("b", "after_story", "left", "うん。")]
    render_overlays(frames, tmp_path, cats=CATS, templates_dir=TEMPLATES, log=lambda _: None)
    quiet, talk = (_alpha(tmp_path / f.image) for f in frames)
    for y in range(960, 1080):
        a, b = (x[y * 1920 : y * 1920 + 150] for x in (quiet, talk))
        assert sum(abs(p - q) > 40 for p, q in zip(a, b, strict=True)) <= 4, y
