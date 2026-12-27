"""チャンネルの概要に一度だけ書く「作り方」の決まった文（config/how_made.yaml）。

2026-12-20 オーナー 質問1「はい」：動画ごとの説明欄からは外し、チャンネルの概要にだけ書く。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from koten.publish_kit.how_made import OWNER, HowMade, HowMadeError, load_how_made
from koten.vague import pointing_phrases, vague_phrases

CONFIG = Path(__file__).resolve().parents[1] / "config"

# 2026-12-22 オーナー「AIに頼んでいますと明示することには違和感がある」を受けて直した 5 行を、
# 2026-12-23 にチャンネル名「黒猫の夜学」に合わせ、yomiyasu で推敲した（オーナー「1.はい。…」）
ASKED = (
    "「黒猫の夜学」は暮らしの悩みや気になることを、公開されている調査やデータの数字と、昔の人が"
    "書いた文章をもとに考えるチャンネルです。",
    "数字と研究の出典は、各動画の説明欄にある「▼この動画で使った調査・データ」に書いています。",
    "研究で分かっていることと語り手の考えは、分けて話しています。",
    "語りには音声合成ソフトの VOICEVOX を使っています。声のキャラクターの名前は、各動画の説明欄の"
    "「音声：」で始まる行に書いています。",
    "このチャンネルの動画は、医療・お金・法律・政治について助言するものではありません。",
)


def _write(tmp_path: Path, body: str) -> Path:
    (tmp_path / "how_made.yaml").write_text(body, encoding="utf-8")
    return tmp_path


def test_repo_text_is_the_lines_shown_to_the_owner():
    h = load_how_made(CONFIG)
    assert h is not None
    assert h.about_lines == ASKED
    text = h.about_text()
    assert text == "\n".join(ASKED)
    assert vague_phrases(text) == []
    assert pointing_phrases(text, allow_self=True) == []
    # 2026-12-20 オーナー「写真は…まだ決めないでほしい」「台本の下書きの行は不要」
    assert "写真" not in text and "台本" not in text
    # 2026-12-22 オーナー：AI に頼んだことは書かない。代わりに「作り手が確かめた」とも書かない
    # （Claude だけが確かめた数字もあるので、うそになる）
    assert "AI" not in text and "Claude" not in text and "確かめ" not in text
    # オーナーが貼る前に確かめる文。Claude は確かめた印を書かない
    assert h.checked_by != OWNER or h.checked_sha == h.sha


def test_about_text_and_sha():
    h = HowMade(about_lines=("一つ目です。", "二つ目です。"))
    assert h.about_text() == "一つ目です。\n二つ目です。"
    other = HowMade(about_lines=("一つ目です。", "変えた文です。"))
    assert h.sha != other.sha and len(h.sha) == 16


def test_checked_only_by_owner_with_the_same_text():
    h = HowMade(about_lines=("一つ目です。",))
    assert not h.checked
    assert HowMade(h.about_lines, checked_by=OWNER, checked_sha=h.sha).checked
    # 任せた確かめでは入らない（オーナーが貼る文）
    assert not HowMade(h.about_lines, checked_by="Claude", checked_sha=h.sha).checked
    # 文を変えたら確かめ直し
    assert not HowMade(("変えた文です。",), checked_by=OWNER, checked_sha=h.sha).checked


def test_missing_file_is_none(tmp_path):
    assert load_how_made(tmp_path) is None


def test_load_reads_checked_fields(tmp_path):
    h = load_how_made(CONFIG)
    body = (
        "about_lines:\n"
        + "".join(f"  - {x}\n" for x in h.about_lines)
        + f"checked_by: {OWNER}\nchecked_at: '2026-12-21'\nchecked_sha: '{h.sha}'\n"
    )
    got = load_how_made(_write(tmp_path, body))
    assert got.checked and got.checked_at == "2026-12-21"
    assert got.about_lines == h.about_lines


@pytest.mark.parametrize(
    "body",
    [
        "checked_by: ''\n",  # 行が無い
        "about_lines: []\n",
        "about_lines: ['{{stat_value:x}}です。']\n",
        "about_lines: ['" + "あ" * 121 + "']\n",
        # 2026-12-20 オーナー：指すものがあいまいな言い方は書かない
        "about_lines: [数字は、元の資料で確かめました。]\n",
        "about_lines: [ある調査の数字です。]\n",
        # 前後や置き場所で指す言い方は書かない（2026-12-20 オーナー）
        "about_lines: [名前は、すぐ下の行に書いています。]\n",
        "about_lines: [その調査の数字です。]\n",
        # 説明欄の節はやめた（2026-12-20 オーナー 質問1）。前の形の鍵が残っていたら止める
        "heading: ▼この動画の作り方\nabout_lines: [一行です。]\n",
        "lines: [一行です。]\nabout_lines: [一行です。]\n",
        "take_line: 「{chapter}」の一言です。\nabout_lines: [一行です。]\n",
        "- 一行\n",  # 形が違う
        "about_lines: [\n",  # 読めない
    ],
)
def test_bad_file_is_an_error(tmp_path, body):
    with pytest.raises(HowMadeError):
        load_how_made(_write(tmp_path, body))


def test_cli_prints_about_and_sha(settings_file):
    from typer.testing import CliRunner

    from koten.cli import app

    res = CliRunner().invoke(app, ["how-made", "--settings", str(settings_file)])
    assert res.exit_code == 0, res.output
    h = load_how_made(CONFIG)
    assert "チャンネルの概要" in res.output and h.about_lines[0] in res.output
    assert h.sha in res.output
    assert "説明欄（毎回" not in res.output
