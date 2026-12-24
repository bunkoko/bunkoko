"""取ったファイルから、足す検証の材料（World）と、点検・参考の列だけが使う表を作る（docs/jquants_added.md 1 章・1.9・5 章）。

値段・一覧・財務・配当金を読んで並べるだけで、選ばない・成績を出さない。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .. import dividends as V
from .. import jquants as J
from .. import survivorship as S
from . import company as C
from . import extra as E
from . import holdings as H
from . import payouts as D
from . import prices as P
from . import world as W

PAID_FROM = pd.Timestamp("2013-02-01")      # J-Quants の配当金の表があるのは、2013-02 から（1.9 の 7・5 章）
PARTS = ("CommDivRate", "SpecDivRate")      # 配当金の表の、記念・特別の配当の欄（分けて書いてあるのは 2022-06 から。JM-10 の参考の列）
FUND, NIKKEI = "1306.T", "1321.T"           # TOPIX に連動する投資信託（1.9 の 2 と JM-29）・日経平均に連動する投資信託（JM-37）
# 投資信託の、J-Quants のコード・決算の日・分配金（年 → 1 口あたりの円。運用会社の公表。分割の前の年は、分割の前の 1 口あたり。docs/jquants_added.md 11 章の 2026-12-25）
FUNDS = {FUND: ("13060", "07-10", {2008: 19.44, 2009: 18.8, 2010: 16.1, 2011: 20.7, 2012: 15.1, 2013: 19.4, 2014: 20.6, 2015: 23.0, 2016: 27.3, 2017: 26.0, 2018: 30.5, 2019: 33.3,
                                   2020: 32.9, 2021: 36.6, 2022: 46.4, 2023: 52.1, 2024: 57.9, 2025: 69.5, 2026: 7.9}),
         NIKKEI: ("13210", "07-08", {2013: 187, 2014: 199, 2015: 230, 2016: 269, 2017: 286, 2018: 350, 2019: 409, 2020: 389, 2021: 365, 2022: 497, 2023: 576, 2024: 617,
                                     2025: 723, 2026: 812})}
VARIANTS = {"wide": "±30% にそろえない", "last": "上場をやめる前の 5 営業日を除く", "plain": "配当を入れない", "paid": "2013-02 から配当金の表を使う", "close": "引けの値段で売り買い"}
Log = Callable[[str], None]


@dataclass
class Ready:
    root: Path
    plan: str
    w: W.World
    panel: S.Panel                          # 使う会社だけの日足（参考の列の値打ちを作り直すときに使う）
    extra: P.Extra
    adjusted: tuple[pd.DataFrame, pd.DataFrame]
    own: pd.DataFrame                       # 決算短信から作った配当の表（儲けの数え方が使う）
    own_counts: dict[str, int]
    paid: pd.DataFrame | None               # J-Quants の配当金の表（点検と参考の列だけが使う）
    frames: dict[str, pd.DataFrame]         # 月末の一覧
    skipped: list[str]                      # 行の日付が違って、使わなかった一覧
    info: dict                              # S.adjusted の、分割・併合の確かめ
    lines: list[str]                        # 読んだときの、数と名前
    gaps: dict[str, str] = field(default_factory=dict)                            # 別に取るデータの、取り始めた種類 → 足りない分のことば（そろっていれば ""）
    funds: dict[str, Fund] = field(default_factory=dict)                          # 投資信託の値打ち（日足に無ければ、入っていない）
    yahoo: pd.DataFrame | None = None                                             # 手元の Yahoo の配当（大きい会社だけ。点検で見くらべるだけ）

    def variant(self, name: str) -> P.Prices:
        """参考の列のための、数え方を 1 つだけ変えた値打ちの表（VARIANTS）。"""
        div = {"plain": None, "paid": self.mixed()}.get(name, self.own)
        kw = {"wide": {"clip": None}, "last": {"drop_last": 5}, "close": {"at": "close"}}.get(name, {})
        return P.of(self.panel, self.extra, div, self.adjusted, **kw)

    def mixed(self) -> pd.DataFrame | None:
        """2013-01 までは自分で作った表・2013-02 からは配当金の表（無ければ None）。"""
        if self.paid is None:
            return None
        early, late = self.own["ex_date"] < PAID_FROM, self.paid["ex_date"] >= PAID_FROM
        return pd.concat([self.own.loc[early, ["code", "ex_date", "amount"]], self.paid[late]], ignore_index=True)


def stocks(frames: dict[str, pd.DataFrame]) -> set[str]:
    """月末の一覧のどれかで、株の市場にいた会社のコード。"""
    out: set[str] = set()
    for df in frames.values():
        out |= set(df.loc[S.market_code(df["market"]).isin(S.STOCK_MARKETS), "code"])
    return out


def paid(root: Path, plan: str, log: Log | None = None) -> tuple[pd.DataFrame | None, pd.DataFrame | None, list[str]]:
    """配当金の表（code・ex_date・amount）と、記念・特別の分だけの通知（それが 1 つでもある会社の行。金額は、その分だけ。無ければ None）・出す行。

    通知は、後で直したり、取り消したりした分も残す（その日の夜に、何が知らされていたかを見るため）。取っていない・要る項目が無いときは、どちらも None。
    """
    days, parts, extra = S.plan_days(J.load_state(root), V.KIND, plan), [], []
    if not days:
        return None, None, ["- 配当金のデータ: 取っていない（配当の金額の見くらべと、参考の列の 1 つは、作れない）"]
    for i, day in enumerate(days):
        raw = pd.read_csv(J.day_file(root, V.KIND, day), dtype=str, compression="gzip")
        names = V.resolve(raw.columns)
        lost = [V.LABELS[k] for k in V.MUST if names[k] is None]
        if lost:
            return None, None, [f"- 配当金のデータ: {day} の分に、要る項目が無い（{'・'.join(lost)}。ある項目: {'、'.join(map(str, raw.columns))}）。使わない"]
        t = V.rows(raw, day, names)
        parts.append(t)
        extra.append(t.assign(amount=sum((pd.to_numeric(raw[c], errors="coerce").fillna(0.0) for c in PARTS if c in raw), pd.Series(0.0, index=raw.index))))
        if log and (i + 1) % 1000 == 0:
            log(f"  配当金を読んでいる… {i + 1:,}/{len(days):,} 日")
    told = pd.concat(extra, ignore_index=True)
    whole, special = _positive(pd.concat(parts, ignore_index=True)), _positive(told)
    told = told[told["code"].isin(set(told.loc[told["amount"] > 0, "code"]))].reset_index(drop=True)
    return whole, told if len(told) else None, [f"- 配当金のデータ: {len(days):,} 日分・配当 {len(whole):,} 件（うち、記念・特別の分が書いてあるもの {len(special):,} 件）"]


def _positive(t: pd.DataFrame) -> pd.DataFrame:
    div, _ = V.table(t)
    return div.loc[div["amount"] > 0, ["code", "ex_date", "amount"]].reset_index(drop=True)


def yahoo(root: Path) -> pd.DataFrame | None:
    """手元の Yahoo の配当の表（stocks_study が書く。code・ex_date・amount）。額は、後の分割で直してある。無いか、要る列が無ければ None。"""
    path = Path(root).parent / "stocks" / "jp_div.csv"
    t = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame()
    if not {"date", "ticker", "amount"} <= set(t.columns):
        return None
    return pd.DataFrame({"code": t["ticker"].str.removesuffix(".T") + "0", "ex_date": pd.to_datetime(t["date"], format="ISO8601", errors="coerce"),
                         "amount": pd.to_numeric(t["amount"], errors="coerce")}).dropna(ignore_index=True)


def prepare(root: Path = J.DATA_DIR, plan: str | None = None, log: Log | None = None) -> Ready:
    """取ったファイルから、材料を全部作る（本物の大きさで、数分・メモリ 6〜7GB の見当）。"""
    root = Path(root)
    panel = S.load_panel(root, plan, log=log)
    frames, skipped = W.read_lists(root, panel.plan)
    if not frames:
        raise J.Stop("月末の一覧が無い（対象の会社を決められない）")
    extra = P.load_extra(root, panel, log=log)
    listed = stocks(frames)
    pair = P.narrow(panel, extra, [c for c, *_ in FUNDS.values() if c in panel.close.columns])[0]      # 投資信託の分は、会社だけにしぼる前に、取り分ける
    panel, extra = P.narrow(panel, extra, [c for c in panel.close.columns if c in listed])
    open_, close, info = S.adjusted(panel)
    way = info.get("again", info["first"])["way"]
    company = C.build(C.load(root, panel.plan, log), panel.raw, panel.factor, way)
    own, counts = D.table(company)
    div, special, lines = paid(root, panel.plan, log)
    w = W.build(panel, extra, frames, company, P.of(panel, extra, own, (open_, close)), (open_, close))
    w.special = special
    side, texts = E.beside(root), root.parent                                     # 別に取るデータの置き場所と、届出の文の置き場所（data）
    w.more = lambda name: [H.filings(texts)] if name == "filings" else E.parts(name, side, panel.plan)
    gaps, filings = E.gaps(root), H.gap(texts, w.index[-1])
    funds = {t: x for t in FUNDS if (x := fund(pair, t, way)) is not None}
    return Ready(root=root, plan=panel.plan, w=w, panel=panel, extra=extra, adjusted=(open_, close), own=own, own_counts=counts, paid=div, frames=frames,
                 skipped=skipped, info=info, lines=lines, gaps=gaps | ({} if filings is None else {"filings": filings}), funds=funds, yahoo=yahoo(root))


# --------------------------------------------------------------------------- 投資信託（1306・1321）
@dataclass
class Fund:
    """投資信託の、日ごとの値打ち（分配金と分割を直したもの。始まりを 1 とする）。行の数 ＋ 1 で、最後の 1 つは、データの最後の日の引け。値段の無い日は、前の引けのまま。始まりより前は、欠け。"""

    morning: np.ndarray
    evening: np.ndarray                     # 引けの値打ち（引けの値段で売り買いした、参考の列だけが使う）
    paid: pd.DatetimeIndex                  # 分配金の、権利落ちの日
    splits: int = 0                         # 分割・併合の日の数
    over: int = 0                           # 昼か夜のうちに ±30% を超えて動いた所の数（指数では起きないので、分割か単位の誤りの印）
    blank: int = 0                          # 始まってから、終値の無い日の数
    hole: int = 0                           # そのうち、続けて終値の無い、いちばん長い日の数
    late: int = 0                           # データの終わりまで、続けて終値の無い日の数


def _runs(gone: np.ndarray) -> tuple[int, int]:
    """続けて True の、いちばん長い数と、終わりまで続く数。"""
    now = most = 0
    for x in gone:
        now = now + 1 if x else 0
        most = max(most, now)
    return most, now


def fund(panel: S.Panel, ticker: str, way: str) -> Fund | None:
    """投資信託の値打ち。J-Quants の、実際に付いた値段を、分割の係数で直して、公表された分配金を足す。日足に無ければ None。

    way ＝ 係数の向き（S.adjust_check。会社の分割の全部から決めたもの）。±30% にそろえることは、しない。
    """
    code, closing, amounts = FUNDS[ticker]
    if code not in panel.raw.columns or not panel.raw[code].notna().any():
        return None
    raw_open, raw, factor = (getattr(panel, k)[[code]].astype(float) for k in ("raw_open", "raw", "factor"))
    index, there = raw.index, np.flatnonzero(raw[code].notna())
    step = factor.where(factor > 0, 1.0)
    later = step[::-1].cumprod()[::-1].shift(-1, fill_value=1.0)                  # その日より後の、係数の積
    fix = later if way == "f" else 1 / later
    years = [y for y in amounts if index[there[0]] < pd.Timestamp(f"{y}-{closing}") <= index[-1]]
    rows = D.ex_rows(index, np.array([f"{y}-{closing}" for y in years], dtype="datetime64[D]").astype(np.int64))
    paid = pd.DataFrame({"code": code, "ex_date": index[np.maximum(rows, 0)], "amount": [amounts[y] for y in years]})[rows > there[0]]
    value = lambda **kw: P.build(raw_open * fix, raw * fix, raw=raw, clip=None, **kw)
    morning, evening = (value(dividends=paid, at=k).grow[:, 0] for k in ("open", "close"))
    morning[:there[0]] = evening[:there[0]] = np.nan
    gone = raw[code].iloc[there[0]:].isna().to_numpy()
    hole, late = _runs(gone)
    return Fund(morning, evening, pd.DatetimeIndex(paid["ex_date"]), splits=int((np.abs(step - 1) > 1e-9).to_numpy().sum()),
                over=int(value().over.sum()), blank=int(gone.sum()), hole=hole, late=late)
