"""M6 の画面（koten.visuals：カード・サムネイル・写真・ショットリスト）。

ffmpeg・Playwright（Chromium）が無ければ、それを使うテストは skip する。
"""

from __future__ import annotations

import re
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from koten.media import prepare
from koten.media.model import (
    CardSpec,
    ChapterTiming,
    SegmentTiming,
    ShotList,
    ThumbSpec,
    VoiceManifest,
)
from koten.visuals import cards as cards_mod
from koten.visuals.cards import (
    CardError,
    card_page,
    fill,
    is_yoko,
    line_chart_values,
    render_cards,
    render_overlays,
    render_thumbnails,
    stat_source,
    thumb_page,
)
from koten.visuals.photos import PhotoError, list_photos, pick_photos, prepare_photo
from koten.visuals.shots import build_shots, photo_pieces
from tests.test_media_prepare import series_answer

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
STAT = {
    "label": "強い不安がある人の割合",
    "value": "39.5",
    "unit": "%",
    "survey": "労働安全衛生調査（令和7年）",
    "year": "2025",
}


# --- ショットリスト -------------------------------------------------------------


def _manifest(chapters: list[tuple[str, float, list[tuple[str, float, float, str]]]]):
    """(章の ID, 章の長さ, [(段落の ID, start, end, visual の type)]) から VoiceManifest。"""
    out = VoiceManifest("E1", 3, 1.0, "0.24.1", 24000)
    offset = 0.0
    for cid, duration, segs in chapters:
        out.chapters.append(
            ChapterTiming(
                chapter_id=cid,
                role="",
                title="",
                wav=f"voice/{cid}.wav",
                offset=offset,
                duration=duration,
                segments=[
                    SegmentTiming(sid, "narration", s, e, "", "", {"type": t, "ref": None})
                    for sid, s, e, t in segs
                ],
            )
        )
        offset += duration
    return out


MANIFEST = _manifest(
    [
        (
            "ch1",
            61.2,
            [
                ("s1", 0.3, 3.0, "title_card"),
                ("s2", 3.6, 20.0, "photo"),
                ("s3", 20.6, 35.0, "author_card"),
                ("s4", 35.6, 50.0, "quote_card"),
                ("s5", 50.6, 60.0, "photo"),
            ],
        ),
        ("ch2", 12.0, [("t1", 0.5, 10.8, "photo")]),
        ("ch3", 9.0, [("c1", 0.0, 3.0, "chart"), ("c2", 3.5, 7.8, "photo")]),
    ]
)
CARDS = {"s1": "cards/s1.png", "s4": "cards/s4.png", "c1": "cards/c1.png"}
PHOTOS = ["photos/p001.jpg", "photos/p002.jpg", "photos/p003.jpg"]


def _by_chapter(shots):
    out: dict[str, list] = {}
    for s in shots.shots:
        out.setdefault(s.chapter_id, []).append(s)
    return out


def test_shots_cover_each_chapter_without_gaps_or_overlaps():
    shots = build_shots(MANIFEST, CARDS, PHOTOS, width=1920, height=1080, fps=30)
    assert (shots.episode_id, shots.width, shots.height, shots.fps) == ("E1", 1920, 1080, 30)
    by_ch = _by_chapter(shots)
    assert list(by_ch) == ["ch1", "ch2", "ch3"]
    for ch in MANIFEST.chapters:
        got = by_ch[ch.chapter_id]
        assert got[0].start == 0.0
        for a, b in zip(got, got[1:], strict=False):
            assert a.start + a.duration == pytest.approx(b.start, abs=1e-9)
        assert got[-1].start + got[-1].duration == pytest.approx(ch.duration, abs=1e-9)
        assert sum(s.duration for s in got) == pytest.approx(ch.duration, abs=1e-9)
        assert all(s.duration > 0 for s in got)


def test_card_segments_get_one_still_shot_each():
    shots = build_shots(MANIFEST, CARDS, PHOTOS, width=1920, height=1080, fps=30)
    cards = {s.seg_ids[0]: s for s in shots.shots if s.motion == "still"}
    assert set(cards) == {"s1", "s4", "c1"}
    # 最初の段落は 0 から、次の段落の start まで
    assert (cards["s1"].start, cards["s1"].duration) == (0.0, pytest.approx(3.6))
    assert (cards["s1"].image, cards["s1"].kind) == ("cards/s1.png", "title_card")
    assert cards["s4"].start == 35.6
    assert cards["s4"].duration == pytest.approx(50.6 - 35.6)
    assert cards["s4"].kind == "quote_card"
    assert (cards["c1"].kind, cards["c1"].duration) == ("chart", pytest.approx(3.5))


def test_photo_runs_switch_every_5_to_10_seconds_in_order():
    shots = build_shots(MANIFEST, CARDS, PHOTOS, width=1920, height=1080, fps=30)
    ch1 = [s for s in _by_chapter(shots)["ch1"] if s.kind == "photo"]
    # s2・s3（author_card も今は写真）は1つの区間 3.6〜35.6 = 32 秒 → 6.4 秒ずつ5枚
    run = [s for s in ch1 if s.start < 35.6]
    assert len(run) == 5
    assert all(s.duration == pytest.approx(6.4) for s in run)
    assert all(s.motion == "zoom" for s in run)
    # 章の終わりの間は最後のショットに入る：50.6〜61.2 = 10.6 秒 → 5.3 秒ずつ2枚
    tail = [s for s in ch1 if s.start >= 50.6]
    assert [round(s.duration, 6) for s in tail] == [5.3, 5.3]
    # 写真は回の中で通しに、順に当てる（足りなければ始めに戻る）
    photos = [s.image for s in shots.shots if s.kind == "photo"]
    assert photos == [PHOTOS[i % 3] for i in range(len(photos))]
    # ショットの段落は、そのショットと重なる段落だけ
    assert run[0].seg_ids == ["s2"]
    assert run[2].seg_ids == ["s2", "s3"]
    assert run[-1].seg_ids == ["s3"]


def test_short_photo_run_and_chapter_without_segments():
    m = _manifest([("ch1", 3.2, [("a", 0.0, 2.9, "photo")]), ("ch2", 15.0, [])])
    shots = build_shots(m, {}, ["photos/p001.jpg"], width=1920, height=1080, fps=30)
    by_ch = _by_chapter(shots)
    assert [(s.start, s.duration) for s in by_ch["ch1"]] == [(0.0, 3.2)]
    assert [round(s.duration, 6) for s in by_ch["ch2"]] == [7.5, 7.5]
    assert by_ch["ch2"][0].seg_ids == []


def test_zero_length_card_does_not_split_a_photo_run():
    # b は長さ 0（次の段落と同じ時刻に始まる）。カードは映せないので、a と c の写真を1つの区間に
    # まとめる（分けると a の 3 秒だけの短いショットができる）
    m = _manifest(
        [
            (
                "ch1",
                14.0,
                [
                    ("a", 0.0, 2.5, "photo"),
                    ("b", 3.0, 3.0, "quote_card"),
                    ("c", 3.0, 13.5, "photo"),
                ],
            )
        ]
    )
    shots = build_shots(m, {"b": "cards/b.png"}, PHOTOS, width=1920, height=1080, fps=30)
    assert [(s.kind, s.start, s.duration) for s in shots.shots] == [
        ("photo", 0.0, 7.0),
        ("photo", 7.0, 7.0),
    ]
    assert [s.seg_ids for s in shots.shots] == [["a", "c"], ["c"]]


def test_photo_pieces_stay_within_bounds():
    assert photo_pieces(3.0, 5.0, 10.0) == 1
    assert photo_pieces(10.0, 5.0, 10.0) == 1
    assert photo_pieces(10.5, 5.0, 10.0) == 2
    length = 5.0
    while length < 300:
        k = photo_pieces(length, 5.0, 10.0)
        assert 5.0 - 1e-9 <= length / k <= 10.0 + 1e-9, length
        length += 0.37


def test_build_shots_needs_photos():
    with pytest.raises(ValueError, match="写真が0枚"):
        build_shots(MANIFEST, CARDS, [], width=1920, height=1080, fps=30)


# --- 写真 ----------------------------------------------------------------------


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_list_photos_skips_hidden_and_other_files(tmp_path):
    for name in [
        "b.JPG",
        "a.jpg",
        "sub/c.heic",
        "e.webp",
        "f.png",
        ".hidden.jpg",
        ".dir/d.jpg",
        "notes.txt",
    ]:
        _touch(tmp_path / name)
    got = [p.relative_to(tmp_path).as_posix() for p in list_photos(tmp_path)]
    assert got == ["a.jpg", "b.JPG", "e.webp", "f.png", "sub/c.heic"]


def test_pick_photos_excludes_recent_and_is_stable(tmp_path):
    photos = [_touch(tmp_path / f"p{i:02d}.jpg") for i in range(20)]
    exclude = {"p00.jpg", "p01.jpg"}
    a = pick_photos(photos, exclude, 5, "E20261120-01", tmp_path)
    assert a == pick_photos(photos, exclude, 5, "E20261120-01", tmp_path)
    assert len(a) == 5 and len(set(a)) == 5
    assert not {p.name for p in a} & exclude
    assert a != pick_photos(photos, exclude, 5, "E20261120-02", tmp_path)


def test_pick_photos_reuses_within_episode_when_short(tmp_path):
    photos = [_touch(tmp_path / f"p{i}.jpg") for i in range(3)]
    got = pick_photos(photos, {"p0.jpg"}, 5, "E1", tmp_path)
    assert len(got) == 5
    assert {p.name for p in got} == {"p1.jpg", "p2.jpg"}
    assert got[0] != got[1]
    assert pick_photos(photos, {"p0.jpg", "p1.jpg", "p2.jpg"}, 5, "E1", tmp_path) == []
    assert pick_photos(photos, set(), 0, "E1", tmp_path) == []


def _ffmpeg_image(path: Path, size: str) -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}"]
        + ["-frames:v", "1", "-update", "1", str(path)],
        check=True,
    )
    return path


def _probe_size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0"]
        + [str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    w, h = out.strip().split(",")
    return int(w), int(h)


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")
@pytest.mark.parametrize("size", ["400x300", "300x400", "320x90"])
def test_prepare_photo_crops_to_cover(tmp_path, size):
    src = _ffmpeg_image(tmp_path / "src.png", size)
    dst = tmp_path / "out" / "p001.jpg"
    prepare_photo(src, dst, 192, 108)
    assert _probe_size(dst) == (192, 108)
    assert not list(dst.parent.glob("*.part*"))


def test_prepare_photo_needs_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr("koten.visuals.photos.shutil.which", lambda name: None)
    with pytest.raises(PhotoError, match="ffmpeg"):
        prepare_photo(tmp_path / "a.jpg", tmp_path / "b.jpg", 192, 108)


def test_prepare_photo_heic_needs_sips(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "koten.visuals.photos.shutil.which",
        lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None,
    )
    with pytest.raises(PhotoError, match="sips"):
        prepare_photo(_touch(tmp_path / "a.HEIC"), tmp_path / "b.jpg", 192, 108)


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")
def test_prepare_photo_reports_broken_file(tmp_path):
    with pytest.raises(PhotoError, match="切り抜けません"):
        prepare_photo(_touch(tmp_path / "broken.jpg"), tmp_path / "b.jpg", 192, 108)


# --- カード（HTML を作るところ。ブラウザは要らない） -------------------------------


def test_fill_escapes_every_value():
    out = fill('<p>$a</p><img src="${b}">', {"a": "<script>&", "b": '"x'})
    assert out == '<p>&lt;script&gt;&amp;</p><img src="&quot;x">'
    with pytest.raises(CardError):
        fill("$missing", {})


def test_quote_card_page_is_vertical_and_escaped():
    spec = CardSpec(
        "ch2-s1",
        "quote_card",
        text="  人の<心>は、\n移ろふものなり。  ",
        source="兼好法師『徒然草』「第七段」",
        label="試訳",
        license_note="著作権の保護期間満了",
    )
    page, sizes = card_page(spec, (TEMPLATES / "quote_card.html").read_text("utf-8"))
    assert '<body class="tate">' in page
    assert "人の&lt;心&gt;は、\n移ろふものなり。</div>" in page
    assert "兼好法師『徒然草』「第七段」" in page and "試訳" in page
    assert "著作権の保護期間満了" in page
    assert list(sizes) == sorted(sizes, reverse=True)
    assert "writing-mode: vertical-rl" in page


def test_quote_card_note_escaped():
    spec = CardSpec("s", "quote_card", text="一節", source="出典", note="<b>注</b>&　つづき")
    page, _ = card_page(spec, (TEMPLATES / "quote_card.html").read_text("utf-8"))
    assert '<div class="note">&lt;b&gt;注&lt;/b&gt;&amp;　つづき</div>' in page
    assert "<b>" not in page
    plain = CardSpec("s", "quote_card", text="一節", source="出典")
    page, _ = card_page(plain, (TEMPLATES / "quote_card.html").read_text("utf-8"))
    assert '<div class="note"></div>' in page  # A〜D は note を渡さなくても差し込める


def test_screen_card_page_escapes_every_line():
    spec = CardSpec(
        "s",
        "screen_card",
        lines=[
            {"kind": "stat", "text": "<b>40%</b>&（2025年）"},
            {"kind": 'bogus" onload="x', "text": "<script>alert(1)</script>"},
            {"kind": "source", "text": "出典：<i>調査</i>"},
            {"kind": "fact", "text": "  "},
        ],
    )
    page, sizes = card_page(spec, (TEMPLATES / "screen_card.html").read_text("utf-8"))
    assert '<div class="line stat">&lt;b&gt;40%&lt;/b&gt;&amp;（2025年）</div>' in page
    assert '<div class="line text">&lt;script&gt;alert(1)&lt;/script&gt;</div>' in page
    assert '<div class="line source">出典：&lt;i&gt;調査&lt;/i&gt;</div>' in page
    assert page.split("<main")[1].count('<div class="line ') == 3  # 空の行は出さない
    assert "<script>" not in page and "onload" not in page.split("</style>")[1]
    assert list(sizes) == sorted(sizes, reverse=True)
    with pytest.raises(CardError):
        card_page(CardSpec("s", "screen_card"), (TEMPLATES / "screen_card.html").read_text("utf-8"))


def test_screen_card_renders_and_escapes(tmp_path, chromium):
    specs = [
        CardSpec(
            "s1",
            "screen_card",
            lines=[
                {"kind": "stat", "text": "週の労働時間　40.0時間（2018年）→ 39.1時間（2025年）"},
                {"kind": "stat", "text": "<b>&</b>残業　12%（2025年）"},
                {"kind": "source", "text": "出典：<調査>（総務省）"},
            ],
        ),
        CardSpec("s2", "quote_card", text="一節", source="出典", note="<b>注</b>&　つづき"),
    ]
    warnings: list[str] = []
    got = render_cards(
        specs, tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=lambda _: None
    )
    assert warnings == []
    for rel in got.values():
        assert _png_size(tmp_path / rel) == (1920, 1080)


def test_quote_card_latin_text_is_horizontal():
    assert is_yoko("Begin the morning by saying to thyself.")
    assert not is_yoko("吾輩は猫である。Name は無い。")
    spec = CardSpec("s", "quote_card", text="Begin the morning.", source="x")
    page, _ = card_page(spec, (TEMPLATES / "quote_card.html").read_text("utf-8"))
    assert '<body class="yoko">' in page


def test_chart_card_uses_stat_value_as_is():
    spec = CardSpec("s", "chart", stat={**STAT, "value": "55614", "unit": "件"})
    page, _ = card_page(spec, (TEMPLATES / "chart_card.html").read_text("utf-8"))
    assert '<span class="value">55614</span><span class="unit">件</span>' in page
    assert "出典：労働安全衛生調査（令和7年）（2025年）" in page
    assert stat_source({"survey": "国民生活基礎調査", "year": "2022年"}) == (
        "出典：国民生活基礎調査（2022年）"
    )
    assert stat_source({"survey": "国民生活基礎調査"}) == "出典：国民生活基礎調査"
    # 系列の1点は期の言い方（年度も）のまま（R2-15）
    assert stat_source(
        {"survey": "社会・人口統計体系", "year": "2021", "period_label": "2021年度"}
    ) == ("出典：社会・人口統計体系（2021年度）")
    for bad in ({**STAT, "survey": ""}, {**STAT, "value": None}):
        with pytest.raises(CardError, match="数字か出典"):
            card_page(CardSpec("s", "chart", stat=bad), "")


def compare_stat(
    points: dict[str, str],
    years: tuple[str, str],
    *,
    unit: str = "%",
    label: str = "年次有給休暇の取得率",
) -> dict:
    """比べる2点の記号の答え（Task 1 の compare の形。就労条件総合調査・厚生労働省）。

    points は {年: 文字}（空の文字は印）。cycle は答えを作る series_entry が本物の survey_cycle で
    出す（手で渡さない）。"""
    return series_answer(
        f"paid_leave@{years[0]}~{years[1]}",
        points,
        label=label,
        unit=unit,
        survey="就労条件総合調査",
        publisher="厚生労働省",
    )


def test_line_chart_leaves_gaps_open():
    v = line_chart_values(
        compare_stat(
            {"2015": "47.6", "2016": "48.7", "2017": "", "2018": "51.1", "2025": "66.9"},
            ("2015", "2025"),
            unit="%",
        )
    )
    assert v["path"].count("M") == 3  # 2017 の印と、2018→2025 の抜けで切る
    assert (v["v1"], v["v2"], v["p1"], v["p2"]) == ("47.6", "66.9", "2015年", "2025年")
    assert all(80 <= float(v[k]) <= 640 for k in ("y1", "y2"))
    years = [str(y) for y in range(1986, 2022, 5)]
    every = compare_stat({y: "400" for y in years}, ("1986", "2021"))
    assert line_chart_values(every)["path"].count("M") == 1  # survey_cycle は 5
    # 1回抜けても刻みは 5（2001 の抜けのところだけ切る）
    skipped = compare_stat({y: "400" for y in years if y != "2001"}, ("1986", "2021"))
    assert line_chart_values(skipped)["path"].count("M") == 2


def test_line_chart_coordinates_come_from_the_numbers():
    v = line_chart_values(
        compare_stat({"2015": "50", "2020": "", "2025": "100"}, ("2015", "2025"), unit="%")
    )
    # 枠は x 100〜1460・y 640〜80。上の端は最大×1.1、下の端は 0。座標は小数1桁
    assert (v["x1"], v["y1"], v["x2"], v["y2"]) == ("100.0", "385.5", "1460.0", "130.9")
    assert (v["ty1"], v["ty2"]) == ("345.5", "90.9")  # y − 40（数の文字を点の上に）
    assert v["path"] == "M 100.0,385.5 M 1460.0,130.9"  # 印の 2020 で切る
    assert v["dots"] == "M 100.0,385.5 h0 M 1460.0,130.9 h0"
    assert (v["first"], v["last"], v["unit"]) == ("2015年", "2025年", "%")
    assert v["source"] == "出典：「就労条件総合調査」（厚生労働省）を加工して作成"
    # % でない単位も 0 から。数は DB の文字のまま（1,398 の「,」も残す）
    w = line_chart_values(
        compare_stat({"2018": "1,398", "2025": "1,253"}, ("2018", "2025"), unit="万人")
    )
    assert (w["v1"], w["v2"]) == ("1,398", "1,253")
    assert float(w["y2"]) < 640 and float(w["y1"]) == round(640 - 560 / 1.1, 1)


def test_line_chart_page_is_filled_and_escaped():
    stat = compare_stat({"2015": "47.6", "2025": "66.9"}, ("2015", "2025"))
    page, sizes = card_page(
        CardSpec("ch3-s2", "line_chart", stat={**stat, "label": "<b>"}),
        (TEMPLATES / "line_chart_card.html").read_text("utf-8"),
    )
    assert "&lt;b&gt;" in page and "<b>" not in page
    assert '<path class="line" d="M' in page
    assert "出典：「就労条件総合調査」（厚生労働省）を加工して作成" in page
    assert sizes == cards_mod.SIZES["chart"] == cards_mod.SIZES["line_chart"]
    assert cards_mod.CARD_TEMPLATES["line_chart"] == "line_chart_card.html"
    # 数か出典の無い組は、今の統計のカードと同じに作らない
    for bad in ({**stat, "survey": ""}, {**stat, "value2": None}):
        with pytest.raises(CardError, match="数字か出典"):
            card_page(CardSpec("s", "line_chart", stat=bad), "")
    # 点の無い組も作らない（どの段落かを添える）
    with pytest.raises(CardError, match="^s：折れ線の点"):
        card_page(CardSpec("s", "line_chart", stat={**stat, "points": []}), "")


# 画面の注（答えの screen_year_notes。2026-12-01 オーナー：ずっと続く変化の注は画面に出す）
NET = [
    {"year": "2019", "note": "一部の地域ではネットでも答えられる", "from": True},
    {"year": "2020", "note": "全国でネットでも答えられる", "from": True},
]
NET_NOTES = [
    "2019年から、一部の地域ではネットでも答えられる",
    "2020年から、全国でネットでも答えられる",
]
LFS = {
    "label": "仕事をした雇用者のうち、週60時間以上働いた人の割合",
    "unit": "%",
    "survey": "労働力調査",
    "publisher": "総務省統計局",
    "year_notes": NET,
}
LFS_POINTS = {"2018": "6.9", "2019": "6.4", "2020": "5.1", "2021": "5.0", "2025": "4.2"}


def noted_specs() -> list[CardSpec]:
    """2 つの画面の注のある、系列の1点のカードと比べる2点の折れ線のカード（card_specs と同じ
    欄）。"""
    point = series_answer("lfs@2025", LFS_POINTS, **LFS)
    compare = series_answer("lfs@2018~2025", LFS_POINTS, **LFS)
    assert point["screen_year_notes"] == compare["screen_year_notes"] == NET_NOTES
    chart = {k: point[k] for k in ("label", "value", "unit", "survey", "year", "period_label")}
    line = {k: compare[k] for k in prepare.LINE_CHART_KEYS}
    return [
        CardSpec("ch2-s1", "chart", stat={**chart, "screen_year_notes": NET_NOTES}),
        CardSpec("ch2-s2", "line_chart", stat={**line, "screen_year_notes": NET_NOTES}),
    ]


def test_series_cards_show_the_screen_notes_under_the_source():
    notes = "\n".join(NET_NOTES)
    for spec in noted_specs():
        name = cards_mod.CARD_TEMPLATES[spec.type]
        page, _ = card_page(spec, (TEMPLATES / name).read_text("utf-8"))
        # 出典の行の下に、1 行に 1 つ（year_note_text の文のまま）
        assert f'<div class="notes">{notes}</div>' in page, spec.type
        assert page.index('<div class="source">') < page.index('<div class="notes">')
    # 差し込みはほかの値と同じにエスケープする
    point = noted_specs()[0]
    bad = CardSpec("s", "chart", stat={**point.stat, "screen_year_notes": ["<b>は除く"]})
    page, _ = card_page(bad, (TEMPLATES / "chart_card.html").read_text("utf-8"))
    assert '<div class="notes">&lt;b&gt;は除く</div>' in page
    # stats.csv の行（系列でない）のカードは、注の欄が空（画面では出さない）
    chart = (TEMPLATES / "chart_card.html").read_text("utf-8")
    page, _ = card_page(CardSpec("s", "chart", stat=STAT), chart)
    assert '<div class="notes"></div>' in page
    for name in ("chart_card.html", "line_chart_card.html"):
        css = (TEMPLATES / name).read_text("utf-8")
        assert ".notes:empty { display: none; }" in css and "white-space: pre-line" in css, name


def test_card_page_rejects_unknown_type_and_empty_quote():
    with pytest.raises(CardError, match="photo"):
        card_page(CardSpec("s", "photo"), "")
    with pytest.raises(CardError, match="一節が空"):
        card_page(CardSpec("s", "quote_card", text="  "), "")


def test_thumb_page_embeds_photo_as_data_uri(tmp_path):
    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xd9")
    tpl = (TEMPLATES / "thumb_a.html").read_text("utf-8")
    page, ok = thumb_page(ThumbSpec("同期の<昇進>", ["夏目漱石", "兼好法師"], str(photo)), tpl)
    assert ok and 'src="data:image/jpeg;base64,/9j/2Q=="' in page
    assert "同期の&lt;昇進&gt;" in page and "夏目漱石・兼好法師" in page
    assert '<body class="has-photo">' in page
    page, ok = thumb_page(ThumbSpec("言葉", [], str(tmp_path / "none.jpg")), tpl)
    assert not ok and '<body class="no-photo">' in page and 'src=""' in page
    page, ok = thumb_page(ThumbSpec("言葉", []), tpl)
    assert ok and '<body class="no-photo">' in page


def test_templates_load_nothing_from_outside():
    names = {
        *cards_mod.CARD_TEMPLATES.values(),
        *cards_mod.THUMB_TEMPLATES.values(),
        cards_mod.OVERLAY_TEMPLATE,
    }
    assert {p.name for p in TEMPLATES.glob("*.html")} == names
    for name in names:
        text = (TEMPLATES / name).read_text("utf-8")
        assert not re.search(r"https?:|//[a-z]|@import|@font-face|<script|<link|url\(", text), name
        # 画像は写真の差し込み口だけ（data: で渡す）
        assert re.findall(r"src=\"([^\"]*)\"", text) in ([], ["${photo}"], ["${cat}"]), name
        # どのフォントの並びにも、総称（serif など）の前に日本語のフォントを置く
        # （明朝の無い機械で serif が中国語のフォントになると、縦書きで字が重なる）
        for stack in re.findall(r"font-family:([^;]+);", text):
            fonts = [f.strip().strip('"') for f in stack.split(",")]
            assert fonts[-1] in ("serif", "sans-serif"), (name, stack)
            assert fonts[-2] in ("IPAGothic", "IPAMincho"), (name, stack)


# --- カード（Playwright で撮る） --------------------------------------------------


@pytest.fixture(scope="module")
def chromium():
    try:
        with cards_mod._browser():
            pass
    except CardError as e:
        pytest.skip(f"Playwright（Chromium）が使えません：{e}")


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_render_cards_writes_pngs_and_warns_when_too_long(tmp_path, chromium):
    passage = "吾輩は猫である。名前はまだ無い。どこで生れたかとんと見当がつかぬ。" * 6
    specs = [
        CardSpec("ch1-s1", "title_card", title="第一章　嫉妬という感情"),
        CardSpec("ch2-s3", "quote_card", text=passage, source="夏目漱石『吾輩は猫である』"),
        CardSpec("ch2-s4", "chart", stat=STAT),
        CardSpec(
            "ch2-s5",
            "line_chart",
            stat=compare_stat({"2015": "47.6", "2017": "", "2025": "66.9"}, ("2015", "2025")),
        ),
        CardSpec("ch3-s1", "quote_card", text="長い一節。" * 800, source="出典"),
    ]
    warnings: list[str] = []
    logs: list[str] = []
    got = render_cards(specs, tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=logs.append)
    assert got == {s.seg_id: f"cards/{s.seg_id}.png" for s in specs}
    for rel in got.values():
        assert _png_size(tmp_path / rel) == (1920, 1080)
    # 収まらない一節だけが警告になる（切らずに撮る）
    assert len(warnings) == 1 and warnings[0].startswith("ch3-s1：") and logs == warnings


def test_screen_notes_fit_one_per_line_in_a_smaller_font(tmp_path, chromium):
    specs = noted_specs()
    warnings: list[str] = []
    got = render_cards(
        specs, tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=lambda m: None
    )
    assert warnings == [] and set(got) == {s.seg_id for s in specs}  # 2 つの注でも枠に収まる
    with cards_mod._browser() as browser:
        page = cards_mod._new_page(browser, 1920, 1080, cards_mod.DESIGN_HEIGHT)
        for spec in [*specs, CardSpec("ch2-s3", "chart", stat=STAT)]:
            name = cards_mod.CARD_TEMPLATES[spec.type]
            content, sizes = card_page(spec, (TEMPLATES / name).read_text("utf-8"))
            _, fitted = cards_mod._shoot(page, content, sizes)
            assert fitted, spec.seg_id
            notes = page.locator(".notes")
            if spec.stat is STAT:  # stats.csv の行のカードには出ない
                assert not notes.is_visible()
                continue
            assert notes.inner_text().split("\n") == NET_NOTES, spec.type
            src, box, frame = (
                page.locator(s).bounding_box() for s in (".source", ".notes", "#fit")
            )
            assert box["y"] >= src["y"] + src["height"] - 1, spec.type  # 出典の下
            assert box["y"] + box["height"] <= frame["y"] + frame["height"] + 1, spec.type
            size = page.evaluate(
                "s => parseFloat(getComputedStyle(document.querySelector(s)).fontSize)", ".notes"
            )
            src_size = page.evaluate(
                "s => parseFloat(getComputedStyle(document.querySelector(s)).fontSize)", ".source"
            )
            assert size < src_size, spec.type


def test_render_cards_other_size_and_thumbnails(tmp_path, chromium):
    got = render_cards(
        [CardSpec("t", "title_card", title="")],
        tmp_path,
        width=960,
        height=540,
        templates_dir=TEMPLATES,
        log=lambda m: None,
    )
    assert _png_size(tmp_path / got["t"]) == (960, 540)
    photo = tmp_path / "photo.png"
    photo.write_bytes((tmp_path / got["t"]).read_bytes())
    specs = [ThumbSpec("同期の昇進を喜べない", ["夏目漱石"], str(photo), t) for t in "abc"]
    thumbs = render_thumbnails(specs, tmp_path, templates_dir=TEMPLATES, log=lambda m: None)
    assert thumbs == ["kit/thumb_1.png", "kit/thumb_2.png", "kit/thumb_3.png"]
    for rel in thumbs:
        assert _png_size(tmp_path / rel) == (1280, 720)


def test_render_without_playwright_explains_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(CardError, match="playwright install chromium"):
        render_cards([CardSpec("t", "title_card", title="x")], tmp_path, templates_dir=TEMPLATES)
    with pytest.raises(CardError, match="テンプレート「z」"):
        render_thumbnails([ThumbSpec("x", [], template="z")], tmp_path, templates_dir=TEMPLATES)
    assert render_cards([], tmp_path, templates_dir=TEMPLATES) == {}


# --- 聞き手の猫の重ね絵（画面を切り替えない） --------------------------------------


def _cat_manifest(segs: list[tuple[str, str, float, float, str]], duration: float):
    """(段落の ID, 種類, start, end, visual の type) の1章だけの VoiceManifest。"""
    out = VoiceManifest("E1", 3, 1.0, "0.24.1", 24000)
    out.chapters.append(
        ChapterTiming(
            chapter_id="ch1",
            role="",
            title="",
            wav="voice/ch1.wav",
            offset=0.0,
            duration=duration,
            segments=[
                SegmentTiming(sid, kind, s, e, "", "", {"type": t, "ref": None})
                for sid, kind, s, e, t in segs
            ],
        )
    )
    return out


def test_listener_segment_extends_previous_shot():
    m = _cat_manifest(
        [
            ("h", "narration", 0.0, 2.0, "title_card"),
            ("ch1-l0", "listener", 2.5, 4.0, ""),
            ("c1", "stat", 4.5, 9.0, "chart"),
            ("ch1-l1", "listener", 9.5, 11.0, ""),
            ("p1", "narration", 12.0, 19.0, "photo"),
        ],
        20.0,
    )
    shots = build_shots(
        m, {"h": "cards/h.png", "c1": "cards/c1.png"}, PHOTOS, width=1920, height=1080, fps=30
    ).shots
    # 見出しのカード（猫の段を含む）・数字のカード（猫の段を含む）・写真の順
    assert [x.kind for x in shots[:2]] == ["title_card", "chart"]
    assert shots[0].start == 0.0 and shots[0].duration == pytest.approx(4.5)
    assert shots[1].start == pytest.approx(4.5) and shots[1].duration == pytest.approx(7.5)
    assert all(x.kind == "photo" for x in shots[2:])
    assert not any(x.start == pytest.approx(2.5) or x.start == pytest.approx(9.5) for x in shots)


def test_listener_at_chapter_start_joins_the_photo_run():
    m = _cat_manifest(
        [("ch1-l0", "listener", 0.0, 2.0, ""), ("p1", "narration", 2.5, 9.0, "photo")], 10.0
    )
    shots = build_shots(m, {}, PHOTOS, width=1920, height=1080, fps=30).shots
    assert all(x.kind == "photo" for x in shots) and shots[0].start == 0.0
    assert sum(x.duration for x in shots) == pytest.approx(10.0)


def test_overlay_times_are_relative_to_shot():
    m = _cat_manifest(
        [
            ("p0", "narration", 0.0, 7.5, "photo"),
            ("p1", "narration", 8.0, 9.5, "photo"),
            ("ch1-l1", "listener", 10.0, 12.5, ""),
            ("p2", "narration", 13.0, 19.0, "photo"),
        ],
        20.0,
    )
    shots = build_shots(
        m,
        {},
        PHOTOS,
        width=1920,
        height=1080,
        fps=30,
        min_shot=100.0,
        max_shot=200.0,
        overlays={"ch1-l1": "overlays/ch1-l1.png"},
    ).shots
    assert len(shots) == 1  # 全部が1つのショット（猫の段が中に入る）
    assert shots[0].overlays == [{"image": "overlays/ch1-l1.png", "start": 10.0, "end": 12.5}]
    # ショットが 8.0 秒から始まるとき
    m2 = _cat_manifest(
        [
            ("c0", "narration", 0.0, 7.5, "title_card"),
            ("p1", "narration", 8.0, 9.5, "photo"),
            ("ch1-l1", "listener", 10.0, 12.5, ""),
            ("p2", "narration", 13.0, 19.0, "photo"),
        ],
        20.0,
    )
    shots = build_shots(
        m2,
        {"c0": "cards/c0.png"},
        PHOTOS,
        width=1920,
        height=1080,
        fps=30,
        min_shot=100.0,
        max_shot=200.0,
        overlays={"ch1-l1": "overlays/ch1-l1.png"},
    ).shots
    assert shots[1].start == pytest.approx(8.0)  # 写真の区間は 8.0 秒から（段落の区切り）
    assert shots[1].overlays == [{"image": "overlays/ch1-l1.png", "start": 2.0, "end": 4.5}]
    assert shots[0].overlays == []


def test_overlay_crossing_a_cut_appears_in_both_shots():
    m = _cat_manifest(
        [("p0", "narration", 0.0, 4.5, "photo"), ("ch1-l1", "listener", 5.0, 7.0, "")], 12.0
    )
    shots = build_shots(
        m,
        {},
        PHOTOS,
        width=1920,
        height=1080,
        fps=30,
        min_shot=3.0,
        max_shot=6.0,
        overlays={"ch1-l1": "overlays/ch1-l1.png"},
    ).shots
    assert [x.start for x in shots] == pytest.approx([0.0, 6.0])
    assert shots[0].overlays == [{"image": "overlays/ch1-l1.png", "start": 5.0, "end": 6.0}]
    assert shots[1].overlays == [{"image": "overlays/ch1-l1.png", "start": 0.0, "end": 1.0}]


def test_old_shots_json_loads_and_empty_overlays_are_omitted():
    d = {
        "episode_id": "E1",
        "width": 160,
        "height": 90,
        "fps": 30,
        "shots": [
            {
                "chapter_id": "ch1",
                "start": 0.0,
                "duration": 1.0,
                "image": "cards/a.png",
                "motion": "still",
                "kind": "title_card",
                "seg_ids": [],
            }
        ],
    }
    loaded = ShotList.from_dict(d)
    assert loaded.shots[0].overlays == []
    assert "overlays" not in loaded.to_dict()["shots"][0]  # 猫の無い回の shots.json は今と同じ
    loaded.shots[0].overlays = [{"image": "overlays/x.png", "start": 0.0, "end": 1.0}]
    assert ShotList.from_dict(loaded.to_dict()).shots[0].overlays[0]["image"] == "overlays/x.png"


def _rgba(png: Path) -> bytes:
    """PNG を ffmpeg で RGBA の生の画素（左上から 1920×1080×4 バイト）にする。"""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-i",
        str(png),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
    ]
    return subprocess.run([*cmd, "-"], capture_output=True, check=True).stdout


def _px(raw: bytes, x: int, y: int, w: int = 1920) -> tuple[int, int, int, int]:
    i = (y * w + x) * 4
    return tuple(raw[i : i + 4])  # type: ignore[return-value]


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")
def test_render_overlays_transparent(tmp_path, chromium):
    out = render_overlays(
        [("ch1-l1", "えっ、そうなの？")],
        tmp_path,
        cat_image=None,
        width=1920,
        height=1080,
        templates_dir=TEMPLATES,
    )
    assert out == {"ch1-l1": "overlays/ch1-l1.png"}
    png = tmp_path / "overlays" / "ch1-l1.png"
    assert _png_size(png) == (1920, 1080)
    raw = _rgba(png)
    assert _px(raw, 5, 5)[3] == 0  # 左上は透明
    assert _px(raw, 900, 1080 - 40)[3] == 255  # 下の帯（透けない）
    # 小さな猫の絵（赤）を渡すと、その絵が左下に入る
    cat = tmp_path / "cat.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=40x40"]
        + ["-frames:v", "1", "-update", "1", str(cat)],
        check=True,
    )
    render_overlays(
        [("ch1-l1", "えっ、そうなの？")],
        tmp_path,
        cat_image=cat,
        width=1920,
        height=1080,
        templates_dir=TEMPLATES,
    )
    raw = _rgba(png)
    reds = [
        (x, y)
        for x in range(0, 124, 2)
        for y in range(600, 1080, 4)
        if _px(raw, x, y)[0] > 240
        and _px(raw, x, y)[1:] == (0, 0, 255)  # 赤（ffmpeg の変換で 253）
    ]
    assert reds


def test_listener_overlay_template_escapes_text():
    tpl = (TEMPLATES / "listener_overlay.html").read_text("utf-8")
    page = fill(tpl, {"text": "<b>x</b>", "cat": "", "mode": "no-cat"})
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")
@pytest.mark.parametrize("with_cat", [False, True])
def test_overlay_stays_outside_every_card_content_area(tmp_path, chromium, with_cat):
    """透明でない画素は、下の余白（y 984 以降）か、猫の絵の列（x 124 以下）だけ。"""
    cat = None
    if with_cat:  # 大きな絵でも、猫の列からはみ出さない
        cat = tmp_path / "cat.png"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=400x600"]
            + ["-frames:v", "1", "-update", "1", str(cat)],
            check=True,
        )
    render_overlays(
        [("a", "えっ、そうなの？ ちょっとびっくりした。" * 3)],
        tmp_path,
        cat_image=cat,
        templates_dir=TEMPLATES,
    )
    raw = _rgba(tmp_path / "overlays" / "a.png")
    bad = [
        (x, y)
        for y in range(1080)
        for x in range(1920)
        if raw[(y * 1920 + x) * 4 + 3] and y < 984 and x > 124
    ]
    assert not bad
    assert _px(raw, 900, 1040)[3] == 255  # 帯は透けない
    if with_cat:
        assert any(_px(raw, x, 900)[3] for x in range(0, 125))


def test_the_cat_in_the_real_settings_exists_and_is_transparent():
    """config/settings.toml の猫の絵（2026-12-22 オーナー「はい」）が、透ける PNG で置いてある。"""
    root = TEMPLATES.parent
    settings = tomllib.loads((root / "config" / "settings.toml").read_text("utf-8"))
    cat = root / settings["listener"]["cat_image"]
    head = cat.read_bytes()[:26]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    assert head[25] == 6  # 色の種類 6：RGB と透け具合
