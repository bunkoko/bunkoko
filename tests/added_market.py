"""足す検証の試験で使う、作った市場（値段・月末の一覧・決算短信）。本物のデータは使わない。"""

from __future__ import annotations

import io
from functools import lru_cache

import numpy as np
import pandas as pd

from cfdbot import survivorship as S
from cfdbot.added import company as C
from cfdbot.added import payouts
from cfdbot.added import prices as P
from cfdbot.added import ready as A
from cfdbot.added import world as W

SECTORS = ("0050", "2050", "3200", "3650", "5250", "6050", "6100", "7050", "8050", "9050")
SECTOR_NAMES = {"0050": "水産・農林業", "2050": "建設業", "3200": "化学", "3650": "電気機器", "5250": "情報・通信業", "6050": "卸売業", "6100": "小売業", "7050": "銀行業",
                "8050": "不動産業", "9050": "サービス業"}


def code(i: int) -> str:
    return f"{1000 + i}0"


def month_ends(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    per = index.to_period("M")
    return [d for k, d in enumerate(index) if k + 1 == len(index) or per[k + 1] != per[k]]


def lists_of(index, codes, size="TOPIX Small 1", market="0101", sector="3650", name=None, edit=None) -> dict[str, pd.DataFrame]:
    """月末の一覧。size・market・sector・name は、1 つの値か、会社ごとの並び。edit(日, 表) で、日ごとに書き換える（None を返せば、その日の一覧は無い）。"""
    out = {}
    for day in month_ends(index):
        df = pd.DataFrame({"code": list(codes), "scale": size, "market": market, "sector": sector,
                           "name": [f"会社{c}" for c in codes] if name is None else name})
        df["sector_name"] = df["sector"].map(SECTOR_NAMES)
        df = edit(day, df) if edit else df
        if df is not None:
            out[f"{day:%Y-%m-%d}"] = df.reset_index(drop=True)
    return out


def panel_of(raw_open: pd.DataFrame, raw: pd.DataFrame, factor: pd.DataFrame | None = None, value=None, volume=None) -> S.Panel:
    """実際の始値・終値と係数（1 株を k 株にする日は 1/k）から、日足の表。調整後の値も作る。"""
    factor = pd.DataFrame(1.0, index=raw.index, columns=raw.columns) if factor is None else factor
    f = factor.to_numpy()
    later = np.vstack([np.cumprod(f[::-1], axis=0)[::-1][1:], np.ones((1, f.shape[1]))])
    full = lambda x, default: pd.DataFrame(default if x is None else x, index=raw.index, columns=raw.columns).where(raw.notna()).astype(np.float32)
    return S.Panel(plan="premium", open=raw_open * later, close=raw * later, raw_open=raw_open, raw=raw, factor=factor,
                   volume=full(volume, 1e6), value=full(value, 1e9))


def world_of(raw_open, raw, **kw) -> W.World:
    return ready_of(raw_open, raw, **kw).w


def ready_of(raw_open, raw, *, factor=None, value=None, volume=None, high=None, low=None, up=None, down=None, cap=None, lists=None, docs=None, paid=None, **kw) -> A.Ready:
    """ファイルを通さずに、そのまま作った材料（ファイルを通す道は test_added_ready.py が試す）。"""
    panel = panel_of(raw_open, raw, factor, value, volume)
    fill = lambda x, d: d if x is None else np.asarray(x, dtype=float)
    top, bottom = np.fmax(raw_open, raw).to_numpy(), np.fmin(raw_open, raw).to_numpy()
    flag = lambda x: np.zeros(raw.shape, dtype=bool) if x is None else np.asarray(x, dtype=bool)
    extra = P.Extra(high=fill(high, top), low=fill(low, bottom), up=flag(up), down=flag(down), cap=fill(cap, np.full(raw.shape, np.nan)), names={})
    t = C.table(blank(docs))
    com = C.build(t, panel.raw, panel.factor)
    div, counts = payouts.table(com)
    adjusted, frames = (panel.open, panel.close), lists or lists_of(raw.index, raw.columns)
    w = W.build(panel, extra, frames, com, P.of(panel, extra, div, adjusted=adjusted), **kw)
    return A.Ready(root=None, plan="premium", w=w, panel=panel, extra=extra, adjusted=adjusted, own=div, own_counts=counts, paid=paid, frames=frames, skipped=[],
                   info={"first": {"way": "f", "splits": 0}, "rebuilt": False}, lines=[])


def blank(docs) -> pd.DataFrame:
    raw = pd.DataFrame(docs if docs is not None else [])
    for c in C.WANTED:
        if c not in raw:
            raw[c] = ""
    return raw.fillna("").astype(str)


def flat(index, codes, close: float = 1000.0) -> pd.DataFrame:
    return pd.DataFrame(close, index=index, columns=list(codes), dtype=float)


def known(w: W.World, s: int, **values) -> None:
    """s の夜に分かっている会社の数字を、置きかえる（選び方だけを試すため）。書かなかった数字は、前のまま。"""
    k = w.company.as_of(s)
    for name, x in values.items():
        if name not in k.v:
            raise KeyError(name)
        k.v[name] = np.broadcast_to(np.asarray(x, dtype=float), (len(w.codes),)).copy()


# --------------------------------------------------------------------------- にぎやかな市場（先を見ていないかの試験）
def lively(index: pd.DatetimeIndex, n: int = 400, seed: int = 7) -> dict:
    """分割・併合・上場・上場廃止・買い取り・市場の移り替え・権利の日の大商い・決算と修正を、でたらめに混ぜた市場。world_of に渡す材料（docs は表）。"""
    rng = np.random.default_rng(seed)
    t, codes, days = len(index), [code(i) for i in range(n)], index.to_numpy().astype("datetime64[D]").astype(np.int64)
    large = np.arange(n) < 90                                                        # 大きい会社（TOPIX500）
    sector = rng.integers(0, len(SECTORS), n)
    born = np.where(rng.random(n) < 0.25, rng.integers(20, t - 300, n), 0)           # 途中で上場する会社
    gone = np.where(rng.random(n) < 0.15, rng.integers(200, t, n), t)                # 上場をやめる会社
    gone = np.where(gone - born < 150, t, gone)
    wave = rng.uniform(0.006, 0.03, n)
    night, day = rng.normal(0, 0.5, (2, t, n)) * wave
    for j in np.flatnonzero((gone < t) & (rng.random(n) < 0.7)):                      # 買い取り: 上がって、動かなくなって、消える
        a = gone[j] - rng.integers(40, 80)
        night[a, j], day[a, j] = rng.uniform(0.12, 0.35), 0
        night[a + 1:, j], day[a + 1:, j] = 0, rng.normal(0, 0.0005, t - a - 1)
    adj = rng.uniform(300, 5000, n) * np.cumprod((1 + night) * (1 + day), axis=0)
    factor = np.ones((t, n))
    for j in np.flatnonzero(rng.random(n) < 0.25):
        for i in rng.integers(born[j] + 5, max(min(gone[j], t) - 5, born[j] + 6), rng.integers(1, 3)):
            factor[i, j] = 1 / rng.choice([2, 3, 1.1, 0.2, 0.1])
    past = np.cumprod(factor, axis=0)
    raw, raw_open = adj * past, adj / (1 + day) * past
    alive = (np.arange(t)[:, None] >= born) & (np.arange(t)[:, None] < gone)
    alive &= rng.random((t, n)) > 0.002                                               # ときどき、値段の付かない日
    hide = lambda x: np.where(alive, x, np.nan)
    volume = np.where(alive, rng.lognormal(np.log(2e5), 0.4, (t, n)), 0)
    month = index.to_period("M").asi8
    for j in np.flatnonzero(rng.random(n) < 0.3):                                     # 権利の日の大商い
        for m in np.unique(month):
            if m % 12 in (2, 8):
                i = np.searchsorted(month, m + 1) - (3 if m >= pd.Period("2019-07", "M").ordinal else 4 if m >= pd.Period("2009-11", "M").ordinal else 5)
                volume[max(i, 0), j] *= 30 * alive[max(i, 0), j]
    value = volume * np.nan_to_num(hide(raw)) * rng.uniform(0.3, 3, n)
    swing = rng.uniform(0, 0.4, (t, n)) * np.minimum(wave, 0.02)
    swing[(day != 0) & (np.abs(day) < 0.004) & (night == 0)] = 0.001
    frame = lambda x: pd.DataFrame(x, index=index, columns=codes)
    parts = dict(raw_open=frame(hide(raw_open)), raw=frame(hide(raw)), factor=frame(factor), value=frame(value), volume=frame(volume),
                 high=hide(np.maximum(raw, raw_open) * (1 + swing)), low=hide(np.minimum(raw, raw_open) * (1 - swing)))
    lower = rng.choice(["0102", "0104", "0106", "0107"], n)
    moves = np.where(rng.random(n) < 0.5, rng.integers(0, t, n), np.where(rng.random(n) < 0.5, 0, t))     # 東証一部に移る日
    heads = np.array(list("あいうえおかきくけこさしすせそ"))[rng.integers(0, 15, (n, 2))]
    names = ["".join(h) + f"{c}株式会社" for h, c in zip(heads, codes, strict=True)]

    def edit(d, df):
        i = index.get_loc(d)
        df["market"] = np.where(moves <= i, "0101", lower)
        df.loc[(i // 250 + np.arange(n)) % 37 == 0, "sector"] = "9050"                # ときどき、業種が替わる
        return df[(born <= i) & (i < gone)]
    size = np.where(large, np.where(np.arange(n) < 20, "TOPIX Core30", "TOPIX Mid400"), "TOPIX Small 1")
    parts["lists"] = lists_of(index, codes, size=size, sector=np.array(SECTORS)[sector], name=names, edit=edit)
    parts["docs"] = _filings(rng, index, days, codes, born, gone, factor)
    return parts


def _filings(rng, index, days, codes, born, gone, factor) -> pd.DataFrame:
    """四半期ごとの決算短信と、ときどきの業績予想・配当予想の修正。"""
    from tests.test_added_company import doc
    blank_of = lru_cache(maxsize=None)(lambda kind, fy: doc("", kind, fy))            # 決算期の日付など、日と金額のほかの欄
    month_end = lambda m: int(np.datetime64(m + 1, "M").astype("datetime64[D]").astype(np.int64)) - 1
    text = lambda day: str(np.datetime64(int(day), "D"))
    out, last, owned = [], pd.Period(index[-1], "M").ordinal, np.zeros(len(codes))
    split = np.cumprod(1 / factor, axis=0)

    def add(day: int, kind: str, fy: int, **values) -> None:
        out.append(blank_of(kind, text(month_end(fy))) | {"DiscDate": text(day), "DiscNo": str(len(out))} | values)
    for j, c in enumerate(codes):
        shares, sales, margin, pay = rng.uniform(5e6, 5e7), rng.uniform(5e9, 5e10), rng.normal(0.05, 0.04), max(rng.normal(20, 15), 0)
        assets, end, said = sales * rng.uniform(0.6, 2), pd.Period("2008-03", "M").ordinal + int(rng.choice([0, 0, 0, 3, 6, 9])), None
        owned[j] = shares
        while end < last:
            growth, fy = rng.normal(0.02, 0.15), end + 12
            for q in range(1, 5):
                over = month_end(end + 3 * q)
                d = over + int(rng.integers(20, 50))
                i = int(np.searchsorted(days, d))
                if i >= min(gone[j], len(index)) or i < born[j]:
                    continue
                k = split[min(int(np.searchsorted(days, over)), len(index) - 1), j]
                plan = {"FNP": sales * margin * (1 + growth), "FOP": sales * margin * 1.5 * (1 + growth), "FSales": sales * (1 + growth / 2),
                        "FNP2Q": sales * margin * 0.45 * (1 + growth), "FDivAnn": round(pay / k, 1), "FEPS": sales * margin / shares / k}
                if rng.random() < 0.2:
                    plan |= {"FNP": plan["FNP"] * rng.uniform(1.05, 1.5), "FDivAnn": round(pay * rng.choice([1, 1.2, 1.5]) / k, 1)}
                if q < 4 and rng.random() < 0.05:                                    # 予想の取り下げ
                    plan |= {"FNP": "", "FOP": "", "FSales": ""}
                assets *= rng.normal(1.01, 0.04)
                money = {"TA": assets, "Eq": assets * rng.uniform(0.2, 0.7), "ShOutFY": shares * k, "TrShFY": shares * k * 0.02}
                got, half = sales * margin * q / 4 * rng.normal(1, 0.2), round(pay / k / 2, 1)
                when = dict(DiscTime=str(rng.choice(["13:00:00", "15:00:00", "15:30:00", "20:30:00", ""])), Code=c)
                if q < 4:
                    add(d, f"{q}Q", fy, NP=got, Div2Q=half if q >= 2 else "", **plan, **money, **when)
                    said = plan
                else:
                    said = {"FNP": plan["FNP"] * rng.normal(1, 0.1), "FDivAnn": round(pay / k, 1)}
                    add(d, "FY", fy, NP=got, OP=got * 1.5, Sales=sales, CFO=got * rng.normal(1.2, 0.5), DivAnn=round(pay / k, 1), Div2Q=half, DivFY=half,
                        NxFNp=said["FNP"], NxFOP=plan["FOP"], NxFSales=plan["FSales"], NxFNp2Q=plan["FNP2Q"], NxFEPS=plan["FEPS"], NxFDivAnn=said["FDivAnn"],
                        NxFDiv2Q=half, NxFDivFY=half, **money, **when)
                if rng.random() < 0.3:                                                # 期の途中の修正
                    kind = str(rng.choice(["earn", "div"]))
                    new = {"FDivAnn": round(said["FDivAnn"] * rng.choice([0.5, 1.2, 1.5]) + rng.choice([0, 2]), 1)} if kind == "div" else {
                        "FNP": (said["FNP"] or 1e8) * rng.uniform(0.7, 1.5), "FNP2Q": plan["FNP2Q"] * rng.uniform(0.7, 1.5)}
                    add(d + int(rng.integers(0, 60)), kind, fy if q < 4 else fy + 12, **new, **when)
            sales, margin, pay, end = sales * (1 + growth), margin + rng.normal(0, 0.01), max(pay + rng.normal(1, 3), 0), fy
    docs = pd.DataFrame(out)
    docs.attrs["shares"] = owned                                                   # 会社ごとの、分割をする前の、発行した株の数
    return docs


def until(parts: dict, day: pd.Timestamp, told: pd.Timestamp | None = None) -> dict:
    """day の夜までに分かることだけを残した材料。開示・一覧・値段の、後の行を消す（営業日の並びと、分割・併合の倍率だけは残す）。

    told ＝ 開示だけは、この日までの分を残す（発表の後に買う形: 休みの日に出た開示は、次の営業日の朝の注文に間に合う。1.1）。
    """
    keep = parts["raw"].index <= day
    late = pd.to_datetime(parts["docs"]["DiscDate"]) + pd.to_timedelta((parts["docs"]["DiscTime"] > "20:00:00").astype(int), unit="D")
    out = {}
    for k in ("raw_open", "raw", "high", "low", "value", "volume"):
        out[k] = parts[k].copy()
        (out[k].iloc if isinstance(out[k], pd.DataFrame) else out[k])[~keep] = 0.0 if k in ("value", "volume") else np.nan
    return out | {"factor": parts["factor"], "docs": parts["docs"][late <= (told or day)], "lists": {k: v for k, v in parts["lists"].items() if pd.Timestamp(k) <= day}}


# --------------------------------------------------------------------------- 別に取るデータ（JM-4〜6・15・26〜33・37）
def more(**tables):
    """World.more に渡す形。表を、取ったファイルを読んだときと同じ形（全部が文字。空は欠け）にして、頼んだ日ごとに分けずに 1 つで返す。"""
    read = {name: pd.read_csv(io.StringIO(pd.DataFrame(t).to_csv(index=False)), dtype=str) for name, t in tables.items()}
    return lambda name: [read[name]] if name in read else []
