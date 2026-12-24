"""その日までに発表された、いちばん新しい会社の数字（docs/jquants_added.md 1.3・1.4）と、発表の表（2.2 の番号が使う）。

財務の開示（J-Quants の /fins/summary）を、会社ごとに、開示の順に 1 回だけ読んで、「どの書類が、今期の予想・いちばん新しい財産・
終わった期の実績を決めているか」を、開示のたびに控える。選ぶ日 s の数字は、s までの控えのいちばん後ろを見るだけなので、先の開示は入らない。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .. import fins_events as F
from .. import jquants as J
from .. import survivorship as S

LATE = 20 * 3600                            # これより後の開示は、次の日に出たものとみなす（1.1）
YEAR_OLD, ASSET_OLD = 400, 200              # 本決算の数字・財産と株の数を使わなくなる日数（1.3）
FY_BEFORE, FY_AFTER = 4, 15                 # 今期の終わりが、s よりこの月数より前・後なら、その会社は使わない（1.3）
EDGE = 5                                    # 期の終わりの 5 営業日前（1.4）
NEAR = 0.10                                 # 株の数の倍率が、近いほうから 1 割より離れていれば、決められない（1.4）
PRICE_DAYS = 10                             # s に値段が無いときに見る営業日の数（1.4）
TWELVE = (355, 375)                         # 12 か月の期とみなす日数（20 日締め・52〜53 週の会社も入る）
EIGHTEEN = 18                               # 決算期を変えるときの、いちばん長い期（月。会社計算規則 59 条）。これより長い期は、日付の誤り
REVISION, DIVIDEND, ODD = 5, 6, -1          # 書類の種類（1〜3 ＝ 四半期・4 ＝ 本決算・0 ＝ 使わない）
ANNUAL = F.ANNUAL
KIND_NAMES = {**F.KIND_NAMES, DIVIDEND: "配当予想の修正"}

# 使う項目の、実際の名前（無料の試しで確かめた。docs/survivorship.md 7 章）
NAMES = {
    "code": "Code", "date": "DiscDate", "time": "DiscTime", "no": "DiscNo", "doc": "DocType", "per_type": "CurPerType",
    "per_end": "CurPerEn", "fy_start": "CurFYSt", "fy_end": "CurFYEn", "nx_start": "NxtFYSt", "nx_end": "NxtFYEn",
    "np": "NP", "op": "OP", "sales": "Sales", "cfo": "CFO", "ta": "TA", "eq": "Eq", "sh": "ShOutFY", "tr": "TrShFY",
    "div": "DivAnn", "div1": "Div1Q", "div2": "Div2Q", "div3": "Div3Q", "div4": "DivFY",
    "f_np": "FNP", "f_op": "FOP", "f_od": "FOdP", "f_sales": "FSales", "f_eps": "FEPS",
    "f_div": "FDivAnn", "f_div1": "FDiv1Q", "f_div2": "FDiv2Q", "f_div3": "FDiv3Q", "f_div4": "FDivFY",
    "h_np": "FNP2Q", "h_op": "FOP2Q", "h_od": "FOdP2Q", "h_sales": "FSales2Q", "h_eps": "FEPS2Q",
    "n_np": "NxFNp", "n_op": "NxFOP", "n_sales": "NxFSales", "n_eps": "NxFEPS", "n_half": "NxFNp2Q",
    "n_div": "NxFDivAnn", "n_div1": "NxFDiv1Q", "n_div2": "NxFDiv2Q", "n_div3": "NxFDiv3Q", "n_div4": "NxFDivFY",
}
# 連結の欄が空のときに見る、単体の欄
ALONE = {
    "np": "NCNP", "op": "NCOP", "sales": "NCSales", "ta": "NCTA", "eq": "NCEq",
    "f_np": "FNCNP", "f_op": "FNCOP", "f_od": "FNCOdP", "f_sales": "FNCSales", "f_eps": "FNCEPS",
    "h_np": "FNCNP2Q", "h_op": "FNCOP2Q", "h_od": "FNCOdP2Q", "h_sales": "FNCSales2Q", "h_eps": "FNCEPS2Q",
    "n_np": "NxFNCNP", "n_op": "NxFNCOP", "n_sales": "NxFNCSales", "n_eps": "NxFNCEPS", "n_half": "NxFNCNP2Q",
}
WANTED = (*NAMES.values(), *ALONE.values())
TEXTS, DATES = ("code", "doc", "no", "per_type"), ("per_end", "fy_start", "fy_end", "nx_start", "nx_end")
NUMBERS = tuple(k for k in NAMES if k not in (*TEXTS, *DATES, "date", "time"))
COMPARED = ("np", "f_np", "h_np", "n_np", "n_half")                               # 発表の表で、くらべる数字（連結か単体かを、控えておく）
FULL, HALF = ("f_np", "f_op", "f_od", "f_sales", "f_eps"), ("h_np", "h_op", "h_od", "h_sales", "h_eps")
PAID = ("f_div", "f_div1", "f_div2", "f_div3", "f_div4")
EARLY = ("1Q", "3Q", "4Q", "5Q")            # 期の種類がこれの業績予想の修正は、途中までの実績や予想を、通期の欄に入れたもの
SINGLE, GROUP = 1, 0                        # 会社の予想が、単体か・連結か（いちばん新しい決算短信で見る。−1 ＝ まだ分からない）
DAY = np.timedelta64(1, "D")
NEVER = -10 ** 7                            # 読めない日・無い日（日付は、1970-01-01 からの日数で持つ）
CLEAN = 2e-4                                # 分割の倍率が、小数 2 けたの数にこれだけ近ければ、その数とみなす（日足の係数は、1/3 が 0.333333 のように丸めてある）
NEW_YEAR = ("12-31", "01-01", "01-02", "01-03")   # 取引所の、年末年始の休み

# 数えるもの（点検に出す）
LATE_N, AGAIN_N, NO_FY_N = "次の日に回した開示", "訂正とみなした決算短信", "決算期の終わりが読めない開示"
ODD_N, NO_OWN_N = "変則決算・12 か月でない期の開示", "自分の株の数が空（0 とみなした）"
OWN_GAP_N = "自分の株の数が空だが、前か後の短信では、発行した株の 1% より多かったもの"
FIXED_N, SAME_N, LOST_N = "分割をはさんで株の数を直した決算短信", "分割をはさんだが、もう分割の後の株の数だった決算短信", "株の数が決められない決算短信"
FAR_N = "決算期の終わりが、開示の日から 15 か月より後で、日付の誤りとみた開示"
SOLO_N = "連結の予想を出している会社が、通期か半年分を、単体の数字だけで直した業績予想の修正（その予想は、連結のまま）"
EARLY_N = "期の途中までの数字を出した業績予想の修正（通期の予想とはみなさない）"
OLD_N = "もっと後の期の短信が、もう出ている、前の期の決算短信（財産・株の数・予想を替えず、発表とも数えない）"
MIXED_N = "連結の数字と単体の数字なので、前の書類や実績とくらべなかった開示"
TYPED_N = ("単体の決算短信で、予想が連結の欄にあるもの（単体の数字とみなした）", "単体の決算短信で、予想が単体の欄だけにあるもの")
NOTES = {1: "今期の途中に分割・併合があり、予想の配当を空にした", 2: "これからの分割・併合を織り込んだ予想の配当を、割って戻した",
         3: "これから併合する会社で、決められず、予想の配当を空にした", 4: "これから分割する会社で、決められず、予想の配当をそのまま使った"}


# --------------------------------------------------------------------------- 読み込み
def kind_of(doc) -> int:
    """書類の種類 → 番号。REIT とそのほかは 0（使わない）、変則決算は ODD（その会社を、12 か月の期に戻るまで使わない）。"""
    low = str(doc).strip().lower()
    if "reit" in low:
        return 0
    if low == "dividendforecastrevision":
        return DIVIDEND
    if "financialstatements" in low and low.startswith("otherperiod"):
        return ODD
    return F.doc_kind(low)


def _dates(text: pd.Series) -> pd.Series:
    return pd.to_datetime(text.fillna("").astype(str).str.replace(r"\D", "", regex=True).str.slice(0, 8), format="%Y%m%d", errors="coerce")


def _need(raw: pd.DataFrame, day: str = "") -> pd.DataFrame:
    """要る項目の名前が無ければ J.Stop（名前だけを直して 11 章に書く。5 章）。"""
    miss = [n for n in WANTED if n not in raw.columns]
    if miss:
        raise J.Stop(f"{day}財務に、足す検証に要る項目が無い: {'・'.join(miss)}（ある項目: {'、'.join(str(c) for c in raw.columns)}）")
    return raw


def table(raw: pd.DataFrame) -> pd.DataFrame:
    """取ったままの行（文字）を、使う形にそろえる。"""
    _need(raw)
    out = pd.DataFrame({k: raw[NAMES[k]].fillna("").astype(str).str.strip() for k in TEXTS}, index=raw.index)
    out["date"], out["sec"] = _dates(raw[NAMES["date"]]), F.seconds(raw[NAMES["time"]].fillna(""))
    for k in DATES:
        out[k] = _dates(raw[NAMES[k]])
    typed = out["doc"].str.lower().str.contains("nonconsolidated")                # 単体の決算短信。数字は、どちらの欄にあっても、単体の数字（業績予想の修正は、連結の欄なら連結・単体の欄なら単体）
    for k in NUMBERS:
        out[k] = pd.to_numeric(raw[NAMES[k]], errors="coerce")
        if k in ALONE:
            v, own = out[k], pd.to_numeric(raw[ALONE[k]], errors="coerce")
            out[k] = v.where(v.notna(), own)
            if k in COMPARED:
                out[f"{k}_own"] = (v.isna() & own.notna()) | typed                # 単体の数字
    out["kind"] = out["doc"].map(kind_of).astype(int)
    told = lambda names, cols: np.logical_or.reduce([pd.to_numeric(raw[names[k]], errors="coerce").notna() for k in cols])
    every = [k for k in ALONE if k[:2] in ("f_", "h_", "n_")]
    out["main"], out["own"] = told(NAMES, every), told(ALONE, every)              # 利益の予想が、連結の欄に・単体の欄に、1 つでもある
    out["basis"] = np.select([~out["kind"].between(1, ANNUAL), typed, out["main"], out["own"]], [-1, SINGLE, GROUP, SINGLE], default=-1)      # 決算短信の予想が、連結か単体か
    out["early"] = (out["kind"] == REVISION) & out["per_type"].str.upper().isin(EARLY)
    for k, cols in (("full", FULL), ("half", HALF)):
        out[f"solo_{k}"] = told(ALONE, cols) & ~told(NAMES, cols)                 # 通期・半年分の予想が、単体の欄だけ
    return out


def load(root: Path, plan: str, log: Callable[[str], None] | None = None) -> pd.DataFrame:
    """取った財務のファイルを読む（`state.json` にある、そのプランの「行あり」の日だけ）。"""
    root, parts = Path(root), []
    days = S.plan_days(J.load_state(root), "fins", plan)
    for i, day in enumerate(days):
        parts.append(_need(pd.read_csv(J.day_file(root, "fins", day), dtype=str, compression="gzip", usecols=lambda c: c in WANTED), f"{day} の"))
        if log and (i + 1) % 1000 == 0:
            log(f"  財務を読んでいる… {i + 1:,}/{len(days):,} 日")
    if not parts:
        raise J.Stop("財務のデータがまだ無い（./cfd jquants fetch）")
    return table(pd.concat(parts, ignore_index=True))                             # 文字のまま 1 つにしてから、1 回で直す（日ごとに直すと、何倍もかかる）


# --------------------------------------------------------------------------- 分割・併合
class Splits:
    """会社ごとの、分割・併合の権利落ちの日（行）と倍率 k（1 株が 2 株になれば 2）。行の範囲で、まとめて掛けた倍率と数を出す。"""

    def __init__(self, factor: np.ndarray, way: str = "f"):
        """factor ＝ 日足の係数（日 × 会社）。way ＝ その日の値動きが、係数どおり（"f"。2 株に分ければ 0.5）か、その逆（"1/f"）か（S.adjust_check）。"""
        f = np.asarray(factor, dtype=float)
        on = np.isfinite(f) & (f > 0) & (np.abs(f - 1) > 1e-9)
        j, i = np.nonzero(on.T)
        k = 1 / f[i, j] if way == "f" else f[i, j]
        big = np.maximum(k, 1 / k)
        near = np.round(big, 2)
        big = np.where((near > 1) & (np.abs(big / near - 1) <= CLEAN), near, big)
        k = np.where(k >= 1, big, 1 / big)
        self.rows = len(f)
        self.key = j.astype(np.int64) * (self.rows + 1) + i
        self.sum = np.concatenate([[0.0], np.cumsum(np.log(k))])

    def between(self, j: np.ndarray, after: np.ndarray, upto: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """権利落ちの行が after より後・upto までのものを、まとめて掛けた倍率と、その数。"""
        base = np.asarray(j, dtype=np.int64) * (self.rows + 1)
        lo, hi = (np.clip(np.asarray(x, dtype=np.int64), -1, self.rows - 1) for x in (after, upto))
        a = np.searchsorted(self.key, base + lo, side="right")
        b = np.maximum(np.searchsorted(self.key, base + hi, side="right"), a)
        return np.exp(self.sum[b] - self.sum[a]), b - a


def rows_of(index: pd.DatetimeIndex, days: np.ndarray) -> np.ndarray:
    """その日（1970-01-01 からの日数）か、その前の、最後の営業日の行。データの始まりより前は −1。終わりより後の日は、平日を数えて延ばす（年末年始の休みは除く）。"""
    days = np.asarray(days, dtype=np.int64)
    idx = index.to_numpy().astype("datetime64[D]")
    out = np.searchsorted(idx.astype(np.int64), days, side="right") - 1
    late = days > idx[-1].astype(np.int64)
    if late.any():
        there = days[late].astype("datetime64[D]")
        years = range(int(index[-1].year), int(there.max().astype("datetime64[Y]").astype(np.int64)) + 1971)
        rest = np.array([f"{y}-{d}" for y in years for d in NEW_YEAR], dtype="datetime64[D]")
        out[late] = len(idx) - 1 + np.busday_count(idx[-1] + DAY, there + DAY, holidays=rest)      # 最後の日の次の日から、その日まで
    return out


# --------------------------------------------------------------------------- 開示を順に読む
@dataclass
class Known:
    """選ぶ日 s の夜に分かっている数字（会社ごと。無ければ欠け）。"""

    v: dict[str, np.ndarray]
    at: dict[str, np.ndarray]               # 数字のもとの書類（docs の行。無ければ −1）

    def count(self, label: str, among: np.ndarray | None = None) -> int:
        on = self.v["div_note"] == next(k for k, v in NOTES.items() if v == label)
        return int((on if among is None else on & among).sum())


@dataclass
class Company:
    index: pd.DatetimeIndex
    codes: pd.Index
    raw: np.ndarray                         # 実際の終値（日 × 会社）
    splits: Splits
    docs: dict[str, np.ndarray]             # 使った書類（会社 → 開示の順）の数字。いちばん後ろの 1 行は「書類なし」（−1 で引くと、欠けになる）
    state: dict[str, np.ndarray]            # 書類ごとの控え（その書類まで読んだときの、今期と、数字のもとの書類）。いちばん前の 1 行は空
    events: pd.DataFrame                    # 発表の表（2.2・JM-38・39 が使う）
    counts: dict[str, int]
    _seen: dict[int, Known] = field(default_factory=dict)

    def as_of(self, s: int) -> Known:
        """営業日の行 s の夜に分かっている数字。"""
        if s not in self._seen:
            self._seen[s] = _known(self, s)
        return self._seen[s]


def build(t: pd.DataFrame, raw: pd.DataFrame, factor: pd.DataFrame, way: str = "f") -> Company:
    """t ＝ table の返り値。raw・factor ＝ 実際の終値と、分割・併合の係数（日 × 会社）。"""
    index, codes = raw.index, raw.columns
    late = t["sec"] > LATE
    t = t.assign(j=codes.get_indexer(t["code"]), day=t["date"] + pd.to_timedelta(late.astype(int), unit="D"), late=late)   # day ＝ 20 時の決まりで直した日
    t = t[(t["kind"] != 0) & t["date"].notna() & (t["j"] >= 0)]
    limit = t["day"] + pd.DateOffset(months=FY_AFTER)                             # これより後の決算期は、日付の誤り（書類の期なら、その書類を使わない・次の期なら、空とみなす）
    wrong = lambda start, end: (end > limit) & ~((end >= start + pd.Timedelta(days=TWELVE[1])) & (end < start + pd.DateOffset(months=EIGHTEEN)))      # 12 か月より長く、18 か月までの期は、決算期を変える会社
    far, ahead = wrong(t["fy_start"], t["fy_end"]), wrong(t["fy_end"] + pd.Timedelta(days=1), t["nx_end"])
    t = t.assign(nx_end=t["nx_end"].where(~ahead))[~far]
    order = pd.DataFrame({"j": t["j"], "day": t["day"], "date": t["date"], "sec": t["sec"].fillna(86400.0),        # 時刻の無いものは、その日の終わり
                          "stmt": ~t["kind"].isin([REVISION, DIVIDEND]), "no": t["no"]})                           # 同じ時刻なら、修正が先
    t = t.loc[order.sort_values(list(order.columns), kind="stable").index]
    docs: dict[str, np.ndarray] = {k: np.append(t[k].to_numpy(dtype=float), np.nan) for k in NUMBERS}
    docs |= {k: np.append(_day(t[k]), NEVER) for k in (*DATES, "date", "day")}
    docs |= {"j": np.append(t["j"].to_numpy(dtype=np.int64), -1), "kind": np.append(t["kind"].to_numpy(dtype=np.int64), 0),
             "no": np.append(t["no"].to_numpy(dtype=object), ""), "basis": np.append(t["basis"].to_numpy(dtype=np.int64), -1),
             "per_type": np.append(t["per_type"].str.upper().to_numpy(dtype=object), "")}
    docs |= {k: np.append(t[k].to_numpy(dtype=bool), False) for k in (*(f"{k}_own" for k in COMPARED), "solo_full", "solo_half", "main", "own", "early")}
    state, events, counts = _read(docs)
    counts |= {LATE_N: int(t["late"].sum()), FAR_N: int((far | ahead).sum())}
    typed = t["kind"].between(1, ANNUAL) & t["doc"].str.lower().str.contains("nonconsolidated")
    counts |= {TYPED_N[0]: int((typed & t["main"]).sum()), TYPED_N[1]: int((typed & ~t["main"] & t["own"]).sum())}
    splits = Splits(factor.to_numpy(dtype=float), way)
    _shares(docs, state, splits, index, counts)
    return Company(index=index, codes=codes, raw=raw.to_numpy(dtype=float), splits=splits, docs=docs, state=state, events=events, counts=counts)


def _day(s: pd.Series) -> np.ndarray:
    """日付 → 1970-01-01 からの日数。読めなければ NEVER。"""
    return np.where(s.notna(), s.to_numpy().astype("datetime64[D]").astype(np.int64), NEVER)


def _month(days: np.ndarray) -> np.ndarray:
    """日数 → 月の通し番号（同じ決算期を見分ける鍵）。読めない日は NEVER。"""
    known = days > NEVER
    return np.where(known, np.where(known, days, 0).astype("datetime64[D]").astype("datetime64[M]").astype(np.int64), NEVER)


def _shift(days: np.ndarray, years: int) -> np.ndarray:
    """years 年後（前）の同じ日。月の終わりの日は、月の終わりの日に。"""
    known = days > NEVER
    day = np.where(known, days, 0).astype("datetime64[D]")
    month = day.astype("datetime64[M]")
    first = lambda m, n: (m + np.timedelta64(n, "M")).astype("datetime64[D]")
    last = first(month, 1) - DAY == day
    there = first(month, 12 * years)
    end = first(month, 12 * years + 1) - DAY
    out = np.where(last, end, np.minimum(there + (day - month.astype("datetime64[D]")), end))
    return np.where(known, out.astype("datetime64[D]").astype(np.int64), NEVER)


def _twelve(start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """12 か月の期か。どちらかの日が読めなければ、12 か月とみなす。"""
    return (start == NEVER) | (end == NEVER) | ((end - start + 1 >= TWELVE[0]) & (end - start + 1 <= TWELVE[1]))


class _Last:
    """決算期ごとの、いちばん新しい書類と、「その日より前に出た中で、いちばん新しい書類」。"""

    def __init__(self) -> None:
        self.now: dict[int, tuple[int, int]] = {}
        self.old: dict[int, int] = {}

    def set(self, fy: int, i: int, day: int) -> None:
        got = self.now.get(fy)
        if got and got[1] < day:
            self.old[fy] = got[0]
        self.now[fy] = (i, day)

    def get(self, fy: int) -> int:
        got = self.now.get(fy)
        return got[0] if got else -1

    def before(self, fy: int, day: int) -> int:
        got = self.now.get(fy)
        return -1 if not got else got[0] if got[1] < day else self.old.get(fy, -1)


STATE = ("row", "ok", "start", "end", "full", "half", "div", "stmt", "ago", "year0", "year1", "year2", "year3")


def _read(d: dict[str, np.ndarray]) -> tuple[dict[str, np.ndarray], pd.DataFrame, dict[str, int]]:
    """会社ごとに、開示の順に読む（1.3）。返すのは、書類ごとの控え・発表の表・数。"""
    counts = dict.fromkeys((AGAIN_N, OLD_N, NO_FY_N, ODD_N, MIXED_N, SOLO_N, EARLY_N), 0)
    whole = _twelve(d["fy_start"], d["fy_end"])
    d["fy_start"] = np.where(d["fy_start"] > NEVER, d["fy_start"], np.where(d["fy_end"] > NEVER, _shift(d["fy_end"], -1) + 1, NEVER))
    nx_end = np.where(d["nx_end"] > NEVER, d["nx_end"], _shift(d["fy_end"], 1))   # 次の期の終わりが空なら、12 か月後（1.3）
    d["nx_end"], next_whole = nx_end, _twelve(d["fy_end"] + 1, nx_end)
    per = _month(d["per_end"])
    some = {k: np.logical_or.reduce([np.isfinite(d[c]) for c in cols]) for k, cols in (("full", FULL), ("half", HALF), ("div", PAID))}
    some = {k: v.tolist() for k, v in some.items()}
    pick = lambda main, first: np.where(d["kind"] == ANNUAL, d[first], d[main]).tolist()
    np_now, div_now, half_now = pick("f_np", "n_np"), pick("f_div", "n_div"), pick("h_np", "n_half")   # その書類が決める期（本決算なら次の期）の予想
    np_own, half_own, act_own = pick("f_np_own", "n_np_own"), pick("h_np_own", "n_half_own"), d["np_own"].tolist()
    basis, early, solo_full, solo_half = (d[k].tolist() for k in ("basis", "early", "solo_full", "solo_half"))
    j, kind, day, act = d["j"].tolist(), d["kind"].tolist(), d["day"].tolist(), d["np"].tolist()
    start, end, fys, whole, nx_end, next_whole = (x.tolist() for x in (d["fy_start"], d["fy_end"], _month(d["fy_end"]), whole, nx_end, next_whole))
    nxt = _month(np.array(nx_end, dtype=np.int64)).tolist()
    per = np.where(per > NEVER, per, _month(d["fy_end"]) - 12 + 3 * d["kind"]).tolist()
    month, firm, stale = _month(d["day"]).tolist(), np.full(len(j), -1), np.zeros(len(j), dtype=bool)      # firm ＝ その書類を読んだときの、会社の予想の出し方（連結か単体か）・stale ＝ OLD_N の書類
    keep = [(-1, False, NEVER, NEVER, *[-1] * 9)]
    ev, mixed = [], set()
    nan, now = float("nan"), None

    def beside(value: float, own: bool, other: float, theirs: bool) -> float:
        """value を、other とくらべてよければ、そのまま。片方が連結で、片方が単体なら、欠け。"""
        if own == theirs or value != value or other != other:
            return value
        mixed.add(i)
        return nan
    for i in range(len(j) - 1):
        if j[i] != now:
            now = j[i]
            full, half, paid = _Last(), _Last(), _Last()                          # 通期の予想・半年分の予想・配当の予想を決めている書類
            fc, dc, years, quarters, seen = {}, {}, {}, {}, set()                 # 空でない最後の予想（純利益・配当）・本決算・決算短信
            latest, cur, odd, newest = -1, (NEVER, NEVER, NEVER), None, NEVER
            usual, top = -1, NEVER                                                # いちばん新しい決算短信の予想が、連結か単体か・決算短信の、いちばん新しい期
        k, fy, firm[i] = kind[i], fys[i], usual
        if k == ODD or not whole[i]:
            counts[ODD_N] += 1
            last = end[i] if end[i] > NEVER else day[i]
            if cur[0] <= last:                                                    # もう次の期に入っていれば、前の短い期の書類（後から直した本決算など）では、外さない
                odd = start[i] if start[i] > NEVER else last, last                # この期の後の、12 か月の期の書類が出るまで、その会社は使わない
        elif fy == NEVER:
            counts[NO_FY_N] += 1
            continue
        elif k <= ANNUAL and (fy, k) in seen:
            counts[AGAIN_N] += 1
            continue
        elif k <= ANNUAL and per[i] < top:                                        # もっと後の期の短信が、もう出ている（元の書類がデータの始まりより前にある、古い期の訂正 など）
            counts[OLD_N], stale[i] = counts[OLD_N] + 1, True
            seen.add((fy, k))
            if k == ANNUAL:                                                       # 終わった期の数字（1 年前・2 年前 など）としてだけ使う
                years[fy], newest = i, max(newest, fy)
        else:
            annual = k == ANNUAL
            single = [k == REVISION and x[i] and usual == GROUP and not early[i] for x in (solo_full, solo_half)]      # 連結の会社の、単体だけの修正（通期・半年分の、それぞれ）
            no_full, no_half = (early[i] or x for x in single)                    # 利益の予想を読まない修正
            counts[SOLO_N] += any(single)
            counts[EARLY_N] += early[i]
            this = (end[i] + 1, nx_end[i], nxt[i]) if annual else (start[i], end[i], fy)      # この書類の予想が、どの期のものか
            target, today, twelve = this[2], day[i], not annual or next_whole[i]
            # 発表の表: この書類を読む前の、同じ決算期の予想とくらべる（本決算は、来期の予想と、終わった期の実績。来期が 12 か月でなければ、くらべない）
            last = (act[i], act_own[i]) if annual else fc.get(fy, (nan, False))
            rev = nan if k == DIVIDEND or no_full or not twelve else F.ratio(beside(np_now[i], np_own[i], *last), last[0])
            b, h = full.before(fy, today), half.before(fy, today)
            told = [nan if x < 0 else beside(value[x], own[x], act[i], act_own[i]) for x, value, own in ((b, np_now, np_own), (h, half_now, half_own))]
            ev.append((i, fy, rev, nan if annual else div_now[i], *((nan, NEVER) if annual else dc.get(fy, (nan, NEVER))), *told,
                       beside(np_now[i], np_own[i], act[i], act_own[i]) if annual and twelve else nan, twelve))
            # 控えを新しくする
            if k <= ANNUAL:
                seen.add((fy, k))
                quarters[per[i]] = latest = i
                usual = basis[i] if basis[i] >= 0 else usual                      # 予想の無い連結の短信では、変えない
                if per[i] <= month[i]:                                            # 開示の日より後の期は、日付の誤り
                    top = max(top, per[i])
                if annual:
                    years[fy], newest = i, max(newest, fy)
            if k <= ANNUAL or (k == REVISION and some["full"][i] and not no_full):
                full.set(target, i, today)
                if np_now[i] == np_now[i]:
                    fc[target] = np_now[i], np_own[i]
            if k <= ANNUAL or (k == REVISION and some["half"][i] and not no_half):
                half.set(target, i, today)
            if k <= ANNUAL or k == DIVIDEND or some["div"][i]:
                paid.set(target, i, today)
                if div_now[i] == div_now[i]:
                    dc[target] = div_now[i], today
            if this[1] > cur[1]:
                cur = this                                                        # 今期 ＝ 書類が指す、いちばん新しい決算期
            if not twelve:
                odd = this[:2]                                                    # 次の期が 12 か月でない
            elif odd is not None and (this[0] > odd[1] or (k <= ANNUAL and (start[i] >= odd[0] or end[i] >= odd[1]))):
                odd = None                                                        # 次の期に入ったか、その期からの決算短信が「12 か月の期」と示した（日付の誤りだった）
                if not TWELVE[0] <= cur[1] - cur[0] + 1 <= TWELVE[1]:
                    cur = this                                                    # まちがった期を、今期とみなしたままにしない
        c = cur[2]
        ago = -1 if latest < 0 else quarters.get(per[latest] - 12, -1)
        keep.append((i, odd is None and c > NEVER, cur[0], cur[1], full.get(c), half.get(c), paid.get(c), latest, ago,
                     *(years.get(newest - 12 * n, -1) for n in range(4))))
    state = {k: np.array(v, dtype=bool if k == "ok" else np.int64) for k, v in zip(STATE, zip(*keep, strict=True), strict=True)}
    counts[MIXED_N], d["firm"], d["stale"] = len(mixed), firm, stale
    e = pd.DataFrame(ev, columns=["doc", "fy", "rev", "div_new", "div_old", "div_told", "ago_np", "ago_half", "next_np", "whole"])
    at = e["doc"].to_numpy(dtype=np.int64)
    for name, k in (("j", "j"), ("kind", "kind"), ("day", "day"), ("act", "np"), ("start", "fy_start"), ("end", "fy_end")):
        e[name] = d[k][at]
    return state, e, counts


# --------------------------------------------------------------------------- 株の数と分割（1.4）
def _shares(d: dict, state: dict, splits: Splits, index: pd.DatetimeIndex, counts: dict) -> None:
    """決算短信ごとに、発行した株の数（sh_at）と自分の株の数（tr_at）を、開示の日の数え方に直す。決められなければ欠け。"""
    n = len(d["j"])
    d["row"] = rows_of(index, d["date"])                                          # 開示の日の行（休みの日なら、その前の営業日）
    at = np.unique(state["stmt"][state["stmt"] >= 0])                             # 使った決算短信（会社 → 開示の順）
    counts[NO_OWN_N] = int((np.isfinite(d["sh"][at]) & ~np.isfinite(d["tr"][at])).sum())
    big = pd.Series(d["tr"][at] / d["sh"][at] > 0.01).groupby(d["j"][at])         # 会社ごとに、開示の順
    beside = big.shift(1, fill_value=False) | big.shift(-1, fill_value=False)
    counts[OWN_GAP_N] = int((beside.to_numpy() & np.isfinite(d["sh"][at]) & ~np.isfinite(d["tr"][at])).sum())
    edge = rows_of(index, d["per_end"]) - EDGE
    k, many = splits.between(d["j"][at], edge[at] - 1, d["row"][at])              # 期の終わりの 5 営業日前から、開示の日まで
    before = np.full(n, -1)
    same = d["j"][at[1:]] == d["j"][at[:-1]]
    before[at[1:][same]] = at[:-1][same]                                          # 1 つ前の決算短信
    scale = np.ones(n)
    counts |= dict.fromkeys((FIXED_N, SAME_N, LOST_N), 0)
    for i, times in zip(at[many > 0], k[many > 0], strict=True):
        b = before[i]                                                             # −1 なら「書類なし」の行（株の数は欠け）
        here, there = d["row"][[b]], edge[i:i + 1] - 1                            # 1 つ前の数を、期の終わりの 5 営業日前の、その前の日の数え方に
        old = d["sh"][b] * scale[b] * splits.between(d["j"][[i]], here, there)[0][0] / splits.between(d["j"][[i]], there, here)[0][0]
        ratio = d["sh"][i] / old if old > 0 else np.nan
        if ratio > 0:
            nearest = times if abs(np.log(ratio / times)) < abs(np.log(ratio)) else 1.0
            scale[i] = times / nearest if abs(ratio / nearest - 1) <= NEAR else np.nan
        else:
            scale[i] = np.nan
        counts[LOST_N if np.isnan(scale[i]) else FIXED_N if abs(scale[i] - 1) > 1e-9 else SAME_N] += 1
    d["sh_at"], d["tr_at"] = d["sh"] * scale, np.nan_to_num(d["tr"]) * scale


# --------------------------------------------------------------------------- s の夜に分かっている数字
def _known(c: Company, s: int) -> Known:
    d, st, m = c.docs, c.state, len(c.codes)
    today = c.index[s]
    since = lambda t: (t - pd.Timestamp(0)).days
    day, cols, big = since(today), np.arange(m, dtype=np.int64), 10 ** 8
    owner = d["j"][st["row"]]
    p = np.searchsorted(owner * big + d["day"][st["row"]], cols * big + day, side="right") - 1        # その日までの、いちばん後ろの控え
    lo, hi = since(today - pd.DateOffset(months=FY_BEFORE)), since(today + pd.DateOffset(months=FY_AFTER))
    ok = (owner[p] == cols) & st["ok"][p] & (st["end"][p] >= lo) & (st["end"][p] <= hi)
    start, end = np.where(ok, st["start"][p], NEVER), np.where(ok, st["end"][p], NEVER)
    ptr = {k: np.where(ok, st[k][p], -1) for k in STATE[4:]}
    fresh = lambda k, days: day - d["day"][ptr[k]] <= days
    ptr["year0"] = np.where(fresh("year0", YEAR_OLD), ptr["year0"], -1)
    ptr["stmt"] = np.where(fresh("stmt", ASSET_OLD), ptr["stmt"], -1)
    for k, main in (("year1", "year0"), ("year2", "year0"), ("year3", "year0"), ("ago", "stmt")):
        ptr[k] = np.where(ptr[main] >= 0, ptr[k], -1)
    get = lambda name, k: d[name][ptr[k]]

    def forecast(main: str, first: str, k: str) -> np.ndarray:                    # 今期の最初は、前の期の本決算の「来期の予想」
        return np.where(d["kind"][ptr[k]] == ANNUAL, get(first, k), get(main, k))

    v = {"ok": ok, "fy_start": np.where(ok, start, np.nan), "fy_end": np.where(ok, end, np.nan)}
    v |= {f"f_{x}": forecast(f"f_{x}", f"n_{x}", "full") for x in ("np", "op", "sales", "eps")}
    v |= {"f_np_half": forecast("h_np", "n_half", "half"), "f_div": forecast("f_div", "n_div", "div")}
    v |= {x: get(x, "year0") for x in ("np", "op", "sales", "cfo", "div")} | {"year_ta": get("ta", "year0"), "year_eq": get("eq", "year0")}
    v |= {f"before_{x}": get(x, "year1") for x in ("np", "op", "sales", "cfo", "div", "ta", "eq")}
    v |= {"ta": get("ta", "stmt"), "eq": get("eq", "stmt")}
    v["debt"] = v["ta"] - v["eq"]
    near = np.isfinite(c.raw[max(s - PRICE_DAYS + 1, 0):s + 1])                   # s に値段が無ければ、10 営業日の中の、最後の終値
    r = np.where(near.any(axis=0), s - np.argmax(near[::-1], axis=0), s)
    v["price"] = c.raw[r, cols]

    def times(k: str, day: np.ndarray) -> np.ndarray:                             # 開示の日の数え方 → day の日の数え方（day のほうが前なら、割って戻す）
        told = d["row"][ptr[k]]
        return c.splits.between(cols, told, day)[0] / c.splits.between(cols, day, told)[0]
    every, own, here = get("sh_at", "stmt"), get("tr_at", "stmt"), np.full(m, s)
    v["cap"], v["cap_all"] = (v["price"] * x * times("stmt", r) for x in (every - own, every))     # 分割は、その値段の日までの分だけ
    v["shares"] = (every - own) * times("stmt", here)
    old = {"g_ta": get("ta", "ago"), "g_shares": (get("sh_at", "ago") - get("tr_at", "ago")) * times("ago", here)}
    with np.errstate(divide="ignore", invalid="ignore"):
        for k, now in (("g_ta", "ta"), ("g_shares", "shares")):
            v[k] = np.where(old[k] > 0, v[now] / old[k] - 1, np.nan)
        v["g_shares"] = np.where(np.abs(v["g_shares"]) < 1e-9, 0, v["g_shares"])   # 分割の倍率を掛けた後の、小数の端数を落とす（同じ値は、同じ順位に）
        v["div_now"], v["div_note"] = _dividend(c, s, ptr, v, start, end)
        v["div_yield"] = np.where(v["price"] > 0, v["div_now"] / v["price"], np.nan)
    return Known(v=v, at=ptr)


def _dividend(c: Company, s: int, ptr: dict, v: dict, start: np.ndarray, end: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """予想の配当（1 株・年間）を、s の株の数え方にそろえる（1.4）。2 つ目は、どう扱ったか（NOTES の番号。0 ＝ そのまま）。"""
    f_div, cols = v["f_div"], np.arange(len(start), dtype=np.int64)
    row = lambda days: rows_of(c.index, days)
    here = np.full(len(cols), s)
    inside = c.splits.between(cols, row(start - 1), here)[1] > 0
    times, many = c.splits.between(cols, here, np.maximum(row(end) - EDGE, s))
    f = 1 / times                                                                 # 1 株あたりの数字にかかる倍率（5 株を 1 株なら 5）
    y_start, last = c.docs["fy_start"][ptr["year0"]], row(c.docs["fy_end"][ptr["year0"]])
    at_end = c.splits.between(cols, last - EDGE, last)[0]                         # 終わった期の終わりに合わせた分割・併合
    mixed = c.splits.between(cols, row(y_start - 1), last - EDGE)[1] > 0          # その期の途中の分割・併合
    act = v["div"] / at_end
    known = np.isfinite(act) & (act > 0) & ~mixed
    ratio = f_div / np.where(known, act, np.nan)
    counted = np.abs(np.log(ratio / f)) < np.abs(np.log(ratio))                   # 1 より、f のほうに近い ＝ もう織り込んである
    note = np.select([~np.isfinite(f_div) | (f_div == 0), inside, many == 0, known & counted, known, f > 1], [0, 1, 0, 2, 0, 3], default=4)
    return np.where(note == 2, f_div / f, np.where((note == 1) | (note == 3), np.nan, f_div)), note
