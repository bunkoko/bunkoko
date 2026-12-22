"""オプションの指数（OVX・GVZ）は、原油・金の「次の週の値動きの大きさ」の予想に足しになるか（OI-1。docs/option_vol.md）。1 回だけ計算する。

    python scripts/optvol_study.py --check           # 計算の前の点検（期間と数だけ。何度でもよい。数秒）
    python scripts/optvol_study.py                   # 判定（1 回だけ。点検に ⚠ があれば止まる）
    python scripts/optvol_study.py --warnings-seen OI-1b:4   # 指令役が見て「進めてよい」と docs/option_vol.md 9 章に書いた ⚠ だけを通す（商品の記号:⚠ の番号）
    python scripts/optvol_study.py --without OI-1b   # ⚠ が残って直せない商品を外す（指令役が 9 章に書いた後だけ。⚠ の無い商品は外せない）

値段も指数も取りに行かない（./cfd context --only fred,yahoo が取ったものを読む）。
1 回計算したら、報告の置き場所に関係なく data/context/OI1_DONE.json の印で止まる（動かし直さない）。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cfdbot import optvol as V  # noqa: E402


def stop_if_done(marker: Path) -> None:
    rec = V.done(marker)
    if rec is not None:
        words = "・".join(f"{k} {w}" for k, w in rec.get("words", {}).items())
        sys.exit(f"もう 1 回計算してある（{rec.get('date')}{': ' + words if words else ''}）。1 回だけの決まり（docs/option_vol.md 2.5）なので、動かし直さない")


def seen_warnings(text: str) -> set[str]:
    """指令役が見た ⚠（「OI-1a:2,OI-1b:4」の形）。"""
    names = set(text.split(","))
    if not names <= set(V.WARNINGS):
        raise argparse.ArgumentTypeError(f"OI-1b:4 のように、商品の記号:⚠ の番号で書く（いくつもあれば「,」で区切る）。今: {text!r}")
    return names


def save(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None, root: Path | None = None, today=None) -> Path | None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="計算の前の点検だけ（外れの比べは出さない）")
    p.add_argument("--warnings-seen", type=seen_warnings, metavar="OI-1b:4,…", help="指令役が見て「進めてよい」と docs/option_vol.md 9 章に書いた ⚠（商品の記号:⚠ の番号）")
    p.add_argument("--without", choices=list(V.PRODUCTS), help="⚠ が残って直せない商品を外す。指令役が docs/option_vol.md 9 章に書いた後だけ")
    args = p.parse_args(argv)
    root = Path(root) if root else ROOT
    marker, data = root / V.MARKER, root / "data"
    if not args.check:
        stop_if_done(marker)
    try:
        c = V.check(data, today)
    except V.NotReady as e:
        sys.exit(f"止めた: {e}。何も計算していない")
    for t in V.check_lines(c):
        print(t, flush=True)
    if args.check and V.done(marker) is not None:
        print("点検だけ。計算は、もう済んでいる（1 回だけ。動かし直さない。結果は docs/option_vol.md の 10 章）", flush=True)
        return None
    if args.check:
        print("点検だけ。まだ計算していない" + ("。⚠ があるので、点検の行を全部、docs/option_vol.md の 9 章に書き写して、指令役に見せる（9 章に、この ⚠ への指令役の返事がもうあれば、そのとおりに）" if c["warnings"] else "。判定は ./cfd optvol（1 回だけ。先に、利用者に決まりの要点を伝えて確かめる）"), flush=True)
        return None
    if args.without and not c["rows"][args.without]["warnings"]:
        sys.exit(f"止めた: {args.without} に ⚠ は無いので、外せない。何も計算していない")
    left = [x for key, r in c["rows"].items() if key != args.without for x in zip(r["codes"], r["warnings"])]
    new = [text for code, text in left if code not in (args.warnings_seen or ())]
    if new:
        sys.exit("止めた: 指令役がまだ見ていない ⚠ がある。\n" + "\n".join(new) + "\n何も計算していない。点検の行を全部、docs/option_vol.md の 9 章に書き写して、指令役に見せる")
    if args.warnings_seen and not left:
        sys.exit("止めた: 計算する商品に ⚠ は無いので、--warnings-seen は付けない。何も計算していない")

    now = datetime.now()
    print("計算を始める（数秒〜数十秒）", flush=True)
    res = V.run(data, args.without)
    lines = V.report_lines(res, c, f"{now:%Y-%m-%d %H:%M}")
    V.mark(marker, res, lines, f"{now:%Y-%m-%d %H:%M}")                    # 先に印（報告の中身も入る）。この後で止まっても、動かし直さない
    path = root / "output" / "optvol" / f"{now:%Y%m%d-%H%M}" / "report.md"
    save(path, lines)
    print("\n".join(lines[: lines.index("## 3. 計算の前の点検（書き写し）")]), flush=True)
    print(f"報告: {path}（docs/option_vol.md に「10. 結果」として書き写す。cfdbot/optvol.py の RESULT にも書く）", flush=True)
    return path


if __name__ == "__main__":
    main()
