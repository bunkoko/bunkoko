"""役割の違う 5 つの AI を動かす（./cfd agents <役割>）。設計と判定の条件は docs/agents.md。

    python scripts/agents.py collect --backfill   # 情報収集（初回。490 社の過去の適時開示と題名の埋め込み。20〜40 分）
    python scripts/agents.py collect              # 情報収集（毎日。直近 5 日分の一覧）
    python scripts/agents.py collect --docs       # ＋本文（PDF を文字にしたもの）と決算の数字（XBRL）。直近 30 日分を 1 秒に 1 件で取る
    python scripts/agents.py collect --xbrl-history --max-docs 40000   # 過去の決算の数字（2016-10〜。1 秒に 1 件なので 6〜7 時間）
    python scripts/agents.py collect --text-history       # 過去の開示の本文（2016-10〜。10 秒に 1 件・1 日に 2,000 件まで。外付けの HDD へ。動かせるのは 1 本だけ）
    python scripts/agents.py collect --text-history-stop  # それを止める（取った分は残る。続きは --text-history で）
    python scripts/agents.py ir                   # IR 評価
    python scripts/agents.py select               # 銘柄選定
    python scripts/agents.py decide               # 判断
    python scripts/agents.py evaluate             # 判断の評価（報告書を作る）
    python scripts/agents.py run [--prices]       # 上を順に（--prices は先に値段も取り直す）
    python scripts/agents.py earnings             # 決算の数字で評価する（10 章の E1〜E3。collect --xbrl-history の後）
    python scripts/agents.py extra [--fetch]      # まだ入れていなかった項目（出来高・割安さ・業種・進捗率）を足して確かめる（11 章の F1〜F4）
    python scripts/agents.py status
    python scripts/agents.py inventory            # 取ってある開示の本文の棚卸し（何が・いつから・どれだけ読めているか。見るだけ。10.6）
    python scripts/agents.py digest [--date 日付] [--each 5]   # 読む一覧: その会社の「ふだん」と違う開示を短い一覧に（値段は使わない。docs/ir_text.md）
    python scripts/agents.py reread [--check]     # 空の本文を、残してある原本の PDF から読み直す（--check は見るだけ。サイトには取りに行かない。10.7）
    python scripts/agents.py reread --all [--check]       # 原本のある本文を全部読み直す（読み方を直した後に。変わったものだけ書き直す）
    python scripts/agents.py reread --refetch [--check]   # 空で、原本も無い本文を消して、次の収集に取り直させる（利用者の決め 2026-11-26）
    python scripts/agents.py check                # 台帳の点検（自動実行が動いたか・抜けた日）と、先のデータの途中経過・止める決まり（12 章）
    python scripts/agents.py orders               # 日本株の予行演習: 今日の注文の一覧を作る（注文は出さない。docs/stocks_live.md）
    python scripts/agents.py orders --setup --equity 300000 [--deadline 13:30] [--real]   # 予行演習の設定（--real は空運転の条件を満たした後だけ）
    python scripts/agents.py orders --fill 7203 買い 3 2850 [--fee 0] [--status 約定] [--at 引け] [--on 日付]   # 約定を書き足す
    python scripts/agents.py orders --report      # 記録上の資産・止める決まり・空運転の進み具合・コスト（c*）の途中経過
    python scripts/agents.py manual               # 今週の手で買う候補（M2 を週 1 回・10 銘柄・1 日遅れにした形。docs/agents.md 13 章）
    python scripts/agents.py manual --test        # その形の過去の検証（M2a・M2b。数分）
    python scripts/agents.py premium [--test]     # 決算発表をまたいで持つ（J7）の先の記録の途中経過（--test は使っていない決算での過去の検証）
    python scripts/agents.py shap [--years 5] [--sample 3000]   # M2 と決算の数字の IR 評価 AI（E2）の SHAP 値・bee swarm の図（見るためだけ。14 章）
    python scripts/agents.py schedule --job collect [--off]   # 毎日 8:00 に collect --docs を動かすよう登録する／外す（Mac の launchd）
    python scripts/agents.py schedule --job run [--off]       # 平日 13:05 に run --prices を動かすよう登録する／外す

それぞれの AI は別のモジュールで、ファイル（data/agents/）だけでやりとりする。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cfdbot import stocks as S  # noqa: E402
from cfdbot.agents import paths  # noqa: E402

MODEL = "qwen3-0.6b"
JST = "Asia/Tokyo"
LABEL = "com.bunkoko.agents"
HISTORY_FROM = "2016-10-01"   # 上場会社情報サービスに残っているのは約 10 年分（2026-10-13 に確かめた: 2016-09 までは無く、2016-10-11 の分はある）
DOCS_DAYS = 30                # 毎朝の収集（collect --docs）がさかのぼる日数。2026-11-27 に 7 → 30（7 日より長く取れなかったときも、自分で取り戻す）
JOBS = {   # 自動実行: 名前 → （launchd の名前、動かすコマンド、時刻、説明）
    "run": (LABEL, ["agents", "run", "--prices"], [{"Weekday": d, "Hour": 13, "Minute": 5} for d in range(1, 6)], "平日 13:05 に ./cfd agents run --prices"),
    "collect": (LABEL + ".collect", ["agents", "collect", "--docs"], {"Hour": 8, "Minute": 0}, "毎日 8:00 に ./cfd agents collect --docs"),
    # 過去の本文の続き（利用者の決め 2026-11-28: 自動に）。毎朝の収集にゆずる時間（〜8:45）の後。動いていれば 2 本目は始まらない。
    # 断られた後の数え・HDD・同時に 1 本、の決まりは、手で始めるときと同じに道具が守る（早めの印 --early は使わない）
    "text_history": (LABEL + ".text_history", ["agents", "collect", "--text-history", "--auto"], {"Hour": 9, "Minute": 0},
                     "毎日 9:00 に ./cfd agents collect --text-history --auto（過去の本文の続き。止まっていれば、続きから）"),
}


# 判定は最初の 1 回（日付・結果・文書の場所）。後の実行は参考（毎日のデータの確かめにも使うので、止めない）
FIRST = {
    "earnings": ("2026-10-13", "E1・E2 まだ判断できない、E3 使えない", "docs/agents.md 10.5"),
    "extra": ("2026-10-13", "F1 まだ判断できない、F2・F3・F4 使えない", "docs/agents.md 11.7"),
    "manual": ("2026-10-20", "M2a・M2b まだ判断できない", "docs/agents.md 13.5"),
}


def first_note(key: str) -> str:
    """報告の頭に出す 1 行: 判定は最初の 1 回で、この実行は参考。"""
    when, verdict, where = FIRST[key]
    return f"**判定は最初の 1 回（{when}: {verdict}。{where}）。この実行は参考（判定を上書きしない・試した数に足さない・条件は変えない）**"


def wide(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


def prices(data: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    if not (data / "jp_close.csv").exists():
        sys.exit("data/stocks が無い。先に ./cfd stocks --fetch を実行する")
    return S.drop_closed_days(wide(data / "jp_open.csv"), wide(data / "jp_close.csv"))


def record_prices(data: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """先の記録（台帳の点検・J7 の先の記録）の値段。消えた銘柄の値段も控えから足す（docs/agents.md 12.7）。"""
    if not (data / "jp_close.csv").exists():
        sys.exit("data/stocks が無い。先に ./cfd stocks --fetch を実行する")
    return S.record_prices(data)


def save_disclosures(df: pd.DataFrame, start: pd.DataFrame, path: Path) -> int:
    """disclosures.csv を書く。一覧（universe_jp.csv）から外れて落ちた開示は、消さずに disclosures_removed.csv に残す
    （先の記録のため。docs/agents.md 12.7）。残した件数を返す。"""
    gone = start[~start["id"].isin(df["id"])]
    added = 0
    if len(gone):
        keep = path.with_name("disclosures_removed.csv")
        old = pd.read_csv(keep, dtype=str, keep_default_na=False) if keep.exists() else gone.iloc[:0].astype(str)
        both = pd.concat([old, gone.astype(str)], ignore_index=True).drop_duplicates("id", keep="first")
        added = len(both) - len(old)
        if added:
            both.to_csv(keep, index=False)
    df.to_csv(path, index=False)
    return added


def record_disclosures(p: dict) -> pd.DataFrame:
    """先の記録に使う開示: disclosures.csv と、一覧から外れて残した分（disclosures_removed.csv）を合わせたもの。"""
    disc = pd.read_csv(p["disclosures"], dtype=str, keep_default_na=False)
    keep = p["disclosures"].with_name("disclosures_removed.csv")
    if keep.exists():
        disc = pd.concat([disc, pd.read_csv(keep, dtype=str, keep_default_na=False)], ignore_index=True).drop_duplicates("id", keep="first")
    return disc


def pct(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}%}" if x is not None and np.isfinite(x) else "–"


def f2(x: float) -> str:
    return f"{x:.2f}" if x is not None and np.isfinite(x) else "–"


# --------------------------------------------------------------------------- 情報収集
TEXT_HISTORY_WHY = {   # 過去の本文の取得が止まった理由（利用者に伝える文）
    "not_external": "本文の置き場所が、外付けの HDD へのリンクになっていない。先に「IR の文章を HDD に移して」（2026-11-20 利用者の決め: 本文は HDD に置く）。何も取っていない",
    "no_text_place": "外付けの HDD がつながっていないか、つながっているのに書けない（上の「本文の置き場所」の行を見る）。直してから、同じコマンドで。何も取っていない",
    "no_space": "HDD の空きが足りない（原本の PDF も残すには、これから取る分で {need_gb:,.0f}GB ほど要る。今の空きは {free:,.0f}GB。{keep}GB は空けておく決まり）。"
                "HDD の空きを作るか、原本を残さないなら --no-pdf（利用者に確かめてから）。取ってある分はそのまま残っている",
    "refused": "サイトに断られた（{why}）。すぐ止めた。取った分はそのまま残っている。この後は、毎日の収集が、断られずに書類を受け取れた日が {need} 日そろうまで、"
               "道具は過去分を取らない（動かしても何も取らない。確かめの 1 件も）。試し直さずに、利用者に伝えて、指令役へ",
    "network": "続けて取れなかった（{why}）。回線かサイトの不調。間をあけながら試したが、だめだった。時間をおいて、まず 1 件だけ試す（--history-max 1）。取れたら同じコマンドで続きから",
    "disk": "取っている間に HDD に書けなくなった（外れた・いっぱいになった）。直して、同じコマンドで続きから",
    "cooling": "{gate}。確かめの 1 件も取らない（毎日の収集を守るため）",
    "too_early": "{gate}。早めに始められるのは、あと 1 日のときだけ（断られたすぐ後に、たたみかけない）。何も取っていない",
    "maintenance": "サイトがメンテナンス中（{why}）。断られたのではない（数えは変わらない）。すぐ止めた。取った分はそのまま残っている。"
                   "終わるまで、何も動かさない: 予定は、東証のお知らせ（https://www.jpx.co.jp/listing/co-search/）に出る。"
                   "終わったころに、まず 1 件だけ試す（--history-max 1）。取れたら同じコマンドで続きから。自動の取得を登録してあれば、次の朝 9:00 に道具が自分で続きを始める",
    "no_pdf_part": "PDF を読む部品が足りない（保護つきの PDF を読むには cryptography が要る。無いと、保護つきの書類の本文が空になる）。"
                   "./cfd update で入れてから、同じコマンドで。何も取っていない",
}


def keep_awake() -> None:
    """長い取得の間、Mac を眠らせない（ふたを閉じると眠る）。caffeinate の無い機械では、そのまま続ける。"""
    import os
    import subprocess

    try:
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    except OSError:
        pass


def cmd_text_history(args) -> None:
    """過去の開示の本文（2016-10〜）を、新しい順にまとめて取る（docs/agents.md 10.1）。取るだけで、判定はしない。

    東証の上場会社情報サービスから、10 秒に 1 件・同時に 1 本・1 日に 2,000 件まで（2026-11-25 にサイトに断られた後の決まり）。
    断られた後は、毎日の収集が 3 日、断られずに書類を受け取れるまで取らない（利用者の決め 2026-11-25）。
    毎朝 8:00 の収集の時間（7:50〜8:45）は休む。止めても、同じコマンドで続きから。
    """
    import signal

    from cfdbot.agents import collector as C

    p = paths(args.root)
    df = C.load_disclosures(p["disclosures"])
    if df.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    ir_root = p["disclosures"].parent
    hold = C.history_hold(ir_root)
    if hold is None:
        sys.exit(f"過去の本文: もう動いている（番号 {C.history_running(ir_root)}）。2 本目は始めない（同じ書類を 2 度取りに行かないように）。"
                 "進み具合は ./cfd agents status、止めるのは ./cfd agents collect --text-history-stop")

    def asked(*_):                                              # 止める合図（--text-history-stop・kill）。きりのよい所で止まる
        raise KeyboardInterrupt

    try:
        old = signal.signal(signal.SIGTERM, asked)
    except ValueError:                                          # 主の糸でないときは、受け取り方を変えられない
        old = None
    try:
        _text_history(args, C, df, ir_root)
    except KeyboardInterrupt:
        print("過去の本文: 頼まれて止めた。取った分はそのまま残っている（進み具合は ./cfd agents status）。続きは、同じコマンドで（取ってあるものは飛ばす）", flush=True)
    finally:
        if old is not None:
            signal.signal(signal.SIGTERM, old)
        C.history_release(hold)


STOP_WAIT = 60                            # 止める合図の後、止まるのを待つ秒数


def cmd_text_history_stop(args) -> None:
    """過去の本文の取得を止める。取った分はそのまま残る。続きは --text-history で（取ってあるものは飛ばす）。"""
    import os
    import signal

    from cfdbot.agents import collector as C

    ir_root = paths(args.root)["disclosures"].parent
    pid = C.history_running(ir_root)
    if pid is None:
        print("過去の本文: 動いていない（止めるものが無い）", flush=True)
        return
    if pid <= 0:
        sys.exit("過去の本文: ⚠ 動いているが、道具の番号が読めない。少し待って、もう一度")
    os.kill(pid, signal.SIGTERM)
    for _ in range(STOP_WAIT * 2):
        if C.history_running(ir_root) is None:
            print("過去の本文: 止めた。取った分はそのまま残っている。続きは、同じ取得のコマンドで（取ってあるものは飛ばす）。"
                  "HDD を外すときは、Finder で取り出してから", flush=True)
            return
        time.sleep(0.5)
    sys.exit(f"過去の本文: ⚠ 止める合図を送ったが、まだ動いている（番号 {pid}）。1 分ほどおいて、もう一度")


def _text_history(args, C, df, ir_root) -> None:
    keep_pdf = not args.no_pdf
    place = C.text_place(ir_root)
    jobs = len(C.history_jobs(df, ir_root, HISTORY_FROM, C.history_until(datetime.now()))) if place["ready"] else 0
    todo = min(jobs, args.history_max) if args.history_max else jobs
    print(f"過去の本文: {HISTORY_FROM[:7]} からの開示のうち、まだ本文の無い {jobs:,} 件" + (f"のうち {todo:,} 件" if todo < jobs else "")
          + f"を、新しい順に {C.HISTORY_INTERVAL:g} 秒に 1 件ずつ取る（東証 上場会社情報サービス。同時に 1 本。"
          f"{C.day_limit_text()}" + (f" ＝ 全部で {-(-todo // C.HISTORY_DAY_MAX):,} 日ほど" if C.HISTORY_DAY_MAX else "。取り終えるまで続ける")
          + "。今の速さと残りの時間は ./cfd agents status。毎朝 7:50〜8:45 は休む）", flush=True)
    print("過去の本文: " + C.text_place_line(place) + ("。原本の PDF も、となりの ir_pdf に残す" if keep_pdf else "。原本の PDF は残さない"), flush=True)
    auto = bool(getattr(args, "auto", False))                    # 自動の取得（毎日 9:00）。早めの印は使わない
    early = bool(getattr(args, "early", False)) and not auto
    gate = C.history_gate(ir_root, datetime.now()) if early else None
    if gate and len(gate["days"]) >= gate["need"] - C.EARLY_SHORT:
        print(f"過去の本文: 利用者の頼みで、数えがそろう前に始める（今 {len(gate['days'])} 日。そろうのは {gate['need']} 日）。"
              "断られたら、すぐ止まって、数えは 0 に戻る（毎日の収集も、しばらくゆっくりになる）", flush=True)
    keep_awake()
    got = C.collect_text_history(df, ir_root, HISTORY_FROM, max_docs=args.history_max or None, keep_pdf=keep_pdf,
                                 interval=C.HISTORY_INTERVAL, log=lambda s: print(s, flush=True), early=early,
                                 patience=C.AUTO_WAIT if auto else 0.0)
    print(f"過去の本文: 取れた +{got['text']:,}、サイトに無い {got['missing']:,}、取れなかった {got['failed']:,}、残り {got['left']:,}", flush=True)
    if got["stopped"] == "day_done":                            # ふつうの止まり方（1 日に取りに行く数を決めてある）
        print(f"過去の本文: 今日の分（1 日に {C.HISTORY_DAY_MAX:,} 件まで）は取り終えた。続きは明日以降に、同じコマンドで", flush=True)
        return
    if got["stopped"]:
        sys.exit("過去の本文: ⚠ " + TEXT_HISTORY_WHY[got["stopped"]].format(need_gb=got.get("need_gb", 0.0), free=got.get("free_gb", 0.0), keep=C.PDF_KEEP_FREE_GB,
                                                                             why=got.get("why") or "理由は分からない", need=C.CLEAN_NEED,
                                                                             gate=C.gate_line(ir_root, datetime.now())
                                                                             or "サイトに断られた後なので、過去分はまだまとめて取らない"))
    print("過去の本文: " + ("終わった" if not got["left"] else "ここまで。続きは同じコマンドで（取れなかったものは、もう一度試す）"), flush=True)
    if auto and not got["left"]:
        print("過去の本文: もう取るものが無い。自動の取得は、外してよい（./cfd agents schedule --job text_history --off。残しておいても害は無い: 毎朝この行が出るだけ）", flush=True)


def cmd_collect(args) -> None:
    from cfdbot.agents import collector as C

    if getattr(args, "text_history_stop", False):
        return cmd_text_history_stop(args)
    if getattr(args, "text_history", False):
        return cmd_text_history(args)
    p = paths(args.root)
    uni = pd.read_csv(Path(args.data) / "universe_jp.csv")
    tickers = set(uni["ticker"])
    df = C.load_disclosures(p["disclosures"])
    start = df.copy()
    p["disclosures"].parent.mkdir(parents=True, exist_ok=True)
    before = len(df)
    if args.backfill:
        done = set(df["ticker"]) if not args.force else set()
        todo = [t for t in uni["ticker"] if t not in done]
        print(f"情報収集: 過去の開示を {len(todo)} 社ぶん取る（やのしん TDnet WEB-API）", flush=True)
        for i, t in enumerate(todo):
            try:
                df = C.merge_disclosures(df, C.fetch_company(t), tickers, prefer_new=True)
            except Exception as e:  # noqa: BLE001
                print(f"  {t}: 取れない（{str(e)[:60]}）", flush=True)
            if (i + 1) % 25 == 0 or i == len(todo) - 1:
                save_disclosures(df, start, p["disclosures"])
                print(f"  {i + 1}/{len(todo)} 社、{len(df):,} 件", flush=True)
            time.sleep(0.5)
    else:
        if args.docs:                                            # 毎朝 8:00 の収集。回線の無いまま空振りすると、その日の 13:05 の E1 の一覧に、前の夕方の数字が入らない（後から足せない）
            from cfdbot import netwait

            while not netwait.wait_for_net(COLLECT_HOST, until=netwait.jst_now().normalize() + COLLECT_WAIT_UNTIL, awake=RUN_AWAKE):
                now = netwait.jst_now()
                if now >= now.normalize() + COLLECT_WAIT_UNTIL:  # 待つ間に眠って次の朝に起きたときは、その日の 12:30 まで待ち直す
                    break
        clock = pd.Timestamp.now(tz=JST).tz_localize(None)
        today = clock.normalize()
        last = C.list_refreshed(p["disclosures"])                # 一覧を最後にそろえた時刻（控え。無ければ、ファイルの時刻）
        days = C.list_days(args.days, last, today)               # 前にそろえてから間があいていたら（Mac を何日も切っていた など）、その間の日の分も取る
        if days > args.days:
            print(f"情報収集: 前に開示の一覧をそろえてから（{last:%m-%d %H:%M}）間があいたので、{days} 日ぶんの一覧を取る", flush=True)
        failed = 0
        for k in range(days):
            try:
                df = C.merge_disclosures(df, C.fetch_day(today - pd.Timedelta(days=k)), tickers, prefer_new=True)
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"  {today - pd.Timedelta(days=k):%Y-%m-%d}: 一覧が取れない（{str(e)[:60]}）", flush=True)
            time.sleep(0.5)
        kept = save_disclosures(df, start, p["disclosures"])
        if days >= 2 and not failed:                             # きのうの分まで全部取れたときだけ「そろえた」と控える（読む一覧が、そろった日を選ぶのに使う）
            C.note_list_refreshed(p["disclosures"], clock)
        elif last is not None and not p["disclosures"].with_name(C.LIST_STAMP).exists():
            C.note_list_refreshed(p["disclosures"], last)        # 控えがまだ無いとき: 今ファイルを書き直したので、前の時刻のほうを控えておく
        if kept:
            print(f"情報収集: 一覧から外れた会社の開示 {kept:,} 件を disclosures_removed.csv に残した（消さない）", flush=True)
    print(f"情報収集: 開示 {len(df):,} 件（+{len(df) - before:,}）、{df['ticker'].nunique()} 社、{df['time'].min()[:10]}〜{df['time'].max()[:16]}", flush=True)
    if not args.no_embed:
        from cfdbot.news_embed import make_embedder

        keys = C.title_keys(df)
        have, _ = C.load_title_vectors(p["titles"])
        if set(keys) - set(have) - {""}:
            added = C.embed_new_titles(keys, p["titles"], make_embedder(MODEL), log=lambda s: print(s, flush=True))
            print(f"情報収集: 題名 {added:,} 種類を新しく埋め込んだ（そろえた後の題名は全部で {keys.nunique():,} 種類）", flush=True)
        else:
            print("情報収集: 新しい題名は無い", flush=True)
    if args.docs or args.xbrl_history:
        ir_root = p["disclosures"].parent
        if args.xbrl_history:
            want = df[(df["xbrl"] != "") & (df["time"] >= HISTORY_FROM)]
            print(f"情報収集: 過去の決算の数字（XBRL）{len(want):,} 件のうち、まだ無いものを {C.INTERVAL:g} 秒に 1 件ずつ取る（最大 {args.max_docs:,} 件）", flush=True)
            got = C.collect_docs(want, ir_root, pdf=False, max_docs=args.max_docs, log=lambda s: print(s, flush=True))
        else:
            since = (pd.Timestamp.now(tz=JST).tz_localize(None) - pd.Timedelta(days=args.docs_days)).strftime("%Y-%m-%d")
            want = df[df["time"] >= since]
            print(f"情報収集: 直近 {args.docs_days} 日の開示 {len(want):,} 件の本文と数字を、{C.INTERVAL:g} 秒に 1 件ずつ取る（東証 上場会社情報サービス）", flush=True)
            place = C.text_place(ir_root)
            if place["link"]:                                   # 外付けのディスクに置いているときは、書けるかを毎回 1 行残す（新しい本文が 0 件の日も）
                print("情報収集: " + C.text_place_line(place) + ("。原本の PDF も、となりの ir_pdf に残す" if place["ready"] else ""), flush=True)
            got = C.collect_docs(want, ir_root, max_docs=args.max_docs, interval=C.INTERVAL, log=lambda s: print(s, flush=True),
                                 wait=600)                      # 過去の本文の取得が動いていたら、頼んで先に通してもらう（10 分まで待つ）
            if got.get("no_text_place") and place["ready"]:     # 取っている間に書けなくなった。今の様子を残す
                print("情報収集: " + C.text_place_line(C.text_place(ir_root)), flush=True)
            if got.get("no_pdf_part"):                          # 空の本文をためないように、本文を休んだ
                print(f"情報収集: ⚠ {C.PDF_PART_HINT}。入れるまで、本文は取らない（数字は取る）", flush=True)
        if got.get("busy"):
            print("情報収集: ほかの書類の取得が動いているので、今回は取らない（次の回に取る）", flush=True)
        else:
            bad = f"、取れなかった {got['failed']}（{got['why']}）" if got.get("failed") else ""
            print(f"情報収集: 本文 +{got['text']}、数字 +{got['xbrl']}、まだ載っていない {got['missing']}{bad}、残り {got['left']}", flush=True)
            if got.get("refused"):
                print(f"情報収集: ⚠ サイトに断られた（{got['why_refused']}。この回で {got['refused']} 回）。待ちながら試したが、今回は途中でやめた（残りは次の回に取る）。"
                      "決算の数字が抜けているおそれがある → 指令役に知らせる", flush=True)
            if got.get("failed"):
                print("情報収集: ⚠ 取れなかった書類がある（「まだ載っていない」とは別。決算の数字が抜けているおそれ。続くようなら指令役に知らせる）", flush=True)
            gate = C.gate_line(ir_root, datetime.now()) if not args.xbrl_history else None
            if gate:                                            # 断られた後: 過去分の取得を始められるまでの数え（毎朝 1 行）
                print("情報収集: " + gate, flush=True)
    if args.docs and not args.xbrl_history and not getattr(args, "no_digest", True):
        digest_after_collect(args)                              # 読む一覧づくりは自動に（利用者の決め 2026-11-28）。本文を取った後に作る


DIGEST_AUTO_DAYS = 7          # 毎朝の自動: いちばん新しい「そろった日」から、さかのぼってこの日数のうち、一覧のまだ無い日を作る
DIGEST_TIMEOUT = 1800         # 毎朝の収集の後に読む一覧を作るときの、時間の切り（秒）。過ぎたら、やめる（収集は済んでいる）


def digest_after_collect(args, run=None) -> None:
    """毎朝の収集の後に、読む一覧を作る。別の道具として動かして、時間を切る: 読む一覧が止まっても・落ちても、毎朝の収集は終わる。"""
    import subprocess

    argv = [sys.executable, str(Path(__file__).resolve()), "digest", "--auto", "--root", str(args.root), "--data", str(args.data)]
    try:
        r = (run or subprocess.run)(argv, capture_output=True, text=True, timeout=DIGEST_TIMEOUT)
    except subprocess.TimeoutExpired:
        print(f"読む一覧: ⚠ {DIGEST_TIMEOUT // 60} 分たっても終わらないので、やめた（収集は済んでいる。次の朝に、もう一度作る）", flush=True)
        return
    except Exception as e:  # noqa: BLE001  読む一覧のために、毎朝の収集を止めない
        print(f"読む一覧: ⚠ 作れなかった（{type(e).__name__}: {str(e)[:120]}）。収集は済んでいる", flush=True)
        return
    for line in (r.stdout or "").splitlines():
        print(line, flush=True)
    if r.returncode != 0:
        last = ((r.stderr or "").strip().splitlines() or [""])[-1]
        print(last if last.startswith("読む一覧") else f"読む一覧: ⚠ 作れなかった（終わりの番号 {r.returncode}。{last[:200]}）。収集は済んでいる", flush=True)


# --------------------------------------------------------------------------- IR 評価
def cmd_ir(args) -> None:
    from cfdbot.agents import collector as C
    from cfdbot.agents import ir_scorer as I

    p = paths(args.root)
    _, close = prices(Path(args.data))
    disc = C.load_disclosures(p["disclosures"])
    titles, vecs = C.load_title_vectors(p["titles"])
    if disc.empty or not len(titles):
        sys.exit("開示か埋め込みが無い。先に ./cfd agents collect --backfill を実行する")
    table, mat = I.daily_ir(disc, C.title_keys(disc), titles, vecs, close.index, list(close.columns))
    print(f"IR 評価: 開示のあった 株 × 日 {len(table):,} 件（{close.index[table['pos'].min()]:%Y-%m}〜）", flush=True)
    score = I.walk_forward(table, mat, I.target_rank(close), close.index, log=lambda s: print(s, flush=True))
    out = pd.DataFrame({"date": close.index[table["pos"].to_numpy()], "ticker": close.columns[table["j"].to_numpy()],
                        "score": score, "n": table["n"].to_numpy(), "titles": table["titles"].to_numpy()})
    out = out[np.isfinite(out["score"])]
    out.to_csv(p["ir_scores"], index=False, float_format="%.6f")
    print(f"IR 評価: 点数 {len(out):,} 件を書いた（{out['date'].min():%Y-%m-%d}〜{out['date'].max():%Y-%m-%d}）", flush=True)


# --------------------------------------------------------------------------- 銘柄選定
def cmd_select(args) -> None:
    from cfdbot.agents import selector

    p = paths(args.root)
    open_, close = prices(Path(args.data))
    sc = selector.scores(open_, close, log=lambda s: print(s, flush=True))
    sc = sc[sc.notna().any(axis=1)]
    p["selector"].parent.mkdir(parents=True, exist_ok=True)
    sc.to_csv(p["selector"], float_format="%.5f")
    print(f"銘柄選定: 点数を書いた（{sc.index[0]:%Y-%m-%d}〜{sc.index[-1]:%Y-%m-%d}、{sc.shape[1]} 銘柄）", flush=True)


# --------------------------------------------------------------------------- 学習の部品の中身（SHAP 値）
def shap_section(say, title: str, per_year: dict, latest: dict | None, labels: dict, pairs, png: str, stored_note: str) -> None:
    """shap.md の 1 つの部品の章（図・入力ごとの表・年ごとの順位・よく似た入力の組）。"""
    from cfdbot.agents import explain as XP

    say(f"## {title}\n")
    if latest is None:
        say("- 学べる年が無かった（データが足りない）\n")
        return
    s = per_year[latest["year"]]
    say(f"- 部品: {latest['year']} 年の点数を付けた部品（{latest['train_end']:%Y-%m-%d} までの {latest['n_train']:,} 行で学んだ。台帳に書く点数と同じ作り方）。"
        f"その年に点数を付けた {latest['rows']:,} 行から {latest['n']:,} 行をくじで選んだ")
    say(f"- 確かめ: SHAP 値を足すと点数に戻る（最大のずれ {latest['err']:.1e}）。{stored_note}")
    say(f"\n![bee swarm]({png})\n")
    say("図の読み方: 点 1 つが 1 行（ある日のある株）。横が SHAP 値（その入力で点数がどれだけ上下したか。右ほど「上がりそう」の側）、"
        "色が入力の値（赤が大きい・青が小さい・灰色は欠け）。上の入力ほど影響が大きい\n")
    say("| 順 | 入力 | 中身 | 影響の大きさ | 割合 | 向き | 欠け |")
    say("|---|---|---|---|---|---|---|")
    for k, r in s.iterrows():
        d = r["direction"]
        arrow = "–" if not np.isfinite(d) else (f"+{d:.2f}（大きいほど上）" if d >= 0.3 else f"{d:.2f}（小さいほど上）" if d <= -0.3 else f"{d:+.2f}（混ざる）")
        say(f"| {k + 1} | `{r['name']}` | {labels.get(r['name'], '')} | {r['mean_abs']:.4f} | {r['share']:.1%} | {arrow} | {r['missing']:.0%} |")
    say("\n- 影響の大きさ = SHAP 値の絶対値の平均（点数は順位で −0.5〜+0.5）。向き = 入力の値と SHAP 値の順位相関"
        "（±0.3 より 0 に近いものは、値の大小だけでは向きが決まらない＝ほかの入力との組み合わせで効く）")
    yt = XP.year_table(per_year)
    if len(yt.columns) > 1:
        say("\n### 年ごとの影響の大きさの順位（1 が一番大きい。毎年同じものを使っているか）\n")
        say("| 入力 | " + " | ".join(str(c) for c in yt.columns) + " |")
        say("|---|" + "---|" * len(yt.columns))
        for name, r in yt.iterrows():
            say(f"| `{name}` | " + " | ".join(str(int(v)) if np.isfinite(v) else "–" for v in r) + " |")
    say("\n### よく似た入力の組（入力どうしの順位相関の絶対値 0.7 以上。影響を分け合うので、組で読む）\n")
    if pairs:
        for a, b, c in pairs[:15]:
            say(f"- `{a}` と `{b}`: {c:+.2f}")
    else:
        say("- 無し")
    say("")


def cmd_shap(args) -> Path:
    """M2（銘柄選定）と決算の数字の IR 評価 AI（E2）の SHAP 値・bee swarm の図（docs/agents.md 14 章。見るためだけ。入力・学び方は変えない）。"""
    try:
        import matplotlib  # noqa: F401
        import shap  # noqa: F401
    except ImportError:
        sys.exit("SHAP の部品が無い。先に ./cfd update（shap と matplotlib を入れる）")
    from cfdbot import stocks_short as H
    from cfdbot.agents import earnings as N
    from cfdbot.agents import explain as XP
    from cfdbot.agents import ir_scorer as I

    p = paths(args.root)
    open_, close = prices(Path(args.data))
    now = pd.Timestamp.now(tz=JST).tz_localize(None)
    out = Path(args.out) / f"{now:%Y%m%d-%H%M}"
    out.mkdir(parents=True, exist_ok=True)
    last = int(close.index[-1].year)
    years = list(range(last - args.years + 1, last + 1))

    # ---- M2（値動きの 24 個）
    print("M2 の部品を年ごとに作り直して SHAP 値を計算する…", flush=True)
    names, x = H.features(open_, close)
    _, y5 = H.targets(open_, close)
    tradable = (close.notna() & H.parts(open_, close)["night"].notna()).to_numpy()          # selector.scores と同じ
    stored = pd.read_csv(p["selector"], index_col=0, parse_dates=True) if p["selector"].exists() else None
    m2_years, m2_latest, m2_pairs = {}, None, []
    for year in years:
        r = XP.m2_year(x, y5, tradable, year)
        if r is None:
            continue
        used = [n for n, u in zip(names, r["use"]) if u]
        d, s = r["rows"]
        k = XP.pick(len(d), args.sample, seed=year)
        xs = x[d[k], s[k]][:, r["use"]].astype(float)
        sv, pred, err = XP.explain(r["model"], xs)
        m2_years[year] = XP.summary(sv, xs, used)
        note = "13:05 の点数（selector_scores.csv）が無いので比べていない"
        if stored is not None:
            st = stored.reindex(index=close.index[d[k]], columns=close.columns).to_numpy()[np.arange(len(k)), s[k]]
            diff, n = XP.stored_diff(pred, st)
            s_last = stored.index[stored.notna().any(axis=1).to_numpy()].max()
            why = ("。**点数のファイルが値段より古い**: その後の 13:05 の自動実行が銘柄選定まで進んでいない日がある（`./cfd agents check` で確かめる）。"
                   "差は、その間の値段の取り直しで学ぶ答えが少し変わったため" if s_last < close.index[-1] else
                   "" if diff < 1e-4 else "。値段と点数が同じ日なのに差が大きい: 学習の部品（scikit-learn など）の版が 13:05 の後に変わったかもしれない")
            note = (f"13:05 の点数（selector_scores.csv。最後の日 {s_last:%Y-%m-%d}、値段は {close.index[-1]:%Y-%m-%d} まで）との差は最大 {diff:.1e}"
                    f"（{n:,} 行で比べた。点数の無い行 {len(k) - n:,}）。1e-5 ほどなら同じ部品{why}" if n else note)
        m2_latest = dict(year=year, train_end=r["train_end"], n_train=r["n_train"], rows=len(d), n=len(k), err=err, note=note,
                         sv=sv, xs=xs, used=used)
        m2_pairs = XP.similar_pairs(xs, used)
        print(f"  M2 {year}: 学習 {r['n_train']:,} 行 → SHAP {len(k):,} 行", flush=True)
    if m2_latest is not None:
        XP.beeswarm(m2_latest["sv"], m2_latest["xs"], m2_latest["used"], out / "shap_m2.png",
                    f"M2 (stock selector), {m2_latest['year']} model: SHAP values of {m2_latest['n']:,} rows")

    # ---- 決算の数字の IR 評価 AI（E2。6 個）
    nb_years, nb_latest, nb_pairs, nb_missing = {}, None, [], None
    if p["ir_numbers"].exists():
        print("決算の数字の部品を年ごとに作り直して SHAP 値を計算する…", flush=True)
        num = pd.read_csv(p["ir_numbers"], parse_dates=["date"])
        pos, j = close.index.get_indexer(num["date"]), close.columns.get_indexer(num["ticker"])
        keep = (pos >= 0) & (j >= 0)
        table = num[keep].assign(pos=pos[keep], j=j[keep]).reset_index(drop=True)
        y = I.target_rank(close)
        for year in years:
            r = XP.numbers_year(table, y, close.index, year)
            if r is None:
                continue
            used = [n for n, u in zip(N.FEATURES, r["use"]) if u]
            rows = r["rows"]
            k = XP.pick(len(rows), args.sample, seed=year)
            xs = table.loc[rows[k], N.FEATURES].to_numpy(dtype=float)[:, r["use"]]
            sv2, pred, err = XP.explain(r["model"], xs)
            nb_years[year] = XP.summary(sv2, xs, used)
            diff, n = XP.stored_diff(pred, table.loc[rows[k], "score"].to_numpy(dtype=float))
            note = (f"`./cfd agents earnings` が書いた点数（ir_numbers.csv。最後の開示の日 {num['date'].max():%Y-%m-%d}）との差は最大 {diff:.1e}"
                    f"（{n:,} 行で比べた）。1e-5 ほどなら同じ部品。大きいのは、earnings を動かした後に値段を取り直して、学ぶ答えが少し変わったとき"
                    "（`./cfd agents earnings` を動かし直すと消える）")
            nb_latest = dict(year=year, train_end=r["train_end"], n_train=r["n_train"], rows=len(rows), n=len(k), err=err, note=note,
                             sv=sv2, xs=xs, used=used)
            nb_pairs = XP.similar_pairs(xs, used)
            print(f"  決算の数字 {year}: 学習 {r['n_train']:,} 行 → SHAP {len(k):,} 行", flush=True)
        if nb_latest is not None:
            XP.beeswarm(nb_latest["sv"], nb_latest["xs"], nb_latest["used"], out / "shap_numbers.png",
                        f"Earnings numbers score, {nb_latest['year']} model: SHAP values of {nb_latest['n']:,} rows")
    else:
        nb_missing = f"`{p['ir_numbers']}` が無い（`./cfd agents earnings` が書く。過去の決算の数字の取得の後に動かす）"

    lines: list[str] = []
    say = lines.append
    say("# 学習の部品の中身（SHAP 値）\n")
    say(f"作成: {now:%Y-%m-%d %H:%M}　決まり: docs/agents.md 14 章（見るためだけ。入力・学び方は変えない。試した数に入れない）。"
        f"値段は {close.index[-1]:%Y-%m-%d} まで、{close.shape[1]:,} 銘柄。1 年あたり {args.sample:,} 行をくじで選んだ\n")
    shap_section(say, "1. M2（銘柄選定。値動きの 24 個。これから 5 日の順位を当てる）", m2_years, m2_latest, XP.M2_LABELS, m2_pairs,
                 "shap_m2.png", m2_latest["note"] if m2_latest else "")
    if nb_missing:
        say("## 2. 決算の数字の IR 評価 AI（E2。6 個）\n")
        say(f"- {nb_missing}\n")
    else:
        shap_section(say, "2. 決算の数字の IR 評価 AI（E2。6 個。開示の後、引けから 5 日の順位を当てる）", nb_years, nb_latest, XP.NUMBER_LABELS,
                     nb_pairs, "shap_numbers.png", nb_latest["note"] if nb_latest else "")
    say("## 3. 読み方・限界\n")
    say("- SHAP 値は「部品が何を使っているか」で、「それで儲かるか」ではない（儲かるかは台帳と docs/agents.md 12 章の判定で見る）")
    say("- 今の一覧の会社だけのデータ（生存者バイアス）で学んだ部品の中身でもある")
    say("- ここを見て入力を足す・外す・学び方を変えることはしない（見てから選ぶと、試した数が増えたのと同じになる）。"
        "気づきは、新しい仮説として事前登録し、時点ごとのデータ（J-Quants）で確かめる")
    say("- 見る前の見当（docs/agents.md 14 章）と比べて、合った・外れたを 14.1 に書く（外れても何も変えない）")
    for name, per in (("shap_m2_summary.csv", m2_years), ("shap_numbers_summary.csv", nb_years)):
        if per:
            pd.concat([t.assign(year=y) for y, t in per.items()], ignore_index=True).to_csv(out / name, index=False)
    path = out / "shap.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n保存先: {path}（図は同じフォルダの shap_m2.png・shap_numbers.png）")
    return path


# --------------------------------------------------------------------------- 判断
def cmd_decide(args) -> None:
    from cfdbot.agents import decider as D
    from cfdbot.agents import evaluator as E

    p = paths(args.root)
    if not (p["selector"].exists() and p["ir_scores"].exists()):
        sys.exit("点数のファイルが無い。先に ./cfd agents select と ./cfd agents ir を実行する")
    sel = wide(p["selector"])
    ir_long = pd.read_csv(p["ir_scores"], parse_dates=["date"])
    ir = D.ir_matrix(ir_long, sel.index, sel.columns)
    bk = D.books(sel, ir)
    table = D.decisions_table(bk, sel, ir, "2016-01-01")
    table.to_csv(p["decisions"], index=False, float_format="%.5f")
    last = sel.index[-1]
    names = pd.read_csv(Path(args.data) / "universe_jp.csv").set_index("ticker")["name"].to_dict()
    today = D.explain(table[(table["date"] == last) & table["book"].isin(["combined", "selector"])],
                      ir_long[ir_long["date"] == last], names)
    now = pd.Timestamp(args.now) if getattr(args, "now", None) else pd.Timestamp.now(tz=JST).tz_localize(None)
    today.insert(0, "decided_at", now.strftime("%Y-%m-%d %H:%M:%S"))
    if now < last + E.CUTOFF:                                    # 今日の値段がもう入っていて、開示の締めはまだ（朝に手で動かした など）
        print(f"判断: {last:%Y-%m-%d} の判断は、まだ台帳に書かない（開示の締めの 13:00 より前。13:05 の自動実行が書く。docs/agents.md 12.2）", flush=True)
        return
    old = pd.read_csv(p["ledger"], dtype=str) if p["ledger"].exists() else pd.DataFrame()
    if len(old) and f"{last:%Y-%m-%d}" in set(old["date"].str[:10]):
        print(f"判断: {last:%Y-%m-%d} の判断は台帳にもうある（書き足さない）", flush=True)
    else:
        today.assign(date=today["date"].dt.strftime("%Y-%m-%d")).to_csv(p["ledger"], mode="a", header=not p["ledger"].exists(), index=False,
                                                                        float_format="%.5f")
        print(f"判断: {last:%Y-%m-%d} の判断 {int((today['book'] == 'combined').sum())} 銘柄を台帳に書き足した", flush=True)
    # 台帳に足す帳（でたらめ・E1。docs/agents.md 12 章）は別のファイルに書く。ledger.csv の書き方・中身は変えない。
    # 失敗しても ledger.csv はもう書いてあるので、理由を 1 行出して続ける
    try:
        write_extra_books(p, last, sel, bk, names, today["decided_at"].iloc[0] if len(today) else None)
    except Exception as e:  # noqa: BLE001
        print(f"判断: でたらめ・E1 の帳は書けなかった（{type(e).__name__}: {str(e)[:120]}）。ledger.csv は書いてある", flush=True)
    n = table.groupby("book")["date"].nunique()
    print(f"判断: 記録 {len(table):,} 行（{table['date'].min():%Y-%m-%d}〜{last:%Y-%m-%d}。" + "、".join(f"{k} {v} 日" for k, v in n.items()) + "）", flush=True)


def write_extra_books(p: dict, last: pd.Timestamp, sel: pd.DataFrame, bk: dict, names: dict, stamp: str | None) -> None:
    """でたらめの帳と E1 の帳を data/agents/ledger_extra.csv に書き足す（同じ日は二度書かない。書いた時刻を入れる）。"""
    from cfdbot.agents import decider as D

    path = p["ledger_extra"]
    old = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame()
    if len(old) and f"{last:%Y-%m-%d}" in set(old["date"].str[:10]):
        print(f"判断: {last:%Y-%m-%d} のでたらめ・E1 の帳はもうある（書き足さない）", flush=True)
        return
    revisions = pd.read_csv(p["revisions"], parse_dates=["date"]) if p["revisions"].exists() else None
    if revisions is None:
        print("判断: E1 の帳は、決算の数字の表（revisions_recent.csv）が無いので書かない（./cfd agents run で作られる）", flush=True)
    extra = D.extra_rows(last, sel.iloc[-1], int(bk["selector"][-1].sum()), revisions, names)
    try:                                   # 手で注文する形の帳（週の最初の営業日だけ。docs/agents.md 13.3）
        from cfdbot.agents import manual as M

        extra = pd.concat([extra, M.manual_rows(last, sel.iloc[-1], sel.index, names)], ignore_index=True)
    except Exception as e:  # noqa: BLE001
        print(f"判断: 手で買う候補の帳は書けなかった（{type(e).__name__}: {str(e)[:120]}）。でたらめ・E1 の帳は書く", flush=True)
    extra.insert(0, "decided_at", stamp or pd.Timestamp.now(tz=JST).tz_localize(None).strftime("%Y-%m-%d %H:%M:%S"))
    extra.assign(date=pd.to_datetime(extra["date"]).dt.strftime("%Y-%m-%d")).to_csv(path, mode="a", header=not path.exists(), index=False,
                                                                                   float_format="%.5f")
    n = extra["book"].value_counts()
    print(f"判断: でたらめの帳 {int(n.get(D.RANDOM_BOOK, 0))}・E1 の帳 {int(n.get(D.E1_BOOK, 0))}・手で買う候補 {int(n.get('m2_manual', 0))} 銘柄を "
          f"{path.name} に書き足した", flush=True)


def read_ledgers(p: dict) -> pd.DataFrame:
    """台帳（ledger.csv）と、足した帳（ledger_extra.csv）を合わせて読む。どちらも無ければ空。"""
    parts = [pd.read_csv(p[k], dtype={"ticker": str}) for k in ("ledger", "ledger_extra") if p[k].exists()]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# --------------------------------------------------------------------------- 判断の評価
def cmd_evaluate(args) -> None:
    from cfdbot.agents import evaluator as E

    p = paths(args.root)
    for k in ("decisions", "ir_scores", "selector", "disclosures"):
        if not p[k].exists():
            sys.exit(f"{p[k]} が無い。先に ./cfd agents run を実行する")
    _, close = prices(Path(args.data))
    cc = E.returns(close)
    dec = pd.read_csv(p["decisions"], parse_dates=["date"])
    ir_long = pd.read_csv(p["ir_scores"], parse_dates=["date"])
    sel_w = wide(p["selector"]).reindex(index=close.index, columns=close.columns).to_numpy(dtype=float)
    ir_w = np.full(sel_w.shape, np.nan)
    t, j = close.index.get_indexer(ir_long["date"]), close.columns.get_indexer(ir_long["ticker"])
    ok = (t >= 0) & (j >= 0)
    ir_w[t[ok], j[ok]] = ir_long["score"].to_numpy()[ok]
    disc = pd.read_csv(p["disclosures"], dtype=str, keep_default_na=False)
    period = np.asarray(close.index >= E.START)
    rng = np.random.default_rng(11)
    n_trials = E.PRIOR_TRIALS + E.NEW_TRIALS
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    # 記録が決まりどおりかの点検
    recorded = {b: E.to_matrix(dec, b, close.index, close.columns) for b in ("selector", "combined", "ir")}
    expected = E.expected_books(sel_w, ir_w)
    audit = {b: int((recorded[b][period] != expected[b][period]).sum()) for b in recorded}
    pnl = {b: E.book_pnl(recorded[b], cc)[period] for b in recorded}

    # A1: IR だけで選ぶ
    print("A1 の偶然との比較…", flush=True)
    ir_m = np.where(np.isfinite(sel_w), ir_w, np.nan)                          # 銘柄選定の点数がある株の IR だけ
    pool = np.isfinite(ir_m)
    k_ir = recorded["ir"].sum(axis=1)
    null1 = np.array([E.book_pnl(E.random_among(pool, k_ir, rng), cc, 0.0)["gross"][period].mean() for _ in range(args.placebo)])
    d1 = pnl["ir"]["d"].resample("ME").sum()
    a1 = E.verdict(d1, float(np.mean(null1 < pnl["ir"]["gross"].mean())), n_trials)
    # A2: 足した点数 − 銘柄選定だけ
    print("A2 の偶然との比較…", flush=True)
    base = pnl["selector"]["gross"].mean()
    null2 = np.empty(args.placebo)
    for i in range(args.placebo):
        fake = E.top_k(sel_w + np.nan_to_num(E.shuffle_rows(ir_m, rng)), E.TOP_SHARE, E.MIN_VALID)
        null2[i] = E.book_pnl(fake, cc, 0.0)["gross"][period].mean() - base
    d2 = (pnl["combined"]["d"] - pnl["selector"]["d"]).resample("ME").sum()
    a2 = E.verdict(d2, float(np.mean(null2 < pnl["combined"]["gross"].mean() - base)), n_trials)
    d1.to_csv(out / "d_A1.csv", header=["d"])
    d2.to_csv(out / "d_A2.csv", header=["d"])

    say("# 5 つの AI（情報収集・IR 評価・銘柄選定・判断・判断の評価）の採点")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　設計と判定の条件: docs/agents.md（結果を見る前に決めたもの）")
    say(f"データ: 日本株 {close.shape[1]} 銘柄（〜{close.index[-1]:%Y-%m-%d}）、適時開示 {len(disc):,} 件（{disc['time'].min()[:10]}〜{disc['time'].max()[:10]}）、"
        f"IR の点数 {len(ir_long):,} 件。コスト: 往復 {pct(E.COST, 2)}。試した数: {E.PRIOR_TRIALS} ＋ {E.NEW_TRIALS} ＝ {n_trials}"
        f"（全期間の t 値の基準 {f2(S.expected_max_z(n_trials))}）")
    say("\n## 1. 判定\n")
    say("| 記号 | 仮説 | 期間 | 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 2025-07 以降 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|---|---|")
    for key, label, v in (("A1", "IR 評価 AI は当たる（開示のあった株の、IR の点数の上位 20% を 5 日持つ − 全銘柄の平均）", a1),
                          ("A2", "判断 AI（値動き＋IR）は、銘柄選定 AI だけより良い", a2)):
        say(f"| {key} | {label} | {v['start']:%Y-%m}〜{v['end']:%Y-%m}（後半 {E.SPLIT[:4]}〜） | {pct(v['mean'] * 12)} | {pct(v['mean1'] * 12)} | "
            f"{pct(v['mean2'] * 12)} | {f2(v['t'])} | {f2(v['t2'])} | {pct(v['placebo'], 0)} | {pct(v['strict_mean'] * 12)} | **{v['verdict']}** |")
    say("\n## 2. それぞれの AI の働き（2016 年から。全銘柄の平均との差、年率）\n")
    say("| 買い方 | 担当 | コストを引く前 | 1 日に入れ替える割合 | コストを引いた後 | 後半（2021〜） | 2025-07 以降 | 持っている割合 |")
    say("|---|---|---|---|---|---|---|---|")
    for b, who in (("selector", "銘柄選定 AI だけ（値動き）"), ("ir", "IR 評価 AI だけ（開示のあった株）"), ("combined", "判断 AI（値動き＋IR）")):
        x = pnl[b]
        say(f"| {b} | {who} | {pct(x['gross'].mean() * 252)} | {pct(x['turnover'].mean(), 1)} | {pct(x['d'].mean() * 252)} | "
            f"{pct(x['d'][x.index >= E.SPLIT].mean() * 252)} | {pct(x['d'][x.index >= E.STRICT_FROM].mean() * 252)} | {pct(x['invested'].mean(), 0)} |")
    same = (recorded["combined"][period] & recorded["selector"][period]).sum() / max(recorded["selector"][period].sum(), 1)
    say("")
    say(f"- 判断 AI が銘柄選定 AI と同じ銘柄を選んだ割合 {pct(same, 0)}（残りが IR で入れ替わった分）。IR だけの買い方は 1 日平均 {k_ir[period].mean():.1f} 銘柄")
    say(f"- 記録の点検（評価 AI が点数のファイルから計算し直したものとの食い違い）: " + "、".join(f"{b} {v} 件" for b, v in audit.items()))
    y = (np.log(close.shift(-E.HOLD) / close).rank(axis=1, pct=True) - 0.5).to_numpy()
    rows = pd.DataFrame({"year": close.index.year[t[ok]], "score": ir_long["score"].to_numpy()[ok], "y": y[t[ok], j[ok]]}).dropna()
    ic = rows.groupby("year").apply(lambda g: g["score"].corr(g["y"]), include_groups=False)
    say("- IR の点数と、実際のその後 5 日の順位の相関（年ごと。0 = 当たっていない）: " + "、".join(f"{yr}: {v:+.3f}" for yr, v in ic.items()))

    say("\n## 3. 参考: 題名の言葉で分けた種類ごとの、その後 5 日の値動き（AI を使わない分け方。判定しない）\n")
    say("引けで買って 5 営業日後の引けまでの「株 − 全銘柄の平均」。コストを引く前（往復 0.10% を超えないと利益にならない）。\n")
    say("| 種類 | 回数 | 平均 | t 値 | 2016〜2020 | 2021〜 |")
    say("|---|---|---|---|---|---|")
    for r in E.keyword_table(disc, cc).itertuples():
        say(f"| {r.kind} | {r.n:,} | {pct(r.mean, 2)} | {f2(r.t)} | {pct(r.mean1, 2)} | {pct(r.mean2, 2)} |")

    say("\n## 4. 台帳（その日の 15:25 より前に書かれた、本当の「先の」判断）\n")
    ledger = pd.read_csv(p["ledger"], dtype={"ticker": str}) if p["ledger"].exists() else pd.DataFrame()
    summ = E.ledger_summary(ledger, cc)
    if summ.empty:
        say("- まだ無い（`./cfd agents run` を営業日の 13:00〜15:25 に動かすと、その日の判断が書き足される）")
    for r in summ.itertuples():
        say(f"- {r.book}: {r.days} 日分（うち 5 日後の値段で採点できた {r.scored_days} 日）。5 日後の「株 − 全銘柄の平均」の平均 {pct(r.mean_excess, 2)}")
    if len(ledger):
        last = ledger[ledger["date"] == ledger["date"].max()]
        with_ir = last[(last["book"] == "combined") & last["ir"].notna()]
        say(f"\n最後の判断（{ledger['date'].max()}、書いた時刻 {last['decided_at'].iloc[0]}）: 判断 AI の買い {int((last['book'] == 'combined').sum())} 銘柄。"
            f"うち開示が点数に入ったもの {len(with_ir)} 銘柄")
        for r in with_ir.sort_values("ir", ascending=False).head(15).itertuples():
            say(f"  - {r.name}（{str(r.ticker).replace('.T', '')}）: {r.reason}")

    say("\n## 5. 読み方・限界\n")
    say("- 判定は 5 つの条件すべて（前半・後半ともプラス、後半だけで t 値 1.65 以上、全期間の t 値が試した数で割り引いた基準以上、偶然より良い割合 95% 以上、2025-07 以降もプラス）")
    say("- 開示は題名だけ（本文は見ていない）。買うのは開示から 2 時間半以上たった後。今の構成銘柄（生存者バイアス）。税金は入れていない")
    say("- 評価 AI は、ほかの AI のプログラムを使わず、記録・点数・値段のファイルだけで計算している")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    pd.DataFrame([dict(a1, key="A1"), dict(a2, key="A2")]).drop(columns=["start", "end"]).to_csv(out / "verdicts.csv", index=False)
    print(f"\n保存先: {out}/report.md")


# --------------------------------------------------------------------------- 決算の数字（docs/agents.md 10 章の E1〜E3）
def cmd_earnings(args) -> None:
    """IR 評価（数字版）→ 判断 → 判断の評価 を順に。それぞれ前の段階が書いたファイルだけを読む。"""
    from cfdbot.agents import collector as C
    from cfdbot.agents import decider as D
    from cfdbot.agents import earnings as N
    from cfdbot.agents import evaluator as E
    from cfdbot.agents import ir_scorer as I

    p = paths(args.root)
    if not p["selector"].exists():
        sys.exit("銘柄選定の点数が無い。先に ./cfd agents select を実行する")
    _, close = prices(Path(args.data))
    # ---- IR 評価（数字版）: 入力と点数を書く
    disc = C.load_disclosures(p["disclosures"])
    feat = N.build(disc, p["disclosures"].parent, log=lambda s: print(s, flush=True))
    if feat.empty:
        sys.exit("決算の数字が無い。先に ./cfd agents collect --xbrl-history を実行する")
    table = N.daily(feat, close.index, list(close.columns))
    score = N.walk_forward(table, I.target_rank(close), close.index, log=lambda s: print(s, flush=True))
    numbers = table.assign(date=close.index[table["pos"].to_numpy()], ticker=close.columns[table["j"].to_numpy()], score=score)
    numbers[["date", "ticker", "score"] + N.FEATURES].to_csv(p["ir_numbers"], index=False, float_format="%.6f")
    print(f"IR 評価（数字）: 開示 {len(feat):,} 回 → 株 × 日 {len(numbers):,} 件（{numbers['date'].min():%Y-%m-%d}〜{numbers['date'].max():%Y-%m-%d}）、"
          f"点数つき {int(np.isfinite(score).sum()):,} 件", flush=True)

    # ---- 判断: 点数のファイルだけを読んで、買いの記録を書く
    sel = wide(p["selector"])
    num = pd.read_csv(p["ir_numbers"], parse_dates=["date"])
    ir = D.ir_matrix(num, sel.index, sel.columns)
    up = D.ir_matrix(num.assign(score=(num["fc_rev"] >= N.UP_REVISION).astype(float)), sel.index, sel.columns)
    bk = D.books(sel, ir)
    bk = {"selector": bk["selector"], "ir_num": bk["ir"], "combined_num": bk["combined"],
          "e1": (up.to_numpy() == 1.0) & sel.notna().to_numpy()}
    first = f"{num['date'].min():%Y-%m-%d}"
    D.decisions_table(bk, sel, ir, first).to_csv(p["decisions_numbers"], index=False, float_format="%.5f")

    # ---- 判断の評価: 記録・点数・値段のファイルだけで採点する
    cc = E.returns(close)
    dec = pd.read_csv(p["decisions_numbers"], parse_dates=["date"])
    sel_w = wide(p["selector"]).reindex(index=close.index, columns=close.columns).to_numpy(dtype=float)
    t, j = close.index.get_indexer(num["date"]), close.columns.get_indexer(num["ticker"])
    ok = (t >= 0) & (j >= 0)
    ir_w, rev_w = np.full(sel_w.shape, np.nan), np.full(sel_w.shape, np.nan)
    ir_w[t[ok], j[ok]] = num["score"].to_numpy()[ok]
    rev_w[t[ok], j[ok]] = num["fc_rev"].to_numpy()[ok]
    has = np.zeros(sel_w.shape, dtype=bool)
    has[t[ok], j[ok]] = True
    eligible = np.isfinite(sel_w)
    rec = {b: E.to_matrix(dec, b, close.index, close.columns) for b in ("selector", "ir_num", "combined_num", "e1")}
    exp = E.expected_books(sel_w, ir_w)
    m0 = np.asarray(close.index >= first)                                          # 記録を書いた期間だけを点検する
    audit = {"selector": int((rec["selector"] != exp["selector"])[m0].sum()), "ir_num": int((rec["ir_num"] != exp["ir"])[m0].sum()),
             "combined_num": int((rec["combined_num"] != exp["combined"])[m0].sum()),
             "e1": int((rec["e1"] != ((rev_w >= N.UP_REVISION) & eligible))[m0].sum())}
    rng = np.random.default_rng(11)
    n_trials = 69
    results = []

    def judge(key: str, label: str, daily: pd.Series, start: str, split: str, null: np.ndarray, real: float) -> None:
        d = daily[daily.index >= start].resample("ME").sum()
        v = S.judge(d, split, n_trials, float(np.mean(null < real)))
        v.update(key=key, label=label, split=split)
        results.append(v)
        print(f"  {key} {v['verdict']}", flush=True)

    periods = {"E1": (first, "2021-01-01"), "E2": ("2019-01-01", "2023-01-01"), "E3": ("2019-01-01", "2023-01-01")}
    pnl = {b: E.book_pnl(rec[b], cc) for b in rec}
    m1 = np.asarray(close.index >= periods["E1"][0])
    null = np.array([E.book_pnl(E.random_among(has & eligible, rec["e1"].sum(axis=1), rng), cc, 0.0)["gross"][m1].mean() for _ in range(args.placebo)])
    judge("E1", "通期の純利益の予想を 5% 以上引き上げた開示の後、5 日持つと全銘柄の平均より上がる", pnl["e1"]["d"], *periods["E1"], null, pnl["e1"]["gross"][m1].mean())
    m2 = np.asarray(close.index >= periods["E2"][0])
    pool = np.isfinite(ir_w) & eligible
    null = np.array([E.book_pnl(E.random_among(pool, rec["ir_num"].sum(axis=1), rng), cc, 0.0)["gross"][m2].mean() for _ in range(args.placebo)])
    judge("E2", "数字で学んだ IR 評価 AI は当たる（開示のあった株の、点数の上位 20% を 5 日持つ）", pnl["ir_num"]["d"], *periods["E2"], null, pnl["ir_num"]["gross"][m2].mean())
    base = pnl["selector"]["gross"][m2].mean()
    ir_m = np.where(eligible, ir_w, np.nan)
    null = np.array([E.book_pnl(E.top_k(sel_w + np.nan_to_num(E.shuffle_rows(ir_m, rng)), E.TOP_SHARE, E.MIN_VALID), cc, 0.0)["gross"][m2].mean() - base
                     for _ in range(args.placebo)])
    judge("E3", "判断 AI（値動き＋数字の IR 点数）は、銘柄選定 AI だけより良い", pnl["combined_num"]["d"] - pnl["selector"]["d"], *periods["E3"],
          null, pnl["combined_num"]["gross"][m2].mean() - base)

    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    say("# 決算の数字で評価する（E1〜E3）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　仮説と判定の条件: docs/agents.md 10 章（結果を見る前に決めたもの）")
    say(first_note("earnings"))
    say(f"データ: 決算短信・予想の修正の XBRL {len(feat):,} 回（{numbers['ticker'].nunique()} 銘柄、{first}〜{numbers['date'].max():%Y-%m-%d}）。"
        f"コスト: 往復 {pct(E.COST, 2)}。試した数: 66 ＋ 3 ＝ {n_trials}（全期間の t 値の基準 {f2(S.expected_max_z(n_trials))}）")
    say("\n## 1. 判定\n")
    say("| 記号 | 仮説 | 期間 | 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|---|")
    for v in results:
        say(f"| {v['key']} | {v['label']} | {v['start']:%Y-%m}〜{v['end']:%Y-%m}（後半 {v['split'][:4]}〜） | {pct(v['mean'] * 12)} | {pct(v['mean1'] * 12)} | "
            f"{pct(v['mean2'] * 12)} | {f2(v['t'])} | {f2(v['t2'])} | {pct(v['placebo'], 0)} | **{v['verdict']}** |")
    say("\n## 2. 細かい数字（全銘柄の平均との差、年率）\n")
    say("| 買い方 | 期間 | コストを引く前 | 1 日に入れ替える割合 | コストを引いた後 | 1 日に買う数 | 持っている割合 |")
    say("|---|---|---|---|---|---|---|")
    for b, label, m in (("e1", "E1: 5% 以上の上方修正", m1), ("ir_num", "E2: 数字の IR 点数の上位 20%", m2), ("combined_num", "E3: 値動き＋数字", m2),
                        ("selector", "銘柄選定 AI だけ", m2)):
        x = pnl[b][m]
        say(f"| {label} | {x.index[0]:%Y-%m}〜 | {pct(x['gross'].mean() * 252)} | {pct(x['turnover'].mean(), 1)} | {pct(x['d'].mean() * 252)} | "
            f"{rec[b][m].sum(axis=1).mean():.1f} | {pct(x['invested'].mean(), 0)} |")
    say("")
    say("- 記録の点検（評価 AI が点数のファイルから計算し直したものとの食い違い）: " + "、".join(f"{b} {v} 件" for b, v in audit.items()))
    y = I.target_rank(close)
    rows = pd.DataFrame({"year": close.index.year[t[ok]], "score": num["score"].to_numpy()[ok], "y": y[t[ok], j[ok]]}).dropna()
    ic = rows.groupby("year").apply(lambda g: g["score"].corr(g["y"]), include_groups=False)
    say("- 数字の IR 点数と、実際のその後 5 日の順位の相関（年ごと）: " + "、".join(f"{yr}: {v:+.3f}" for yr, v in ic.items()))
    say("\n## 3. 参考（判定しない）: 予想の変化のあと 5 日・20 日の「株 − 全銘柄の平均」（コストを引く前）\n")
    ex5, ex20 = E.excess_forward(cc, 5), E.excess_forward(cc, 20)
    say("| 条件 | 回数 | 5 日後の平均 | t 値 | 20 日後の平均 | t 値 |")
    say("|---|---|---|---|---|---|")
    for label, mask in (("通期の純利益の予想を 5% 以上引き上げ", rev_w >= N.UP_REVISION), ("−5%〜+5%（ほぼ据え置き）", np.abs(rev_w) < N.UP_REVISION),
                        ("5% 以上引き下げ", rev_w <= -N.UP_REVISION), ("予想の変化が分からない開示", has & ~np.isfinite(rev_w))):
        mk = mask & eligible
        a, b = ex5[mk], ex20[mk]
        say(f"| {label} | {int(mk.sum()):,} | {pct(np.nanmean(a), 2)} | {f2(S.t_value(a))} | {pct(np.nanmean(b), 2)} | {f2(S.t_value(b))} |")
    kinds = {1: "第 1 四半期", 2: "第 2 四半期", 3: "第 3 四半期", 4: "本決算", 5: "業績予想の修正", 6: "配当予想の修正"}
    say("\n開示の種類ごとの回数: " + "、".join(f"{kinds.get(int(k), k)} {v:,}" for k, v in num["kind"].value_counts().sort_index().items())
        + f"。予想の変化率が計算できたもの {int(num['fc_rev'].notna().sum()):,} 件")
    say("\n## 4. 読み方・限界\n")
    say("- 判定は 4 つの条件すべて（前半・後半ともプラス、後半だけで t 値 1.65 以上、全期間の t 値が試した数で割り引いた基準以上、偶然より良い割合 95% 以上）")
    say("- 数字は 2016-10 からしか残っていない。今の構成銘柄（生存者バイアス）。買うのは開示から 2 時間半以上たった後。税金は入れていない")
    say("- 表 3 は開示ごとに 1 回と数えた平均で、同じ日に重なる開示どうしの関係（同じ日は同じ向きに動きやすい）を考えていないので、t 値は大きめに出る")
    (out / "earnings.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    pd.DataFrame(results).drop(columns=["start", "end"]).to_csv(out / "verdicts_earnings.csv", index=False)
    print(f"\n保存先: {out}/earnings.md")


# --------------------------------------------------------------------------- まだ入れていなかった項目（11 章）
def cmd_extra(args) -> None:
    """入力を作る → 銘柄選定・IR 評価（数字）を入力を足して学び直す → 点数のファイルだけで採点する（F1〜F4）。"""
    from cfdbot import stocks_short as H
    from cfdbot.agents import collector as C
    from cfdbot.agents import earnings as N
    from cfdbot.agents import evaluator as E
    from cfdbot.agents import extra as X
    from cfdbot.agents import ir_scorer as I
    from cfdbot.agents import selector

    def log(text: str) -> None:
        print(text, flush=True)

    p = paths(args.root)
    data = Path(args.data)
    for key, hint in (("selector", "./cfd agents select"), ("ir_numbers", "./cfd agents earnings")):
        if not p[key].exists():
            sys.exit(f"{p[key]} が無い。先に {hint} を実行する")
    open_, close = prices(data)
    tickers = list(close.columns)
    raw_dir = data / "jp_raw"
    if args.fetch:
        for _ in range(3):                                                         # 取れなかった銘柄は、あと 2 回まで試す
            done, failed = X.fetch_raw(tickers, raw_dir, log=log)
            if failed == 0:
                break
    if not raw_dir.exists() or not any(raw_dir.glob("*.csv")):
        sys.exit("出来高のデータが無い。先に ./cfd agents extra --fetch を実行する（1 秒に 1 社で 10 分ほど）")
    rawclose, volume, splits = X.load_raw(raw_dir, close.index, tickers)
    rawclose.to_csv(data / "jp_rawclose.csv", float_format="%.4f")
    volume.to_csv(data / "jp_volume.csv", float_format="%.0f")
    splits.to_csv(data / "jp_splits.csv", index=False)
    have_raw = int(rawclose.notna().any().sum())
    log(f"出来高・終値・分割: {have_raw}/{len(tickers)} 銘柄、分割 {len(splits)} 回")

    # ---- 入力を作る（どれも、その日の 13:30 までに分かる値）
    cc = E.returns(close)
    sector = pd.read_csv(data / "universe_jp.csv").set_index("ticker")["sector"]
    vol_f = X.volume_features(cc, rawclose, volume)
    ind_f = X.industry_features(close, sector)
    disc = C.load_disclosures(p["disclosures"])
    feat = N.build(disc, p["disclosures"].parent, log=log, extra=True, skip_corrections=True)   # 訂正の開示（古い期の数字の出し直し）は使わない
    if feat.empty:
        sys.exit("決算の数字が無い。先に ./cfd agents collect --xbrl-history を実行する")
    have = {q.stem for q in (p["disclosures"].parent / "xbrl").glob("*/*.csv")}                 # 数字を保存してある開示だけで数える
    n_corr = int(N.is_correction(disc[disc["xbrl"].str.replace(".zip", "", regex=False).isin(have)]["title"]).sum())
    fund_f = X.fundamental_panel(feat[["ticker", "time"] + N.STATE + N.STATE_TIMES], I.decision_pos(feat["time"], close.index), rawclose, splits)

    # ---- 銘柄選定: 入力を足した版を学び直して、点数を書く
    for key, extra, first_year, label in (("selector_volume", vol_f, H.FIRST_TEST_YEAR, "出来高を足した版"),
                                          ("selector_fundamental", {**fund_f, **ind_f}, 2019, "割安さ・大きさ・業種を足した版")):
        if args.reuse and p[key].exists():
            continue
        log(f"銘柄選定（{label}）")
        sc = selector.scores_extra(open_, close, extra, first_year=first_year, log=log)
        sc[sc.notna().any(axis=1)].to_csv(p[key], float_format="%.5f")

    # ---- IR 評価（数字）: 入力を 12 個にして学び直して、点数を書く
    cols = N.FEATURES + N.EXTRA
    table = N.daily(feat, close.index, tickers, features=N.FEATURES + N.EXTRA[:3])
    pos, j = table["pos"].to_numpy(), table["j"].to_numpy()
    night = H.parts(open_, close)["night"]
    table["ep_fc"], table["size"] = fund_f["ep_fc"].to_numpy()[pos, j], fund_f["size"].to_numpy()[pos, j]
    table["gap_ex"] = night.sub(night.mean(axis=1), axis=0).to_numpy()[pos, j]
    log("IR 評価（数字・入力 12 個）")
    score = N.walk_forward(table, I.target_rank(close), close.index, log=log, features=cols)
    log("IR 評価（数字・入力 6 個のまま。同じ開示で学び直す）")
    score6 = N.walk_forward(table, I.target_rank(close), close.index, log=log)
    numbers = table.assign(date=close.index[pos], ticker=close.columns[j], score=score, score6=score6)
    numbers[["date", "ticker", "score", "score6"] + cols].to_csv(p["ir_numbers_extra"], index=False, float_format="%.6f")

    # ---- 判断の評価: 点数のファイルと値段だけで採点する
    index = close.index

    def matrix(path: Path) -> np.ndarray:
        return wide(path).reindex(index=index, columns=close.columns).to_numpy(dtype=float)

    def from_rows(d: pd.DataFrame, col: str) -> np.ndarray:
        t, k = index.get_indexer(d["date"]), close.columns.get_indexer(d["ticker"])
        ok = (t >= 0) & (k >= 0)
        w = np.full(close.shape, np.nan)
        w[t[ok], k[ok]] = d[col].to_numpy(dtype=float)[ok]
        return w

    sel_w = matrix(p["selector"])
    eligible = np.isfinite(sel_w)
    num = pd.read_csv(p["ir_numbers_extra"], parse_dates=["date"])
    old = pd.read_csv(p["ir_numbers"], parse_dates=["date"])
    new_ir, old_ir = np.where(eligible, from_rows(num, "score"), np.nan), np.where(eligible, from_rows(num, "score6"), np.nan)
    rec_ir, rec_rev = np.where(eligible, from_rows(old, "score"), np.nan), from_rows(old, "fc_rev")     # E1〜E3 の記録（訂正の開示を含む）
    prog, rev = from_rows(num, "prog_diff"), from_rows(num, "fc_rev")
    rng = np.random.default_rng(11)
    n_trials = 73
    results, detail = [], []

    def judge(key: str, label: str, daily: pd.Series, start: str, split: str, null: np.ndarray, real: float) -> None:
        d = daily[daily.index >= start].resample("ME").sum()
        v = S.judge(d, split, n_trials, float(np.mean(null < real)))
        v.update(key=key, label=label, split=split)
        results.append(v)
        log(f"  {key} {v['verdict']}")

    def counter(start: str, hold: int = E.HOLD):
        """start からだけの表にして数える（偶然との比べ方を速くするため。本物も同じ数え方で比べる）。返すのは（最初の行, 数える関数）。"""
        i0 = int(index.searchsorted(pd.Timestamp(start)))
        part = cc.iloc[i0:]
        return i0, lambda book: float(E.book_pnl(book, part, 0.0, hold)["gross"].mean())

    def note(label: str, book: np.ndarray, pnl: pd.DataFrame, start: str) -> None:
        m = np.asarray(index >= start)
        x = pnl[m]
        detail.append((label, f"{x.index[0]:%Y-%m}〜", x["gross"].mean() * 252, x["turnover"].mean(), x["d"].mean() * 252, book[m].sum(axis=1).mean(), x["invested"].mean()))

    base_book = E.top_k(sel_w, E.TOP_SHARE, E.MIN_VALID)
    pnl_base = E.book_pnl(base_book, cc)
    for key, path_key, label, name, start, split in (
            ("F1", "selector_volume", "銘柄選定 AI に出来高の入力 5 個を足すと良くなる", "出来高を足した版", "2010-01-01", "2018-01-01"),
            ("F2", "selector_fundamental", "銘柄選定 AI に割安さ・大きさ・業種の入力 9 個を足すと良くなる", "割安さ・大きさ・業種を足した版", "2019-01-01", "2023-01-01")):
        new_w = matrix(p[path_key])
        book = E.top_k(new_w, E.TOP_SHARE, E.MIN_VALID)
        pnl_new = E.book_pnl(book, cc)
        i0, gross = counter(start)
        diff, base_gross = (new_w - sel_w)[i0:], gross(base_book[i0:])
        null = np.array([gross(E.top_k(sel_w[i0:] + E.shuffle_rows(diff, rng), E.TOP_SHARE, E.MIN_VALID)) - base_gross for _ in range(args.placebo)])
        judge(key, label, pnl_new["d"] - pnl_base["d"], start, split, null, gross(book[i0:]) - base_gross)
        note(f"{key}: {name}", book, pnl_new, start)
        note(f"{key} の比べる相手: 今の銘柄選定 AI", base_book, pnl_base, start)

    hold3, start3 = 60, "2017-07-01"
    unchanged = np.abs(rev) < N.UP_REVISION                                          # 通期の純利益の予想は据え置き
    f3 = (prog >= N.PROGRESS_UP) & unchanged & eligible
    pool3 = np.isfinite(prog) & eligible
    pnl3 = E.book_pnl(f3, cc, E.COST, hold3)
    i0, gross = counter(start3, hold3)
    null = np.array([gross(E.random_among(pool3[i0:], f3[i0:].sum(axis=1), rng)) for _ in range(args.placebo)])
    judge("F3", "進捗率が前年より 5 ポイント以上高いのに通期の予想を据え置いた株を、60 営業日持つと全銘柄の平均より上がる", pnl3["d"], start3, "2022-01-01",
          null, gross(f3[i0:]))
    note("F3: 進捗率が高い・予想は据え置き（60 日持つ）", f3, pnl3, start3)

    start4 = "2019-01-01"
    book_new, book_old = E.top_k(new_ir, E.IR_TOP, E.IR_MIN), E.top_k(old_ir, E.IR_TOP, E.IR_MIN)
    pnl_new, pnl_old = E.book_pnl(book_new, cc), E.book_pnl(book_old, cc)
    i0, gross = counter(start4)
    null = np.array([gross(E.random_among(np.isfinite(new_ir)[i0:], book_new[i0:].sum(axis=1), rng)) for _ in range(args.placebo)])
    judge("F4", "数字の IR 評価 AI に入力 6 個を足すと良くなる（点数の上位 20% を 5 日持つ）", pnl_new["d"] - pnl_old["d"], start4, "2023-01-01",
          null, gross(book_new[i0:]))
    note("F4: 入力 12 個の版", book_new, pnl_new, start4)
    note("F4 の比べる相手: 入力 6 個の版（同じ開示で学び直し）", book_old, pnl_old, start4)

    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def say(text: str = "") -> None:
        print(text, flush=True)
        lines.append(text)

    say("# まだ入れていなかった項目を足す（F1〜F4）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　仮説と判定の条件: docs/agents.md 11 章（結果を見る前に決めたもの）")
    say(first_note("extra"))
    say(f"データ: 日本株 {len(tickers)} 銘柄（〜{index[-1]:%Y-%m-%d}）。出来高・分割は Yahoo の日足（{have_raw} 銘柄、分割 {len(splits)} 回）、"
        f"決算の数字は XBRL {len(feat):,} 回。コスト: 往復 {pct(E.COST, 2)}。試した数: 69 ＋ 4 ＝ {n_trials}（全期間の t 値の基準 {f2(S.expected_max_z(n_trials))}）")
    say("\n## 1. 判定\n")
    say("| 記号 | 仮説 | 期間 | 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|---|")
    for v in results:
        say(f"| {v['key']} | {v['label']} | {v['start']:%Y-%m}〜{v['end']:%Y-%m}（後半 {v['split'][:4]}〜） | {pct(v['mean'] * 12)} | {pct(v['mean1'] * 12)} | "
            f"{pct(v['mean2'] * 12)} | {f2(v['t'])} | {f2(v['t2'])} | {pct(v['placebo'], 0)} | **{v['verdict']}** |")
    say("\n## 2. 細かい数字（全銘柄の平均との差、年率）\n")
    say("| 買い方 | 期間 | コストを引く前 | 1 日に入れ替える割合 | コストを引いた後 | 1 日に買う数 | 持っている割合 |")
    say("|---|---|---|---|---|---|---|")
    for label, period, g, turn, d, names, invested in detail:
        say(f"| {label} | {period} | {pct(g)} | {pct(turn, 1)} | {pct(d)} | {names:.1f} | {pct(invested, 0)} |")
    y = I.target_rank(close)
    say("")
    for label, w in (("入力 12 個の版", new_ir), ("入力 6 個の版", old_ir)):
        t, k = np.nonzero(np.isfinite(w) & np.isfinite(y))
        rows = pd.DataFrame({"year": index.year[t], "score": w[t, k], "y": y[t, k]})
        ic = rows.groupby("year").apply(lambda g: g["score"].corr(g["y"]), include_groups=False)
        say(f"- {label}の点数と、実際のその後 5 日の順位の相関（年ごと）: " + "、".join(f"{yr}: {v:+.3f}" for yr, v in ic.items()))
    same = old.merge(num, on=["date", "ticker"], how="outer", suffixes=("_old", "_new"), indicator=True)
    both = same[same["_merge"] == "both"]
    say(f"- 訂正の開示 {n_corr:,} 回を除いた。株 × 日の行は {len(num):,} 件（E1〜E3 の記録は {len(old):,} 件）。どちらにもある {len(both):,} 件のうち、"
        f"通期の予想の変化率が違う行 {int((~np.isclose(both['fc_rev_old'], both['fc_rev_new'], equal_nan=True, atol=1e-5)).sum())} 件")

    say("\n## 3. 参考（判定しない）: 入力ごとの「上位 20% − 下位 20%」の、その後の値動きの差（コストを引く前）\n")
    say("数字は、その入力が大きい株のグループと小さい株のグループの、その後 5 日・20 日の値動きの差。重なりを避けるため、5 日おき・20 日おきの日だけで数えた。\n")
    ex = {h: E.excess_forward(cc, h) for h in (5, 20, 60)}
    say("| 入力 | 期間 | 5 日後の差 | t 値 | 20 日後の差 | t 値 |")
    say("|---|---|---|---|---|---|")
    for names, feats, start in ((X.VOLUME, vol_f, "2010-01-01"), (X.FUNDAMENTAL, fund_f, "2017-01-01"), (X.INDUSTRY, ind_f, "2010-01-01")):
        m = np.asarray(index >= start)
        for name in names:
            a, b = X.spread(feats[name], ex[5], m, 5), X.spread(feats[name], ex[20], m, 20)
            say(f"| {X.LABELS[name]} | {start[:4]}〜 | {pct(a[0], 2)} | {f2(a[1])} | {pct(b[0], 2)} | {f2(b[1])} |")

    say("\n## 4. 参考（判定しない）: 進捗率と出来高の急増\n")
    say("| 条件（第 1〜3 四半期の決算短信） | 回数 | 5 日後の平均 | 20 日後の平均 | 60 日後の平均 | t 値（60 日） |")
    say("|---|---|---|---|---|---|")
    m3 = np.asarray(index >= start3)[:, None]
    for label, mask in (("進捗率が前年より 5 ポイント以上高い・予想は据え置き（F3）", f3), ("進捗率の差が ±5 ポイント未満・予想は据え置き", (np.abs(prog) < N.PROGRESS_UP) & unchanged & eligible),
                        ("進捗率が前年より 5 ポイント以上低い・予想は据え置き", (prog <= -N.PROGRESS_UP) & unchanged & eligible),
                        ("進捗率の差が計算できた開示すべて", pool3)):
        mk = mask & m3
        say(f"| {label} | {int(mk.sum()):,} | {pct(np.nanmean(ex[5][mk]), 2)} | {pct(np.nanmean(ex[20][mk]), 2)} | {pct(np.nanmean(ex[60][mk]), 2)} | {f2(S.t_value(ex[60][mk]))} |")
    say("")
    say("| 買い方 | 期間 | コストを引く前（年率） | コストを引いた後（年率） | 1 日に買う数 | 持っている割合 |")
    say("|---|---|---|---|---|---|")
    surge = X.volume_surge(volume).to_numpy() & eligible
    for label, book, hold, start in (("F3 を 5 日持つ形にした場合", f3, 5, start3), ("F3 を 20 日持つ形にした場合", f3, 20, start3),
                                     ("出来高の急増（前日の出来高が 50 日の上位 10%）の後、20 日持つ", surge, 20, "2010-01-01")):
        m = np.asarray(index >= start)
        x = E.book_pnl(book, cc, E.COST, hold)[m]
        say(f"| {label} | {start[:7]}〜 | {pct(x['gross'].mean() * 252)} | {pct(x['d'].mean() * 252)} | {book[m].sum(axis=1).mean():.1f} | {pct(x['invested'].mean(), 0)} |")
    cover = np.isfinite(fund_f["ep_fc"].to_numpy())[np.asarray(index >= "2019-01-01")].mean()
    say(f"\n進捗率の差が計算できた開示 {int(np.isfinite(prog).sum()):,} 回（うち 2017-07 から {int((np.isfinite(prog) & m3).sum()):,} 回）。"
        f"予想益回りが作れた割合（2019 年から、株 × 日）{pct(cover, 0)}")
    say("\n## 5. 参考（判定しない）: 訂正の開示を除くと、10 章の E1・E2 はどう変わるか\n")
    say("10 章の E1〜E3 は、過去の決算短信の「訂正」を新しい開示として数えていた（2026-10-13 の夜、11 章の準備で気づいた）。判定は 10.5 のまま変えない。\n")
    say("| 買い方 | 期間 | 訂正を含む（10.5 の記録と同じ作り） | t 値 | 訂正を除く | t 値 |")
    say("|---|---|---|---|---|---|")
    for label, with_c, without_c, start in (("E1: 通期の純利益の予想を 5% 以上引き上げ → 5 日持つ", (rec_rev >= N.UP_REVISION) & eligible, (rev >= N.UP_REVISION) & eligible, "2016-10-01"),
                                            ("E2: 数字の IR 点数（入力 6 個）の上位 20% → 5 日持つ", E.top_k(rec_ir, E.IR_TOP, E.IR_MIN), book_old, start4)):
        cells = []
        for book in (with_c, without_c):
            d = E.book_pnl(book, cc)["d"]
            d = d[d.index >= start].resample("ME").sum()
            cells += [pct(d.mean() * 12), f2(S.t_value(d.to_numpy()))]
        say(f"| {label} | {start[:7]}〜 | " + " | ".join(cells) + " |")
    say("\n## 6. 読み方・限界\n")
    say("- 判定は 4 つの条件すべて（前半・後半ともプラス、後半だけで t 値 1.65 以上、全期間の t 値が試した数で割り引いた基準以上、偶然より良い割合 95% 以上）")
    say("- F1・F2・F4 の「差」は、入力を足した版から今の版を引いたもの。足した版そのものの成績は 2 章")
    say("- 割安さ・大きさは、決算短信の株数と Yahoo の株式分割の記録から作った。分割の前後で数え方がずれた会社があると、その会社の値は次の決算までまちがう")
    say("- 今の構成銘柄（生存者バイアス）。決算の数字は 2016-10 から。税金は入れていない")
    say("- 3〜5 章は探して集計した表で、開示どうしの重なりも考えていないので、t 値は大きめに出る。ここで良く見えたものは、これからのデータで確かめ直す")
    (out / "extra.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    pd.DataFrame(results).drop(columns=["start", "end"]).to_csv(out / "verdicts_extra.csv", index=False)
    print(f"\n保存先: {out}/extra.md")


# --------------------------------------------------------------------------- まとめて・状態
def run_stamp(what: str) -> None:
    """自動実行の段階の時刻を run.log に残す（./cfd agents check と orders --report が、何分かかったかを読む）。"""
    print(f"[{pd.Timestamp.now(tz=JST).tz_localize(None):%Y-%m-%d %H:%M:%S}] 自動実行: {what}", flush=True)


PRICE_RETRY_UNTIL = pd.Timedelta(hours=15, minutes=5)    # 値段が取れないとき、この時刻（日本時間）までは待つ・取り直す（ふだんは始めから台帳まで 4〜9 分。15:25 までに書くため）
PRICE_RETRY_WAIT = 600                                    # 取り直すまでの秒
PRICE_RETRY_MAX = 13                                      # 13:05 から 10 分おきで、15:05 の回まで
PRICE_HOST = "query2.finance.yahoo.com"
RUN_AWAKE = 900                                           # 始めと、回線がつながったときに、15 分だけ Mac を眠らせない（台帳を書き終わるまで）
COLLECT_HOST = "www2.jpx.co.jp"
COLLECT_WAIT_UNTIL = pd.Timedelta(hours=12, minutes=30)   # 朝の収集が回線を待つのは、この時刻まで（13:05 の回に重ねない）


class LeaveToAutoRun(RuntimeError):
    """この回は何も作らずに終わり、次の自動実行に任せる（前の日の回が、次の日の朝まで動いていた など）。"""


def fetch_prices_patiently(M, tickers: list[str], clock=None, sleep=time.sleep):
    """回線がつながるのを待ってから値段を取る。Yahoo の一時の不調なら、15:05 までは 10 分おきに取り直す。それでもだめなら RuntimeError。

    2026-10-19（Mac が起きた直後で名前が引けない）と 10-20（空き容量の不足とみられる）に、値段の取得が止まって台帳が抜けた。
    11-19・11-26・12-17・12-28 にも、回線がつながらずに抜けたので、2026-12-31 に、20 秒ごとに回線を見て、つながったらすぐ取る形にした
    （docs/agents.md 12.6）。待っても、判断に使う値段（その日の寄りまで）と台帳の決まり（15:25 より前に書いた行だけ数える）は変わらない。
    """
    import shutil

    from cfdbot import netwait
    from cfdbot.agents import evaluator as E

    clock = clock or (lambda: pd.Timestamp.now(tz=JST).tz_localize(None))
    start = clock()
    until = start.normalize() + PRICE_RETRY_UNTIL

    def round_of(t: pd.Timestamp) -> tuple:
        """どの日の回か: 日付と、（平日なら）その日の 13:00 を過ぎたか。"""
        return t.normalize(), t.weekday() < 5 and t - t.normalize() >= E.CUTOFF

    def moved_on() -> bool:
        """待つ間・取る間に Mac が眠って、日が変わったか、平日の 13:00 をまたいだか。平日の 13:00〜15:05 に起きたなら、今日の回として続ける
        （前の回が動いている間に来た 13:05 の合図は、捨てられることがあるため。またぐ前に取った値段は、古い分と混ざるので使わない）。
        ほかの時刻なら止まる: 取った値段は今日の分になり、13:00 の締めより前に、今日の注文の一覧や正式な判断を作ってしまう。"""
        nonlocal start, until
        now = clock()
        changed = round_of(now) != round_of(start)
        what = "動いている間に、" + ("日が変わった" if now.normalize() != start.normalize() else "13:00 を過ぎた") + f"（始めは {start:%m-%d %H:%M}）"
        if before_cutoff(now) or (changed and (now.weekday() >= 5 or not E.CUTOFF <= now - now.normalize() <= PRICE_RETRY_UNTIL)):
            raise LeaveToAutoRun((what if changed else f"まだ 13:00（開示の締め）より前（始めは {start:%m-%d %H:%M}）") + "。判断は、次の自動実行（平日の 13:05）に任せる")
        if changed:
            print(f"[{now:%m-%d %H:%M}] {what}。今日の回として続ける", flush=True)
            start, until = now, now.normalize() + PRICE_RETRY_UNTIL
        return changed

    for k in range(1, PRICE_RETRY_MAX + 1):
        while not netwait.wait_for_net(PRICE_HOST, until=until, awake=RUN_AWAKE, clock=clock, sleep=sleep):
            if not moved_on():                                   # 日が変わっていたら、起きた日の 15:05 まで待ち直す
                raise RuntimeError(f"{until:%H:%M} まで待ったが、回線がつながらなかった（名前が引けない）" if start < until else
                                   f"回線がつながっていない（名前が引けない）。もう {until:%H:%M} を過ぎているので、待たない")
        moved_on()
        try:
            got = M.fetch_daily(tickers, "2000-01-01")
        except Exception as e:  # noqa: BLE001
            moved_on()
            now = clock()
            free = shutil.disk_usage(ROOT).free / 1e9
            msg = f"値段が取れなかった（{k} 回目。{type(e).__name__}: {str(e)[:160]}。空き容量 {free:.1f}GB）"
            if k == PRICE_RETRY_MAX or now + pd.Timedelta(seconds=PRICE_RETRY_WAIT) > until:
                raise RuntimeError(msg) from e
            print(f"{msg}。{PRICE_RETRY_WAIT // 60} 分後にもう一度", flush=True)
            sleep(PRICE_RETRY_WAIT)
        else:
            if not moved_on():                                   # 日か 13:00 をまたいでいたら、使わずに、取り直す
                return got
    raise RuntimeError(f"値段が取れなかった（{PRICE_RETRY_MAX} 回試した）")


def notify_stopped(args, step: str, e: BaseException) -> None:
    """台帳を書く前に自動実行が止まったら、iPhone に知らせる（設定 ~/.bunkoko/notify.json が無ければ送らない）。"""
    from cfdbot.agents import live as L

    why = str(e.code) if isinstance(e, SystemExit) else f"{type(e).__name__}: {e}"
    text = (f"前の回が止まった: {e}" if isinstance(e, LeaveToAutoRun) else
            f"「{step}」で止まった（{why[:200]}）。今日の判断はまだ台帳に無い。"
            "理由を直して（部品が無いなら ./cfd update、回線・空き容量なら直るのを待つ・空ける）、15:10 までに ./cfd agents run --prices を始めれば、今日の分になる"
            "（書き終わるまで 4〜9 分。15:25 より後に書いた日は数えない）")
    try:
        for kind, ok, detail in notify_send(L.LiveFiles(paths(args.root)["root"] / "live"), "株の自動実行が止まった", text):
            print(f"知らせ（{kind}）: {detail}", flush=True)
    except Exception as x:  # noqa: BLE001  知らせの失敗で、止まった理由の表示を隠さない
        print(f"知らせを送れなかった（{type(x).__name__}）", flush=True)


def before_cutoff(now: pd.Timestamp) -> bool:
    """平日の、寄りの少し前から 13:00 まで（今日の値段が出始めていて、開示の締め〈docs/agents.md 12.2〉がまだの時間）か。"""
    from cfdbot.agents import evaluator as E

    return now.weekday() < 5 and pd.Timedelta(hours=8, minutes=30) <= now - now.normalize() < E.CUTOFF


def cmd_run(args) -> None:
    """値段 → 決算の数字の表 → （予行演習）E1 の一覧と今日の注文の一覧・知らせ → 情報収集 → IR → 銘柄選定 → 判断（台帳）→ 評価。

    E1 の一覧に要るのは、決算の数字の表と、銘柄選定の点数の付く株（値段だけで分かる）なので、時間のかかる学び直しの前に作る
    （docs/stocks_live.md 4.2）。台帳（ledger.csv・ledger_extra.csv）の中身と書く順番・時刻の決まりは変えない。
    予行演習の部分が失敗しても、台帳は書く。台帳を書く前に止まったら、iPhone に知らせる。
    """
    now = pd.Timestamp(args.now) if getattr(args, "now", None) else pd.Timestamp.now(tz=JST).tz_localize(None)
    if args.prices and before_cutoff(now):
        sys.exit("平日の 13:00 より前は、値段を取り直して動かさない（今日の正式な判断が、開示の締めより前に台帳へ入ってしまう。docs/agents.md 12.2）。"
                 "13:05 の自動実行に任せるか、13:00 を過ぎてから動かす")
    run_stamp("始め")
    step = "値段"
    try:
        if args.prices:
            sys.path.insert(0, str(ROOT / "scripts"))
            import stocks_study as M

            data = Path(args.data)
            uni = pd.read_csv(data / "universe_jp.csv")
            print("値段を取り直す（日本株）…", flush=True)
            o, c, dv = fetch_prices_patiently(M, uni["ticker"].tolist())
            o.to_csv(data / "jp_open.csv", float_format="%.6g")
            c.to_csv(data / "jp_close.csv", float_format="%.6g")
            dv.to_csv(data / "jp_div.csv", index=False)
            try:
                S.archive_prices(data, o, c)
            except Exception as e:  # noqa: BLE001  控えが書けなくても（空き容量など）、台帳は書く
                print(f"値段の控え（data/stocks/archive）を書けなかった（{type(e).__name__}: {str(e)[:120]}）", flush=True)
            run_stamp("値段")
        step = "決算の数字の表"
        cmd_numbers(args)
        run_stamp("決算の数字の表")
        try:
            if live_early(args):
                run_stamp("E1 の一覧と注文の一覧")
        except Exception as e:  # noqa: BLE001
            print(f"予行演習: 先に作る一覧は作れなかった（{type(e).__name__}: {str(e)[:120]}）。判断の後にもう一度作る", flush=True)
        for name, f in (("情報収集", cmd_collect), ("IR 評価", cmd_ir), ("銘柄選定", cmd_select), ("判断（台帳）", cmd_decide)):
            step = name
            f(args)
            run_stamp(name)
    except (Exception, SystemExit) as e:                     # sys.exit で止まる道（部品が無い など）も知らせる
        if not (isinstance(e, SystemExit) and e.code in (None, 0)):
            notify_stopped(args, step, e)
        raise
    try:
        live_after_decide(args)
    except Exception as e:  # noqa: BLE001
        print(f"予行演習: 判断の後の確かめができなかった（{type(e).__name__}: {str(e)[:120]}）。台帳は書いてある", flush=True)
    cmd_evaluate(args)
    run_stamp("終わり")


def live_early(args) -> bool:
    """予行演習の設定があれば、E1 の一覧を先に作り（decider.e1_preview）、今日の注文の一覧を書いて iPhone に知らせる。作ったら True。"""
    from cfdbot.agents import decider as D
    from cfdbot.agents import live as L

    p = paths(args.root)
    files = L.LiveFiles(p["root"] / "live")
    cfg = files.config()
    if cfg is None:
        print("予行演習: 設定が無いので、注文の一覧は作らない", flush=True)
        return False
    if not p["revisions"].exists():
        print("予行演習: 決算の数字の表が無いので、先に作る一覧は作らない（判断の後に台帳から作る）", flush=True)
        return False
    open_, close = prices(Path(args.data))
    now = pd.Timestamp.now(tz=JST).tz_localize(None) if not getattr(args, "now", None) else pd.Timestamp(args.now)
    rev = pd.read_csv(p["revisions"], parse_dates=["date"])
    names = pd.read_csv(Path(args.data) / "universe_jp.csv").set_index("ticker")["name"].to_dict()
    day, e1 = D.e1_preview(open_, close, rev, names)
    if day is None or day != now.normalize():
        print(f"予行演習: 今日の値段がまだ無い（最後の日 {day:%Y-%m-%d}）ので、先に作る一覧は作らない" if day is not None else
              "予行演習: 値段が無いので、先に作る一覧は作らない", flush=True)
        return False
    cal = L.calendar(close.index, now.normalize())
    r = orders_today(p, files, cfg, close, cal, now, e1_override=e1, decided_override=f"{now:%Y-%m-%d %H:%M:%S}",
                     source="先に作った E1 の一覧", say=lambda s: print(s, flush=True), data=Path(args.data))
    if r["written"] or r["stop_placed"]:
        send_notice(files, cfg, r["rows"], now, stop_placed=r["stop_placed"])
    return True


def live_after_decide(args) -> None:
    """判断（台帳）の後: 今日の一覧がまだ無ければ台帳から作って知らせる。先に作った一覧があれば、台帳の E1 の帳と同じかを確かめる。"""
    from cfdbot.agents import live as L

    p = paths(args.root)
    files = L.LiveFiles(p["root"] / "live")
    cfg = files.config()
    if cfg is None:
        return
    _, close = prices(Path(args.data))
    now = pd.Timestamp.now(tz=JST).tz_localize(None) if not getattr(args, "now", None) else pd.Timestamp(args.now)
    today = now.normalize()
    plan = files.plan()
    mode = cfg.get("mode", "dry")
    done = plan[(plan["mode"] == mode) & (plan["date"] == today)] if len(plan) else plan
    if not len(done):
        cal = L.calendar(close.index, today)
        r = orders_today(p, files, cfg, close, cal, now, say=lambda s: print(s, flush=True), data=Path(args.data))
        if r["written"] or r["stop_placed"]:
            send_notice(files, cfg, r["rows"], now, stop_placed=r["stop_placed"])
        return
    diff = e1_mismatch(p, done, today)
    if diff:
        print(f"予行演習: 先に作った E1 の一覧と、台帳の E1 の帳が違う（{diff}）。チームに戻す（docs/stocks_live.md 4.2）", flush=True)
        title = f"株の予行演習（確かめ）{now:%m/%d}"
        notify_send(files, title, f"先に知らせた一覧と、後で書いた台帳の E1 が違いました（{diff}）。注文はそのままでよい。Claude に「予行演習の様子は？」と聞いてください")
    else:
        print("予行演習: 先に作った E1 の一覧は、台帳の E1 の帳と同じ", flush=True)


def e1_mismatch(p: dict, day_plan: pd.DataFrame, day: pd.Timestamp) -> str:
    """その日の一覧の E1 の株（買い・買わない・延長の行）と、台帳の E1 の帳の株の違い（同じなら空）。一覧が台帳から作られていれば空。"""
    from cfdbot.agents import live as L

    if "source" not in day_plan or not (day_plan["source"] == "先に作った E1 の一覧").any() or not p["ledger_extra"].exists():
        return ""
    ex = pd.read_csv(p["ledger_extra"], dtype={"ticker": str})
    ex = ex[(pd.to_datetime(ex["date"].astype(str).str[:10]) == day)]
    if not len(ex):
        return ""
    a = set(day_plan.loc[day_plan["side"].isin(L.E1_SIDES), "ticker"].astype(str))
    b = set(ex.loc[ex["book"] == "e1", "ticker"].astype(str))
    if a == b:
        return ""
    return "、".join(x for x in (("一覧だけ: " + " ".join(sorted(a - b))) if a - b else "",
                                ("台帳だけ: " + " ".join(sorted(b - a))) if b - a else "") if x)


def run_timeline(log: Path) -> list[tuple[str, pd.Timestamp]]:
    """run.log の最後の自動実行の、段階ごとの時刻（run_stamp の行）。無ければ空。"""
    import re

    if not log.exists():
        return []
    pat = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] 自動実行: (.+)$")
    steps: list[tuple[str, pd.Timestamp]] = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pat.match(line.strip())
        if not m:
            continue
        if m.group(2) == "始め":
            steps = []
        steps.append((m.group(2), pd.Timestamp(m.group(1))))
    return steps


def timeline_text(steps: list[tuple[str, pd.Timestamp]]) -> str:
    if not steps:
        return "時刻の記録がまだ無い（2026-10-15 より後の自動実行から run.log に残る）"
    t0 = steps[0][1]
    parts = [f"{t0:%m-%d %H:%M:%S} に始め"] + [f"{name} {(t - t0).total_seconds() / 60:.1f} 分（{t:%H:%M}）" for name, t in steps[1:]]
    return "、".join(parts)


def cmd_numbers(args) -> None:
    """E1 の帳（docs/agents.md 12 章）のために、直近の決算の数字から予想の変化率の表を書く。失敗しても M2 の帳は書けるよう、止めない。"""
    from cfdbot.agents import collector as C
    from cfdbot.agents import earnings as N

    p = paths(args.root)
    try:
        _, close = prices(Path(args.data))
        disc = C.load_disclosures(p["disclosures"])
        rev = N.recent_revisions(disc, p["disclosures"].parent, close.index, list(close.columns), log=lambda s: None)
        rev.to_csv(p["revisions"], index=False, float_format="%.6f")
        today = rev[rev["date"] == close.index[-1]] if len(rev) else rev
        up = int((today["fc_rev"] >= N.UP_REVISION).sum()) if len(today) else 0
        print(f"決算の数字: 直近 {N.RECENT_DAYS} 日の開示から {len(rev):,} 行。{close.index[-1]:%Y-%m-%d} の判断に使える開示 {len(today)} 社"
              f"（予想を 5% 以上引き上げ {up} 社）", flush=True)
    except Exception as e:  # noqa: BLE001
        p["revisions"].unlink(missing_ok=True)                                     # 古い表を使わない（判断は「表が無い」と書く）
        print(f"決算の数字: 表を作れなかった（{str(e)[:120]}）。今日の E1 の帳は書かない", flush=True)


# --------------------------------------------------------------------------- M2 を手で注文する形（docs/agents.md 13 章）
def cmd_manual(args) -> None:
    """今週の手で買う候補（既定）か、13.2 の過去の検証（--test）。"""
    if args.test:
        manual_test(args)
    else:
        manual_show(args)


def manual_show(args) -> None:
    from cfdbot.agents import manual as M

    p = paths(args.root)
    ex = pd.read_csv(p["ledger_extra"], dtype={"ticker": str}) if p["ledger_extra"].exists() else pd.DataFrame()
    w = M.this_week(ex)
    print("# 今週の手で買う候補（M2 を週 1 回・10 銘柄・1 日遅れにした形。docs/agents.md 13 章）")
    print("")
    if w["date"] is None:
        print(f"- まだ無い（週の最初の営業日の 13:05 の自動実行が {p['ledger_extra'].name} に帳 {M.BOOK} を書く）")
        return
    now = pd.Timestamp(args.now) if args.now else pd.Timestamp.now(tz=JST).tz_localize(None)
    this_monday = (now.normalize() - pd.Timedelta(days=now.weekday()))
    if w["date"] < this_monday:
        print(f"- ⚠ 今週の分がまだ無い（最新は {w['date']:%Y-%m-%d} の週）。週の最初の営業日の 13:05 の後にもう一度。"
              "動かなかったなら ./cfd agents check で自動実行の様子を見る")
    print(f"- 決めた日: {w['date']:%Y-%m-%d}（{w['decided_at']} に記録）。**買うのは次の営業日**。SBI の S 株なら 10:30〜13:50 に成行で出すと"
          "その日の引けの値段（14:00 より後だと翌朝の寄りになり、検証した形とずれる）")
    print("- 等分に買う（たとえば 10 万円なら 1 銘柄 1 万円ぶんの株数）。次の週の買いの日に入れ替える")
    print("")
    print("| 順位 | 銘柄 | 番号 | 点数 | 前の週から |")
    print("|---|---|---|---|---|")
    rows = w["rows"].sort_values("selector", ascending=False)
    for i, r in enumerate(rows.itertuples(), 1):
        mark = "持ち続ける" if str(r.ticker) in w["keep"] else ("新しく買う" if w["prev_date"] is not None else "買う")
        print(f"| {i} | {r.name} | {str(r.ticker).replace('.T', '')} | {float(r.selector):+.3f} | {mark} |")
    if w["prev_date"] is not None:
        print("")
        sells = "、".join(f"{w['names'].get(t, t)}（{t.replace('.T', '')}）" for t in w["sell"]) or "なし"
        print(f"- 売る（{w['prev_date']:%Y-%m-%d} の週にあって今週に無い）: {sells}")
    print("")
    print("- M2 は「まだ判断できない」。13.2 の M2b が「使えそう」になるまでは、検証中のルールが選んだ銘柄で、勧めではない。"
          "買うなら余剰資金の中で、金額の上限を先に決める")


def manual_test(args) -> None:
    from cfdbot.agents import manual as M

    p = paths(args.root)
    if not p["selector"].exists():
        sys.exit(f"{p['selector']} が無い。先に ./cfd agents select（または run）を実行する")
    open_, close = prices(Path(args.data))
    score = wide(p["selector"])
    print("M2a・M2b を計算する（偶然との比べ 300 回ずつ。数分）…", flush=True)
    r = M.evaluate(score, open_, close, placebo=args.placebo)
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    a0, a1 = r["period"]
    say("# M2 を手で注文する形の過去の検証（M2a・M2b）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　判定の条件: docs/agents.md 13.2（結果を見る前に決めたもの）")
    say(first_note("manual"))
    say(f"データ: 日本株 {close.shape[1]} 銘柄、M2 の点数（{p['selector'].name}）、{a0:%Y-%m}〜{a1:%Y-%m}（後半 {M.SPLIT[:4]}〜）。"
        f"コスト 往復 {pct(M.COST, 2)}。差 = 持っている株 − 全銘柄の平均 − 入れ替えた割合 × コスト")
    say("")
    say("## 1. 判定")
    say("")
    say("| 記号 | 形 | 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 基準 | 偶然より良い割合 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|---|")
    for key, label in (("M2a", "1 日遅れの 5 日保有（上位 10%）"), ("M2b", "週 1 回・10 銘柄・1 日遅れ")):
        v = r[key]
        say(f"| {key} | {label} | {pct(v['mean'] * 12)} | {pct(v['mean1'] * 12)} | {pct(v['mean2'] * 12)} | {f2(v['t'])} | {f2(v['t2'])} | "
            f"{f2(v['threshold'])} | {pct(v['placebo'], 0)} | **{v['verdict']}** |")
    say("")
    for key in ("M2a", "M2b"):
        v = r[key]
        say(f"- {key}: コストを引く前 年 {pct(v['gross_ann'])}、1 日に入れ替える割合 {pct(v['turnover'], 1)}、コストを引いた後 年 {pct(v['net_ann'])}。"
            f"そのまま持った成績（市場の値動きを含む）: 年 {pct(v['total']['ann'])}・シャープ {f2(v['total']['sharpe'])}・最大の下げ {pct(v['total']['mdd'])}"
            f"（全銘柄を持ち続けた場合: 年 {pct(v['hold']['ann'])}・{f2(v['hold']['sharpe'])}・{pct(v['hold']['mdd'])}）")
        yr = v["by_year"]
        say("  - 年ごとの d: " + "、".join(f"{y}: {x:+.1%}" for y, x in yr.items()) + f"（マイナスの年 {int((yr < 0).sum())}/{len(yr)}）")
    say("")
    say("## 2. 参考（判定しない）: 遅れと形でどれだけ変わるか")
    say("")
    say("| 形 | コストを引く前（年率） | コストを引いた後 | 後半（2018〜） | 1 日に入れ替える割合 |")
    say("|---|---|---|---|---|")
    for name, x in r["ref"].items():
        say(f"| {name} | {pct(x['gross_ann'])} | {pct(x['net_ann'])} | {pct(x['net_late'])} | {pct(x['turnover'], 1)} |")
    say("")
    say("## 3. 読み方・限界（docs/agents.md 13.4）")
    say("")
    say("- 今の TOPIX500 の銘柄だけ（生存者バイアス）。下がった株を買う側に寄る M2 では、過去の成績が良く出やすい")
    say("- 10 銘柄は少なく、1 社の出来事で大きく動く。税金は入れていない。S 株の受付の時刻・受注停止で出せない週がある")
    say(f"- 試した数: M2a {M.TRIALS['M2a']}・M2b {M.TRIALS['M2b']}（81 ＋ 1C・案 2 ＋ C3 ＋ この 2 つ）")
    say("- 先の記録（帳 m2_manual）の判定の条件は、この結果を見た後・先の記録を採点する前に docs/agents.md 13.5 に書く（M2b が「使えない」なら判定しない）")
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    (out / "manual.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("")
    print(f"保存先: {out / 'manual.md'}")


# --------------------------------------------------------------------------- 向こう N 日で上がる確率の順位（docs/chance.md）
def spct(x: float, digits: int = 1) -> str:
    return f"{x:+.{digits}%}" if x is not None and np.isfinite(x) else "–"


def pts(x: float) -> str:
    """割合の差（ポイント）。"""
    return f"{x * 100:+.1f} ポイント" if x is not None and np.isfinite(x) else "–"


def stock_names(data: Path) -> dict[str, str]:
    f = data / "universe_jp.csv"
    return pd.read_csv(f).set_index("ticker")["name"].to_dict() if f.exists() else {}


def rank_past(C, r: dict) -> dict:
    """過去の当たり具合（帯ごとの表・ブライアスコア・読んでよいか・毎日の上位 10）。"""
    h = C.halves(r["prob"].index)
    cal = {k: C.calibration(r["prob"], r["up"], r["ret"], m) for k, m in h.items()}
    scores = {k: C.brier(r["prob"], r["up"], r["info"], m) for k, m in h.items()}
    ok, why = C.readable(cal, scores)
    return {"cal": cal, "scores": scores, "readable": ok, "why": why, "hits": C.hit_rates(r["prob"], r["up"], r["tradable"])}


def rank_past_text(say, C, past: dict, days: int) -> None:
    cal = past["cal"]
    say("### 確率の帯ごと（答えの分かる行。2010〜。どの年も、その年より前だけで学んだ部品の数字）")
    say("")
    say(f"| AI の確率 | 行の割合 | AI の確率の平均 | 実際に上がった割合 | 前半（〜2017） | 後半（2018〜） | {days} 日の値動きの平均 |")
    say("|---|---|---|---|---|---|---|")
    for i, label in enumerate(C.BIN_LABELS):
        a, b1, b2 = cal["全期間"].loc[i], cal["前半"].loc[i], cal["後半"].loc[i]
        if a["rows"] == 0:
            continue
        say(f"| {label} | {pct(a['share'])}（{int(a['rows']):,} 行） | {pct(a['prob'])} | **{pct(a['up'])}** | {pct(b1['up'])} | {pct(b2['up'])} | "
            f"{spct(a['ret'], 2)} |")
    say("")
    s = past["scores"]
    say("- ブライアスコア（確率と答えの差の 2 乗の平均。小さいほど良い）: " + "、".join(
        f"{k} AI {s[k][0]:.4f}・学習の期間に上がった割合を言うだけ {s[k][1]:.4f}" for k in ("前半", "後半")))
    if past["readable"]:
        say("- **確率は「そのまま読んでよい」の線（docs/chance.md 4 章）を満たした**（前半・後半とも、行の 1% 以上の帯で差 3 ポイント以内、"
            "ブライアスコアも小さい）")
    else:
        say("- **確率は目安。「実際に上がった割合」の列を読む**（docs/chance.md 4 章の線を満たさない: " + "／".join(past["why"][:6])
            + (" ほか" if len(past["why"]) > 6 else "") + "）")
    say("")
    hits = past["hits"]
    say(f"### 毎日の上位 {C.TOP} 銘柄が {days} 日で上がった割合（全銘柄との比べ）")
    say("")
    say(f"| 年 | 上位 {C.TOP} | 全銘柄 | 差 |")
    say("|---|---|---|---|")
    if len(hits):
        by = hits.groupby(hits.index.year).mean()
        for y, row in by.iterrows():
            say(f"| {y} | {pct(row['top'])} | {pct(row['all'])} | {pts(row['top'] - row['all'])} |")
        a = hits.mean()
        say(f"| **全期間** | **{pct(a['top'])}** | **{pct(a['all'])}** | **{pts(a['top'] - a['all'])}** |")
    say("")


def cmd_rank(args) -> Path:
    """向こう N 営業日で上がる確率の順位（既定）か、RK5・RK20 の判定（--test）。"""
    from cfdbot.agents import chance as C
    from cfdbot.agents import live as L

    if args.test:
        return rank_test(args)
    days = int(args.days)
    if not 1 <= days <= C.MAX_DAYS:
        sys.exit(f"--days は 1〜{C.MAX_DAYS} 営業日")
    data = Path(args.data)
    open_, close = prices(data)
    names = stock_names(data)
    print(f"向こう {days} 営業日で上がる確率を計算する（2010 年から毎年学び直す。5〜10 分）…", flush=True)
    r = C.probabilities(open_, close, days, log=lambda s: print(s, flush=True))
    day = C.latest_day(r["prob"])
    if day is None:
        sys.exit("確率を付けられる日が無い（値段が 2010 年より前から要る）")
    past = rank_past(C, r)
    table = C.ranking(r["prob"], day, past["cal"]["全期間"], names)
    cal_days = L.calendar(close.index, day)
    buy, sell = L.bday_add(cal_days, day, C.DELAY), L.bday_add(cal_days, day, C.DELAY + days)
    info = r["info"].get(day.year, {})
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    say(f"# 向こう {days} 営業日で上がる確率の順位（docs/chance.md）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　データ: 日本株 {close.shape[1]} 銘柄、{close.index[0]:%Y-%m-%d}〜{close.index[-1]:%Y-%m-%d}")
    say("")
    say(f"- 決めた日: **{day:%Y-%m-%d}**（この日の 13:30 までの値動きで計算）。**次の営業日（{buy:%m-%d} ごろ）の引けで買い、{days} 営業日後"
        f"（{sell:%m-%d} ごろ）の引けで売ったとき、値段が上がっている確率**（日付は祝日を数えない目安）")
    if info:
        say(f"- 今年の部品: {info['train_end']:%Y-%m-%d} までの {info['n_train']:,} 行で学んだ（今年の答えは見ていない）")
    allp = table["prob"]
    base = past["cal"]["全期間"]
    base_up = float((base["up"] * base["rows"]).sum() / max(base["rows"].sum(), 1))
    say(f"- 全銘柄の平均 {pct(allp.mean())}。50% を超える銘柄 {int((allp > 0.5).sum())}/{len(allp)}。"
        f"2010 年から {days} 日で上がった割合（全銘柄・全部の日）は {pct(base_up)}")
    if days in C.JUDGED and days in C.RESULT:
        key, (verdict, when, nums) = C.JUDGED[days][0], C.RESULT[days]
        say(f"- **判定: {key} は「{verdict}」**（{when} に 1 回だけ計算した。docs/chance.md 8 章）。この表の上位 10 を買って {days} 日持つ形は、"
            f"過去に全銘柄の平均に勝てなかった（{nums}）")
    elif days in C.JUDGED:
        key, trials = C.JUDGED[days]
        say(f"- 判定: {key}（docs/chance.md 3 章。`./cfd agents rank --test` で 1 回だけ計算し、8 章に記録する。試した数 {trials}）")
    else:
        say(f"- この日数（{days} 日）は判定しない参考の表（判定するのは 5 日と 20 日だけ。docs/chance.md 2 章）")
        if C.RESULT:
            say("- 判定した 5 日・20 日は、どちらも「" + "・".join(sorted({v[0] for v in C.RESULT.values()})) + "」（docs/chance.md 8 章）")
    say("- " + ("確率はそのまま読んでよい（2 章）" if past["readable"] else "確率は目安。横の「過去に同じ帯で実際に上がった割合」を読む（2 章）"))
    say("")
    say(f"## 1. 上がる確率の上位 {min(args.top, len(table))} 銘柄（{len(table)} 銘柄から）")
    say("")
    say(f"| 順位 | 銘柄 | 番号 | 上がる確率 | 過去に同じ帯で実際に上がった割合（行の数） | その帯の {days} 日の値動きの平均 |")
    say("|---|---|---|---|---|---|")
    for row in table.head(args.top).itertuples():
        say(f"| {row.rank} | {row.name} | {str(row.ticker).replace('.T', '')} | **{pct(row.prob)}** | {pct(row.past_up)}（{row.bin}、{row.past_rows:,}） | "
            f"{spct(row.past_ret, 2)} |")
    say("")
    say(f"- 下位まで見るなら `--top {len(table)}`。日数を変えるなら `--days 20` など（1〜{C.MAX_DAYS}）")
    say("")
    say("## 2. 過去の当たり具合")
    say("")
    rank_past_text(say, C, past, days)
    say("## 3. 読み方・限界（docs/chance.md 6 章）")
    say("")
    say(f"- 1 銘柄の {days} 日は、ほとんどが市場全体の動きと偶然。確率 58% でも 4 割は下がる。上位と全体の差が見えるのは 10 銘柄以上の束")
    say("- 今の TOPIX500 の銘柄だけ（生存者バイアス）。過去の「上がった割合」は、実際より良く出やすい")
    say("- 配当・税金・S 株の受付の時刻・受注停止は入れていない")
    say("- M2（`./cfd agents manual` の手で買う候補）は「全銘柄の中での順位」を当てる別の AI。入力は同じだが、答えが違う（こちらは上がるか下がるか）")
    if len(C.RESULT) == len(C.JUDGED) and all(v[0] == "使えない" for v in C.RESULT.values()):
        say("- **判定（RK5・RK20）は「使えない」。この表は見るためのもので、買う銘柄を選ぶ道具にはしない。**"
            "順位で選ぶなら M2（`./cfd agents manual`。まだ判断できない）")
    else:
        say("- 判定（RK5・RK20）が「使えそう」になるまでは、検証中の AI の数字で、勧めではない。買うなら余剰資金の中で、金額の上限を先に決める")
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"rank_{days}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    table.to_csv(out / f"rank_{days}.csv", index=False, float_format="%.5f")
    print("")
    print(f"保存先: {path}（全銘柄の表は rank_{days}.csv）")
    return path


def rank_test(args) -> Path:
    """RK5・RK20 の判定（docs/chance.md 3 章）と、確率をそのまま読んでよいか（4 章）。1 回だけ。"""
    from cfdbot import stocks_short as H
    from cfdbot.agents import chance as C

    done = sorted(Path(args.out).glob("*/rank_test.md"))
    if C.RESULT or done:
        when = "・".join(sorted({v[1] for v in C.RESULT.values()})) if C.RESULT else str(done[-1])
        sys.exit(f"判定はもう 1 回計算してある（{when}。docs/chance.md 8 章）。1 回だけの決まり（3 章）なので、動かし直さない")
    open_, close = prices(Path(args.data))
    _, x = H.features(open_, close)
    lines: list[str] = []
    res, pasts = {}, {}
    for days, (key, trials) in C.JUDGED.items():
        print(f"{key}: 向こう {days} 営業日の確率（2010 年から毎年学び直す）と、偶然との比べ {args.placebo} 回…", flush=True)
        r = C.probabilities(open_, close, days, log=lambda s: print(s, flush=True), x=x)
        res[key] = C.evaluate(r["prob"], open_, close, days, trials, placebo=args.placebo)
        pasts[key] = (days, rank_past(C, r))

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    a0, a1 = next(iter(res.values()))["period"]
    say("# 上がる確率の上位 10 銘柄を持つ形の判定（RK5・RK20）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　判定の条件: docs/chance.md 3・4 章（結果を見る前に決めたもの）")
    say(f"データ: 日本株 {close.shape[1]} 銘柄、{a0:%Y-%m}〜{a1:%Y-%m}（後半 {C.SPLIT[:4]}〜）。毎日、確率の上位 {C.TOP} 銘柄を次の営業日の引けで買い、"
        f"N 営業日持つ（N 組を重ねる）。コスト 往復 {pct(C.COST, 2)}。差 = 持っている株 − 全銘柄の平均 − 入れ替えた割合 × コスト")
    say("")
    say("## 1. 判定")
    say("")
    say("| 記号 | 形 | 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 基準 | 偶然より良い割合 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|---|")
    for days, (key, _) in C.JUDGED.items():
        v = res[key]
        say(f"| {key} | 上位 {C.TOP} を {days} 日持つ | {pct(v['mean'] * 12)} | {pct(v['mean1'] * 12)} | {pct(v['mean2'] * 12)} | {f2(v['t'])} | "
            f"{f2(v['t2'])} | {f2(v['threshold'])} | {pct(v['placebo'], 0)} | **{v['verdict']}** |")
    say("")
    for days, (key, trials) in C.JUDGED.items():
        v = res[key]
        yr = v["by_year"]
        say(f"- {key}: コストを引く前 年 {pct(v['gross_ann'])}、1 日に入れ替える割合 {pct(v['turnover'], 1)}、コストを引いた後 年 {pct(v['net_ann'])}"
            f"（試した数 {trials}）")
        say("  - 年ごとの d: " + "、".join(f"{y}: {x:+.1%}" for y, x in yr.items()) + f"（マイナスの年 {int((yr < 0).sum())}/{len(yr)}）")
    say("")
    say("## 2. 確率をそのまま読んでよいか（docs/chance.md 4 章。試した数に入れない）")
    say("")
    say("| 日数 | 結果 |")
    say("|---|---|")
    for key, (days, past) in pasts.items():
        say(f"| {days} 日 | {'**そのまま読んでよい**' if past['readable'] else '**目安（実際に上がった割合の列を読む）**'} |")
    say("")
    for key, (days, past) in pasts.items():
        say(f"### {days} 日（{key}）")
        say("")
        rank_past_text(say, C, past, days)
    say("## 3. 限界（docs/chance.md 6 章）")
    say("")
    say("- 今の TOPIX500 の銘柄だけ（生存者バイアス）。下がった株・小さい株を買う側に寄るほど、過去の成績が良く出やすい")
    say("- 20 日は持つ期間の重なりが大きい（t 値は月ごとに足してから）。税金・配当・S 株の受付の時刻は入れていない")
    say("- この計算は 1 回だけ。結果は docs/chance.md 8 章に書き、条件を変えて試し直さない")
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "rank_test.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("")
    print(f"保存先: {path}")
    return path


# --------------------------------------------------------------------------- M2 を「その株だけの動き」で学び直す（M2r。docs/agents.md 15 章）
def cmd_residual(args) -> Path:
    """M2r − M2 の判定（15.3）を 1 回だけ。"""
    from cfdbot.agents import residual as R

    done = sorted(Path(args.out).glob("*/residual.md"))
    if R.RESULT or done:
        when = R.RESULT.get("date") if R.RESULT else str(done[-1])
        sys.exit(f"判定はもう 1 回計算してある（{when}。docs/agents.md 15.5）。1 回だけの決まり（15.3）なので、動かし直さない")
    data = Path(args.data)
    uni = data / "universe_jp.csv"
    if not uni.exists():
        sys.exit(f"{uni} が無い（業種の区分が要る）。先に ./cfd stocks --fetch を実行する")
    sector = pd.read_csv(uni).set_index("ticker")["sector"]
    open_, close = prices(data)
    print("M2 と M2r を、2010 年から毎年学び直す（2 回。偶然との比べ 300 回を足して 15〜30 分）…", flush=True)
    sc = R.scores(open_, close, sector, log=lambda s: print(s, flush=True))
    print(f"判定（偶然との比べ {args.placebo} 回）…", flush=True)
    v = R.evaluate(sc["base"], sc["new"], open_, close, sc["beta"], sc["y_raw"], sc["y_res"], placebo=args.placebo)
    g = pd.Series(sc["group"]).value_counts()
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    a0, a1 = v["period"]
    say("# M2 を「その株だけの動き」で学び直す（M2r）")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　判定の条件: docs/agents.md 15.3（結果を見る前に決めたもの）")
    say(f"データ: 日本株 {close.shape[1]} 銘柄、{a0:%Y-%m}〜{a1:%Y-%m}（後半 {R.SPLIT[:4]}〜）。業種 {int((~g.index.str.startswith('?')).sum())} 区分"
        f"（5 社以上の業種 {int(((g >= R.MIN_GROUP) & ~g.index.str.startswith('?')).sum())}、業種の分からない株 {int(g[g.index.str.startswith('?')].sum())}）。"
        f"その株だけの動き = 値動き − ベータ × 市場 − 同じ業種の平均。成績は どちらも 上位 10% を引けで買い 5 日持つ形の「持っている株 − 全銘柄の平均 − 入れ替えた割合 × 0.10%」")
    say("")
    say("## 1. 判定")
    say("")
    say("| 記号 | 差（M2r − M2、年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 基準 | 偶然より良い割合 | 判定 |")
    say("|---|---|---|---|---|---|---|---|---|")
    say(f"| M2r | {spct(v['mean'] * 12)} | {spct(v['mean1'] * 12)} | {spct(v['mean2'] * 12)} | {f2(v['t'])} | {f2(v['t2'])} | {f2(v['threshold'])} | "
        f"{pct(v['placebo'], 0)} | **{v['verdict']}** |")
    say("")
    yr = v["by_year"]
    say("- 年ごとの差: " + "、".join(f"{y}: {x:+.1%}" for y, x in yr.items()) + f"（マイナスの年 {int((yr < 0).sum())}/{len(yr)}）")
    say(f"- コストを引く前の差: 年 {spct(v['real_gross'])}（試した数 {R.TRIALS}）")
    say("")
    say("## 2. 参考（判定しない・試した数に入れない）")
    say("")
    say("| 版 | コストの前（年率） | コストの後 | コストの後・後半（2018〜） | 1 日に入れ替える割合 | 選んだ株のベータの平均 |")
    say("|---|---|---|---|---|---|")
    for key, label in (("base", "M2（今の作り方）"), ("new", "M2r（その株だけの動き）")):
        o = v[key]
        say(f"| {label} | {spct(o['gross'])} | {spct(o['net'])} | {spct(o['net_late'])} | {pct(o['turnover'], 1)} | {f2(v['beta'][key])} |")
    say("")
    say(f"- 全銘柄のベータの平均 {f2(v['beta']['all'])}（ベータ = 市場が 1% 動いたときに、その株がふつう何 % 動くか）")
    w = v["weekly"]
    say(f"- 手で買う形（週 1 回・10 銘柄・1 日遅れ。M2b と同じ）: M2 年 {spct(w['base'])}、M2r 年 {spct(w['new'])}、差 {spct(w['diff'])}（後半 {spct(w['late'])}）")
    say("")
    ic = pd.DataFrame(v["ic"]).dropna(how="all")
    say("| 年 | M2 × そのままの順位 | M2r × そのままの順位 | M2 × その株だけの順位 | M2r × その株だけの順位 |")
    say("|---|---|---|---|---|")
    for y, row in ic.iterrows():
        say(f"| {y} | {row['base_raw']:+.3f} | {row['new_raw']:+.3f} | {row['base_res']:+.3f} | {row['new_res']:+.3f} |")
    m_ = ic.mean()
    say(f"| **平均** | **{m_['base_raw']:+.3f}** | **{m_['new_raw']:+.3f}** | **{m_['base_res']:+.3f}** | **{m_['new_res']:+.3f}** |")
    say("")
    say("- 相関は「点数と、実際のこれから 5 日の順位」を日ごとに計算して年ごとに平均したもの（0.02〜0.05 でも、毎日多くの銘柄で積み重なると差になる）")
    say("")
    say("## 3. 限界（docs/agents.md 15.4）")
    say("")
    say("- 今の TOPIX500 の銘柄と今の業種の区分だけ（生存者バイアス）。2026-10-15 に「M2 に入力を足す研究は J-Quants で確かめるまで止める」と決めていた中で、利用者の依頼で 1 回だけ試した")
    say("- 株ごとの季節（決算の前後・株主優待の権利日）は差し引いていない。ベータは過去 250 日の 1 つの値")
    say("- 「使えそう」でも、毎日の M2・台帳・手で買う候補はすぐには替えない（15.3）。この計算は 1 回だけ。結果は 15.5 に書く")
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "residual.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sc["new"].dropna(how="all").to_csv(out / "residual_scores.csv.gz", float_format="%.5f")
    print("")
    print(f"保存先: {path}（M2r の点数は residual_scores.csv.gz）")
    return path


# --------------------------------------------------------------------------- J7 決算発表をまたいで持つ（docs/earnings_premium.md）
def cmd_premium(args) -> None:
    """3 章の過去の検証（--test。使っていない決算だけ）か、4 章の先の記録の途中経過（既定）。"""
    from cfdbot import earnings_premium as EP

    p = paths(args.root)
    if not p["disclosures"].exists():
        sys.exit(f"{p['disclosures']} が無い。先に ./cfd agents collect --backfill を実行する")
    if args.test:
        disc = pd.read_csv(p["disclosures"], dtype=str, keep_default_na=False)
        open_, close = prices(Path(args.data))
    else:                                       # 先の記録は、消えた銘柄の値段・開示も控えから足す（docs/agents.md 12.7）
        disc = record_disclosures(p)
        open_, close = record_prices(Path(args.data))
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    say("# J7 決算発表をまたいで持つ")
    say(f"作成: {datetime.now():%Y-%m-%d %H:%M}　決まり: docs/earnings_premium.md（結果を見る前に決めたもの）。お金は動かしていない")
    say("- 決算短信が値段に入る最初の日 t0 の前の営業日の引けで買い、t0 の次の営業日の引けで売る。差 = 持っている株 − 全銘柄の平均 − 入れ替えた割合 × 0.10%")
    say("")
    if args.test:
        earn_path = Path(args.data) / "jp_earnings.csv"
        if not earn_path.exists():
            sys.exit(f"{earn_path}（docs/stocks.md の C7 で使った Yahoo の決算日）が無い。どこまでが「見た」決算か分からないので計算しない"
                     "（./cfd stocks --fetch で取る）")
        print(f"使っていない決算だけで計算する（偶然との比べ {args.placebo} 回。数分）…", flush=True)
        r = EP.evaluate_past(disc, pd.read_csv(earn_path), open_, close, placebo=min(args.placebo, EP.PLACEBO))
        say("## 1. 過去の検証（3 章。C7 で見た Yahoo の決算日より前の決算だけ）")
        say("")
        say(f"- 使う決算: {r['events']:,} 回（{r['firms']} 社）" + (f"、{r['start']:%Y-%m}〜{r['end']:%Y-%m}（{r['months']} か月）" if r.get("months") else "")
            + f"。見たので使わない決算: {r['seen_events']:,} 回")
        if "judge" in r:
            j = r["judge"]
            say("")
            say("| 差（年率） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 基準 | 偶然より良い割合 | 判定 |")
            say("|---|---|---|---|---|---|---|---|")
            say(f"| {pct(j['mean'] * 12)} | {pct(j['mean1'] * 12)} | {pct(j['mean2'] * 12)} | {f2(j['t'])} | {f2(j['t2'])} | {f2(j['threshold'])} | "
                f"{pct(j['placebo'], 0)} | **{j['verdict']}** |")
            say(f"- 前半・後半の境目: {r['split']:%Y-%m}。試した数 {EP.TRIALS}")
        else:
            say(f"- **{r['verdict']}**")
        say("")
        say("参考（判定しない）")
        say("")
        say(f"- 使う決算の 2 日の平均（株 − 全銘柄の平均、コストを引く前）: {pct(r['two_day'], 3)}。見た決算では {pct(r['seen_two_day'], 3)}"
            "（docs/stocks.md の「+0.15%」に当たる）")
        if r.get("months"):
            say(f"- 使う期間の差の年率: コストを引く前 {pct(r['gross_ann'])}・引いた後 {pct(r['net_ann'])}・コスト 0 {pct(r['zero_cost_ann'])}。"
                f"1 日に入れ替える割合 {pct(r['turnover'], 1)}")
        if "seen" in r:
            sn = r["seen"]
            say(f"- 見た期間（{sn['start']:%Y-%m}〜{sn['end']:%Y-%m}）の同じ計算: コストを引く前 {pct(sn['gross_ann'])}・引いた後 {pct(sn['net_ann'])}")
        g = EP.diagnose(disc, pd.read_csv(earn_path), open_, close)
        say("")
        say("## 2. 点検（docs/earnings_premium.md 7 章。結果を見た後に足した参考で、判定は変えない。試した数も増やさない）")
        say("")
        say("2 日の差 = t0 と t0+1 の「株 − 全銘柄の平均」（コストを引く前）。「1 回同じ金額」= 決算 1 回ごとに同じ金額で持ち、1 回 0.10% を引いた平均と、月ごとの合計の t 値")
        say("")
        say("| 群 | 決算 | 社 | 2 日の差の平均 | 中央値 | 1 回同じ金額（コストの後） | t 値 |")
        say("|---|---|---|---|---|---|---|")
        for _, row in g["groups"].iterrows():
            say(f"| {row['group']} | {row['events']:,} | {row['firms']} | {pct(row['mean'], 3)} | {pct(row['median'], 3)} | {pct(row['net'], 3)} | {f2(row['t'])} |")
        say("")
        say("| 混み具合 | 決算 | 日 | 2 日の差の平均 | 1 回同じ金額（コストの後） | t 値 |")
        say("|---|---|---|---|---|---|")
        for _, row in g["crowd"].iterrows():
            say(f"| {row['group']} | {row['events']:,} | {row['days']:,} | {pct(row['mean'], 3)} | {pct(row['net'], 3)} | {f2(row['t'])} |")
        b = g["big"]
        if b:
            say("")
            say(f"- 使った決算の大きな値動き: 上位 1%（{b['k']} 回）を除いた平均 {pct(b['trim'], 3)}（全部 {pct(b['mean'], 3)}）。"
                f"上位 1% が差の合計に占める割合 {pct(b['top_share'], 0)}。プラスの回の割合 {pct(b['pos'], 0)}。2 日で ±10% を超えた回 {pct(b['over10'], 1)}")
        say("")
        say("年ごと（2 日の差の平均。回数）")
        say("")
        say("| 年 | 使った決算 | 回 | 見た決算 | 回 |")
        say("|---|---|---|---|---|")
        by = g["by_year"].reindex(columns=pd.MultiIndex.from_product([["count", "mean"], [True, False]]))
        for y, row in by.iterrows():
            nu, ns = (int(row[("count", f)]) if pd.notna(row[("count", f)]) else 0 for f in (True, False))
            say(f"| {y} | {pct(row[('mean', True)], 3)} | {nu:,} | {pct(row[('mean', False)], 3)} | {ns:,} |")
    else:
        r = EP.forward(disc, open_, close)
        say(f"## 1. 先の記録（4 章。{EP.START_FORWARD} から）")
        say("")
        say(f"- 営業日 {r['days']} 日・決算 {r['events']} 回（値段は {close.index[-1]:%Y-%m-%d} まで）")
        if len(r["daily"]):
            say(f"- 合計（コストの後）{pct(float(r['daily'].sum()), 2)}、2 日の平均（コストを引く前）{pct(r['two_day'], 3)}")
            say("- 月ごと: " + "、".join(f"{d:%Y-%m} {v:+.2%}" for d, v in r["monthly"].items()))
        say(f"- 判定: **{r['verdict']}**（250・500・750 営業日の時点だけ。間の数字を見て何も変えない。試した数に入れない）")
    say("")
    say("限界: 発表の日を前もって知っている前提（予定日はずれることがある）。今の TOPIX500 の銘柄だけ。税金は入れていない")
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    (out / "premium.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("")
    print(f"保存先: {out / 'premium.md'}")


def cmd_series(args) -> Path:
    """束ねる検証（docs/bundle.md）のための書き出し: M2a・M2b・E1・E2・J7 の日ごとの成績（コストの後）を d_<記号>.csv に書く。

    判定はしない・学び直さない・成績の数字は画面に出さない。材料のファイルが無いものは飛ばす。
    """
    from cfdbot import earnings_premium as EP
    from cfdbot.agents import evaluator as E
    from cfdbot.agents import manual as M

    p = paths(args.root)
    data = Path(args.data)
    open_, close = prices(data)
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)

    def save(key: str, d: pd.Series) -> None:
        if d.empty:
            print(f"  {key}: 作れない（期間の中に日が無い）", flush=True)
            return
        d.to_csv(out / f"d_{key}.csv", header=["d"])
        print(f"  {key}: {d.index[0]:%Y-%m-%d}〜{d.index[-1]:%Y-%m-%d}（{len(d):,} 日）を書いた", flush=True)

    if p["selector"].exists():                                   # M2a・M2b: M2 の点数から（docs/agents.md 13.2 と同じ計算）
        score = wide(p["selector"])
        scored = score.dropna(how="all").index.max()             # 点数のある最後の日まで（その後は「持っていない」のではなく、点数が無い）
        r = M.evaluate(score, open_, close, placebo=0)
        for key in ("M2a", "M2b"):
            save(key, r[key]["d_daily"][:scored])
    else:
        print(f"  M2a・M2b: 作れない（{p['selector'].name} が無い）", flush=True)
    if p["decisions_numbers"].exists() and p["ir_numbers"].exists():   # E1・E2: 書いてある買いの記録から（docs/agents.md 10.2 と同じ計算）
        dec = pd.read_csv(p["decisions_numbers"], parse_dates=["date"])
        first = pd.read_csv(p["ir_numbers"], usecols=["date"], parse_dates=["date"])["date"].min()
        last = dec["date"].max()                                 # 記録のある最後の日まで（その後は「買っていない」のではなく、記録が無い）
        cc = E.returns(close)
        for key, book, start in (("E1", "e1", first), ("E2", "ir_num", pd.Timestamp("2019-01-01"))):
            d = E.book_pnl(E.to_matrix(dec, book, close.index, close.columns), cc)["d"]
            save(key, d[(d.index >= start) & (d.index <= last)])
    else:
        print("  E1・E2: 作れない（decisions_numbers.csv か ir_numbers.csv が無い。./cfd agents earnings を 1 度動かしてある必要がある）", flush=True)
    earn_path = data / "jp_earnings.csv"
    if p["disclosures"].exists() and earn_path.exists():         # J7: 過去の検証と同じ、見ていない決算だけ（docs/earnings_premium.md 3 章）
        disc = pd.read_csv(p["disclosures"], dtype=str, keep_default_na=False)
        r = EP.evaluate_past(disc, pd.read_csv(earn_path), open_, close, placebo=0)
        if "daily" in r:
            save("J7", r["daily"])
        else:
            print("  J7: 作れない（使える決算が無い）", flush=True)
    else:
        print("  J7: 作れない（disclosures.csv か jp_earnings.csv が無い）", flush=True)
    print(f"保存先: {out}（成績の数字は出していない）", flush=True)
    return out


def size_text(b: float) -> str:
    """大きさを、人が言う形で（5KB・6.1MB・48MB・10.0GB）。"""
    if b >= 2 ** 30:
        return f"{b / 2 ** 30:,.1f}GB"
    if b >= 2 ** 20:
        return f"{b / 2 ** 20:.1f}MB" if b < 10 * 2 ** 20 else f"{b / 2 ** 20:,.0f}MB"
    return f"{b / 2 ** 10:,.0f}KB"


def history_outlook(C, ir_root: Path, place: dict, left: int, running: bool) -> list[str]:
    """過去の本文の取得について、決めるための数字: 今の速さと残りの時間・実際に使っている場所・この先に使う見当。

    見込み（1 件 1 秒・原本 1 件 0.6MB）は測っていない数字だった。2026-11-24 に実物で、1 件 4 秒・1,000 件で 19GB と分かった。
    場所は、中身の大きさと、ディスクの上で使っている場所の両方を出す（形式によっては、小さなファイルも 1 つで何 MB も使う）。
    """
    import shutil

    pdf, txt = C.disk_use(C.pdf_root(ir_root), ".pdf"), C.disk_use(Path(place["path"]), ".txt")
    if not pdf["n"] and not txt["n"]:
        return []
    out = []
    pace = C.pace_seconds(pdf["times"] if pdf["n"] else (txt["times"] if running else []))
    if pace:
        out.append(f"  速さ: 1 件 {pace:.1f} 秒（1 時間に {3600 / pace:,.0f} 件。直近の書類の間隔から）。この速さで、あと {C.span_text(pace * left)}（毎朝 55 分の休みは別）")
    each = 0.0
    for label, use in (("原本の PDF", pdf), ("本文", txt)):
        if not use["n"]:
            continue
        each += use["used"] / use["n"]
        big = f"・いちばん大きいもの {size_text(use['biggest'])}" if label == "原本の PDF" else ""
        out.append(f"  {label}: {use['n']:,} 件・中身 {size_text(use['size'])}（1 件 {size_text(use['size'] / use['n'])}）・"
                   f"HDD の上で使っている場所 {size_text(use['used'])}（1 件 {size_text(use['used'] / use['n'])}）{big}")
        if label == "原本の PDF" and use["size"]:
            out.append(f"    {size_text(C.BIG_FILE)} を超えるものは {use['big_n']:,} 件（{use['big_n'] / use['n']:.0%}）で、中身の {use['big_size'] / use['size']:.0%} を占める")
    try:
        room = f"。HDD の空き {size_text(shutil.disk_usage(place['path']).free)}"
    except OSError:
        room = ""
    only = "" if pdf["n"] else "本文だけなら、"
    out.append(f"  残り {left:,} 件で、{only}あと {size_text(left * each)} ほど使う見当（今ある分の 1 件あたりから。時期で大きさが違うので目安）{room}")
    return out


def cmd_inventory(args) -> Path:
    """取ってある開示の本文の棚卸し（docs/agents.md 10.6）: 何が・いつから・どれだけ読めているかを数える。

    見るだけ: 値段は使わない・判定しない・サイトに取りに行かない・本文の置き場所には何も書かない。
    """
    import os

    from cfdbot.agents import collector as C
    from cfdbot.agents import inventory as V

    p = paths(args.root)
    df = C.load_disclosures(p["disclosures"])
    if df.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    ir_root = p["disclosures"].parent
    folder = C.text_root(ir_root)
    if not folder.is_dir():                                     # 行き先の無いリンク ＝ 外付けの HDD がつながっていない
        sys.exit(f"棚卸し: ⚠ 本文の置き場所（{os.path.realpath(folder)}）が見えない。外付けの HDD をつないでから、同じコマンドで。何も数えていない")
    place = os.path.realpath(folder)
    print("棚卸し: 取ってある本文を読んで数える（見るだけ。値段は使わない・判定しない・サイトに取りに行かない。数分かかることがある）", flush=True)
    texts = V.scan_texts(Path(place), log=lambda s: print(s, flush=True))
    now = datetime.now()
    docs = V.build(df, texts, V.pdf_ids(C.pdf_root(ir_root)), C.load_missing(ir_root), HISTORY_FROM, C.history_until(now))
    orphans = len(set(texts["id"]) - set(df["id"]))
    out = Path(args.out) / now.strftime("%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    docs.drop(columns=["company", "title"]).to_csv(out / "inventory_docs.csv", index=False)
    (out / "inventory.md").write_text(V.report(docs, f"{now:%Y-%m-%d %H:%M}", place, orphans), encoding="utf-8")
    print("棚卸し: 全体（年ごと・種類ごと・会社ごとの表は、報告の 2〜4 章）", flush=True)
    for line in V.summary_lines(docs, orphans):
        print("  " + line, flush=True)
    print(f"保存先: {out / 'inventory.md'}（数と割合だけ。本文の中身・値段・成績は入っていない）", flush=True)
    return out


def digest_notice(folder: Path, title: str, text: str) -> list[tuple[str, bool, str]]:
    """読む一覧を iPhone に知らせる（設定 ~/.bunkoko/notify.json が無ければ送らない）。結果は data/agents/digest/notify.log にも書く。"""
    from cfdbot import notify as N

    return N.notify(title, text, record=folder / "notify.log")


def _day_label(day: str) -> str:
    return f"{day[5:]}（{'月火水木金土日'[pd.Timestamp(day).weekday()]}）"


def _digest_make(D, w: dict, day: str, each: int):
    """day の読む一覧を作って書く。返すのは、ファイル・1 件ごとの表・頭に付けた注意の行。"""
    table = D.describe(w["df"], w["read"], day)
    notes = []
    if day >= w["edge"]:
        notes.append(f"⚠ この日（{day[5:]}）は、まだ途中: 開示の一覧を最後にそろえたのは {w['when']}。それより後に出た開示は、次の収集（毎朝 8 時・平日は 13 時すぎも）の後に入る")
    lost = int((table["note"] == D.NO_TEXT).sum())
    if lost >= 3 and lost >= 0.2 * len(table):
        notes.append(f"⚠ この日の開示 {len(table)} 件のうち {lost} 件は、本文がまだ無い（収集が済んでいない？ ./cfd agents status と、毎朝の記録を見る）。"
                     "本文が入ってから、同じコマンドでもう一度")
    out = w["folder"] / f"{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(D.render(table, day, w["read"], top=each, note="\n\n".join(notes)), encoding="utf-8")
    return out, table, notes


def _digest_auto(D, w: dict) -> list[Path]:
    """毎朝の収集の後に: 開示のそろった日のうち、直近 DIGEST_AUTO_DAYS 日で、一覧のまだ無い日（と、本文が足りないまま作った日）の分を作る。

    毎朝の記録には、数だけを 1 行ずつ（一覧はファイルに）。いちばん新しい日の分を初めて作ったときだけ、iPhone に短く知らせる（設定があれば）。
    """
    folder, ready = w["folder"], w["ready"]
    if (folder / "STOP").exists():
        print("読む一覧: 自動は止めてある（data/agents/digest/STOP を消すと、また毎朝作る）", flush=True)
        return []
    if not ready:
        print("読む一覧: 開示のそろった日が、まだ無い", flush=True)
        return []
    floor = (pd.Timestamp(ready[-1]) - pd.Timedelta(days=DIGEST_AUTO_DAYS - 1)).strftime("%Y-%m-%d")

    def stale(day: str) -> bool:                                # まだ無い。または、注意の行（本文が足りない）を付けて作った
        try:
            return "⚠" in (folder / f"{day}.md").read_text(encoding="utf-8").split("## 1. ")[0]
        except OSError:
            return True

    todo = [d for d in ready if d >= floor and stale(d)]
    if not todo:
        print(f"読む一覧: 新しく作る日は無い（いちばん新しいのは {_day_label(ready[-1])}の分。data/agents/digest/）", flush=True)
        return []
    made = []
    for day in todo:
        new = not (folder / f"{day}.md").exists()
        out, table, notes = _digest_make(D, w, day, D.TOP)
        made.append(out)
        print(f"読む一覧: {_day_label(day)}の分を作った（{D.summary(table)}）→ {out}", flush=True)
        for note in notes:
            print("読む一覧: " + note, flush=True)
        if new and day == ready[-1]:
            for kind, ok, detail in digest_notice(folder, *D.notice(table, _day_label(day), notes)):
                print(f"読む一覧: 知らせ（{kind}）: {detail}" if ok or kind != "なし" else f"読む一覧: 知らせは送っていない（{detail}）", flush=True)
    return made


def cmd_digest(args):
    """読む一覧（docs/ir_text.md 2 章）: その日の開示のうち、その会社の「ふだん」と違うものを短い一覧にする。

    珍しさの順に並べるだけ。値段は使わない・判定しない・サイトに取りに行かない。一覧に出た開示の本文も、ファイルに付ける（生成 AI に渡すとき用）。
    --auto（毎朝の収集の後）は、まだ無い日の分を作って、作ったファイルの並びを返す。そうでなければ、頼まれた 1 日の分を作って画面に出し、そのファイルを返す。
    """
    from cfdbot.agents import collector as C
    from cfdbot.agents import digest as D

    p = paths(args.root)
    df = C.load_disclosures(p["disclosures"])
    if df.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    ir_root = p["disclosures"].parent
    if not C.text_root(ir_root).is_dir():                       # 行き先の無いリンク ＝ 外付けの HDD がつながっていない
        sys.exit("読む一覧: ⚠ 本文の置き場所が見えない（外付けの HDD がつながっていない？）。つないでから、同じコマンドで")
    counts = df["time"].str[:10].value_counts().sort_index()
    fresh = C.list_refreshed(p["disclosures"])                  # 一覧を最後にそろえた時刻。その日より前の日の開示は、そろっている（夕方の分は、次の朝の収集で入る）
    edge = f"{fresh:%Y-%m-%d}" if fresh else "9999-99-99"
    when = f"{fresh:%m-%d %H:%M}" if fresh else "分からない"
    ready = [d for d in counts.index if d < edge]
    month = dict(zip(df["id"], df["time"].str[:7]))

    def read(doc: str) -> str | None:
        try:
            return (C.text_root(ir_root) / month[doc] / f"{doc}.txt").read_text(encoding="utf-8", errors="replace")
        except (OSError, KeyError):
            return None

    w = {"df": df, "read": read, "edge": edge, "when": when, "ready": ready, "folder": p["root"] / "digest"}
    if getattr(args, "auto", False):
        return _digest_auto(D, w)
    asked = getattr(args, "date", None)
    day = asked or (ready[-1] if ready else counts.index[-1])
    if day not in counts.index:
        sys.exit(f"読む一覧: {day} の開示が無い（--date で日付を言う。開示がそろっている、いちばん新しい日は {ready[-1] if ready else '無い'}）")
    print(f"読む一覧: {_day_label(day)}の開示 {counts[day]:,} 件を、その会社の過去 {D.YEARS} 年と比べる（外付けの HDD から読むので、1〜2 分かかることがある）", flush=True)
    out, _, _ = _digest_make(D, w, day, getattr(args, "each", None) or D.TOP)
    print(out.read_text(encoding="utf-8").split("## 4. ")[0].rstrip(), flush=True)      # 画面には一覧だけ（本文はファイルに）
    print(f"\n保存先: {out}（一覧に出た開示の本文つき。値段は使っていない。コミットしない）", flush=True)
    if day < edge:
        print(f"開示の一覧を最後にそろえたのは {when}。{_day_label(day)}の開示はそろっている", flush=True)
    if not asked:
        for d in [d for d in counts.index if d > day]:          # 言われなければ、そろった日を出す。その後の日は、まだ途中
            print(f"この後、{_day_label(d)}の開示が {counts[d]:,} 件ある（まだ途中。夕方の分は、次の朝の収集の後にそろう。途中の分を見るなら --date {d}）", flush=True)
    near = [d for d in counts.index if d < day][-4:][::-1]
    if near:
        made = {q.stem for q in out.parent.glob("*.md")}
        print("ほかの日（--date で見られる）: " + "・".join(f"{_day_label(d)}{counts[d]:,} 件{'' if d in made else '＊'}" for d in near)
              + ("　＊ は、まだ一覧を作っていない日" if any(d not in made for d in near) else ""), flush=True)
    return out


def cmd_textml(args):
    """本文を使う検証 T1・T2（docs/ir_text.md 4 章。事前登録 2026-11-29）。--check は計算の前の点検（年ごとの数と期間だけ。成績は出さない）。

    --check を付けなければ、点検のあと 1 回だけ計算する（⚠ があれば計算しない。印 T.MARKER・T.RESULT があれば動かない）。
    """
    import json

    from cfdbot.agents import collector as C
    from cfdbot.agents import textml as T

    p = paths(args.root)
    only_check = bool(getattr(args, "check", False))
    if not only_check and (T.RESULT or T.MARKER.exists()):
        sys.exit("本文を使う検証: もう計算した（1 回だけ。結果は docs/ir_text.md の記録）。動かし直さない")
    disc = C.load_disclosures(p["disclosures"])
    if disc.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    ir_root = p["disclosures"].parent
    if not C.text_root(ir_root).is_dir():                       # 行き先の無いリンク ＝ 外付けの HDD がつながっていない
        sys.exit("本文を使う検証: ⚠ 本文の置き場所が見えない（外付けの HDD がつながっていない？）。つないでから、同じコマンドで")
    _, close = prices(Path(args.data))
    month = dict(zip(disc["id"], disc["time"].str[:7]))
    kept: dict[str, str | None] = {}

    def read(doc: str) -> str | None:                           # 本文は 1 度だけ読む（点検と計算で同じものを使う）
        if doc not in kept:
            try:
                kept[doc] = (C.text_root(ir_root) / month[doc] / f"{doc}.txt").read_text(encoding="utf-8", errors="replace")
            except (OSError, KeyError):
                kept[doc] = None
        return kept[doc]

    print(f"本文を使う検証: 点検（開示 {len(disc):,} 件の本文を HDD から読むので、10 分ほどかかることがある。年ごとの数と期間だけ。成績は出していない）", flush=True)
    keep_awake()
    lines, warns = T.check(disc, read, close)
    for line in lines + warns:
        print(line, flush=True)
    if only_check:
        print("点検だけ。成績は出していない・何も計算していない。" + ("⚠ の行を、そのまま指令役に見せる（計算しない）" if warns else "⚠ は無い。計算は ./cfd agents textml（1 回だけ）"), flush=True)
        return None
    if warns and not getattr(args, "warnings_seen", False):
        sys.exit("本文を使う検証: 点検に ⚠ があるので、計算しない。\n" + "\n".join(warns)
                 + "\nそのまま指令役に見せる。指令役が「進めてよい」と docs/ir_text.md 6 章に書いた後だけ --warnings-seen")
    print("本文を使う検証: 計算する（1 回だけ。5〜15 分ほど。メモリを 6GB ほど使う）", flush=True)
    result = T.study(disc, read, close, log=lambda s: print(s, flush=True))
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M") / "textml.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = T.report(result)
    out.write_text(text, encoding="utf-8")
    T.MARKER.parent.mkdir(parents=True, exist_ok=True)
    T.MARKER.write_text(json.dumps({"date": f"{datetime.now():%Y-%m-%d %H:%M}", "report": str(out), "trials": T.TRIALS,
                                    "verdicts": {k: result[k]["verdict"] for k in ("T1", "T2")}}, ensure_ascii=False), encoding="utf-8")
    print(text.split("## 2. ")[0].rstrip(), flush=True)
    print(f"\n保存先: {out}（判定は 1 章。2 章は参考）。1 回だけの計算は済んだ（印 {T.MARKER}。消さない・動かし直さない）", flush=True)
    return out


def cmd_preearn(args):
    """決算を、選んでまたぐ検証 P1〜P3（docs/pre_earnings.md。事前登録の案 2026-12-01）。--check は計算の前の点検（年ごとの数と期間だけ。成績は出さない）。

    --check を付けなければ、点検のあと 1 回だけ計算する（⚠ があれば計算しない。印 P.MARKER・P.RESULT があれば動かない）。
    """
    import json

    from cfdbot.agents import collector as C
    from cfdbot.agents import earnings as N
    from cfdbot.agents import preearn as P

    p = paths(args.root)
    only_check = bool(getattr(args, "check", False))
    if not only_check and (P.RESULT or P.MARKER.exists()):
        sys.exit("決算を選んでまたぐ検証: もう計算した（1 回だけ。結果は docs/pre_earnings.md の記録）。動かし直さない")
    disc = C.load_disclosures(p["disclosures"])
    if disc.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    data = Path(args.data)
    if not (data / "universe_jp.csv").exists():
        sys.exit(f"{data / 'universe_jp.csv'}（業種の表）が無い。先に ./cfd stocks --fetch を実行する")
    _, close = prices(data)
    sector = pd.read_csv(data / "universe_jp.csv").set_index("ticker")["sector"]
    print("決算を選んでまたぐ検証: 決算の数字の表を読む（数分かかることがある）", flush=True)
    feat = N.build(disc, p["disclosures"].parent, log=lambda s: print(s, flush=True), extra=True, skip_corrections=True)
    print("決算を選んでまたぐ検証: 点検（年ごとの数と期間だけ。成績は出していない）", flush=True)
    lines, warns = P.check(disc, feat, close, sector)
    for line in lines + warns:
        print(line, flush=True)
    if only_check and (P.RESULT or P.MARKER.exists()):
        print("点検だけ。成績は出していない。計算は、もう済んでいる（1 回だけ。動かし直さない。結果は docs/pre_earnings.md の 9 章）", flush=True)
        return None
    if only_check:
        print("点検だけ。成績は出していない・何も計算していない。" + ("⚠ の行を、そのまま指令役に見せる（計算しない）" if warns else "⚠ は無い。計算は ./cfd agents preearn（1 回だけ）"), flush=True)
        return None
    if warns and not getattr(args, "warnings_seen", False):
        sys.exit("決算を選んでまたぐ検証: 点検に ⚠ があるので、計算しない。\n" + "\n".join(warns)
                 + "\nそのまま指令役に見せる。指令役が「進めてよい」と docs/pre_earnings.md 8 章に書いた後だけ --warnings-seen")
    print("決算を選んでまたぐ検証: 計算する（1 回だけ。数分）", flush=True)
    result = P.study(disc, feat, close, sector, log=lambda s: print(s, flush=True))
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M") / "preearn.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = P.report(result)
    out.write_text(text, encoding="utf-8")
    P.MARKER.parent.mkdir(parents=True, exist_ok=True)
    P.MARKER.write_text(json.dumps({"date": f"{datetime.now():%Y-%m-%d %H:%M}", "report": str(out), "trials": P.TRIALS,
                                    "verdicts": {k: result[k]["verdict"] for k in P.KEYS}}, ensure_ascii=False), encoding="utf-8")
    print(text.split("## 2. ")[0].rstrip(), flush=True)
    print(f"\n保存先: {out}（判定は 1 章。2 章は参考）。1 回だけの計算は済んだ（印 {P.MARKER}。消さない・動かし直さない）", flush=True)
    return out


RAW_OWN = "jp_raw_buyback"                # 自社株買いの検証のために取り直した日足の控え（足した項目の検証の控え jp_raw は、そのまま残す）
RAW_FRESH_DAYS = 10                       # 出来高の表の終わりが、値段の表の終わりより、これより古ければ「古い」
RAW_ENOUGH = 0.95                         # 日足のある銘柄が、この割合に届かなければ「取得が途中」


def _last_day(path: Path) -> pd.Timestamp | None:
    """日足のファイルの、最後の行の日付（読めなければ None）。"""
    try:
        return pd.Timestamp(path.read_text(encoding="utf-8").rstrip().rsplit("\n", 1)[-1].split(",")[0])
    except (OSError, ValueError):
        return None


def refresh_raw(data: Path, index: pd.DatetimeIndex, tickers: list[str], log=print) -> None:
    """配当を調整していない終値・出来高・株式分割を、Yahoo から取り直す（1 秒に 1 社。10 分ほど）。置き場所は data/RAW_OWN。

    途中で止めても、同じコマンドで続きから（取れている銘柄は飛ばす）。終わりの日付が古いファイルだけ、消して取り直す。
    """
    from cfdbot.agents import extra as X

    own = data / RAW_OWN
    own.mkdir(parents=True, exist_ok=True)
    limit = index[-1] - pd.Timedelta(days=RAW_FRESH_DAYS)
    old = [q for q in own.glob("*.csv") if (_last_day(q) or pd.Timestamp.min) < limit]
    for q in old:
        q.unlink()
    log(f"自社株買いの検証: 出来高・終値・株式分割を Yahoo から取る（1 秒に 1 社。{len(tickers)} 銘柄で 10 分ほど。古かった {len(old)} 銘柄は取り直す）")
    for _ in range(3):                                                             # 取れなかった銘柄は、あと 2 回まで試す
        _, failed = X.fetch_raw(tickers, own, log=log)
        if failed == 0:
            break


def raw_prices(data: Path, index: pd.DatetimeIndex, tickers: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """配当を調整していない終値・出来高（日 × 株）と、株式分割の表。取り直した控え（data/RAW_OWN）があればそれを、無ければ、足した項目の検証の控え（jp_raw）を読む。"""
    from cfdbot.agents import extra as X

    raw_dir = next((d for d in (data / RAW_OWN, data / "jp_raw") if d.is_dir() and any(d.glob("*.csv"))), None)
    if raw_dir is None:
        sys.exit("自社株買いの検証: 出来高のデータが無い。先に ./cfd agents buyback --fetch（Yahoo から 1 秒に 1 社で 10 分ほど）")
    have = sum((raw_dir / f"{t}.csv").exists() for t in tickers)
    if have < RAW_ENOUGH * len(tickers):
        sys.exit(f"自社株買いの検証: 日足のある銘柄が {have}/{len(tickers)} で、取得が途中。もう一度 ./cfd agents buyback --fetch（続きから）")
    return X.load_raw(raw_dir, index, tickers)


def cmd_buyback(args):
    """自社株買いの「残り」J14（docs/buyback.md。事前登録の案 2026-12-01）。--check は計算の前の点検（読めた開示の数と、月ごとの会社の数だけ。成績は出さない）。

    --fetch は、出来高の表を取り直して、点検までする（計算はしない）。何も付けなければ、指令役の合図（B.GO）があるときだけ、点検のあと 1 回だけ計算する
    （⚠ があれば計算しない。印 B.MARKER・B.RESULT があれば動かない。合図が無ければ、何も読まずに止まる: 点検は --check。
    決算を選んでまたぐ検証〈通し番号が先〉の印 P.MARKER も結果 P.RESULT も無ければ、同じく、何も読まずに止まる）。
    """
    import json

    from cfdbot.agents import buyback as B
    from cfdbot.agents import collector as C
    from cfdbot.agents import preearn as P

    p = paths(args.root)
    fetch = bool(getattr(args, "fetch", False))
    only_check = bool(getattr(args, "check", False)) or fetch   # 取り直した回は、点検まで（計算は、--fetch を付けずにもう一度）
    if not only_check and (B.RESULT or B.MARKER.exists()):
        sys.exit("自社株買いの検証: もう計算した（1 回だけ。結果は docs/buyback.md の記録）。動かし直さない")
    if not only_check and B.waiting():                          # ⚠ が無くても、指令役が点検の数を見るまでは計算しない（--warnings-seen でも越えられない）
        sys.exit("自社株買いの検証: " + B.waiting())
    if not only_check and not (P.RESULT or P.MARKER.exists()):  # 通し番号の順: 決算を選んでまたぐ検証が先。合図が早く入っても、ここで止まる
        sys.exit(f"自社株買いの検証: 決算を選んでまたぐ検証（docs/pre_earnings.md）が、まだ済んでいない"
                 f"（済んだ印 {P.MARKER} も、道具に書いた結果も無い）。通し番号の順のため、計算しない。"
                 "利用者に伝える（決算の検証を、勝手に始めない）。今できるのは点検だけ: ./cfd agents buyback --check")
    disc = C.load_disclosures(p["disclosures"])
    if disc.empty:
        sys.exit("開示の一覧が無い（先に ./cfd agents collect）")
    ir_root = p["disclosures"].parent
    if not C.text_root(ir_root).is_dir():                       # 行き先の無いリンク ＝ 外付けの HDD がつながっていない
        sys.exit("自社株買いの検証: ⚠ 本文の置き場所が見えない（外付けの HDD がつながっていない？）。つないでから、同じコマンドで")
    data = Path(args.data)
    _, close = prices(data)
    tickers = list(close.columns)
    if fetch:
        keep_awake()
        refresh_raw(data, close.index, tickers, log=lambda s: print(s, flush=True))
    rawclose, volume, splits = raw_prices(data, close.index, tickers)
    seen = volume.dropna(how="all").index
    if not len(seen) or seen[-1] < close.index[-1] - pd.Timedelta(days=RAW_FRESH_DAYS):
        sys.exit(f"自社株買いの検証: 出来高の表が古い（{f'{seen[-1]:%Y-%m-%d}' if len(seen) else '何も無い'} まで。値段は {close.index[-1]:%Y-%m-%d} まで）。"
                 "先に ./cfd agents buyback --fetch（Yahoo から 1 秒に 1 社で 10 分ほど。取り直して、点検までする。足した項目の検証の表〈jp_raw〉は消さない。"
                 "この検証の控えは、古い銘柄だけを取り直す。2 回続けて同じ所で止まったら、それ以上動かさずに、この行を利用者に伝える）")
    month = dict(zip(disc["id"], disc["time"].str[:7]))
    kept: dict[str, str | None] = {}

    def read(doc: str) -> str | None:                           # 本文は 1 度だけ読む（点検と計算で同じものを使う）
        if doc not in kept:
            try:
                kept[doc] = (C.text_root(ir_root) / month[doc] / f"{doc}.txt").read_text(encoding="utf-8", errors="replace")
            except (OSError, KeyError):
                kept[doc] = None
        return kept[doc]

    print("自社株買いの検証: 点検（自社株買いの開示の本文を HDD から読む。読めた数と、月ごとの会社の数だけ。成績は出していない）", flush=True)
    prep = B.prepare(disc, read, close, rawclose, volume, splits)
    lines, warns = B.check(disc, read, close, rawclose, volume, splits, prep=prep)
    for line in lines + warns:
        print(line, flush=True)
    shown, odd = B.examples(prep), B.suspects(prep)
    head, more = "読めなかった開示の例", "読み違いの疑いのある開示の例"   # 文書に書き写すのは、head の見出しの前まで（下の「点検だけ」の行が、同じ言葉で言う）
    # 点検の控え（点検だけの回に書く。output/ はコミットしない。1 回だけの計算の道は、変えない）: 長い出力は、終わりが切れたり、まん中が省かれたりして
    # 届くことがある。欠けたかどうかを見分けさせずに、書き写す行と例は、いつも、ファイルから読めるようにする
    why = "受け取った出力は、途中で切れたり、まん中が省かれたりする"
    kept_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M")
    check_at, kept_at = kept_dir / "buyback_check.txt", kept_dir / "buyback_examples.txt"
    if only_check:
        kept_dir.mkdir(parents=True, exist_ok=True)
        check_at.write_text("\n".join(lines + warns) + "\n", encoding="utf-8")   # 書き写す行（「値段:」の行から、例の見出しの前まで。数と ⚠ だけで、例の文は入らない）
        kept_at.unlink(missing_ok=True)                         # 同じ分のうちに動かし直して、例が無くなったとき、前の回の例を残さない
    if shown or odd:                                            # 題名と本文の出る行は、どれも、この見出しの後ろにだけ出す
        also = f"。同じものを {kept_at} に書いた: 利用者に見せるときは、いつも、そのファイルを読んで見せる（{why}）" if only_check else ""
        block = [f"{head}（本文の、数字のありそうな所。読み取り方を直す材料。利用者には、画面のまま見せる。文書には書き写さない・コミットしない{also}）:",
                 *(f"- {line}" for line in shown or ["（読めなかった開示は無い）"])]
        if odd:
            block += ["", f"{more}（数字を読めた開示から。道具がその数字を読んだ場所のあたり。これも、画面のまま見せる。文書には書き写さない・コミットしない）:",
                      *(f"- {line}" for line in odd)]
        if only_check:
            kept_at.write_text("\n".join(block) + "\n", encoding="utf-8")
        print("\n" + "\n".join(block), flush=True)
    if only_check:                                              # 最後の 1 行は、いつも新しい伝え道（Mac の Claude が、古い手順を覚えたまま動かしても届く）
        row = "CLAUDE.md の「自社株買いの検証をして」の行"
        none = "例は 1 件も無い（例のファイルは無い。利用者には「例は 1 件も無い」と伝える）"
        copy = (f"「値段:」の行から、「{head}」の見出しの前まで（見出しが無ければ、この行の前まで）を docs/buyback.md 7 章に書き写して push し、指令役に見せる"
                f"（書き写すのは、いつも、同じ行を書いたファイル {check_at} から: {why}。例の文は、文書に書き写さない。"
                f"書き写す範囲の行が、どれも、7 章のいちばん新しい Mac の記録と同じ数なら、書き写さずに、日付つきで「前の記録と同じ」と 1 行だけ書く。"
                f"前の記録に無い行（「…の見張り」など）が 1 つでもあれば、全部書き写す）。"
                f"「{head}」と、その下の「{more}」は、画面のまま利用者に見せる（⚠ が無くても。利用者が、指令役に貼る。"
                + (f"見せるのは、いつも、同じものを書いたファイル {kept_at} から。コミットしない" if shown or odd else none)
                + f"）。手順は {row}（2026-12-15 に変わった。読み直す）")
        files = f"点検の控えのファイル（コミットしない）: 数の行 {check_at}" + (f"・2 つの例 {kept_at}" if shown or odd else f"・{none}")   # 書き写しの要らない形でも、場所は言う
        early = not (P.RESULT or P.MARKER.exists())             # 決算を選んでまたぐ検証が、まだ（合図があっても、計算のコマンドは止まる）
        done = bool(B.RESULT or B.MARKER.exists())              # 1 回だけの計算は、もう済んだ
        print("\n点検だけ。成績は出していない・何も計算していない。" + (
            f"⚠ の行を、そのまま指令役に見せる（計算しない）。{'計算は、もう済んでいる（動かし直さない）。' if done else ''}{copy}" if warns else
            f"⚠ は無い。計算は、もう済んでいる（1 回だけ。動かし直さない。結果は docs/buyback.md の記録）。{files}" if done else
            f"⚠ は無い。まだ計算しない: {copy}。計算は、指令役の合図が道具に入った後だけ" if B.waiting() else
            f"⚠ は無い。指令役の合図は入っているが、決算を選んでまたぐ検証が、まだ済んでいないので、まだ計算しない（動かしても、道具が止まる）。"
            f"利用者に伝える（決算の検証を、勝手に始めない）。数の行の書き写しは要らない。手順は {row}。{files}" if early else
            f"⚠ は無い。計算は ./cfd agents buyback（1 回だけ）。その前に、{row}の ⑤ を読む（決算を選んでまたぐ検証が済んでいるか・利用者への確かめ）。{files}"), flush=True)
        return None
    if warns and not getattr(args, "warnings_seen", False):
        sys.exit("自社株買いの検証: 点検に ⚠ があるので、計算しない。\n" + "\n".join(warns)
                 + "\nそのまま指令役に見せる。指令役が「進めてよい」と docs/buyback.md 7 章に書いた後だけ --warnings-seen")
    print("自社株買いの検証: 計算する（1 回だけ。数分）", flush=True)
    result = B.study(disc, read, close, rawclose, volume, splits, log=lambda s: print(s, flush=True), prep=prep)
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M") / "buyback.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = B.report(result)
    out.write_text(text, encoding="utf-8")
    B.MARKER.parent.mkdir(parents=True, exist_ok=True)
    B.MARKER.write_text(json.dumps({"date": f"{datetime.now():%Y-%m-%d %H:%M}", "report": str(out), "trials": B.TRIALS, "go": B.GO,
                                    "verdict": result[B.KEY]["verdict"]}, ensure_ascii=False), encoding="utf-8")
    print(text.split("## 2. ")[0].rstrip(), flush=True)
    print(f"\n保存先: {out}（判定は 1 章。2 章は参考）。1 回だけの計算は済んだ（印 {B.MARKER}。消さない・動かし直さない）", flush=True)
    return out


REREAD_SAMPLE = 300                       # reread --check で読んでみる数（全体に散らばるように選ぶ）


def cmd_reread(args) -> None:
    """取ってある本文を、HDD に残してある原本の PDF から読み直す（docs/agents.md 10.7）。サイトには取りに行かない。

    何も付けない: 空の本文だけを読み直す（2026-11-26: 保護つきの PDF を読む部品が無く、本文の 15% が空だった）。
    --all: 原本のある本文を全部、今の読み方で読み直して、変わったものだけ書き直す（読み方を直した後に。古い日本語の文字の作りなど）。
    --refetch: 空で、原本も無い本文を消して、次の収集に取り直させる（利用者の決め 2026-11-26。ここでは、サイトに取りに行かない）。
    --check を付けると、どれも見るだけ（何も書かない・消さない。読んでみるのは REREAD_SAMPLE 件まで）。
    """
    from cfdbot.agents import collector as C

    ir_root = paths(args.root)["disclosures"].parent
    check, everything = bool(getattr(args, "check", False)), bool(getattr(args, "all", False))
    if getattr(args, "refetch", False):
        return _reread_refetch(C, ir_root, check)
    what = "原本のある本文" if everything else "空の本文"
    how = (f"見るだけ（何も書かない）。{what}から {REREAD_SAMPLE:,} 件までを、今の読み方で読んでみる" if check
           else ("原本のある本文を全部、今の読み方で読み直して、変わったものだけ書き直す" if everything
                 else "空の本文を、残してある原本の PDF から読み直して書き直す（文字のある本文には触らない）"))
    print(f"読み直し: {how}。サイトには取りに行かない", flush=True)
    try:
        import pypdf

        print(f"読み直し: 読む部品は pypdf {pypdf.__version__}", flush=True)
    except ImportError:
        pass
    keep_awake()
    try:
        got = (C.reread_all if everything else C.reread_empty)(ir_root, write=not check, limit=REREAD_SAMPLE if check else None,
                                                               log=lambda s: print(s, flush=True))
    except C.PdfPartMissing as e:
        sys.exit(f"読み直し: ⚠ {e}")
    if got["stopped"] == "no_text_place":
        sys.exit("読み直し: ⚠ 本文の置き場所が見えない（外付けの HDD がつながっていない？）。つないでから、同じコマンドで。何も読んでいない")
    if got["stopped"] == "no_pdf_part":
        sys.exit(f"読み直し: ⚠ {C.PDF_PART_HINT}。何も読んでいない")
    if everything:
        print(f"読み直し: 本文 {got['texts']:,} 件（原本がある {got['texts'] - got['no_pdf']:,} 件・原本が無い {got['no_pdf']:,} 件）", flush=True)
        if check:
            print(f"読み直し: 読んでみた {got['tried']:,} 件のうち、読み直すと変わる {got['changed']:,} 件・文字が化けているので空にする {got['blanked']:,} 件・"
                  f"変わらない {got['same']:,} 件・今は読めないので前の本文を残す {got['kept']:,} 件", flush=True)
        else:
            print(f"読み直し: 読んでみた {got['tried']:,} 件のうち、書き直した {got['changed']:,} 件・文字が化けていたので空にした {got['blanked']:,} 件・"
                  f"変わらない {got['same']:,} 件・今は読めないので前の本文を残した {got['kept']:,} 件", flush=True)
        label = "今の読み方で文字が取れない理由"
    else:
        print(f"読み直し: 空の本文 {got['empty']:,} 件（原本がある {got['empty'] - got['no_pdf']:,} 件・原本が無い {got['no_pdf']:,} 件）", flush=True)
        did = "文字が取れた" if check else "書き直した"
        print(f"読み直し: 読んでみた {got['tried']:,} 件のうち、{did} {got['fixed']:,} 件・やはり取れない {got['still']:,} 件", flush=True)
        label = "取れない理由"
    for why, n in got["why"].items():
        print(f"  {label}: {why} {n:,} 件", flush=True)
    if check:
        print("読み直し: 何も書いていない（サイトには取りに行っていない）。書き直すなら、--check を付けずに同じコマンドで", flush=True)
    else:
        print("読み直し: 終わった（サイトには取りに行っていない）。数え直すなら ./cfd agents inventory", flush=True)


def _reread_refetch(C, ir_root: Path, check: bool) -> None:
    """空で、原本も無い本文を消して、次の収集に取り直させる。"""
    got = C.drop_lost_empties(ir_root, write=not check)
    if got["stopped"] == "no_text_place":
        sys.exit("読み直し: ⚠ 本文の置き場所が見えない（外付けの HDD がつながっていない？）。つないでから、同じコマンドで。何も消していない")
    if got["stopped"] == "no_pdf_place":
        sys.exit("読み直し: ⚠ 原本の置き場所（本文のとなりの ir_pdf）が見えない。見えないと、どの空の本文も「原本なし」に見えるので、何も消していない")
    if check:
        print(f"読み直し: 見るだけ。空で、原本も無い本文は {got['lost']:,} 件（消していない）。消すなら、--check を付けずに同じコマンドで", flush=True)
        return
    print(f"読み直し: 空で、原本も無い本文 {got['dropped']:,} 件を消した。取り直しは、毎朝の収集（直近 {DOCS_DAYS} 日の分）と、過去分の取得（それより前の分。"
          f"毎朝の収集が {C.CLEAN_NEED} 日無事になってから・{C.day_limit_text()}）が、いつもの決まりの速さでする。"
          "今、サイトには取りに行っていない", flush=True)


def cmd_status(args) -> None:
    p = paths(args.root)
    for label, key, col in (("情報収集（開示）", "disclosures", "time"), ("IR 評価（点数）", "ir_scores", "date"),
                            ("判断（記録）", "decisions", "date"), ("判断（台帳）", "ledger", "date")):
        if p[key].exists():
            d = pd.read_csv(p[key], usecols=[col], dtype=str)[col]
            print(f"{label}: {len(d):,} 行、{d.min()[:10]}〜{d.max()[:16]}")
        else:
            print(f"{label}: まだ無い")
    ir_root = p["disclosures"].parent
    from cfdbot.agents import collector as C

    print(f"情報収集（本文）: {sum(1 for _ in ir_root.glob('text/*/*.txt')):,} 件、（決算の数字）: {sum(1 for _ in ir_root.glob('xbrl/*/*.csv')):,} 件")
    place = C.text_place(ir_root)
    print(C.text_place_line(place))
    gate = C.gate_line(ir_root, datetime.now())                 # サイトに断られた後の様子（HDD を外している日も出す）
    if gate:
        print(gate)
    on = job_registered("text_history")                         # 過去の本文の自動の取得（Mac でだけ分かる）
    if on is not None:
        print("過去の本文の自動の取得: " + (f"登録してある（毎日 9:00 に、止まっていれば続きを自分で始める。{C.day_limit_text()}。Mac のふたを開けて、電源と HDD につないである間だけ進む。"
                                             "外すのは ./cfd agents schedule --job text_history --off）" if on
                                            else "登録していない（自動にするなら ./cfd agents schedule --job text_history）"))
    lists = sorted((p["root"] / "digest").glob("2*.md"))
    print("読む一覧: " + (f"いちばん新しいのは {lists[-1].stem} の分" if lists else "まだ無い")
          + ("。毎朝の自動は止めてある（data/agents/digest/STOP）" if (p["root"] / "digest" / "STOP").exists() else "。毎朝の収集の後に、自動で作る"))
    if p["disclosures"].exists() and place["ready"]:            # 過去の本文（./cfd agents collect --text-history）の進み具合
        df = C.load_disclosures(p["disclosures"])
        past = df[df["time"] >= HISTORY_FROM]
        past = past[past["time"] < C.history_until(datetime.now())]          # 直近 7 日は毎日の収集の持ち分
        left, miss = len(C.history_jobs(past, ir_root, HISTORY_FROM)), len(set(past["id"]) & C.load_missing(ir_root))
        running = C.history_running(ir_root) is not None
        now = "動いている" if running else "止まっている"
        print(f"過去の本文（{HISTORY_FROM[:7]}〜）: 取ってある {len(past) - left - miss:,} 件・サイトに無い {miss:,} 件・残り {left:,} 件。取得は今: {now}")
        if place["link"]:
            for line in history_outlook(C, ir_root, place, left, running):
                print(line)
    if p["selector"].exists():
        d = pd.read_csv(p["selector"], usecols=[0]).iloc[:, 0]
        print(f"銘柄選定（点数）: {len(d):,} 日、{d.min()[:10]}〜{d.max()[:10]}")
    else:
        print("銘柄選定（点数）: まだ無い")
    reports = sorted(Path(args.out).glob("2*/report.md"))
    print(f"判断の評価（報告書）: {reports[-1] if reports else 'まだ無い'}")


def job_registered(job: str, home: Path | None = None, platform: str | None = None) -> bool | None:
    """自動実行（launchd）の登録ファイルがあるか。Mac でなければ None（確かめられない）。"""
    if (platform or sys.platform) != "darwin":
        return None
    return ((home or Path.home()) / "Library" / "LaunchAgents" / f"{JOBS[job][0]}.plist").exists()


def schedule_state(job: str = "run") -> list[str]:
    """自動実行（launchd）の登録と、最後に動いたときの終わり方。Mac 以外では「確かめられない」と返す。"""
    import os
    import subprocess

    label = JOBS[job][0]
    if sys.platform != "darwin":
        return [f"自動実行（{label}）: この環境は Mac ではないので確かめられない"]
    plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    lines = [f"自動実行の登録ファイル: {'ある' if plist.exists() else '無い（./cfd agents schedule --job ' + job + ' で登録）'}（{plist}）"]
    r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    if r.returncode != 0:
        lines.append(f"launchd: {label} は読み込まれていない")
        return lines
    keep = [t.strip() for t in r.stdout.splitlines() if any(k in t for k in ("runs =", "last exit code", "state ="))]
    lines.append("launchd: " + ("、".join(keep) if keep else "読み込まれている（回数・終わり方の行は無い）"))
    return lines


def cmd_check(args) -> None:
    """台帳の点検と、先のデータの途中経過・止める決まり（docs/agents.md 12 章）。値段・台帳・記録のファイルだけを読む。"""
    from cfdbot.agents import evaluator as E

    p = paths(args.root)
    now = pd.Timestamp.now(tz=JST).tz_localize(None) if not args.now else pd.Timestamp(args.now)
    lines: list[str] = []

    def say(t: str = "") -> None:
        print(t, flush=True)
        lines.append(t)

    ledger = read_ledgers(p)
    say("# 台帳の点検と、先のデータの途中経過")
    say(f"作成: {now:%Y-%m-%d %H:%M}　決まり: docs/agents.md 12 章（結果を見る前に決めたもの）")
    say("\n## 1. 自動実行\n")
    state = schedule_state("run")
    for t in state:
        say(f"- {t}")
    log = p["root"] / "run.log"
    if log.exists():
        mt = pd.Timestamp(log.stat().st_mtime, unit="s", tz="UTC").tz_convert(JST).tz_localize(None)
        tail = [t for t in log.read_text(encoding="utf-8", errors="replace").splitlines() if t.strip()][-3:]
        say(f"- 記録（{log}）の最後の書き込み: {mt:%Y-%m-%d %H:%M}")
        for t in tail:
            say(f"  - {t[:160]}")
    else:
        say(f"- 記録（{log}）が無い。自動実行がまだ一度も動いていないか、登録の前")
    steps = run_timeline(log)
    say(f"- 最後の自動実行の時刻: {timeline_text(steps)}")
    if any("state = running" in t for t in state):
        say("- **今、動いている途中**（回線がつながるのを待っていることもある: 上の記録の最後の行）。止めない・`./cfd update` もしない。"
            "終わってから、もう一度見る（ふつうは 10 分ほど。回線を待っているときは 15:15 ごろまで）")
    elif steps and steps[-1][0] != "終わり":
        cnt = E.counted_rows(ledger)
        wrote = pd.to_datetime(cnt.loc[cnt["date"] == steps[0][1].normalize(), "decided_at"]) if len(cnt) else pd.Series(dtype="datetime64[ns]")
        if len(wrote):
            say(f"- 最後の自動実行は「{steps[-1][0]}」の後で止まったが、その日の判断は台帳に入っている（{wrote.max():%H:%M} に書いた。後から手で動かした分など）")
        else:
            say(f"- **⚠ 最後の自動実行は「{steps[-1][0]}」の後で止まった（「終わり」が無い）。その日の台帳は書かれていない。"
                "理由は上の記録の最後の行**（部品が無いなら `./cfd update`）")

    try:
        _, close = record_prices(Path(args.data))
    except SystemExit:
        close = pd.DataFrame()
    cal = close.index if len(close) else pd.DatetimeIndex([])
    h = E.ledger_health(ledger, cal, now)
    say("\n## 2. 台帳\n")
    if not h["rows"]:
        say(f"- 台帳（{p['ledger']}・{p['ledger_extra'].name}）がまだ無い。平日の 13:05 の自動実行か `./cfd agents run --prices` で書かれる")
    else:
        say(f"- {h['rows']:,} 行。先の判断として数える日（その日の 15:25 より前に書いた日）: {h['counted_days']} 日"
            f"（{h['first']:%Y-%m-%d}〜{h['last']:%Y-%m-%d}）。最後に書いた時刻: {h['last_written']}" if h["first"] is not None
            else f"- {h['rows']:,} 行あるが、15:25 より前に書いた日が無い（先の判断として数える日は 0）")
        if h["missing"]:
            say(f"- **抜けた営業日 {len(h['missing'])} 日**: " + "、".join(f"{d:%m-%d}" for d in h["missing"][:15])
                + ("…" if len(h["missing"]) > 15 else "") + "（Mac が眠っていた・Yahoo が取れなかった など。その日は買わなかったことになる）")
        else:
            say("- 抜けた営業日: 無し")
        if h["missing_weekdays"]:
            say(f"- 値段のデータより後で、書かれていない平日 {len(h['missing_weekdays'])} 日: "
                + "、".join(f"{d:%m-%d}" for d in h["missing_weekdays"][:10]) + "（祝日を含むかもしれない。値段の取り直しが止まっている可能性）")
        if h["late"]:
            say("- 15:25 より後に書いた日（数えない）: " + "、".join(f"{d:%Y-%m-%d}" for d in h["late"][:10]))
        say("- 13:00 より前に書いた日（その日の開示の締めより前）: "
            + ("**⚠ " + "、".join(f"{d:%Y-%m-%d}" for d in h["early"][:10]) + "**（指令役に見せる。docs/agents.md 12.2）" if h["early"] else "無し"))
        for b, v in h["books"].items():
            say(f"- 帳 {b}: {v['days']} 日（{v['first']:%Y-%m-%d}〜）、1 日平均 {v['names_per_day']:.1f} 銘柄")
        if len(close) and "ticker" in ledger:
            gone = sorted(set(ledger["ticker"].dropna().astype(str)) - set(close.columns))
            say("- 値段の無い銘柄（台帳にあるのに、今の値段にも控えにも無い。docs/agents.md 12.7）: "
                + ("、".join(gone[:20]) + ("…" if len(gone) > 20 else "") if gone else "無し"))

    say("\n## 3. 先のデータの途中経過と、止める決まり\n")
    if not len(close) or not h["counted_days"]:
        say("- まだ計算できない（値段か、数える日のある台帳が無い）")
    else:
        cc = E.returns(close)
        sigma_w = float("nan")
        if p["selector"].exists():
            hist = wide(p["selector"]).reindex(index=close.index, columns=close.columns).to_numpy(dtype=float)
            sigma_w = E.history_sigma(E.top_k(hist, E.TOP_SHARE, E.MIN_VALID), cc)
        say("全銘柄の平均との差（年率）。コスト前が止める決まりに使う数字。コスト後は往復 0.10%（判定に使ったものと同じ）。")
        say("\n| 帳 | 始まり | 数えた日 | コスト前 | コスト後 | 1 日の入れ替え | 月の数 | 今の月ごとの t | 判定 |")
        say("|---|---|---|---|---|---|---|---|---|")
        watch = None
        for b in E.FORWARD_BOOKS:
            r = E.forward_book(ledger, b, cc)
            if r is None:
                say(f"| {b} | – | 0 | – | – | – | – | – | まだ記録が無い |")
                continue
            cs = E.forward_cusum(r, sigma_w) if b == "selector" else None
            watch = cs if b == "selector" else watch
            say(f"| {b} | {r['start']:%Y-%m-%d} | {r['days']} | {pct(r['gross_ann'])} | {pct(r['net_ann'])} | {pct(r['turnover'], 0)} | "
                f"{r['months']} | {f2(r['t'])} | {E.forward_verdict(r, b, cs)} |")
        say("")
        if watch is not None:
            say(f"- 毎週の見張り（M2 の帳、累積和）: {watch['weeks']} 週、今の累積和 {watch['last']:.2f}・これまでの最大 {watch['max']:.2f}"
                f"（閾値 {E.CUSUM_H}。週の差の標準偏差は {E.SIGMA_FROM[:7]}〜{E.SIGMA_TO[:7]} の記録から {watch['sigma_w']:.4%}）")
        elif p["selector"].exists():
            say("- 毎週の見張り: 過去の記録から値動きの大きさを測れなかった（値段か銘柄選定の点数が足りない）")
        say(f"- 判定は {', '.join(str(n) for n in E.LOOK_DAYS)} 日の時点（その日までの損益）だけで行う。その間の数字は途中経過で、見て何かを変えることはしない")
        say(f"- 閉じる: M2（selector）か E1 の帳の、コスト前の月ごとの t が {E.STOP_T} 未満。または M2 の帳の毎週の見張りが閾値 {E.CUSUM_H} を超えた")
        say("- お金を入れる判断は、この台帳だけでは決めない（docs/survivorship.md の判定と、測ったコストを合わせてから。金額を増やすのは、台帳が "
            + "・".join(f"{b} {n} 日" for b, n in E.MIN_RECORD_DAYS.items()) + " を超えてから。docs/agents.md 12.4）")
    out = Path(args.out) / "check"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{now:%Y%m%d-%H%M}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n保存先: {path}")


# --------------------------------------------------------------------------- 日本株の予行演習（docs/stocks_live.md）
def norm_ticker(t: str) -> str:
    t = str(t).strip().upper()
    return t if "." in t else f"{t}.T"


def e1_closed_reason(p: dict, close: pd.DataFrame, data: Path | None = None) -> str | None:
    """E1 の帳が 12.3 で閉じていれば、その判定の文。計算できなければ None（止める理由にはしない）。

    data を渡せば、./cfd agents check と同じ控えを足した値段で判定する（docs/agents.md 12.7）。控えが読めなければ close で。
    """
    from cfdbot.agents import evaluator as E

    try:
        ledger = read_ledgers(p)
        if ledger.empty:
            return None
        rc = close
        if data is not None:
            try:
                _, rc = record_prices(data)
            except (Exception, SystemExit):  # noqa: BLE001
                rc = close
        v = E.forward_verdict(E.forward_book(ledger, "e1", E.returns(rc)), "e1")
        return v if v.startswith("閉じる") else None
    except Exception:  # noqa: BLE001
        return None


def show_rows(rows: pd.DataFrame | list[dict], cfg: dict, now: pd.Timestamp, say) -> None:
    from cfdbot.agents import live as L

    df = pd.DataFrame(rows)
    if df.empty:
        return
    dl = L.deadline_ts(cfg, now.normalize())
    left = f"（あと {(dl - now).total_seconds() / 60:.0f} 分）" if dl is not None and dl > now else ""
    say(f"出す時刻: {L.TARGET_TIME} までを目安に、遅くとも {cfg.get('deadline') or L.RULE_DEADLINE}{left}（公式の締めは {L.OFFICIAL_CUTOFF}）。"
        "S 株・成行・期間は当日中。**預り区分は「特定」**。送信の前に、銘柄の番号・買いか売りか・株数をこの一覧と見比べる。"
        "受注停止で出せなかったら --status 受注停止")
    for side, title in (("売り", "売る（5 営業日たった株）"), ("買い", "買う（E1）"), ("延長", "売らずに持ち続ける（また E1 が出た）"),
                        ("買わない", "買わない（理由）"), ("なし", "注文なし")):
        g = df[df["side"] == side]
        if not len(g):
            continue
        say(f"\n## {title}\n")
        for r in g.itertuples():
            name = f" {r.name}" if isinstance(r.name, str) and r.name else ""
            if side == "買い":
                mark = L.core_mark(getattr(r, "reason", ""))
                say(f"- {r.ticker}{name} **{int(r.shares)} 株**（前の営業日の終値 {float(r.prev_close):,.0f} 円 → 約 {int(r.shares) * float(r.prev_close):,.0f} 円。"
                    f"売る日の目安 {pd.Timestamp(r.due):%m-%d}" + (f"。E1 の印: {mark}" if mark else "") + "）")
            elif side == "売り":
                say(f"- {r.ticker}{name} **{int(r.shares)} 株**" + (f"（{r.note}）" if isinstance(r.note, str) and r.note else ""))
            elif side == "延長":
                say(f"- {r.ticker}{name} {int(r.shares)} 株。注文は出さない。売る日の目安を {pd.Timestamp(r.due):%m-%d} にする")
            elif side == "買わない":
                say(f"- {r.ticker}{name}: {r.note}")
            else:
                say(f"- {r.reason}")


def cmd_orders(args) -> None:
    """日本株の少額の本番（予行演習）の、今日の注文の一覧・約定の記録・報告（docs/stocks_live.md）。注文は出さない。"""
    from cfdbot.agents import live as L

    p = paths(args.root)
    files = L.LiveFiles(p["root"] / "live")
    now = pd.Timestamp.now(tz=JST).tz_localize(None) if not args.now else pd.Timestamp(args.now)
    today = now.normalize()
    if args.import_csv:
        print("未対応: SBI の約定履歴の CSV の形は、最初の実物を見てから作る（docs/stocks_live.md 6 章）。それまでは --fill で 1 件ずつ書く")
        return
    if args.setup:
        orders_setup(args, files, now)
        return
    if args.notify_test:                                  # 予行演習の設定の前でも試せる
        title, text = "株の予行演習（知らせの試し）", "この知らせが iPhone に届けば、設定はできています（docs/stocks_live_daily.md の 5 章）"
        for kind, ok, detail in notify_send(files, title, text):
            print(f"知らせ（{kind}）: {detail}")
        return
    cfg = files.config()
    if cfg is None:
        sys.exit("予行演習の設定がまだ無い。始めると決めたら: ./cfd agents orders --setup --equity 300000（docs/stocks_live.md 3.1・9 章）")
    try:
        _, close = prices(Path(args.data))
    except pd.errors.EmptyDataError:                      # 書きかけで 0 バイトになったファイル
        close = pd.DataFrame()
    if not len(close.index):
        sys.exit("値段の表（jp_close.csv）に 1 行も無い。売る日を数えられないので止める。値段を取り直してから（./cfd agents run --prices）")
    cal = L.calendar(close.index, today)
    if args.void:
        if str(args.void) not in set(files.fills(include_voided=True)["id"].astype(str)):
            sys.exit(f"番号 {args.void} の約定の行が無い（--report か fills.csv の id の列で確かめる）")
        files.append(files.fills_path, [{"id": files.next_fill_id(), "recorded_at": f"{now:%Y-%m-%d %H:%M:%S}", "mode": cfg.get("mode", "dry"),
                                         "date": today, "voids": str(args.void), "memo": args.memo or "取り消し"}], L.FILL_COLUMNS)
        print(f"番号 {args.void} の約定の行を取り消した（元の行は消さずに残る）。正しい行は --fill で書き足す")
        return
    plan, fills = files.plan(), files.fills()
    mode = cfg.get("mode", "dry")
    ev = L.events(mode, plan, fills, close)
    lots = L.open_lots(ev, plan, fills, mode, cal)
    if args.fill:
        orders_fill(args, files, cfg, plan, lots, now)
        return
    if args.report:
        orders_report(args, p, files, cfg, plan, fills, ev, lots, close, cal, now)
        return

    r = orders_today(p, files, cfg, close, cal, now, sells_only=args.sells_only, data=Path(args.data))
    if args.notify or r["stop_placed"]:
        send_notice(files, cfg, r["rows"], now, force=True, stop_placed=r["stop_placed"])


def orders_today(p: dict, files, cfg: dict, close: pd.DataFrame, cal, now: pd.Timestamp, e1_override: pd.DataFrame | None = None,
                 decided_override: str | None = None, source: str = "台帳", sells_only: bool = False, say=None,
                 data: Path | None = None) -> dict:
    """今日の注文の一覧（止める決まりの確認 → 書いてあれば表示 → 無ければ作って plan.csv に書き足す）。

    e1_override を渡せば、台帳の E1 の行の代わりにそれを使う（13:05 の自動実行が先に作った E1 の一覧。同じ作り・同じ入力）。
    返り値: rows（今日の行）・written（今書いたか）・judged（判断があったか）。
    """
    from cfdbot.agents import live as L

    lines: list[str] = []

    def out(t: str = "") -> None:
        (say or print)(t)
        lines.append(t)

    today = now.normalize()
    plan, fills = files.plan(), files.fills()
    mode = cfg.get("mode", "dry")
    ev = L.events(mode, plan, fills, close)
    lots = L.open_lots(ev, plan, fills, mode, cal)
    label = "本物" if mode == "real" else "空運転（注文は出さない）"
    out(f"# 今日（{today:%Y-%m-%d}）の株の注文（予行演習・{label}）\n")
    res = {"rows": [], "written": False, "judged": False, "lines": lines, "stop_placed": None}
    if today.weekday() >= 5:
        out("今日は土日。注文は無い")
        return res
    if not len(close.index):          # 値段の表に 1 行も無い: 営業日を数えられず、売る日がずれる。一覧も止める決まりも数えない
        out("**値段の表が空**（1 行も無い）。売る日を数えられないので、今日の一覧は作らない。値段を取り直してからもう一度（./cfd agents run --prices）")
        return res
    stop = files.stop_reason()
    cash, equity = L.cash_and_equity(float(cfg["equity_jpy"]), ev, lots, close)
    errs = L.mistakes(mode, plan, fills, lots, cal, today)
    rt = L.round_trips(fills, plan, files.refs(), close, cal) if mode == "real" else None
    gaps, pday = files.gaps(), L.price_day(close, today)   # 持っている株の値段が無かった日を書き留める（3.3 の「2 営業日続けて」を数えるため。追記だけ）
    files.append(files.gaps_path, [{"date": pday, "ticker": t} for t in L.no_price_today(lots, close, today)   # 日は「値段の表の最後の行の日」
                                   if not (len(gaps) and ((gaps["date"] == pday) & (gaps["ticker"] == t)).any())], L.GAP_COLUMNS)
    gap_n = L.gap_days(files.gaps(), lots, close, cal, today)
    hits = L.stop_checks(cfg, (cash, equity), errs, lots, close, cal, today, e1_closed_reason(p, close, data), rt, gap_n)
    if hits and mode == "real" and not stop:
        files.place_stop("・".join(hits), now)
        stop = files.stop_reason()
        res["stop_placed"] = "・".join(hits)
        out("**止める決まりに当たったので STOP を置いた**: " + "・".join(hits) + "\n")
    elif hits and mode != "real":
        out("（空運転なので STOP は置かない。本物なら止める）: " + "・".join(hits) + "\n")
    elif hits:
        out("止める決まりに当たっているもの（STOP はもうある）: " + "・".join(hits) + "\n")
    watch = L.price_watch(lots, close, today, gap_n)
    if watch:
        out("（まだ止めない。見ておくこと）: " + "・".join(watch) + "\n")
    if stop:
        out(f"**STOP がある**（{stop}）。新しく買わない。持っている株は予定の日に売る。消すのは利用者がはっきり頼んだときだけ\n")
    done = plan[(plan["mode"] == mode) & (plan["date"] == today)] if len(plan) else plan
    if len(done):
        out(f"今日の一覧は {done['written_at'].iloc[0]} にもう書いてある（同じ日は二度書かない）。書いた内容:\n")
        show_rows(done, cfg, now, out)
        res.update(rows=done.to_dict("records"), judged=True)
    else:
        if e1_override is not None:
            e1, decided, judged = e1_override, decided_override, True
        else:
            ex = pd.read_csv(p["ledger_extra"], dtype={"ticker": str}) if p["ledger_extra"].exists() else pd.DataFrame()
            day_rows = ex[pd.to_datetime(ex["date"].astype(str).str[:10]) == today] if len(ex) else ex
            judged = len(day_rows) > 0
            e1 = day_rows[day_rows["book"] == "e1"][["ticker", "name", "reason"]] if judged else None
            decided = str(day_rows["decided_at"].max()) if judged else None
        names = dict(zip(plan["ticker"], plan["name"])) if len(plan) else {}
        rows = L.make_plan(today, now, cfg, e1, decided, close, cal, lots, cash, stop, names=names, source=source)
        if judged or sells_only:
            files.append(files.plan_path, rows, L.PLAN_COLUMNS)
            out(f"判断の時刻 {decided}（{source}）。一覧を {files.plan_path} に書き足した\n" if judged else
                "今日の判断が無いので、売りだけの一覧を書き足した（この日は後から買いを足さない）\n")
        else:
            out("今日の判断（13:05 の自動実行）がまだ台帳に無い。書かれた後にもう一度（売りだけ先に書くなら --sells-only）。いまの見込み:\n")
        show_rows(rows, cfg, now, out)
        res.update(rows=rows, written=bool(judged or sells_only), judged=judged)
    x = float(cfg["equity_jpy"])
    at_cost = L.valued_at_cost(lots, close)
    out(f"\n記録上の資産 {equity:,.0f} 円（入れた金額 {x:,.0f} 円の {equity / x:.1%}。{L.DD_STOP:.0%} を下回ったら止める）、現金 {cash:,.0f} 円、"
        f"持っている株 {len(lots)} 銘柄" + (f"（うち {'・'.join(at_cost)} は値段が表に無いので、買った値段で数えた）" if at_cost else ""))
    rec = L.recent_mistakes(errs, cal, today)
    if rec:
        out(f"直近 {L.ERR_WINDOW} 営業日の誤り {len(rec)} 回（{L.ERR_MAX} 回で止める）: " + "、".join(f"{d:%m-%d} {t}" for d, t in rec))
    return res


def notify_send(files, title: str, text: str) -> list[tuple[str, bool, str]]:
    """知らせを送る（設定 ~/.bunkoko/notify.json が無ければ送らない）。結果は data/agents/live/notify.log にも書く。"""
    from cfdbot import notify as N

    return N.notify(title, text, record=files.root / "notify.log")


def send_notice(files, cfg: dict, rows, now: pd.Timestamp, force: bool = False, stop_placed: str | None = None) -> None:
    """今日の一覧を iPhone に知らせる。注文の無い日は、設定で send_empty が true のときだけ（force なら送る）。
    stop_placed（今 STOP を置いた理由）があれば、注文が無くても送り、本文の頭に理由を書く。"""
    from cfdbot import notify as N
    from cfdbot.agents import live as L

    settings, why = N.load_settings()
    if settings is None:
        print(f"知らせ: {why}", flush=True)
        return
    title, text, has = L.notice_text(rows, cfg, now)
    if stop_placed:
        title = f"株の予行演習（止まりました）{now:%m/%d}"
        why = stop_placed.replace("。利用者に相談する", "").replace(".T ", " ").replace("一覧から外れた", "値段を取る銘柄の一覧から外れた")
        text = (f"止める決まりに当たったので、新しく買うのを止めました（STOP）: {why}\n"
                "持っている株は予定の日に売ります。Claude に「予行演習の様子は？」と聞いてください\n" + text)
    if not (has or force or stop_placed or settings.get("send_empty")):
        print("知らせ: 今日は出す注文が無いので送らない（send_empty が false）", flush=True)
        return
    for kind, ok, detail in N.notify(title, text, settings=settings, record=files.root / "notify.log"):
        print(f"知らせ（{kind}）: {detail}{'' if ok else '。一覧は plan.csv に書いてある'}", flush=True)


def orders_setup(args, files, now: pd.Timestamp) -> None:
    from cfdbot.agents import live as L

    cfg = files.config()
    if args.real:
        if cfg is None:
            sys.exit("先に --setup --equity で空運転を始める")
        if cfg.get("mode") == "real":
            print(f"もう本物で動いている（{cfg.get('started')} から）")
            return
        st = L.dry_run_status(files.plan(), cfg)
        if not st["ok"]:
            sys.exit("まだ本物にできない（docs/stocks_live.md 4.5）: " + "・".join(st["reasons"]))
        cfg.update(mode="real", started=f"{now:%Y-%m-%d}")
        files.save_config(cfg)
        print(f"本物に切り替えた（{now:%Y-%m-%d}。入れた金額 {cfg['equity_jpy']:,} 円。これから先は金額を変えない）")
        return
    if args.equity is not None and not (L.EQUITY_RANGE[0] <= args.equity <= L.EQUITY_RANGE[1]):
        sys.exit(f"金額は {L.EQUITY_RANGE[0]:,}〜{L.EQUITY_RANGE[1]:,} 円（docs/stocks_live.md 3.1）")
    if args.deadline is not None:
        try:
            h, m = (int(v) for v in args.deadline.split(":"))
            assert 9 <= h <= 15 and 0 <= m < 60
        except Exception:  # noqa: BLE001
            sys.exit("注文の締めは 13:50 のように書く")
        if pd.Timestamp(f"2000-01-01 {args.deadline}") > pd.Timestamp(f"2000-01-01 {L.OFFICIAL_CUTOFF}"):
            sys.exit(f"S 株でその日の終値になるのは {L.OFFICIAL_CUTOFF} までの注文（docs/stocks_live.md 4.1）。決まりは {L.RULE_DEADLINE}")
    exclude = None if args.exclude is None else [norm_ticker(x) for x in str(args.exclude).replace("、", ",").split(",") if x.strip()]
    if cfg is None:
        cfg = {"equity_jpy": int(args.equity or L.DEFAULT_EQUITY), "mode": "dry", "started": None, "deadline": args.deadline,
               "form": L.FORM, "max_names": L.MAX_NAMES, "exclude": exclude or [], "created": f"{now:%Y-%m-%d %H:%M}"}
    else:
        if args.equity is not None and int(args.equity) != int(cfg["equity_jpy"]):
            if cfg.get("mode") == "real":
                sys.exit("本物を始めた後は金額を変えない（docs/stocks_live.md 3.1・3.3）")
            cfg["equity_jpy"] = int(args.equity)
        if args.deadline is not None:
            cfg["deadline"] = args.deadline
        if exclude is not None:
            cfg["exclude"] = exclude
    files.save_config(cfg)
    if cfg.get("deadline") and pd.Timestamp(f"2000-01-01 {cfg['deadline']}") < pd.Timestamp(f"2000-01-01 {L.EARLIEST_DEADLINE}"):
        print(f"**注意**: 受付の終わり {cfg['deadline']} は {L.EARLIEST_DEADLINE} より前なので、13:05 の判断の後に {L.MARGIN_MIN} 分の余裕が取れず、"
              "買える日が無い。形を変えるなら別に事前登録する（docs/stocks_live.md 4.1）")
    print(f"予行演習の設定: {files.config_path}（{'本物' if cfg['mode'] == 'real' else '空運転'}、入れる金額 {cfg['equity_jpy']:,} 円、"
          f"1 日に買うのは {L.daily_budget(cfg['equity_jpy']):,} 円・{L.MAX_NAMES} 銘柄まで、注文の締め {cfg.get('deadline') or '未記入'}、"
          f"予行演習の外で持っている株 {', '.join(cfg.get('exclude', [])) or 'なし'}）")


def orders_fill(args, files, cfg: dict, plan: pd.DataFrame, lots: dict, now: pd.Timestamp) -> None:
    from cfdbot.agents import live as L

    if cfg.get("mode") != "real":
        sys.exit("空運転の間は約定を書かない（本物は --setup --real の後）")
    ticker, side, shares, price = args.fill
    ticker, side = norm_ticker(ticker), L.SIDES.get(side.strip().lower(), L.SIDES.get(side.strip()))
    if side is None:
        sys.exit("向きは 買い か 売り（buy / sell）")
    try:
        shares, price = int(shares), float(price)
    except ValueError:
        sys.exit("株数は整数、値段は数（例: 3 2850.5）")
    day = pd.Timestamp(args.on).normalize() if args.on else now.normalize()
    status = args.status
    if status == "約定" and (shares <= 0 or price <= 0):
        sys.exit("約定なら株数と値段が要る（約定しなかったなら --status 不成立）")
    err, stop_now = L.check_fill(cfg, plan, lots, day, ticker, side, shares, price, status, args.at, files.stop_reason(), files.fills())
    err = "、".join(e for e in (err, args.error or "") if e)
    fid = files.next_fill_id()
    files.append(files.fills_path, [{"id": fid, "recorded_at": f"{now:%Y-%m-%d %H:%M:%S}", "mode": "real", "date": day, "ticker": ticker, "side": side,
                                     "shares": shares, "price": price, "fee_yen": float(args.fee or 0), "status": status, "at": args.at,
                                     "error": err, "voids": None, "memo": args.memo}], L.FILL_COLUMNS)
    print(f"書き足した（番号 {fid}）: {day:%Y-%m-%d} {ticker} {side} {shares} 株 {price:,.2f} 円 手数料 {float(args.fee or 0):,.0f} 円（{status}・{args.at}）")
    if err:
        print(f"**誤り**: {err}（docs/stocks_live.md 3.2。直近 {L.ERR_WINDOW} 営業日に {L.ERR_MAX} 回で止める）")
    if stop_now:
        files.place_stop(f"1 回の誤りで大きすぎる約定（{ticker} {shares} 株 {price:,.0f} 円）", now)
        print("**すぐ STOP を置いた**。その株は次に約定できる時点で売る（docs/stocks_live.md 3.2）")


def orders_report(args, p: dict, files, cfg: dict, plan, fills, ev, lots: dict, close, cal, now: pd.Timestamp) -> None:
    from cfdbot.agents import live as L

    today = now.normalize()
    mode = cfg.get("mode", "dry")
    lines: list[str] = []

    def say(t: str = "") -> None:
        print(t, flush=True)
        lines.append(t)

    say("# 日本株の予行演習の様子")
    say(f"作成: {now:%Y-%m-%d %H:%M}　決まり: docs/stocks_live.md（始める前に決めたもの）\n")
    say("## 1. 設定と止める決まり\n")
    x = float(cfg["equity_jpy"])
    say(f"- {'本物（' + str(cfg.get('started')) + ' から）' if mode == 'real' else '空運転'}。入れた金額 {x:,.0f} 円、1 日に買うのは "
        f"{L.daily_budget(x):,.0f} 円・{L.MAX_NAMES} 銘柄まで、注文の締め {cfg.get('deadline') or '未記入'}、"
        f"予行演習の外で持っている株 {', '.join(cfg.get('exclude', [])) or 'なし'}")
    stop = files.stop_reason()
    say(f"- STOP: {'ある（' + stop + '）' if stop else '無い'}")
    say(f"- 最後の自動実行の時刻（一覧が書けるまで）: {timeline_text(run_timeline(p['root'] / 'run.log'))}")
    nlog = files.root / "notify.log"
    if nlog.exists():
        last = [x for x in nlog.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][-3:]
        say("- 最後の知らせ: " + " / ".join(x.replace("\t", " ")[:120] for x in last))
    else:
        say("- 知らせ: まだ送っていない（設定は ~/.bunkoko/notify.json。docs/stocks_live_daily.md の 5 章）")
    days = sorted(set(plan.loc[plan["source"] == "先に作った E1 の一覧", "date"])) if len(plan) and "source" in plan else []
    bad = [d for d in days if e1_mismatch(p, plan[plan["date"] == d], d)]
    if days:
        say(f"- 先に作った E1 の一覧と台帳の E1 の帳が違った日: {len(bad)} 日（{len(days)} 日のうち）" + ("".join(f" {d:%m-%d}" for d in bad)))
    cash, equity = L.cash_and_equity(x, ev, lots, close)
    at_cost = L.valued_at_cost(lots, close)
    say(f"- 記録上の資産 {equity:,.0f} 円（{equity / x:.1%}。{L.DD_STOP:.0%} を下回ったら止める）、現金 {cash:,.0f} 円"
        + (f"（{'・'.join(at_cost)} は値段が表に無いので、買った値段で数えた）" if at_cost else ""))
    errs = L.mistakes(mode, plan, fills, lots, cal, today)
    rec = L.recent_mistakes(errs, cal, today)
    say(f"- 直近 {L.ERR_WINDOW} 営業日の誤り {len(rec)} 回（{L.ERR_MAX} 回で止める）" + ("".join(f"\n  - {d:%m-%d} {t}" for d, t in rec)))
    gap_n = L.gap_days(files.gaps(), lots, close, cal, today)
    hits = L.stop_checks(cfg, (cash, equity), errs, lots, close, cal, today, e1_closed_reason(p, close, Path(args.data)),
                         L.round_trips(fills, plan, files.refs(), close, cal) if mode == "real" else None, gap_n)
    say("- 止める決まりに当たっているもの: " + ("・".join(hits) if hits else "無し"))
    watch = L.price_watch(lots, close, today, gap_n)
    if watch:
        say("- まだ止めないが、見ておくこと: " + "・".join(watch))
    say("\n## 2. 持っている株\n")
    if not lots:
        say("- 無し")
    for lot in sorted(lots.values(), key=lambda v: v.due):
        late = L.bdays_after(cal, lot.due, today)
        gap = L.price_gap(close, lot.ticker, today)
        say(f"- {lot.ticker} {lot.shares} 株（{lot.buy_date:%m-%d} に買った。売る日 {lot.due:%m-%d}" + (f"、{late} 営業日遅れ" if late else "")
            + (f"。**{gap}**" if gap else "") + "）")
    say("\n## 3. 空運転の進み具合（本物に切り替える条件。docs/stocks_live.md 4.5）\n")
    st = L.dry_run_status(plan, cfg)
    say(f"- 空運転の日 {st['days']} 日（{L.DRY_MIN_DAYS} 日以上）、E1 の行 {st['e1_rows']} 行（{L.DRY_MIN_ROWS} 行以上。{st['e1_days']} 日分）")
    say(f"- 受付の終わりの {L.MARGIN_MIN} 分前までに一覧を作れた日: {pct(st['margin_share'], 0)}（{L.DRY_MARGIN_SHARE:.0%} 以上）。"
        f"台帳の判断がその時刻までに書かれていた日: {pct(st['decided_share'], 0)}")
    say("- " + ("条件を満たした（本物にするのは利用者がはっきり頼んだときだけ: --setup --real）" if st["ok"] else "まだ: " + "・".join(st["reasons"])))
    say("\n## 4. コスト（c*）の途中経過（docs/stocks_live.md 5 章）\n")
    if mode != "real":
        say("- 本物を始めてから数える")
    else:
        if not args.no_fetch:
            try:
                for m in L.update_refs(files, fills, plan, today, now, cal):
                    say(f"- {m}")
            except Exception as e:  # noqa: BLE001
                say(f"- 基準の値段を取れなかった（{type(e).__name__}: {str(e)[:100]}）。次の回にまた取る")
        rt = L.round_trips(fills, plan, files.refs(), close, cal)
        cs = L.c_star(rt)
        say(f"- 出した買いの注文 {cs['orders']} 回（約定 {cs['filled']}・不成立 {cs['unfilled']}。不成立のうち、その日に +{L.LIMIT_UP_DAY:.0%} 以上"
            f"上がっていたもの {cs['limit_up']}）。決めるのは {L.FIX_ORDERS} 回が片づいたとき")
        say(f"- 往復が済んで計算できたもの {int(rt['c'].notna().sum()) if len(rt) else 0} 回。外したもの {int((rt['excluded'] != '').sum()) if len(rt) else 0} 回")
        if cs["fixed"]:
            say(f"- **決める時点に届いた**（最初の {cs['k']} 回）: c* = **{cs['c_star']:.3%}**（{cs['rule']}）。往復 {cs['n']} 回の平均 {cs['mean']:.3%}・"
                f"標準誤差 {cs['se']:.3%}、不成立 {cs['nf']} 回（{cs['p_nf']:.1%}）")
            say(f"- docs/agents.md 6 章の「往復 0.10% 以内」: コスト＋時刻のずれ {cs['c6']:.3%} → {'満たす' if cs['ok6'] else '満たさない（お金を入れない）'}"
                f"（時刻のずれの平均 {cs['mean_t']:.3%}）")
            say("- この値を docs/stocks_live.md 10 章に書き写す。後から数が増えても計算し直さない")
        elif cs["gave_up"]:
            say(f"- {L.GIVE_UP_ORDERS} 回でも往復が {L.MIN_ROUNDTRIPS} 回に届かなかった。c* は決めない（判定は 0.10%。6 章の条件は満たされない）")
        else:
            say(f"- まだ決めない。途中の数字（見て何も変えない）: 平均 {pct(cs['mean_now'], 3)}・標準誤差 {pct(cs['se_now'], 3)}")
        say("- J-Quants（12 週間遅れの公式の値）との照らし合わせは、後から別に行う（docs/stocks_live.md 5.1）")
    out = Path(args.out) / "live"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{now:%Y%m%d-%H%M}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n保存先: {path}")


def make_plist(root: Path, log: Path, job: str = "run") -> dict:
    """run: 平日の 13:05 に、その日の寄りまでの値段と 13:00 までの開示で判断し、台帳に書き足す。collect: 毎日 8:00 に開示・本文・数字を集める。
    text_history: 毎日 9:00 に、過去の本文の続きを取る（動いていれば何もしない。記録は、手で始めるときと同じ data/agents/text_history.log）。"""
    label, command, when, _ = JOBS[job]
    return {"Label": label, "ProgramArguments": [str(root / "cfd")] + command, "WorkingDirectory": str(root),
            "StartCalendarInterval": when, "StandardOutPath": str(log), "StandardErrorPath": str(log),
            "EnvironmentVariables": {"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"}}


def cmd_schedule(args) -> None:
    import os
    import plistlib
    import subprocess

    if sys.platform != "darwin":
        raise SystemExit("自動実行の登録は Mac だけ（launchd）。他では cron などで同じコマンドを動かす")
    label, _, _, what = JOBS[args.job]
    uid, plist = os.getuid(), Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"], capture_output=True)
    if args.off:
        plist.unlink(missing_ok=True)
        print(f"自動実行（{what}）を外した")
        return
    log = ROOT / paths(args.root)["root"] / f"{args.job}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    with open(plist, "wb") as f:
        plistlib.dump(make_plist(ROOT, log, args.job), f)
    r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"launchctl に断られた: {r.stderr.strip()}")
    print(f"{what} を動かすよう登録した（記録: {log}）。Mac が眠っていた場合は、起きたときに動く")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["collect", "ir", "select", "decide", "evaluate", "run", "status", "schedule", "earnings", "extra",
                                        "check", "orders", "manual", "premium", "shap", "rank", "residual", "series", "inventory", "reread", "digest", "textml", "preearn", "buyback"])
    p.add_argument("--fetch", action="store_true",
                   help="extra: 先に出来高・終値・株式分割を Yahoo から取る（1 秒に 1 社。取得済みは飛ばす）。buyback: 出来高の表を取り直す（別の置き場所へ。古い分だけ取り直す）")
    p.add_argument("--reuse", action="store_true", help="extra: 入力を足した銘柄選定の点数が書いてあれば、学び直さずに使う")
    p.add_argument("--off", action="store_true", help="schedule: 自動実行を外す")
    p.add_argument("--check", action="store_true",
                   help="reread: 見るだけ（一部を原本から読んでみて数える。何も書かない・消さない）。textml・preearn・buyback: 計算の前の点検だけ（年ごとの数と期間。成績は出さない）")
    p.add_argument("--warnings-seen", action="store_true", help="textml・preearn・buyback: 点検の ⚠ を指令役が見て「進めてよい」と文書（docs/ir_text.md 6 章・docs/pre_earnings.md 8 章・docs/buyback.md 7 章）に書いた後だけ付ける")
    p.add_argument("--date", help="digest: どの日の開示の一覧か（YYYY-MM-DD。言わなければ、開示がそろっている、いちばん新しい日）")
    p.add_argument("--auto", action="store_true",
                   help="自動実行から呼ぶとき。digest: 一覧のまだ無い日（直近 7 日のそろった日）の分を作る。collect --text-history: 数えがあと 1 日なら、その朝の収集を 2 時間まで待つ")
    p.add_argument("--no-digest", action="store_true", help="collect --docs: 終わりに読む一覧を作らない")
    p.add_argument("--each", type=int, help="digest: 一覧 1 つに出す数（既定 5）")
    p.add_argument("--all", action="store_true", help="reread: 空の本文だけでなく、原本のある本文を全部読み直す（変わったものだけ書き直す）")
    p.add_argument("--refetch", action="store_true", help="reread: 空で、原本も無い本文を消して、次の収集に取り直させる（ここではサイトに取りに行かない）")
    p.add_argument("--job", choices=list(JOBS), default="run",
                   help="schedule: どの自動実行か（run = 平日 13:05 の判断、collect = 毎日 8:00 の収集、text_history = 毎日 9:00 の過去の本文の続き）")
    p.add_argument("--docs", action="store_true", help="collect: 本文（PDF）と決算の数字（XBRL）も取る")
    p.add_argument("--docs-days", type=int, default=DOCS_DAYS, help="collect --docs: さかのぼる日数")
    p.add_argument("--xbrl-history", action="store_true", help="collect: 過去の決算の数字（2016〜）を取る（時間がかかる）")
    p.add_argument("--text-history", action="store_true",
                   help="collect: 過去の開示の本文（2016-10〜）を、新しい順にまとめて取る（3 秒に 1 件・1 日の上限なし〈利用者の決め 2026-11-28〉。置き場所は外付けの HDD。止めても続きから）")
    p.add_argument("--text-history-stop", action="store_true",
                   help="collect: 動いている過去の本文の取得（--text-history）を止める（取った分は残る。続きは --text-history で）")
    p.add_argument("--early", action="store_true",
                   help="collect --text-history: サイトに断られた後の数えが、あと 1 日のときに、そろう前に始める（利用者がはっきり頼んだときだけ。自動の取得では使わない）")
    p.add_argument("--no-pdf", action="store_true", help="collect --text-history: 原本の PDF を残さない（既定は、本文のとなりの ir_pdf に残す）")
    p.add_argument("--history-max", type=int, default=0, help="collect --text-history: 今回取る数の上限（0 = 全部。試しに少しだけ取るとき）")
    p.add_argument("--max-docs", type=int, default=300, help="collect: 1 回に取る書類の上限")
    p.add_argument("--root", default="data/agents")
    p.add_argument("--data", default="data/stocks")
    p.add_argument("--out", default="output/agents")
    p.add_argument("--backfill", action="store_true", help="collect: 過去の開示を 1 社ずつ取る（初回）")
    p.add_argument("--force", action="store_true", help="collect --backfill: 取得済みの会社も取り直す")
    p.add_argument("--days", type=int, default=5, help="collect: さかのぼる日数（公式ページ）。rank: 何営業日先に上がる確率か（1〜60。判定するのは 5 と 20）")
    p.add_argument("--no-embed", action="store_true", help="collect: 埋め込みをしない")
    p.add_argument("--prices", action="store_true", help="run: 先に値段を取り直す")
    p.add_argument("--placebo", type=int, default=300)
    p.add_argument("--now", help="check・orders: 今の時刻として扱う時刻（試験用。例: 2026-10-20 16:00。run・decide では使えない）")
    p.add_argument("--setup", action="store_true", help="orders: 予行演習の設定を作る・直す（金額・受付の終わり）")
    p.add_argument("--equity", type=int, help="orders --setup: 口座に入れる金額（10〜50 万円。既定 30 万円）")
    p.add_argument("--deadline", help="orders --setup: S 株でその日の引けで約定する受付の終わり（例 13:30。口座の画面で確かめた時刻）")
    p.add_argument("--real", action="store_true", help="orders --setup: 空運転から本物に切り替える（条件を満たした後だけ）")
    p.add_argument("--fill", nargs=4, metavar=("銘柄", "向き", "株数", "値段"), help="orders: 約定を書き足す（例 7203 買い 3 2850）")
    p.add_argument("--fee", type=float, default=0.0, help="orders --fill: 手数料（税込、円）")
    p.add_argument("--status", default="約定", choices=["約定", "不成立", "出さなかった", "受注停止", "取り消し"], help="orders --fill: 結果")
    p.add_argument("--at", default="引け", choices=["引け", "寄り", "後場寄り"], help="orders --fill: 約定した時刻（引け＝後場終値）")
    p.add_argument("--on", help="orders --fill: 約定の日（既定は今日）")
    p.add_argument("--error", help="orders --fill: 誤りの中身（自分で気づいたとき）")
    p.add_argument("--memo", help="orders --fill: メモ（注文番号など）")
    p.add_argument("--void", help="orders: この番号（fills.csv の id）の約定の行を取り消す（元の行は残る）")
    p.add_argument("--import", dest="import_csv", help="orders: SBI の約定履歴の CSV を取り込む（まだ未対応）")
    p.add_argument("--report", action="store_true", help="orders: 予行演習の様子（output/agents/live/<日時>.md）")
    p.add_argument("--no-fetch", action="store_true", help="orders --report: 基準の値段を Yahoo から取らない")
    p.add_argument("--sells-only", action="store_true", help="orders: 今日の判断が無いとき、売りだけの一覧を書く")
    p.add_argument("--notify", action="store_true", help="orders: 今日の一覧を iPhone にもう一度知らせる（設定 ~/.bunkoko/notify.json）")
    p.add_argument("--notify-test", action="store_true", help="orders: 知らせの試し（設定ができているか）")
    p.add_argument("--years", type=int, default=5, help="shap: 直近の何年分の部品を見るか（docs/agents.md 14 章）")
    p.add_argument("--sample", type=int, default=3000, help="shap: 1 年あたり何行をくじで選ぶか")
    p.add_argument("--test", action="store_true", help="manual・premium・rank: 過去の検証（docs/agents.md 13.2・docs/earnings_premium.md 3 章・docs/chance.md 3 章。数分）")
    p.add_argument("--top", type=int, default=20, help="rank: 何銘柄を表に出すか")
    p.add_argument("--exclude", help="orders --setup: 予行演習の外ですでに持っている株（例 7203,6758。空にするなら \"\"）")
    args = p.parse_args()
    if args.now and args.command in ("run", "decide"):
        p.error("--now は、run・decide では使えない（台帳の「書いた時刻」が、うその時刻になる）")
    {"collect": cmd_collect, "ir": cmd_ir, "select": cmd_select, "decide": cmd_decide, "evaluate": cmd_evaluate,
     "run": cmd_run, "status": cmd_status, "schedule": cmd_schedule, "earnings": cmd_earnings, "extra": cmd_extra,
     "check": cmd_check, "orders": cmd_orders, "manual": cmd_manual, "premium": cmd_premium, "shap": cmd_shap, "rank": cmd_rank, "residual": cmd_residual,
     "series": cmd_series, "inventory": cmd_inventory, "reread": cmd_reread, "digest": cmd_digest, "textml": cmd_textml, "preearn": cmd_preearn,
     "buyback": cmd_buyback}[args.command](args)


if __name__ == "__main__":
    main()
