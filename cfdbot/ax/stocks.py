"""日本の大型株で見るだけの 3 つ（docs/arxiv_calc.md 3.7）: 静かな株の束（AX-5）・M2 の寄りぐあい（AX-14）・何も無い日の点検（AX-20）。

値段の表は、今残っている会社だけ。だから、静かな株の束と M2 では、儲けの数字を、画面にも、数字のファイルにも出さない。
株の研究（cfdbot/stocks.py）とは別のもの。
"""

from __future__ import annotations

from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import ax as A
from cfdbot import earnings_premium as EP
from cfdbot import stocks as S
from cfdbot.agents import evaluator as E
from cfdbot.agents import paths

QUIET, WINDOW, VALID = 0.2, 252, 200           # 7.1: 静かなほうから 2 割・過去 252 日・そのうち 200 日以上の値動きがある株
SAME = 0.05                                    # 7.1: ふれの比が 1 からこれより離れていなければ「ほとんど同じ」と書く
MIN_MOVES = 12                                 # 7.1: 入れ替えが、これに届かなければ出さない
ROUGH_DAYS, ROUGH_VALID, RISE_DAYS = 60, 50, 20     # 7.2: 荒さの日の数（50 日以上の値動きがある株）と、上げ下げの日の数
SINCE, SPLIT = "2010-01-01", "2018-01-01"      # 7.2: M2 の検証と同じ期間・同じ区切り（docs/stocks_short.md 3 章）
MIDDLE = 5                                     # 7.2: 50 からこれより離れていなければ「ほぼまん中」と書く
AFTER, HOLDS, JUDGED = 20, (5, 20, 60), (5, 20)     # 7.3: 決算短信の 20 営業日後・足す日の数・読むのは 5 と 20（60 は次の決算を含む）
COST, T_IN = 0.0010, 2.0                       # 7.3: 往復のコスト・t 値の内側


# --------------------------------------------------------------------------- データ
def _wide(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


def prices(data) -> tuple[pd.DataFrame, pd.DataFrame]:
    """始値と終値（./cfd agents と同じ読み方。休みの日の行を落とす）。"""
    d = Path(data) / "stocks"
    for name in ("jp_open.csv", "jp_close.csv"):
        if not (d / name).exists():
            raise A.NotReady(f"日本の株の値段が無い（{d / name}）。`./cfd stocks --fetch` が取ってくる")
    return S.drop_closed_days(_wide(d / "jp_open.csv"), _wide(d / "jp_close.csv"))


# --------------------------------------------------------------------------- 7.1 静かな株の束
def month_ends(index: pd.DatetimeIndex) -> np.ndarray:
    """月の最後の営業日の位置。表の最後の月は、終わったかどうか分からないので入れない。"""
    m = index.year * 12 + index.month
    return np.flatnonzero(np.asarray(m[1:] != m[:-1]))


def quiet_names(close: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """日ごとの、数に入れる株（過去 252 日に 200 日以上の値動きと、その日の値段がある）と、そのうち静かなほうから 2 割。その日までの値段だけを使う。"""
    ret = E.returns(close)
    rough = ret.rolling(WINDOW, min_periods=VALID).std().where(close.notna()).to_numpy()
    return np.isfinite(rough), E.top_k(-rough, QUIET, 1)


def hold(r: np.ndarray, picks: dict[int, np.ndarray]) -> dict:
    """picks の日の引けで、選んだ株に同じ額ずつ分け、次の picks の日まで、そのまま持つ。日ごとの変化と、入れ替えた割合（始めの 1 回は数えない）。"""
    at = sorted(picks)
    daily, replaced, before = [], [], None
    for t, nxt in zip(at, [*at[1:], len(r) - 1]):
        w = picks[t] / picks[t].sum()
        if before is not None:
            replaced.append(float(np.abs(w - before).sum() / 2))
        worth = w * np.cumprod(1 + r[t + 1: nxt + 1], axis=0)
        total = worth.sum(axis=1)
        daily.append(total / np.concatenate([[1.0], total[:-1]]) - 1)
        before = worth[-1] / total[-1] if len(total) else w
    return {"daily": np.concatenate(daily), "replaced": replaced}


def risk(h: dict) -> dict:
    """1 年のふれ・いちばん深い下げ（日ごとの値で）・1 か月に入れ替えた割合の平均。儲けは返さない。"""
    worth = np.concatenate([[1.0], np.cumprod(1 + h["daily"])])
    return {"swing": float(np.std(h["daily"], ddof=1) * sqrt(A.DAYS)), "fall": float((1 - worth / np.maximum.accumulate(worth)).max()), "replaced": float(np.mean(h["replaced"]))}


def quiet(data) -> dict:
    _, close = prices(data)
    pool, chosen = quiet_names(close)
    at = [int(t) for t in month_ends(close.index) if chosen[t].any()]
    if len(at) <= MIN_MOVES:
        raise A.NotReady(f"日本の株の値段が足りない（過去 {WINDOW} 日のふれを測れる月末が {len(at)} 回。{MIN_MOVES + 1} 回から）。`./cfd stocks --fetch` で取り直す")
    r = E.returns(close.ffill()).fillna(0.0).to_numpy()                 # 値段の無い日は動かず、次に値段の付いた日に、まとめて動く
    return {"start": f"{close.index[at[0]]:%Y-%m-%d}", "end": f"{close.index[-1]:%Y-%m-%d}", "months": len(at),
            "names": float(np.mean([pool[t].sum() for t in at])), "quiet_names": float(np.mean([chosen[t].sum() for t in at])),
            "all": risk(hold(r, {t: pool[t] for t in at})), "quiet": risk(hold(r, {t: chosen[t] for t in at}))}


def quiet_lines(got: dict) -> list[str]:
    q, a = got["quiet"], got["all"]
    text = [f"日本の大型株（平均 {got['names']:.0f} 社）を、毎月末に、同じ額ずつに分け直して 1 か月持つ形（{got['start']}〜{got['end']}）。静かな株の束は、過去 {WINDOW} 日の値動きが小さいほうから 2 割（平均 {got['quiet_names']:.0f} 社）。", "",
            "**表 1: ふれと下げと入れ替え**（儲けの差は出さない: 今残っている会社だけのデータなので、正しく測れない）", ""]
    text += A.table(["持ち方", "1 年のふれ", "いちばん深い下げ", "1 か月に入れ替える割合"],
                    [[n, A.pct(v["swing"], 1), A.pct(v["fall"]), A.pct(v["replaced"])] for n, v in (("静かな株の束", q), ("全銘柄", a))])
    ratio = q["swing"] / a["swing"]
    size = "小さい" if ratio < 1 - SAME else "大きい" if ratio > 1 + SAME else "ほとんど同じ"
    text += ["", f"静かな株の束のふれは、全銘柄の {ratio:.2f} 倍（{size}）。いちばん深い下げは、静かな株の束が {A.pct(q['fall'])}、全銘柄が {A.pct(a['fall'])}（1 回の出来事の数字なので、小さな差は、差と読まない）。",
             "ふれが小さいことは、儲けが増えることではない。静かな株を選ぶ・持っている株を入れ替える、という話ではない。消えた会社が入っていないので、下げは、本当より浅く見えているかもしれない。この表で決めることは無い。"]
    return text


# --------------------------------------------------------------------------- 7.2 M2 の寄りぐあい
def places(values: np.ndarray) -> np.ndarray:
    """日ごとの順位（0 ＝ いちばん下、50 ＝ まん中、100 ＝ いちばん上。同じ値は、同じ順位）。"""
    d = pd.DataFrame(values)
    n = d.notna().sum(axis=1)
    return (d.rank(axis=1) - 1).div((n - 1).where(n > 1), axis=0).to_numpy() * 100


def stay(sel: np.ndarray) -> np.ndarray:
    """その日の一覧のうち、次の営業日の一覧にも残る割合。どちらかの日に一覧が無ければ、欠け。"""
    n = sel.sum(axis=1)
    out = np.full(len(sel), np.nan)
    ok = (n[:-1] > 0) & (n[1:] > 0)
    out[:-1][ok] = (sel[:-1] & sel[1:]).sum(axis=1)[ok] / n[:-1][ok]
    return out


def lean(data) -> dict:
    data = Path(data)
    open_, close = prices(data)
    path = paths(data / "agents")["selector"]
    if not path.exists():
        raise A.NotReady(f"M2 の点数が無い（{path}）。`./cfd agents select` が作る（平日 13:05 の自動実行も作る）")
    score = _wide(path).reindex(index=close.index, columns=close.columns).to_numpy(dtype=float)
    score[np.asarray(close.index < SINCE)] = np.nan
    sel = E.top_k(score, E.TOP_SHARE, E.MIN_VALID)                       # M2 と同じ: 点数のある株の上位 1 割・50 社に届かない日は選ばない
    days = sel.any(axis=1)
    if not days.any():
        raise A.NotReady(f"M2 の点数と値段の日が重ならない（{path}）。`./cfd agents select` で作り直す")
    can = (close.notna() & open_.notna() & close.shift(1).notna()).to_numpy()         # その日に取引できた株
    ret = E.returns(close)
    rough = places(ret.rolling(ROUGH_DAYS, min_periods=ROUGH_VALID).std().where(can).to_numpy())
    rise = places((close / close.shift(RISE_DAYS) - 1).where(can).to_numpy())
    late = np.asarray(close.index >= SPLIT)
    n = np.maximum(sel.sum(axis=1), 1)

    def average(v):                                                      # 日ごとに、選んだ株の平均
        good = sel & np.isfinite(v)
        k = good.sum(axis=1)
        return np.where(k > 0, np.where(good, v, 0).sum(axis=1) / np.maximum(k, 1), np.nan)
    each = {"rough": average(rough), "rise": average(rise), "stay": stay(sel)}
    split = f"{SPLIT[:4]} 年"
    rows = []
    for name, m in (("全期間", days), (f"前半（{int(SPLIT[:4]) - 1} 年まで）", days & ~late), (f"後半（{split}から）", days & late)):
        if m.any():
            rows.append({"name": name, "days": int(m.sum()), "names": float(n[m].mean()),
                         **{k: (float(np.nanmean(v[m])) if np.isfinite(v[m]).any() else None) for k, v in each.items()}})
    at = close.index[days]
    return {"start": f"{at[0]:%Y-%m-%d}", "end": f"{at[-1]:%Y-%m-%d}", "rows": rows}


def _toward(v: float | None, low: str, high: str) -> str:
    if v is None:
        return "測れなかった"
    return "ほぼまん中" if abs(v - 50) <= MIDDLE else f"{high}ほうに寄っている" if v > 50 else f"{low}ほうに寄っている"


def lean_lines(got: dict) -> list[str]:
    def place(v):
        return "–" if v is None else f"{v:.0f}"
    text = [f"M2 の点数で毎日選ばれる上位 1 割が、その日に取引できた株の中で、平均してどこにいるか（0 ＝ いちばん下、50 ＝ まん中、100 ＝ いちばん上。{got['start']}〜{got['end']}）。儲けは出さない。", "",
            "**表 1: 選ばれる株の寄りぐあい**", ""]
    text += A.table(["期間", "日の数", f"荒さ（過去 {ROUGH_DAYS} 日）", f"最近 {RISE_DAYS} 日の上げ下げ", "次の日も残る割合"],
                    [[r["name"], f"{r['days']:,}", place(r["rough"]), place(r["rise"]), "–" if r["stay"] is None else A.pct(r["stay"])] for r in got["rows"]])
    w = got["rows"][0]
    text += ["", f"荒さは、{_toward(w['rough'], '静かな', '荒い')}。最近の上げ下げは、{_toward(w['rise'], '下げた', '上げた')}。毎日でたらめに選び直していれば、どちらも 50 ほどで、次の日も残るのは 1 割ほど。",
             "「でたらめより良い」の物差しの癖の表（`docs/arxiv_calc.md` 7.9 の表 2）と見くらべる材料（作った世界で、荒い株に寄せた選び方は、荒さの順位が 75・次の日も残る割合が 69% だった）。M2 の判定は変えない。"]
    return text


# --------------------------------------------------------------------------- 7.3 何も無い日の点検
def nothing_days(disc: pd.DataFrame, index: pd.DatetimeIndex, columns) -> pd.DataFrame:
    """決算短信の 20 営業日後のうち、その会社の開示が、その日と前の営業日（間の休みの日も）に無いもの。列: ticker・j・day（営業日の位置）。

    20 日は、決算短信が値段に入る最初の日（J7・P1〜P3 と同じ数え方。引けの後の発表は、次の営業日）から数える。
    """
    ev = EP.events(disc, index, columns)[["ticker", "j", "t0"]].rename(columns={"t0": "day"})
    ev["day"] += AFTER
    ev = ev[ev["day"] < len(index)]
    when = pd.to_datetime(disc["time"], errors="coerce")
    seen = {k: np.sort(g.to_numpy(dtype="datetime64[ns]")) for k, g in when[when.notna()].groupby(disc["ticker"])}
    keep = []
    for ticker, d in zip(ev["ticker"], ev["day"]):
        lo, hi = np.datetime64(index[d - 1], "ns"), np.datetime64(index[d] + pd.Timedelta(days=1), "ns")
        a, b = np.searchsorted(seen[ticker], [lo, hi])
        keep.append(a == b)
    return ev[np.array(keep, dtype=bool)].reset_index(drop=True)


def after(cc: pd.DataFrame, t: np.ndarray, j: np.ndarray, days: int) -> tuple[np.ndarray, np.ndarray]:
    """t の日の引けから days 営業日の、「同じ日の全銘柄の平均との差」の合計（いつもの物差し）と、掛け算で持ち続けた差（その株 − 全銘柄の平均）。"""
    plain = E.excess_forward(cc, days)[t, j]
    log = np.cumsum(np.log1p(cc.fillna(0.0).to_numpy()), axis=0)
    grown = np.full(cc.shape, np.nan)
    grown[:-days] = np.exp(log[days:] - log[:-days]) - 1
    grown[~np.isfinite(cc.to_numpy())] = np.nan
    k = np.isfinite(grown).sum(axis=1)
    everyone = np.where(k > 0, np.nansum(grown, axis=1) / np.maximum(k, 1), np.nan)
    return plain, grown[t, j] - everyone[t]


def month_t(v: np.ndarray, month: np.ndarray) -> float | None:
    """v の平均（1 回を 1 つと数える。表に出す平均と同じもの）の t 値。3 か月に届かなければ None。

    同じ月の出来事は、いっしょに動くので、平均からのずれを月ごとに足してから、ばらつきを測る。月ごとの回数がそろっていれば、ふつうの t 値と同じ。
    """
    off = pd.Series(v - v.mean()).groupby(month).sum()
    g = len(off)
    wide = sqrt(g / (g - 1) * float((off ** 2).sum())) / len(v) if g >= 3 else 0.0
    return float(v.mean() / wide) if wide > 0 else None


def nothing(data) -> dict:
    data = Path(data)
    _, close = prices(data)
    path = paths(data / "agents")["disclosures"]
    if not path.exists():
        raise A.NotReady(f"開示の一覧が無い（{path}。disclosures.csv）。`./cfd agents collect` が取ってくる（毎朝 8:00 の自動実行と同じもの）")
    disc = pd.read_csv(path, dtype=str, keep_default_na=False)
    ev = nothing_days(disc, close.index, close.columns)
    cc = E.returns(close)
    ev = ev[ev["day"] + 1 < len(cc)]
    t, j = ev["day"].to_numpy(int) + 1, ev["j"].to_numpy(int)            # その日の夜まで見て「無かった」と分かるので、動けるのは次の営業日の引けから
    month = np.asarray(close.index.year * 12 + close.index.month)[t]
    rows, used = [], np.zeros(len(ev), dtype=bool)
    for h in HOLDS:
        plain, grown = after(cc, t, j, h)
        ok = np.isfinite(plain)
        if not ok.any():
            continue
        used |= ok
        rows.append({"days": h, "events": int(ok.sum()), "months": len(np.unique(month[ok])), "mean": float(plain[ok].mean()), "t": month_t(plain[ok], month[ok]),
                     "year": float(plain[ok].mean() * A.DAYS / h), "hold": float(np.nanmean(grown[ok]))})
    if not rows:
        raise A.NotReady(f"「何も無い日」が 1 つも無い（{path} の決算短信と、値段の日が重ならない）。`./cfd agents collect` と `./cfd stocks --fetch` の後に、もう一度")
    at = close.index[t[used]]
    return {"start": f"{at.min():%Y-%m-%d}", "end": f"{at.max():%Y-%m-%d}", "events": int(used.sum()), "firms": int(ev["j"][used].nunique()), "rows": rows}


def almost_zero(r: dict) -> bool | None:
    """計算の前に決めた読み方: 往復のコストより小さいか、t 値が ±2 の内側。t 値を出せないときは None。差は、表に出る数字（小数 2 桁の %）で見る。"""
    if round(abs(r["mean"]), 4) < COST:
        return True
    return None if r["t"] is None else abs(r["t"]) < T_IN


def _sign(x: float, digits: int = 2) -> str:
    v = f"{100 * x:+.{digits}f}%".replace("-", "−")
    return v[1:] if float(f"{100 * x:.{digits}f}") == 0 else v


def _ruler(r: dict) -> str:
    """5・20 日の行の読み。どちらの条件にあてはまったかも書く。"""
    z = almost_zero(r)
    if z is None:
        return "月の数が足りず、読めない。"
    if not z:
        return f"物差しに、これだけの癖がある（{_sign(r['mean'])}。t 値も ±{T_IN:.0f} の外）。これから登録する出来事の検証では、その分を並べて書く。"
    if round(abs(r["mean"]), 4) < COST:
        return f"物差しは、ほぼ 0（差 {_sign(r['mean'])} は、往復のコスト {A.pct(COST, 2)} より小さい）。"
    return f"物差しは、ほぼ 0 と読む（差は {_sign(r['mean'])} だが、t 値が ±{T_IN:.0f} の内側で、偶然のぶれと見分けられない）。"


def nothing_lines(got: dict) -> list[str]:
    text = [f"決算短信から {AFTER} 営業日後で、その会社の開示が、その日にも前の営業日にも無い日（{got['firms']:,} 社の {got['events']:,} 回。{got['start']}〜{got['end']}）。"
            "開示の無い日を選んでいるので、物差しに癖が無ければ、差は 0 に近いはず。ただし、その後の日に出た開示や、決算の後にゆっくり続く動きも混ざるので、0 でない分が、全部、物差しの癖とは言い切れない。"
            "数え方は E1 の検証と同じ（次の営業日の引けから数え、同じ日の全銘柄の平均との差を足す）。", "",
            "**表 1: 何も無い日の後の差**（コストの前）", ""]
    text += A.table(["足す日の数", "回数", "差の平均", "月ごとにまとめた t 値", "1 年に直すと", "参考: 掛け算で持ち続けた差"],
                    [[f"{r['days']} 日" + ("" if r["days"] in JUDGED else "（参考）"), f"{r['events']:,}", _sign(r["mean"]), "–" if r["t"] is None else f"{r['t']:.2f}".replace("-", "−"), _sign(r["year"], 1), _sign(r["hold"])]
                     for r in got["rows"]])
    text += ["", f"t 値 ＝ 差が、偶然のぶれの何倍あるか。±{T_IN:.0f} の内側なら、偶然と見分けられない。長い日数の行ほど、となりの月と日が重なるので、t 値は、本当より大きく見えることがある。", ""]
    text += [f"- {r['days']} 日: {_ruler(r)}" for r in got["rows"] if r["days"] in JUDGED]
    text += ["", f"{HOLDS[-1]} 日は、次の決算を含むので、参考。**何も無い日の差を、儲けの種として読まない。**今残っている会社だけのデータから来る偏りは、この点検では見つからない。"]
    return text


PARTS = (A.Part("7.1", "静かな株の束", "AX-5", quiet, quiet_lines),
         A.Part("7.2", "M2 で選ばれる株の寄りぐあい", "AX-14 の寄り", lean, lean_lines),
         A.Part("7.3", "何も無い日の点検", "AX-20", nothing, nothing_lines))
