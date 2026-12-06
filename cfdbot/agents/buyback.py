"""自社株買いの「残り」J14（docs/buyback.md。事前登録の案 2026-12-01。通し番号は 107 の見当）。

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
from dataclasses import dataclass, replace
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
TOP, MIN_NAMES = E.IR_TOP, E.IR_MIN  # 上位 20%・点数のある会社が 5 社以上の月だけ
MIN_LEFT = 20                        # 取得期間の残りが、これより少ない営業日の会社は、途中とみなさない（残りを買い切らないことが多く、割り算の値も暴れる）
ADV_DAYS, ADV_MIN = 20, 10           # 直近 20 営業日の売買代金の平均（10 日以上そろうとき）
COST, COST_LOW = E.COST, 0.0002
PLACEBO, FLIPS, SEED = 300, 10_000, 20261202
TRIALS = 107                         # 参考の列だけが使う通し番号
THRESHOLD = expected_max_z(TRIALS)   # 参考の列の全期間の線 2.554
READ_MIN = 0.8                       # 点検: 数字を読めた開示がこの割合に届かなければ ⚠
ADV_MISSING = 0.2                    # 点検: 売買代金が無くて点数を作れない会社が、この割合を超えたら ⚠
ODD_MAX = 0.05                       # 点検: つじつまの合わない開示（その月の分 > 累計・累計 > 枠）が、この割合を超えたら ⚠
WILD_MAX = 0.02                      # 点検: ありえない値（点数が 1 を超える・残りが 1 年を超える）が、点数のある会社のこの割合を超えたら ⚠
YEAR = 260                           # 1 年の営業日（取得期間は、法律で 1 年まで）
SLACK = 1.01                         # つじつまを見るときの、端数のゆとり
SHOWN = 10                           # 点検: 読めなかった開示を、いくつまで見せるか
EXCERPT = 160                        # 読めなかった開示の本文を、何字まで見せるか（画面だけ。文書に書き写さない）
MARKER = Path("data") / "agents" / "J14_DONE.json"   # 1 回だけの印（リポジトリの根から）
RESULT: dict = {}                    # 1 回計算して docs/buyback.md に書いたら、ここにも書く（{"date":…, "verdict": …, "trials": …}）。
#                                      書いてあれば、印のファイルが無い別の機械でも動かさない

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
        if "上限" in m.group(1) or "上限" in s[m.end():m.end() + _NEAR]:
            f.cap_yen = value                                      # いくつもあれば最後（変更の開示では、変更の後）
        elif "累計" in s[max(0, m.start() - _BACK):m.start()]:
            f.cum_yen = value
        elif f.got_yen is None:
            f.got_yen = value
    for m in _SHARE.finditer(s):
        number = _number(m.group(3))
        if number is None:
            continue
        value, label = number * _UNIT[m.group(4)], m.group(1)
        planned = any(word in label for word in _PLANNED)
        if "上限" in m.group(2) or "上限" in s[m.end():m.end() + _NEAR] or planned:
            f.cap_shares = value
        elif "累計" in s[max(0, m.start() - _BACK):m.start()]:
            f.cum_shares = value
        elif f.got_shares is None:
            f.got_shares = value
    ends = []
    for k in (m.start() for m in re.finditer(_PERIOD, s)):
        found = _dates(s[k:k + _WINDOW])
        if len(found) >= 2 and found[1] >= found[0]:
            ends.append(found[1])
    f.end = max(ends) if ends else None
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


def month_ends(index: pd.DatetimeIndex) -> np.ndarray:
    """毎月の最後の営業日の位置（START の前の月から）。"""
    if not len(index):
        return np.zeros(0, dtype=int)
    last = np.flatnonzero(np.r_[index.month[1:] != index.month[:-1], True])
    first = index.searchsorted(pd.Timestamp(START))
    return last[last >= max(first - 1, 0)] if first > 0 else last


def _excerpt(text: str | None) -> str:
    """読めなかった開示の、数字のありそうな所（無ければ頭）を EXCERPT 字。"""
    t = tidy(text)
    m = re.search(_YEN_LABEL + "|" + _PERIOD + "|累計", t)
    k = max(m.start() - 20, 0) if m else 0
    return t[k:k + EXCERPT]


def _documents(disc: pd.DataFrame, read_text: Callable[[str], str | None], index: pd.DatetimeIndex, columns) -> pd.DataFrame:
    """自社株買いの開示（訂正を除く）と、そこから読めた数字。"""
    kind = disc["title"].map(E.keyword_of)
    d = disc[kind.isin((DECIDED, STATUS)) & disc["ticker"].isin(set(columns))].copy()
    d["kind"] = kind[d.index]
    d = d.sort_values(["time", "id"], kind="stable").reset_index(drop=True)
    d["pos"] = E.decision_pos(d["time"], index) if len(d) else []
    texts = [read_text(i) for i in d["id"]]
    facts = [read(t, x) for t, x in zip(d["title"], texts)]
    d["facts"] = facts
    d["has_text"] = [bool(x) for x in texts]
    d["resolution"] = [f.decided for f in facts] & (d["kind"] == DECIDED).to_numpy()   # 決議を知らせる開示（題名に「決定」「係る事項」）
    d["read_frame"] = [f.has_cap and f.end is not None for f in facts]          # 枠と期間を読めた
    d["read_got"] = [f.has_got for f in facts]                                  # その月の分か、累計を読めた
    d["checked"] = [f.cum_yen is not None and f.cap_yen is not None for f in facts]   # つじつまを見られる開示
    d["odd"] = [bool(c and (f.cum_yen > f.cap_yen * SLACK or (f.got_yen is not None and f.got_yen > f.cum_yen * SLACK)))
                for c, f in zip(d["checked"], facts)]                           # その月の分 > 累計、または 累計 > 枠
    missed = (d["resolution"] & ~d["read_frame"]) | ((d["kind"] == STATUS) & ~d["read_got"])
    d["excerpt"] = [_excerpt(x) if miss else "" for x, miss in zip(texts, missed)]
    d["missed"] = missed
    return d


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
    return Prepared(days, score, alt, left, E.top_k(score, TOP, MIN_NAMES) & pool, pool, waiting, docs, cc, index)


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
    d = prep.docs
    res, status = d[d["resolution"]], d[d["kind"] == STATUS]
    scored = prep.score[np.isfinite(prep.score)]
    return {"decided": len(res), "decided_read": int(res["read_frame"].sum()), "status": len(status), "status_read": int(status["read_got"].sum()),
            "others": int(((d["kind"] == DECIDED) & ~d["resolution"]).sum()), "no_text": int((~d["has_text"]).sum()),
            "checked": int(d["checked"].sum()), "odd": int(d["odd"].sum()), "scored": len(scored),
            "mid": float(np.median(scored)) if len(scored) else np.nan, "edge": float(np.quantile(scored, 1 - TOP)) if len(scored) else np.nan,
            "huge": int((scored > 1).sum()), "long": int((prep.days_left > YEAR).sum()),
            "missed": [f"{r.id}「{r.title}」" for r in d[d["missed"]].head(SHOWN).itertuples(index=False)]}


def examples(prep: Prepared, shown: int = SHOWN) -> list[str]:
    """読めなかった開示の例（題名と、本文の数字のありそうな所）。読み取り方を直すための材料で、画面に見せるだけ（文書に書き写さない）。"""
    d = prep.docs
    return [f"{r.id}「{r.title}」: {r.excerpt or '（本文が無い）'}" for r in d[d["missed"]].head(shown).itertuples(index=False)]


def _reading_lines(got: dict) -> list[str]:
    return [(f"決議の開示（題名に「決定」「係る事項」）{got['decided']:,} 件のうち、枠と期間を読めた {got['decided_read']:,} 件。取得状況の開示 {got['status']:,} 件のうち、"
             f"買った分か累計を読めた {got['status_read']:,} 件。ほか（立会外の買い付けの知らせ・公開買付けなど）{got['others']:,} 件。本文の無い開示 {got['no_text']:,} 件"),
            (f"枠と累計の両方を読めた開示 {got['checked']:,} 件のうち、つじつまが合わない（その月の分が累計より大きい・累計が枠より大きい）もの {got['odd']:,} 件"),
            (f"点数（会社が毎日、ふだんの売買の何倍を買う見込みか）: 延べ {got['scored']:,} 社。まん中 {_num(got['mid'], 3)}・上位 2 割の境 {_num(got['edge'], 3)}。"
             f"1 を超える（ふだんの売買より多く買うことになる）延べ {got['huge']:,} 社・取得期間の残りが 1 年を超える 延べ {got['long']:,} 社")]


def counts(prep: Prepared) -> pd.DataFrame:
    """年ごとの数: 開示の数と、月ごとの「途中の会社・点数のある会社・持つ会社」（月のまん中）。"""
    d = prep.docs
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
    if got["missed"]:
        lines += ["", "読めなかった開示の例（題名だけ）: " + "／".join(got["missed"])]
    warns = []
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
        warns.append(f"⚠ 売買代金が無くて点数を作れない会社が、延べ {lacking:,} 社ある（作れたのは {having:,} 社）。出来高の表が古いか足りない（./cfd agents extra --fetch で取り直す）")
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
