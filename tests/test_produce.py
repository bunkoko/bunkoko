"""M6：台本のあとの段を通しで動かす（音声 → 画面 → 組み立て → 公開用キット → 確認画面 → 承認）。

VOICEVOX は偽物、写真は ffmpeg で作った色の画像。動画は小さく（320×180・10fps）作る。
ffmpeg と Playwright（Chromium）が無ければ飛ばす。
"""

from __future__ import annotations

import json
import shutil
import subprocess

import httpx
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR, load_settings
from koten.db import connect
from koten.media import produce
from koten.media.episode_music import chosen, save_choice
from koten.media.model import MANIFEST, media_dir
from koten.media.prepare import NOTICE_ADVICE, used_ids
from koten.render.ffmpeg import probe_duration
from koten.voice.voicevox import VoicevoxClient
from tests.m4_corpus import build
from tests.test_music import song
from tests.test_script import planned, run
from tests.test_voice_synth import ENDPOINT, FakeEngine


def _playwright_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or not _playwright_ok(),
    reason="ffmpeg か Playwright（Chromium）が無い",
)


@pytest.fixture
def env(settings_file):
    """小さな検索の索引と、台本を書ける回の材料（tests/test_script.py の env と同じ）。"""
    s = load_settings(settings_file)
    build(s.require_hdd(), s.ssd_root, DEFAULT_CONFIG_DIR)
    return s


def _settings_for(env, tmp_path, *, credit: str = ""):
    photos = tmp_path / "photos"
    photos.mkdir(parents=True)
    for i, color in enumerate(("navy", "olive", "maroon")):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color={color}:s=640x480",
                "-frames:v",
                "1",
                str(photos / f"p{i}.jpg"),
            ],
            check=True,
        )
    text = env.path.read_text("utf-8").replace(
        "[paths]\n", f'[paths]\nphotos_dir = "{photos}"\n', 1
    )
    text = text.replace(
        '[voicevox]\nendpoint = "http://127.0.0.1:9"\n',
        f'[voicevox]\nendpoint = "{ENDPOINT}"\nspeaker_id = 3\ncredit = "{credit}"\n',
    )
    text += '\n[video]\nwidth = 320\nheight = 180\nfps = 10\nbitrate = "200k"\n'
    text += "\n[episode]\nmin_sec = 1\nmax_sec = 10000\nchars_per_min = 300\n"
    path = tmp_path / "s.toml"
    path.write_text(text, "utf-8")
    return load_settings(path)


def test_produce_from_script_to_approval(env, tmp_path):
    eid = planned(env, "A", worry_id="W0001")
    r, _ = run(env, eid)
    assert r.state == "script_done"
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    engine = FakeEngine()
    client = VoicevoxClient(ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(engine)))
    logs: list[str] = []
    save_choice(conn, eid, [song(1)])

    # 音声：同じ speaker が両方に渡る・時刻が残る・状態が voiced
    m = produce.step_voice(s, conn, eid, client=client, log=logs.append)
    media = media_dir(s.require_hdd(), eid)
    assert (media / MANIFEST).exists() and m.total_sec > 0
    assert {q.url.params["speaker"] for q in engine.paths("/audio_query")} == {"3"}
    assert {q.url.params["speaker"] for q in engine.paths("/synthesis")} == {"3"}
    state = conn.execute("SELECT state FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    assert state == "voiced"
    # 章タイトルの記号は差し込まれている（G1 で {{author:}} などを使う）
    assert all("{{" not in c.title for c in m.chapters)

    # 画面：カードと写真で章をすき間なく覆う・使った写真を記録する
    shots = produce.step_visuals(s, conn, eid, log=logs.append)
    assert shots.photos_used and set(shots.photos_used) <= {"p0.jpg", "p1.jpg", "p2.jpg"}
    for ch in m.chapters:
        mine = [x for x in shots.shots if x.chapter_id == ch.chapter_id]
        assert abs(sum(x.duration for x in mine) - ch.duration) < 1e-6
    assert any(x.kind == "quote_card" for x in shots.shots)
    used = {
        r[0]
        for r in conn.execute(
            "SELECT path FROM media_usage WHERE episode_id = ? AND kind = 'photo'", (eid,)
        )
    }
    assert used == set(shots.photos_used)
    assert chosen(conn, eid) == [song(1).sha]  # この回の曲の選びは、声と画面を作り直しても残る

    # 組み立て：長さが音声と合う。G7（章の長さ）は、この小さな台本では範囲の外になる
    out, issues = produce.step_render(s, conn, eid, log=logs.append)
    assert out.exists() and abs(probe_duration(out) - m.total_sec) < 0.3
    assert issues and all("章" in x or "合計" in x for x in issues)
    v = json.loads(
        conn.execute(
            "SELECT verification_json FROM episodes WHERE episode_id = ?", (eid,)
        ).fetchone()[0]
    )
    assert v["G7"]["ok"] is False

    # 公開用キット：説明欄・字幕・チャプター・サムネイル（形式 A は悩みの言葉の明るい地と黒地）
    kit = produce.step_kit(s, conn, eid, log=logs.append)
    assert kit["thumbnails"] == ["kit/thumb_1.png", "kit/thumb_2.png"]
    desc = (media / "kit" / "description.txt").read_text("utf-8")
    assert "▼この動画で読んだ古典" in desc and "{{" not in desc
    # 作り方の節は説明欄に入れない。助言ではない旨は注意書きに入る（2026-12-20 オーナー 質問1）
    assert "▼この動画の作り方" not in desc and "自分の声で録った" not in desc
    assert NOTICE_ADVICE in desc
    assert (media / "kit" / "subtitles.srt").read_text("utf-8").startswith("1\n")

    # 確認画面：承認できない理由（G7・クレジット）が出る。人の一言が無いことでは止めない
    # （2026-12-20 オーナー「最後の一言をない場合でも動画が作成できるようにしておいてほしい」）
    page, blockers = produce.step_review(s, conn, eid, holds=[], log=logs.append)
    assert page.exists()
    html = page.read_text("utf-8")
    assert any(b.startswith("G7") for b in blockers)
    assert any("クレジット" in b for b in blockers)
    assert not any("人の一言" in b for b in blockers)
    assert "一言の無いまま動画を作りました" in html
    # チャンネルの概要の作り方の文は、回の承認を止めない（2026-12-20 オーナー 質問1）
    assert not any("作り方の文" in b for b in blockers)
    assert "VOICEVOX のクレジットが空" in html

    # CLI：承認は止まる。人の一言（オーナーの声）が入り、クレジットを書き、G7 を通したら承認できる
    st = ["--settings", str(s.path)]
    res = CliRunner().invoke(app, ["episode", "approve", "--episode", eid, *st])
    assert res.exit_code == 2 and "G7" in res.output, res.output
    # 声を入れて作り直した後と同じ形にする（作り直しは時間がかかるので、列を直接書く）
    take_row = json.loads(
        conn.execute("SELECT script_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )
    take = {
        "chapter_id": take_row["human_take"]["chapter_id"],
        "text": "私も同じ年がありました。",
        "audio_path": "voice/human_take.wav",
        "skip": False,
    }
    take_row["human_take"] = take
    with conn:
        conn.execute(
            "UPDATE episodes SET human_take = ?, script_json = ? WHERE episode_id = ?",
            (
                json.dumps(take, ensure_ascii=False),
                json.dumps(take_row, ensure_ascii=False),
                eid,
            ),
        )
    s2 = _settings_for(env, tmp_path / "with_credit", credit="VOICEVOX:テスト")
    v["G7"] = {"ok": True, "issues": []}
    with conn:
        conn.execute(
            "UPDATE episodes SET verification_json = ? WHERE episode_id = ?",
            (json.dumps(v, ensure_ascii=False), eid),
        )
    # この回で使った統計・研究を人が元の資料で確かめるまで、承認できない
    used = used_ids(
        json.loads(
            conn.execute(
                "SELECT script_json FROM episodes WHERE episode_id = ?", (eid,)
            ).fetchone()[0]
        )
    )
    res = CliRunner().invoke(
        app, ["episode", "approve", "--episode", eid, "--settings", str(s2.path)]
    )
    if used["stats"] or used["findings"]:
        assert (
            res.exit_code == 2
            and "まだ確かめていない統計・研究（オーナーか任せた確かめが要る）" in res.output
        ), res.output
    with conn:
        conn.execute("UPDATE stats SET checked_by = 'オーナー', checked_at = '2026-11-24'")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'findings'").fetchone():
            conn.execute("UPDATE findings SET status = 'verified'")
    # クレジットを書いたら、説明欄を作り直すまで承認できない
    res = CliRunner().invoke(
        app, ["episode", "approve", "--episode", eid, "--settings", str(s2.path)]
    )
    assert res.exit_code == 2 and "クレジットが無い" in res.output, res.output
    assert "まだ確かめていない統計・研究（オーナーか任せた確かめが要る）" not in res.output
    produce.step_kit(s2, conn, eid, log=logs.append)
    desc = (media / "kit" / "description.txt").read_text("utf-8")
    assert "音声：VOICEVOX:テスト" in desc
    # 一言を入れた回も、説明欄に一言の行は入れない（作り方の節をやめた。2026-12-20 オーナー 質問1）
    assert "自分の声で録った" not in desc
    res = CliRunner().invoke(
        app, ["episode", "approve", "--episode", eid, "--note", "見た", "--settings", str(s2.path)]
    )
    assert res.exit_code == 0, res.output
    row = conn.execute(
        "SELECT state, reviewer_note FROM episodes WHERE episode_id = ?", (eid,)
    ).fetchone()
    assert (row["state"], row["reviewer_note"]) == ("reviewed", "見た")

    # 承認のあとで画面を作り直したら、動画を作り直して確かめ直すまで承認できない
    produce.step_visuals(s2, conn, eid, log=logs.append)
    state_now = conn.execute("SELECT state FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[
        0
    ]
    assert state_now == "voiced"
    # 差し戻した回は、音声から作り直すまで画面も動画も作らない（古い動画を rendered にしない）
    res = CliRunner().invoke(
        app,
        ["episode", "reject", "--episode", eid, "--to", "script_done", "--note", "直す", *st],
    )
    assert res.exit_code == 0, res.output
    with pytest.raises(produce.ProduceError, match="音声のあと"):
        produce.step_render(s2, conn, eid, log=logs.append)
    with pytest.raises(produce.ProduceError, match="音声のあと"):
        produce.step_visuals(s2, conn, eid, log=logs.append)


def test_recent_photos_are_not_reused(env, tmp_path):
    """直近5回で使った写真は、次の回で選ばない。"""
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    with conn:
        for i in range(2):
            conn.execute(
                "INSERT INTO episodes(episode_id, format, worry_ids, state) "
                "VALUES (?, 'A', '[]', 'rendered')",
                (f"E0-{i}",),
            )
        conn.execute("INSERT INTO media_usage VALUES ('E0-0', 'photo', 'p0.jpg')")
        conn.execute("INSERT INTO media_usage VALUES ('E0-1', 'photo', 'p1.jpg')")
    assert produce.recent_photos(conn, "E9") == {"p0.jpg", "p1.jpg"}
    assert produce.recent_photos(conn, "E9", n=1) in ({"p0.jpg"}, {"p1.jpg"})
    with conn:
        conn.execute("UPDATE episodes SET state = 'discarded' WHERE episode_id = 'E0-0'")
    assert produce.recent_photos(conn, "E9") == {"p1.jpg"}


def test_voice_only_check_page_has_audio(env, tmp_path):
    """画面の前に、台本と音声だけで確かめる：確認画面に章ごとと通しの音声が出る。"""
    eid = planned(env, "A", worry_id="W0001")
    r, _ = run(env, eid)
    assert r.state == "script_done"
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    client = VoicevoxClient(
        ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(FakeEngine()))
    )
    m = produce.step_voice(s, conn, eid, client=client, log=lambda _: None)
    page, blockers = produce.step_review(s, conn, eid, holds=[], log=lambda _: None)
    html = page.read_text("utf-8")
    media = media_dir(s.require_hdd(), eid)
    whole = media / "voice" / "all.wav"
    # 音声と台本を並べた通しの音声（1つ）と、章ごと・通しの表（章の数 + 1）
    assert whole.exists() and html.count("<audio") == len(m.chapters) + 2
    assert 'id="sync-lines"' in html and html.count("data-t0=") > len(m.chapters)
    import wave

    with wave.open(str(whole), "rb") as w:
        assert abs(w.getnframes() / w.getframerate() - m.total_sec) < 0.01
    assert any("状態が voiced" in b for b in blockers)  # 承認はまだ（画面と動画がこれから）


def test_produce_to_checks_step_names(env, tmp_path):
    s = _settings_for(env, tmp_path)
    st = ["--settings", str(s.path)]
    res = CliRunner().invoke(app, ["produce", "--episode", "E1", "--to", "audio", *st])
    assert res.exit_code == 2 and "--to は" in res.output
    res = CliRunner().invoke(
        app, ["produce", "--episode", "E1", "--from", "render", "--to", "voice", *st]
    )
    assert res.exit_code == 2 and "前の段" in res.output


def test_stale_segments_catch_text_changed_after_voice(env, tmp_path):
    """音声のあとで台帳の文（統計の数字・研究の一文など）が変わったら、承認の前に気づく。"""
    eid = planned(env, "A", worry_id="W0001")
    r, _ = run(env, eid)
    assert r.state == "script_done"
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    client = VoicevoxClient(
        ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(FakeEngine()))
    )
    produce.step_voice(s, conn, eid, client=client, log=lambda _: None)
    media = media_dir(s.require_hdd(), eid)
    ep = produce.load_episode(conn, s.ssd_root, eid)
    assert produce.stale_segments(s, ep, media) == []
    # 音声に入った文と、今の台帳で差し込んだ文が違う段落を数える
    from koten.media.model import VoiceManifest

    m = VoiceManifest.load(media / MANIFEST)
    seg = m.chapters[0].segments[0]
    seg.display = seg.display + "（前の文）"
    m.save(media / MANIFEST)
    assert produce.stale_segments(s, ep, media) == [seg.seg_id]
    # 差し込めなくなった段落（音声のあとで台帳から行が外れたなど）も数え、ほかの違いも見落とさない
    gone = next(x for x in ep.script["chapters"][-1]["segments"] if x["kind"] == "narration")
    gone["text"] += "{{stat:none_such_row}}"
    assert produce.stale_segments(s, ep, media) == [seg.seg_id, gone["seg_id"]]


def test_voice_with_listener_segment_uses_the_cat_voice(env, tmp_path):
    """猫の段がある回：猫の文は猫の speaker、語りは語りの speaker。settings に無ければ止まる。"""
    eid = planned(env, "A", worry_id="W0001")
    r, _ = run(env, eid)
    assert r.state == "script_done"
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    script = json.loads(
        conn.execute("SELECT script_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )
    ch = script["chapters"][0]
    ch["segments"].append(
        {"seg_id": f"{ch['chapter_id']}-l1", "kind": "listener", "slot": "open", "text": "へえ。"}
    )
    with conn:
        conn.execute(
            "UPDATE episodes SET script_json = ? WHERE episode_id = ?",
            (json.dumps(script, ensure_ascii=False), eid),
        )

    def fake(speaker, engine):
        return VoicevoxClient(
            ENDPOINT, speaker, client=httpx.Client(transport=httpx.MockTransport(engine))
        )

    # settings に listener_speaker_id が無ければ、settings の名前を言って止まる
    with pytest.raises(produce.ProduceError, match="listener_speaker_id"):
        produce.step_voice(s, conn, eid, client=fake(3, FakeEngine()), log=lambda _: None)

    path = tmp_path / "s2.toml"
    path.write_text(
        s.path.read_text("utf-8").replace(
            "speaker_id = 3\n", "speaker_id = 3\nlistener_speaker_id = 58\n", 1
        ),
        "utf-8",
    )
    s2 = load_settings(path)
    engine = FakeEngine()
    m = produce.step_voice(
        s2, conn, eid, client=fake(3, engine), listener_client=fake(58, engine), log=lambda _: None
    )
    assert (m.speaker_id, m.listener_speaker_id) == (3, 58)
    assert {q.url.params["speaker"] for q in engine.paths("/audio_query")} == {"3", "58"}
    assert {q.url.params["speaker"] for q in engine.paths("/synthesis")} == {"3", "58"}
    cat = [x for c in m.chapters for x in c.segments if x.kind == "listener"]
    assert len(cat) == 1 and cat[0].visual == {}
    queries = {q.url.params["text"]: q.url.params["speaker"] for q in engine.paths("/audio_query")}
    assert queries["へえ。"] == "58"


def test_voice_stops_before_synthesis_when_the_cat_voice_is_missing(env, tmp_path):
    eid = planned(env, "A", worry_id="W0001")
    run(env, eid)
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    script = json.loads(
        conn.execute("SELECT script_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )
    ch = script["chapters"][0]
    ch["segments"].append(
        {"seg_id": f"{ch['chapter_id']}-l1", "kind": "listener", "slot": "open", "text": "へえ。"}
    )
    with conn:
        conn.execute(
            "UPDATE episodes SET script_json = ? WHERE episode_id = ?",
            (json.dumps(script, ensure_ascii=False), eid),
        )
    path = tmp_path / "s2.toml"
    path.write_text(
        s.path.read_text("utf-8").replace(
            "speaker_id = 3\n", "speaker_id = 3\nlistener_speaker_id = 58\n", 1
        ),
        "utf-8",
    )
    engine = FakeEngine(speakers=(3,))  # 58 が入っていないエンジン

    def fake(speaker):
        return VoicevoxClient(
            ENDPOINT, speaker, client=httpx.Client(transport=httpx.MockTransport(engine))
        )

    with pytest.raises(produce.ProduceError, match=r"\[voicevox\] listener_speaker_id"):
        produce.step_voice(
            load_settings(path),
            conn,
            eid,
            client=fake(3),
            listener_client=fake(58),
            log=lambda _: None,
        )
    assert engine.paths("/audio_query") == []


def test_produce_with_a_cat_from_voice_to_review(env, tmp_path):
    """猫の段が数の段落のあとにある回を、音声 → 画面 → 組み立て → キット → 確認画面まで通す。"""
    eid = planned(env, "A", worry_id="W0001")
    run(env, eid)
    s = _settings_for(env, tmp_path, credit="VOICEVOX:青山龍星")
    conn = connect(s.ssd_root)
    script = json.loads(
        conn.execute("SELECT script_json FROM episodes WHERE episode_id = ?", (eid,)).fetchone()[0]
    )
    ch = script["chapters"][0]
    at = next(
        (i for i, x in enumerate(ch["segments"]) if x["kind"] == "narration"),
        0,
    )
    ch["segments"].insert(
        at + 1,
        {
            "seg_id": f"{ch['chapter_id']}-l1",
            "kind": "listener",
            "slot": "after_stat",
            "text": "へえ。",
        },
    )
    with conn:
        conn.execute(
            "UPDATE episodes SET script_json = ? WHERE episode_id = ?",
            (json.dumps(script, ensure_ascii=False), eid),
        )
    path = tmp_path / "cat.toml"
    path.write_text(
        s.path.read_text("utf-8").replace(
            "speaker_id = 3\n",
            'speaker_id = 3\nlistener_speaker_id = 58\nlistener_credit = "VOICEVOX:猫使ビィ"\n',
            1,
        ),
        "utf-8",
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(
            f'\n[listener]\ncat_dir = "{produce.TEMPLATES.parent / "config" / "assets" / "cat"}"\n'
        )
    sc = load_settings(path)
    engine = FakeEngine()

    def fake(speaker):
        return VoicevoxClient(
            ENDPOINT, speaker, client=httpx.Client(transport=httpx.MockTransport(engine))
        )

    log = lambda _: None  # noqa: E731
    m = produce.step_voice(sc, conn, eid, client=fake(3), listener_client=fake(58), log=log)
    queries = {q.url.params["text"]: q.url.params["speaker"] for q in engine.paths("/audio_query")}
    assert queries["へえ。"] == "58"
    assert {q.url.params["speaker"] for q in engine.paths("/synthesis")} == {"3", "58"}
    cat = next(x for c in m.chapters for x in c.segments if x.kind == "listener")
    shots = produce.step_visuals(sc, conn, eid, log=log)
    media = media_dir(sc.require_hdd(), eid)
    assert any(o["image"] == f"overlays/{cat.seg_id}.png" for x in shots.shots for o in x.overlays)
    assert all(x.overlays for x in shots.shots)  # どの画面にも猫が座っている
    assert not any("猫の絵" in w for w in produce.load_warnings(media))
    out, _ = produce.step_render(sc, conn, eid, log=log)
    assert out.exists()
    produce.step_kit(sc, conn, eid, log=log)
    desc = (media / "kit" / "description.txt").read_text("utf-8")
    assert "音声：VOICEVOX:青山龍星、VOICEVOX:猫使ビィ" in desc
    assert "猫：へえ。" in (media / "kit" / "subtitles.srt").read_text("utf-8")
    page, _ = produce.step_review(sc, conn, eid, holds=[], log=log)
    assert 'class="listener"' in page.read_text("utf-8")


def test_visuals_overlay_listener_segments_without_a_cat_image(env, tmp_path):
    """猫の段がある音声：画面は切り替えず重ね絵をつくり、猫の絵が無い注意を残す（承認は止めない）。"""
    eid = planned(env, "A", worry_id="W0001")
    run(env, eid)
    s = _settings_for(env, tmp_path)
    conn = connect(s.ssd_root)
    engine = FakeEngine()
    client = VoicevoxClient(ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(engine)))
    m = produce.step_voice(s, conn, eid, client=client, log=lambda _: None)
    media = media_dir(s.require_hdd(), eid)
    before = produce.step_visuals(s, conn, eid, log=lambda _: None)
    ch = next(c for c in m.chapters if len(c.segments) >= 2)
    seg = ch.segments[1]
    seg.kind = "listener"
    m.save(media / MANIFEST)
    shots = produce.step_visuals(s, conn, eid, log=lambda _: None)
    assert (media / "overlays" / f"{seg.seg_id}.png").is_file()
    got = [o for x in shots.shots for o in x.overlays]
    assert got and all(o["image"] == f"overlays/{seg.seg_id}.png" for o in got)
    assert not any(x.overlays for x in before.shots)
    assert any("猫の絵がまだありません" in w for w in produce.load_warnings(media))


def test_visuals_without_the_quiet_pose_is_treated_as_no_cat(env, tmp_path):
    """黙っている姿の絵が無いフォルダは、猫の絵が無いのと同じ（話すときだけ現れる猫にしない）。"""
    s = _settings_for(env, tmp_path)
    folder = tmp_path / "cat"
    folder.mkdir()
    (folder / "open.png").write_bytes(b"x")
    s.raw["listener"] = {"cat_dir": str(folder)}
    assert produce.cat_images(s) == {}
    (folder / "idle.png").write_bytes(b"x")
    assert set(produce.cat_images(s)) == {"idle", "open"}
    s.raw["listener"] = {"cat_dir": ""}
    assert produce.cat_images(s) == {}


def _cat_script():
    return {
        "chapters": [
            {
                "segments": [
                    {"kind": "narration", "text": "あ"},
                    {"kind": "listener", "text": "へえ"},
                ]
            }
        ]
    }


def test_listener_credit_joins_voice_credits_only_with_a_cat(env, tmp_path):
    s = _settings_for(env, tmp_path, credit="VOICEVOX:青山龍星")
    s.raw.setdefault("voicevox", {})["listener_credit"] = "VOICEVOX:猫使ビィ"
    line = produce.voice_credit_line(s, _cat_script())
    assert line == "音声：VOICEVOX:青山龍星、VOICEVOX:猫使ビィ"
    no_cat = {"chapters": [{"segments": [{"kind": "narration", "text": "あ"}]}]}
    assert produce.voice_credit_line(s, no_cat) == "音声：VOICEVOX:青山龍星"


def test_listener_credit_blockers(env, tmp_path):
    s = _settings_for(env, tmp_path, credit="VOICEVOX:青山龍星")
    desc = tmp_path / "description.txt"
    desc.write_text("音声：VOICEVOX:青山龍星\n", "utf-8")
    s.raw.setdefault("voicevox", {})["listener_credit"] = ""
    got = produce.listener_credit_blockers(s, _cat_script(), desc, "E1")
    assert any("猫の声のクレジットが空" in x for x in got)
    s.raw["voicevox"]["listener_credit"] = "VOICEVOX:猫使ビィ"
    got = produce.listener_credit_blockers(s, _cat_script(), desc, "E1")
    assert any("説明欄に猫の声のクレジットが無い" in x for x in got)
    desc.write_text("音声：VOICEVOX:青山龍星、VOICEVOX:猫使ビィ\n", "utf-8")
    assert produce.listener_credit_blockers(s, _cat_script(), desc, "E1") == []
    no_cat = {"chapters": [{"segments": [{"kind": "narration", "text": "あ"}]}]}
    assert produce.listener_credit_blockers(s, no_cat, desc, "E1") == []
