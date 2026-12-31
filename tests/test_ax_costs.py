"""値段を見る前のコスト（cfdbot/ax/costs.py と docs/team_20261222/costs.csv。AX-2）。docs/arxiv_calc.md 2.6。期待する数字は、手の計算と、文書そのものから。"""

import csv
import re
from pathlib import Path

import pytest

from cfdbot.ax import costs as C

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "docs/team_20261222/costs.csv"
HEAD = ["まとまり", "検証", "文書", "行", "前（年%）", "後（年%）", "1 日の入れ替え（%）", "往復のコスト（%）", "持つ日数", "済み", "注"]
with FILE.open(encoding="utf-8", newline="") as f:
    ROWS = list(csv.DictReader(f))
BY = {r["検証"]: r for r in ROWS}
SHAPE = "形から決まる数"                                             # 毎日 1 往復 ＝ 100%。文書の数字ではない


def number(x: str) -> float:
    return float(x.replace("−", "-").replace("＋", "+").rstrip("%"))


GROWS = {"docs/agents.md": "### 12.6 "}                              # 先の記録が足されていく章。ここから後ろは、番号がずれる


def near(row) -> str:
    """出どころの行と、その前後 3 行の文。行は、番号か、「その行にしか無い文」（まだ途中に記録が足される文書は、番号がずれるので、文で書く。いくつでも）。"""
    text = (ROOT / row["文書"]).read_text(encoding="utf-8").splitlines()
    if row["行"].startswith("「"):
        found = [[i + 1 for i, x in enumerate(text) if words in x] for words in re.findall("「([^」]+)」", row["行"])]
        assert found and all(len(at) == 1 for at in found), (row["検証"], found)
        spots = [at[0] for at in found]
    else:
        spots = [int(n) for n in row["行"].split("・")]
        grows = next((i + 1 for i, x in enumerate(text) if row["文書"] in GROWS and x.startswith(GROWS[row["文書"]])), len(text) + 1)
        assert all(1 <= n < grows for n in spots), (row["検証"], spots, grows)
    return "\n".join(x for n in spots for x in text[max(n - 4, 0):n + 3])


def written(text: str) -> set[float]:
    """文の中の、% の付いた数字。"""
    return {number(x) for x in re.findall(r"[+＋−-]?\d+(?:\.\d+)?%", text)}


# --------------------------------------------------------------------------- 写した数字
def test_the_file_has_the_registered_columns_and_no_name_twice():
    assert list(ROWS[0]) == HEAD and len(BY) == len(ROWS)
    assert all(None not in r and r["済み"] in ("0", "1") for r in ROWS)
    assert [r["検証"].split()[0] for r in ROWS if r["済み"] == "0"] == ["P1", "P2", "P3", "J14", "S-M2", "S-M2b", "S-F1", "S-E1", "S-E1s", "S-J7"]


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r["検証"])
def test_every_number_stands_in_the_document_it_names(row):
    text, made = near(row), row["注"].partition("計算した数: ")[2].split("。")[0]
    for key, name in (("前（年%）", "前"), ("後（年%）", "後"), ("1 日の入れ替え（%）", "入れ替え"), ("往復のコスト（%）", "往復")):
        if not row[key] or f"{name}＝" in made or (name == "入れ替え" and SHAPE in row["注"]):
            continue
        assert float(row[key]) in written(text), (name, row[key])
    if row["持つ日数"] in ("5", "20", "60") and row["済み"] == "0":
        assert f"{row['持つ日数']} 日" in text or f"{row['持つ日数']} 営業日" in text or "1 日に入れ替える割合" in text


@pytest.mark.parametrize("row", [r for r in ROWS if "計算した数: " in r["注"]], ids=lambda r: r["検証"])
def test_every_derived_number_is_the_sum_it_says(row):
    """注の式の〔 〕の中は、出どころの行の近くにある字。式を計算すると、書いてある数字になる。"""
    text = near(row)
    for name, formula in re.findall(r"(前|後|入れ替え)＝([^、。]+)", row["注"].partition("計算した数: ")[2].split("。")[0]):
        for quoted in re.findall(r"〔(.+?)〕", formula):
            assert quoted in text, quoted
        plain = re.sub(r"〔(.+?)〕", lambda m: f"({number(m[1])})", formula).translate(str.maketrans("＋−×÷（）", "+-*/()"))
        assert re.fullmatch(r"[-+*/(). \d]+", plain)
        key = {"前": "前（年%）", "後": "後（年%）", "入れ替え": "1 日の入れ替え（%）"}[name]
        assert float(row[key]) == pytest.approx(eval(plain), abs=0.006), plain                 # noqa: S307  上で、数字と記号だけと確かめた


def test_an_empty_number_says_why():
    for r in ROWS:
        if r["済み"] == "1" and not r["前（年%）"] or r["済み"] == "0" and not r["1 日の入れ替え（%）"]:
            assert "無い" in r["注"] or "幅でしか" in r["注"], r["検証"]


def test_the_written_turnover_agrees_with_before_minus_after():
    """1 日の入れ替え × 往復 × 245 日が、前と後の差に合う（写しまちがい・日と月の取りちがえが無い）。"""
    seen = 0
    for r in ROWS:
        if r["前（年%）"] and r["後（年%）"] and r["1 日の入れ替え（%）"]:
            seen += 1
            gap = float(r["前（年%）"]) - float(r["後（年%）"])
            assert float(r["1 日の入れ替え（%）"]) / 100 * float(r["往復のコスト（%）"]) * 245 == pytest.approx(gap, abs=0.55), r["検証"]
    assert seen == 8


# --------------------------------------------------------------------------- 計算
def test_the_yearly_cost_by_hand():
    assert C.yearly(0.14, 0.001) == pytest.approx(0.0343)                                       # 14% × 0.10% × 245
    assert C.yearly(1.0, 0.001, times=12) == pytest.approx(0.012)                               # 毎月ぜんぶ入れ替え
    assert C.full("5") == (0.2, 245) and C.full("2") == (0.5, 245) and C.full("1 か月") == (1.0, 12)


def made(tmp_path, rows):
    p = tmp_path / "costs.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerows([HEAD, *rows])
    return p


def test_the_two_lists_by_hand(tmp_path):
    p = made(tmp_path, [
        ["あ", "半分", "x.md", "1", "8", "4", "", "0.10", "5", "1", ""],
        ["あ", "負け", "x.md", "1", "-1", "-3", "", "0.10", "5", "1", ""],
        ["あ", "ぜんぶ", "x.md", "1", "1", "-1", "", "0.10", "5", "1", ""],
        ["あ", "前が無い", "x.md", "1", "", "2", "", "0.10", "5", "1", "無い"],
        ["い", "借りた", "x.md", "1", "", "", "20", "0.10", "5", "0", ""],
        ["い", "二日", "x.md", "1", "", "", "", "0.10", "2", "0", "無い"],
        ["い", "月", "x.md", "1", "", "", "", "0.10", "1 か月", "0", "無い"]])
    got = C.compute(p)
    assert [(d["name"], d["share"]) for d in got["done"]] == [("半分", 0.5), ("負け", None), ("ぜんぶ", 2.0)]
    assert got["done"][0]["cost"] == pytest.approx(0.04) and got["missing"] == ["前が無い"]
    assert [round(d["cost"], 5) for d in got["todo"]] == [0.049, 0.1225, 0.012]
    assert [d["need"] / d["cost"] for d in got["todo"]] == pytest.approx([3, 3, 3])              # 儲けの 3 分の 1 まで
    assert [d["full"] for d in got["todo"]] == [False, True, True]


def test_the_report_lines(tmp_path):
    p = made(tmp_path, [
        ["あ", "半分", "x.md", "1", "8", "4", "", "0.10", "5", "1", ""],
        ["あ", "式", "x.md", "1", "9", "8", "", "0.10", "5", "1", "計算した数: 前＝〔8%〕＋1。"],
        ["あ", "負け", "x.md", "1", "-1", "-3", "", "0.10", "5", "1", ""],
        ["あ", "ぜんぶ", "x.md", "1", "1", "-1", "", "0.10", "5", "1", ""],
        ["い", "借りた", "x.md", "1", "", "", "20", "0.10", "5", "0", ""],
        ["い", "二日", "x.md", "1", "", "", "", "0.10", "2", "0", "無い"]])
    text = C.PARTS[0].lines(C.compute(p))
    assert "| 半分 | 8.0% | 4.0% | 50% |" in text and "| 式＊ | 9.0% | 8.0% | 11% |" in text
    assert "| 負け | −1.0% | −3.0% | 前がマイナス |" in text and "| ぜんぶ | 1.0% | −1.0% | 前より大きい |" in text
    assert "| 借りた | 4.9% | 14.7% | 同じ形の記録から |" in text and "| 二日 | 12.2% | 36.8% | いつも満額で持つとしたとき |" in text
    assert any("3 個のうち 2 個" in t for t in text)                                              # 前がプラスのもののうち、3 分の 1 より大きいもの
    assert any("登録済みの決まりは変えない" in t for t in text)


def test_a_reference_figure_is_not_counted_as_a_test_and_two_equal_marks_stay_apart(tmp_path):
    p = made(tmp_path, [["あ", "X1 半分", "x.md", "1", "8", "4", "", "0.10", "5", "1", ""], ["あ", "X1 の参考", "x.md", "1", "1", "-1", "", "0.10", "5", "1", ""],
                        *([["あ", n, "x.md", "1", "", "2", "", "0.10", "5", "1", "無い"] for n in ("N1 夜", "N1 昼", "K2 逆")])])
    text = "\n".join(C.PARTS[0].lines(C.compute(p)))
    assert "1 個のうち 1 個" in text and "N1 夜・N1 昼・K2）" in text


def test_the_real_file_goes_through():
    p, = C.PARTS
    assert (p.number, p.title, p.item) == ("6", "値段を見る前のコスト", "AX-2") and p.compute is C.compute
    got = C.compute()
    todo = {d["name"].split()[0]: d for d in got["todo"]}
    assert todo["S-M2"]["cost"] == pytest.approx(0.0343) and todo["J14"]["cost"] == pytest.approx(0.012) and todo["P1"]["cost"] == pytest.approx(0.1225)
    assert todo["S-J7"]["cost"] == pytest.approx(0.108, abs=1e-4) and todo["S-E1"]["cost"] == pytest.approx(0.022, abs=1e-4)
    share = {d["name"]: d["share"] for d in got["done"]}
    assert share["M2 5 日持つ（機械学習）"] == pytest.approx(0.5) and share["本文の T1 調子の点数 5 日"] == pytest.approx(4.7 / 8.2)
    assert len(got["done"]) + len(got["missing"]) + len(got["todo"]) == len(ROWS) and p.lines(got)


def test_the_report_says_which_formula_and_which_tests():
    text = "\n".join(C.PARTS[0].lines(C.compute()))
    assert "この式を使うのは、表 2 だけ" in text and "× 12）" in text                                # J14 は月ごと
    assert "季節の癖" in text and "見ていない" in text and "見た中の、ほかの 22 個は" in text            # 抜けているものがあると言う
    assert "コストの割合が小さいことは、良い方法という意味ではない" in text and "33.0%" in text          # J7 は、大当たり頼み
    assert "18 個（J7 の参考は数えない）のうち 13 個" in text and "（E2 は、丸め方で変わるほど、境目に近い）" in text
    assert "お金を全部、休みなく使い" in text                                                       # 「満額」の意味


def test_only_a_share_that_rounding_can_carry_over_the_line_is_called_close():
    """数字は 0.1 ポイントに丸めてある。4.3 → 2.8 は 32.9〜36.8% で線をまたぐ。7.0 → 4.8 は 30.2〜32.6% で、またがない。"""
    def row(before, after, derived=False):
        return {"before": before, "after": after, "derived": derived}
    assert C.close(row(0.043, 0.028)) and not C.close(row(0.070, 0.048)) and not C.close(row(0.112, 0.068))
    assert not C.close(row(0.043, 0.028, derived=True))                                           # 足し算で出した数は、コストのほうに丸めが無い


def test_the_judged_figures_quoted_for_j7_and_a1_stand_in_their_documents():
    assert "| 33.0% |" in (ROOT / "docs/earnings_premium.md").read_text(encoding="utf-8")
    assert "−5.8% |" in next(x for x in (ROOT / "docs/agents.md").read_text(encoding="utf-8").splitlines() if x.startswith("| A1 | IR 評価 AI は当たる（"))


def test_m2_and_the_risk_text_test_cite_the_very_lines_with_their_numbers():
    def cited(name):
        return "\n".join((ROOT / BY[name]["文書"]).read_text(encoding="utf-8").splitlines()[int(n) - 1] for n in BY[name]["行"].split("・"))
    assert "+3.7%" in cited("M2 5 日持つ（機械学習）") and "+7.4%" in cited("M2 5 日持つ（機械学習）") and "6〜8%" in cited("文章 案 2 変えていない会社")
