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

CONFIG = Path(__file__).resolve().parents[1] / "config"


def _write(tmp_path: Path, body: str) -> Path:
    (tmp_path / "how_made.yaml").write_text(body, encoding="utf-8")
    return tmp_path


def test_repo_text_has_only_the_four_items():
    h = load_how_made(CONFIG)
    assert h is not None
    assert len(h.lines) == 4
    text = "\n".join(h.lines)
    for word in ("写真", "確かめた", "音声合成", "助言ではありません"):
        assert word in text
    # 2026-12-20 オーナー「不要です」：台本の下書きの行は書かない
    assert "台本" not in text and "AI" not in text
    # 人の一言はオーナーの声なので、語りが全部合成とは書かない
    assert "一言だけは、作り手の声" in text


def test_description_and_about_text():
    h = HowMade(heading="▼作り方", about_heading="作り方", lines=("一つ目です。", "二つ目です。"))
    assert h.description_lines() == ["▼作り方", "・一つ目です。", "・二つ目です。"]
    assert h.about_text() == "作り方\n・一つ目です。\n・二つ目です。"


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
        + f"checked_by: {OWNER}\nchecked_at: '2026-12-20'\nchecked_sha: '{h.sha}'\n"
    )
    got = load_how_made(_write(tmp_path, body))
    assert got.checked and got.checked_at == "2026-12-20"


@pytest.mark.parametrize(
    "body",
    [
        "heading: 見出し\nabout_heading: 概要\n",  # 行が無い
        "heading: 見出し\nabout_heading: 概要\nlines: []\n",
        "about_heading: 概要\nlines: [一行]\n",  # 見出しが無い
        "heading: 見出し\nabout_heading: 概要\nlines: ['{{stat_value:x}}です。']\n",
        "heading: 見出し\nabout_heading: 概要\nlines: ['" + "あ" * 81 + "']\n",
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
