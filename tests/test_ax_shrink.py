"""良く見えたものの割り引いた姿・見分けられる確率の天井・運の分（cfdbot/ax/shrink.py）。docs/arxiv_calc.md 2.7・2.8。期待する数字は、手の計算・式・別に書いた数え方から。"""

from pathlib import Path
from statistics import NormalDist

import numpy as np
import pytest

from cfdbot.ax import shrink as K

ROOT = Path(__file__).resolve().parents[1]
N = NormalDist()


# --------------------------------------------------------------------------- 見分けられる確率の天井（AX-17）
def test_the_ceiling_is_the_papers_example():
    """論文の例: 強さ 1.0 なら、半分に薄れるまで 11.9 年より長くないと、いつまで待っても、9 割の確率では見分けられない。"""
    assert K.ceiling(1.0, 11.9) == pytest.approx(0.90, abs=0.002)
    assert K.ceiling(0.0, 10) == pytest.approx(1 - N.cdf(1.65))                      # 効き目が無ければ、うその合格の割合だけ


def test_the_ceiling_by_hand():
    # 強さ 0.5・10 年で半分: 平均 0.5 × √（10 ÷ 1.386294）＝ 1.34291。5 年まで（ちょうど半分の半分）なら × √（1 − 1/2）
    assert K.ceiling(0.5, 10) == pytest.approx(1 - N.cdf(1.65 - 1.34291), abs=1e-5)
    assert K.ceiling(0.5, 10, years=5) == pytest.approx(1 - N.cdf(1.65 - 1.34291 * np.sqrt(0.5)), abs=1e-5)
    assert K.ceiling(0.5, 10, years=5) < K.ceiling(0.5, 10, years=10) < K.ceiling(0.5, 10)


@pytest.mark.parametrize("strength, half, years", [(1.0, 5, 3), (0.8, 10, 10)])
def test_no_way_of_reading_a_fading_record_does_better_than_the_ceiling(strength, half, years):
    """月ごとの成績を並べて数える: 薄れ方に合わせて重みをつけた t 値が、天井と同じ。ただの t 値は、それより下。"""
    rng, month = np.random.default_rng(3), (np.arange(years * 12) + 0.5) / 12
    fade = 0.5 ** (month / half)                                                     # half 年たつと、ちょうど半分
    gain = strength * fade / 12 + rng.standard_normal((40_000, len(month))) / np.sqrt(12)
    best = gain @ fade / np.sqrt((fade ** 2).sum() / 12)
    plain = gain.sum(axis=1) / np.sqrt(years)
    assert K.ceiling(strength, half, years) == pytest.approx((best > 1.65).mean(), abs=0.01)
    assert (plain > 1.65).mean() < K.ceiling(strength, half, years) + 0.005


def test_the_plain_t_value_peaks_and_then_falls_again():
    """ふつうの t 値（どの月も同じ重み）は、いちばん良い時でも天井に届かず、長く待ちすぎると、また下がる。"""
    strength, half = 0.25 * np.sqrt(3), 20
    years, best = K.plain_best(strength, half)
    month = (np.arange(12 * 200) + 0.5) / 12
    mean = np.cumsum(strength * 0.5 ** (month / half)) / 12 / np.sqrt((np.arange(12 * 200) + 1) / 12)            # t 値の平均を、月ごとに足して数える
    chance = np.array([1 - N.cdf(1.65 - m) for m in mean])
    assert years == pytest.approx((chance.argmax() + 1) / 12, abs=0.3) and best == pytest.approx(chance.max(), abs=0.001)
    assert round(years) == 36 and round(100 * best) == 43 and round(100 * K.ceiling(strength, half)) == 50
    assert chance[-1] < best - 0.15                                                  # 200 年待つと、ずっと低い


# --------------------------------------------------------------------------- 良く見えた 18 個（docs/reading_aids.md 7.1 の表と同じか）
def printed() -> list[list[str]]:
    """docs/reading_aids.md 7.1 の、良く見えたものの表の行。"""
    text = (ROOT / "docs/reading_aids.md").read_text(encoding="utf-8").split("### 7.1 ")[1].split("### 7.2 ")[0].splitlines()
    first = text.index("| 検証 | 見えた強さ | 割り引いた強さ | 残る割合 | そのときの判定 |") + 2
    return [[c.strip() for c in x.strip("|").split("|")] for x in text[first:first + 18]]


def test_the_eighteen_rows_are_the_printed_table_in_the_same_order():
    want, got = printed(), K.looked_good()
    assert len(want) == 18 and [r["name"] for r in got] == [w[0] for w in want]        # 名前・並び・印（＊ と ※）まで
    assert [f"{r['seen']:+.2f}" for r in got] == [w[1] for w in want] and [f"{r['cut']:+.2f}" for r in got] == [w[2] for w in want]
    assert [f"{r['cut'] / r['seen'] * 100:.0f}%" for r in got] == [w[3] for w in want]


def test_the_years_are_those_of_the_written_results():
    import csv
    with (ROOT / "docs/team_20261222/past_results.csv").open(encoding="utf-8") as f:
        years = {r["記号"]: float(r["年数"]) for r in csv.DictReader(f) if r["年数"]}
    for r in K.looked_good():
        assert r["years"] == years[r["key"]] and f"（{r['key']}）" in r["name"]


def test_only_j7_is_marked_as_not_to_be_used():
    assert [r["key"] for r in K.looked_good() if r["name"].endswith("※")] == ["J7"]


def test_each_row_gets_the_ceiling_of_its_discounted_strength():
    r = next(r for r in K.looked_good() if r["key"] == "stocks:T3")
    assert r["seen"] == pytest.approx(2.96 / np.sqrt(76))                             # t 値 2.96・76 年
    for h, p in zip((5, 10, 20), r["ceiling"], strict=True):
        assert p == pytest.approx(1 - N.cdf(1.65 - r["cut"] * np.sqrt(h / 1.386294)), abs=1e-6)        # 見えた強さではなく、割り引いた強さで
    assert r["ceiling"][0] < r["ceiling"][1] < r["ceiling"][2] < 1 - N.cdf(1.65 - r["seen"] * np.sqrt(20 / 1.386294))


# --------------------------------------------------------------------------- 束ねたとき
def cell(rows, count, years, half):
    row = next(r for r in rows if r["count"] == count)
    return row["shares"][K.WAITS.index(years)][K.HALVES.index(half)]


def test_the_bundles_are_the_asked_ones():
    rows = K.bundles()
    assert [r["count"] for r in rows] == [1, 3, 5, 11] and K.WAITS == (3, 5, 10, None) and K.HALVES == (5, 10, 20)
    assert [cell(rows, 1, None, h) for h in K.HALVES] == [pytest.approx(K.ceiling(0.25, h)) for h in K.HALVES]      # 1 本なら、天井の式のまま
    assert cell(rows, 11, None, 10) == pytest.approx(0.72, abs=0.005) and cell(rows, 11, 5, 10) == pytest.approx(0.47, abs=0.005)


def test_eleven_unrelated_records_held_together_are_root_eleven_times_stronger():
    """11 本を 1 か月ずつ作って足し合わせ、5 年後に数える（強さ 0.25・10 年で半分）。"""
    rng, month = np.random.default_rng(4), (np.arange(60) + 0.5) / 12
    fade, total = 0.5 ** (month / 10), np.zeros((40_000, 60))
    for _ in range(11):
        total += 0.25 * fade / 12 + rng.standard_normal(total.shape) / np.sqrt(12)
    t = total @ fade / np.sqrt(11 * (fade ** 2).sum() / 12)
    assert cell(K.bundles(), 11, 5, 10) == pytest.approx((t > 1.65).mean(), abs=0.01)


# --------------------------------------------------------------------------- 大当たりの物差し（AX-16）
def test_the_j7_numbers_are_those_written_in_its_document():
    doc = (ROOT / "docs/earnings_premium.md").read_text(encoding="utf-8")
    assert f"| 使った決算（全部） | {K.EVENTS:,} | 198 | {K.MEAN}% | 0.117% | {K.NET}% | {K.T} |" in doc
    assert f"使った決算の上位 1%（{K.TOP} 回）を除いた平均 0.221%、上位 1% が合計の {K.J7_TOP:.0%}、プラスの回 {K.J7_GAIN:.0%}" in doc
    assert "1 回同じ金額」= 決算 1 回ごとに同じ金額で持ち、1 回 0.10% を引いた平均と、月ごとの合計の t 値" in (ROOT / "scripts/agents.py").read_text(encoding="utf-8")      # t 値は、コストの後の平均のもの


def test_the_share_of_the_biggest_wins_by_hand():
    x = np.array([[10.0, 1.0, 1.0, -2.0], [1.0, 1.0, 1.0, 1.0], [2.0, 6.0, -5.0, 1.0], [5.0, -10.0, 1.0, 1.0]])
    got = K.top_share(x, 1)
    assert got[:3] == pytest.approx([1.0, 0.25, 1.5]) and np.isinf(got[3])            # 合計がマイナスなら、割合は「とても大きい」側に数える（マイナスの割合にしない）
    assert K.top_share(x[:1], 2) == pytest.approx([1.1])


def curve(df):
    """平均 0・ばらつき 1 にそろえた、くじの形（None は釣り鐘）の、細かい点と高さ。"""
    if df is None:
        z = np.linspace(-12, 12, 2_000_001)
        height = np.exp(-z ** 2 / 2)
    else:
        z = np.linspace(-600, 600, 6_000_001)
        height = (1 + z ** 2 / (df - 2)) ** (-(df + 1) / 2)                          # ばらつき 1 に縮めた、自由度 df の t 分布
    return z, height / height.sum()


@pytest.mark.parametrize("i, df", [(0, None), (1, 5), (2, 4), (3, 3)])
def test_the_middle_share_and_the_gains_agree_with_the_curve(i, df):
    z, p = curve(df)
    assert (p * z ** 2).sum() == pytest.approx(1.0, abs=0.01)
    tail = p[::-1].cumsum()[::-1] <= 39 / 3881                                       # いちばん大きい 1%
    swing = 0.461 * np.sqrt(3881) / 3.91
    share = 39 / 3881 * (0.461 + swing * (p * z)[tail].sum() / p[tail].sum()) / 0.461
    r = K.big_wins(swing, repeats=1500)[i]
    assert r["middle"] == pytest.approx(share, abs=0.02) and r["low"] < r["middle"] < r["high"]
    assert r["gain"] == pytest.approx(p[z > -0.461 / swing].sum(), abs=0.002)


def test_the_swing_belongs_to_the_mean_after_cost():
    """t 値 3.91 は、コストの後の平均 0.361% のもの。コストの前の 0.461% と組にした 7.35% は、参考だけ。"""
    assert K.SWING == pytest.approx(5.75, abs=0.005) and K.FIRST_SWING == pytest.approx(7.35, abs=0.006)
    assert K.NET / (K.SWING / np.sqrt(K.EVENTS)) == pytest.approx(K.T)


# --------------------------------------------------------------------------- 仲間の成績と、運の分（AX-18）
def used_rows():
    """csv を 1 行ずつ、別に数える: 記号・まとまり・t 値・強さ（書いてあるものから。物差しに入れない理由のある行と、年数や数字の無い行は使わない）。"""
    import csv
    got = []
    with (ROOT / "docs/team_20261222/past_results.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["物差しに入れない理由"] or not r["年数"]:
                continue
            root = float(r["年数"]) ** 0.5
            chance = float(r["0を超える確率（%）"] or 0)
            if r["t値（全期間）"]:
                t = float(r["t値（全期間）"])
            elif 0 < chance < 100:
                t = N.inv_cdf(chance / 100)
            elif r["シャープ（全期間）"]:
                t = float(r["シャープ（全期間）"]) * root
            else:
                continue
            got.append((r["記号"], r["まとまり"], t, t / root))
    return got


def test_the_counts_over_each_line_agree_with_a_plain_count():
    rows, got = used_rows(), K.compute_kin()
    assert len(rows) == got["used"] == 73
    for r, line, luck in zip(got["lines"], (1.0, 1.65, 2.5), (0.1587, 0.0495, 0.0062), strict=True):
        assert r["line"] == line and r["count"] == sum(t >= line for _, _, t, _ in rows)
        assert r["luck"] == pytest.approx(73 * luck, abs=0.01)
        assert r["share"] == pytest.approx(min(1.0, r["luck"] / r["count"]))


def test_the_bad_looking_ones_are_counted_too():
    """良く見えたものだけを数えると「残りは本物」と読まれやすい。同じ線の、悪いほうの数も並べる。"""
    rows, got = used_rows(), K.compute_kin()["bad"]
    assert got == {"line": 1.65, "count": sum(t <= -1.65 for _, _, t, _ in rows), "luck": pytest.approx(73 * 0.0495, abs=0.01)}
    text = "\n".join(K.lines_kin(K.compute_kin()))
    assert f"−1.65 以下の、悪く見えたものも {got['count']} 個ある" in text and "コストの分も入っている" in text


def test_a_share_of_luck_is_never_more_than_all():
    few = K.over_lines(np.array([0.5] * 98 + [1.2, 3.0]))
    assert few[0]["count"] == 2 and few[0]["share"] == 1.0                           # 運なら 16 個のはずが 2 個 → 800% ではなく 100%
    assert few[2]["count"] == 1 and few[2]["share"] == pytest.approx(0.62, abs=0.005)
    assert K.over_lines(np.zeros(5))[2] == {"line": 2.5, "count": 0, "luck": pytest.approx(0.031, abs=0.001), "share": 1.0}      # 1 つも無くても止まらない
    assert K.over_lines(np.array([1.65]))[1]["count"] == 1                           # ちょうど線の上は「以上」


def test_the_families_are_the_used_rows_grouped_in_the_written_order():
    by = {}
    for _, name, _, s in used_rows():
        by.setdefault(name, []).append(s)
    want = [(n, len(v), sum(v) / len(v)) for n, v in by.items() if len(v) >= 2]
    got = [(r["name"], r["count"], r["mean"]) for r in K.compute_kin()["kin"]]
    assert [g[:2] for g in got] == [w[:2] for w in want] and [g[2] for g in got] == pytest.approx([w[2] for w in want])
    assert got != sorted(got, key=lambda g: -g[2])                                   # 良い順にしない


# --------------------------------------------------------------------------- 報告の行
@pytest.fixture(scope="module")
def seven():
    return K.compute(repeats=200)


def rows_under(text, title):
    i = next(i for i, x in enumerate(text) if x.startswith(f"**{title}"))
    first = next(j for j in range(i, len(text)) if text[j].startswith("|")) + 2
    last = next((j for j in range(first, len(text)) if not text[j].startswith("|")), len(text))
    return [[c.strip() for c in x.strip("|").split("|")] for x in text[first:last]]


def test_the_first_table_shows_the_cut_forms_of_what_was_seen(seven):
    rows = rows_under(K.lines(seven), "表 1")
    assert len(rows) == 18
    t3 = rows[0]                                                                     # 0.3395 × 0.57 ＝ 0.194・× 0.3 ＝ 0.102
    assert t3[:6] == ["ハロウィーン（stocks:T3）", "0.34", "76 年", "0.27", "0.19", "0.10"]
    assert [r[2] for r in rows if "TS-1C" in r[0]] == ["9.25 年"]                       # 元の表のとおり（丸めない）


def test_the_reading_of_the_first_table_comes_from_the_numbers_without_j7(seven):
    text = "\n".join(K.lines(seven))
    assert "1 本では、答えが出にくい" in text and "J7 を除く 17 個のどれも、5 割に届かない" in text
    strong = {**seven, "good": [{**r, "ceiling": [0.2, 0.6, 0.7]} for r in seven["good"]]}
    said = "\n".join(K.lines(strong))
    assert "どれも、5 割に届かない" not in said and "17 個のうち、5 割に届くのは、5 年で半分なら 0 個、10 年なら 17 個、20 年なら 17 個" in said


def test_the_second_table_has_every_bundle(seven):
    rows = rows_under(K.lines(seven), "表 2")
    assert len(rows) == 12
    r = next(r for r in rows if r[0].startswith("11 本") and r[1] == "10 年")
    # 強さ 0.25 × √11 ＝ 0.8292、× √（10 ÷ 1.3863）＝ 2.2270。3・5・10 年なら、さらに × 0.5833・0.7071・0.8660 → 1.2990・1.5747・1.9286。1.65 からの差で、釣り鐘の表を引く
    # ふつうの t 値の、いちばん良い時: 平均は 0.8292 × √10 × 0.7666 ＝ 2.0101（18 年ほど）→ 64%
    assert r[2:] == ["36%", "47%", "61%", "72%", "64%（18 年後）"]
    text = "\n".join(K.lines(seven))
    assert "上限が 5 割ほどに届くのは、3 本（20 年）・5 本（20 年）・11 本（10・20 年）" in text
    assert "ふつうの t 値で 5 割ほどに届くのは、5 本（20 年）・11 本（10・20 年）" in text
    assert "長く待ちすぎると、また下がる" in text and "今の強さは、もっと弱い" in text


def test_the_third_table_puts_the_real_numbers_next_to_the_even_world(seven):
    text = K.lines(seven)
    rows = rows_under(text, "表 3")
    assert len(rows) == 5 and rows[4][0].startswith("J7") and rows[4][1] == "53%" and rows[4][3] == "51%"
    assert "J7 の判定と扱い（少額の本番は勧めない）は変えない" in "\n".join(text)


@pytest.mark.parametrize("low, high, said", [(0.6, 0.7, "範囲より下"), (0.4, 0.5, "範囲より上"), (0.4, 0.6, "範囲の中")])
def test_where_j7_stands_comes_from_the_main_swing(seven, low, high, said):
    moved = {**seven, "wins": [{**r, "low": low, "middle": (low + high) / 2, "high": high} for r in seven["wins"]]}
    text = "\n".join(K.lines(moved))
    assert f"4 通りの形のどれでも、{said}" in text


def test_the_place_of_j7_depends_on_the_guessed_swing(seven):
    """ばらつき 5.75% は見当。もっと小さければ、同じ 53% が範囲より上になる → 「片寄りは無い」とは言わない。"""
    assert [r["tail"] for r in seven["wins_small"]] == [None, 5, 4, 3] and K.SMALL_SWING == 4.5
    big = K.big_wins(K.SMALL_SWING, repeats=1500)
    assert big[1]["high"] < 0.53 and big[2]["high"] < 0.53                           # 自由度 5・4 でも、範囲より上になる
    text = "\n".join(K.lines(seven))
    assert "ばらつきは見当" in text and "J7 に片寄りが無い、とは言えない" in text
    assert len(rows_under(K.lines(seven), "表 3")[0]) == 6


def test_where_j7_stands_can_differ_by_the_shape(seven):
    ends = [(0.2, 0.4), (0.3, 0.6), (0.3, 0.6), (0.6, 0.8)]
    moved = {**seven, "wins": [{**r, "low": a, "high": b} for r, (a, b) in zip(seven["wins"], ends)]}
    assert "- J7 の 53% は、釣り鐘の形では、範囲より上／自由度 5 の形・自由度 4 の形では、範囲の中／自由度 3 の形では、範囲より下" in "\n".join(K.lines(moved))


def test_the_kin_report_tells_what_the_table_is_for():
    text = K.lines_kin(K.compute_kin())
    whole = "\n".join(text)
    assert [r[0] for r in rows_under(text, "表 1")] == ["1.00 以上", "1.65 以上", "2.50 以上"]
    assert len(rows_under(text, "表 2")) == len(K.compute_kin()["kin"])
    assert "やめる理由にも、高い仲間を選ぶ理由にもしない" in whole and "100% と書く" in whole and "残りが「本物」という意味でもない" in whole


HARD = ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "パラメータ", "相関", "標準偏差", "分布", "買い", "売り", "nan", "inf")


def test_the_lines_use_plain_words(seven):
    for text in ("\n".join(K.lines(seven)), "\n".join(K.lines_kin(K.compute_kin()))):
        assert not [w for w in HARD if w in text]


def test_the_parts_plug_in_and_can_be_stored(seven):
    import json
    assert [(p.number, p.item) for p in K.PARTS] == [("7", "AX-16・AX-17"), ("8", "AX-18")]
    assert json.loads(json.dumps(seven)) == seven and json.loads(json.dumps(K.compute_kin())) == K.compute_kin()
