"""台本ごとに描く場面の絵（koten.visuals.pictures・pictures_page・moving）と、動く絵の組み立て。

2026-12-28 オーナー「台本ごとに毎回描き直す想定です。」
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR, load_settings
from koten.media.model import Line, Shot, ShotList
from koten.render.ffmpeg import RenderError, _encode_shot, _plan
from koten.visuals import pictures as pc
from koten.visuals.moving import Motion, read_motion, render_moving
from koten.visuals.pictures_page import accept_answers, answer_key, pictures_page
from koten.visuals.shots import HOLD_CARD, build_scene_shots, picture_beats
from koten.visuals.strips import words_of
from tests.s_fixture import settings_in
from tests.test_render import H, W, _gray_frames, _media, needs_ffmpeg
from tests.test_scenes import SIZE, manifest, seg
from tests.test_visuals import _png_size, chromium  # noqa: F401  fixture

EID = "E20261228-01"
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"'
BACK = '<rect width="1920" height="1080" fill="#1c2024"/>'
SLIDE = (  # 1 秒で左から右へ動いて止まる
    '<animateTransform attributeName="transform" type="translate" values="0 0;960 0" dur="1s"'
    ' begin="0s" fill="freeze"/>'
)
BOX = '<rect width="960" height="1080" fill="#ffffff">{}</rect>'


def still_svg(fill: str = "#eee7d8") -> str:
    return f'{HEAD}>{BACK}<circle cx="960" cy="540" r="200" fill="{fill}"/></svg>'


def once_svg() -> str:
    return f'{HEAD} data-play="1">{BACK}{BOX.format(SLIDE)}</svg>'


def loop_svg() -> str:
    """半分の幅の白い箱が、1 秒ごとに左・右・左と行き来する。"""
    move = SLIDE.replace("0 0;960 0", "0 0;960 0;0 0").replace(
        'fill="freeze"', 'repeatCount="indefinite"'
    )
    return f'{HEAD} data-loop="1">{BACK}{BOX.format(move)}</svg>'


def line(sid: str, text: str, *, ch: str = "ch1", kind: str = "narration") -> Line:
    return Line(ch, sid, kind, text, text, {}, f"{ch} の題")


def long(name: str, n: int) -> str:
    """n 字の 1 文（「。」を入れて）。"""
    return (name + "あ" * n)[: n - 1] + "。"


LINES = [
    line("ch1-s1", "題の画面。", kind="transition"),
    line("ch1-s2", long("始め", 70) + long("続き", 70)),  # 10 秒＋10 秒
    line("ch1-s3", "文字の画面と一緒に読む文。"),
    line("ch1-s4", long("終わり", 105)),
    line("ch2-s1", "二つ目の題。", ch="ch2", kind="transition"),
    line("ch2-s2", long("別の章", 84), ch="ch2"),
]
CARDS = {"ch1-s1": "", "ch1-s3": "", "ch2-s1": ""}


def split(lines=LINES, **kw) -> list[pc.Picture]:
    return pc.split_narration(pc.estimate_timing(lines, EID), CARDS, **kw)


def drawn(tmp_path, *svgs: str, lines=LINES) -> pc.PictureSet:
    """絵の一覧と、頭から順に描いた絵。"""
    new = pc.PictureSet(EID, "2026-12-28", pc.pictures_dir(tmp_path, EID), split(lines), "Aさん")
    pc.renew(None, new)
    for p, svg in zip(new.pictures, svgs, strict=False):
        new.svg(p).write_text(svg, "utf-8")
    return new


# --- 区切り -------------------------------------------------------------------


def test_narration_without_words_on_screen_is_split_at_sentences():
    pics = split()
    assert [p.n for p in pics] == [1, 2, 3, 4] and [p.name for p in pics][:2] == ["01", "02"]
    assert [p.lines for p in pics] == [["ch1-s2#0"], ["ch1-s2#1"], ["ch1-s4#0"], ["ch2-s2#0"]]
    assert pics[0].text == long("始め", 70) and pics[0].chapter == "ch1 の題"
    assert 9 <= pics[0].seconds <= 11  # 1 秒 7 字の見積もり
    # すぐ前に、画面の文字と一緒に読む語り（描くときの手がかり）
    assert [p.before for p in pics] == [
        "題の画面。",
        "",
        "文字の画面と一緒に読む文。",
        "二つ目の題。",
    ]
    # 長く区切ると 2 文で 1 枚。文字の画面のすぐあとの短い語りは、絵を描かず文字の画面のまま
    long_ones = split(min_sec=14)
    assert [len(p.lines) for p in long_ones] == [2, 1]
    # 文ごとの始まり（絵の始まりから）と、語りに秒を付けた見出し
    assert long_ones[0].starts == [0.0, 10.0]
    assert words_of(long_ones[0]).count("秒］") == 2 and "［10秒］続き" in words_of(long_ones[0])
    assert {p.cat for p in pics} == {""}  # 聞き手の猫のいない回


def test_the_list_says_which_corner_the_cat_sits_in():
    cat = line("ch1-s5", "へえ。", kind="listener")
    pics = split([*LINES[:4], cat, *LINES[4:]])
    assert [p.cat for p in pics] == ["left", "left", "left", "right"]  # 章ごとに入れかわる


def test_the_same_narration_keeps_its_picture(tmp_path):
    """台本を書き直しても、語りが同じ所は、描いた絵とオーナーの印を持ち越す。"""
    old = drawn(tmp_path, *(still_svg(f"#0000{i}{i}") for i in range(4)))
    old.pictures[3].title = "窓"
    pc.accept_pictures(old, [1, 4], day="2026-12-28")
    lines = [*LINES]
    lines[1] = line("ch1-s2", long("書き直した文", 70) + long("続き", 70))
    new = pc.PictureSet(EID, "2026-12-29", old.folder, split(lines))
    assert pc.renew(pc.load_pictures(tmp_path, EID), new) == (3, 1)
    got = pc.load_pictures(tmp_path, EID)
    assert [got.svg(p).is_file() for p in got.pictures] == [False, True, True, True]
    assert [got.checked(p) for p in got.pictures] == [False, False, False, True]
    assert (
        got.pictures[3].title == "窓" and 'fill="#000033"' in got.svg(got.pictures[3]).read_text()
    )
    moved = list((got.folder / "old").iterdir())  # 合わなくなった絵は消さない
    assert len(moved) == 1 and 'fill="#000000"' in moved[0].read_text("utf-8")


def test_a_broken_list_is_a_message(tmp_path):
    assert pc.load_pictures(tmp_path, EID) is None
    found = drawn(tmp_path)
    path = found.folder / "index.json"
    data = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps({**data, "episode_id": "E20260101-01"}), "utf-8")
    with pytest.raises(pc.PicturesError, match="別の回"):
        pc.load_pictures(tmp_path, EID)
    data["pictures"][0]["n"] = 7
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(pc.PicturesError, match="続き番号"):
        pc.load_pictures(tmp_path, EID)
    path.write_text("{", "utf-8")
    with pytest.raises(pc.PicturesError, match="読めません"):
        pc.load_pictures(tmp_path, EID)


# --- 絵の確かめ ---------------------------------------------------------------


@pytest.mark.parametrize("svg", [still_svg(), once_svg(), loop_svg()])
def test_plain_drawings_pass(svg):
    assert pc.picture_issues(svg) == []


@pytest.mark.parametrize(
    "svg, words",
    [
        ("<svg", "読めない"),
        (still_svg().replace("1920 1080", "800 600"), "viewBox"),
        (still_svg().replace("</svg>", "<text>あ</text></svg>"), "使えない要素：text"),
        (still_svg().replace("</svg>", "<g>残業</g></svg>"), "文字が入っている"),
        (still_svg().replace("<circle", '<circle onclick="x()"'), "使えない属性：onclick"),
        (still_svg("url(https://example.org/x)"), "外を読む指定"),
        (once_svg().replace(' data-play="1"', ""), "data-play・data-loop が無い"),
        (still_svg().replace("<svg", '<svg data-play="2"', 1), "動きが無い"),
        (once_svg().replace('data-play="1"', 'data-play="9"'), "8 秒まで"),
        (once_svg().replace('dur="1s"', 'dur="2s"'), "2 秒まで動くのに data-play が 1 秒"),
        (once_svg().replace(' fill="freeze"', ""), 'fill="freeze" が無い'),
        (once_svg().replace('dur="1s"', 'dur="1"'), "「1.5s」の形"),
        ("", "読めない"),
        (loop_svg().replace('data-loop="1"', 'data-play="1"'), "data-loop が無い"),
        (loop_svg().replace('data-loop="1"', 'data-loop="1.5"'), "割り切れない"),
        (loop_svg().replace('begin="0s"', 'begin="2s"'), "data-play より遅い"),
    ],
)
def test_a_drawing_that_cannot_be_filmed_is_an_issue(svg, words):
    assert any(words in x for x in pc.picture_issues(svg)), pc.picture_issues(svg)


def test_only_checked_pictures_of_the_same_narration_are_used(tmp_path):
    found = drawn(tmp_path, still_svg(), once_svg(), still_svg())
    timing = pc.estimate_timing(LINES, EID)
    good, why = pc.usable_pictures(found, timing)
    assert good == [] and why == [
        "オーナーがまだ確かめていない（1・2・3 枚目）",
        "まだ描いていない（4 枚目）",
    ]
    with pytest.raises(pc.PicturesError, match="4 枚目はまだ描いていない、9 枚目は無い"):
        pc.accept_pictures(found, [1, 4, 9], day="2026-12-28")
    assert not any(found.checked(p) for p in pc.load_pictures(tmp_path, EID).pictures)
    pc.accept_pictures(found, [1, 2, 3], day="2026-12-28")
    # 印のあとで描き直した絵と、印のあとで語りが変わった絵は使わない
    found.svg(found.pictures[0]).write_text(still_svg("#ffffff"), "utf-8")
    lines = [*LINES]
    lines[3] = line("ch1-s4", long("変えた文", 105))
    good, why = pc.usable_pictures(found, pc.estimate_timing(lines, EID))
    assert [p.n for p in good] == [2]
    assert why == [
        "オーナーがまだ確かめていない（1 枚目）",
        "描いたあとで語りが変わった（3 枚目）",
        "まだ描いていない（4 枚目）",
    ]


# --- 語りに当てる -------------------------------------------------------------


def test_a_picture_starts_at_its_own_sentence():
    """絵は、本物の声の時刻でも、決めた文から出る。絵の無い文は、前の絵を続ける。"""
    m = manifest(
        seg("s1", 0, 3, [0], "transition"),
        seg("s2", 4, 20, [4, 9, 15]),
        seg("s3", 21, 25, [21]),
        seg("s4", 26, 40, [26, 33]),
        duration=60,
    )
    cards = {"s1": "cards/s1.png", "s3": "cards/s3.png"}
    beats, names = picture_beats(m, cards, {"s2#0": "01", "s2#2": "02", "s4#1": "03"})
    assert names == ["01", "02", None, "03"]
    assert [(b.start, b.end) for b in beats] == [(4, 15), (15, 21), (26, 33), (33, 60)]
    assert beats[0].lines == ("s2#0", "s2#1") and beats[0].text == "s2の文0。s2の文1。"
    # 使えない絵の文でも区切る（前の絵が、その絵の所まで長く出続けない）
    beats, names = picture_beats(m, cards, {"s2#0": "01", "s2#2": None, "s4#1": "03"})
    assert names == ["01", None, None, "03"] and beats[1].start == 15


def test_a_picture_that_cannot_be_used_leaves_its_own_place(tmp_path):
    """使えない絵の所は、前の絵を延ばさずに区切る。一覧に無い語りも見つける。"""
    found = drawn(tmp_path, *(still_svg(f"#0000{i}{i}") for i in range(4)))
    timing = pc.estimate_timing(LINES, EID)
    beats, names = pc.place_pictures(found, found.pictures[:1], timing, CARDS)
    assert names == ["01", None, None, None] and pc.unlisted(found, beats) == []
    lines = [*LINES, line("ch2-s3", long("あとで足した一言", 105), ch="ch2")]
    beats, _ = pc.place_pictures(found, found.pictures, pc.estimate_timing(lines, EID), CARDS)
    (extra,) = pc.unlisted(found, beats)
    assert "あとで足した一言" in extra.text


def test_a_short_undrawn_line_keeps_the_card():
    """文字の画面のすぐあとの、絵を描いていない短い語りでは、文字の画面を出したままにする。"""
    m = manifest(seg("s1", 0, 3, [0], "transition"), seg("s2", 4, 9, [4]), duration=11)
    assert pc.MIN_SEC < HOLD_CARD  # 一覧に載らない長さの語りは、絵が要る所に数えない
    cards = {"s1": "cards/s1.png"}
    beats, names = picture_beats(m, cards, {})
    assert beats == [] == names
    shots = build_scene_shots(m, cards, [], **SIZE, beats=beats)
    assert [(s.image, s.start, s.duration) for s in shots.shots] == [("cards/s1.png", 0, 11)]
    beats, names = picture_beats(m, cards, {"s2#0": "01"})  # 描いてあれば出す
    assert names == ["01"]
    loops = {"scenes/01.mp4": (12, 1)}
    shots = build_scene_shots(m, cards, ["scenes/01.mp4"], **SIZE, beats=beats, loops=loops)
    last = shots.shots[-1]
    assert (last.motion, last.loop_from, last.loop_len, last.kind) == ("play", 12, 1, "scene")
    again = ShotList.from_dict(shots.to_dict())
    assert again == shots and "loop_len" not in shots.to_dict()["shots"][0]


# --- 動く絵を動画にする ---------------------------------------------------------


def test_read_motion():
    assert read_motion(still_svg()) is None
    assert read_motion(once_svg()) == Motion(1, 0) and read_motion(loop_svg()) == Motion(0, 1)
    for bad in ('data-play="x"', 'data-play="-1"', 'data-loop="5.5"', 'data-play="0"'):
        with pytest.raises(ValueError, match="data-play|範囲"):
            read_motion(still_svg().replace("<svg", f"<svg {bad}", 1))


@needs_ffmpeg
def test_moving_pictures_are_filmed_frame_by_frame(tmp_path, chromium):  # noqa: F811
    """1 回だけの動きは最後の姿で止まり、くり返す動きは 1 周がつながる。"""
    # c：1 回だけ右へ動き（0〜1 秒）、そのあと右の端と真ん中を行き来する（1 秒で 1 周）
    back = SLIDE.replace("0 0;960 0", "960 0;480 0;960 0").replace(
        'begin="0s" fill="freeze"', 'begin="1s" repeatCount="indefinite"'
    )
    both = f'{HEAD} data-play="1" data-loop="1">{BACK}{BOX.format(SLIDE + back)}</svg>'
    assert pc.picture_issues(both) == []
    for name, svg in (("a", once_svg()), ("b", loop_svg()), ("c", both)):
        (tmp_path / f"{name}.svg").write_text(svg, "utf-8")
    paths = {n: tmp_path / f"{n}.svg" for n in "abc"}
    size = {"width": W, "height": H, "fps": 10}
    clips = render_moving(paths, tmp_path, **size, log=lambda _: None)
    assert (clips["a"].loop_from, clips["a"].loop_len) == (10, 1)
    assert (clips["b"].loop_from, clips["b"].loop_len) == (0, 10)
    assert (clips["c"].loop_from, clips["c"].loop_len) == (10, 10)
    shots = ShotList(EID, **size)
    row = H // 2 * W

    def left_edge(name: str, frames: int) -> list[int]:
        """コマごとの、白い箱の左の端（画面の幅を 1 として、百分の一）。"""
        out = tmp_path / f"{name}-out.mp4"
        c = clips[name]
        loop = (c.loop_from, c.loop_len)
        _encode_shot("ffmpeg", tmp_path / c.path, "play", frames, shots, "2M", out, loop=loop)
        got = _gray_frames(out)
        assert len(got) == frames
        return [
            next(100 * i // W for i in range(W) if f[row + i] > 128) for f in got
        ]  # 白い箱はいつも画面の中にある

    once = left_edge("a", 25)
    assert once[0] <= 1 and 22 <= once[5] <= 28 and once[10:] == [once[10]] * 15
    assert 48 <= once[10] <= 51
    around = left_edge("b", 25)
    assert around[5] >= 48 and around[:5] == around[10:15] == around[20:25]
    then = left_edge("c", 35)
    assert then[0] <= 1 and 48 <= then[10] <= 51 and 23 <= then[15] <= 27
    assert then[10:20] == then[20:30] and then[30:35] == then[10:15]
    # 同じ絵なら撮り直さない
    log: list[str] = []
    assert render_moving(paths, tmp_path, **size, log=log.append) == clips and log == []


@needs_ffmpeg
def test_still_and_moving_pictures_have_the_same_colours(tmp_path, chromium):  # noqa: F811
    """動かない絵（画像）と動く絵（動画）が続いても、地の色が変わって見えない。"""
    from koten.visuals.cards import render_scenes

    (tmp_path / "s.svg").write_text(still_svg(), "utf-8")
    (tmp_path / "m.svg").write_text(once_svg().replace("960 0", "0 0"), "utf-8")
    image = render_scenes({"s": tmp_path / "s.svg"}, tmp_path, width=320, height=180)["s"]
    clip = render_moving({"m": tmp_path / "m.svg"}, tmp_path, **SIZE, log=lambda _: None)["m"]
    shots = ShotList(EID, **SIZE)

    def corner(src: str, motion: str, **kw) -> bytes:
        out = tmp_path / f"{motion}.mp4"
        _encode_shot("ffmpeg", tmp_path / src, motion, 5, shots, "2M", out, **kw)
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(out),
            "-vf",
            "crop=20:20:290:10",
            "-f",
            "rawvideo",
        ]
        raw = subprocess.run(
            [*cmd, "-pix_fmt", "rgb24", "-frames:v", "1", "-"], check=True, capture_output=True
        ).stdout
        return raw[:3]

    a = corner(image, "still")
    b = corner(clip.path, "play", loop=(clip.loop_from, clip.loop_len))
    assert max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 2, (a, b)


@needs_ffmpeg
def test_render_rejects_a_moving_picture_without_frames(tmp_path):
    media, m, img = _media(tmp_path, {"ch1": 1.0})
    shot = Shot("ch1", 0.0, 1.0, next(iter(img.values())), "play", "scene", ["ch1-s1"])
    with pytest.raises(RenderError, match="くり返すコマ"):
        _plan(media, m, ShotList(m.episode_id, W, H, 10, [shot]))


# --- 確かめのページとコマンド ---------------------------------------------------


def test_the_page_shows_pictures_in_the_order_of_the_narration(tmp_path):
    ring = '<defs><clipPath id="c"><rect width="9" height="9"/></clipPath></defs>'
    clipped = still_svg().replace("<circle", ring + '<circle clip-path="url(#c)"')
    found = drawn(tmp_path, clipped, once_svg(), "<svg")
    found.pictures[0].title = "</script>の絵"
    html = pictures_page(found)
    raw = re.search(r"const ITEMS = (\[.*?\]);\n", html).group(1)
    items = json.loads(raw)
    assert "</script>" not in raw and items[0]["title"] == "</script>の絵"
    assert [x["n"] for x in items] == [1, 2, 3, 4] and items[1]["text"] == long("続き", 70)
    # 1 枚のページに並べても id が混ざらない
    assert 'id="p01-c"' in items[0]["svg"] and "url(#p01-c)" in items[0]["svg"]
    assert [x["moves"] for x in items] == [False, True, False, False]
    assert items[2]["svg"] == "" and "読めない" in items[2]["issues"][0]
    assert items[3]["issues"] == ["まだ描いていない"]
    assert f'const EPISODE = "{EID}"' in html


def answer(found, p, v: str = "ok", note: str = "") -> dict:
    return {"k": answer_key(found, p), "n": p.n, "v": v, "note": note}


def test_answers_from_the_page(tmp_path):
    found = drawn(tmp_path, *(still_svg(f"#0000{i}{i}") for i in range(4)))
    one, two, three, _ = found.pictures
    answers = {
        "a": answer(found, one),
        "b": {"data": answer(found, two, "ng", "手が短い")},
        "c": answer(found, three),
        "d": {"k": "03", "v": "ok"},  # 別の回や、前の版のページの答え
    }
    found.svg(three).write_text(still_svg("#ffffff"), "utf-8")  # 答えたあとで描き直し
    done, notes = accept_answers(found, answers, day="2026-12-28")
    assert [p.n for p in done] == [1]
    assert notes == [
        "2 枚目：直す　手が短い",
        "いまの絵と語りに合わない答え 2 件は使わない",
    ]
    assert accept_answers(found, [], day="2026-12-28") == ([], [])


def test_a_picture_to_fix_loses_its_old_yes(tmp_path):
    """「はい」のあとで「直す」に変えた絵は、描き直す前でも動画に使わない。"""
    found = drawn(tmp_path, still_svg(), once_svg())
    pc.accept_pictures(found, [1, 2], day="2026-12-28")
    accept_answers(found, [answer(found, found.pictures[1], "ng")], day="2026-12-29")
    got = pc.load_pictures(tmp_path, EID)
    assert [got.checked(p) for p in got.pictures[:2]] == [True, False]


def test_an_old_yes_does_not_reach_a_picture_of_other_narration(tmp_path):
    """語りが増えて番号がずれたあとで、前の番号のまま絵を書き出しても、前の「はい」は付かない。"""
    svgs = [still_svg(f"#0000{i}{i}") for i in range(4)]
    old = drawn(tmp_path, *svgs)
    answers = [answer(old, p) for p in old.pictures]
    accept_answers(old, answers, day="2026-12-28")
    lines = [LINES[0], LINES[1], line("ch1-s2b", long("足した文", 70)), *LINES[2:]]
    new = pc.PictureSet(EID, "2026-12-29", old.folder, split(lines))
    pc.renew(pc.load_pictures(tmp_path, EID), new)
    assert [p.text[:2] for p in new.pictures] == ["始め", "続き", "足し", "終わ", "別の"]
    assert [new.checked(p) for p in new.pictures] == [True, True, False, True, True]
    for p, svg in zip(new.pictures, [*svgs[:2], still_svg("#ffffff"), *svgs[2:]], strict=True):
        new.svg(p).write_text(svg, "utf-8")  # 正しく付け替えた絵には、前の「はい」が残る
    assert [p.n for p in accept_answers(new, answers, day="2026-12-29")[0]] == [1, 2, 4, 5]
    for p, svg in zip(new.pictures, [*svgs, svgs[3]], strict=True):
        new.svg(p).write_text(svg, "utf-8")  # 番号のまま書き出すと、ずれた絵の答えは合わない
    assert [p.n for p in accept_answers(new, answers, day="2026-12-29")[0]] == [1, 2, 5]


def _chromium_ok() -> bool:
    from koten.visuals.cards import CardError, _browser

    try:
        with _browser():
            return True
    except CardError:
        return False


def test_commands_for_the_pictures_of_a_script(settings_file, tmp_path):
    config = tmp_path / "config"  # 本物の config に書かない
    config.mkdir()
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config)
    settings = settings_in(config, settings_file)
    assert load_settings(settings).config_dir == config
    found = drawn(config, still_svg(), once_svg(), still_svg())

    def run(*args: str):
        res = CliRunner().invoke(app, ["scenes", *args, "--settings", str(settings)])
        return res.exit_code, res.output

    code, text = run("list", "--episode", EID)  # 回の ID を書けば、DB の無い所でも動く
    assert code == 0 and "△  1" in text and "×  4" in text and "まだ描いていない" in text
    assert "4 枚のうち、オーナーが確かめた絵 0 枚" in text
    code, text = run("accept", "--episode", EID, "--all")
    assert code == 2 and "4 枚目はまだ描いていない" in text
    code, text = run("accept", "--episode", EID, "--n", "1", "--n", "2")
    assert code == 0 and "2 枚に" in text and f"config/pictures/{EID}" in text
    path = tmp_path / "answers.json"
    path.write_text(json.dumps([answer(found, found.pictures[2])]))
    assert run("accept", "--episode", EID, "--from", str(path))[0] == 0
    assert "オーナーが確かめた絵 3 枚" in run("list", "--episode", EID)[1]
    code, text = run("page", "--episode", EID, "--out", str(tmp_path / "page"))
    assert code == 0 and (tmp_path / "page" / "index.html").is_file()
    if _chromium_ok():  # 描いた 3 枚を、1 段に 1 枚・6 コマずつ
        code, text = run("look", "--episode", EID, "--out", str(tmp_path / "look"))
        assert code == 0 and _png_size(tmp_path / "look" / "look-01-03.png") == (1940, 692)
        code, text = run("look", "--episode", EID, "--out", str(tmp_path / "look"), "--n", "2",
                         "--at", "0.5")  # fmt: skip
        assert code == 0 and _png_size(tmp_path / "look" / "02-0.5.png") == (1280, 720)
        assert run("look", "--episode", EID, "--out", str(tmp_path), "--at", "1")[0] == 2
        code, text = run("look", "--episode", EID, "--out", str(tmp_path / "look"), "--n", "4")
        assert code == 2 and "描いた絵がまだありません" in text
    # 渡し方が 1 つに決まらないとき・一覧の無い回は、何も書かずに止まる
    for args in (["--episode", EID], ["--episode", EID, "--all", "--n", "1"], ["--n", "1"], []):
        assert run("accept", *args)[0] == 2
    code, text = run("list", "--episode", "E20260101-01")
    assert code == 2 and "scenes todo" in text
