"""トレンドの儲けの中身分け（AX-7）。決まりは docs/arxiv_calc.md 3.4（式は論文 arXiv 2607.19497 の Proposition 4.3〈式 4.9〉・式 4.12・Corollary 4.10）。

見るだけ。金・銀・WTI・ブレントの日足（Yahoo の先物とフィリップ）を読む（値段は取りに行かない）。
EA の決まりではなく、平均線 1 本の素直な形。商品や長さを選ぶための表ではない。
"""

from __future__ import annotations

from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import ax as A
from cfdbot.ax.rolls import NAMES, SPLIT, broker_setup, by_day, costs, num, signed
from cfdbot.context import FUTURES_FOR, SPECS, ContextStore, yahoo_frame
from cfdbot.universe import GROUPS

SWING_SPAN = 33                                # ふれの指数平均の長さ
WARM = 33                                      # ふれが落ち着くまで、向きを作らない日の数
SPANS = (20, 60, 120, 250)
TARGET = 0.10                                  # 1 年のふれが 10% になる大きさで持つ
HOLDING = GROUPS["core"].financing             # 持ち越し 年 3%
START = "2001-01-01"


def terms(span: int) -> tuple[float, float]:
    """平均線の、1 日ごとの残り方 nu と、大きさをそろえる倍率 el。"""
    nu = 1 - 2 / (span + 1)
    return nu, sqrt((1 + nu) / (1 - nu))


def path(r: pd.Series, span: int) -> pd.DataFrame:
    """日ごとの動き r から、z（前の日までのふれで割った動き）・w（その日の終わりの持ち高）・f（前の日の持ち高で、その日に出た損益）。"""
    sigma = np.sqrt((r ** 2).ewm(alpha=2 / (SWING_SPAN + 1), adjust=False).mean())
    z = (r / sigma.shift(1)).iloc[WARM + 1:]
    line = pd.Series(np.r_[0.0, z]).ewm(alpha=2 / (span + 1), adjust=False).mean().to_numpy() * terms(span)[1]
    unit = TARGET / sqrt(A.DAYS)
    out = pd.DataFrame({"z": z, "w": line[1:] * unit / sigma.iloc[WARM + 1:], "f": line[:-1] * z * unit}, index=z.index)
    return out.reindex(r.index)


def phi(psi: float, nu: float) -> float | None:
    """1 日ごとの続きやすさ（きょうの動きの何割が、平均して、あしたも同じ向きに出るか）。psi ＝ nu·phi ÷（1 − nu·phi）を解く。"""
    return psi / (nu * (1 + psi)) if psi > -0.5 else None


def split(r: pd.Series, span: int, one_way: float, holding: float, start: pd.Timestamp | None = None) -> dict:
    """1 年の儲けの中身分け。start より前は、ならしだけに使う。"""
    p = path(r, span)
    p["turn"] = p["w"].diff().abs()
    p = p[p["z"].notna() & (True if start is None else p.index >= start)]
    nu, el = terms(span)
    z = p["z"].to_numpy()
    d, n = z - z.mean(), len(z)
    past = pd.Series(np.r_[0.0, d]).ewm(alpha=1 - nu, adjust=False).mean().to_numpy()[:-1]     # (1 − nu)·Σ nu^(m−1)·d(t−m)
    unit, var = sqrt(A.DAYS) * TARGET * el, float(np.mean(d * d))
    persist, trade, hold = unit * float(np.mean(d * past)), one_way * A.DAYS * float(p["turn"].mean()), holding * float(p["w"].abs().mean())
    per_psi = unit * (1 - nu) / nu * var                                                       # 続きやすさの分 ＝ per_psi × psi
    luck = 1.96 * TARGET * var / sqrt(n / A.DAYS)
    return {"persist": persist, "drift": unit * float(z.mean()) ** 2, "direct": A.DAYS * float(p["f"].mean()), "trade": trade, "hold": hold, "var": var, "days": n,
            "need": phi((trade + hold) / per_psi, nu), "real": phi(persist / per_psi, nu), "free": [phi(-luck / per_psi, nu), phi(luck / per_psi, nu)],
            "next": float(np.sum(d[1:] * d[:-1]) / np.sum(d * d)), "next_luck": 1.96 / sqrt(n), "luck": luck, "tilt": unit * var / n}


def _rows(close: dict[str, pd.Series], share: dict[str, float], start: str) -> list[dict]:
    rows = []
    for k, c in close.items():
        for span in SPANS:
            got = split(c.pct_change().dropna(), span, share[k] / 2, HOLDING, pd.Timestamp(start))
            first = c.index[(c.index >= start) & (np.arange(len(c)) > WARM + 1)][0]
            rows.append({"key": k, "span": span, "round": float(share[k]), "first": f"{first:%Y-%m-%d}", "last": f"{c.index[-1]:%Y-%m-%d}", **got})
    return rows


def compute(data) -> dict:
    store = ContextStore(Path(data) / "context")
    frames = {k: yahoo_frame(store, f) for k, f in FUTURES_FOR.items() if store.path(SPECS[f]).exists()}
    lost = [NAMES[k] for k in FUTURES_FOR if k not in frames]
    if lost:
        raise A.NotReady(f"Yahoo の先物の日足が無い（{'・'.join(lost)}。`./cfd context` で取れる）")
    close = {k: by_day(f.index, f["close"]) for k, f in frames.items()}
    sides, why = [{"name": "Yahoo の先物", "rows": _rows(close, dict.fromkeys(close, GROUPS["core"].cost), START)}], ""
    try:
        s = broker_setup(str(data))
        close = {k: by_day(f.index, f["close"]) for k, f in s.period_b.frames.items() if k in FUTURES_FOR}
        sides.append({"name": "フィリップ", "rows": _rows(close, costs(s), SPLIT)})
    except A.NotReady as e:
        why = str(e)
    return {"sides": sides, "why": why}


def _share(x: float | None) -> str:
    return "求められない" if x is None else signed(x)


def _free(rows: list[dict]) -> str:
    """逆算した続きやすさが、運だけでふれる所（250 日の行）。"""
    ends = [r["free"] for r in rows if r["span"] == SPANS[-1]]
    low, high = [a for a, _ in ends if a is not None], float(np.median([b for _, b in ends]))
    return f"{signed(high, 0)} より上か、" + (f"{signed(float(np.median(low)), 0)} より下に出る" if len(low) == len(ends) else "それよりずっと大きく下に出る")


def _check(rows: list[dict]) -> str:
    """2 つの分の足し算と、1 日ずつ数えた儲けの、いちばん大きいちがい。"""
    r = max(rows, key=lambda r: abs(r["persist"] + r["drift"] - r["direct"]))
    miss = abs(r["persist"] + r["drift"] - r["direct"])
    return (f"- 点検: 2 つの分の足し算と、1 日ずつ数えた儲けのちがいは、いちばん大きい所（{NAMES[r['key']]}・{r['span']} 日）で {A.pct(miss, 1)}（始めのころ、平均線がまだ育っていない分）"
            + ("。このちがいは、コストより大きいことがあるので、この表の長い平均線の行は、目安としてだけ見る" if miss > 0.01 else ""))


def lines(got: dict) -> list[str]:
    text = ["平均線 1 本の向きと強さで持つ、論文の素直な形（EA の決まりではない）。1 年のふれが 10% になる大きさで持つとして、1 年の儲けを分けた。", ""]
    for i, s in enumerate(got["sides"], 1):
        rows, lose = s["rows"], [r["persist"] < r["trade"] + r["hold"] for r in s["rows"]]
        keys = list(dict.fromkeys(r["key"] for r in rows))
        one = {r["key"]: r for r in rows}
        text += [f"**表 {i}: {s['name']}での中身分け（1 年あたり）**", "",
                 *A.table(["商品", "平均線の長さ", "続きやすさの分", "長い上がり下がりの分", "コスト（売り買い）", "コスト（持ち越し）", "コストに見合うのに要る、1 日ごとの続きやすさ", "実際の続きやすさ（儲けから逆算）", "しるし"],
                          [[NAMES[r["key"]], f"{r['span']} 日", signed(r["persist"]), signed(r["drift"]), signed(-r["trade"]), signed(-r["hold"]), _share(r["need"]), _share(r["real"]),
                            "コスト負け" if x else ""] for r, x in zip(rows, lose)]), "",
                 f"- 「コスト負け」（続きやすさの分より、コストが大きい）は、{len(rows)} か所のうち {sum(lose)} か所",
                 "- 期間と往復のコスト: " + "・".join(f"{NAMES[k]} {one[k]['first'][:7]}〜{one[k]['last'][:7]}、{A.pct(one[k]['round'], 2)}" for k in keys)
                 + ("。どれも同じ割合に置いた。値段には、つなぎ目の段差が混ざっている" if i == 1 else "。最後の 90 日のスプレッドのまん中と、約定のずれの見込みから。昔はもっとせまい商品もあるので、この期間のコストとしては多め"),
                 f"- 運の幅: 何のくせも無い値段でも、2 つの分を足した数字は、20 回に 1 回は ±{A.pct(float(np.median([r['luck'] for r in rows])))} より外に出る。"
                 f"長さ 250 日では、くせが無くても「長い上がり下がりの分」が平均 {signed(float(np.median([r['tilt'] for r in rows if r['span'] == 250])))} 出て、そのぶん「続きやすさの分」が小さく出る。"
                 f"逆算した続きやすさも、250 日では、くせが無くても、20 回に 1 回は {_free(rows)}",
                 "- 実際に測った、きょうとあしたの動きの似ぐあい（1 なら同じ向き、0 なら関係なし）: " + "・".join(f"{NAMES[k]} {num(one[k]['next'], 3)}" for k in keys)
                 + f"。くせが無くても、20 回に 1 回は ±{float(np.median([r['next_luck'] for r in rows])):.3f} より外に出る",
                 _check(rows), ""]
    if got["why"]:
        text += [f"- フィリップの分は出せなかった: {got['why']}", ""]
    if any(r["real"] is None for s in got["sides"] for r in s["rows"]):
        text += ["- 求められない: 動きが戻る向きに強すぎて、1 つの数字に直せない（コスト負けに入る）"]
    return text + ["- 実際の続きやすさ（儲けから逆算）: 実際に、きょうとあしたの動きをくらべた数字ではない。続きやすさの分の儲けを、「きょうの動きの何 % かが、平均して、あしたも同じ向きに出る」という 1 つの数字で言うとしたら、いくつになるかを逆算したもの。"
                   "長い平均線は、何か月も先までの続きも拾うので、同じ商品でも、長さでちがう。長いほど、運だけで大きくふれる。見るのは、「要る」より大きいか小さいかだけ（小さい所が、コスト負け）",
                   "- 続きやすさの分は「きのうまでの動きが、きょうも続いた」儲け。長い上がり下がりの分は「長い目で、ずっと上がった（下がった）」儲けで、期間が変われば、同じだけ出るとは言えない。"
                   "長い上がり下がりの分は、作りの上で、マイナスにならない（上がっても下がっても、プラスに出る）。プラスだから効いた、とは読まない",
                   "- この表で、商品や長さを選び直さない（後から選ぶことになる）。銀の再開の決まり（`docs/costnow.md`）も変えない"]


PARTS = (A.Part("4", "トレンドの儲けの中身分け", "AX-7", compute, lines),)
