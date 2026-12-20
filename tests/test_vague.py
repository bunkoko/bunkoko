"""指すものがあいまいな言い方（2026-12-20 オーナー）。"""

from __future__ import annotations

import pytest

from koten.vague import vague_phrases


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("数字と研究は、元の資料で確かめたものです。", ["元の資料"]),
        ("グラフは、上の資料の数値をもとに作りました。", ["上の資料"]),
        ("調査や研究は、ある時期・ある人たちを調べた結果です。", ["ある時期", "ある人たち"]),
        ("ある研究によると、眠りが大事だ。", ["ある研究"]),
        ("とある調査では、半分が疲れていた。", ["ある調査"]),
        ("専門家は休むように言う。", ["専門家"]),
        ("一部の人には当てはまらない。", ["一部の人"]),
        ("早く帰るのがいいという説もある。", ["という説もあ"]),
        ("ある年の冬、森さんは転んだ。", ["ある年"]),
    ],
)
def test_vague_phrases_are_found(text, found):
    assert vague_phrases(text) == found


@pytest.mark.parametrize(
    "text",
    [
        "悩みがある人たちは多い。",  # 「有る」
        "会社員である人たちの話だ。",
        "経験のある人々に聞いた。",
        "「▼この動画で使った調査・データ」に名前とリンクを書いた調査から取っています。",
        "これは私の考えだが、早めに帰るのがいいのではないだろうか。",
        "たとえば森さんという会社員がいるとしよう。",
        "ある年齢を過ぎると、と森さんは思った。",
        "",
    ],
)
def test_specific_wording_is_not_flagged(text):
    assert vague_phrases(text) == []
