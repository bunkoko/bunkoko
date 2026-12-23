"""新しいお金で割合を戻す表（cfdbot/ax/newmoney.py）。docs/arxiv_calc.md 3.1。作ったデータだけ。

期待する数字は、手で出したものか、ここに別に書いた「1 本ずつの素直な計算」から。
"""

import json

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot import riskmore as M
from cfdbot.ax import newmoney as N


# --------------------------------------------------------------------------- 1 本の道の歩き方
def flat(months: int, **moves) -> np.ndarray:
    """動かない道 1 本。moves は m<月の番号>=変化率（m1 が 1 か月目）。"""
    p = np.zeros((1, months))
    for k, x in moves.items():
        p[0, int(k[1:]) - 1] = x
    return p


@pytest.mark.parametrize("usual", [1.0, 0.67, None])
def test_money_put_in_is_not_a_gain(usual):
    unit, balance, _ = N.walk(np.zeros((2, 24)), 0.7, 0.12, usual)
    assert unit == pytest.approx(np.ones((2, 24)))                                    # 株が動かなければ、運用だけの値は 1 のまま
    assert balance[0] == pytest.approx(1 + 0.01 * np.arange(1, 25))                   # 残高は、毎月 0.01（年 0.12 の 12 分の 1）ずつ増える


def test_steering_puts_each_months_money_on_the_short_side():
    unit, balance, share = N.walk(flat(2, m2=1.0), 0.7, 1.2, None)
    # 1 か月目: 株 0.67・預金 0.33 に 0.1 を足す。線は 0.7 × 1.1 = 0.77 なので、0.1 を全部、株へ（株 0.77・預金 0.33）
    # 2 か月目: 株が 2 倍で 1.54。1.87 ÷ 1.10 = 1.7 倍。0.7 × 1.97 = 1.379 をもう超えているので、0.1 は全部、預金へ（預金 0.43）
    assert unit[0] == pytest.approx([1.0, 1.7]) and balance[0] == pytest.approx([1.1, 1.97])
    assert share[0] == pytest.approx(1.54 / 1.97)


def test_steering_splits_the_money_when_the_line_is_within_reach():
    share = N.walk(flat(1), 0.67, 1.2, None)[2]                                       # 株 0.67・預金 0.33 に 0.1: 株へ 0.067・預金へ 0.033
    assert share[0] == pytest.approx(0.67)


def test_the_present_rule_looks_once_in_twelve_months():
    up = flat(36, m1=1.0)
    # 1 か月目に株が 2 倍（1.34）で線を超えるが、始めに見たときは 67% なので、12 か月目までの 1.2 は、全部、株へ
    assert N.walk(up[:, :12], 0.7, 1.2, 1.0)[2][0] == pytest.approx(2.54 / 2.87)
    # 12 か月目の終わりに見ると 88% → 13〜24 か月目の 1.2 は、全部、預金へ
    assert N.walk(up[:, :24], 0.7, 1.2, 1.0)[2][0] == pytest.approx(2.54 / 4.07)
    # 24 か月目の終わりに見ると 62% → 25〜36 か月目は、また、全部、株へ
    assert N.walk(up, 0.7, 1.2, 1.0)[2][0] == pytest.approx(3.74 / 5.27)


def test_the_look_sees_the_twelfth_month_but_not_the_thirteenth():
    """1 か月ずれると気づく形。12 か月目に大きく下げて線を割り、13 か月目に大きく上げて線を超える。"""
    p = flat(24, m12=-0.9, m13=9.0)
    # 11 か月目まで: 株 0.67 + 1.1 = 1.77（84%）。12 か月目: 0.177 + 0.1 = 0.277、預金 0.33 → 46% なので、13〜24 か月目は、株へ
    assert N.walk(p[:, :12], 0.7, 1.2, 1.0)[2][0] == pytest.approx(0.277 / 0.607)
    # 13 か月目: 2.77 + 0.1（90%）でも、次に見るのは 24 か月目の終わり。それまでの 1.2 は、全部、株へ
    assert N.walk(p, 0.7, 1.2, 1.0)[2][0] == pytest.approx(3.97 / 4.30)


def test_the_first_look_is_before_the_first_month():
    # 線 6 割: 始めの 67% がもう超えているので、1 年目の 0.12 は預金へ（0.67 ÷ 1.12 = 59.8%）→ 2 年目は株へ
    assert N.walk(flat(12), 0.6, 0.12, 1.0)[2][0] == pytest.approx(0.67 / 1.12)
    assert N.walk(flat(24), 0.6, 0.12, 1.0)[2][0] == pytest.approx(0.79 / 1.24)


def test_the_usual_way_may_be_only_a_part_and_the_line_itself_is_not_over():
    assert N.walk(flat(24), 0.7, 0.12, 0.67)[2][0] == pytest.approx(0.67)             # 67% ずつ入れれば、割合は動かない
    assert N.walk(flat(12), 0.67, 0.12, 1.0)[2][0] == pytest.approx(0.79 / 1.12)      # ちょうど線の上なら「超えていない」


def one_by_one(path, line: float, new: float, usual: float | None) -> tuple[float, float, float]:
    """1 本の道を、年ごと・月ごとに素直に計算する（道具とは別の書き方）。運用だけの下げ・残高の下げ・終わりの株の割合。"""
    stock, cash, unit, balance = 0.67, 0.33, [1.0], [1.0]
    for year in range(len(path) // 12):
        over = stock / (stock + cash) > line
        for r in path[12 * year:12 * year + 12]:
            gain = stock * r
            unit.append(unit[-1] * (1 + gain / (stock + cash)))
            stock += gain
            if usual is None:                                     # 細かく試して、足した後の割合が、線にいちばん近い分け方を選ぶ
                tries = np.linspace(0, new / 12, 4001)
                put = tries[np.argmin(np.abs((stock + tries) / (stock + cash + new / 12) - line))]
            else:
                put = 0.0 if over else usual * new / 12
            stock, cash = stock + put, cash + new / 12 - put
            balance.append(stock + cash)
    falls = [max(1 - x / max(v[:k + 1]) for k, x in enumerate(v)) for v in (unit, balance)]
    return falls[0], falls[1], stock / (stock + cash)


@pytest.mark.parametrize("usual", [1.0, 0.67, None])
@pytest.mark.parametrize("line, new", [(0.7, 0.02), (0.7, 0.20), (0.6, 0.05), (0.6, 0.10)])
def test_the_walk_agrees_with_a_plain_loop_over_single_paths(line, new, usual):
    paths = np.random.default_rng(5).normal(0.004, 0.06, (6, 120))
    unit, balance, share = N.walk(paths, line, new, usual)
    want = np.array([one_by_one(p, line, new, usual) for p in paths])
    assert M.deepest(unit) == pytest.approx(want[:, 0], abs=1e-4)
    assert M.deepest(balance) == pytest.approx(want[:, 1], abs=1e-4)
    assert share == pytest.approx(want[:, 2], abs=1e-4)


def test_without_new_money_every_form_is_the_one_that_never_goes_back():
    paths = np.random.default_rng(6).normal(0.004, 0.06, (20, 60))
    alone = M.share_paths(paths, 0.67, back=False)
    for usual in (1.0, None):
        unit, balance, _ = N.walk(paths, 0.7, 0.0, usual)
        assert unit == pytest.approx(alone) and balance == pytest.approx(alone)


# --------------------------------------------------------------------------- 先の伸びも分からないとする
def test_the_shift_is_the_growth_of_one_year():
    moved = N.drift(np.zeros((2, 24)), np.array([0.04, -0.04]))
    grown = np.cumprod(1 + moved, axis=1)
    assert grown[:, 11] == pytest.approx(np.exp([0.04, -0.04])) and grown[:, 23] == pytest.approx(np.exp([0.08, -0.08]))


def test_the_shift_multiplies_every_month():
    assert N.drift(np.array([[-0.2, 0.5]]), np.array([0.12]))[0] == pytest.approx([0.8 * np.exp(0.01) - 1, 1.5 * np.exp(0.01) - 1])


# --------------------------------------------------------------------------- 手元のファイルから
def write_yen(root, since="1971-01-01", until="2026-11-17", seed=1):
    """S&P500 とドル円の日ごとの値を、作り物で置く。月の中は同じ値なので、円で見た月の変化率は、手で分かる（戻り値）。"""
    rng = np.random.default_rng(seed)
    day = pd.bdate_range("1970-06-01", until)
    month = pd.period_range("1970-06", until[:7], freq="M")
    stock = pd.Series(np.cumprod(1 + rng.normal(0.004, 0.05, len(month))) * 100, index=month)
    rate = pd.Series(np.cumprod(1 + rng.normal(0.0, 0.02, len(month))) * 200, index=month)
    data = root / "data"
    for d in ("stocks", "wide/fred"):
        (data / d).mkdir(parents=True, exist_ok=True)
    per = day.to_period("M")
    pd.DataFrame({"^GSPC": stock[per].to_numpy()}, index=day).to_csv(data / "stocks" / "misc_close.csv")
    fx = day[day >= since]
    pd.DataFrame({"observation_date": fx.strftime("%Y-%m-%d"), "DEXJPUS": rate[fx.to_period("M")].to_numpy()}).to_csv(data / "wide/fred/DEXJPUS.csv", index=False)
    both = (stock * rate)[since[:7]:until[:7]].iloc[:-1]                              # 終わっていない月は使わない
    return data, (both / both.shift(1) - 1).dropna()


@pytest.fixture(scope="module")
def made_up(tmp_path_factory):
    data, r = write_yen(tmp_path_factory.mktemp("newmoney"))
    return data, r, N.compute(data, n=400)


def over_half(values) -> float:
    return float((M.deepest(values) >= 0.5).mean())


def test_the_material_is_the_month_seen_in_yen(made_up):
    data, r, got = made_up
    seen = N.yen_months(data)
    assert seen.to_numpy() == pytest.approx(r.to_numpy()) and str(seen.index[0].date()) == "1971-02-28"
    assert (got["start"], got["end"], got["paths"]) == ("1971-02", "2026-10", 400)


def test_back_to_the_line_every_year_is_the_table_of_the_risk_check(made_up, monkeypatch):
    """同じ材料・同じ種・同じ道なので、リスクの点検の 4 章の「全体が 5 割以上減る道」と、1 本も違わない。"""
    data, r, got = made_up
    for name, x in (("PATHS", 400), ("SOURCES", 20), ("SOURCE_PATHS", 20)):
        monkeypatch.setattr(M, name, x)
    main = M._ways_part(data)["main"]
    assert 0 < got["lines"]["60"]["yearly"]["unit"] < got["lines"]["70"]["yearly"]["unit"] < 1
    for name, share in (("70", 0.7), ("60", 0.6)):
        assert got["lines"][name]["yearly"]["unit"] == main[share]["over50"] == M.other_ways(r.to_numpy(), n=400)[share]["over50"]
        assert got["lines"][name]["yearly"]["mid"] == got["lines"][name]["yearly"]["high"] == share


def test_never_going_back_starts_from_the_share_of_today(made_up):
    _, r, got = made_up
    paths = M.block_paths(r.to_numpy(), 240, 36, 400, np.random.default_rng(20261222))
    assert got["never"]["unit"] == over_half(M.share_paths(paths, 0.67, back=False))
    stock = 0.67 * np.prod(1 + paths, axis=1)
    assert got["never"]["mid"] == pytest.approx(np.median(stock / (stock + 0.33)))
    assert got["never"]["high"] == pytest.approx(np.quantile(stock / (stock + 0.33), 0.95))


def test_each_cell_of_the_two_tables_is_its_own_walk(made_up):
    _, r, got = made_up
    paths = M.block_paths(r.to_numpy(), 240, 36, 400, np.random.default_rng(20261222))
    for line in (0.7, 0.6):
        for form, usual in (("all", 1.0), ("part", 0.67), ("steer", None)):
            for new in (0.02, 0.05, 0.10, 0.20):
                unit, balance, share = N.walk(paths, line, new, usual)
                cell = got["lines"][f"{line * 100:.0f}"][form][f"{new * 100:.0f}"]
                assert (cell["unit"], cell["balance"]) == (over_half(unit), over_half(balance))
                assert (cell["mid"], cell["high"]) == pytest.approx((np.median(share), np.quantile(share, 0.95)))


def test_the_size_of_the_shift_is_the_swing_over_the_root_of_the_years(made_up):
    _, r, got = made_up
    assert len(r) == 669 and got["years"] == pytest.approx(669 / 12)
    assert got["swing"] == pytest.approx(r.std() * 12 ** 0.5)
    assert got["sd"] == {"record": pytest.approx(got["swing"] / (669 / 12) ** 0.5), "paper": 0.04}


def test_every_form_gets_the_same_draw_of_the_shift(made_up):
    _, r, got = made_up
    paths = M.block_paths(r.to_numpy(), 240, 36, 400, np.random.default_rng(20261222))
    draw = A.rng("先の見込み").standard_normal(400)
    assert [(x["line"], x["form"]) for x in got["shifted"]] == [("70", "yearly"), ("70", "5"), ("70", "10"), ("60", "yearly"), ("60", "5"), ("60", "10"), ("", "never")]
    for x in got["shifted"]:
        line = {"70": 0.7, "60": 0.6, "": 0.67}[x["line"]]
        for key, sd in (("plain", 0.0), ("record", got["sd"]["record"]), ("paper", 0.04)):
            moved = (1 + paths) * np.exp(sd * draw[:, None] / 12) - 1
            if x["form"] in ("yearly", "never"):
                want = over_half(M.share_paths(moved, line, back=x["form"] == "yearly"))
            else:
                want = over_half(N.walk(moved, line, float(x["form"]) / 100, None)[0])
            assert x[key] == want, (x, key)


def test_the_column_without_a_shift_is_the_first_table(made_up):
    got = made_up[2]
    first = {("", "never"): got["never"]["unit"]}
    for name, t in got["lines"].items():
        first |= {(name, "yearly"): t["yearly"]["unit"], (name, "5"): t["steer"]["5"]["unit"], (name, "10"): t["steer"]["10"]["unit"]}
    assert {(x["line"], x["form"]): x["plain"] for x in got["shifted"]} == first


def test_the_registered_numbers():
    assert (N.LINES, N.NEW, N.START, N.PAPER, N.CLOSE) == ((0.7, 0.6), (0.02, 0.05, 0.10, 0.20), 0.67, 0.04, 2.0)
    assert (M.YEARS, M.MAIN, M.PATHS, M.SEED) == (20, 36, 10_000, 20261222) and N.compute.__defaults__ == (10_000,)


# --------------------------------------------------------------------------- データが無いとき
def test_a_missing_file_says_which_command_makes_it(tmp_path):
    data, _ = write_yen(tmp_path)
    (data / "wide/fred/DEXJPUS.csv").unlink()
    with pytest.raises(A.NotReady, match="./cfd wide --fetch"):
        N.compute(data, n=10)
    (data / "stocks/misc_close.csv").unlink()
    with pytest.raises(A.NotReady, match="./cfd"):
        N.compute(data, n=10)


def test_a_record_shorter_than_twenty_years_is_not_used(tmp_path):
    data, r = write_yen(tmp_path, since="2006-10-01")
    assert len(r) == 240 and len(N.yen_months(data)) == 240                           # ちょうど 20 年ぶんなら使う
    data, r = write_yen(tmp_path, since="2006-11-01")
    with pytest.raises(A.NotReady, match="239 か月"):
        N.yen_months(data)


# --------------------------------------------------------------------------- 報告の行
def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_under(text: list[str], title: str) -> tuple[list[str], list[list[str]]]:
    """title で始まる行の、次の表の見出しと、その下の行。"""
    k = next(k for k, x in enumerate(text) if x.startswith(title))
    k = next(n for n in range(k, len(text)) if text[n].startswith("|"))
    end = next(n for n in range(k, len(text)) if not text[n].startswith("|"))
    return cells(text[k]), [cells(x) for x in text[k + 2:end]]


def fake(**units) -> dict:
    """報告に出す数字だけを、手で置く。units は、線と形（L70_all など）ごとの、4 つの額の割合。"""
    def form(key: str) -> dict:
        return {new: {"unit": u, "balance": u / 2, "mid": 0.72, "high": 0.9} for new, u in zip(("2", "5", "10", "20"), units.get(key, (0.13,) * 4))}
    lines = {n: {"yearly": {"unit": 0.13, "mid": float(n) / 100, "high": float(n) / 100}, **{f: form(f"L{n}_{f}") for f in ("all", "part", "steer")}} for n in ("70", "60")}
    shifted = [{"line": n, "form": f, "plain": 0.13, "record": 0.145, "paper": 0.13} for n in ("70", "60") for f in ("yearly", "5", "10")]
    return {"start": "1971-02", "end": "2026-10", "paths": 10_000, "lines": lines, "never": {"unit": 0.21, "mid": 0.9, "high": 0.97}, "years": 55.75, "swing": 0.18,
            "sd": {"record": 0.0241, "paper": 0.04}, "shifted": [*shifted, {"line": "", "form": "never", "plain": 0.21, "record": 0.225, "paper": 0.21}]}


def test_the_first_table_puts_the_forms_side_by_side_and_marks_two_points():
    head, rows = table_under(N.lines(fake(L70_all=(0.16, 0.149, 0.13, 0.11))), "**表 1: ")
    assert head == ["線・入れるお金", "きっちり戻す", "今の決まり（全部）", "今の決まり（67%）", "毎月合わせる", "戻さない"]
    assert [r[0] for r in rows] == ["7 割・年 2%", "7 割・年 5%", "7 割・年 10%", "7 割・年 20%", "6 割・年 2%", "6 割・年 5%", "6 割・年 10%", "6 割・年 20%"]
    assert rows[0] == ["7 割・年 2%", "13.0%", "16.0% ↑（8.0%）", "13.0%（6.5%）", "13.0%（6.5%）", "21.0% ↑"]
    assert rows[1][2] == "14.9%（7.4%）" and rows[3][2] == "11.0% ↓（5.5%）"         # 1.9 ポイントには印が付かず、少ない側は ↓


def test_the_two_points_are_read_from_the_numbers_that_are_shown():
    rows = table_under(N.lines(fake(L70_all=(0.1504, 0.1496, 0.1494, 0.13), L60_steer=(0.1104, 0.1106, 0.13, 0.13))), "**表 1: ")[1]
    assert [r[2].split("（")[0] for r in rows[:3]] == ["15.0% ↑", "15.0% ↑", "14.9%"]                 # 「13.0% と 15.0%」と出しながら「2 より小さい」とは言わない
    assert [r[4].split("（")[0] for r in rows[4:6]] == ["11.0% ↓", "11.1%"]


def reading(text: list[str], start: str) -> str:
    return next(x for x in text if x.startswith(start))


def test_the_reading_says_there_is_no_difference_when_there_is_none():
    text = N.lines(fake())
    assert reading(text, "- **7 割の線**") == "- **7 割の線**: 「きっちり戻す」は 13.0%。年 2%・5%・10%・20% だと、どの形も、差とは読まない"


def test_the_reading_groups_the_amounts_that_say_the_same():
    same = (0.16, 0.13, 0.13, 0.13)
    text = N.lines(fake(L70_all=same, L70_part=same, L70_steer=same, L60_all=(0.16, 0.16, 0.13, 0.10), L60_part=(0.10, 0.13, 0.13, 0.10), L60_steer=(0.16, 0.13, 0.13, 0.10)))
    assert reading(text, "- **7 割の線**") == "- **7 割の線**: 「きっちり戻す」は 13.0%。年 2% だと、どの形も、2 ポイント以上多い。年 5%・10%・20% だと、どの形も、差とは読まない"
    assert reading(text, "- **6 割の線**") == ("- **6 割の線**: 「きっちり戻す」は 13.0%。年 2% だと、今の決まり（全部）・毎月合わせるは、2 ポイント以上多く、今の決まり（67%）は、2 ポイント以上少ない。"
                                            "年 5% だと、今の決まり（全部）は、2 ポイント以上多い（ほかは、差とは読まない）。年 10% だと、どの形も、差とは読まない。年 20% だと、どの形も、2 ポイント以上少ない")


def test_the_second_table_shows_the_share_of_stocks_after_twenty_years():
    got = fake()
    got["lines"]["60"]["part"]["5"].update(mid=0.681, high=0.874)
    head, rows = table_under(N.lines(got), "**表 2: ")
    assert head == ["線・入れるお金", "今の決まり（全部）", "今の決まり（67%）", "毎月合わせる", "戻さない"]
    assert rows[0] == ["7 割・年 2%", "72%（90%）", "72%（90%）", "72%（90%）", "90%（97%）"] and rows[5][2] == "68%（87%）" and len(rows) == 8


@pytest.mark.parametrize("low, high, words", [(0.74, 0.88, "74〜88%。どの形・どの額でも、線より上に残る"), (0.69, 0.88, "69〜88%。線より上に残る所がある"), (0.69, 0.714, "69〜71%。線の近くにいる"),
                                               (0.71, 0.712, "71%。線の近くにいる"), (0.6, 0.69, "60〜69%。線の近くか、線より下にいる")])
def test_the_second_reading_says_where_the_share_ends(low, high, words):
    got = fake()
    for form in ("all", "part", "steer"):
        for new, x in zip(("2", "5", "10", "20"), (high, (low + high) / 2, low, low)):
            got["lines"]["70"][form][new]["mid"] = x
    assert reading(N.lines(got), "- 7 割の線: まん中の道は") == f"- 7 割の線: まん中の道は、20 年後に株 {words}"


def test_the_third_table_and_its_reading():
    got = fake()
    text = N.lines(got)
    head, rows = table_under(text, "**表 3: ")
    assert head == ["線・形", "ずらさない", "2.4 ポイントほどずらす", "4 ポイントほどずらす"]
    assert [r[0] for r in rows] == ["7 割・きっちり戻す", "7 割・毎月合わせる 年 5%", "7 割・毎月合わせる 年 10%", "6 割・きっちり戻す", "6 割・毎月合わせる 年 5%", "6 割・毎月合わせる 年 10%", "戻さない"]
    assert rows[0][1:] == ["13.0%", "14.5%", "13.0%"]
    assert reading(text, "- 2.4 ポイントほど") == "- 2.4 ポイントほどずらすと、いちばん大きく変わった所で +1.5 ポイント（2 ポイントより小さいので、差とは読まない）"
    got["shifted"][3]["paper"], got["shifted"][6]["paper"] = 0.165, 0.19
    text = N.lines(got)
    assert table_under(text, "**表 3: ")[1][3][3] == "16.5% ↑" and table_under(text, "**表 3: ")[1][6][3] == "19.0% ↓"
    assert reading(text, "- 4 ポイントほど") == "- 4 ポイントほどずらすと、いちばん大きく変わった所で +3.5 ポイント。2 ポイント以上変わったのは、7 か所のうち 2 か所（↑↓ の所）で、ほかは差とは読まない"


def test_the_third_reading_when_every_place_moves_down():
    got = fake()
    for x in got["shifted"]:
        x["paper"] = x["plain"] - 0.03
    assert reading(N.lines(got), "- 4 ポイントほど") == "- 4 ポイントほどずらすと、いちばん大きく変わった所で −3.0 ポイント。7 か所とも、2 ポイント以上変わった"


def test_the_words_the_rule_asks_for_are_there(made_up):
    text = "\n".join(N.lines(made_up[2]))
    for must in ("見るのは、横の差だけ", "2 ポイントより小さい差は、差と読まない", "この表だけを理由に、線（7 割）を上げない", "線を下げると決めたときも、持っている株は売らない", "預金のほうに回すだけ",
                 "NISA の個別株・配当・税・費用は入っていない", "悪いほうに多めに出る", "これから起きる確率ではない", "「起きない」という意味ではない", "いちばん高い所から", "負けが小さくなったのではない", "1971-02〜2026-10",
                 "やり方が上手だからではなく", "ふつうに起きる測りまちがいの大きさ", "3 本に 1 本ほどは、これより大きく", "大きな下げは、記録に 3〜4 回しか無い", "1% 未満〜38% の幅", "先も同じとは限らない"):
        assert must in text, must


def test_the_words_are_plain_and_push_nothing(made_up):
    import re
    text = "\n".join(N.lines(made_up[2]))
    for never in ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "買い", "売り", "勧め", "nan", "None", "安全", "安心"):
        assert never not in text, never
    assert set(re.findall(r"[A-Za-z]{2,}", text)) <= {"NISA", "docs", "risk", "plan", "md"}


def test_the_lines_also_come_out_of_the_saved_numbers(made_up):
    got = made_up[2]
    assert N.lines(json.loads(json.dumps(got))) == N.lines(got)


def test_the_part_is_ready_for_the_script(made_up):
    part, = N.PARTS
    assert (part.number, part.item, part.compute, part.lines) == ("1", "AX-26・AX-28", N.compute, N.lines)
    assert "新しいお金" in part.title and "先の見込み" in part.title
