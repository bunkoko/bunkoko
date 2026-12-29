"""絵を並べた画像（koten scenes look）。オーナーに見せる前に、自分の目で確かめる。

film_strips は、Claude が描いた動く絵を 1 段に 1 枚、左から時刻の順に並べ、下にその絵のあいだの
語りを添える（形のくずれ・はみ出し・動きのつながりを見る）。big_frame は、決めた時刻の 1 枚を、
本物の猫を重ねて大きく出す。contact_sheets は、文字を重ねた ChatGPT の絵を並べる。
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from pathlib import Path

from koten.visuals.cards import _browser, photo_data_uri
from koten.visuals.moving import read_motion
from koten.visuals.pictures import Picture
from koten.visuals.pictures_page import own_ids

FRAMES = 6  # 1 枚の絵のコマの数（始めから、動きの終わりか 1 周の終わりまで）
ROWS = 8  # 1 つの画像に入れる絵の数
CELL = (320, 180)
WORDS = 44  # 語りを書く段の高さ
GAP = 4

_STYLE = """body{margin:0;background:#444;display:grid;gap:%dpx}
body{grid-template-columns:repeat(%d,%dpx)}
div{height:%dpx;position:relative}svg{width:100%%;height:100%%;display:block}
i{position:absolute;right:4px;top:2px;font:13px sans-serif;color:#fff;opacity:.7}
p{grid-column:1/-1;margin:0;height:%dpx;overflow:hidden;font:15px/21px "Noto Sans JP",sans-serif;
color:#fff;padding:0 6px;box-sizing:border-box}"""
_SET = """document.querySelectorAll("[data-t]").forEach((d) => {
  const s = d.querySelector("svg"); s.pauseAnimations(); s.setCurrentTime(Number(d.dataset.t));
})"""


SHEET = (3, 4)  # 並べた一覧 1 枚の、横と縦の数
_SHEET_STYLE = """body{margin:0;background:#444;display:grid;gap:4px;
grid-template-columns:repeat(%d,480px)}figure{margin:0;height:294px}img{width:480px;height:270px}
figcaption{font:15px/22px "Noto Sans JP",sans-serif;color:#fff;padding:0 6px}"""


def words_of(p: Picture) -> str:
    """絵の番号・出ている秒と、語り（わかれば、文ごとに始まりの秒を付ける）。"""
    head = f"{p.name}（{p.seconds:g}秒）　"
    sentences = p.text.replace("。", "。\n").split()
    if len(sentences) != len(p.starts):
        return head + p.text
    marks = (f"［{at:g}秒］{x}" for at, x in zip(p.starts, sentences, strict=True))
    return head + "　".join(marks)


def _row(name: str, svg: str, words: str) -> str:
    motion = read_motion(svg)
    end = motion.play + motion.loop if motion else 0
    times = [end * i / (FRAMES - 1) for i in range(FRAMES)] if motion else [0]
    cells = "".join(
        f'<div data-t="{t:.3f}">{own_ids(svg, f"{name}-{i}")}<i>{t:.1f}秒</i></div>'
        for i, t in enumerate(times)
    )
    return cells + "<div></div>" * (FRAMES - len(times)) + f"<p>{html.escape(words)}</p>"


def film_strips(
    pictures: Mapping[str, Path], out: Path, *, words: Mapping[str, str] | None = None
) -> list[Path]:
    """1 段に 1 枚の絵、左から右へ時刻の順。下に words（絵の名前 → 語り）を書く。

    ROWS 枚ごとに 1 つの PNG を out に書く。"""
    out.mkdir(parents=True, exist_ok=True)
    names = list(pictures)
    w, h = CELL
    style = _STYLE % (GAP, FRAMES, w, h, WORDS)
    written = []
    with _browser() as browser:
        for at in range(0, len(names), ROWS):
            part = names[at : at + ROWS]
            tall = (h + GAP + WORDS + GAP) * len(part) - GAP
            page = browser.new_page(viewport={"width": (w + GAP) * FRAMES - GAP, "height": tall})
            rows = "".join(
                _row(n, pictures[n].read_text("utf-8"), (words or {}).get(n, n)) for n in part
            )
            page.set_content(f"<style>{style}</style>{rows}")
            page.evaluate(_SET)
            path = out / f"look-{part[0]}-{part[-1]}.png"
            page.screenshot(path=str(path))
            page.close()
            written.append(path)
    return written


def big_frame(picture: Path, at: float, out: Path, *, cat: Path | None = None) -> Path:
    """絵の at 秒の姿を、cat（猫の重ね絵。画面と同じ大きさの透明な PNG）を重ねて大きく撮る。"""
    out.mkdir(parents=True, exist_ok=True)
    over = f'<img alt="" src="{photo_data_uri(cat)}">' if cat else ""
    path = out / f"{picture.stem}-{at:g}.png"
    with _browser() as browser:
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=2 / 3)
        page.set_content(
            "<style>body{margin:0}svg,img{position:absolute;inset:0;width:1920px;height:1080px}"
            f"</style><div data-t={at:.3f}>{picture.read_text('utf-8')}</div>{over}",
            wait_until="load",
        )
        page.evaluate(_SET)
        page.screenshot(path=str(path))
    return path


def contact_sheets(images: Sequence[tuple[str, Path]], out: Path) -> list[Path]:
    """横長の画像を、名前を下に付けて並べる。SHEET の数ごとに 1 つの PNG を out に書く。"""
    columns, rows = SHEET
    size = {"width": (480 + GAP) * columns - GAP, "height": (294 + GAP) * rows - GAP}
    written = []
    with _browser() as browser:
        for at in range(0, len(images), columns * rows):
            page = browser.new_page(viewport=size)
            cells = "".join(
                f'<figure><img alt="" src="{photo_data_uri(path)}">'
                f"<figcaption>{html.escape(name)}</figcaption></figure>"
                for name, path in images[at : at + columns * rows]
            )
            page.set_content(f"<style>{_SHEET_STYLE % columns}</style>{cells}", wait_until="load")
            path = out / f"sheet-{len(written) + 1}.png"
            page.screenshot(path=str(path))
            page.close()
            written.append(path)
    return written
