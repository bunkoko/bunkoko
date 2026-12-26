"""J-Quants（JPX 総研の公式 API）の確認と取得（./cfd jquants）。docs/survivorship.md の段階 1 と、段階 2 の取得の道具（8.6）。

    python scripts/jquants.py key            # API キーを保存する（入力を求める。~/.bunkoko/jquants.json、権限 600。このリポジトリの外）
    python scripts/jquants.py check          # 無料プランで、過去の一覧に後で消えた会社が入るか・その値段が取れるか などを確かめる（数分〜20 分。ページ分けしだい）
    python scripts/jquants.py fetch --from 2024-12-01 --to 2026-07-31             # 日足・財務・月末の一覧を日付ごとに取る（続きから取れる。Free は 13 秒に 1 件）
    python scripts/jquants.py fetch --from 2008-05-07 --to 2026-10-30 --plan premium   # 有料の 1 か月の間に（契約は利用者がはっきり頼んだときだけ）
    python scripts/jquants.py status         # 何を何日分・何行取ったか（ネットにはつながない）
    python scripts/jquants.py recheck --check   # 確かめ直しの計算の前の点検と、道具の 2 つ目の予行（数と名前だけ。ネットにはつながない。docs/survivorship.md 8.7）
    python scripts/jquants.py days           # 別の出所の営業日の表（Yahoo。日付だけ）を data/jquants_days.csv に書く（status・recheck の --trading-days に渡す）
    python scripts/jquants.py added --check  # 足す検証（docs/jquants_added.md）の、計算の前の点検（数と名前だけ。何度でもよい。ネットにはつながない）

キーは J-Quants のダッシュボードの設定（Settings → API Key）で発行する（登録は利用者が行う）。
取ったものは data/jquants/ に置く（コミットしない。規約: 個人の私的利用のみ・再配布は不可）。
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cfdbot import jquants as J  # noqa: E402
from cfdbot import survivorship as S


def _lock(f: Path | None = None, what: str = "作業（取得・確認・足す検証の計算）") -> Path:
    """同時に 2 本動かさない（速さの決まりを守るため）。印はキーと同じ所に 1 つ（~/.bunkoko/jquants.lock）で、fetch も check も同じ印を見る
    （2026-11-11 点検の指摘で直した。前は置き場所ごと・fetch だけだった）。前の回が落ちて残った印は、その番号のプログラムがもう無ければ消す。
    f を渡せば、別の印（確かめ直しの計算の間だけ置く J.CALC_LOCK）。"""
    f = f or J.LOCK_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                pid = int(f.read_text().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            alive = False
            if pid > 0:
                try:
                    os.kill(pid, 0)
                    alive = True
                except ProcessLookupError:
                    alive = False
                except PermissionError:
                    alive = True
            else:                                        # 空・0 以下・読めない印は古い印。ただし、いま書いている途中かもしれない新しい印は消さない
                try:
                    alive = time.time() - f.stat().st_mtime < 10
                except OSError:
                    alive = False
            if alive:
                raise SystemExit(f"もう 1 本の J-Quants の{what}が動いている（{f}、番号 {pid or '?'}）。終わるのを待つ")
            f.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w") as h:
            h.write(str(os.getpid()))
        return f
    raise SystemExit(f"印（{f}）を置けなかった。もう一度動かす")


def _fetch(args, getter, sleep, today: pd.Timestamp) -> Path:
    if not args.start or not args.end:
        raise SystemExit("--from と --to（YYYY-MM-DD）を付ける。例: ./cfd jquants fetch --from 2024-12-01 --to 2026-07-31")
    if args.interval is not None and args.interval < J.PLAN_INTERVAL[args.plan]:
        print(f"注意: --interval {args.interval:g} はプラン {args.plan} の間隔（{J.PLAN_INTERVAL[args.plan]:g} 秒）より速いので使わない（遅くする方にだけ効く）")
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    if start > end:
        raise SystemExit("--from が --to より後になっている")
    paths = {}
    for a in args.also:
        name, _, path = a.partition("=")
        if not name or not path.startswith("/") or name in J.FETCH_KINDS:
            raise SystemExit(f"--also は 名前=/入口 の形で書く（例: dividend=/…）。受け取ったもの: {a}")
        paths[name] = path
    kinds = [k.strip() for k in args.what.split(",") if k.strip()] + list(paths)
    interval = J.plan_interval(args.plan, args.interval)     # --interval は遅くする方にだけ効く
    root = Path(args.dir)
    if args.plan == "free":
        lo, hi = J.free_window(today)
        if start < lo or end > hi:
            print(f"注意: Free で取れるのは {lo:%Y-%m-%d}〜{hi:%Y-%m-%d} ごろ（直近 12 週間を除く 2 年）。外の日は断られ、3 回続くと止まる")
    allp = dict(J.FETCH_KINDS, **paths)
    unknown = [k for k in kinds if k not in allp]
    if unknown:
        raise SystemExit(f"知らない種類: {', '.join(unknown)}（使えるのは {', '.join(allp)}）")
    try:
        todo = J.fetch_plan(J.load_state(root), root, start, end, kinds, args.plan, today, args.retry_empty)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    rest = {k: v for k, v in todo.items() if k != "master"}
    n = sum(len(v) for v in rest.values())
    secs = sum(len(v) * J.call_interval(interval, allp[k]) for k, v in rest.items())
    print(f"プラン {args.plan}、間隔 {interval:g} 秒。これから取る日: " + "、".join(f"{k} {len(v):,}" for k, v in rest.items())
          + ("、master は日足の後に月末の日を決める" if "master" in kinds else "")
          + f"。少なくとも {n:,} 回・{secs / 3600:.1f} 時間（1 日分が何ページかに分かれると、その分だけ増える）")
    if args.dry_run:
        return root
    if getter is None:
        getter = _getter()
    lock = _lock()
    try:
        client = J.Client(getter, interval=interval, path_interval=J.PATH_INTERVAL, **({"sleep": sleep} if sleep else {}))
        res = J.run_fetch(client, start, end, kinds, args.plan, root=root, now=today, max_calls=args.max_calls,
                          retry_empty=args.retry_empty, paths=paths)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    finally:
        lock.unlink(missing_ok=True)
    for k, v in res["kinds"].items():
        print(f"{k}: 取った {v['saved']:,} 日（{v['rows']:,} 行）、行なし {v['empty']:,} 日、取れなかった {v['failed']:,} 日")
    if res["undecided_months"]:
        print(f"月末の一覧をまだ取っていない月 {len(res['undecided_months'])}（日足が月末まで取れてから）: " + "、".join(res["undecided_months"][:6]))
    print("\n".join(J.status_lines(J.fetch_status(root))))
    print(f"呼び出し {res['calls']:,} 回。" + (f"止めた: {res['stopped']}" if res["stopped"] else "頼まれた分は終わった"))      # いちばん最後: 記録の終わりだけを見ても、止まった理由が分かるように
    return root


def _recheck(args) -> Path:
    """確かめ直し（段階 3。docs/survivorship.md 8.7・8.8 の 70）。--check は点検と予行だけ（何度でもよい）。付けなければ、そのあと 1 回だけ計算する。"""
    from cfdbot import recheck as R

    if args.check:
        return _recheck_now(args)
    try:                                                    # もう計算した・利用者の決め・指令役の合図・試した数・営業日の表が付いているか・プラン
        R.gate(Path(args.dir), args.before, args.trading_days)    # （止めを言う順は 8.8 の 71。営業日の表を読むのは、この後）
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    lock = _lock(J.CALC_LOCK, "確かめ直しの計算")           # 1 回だけの印は、終わってから置くので、動いている間は、これで 2 本目を止める（8.8 の 77）
    try:
        return _recheck_now(args)
    finally:
        lock.unlink(missing_ok=True)


def _recheck_now(args) -> Path:
    from cfdbot import recheck as R

    root = Path(args.dir)
    try:
        td = J.read_trading_days(Path(args.trading_days)) if args.trading_days else None
        lines, warns = S.check(root, universe=Path(args.universe), trading_days=td)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    print("\n".join(lines + warns), flush=True)
    prep = None
    try:                                                    # 道具の 2 つ目・3 つ目の予行（数だけ）。何が通らないかを知るためのものなので、止まった所もそのまま出す
        more, more_warns, prep = R.rehearsal(root, universe=Path(args.universe))
    except Exception as e:  # noqa: BLE001  予行は診断のためのもの。止まった所を出して、点検の行は残す
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        more, more_warns = [], [f"⚠ 道具の 2 つ目の予行が途中で止まった: {type(e).__name__}: {e}（{Path(at.filename).name}:{at.lineno}）"]
    print("\n".join(more + more_warns), flush=True)
    if args.check:
        if warns + more_warns:
            raise SystemExit(f"⚠ が {len(warns + more_warns)} 行ある。この行をそのまま利用者に伝えて、指令役に見せてもらう（判定の計算は、⚠ が無くなってから）")
        print("⚠ は無い")
        return root
    if warns:                                               # 点検の ⚠ は、付け足しの引数で越えられない（8.2 の 8・8.8 の 11）
        raise SystemExit(f"止めた: 点検に ⚠ が {len(warns)} 行ある。計算しない（この ⚠ は、--warnings-seen でも越えられない。"
                         "行をそのまま利用者に伝えて、指令役に見せてもらう）")
    if prep is None:
        raise SystemExit("止めた: 計算に使う表を作れなかった（上の ⚠）。計算しない")
    if more_warns and not args.warnings_seen:
        raise SystemExit(f"止めた: 予行に ⚠ が {len(more_warns)} 行ある。計算しない。行をそのまま利用者に伝えて、指令役に見せてもらう"
                         "（指令役が見て「進めてよい」と docs/survivorship.md 7 章に書いた後だけ --warnings-seen）")
    print("\n1 回だけの計算を始める（学び直しがあるので、時間がかかる。途中で止まっても、印が無ければ、同じコマンドでやり直せる）…", flush=True)
    try:
        f = R.run(prep, args.before, out=Path(args.out), checks=lines + more + more_warns, log=lambda x: print(x, flush=True))
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    print(f"\n報告: {f}（判定は 1 章。2 章は対照と偏りの大きさ、3 章は参考）。1 回だけの計算は済んだ（印 {R.marker(root)}。消さない・動かし直さない）", flush=True)
    return f


def _added_fetch(args, getter, sleep, now: pd.Timestamp) -> Path:
    """足す検証の一部が使う、別のデータ（docs/jquants_added.md 6 章の 5）を、もとのデータのとなりに取る。続きから。

    --check ＝ はじめの確かめ（種類ごとに 2 日分ずつ取って、項目の名前と数だけを出す）・--dry-run ＝ 様子だけ（つながない）。
    """
    from cfdbot.added import extra as E

    main = Path(args.dir)
    root, lock = E.beside(main), None
    say = lambda x: print(x, flush=True)
    try:
        plan = S.only_plan(J.load_state(main))                                     # 取る期間とプランは、もとのデータに合わせる
        if args.dry_run:
            say("\n".join(E.status_lines(main, root, now)))
            return root
        getter = getter or _getter()
        lock = _lock()
        client = J.Client(getter, interval=J.plan_interval(plan, args.interval), path_interval=J.PATH_INTERVAL, **({"sleep": sleep} if sleep else {}))
        if args.check:
            lines = E.sample(client, main, root, now, log=lambda x: print(x, file=sys.stderr, flush=True))
            f = Path(args.out) / f"{pd.Timestamp.now(tz='Asia/Tokyo'):%Y%m%d-%H%M}" / "added_names.txt"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("\n".join(lines) + "\n", encoding="utf-8")
            say("\n".join([*lines, f"この行は、全部 {f} にも書いた（項目の名前と数だけ）"]))
            return f
        res = E.fetch(client, main, root, now, max_calls=args.max_calls, log=say)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    finally:
        if lock:
            lock.unlink(missing_ok=True)
    say("\n".join(E.status_lines(main, root, now)))
    say(f"呼び出し {res['calls']:,} 回。" + (f"止めた: {res['stopped']}" if res["stopped"] else "頼まれた分は終わった"))
    return root


def _strangers(args) -> list[str]:
    """足す検証（added）では使わない引数のうち、付いているもの。黙って捨てると、試すつもりで、1 回だけの計算や、長い取得が始まってしまう。"""
    given = {"--from": args.start, "--to": args.end, "--what": args.what != WHAT, "--also": args.also, "--plan": args.plan != PLAN, "--retry-empty": args.retry_empty,
             "--before": args.before is not None, "--warnings-seen": args.warnings_seen, "--universe": args.universe != str(S.UNIVERSE), "--days-file": args.days_file != str(DAYS_FILE)}
    if args.fetch:
        given["--trading-days"] = args.trading_days
    else:
        given |= {"--dry-run": args.dry_run, "--max-calls": args.max_calls is not None, "--interval": args.interval is not None, "--today": args.today}
    return [name for name, on in given.items() if on]


def _added(args) -> Path:
    """足す検証（docs/jquants_added.md）。--check は点検（と、でたらめな値段での通しの予行）だけ（何度でもよい）。付けなければ、もう一度点検してから、指令役の合図のある番号を、1 回だけ計算する。"""
    from cfdbot.added import drill
    from cfdbot.added import study as T

    root, made, lock = Path(args.dir), f"{pd.Timestamp.now(tz='Asia/Tokyo'):%Y%m%d-%H%M}", None
    say = lambda x: print(x, file=sys.stderr, flush=True)                          # 進み具合は、書き写す行と混ぜない
    try:
        why = None if args.check else T.refuse(root)
        if why:                                                                    # 計算してはいけない理由は、営業日の表を読む前に言う
            raise J.Stop(why)
        lock = None if args.check else _lock()                                     # 1 回だけの計算は、同時に 2 つ動かさない・取得の間は始めない
        td = J.read_trading_days(Path(args.trading_days)) if args.trading_days else None
        if not args.check:
            T.gate(root, td)
        r, found, plans = T.look(root, td, log=say)
        if args.check:
            f = Path(args.out) / made / "added_check.txt"                          # 長い出力は、途中が省かれて届くことがあるので、ファイルにも書く
            f.parent.mkdir(parents=True, exist_ok=True)
            save = lambda *more: f.write_text("\n".join([*found.lines, *found.warns, *more]) + "\n", encoding="utf-8")
            save("（計算の通しの予行を始める前までの行。この行が残っていたら、予行の途中で切れている: 同じコマンドで、もう一度）")
            say(f"  ここまでの点検の行は {f} に書いた。計算の通しの予行を始める…")
            drill.run(r, found, plans, log=say)
            last = T.next_step(found, root, f)
            save(last)
            print("\n".join([*found.lines, *found.warns, last]), flush=True)
            return f
        print("\n".join([*found.lines, *found.warns]), flush=True)
        print("\n1 回だけの計算を始める（数分〜数十分。途中で止まっても、印が無ければ、同じコマンドでやり直せる。やり直す前に、指令役に見せる）…", flush=True)
        f = T.run(r, found, plans, out=Path(args.out), made=made, log=say)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    finally:
        if lock:
            lock.unlink(missing_ok=True)
    print(f"\n報告: {f}（判定は 1 章。2 章からは参考で、判定しない）。1 回だけの計算は済んだ（印 {root / T.MARKER}。消さない・動かし直さない）", flush=True)
    return f


DAYS_FILE = Path("data") / "jquants_days.csv"       # 別の出所の営業日の表（Yahoo。日付だけ。J-Quants のデータではない。コミットしない）
PLAN, WHAT = "free", "bars,fins,master"             # fetch の、プランと種類の既定
DAYS_FROM, PERIOD_START = "2008-01-01", "2008-05-07"   # 表を取り始める日・確かめ直しの始まり（docs/survivorship.md 2 章）


def _days(args) -> Path:
    """別の出所の営業日の表を書く（docs/survivorship.md 8.2 の 8 の突き合わせ用）。Yahoo の日付だけで、値段は書かない。J-Quants にはつながない。"""
    since = args.start or DAYS_FROM
    try:
        days = J.trading_days(since)
    except Exception as e:  # noqa: BLE001  Yahoo の誤りは種類が多い。止めた理由を 1 行で出す（前の表は残す）
        raise SystemExit(f"止めた: 営業日の表を取れなかった（{type(e).__name__}: {str(e)[:120]}）。時間をおいて、同じコマンドで")
    if len(days) < 20:
        raise SystemExit(f"止めた: 営業日の表に 20 日分も無い（{len(days)} 日）。時間をおいて、同じコマンドで")
    out, late, (n, odd) = Path(args.days_file), days[0] > PERIOD_START, J.holidays(days, since)
    what = f"Yahoo の日経平均か 1306 に、出来高のある日。{days[0]}〜{days[-1]}・{len(days):,} 日）"
    if (late or odd) and out.exists():                                             # おかしな表で、前の良い表をつぶさない
        print(f"営業日の表: {out} は、前のまま残した（新しく取れたものは、下の ⚠ のとおり、おかしい。{what}")
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("Date\n" + "\n".join(days) + "\n", encoding="utf-8")
        print(f"営業日の表: {out}（{what}")
    print("平日のうち、表に無い日（休みの日）の数: " + "・".join(f"{y} {k}" for y, k in n.items()))
    if late:
        print(f"⚠ 表の始まり（{days[0]}）が、確かめ直しの始まり（{PERIOD_START}）より後。それより前の「行なしの平日」は突き合わせられない"
              "（この行をそのまま利用者に伝えて、指令役へ）")
    if odd:
        print(f"⚠ 休みの日の数が見当（年 {J.EMPTY_PER_YEAR[0]}〜{J.EMPTY_PER_YEAR[1]} 日）から外れた年がある: " + "・".join(f"{y}（{n[y]}）" for y in odd)
              + "。表が正しくないおそれ（この行をそのまま利用者に伝えて、指令役へ）")
    return out


def _getter():
    key = J.load_key()
    if not key:
        raise SystemExit("J-Quants の API キーが無い。J-Quants に無料で登録し、ダッシュボードの設定 → API Key で発行して、"
                         "./cfd jquants key で保存する（docs/survivorship.md 3.1）")
    return J.http_getter(key)


def main(argv: list[str] | None = None, getter=None, sleep=None) -> Path | None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["check", "key", "fetch", "status", "recheck", "days", "added"])
    p.add_argument("--check", action="store_true", help="recheck・added: 計算の前の点検だけ（数と名前だけ。成績は出さない。何度でもよい）")
    p.add_argument("--fetch", action="store_true", help="added: 一部の番号が使う、別のデータを取る（続きから。--check を付けると、はじめの確かめだけ・--dry-run なら様子だけ）")
    p.add_argument("--universe", default=str(S.UNIVERSE), help="recheck: 今の 490 社の一覧（既定 data/stocks/universe_jp.csv）")
    p.add_argument("--before", type=int, default=None, metavar="数",
                   help="recheck: 計算の前の試した数（その時点の docs/review.md の数。--check を付けないときに要る）")
    p.add_argument("--warnings-seen", action="store_true",
                   help="recheck: 予行の ⚠ を、指令役が見て「進めてよい」と docs/survivorship.md 7 章に書いた後だけ付ける（点検の ⚠ は越えられない）")
    p.add_argument("--today", help="今日として扱う日（試験用）")
    p.add_argument("--interval", type=float, default=None,
                   help="呼び出しの間隔（秒）。遅くする方にだけ効く（プランごとの値より速い数は使わない。Free は 13）")
    p.add_argument("--trading-days", default=None, metavar="CSV",
                   help="status: 別の出所の営業日（1 列目か Date の列が日付の CSV。days が書く表など）。行なしの平日と突き合わせる")
    p.add_argument("--days-file", default=str(DAYS_FILE), help="days: 営業日の表を書く場所（既定 data/jquants_days.csv。コミットしない）")
    p.add_argument("--out", default="output/jquants")
    p.add_argument("--from", dest="start", help="fetch: 始まりの日（YYYY-MM-DD）。days: 表を取り始める日（既定 2008-01-01）")
    p.add_argument("--to", dest="end", help="fetch: 終わりの日（YYYY-MM-DD）")
    p.add_argument("--plan", choices=sorted(J.PLAN_INTERVAL), default=PLAN, help="fetch: 契約しているプラン（間隔が決まる。既定は free）")
    p.add_argument("--what", default=WHAT, help="fetch: 取る種類（bars 日足・fins 財務・master 月末の一覧。カンマ区切り）")
    p.add_argument("--also", action="append", default=[], metavar="名前=/入口",
                   help="fetch: 日付 1 つで呼べるほかの入口を足す（入口の名前を公式の文書で確かめた後だけ。配当金など）")
    p.add_argument("--dir", default=str(J.DATA_DIR), help="fetch・status: 置き場所（既定 data/jquants。コミットしない）")
    p.add_argument("--max-calls", type=int, default=None, help="fetch: この回数まで呼んだら止める（試すとき用。続きは同じ命令で）")
    p.add_argument("--retry-empty", action="store_true", help="fetch: 「行なし」と覚えた日も、もう一度聞く")
    p.add_argument("--dry-run", action="store_true", help="fetch: 何日分を取るかだけ出す（つながない）")
    args = p.parse_args(argv)

    if args.command == "key":
        key = getpass.getpass("J-Quants の API キー（画面には出ません）: ").strip()
        if not key:
            raise SystemExit("キーが空だった。保存していない")
        print(f"保存した: {J.save_key(key)}（権限 600。このリポジトリの外）")
        return None

    today = pd.Timestamp(args.today) if args.today else pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None)
    if args.command == "status":
        try:
            td = J.read_trading_days(Path(args.trading_days)) if args.trading_days else None
            print("\n".join(J.status_lines(J.fetch_status(Path(args.dir), td))))
        except J.Stop as e:
            raise SystemExit(f"止めた: {e}")
        return Path(args.dir)
    if args.command == "fetch":
        return _fetch(args, getter, sleep, today)
    if args.command == "recheck":
        return _recheck(args)
    if args.command == "days":
        return _days(args)
    if args.command == "added":
        odd = _strangers(args)
        if odd:
            raise SystemExit(f"止めた: {'・'.join(odd)} は、足す検証の" + ("、別のデータの取得には使わない（取る期間とプランは、もとのデータに合わせて、道具が決める）" if args.fetch else
                             "点検と計算には使わない（別のデータの取得の様子なら ./cfd jquants added --fetch --dry-run）"))
        return _added_fetch(args, getter, sleep, today) if args.fetch else _added(args)

    if getter is None:
        getter = _getter()
    client = J.Client(getter, interval=max(J.FREE_INTERVAL, args.interval or 0.0), **({"sleep": sleep} if sleep else {}))
    lock = _lock()                                       # 取得（fetch）が動いている間は、確認（check）も始めない
    try:
        res = J.run_check(client, today)
    except J.Stop as e:
        raise SystemExit(f"止めた: {e}")
    finally:
        lock.unlink(missing_ok=True)
    lines = J.report(res, today)
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    (out / "check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary = {k: v for k, v in res.items() if k not in ("calls",)}
    (out / "check.json").write_text(json.dumps(summary, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
    print("\n".join(lines))
    print(f"\n保存先: {out}/check.md")
    return out


if __name__ == "__main__":
    main()
