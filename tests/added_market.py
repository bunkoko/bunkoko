"""足す検証の試験で使う、作った市場（値段・月末の一覧・決算短信）。本物のデータは使わない。"""

from __future__ import annotations

import io
import json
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
    still = np.ones(len(raw) + 1)                                                     # 投資信託は、ずっと同じ値段
    return A.Ready(root=None, plan="premium", w=w, panel=panel, extra=extra, adjusted=adjusted, own=div, own_counts=counts, paid=paid, frames=frames, skipped=[],
                   info={"first": {"way": "f", "splits": 0}, "rebuilt": False}, lines=[], funds={t: A.Fund(still, still, pd.DatetimeIndex([])) for t in A.FUNDS})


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
def as_read(t) -> pd.DataFrame:
    """表を、取ったファイルを読んだときと同じ形（全部が文字。空は欠け）にする。"""
    return pd.read_csv(io.StringIO(pd.DataFrame(t).to_csv(index=False)), dtype=str)


def more(**tables):
    """World.more に渡す形（頼んだ日ごとに分けずに、1 つで返す）。"""
    read = {name: as_read(t) for name, t in tables.items()}
    return lambda name: [read[name]] if name in read else []


def extras(parts: dict, seed: int = 11) -> dict[str, pd.DataFrame]:
    """lively の市場に合わせた、別に取るデータの全部（でたらめ。会社・決算の日・株の数とは、つじつまが合う）。列は、取った後に残す形・中身は、読んだときの形。日足の始まる日から後に出た行だけ。"""
    rng, index, docs = np.random.default_rng(seed), parts["raw"].index, parts["docs"]
    codes, there = np.array(parts["raw"].columns), parts["raw"].notna().to_numpy()
    text = lambda days: pd.DatetimeIndex(days).strftime("%Y-%m-%d")
    ago = lambda days, lo, hi: pd.to_datetime(days) + pd.to_timedelta(rng.integers(lo, hi, len(days)), unit="D")
    clock = lambda n: rng.choice(["09:30", "15:00", "16:45", "20:30", ""], n)
    out = {}
    # くわしい決算（本決算の短信と、同じ番号）。比は、年がたつほど、だいたい良くなる（JM-6 が 20 社に届くように）
    fy = docs[docs["DocType"].str.startswith("FY")].reset_index(drop=True)
    n, u, t = len(fy), rng.random((6, len(fy))), pd.to_datetime(fy["CurFYEn"]).dt.year.to_numpy() - 2010
    ca, inv = fy["TA"] * rng.uniform(0.3, 0.95, n), fy["TA"] * rng.uniform(0, 0.3, n)
    cl, ncl, gp = ca / (1.2 + 0.05 * t + rng.normal(0, 0.01, n)), fy["TA"] * (0.4 - 0.02 * t + rng.normal(0, 0.003, n)), fy["Sales"] * (0.2 + 0.01 * t + rng.normal(0, 0.002, n))
    names = {False: ("Current assets", "Current liabilities", "Noncurrent liabilities", "Gross profit", "Investment securities"),
             True: ("Current assets (IFRS)", "Current liabilities (IFRS)", "Non-current liabilities (IFRS)", "Gross profit (IFRS)", "Other investments (IFRS)")}
    ifrs = np.isin(fy["Code"], codes[::9])
    book = [json.dumps({k: str(round(v)) for k, v, on in zip(names[i], row, u[:, r] > 0.04, strict=False) if on}) for r, (i, *row) in
            enumerate(zip(ifrs, ca, cl, ncl, gp, inv, strict=True))]
    out["details"] = pd.DataFrame({"DiscDate": fy["DiscDate"], "DiscTime": fy["DiscTime"], "Code": fy["Code"], "DiscNo": fy["DiscNo"],
                                   "DocType": np.where(ifrs, "FYFinancialStatements_Consolidated_IFRS", fy["DocType"]), "FS": book})[u[5] > 0.05]
    # 決算の予定日（2 週間〜2 か月前に出す。ときどき、未定のまま・後で直す）
    q = docs[docs["DocType"].str.contains("FinancialStatements")]
    plan = pd.DataFrame({"PubDate": text(ago(q["DiscDate"], -60, -14)), "SchDate": q["DiscDate"], "FQName": q["DocType"].str.slice(0, 2),
                         "FYE": q["CurFYEn"].str.slice(5).str.replace("-", ""), "Code": q["Code"]})
    first = plan[rng.random(len(plan)) < 0.15]
    first = first.assign(PubDate=text(ago(first["PubDate"], -9, -1)), SchDate=np.where(rng.random(len(first)) < 0.5, "", text(ago(first["SchDate"], -9, 9))))
    out["earnings"] = pd.concat([plan, first]).sort_values("PubDate", kind="stable")
    # 信用の残り（週の最後の営業日）・売り買いの内わけ（毎日）
    week = (index - pd.to_timedelta(index.weekday, unit="D")).to_numpy()
    fridays = np.flatnonzero(np.append(week[1:] != week[:-1], True))
    level = rng.uniform(0.001, 0.05, len(codes)) * np.exp(np.cumsum(rng.normal(0, 0.15, (len(fridays), len(codes))), axis=0)) * docs.attrs["shares"]
    i, j = np.nonzero(there[fridays] & (rng.random(level.shape) > 0.05))
    out["margin"] = pd.DataFrame({"Date": text(index[fridays[i]]), "Code": codes[j], "LongVol": level[i, j].round()})
    i, j = np.nonzero(there & np.asarray(index >= "2015-04-01")[:, None])
    every, part = np.nan_to_num(parts["value"].to_numpy())[i, j].round(), rng.beta(2, 8, len(i))
    fresh, closed = (every * part).round(), (every * rng.uniform(0, 0.1, len(i))).round()
    out["breakdown"] = pd.DataFrame({"Date": text(index)[i], "Code": codes[j], "LongBuyVa": every - fresh - closed, "MrgnBuyNewVa": fresh, "MrgnBuyCloseVa": closed})
    # 空売りの報告（1 営業日に 1 件ほど）
    days = np.sort(rng.integers(2, len(index), len(index)))
    who, k = rng.integers(0, 12, len(days)), len(days)
    out["shorts"] = pd.DataFrame({"DiscDate": text(index[days]), "CalcDate": text(index[days - rng.integers(1, 3, k)]), "Code": rng.choice(codes, k), "SSName": [f"売り手{x}" for x in who],
                                  "DICName": "", "FundName": np.where(who % 4 == 0, "基金", ""), "ShrtPosToSO": rng.uniform(0.002, 0.015, k).round(4),
                                  "Notes": rng.choice(["", "公表分の取消し", "訂正", "義務消失"], k, p=[0.9, 0.03, 0.03, 0.04])}).sort_values("DiscDate", kind="stable")
    # 投資家の種類ごとの売り買い（次の週の木曜に出る）
    monday = pd.DatetimeIndex(np.unique(week))
    rows = [{"PubDate": f"{m + pd.Timedelta(days=10):%Y-%m-%d}", "StDate": f"{m:%Y-%m-%d}", "EnDate": f"{m + pd.Timedelta(days=4):%Y-%m-%d}", "Section": x, "FrgnBal": round(rng.normal(0, 1e8))}
            for m in monday for x in (("TSE1st", "TSEMothers") if m < pd.Timestamp("2022-04-04") else ("TSEPrime", "TSEGrowth"))]
    out["investors"] = pd.DataFrame(rows)
    # 有価証券報告書: 大株主・持ち合い（本決算の 6〜7 週間後）
    known = pd.concat(parts["lists"].values())["name"].unique()
    filed = pd.DataFrame({"DocId": [f"S{x:07d}" for x in range(n)], "Code": fy["Code"], "SubDate": text(ago(fy["DiscDate"], 35, 50)), "SubTime": clock(n), "PerEn": fy["CurFYEn"]})
    parent = {c: rng.choice(known) if rng.random() < 0.6 else f"だれか{c}" for c in codes}
    stake = {c: rng.uniform(0.2, 0.9) for c in codes}
    out["holders"] = filed.assign(HldrName=np.where(u[0] < 0.03, "", fy["Code"].map(parent)), ShsRatio=np.where(u[0] < 0.03, "", (fy["Code"].map(stake) * rng.uniform(0.95, 1.05, n)).round(4)))
    many, falls = ({c: rng.integers(lo, hi) for c in codes} for lo, hi in ((20, 60), (0, 3)))
    count = np.maximum(fy["Code"].map(many) - (t - 9) * fy["Code"].map(falls), 0)
    out["cross"] = filed.assign(Report_n=count, Report_v=(fy["Eq"] * rng.uniform(0, 0.4, n)).round(), Largest_n=np.where(u[1] < 0.1, "3", ""), Largest_v=np.where(u[1] < 0.1, "5000000", ""),
                                SecondLargest_n="", SecondLargest_v="")
    # 大量保有の届出（平日に 4 件ほど）: 欄の読み（EDINET）と、名前（J-Quants）
    late = index[index >= "2021-07-01"]
    days = np.sort(rng.integers(0, max(len(late), 1), 4 * len(late)))
    k = len(days)
    base = pd.DataFrame({"SubDate": text(late[days]), "SubTime": clock(k), "Code": rng.choice(codes, k)})
    kind = lambda: rng.choice(["印", "打ち消し", "書き込みなし"], k, p=[0.12, 0.08, 0.8])
    out["filings"] = base.assign(Status=rng.choice(["ok", "bad"], k, p=[0.99, 0.01]), Proposal=kind(), Purpose=kind(), Bid=np.where(np.arange(k) % 7 == 0, "買い取り", ""))
    title = rng.choice(["大量保有報告書", "変更報告書No.3", "訂正報告書（大量保有報告書）"], k, p=[0.7, 0.2, 0.1])
    out["large"] = base.assign(DocId=[f"L{x:07d}" for x in range(k)], DocTypeCode=np.where(np.char.startswith(title, "訂正"), "360", "350"), DocTitle=title,
                               Names=[json.dumps(["エフィッシモ キャピタル" if x < 0.2 else "だれか"], ensure_ascii=False) for x in rng.random(k)])
    # 日経 225 オプション（週の最後の営業日）
    rows = []
    for d in index[fridays][index[fridays] >= "2016-07-20"]:
        under, fear = 20000 * np.exp(rng.normal(0, 0.05)), rng.uniform(1, 9)
        for ahead in (9, 16, 44):
            for strike in range(16000, 23000, 250):
                iv = 20 + fear * (1 - strike / under) * 10 + rng.normal(0, 0.1)
                rows += [{"Date": f"{d:%Y-%m-%d}", "Code": f"{ahead}{strike}{side}", "Strike": strike, "EmMrgnTrgDiv": "002", "PCDiv": side, "LTD": f"{d + pd.Timedelta(days=ahead):%Y-%m-%d}",
                          "IV": round(iv, 3), "UnderPx": round(under, 2)} for side in ("1", "2")]
    out["options"] = pd.DataFrame(rows, columns=["Date", "Code", "Strike", "EmMrgnTrgDiv", "PCDiv", "LTD", "IV", "UnderPx"])
    start = f"{index[0]:%Y-%m-%d}"
    when = lambda t: t[next(c for c in ("PubDate", "SubDate", "DiscDate", "Date") if c in t)]
    return {name: as_read(t[(when(t) >= start).to_numpy()]) for name, t in out.items()}


def told_by(tables: dict[str, pd.DataFrame], index: pd.DatetimeIndex, day: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """extras のうち、day の夜までに公表されていた行だけ（遅れて公表されるものは、その日で切る）。"""
    last = f"{day:%Y-%m-%d}"
    until_ = lambda t, col: t[t[col] <= last]

    def filed(t, col, time):
        when = pd.to_datetime(t[col]) + pd.to_timedelta((t[time].fillna("").str.slice(0, 5) > "20:00").astype(int), unit="D")
        return t[(when <= day).to_numpy()]
    week = pd.Series(np.arange(len(index)), index=index.to_period("W"))
    second = {f"{index[k.max()]:%Y-%m-%d}": None for _, k in week.groupby(level=0)}   # 週の最後の営業日 → 次の週の 2 番目の営業日
    ends = [k.to_numpy() for _, k in week.groupby(level=0)]
    for a, b in zip(ends, ends[1:], strict=False):
        second[f"{index[a[-1]]:%Y-%m-%d}"] = f"{index[b[min(1, len(b) - 1)]]:%Y-%m-%d}"
    cut = {"details": lambda t: filed(t, "DiscDate", "DiscTime"), "earnings": lambda t: until_(t, "PubDate"), "margin": lambda t: t[t["Date"].map(second).fillna("9999") <= last],
           "breakdown": lambda t: until_(t, "Date"), "shorts": lambda t: until_(t, "DiscDate"), "investors": lambda t: until_(t, "PubDate"), "options": lambda t: until_(t, "Date"),
           **{k: (lambda t: filed(t, "SubDate", "SubTime")) for k in ("holders", "cross", "filings", "large")}}
    return {name: cut[name](t) for name, t in tables.items()}
