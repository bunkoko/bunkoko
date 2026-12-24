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
SINCE = "2008-01-01"                        # 投資信託の日足を取り始める日（どの長さのデータでも同じにして、取ったファイルを使い回す）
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
    funds: dict[str, Fund] = field(default_factory=dict)                          # 置いてある投資信託の値打ち（無ければ、入っていない）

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
    w.special = special
    side, texts = E.beside(root), root.parent                                     # 別に取るデータの置き場所と、届出の文の置き場所（data）
    w.more = lambda name: [H.filings(texts)] if name == "filings" else E.parts(name, side, panel.plan)
    gaps, filings = E.gaps(root), H.gap(texts, w.index[-1])
    funds = {t: x for t in (FUND, NIKKEI) if (x := stored(root, w.index, t)) is not None}
    return Ready(root=root, plan=panel.plan, w=w, panel=panel, extra=extra, adjusted=(open_, close), own=own, own_counts=counts, paid=div, frames=frames,
                 skipped=skipped, info=info, lines=lines, gaps=gaps | ({} if filings is None else {"filings": filings}), funds=funds)


# --------------------------------------------------------------------------- 投資信託（1306・1321）
@dataclass
class Fund:
    """投資信託の、日ごとの値打ち（配当と分割を直したもの）。行の数 ＋ 1 で、最後の 1 つは、データの最後の日の引け。値段の無い日は、前の引けのまま。始まりより前は、欠け。"""

    morning: np.ndarray
    evening: np.ndarray                     # 引けの値打ち（引けの値段で売り買いした、参考の列だけが使う）
    paid: pd.DatetimeIndex                  # 分配金の、権利落ちの日


def yahoo(ticker: str, since: str) -> pd.DataFrame:
    """Yahoo の日足（配当と分割を直した始値・終値）と、分配金の額。列: date・open・close・paid。"""
    import yfinance as yf  # type: ignore

    h = yf.Ticker(ticker).history(start=since, interval="1d", auto_adjust=True, actions=True, raise_errors=True, timeout=30)
    if h is None or h.empty:
        raise RuntimeError(f"Yahoo: {ticker} のデータが空")
    days = (h.index.tz_localize(None) if h.index.tz is not None else h.index).strftime("%Y-%m-%d")
    t = pd.DataFrame({"date": days, "open": h["Open"].to_numpy(float), "close": h["Close"].to_numpy(float), "paid": h["Dividends"].to_numpy(float)})
    return t.drop_duplicates("date", keep="last")


def _file(root: Path, ticker: str) -> Path:
    return Path(root) / f"added_{ticker.split('.')[0]}.csv"


def stored(root: Path, index: pd.DatetimeIndex, ticker: str = FUND) -> Fund | None:
    """置いてある日足を読む（つながない）。まだ取っていないか、index の終わりに足りなければ None。"""
    f = _file(root, ticker)
    t = pd.read_csv(f) if f.exists() else None
    if t is None or "paid" not in t or t["date"].max() < f"{index[-1]:%Y-%m-%d}":
        return None
    days = pd.to_datetime(t["date"])
    line = lambda k: pd.Series(t[k].to_numpy(dtype=float), index=days).reindex(index)
    held = line("close").ffill()
    morning = line("open").where(lambda x: x.notna(), held.shift(1))
    last = held.iloc[-1]
    return Fund(np.append(morning.to_numpy(), last), np.append(held.to_numpy(), last), pd.DatetimeIndex(days[t["paid"].fillna(0) > 0]))


def fund(root: Path, index: pd.DatetimeIndex, ticker: str = FUND, fetch: Callable[[str, str], pd.DataFrame] | None = None) -> Fund:
    """投資信託の値打ち。Yahoo から 1 回だけ取って `root/added_1306.csv` に置く（新しい日が足りなくなったら、取り直す）。"""
    if stored(root, index, ticker) is None:
        try:
            t = (fetch or yahoo)(ticker, SINCE)
        except Exception as e:  # noqa: BLE001  Yahoo の誤りは種類が多い。止めた理由を 1 行で出す
            raise J.Stop(f"{ticker} の日足を取れなかった（{type(e).__name__}: {str(e)[:120]}）。時間をおいて、同じコマンドで") from None
        f = _file(root, ticker)
        f.parent.mkdir(parents=True, exist_ok=True)
        t.to_csv(f, index=False)
    got = stored(root, index, ticker)
    if got is None:
        raise J.Stop(f"{ticker} の日足が、データの最後の日（{index[-1]:%Y-%m-%d}）まで無い。時間をおいて、同じコマンドで")
    return got


def fund_lines(root: Path, take: bool) -> list[str]:
    """2 つの投資信託の日足の様子。take なら、無いものを取る（取れなくても、⚠ の行にするだけ。J-Quants から取った分は、そのまま使えるため）。"""
    index, out = pd.DatetimeIndex(E.traded(root)), []
    for ticker in (FUND, NIKKEI):
        why = ""
        try:
            there = (fund(root, index, ticker) if take else stored(root, index, ticker)) is not None
        except J.Stop as e:
            there, why = False, f"（{e}）"
        out.append(f"- 投資信託の日足（{ticker}）: {'取れている' if there else f'⚠ まだ無い{why}'}")
    return out
