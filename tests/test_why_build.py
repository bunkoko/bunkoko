"""「なぜ」の回：台本のファイルから企画と台本を組み立て、回にする。声と画面のカードまで。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import load_settings
from koten.db import load_stats
from koten.media import produce
from koten.media.produce import _who
from koten.media.s_screens import s_card_specs
from koten.media.screen_brief import _line_kind
from koten.script.gates import resolver_for
from koten.script.run import schema_errors
from koten.script.writer import ScriptConfig
from koten.why import is_why
from koten.why.judge import Verdict
from koten.why.run import _ledger_db, build, check
from koten.why.source import WhyError, read_why
from tests.s_fixture import settings_in
from tests.test_produce_s import SProduce, _write_settings
from tests.why_fixture import (
    ANSWER,
    STUDY,
    TITLES_ONLY,
    WHY,
    why_config,
    with_study,
    write_why,
)

SHORT = ScriptConfig(min_sec=60, max_sec=900)
NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
QUESTION = "残業は減ったのに、なぜ息つくひまもないのか"


def passed(_):
    return Verdict({"judge": "judge-x"}, notes=["1-1「早い」：言い方"])


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    return check(why_config(tmp_path_factory.mktemp("why")), "test", SHORT, now=NOW)


def screen(got, words: str) -> list[tuple[str, str]]:
    """words で始まる段落の画面の文字。"""
    for ch in got.script["chapters"]:
        for seg in ch["segments"]:
            if seg["text"].startswith(words):
                rows = [i for i in ch["screen"] if i["seg_id"] == seg["seg_id"]]
                return [(i["kind"], i["text"]) for i in rows]
    raise AssertionError(words)


def test_the_plan_counts_what_each_chapter_uses(got):
    plan = got.data.plan
    assert (
        is_why(plan) and plan["format"] == "S" and plan["why"] == {"name": "test", "sha": got.sha}
    )
    by = {c["role"]: c for c in plan["chapters"]}
    assert by["truth"]["stat_ids"] == [
        "lfs_x@2025", "lfs_x@2018", "hours_2018", "hours_2025", "lfs_x@2018~2025",
    ]  # fmt: skip
    assert by["reason"]["fact_ids"] == ["F-x-cap"]
    assert by["guess"]["stat_ids"] == ["hours_2018", "hours_2025"]  # 推定の数のもと
    assert by["words"]["saying_ids"] == ["MG-test-words"]
    assert plan["short"] == [["series", "lfs_x"]]  # グラフの名前の短い言い方だけ
    assert set(plan["stats"]) == set(by["truth"]["stat_ids"])
    assert plan["persona"]["job"] == "会社員" and plan["listener"] is True


def test_another_person_reaches_the_one_who_writes_the_screens(got, tmp_path):
    assert "people" not in got.data.plan
    line = "仕事の量は、働く時間ほどには減っていないのだろう。"
    text = WHY.replace("plain:\n", "people:\n  Bさん: 半年で辞めた新人\nplain:\n", 1)
    config_dir = why_config(tmp_path, text.replace(line, line + "Bさんの席は空いている。", 1))
    plan = check(config_dir, "test", SHORT).data.plan
    assert plan["people"] == {"Bさん": "半年で辞めた新人"}
    who = _who(SimpleNamespace(data=SimpleNamespace(plan=plan)))
    assert who.startswith("Aさん・会社員・") and who.endswith(
        "・ほかに出てくる人：Bさん（半年で辞めた新人）"
    )


def test_the_script_has_the_shape_the_later_steps_read(got):
    script = {**got.script, "episode_id": "E20261230-01"}
    assert schema_errors(script) == []
    first, truth = script["chapters"][:2]
    assert first["segments"][0]["kind"] == "narration"  # はじめの章は、すぐ場面から
    assert truth["segments"][0] == {
        "seg_id": "ch2-s1",
        "text": "働く時間は短くなったのか",
        "kind": "transition",
        "visual": {"type": "title_card", "ref": None},
    }
    cats = [s for ch in script["chapters"] for s in ch["segments"] if s["kind"] == "listener"]
    assert [(c["seg_id"], c["slot"]) for c in cats] == [("ch1-l1", "open"), ("ch5-l1", "open")]
    assert script["title"] == QUESTION


def test_the_cat_tilts_its_head_only_when_it_asks(tmp_path):
    line = "仕事の量は、働く時間ほどには減っていないのだろう。"
    text = WHY.replace(line, line + "\n\n猫：ふしぎだね。", 1)
    got = check(why_config(tmp_path, text), "test", SHORT)
    assert got.problems == []
    cats = [s for ch in got.script["chapters"] for s in ch["segments"] if s["kind"] == "listener"]
    # open は首をかしげる絵、after_stat は驚いた絵
    assert [c["slot"] for c in cats] == ["open", "after_stat", "open"]


def test_the_screen_gets_heads_and_sources(got):
    assert screen(got, "総務省の") == [
        ("stat", "週に60時間以上働いた人　{{stat_value:lfs_x@2025}}（{{stat_year:lfs_x@2025}}）"),
        ("note", "雇われて働く人のうちの割合"),
        ("source", "出典：{{stat_src:lfs_x@2025}}"),
    ]
    chart, source = screen(got, "長い残業を")
    assert chart[1].startswith("{{stat_name:lfs_x@2025}}　{{stat_value:lfs_x@2018}}（")
    assert source == ("source", "出典：{{stat_src:lfs_x@2018~2025}}")
    # 同じ調査の 2 つの数は、出典を 1 度だけ
    assert screen(got, "毎月勤労")[-1] == ("source", "出典：{{stat_src:hours_2018}}")
    assert screen(got, "{{fact:F-x-cap}}") == [
        ("fact", "{{fact:F-x-cap}}"),
        ("source", "出典：厚生労働省「上限規制の解説」"),
    ]
    assert screen(got, "ここからは")[0] == (
        "stat",
        "推定：{{val:cut}} × 60分 ÷ {{val:days}}　{{val:cut_day}}",
    )
    assert screen(got, QUESTION + "。私の") == [
        ("thesis", f"問い：{QUESTION}"),
        ("thesis", f"答え：{ANSWER}"),
    ]


def test_a_study_card_shows_who_was_studied_and_what_is_not_known(tmp_path):
    got = check(with_study(why_config(tmp_path)), "test", SHORT)
    assert got.problems == []
    rows = screen(got, f"{{{{finding_how:{STUDY}}}}}")
    assert rows == [
        ("finding", f"{{{{finding_say:{STUDY}}}}}"),
        ("finding", f"調べた人：{{{{finding_pop_point:{STUDY}}}}}"),
        ("finding", f"注意：{{{{finding_limits_point:{STUDY}}}}}"),
        ("source", f"出典：{{{{finding_src:{STUDY}}}}}"),
    ]
    by = {c["role"]: c for c in got.data.plan["chapters"]}
    assert by["reason"]["finding_ids"] == [STUDY]
    assert f"調べた人：{{{{finding_pop:{STUDY}}}}}" in got.script["description"]
    specs = s_card_specs(got.script, resolver_for(got.data, got.script))
    card = next(c for c in specs if any(x["kind"] == "finding" for x in c.lines))
    assert _line_kind(card.lines) == "研究"


def test_the_description_keeps_the_exact_words(got):
    lines = got.script["description"]
    assert lines[:3] == [
        "{{stat:lfs_x@2025}}",
        "注意：雇われて働く人のうちの割合",
        "{{stat:lfs_x@2018~2025}}",
    ]
    assert "推定：{{val:cut}} × 60分 ÷ {{val:days}}　{{val:cut_day}}" in lines
    assert "置いた仮定：{{val:days}}（ひと月に働く日の数を置いた）" in lines


def test_a_file_with_only_titles_waits_for_the_owner(tmp_path):
    config = why_config(tmp_path, TITLES_ONLY)
    got = check(config, "test", SHORT)
    assert got.script is None and got.problems == []
    assert got.waiting == ["題名を選んでもらう（title）"]
    with pytest.raises(WhyError, match="ありません"):
        check(config, "gone", SHORT)


# --- 回にする -------------------------------------------------------------------


@pytest.fixture
def env(settings_file, tmp_path):
    config = why_config(tmp_path)
    s = _write_settings(load_settings(settings_in(config, settings_file)), tmp_path)
    text = s.path.read_text("utf-8")  # 黒い猫の声
    s.path.write_text(
        text.replace("speaker_id = 3\n", "speaker_id = 3\nlistener_speaker_id = 58\n")
    )
    s = load_settings(s.path)
    return s, _ledger_db(s.ssd_root, read_why(config, "test"), config)


def make(env, judged=passed, **kw):
    s, conn = env
    return build(conn, s.ssd_root, s.config_dir, "test", SHORT, {}, judged, now=NOW, **kw)


def row(env, eid):
    return env[1].execute("SELECT * FROM episodes WHERE episode_id = ?", (eid,)).fetchone()


def test_a_checked_script_becomes_an_episode_and_is_renewed(env):
    r = make(env)
    assert r.state == "script_done", r.state_msg
    saved = row(env, r.episode_id)
    assert (saved["format"], saved["state"]) == ("S", "script_done")
    told = json.loads(saved["verification_json"])
    assert told["G3"]["judge"] == "judge-x"
    assert told["viewing"]["issues"] == ["判定役：1-1「早い」：言い方"]  # 止めない注意
    write_why(env[0].config_dir, WHY.replace("少しずつ減ってきたのだ", "少しずつ減ったのである"))
    again = make(env)
    assert again.episode_id == r.episode_id  # 同じ「なぜ」の回を直す
    assert "少しずつ減ったのである" in row(env, r.episode_id)["script_json"]
    env[1].execute("UPDATE episodes SET state = 'approved'")
    with pytest.raises(WhyError, match="承認か公開のあと"):
        make(env)


def test_nothing_is_saved_until_everything_is_ready(env):
    s, conn = env
    with pytest.raises(WhyError, match="判定：まだ判定していない"):
        make(env, lambda _: Verdict(must=["まだ判定していない"]))
    write_why(s.config_dir, WHY.replace("取っておく, by: オーナー, at: 2026-12-30}", "取っておく}"))
    with pytest.raises(WhyError, match="返事を待つ：提案を確かめてもらう"):
        make(env)
    write_why(s.config_dir, WHY.replace("少しずつ減って", "年々減って"))
    with pytest.raises(WhyError, match="直す：.*年々"):
        make(env)
    write_why(s.config_dir, TITLES_ONLY)
    with pytest.raises(WhyError, match="まだ本文が無い"):
        make(env)
    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 0


def test_an_old_database_is_refused(env):
    s, conn = env
    path = s.config_dir / "stats.csv"
    new = path.read_text("utf-8")
    path.write_text(new.replace("167.5", "167.9"), "utf-8")
    load_stats(conn, path)
    path.write_text(new, "utf-8")
    with pytest.raises(WhyError, match="台帳より古い.*koten db init"):
        make(env)


def test_commands_of_the_old_flow_point_to_the_file(env):
    """前の流れの「台本を書く」「事実を付け直す」は、台本のファイルを直すように案内して断る。"""
    s, conn = env
    eid = make(env).episode_id
    text = s.path.read_text("utf-8")
    s.path.write_text(text.replace('provider = "anthropic"', 'provider = "claude_cli"'), "utf-8")
    for argv in (["script", "--force"], ["facts", "attach", "--force"]):
        out = CliRunner().invoke(
            app, [*argv, "--episode", eid, "--settings", str(s.path)], env={"COLUMNS": "200"}
        )
        assert out.exit_code == 2 and "config/whys/test.md" in out.output, out.output
    out = CliRunner().invoke(app, ["script", "--show", "--episode", eid, "--settings", str(s.path)])
    assert out.exit_code == 0 and f"問い：{QUESTION}" in out.output, out.output
    assert row(env, eid)["state"] == "script_done"


def test_voice_and_cards_come_from_the_same_script(env):
    s, conn = env
    p = SProduce(s, make(env).episode_id, conn)
    m = produce.step_voice(s, conn, p.eid, client=p.client(), listener_client=p.client())
    segs = [x for ch in m.chapters for x in ch.segments]
    assert all("{{" not in x.display and "{{" not in x.reading for x in segs)
    assert any("四パーセントほどになった" in x.display for x in segs)
    ep = p.episode()
    cards = {c.seg_id: c for c in s_card_specs(ep.script, ep.resolver)}
    assert cards["ch2-s3"].type == "line_chart"
    figure = cards["ch2-s2"]
    assert figure.type == "screen_card"
    assert [x["kind"] for x in figure.lines] == ["stat", "source", "note"]
    assert figure.lines[0]["text"] == "週に60時間以上働いた人　4.2%（2025年）"
    guess = cards["ch4-s2"].lines[0]["text"]
    assert guess == "推定：7.0時間 × 60分 ÷ 20日　21分"
    assert cards["ch5-s3"].type == "quote_card"
