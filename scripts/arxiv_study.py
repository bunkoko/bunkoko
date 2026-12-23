"""arXiv の論文の手法のうち、手元で計算できるもの（docs/arxiv_calc.md）。判定はしない・試した数に入れない。

    python scripts/arxiv_study.py calc    # クラウドの分（文書の数字・式・乱数で作った世界だけ。相場のデータは使わない）
    python scripts/arxiv_study.py look    # Mac の分（手元のデータを読むだけ。値段は取りに行かない。2026-12-23 に全部済んだ。出し直すのは指令役が頼んだときだけ）

--only AX-11,AX-12 や --only 8.3.1,8.3.3（報告の節の番号）で、その表だけを動かせる。
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from cfdbot import ax as A  # noqa: E402

CLOUD = ("stopline", "toll", "season", "band", "costs", "shrink", "lean", "events", "meter", "leadlag", "widths")
MAC = ("newmoney", "payout", "rolls", "cuts", "trendsplit", "ushape", "cryptoswing", "stocks")


def parts(modules) -> list[A.Part]:
    """部品の項目を、番号の順に並べる。"""
    got = [p for m in modules for p in importlib.import_module(f"cfdbot.ax.{m}").PARTS]
    return sorted(got, key=lambda p: [int(x) for x in p.number.split(".")])


def pick(todo: list[A.Part], only: str, chapter: str) -> list[A.Part]:
    """only（コンマで区切った、手法の番号か、報告の節の番号）に合う項目。空なら全部。知らない番号があれば ValueError。"""
    want = {x.strip() for x in only.split(",") if x.strip()}
    names = {p.item: p for p in todo} | {f"{chapter}.{p.number}": p for p in todo}
    if want - set(names):
        have = "・".join(f"{chapter}.{p.number} {p.item}" for p in todo)
        raise ValueError(f"知らない番号: {', '.join(sorted(want - set(names)))}（あるのは {have}）")
    return [p for p in todo if not want or want & {p.item, f"{chapter}.{p.number}"}]


def _one(part: A.Part, args: tuple):
    return part.compute(*args)


def gather(todo: list[A.Part], chapter: str, args: tuple, strict: bool = False, jobs: int = 1) -> tuple[list[str], dict]:
    """項目を動かして、報告の行と数字の辞書を返す。strict でなければ、1 つが止まっても、理由を書いて次へ進む。"""
    text, numbers = [], {}
    pool = ProcessPoolExecutor(jobs) if jobs > 1 else None
    try:
        waiting = [pool.submit(_one, p, args) for p in todo] if pool else [None] * len(todo)
        for p, w in zip(todo, waiting):
            text += [f"### {chapter}.{p.number} {p.title}（{p.item}）", ""]
            try:
                got = w.result() if w else _one(p, args)
                text += [*p.lines(got), ""]
                numbers[p.item] = got
            except A.NotReady as e:
                text += [f"出せなかった: {e}", ""]
            except Exception as e:  # noqa: BLE001  1 つの表のために、ほかの表を止めない
                if strict:
                    raise
                text += [f"⚠ 途中で止まった: {type(e).__name__}: {e}（この行を指令役に見せる）", ""]
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
    return text, numbers


def _plain(x):
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, np.generic):
        return x.item()
    raise TypeError(f"数字にできない: {type(x).__name__}")


def save(text: list[str], numbers: dict, out: Path, name: str, when: str) -> Path:
    """報告（md）と、数字そのもの（json）を置く。"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.md"
    path.write_text("\n".join([f"# 論文の手法の計算（{when}）", "", *text]) + "\n", encoding="utf-8")
    (out / f"{name}.json").write_text(json.dumps(numbers, ensure_ascii=False, default=_plain, indent=1) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> Path:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("calc", "look"))
    p.add_argument("--only", default="", help="動かす番号（例 AX-11,AX-12。報告の節の番号でもよい: 8.3.1,8.3.3）。既定は全部")
    p.add_argument("--data", default="data", help="データの置き場（look だけ。既定 data）")
    p.add_argument("--out", default="output/arxiv", help="報告の保存先")
    p.add_argument("--jobs", type=int, default=4, help="同時に動かす数（calc だけ）")
    args = p.parse_args(argv)
    cloud = args.what == "calc"
    chapter = "7" if cloud else "8"
    try:
        todo = pick(parts(CLOUD if cloud else MAC), args.only, chapter)
    except ValueError as e:
        p.error(str(e))
    text, numbers = gather(todo, chapter, () if cloud else (Path(args.data),), strict=cloud, jobs=args.jobs if cloud else 1)
    now = datetime.now()
    path = save(text, numbers, Path(args.out) / f"{now:%Y%m%d-%H%M}", args.what, f"{now:%Y-%m-%d %H:%M}")
    print("\n".join(text), flush=True)
    print(f"報告: {path}（docs/arxiv_calc.md の {chapter} 章に書き写す。判定はしない）", flush=True)
    return path


if __name__ == "__main__":
    main()
