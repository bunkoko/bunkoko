"""自社株買いの「残り」J14（cfdbot/agents/buyback.py・./cfd agents buyback。docs/buyback.md。事前登録の案 2026-12-01）。

決議と、毎月の取得状況の開示の本文から「会社がこれから買う残りの金額」を数え、残りがふだんの売買に対して大きい会社の上位 20% を、月に 1 回入れ替えて持つ。
"""

from argparse import Namespace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from cfdbot.agents import buyback as B
from cfdbot.agents import collector as C
from tests.test_text_history import load_script

DECIDE = "自己株式取得に係る事項の決定に関するお知らせ"
STATUS = "自己株式の取得状況に関するお知らせ"
FINISH = "自己株式の取得状況及び取得終了に関するお知らせ"

RESOLUTION = """各 位
自己株式取得に係る事項の決定に関するお知らせ
（会社法第165条第2項の規定による定款の定めに基づく自己株式の取得）
当社は、2024年5月10日開催の取締役会において、自己株式取得に係る事項について決議いたしましたので、お知らせいたします。
１．自己株式の取得を行う理由
株主還元の充実及び資本効率の向上を図るため。
２．取得に係る事項の内容
（１）取得対象株式の種類　　当社普通株式
（２）取得し得る株式の総数　１，０００，０００株（上限）
　　（発行済株式総数（自己株式を除く）に対する割合 1.23％）
（３）株式の取得価額の総額　３，０００，０００，０００円（上限）
（４）取得期間　　　　　　　２０２４年５月１３日～２０２４年１０月３１日
（５）取得方法　　　　　　　東京証券取引所における市場買付
"""

MONTHLY = """自己株式の取得状況に関するお知らせ
当社は、2024年5月10日開催の取締役会決議に基づく自己株式の取得について、下記のとおり実施いたしましたので、お知らせいたします。
記
１．取得対象株式の種類　当社普通株式
２．取得した株式の総数　123,400株
３．株式の取得価額の総額　345,678,900円
４．取得期間　2024年6月1日～2024年6月30日（約定ベース）
５．取得方法　東京証券取引所における市場買付
（ご参考）
１．2024年5月10日開催の取締役会における決議内容
（１）取得対象株式の種類　当社普通株式
（２）取得し得る株式の総数　1,000,000株（上限）
（３）株式の取得価額の総額　3,000,000,000円（上限）
（４）取得期間　2024年5月13日～2024年10月31日
２．上記取締役会決議に基づき取得した自己株式の累計（2024年6月30日現在）
（１）取得した株式の総数　234,500株
（２）株式の取得価額の総額　678,901,200円
"""


def test_amounts_are_read_in_every_usual_way_of_writing():
    assert B.yen("3,000,000,000円") == 3e9 and B.yen("30億円") == 3e9 and B.yen("3,000百万円") == 3e9 and B.yen("３０億５，０００万円") == 3.05e9
    assert B.yen("1.5億円") == 1.5e8 and B.yen("500,000千円") == 5e8 and B.yen("1兆2,000億円") == 1.2e12 and B.yen("円") is None
    assert B.shares("1,000,000株") == 1e6 and B.shares("100万株") == 1e6 and B.shares("２５０千株") == 2.5e5 and B.shares("株") is None


def test_a_resolution_gives_the_caps_and_the_end_of_the_period():
    f = B.read(DECIDE, RESOLUTION)
    assert f.cap_yen == 3e9 and f.cap_shares == 1e6 and f.end == date(2024, 10, 31)
    assert f.got_yen is None and f.cum_yen is None and not f.finished and not f.amended


def test_a_monthly_notice_gives_the_month_the_caps_and_the_running_total():
    f = B.read(STATUS, MONTHLY)
    assert f.got_yen == 345_678_900 and f.got_shares == 123_400                    # その月の分
    assert f.cap_yen == 3e9 and f.cap_shares == 1e6 and f.end == date(2024, 10, 31)   # 決議の内容（枠）。月の期間ではなく、決議の期間の終わり
    assert f.cum_yen == 678_901_200 and f.cum_shares == 234_500 and not f.finished   # 決議の日からの累計


@pytest.mark.parametrize(("text", "want"), [
    ("株式の取得価額の総額（上限）５０億円 取得期間 令和6年5月13日から令和7年3月31日まで", (5e9, None, date(2025, 3, 31))),
    ("取得する株式の総数 250万株（上限） 取得価額の総額 10,000百万円（上限） 取得期間 2025年2月3日～7月31日", (1e10, 2.5e6, date(2025, 7, 31))),
    ("取得し得る株式の総数:400,000株(上限)\n株式の取得価額の総額:1,200,000千円(上限)\n取得期間:2023/11/1〜2024/3/29", (1.2e9, 4e5, date(2024, 3, 29))),
    ("取得期間 2024年11月15日～2025年1月31日 取得価額の総額 2億円を上限とする", (2e8, None, date(2025, 1, 31))),
    ("取得期間 平成31年2月1日～令和元年7月31日 株式の取得価額の総額 70億円（上限）", (7e9, None, date(2019, 7, 31))),
])
def test_other_ways_of_writing_a_resolution(text, want):
    f = B.read(DECIDE, text)
    assert (f.cap_yen, f.cap_shares, f.end) == want


def test_the_end_of_a_programme_and_a_change_of_its_size_are_noticed():
    done = B.read(FINISH, MONTHLY + "３．上記取得をもちまして、2024年5月10日開催の取締役会決議に基づく自己株式の取得を終了いたしました。")
    assert done.finished and done.cum_yen == 678_901_200
    more = B.read("自己株式取得に係る事項の一部変更に関するお知らせ",
                  "変更前 株式の取得価額の総額 30億円（上限） 取得期間 2024年5月13日～2024年10月31日 変更後 株式の取得価額の総額 50億円（上限） 取得期間 2024年5月13日～2025年1月31日")
    assert more.amended and more.cap_yen == 5e9 and more.end == date(2025, 1, 31)   # 変更の後の枠
    assert B.read(STATUS, "本文が読めなかった").cap_yen is None and B.read(STATUS, None).cum_yen is None


def notice(got, cum, cap=3e9, end="2024年10月31日", own="2024年6月1日～2024年6月30日", since="2024年5月13日"):
    return (f"取得した株式の総数 {int(got / 2500):,}株 株式の取得価額の総額 {int(got):,}円 取得期間 {own} （ご参考）決議内容 株式の取得価額の総額 {int(cap):,}円（上限） "
            f"取得期間 {since}～{end} 累計 取得した株式の総数 {int(cum / 2500):,}株 株式の取得価額の総額 {int(cum):,}円")


def test_what_is_left_follows_the_notices_in_order():
    docs = [B.read(DECIDE, RESOLUTION), B.read(STATUS, notice(4e8, 4e8)), B.read(STATUS, notice(6e8, 1e9))]
    assert B.replay(docs[:1]).left_yen == 3e9 and B.replay(docs[:1]).end == date(2024, 10, 31)       # 決議だけ: まだ何も買っていない
    assert B.replay(docs[:2]).left_yen == 2.6e9 and B.replay(docs).left_yen == 2e9                   # 累計が出るたびに、残りが減る
    no_total = B.read(STATUS, "取得した株式の総数 100,000株 株式の取得価額の総額 300,000,000円 取得期間 2024年7月1日～2024年7月31日")
    assert B.replay([*docs, no_total]).left_yen == 1.7e9                                              # 累計の無い開示は、その月の分を足す
    assert B.replay([*docs, B.read(FINISH, notice(1e8, 1.1e9) + " 自己株式の取得を終了いたしました")]) is None   # 終わりの開示の後は、途中ではない
    again = B.read(DECIDE, RESOLUTION.replace("３，０００，０００，０００円", "５，０００，０００，０００円").replace("２０２４年１０月３１日", "２０２５年４月３０日"))
    assert B.replay([*docs, again]).left_yen == 5e9 and B.replay([*docs, again]).end == date(2025, 4, 30)   # 新しい決議（期間が別）で、数え直す
    orphan = B.replay([B.read(STATUS, notice(4e8, 1.2e9))])
    assert orphan.left_yen == 1.8e9 and orphan.end == date(2024, 10, 31)                              # 決議の開示が無くても、取得状況に書いてある枠から分かる
    shares_only = B.replay([B.read(DECIDE, "取得し得る株式の総数 1,000,000株（上限） 取得期間 2024年5月13日～2024年10月31日")])
    assert shares_only.left_yen is None and shares_only.left_shares == 1e6                            # 金額の枠が無ければ、株数で


TOSTNET = "自己株式立会外買付取引（ToSTNeT-3）による自己株式の買付けに関するお知らせ"
BOTH = "自己株式の取得状況及び取得終了並びに自己株式取得に係る事項の決定に関するお知らせ"
NEXT = " 自己株式取得に係る事項の決定 取得し得る株式の総数 2,000,000株（上限） 株式の取得価額の総額 5,000,000,000円（上限） 取得期間 2024年11月1日～2025年3月31日"


def test_a_notice_that_repeats_the_same_frame_does_not_start_the_count_again():
    docs = [B.read(DECIDE, RESOLUTION), B.read(STATUS, notice(4e8, 4e8)), B.read(STATUS, notice(6e8, 1e9))]
    plan = B.read(TOSTNET, "明日の朝、立会外買付取引で買付けます。取得する株式の総数 200,000株 （ご参考）決議内容 取得し得る株式の総数 1,000,000株（上限） "
                           "株式の取得価額の総額 3,000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日")
    assert plan.cap_yen == 3e9 and plan.cap_shares == 1e6 and not plan.has_got
    assert B.replay([*docs, plan]).left_yen == 2e9                                                    # 同じ枠をもう一度書いた開示では、累計を数え直さない
    part = B.read(TOSTNET, "明日の朝、立会外買付取引で買付けます。取得する株式の総数 200,000株（上限）")
    kept = B.replay([*docs, part])
    assert kept.left_yen == 2e9 and kept.cap_shares == 1e6 and kept.end == date(2024, 10, 31)         # 期間の書いていない開示は、枠を書き換えない
    result = B.read("自己株式立会外買付取引（ToSTNeT-3）による自己株式の取得結果に関するお知らせ",
                    "取得した株式の総数 200,000株 取得価額の総額 500,000,000円 取得日 2024年7月10日")
    assert B.replay([*docs, plan, result]).left_yen == 1.5e9                                          # その結果は、買った分を足す


def test_an_end_and_a_new_decision_in_one_notice_start_the_new_programme():
    docs = [B.read(DECIDE, RESOLUTION), B.read(STATUS, notice(4e8, 4e8))]
    both = B.read(BOTH, notice(6e8, 1e9) + " 上記の取得をもちまして、自己株式の取得を終了いたしました。" + NEXT)
    after = B.replay([*docs, both])
    assert both.finished and both.decided and after.cap_yen == 5e9 and after.cum_yen == 0 and after.end == date(2025, 3, 31)   # 次の枠を、0 から数える
    cancel = B.read("自己株式の取得結果及び取得終了並びに自己株式の消却に係る事項の決定に関するお知らせ", notice(6e8, 1e9) + " 自己株式の取得を終了いたしました。")
    assert B.replay([*docs, cancel]) is None                                                          # 終わりと、消却の決定: 次の枠は無い
    quiet = B.read("自己株式の取得結果及び自己株式取得に係る事項の決定に関するお知らせ", notice(6e8, 1e9) + NEXT)
    after = B.replay([*docs, quiet])
    assert not quiet.finished and after.cap_yen == 5e9 and after.cum_yen == 0                         # 「終了」と書いていなくても、決定の開示で期間が別なら、次の枠
    longer = B.read("自己株式取得に係る事項の一部変更に関するお知らせ", "変更後 株式の取得価額の総額 50億円（上限） 取得期間 2024年5月13日～2025年1月31日")
    after = B.replay([*docs, longer])
    assert after.cap_yen == 5e9 and after.cum_yen == 4e8 and after.end == date(2025, 1, 31)           # 枠の変更は、累計をそのままに


def test_the_period_of_one_month_never_shortens_the_programme():
    docs = [B.read(DECIDE, RESOLUTION)]
    odd = B.read(STATUS, "取得した株式の総数 100,000株 株式の取得価額の総額 300,000,000円 取得期間 2024年6月1日～2024年6月30日 "
                         "（ご参考）決議内容 株式の取得価額の総額 3,000,000,000円（上限） 取得する期間は本年10月末まで")
    assert odd.end == date(2024, 6, 30) and odd.cap_yen == 3e9                                        # 決議の期間を読めず、その月の期間だけ読めた
    after = B.replay([*docs, odd])
    assert after.end == date(2024, 10, 31) and after.left_yen == 2.7e9                                # 枠の終わりは、早めない


@pytest.mark.parametrize(("text", "want"), [
    ("取得しうる株式の総数 300,000株（上限） 取得金額の総額 9億円（上限） 取得する期間 2025年6月2日から2025年12月30日まで", (9e8, 3e5, date(2025, 12, 30))),
    ("買付予定数 1,200,000株 買付価額の総額 40億円（上限） 買付期間 2025年8月1日～2026年1月30日", (4e9, 1.2e6, date(2026, 1, 30))),
    ("取得する株式の数 50万株を上限とする 取得価額の総額 金15億円（上限） 取得の期間 2025年5月12日～2026年3月31日", (1.5e9, 5e5, date(2026, 3, 31))),
])
def test_more_ways_of_naming_the_same_things(text, want):
    f = B.read(DECIDE, text)
    assert (f.cap_yen, f.cap_shares, f.end) == want


FIRMS = 60


def world(seed=1, lift=0.0, end="2026-06-30", months=6):
    """作り物の 10 年: 60 社が、ときどき自社株買いを決める（枠は 5〜60 億円・期間は 6 か月）。毎月の初めに、前の月の取得状況を出す。

    lift があれば、「残り ÷ 残りの日数 ÷ 売買代金」の大きい会社ほど、買い付けの間、毎日少し上がる。
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2016-10-03", end)
    tickers = [f"{1301 + k}.T" for k in range(FIRMS)]
    ret = rng.normal(0, 0.012, (len(idx), FIRMS))
    turnover = np.exp(rng.normal(np.log(1e9), 0.8, FIRMS))                          # 1 日の売買代金（円）。会社ごとに違う
    month_start = [int(i) for i in np.flatnonzero(pd.Series(idx.month).diff().fillna(1).to_numpy() != 0)]
    rows, texts = [], {}
    for j in range(FIRMS):
        m = int(rng.integers(0, 8))
        while m < len(month_start) - 1:
            start = month_start[m] + int(rng.integers(1, 8))
            if start + 2 >= len(idx):
                break
            stop = m + months                                                       # 取得期間の終わりは、6 か月後の月の、前の営業日
            last = month_start[stop] - 1 if stop < len(month_start) else len(idx) - 1
            until = idx[last] if stop < len(month_start) else idx[-1] + pd.offsets.BDay(21 * (stop - len(month_start) + 1))
            cap = float(rng.integers(5, 61)) * 1e8
            pace = rng.uniform(0.4, 1.0)                                            # 枠のうち、実際に買う割合
            doc = f"r{j:02d}{m:03d}"
            rows.append((doc, f"{idx[start]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", DECIDE, "", ""))
            texts[doc] = (f"取得し得る株式の総数 {int(cap / 2500):,}株（上限） 株式の取得価額の総額 {int(cap):,}円（上限） "
                          f"取得期間 {idx[start + 1]:%Y年%-m月%-d日}～{until:%Y年%-m月%-d日} 取得方法 東京証券取引所における市場買付")
            cum = 0.0
            for k in range(1, months + 1):                                          # 毎月の初めに、前の月までの取得状況
                if m + k >= len(month_start) or month_start[m + k] + 1 >= len(idx):
                    break
                when = month_start[m + k] + 1
                got = cap * pace / months
                cum += got
                doc = f"s{j:02d}{m:03d}{k}"
                final = k == months
                rows.append((doc, f"{idx[when]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", FINISH if final else STATUS, "", ""))
                own = f"{idx[month_start[m + k - 1]]:%Y年%-m月%-d日}～{idx[month_start[m + k] - 1]:%Y年%-m月%-d日}"       # その開示が知らせる月
                texts[doc] = notice(got, cum, cap=cap, end=f"{until:%Y年%-m月%-d日}", own=own, since=f"{idx[start + 1]:%Y年%-m月%-d日}") + (" 自己株式の取得を終了いたしました" if final else "")
            if lift:                                                                # 買い付けの間、残りの大きい会社ほど上がる
                per_day = cap * pace / (21 * months) / turnover[j]
                ret[start + 2:last + 1, j] += lift * min(per_day / 0.015, 3.0)
            m += months + int(rng.integers(1, 10))
    close = pd.DataFrame(1000 * np.cumprod(1 + ret, axis=0), index=idx, columns=tickers)
    volume = pd.DataFrame(turnover[None, :] / close.to_numpy() * np.exp(rng.normal(0, 0.3, ret.shape)), index=idx, columns=tickers)
    disc = pd.DataFrame(rows, columns=C.COLUMNS).sort_values(["time", "id"]).reset_index(drop=True)
    return disc, texts, close, volume


def run(**kw):
    disc, texts, close, volume = world(**kw)
    return B.study(disc, texts.get, close, close, volume, placebo=40, flips=300, log=lambda s: None)


def test_heavier_buying_that_lifts_the_price_is_found():
    got = run(seed=1, lift=0.0012)
    j = got["J14"]
    assert j["verdict"] == "使えそう" and j["mean"] > 0 and j["t"] > 3 and j["placebo"] >= 95
    assert f"{j['start']:%Y-%m}" == "2017-01" and j["n"] >= 60


def test_nothing_is_found_when_nothing_is_planted():
    got = run(seed=2)
    assert got["J14"]["verdict"] != "使えそう" and got["chance"]["real"] == 0


def test_the_choice_uses_no_notice_and_no_price_from_after_the_decision():
    """先の情報を使わない: 月の最後の営業日の 13:00 より後の開示と、その日からの値動き・売買代金を入れ替えても、その月までの選び方は変わらない。"""
    disc, texts, close, volume = world(seed=3)
    days = B.month_ends(close.index)
    m = len(days) // 2
    k = int(days[m])                                                                # ある月の最後の営業日
    limit = close.index[k] + pd.Timedelta(hours=13)
    extra = []                                                                      # その日の引けの後に、10 社が大きな買い付けを決める
    for j in range(10):
        extra.append((f"x{j}", f"{close.index[k]:%Y-%m-%d} 15:30:00", close.columns[j], f"会社{j}", DECIDE, "", ""))
        texts[f"x{j}"] = f"株式の取得価額の総額 900億円（上限） 取得期間 {close.index[k + 1]:%Y年%-m月%-d日}～{close.index[k + 120]:%Y年%-m月%-d日}"
    disc = pd.concat([disc, pd.DataFrame(extra, columns=C.COLUMNS)], ignore_index=True)
    a = B.prepare(disc, texts.get, close, close, volume)
    assert list(a.days) == list(days)
    after = set(disc.loc[pd.to_datetime(disc["time"]) > limit, "id"])
    swapped = {d: (notice(9e8, 2.9e9) if d in after else t) for d, t in texts.items()}
    other, vol2 = close.copy(), volume.copy()
    other.iloc[k:] = other.iloc[k:].to_numpy() * np.linspace(1.05, 2.0, len(other) - k)[:, None]
    vol2.iloc[k:] = vol2.iloc[k:].to_numpy() * 7.0
    b = B.prepare(disc, swapped.get, other, other, vol2)
    assert len(after) > 10 and np.array_equal(a.chosen[:m + 1], b.chosen[:m + 1]) and np.array_equal(a.pool[:m + 1], b.pool[:m + 1])
    assert np.array_equal(a.score[:m + 1], b.score[:m + 1], equal_nan=True) and not np.array_equal(a.score[m + 1:], b.score[m + 1:], equal_nan=True)


def test_a_programme_about_to_end_is_not_counted():
    idx = pd.bdate_range("2024-01-01", periods=140)
    tickers = [f"{1301 + k}.T" for k in range(6)]
    close = pd.DataFrame(1000.0, index=idx, columns=tickers)
    volume = pd.DataFrame(1e5, index=idx, columns=tickers)                          # 1 日の売買代金は 1 億円
    days = B.month_ends(idx)
    p = int(days[3])                                                                # 4 回目の入れ替えの日
    rows, texts = [], {}
    for j, ahead in enumerate((B.MIN_LEFT - 1, B.MIN_LEFT, 40)):                    # 取得期間の残りが 19・20・40 営業日
        rows.append((f"r{j}", f"{idx[p - 30]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", DECIDE, "", ""))
        texts[f"r{j}"] = f"株式の取得価額の総額 20億円（上限） 取得期間 {idx[p - 29]:%Y年%-m月%-d日}～{idx[p + ahead]:%Y年%-m月%-d日}"
    got = B.prepare(pd.DataFrame(rows, columns=C.COLUMNS), texts.get, close, close, volume)
    assert np.isnan(got.score[3, 0]) and got.days_left[3, 0] == -1                  # 残りが 20 営業日に満たない会社は、途中とみなさない
    assert got.days_left[3, 1] == B.MIN_LEFT and got.days_left[3, 2] == 40
    assert got.score[3, 1] == pytest.approx(2e9 / B.MIN_LEFT / 1e8) and got.score[3, 2] == pytest.approx(2e9 / 40 / 1e8)   # 残り ÷ 残りの日数 ÷ 売買代金
    beyond = B.days_ahead(idx, len(idx) - 1, (idx[-1] + pd.offsets.BDay(15)).date())
    assert beyond == 15                                                             # 値段の表より先の日は、暦の平日で数える


def test_the_book_changes_at_the_close_of_the_month_end():
    """月の最後の営業日 P の引けで入れ替える: P の日の値動きは、新しい顔ぶれの成績に入らない。入るのは P+1 の日から。"""
    w = B.weights(np.array([3, 8]), np.array([[True, False, True], [False, True, False]]), rows=12)
    assert not w[:3].any() and np.allclose(w[3:8], [0.5, 0, 0.5]) and np.allclose(w[8:], [0, 1, 0])
    idx = pd.bdate_range("2024-01-01", periods=140)
    tickers = [f"{1301 + k}.T" for k in range(6)]
    p = int(B.month_ends(idx)[3])
    close = pd.DataFrame(1000.0, index=idx, columns=tickers)
    close.iloc[p:, 0] *= 1.2                                                        # P の日に、別の会社が 20% 上がる
    close.iloc[p + 1:, 1] *= 1.1                                                    # P+1 の日に、選ばれる会社が 10% 上がる
    volume = pd.DataFrame(1e5, index=idx, columns=tickers)
    rows, texts = [], {}
    for j in range(6):                                                              # 6 社とも買い付けの途中。枠がいちばん大きいのは 2 番目の会社
        rows.append((f"r{j}", f"{idx[p - 10]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", DECIDE, "", ""))
        texts[f"r{j}"] = f"株式の取得価額の総額 {90 if j == 1 else 10 + j}億円（上限） 取得期間 {idx[p - 9]:%Y年%-m月%-d日}～{idx[p + 40]:%Y年%-m月%-d日}"
    prep = B.prepare(pd.DataFrame(rows, columns=C.COLUMNS), texts.get, close, close, volume)
    assert list(np.flatnonzero(prep.chosen[3])) == [1] and not prep.chosen[:3].any()
    gross = B._pnl(prep, prep.chosen, 0.0)["gross"].to_numpy()
    assert gross[p] == pytest.approx(0.0) and gross[p + 1] == pytest.approx(0.10 - 0.10 / 6)


def test_a_share_count_is_valued_at_the_price_of_that_day():
    """金額の枠を読めず、株数だけ読めた会社: 残りの株数 × その日の実際の値段。Yahoo の終値は、後の株式分割の分だけ小さくしてあるので、戻して使う。"""
    idx = pd.bdate_range("2024-01-01", periods=140)
    tickers = [f"{1301 + k}.T" for k in range(6)]
    close = pd.DataFrame(1000.0, index=idx, columns=tickers)
    volume = pd.DataFrame(1e5, index=idx, columns=tickers)                          # 1 日の売買代金は 1 億円
    p = int(B.month_ends(idx)[3])
    rows, texts = [], {}
    for j in range(2):
        rows.append((f"r{j}", f"{idx[p - 30]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", DECIDE, "", ""))
        texts[f"r{j}"] = f"取得し得る株式の総数 1,000,000株（上限） 取得期間 {idx[p - 29]:%Y年%-m月%-d日}～{idx[p + 40]:%Y年%-m月%-d日}"
    disc = pd.DataFrame(rows, columns=C.COLUMNS)
    splits = pd.DataFrame({"date": [idx[p + 5], idx[p - 60]], "ticker": [tickers[1], tickers[0]], "ratio": [2.0, 3.0]})
    got = B.prepare(disc, texts.get, close, close, volume, splits)
    assert got.score[3, 0] == pytest.approx(1e9 / 40 / 1e8)                         # 判断より前の分割は、もう値段に入っている
    assert got.score[3, 1] == pytest.approx(2e9 / 40 / 1e8)                         # 判断より後に 1 株 → 2 株: その日の実際の値段は 2 倍
    assert B.prepare(disc, texts.get, close, close, volume).score[3, 1] == pytest.approx(1e9 / 40 / 1e8)   # 分割の表が無ければ、そのまま


def test_check_warns_when_the_figures_do_not_add_up():
    disc, texts, close, volume = world(seed=5)
    status = set(disc.loc[disc["title"] == STATUS, "id"])
    wrong = {d: (notice(4e8, 9e9, cap=3e9) if d in status else t) for d, t in texts.items()}      # 累計 90 億円が、枠 30 億円より大きい
    lines, warns = B.check(disc, wrong.get, close, close, volume)
    assert any("つじつま" in w for w in warns) and any("つじつま" in line for line in lines)
    lines, warns = B.check(disc, texts.get, close, close, volume / 1000)                          # 売買代金が 1,000 分の 1: 点数が 1 を大きく超える
    assert any("ふだんの売買より多く" in w for w in warns) and "%" not in "\n".join(lines)
    _, warns = B.check(disc, texts.get, close, close, volume)
    assert warns == []


def test_examples_show_where_the_reading_failed():
    disc, texts, close, volume = world(seed=5)
    first = disc.loc[disc["title"] == DECIDE, "id"].iloc[0]
    texts[first] = "自己株式を買います。" + "あ" * 300 + "取得価額の総額は三十億円まで、期間は来年の春までです。"
    shown = B.examples(B.prepare(disc, texts.get, close, close, volume))
    assert len(shown) == 1 and first in shown[0] and DECIDE in shown[0] and "三十億円" in shown[0] and len(shown[0]) < 300   # 読めなかった所の近くだけ
    assert B.examples(B.prepare(*world(seed=5)[:1], world(seed=5)[1].get, close, close, volume)) == []


def test_check_tells_counts_only():
    disc, texts, close, volume = world(seed=5)
    lines, warns = B.check(disc, texts.get, close, close, volume)
    said = "\n".join(lines)
    assert "J14" in said and "か月" in said and "読めた" in said and warns == []
    assert "%" not in said and "t 値" not in said and "使えそう" not in said             # 成績・判定は出さない
    broken = {d: "本文が読めなかった" for d in texts}
    _, warns = B.check(disc, broken.get, close, close, volume)
    assert any("読めた" in w for w in warns)                                         # 数字を読めない開示ばかりなら、知らせる
    _, warns = B.check(disc, texts.get, close, close, volume.iloc[:1500])
    assert any("売買代金" in w for w in warns)                                       # 出来高の表が古いときも


def test_report_shows_the_verdict_the_chance_count_and_the_references():
    text = B.report(run(seed=1, lift=0.0012))
    for word in ("J14", "1 回目として", "偶然より良い割合", "偶然でもいくつ通るか", "参考", "通し番号", "生き残った会社", "お金は入れない", "読めた"):
        assert word in text, word


def tool_world(tmp_path, monkeypatch):
    disc, texts, close, volume = world(seed=6)
    root, data = tmp_path / "agents", tmp_path / "stocks"
    (root / "ir").mkdir(parents=True)
    (data / "jp_raw").mkdir(parents=True)
    disc.to_csv(root / "ir" / "disclosures.csv", index=False)
    for r in disc.itertuples(index=False):
        q = C.text_path(root / "ir", r)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(texts[r.id], encoding="utf-8")
    (data / "jp_raw" / "x.csv").write_text("date,close,volume,split\n", encoding="utf-8")
    m = load_script("agents_buyback")
    monkeypatch.setattr(m, "prices", lambda d: (close, close))
    monkeypatch.setattr(m, "raw_prices", lambda d, index, tickers: (close, volume, None))
    monkeypatch.setattr(B, "MARKER", tmp_path / "J14_DONE.json")
    monkeypatch.setattr(B, "RESULT", {})                                            # 結果を記録した後も、作り物の世界では空にして動かす
    monkeypatch.setattr(B, "PLACEBO", 20)
    monkeypatch.setattr(B, "FLIPS", 200)
    return m, Namespace(root=str(root), data=str(data), out=str(tmp_path / "out"), check=False, warnings_seen=False)


def test_tool_checks_first_and_runs_only_once(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))
    said = capsys.readouterr().out
    assert "点検" in said and "成績は出していない" in said and not B.MARKER.exists()
    out = m.cmd_buyback(args)
    said = capsys.readouterr().out
    assert out.name == "buyback.md" and "J14" in said and "判定" in said and B.MARKER.exists()
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "1 回だけ" in str(stop.value)
    monkeypatch.setattr(B, "MARKER", tmp_path / "none.json")
    monkeypatch.setattr(B, "RESULT", {"date": "2027-01-01"})
    with pytest.raises(SystemExit):
        m.cmd_buyback(args)                                                         # 別の機械でも、結果を書いた後は動かない


def test_tool_does_not_calculate_while_a_warning_stands(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "check", lambda *a, **k: (["点検の行"], ["⚠ 見てほしい所"]))
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "⚠ 見てほしい所" in str(stop.value) and "指令役" in str(stop.value) and not B.MARKER.exists()


def test_fetching_volumes_again_stops_at_the_check(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    asked = []
    monkeypatch.setattr(m, "refresh_raw", lambda data, index, tickers, log=print: asked.append(len(tickers)))
    monkeypatch.setattr(m, "keep_awake", lambda: None)
    assert m.cmd_buyback(Namespace(**{**vars(args), "fetch": True})) is None        # 取り直した回は、点検まで（計算しない）
    assert asked == [FIRMS] and "点検だけ" in capsys.readouterr().out and not B.MARKER.exists()


def test_tool_stops_when_the_volumes_are_old(tmp_path, monkeypatch):
    m, args = tool_world(tmp_path, monkeypatch)
    close, volume, _ = m.raw_prices(None, None, None)
    monkeypatch.setattr(m, "raw_prices", lambda d, index, tickers: (close, volume.iloc[:-40].reindex(close.index), None))
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "出来高の表が古い" in str(stop.value) and "--fetch" in str(stop.value) and not B.MARKER.exists()


def test_volumes_are_fetched_again_only_where_they_are_old(tmp_path, monkeypatch):
    m = load_script("agents_buyback_raw")
    idx = pd.bdate_range("2026-01-01", periods=60)
    tickers = ["1301.T", "1302.T", "1303.T"]
    own, other = tmp_path / m.RAW_OWN, tmp_path / "jp_raw"
    own.mkdir()
    other.mkdir()

    def write(path, until):
        days = idx[:idx.get_loc(until) + 1]
        pd.DataFrame({"date": days, "close": 1000.0, "volume": 1e5, "split": 0.0}).to_csv(path, index=False)

    write(own / "1301.T.csv", idx[-1])                                              # 新しい
    write(own / "1302.T.csv", idx[10])                                              # 古い
    write(other / "1301.T.csv", idx[10])                                            # 足した項目の検証の控え（さわらない）
    kept = (other / "1301.T.csv").read_text(encoding="utf-8")
    asked = []

    def fetch(names, out_dir, log=print):
        todo = [t for t in names if not (out_dir / f"{t}.csv").exists()]
        asked.append(todo)
        for t in todo:
            write(out_dir / f"{t}.csv", idx[-1])
        return len(todo), 0

    monkeypatch.setattr("cfdbot.agents.extra.fetch_raw", fetch)
    m.refresh_raw(tmp_path, idx, tickers, log=lambda s: None)
    assert asked == [["1302.T", "1303.T"]]                                          # 古いものと、無いものだけ取る
    assert (other / "1301.T.csv").read_text(encoding="utf-8") == kept
    rawclose, volume, splits = m.raw_prices(tmp_path, idx, tickers)                 # 取り直した控えのほうを読む
    assert volume.notna().all().all() and rawclose.shape == (60, 3) and len(splits) == 0
    (own / "1302.T.csv").unlink()
    (own / "1303.T.csv").unlink()
    with pytest.raises(SystemExit) as stop:
        m.raw_prices(tmp_path, idx, tickers)
    assert "途中" in str(stop.value)                                                 # 取得が途中なら、計算に進まない
    with pytest.raises(SystemExit) as stop:
        m.raw_prices(tmp_path / "none", idx, tickers)
    assert "--fetch" in str(stop.value)


def test_nothing_has_been_calculated_yet():
    assert B.RESULT == {}                                                           # 1 回計算して docs/buyback.md に書いたら、ここにも書く
