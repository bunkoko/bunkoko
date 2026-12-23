"""自社株買いの「残り」J14（docs/buyback.md。事前登録の案 2026-12-01。通し番号は、計算した順に付ける）。

決議の開示と、毎月の取得状況の開示の本文から「会社がこれから買う残りの金額」を数える。
点数 ＝ 残りの金額 ÷ 取得期間の残りの営業日数 ÷ 直近 20 営業日の 1 日の売買代金の平均（会社が毎日、ふだんの売買の何割を買う見込みか）。
毎月の最後の営業日（13:00 までの開示）に、買い付けの途中で点数のある会社の上位 20% を選び、その日の引けで入れ替えて、次の月の最後の営業日まで持つ。
本文の「調子」ではなく「数字」を使う。設定はすべて決め打ち。結果を見て変えない・作り直さない。1 回だけ（MARKER・RESULT）。
数字の読み取り方だけは、値動きを見る前（点検の数を見た後）なら直してよい（docs/buyback.md 2.1）。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .. import stocks_short as H
from ..stats import expected_max_z
from ..wide import core as W
from ..wide.base import MIN_MONTHS
from . import evaluator as E
from .preearn import SHORT, judge, months_of

KEY = "J14"
NAME = "J14 自社株買いの残りが、ふだんの売買に対して大きい会社の上位 20% を、月に 1 回入れ替えて持つ"
DECIDED, STATUS = "自己株式の取得（決定）", "自己株式の取得状況・終了"      # 題名の分類（evaluator.keyword_of）
START = "2017-01-01"                 # 本文は 2016-10 から。状態を作る助走に 3 か月
TEXT_FROM = "2016-10-01"             # 本文を取ってあるのは、この日からの開示（scripts/agents.py の HISTORY_FROM と同じ。docs/agents.md 10.1）。開示の一覧は 2009-10 からある。
#                                      点検の「読めた数・つじつま・年ごとの表・例」は、この日からの開示だけで数える（それより前は、本文がもともと無い。本文が無ければ、状態にも効かない。
#                                      もし本文のあるものが混じっていたら、状態に効くので、点検が ⚠ で知らせる）
TOP, MIN_NAMES = E.IR_TOP, E.IR_MIN  # 上位 20%・点数のある会社が 5 社以上の月だけ
MIN_LEFT = 20                        # 取得期間の残りが、これより少ない営業日の会社は、途中とみなさない（残りを買い切らないことが多く、割り算の値も暴れる）
ADV_DAYS, ADV_MIN = 20, 10           # 直近 20 営業日の売買代金の平均（10 日以上そろうとき）
COST, COST_LOW = E.COST, 0.0002
PLACEBO, FLIPS, SEED = 300, 10_000, 20261202
TRIALS = 110                         # 参考の列だけが使う数: 今までの 105 ＋ 流れの強さの 1 つ（docs/trend_vol.md）＋ 決算の検証の 3 つ ＋ この 1 つ
THRESHOLD = expected_max_z(TRIALS)   # 参考の列の全期間の線 2.564
READ_MIN = 0.8                       # 点検: 数字を読めた開示がこの割合に届かなければ ⚠
ADV_MISSING = 0.2                    # 点検: 売買代金が無くて点数を作れない会社が、この割合を超えたら ⚠
ODD_MAX = 0.05                       # 点検: つじつまの合わない開示（その月の分 > 累計・累計 > 枠）が、この割合を超えたら ⚠
WILD_MAX = 0.02                      # 点検: ありえない値（点数が 1 を超える・残りが 1 年を超える）が、点数のある会社のこの割合を超えたら ⚠
YEAR = 260                           # 1 年の営業日（取得期間は、法律で 1 年まで）
SLACK = 1.01                         # つじつまを見るときの、端数のゆとり
SHOWN = 10                           # 点検: 読めなかった開示を、決議・取得状況・ほか、それぞれ、いくつまで見せるか（期間の始めから終わりまで、散らばるように）
_ENGLISH = re.compile(r"英語|英文|English", re.IGNORECASE)   # 題名: 英語の版（日本語の開示と同じ中身。読み取りは日本語だけ）
_WHY = ("本文が無い", "英語の版", "枠を読めない", "期間を読めない", "枠も期間も読めない", "買った分も累計も読めない", "枠と期間も、買った分も読めない")   # 読めなかった理由（内わけを、この順に見せる）
EXCERPT = 160                        # 読めなかった開示の本文を、何字まで見せるか（画面だけ。文書に書き写さない）
LEAD = 30                            # 読めなかった開示の例: 手がかりの字の、何字前から見せるか
AGE = 30                             # 点検（見張り）: 枠ができてから、この営業日を過ぎても、買った分が 0 のままなら数える（毎月の取得状況が 1 回は出ているはずの長さ）
SOON = 30                            # 点検（見張り）: 本文の言い方だけで「終わり」と読んだ後、この営業日のうちに、同じ期間の枠で買った分の開示が続いたら数える
NEAR = (0.5, 3.0)                    # 点検（見張り）: 枠の金額 ÷ 枠の株数（会社が見込む 1 株の値段）が、その日の値段のこの倍の外なら数える
WILD = (0.1, 10.0)                   # 点検（見張り）: 同じ倍率が、この外なら、別にも数える（桁や単位の読み違いでなければ、まず出ない大きさ）
SMALL_SHARES, SMALL_YEN = 1_000, 1_000_000   # 点検（見張り）: 枠が、これより小さければ数える（単位や桁の読み違いの見張り）
BRIEF = 300                          # 点検（見張り）: 本文が、この字数より短い（画像だけの PDF など）
HEAVY = 5                            # 点検（見張り）: 読めなかった開示が、同じ会社にこの数以上あれば「かたまっている」と数える
ODD_SHOWN = 5                        # 点検（見張り）: 読み違いの疑いのある開示を、疑いの種類ごとに、いくつまで見せるか（画面だけ。金額 ÷ 株数の外れは、向きごとに）
CAPS_SHOWN = 4                       # 点検（見張り）: 違う「上限」の金額が 2 つ以上ある開示の例で、「上限」の字を、始めのいくつまで見せるか（画面だけ）
SPOT = 70                            # 点検（見張り）: 読み違いの疑いの例で、数字を読んだ場所（見出しの頭）から、何字後ろまで見せるか（前は LEAD 字。画面だけ）
PAST, FAR = 31, 366                  # 点検（見張り）: 読んだ期間の終わりが、開示の日より、この日数を超えて前（終わりの開示を除く）・この日数を超えて先（取得期間は、法律で 1 年まで）なら数える
EARLY = "2017-12-31"                 # 点検（見張り）: 持つ会社の少ない、始めの 1 年（この日までの月を、別にも数える）
MARKER = Path("data") / "agents" / "J14_DONE.json"   # 1 回だけの印（リポジトリの根から）
RESULT: dict = {}                    # 1 回計算して docs/buyback.md に書いたら、ここにも書く（{"date":…, "verdict": …, "trials": …}）。
#                                      書いてあれば、印のファイルが無い別の機械でも動かさない
GO: str | None = None                # 指令役の合図（docs/buyback.md 7 章）: Mac の点検の数と内わけを見て「点検を見た。計算に進んでよい」と書いた日付（"YYYY-MM-DD"）。
#                                      None ＝ まだ（動かしても、計算しない。点検はできる。Mac では書かない）。数字の読み取り方を直せるのは、値動きを見る前だけなので、計算の前に指令役が数を見る


def waiting() -> str | None:
    """計算に進めない理由（指令役の合図が、まだ道具に書かれていない）。進めるなら None。点検（--check・--fetch）は、いつでもできる。"""
    if isinstance(GO, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", GO):
        try:
            date.fromisoformat(GO)                                 # 暦にある日付だけ（"2026-13-45" は、通さない）
            return None
        except ValueError:
            pass
    return ("指令役の「点検を見た。計算に進んでよい」が、まだ道具に書かれていない（docs/buyback.md 7 章）。計算しない。"
            "Mac では道具を書き換えない・待つ。今できるのは点検だけ: ./cfd agents buyback --check")

# --------------------------------------------------------------------------- 本文 → 数字
_UNIT = {"兆": 1e12, "億": 1e8, "千万": 1e7, "百万": 1e6, "万": 1e4, "千": 1e3, None: 1.0, "": 1.0}
_NUM = r"([0-9][0-9,\.]*)"
_AMOUNT = _NUM + r"(兆|億|千万|百万|万|千)?(?:" + _NUM + r"(億|千万|百万|万|千))?円"
_COUNT = _NUM + r"(百万|万|千)?株"
_YEN_LABEL = r"(?:(?:取得|買付)(?:価額|価格|金額)の?総額|取得総額|買付総額)"
_SHARE_LABEL = r"((?:取得|買付)(?:し得る|しうる|する|予定|した)?株式の?(?:総数|数)|買付予定数)"
_PLANNED = ("し得る", "しうる", "する株式", "予定")   # これから買う数（枠）を言うラベル
_YEN = re.compile(_YEN_LABEL + r"([^0-9]{0,20})" + _AMOUNT)
_SHARE = re.compile(_SHARE_LABEL + r"([^0-9]{0,20})" + _COUNT)
_DATE = re.compile(r"(?:(\d{4})年|(令和|平成)(元|\d{1,2})年)?(\d{1,2})月(\d{1,2})日|(\d{4})/(\d{1,2})/(\d{1,2})")
_PERIOD, _WINDOW = r"(?:取得|買付)(?:する|の|し得る|け)?(?:等の)?期間", 60    # 「取得期間」の後ろ、この字数の中にある 2 つの日付を、始まりと終わりと読む
_DECIDED = re.compile(r"決定|係る事項")   # 題名: 新しい決議を知らせる開示
_FINISH = re.compile(r"取得を終了|取得は終了|取得が終了|買付けを終了|買付を終了|終了いたしました|終了致しました|終了しました|をもって終了|をもちまして終了")
_NEAR, _BACK = 12, 150               # 金額の後ろ 12 字の中の「上限」・前 150 字の中の「累計」を見る
# ここから下の言い方は、点検の「数だけの見張り」だけが使う（数字の読み取り・状態・点数には使わない。docs/buyback.md 5 章）
_DAY = re.compile(r"(?:取得|買付け?|買い付け)(?:予定)?日")       # 1 日で終わる買い付けの書き方（取得日・買付日）
_IDLE = re.compile(r"該当事項|該当なし|ありません|ございません|おりません")   # その月は買っていない、の言い方
_BOUGHT = re.compile(r"取得した|買付け|買い付け")
_WORDS = re.compile(r"総額|総数|上限")
_TITLES = (("公開買付け", r"公開買付"), ("立会外・ToSTNeT", r"立会外|ToSTNeT"), ("消却", r"消却"), ("変更", r"変更"))   # 読めなかった開示の題名（上から順に、最初に当てはまったもの）
_NONE = "どれでもない"
_ALIEN = re.compile(r"応募|子会社|親会社|関係会社|関連会社")          # 題名: ほかの会社の自社株買いの知らせかもしれない（ほかの会社の公開買付けへの応募・子会社の自社株買い）
FEW = 100                                                          # 点検（見張り）: 買った株数が、これより少ない（見出しの番号などを、株数と読んだかもしれない）
DAYS_SHORT = 5                                                     # 点検（見張り）: 途中の枠を置き替えた新しい期間が、開示の日から、この日数のうちに終わる（その日だけの買い付けの知らせ）
_CLUES = ("本文が短い", "「期間」の字が無く、取得日・買付日がある", "「期間」の字が無い", "「期間」の見出しはあるが、日付を 2 つ読めない", "「期間」の見出しの書き方が違う",
          "「該当事項」「ありません」などの字がある", "「取得した」「買付け」の字がある", "手がかりが無い", "枠だけ読めた（期間が無い）",
          "「総額」「総数」「上限」の字がある", "「総額」「総数」「上限」の字が無い")   # 読めなかった理由の手がかり（この順に見せる）
_WEDGE = re.compile("(?:" + _YEN_LABEL + "|" + _SHARE_LABEL + r")[^0-9]{0,40}?[0-9]{1,2}[ \t\r\n]+[0-9][0-9,\.]*(?:兆|億|千万|百万|万|千)?(?:円|株)")   # 見出しと数字の間に、空白をはさんで 1〜2 桁の数字（注の番号など）。空白を取ると、数字につながる
_NEAT = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?")      # 形の整った数字（3 桁ごとの区切りか、区切りなし。小数は区切りなしだけ）。そうでない数字を読んだら、数える（注の番号などが、つながったかもしれない）
_HINT = {"期間を読めない": r"期間|取得日|買付日|予定日", "枠を読めない": r"総額|総数|上限|株式数|株数", "買った分も累計も読めない": r"取得した|買付け|買い付け|該当|累計|総数|総額"}
_ANY = r"総額|総数|上限|株式数|株数|期間|取得日|買付日"     # 読めなかった開示の例: 読めなかった数字のありそうな所の手がかり


def tidy(text: str | None) -> str:
    """全角半角をそろえて、空白と改行を取る。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def _number(digits: str | None) -> float | None:
    try:
        return float(digits.replace(",", "")) if digits else None
    except ValueError:
        return None


def _yen(a: str, unit: str | None, b: str | None, unit2: str | None) -> float | None:
    first = _number(a)
    if first is None:
        return None
    second = _number(b)
    return first * _UNIT[unit] + (second * _UNIT[unit2] if second is not None else 0.0)


def yen(text: str | None) -> float | None:
    """「3,000,000,000円」「30億円」「3,000百万円」「30億5,000万円」→ 円。読めなければ None。"""
    m = re.search(_AMOUNT, tidy(text))
    return _yen(*m.groups()) if m else None


def shares(text: str | None) -> float | None:
    """「1,000,000株」「100万株」→ 株数。読めなければ None。"""
    m = re.search(_COUNT, tidy(text))
    if not m:
        return None
    value = _number(m.group(1))
    return value * _UNIT[m.group(2)] if value is not None else None


def _dates(text: str) -> list[date]:
    """文字列の中の日付を、出てくる順に。年の無い日付（「～7月31日」）は、前の日付の年で読む（月が戻っていれば次の年）。"""
    out: list[date] = []
    for m in _DATE.finditer(text):
        y, era, n, mo, d, y2, mo2, d2 = m.groups()
        try:
            if y2:
                out.append(date(int(y2), int(mo2), int(d2)))
            elif y or era:
                year = int(y) if y else {"令和": 2018, "平成": 1988}[era] + (1 if n == "元" else int(n))
                out.append(date(year, int(mo), int(d)))
            elif out:
                prev = out[-1]
                out.append(date(prev.year + (1 if int(mo) < prev.month else 0), int(mo), int(d)))
        except ValueError:
            continue
    return out


@dataclass
class Facts:
    """1 つの開示から読めた数字（読めなければ None）。"""
    cap_yen: float | None = None      # 枠: 上限の金額
    cap_shares: float | None = None   # 枠: 上限の株数
    end: date | None = None           # 取得期間の終わり（いくつかあれば、いちばん遅い日 ＝ 決議の期間）
    got_yen: float | None = None      # その開示の分（その月に買った金額）
    got_shares: float | None = None
    cum_yen: float | None = None      # 決議の日からの累計
    cum_shares: float | None = None
    finished: bool = False            # 会社が、買い付けの終わりを書いた
    amended: bool = False             # 枠の変更の開示（題名に「変更」）
    decided: bool = False             # 決議を知らせる開示（題名に「決定」「係る事項」）
    # ここから下の 3 つは、点検の見張りと例だけが使う控え。読んだ数字ではないので、同じ読みかどうか（==）には入れない
    caps: tuple = field(default=(), compare=False)          # 「上限」と読んだ金額を、出てきた順に全部（枠は cap_yen ＝ 最後のもの）
    ragged: int = field(default=0, compare=False)           # 読んだ数字のうち、形の整っていないものの数（「1345,678,900」「3.」など）
    at: dict = field(default_factory=dict, compare=False)   # 読んだ数字と期間の、読んだ場所（空白を取った本文の中の、見出しの頭の位置）

    @property
    def has_cap(self) -> bool:
        return self.cap_yen is not None or self.cap_shares is not None

    @property
    def has_got(self) -> bool:
        return any(v is not None for v in (self.got_yen, self.got_shares, self.cum_yen, self.cum_shares))


def read(title: str | None, text: str | None) -> Facts:
    """題名と本文から、枠・期間・その月の分・累計・終わりを読む。決まった書き方だけを読み、読めないものは None のまま。"""
    head = unicodedata.normalize("NFKC", str(title or ""))
    f = Facts(amended="変更" in head, finished="取得終了" in head or "買付終了" in head, decided=bool(_DECIDED.search(head)))
    s = tidy(text)
    if not s:
        return f
    f.finished = f.finished or bool(_FINISH.search(s))
    for m in _YEN.finditer(s):
        value = _yen(*m.groups()[1:])
        if value is None:
            continue
        f.ragged += sum(1 for digits in (m.group(2), m.group(4)) if digits and not _NEAT.fullmatch(digits))
        if "上限" in m.group(1) or "上限" in s[m.end():m.end() + _NEAR]:
            f.cap_yen = value                                      # いくつもあれば最後（変更の開示では、変更の後）
            f.caps += (value,)
            f.at["cap_yen"] = m.start()
        elif "累計" in s[max(0, m.start() - _BACK):m.start()]:
            f.cum_yen = value
            f.at["cum_yen"] = m.start()
        elif f.got_yen is None:
            f.got_yen = value
            f.at["got_yen"] = m.start()
    for m in _SHARE.finditer(s):
        number = _number(m.group(3))
        if number is None:
            continue
        f.ragged += 0 if _NEAT.fullmatch(m.group(3)) else 1
        value, label = number * _UNIT[m.group(4)], m.group(1)
        planned = any(word in label for word in _PLANNED)
        if "上限" in m.group(2) or "上限" in s[m.end():m.end() + _NEAR] or planned:
            f.cap_shares = value
            f.at["cap_shares"] = m.start()
        elif "累計" in s[max(0, m.start() - _BACK):m.start()]:
            f.cum_shares = value
            f.at["cum_shares"] = m.start()
        elif f.got_shares is None:
            f.got_shares = value
            f.at["got_shares"] = m.start()
    ends = []
    for k in (m.start() for m in re.finditer(_PERIOD, s)):
        found = _dates(s[k:k + _WINDOW])
        if len(found) >= 2 and found[1] >= found[0]:
            ends.append((found[1], k))
    if ends:
        f.end, f.at["end"] = max(ends)                             # いちばん遅い終わりの日と、それを読んだ場所（同じ日がいくつかあれば、後ろのもの）
    return f


# --------------------------------------------------------------------------- 開示の順に、買い付けの状態を追う
@dataclass(frozen=True)
class Program:
    """ある時点の、買い付けの状態。"""
    cap_yen: float | None
    cap_shares: float | None
    end: date | None
    cum_yen: float = 0.0
    cum_shares: float = 0.0

    @property
    def left_yen(self) -> float | None:
        return None if self.cap_yen is None else self.cap_yen - self.cum_yen

    @property
    def left_shares(self) -> float | None:
        return None if self.cap_shares is None else self.cap_shares - self.cum_shares


def step(prog: Program | None, f: Facts) -> Program | None:
    """開示を 1 つ読んだ後の状態。

    新しい枠として数え直すのは、途中の枠が無いとき、または、期間の終わりが今の枠と違っていて、変更の開示でなく、
    「買った分の書いていない開示」か「決議を知らせる開示」のとき。同じ枠をもう一度書いただけの開示では、累計を数え直さない。
    """
    fresh = Program(f.cap_yen, f.cap_shares, f.end) if f.has_cap else None
    moved = f.end is not None and (prog is None or f.end != prog.end)          # 期間の終わりが、今の枠と違う
    if f.finished:                                                 # 終わり。同じ開示で次の決議を知らせていれば、次の枠を 0 から
        return fresh if fresh is not None and f.decided and moved else None
    if fresh is not None and prog is not None and moved and not f.amended and (f.decided or not f.has_got):
        return fresh                                               # 新しい決議: 0 から（一緒に書いてある「買った分」は、前の枠のもの）
    if fresh is not None and prog is None:
        prog = fresh                                               # 決議の開示が無いまま届いた開示: 書いてある枠と累計から
    elif fresh is not None and (f.end is not None or f.amended):   # 取得状況に書いてある枠・枠の変更: 累計はそのまま
        end = f.end if f.amended or prog.end is None else max(prog.end, f.end or prog.end)   # その月の期間だけ読めた開示で、枠の終わりを早めない
        prog = replace(prog, cap_yen=f.cap_yen if f.cap_yen is not None else prog.cap_yen,
                       cap_shares=f.cap_shares if f.cap_shares is not None else prog.cap_shares, end=end or prog.end)
    if prog is not None and f.has_got:                             # 累計が書いてあればそれを、無ければ、その月の分を足す
        prog = replace(prog, cum_yen=f.cum_yen if f.cum_yen is not None else prog.cum_yen + (f.got_yen or 0.0),
                       cum_shares=f.cum_shares if f.cum_shares is not None else prog.cum_shares + (f.got_shares or 0.0))
    return prog


def replay(facts: list[Facts]) -> Program | None:
    """開示を古い順に読んだ後の状態（途中でなければ None）。"""
    prog = None
    for f in facts:
        prog = step(prog, f)
    return prog


# --------------------------------------------------------------------------- 月ごとの点数と、選ぶ会社
@dataclass
class Prepared:
    days: np.ndarray                 # 入れ替えの日（毎月の最後の営業日）の位置。最初は START の前の月
    score: np.ndarray                # 月 × 株の点数（途中でない・作れない所は NaN）
    alt: np.ndarray                  # 参考の点数: 残りの金額 ÷ 売買代金（残りの日数で割らない形）
    days_left: np.ndarray            # 月 × 株の、取得期間の残りの営業日数（途中でなければ −1）
    chosen: np.ndarray               # 月 × 株: 持つ会社
    pool: np.ndarray                 # 月 × 株: でたらめに選ぶときの相手（途中で、点数のある会社）
    waiting: np.ndarray              # 月 × 株: 途中で残りもあるのに、売買代金が無くて点数を作れない会社
    docs: pd.DataFrame               # 使った開示: id・time・ticker・title・kind・pos と、読めたかの印
    cc: pd.DataFrame
    index: pd.DatetimeIndex
    marks: dict                      # 月 × 株の印（点検の見張りだけが使う。_marks）: 点数のある会社のうち、残りが大きく見えすぎているかもしれないもの
    extra: dict = field(default_factory=dict)   # 月 × 株の、足した見張り（点検だけが使う。_more）: gap・spent・revived・shrunk・bigger


def month_ends(index: pd.DatetimeIndex) -> np.ndarray:
    """毎月の最後の営業日の位置（START の前の月から）。"""
    if not len(index):
        return np.zeros(0, dtype=int)
    last = np.flatnonzero(np.r_[index.month[1:] != index.month[:-1], True])
    first = index.searchsorted(pd.Timestamp(START))
    return last[last >= max(first - 1, 0)] if first > 0 else last


def _excerpt(t: str, why: str = "") -> str:
    """読めなかった数字のありそうな所（無ければ頭）を EXCERPT 字。期間を読めなかったなら「期間」「取得日」のあたり。t は、tidy を通した本文。"""
    m = re.search(_HINT.get(why, _ANY), t)
    k = max(m.start() - LEAD, 0) if m else 0
    return t[k:k + EXCERPT]


def _around(t: str, spots, lead: int = LEAD, after: int = SPOT) -> str:
    """本文の、いくつかの場所のあたり（重なれば 1 つに、離れていれば「…」でつなぐ）。画面に見せるだけ。t は、tidy を通した本文。"""
    spans: list[list[int]] = []
    for k in sorted(set(spots)):
        a, b = max(k - lead, 0), k + after
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    return " … ".join(t[a:b] for a, b in spans)


def _read_at(f: Facts, *names: str) -> list[int]:
    """その数字を読んだ場所（読めていないものは、無い）。"""
    return [f.at[n] for n in names if n in f.at]


def _month_and_total(f: Facts, t: str, hint: str = _HINT["買った分も累計も読めない"]) -> str:
    """累計だけを読めた開示の例: その月の分のありそうな所（hint の字の、始めのもの。見当）と、累計を読んだ場所。画面に見せるだけ。"""
    m = re.search(hint, t)
    k = max(m.start() - LEAD, 0) if m else 0
    spans: list[list[int]] = []
    for a, b in sorted([(k, k + EXCERPT)] + [(max(p - LEAD, 0), p + SPOT) for p in _read_at(f, "cum_shares", "cum_yen")]):
        if spans and a <= spans[-1][1]:                            # 重なる所は 1 つに（同じ文を 2 度見せない）。本文の順に
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    return " … ".join(t[a:b] for a, b in spans)


def _clue(f: Facts, t: str, why: str) -> str:
    """読めなかった理由の手がかり（点検で、数だけを見せる。本文のある開示だけ）。t は、tidy を通した本文。"""
    if len(t) < BRIEF:
        return "本文が短い"
    if why == "期間を読めない":
        if "期間" not in t:
            return "「期間」の字が無く、取得日・買付日がある" if _DAY.search(t) else "「期間」の字が無い"
        return "「期間」の見出しはあるが、日付を 2 つ読めない" if re.search(_PERIOD, t) else "「期間」の見出しの書き方が違う"
    if why == "買った分も累計も読めない":
        return "「該当事項」「ありません」などの字がある" if _IDLE.search(t) else "「取得した」「買付け」の字がある" if _BOUGHT.search(t) else "手がかりが無い"
    if why == "枠と期間も、買った分も読めない" and f.has_cap and f.end is None:
        return "枠だけ読めた（期間が無い）"
    return "「総額」「総数」「上限」の字がある" if _WORDS.search(t) else "「総額」「総数」「上限」の字が無い"


def _trail(d: pd.DataFrame) -> dict[str, np.ndarray]:
    """開示を、会社ごとに順に読んだときの、状態の疑いの印（点検で数えるだけ。状態そのものは step が決める）。

    開示ごとの印: reborn ＝ 終わりの開示なのに、枠が残った（reborn_empty ＝ その前に枠が無かった）。text_end ＝ 題名ではなく、本文の言い方だけで終わりと読んだ
    （went_on ＝ その後 SOON 営業日のうちに、同じ期間の枠で買った分の開示が続いた）。shrank ＝ 累計が、前の開示より小さくなった。
    その開示の後の状態の印: born ＝ 今の枠が始まった開示の位置（枠が無ければ −1）。idle ＝ 枠はあるが、買った分が 0 のまま。
    lopsided ＝ 金額の枠があるのに、金額の累計は 0 のまま、株数の累計だけが進んでいる（残りは金額で数えるので、枠が丸ごと残って見える）。
    blind ＝ 枠が、決議ではない開示（買った分のある開示・題名に「決定」の無い開示）から始まり、その後、累計を 1 度も読めていない（始まる前に買った分が、抜けているかもしれない）。
    holed ＝ 枠が始まった後に、読めない取得状況の開示があり、その後、累計を 1 度も読めていない（その月に買った分が、抜けているかもしれない）。
    reopened_after ＝ 始まり直した開示（reopened）の、その前の終わり方（1 ＝ 同じ期間の、題名の終わり・2 ＝ 同じ期間の、本文の言い方だけの終わり・
    3 ＝ 期間の違う終わりの開示〈題名の終わり〉・4 ＝ 期間の違う終わりの開示〈本文の言い方だけ〉。0 ＝ 始まり直していない）。期間の違う終わりの開示の後の始まり直しは、
    消えていた枠が戻ったもの（残りは、読んだ数字のとおり）。同じ期間の、題名の終わりの後のものは、本当に終わった枠が、また途中に見えているかもしれない。
    revived ＝ その開示の後の枠が、始まり直した枠なら、同じ番号（その枠の間だけ。新しく数え始めた枠・枠が無いときは 0）。
    """
    out = {k: np.zeros(len(d), dtype=bool) for k in ("reborn", "reborn_empty", "text_end", "went_on", "shrank", "idle", "lopsided", "blind", "holed", "alien_born",
                                                     "wrong_end", "older_frame", "reopened", "over", "swapped", "swapped_past")}
    out["born"] = np.full(len(d), -1, dtype=int)
    out["reopened_after"], out["revived"] = np.zeros(len(d), dtype=int), np.zeros(len(d), dtype=int)
    for _, g in d.groupby("ticker", sort=False):
        prog, start, pending, blind, holed, ended, foreign, again = None, -1, [], False, False, None, False, 0
        for i, f, pos, title, kind, alien, when in zip(g.index, g["facts"], g["pos"].to_numpy(int), g["title"], g["kind"], g["alien"], g["time"]):
            new = step(prog, f)
            moved = f.end is not None and (prog is None or f.end != prog.end)
            anew = new is not None and (prog is None or f.finished or (f.has_cap and moved and not f.amended and (f.decided or not f.has_got)))   # 枠を、新しく数え始めた
            head = unicodedata.normalize("NFKC", str(title or ""))
            total = f.cum_yen is not None or f.cum_shares is not None           # 累計を読めた（その開示で、買った分が数え直される）
            if f.finished and new is not None:
                out["reborn"][i], out["reborn_empty"][i] = True, prog is None
            if f.has_got and f.end is not None:                    # 期間を読めていないものどうしは、「同じ期間」と数えない
                for k, at, end in pending:                         # 本文の言い方だけの終わりの後に、同じ期間の枠で買った分の開示が続いた（間に、別の枠の終わりがあっても）
                    out["went_on"][k] = out["went_on"][k] or (f.end == end and int(pos) - at <= SOON)
            pending = [x for x in pending if not out["went_on"][x[0]] and int(pos) - x[1] <= SOON]   # 続いたもの・SOON を過ぎたものは、もう見ない
            if f.finished and new is None and prog is not None and "取得終了" not in head and "買付終了" not in head:   # 続いた開示が、また本文の言い方だけの終わりなら、それも数える
                out["text_end"][i] = True
                pending.append((i, int(pos), prog.end))
            if prog is not None and new is not None and not anew and (
                    (f.cum_yen is not None and f.cum_yen * SLACK < prog.cum_yen) or (f.cum_shares is not None and f.cum_shares * SLACK < prog.cum_shares)):
                out["shrank"][i] = True
            if prog is not None and prog.end is not None and f.end is not None and f.end != prog.end:
                out["wrong_end"][i] = f.finished and new is None                                   # 終わりの開示の期間が、持っている枠の期間と違うのに、枠を終わらせた（前の枠の終わりの開示かもしれない）
                out["older_frame"][i] = (not f.finished and not anew and new is not None and f.end < prog.end and (     # 持っている枠より前に終わる期間の開示が、枠の大きさを書き替えた
                    (f.cap_yen is not None and f.cap_yen != prog.cap_yen) or (f.cap_shares is not None and f.cap_shares != prog.cap_shares)))
            back = 0
            if anew and prog is None and not f.decided and ended is not None and int(pos) - ended[0] <= SOON and f.end is not None and f.end == ended[1]:
                out["reopened"][i] = True                                                          # 終わった枠が、すぐ後の、決議ではない開示で、同じ期間のまま始まり直した
                out["reopened_after"][i] = back = ended[2]
            if f.finished and new is None and prog is not None:
                differs = prog.end is not None and f.end is not None and f.end != prog.end           # 期間の違う終わりの開示（wrong_end と同じ見方）
                ended = (int(pos), prog.end, (2 if out["text_end"][i] else 1) + (2 if differs else 0))
            out["over"][i] = _over(new) and not _over(prog)                                       # 累計が枠を超えた状態になった（超えたままの間は、数え直さない。新しく数え始めた枠は、累計が 0 から）
            if anew and prog is not None and not f.finished and not f.decided:
                out["swapped"][i] = True                                                           # 決議ではない開示（買った分の無い、別の期間の枠）が、途中の枠を置き替えた
                out["swapped_past"][i] = (day := _day(when)) is not None and (f.end - day).days <= DAYS_SHORT   # その新しい期間は、開示の日から数日で終わる（その日だけの買い付けの知らせ）
            if anew:
                start, blind, holed, foreign, again = int(pos), (f.has_got or not f.decided) and not total, False, bool(alien), back
            elif new is None:
                start, blind, holed, foreign, again = -1, False, False, False, 0
            elif total:
                blind, holed = False, False
            elif kind == STATUS and not f.has_got:
                holed = True
            out["born"][i], out["idle"][i] = start, new is not None and new.cum_yen == 0 and new.cum_shares == 0
            out["lopsided"][i] = new is not None and new.cap_yen is not None and new.cum_yen == 0 and new.cum_shares > 0
            out["blind"][i], out["holed"][i], out["alien_born"][i] = new is not None and blind, new is not None and holed, new is not None and foreign
            out["revived"][i] = again if new is not None else 0
            prog = new
    return out


def _day(when) -> date | None:
    """開示の日（日時を読めなければ None: その開示は、日付を使う見張りに数えない）。"""
    try:
        t = pd.Timestamp(when)
    except (ValueError, TypeError):
        return None
    return None if pd.isna(t) else t.date()


def _over(prog: Program | None) -> bool:
    """累計が、枠を超えている（金額の枠があれば金額で、無ければ株数で見る）。"""
    if prog is None:
        return False
    if prog.cap_yen is not None:
        return bool(prog.cum_yen > prog.cap_yen * SLACK)
    return bool(prog.cap_shares is not None and prog.cum_shares > prog.cap_shares * SLACK)


MARKS = ("stale", "lopsided", "blind", "holed", "alien")


def _marks(docs: pd.DataFrame, days: np.ndarray, pool: np.ndarray, columns: list) -> dict[str, np.ndarray]:
    """月 × 株: 点数のある会社のうち、残りが大きく見えすぎているかもしれないもの（点検で数えるだけ）。

    stale ＝ 枠ができて AGE 営業日を過ぎても、買った分が 0 のまま。lopsided・blind・holed は、_trail の同じ名前の印（月の終わりの時点）。
    alien ＝ 今の枠が、ほかの会社の自社株買いかもしれない題名の開示から始まった（_trail の alien_born）。
    """
    out = {k: np.zeros(pool.shape, dtype=bool) for k in MARKS}
    col = {t: j for j, t in enumerate(columns)}
    for ticker, g in docs.groupby("ticker", sort=False):
        j, pos, born = col[ticker], g["pos"].to_numpy(int), g["born"].to_numpy(int)
        flag = {"idle": g["idle"].to_numpy(bool), "alien": g["alien_born"].to_numpy(bool), **{k: g[k].to_numpy(bool) for k in ("lopsided", "blind", "holed")}}
        for m, p in enumerate(days):
            k = int(np.searchsorted(pos, p, side="right")) - 1     # P の 13:00 までに出ていた、いちばん新しい開示（prepare と同じ）
            if k < 0 or not pool[m, j]:
                continue
            out["stale"][m, j] = bool(flag["idle"][k] and p - born[k] > AGE)
            for name in MARKS[1:]:
                out[name][m, j] = bool(flag[name][k])
    return out


def _more(docs: pd.DataFrame, days: np.ndarray, pool: np.ndarray, columns: list, then: np.ndarray) -> dict[str, np.ndarray]:
    """月 × 株: 3 回目の点検の後に足した見張り（2026-12-12。点検で数えるだけ。点数のある会社だけ）。点数・持つ会社には使わない。

    gap ＝ 今の枠の金額 ÷ 枠の株数 ÷ 枠の始まった開示の前の営業日の、実際の値段（金額と株数の両方の枠と、その値段があるときだけ。無ければ NaN）。
    大きい（NEAR の上）なら、金額の枠を大きく読みすぎたか、株数の枠を小さく読みすぎたかもしれない（残りは金額で数えるので、大きく見える）。
    spent ＝ 金額の枠と残りがあるのに、株数の枠は使い切っている（累計の株数が、枠の株数の 1 / SLACK 以上。会社は、もう買えないはず）。
    revived ＝ 今の枠が、終わった後に、決議ではない開示で始まり直したもの（_trail の revived。1 ＝ 同じ期間の、題名の終わりの後・2 ＝ 同じ期間の、本文の言い方だけの終わりの後・
    3 ＝ 期間の違う終わりの開示〈題名〉の後・4 ＝ 期間の違う終わりの開示〈本文の言い方だけ〉の後。0 ＝ 違う。「同じ期間」には、終わりの開示の期間を読めなかったものも入る）。
    shrunk ＝ いちばん新しい開示で、累計が、前の開示より小さくなった（_trail の shrank。どちらかの開示が読み違い: 今の累計が小さすぎるなら、残りは大きく見える）。
    bigger ＝ いちばん新しい開示で、その月の分が、累計より大きい（_documents の odd_month。累計を小さく読みすぎた印かもしれない）。
    thin ＝ 金額の枠があり、累計の金額 ÷ 累計の株数（買った値段の平均）が、枠の始まった開示の前の営業日から、いちばん新しい開示の前の営業日までの、実際の値段の
    いちばん安い日の NEAR の下より小さい（金額の累計を小さく読みすぎたか、金額の累計だけが置いていかれた: 残りは金額で数えるので、大きく見える）。
    thick ＝ 同じ平均が、いちばん高い日の NEAR の上より大きい（残りは、小さく見える向き。「どれか 1 つでも」には入れない）。
    """
    out = {"gap": np.full(pool.shape, np.nan), "revived": np.zeros(pool.shape, dtype=int),
           **{k: np.zeros(pool.shape, dtype=bool) for k in ("spent", "shrunk", "bigger", "thin", "thick")}}
    col = {t: j for j, t in enumerate(columns)}
    for ticker, g in docs.groupby("ticker", sort=False):
        j, pos, born, revived = col[ticker], g["pos"].to_numpy(int), g["born"].to_numpy(int), g["revived"].to_numpy(int)
        shrank, bigger = g["shrank"].to_numpy(bool), g["odd_month"].to_numpy(bool)
        states, prog = [], None
        for f in g["facts"]:                                       # 開示を 1 つ読むごとの状態（prepare と同じ）
            prog = step(prog, f)
            states.append(prog)
        for m, p in enumerate(days):
            k = int(np.searchsorted(pos, p, side="right")) - 1     # P の 13:00 までに出ていた、いちばん新しい開示（prepare と同じ）
            if k < 0 or not pool[m, j] or states[k] is None:
                continue
            prog = states[k]
            out["revived"][m, j], out["shrunk"][m, j], out["bigger"][m, j] = revived[k], shrank[k], bigger[k]
            if prog.cap_yen is not None and prog.cum_yen > 0 and prog.cum_shares > 0 and born[k] >= 0:
                seen = then[max(born[k] - 1, 0):max(pos[k], 0), j]                # 枠の始まった開示の前の営業日 〜 いちばん新しい開示の前の営業日
                seen = seen[np.isfinite(seen) & (seen > 0)]
                if len(seen):
                    mean = prog.cum_yen / prog.cum_shares
                    out["thin"][m, j], out["thick"][m, j] = bool(mean < NEAR[0] * seen.min()), bool(mean > NEAR[1] * seen.max())
            if prog.cap_yen is None or not prog.cap_shares:
                continue
            out["spent"][m, j] = bool(prog.cum_shares * SLACK >= prog.cap_shares)
            price = then[born[k] - 1, j] if 1 <= born[k] <= len(then) else np.nan
            if np.isfinite(price) and price > 0:
                out["gap"][m, j] = prog.cap_yen / prog.cap_shares / price
    return out


def _documents(disc: pd.DataFrame, read_text: Callable[[str], str | None], index: pd.DatetimeIndex, columns) -> pd.DataFrame:
    """自社株買いの開示（訂正を除く）と、そこから読めた数字。"""
    kind = disc["title"].map(E.keyword_of)
    ours = kind.isin((DECIDED, STATUS))
    lost = disc[ours & ~disc["ticker"].isin(set(columns)) & (disc["time"].astype(str) >= TEXT_FROM)]    # 値段の表に無い会社の開示（数えない。点検で、数だけ見せる）
    d = disc[ours & disc["ticker"].isin(set(columns))].copy()
    d.attrs["dropped"] = (len(lost), int(lost["ticker"].nunique()))
    d["kind"] = kind[d.index]
    d = d.sort_values(["time", "id"], kind="stable").reset_index(drop=True)
    d["pos"] = E.decision_pos(d["time"], index) if len(d) else []
    texts = [read_text(i) for i in d["id"]]
    facts = [read(t, x) for t, x in zip(d["title"], texts)]
    whole = [unicodedata.normalize("NFKC", str(x or "")) for x in texts]         # 全角半角をそろえた本文（空白は残す）。ここから下の、例と見張りが使う（読み取りは、上の read だけ）
    clean = [re.sub(r"\s+", "", w) for w in whole]                               # 空白と改行も取ったもの（tidy と同じ）
    d["facts"] = facts
    d["has_text"] = [bool(x) for x in texts]
    d["resolution"] = [f.decided for f in facts] & (d["kind"] == DECIDED).to_numpy()   # 決議を知らせる開示（題名に「決定」「係る事項」）
    d["read_frame"] = [f.has_cap and f.end is not None for f in facts]          # 枠と期間を読めた
    d["read_got"] = [f.has_got for f in facts]                                  # その月の分か、累計を読めた
    d["checked"] = [f.cum_yen is not None and f.cap_yen is not None for f in facts]   # つじつまを見られる開示
    d["odd"] = [bool(c and (f.cum_yen > f.cap_yen * SLACK or (f.got_yen is not None and f.got_yen > f.cum_yen * SLACK)))
                for c, f in zip(d["checked"], facts)]                           # その月の分 > 累計、または 累計 > 枠
    d["inside"] = (d["time"].astype(str) >= TEXT_FROM).to_numpy()                # 本文を取ってある期間の開示（点検で数えるのは、これだけ）
    missed = d["inside"] & ((d["resolution"] & ~d["read_frame"]) | ((d["kind"] == STATUS) & ~d["read_got"]))
    d["other"] = (d["kind"] == DECIDED) & ~d["resolution"]                       # ほか: 立会外の買い付けの知らせ・公開買付けなど（題名に「決定」「係る事項」が無い）
    loose = d["inside"] & d["other"] & ~d["read_frame"] & ~d["read_got"]         # ほかのうち、枠と期間も、買った分も読めなかったもの（⚠ にはしない。数と例を見せる）
    d["missed"], d["loose"] = missed, loose
    d["why"] = [_why(f, bool(x), res, other, title) if miss else ""
                for f, x, res, other, title, miss in zip(facts, texts, d["resolution"], d["other"], d["title"], missed | loose)]
    d["excerpt"] = [_excerpt(c, why) if miss else "" for c, why, miss in zip(clean, d["why"], missed | loose)]
    # ここから下は、点検の「数だけの見張り」（watch）と、読み違いの疑いの例（suspects）だけが使う
    d["clue"] = [_clue(f, c, why) if why and x else "" for f, x, c, why in zip(facts, texts, clean, d["why"])]
    heads = [unicodedata.normalize("NFKC", str(t or "")) for t in d["title"]]
    d["heading"] = [next((name for name, pat in _TITLES if re.search(pat, h)), _NONE) for h in heads]
    d["cancel"] = ["消却" in h for h in heads]
    d["caps"] = [len(set(f.caps)) for f in facts]
    d["tiny"] = [bool((f.cap_shares is not None and f.cap_shares < SMALL_SHARES) or (f.cap_yen is not None and f.cap_yen < SMALL_YEN)) for f in facts]
    d["wedged"] = [bool((f.has_cap or f.has_got) and _WEDGE.search(w)) for f, w in zip(facts, whole)]   # 枠か、買った分・累計を読めた開示（形の整っていない数字の数には、頭の区切りが 1〜2 桁のときは出ないので、ここで数える）
    d["shown"] = [_around(c, _read_at(f, "cap_shares", "cap_yen")) for f, c in zip(facts, clean)]    # 枠の数字を読んだ場所のあたり（読み違いの疑いの例に見せる。画面だけ）
    d["odd_over"] = [bool(c and f.cum_yen > f.cap_yen * SLACK) for c, f in zip(d["checked"], facts)]                              # つじつまの内わけ: 累計 > 枠
    d["odd_month"] = [bool(c and f.got_yen is not None and f.got_yen > f.cum_yen * SLACK) for c, f in zip(d["checked"], facts)]   # つじつまの内わけ: その月の分 > 累計
    d["alien"] = [bool(_ALIEN.search(h) and (f.has_cap or f.has_got)) for h, f in zip(heads, facts)]   # ほかの会社の自社株買いかもしれない題名で、数字を読めた
    d["shown_any"] = [_around(c, f.at.values()) if a else "" for f, c, a in zip(facts, clean, d["alien"])]   # ほかの会社かもしれない題名の開示: 読んだ数字と期間の場所の、全部
    d["shown_frame"] = [_around(c, _read_at(f, "cap_shares", "cap_yen", "end")) for f, c in zip(facts, clean)]   # 枠の数字と、期間を読んだ場所のあたり（枠を置き替えた開示の例に見せる）
    d["shown_caps"] = [_around(c, [m.start() for m in re.finditer("上限", c)][:CAPS_SHOWN], lead=SPOT, after=LEAD) if n >= 2 else ""
                       for c, n in zip(clean, d["caps"])]                         # 違う「上限」の金額が 2 つ以上ある開示: 「上限」の字の前の数字を、始めのいくつか
    d["shown_wedge"] = [re.sub(r"\s+", " ", w[max(m.start() - LEAD, 0):m.end() + LEAD]) if wedged and (m := _WEDGE.search(w)) else ""
                        for w, wedged in zip(whole, d["wedged"])]                # 見出しと数字の間に 1〜2 桁の数字がある開示: 空白を残して見せる（つながって読まれた所が分かる）
    d["shown_all"] = [_around(c, f.at.values()) if f.ragged else "" for f, c in zip(facts, clean)]   # 形の整っていない数字を読んだ開示: 読んだ数字と期間の場所の、全部
    d["few"] = [bool(any(v is not None and 0 < v < FEW for v in (f.got_shares, f.cum_shares))) for f in facts]   # 買った株数が、FEW 株より少ない
    d["quiet"] = [bool(_IDLE.search(c)) for c in clean]                                # 「該当事項」「ありません」などの字がある（その月は買っていない、の言い方）
    d["ragged"] = [f.ragged for f in facts]
    d["cum_only"] = [bool((f.cum_yen is not None or f.cum_shares is not None) and f.got_yen is None and f.got_shares is None) for f in facts]   # 累計だけ読めて、その月の分を読めない
    d["shares_only"] = [bool((f.got_shares is not None or f.cum_shares is not None) and f.got_yen is None and f.cum_yen is None) for f in facts]  # 買った分を、株数だけ読めて、金額を読めない
    day = [_day(t) for t in d["time"]]
    d["end_past"] = [bool(f.end is not None and when is not None and not f.finished and (when - f.end).days > PAST) for f, when in zip(facts, day)]   # 読んだ期間の終わりが、開示の日よりずっと前
    d["end_far"] = [bool(f.end is not None and when is not None and (f.end - when).days > FAR) for f, when in zip(facts, day)]   # 読んだ期間の終わりが、開示の日から 1 年より先
    d["shown_cum"] = [_around(c, _read_at(f, "got_shares", "got_yen", "cum_shares", "cum_yen")) for f, c in zip(facts, clean)]   # その月の分と累計を読んだ場所のあたり（同じ）
    d["shown_only"] = [_month_and_total(f, c) if only else "" for f, c, only in zip(facts, clean, d["cum_only"])]            # 累計だけを読めた開示: その月の分のありそうな所と、累計を読んだ場所
    d["shown_idle"] = [_month_and_total(f, c, _IDLE.pattern) if only and q else "" for f, c, only, q in zip(facts, clean, d["cum_only"], d["quiet"])]   # 同じ: 「ありません」などの字のあたりと、累計を読んだ場所
    for name, flags in _trail(d).items():
        d[name] = flags
    return d


def _why(f: Facts, has_text: bool, resolution: bool, other: bool, title: str | None) -> str:
    """読めなかった理由（点検の内わけ。数だけを見せる）。"""
    if not has_text:
        return "本文が無い"
    if _ENGLISH.search(unicodedata.normalize("NFKC", str(title or ""))):
        return "英語の版"
    if other:
        return "枠と期間も、買った分も読めない"
    if not resolution:
        return "買った分も累計も読めない"
    return "枠も期間も読めない" if not f.has_cap and f.end is None else "枠を読めない" if not f.has_cap else "期間を読めない"


def price_then(rawclose: pd.DataFrame, splits: pd.DataFrame | None) -> np.ndarray:
    """その日の、実際の値段。Yahoo の終値は、後の株式分割の分だけさかのぼって小さくしてあるので、後の分割の比率を掛けて戻す。

    splits は cfdbot.agents.extra.load_raw の表（date / ticker / ratio。date は、値段が新しい単位になった最初の日）。
    """
    out = rawclose.to_numpy(float).copy()
    if splits is None or not len(splits):
        return out
    col = {t: j for j, t in enumerate(rawclose.columns)}
    for r in splits.itertuples(index=False):
        j = col.get(r.ticker)
        if j is not None and r.ratio > 0:
            out[:int(rawclose.index.searchsorted(pd.Timestamp(r.date))), j] *= float(r.ratio)
    return out


def prepare(disc: pd.DataFrame, read_text: Callable[[str], str | None], close: pd.DataFrame, rawclose: pd.DataFrame, volume: pd.DataFrame,
            splits: pd.DataFrame | None = None) -> Prepared:
    """開示の一覧・本文・値段・売買代金から、月ごとの点数と、持つ会社を作る。値動きの成績は作らない。

    月の最後の営業日 P の判断に使うのは、P の 13:00 までの開示と、P−1 の引けまでの値段・出来高だけ。
    """
    cc = E.returns(close)
    index, columns = cc.index, list(cc.columns)
    days = month_ends(index)
    shape = (len(days), len(columns))
    raw = rawclose.reindex(index=index, columns=columns)
    traded = raw.to_numpy(float) * volume.reindex(index=index, columns=columns).to_numpy(float)   # どちらも分割を調整済みなので、掛けると実際の売買代金
    then = price_then(raw, splits)
    docs = _documents(disc, read_text, index, columns)
    score, alt, left = np.full(shape, np.nan), np.full(shape, np.nan), np.full(shape, -1, dtype=int)
    waiting = np.zeros(shape, dtype=bool)
    col = {t: j for j, t in enumerate(columns)}
    before = [then[p - 1, col[t]] if 1 <= p <= len(index) else np.nan for p, t in zip(docs["pos"].to_numpy(int), docs["ticker"])]   # 開示の前の営業日の、実際の値段
    docs["ratio"] = [f.cap_yen / f.cap_shares / v if f.cap_yen is not None and f.cap_shares and np.isfinite(v) and v > 0 else np.nan
                     for f, v in zip(docs["facts"], before)]      # 枠の金額 ÷ 枠の株数 ÷ 値段（点検の見張りだけが使う。点数には使わない）
    docs["cum_ratio"] = [f.cum_yen / f.cum_shares / v if f.cum_yen and f.cum_shares and np.isfinite(v) and v > 0 else np.nan
                         for f, v in zip(docs["facts"], before)]  # 累計の金額 ÷ 累計の株数 ÷ 値段（同じく、見張りだけ）
    for ticker, g in docs.groupby("ticker", sort=False):
        j, pos = col[ticker], g["pos"].to_numpy(int)
        states, prog = [], None
        for f in g["facts"]:                                       # 開示を 1 つ読むごとの状態
            prog = step(prog, f)
            states.append(prog)
        for m, p in enumerate(days):
            k = int(np.searchsorted(pos, p, side="right")) - 1     # P の 13:00 までに出ていた、いちばん新しい開示
            prog = states[k] if k >= 0 else None
            if prog is None or prog.end is None or p < 1:
                continue
            ahead = days_ahead(index, int(p), prog.end)
            if ahead < MIN_LEFT:
                continue
            money = prog.left_yen if prog.cap_yen is not None else (prog.left_shares or 0.0) * then[p - 1, j]
            if not (np.isfinite(money) and money > 0):
                continue
            left[m, j] = ahead
            window = traded[max(p - ADV_DAYS, 0):p, j]
            if np.isfinite(window).sum() < ADV_MIN or not np.nanmean(window) > 0:
                waiting[m, j] = True
                continue
            usual = float(np.nanmean(window))
            score[m, j], alt[m, j] = money / ahead / usual, money / usual
    pool = np.isfinite(score)
    return Prepared(days, score, alt, left, E.top_k(score, TOP, MIN_NAMES) & pool, pool, waiting, docs, cc, index, _marks(docs, days, pool, columns),
                    _more(docs, days, pool, columns, then))


def days_ahead(index: pd.DatetimeIndex, p: int, end: date) -> int:
    """位置 p の日の後、end の日までの営業日の数。値段の表より先の分は、暦の平日で数える（判断の日には、まだ値段が無いので）。"""
    inside = int(index.searchsorted(pd.Timestamp(end), side="right")) - (p + 1)
    if pd.Timestamp(end) <= index[-1]:
        return inside
    return inside + int(np.busday_count(index[-1].date(), end))


def weights(days: np.ndarray, chosen: np.ndarray, rows: int) -> np.ndarray:
    """t 日の引けの後の重み。月の最後の営業日の引けで入れ替えて、次の入れ替えまで等分で持つ。"""
    w = np.zeros((rows, chosen.shape[1]))
    for m, p in enumerate(days):
        k = chosen[m].sum()
        if k:
            w[p:(days[m + 1] if m + 1 < len(days) else rows)] = chosen[m] / k
    return w


def _pnl(prep: Prepared, chosen: np.ndarray, cost: float) -> pd.DataFrame:
    return H.weights_pnl(prep.cc, weights(prep.days, chosen, len(prep.index)), cost)


def _gross(prep: Prepared, chosen: np.ndarray) -> float:
    g = months_of(_pnl(prep, chosen, 0.0)["gross"], START)
    return float(g.mean()) if len(g) >= MIN_MONTHS else np.nan


def study(disc: pd.DataFrame, read_text: Callable[[str], str | None], close: pd.DataFrame, rawclose: pd.DataFrame, volume: pd.DataFrame,
          splits: pd.DataFrame | None = None, placebo: int | None = None, flips: int | None = None, log: Callable[[str], None] = print,
          prep: Prepared | None = None) -> dict:
    """J14 を計算して、判定と参考の数字を返す（docs/buyback.md 2〜4 章）。"""
    placebo, flips = PLACEBO if placebo is None else placebo, FLIPS if flips is None else flips
    rng = np.random.default_rng(SEED)
    log("自社株買いの開示を読んで、月ごとの残りを数える…")
    prep = prepare(disc, read_text, close, rawclose, volume, splits) if prep is None else prep
    log("残りの大きい会社を持つ帳と、でたらめに選ぶ帳を作る…")
    pnl = _pnl(prep, prep.chosen, COST)
    span = np.asarray(prep.index >= pd.Timestamp(START))
    real = float(pnl["gross"][span].mean()) if span.any() else np.nan
    k = prep.chosen.sum(axis=1)
    null = np.array([float(_pnl(prep, E.random_among(prep.pool, k, rng), 0.0)["gross"][span].mean()) for _ in range(placebo)])
    pct = 100.0 * float((real > null).mean()) if placebo and span.any() else np.nan
    d = months_of(pnl["d"], START)
    j = judge(d, pct, THRESHOLD)
    shown = j["verdict"] != SHORT                                 # 判定しないときは、成績の数字を出さない
    gross, low = months_of(pnl["gross"], START), months_of(_pnl(prep, prep.chosen, COST_LOW)["d"], START)
    out: dict = {KEY: {**j, "gross": float(gross.mean()) if shown else np.nan, "low": float(low.mean()) if shown else np.nan,
                       "picks": int(prep.chosen.sum())}}
    out["chance"] = W.chance(int(j["pass3"]), W.flip_counts({KEY: d}, n=flips, seed=SEED)) if shown else {"real": 0, "mean": np.nan, "any": np.nan, "atleast": np.nan}
    out["counts"], out["reading"] = counts(prep), reading(prep)
    extras = {"途中の会社を全部持つ（点数のある会社を等分）": _gross(prep, prep.pool),
              "点数の下位 20%": _gross(prep, E.top_k(-prep.score, TOP, MIN_NAMES) & prep.pool),
              "点数を「残りの金額 ÷ 売買代金」（残りの日数で割らない形）にした上位 20%": _gross(prep, E.top_k(prep.alt, TOP, MIN_NAMES) & prep.pool)}
    out["extras"] = {name: (v if shown else np.nan) for name, v in extras.items()}
    return out


# --------------------------------------------------------------------------- 計算の前の点検（成績は出さない。5 章）
def reading(prep: Prepared) -> dict:
    """読めた開示の数と、読んだ数字のつじつま（値動きは使わない）。決議 ＝ 題名に「決定」「係る事項」のある開示。取得状況 ＝ 取得状況・終了の開示。"""
    early, d = prep.docs[~prep.docs["inside"]], prep.docs[prep.docs["inside"]]    # 数えるのは、本文を取ってある期間（TEXT_FROM から）の開示だけ
    res, status, rest = d[d["resolution"]], d[d["kind"] == STATUS], d[d["other"]]
    scored = prep.score[np.isfinite(prep.score)]
    why = {name: {k: int(n) for k in _WHY if (n := (g["why"] == k).sum())} for name, g in (("決議", res), ("取得状況", status), ("ほか", rest))}
    year = d["time"].astype(str).str[:4]
    by_year = {name: {y: (int(g.loc[year[g.index] == y, "missed"].sum()), int((year[g.index] == y).sum())) for y in sorted(year[g.index].unique())}
               for name, g in (("決議", res), ("取得状況", status))}          # 年ごとの（読めなかった数, 開示の数）
    return {"inside": len(d), "before": len(early), "before_text": int(early["has_text"].sum()),
            "decided": len(res), "decided_read": int(res["read_frame"].sum()), "status": len(status), "status_read": int(status["read_got"].sum()),
            "others": len(rest), "others_frame": int(rest["read_frame"].sum()), "others_got": int(rest["read_got"].sum()),
            "others_none": int((rest["loose"] & rest["has_text"]).sum()), "others_blank": int((~rest["has_text"]).sum()),
            "by_year": by_year, "no_text": int((~d["has_text"]).sum()),
            "checked": int(d["checked"].sum()), "odd": int(d["odd"].sum()), "scored": len(scored),
            "mid": float(np.median(scored)) if len(scored) else np.nan, "edge": float(np.quantile(scored, 1 - TOP)) if len(scored) else np.nan,
            "huge": int((scored > 1).sum()), "long": int((prep.days_left > YEAR).sum()), "why": why}


def examples(prep: Prepared, shown: int = SHOWN) -> list[str]:
    """読めなかった開示の例（題名と、本文の数字のありそうな所）。読み取り方を直すための材料で、画面に見せるだけ（文書に書き写さない）。

    本文を取ってある期間の、本文があるのに読めなかった開示を、決議・取得状況・ほか、それぞれ shown 件まで（古い順に並べて、始めから終わりまで等しい間で選ぶ）。
    本文の無い開示は、数と id を 3 つまで。英語の版は、内わけの数に入れて、例には出さない。
    """
    d = prep.docs[prep.docs["missed"] | prep.docs["loose"]]
    out = []
    for name, group in (("決議", d[d["resolution"]]), ("取得状況", d[d["kind"] == STATUS]), ("ほか", d[d["other"]])):
        g = group[group["has_text"] & (group["why"] != "英語の版")]                # 本文があるのに読めなかったもの（直す材料になる）
        pick = np.unique(np.linspace(0, len(g) - 1, min(len(g), shown)).round().astype(int)) if len(g) else []
        out += [f"{name}（{r.why}）: {r.id}「{r.title}」: {r.excerpt or '（本文が空白だけ）'}" for r in g.iloc[pick].itertuples(index=False)]
    blank = d[~d["has_text"]]
    if len(blank):
        out.append(f"読めなかった開示のうち、本文の無いもの {len(blank):,} 件（読みようがない。例: {'・'.join(blank['id'].head(3))}）")
    return out


def _reading_lines(got: dict) -> list[str]:
    return [(f"数えるのは、本文を取ってある {TEXT_FROM[:7]} からの開示 {got['inside']:,} 件。それより前の {got['before']:,} 件は、本文がもともと無いので、数に入れない"
             f"（そのうち、本文のあるもの {got['before_text']:,} 件）"),
            (f"決議の開示（題名に「決定」「係る事項」）{got['decided']:,} 件のうち、枠と期間を読めた {got['decided_read']:,} 件。取得状況の開示 {got['status']:,} 件のうち、"
             f"買った分か累計を読めた {got['status_read']:,} 件。ほか（立会外の買い付けの知らせ・公開買付けなど）{got['others']:,} 件。本文の無い開示 {got['no_text']:,} 件"),
            (f"ほか {got['others']:,} 件の読め方（⚠ にはしない。状態には効く）: 枠と期間を読めた {got['others_frame']:,}・買った分か累計を読めた {got['others_got']:,}・"
             f"どちらも読めない {got['others_none']:,}・本文が無い {got['others_blank']:,}"),
            (f"枠と累計の両方を読めた開示 {got['checked']:,} 件のうち、つじつまが合わない（その月の分が累計より大きい・累計が枠より大きい）もの {got['odd']:,} 件"),
            (f"点数（会社が毎日、ふだんの売買の何倍を買う見込みか）: 延べ {got['scored']:,} 社。まん中 {_num(got['mid'], 3)}・上位 2 割の境 {_num(got['edge'], 3)}。"
             f"1 を超える（ふだんの売買より多く買うことになる）延べ {got['huge']:,} 社・取得期間の残りが 1 年を超える 延べ {got['long']:,} 社")]


def watch(prep: Prepared) -> dict:
    """数だけの見張り（docs/buyback.md 5 章。2026-12-11）: 読めなかった開示の偏りと手がかり・「読めた」と数えた開示の読み違いの疑い・状態の疑い。

    どれも点検で見せるだけ（⚠ にはしない。指令役が数を見る）。数字の読み取り・状態・点数・持つ会社には使わない。数えるのは、本文を取ってある期間の開示。
    """
    d = prep.docs[prep.docs["inside"]]
    unread = d[d["missed"] | d["loose"]]
    spread, titles, clues = {}, {}, {}
    for name, g in (("決議", unread[unread["resolution"]]), ("取得状況", unread[unread["kind"] == STATUS]), ("ほか", unread[unread["other"]])):
        per = g["ticker"].value_counts()
        heavy = per[per >= HEAVY]
        spread[name] = (len(g), len(per), int(per.max()) if len(per) else 0, len(heavy), int(heavy.sum()))   # 件数・会社の数・いちばん多い会社・HEAVY 件以上の会社の数と、その件数
        titles[name] = {k: int(n) for k in (*(t for t, _ in _TITLES), _NONE) if (n := (g["heading"] == k).sum())}
        for why in _WHY:
            part = g[(g["why"] == why) & (g["clue"] != "")]            # 手がかりは、本文のある開示だけ
            if len(part):
                clues[f"{name}「{why}」"] = {k: int(n) for k in _CLUES if (n := (part["clue"] == k).sum())}
    ratio = d["ratio"].to_numpy(float) if len(d) else np.zeros(0)
    ok = np.isfinite(ratio)
    early = np.asarray(prep.index[np.minimum(prep.days, len(prep.index) - 1)] <= pd.Timestamp(EARLY)) if len(prep.days) else np.zeros(0, dtype=bool)   # 始めの 1 年の月
    held = {k: (int(m.sum()), int((m & prep.chosen).sum()), int(m[early].sum()), int((m & prep.chosen)[early].sum())) for k, m in prep.marks.items()}   # 延べ・持つ会社・始めの 1 年の延べ・持つ会社
    status = d[d["kind"] == STATUS]
    kinds = (d["resolution"], d["kind"] == STATUS, d["other"])                                      # 決議・取得状況・ほか
    per = d.loc[d["odd"], "ticker"].value_counts()
    alien = d[d["alien"]]
    scored = prep.score[np.isfinite(prep.score)]
    sides = {"high": ok & (ratio > NEAR[1]), "low": ok & (ratio < NEAR[0])}                         # 金額 ÷ 株数の外れを、向きで分ける（残りを大きく見せるのは、大きい側だけ）
    firms = {k: d.loc[m, "ticker"].value_counts() for k, m in sides.items()}
    gap, revived, thin = prep.extra["gap"], prep.extra["revived"], prep.extra["thin"]
    cum = d["cum_ratio"].to_numpy(float) if len(d) else np.zeros(0)                                # 累計の金額 ÷ 累計の株数 ÷ 値段（開示ごと）

    def tally(mask: np.ndarray) -> tuple[int, int, int, int]:                                       # 延べ・持つ会社・始めの 1 年の延べ・持つ会社（held と同じ並び）
        return (int(mask.sum()), int((mask & prep.chosen).sum()), int(mask[early].sum()), int((mask & prep.chosen)[early].sum()))

    after = {"title": 1, "text": 2, "title_wrong": 3, "text_wrong": 4}                              # 始まり直す前の終わり方（_trail の番号）
    named = {**{k: prep.marks[k] for k in MARKS}, "spent": prep.extra["spent"], "revived": revived > 0, "shrunk": prep.extra["shrunk"], "bigger": prep.extra["bigger"],
             "thin": thin, "gap_high": gap > NEAR[1]}                                              # ①〜⑩ と、金額 ÷ 株数の大きい側。頭が ①
    doubts = list(named.values())
    strict = [m for k, m in named.items() if k not in (MARKS[0], "revived")] + [revived == after["title"]]   # ① を除き、⑦ は「同じ期間の、題名の終わり」の後のものだけ
    added = {"far_high": int(sides["high"].sum()), "far_low": int(sides["low"].sum()),
             "far_wild": (int((ok & (ratio > WILD[1])).sum()), int((ok & (ratio < WILD[0])).sum())),
             "far_kinds": {k: tuple(int((m & kind.to_numpy(bool)).sum()) for kind in kinds) for k, m in sides.items()},
             "far_firms": {k: (len(per), int(per.max()) if len(per) else 0) for k, per in firms.items()},
             "gap": {"both": tally(np.isfinite(gap)), "high": tally(gap > NEAR[1]), "low": tally(gap < NEAR[0])},
             "more": {"spent": tally(prep.extra["spent"]), "revived": tally(revived > 0), "shrunk": tally(prep.extra["shrunk"]), "bigger": tally(prep.extra["bigger"]),
                      "thin": tally(thin), "thick": tally(prep.extra["thick"])},
             "cum_ratio": (int(np.isfinite(cum).sum()), int((cum < NEAR[0]).sum()), int((cum > NEAR[1]).sum())),   # 両方読めた開示・小さい側・大きい側
             "any": tally(np.logical_or.reduce(doubts)), "any_but_stale": tally(np.logical_or.reduce(doubts[1:])), "any_strict": tally(np.logical_or.reduce(strict)),
             "held_firms": {k: int((m & prep.chosen).any(axis=0).sum()) for k, m in (*named.items(), ("any_but_stale", np.logical_or.reduce(doubts[1:])))},   # 同じ会社は、何か月あっても 1 社
             "revived_after": {k: tally(revived == n)[:2] for k, n in after.items()},
             "reopened_after": {k: int((d["reopened_after"] == n).sum()) for k, n in after.items()},
             "text_end_kinds": {"all": tuple(int((d["text_end"] & kind).sum()) for kind in kinds), "went_on": tuple(int((d["went_on"] & kind).sum()) for kind in kinds)}}
    return {**added, "spread": spread, "titles": titles, "clues": clues, "dropped": prep.docs.attrs.get("dropped", (0, 0)),
            "both": int(ok.sum()), "far": int((ok & ((ratio < NEAR[0]) | (ratio > NEAR[1]))).sum()), "ratio_mid": float(np.median(ratio[ok])) if ok.any() else np.nan,
            "tiny": int(d["tiny"].sum()), "caps": int((d["caps"] >= 2).sum()), "wedged": int(d["wedged"].sum()), "ragged": int((d["ragged"] > 0).sum()),
            "end_past": int(d["end_past"].sum()), "end_far": int(d["end_far"].sum()),
            "odd_over": int(d["odd_over"].sum()), "odd_month": int(d["odd_month"].sum()),
            "odd_kinds": {k: tuple(int((d[k] & kind).sum()) for kind in kinds) for k in ("odd_over", "odd_month")}, "odd_firms": (len(per), int(per.max()) if len(per) else 0),
            "cum_only": int(status["cum_only"].sum()), "cum_only_quiet": int((status["cum_only"] & status["quiet"]).sum()),
            "shares_only": int((status["shares_only"] & status["read_got"]).sum()),
            "reborn": int(d["reborn"].sum()), "reborn_empty": int(d["reborn_empty"].sum()), "reborn_cancel": int((d["reborn"] & d["cancel"]).sum()),
            "ended_by_text": int(d["text_end"].sum()), "went_on": int(d["went_on"].sum()), "shrank": int(d["shrank"].sum()),
            "wrong_end": int(d["wrong_end"].sum()), "older_frame": int(d["older_frame"].sum()), "reopened": int(d["reopened"].sum()), "over": int(d["over"].sum()),
            "swapped": int(d["swapped"].sum()), "swapped_past": int(d["swapped_past"].sum()), "few": int(d["few"].sum()),
            "alien": (len(alien), int(alien["ticker"].nunique())),
            "held": held, "early": (int(prep.pool[early].sum()), int(prep.chosen[early].sum())),
            "stale": held["stale"][0], "stale_chosen": held["stale"][1],
            "long_max": int(prep.days_left.max()) if prep.days_left.size else -1, "long_last": int((prep.days_left[-2:] > YEAR).sum()),
            "score_max": float(scored.max()) if len(scored) else np.nan}


def suspects(prep: Prepared, shown: int = ODD_SHOWN) -> list[str]:
    """読み違いの疑いのある開示の例（題名と、数字のあたり）。読み取り方を見るための材料で、画面に見せるだけ（文書に書き写さない）。"""
    d = prep.docs[prep.docs["inside"]]
    ratio = d["ratio"].to_numpy(float) if len(d) else np.zeros(0)
    high, low = d[np.isfinite(ratio) & (ratio > NEAR[1])], d[np.isfinite(ratio) & (ratio < NEAR[0])]   # 大きい側（残りを大きく見せる側）を先に、それぞれ shown 件まで
    thin = d[d["cum_ratio"].to_numpy(float) < NEAR[0]] if len(d) else d                                # 累計の金額 ÷ 累計の株数が、値段とかけ離れて小さい（残りを大きく見せる側だけ）
    out = []
    status = d["kind"] == STATUS
    for g, label, column in ((high, None, "shown"), (low, None, "shown"), (d[d["reborn"]], "状態の疑い（終わりの開示なのに、枠が残った）", "shown"),
                             (d[d["shrank"]], "読み違いの疑い（累計が、前の開示より小さくなった）", "shown_cum"),
                             (d[d["odd_month"]], "読み違いの疑い（その月の分が、累計より大きい）", "shown_cum"),
                             (d[status & d["shares_only"] & d["read_got"]], "読み違いの疑い（買った分を、株数だけ読めた）", "shown_cum"),
                             (d[status & d["cum_only"] & ~d["quiet"]], "読み違いの疑い（累計だけを読めた）", "shown_only"),
                             (d[status & d["cum_only"] & d["quiet"]], "読み違いの疑い（累計だけを読めた・「ありません」などの字がある）", "shown_idle"),
                             (d[d["swapped"]], "状態の疑い（決議ではない開示が、途中の枠を置き替えた）", "shown_frame"),
                             (d[d["alien"]], "題名の疑い（ほかの会社の自社株買いかもしれない）", "shown_any"),
                             (d[d["caps"] >= 2], "読み違いの疑い（違う「上限」の金額が、2 つ以上ある）", "shown_caps"),      # ここから下は、2026-12-15 に足した種類
                             (d[d["wedged"]], "読み違いの疑い（見出しと数字の間に、空白をはさんで 1〜2 桁の数字がある）", "shown_wedge"),
                             (d[d["ragged"] > 0], "読み違いの疑い（形の整っていない数字を読んだ）", "shown_all"),
                             (d[d["end_past"]], "読み違いの疑い（読んだ期間の終わりが、開示の日よりずっと前）", "shown_frame"),
                             (d[d["end_far"]], "読み違いの疑い（読んだ期間の終わりが、開示の日から 1 年より先）", "shown_frame"),
                             (thin, "", "shown_cum")):
        pick = np.unique(np.linspace(0, len(g) - 1, min(len(g), shown)).round().astype(int)) if len(g) else []
        out += [f"{_label(label, r)}: {r.id}「{r.title}」: {getattr(r, column) or '（数字のあたりが無い）'}" for r in g.iloc[pick].itertuples(index=False)]
    return out


def _label(label: str | None, r) -> str:
    """例の頭の言葉。None ＝ 枠の金額 ÷ 株数の外れ・"" ＝ 累計の金額 ÷ 株数の外れ（どちらも、倍率を見せる）。"""
    if label is None:
        return f"読み違いの疑い（金額 ÷ 株数が、値段の {r.ratio:.2f} 倍）"
    return label or f"読み違いの疑い（累計の金額 ÷ 株数が、値段の {r.cum_ratio:.2f} 倍）"


def _watch_lines(seen: dict, prep: Prepared) -> list[str]:
    out = []
    if any(v[0] for v in seen["spread"].values()):
        out.append("読めなかった開示の会社への偏り（数だけ）: " + "／".join(
            f"{name} {n:,} 件は {firms:,} 社（いちばん多い会社 {top:,} 件。{HEAVY} 件以上の会社 {heavy:,} 社{f'で {docs:,} 件' if heavy else ''}）"
            for name, (n, firms, top, heavy, docs) in seen["spread"].items() if n))
        out.append("読めなかった開示の題名（数だけ）: " + "／".join(
            f"{name} {sum(w.values()):,} 件（{'・'.join(f'{k} {v:,}' for k, v in w.items())}）" for name, w in seen["titles"].items() if w))
        out += [f"読めなかった理由の手がかり（数だけ）・{key}{sum(w.values()):,} 件: " + "・".join(f"{k} {v:,}" for k, v in w.items()) for key, w in seen["clues"].items()]
    mid = "—" if not np.isfinite(seen["ratio_mid"]) else f"{seen['ratio_mid']:.2f}"
    out.append(f"読み違いの見張り（数字を読めた開示の全部。数だけ。⚠ にはしない）: 枠の金額と株数を両方読めて、前の営業日の値段のある {seen['both']:,} 件のうち、金額 ÷ 株数が、その日の値段の "
               f"{NEAR[0]:g}〜{NEAR[1]:g} 倍に入らない {seen['far']:,} 件（倍率のまん中 {mid}）・枠が小さすぎる（{SMALL_SHARES:,} 株より少ない・{SMALL_YEN // 10_000:,} 万円より少ない）{seen['tiny']:,} 件・"
               f"違う「上限」の金額が 2 つ以上ある {seen['caps']:,} 件・見出しと数字の間に、空白をはさんで 1〜2 桁の数字がある {seen['wedged']:,} 件・形の整っていない数字を読んだ {seen['ragged']:,} 件・"
               f"読んだ期間の終わりが、開示の日より {PAST} 日を超えて前（終わりの開示を除く）{seen['end_past']:,} 件・{FAR} 日を超えて先 {seen['end_far']:,} 件")
    split = "・".join(f"{label} {seen[k]:,} 件（決議 {a:,}・取得状況 {b:,}・ほか {c:,}）" for (k, (a, b, c)), label in zip(seen["odd_kinds"].items(), ("累計が枠より大きい", "その月の分が累計より大きい")))
    out.append(f"買った分の読み方の見張り（数だけ。⚠ にはしない）: つじつまの合わない開示の内わけ: {split}。{seen['odd_firms'][0]:,} 社の開示（いちばん多い会社 {seen['odd_firms'][1]:,} 件）／"
               f"取得状況の開示のうち、累計だけを読めた（その月の分は読めない）{seen['cum_only']:,} 件（うち、「該当事項」「ありません」などの字がある {seen['cum_only_quiet']:,} 件）・"
               f"買った分を、株数だけ読めた（金額は読めない）{seen['shares_only']:,} 件／開示の全部で、買った株数（その月の分か累計）が {FEW} 株より少ない {seen['few']:,} 件／累計が、前の開示より小さくなった {seen['shrank']:,} 回")
    out.append(f"状態の見張り（開示を順に読んだ後。数だけ。⚠ にはしない）: 終わりの開示なのに、枠が残った {seen['reborn']:,} 回（その前に枠が無かった {seen['reborn_empty']:,} 回・"
               f"題名に「消却」{seen['reborn_cancel']:,} 回）・本文の言い方だけで「終わり」と読んだ {seen['ended_by_text']:,} 回（うち、{SOON} 営業日のうちに、同じ期間の枠で買った分の開示が続いた {seen['went_on']:,} 回）・"
               f"期間の違う終わりの開示で、枠を終わらせた {seen['wrong_end']:,} 回・持っている枠より前に終わる期間の開示が、枠の大きさを書き替えた {seen['older_frame']:,} 回・"
               f"終わった枠が、{SOON} 営業日のうちに、決議ではない開示で、同じ期間のまま始まり直した {seen['reopened']:,} 回・累計が枠を超えた状態になった {seen['over']:,} 回（超えたままの間は、数え直さない）・"
               f"決議ではない開示が、途中の枠を、別の期間の枠に置き替えた {seen['swapped']:,} 回（うち、新しい期間が、開示の日から {DAYS_SHORT} 日のうちに終わる {seen['swapped_past']:,} 回）")
    out.append(f"題名の見張り（数だけ。⚠ にはしない）: ほかの会社の自社株買いかもしれない題名（応募・子会社・親会社・関係会社・関連会社）で、数字を読めた開示 {seen['alien'][0]:,} 件（{seen['alien'][1]:,} 社）")
    names = {"stale": f"①枠ができて {AGE} 営業日を過ぎても、買った分が 0 のまま", "lopsided": "②金額の枠があるのに、金額の累計は 0 のまま、株数の累計だけが進んでいる",
             "blind": "③枠が、決議ではない開示から始まり、その後、累計を 1 度も読めていない", "holed": "④枠が始まった後に、読めない取得状況の開示があり、その後、累計を 1 度も読めていない",
             "alien": "⑤枠が、ほかの会社の自社株買いかもしれない題名の開示から始まった"}
    a, b = seen["early"]
    out.append(f"残りが大きく見えすぎているかもしれない会社（月の終わりの時点。数だけ。⚠ にはしない）: 点数のある 延べ {int(prep.pool.sum()):,} 社（持つ会社 延べ {int(prep.chosen.sum()):,} 社）のうち、"
               + "・".join(f"{names[k]} 延べ {n:,} 社（持つ会社では {c:,} 社）" for k, (n, c, _, _) in seen["held"].items())
               + f"／うち、{EARLY[:4]} 年までの月（点数のある 延べ {a:,} 社・持つ会社 延べ {b:,} 社）では、"
               + "・".join(f"{names[k][0]} {n:,} 社（持つ会社 {c:,} 社）" for k, (_, _, n, c) in seen["held"].items()))
    top = "—" if not np.isfinite(seen["score_max"]) else f"{seen['score_max']:.2f}"
    out.append(f"ありえない値の中身（数だけ）: 取得期間の残りの、いちばん長いもの {max(seen['long_max'], 0):,} 営業日（1 年は {YEAR} 営業日と数える）。残りが 1 年を超える 延べ社のうち、"
               f"最後の 2 回の入れ替えの日のもの {seen['long_last']:,} 社（値段の表より先の日は、暦の平日で数えるので、長めに出る）／点数のいちばん大きい値 {top}")
    lost, firms = seen["dropped"]
    out.append(f"値段の表に無い会社の、自社株買いの開示（{TEXT_FROM[:7]} から。数えていない）: {lost:,} 件（{firms:,} 社）")
    return out + _more_lines(seen, prep)


def _more_lines(seen: dict, prep: Prepared) -> list[str]:
    """3 回目の点検の後に足した行（2026-12-12。数だけ。もとの行の後ろに、この順で出す。もとの行は変えない）。"""
    def kinds(v: tuple) -> str:
        return f"決議 {v[0]:,}・取得状況 {v[1]:,}・ほか {v[2]:,}"

    pool, held = int(prep.pool.sum()), int(prep.chosen.sum())
    wild = dict(zip(("high", "low"), seen["far_wild"]))
    words = {"high": (f"{NEAR[1]:g} 倍より大きい", f"{WILD[1]:g} 倍より大きい"), "low": (f"{NEAR[0]:g} 倍より小さい", f"{WILD[0]:g} 倍より小さい")}
    side = {k: (f"{words[k][0]} {seen['far_' + k]:,} 件（{kinds(seen['far_kinds'][k])}。{seen['far_firms'][k][0]:,} 社の開示・いちばん多い会社 {seen['far_firms'][k][1]:,} 件。"
                f"うち、{words[k][1]} {wild[k]:,} 件）") for k in ("high", "low")}
    gap = seen["gap"]
    out = [(f"枠の金額 ÷ 株数の見張りの内わけ（数だけ。⚠ にはしない）: 金額 ÷ 株数が、その日の値段の {side['high']}／{side['low']}／"
            f"月の終わりの時点: 点数のある 延べ {pool:,} 社（持つ会社 延べ {held:,} 社）のうち、今の枠に金額と株数の両方があり、枠の始まった開示の前の営業日の値段のある "
            f"延べ {gap['both'][0]:,} 社（持つ会社 延べ {gap['both'][1]:,} 社）。そのうち、{words['high'][0]} 延べ {gap['high'][0]:,} 社（持つ会社では {gap['high'][1]:,} 社）・"
            f"{words['low'][0]} 延べ {gap['low'][0]:,} 社（持つ会社では {gap['low'][1]:,} 社）／うち、{EARLY[:4]} 年までの月では、"
            f"{words['high'][0]} {gap['high'][2]:,} 社（持つ会社 {gap['high'][3]:,} 社）・{words['low'][0]} {gap['low'][2]:,} 社（持つ会社 {gap['low'][3]:,} 社）")]
    ends, back = seen["text_end_kinds"], seen["reopened_after"]
    out.append(f"終わりと始まり直しの見張りの内わけ（数だけ。⚠ にはしない）: 本文の言い方だけで「終わり」と読んだ {seen['ended_by_text']:,} 回の、開示の種類: {kinds(ends['all'])}"
               f"（うち、同じ期間の枠で買った分の開示が続いた {seen['went_on']:,} 回: {kinds(ends['went_on'])}）／終わった枠が、同じ期間のまま始まり直した {seen['reopened']:,} 回の、"
               f"その前の終わり方: 同じ期間の、題名の終わり（取得終了・買付終了）{back['title']:,} 回・同じ期間の、本文の言い方だけの終わり {back['text']:,} 回・"
               f"期間の違う終わりの開示 {back['title_wrong'] + back['text_wrong']:,} 回（うち、本文の言い方だけで「終わり」と読んだもの {back['text_wrong']:,} 回）")
    more, by, firms = seen["more"], seen["revived_after"], seen["held_firms"]
    spent, revived, shrunk, bigger, thin, thick = (more[k] for k in ("spent", "revived", "shrunk", "bigger", "thin", "thick"))
    every, rest, strict, both = seen["any"], seen["any_but_stale"], seen["any_strict"], seen["cum_ratio"]
    wrong = tuple(a + b for a, b in zip(by["title_wrong"], by["text_wrong"]))
    order = (*MARKS, "spent", "revived", "shrunk", "bigger", "thin")                                # ①〜⑩ の順
    out.append(f"月の終わりの時点の、足した見張り（残りが大きく見えすぎているかもしれない会社。数だけ。⚠ にはしない）: 点数のある 延べ {pool:,} 社（持つ会社 延べ {held:,} 社）のうち、"
               f"⑥株数の枠は使い切った（累計の株数が、枠の株数の 100 分の {100 / SLACK:.0f} 以上）のに、金額の残りがある 延べ {spent[0]:,} 社（持つ会社では {spent[1]:,} 社）・"
               f"⑦終わった枠が、{SOON} 営業日のうちに、決議ではない開示で、同じ期間のまま始まり直した 延べ {revived[0]:,} 社（持つ会社では {revived[1]:,} 社。その前の終わり方: "
               f"同じ期間の、題名の終わり {by['title'][0]:,} 社（持つ会社 {by['title'][1]:,} 社）・同じ期間の、本文の言い方だけの終わり {by['text'][0]:,} 社（持つ会社 {by['text'][1]:,} 社）・"
               f"期間の違う終わりの開示 {wrong[0]:,} 社（持つ会社 {wrong[1]:,} 社））・"
               f"⑧いちばん新しい開示で、累計が前の開示より小さくなった 延べ {shrunk[0]:,} 社（持つ会社では {shrunk[1]:,} 社）・"
               f"⑨いちばん新しい開示で、その月の分が累計より大きい 延べ {bigger[0]:,} 社（持つ会社では {bigger[1]:,} 社）・"
               f"⑩金額の枠があり、累計の金額 ÷ 累計の株数が、枠の始まりからの値段のいちばん安い日の {NEAR[0]:g} 倍より小さい 延べ {thin[0]:,} 社（持つ会社では {thin[1]:,} 社。"
               f"逆に、いちばん高い日の {NEAR[1]:g} 倍より大きい 延べ {thick[0]:,} 社〈持つ会社では {thick[1]:,} 社〉は、残りが小さく見える向きで、「どれか 1 つでも」には入れない。"
               f"開示ごとに見ると、累計の金額と株数の両方を読めた {both[0]:,} 件のうち、その開示の前の営業日の値段の {NEAR[0]:g} 倍より小さい {both[1]:,} 件・"
               f"{NEAR[1]:g} 倍より大きい {both[2]:,} 件）／"
               f"①〜⑩ と「金額 ÷ 株数が {NEAR[1]:g} 倍より大きい」の、どれか 1 つでも当てはまる 延べ {every[0]:,} 社（持つ会社では {every[1]:,} 社）。"
               f"① だけの会社を除くと 延べ {rest[0]:,} 社（持つ会社では {rest[1]:,} 社）。さらに、⑦ を「同じ期間の、題名の終わり」の後のものだけにすると "
               f"延べ {strict[0]:,} 社（持つ会社では {strict[1]:,} 社）／"
               f"持つ会社の中の、会社の数（同じ会社は、何か月あっても 1 社と数える）: " + "・".join(f"{mark} {firms[k]:,} 社" for mark, k in zip("①②③④⑤⑥⑦⑧⑨⑩", order))
               + f"・金額 ÷ 株数が {NEAR[1]:g} 倍より大きい {firms['gap_high']:,} 社・① だけの会社を除く、どれか 1 つでも {firms['any_but_stale']:,} 社／"
               f"うち、{EARLY[:4]} 年までの月では、"
               f"⑥ {spent[2]:,} 社（持つ会社 {spent[3]:,} 社）・⑦ {revived[2]:,} 社（持つ会社 {revived[3]:,} 社）・⑧ {shrunk[2]:,} 社（持つ会社 {shrunk[3]:,} 社）・"
               f"⑨ {bigger[2]:,} 社（持つ会社 {bigger[3]:,} 社）・⑩ {thin[2]:,} 社（持つ会社 {thin[3]:,} 社）・どれか 1 つでも {every[2]:,} 社（持つ会社 {every[3]:,} 社）・"
               f"① だけの会社を除くと {rest[2]:,} 社（持つ会社 {rest[3]:,} 社）")
    return out


def counts(prep: Prepared) -> pd.DataFrame:
    """年ごとの数: 開示の数と、月ごとの「途中の会社・点数のある会社・持つ会社」（月のまん中）。"""
    d = prep.docs[prep.docs["inside"]]                             # 開示の数は、本文を取ってある期間だけ
    year = pd.to_datetime(d["time"]).dt.year if len(d) else pd.Series([], dtype=int)
    by_doc = pd.DataFrame({"year": year, "decided": (d["kind"] == DECIDED).astype(int), "status": (d["kind"] == STATUS).astype(int),
                           "frame": d["read_frame"].astype(int), "got": d["read_got"].astype(int)}).groupby("year").sum()
    months = pd.DataFrame({"year": prep.index[prep.days].year if len(prep.days) else [], "active": (prep.days_left >= 0).sum(axis=1),
                           "scored": prep.pool.sum(axis=1), "chosen": prep.chosen.sum(axis=1)})
    by_month = months.groupby("year").agg(active=("active", "median"), scored=("scored", "median"), chosen=("chosen", "sum"))
    return by_doc.join(by_month, how="outer").fillna(0).astype(int).rename_axis("year").reset_index()


def spans(index: pd.DatetimeIndex) -> tuple[str, str, int]:
    m = months_of(pd.Series(0.0, index=index), START)
    return (f"{m.index[0]:%Y-%m}" if len(m) else "無い", f"{m.index[-1]:%Y-%m}" if len(m) else "無い", len(m))


def check(disc: pd.DataFrame, read_text: Callable[[str], str | None], close: pd.DataFrame, rawclose: pd.DataFrame, volume: pd.DataFrame,
          splits: pd.DataFrame | None = None, prep: Prepared | None = None) -> tuple[list[str], list[str]]:
    """計算の前の点検: 読めた開示の数・読んだ数字のつじつま・月ごとの会社の数。値動き・成績・判定は出さない。返すのは、見せる行と、⚠ の行。"""
    prep = prepare(disc, read_text, close, rawclose, volume, splits) if prep is None else prep
    got, table, span = reading(prep), counts(prep), spans(prep.index)
    lines = [f"値段: {prep.index[0]:%Y-%m-%d}〜{prep.index[-1]:%Y-%m-%d}・{prep.cc.shape[1]} 銘柄。自社株買いの開示 {len(prep.docs):,} 件", *_reading_lines(got),
             f"{KEY}: {span[0]}〜{span[1]} の {span[2]} か月。持つ会社は、毎月の最後の営業日に、途中で点数のある会社の上位 2 割（5 社以上の月だけ）。延べ {int(prep.chosen.sum()):,} 社",
             "", "| 年 | 決定の開示 | 取得状況の開示 | 枠と期間を読めた | 買った分か累計を読めた | 途中の会社（月のまん中） | 点数のある会社（月のまん中） | 持つ会社（延べ） |", "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r.year} | {r.decided:,} | {r.status:,} | {r.frame:,} | {r.got:,} | {r.active:,} | {r.scored:,} | {r.chosen:,} |" for r in table.itertuples(index=False)]
    told = [f"{name} {sum(w.values()):,} 件（{'・'.join(f'{k} {v:,}' for k, v in w.items())}）" for name, w in got["why"].items() if w]
    if told:
        lines += ["", "読めなかった開示の内わけ（数だけ）: " + "／".join(told)]
    lines += [f"読めなかった数／開示の数（年ごと）・{name}: " + "・".join(f"{y} 年 {a:,}/{b:,}" for y, (a, b) in rows.items()) for name, rows in got["by_year"].items() if rows]
    lines += _watch_lines(watch(prep), prep)
    warns = []
    if got["before_text"]:
        warns.append(f"⚠ {TEXT_FROM[:7]} より前の開示に、本文のあるものが {got['before_text']:,} 件ある（見込みは 0 件。点検の数には入っていないが、状態には効く。指令役が見る）")
    if span[2] < MIN_MONTHS:
        warns.append(f"⚠ {KEY} の月が {span[2]} か月で、{MIN_MONTHS} か月に届かない（判定しないことになる）")
    if got["decided_read"] < READ_MIN * got["decided"] or not got["decided"]:
        warns.append(f"⚠ 決議の開示 {got['decided']:,} 件のうち、枠と期間を読めたのは {got['decided_read']:,} 件（{READ_MIN * 10:.0f} 割に届かない。読み取り方を見直す）")
    if got["status_read"] < READ_MIN * got["status"] or not got["status"]:
        warns.append(f"⚠ 取得状況の開示 {got['status']:,} 件のうち、買った分か累計を読めたのは {got['status_read']:,} 件（{READ_MIN * 10:.0f} 割に届かない。読み取り方を見直す）")
    if got["odd"] > ODD_MAX * got["checked"]:
        warns.append(f"⚠ つじつまが合わない開示が {got['odd']:,} 件ある（枠と累計を読めた {got['checked']:,} 件の、{1 / ODD_MAX:.0f} 件に 1 件より多い。数字の読み違いかもしれない）")
    if got["huge"] + got["long"] > WILD_MAX * got["scored"]:
        warns.append(f"⚠ ありえない値が多い: 点数が 1 を超える（ふだんの売買より多く買うことになる）延べ {got['huge']:,} 社・取得期間の残りが 1 年を超える 延べ {got['long']:,} 社"
                     f"（点数のある延べ {got['scored']:,} 社の、{1 / WILD_MAX:.0f} 社に 1 社より多い。単位や日付の読み違いかもしれない）")
    inside = prep.index[prep.days] >= pd.Timestamp(START) - pd.offsets.MonthBegin(1) if len(prep.days) else np.zeros(0, dtype=bool)
    thin = int(((prep.pool.sum(axis=1) < MIN_NAMES) & inside).sum())
    if thin:
        warns.append(f"⚠ 途中で点数のある会社が {MIN_NAMES} 社に満たない月が {thin} か月ある（その月は何も持たない）")
    lacking, having = int(prep.waiting.sum()), int(prep.pool.sum())
    if lacking > ADV_MISSING * max(lacking + having, 1):
        warns.append(f"⚠ 売買代金が無くて点数を作れない会社が、延べ {lacking:,} 社ある（作れたのは {having:,} 社）。出来高の表が古いか足りない（./cfd agents buyback --fetch で取り直す）")
    return lines, warns


# --------------------------------------------------------------------------- 報告
def _pct(x: float, digits: int = 1) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x * 100:+.{digits}f}%"


def _num(x: float, digits: int = 2) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x:.{digits}f}"


def report(r: dict) -> str:
    """報告（markdown）。1 章が判定。"""
    j, c, got = r[KEY], r["chance"], r["reading"]
    span = f"{j['start']:%Y-%m}〜{j['end']:%Y-%m}" if j["start"] is not None else "—"
    out = ["# 自社株買いの「残り」J14（docs/buyback.md。事前登録の案 2026-12-01）", "",
           "**今残っている会社（生き残った会社）だけの検証で、結果は参考の扱い。どの結果でも、お金は入れない。計算は 1 回だけ。**", "",
           "## 1. 判定（「1 回目として」）", "",
           "| 記号 | 期間 | 月の数 | 持った会社（延べ） | 差（年率・コストの後） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 判定 | 参考: 通し番号で数えた場合 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|",
           (f"| {NAME} | {span} | {j['n']} | {j['picks']:,} | {_pct(j['mean'] * 12)} | {_pct(j['mean1'] * 12)} | {_pct(j['mean2'] * 12)} | {_num(j['t'])} | {_num(j['t2'])} | "
            f"{_num(j['placebo'], 1)}% | **{j['verdict']}** | {j['verdict_ref']} |"), "",
           ("- 条件: ①前半・後半とも平均がプラス ②後半だけで t 値 1.65 以上 ③全期間の t 値 1.65 以上 ④自社株買いの途中の会社からでたらめに選ぶより良い割合 95% 以上。"
            "「使えそう」＝ 4 つとも。「まだ判断できない」＝ ①③④ を満たし ② に届かない。それ以外は「使えない」"),
           f"- 参考の列（判定ではない）: ③ の線を、通し番号 {TRIALS} 個の基準 {THRESHOLD:.3f} にしたもの",
           (f"- **偶然でもいくつ通るか**（判定は変えない）: 条件 ①〜③ を本物で満たしたのは {c['real']} つ。月ごとの符号をでたらめに入れ替えると、"
            f"通る割合は {_num(c['any'] * 100, 1)}%"),
           f"- コストの前の差（年率）: {_pct(j['gross'] * 12)}。コストを往復 {COST_LOW * 100:.2f}% としたとき: {_pct(j['low'] * 12)}（判定は {COST * 100:.2f}% のまま）",
           "", "## 2. 参考（判定しない。ここから良いものを選んで作り直さない）", "", "全銘柄の平均との差（年率・コストの前）:", ""]
    out += [f"- {k}: {_pct(v * 12)}" for k, v in r["extras"].items()]
    out += ["", "## 3. データの数", "", *[f"- {line}" for line in _reading_lines(got)],
            "", "| 年 | 決定の開示 | 取得状況の開示 | 枠と期間を読めた | 買った分か累計を読めた | 途中の会社（月のまん中） | 点数のある会社（月のまん中） | 持つ会社（延べ） |", "|---|---|---|---|---|---|---|---|"]
    out += [f"| {x.year} | {x.decided:,} | {x.status:,} | {x.frame:,} | {x.got:,} | {x.active:,} | {x.scored:,} | {x.chosen:,} |" for x in r["counts"].itertuples(index=False)]
    out += ["", "## 4. 決まり（docs/buyback.md の要約）", "",
            "- 題名の分類が「自己株式の取得（決定）」「自己株式の取得状況・終了」の開示（訂正を除く）の本文から、上限の金額・上限の株数・取得期間・その月の分・累計・終わりを読む",
            f"- 点数 ＝ 残りの金額 ÷ 取得期間の残りの営業日数 ÷ 直近 {ADV_DAYS} 営業日の 1 日の売買代金の平均。残りが {MIN_LEFT} 営業日に満たない会社は、途中とみなさない",
            f"- 毎月の最後の営業日（13:00 までの開示）に、点数の上位 20% を等分で持つ（点数のある会社が 5 社以上の月だけ）。コストは往復 {COST * 100:.2f}%。{START[:7]} から", ""]
    return "\n".join(out)
