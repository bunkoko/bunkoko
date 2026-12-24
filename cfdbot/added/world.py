"""足す検証の材料をまとめる所: 月末の一覧・対象の会社・月の区切り・印に使う値動き・順位（docs/jquants_added.md 1.1・1.2・2 章の頭）。

番号ごとの選び方（picks.py・picks_extra.py）は、ここの World だけを見る。選ぶ日 s の夜の印は、s までの行だけから作る。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path

import numpy as np
import pandas as pd

from .. import jquants as J
from .. import survivorship as S
from . import company as C
from . import prices as P

FINANCE = (7050, 7100, 7150, 7200)          # 銀行・証券と商品先物・保険・その他金融（1.2 の (b)）
OTHERS = 9999                               # 業種「その他」。33 業種の 1 つではないので、業種どうしをくらべる所（18・24）では、業種とみなさない
WINDOW, TRADED, MEDIAN = 60, 55, 30e6       # 売買しやすさ: 60 営業日のうち 55 日以上に売買・1 日の売買代金のまん中が 3,000 万円以上（1.2 の (c)）
YEAR, YEAR_LEAST = 245, 200                 # 1 年の値動きの散らばり（9・22・38・39）: 直近 245 営業日のうち 200 日以上
SMALL, ALL = "small", "all"                 # 大きさ（1.2 の (a)）
ROUND, TINY = 0.02, 1e-6                    # 株の数え方を戻した配当の、丸めの違い（1.4）・小数の誤差
UNKNOWN, OUTSIDE = 0, 4                     # 規模の番号: 1〜3 ＝ Core30・Large70・Mid400、4 ＝ TOPIX500 の外、0 ＝ 一覧に無い・知らない名前
NOT_COMPANIES = ("83010", "84210")          # 株の市場の一覧に入っているが、会社の株ではないもの（日本銀行の出資証券・信金中央金庫の優先出資証券）
LISTED = {"code": ("Code", "LocalCode"), "scale": ("ScaleCat", "ScaleCategory"), "market": ("Mkt", "MarketCode"),
          "sector": ("S33", "Sector33Code"), "sector_name": ("S33Nm", "Sector33CodeName"), "name": ("CoName", "CompanyName")}


# --------------------------------------------------------------------------- 月末の一覧
def read_lists(root: Path, plan: str) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """月末の一覧（S.month_lists に、業種のコードと名前・会社名を足したもの）。行の日付が指定と違う一覧は使わない（2 つ目の返り値に日を入れる）。"""
    root, out, skipped = Path(root), {}, []
    for day in S.plan_days(J.load_state(root), "master", plan):
        df = J.read_day(root, "master", day)
        names = [str(c) for c in df.columns]
        fld = {k: J.pick(names, *v) for k, v in LISTED.items()}
        miss = [LISTED[k][0] for k, v in fld.items() if v is None]
        if miss:
            raise J.Stop(f"{day} の一覧に、足す検証に要る項目が無い: {'・'.join(miss)}（ある項目: {'、'.join(names)}）")
        date = J.pick(names, "Date")
        if date and (df[date].astype(str).str.slice(0, 10) != day).any():
            skipped.append(day)
            continue
        out[day] = pd.DataFrame({k: df[v].fillna("").astype(str) for k, v in fld.items()})
    return out, skipped


def ordinary(codes) -> np.ndarray:
    """会社の、ふつうの株か。コードの 5 桁目が 0 でないものは、同じ会社の別の証券（優先株などの種類株・新株）。"""
    s = pd.Series(codes, dtype=object).astype(str)
    return ((s.str.slice(4) == "0") & ~s.isin(NOT_COMPANIES)).to_numpy()


def _by_value(s: pd.Series, fn: Callable[[pd.Series], pd.Series]) -> np.ndarray:
    """同じ文字の行をまとめて、fn を 1 回だけ当てる（区分やコードは、種類が少ない）。"""
    at, kinds = pd.factorize(s)
    return fn(pd.Series(kinds, dtype=object)).to_numpy(dtype=np.int64)[at]


class Lists:
    """月末の一覧を、一覧 × 会社の表にしたもの。"""

    def __init__(self, frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex, codes: pd.Index):
        self.days = sorted(frames)
        self.months = pd.PeriodIndex(pd.to_datetime(self.days), freq="M").asi8
        shape = (len(self.days), len(codes))
        self.size, self.market, self.sector = np.zeros(shape, np.int8), np.zeros(shape, np.int16), np.zeros(shape, np.int16)
        self.name, self.listed = np.full(shape, "", dtype=object), np.zeros(shape, dtype=bool)
        self.sized = np.zeros(shape, dtype=bool)                                  # 規模の区分が付いている（TOPIX に入っている）
        if self.days:
            rows = pd.concat([frames[day].assign(k=k) for k, day in enumerate(self.days)], ignore_index=True)
            at = codes.get_indexer(rows["code"])
            rows, j = rows[at >= 0], at[at >= 0]
            k = rows["k"].to_numpy()
            number = lambda s: pd.to_numeric(S.market_code(s), errors="coerce").fillna(0)
            place = {name: i + 1 for i, name in enumerate(S.TOPIX500)}
            self.size[k, j] = _by_value(rows["scale"], lambda s: s.map(place).fillna(0).where(~S.small_scale(s), OUTSIDE))
            self.market[k, j], self.sector[k, j] = _by_value(rows["market"], number), _by_value(rows["sector"], number)
            self.name[k, j], self.listed[k, j] = rows["name"].to_numpy(dtype=object), True
            self.sized[k, j] = rows["scale"].str.startswith("TOPIX").to_numpy()
        self.stock = np.isin(self.market, [int(c) for c in S.STOCK_MARKETS]) & ordinary(codes)
        per = index.to_period("M").asi8
        self.use = np.searchsorted(self.months, per, side="left") - 1             # 買う日 b に使う一覧 ＝ b の月より前の、いちばん新しいもの

    def of(self, month: int) -> int:
        """その月の一覧の番号（無ければ −1）。"""
        k = int(np.searchsorted(self.months, month))
        return k if k < len(self.months) and self.months[k] == month else -1


# --------------------------------------------------------------------------- 材料
@dataclass
class World:
    """選び方が使う表（日 × 会社）。値段は、分割・併合を直したもの。配当は入れない（入れた値打ちは prices）。"""

    index: pd.DatetimeIndex
    codes: pd.Index
    open: np.ndarray
    close: np.ndarray
    held: np.ndarray                        # 値段の無い日は、最後の終値（60 営業日まで）
    spell: np.ndarray                       # その日の会社が、続けて値段を付け始めた行（同じコードの、前の会社と取り違えないため）
    high: np.ndarray
    low: np.ndarray
    value: np.ndarray                       # 売買代金（売買の無い日は 0 円）
    volume: np.ndarray                      # 売買の量（株。無い日は 0）
    lists: Lists
    company: C.Company
    prices: P.Prices
    special: pd.DataFrame | None = None     # 特別・記念の配当（code・ex_date・amount。配当金の表から。JM-10 の参考の列だけが使う）
    more: Callable[[str], Iterable[pd.DataFrame]] | None = None                   # 別に取るデータの読み方（extra.KINDS の名前 → 頼んだ日ごとの表。文字のまま）
    month: np.ndarray = field(init=False)   # 行 → 月の通し番号
    _made: dict[Callable, object] = field(default_factory=dict)                   # once で作った表
    _line: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    _spread: dict[int, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.month = self.index.to_period("M").asi8

    # 別に取るデータ（JM-4〜6・15・26〜33・37）
    def pieces(self, name: str) -> Iterator[pd.DataFrame]:
        """頼んだ日ごとの表（文字のまま）。取っていなければ、1 つも無い。"""
        return iter(()) if self.more is None else iter(self.more(name))

    def whole(self, name: str, *cols: str) -> pd.DataFrame:
        """1 つにつないだ表の、cols の列（空は ""）。"""
        parts = [t[list(cols)] for t in self.pieces(name)]
        return (pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=list(cols), dtype=object)).fillna("")

    # 月
    def first(self, month) -> int:
        """その月の、最初の営業日の行（データより後の月なら、行の数）。month は、月の通し番号か "2009-06"。"""
        return int(np.searchsorted(self.month, _month(month)))

    def last(self, month) -> int:
        return self.first(_month(month) + 1) - 1

    def ends(self, since: str, until: str | None = None, months: Iterable[int] = range(1, 13)) -> list[int]:
        """選ぶ日 s ＝ その月の最後の営業日。次の営業日（買う日）がデータにある月だけ。"""
        lo, hi = _month(since), int(self.month[-1]) - 1 if until is None else min(_month(until), int(self.month[-1]) - 1)
        months = set(months)
        return [self.last(m) for m in range(max(lo, int(self.month[0])), hi + 1) if m % 12 + 1 in months]

    # 対象の会社（1.2）
    def line(self, b: int) -> tuple[np.ndarray, np.ndarray]:
        """b の前の 60 営業日の、1 日の売買代金のまん中と、売買のあった日の数。60 日に足りなければ、どちらも 0。"""
        if b not in self._line:
            v = self.value[max(b - WINDOW, 0):b]
            zero = np.zeros(len(self.codes), dtype=np.float32)
            self._line[b] = (np.median(v, axis=0), (v > 0).sum(axis=0).astype(np.uint8)) if len(v) == WINDOW else (zero, zero)
        return self._line[b]

    def member(self, b: int, size: str, finance: bool = True) -> np.ndarray:
        """大きさ・市場・業種が当てはまる会社（1.2 の (a)・(b)）。b の月より前の、いちばん新しい月末の一覧で見る。"""
        k = self.lists.use[b]
        if k < 0:
            return np.zeros(len(self.codes), dtype=bool)
        on = self.lists.stock[k] & ((self.lists.size[k] == OUTSIDE) if size == SMALL else (self.lists.size[k] != UNKNOWN))
        return on if finance else on & ~np.isin(self.lists.sector[k], FINANCE)

    def target(self, b: int, size: str, finance: bool = True, median: float = MEDIAN, traded: int = TRADED) -> np.ndarray:
        """b の朝に買う分を、その前の夜に選ぶときの、対象の会社（1.2 の (a)〜(c)）。"""
        mid, days = self.line(b)
        return self.member(b, size, finance) & (mid >= median) & (days >= traded)

    # 印に使う値動き（1.5: 分割を直した終値どうしの比。配当は入れない）
    def change(self, a: int, t: int, exact: bool = False) -> np.ndarray:
        """a の引けから t の引けまでの値動き。間に、別の会社に替わっていれば欠け。exact ＝ どちらの日にも、本当に値段がある会社だけ。"""
        if a < 0:
            return np.full(len(self.codes), np.nan)
        ok = (self.spell[t] >= 0) & (self.spell[t] <= a)
        if exact:
            ok &= np.isfinite(self.close[a]) & np.isfinite(self.close[t])
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(ok, self.held[t] / self.held[a] - 1, np.nan)

    def moves(self, s: int, days: int) -> np.ndarray:
        """s までの days 営業日の、1 日の値動き（値段の無い日は欠け。次に値段の付いた日が、まとめて受ける）。"""
        a = max(s - days + 1, 1)
        with np.errstate(divide="ignore", invalid="ignore"):
            return self.close[a:s + 1] / self.held[a - 1:s] - 1

    def spread(self, s: int, days: int = YEAR, least: int = YEAR_LEAST) -> np.ndarray:
        """直近 days 営業日の、1 日の値動きの散らばり（値動きが least 日以上ある会社だけ）。"""
        if (s, days) not in self._spread:
            self._spread[(s, days)] = scatter(self.moves(s, days), least)
        return self._spread[(s, days)]


def once(make: Callable[[World], object]) -> Callable[[World], object]:
    """重い表を作る関数に付ける。World ごとに 1 回だけ作って、使い回す（中身は、書き換えない）。"""
    @wraps(make)
    def get(w: World):
        if make not in w._made:
            w._made[make] = make(w)
        return w._made[make]
    return get


def _month(m) -> int:
    return int(m) if isinstance(m, (int, np.integer)) else pd.Period(m, "M").ordinal


def scatter(x: np.ndarray, least: int) -> np.ndarray:
    """列ごとの標準偏差（n − 1 で割る）。値が least 個に満たない列は欠け。"""
    on = np.isfinite(x)
    n = on.sum(axis=0)
    ok = n >= max(least, 2)
    mean = np.where(on, x, 0.0).sum(axis=0) / np.maximum(n, 1)
    square = np.where(on, x - mean, 0.0) ** 2
    return np.where(ok, np.sqrt(square.sum(axis=0) / np.maximum(n - 1, 1)), np.nan)


def build(panel: S.Panel, extra: P.Extra, lists: dict[str, pd.DataFrame], company: C.Company, prices: P.Prices,
          adjusted: tuple[pd.DataFrame, pd.DataFrame] | None = None) -> World:
    """取ったファイルの表から作る。adjusted ＝ 調整後の始値・終値（S.adjusted。渡さなければ panel のもの）。"""
    open_, close = adjusted or (panel.open, panel.close)
    raw = panel.raw.to_numpy(dtype=float)
    c = close.to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        scale = c / raw                                                           # その日の値段を、今の株の数え方に直す倍率
        volume = np.nan_to_num(panel.volume.to_numpy(dtype=float) / scale, nan=0.0, posinf=0.0).astype(np.float32)
    return World(index=close.index, codes=close.columns, open=open_.to_numpy(dtype=float), close=c, held=close.ffill(limit=S.GAP).to_numpy(dtype=float),
                 spell=S.spell_starts(close).astype(np.int32), high=(extra.high * scale).astype(np.float32), low=(extra.low * scale).astype(np.float32),
                 value=np.nan_to_num(panel.value.to_numpy(dtype=np.float32)), volume=volume, lists=Lists(lists, close.index, close.columns),
                 company=company, prices=prices)


# --------------------------------------------------------------------------- 順位（2 章の頭）
def place(x: np.ndarray, on: np.ndarray) -> np.ndarray:
    """on の会社の中の順位を、0〜1 の位置（（順位 − 0.5）÷ 社数。大きいほど良い）に直す。同じ値は平均の順位。値の無い会社は欠け。"""
    out, i = np.full(len(x), np.nan), np.flatnonzero(on & ~np.isnan(x))
    if len(i):
        _, where, many = np.unique(x[i], return_inverse=True, return_counts=True)
        out[i] = (np.cumsum(many) - many / 2)[where] / len(i)                     # 平均の順位 − 0.5 ＝ 下にいる数 ＋ 同じ値の数の半分
    return out


def mean_place(marks: np.ndarray, on: np.ndarray) -> np.ndarray:
    """印（印 × 会社）ごとの位置の平均。無い印は、数に入れない。足す順番の誤差で同点が割れないように、小さな端数は落とす。"""
    got = np.array([place(x, on) for x in marks])
    have = np.isfinite(got)
    return np.where(have.any(axis=0), np.round(np.where(have, got, 0.0).sum(axis=0) / np.maximum(have.sum(axis=0), 1), 12), np.nan)


def share(n: int, percent: int) -> int:
    """n の percent %（四捨五入）。"""
    return (int(n) * percent + 50) // 100


def order(score: np.ndarray, on: np.ndarray, low: bool = False) -> np.ndarray:
    """on の会社の番号を、点数の高い（low なら低い）順に。同点は、会社のコードの小さい順（列は、コードの順に並んでいる）。"""
    i = np.flatnonzero(on)
    return i[np.argsort(score[i] if low else -score[i], kind="stable")]


def mask(cols: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros(n, dtype=bool)
    out[cols] = True
    return out


def top(score: np.ndarray, on: np.ndarray, k: int, low: bool = False) -> np.ndarray:
    """on の中で、点数の高い（low なら低い）ほうから k 社。"""
    return mask(order(score, on, low)[:k], len(on))


def sell_line(score: np.ndarray, pool: np.ndarray, held: np.ndarray | None, size: int = 20, keep: int = 40) -> np.ndarray:
    """売る線（1.6）: 持つ数 ＝ 仲間の size %。前の月から持っている会社は、上位 keep % にある間は残し、空いた数だけ、点数の高い順に入れる。"""
    n = int(pool.sum())
    want, best = share(n, size), order(score, pool)
    old = np.zeros(len(pool), dtype=bool) if held is None else held
    line = best[:share(n, keep)]
    stay = line[old[line]][:want]
    fresh = best[~old[best]][:want - len(stay)]
    return mask(np.concatenate([stay, fresh]), len(pool))

