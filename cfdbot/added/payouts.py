"""決算短信の「1 株の配当」から作る、配当の表（docs/jquants_added.md 1.5）。

値打ちの数え方（prices.py）に渡すだけで、選ぶ印には使わない（39 番の、学ぶための答えだけが、`until` を付けて使う）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import survivorship as S
from . import company as C

THREE_TWO, TWO_ONE = np.datetime64("2009-11-16"), np.datetime64("2019-07-16")   # 権利落ちの日が、1 営業日ずつ後ろにずれた日
TOO_BIG = 0.20                              # 1 回の配当が株価のこの割合以上なら、数え違いとみなす
ACTUAL, FORECAST = "実績", "予想"
EMPTY_N, FORECAST_N = "予想があったのに、実績が空だった（配当なしとみなした）", "実績がまだ出ていないので、予想の金額を使った"
SPLIT_FORECAST_N = "予想と権利落ちの間に分割・併合があり、足さなかった"
RESTORED_N, UNKNOWN_N = "分割・併合の後に出た実績を、元の数え方に戻した", "分割・併合の後に出た実績で、前の年が無く、足さなかった"
KEPT_N = "分割・併合の後に出た実績を、前の年とくらべて、そのまま使った"
HUGE_N = "株価の 20% 以上で、数え違いとみなして足さなかった"
COUNTS = (EMPTY_N, FORECAST_N, SPLIT_FORECAST_N, RESTORED_N, KEPT_N, UNKNOWN_N, HUGE_N)


def ex_rows(index: pd.DatetimeIndex, record: np.ndarray) -> np.ndarray:
    """権利が決まる日（1970-01-01 からの日数。休みなら、その前の営業日）→ 権利落ちの日の行。"""
    last = C.rows_of(index, record)
    era = lambda day: index.searchsorted(pd.Timestamp(day))
    return last - np.where(last - 3 < era(THREE_TWO), 3, np.where(last - 2 < era(TWO_ONE), 2, 1))


def _quarter_end(start: np.ndarray, end: np.ndarray, q: np.ndarray) -> np.ndarray:
    """決算期の始まりから 3 か月ごとの、四半期の終わりの日（期末は、決算期の終わりの日）。"""
    day = start.astype("datetime64[D]")
    month = day.astype("datetime64[M]")
    got = (month + 3 * q.astype("timedelta64[M]")).astype("datetime64[D]") + (day - month.astype("datetime64[D]")) - C.DAY
    return np.where(q == 4, end, got.astype(np.int64))


def _slots(c: C.Company, until: int | None) -> dict[str, np.ndarray]:
    """会社 × 決算期 × 四半期（4 ＝ 期末）ごとの、金額・もとの書類・実績か予想か。"""
    d = c.docs
    j, kind, end = d["j"].tolist(), d["kind"].tolist(), d["fy_end"].tolist()
    fy, nx_end = C._month(d["fy_end"]).tolist(), d["nx_end"].tolist()
    nxt = C._month(d["nx_end"]).tolist()
    start = d["fy_start"].tolist()
    act = np.column_stack([d[f"div{q}"] for q in range(1, 5)]).tolist()
    est = np.where((d["kind"] == C.ANNUAL)[:, None], np.column_stack([d[f"n_div{q}"] for q in range(1, 5)]),
                   np.column_stack([d[f"f_div{q}"] for q in range(1, 5)])).tolist()
    has = np.logical_or.reduce([np.isfinite(d[k]) for k in C.PAID]).tolist()
    seen_by = c.index[until].to_datetime64().astype("datetime64[D]").astype(np.int64) if until is not None else None
    use = ((d["kind"] != C.ODD) & (d["fy_end"] > C.NEVER) & (d["j"] >= 0) & ((d["day"] <= seen_by) if until is not None else True)).tolist()
    stale = d["stale"].tolist()
    rows: list[tuple] = []
    now, seen, out, info, newest, told, last = None, set(), {}, {}, {}, {}, None

    def close() -> None:
        for f in sorted(info):
            for q in range(1, 5):
                docs = [i for i in out.get(f, ()) if kind[i] >= q]
                if docs:
                    got = next(((act[i][q - 1], i) for i in docs if act[i][q - 1] == act[i][q - 1]), None)
                    if got:
                        rows.append((now, f, q, *info[f], *got, 0))
                    elif told.get((f, q), 0) > 0:
                        rows.append((now, f, q, *info[f], np.nan, docs[0], 2))    # 予想があったのに、空だった
                elif f == last and f in newest and est[newest[f]][q - 1] > 0:      # まだ 1 つも出ていない（いちばん新しい決算短信が指す期だけ）
                    rows.append((now, f, q, *info[f], est[newest[f]][q - 1], newest[f], 1))

    for i in range(len(j) - 1):
        if not use[i]:
            continue
        if j[i] != now:
            close()
            now, seen, out, info, newest, told, last = j[i], set(), {}, {}, {}, {}, None
        k, f = kind[i], fy[i]
        if k <= C.ANNUAL:
            if (f, k) in seen:
                continue
            seen.add((f, k))
            out.setdefault(f, []).append(i)
        info[f] = (start[i], end[i])
        if stale[i]:                                                              # もっと後の期の短信が、もう出ている: 実績だけを読む
            continue
        target = f
        if k == C.ANNUAL:
            target = nxt[i]
            info.setdefault(target, (end[i] + 1, nx_end[i]))
        if k <= C.ANNUAL or last is None:
            last = target
        if k <= C.ANNUAL or k == C.DIVIDEND or has[i]:
            newest[target] = i
            for q in range(1, 5):
                if est[i][q - 1] == est[i][q - 1]:
                    told[(target, q)] = est[i][q - 1]
    close()
    names = ("j", "fy", "q", "start", "end", "amount", "doc", "how")
    cols = list(zip(*rows, strict=True)) if rows else [[]] * len(names)
    return {k: np.array(v, dtype=float if k == "amount" else np.int64) for k, v in zip(names, cols, strict=True)}


def _price_before(c: C.Company, j: np.ndarray, ex: np.ndarray) -> np.ndarray:
    """権利落ちの日の前の、最後の実際の終値（S.dividend_yield と同じく、GAP 営業日まで持ち越す）。"""
    out = np.full(len(j), np.nan)
    cols, first = np.unique(j, return_index=True)                                 # j は会社の順に並んでいる
    for col, lo, hi in zip(cols, first, np.append(first[1:], len(j))[:len(cols)], strict=True):
        priced = np.append(-10 ** 6, np.flatnonzero(np.isfinite(c.raw[:, col])))
        r = priced[np.searchsorted(priced, ex[lo:hi] - 1, side="right") - 1]
        ok = ex[lo:hi] - 1 - r <= S.GAP
        out[lo:hi][ok] = c.raw[r[ok], col]
    return out


def _once(s: dict[str, np.ndarray], day: np.ndarray) -> np.ndarray:
    """同じ会社の、同じ四半期の終わりは、1 回だけ（行の番号を返す）。決算期を途中で変えた会社では、変える前と後の、両方の決算期に出る。

    「実績」を先に・同じなら、もとの書類の早いほう（最初に「実績」として出た金額）。予想は、どの書類にも実績が無いときだけ。
    """
    order = np.lexsort((s["doc"], np.array([0, 2, 1])[s["how"]], day, s["j"]))
    j, day = s["j"][order], day[order]
    first = np.ones(len(order), dtype=bool)
    first[1:] = (j[1:] != j[:-1]) | (day[1:] != day[:-1])
    return np.sort(order[first])


def table(c: C.Company, until: int | None = None) -> tuple[pd.DataFrame, dict[str, int]]:
    """配当の表（code・ex_date・amount・how）と、扱いごとの数。until を付けると、その日（行）の夜までに出た開示だけから、その日までの分を作る。"""
    s = _slots(c, until)
    counts = dict.fromkeys(COUNTS, 0)
    limit = len(c.index) - 1 if until is None else until
    if len(s["j"]):
        day = _quarter_end(s["start"], s["end"], s["q"])
        ex = ex_rows(c.index, day)
        ok = np.flatnonzero((ex <= limit) & ((s["q"] == 4) | (day < s["end"])))
        ok = ok[_once({k: v[ok] for k, v in s.items()}, day[ok])]
        s, ex = {k: v[ok] for k, v in s.items()}, ex[ok]
    else:
        ex = np.zeros(0, dtype=np.int64)
    inside = ex >= 1                                                              # 日足の始まりより前の分は、「前の年の配当」としてだけ見る
    j, how, final = s["j"], s["how"], s["amount"].copy()
    counts[EMPTY_N] = int((inside & (how == 2)).sum())
    told = c.docs["row"][s["doc"]]
    k, many = c.splits.between(j, np.where(how == 1, np.minimum(told, ex - 1), ex - 1), np.maximum(told, ex))
    lost = (how == 1) & (many > 0)                                                # 予想と権利落ちの間（どちらが先でも）に分割・併合
    counts[SPLIT_FORECAST_N], final[lost] = int((inside & lost).sum()), np.nan
    base = _price_before(c, j, ex)

    def big(i) -> np.ndarray:
        return final[i] >= TOO_BIG * base[i]

    unsure = (how == 0) & (many > 0)
    huge = big(slice(None)) & ~unsure
    final[huge] = np.nan
    counts[HUGE_N] = int(huge.sum())
    place = {key: i for i, key in enumerate(zip(j.tolist(), s["q"].tolist(), s["fy"].tolist(), strict=True))}
    for i in np.flatnonzero(unsure):                                              # 会社ごとに、古い決算期から
        amount, last = final[i], place.get((int(j[i]), int(s["q"][i]), int(s["fy"][i]) - 12))
        if amount == 0:
            continue
        if last is None or not final[last] > 0:
            counts[UNKNOWN_N], final[i] = counts[UNKNOWN_N] + int(inside[i]), np.nan
            continue
        old = final[last] / c.splits.between(j[[i]], ex[[last]] - 1, ex[[i]] - 1)[0][0]   # 前の年との間の分割を、掛けてそろえる
        back = amount * k[i]                                                      # もう新しい数え方なら、元の 1 株では k 倍
        final[i] = back if abs(np.log(back / old)) < abs(np.log(amount / old)) else amount
        if big(i):
            counts[HUGE_N], final[i] = counts[HUGE_N] + 1, np.nan
        else:
            counts[RESTORED_N if final[i] != amount else KEPT_N] += int(inside[i])
    on = inside & (final > 0)
    counts[FORECAST_N] = int((on & (how == 1)).sum())
    out = pd.DataFrame({"code": c.codes[j[on]], "ex_date": c.index[ex[on]], "amount": final[on], "how": np.where(how[on] == 1, FORECAST, ACTUAL)})
    return out.sort_values(["ex_date", "code"], kind="stable", ignore_index=True), counts
