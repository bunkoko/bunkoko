"""生存者バイアスを取り除いて確かめ直す計算の部品（docs/survivorship.md 4 章・8 章。段階 3）。

J-Quants の取得の道具（cfdbot/jquants.py。`./cfd jquants fetch`）が置いたファイルだけを読む。ネットにはつながない。
ここにあるのは 8.7 の 1〜4: 読み込み・点検・その時点の TOPIX500・リターン。判定の計算（S-M2 など）は、この後に足す。
取ったデータと、ここで作る表（data/jquants/ の中）はコミットしない（規約: 再配布は不可）。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import jquants as J
from .stocks import CLIP

# 日足から使う項目（段階 1 で実物を確かめた名前。docs/survivorship.md 7 章）。2 つ目は長い名前で返ってきたときの備え
BARS = {"open": ("AdjO", "AdjustmentOpen"), "close": ("AdjC", "AdjustmentClose"), "raw_open": ("O", "Open"), "raw": ("C", "Close"),
        "volume": ("Vo", "Volume"), "value": ("Va", "TurnoverValue"), "factor": ("AdjFactor", "AdjustmentFactor")}
NEEDED = ("open", "close", "raw_open", "raw", "factor")
EXACT = ("open", "close", "raw_open", "raw")           # 値段は倍精度で持つ（ほかは単精度）
CLOSED_SHARE = 0.2                                     # その日の行のうち、終値のある行がこれより少ない日は「取引の無かった日」として外す
GAP = 60                                               # これより長く（営業日）値段の無い期間をはさんだら、別の会社として扱う（コードの使い回し）
PANEL_VERSION = 1                                      # 表の作り方を変えたら上げる（古い置き場を使わないため）
TOPIX500 = J.TOPIX500
SIZE_RANGE = (450, 505)                                # 一覧ごとの TOPIX500 の数。この外の一覧があれば ⚠（データを見る前に決めた見当）
SMALL_PREFIX, NO_SCALE = "TOPIX Small", "-"            # 小さい会社（S-E1s）の規模の区分: この名前で始まるか、区分なし（8.8 の 59）
STOCK_MARKETS = ("0101", "0102", "0104", "0106", "0107", "0111", "0112", "0113")   # 株の市場（一部・二部・マザーズ・JASDAQ・プライム・スタンダード・グロース）
OTHER_MARKETS = ("0105", "0109")                       # 入れない市場（TOKYO PRO Market・その他〈ETF・REIT など〉）
ADJ_OK, ADJ_NEAR, ADJ_DRIFT, ADJ_SAME = 0.99, 0.02, 0.005, 1e-6     # 調整後の値の点検の線（8.2 の 5）
ADJ_STOP = 0.95                                        # 係数から作り直した後の、止める線（8.8 の 72）。ADJ_OK までの間は、止めずに予行の ⚠ にする
EX_MONTHS, EX_LAST, EX_FIRST = (3, 9), 5, 2            # 配当を使えないときに除く日（4.1）: 3・9 月の最後の 5 営業日と翌月の最初の 2 営業日
UNIVERSE = Path("data/stocks/universe_jp.csv")         # 今の 490 社（対照の版と、使っていない会社での確認に使う）
FINS_MUST = ("Code", "DocType", "DiscDate", "FNP")     # これが無ければ S-E1 は作れない（8.2 の 6）
FINS_WANTED = (*FINS_MUST, "DiscTime", "CurFYEn", "NP", "NxFNP", "FSales", "FOP", "FEPS")


@dataclass
class Panel:
    """日 × 会社の表（消えた会社を含む）。index は取引のあった日、columns は 5 桁のコード（文字のまま）。"""

    plan: str
    open: pd.DataFrame
    close: pd.DataFrame
    raw_open: pd.DataFrame
    raw: pd.DataFrame
    volume: pd.DataFrame
    value: pd.DataFrame
    factor: pd.DataFrame
    closed: list[str] = field(default_factory=list)    # 取引のほとんど無かった日（外した）
    doubles: int = 0                                   # 同じ日に同じコードが 2 行以上あった数
    odd_dates: list[str] = field(default_factory=list)  # 行の日付がファイルの日と違った日


def _quiet(_: str) -> None:
    return None


# --------------------------------------------------------------------------- 読み込み（8.7 の 1）
def only_plan(state: dict) -> str:
    """判定に使うプラン。取ったものが 1 つのプランだけなら、それ（Free で試した分と有料で取った分は混ぜない。8.2 の 5）。"""
    plans = sorted({str(e.get("plan")) for ent in state.get("items", {}).values() for e in ent.values() if J._has_rows(e)})
    if not plans:
        raise J.Stop("取ったものがまだ無い（./cfd jquants fetch --from … --to …）")
    if len(plans) > 1:
        raise J.Stop(f"プランの違う回が混ざっている（{'・'.join(plans)}）。計算は 1 つのプランで続けて取ったひとそろいだけで行う"
                     "（docs/survivorship.md 8.2 の 5）。同じ命令で取り直して、古い方を無くす")
    return plans[0]


def plan_days(state: dict, kind: str, plan: str) -> list[str]:
    """そのプランで「行あり」と覚えた日だけ（フォルダの中のファイルは拾わない。前のプランの残りを混ぜないため）。"""
    ent = state.get("items", {}).get(kind, {})
    return sorted(d for d, e in ent.items() if J._has_rows(e) and e.get("plan") == plan)


def _signature(plan: str, state: dict) -> str:
    bars = state["items"]["bars"]
    days = [(d, int(bars[d].get("rows", 0)), str(bars[d].get("at", ""))) for d in plan_days(state, "bars", plan)]
    return hashlib.sha1(json.dumps([PANEL_VERSION, CLOSED_SHARE, sorted(BARS.items()), plan, days]).encode()).hexdigest()


def _from_cache(f: Path, sig: str) -> Panel | None:
    try:
        with np.load(f, allow_pickle=False) as z:
            if str(z["sig"]) != sig:
                return None
            idx, cols = pd.DatetimeIndex(z["days"].astype(str).tolist()), pd.Index(z["codes"].astype(str))
            frames = {k: pd.DataFrame(z[k], index=idx, columns=cols) for k in BARS}
            return Panel(plan=str(z["plan"]), closed=z["closed"].astype(str).tolist(), doubles=int(z["doubles"]),
                         odd_dates=z["odd"].astype(str).tolist(), **frames)
    except (OSError, ValueError, KeyError):
        return None                                    # 壊れた・古い形の置き場は、読み直して作り直す


def load_panel(root: Path = J.DATA_DIR, plan: str | None = None, cache: bool = True, log: Callable[[str], None] | None = print) -> Panel:
    """日足を、日 × 会社の表にする。`state.json` にある、1 つのプランの「行あり」の日だけを読む。

    必要な列だけを `root/panel_<プラン>.npz` に置き直す（次からは速い。取得の記録が変われば作り直す）。
    """
    say = log or _quiet
    root = Path(root)
    state = J.load_state(root)
    plan = plan or only_plan(state)
    days = plan_days(state, "bars", plan)
    if not days:
        raise J.Stop(f"プラン {plan} で取った日足がまだ無い（./cfd jquants fetch）")
    sig, f = _signature(plan, state), root / f"panel_{plan}.npz"
    got = _from_cache(f, sig) if cache and f.exists() else None
    if got is not None:
        return got
    cols: dict[str, int] = {}
    cap = 8192
    mats = {k: np.full((len(days), cap), np.nan, dtype=np.float64 if k in EXACT else np.float32) for k in BARS}
    rows, doubles, odd = np.zeros(len(days), dtype=int), 0, []
    for i, day in enumerate(days):
        df = J.read_day(root, "bars", day)
        names = [str(c) for c in df.columns]
        code_f = J.pick(names, "Code", "LocalCode")
        fld = {k: J.pick(names, *v) for k, v in BARS.items()}
        missing = [BARS[k][0] for k in NEEDED if fld[k] is None] + ([] if code_f else ["Code"])
        if missing:
            raise J.Stop(f"{day} の日足に、要る項目が無い: {'・'.join(missing)}（ある項目: {'、'.join(names)}）")
        date_f = J.pick(names, "Date")
        if date_f and (df[date_f].astype(str).str.slice(0, 10) != day).any():
            odd.append(day)
        j = np.fromiter((cols.setdefault(c, len(cols)) for c in df[code_f].astype(str)), dtype=np.int64, count=len(df))
        while len(cols) > cap:                           # 会社の数が見込みより多ければ、表を広げる
            mats = {k: np.hstack([m, np.full((len(days), cap), np.nan, dtype=m.dtype)]) for k, m in mats.items()}
            cap *= 2
        rows[i] = len(j)
        doubles += len(j) - len(np.unique(j))
        for k, name in fld.items():
            if name:
                mats[k][i, j] = pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=float)
        if (i + 1) % 500 == 0:
            say(f"  日足を読んでいる… {i + 1:,}/{len(days):,} 日")
    codes = np.array(list(cols))
    order = np.argsort(codes)
    priced = np.isfinite(mats["close"][:, :len(codes)]).sum(axis=1)
    keep = priced >= CLOSED_SHARE * np.maximum(rows, 1)
    closed = [d for d, k in zip(days, keep) if not k]
    kept = [d for d, k in zip(days, keep) if k]
    mats = {k: np.ascontiguousarray(m[:, :len(codes)][:, order][keep]) for k, m in mats.items()}
    tmp = root / f"panel_{plan}.tmp.npz"
    np.savez_compressed(tmp, sig=np.array(sig), plan=np.array(plan), days=np.array(kept, dtype="U10"), codes=codes[order].astype("U16"),
             closed=np.array(closed, dtype="U10"), odd=np.array(odd, dtype="U10"), doubles=np.array(doubles), **mats)
    tmp.replace(f)
    idx, columns = pd.DatetimeIndex(kept), pd.Index(codes[order].astype(str))
    return Panel(plan=plan, closed=closed, doubles=int(doubles), odd_dates=odd,
                 **{k: pd.DataFrame(m, index=idx, columns=columns) for k, m in mats.items()})


# --------------------------------------------------------------------------- その時点の TOPIX500（8.7 の 3。8.2 の 3）
def month_lists(root: Path = J.DATA_DIR, plan: str | None = None) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """月末の一覧（その月の最後の取引日）。返ってきた行の日付が指定と違う一覧は使わない（2 つ目の返り値に日を入れる）。"""
    root = Path(root)
    state = J.load_state(root)
    plan = plan or only_plan(state)
    lists, skipped = {}, []
    for day in plan_days(state, "master", plan):
        df = J.read_day(root, "master", day)
        names = [str(c) for c in df.columns]
        code_f, scale_f = J.pick(names, "Code", "LocalCode"), J.pick(names, "ScaleCat", "ScaleCategory")
        if code_f is None or scale_f is None:
            raise J.Stop(f"{day} の一覧に、銘柄コードか規模の区分の項目が無い（ある項目: {'、'.join(names)}）")
        date_f, mkt_f = J.pick(names, "Date"), J.pick(names, "Mkt", "MarketCode")
        if date_f and (df[date_f].astype(str).str.slice(0, 10) != day).any():
            skipped.append(day)
            continue
        lists[day] = pd.DataFrame({"code": df[code_f].astype(str), "scale": df[scale_f].astype(str),
                                   "market": df[mkt_f].astype(str) if mkt_f else ""})
    return lists, skipped


def membership(lists: dict[str, pd.DataFrame], index: pd.DatetimeIndex, codes, keep: Callable[[pd.DataFrame], pd.Series]) -> pd.DataFrame:
    """月末の一覧 → 日 × 会社の真偽の表。ある月の最後の取引日の一覧を、次の月の最初の営業日から使う。

    その月の一覧が無ければ、1 つ前の一覧を続けて使う。最初の一覧の月とその前は、対象が無い。
    """
    days = sorted(lists)
    months = pd.PeriodIndex(pd.to_datetime(days), freq="M").asi8
    col = {c: j for j, c in enumerate(codes)}
    out = np.zeros((len(index), len(col)), dtype=bool)
    per = index.to_period("M").asi8
    for m in np.unique(per):
        k = int(np.searchsorted(months, m, side="left")) - 1          # 一覧の月が m より前の、最後の一覧
        if k < 0:
            continue
        rows = lists[days[k]]
        js = [col[c] for c in rows.loc[keep(rows), "code"] if c in col]
        out[np.ix_(np.flatnonzero(per == m), js)] = True
    return pd.DataFrame(out, index=index, columns=list(codes))


def topix500(lists: dict[str, pd.DataFrame], index: pd.DatetimeIndex, codes) -> pd.DataFrame:
    """その時点の TOPIX500（規模の区分が Core30・Large70・Mid400）。"""
    return membership(lists, index, codes, lambda r: r["scale"].isin(TOPIX500))


def market_code(s: pd.Series) -> pd.Series:
    """市場区分のコードを、4 桁の文字にそろえる（頭の 0 が落ちた書き方も合わせる）。値の無い行は、空の文字。"""
    x = s.astype(str).str.strip()
    x = x.where(~x.isin(["", "nan", "None"]), "")
    return x.str.zfill(4).where(x != "", "")


def small_scale(s: pd.Series) -> pd.Series:
    """規模の区分が、TOPIX500 の外（区分なしか、TOPIX Small で始まる名前）。"""
    s = s.astype(str)
    return (s == NO_SCALE) | s.str.startswith(SMALL_PREFIX)


def small_listed(lists: dict[str, pd.DataFrame], index: pd.DatetimeIndex, codes) -> pd.DataFrame:
    """その時点で、TOPIX500 に入っていない、株の市場の会社（S-E1s の対象の (a)・(b)。8.8 の 59）。"""
    return membership(lists, index, codes, lambda r: small_scale(r["scale"]) & market_code(r["market"]).isin(STOCK_MARKETS))


def list_oddities(lists: dict[str, pd.DataFrame]) -> dict:
    """一覧の、知らない規模の区分（名前 → 行の数）・知らない市場区分のコード（コード → 行の数）・市場区分の項目が無い一覧の日。"""
    scales, markets, bare = {}, {}, []
    for day, df in sorted(lists.items()):
        scale, market = df["scale"].astype(str), market_code(df["market"])
        for k, n in scale[~scale.isin(TOPIX500) & ~small_scale(scale)].value_counts().items():
            scales[k] = scales.get(k, 0) + int(n)
        if not (market != "").any():
            bare.append(day)                                              # 項目が無い一覧: コードの数は数えない（全部が空）
            continue
        for k, n in market[~market.isin(STOCK_MARKETS + OTHER_MARKETS)].value_counts().items():
            markets[k or "（空）"] = markets.get(k or "（空）", 0) + int(n)
    return {"scales": scales, "markets": markets, "no_market": bare}


def code5(ticker: str) -> str:
    """今の 490 社の書き方（7203.T）→ J-Quants の 5 桁（72030）。"""
    return str(ticker).split(".")[0] + "0"


def current_members(codes, tickers) -> np.ndarray:
    """今の 490 社に入る列（J-Quants の 5 桁の末尾の 0 を外して合わせる。4.1）。"""
    now = {code5(t) for t in tickers}
    return np.array([str(c) in now for c in codes], dtype=bool)


def list_sizes(lists: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """一覧ごとの、規模の区分の数と TOPIX500 の数。"""
    rows = {}
    for day, df in sorted(lists.items()):
        n = df["scale"].value_counts().to_dict()
        rows[day] = {**n, "topix500": int(df["scale"].isin(TOPIX500).sum()), "rows": len(df)}
    return pd.DataFrame.from_dict(rows, orient="index").fillna(0).astype(int)


# --------------------------------------------------------------------------- リターン（8.7 の 4。4.1・8.2 の 4・8.3）
def spell_starts(close: pd.DataFrame, gap: int = GAP) -> np.ndarray:
    """会社（列）ごとに、その日の「続きの始まり」の行の番号。値段がまだ 1 つも無い日は −1。

    gap 営業日より長く値段の無い期間をはさんで戻ってきたら、そこからは別の会社として数える（同じコードが、後で別の会社に使われることがあるため。
    4.1「別の会社とみなし、つなげない」）。窓を使う入力は、この始まりより前の値段を見てはいけない。
    """
    has = close.notna().to_numpy()
    rows = np.arange(len(close))[:, None]
    seen = np.maximum.accumulate(np.where(has, rows, -1), axis=0)                 # その日までで、最後に値段のあった行
    before = np.vstack([np.full((1, has.shape[1]), -1), seen[:-1]])               # 前の日までで…
    fresh = has & ((before < 0) | (rows - before > gap + 1))
    return np.maximum.accumulate(np.where(fresh, rows, -1), axis=0)


def dividend_yield(dividends: pd.DataFrame, raw: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """権利落ちの日に足す分 = 1 株配当（調整前）÷ その前の取引日の調整前の終値。同じ日の配当（期末と記念など）は足す。

    dividends の列: code・ex_date・amount。置けなかった行（営業日でない日・知らないコード・前の終値が無い）の数も返す。
    """
    y = np.zeros(raw.shape)
    if dividends is None or not len(dividends):
        return pd.DataFrame(y, index=raw.index, columns=raw.columns), 0
    base = raw.ffill(limit=GAP).shift(1).to_numpy(dtype=float)
    d = dividends.assign(ex_date=pd.to_datetime(dividends["ex_date"]), code=dividends["code"].astype(str),
                         amount=pd.to_numeric(dividends["amount"], errors="coerce"))
    i, j = raw.index.get_indexer(d["ex_date"]), raw.columns.get_indexer(d["code"])
    a = d["amount"].to_numpy(dtype=float)
    ok = (i >= 0) & (j >= 0) & np.isfinite(a)
    ok[ok] &= np.isfinite(base[i[ok], j[ok]]) & (base[i[ok], j[ok]] > 0)
    np.add.at(y, (i[ok], j[ok]), a[ok] / base[i[ok], j[ok]])
    return pd.DataFrame(y, index=raw.index, columns=raw.columns), int((~ok).sum())


def returns(open_: pd.DataFrame, close: pd.DataFrame, raw: pd.DataFrame | None = None, dividends: pd.DataFrame | None = None,
            clip: float = CLIP) -> dict:
    """夜（前の終値 → 寄り）・昼（寄り → 引け）・終値どうしのリターン。

    - 取引の無い日は 0（前の終値のまま）。次に取引のあった日は、前の終値からの値動きを受ける
    - 上場をやめた株は、最後の終値で手仕舞い、その後は現金（0）。最初の値段の日とその前は「無い」
    - 前の終値を持ち越すのは GAP 営業日まで。それより長い空きの後に戻ってきたコードは、別の会社として「最初の値段の日」から数え直す
    - night・day・cc は配当を足さない列（入力に使う）。night_div・cc_div は配当込みの列（答え・損益・比べる相手）
    - ±clip にそろえるのは、配当を足した後。そろえない列（cc_raw・cc_div_raw）は参考（8.3）
    - priced は「その日に本物の値段があり、前の終値もある」（その日に売買できる）
    """
    held = close.ffill(limit=GAP)
    prev = held.shift(1)
    cc = held / prev - 1
    night = (open_ / prev - 1).where(open_.notna(), 0.0).where(prev.notna())
    day = (close / open_ - 1).where(open_.notna() & close.notna(), cc.where(close.notna(), 0.0)).where(held.notna())
    y, unplaced = dividend_yield(dividends, raw) if raw is not None and dividends is not None else (0.0, 0)
    priced = close.notna() & open_.notna() & prev.notna()
    return {"night": night.clip(-clip, clip), "day": day.clip(-clip, clip), "cc": cc.clip(-clip, clip), "cc_raw": cc,
            "night_div": (night + y).clip(-clip, clip), "cc_div": (cc + y).clip(-clip, clip), "cc_div_raw": cc + y,
            "yield": y, "unplaced": unplaced, "priced": priced}


def ex_window(index: pd.DatetimeIndex) -> np.ndarray:
    """配当金のデータを使えないときに、帳と比べる相手の両方から除く日（4.1 の代わりの主）。"""
    per = index.to_period("M")
    out = np.zeros(len(index), dtype=bool)
    for m in per.unique():
        pos = np.flatnonzero(per == m)
        weekdays = pd.bdate_range(m.start_time.normalize(), m.end_time.normalize())
        if m.month in EX_MONTHS:                          # 表が月の途中で終わるときは、平日で数えた最後の 5 日のうち、表にある日だけ
            whole = index[pos[-1]] >= weekdays[-1]
            out[pos[-EX_LAST:] if whole else pos[index[pos].isin(weekdays[-EX_LAST:])]] = True
        if m.month - 1 in EX_MONTHS:                      # 表が月の途中から始まるときも同じ
            whole = index[pos[0]] <= weekdays[0]
            out[pos[:EX_FIRST] if whole else pos[index[pos].isin(weekdays[:EX_FIRST])]] = True
    return out


# --------------------------------------------------------------------------- 調整後の値の向き（8.2 の 5）
def adjust_check(raw: pd.DataFrame, adj: pd.DataFrame, factor: pd.DataFrame) -> dict:
    """調整後の終値を、そのまま使えるか。1) 分割・併合の日に成り立つ割合 2) 最後の日に調整後＝調整前の会社の割合 3) 調整のずれの日の数。"""
    r, a, f = raw.to_numpy(dtype=float), adj.to_numpy(dtype=float), factor.to_numpy(dtype=float)[1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        rr, ar = r[1:] / r[:-1], a[1:] / a[:-1]
    both = np.isfinite(rr) & np.isfinite(ar) & (rr > 0) & (ar > 0)     # 前の日か当日に値段の無い日は数えない
    split = both & np.isfinite(f) & (np.abs(f - 1) > 1e-9)
    fs, ratio, inside = f[split], rr[split] / ar[split], np.abs(ar[split] - 1) <= CLIP
    as_f, as_inv = np.abs(ratio / fs - 1) <= ADJ_NEAR, np.abs(ratio * fs - 1) <= ADJ_NEAR
    way = "f" if as_f.sum() >= as_inv.sum() else "1/f"                 # 全部の分割の日で、合う数の多い方に 1 回で決める
    rate1 = float((inside & (as_f if way == "f" else as_inv)).mean()) if split.any() else 1.0
    last = np.isfinite(r[-1]) & np.isfinite(a[-1]) & (r[-1] > 0)
    rate2 = float((np.abs(a[-1][last] / r[-1][last] - 1) <= ADJ_SAME).mean()) if last.any() else float("nan")
    drift = int((both & ~split & (np.abs(ar - rr) > ADJ_DRIFT)).sum())
    beyond = ~inside                                                   # 分割・併合の日に、調整後の値が ±30% を超えて動いた
    shrunk = beyond & (np.abs(np.log(ar[split])) < np.abs(np.log(rr[split])))   # そのうち、調整で値動きが縮んだ（本当の大きな値動きらしい。8.8 の 72）
    return {"splits": int(split.sum()), "rate1": rate1, "way": way, "rate2": rate2, "last_n": int(last.sum()), "drift": drift,
            "beyond": int(beyond.sum()), "shrunk": int(shrunk.sum()), "ok": bool(rate1 >= ADJ_OK and rate2 >= ADJ_OK and drift == 0)}


def _splits_note(a: dict) -> str:
    """分割・併合の日に ±30% を超えて動いた日の内わけ（数だけ。無ければ空）。a ＝ adjust_check の返り値。"""
    if not a["beyond"]:
        return ""
    return (f"分割・併合の日に ±{CLIP:.0%} を超えて動いた {a['beyond']:,} 日のうち、調整で値動きが縮んだ {a['shrunk']:,} 日・"
            f"縮まない {a['beyond'] - a['shrunk']:,} 日（縮まない日は、係数か日付の誤りのおそれ）")


def caution(info: dict) -> list[str]:
    """予行の ⚠（8.8 の 72）: 係数から作り直した後の「成り立つ割合」が、止める線（ADJ_STOP）には届いて、ADJ_OK に届かないとき。info ＝ adjusted の 3 つ目。"""
    if not info["rebuilt"] or info["again"]["rate1"] >= ADJ_OK:
        return []
    a = info["again"]
    return [f"⚠ 調整後の値: 係数から作り直した後の「成り立つ割合」が {a['rate1']:.1%} で、{ADJ_OK:.1%} に届かない"
            f"（{ADJ_STOP:.1%} には届いているので、止めない。8.8 の 72）。{_splits_note(a)}"]


def rebuild(raw_open: pd.DataFrame, raw: pd.DataFrame, factor: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """調整後の始値・終値を、係数から作り直す。向き（分割の日より前の値に係数を掛ける／割る）は、
    分割の日の前日比の絶対値のまん中が小さい方に、全部の会社で 1 回で決める。"""
    g = factor.to_numpy(dtype=float)
    g = np.where(np.isfinite(g) & (g > 0), g, 1.0)
    back = np.cumprod(g[::-1], axis=0)[::-1]                           # その日から最後の日までの係数の積
    later = np.vstack([back[1:], np.ones((1, g.shape[1]))])            # その日より後の係数の積
    r = raw.to_numpy(dtype=float)
    split = np.abs(g[1:] - 1) > 1e-9
    best = None
    for name, k in (("掛ける", later), ("割る", 1.0 / later)):
        a = r * k
        with np.errstate(divide="ignore", invalid="ignore"):
            jump = np.abs(a[1:] / a[:-1] - 1)[split]
        jump = jump[np.isfinite(jump)]
        size = float(np.median(jump)) if len(jump) else 0.0
        if best is None or size < best[0]:
            best = (size, name, k)
    _, name, k = best
    return raw_open * k, raw * k, name


def adjusted(panel: Panel) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """計算に使う調整後の始値・終値。点検（8.2 の 5）を通ればそのまま、通らなければ係数から作り直す。

    作り直した後も、分割・併合の日に ±30% を超えて動いた日が多ければ（成り立つ割合が ADJ_STOP に届かなければ）、向きか読み方の誤りとみて止める。
    ADJ_STOP から ADJ_OK までの間は、止めずに、caution が予行の ⚠ にする（8.8 の 72）。
    """
    first = adjust_check(panel.raw, panel.close, panel.factor)
    if first["ok"]:
        return panel.open, panel.close, {"first": first, "rebuilt": False}
    open_, close, way = rebuild(panel.raw_open, panel.raw, panel.factor)
    again = adjust_check(panel.raw, close, panel.factor)
    if again["rate1"] < ADJ_STOP:
        raise J.Stop(f"調整後の値を係数から作り直しても、分割・併合の日の値動きが ±{CLIP:.0%} に収まる割合が {again['rate1']:.1%} で、"
                     f"{ADJ_STOP:.1%} に届かない（分割・併合の日 {again['splits']:,}。{_splits_note(again)}）。"
                     f"計算を止めて、判定しない（docs/survivorship.md 8.2 の 5・8.8 の 72）")
    return open_, close, {"first": first, "rebuilt": True, "way": way, "again": again}


# --------------------------------------------------------------------------- 財務の項目名（8.2 の 6。名前と数だけ）
def fins_fields(root: Path = J.DATA_DIR, plan: str | None = None) -> dict:
    root = Path(root)
    state = J.load_state(root)
    plan = plan or only_plan(state)
    days = plan_days(state, "fins", plan)
    out: dict = {"days": len(days), "rows": sum(int(state["items"]["fins"][d]["rows"]) for d in days), "fields": [], "types": {},
                 "wanted": {k: False for k in FINS_WANTED}}
    if not days:
        return out
    names = [str(c) for c in pd.read_csv(J.day_file(root, "fins", days[-1]), dtype=str, compression="gzip", nrows=0).columns]
    out["fields"] = names
    out["wanted"] = {k: J.pick(names, k) is not None for k in FINS_WANTED}
    doc_f = J.pick(names, "DocType", "TypeOfDocument")
    if doc_f:
        types: dict[str, int] = {}
        for d in days:
            head = pd.read_csv(J.day_file(root, "fins", d), dtype=str, compression="gzip", nrows=0).columns
            if doc_f not in head:
                continue
            for k, v in pd.read_csv(J.day_file(root, "fins", d), dtype=str, compression="gzip", usecols=[doc_f])[doc_f].value_counts().items():
                types[str(k)] = types.get(str(k), 0) + int(v)
        out["types"] = dict(sorted(types.items(), key=lambda kv: -kv[1]))
    return out


# --------------------------------------------------------------------------- 点検（8.7 の 2。数と名前だけで、成績は出さない）
def check(root: Path = J.DATA_DIR, universe: Path = UNIVERSE, trading_days: set[str] | None = None, plan: str | None = None,
          log: Callable[[str], None] | None = print) -> tuple[list[str], list[str]]:
    """計算の前の点検。返り値は（出す行、⚠ の行）。⚠ が 1 行でもあれば、判定の計算はしない。"""
    root = Path(root)
    p = load_panel(root, plan, log=log)
    idx = p.close.index
    pct = lambda x: "–" if not np.isfinite(x) else f"{x:.1%}"
    some = lambda xs, n=5: "、".join(xs[:n]) + (f" ほか {len(xs) - n}" if len(xs) > n else "")
    L = ["確かめ直しの点検（docs/survivorship.md 8.7 の 1〜4。数と名前だけで、値動きの成績は出さない）",
         f"- 取ったもの: プラン {p.plan}、日足 {len(idx):,} 日（{idx[0]:%Y-%m-%d}〜{idx[-1]:%Y-%m-%d}）、会社 {p.close.shape[1]:,}"]
    W: list[str] = []
    n_warn = sum("⚠" in x for x in J.status_lines(J.fetch_status(root, trading_days))[:-1])
    if n_warn:
        W.append(f"⚠ 取得の記録に ⚠ が {n_warn} 行ある（./cfd jquants status で見る。1 行でも残っていれば、判定の計算はしない。8.2 の 8）")
    else:
        L.append("- 取得の記録: ⚠ は無い")
    L.append(f"- 取引のほとんど無かった日（休みの日と同じに扱って外す）: {len(p.closed)} 日" + (f"（{some(p.closed)}）" if p.closed else ""))
    if p.doubles:
        W.append(f"⚠ 同じ日に同じコードが 2 行以上ある（{p.doubles:,} 行）。どちらを使うか決まっていないので、計算しない")
    if p.odd_dates:
        W.append(f"⚠ 行の日付がファイルの日と違う日足 {len(p.odd_dates)} 日: {some(p.odd_dates)}")
    try:
        _, _, info = adjusted(p)
        a = info["first"]
        note = _splits_note(info["again"] if info["rebuilt"] else a)
        L.append(f"- 調整後の値（8.2 の 5）: 分割・併合の日 {a['splits']:,}、1) 成り立つ割合 {pct(a['rate1'])}（係数の向き {a['way']}）、"
                 f"2) 最後の日に調整後＝調整前の会社 {pct(a['rate2'])}（{a['last_n']:,} 社のうち）、3) 調整のずれ {a['drift']:,} 日 → "
                 + ("そのまま使う" if not info["rebuilt"] else
                    f"係数から作り直す（分割の日より前の値に係数を{info['way']}。作り直した後の 1) は {pct(info['again']['rate1'])}）")
                 + (f"。{note}" if note else ""))
    except J.Stop as e:
        W.append(f"⚠ {e}")
    lists, skipped = month_lists(root, p.plan)
    if skipped:
        W.append(f"⚠ 返ってきた行の日付が指定と違う一覧 {len(skipped)}（使わない）: {some(skipped)}")
    if not lists:
        return L, [*W, "⚠ 月末の一覧が 1 つも無い（その時点の TOPIX500 を作れない）"]
    sizes = list_sizes(lists)
    L.append(f"- 月末の一覧: {len(lists):,} 個（{min(lists)}〜{max(lists)}）")
    cats = sizes.drop(columns=["rows", "topix500"]).sum().sort_values(ascending=False)
    L.append("- 規模の区分の名前と数（全部の一覧の合計）: " + "、".join(f"{k} {int(v):,}" for k, v in cats.items()))
    markets = pd.concat([df["market"] for df in lists.values()]).value_counts()
    L.append("- 市場区分のコードと数（全部の一覧の合計）: " + "、".join(f"{k or '（空）'} {int(v):,}" for k, v in markets.items()))
    n500 = sizes["topix500"]
    L.append(f"- TOPIX500 の数（一覧ごと）: 最小 {int(n500.min())}（{n500.idxmin()[:7]}）〜最大 {int(n500.max())}（{n500.idxmax()[:7]}）")
    odd = n500[(n500 < SIZE_RANGE[0]) | (n500 > SIZE_RANGE[1])]
    if len(odd):
        W.append(f"⚠ TOPIX500 の数が {SIZE_RANGE[0]}〜{SIZE_RANGE[1]} の外の一覧 {len(odd)}: "
                 + some([f"{d[:7]}（{int(v)}）" for d, v in odd.items()]))
    ghosts = sorted({c for df in lists.values() for c in df.loc[df["scale"].isin(TOPIX500), "code"]} - set(p.close.columns))
    if ghosts:
        W.append(f"⚠ 一覧では TOPIX500 なのに、日足に 1 行も無いコード {len(ghosts)}: {some(ghosts)}（データの抜けのおそれ）")
    start = spell_starts(p.close)
    back = int(((np.diff(start, axis=0) > 0) & (start[:-1] >= 0)).any(axis=0).sum())
    L.append(f"- {GAP} 営業日より長く値段の無い期間をはさんで戻ってきたコード: {back:,}（戻った後は、別の会社として扱う）")
    member = topix500(lists, idx, p.close.columns)
    on = member.to_numpy() & p.close.notna().to_numpy()
    days_on = on.sum(axis=1)
    if days_on.any():
        first = idx[np.flatnonzero(days_on > 0)[0]]
        live = days_on[days_on > 0]
        L.append(f"- その時点の TOPIX500: 最初の日 {first:%Y-%m-%d}。その日に値段のある会社の数は 最小 {int(live.min())}〜最大 {int(live.max())}")
    if Path(universe).exists():
        tickers = pd.read_csv(universe, dtype=str)["ticker"].dropna().tolist()
        cur = current_members(p.close.columns, tickers)
        L.append(f"- 今の 490 社（{universe}）: {len(tickers):,} 社のうち、J-Quants に見つかった {int(cur.sum()):,} 社・"
                 f"見つからない {len(tickers) - int(cur.sum()):,} 社")
        out = pd.Series((on & ~cur[None, :]).sum(axis=1) / np.maximum(days_on, 1), index=idx)[days_on > 0]
        if len(out):
            L.append("- その時点の TOPIX500 のうち、今の 490 社に入っていない会社の割合（年ごとの平均）: "
                     + "、".join(f"{y}: {v:.0%}" for y, v in out.groupby(out.index.year).mean().items()))
    else:
        W.append(f"⚠ 今の 490 社の一覧（{universe}）が無い（対照の版と、使っていない会社での確認に要る）")
    f = fins_fields(root, p.plan)
    L.append(f"- 財務: {f['days']:,} 日分・{f['rows']:,} 行。項目名: " + ("、".join(f["fields"]) or "–"))
    L.append("- 確かめ直しで使う項目（8.2 の 6）: " + "、".join(f"{k} {'ある' if v else '無い'}" for k, v in f["wanted"].items()))
    if f["types"]:
        L.append("- 書類の種類と数: " + "、".join(f"{k} {v:,}" for k, v in f["types"].items()))
    miss = [k for k in FINS_MUST if not f["wanted"][k]]
    if miss:
        W.append(f"⚠ 財務に、要る項目が無い: {'・'.join(miss)}（予想の引き上げの検証は作れない。8.2 の 6）")
    return L, W
