"""聞き比べのページ（koten.review.music_page）を、ブラウザでファイルのまま開いて動かす。"""

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from koten.music import LEVELS, songs_mark
from koten.render.music import RATE, save_wav
from koten.review import music_page as mp
from tests.test_music import song


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("Playwright がありません")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                yield b
            finally:
                b.close()
    except Exception as e:  # ブラウザが起動できない環境
        pytest.skip(f"Playwright（Chromium）が使えません：{e}")


@pytest.fixture
def page(browser, tmp_path):
    songs = [song(1, use="はい", level="大きめ"), song(2), song(3, use="いいえ"), song(4)]
    found = [
        mp.Scene("start", "動画の始め", 0.0, 60.4),
        mp.Scene("quote", "引用した言葉を読む所", 90.0, 131.0, (105.0, 117.0)),
    ]
    html = mp.page(
        songs,
        found,
        repo=Path("/Users/x/koten"),
        voice=-20.84,
        per_episode=2,
        made_at=datetime(2026, 12, 30, 9, 5),
        voiced_at=datetime(2026, 12, 17),
        lost=[4],
    )
    (tmp_path / "index.html").write_text(html, "utf-8")
    tone = (np.sin(np.arange(20 * RATE) / 20) * 200).astype("<i2")
    for s in ("start", "quote"):
        for name in [mp.sound_name(s), *(mp.sound_name(s, n, x) for n in (1, 2) for x in LEVELS)]:
            save_wav(tmp_path / name, [np.stack([tone, tone], 1)])
    for name in ("end-now.wav", "end-rest.wav"):
        save_wav(tmp_path / name, [np.stack([tone, tone], 1)])
    pg = browser.new_page()
    pg.goto((tmp_path / "index.html").as_uri())
    yield pg
    pg.close()


def _state(pg) -> tuple[str, float, bool]:
    return tuple(
        pg.evaluate(
            "() => { const a = document.getElementById('audio');"
            " return [a.getAttribute('src'), a.currentTime, a.paused]; }"
        )
    )


def _until(pg, src: str, after: float = 0.0) -> float:
    """src の音が、after 秒を過ぎて流れるまで待つ。"""
    pg.wait_for_function(
        "([src, t]) => { const a = document.getElementById('audio');"
        " return a.getAttribute('src') === src && !a.paused && a.currentTime > t; }",
        arg=[src, after],
        timeout=5000,
    )
    return _state(pg)[1]


def test_switching_keeps_the_place_in_the_narration(page):
    page.click('[data-n="0"]')
    at = _until(page, "start-0.wav", 0.3)
    page.click('[data-n="1"]')  # 初めの大きさは、一覧にある「大きめ」
    at = _until(page, "start-1-2.wav", at)
    page.click('[data-n="2"]')
    page.check('input[name="level"][value="小さめ"]')  # 読み込む前に続けて替えても、続きから
    at = _until(page, "start-2-0.wav", at)
    assert at < 5
    assert page.text_content("#now") == "流す音：2 番「曲2」・小さめ・動画の始め（60 秒）"
    page.click('[data-n="2"]')  # もう一度押すと止まる
    assert _state(page)[2] is True
    page.check('input[name="level"][value="ふつう"]')  # 止めたままなら、流し始めない
    page.wait_for_timeout(100)
    assert _state(page)[0] == "start-2-1.wav" and _state(page)[2] is True
    page.click('[data-n="2"]')
    _until(page, "start-2-1.wav", at)
    page.check('input[name="scene"][value="quote"]')  # 場面を替えたら頭から
    assert _until(page, "quote-2-1.wav") < 1
    page.click('[data-n="end-rest"]')
    assert _until(page, "end-rest.wav") < 1


def test_the_line_has_every_song(page):
    # いまの選びが初めから入っている
    mark = songs_mark([song(1), song(2), song(3), song(4)])
    head = f"cd /Users/x/koten && uv run koten music choose --page {mark}"
    line = lambda: page.text_content("#line")  # noqa: E731
    assert line().startswith(f"{head} --use 1 --drop 2 --drop 3 --drop 4 --level 大きめ && ")
    assert line().endswith(" && echo 終わりました") and "語りの大きさ-20.8LUFS" in line()
    assert "4 曲以上を選ぶと" in page.text_content("#count")
    page.uncheck('[data-use="1"]')
    assert page.is_hidden("#line") and page.is_visible("#not-ready")
    page.check("#none")
    # ファイルが無くて聞けない曲（4 番）も「使わない」にする
    assert line().startswith(f"{head} --drop 1 --drop 2 --drop 3 --drop 4 && ")
    page.check('[data-use="2"]')
    assert not page.is_checked("#none")
    page.click("#copy")
    page.wait_for_selector("#copied", state="visible")
    # コピーした文字を貼ると、枠の中の 1 行と同じ
    page.evaluate(
        "() => { const t = document.createElement('textarea'); document.body.append(t); }"
    )
    page.focus("textarea")
    page.keyboard.press("ControlOrMeta+V")
    assert page.input_value("textarea") == line()
    page.check('input[name="level"][value="小さめ"]')  # 変えたら「コピーしました」は消える
    assert page.is_hidden("#copied") and "--level 小さめ" in line()


def test_a_missing_file_tells_about_the_hdd(page, tmp_path):
    (tmp_path / "start-2-2.wav").unlink()
    page.click('[data-n="2"]')
    page.wait_for_selector("#trouble", state="visible")
    page.click('[data-n="1"]')
    _until(page, "start-1-2.wav", 0.1)
    assert page.is_hidden("#trouble")
