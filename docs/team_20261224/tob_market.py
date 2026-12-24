"""34（買い取りの株）は、市場が上がっただけで通ってしまわないか。

作った数字だけ。相場のデータは使わない。`docs/jquants_added.md` 7 章の「34 は、市場の動きを除いた残り」のもと。
動かし方: python3 docs/team_20261224/tob_market.py（数秒）

くらべる相手が現金なので、買い取りではないふつうの株が印に混じるほど、市場が上がった分が、そのまま儲けに見える。
4 つの線（前半も後半もプラス・後半の t 値・全期間の t 値・符号の入れ替え）を通る割合と、
市場の動きを除いた残りの t 値も 1.65 に届く割合を、並べる。符号の入れ替えの線は、全期間の t 値の線とほぼ同じなので、
ここでは数えない。
"""
import numpy as np

MONTHS, SIMS, HELD = 219, 3000, 7           # 月の数・回数・同時に持つ件数
MARKET_VOL, STOCK_VOL, DEAL_VOL = 0.18, 0.08, 0.02   # 市場（1 年）・ふつうの株だけの動き（1 か月）・買い取りの株（同じ）
BETA, COST = 0.6, 0.0082                    # ふつうの株が市場につられる強さ・1 年のコスト
LINE = 1.65


def t_value(x: np.ndarray) -> np.ndarray:
    return x.mean(1) / (x.std(1, ddof=1) / np.sqrt(x.shape[1]))


def rest_t(d: np.ndarray, market: np.ndarray) -> np.ndarray:
    """月ごとの d を市場の動きにまっすぐ当てはめて、市場が動かなかった月の分（切片）の t 値。"""
    centre = market.mean(1, keepdims=True)
    spread = ((market - centre) ** 2).sum(1)
    slope = ((market - centre) * (d - d.mean(1, keepdims=True))).sum(1) / spread
    left = d.mean(1) - slope * centre[:, 0]
    error = d - d.mean(1, keepdims=True) - slope[:, None] * (market - centre)
    var = (error ** 2).sum(1) / (d.shape[1] - 2)
    return left / np.sqrt(var * (1 / d.shape[1] + centre[:, 0] ** 2 / spread))


def one(rng: np.random.Generator, market_year: float, deals: float, edge: float) -> tuple[float, float, float]:
    """通る割合・残りの線も通る割合・d の平均（年）。deals ＝ 印のうち、本物の買い取りの割合。"""
    market = market_year / 12 + MARKET_VOL / np.sqrt(12) * rng.standard_normal((SIMS, MONTHS))
    plain = rng.binomial(HELD, 1 - deals, size=(SIMS, MONTHS))
    own = np.sqrt(plain * STOCK_VOL ** 2 + (HELD - plain) * DEAL_VOL ** 2) / HELD * rng.standard_normal((SIMS, MONTHS))
    d = BETA * plain / HELD * market + own + (edge - COST) / 12
    half = MONTHS // 2
    ok = (d[:, :half].mean(1) > 0) & (t_value(d[:, half:]) >= LINE) & (t_value(d) >= LINE)
    return ok.mean(), (ok & (rest_t(d, market) >= LINE)).mean(), d.mean() * 12


if __name__ == "__main__":
    rng = np.random.default_rng(7)
    for edge in (0.0, 0.03):
        print(f"買い取りの株そのものの力 年 {edge:.0%}")
        for market_year in (0.06, 0.10):
            for deals in (0.75, 0.50, 0.25):
                a, b, mean = one(rng, market_year, deals, edge)
                print(f"  市場 年 {market_year:.0%}・印のうち本物 {deals:.0%}: 4 つの線を通る {a:.1%}"
                      f"／残りの線も通る {b:.1%}（平均 年 {mean:.1%}）")
