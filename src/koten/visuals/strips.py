"""描いた絵の動きを、何コマかずつ並べた画像にする（koten scenes look）。

絵を描いた人が、オーナーに見せる前に、形のくずれ・はみ出し・動きのつながりを自分の目で確かめる。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from koten.visuals.cards import _browser
from koten.visuals.moving import read_motion
from koten.visuals.pictures_page import own_ids

FRAMES = 6  # 1 枚の絵のコマの数（始めから、動きの終わりか 1 周の終わりまで）
ROWS = 8  # 1 つの画像に入れる絵の数
CELL = (320, 180)

_STYLE = """body{margin:0;background:#444;display:grid;gap:4px}
body{grid-template-columns:repeat(%d,%dpx)}
div{height:%dpx}svg{width:100%%;height:100%%;display:block}"""
_SET = """document.querySelectorAll("[data-t]").forEach((d) => {
  const s = d.querySelector("svg"); s.pauseAnimations(); s.setCurrentTime(Number(d.dataset.t));
})"""


def _row(name: str, svg: str) -> str:
    motion = read_motion(svg)
    if motion is None:
        return f'<div data-t="0">{own_ids(svg, name)}</div>' + "<div></div>" * (FRAMES - 1)
    end = motion.play + motion.loop
    return "".join(
        f'<div data-t="{end * i / (FRAMES - 1):.3f}">{own_ids(svg, f"{name}-{i}")}</div>'
        for i in range(FRAMES)
    )


def film_strips(pictures: Mapping[str, Path], out: Path) -> list[Path]:
    """1 段に 1 枚の絵、左から右へ時刻の順。ROWS 枚ごとに 1 つの PNG を out に書く。"""
    out.mkdir(parents=True, exist_ok=True)
    names = list(pictures)
    w, h = CELL
    style = _STYLE % (FRAMES, w, h)
    written = []
    with _browser() as browser:
        for at in range(0, len(names), ROWS):
            part = names[at : at + ROWS]
            size = {"width": (w + 4) * FRAMES - 4, "height": (h + 4) * len(part) - 4}
            page = browser.new_page(viewport=size)
            rows = "".join(_row(n, pictures[n].read_text("utf-8")) for n in part)
            page.set_content(f"<style>{style}</style>{rows}")
            page.evaluate(_SET)
            path = out / f"look-{part[0]}-{part[-1]}.png"
            page.screenshot(path=str(path))
            page.close()
            written.append(path)
    return written
