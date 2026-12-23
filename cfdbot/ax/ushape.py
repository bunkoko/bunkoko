"""トレンドは、株の大きな下げの守りになるか（AX-10）。決まりは docs/arxiv_calc.md 3.5。見るだけ。

柱（束ねる検証で書き出した月の系列）の直近 3 か月の成績の合計を、株の指数の直近 6 か月の変化の、2 次の式で当てはめる。
柱の成績そのもの（平均・合計・符号）は、画面にも、数字のファイルにも出さない（docs/bundle.md 4.1）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import ax as A
from cfdbot import bundle as B
from cfdbot import riskcheck as R
from cfdbot.wide import base

PILLARS = {f: B.FAMILY_NAMES[f] for f in "AB"}
PILLAR_MONTHS, INDEX_MONTHS = 3, 6             # 柱は 3 か月の合計、株は 6 か月の変化（同じ月の終わりで切る）
SHIFT = 12                                     # 偶然とのくらべ: 前からも後ろからも、12 か月以上ずらす
MIN_MONTHS = 60                                # そろう月が、これに届かなければ出さない
SEEN = 0.95
TAIL = 0.2                                     # いちばん悪い 2 割・いちばん良い 2 割
NIKKEI = "日経平均"


def pairs(pillar: pd.Series, index: pd.Series) -> pd.DataFrame:
    """月ごとの x（株の 6 か月の変化）と y（柱の 3 か月の合計）。どちらかの窓に抜けた月があれば、その月は使わない。"""
    months = pd.date_range(min(pillar.index[0], index.index[0]), max(pillar.index[-1], index.index[-1]), freq=pd.offsets.MonthEnd())
    m, d = index.reindex(months), pillar.reindex(months)
    return pd.DataFrame({"x": m / m.shift(INDEX_MONTHS) - 1, "y": d.rolling(PILLAR_MONTHS, min_periods=PILLAR_MONTHS).sum()}).dropna()


def shape(x: np.ndarray, y: np.ndarray) -> dict:
    """y ＝ a ＋ b x ＋ c x²。説明できる割合・U の字か（c > 0）・ずらした場合より大きい割合。"""
    n = len(x)
    z = (x - x.mean()) / x.std()                                      # 平らに直しても、割合と c の符号は変わらない
    q, _ = np.linalg.qr(np.column_stack([np.ones(n), z, z ** 2]))
    v = (y - y.mean()) / np.sqrt(((y - y.mean()) ** 2).sum())
    shifts = [0, *range(SHIFT, n - SHIFT + 1)]
    rolled = np.stack([np.roll(v, -k) for k in shifts])               # x を k だけ後ろへずらすのと同じ
    r2 = ((rolled @ q[:, 1:]) ** 2).sum(axis=1)
    curve = np.linalg.lstsq(np.column_stack([np.ones(n), z, z ** 2]), v, rcond=None)[0][2]
    return {"r2": float(r2[0]), "u": bool(curve > 0), "luck": float((r2[1:] < r2[0]).mean()), "shifts": len(shifts) - 1}


def groups(x: np.ndarray, y: np.ndarray) -> list[float]:
    """株の 6 か月が、いちばん悪い 2 割・まん中・いちばん良い 2 割のときの、柱の平均（自分の平均とのちがい ÷ 自分のふれ）。"""
    k = int(round(TAIL * len(x)))
    v = ((y - y.mean()) / y.std(ddof=1))[np.argsort(x, kind="stable")]
    return [float(v[:k].mean()), float(v[k:-k].mean()), float(v[-k:].mean())]


def _indexes(data: Path) -> dict[str, pd.Series | str]:
    """株の指数の月末の値。用意できないものは、理由の文。"""
    def yen():
        return R.in_yen(R.month_ends(R.read_index(data, R.STOCK)[R.INDEXES[R.STOCK][1]:]), R.read_usdjpy(data)[R.YEN_SINCE:])

    def nikkei():
        return R.month_ends(R.read_index(data, "^N225")[R.INDEXES["^N225"][1]:])

    out: dict[str, pd.Series | str] = {}
    for name, read in ((R.YEN_SHORT, yen), (NIKKEI, nikkei)):
        try:
            got = read()
            out[name] = got if len(got) else "値が無い"
        except base.NotReady as e:
            out[name] = str(e)
    return out


def compute(data) -> dict:
    data = Path(data)
    try:
        series, _ = B.load_series(data / "bundle" / "series")
    except base.NotReady as e:
        raise A.NotReady(str(e)) from e
    fam = {f: series[B.FAMILIES[f][0]] for f in PILLARS if B.FAMILIES[f][0] in series}      # どちらの家族も 1 本だけ。束ねる重さ（はじめの 12 か月が消える）は通さない
    if not fam:
        raise A.NotReady("束ねる検証で書き出した、柱の月の系列が無い（data/bundle/series の EA.csv・C2.csv。11-20 に Mac で書き出したもの。作り直さずに、指令役に見せる）")
    index = _indexes(data)
    if all(isinstance(v, str) for v in index.values()):
        raise A.NotReady("・".join(index.values()))
    rows = []
    for f in PILLARS:
        for name, m in index.items():
            row = {"pillar": f, "index": name}
            if isinstance(m, str) or f not in fam or fam[f].empty:
                rows.append({**row, "why": m if isinstance(m, str) else "柱の月の系列が無い"})
                continue
            p = pairs(fam[f], m)
            if len(p) < MIN_MONTHS:
                rows.append({**row, "why": f"そろう月が {len(p)} か月で、{MIN_MONTHS} か月に届かない"})
                continue
            x, y = p["x"].to_numpy(), p["y"].to_numpy()
            rows.append({**row, "start": f"{p.index[0]:%Y-%m}", "end": f"{p.index[-1]:%Y-%m}", "months": len(p), **shape(x, y), "groups": groups(x, y)})
    return {"rows": rows}


def seen(r: dict) -> bool:
    return r["u"] and r["luck"] > SEEN


def both_ends(r: dict) -> bool:
    """表 2 で、両はしとも、まん中より上で、自分の平均よりも上か。"""
    bad, middle, good = r["groups"]
    return min(bad, good) > max(middle, 0.0)


def _signed(v: float) -> str:
    return f"{v:+.2f}".replace("-", "−") if abs(v) >= 0.005 else "0.00"


def lines(got: dict) -> list[str]:
    ready = [r for r in got["rows"] if "why" not in r]
    text = [f"柱の直近 {PILLAR_MONTHS} か月の成績の合計を、株の指数の直近 {INDEX_MONTHS} か月の変化とくらべた。「U の字」＝ 当てはめた線が、下にふくらんだ形（まん中が低く、両はしが上がる向き）。"
            "本当に両はしで上だったかは、表 2 で見る。上・下は、柱の自分の平均とくらべた話で、儲かったかどうかではない。**柱の成績そのものは出さない。**", ""]
    if ready:
        text += ["**表 1: U の字の形は見えるか**", ""]
        text += A.table(["柱", "株の指数", "月の数", "この形で説明できる割合", "U の字か", "時期をずらした偶然より大きい割合", "読み"],
                        [[PILLARS[r["pillar"]], r["index"], f"{r['months']}（{r['start']}〜{r['end']}）", A.pct(r["r2"], 1), "U の字" if r["u"] else "U の字ではない", A.pct(r["luck"]),
                          "それらしい形が見える" if seen(r) else "分からない"] for r in ready])
        text += ["", "**表 2: 株の 6 か月が悪い時・良い時の、柱の様子**（柱の自分の平均とくらべて、上か下か。1.00 ＝ 自分のふれ 1 つ分）", ""]
        text += A.table(["柱", "株の指数", "株がいちばん悪い 2 割", "まん中 6 割", "株がいちばん良い 2 割"],
                        [[PILLARS[r["pillar"]], r["index"], *(_signed(v) for v in r["groups"])] for r in ready])
        text += [""]
    text += [f"- {PILLARS[r['pillar']]} と {r['index']}: 出せなかった（{r['why']}）" for r in got["rows"] if "why" in r]
    if len(ready) < len(got["rows"]):
        text += [""]
    hit = [r for r in ready if seen(r)]
    if hit:
        text += ["読み方: " + "・".join(f"{PILLARS[r['pillar']]}と{r['index']}" for r in hit) + f"は、それらしい形が見える。"
                 f"ただし、何の関係も無くても、1 組につき 30 回に 1 回ほどは、そう見える（作ったデータで数えた。4 組を見れば、どれか 1 つがそう見えることは、10 回に 1 回ほどある。ここで見たのは {len(ready)} 組）。"]
        one = [r for r in hit if not both_ends(r)]
        if one:
            text += ["そのうち " + "・".join(f"{PILLARS[r['pillar']]}と{r['index']}" for r in one) + "は、表 2 では、両はしとも上、にはなっていない。U の字というより、片側だけの関係かもしれない。"]
        low = [r for r in hit if r["groups"][0] <= 0]
        if low:
            text += ["そのうち " + "・".join(f"{PILLARS[r['pillar']]}と{r['index']}" for r in low) + "は、株がいちばん悪い 2 割の時に、柱は自分の平均より上ではない（守りの形ではない）。"]
    elif ready:
        text += ["読み方: 分からない（U の字で、しかも偶然の 95% より大きい、にあてはまる組は無い）。「守りにならないと分かった」という意味でもない。月の数が少ないので、本当に形があっても、見えないことが多い。"]
    text += ["どちらでも、「EA があるから株が下げても安心」とは読まない。数日で終わる急な下げの話でもない。"]
    return text


PARTS = (A.Part("5", "トレンドは、株の大きな下げの守りになるか", "AX-10", compute, lines),)
