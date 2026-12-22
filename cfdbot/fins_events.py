"""財務（J-Quants の `/fins/summary`）から、「会社の予想を引き上げた開示」の事象の表を作る部品（docs/survivorship.md 4.4・8.2 の 6・8.4・8.8 の 42〜）。

元の E1（cfdbot/agents/earnings.py。東証の XBRL から）と同じ考え方を、J-Quants の項目で作り直す。違うのは「直前の予想」の取り方だけ:
元は、業績予想の修正の書類の中に「前回の予想」が入っていた。ここでは、同じ会社・同じ決算期の、その前に出た開示の予想を使う（8.2 の 6）。
ここは値段を 1 つも見ない（開示の表だけ）。ネットにはつながない。項目の名前は、候補の中から実際にあるものを探す（名前が違っていれば、止まって知らせる）。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from . import jquants as J
from . import survivorship as S

UP = 0.05                                   # 5% 以上の引き上げで事象（元の E1 と同じ）
CUTOFF = 13 * 3600                          # 13:00:00 までの開示は、その日の判断。それより後・時刻なしは、次の営業日（8.2 の 6）
ANNUAL, REVISION = 4, 5                     # 開示の種類の番号: 1〜3 ＝ 第 1〜3 四半期の決算短信、4 ＝ 本決算、5 ＝ 業績予想の修正、0 ＝ 使わない
KIND_NAMES = {4: "本決算", 1: "第 1 四半期", 2: "第 2 四半期", 3: "第 3 四半期", 5: "業績予想の修正"}
# 使う項目と、名前の候補（先にあるものを使う。大文字小文字は区別しない）。v2 の短い名前と、v1 の長い名前
FIELDS = {
    "code": ("Code", "LocalCode"),
    "date": ("DiscDate", "DisclosedDate"),
    "time": ("DiscTime", "DisclosedTime"),
    "doc": ("DocType", "TypeOfDocument"),
    "fy": ("CurFYEn", "CurrentFiscalYearEndDate"),
    "fnp": ("FNP", "ForecastProfit"),
    "nx": ("NxFNP", "NxtFNP", "NextYearForecastProfit"),
    "np": ("NP", "Profit"),
    "fnp_nc": ("FNCNP", "ForecastNonConsolidatedProfit"),
    "nx_nc": ("NxFNCNP", "NxtFNCNP", "NextYearForecastNonConsolidatedProfit"),
    "np_nc": ("NCNP", "NonConsolidatedProfit"),
    "no": ("DiscNo", "DisclosureNumber"),
}
LABELS = {"code": "会社", "date": "開示日", "time": "開示の時刻", "doc": "書類の種類", "fy": "決算期の終わり", "fnp": "今期の予想",
          "nx": "来期の予想", "np": "今期の実績", "fnp_nc": "今期の予想（単体）", "nx_nc": "来期の予想（単体）", "np_nc": "今期の実績（単体）",
          "no": "開示の番号"}
MUST = ("code", "date", "doc", "fy", "fnp")  # 無ければ、事象は作れない（8.2 の 6。同じ決算期を見分ける項目が無ければ「作れない」）
WANTED = frozenset(n.lower() for names in FIELDS.values() for n in names)
COLUMNS = ["code", "date", "sec", "doc", "kind", "fy", "fnp", "nx", "np", "no"]
SKIPPED = "訂正とみなした"
NO_FY = "決算期が読めない"
# 決算をまたぐ形（S-J7。8.8 の 63）: 決算短信を使わない理由と、引けの時刻（2024-11-05 から 15:30）
NO_TIME, NO_NAME, NO_DAYS, TWICE = "時刻が無い", "表に無い会社", "前後の取引の日が表に無い", "同じ会社・同じ日の 2 つ目"
CLOSE_OLD, CLOSE_NEW, CLOSE_CHANGE = 15 * 3600, 15 * 3600 + 1800, pd.Timestamp("2024-11-05")


def resolve(names) -> dict[str, str | None]:
    """使う項目ごとの、実際の項目名（無ければ None）。"""
    names = [str(n) for n in names]
    return {k: J.pick(names, *cands) for k, cands in FIELDS.items()}


def doc_kind(doc) -> int:
    """書類の種類 → 番号（8.2 の 6）。決算短信は FY・1Q・2Q・3Q で始まるものだけ。配当予想の修正・変則決算・そのほかは 0（使わない）。"""
    low = str(doc).strip().lower()
    if low == "earnforecastrevision":
        return REVISION
    if "financialstatements" in low:
        return next((k for head, k in (("fy", ANNUAL), ("1q", 1), ("2q", 2), ("3q", 3)) if low.startswith(head)), 0)
    return 0


def fy_keys(text: pd.Series) -> pd.Series:
    """決算期の終わりの日（2027-03-31・20270331 など）→ 年 × 12 ＋ 月。読めなければ欠け。"""
    got = text.astype(str).str.extract(r"^\s*(\d{4})\D?(\d{1,2})")
    year, month = pd.to_numeric(got[0], errors="coerce"), pd.to_numeric(got[1], errors="coerce")
    return (year * 12 + month).where((month >= 1) & (month <= 12))


def seconds(text: pd.Series) -> pd.Series:
    """開示の時刻（15:00:00・15:00）→ その日の 0 時からの秒。読めなければ欠け（次の営業日の判断になる）。"""
    got = text.astype(str).str.extract(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?")
    h, m, s = (pd.to_numeric(got[i], errors="coerce") for i in range(3))
    return (h * 3600 + m * 60 + s.fillna(0)).where((h < 24) & (m < 60))


def table(raw: pd.DataFrame, names: dict[str, str | None] | None = None) -> pd.DataFrame:
    """取ったままの行（文字）を、使う形にそろえる。列は COLUMNS。行は減らさない（開示日の読めない行は date が欠け）。

    主の項目（連結）に値があればそれ、欠けていて単体の項目に値があればそれ（8.2 の 6「連結を先に」）。
    """
    names = names or resolve(raw.columns)
    miss = [f"{LABELS[k]}（{FIELDS[k][0]}）" for k in MUST if names.get(k) is None]
    if miss:
        raise J.Stop(f"財務に、要る項目が無い: {'・'.join(miss)}（ある項目: {'、'.join(str(c) for c in raw.columns)}）")
    empty = pd.Series("", index=raw.index, dtype=object)

    def text(k: str) -> pd.Series:
        return raw[names[k]].fillna("").astype(str).str.strip() if names.get(k) else empty

    def num(k: str) -> pd.Series:
        return pd.to_numeric(raw[names[k]], errors="coerce") if names.get(k) else pd.Series(np.nan, index=raw.index)

    def both(main: str, alone: str) -> pd.Series:
        m = num(main)
        return m.where(m.notna(), num(alone))

    day = pd.to_datetime(text("date").str.replace(r"\D", "", regex=True).str.slice(0, 8), format="%Y%m%d", errors="coerce")
    out = pd.DataFrame({"code": text("code"), "date": day, "sec": seconds(text("time")), "doc": text("doc"), "fy": fy_keys(text("fy")),
                        "fnp": both("fnp", "fnp_nc"), "nx": both("nx", "nx_nc"), "np": both("np", "np_nc"), "no": text("no")})
    out["kind"] = out["doc"].map(doc_kind).astype(int)
    return out[COLUMNS]


def load(root: Path = J.DATA_DIR, plan: str | None = None, log: Callable[[str], None] | None = None) -> tuple[pd.DataFrame, dict]:
    """取った財務のファイルを読んで、使う形の表にする。`state.json` にある、1 つのプランの「行あり」の日だけ（S.load_panel と同じ）。

    2 つ目の返り値: plan・days（日数）・names（使う項目ごとの実際の名前。無ければ None）・odd_dates（行の開示日がファイルの日と違った日）。
    """
    root = Path(root)
    state = J.load_state(root)
    plan = plan or S.only_plan(state)
    days = S.plan_days(state, "fins", plan)
    parts, names, odd = [], dict.fromkeys(FIELDS), []
    for i, day in enumerate(days):
        raw = pd.read_csv(J.day_file(root, "fins", day), dtype=str, compression="gzip", usecols=lambda c: str(c).lower() in WANTED)
        found = resolve(raw.columns)
        try:
            part = table(raw, found)
        except J.Stop as e:
            raise J.Stop(f"{day} の{e}") from None
        names.update({k: v for k, v in found.items() if v is not None and names[k] is None})
        if (part["date"] != pd.Timestamp(day)).any():
            odd.append(day)
        parts.append(part)
        if log and (i + 1) % 1000 == 0:
            log(f"  財務を読んでいる… {i + 1:,}/{len(days):,} 日")
    t = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLUMNS)
    return t, {"plan": plan, "days": len(days), "names": names, "odd_dates": odd}


def ratio(new: float, old: float) -> float:
    """変化率（−100%〜+100% にそろえる）。どちらかが欠け・元が 0 なら欠け（元の E1 と同じ）。"""
    if not (np.isfinite(new) and np.isfinite(old)) or old == 0:
        return float("nan")
    return float(np.clip((new - old) / abs(old), -1.0, 1.0))


def events(t: pd.DataFrame, corrections: bool = False) -> pd.DataFrame:
    """会社ごとに、開示の日・時刻の順に読んで、通期の純利益の予想の変化率を付ける（8.2 の 6）。

    - 期中の決算短信・業績予想の修正: 今期の予想 ÷ 同じ決算期の直前の予想 − 1。直前の予想 ＝ その前に出た決算短信か修正の予想（最後のもの）。
      前の期の本決算の「来期の予想」は、次の期の最初の「直前の予想」になる
    - 本決算: 来期の予想 ÷ 今期の実績 − 1
    - 同じ会社・同じ決算期・同じ四半期（本決算）の決算短信の 2 つ目からは、訂正とみなして飛ばす（事象にも「直前の予想」にも使わない）。
      corrections=True なら飛ばさず、開示の順にそのまま読む（8.4 の R2）
    - 同じ日の同じ時刻なら、業績予想の修正を先に読む。時刻の無い開示は、その日の最後

    返す表は、使う種類の行（開示日・会社の読めない行は除く）に rev（変化率。出せなければ欠け）・corr（訂正とみなした）・why（出せない理由）を足したもの。
    """
    use = t[(t["kind"] > 0) & t["date"].notna() & (t["code"] != "")]
    key = pd.DataFrame({"code": use["code"], "date": use["date"], "sec": use["sec"].fillna(86400.0),
                        "stmt": use["kind"] != REVISION, "no": use["no"]})
    use = use.loc[key.sort_values(["code", "date", "sec", "stmt", "no"], kind="stable").index]
    n = len(use)
    rev, corr, why = np.full(n, np.nan), np.zeros(n, dtype=bool), np.full(n, "", dtype=object)
    codes, kinds, fys = use["code"].to_numpy(), use["kind"].to_numpy(dtype=int), use["fy"].to_numpy(dtype=float)
    fnp, nx, act = (use[c].to_numpy(dtype=float) for c in ("fnp", "nx", "np"))
    cur, fc, seen = None, {}, set()
    for i in range(n):
        if codes[i] != cur:
            cur, fc, seen = codes[i], {}, set()
        k = int(kinds[i])
        if not np.isfinite(fys[i]):
            why[i] = NO_FY
            continue
        fy = int(fys[i])
        if k != REVISION:
            again = (fy, k) in seen
            seen.add((fy, k))
            if again:
                corr[i] = True
                if not corrections:
                    why[i] = SKIPPED
                    continue
        if k == ANNUAL:
            new, old, words = nx[i], act[i], ("来期の予想が無い", "今期の実績が無い", "今期の実績が 0")
            if np.isfinite(new):
                fc[fy + 12] = float(new)
        else:
            new, old, words = fnp[i], fc.get(fy, np.nan), ("今回の予想が無い", "直前の予想が無い", "直前の予想が 0")
            if np.isfinite(new):
                fc[fy] = float(new)
        rev[i] = ratio(new, old)
        if not np.isfinite(rev[i]):
            why[i] = words[0] if not np.isfinite(new) else words[1] if not np.isfinite(old) else words[2]
    return use.assign(rev=rev, corr=corr, why=why).reset_index(drop=True)


def decide(ev: pd.DataFrame, index: pd.DatetimeIndex, codes) -> pd.DataFrame:
    """開示 → 判断の日（その日の引けで買う日）の位置 pos と、会社の位置 j（8.2 の 6）。

    13:00:00 までの開示はその日、それより後・時刻なしは次の日。その日以降で最初の営業日。表に無い会社・先の営業日が無い開示は除く。
    late ＝ 13:00:00 より後か時刻なし。next ＝ 判断の日が、開示の日より後（8.4 の R1「運用で買える開示」）。
    cross ＝ 判断の日が、開示の日とは別の月（その間に、月ごとの対象が入れ替わる。8.8 の 49）。
    """
    late = ~(ev["sec"].to_numpy(dtype=float) <= CUTOFF)
    day = ev["date"].to_numpy() + late.astype("timedelta64[D]")
    pos = index.searchsorted(day)
    j = pd.Index(codes).get_indexer(ev["code"])
    ok = (pos < len(index)) & (j >= 0)
    out = ev[ok].assign(pos=pos[ok], j=j[ok], late=late[ok])
    day, date = index[out["pos"].to_numpy()], pd.DatetimeIndex(out["date"])
    out["next"] = day.to_numpy() > date.to_numpy()
    out["cross"] = (day.year * 12 + day.month).to_numpy() != (date.year * 12 + date.month).to_numpy()
    return out.reset_index(drop=True)


def statements(ev: pd.DataFrame, index: pd.DatetimeIndex, codes) -> pd.DataFrame:
    """決算短信（本決算・四半期）ごとに、発表が値段に初めて効く取引の日 t0 の位置を付ける（8.8 の 63）。ev は events の返り値（その並びのまま）。

    その日の引け（2024-11-04 までは 15:00、2024-11-05 からは 15:30）より前の開示はその日、引けの時刻ちょうど・それより後は次の日。
    その日以降で最初の取引の日が t0。買う日（t0 の前の取引の日）と売る日（t0 の次の取引の日）が表に無い開示は使わない。
    同じ会社・同じ t0 の決算短信は 1 つだけ（先に開示されたもの）。
    足す列: j ＝ 会社の位置（表に無ければ −1）、t0（使わない開示は −1。「2 つ目」だけは、その t0 のまま）、
    after ＝ 引けの時刻かそれより後の開示、drop ＝ 使わない理由（空なら使う。理由が重なるときは、訂正 → 決算期 → 時刻 → 会社 → 日の順）。
    """
    s = ev[ev["kind"] != REVISION].reset_index(drop=True)
    sec, why = s["sec"].to_numpy(dtype=float), s["why"].to_numpy()
    with np.errstate(invalid="ignore"):
        after = sec >= np.where((s["date"] >= CLOSE_CHANGE).to_numpy(), CLOSE_NEW, CLOSE_OLD)
    t0 = index.searchsorted(s["date"].to_numpy() + after.astype("timedelta64[D]"))
    j = pd.Index(codes).get_indexer(s["code"])
    drop = np.select([why == SKIPPED, why == NO_FY, ~np.isfinite(sec), j < 0, (t0 < 1) | (t0 > len(index) - 2)],
                     [SKIPPED, NO_FY, NO_TIME, NO_NAME, NO_DAYS], default="").astype(object)
    use = np.flatnonzero(drop == "")
    drop[use[pd.DataFrame({"j": j[use], "t0": t0[use]}).duplicated().to_numpy()]] = TWICE
    return s.assign(j=j, t0=np.where((drop == "") | (drop == TWICE), t0, -1), after=after, drop=drop)


def day_tables(d: pd.DataFrame, shape: tuple[int, int], up: float = UP) -> dict[str, np.ndarray]:
    """株 × 判断の日の真偽の表（8.2 の 6・8.4）。d は decide の返り値。

    has ＝ 決算短信か業績予想の修正があった（訂正とみなして飛ばした開示は入れない）。up ＝ そのうち、5% 以上の引き上げが 1 つでもあった。
    annual・interim・revision ＝ その引き上げが、本決算・期中（四半期の決算短信と修正）・業績予想の修正による。next ＝ R1。
    cross ＝ その引き上げの判断の日が、開示の次の月になった。
    """
    p, j, kind = d["pos"].to_numpy(dtype=int), d["j"].to_numpy(dtype=int), d["kind"].to_numpy(dtype=int)
    live = (d["why"] != SKIPPED).to_numpy()
    with np.errstate(invalid="ignore"):
        hit = live & (d["rev"].to_numpy(dtype=float) >= up)
    out = {}
    for name, m in (("has", live), ("up", hit), ("annual", hit & (kind == ANNUAL)), ("interim", hit & (kind != ANNUAL)),
                    ("revision", hit & (kind == REVISION)), ("next", hit & d["next"].to_numpy(dtype=bool)),
                    ("cross", hit & d["cross"].to_numpy(dtype=bool))):
        out[name] = np.zeros(shape, dtype=bool)
        out[name][p[m], j[m]] = True
    return out
