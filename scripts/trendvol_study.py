"""一方向に強く動いているときほど、その先も荒れやすいか（AX-8。docs/trend_vol.md）。1 回だけ計算する。

    python scripts/trendvol_study.py --fetch         # 42 の市場の日足を Yahoo から取る（数分。止まったら、時間をおいて同じコマンドで続きから）
    python scripts/trendvol_study.py --check         # 計算の前の点検（期間と数だけ。何度でもよい。数秒）
    python scripts/trendvol_study.py                 # 判定（1 回だけ。点検に ⚠ があれば止まる。数分）
    python scripts/trendvol_study.py --warnings-seen 2,4   # 指令役が見て「進めてよい」と docs/trend_vol.md 9 章に書いた ⚠ だけを通す（⚠ の番号）

1 回計算したら、報告の置き場所に関係なく data/trendvol/AX8_DONE.json の印で止まる（動かし直さない）。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from cfdbot import trendvol as T  # noqa: E402
from cfdbot.context import fetch_yahoo  # noqa: E402
from cfdbot.universe import BY_KEY  # noqa: E402

SINCE, WAIT, GIVE_UP = "2000-01-01", 1.0, 3                                # 取り始める日・1 つ取るごとに待つ秒・続けて断られたら止める回数
SHORTER, LATER = 0.9, 40                                                   # 手元の行数のこの割合より短い・始まりが手元よりこの日数を超えて遅い表では、書き換えない
CODES = ("1", "2", "3", "4")


def stop_if_done(marker: Path) -> None:
    rec = T.done(marker)
    if rec is not None:
        sys.exit(f"もう 1 回計算してある（{rec.get('date')}: {rec.get('word')}）。1 回だけの決まり（docs/trend_vol.md 2.5）なので、動かし直さない")


def seen_warnings(text: str) -> set[str]:
    """指令役が見た ⚠ の番号（「2,4」の形）。"""
    names = set(text.split(","))
    if not names <= set(CODES):
        raise argparse.ArgumentTypeError(f"⚠ の番号（1〜4）で書く（いくつもあれば「,」で区切る）。今: {text!r}")
    return names


def held(p: Path) -> pd.DatetimeIndex | None:
    """手元のファイルの日付。無い・読めない・見出しだけなら None（取り直す）。"""
    try:
        day = pd.DatetimeIndex(pd.to_datetime(pd.read_csv(p, usecols=["date"])["date"]))
        return day if len(day) else None
    except Exception:  # noqa: BLE001
        return None


def fit_to_replace(new: pd.DataFrame, old: pd.DatetimeIndex | None) -> None:
    """空の表や、手元よりずっと短い表なら、断る（良いファイルを、そのまま残す）。"""
    if new.empty:
        raise RuntimeError("空の表が返った")
    if old is not None and (len(new) < SHORTER * len(old) or pd.to_datetime(new["date"].iloc[0]) > old[0] + pd.Timedelta(days=LATER)):
        raise RuntimeError(f"前より短い表が返った（{new['date'].iloc[0]} からの {len(new):,} 行。手元のは {old[0]:%Y-%m-%d} からの {len(old):,} 行）。手元のを残した")


def fetch(data: Path, today: pd.Timestamp, get=fetch_yahoo, wait=time.sleep) -> None:
    """無い市場と、古い市場だけを取る。きのうと今日の行は、まだ途中かもしれないので捨てる。"""
    folder = data / T.DIR
    folder.mkdir(parents=True, exist_ok=True)
    kept, took, failed, row = 0, 0, [], 0
    for k in T.KEYS:
        p, m = T.path(data, k), BY_KEY[k]
        old = held(p)
        if old is not None and (today - old[-1]).days <= T.OLD:
            kept += 1
            continue
        if took or failed:
            wait(WAIT)
        try:
            f = get(m.ticker, SINCE)
            f = f[pd.to_datetime(f["date"]) < today - pd.Timedelta(days=1)]
            fit_to_replace(f, old)
            part = p.with_suffix(".tmp")
            f.to_csv(part, index=False)
            part.replace(p)
            print(f"  ✓ {m.label}: {f['date'].iloc[0]}〜{f['date'].iloc[-1]}（{len(f):,} 行）", flush=True)
            took, row = took + 1, 0
        except Exception as e:  # noqa: BLE001  1 つ取れなくても、次へ進む
            failed.append(m.label)
            row += 1
            print(f"  ✗ {m.label}: {str(e)[:120]}", flush=True)
            if row >= GIVE_UP:
                sys.exit(f"止めた: 続けて {GIVE_UP} 回、取れなかった（Yahoo に断られているか、回線の不調）。取った分は残してある。今日はもう動かさない。別の日に、同じコマンドで続きから")
    after = ("別の日にもう一度 ./cfd trendvol --fetch（取れなかった分だけ取る）。2 回やっても取れない市場は、そのまま外して ./cfd trendvol --check" if failed else "./cfd trendvol --check")
    print(f"取った {took}・もう新しいのがあった {kept}・取れなかった {len(failed)}" + (f"（{'・'.join(failed)}）" if failed else "") + f"。次は{'、' if failed else ' '}{after}", flush=True)


def save(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None, root: Path | None = None, today=None, **net) -> Path | None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fetch", action="store_true", help="42 の市場の日足を Yahoo から取る（計算はしない）")
    p.add_argument("--check", action="store_true", help="計算の前の点検だけ（外れの比べは出さない）")
    p.add_argument("--warnings-seen", type=seen_warnings, metavar="2,4", help="指令役が見て「進めてよい」と docs/trend_vol.md 9 章に書いた ⚠ の番号")
    args = p.parse_args(argv)
    root = Path(root) if root else ROOT
    today = pd.Timestamp.today().normalize() if today is None else today
    marker, data = root / T.MARKER, root / "data"
    if not args.check:
        stop_if_done(marker)
    if args.fetch:
        fetch(data, today, **net)
        return None
    c = T.check(data, today)
    for t in T.check_lines(c):
        print(t, flush=True)
    copy = "点検の行を全部、docs/trend_vol.md の 9 章に書き写して、指令役に見せる"
    if args.check:
        if T.done(marker) is not None:
            print("点検だけ。計算は、もう済んでいる（1 回だけ。動かし直さない。結果は docs/trend_vol.md の 10 章）", flush=True)
        elif c["warnings"]:
            print(f"点検だけ。まだ計算していない。⚠ があるので、{copy}（9 章に、この ⚠ への指令役の返事がもうあれば、そのとおりに）", flush=True)
        else:
            print("点検だけ。まだ計算していない。判定は ./cfd trendvol（1 回だけ。先に、利用者に決まりの要点を伝えて確かめる）", flush=True)
        return None
    new = [text for code, text in zip(c["codes"], c["warnings"]) if code not in (args.warnings_seen or ())]
    if new:
        sys.exit("止めた: 指令役がまだ見ていない ⚠ がある。\n" + "\n".join(new) + f"\n何も計算していない。{copy}")
    if args.warnings_seen and not c["warnings"]:
        sys.exit("止めた: ⚠ は無いので、--warnings-seen は付けない。何も計算していない")

    now = datetime.now()
    print("計算を始める（数分）", flush=True)
    res = T.run(data)
    lines = T.report_lines(res, c, f"{now:%Y-%m-%d %H:%M}")
    try:
        T.mark(marker, res, lines, f"{now:%Y-%m-%d %H:%M}")                # 先に印（報告の中身も入る）。この後で止まっても、動かし直さない
    except OSError as e:
        sys.exit(f"止めた: 計算は終わったが、印を書けなかった（{e}）。結果は、まだ見せていないので、1 回に数えない。空き容量を確かめて（./cfd news status）、同じコマンドで、もう一度")
    path = root / "output" / "trendvol" / f"{now:%Y%m%d-%H%M}" / "report.md"
    save(path, lines)
    print("\n".join(lines[: lines.index("## 3. 計算の前の点検（書き写し）")]), flush=True)
    print(f"報告: {path}（docs/trend_vol.md に「10. 結果」として書き写す。cfdbot/trendvol.py の RESULT にも書く）", flush=True)
    return path


if __name__ == "__main__":
    main()
