"""あらすじ・人物の状況のコードの確かめ（判定役の前。どれかに当たれば書き直させる。設計 §7.2-4）。

- 空・長さ・文の数（LIMITS）／です・ますの文末／「」『』（語りの文としてそのまま読む。§8.2）
- 記号や注／本文に無い数字／今の本（S4）の書名／本文に無い人名（R6。2026-12-10 オーナー「はい」）
- 作中の一人称の「私」（動画の語り手の「私」と紛れる。2026-12-12）
- 死因の言葉・除外カテゴリの言葉（「安全：」で始まる問題）
- 本文の言い回しに近すぎる：同じ並びが 12 字以上続く（渡した本文のどこと比べても）か、文の
  4 字の並びの 35% 以上が、その文が根拠にしたチャンクの本文にある（文ごと。本文のまるごとと
  比べると、長い作品では自分の言葉の要約でも並びの多くがどこかにあるため）
- 根拠のチャンク：文ごとにあるか・渡した本文の番号か・1 つの区切りの中か（判定役が区切りの
  本文をまるごと見て 1 文を照らせるように）
- 声で聞くだけで分かるための決まり（listening_issues。2026-12-30。小説のあらすじと、古典でない
  作品の人物の状況だけ）：1 文の字数・名前の数・あらすじが話の前の半分のことだけか

どれも、下書きを作るときの確かめ。台帳の読み込み（ledger.py）では見ないので、前の決まりで書いた
行も、そのまま使える。

本文と比べるときは、区切りの［c番号］の印を除いたチャンクの本文と比べる（印の数字を本文の数に
数えない）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from koten.check.compare import CLOSE_RUN, CLOSE_SHARE, GRAM, wording
from koten.facts.model import DEATH_CAUSE
from koten.plan.targets import POLITE_END
from koten.script.gates import split_sentences
from koten.story.ledger import LIMITS, SAFETY
from koten.story.material import StoryMaterial
from koten.textnorm import normalize_for_match
from koten.worries.master import keyword_block

QUOTES = re.compile(r"[「」『』]")
NOT_IN_TEXT = re.compile(r"\{\{|\}\}|※|（注|\(注|AI|ＡＩ")
DIGITS = re.compile(r"[0-9]+")
# 声で聞くだけで分かるための決まり（2026-12-30）
SENTENCE_CHARS = 50  # 1 文の字数の上（「。」も数える）
NAMES_MAX = 2  # 文に出す名前（人と、名前のある動物）の数の上
SHORT_WORK = 10  # 渡したチャンクがこれより少ない短い作品では、話の後ろ半分かどうかを見ない
# 作中の一人称の「私」。あとに助詞・「自身」「たち」などが続く形だけ（「私立」「私的」「私語」は
# 当たらない）。「公私」は前の字で除く。長い続きを先に並べる
FIRST_PERSON = re.compile(
    r"(?<!公)(?:わたくし|わたし|私)"
    r"(?:から|より|まで|自身|たち|ども|は|が|を|に|の|も|と|へ|や|で|だ|か|、)"
)


def body_text(material: StoryMaterial) -> str:
    """区切りの［c番号］の印を除いた、渡したチャンクの本文。"""
    return "".join(b.text for w in material.windows for b in w.blocks)


def story_issues(
    text: str,
    kind: str,
    material: StoryMaterial,
    *,
    support: Sequence[Sequence[int]],
    s4_titles: Sequence[str],
    names: Sequence[str],
    categories: Mapping[str, list[str]],
) -> list[str]:
    text = text.strip()
    if not text:
        return [] if kind == "scene" and material.canon else ["文が空"]
    low, high, chars = LIMITS[kind]
    out: list[str] = []
    if len(text) > chars:
        out.append(f"長すぎる（{len(text)}字。{chars}字まで）")
    sentences = split_sentences(text)
    if not low <= len(sentences) <= high:
        out.append(f"文の数が{len(sentences)}（{low}〜{high}文にする）")
    if any(POLITE_END.search(s.rstrip("。．. ？?！!")) for s in sentences):
        out.append("です・ますで終わる文がある（である調で書く）")
    if QUOTES.search(text):
        out.append("「」『』を使わない（語りの文としてそのまま読む）")
    if marks := list(dict.fromkeys(NOT_IN_TEXT.findall(text))):
        out.append(f"記号や注を書かない（{'・'.join(marks)}）")
    if FIRST_PERSON.search(text):
        out.append(
            "作中の一人称の「私」を書かない（動画の語り手の私と紛れる。"
            "「語り手の男」「手紙の書き手」のように、どんな人かで呼ぶ）"
        )
    body = body_text(material)
    known = normalize_for_match(body)
    for d in dict.fromkeys(DIGITS.findall(normalize_for_match(text))):
        if d not in known:
            out.append(f"数「{d}」が本文に無い")
    for title in s4_titles:
        if title and title in text:
            out.append(f"今の本の書名「{title}」を書かない（R8）")
    for name in dict.fromkeys(names):
        if name and name in text and name not in body:
            out.append(f"人名「{name}」が本文に無い（作者や実在の人の話は事実の台帳で話す。R6）")
    if m := DEATH_CAUSE.search(text):
        out.append(f"{SAFETY}死因・亡くなり方の言葉（{m.group(0)}）")
    if hit := keyword_block(text, dict(categories)):
        out.append(f"{SAFETY}除外カテゴリ「{hit[0]}」の言葉（{hit[1]}）")
    run, _ = wording(text, body)
    if run >= CLOSE_RUN:
        out.append(f"本文の言い回しに近すぎる（{run}字が同じ並び）")
    out += _share_issues(sentences, support, material)
    return out


def _share_issues(
    sentences: Sequence[str], support: Sequence[Sequence[int]], material: StoryMaterial
) -> list[str]:
    """文ごとに、その文が根拠にしたチャンクの本文と、4 字の並びの重なりを数える。

    根拠の数が文の数と合わない・根拠が空・渡していない番号だけの文は数えない（根拠の問題として
    support_issues が書き直させる）。
    """
    if len(support) != len(sentences):
        return []
    blocks = {b.n: b.text for w in material.windows for b in w.blocks}
    out: list[str] = []
    for i, (sentence, nums) in enumerate(zip(sentences, support, strict=True), start=1):
        cited = "".join(blocks[n] for n in dict.fromkeys(nums) if n in blocks)
        if not cited:
            continue
        _, share = wording(sentence, cited)
        if share >= CLOSE_SHARE:
            out.append(
                f"文 {i} が根拠の本文の言い回しに近すぎる（{GRAM}字の並びの{share:.0%}が同じ）"
            )
    return out


def listens(kind: str, material: StoryMaterial) -> bool:
    """声で聞くための決まりを当てる行か。どんな本か（about）と古典の決まりは、前のまま。"""
    return kind != "about" and not material.canon


def listening_issues(
    text: str,
    kind: str,
    material: StoryMaterial,
    *,
    support: Sequence[Sequence[int]],
    names: Sequence[str] | None,
) -> list[str]:
    """声で聞くだけで分かるための決まり。names は下書き役が答えた、文で使った名前の一覧（無ければ
    None）。一覧に書き落とした名前は、コードでは分からない（判定役が「書き方の決まり」で見る）。"""
    if not listens(kind, material):
        return []
    out = [
        f"文 {i} が長い（{len(s)}字。1 文は {SENTENCE_CHARS} 字まで。文を分ける）"
        for i, s in enumerate(split_sentences(text), start=1)
        if len(s) > SENTENCE_CHARS
    ]
    if names is None:
        out.append("names（文で使った名前の一覧）が無い")
    else:
        used = list(dict.fromkeys(names))
        out += [
            f"names の「{n}」が文に無い（文で使った名前を、文に書いたとおりに並べる）"
            for n in used
            if n not in text
        ]
        if len(used) > NAMES_MAX:
            out.append(
                f"名前が {len(used)} つ（{'・'.join(used)}）。名前は {NAMES_MAX} つまで"
                "（ほかは「今の妻」「母」のように、関係や仕事で呼ぶ）"
            )
    if kind == "synopsis":
        out += _back_half_issues(support, material)
    return out


def _back_half_issues(support: Sequence[Sequence[int]], material: StoryMaterial) -> list[str]:
    """あらすじの根拠が、話の後ろ半分のチャンクにあるか。

    あらすじのすぐあとに、話の途中の一つの場面を読む。あらすじが先の出来事まで言うと、
    出来事の順番が逆になる。
    """
    given = sorted(n for w in material.windows for n in w.numbers)
    if len(given) < SHORT_WORK:
        return []
    back = given[(len(given) + 1) // 2 :]
    out = []
    for i, nums in enumerate(support, start=1):
        if late := [n for n in dict.fromkeys(nums) if n in back]:
            out.append(
                f"文 {i} の根拠{''.join(f'［c{n}］' for n in late)}は話の後ろ半分"
                f"（［c{back[0]}］から）。あらすじは話の始まりの状況だけにする"
            )
    return out


def support_issues(
    support: list[list[int]], n_sentences: int, material: StoryMaterial
) -> list[str]:
    if len(support) != n_sentences:
        return [f"文の数と根拠の数が合わない（文 {n_sentences}・根拠 {len(support)}）"]
    given = {n for w in material.windows for n in w.numbers}
    out: list[str] = []
    for i, nums in enumerate(support, start=1):
        if not nums:
            out.append(f"文 {i} に根拠のチャンクが無い")
            continue
        for x in dict.fromkeys(nums):
            if x not in given:
                out.append(f"文 {i} の根拠［c{x}］は渡した本文に無い（作品の終わりは渡していない）")
        spans = {k for k, w in enumerate(material.windows) if w.numbers & set(nums)}
        if len(spans) > 1:
            out.append(
                f"文 {i} の根拠が 2 つの区切りにまたがる"
                "（1 つの区切りの中の出来事ごとに文を分ける）"
            )
    return out
