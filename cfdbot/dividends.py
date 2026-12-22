"""配当金のデータ（J-Quants の配当金の入口）を読んで、足す配当の表と、「取れた」と読む 3 つの線を数える。

決まりは docs/survivorship.md 8.2 の 4・8.8 の 68・69。値段・値動きは 1 つも見ない（数えるのは、行と会社と日付だけ）。
項目の名前は、まだ実物で確かめていない見込み（v2 の短い名前と、v1 の長い名前の両方を候補にしてある）。
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from . import fins_events as F
from . import jquants as J
from . import survivorship as S

KIND = "dividend"                           # 取得の道具に `--also dividend=/fins/dividend` を足して取ったもの
FIELDS = {"code": ("Code", "LocalCode"), "ex": ("ExDate", "ExDividendDate"), "amount": ("DivRate", "GrossDividendRate"),
          "fr": ("FRCode", "ForecastResultCode"), "stat": ("StatCode", "StatusCode"), "ref": ("RefNo", "ReferenceNumber"),
          "ca": ("CARefNo", "CAReferenceNumber"), "time": ("PubTime", "AnnouncementTime"), "pub": ("PubDate", "AnnouncementDate")}
LABELS = {"code": "会社", "ex": "権利落ちの日", "amount": "1 株の金額", "fr": "決定か予想か", "stat": "新規・訂正・削除", "ref": "通知の番号",
          "ca": "元の通知の番号", "time": "開示の時刻", "pub": "開示の日"}
MUST = ("code", "ex", "amount")             # どれかが見つからなければ、配当金のデータは使わない（代わりの主。8.8 の 68）
WANTED = frozenset(n.lower() for names in FIELDS.values() for n in names)
RESULT, DELETED = "1", "3"                  # 決定の行（FRCode）・削除の行（StatCode）
COLUMNS = ["code", "day", "sec", "ex", "amount", "fr", "stat", "ref", "ca"]
SUMMED_MAX = (5, 100)                       # ⚠ の線: 決定が 2 つ以上あって足した組が、決定のある組の 5% より多い（8.8 の 68。整数で比べる）
FIRST_YEAR, FULL_FROM, START = 2008, 2009, "2008-07-01"      # 「取れた」の線（8.2 の 4）: 行の中身を見る最初の年・会社の抜けを見る最初の年・期間の始まり
ROWS_MIN, NAMES_MIN, GAP_MAX = (95, 100), (80, 100), (10, 100)   # 線 1 の 95%・線 2 の 80% と 10 ポイント（割り算の誤差を避けて、整数で比べる）


def resolve(names) -> dict[str, str | None]:
    """使う項目ごとの、実際の項目名（無ければ None）。"""
    names = [str(n) for n in names]
    return {k: J.pick(names, *cands) for k, cands in FIELDS.items()}


def _days(text: pd.Series) -> pd.Series:
    return pd.to_datetime(text.str.replace(r"\D", "", regex=True).str.slice(0, 8), format="%Y%m%d", errors="coerce")


def rows(raw: pd.DataFrame, day: str, names: dict[str, str | None] | None = None) -> pd.DataFrame:
    """取ったままの 1 日分の行（文字）を、使う形にそろえる。列は COLUMNS。行は減らさない。

    day ＝ 取った日（開示の日）。項目の無い列は欠け（番号・区分は None、日付と金額は欠け）。金額の「-」（未定）・空は欠け。
    """
    names = names or resolve(raw.columns)
    none = pd.Series(None, index=raw.index, dtype=object)

    def text(k: str) -> pd.Series:
        return raw[names[k]].fillna("").astype(str).str.strip() if names.get(k) else none

    def code(k: str) -> pd.Series:                   # 区分の番号（"01" と "1" を同じに読む）
        return text(k).str.lstrip("0") if names.get(k) else none

    out = pd.DataFrame({"code": text("code"), "day": pd.Timestamp(day),
                        "sec": F.seconds(text("time")) if names.get("time") else np.nan,
                        "ex": _days(text("ex")) if names.get("ex") else pd.NaT,
                        "amount": pd.to_numeric(text("amount"), errors="coerce") if names.get("amount") else np.nan,
                        "fr": code("fr"), "stat": code("stat"), "ref": text("ref"), "ca": text("ca")}, index=raw.index)
    out["ex"] = pd.to_datetime(out["ex"])
    return out[COLUMNS]


def load(root: Path = J.DATA_DIR, plan: str | None = None, log: Callable[[str], None] | None = None) -> tuple[pd.DataFrame, dict]:
    """取った配当金のファイルを読む。`state.json` にある、1 つのプランの「行あり」の日だけ（ほかの種類と同じ）。

    2 つ目の返り値: plan・days（日数）・rows（行）・names（項目ごとの実際の名前。無ければ None）・missing（見つからなかった、要る項目）・
    odd_dates（行の開示の日が、取った日と違った日）。
    """
    root = Path(root)
    state = J.load_state(root)
    plan = plan or S.only_plan(state)
    days = S.plan_days(state, KIND, plan)
    parts, names, odd = [], dict.fromkeys(FIELDS), []
    for i, day in enumerate(days):
        raw = pd.read_csv(J.day_file(root, KIND, day), dtype=str, compression="gzip", usecols=lambda c: str(c).lower() in WANTED)
        found = resolve(raw.columns)
        names.update({k: v for k, v in found.items() if v is not None and names[k] is None})
        if found["pub"] and (_days(raw[found["pub"]].fillna("").astype(str)) != pd.Timestamp(day)).any():
            odd.append(day)
        parts.append(rows(raw, day, found))
        if log and (i + 1) % 1000 == 0:
            log(f"  配当金を読んでいる… {i + 1:,}/{len(days):,} 日")
    t = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLUMNS)
    return t, {"plan": plan, "days": len(days), "rows": len(t), "names": names, "missing": [k for k in MUST if names[k] is None],
               "odd_dates": odd}


def readable(t: pd.DataFrame) -> pd.Series:
    """権利落ちの日と 1 株の金額の両方が読める行（金額は 0 以上の数。「-」・空は読めない）。"""
    a = pd.to_numeric(t["amount"], errors="coerce").to_numpy(dtype=float)
    return pd.Series(pd.to_datetime(t["ex"]).notna().to_numpy() & np.isfinite(a) & (a >= 0), index=t.index)


def table(t: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """足す配当の表（列: code・ex_date・amount・result）と、数（8.8 の 68）。t は load の 1 つ目の返り値。

    - 通知のまとまり: 元の通知の番号が同じ行（空なら、自分の番号。項目が無ければ、どの行も 1 つのまとまり）。その中の、いちばん後の行
      （開示の日 → 時刻 → 番号の順）だけを使う。それが削除なら、そのまとまりは無かったものにする
    - 使う行: 残った行のうち、権利落ちの日と金額の両方が読めて、会社のコードのある行
    - 会社と権利落ちの日ごとに: 決定の行が 1 つでもあれば、決定の行の金額を足す。無ければ、いちばん後の 1 つ（予想は足さない）
    """
    n = len(t)
    zero = {"rows": n, "threads": 0, "deleted": 0, "usable": 0, "keys": 0, "with_result": 0, "forecast_only": 0, "summed": 0,
            "many_forecasts": 0, "first": None, "last": None}
    empty = pd.DataFrame({"code": pd.Series(dtype=object), "ex_date": pd.Series(dtype="datetime64[ns]"),
                          "amount": pd.Series(dtype=float), "result": pd.Series(dtype=bool)})
    if not n:
        return empty, zero
    t = t.reset_index(drop=True)
    own = "#" + t.index.astype(str)                              # 番号の無い行は、1 行で 1 つのまとまり
    full = lambda s: s.notna() & (s.fillna("") != "")
    thread = np.where(full(t["ca"]), t["ca"], np.where(t["ca"].notna() & full(t["ref"]), t["ref"], own))
    order = t.assign(thread=thread, _sec=pd.to_numeric(t["sec"], errors="coerce").fillna(-1.0), _ref=t["ref"].fillna("")
                     ).sort_values(["day", "_sec", "_ref"], kind="stable")
    last = order.groupby("thread", sort=False).tail(1)
    gone = (last["stat"] == DELETED).to_numpy()
    live = last[~gone]
    use = live[(readable(live) & full(live["code"])).to_numpy()]
    is_result = (use["fr"] == RESULT).to_numpy()
    res = use[is_result].groupby(["code", "ex"])["amount"].agg(["sum", "size"])
    fc = use[~is_result].groupby(["code", "ex"])["amount"].agg(["last", "size"])
    only = fc.loc[fc.index.difference(res.index)]
    div = pd.concat([pd.DataFrame({"amount": res["sum"], "result": True}), pd.DataFrame({"amount": only["last"], "result": False})]
                    ).sort_index().reset_index().rename(columns={"ex": "ex_date"})
    div = div.astype({"result": bool, "amount": float})[["code", "ex_date", "amount", "result"]] if len(div) else empty
    return div, {**zero, "threads": len(last), "deleted": int(gone.sum()), "usable": len(use), "keys": len(div), "with_result": len(res),
                 "forecast_only": len(only), "summed": int((res["size"] >= 2).sum()), "many_forecasts": int((only["size"] >= 2).sum()),
                 "first": div["ex_date"].min() if len(div) else None, "last": div["ex_date"].max() if len(div) else None}


def _at_least(part: int, whole: int, line: tuple[int, int]) -> bool:
    return whole > 0 and part * line[1] >= whole * line[0]


def reach(t: pd.DataFrame, div: pd.DataFrame, pit: pd.DataFrame, current) -> dict:
    """「取れた」と読む 3 つの線（8.2 の 4・8.8 の 69）。3 つとも満たせば ok（配当込みが主）。1 つでも届かなければ、代わりの主。

    t ＝ 入口が返した行（load）、div ＝ 足す配当の表（table）、pit ＝ その時点の TOPIX500（日 × 会社の真偽）、current ＝ 今の 490 社に入る列。
    返り値: ok・one・two・three（線ごとの真偽）、rows（年 → 行の数・両方が読める行の数）、names（年 → 今の 490 社に入る会社の数・そのうち配当のある数・
    入らない会社の数・そのうち配当のある数）、first・last（対象の会社の、足す配当の権利落ちの日の最初と最後）。
    """
    idx = pd.DatetimeIndex(pit.index)
    on = pit.groupby(idx.year).any()
    cols = np.asarray(pit.columns)
    member = {int(y): set(cols[on.loc[y].to_numpy()]) for y in on.index}       # その暦年に 1 日でも対象だった会社
    now = set(cols[np.asarray(current, dtype=bool)])
    good, year = readable(t).to_numpy(), pd.to_datetime(t["day"]).dt.year.to_numpy()
    code = t["code"].astype(str).to_numpy()
    one = {}
    for y in range(FIRST_YEAR, int(idx.year[-1]) + 1):
        m = (year == y) & np.isin(code, list(member.get(y, ())))
        one[y] = (int(m.sum()), int((m & good).sum()))
    months = pd.Series(1, index=idx.to_period("M").unique())
    full = [int(y) for y, k in months.groupby(months.index.year).sum().items() if k == 12 and y >= FULL_FROM]
    ex_year = div["ex_date"].dt.year.to_numpy() if len(div) else np.array([], dtype=int)
    two = {}
    for y in full:
        have = set(div["code"].to_numpy()[ex_year == y])
        a, b = member.get(y, set()) & now, member.get(y, set()) - now
        two[y] = (len(a), len(a & have), len(b), len(b & have))
    ever = set(cols[pit.to_numpy().any(axis=0)])
    ex = div.loc[div["code"].isin(ever), "ex_date"] if len(div) else pd.Series(dtype="datetime64[ns]")
    first, last = (ex.min(), ex.max()) if len(ex) else (None, None)
    ok1 = bool(one) and all(_at_least(g, n, ROWS_MIN) for n, g in one.values())
    ok2 = bool(two) and all(_at_least(ha, na, NAMES_MIN) and _at_least(hb, nb, NAMES_MIN)
                            and abs(ha * nb - hb * na) * GAP_MAX[1] <= na * nb * GAP_MAX[0] for na, ha, nb, hb in two.values())
    ok3 = first is not None and first < pd.Timestamp(START) and last >= idx[-1].normalize().replace(day=1)
    return {"ok": bool(ok1 and ok2 and ok3), "one": bool(ok1), "two": bool(ok2), "three": bool(ok3), "rows": one, "names": two,
            "first": first, "last": last}


def names_line(info: dict) -> str:
    """取った量と、項目ごとの実際の名前（info ＝ load の 2 つ目の返り値）。"""
    names = "・".join(f"{LABELS[k]} {v}" for k, v in info["names"].items() if v) or "無い"
    lost = [LABELS[k] for k, v in info["names"].items() if not v]
    return (f"- 配当金のデータ: {info['days']:,} 日分・{info['rows']:,} 行。項目の実際の名前: {names}"
            + (f"。見つからない項目: {'・'.join(lost)}" if lost else ""))


def describe(info: dict, c: dict, got: dict) -> tuple[list[str], list[str]]:
    """点検に出す行と ⚠（8.8 の 68・69。数と名前だけ）。info ＝ load の 2 つ目、c ＝ table の 2 つ目、got ＝ reach の返り値。"""
    day = lambda x: "–" if x is None or pd.isna(x) else f"{x:%Y-%m-%d}"
    pct = lambda part, whole: "–" if not whole else f"{part / whole:.1%}"
    L = [names_line(info),
         (f"- 読み方（8.8 の 68）: 通知のまとまり {c['threads']:,}（うち削除 {c['deleted']:,}）・使う行 {c['usable']:,}・会社と権利落ちの日の組 {c['keys']:,}"
          f"（決定のある組 {c['with_result']:,}・予想だけの組 {c['forecast_only']:,}・決定が 2 つ以上あって足した組 {c['summed']:,}・"
          f"予想が 2 つ以上あった組 {c['many_forecasts']:,}）。権利落ちの日: {day(c['first'])}〜{day(c['last'])}")]
    W: list[str] = []
    if c["summed"] * SUMMED_MAX[1] > c["with_result"] * SUMMED_MAX[0]:
        W.append(f"⚠ 決定が 2 つ以上あって足した組が、決定のある組の {SUMMED_MAX[0]}% より多い（{c['summed']:,}／{c['with_result']:,}）。"
                 "同じ配当を 2 回足しているおそれ（訂正が、元の通知とつながっていない など。8.8 の 68。計算の前に、指令役が見る）")
    if info["odd_dates"]:
        W.append(f"⚠ 行の開示の日が、取った日と違う配当金のファイル {len(info['odd_dates'])} 日（{'、'.join(info['odd_dates'][:5])}"
                 f"{' ほか' if len(info['odd_dates']) > 5 else ''}）。訂正の順と、年ごとの数え方がずれるおそれ（8.8 の 68）")
    rows_ = got["rows"]
    none = [str(y) for y, (n, _) in rows_.items() if not n]
    low = min(((g / n, y) for y, (n, g) in rows_.items() if n), default=None)
    L.append("- 「取れた」の線 1（行の中身。対象 500 社の行のうち、権利落ちの日と金額の両方が読める割合が、どの年も 95% 以上）: "
             + ("届く" if got["one"] else "届かない")
             + (f"。いちばん低い年 {low[1]}: {low[0]:.1%}" if low else "")
             + (f"。行の無い年 {len(none)}（{none[0]}〜{none[-1]}）" if none else ""))
    two = got["names"]
    worst = min(((min(ha / na if na else 0.0, hb / nb if nb else 0.0), y) for y, (na, ha, nb, hb) in two.items()), default=None)
    if worst:
        na, ha, nb, hb = two[worst[1]]
        detail = (f"。そろった年 {min(two)}〜{max(two)}。いちばん低い年 {worst[1]}: 今の 490 社に入る会社 {pct(ha, na)}（{ha:,}／{na:,}）・"
                  f"入らない会社 {pct(hb, nb)}（{hb:,}／{nb:,}）")
    else:
        detail = f"。12 か月そろった年（{FULL_FROM} 年から）が無い"
    L.append("- 「取れた」の線 2（会社の抜け。その年に配当のある会社の割合が、今の 490 社に入る会社・入らない会社とも 80% 以上で、差が 10 ポイント以内）: "
             + ("届く" if got["two"] else "届かない") + detail)
    L.append(f"- 「取れた」の線 3（期間。対象の会社の権利落ちの日が、{START[:7]} より前から最後の月まである）: " + ("届く" if got["three"] else "届かない")
             + f"。{day(got['first'])}〜{day(got['last'])}")
    return L, W
