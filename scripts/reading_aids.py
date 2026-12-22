"""読み方の材料（SM-5・SM-1・SM-3 の①。docs/reading_aids.md）。文書に書いてある数字だけを使う（値段は使わない・どこにもつながない）。

    python scripts/reading_aids.py

判定はしない・試した数に入れない。何度動かしても同じ数字になる。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cfdbot import reading as G  # noqa: E402


def main(root: Path | None = None, paths: int = G.PATHS) -> Path:
    root = Path(root) if root else ROOT
    now = datetime.now()
    lines = G.report_lines(G.past(root / G.PAST), f"{now:%Y-%m-%d %H:%M}", paths=paths)
    path = root / "output" / "reading" / f"{now:%Y%m%d-%H%M}" / "report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)
    print(f"報告: {path}", flush=True)
    return path


if __name__ == "__main__":
    main()
