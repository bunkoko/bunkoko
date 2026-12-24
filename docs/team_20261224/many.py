"""39 個の検証のうち、力が 1 つも無くても、いくつ通るか（似た検証が一緒に動く場合も）。

作った数字だけ。相場のデータは使わない。`docs/jquants_added.md` 1.8 の「通った数の読み方」のもと。
動かし方: python3 docs/team_20261224/many.py（30 秒ほど）
"""
import numpy as np

KINDS = {                                   # 種類（同じ種類は、一緒に当たり、一緒に外れやすい）
    "安い会社": (1, 2, 3, 4, 5, 6, 38, 39),
    "外すだけ": (7, 8, 9, 27),
    "会社の発表": (10, 11, 12, 13, 14, 15),
    "下がった株": (17, 18, 19, 21),
    "静か・人気の無い株": (20, 22, 26, 28),
    "大量保有の届出": (31, 32),
    "投資信託か現金か": (29, 37),
}
ALONE = (16, 23, 24, 30, 33, 34, 35, 36)    # 1 つで 1 種類。40 は、ほかの平均なので数えない
MONTHS, SIMS, BLOCK = 200, 20000, 500


def t_value(x: np.ndarray) -> np.ndarray:
    return x.mean(1) / (x.std(1, ddof=1) / np.sqrt(x.shape[1]))


def passed(rng: np.random.Generator, kind: np.ndarray, same: float, every: float) -> np.ndarray:
    """通ったかどうか（回 × 検証）。same ＝ 同じ種類どうしの似方、every ＝ 全部に共通の似方。"""
    k, n_kind = len(kind), kind.max() + 1
    alone = np.bincount(kind)[kind] == 1
    inside = np.where(alone, 0.0, max(same - every, 0.0))
    out = []
    for _ in range(SIMS // BLOCK):
        x = (np.sqrt(every) * rng.standard_normal((BLOCK, MONTHS, 1))
             + np.sqrt(inside) * rng.standard_normal((BLOCK, MONTHS, n_kind))[:, :, kind]
             + np.sqrt(1 - every - inside) * rng.standard_normal((BLOCK, MONTHS, k)))
        half = MONTHS // 2
        out.append((x[:, :half].mean(1) > 0) & (t_value(x[:, half:]) >= 1.65) & (t_value(x) >= 1.65))
    return np.concatenate(out)


def main() -> None:
    groups = [*KINDS.values(), *[(n,) for n in ALONE]]
    kind = np.concatenate([[i] * len(g) for i, g in enumerate(groups)])
    rng = np.random.default_rng(20261224)
    print(f"検証 {len(kind)} 個・種類 {len(groups)}（40 を除く）。「でたらめの 95% より良い」の線は数えていない")
    for same, every in ((0.0, 0.0), (0.4, 0.0), (0.6, 0.05), (0.8, 0.1)):
        p = passed(rng, kind, same, every)
        n = p.sum(1)
        kinds = np.stack([p[:, kind == i].any(1) for i in range(len(groups))], 1).sum(1)
        cols = lambda c: "・".join(f"{k} {np.mean(c == k):.0%}" for k in range(3)) + f"・3 以上 {np.mean(c >= 3):.1%}"
        print(f"同じ種類の似方 {same}・全体の似方 {every}: 平均 {n.mean():.2f} 個 | 個数 {cols(n)} | 種類の数 {cols(kinds)}")


if __name__ == "__main__":
    main()
