"""作った市場を、J-Quants から取ったファイルと同じ形（<種類>/<日>.csv.gz と state.json）で置く。本物のデータは使わない。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import jquants as J
from cfdbot.added import company as C

FUNDS = {"13060": 1500.0, "13210": 30000.0}   # 株ではないもの（投資信託）と、書かないときの値段。株の一覧の市場ではないので、会社には数えないはず


def put(root: Path, kind: str, day: str, df: pd.DataFrame, items: dict, plan: str) -> None:
    f = J.day_file(root, kind, day)
    f.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(f, index=False, compression={"method": "gzip", "compresslevel": 1})
    items.setdefault(kind, {})[day] = {"status": 200, "rows": len(df), "pages": 1, "plan": plan, "dates": [day]}


def write(root: Path, parts: dict, plan: str = "premium", dividends: pd.DataFrame | None = None, funds: dict[str, pd.DataFrame] | None = None, flip: bool = False,
          asis: bool = False) -> Path:
    """parts ＝ added_market.lively の材料。dividends ＝ 配当金の表（列は J-Quants の名前。PubDate の日のファイルに置く）。flip ＝ 分割の係数を、逆数で書く。
    asis ＝ 会社の調整後の値を、直さずに書く（道具が、係数から作り直す）。

    funds ＝ 投資信託の、日ごとの open・close・factor（書かないものは、ずっと同じ値段。None の投資信託は、日足に入れない）。
    """
    index, codes = parts["raw"].index, np.array(parts["raw"].columns)
    raw, o, f = (parts[k].to_numpy(dtype=float) for k in ("raw", "raw_open", "factor"))
    later = np.vstack([np.cumprod(f[::-1], axis=0)[::-1][1:], np.ones((1, f.shape[1]))])
    cap = raw * parts["docs"].attrs["shares"] * np.cumprod(1 / f, axis=0)
    items: dict = {}
    value, volume = (parts[k].to_numpy(dtype=float) for k in ("value", "volume"))
    flat = {k: pd.DataFrame({"open": v, "close": v, "factor": 1.0}, index=index) for k, v in FUNDS.items()}
    funds = {k: v for k, v in (flat | (funds or {})).items() if v is not None}
    for i, d in enumerate(index):
        day = f"{d:%Y-%m-%d}"
        on = np.isfinite(raw[i]) | (i > 0 and np.isfinite(raw[i - 1]))                # 値段の付かなかった日も、行はある
        k = 1.0 if asis else later[i, on]
        df = pd.DataFrame({"Date": day, "Code": codes[on], "O": o[i, on], "H": parts["high"][i, on], "L": parts["low"][i, on], "C": raw[i, on], "UL": "0", "LL": "0",
                           "Vo": volume[i, on], "Va": value[i, on], "AdjFactor": 1 / f[i, on] if flip else f[i, on], "AdjO": o[i, on] * k, "AdjH": parts["high"][i, on] * k,
                           "AdjL": parts["low"][i, on] * k, "AdjC": raw[i, on] * k, "AdjVo": volume[i, on] / k, "MktCap": cap[i, on] / 1e6})      # 時価総額は、百万円
        for code, t in funds.items():
            a, c, g = t.loc[d, ["open", "close", "factor"]]
            k, four = t.loc[d:, "factor"].iloc[1:].prod(), np.array([a, max(a, c), min(a, c), c])
            df.loc[len(df)] = [day, code, *four, "0", "0", 1e6, 1.5e9, 1 / g if flip else g, *four * k, 1e6, 1e12]
        put(root, "bars", day, df, items, plan)
    for day, df in parts["lists"].items():
        out = pd.DataFrame({"Date": day, "Code": df["code"], "CoName": df["name"], "S33": df["sector"], "S33Nm": df["sector_name"], "ScaleCat": df["scale"],
                            "Mkt": df["market"]})
        for code in funds:
            out.loc[len(out)] = [day, code, "投資信託", "9999", "その他", "-", "0109"]
        put(root, "master", day, out, items, plan)
    docs = parts["docs"].reindex(columns=list(dict.fromkeys([*C.WANTED, *parts["docs"].columns])))
    for day, df in docs.groupby("DiscDate"):
        put(root, "fins", day, df, items, plan)
    if dividends is not None:
        for day, df in dividends.groupby("PubDate"):
            put(root, "dividend", day, df, items, plan)
    J.save_state(root, {"version": 1, "items": items})
    return root


def cut(parts: dict, n: int) -> dict:
    """始めの n 営業日だけの材料（ファイルを書く試験を、短くするため）。"""
    day = parts["raw"].index[n - 1]
    docs = parts["docs"][pd.to_datetime(parts["docs"]["DiscDate"]) <= day]
    docs.attrs = parts["docs"].attrs
    return {k: parts[k][:n] for k in ("raw_open", "raw", "factor", "value", "volume", "high", "low")} | {
        "docs": docs, "lists": {k: v for k, v in parts["lists"].items() if pd.Timestamp(k) <= day}}


def paid_rows(own: pd.DataFrame) -> pd.DataFrame:
    """自分で作った配当の表（code・ex_date・amount）と同じ中身の、配当金の表の行（決定の通知。権利落ちの 40 日後に出た形）。"""
    pub = (own["ex_date"] + pd.Timedelta(days=40)).dt.strftime("%Y-%m-%d")
    return pd.DataFrame({"PubDate": pub, "PubTime": "15:00", "Code": own["code"], "RefNo": [f"N{i:07d}" for i in range(len(own))], "StatCode": "1", "FRCode": "1",
                         "DivRate": own["amount"].astype(str), "ExDate": own["ex_date"].dt.strftime("%Y-%m-%d"), "CARefNo": [f"N{i:07d}" for i in range(len(own))],
                         "CommDivRate": "0", "SpecDivRate": "-"})
