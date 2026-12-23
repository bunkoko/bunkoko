"""選んだ数字の「通行料」と、いちばん良い 1 つを選ぶ代金（cfdbot/ax/toll.py）。docs/arxiv_calc.md 2.3。期待する数字は、手の計算・式・別に書いた数え方から。"""

import numpy as np
import pytest

from cfdbot.ax import toll as T


# --------------------------------------------------------------------------- 表 1・2: 通行料の式
def test_the_toll_is_the_number_of_choices_over_years_times_strength():
    assert T.after_toll(1.0, 5, 10) == pytest.approx(0.5)                           # 論文の例（10 年・5 個・1.0 → 0.5）
    assert T.after_toll(0.6, 3, 10) == pytest.approx(0.1)                           # 0.6 − 3 ÷（10 × 0.6）＝ 0.6 − 0.5
    assert T.after_toll(0.3, 1, 5) == pytest.approx(0.3 - 2 / 3)                    # 0 より下にもなる


def test_break_even_is_where_the_toll_leaves_exactly_what_you_had():
    x = T.break_even(1.62, 10, 16)
    assert T.after_toll(x, 10, 16) == pytest.approx(1.62) and x == pytest.approx(1.94, abs=0.005)               # docs/arxiv_methods.md の AX-13
    y = T.break_even(0.60, 1, 17)
    assert T.after_toll(y, 1, 17) == pytest.approx(0.60) and y == pytest.approx(0.69, abs=0.005)


def test_the_toll_is_what_choosing_eleven_weights_really_costs_on_average():
    """式を使わずに確かめる: 11 の方法の重みを 16 年の成績で決めると、その後の強さは、平均で、式のとおりに下がる。全体の量は数えないので、11 の重みは 10 個。"""
    rng, true = np.random.default_rng(1), np.linspace(0.0, 0.8, 11)
    seen = true + rng.standard_normal((200_000, 11)) / np.sqrt(16)                   # 1 年のふれが 1 の方法を、16 年見た平均
    past = np.sqrt((seen ** 2).sum(axis=1))                                          # 成績に比例した重みで持ったときの、過去の強さ
    later = (seen * true).sum(axis=1) / past                                         # 同じ重みの、その後の強さ
    assert T.after_toll(past, 10, 16).mean() == pytest.approx(later.mean(), abs=0.003)
    assert abs(T.after_toll(past, 11, 16).mean() - later.mean()) > 0.02              # 11 個と数えると合わない


# --------------------------------------------------------------------------- 表 3: いちばん良かった 1 つを選ぶ
def best_of_eight() -> float:
    """くじ 8 つのうち、いちばん大きいものの平均（細かい足し算で）。"""
    z = np.linspace(-9, 9, 200_001)
    top = np.exp(-z ** 2 / 2) / np.sqrt(2 * np.pi)
    below = np.cumsum(top) * (z[1] - z[0])
    return float((z * 8 * below ** 7 * top).sum() * (z[1] - z[0]))


def test_the_best_of_eight_matches_the_closed_formula_in_all_nine_cases():
    """過去 10 年 ＝ ばらつき 1/10。みんなに共通の運は、選び方を変えない。効くのは、1 つずつ別の分（1 − 似ぐあい）だけ。"""
    m, got = best_of_eight(), {(r["spread"], r["like"]): r for r in T.choose(worlds=200_000)}
    assert m == pytest.approx(1.4236, abs=1e-3) and list(got) == [(s, k) for s in (0.0, 0.1, 0.2) for k in (0.5, 0.7, 0.9)]
    for (spread, like), r in got.items():
        apart = spread ** 2 + (1 - like) / 10                                       # 見えた強さの、1 つずつ別の分のばらつき
        assert r["seen"] == pytest.approx(0.3 + m * np.sqrt(apart), abs=0.005)
        assert r["later"] == pytest.approx(0.3 + m * spread ** 2 / np.sqrt(apart), abs=0.005)
        assert r["together"] == pytest.approx(0.3 / np.sqrt(like + (1 - like) / 8), abs=0.005)


def test_choosing_among_equals_gains_nothing_however_good_it_looked():
    for r in T.choose(worlds=500):
        if r["spread"] == 0:
            assert r["later"] == pytest.approx(0.3, abs=1e-12) and r["seen"] > 0.4        # その後は、選んだ時に見えていた強さではなく、本当の強さ


@pytest.mark.parametrize("spread, like", [(0.1, 0.5), (0.2, 0.9)])
def test_the_worlds_agree_with_years_drawn_one_by_one(spread, like):
    """1 年ずつの成績（ふれ 1）を並べて、選ぶ・一緒に持つを、そのまま数える。"""
    rng, seen, later, together = np.random.default_rng(2), [], [], []
    for _ in range(1500):
        true = rng.normal(0.3, spread, 8)
        years = true + np.sqrt(like) * rng.standard_normal((410, 1)) + np.sqrt(1 - like) * rng.standard_normal((410, 8))
        past, after = years[:10].mean(axis=0), years[10:]                          # 10 年見て選び、その後の 400 年で測る
        i, all_eight = past.argmax(), after.mean(axis=1)
        seen.append(past[i])
        later.append(after[:, i].mean() / after[:, i].std())
        together.append(all_eight.mean() / all_eight.std())
    r = next(r for r in T.choose(worlds=100_000) if (r["spread"], r["like"]) == (spread, like))
    assert r["seen"] == pytest.approx(np.mean(seen), abs=0.03)
    assert r["later"] == pytest.approx(np.mean(later), abs=0.02) and r["together"] == pytest.approx(np.mean(together), abs=0.02)


# --------------------------------------------------------------------------- 項目と、報告の行
PART = T.PARTS[0]


def rows_under(text: list[str], title: str) -> list[list[str]]:
    """「**表 n: …**」の下の表の、見出しと線を除いた行。"""
    start = next(i for i, x in enumerate(text) if x.startswith(f"**{title}:"))
    table = []
    for x in text[start + 1:]:
        if x.startswith("|"):
            table.append([c.strip() for c in x.strip("|").split("|")])
        elif table:
            break
    return table[2:]


def test_the_part_is_section_2_3_and_can_be_sent_to_another_process():
    import json
    import pickle
    assert len(T.PARTS) == 1 and (PART.number, PART.item) == ("3", "AX-13・AX-3")
    assert pickle.loads(pickle.dumps(PART)) == PART                                  # scripts/arxiv_study.py は、別のプロセスで動かす
    got = PART.compute(worlds=300)
    assert json.loads(json.dumps(got)) == got and T.WORLDS == 20_000


def test_the_first_table_has_every_asked_case():
    got = PART.compute(worlds=10)
    assert [(r["seen"], r["count"]) for r in got["toll"]] == [(s, k) for s in (0.3, 0.6, 1.0) for k in (1, 3, 5, 10)]
    table = rows_under(PART.lines(got), "表 1")
    assert table[4] == ["0.60", "1 個", "0.27", "0.43", "0.50", "0.53"]                # 0.6 − 1 ÷（5・10・17・25 × 0.6）
    assert table[10] == ["1.00", "5 個", "0.00", "0.50", "0.71", "0.80"]
    assert table[1] == ["0.30", "3 個", "0 より下", "0 より下", "0 より下", "0 より下"]      # 0.3 − 3 ÷（25 × 0.3）＝ −0.1


def test_the_second_table_says_what_a_new_weighting_must_beat():
    table = rows_under(PART.lines(PART.compute(worlds=10)), "表 2")
    assert [(r[1], r[2], r[3], r[4]) for r in table] == [("10 個", "16 年", "1.62", "1.94"), ("1 個", "17 年", "0.60", "0.69")]


def reading(pairs) -> str:
    """選んだ 1 つ・一緒に持つ、の強さを差し替えたときの、表 3 の下の文。"""
    got = PART.compute(worlds=10)
    for r, (later, together) in zip(got["choose"], pairs, strict=True):
        r["later"], r["together"] = later, together
    text = PART.lines(got)
    last = max(i for i, x in enumerate(text) if x.startswith("|"))
    return "\n".join(text[last + 1:])


FIRST = "これから登録する検証は、「何通りもの平均を 1 つとして数える」形を先に考える"


def test_holding_all_is_put_first_only_where_it_did_better():
    always, never = reading([(0.3, 0.4)] * 9), reading([(0.4, 0.3)] * 9)
    assert FIRST in always and "9 つの場合の全部で、一緒に持つほうが上" in always
    assert FIRST not in never and "9 つの場合の全部で、選んだ 1 つのほうが上" in never
    mixed = reading([(0.3, 0.4)] * 4 + [(0.4, 0.3)] * 5)
    assert FIRST not in mixed and "一緒に持つほうが上なのは、9 つの場合のうち 4 つ（ばらつき 0 の似ぐあい 0.5・0.7・0.9、ばらつき 0.1 の似ぐあい 0.5）" in mixed
    assert all("済んだ検証は作り直さない" in x for x in (always, never, mixed))


def test_the_third_table_shows_what_was_seen_next_to_what_came_later():
    got = PART.compute(worlds=20_000)
    table = rows_under(PART.lines(got), "表 3")
    assert len(table) == 9 and table[0][:2] == ["0", "0.5"] and table[0][3] == "0.30" and table[0][5] == "一緒に持つ"
    assert table[8][:2] == ["0.2", "0.9"] and table[8][5] == "選んだ 1 つ"
    assert all(float(r[2]) > float(r[3]) for r in table)                             # 見えていた強さは、いつも、その後より大きい


def test_the_limits_of_the_formula_are_told():
    text = "\n".join(PART.lines(PART.compute(worlds=300)))
    assert "1 回ごとの結果は、大きくふれる" in text and "日数や、しきい値では、目安" in text        # きちんと成り立つのは重みだけ（docs/arxiv_methods.md の AX-13）
    assert "これから手に入る強さではない" in text and "M2 の 0.60 も、過去に見えた強さ" in text      # 1.62 は、選んだ後の数字
    assert "「通行料」と呼ぶ" in text                                                 # 見出しの言葉を、どこかで説明する
    assert "選んだ後も変わらない世界" in text and "ふれが小さくなるから" in text         # 選んだ 1 つに有利な置き方・一緒に持つ得は、儲けが増えるからではない


def test_the_discounted_strength_of_m2_is_the_one_in_the_other_table():
    from cfdbot.ax import shrink
    m2 = next(r for r in shrink.looked_good() if r["key"] == "short:M2")
    assert round(m2["seen"], 2) == 0.60 and round(m2["cut"], 2) == 0.30
    assert "割り引くと 0.30 ほど" in "\n".join(PART.lines(PART.compute(worlds=10)))


HARD = ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "パラメータ", "相関", "標準偏差", "買い", "売り")


def test_the_lines_use_plain_words():
    import re
    text = "\n".join(PART.lines(PART.compute(worlds=300)))
    assert not [w for w in HARD if w in text]
    assert not re.findall(r"[A-Za-z]{2,}", text)                                     # 英語の言葉は使わない（M2 などの呼び名は別）
