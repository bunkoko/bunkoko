"""確認画面（koten.review.page）と、承認・差し戻し・人の一言（koten.review.actions）。

Playwright（Chromium）が無ければ、ブラウザで開いて確かめるテストは skip する。
"""

import json
import re

import pytest

from koten.db import connect
from koten.media.model import ReviewBundle
from koten.review.actions import (
    ReviewError,
    approve,
    check_take_state,
    reject,
    set_human_take,
    voice_decided,
)
from koten.review.page import build_review_html, commands

EP = "E20261120-01"


def bundle(tmp_path, **kw):
    media = tmp_path / "hdd" / "media" / EP
    (media / "render").mkdir(parents=True)
    (media / "kit").mkdir(parents=True)
    video = media / "render" / f"{EP}.mp4"
    video.write_bytes(b"")
    thumb = media / "kit" / "thumb_1.png"
    thumb.write_bytes(b"")
    base = {
        "episode_id": EP,
        "title": "同期の昇進を喜べない――古典の一節で考える",
        "state": "rendered",
        "script_lines": ["# ch1 オープニング", "  同期が先に昇進した夜。"],
        "quotes": [
            {
                "seg_id": "ch2-s2",
                "display": "人の己を知らざるを患へず",
                "reading": "人の己を知らざるを患えず",
                "source": "孔子『論語』「学而」",
                "license": "PD_JP",
            },
            {
                "seg_id": "ch3-s1",
                "display": "ゆく河の流れは絶えずして",
                "reading": "ゆく河の流れは絶えずして",
                "source": "鴨長明『方丈記』",
                "license": "PD_JP",
            },
        ],
        "sources": [{"kind": "古典", "text": "孔子『論語』　青空文庫", "license": "PD_JP"}],
        "gates": {
            "G1": {"ok": True, "issues": []},
            "G3": {"ok": False, "issues": ["ch2：根拠の無い主張"], "needs_human": True},
            "G6": {"ok": True, "issues": [], "review_required": True, "reasons": ["NDL 由来"]},
            "G7": {"ok": False, "issues": ["合計 9分30秒 が 10分〜15分 の外"], "total_sec": 570.0},
            "viewing": {"ok": False, "issues": ["冒頭30秒に悩みの言葉が無い"]},
        },
        "video": str(video),
        "thumbnails": [str(thumb)],
        "description": "同期の昇進を喜べない夜に。\n▼目次\n00:00 はじめに",
        "chapters": ["00:00 はじめに", "01:10 論語", "05:00 まとめ"],
        "ad_breaks": [70.4, 300.0],
        "warnings": ["G6：人の確認が要る回です"],
        "blockers": ["G7 不合格：合計 9分30秒 が 10分〜15分 の外"],
        "human_take": {"chapter_id": "ch5", "text": None, "audio_path": None},
    }
    base.update(kw)
    return ReviewBundle(**base)


def out_path(tmp_path):
    return tmp_path / "hdd" / "exports" / EP / "review.html"


# --- 確認画面 -------------------------------------------------------------------


def test_thesis_section_escaped(tmp_path):
    out = build_review_html(
        bundle(tmp_path, thesis=[("問い", "<b>仕事は</b>"), ("答え", "A & B")]),
        out_path(tmp_path),
    )
    html = out.read_text("utf-8")
    assert "この回の筋" in html
    assert "&lt;b&gt;仕事は" in html
    assert "<b>仕事は" not in html
    assert html.index("承認できません") < html.index("この回の筋") < html.index("音声と台本")
    assert html.index("この回の筋") < html.index("台本の全文")


END = "動画の終わり。音楽が少しずつ消える"


@pytest.mark.parametrize(
    ("plays", "quiet", "want"),
    [
        (
            [(1, 0.0, 186.0), (2, 185.0, 400.0)],
            [(95.0, 99.5)],
            ["01:35 ごろ：引用した言葉を読むあいだ、音楽が消える", "03:05 ごろ：2 番の曲に替わる",
             f"06:20 ごろ：{END}"],
        ),
        # 曲が 1 つだけなら、「替わる」と言わない
        (
            [(9, 0.0, 86.0), (9, 85.0, 233.0)],
            [],
            ["01:25 ごろ：9 番の曲が、頭からもう一度流れる", f"03:33 ごろ：{END}"],
        ),
        # 引用した言葉から始まる動画では、まだ流れていない音楽を「消える」と言わない
        (
            [(1, 7.8, 186.7)],
            [(0.0, 7.8)],
            ["00:07 ごろ：引用した言葉を読み終わって、音楽が流れ始める", f"02:46 ごろ：{END}"],
        ),
        # 引用した言葉で終わる動画では、音楽は戻らない
        (
            [(1, 0.0, 200.0)],
            [(180.0, 200.0)],
            ["03:00 ごろ：引用した言葉を読むあいだ、音楽が消える（動画の終わりまで）"],
        ),
    ],
)  # fmt: skip
def test_where_to_listen_for_the_music(tmp_path, plays, quiet, want):
    music = {
        "songs": [
            {"n": n, "title": f"曲{n}", "artist": "作者", "level": "ふつう"}
            for n in sorted({n for n, _, _ in plays})
        ],
        "plays": [{"n": n, "start": a, "end": b} for n, a, b in plays],
        "quiet": [list(x) for x in quiet],
    }
    out = build_review_html(bundle(tmp_path, music=music), out_path(tmp_path))
    part = out.read_text("utf-8").split("音楽を確かめる所：")[1].split("</ul>")[0]
    assert re.findall(r"<li>(.*?)</li>", part) == want


def test_no_thesis_no_section(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    assert "この回の筋" not in html


def test_pinned_comment_section_after_description(tmp_path):
    text = "▼数字と研究のくわしい説明\n調べた人：<b>大学生</b> & 社会人"
    html = build_review_html(bundle(tmp_path, pinned_comment=text), out_path(tmp_path)).read_text(
        "utf-8"
    )
    head = "固定コメント（公開のあとで貼って、いちばん上に固定する）"
    assert html.index("<h2>説明欄") < html.index(head) < html.index("<h2>チャプター")
    assert "&lt;b&gt;大学生&lt;/b&gt; &amp; 社会人" in html and "<b>大学生" not in html
    assert f"{len(text)}字" in html


def test_no_pinned_comment_no_section(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    assert "固定コメント" not in html


def test_page_escapes_every_text(tmp_path):
    evil = '<script>alert("x")</script>&'
    b = bundle(
        tmp_path,
        title=evil,
        script_lines=[evil],
        quotes=[
            {"seg_id": evil, "display": evil, "reading": evil, "source": evil, "license": evil}
        ],
        sources=[{"kind": evil, "text": evil, "license": evil}],
        gates={"G1": {"ok": False, "issues": [evil]}},
        description=evil,
        chapters=[evil],
        warnings=[evil],
        blockers=[evil],
        human_take={"chapter_id": evil, "text": evil, "audio_path": None},
        audio=[
            {
                "title": evil,
                "path": str(tmp_path / "all.wav"),
                "sec": 1.0,
                "lines": [
                    {"chapter": evil, "t0": 0.0},
                    {"t0": 0.0, "t1": 1.0, "text": evil, "reading": evil, "kind": "quote"},
                ],
            }
        ],
    )
    html = build_review_html(b, out_path(tmp_path)).read_text("utf-8")
    # 文はどれも escape する（動くスクリプトは、このページの1つだけ）
    assert "<script>alert" not in html and html.count("<script") == 1
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;&amp;" in html


def test_page_reads_nothing_outside(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    assert "http://" not in html and "https://" not in html
    assert "<link" not in html and "@import" not in html and "<script src" not in html
    assert "Content-Security-Policy" in html and "default-src &#x27;none&#x27;" in html
    # 動くのは、音声と台本を合わせて見せる自分の1つのスクリプトだけ（ハッシュで許す）
    import base64
    import hashlib

    from koten.review.page import SYNC_JS

    assert html.count("<script") == 1 and f"<script>{SYNC_JS}</script>" in html
    digest = base64.b64encode(hashlib.sha256(SYNC_JS.encode()).digest()).decode()
    assert f"script-src &#x27;sha256-{digest}&#x27;" in html


def test_video_and_thumbnails_use_relative_paths(tmp_path):
    out = build_review_html(bundle(tmp_path), out_path(tmp_path))
    html = out.read_text("utf-8")
    assert f'<video controls preload="metadata" src="../../media/{EP}/render/{EP}.mp4">' in html
    assert f'<img src="../../media/{EP}/kit/thumb_1.png"' in html
    assert "<figcaption>thumb_1.png</figcaption>" in html  # どのファイルを選んだか分かるように
    assert str(tmp_path) not in html  # 絶対パスを入れない
    assert (out.parent / f"../../media/{EP}/render/{EP}.mp4").resolve().exists()


def test_relative_paths_with_japanese_and_spaces_are_encoded(tmp_path):
    root = tmp_path / "SDカード" / "古典 悩み"
    b = bundle(tmp_path)
    thumb = root / "media" / EP / "kit" / "サムネ 1.png"
    thumb.parent.mkdir(parents=True)
    thumb.write_bytes(b"")
    b.thumbnails = [str(thumb)]
    b.video = None
    html = build_review_html(b, root / "exports" / EP / "review.html").read_text("utf-8")
    assert f"../../media/{EP}/kit/%E3%82%B5%E3%83%A0%E3%83%8D%201.png" in html
    assert "完成した動画がありません" in html


def test_blockers_are_shown_first_and_loud(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    assert "承認できません（1件）" in html
    assert 'class="box blockers"' in html
    # 動画より前に出す
    assert html.index("承認できません") < html.index("<video")
    assert "G7 不合格：合計 9分30秒 が 10分〜15分 の外" in html
    assert "いまは承認できません" in html
    assert "G6：人の確認が要る回です" in html  # 注意


def test_no_blockers_says_it_can_be_approved(tmp_path):
    html = build_review_html(bundle(tmp_path, blockers=[]), out_path(tmp_path)).read_text("utf-8")
    assert "承認できない理由はありません" in html
    assert 'class="box blockers"' not in html
    assert "いまは承認できません" not in html


@pytest.mark.parametrize("state", ["script_done", "voiced", "error"])
def test_page_does_not_offer_approval_before_rendered(tmp_path, state):
    # 渡された blockers が空でも、動画ができた回でなければ「承認できる」と出さない
    b = bundle(tmp_path, state=state, blockers=[])
    html = build_review_html(b, out_path(tmp_path)).read_text("utf-8")
    assert "承認できない理由はありません" not in html
    assert "承認できません（1件）" in html
    assert f"状態が {state} です" in html
    assert "いまは承認できません" in html


def test_reviewed_page_says_approved(tmp_path):
    b = bundle(tmp_path, state="reviewed", blockers=[])
    html = build_review_html(b, out_path(tmp_path)).read_text("utf-8")
    assert "承認済みです。" in html
    assert 'class="box blockers"' not in html


def test_commands_are_shown_for_copying(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    c = commands(EP)
    assert c["approve"] == f"uv run koten episode approve --episode {EP}"
    assert c["reject_script"].startswith(
        f"uv run koten episode reject --episode {EP} --to script_done"
    )
    assert c["reject_plan"].startswith(f"uv run koten episode reject --episode {EP} --to planned")
    assert set(c) == {"approve", "reject_script", "reject_plan", "take_audio"}
    assert "--audio" in c["take_audio"] and "--text" in c["take_audio"]
    for key in ("approve", "reject_script", "reject_plan", "take_audio"):
        assert f'<code class="cmd">{c[key].replace(chr(34), "&quot;")}</code>' in html


def test_page_shows_gates_quotes_and_kit(tmp_path):
    html = build_review_html(bundle(tmp_path), out_path(tmp_path)).read_text("utf-8")
    assert "G3 忠実さ" in html and "人の確認へ" in html
    assert "G6 要確認ソース" in html and "要確認の理由：NDL 由来" in html
    assert "G7 尺" in html and "合計 09:30" in html
    assert "G2 ライセンス" in html and "記録なし" in html  # 記録の無いゲートも並べる
    assert "視聴の確かめ" in html and "注意あり" in html
    # 旧仮名を直した一節には印を付ける。直していない一節には付けない
    assert html.count("読みを直した</span>") == 1
    assert "人の己を知らざるを患えず" in html
    assert "01:10" in html and "05:00" in html  # 広告位置の候補（章の切れ目）
    assert "00:00 はじめに" in html
    assert "一言の無いまま動画を作りました" in html  # 人の一言（無くても承認できる）


@pytest.mark.parametrize(
    ("take", "want", "none"),
    [
        # 一言は作り手が自分の声で録ったときだけ入る。前の作りの「省く」「文字だけ」は動画に
        # 入れない（2026-12-20 オーナー。一言が無くても動画は作れて、承認もできる）
        ({"chapter_id": "ch5", "skip": True}, "一言の無いまま動画を作りました", True),
        (
            {"chapter_id": "ch5", "text": "私も昇進を逃しました"},
            "文字だけの一言「私も昇進を逃しました」は、動画に入れていません",
            True,
        ),
        (
            {"chapter_id": "ch5", "audio_path": "voice/take.wav", "text": "字幕"},
            "自分の声で入れました",
            False,
        ),
    ],
)
def test_human_take_states(tmp_path, take, want, none):
    html = build_review_html(bundle(tmp_path, human_take=take), out_path(tmp_path)).read_text(
        "utf-8"
    )
    assert want in html
    assert ("一言の無いまま動画を作りました" in html) is none


def test_page_opens_in_browser_and_loads_thumbnail(tmp_path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("Playwright がありません")
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    b = bundle(tmp_path)
    open(b.thumbnails[0], "wb").write(png)
    out = build_review_html(b, out_path(tmp_path))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(out.as_uri())
                width = page.eval_on_selector(".thumbs img", "img => img.naturalWidth")
                heading = page.inner_text("#blockers h2")
            finally:
                browser.close()
    except Exception as e:  # ブラウザが起動できない環境
        pytest.skip(f"Playwright（Chromium）が使えません：{e}")
    assert width == 1  # 相対パスの画像が、外を止める決まりの中でも読める
    assert "承認できません" in heading


# --- 承認・差し戻し・人の一言 ------------------------------------------------------


def db(tmp_path, state="rendered", take=None):
    conn = connect(tmp_path / "ssd")
    script = {
        "episode_id": EP,
        "chapters": [],
        "human_take": take or {"chapter_id": "ch5", "text": None, "audio_path": None},
    }
    conn.execute(
        "INSERT INTO episodes(episode_id, format, worry_ids, state, script_json) "
        "VALUES (?, 'A', '[\"W0001\"]', ?, ?)",
        (EP, state, json.dumps(script, ensure_ascii=False)),
    )
    conn.commit()
    return conn


def row(conn):
    return conn.execute("SELECT * FROM episodes WHERE episode_id = ?", (EP,)).fetchone()


def test_approve_moves_rendered_to_reviewed(tmp_path):
    conn = db(tmp_path)
    approve(conn, EP, note="読みも画面もよい", blockers=[])
    r = row(conn)
    assert r["state"] == "reviewed"
    assert r["reviewer_note"] == "読みも画面もよい"
    assert "承認" in r["state_msg"]


def test_approve_refuses_with_blockers(tmp_path):
    conn = db(tmp_path)
    with pytest.raises(ReviewError, match="照合で保留が 1 件") as e:
        approve(conn, EP, blockers=["今の本との照合で保留が 1 件", "VOICEVOX のクレジットが空"])
    assert "VOICEVOX のクレジットが空" in str(e.value)
    assert row(conn)["state"] == "rendered"


@pytest.mark.parametrize("state", ["script_done", "voiced", "reviewed", "published"])
def test_approve_only_from_rendered(tmp_path, state):
    conn = db(tmp_path, state=state)
    with pytest.raises(ReviewError):
        approve(conn, EP, blockers=[])
    assert row(conn)["state"] == state


def test_approve_refuses_when_state_changed_meanwhile(tmp_path, monkeypatch):
    # 状態を確かめたあとに別の操作で変わっていたら、reviewed で上書きしない
    import koten.review.actions as actions

    conn = db(tmp_path, state="voiced")
    monkeypatch.setattr(actions, "_row", lambda c, e: {"state": "rendered", "script_json": "{}"})
    with pytest.raises(ReviewError, match="途中で変わった"):
        approve(conn, EP, blockers=[])
    assert row(conn)["state"] == "voiced"


def test_approve_unknown_episode(tmp_path):
    conn = connect(tmp_path / "ssd")
    with pytest.raises(ReviewError, match="という回はありません"):
        approve(conn, EP, blockers=[])


@pytest.mark.parametrize("to_state", ["script_done", "planned"])
def test_reject_moves_back_with_note(tmp_path, to_state):
    conn = db(tmp_path, state="reviewed")
    reject(conn, EP, note="ch2 の読みが違う", to_state=to_state)
    r = row(conn)
    assert r["state"] == to_state
    assert r["reviewer_note"] == "ch2 の読みが違う"
    assert "差し戻し" in r["state_msg"] and "ch2 の読みが違う" in r["state_msg"]


def test_reject_needs_note_and_valid_target(tmp_path):
    conn = db(tmp_path)
    with pytest.raises(ReviewError, match="理由"):
        reject(conn, EP, note="  ")
    with pytest.raises(ReviewError, match="戻し先"):
        reject(conn, EP, note="直す", to_state="voiced")
    assert row(conn)["state"] == "rendered"


@pytest.mark.parametrize(
    ("state", "to_state"),
    [("published", "script_done"), ("discarded", "planned"), ("planned", "script_done")],
)
def test_reject_refuses_wrong_states(tmp_path, state, to_state):
    conn = db(tmp_path, state=state)
    with pytest.raises(ReviewError):
        reject(conn, EP, note="直す", to_state=to_state)
    assert row(conn)["state"] == state


def test_reject_error_only_to_planned(tmp_path):
    # 台本の検査で止まった回（error）の台本を、検査を通さずに script_done にしない
    conn = db(tmp_path, state="error")
    with pytest.raises(ReviewError, match="planned に戻す"):
        reject(conn, EP, note="直す", to_state="script_done")
    assert row(conn)["state"] == "error"
    reject(conn, EP, note="G1 で止まった章を直す", to_state="planned")
    assert row(conn)["state"] == "planned"


def test_set_human_take_voice_updates_both_places_and_redoes_voice(tmp_path):
    conn = db(tmp_path, state="rendered")
    take = set_human_take(
        conn, EP, audio_path="voice/human_take.wav", text="  私も昇進を逃した年がありました。 "
    )
    assert take == {
        "chapter_id": "ch5",
        "text": "私も昇進を逃した年がありました。",
        "audio_path": "voice/human_take.wav",
        "skip": False,
    }
    r = row(conn)
    assert json.loads(r["human_take"]) == take
    assert json.loads(r["script_json"])["human_take"] == take
    # 動画には入っていない声なので、音声から作り直す
    assert r["state"] == "script_done"
    assert "作り直す" in r["state_msg"]


def test_set_human_take_same_audio_path_redoes_voice(tmp_path):
    # 同じパスでも録り直したかもしれないので、声を入れたら音声から作り直す
    old = {"chapter_id": "ch5", "text": "字幕", "audio_path": "voice/human_take.wav", "skip": False}
    conn = db(tmp_path, state="rendered", take=old)
    set_human_take(conn, EP, audio_path="voice/human_take.wav", text="字幕")
    assert row(conn)["state"] == "script_done"


def test_set_human_take_keeps_script_done(tmp_path):
    conn = db(tmp_path, state="script_done")
    take = set_human_take(conn, EP, audio_path="voice/human_take.wav", text="字幕の文")
    assert take["audio_path"] == "voice/human_take.wav" and take["text"] == "字幕の文"
    assert row(conn)["state"] == "script_done"


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        # 2026-12-20 オーナー：毎回、自分の声で入れる。文字だけ・省くは使えない
        ({"audio_path": None, "text": "一言"}, "自分の声"),
        ({"audio_path": None, "text": None}, "自分の声"),
        ({"audio_path": "voice/human_take.wav", "text": "  "}, "--text"),
        ({"audio_path": "take.mp3", "text": "一言"}, "wav"),
    ],
)
def test_set_human_take_rejects_bad_input(tmp_path, kw, match):
    conn = db(tmp_path)
    with pytest.raises(ReviewError, match=match):
        set_human_take(conn, EP, **kw)
    assert row(conn)["human_take"] is None


def test_set_human_take_has_no_skip():
    with pytest.raises(TypeError):
        set_human_take(None, EP, skip=True)  # type: ignore[call-arg]


@pytest.mark.parametrize("state", ["planned", "reviewed", "published"])
def test_set_human_take_only_before_approval(tmp_path, state):
    conn = db(tmp_path, state=state)
    with pytest.raises(ReviewError):
        set_human_take(conn, EP, audio_path="voice/human_take.wav", text="一言")
    with pytest.raises(ReviewError):
        check_take_state(conn, EP)
    assert row(conn)["state"] == state


def test_voice_decided_needs_the_owners_voice():
    assert voice_decided({"audio_path": "voice/human_take.wav", "text": "字幕"})
    assert not voice_decided({"text": "文字だけ"})
    assert not voice_decided({"skip": True})
    assert not voice_decided({"audio_path": "voice/human_take.wav", "skip": True})
    assert not voice_decided({})


def test_take_after_script_rewrite_uses_the_saved_slot(tmp_path):
    """koten script の作り直しで台本の一言が空になっても、列に残した一言の枠に声を入れる。"""
    conn = db(tmp_path, state="rendered")
    with conn:
        conn.execute(
            "UPDATE episodes SET human_take = ? WHERE episode_id = ?",
            (json.dumps({"chapter_id": "ch5", "text": "前の一言", "audio_path": None}), EP),
        )
    take = set_human_take(conn, EP, audio_path="voice/human_take.wav", text="今の一言")
    assert take["chapter_id"] == "ch5"
    assert row(conn)["state"] == "script_done"


def test_listener_lines_get_their_own_class(tmp_path):
    b = bundle(
        tmp_path,
        script_lines=["# ch1", "  同期が先に昇進した夜。", "  猫：へえ。"],
        audio=[
            {
                "title": "all",
                "path": str(tmp_path / "all.wav"),
                "sec": 2.0,
                "lines": [
                    {"t0": 0.0, "t1": 1.0, "text": "語り。", "reading": "", "kind": "narration"},
                    {"t0": 1.0, "t1": 2.0, "text": "へえ。", "reading": "", "kind": "listener"},
                ],
            }
        ],
    )
    html = build_review_html(b, out_path(tmp_path)).read_text("utf-8")
    assert html.count('class="listener"') >= 2
    assert '<p data-t0="1.000" class="listener">' in html and "猫：へえ。</p>" in html
    assert '<span class="listener">  猫：へえ。</span>' in html
    plain = bundle(tmp_path / "plain", script_lines=["  語り。"])
    assert (
        'class="listener"'
        not in build_review_html(plain, out_path(tmp_path / "plain"))
        .read_text("utf-8")
        .split("</style>")[1]
    )
