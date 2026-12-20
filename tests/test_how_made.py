"""説明欄とチャンネルの概要に書く「作り方」の決まった文（2026-12-20 オーナー 質問4）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from koten.publish_kit.how_made import (
    OWNER,
    HowMade,
    HowMadeError,
    how_made_blocker,
    load_how_made,
)
from koten.vague import pointing_phrases, vague_phrases

CONFIG = Path(__file__).resolve().parents[1] / "config"


def _write(tmp_path: Path, body: str) -> Path:
    (tmp_path / "how_made.yaml").write_text(body, encoding="utf-8")
    return tmp_path


def test_repo_text_names_every_source_and_has_no_photo_line():
    h = load_how_made(CONFIG)
    assert h is not None
    for lines in (h.lines, h.about_lines):
        text = "\n".join(lines)
        # 2026-12-20 オーナー「写真は作り手が自分で撮ったものかはまだ決めないでほしい」
        assert "写真" not in text
        # 数字と研究の出どころは、説明欄の見出しの名前で書く（「元の資料」と書かない）
        assert "「▼この動画で使った調査・データ」" in text
        assert "元の資料" not in text and vague_phrases(text) == []
        # 前後や置き場所で指さない（「すぐ下の」「同じ」・こそあど言葉。2026-12-20 オーナー）
        assert pointing_phrases(text, allow_self=True) == []
        assert "同じ「" not in text
        for word in ("確かめ", "VOICEVOX", "助言するものではありません"):
            assert word in text
        # 2026-12-20 オーナー「不要です」：台本の下書きの行は書かない
        assert "台本" not in text
    # 「音声：」の行は、置き場所でなく行の書き出しで指す
    assert any("説明欄の「音声：」で始まる行" in x for x in h.lines)
    assert any("各動画の説明欄" in x for x in h.about_lines)
    # 一言の行は、一言を入れた回だけ（2026-12-20 オーナー「最後の一言をない場合でも動画が
    # 作成できるように」）。章は目次と同じ題で指す。概要は、一言の行がどこにあるかを書く
    assert "自分の声で録った" not in "\n".join(h.lines)
    assert "{chapter}" in h.take_line and "自分の声で録った" in h.take_line
    assert any("「▼この動画の作り方」" in x and "一言" in x for x in h.about_lines)


def test_take_line_goes_in_only_with_a_take_before_the_last_line():
    h = HowMade(
        heading="▼作り方",
        about_heading="作り方",
        lines=("一つ目です。", "最後です。"),
        take_line="「{chapter}」の章の最後の一言は、作り手の声です。",
    )
    assert h.description_lines() == ["▼作り方", "・一つ目です。", "・最後です。"]
    assert h.description_lines("  ") == h.description_lines()
    assert h.description_lines("夜の台所で") == [
        "▼作り方",
        "・一つ目です。",
        "・「夜の台所で」の章の最後の一言は、作り手の声です。",
        "・最後です。",
    ]
    # 一言の行も確かめの対象
    other = HowMade(h.heading, h.about_heading, h.lines, take_line="「{chapter}」の章は違う文。")
    assert other.sha != h.sha


def test_description_and_about_text():
    h = HowMade(heading="▼作り方", about_heading="作り方", lines=("一つ目です。", "二つ目です。"))
    assert h.description_lines() == ["▼作り方", "・一つ目です。", "・二つ目です。"]
    assert h.about_text() == "作り方\n・一つ目です。\n・二つ目です。"
    # 概要の行があれば、概要はそちら（説明欄はそのまま）
    both = HowMade(h.heading, h.about_heading, h.lines, about_lines=("概要の行です。",))
    assert both.about_text() == "作り方\n・概要の行です。"
    assert both.description_lines() == h.description_lines()


def test_sha_covers_about_lines():
    h = HowMade(heading="▼作り方", about_heading="作り方", lines=("一つ目です。",))
    a = HowMade(h.heading, h.about_heading, h.lines, about_lines=("概要の行です。",))
    b = HowMade(h.heading, h.about_heading, h.lines, about_lines=("変えた概要です。",))
    assert len({h.sha, a.sha, b.sha}) == 3
    # 概要の行を変えたら、確かめ直し
    stale = HowMade(h.heading, h.about_heading, h.lines, OWNER, "", a.sha, b.about_lines)
    assert not stale.checked


def test_checked_only_by_owner_with_the_same_text():
    h = HowMade(heading="▼作り方", about_heading="作り方", lines=("一つ目です。",))
    assert not h.checked
    ok = HowMade(h.heading, h.about_heading, h.lines, checked_by=OWNER, checked_sha=h.sha)
    assert ok.checked and how_made_blocker(ok) is None
    # 任せた確かめでは入らない（オーナーが確かめた決まった文）
    other = HowMade(h.heading, h.about_heading, h.lines, checked_by="Claude", checked_sha=h.sha)
    assert not other.checked
    # 文を変えたら確かめ直し
    changed = HowMade(h.heading, h.about_heading, ("変えた文です。",), OWNER, "", h.sha)
    assert not changed.checked
    assert "確かめていません" in how_made_blocker(changed)


def test_blocker_when_file_is_missing(tmp_path):
    assert load_how_made(tmp_path) is None
    assert "ありません" in how_made_blocker(None)


def test_load_reads_checked_fields(tmp_path):
    h = load_how_made(CONFIG)
    body = (
        f"heading: {h.heading}\nabout_heading: {h.about_heading}\nlines:\n"
        + "".join(f"  - {x}\n" for x in h.lines)
        + "about_lines:\n"
        + "".join(f"  - {x}\n" for x in h.about_lines)
        + f"take_line: {h.take_line}\n"
        + f"checked_by: {OWNER}\nchecked_at: '2026-12-20'\nchecked_sha: '{h.sha}'\n"
    )
    got = load_how_made(_write(tmp_path, body))
    assert got.checked and got.checked_at == "2026-12-20"
    assert got.about_lines == h.about_lines and got.take_line == h.take_line


@pytest.mark.parametrize(
    "body",
    [
        "heading: 見出し\nabout_heading: 概要\n",  # 行が無い
        "heading: 見出し\nabout_heading: 概要\nlines: []\n",
        "about_heading: 概要\nlines: [一行]\n",  # 見出しが無い
        "heading: 見出し\nabout_heading: 概要\nlines: ['{{stat_value:x}}です。']\n",
        "heading: 見出し\nabout_heading: 概要\nlines: ['" + "あ" * 121 + "']\n",
        # 2026-12-20 オーナー：指すものがあいまいな言い方は書かない
        "heading: 見出し\nabout_heading: 概要\nlines: [数字は、元の資料で確かめました。]\n",
        "heading: 見出し\nabout_heading: 概要\nlines: [一行]\n"
        "about_lines: [ある調査の数字です。]\n",
        "heading: 見出し\nabout_heading: 概要\nlines: [一行]\nabout_lines: []\n",
        # 前後や置き場所で指す言い方は書かない（2026-12-20 オーナー）
        "heading: 見出し\nabout_heading: 概要\nlines: [名前は、すぐ下の行に書いています。]\n",
        "heading: 見出し\nabout_heading: 概要\nlines: [その調査の数字です。]\n",
        # 一言の行は、章の題の入る所がちょうど 1 つ
        "heading: 見出し\nabout_heading: 概要\nlines: [一行]\ntake_line: 一言は作り手の声です。\n",
        "heading: 見出し\nabout_heading: 概要\nlines: [一行]\n"
        "take_line: 「{chapter}」と「{chapter}」の一言です。\n",
        "- 一行\n",  # 形が違う
        "heading: [\n",  # 読めない
    ],
)
def test_bad_file_is_an_error(tmp_path, body):
    with pytest.raises(HowMadeError):
        load_how_made(_write(tmp_path, body))


def test_cli_prints_description_about_and_sha(settings_file):
    from typer.testing import CliRunner

    from koten.cli import app

    res = CliRunner().invoke(app, ["how-made", "--settings", str(settings_file)])
    assert res.exit_code == 0, res.output
    h = load_how_made(CONFIG)
    assert h.heading in res.output and h.about_heading in res.output
    assert h.sha in res.output
    assert "まだオーナーが確かめていない" in res.output or "オーナーが確かめた" in res.output
