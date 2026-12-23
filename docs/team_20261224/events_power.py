"""出来事の後に持つ形（10・13・14）の「通る見込み」を、お金の分け方まで決めて数え直す（相場のデータは使わない。1 分ほど）。

動かし方: リポジトリの一番上で  python3 docs/team_20261224/events_power.py
chance.py は「いつも同じくらいの数を持っている」とみなした数字。ここでは、決算の季節に固まる開示の暦を作り、1 件ごとに、くらべる相手との差を、くじで引く。
通る ＝ 前半・後半ともプラスで、後半と全期間の t 値が 1.65 以上（でたらめとの比べは見ていない）。件数・ふれ・そろい方は、どれも見当。
くらべる分け方は 2 つ: 1 日に同じ額（その日の会社で割る）と、1 件に同じ額（上限は置かない。t 値は、お金の大きさでは変わらない）。
"""
import numpy as np
import pandas as pd

COST, YEARS = 0.001, (2008, 2026)
FORMS = {   # 番号: (持つ日数, 見当の真ん中〈いつも持っているとして年 %。コストの後〉, 1 年の件数の見当, 引き上げた会社が一緒に動く分〈年 %〉)
    10: (30, 2.5, 300, 4.0), 13: (60, 1.5, 400, 4.0), 14: (60, 1.8, 150, 4.0)}
CASES = {"ふつう": (1.0, 0.02), "そろわない": (1.0, 0.0), "よくそろう": (1.0, 0.1), "件数が半分": (0.5, 0.02), "件数が 1.5 倍": (1.5, 0.02)}   # 件数の倍率・同じ日に買った会社どうしのそろい方
GRID = np.arange(0, 14.1, 1.0)      # 8 割の線を探すときの、効き目（年 %。コストの後）


def business_days() -> pd.DatetimeIndex:
    """東証の営業日のまね（決まった日の休みだけ。1 年に 245 日ほど）。"""
    d = pd.bdate_range("2008-08-01", "2026-11-30")
    md, week = d.month * 100 + d.day, (d.day - 1) // 7 + 1
    fixed = np.isin(md, [101, 102, 103, 1231, 211, 320, 429, 503, 504, 505, 811, 923, 1103, 1123])
    monday = (d.weekday == 0) & (((d.month == 1) & (week == 2)) | ((d.month == 7) & (week == 3)) | ((d.month == 9) & (week == 3)) | ((d.month == 10) & (week == 2)))
    return d[~(fixed | monday)]


def calendar(rng, days: pd.DatetimeIndex, per_year: float) -> np.ndarray:
    """出来事を知った日の次の営業日の位置。半分は四半期の決算の季節（期末の 25〜45 日後）、半分はふだんの日。年を追って増える。"""
    out = []
    for y in range(YEARS[0], YEARS[1] + 1):
        k = rng.poisson(per_year * np.interp(y, [2008, 2012, 2016, 2020, 2023, 2026], [.55, .65, 1.0, .85, 1.5, 1.7]))
        q = rng.choice([3, 6, 9, 12], k, p=[.15, .28, .31, .26])
        end = pd.to_datetime(dict(year=np.full(k, y), month=q, day=1)) + pd.offsets.MonthEnd(0)
        lag = np.where(rng.random(k) < 0.5, np.clip(45 - rng.exponential(5, k), 25, 45), rng.uniform(-45, 45, k))
        out.append((end + pd.to_timedelta(np.floor(lag), unit="D")).to_numpy())
    pos = np.searchsorted(days.to_numpy(), np.concatenate(out), side="right")
    return np.sort(pos[(pos > 0) & (pos < len(days) - 1)])


def t_value(x):
    return x.mean(-1) / (x.std(-1, ddof=1) / np.sqrt(x.shape[-1]))


def passes(d):
    h = d.shape[-1] // 2
    a, b = d[..., :h], d[..., h:]
    return (a.mean(-1) > 0) & (b.mean(-1) > 0) & (t_value(b) >= 1.65) & (t_value(d) >= 1.65)


def run(hold: int, guess: float, per_year: float, style: float, alike: float, find=False, worlds=(8, 250), seed=1):
    days = business_days()
    n, month = len(days), np.unique(days.year * 12 + days.month, return_inverse=True)[1]
    m, fee = month.max() + 1, 100 * COST * 245 / hold                       # fee ＝ 1 年に消えるコスト（いつも持っているとして %）
    points = {"効く": guess + fee, "コストの前が 0": 0.0, **({float(x): x + fee for x in GRID} if find else {})}
    got = {}
    for c in range(worlds[0]):
        rng = np.random.default_rng([seed, c])
        b = calendar(rng, days, per_year)
        count, last = np.bincount(b, minlength=n), np.minimum(b + hold, n - 1)
        sd = np.exp(rng.normal(np.log(0.38), 0.3, len(b))) / np.sqrt(245)      # 1 日のふれ（小さい会社。年 38% の見当）
        event = np.repeat(np.arange(len(b)), last - b)
        when = b[event] + 1 + np.arange(len(event)) - np.repeat(np.cumsum(last - b) - (last - b), last - b)
        key, k = np.unique(event * m + month[when], return_counts=True)        # 1 件を、月ごとの塊に分ける
        e, q = key // m, key % m
        group = np.unique(b[e] * m + q, return_inverse=True)[1]
        held = np.bincount(when, minlength=n)
        ways = {"1 日に同じ額": 1 / (hold * count[b]), "1 件に同じ額": np.full(len(b), 1 / held.mean())}
        z = rng.standard_normal((worlds[1], len(key))) * np.sqrt(1 - alike) + rng.standard_normal((worlds[1], group.max() + 1))[:, group] * np.sqrt(alike)
        common = rng.standard_normal((worlds[1], m)) * style / 100 / np.sqrt(245)
        order = np.argsort(q, kind="stable")
        first = np.searchsorted(q[order], np.arange(m))                         # 月ごとに足すための並べ替え
        z = (z * sd[e] * np.sqrt(k))[:, order]
        for name, w in ways.items():
            use, have = np.bincount(month[when], w[event], m), np.bincount(month, minlength=m)
            noise = np.add.reduceat(z * w[e][order], first, axis=1) + common * use / np.sqrt(have) - np.bincount(month[b], w * COST, m)
            for point, x in points.items():
                d = noise + np.bincount(q, x / 100 / 245 * k * w[e], m)
                got.setdefault((name, point), []).append((passes(d).mean(), np.sqrt(12) * d.std(-1, ddof=1).mean() / (use.sum() / n), use.sum() / n))
    return {k: np.mean(v, axis=0) for k, v in got.items()}


def main() -> None:
    print("番号 | 場面 | 分け方 | 見当の真ん中が本当なら通る | 効き目 0（コストの前）で通る | 1 年のふれ（使っているお金に対して）| 8 割で通るのに要る効き目（年。コストの後）")
    for number, (hold, guess, per_year, style) in FORMS.items():
        for case, (times, alike) in CASES.items():
            r = run(hold, guess, per_year * times, style, alike, find=case == "ふつう")
            for name in ("1 日に同じ額", "1 件に同じ額"):
                need = ""
                if (name, 0.0) in r:
                    need = f"{np.interp(0.8, [r[name, float(x)][0] for x in GRID], GRID):.1f}%"
                print(f"{number} | {case} | {name} | {100 * r[name, '効く'][0]:.0f}% | {100 * r[name, 'コストの前が 0'][0]:.1f}% | {100 * r[name, '効く'][1]:.1f}% | {need}")


if __name__ == "__main__":
    main()
