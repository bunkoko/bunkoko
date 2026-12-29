"""ChatGPT の絵の受け取り（koten.visuals.drawn）。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from koten.visuals.drawn import DrawnError, left_edge, look, read_rgb, take_in, write_png

SIZE = (1536, 864)
Box = tuple[int, int, int, int]  # 左・上・右・下


def _rgb(color: str) -> tuple[int, ...]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def canvas(*boxes: tuple[Box, str], ground: str = "#f2f2f0", size=SIZE) -> np.ndarray:
    out = np.empty((size[1], size[0], 3), np.uint8)
    out[:] = _rgb(ground)
    for (x0, y0, x1, y1), color in boxes:
        out[y0:y1, x0:x1] = _rgb(color)
    return out


def drawing(path: Path, *, art: Box, ground: str = "#f2f2f0", ink: str = "#161616") -> Path:
    """試しの絵：一色の背景に、四角が 1 つ。"""
    write_png(canvas((art, ink), ground=ground), path, SIZE)
    return path


def _save(path: Path, rgb: np.ndarray) -> Path:
    path.write_bytes(b"P6\n%d %d\n255\n" % (rgb.shape[1], rgb.shape[0]) + rgb.tobytes())
    return path


def _take(source: Path, *, grounds=("#f2f2f0", "#161616"), text_left=True, **kw) -> tuple:
    dest = source.with_name("out.png")
    notes = take_in(source, dest, grounds=grounds, text_left=text_left, **kw)
    return read_rgb(dest), notes


ART = (940, 50, 1340, 740)


def test_flat_ground_and_rule_color(tmp_path):
    """背景の細かい色むらを平らにし、決まりの色に近ければ、決まりの色にする。描いた物は残す。"""
    noise = np.random.default_rng(0).integers(-4, 5, (864, 1536, 1))
    rgb = canvas((ART, "#b5b5b5"), ground="#f6f5f1").astype(int) + noise
    got, notes = _take(_save(tmp_path / "a.ppm", rgb.clip(0, 255).astype(np.uint8)))
    assert notes == [] and got.shape == (864, 1536, 3)
    assert (got[:, :900] == _rgb("#f2f2f0")).all()
    assert np.abs(got[400, 1100].astype(int) - 0xB5).max() <= 6
    seen = look(got)
    assert seen.ground == "#f2f2f0" and not seen.dark
    assert abs(seen.left - 940 / 1536) < 0.01 and abs(seen.bottom - 740 / 864) < 0.01


def test_soft_light_and_faint_walls_are_kept(tmp_path):
    """灯りのぼかしを、背景との境で輪の形に切らない。薄い色の壁に、穴を開けない。"""
    rgb = canvas((ART, "#eee7d8"), ground="#20262a").astype(float)
    rgb[760:, 100:700] += np.linspace(0, 60, 600)[None, :, None]
    dark = {"grounds": ("#1c2024",), "text_left": False}
    got, _ = _take(_save(tmp_path / "a.ppm", rgb.astype(np.uint8)), **dark)
    light = got[800, 90:690].astype(int)
    assert np.abs(np.diff(light, axis=0)).max() <= 4 and light[-1].min() > 80

    wall = canvas(((700, 200, 1500, 864), "#262c31"), (ART, "#eee7d8"), ground="#1c2024")
    noise = np.random.default_rng(0).integers(-2, 3, (864, 1536, 1))
    rgb = (wall.astype(int) + noise).clip(0, 255).astype(np.uint8)
    got, _ = _take(_save(tmp_path / "b.ppm", rgb), **dark)
    away = np.abs(got.astype(int) - _rgb("#1c2024")).max(axis=2)
    assert (away[210:860, 710:930] >= 3).all() and (away[:190, :690] == 0).all()


def test_written_words_on_the_left_are_wiped(tmp_path):
    """ChatGPT が左に文字を描いた絵は、文字だけを消す（確かめた文字を、あとから重ねる）。"""
    words = ((52, 320, 830, 550), "#161616")
    got, notes = _take(_save(tmp_path / "a.ppm", canvas(words, (ART, "#161616"))))
    assert (got[:, :900] == _rgb("#f2f2f0")).all()
    assert len(notes) == 1 and "文字とみなして消した" in notes[0]
    assert (got[400, 1100] == _rgb("#161616")).all()


def test_words_touching_the_drawing_are_left_and_reported(tmp_path):
    words = ((52, 320, 935, 550), "#161616")
    got, notes = _take(_save(tmp_path / "a.ppm", canvas(words, (ART, "#161616"))))
    assert (got[400, 200] == _rgb("#161616")).all()
    assert any("消せない" in x for x in notes) and any("文字が小さく" in x for x in notes)


def test_square_picture_is_widened_to_the_left(tmp_path):
    """横長でない絵は、左に背景の色を足す。描いた物は切らず、形もゆがめない。"""
    rgb = canvas(((200, 100, 900, 900), "#161616"), size=(1024, 1024))
    got, notes = _take(_save(tmp_path / "a.ppm", rgb))
    seen = look(got)
    wide, tall = (seen.right - seen.left) * 1536, (seen.bottom - seen.top) * 864
    assert notes == [] and abs(wide / tall - 700 / 800) < 0.02
    assert abs((1 - seen.right) * 1536 - (1024 - 900) * 864 / 1024) < 3


def test_dark_ground_and_other_colors(tmp_path):
    art = (ART, "#ffffff")
    got, notes = _take(_save(tmp_path / "a.ppm", canvas(art, ground="#101010")))
    assert notes == [] and look(got).ground == "#161616" and look(got).dark
    got, notes = _take(_save(tmp_path / "a.ppm", canvas(art, ground="#204080")))
    assert look(got).ground == "#204080" and "決まりの色" in notes[0]


def test_places_to_keep_clear_are_reported(tmp_path):
    corner = ((1400, 780, 1536, 864), "#161616")
    source = _save(tmp_path / "a.ppm", canvas((ART, "#161616"), corner))
    clear = {"右下の角": (0.87, 0.87, 1.0, 1.0), "左下の角": (0.0, 0.87, 0.13, 1.0)}
    assert _take(source, clear=clear)[1] == ["右下の角に絵がある"]
    assert _take(source)[1] == []


def test_a_picture_reaching_the_text_is_reported(tmp_path):
    """文字を重ねる高さで、絵が左まで来ていれば知らせる。その下の絵は、文字に当たらない。"""
    high, low = ((600, 50, 1340, 600), "#161616"), ((600, 700, 1340, 800), "#161616")
    source = _save(tmp_path / "a.ppm", canvas(high))
    assert any("文字が小さく" in x for x in _take(source)[1])
    assert _take(source, text_left=False)[1] == []
    source = _save(tmp_path / "a.ppm", canvas(low, (ART, "#161616")))
    assert _take(source, text_band=(0.09, 0.74))[1] == []
    assert left_edge(read_rgb(source), (0.09, 0.74)) == pytest.approx(940 / 1536, abs=0.002)
    assert left_edge(read_rgb(source)) == pytest.approx(600 / 1536, abs=0.002)
    assert left_edge(canvas()) == 1.0  # 何も描いていない


def test_pictures_that_cannot_be_used(tmp_path):
    with pytest.raises(DrawnError, match="絵がありません"):
        read_rgb(tmp_path / "無い.png")
    (tmp_path / "a.png").write_text("絵ではない", "utf-8")
    with pytest.raises(DrawnError, match="読めません"):
        read_rgb(tmp_path / "a.png")
    with pytest.raises(DrawnError, match="何も描いてありません"):
        _take(_save(tmp_path / "b.ppm", canvas()))
    ramp = np.zeros((864, 1536, 3), np.uint8) + np.linspace(0, 255, 1536).astype(np.uint8)[:, None]
    with pytest.raises(DrawnError, match="一色ではない"):
        _take(_save(tmp_path / "c.ppm", ramp))
    with pytest.raises(DrawnError, match="見つかりません"):
        read_rgb(tmp_path / "b.ppm", ffmpeg="無い道具")
