"""オプションの指数（OVX・GVZ）は、原油・金の「次の週の値動きの大きさ」の予想に足しになるか（OI-1。docs/option_vol.md。2026-12-22 に事前登録）。

儲けの検証ではない（上がるか下がるかは当てない）。1 回だけ計算する。決まりは docs/option_vol.md 2 章で、ここでは変えない。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .context import ET, yahoo_csv_frame
from .stats import expected_max_z

PRODUCTS = {"OI-1a": {"name": "原油", "bars": "fut_wti", "index": "ovx", "label": "OVX", "from": 2010, "step": pd.Timestamp("2020-05-01")},
            "OI-1b": {"name": "金", "bars": "fut_gold", "index": "gvz", "label": "GVZ", "from": 2011, "step": None}}
#   step: この日から 1 になる数字を、予想 A と B の両方に足す（原油の ETF が、2020-04 に中身の持ち方を変えたため。docs/option_vol.md 2.3）
RESULT: dict = {"date": "2026-12-22", "words": {"OI-1a": "足しになる", "OI-1b": "足しにならない"}, "trials": 105}  # 1 回計算して docs/option_vol.md 10 章に書いた（書いてあれば、印のファイルが無い別の機械でも動かさない）
MARKER = Path("data") / "context" / "OI1_DONE.json"            # 計算した印（消さない）
TRIALS = 115                           # 参考の列の線に使う数: 今までの 103 ＋ この 2 つ ＋ 順番待ちの 10 個。どの順番で計算しても、甘くならない（docs/option_vol.md 2.5）
AHEAD = 5                              # 当てるのは、その日の後の 5 営業日の値幅の平均
MIN_RANGE = 0.0005                     # 値幅が 0.05% に満たない日は使わない（取引の記録が無い行）
MAX_AGE = 7                            # 指数の値が 7 日より古ければ、その日は使わない
FLOOR = 1e-4                           # 対数にする前の下の限り（0 の対数は無いため）
CLIP = 4.0                             # 値動きの向きの上と下の限り
WARMUP = 500                           # 学べる日がこれに届いた年の、次の年から当てる
T_MIN = 1.65                           # 判定の線（1 回目として。全期間・後半とも）
SHARE_MIN = 95.0                       # 日付をずらした偶然より良い割合の線（%）
SHIFTS, EDGE = 200, 250                # ずらす回数と、ずらす日数のいちばん小さい数
LINK = 3                               # t 値で差し引く、となりの月とのつながり（か月）
GOOD, UNSURE, BAD = "足しになる", "まだ判断できない", "足しにならない"
MIN_MONTHS = 60                        # これに届かなければ判定しない
SHORT = "数が足りない（判定しない）"
OUT = "計算しない（点検の ⚠）"         # ⚠ が残って直せない商品（指令役が外したもの。docs/option_vol.md 5 章）
FLIPS, SEED = 10_000, 20261222         # 符号をでたらめに入れ替える回数と、乱数の種
FEW, OLD = 150, 10                     # 点検の線: 予想できる月の数・終わりの古さ（日）
UNUSED, ODD, NO_INDEX = 1.0, 10.0, 1.0                # 点検の線（%）: 取引の記録が無い日・高値と安値の幅がとても狭い日・指数の無い日
LEVELS = (5.0, 500.0)                  # 指数の値が、この外にあれば止める
WARNINGS = tuple(f"{key}:{n}" for key in PRODUCTS for n in range(1, 7))       # ⚠ の名前（商品の記号:⚠ の番号）。指令役が見た ⚠ を、名指しで通すため
NARROW, NARROW_ODD = 1.5, 0.9          # 値幅の記録が狭い印: 値幅の平均 ÷ 終値の動きの平均が、どれかの年でこれに届かない／奇数の月が偶数の月のこれに届かない


class NotReady(Exception):
    """データの用意ができていない（計算しない）。"""


# --------------------------------------------------------------------------- 日足と指数（2.2）
def read_bars(path: str | Path) -> pd.DataFrame:
    """日足（日付の順。始値・高値・安値・終値）。直し方は context.yahoo_csv_frame と同じで、日付は CSV の date のまま。"""
    f = yahoo_csv_frame(path)
    f.index = (f.index.tz_convert(ET) + pd.Timedelta(hours=6)).tz_localize(None).normalize()          # yahoo_csv_frame の時刻は、前の日の 18 時
    return f


def read_index(path: str | Path) -> pd.Series:
    """オプションの指数。attrs["via"] は出どころ（FRED か、代わりの Yahoo）。"""
    f = pd.read_csv(path).dropna(subset=["value"])
    s = pd.Series(f["value"].to_numpy(float), index=pd.DatetimeIndex(pd.to_datetime(f["date"])))
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.attrs["via"] = str(f["via"].iloc[-1]) if "via" in f and len(f) else "FRED"
    return s


def _file(data, kind: str, name: str) -> Path:
    p = Path(data) / "context" / kind / f"{name}.csv"
    if not p.exists():
        raise NotReady(f"{p} が無い（./cfd context --only fred,yahoo で取る）")
    return p


def load(data, product: dict) -> tuple[pd.DataFrame, pd.Series]:
    """1 つの商品の、日ごとの値幅と終値の動き（days）と、指数。"""
    return days(read_bars(_file(data, "yahoo", product["bars"]))), read_index(_file(data, "fred", product["index"]))


def days(bars: pd.DataFrame) -> pd.DataFrame:
    """日ごとの値幅 range（前の日の終値も入れた高値と安値の比の対数）と、終値の動き change（対数）。使わない日は外す（attrs["dropped"]）。"""
    before = bars["close"].shift(1)
    out = pd.DataFrame({"range": np.log(np.maximum(bars["high"], before) / np.minimum(bars["low"], before)),
                        "change": np.log(bars["close"] / before)}).iloc[1:]
    small = out["range"] < MIN_RANGE
    kept = out[~small].copy()
    kept.attrs["dropped"] = list(out.index[small])
    return kept


# --------------------------------------------------------------------------- 予想の材料と、当てるもの（2.3）
def _log_mean(x: pd.Series, n: int) -> pd.Series:
    return np.log(x.rolling(n).mean().clip(lower=FLOOR))


def inputs(d: pd.DataFrame, step: pd.Timestamp | None = None) -> np.ndarray:
    """予想 A の材料: いつも同じ数（定数）と、過去の値動き 8 つ。step があれば、その日から 1 になる数字も。そろわない日は NaN。"""
    size = d["change"].abs()
    usual = size.rolling(22).mean().clip(lower=FLOOR)
    cols = [pd.Series(1.0, index=d.index), *(_log_mean(d["range"], n) for n in (1, 5, 22, 66)), *(_log_mean(size, n) for n in (5, 22)),
            *((d["change"].rolling(n).sum() / (usual * np.sqrt(n))).clip(-CLIP, CLIP) for n in (5, 22))]
    if step is not None:
        cols.append(pd.Series((d.index >= step).astype(float), index=d.index))
    return np.column_stack(cols)


def index_before(day: pd.DatetimeIndex, index: pd.Series, same_day: bool = False) -> np.ndarray:
    """日ごとの、指数の対数。その日より前の日付の、いちばん新しい値（same_day なら、その日の値も使う。参考だけ）。7 日より古ければ NaN。"""
    k = index.index.searchsorted(day, side="right" if same_day else "left") - 1
    out = np.full(len(day), np.nan)
    ok = k >= 0
    ok[ok] = (day[ok] - index.index[k[ok]]) <= pd.Timedelta(days=MAX_AGE)
    out[ok] = np.log(index.to_numpy()[k[ok]])
    return out


def target(d: pd.DataFrame, ahead: int = AHEAD) -> np.ndarray:
    """当てるもの: その日の後の ahead 日の、値幅の平均の対数。まだ終わっていない日は NaN。"""
    return np.log(d["range"].rolling(ahead).mean().shift(-ahead)).to_numpy()


# --------------------------------------------------------------------------- 前の年までで学び、次の年を当てる（2.4）
def _errors(day: pd.DatetimeIndex, x: np.ndarray, v: np.ndarray, y: np.ndarray, ahead: int) -> tuple[np.ndarray, np.ndarray]:
    """行ごとの、予想 A と予想 B の外れの 2 乗（当てない行は NaN）。A と B は、同じ行だけで学び、同じ行を当てる。"""
    both, ok = np.column_stack([x, v]), _usable(x, v, y)
    g, t, p = np.where(ok[:, None], both, 0.0), np.where(ok, y, 0.0), x.shape[1]
    a, b = np.full(len(y), np.nan), np.full(len(y), np.nan)
    gram, right, done = np.zeros((p + 1, p + 1)), np.zeros(p + 1), 0
    for first, last in _years(day):
        upto = max(first - ahead, 0)                                                                   # ここより前の行だけ、次の ahead 日が 1 月 1 日より前に終わっている
        gram += g[done:upto].T @ g[done:upto]
        right += g[done:upto].T @ t[done:upto]
        done = max(done, upto)
        if ok[:upto].sum() < WARMUP:
            continue
        rows = first + np.flatnonzero(ok[first:last])
        a[rows] = (y[rows] - x[rows] @ _fit(gram[:p, :p], right[:p])) ** 2
        b[rows] = (y[rows] - both[rows] @ _fit(gram, right)) ** 2
    return a, b


def _fit(gram: np.ndarray, right: np.ndarray) -> np.ndarray:
    """最小二乗の重み。学ぶ日に 1 度も出ていない材料（始まる前の段差）の重みは 0。"""
    w = np.zeros(len(right))
    use = np.diag(gram) > 0
    w[use] = np.linalg.solve(gram[np.ix_(use, use)], right[use])
    return w


def _usable(x: np.ndarray, v: np.ndarray, y: np.ndarray) -> np.ndarray:
    """材料・指数・当てるものが、全部そろっている日。"""
    return np.isfinite(x).all(axis=1) & np.isfinite(v) & np.isfinite(y)


def _years(day: pd.DatetimeIndex) -> list[tuple[int, int]]:
    """年ごとの、始めの行と終わりの行の次。"""
    cut = [0, *(np.flatnonzero(np.diff(day.year)) + 1), len(day)]
    return list(zip(cut[:-1], cut[1:]))


def forecast(day: pd.DatetimeIndex, x: np.ndarray, v: np.ndarray, y: np.ndarray, ahead: int = AHEAD) -> pd.DataFrame:
    """当てた日ごとの、外れの 2 乗（a ＝ 過去の値動きだけ、b ＝ 指数を足した形）。"""
    a, b = _errors(day, x, v, y, ahead)
    return pd.DataFrame({"a": a, "b": b}, index=day).dropna()


def monthly(e: pd.DataFrame, day: pd.DatetimeIndex, ahead: int = AHEAD) -> pd.Series:
    """月ごとの d（A の外れ − B の外れ）の平均。月の全部の日の「次の ahead 日」が終わっている、最後の月まで。"""
    return _by_month(e["a"] - e["b"], day, ahead)


def _by_month(x: pd.Series, day: pd.DatetimeIndex, ahead: int) -> pd.Series:
    m = x.groupby(x.index.to_period("M")).mean()
    return m[m.index < day[-ahead].to_period("M")]


def judged_months(day: pd.DatetimeIndex, ok: np.ndarray, ahead: int = AHEAD) -> pd.PeriodIndex:
    """予想できる月（外れは計算しない）。"""
    for first, _ in _years(day):
        if ok[:max(first - ahead, 0)].sum() >= WARMUP:
            rows = pd.Series(1.0, index=day)[ok & (np.arange(len(day)) >= first)]
            return _by_month(rows, day, ahead).index
    return pd.PeriodIndex([], freq="M")


# --------------------------------------------------------------------------- 判定（2.5）
def t_value(x) -> float:
    """ふつうの t 値と、となりの月とのつながり（3 か月まで）を差し引いた t 値の、小さいほう。"""
    return float(_t_rows(np.asarray(x, dtype=float)[None, :])[0])


def _t_rows(x: np.ndarray) -> np.ndarray:
    """行ごとの t_value。"""
    n = x.shape[1]
    mean = x.mean(axis=1)
    e = x - mean[:, None]
    plain = (e * e).sum(axis=1) / n
    linked = plain + 2 * sum((1 - k / (LINK + 1)) * (e[:, k:] * e[:, :-k]).sum(axis=1) for k in range(1, LINK + 1)) / n
    return np.minimum(mean / np.sqrt(plain / (n - 1)), mean / np.sqrt(np.where(linked > 0, linked, plain) / (n - 1)))


def shifts(n: int) -> np.ndarray:
    """日付をずらした偶然の、ずらす日数（EDGE 日から n − EDGE 日までを、等しい間で SHIFTS 個）。"""
    return np.linspace(EDGE, n - EDGE, SHIFTS).round().astype(int)


def word(first: float, later: float, t_later: float, t_all: float, share: float) -> str:
    """判定の言葉（1 回目として）。share は、日付をずらした偶然より良い割合（%）。"""
    if first > 0 and later > 0 and t_all >= T_MIN and share >= SHARE_MIN:
        return GOOD if t_later >= T_MIN else UNSURE
    return BAD


def judge(d: pd.DataFrame, index: pd.Series, step: pd.Timestamp | None = None) -> dict:
    """1 つの商品の判定。月が MIN_MONTHS に届かなければ、数字を出さずに SHORT。"""
    day, x, v, y = d.index, inputs(d, step), index_before(d.index, index), target(d)
    n = len(judged_months(day, _usable(x, v, y)))
    if n < MIN_MONTHS:                                                                                 # 先に数えて、足りなければ、当てはめもしない
        return {"word": SHORT, "months": n}
    m = monthly(forecast(day, x, v, y), day)
    rows = np.flatnonzero(np.isfinite(v))                                                              # 指数のある日だけの並び
    moved = []
    for k in shifts(len(rows)):
        w = np.full(len(v), np.nan)
        w[rows] = np.roll(v[rows], k)
        moved.append(float(monthly(forecast(day, x, w, y), day).mean()))
    half = len(m) // 2                                                                                 # 奇数なら、後半が 1 つ多い
    first, later = m.iloc[:half], m.iloc[half:]
    out = {"d": m, "months": len(m), "n1": len(first), "n2": len(later), "start": m.index[0], "end": m.index[-1], "split": later.index[0],
           "mean": float(m.mean()), "first": float(first.mean()), "later": float(later.mean()), "t": t_value(m), "t_later": t_value(later),
           "shifted": moved, "share": float(np.mean(np.array(moved) < m.mean()) * 100)}
    out["word"] = word(out["first"], out["later"], out["t_later"], out["t"], out["share"])
    return out


def flips(series: dict[str, pd.Series], n: int | None = None, seed: int = SEED) -> np.ndarray:
    """偶然でもいくつ通るか: 月ごとに、全部の系列の符号を同じ向きにそろえてでたらめに入れ替え、条件 1〜3 を満たす系列の数を、1 回ごとに返す。"""
    n = FLIPS if n is None else n
    table = pd.concat(series, axis=1).sort_index()
    rng = np.random.default_rng(seed)
    count = []
    for start in range(0, n, 1000):
        signs = rng.choice((-1.0, 1.0), size=(min(1000, n - start), len(table)))
        good = np.zeros(len(signs), dtype=int)
        for name in table:
            here = table[name].notna().to_numpy()
            z = signs[:, here] * table[name].to_numpy()[here]
            a, b = z[:, : z.shape[1] // 2], z[:, z.shape[1] // 2:]
            good += (a.mean(axis=1) > 0) & (b.mean(axis=1) > 0) & (_t_rows(b) >= T_MIN) & (_t_rows(z) >= T_MIN)
        count.append(good)
    return np.concatenate(count)


# --------------------------------------------------------------------------- 計算の前の点検（5 章。外れの比べは出さない）
def _width(d: pd.DataFrame) -> pd.DataFrame:
    """値幅の平均 ÷ 終値の動きの大きさの平均を、年ごとに、奇数の月と偶数の月に分けて（40 日に届かない所は出さない）。"""
    g = pd.DataFrame({"range": d["range"], "change": d["change"].abs()}).groupby([d.index.year, np.where(d.index.month % 2 == 1, "奇数の月", "偶数の月")])
    m, n = g.mean(), g.size()
    return (m["range"] / m["change"]).where(n >= 40).unstack().reindex(columns=["奇数の月", "偶数の月"])


def _narrow(d: pd.DataFrame, width: pd.DataFrame) -> bool:
    odd = d.index.month % 2 == 1
    ratio = [d["range"][m].mean() / d["change"][m].abs().mean() for m in (odd, ~odd)]
    return bool((width < NARROW).any(axis=None) or ratio[0] < NARROW_ODD * ratio[1])


def _look(data, product: dict) -> dict:
    """1 つの商品の、期間と数だけ。"""
    bars = read_bars(_file(data, "yahoo", product["bars"]))
    d, index = load(data, product)
    v, x, y = index_before(d.index, index), inputs(d, product["step"]), target(d)
    after = d.index > index.index[0]                                                                   # 指数の始まりの次の日から
    part = d[after]
    hl = np.log(bars["high"] / bars["low"]).reindex(part.index)
    months = judged_months(d.index, _usable(x, v, y))
    width = _width(part)
    raw = pd.read_csv(_file(data, "yahoo", product["bars"]))
    below = [t for t in d.attrs["dropped"] if t > index.index[0]]
    return {"bars_start": bars.index[0], "bars_end": bars.index[-1], "bars": len(bars), "index_start": index.index[0], "index_end": index.index[-1],
            "index": len(index), "via": index.attrs["via"], "low": float(index.min()), "high": float(index.max()),
            "minus": list(raw.loc[raw["close"] <= 0, "date"]), "unused": len(below), "unused_share": len(below) / (len(part) + len(below)) * 100,
            "big": list(part.index[part["range"] > 0.5]), "odd_share": float((hl < d["range"].rolling(22).mean()[after] / 5).mean() * 100),
            "no_index": float((~np.isfinite(v[after])).mean() * 100), "months": len(months), "from": months[0] if len(months) else None,
            "to": months[-1] if len(months) else None, "width": width, "narrow": _narrow(part, width)}


def check(data, today: pd.Timestamp | None = None) -> dict:
    """計算の前の点検。warnings が 1 つでもあれば、計算しない。商品ごとの codes は、⚠ の名前（WARNINGS のどれか。warnings と同じ並び）。"""
    today = pd.Timestamp.today().normalize() if today is None else today
    rows, warnings = {}, []
    for key, p in PRODUCTS.items():
        r = rows[key] = _look(data, p)
        r["warnings"], r["codes"] = [], []

        def warn(n: int, text: str) -> None:
            r["warnings"].append(f"⚠ {n}. {p['name']}: {text}")
            r["codes"].append(f"{key}:{n}")

        if r["months"] < FEW:
            warn(1, f"予想できる月が {r['months']} か月で、{FEW} に届かない")
        if r["from"] is None or r["from"].year != p["from"]:
            warn(1, f"予想を始める年が {r['from'].year if r['from'] is not None else '–'} 年で、見込みの {p['from']} 年と違う")
        for what, end in (("日足", r["bars_end"]), (p["label"], r["index_end"])):
            if (today - end).days > OLD:
                warn(2, f"{what}の終わりが {end:%Y-%m-%d} で、{OLD} 日を超えて古い")
        if r["unused_share"] > UNUSED:
            warn(3, f"取引の記録が無い日（値幅 0.05% 未満）が {r['unused_share']:.1f}% で、{UNUSED:g}% を超える")
        if r["odd_share"] > ODD:
            warn(4, f"高値と安値の幅がとても狭い日が {r['odd_share']:.1f}% で、{ODD:g}% を超える")
        if r["no_index"] > NO_INDEX:
            warn(5, f"指数の無い日が {r['no_index']:.1f}% で、{NO_INDEX:g}% を超える")
        if r["low"] < LEVELS[0] or r["high"] > LEVELS[1]:
            warn(6, f"{p['label']} の値が {LEVELS[0]:g}〜{LEVELS[1]:g} の外にある（{r['low']:g}〜{r['high']:g}）")
        warnings += r["warnings"]
    return {"rows": rows, "warnings": warnings}


def _dates(x) -> str:
    x = [f"{t:%Y-%m-%d}" if isinstance(t, pd.Timestamp) else str(t) for t in x]
    return "無い" if not x else "・".join(x[:12]) + (f" ほか {len(x) - 12} 日" if len(x) > 12 else "")


def check_lines(c: dict) -> list[str]:
    """点検の結果（期間と数だけ）。"""
    L = []
    for key, r in c["rows"].items():
        p = PRODUCTS[key]
        L += [f"{key} {p['name']}",
              f"- 日足: {r['bars_start']:%Y-%m-%d}〜{r['bars_end']:%Y-%m-%d}（{r['bars']:,} 日）。終値が 0 以下で外した日: {_dates(r['minus'])}",
              f"- {p['label']}: {r['index_start']:%Y-%m-%d}〜{r['index_end']:%Y-%m-%d}（{r['index']:,} 日。出どころ {r['via']}。値は {r['low']:.1f}〜{r['high']:.1f}）",
              f"- 予想できる月: {r['months']} か月" + (f"（{r['from']}〜{r['to']}）" if r["months"] else ""),
              f"- 指数の始まりの後で: 取引の記録が無い日 {r['unused']} 日（{r['unused_share']:.2f}%）・高値と安値の幅がとても狭い日 {r['odd_share']:.1f}%・指数の無い日 {r['no_index']:.2f}%・値幅が 50% を超える日 {_dates(r['big'])}",
              "- 値幅の平均 ÷ 終値の動きの平均（年ごとに、奇数の月／偶数の月）: "
              + "、".join(f"{y} 年 {a:.2f}／{b:.2f}" for y, a, b in r["width"].dropna().itertuples())]
        if r["narrow"]:
            L += [f"- 注: {p['name']}の値幅が、狭く記録されている年がある（取引の少ない限月の印）。{NARROW_NOTE}"]
        L += [""]
    return L + (c["warnings"] or ["⚠ は無い"])


NARROW_NOTE = "足しになっていても、手元の記録の穴を、指数が埋めただけかもしれない"


# --------------------------------------------------------------------------- 参考の表（4 章。判定しない）
WEAK_FLOOR = 0.001                     # 弱い形: その日の終値の動きが 0.1% に満たないときは、0.1% とみなす
MAIN = "判定した形（次の 5 日）"


def cuts(e: pd.DataFrame, day: pd.DatetimeIndex, ahead: int = AHEAD, without: int | None = None) -> dict:
    """指数を足すと、外れが何 % 小さくなったか（月ごとの平均どうしで。プラスなら小さくなった）と、t 値・ふつうの外れ。"""
    a, b = (_by_month(e[k], day, ahead) for k in ("a", "b"))
    keep = a.index.year != without
    a, b = a[keep], b[keep]
    half = len(a) // 2

    def cut(k) -> float:
        return float((1 - b[k].mean() / a[k].mean()) * 100)

    kept = e[(e.index.year != without) & (e.index.to_period("M") < day[-ahead].to_period("M"))]           # 判定に使った月の日だけ
    usual = [float(np.exp(np.sqrt(kept[k]).median()) - 1) * 100 for k in ("a", "b")]
    return {"months": len(a), "all": cut(slice(None)), "first": cut(slice(0, half)), "later": cut(slice(half, None)), "t": t_value(a - b), "usual": usual,
            "years": {int(y): cut(a.index.year == y) for y in sorted(set(a.index.year))}}


def weak_inputs(d: pd.DataFrame) -> np.ndarray:
    """案の一覧に書いた弱い相手: 終値の動きの大きさの、その日・5 日・22 日の平均だけ。"""
    size = d["change"].abs().clip(lower=WEAK_FLOOR)
    return np.column_stack([np.ones(len(d)), *(np.log(size.rolling(n).mean()) for n in (1, 5, 22))])


def references(d: pd.DataFrame, index: pd.Series, step: pd.Timestamp | None) -> dict[str, dict]:
    """判定した形と、参考の 4 つの形。"""
    day, x, v = d.index, inputs(d, step), index_before(d.index, index)
    main = forecast(day, x, v, target(d))
    return {MAIN: cuts(main, day),
            "1 日先を当てる形": cuts(forecast(day, x, v, target(d, 1), 1), day, 1),
            "案の一覧に書いた弱い相手とくらべた形": cuts(forecast(day, weak_inputs(d), v, target(d)), day),
            "指数の、その日の値を使った形": cuts(forecast(day, x, index_before(day, index, same_day=True), target(d)), day),
            "2020 年を除いた形": cuts(main, day, without=2020)}


BRENT = {"name": "ブレント", "bars": "fut_brent", "index": "ovx", "step": PRODUCTS["OI-1a"]["step"]}


def run(data, without: str | None = None) -> dict:
    """判定と参考の表。1 回だけ（止めるのは scripts/optvol_study.py）。without の商品は計算しない。"""
    out: dict = {"judged": {}, "refs": {}, "flips": None, "brent": None}
    for key, p in PRODUCTS.items():
        if key == without:
            out["judged"][key] = {"word": OUT}
            continue
        d, index = load(data, p)
        out["judged"][key] = j = judge(d, index, p["step"])
        if j["word"] != SHORT:
            out["refs"][key] = references(d, index, p["step"])
    series = {k: j["d"] for k, j in out["judged"].items() if "d" in j}
    if series:
        out["flips"] = flips(series)
    if out["judged"]["OI-1a"]["word"] in (SHORT, OUT):                                                 # ブレントも、同じ OVX を使うので出さない
        return out
    try:
        d, index = load(data, BRENT)
        day, x, v, y = d.index, inputs(d, BRENT["step"]), index_before(d.index, index), target(d)
        n = len(judged_months(day, _usable(x, v, y)))
        if n < MIN_MONTHS:                                                                             # 点検はブレントを見ないので、ここで数える
            raise NotReady(f"予想できる月が {n} か月で、{MIN_MONTHS} に届かない")
        out["brent"] = cuts(forecast(day, x, v, y), day)
    except NotReady as e:
        out["brent"] = str(e)
    return out


# --------------------------------------------------------------------------- 読み方（7 章。先に決めたもの）と、報告
PASSED = "指数を足すと、手元の日足だけのときより、来週の荒れ具合をよく当てられた。理由（先を読んでいるのか、1 日の中の細かい値動きや、ほかの市場の動きを映しているだけか）までは分からない"


def reading(words: list[str]) -> tuple[str, str, str]:
    """2 つの判定の言葉 → どの行か・読み方・次にすること。"""
    good = words.count(GOOD)
    if good == len(words):
        return ("2 つとも「足しになる」", PASSED,
                "EA は変えない・お金は入れない。荒れ具合で売り買いの量を変える検証（OI-2）を登録するかは、利用者が決める。指令役の勧めは「しない」（19 年のデータでは、量を変えた効き目は見分けられない見込み）")
    if good:
        return ("片方だけが「足しになる」", f"足しになった商品では、{PASSED}。片方だけなので、原油と金の差とは読まない（2 つとも手がかりがあっても、片方しか通らないことは、よくある。偶然で 1 つ通ることもある）",
                "EA は変えない・お金は入れない。荒れ具合で売り買いの量を変える検証（OI-2）は、指令役の勧めは「しない」。するなら、原油と金の両方で（通った片方だけを選ばない）")
    if all(w in (SHORT, OUT) for w in words):
        return ("計算できたものが 1 つも無い（「数が足りない」か、点検の ⚠）", "何も言えない", "閉じる。お金は入れない")
    return ("「足しになる」が 1 つも無い", "この長さのデータでは、足しになるとは言えなかった。「過去の値動きで足りている」という証拠ではない（先の手がかりが半分入った指数でも、作り物では 100 回のうち 30〜50 回ほどは通らない）",
            "荒れ具合で売り買いの量を変える検証（OI-2）は、閉じる（しない）。この検証も、同じ形で計算し直さない。お金は入れない")


def _s(x: float, digits: int = 1) -> str:
    return f"{x:+.{digits}f}".replace("-", "−")


def _cut_cells(c: dict) -> str:
    return f"{c['months']} | {_s(c['all'])}% | {_s(c['first'])}% | {_s(c['later'])}% | {_s(c['t'], 2)}"


def _verdict_rows(res: dict) -> list[str]:
    """1 章の表（判定）。"""
    line = expected_max_z(TRIALS)
    L = [f"| 商品 | 足した指数 | 外れが何 % 小さくなったか（2 乗でくらべて） | t 値（全期間） | t 値（後半） | 日付をずらした偶然より良い割合 | **判定** "
         f"| 参考: 今までの数え方で読んだ場合（全期間の t 値の線を、通し番号 {TRIALS} 個の {line:.2f} に） |", "|---|---|---|---|---|---|---|---|"]
    for key, j in res["judged"].items():
        p = PRODUCTS[key]
        name = f"| {p['name']}（{key}） | {p['label']} |"
        if j["word"] in (SHORT, OUT):
            L.append(f"{name} – | – | – | – | **{j['word']}**{'（予想できた月 ' + str(j['months']) + ' か月）' if 'months' in j else ''} | – |")
            continue
        r = res["refs"][key][MAIN]
        L.append(f"{name} {_s(r['all'])}% | {_s(j['t'], 2)} | {_s(j['t_later'], 2)} | {j['share']:.1f}% | **{j['word']}** | {j['word'] if j['t'] >= line else BAD} |")
    return L


def report_lines(res: dict, c: dict, made: str) -> list[str]:
    judged = res["judged"]
    mains = {PRODUCTS[k]["name"]: r[MAIN] for k, r in res["refs"].items()}
    L = ["# オプションの指数は、原油・金の「次の週の値動きの大きさ」の予想に足しになるか（OI-1）", "",
         f"計算した日時: {made}。決まりは docs/option_vol.md（計算の前に書いたもの）。**儲けの検証ではない**（上がるか下がるかは当てない）。1 回だけの計算で、やり直さない。", "",
         "「指数」は、これから 30 日でどれくらい荒れそうかを、みんながどう見ているかを、1 つの数字にしたもの（原油は OVX、金は GVZ。株の指数ではない）。", "",
         "## 1. 判定（1 回目として）", "", *_verdict_rows(res), ""]
    if mains:
        L += ["- ふつうの言い方だと: 来週の荒れ具合の見込みが、ふつう何 % 外れるか（まん中の日）は、"
              + "、".join(f"{n}で {m['usual'][0]:.1f}% → {m['usual'][1]:.1f}%" for n, m in mains.items()) + "（指数を足す前 → 足した後）",
              "- 上の表の % は、外れを 2 乗して平均した数字（大きく外れた日ほど、重く数える）。ふつうの言い方は、まん中の日だけの数字。だから、大きさが違い、向きが食い違うこともある。判定は、上の表でする（+ は外れが小さくなった、− は大きくなった印）。"
              "ふつうの言い方の数字がほとんど同じなら、「足しになる」と出ても、差はわずか"]
    L += [f"- 線: 前半・後半とも、外れが小さくなった（2 章の「判定した形」の行）／t 値が全期間・後半とも {T_MIN:g} 以上／日付をずらした偶然より良い割合が {SHARE_MIN:g}% 以上"]
    if res["flips"] is not None:
        f = res["flips"]
        n = sum(j["word"] == GOOD for j in judged.values())
        L.append(f"- **偶然でもいくつ通るか**: 今回「足しになる」と出たのは {n} つ。月ごとに符号をでたらめに入れ替えた {len(f):,} 回では、平均 {f.mean():.3f} つ（1 つ以上出た回が {(f >= 1).mean() * 100:.1f}%）"
                 + ("。通っても、先を読んでいるという意味ではない" if n else ""))
    L += ["- 「日付をずらした偶然より良い割合」は、値動きと無関係な数字を足した場合との比べ。過去の値動きを写しただけの指数でも、まん中で 80% ほどになり、t 値の線を超えれば、ほぼ必ず 95% を超える。高くても「独自の手がかりがある」証拠とは読まない"]
    L += [f"- {PRODUCTS[k]['name']}: 値幅が狭く記録されている年がある。{NARROW_NOTE}" for k, r in c["rows"].items() if r["narrow"] and judged[k]["word"] != OUT]
    spent = sum(j["word"] not in (SHORT, OUT) for j in judged.values())                                # 判定した分だけ数える
    L += [f"- `docs/review.md` の試した数は{f' {spent} つ増える' if spent else '増えない'}"]
    head, read, after = reading([j["word"] for j in judged.values()])
    L += ["", f"**読み方（計算の前に決めたもの）**: {head}", "", f"- {read}", f"- 次: {after}", "- どの結果でも、オプションの口座を開く・オプションを売り買いする話にはつなげない", "",
          "## 2. 参考（判定しない。ここから良いものを選ばない・作り直さない）", "",
          "| 商品 | 形 | 月の数 | 外れが何 % 小さくなったか（全期間） | 前半 | 後半 | t 値 |", "|---|---|---|---|---|---|---|"]
    for key, refs in res["refs"].items():
        L += [f"| {PRODUCTS[key]['name']} | {name} | {_cut_cells(x)} |" for name, x in refs.items()]
    if isinstance(res["brent"], dict):
        L += [f"| ブレント | OVX を足した形（次の 5 日） | {_cut_cells(res['brent'])} |"]
    elif res["brent"]:
        L += ["", f"- ブレント: 計算できなかった（{res['brent']}）"]
    if mains:
        L += ["", "- 「弱い相手」の行は、% が大きく出やすい（くらべる予想が下手なため。先のことを何も知らない数字を足しても、大きく出る）。「その日の値」の行は、次の日まで手に入らない数字を使った形。どちらも、大きくても、指数が良い証拠ではない"]
        L += ["", "**年ごとの、外れが何 % 小さくなったか**", "", "| 年 | " + " | ".join(mains) + " |", "|---|" + "---|" * len(mains)]
        L += [f"| {y} | " + " | ".join(f"{_s(m['years'][y])}%" if y in m["years"] else "–" for m in mains.values()) + " |"
              for y in sorted({y for m in mains.values() for y in m["years"]})]
    return [*L, "", "## 3. 計算の前の点検（書き写し）", "", *check_lines(c), ""]


# --------------------------------------------------------------------------- 1 回だけの印
def done(marker: Path) -> dict | None:
    """もう計算してあれば、その記録（無ければ None）。プログラムに書いた RESULT が先。読めない印も「計算した」とみなす。"""
    if RESULT:
        return dict(RESULT)
    if not Path(marker).exists():
        return None
    try:
        rec = json.loads(Path(marker).read_text(encoding="utf-8"))
        return rec if rec["words"] else {"date": "?", "words": {}}
    except Exception:  # noqa: BLE001
        return {"date": "?", "words": {}}


def mark(marker: Path, res: dict, lines: list[str], made: str) -> None:
    """判定を出したら、まず印を書く（報告の中身も入れておく。保存の途中で止まっても、結果が残るように）。"""
    marker = Path(marker)
    marker.parent.mkdir(parents=True, exist_ok=True)
    rec = {"date": made, "words": {k: j["word"] for k, j in res["judged"].items()}, "report": lines}
    marker.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
