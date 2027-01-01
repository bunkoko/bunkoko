"""koten コマンド（SPEC §11）。マイルストーンごとにコマンドを足していく。"""

from __future__ import annotations

import os
import time
from collections.abc import Collection
from pathlib import Path
from typing import Annotated

import httpx
import typer

from koten import doctor as doctor_mod
from koten.authors import author_label
from koten.config import HddNotConnectedError, Settings, load_settings
from koten.net import Fetcher
from koten.why.commands import why_app

# 異常終了のとき変数の中身（e-Stat の appId など）を画面に出さない
app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help=__doc__,
    pretty_exceptions_show_locals=False,
)
app.add_typer(why_app, name="why")

SUPPORTED_SOURCES = {"aozora"}
SettingsOpt = Annotated[
    str | None,
    typer.Option("--settings", help="settings.toml のパス（既定は config/settings.toml）"),
]


def _settings(path: str | None) -> Settings:
    return load_settings(path)


def _hdd(s: Settings):
    try:
        return s.require_hdd()
    except HddNotConnectedError as e:
        typer.secho(str(e), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from e


def _require_input(path, previous: str) -> None:
    """前の工程の出力が無ければ、何を先に実行すればよいかを出して止める。"""
    if not path.exists():
        typer.secho(
            f"{path} がありません。先に `koten {previous}` を最後まで実行してください。",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)


LATEST = ("latest", "最新")


def _connect_ssd(settings: str | None):
    from koten.db import connect

    return connect(_settings(settings).ssd_root)


def _episode_id(episode: str, conn) -> str:
    """--episode latest（か「最新」）を、いちばん新しい回の ID にする（取り消した回は除く）。

    回の ID は企画を作るまで分からないので、続けて打つコマンドを ID なしで書けるようにする。
    """
    if episode.strip().lower() not in LATEST:
        return episode
    row = conn.execute(
        "SELECT episode_id FROM episodes WHERE state != 'discarded' "
        "ORDER BY created_at DESC, episode_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        typer.secho("回がまだありません（koten plan が先）", fg="red", err=True)
        raise typer.Exit(2)
    typer.echo(f"いちばん新しい回：{row[0]}")
    return row[0]


def _echo_script_hint(episode: str, force: bool) -> None:
    """企画に付け直したあとの次の一手（形式 S も同じ。koten script が形式 S の流れに回す）。"""
    typer.echo(f"台本を作る：uv run koten script --episode {episode}{' --force' if force else ''}")


def _check_source(source: str) -> None:
    if source not in SUPPORTED_SOURCES:
        typer.secho(
            f"{source} はまだ対応していません（NDL・Gutenberg・論文は M8）。", fg="red", err=True
        )
        raise typer.Exit(2)


@app.command()
def doctor(settings: SettingsOpt = None) -> None:
    """HDD・SSD・VOICEVOX・LLM・埋め込みモデルの疎通と空き容量を表示する。"""
    s = _settings(settings)
    typer.echo(f"設定: {s.path}")
    colors = {doctor_mod.OK: "green", doctor_mod.WARN: "yellow", doctor_mod.NG: "red"}
    for c in doctor_mod.run_checks(s):
        typer.echo(f"  {typer.style(f'[{c.status}]', fg=colors[c.status])} {c.name}: {c.detail}")


def _contact_ok(s: Settings) -> bool:
    """User-Agent に入る連絡先（KOTEN_CONTACT）が使える形か。"""
    user_agent = s.section("http").get("user_agent", "koten-videos/0.1 (+contact: {contact})")
    contact = os.environ.get("KOTEN_CONTACT", "").strip()
    user_agent = user_agent.replace("{contact}", contact)
    looks_valid = "@" in contact or "://" in contact
    return not (("contact:" in user_agent and not looks_valid) or "example.com" in user_agent)


def _make_fetcher(s: Settings, raw_dir, client: httpx.Client | None = None):
    """外部サイトへの取得（net.py）。User-Agent に連絡先が無ければ取りに行かない（SPEC §8.1）。"""
    http = s.section("http")
    user_agent = http.get("user_agent", "koten-videos/0.1 (+contact: {contact})")
    contact = os.environ.get("KOTEN_CONTACT", "").strip()
    if "{contact}" in user_agent:
        user_agent = user_agent.replace("{contact}", contact)
    if not _contact_ok(s):
        typer.secho(
            f"連絡先（KOTEN_CONTACT）が正しく設定されていません（今の値：{contact or 'なし'}）。"
            "リポジトリ直下の .env に、メールアドレスか URL を書いてから実行してください",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    rate = s.section("rate_limit")
    return Fetcher(
        raw_dir,
        user_agent=user_agent,
        per_host_per_sec=rate.get("per_host_per_sec", 1),
        timeout_sec=http.get("timeout_sec", 30),
        host_intervals={k: float(v) for k, v in (rate.get("min_interval_sec") or {}).items()},
        client=client,
    )


@app.command()
def ingest(
    source: str,
    limit: Annotated[int | None, typer.Option(help="今回取得するテキストの上限")] = None,
    refresh_list: Annotated[bool, typer.Option(help="作品CSVを取り直す（ETagで確認）")] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run", help="本文は取らず、対象の作品数と付加情報づけの時間の目安だけを出す"
        ),
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """原本を取得して raw/<source>/ へ保存する。"""
    _check_source(source)
    s = _settings(settings)
    hdd = _hdd(s)
    from koten.ingest import aozora

    fetcher = _make_fetcher(s, hdd / "raw" / source)
    if dry_run:
        plan = aozora.plan_ingest(hdd, s.sources["aozora"], fetcher, _aozora_review(s))
        typer.echo(
            f"対象 {plan.selected} 作品（本文を保存できる {plan.storable}）："
            f"取得済み {plan.stored}、これから取る {plan.new}"
        )
        for reason, n in sorted(plan.by_reason.items()):
            typer.echo(f"  {reason}：{n} 作品")
        if plan.est_hours is not None:
            days = plan.est_hours / 24
            typer.echo(
                f"付加情報づけの目安：1作品あたり約{plan.chunks_per_work}チャンク × {plan.new}作品"
                f" ≒ {plan.est_chunks}チャンク、約{plan.est_hours}時間（約{days:.1f}日）"
            )
        for a in plan.missing_authors:
            typer.secho(f"  作品CSVに見つからない作家：{a}（姓名を空白なしで書く）", fg="yellow")
        for w in plan.missing_works:
            typer.secho(f"  作品CSVに見つからない作品：{w}", fg="yellow")
        if plan.unknown_people:
            top = "、".join(f"{n} {c}作品" for n, c in list(plan.unknown_people.items())[:15])
            typer.echo(
                f"没年が空で判定不能（本文を保存しない）：{top}。人が根拠を確かめて "
                "config/aozora_review.csv に没年・公表の年を書くと判定できます（D-029）"
            )
        return
    _ingest_aozora(s, hdd, fetcher, limit=limit, refresh_list=refresh_list, hint=True)


def _aozora_review(s: Settings):
    """人が確かめた没年・公表の年の台帳（config/aozora_review.csv。D-029）。"""
    from koten.ingest.review import REVIEW_FILE, ReviewError, read_review

    try:
        return read_review(s.config_dir / REVIEW_FILE)
    except ReviewError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e


def _ingest_aozora(s: Settings, hdd, fetcher, *, limit=None, refresh_list=False, hint=True):
    from koten.ingest import aozora

    r = aozora.ingest(
        hdd,
        s.sources["aozora"],
        fetcher,
        limit=limit,
        refresh_list=refresh_list,
        log=typer.echo,
        review=_aozora_review(s),
    )
    typer.echo(
        f"対象 {r.selected} 作品（使用可 {r.usable}）："
        f"今回取得 {r.fetched}、取得済み {r.skipped}、本文を保存しない {r.blocked}"
    )
    for err in r.errors:
        typer.secho(f"  取得失敗：{err}", fg="yellow", err=True)
    if r.removed:
        typer.secho(
            f"権利の判定が厳しくなり、本文を消した作品が {len(r.removed)} 件あります：",
            fg="yellow",
        )
        for line in r.removed:
            typer.echo(f"  {line}")
        if hint:
            ids = " ".join(f"--work {line.split()[0]}" for line in r.removed)
            typer.echo(
                "続けて：uv run koten normalize aozora → uv run koten chunk aozora → "
                f"uv run koten forget-works {ids} --apply → uv run koten index build"
            )
    return r


@app.command()
def normalize(source: str, settings: SettingsOpt = None) -> None:
    """正規化して clean/<source>/texts.parquet に書く。"""
    _check_source(source)
    hdd = _hdd(_settings(settings))
    _require_input(hdd / "clean" / source / "works.parquet", f"ingest {source}")
    from koten.normalize import aozora

    typer.echo(f"正規化 {aozora.normalize(hdd)} 作品")
    from koten.augment.forget import read_changed

    changed = read_changed(aozora.changed_works_path(hdd))
    if changed:
        typer.secho(
            f"本文か章が変わった作品が {len(changed)} 件あります。チャンク化のあと、"
            "uv run koten forget-works --changed で付加情報を作り直せます",
            fg="yellow",
        )


@app.command()
def chunk(source: str, settings: SettingsOpt = None) -> None:
    """チャンク化して chunks/<source>.parquet に書く。"""
    _check_source(source)
    s = _settings(settings)
    hdd = _hdd(s)
    _require_input(hdd / "clean" / source / "texts.parquet", f"normalize {source}")
    from koten.chunk.chunker import chunk_source

    conf = s.section("chunk")
    n = chunk_source(hdd, source, conf.get("min_chars", 200), conf.get("max_chars", 600))
    typer.echo(f"チャンク {n} 件")


def _augment_dir(s: Settings, hdd):
    from koten.augment.extract import llm_slug

    return (
        hdd
        / "augment"
        / llm_slug(s.section("llm.augment").get("model", ""))
        / s.section("augment").get("prompt", "augment_v1")
    )


@app.command()
def augment(
    limit: Annotated[int | None, typer.Option(help="今回処理するチャンクの上限")] = None,
    model: Annotated[
        str | None, typer.Option(help="ローカルLLMのモデル（既定は settings の llm.augment.model）")
    ] = None,
    resume: Annotated[bool, typer.Option(help="処理済みのチャンクを飛ばす（常に有効）")] = True,
    settings: SettingsOpt = None,
) -> None:
    """引用候補の抽出と付加情報（ローカルLLM。夜間向け）。中断しても続きから再開する。"""
    from koten.llm import LLMError
    from koten.runlock import BusyError

    s = _settings(settings)
    hdd = _hdd(s)
    try:
        _augment_run(s, hdd, model=model, limit=limit)
    except BusyError as e:
        typer.secho(
            "ほかの augment（または koten update の付加情報づけ）が動いています。"
            "同じ所に2つが同時に書くと結果が消えるので、終わってから実行してください",
            fg="red",
            err=True,
        )
        raise typer.Exit(2) from e
    except LLMError as e:
        raise typer.Exit(1) from e


def _augment_run(s: Settings, hdd, *, model=None, limit=None):
    """augment の本体。ロックを取り、LLM が止まったら LLMError をそのまま出す。"""
    from koten.parquet import data_files
    from koten.runlock import AUGMENT_COMMAND, BusyError, hold, lock_path, other_processes

    if not data_files(hdd / "chunks", "*.parquet"):
        _require_input(hdd / "chunks" / "aozora.parquet", "chunk aozora")
    from koten.augment.extract import AugmentConfig, load_themes, run_augment
    from koten.llm import LLMError, describe_stats, make_llm

    conf = s.section("llm.augment")
    model = model or conf.get("model")
    if model in (None, "", "要確認"):
        typer.secho(
            "settings.toml の [llm.augment] model を、"
            "ローカルLLMで読み込んだモデル名にしてください",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    llm = make_llm(conf, model)
    cfg = AugmentConfig.from_settings(s.section("augment"))
    started = time.monotonic()
    with hold(lock_path(s.ssd_root, "augment")):
        # ロックを持たない古い版の augment が動いていないかも見る
        if others := other_processes(AUGMENT_COMMAND):
            raise BusyError("、".join(str(pid) for pid, _ in others))
        try:
            r = run_augment(
                hdd,
                s.config_dir.parent / "prompts",
                load_themes(s.config_dir),
                llm,
                cfg,
                limit=limit,
                log=typer.echo,
            )
        except LLMError as e:
            typer.secho(str(e), fg="red", err=True)
            if stats := describe_stats(getattr(llm, "stats", {})):
                typer.echo(stats)
            raise
    elapsed = time.monotonic() - started
    per_chunk = elapsed / r.processed if r.processed else 0.0
    typer.echo(
        f"処理 {r.processed} チャンク（失敗 {r.failed}）、候補 {r.candidates} 件。"
        f"捨てた一節：{dict(r.dropped) or 'なし'}"
    )
    typer.echo(f"時間 {elapsed:.0f}秒（1チャンクあたり {per_chunk:.1f}秒）・モデル {model}")
    if stats := describe_stats(getattr(llm, "stats", {})):
        typer.echo(stats)
    return r


@app.command()
def update(
    index: Annotated[
        bool,
        typer.Option("--index", help="最後に埋め込みと索引も作り直す（uv sync --extra ml が要る）"),
    ] = False,
    poll_minutes: Annotated[
        int, typer.Option(help="動いている augment が終わったかを確かめる間隔（分）")
    ] = 10,
    retries: Annotated[int, typer.Option(help="LLM が止まったとき、10分待ってやり直す回数")] = 3,
    settings: SettingsOpt = None,
) -> None:
    """留守のあいだ用：青空文庫を取り直し、正規化・チャンク化して、増えたチャンクに付加情報を付ける。

    今動いている augment と同時に始めてよい。取り直し・正規化・チャンク化はすぐに行い、
    付加情報づけは、動いている augment が終わるのを待ってから行う（同じ所に2つが書かないように）。
    """
    from koten.augment.forget import episodes_using, forget_works, read_changed
    from koten.db import connect
    from koten.llm import LLMError
    from koten.normalize.aozora import changed_works_path
    from koten.runlock import BusyError, hold, lock_path

    s = _settings(settings)
    hdd = _hdd(s)

    def say(msg: str) -> None:
        typer.echo(f"[{time.strftime('%m-%d %H:%M')}] {msg}")

    try:
        with hold(lock_path(s.ssd_root, "update")):
            say("1/5 青空文庫を取り直す（増えた作品だけを、1秒に1件以下で取る）")
            fetcher = _make_fetcher(s, hdd / "raw" / "aozora")
            r = _ingest_aozora(s, hdd, fetcher, hint=False)
            say("2/5 正規化")
            normalize("aozora", settings=settings)
            say("3/5 チャンク化")
            chunk("aozora", settings=settings)
            if r.removed:
                # 権利の判定が厳しくなった作品を、すぐに検索から外す（索引は今の判定で作り直す）
                say("本文を消した作品があるので、索引を今の判定で作り直す")
                try:
                    index_build(settings=settings)
                except (typer.Exit, Exception) as e:  # noqa: BLE001  留守のあいだは止めずに続ける
                    typer.secho(
                        f"索引を作り直せませんでした（{e!r}）。帰ってから koten index build を"
                        "実行してください",
                        fg="yellow",
                    )
            _wait_for_augment(s, say, poll_minutes * 60)
            targets = {line.split()[0] for line in r.removed}
            targets |= read_changed(changed_works_path(hdd))
            if targets:
                say(f"4/5 本文を消した作品・本文が変わった作品 {len(targets)} 件の付加情報を除く")
                users = episodes_using(connect(s.ssd_root), targets)
                if users:
                    typer.secho(
                        "この作品の一節を使っている回があるので、取り除きませんでした："
                        f"{'、'.join(users)}。koten episode discard と koten forget-works で"
                        "直してください",
                        fg="yellow",
                    )
                else:
                    fr = forget_works(hdd, _augment_dir(s, hdd), targets, apply=True)
                    changed_works_path(hdd).unlink(missing_ok=True)
                    typer.echo(
                        f"候補 {fr.candidates} 件・処理済みチャンク {fr.done_chunks} 件を"
                        "取り除きました"
                    )
            else:
                say("4/5 取り除く付加情報はありません")
            say("5/5 付加情報づけ（まだのチャンクだけ）")
            failures = 0
            while True:
                started = time.monotonic()
                try:
                    _augment_run(s, hdd)
                    break
                except BusyError:
                    _wait_for_augment(s, say, poll_minutes * 60)
                except LLMError as e:
                    if time.monotonic() - started > 3600:
                        failures = 0  # 1時間以上進んでから止まったなら、続けて止まった数を数え直す
                    failures += 1
                    if failures > retries:
                        say("LLM が止まったままなので終わります。Ollama を確かめてください")
                        raise typer.Exit(1) from e
                    say(f"LLM が止まりました。10分待ってやり直します（{failures}/{retries}）")
                    time.sleep(600)
            if index:
                say("埋め込み")
                embed(settings=settings)
                say("索引")
                index_build(settings=settings)
            say("終わりました")
    except BusyError as e:
        typer.secho("ほかの koten update が動いています", fg="red", err=True)
        raise typer.Exit(2) from e


def _wait_for_augment(s: Settings, say, poll_sec: int) -> None:
    """ほかの augment が動いていれば、終わるまで待つ。

    ロックを持たない古い版の augment も見つけるよう、プロセスの一覧でも探す。
    """
    from koten.runlock import AUGMENT_COMMAND, is_busy, lock_path, other_processes

    waited, logged = 0, None
    while True:
        procs = other_processes(AUGMENT_COMMAND)
        busy = is_busy(lock_path(s.ssd_root, "augment"))
        if not procs and not busy:
            if waited:
                say("動いていた augment が終わりました")
            return
        if logged is None or waited - logged >= 6 * 3600:
            pids = "、".join(str(p) for p, _ in procs) or "ロックを持つプロセス"
            say(f"ほかの augment（PID {pids}）が動いているので、終わるのを待っています")
            logged = waited
        time.sleep(poll_sec)
        waited += poll_sec


@app.command("hdd-copy")
def hdd_copy(
    from_: Annotated[
        str, typer.Option("--from", help="前の置き場所（SD カードの koten のフォルダ）")
    ],
    whole_card: Annotated[
        bool,
        typer.Option(
            "--whole-card",
            help="前の置き場所があるドライブ（SD カード）のほかのものも全部、HDD の同じ場所へ写す",
        ),
    ] = False,
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help="写さずに、SD カードのものが HDD にあるかだけを確かめる（SD カードを片付ける前）",
        ),
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """前の置き場所から、settings の hdd_root（新しい HDD）へ丸ごと写す（D-031・D-033）。

    --whole-card を付けると、SD カードのほかのもの（ゴミ箱・管理用のもの・控えのフォルダを
    除く）も、HDD のいちばん上へ同じ並びで写す。koten のフォルダだけは hdd_root の名前になる。
    前の置き場所は変えない。止めても、同じコマンドで続きから写す。HDD のほうが新しいファイルは
    上書きしない。koten のフォルダは、写し終えたあとはもう写さない（HDD で動かし始めたあとに
    古い中身で戻さない）。augment・update が動いているあいだは写さない（写している途中に
    書き足されると、写しが半端になる）。2つの窓で同時には動かさない。--check は HDD に何も書かずに、
    SD カードのものが HDD にあるかだけを確かめる（SD カードを片付ける前）。
    """
    from koten.runlock import BusyError, hold, lock_path

    s = _settings(settings)
    try:
        with hold(lock_path(s.ssd_root, "hdd-copy")):
            _hdd_copy(s, from_, whole_card, check)
    except BusyError:
        typer.secho(
            "ほかの窓で hdd-copy が動いています。その窓で終わるのを待つか、Ctrl-C で止めてから"
            "打ち直してください",
            fg="red",
            err=True,
        )
        raise typer.Exit(2) from None


def _hdd_copy(s: Settings, from_: str, whole_card: bool, check: bool = False) -> None:
    import re
    from datetime import datetime

    from koten import hddcopy as hc
    from koten.runlock import AUGMENT_COMMAND, is_busy, lock_path, other_processes

    def stop(message: str, code: int = 2) -> None:
        typer.secho(message, fg="red", err=True)
        raise typer.Exit(code)

    src = Path(os.path.expanduser(from_)).resolve()
    dst = s.hdd_root.resolve()
    if not src.is_dir():
        stop(f"前の置き場所 {src} がありません（SD カードを挿しているか確かめてください）")
    # koten のデータのフォルダか（SD カードのいちばん上や DCIM などを渡したら止める）。exFAT は
    # 大文字と小文字を区別しないので、カメラの RAW フォルダ1つでは koten のデータとみなさない
    if sum((src / d).is_dir() for d in hc.DATA_DIRS) < 2 or hc.on_drive(src):
        stop(
            "--from には、SD カードの中の koten のデータのフォルダ（「古典×悩み」など）を渡して"
            f"ください。{src} は koten のデータのフォルダではありません"
            f"（{'・'.join(hc.DATA_DIRS)} のうち2つ以上があるフォルダ）"
        )
    if not dst.parent.exists():
        stop(f"新しい HDD（{dst.parent}）がつながっていません")
    typer.echo(
        "HDD と SD カードを確かめて、写すファイルを数えています（ファイルが多いと数分かかります。"
        "そのまま待ってください）"
    )
    hdd = hc.mount_root(dst.parent)
    if hc.VOLUMES in dst.parents and not hc.on_drive(hdd):
        stop(f"新しい HDD がつながっていません（{dst.parent} は Mac 本体の中のフォルダです）")
    if src == dst or src in dst.parents or dst in src.parents:
        stop(f"前の置き場所と新しい置き場所（{dst}）が重なっています")
    if not check and (bad := hc.unsuited_format(hc.volume_format(hdd))):
        stop(
            f"HDD（{hdd}）の形式が {bad} です。docs/roadmap.md の 0 の3 の手順で、"
            "ディスクユーティリティで APFS に消去してから写してください"
        )
    if not check and (why := hc.can_write(dst.parent)):
        stop(f"HDD（{dst.parent}）に書き込めません（{why}）")
    # koten のフォルダは、写し終えて確かめたあとはもう写さない
    done_before = (dst / hc.COPIED_MARK).exists() and not (dst / hc.COPYING_MARK).exists()
    if check and not done_before:
        stop(
            "koten のフォルダは、まだ写し終えていません。--check を付けずに、docs/roadmap.md の"
            " 0 の4 のコマンドで写し終えてから確かめてください"
        )
    if not done_before:
        running = other_processes(AUGMENT_COMMAND) + other_processes(
            re.compile(r"\bkoten\s+update\b")
        )
        if any(is_busy(lock_path(s.ssd_root, n)) for n in ("augment", "update")) or running:
            stop(
                "augment か update が動いています。その窓で Ctrl-C を押して止めてから写してください"
            )

    rest = card = None
    backups: list[Path] = []
    if whole_card:
        card = hc.mount_root(src)
        if not hc.on_drive(card):
            stop(
                f"{src} は Mac 本体の上にあります。--whole-card は、SD カードなど外付けの"
                "ドライブから写すときに使います"
            )
        if card == hdd:
            stop("前の置き場所と新しい HDD が同じドライブです")
        rel = src.relative_to(card)
        if rel == Path("."):
            stop(
                "SD カードのいちばん上が koten のデータです。--whole-card を付けずに写してください"
            )
        # SD カードのほかのものが、HDD の koten のフォルダ（またはその途中）と同じ名前にならないか
        parts = dst.relative_to(hdd).parts
        for i in range(1, len(parts) + 1):
            there = card.joinpath(*parts[:i])
            if (there.exists() or there.is_symlink()) and there != src:
                if i == len(parts) or not there.is_dir():
                    stop(
                        f"SD カードにも {there.relative_to(card)} があり、HDD の koten の"
                        f"フォルダ（{dst}）と重なります。SD カードのほうの名前を変えてから"
                        "写してください"
                    )
        backups = hc.backup_dirs(card)  # koten backup の控え（HDD の中身の写し）は写さない
        rest = hc.list_files(card, hc.skip_card(rel, *backups))

    # 写し終えたあとに打ったときと --check のときは、写さずに HDD にあるかだけを確かめる（HDD で
    # 消したり直したりしたものを、SD カードの古いもので戻さない）
    card_mark = (hdd / hc.CARD_COPIED_MARK).exists()
    rest_done = bool(rest) and (check or card_mark)
    koten = hc.list_files(src)
    koten_need = 0 if done_before else hc.bytes_to_copy(koten.files, dst)
    rest_need = hc.bytes_to_copy(rest.files, hdd) if rest and not rest_done else 0
    free = hc.free_bytes(dst.parent)
    need = koten_need + rest_need
    if need and need > free - 2 * 10**9:  # 2GB は余らせる
        stop(f"HDD の空きが足りません（これから写す {need / 1e9:.1f}GB、空き {free / 1e9:.1f}GB）")
    if not done_before:
        typer.echo(
            f"koten のフォルダ：{src} → {dst}（{len(koten.files)} ファイル。これから写すのは "
            f"{koten_need / 1e9:.1f}GB）"
        )
    else:
        typer.echo(
            f"koten のフォルダは写し終えています（{dst / hc.COPIED_MARK}）。HDD で動かし始めた"
            "あとに古い中身で戻さないよう、もう写さずに、HDD にあるかだけを確かめます"
        )
    if rest_done and card_mark:
        typer.echo(
            f"SD カードのほかのものは写し終えています（{hdd / hc.CARD_COPIED_MARK}）。"
            "もう写さずに、HDD にあるかだけを確かめます"
        )
    elif rest_done:
        typer.echo(
            "SD カードのほかのものは、写し終えた印がありません（写しきれなかったものがある）。"
            "写さずに、HDD にあるかだけを確かめます"
        )
    elif rest:
        tops = sorted(
            {r.parts[0] for _, r in rest.files + rest.links} | {d.parts[0] for d in rest.dirs}
        )
        more = f" ほか {len(tops) - 30}" if len(tops) > 30 else ""
        typer.echo(
            f"SD カードのほかのもの：{card} → {hdd}（{len(rest.files)} ファイル。これから写すのは "
            f"{rest_need / 1e9:.1f}GB）"
        )
        typer.echo(f"  {'、'.join(tops[:30])}{more}")
        skipped = "SD カードのゴミ箱（.Trashes）と、Mac・Windows の管理用のもの"
        if backups:
            skipped += f"、koten backup の控え（{'、'.join(map(str, backups))}）"
        typer.echo(f"  {skipped}は写しません")
    if not check:
        typer.echo(f"HDD の空き：{free / 1e9:.0f}GB。止めても、同じコマンドで続きから写せます")

    def hdd_gone() -> bool:
        return not (hdd.is_dir() and hc.mount_root(hdd) == hdd)

    gone_message = (
        f"HDD（{hdd}）が外れました。つなぎ直してから、同じコマンドをもう一度打つと続きから写します"
    )
    ok = True
    if done_before:
        found = hc.check_tree(koten, dst, same=False, log=typer.echo)
        ok = _report_check("koten のフォルダ", found)
    else:
        dst.mkdir(exist_ok=True)
        mark = dst / hc.COPYING_MARK
        # 写し終えて確かめるまで、ほかのコマンドは HDD を使わない
        mark.write_text(f"{src}\n", "utf-8")
        r = hc.copy_tree(src, dst, listing=koten, log=typer.echo)
        ok = _report_copy("koten のフォルダ", r)
        if hdd_gone():
            stop(gone_message, 1)
        if ok:
            stamp = datetime.now().isoformat(timespec="seconds")
            (dst / hc.COPIED_MARK).write_text(f"{src}\n{stamp}\n", "utf-8")
            mark.unlink()
    if rest_done:
        found = hc.check_tree(rest, hdd, same=True, log=typer.echo)
        ok = _report_check("SD カードのほかのもの", found) and ok
    elif rest:
        if hdd_gone():
            stop(gone_message, 1)
        r = hc.copy_tree(card, hdd, listing=rest, log=typer.echo)
        rest_ok = _report_copy("SD カードのほかのもの", r)
        if hdd_gone():
            stop(gone_message, 1)
        if rest_ok:
            stamp = datetime.now().isoformat(timespec="seconds")
            (hdd / hc.CARD_COPIED_MARK).write_text(f"{card}\n{stamp}\n", "utf-8")
        ok = rest_ok and ok
    if not ok and (done_before or rest_done):
        stop(
            "SD カードにあって HDD に無い（または違う）ものがあります。HDD で消したり直したりした"
            "ものかもしれません。SD カードのものは消さずに、この画面を Claude に貼ってください",
            1,
        )
    if not ok:
        stop(
            "写せない・写した先と合わないファイルがあります。もう一度同じコマンドを実行すると、"
            "続きから写します",
            1,
        )
    typer.echo("前の置き場所（SD カード）はそのまま残します")
    if not check:
        typer.echo("続けて：uv run koten doctor で HDD の行を見る")


def _report_check(label: str, problems: list[str]) -> bool:
    if problems:
        for line in problems[:20]:
            typer.secho(f"  {line}", fg="yellow")
        typer.secho(
            f"  {label}：HDD に無い・違うものが {len(problems)} 件あります", fg="red", err=True
        )
        return False
    typer.echo(f"  {label}は、SD カードにあるものが全部 HDD にもあることを確かめました")
    return True


def _report_copy(label: str, r) -> bool:
    typer.echo(
        f"{label}：写した {r.copied} ファイル（{r.bytes / 1e9:.1f}GB）、"
        f"写し済み {r.skipped} ファイル"
    )
    if r.kept:
        typer.secho(
            f"  HDD のほうが新しいので上書きしなかった：{len(r.kept)} ファイル"
            f"（{'、'.join(r.kept[:5])}{' など' if len(r.kept) > 5 else ''}）",
            fg="yellow",
        )
    if r.meta_lost:
        typer.secho(
            f"  中身は写したが、タグなどの付帯情報は写せなかった：{r.meta_lost} 個",
            fg="yellow",
        )
    if r.problems:
        for line in r.problems[:20]:
            typer.secho(f"  {line}", fg="yellow")
        typer.secho(
            f"  {label}：写せない・写した先と合わないファイルが {len(r.problems)} 件あります",
            fg="red",
            err=True,
        )
        return False
    typer.echo(f"  {label}は、全部のファイルが同じ大きさで写っていることを確かめました")
    return True


@app.command()
def backup(
    to: Annotated[str, typer.Option(help="控えを置く場所（SD カードのフォルダなど）")],
    settings: SettingsOpt = None,
) -> None:
    """作り直しに時間がかかるものの控えを取る（SPEC §5：augment・emb・SSD の DB・設定と台帳）。

    2回目からは、変わったファイルだけを写す。写す前に空きを確かめ、足りなければ止める。
    2つの窓で同時には動かさない（同じ書きかけのファイルを取り合わないように）。
    """
    from koten.runlock import BusyError, hold, lock_path

    s = _settings(settings)
    try:
        with hold(lock_path(s.ssd_root, "backup")):
            _backup(s, to)
    except BusyError:
        typer.secho(
            "ほかの窓で backup が動いています。その窓で終わるのを待ってください", fg="red", err=True
        )
        raise typer.Exit(2) from None


def _backup(s: Settings, to: str) -> None:
    import shutil
    import sqlite3

    from koten import hddcopy as hc
    from koten.db import db_path

    def stop(message: str) -> None:
        typer.secho(message, fg="red", err=True)
        raise typer.Exit(2)

    hdd = _hdd(s)
    out = Path(os.path.expanduser(to))
    if not out.parent.exists():
        stop(f"控えを置く場所（{out.parent}）がありません")
    drive = hc.mount_root(hdd)
    if (
        out.resolve() == hdd.resolve()
        or hdd.resolve() in out.resolve().parents
        or (hc.on_drive(drive) and hc.mount_root(out) == drive)
    ):
        stop("控えは、HDD とは別のドライブに置いてください（HDD が壊れると、控えもなくなるため）")
    # 写すもの：(名前, 元, 控えの中の場所)。自分の写真と BGM は作り直せないので控えに入れる（D-032）
    sources = [(sub, hdd / sub, out / "hdd" / sub) for sub in ("augment", "emb")]
    for key, name in (("photos_dir", "写真"), ("bgm_dir", "BGM")):
        if folder := s.raw["paths"].get(key):
            sources.append((name, Path(os.path.expanduser(folder)), out / "media" / key[:-4]))
    lists = {name: (hc.list_files(src), src, dst) for name, src, dst in sources if src.is_dir()}
    db = db_path(s.ssd_root)
    configs = [
        f
        for f in sorted(s.config_dir.iterdir())
        if f.is_file()
        and f.suffix in (".csv", ".yaml", ".yml", ".toml")
        and not f.name.startswith(".")
    ]
    need = sum(hc.bytes_to_copy(lst.files, dst) for lst, _, dst in lists.values())
    need += (db.stat().st_size if db.exists() else 0) + sum(f.stat().st_size for f in configs)
    free = hc.free_bytes(out if out.is_dir() else out.parent)
    if need > free - 10**8:  # 100MB は余らせる
        stop(
            f"控えを置く場所の空きが足りません（これから写す {need / 1e9:.1f}GB、空き "
            f"{free / 1e9:.1f}GB）。SD カードの「古典×悩み」を消す前（docs/roadmap.md の 0 の8 の"
            "前）なら、控えは取らずに進めてください。もう消したあとなら、SD カードのものは"
            "消さずに、この画面を Claude に貼ってください"
        )
    try:
        out.mkdir(exist_ok=True)
        (out / hc.BACKUP_MARK).write_text(
            "koten backup の控え（hdd-copy はこのフォルダを写さない）\n", "utf-8"
        )
    except OSError as e:
        stop(
            f"控えを置く場所（{out}）に書き込めません（{e.strerror or e}）。SD カードの横の"
            "書き込み禁止のつまみ（LOCK）が下がっていないか確かめてください"
        )
    problems: list[str] = []
    for sub, (lst, src, target) in lists.items():
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            problems.append(f"写せない：{sub}（{e.strerror or e}）")
            continue
        r = hc.copy_tree(src, target, listing=lst)
        problems += r.problems
        if r.kept:  # 控えのほうが新しい：HDD の中身が古いものに戻っていないか
            problems.append(
                f"{sub}：控えのほうが新しいので上書きしなかった {len(r.kept)} ファイル"
                f"（{'、'.join(r.kept[:5])}{' など' if len(r.kept) > 5 else ''}）。HDD の中身が"
                "古いものに戻っていないか確かめてください"
            )
        typer.echo(
            f"{sub}：写した {r.copied} ファイル（{r.bytes / 1e6:.0f}MB）、写し済み {r.skipped}"
        )
    if db.exists():
        try:
            hc.backup_db(db, out / "ssd" / db.name)
            typer.echo(f"SSD の DB：{out / 'ssd' / db.name}")
        except (OSError, sqlite3.Error) as e:
            problems.append(f"写せない：SSD の DB（{e}）")
    # 設定と台帳（ref_works.csv・aozora_review.csv など。手で書いたもの）。config の直下だけ
    n = 0
    for f in configs:
        try:
            (out / "config").mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out / "config" / f.name)
            n += 1
        except OSError as e:
            problems.append(f"写せない：config/{f.name}（{e.strerror or e}）")
    typer.echo(f"設定と台帳（config/）：{n} ファイル")
    if problems:
        for line in problems[:20]:
            typer.secho(f"  {line}", fg="yellow")
        typer.secho(f"控えを取りきれませんでした（{len(problems)} 件）", fg="red", err=True)
        raise typer.Exit(1)
    typer.echo(f"控えを {out} に取りました")


@app.command("forget-works")
def forget_works_cmd(
    changed: Annotated[
        bool, typer.Option(help="正規化で本文が変わった作品（changed_works.json）を対象にする")
    ] = False,
    work: Annotated[list[str] | None, typer.Option(help="作品ID（くり返し指定できる）")] = None,
    apply: Annotated[bool, typer.Option(help="実際に取り除く（付けなければ数えるだけ）")] = False,
    settings: SettingsOpt = None,
) -> None:
    """作品の付加情報（候補・処理済み・埋め込み）を取り除き、作り直せるようにする。"""
    from koten.augment.forget import episodes_using, forget_works, read_changed
    from koten.db import connect
    from koten.normalize.aozora import changed_works_path

    s = _settings(settings)
    hdd = _hdd(s)
    # 青空文庫の作品番号だけ（700）でも、内部の ID（aozora:700）にそろえる
    targets = {w if ":" in w else f"aozora:{w}" for w in work or []}
    if changed:
        targets |= read_changed(changed_works_path(hdd))
    if not targets:
        typer.echo("対象の作品がありません（本文が変わった作品はありません）")
        return
    users = episodes_using(connect(s.ssd_root), targets)
    if users:
        typer.secho(
            "この作品の一節を使っている回があります。先に取り消してください"
            f"（koten episode discard --episode …）：{'、'.join(users)}",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    r = forget_works(hdd, _augment_dir(s, hdd), targets, apply=apply)
    verb = "取り除きました" if apply else "取り除く対象（--apply で実行）"
    typer.echo(
        f"作品 {len(targets)} 件：候補 {r.candidates} 件・処理済みチャンク {r.done_chunks} 件・"
        f"埋め込み {r.embeddings} 件を{verb}"
    )
    if apply:
        if changed:
            changed_works_path(hdd).unlink(missing_ok=True)
        from datetime import date

        from koten.story.draft import reset_story

        back = reset_story(s.config_dir, targets, day=date.today().isoformat())
        if back:
            typer.echo(
                f"あらすじ・人物の状況 {len(back)} 行を draft に戻しました"
                "（git add config/synopses.csv config/scenes.csv → commit → push）"
            )
        typer.echo("続けて：uv run koten augment → uv run koten embed → uv run koten index build")


@app.command()
def candidates(
    model: Annotated[
        str | None, typer.Option(help="ローカルLLMのモデル（既定は settings の llm.augment.model）")
    ] = None,
    n: Annotated[int, typer.Option(help="表示する件数")] = 5,
    seed: Annotated[int, typer.Option(help="選び方を変えるときの数")] = 0,
    settings: SettingsOpt = None,
) -> None:
    """抜き出した引用候補を何件か表示する（モデルの比べ用）。"""
    import random

    from koten.augment.extract import iter_candidates, llm_slug

    s = _settings(settings)
    hdd = _hdd(s)
    model = model or s.section("llm.augment").get("model", "")
    adir = hdd / "augment" / llm_slug(model) / s.section("augment").get("prompt", "augment_v1")
    _require_input(adir, f"augment --model {model}")
    rows = list(iter_candidates(adir))
    typer.echo(f"{model}：候補 {len(rows)} 件")
    for r in random.Random(seed).sample(rows, min(n, len(rows))):
        flag = f"　※注意：{r['caution_reason']}" if r["caution"] else ""
        typer.echo(
            f"\n■ {r['candidate_id']}（{r['section']}）引用映え {r['quotability']:.1f}{flag}"
        )
        typer.echo(f"  「{r['quote_text']}」")
        typer.echo(f"  要旨：{r['summary_ja']}")
        typer.echo(f"  テーマ：{'、'.join(r['themes'])}　悩み：{' / '.join(r['worries'])}")


@app.command()
def compare(
    models: Annotated[
        str, typer.Option(help="比べるモデルをカンマ区切りで（例：gemma4:26b,gemma3:27b）")
    ],
    n: Annotated[int, typer.Option(help="比べるチャンクの数（どのモデルも処理したものから）")] = 10,
    show: Annotated[bool, typer.Option(help="チャンクごとの並べ表示も画面に出す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """ローカルLLMのモデルを、同じチャンクの結果で比べる。並べ表示は HDD の exports/ に書く。"""
    from koten.augment.compare import compare_models, summary_table, write_report

    s = _settings(settings)
    hdd = _hdd(s)
    names = [m.strip() for m in models.split(",") if m.strip()]
    try:
        summaries, markdown, chunk_ids = compare_models(
            hdd, s.section("augment").get("prompt", "augment_v1"), names, n
        )
    except FileNotFoundError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if not chunk_ids:
        typer.secho("どのモデルも処理したチャンクがありません", fg="red", err=True)
        raise typer.Exit(2)
    typer.echo(f"どのモデルも処理したチャンク {len(chunk_ids)} 件で比べました：")
    typer.echo("  " + "、".join(chunk_ids))
    typer.echo(summary_table(summaries))
    typer.echo(f"\nチャンクごとの並べ表示：{write_report(hdd, markdown)}")
    if show:
        typer.echo("\n" + markdown)


@app.command()
def embed(
    model: Annotated[
        str | None, typer.Option(help="埋め込みモデル（既定は settings の embed.model）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """引用候補を埋め込み、HDD の emb/<model>/ に書く。"""
    s = _settings(settings)
    hdd = _hdd(s)
    adir = _augment_dir(s, hdd)
    _require_input(adir, "augment")
    from koten.embed.encoder import make_encoder
    from koten.embed.run import run_embed

    conf = s.section("embed")
    enc = make_encoder(
        model or conf["model"],
        device=conf.get("device", "auto"),
        batch_size=conf.get("batch_size", 32),
    )
    r = run_embed(hdd, adir, enc, passage_prefix=conf.get("passage_prefix", ""), log=typer.echo)
    typer.echo(f"埋め込み {r.embedded} 件（埋め込み済み {r.skipped} 件）：{r.out_dir}")


index_app = typer.Typer(no_args_is_help=True, help="索引（SSD）")
app.add_typer(index_app, name="index")


@index_app.command("build")
def index_build(
    model: Annotated[
        str | None, typer.Option(help="埋め込みモデル（既定は settings の embed.model）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """HDD の候補と埋め込みから、SSD に候補表・密ベクトル・BM25 の索引を作る。"""
    s = _settings(settings)
    hdd = _hdd(s)
    adir = _augment_dir(s, hdd)
    _require_input(adir, "augment")
    from koten.index.build import build_index

    meta = build_index(
        hdd,
        s.ssd_root,
        adir,
        model or s.section("embed")["model"],
        tokenizer=s.section("bm25").get("tokenizer", "sudachi"),
        log=typer.echo,
        warn=lambda m: typer.secho(m, fg="yellow"),
    )
    typer.echo(f"索引 {meta['count']} 件（{meta['model']}・{meta['tokenizer']}）")


@index_app.command("query")
def index_query(
    text: str,
    k: Annotated[int, typer.Option(help="表示する件数")] = 5,
    settings: SettingsOpt = None,
) -> None:
    """索引の確かめ用：密ベクトルと BM25 で別々に引いた上位を表示する（SSD だけを読む）。"""
    s = _settings(settings)
    from koten.embed.encoder import make_encoder
    from koten.index.search import HotIndex

    conf = s.section("embed")
    idx = HotIndex(s.ssd_root, conf["model"])
    enc = make_encoder(conf["model"], device=conf.get("device", "auto"))
    qvec = enc.encode([conf.get("query_prefix", "") + text])[0]
    for label, hits in (
        ("密ベクトル", idx.search_dense(qvec, k)),
        ("BM25", idx.search_bm25(text, k)),
    ):
        typer.echo(f"■ {label}")
        for h in hits:
            r = h.row
            typer.echo(
                f"  {h.score:.3f} {r['title']}（{author_label(r, aliases=True)}）{r['section']}"
            )
            typer.echo(f"      「{r['quote_text']}」")
            typer.echo(f"      要旨：{r['summary_ja']}")


db_app = typer.Typer(no_args_is_help=True, help="運用データの SQLite（SSD）")
app.add_typer(db_app, name="db")


@db_app.command("init")
def db_init(settings: SettingsOpt = None) -> None:
    """SSD に SQLite を作り（あれば表を足すだけ）、config/stats.csv と統計の系列
    （config/stat_series.csv・stat_points.csv）を読み込む。"""
    from koten.db import StatsError, connect, db_path, load_series, load_stats
    from koten.stats.series import meta_dir_for

    s = _settings(settings)
    conn = connect(s.ssd_root)
    try:
        n = load_stats(conn, s.config_dir / "stats.csv")
    except StatsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"データベース：{db_path(s.ssd_root)}")
    typer.echo(f"統計 {n} 件を読み込みました（config/stats.csv）")
    try:
        n_series, n_points = load_series(conn, s.config_dir, meta_dir_for(s.config_dir))
    except StatsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(
        f"統計の系列 {n_series} 件・年ごとの数 {n_points} 件を読み込みました"
        "（config/stat_series.csv・stat_points.csv）"
    )


worries_app = typer.Typer(no_args_is_help=True, help="悩みマスター（SPEC §9）")
app.add_typer(worries_app, name="worries")


@worries_app.command("import")
def worries_import(
    from_: Annotated[
        str, typer.Option("--from", help="CSV のパス（text, source_type, source_ref, demand）")
    ],
    settings: SettingsOpt = None,
) -> None:
    """悩みを CSV から取り込む（status=new）。同じ文は入れない。"""
    from pathlib import Path

    from koten.db import connect
    from koten.worries.master import import_csv

    if from_ == "comments":
        typer.secho("YouTube のコメントからの取り込みは M9 で足します", fg="red", err=True)
        raise typer.Exit(2)
    s = _settings(settings)
    r = import_csv(connect(s.ssd_root), Path(from_))
    typer.echo(f"取り込み {r.added} 件、同じ文があり飛ばした {r.duplicated} 件")
    for msg in r.skipped:
        typer.secho(f"  飛ばした行：{msg}", fg="yellow", err=True)


@worries_app.command("normalize")
def worries_normalize(
    limit: Annotated[int | None, typer.Option(help="今回正規化する件数の上限")] = None,
    settings: SettingsOpt = None,
) -> None:
    """新しい悩みを正規化し、除外を判定し、似た悩みをクラスタにまとめる。"""
    from koten.augment.extract import load_themes
    from koten.db import connect
    from koten.embed.encoder import make_encoder
    from koten.llm import LLMError, make_llm
    from koten.worries.master import (
        WorriesConfig,
        cluster_worries,
        load_blocked_keywords,
        run_normalize,
    )

    s = _settings(settings)
    conn = connect(s.ssd_root)
    cfg = WorriesConfig.from_settings(s.section("worries"))
    llm = make_llm(s.section("llm.worries"))
    try:
        r = run_normalize(
            conn,
            llm,
            s.config_dir.parent / "prompts",
            load_themes(s.config_dir),
            load_blocked_keywords(s.config_dir),
            cfg,
            limit=limit,
            log=typer.echo,
        )
    except LLMError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(
        f"正規化 {r.active} 件、除外 {r.blocked} 件 {r.blocked_by or ''}、"
        f"正規化できなかった {r.errors} 件"
    )
    conf = s.section("embed")
    enc = make_encoder(conf["model"], device=conf.get("device", "auto"))
    n = cluster_worries(conn, enc, cfg.cluster_threshold, query_prefix=conf.get("query_prefix", ""))
    total = conn.execute("SELECT COUNT(*) FROM worries WHERE status = 'active'").fetchone()[0]
    typer.echo(
        f"クラスタ {n} 個（使える悩み {total} 件。類似度 {cfg.cluster_threshold} 以上で同じ）"
    )


@worries_app.command("list")
def worries_list(
    status: Annotated[
        str, typer.Option(help="ranked（優先度順）/ active / blocked / error / new / all")
    ] = "ranked",
    top: Annotated[int, typer.Option(help="表示する件数")] = 30,
    settings: SettingsOpt = None,
) -> None:
    """悩みを一覧にする。既定は、回の主役にできる悩みの優先度順。"""
    import json

    from koten.db import connect
    from koten.worries.master import WorriesConfig, load_theme_weights, ranked_worries

    s = _settings(settings)
    conn = connect(s.ssd_root)
    if status == "ranked":
        cfg = WorriesConfig.from_settings(s.section("worries"))
        rows = ranked_worries(conn, load_theme_weights(s.config_dir), cfg.novelty_days)[:top]
        for r in rows:
            members = conn.execute(
                "SELECT COUNT(*) FROM worries WHERE cluster_id = ?", (r["worry_id"],)
            ).fetchone()[0]
            typer.echo(
                f"{r['score']:5.2f} {r['worry_id']} {r['text_general']}"
                f"（{'、'.join(r['themes'])}／{r['audience']}／似た悩み {members - 1} 件）"
            )
        return
    where = "" if status == "all" else "WHERE status = ?"
    params = () if status == "all" else (status,)
    rows = conn.execute(
        f"SELECT * FROM worries {where} ORDER BY cluster_id, is_representative DESC, worry_id",
        params,
    ).fetchall()[:top]
    for r in rows:
        mark = "◎" if r["is_representative"] else ("・" if r["cluster_id"] else " ")
        themes = "、".join(json.loads(r["themes"] or "[]"))
        extra = r["blocked_reason"] or r["error"] or f"{themes}／{r['audience'] or ''}"
        cluster = f" [{r['cluster_id']}]" if r["cluster_id"] else ""
        typer.echo(
            f"{mark} {r['worry_id']} {r['status']:7} {r['text_general'] or r['text_raw']}"
            f"{cluster}（{extra}）"
        )


AUTO_PLAN_WORRIES = 5  # 悩みを省いた企画で試す、優先度の上位の件数


def _planner(s: Settings, *, log=None):
    """検索・企画に使う部品（SSD の索引と DB、埋め込み、LLM、リランク）をそろえる。"""
    from koten.augment.extract import load_themes
    from koten.db import connect
    from koten.embed.encoder import make_encoder
    from koten.index.search import HotIndex
    from koten.llm import make_llm
    from koten.plan.planner import PlanConfig, Planner
    from koten.retrieve.search import make_reranker

    emb = s.section("embed")
    rec, ep, ret = s.section("recency"), s.section("episode"), s.section("retrieve")
    cfg = PlanConfig(
        query_prompt=ret.get("query_prompt", "query_v1"),
        select_prompt=ret.get("select_prompt", "select_v1"),
        rrf_k=ret.get("rrf_k", 60),
        fused_top=ret.get("fused_top", 50),
        shortlist=ret.get("shortlist", 10),
        work_episodes=rec.get("work_episodes", 10),
        author_episodes=rec.get("author_episodes", 5),
        worry_cluster_days=rec.get("worry_cluster_days", 30),
        same_format_in_row_max=ep.get("same_format_in_row_max", 2),
        query_prefix=emb.get("query_prefix", ""),
        passage_prefix=emb.get("passage_prefix", ""),
        story_query_prompt=ret.get("story_query_prompt", "story_query_v1"),
        story_select_prompt=ret.get("story_select_prompt", "story_select_v3"),
        story_shortlist=ret.get("story_shortlist", 6),
        stat_episodes=rec.get("stat_episodes", 5),
        skip_series=tuple(s.section("storyline").get("skip_series", ())),
    )
    try:
        index = HotIndex(s.ssd_root, emb["model"])
    except FileNotFoundError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    rr = s.section("rerank")
    return Planner(
        conn=connect(s.ssd_root),
        index=index,
        encoder=make_encoder(emb["model"], device=emb.get("device", "auto")),
        llm=make_llm(s.section("llm.retrieve")),
        reranker=make_reranker(rr.get("model"), device=rr.get("device", "auto")),
        prompts_dir=s.config_dir.parent / "prompts",
        config_dir=s.config_dir,
        vocab=load_themes(s.config_dir),
        cfg=cfg,
        log=log or typer.echo,
    )


@app.command()
def retrieve(
    worry: Annotated[str, typer.Option(help="悩みの ID（例：W0001）")],
    top: Annotated[int, typer.Option(help="表示する件数")] = 10,
    explain: Annotated[bool, typer.Option(help="クエリと絞り込みの内訳も出す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """悩みに合う一節の上位を、選んだ理由（どの検索で何位か・リランクの点）と一緒に出す。"""
    from koten.plan.planner import PlanError
    from koten.retrieve.search import filter_report

    p = _planner(_settings(settings))
    try:
        w = p.worry(worry)
    except PlanError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    q = p.queries(w)
    flt = p.base_filter()
    typer.echo(f"悩み：{w['worry_id']} {w['text_general']}（{'、'.join(q.themes)}）")
    if explain:
        typer.echo(f"  言い換え：{q.paraphrase}")
        typer.echo(f"  HyDE：{q.hyde}")
        if q.fallback:
            typer.secho("  ※ LLM の出力が使えず、悩みの文だけで検索しました", fg="yellow")
        typer.echo(
            "絞り込み：" + "、".join(f"{k} {v}" for k, v in filter_report(p.index, flt).items())
        )
        typer.echo(
            f"リランク：{p.reranker.name if p.reranker else 'なし（rerank.model が未設定）'}"
        )
    for i, h in enumerate(p.search(q, flt)[:top], start=1):
        r = h.row
        score = f"リランク {h.rerank:.3f}" if h.rerank is not None else f"RRF {h.rrf:.4f}"
        typer.echo(f"\n{i:2}. {r['title']}（{author_label(r, aliases=True)}）{r['section'] or ''}")
        typer.echo(f"    「{r['quote_text']}」")
        typer.echo(f"    要旨：{r['summary_ja']}")
        typer.echo(f"    理由：{score}／{h.provenance()}")


def _echo_storyline(line: dict) -> None:
    """形式 S の企画の統計の流れ（dry-run）：数字の個数・項目ごとの記号と期と理由・区切りの一文・
    数の無い要約（CLI は企画の JSON だけを持つので、storyline の numbers と items から数える）。"""
    items = line.get("items") or []
    n_now = sum(i["kind"] == "now" for i in items)
    n_past = sum(i["kind"] == "past" for i in items)
    typer.echo(f"  統計の数字 {line['numbers']} 個（今の値 {n_now}・昔と比べる組 {n_past}）")
    for i in items:
        if i["kind"] == "now":
            typer.echo(f"    今の値 {i['key']}　{i['years']}　{i['label']}　理由：{i['reason']}")
        else:
            typer.echo(
                f"    昔と比べる {i['key']}　{i['years']} {i['move']}　{i['label']}"
                f"　理由：{i['reason']}"
            )
    for b in line.get("breaks") or []:
        typer.echo(f"    区切りの一文：{b['text']}")
    typer.echo(f"  要約：{'／'.join(line['brief'].splitlines())}")


def _plan_senjin(config_dir: Path, result: dict) -> dict:
    """企画の対処法の章の senjin_id の、先人の台帳の行（dry-run の先人の行。2本立ての設計 §6.6）。

    どの章にも先人の行が無ければ、台帳を読まない。"""
    from koten.plan.targets import read_targets
    from koten.senjin import read_senjin

    ids = {c.get("senjin_id") for c in result["chapters"]} - {None}
    if not ids:
        return {}
    keys = [t.target_id for t in read_targets(config_dir).targets]
    # 企画の行と、オーナーが確かめたほかの行（先人の「なし」の理由：同じ人がほかの章で出る）
    return {
        r.senjin_id: r
        for r in read_senjin(config_dir, target_ids=keys)
        if r.senjin_id in ids or r.owner_ok()
    }


def _echo_saying(config_dir: Path, result: dict) -> None:
    """企画の名言の行（どの章の始めに置くか）。名言の無い企画は出さない。"""
    from koten.plan.targets import read_targets
    from koten.sayings import read_sayings

    ch = next((c for c in result["chapters"] if c.get("saying_id")), None)
    if ch is None:
        return
    keys = [t.target_id for t in read_targets(config_dir).targets]
    rows = {s.saying_id: s for s in read_sayings(config_dir, target_ids=keys)}
    s = rows.get(ch["saying_id"])
    if s is None:
        text = f"{ch['saying_id']}（台帳に無い）"
    else:
        text = f"「{s.inline}」（{s.source_ja}）"
    where = {
        "opening": "動画の始め",
        "coping_work": "仕事のやり方の答えの章の始め",
        "coping": "気持ちの面の答えの章の始め",
        "coping_extra": "もう一つの答えの章の始め",
    }.get(ch["role"], ch["role"])
    typer.echo(f"  名言：{text}　置く所：{where}")


def _echo_thesis(conn, result: dict, senjin: dict | None = None) -> None:
    """形式 S の企画の 4 行（設計 §6.7。回の章の順：問い → 研究とその強さ → 提案とその根拠 →
    この場面が見せること。R2-46）。研究の強さは SSD の研究の表から（strength_label）。

    2本立ての回（thesis.work がある。2本立ての設計 §6.6）は、研究とその強さ・提案とその根拠を
    （仕事面）（気持ちの面）の 2 行ずつにする。仕事面の研究は coping_work の章の basis から、今の
    働く人では（2 つの型の研究を合わせた章）は気持ちの面の行に。版 1.4 の企画（work も coping_work
    の章も無い）は 1 つの型の回の 4 行。

    先人の行（§6.6）は、研究とその強さと提案とその根拠のあいだ（章の中の順。§6.3）に、対処法の
    章ごとに「先人：{人}（{出典}）{行いの文の頭 40 字}」（2本立ては（仕事面）（気持ちの面））。
    行は senjin（senjin_id → 台帳の行。_plan_senjin）から引く。章の senjin_id が None なら「なし」
    （この章の型に当たる行を同じ回のほかの章が使ったなら、その章で使ったと書く。1 つの行は 1 回に
    1 度）。版 1.4 の企画（章に senjin_id の鍵が無い）は出さない。"""
    from koten.findings import APPROACH_JA, load_findings, strength_label

    th = result["thesis"]
    work = th.get("work")
    more = th.get("extra")  # 3 つ目の対処法（版 1.6）
    ch = {c["role"]: c for c in result["chapters"]}
    basis = (ch.get("coping") or {}).get("basis") or {}
    work_basis = (ch.get("coping_work") or {}).get("basis") or {}
    extra_basis = (ch.get("coping_extra") or {}).get("basis") or {}
    study = (ch.get("study") or {}).get("finding_ids") or []
    ids = [
        x
        for b in (basis, work_basis, extra_basis)
        for x in (b.get("why"), b.get("tested"), b.get("differs"))
        if x
    ]
    rows = load_findings(conn, [*ids, *study])

    def strength(fid: str) -> str:
        return (
            strength_label(rows[fid])
            if fid in rows
            else "研究の表に無い（koten findings build で消えた）"
        )

    def research(b: dict, with_study: bool) -> str:
        parts = [f"なぜ {w}（{strength(w)}）" if (w := b.get("why")) else "なぜ なし"]
        if t := b.get("tested"):
            approach = APPROACH_JA.get((rows.get(t) or {}).get("approach") or "") or "なし"
            parts.append(f"試した方法 {t}（{strength(t)}。手：{approach}）")
        else:
            parts.append("試した方法 なし（試した研究なし）")
        if (d := b.get("differs")) is not None:
            parts.append(f"違う結果 {d}（{strength(d)}）")
        else:
            parts.append("違う結果 なし（台帳に当たる行が無い。§6.6）")
        if not with_study:
            return "／".join(parts)
        if study:
            parts.append("今の働く人では " + "・".join(f"{f}（{strength(f)}）" for f in study))
        else:
            parts.append("今の働く人では なし（章を作らない）")
        return "／".join(parts)

    def ground(pr: dict) -> str:
        if pr.get("tested"):
            return f"試した研究 {pr['tested']} の手"
        if pr.get("why"):
            return f"関係の研究 {pr['why']} から考えた手"
        return "研究なし"

    # 対処法の章 → （章の名前, 章の型の鍵）。先人の「なし」の理由に使う
    sides = {
        "coping_work": ("仕事面", (work or {}).get("target_id")),
        "coping": ("気持ちの面", th.get("target_id")),
        "coping_extra": ("もう一つの対処法", (more or {}).get("target_id")),
    }

    def used_by_other(role: str) -> str | None:
        """この章の型に当たる行を、同じ回のほかの章が使ったなら、その章の名前。"""
        mine = sides[role][1]
        for other, (name, _) in sides.items():
            r = (senjin or {}).get((ch.get(other) or {}).get("senjin_id"))
            if other != role and r is not None and mine in r.targets:
                return name
        return None

    def same_person_in(role: str) -> str | None:
        """この章の型に当たるオーナーが確かめた行の人が、ほかの章で出るなら、その章の名前。"""
        mine = sides[role][1]
        people = {
            r.person_id or r.person_ja
            for r in (senjin or {}).values()
            if mine in r.targets and r.owner_ok()
        }
        for other, (name, _) in sides.items():
            r = (senjin or {}).get((ch.get(other) or {}).get("senjin_id"))
            if other != role and r is not None and (r.person_id or r.person_ja) in people:
                return name
        return None

    def echo_senjin(label: str, role: str) -> None:
        c = ch.get(role) or {}
        if "senjin_id" not in c:  # 版 1.4 の企画
            return
        if (sid := c["senjin_id"]) is None:
            if c.get("saying_id"):
                text = "なし（この章は名言から始めるので、昔の人の話は置かない）"
            elif other := used_by_other(role):  # 1 つの行は 1 回に 1 度（台帳に無いのではない）
                text = f"なし（オーナーが確かめた行は{other}の章で使った）"
            elif other := same_person_in(role):
                text = f"なし（オーナーが確かめた行の人は{other}の章で出る。同じ人は1回に1度）"
            else:
                text = "なし（台帳にオーナーが確かめた行が無い）"
        elif (r := (senjin or {}).get(sid)) is None:
            text = f"{sid}（台帳に無い）"
        else:
            text = f"{r.person_ja}（{r.source_ja}）{r.text_ja[:40]}"
        typer.echo(f"  先人{label}：{text}")

    typer.echo(
        f"  問い：{th['question_first']}。{th['question_second']}。"
        f"（答え：{th['answer']}。的 {th['target_id']}・言い回し {th['question_no']}）"
    )
    pr = th["proposal"]
    if work:
        wp = work["proposal"]
        typer.echo("  研究とその強さ（仕事面）：" + research(work_basis, False))
        typer.echo("  研究とその強さ（気持ちの面）：" + research(basis, True))
        echo_senjin("（仕事面）", "coping_work")
        echo_senjin("（気持ちの面）", "coping")
        typer.echo(
            f"  提案とその根拠（仕事面）：{wp['text']}（{ground(wp)}。的 {work['target_id']}）"
        )
        typer.echo(
            f"  提案とその根拠（気持ちの面）：{pr['text']}（{ground(pr)}。的 {th['target_id']}）"
        )
    else:
        typer.echo("  研究とその強さ：" + research(basis, True))
        echo_senjin("", "coping")
        typer.echo(f"  提案とその根拠：{pr['text']}（{ground(pr)}）")
    if more:
        mp = more["proposal"]
        typer.echo("  研究とその強さ（もう一つの対処法）：" + research(extra_basis, False))
        echo_senjin("（もう一つの対処法）", "coping_extra")
        typer.echo(
            f"  提案とその根拠（もう一つの対処法）：{mp['text']}"
            f"（{ground(mp)}。的 {more['target_id']}）"
        )
    shows = (ch.get("story") or {}).get("shows") or "（無い。物語の当たりが弱い）"
    typer.echo(f"  この場面が見せること：{shows}")


@app.command()
def plan(
    worry: Annotated[
        str | None, typer.Option(help="悩みの ID（形式C ではテーマの代わりにも使える）")
    ] = None,
    format: Annotated[
        str | None,
        typer.Option(
            help="A〜D・S（省くと settings の episode.default_format。--theme は形式C、--work は"
            "形式B。その鍵が無いときは A〜D を続かないように選ぶ）"
        ),
    ] = None,
    theme: Annotated[str | None, typer.Option(help="形式C のテーマ")] = None,
    work: Annotated[str | None, typer.Option(help="形式B の作品（例：aozora:001914）")] = None,
    question: Annotated[
        str | None,
        typer.Option(
            help="形式 S の問い：言い回しの番号（1〜3）か的の鍵（uv run koten targets list）"
        ),
    ] = None,
    dry_run: Annotated[bool, typer.Option(help="DB に保存しない")] = False,
    force: Annotated[bool, typer.Option(help="同じクラスタの悩みの30日の間隔を無視する")] = False,
    show_json: Annotated[bool, typer.Option("--json", help="plan_json をそのまま出す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """回の企画（plan_json）を作り、回を planned で保存する。

    悩みもテーマも省くと、優先度の高い悩みから順に（上位5件まで）企画を試す。
    """
    import json

    from koten.plan.planner import (
        NoTargetError,
        PlanError,
        StatsShortError,
        WorryIntervalError,
    )
    from koten.worries.master import WorriesConfig, load_theme_weights, ranked_worries

    s = _settings(settings)
    p = _planner(s)
    # 形式（裁き R7-3）：--format、無ければ --theme は C・--work は B、どちらも無ければ settings の
    # episode.default_format（config は S）。その鍵が無ければ A〜D を続かないように選ぶ
    if format:
        formats = [format.upper()]
    elif theme is not None:
        formats = ["C"]
    elif work is not None:
        formats = ["B"]
    elif default := s.section("episode").get("default_format"):
        formats = [str(default).upper()]
    else:
        formats = p.allowed_formats()
    if (
        question is not None
    ):  # --question は一度だけ確かめる（悩みと形式ごとには確かめない。裁き R8-1）
        from koten.plan.planner import parse_question

        try:
            parse_question(question)
        except PlanError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
        if "S" not in formats:
            typer.secho("--question は形式 S だけ", fg="red", err=True)
            raise typer.Exit(2)
    auto = worry is None and theme is None
    worry_ids: list[str | None] = [worry]
    if auto:
        wcfg = WorriesConfig.from_settings(s.section("worries"))
        ranked = ranked_worries(p.conn, load_theme_weights(s.config_dir), wcfg.novelty_days)
        worry_ids = [w["worry_id"] for w in ranked[:AUTO_PLAN_WORRIES]]
    result = None
    errors: list[PlanError] = []
    for wid in worry_ids:
        for fmt in formats:
            try:
                result = p.plan(
                    fmt, worry_id=wid, theme=theme, work_id=work, force=force, question=question
                )
                break
            except PlanError as e:
                errors.append(e)
                typer.echo(f"  {wid + '：' if auto else ''}形式{fmt} は作れません：{e}")
        if result is not None:
            break
    if result is None:
        msg = "企画を作れませんでした"
        if auto:
            msg = f"優先度の上位{len(worry_ids)}件の悩みで、企画を作れませんでした"
        typer.secho(msg, fg="red", err=True)
        if any(isinstance(e, WorryIntervalError) for e in errors) and not auto:
            typer.echo(
                "  試しの回で使った悩みなら、koten episode discard でその回を取り消すか、"
                "--force で間隔を無視できます"
            )
        if auto and errors and all(isinstance(e, StatsShortError | NoTargetError) for e in errors):
            typer.echo(
                "  形式 S は、統計の系列があるテーマの悩みで作れます（uv run koten stats list と "
                "uv run koten worries list --status active で選び、--worry で渡す）"
            )
            if any(isinstance(e, NoTargetError) for e in errors):
                typer.echo(
                    "  的の一覧に無いテーマの悩みは、Claude が config/coping_targets.yaml に的を"
                    "下書きし、オーナーが確かめてから作れます（uv run koten targets list）"
                )
        raise typer.Exit(2)
    if not dry_run:
        result["episode_id"] = p.save(result)
    if show_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return
    rows = {x["candidate_id"]: x for x in result["selection"]}
    minutes, seconds = divmod(result["target_total_sec"], 60)
    chosen_by = "LLM" if result["selected_by"] == "llm" else "検索の順位"
    typer.echo(
        f"{result.get('episode_id', '（保存していません）')} 形式{result['format']} "
        f"{result['format_name']}／テーマ {'、'.join(result['theme'])}／"
        f"目安 {minutes}分{seconds}秒／選び方 {chosen_by}"
    )
    for w in result["worries"]:
        typer.echo(f"  悩み {w['worry_id']}：{w['text']}")
    s_plan = result["format"] == "S"
    if s_plan:
        _echo_storyline(result["storyline"])
    for c in result["chapters"]:
        extra = "　※人の一言" if c.get("human_take") else ""
        stats = f"　統計 {', '.join(c['stat_ids'])}" if c["stat_ids"] else ""
        refs = f"　語釈・解釈 {', '.join(c['ref_ids'])}" if c.get("ref_ids") else ""
        research = f"　研究 {', '.join(c['finding_ids'])}" if s_plan and c["finding_ids"] else ""
        if c["role"] == "coping_extra":  # 版 1.6：3 つ目の対処法
            extra = f"　もう一つの対処法：的 {c.get('target_id')}{extra}"
        elif c["role"] == "recap":  # 版 1.6：答えをまとめる章
            extra = f"　答えをまとめる：{'・'.join(c.get('target_ids') or [])}{extra}"
        typer.echo(
            f"  {c['chapter_id']} {c['role']}（{c['target_sec']}秒）{stats}{refs}{research}{extra}"
        )
        for cid in c["candidate_ids"]:
            x = rows[cid]
            side = f"[{x['side']}] " if x["side"] else ""
            who = "・".join(x["authors"])
            typer.echo(f"      {side}{x['title']}（{who}）→ {x['worry_id']}：{x['reason']}")
    if result.get("question"):
        typer.echo(f"  問いかけ：{result['question']}")
    if s_plan:
        if persona := result.get("persona"):  # 例え話の人物（年代は出さない。2026-12-20 オーナー）
            from koten.plan.persona import persona_line

            typer.echo(f"  例え話の人物：{persona_line(persona)}")
        if layout := result.get("layout"):  # 入り方と数字の章の順（2026-12-20 オーナー 質問2）
            from koten.plan.layout import layout_line

            typer.echo(f"  {layout_line(layout)}")
        _echo_saying(s.config_dir, result)
        _echo_thesis(p.conn, result, senjin=_plan_senjin(s.config_dir, result))
        for note in result.get("notes") or []:
            typer.secho(f"  ※{note}", fg="yellow")
        if dry_run and p.last_select_tokens is not None:
            llm = s.section("llm.retrieve")
            ctx, out = llm.get("num_ctx", 4096), llm.get("num_predict", 1024)
            typer.echo(
                f"  選び役の入力 {p.last_select_tokens} トークン"
                f"（num_ctx {ctx} − 出力 {out} = {ctx - out} まで）"
            )
            if p.last_select_tokens > ctx - out:  # Ollama は入力の前の部分を切る（R2-10）
                typer.secho(
                    "  ※選び役の入力が上限を超えている（前の部分が切れる）。"
                    "settings の story_shortlist を減らす",
                    fg="yellow",
                )


eval_app = typer.Typer(no_args_is_help=True, help="検索の評価（SPEC §12）")
app.add_typer(eval_app, name="eval")


def _eval_runner(p, device: str = "auto"):
    from koten.eval.retrieval import EVAL_FILTER
    from koten.retrieve.search import apply_rerank, hybrid_search, make_reranker

    cache: dict = {}
    rerankers: dict = {}

    def run(worry_id: str, cfg, k: int) -> list[str]:
        if worry_id not in cache:
            cache[worry_id] = p.queries(p.worry(worry_id))
        q = cache[worry_id]
        items = hybrid_search(
            p.index,
            p.encoder,
            q,
            EVAL_FILTER,
            query_prefix=p.cfg.query_prefix,
            passage_prefix=p.cfg.passage_prefix,
            queries=cfg.queries,
            retrievers=cfg.retrievers,
            rrf_k=p.cfg.rrf_k,
            top=p.cfg.fused_top,
        )
        if cfg.rerank:
            reranker = p.reranker
            if cfg.rerank_model:
                if cfg.rerank_model not in rerankers:
                    rerankers[cfg.rerank_model] = make_reranker(cfg.rerank_model, device=device)
                reranker = rerankers[cfg.rerank_model]
            items = apply_rerank(items, reranker, q.text)
        return [s.candidate_id for s in items[:k]]

    return run


def _eval_configs(p, models: list[str] | None = None):
    """比べるやり方。models を渡すと、settings の代わりにそのリランカーを1つずつ足す（D-010）。"""
    from dataclasses import replace

    from koten.eval.retrieval import CONFIGS

    base = [c for c in CONFIGS if not c.rerank]
    rerank = [c for c in CONFIGS if c.rerank]
    if models:
        return base + [
            replace(c, name=f"{c.name}（{m}）", rerank_model=m) for c in rerank for m in models
        ]
    return base + (rerank if p.reranker is not None else [])


RerankModels = Annotated[
    list[str] | None,
    typer.Option(
        "--rerank-model",
        help="比べるリランカーのモデル名（くり返し指定できる。settings の rerank.model の代わり）",
    ),
]


@eval_app.command("export")
def eval_export(
    n: Annotated[int, typer.Option(help="評価に使う悩みの数（優先度の高い代表から）")] = 20,
    out: Annotated[str, typer.Option(help="書き出す CSV")] = "tests/eval/retrieval.csv",
    rerank_model: RerankModels = None,
    settings: SettingsOpt = None,
) -> None:
    """印付け用の CSV を書き出す（すでに付けた点は残す）。grade 列に 1・0 を付ける。"""
    from pathlib import Path

    from koten.eval.retrieval import export_pool
    from koten.worries.master import load_theme_weights, ranked_worries

    s = _settings(settings)
    p = _planner(s)
    worries = ranked_worries(p.conn, load_theme_weights(s.config_dir), 90)[:n]
    total, judged = export_pool(
        Path(out),
        worries,
        _eval_runner(p, s.section("rerank").get("device", "auto")),
        lambda cid: p._row({"candidate_id": cid}),
        _eval_configs(p, rerank_model),
    )
    typer.echo(
        f"{out} に {len(worries)} 件の悩み・{total} 行を書きました（点が付いている行 {judged}）"
    )
    typer.echo(
        "点は uv run koten eval label で1行ずつ付けられます"
        "（表計算ソフトなら grade 列に 1＝合う、0＝合わない）"
    )


@eval_app.command("label")
def eval_label(
    file: Annotated[str, typer.Option(help="点を付ける評価セット")] = "tests/eval/retrieval.csv",
    worries: Annotated[
        int | None, typer.Option(help="上から何件の悩みに付けるか（省くと全部）")
    ] = None,
    worry: Annotated[str | None, typer.Option(help="この悩みだけに付ける（例：W0001）")] = None,
) -> None:
    """評価セットに、ターミナルで1行ずつ点を付ける（1＝合う、0＝合わない）。

    点がまだ無い行だけを尋ね、答えるたびに保存する。q でやめても、続きは次に同じコマンドで。
    """
    from pathlib import Path

    from koten.eval.retrieval import label_rows, with_quote_marked

    path = Path(file)
    if not path.exists():
        typer.secho(f"{file} がありません。先に uv run koten eval export", fg="red", err=True)
        raise typer.Exit(2)

    def ask(r: dict[str, str], n: int, total: int) -> str:
        typer.echo(f"\n──── {n}/{total} ────")
        typer.secho(f"悩み {r['worry_id']}：{r['worry_text']}", bold=True)
        section = f" {r['section']}" if r["section"] else ""
        typer.echo(f"『{r['title']}』（{r['authors']}）{section}")
        typer.echo(f"「{r['quote_text']}」")
        if around := with_quote_marked(r["context_text"], r["quote_text"]):
            typer.echo(f"\n前後の文：{around}")  # 一節と前後の文のあいだは1行空ける
        if r["summary_ja"]:
            typer.echo(f"\n要旨（AI の手がかり。読み違いもある）：{r['summary_ja']}")
        try:
            return typer.prompt(
                "1＝合う　0＝合わない　Enter＝飛ばす　q＝やめる",
                default="",
                show_default=False,
            )
        except typer.Abort:
            return "q"

    done, left = label_rows(path, ask, worries=worries, worry_id=worry)
    typer.echo(f"\n今回 {done} 行に点を付けました（点の無い行 残り {left}）。保存済みです")


@eval_app.command("page")
def eval_page(
    file: Annotated[str, typer.Option(help="評価セット")] = "tests/eval/retrieval.csv",
    out: Annotated[str, typer.Option(help="書き出すページ（HTML）")] = "data/eval-page.html",
    sample: Annotated[bool, typer.Option(help="見本の行だと画面に出す")] = False,
    review: Annotated[
        str | None,
        typer.Option(help="見直す行のキーの一覧（JSON の配列）。前の点を見せずに押し直してもらう"),
    ] = None,
) -> None:
    """評価セットを、スマホで点を付けるページ（HTML）にする。Claude がアーティファクトとして載せる。

    LLM の点と理由はページに入れない。押した点はページのデータベースに残り、Claude が
    koten eval merge で grade 列に書き戻す。
    """
    import json
    from pathlib import Path

    from koten.eval.phone import build_page, review_block
    from koten.eval.retrieval import read_rows

    src = Path(file)
    if not src.exists():
        _require_input(src, "eval export")
    rows = read_rows(src)
    keys = json.loads(Path(review).read_text("utf-8")) if review else None
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(build_page(rows, sample=sample, review=keys), "utf-8")
    worries = len({r["worry_id"] for r in rows})
    typer.echo(f"{dest} に、悩み {worries} 件・{len(rows)} 行のページを書きました")
    if keys is not None:
        n = len(review_block(rows, keys)["keys"])
        typer.echo(f"見直す行 {n}（指定 {len(keys)}）")


@eval_app.command("merge")
def eval_merge(
    source: Annotated[str, typer.Option("--from", help='ページの点（{キー: "1" か "0"} の JSON）')],
    file: Annotated[str, typer.Option(help="評価セット")] = "tests/eval/retrieval.csv",
) -> None:
    """スマホのページで付けた点を、評価セットの grade 列に書く（ページの点を新しい点とする）。"""
    import json
    from pathlib import Path

    from koten.eval.phone import merge_grades

    src, path = Path(source), Path(file)
    for p in (src, path):
        if not p.exists():
            typer.secho(f"{p} がありません", fg="red", err=True)
            raise typer.Exit(2)
    grades = json.loads(src.read_text("utf-8"))
    if not isinstance(grades, dict):
        typer.secho(f"{src} は {{キー: 点}} の形ではありません", fg="red", err=True)
        raise typer.Exit(2)
    changed, matched, unknown = merge_grades(path, grades)
    typer.echo(f"ページの点 {matched} 件を読み、{changed} 行の grade を書きました（{file}）")
    if unknown:
        typer.secho(
            f"評価セットに無い行の点 {len(unknown)} 件は読みませんでした（見本の行など）",
            fg="yellow",
        )


@eval_app.command("retrieval")
def eval_retrieval(
    file: Annotated[str, typer.Option(help="点を付けた評価セット")] = "tests/eval/retrieval.csv",
    by: Annotated[str, typer.Option(help="human（人の点）か llm（LLM の点）")] = "human",
    rerank_model: RerankModels = None,
    settings: SettingsOpt = None,
) -> None:
    """評価セットで、やり方ごとの nDCG@10・Recall@20 を出す。"""
    from pathlib import Path

    from koten.eval.retrieval import evaluate, read_eval, report

    column = {"human": "grade", "llm": "llm_grade"}.get(by)
    if column is None:
        typer.secho("--by は human か llm です", fg="red", err=True)
        raise typer.Exit(2)
    s = _settings(settings)
    p = _planner(s)
    grades = read_eval(Path(file), column)
    if not grades:
        typer.secho(f"{file} の {column} 列に点の付いた行がありません", fg="red", err=True)
        raise typer.Exit(2)
    who = "人" if by == "human" else "LLM"
    total = sum(len(g) for g in grades.values())
    typer.echo(f"評価セット（{who}の点）：悩み {len(grades)} 件・点 {total} 件")
    runner = _eval_runner(p, s.section("rerank").get("device", "auto"))
    typer.echo(report(evaluate(grades, runner, _eval_configs(p, rerank_model))))


@eval_app.command("grade")
def eval_grade(
    file: Annotated[str, typer.Option(help="評価セット")] = "tests/eval/retrieval.csv",
    redo: Annotated[bool, typer.Option(help="LLM の点がある行も判定し直す")] = False,
    worry: Annotated[
        list[str] | None, typer.Option(help="この悩みだけ判定する（くり返し指定できる）")
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            help="判定役のモデル（haiku・sonnet・opus など。settings の llm.grader の代わり）"
        ),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """評価セットに、LLM（既定は settings の llm.grader）が「合う／合わない」を付ける。"""
    from pathlib import Path

    from koten.eval.grader import grade_file
    from koten.llm import LLMError, describe_stats, make_llm

    s = _settings(settings)
    if not Path(file).exists():
        _require_input(Path(file), "eval export")
    llm = make_llm(s.section("llm.grader"), model=model)
    typer.echo(f"grader：{llm.name}")
    try:
        r = grade_file(
            Path(file),
            llm,
            s.config_dir.parent / "prompts",
            s.section("eval").get("grader_prompt", "grader_v4"),
            redo=redo,
            worry_ids=set(worry) if worry else None,
            log=typer.echo,
        )
    except LLMError as e:
        typer.secho(f"{e}（ここまでの判定は保存しました）", fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(f"判定 {r.graded} 件（悩み {r.worries} 件）、判定済みで飛ばした {r.skipped} 件")
    if r.missing:
        typer.secho(
            f"判定が返ってこなかった {len(r.missing)} 件（もう一度実行すると判定し直します）",
            fg="yellow",
        )
    stats = getattr(llm, "stats", {})
    if stats.get("calls"):
        typer.echo(
            f"呼び出し {stats['calls']} 回・合計 {stats['duration_ms'] / 1000:.0f}秒"
            + (
                f"・参考の料金 ${stats['cost_micro_usd'] / 1e6:.3f}"
                if stats["cost_micro_usd"]
                else ""
            )
        )
    elif line := describe_stats(stats):
        typer.echo(line)


@eval_app.command("agreement")
def eval_agreement(
    file: Annotated[str, typer.Option(help="評価セット")] = "tests/eval/retrieval.csv",
    show: Annotated[int, typer.Option(help="表示する食い違いの数")] = 10,
    settings: SettingsOpt = None,
) -> None:
    """人の点と LLM の点の一致（一致率・κ）と、食い違った組み合わせを出す。"""
    from pathlib import Path

    from koten.eval.grader import agreement

    a = agreement(Path(file))
    if a.n == 0:
        typer.secho("人の点と LLM の点が両方ある行がありません", fg="red", err=True)
        raise typer.Exit(2)

    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x:.0%}"

    kappa = "—" if a.kappa is None else f"{a.kappa:.2f}"
    typer.echo(f"両方に点がある {a.n} 件：一致率 {a.accuracy:.0%}・κ {kappa}")
    typer.echo(
        f"  両方「合う」{a.both_yes}／両方「合わない」{a.both_no}／"
        f"人だけ「合う」{a.human_only}／LLMだけ「合う」{a.llm_only}"
    )
    typer.echo(
        f"  LLM が「合う」とした中で人も「合う」：{pct(a.llm_precision)}、"
        f"人が「合う」とした中で LLM も「合う」：{pct(a.llm_recall)}"
    )
    if a.kappa is not None:
        verdict = (
            "LLM の点を広い評価に使ってよい目安（κ 0.6 以上）"
            if a.kappa >= 0.6
            else "LLM の点だけで評価するのはまだ早い（κ 0.6 未満）。食い違いを見てください"
        )
        typer.echo(f"  → {verdict}")
    for r in a.disagreements[:show]:
        who = "人だけ「合う」" if r["grade"] in ("1", "2") else "LLMだけ「合う」"
        typer.echo(f"\n[{who}] {r['worry_id']} {r['worry_text']}")
        typer.echo(f"    {r['title']}「{r['quote_text'][:60]}」")
        typer.echo(f"    LLM の理由：{r['llm_reason']}")


@app.command()
def script(
    episode: Annotated[
        str, typer.Option(help="回の ID（例：E20261101-01。latest でいちばん新しい回）")
    ],
    show: Annotated[
        bool, typer.Option(help="作らずに、保存済みの台本を差し込んだ形で出す")
    ] = False,
    force: Annotated[bool, typer.Option(help="script_done などの回も作り直す")] = False,
    listener: Annotated[
        bool | None,
        typer.Option("--listener/--no-listener", help="聞き手の猫を入れる（形式 S。試しの回だけ）"),
    ] = None,
    rewrite: Annotated[
        Path | None,
        typer.Option(help="章ごとの注文のファイル。注文のある章だけを書き直す（形式 S）"),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """台本JSONを作り、検証ゲート G1〜G6 を通す（planned → script_done、不合格なら error）。

    形式 S の回は、形式 S の書き手・検査・判定役の流れ（koten.script.s_run）で作る。確かめた短い
    言い方が足りなければ、AI を呼ぶ前に止まる（uv run koten short todo --episode latest）。"""
    import json

    from koten.db import connect
    from koten.llm import LLMError, make_llm
    from koten.plan.persona import PersonaError
    from koten.plan.targets import TargetsError
    from koten.sayings import SayingsError
    from koten.script import gates
    from koten.script.data import EpisodeData
    from koten.script.run import ScriptStateError, render, run_script
    from koten.script.s_judge import SJudge
    from koten.script.s_polish import SPolisher
    from koten.script.s_run import read_orders, render_s, run_s_script, short_problems
    from koten.script.s_writer import SWriter
    from koten.script.writer import ScriptConfig, ScriptWriter
    from koten.senjin import SenjinError
    from koten.shortlines import ShortLinesError
    from koten.worries.master import load_blocked_keywords

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    fmt = conn.execute("SELECT format FROM episodes WHERE episode_id = ?", (episode,)).fetchone()
    s_episode = fmt is not None and fmt["format"] == "S"
    if show:
        row = conn.execute(
            "SELECT state, state_msg, script_json FROM episodes WHERE episode_id = ?", (episode,)
        ).fetchone()
        if row is None or not row["script_json"]:
            typer.secho(f"{episode} の台本はまだありません", fg="red", err=True)
            raise typer.Exit(2)
        try:
            # 形式 S は config の短い言い方・先人・的も読む（新しい記号を差し込むため）
            data = EpisodeData.load(
                conn, s.ssd_root, episode, config_dir=s.config_dir if s_episode else None
            )
        except (ShortLinesError, SenjinError, SayingsError, TargetsError, PersonaError) as e:
            typer.secho(f"台帳を読めない：{e}", fg="red", err=True)
            raise typer.Exit(2) from e
        typer.echo(f"状態：{row['state']}（{row['state_msg']}）")
        changed = (
            [f"背景の事実 {x}" for x in data.fact_issues]
            + [f"語釈・解釈 {x}" for x in data.ref_issues]
            + [f"研究の一文 {x}" for x in data.finding_issues]
            + [f"統計 {x}" for x in data.stat_issues]
            + [f"的 {x}" for x in data.target_issues]
        )
        for x in changed:
            # 企画のあとで台帳が変わった（台本は前の文で確かめた。作り直すなら --force）
            typer.secho(f"※{x}", fg="yellow")
        for x in data.stat_notes:
            # 統計の答えの注（元の資料に新しい年がある など。止めない）
            typer.secho(f"※統計 {x}", fg="yellow")
        script = json.loads(row["script_json"])
        from koten.shiyaku.store import reading_drift

        for x in reading_drift(script, data.readings) + data.reading_issues:
            typer.secho(f"※一節の日本語 {x}", fg="yellow")
        if not s_episode:
            for line in render(script, gates.resolver_for(data, script)):
                typer.echo(line)
            return
        for x in data.senjin_issues:
            typer.secho(f"※先人 {x}", fg="yellow")
        for x in data.saying_issues:
            typer.secho(f"※名言 {x}", fg="yellow")
        if problems := short_problems(data):
            for x in problems:
                typer.secho(f"※{x}", fg="yellow")
            typer.secho("※差し込めない記号は、記号のまま出す", fg="yellow")
        # 確かめのページの「この回の筋」のカードと同じ行・同じ並び
        # （設計 §7.3。dry-run は 4 行のまま）
        from koten.findings import strength_label
        from koten.story.thesis import thesis_card
        from koten.why import is_why

        if is_why(data.plan):
            card = [("問い", data.plan["question"]), ("答え", data.plan["answer"])]
        else:
            strengths = {fid: strength_label(f) for fid, f in data.findings.items()}
            card = thesis_card(data.plan, strengths).lines
        typer.echo("この回の筋：")
        for label, text in card:
            typer.echo(f"  {label}：{text}")
        for line in render_s(script, data):
            typer.echo(line)
        return
    cfg = ScriptConfig.from_settings(
        s.section("script"), {**s.section("episode"), "chars_per_min": s.chars_per_min()}
    )
    prompts = s.config_dir.parent / "prompts"
    rec = s.section("recency")
    common = dict(
        work_episodes=rec.get("work_episodes", 10),
        author_episodes=rec.get("author_episodes", 5),
        force=force,
        log=typer.echo,
    )
    if listener is not None and not s_episode and not show:
        typer.secho("--listener・--no-listener は形式 S の回だけです", fg="red", err=True)
        raise typer.Exit(2)
    if rewrite is not None and not s_episode:
        typer.secho("--rewrite は形式 S の回だけです", fg="red", err=True)
        raise typer.Exit(2)
    try:
        orders = read_orders(rewrite, episode) if rewrite is not None else None
        if s_episode:
            r = run_s_script(
                conn,
                s.ssd_root,
                s.config_dir,
                episode,
                SWriter(make_llm(s.section("llm.script")), prompts, cfg),
                SJudge(make_llm(s.section("llm.judge")), prompts, cfg.s_judge_prompt),
                load_blocked_keywords(s.config_dir),
                cfg,
                listener=listener,
                rewrite=orders,
                # 推敲役の設定が無い settings は、書き手と同じ AI で推敲する
                polisher=SPolisher(
                    make_llm(s.section("llm.polish") or s.section("llm.script")),
                    prompts,
                    cfg.s_polish_prompt,
                )
                if cfg.s_polish_prompt
                else None,
                **common,
            )
        else:
            writer = ScriptWriter(make_llm(s.section("llm.script")), prompts, cfg)
            judge = gates.FaithfulnessJudge(
                make_llm(s.section("llm.judge")), prompts, cfg.judge_prompt, cfg.judge_facts_prompt
            )
            r = run_script(
                conn,
                s.ssd_root,
                episode,
                writer,
                judge,
                load_blocked_keywords(s.config_dir),
                cfg,
                **common,
            )
    except ScriptStateError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    except LLMError as e:
        typer.secho(f"{e}（回の状態は変えていません）", fg="red", err=True)
        raise typer.Exit(1) from e
    est = r.verification.get("length_estimate")
    if est:
        m, sec = divmod(est["est_sec"], 60)
        typer.echo(f"文字数 {est['chars']}（読み上げの見積もり 約{m}分{sec}秒）")
    for issue in (r.verification.get("viewing") or {}).get("issues", []):
        typer.secho(f"視聴の注意：{issue}", fg="yellow")
    if r.review_required:
        # 形式 S は、まず --show で台本を読む。確かめが済んだら produce で確認画面まで作る
        where = "確認画面で見る"
        if s_episode:
            where = (
                "uv run koten script --episode latest --show で台本を読む。"
                "確かめが済んだら uv run koten produce --episode latest で"
                "音声・画面・確認画面を作る"
            )
        typer.secho(f"人の確認が要ります（{where}）", fg="yellow")
    if r.state != "script_done":
        raise typer.Exit(1)
    typer.echo(f"台本を見る：uv run koten script --episode {episode} --show")


facts_app = typer.Typer(no_args_is_help=True, help="背景の事実（作者の歩み・作品の成り立ち・時代）")
app.add_typer(facts_app, name="facts")


@facts_app.command("build")
def facts_build(settings: SettingsOpt = None) -> None:
    """HDD の書誌と config/facts.csv・fact_sources.csv から、SSD の事実の表を作り直す。

    HDD をつないでいないときは、書誌は SSD にあるものを残し、config の事実だけを入れ直す。"""
    from koten.db import connect
    from koten.facts.store import FactsError, build_facts
    from koten.worries.master import keyword_block, load_blocked_keywords

    s = _settings(settings)
    try:
        hdd = s.require_hdd()
    except HddNotConnectedError:
        hdd = None
        typer.secho(
            "HDD が未接続なので、青空文庫の書誌と自動の事実は SSD にあるものを残し、"
            "config の確かめた事実だけを入れ直します。",
            fg="yellow",
        )
    categories = load_blocked_keywords(s.config_dir)
    try:
        r = build_facts(
            connect(s.ssd_root),
            hdd,
            s.config_dir,
            blocked=lambda text: keyword_block(text, categories),
        )
    except FactsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(
        f"人物 {r.persons}・作品 {r.works}・自動の事実 {r.auto}・人が確かめた事実 {r.curated}"
    )
    if r.unlisted:
        typer.secho(
            f"書誌に無い人か作品の事実：{'、'.join(r.unlisted)}。「なぜ」の回ではそのまま使えます"
            "（番号の書き間違いなら、config/facts.csv を直してください）。",
            fg="yellow",
        )


@facts_app.command("list")
def facts_list(
    subject: Annotated[
        str | None, typer.Option(help="作品ID か人物ID（例：aozora:001704、aozora:person:000280）")
    ] = None,
    episode: Annotated[str | None, typer.Option(help="回の企画に付いた事実")] = None,
    settings: SettingsOpt = None,
) -> None:
    """事実を一覧にする（状態・出典つき）。"""
    import json

    from koten.db import connect
    from koten.facts.select import canonical
    from koten.facts.store import load_facts, load_sources

    conn = connect(_settings(settings).ssd_root)
    if episode:
        row = conn.execute(
            "SELECT plan_json FROM episodes WHERE episode_id = ?", (episode,)
        ).fetchone()
        if row is None:
            typer.secho(f"{episode} という回はありません", fg="red", err=True)
            raise typer.Exit(2)
        plan = json.loads(row["plan_json"])
        ids = [f for c in plan["chapters"] for f in c.get("fact_ids", [])]
    elif subject:
        subjects = [subject, *canonical(conn, [subject])]
        marks = ",".join("?" for _ in subjects)
        ids = [
            r[0]
            for r in conn.execute(
                f"SELECT fact_id FROM facts WHERE subject_id IN ({marks}) ORDER BY fact_id",
                subjects,
            )
        ]
    else:
        typer.secho("--subject か --episode を指定してください", fg="red", err=True)
        raise typer.Exit(2)
    facts, sources = load_facts(conn, ids), load_sources(conn, ids)
    for fid in ids:
        f = facts.get(fid)
        if f is None:
            typer.echo(f"{fid}（表にありません。koten facts build を実行）")
            continue
        typer.echo(f"{fid}［{f.status}・{f.kind}］{f.text_ja}")
        for src in sources.get(fid, []):
            typer.echo(
                f"    {src['role']}：{src['title'] or src['kind']} {src['url'] or src['locator']}"
            )


@facts_app.command("coverage")
def facts_coverage(settings: SettingsOpt = None) -> None:
    """どれだけの作品・人物に事実があるか（人が確かめた事実と自動の事実）。"""
    from koten.db import connect

    conn = connect(_settings(settings).ssd_root)
    for label, origin in (("人が確かめた事実", "curated"), ("自動の事実", "auto")):
        rows = conn.execute(
            "SELECT kind, COUNT(*) AS n FROM facts WHERE origin = ? GROUP BY kind ORDER BY n DESC",
            (origin,),
        ).fetchall()
        total = sum(r["n"] for r in rows)
        kinds = "、".join(f"{r['kind']} {r['n']}" for r in rows) or "なし"
        typer.echo(f"{label} {total} 件（{kinds}）")
    works = conn.execute("SELECT COUNT(*) FROM works_meta").fetchone()[0]
    with_curated = conn.execute(
        "SELECT COUNT(DISTINCT subject_id) FROM facts "
        "WHERE origin = 'curated' AND subject_type = 'work'"
    ).fetchone()[0]
    typer.echo(f"作品 {works} のうち、人が確かめた事実のある作品 {with_curated}")


@facts_app.command("todo")
def facts_todo(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    out: Annotated[
        str | None, typer.Option(help="書き出す先（省くと docs/checks/<回>-facts.json）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """回で読む作品・作者について、事実の数と、調べるときの手がかり（URL）を出し、
    調べる人・作品の一覧を docs/checks/<回>-facts.json に書く（Claude が事実を調べる入り口）。"""
    import json
    from datetime import date
    from pathlib import Path
    from urllib.parse import quote

    from koten.config import REPO_ROOT
    from koten.db import connect
    from koten.facts.select import canonical
    from koten.facts.store import person_card_url

    conn = connect(_settings(settings).ssd_root)
    episode = _episode_id(episode, conn)
    row = conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (episode,)).fetchone()
    if row is None:
        typer.secho(f"{episode} という回はありません", fg="red", err=True)
        raise typer.Exit(2)
    plan = json.loads(row["plan_json"])

    def counts(subject: str) -> tuple[int, int]:
        r = conn.execute(
            "SELECT SUM(origin = 'curated'), SUM(origin = 'auto') FROM facts WHERE subject_id = ?",
            (subject,),
        ).fetchone()
        return r[0] or 0, r[1] or 0

    def count(subject: str) -> str:
        curated, auto = counts(subject)
        return f"確かめた事実 {curated}・自動 {auto}"

    subjects: list[dict] = []
    seen: set[str] = set()
    for sel in plan["selection"]:
        if sel["work_id"] in seen:
            continue
        seen.add(sel["work_id"])
        meta = conn.execute(
            "SELECT * FROM works_meta WHERE work_id = ?", (sel["work_id"],)
        ).fetchone()
        typer.echo(f"『{sel['title']}』（{sel['work_id']}）：{count(sel['work_id'])}")
        curated, auto = counts(sel["work_id"])
        subjects.append(
            {
                "subject_id": sel["work_id"],
                "subject_type": "work",
                "name": sel["title"],
                "card_url": (meta["url"] if meta and meta["url"] else ""),
                "curated": curated,
                "auto": auto,
            }
        )
        if meta and meta["url"]:
            typer.echo(f"    図書カード：{meta['url']}")
        for pid in canonical(conn, sel.get("author_ids") or []):
            person = conn.execute("SELECT name FROM persons WHERE person_id = ?", (pid,)).fetchone()
            name = person["name"] if person else pid
            typer.echo(f"    {name}（{pid}）：{count(pid)}")
            typer.echo(
                f"      手がかり：https://ja.wikipedia.org/wiki/Special:Search?search={quote(name)}"
            )
            if pid not in seen:
                seen.add(pid)
                curated, auto = counts(pid)
                subjects.append(
                    {
                        "subject_id": pid,
                        "subject_type": "person",
                        "name": name,
                        "card_url": person_card_url(pid),
                        "curated": curated,
                        "auto": auto,
                    }
                )
    typer.echo(f"下書きを作る：uv run koten facts draft --episode {episode}")
    todo = {"episode_id": episode, "made": date.today().isoformat(), "subjects": subjects}
    dest = Path(out) if out else REPO_ROOT / "docs" / "checks" / f"{episode}-facts.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(todo, ensure_ascii=False, indent=1) + "\n", "utf-8")
    typer.echo(f"{dest} に、調べる人・作品 {len(subjects)} 件を書きました")
    typer.echo("GitHub に入れて、Claude に「この回の事実を調べて」と伝える")


@facts_app.command("attach")
def facts_attach(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    force: Annotated[bool, typer.Option(help="script_done などの回にも付け直す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """作った企画に、今の事実の表から背景の事実を付け直す（一節の選び方は変えない）。"""
    import json

    import yaml

    from koten.db import connect
    from koten.plan.planner import refresh_facts
    from koten.why import is_why, made_from_file

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    row = conn.execute(
        "SELECT state, plan_json FROM episodes WHERE episode_id = ?", (episode,)
    ).fetchone()
    if row is None:
        typer.secho(f"{episode} という回はありません", fg="red", err=True)
        raise typer.Exit(2)
    if is_why(plan := json.loads(row["plan_json"])):
        typer.secho(made_from_file(plan), fg="red", err=True)
        raise typer.Exit(2)
    if row["state"] not in ("planned", "error") and not force:
        typer.secho(
            f"{episode} は {row['state']} です（付け直すと台本と合わなくなるので、"
            "--force を付けて、あとで koten script --force で作り直す）",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    formats = yaml.safe_load((s.config_dir / "formats.yaml").read_text("utf-8"))["formats"]
    plan = refresh_facts(conn, plan, formats)
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
            (json.dumps(plan, ensure_ascii=False), episode),
        )
    for c in plan["chapters"]:
        facts = "、".join(c["fact_ids"]) or "なし"
        typer.echo(f"  {c['chapter_id']} {c['role']}（{c['target_sec']}秒）背景の事実：{facts}")
    _echo_script_hint(episode, force)


@facts_app.command("draft")
def facts_draft(
    episode: Annotated[str | None, typer.Option(help="回で読む作品と作者の下書きを作る")] = None,
    subject: Annotated[
        str | None, typer.Option(help="作品ID か人物ID（例：aozora:001704、aozora:person:000280）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """Wikidata とウィキペディアを手がかりに、AI が事実を下書きし、確かめ待ちの CSV に出す。"""
    import json
    from datetime import datetime

    from koten.db import connect
    from koten.facts.draft import (
        DraftConfig,
        config_fact_ids,
        draft_subject,
        person_subject,
        subjects_for_episode,
        work_subject,
        write_review,
    )
    from koten.llm import LLMError, make_llm

    s = _settings(settings)
    hdd = _hdd(s)
    conn = connect(s.ssd_root)
    if episode:
        row = conn.execute(
            "SELECT plan_json FROM episodes WHERE episode_id = ?", (episode,)
        ).fetchone()
        if row is None:
            typer.secho(f"{episode} という回はありません", fg="red", err=True)
            raise typer.Exit(2)
        subjects = subjects_for_episode(conn, json.loads(row["plan_json"]))
        name = episode
    elif subject:
        subjects = [
            person_subject(conn, subject) if ":person:" in subject else work_subject(conn, subject)
        ]
        subjects = [x for x in subjects if x.name]
        name = subject.replace(":", "_")
    else:
        typer.secho("--episode か --subject を指定してください", fg="red", err=True)
        raise typer.Exit(2)
    if not subjects:
        typer.secho("対象が書誌に見つかりません（koten facts build が先）", fg="red", err=True)
        raise typer.Exit(2)
    conf = s.section("facts")
    cfg = DraftConfig(**{k: v for k, v in conf.items() if k in DraftConfig.__dataclass_fields__})
    wikidata = _make_fetcher(s, hdd / "raw" / "wikidata")
    wikipedia = _make_fetcher(s, hdd / "raw" / "wikipedia")
    import httpx

    from koten.net import ApiError

    llm = make_llm(s.section("llm.facts"))
    review_dir = hdd / "exports" / "facts"
    taken = config_fact_ids(s.config_dir, review_dir)
    rows: list = []
    failed: list[str] = []
    for subj in subjects:
        typer.echo(f"{subj.name}（{subj.subject_id}）を調べています")
        try:
            rows += draft_subject(
                subj,
                wikidata=wikidata,
                wikipedia=wikipedia,
                llm=llm,
                prompts_dir=s.config_dir.parent / "prompts",
                cfg=cfg,
                taken_ids=taken,
                log=typer.echo,
            )
        except (LLMError, httpx.HTTPError, ApiError, KeyError, ValueError) as e:
            # 1人の失敗で、ほかの下書き（使った利用枠）を捨てない
            failed.append(subj.name)
            typer.secho(f"  {subj.name}：下書きできませんでした（{e}）", fg="red", err=True)
    if rows:
        out = review_dir / f"review_{name}_{datetime.now():%Y%m%d-%H%M}.csv"
        write_review(out, rows)
        typer.echo(f"下書き {len(rows)} 件：{out}")
    else:
        typer.echo("下書きはありません")
    typer.echo(
        "確かめ方：各行を、ウィキペディア以外の資料（本・国会図書館の書誌・青空文庫の本文など）で"
        "確かめ、confirm_kind・confirm_title・confirm_url か confirm_locator・confirm_license・"
        "checked_by を書き、使う行の accept に 1 を書く。"
        "そのあと koten facts accept --from で取り込む"
    )
    if failed:
        typer.secho(
            f"下書きできなかった対象：{'、'.join(failed)}（もう一度実行できます）", fg="red"
        )
        raise typer.Exit(1)


def _review_file(s: Settings, given: str | None):
    """確かめる下書きの CSV。指定が無ければ、いちばん新しい下書き。"""
    from pathlib import Path

    review_dir = _hdd(s) / "exports" / "facts"
    if given:
        path = Path(given)
        if not path.exists():
            typer.secho(f"ファイルが見つかりません：{path}", fg="red", err=True)
            files = sorted(review_dir.glob("review_*.csv"))
            if files:
                typer.echo("下書きの一覧：")
                for f in files[-5:]:
                    typer.echo(f"  {f}")
            raise typer.Exit(2)
        return path
    files = sorted(review_dir.glob("review_*.csv"), key=lambda f: f.stat().st_mtime)
    if not files:
        typer.secho(
            f"下書きがありません（{review_dir}）。koten facts draft が先", fg="red", err=True
        )
        raise typer.Exit(2)
    typer.echo(f"下書き：{files[-1]}")
    return files[-1]


@facts_app.command("review")
def facts_review(
    from_: Annotated[
        str | None, typer.Option("--from", help="下書きの CSV（省くと、いちばん新しいもの）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """下書きを1件ずつ見やすく出す（確かめるときに、手がかりと一緒に読む）。"""
    import csv

    s = _settings(settings)
    path = _review_file(s, from_)
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for i, r in enumerate(rows, start=1):
        mark = "取り込む" if (r.get("accept") or "").strip() else "まだ"
        typer.echo(f"\n[{i}] {r['fact_id']}（{r['kind']}・{r['scope']}）［{mark}］")
        typer.echo(f"  {r['text_ja']}")
        if r.get("problems"):
            typer.secho(f"  形の問題：{r['problems']}（このままでは取り込めない）", fg="yellow")
        if r.get("lead_ref"):
            typer.echo(f"  記事が挙げる出典：{r['lead_ref']}")
        if r.get("confirm_hint"):
            typer.echo(f"  確かめる手がかり：{r['confirm_hint']}")
        if r.get("confirm_kind"):
            where = r.get("confirm_url") or r.get("confirm_locator")
            typer.echo(f"  確かめた出典：{r['confirm_kind']} {r.get('confirm_title', '')} {where}")
    typer.echo(f"\n{len(rows)} 件。確かめた行の accept に 1 を書き、koten facts accept で取り込む")


@facts_app.command("accept")
def facts_accept(
    from_: Annotated[
        str | None,
        typer.Option("--from", help="確かめた下書きの CSV（省くと、いちばん新しいもの）"),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """確かめた下書き（accept に印のある行）を config/facts.csv・fact_sources.csv に足す。"""
    from koten.db import connect
    from koten.facts.draft import accept_review
    from koten.facts.store import FactsError
    from koten.worries.master import keyword_block, load_blocked_keywords

    s = _settings(settings)
    path = _review_file(s, from_)
    conn = connect(s.ssd_root)
    known = {r[0] for r in conn.execute("SELECT person_id FROM persons")}
    known |= {r[0] for r in conn.execute("SELECT canonical_id FROM persons")}
    known |= {r[0] for r in conn.execute("SELECT work_id FROM works_meta")}
    categories = load_blocked_keywords(s.config_dir)
    try:
        n = accept_review(
            path,
            s.config_dir,
            known,
            blocked=lambda text: keyword_block(text, categories),
        )
    except FactsError as e:
        typer.secho(f"{e}\n（config の CSV は変えていません）", fg="red", err=True)
        raise typer.Exit(2) from e
    if n == 0:
        typer.secho(
            "accept に 1 の行がありません。下書きを確かめて、使う行の accept に 1 を書いてください",
            fg="yellow",
        )
        return
    typer.echo(
        f"{n} 件を config/facts.csv に足しました。uv run koten facts build で SSD に入れます"
    )


findings_app = typer.Typer(
    no_args_is_help=True,
    help="研究の台帳（人が論文の本文を読んで、自分の言葉で書いた研究の一文。D-034）",
)
app.add_typer(findings_app, name="findings")


@findings_app.command("build")
def findings_build(settings: SettingsOpt = None) -> None:
    """config/findings.csv から、SSD の研究の表を作り直す（HDD は読まない）。"""
    from koten.db import connect
    from koten.findings import FindingsError, build_findings, read_findings

    s = _settings(settings)
    try:
        findings = read_findings(s.config_dir)
    except FindingsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    build_findings(connect(s.ssd_root), findings)
    usable = sum(f.usable for f in findings)
    ai_only = sum(f.usable and not f.human_verified for f in findings)
    typer.echo(
        f"研究の一文 {len(findings)}件（台本で使える {usable}件・"
        f"使わない {len(findings) - usable}件）"
    )
    if ai_only:
        typer.echo(
            f"  台本で使える行のうち {ai_only}件は AI が確かめた行です"
            "（回で使ったら、承認の前にオーナーか任せた確かめが確かめる：koten sources todo）"
        )
    for f in findings:
        if not f.usable:
            why = (
                "追試で再現しなかった"
                if f.replication == "failed"
                else "本文で確かめていない"
                if f.verified_from != "full_text"
                else "取り下げを確かめていない"
                if not f.retraction_checked_at
                else "下書き（status が draft）"
            )
            typer.echo(f"  使わない：{f.finding_id}（{why}）")


@findings_app.command("list")
def findings_list(
    theme: Annotated[str | None, typer.Option(help="テーマ（config/themes.yaml の言葉）")] = None,
    settings: SettingsOpt = None,
) -> None:
    """SSD の研究の表を、出典・一文・限界と一緒に見る。

    ○ はオーナーが確かめた行、◇ は任せた確かめの行、△ は AI が確かめた行（回で使ったら承認の前に
    確かめる）、× は使わない行。
    """
    from koten.db import DELEGATED_CHECKER, connect

    conn = connect(_settings(settings).ssd_root)
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'findings'"
    ).fetchone()
    if not has:
        typer.echo("研究の表がまだありません（koten findings build）")
        return
    rows = conn.execute("SELECT * FROM findings ORDER BY finding_id").fetchall()
    for r in rows:
        if theme and theme not in r["themes"].split(";"):
            continue
        if not r["usable"]:
            mark = "×"
        elif r["status"] != "verified":
            mark = "△"
        else:
            mark = "◇" if r["checked_by"] == DELEGATED_CHECKER else "○"  # ◇＝任せた確かめ
        typer.echo(f"{mark} {r['finding_id']}［{r['themes']}］{r['source_label']}")
        typer.echo(f"    {r['source_label']}では、{r['claim_ja']}。")
        # 台本に入る形のまま見せる（おかしな日本語なら台帳を直す）
        if r["design"] != "theory" and r["population_ja"]:
            typer.echo(f"    この研究で調べたのは、{r['population_ja']}です。")
        if r["limits_ja"]:
            typer.echo(f"    ただ、この研究は、{r['limits_ja']}。")
        typer.echo(f"    {r['citation']}")


story_app = typer.Typer(
    no_args_is_help=True,
    help="あらすじ・人物の状況の台帳（config/synopses.csv・scenes.csv。AI が下書きし、"
    "AI が判定し、オーナーがスマホで確かめる）",
)
app.add_typer(story_app, name="story")


@story_app.command("build")
def story_build(settings: SettingsOpt = None) -> None:
    """台帳から、SSD のあらすじ・人物の状況の表を作り直す（HDD は読まない）。"""
    from koten.db import connect
    from koten.story.ledger import StoryError, build_story

    s = _settings(settings)
    try:
        n, m = build_story(connect(s.ssd_root), s.config_dir)
    except StoryError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"あらすじ {n}・人物の状況 {m} 行を SSD に入れました")


@story_app.command("draft")
def story_draft(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    redo: Annotated[
        bool,
        typer.Option(help="確かめ済みの行・「安全：」のある行も含め、作り直す（安全の理由は残る）"),
    ] = False,
    id: Annotated[
        list[str] | None, typer.Option(help="この行（SY-…・SC-…）だけ作る（くり返し指定できる）")
    ] = None,
    force: Annotated[bool, typer.Option(help="script_done などの回にも企画を付け直す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """回の物語の章のあらすじ・人物の状況を、AI が下書きし、別の AI が判定して台帳に書く。

    Mac だけ（HDD の本文を読む）。確かめ（承認）はスマホでする。
    """
    import json

    from koten.config import HddNotConnectedError
    from koten.db import connect
    from koten.llm import make_llm
    from koten.story.draft import run_story_draft
    from koten.story.flow import StoryFlowConfig
    from koten.story.ledger import StoryError

    s = _settings(settings)
    try:
        hdd = s.require_hdd()
    except HddNotConnectedError as e:
        typer.secho("HDD が要る（Mac で動かす）", fg="red", err=True)
        raise typer.Exit(2) from e
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    conf = s.section("story_ledger")
    cfg = StoryFlowConfig(
        **{k: v for k, v in conf.items() if k in StoryFlowConfig.__dataclass_fields__}
    )
    drafter = make_llm(s.section("llm.story_draft"))
    judge = make_llm(s.section("llm.story_judge"))
    try:
        r = run_story_draft(
            conn,
            s.ssd_root,
            hdd,
            s.config_dir,
            s.config_dir.parent / "prompts",
            episode,
            drafter,
            judge,
            cfg,
            redo=redo,
            ids=id or (),
            force=force,
            log=typer.echo,
        )
    except StoryError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    row = conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (episode,)).fetchone()
    plan = json.loads(row[0])
    worry = (plan.get("worries") or [{}])[0].get("worry_id", "W…")
    titles = {x["work_id"]: x.get("title", "") for x in plan.get("selection") or []}
    if r.made:
        typer.echo(f"作った（AI が確かめた）：{'、'.join(r.made)}")
    if r.kept:
        typer.echo(f"すでにある（作り直さない）：{'、'.join(r.kept)}")
    if r.left:
        typer.secho(f"下書きのまま：{'、'.join(r.left)}", fg="yellow")
    for w in r.unsafe_works:
        typer.secho(
            f"安全：{titles.get(w) or w}は使えない。uv run koten plan --worry {worry} --force "
            "で作り直す（この作品は外れる）",
            fg="yellow",
        )
    for n in r.notes:
        typer.echo(n)
    for f in r.failed:
        typer.secho(f"失敗：{f}", fg="red", err=True)
    typer.echo(
        "次：uv run koten script --episode latest"
        "（台本のあとで uv run koten sources todo --episode latest）"
    )
    if r.failed:
        raise typer.Exit(1)


@story_app.command("list")
def story_list(settings: SettingsOpt = None) -> None:
    """台帳の行を、ID・kind・state・文の頭 40 字・issues で見る。"""
    from koten.story.ledger import StoryError, read_scenes, read_synopses

    s = _settings(settings)
    try:
        rows = [*read_synopses(s.config_dir).values(), *read_scenes(s.config_dir).values()]
    except StoryError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for r in rows:
        notes = []
        if not r.owner_ok:
            notes.append("スマホで確かめる")
        if r.state != r.status:
            notes.append("確かめ直し")
        head = r.text_ja[:40] or "（空）"
        line = f"{r.row_id}｜{r.kind}｜{r.state}｜{head}"
        if r.issues:
            line += "｜" + "；".join(r.issues)
        if notes:
            line += "｜" + "・".join(notes)
        typer.echo(line)
    if not rows:
        typer.echo("台帳に行がありません")


targets_app = typer.Typer(
    no_args_is_help=True,
    help="的の一覧（config/coping_targets.yaml。形式 S の回の問い・答え・提案・確かめ方の文。"
    "Claude が下書きし、オーナーが一度確かめる。設計 §6.12）",
)
app.add_typer(targets_app, name="targets")


def _target_names(s: Settings) -> list[str]:
    """的の文に書かない人名（SSD の人名の表。SSD の DB が無ければ見ない・作らない）。"""
    from koten.db import connect, db_path
    from koten.plan.targets import person_names

    if not db_path(s.ssd_root).exists():
        return []
    conn = connect(s.ssd_root)
    try:
        return person_names(conn)
    finally:
        conn.close()


@targets_app.command("list")
def targets_list(settings: SettingsOpt = None) -> None:
    """的の一覧を読み、回で読む文のまま見る（○ はオーナーが確かめた行、◇ はオーナーが任せた
    Claude が確かめた行、△ はまだの行）。

    一覧に問題があれば、全部を赤で出して止まる（終わりの値 2）。SSD があれば、人名の表の名前が
    文に無いかも見る。
    """
    from koten.plan.targets import (
        HOWTO_SLOT,
        TARGETS_FILE,
        TargetsError,
        checked_ok,
        owner_ok,
        read_targets,
        target_sha,
    )
    from koten.shortlines import CHECKERS

    s = _settings(settings)
    try:
        ts = read_targets(s.config_dir, names=_target_names(s))
    except TargetsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if not ts.targets:
        typer.echo(
            f"的の一覧がまだありません（config/{TARGETS_FILE}。Claude が下書きし、"
            "オーナーが一度確かめる）"
        )
        return
    for t in ts.targets:
        ok = owner_ok(t, ts.howto_forms)
        mark = "○" if ok else "◇" if checked_ok(t, ts.howto_forms) else "△"
        side = f"仕事面（組：{t.partner}）" if t.side == "work" else ""
        typer.echo(f"{mark} {t.target_id}［{'・'.join(t.themes)}］{side}{t.target}")
        for i, q in enumerate(t.questions, start=1):
            typer.echo(f"    問い {i}：{q.first}。{q.second}。")
        typer.echo(f"    答え：{t.answer}")
        typer.echo(f"    なぜ：{t.why or 'なし（台帳にこの的の関係の研究が無い）'}")
        typer.echo(f"    提案（試した研究が無いとき）：{t.untested}")
        for x in t.tested:
            typer.echo(f"    提案（{x.finding} を試したとき）：{x.text}")
        for i, form in enumerate(ts.howto_forms, start=1):
            typer.echo(f"    確かめ方 {i}：{form.replace(HOWTO_SLOT, t.howto_note)}")
        typer.echo(f"    見出し：{t.study_heading}")
        state = (
            f"オーナーが確かめた（{t.checked_at}）"
            if ok
            else f"オーナーが任せた Claude が確かめた（{t.checked_at}）"
            if mark == "◇"
            else "文が変わったので、オーナーが確かめ直す"
            if t.checked_by in CHECKERS
            else "オーナーがまだ確かめていない"
        )
        typer.echo(f"    sha：{target_sha(t, ts.howto_forms)}（{state}）")
    typer.echo(
        "○ はオーナーが確かめた行、◇ はオーナーが任せた Claude が確かめた行（確かめのページの"
        "任せた確かめ）、△ はまだの行。確かめたら uv run koten targets accept --id 鍵"
    )


senjin_app = typer.Typer(
    no_args_is_help=True,
    help="先人の台帳（config/senjin.csv。歴史上の人が実際にしたこと。オーナーが確かめる。設計 §7）",
)
app.add_typer(senjin_app, name="senjin")


@senjin_app.command("list")
def senjin_list(settings: SettingsOpt = None) -> None:
    """先人の台帳を読んで見る（○ はオーナーが確かめた行、△ はまだの行）。

    台帳に問題があれば、全部を赤で出して止まる（終わりの値 2）。
    """
    from koten.plan.targets import TargetsError, read_targets
    from koten.senjin import SENJIN_FILE, SenjinError, read_senjin

    s = _settings(settings)
    try:
        keys = [t.target_id for t in read_targets(s.config_dir).targets]
        rows = read_senjin(s.config_dir, target_ids=keys)
    except (SenjinError, TargetsError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if not rows:
        typer.echo(f"先人の行はまだありません（config/{SENJIN_FILE}）")
        return
    for r in rows:
        mark = "○" if r.owner_ok() else "△"
        typer.echo(
            f"{mark} {r.senjin_id}［{'・'.join(r.targets)}］"
            f"{r.person_ja}（{r.source_ja}）{r.text_ja}"
        )


@targets_app.command("accept")
def targets_accept(
    target_id: Annotated[
        list[str],
        typer.Option(
            "--id", help="オーナーが確かめた的の鍵（何度でも渡せる。uv run koten targets list）"
        ),
    ],
    settings: SettingsOpt = None,
) -> None:
    """オーナーが確かめた的に印を付ける（checked_by・checked_at・checked_sha の 3 行だけを書き換え、
    コメントと並びは残す。日付は Asia/Tokyo の今日）。一覧は targets list と同じに確かめ（人名の表
    も）、問題があれば何も書かない。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.plan.targets import TARGETS_FILE, TargetsError, accept_targets

    s = _settings(settings)
    day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    try:
        got = accept_targets(s.config_dir, target_id, day=day, names=_target_names(s))
    except TargetsError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for tid, sha in got.items():
        typer.echo(f"{tid}：オーナーが確かめた印を付けた（{day}・sha {sha}）")
    typer.echo(f"config/{TARGETS_FILE} を git add・commit・push する")


scenes_app = typer.Typer(
    no_args_is_help=True,
    help="語りの画面に出す場面の絵（config/narration_scenes.csv・templates/narration）",
)
app.add_typer(scenes_app, name="scenes")


SceneEpisodeOpt = Annotated[
    str | None,
    typer.Option(
        help="回の ID（latest も可）。書くと、その台本のための絵（ChatGPT の画面の絵か、Claude が"
        "描いた絵）を見る"
    ),
]
SceneSetOpt = Annotated[
    bool | None,
    typer.Option(
        "--claude/--chatgpt",
        help="Claude が描いた絵（config/pictures）か、ChatGPT の画面の絵（config/screens）か。"
        "両方の一覧がある回だけ、書く",
    ),
]


def _pictures(settings: str | None, episode: str, claude: bool | None = None):
    """その台本の絵の一覧。claude は、Claude が描いた絵か（None は、あるほう。両方あれば止める）。

    回の ID を書けば DB を開かない（クラウドで動かすため）。"""
    from koten.visuals.pictures import PicturesError, load_pictures
    from koten.visuals.screens import load_screens

    if episode.strip().lower() in LATEST:
        episode = _episode_id(episode, _connect_ssd(settings))
    config_dir = _settings(settings).config_dir
    try:
        screens = None if claude else load_screens(config_dir, episode)
        drawn = None if claude is False else load_pictures(config_dir, episode)
    except PicturesError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if found := (screens or drawn) if not (screens and drawn) else None:
        return found
    if screens:
        why = "ChatGPT の絵と、Claude が描いた絵の両方があります。--chatgpt か --claude を足す"
    else:
        first = f"uv run koten scenes {'todo' if claude else 'brief'} --episode latest"
        why = f"絵の一覧がまだありません。Mac で {first} が先"
    typer.secho(f"{episode}：{why}", fg="red", err=True)
    raise typer.Exit(2)


def _to_push(folder: Path) -> str:
    """git add する所（config フォルダのある所から）。"""
    return f"{folder.relative_to(folder.parents[2])} を git add・commit・push する"


@scenes_app.command("todo")
def scenes_todo(
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")] = "latest",
    settings: SettingsOpt = None,
) -> None:
    """台本の、画面に文字の出ない語りを区切り、描く絵の一覧を config/pictures/<回> に書く。

    台本ができたら（声を作る前に）動かす。語りが変わらない所は、描いた絵と「はい」を持ち越す。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.media.produce import ProduceError, plan_pictures

    conn = _connect_ssd(settings)
    day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    try:
        found, kept, left = plan_pictures(
            _settings(settings), conn, _episode_id(episode, conn), day=day
        )
    except (ProduceError, KeyError, ValueError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for p in found.pictures:
        typer.echo(f"{p.n:3d}　{p.seconds:4.0f} 秒　{p.chapter}：{p.text}")
    total = sum(p.seconds for p in found.pictures)
    typer.echo(f"描く絵 {len(found.pictures)} 枚（合わせて約 {total / 60:.1f} 分）")
    if kept or left:
        typer.echo(f"前の一覧から、描いた絵 {kept} 枚を持ち越し、{left} 枚を old に移した")
    typer.echo(_to_push(found.folder))


@scenes_app.command("brief")
def scenes_brief(
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")] = "latest",
    out: Annotated[Path, typer.Option(help="書き出すフォルダ")] = Path("docs/screens"),
    force: Annotated[
        bool, typer.Option("--force", help="前に書いた一覧を書き直す（語りが同じ画面の場面は残す）")
    ] = False,
    thumb_only: Annotated[
        bool, typer.Option("--thumb", help="サムネイルの指示文だけを書く（AI を使わない）")
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """ChatGPT に貼る文を書く：サムネイルの指示文（台本の全文が入る。名前の終わりが -thumb。毎回
    書き直す）と、画面ごとに入れる要素（場面・描く物・文字）の一覧。

    同じ一覧を、絵を受け取るプログラムのために config/screens/<回> にも置く。前に書いた一覧が
    いまの台本と合えば、ChatGPT に貼る文は書き直さない。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.media.produce import ProduceError, screen_brief, thumb_brief
    from koten.visuals.screens import spans

    conn = _connect_ssd(settings)
    episode_id = _episode_id(episode, conn)
    path = out / f"{episode_id}.md"
    day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    try:
        if thumb := thumb_brief(_settings(settings), conn, episode_id, day=day):
            out.mkdir(parents=True, exist_ok=True)
            page = path.with_name(f"{episode_id}-thumb.md")
            page.write_text(thumb, "utf-8")
            typer.echo(f"{page} に、サムネイルの指示文を書きました")
        elif thumb_only:
            raise ProduceError(f"{episode_id} は形式 S の回ではありません（指示文は形式 S だけ）")
        if thumb_only:
            return
        before = path.read_text("utf-8") if path.exists() else ""
        brief = screen_brief(
            _settings(settings), conn, episode_id, day=day, before=before, force=force
        )
    except (ProduceError, KeyError, ValueError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if brief.text == before:
        typer.echo(
            f"{path} は、いまの台本と合うので、そのまま使えます（全部を書き直すときは、消してから）"
        )
    else:
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(brief.text, "utf-8")
        typer.echo(f"{path} に書きました")
        if before:
            which = f"画面{spans(brief.written)} だけです" if brief.written else "ありません"
            typer.echo(f"場面を新しく書いた画面は、{which}（ほかの場面は、前の一覧のまま）")
    for p in brief.problems:
        typer.secho(f"注意：{p}", fg="yellow")
    if brief.left:
        typer.echo(f"語りが変わった絵 {brief.left} 枚を old に移しました")
    if not brief.todo:
        typer.echo("どの画面にも、受け取った絵があります")
    elif brief.kept:
        typer.echo(
            f"ChatGPT に頼むのは、画面{spans(brief.todo)} だけです（ほかは受け取った絵を使います）"
        )
    else:
        typer.echo("中の枠を、上から順に ChatGPT に貼ってください")
    typer.echo(f"{out} と config/screens/{episode_id} を git add・commit・push する")


@scenes_app.command("ask")
def scenes_ask(
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")] = "latest",
    ideas: Annotated[
        bool,
        typer.Option("--ideas", help="絵の前に、画面ごとのたとえを決めてもらう（絵は作らない）"),
    ] = False,
    number: Annotated[
        list[int] | None,
        typer.Option("--n", help="頼む画面の番号（省くと、まだ絵の無い画面の全部）"),
    ] = None,
    minutes: Annotated[float, typer.Option(help="新しい絵を頼むのをやめるまでの分")] = 9,
    docs: Annotated[Path, typer.Option(help="画面の一覧があるフォルダ")] = Path("docs/screens"),
    settings: SettingsOpt = None,
) -> None:
    """画面の絵を、Mac から ChatGPT にまとめて頼む（オーナーの ChatGPT のプランの使用量に入る）。

    先に --ideas で、「場面：おまかせ」の画面のたとえを <回>-ideas.md に書いてもらい、読んで直す。
    そのあと --ideas を付けずに動かすと、まだ絵の無い画面を頼み、できた絵を config/screens/<回> に
    置く。時間の上限で止まったら、もう一度動かすと続きから頼む。終わりの番号は、0 が全部済んだ、
    1 が残りか失敗がある、2 が頼めない、3 が使用量の上限。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.config import REPO_ROOT
    from koten.media import screen_ask as sa
    from koten.visuals.screens import spans

    s = _settings(settings)
    found = _pictures(settings, episode, False)
    episode_id = found.episode_id
    page_path, ideas_path = docs / f"{episode_id}.md", docs / f"{episode_id}-ideas.md"
    command = Path(s.section("chatgpt").get("codex") or sa.CODEX)
    home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
    codex = sa.Codex(command, home, s.ssd_root / "chatgpt")
    samples = [REPO_ROOT / "docs" / "brand" / "img" / x for x in sa.SAMPLES]
    try:
        if not page_path.is_file():
            raise sa.AskError(f"{page_path} がありません（uv run koten scenes brief が先）")
        if not command.is_file():
            raise sa.AskError(f"{command} がありません（ChatGPT の Mac のアプリの中のコマンド）")
        page = page_path.read_text("utf-8")
        blocks = sa.read_page(page)[1]
        before = ideas_path.read_text("utf-8") if ideas_path.is_file() else ""
        known = sa.kept_ideas(before, found)
        if ideas:
            got, answer = sa.ask_ideas(found, page, known, codex, samples=samples)
        else:
            asked = number or [p.n for p in found.pictures if found.issues(p)]
            if missing := [n for n in sa.missing_ideas(blocks, known) if n in asked]:
                raise sa.AskError(
                    f"画面{spans(missing)} のたとえがまだありません（先に --ideas を付けて動かす）"
                )
            out = sa.ask_screens(
                found,
                page,
                known,
                codex,
                samples=samples,
                numbers=number or [],
                seconds=minutes * 60,
                log=typer.echo,
            )
    except sa.AskError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if ideas:
        if got == known:
            typer.echo(f"{ideas_path} の案は、そのまま（新しい案は無い）")
        else:
            day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
            title = page.splitlines()[0].partition("：")[2] or episode_id
            ideas_path.write_text(sa.ideas_markdown(title, got, found, day=day), "utf-8")
            for n in sorted(got):
                typer.echo(f"画面{n}：{got[n]}")
            typer.echo(f"{ideas_path} に書きました。読んで直し、git add・commit・push する")
        if missing := sa.missing_ideas(blocks, got):
            why = answer.problem or "答えに行が無い"
            typer.secho(f"画面{spans(missing)} の案がありません（{why}）", fg="red", err=True)
            raise typer.Exit(3 if answer.full else 1)
        return
    have = sum(not found.issues(p) for p in found.pictures)
    typer.echo(
        f"新しく受け取った絵 {len(out.done)} 枚。そろったのは、画面 {len(found.pictures)} 枚のうち"
        f" {have} 枚"
    )
    if out.failed:
        typer.secho(f"受け取れなかった画面：{spans(list(out.failed))}", fg="yellow")
    if out.left:
        typer.echo(f"まだ頼んでいない画面：{spans(out.left)}（{out.stopped}）")
    if out.done:
        typer.echo(_to_push(found.folder))
    if out.stopped == sa.FULL:
        typer.secho("使用量の上限に届いたので止めた。ほかの入口から続けない", fg="red", err=True)
        raise typer.Exit(3)
    if out.failed or out.left:
        typer.echo("もう一度同じコマンドを動かすと、残りの画面を頼む")
        raise typer.Exit(1)


@scenes_app.command("put")
def scenes_put(
    pictures: Annotated[list[Path], typer.Argument(help="ChatGPT の絵を手で保存したファイル")],
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")],
    thumb: Annotated[bool, typer.Option("--thumb", help="サムネイルの絵")] = False,
    number: Annotated[
        list[int] | None,
        typer.Option(
            "--n",
            help="画面の番号（絵と同じ数だけ、同じ順に。--thumb のときは、サムネイルの絵の番号で、"
            "省くと、いちばん後ろに足す）",
        ),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """ChatGPT に描いてもらった絵を、文字を重ねられる形にそろえて config/screens/<回> に置く。"""
    from koten.media.thumbs import put_thumb
    from koten.visuals.drawn import DrawnError
    from koten.visuals.pictures import PicturesError
    from koten.visuals.screens import put_screen

    numbers = number or ([0] * len(pictures) if thumb else [])
    if len(numbers) != len(pictures):
        typer.secho("--n は、絵と同じ数だけ書いてください", fg="red", err=True)
        raise typer.Exit(2)
    if len(set(number or [])) != len(number or []):
        typer.secho("--n に、同じ番号が 2 つあります", fg="red", err=True)
        raise typer.Exit(2)
    if episode.strip().lower() in LATEST:
        episode = _episode_id(episode, _connect_ssd(settings))
    config_dir = _settings(settings).config_dir
    found = None if thumb else _pictures(settings, episode, False)
    for source, n in zip(pictures, numbers, strict=True):
        try:
            if found is None:
                dest, notes = put_thumb(config_dir, episode, source, n)
            else:
                dest, notes = put_screen(found, n, source)
        except (DrawnError, PicturesError) as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
        typer.echo(f"{source.name} → {dest}")
        for x in notes:
            typer.secho(f"　注意：{x}", fg="yellow")
    typer.echo(f"config/screens/{episode} を git add・commit・push する")


@scenes_app.command("page")
def scenes_page(
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")],
    out: Annotated[Path, typer.Option(help="書き出すフォルダ（index.html を書く）")],
    claude: SceneSetOpt = None,
    settings: SettingsOpt = None,
) -> None:
    """その台本のための絵を、オーナーがスマホで確かめるページを書き出す。

    ChatGPT の画面の絵は、文字と黒い猫を重ねた姿の画像（out の screens）も書く。"""
    from koten.media.produce import TEMPLATES, cat_images
    from koten.visuals.cards import CardError
    from koten.visuals.pictures_page import pictures_page
    from koten.visuals.screens import ScreenSet, look_screens

    found = _pictures(settings, episode, claude)
    out.mkdir(parents=True, exist_ok=True)
    images = None
    if isinstance(found, ScreenSet):
        cats = cat_images(_settings(settings))
        try:
            images = look_screens(found, out, cats=cats, templates_dir=TEMPLATES, log=typer.echo)
        except CardError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
    (out / "index.html").write_text(pictures_page(found, images), "utf-8")
    typer.echo(f"{out / 'index.html'}（絵 {len(found.pictures)} 枚）")


@scenes_app.command("look")
def scenes_look(
    episode: Annotated[str, typer.Option(help="回の ID（latest も可）")],
    out: Annotated[Path, typer.Option(help="画像を書き出すフォルダ")],
    number: Annotated[
        list[int] | None, typer.Option("--n", help="この番号の絵だけ（何度でも。省くと全部）")
    ] = None,
    at: Annotated[
        list[float] | None,
        typer.Option("--at", help="この秒の姿を、猫を重ねて大きく出す（何度でも。--n と一緒に）"),
    ] = None,
    claude: SceneSetOpt = None,
    settings: SettingsOpt = None,
) -> None:
    """絵を並べた画像を書く（オーナーに見せる前に確かめる）。

    ChatGPT の画面の絵は、文字と黒い猫を重ねた姿。サムネイルの絵があれば、文字を重ねた姿も。
    Claude が描いた絵は、動きを何コマかずつ。"""
    from koten.media.produce import TEMPLATES, cat_images
    from koten.media.thumbs import on_pictures, thumb_pictures
    from koten.visuals.cards import CardError, render_overlays, render_thumbnails
    from koten.visuals.listener import IDLE, CatFrame
    from koten.visuals.screens import ScreenSet, look_screens
    from koten.visuals.strips import big_frame, contact_sheets, film_strips, words_of

    if at and not number:
        typer.secho("--at には、どの絵かを --n で書いてください", fg="red", err=True)
        raise typer.Exit(2)
    found = _pictures(settings, episode, claude)
    s = _settings(settings)
    found.pictures = [p for p in found.pictures if not number or p.n in number]
    drawn = [p for p in found.pictures if found.path(p).is_file()]
    thumbs = []
    if isinstance(found, ScreenSet) and not number:
        thumbs = on_pictures(found.thumbs, thumb_pictures(s.config_dir, found.episode_id))
    if not drawn and not thumbs:
        typer.secho("描いた絵がまだありません", fg="red", err=True)
        raise typer.Exit(2)
    try:
        if isinstance(found, ScreenSet):
            common = {"templates_dir": TEMPLATES, "log": typer.echo}
            images = look_screens(found, out, cats=cat_images(s), **common)
            shown = [(p.label, out / x) for p in drawn for x in images[p.n]]
            shown += [("サムネイル", out / x) for x in render_thumbnails(thumbs, out, **common)]
            written = contact_sheets(shown, out)
        elif at:
            cats = cat_images(s)
            places = sorted({p.cat for p in drawn if p.cat}) if cats else []
            sits = [CatFrame(f"{IDLE}-{x}", IDLE, x) for x in places]
            render_overlays(sits, out, cats=cats, templates_dir=TEMPLATES)
            cat = {f.place: out / f.image for f in sits}
            written = [
                big_frame(found.path(p), t, out, cat=cat.get(p.cat)) for p in drawn for t in at
            ]
        else:
            words = {p.name: words_of(p) for p in drawn}
            written = film_strips({p.name: found.path(p) for p in drawn}, out, words=words)
    except (CardError, ValueError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for path in written:
        typer.echo(str(path))


@scenes_app.command("list")
def scenes_list(
    episode: SceneEpisodeOpt = None, claude: SceneSetOpt = None, settings: SettingsOpt = None
) -> None:
    """場面の絵の一覧。○ はオーナーが確かめた絵、△ はまだの絵（動画には使わない）。"""
    from koten.media.produce import TEMPLATES
    from koten.visuals.scenes import ScenesError, load_scenes

    s = _settings(settings)
    if episode:
        found = _pictures(settings, episode, claude)
        good = 0
        for p in found.pictures:
            issues = found.issues(p)
            mark = "×" if issues else "○" if found.checked(p) else "△"
            good += mark == "○"
            why = f"（{'／'.join(issues)}）" if issues else ""
            typer.echo(f"{mark} {p.n:2d}　{p.title or p.text[:30]}{why}")
        typer.echo(f"{len(found.pictures)} 枚のうち、オーナーが確かめた絵 {good} 枚")
        return
    try:
        scenes = load_scenes(s.config_dir, TEMPLATES)
    except ScenesError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for x in scenes:
        only = f"（人物：{'・'.join(x.only)}）" if x.only else ""
        typer.echo(f"{'○' if x.checked else '△'} {x.scene_id}：{x.title}／{x.use}{only}")
    typer.echo(f"{len(scenes)} 枚のうち、オーナーが確かめた絵 {sum(x.checked for x in scenes)} 枚")


@scenes_app.command("accept")
def scenes_accept(
    scene_id: Annotated[
        list[str] | None, typer.Option("--id", help="オーナーが確かめた絵の名前（何度でも渡せる）")
    ] = None,
    all_: Annotated[bool, typer.Option("--all", help="すべての絵")] = False,
    episode: SceneEpisodeOpt = None,
    number: Annotated[
        list[int] | None, typer.Option("--n", help="--episode の絵の番号（何度でも渡せる）")
    ] = None,
    from_: Annotated[
        Path | None,
        typer.Option("--from", help="--episode のページで押した答え（データベースの JSON）"),
    ] = None,
    claude: SceneSetOpt = None,
    settings: SettingsOpt = None,
) -> None:
    """オーナーが見て「使ってよい」と言った絵に印を付ける（日付は Asia/Tokyo の今日）。"""
    import json
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.media.produce import TEMPLATES
    from koten.visuals.scenes import SCENES_FILE, ScenesError, accept_scenes, load_scenes

    ways = "--n・--from・--all" if episode else "--id・--all"
    given = [number, from_, all_] if episode else [scene_id, all_]
    if sum(map(bool, given)) != 1 or (scene_id if episode else number or from_):
        typer.secho(f"{ways} のどれか 1 つを渡してください", fg="red", err=True)
        raise typer.Exit(2)
    s = _settings(settings)
    day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    if episode:
        from koten.visuals.pictures import PicturesError, accept_pictures
        from koten.visuals.pictures_page import accept_answers

        found = _pictures(settings, episode, claude)
        notes: list[str] = []
        try:
            if from_:
                answers = json.loads(from_.read_text("utf-8"))
                done, notes = accept_answers(found, answers, day=day)
            else:
                done = accept_pictures(found, number or [p.n for p in found.pictures], day=day)
        except (PicturesError, OSError, ValueError) as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
        typer.echo(f"{len(done)} 枚に、オーナーが確かめた印を付けた（{day}）")
        for x in notes:
            typer.echo(x)
        typer.echo(_to_push(found.folder))
        return
    try:
        ids = scene_id or [x.scene_id for x in load_scenes(s.config_dir, TEMPLATES)]
        got = accept_scenes(s.config_dir, TEMPLATES, ids, day=day)
    except ScenesError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"{len(got)} 枚に、オーナーが確かめた印を付けた（{day}）")
    typer.echo(f"config/{SCENES_FILE} を git add・commit・push する")


sources_app = typer.Typer(
    no_args_is_help=True,
    help="統計と研究の候補を、人がスマホで元の資料と見比べて台帳に入れる（D-034・D-035）",
)
app.add_typer(sources_app, name="sources")

DraftsOpt = Annotated[
    list[str] | None,
    typer.Option(
        "--drafts",
        help="Claude が調べた下書き（JSON）。何度でも書ける。省くと docs/research の下書き全部",
    ),
]
TodoOpt = Annotated[
    str | None,
    typer.Option(
        help="回で使った、人がまだ確かめていない行の一覧（koten sources todo が書く JSON）。"
        "書くと、その行だけのページにする"
    ),
]


def _source_drafts(
    drafts: list[str] | None,
    todo: str | None,
    s: Settings,
    *,
    undecided_only: bool = False,
    pressed: Collection[str] | None = None,
):
    """下書き（と todo）の材料。undecided_only はページを作るとき（todo のあとでオーナーか任せた
    確かめが決めた事実・あらすじ・人物の状況・的・この回の筋・統計・研究・系列を出さない）。pressed
    は押した結果を書くときの鍵（台帳から外れた事実は、押していなければ入れずに進む）。"""
    import json
    from pathlib import Path

    from koten.config import REPO_ROOT
    from koten.sources.check import DRAFTS_GLOB, collect_drafts, todo_drafts

    paths = [Path(x) for x in drafts] if drafts else sorted(REPO_ROOT.glob(DRAFTS_GLOB))
    data = collect_drafts(paths)
    if todo:
        data = todo_drafts(
            data,
            json.loads(Path(todo).read_text("utf-8")),
            s.config_dir,
            undecided_only=undecided_only,
            pressed=pressed,
        )
    return data


def _series_excerpt(s: Settings):
    """estat_file の系列の、数のまわりの表を出す関数。ファイルは net.py で取る（要るときだけ）。

    連絡先（KOTEN_CONTACT）が無い・取れない・読めないときは、その系列の表を出さずに
    黄色の知らせを出す（ページは作る）。"""
    from koten.sources.check import file_excerpt

    holder: dict[str, Fetcher] = {}
    off = {"contact": False}

    def provide(item: dict):
        if off["contact"]:
            return None
        try:
            if "f" not in holder:
                if not _contact_ok(s):
                    raise typer.Exit(2)
                holder["f"] = _make_fetcher(s, _estat_cache(s))
            return file_excerpt(item, _file_fetch(holder["f"], False))
        except typer.Exit:
            off["contact"] = True
            state = (
                "が設定されていない"
                if not os.environ.get("KOTEN_CONTACT", "").strip()
                else "の形が正しくない（メールアドレスか URL）"
            )
            typer.secho(
                f"連絡先（KOTEN_CONTACT）{state}ので、ファイルの抜き出しは出しません",
                fg="yellow",
                err=True,
            )
        except (*_estat_failures(), OSError, KeyError, TypeError) as e:
            typer.secho(
                f"{item.get('series_id')}：ファイルの抜き出しを作れません（{type(e).__name__}）",
                fg="yellow",
                err=True,
            )
        return None

    return provide


@sources_app.command("page")
def sources_page(
    drafts: DraftsOpt = None,
    todo: TodoOpt = None,
    out: Annotated[str, typer.Option(help="書き出すページ（HTML）")] = "data/sources-page.html",
    items_out: Annotated[
        str | None,
        typer.Option(
            "--items",
            help="ページのカードの一覧（JSON）も書く。任せた確かめは、各カードの k を鍵にして"
            "答える",
        ),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """下書きを、スマホで「合っている／違う」を押すページ（HTML）にする。Claude が載せる。

    元の資料の該当ページの画像（koten sources locate が作る）は、ページの隣の img/ に置く。
    --items：ページに入れたカードの一覧を、そのまま JSON に書く（任せた確かめが鍵 k と種類
    kind を読む。事実のカードは "read": true も答える）。
    """
    import json
    from pathlib import Path

    from koten.sources.check import (
        SourcesError,
        build_page,
        interp_texts,
        page_items,
        with_series_data,
    )

    s = _settings(settings)
    try:
        data = with_series_data(_source_drafts(drafts, todo, s, undecided_only=True), s.config_dir)
        items = page_items(
            data,
            excerpt=_series_excerpt(s),
            renderings=interp_texts(s.config_dir),
            config_dir=s.config_dir,
        )
        html = build_page(data, items=items, config_dir=s.config_dir)
    except (OSError, ValueError, KeyError, SourcesError) as e:
        typer.secho(f"下書きを読めません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html, "utf-8")
    if items_out:
        listed = Path(items_out)
        listed.parent.mkdir(parents=True, exist_ok=True)
        listed.write_text(json.dumps(items, ensure_ascii=False, indent=1) + "\n", "utf-8")
    shown = {
        "series": "統計の系列",
        "senjin": "先人の行",
        "short": "短い言い方",
        "fact": "背景の事実",
        "synopsis": "あらすじ",
        "scene": "人物の状況",
        "target": "的",
        "thesis": "この回の筋",
    }
    kinds = {k: sum(1 for x in items if x["kind"] == k) for k in ("stat", "finding", *shown)}
    leads = len(items) - sum(kinds.values())
    series = "".join(f"{name} {kinds[k]}・" for k, name in shown.items() if kinds[k])
    typer.echo(
        f"{dest} に、統計 {kinds['stat']}・研究 {kinds['finding']}・{series}"
        f"あなたが読む資料 {leads} 件のページを書きました"
    )
    images = [x["img"] for x in items if x.get("img")]
    if images:
        typer.echo(f"該当ページの画像 {len(images)} 枚（ページの隣の img/ に置いて載せる）")
    if items_out:
        typer.echo(f"{items_out} に、ページのカードの一覧（鍵 k・種類 kind）を書きました")


@sources_app.command("compare")
def sources_compare(
    todo: Annotated[
        str,
        typer.Option(help="まだ確かめていない行の一覧（koten sources todo か koten why todo）"),
    ],
    out: Annotated[
        str, typer.Option(help="書き出すページ（HTML）")
    ] = "data/sources-compare/index.html",
    settings: SettingsOpt = None,
) -> None:
    """民間の調査の数字だけを、資料とページごとに並べた、見比べのページにする。Claude が載せる。

    押した結果は、今までの確かめのページと同じ形で保存されるので、sources merge --todo でそのまま
    取り込める。"""
    import json
    from pathlib import Path

    from koten.sources.check import SourcesError, page_items
    from koten.sources.compare import build_compare, groups

    s = _settings(settings)
    try:
        items = page_items(
            _source_drafts(None, todo, s, undecided_only=True), config_dir=s.config_dir
        )
        html = build_compare(items, json.loads(Path(todo).read_text("utf-8")).get("title", ""))
    except (OSError, ValueError, KeyError, SourcesError) as e:
        typer.secho(f"ページを作れません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html, "utf-8")
    docs = groups(items)
    n = sum(len(p.rows) for d in docs for p in d.pages)
    typer.echo(f"{dest} に、数字 {n} 個・資料 {len(docs)} つのページを書きました")


@sources_app.command("merge")
def sources_merge(
    source: Annotated[str, typer.Option("--from", help="ページの結果（{キー: 文書} の JSON）")],
    drafts: DraftsOpt = None,
    todo: TodoOpt = None,
    accept_rest: Annotated[
        bool,
        typer.Option(
            help="押していない統計・CC BY の研究・統計の系列を、AI が確かめた行として入れる"
            "（回で使ったら、承認の前にオーナーか任せた確かめが確かめる）"
        ),
    ] = False,
    delegated: Annotated[
        bool,
        typer.Option(
            help="押したのはオーナーが任せた Claude（独立した Opus）。印は「Claude（オーナーが"
            "任せた）」。事実・あらすじ・人物の状況・的・この回の筋・統計・統計の系列・CC BY の"
            "研究を入れる（増え方は押しに印があるときだけ）。民間の調査・有料の論文・短い言い方・先人は"
            "オーナーが確かめる（--todo と使う）"
        ),
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """ページで押した結果を、config/stats.csv・findings.csv・stat_series.csv・senjin.csv・
    short_lines.csv（短い言い方）・facts.csv（背景の事実）・synopses.csv・scenes.csv（あらすじ・
    人物の状況）・coping_targets.yaml（的）・episode_checks.csv（この回の筋）に書く。

    --delegated：独立した Opus がオーナーの代わりに押した結果（2026-12-10・2026-12-11 オーナー）。
    事実・あらすじ・人物の状況・的・この回の筋と、統計・統計の系列・CC BY の研究を入れる（研究は
    本文の結果の節と取り下げ・訂正の印、系列のつないだ境は印があるときだけ）。オーナーの行
    （確かめが外れたオーナーの系列も）は書き換えない。増え方は、押しに「増え方も確かめた」の印が
    あり、コードが出した行だけ書く（オーナーと同じ）。民間の調査・有料の論文・短い言い方・先人の
    押しは入れない（オーナーが確かめる）。

    書いたあとは `uv run koten db init`（統計・統計の系列）と `uv run koten findings build`
    （研究）で SSD に入れる。押した結果が無いときは {} だけの JSON を --from に渡す。
    短い言い方は「合っている」を押した行だけが入る（--accept-rest でも入らない）。
    """
    import json
    from pathlib import Path

    from koten.db import HUMAN_CHECKER
    from koten.shortlines import DELEGATED_CHECKER
    from koten.sources.check import SourcesError, merge_checks

    s = _settings(settings)
    if accept_rest and todo:
        typer.secho("--todo（回で使った行の確かめ）と --accept-rest は一緒に使えません", fg="red")
        raise typer.Exit(2)
    if delegated and not todo:
        typer.secho(
            "--delegated（任せた確かめ）は、回で使った行の確かめ（--todo）と一緒に使います",
            fg="red",
        )
        raise typer.Exit(2)
    checker = DELEGATED_CHECKER if delegated else HUMAN_CHECKER
    try:
        checks = json.loads(Path(source).read_text("utf-8"))
        if not isinstance(checks, dict):
            raise SourcesError(f"{source} は {{キー: 文書}} の形ではありません")
        data = _source_drafts(drafts, todo, s, pressed=checks)
        res = merge_checks(data, checks, s.config_dir, accept_rest=accept_rest, checker=checker)
    except (OSError, ValueError, KeyError, SourcesError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if delegated:
        typer.echo(f"任せた確かめ（{DELEGATED_CHECKER}）として入れました")
    who = "任せた確かめで確かめた" if delegated else "人が確かめた"
    typer.echo(
        f"{who}行：統計 {len(res.stats_added)}・研究 {len(res.findings_added)}"
        + (f"・統計の系列 {len(res.series_added)}" if res.series_added else "")
        + (
            f"／AI が確かめた行：統計 {len(res.stats_ai)}・研究 {len(res.findings_ai)}"
            + (f"・統計の系列 {len(res.series_ai)}" if res.series_ai else "")
            if accept_rest
            else ""
        )
    )
    for name, ids in (
        (f"{who}統計", res.stats_added),
        (f"{who}研究", res.findings_added),
        ("AI が確かめた統計", res.stats_ai),
        ("AI が確かめた研究", res.findings_ai),
        (f"{who}統計の系列", res.series_added),
        ("AI が確かめた統計の系列", res.series_ai),
        ("外した古い統計", res.stats_removed),
        ("違う・使わない", res.rejected),
    ):
        if ids:
            typer.echo(f"  {name}：{'、'.join(ids)}")
    if res.senjin_added:
        typer.echo(f"先人の行：{len(res.senjin_added)}（{'、'.join(res.senjin_added)}）")
    if res.short_added:
        typer.echo(f"短い言い方：{len(res.short_added)}（{'、'.join(res.short_added)}）")
    for name, ids in (
        (f"{who}背景の事実", res.facts_added),
        ("AI が確かめた背景の事実", res.facts_ai),
        ("台帳から外した背景の事実", res.facts_removed),
        (f"{who}あらすじ", res.synopses_verified),
        ("「違う」で下書きに戻したあらすじ", res.synopses_back),
        (f"{who}人物の状況", res.scenes_verified),
        ("「違う」で下書きに戻した人物の状況", res.scenes_back),
        (f"{who}的", res.targets_accepted),
        ("この回の筋を押した回", res.thesis_checked),
    ):
        if ids:
            typer.echo(f"  {name}：{'、'.join(ids)}")
    if res.short_orphaned:
        typer.secho(
            f"元の行が無くなった短い言い方：{'、'.join(res.short_orphaned)}（使えなくなりました）",
            fg="yellow",
        )
    for why in res.skipped:
        typer.secho(f"  入れなかった：{why}", fg="yellow")
    if res.unchecked and not accept_rest:
        typer.echo(f"  まだ押していない {res.unchecked} 件")
    if res.unknown:
        typer.secho(
            f"  下書きに無い結果 {len(res.unknown)} 件は読みませんでした"
            "（直す前の下書きの結果や、ほかの回の確かめなど）",
            fg="yellow",
        )
    if res.stats_held:
        typer.secho(
            "保留にした統計（任せた確かめを外した）：" + "、".join(res.stats_held), fg="yellow"
        )
    if res.findings_reopened:
        typer.secho(
            "下書きに戻した研究（任せた確かめを外した）：" + "、".join(res.findings_reopened),
            fg="yellow",
        )
    if res.stats_added or res.stats_ai or res.stats_removed or res.stats_held:
        typer.echo("統計を SSD に入れる：uv run koten db init")
    for sid in res.series_downgraded:
        typer.echo(f"{sid}：部分を足した・直したので AI の行に戻した。数を取ってから確かめ直す")
    for sid in res.series_label_kept:
        typer.secho(f"{sid}：ラベルは台帳のまま（オーナーが直した言い方を残す）", fg="yellow")
    if res.series_owner_kept:
        typer.secho(
            "確かめ済みの系列なので、下書きでは書き換えなかった："
            + "、".join(res.series_owner_kept),
            fg="yellow",
        )
    for sid in res.series_held:
        withdrawn = (
            "前の確かめも外した（戻しても、回で使う前にもう一度確かめる）。"
            if sid in res.series_unconfirmed
            else ""
        )
        typer.secho(
            f"{sid}：「違う」が押されたので保留にした（台本で使わず、数も取らない）。{withdrawn}"
            f"戻すときは uv run koten stats hold --series {sid} --release",
            fg="yellow",
        )
    if res.series_joins_dropped:
        typer.secho(
            "つないだ境の「確かめた」に印が無いので、つながずに入れた："
            + "、".join(res.series_joins_dropped),
            fg="yellow",
        )
    if res.series_joins_unused:
        typer.secho(
            "使われていないつないだ境は入れなかった：" + "、".join(res.series_joins_unused),
            fg="yellow",
        )
    if res.series_trend_dropped:
        typer.secho(
            "つないだ境をつながなかったので、増え方も入れなかった："
            + "、".join(res.series_trend_dropped),
            fg="yellow",
        )
    if res.trend_delegated:
        typer.secho(
            "増え方も入れた（任せた確かめ）：" + "、".join(res.trend_delegated),
            fg="yellow",
        )
    if res.series_added or res.series_ai:
        typer.echo("統計の系列を SSD に入れる：uv run koten db init")
    if res.findings_added or res.findings_ai or res.findings_reopened:
        typer.echo("研究を SSD に入れる：uv run koten findings build")
    if res.facts_added or res.facts_ai or res.facts_removed:
        typer.echo("背景の事実を SSD に入れる：uv run koten facts build")
    if res.synopses_verified or res.synopses_back or res.scenes_verified or res.scenes_back:
        typer.echo(
            "あらすじ・人物の状況を SSD に入れる（Mac）：uv run koten story build"
            "（下書きに戻した行は uv run koten story draft --episode latest で書き直す）"
        )
    if res.targets_accepted or res.thesis_checked:
        typer.echo(
            "config/coping_targets.yaml・config/episode_checks.csv を git add・commit・push する"
        )


@sources_app.command("locate")
def sources_locate(
    drafts: Annotated[str, typer.Option(help="下書き（JSON）。見つけた場所を書き足す")],
    passages: Annotated[
        str | None,
        typer.Option(help="研究の結果の文（調べ役が論文から写したもの。JSON の配列）"),
    ] = None,
    img: Annotated[str, typer.Option(help="該当ページの画像を置く所")] = "data/sources-img",
    cache: Annotated[str, typer.Option(help="取った資料を置く所")] = "data/sources-cache",
    settings: SettingsOpt = None,
) -> None:
    """元の資料の該当箇所を探す：統計は PDF の該当ページの画像に印を付け、研究は結果の文を確かめる。

    資料は net.py で取る（間隔を空け、同じ URL は取り直さない）。
    pdftotext・pdftoppm・ffmpeg を使う。
    """
    import json
    from collections import Counter
    from pathlib import Path

    from koten.sources.locate import check_passages, link_private, locate_stat
    from koten.survey_publishers import load_publishers

    s = _settings(settings)
    publishers = load_publishers(s.config_dir)
    path = Path(drafts)
    data = json.loads(path.read_text("utf-8"))
    fetcher = _make_fetcher(s, Path(cache))

    def fetch(url: str, rel: str) -> Path:
        return fetcher.fetch(url, rel)[0]

    how: Counter[str] = Counter()
    missing = []
    for d in data.get("stats", []):
        if publishers and publishers.private(d.get("url", "")):
            link_private(d)
            how["private"] += 1
            continue
        try:
            got = locate_stat(d, fetch, Path(img))
        except Exception as e:  # 1件の失敗で全部を止めない（資料が開けない・壊れた PDF など）
            d["located"] = got = "none"
            d["jump"] = d.get("doc_url") or d["url"]
            missing.append(f"{d['stat_id']}（{type(e).__name__}）")
        how[got] += 1
        if got == "none" and not any(m.startswith(d["stat_id"]) for m in missing):
            missing.append(d["stat_id"])
    if passages:
        found = {p["finding_id"]: p for p in json.loads(Path(passages).read_text("utf-8"))}
        for d in data.get("findings", []):
            p = found.get(d["finding_id"])
            if not p:
                continue
            for k in ("passages", "landing_url", "fulltext_url", "fragment"):
                if p.get(k):
                    d[k] = p[k]
            try:
                dropped = check_passages(d, fetch)
            except Exception as e:
                d["passages"] = []
                dropped = [f"本文を取れない（{type(e).__name__}）"]
            for t in dropped:
                typer.secho(f"  {d['finding_id']}：本文に無い文を外した：{t}", fg="yellow")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
    words = {"whole": "行に印", "parts": "行に印", "html": "文に飛ぶ", "page": "ページだけ"}
    words |= {"hint": "ページだけ", "none": "見つからない", "private": "民間の調査（リンクだけ）"}
    typer.echo("統計：" + "・".join(f"{words.get(k, k)} {n}" for k, n in sorted(how.items())))
    if missing:
        typer.secho(f"  見つからない：{'、'.join(missing)}", fg="yellow")
    n = sum(1 for d in data.get("findings", []) if d.get("passages"))
    if passages:
        typer.echo(f"研究：結果の文が本文にあった {n} 件")


@sources_app.command("todo")
def sources_todo(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    out: Annotated[
        str | None, typer.Option(help="書き出す先（省くと docs/checks/<回>.json）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """回で使った行のうち、まだ確かめていない行を書き出す（SSD と config だけを読む）：統計・系列・
    研究（オーナーが元の資料で確かめる）、背景の事実・あらすじ・人物の状況・的・この回の筋
    （オーナーか、オーナーが任せた Claude が確かめる）。

    系列は、回で読んだ記号（keys）も書く（確かめのカードに、その回で読む文を出す）。
    GitHub に入れて Claude に渡すと、その行だけの確かめのページができる。
    """
    import json
    from datetime import date
    from pathlib import Path

    from koten.config import REPO_ROOT
    from koten.db import connect
    from koten.media.produce import ProduceError, load_episode, unchecked_parts

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    try:
        ep = load_episode(conn, s.ssd_root, episode, s.config_dir)
    except (ProduceError, KeyError, ValueError) as e:
        typer.secho(f"回を読めません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    try:
        parts = unchecked_parts(ep, s.config_dir)
    except ValueError as e:  # 的の一覧・この回の筋の台帳（episode_checks.csv）が読めない
        typer.secho(f"台帳を読めません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    todo = {"episode_id": episode, "made": date.today().isoformat(), **parts}
    if not any(parts[k] for k in parts if k != "keys"):
        typer.echo(
            "この回で使った統計・研究・事実・あらすじ・人物の状況・的・この回の筋は、"
            "どれも確かめ済みです"
        )
        return
    dest = Path(out) if out else REPO_ROOT / "docs" / "checks" / f"{episode}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(todo, ensure_ascii=False, indent=1) + "\n", "utf-8")
    typer.echo(
        f"{dest} に、確かめが要る統計 {len(todo['stats'])}・系列 {len(todo['series'])}・"
        f"研究 {len(todo['findings'])}・あらすじ {len(todo['synopses'])}・"
        f"人物の状況 {len(todo['scenes'])}・事実 {len(todo['facts'])}・"
        f"的 {len(todo['targets'])}・この回の筋 {1 if todo['thesis'] else 0} 件を書きました。"
        "git add docs/checks config/synopses.csv config/scenes.csv → commit → push して、"
        "Claude に「この回の確かめのページを作って」と伝える"
    )


short_app = typer.Typer(
    no_args_is_help=True,
    help="回で使う短い言い方（オーナーか、オーナーが任せた Claude が確かめた台帳）",
)
app.add_typer(short_app, name="short")


@short_app.command("todo")
def short_todo_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    out: Annotated[
        str | None, typer.Option(help="書き出す先（省くと docs/checks/<回>-short.json）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """回に要る短い言い方のうち、台帳に無い・元の行が変わって確かめ直しが要る行を書き出す
    （SSD だけを読む）。

    GitHub に入れて Claude に渡すと、その行の下書きと、確かめのページができる。
    """
    import json
    from datetime import date
    from pathlib import Path

    from koten.config import REPO_ROOT
    from koten.db import connect
    from koten.script.data import load_plan_senjin
    from koten.script.s_run import used_short
    from koten.shortlines import KIND_JA, OPTIONAL_KINDS, OPTIONAL_USE, short_todo

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    row = conn.execute("SELECT plan_json FROM episodes WHERE episode_id = ?", (episode,)).fetchone()
    try:
        plan = json.loads(row[0]) if row is not None and row[0] else None
    except ValueError:
        plan = None
    if not isinstance(plan, dict):
        typer.secho(f"回 {episode} の企画を読めません", fg="red", err=True)
        raise typer.Exit(2)
    try:
        lines = short_todo(plan, s.config_dir)
        checked, _ = load_plan_senjin(plan, s.config_dir)
    except (OSError, ValueError) as e:
        # 短い言い方・元の台帳・除外カテゴリの言葉（blocked_keywords.yaml）・先人の台帳・的の一覧が
        # 読めない（ShortLinesError・FindingsError・SenjinError・TargetsError はどれも ValueError の
        # 仲間）
        typer.secho(f"短い言い方を調べられません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    # 台本は、オーナーが確かめた先人の行だけを読む（koten script はほかの行の章を先人なしで書く。
    # Ruling R5・R17）。ほかの行の短い言い方は確かめに出さず、元の行が無いことで止めもしない。
    # 台帳にあってオーナーがまだ確かめていない行は、外したことを言う
    unchecked = sorted(
        {
            x["ref_id"]
            for x in lines
            if x["kind"] == "senjin" and x["ref_id"] not in checked and x["state"] != "no_base"
        }
    )
    lines = used_short(lines, checked)
    if unchecked:
        typer.secho(
            f"先人の行 {'・'.join(unchecked)} は、オーナーがまだ確かめていないので外しました"
            "（台本でも読みません。確かめるなら uv run koten senjin list）",
            fg="yellow",
        )
    gone = [x for x in lines if x["state"] == "no_base"]
    if spare := [x["short_id"] for x in gone if x["kind"] in OPTIONAL_KINDS]:
        # 企画のあとで、的の一覧から外れた提案など。無くても台本は書けるので、知らせて外す
        typer.secho(
            f"元の行が無いので外しました（{'・'.join(spare)}）。無くても台本は書けます",
            fg="yellow",
        )
        lines = [x for x in lines if x["short_id"] not in spare]
    if need := [x["short_id"] for x in gone if x["kind"] not in OPTIONAL_KINDS]:
        typer.secho(
            f"元の行が見つかりません（{'・'.join(need)}）。"
            "git pull で最新の台帳を取ってから、もう一度実行してください",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    if not lines:
        typer.echo(
            "この回の短い言い方は、どれも確かめ済みです（オーナーか、オーナーが任せた Claude）"
        )
        return
    todo = {"episode_id": episode, "made": date.today().isoformat(), "short": lines}
    dest = Path(out) if out else REPO_ROOT / "docs" / "checks" / f"{episode}-short.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(todo, ensure_ascii=False, indent=1) + "\n", "utf-8")
    optional = [x for x in lines if x["kind"] in OPTIONAL_KINDS]
    typer.echo(
        f"{dest} に、確かめが要る短い言い方 {len(lines)} 件を書きました。"
        "GitHub に入れて、Claude に「この回の短い言い方を下書きして」と伝える"
    )
    for kind in OPTIONAL_KINDS:
        if ids := [x["short_id"] for x in optional if x["kind"] == kind]:
            typer.echo(
                f"うち {len(ids)} 件（{'・'.join(ids)}）は、{KIND_JA[kind]}。"
                f"無くても台本は書けるが、確かめると、{OPTIONAL_USE[kind]}"
            )


@short_app.command("accept")
def short_accept_cmd(
    drafts: Annotated[
        str, typer.Option(help="短い言い方の下書き（docs/research/…-source-drafts.json）")
    ],
    id_: Annotated[
        list[str] | None,
        typer.Option("--id", help="この short_id の行だけ（何度でも。省くと下書きの全部）"),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """オーナーが任せた確かめ（2026-12-09 オーナー「アは基本あなたの判断でおねがい」）：
    Claude が元の文（先人は出典の本文も）と比べて確かめた下書きを、その印で台帳に書く。

    確かめは書く前に Claude がする。迷う行は入れずに、ページでオーナーに見せる
    （sources page）。オーナーが確かめた今の行は置き換えない。
    """
    from datetime import date
    from pathlib import Path

    from koten.sources.check import accept_short, read_drafts

    s = _settings(settings)
    try:
        res = accept_short(
            read_drafts(Path(drafts)), s.config_dir, day=date.today().isoformat(), ids=id_
        )
    except (OSError, ValueError) as e:  # SourcesError・ShortLinesError は ValueError の仲間
        typer.secho(f"短い言い方を台帳に書けません：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    if res.added:
        typer.echo(f"台帳に {len(res.added)} 行を書きました（Claude（オーナーが任せた））：")
        for sid in res.added:
            typer.echo(f"  {sid}")
    if res.kept:
        typer.echo(f"オーナーが確かめた行なので置き換えませんでした：{'・'.join(res.kept)}")
    if not (res.added or res.kept):
        typer.echo("下書きに短い言い方がありません")
        return
    if res.added:
        typer.echo("config/short_lines.csv を commit・push してください")


ref_app = typer.Typer(
    no_args_is_help=True, help="資料の台帳（時代の解釈・昔の辞書・古い訳）と、その本文"
)
app.add_typer(ref_app, name="ref")


def _registry(s: Settings):
    from koten.ref.registry import RefError, read_registry

    try:
        return read_registry(s.config_dir)
    except RefError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e


@ref_app.command("check")
def ref_check(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="判定の理由を全部出す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """config/ref_works.csv・ref_people.csv を読み、1冊ずつ権利を判定する（何も書き込まない）。"""
    from collections import Counter

    from koten.db import db_path

    s = _settings(settings)
    works = _registry(s)
    if not works:
        typer.echo("台帳（config/ref_works.csv）に資料がありません")
        return
    ssd_license: dict[str, str] = {}
    limited: dict[str, str] = {}
    if db_path(s.ssd_root).exists():
        from koten.db import connect
        from koten.ref.ndl import restrictions
        from koten.ref.store import restrict

        conn = connect(s.ssd_root)
        ssd_license = dict(conn.execute("SELECT ref_id, license FROM ref_works").fetchall())
        limited = restrictions(conn, works)
        restrict(works, limited)
    from koten.ref.registry import review_hash

    for w in works:
        mark = "使える" if w.usable else "使えない"
        review = ""
        if w.reviewed_license and not w.review_stale:
            review = f"（判定 {w.computed} → 人の確認 {w.reviewed_by} {w.reviewed_at}）"
        typer.secho(
            f"{w.ref_id}  {w.label()}  {w.license} {mark}{review}",
            fg="green" if w.usable else "yellow",
        )
        if verbose or not w.usable or w.reviewed_license:
            typer.echo(f"    {w.computed_reason}")
        if w.review_stale:
            typer.secho(
                "    → 人の確認のあとで、確認が要る理由が変わった（または reviewed_hash が無い）。"
                "上の理由を確かめ直し、reviewed_hash を書き直す",
                fg="yellow",
            )
        if w.computed == "NEEDS_REVIEW" and (not w.reviewed_license or w.review_stale):
            typer.echo(
                "    → 確かめたら ref_works.csv の reviewed_license に PD_JP か COPYRIGHTED と、"
                f"reviewed_hash に {review_hash(w.computed_reason)}、"
                "reviewed_by・reviewed_at・review_note を書く"
            )
    count = Counter(str(w.license) for w in works)
    typer.echo("、".join(f"{k} {v}" for k, v in sorted(count.items())))
    usable_now = {w.ref_id for w in works if w.usable}
    stale = sorted(
        rid
        for rid, lic in ssd_license.items()
        if lic in ("PD_JP", "CC0", "CC_BY") and rid not in usable_now
    )
    if stale:
        typer.secho(
            f"SSD ではまだ使える扱いの資料があります（{'、'.join(stale)}）。"
            "uv run koten ref build で直す",
            fg="yellow",
        )


@ref_app.command("build")
def ref_build(settings: SettingsOpt = None) -> None:
    """台帳と、確かめた本文（renderings.csv・dict_entries.csv）と、取り込んだ古い英訳（HDD）から
    SSD の表を作り直す。"""
    from koten.db import connect
    from koten.ref.ndl import restrictions, sync_snapshots
    from koten.ref.registry import RefError
    from koten.ref.standardebooks import editions, forget_unusable, load_imported
    from koten.ref.store import build_refs
    from koten.ref.texts import TextsError

    s = _settings(settings)
    works = {w.ref_id: w for w in _registry(s)}
    conn = connect(s.ssd_root)
    try:
        hdd = s.require_hdd()
    except HddNotConnectedError:
        # 辞書の語釈だけを直したときなど。取り込んだ英訳は SSD にあるものを残す
        hdd, imported = None, None
        typer.secho(
            "HDD が未接続なので、取り込んだ古い英訳は SSD にあるもの（使える資料の分）を残します。"
            "使えなくなった資料の HDD の本文・画像は、"
            "HDD をつないで ref build をしたときに消します",
            fg="yellow",
        )
    if hdd is not None:
        sync_snapshots(conn, hdd)
    # 国会図書館のマニフェストで保護期間満了ではなかった資料は、台帳がどうであれ使わない
    limited = restrictions(conn, list(works.values()))
    for ref_id, why in limited.items():
        typer.secho(
            f"{ref_id}：{why}。この資料は使いません（台帳の ndl_access を直す）", fg="yellow"
        )
    # 厳しくなった判定は、ほかの設定（sources.yaml など）の読み込みで止まる前に SSD に届ける
    import copy

    from koten.ref.store import restrict, tighten

    early = [copy.copy(w) for w in works.values()]
    restrict(early, limited)
    for ref_id in tighten(conn, early):
        typer.secho(f"{ref_id} は使えなくなりました（SSD から本文を外しました）", fg="yellow")
    if hdd is not None:
        from koten.ref import gutenberg
        from koten.ref.standardebooks import EditionError

        try:
            eds = editions(s.sources.get("standardebooks") or {})
            gut = gutenberg.editions(s.sources.get("gutenberg") or {})
        except (EditionError, gutenberg.GutenbergError) as e:
            typer.secho(f"sources.yaml：{e}", fg="red", err=True)
            raise typer.Exit(2) from e
        removed = forget_unusable(hdd, works, eds, set(limited))
        usable_works = {k: w for k, w in works.items() if k not in limited}
        removed += gutenberg.forget_unusable_raw(hdd, usable_works, gut)
        for line in removed:
            typer.secho(f"使えない資料のものを HDD から消しました：{line}", fg="yellow")
        imported = load_imported(hdd)
    from koten.check.books import BooksError

    try:
        r = build_refs(conn, s.config_dir, imported, restrictions=limited)
    except (RefError, TextsError, BooksError) as e:
        for ref_id in getattr(e, "tightened", []):
            typer.secho(f"{ref_id} は使えなくなったので、SSD では先に使えなくしました", fg="yellow")
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    for ref_id in r.tightened:
        typer.secho(f"{ref_id} は使えなくなりました（SSD から本文を外しました）", fg="yellow")
    typer.echo(
        f"資料 {r.works}（使える {r.usable}）・時代の解釈 {r.renderings}・"
        f"取り込んだ本文 {r.imported}・辞書の語釈 {r.entries}"
    )


@ref_app.command("fetch")
def ref_fetch(
    ref: Annotated[
        list[str] | None, typer.Option(help="台帳の ref_id（くり返し指定できる。省くと全部）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """古い英訳（Standard Ebooks・Project Gutenberg のミラー）を net.py で取り、一節ごとに分けて
    HDD に置く。"""
    import httpx

    from koten.ref import gutenberg
    from koten.ref.standardebooks import EditionError, editions, import_edition

    s = _settings(settings)
    hdd = _hdd(s)
    conf = s.sources.get("standardebooks") or {}
    gconf = s.sources.get("gutenberg") or {}
    try:
        eds = editions(conf)
        geds = gutenberg.editions(gconf)
    except (EditionError, gutenberg.GutenbergError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    works = {w.ref_id: w for w in _registry(s)}
    targets = ref or [*eds, *geds]
    unknown = [t for t in targets if t not in eds and t not in geds]
    if unknown:
        typer.secho(
            "sources.yaml の standardebooks.editions にも gutenberg.editions にも無い ref_id："
            + "、".join(unknown),
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    fetcher = None
    gfetcher = None
    failed = False
    for ref_id in targets:
        work = works.get(ref_id)
        if work is None:
            typer.secho(
                f"{ref_id}：台帳（config/ref_works.csv）にありません。"
                "先に書いて ref check で確かめる",
                fg="yellow",
            )
            failed = True
            continue
        if not work.usable:
            typer.secho(
                f"{ref_id}：{work.license}（{work.computed_reason}）。"
                "使えると判定されるまで取りません",
                fg="yellow",
            )
            failed = True
            continue
        try:
            if ref_id in geds:
                gfetcher = gfetcher or _make_fetcher(s, hdd / "raw" / "gutenberg")
                r = gutenberg.import_edition(
                    hdd, gconf, geds[ref_id], work, gfetcher, log=typer.echo
                )
            else:
                fetcher = fetcher or _make_fetcher(s, hdd / "raw" / "standardebooks")
                r = import_edition(hdd, conf, eds[ref_id], work, fetcher, log=typer.echo)
        except (EditionError, gutenberg.GutenbergError, httpx.HTTPError) as e:
            typer.secho(f"{ref_id}：{e}", fg="red", err=True)
            failed = True
            continue
        typer.echo(
            f"{ref_id}：ファイル {r.files}（今回取得 {r.fetched}）・一節 {r.units} → {r.path}"
        )
    if failed:
        raise typer.Exit(1)
    typer.echo("uv run koten ref build で SSD に入れます")


@ref_app.command("attach")
def ref_attach(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    chapter: Annotated[str, typer.Option(help="章の ID（例：ch2。koten plan の出力にある）")],
    ref_id: Annotated[
        list[str], typer.Option("--id", help="語釈（J-…）か解釈（I-…）の ID。くり返し指定できる")
    ],
    remove: Annotated[bool, typer.Option(help="付けるのではなく外す")] = False,
    force: Annotated[bool, typer.Option(help="script_done などの回にも付ける")] = False,
    settings: SettingsOpt = None,
) -> None:
    """企画の章に、昔の辞書の語釈・時代の解釈（確かめ済み）を付ける・外す。"""
    import json

    import yaml

    from koten.db import connect
    from koten.plan.planner import ref_sec
    from koten.ref.store import load_refs, ref_shas
    from koten.ref.texts import USABLE_STATUS

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    row = conn.execute(
        "SELECT state, plan_json FROM episodes WHERE episode_id = ?", (episode,)
    ).fetchone()
    if row is None:
        typer.secho(f"{episode} という回はありません", fg="red", err=True)
        raise typer.Exit(2)
    if row["state"] not in ("planned", "error") and not force:
        typer.secho(
            f"{episode} は {row['state']} です（付けると台本と合わなくなるので、"
            "--force を付けて、あとで koten script --force で作り直す）",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    plan = json.loads(row["plan_json"])
    ch = next((c for c in plan["chapters"] if c["chapter_id"] == chapter), None)
    if ch is None:
        ids = "、".join(c["chapter_id"] for c in plan["chapters"])
        typer.secho(f"{chapter} という章はありません（{ids}）", fg="red", err=True)
        raise typer.Exit(2)
    if not remove:
        found = load_refs(conn, ref_id)
        bad = [
            f"{rid}（{'無いか、使えない資料' if rid not in found else found[rid]['status']}）"
            for rid in ref_id
            if rid not in found or found[rid]["status"] != USABLE_STATUS
        ]
        if bad:
            typer.secho(
                f"付けられるのは、確かめ済み（verified）で使える資料の語釈・解釈だけです："
                f"{'、'.join(bad)}（koten ref build のあとか、ref show --all で状態を見る）",
                fg="red",
                err=True,
            )
            raise typer.Exit(2)
    formats = yaml.safe_load((s.config_dir / "formats.yaml").read_text("utf-8"))["formats"]
    spec = next((c for c in formats[plan["format"]]["chapters"] if c["role"] == ch["role"]), {})
    before = ref_sec(spec, ch)
    current = list(ch.get("ref_ids") or [])
    if remove:
        ch["ref_ids"] = [r for r in current if r not in ref_id]
    else:
        ch["ref_ids"] = current + [r for r in ref_id if r not in current]
    after = ref_sec(spec, ch)
    # 語釈・解釈が付いた分だけ、章の目安を伸ばす（外したら戻す）
    ch["target_sec"] = int(ch["target_sec"] + (sum(after) - sum(before)) / 2)
    plan["target_total_sec"] = sum(c["target_sec"] for c in plan["chapters"])
    plan["refs"] = ref_shas(conn, [r for c in plan["chapters"] for r in c.get("ref_ids", [])])
    # 語釈・解釈が入るのは 1.2 から。それより新しい版の企画は、版を下げない
    if plan.get("schema_version", "1.0") < "1.2":
        plan["schema_version"] = "1.2"
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ? WHERE episode_id = ?",
            (json.dumps(plan, ensure_ascii=False), episode),
        )
    refs = "、".join(ch["ref_ids"]) or "なし"
    typer.echo(f"  {chapter} {ch['role']}（{ch['target_sec']}秒）語釈・解釈：{refs}")
    _echo_script_hint(episode, force)


@ref_app.command("ndl-snapshot")
def ref_ndl_snapshot(
    ref: Annotated[str, typer.Option(help="台帳の ref_id（source=ndl の資料）")],
    koma: Annotated[
        str, typer.Option(help="取る画像のコマ（例：1-20,35。all で全部。省くとマニフェストだけ）")
    ] = "",
    size: Annotated[
        str | None, typer.Option(help="画像の大きさ（既定は settings の ndl.image_size）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """国会図書館の資料を一度だけまとめて取る（マニフェストで公開範囲を確かめ、指定のコマの画像）。"""
    from koten.db import connect
    from koten.ref.ndl import NdlError, record_check, take_snapshot

    s = _settings(settings)
    conf = s.section("ndl")
    if not conf.get("fetch_enabled"):
        typer.secho(
            "国会図書館からの取得は止めてあります（settings.toml の [ndl] fetch_enabled）。"
            "取るときは true にしてください"
            "（一度だけまとめて取る方針。docs/decisions.md の D-003）",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)
    works = {w.ref_id: w for w in _registry(s)}
    work = works.get(ref)
    if work is None:
        typer.secho(f"{ref} は台帳（config/ref_works.csv）にありません", fg="red", err=True)
        raise typer.Exit(2)
    hdd = _hdd(s)
    fetcher = _make_fetcher(s, hdd / "raw" / "ndl")
    try:
        snap = take_snapshot(
            hdd,
            work,
            fetcher,
            koma=koma,
            size=size or conf.get("image_size", "full"),
            log=typer.echo,
        )
    except NdlError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    record_check(connect(s.ssd_root), snap)
    pd = "保護期間満了" if snap.access == "internet_pd" else "保護期間満了ではない"
    shown = snap.access_value or "（無し）"
    typer.echo(
        f"{ref}（PID {snap.pid}）：マニフェストの公開範囲「{shown}」→ {pd}。"
        f"全{snap.koma_total}コマのうち、取った画像 {len(snap.images)}コマ"
    )
    if snap.stopped:
        typer.secho(snap.stopped, fg="yellow")
        raise typer.Exit(1)
    typer.echo(
        "使うコマは、画面（https://dl.ndl.go.jp/pid/"
        + snap.pid
        + "）で公開範囲を人が確かめてください"
    )


@ref_app.command("show")
def ref_show(
    passage: Annotated[str | None, typer.Option(help="一節の番号（例：lunyu:1.1）")] = None,
    word: Annotated[
        str | None, typer.Option(help="語（例：普通）。見出し語を含む語釈を出す")
    ] = None,
    all_status: Annotated[
        bool, typer.Option("--all", help="確かめ中（transcribed・imported）のものも出す")
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """SSD に入った時代の解釈・昔の辞書の語釈を読む（koten ref build のあと）。"""
    from koten.db import connect
    from koten.ref.store import entries_for_words, renderings_for_passage

    if not (passage or word):
        typer.secho("--passage か --word を付けてください", fg="red", err=True)
        raise typer.Exit(2)
    conn = connect(_settings(settings).ssd_root)
    rows = []
    if passage:
        rows += renderings_for_passage(conn, passage, verified_only=not all_status)
    if word:
        rows += entries_for_words(conn, word, verified_only=not all_status)
    if not rows:
        typer.echo("見つかりません（koten ref build のあとか、--all で確かめ中のものも見る）")
        return
    for r in rows:
        rid = r.get("rendering_id") or r.get("entry_id")
        head = r.get("passage_key") or f"{r['headword']}（{r['headword_kana']}）{r['sense'] or ''}"
        typer.secho(
            f"{rid}  {head}  [{r['status']}]", fg="green" if r["status"] == "verified" else "yellow"
        )
        typer.echo(f"    {r['display_text'] or r['text']}")
        if r.get("reading"):
            typer.echo(f"    読み：{r['reading']}")
        typer.echo(f"    出典：{r['ref_credit']}　{r['locator']}")


check_app = typer.Typer(
    no_args_is_help=True,
    help="今の本（著作権あり）での照合。判定だけを残し、本の文は保存しない（SPEC R8）",
)
app.add_typer(check_app, name="check")


def _episode_holds(s: Settings, conn, episode: str, current) -> list:
    """回の照合の保留（台本の文と、台本で使った自前の訳の文。訳が台本のあとで変わった回も。M8b）。"""
    import json

    from koten.check.store import holds, translation_holds
    from koten.script.data import EpisodeData

    row = conn.execute(
        "SELECT script_json FROM episodes WHERE episode_id = ?", (episode,)
    ).fetchone()
    script = json.loads(row["script_json"]) if row and row["script_json"] else {}
    readings = EpisodeData.load(conn, s.ssd_root, episode).readings if script else {}
    return holds(conn, episode, current) + translation_holds(conn, script, readings)


def _episode_claims(s: Settings, episode: str, *, everything: bool = True):
    """回の台本と、その文（主張）の一覧。台本が無ければ止める。"""
    import json

    from koten.check.claims import claims
    from koten.db import connect
    from koten.plan.persona import PersonaError
    from koten.plan.targets import TargetsError
    from koten.sayings import SayingsError
    from koten.script import gates
    from koten.script.data import EpisodeData
    from koten.senjin import SenjinError
    from koten.shortlines import ShortLinesError

    conn = connect(s.ssd_root)
    row = conn.execute(
        "SELECT script_json FROM episodes WHERE episode_id = ?", (episode,)
    ).fetchone()
    if row is None or not row["script_json"]:
        typer.secho(f"{episode} の台本がありません（koten script が先）", fg="red", err=True)
        raise typer.Exit(2)
    script = json.loads(row["script_json"])
    try:
        data = EpisodeData.load(conn, s.ssd_root, episode, config_dir=s.config_dir)
    except (ShortLinesError, SenjinError, SayingsError, TargetsError, PersonaError) as e:
        typer.secho(f"台帳を読めない：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    resolver = gates.resolver_for(data, script)
    return conn, claims(script, resolver, everything=everything)


def _shiyaku_claims(s: Settings, shiyaku_id: str):
    """自前の訳と、その文の一覧（M8b）。訳が無ければ止める。"""
    from koten.check.claims import text_claims
    from koten.db import connect
    from koten.shiyaku.store import get

    conn = connect(s.ssd_root)
    sy = get(conn, shiyaku_id)
    if sy is None:
        typer.secho(f"{shiyaku_id} という訳はありません（koten shiyaku list）", fg="red", err=True)
        raise typer.Exit(2)
    return conn, text_claims(shiyaku_id, sy.text)


def _check_target(s: Settings, episode: str | None, shiyaku: str | None, *, everything=True):
    """照合の相手：回の台本の文か、自前の訳の文。（conn, 文の一覧, 回の ID, 訳の ID）"""
    if bool(episode) == bool(shiyaku):
        typer.secho("--episode か --shiyaku の、どちらか1つを付けてください", fg="red", err=True)
        raise typer.Exit(2)
    if shiyaku:
        conn, current = _shiyaku_claims(s, shiyaku)
        return conn, current, "", shiyaku
    conn, current = _episode_claims(s, episode, everything=everything)
    return conn, current, episode, None


def _books(s: Settings):
    from koten.check.books import BooksError, read_books

    try:
        return read_books(s.config_dir)
    except BooksError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e


@check_app.command("books")
def check_books(settings: SettingsOpt = None) -> None:
    """照合に使う今の本の台帳（config/ref_books.csv）を出す。"""
    from koten.check.books import KINDS, MEDIUMS

    books = _books(_settings(settings))
    if not books:
        typer.echo("台帳（config/ref_books.csv）に本がありません")
    for b in books.values():
        typer.echo(f"{b.book_id}  {b.label()}  {KINDS[b.kind]}・{MEDIUMS[b.medium]}")


@check_app.command("list")
def check_list(
    episode: Annotated[str | None, typer.Option(help="回の ID")] = None,
    shiyaku: Annotated[
        str | None, typer.Option(help="自前の訳の ID（S-…。koten shiyaku list）")
    ] = None,
    everything: Annotated[
        bool, typer.Option("--all", help="一節の無い章の文も出す（オープニングなど）")
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """照合する台本の文（主張）か、自前の訳の文を番号つきで出す。照合した文には判定を付ける。"""
    from koten.check.compare import VERDICTS
    from koten.check.store import holds, latest

    s = _settings(settings)
    conn, current, episode, shiyaku = _check_target(s, episode, shiyaku)
    done = latest(conn, episode, shiyaku_id=shiyaku)
    shown = current if everything or shiyaku else _focus(s, episode)
    for c in shown:
        typer.echo(f"{c.number}（{c.key}・{c.role}）{c.text}")
        for (key, book_id), r in done.items():
            if key != c.key:
                continue
            label = VERDICTS.get(r["verdict"], r["verdict"])
            close = "・言い回しが近い" if r["close_wording"] else ""
            old = "" if r["claim_sha"] == c.sha else "（照合のあと文が変わった）"
            typer.echo(f"    {book_id} {r['locator']}：{label}{close}{old}")
    held = (
        holds(conn, episode, current, shiyaku_id=shiyaku)
        if shiyaku
        else _episode_holds(s, conn, episode, current)
    )
    for h in held:
        typer.secho(f"{'承認できない' if shiyaku else '公開保留'}：{h.reason}", fg="yellow")


def _focus(s: Settings, episode: str):
    return _episode_claims(s, episode, everything=False)[1]


@check_app.command("run")
def check_run(
    claim: Annotated[str, typer.Option(help="文の番号（koten check list の C… か T…）")],
    book: Annotated[str, typer.Option(help="本の ID（config/ref_books.csv の B-…）")],
    page: Annotated[str, typer.Option(help="本の中の場所（例：23ページ）")],
    verdict: Annotated[
        str | None,
        typer.Option(
            help="人が読んで決めた判定（same・differs・not_covered）。付けると AI は使わない"
        ),
    ] = None,
    close: Annotated[
        bool, typer.Option("--close", help="人の判定で、台本の文が本の言い回しに近いとき")
    ] = False,
    note: Annotated[str, typer.Option(help="自分の言葉のメモ（60字まで。本の文は書かない）")] = "",
    by: Annotated[
        str | None, typer.Option(help="照合した人（既定は KOTEN_CHECKER か owner）")
    ] = None,
    keep_clipboard: Annotated[
        bool, typer.Option(help="照合のあと Mac のクリップボードを空にしない")
    ] = False,
    episode: Annotated[str | None, typer.Option(help="回の ID")] = None,
    shiyaku: Annotated[
        str | None, typer.Option(help="自前の訳の ID（S-…。訳の文を照合するとき。M8b）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """台本か自前の訳の1文を、今の本の該当箇所と照らし合わせ、判定だけを残す。

    本の該当箇所は、このあと貼り付けて Ctrl-D で終える（画面には出さない）。
    pbpaste | uv run koten check run … のようにパイプでも渡せる。
    手元の Ollama だけに渡し、保存しない。
    """
    import sys

    from koten.check import compare
    from koten.check.store import holds, record
    from koten.llm import load_prompt

    s = _settings(settings)
    books = _books(s)
    if book not in books:
        typer.secho(f"{book} は台帳（config/ref_books.csv）にありません", fg="red", err=True)
        raise typer.Exit(2)
    conn, current, episode, shiyaku = _check_target(s, episode, shiyaku)
    target = next((c for c in current if c.number == claim), None)
    if target is None:
        typer.secho(
            f"{claim} という文はありません（koten check list で番号を見る）", fg="red", err=True
        )
        raise typer.Exit(2)
    if verdict is not None and verdict not in compare.VERDICTS:
        typer.secho(f"--verdict は {'・'.join(compare.VERDICTS)} のどれか", fg="red", err=True)
        raise typer.Exit(2)
    checker = by or os.environ.get("KOTEN_CHECKER", "").strip() or "owner"
    run_len = share = None
    if verdict is None:
        conf = s.section("llm.check")
        try:
            compare.require_local(conf)
        except compare.CheckError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
        problems = compare.model_problems(conf) + compare.debug_env_problems()
        if problems:
            typer.secho(
                "本の文を手元だけで扱えないので止めます：\n"
                + "\n".join(f"- {p}" for p in problems)
                + "\n（docs/check_guide.md の「Ollama の設定」）",
                fg="red",
                err=True,
            )
            raise typer.Exit(2)
        typer.echo(f"{'訳' if shiyaku else '台本'}の文：{target.text}")
        typer.echo(
            f"{books[book].label()} {page} の該当箇所を貼り付け、最後に Ctrl-D を押してください"
            "（画面には出しません。手元の AI にだけ渡し、保存しません）："
        )
        book_text = compare.read_pasted(sys.stdin)
        typer.echo(f"（{len(book_text)}字を受け取りました）")
        if not keep_clipboard and compare.clear_clipboard():
            typer.echo("（クリップボードを空にしました）")
        if not compare.BOOK_MIN <= len(book_text) <= compare.BOOK_MAX:
            typer.secho(
                f"該当箇所は{compare.BOOK_MIN}〜{compare.BOOK_MAX}字にしてください"
                f"（今は{len(book_text)}字。主張にかかわる所だけ）",
                fg="red",
                err=True,
            )
            raise typer.Exit(2)
        run_len, share = compare.wording(target.own or target.text, book_text)
        close = close or compare.is_close(run_len, share)  # 人の --close は厳しくする向きだけ
        system, user_tpl = load_prompt(
            s.config_dir.parent / "prompts", s.section("check").get("prompt", "check_v1")
        )
        try:
            verdict = compare.ask(
                compare.local_llm(conf), system, user_tpl, target.text, target.context, book_text
            )
        except compare.CheckError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(1) from e
        finally:
            del book_text  # 本の文はここで手放す（どこにも書かない）
        method = f"ollama:{conf.get('model', '')}"
    else:
        method = "human"
    try:
        record(
            conn,
            episode,
            target,
            book_id=book,
            book_label=books[book].label(),
            locator=page,
            verdict=verdict,
            close_wording=close,
            run_len=run_len,
            share=share,
            method=method,
            checked_by=checker,
            note=note,
            shiyaku_id=shiyaku,
        )
    except ValueError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    label = compare.VERDICTS[verdict]
    extra = "（言い回しが本に近い）" if close else ""
    typer.echo(f"{target.number}：{label}{extra}")
    if run_len is not None:
        typer.echo(
            f"    言い回し：共通する最長の並び {run_len}字・4字の並びの {share:.0%} が本にある"
        )
    held = (
        holds(conn, episode, current, shiyaku_id=shiyaku)
        if shiyaku
        else _episode_holds(s, conn, episode, current)
    )
    if held and shiyaku:
        typer.secho(f"この訳は承認できません（{len(held)}件）：", fg="yellow")
        for h in held:
            typer.echo(f"  {h.reason}")
        typer.echo(
            "本の言い回しを使わず、原文と時代の解釈から訳し直してください"
            "（koten shiyaku draft）。新しい訳を同じ本でもう一度照合します"
        )
    elif held:
        typer.secho(f"この回は公開を保留します（{len(held)}件）：", fg="yellow")
        for h in held:
            typer.echo(f"  {h.reason}")
        typer.echo(
            "直すときは、本の言い回しを使わず、原文と古い資料から書き直してください。"
            "直したら同じ本でもう一度照合します"
        )
    elif verdict in ("same", "not_covered"):
        typer.echo("何も変えません")


@check_app.command("status")
def check_status(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """照合の判定の数と、公開を保留する理由を出す（保留があれば終了コード 1）。"""
    from koten.check.compare import VERDICTS
    from koten.check.store import summary

    episode = _episode_id(episode, _connect_ssd(settings))
    conn, current = _episode_claims(_settings(settings), episode)
    counts = summary(conn, episode)
    names = {**VERDICTS, "resolved": "解いた保留"}
    typer.echo(
        "照合："
        + ("、".join(f"{names.get(k, k)} {v}" for k, v in sorted(counts.items())) or "まだ無し")
    )
    held = _episode_holds(_settings(settings), conn, episode, current)
    for h in held:
        typer.secho(f"公開保留：{h.reason}", fg="yellow")
    if held:
        raise typer.Exit(1)
    typer.echo("公開の保留はありません")


@check_app.command("resolve")
def check_resolve(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    key: Annotated[str, typer.Option(help="台本から消えた文の記録の ID（例：ch2-s3#1）")],
    note: Annotated[str, typer.Option(help="解く理由（60字まで）")],
    by: Annotated[str | None, typer.Option(help="解いた人")] = None,
    settings: SettingsOpt = None,
) -> None:
    """台本から消えた文の、照合の保留を解く（文が残っているときは、直して照合し直す）。"""
    from koten.check.store import resolve_gone

    episode = _episode_id(episode, _connect_ssd(settings))
    conn, current = _episode_claims(_settings(settings), episode)
    checker = by or os.environ.get("KOTEN_CHECKER", "").strip() or "owner"
    try:
        n = resolve_gone(conn, episode, current, key, checked_by=checker, note=note)
    except ValueError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"{key} の保留を解きました（{n}件）")


shiyaku_app = typer.Typer(
    no_args_is_help=True,
    help="自前の訳（M8b）：古典の一節を AI が下書きし、判定役と人が確かめる",
)
app.add_typer(shiyaku_app, name="shiyaku")

SHIYAKU_STATUS = {
    "draft": "下書き（コードの確かめが通らない）",
    "flagged": "判定役が止めた（人が読んで決める）",
    "judged": "判定役を通った（人の承認待ち）",
    "approved": "承認済み（台本で使える）",
    "rejected": "使わない",
}


def _shiyaku_or_exit(conn, shiyaku_id: str):
    from koten.shiyaku.store import get

    sy = get(conn, shiyaku_id)
    if sy is None:
        typer.secho(f"{shiyaku_id} という訳はありません（koten shiyaku list）", fg="red", err=True)
        raise typer.Exit(2)
    return sy


@shiyaku_app.command("draft")
def shiyaku_draft(
    passage: Annotated[
        list[str], typer.Option(help="一節の番号（例：lunyu:1.1。何度でも付けられる）")
    ],
    settings: SettingsOpt = None,
) -> None:
    """一節の訳を AI が下書きし、コードの確かめと判定役（別のモデル）に通す。承認は人がする。

    保護期間の切れた日本語訳がある一節は作らない（D-014）。
    """
    from koten.db import connect
    from koten.llm import make_llm
    from koten.ref.texts import load_canon
    from koten.shiyaku.flow import FlowConfig, ShiyakuLLMError, explain_kind, run_flow
    from koten.shiyaku.material import gather
    from koten.shiyaku.store import ShiyakuError, next_id, save

    s = _settings(settings)
    conn = connect(s.ssd_root)
    canon = load_canon(s.config_dir)
    conf = s.section("shiyaku")
    cfg = FlowConfig(**{k: v for k, v in conf.items() if k in FlowConfig.__dataclass_fields__})
    s4 = [r[0] for r in conn.execute("SELECT title FROM s4_titles")]
    drafter = make_llm(s.section("llm.shiyaku"))
    judge = make_llm(s.section("llm.shiyaku_judge"))
    failed = 0
    for key in passage:
        try:
            m = gather(conn, canon, key, min_versions=cfg.min_versions)
        except ShiyakuError as e:
            typer.secho(f"{key}：{e}", fg="red", err=True)
            failed += 1
            continue
        typer.echo(
            f"{key}（{m.title}）：{explain_kind(m.kind)}。元は {m.source['rendering_id']}、"
            f"時代の解釈 {len(m.basis)}件（独立した版 {m.versions()}つ）"
        )
        try:
            sy = run_flow(
                m,
                drafter,
                judge,
                s.config_dir.parent / "prompts",
                cfg,
                shiyaku_id=next_id(conn, key),
                s4_titles=s4,
                log=typer.echo,
            )
        except ShiyakuLLMError as e:
            typer.secho(f"{key}：{e}", fg="red", err=True)
            failed += 1
            continue
        save(conn, sy)
        typer.echo(f"  {sy.shiyaku_id}：{SHIYAKU_STATUS[sy.status]}")
        typer.echo(f"  {sy.text}")
        for x in sy.issues:
            typer.secho(f"  ・{x}", fg="yellow")
        if sy.status in ("judged", "flagged"):
            typer.echo(f"  読んで決める：uv run koten shiyaku show --id {sy.shiyaku_id}")
    if failed:
        raise typer.Exit(1)


@shiyaku_app.command("list")
def shiyaku_list(
    status: Annotated[str | None, typer.Option(help="状態で絞る（judged など）")] = None,
    passage: Annotated[str | None, typer.Option(help="一節の番号で絞る")] = None,
    settings: SettingsOpt = None,
) -> None:
    """自前の訳を、状態と一緒に出す。"""
    from koten.db import connect
    from koten.shiyaku.store import list_shiyaku

    conn = connect(_settings(settings).ssd_root)
    rows = list_shiyaku(conn, status=status, passage_key=passage)
    if not rows:
        typer.echo("自前の訳はまだありません（koten shiyaku draft）")
    for sy in rows:
        label = f"「{sy.label}」と表示" if sy.label else "表示なし"
        typer.echo(f"{sy.shiyaku_id} {sy.passage_key} {SHIYAKU_STATUS[sy.status]}（{label}）")
        typer.echo(f"    {sy.text[:60]}{'…' if len(sy.text) > 60 else ''}")


@shiyaku_app.command("show")
def shiyaku_show(
    id: Annotated[str, typer.Option("--id", help="訳の ID（S-…）")],
    settings: SettingsOpt = None,
) -> None:
    """訳を、元の本文・時代の解釈・判定役の答えと並べて読む（承認の前に読む）。"""
    from koten.check.store import holds
    from koten.db import connect
    from koten.ref.store import load_renderings
    from koten.shiyaku.flow import explain_kind
    from koten.shiyaku.material import describe
    from koten.shiyaku.store import source_problem

    s = _settings(settings)
    conn = connect(s.ssd_root)
    sy = _shiyaku_or_exit(conn, id)
    typer.echo(f"{sy.shiyaku_id}（{sy.passage_key}）：{SHIYAKU_STATUS[sy.status]}")
    typer.echo(f"種類：{explain_kind(sy.kind)}")
    typer.echo(f"画面と説明欄の表示：{sy.label or '（なし）'}")
    rows = load_renderings(conn, [sy.source_id, *sy.basis_ids])
    src = rows.get(sy.source_id)
    typer.echo(f"\n元の本文（{describe(src) if src else sy.source_id}）：")
    typer.echo(f"  {(src or {}).get('text', '（使えなくなった）')}")
    if problem := source_problem(conn, sy):
        typer.secho(f"  ※{problem}", fg="red")
    typer.echo("\n時代の解釈：")
    for rid in sy.basis_ids:
        r = rows.get(rid)
        typer.echo(f"  {describe(r) if r else rid}")
        typer.echo(f"    {r['text'] if r else '（使えなくなった）'}")
    typer.echo("\n訳：")
    sentences = {x.get("n"): x for x in sy.judge_json or []}
    from koten.script.gates import split_sentences

    for n, sent in enumerate(split_sentences(sy.text), start=1):
        x = sentences.get(n) or {}
        mark = {"supported": "○", "divided": "△", "unsupported": "×"}.get(x.get("verdict"), " ")
        sup = "・".join(x.get("supported_by") or [])
        typer.echo(f"  {mark} T{n} {sent}" + (f"（{sup}）" if sup else ""))
        if x.get("problem"):
            typer.secho(f"      {x['problem']}", fg="yellow")
    for x in sy.issues:
        typer.secho(f"・{x}", fg="yellow")
    from koten.check.claims import text_claims

    held = holds(conn, "", text_claims(sy.shiyaku_id, sy.text), shiyaku_id=sy.shiyaku_id)
    for h in held:
        typer.secho(f"今の本との照合：{h.reason}", fg="red")
    if sy.judge:
        typer.echo(f"\n下書き：{sy.drafter}　判定役：{sy.judge}")
    if sy.status in ("judged", "flagged"):
        extra = (
            " --note 判定役の指摘を読んで、問題ないと判断した理由" if sy.status == "flagged" else ""
        )
        typer.echo(f"\n承認する：uv run koten shiyaku approve --id {sy.shiyaku_id}{extra}")
        typer.echo(f"今の本で照合する（任意）：uv run koten check list --shiyaku {sy.shiyaku_id}")


@shiyaku_app.command("approve")
def shiyaku_approve(
    id: Annotated[str, typer.Option("--id", help="訳の ID（S-…）")],
    divided: Annotated[
        bool,
        typer.Option(
            "--divided", help="読み方が分かれる一節だと確かめた（語りで言えるようになる）"
        ),
    ] = False,
    note: Annotated[str, typer.Option(help="メモ（判定役が止めた訳を承認するときは理由）")] = "",
    by: Annotated[
        str | None, typer.Option(help="承認した人（既定は KOTEN_CHECKER か owner）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """訳を読んで承認する（台本で使えるようになる）。"""
    from koten.check.claims import text_claims
    from koten.check.store import holds
    from koten.db import connect
    from koten.shiyaku.store import ShiyakuError, approve

    conn = connect(_settings(settings).ssd_root)
    sy = _shiyaku_or_exit(conn, id)
    held = holds(conn, "", text_claims(sy.shiyaku_id, sy.text), shiyaku_id=sy.shiyaku_id)
    checker = by or os.environ.get("KOTEN_CHECKER", "").strip() or "owner"
    try:
        approve(conn, sy, by=checker, divided=divided, note=note, holds=[h.reason for h in held])
    except ShiyakuError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"{sy.shiyaku_id} を承認しました（{sy.passage_key} の台本で使えます）")


@shiyaku_app.command("reject")
def shiyaku_reject(
    id: Annotated[str, typer.Option("--id", help="訳の ID（S-…）")],
    note: Annotated[str, typer.Option(help="使わない理由")],
    settings: SettingsOpt = None,
) -> None:
    """訳を使わないことにする（承認済みのものも外せる。外した訳を使った回は人の確認へ）。"""
    from koten.db import connect
    from koten.shiyaku.store import reject

    conn = connect(_settings(settings).ssd_root)
    sy = _shiyaku_or_exit(conn, id)
    reject(conn, sy, note=note)
    typer.echo(f"{sy.shiyaku_id} を使わないことにしました")


canon_app = typer.Typer(
    no_args_is_help=True,
    help="古典の一節（論語の章・自省録の段落など）を、悩みの検索の候補にする（M8b）",
)
app.add_typer(canon_app, name="canon")


@canon_app.command("build")
def canon_build(settings: SettingsOpt = None) -> None:
    """資料の本文がある一節から、検索の候補を作る（手元の Ollama が要旨・テーマ・悩みを書く）。

    台本で日本語を出せる一節（古い日本語訳・承認済みの訳がある、または訳の材料がそろっている）
    だけを候補にする。続けて koten embed → koten index build で検索に入る。
    """
    from koten.augment.extract import AugmentConfig, load_themes
    from koten.canon.build import build_canon
    from koten.db import connect
    from koten.llm import make_llm
    from koten.ref.texts import load_canon

    s = _settings(settings)
    hdd = _hdd(s)
    conn = connect(s.ssd_root)
    cfg = AugmentConfig.from_settings(s.section("augment"))
    res = build_canon(
        conn,
        hdd,
        load_canon(s.config_dir),
        make_llm(s.section("llm.augment")),
        s.config_dir.parent / "prompts",
        load_themes(s.config_dir),
        cfg,
        prompt=s.section("canon").get("prompt", "canon_augment_v1"),
        min_versions=int(s.section("shiyaku").get("min_versions", 2)),
        log=typer.echo,
    )
    typer.echo(
        f"古典の一節の候補 {res.candidates} 件（新しく作った {res.made}・前のまま {res.kept}・"
        f"作れなかった {len(res.failed)}・候補にしない {len(res.skipped)}）"
    )
    for key, why in list(res.skipped.items())[:20]:
        typer.echo(f"  候補にしない：{key}（{why[:80]}）")
    typer.echo("続けて：uv run koten embed && uv run koten index build")
    if res.failed:
        raise typer.Exit(1)


@canon_app.command("coverage")
def canon_coverage(settings: SettingsOpt = None) -> None:
    """作品ごとに、古い日本語訳がある一節と、自前の訳が要る一節を数える（D-023 の見積もり）。"""
    from koten.canon.build import coverage
    from koten.db import connect
    from koten.ref.texts import load_canon

    s = _settings(settings)
    rows = coverage(
        connect(s.ssd_root),
        load_canon(s.config_dir),
        min_versions=int(s.section("shiyaku").get("min_versions", 2)),
    )
    if not rows:
        typer.echo("資料の本文がある一節がありません（koten ref build）")
    for c in rows:
        typer.echo(
            f"{c.title}（{c.work}）：一節 {c.passages}　古い日本語訳あり {c.pd}・"
            f"承認済みの訳 {c.approved}・訳を作れる {c.draftable}・材料が足りない {c.missing}"
            f"　古い日本語訳の無い割合 {c.without_pd:.0%}"
        )


episode_app = typer.Typer(no_args_is_help=True, help="回（episodes）")
app.add_typer(episode_app, name="episode")


# --- M6：1本を手で通す（docs/m6_design.md） -------------------------------------

PRODUCE_STEPS = ("voice", "visuals", "render", "kit", "review")


def _media_errors() -> tuple[type[Exception], ...]:
    """動画づくりで出るはずの失敗（どれも何をすればよいかの文を持つ）。トレースバックを出さない。"""
    from koten.media.produce import ProduceError
    from koten.music import MusicLedgerError
    from koten.plan.targets import TargetsError
    from koten.publish_kit.kit import DescriptionError
    from koten.render.ffmpeg import RenderError
    from koten.render.music import MusicError
    from koten.review.actions import ReviewError
    from koten.sayings import SayingsError
    from koten.script.placeholders import UnresolvedPlaceholder
    from koten.senjin import SenjinError
    from koten.shortlines import ShortLinesError
    from koten.visuals.cards import CardError
    from koten.visuals.photos import PhotoError
    from koten.voice.voicevox import VoiceError

    return (
        ProduceError,
        VoiceError,
        CardError,
        PhotoError,
        RenderError,
        MusicError,  # 曲のファイルが無い・読めない
        MusicLedgerError,
        DescriptionError,
        ReviewError,
        HddNotConnectedError,
        UnresolvedPlaceholder,  # 台本のあとで統計・事実が使えなくなった
        ShortLinesError,  # 形式 S の台帳（短い言い方・先人・的）を読めない
        SenjinError,
        SayingsError,
        TargetsError,
        ValueError,  # config/readings.csv の書き方など
    )


def _run_steps(episode: str, steps: list[str], settings: str | None) -> None:
    """動画づくりの段を順に動かす。どこかで止まったら、理由を出して終わる（前の段の結果は残る）。"""
    from koten.db import connect
    from koten.runlock import BusyError, hold, lock_path

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    try:
        # 同じ回を 2 つのターミナルで同時に作ると、途中のファイルを消し合う
        with hold(lock_path(s.ssd_root, f"produce-{episode}")):
            for step in steps:
                typer.secho(f"── {step}", bold=True)
                _run_step(s, conn, episode, step)
    except BusyError as e:
        typer.secho(
            f"ほかのターミナルで、{episode} の動画を作っている途中です。終わってから、もう一度"
            "貼ってください。",
            fg="red",
            err=True,
        )
        raise typer.Exit(1) from e
    except _media_errors() as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e


def _run_step(s: Settings, conn, episode: str, step: str) -> None:
    from koten.media import produce

    if step == "voice":
        m = produce.step_voice(s, conn, episode, log=typer.echo)
        typer.echo(f"音声：{produce._mmss(m.total_sec)}（{len(m.chapters)} 章）")
    elif step == "visuals":
        produce.step_visuals(s, conn, episode, log=typer.echo)
    elif step == "render":
        out, issues = produce.step_render(s, conn, episode, log=typer.echo)
        typer.echo(f"動画：{out}")
        for x in issues:
            typer.secho(f"G7：{x}", fg="yellow")
    elif step == "kit":
        produce.step_kit(s, conn, episode, log=typer.echo)
    elif step == "review":
        _, current = _episode_claims(s, episode)
        holds = _episode_holds(s, conn, episode, current)
        out, blockers = produce.step_review(s, conn, episode, holds=holds, log=typer.echo)
        for b in blockers:
            typer.secho(f"承認できない理由：{b}", fg="red")
        typer.echo(f"ブラウザで開く：open {out}")


@app.command("voice")
def voice_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """台本を VOICEVOX で読み上げ、章ごとの音声と時刻を HDD の media/<回>/voice/ に作る（M6）。"""
    _run_steps(episode, ["voice"], settings)


@app.command("listen")
def listen_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")] = "latest",
    open_: Annotated[bool, typer.Option("--open/--no-open", help="ページをブラウザで開く")] = True,
    settings: SettingsOpt = None,
) -> None:
    """語りの声を通しで聞くページを作って開く（SSD の listen/<回>/。HDD は要らない）。

    台本が決まったら、画面の絵を頼む前に使う。回の状態は変えない。VOICEVOX を起動しておく。"""
    import subprocess
    import sys

    from koten.db import connect
    from koten.media import produce
    from koten.runlock import BusyError, hold, lock_path

    s = _settings(settings)
    conn = connect(s.ssd_root)
    eid = _episode_id(episode, conn)
    try:
        with hold(lock_path(s.ssd_root, f"produce-{eid}")):
            out = produce.step_listen(s, conn, eid, log=typer.echo)
    except BusyError as e:
        typer.secho(f"{eid} の声か動画を、ほかのターミナルで作っています。", fg="red", err=True)
        raise typer.Exit(1) from e
    except _media_errors() as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(f"声を聞くページ：{out}")
    if open_ and sys.platform == "darwin":
        subprocess.run(["open", str(out)], check=False)


@app.command("visuals")
def visuals_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """カードと、語りの画面（形式 S は場面の絵、A〜D は自分の写真）から、画面の切り替えを作る。"""
    _run_steps(episode, ["visuals"], settings)


@app.command("render")
def render_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """ffmpeg で章ごとの動画をつなぎ、完成した mp4 を作る。G7（尺）を確かめる（M6）。"""
    _run_steps(episode, ["render"], settings)


@app.command("how-made")
def how_made(settings: SettingsOpt = None) -> None:
    """チャンネルの概要に一度だけ貼る「作り方」の決まった文を出す（2026-12-20 オーナー 質問1）。

    文は config/how_made.yaml。動画ごとの説明欄には入らない。オーナーが貼る前に確かめたら、
    checked_by に「オーナー」、checked_sha にここで出る値を書く。回の承認は止めない。
    """
    from koten.publish_kit.how_made import HOW_MADE_FILE, HowMadeError, load_how_made

    s = _settings(settings)
    try:
        h = load_how_made(s.config_dir)
    except HowMadeError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if h is None:
        missing = f"チャンネルの概要の作り方の文がありません（config/{HOW_MADE_FILE}）"
        typer.secho(missing, fg="red", err=True)
        raise typer.Exit(2)
    typer.echo("【チャンネルの概要（一度だけ貼る）】")
    typer.echo(h.about_text())
    state = (
        f"オーナーが確かめた（{h.checked_at}）"
        if h.checked
        else "まだオーナーが確かめていない（貼る前に確かめる）"
    )
    typer.echo(f"\n確かめ：{state}　sha：{h.sha}")


@app.command("kit")
def kit_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """説明欄・チャプター・字幕（SRT）・サムネイル3枚を作る（M6）。"""
    _run_steps(episode, ["kit"], settings)


@app.command("review")
def review_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """確認画面（HDD の exports/<回>/review.html）を作る。承認は koten episode approve（M6）。"""
    _run_steps(episode, ["review"], settings)


@app.command("produce")
def produce_cmd(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    start: Annotated[
        str, typer.Option("--from", help="ここから動かす（voice・visuals・render・kit・review）")
    ] = "voice",
    stop: Annotated[
        str,
        typer.Option(
            "--to",
            help="ここまで動かす（例：voice なら音声だけ作り、確認画面で台本と音声を確かめる）",
        ),
    ] = "review",
    settings: SettingsOpt = None,
) -> None:
    """台本のあとの段（音声 → 画面 → 組み立て → 公開用キット → 確認画面）を続けて動かす（M6）。

    --to で途中まで（--to voice で音声だけ）。途中までのときも、最後に確認画面を作る。
    """
    for name, step in (("--from", start), ("--to", stop)):
        if step not in PRODUCE_STEPS:
            typer.secho(f"{name} は {'・'.join(PRODUCE_STEPS)} のどれか", fg="red", err=True)
            raise typer.Exit(2)
    i, j = PRODUCE_STEPS.index(start), PRODUCE_STEPS.index(stop)
    if i > j:
        typer.secho("--from は --to より前の段にしてください", fg="red", err=True)
        raise typer.Exit(2)
    steps = list(PRODUCE_STEPS[i : j + 1])
    if steps[-1] != "review":
        steps.append("review")
    _run_steps(episode, steps, settings)


@episode_app.command("take")
def episode_take(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    audio: Annotated[
        str,
        typer.Option(
            help="自分の声で録った音（m4a・mp3・wav など）。"
            "絶対パスか、今いる場所・回のフォルダからの相対パス"
        ),
    ],
    text: Annotated[str, typer.Option(help="録った言葉（字幕になる）")],
    settings: SettingsOpt = None,
) -> None:
    """物語で振り返る章の「人の一言」を、オーナーの声で入れる（入れるときは自分の声で。一言が
    無くても動画は作れて承認できる。2026-12-20 オーナー）。

    録った音を動画と同じ形式（モノラル・24000Hz・16bit の wav）にそろえて回のフォルダの
    voice/human_take.wav に置き、台本に入れる。入れたら koten produce をやり直す。
    """
    from koten.db import connect
    from koten.media.model import media_dir
    from koten.review.actions import ReviewError, check_take_state, set_human_take
    from koten.voice.take import TAKE_PATH, TakeError, convert_take, resolve_source

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    try:
        if not (text or "").strip():
            raise ReviewError("録った言葉を --text に書いてください（字幕になります）")
        check_take_state(conn, episode)
        media = media_dir(s.require_hdd(), episode)
        seconds = convert_take(resolve_source(audio, media), media)
        set_human_take(conn, episode, audio_path=TAKE_PATH, text=text)
    except (ReviewError, TakeError, HddNotConnectedError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(
        f"{episode}：人の一言（{seconds:.1f} 秒）を入れました。"
        f"動画に入れるには：uv run koten produce --episode {episode}"
    )


@episode_app.command("approve")
def episode_approve(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    note: Annotated[str, typer.Option(help="確認のメモ")] = "",
    settings: SettingsOpt = None,
) -> None:
    """確認画面を見たあとで、回を承認する（reviewed）。承認できない理由があれば止める。"""
    from koten.db import connect
    from koten.media import produce
    from koten.media.model import media_dir
    from koten.review.actions import approve

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    try:
        ep = produce.load_episode(conn, s.ssd_root, episode, s.config_dir)
        _, current = _episode_claims(s, episode)
        holds = _episode_holds(s, conn, episode, current)
        blockers, _ = produce.blockers_for(
            s, ep, holds=holds, media=media_dir(s.require_hdd(), episode), conn=conn
        )
        approve(conn, episode, note=note, blockers=blockers)
    except _media_errors() as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"{episode} を承認しました（reviewed）")


@episode_app.command("reject")
def episode_reject(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    note: Annotated[str, typer.Option(help="直すところ（必ず書く）")],
    to: Annotated[
        str,
        typer.Option(help="戻す状態：script_done（台本はそのまま）か planned（台本から書き直す）"),
    ] = "script_done",
    settings: SettingsOpt = None,
) -> None:
    """確認画面を見て差し戻す。メモを残し、状態を戻す。"""
    from koten.db import connect
    from koten.review.actions import ReviewError, reject

    conn = connect(_settings(settings).ssd_root)
    episode = _episode_id(episode, conn)
    try:
        reject(conn, episode, note=note, to_state=to)
    except ReviewError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"{episode} を {to} に戻しました")


@episode_app.command("list")
def episode_list(
    top: Annotated[int, typer.Option(help="表示する件数（新しい順）")] = 20,
    settings: SettingsOpt = None,
) -> None:
    """回を新しい順に、状態と悩みと一緒に出す。"""
    import json

    from koten.db import connect

    conn = connect(_settings(settings).ssd_root)
    rows = conn.execute(
        "SELECT * FROM episodes ORDER BY created_at DESC, episode_id DESC LIMIT ?", (top,)
    ).fetchall()
    maybe = {
        x[0]
        for x in conn.execute(
            "SELECT DISTINCT episode_id FROM checks WHERE verdict = 'differs' OR close_wording = 1"
        )
    }
    if conn.execute(
        "SELECT 1 FROM checks WHERE shiyaku_id IS NOT NULL AND (verdict = 'differs' "
        "OR close_wording = 1) LIMIT 1"
    ).fetchone():
        # 保留のある訳を使った回があるかもしれない（台本のある回だけを見る）
        maybe |= {r["episode_id"] for r in rows if r["script_json"]}
    s = _settings(settings)
    held = set()
    for eid in maybe & {r["episode_id"] for r in rows}:
        try:
            hc, current = _episode_claims(s, eid)
        except typer.Exit:
            held.add(eid)  # 台本が無くなった回は、念のため保留として出す
            continue
        if _episode_holds(s, hc, eid, current):
            held.add(eid)
    for r in rows:
        review = "　※要確認" if r["review_required"] else ""
        if r["episode_id"] in held:
            review += "　※照合で公開保留（koten check status）"
        worries = "、".join(json.loads(r["worry_ids"]))
        typer.echo(f"{r['episode_id']} 形式{r['format']} {r['state']:11} {worries}{review}")
        if r["state_msg"]:
            typer.echo(f"    {r['state_msg'][:120]}")


@episode_app.command("visuals")
def episode_visuals_cmd(
    every: Annotated[
        float, typer.Option(help="写真を替える間隔の目安（秒）。段落が長いときに何枚要るかを見る")
    ] = 10.0,
    settings: SettingsOpt = None,
) -> None:
    """台本ができた回の画面の内訳と、写真が何枚要るか（同じ写真を直近の回で使わない前提）。"""
    import json
    import os

    from koten.db import connect
    from koten.plan.persona import PersonaError
    from koten.plan.targets import TargetsError
    from koten.sayings import SayingsError
    from koten.script import gates
    from koten.script.data import EpisodeData
    from koten.script.visuals import count_photos, episode_visuals
    from koten.senjin import SenjinError
    from koten.shortlines import ShortLinesError

    s = _settings(settings)
    conn = connect(s.ssd_root)
    rows = conn.execute(
        "SELECT episode_id, script_json FROM episodes WHERE script_json IS NOT NULL "
        "AND state != 'discarded' ORDER BY created_at"
    ).fetchall()
    if not rows:
        typer.echo("台本ができた回がありません")
        return
    cpm = s.chars_per_min()
    names = {
        "photo": "写真",
        "quote_card": "引用カード",
        "title_card": "章タイトル",
        "chart": "統計グラフ",
        "fact_card": "事実カード",
        "ref_card": "資料カード",
        "finding_card": "研究カード",
        "author_card": "著者カード",
        "page_image": "資料の画像",
    }
    per_seg, per_every = [], []
    for r in rows:
        try:
            data = EpisodeData.load(conn, s.ssd_root, r["episode_id"], config_dir=s.config_dir)
        except (ShortLinesError, SenjinError, SayingsError, TargetsError, PersonaError) as e:
            typer.secho(f"{r['episode_id']}：台帳を読めない：{e}", fg="red", err=True)
            raise typer.Exit(1) from e
        script = json.loads(r["script_json"])
        is_s = script.get("format") == "S"
        v = episode_visuals(r["episode_id"], script, gates.resolver_for(data, script), cpm)
        total = sum(v.seconds.values())
        parts = "、".join(
            f"{'場面の絵' if is_s and k == 'photo' else names.get(k, k)} {v.counts[k]}"
            f"（{v.seconds[k] / 60:.1f}分）"
            for k in sorted(v.seconds, key=lambda k: -v.seconds[k])
        )
        typer.echo(f"{v.episode_id}（約{total / 60:.1f}分）：{parts}")
        if is_s:  # 形式 S の語りの画面は場面の絵（写真は使わない。2026-12-27 オーナー）
            continue
        per_seg.append(v.photos(None))
        per_every.append(v.photos(every))
        typer.echo(
            f"    写真：段落ごとに1枚なら {per_seg[-1]}枚、"
            f"{every:.0f}秒ごとに替えるなら {per_every[-1]}枚"
        )
    if not per_seg:
        typer.echo(
            "自分の写真が要る回はありません（形式 S の語りの画面は場面の絵。koten scenes list）"
        )
        return
    window = int(s.section("recency").get("photo_episodes", 5))
    avg_seg = sum(per_seg) / len(per_seg)
    avg_every = sum(per_every) / len(per_every)
    photos_dir = Path(os.path.expanduser(s.raw["paths"].get("photos_dir", "")))
    have = count_photos(photos_dir)
    typer.echo(
        f"1回あたり平均：段落ごとに {avg_seg:.0f}枚、{every:.0f}秒ごとに {avg_every:.0f}枚。"
        f"同じ写真を直近{window}回で使わないなら、"
        f"最低 {avg_seg * window:.0f}〜{avg_every * window:.0f}枚が要ります"
    )
    if have is None and s.hdd_root in photos_dir.parents and not s.hdd_root.parent.exists():
        typer.echo(f"写真のフォルダ（{photos_dir}）は HDD にあります。HDD をつなぐと数えられます")
    elif have is None:
        typer.echo(f"写真のフォルダ（{photos_dir}。settings の paths.photos_dir）がまだありません")
    else:
        short = max(0, round(avg_seg * window) - have)
        typer.echo(
            f"写真のフォルダにある写真：{have}枚（段落ごとに1枚の場合、足りないのは {short}枚）"
        )


@episode_app.command("rename-persona")
def episode_rename_persona(
    episode: Annotated[str, typer.Option(help="回の ID（latest でいちばん新しい回）")],
    settings: SettingsOpt = None,
) -> None:
    """例え話の人物の呼び名を、台帳（config/personas.yaml）の今の呼び名に合わせる。

    AI は呼ばず、企画と台本の呼び名の文字だけを替える。台本を替えた回は script_done に戻るので、
    続けて uv run koten produce --episode latest で声と動画を作り直す。"""
    from koten.db import connect
    from koten.plan.persona import PersonaError
    from koten.script.run import ScriptStateError
    from koten.script.s_run import rename_persona

    s = _settings(settings)
    conn = connect(s.ssd_root)
    episode = _episode_id(episode, conn)
    try:
        old, new, count = rename_persona(conn, s.config_dir, episode)
    except (PersonaError, ScriptStateError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if old == new:
        typer.echo(f"{episode} の例え話の人物は、もう「{new}」です（何も変えていません）")
        return
    typer.echo(f"{episode} の例え話の人物：「{old}」→「{new}」（台本の {count} か所を替えた）")
    if count:
        typer.echo("次：uv run koten produce --episode latest で、声と動画を作り直す")


@episode_app.command("discard")
def episode_discard(
    episode: Annotated[str, typer.Option(help="取り消す回の ID")],
    settings: SettingsOpt = None,
) -> None:
    """試しに作った回などを取り消す（discarded）。再使用間隔と形式の連続の数え方から外れる。"""
    from koten.db import connect

    conn = connect(_settings(settings).ssd_root)
    row = conn.execute("SELECT state FROM episodes WHERE episode_id = ?", (episode,)).fetchone()
    if row is None:
        typer.secho(f"{episode} という回はありません", fg="red", err=True)
        raise typer.Exit(2)
    if row["state"] == "published":
        typer.secho("公開済みの回は取り消せません", fg="red", err=True)
        raise typer.Exit(2)
    with conn:
        conn.execute(
            "UPDATE episodes SET state = 'discarded', state_msg = ? WHERE episode_id = ?",
            (f"取り消し（元の状態：{row['state']}）", episode),
        )
    typer.echo(f"{episode} を取り消しました（元の状態：{row['state']}）")


@app.command()
def serve(
    port: Annotated[int | None, typer.Option(help="ポート（既定は settings の api.port）")] = None,
    settings: SettingsOpt = None,
) -> None:
    """ローカルAPIを 127.0.0.1 で起動する（SSD だけを読み、HDD には触れない）。"""
    import uvicorn

    from koten.api.app import create_app

    s = _settings(settings)
    application = create_app(s.ssd_root, s.section("embed")["model"])
    uvicorn.run(application, host="127.0.0.1", port=port or s.section("api").get("port", 8765))


# --- 統計の系列（段1：e-Stat から複数年の数） -----------------------------------

stats_app = typer.Typer(no_args_is_help=True, help="統計の系列（e-Stat から複数年の数を取る）")
app.add_typer(stats_app, name="stats")

NO_APP_ID = "この環境には e-Stat の ID（KOTEN_ESTAT_APPID）が無い。Mac の .env に書いてから動かす"
POINTS_WARN_BYTES = 5 * 1024 * 1024


def _estat_cache(s: Settings) -> Path:
    """e-Stat の応答とファイルの置き場所。HDD があれば HDD、無ければ data/（Git に入れない）。"""
    from koten.config import REPO_ROOT

    if s.hdd_root.exists():
        return s.hdd_root / "raw" / "estat"
    return REPO_ROOT / "data" / "estat-cache"


def _estat_app_id() -> str:
    """値は返すだけ。画面・ログ・ファイル・例外の文に出してはいけない。"""
    from koten.stats.estat import APP_ID_ENV

    return os.environ.get(APP_ID_ENV, "").strip()


def _estat_failure(label: str, e: Exception) -> str:
    from koten.net import FetchError

    hint = ""
    if isinstance(e, FetchError) and e.status_code == 403:
        hint = "（ID が違うか、使えなくなっている）"
    from koten.net import ApiError
    from koten.stats.estat import EstatError
    from koten.stats.series import SeriesError

    text = str(e)
    if not isinstance(e, (EstatError, ApiError, SeriesError, _ManifestError)):
        # httpx・JSON の読み違いなど。e-Stat の答えと取り違えないよう、例外の名前を前に付ける
        text = f"{type(e).__name__}：{text}" if text else type(e).__name__
    return f"{label}：{text or type(e).__name__}{hint}"


class _ManifestError(ValueError):
    """取得の記録（manifest.jsonl）が読めない。e-Stat の答えの問題ではない。"""


def _read_drafts(path: Path) -> dict:
    """下書き（JSON）を読む。読めない・形が違うときは赤で出して exit 2。

    series のどこかの欄に appId（e-Stat の API の URL など）がある下書きも、赤で出して exit 2
    （値は出さない。e-Stat にも何も聞かない。S3・M3）。"""
    import json

    from koten.sources.check import app_id_note

    try:
        data = json.loads(path.read_text("utf-8"))
        if not isinstance(data, dict) or not all(
            isinstance(i, dict) for i in data.get("series", [])
        ):
            raise ValueError("series の並びがオブジェクトの並びでない")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        typer.secho(f"下書き {path} を読めない：{type(e).__name__}：{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    if leaks := [n for i in data.get("series", []) if (n := app_id_note(i))]:
        for note in leaks:
            typer.secho(note, fg="red", err=True)
        typer.secho(f"下書き {path} は使わない（appId を外してから）", fg="red", err=True)
        raise typer.Exit(2)
    return data


def _estat_failures() -> tuple[type[Exception], ...]:
    """1系列・1項目の失敗として続けてよい例外。httpx.HTTPError は FetchError（秘密を消した文）と
    ファイルの取得の失敗（URL に ID は入らない）の両方を含む。ValueError は JSON の読み違いなど。"""
    from koten.net import ApiError
    from koten.stats.estat import EstatError
    from koten.stats.series import SeriesError

    return (EstatError, ApiError, SeriesError, httpx.HTTPError, ValueError)


def _file_fetch(fetcher: Fetcher, refresh: bool, done: dict | None = None, *, problem=None):
    """files.file_points（と pdf.pdf_points）に渡す fetch。(ファイル, 取った日時) を返す。

    CSV・xlsx・xls でない応答（エラーの HTML・PDF など）は、前の良いファイルを上書きせずに
    断る（F7。problem を渡すと、その決まりで断る）。done を渡すと、同じ URL は 1 回の実行で
    1 回だけ取り、あとは同じ結果（失敗も）を返す（--refresh でも 2 回目は取り直さない。R40）。"""
    from koten.stats.files import file_problem
    from koten.stats.series import SeriesError

    def fetch(url: str, rel: str):
        if done is not None and url in done:
            got = done[url]
            if isinstance(got, Exception):
                why = "この実行で先に失敗したファイル。取り直していない"
                raise SeriesError(f"{got}（{why}）") from got
            return got
        try:
            path = fetcher.fetch(url, rel, refresh=refresh, validate=problem or file_problem)[0]
        except Exception as e:
            if done is not None:
                done[url] = e
            raise
        entry = fetcher.manifest.get(url)
        got = (path, (entry.fetched_at if entry else ""))
        if done is not None:
            done[url] = got
        return got

    return fetch


def _write_json(path: Path, data) -> None:
    """同じ場所の一時ファイルに書いてから置き換える（途中で止まっても前のファイルが残る）。"""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class _EstatRun:
    """1回の実行で Fetcher と EstatClient を1つずつ、要るときに作る。

    取ったファイル・読んだ表も覚える（R40）。"""

    def __init__(self, s: Settings):
        self.s = s
        self._fetcher: Fetcher | None = None
        self._client = None
        self.file_done: dict = {}  # URL → 取ったファイル（1 回の実行で 1 回だけ取る。R40）
        self.grids: dict = {}  # (中身, シート) → 読んだ表（1 回だけ読む。R40）

    def fetcher(self) -> Fetcher:
        if self._fetcher is None:
            cache = _estat_cache(self.s)
            try:
                self._fetcher = _make_fetcher(self.s, cache)
            except (ValueError, TypeError, KeyError) as e:  # manifest.jsonl の読み込みの失敗
                raise _ManifestError(
                    f"取得の記録 {cache / 'manifest.jsonl'} が読めない（{type(e).__name__}）。"
                    "壊れた行を直すか、ファイルを消して取り直す"
                ) from e
        return self._fetcher

    def client(self, app_id: str):
        from koten.stats.estat import EstatClient

        if self._client is None:
            self._client = EstatClient(self.fetcher(), app_id)
        return self._client


@stats_app.command("meta")
def stats_meta(
    drafts: Annotated[
        str, typer.Option(help="下書き（JSON）。series の selector_names から selector を決める")
    ],
    refresh: Annotated[bool, typer.Option(help="表の情報を取り直す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """e-Stat の表の情報を取り、名前から符号を決めて下書きに書き戻す（Mac。ID が要る）。

    下書きの series の項目：source_kind が estat_api のもの。selector_names（分類の名前→
    項目の名前。符号で選ぶときは "#符号"）があれば名前から符号を決める。無ければ selector の
    符号（cdTab・cdCat01 など）が表にあるかを確かめる（時間以外の分類ごとに1つ）。どちらも
    無い項目は赤で出す。表の番号は項目の stats_data_id（無ければ selector.statsDataId）。
    docs/estat/<series_id>.json にはその系列が選んだ分類・項目だけを書く（系列ごと）。
    """
    import json

    from koten.stats.estat import EstatError, meta_record, resolve_selector, selector_from_codes
    from koten.stats.series import (
        meta_dir_for,
        parse_series,
        read_series_rows,
        selection_change,
        valid_series_id,
    )

    s = _settings(settings)
    app_id = _estat_app_id()
    if not app_id:
        typer.secho(NO_APP_ID, fg="red", err=True)
        raise typer.Exit(2)
    path = Path(drafts)
    data = _read_drafts(path)
    run = _EstatRun(s)
    meta_dir = meta_dir_for(s.config_dir)
    in_ledger = {r.series_id: r.selector for r in parse_series(read_series_rows(s.config_dir))}
    done = failed = 0
    for item in data.get("series", []):
        if str(item.get("source_kind") or "").strip() != "estat_api":
            continue
        names = item.get("selector_names")
        sid = str(item.get("series_id", "")).strip()
        label = sid or "（series_id なし）"
        try:
            if not valid_series_id(sid):
                raise EstatError("series_id が無いか、使えない形（半角の小文字・数字・_）")
            old = item.get("selector")
            codes = isinstance(old, dict) and any(k.startswith("cd") for k in old)
            if names is None and not codes:
                raise EstatError(
                    'selector_names（分類の名前→項目の名前。符号で選ぶときは "#符号"）も、'
                    "selector の符号（cdTab など）も無いので、表の情報を書けない。下書きに書き足す"
                )
            if names is not None and not isinstance(names, dict):
                raise EstatError("selector_names は 分類の名前→項目の名前 のオブジェクトにする")
            sdid = str(
                item.get("stats_data_id")
                or (old.get("statsDataId") if isinstance(old, dict) else "")
                or ""
            ).strip()
            if not sdid:
                raise EstatError("stats_data_id（表の番号）が無い")
            meta = run.client(app_id).meta(sdid, refresh=refresh)
            if names is None:
                sel = selector_from_codes(meta, old)  # 符号だけの下書き（R37）
            else:
                sel = resolve_selector(meta, names)
        except (*_estat_failures(), TypeError, AttributeError) as e:
            # TypeError・AttributeError も、その項目の失敗（型の名前を前に付ける。R30）
            typer.secho(_estat_failure(label, e), fg="red", err=True)
            failed += 1
            continue
        # API の系列だけを見るので、部分の数（points）は要らない
        if sid in in_ledger and selection_change("estat_api", sel, in_ledger[sid], points=[]) != (
            "same"
        ):
            # 台帳の系列の選び方は変えない（変えるなら別の系列）。表の情報も下書きも書き換えない
            typer.secho(f"{sid}：台帳の {sid} と選び方が違う。新しい series_id で下書きする",
                        fg="red", err=True)  # fmt: skip
            failed += 1
            continue
        item["selector"] = sel
        _write_json(meta_dir / f"{sid}.json", meta_record(meta, sel))
        typer.echo(f"{sid}：selector を決めた {json.dumps(sel, ensure_ascii=False)}")
        done += 1
    _write_json(path, data)
    typer.echo(f"{done} 系列を決め、{failed} 系列が失敗（{path} を書き直した）")
    if done:
        typer.echo("次：")
        typer.echo("  git add docs/estat docs/research")
        typer.echo('  git commit -m "表の情報"')
        typer.echo("  git push")
    if failed:
        typer.secho(f"{failed} 系列が失敗。赤の行を Claude に伝える", fg="red", err=True)
        raise typer.Exit(1)


@stats_app.command("fetch")
def stats_fetch(
    series: Annotated[
        list[str] | None, typer.Option("--series", help="この系列だけ（何度でも）")
    ] = None,
    refresh: Annotated[bool, typer.Option(help="キャッシュを使わず取り直す")] = False,
    check: Annotated[bool, typer.Option("--check", help="確かめるだけで何も書かない")] = False,
    drafts: Annotated[
        list[str] | None,
        typer.Option("--drafts", help="下書き（JSON）の series を確かめる。台帳には書かない"),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """系列の数を e-Stat（API・ファイル）と国の PDF の図から取り、config/stat_points.csv に書く。

    API の系列は、e-Stat の調査名・作成機関・表の題と数の単位も、数と同じにプログラムが
    config/stat_series.csv に写す（違っていた欄は黄色で出す。R25）。数の単位が年ごとに
    違えば、その系列は取らない。--check・--drafts のときは確かめるだけ（何も書かない）。
    台帳の status が 保留 の系列（外した系列）は、--series で名前を挙げたときだけ取る。
    つないだ境（joins。R44）のうち使われなかったものは、黄色で出す（失敗にしない）。
    割合の系列（derived。設計 §6.10）は e-Stat に聞かず、分子と分母のあとに、同じ年の 2 つの数から
    点を作る（この回で取らなかった分子・分母は台帳の点。取れなかったとき・保留のときは作らない）。
    """
    from dataclasses import replace
    from datetime import UTC, datetime

    from koten.db import CHECKERS
    from koten.stats import pdf
    from koten.stats import report as rp
    from koten.stats.estat import OFFICIAL_LABELS, meta_record, official_fields, units_of
    from koten.stats.files import file_points
    from koten.stats.series import (
        DERIVED,
        PDF_FILE,
        POINTS_FILE,
        SERIES_FILE,
        SOURCE_KINDS,
        SeriesError,
        check_sha,
        derive_points,
        derived_inputs,
        join_status,
        meta_dir_for,
        norm_name,
        norm_unit,
        parse_series,
        read_point_rows,
        read_series_rows,
        valid_series_id,
        write_points,
        write_series_rows,
    )

    s = _settings(settings)
    only = bool(check or drafts)
    if drafts:
        typer.echo("下書きの系列は確かめるだけ（台帳には書かない）")
        targets = []
        for d in drafts:
            # 読めない・形が違う・appId が入っている下書きは、ここで赤・exit 2（stats meta と同じ）
            items = _read_drafts(Path(d)).get("series", [])
            try:
                targets += [rp.series_from_draft(i) for i in items]
            except (ValueError, AttributeError, TypeError) as e:
                typer.secho(f"下書きを読めない：{type(e).__name__}：{e}", fg="red", err=True)
                raise typer.Exit(2) from e
        where = "・".join(drafts)
    else:
        targets = parse_series(read_series_rows(s.config_dir))
        where = f"config/{SERIES_FILE}"
    held = []
    if series:
        known = {t.series_id for t in targets}
        if unknown := [x for x in series if x not in known]:
            typer.secho(f"系列が無い：{'・'.join(unknown)}", fg="red", err=True)
            raise typer.Exit(2)
        targets = [t for t in targets if t.series_id in set(series)]
    elif not drafts:
        # 外した系列（status 保留）は取らない。--series で名前を挙げたときだけ取る
        held = [t for t in targets if t.status == "保留"]
        for t in held:
            typer.secho(f"{t.series_id}：保留なので飛ばす", fg="yellow")
        targets = [t for t in targets if t.status != "保留"]
    if not targets:
        why = "保留でない系列が無い" if held else f"{where} に系列が無い"
        typer.echo(f"取る系列がありません（{why}）")
        return
    app_id = _estat_app_id()
    old_rows = read_point_rows(s.config_dir)
    run = _EstatRun(s)
    ok: dict[str, list] = {}
    records: dict[str, dict] = {}
    official: dict[str, dict[str, str]] = {}  # 台帳に写す e-Stat の公の言葉（R25）
    failed = 0
    untaken: set[str] = set()  # この回で取ろうとして取れなかった系列（その割合は作らない）

    def settle(t, points, *, units: set[str], record, fix: dict[str, str]) -> bool:
        """取った（作った）点を前の台帳と比べて報告し、書く系列に入れる。前に数のあった年が
        消えたら赤で出して False（その系列は書かない。R29）。"""
        old = rp.stored_points(old_rows, t.series_id)
        if lost := rp.shrink_problem(old, points):
            # 取り直すと数が減った：その系列は書かない（前の数・表の情報・確かめを残す。R29）
            typer.secho(
                f"{t.series_id}：{lost}。表か、セルの位置（selector）が変わっていないか確かめる。"
                "前の数は残す（この赤い行を Claude に伝える）",
                fg="red",
                err=True,
            )
            return False
        changed = rp.changed_values(old, points)
        added, removed = rp.added_removed_years(old, points)
        now = replace(t, **fix)  # 公の言葉を写したあとの台帳の行
        lapsed = t.checked_by in CHECKERS and check_sha(now, points, record) != t.checked_sha
        for line in rp.report_lines(
            t,
            points,
            units=units,
            diffs=[],
            changed=changed,
            added=added,
            removed=removed,
            lapsed=lapsed,
            labels=rp.changed_labels(old, points),
            spacing=rp.spacing_labels(old, points),
            units_changed=rp.changed_units(old, points),
        ):
            typer.echo(line)
        for j, why in join_status(t, points):
            # 使われなかったつなぎは失敗にしない（その年は joins が無いときと同じに区切る。書く
            # ものも同じ。R44）
            if why:
                todo = "下書きの joins を直す" if drafts else "この行を Claude に伝える"
                typer.secho(
                    f"{t.series_id}：つないだ境 {j.before} は使われていない（{why}）。{todo}",
                    fg="yellow",
                )
        for col, new in fix.items():
            name = f"{OFFICIAL_LABELS[col]}（{col}）"
            if drafts:
                text = (
                    f"{t.series_id}：{name}が e-Stat と違う：下書き {getattr(t, col)!r}・"
                    f"e-Stat {new!r}。下書きを e-Stat のとおりに直す"
                )
            else:
                text = (
                    f"{t.series_id}：{name}を e-Stat のとおりにする：{getattr(t, col)!r} → {new!r}"
                ) + ("（--check なので書かない）" if check else "")
            typer.secho(text, fg="yellow")
        ok[t.series_id] = points
        if record is not None:
            records[t.series_id] = record
        if fix:
            official[t.series_id] = fix
        return True

    # 割合の系列（derived。設計 §6.10）は e-Stat に聞かない。分子と分母を取ったあとに作る
    shares = [t for t in targets if t.source_kind == DERIVED]
    for t in [t for t in targets if t.source_kind != DERIVED]:
        if t.source_kind == "estat_api" and not app_id:
            typer.secho(f"{t.series_id}：この環境には e-Stat の ID が無いので飛ばす", fg="yellow")
            continue
        if t.source_kind == PDF_FILE and not pdf.has_pdftotext():
            typer.secho(
                f"{t.series_id}：pdftotext が無いので飛ばす（前の数は残す。PDF の系列は Claude が"
                "クラウドで取る）",
                fg="yellow",
            )
            continue
        try:
            if not valid_series_id(t.series_id):
                raise SeriesError(f"series_id {t.series_id!r} が使えない形")
            record = None
            fix: dict[str, str] = {}
            if t.source_kind == "estat_api":
                points, meta = run.client(app_id).points(t, refresh=refresh)
                record = meta_record(meta, t.selector)
                units = units_of(points, meta, t.selector)
                for col, new in official_fields(meta, points).items():
                    norm = norm_unit if col == "unit" else norm_name
                    if norm(getattr(t, col)) != norm(new):
                        fix[col] = new
            elif t.source_kind == "estat_file":
                points = file_points(
                    t, _file_fetch(run.fetcher(), refresh, run.file_done), run.grids
                )
                units = set()
            elif t.source_kind == PDF_FILE:
                points = pdf.pdf_points(
                    t, _file_fetch(run.fetcher(), refresh, run.file_done, problem=pdf.pdf_problem)
                )
                units = set()
            else:
                raise SeriesError(
                    f"source_kind {t.source_kind!r} は取れない（{'・'.join(SOURCE_KINDS)}）"
                )
        except (*_estat_failures(), TypeError, AttributeError) as e:
            # TypeError・AttributeError も、その系列の失敗（型の名前を前に付ける。R30）
            typer.secho(_estat_failure(t.series_id, e), fg="red", err=True)
            failed += 1
            untaken.add(t.series_id)
            continue
        if not settle(t, points, units=units, record=record, fix=fix):
            failed += 1
            untaken.add(t.series_id)
    # 分子・分母は、この回で取った点（取らなかった系列は台帳の点）
    ledger_series = parse_series(read_series_rows(s.config_dir))
    known = {x.series_id for x in ledger_series} | {t.series_id for t in targets}
    # 保留の分子・分母の割合は作り直さない（台本でも使わない。裁き R10-2）
    on_hold = {x.series_id for x in [*ledger_series, *targets] if x.status}
    for t in shares:
        try:
            if not valid_series_id(t.series_id):
                raise SeriesError(f"series_id {t.series_id!r} が使えない形")
            ids = derived_inputs(t)
            if not all(valid_series_id(x) for x in ids):
                raise SeriesError("selector の numerator・denominator が series_id の形でない")
            if missing := [x for x in ids if x not in known]:
                raise SeriesError(f"分子・分母の系列が無い：{'・'.join(missing)}")
            if held_inputs := [x for x in ids if x in on_hold]:
                typer.secho(
                    f"{t.series_id}：分子・分母の {'・'.join(held_inputs)} が保留なので、"
                    "割合を作り直さない",
                    fg="yellow",
                )
                continue
            if broken := [x for x in ids if x in untaken]:
                # 新しい数と古い数を割らない
                raise SeriesError(
                    f"分子・分母の {'・'.join(broken)} を取れなかったので、割合を作らない"
                    "（前の点を残す）"
                )
            num, den = (ok[x] if x in ok else rp.stored_points(old_rows, x) for x in ids)
            # 割合の点の fetched_at は、分子・分母の点の新しいほう（毎回の実行で行が変わらない）
            stamp = max((p.fetched_at for p in [*num, *den] if p.fetched_at.strip()), default="")
            stamp = stamp or datetime.now(UTC).isoformat(timespec="seconds")
            points = derive_points(t, num, den, fetched_at=stamp)
        except SeriesError as e:
            typer.secho(f"{t.series_id}：{e}", fg="red", err=True)
            failed += 1
            continue
        if not settle(t, points, units=set(), record=None, fix={}):
            failed += 1
    if series and not drafts:
        # 取った分子・分母の割合で、この回で作り直していないもの（頼まなかった系列は触らない）
        done = {t.series_id for t in shares}
        for t in ledger_series:
            ids = derived_inputs(t) if t.source_kind == DERIVED else ()
            if t.series_id in done or any(x in on_hold for x in ids):
                continue
            if any(x in ok for x in ids):
                typer.secho(
                    f"{t.series_id}：割合の系列は作り直していない"
                    f"（uv run koten stats fetch --series {t.series_id}）",
                    fg="yellow",
                )
    if not only and ok:
        try:
            write_points(s.config_dir, set(ok), [p for ps in ok.values() for p in ps])
            if official:
                # 数と同じに、プログラムが写す公の言葉（数を書けた系列だけ）
                rows = read_series_rows(s.config_dir)
                for r in rows:
                    r.update(official.get(r.get("series_id", "").strip(), {}))
                write_series_rows(s.config_dir, rows)
        except (SeriesError, OSError) as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(1) from e
        meta_dir = meta_dir_for(s.config_dir)
        for sid, record in records.items():  # 点を書けたあとにだけ、系列ごとの表の情報を書く
            _write_json(meta_dir / f"{sid}.json", record)
        if (s.config_dir / POINTS_FILE).stat().st_size > POINTS_WARN_BYTES:
            typer.secho(
                "config/stat_points.csv が 5MB を超えた。"
                "この行を Claude に伝える（置き方を考え直す）",
                fg="yellow",
            )
        typer.echo("次：")
        typer.echo("  uv run koten db init")
        typer.echo("  git add config/stat_points.csv config/stat_series.csv docs/estat")
        typer.echo('  git commit -m "統計の系列の数"')
        typer.echo("  git push")
    if failed:
        typer.secho(f"{failed} 系列が失敗。赤の行を Claude に伝える", fg="red", err=True)
        raise typer.Exit(1)


@stats_app.command("hold")
def stats_hold(
    series: Annotated[str, typer.Option("--series", help="保留にする系列の ID")],
    note: Annotated[str, typer.Option(help="理由（台帳の note に足す）")] = "",
    release: Annotated[bool, typer.Option("--release", help="保留を外す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """系列を保留にする（台本で使わず、stats fetch も飛ばす）。--release で外す。

    config/stat_series.csv の status を書き換える（CSV を手で開いて書かない。一時ファイルに
    書いてから置き換える）。書いたら db init と git の commit・push。
    """
    from datetime import date

    from koten.stats.series import has_app_id, join_note, read_series_rows, write_series_rows

    s = _settings(settings)
    sid = series.strip()
    if has_app_id(note):
        typer.secho(
            "note に appId が入っている。e-Stat の API の URL は書かない", fg="red", err=True
        )
        raise typer.Exit(2)
    rows = read_series_rows(s.config_dir)
    hit = [r for r in rows if r.get("series_id", "").strip() == sid]
    if not hit:
        typer.secho(f"系列が無い：{sid}（config/stat_series.csv）", fg="red", err=True)
        raise typer.Exit(2)
    want = "" if release else "保留"
    row = hit[0]
    text = " ".join(note.split())
    if (row.get("status") or "").strip() == want and not text:
        typer.echo(f"{sid}：もう{'保留でない' if release else '保留'}（書き換えない）")
        return
    row["status"] = want
    if text:
        mark = f"{date.today().isoformat()} {'保留を外した' if release else '保留'}：{text}"
        row["note"] = join_note(row.get("note") or "", mark)  # 区切りは取り込みと同じ「 ／ 」
    write_series_rows(s.config_dir, rows)
    if release:
        typer.echo(f"{sid}：保留を外した（台本で使え、uv run koten stats fetch も取る）")
    else:
        typer.echo(f"{sid}：保留にした（台本で使わず、uv run koten stats fetch も飛ばす）")
    typer.echo("次：")
    typer.echo("  uv run koten db init")
    typer.echo("  git add config/stat_series.csv")
    typer.echo(f'  git commit -m "{sid} を{"戻す" if release else "保留にする"}"')
    typer.echo("  git push")


@stats_app.command("list")
def stats_list(
    theme: Annotated[str | None, typer.Option(help="このテーマの系列だけ")] = None,
    stale: Annotated[
        bool, typer.Option("--stale", help="新しい年が出ているのに古い系列だけ")
    ] = False,
    unchecked: Annotated[
        bool,
        typer.Option("--unchecked", help="まだ確かめていない系列だけ（オーナーか任せた確かめ）"),
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """SSD の系列の一覧（series_id・label・最新の年・点の数・確かめ・stale）。"""
    import json

    from koten.db import AI_CHECKER, CHECKERS, DELEGATED_CHECKER

    conn = _connect_ssd(settings)
    rows = conn.execute(
        "SELECT s.*, (SELECT count(*) FROM stat_points p WHERE p.series_id = s.series_id) AS n "
        "FROM stat_series s ORDER BY s.series_id"
    ).fetchall()
    shown = 0
    for r in rows:
        if theme and theme not in json.loads(r["themes"] or "[]"):
            continue
        if stale and not r["stale"]:
            continue
        held = (r["status"] or "").strip() == "保留"
        if unchecked and (r["owner_ok"] or held):  # 外した系列は確かめなくてよい
            continue
        if r["owner_ok"]:
            mark = "確かめ 任せた" if r["checked_by"] == DELEGATED_CHECKER else "確かめ オーナー"
        elif r["checked_by"] in CHECKERS:
            mark = "確かめが外れた"
        else:
            mark = "確かめ AI" if r["checked_by"] == AI_CHECKER else "確かめ 未"
        typer.echo(
            f"{r['series_id']}  {r['label']}  最新 {r['latest_period'] or '-'}  {r['n']} 点  "
            f"{mark}" + ("  [stale]" if r["stale"] else "") + ("  [保留]" if held else "")
        )
        shown += 1
    if not shown and rows:
        typer.echo("条件に合う系列がありません（--theme・--stale・--unchecked で絞った結果）")
    elif not shown:
        typer.echo("系列がありません。系列を入れるなら uv run koten db init")


sayings_app = typer.Typer(
    no_args_is_help=True,
    help="名言の台帳（config/sayings.csv。動画や話題の始めに出す、短い言葉。docs/sayings.md）",
)
app.add_typer(sayings_app, name="sayings")


def _sayings(s: Settings):
    """名言の台帳の行と、的の鍵 → 悩みの文。台帳に問題があれば、全部を赤で出して止まる。"""
    from koten.plan.targets import TargetsError, read_targets
    from koten.sayings import SAYINGS_FILE, SayingsError, read_sayings

    try:
        worries = {t.target_id: t.target for t in read_targets(s.config_dir).targets}
        rows = read_sayings(s.config_dir, target_ids=worries)
    except (SayingsError, TargetsError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    if not rows:
        typer.echo(f"名言の行はまだありません（config/{SAYINGS_FILE}）")
        raise typer.Exit()
    return rows, worries


@sayings_app.command("list")
def sayings_list(settings: SettingsOpt = None) -> None:
    """名言の台帳を読んで見る（○ はオーナーが「はい」と言った行、△ はまだの行）。"""
    rows, _ = _sayings(_settings(settings))
    for r in rows:
        mark = "○" if r.owner_ok() else "△"
        fits = "・".join([*r.targets, *r.themes])
        typer.echo(f"{mark} {r.saying_id}［{fits}］{r.text_ja}（{r.source_ja}）")


@sayings_app.command("check")
def sayings_check(
    cache: Annotated[str, typer.Option(help="取った本文を置く所")] = "data/sayings-cache",
    settings: SettingsOpt = None,
) -> None:
    """名言の言葉を青空文庫の本文と一字ずつ照らし、権利をもう一度判定する。

    本文は net.py で取る（間隔を空け、同じものは取り直さない）。
    """
    from koten.ingest.aozora import LIST_FILE, read_work_list
    from koten.sayings_check import check_sources, work_text

    s = _settings(settings)
    rows, _ = _sayings(s)
    conf = s.sources["aozora"]
    fetcher = _make_fetcher(s, Path(cache))
    listed = read_work_list(fetcher.fetch(conf["list_url"], LIST_FILE)[0].read_bytes())
    problems = check_sources(
        rows,
        listed,
        lambda w: work_text(w, fetcher, conf.get("text_base_url")),
        _aozora_review(s),
    )
    if problems:
        typer.secho("\n".join(problems), fg="red", err=True)
        raise typer.Exit(1)
    quoted = sum(r.quoted for r in rows)
    typer.echo(f"{len(rows) - quoted} 個の言葉が、どれも本文と一字ずつ合い、権利の判定も合った")
    if quoted:
        typer.echo(f"最近の人の言葉 {quoted} 個は、オーナーがページで元の言葉と見比べる")


@sayings_app.command("page")
def sayings_page_cmd(
    out: Annotated[Path, typer.Option(help="書き出すフォルダ（index.html を書く）")],
    settings: SettingsOpt = None,
) -> None:
    """名言の一覧を、オーナーがスマホで確かめるページを書き出す。"""
    from koten.sayings_page import sayings_page

    rows, worries = _sayings(_settings(settings))
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(sayings_page(rows, worries), "utf-8")
    typer.echo(f"{out / 'index.html'}（言葉 {len(rows)} 個）")


@sayings_app.command("accept")
def sayings_accept(
    saying_id: Annotated[
        list[str] | None, typer.Option("--id", help="オーナーが「はい」と言った行（何度でも）")
    ] = None,
    from_: Annotated[
        Path | None,
        typer.Option("--from", help="ページで押した答え（データベースの sayings の JSON）"),
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """オーナーが「使ってよい」と言った名言に印を付ける（日付は Asia/Tokyo の今日）。"""
    import json
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.sayings import SAYINGS_FILE, SayingsError, accept_sayings, write_sayings
    from koten.sayings_page import accept_answers

    if bool(saying_id) == bool(from_):
        typer.secho("--id・--from のどちらかを渡してください", fg="red", err=True)
        raise typer.Exit(2)
    s = _settings(settings)
    rows, _ = _sayings(s)
    day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    ids, notes = saying_id or [], []
    try:
        if from_:
            answers = json.loads(from_.read_text("utf-8"))
            rows, ids, notes = accept_answers(rows, answers, day=day)
        else:
            rows = accept_sayings(rows, ids, day=day)
    except (SayingsError, OSError, ValueError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e
    write_sayings(s.config_dir, rows)
    typer.echo(f"{len(ids)} 個の言葉に、オーナーが確かめた印を付けた（{day}）")
    for x in notes:
        typer.echo(x)
    typer.echo(f"config/{SAYINGS_FILE} を git add・commit・push する")


music_app = typer.Typer(
    no_args_is_help=True,
    help="音楽の一覧（config/music.csv。動画の語りの下に小さく流す曲。docs/music.md）",
)
app.add_typer(music_app, name="music")


def _music_stop(message: str) -> typer.Exit:
    typer.secho(message, fg="red", err=True)
    return typer.Exit(2)


def _songs(s: Settings):
    from koten.music import MusicLedgerError, load_music

    try:
        return load_music(s.config_dir)
    except (MusicLedgerError, UnicodeDecodeError) as e:
        raise _music_stop(
            f"{e}\n曲の一覧を読めませんでした。画面の文字を全部コピーして、Claude の会話に貼って"
            "ください。曲も動画も消えていません。"
        ) from e


def _music_hdd(s: Settings) -> Path:
    try:
        return s.require_hdd()
    except HddNotConnectedError as e:
        raise _music_stop(
            f"{e}\n外付けの HDD をつないで、Finder に HDD の名前が出てから、同じ 1 行をもう一度"
            "貼ってください。何も変わっていません。"
        ) from e


def _take_back(s: Settings, songs) -> None:
    """使わないことにした曲の入った、承認済みの動画の承認を外し、作り直し方を出す。"""
    from koten.db import connect
    from koten.media.episode_music import take_back

    if not songs:
        return
    taken, published = take_back(connect(s.ssd_root), [x.sha for x in songs])
    for eid in taken:
        typer.secho(
            f"承認済みの動画 {eid} に、使わないことにした曲が入っています。承認を外しました。"
            f"動画を作り直す：uv run koten produce --episode {eid} --from render",
            fg="yellow",
        )
    for eid in published:
        typer.secho(
            f"公開した動画 {eid} にも、使わないことにした曲が入っています。"
            "「帰属表示が不要」でない曲だったときは、Claude に伝えてください。",
            fg="yellow",
        )


def _song_line(x) -> str:
    by = f"（{x.artist}）" if x.artist else "（作者の名前は、ファイルの名前に無い）"
    return f"{x.n} 番「{x.title}」{by}{x.seconds // 60} 分 {x.seconds % 60:02d} 秒"


def _ask_song(question: str, yes: str, no: str) -> bool:
    """1 か 0 か q で答えてもらう。Enter だけでは進まない。q なら何も書かずに終わる。"""
    import unicodedata

    answers = {"1": True, "はい": True, "0": False, "いいえ": False}
    typer.echo(f"\n{question}")
    while True:
        try:
            raw = typer.prompt(f"1＝{yes}　0＝{no}　q＝やめる", default="", show_default=False)
        except typer.Abort:
            raw = "q"
        word = unicodedata.normalize("NFKC", raw).strip().lower()
        if word in answers:
            return answers[word]
        if word == "q":
            typer.echo("\nやめました。何も変わっていません。")
            raise typer.Exit(1)
        typer.echo("1 か 0 か q を打ってから、Enter を押してください。")


@music_app.command("add")
def music_add(
    from_: Annotated[Path, typer.Option("--from", help="曲をダウンロードしたフォルダ")] = Path(
        "~/Downloads"
    ),
    settings: SettingsOpt = None,
) -> None:
    """YouTube の「オーディオ ライブラリ」からダウンロードした曲を、HDD と一覧に入れる。

    「帰属表示が不要」の曲かどうかは、オーナーが答える。元のファイルは消さない。
    """
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from koten.media.episode_music import bgm_dir
    from koten.music import (
        LICENSE,
        MIN_SECONDS,
        NEW_DAYS,
        SOURCE,
        add_songs,
        look_for_songs,
        write_music,
    )
    from koten.render.music import from_library, song_seconds

    s = _settings(settings)
    _music_hdd(s)
    songs, bgm, folder = _songs(s), bgm_dir(s), from_.expanduser()
    # Mac の画面では、Downloads フォルダの名前が「ダウンロード」と出る
    called = "ダウンロード" if folder.name == "Downloads" else folder.name
    typer.echo(
        f"「{called}」フォルダを見ます。Mac が、フォルダを見てもよいかを尋ねたら、「許可」を"
        "押してください。"
    )
    bgm.mkdir(parents=True, exist_ok=True)
    try:
        found = look_for_songs(
            folder,
            bgm,
            songs,
            now=time.time(),
            seconds_of=song_seconds,
            is_marked=from_library,
        )
    except PermissionError as e:
        raise _music_stop(
            f"「{called}」フォルダを開けませんでした。「システム設定」→「プライバシーと"
            "セキュリティ」→「ファイルとフォルダ」→「ターミナル」で、「ダウンロード」フォルダを"
            "オンにしてから、同じ 1 行をもう一度貼ってください。何も変わっていません。"
        ) from e
    except OSError as e:
        raise _music_stop(f"曲を写せませんでした：{e}") from e
    for x in found.known:
        typer.echo(f"もう入っています：{_song_line(x)}")
    for x in found.restored:
        typer.echo(f"HDD に無かったので、入れ直しました：{_song_line(x)}")
    for title, seconds in found.short:
        typer.echo(
            f"「{title}」は {seconds} 秒しかないので、入れませんでした。"
            f"{MIN_SECONDS // 60} 分より長い曲を選んでください。"
        )
    for title in found.unreadable:
        typer.echo(
            f"「{title}」は開けないので、入れませんでした。もう一度ダウンロードしてください。"
        )
    if found.unfinished:
        typer.echo(
            "ダウンロードの途中のファイルがあります。終わってから、同じ 1 行を貼ってください。"
        )
    if found.others:
        typer.echo(
            f"見なかった音のファイル：{found.others} 個（{NEW_DAYS} 日より前のもの・MP3 でない"
            "もの）。入れたい曲が出てこないときは、もう一度ダウンロードしてください。"
        )

    if found.unmarked:
        typer.echo(
            f"HDD の曲のフォルダに、「オーディオ ライブラリ」の曲だと分かる情報の無い曲が "
            f"{found.unmarked} 個あります。動画には使いません（{bgm}）"
        )

    marked = [x for x in found.new if x.marked]
    accepted = []
    if marked:
        typer.echo("\n新しい曲：")
        for x in marked:
            typer.echo(f"  {_song_line(x)}")
        numbers = "・".join(str(x.n) for x in marked)
        if _ask_song(
            f"{numbers} 番の曲は、{'どれも、' if len(marked) > 1 else ''}YouTube の「オーディオ "
            f"ライブラリ」で「{LICENSE}」と出ていた曲ですか？",
            "はい（全部入れる）" if len(marked) > 1 else "はい（入れる）",
            "いいえ（1 曲ずつ答える）" if len(marked) > 1 else "いいえ（入れない）",
        ):
            accepted += marked
        elif len(marked) > 1:
            accepted += [
                x
                for x in marked
                if _ask_song(
                    f"{x.n} 番「{x.title}」は、「{LICENSE}」と出ていた曲ですか？",
                    "はい（入れる）",
                    "いいえ（入れない）",
                )
            ]
    for x in found.new:
        if not x.marked and _ask_song(
            f"{_song_line(x)}\nファイルの中に、YouTube の「オーディオ ライブラリ」の曲だと分かる"
            f"情報がありません。「オーディオ ライブラリ」で「{LICENSE}」と出ていた曲ですか？",
            "はい（入れる）",
            "いいえ・分からない（入れない）",
        ):
            accepted.append(x)
    if accepted:
        day = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
        try:
            songs = add_songs(songs, sorted(accepted, key=lambda x: x.n), bgm, day=day)
        except OSError as e:
            raise _music_stop(f"曲を写せませんでした：{e}") from e
        write_music(s.config_dir, songs)
    if refused := [x for x in found.new if x not in accepted]:
        typer.echo(
            f"\n入れなかった曲：{'・'.join(f'「{x.title}」' for x in refused)}。"
            f"「{called}」フォルダに残っていると、次に曲を入れるときに、また尋ねます。いらない"
            "ファイルはゴミ箱に、いるファイルはほかのフォルダに移してください。"
        )
    if not songs:
        raise _music_stop(
            f"曲がまだ 1 曲もありません。YouTube Studio の「オーディオ ライブラリ」で曲を"
            f"ダウンロードして（「{SOURCE}」の「{LICENSE}」の曲だけ）、同じ 1 行をもう一度貼って"
            "ください。"
        )
    typer.echo(f"\n{len(accepted)} 曲を入れました（一覧の曲は、合わせて {len(songs)} 曲）。")


@music_app.command("list")
def music_list(settings: SettingsOpt = None) -> None:
    """一覧の曲を見る（○ は動画で使う曲、× は使わない曲、△ はまだ決めていない曲）。"""
    from koten.db import connect
    from koten.media.episode_music import last_used
    from koten.music import NO, NORMAL

    s = _settings(settings)
    songs = _songs(s)
    if not songs:
        typer.echo("曲はまだありません（入れるときは uv run koten music add）")
        return
    used = last_used(connect(s.ssd_root), songs)
    for x in songs:
        mark = "○" if x.usable else "×" if x.use == NO else "△"
        where = f"・最後に使った動画 {used[x.n][1]}" if x.n in used else ""
        level = f"・大きさ：{x.level or NORMAL}" if x.usable else ""
        typer.echo(f"{mark} {_song_line(x)}{level}{where}")


def _voiced_episode(conn, hdd: Path, episode: str) -> str:
    """語りの声が HDD にある回。latest なら、そのうちいちばん新しい回（回の状態は見ない）。"""
    from koten.media.model import MANIFEST, media_dir

    if episode.strip().lower() in LATEST:
        rows = conn.execute(
            "SELECT episode_id FROM episodes WHERE state != 'discarded' "
            "ORDER BY created_at DESC, episode_id DESC"
        ).fetchall()
        names = [r[0] for r in rows]
    else:
        names = [episode]
    for name in names:
        if (media_dir(hdd, name) / MANIFEST).exists():
            return name
    raise _music_stop(
        "語りの声がまだありません。先に動画を 1 本作ってください。曲は一覧に入っています。"
    )


@music_app.command("try")
def music_try(
    episode: Annotated[
        str, typer.Option(help="語りの声を使う回（latest なら、いちばん新しい声）")
    ] = "latest",
    all_: Annotated[bool, typer.Option("--all", help="「使わない」と決めた曲も聞き直す")] = False,
    open_: Annotated[bool, typer.Option("--open/--no-open", help="ページをブラウザで開く")] = True,
    settings: SettingsOpt = None,
) -> None:
    """音楽ありと音楽なしを聞き比べるページを作って開く（HDD の exports/<回>/music/）。"""
    import subprocess
    import sys
    import tempfile
    from datetime import datetime

    from koten.config import REPO_ROOT
    from koten.db import connect
    from koten.media.episode_music import per_episode, tune_of, under_db
    from koten.media.model import MANIFEST, VoiceManifest, exports_dir, media_dir
    from koten.music import LEVELS, NO
    from koten.render.music import BedMaker, MusicError
    from koten.review.music_page import page, replace_folder, write_sounds

    s = _settings(settings)
    hdd, songs = _music_hdd(s), _songs(s)
    if not songs:
        raise _music_stop("曲がまだありません。先に uv run koten music add で曲を入れてください。")
    # 「使わない」と決めた曲は出さない。どれも「使わない」なら、聞き直すために全部出す
    shown = [x for x in songs if all_ or x.use != NO] or songs
    eid = _voiced_episode(connect(s.ssd_root), hdd, episode)
    media, out = media_dir(hdd, eid), exports_dir(hdd, eid)
    out.mkdir(parents=True, exist_ok=True)
    tunes, ready = [], []
    for x in shown:
        try:
            tunes.append(tune_of(s, x))
            ready.append(x)
        except MusicError as e:  # 1 曲が無くても、ほかの曲は聞ける
            typer.secho(str(e), fg="yellow", err=True)
    if not tunes:
        raise _music_stop(
            "聞ける曲がありません。音楽を入れないことにしたときは、Claude に伝えてください。"
        )
    manifest = VoiceManifest.load(media / MANIFEST)
    try:
        with tempfile.TemporaryDirectory(prefix="music-", dir=out) as tmp:
            new = Path(tmp) / "page"
            new.mkdir()
            typer.echo("語りの声の大きさを測っています")
            maker = BedMaker(manifest, media, Path(tmp) / "work", "ffmpeg")
            conf = s.section("music")
            sizes = {level: under_db(conf, level) for level in LEVELS}
            found = write_sounds(maker, tunes, sizes, new, typer.echo)
            voiced = datetime.fromtimestamp((media / MANIFEST).stat().st_mtime)
            html = page(
                shown,
                found,
                repo=REPO_ROOT,
                voice=maker.voice,
                per_episode=per_episode(s),
                made_at=datetime.now(),
                voiced_at=voiced,
                lost=[x.n for x in shown if x not in ready],
                hidden=[x.n for x in songs if x not in shown],
            )
            (new / "index.html").write_text(html, "utf-8")
            replace_folder(new, out / "music")
    except MusicError as e:
        raise _music_stop(str(e)) from e
    where = out / "music" / "index.html"
    typer.echo(f"\n聞き比べのページを作りました：{where}")
    if open_ and sys.platform == "darwin":
        subprocess.run(["open", str(where)], check=False)
        typer.echo("ブラウザで開きました。ページの「ア」から順に進めてください。")


@music_app.command("choose")
def music_choose(
    use: Annotated[list[int] | None, typer.Option(help="動画で使う曲の番号（何度でも）")] = None,
    drop: Annotated[list[int] | None, typer.Option(help="使わない曲の番号（何度でも）")] = None,
    level: Annotated[str, typer.Option(help="音楽の大きさ（小さめ・ふつう・大きめ）")] = "ふつう",
    page: Annotated[
        str, typer.Option(help="聞き比べのページが書く、曲の目印（曲が替わっていたら止める）")
    ] = "",
    settings: SettingsOpt = None,
) -> None:
    """オーナーが聞いて決めた「使う・使わない」を一覧に書く（聞き比べのページが作る 1 行）。"""
    from koten.music import MusicLedgerError, choose, songs_mark, write_music

    s = _settings(settings)
    songs = _songs(s)
    if not use and not drop:
        raise _music_stop("使う曲の番号（--use）か、使わない曲の番号（--drop）を書いてください")
    named = [x for x in songs if x.n in {*(use or []), *(drop or [])}]
    if page and page != songs_mark(named):
        raise _music_stop(
            "聞き比べのページを作ったあとに、曲の一覧が替わりました。何も書いていません。"
            "聞き比べのページをもう一度作る：uv run koten music try --episode latest"
        )
    try:
        songs = choose(songs, use=use or [], drop=drop or [], level=level)
    except MusicLedgerError as e:
        raise _music_stop(str(e)) from e
    write_music(s.config_dir, songs)
    _take_back(s, [x for x in songs if x.n in (drop or [])])
    usable = [x for x in songs if x.usable]
    names = "・".join(f"{x.n} 番「{x.title}」" for x in usable)
    if usable:
        typer.echo(f"動画で使う曲：{names}（大きさ：{usable[0].level}）")
    else:
        typer.echo("動画で使う曲：なし（動画の音は、語りだけになります）")


@music_app.command("remove")
def music_remove(
    n: Annotated[list[int], typer.Option("--n", help="一覧から外す曲の番号（何度でも）")],
    settings: SettingsOpt = None,
) -> None:
    """まちがえて入れた曲を、一覧と HDD から外す（ダウンロードした元のファイルは消さない）。"""
    from koten.media.episode_music import bgm_dir
    from koten.music import MusicLedgerError, remove, write_music

    s = _settings(settings)
    _music_hdd(s)
    try:
        left, gone = remove(_songs(s), n)
    except MusicLedgerError as e:
        raise _music_stop(str(e)) from e
    write_music(s.config_dir, left)
    for x in gone:
        (bgm_dir(s) / x.file).unlink(missing_ok=True)
        typer.echo(f"外しました：{_song_line(x)}")
    _take_back(s, gone)
    typer.echo(
        "「ダウンロード」フォルダに同じ曲が残っていたら、ゴミ箱に入れてください（残っていると、"
        "次に曲を入れるときに、また尋ねます）。聞き比べのページを開いていたら、閉じてください。"
    )


@music_app.command("pick")
def music_pick(
    episode: Annotated[str, typer.Option(help="回の ID か latest")],
    song: Annotated[list[int] | None, typer.Option(help="流す曲の番号（何度でも）")] = None,
    none: Annotated[bool, typer.Option("--none", help="音楽なしにする")] = False,
    settings: SettingsOpt = None,
) -> None:
    """1 本の動画で流す曲を決める（決めなければ、しばらく使っていない曲を自動で選ぶ）。"""
    from koten.db import connect
    from koten.media.episode_music import choose_for
    from koten.review.actions import ReviewError

    s = _settings(settings)
    if bool(song) == none:
        raise _music_stop("流す曲の番号（--song）か、音楽なし（--none）のどちらかを書いてください")
    conn = connect(s.ssd_root)
    eid = _episode_id(episode, conn)
    usable = {x.n: x for x in _songs(s) if x.usable}
    if missing := [n for n in song or [] if n not in usable]:
        raise _music_stop(
            f"「使う」と決めた曲ではありません：{'・'.join(map(str, missing))} 番"
            "（uv run koten music list で確かめられます）"
        )
    chosen = [usable[n] for n in sorted(set(song or []))]  # 動画で流れる順（番号の順）
    try:
        choose_for(conn, eid, chosen)
    except ReviewError as e:
        raise _music_stop(str(e)) from e
    typer.echo(f"{eid} の音楽：{'・'.join(f'{x.n} 番「{x.title}」' for x in chosen) or 'なし'}")
    typer.echo(f"動画を作り直す：uv run koten produce --episode {eid} --from render")


if __name__ == "__main__":
    app()
