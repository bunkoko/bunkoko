"""台本の側の統計の記号（段2・設計 §6.2）：企画の sha・語りの記号・G1 の数・used_ids・注意。

系列の記号（`<series_id>@<年>`・`<series_id>@<年1>~<年2>`）も stats.csv の行も、EpisodeData と
Resolver と G1 が resolve_key の同じ答えで読む。"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import load_settings
from koten.media import produce
from koten.media.prepare import used_ids
from koten.script import gates
from koten.script.data import EpisodeData
from koten.script.placeholders import format_stat
from koten.script.run import run_script
from koten.script.writer import STAT_ONLY, ScriptConfig, ScriptWriter
from koten.stats.estat import ESTAT_API_CREDIT
from koten.stats.keys import key_sha, resolve_key, stat_numbers
from tests.stat_keys_fixture import build_kdb, rewrite
from tests.test_script import CATEGORIES, PROMPTS, FakeJudge, FakeScriptLLM

WORRY_ID = "W0007"
WORRY = "仕事の量が多すぎて業務が終わらない"


@pytest.fixture
def kdb(settings_file, tmp_path):
    return build_kdb(settings_file, tmp_path)


def episode(kdb, chapters, *, stats=None, fmt="A") -> str:
    """W0007 の悩みと、企画の章 chapters の回（planned）を SSD に入れて、回の ID を返す。

    悩みは tests/m4_corpus.py と同じ形（text_raw と text_general は同じ文・active）で、2 回目からは
    入れない。stats は企画に残す記号ごとの sha（None なら鍵を持たない A〜D の企画）。chapter_id の
    無い章には ch<i>。"""
    with kdb.conn:
        kdb.conn.execute(
            "INSERT OR IGNORE INTO worries(worry_id, text_raw, text_general, themes, audience, "
            "source_type, demand_score, cluster_id, is_representative, status) "
            "VALUES (?, ?, ?, ?, '全般', 'seed', 0, ?, 1, 'active')",
            (WORRY_ID, WORRY, WORRY, json.dumps(["仕事の量"], ensure_ascii=False), WORRY_ID),
        )
        n = kdb.conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        eid = f"E20261201-{n + 1:02d}"
        plan = {
            "format": fmt,
            "format_name": "テスト",
            "theme": [],
            "selection": [],
            "worries": [{"worry_id": WORRY_ID, "text": WORRY}],
            "chapters": [{"chapter_id": f"ch{i}", **c} for i, c in enumerate(chapters)],
        }
        if stats is not None:
            plan["stats"] = stats
        kdb.conn.execute(
            "INSERT INTO episodes(episode_id, format, theme, worry_ids, state, plan_json) "
            "VALUES (?, ?, '[]', ?, 'planned', ?)",
            (eid, fmt, json.dumps([WORRY_ID]), json.dumps(plan, ensure_ascii=False)),
        )
    return eid


def chapter(*segments, chapter_id="ch0", title=""):
    """台本の章（schema.json の形。stat_ids の鍵は持たない）。段落の ID は writer と同じ形。"""
    return {
        "chapter_id": chapter_id,
        "role": "context",
        "title": title,
        "target_sec": 60,
        "segments": [
            {"seg_id": f"{chapter_id}-s{i}", **seg} for i, seg in enumerate(segments, start=1)
        ],
    }


def stat(text):
    m = STAT_ONLY.match(text)
    return {"kind": "stat", "text": text, "visual": {"type": "chart", "ref": m.group(1).strip()}}


def narr(text):
    return {"kind": "narration", "text": text, "visual": {"type": "photo", "ref": None}}


def test_a_changed_number_warns_and_a_new_break_blocks(kdb):  # Review Focus 1
    key = "work_rate@2019~2024"
    eid = episode(
        kdb,
        [{"stat_ids": [key, "old_stat"]}],
        stats={key: key_sha(resolve_key(kdb.conn, key)[0])},
    )
    assert set(EpisodeData.load(kdb.conn, kdb.ssd, eid).stats) == {key, "old_stat"}
    rewrite(kdb, value={("work_rate", "2024"): "12.6"})
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert key in data.stats and data.stat_issues == [
        f"{key}：企画のあとで統計の文が変わった（今の文を使う）"
    ]
    rewrite(kdb, breaks={"work_rate": ["2019", "2020"]})
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert key not in data.stats and data.stat_issues[0].startswith(f"{key}：調べ方が変わっている")


def test_loose_keys_never_resolve(kdb):  # Review Focus 2
    eid = episode(kdb, [{"stat_ids": ["work_rate@2019 ~2024"]}])
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert data.stats == {} and "記号の形が違う" in data.stat_issues[0]
    data = EpisodeData.load(
        kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": ["work_rate@2019~2024"]}])
    )
    # 台本の章 ch0 は stat_ids を持たない。渡した記号は保存した企画の ch0 から読む
    ch = chapter(stat("{{stat:work_rate@2019〜2024}}"), narr("{{stat:work_rate@2019~2020}}を見る"))
    issues = gates.g1_chapter(ch, data, [])
    assert any("この回の統計にない" in x for x in issues)
    assert any("この章に渡していない統計 work_rate@2019~2020" in x for x in issues)


def test_g1_checks_every_number_and_titles(kdb):
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": ["people@2018~2025"]}]))
    ch = chapter(narr("1398万人もいた"), narr("今は253万人"), title="{{stat:people@2018~2025}}")
    issues = gates.g1_chapter(ch, data, [])
    assert any("統計の数字「1398」" in x for x in issues)
    assert any("統計の数字「253」" in x for x in issues)
    assert any("章タイトル・つなぎの文に統計の記号を使わない" in x for x in issues)


def test_g1_reads_the_offered_stats_from_the_saved_plan(kdb):
    key = "work_rate@2019~2024"
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": [key]}, {}]))
    told = f"この章に渡していない統計 {key} を語りで使っている"
    # 企画の ch0 に渡した記号は語りで指してよい（差し込みと同じに前後の空白は取る）
    ok = chapter(narr(f"{{{{stat: {key} }}}}を見る"))
    assert not any("この章に渡していない統計" in x for x in gates.g1_chapter(ok, data, []))
    # 企画の ch1 には渡していない。企画に無い章も同じ。渡したもの（offered_stats）があれば先
    for cid in ("ch1", "ch9"):
        ch = chapter(narr(f"{{{{stat:{key}}}}}を見る"), chapter_id=cid)
        assert f"{cid}-s1：{told}" in gates.g1_chapter(ch, data, [])
        assert not any(told in x for x in gates.g1_chapter(ch, data, [], offered_stats={key}))


def test_g1_stops_a_stat_key_in_a_chapter_title_once(kdb):
    key = "people@2018~2025"
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{}, {"stat_ids": [key]}]))
    t = f"{{{{stat:{key}}}}}"
    # ch1 からは章タイトルがつなぎ（transition）の段落になる（writer.build）。問題は段落で1つ
    title = {"kind": "transition", "text": t, "visual": {"type": "title_card", "ref": None}}
    ch = chapter(title, narr("数を見る。"), chapter_id="ch1", title=t)
    got = [x for x in gates.g1_chapter(ch, data, []) if gates.STAT_IN_TITLE in x]
    assert got == [f"ch1-s1：{gates.STAT_IN_TITLE}"]


def test_run_passes_the_plan_chapters_stats(kdb, monkeypatch):
    # 形式 A の回。企画の章（FakeScriptLLM が書ける形）の stat_ids は ["old_stat"]
    eid = episode(
        kdb,
        [{"role": "opening", "target_sec": 60, "candidate_ids": [], "stat_ids": ["old_stat"]}],
        fmt="A",
    )
    seen, real = {}, gates.g1_chapter

    def spy(ch, *a, offered_stats=None, **kw):
        seen[ch["chapter_id"]] = offered_stats
        return real(ch, *a, offered_stats=offered_stats, **kw)

    monkeypatch.setattr(gates, "g1_chapter", spy)
    cfg = ScriptConfig()  # tests/test_script.py の run と同じ偽の台本作家と判定役
    run_script(
        kdb.conn,
        kdb.ssd,
        eid,
        ScriptWriter(FakeScriptLLM(), PROMPTS, cfg),
        gates.FaithfulnessJudge(FakeJudge(), PROMPTS),
        CATEGORIES,
        cfg,
    )
    assert seen["ch0"] == {"old_stat"}


def test_used_ids_counts_keys_in_narration():
    script = {"chapters": [chapter(narr("そこで{{stat:work_rate@2024}}を見る"))]}
    assert used_ids(script)["stats"] == ["work_rate@2024"]
    # 章タイトル → 段落の順（出てきた順）。統計の段落の記号と語りの記号は重ねない
    script["chapters"].append(
        chapter(
            stat("{{stat:old_stat}}"),
            narr("{{stat: old_stat }}と{{stat:idx@2025}}"),
            chapter_id="ch1",
            title="{{stat:people@2018~2025}}",
        )
    )
    got = used_ids(script)
    assert got["stats"] == ["work_rate@2024", "people@2018~2025", "old_stat", "idx@2025"]
    kinds = ["quotes", "sayings", "senjin", "stats", "facts", "refs", "findings", "story"]
    assert list(got) == kinds


def test_a_stale_series_is_a_note_not_a_blocker(kdb):
    key = "work_rate@2024"
    eid = episode(kdb, [{"stat_ids": [key]}], stats={key: key_sha(resolve_key(kdb.conn, key)[0])})
    rewrite(kdb, latest_known={"work_rate": "2025"})
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert key in data.stats and data.stat_issues == []
    assert data.stat_notes == [
        f"{key}：元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"
    ]


def test_approval_warns_on_notes_and_changed_numbers_and_blocks_a_new_break(
    kdb, settings_file, tmp_path
):
    key = "work_rate@2019~2024"
    eid = episode(kdb, [{"stat_ids": [key]}], stats={key: key_sha(resolve_key(kdb.conn, key)[0])})
    script = {"chapters": [chapter(stat(f"{{{{stat:{key}}}}}"))], "human_take": {}}
    s = load_settings(settings_file)

    def check() -> tuple[list[str], list[str]]:
        data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
        ep = produce.Episode(eid, "rendered", script, {}, data, gates.resolver_for(data))
        return produce.blockers_for(s, ep, holds=[], media=tmp_path / "media")

    rewrite(kdb, value={("work_rate", "2024"): "12.6"}, latest_known={"work_rate": "2025"})
    blockers, warnings = check()
    changed = f"{key}：企画のあとで統計の文が変わった（今の文を使う）"
    note = f"{key}：元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"
    assert f"台本のあとで変わった：{changed}" in warnings and f"統計の注意：{note}" in warnings
    assert not any("台本のあとで使えなくなった" in b or note in b for b in blockers)
    rewrite(kdb, breaks={"work_rate": ["2019", "2020"]})
    blockers, _ = check()
    gone = f"台本のあとで使えなくなった：{key}：調べ方が変わっている"
    assert any(b.startswith(gone) for b in blockers)


def test_approval_blocks_a_description_without_the_estat_credit(kdb, settings_file, tmp_path):
    key = "hours_fy@1986~2021"
    eid = episode(kdb, [{"stat_ids": [key]}])
    script = {"chapters": [chapter(stat(f"{{{{stat:{key}}}}}"))], "human_take": {}}
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    data.stats[key]["uses_api"] = True  # 試しの台帳はファイルの系列なので、API の系列の答えにする
    ep = produce.Episode(eid, "rendered", script, {}, data, gates.resolver_for(data))
    media = tmp_path / "media"
    desc = media / "kit" / "description.txt"
    desc.parent.mkdir(parents=True)
    desc.write_text("説明欄\n", "utf-8")
    want = f"説明欄に e-Stat の API のクレジットが無い（koten produce --episode {eid} --from kit）"
    s = load_settings(settings_file)
    # VOICEVOX のクレジットが空の止めとは別に止める
    blockers, _ = produce.blockers_for(s, ep, holds=[], media=media)
    assert want in blockers and any("VOICEVOX のクレジットが空" in b for b in blockers)
    desc.write_text(f"説明欄\n{ESTAT_API_CREDIT}\n", "utf-8")
    blockers, _ = produce.blockers_for(s, ep, holds=[], media=media)
    assert want not in blockers


def test_script_show_tells_the_stat_notes(kdb, settings_file):
    key = "work_rate@2024"
    eid = episode(kdb, [{"stat_ids": [key]}])
    script = {
        "episode_id": eid,
        "format": "A",
        "title": "テスト",
        "chapters": [
            chapter(narr("今日の数を見る。"), stat(f"{{{{stat:{key}}}}}"), title="はじめ")
        ],
        "human_take": {"chapter_id": "ch0", "text": None, "audio_path": None},
    }
    with kdb.conn:
        kdb.conn.execute(
            "UPDATE episodes SET script_json = ? WHERE episode_id = ?",
            (json.dumps(script, ensure_ascii=False), eid),
        )
    rewrite(kdb, latest_known={"work_rate": "2025"})
    args = ["script", "--episode", eid, "--show", "--settings", str(settings_file)]
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 0, res.output
    note = f"{key}：元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"
    assert f"※統計 {note}" in res.output
    assert "【統計】就業している人の割合は12.5％（労働力調査、2024年）" in res.output


def test_resolver_speaks_a_compare_key_like_the_screen(kdb):
    key = "people@2018~2025"
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": [key]}]))
    r, t = gates.resolver_for(data), f"{{{{stat:{key}}}}}"
    assert r.speak(t) == r.resolve(t) == format_stat(data.stats[key])


def test_stat_numbers_reads_every_value_with_and_without_commas(kdb):
    d = resolve_key(kdb.conn, "people@2018~2025")[0]
    assert stat_numbers(d) == ["253", "1,398", "1398"]
    assert stat_numbers({"value": "7割超"}) == ["7割超"]
    assert stat_numbers({"value": "", "value1": None}) == []


@pytest.mark.parametrize(
    "mark",
    [
        "{{stat_value:work_rate@2024}}",
        "{{stat_name:work_rate@2019~2024}}",
        "{{stat_move:work_rate@2019~2024}}",
        "{{finding_say:FN-x}}",
        "{{answer:t_after}}",
        "{{senjin_name:SJ-m}}",
    ],
)
def test_g1_flags_the_s_only_marks_in_a_to_d(kdb, mark):
    """形式 S だけの記号（統計の名前・数・年・動き・出典、研究の短い一文、先人、問い・答え・提案）
    は、A〜D の台本では使えない（差し込めても、渡した統計の確かめ R2-42 を通らない。M4）。"""
    key = "work_rate@2019~2024"
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": [key]}]))
    issues = gates.g1_chapter(chapter(narr(f"{mark}を見る。")), data, [])
    assert f"ch0-s1：形式 S だけの記号 {mark} は使えない（形式 A〜D の記号で書く）" in issues
    # 形式 A〜D の記号は今のまま
    ok = gates.g1_chapter(chapter(narr(f"{{{{stat:{key}}}}}を見る。")), data, [])
    assert not any("形式 S だけの記号" in x for x in ok)
