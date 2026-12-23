"""AX-29: 引き出し方 3 通りを、30 年の道で並べる（docs/arxiv_calc.md 3.2）。先の話。見るだけ。

材料は、新しいお金の表（newmoney.py）と同じ、円で見た S&P500 の月の変化率。値段は取りに行かない。
"""

from __future__ import annotations

import numpy as np

from .. import ax as A
from .. import riskmore as M
from .newmoney import CLOSE, NOT_SURE, yen_months

TERM = 30                                      # 引き出す年数
SHARES = (0.4, 0.6, 0.7)                       # 株の割合（残りは利息 0 の預金）
POT = 100.0                                    # 始めの元手。額は全部、今のお金の値打ちで言う
FIXED, LOW, HIGH = 4.0, 3.0, 8.0               # ① の毎年の額・② の下と上の限り
PRICES = (0.02, 0.0)                           # 物価の上がり方（年）。0% は参考
WAYS = {"fixed": "①", "limits": "②", "free": "③"}


def yearly(paths: np.ndarray, share: float) -> np.ndarray:
    """年の始めに株を share にそろえ、12 か月そのまま持ったときの、1 年ごとの増え方（倍）。"""
    return share * np.prod(1.0 + paths.reshape(len(paths), -1, 12), axis=2) + 1.0 - share


def draw(growth: np.ndarray, way: str, prices: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """growth（道 × 年の増え方）の上で、毎年の始めに引き出す。戻り値は、今のお金の値打ちで、毎年受け取る額・最後の年の終わりの残り・決めた額を払いきれない年があったか。"""
    n, years = growth.shape
    pot, short = np.full(n, POT), np.zeros(n, dtype=bool)
    paid = np.empty_like(growth)
    for k in range(years):
        want = np.full(n, FIXED) if way == "fixed" else pot / (years - k)
        if way == "limits":
            want = np.clip(want, LOW, HIGH)
        short |= want > pot + 1e-9
        paid[:, k] = np.minimum(want, pot)
        pot = (pot - paid[:, k]) * growth[:, k] / (1.0 + prices)                      # 物価が上がった分だけ、残りの値打ちは減る
    return paid, pot, short


def compute(data, n: int = M.PATHS) -> dict:
    r = yen_months(data)
    paths = M.block_paths(r.to_numpy(), 12 * TERM, M.MAIN, n, A.rng("引き出し方"))
    growth = {s: yearly(paths, s) for s in SHARES}                                     # どの引き出し方・どの物価にも、同じ道
    out: dict = {"start": f"{r.index[0]:%Y-%m}", "end": f"{r.index[-1]:%Y-%m}", "paths": n, "prices": {}}
    for prices in PRICES:
        rows = out["prices"][f"{100 * prices:.0f}"] = []
        for way in WAYS:
            for s in SHARES:
                paid, left, short = draw(growth[s], way, prices)
                rows.append({"way": way, "share": s, "short": float(short.mean()), "mean": float(np.median(paid.mean(axis=1))),
                             "worst": float(np.quantile(paid.min(axis=1), 0.05)), "left": float(np.median(left))})
    return out


# --------------------------------------------------------------------------- 報告の行
def _table(rows: list[dict]) -> list[str]:
    return A.table(["引き出し方・株の割合", "途中で尽きる道", "1 年に受け取る額", "いちばん少ない年", "30 年後の残り"],
                   [[f"{WAYS[x['way']]}・{100 * x['share']:.0f}%", A.pct(x["short"], 1), f"{x['mean']:.1f}", f"{x['worst']:.1f}", f"{x['left']:.0f}"] for x in rows])


def _span(low: str, high: str) -> str:
    return low if low == high else f"{low}〜{high}"


def _shown(x: dict) -> float:
    """表に出す「いちばん少ない年」（小数 1 桁）。読みは、表の数字と食い違わないように、これでくらべる。"""
    return round(x["worst"], 1)


def _third(free: list[dict], others: list[list[dict]]) -> str:
    """③ の「いちばん少ない年」を、①・② とくらべた文。"""
    said = "悪い道のいちばん少ない年は " + _span(*(f"{f(map(_shown, free)):.1f}" for f in (min, max)))
    more, less = (all(better(_shown(a), _shown(b)) for other in others for a, b in zip(free, other)) for better in (float.__gt__, float.__lt__))
    if more:
        return said + (f" で、② の下の限り（{LOW:.0f}）より少ないが、尽きる道のある ①・② より多い" if max(map(_shown, free)) < LOW else " で、尽きる道のある ①・② より多い")
    if less:
        return said + " で、下の限りが無い分、①・② より少ない"
    return said + "（①・② とくらべて、多い所も少ない所もある。上の表）"


def _reading(rows: list[dict]) -> list[str]:
    by = {w: [x for x in rows if x["way"] == w] for w in WAYS}
    gone = {w: _span(*(A.pct(f(x["short"] for x in v), 1) for f in (min, max))) for w, v in by.items()}
    worst = {w: _span(*(f"{f(map(_shown, v)):.1f}" for f in (min, max))) for w, v in by.items()}
    fewer = sum(round(round(100 * a["short"], 1) - round(100 * b["short"], 1), 1) >= CLOSE for a, b in zip(by["fixed"], by["limits"]))
    dry = f"（下の限りの {LOW:.0f} を払い続けて、途中でお金が尽きた道があるため）" if min(map(_shown, by["limits"])) < LOW else ""
    than = ("で、どの株の割合でも、① より 2 ポイント以上少ない" if fewer == len(SHARES) else "で、① との差は、2 ポイントより小さいか、逆向き" if not fewer
            else f"で、① より 2 ポイント以上少ないのは、{len(SHARES)} つの割合のうち {fewer} つ")
    return [
        f"- ① 途中で尽きる道は {gone['fixed']}。尽きるまではいつも {FIXED:.0f} で、尽きた後は 0（悪い道のいちばん少ない年は {worst['fixed']}。表の「1 年に受け取る額」はまん中の道なので、尽きた道の分は見えない）",
        f"- ② 途中で尽きる道は {gone['limits']} {than}。受け取る額は年によって変わり、悪い道のいちばん少ない年は {worst['limits']}{dry}",
        f"- ③ 決まりの作りで、途中では尽きない（最後の年に、残りを全部使う）。{_third(by['free'], [by['fixed'], by['limits']])}",
    ]


def lines(got: dict) -> list[str]:
    main, *other = got["prices"]
    return [
        f"**先の話。今は何もしない。** 円で見た米国の株の指数の月の動き（{got['start']}〜{got['end']}）を並べ替えて作った、{TERM} 年の道 {got['paths']:,} 本（判定ではない）。"
        f"始めの元手を {POT:.0f} とし、額は全部、今のお金の値打ちで言う。毎年の始めに引き出して、その時に株の割合を戻す。残りは利息 0 の預金。",
        "",
        f"- ① 毎年 {FIXED:.0f}（値打ちを保つよう、物価の分だけ増やす）",
        f"- ② 毎年「残りのお金 ÷ 残りの年数」。{LOW:.0f} より少なければ {LOW:.0f}、{HIGH:.0f} より多ければ {HIGH:.0f} にする（お金が残っているあいだだけ。尽きたら 0）",
        "- ③ ② と同じで、下と上の限りなし",
        "",
        f"**表 1: 物価が年 {main}% ずつ上がる場合**（手元に物価の記録が無いので、置いた数字）",
        "",
        *_table(got["prices"][main]),
        "",
        "「途中で尽きる」は、決めた額を払いきれない年があった道。「1 年に受け取る額」は、30 年の平均の、まん中の道。「いちばん少ない年」は、悪いほうから 20 本に 1 本の道（0 は、何も受け取れない年があったということ）。「30 年後の残り」は、まん中の道。",
        "",
        *_reading(got["prices"][main]),
        "",
        *(row for key in other for row in (
            f"**表 2: 参考。物価が{'上がらない' if key == '0' else f'年 {key}% ずつ上がる'}場合**", "", *_table(got["prices"][key]), "")),
        "**読み方**（計算の前に決めたもの）",
        "",
        "- 今は何もしない。引き出す時期が近づいたら、決まりを作る材料にする。割合や額を選ぶための表ではない",
        NOT_SURE,
        "- 配当・税・費用は入っていない（配当なしなので、尽きる道は多めに、受け取る額は少なめに出る。税と費用は、その逆に効く）。預金の利息は 0 と置いたので、物価が上がる分だけ、預金の値打ちは毎年減っていく",
    ]


PARTS = (A.Part("2", "引き出し方（先の話）", "AX-29", compute, lines),)
