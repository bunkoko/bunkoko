"""8 つの姿を 1 つずつ SVG に書き出す。

uv run --no-project --with shapely --with scipy python export_svg.py
"""

import pathlib

import poses
from shapely.ops import unary_union

for name, make in poses.ALL.items():
    c = make()
    x0, y0, x1, y1 = unary_union([c.body, c.whisk, c.marks]).buffer(4).bounds
    pathlib.Path(f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{x0:.1f} {y0:.1f} {x1 - x0:.1f} {y1 - y0:.1f}">{c.svg()}</svg>\n',
        encoding="utf-8",
    )
