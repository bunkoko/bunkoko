"""取ったファイルから、足す検証の材料（World）と、点検・参考の列だけが使う表を作る（docs/jquants_added.md 1 章・1.9・5 章）。

値段・一覧・財務・配当金を読んで並べるだけで、選ばない・成績を出さない。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .. import dividends as V
from .. import jquants as J
from .. import survivorship as S
from . import company as C
from . import payouts as D
from . import prices as P
from . import world as W

PAID_FROM = pd.Timestamp("2013-02-01")      # J-Quants の配当金の表があるのは、2013-02 から（1.9 の 7・5 章）
PARTS = ("CommDivRate", "SpecDivRate")      # 配当金の表の、記念・特別の配当の欄（分けて書いてあるのは 2022-06 から。JM-10 の参考の列）
FUND = "1306.T"                             # TOPIX に連動する投資信託（1.9 の 2）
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
    """配当金の表（code・ex_date・amount）と、そのうちの記念・特別の分・出す行。取っていない・要る項目が無いときは、None。"""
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
    whole, special = (_positive(pd.concat(x, ignore_index=True)) for x in (parts, extra))
    return whole, special, [f"- 配当金のデータ: {len(days):,} 日分・配当 {len(whole):,} 件（うち、記念・特別の分が書いてあるもの {len(special):,} 件）"]


def _positive(t: pd.DataFrame) -> pd.DataFrame:
    div, _ = V.table(t)
    return div.loc[div["amount"] > 0, ["code", "ex_date", "amount"]].reset_index(drop=True)


def prepare(root: Path = J.DATA_DIR, plan: str | None = None, log: Log | None = None) -> Ready:
    """取ったファイルから、材料を全部作る（本物の大きさで、数分・メモリ 6〜7GB の見当）。"""
    root = Path(root)
    panel = S.load_panel(root, plan, log=log)
    frames, skipped = W.read_lists(root, panel.plan)
    if not frames:
        raise J.Stop("月末の一覧が無い（対象の会社を決められない）")
    extra = P.load_extra(root, panel, log=log)
    listed = stocks(frames)
    panel, extra = P.narrow(panel, extra, [c for c in panel.close.columns if c in listed])
    open_, close, info = S.adjusted(panel)
    company = C.build(C.load(root, panel.plan, log), panel.raw, panel.factor, info.get("again", info["first"])["way"])
    own, counts = D.table(company)
    div, special, lines = paid(root, panel.plan, log)
    w = W.build(panel, extra, frames, company, P.of(panel, extra, own, (open_, close)), (open_, close))
    w.special = special if special is not None and len(special) else None
    return Ready(root=root, plan=panel.plan, w=w, panel=panel, extra=extra, adjusted=(open_, close), own=own, own_counts=counts, paid=div, frames=frames,
                 skipped=skipped, info=info, lines=lines)


# --------------------------------------------------------------------------- 1306（ふつうの指数の投資信託）
def fund(root: Path, index: pd.DatetimeIndex, ticker: str = FUND, fetch: Callable[[str, str], pd.DataFrame] | None = None) -> np.ndarray:
    """投資信託の、朝の値打ち（配当と分割を直した始値。最後の 1 つは、データの最後の日の引け）。行の数 ＋ 1。値段の無い日は、前の引けのまま。

    Yahoo から 1 回だけ取って `root/added_1306.csv` に置く（新しい日が足りなくなったら、取り直す）。始まりより前は、欠け。
    """
    f = Path(root) / f"added_{ticker.split('.')[0]}.csv"
    df = pd.read_csv(f) if f.exists() else None
    if df is None or df["date"].max() < f"{index[-1]:%Y-%m-%d}":
        try:
            if fetch is None:
                from ..overnight import fetch_adjusted as fetch
            df = fetch(ticker, f"{index[0]:%Y-%m-%d}")
        except Exception as e:  # noqa: BLE001  Yahoo の誤りは種類が多い。止めた理由を 1 行で出す
            raise J.Stop(f"{ticker} の日足を取れなかった（{type(e).__name__}: {str(e)[:120]}）。時間をおいて、同じコマンドで") from None
        f.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(f, index=False)
    days = pd.to_datetime(df["date"])
    line = lambda k: pd.Series(df[k].to_numpy(dtype=float), index=days).reindex(index)
    held = line("close").ffill()
    morning = line("open").where(lambda x: x.notna(), held.shift(1))
    return np.append(morning.to_numpy(), held.iloc[-1])
