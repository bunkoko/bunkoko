"""数・割合・人数の言い方を見つける正規表現（台本の G1 と、的の一覧の確かめが同じものを使う）。

統計の数は語りに直接書かず、{{stat:ID}} で差し込む（D-035）。台本の検査（script/gates.py）と
的の一覧の読み込み（plan/targets.py）が import する。どちらも、もう一方を import しない。
"""

from __future__ import annotations

import re

NUM = "0-9０-９"
KANJI_DIGIT = "〇一二三四五六七八九"
KANJI_NUM = KANJI_DIGIT + "十百千"
# 割合・倍・「○人に1人」・「半数」・人数（語りに直接書かない。統計は {{stat:ID}} で差し込む）
NUMBER_CLAIM = re.compile(
    rf"[{NUM}]+(?:[.．][{NUM}]+)?\s*(?:%|％|パーセント|ポイント|割|倍)"
    rf"|(?!百\s*(?:%|％|パーセント))[{KANJI_NUM}]+\s*(?:%|％|パーセント|ポイント)"
    rf"|(?<![{KANJI_NUM}人])[一二三四五六七八九十]+(?:割|倍)(?!り)"
    rf"|[{NUM}{KANJI_NUM}]+\s*人\s*(?:に|中)\s*[{NUM}{KANJI_NUM}]+\s*人"
    rf"|[{NUM}{KANJI_NUM}]+\s*人\s*のうち\s*[{NUM}{KANJI_NUM}]+\s*人"
    rf"|[{NUM}{KANJI_NUM}]+\s*分の\s*[{NUM}{KANJI_NUM}]+"
    rf"|(?:[{NUM}]+|[{KANJI_NUM}]+)\s*[万千]\s*人"
    rf"|[{NUM}]{{3,}}\s*人(?:が|も|以上|近く|を超)|(?:数|何)[十百]?[千万]\s*人"
    r"|何割|数割|倍以上|数倍|過半数|半数|大半|大多数|大部分|約半分|半分(?:の人|以上|近く)"
    r"|ほぼ全員|ほとんど全員"
)
