"""「なぜ」の回の台本のファイルを扱うコマンド（uv run koten why …。使い方は docs/why_flow.md）。

list・check・judge は、config の台帳だけを読む（クラウドでも動く）。build は Mac のデータベースに
回を作る。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated

import typer

if TYPE_CHECKING:
    from koten.config import Settings
    from koten.script.writer import ScriptConfig
    from koten.why.judge import Verdict
    from koten.why.run import Checked

why_app = typer.Typer(
    no_args_is_help=True,
    help="「なぜ」の回の台本のファイル（config/whys/（名前）.md）：確かめる・判定に出す・回にする",
)
NameOpt = Annotated[
    str, typer.Option("--id", help="台本のファイルの名前（config/whys/（名前）.md の（名前））")
]
SettingsOpt = Annotated[
    str | None,
    typer.Option("--settings", help="settings.toml のパス（既定は config/settings.toml）"),
]
PROMPT = "why_judge_v2"  # settings.toml に [why] judge_prompt が無いとき


@contextmanager
def _stopping() -> Iterator[None]:
    """ファイルか台帳を読めないとき・回にできないとき・AI を呼べないときは、わけを出して止める。"""
    from koten.llm import LLMError

    try:
        yield
    except (ValueError, LLMError) as e:  # WhyError と、台帳のエラー（どれも ValueError）
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from e


def _settings(path: str | None) -> tuple[Settings, ScriptConfig]:
    from koten.config import load_settings
    from koten.script.writer import ScriptConfig

    s = load_settings(path)
    episode = {**s.section("episode"), "chars_per_min": s.chars_per_min()}
    return s, ScriptConfig.from_settings(s.section("script"), episode)


def _judged(s: Settings, got: Checked) -> Verdict:
    """いまの文への判定（残してあるものを読む）。"""
    from koten.why.judge import verdict

    prompt = s.section("why").get("judge_prompt", PROMPT)
    return verdict(got, s.config_dir, s.config_dir.parent / "prompts", prompt)


def _show(title: str, rows: list[str], color: str) -> None:
    if not rows:
        typer.echo(f"{title}：なし")
        return
    typer.echo(f"{title}：")
    for x in rows:
        typer.secho(f"- {x}", fg=color)


def _length(got: Checked, cfg: ScriptConfig) -> str:
    from koten.script.gates import resolver_for
    from koten.script.run import length_estimate

    est = length_estimate(got.script, resolver_for(got.data, got.script), cfg.chars_per_min)
    return f"{est['chars']:,}字・{est['est_sec'] // 60}分{est['est_sec'] % 60:02d}秒（見積もり）"


@why_app.command("list")
def why_list(settings: SettingsOpt = None) -> None:
    """台本のファイルの一覧：問いと、直す所・返事を待つこと・判定の数。"""
    from koten.why.run import check
    from koten.why.source import why_names, whys_dir

    s, cfg = _settings(settings)
    names = why_names(s.config_dir)
    if not names:
        typer.echo(f"{whys_dir(s.config_dir)} に、台本のファイルはまだありません")
    for name in names:
        with _stopping():
            got = check(s.config_dir, name, cfg)
            left = [f"返事を待つこと {len(got.waiting)}"]
            if got.script is None:
                left.insert(0, "題名の案だけ（本文はまだ）")
            else:
                left.insert(0, f"直す所 {len(got.problems)}")
                left.append(f"判定で止まる所 {len(_judged(s, got).must)}")
        typer.echo(f"{name}　{got.why.title.text or got.why.question}　{'・'.join(left)}")


@why_app.command("check")
def why_check(
    name: NameOpt,
    show: Annotated[bool, typer.Option("--show", help="数や言葉を差し込んだ台本も出す")] = False,
    settings: SettingsOpt = None,
) -> None:
    """台本のファイルを、台帳の数・昔の人の文・話し方の決まりと照らす（AI を使わない）。"""
    from koten.script.gates import resolver_for
    from koten.why.judge import script_text
    from koten.why.run import check

    s, cfg = _settings(settings)
    with _stopping():
        got = check(s.config_dir, name, cfg)
        told = _judged(s, got) if got.script else None
    if show and got.script:
        typer.echo(script_text(got.why, resolver_for(got.data, got.script)) + "\n")
    typer.echo(f"{got.why.question}（config/whys/{name}.md）")
    if got.script:
        typer.echo(f"長さ：{_length(got, cfg)}")
        typer.echo("見る人が得るもの：" + "／".join(got.why.viewer.gets))
    _show("直す所", got.problems, "red")
    _show("オーナーの返事を待つこと", got.waiting, "yellow")
    if told:
        _show("判定（直すまで公開しない）", told.must, "red")
        _show("判定（直したほうがよい）", told.notes, "yellow")
    if got.problems:
        raise typer.Exit(1)


@why_app.command("judge")
def why_judge(
    name: NameOpt,
    force: Annotated[
        bool, typer.Option("--force", help="同じ文への判定が残っていても、もう一度出す")
    ] = False,
    settings: SettingsOpt = None,
) -> None:
    """台本を別の AI に読ませて、意味の問題を挙げさせる（答えは docs/checks/why-（名前）.json）。

    問題が挙がったら、台本のファイルを直してから、もう一度出す。"""
    from koten.llm import make_llm
    from koten.why.judge import judge
    from koten.why.run import check
    from koten.why.source import WhyError

    s, cfg = _settings(settings)
    with _stopping():
        got = check(s.config_dir, name, cfg)
        if got.problems:
            raise WhyError(f"先に直す（uv run koten why check --id {name}）：{got.problems[0]}")
        told = _judged(s, got) if got.script else None
        if force or told is None or not told.record:
            llm = make_llm(s.section("llm.judge"))
            typer.echo(f"{llm.name} に台本の全文を見せています")
            path = judge(
                got,
                s.config_dir,
                llm,
                s.config_dir.parent / "prompts",
                s.section("why").get("judge_prompt", PROMPT),
                log=typer.echo,
            )
            typer.echo(f"答えを {path} に書きました（git add して commit・push する）")
            told = _judged(s, got)
    _show("直すまで公開しない", told.must, "red")
    _show("直したほうがよい", told.notes, "yellow")
    if told.must:
        raise typer.Exit(1)


@why_app.command("todo")
def why_todo(
    name: NameOpt,
    out: Annotated[
        str | None, typer.Option(help="書き出す先（省くと docs/checks/why-（名前）-todo.json）")
    ] = None,
    settings: SettingsOpt = None,
) -> None:
    """台本で使った数字と出来事のうち、まだ確かめていない行を書き出す（回にする前に確かめられる）。

    sources todo と同じ形なので、確かめのページ（sources page・sources compare）と取り込み（sources
    merge）は、--todo にこのファイルを渡す。"""
    import json
    from datetime import date
    from pathlib import Path

    from koten.media.produce import Episode, unchecked_parts
    from koten.script.gates import resolver_for
    from koten.survey_publishers import load_publishers
    from koten.why.judge import record_path
    from koten.why.run import check
    from koten.why.source import WhyError

    s, cfg = _settings(settings)
    with _stopping():
        got = check(s.config_dir, name, cfg)
        if got.script is None:
            raise WhyError(f"{name}：まだ本文が無い")
        ep = Episode(name, "", got.script, {}, got.data, resolver_for(got.data, got.script))
        parts = unchecked_parts(ep, s.config_dir)
        publishers = load_publishers(s.config_dir)
    dest = Path(out) if out else record_path(s.config_dir, f"{name}-todo")
    dest.parent.mkdir(parents=True, exist_ok=True)
    head = {"episode_id": name, "title": got.script["title"], "made": date.today().isoformat()}
    dest.write_text(json.dumps(head | parts, ensure_ascii=False, indent=1) + "\n", "utf-8")
    urls = [got.data.stats[i]["url"] for i in parts["stats"]]
    private = sum(map(publishers.private, urls)) if publishers else 0
    typer.echo(
        f"{dest} に、まだ確かめていない行を書きました：民間の調査の数字 {private}・"
        f"ほかの数字 {len(parts['stats']) - private}・系列 {len(parts['series'])}・"
        f"研究 {len(parts['findings'])}・出来事 {len(parts['facts'])}"
    )
    if private:
        typer.echo(f"オーナーが見比べるページ：uv run koten sources compare --todo {dest}")
    if len(parts["stats"]) > private or any(parts[k] for k in ("series", "findings", "facts")):
        typer.echo(
            f"任せた確かめのカード：uv run koten sources page --todo {dest} --items （書き出す先）"
        )


@why_app.command("build")
def why_build(name: NameOpt, settings: SettingsOpt = None) -> None:
    """台本のファイルを回にする（Mac で。AI を使わない）。

    直す所と返事を待つことが無く、いまの文への判定が通っているときだけ。同じ「なぜ」の、まだ承認して
    いない回があれば、その回を作り直す。"""
    from koten.db import connect
    from koten.why.run import build
    from koten.worries.master import load_blocked_keywords

    s, cfg = _settings(settings)
    with _stopping():
        r = build(
            connect(s.ssd_root),
            s.ssd_root,
            s.config_dir,
            name,
            cfg,
            load_blocked_keywords(s.config_dir),
            lambda got: _judged(s, got),
            log=typer.echo,
        )
    done = r.state == "script_done"
    typer.secho(f"{r.episode_id}：{r.state}（{r.state_msg}）", fg="green" if done else "red")
    if not done:
        raise typer.Exit(1)
    typer.echo(
        "続けて：uv run koten sources todo --episode latest と scenes brief --episode latest"
    )
