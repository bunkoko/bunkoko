"""出来事 1 件に、同じ額（AX-19）。決まりは docs/arxiv_calc.md 2.10。

決算の出方に似せた暦の上で、1 件ごとに少しだけ効き目のある出来事を作り、お金の分け方だけを替えて、判定の線を通る割合をくらべる。
分け方は 2 つ: 「1 日に同じ額」（その日の一覧に 5 分の 1 ずつ）と「1 件に同じ額」（1 件 5%、全部で 100% まで。超える日は、みんなを同じだけ薄める）。
参考に、「持っている株を等分」（1 社 20% まで。P1〜P3 の形）ともくらべる（2026-12-23 に、点検の後で足した。決まりの外）。
相場のデータは使わない: 乱数で作った世界だけ。値動きは、同じ日の全銘柄の平均との差として作る。
"""

from __future__ import annotations

from math import sqrt

import numpy as np

from cfdbot import ax as A

YEAR, YEARS, HOLD = 245, 9.9, 5                # 1 年の営業日・年数・持つ日数（知った日の次の日から 5 日）
SEASONS, PER_SEASON = 4, 123                   # 1 年の山の数・1 つの山の件数（平均。日ごとの件数は、くじで決まる）
SEASON_DAYS, PEAK, WIDTH, FLOOR, LEAD = 25, 14, 5.0, 0.05, 15          # 山の長さ・いちばん多い日・山の幅・すその高さ・年の始まりから山までの日数
EFFECT, COST = 0.0021, 0.0010                  # 1 件の効き目（コストの前）・往復のコスト
SWING, TAIL = 0.06, 4                          # 1 件の、5 日のふれ・飛び値の多さ（自由度 4 の t 分布）
LINKS = (0.0, 0.02, 0.05, 0.10)                # 同じ日に持つ株どうしの、動きのそろい方
EACH = 0.05                                    # 1 件に入れる額（お金の 5%）
CAP = 0.20                                     # 参考: 持っている株を等分するときの、1 社の上限（docs/pre_earnings.md 2 章の「重み」）
WORLDS, BATCH = 3000, 250                      # 世界の数・1 度に作る数
T_MIN = 1.65                                   # 判定の線（1 回目として）
APART = 0.03                                   # 計算の前に決めた読み方: これより小さい差は、差とは読まない
WAYS = {"day": "1 日に同じ額", "event": "1 件に同じ額"}
SPLITS = (*WAYS, "held")                       # held ＝ 参考の「持っている株を等分」


# --------------------------------------------------------------------------- 暦と、お金の分け方
def calendar() -> np.ndarray:
    """日ごとの、出来事の件数の平均。1 年に 4 回、25 日の山。"""
    x = np.arange(SEASON_DAYS)
    shape = np.exp(-0.5 * ((x - PEAK) / WIDTH) ** 2) + FLOOR
    out = np.zeros(int(YEAR * YEARS))
    for s in range(int(YEARS * SEASONS)):
        start = int(s * YEAR / SEASONS) + LEAD
        part = out[start:start + SEASON_DAYS]
        part += (shape / shape.sum() * PER_SEASON)[:len(part)]
    return out


def books(n: np.ndarray, own: np.ndarray) -> dict:
    """世界 × 日の件数 n と、1 件ごとの 5 日ぶんの動き own（世界・日の順に並ぶ）から、分け方ごとの、日ごとの数字。

    d 日目に知った出来事は、d＋1〜d＋5 日目の動きを受ける。own ＝ 持ち高 × 動きの合計、use ＝ 使っているお金の割合、
    trade ＝ 持ち高の変わった分の半分（入って出れば、持ち高 1 つ分。薄める・戻す分も入る）。
    """
    worlds, days = n.shape
    span = days + HOLD
    at = np.repeat(np.arange(n.size), n.ravel())
    some, alive = (n > 0).astype(float), np.zeros((worlds, span))
    day = {"own": np.zeros((worlds, span)), "use": np.zeros((worlds, span)), "trade": np.zeros((worlds, span))}
    summed = np.zeros((worlds, span))
    for j in range(HOLD):
        move = np.bincount(at, weights=own[:, j], minlength=n.size).reshape(worlds, days)        # その日の一覧の、j＋1 日目の動きの合計
        spot = slice(1 + j, 1 + j + days)
        alive[:, spot] += n
        summed[:, spot] += move
        day["own"][:, spot] += move / np.maximum(n, 1) / HOLD
        day["use"][:, spot] += some / HOLD
    new, gone, listed, left = (np.zeros((worlds, span)) for _ in range(4))
    new[:, 1:1 + days], gone[:, 1 + HOLD:] = n, n[:, :days - 1]
    listed[:, 1:1 + days], left[:, 1 + HOLD:] = some, some[:, :days - 1]
    day["trade"] = (listed + left) / HOLD / 2

    def each(most):                                                                              # 持っている全部に同じ額（1 件 most まで・全部で 100% まで）
        weight = np.minimum(most, 1 / np.maximum(alive, 1))
        before = np.hstack([np.zeros((worlds, 1)), weight[:, :-1]])
        return {"own": weight * summed, "use": weight * alive, "trade": (new * weight + gone * before + (alive - new) * np.abs(weight - before)) / 2}
    return {"day": day, "event": each(EACH), "held": each(CAP)}


# --------------------------------------------------------------------------- 値動きと、月ごとの成績
def swings(link: float) -> tuple[float, float]:
    """1 日のふれを、その株だけの分と、同じ日に持つ株に共通の分に分ける。合わせると、いつも 5 日で 6%。"""
    return SWING * sqrt((1 - link) / HOLD), SWING * sqrt(link / HOLD)


def luck(g: np.random.Generator, count: int) -> np.ndarray:
    """1 件ごと・1 日ごとのくじ（件 × 5）。ばらつき 1 で、飛び値が多い。"""
    return g.standard_t(TAIL, (count, HOLD)) / sqrt(TAIL / (TAIL - 2))


def months(x: np.ndarray) -> np.ndarray:
    """日ごとの数字を、1 年の 12 分の 1 ずつ足す。終わっていない最後の月は入れない。"""
    whole = int(YEARS * 12)                                                                      # 118 か月
    first = -(-np.arange(whole + 1) * YEAR // 12)                                                # m か月目の始まりの日（切り上げ）
    return np.add.reduceat(x[:, :first[-1]], first[:-1], axis=1)


def pieces(g: np.random.Generator, worlds: int) -> dict:
    """月ごとの部品。そろい方と効き目は、後から掛けて足すだけなので、どの場面でも同じ世界を使い回せる。"""
    rate = calendar()
    n = g.poisson(rate, (worlds, len(rate)))
    push = g.standard_normal((worlds, len(rate) + HOLD))
    out = {}
    for way, b in books(n, luck(g, int(n.sum()))).items():
        out[way] = {"own": months(b["own"]), "common": months(b["use"] * push), "use": months(b["use"]), "trade": months(b["trade"])}
    return {**out, "events": int(n.sum())}


def result(piece: dict, link: float, effect: float, every_trade: bool = False) -> np.ndarray:
    """月ごとの成績。コストは、1 件につき往復 1 回分。every_trade なら、薄める・戻す分の入れ替えにもかける。"""
    own, common = swings(link)
    moved = own * piece["own"] + common * piece["common"]
    if every_trade:
        return moved + effect / HOLD * piece["use"] - COST * piece["trade"]
    return moved + (effect - COST) / HOLD * piece["use"]


def passes(m: np.ndarray) -> np.ndarray:
    """いつもの条件のうち、値だけで決まる 3 つ: 前半・後半ともプラス、後半と全期間の t 値が 1.65 以上。"""
    half = m.shape[1] // 2

    def t(x):
        return x.mean(axis=1) / (x.std(axis=1, ddof=1) / sqrt(x.shape[1]))
    return (m[:, :half].mean(axis=1) > 0) & (m[:, half:].mean(axis=1) > 0) & (t(m[:, half:]) >= T_MIN) & (t(m) >= T_MIN)


# --------------------------------------------------------------------------- 通しで
CASES = {"effect": (EFFECT, False), "every": (EFFECT, True), "even": (COST, False), "none": (0.0, False)}


def compute(worlds: int = WORLDS, batch: int = BATCH) -> dict:
    """そろい方ごとの、分け方ごとに線を通る割合と、その差。どの場面も、同じ世界を使い回す。"""
    g, events, spent = A.rng("出来事 1 件に同じ額"), 0, {way: np.zeros(2) for way in SPLITS}
    hits = {(link, case, way): [] for link in LINKS for case in CASES for way in SPLITS}
    for start in range(0, worlds, batch):
        p = pieces(g, min(batch, worlds - start))
        events += p["events"]
        for way in SPLITS:
            spent[way] += p[way]["trade"].sum(), p[way]["use"].sum() / HOLD
        for link, case, way in hits:
            hits[link, case, way].append(passes(result(p[way], link, *CASES[case])))
    rows = []
    for link in LINKS:
        row = {"link": link}
        for case in CASES:
            day, event, held = (np.concatenate(hits[link, case, way]).astype(float) for way in SPLITS)
            row[case] = {"day": float(day.mean()), "event": float(event.mean()), "held": float(held.mean()), "gap": float((event - day).mean()), "gap_held": float((event - held).mean()),
                         "error": float((event - day).std() / sqrt(worlds))}                     # 同じ世界どうしの差の、くじの誤差
        rows.append(row)
    return {"worlds": worlds, "events": events / worlds, "trades": {way: float(a / b) for way, (a, b) in spent.items()}, "links": rows}


# --------------------------------------------------------------------------- 報告の行
def _points(gap: float) -> str:
    v = round(100 * gap, 1)
    return f"{v:+.1f}".replace("-", "−") if v else "0.0"


def _reading(rows: list[dict], case: str) -> str:
    """計算の前に決めた読み方: 差が 3 ポイントより小さければ、差とは読まない。"""
    def some(want):
        return "・".join(f"{r['link']:g}" for r in rows if want(round(r[case]["gap"], 9)))
    said = [f"そろい方が {some(want)} のときは、{word}" for want, word in (
        (lambda x: x >= APART, "1 件に同じ額のほうが通りやすい"), (lambda x: x <= -APART, "1 日に同じ額のほうが通りやすい"),
        (lambda x: abs(x) < APART, "差とは読まない")) if some(want)]
    if all(abs(round(r[case]["gap"], 9)) < APART for r in rows):
        return "どのそろい方でも、差とは読まない"
    return "。".join(said)


def lines(got: dict) -> list[str]:
    rows = got["links"]
    day, event = WAYS.values()
    extra = got["trades"]["event"] / got["trades"]["day"] - 1
    form = f"{event}（1 件 {A.pct(EACH)}・全部で 100% まで）"
    return [f"**表 1: 本当に効き目のある出来事が、判定の線を通る割合**（1 件の効き目 {A.pct(EFFECT, 2)}・往復のコスト {A.pct(COST, 2)}）", "",
            f"決算の出方に似せた暦で、{YEARS} 年に {got['events']:,.0f} 件くらい。作った世界を {got['worlds']:,}。知った日の次の日から {HOLD} 日持つ。"
            f"線は、いつもの 4 つの条件のうち、値だけで決まる 3 つ: 前半・後半ともプラスで、後半と全期間の t 値（たまたまでは出にくい度合い）が {T_MIN} 以上。「でたらめより良いか」は、ここでは見ていない。"
            "動きのそろい方 ＝ 同じ日に持つ株どうしが、どれくらい一緒に動くか（0 ＝ ばらばら、1 ＝ まったく同じ。全銘柄の平均との差で見る）。", "",
            *A.table(["動きのそろい方", f"{day}（その日に知った分に、お金の 5 分の 1）", form, "差（ポイント）", "差（薄めたり戻したりのコストも数えたとき）"],
                     [[f"{r['link']:g}", A.pct(r["effect"]["day"], 1), A.pct(r["effect"]["event"], 1), _points(r["effect"]["gap"]), _points(r["every"]["gap"])] for r in rows]), "",
            f"差には、くじの誤差が前後 {100 * max(r['effect']['error'] for r in rows):.1f} ポイントくらいある。差が 3 ポイントより小さければ、差とは読まない、と先に決めてある。", "",
            f"**{_reading(rows, 'effect')}。けれど、薄めたり戻したりのコストがかかる。この分まで数えると、{_reading(rows, 'every')}。** "
            f"混んだ日は、100% に収めるために、持っている分を薄めたり戻したりするので、入れ替えの合計が、「{day}」より {A.pct(extra)} 多くなる（使ったお金の額をそろえてくらべて）。", "",
            f"くらべたのは、E1 のように、その日に知った分に 5 分の 1 ずつ入れる形と。P1〜P3 や J7 のように、持っている株を等分する形とのくらべは、参考の表（下）。", "",
            "**表 2: 効き目が無いのに、線を通ってしまう割合**", "",
            *A.table(["動きのそろい方", f"コストを引くとちょうど 0: {day}", event, f"コストの前が 0: {day}", event],
                     [[f"{r['link']:g}", *(A.pct(r[case][way], 1) for case in ("even", "none") for way in WAYS)] for r in rows]), "",
            f"どちらの分け方でも、運だけで通る割合は、大きくて {A.pct(max(r[case][way] for r in rows for case in ('even', 'none') for way in WAYS), 1)}（コストの後がちょうど 0 のとき）。分け方を替えると通りやすくなる分が、運だけの合格を増やしたせいではないか、を見る表。", "",
            f"**参考（決まりの外。2026-12-23 に、点検の後に足した）: 持っている株を、毎日、等分する形（1 社 {A.pct(CAP)} まで。P1〜P3 の分け方。持つ日数は {HOLD} 日のまま）とくらべると**", "",
            *A.table(["動きのそろい方", "持っている株を等分", form, "差（ポイント）", "差（薄めたり戻したりのコストも数えたとき）"],
                     [[f"{r['link']:g}", A.pct(r["effect"]["held"], 1), A.pct(r["effect"]["event"], 1), _points(r["effect"]["gap_held"]), _points(r["every"]["gap_held"])] for r in rows]), "",
            "参考なので、読み方は、先に決めていない。P1〜P3・J14 などの、登録済みの決まりは変えない。"]


PARTS = (A.Part("10", "出来事 1 件に、同じ額", "AX-19", compute, lines),)
