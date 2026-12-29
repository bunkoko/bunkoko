"""段3-3：形式 S の回を音声・画面・動画・説明欄・確認画面まで作る。

VOICEVOX は偽物、写真は ffmpeg で作った色の画像。ffmpeg と Playwright（Chromium）が無ければ飛ばす。
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import Settings, load_settings
from koten.db import connect
from koten.media import produce
from koten.media.model import media_dir
from koten.media.prepare import s_chapter_ranges
from koten.media.s_screens import s_card_specs
from koten.media.thumbs import thumb_specs
from koten.voice.voicevox import VoicevoxClient
from tests.test_drawn import drawing
from tests.test_pictures import loop_svg, once_svg, still_svg
from tests.test_placeholders_s import (  # noqa: F401
    SERIES_SAY,
    _targets_by_tier,
    planned,
    s_env,
)
from tests.test_script_s import run
from tests.test_voice_synth import ENDPOINT, FakeEngine


def _playwright_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:
        return False


needs_render = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or not _playwright_ok(),
    reason="ffmpeg か Playwright（Chromium）が無い",
)


@dataclass
class SProduce:
    s: Settings
    eid: str
    conn: Any

    def client(self) -> VoicevoxClient:
        engine = FakeEngine()
        return VoicevoxClient(
            ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(engine))
        )

    def cli(self, *args: str):
        return CliRunner().invoke(app, [*args, "--settings", str(self.s.path)])

    def episode(self):
        return produce.load_episode(self.conn, self.s.ssd_root, self.eid, self.s.config_dir)

    def media(self) -> Path:
        return media_dir(self.s.require_hdd(), self.eid)


def _write_settings(env: Settings, tmp_path: Path) -> Settings:
    photos = tmp_path / "photos"
    photos.mkdir(parents=True)
    for i, color in enumerate(("navy", "olive", "maroon") if shutil.which("ffmpeg") else ()):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s=640x480",
             "-frames:v", "1", str(photos / f"p{i}.jpg")],
            check=True,
        )  # fmt: skip
    text = env.path.read_text("utf-8").replace(
        "[paths]\n", f'[paths]\nphotos_dir = "{photos}"\n', 1
    )
    text = text.replace(
        '[voicevox]\nendpoint = "http://127.0.0.1:9"\n',
        f'[voicevox]\nendpoint = "{ENDPOINT}"\nspeaker_id = 3\ncredit = ""\n',
    )
    text += '\n[video]\nwidth = 320\nheight = 180\nfps = 10\nbitrate = "200k"\n'
    text += "\n[episode]\nmin_sec = 1\nmax_sec = 10000\nchars_per_min = 300\n"
    env.path.write_text(text, "utf-8")  # 写しの config の settings.toml（config_dir はそのまま）
    return load_settings(env.path)


@pytest.fixture
def s_produce(s_env, tmp_path):  # noqa: F811
    """台本（script_done）まで済んだ形式 S の回と、偽の VOICEVOX を使う settings。"""
    eid = planned(s_env)
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    s = _write_settings(s_env, tmp_path)
    return SProduce(s, eid, connect(s.ssd_root))


def _drop_short(s: Settings, short_id: str) -> None:
    path = s.config_dir / "short_lines.csv"
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols, rows = reader.fieldnames, list(reader)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(r for r in rows if r["short_id"] != short_id)


def test_voice_resolves_s_marks(s_produce):
    m = produce.step_voice(
        s_produce.s, s_produce.conn, s_produce.eid, client=s_produce.client(), log=lambda _: None
    )
    shown = [seg.display for ch in m.chapters for seg in ch.segments]
    assert shown and all("{{" not in x for x in shown)
    assert any(SERIES_SAY["s_long"] in x for x in shown)


def test_short_line_removed_after_script_blocks(s_produce):
    _drop_short(s_produce.s, "series:s_long")
    res = s_produce.cli("produce", "--episode", s_produce.eid, "--to", "voice")
    assert res.exit_code == 1, res.output
    assert "短い言い方" in res.output and "short todo" in res.output
    assert "Traceback" not in res.output


def test_broken_ledger_is_a_message(s_produce):
    (s_produce.s.config_dir / "coping_targets.yaml").write_text("{ここは: [読めない", "utf-8")
    res = s_produce.cli("produce", "--episode", s_produce.eid, "--to", "voice")
    assert res.exit_code == 1, res.output
    assert "coping_targets.yaml を読めません" in res.output
    assert "Traceback" not in res.output


def test_blockers_list_missing_short_line(s_produce):
    p = s_produce
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=lambda _: None)
    _drop_short(p.s, "series:s_long")
    blockers, _ = produce.blockers_for(p.s, p.episode(), holds=[], media=p.media())
    assert any("short todo" in b for b in blockers), blockers


def test_s_chapter_ranges():
    assert s_chapter_ranges({"chapters": [{"chapter_id": "ch0", "target_sec": 100}]}, 0.3) == {
        "ch0": (70.0, 130.0)
    }
    assert s_chapter_ranges({"chapters": [{"chapter_id": "ch0", "target_sec": [60, 90]}]}, 0.3) == {
        "ch0": (60.0, 90.0)
    }


def test_visuals_report_stops_on_broken_ledger(s_produce):
    (s_produce.s.config_dir / "coping_targets.yaml").write_text("{ここは: [読めない", "utf-8")
    res = s_produce.cli("episode", "visuals")
    assert res.exit_code == 1, res.output
    assert "台帳を読めない" in res.output and "Traceback" not in res.output


@needs_render
def test_s_g7_chapter_lengths_are_notes(s_produce):
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    _, issues = produce.step_render(p.s, p.conn, p.eid, log=log)
    v = json.loads(
        p.conn.execute(
            "SELECT verification_json FROM episodes WHERE episode_id = ?", (p.eid,)
        ).fetchone()[0]
    )
    # 台本の段落は短いので章は目安から外れる。それは注で、G7 は全体の長さ（1〜10000 秒）だけで決まる
    assert issues == [] and v["G7"]["ok"] is True
    assert v["G7"]["notes"] and all("章" in x for x in v["G7"]["notes"])
    _, warnings = produce.blockers_for(p.s, p.episode(), holds=[], media=p.media())
    assert any(x.startswith("章の長さ：") for x in warnings)


def test_old_kana_quote_read_modern(s_env, tmp_path):  # noqa: F811
    """旧仮名の物語の一節：画面は原文のまま、読み上げは今の仮名（read_as は台本のときに決まる）。"""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from koten.index.build import cache_path

    path = cache_path(s_env.ssd_root)
    rows = pq.read_table(path).to_pylist()
    for r in rows:  # 台本を書く前に、候補を旧仮名にする
        r["kana_type"] = "新字旧仮名"
        r["quote_text"] = r["quote_text"] + "思ふ。"
    pq.write_table(pa.Table.from_pylist(rows), path)

    eid = planned(s_env)
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    s = _write_settings(s_env, tmp_path)
    sp = SProduce(s, eid, connect(s.ssd_root))
    script = sp.episode().script
    quotes = [x for ch in script["chapters"] for x in ch["segments"] if x["kind"] == "quote"]
    assert quotes and all(x["read_as"] == "modern" for x in quotes)

    m = produce.step_voice(s, sp.conn, eid, client=sp.client(), log=lambda _: None)
    seg = next(x for ch in m.chapters for x in ch.segments if x.kind == "quote")
    assert seg.display.endswith("思ふ。") and seg.reading.endswith("思う。")


@needs_render
def test_visuals_draw_s_screens(s_produce):
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    shots = produce.step_visuals(p.s, p.conn, p.eid, log=log)
    media = p.media()
    script = p.episode().script
    items: dict[str, list[dict]] = {}
    for ch in script["chapters"]:
        for i in ch.get("screen") or []:
            items.setdefault(i["seg_id"], []).append(i)

    def seg_where(pred):
        return next(sid for sid, its in items.items() if pred(its))

    two_stats = seg_where(lambda its: sum(i["kind"] == "stat" for i in its) == 2)
    finding = seg_where(lambda its: any(i["kind"] == "finding" for i in its))
    one_stat = seg_where(
        lambda its: (
            sum(i["kind"] == "stat" for i in its) == 1
            and all(i["kind"] in ("stat", "source") for i in its)
        )
    )
    bare = next(
        s["seg_id"]
        for ch in script["chapters"]
        for s in ch["segments"]
        if s["kind"] != "transition" and s["seg_id"] not in items
    )
    by_image = {s.image: s for s in shots.shots}
    for sid in (two_stats, finding, one_stat):
        rel = f"cards/{sid}.png"
        assert (media / rel).is_file(), sid
        assert by_image[rel].motion == "still", sid
    assert by_image[f"cards/{one_stat}.png"].kind in ("chart", "line_chart")
    assert f"cards/{bare}.png" not in by_image  # 項目の無い段落は場面の絵


class PickLLM:
    """区切りごとに、一覧の絵を順に答える偽の AI。"""

    name = "pick"

    def __init__(self):
        self.calls = 0

    def complete(self, system, user, schema=None):
        self.calls += 1
        ids = re.findall(r"^- (\w+)：", user, re.M)
        n = len(re.findall(r"^\d+\. （", user, re.M))
        return json.dumps({"scenes": [{"n": i + 1, "id": ids[i % len(ids)]} for i in range(n)]})


def test_scenes_brief_writes_the_list_for_chatgpt(s_produce, tmp_path, monkeypatch):
    """2026-12-28 オーナー「基本的に画面はchatgptに作ってもらう」"""
    from tests.test_screen_brief import DrawLLM

    p, llm = s_produce, DrawLLM()
    monkeypatch.setattr(produce, "make_llm", lambda conf, model=None: llm)
    with p.s.path.open("a", encoding="utf-8") as f:
        f.write('\n[llm.scenes]\nprovider = "claude_cli"\n')
    out = tmp_path / "screens"
    res = p.cli("scenes", "brief", "--episode", "latest", "--out", str(out))
    assert res.exit_code == 0, res.output
    page = (out / f"{p.eid}.md").read_text("utf-8")
    assert (
        "{{" not in page and "場面：机の前に座る人" in page and "（まだ書いていない）" not in page
    )
    specs = s_card_specs(p.episode().script, p.episode().resolver)
    for spec in specs:  # どの画面の文字も、台本と DB のまま入っている
        for x in spec.lines:
            assert f"・{x['text']}" in page
    # サムネイルの指示文も、回の的から書く
    thumb, thesis = out / f"{p.eid}-thumb.md", p.episode().data.plan["thesis"]
    text = thumb.read_text("utf-8")
    assert (thesis.get("work") or thesis)["target"] in text and thesis["answer"] in text
    thumb.unlink()
    assert p.cli("scenes", "brief", "--out", str(out)).exit_code == 2  # 前の一覧を消さない
    assert thumb.is_file()  # 指示文だけは、一覧があっても書く
    assert p.cli("scenes", "brief", "--out", str(out), "--force").exit_code == 0


@needs_render
def test_visuals_place_scene_pictures_not_photos(s_produce):
    """2026-12-27 オーナー「私の写真ではなくAIに作らせたい」：語りの画面は確かめた絵だけ。"""
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    ledger = p.s.config_dir / "narration_scenes.csv"
    rows = ledger.read_text("utf-8").splitlines()
    ledger.write_text(
        "\n".join([rows[0], *(",".join(r.split(",")[:5]) + ",,," for r in rows[1:])]) + "\n",
        "utf-8",
    )
    llm = PickLLM()
    # オーナーが確かめた絵が無ければ、AI を呼ばず、色だけの画面と注意
    shots = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    assert llm.calls == 0 and shots.photos_used == []
    assert {x.image for x in shots.shots if x.kind == "scene"} == {"cards/plain.png"}
    assert any("場面の絵" in w for w in produce.load_warnings(p.media()))

    assert p.cli("scenes", "accept", "--all").exit_code == 0
    shots = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    scenes = [x for x in shots.shots if x.kind == "scene"]
    assert scenes and all(x.image.startswith("scenes/") and x.motion == "still" for x in scenes)
    assert all((p.media() / x.image).is_file() for x in scenes)
    shown = [x.image for x in scenes]
    assert len(shown) == len(set(shown))  # 同じ絵は 1 本の動画で 1 か所だけ
    assert shots.photos_used == [] and not any(x.kind == "photo" for x in shots.shots)
    calls = llm.calls
    assert calls
    again = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    assert llm.calls == calls and again == shots  # 語りが同じなら選び直さない
    # AI の設定が無ければ、どの語りにも合う絵で作り、注意に出す
    (p.media() / "scenes.json").unlink()
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    assert any("AI の選んだ絵を使えなかった" in w for w in produce.load_warnings(p.media()))


@needs_render
def test_visuals_use_the_pictures_drawn_for_this_script(s_produce):
    """2026-12-28 オーナー「台本ごとに毎回描き直す想定です。」：回のために描いた絵を先に使う。"""
    from koten.visuals.pictures import load_pictures

    p = s_produce
    log = lambda _: None  # noqa: E731
    res = p.cli("scenes", "todo", "--episode", "latest")
    assert res.exit_code == 0, res.output
    found = load_pictures(p.s.config_dir, p.eid)
    assert found and found.persona and all(x.text and "{{" not in x.text for x in found.pictures)
    draw = (still_svg, once_svg, loop_svg)  # 動かない絵・1 回だけ動く絵・くり返す絵
    for x in found.pictures:
        found.svg(x).write_text(draw[x.n % 3](), "utf-8")

    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    llm = PickLLM()
    shots = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    assert not [x for x in shots.shots if x.motion == "play"]  # オーナーが確かめるまでは使わない
    assert any("オーナーがまだ確かめていない" in w for w in produce.load_warnings(p.media()))

    assert p.cli("scenes", "accept", "--episode", p.eid, "--all").exit_code == 0
    llm.calls = 0
    shots = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    scenes = [x for x in shots.shots if x.kind == "scene"]
    assert llm.calls == 0 and len(scenes) == len(found.pictures) == len({x.image for x in scenes})
    assert [Path(x.image).name[:2] for x in scenes] == [x.name for x in found.pictures]
    assert [x.motion for x in scenes] == [
        "still" if x.n % 3 == 0 else "play" for x in found.pictures
    ]
    assert not any("語りの画面" in w for w in produce.load_warnings(p.media()))
    out, issues = produce.step_render(p.s, p.conn, p.eid, log=log)
    assert issues == [] and out.is_file()

    # 絵が 1 枚だけ使えなくなったら、その所だけ、いつも使う絵で埋めて、注意に出す
    found.svg(found.pictures[0]).write_text(still_svg("#123456"), "utf-8")
    shots = produce.step_visuals(p.s, p.conn, p.eid, llm=llm, log=log)
    names = [Path(x.image).name[:2] for x in shots.shots if x.kind == "scene"]
    assert "01" not in names and names[-1] == found.pictures[-1].name
    assert any("1 枚は使えません" in w for w in produce.load_warnings(p.media()))


@needs_render
def test_kit_has_details(s_produce):
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    text = (p.media() / "kit" / "description.txt").read_text("utf-8")
    assert "▼数字と研究のくわしい説明" in text
    assert any(x.startswith("限界：") for x in text.splitlines())
    # サムネイル：数字・悩みの言葉・回の問い × 明るい地と黒地。文は企画の的と台帳のまま
    thumbs = json.loads((p.media() / "kit" / "thumbs.json").read_text("utf-8"))
    assert thumbs == [f"kit/thumb_{n}.png" for n in range(1, 7)]
    ep = p.episode()
    specs = thumb_specs(ep.script, ep.data.plan, ep.resolver, p.s.config_dir, [])
    thesis = ep.data.plan["thesis"]
    main = thesis.get("work") or thesis
    assert (specs[2].text, specs[4].text) == (main["target"], main["question_first"])
    number = specs[0]
    assert number.label in {x.say_ja for x in ep.resolver.short.values()}
    assert number.text and number.year.endswith("年") and number.source

    # ChatGPT の絵を置くと、その絵の上に、同じ文字で 3 枚（2026-12-29 オーナー）
    source = drawing(p.media() / "保存した絵.png", art=(940, 50, 1340, 740))
    res = p.cli("scenes", "put", str(source), "--thumb", "--episode", "latest")
    assert res.exit_code == 0 and f"screens/{p.eid}/thumb_1.png" in res.output, res.output
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    thumbs = json.loads((p.media() / "kit" / "thumbs.json").read_text("utf-8"))
    assert thumbs == [f"kit/thumb_{n}.png" for n in range(1, 4)]
    assert not (p.media() / "kit" / "thumb_4.png").exists()


@needs_render
def test_review_page_shows_s_layers(s_produce):
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    produce.step_render(p.s, p.conn, p.eid, log=log)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    out, _ = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    html = out.read_text("utf-8")
    assert "この回の筋" in html
    assert "画面：" in html
    assert "説明欄：" in html
    assert "{{" not in html


@needs_render
def test_review_page_without_thesis_has_no_section(s_produce, monkeypatch):
    """has_thesis が偽の企画（的の無い回）でも、確認画面は止まらず、筋の節だけ出さない。"""
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    produce.step_render(p.s, p.conn, p.eid, log=log)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    monkeypatch.setattr("koten.story.thesis.has_thesis", lambda plan: False)
    out, _ = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert "この回の筋" not in out.read_text("utf-8")


@needs_render
def test_s_over_limit_moves_details_to_pinned_comment(s_produce, monkeypatch):
    """説明欄に収まらない回は、くわしい説明を固定コメント用の文に分ける。承認は止めず、
    確認画面に固定コメントの文と、貼って固定する注意を出す（2026-12-17 オーナー「1.はい」）。"""
    from koten.publish_kit.kit import PINNED_FILE, PINNED_LINE

    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    produce.step_render(p.s, p.conn, p.eid, log=log)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    full = (p.media() / "kit" / "description.txt").read_text("utf-8")
    assert "▼数字と研究のくわしい説明" in full
    monkeypatch.setattr("koten.publish_kit.kit.DESCRIPTION_MAX", len(full) - 1)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    text = (p.media() / "kit" / "description.txt").read_text("utf-8")
    assert PINNED_LINE in text and "▼数字と研究のくわしい説明" not in text
    pinned = (p.media() / PINNED_FILE).read_text("utf-8")
    assert pinned.startswith("▼数字と研究のくわしい説明\n")
    assert any(x.startswith("限界：") for x in pinned.splitlines())
    out, blockers = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert not [b for b in blockers if "YouTube の上限" in b or "固定コメント" in b]
    html = out.read_text("utf-8")
    assert "固定コメント（公開のあとで貼って、いちばん上に固定する）" in html
    assert "kit/pinned_comment.txt" in html  # 注意（kit の段の警告）
    # 固定コメント用の文が消えたら、説明欄の1行だけが残るので承認を止める
    (p.media() / PINNED_FILE).unlink()
    _, blockers = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert [b for b in blockers if "固定コメント用の文が無い" in b]
    # 収まる実行のあとは、固定コメントの節も注意も消える
    monkeypatch.setattr("koten.publish_kit.kit.DESCRIPTION_MAX", 100000)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    out, blockers = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert not [b for b in blockers if "固定コメント" in b]
    html = out.read_text("utf-8")
    assert "固定コメント（公開のあとで" not in html and "kit/pinned_comment.txt" not in html


@needs_render
def test_s_over_limit_description_blocks_approval_but_builds_review(s_produce, monkeypatch):
    p = s_produce
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    produce.step_visuals(p.s, p.conn, p.eid, log=log)
    produce.step_render(p.s, p.conn, p.eid, log=log)
    monkeypatch.setattr("koten.publish_kit.kit.DESCRIPTION_MAX", 100)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    assert (p.media() / "kit" / "description.txt").is_file()
    out, blockers = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    over = [b for b in blockers if "YouTube の上限 100 字を超えて" in b]
    assert over and "固定コメント用の文に分けても" in over[0] and "調査・データ" in over[0]
    assert "YouTube の上限 100 字" in out.read_text("utf-8")
    # 収まる実行のあとは消える
    monkeypatch.setattr("koten.publish_kit.kit.DESCRIPTION_MAX", 100000)
    produce.step_kit(p.s, p.conn, p.eid, log=log)
    _, blockers = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert not [b for b in blockers if "YouTube の上限" in b]
