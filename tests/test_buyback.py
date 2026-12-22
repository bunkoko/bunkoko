"""自社株買いの「残り」J14（cfdbot/agents/buyback.py・./cfd agents buyback。docs/buyback.md。事前登録の案 2026-12-01）。

決議と、毎月の取得状況の開示の本文から「会社がこれから買う残りの金額」を数え、残りがふだんの売買に対して大きい会社の上位 20% を、月に 1 回入れ替えて持つ。
"""

import itertools
import json
import re
import unicodedata
from argparse import Namespace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot.agents import buyback as B
from cfdbot.agents import collector as C
from cfdbot.agents import preearn as P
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


def test_too_few_months_give_no_verdict_and_no_figures():
    got = run(seed=3, lift=0.0012, end="2020-06-30")                                 # 2017-01 からの 42 か月: 60 か月に届かない
    j = got["J14"]
    assert B.SHORT == j["verdict"] == "数が足りない（判定しない）"                    # 道具の中の別の定数に、名前を取られていない
    assert np.isnan(j["gross"]) and np.isnan(j["low"]) and all(np.isnan(v) for v in got["extras"].values())   # 判定しないときは、成績の数字を出さない
    assert got["chance"]["real"] == 0 and np.isnan(got["chance"]["mean"])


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
    assert shown[0].startswith("決議（枠も期間も読めない）: ")                          # どの種類の開示で、何が読めなかったか
    texts[first] = " \n　"
    shown = B.examples(B.prepare(disc, texts.get, close, close, volume))
    assert len(shown) == 1 and shown[0].endswith("（本文が空白だけ）")
    assert B.examples(B.prepare(*world(seed=5)[:1], world(seed=5)[1].get, close, close, volume)) == []


def old_notices(disc, every=3):
    """本文を取ってある前（2016-10 より前）の開示: 題名と時刻だけがあって、本文は無い（開示の一覧は 2009-10 から、本文は 2016-10 から）。"""
    rows = []
    for k, r in enumerate(disc.iloc[::every].itertuples(index=False)):
        when = pd.Timestamp("2009-10-05") + pd.offsets.BDay(k * 3 % 1700)
        rows.append((f"old{k:04d}", f"{when:%Y-%m-%d} 15:30:00", r.ticker, r.company, r.title, "", ""))
    return pd.DataFrame(rows, columns=C.COLUMNS)


def test_notices_from_before_the_texts_were_kept_are_not_counted_as_unread():
    """本文がもともと無い古い開示を「読めなかった」に数えない（2026-12-08 の Mac の点検: 2009-10〜2016-09 の開示が母数に入っていた。⚠ の原因だった: 2026-12-09 の 2 回目の点検で消えた）。"""
    disc, texts, close, volume = world(seed=5)
    old = old_notices(disc)
    old = old.assign(title=[OTHER if k % 5 == 0 else t for k, t in enumerate(old["title"])])   # 古い開示には、立会外の買い付けの知らせ（ほか）も混じる
    both = pd.concat([old, disc], ignore_index=True)
    base, more = B.prepare(disc, texts.get, close, close, volume), B.prepare(both, texts.get, close, close, volume)
    a, b = B.reading(base), B.reading(more)
    assert len(old) > 0.3 * len(disc) and old["time"].max() < B.TEXT_FROM            # 数に入れれば、読めた割合が 8 割を切る多さ
    assert (a["before"], b["before"], b["before_text"]) == (0, len(old), 0)
    for key in ("decided", "decided_read", "status", "status_read", "others", "no_text", "checked", "odd"):
        assert a[key] == b[key], key                                                 # 数えるのは、本文を取ってある期間の開示だけ
    lines, warns = B.check(both, texts.get, close, close, volume, prep=more)
    said = "\n".join(lines)
    assert warns == [] and f"それより前の {len(old):,} 件" in said and "2016-10 から" in said
    assert "| 2015 |" not in said and "| 2016 |" in said                             # 年ごとの表も、本文を取ってある期間だけ
    assert np.array_equal(base.score, more.score, equal_nan=True) and np.array_equal(base.chosen, more.chosen)   # 点数と、持つ会社は変わらない
    assert B.examples(more) == []                                                    # 古い開示は、例にも出さない
    kept = {**texts, **{d: "決議の内容は、別紙のとおりです。" for d in old["id"]}}      # 古い開示に、本文があったら（見込みと違う）: 状態に効きうるので、知らせる（読めたかどうかに関わらず）
    odd = B.prepare(both, kept.get, close, close, volume)
    _, warns = B.check(both, kept.get, close, close, volume, prep=odd)
    assert B.reading(odd)["before_text"] == len(old) and len(warns) == 1
    assert "2016-10 より前の開示に、本文のあるものが" in warns[0] and f"{len(old):,} 件" in warns[0] and "指令役" in warns[0]
    assert B.examples(odd) == [] and B.reading(odd)["others"] == a["others"] == 0    # 古い開示は、本文があっても、例にも「ほか」の数にも入れない
    one = {**texts, old["id"].iloc[7]: "決議の内容は、別紙のとおりです。"}             # 1 件だけでも、知らせる
    _, warns = B.check(both, one.get, close, close, volume)
    assert len(warns) == 1 and "本文のあるものが 1 件" in warns[0]


def test_a_missing_text_inside_the_period_still_counts_as_unread():
    disc, texts, close, volume = world(seed=5)
    res = list(disc.loc[disc["title"] == DECIDE, "id"])
    gone = {d: (None if d in set(res[::3]) else t) for d, t in texts.items()}        # 決議の 3 つに 1 つ、本文が無い
    lines, warns = B.check(disc, gone.get, close, close, volume)
    assert len(warns) == 1 and "決議の開示" in warns[0] and "8 割に届かない" in warns[0]
    assert f"本文が無い {len(res[::3]):,}" in next(x for x in lines if "内わけ" in x)


def test_the_unread_are_told_apart_by_cause_and_shown_across_the_years():
    disc, texts, close, volume = world(seed=5)
    res, sta = list(disc.loc[disc["title"] == DECIDE, "id"]), list(disc.loc[disc["title"] == STATUS, "id"])
    base = B.reading(B.prepare(disc, texts.get, close, close, volume))
    texts = dict(texts)
    texts[res[0]] = "株式の取得価額の総額 30億円（上限） 取得する期間は来年の春まで"          # 枠は読めるが、期間を読めない
    texts[res[1]] = "取得期間 2024年5月13日～2024年10月31日 取得価額の総額は三十億円まで"   # 期間は読めるが、枠を読めない
    texts[res[2]] = "自己株式を買います。"                                                # どちらも読めない
    texts[res[3]] = None                                                                 # 本文が無い
    blank = sta[::4]
    for d in blank:
        texts[d] = "当月の取得はありません（数字の表は画像）"
    texts[sta[1]] = "（ご参考）決議内容 株式の取得価額の総額 3,000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日"   # 取得状況なのに、枠しか読めない ＝ 読めなかった
    texts[sta[2]] = texts[sta[3]] = "取得した株式の総数 200,000株 株式の取得価額の総額 500,000,000円 取得期間 2024年6月1日～2024年6月30日"   # 買った分だけ読める ＝ 読めた
    last = disc.iloc[-1]
    english = [("eng1", STATUS + " （英語）"), ("eng2", STATUS + "（Ｅｎｇｌｉｓｈ）"), ("eng3", DECIDE + "（英文）"), ("eng4", STATUS + "（英語）")]
    disc = pd.concat([disc, pd.DataFrame([(d, last.time, last.ticker, last.company, title, "", "") for d, title in english], columns=C.COLUMNS)], ignore_index=True)
    texts["eng1"] = texts["eng2"] = texts["eng3"] = "Notice Regarding the Status of Share Repurchases. Total number of shares repurchased: 123,400 shares"
    texts["eng4"] = None                                                                 # 英語の版でも、本文が無ければ「本文が無い」
    prep = B.prepare(disc, texts.get, close, close, volume)
    got = B.reading(prep)
    why = got["why"]
    assert got["status_read"] == base["status_read"] - len(blank) - 1 and got["status"] == base["status"] + 3   # 取得状況の「読めた」は、買った分か累計で見る（枠ではない）
    assert why["決議"] == {"本文が無い": 1, "英語の版": 1, "枠を読めない": 1, "期間を読めない": 1, "枠も期間も読めない": 1}
    assert why["取得状況"] == {"本文が無い": 1, "英語の版": 2, "買った分も累計も読めない": len(blank) + 1}
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if "内わけ" in x)
    assert "決議 5 件" in line and "期間を読めない 1" in line and "枠も期間も読めない 1" in line
    assert f"取得状況 {len(blank) + 4:,} 件" in line and f"買った分も累計も読めない {len(blank) + 1:,}" in line and "英語の版 2" in line
    shown = B.examples(prep, shown=5)
    assert len(blank) > 20 and len(shown) == 3 + 5 + 1                               # 決議 3 件（本文のあるもの）・取得状況は 5 件まで・本文の無いものは数だけ
    assert [s.split("）")[0] for s in shown[:3]] == ["決議（期間を読めない", "決議（枠を読めない", "決議（枠も期間も読めない"]
    assert all(s.startswith("取得状況（買った分も累計も読めない）") for s in shown[3:8]) and blank[0] in shown[3] and blank[-1] in shown[7]   # 始めから終わりまで、散らばるように
    assert shown[8].startswith("読めなかった開示のうち、本文の無いもの 2 件") and res[3] in shown[8] and not any("eng1" in s for s in shown[:8])
    assert "三十億円" in shown[1] and "Notice" not in "\n".join(shown)
    every = B.examples(prep, shown=10_000)                                           # 全部見せても、英語の版は出さない（内わけの数には入っている）
    assert len(every) == 3 + len(blank) + 1 + 1 and not any(e in s for s in every[:-1] for e in ("eng1", "eng2", "eng3", "英語", "英文", "Ｅｎｇｌｉｓｈ"))
    assert sta[1] in "\n".join(every) and sta[2] not in "\n".join(every) and sta[3] not in "\n".join(every)   # 枠しか読めない取得状況は例に出る・買った分だけ読めたものは出ない


def test_the_unread_are_counted_year_by_year():
    """読めなかった数が、ある年にかたまっていないかを見る（数だけ）。決議と取得状況を、別々に。"""
    disc, texts, close, volume = world(seed=5)
    year = disc["time"].str[:4]
    res19 = list(disc.loc[(disc["title"] == DECIDE) & (year == "2019"), "id"])
    sta21 = list(disc.loc[(disc["title"] == STATUS) & (year == "2021"), "id"])
    texts = {**texts, **{d: "数字の表は画像です" for d in res19[:3] + sta21[:7]}}
    prep = B.prepare(disc, texts.get, close, close, volume)
    by = B.reading(prep)["by_year"]
    assert by["決議"]["2019"] == (3, len(res19)) and by["取得状況"]["2021"] == (7, int((disc["title"].isin([STATUS, FINISH]) & (year == "2021")).sum()))
    assert by["決議"]["2018"][0] == 0 and by["取得状況"]["2019"][0] == 0 and min(by["決議"]) == "2016" and max(by["取得状況"]) == "2026"
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    row = {x.split(":")[0]: x for x in lines if x.startswith("読めなかった数／開示の数（年ごと）")}
    assert f"2019 年 3/{len(res19)}" in row["読めなかった数／開示の数（年ごと）・決議"] and "2021 年 7/" in row["読めなかった数／開示の数（年ごと）・取得状況"]
    assert "2018 年 0/" in row["読めなかった数／開示の数（年ごと）・決議"] and "%" not in "\n".join(lines)


OTHER = "自己株式立会外買付取引（ToSTNeT-3）による自己株式の買付けに関するお知らせ"


def test_the_other_notices_are_counted_too():
    """題名に「決定」「係る事項」の無い、買い付けの知らせなど（ほか）も、状態に効く。読めた数を見せる（⚠ にはしない）。"""
    disc, texts, close, volume = world(seed=5)
    res = list(disc.loc[disc["title"] == DECIDE, "id"])
    moved = set(res[::3])                                                            # 決議の 3 つに 1 つを、立会外の買い付けの知らせの題名にする
    disc = disc.assign(title=[OTHER if i in moved else t for i, t in zip(disc["id"], disc["title"])])
    pick = list(disc.loc[disc["id"].isin(moved)].sort_values(["time", "id"], kind="stable")["id"])   # 古い順（例は、古い順に並べて選ぶ）
    texts = dict(texts)
    for d in pick[:6]:
        texts[d] = "明日の朝、立会外買付取引で買付けます。詳しくは別紙のとおり。"     # 何も読めない
    texts[pick[6]] = None                                                            # 本文が無い
    texts[pick[7]] = "取得した株式の総数 200,000株 取得価額の総額 500,000,000円 取得日 2024年7月10日"   # 買った分だけ読める
    prep = B.prepare(disc, texts.get, close, close, volume)
    got = B.reading(prep)
    assert (got["others"], got["others_frame"], got["others_got"], got["others_none"], got["others_blank"]) == (len(moved), len(moved) - 8, 1, 6, 1)
    assert got["decided"] == len(res) - len(moved) and got["why"]["決議"] == {} and got["why"]["ほか"] == {"本文が無い": 1, "枠と期間も、買った分も読めない": 6}
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("ほか"))
    assert warns == [] and f"{len(moved):,} 件" in line and f"枠と期間を読めた {len(moved) - 8:,}" in line and "買った分か累計を読めた 1" in line
    assert "どちらも読めない 6" in line and "本文が無い 1" in line and "⚠ にはしない" in line
    assert "ほか 7 件（本文が無い 1・枠と期間も、買った分も読めない 6）" in next(x for x in lines if "内わけ" in x)
    shown = B.examples(prep, shown=4)
    assert len(shown) == 4 + 1 and all(s.startswith("ほか（枠と期間も、買った分も読めない）: ") and "別紙" in s for s in shown[:4])
    assert pick[0] in shown[0] and pick[5] in shown[3] and shown[4].startswith("読めなかった開示のうち、本文の無いもの 1 件") and pick[6] in shown[4]


# --------------------------------------------------------------------------- 数だけの見張り（2026-12-11。docs/buyback.md 5 章）
PAD = "（以下は、会社の説明の文。）" + "あ" * 300          # 本文を、短すぎない長さにする詰め物（数字も手がかりの字も無い）


def flat(firms=8, start="2023-01-02", end="2025-06-30", price=2500.0):
    """値段が動かない小さな世界（1 株 2,500 円・売買代金は 1 日 10 億円）。開示は、試験ごとに並べる。"""
    idx = pd.bdate_range(start, end)
    tickers = [f"{1301 + k}.T" for k in range(firms)]
    close = pd.DataFrame(price, index=idx, columns=tickers)
    volume = pd.DataFrame(1e9 / price, index=idx, columns=tickers)
    return idx, tickers, close, volume


def frame(cap=3e9, shares=None, period="2024年5月13日～2024年10月31日"):
    return (f"取得し得る株式の総数 {int(cap / 2500 if shares is None else shares):,}株（上限） 株式の取得価額の総額 {int(cap):,}円（上限） "
            f"取得期間 {period} 取得方法 東京証券取引所における市場買付")


def table(rows):
    """(id, 日時, 銘柄, 題名, 本文) の並びから、開示の一覧と本文。"""
    disc = pd.DataFrame([(i, when, ticker, "会社", title, "", "") for i, when, ticker, title, _ in rows], columns=C.COLUMNS)
    return disc, {i: text for i, _, _, _, text in rows}


def test_the_unread_are_counted_by_company_by_title_and_by_clue():
    """読めなかった開示が、同じ会社にかたまっていないか・どんな題名か・なぜ読めなかったかの手がかりを、数だけで見せる（文は出さない）。"""
    _, t, close, volume = flat()
    cancel = "自己株式の取得及び消却に係る事項の決定に関するお知らせ"
    rows = [("r0", "2024-05-10 15:30:00", t[0], DECIDE, frame()),
            ("a1", "2024-05-13 15:30:00", t[1], DECIDE, "株式の取得価額の総額 30億円（上限） 取得日 2024年5月14日 " + PAD),            # 1 日で終わる買い付け: 期間がもともと無い
            ("a2", "2024-05-14 15:30:00", t[1], DECIDE, "株式の取得価額の総額 30億円（上限） 取得する期間は来年の春まで " + PAD),      # 期間の見出しはあるが、日付が無い
            ("a3", "2024-05-15 15:30:00", t[2], DECIDE, "株式の取得価額の総額 30億円（上限） 実施期間 2024年5月16日～2024年10月31日 " + PAD),   # 見出しの書き方が違う
            ("a4", "2024-05-16 15:30:00", t[2], cancel, "株式の取得価額の総額 30億円（上限） " + PAD),                              # 期間の字が無い
            ("b1", "2024-05-17 15:30:00", t[3], DECIDE, "自己株式を買います。"),                                                 # 短い
            ("b2", "2024-05-20 15:30:00", t[3], DECIDE, "詳しくは別紙のとおりです。" + PAD),                                       # 総額・総数・上限の字が無い
            ("b3", "2024-05-21 15:30:00", t[3], DECIDE, "取得価額の総額は三十億円まで " + PAD),                                    # 字はある
            ("o1", "2024-05-22 15:30:00", t[4], OTHER, "取得する株式の総数 400,000株 取得日 2024年5月23日 " + PAD),               # ほか: 枠だけ読めた（期間が無い）
            ("o2", "2024-05-23 15:30:00", t[4], "自己株式の公開買付けの開始に関するお知らせ", "詳しくは別紙のとおりです。" + PAD)]
    for k in range(6):                                                                                                         # 同じ会社の取得状況を、6 か月続けて読めない
        rows.append((f"s{k}", f"2024-{6 + k:02d}-03 15:30:00", t[0], STATUS, ("当月は、該当事項はありません。" if k < 2 else "取得した株式は別表のとおりです。" if k < 5 else "別紙のとおり。") + PAD))
    rows.append(("s9", "2024-06-04 15:30:00", t[5], STATUS, "表は画像です"))
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert seen["spread"] == {"決議": (7, 3, 3, 0, 0), "取得状況": (7, 2, 6, 1, 6), "ほか": (2, 1, 2, 0, 0)}      # 件数・会社の数・いちばん多い会社・5 件以上の会社の数と、その件数
    assert seen["titles"]["決議"] == {"消却": 1, "どれでもない": 6} and seen["titles"]["ほか"] == {"公開買付け": 1, "立会外・ToSTNeT": 1}
    assert seen["titles"]["取得状況"] == {"どれでもない": 7}
    assert seen["clues"]["決議「期間を読めない」"] == {"「期間」の字が無く、取得日・買付日がある": 1, "「期間」の字が無い": 1, "「期間」の見出しはあるが、日付を 2 つ読めない": 1, "「期間」の見出しの書き方が違う": 1}
    assert seen["clues"]["決議「枠も期間も読めない」"] == {"本文が短い": 1, "「総額」「総数」「上限」の字が無い": 1, "「総額」「総数」「上限」の字がある": 1}
    assert seen["clues"]["取得状況「買った分も累計も読めない」"] == {"本文が短い": 1, "「該当事項」「ありません」などの字がある": 2, "「取得した」「買付け」の字がある": 3, "手がかりが無い": 1}
    assert seen["clues"]["ほか「枠と期間も、買った分も読めない」"] == {"枠だけ読めた（期間が無い）": 1, "「総額」「総数」「上限」の字が無い": 1}
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    said = "\n".join(lines)
    assert "取得状況 7 件は 2 社（いちばん多い会社 6 件。5 件以上の会社 1 社で 6 件）" in said and "決議 7 件は 3 社（いちばん多い会社 3 件。5 件以上の会社 0 社）" in said
    assert "決議 7 件（消却 1・どれでもない 6）" in said and "ほか 2 件（公開買付け 1・立会外・ToSTNeT 1）" in said
    assert "決議「期間を読めない」4 件: 「期間」の字が無く、取得日・買付日がある 1・" in said and "「該当事項」「ありません」などの字がある 2" in said
    assert not any(word in said for word in ("別紙", "春まで", "三十億円", "画像", "あああ"))           # 開示の文は、1 字も出さない（数だけ）
    one, text = table(rows[:1])
    quiet = B.watch(B.prepare(one, text.get, close, close, volume))
    assert quiet["spread"] == {"決議": (0, 0, 0, 0, 0), "取得状況": (0, 0, 0, 0, 0), "ほか": (0, 0, 0, 0, 0)} and quiet["clues"] == {}   # 読めない開示が無ければ、何も数えない


def test_readings_that_look_wrong_are_counted():
    """「読めた」と数えた開示の中の、読み違いの疑い: 金額 ÷ 株数が値段とかけ離れている・枠が小さすぎる・上限が 2 つ以上・見出しと数字の間に小さな数字。"""
    _, t, close, volume = flat()
    rows = [("n1", "2024-05-10 15:30:00", t[0], DECIDE, frame()),                                                # 30 億円 ÷ 120 万株 ＝ 2,500 円（値段と同じ）
            ("n2", "2024-05-10 15:30:00", t[1], DECIDE, frame(cap=3e9, shares=800_000)),                         # 3,750 円（1.5 倍）
            ("far", "2024-05-10 15:30:00", t[2], DECIDE, frame(cap=23e9, shares=1_200_000)),                     # 7.7 倍
            ("low", "2024-05-10 15:30:00", t[3], DECIDE, frame(cap=3e9, shares=3_000_000)),                      # 0.4 倍
            ("glue", "2024-05-10 15:30:00", t[4], DECIDE, "取得し得る株式の総数 ※1　1,200,000株（上限） 株式の取得価額の総額 ※2　3,000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日"),
            ("tiny", "2024-05-10 15:30:00", t[5], DECIDE, "取得し得る株式の総数 3株（上限） 取得期間 2024年5月13日～2024年10月31日"),
            ("two", "2024-05-10 15:30:00", t[6], DECIDE, frame() + " （ご参考）前回の決議 株式の取得価額の総額 5,000,000,000円（上限）"),
            ("same", "2024-05-10 15:30:00", t[7], DECIDE, frame() + " （ご参考）決議の内容 株式の取得価額の総額 3,000,000,000円（上限）"),
            ("brk", "2024-06-10 15:30:00", t[7], DECIDE, "取得し得る株式の総数 １，２００，\n０００株（上限） 株式の取得価額の総額 ３，０００，\n０００，０００円（上限） 取得期間 2024年6月11日～2024年11月29日"),
            ("glue2", "2024-06-10 15:30:00", t[6], STATUS, "取得した株式の総数 20,000株 株式の取得価額の総額 ※1　45,678,900円")]   # 枠の書いていない開示でも、注の番号はつながる（145,678,900 円と読む。形は整って見える）
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    docs = prep.docs.set_index("id")
    assert docs.loc["n1", "ratio"] == pytest.approx(1.0) and docs.loc["n2", "ratio"] == pytest.approx(1.5) and docs.loc["far", "ratio"] == pytest.approx(23e9 / 1.2e6 / 2500)
    assert np.isnan(docs.loc["tiny", "ratio"])                                                                    # 金額と株数の両方を読めた開示だけ
    seen = B.watch(prep)
    assert (seen["both"], seen["far"]) == (8, 2) and seen["ratio_mid"] == pytest.approx(1.0)                      # 外れは far と low（glue は、金額も株数もつながって、割り算ではもっともらしく見える）
    assert seen["tiny"] == 1 and seen["caps"] == 1 and seen["wedged"] == 2                                        # 同じ金額をもう一度書いただけ・行の折り返しは、数えない
    assert docs.loc["glue", "ratio"] == pytest.approx(23e9 / 11.2e6 / 2500) and bool(docs.loc["glue", "wedged"]) and not docs["wedged"].drop(["glue", "glue2"]).any()
    assert bool(docs.loc["glue2", "wedged"]) and docs.loc["glue2", "ragged"] == 0 and B.read(STATUS, texts["glue2"]).got_yen == 145_678_900   # 形の整っていない数字の数には出ない読み違いも、ここで数える
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("読み違いの見張り"))
    assert line.startswith("読み違いの見張り（数字を読めた開示の全部。数だけ。⚠ にはしない）") and "両方読めて、前の営業日の値段のある 8 件のうち" in line and "0.5〜3 倍に入らない 2 件（倍率のまん中 1.00）" in line and "枠が小さすぎる（1,000 株より少ない・100 万円より少ない）1 件" in line
    assert "違う「上限」の金額が 2 つ以上ある 1 件" in line and "1〜2 桁の数字がある 2 件" in line and "⚠ にはしない" in line
    assert not any("読み違い" in w or "見張り" in w for w in warns)                                              # 見張りは、⚠ にしない（指令役が数を見る）
    assert not any("読み違い" in s for s in B.examples(prep))                                                   # 読めなかった開示の例とは、別に出す
    odd = [s for s in B.suspects(prep) if s.startswith("読み違いの疑い（金額 ÷ 株数が、値段の")]
    assert len(odd) == 2 and "far" in odd[0] and "7.67 倍" in odd[0] and "low" in odd[1] and "0.40 倍" in odd[1] and "23,000,000,000円" in odd[0]


def test_a_suspect_reading_is_shown_at_the_place_where_it_was_read():
    """読み違いの疑いの例は、その数字を読んだ場所のあたりを見せる（取得状況の開示では、枠は後ろの「ご参考」の中にある。その月の分のあたりを見せても、分からない）。"""
    _, t, close, volume = flat()
    apart = ("取得し得る株式の総数 1,000,000株（上限） " + "当社は、資本効率の向上を図ります。" * 20
             + " 株式の取得価額の総額 23,000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日")
    idle = PAD + " 当月の取得はありません。 " + PAD + " 決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"
    rows = [("m1", "2024-07-05 15:30:00", t[0], STATUS, MONTHLY.replace("3,000,000,000円（上限）", "23,000,000,000円（上限）")),   # 230 億円 ÷ 100 万株 ＝ 23,000 円（値段の 9.2 倍）
            ("m2", "2024-07-05 15:30:00", t[1], DECIDE, apart),                                                                    # 株数の枠と金額の枠が、離れて書いてある
            ("q0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("q1", "2024-06-04 15:30:00", t[2], STATUS, idle)]               # 「ありません」と書いてある月の、累計だけの開示
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    at = B.read(STATUS, texts["m1"]).at
    clean = B.tidy(texts["m1"])
    assert set(at) == {"cap_shares", "cap_yen", "got_shares", "got_yen", "cum_shares", "cum_yen", "end"}                           # 読んだ数字と期間ごとに、読んだ場所を覚える
    assert clean[at["cap_yen"]:].startswith("取得価額の総額23,000,000,000円") and clean[at["got_yen"]:].startswith("取得価額の総額345,678,900円")
    assert clean[at["cum_shares"]:].startswith("取得した株式の総数234,500株") and B.read(STATUS, texts["m1"]) == B.read(STATUS, texts["m1"] + "　")
    odd = {s.split(": ")[1].split("「")[0]: s for s in B.suspects(prep) if s.startswith("読み違いの疑い（金額 ÷ 株数が、値段の")}
    assert sorted(odd) == ["m1", "m2"] and all("9.20 倍" in s and "23,000,000,000円" in s and "1,000,000株" in s and len(s) < 400 for s in odd.values())
    assert "345,678,900円" not in odd["m1"] and " … " not in odd["m1"]                                                             # その月の分のあたりではない。近い 2 つは、1 つにまとめる
    assert " … " in odd["m2"]                                                                                                      # 離れた 2 つは、「…」でつなぐ
    quiet = [s for s in B.suspects(prep) if s.startswith("読み違いの疑い（累計だけを読めた・「ありません」などの字がある）")]
    assert len(quiet) == 1 and "q1" in quiet[0] and "当月の取得はありません" in quiet[0] and "750,000,000円" in quiet[0] and " … " in quiet[0]
    assert not any(s.startswith("読み違いの疑い（累計だけを読めた）") for s in B.suspects(prep))


def test_the_place_of_a_figure_is_the_place_of_the_value_that_was_kept():
    """読んだ場所は、残した値を読んだ場所（枠と累計は最後のもの・その月の分は始めのもの）。場所だけが違う読みは、同じ読みと数える。"""
    text = ("取得した株式の総数 111株 株式の取得価額の総額 1,111円 " + "あ" * 200 + " 取得した株式の総数 222株 株式の取得価額の総額 2,222円 "
            "株式の取得価額の総額 30億円（上限） 取得し得る株式の総数 1,000株（上限） " + "い" * 200 + " 株式の取得価額の総額 50億円（上限） 取得し得る株式の総数 2,000株（上限） "
            "累計 取得した株式の総数 333株 株式の取得価額の総額 3,333円 " + "う" * 200 + " 累計 取得した株式の総数 444株 株式の取得価額の総額 4,444円")
    f, clean = B.read(STATUS, text), B.tidy(text)
    assert (f.cap_yen, f.cap_shares, f.got_yen, f.got_shares, f.cum_yen, f.cum_shares) == (5e9, 2000, 1111, 111, 4444, 444)
    want = {"cap_yen": "取得価額の総額50億円", "cap_shares": "取得し得る株式の総数2,000株", "got_yen": "取得価額の総額1,111円", "got_shares": "取得した株式の総数111株",
            "cum_yen": "取得価額の総額4,444円", "cum_shares": "取得した株式の総数444株"}
    assert set(f.at) == set(want) and all(clean[f.at[k]:].startswith(v) for k, v in want.items())
    lead = "前書きの文。"
    moved = B.read(STATUS, lead + text)
    assert moved == f and all(moved.at[k] == f.at[k] + len(lead) for k in want)                       # 場所は、同じかどうかに入れない
    assert B.Facts(cap_yen=3e9, caps=(3e9,)) == B.Facts(cap_yen=3e9, caps=(5e9, 3e9), ragged=2)       # 見張りだけが使う控え（上限の並び・形の整っていない数字の数）も、入れない: 比べるのは、読んだ数字だけ


def test_the_place_of_the_period_is_kept_too():
    """期間を読んだ場所も覚える（いくつかあれば、残した終わりの日を読んだ所）。途中の枠を置き替えた開示の例は、枠から離れて書いてある期間も見せる。"""
    _, t, close, volume = flat()
    long = "当社は、資本効率の向上を図ります。" * 12
    text = "取得期間 2024年6月1日～2024年6月30日 " + long + " " + frame(period="2024年5月13日～2024年10月31日")
    f, clean = B.read(STATUS, text), B.tidy(text)
    assert f.end == date(2024, 10, 31) and clean[f.at["end"]:].startswith("取得期間2024年5月13日")       # その月の期間ではなく、残した終わりの日のほう
    assert "end" not in B.read(STATUS, "取得した株式の総数 100株").at                                    # 期間を読めなければ、場所も無い
    apart = ("取得し得る株式の総数 400,000株（上限） 株式の取得価額の総額 1,000,000,000円（上限） " + long
             + " 取得期間 2024年8月5日～2024年8月6日 取得方法 東京証券取引所の自己株式立会外買付取引")
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "2024-08-02 15:30:00", t[0], OTHER, apart)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    assert B.watch(prep)["swapped"] == 1
    odd = [s for s in B.suspects(prep) if s.startswith("状態の疑い（決議ではない開示が、途中の枠を置き替えた）")]
    assert len(odd) == 1 and "a1" in odd[0] and "1,000,000,000円" in odd[0] and "2024年8月6日" in odd[0] and " … " in odd[0]


def test_the_examples_about_the_running_total_show_the_running_total():
    """累計の疑いの例は、累計の数字を読んだ場所まで見せる（その月の分 → 決議の内容 → 累計と、離れて書いてある開示でも）。その月の分を株数で読めた開示は、「累計だけ」に数えない。"""
    _, t, close, volume = flat()
    long = "当社は、資本効率の向上を図ります。" * 12

    def monthly(got, cum):
        return (f"取得した株式の総数 {int(got / 2500):,}株 株式の取得価額の総額 {int(got):,}円 取得期間 2024年6月1日～2024年6月30日 " + long + " （ご参考）決議内容 " + frame() + " " + long
                + f" 累計 取得した株式の総数 {int(cum / 2500):,}株 株式の取得価額の総額 {int(cum):,}円")

    part = PAD + " 取得した株式の総数 100,000株 取得金額 250,000,000円 （ご参考）決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"   # その月の分は、株数だけ読める
    rows = [("c0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("c1", "2024-06-04 15:30:00", t[0], STATUS, monthly(3e8, 9e8)), ("c2", "2024-07-02 15:30:00", t[0], STATUS, monthly(3e8, 6.5e8)),
            ("d0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[1], STATUS, monthly(5e8, 3.5e8)),
            ("e0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[2], STATUS, part)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    odd = B.suspects(prep)
    less = [s for s in odd if s.startswith("読み違いの疑い（累計が、前の開示より小さくなった）")]
    assert len(less) == 1 and "c2" in less[0] and "650,000,000円" in less[0] and "300,000,000円" in less[0] and " … " in less[0]   # 累計の数字と、その月の分の数字
    more = [s for s in odd if s.startswith("読み違いの疑い（その月の分が、累計より大きい）")]
    assert len(more) == 1 and "d1" in more[0] and "500,000,000円" in more[0] and "350,000,000円" in more[0]
    assert B.watch(prep)["cum_only"] == 0 and not prep.docs.set_index("id").loc["e1", "cum_only"] and not any("累計だけを読めた" in s for s in odd)


def test_the_example_of_a_running_total_shows_each_place_once_and_in_the_order_of_the_text():
    """累計だけを読めた開示の例は、同じ所を 2 度見せない（その月の分のあたりと、累計を読んだ場所が重なるとき）。本文の順に見せる。"""
    short = "当月の取得はありません。（ご参考）決議内容 株式の取得価額の総額 3,000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日 累計 取得した株式の総数 120,000株 株式の取得価額の総額 300,000,000円 以上"
    after = "決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円" + "あ" * 30 + "なお、当月の取得はありません。" + "い" * 300    # 「ありません」が、累計の後ろにある
    for text, yen in ((short, "300,000,000円"), (after, "750,000,000円")):
        f, clean = B.read(STATUS, text), B.tidy(text)
        assert f.cum_yen is not None and f.got_yen is None and f.got_shares is None
        for out in (B._month_and_total(f, clean), B._month_and_total(f, clean, B._IDLE.pattern)):
            parts = out.split(" … ")
            assert out.count(yen) == 1 and all(p in clean for p in parts)                 # 累計の金額は、1 度だけ
            assert [clean.find(p) for p in parts] == sorted(clean.find(p) for p in parts)   # 本文の順


def test_another_companys_notice_is_shown_at_the_place_where_it_was_read():
    """題名の疑い（ほかの会社の自社株買いかもしれない）の例も、道具が数字を読んだ場所を見せる（本文の始めのほうに「期間」などの字があっても）。"""
    _, t, close, volume = flat()
    intro = "当社は、作り物の会社が行う自己株式の公開買付けに、応募することを決めました。公開買付けの期間などは、下のとおりです。" + "これは作り物の説明の文です。" * 20
    rows = [("a0", "2024-05-10 15:30:00", t[0], "Ａ社による自己株式の公開買付けへの応募に関するお知らせ", intro + " 記 買付予定数 4,000,000株 買付け等の期間 2024年6月3日から2024年7月26日まで")]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    assert B.watch(prep)["alien"] == (1, 1)
    other = [s for s in B.suspects(prep) if s.startswith("題名の疑い（ほかの会社の自社株買いかもしれない）")]
    assert len(other) == 1 and "a0" in other[0] and "買付予定数4,000,000株" in other[0]


def test_an_end_by_words_that_is_followed_by_another_end_by_words_is_still_seen_to_go_on():
    """本文の言い方だけで終わりと読んだ後、同じ期間の枠で買った分の開示が続いたら、その開示がまた「本文の言い方だけの終わり」でも、続いたと数える。"""
    _, t, close, volume = flat()
    note = " （注）上限に達した時点で、取得を終了いたします"
    got = "取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円 取得期間 2024年5月13日～2024年10月31日"
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()),
            ("a1", "2024-06-04 15:30:00", t[0], STATUS, got + note),                    # 注の「取得を終了」で、終わりと読む
            ("a2", "2024-06-10 15:30:00", t[0], STATUS, frame()),                       # 買った分の無い、同じ期間の枠: ここから、また枠がある
            ("a3", "2024-07-02 15:30:00", t[0], STATUS, got + note)]                    # 次の月の開示: 買った分があり、また、注で終わりと読む
    disc, texts = table(rows)
    seen = B.watch(B.prepare(disc, texts.get, close, close, volume))
    assert (seen["ended_by_text"], seen["went_on"]) == (2, 1)


def test_a_notice_with_no_time_does_not_stop_the_check():
    """日時の読めない開示が 1 つあっても、点検は止まらない（その開示は、日付を使う見張りに数えないだけ）。"""
    _, t, close, volume = flat()
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "", t[1], DECIDE, frame()), ("a2", "", t[0], OTHER, frame(period="2024年8月5日～2024年8月6日"))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    docs = prep.docs.set_index("id")
    assert not docs.loc[["a1", "a2"], ["end_past", "end_far", "swapped_past"]].to_numpy().any()
    assert B._day("2024-05-10 15:30:00") == date(2024, 5, 10) and B._day("") is None and B._day(None) is None and B._day("いつか") is None
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert any(x.startswith("状態の見張り") for x in lines)


def test_frames_with_no_period_are_not_called_the_same_period():
    """期間を読めていない枠どうしは、「同じ期間」と数えない（どちらも「無い」で、同じに見えるだけ）。"""
    _, t, close, volume = flat()
    bare = "取得し得る株式の総数 1,200,000株（上限） 株式の取得価額の総額 3,000,000,000円（上限）"                # 期間の書いていない枠
    got = "取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円"
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, bare), ("a1", "2024-06-04 15:30:00", t[0], FINISH, got),
            ("a2", "2024-06-10 15:30:00", t[0], STATUS, bare),                                                    # 終わった後に、期間の無い枠が、決議ではない開示で始まる
            ("b0", "2024-05-10 15:30:00", t[1], DECIDE, bare),
            ("b1", "2024-06-04 15:30:00", t[1], STATUS, got + " （注）上限に達した時点で、取得を終了いたします"),   # 注の「取得を終了」で、終わりと読む
            ("b2", "2024-07-02 15:30:00", t[1], STATUS, got)]                                                     # 次の月の開示にも、期間は無い
    disc, texts = table(rows)
    seen = B.watch(B.prepare(disc, texts.get, close, close, volume))
    assert seen["ended_by_text"] == 1 and (seen["reopened"], seen["went_on"]) == (0, 0)


def test_the_state_is_watched_for_ends_that_do_not_end_and_for_frames_that_never_shrink():
    """開示を順に読んだ後の、状態の疑い: 終わりの開示なのに枠が残る・本文の言い方だけで終わりにした後も続く・累計が減る・買った分が 0 のままの枠。"""
    _, t, close, volume = flat()
    over = "自己株式の取得結果及び取得終了並びに自己株式の消却に係る事項の決定に関するお知らせ"
    done = notice(4e8, 29e8) + " 自己株式の取得を終了いたしました"
    gone = notice(4e8, 24e8, cap=25e8) + " 自己株式の取得を終了いたしました"                                       # 枠は 25 億円（ほかの会社の 30 億円より小さい）
    note = " （注）上限に達した時点で、取得を終了いたします"
    rows = [("z1", "2024-07-10 15:30:00", t[0], over, gone),                                                     # その前に枠が無い: 終わりの開示から、枠が丸ごと始まる
            ("k0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("k05", "2024-06-04 15:30:00", t[1], STATUS, notice(3e8, 3e8)),
            ("k1", "2024-07-10 15:30:00", t[1], over, done),                                                     # 枠があって、期間も同じ: ちゃんと終わる
            ("m0", "2024-05-10 15:30:00", t[2], DECIDE, frame()),
            ("m1", "2024-06-04 15:30:00", t[2], STATUS, notice(3e8, 3e8) + note),                                # 注の「取得を終了」で、終わりと読む
            ("m2", "2024-07-02 15:30:00", t[2], STATUS, notice(3e8, 6e8, own="2024年6月1日～2024年6月30日")),      # 次の月も、同じ枠で買っている
            ("c0", "2024-05-10 15:30:00", t[3], DECIDE, frame()),
            ("c1", "2024-06-04 15:30:00", t[3], STATUS, notice(3e8, 9e8)), ("c2", "2024-07-02 15:30:00", t[3], STATUS, notice(3e8, 6e8)),   # 累計が減った
            ("q0", "2024-05-10 15:30:00", t[4], DECIDE, frame()),                                                # 決議の後、取得状況を 1 つも読めない: 買った分が 0 のまま
            ("g0", "2024-05-10 15:30:00", t[5], DECIDE, frame()), ("g1", "2024-06-04 15:30:00", t[5], STATUS, notice(3e8, 3e8)),
            ("h0", "2024-05-10 15:30:00", t[6], DECIDE, frame()), ("h1", "2024-06-04 15:30:00", t[6], STATUS, notice(3e8, 3e8)),
            ("i0", "2024-05-10 15:30:00", t[7], DECIDE, frame()), ("i1", "2024-06-04 15:30:00", t[7], STATUS, notice(3e8, 3e8))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["reborn"], seen["reborn_empty"], seen["reborn_cancel"]) == (1, 1, 1)                             # z1 だけ（k1 は、ちゃんと終わる）
    assert (seen["ended_by_text"], seen["went_on"]) == (1, 1) and seen["shrank"] == 1                             # m1 → m2・c2
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    stale = prep.marks["stale"]
    zero = {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, stale) if row.any()}
    assert zero == {"2024-06": [t[4]], "2024-07": [t[4]], "2024-08": [t[0], t[4]], "2024-09": [t[0], t[4]]}       # 5 月の末は、まだ 30 営業日たっていない。z1 の枠は 7 月の開示から
    assert seen["stale"] == 6 and seen["stale_chosen"] == int((stale & prep.chosen).sum()) and seen["stale_chosen"] >= 4   # 0 のままの枠は、残りが大きいので、選ばれやすい
    assert seen["held"]["stale"] == (6, seen["stale_chosen"], 0, 0)                                               # 後ろの 2 つは、2017 年までの月（この世界には無い）
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("状態の見張り"))
    assert "終わりの開示なのに、枠が残った 1 回（その前に枠が無かった 1 回・題名に「消却」1 回）" in line
    assert "本文の言い方だけで「終わり」と読んだ 1 回（うち、30 営業日のうちに、同じ期間の枠で買った分の開示が続いた 1 回）" in line
    assert "累計が、前の開示より小さくなった 1 回" in next(x for x in lines if x.startswith("買った分の読み方の見張り"))
    line = next(x for x in lines if x.startswith("残りが大きく見えすぎているかもしれない会社"))
    assert f"①枠ができて 30 営業日を過ぎても、買った分が 0 のまま 延べ 6 社（持つ会社では {seen['stale_chosen']} 社）" in line
    odd = B.suspects(prep)
    born = [s for s in odd if s.startswith("状態の疑い（終わりの開示なのに、枠が残った）")]
    assert len(born) == 1 and "z1" in born[0] and "消却" in born[0]
    less = [s for s in odd if s.startswith("読み違いの疑い（累計が、前の開示より小さくなった）")]
    assert len(less) == 1 and "c2" in less[0] and "累計" in less[0]                                               # 累計の数字のあたりを見せる


def test_a_remainder_that_may_look_too_large_is_counted():
    """残りが大きく見えすぎる読み方を、数だけで見張る: 金額を読めず株数だけ進む・枠が取得状況の開示から始まる・途中の月が読めない・つじつまの内わけ・期間の終わりのおかしな日付。"""
    _, t, close, volume = flat()
    shares = PAD + " 取得した株式の総数 100,000株 取得金額 250,000,000円"                                          # 金額の見出しに「総額」が無い: 株数だけ読める
    month = PAD + " 取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円"                                # その月の分だけ（累計が無い）
    total = PAD + " 決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"               # 累計だけ
    unread = PAD + " 取得の状況は、別紙のとおりです"
    half = PAD + " 株式の取得価額の総額 300,000,000円 （ご参考）決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"   # その月の分は、金額だけ読める（「累計だけ」ではない）
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "2024-06-04 15:30:00", t[0], STATUS, shares), ("a2", "2024-07-02 15:30:00", t[0], STATUS, shares),
            ("b1", "2024-06-04 15:30:00", t[1], STATUS, frame() + " " + month), ("b2", "2024-07-02 15:30:00", t[1], STATUS, month),      # 決議が無く、取得状況の開示から枠が始まる
            ("b3", "2024-08-02 15:30:00", t[1], STATUS, notice(3e8, 9e8)),                                                             # 累計を読めたら、そこからは確か
            ("c0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("c1", "2024-06-04 15:30:00", t[2], STATUS, notice(3e8, 3e8)),
            ("c2", "2024-07-02 15:30:00", t[2], STATUS, unread), ("c3", "2024-08-02 15:30:00", t[2], STATUS, month),                     # 途中の月が読めない
            ("c4", "2024-09-03 15:30:00", t[2], STATUS, notice(3e8, 12e8)),
            ("d0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[3], STATUS, notice(5e8, 3e8)),         # その月の分 > 累計
            ("d2", "2024-07-02 15:30:00", t[3], STATUS, notice(3e8, 35e8)),                                                            # 累計 > 枠
            ("e0", "2024-05-10 15:30:00", t[4], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[4], STATUS, total), ("e2", "2024-07-02 15:30:00", t[4], STATUS, half),
            ("f0", "2024-05-10 15:30:00", t[5], DECIDE, frame(period="2024年5月13日～2026年3月31日")),                                   # 期間の終わりが、1 年より先
            ("g1", "2024-06-04 15:30:00", t[6], STATUS, notice(3e8, 3e8, end="2023年10月31日", own="2023年10月1日～2023年10月31日", since="2023年5月13日")),   # 期間の終わりが、ずっと前
            ("x0", "2024-05-10 15:30:00", "9999.T", DECIDE, frame()), ("x1", "2024-06-04 15:30:00", "9999.T", STATUS, notice(3e8, 3e8)),   # 値段の表に無い会社
            ("x9", "2016-09-01 15:30:00", "9999.T", DECIDE, frame())]                                                                  # 本文を取ってある期間より前は、数えない
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    where = {k: {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, mark) if row.any()} for k, mark in prep.marks.items()}
    assert where["lopsided"] == {m: [t[0]] for m in ("2024-06", "2024-07", "2024-08", "2024-09")}                  # 金額の残りは 30 億円のまま（10 月の末は、期間が終わる）
    assert where["blind"] == {"2024-06": [t[1]], "2024-07": [t[1]]} and where["holed"] == {"2024-07": [t[2]], "2024-08": [t[2]]}
    assert seen["held"]["lopsided"][0] == 4 and seen["held"]["blind"][0] == 2 and seen["held"]["holed"][0] == 2
    assert all(c == int((prep.marks[k] & prep.chosen).sum()) and n >= c for k, (n, c, _, _) in seen["held"].items())
    assert (seen["odd_over"], seen["odd_month"]) == (1, 1) and (seen["cum_only"], seen["shares_only"]) == (1, 2)   # 累計だけ ＝ e1（e2 は、その月の分を金額で読めたので、数えない）
    facts = B.read(STATUS, texts["e2"])
    assert (facts.got_yen, facts.got_shares, facts.cum_yen, facts.cum_shares) == (3e8, None, 7.5e8, 3e5) and not prep.docs.set_index("id").loc["e2", "cum_only"]
    assert (seen["end_past"], seen["end_far"]) == (1, 1) and seen["dropped"] == (2, 1) and seen["shrank"] == 0
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("買った分の読み方の見張り"))
    assert "累計が枠より大きい 1 件（決議 0・取得状況 1・ほか 0）・その月の分が累計より大きい 1 件（決議 0・取得状況 1・ほか 0）。1 社の開示（いちばん多い会社 2 件）" in line
    assert "累計だけを読めた（その月の分は読めない）1 件（うち、「該当事項」「ありません」などの字がある 0 件）・買った分を、株数だけ読めた（金額は読めない）2 件" in line
    line = next(x for x in lines if x.startswith("残りが大きく見えすぎているかもしれない会社"))
    assert f"株数の累計だけが進んでいる 延べ 4 社（持つ会社では {seen['held']['lopsided'][1]} 社）" in line
    assert f"③枠が、決議ではない開示から始まり、その後、累計を 1 度も読めていない 延べ 2 社（持つ会社では {seen['held']['blind'][1]} 社）" in line
    assert f"④枠が始まった後に、読めない取得状況の開示があり、その後、累計を 1 度も読めていない 延べ 2 社（持つ会社では {seen['held']['holed'][1]} 社）" in line
    assert "うち、2017 年までの月（点数のある 延べ 0 社・持つ会社 延べ 0 社）では、① 0 社（持つ会社 0 社）・② 0 社（持つ会社 0 社）・③ 0 社（持つ会社 0 社）・④ 0 社（持つ会社 0 社）・⑤ 0 社（持つ会社 0 社）" in line
    assert "31 日を超えて前（終わりの開示を除く）1 件・366 日を超えて先 1 件" in next(x for x in lines if x.startswith("読み違いの見張り"))
    assert "2 件（1 社）" in next(x for x in lines if x.startswith("値段の表に無い会社の、自社株買いの開示"))
    assert not any("見張り" in w or "大きく見えすぎ" in w for w in warns)                                           # 見張りは、⚠ にしない
    odd = B.suspects(prep)
    more = [s for s in odd if s.startswith("読み違いの疑い（その月の分が、累計より大きい）")]
    assert len(more) == 1 and "d1" in more[0]
    half = [s for s in odd if s.startswith("読み違いの疑い（買った分を、株数だけ読めた）")]
    assert len(half) == 2 and "a1" in half[0] and "a2" in half[1] and all("取得金額250,000,000円" in s for s in half)    # 読めなかった金額の見出しが、見える
    sums = [s for s in odd if s.startswith("読み違いの疑い（累計だけを読めた）")]
    assert len(sums) == 1 and "e1" in sums[0] and "決議日以降の累計" in sums[0]


def test_back_to_back_programmes_and_broken_numbers_are_counted():
    """続けて決めた 2 つの枠の取り違え・終わった枠の始まり直し・枠を超えた累計・形の整っていない数字・買っていない月の累計・いちばん長い残りを、数だけで見張る。"""
    _, t, close, volume = flat()
    first, second = "2023年11月13日～2024年4月30日", "2024年5月1日～2024年10月31日"                                     # 前の枠（30 億円）と、次の枠（50 億円）
    last = notice(4e8, 25e8, end="2024年4月30日", own="2024年4月1日～2024年4月30日", since="2023年11月13日")           # 前の枠の、最後の月の開示
    may = notice(3e8, 3e8, cap=5e9, own="2024年5月1日～2024年5月31日", since="2024年5月1日")                           # 次の枠の、最初の月の開示
    big = PAD + " 取得した株式の総数 1,400,000株 株式の取得価額の総額 3,500,000,000円"                                 # その月の分だけで、枠（30 億円）を超える
    glued = "株式の取得価額の総額 ※1 345,678,900円（上限） 取得し得る株式の総数 100,000株（上限） 取得期間 2024年5月13日～2024年10月31日"   # 注の番号が、金額につながる
    quiet = PAD + " 当月の取得について、該当事項はありません。 決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"
    rows = [("a0", "2023-11-10 15:30:00", t[0], DECIDE, frame(period=first)), ("a1", "2024-04-26 15:30:00", t[0], DECIDE, frame(cap=5e9, period=second)),
            ("a2", "2024-05-01 15:30:00", t[0], FINISH, last), ("a3", "2024-06-04 15:30:00", t[0], STATUS, may),         # 前の枠の終わりの開示で、次の枠が消える → 次の月に、始まり直す
            ("b0", "2023-11-10 15:30:00", t[1], DECIDE, frame(period=first)), ("b1", "2024-04-26 15:30:00", t[1], DECIDE, frame(cap=5e9, period=second)),
            ("b2", "2024-05-01 15:30:00", t[1], STATUS, last), ("b3", "2024-06-04 15:30:00", t[1], STATUS, may),         # 前の枠の最後の月の開示で、次の枠が、前の枠の大きさになる
            ("c0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("c1", "2024-07-10 15:30:00", t[2], FINISH, notice(4e8, 29e8)),
            ("c2", "2024-07-12 15:30:00", t[2], STATUS, notice(3e8, 29e8)),                                            # 終わりの開示の後の、いつもの月の開示で、終わった枠が始まり直す
            ("d0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[3], STATUS, big),
            ("d2", "2024-07-02 15:30:00", t[3], STATUS, PAD + " 取得した株式の総数 10,000株 株式の取得価額の総額 25,000,000円"),   # 超えたままの次の月は、数え直さない
            ("e0", "2024-05-10 15:30:00", t[4], DECIDE, glued),
            ("f0", "2024-05-10 15:30:00", t[5], DECIDE, frame()), ("f1", "2024-06-04 15:30:00", t[5], STATUS, quiet),
            ("g0", "2024-05-10 15:30:00", t[6], DECIDE, frame(period="2024年5月13日～2026年3月31日"))]                   # 値段の表（2025-06 まで）より先に終わる
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["wrong_end"], seen["older_frame"], seen["reopened"], seen["over"]) == (1, 1, 2, 1)                # a2・b2・a3 と c2・d1（d2 は、超えたままなので数えない）
    assert list(prep.docs.set_index("id").loc[["d0", "d1", "d2"], "over"]) == [False, True, False]
    assert seen["shrank"] == 1 and seen["ragged"] == 1 and seen["wedged"] == 1                                     # b3（累計 25 億円 → 3 億円）・e0
    assert (seen["cum_only"], seen["cum_only_quiet"]) == (1, 1) and seen["odd_firms"] == (0, 0)
    assert seen["odd_kinds"] == {"odd_over": (0, 0, 0), "odd_month": (0, 0, 0)}
    longest = len(pd.bdate_range("2024-06-03", "2026-03-31"))                                                      # 2024-05 の末の日から、期間の終わりまでの営業日（平日）
    assert seen["long_max"] == longest == int(prep.days_left.max()) and longest > B.YEAR and seen["long_last"] == 0   # 最後の 2 回の入れ替えの日には、もう 1 年を切っている
    assert seen["score_max"] == float(np.nanmax(prep.score))
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("状態の見張り"))
    assert ("期間の違う終わりの開示で、枠を終わらせた 1 回・持っている枠より前に終わる期間の開示が、枠の大きさを書き替えた 1 回・"
            "終わった枠が、30 営業日のうちに、決議ではない開示で、同じ期間のまま始まり直した 2 回・累計が枠を超えた状態になった 1 回（超えたままの間は、数え直さない）") in line
    assert "形の整っていない数字を読んだ 1 件" in next(x for x in lines if x.startswith("読み違いの見張り"))
    line = next(x for x in lines if x.startswith("買った分の読み方の見張り"))
    assert "累計だけを読めた（その月の分は読めない）1 件（うち、「該当事項」「ありません」などの字がある 1 件）" in line and "小さくなった 1 回" in line
    line = next(x for x in lines if x.startswith("ありえない値の中身"))
    assert f"いちばん長いもの {longest:,} 営業日（1 年は 260 営業日と数える）" in line and "最後の 2 回の入れ替えの日のもの 0 社" in line
    assert f"点数のいちばん大きい値 {seen['score_max']:.2f}" in line and not any("見張り" in w or "ありえない値の中身" in w for w in warns)
    assert not any(s.startswith("読み違いの疑い（累計だけを読めた）") for s in B.suspects(prep))                    # 「該当事項はありません」と書いてある月は、疑いに出さない


def test_notices_about_another_company_and_one_day_purchases_are_counted():
    """ほかの会社の自社株買いの知らせ（応募・子会社）から始まった枠・1 日だけの買い付けの知らせが途中の枠を置き替えること・見出しの番号を株数と読むことを、数だけで見張る。"""
    _, t, close, volume = flat()
    tender = "Ａ社による自己株式の公開買付けへの応募に関するお知らせ"                                                   # ほかの会社の公開買付けに、持っている株を出す知らせ
    offer = PAD + " 買付予定数 4,000,000株 買付け等の期間 2024年6月3日から2024年7月26日まで"
    child = "連結子会社による自己株式取得に係る事項の決定に関するお知らせ"
    plain = "自己株式の公開買付けへの応募に関するお知らせ"
    one_day = "取得し得る株式の総数 500,000株（上限） 株式の取得価額の総額 617,000,000円（上限） 取得期間 2024年8月6日～2024年8月6日"   # 立会外の買い付けの知らせ（その日だけの期間）
    numbered = PAD + " 2. 取得した株式の総数 3 株式の取得価額の総額 345,678,900円"                                     # 表が崩れて、次の見出しの番号が、株数の所に来る
    rows = [("a0", "2024-05-10 15:30:00", t[0], tender, offer),                                                  # 応募する側の会社に、枠ができる
            ("b0", "2024-05-10 15:30:00", t[1], child, frame()),                                                 # 子会社の自社株買いが、親会社の枠になる
            ("c0", "2024-05-10 15:30:00", t[2], plain, PAD + " 応募する株式の数と、売却の見込みは、決まり次第お知らせします"),   # 数字を読めなければ、数えない
            ("d0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[3], STATUS, notice(3e8, 3e8)),
            ("d2", "2024-08-05 15:30:00", t[3], TOSTNET, one_day),                                               # 途中の枠（30 億円・10 月まで）が、その日だけの枠に替わる
            ("e0", "2024-05-10 15:30:00", t[4], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[4], STATUS, numbered)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert seen["alien"] == (2, 2) and (seen["swapped"], seen["swapped_past"]) == (1, 1) and seen["few"] == 1      # a0・b0／d2／e1
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    born = {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, prep.marks["alien"]) if row.any()}
    assert born == {"2024-05": [t[0], t[1]], "2024-06": [t[0], t[1]], "2024-07": [t[1]], "2024-08": [t[1]], "2024-09": [t[1]]}   # 応募の枠は 7 月の末まで・子会社の枠は 10 月の末まで
    assert seen["held"]["alien"][0] == 7 and seen["held"]["alien"][1] == int((prep.marks["alien"] & prep.chosen).sum())
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert "数字を読めた開示 2 件（2 社）" in next(x for x in lines if x.startswith("題名の見張り"))
    assert "別の期間の枠に置き替えた 1 回（うち、新しい期間が、開示の日から 5 日のうちに終わる 1 回）" in next(x for x in lines if x.startswith("状態の見張り"))
    assert "／開示の全部で、買った株数（その月の分か累計）が 100 株より少ない 1 件／" in next(x for x in lines if x.startswith("買った分の読み方の見張り"))   # 取得状況だけの数ではない
    line = next(x for x in lines if x.startswith("残りが大きく見えすぎているかもしれない会社"))
    assert f"⑤枠が、ほかの会社の自社株買いかもしれない題名の開示から始まった 延べ 7 社（持つ会社では {seen['held']['alien'][1]} 社）" in line
    assert not any("見張り" in w for w in warns)
    odd = B.suspects(prep)
    other = [s for s in odd if s.startswith("題名の疑い（ほかの会社の自社株買いかもしれない）")]
    assert len(other) == 2 and "a0" in other[0] and "買付予定数4,000,000株" in other[0] and "b0" in other[1]
    swap = [s for s in odd if s.startswith("状態の疑い（決議ではない開示が、途中の枠を置き替えた）")]
    assert len(swap) == 1 and "d2" in swap[0] and "617,000,000円" in swap[0]


def test_numbers_that_are_not_well_formed_are_noted_but_read_as_before():
    """形の整っていない数字は、数えるだけ（読んだ値は、今までと同じ）。"""
    tidy = B.read(DECIDE, "株式の取得価額の総額 3,000,000,000円（上限） 取得し得る株式の総数 1,200,000株（上限） 取得期間 2024年5月13日～2024年10月31日")
    assert tidy.ragged == 0 and (tidy.cap_yen, tidy.cap_shares) == (3e9, 1.2e6)
    assert B.read(DECIDE, "株式の取得価額の総額 30億円（上限） 取得し得る株式の総数 120万株（上限）").ragged == 0
    assert B.read(DECIDE, "株式の取得価額の総額 30億5,000万円（上限） 取得し得る株式の総数 1.2百万株（上限）").ragged == 0
    glued = B.read(DECIDE, "株式の取得価額の総額 ※1 345,678,900円（上限）")
    assert glued.ragged == 1 and glued.cap_yen == 1_345_678_900                                                     # 読んだ値は、変えていない（数えるだけ）
    assert B.read(STATUS, "取得した株式の総数 100,000\n3. 株式の取得価額の総額 250,000,000円").ragged == 1          # 次の行の番号が、株数につながる


def test_examples_show_the_place_where_the_missing_figure_should_be():
    """読めなかった開示の例は、読めなかった数字のありそうな所を見せる（期間なら「期間」「取得日」のあたり）。"""
    _, t, close, volume = flat()
    head = "各位 会社名 作り物株式会社 代表者名 代表取締役社長 問合せ先 経営企画部 " + "あ" * 200
    rows = [("p1", "2024-05-13 15:30:00", t[1], DECIDE, head + " 株式の取得価額の総額 30億円（上限） " + "い" * 200 + " 取得日 2024年5月14日 午前8時45分"),
            ("p2", "2024-05-14 15:30:00", t[2], DECIDE, head + " 取得期間 2024年5月13日～2024年10月31日 " + "い" * 200 + " 取得できる金額の上限は三十億円"),
            ("p3", "2024-06-04 15:30:00", t[3], STATUS, head + " 取得期間 2024年5月1日～5月31日 " + "い" * 200 + " 当月に取得した株式はありません")]
    disc, texts = table(rows)
    shown = B.examples(B.prepare(disc, texts.get, close, close, volume))
    assert len(shown) == 3 and "取得日2024年5月14日" in shown[0] and "上限は三十億円" in shown[1] and "取得した株式はありません" in shown[2]
    assert all(len(s) < 400 for s in shown)


def test_the_watch_changes_nothing_that_is_calculated():
    """見張りの数は、点検で見せるだけ。点数・持つ会社・⚠ は、見張りを足す前と同じ。"""
    disc, texts, close, volume = world(seed=5)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert seen["far"] <= seen["both"] and seen["reborn"] == 0 and seen["shrank"] == 0 and seen["wedged"] == 0 and seen["tiny"] == 0
    assert set(prep.marks) == set(B.MARKS) and all(m.shape == prep.score.shape and not (m & ~prep.pool).any() for m in prep.marks.values())   # 数えるのは、点数のある会社だけ
    first = np.array([d.year <= 2017 for d in prep.index[prep.days]])                                             # 持つ会社の少ない、始めの 1 年
    assert seen["early"] == (int(prep.pool[first].sum()), int(prep.chosen[first].sum())) and 0 < seen["early"][1] < int(prep.chosen.sum())
    assert all((n, c, a, b) == (int(m.sum()), int((m & prep.chosen).sum()), int(m[first].sum()), int((m & prep.chosen)[first].sum()))
               for (n, c, a, b), m in ((seen["held"][k], prep.marks[k]) for k in B.MARKS))
    assert seen["dropped"] == (0, 0) and seen["odd_over"] + seen["odd_month"] >= B.reading(prep)["odd"]            # つじつまの内わけは、合わせると、もとの数より少なくならない
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert warns == [] and all(sum(x.startswith(k) for x in lines) == 1 for k in (
        "読み違いの見張り", "買った分の読み方の見張り", "状態の見張り", "題名の見張り", "残りが大きく見えすぎているかもしれない会社", "ありえない値の中身",
        "値段の表に無い会社の、自社株買いの開示"))
    assert seen["alien"] == (0, 0) and seen["swapped"] == 0 and seen["few"] == 0
    got = B.reading(prep)
    assert (seen["long_max"] > B.YEAR) == (got["long"] > 0) and (seen["score_max"] > 1) == (got["huge"] > 0)       # 5 章の「ありえない値」と、同じものを見ている
    assert sum(x.startswith("読めなかった開示の会社への偏り") for x in lines) == 0                                 # 読めない開示が無ければ、その行は出さない


def test_the_figures_do_not_depend_on_the_watch(monkeypatch):
    """見張りの印（_trail・_marks）を空にしても、点数・持つ会社・もとの点検の行・⚠ は同じ（見張りは、計算に入っていない）。印の付いた会社が、持つ会社の中にいる世界で確かめる。"""
    _, t, close, volume = flat()
    shares = PAD + " 取得した株式の総数 100,000株 取得金額 250,000,000円"                                             # 金額を読めない: 株数の累計だけが進む（②）
    rows = [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame(cap=6e9 if k == 0 else 3e9)) for k in range(8)]
    rows += [("a1", "2024-06-04 15:30:00", t[0], STATUS, shares)]
    rows += [(f"s{k}", "2024-06-04 15:30:00", t[k], STATUS, notice(3e8, 3e8)) for k in range(4, 8)]                    # t[1]〜t[3] は、取得状況が 1 つも無い: 買った分が 0 のまま（①）
    disc, texts = table(rows)
    full = B.prepare(disc, texts.get, close, close, volume)
    assert (full.marks["lopsided"] & full.chosen).any() and (full.marks["stale"] & full.chosen).any()                 # 印の付いた会社を、持っている
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=full)
    trail = B._trail
    monkeypatch.setattr(B, "_trail", lambda d: {k: np.zeros_like(v) for k, v in trail(d).items()})
    monkeypatch.setattr(B, "_marks", lambda docs, days, pool, columns: {k: np.zeros(pool.shape, dtype=bool) for k in B.MARKS})
    bare = B.prepare(disc, texts.get, close, close, volume)
    assert not any(m.any() for m in bare.marks.values())
    for name in ("days", "score", "alt", "days_left", "chosen", "pool", "waiting"):
        assert np.array_equal(getattr(full, name), getattr(bare, name), equal_nan=True), name
    again, warned = B.check(disc, texts.get, close, close, volume, prep=bare)
    first = next(i for i, x in enumerate(lines) if x.startswith("読み違いの見張り"))                                   # ここから下が、足した行（読めない開示の無い世界）
    assert first > 10 and again[:first] == lines[:first] and warned == warns


def test_the_start_of_the_kept_texts_is_the_one_the_collector_uses():
    assert B.TEXT_FROM == load_script("agents_buyback_from").HISTORY_FROM == "2016-10-01"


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
    assert any("売買代金" in w and "./cfd agents buyback --fetch で取り直す" in w for w in warns)   # 出来高の表が古いときも（取り直すのは、この検証の控え）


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
    monkeypatch.setattr(B, "GO", "2026-12-20")                                      # 指令役の合図がある世界（無いときの止めは、下の試験）
    done = tmp_path / "P_DONE.json"
    done.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(P, "MARKER", done)                                          # 決算を選んでまたぐ検証が済んだ世界（まだのときの止めは、下の試験）
    monkeypatch.setattr(P, "RESULT", {})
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
    assert json.loads(B.MARKER.read_text(encoding="utf-8"))["go"] == "2026-12-20"   # どの合図で計算したかを、印に残す
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "1 回だけ" in str(stop.value)
    capsys.readouterr()
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))                       # 計算の後の点検は、もう計算のコマンドを言わない
    last = capsys.readouterr().out.rstrip().splitlines()[-1]
    assert "計算は、もう済んでいる（1 回だけ。動かし直さない" in last and "計算は ./cfd agents buyback（1 回だけ）" not in last
    monkeypatch.setattr(B, "MARKER", tmp_path / "none.json")
    monkeypatch.setattr(B, "RESULT", {"date": "2027-01-01"})
    with pytest.raises(SystemExit):
        m.cmd_buyback(args)                                                         # 別の機械でも、結果を書いた後は動かない


WAIT = ("自社株買いの検証: 指令役の「点検を見た。計算に進んでよい」が、まだ道具に書かれていない（docs/buyback.md 7 章）。計算しない。"
        "Mac では道具を書き換えない・待つ。今できるのは点検だけ: ./cfd agents buyback --check")


@pytest.mark.parametrize("go", [None, "", " ", "まだ", "None", "2026-12-9", "20261209", "2026-12-09 ", "２０２６-12-09", "2026-13-45", "2026-02-30", True, 20261209])
def test_tool_waits_for_the_commanders_go_ahead(tmp_path, monkeypatch, capsys, go):
    """⚠ が無くても、指令役が点検の数を見て合図（日付）を道具に書くまでは、計算しない（数字の読み取り方を直せるのは、値動きを見る前だけ）。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", go)
    for seen in (False, True):                                                      # --warnings-seen でも越えられない
        with pytest.raises(SystemExit) as stop:
            m.cmd_buyback(Namespace(**{**vars(args), "warnings_seen": seen}))
        assert str(stop.value) == WAIT and not B.MARKER.exists()
    capsys.readouterr()
    assert m.cmd_buyback(Namespace(**{**vars(args), "check": True})) is None        # 点検は、合図が無くてもできる
    said = capsys.readouterr().out
    last = said.rstrip().splitlines()[-1]
    assert "⚠ は無い。まだ計算しない" in last and "docs/buyback.md 7 章に書き写して push" in last and "指令役" in last and "./cfd agents buyback（1 回だけ）" not in said
    assert "例の文は、文書に書き写さない" in last and "「値段:」の行から" in last and "見出しの前まで（見出しが無ければ、この行の前まで）" in last
    assert "画面のまま利用者に見せる（⚠ が無くても" in last and "CLAUDE.md の「自社株買いの検証をして」の行" in last and "読み直す" in last   # 古い手順を覚えたままでも、ここで届く
    assert "「読めなかった開示の例」と、その下の「読み違いの疑いのある開示の例」は、画面のまま" in last                   # 例は 2 つの見出しで出る。どちらも、画面のまま見せる
    assert "書き写す範囲の行が、どれも、7 章のいちばん新しい Mac の記録と同じ数なら、書き写さずに、日付つきで「前の記録と同じ」と 1 行だけ書く" in last   # 同じ数を、何度も書き写さない
    assert "前の記録に無い行（「…の見張り」など）が 1 つでもあれば、全部書き写す" in last and "2026-12-15 に変わった" in last
    assert said.rstrip().splitlines()[-2] == "" and not B.MARKER.exists()           # 例の行の後ろに、1 行あけて言う


def test_the_check_names_the_calculation_only_after_the_go_ahead(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))
    last = capsys.readouterr().out.rstrip().splitlines()[-1]
    assert "⚠ は無い。計算は ./cfd agents buyback（1 回だけ）" in last and "利用者への確かめ" in last and "決算を選んでまたぐ検証が済んでいるか" in last
    monkeypatch.setattr(B, "check", lambda *a, **k: (["点検の行"], ["⚠ 見てほしい所"]))
    for go in ("2026-12-20", None):                                                 # ⚠ があれば、合図があっても無くても、指令役へ
        monkeypatch.setattr(B, "GO", go)
        m.cmd_buyback(Namespace(**{**vars(args), "check": True}))
        last = capsys.readouterr().out.rstrip().splitlines()[-1]
        assert "⚠ の行を、そのまま指令役に見せる（計算しない）" in last and "docs/buyback.md 7 章に書き写して push" in last and "1 回だけ" not in last
        assert "例の文は、文書に書き写さない" in last and "⚠ は無い" not in last and "画面のまま利用者に見せる" in last   # ⚠ のときも、数の行は文書に残す（例の文は残さない）


def test_without_the_go_ahead_the_tool_stops_before_reading_anything_but_the_check_still_runs(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", None)
    asked = []
    monkeypatch.setattr(m, "refresh_raw", lambda data, index, tickers, log=print: asked.append(len(tickers)))
    monkeypatch.setattr(m, "keep_awake", lambda: None)
    assert m.cmd_buyback(Namespace(**{**vars(args), "fetch": True})) is None        # 出来高の取り直し（手順の 1 つ目のコマンド）は、合図が無くても点検までする
    said = capsys.readouterr().out
    assert asked == [FIRMS] and "点検だけ" in said and "まだ計算しない" in said and not B.MARKER.exists()

    def never(*a, **k):
        raise AssertionError("合図が無いのに、読みに行った")

    monkeypatch.setattr(C, "load_disclosures", never)                               # 合図が無ければ、開示の一覧も HDD も値段も読まずに止まる
    monkeypatch.setattr(m, "prices", never)
    monkeypatch.setattr(m, "raw_prices", never)
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert str(stop.value) == WAIT and capsys.readouterr().out == "" and not B.MARKER.exists()


ORDER = ("自社株買いの検証: 決算を選んでまたぐ検証（通し番号 106〜108。docs/pre_earnings.md）が、まだ済んでいない"
         "（済んだ印 data/agents/P_DONE.json も、道具に書いた結果も無い）。通し番号の順のため、計算しない。"
         "利用者に伝える（決算の検証を、勝手に始めない）。今できるのは点検だけ: ./cfd agents buyback --check")


def test_the_tool_calculates_only_after_the_earnings_study(tmp_path, monkeypatch, capsys):
    """通し番号の順（決算を選んでまたぐ検証 106〜108 → J14 109）を、道具も見る。合図が早く入っても、決算の検証の印か結果が無ければ、何も読まずに止まる。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(P, "MARKER", tmp_path / "none.json")                        # 決算の検証は、まだ（印も、結果の記録も無い）
    order = ORDER.replace("data/agents/P_DONE.json", str(P.MARKER))
    for seen in (False, True):                                                      # --warnings-seen でも越えられない
        with pytest.raises(SystemExit) as stop:
            m.cmd_buyback(Namespace(**{**vars(args), "warnings_seen": seen}))
        assert str(stop.value) == order and not B.MARKER.exists()
    capsys.readouterr()
    assert m.cmd_buyback(Namespace(**{**vars(args), "check": True})) is None        # 点検は、決算の検証の前でもできる
    last = capsys.readouterr().out.rstrip().splitlines()[-1]
    assert last.startswith("点検だけ") and not B.MARKER.exists()
    assert "指令役の合図は入っているが、決算を選んでまたぐ検証（通し番号 106〜108）が、まだ済んでいないので、まだ計算しない（動かしても、道具が止まる）" in last   # 点検の最後の行も、道具の止めと同じことを言う
    assert "決算の検証を、勝手に始めない" in last and "計算は ./cfd agents buyback（1 回だけ）" not in last
    monkeypatch.setattr(B, "GO", None)                                              # 合図も無ければ、先に、合図が無いと言う
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert str(stop.value) == WAIT
    monkeypatch.setattr(B, "GO", "2026-12-20")

    def never(*a, **k):
        raise AssertionError("決算の検証がまだなのに、読みに行った")

    with monkeypatch.context() as mp:                                               # 開示の一覧も HDD も値段も読まずに止まる
        mp.setattr(C, "load_disclosures", never)
        mp.setattr(m, "prices", never)
        mp.setattr(m, "raw_prices", never)
        with pytest.raises(SystemExit) as stop:
            m.cmd_buyback(args)
        assert str(stop.value) == order and capsys.readouterr().out == ""
    monkeypatch.setattr(P, "RESULT", {"date": "2026-12-20"})                        # 別の機械でも: 結果を道具に書いた後は、印が無くても進む
    assert m.cmd_buyback(args).name == "buyback.md" and B.MARKER.exists()


def test_the_order_stop_names_the_earnings_study():
    assert P.MARKER.as_posix() in ORDER and f"{P.TRIALS - 2}〜{P.TRIALS}" in ORDER   # 止めの言う印と番号は、決算の検証の道具のもの
    assert B.TRIALS == P.TRIALS + 1                                                 # 通し番号の順: 決算の検証（106〜108）→ J14（109）
    assert P.TRIALS == 103 + 2 + 3                                                  # 103 個の後に、オプションの情報の 2 つ（docs/option_vol.md）と、決算の 3 つ


def test_the_closing_line_in_the_state_the_mac_is_in_now(tmp_path, monkeypatch, capsys):
    """合図も無く、決算の検証もまだ（2026-12-11 の Mac）: 点検は動き、最後の行は「合図が、まだ」と言う（「合図は入っているが」とは言わない）。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", None)
    monkeypatch.setattr(P, "MARKER", tmp_path / "none.json")
    assert m.cmd_buyback(Namespace(**{**vars(args), "check": True})) is None
    last = capsys.readouterr().out.rstrip().splitlines()[-1]
    assert "⚠ は無い。まだ計算しない: 「値段:」の行から" in last and "計算は、指令役の合図が道具に入った後だけ" in last
    assert "合図は入っているが" not in last and "計算は ./cfd agents buyback（1 回だけ）" not in last
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert str(stop.value) == WAIT                                                   # 計算のコマンドは、先に、合図が無いと言う


def test_the_tool_calculates_only_when_every_condition_holds(tmp_path, monkeypatch, capsys):
    """止めの組み合わせを全部（256 通り）: 計算に進むのは、合図があり・決算の検証が済み・まだ計算していなくて・⚠ が無い（か --warnings-seen）ときだけ。

    点検は、どの組み合わせでも最後の行まで動き、最後の行は、その組み合わせの言葉を言う（⚠ → 済み → 合図がまだ → 決算の検証がまだ → 計算できる、の順）。
    """
    m, args = tool_world(tmp_path, monkeypatch)
    real_prepare, real_check, kept, extra = B.prepare, B.check, {}, []

    class Ran(Exception):
        pass

    def prepare(*a, **k):                                                            # 作り物の世界は、1 度だけ読む
        if "prep" not in kept:
            kept["prep"] = real_prepare(*a, **k)
        return kept["prep"]

    def check(*a, **k):
        if "check" not in kept:
            kept["check"] = real_check(*a, **k)
        return list(kept["check"][0]), [*kept["check"][1], *extra]

    def study(*a, **k):
        raise Ran

    monkeypatch.setattr(B, "prepare", prepare)
    monkeypatch.setattr(B, "check", check)
    monkeypatch.setattr(B, "study", study)
    yes, no = tmp_path / "yes.json", tmp_path / "no.json"
    yes.write_text("{}", encoding="utf-8")
    ran = 0
    for go, p_mark, p_res, b_mark, b_res, warn, seen, only in itertools.product((None, "2026-12-20"), (yes, no), ({}, {"date": "2026-12-15"}), (yes, no), ({}, {"date": "2027-01-01"}),
                                                                            (False, True), (False, True), (False, True)):
        with monkeypatch.context() as mp:
            for module, name, value in ((B, "GO", go), (P, "MARKER", p_mark), (P, "RESULT", p_res), (B, "MARKER", b_mark), (B, "RESULT", b_res)):
                mp.setattr(module, name, value)
            extra[:] = ["⚠ 見てほしい所"] if warn else []
            state = (go, p_mark.name, p_res, b_mark.name, b_res, warn, seen, only)
            earnings, done = bool(p_mark is yes or p_res), bool(b_mark is yes or b_res)
            allowed = bool(go) and earnings and not done and (seen or not warn) and not only
            try:
                got = m.cmd_buyback(Namespace(**{**vars(args), "check": only, "warnings_seen": seen}))
                assert only and got is None, state
                last = capsys.readouterr().out.rstrip().splitlines()[-1]
                want = ("⚠ の行を、そのまま指令役に見せる" if warn else "計算は、もう済んでいる" if done else "まだ計算しない: 「値段:」" if not go
                        else "指令役の合図は入っているが" if not earnings else "計算は ./cfd agents buyback（1 回だけ）。その前に")
                assert last.startswith("点検だけ") and want in last, state
                assert last.count("buyback_check.txt") >= 1 and str(Path(args.out)) in last, state   # どの形でも、控えのファイルの場所を言う（無ければ、道具が古い、と見分けられる）
                assert ("計算は、もう済んでいる" in last) == done, state               # ⚠ の残る点検でも、計算が済んでいれば、そう言う
            except Ran:
                assert allowed, state
                ran += 1
            except SystemExit:
                assert not only and not allowed, state
            capsys.readouterr()
            assert not no.exists(), state                                            # 印は、どの組み合わせでも書かれない（計算は、上の study で止めてある）
    assert ran == 3 * 3                                                              # 決算の検証が済んだ 3 通り（印・結果・両方）× ⚠ と --warnings-seen の 3 通り（⚠ なし 2・⚠ を見た 1）


def test_what_goes_into_the_document_ends_before_the_examples(tmp_path, monkeypatch, capsys):
    """書き写す範囲（「値段:」の行から、例の見出しの前まで）に、数の行と ⚠ は全部入り、例の文は 1 行も入らない。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", None)
    disc = pd.read_csv(Path(args.root) / "ir" / "disclosures.csv", dtype=str, keep_default_na=False)
    picked = disc[disc["title"] == STATUS].iloc[[3, 40, 90]]
    for r in picked.itertuples(index=False):
        C.text_path(Path(args.root) / "ir", r).write_text("作り物の読めない文です。数字の表は画像です。", encoding="utf-8")
    real = B.check

    def with_a_warning(*a, **k):                                                     # 本物の点検の行に、⚠ を 1 つ足す
        lines, warns = real(*a, **k)
        return lines, [*warns, "⚠ 見てほしい所"]

    monkeypatch.setattr(B, "check", with_a_warning)
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))
    said = capsys.readouterr().out.splitlines()
    at = {key: [i for i, x in enumerate(said) if x.startswith(key) or (key == "作り物の読めない文" and key in x)]
          for key in ("値段:", "⚠ 見てほしい所", "読めなかった数／開示の数", "読めなかった開示の内わけ", "作り物の読めない文", "点検だけ")}
    heads = [i for i, x in enumerate(said) if x.startswith("読めなかった開示の例（")]
    assert len(heads) == 1 and len(at["値段:"]) == 1 and len(at["作り物の読めない文"]) == 3 and len(at["点検だけ"]) == 1
    assert len(at["⚠ 見てほしい所"]) == 1 and len(at["読めなかった開示の内わけ"]) == 1 and len(at["読めなかった数／開示の数"]) == 2   # ⚠ も、内わけも、年ごとの 2 行も、画面に出る
    head = heads[0]
    assert at["値段:"][0] < min(at["読めなかった開示の内わけ"] + at["読めなかった数／開示の数"] + at["⚠ 見てほしい所"]) and max(at["読めなかった開示の内わけ"] + at["読めなかった数／開示の数"] + at["⚠ 見てほしい所"]) < head
    assert head < min(at["作り物の読めない文"]) and max(at["作り物の読めない文"]) < at["点検だけ"][0] == len(said) - 1
    before = "\n".join(said[:head])
    assert not any(d in before for d in picked["id"]) and STATUS not in before and "作り物" not in before   # 見出しの前には、番号も題名も本文も出ない
    assert "利用者には、画面のまま見せる" in said[head] and "文書には書き写さない・コミットしない" in said[head]
    assert "「読めなかった開示の例」の見出しの前まで" in said[-1]                    # 最後の 1 行が言う見出しの言葉は、実際の見出しと同じ
    files = list(Path(args.out).glob("*/buyback_examples.txt"))                      # 例は、ファイルにも書く（画面が長くて途中で切れても、読めるように。output/ はコミットしない）
    why = "受け取った出力は、途中で切れたり、まん中が省かれたりする"                  # 長い出力は、終わりだけでなく、まん中が省かれて届く: 欠けたかどうかを見分けさせずに、いつもファイルから
    assert len(files) == 1 and f"同じものを {files[0]} に書いた: 利用者に見せるときは、いつも、そのファイルを読んで見せる（{why}）" in said[head]
    assert f"見せるのは、いつも、同じものを書いたファイル {files[0]} から" in said[-1]
    assert files[0].read_text(encoding="utf-8") == "\n".join(said[head:-2]) + "\n"   # 画面の例と、1 字も違わない（見出しから、最後の例まで）
    kept = list(Path(args.out).glob("*/buyback_check.txt"))                          # 書き写す行も、ファイルに書く（数の行が省かれて届いても、欠けずに書き写せるように）
    assert len(kept) == 1 and kept[0].parent == files[0].parent and [q.name for q in Path(args.out).iterdir()] == [kept[0].parent.name]   # 控えの置き場所は、1 つだけ
    assert f"書き写すのは、いつも、同じ行を書いたファイル {kept[0]} から: {why}" in said[-1]
    assert said[head - 1] == "" and kept[0].read_text(encoding="utf-8") == "\n".join(said[at["値段:"][0]:head - 1]) + "\n"   # 「値段:」の行から、例の見出しの前まで（⚠ も）と、1 字も違わない
    assert said[-1].index(str(kept[0])) < said[-1].index(str(files[0]))              # 最後の行は、書き写す行のファイルを先に言う
    assert not any(q.suffix == ".md" for q in Path(args.out).rglob("*"))             # 報告（計算の結果）は、作っていない


def test_suspect_readings_are_shown_only_below_the_heading(tmp_path, monkeypatch, capsys):
    """読めなかった開示が 1 つも無くても、読み違いの疑いの例は、見出しの後ろにだけ出る（文書に書き写す範囲には、番号も題名も本文も入らない）。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", None)
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))
    said = capsys.readouterr().out.splitlines()
    heads = [i for i, x in enumerate(said) if x.startswith("読めなかった開示の例（")]
    odd = [i for i, x in enumerate(said) if x.startswith("- 読み違いの疑い（")]
    watch = [i for i, x in enumerate(said) if x.startswith(("読み違いの見張り", "状態の見張り"))]
    assert len(heads) == 1 and 1 <= len(odd) <= B.ODD_SHOWN and len(watch) == 2     # 見張りの数の行は、書き写す範囲に入る
    assert sum(x.startswith("読み違いの疑いのある開示の例（") for x in said) == 1 and max(watch) < heads[0] < min(odd) and max(odd) < len(said) - 1
    assert said[heads[0] + 1] == "- （読めなかった開示は無い）"
    before = "\n".join(said[:heads[0]])
    assert DECIDE not in before and "取得し得る株式の総数" not in before and not re.search(r"\br\d{5}\b", before)
    assert said[min(odd) - 1].startswith("読み違いの疑いのある開示の例（") and "文書には書き写さない・コミットしない" in said[min(odd) - 1]
    assert said[-1].startswith("点検だけ") and "「読み違いの疑いのある開示の例」" in said[-1]                          # 最後の 1 行が言う見出しの言葉は、実際の見出しと同じ


@pytest.mark.parametrize("warn", [False, True])
def test_the_lines_to_copy_are_kept_in_a_file_even_without_examples(tmp_path, monkeypatch, capsys, warn):
    """例が 1 つも無い回も（⚠ のある回も）、書き写す行のファイルは書く。例のファイルは、作らない・言わない: 同じ分のうちに動かした前の回の例も、残さない。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "GO", None)

    class Clock(m.datetime):                                                         # 2 回とも、同じ分（同じ置き場所）に書かせる
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 15, 10, 0)

    monkeypatch.setattr(m, "datetime", Clock)
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))                        # 1 回目: 例がある
    capsys.readouterr()
    place = Path(args.out) / "20261215-1000"
    assert (place / "buyback_examples.txt").exists() and (place / "buyback_check.txt").exists()
    real = B.check
    monkeypatch.setattr(B, "check", lambda *a, **k: (real(*a, **k)[0], ["⚠ 見てほしい所"] if warn else []))
    monkeypatch.setattr(B, "examples", lambda prep: [])
    monkeypatch.setattr(B, "suspects", lambda prep: [])
    m.cmd_buyback(Namespace(**{**vars(args), "check": True}))                        # 2 回目: 例が 1 つも無い
    said = capsys.readouterr().out.splitlines()
    first = [i for i, x in enumerate(said) if x.startswith("値段:")]
    assert len(first) == 1 and said[-1].startswith("点検だけ") and said[-2] == "" and ("⚠ の行を、そのまま指令役に見せる" in said[-1]) == warn
    assert (place / "buyback_check.txt").read_text(encoding="utf-8") == "\n".join(said[first[0]:-2]) + "\n"   # 見出しが無ければ、最後の行の前まで（⚠ も入る）
    assert (said[-3] == "⚠ 見てほしい所") == warn
    assert f"書き写すのは、いつも、同じ行を書いたファイル {place / 'buyback_check.txt'} から" in said[-1]
    assert not (place / "buyback_examples.txt").exists() and "buyback_examples.txt" not in said[-1] and not any(x.startswith("読めなかった開示の例（") for x in said)
    assert "例は 1 件も無い（例のファイルは無い。利用者には「例は 1 件も無い」と伝える）" in said[-1]


def test_tool_does_not_calculate_while_a_warning_stands(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "check", lambda *a, **k: (["点検の行"], ["⚠ 見てほしい所"]))
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "⚠ 見てほしい所" in str(stop.value) and "指令役" in str(stop.value) and not B.MARKER.exists()
    said = capsys.readouterr().out                                                   # 点検だけではない回（計算の側の道）は、控えのファイルを書かない・言わない（1 回だけの計算の道を、変えない）
    assert not list(Path(args.out).rglob("buyback_*.txt")) and "buyback_" not in said and "読めなかった開示の例（" in said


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
    assert "今ある出来高の表は消さない" not in str(stop.value) and "古い銘柄だけを取り直す" in str(stop.value)   # この検証の控えは、古い銘柄を消して取り直す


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



# --------------------------------------------------------------------------- わざと壊す確かめ（2026-12-11・12）で見つかった、試験の穴をふさぐ
def test_the_place_of_the_period_is_the_place_of_the_end_that_was_kept_wherever_it_stands():
    """残した終わりの日を読んだ場所は、最後の「期間」とは限らない（決議の期間が先・その月の期間が後の開示）。同じ日が 2 度あれば、後ろのほう。"""
    text = frame(period="2024年5月13日～2024年10月31日") + " " + "あ" * 200 + " 取得期間 2024年6月1日～2024年6月30日"
    f, clean = B.read(STATUS, text), B.tidy(text)
    assert f.end == date(2024, 10, 31) and f.at["end"] == clean.find("取得期間") and clean[f.at["end"]:].startswith("取得期間2024年5月13日")
    twice = "取得期間 2024年5月13日～2024年10月31日 " + "あ" * 200 + " 取得期間 2024年5月13日～2024年10月31日"
    f, clean = B.read(DECIDE, twice), B.tidy(twice)
    assert f.end == date(2024, 10, 31) and f.at["end"] == clean.rfind("取得期間") > 0


def test_a_swap_by_a_notice_with_no_time_does_not_stop_the_check():
    """日時の読めない開示が、途中の枠を置き替えても、点検は止まらない（「数日で終わる」には数えない）。同じ会社の、日時の無い 2 つ目の開示で確かめる。"""
    _, t, close, volume = flat()
    rows = [("a1", "", t[0], DECIDE, frame()), ("a2", "", t[0], OTHER, frame(period="2024年8月5日～2024年8月6日"))]
    disc, texts = table(rows)
    docs = B.prepare(disc, texts.get, close, close, volume).docs.set_index("id")
    assert bool(docs.loc["a2", "swapped"]) and not docs.loc["a2", "swapped_past"] and not docs.loc["a1", "swapped"]


def test_the_example_of_a_lone_running_total_also_shows_where_the_month_should_be():
    """累計だけを読めた開示の例は、累計を読んだ場所だけでなく、その月の分のありそうな所（離れていても）も見せる。"""
    _, t, close, volume = flat()
    text = "当月に取得した株式は、別表のとおりです。" + PAD + " 決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円"
    rows = [("e0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[0], STATUS, text)]
    disc, texts = table(rows)
    sums = [s for s in B.suspects(B.prepare(disc, texts.get, close, close, volume)) if s.startswith("読み違いの疑い（累計だけを読めた）")]
    assert len(sums) == 1 and "e1" in sums[0] and "別表のとおり" in sums[0] and "750,000,000円" in sums[0] and " … " in sums[0]


def test_another_companys_notice_shows_every_place_that_was_read():
    """題名の疑いの例は、枠だけでなく、期間を読んだ場所も見せる（枠から離れて書いてあっても）。"""
    _, t, close, volume = flat()
    text = "買付予定数 4,000,000株 " + "これは作り物の説明の文です。" * 20 + " 買付け等の期間 2024年6月3日から2024年7月26日まで"
    rows = [("a0", "2024-05-10 15:30:00", t[0], "Ａ社による自己株式の公開買付けへの応募に関するお知らせ", text)]
    disc, texts = table(rows)
    other = [s for s in B.suspects(B.prepare(disc, texts.get, close, close, volume)) if s.startswith("題名の疑い（ほかの会社の自社株買いかもしれない）")]
    assert len(other) == 1 and "買付予定数4,000,000株" in other[0] and "2024年7月26日" in other[0] and " … " in other[0]


def test_an_end_that_starts_the_next_frame_is_told_apart_from_an_end_with_no_frame_before():
    """終わりの開示なのに枠が残った: その前に枠があった場合（終わりと次の決議を 1 つの開示で知らせた）は、「その前に枠が無かった」に数えない。例は、残った枠の数字のあたり。"""
    _, t, close, volume = flat()
    title = "自己株式の取得終了及び消却並びに自己株式取得に係る事項の決定に関するお知らせ"
    rows = [("k0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("k1", "2024-06-04 15:30:00", t[0], STATUS, notice(4e8, 4e8)),
            ("k2", "2024-07-10 15:30:00", t[0], title, notice(6e8, 1e9) + " 上記の取得をもちまして、自己株式の取得を終了いたしました。" + NEXT)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["reborn"], seen["reborn_empty"], seen["reborn_cancel"]) == (1, 0, 1) and (seen["wrong_end"], seen["ended_by_text"]) == (0, 0)
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert "終わりの開示なのに、枠が残った 1 回（その前に枠が無かった 0 回・題名に「消却」1 回）" in next(x for x in lines if x.startswith("状態の見張り"))
    born = [s for s in B.suspects(prep) if s.startswith("状態の疑い（終わりの開示なのに、枠が残った）")]
    assert len(born) == 1 and "k2" in born[0] and "5,000,000,000円" in born[0]


def test_each_count_of_the_watch_stands_under_its_own_name():
    """2 つ並べて見せる数は、どちらがどちらかを取り違えない（片方だけが 0 でない世界で確かめる）。"""
    _, t, close, volume = flat()
    first, second = "2023年11月13日～2024年4月30日", "2024年5月1日～2024年10月31日"
    last = notice(4e8, 25e8, end="2024年4月30日", own="2024年4月1日～2024年4月30日", since="2023年11月13日")
    gone = notice(4e8, 29e8, end="2024年5月31日", own="2024年5月1日～2024年5月31日", since="2024年1月15日") + " 自己株式の取得を終了いたしました"
    rows = [("a0", "2023-11-10 15:30:00", t[0], DECIDE, frame(period=first)), ("a1", "2024-04-26 15:30:00", t[0], DECIDE, frame(cap=5e9, period=second)),
            ("a2", "2024-05-01 15:30:00", t[0], FINISH, last),                                                    # 前の枠の終わりの開示で、次の枠が消える（期間の違う終わり）
            ("f0", "2024-05-10 15:30:00", t[1], DECIDE, frame(period="2024年5月13日～2026年3月31日")),              # 期間の終わりが、1 年より先
            ("c0", "2024-01-12 15:30:00", t[2], DECIDE, frame(period="2024年1月15日～2024年5月31日")),
            ("c1", "2024-07-10 15:30:00", t[2], FINISH, gone),                                                   # 終わりの開示: 期間の終わりが 40 日前でも、数えない
            ("d0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("d1", "2024-11-08 15:30:00", t[3], STATUS, notice(3e8, 3e8)),   # 期間の終わりの 8 日後の開示: 数えない
            ("e0", "2024-05-10 15:30:00", t[4], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[4], STATUS, notice(3e8, 35e8)),   # 累計 > 枠
            ("g0", "2024-05-10 15:30:00", t[5], DECIDE, frame()),
            ("g1", "2024-06-03 15:30:00", t[5], OTHER, frame(cap=1e9, period="2024年6月4日～2024年9月30日")),      # 途中の枠を置き替える。新しい期間は、4 か月先まで
            ("h0", "2024-05-10 15:30:00", t[6], "Ａ社による自己株式の公開買付けへの応募に関するお知らせ", PAD + " 買付予定数 4,000,000株 買付け等の期間 2024年6月3日から2024年7月26日まで"),
            ("h1", "2024-05-20 15:30:00", t[6], "連結子会社による自己株式取得に係る事項の決定に関するお知らせ", frame())]   # 同じ会社の 2 つ目
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["wrong_end"], seen["older_frame"]) == (1, 0) and (seen["end_past"], seen["end_far"]) == (0, 1)
    assert (seen["odd_over"], seen["odd_month"]) == (1, 0) and (seen["swapped"], seen["swapped_past"]) == (1, 0) and seen["alien"] == (2, 1)
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    state = next(x for x in lines if x.startswith("状態の見張り"))
    assert "期間の違う終わりの開示で、枠を終わらせた 1 回・持っている枠より前に終わる期間の開示が、枠の大きさを書き替えた 0 回" in state
    assert "別の期間の枠に置き替えた 1 回（うち、新しい期間が、開示の日から 5 日のうちに終わる 0 回）" in state
    assert "31 日を超えて前（終わりの開示を除く）0 件・366 日を超えて先 1 件" in next(x for x in lines if x.startswith("読み違いの見張り"))
    assert ("累計が枠より大きい 1 件（決議 0・取得状況 1・ほか 0）・その月の分が累計より大きい 0 件（決議 0・取得状況 0・ほか 0）"
            in next(x for x in lines if x.startswith("買った分の読み方の見張り")))
    assert "数字を読めた開示 2 件（1 社）" in next(x for x in lines if x.startswith("題名の見張り"))


def test_the_counts_of_the_first_year_are_not_mixed_up_with_the_whole():
    """「残りが大きく見えすぎているかもしれない会社」の行の 4 つの数（延べ・持つ会社・2017 年までの延べ・持つ会社）と、点数のある会社・持つ会社の数を、取り違えない。"""
    _, t, close, volume = flat(start="2016-10-03", end="2018-06-29")
    period = "2017年5月15日～2018年4月27日"
    rows = [(f"r{k}", "2017-05-10 15:30:00", t[k], DECIDE, frame(cap=6e9 if k == 0 else 3e9, period=period)) for k in range(8)]
    rows += [(f"s{k}", "2017-06-05 15:30:00", t[k], STATUS, notice(3e8, 3e8, end="2018年4月27日", own="2017年5月15日～2017年5月31日", since="2017年5月15日")) for k in range(3, 8)]
    disc, texts = table(rows)                                                        # t[0]〜t[2] は、取得状況が 1 つも無い（買った分が 0 のまま）
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    first = np.array([d.year <= 2017 for d in prep.index[prep.days]])
    stale, chosen, pool = prep.marks["stale"], prep.chosen, prep.pool
    want = (int(stale.sum()), int((stale & chosen).sum()), int(stale[first].sum()), int((stale & chosen)[first].sum()))
    whole = (int(pool.sum()), int(chosen.sum()), int(pool[first].sum()), int(chosen[first].sum()))
    assert len(set(want)) == 4 and len(set(whole)) == 4 and 0 not in want                # 4 つとも違う数の世界（取り違えれば、分かる）
    assert seen["held"]["stale"] == want and seen["early"] == whole[2:] and (seen["stale"], seen["stale_chosen"]) == want[:2]
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("残りが大きく見えすぎているかもしれない会社"))
    assert f"点数のある 延べ {whole[0]:,} 社（持つ会社 延べ {whole[1]:,} 社）のうち、①枠ができて 30 営業日を過ぎても、買った分が 0 のまま 延べ {want[0]:,} 社（持つ会社では {want[1]:,} 社）" in line
    assert f"うち、2017 年までの月（点数のある 延べ {whole[2]:,} 社・持つ会社 延べ {whole[3]:,} 社）では、① {want[2]:,} 社（持つ会社 {want[3]:,} 社）・② 0 社" in line


def test_a_remainder_longer_than_a_year_on_the_last_two_days_is_counted():
    """取得期間の残りが 1 年を超える会社のうち、最後の 2 回の入れ替えの日のものを数える（値段の表より先の日は、暦の平日で数えるので、長めに出る）。"""
    _, t, close, volume = flat()                                                     # 値段の表は 2025-06-30 まで
    rows = [("a0", "2025-04-10 15:30:00", t[0], DECIDE, frame(period="2025年4月14日～2026年12月31日")),
            ("b0", "2025-05-12 15:30:00", t[1], DECIDE, frame(period="2025年5月13日～2026年12月31日"))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    longest = len(pd.bdate_range("2025-05-01", "2026-12-31"))                         # 2025-04 の末の日の後、期間の終わりまで
    assert (seen["long_last"], seen["long_max"]) == (4, longest) and B.reading(prep)["long"] == 5      # a0 は 4・5・6 月の末、b0 は 5・6 月の末。最後の 2 回は 5・6 月
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("ありえない値の中身"))
    assert f"いちばん長いもの {longest:,} 営業日" in line and "最後の 2 回の入れ替えの日のもの 4 社" in line


def test_the_marks_look_at_the_same_notice_as_the_score():
    """月の終わりの印は、点数と同じ開示（その日の 13:00 までに出ていた、いちばん新しいもの）を見る。枠の始まりの印は、後の開示が別の題名でも、枠が続く間は残る。"""
    _, t, close, volume = flat()
    child = "連結子会社による自己株式取得に係る事項の決定に関するお知らせ"
    rows = [("x0", "2024-04-10 15:30:00", t[0], DECIDE, frame()), ("x1", "2024-05-30 15:30:00", t[0], STATUS, notice(3e8, 3e8)),   # 5 月の末の日の前の日の 15:30 ＝ 5 月の末の日の判断に入る
            ("y0", "2024-04-10 15:30:00", t[1], DECIDE, frame()),                                                            # 取得状況が 1 つも無い
            ("z0", "2024-05-10 15:30:00", t[2], child, frame()), ("z1", "2024-06-04 15:30:00", t[2], STATUS, notice(3e8, 3e8))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    where = {k: {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, mark) if row.any()} for k, mark in prep.marks.items()}
    may = months.index("2024-05")
    assert prep.docs.set_index("id").loc["x1", "pos"] == prep.days[may] and prep.score[may, 0] < prep.score[may, 1]   # 点数は、x1 の買った分を引いた残りで作ってある
    assert where["stale"] == {m: [t[1]] for m in ("2024-05", "2024-06", "2024-07", "2024-08", "2024-09")}            # t[0] は、5 月の末には、もう買った分がある
    assert where["alien"] == {m: [t[2]] for m in ("2024-05", "2024-06", "2024-07", "2024-08", "2024-09")}            # 子会社の題名の開示から始まった枠は、次の月の取得状況の後も、同じ枠


def test_what_follows_an_end_by_words_counts_only_if_it_is_soon_and_has_purchases():
    """本文の言い方だけの終わりの後: 30 営業日より後の開示・買った分の無い開示は、「続いた」に数えない。終わった枠の始まり直しも、30 営業日のうちだけ。"""
    _, t, close, volume = flat()
    note = " （注）上限に達した時点で、取得を終了いたします"
    got = "取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円 取得期間 2024年5月13日～2024年10月31日"
    rows = [("m0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("m1", "2024-06-04 15:30:00", t[0], STATUS, notice(3e8, 3e8) + note),
            ("m2", "2024-08-02 15:30:00", t[0], STATUS, notice(3e8, 6e8)),              # 42 営業日の後: 続いたとも、始まり直したとも、数えない
            ("n0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("n1", "2024-06-04 15:30:00", t[1], STATUS, got + note),
            ("n2", "2024-06-10 15:30:00", t[1], STATUS, frame()),                       # 買った分の無い、同じ期間の枠: 続いたとは数えない（始まり直しには数える）
            ("p0", "2024-05-10 15:30:00", t[2], DECIDE, frame()),
            ("p1", "2024-07-10 15:30:00", t[2], "自己株式の買付終了に関するお知らせ", notice(4e8, 29e8))]   # 題名の「買付終了」で終わる: 「本文の言い方だけ」には数えない
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    docs = prep.docs.set_index("id")
    assert docs.loc["m2", "pos"] - docs.loc["m1", "pos"] > B.SOON >= docs.loc["n2", "pos"] - docs.loc["n1", "pos"]
    seen = B.watch(prep)
    assert (seen["ended_by_text"], seen["went_on"], seen["reopened"]) == (2, 0, 1) and bool(docs.loc["n2", "reopened"])
    assert docs.loc["p1", "facts"].finished and B.replay([docs.loc["p0", "facts"], docs.loc["p1", "facts"]]) is None   # p1 は、題名で終わりと読めて、枠を終わらせている
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert "本文の言い方だけで「終わり」と読んだ 2 回（うち、30 営業日のうちに、同じ期間の枠で買った分の開示が続いた 0 回）" in next(x for x in lines if x.startswith("状態の見張り"))


def test_an_end_by_words_with_no_frame_before_does_not_stop_the_check():
    """枠の無い会社の開示に、「終わり」の言い方があっても、点検は止まらない（「本文の言い方だけの終わり」には数えない）。"""
    _, t, close, volume = flat()
    got = "取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円 取得期間 2024年5月13日～2024年10月31日"
    disc, texts = table([("a1", "2024-06-04 15:30:00", t[0], STATUS, got + " （注）上限に達した時点で、取得を終了いたします")])
    prep = B.prepare(disc, texts.get, close, close, volume)
    assert B.read(STATUS, texts["a1"]).finished and B.watch(prep)["ended_by_text"] == 0 and not prep.pool.any()


def test_the_watch_and_the_suspects_count_only_notices_from_the_time_the_texts_were_kept():
    """見張りの数と、読み違いの疑いの例は、本文を取ってある期間の開示だけ（それより前の開示に本文があっても）。本文の無い開示には、手がかりを付けない。"""
    _, t, close, volume = flat(start="2016-08-01", end="2017-06-30")
    rows = [("x9", "2016-09-01 15:30:00", t[0], DECIDE, frame(cap=23e9, shares=3, period="2016年9月5日～2017年2月28日")),   # 枠が小さすぎて、金額 ÷ 株数もかけ離れている。ただし、期間より前
            ("n1", "2016-11-01 15:30:00", t[1], DECIDE, None)]                                                         # 本文が無い
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    assert bool(prep.docs.set_index("id").loc["x9", "tiny"]) and prep.docs.set_index("id").loc["x9", "ratio"] > B.NEAR[1]
    seen = B.watch(prep)
    assert (seen["both"], seen["far"], seen["tiny"]) == (0, 0, 0) and B.suspects(prep) == []
    assert seen["spread"]["決議"] == (1, 1, 1, 0, 0) and seen["clues"] == {}


def test_the_suspects_are_picked_across_the_whole_period():
    """読み違いの疑いの例は、始めの 5 件ではなく、古い順に並べて、始めから終わりまで散らばるように選ぶ。"""
    _, t, close, volume = flat()
    rows = [(f"n{k}", f"2024-{3 + k:02d}-11 15:30:00", t[k], DECIDE, frame(cap=23e9, shares=1_200_000)) for k in range(8)]
    disc, texts = table(rows)
    odd = [s.split(": ")[1].split("「")[0] for s in B.suspects(B.prepare(disc, texts.get, close, close, volume)) if s.startswith("読み違いの疑い（金額 ÷ 株数が、値段の")]
    assert len(odd) == B.ODD_SHOWN == 5 and odd[0] == "n0" and odd[-1] == "n7" and odd == sorted(odd)


def test_after_the_calculation_the_tool_says_so_before_anything_else(tmp_path, monkeypatch):
    """計算が済んだ後は、合図や決算の検証の印が見えなくても、まず「もう計算した」と言う。"""
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(B, "RESULT", {"date": "2027-01-01"})
    monkeypatch.setattr(B, "GO", None)
    monkeypatch.setattr(P, "MARKER", tmp_path / "none.json")
    with pytest.raises(SystemExit) as stop:
        m.cmd_buyback(args)
    assert "もう計算した" in str(stop.value)


def test_the_example_of_a_running_total_is_not_cut_short_when_the_total_stands_inside_the_month_part():
    """累計を読んだ場所が、その月の分のあたり（EXCERPT 字）の中にあるとき、例は、その EXCERPT 字をそのまま見せる（短く切らない）。"""
    text = "あ" * 100 + "当月に取得した株式は、別表のとおりです。決議日以降の累計 取得した株式の総数 300,000株 株式の取得価額の総額 750,000,000円" + "い" * 300
    f, clean = B.read(STATUS, text), B.tidy(text)
    k = clean.find("取得した") - B.LEAD
    assert k > 0 and k < f.at["cum_shares"] - B.LEAD and f.at["cum_yen"] + B.SPOT < k + B.EXCERPT       # 累計のあたりは、丸ごと、その月の分のあたりの中
    assert B._month_and_total(f, clean) == clean[k:k + B.EXCERPT]


def test_the_watch_also_looks_at_the_share_side_and_leaves_out_what_it_should():
    """見張りの条件の、もう片方: 株数だけの枠を超えた累計・株数だけの累計が減る・金額の小さすぎる枠・株数の枠だけが違う開示。数えないもの: 0 株・株数だけの枠の「金額は 0 のまま」・
    決議の開示での始まり直し・取得状況ではない読めない開示・累計を読めた開示から始まった枠。"""
    _, t, close, volume = flat(firms=10)
    only = "取得し得る株式の総数 1,000,000株（上限） 取得期間 2024年5月13日～2024年10月31日"                                  # 株数だけの枠
    rows = [("s0", "2024-05-10 15:30:00", t[0], DECIDE, only), ("s1", "2024-06-04 15:30:00", t[0], STATUS, PAD + " 取得した株式の総数 1,400,000株"),   # 株数の累計が、株数の枠を超える
            ("u0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("u1", "2024-06-04 15:30:00", t[1], STATUS, PAD + " 累計 取得した株式の総数 300,000株"),
            ("u2", "2024-07-02 15:30:00", t[1], STATUS, PAD + " 累計 取得した株式の総数 200,000株"),                       # 株数の累計だけが減る
            ("v0", "2024-05-10 15:30:00", t[2], DECIDE, "株式の取得価額の総額 500,000円（上限） 取得期間 2024年5月13日～2024年10月31日"),   # 金額の枠が 100 万円より小さい
            ("w0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("w1", "2024-06-04 15:30:00", t[3], STATUS, PAD + " 取得した株式の総数 0株 株式の取得価額の総額 0円"),   # 0 株は「少ない」に数えない
            ("x0", "2024-05-10 15:30:00", t[4], DECIDE, only),
            ("x1", "2024-06-04 15:30:00", t[4], STATUS, "取得した株式の総数 10,000株 取得し得る株式の総数 500,000株（上限） 取得期間 2024年4月1日～2024年4月30日"),   # 前に終わる期間の開示が、株数の枠だけを書き替える
            ("y0", "2024-05-10 15:30:00", t[5], DECIDE, only), ("y1", "2024-06-04 15:30:00", t[5], STATUS, PAD + " 取得した株式の総数 100,000株"),   # 株数だけの枠: 「金額は 0 のまま」とは数えない
            ("z0", "2024-05-10 15:30:00", t[6], OTHER, frame()),                                                         # 決議ではない、買った分の無い開示から始まった枠（③）
            ("z1", "2024-06-04 15:30:00", t[6], OTHER, "明日の朝、立会外買付取引で買付けます。" + PAD),                       # 取得状況ではない、読めない開示（④ に数えない）
            ("q1", "2024-06-04 15:30:00", t[7], STATUS, notice(3e8, 9e8)),                                               # 累計を読めた開示から始まった枠（③ に数えない）
            ("r0", "2024-05-10 15:30:00", t[8], DECIDE, frame()), ("r1", "2024-06-10 15:30:00", t[8], FINISH, notice(4e8, 29e8)),
            ("r2", "2024-06-20 15:30:00", t[8], DECIDE, frame()),                                                        # 終わりの後の、同じ期間の決議: 始まり直しに数えない
            ("o0", "2024-06-04 15:30:00", t[9], OTHER, PAD + " 累計 取得した株式の総数 300,000株")]                        # 取得状況ではない開示: 「累計だけ」「株数だけ」に数えない
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["over"], seen["shrank"], seen["tiny"], seen["few"], seen["older_frame"], seen["reopened"]) == (1, 1, 1, 0, 1, 0)
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert "枠が小さすぎる（1,000 株より少ない・100 万円より少ない）1 件・違う「上限」の金額が 2 つ以上ある 0 件" in next(x for x in lines if x.startswith("読み違いの見張り"))
    assert (seen["cum_only"], seen["shares_only"]) == (2, 5) and not any("o0" in x for x in B.suspects(prep))                   # u1・u2／s1・u1・u2・x1・y1（o0 は、取得状況の開示ではない）
    docs = prep.docs.set_index("id")
    assert bool(docs.loc["o0", "cum_only"]) and bool(docs.loc["o0", "shares_only"]) and docs.index[docs["over"]].tolist() == ["s1"] and docs.index[docs["shrank"]].tolist() == ["u2"] and docs.index[docs["older_frame"]].tolist() == ["x1"]
    firms = {k: sorted({prep.cc.columns[j] for j in np.flatnonzero(mark.any(axis=0))}) for k, mark in prep.marks.items()}
    assert firms == {"stale": [t[2], t[3], t[6], t[8]], "lopsided": [t[1]], "blind": [t[6]], "holed": [], "alien": []}   # ② は、金額の枠のある t[1] だけ（株数だけの枠の t[5] は、数えない）


def test_the_lines_of_the_check_carry_no_ticker_no_company_name_and_no_notice_id():
    """点検の行と ⚠（文書に書き写す範囲）には、銘柄の番号も、会社の名前も、開示の番号も、本文も出ない（数だけ）。"""
    disc, texts, close, volume = world(seed=5)
    for i in disc.loc[disc["title"] == STATUS, "id"].iloc[[3, 40, 90]]:
        texts[i] = "作り物の読めない文です。数字の表は画像です。"
    lines, warns = B.check(disc, texts.get, close, close, volume.iloc[:1500])        # 出来高の表が古いときの ⚠ も入れる
    said = "\n".join(lines + warns)
    assert any(x.startswith("読めなかった開示の会社への偏り") for x in lines) and any(x.startswith("値段の表に無い会社") for x in lines) and warns
    assert not re.search(r"\d{4}\.T|会社\d|\b[rs]\d{5,6}\b|作り物", said)

def test_an_end_by_words_is_seen_to_go_on_even_when_another_frame_ends_by_words_in_between():
    """本文の言い方だけで終わりと読んだ後、別の期間の枠が、また本文の言い方だけで終わっても、始めの枠の期間で買った分の開示が 30 営業日のうちに続けば、続いたと数える。"""
    _, t, close, volume = flat()
    note = " （注）上限に達した時点で、取得を終了いたします"
    got = "取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円 取得期間 2024年5月13日～2024年10月31日"
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()),
            ("a1", "2024-06-04 15:30:00", t[0], STATUS, got + note),                                   # 注の「取得を終了」で、終わりと読む（期間は 10 月 31 日まで）
            ("a2", "2024-06-10 15:30:00", t[0], OTHER, frame(period="2024年6月11日～2025年3月31日")),      # 別の期間の枠が始まる
            ("a3", "2024-06-12 15:30:00", t[0], OTHER, PAD + note),                                     # その枠も、注で終わりと読む（買った分も期間も無い）
            ("a4", "2024-07-02 15:30:00", t[0], STATUS, got)]                                           # 始めの枠の期間で、買った分の開示が続いた
    disc, texts = table(rows)
    seen = B.watch(B.prepare(disc, texts.get, close, close, volume))
    assert (seen["ended_by_text"], seen["went_on"]) == (2, 1)


def test_a_frame_that_starts_anew_is_not_called_a_running_total_that_shrank():
    """新しい決議で、枠を 0 から数え始めた開示は、「累計が小さくなった」に数えない（その開示に、前の枠の累計が書いてあっても）。"""
    _, t, close, volume = flat()
    fresh = frame(cap=5e9, period="2024年11月1日～2025年3月31日") + " （ご参考）前回の決議による取得の累計 取得した株式の総数 120,000株 株式の取得価額の総額 300,000,000円"
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "2024-06-04 15:30:00", t[0], STATUS, notice(3e8, 9e8)), ("a2", "2024-10-25 15:30:00", t[0], DECIDE, fresh)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    f = prep.docs.set_index("id").loc["a2", "facts"]
    assert (f.cap_yen, f.cum_yen, f.end) == (5e9, 3e8, date(2025, 3, 31))                              # 前の枠の累計（9 億円）より小さい累計を、読んではいる
    assert B.watch(prep)["shrank"] == 0 and B.replay(list(prep.docs["facts"])).cum_yen == 0


def test_a_small_number_before_a_figure_is_counted_only_where_a_figure_was_read():
    """「見出しと数字の間の、1〜2 桁の数字」は、枠か、買った分・累計を読めた開示だけで数える（何も読めなかった開示は、「読めなかった」のほうで見る）。"""
    _, t, close, volume = flat()
    far = "株式の取得価額の総額（この後ろに、作り物の長い注の文が入ります。全部で二十字より長い）※1　45,678,900円 " + PAD   # 見出しと数字が離れすぎていて、道具は読まない
    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "2024-06-04 15:30:00", t[0], STATUS, far)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    f = prep.docs.set_index("id").loc["a1", "facts"]
    assert not f.has_cap and not f.has_got and B._WEDGE.search(unicodedata.normalize("NFKC", far))      # 形は当てはまるが、何も読めていない
    assert B.watch(prep)["wedged"] == 0


# --------------------------------------------------------------------------- 3 回目の点検の後に足した見張り（2026-12-12。数だけ）
def test_cap_ratio_outliers_are_told_apart_by_side_by_kind_and_by_company():
    """枠の金額 ÷ 株数が値段とかけ離れた開示を、向き・開示の種類・会社で分けて数える。残りを大きく見せるのは、大きい側（金額の枠の読みすぎ）だけ。持つ会社への効きも、数で見せる。"""
    _, t, close, volume = flat()
    close = close.copy()
    close.loc["2024-07-01":, t[6]] = 500.0                                                                        # 枠が始まった後に、値段が 5 分の 1 になる会社
    close.loc["2024-05-13":, t[7]] = 5000.0                                                                       # 開示の次の営業日（枠の始まる日）から、値段が 2 倍になる会社
    month = PAD + " 取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円"
    rows = [("ok", "2024-05-10 15:30:00", t[0], DECIDE, frame()),                                                 # 1.0 倍
            ("h1", "2024-05-10 15:30:00", t[1], DECIDE, frame(cap=23e9, shares=1_200_000)),                        # 7.7 倍（決議）
            ("h2", "2024-06-04 15:30:00", t[1], STATUS, frame(cap=23e9, shares=1_200_000) + " " + month),          # 同じ枠を書いた取得状況（同じ会社の 2 つ目）
            ("h3", "2024-05-10 15:30:00", t[2], OTHER, frame(cap=300e9, shares=1_200_000)),                        # 100 倍（ほか）
            ("l1", "2024-05-10 15:30:00", t[3], DECIDE, frame(cap=3e9, shares=3_000_000)),                         # 0.4 倍
            ("l2", "2024-05-10 15:30:00", t[4], DECIDE, frame(cap=3e8, shares=3_000_000)),                         # 0.04 倍
            ("s0", "2024-05-10 15:30:00", t[5], DECIDE, "取得し得る株式の総数 1,200,000株（上限） 取得期間 2024年5月13日～2024年10月31日"),   # 株数の枠だけ: 割り算ができない
            ("p0", "2024-05-10 15:30:00", t[6], DECIDE, frame()),                                                 # 枠が始まった日には 1.0 倍（後の値段で割ると 5 倍に見える）
            ("p1", "2024-08-02 15:30:00", t[6], STATUS, notice(3e8, 3e8, own="2024年7月1日～2024年7月31日")),        # 値段が下がった後の、いつもの月の開示（枠の株数は書いていない）
            ("ok2", "2024-05-10 15:30:00", t[7], DECIDE, frame())]                                                # 開示の前の営業日の値段では 1.0 倍（始まった日の値段で割ると 0.5 倍に見える）
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["both"], seen["far"]) == (8, 5)                                                                  # もとの数は、そのまま
    assert (seen["far_high"], seen["far_low"]) == (3, 2) and seen["far_wild"] == (1, 1)                            # 10 倍より大きい ＝ h3・0.1 倍より小さい ＝ l2
    assert seen["far_kinds"] == {"high": (1, 1, 1), "low": (2, 0, 0)}                                              # 決議・取得状況・ほか
    assert seen["far_firms"] == {"high": (2, 2), "low": (2, 1)}                                                    # 会社の数・いちばん多い会社
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    gap = prep.extra["gap"]
    assert gap.shape == prep.score.shape and not np.isfinite(gap[~prep.pool]).any()                               # 数えるのは、点数のある会社だけ
    live = [m for m, row in zip(months, prep.pool) if row.any()]
    assert live == ["2024-05", "2024-06", "2024-07", "2024-08", "2024-09"] and int(prep.pool.sum()) == 40          # 8 社 × 5 か月
    col = {x: j for j, x in enumerate(prep.cc.columns)}
    row = months.index("2024-08")
    assert gap[row, col[t[1]]] == pytest.approx(23e9 / 1.2e6 / 2500) and gap[row, col[t[3]]] == pytest.approx(0.4)
    assert gap[row, col[t[6]]] == pytest.approx(1.0) and np.isnan(gap[row, col[t[5]]])                             # 枠が始まった開示の前の営業日の値段で割る（後の値段でも、いちばん新しい開示の日の値段でもない）。株数の枠だけなら、数えない
    assert gap[row, col[t[7]]] == pytest.approx(1.0) and list(prep.docs.set_index("id").loc[["p0", "p1"], "born"]) == [prep.index.get_loc("2024-05-13")] * 2   # 始まった日の値段でもない
    held = int(prep.chosen.sum())
    assert held == 10 and prep.chosen[:, [col[t[1]], col[t[2]]]].sum() == 10                                      # 持つのは、金額の枠が大きく読めた 2 社
    assert seen["gap"] == {"both": (35, 10, 0, 0), "high": (10, 10, 0, 0), "low": (10, 0, 0, 0)}                   # 延べ・持つ会社・2017 年までの延べ・持つ会社
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("枠の金額 ÷ 株数の見張りの内わけ"))
    assert line.startswith("枠の金額 ÷ 株数の見張りの内わけ（数だけ。⚠ にはしない）: ")
    assert "値段の 3 倍より大きい 3 件（決議 1・取得状況 1・ほか 1。2 社の開示・いちばん多い会社 2 件。うち、10 倍より大きい 1 件）" in line
    assert "0.5 倍より小さい 2 件（決議 2・取得状況 0・ほか 0。2 社の開示・いちばん多い会社 1 件。うち、0.1 倍より小さい 1 件）" in line
    assert ("月の終わりの時点: 点数のある 延べ 40 社（持つ会社 延べ 10 社）のうち、今の枠に金額と株数の両方があり、枠の始まった開示の前の営業日の値段のある 延べ 35 社（持つ会社 延べ 10 社）。"
            "そのうち、3 倍より大きい 延べ 10 社（持つ会社では 10 社）・0.5 倍より小さい 延べ 10 社（持つ会社では 0 社）") in line
    assert "うち、2017 年までの月では、3 倍より大きい 0 社（持つ会社 0 社）・0.5 倍より小さい 0 社（持つ会社 0 社）" in line
    assert sum(x.startswith("読み違いの見張り") for x in lines) == 1 and "0.5〜3 倍に入らない 5 件" in next(x for x in lines if x.startswith("読み違いの見張り"))
    assert not any("内わけ" in w for w in warns) and not re.search(r"\d{4}\.T|h1|h2|h3", line)                    # ⚠ にしない・数だけ


def test_the_examples_of_cap_ratio_outliers_show_the_high_side_first():
    """金額 ÷ 株数の外れの例は、大きい側（残りを大きく見せる側）を先に、それぞれ 5 件まで（古い順に、散らばるように）。"""
    _, t, close, volume = flat()
    rows = [(f"l{k}", f"2024-{3 + k:02d}-11 15:30:00", t[k], DECIDE, frame(cap=3e9, shares=3_000_000)) for k in range(7)]     # 小さい側が 7 件（先に出た開示）
    rows += [(f"h{k}", f"2024-{3 + k:02d}-12 15:30:00", t[k], DECIDE, frame(cap=23e9, shares=1_200_000, period="2024年12月2日～2025年5月30日")) for k in range(7)]
    disc, texts = table(rows)
    odd = [s for s in B.suspects(B.prepare(disc, texts.get, close, close, volume)) if s.startswith("読み違いの疑い（金額 ÷ 株数が、値段の")]
    names = [s.split(": ")[1].split("「")[0] for s in odd]
    assert names == ["h0", "h2", "h3", "h4", "h6", "l0", "l2", "l3", "l4", "l6"]                                    # 大きい側 5 件 → 小さい側 5 件
    assert all("7.67 倍" in s for s in odd[:5]) and all("0.40 倍" in s for s in odd[5:])


def test_a_used_up_share_cap_and_a_frame_that_started_again_are_counted_among_the_held():
    """残りが大きく見えすぎる状態を、もう 2 つ、数だけで見張る: 株数の枠は使い切ったのに金額の残りがある・終わった枠が、決議ではない開示で始まり直した（終わり方ごとに）。"""
    _, t, close, volume = flat(firms=10)
    first, second = "2023年11月13日～2024年4月30日", "2024年5月1日～2024年10月31日"
    last = notice(4e8, 25e8, end="2024年4月30日", own="2024年4月1日～2024年4月30日", since="2023年11月13日")           # 前の枠の、最後の月の開示
    may = notice(3e8, 3e8, cap=5e9, own="2024年5月1日～2024年5月31日", since="2024年5月1日")                           # 次の枠の、最初の月の開示
    note = " （注）上限に達した時点で、取得を終了いたします"

    def total(shares):                                                                                            # 累計だけの開示（金額は 24 億円: 6 億円残る）
        return PAD + f" 決議日以降の累計 取得した株式の総数 {shares:,}株 株式の取得価額の総額 2,400,000,000円"

    rows = [("u0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("u1", "2024-07-02 15:30:00", t[0], STATUS, total(1_200_000)),   # 株数の枠（120 万株）を使い切った
            ("v0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("v1", "2024-07-02 15:30:00", t[1], STATUS, total(1_176_000)),   # 株数の枠の 100 分の 98: 使い切っていない
            ("q0", "2024-05-10 15:30:00", t[9], DECIDE, frame()), ("q1", "2024-07-02 15:30:00", t[9], STATUS, total(1_194_000)),   # 100 分の 99.5: 使い切ったと数える（端数のゆとり）
            ("a0", "2023-11-10 15:30:00", t[2], DECIDE, frame(period=first)), ("a1", "2024-04-26 15:30:00", t[2], DECIDE, frame(cap=5e9, period=second)),
            ("a2", "2024-05-01 15:30:00", t[2], FINISH, last), ("a3", "2024-06-04 15:30:00", t[2], STATUS, may),         # 期間の違う終わりの開示で消えた枠が、次の月に始まり直す
            ("c0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("c1", "2024-07-10 15:30:00", t[3], FINISH, notice(4e8, 29e8)),
            ("c2", "2024-07-12 15:30:00", t[3], STATUS, notice(3e8, 29e8)),                                            # 題名の終わりの後の、いつもの月の開示で、終わった枠が始まり直す
            ("c3", "2024-08-02 15:30:00", t[3], STATUS, notice(5e7, 295e7, own="2024年7月1日～2024年7月31日")),          # 始まり直した枠の、次の月の開示（始まり直しの回数には、数えない）
            ("e0", "2024-05-10 15:30:00", t[8], DECIDE, frame()), ("e1", "2024-07-10 15:30:00", t[8], FINISH, notice(4e8, 29e8)),
            ("e2", "2024-07-12 15:30:00", t[8], STATUS, notice(3e8, 29e8)),                                            # 題名の終わりの後の始まり直しが、もう 1 社
            ("m0", "2024-05-10 15:30:00", t[4], DECIDE, frame()), ("m1", "2024-06-04 15:30:00", t[4], STATUS, notice(3e8, 3e8) + note),
            ("m2", "2024-07-02 15:30:00", t[4], STATUS, notice(3e8, 6e8)),                                             # 本文の言い方だけの終わりの後に、始まり直す
            ("w0", "2024-05-10 15:30:00", t[5], DECIDE, frame()), ("w1", "2024-06-04 15:30:00", t[5], STATUS, notice(3e8, 3e8)),
            ("x0", "2024-05-10 15:30:00", t[6], DECIDE, frame()), ("x1", "2024-06-04 15:30:00", t[6], STATUS, notice(3e8, 3e8)),
            ("y0", "2024-05-10 15:30:00", t[7], DECIDE, frame()), ("y1", "2024-06-04 15:30:00", t[7], STATUS, notice(3e8, 3e8) + note)]   # 本文の言い方だけの終わりで、その後は開示が無い（続かなかった）
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    docs = prep.docs.set_index("id")
    # 1 ＝ 同じ期間の、題名の終わりの後・2 ＝ 同じ期間の、本文の言い方だけの終わりの後・3 ＝ 期間の違う終わりの開示（題名）の後・4 ＝ 期間の違う終わりの開示（本文の言い方だけ）の後
    assert seen["reopened"] == 4 and list(docs.loc[["a3", "c2", "e2", "m2"], "reopened_after"]) == [3, 1, 1, 2]
    assert list(docs.loc[["c2", "c3"], "revived"]) == [1, 1] and docs.loc["c3", "reopened_after"] == 0             # 枠の間は、印が続く。始まり直した回数は、1 回だけ
    assert seen["reopened_after"] == {"title": 2, "text": 1, "title_wrong": 1, "text_wrong": 0} and int((docs["reopened_after"] > 0).sum()) == 4
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    code = {"title": 1, "text": 2, "title_wrong": 3, "text_wrong": 4}
    where = {k: {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, mark) if row.any()}
             for k, mark in (("spent", prep.extra["spent"]), *((k, prep.extra["revived"] == n) for k, n in code.items()))}
    late = ("2024-07", "2024-08", "2024-09")
    assert where["spent"] == {m: [t[0], t[9]] for m in late}                                                      # 使い切った開示の後の、月の終わり（t[1] は、数えない）
    assert where["title_wrong"] == {m: [t[2]] for m in ("2024-06", *late)} and where["text_wrong"] == {}
    assert where["text"] == {m: [t[4]] for m in late} and where["title"] == {m: [t[3], t[8]] for m in late}
    assert not (prep.extra["spent"] & ~prep.pool).any() and not ((prep.extra["revived"] > 0) & ~prep.pool).any()   # 数えるのは、点数のある会社だけ
    held = {k: int((mark & prep.chosen).sum()) for k, mark in (("spent", prep.extra["spent"]), ("revived", prep.extra["revived"] > 0),
                                                              *((k, prep.extra["revived"] == n) for k, n in code.items()))}
    assert seen["more"]["spent"] == (6, held["spent"], 0, 0) and seen["more"]["revived"] == (13, held["revived"], 0, 0)
    assert seen["revived_after"] == {"title": (6, held["title"]), "text": (3, held["text"]), "title_wrong": (4, held["title_wrong"]), "text_wrong": (0, 0)}
    assert held["title_wrong"] >= 1                                                                               # 50 億円の枠が、ほぼ丸ごと残って見える: 選ばれやすい
    stale = prep.marks["stale"]                                                                                   # どれか 1 つでも: ⑥⑦ も入る（手で作ったものと同じ）
    every = stale | prep.extra["spent"] | (prep.extra["revived"] > 0)
    strict = prep.extra["spent"] | (prep.extra["revived"] == 1)                                                    # ① を除き、⑦ は「同じ期間の、題名の終わり」の後のものだけ
    assert not any(prep.marks[k].any() for k in B.MARKS[1:]) and not (prep.extra["gap"] > B.NEAR[1]).any() and not prep.extra["thin"].any()
    assert seen["any"] == (int(every.sum()), int((every & prep.chosen).sum()), 0, 0) and int(every.sum()) >= 19
    assert seen["any_but_stale"] == (19, int(((every & ~stale) | (prep.extra["spent"] | (prep.extra["revived"] > 0))) [prep.chosen].sum()), 0, 0)   # 6 ＋ 13
    assert seen["any_strict"] == (12, int((strict & prep.chosen).sum()), 0, 0)                                    # 6 ＋ 6
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("終わりと始まり直しの見張りの内わけ"))
    assert line.startswith("終わりと始まり直しの見張りの内わけ（数だけ。⚠ にはしない）: ")
    assert ("始まり直した 4 回の、その前の終わり方: 同じ期間の、題名の終わり（取得終了・買付終了）2 回・同じ期間の、本文の言い方だけの終わり 1 回・"
            "期間の違う終わりの開示 1 回（うち、本文の言い方だけで「終わり」と読んだもの 0 回）") in line
    assert seen["text_end_kinds"] == {"all": (0, 2, 0), "went_on": (0, 1, 0)}                                      # 決議・取得状況・ほか（m1 と y1。続いたのは m1 だけ）
    assert "本文の言い方だけで「終わり」と読んだ 2 回の、開示の種類: 決議 0・取得状況 2・ほか 0（うち、同じ期間の枠で買った分の開示が続いた 1 回: 決議 0・取得状況 1・ほか 0）" in line
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert line.startswith("月の終わりの時点の、足した見張り（残りが大きく見えすぎているかもしれない会社。数だけ。⚠ にはしない）: 点数のある 延べ ")
    assert f"⑥株数の枠は使い切った（累計の株数が、枠の株数の 100 分の 99 以上）のに、金額の残りがある 延べ 6 社（持つ会社では {held['spent']} 社）" in line
    assert (f"⑦終わった枠が、30 営業日のうちに、決議ではない開示で、同じ期間のまま始まり直した 延べ 13 社（持つ会社では {held['revived']} 社。その前の終わり方: "
            f"同じ期間の、題名の終わり 6 社（持つ会社 {held['title']} 社）・同じ期間の、本文の言い方だけの終わり 3 社（持つ会社 {held['text']} 社）・"
            f"期間の違う終わりの開示 4 社（持つ会社 {held['title_wrong']} 社））") in line
    assert (f"① だけの会社を除くと 延べ 19 社（持つ会社では {seen['any_but_stale'][1]} 社）。さらに、⑦ を「同じ期間の、題名の終わり」の後のものだけにすると "
            f"延べ 12 社（持つ会社では {seen['any_strict'][1]} 社）") in line
    assert "うち、2017 年までの月では、⑥ 0 社（持つ会社 0 社）・⑦ 0 社（持つ会社 0 社）・⑧ 0 社" in line
    state = next(x for x in lines if x.startswith("状態の見張り"))
    assert sum(x.startswith("状態の見張り") for x in lines) == 1 and "同じ期間のまま始まり直した 4 回" in state      # もとの行は、そのまま
    assert not any("内わけ" in w or "足した見張り" in w for w in warns) and "%" not in "\n".join(lines)            # 割合の記号は、成績に見えるので、点検の行には出さない


def test_an_end_read_from_the_wording_of_a_notice_of_another_period_is_told_apart():
    """前の枠の取得状況の開示にある言い方（上限に達した時点で…）だけで、今の枠を終わらせた後の始まり直しは、「期間の違う終わり」のうちの「本文の言い方だけ」に数える。"""
    _, t, close, volume = flat()
    first, second = "2023年11月13日～2024年4月30日", "2024年5月1日～2024年10月31日"
    note = " （注）上限に達した時点で、取得を終了いたします"
    last = notice(4e8, 25e8, end="2024年4月30日", own="2024年4月1日～2024年4月30日", since="2023年11月13日") + note    # 前の枠の、最後の月の開示（題名は、いつもの取得状況）
    may = notice(3e8, 3e8, cap=5e9, own="2024年5月1日～2024年5月31日", since="2024年5月1日")
    rows = [("a0", "2023-11-10 15:30:00", t[0], DECIDE, frame(period=first)), ("a1", "2024-04-26 15:30:00", t[0], DECIDE, frame(cap=5e9, period=second)),
            ("a2", "2024-05-01 15:30:00", t[0], STATUS, last), ("a3", "2024-06-04 15:30:00", t[0], STATUS, may)]
    rows += [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame()) for k in range(1, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    docs = prep.docs.set_index("id")
    assert bool(docs.loc["a2", "text_end"]) and bool(docs.loc["a2", "wrong_end"]) and docs.loc["a3", "reopened_after"] == 4
    assert seen["reopened_after"] == {"title": 0, "text": 0, "title_wrong": 0, "text_wrong": 1} and seen["revived_after"]["text_wrong"][0] == 4   # 6〜9 月の末
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("終わりと始まり直しの見張りの内わけ"))
    assert ("始まり直した 1 回の、その前の終わり方: 同じ期間の、題名の終わり（取得終了・買付終了）0 回・同じ期間の、本文の言い方だけの終わり 0 回・"
            "期間の違う終わりの開示 1 回（うち、本文の言い方だけで「終わり」と読んだもの 1 回）") in line
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert "同じ期間の、題名の終わり 0 社（持つ会社 0 社）・同じ期間の、本文の言い方だけの終わり 0 社（持つ会社 0 社）・期間の違う終わりの開示 4 社（持つ会社 " in line


def test_a_frame_that_started_again_is_no_longer_counted_once_a_new_resolution_replaces_it():
    """始まり直した枠の印は、その枠の間だけ（新しい決議で枠が替われば、消える）。使い切った株数の枠も、金額の枠が無ければ数えない（残りは株数で数えるので、点数が付かない）。"""
    _, t, close, volume = flat()
    rows = [("c0", "2024-01-10 15:30:00", t[0], DECIDE, frame(period="2024年1月15日～2024年6月28日")),
            ("c1", "2024-02-13 15:30:00", t[0], FINISH, notice(4e8, 29e8, end="2024年6月28日", own="2024年1月15日～2024年2月9日", since="2024年1月15日")),
            ("c2", "2024-02-15 15:30:00", t[0], STATUS, notice(3e8, 29e8, end="2024年6月28日", own="2024年1月15日～2024年2月9日", since="2024年1月15日")),   # 始まり直す
            ("c3", "2024-03-25 15:30:00", t[0], DECIDE, frame(cap=5e9, period="2024年4月1日～2024年10月31日")),                                           # 新しい決議: 印は消える
            ("s0", "2024-01-10 15:30:00", t[1], DECIDE, "取得し得る株式の総数 1,200,000株（上限） 取得期間 2024年1月15日～2024年10月31日"),
            ("s1", "2024-02-13 15:30:00", t[1], STATUS, PAD + " 決議日以降の累計 取得した株式の総数 1,200,000株")]                                         # 株数の枠だけ・使い切った
    rows += [(f"r{k}", "2024-01-10 15:30:00", t[k], DECIDE, frame(period="2024年1月15日～2024年10月31日")) for k in range(2, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    col = {x: j for j, x in enumerate(prep.cc.columns)}
    revived = {m for m, row in zip(months, prep.extra["revived"]) if row[col[t[0]]] > 0}
    assert revived == {"2024-02"} and prep.pool[months.index("2024-04"), col[t[0]]]                                # 2 月の末だけ（3 月の末からは、新しい枠）
    assert list(prep.docs.set_index("id").loc[["c2", "c3"], "revived"]) == [1, 0]
    assert not prep.extra["spent"].any() and not prep.pool[months.index("2024-03"), col[t[1]]]                     # 株数の残りが 0: 点数が付かない
    seen = B.watch(prep)
    assert seen["more"]["revived"][0] == 1 and seen["revived_after"]["title"][0] == 1 and seen["more"]["spent"] == (0, 0, 0, 0)


def test_a_falling_total_and_a_month_above_the_total_are_counted_and_every_mark_is_counted_once():
    """いちばん新しい開示で、累計が小さくなった・その月の分が累計より大きい会社を、月の終わりの時点で数える。印が 1 つでも付いた会社は、重ねて数えずに、1 回だけ数える。"""
    _, t, close, volume = flat()
    shares = PAD + " 取得した株式の総数 100,000株 取得金額 250,000,000円"                                             # 金額を読めない: 株数の累計だけが進む（②）
    rows = [("c0", "2024-05-10 15:30:00", t[0], DECIDE, frame(cap=4e9)), ("c1", "2024-06-04 15:30:00", t[0], STATUS, notice(3e8, 9e8, cap=4e9)),   # 枠が少し大きい: 7・8 月の末は、持つ会社に入る
            ("c2", "2024-07-02 15:30:00", t[0], STATUS, notice(3e8, 6e8, cap=4e9)),                                   # 累計が減った（⑧）。その後、開示が無い
            ("c3", "2024-09-03 15:30:00", t[0], STATUS, notice(3e8, 12e8, cap=4e9)),                                  # 次の開示で、累計が戻る: 9 月の末は、数えない
            ("d0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[1], STATUS, notice(5e8, 3e8)),   # その月の分 > 累計（⑨）
            ("d2", "2024-07-02 15:30:00", t[1], STATUS, notice(3e8, 6e8)),
            ("e0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("e1", "2024-06-04 15:30:00", t[2], STATUS, shares),   # ② で、しかも、その後は開示が無い
            ("h0", "2024-05-10 15:30:00", t[3], DECIDE, frame(cap=23e9, shares=1_200_000)),                            # 金額 ÷ 株数が 7.7 倍。取得状況が無いので、① も付く
            ("w0", "2024-05-10 15:30:00", t[4], DECIDE, frame()), ("w1", "2024-06-04 15:30:00", t[4], STATUS, notice(3e8, 3e8)),
            ("x0", "2024-05-10 15:30:00", t[5], DECIDE, frame()), ("x1", "2024-06-04 15:30:00", t[5], STATUS, notice(3e8, 3e8)),
            ("y0", "2024-05-10 15:30:00", t[6], DECIDE, frame()), ("y1", "2024-06-04 15:30:00", t[6], STATUS, notice(3e8, 3e8)),
            ("z0", "2024-05-10 15:30:00", t[7], DECIDE, frame()), ("z1", "2024-06-04 15:30:00", t[7], STATUS, notice(3e8, 3e8))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    where = {k: {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, prep.extra[k]) if row.any()} for k in ("shrunk", "bigger")}
    assert where["shrunk"] == {"2024-07": [t[0]], "2024-08": [t[0]]} and where["bigger"] == {"2024-06": [t[1]]}       # いちばん新しい開示が、その開示である月の終わりだけ
    assert seen["more"]["shrunk"][0] == 2 and seen["more"]["bigger"][0] == 1
    assert all(seen["more"][k] == (int(m.sum()), int((m & prep.chosen).sum()), 0, 0) for k, m in (("shrunk", prep.extra["shrunk"]), ("bigger", prep.extra["bigger"])))
    stale, lopsided, high = prep.marks["stale"], prep.marks["lopsided"], prep.extra["gap"] > B.NEAR[1]
    assert int(stale.sum()) == 4 and int(lopsided.sum()) == 4 and int(high.sum()) == 5 and int((stale & high).sum()) == 4   # t[3] は、① と「3 倍より大きい」の両方（6 月の末から）
    every = stale | lopsided | high | prep.extra["shrunk"] | prep.extra["bigger"]
    assert int(every.sum()) == 12 < int(stale.sum() + lopsided.sum() + high.sum()) + 3                              # 5（t[3]）＋ 4（t[2]）＋ 2 ＋ 1。重ねて数えない
    assert seen["any"] == (12, int((every & prep.chosen).sum()), 0, 0)
    rest = lopsided | high | prep.extra["shrunk"] | prep.extra["bigger"]
    assert seen["any_but_stale"] == (int(rest.sum()), int((rest & prep.chosen).sum()), 0, 0) and int(rest.sum()) == 12   # t[3] は、① を除いても「3 倍より大きい」で残る
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert f"⑧いちばん新しい開示で、累計が前の開示より小さくなった 延べ 2 社（持つ会社では {seen['more']['shrunk'][1]} 社）" in line
    assert f"⑨いちばん新しい開示で、その月の分が累計より大きい 延べ 1 社（持つ会社では {seen['more']['bigger'][1]} 社）" in line
    assert (f"①〜⑩ と「金額 ÷ 株数が 3 倍より大きい」の、どれか 1 つでも当てはまる 延べ 12 社（持つ会社では {seen['any'][1]} 社）。"
            f"① だけの会社を除くと 延べ 12 社（持つ会社では {seen['any_but_stale'][1]} 社）。さらに、⑦ を「同じ期間の、題名の終わり」の後のものだけにすると "
            f"延べ 12 社（持つ会社では {seen['any_strict'][1]} 社）") in line
    assert ("うち、2017 年までの月では、⑥ 0 社（持つ会社 0 社）・⑦ 0 社（持つ会社 0 社）・⑧ 0 社（持つ会社 0 社）・⑨ 0 社（持つ会社 0 社）・⑩ 0 社（持つ会社 0 社）・"
            "どれか 1 つでも 0 社（持つ会社 0 社）・① だけの会社を除くと 0 社（持つ会社 0 社）") in line
    firms = {k: int((m & prep.chosen).any(axis=0).sum()) for k, m in (("stale", stale), ("lopsided", lopsided), ("high", high), ("shrunk", prep.extra["shrunk"]),
                                                                       ("bigger", prep.extra["bigger"]), ("rest", rest))}
    assert seen["held_firms"]["stale"] == firms["stale"] and seen["held_firms"]["lopsided"] == firms["lopsided"] and seen["held_firms"]["gap_high"] == firms["high"] == 1
    assert seen["held_firms"]["any_but_stale"] == firms["rest"] <= seen["any_but_stale"][1] and seen["held_firms"]["blind"] == 0   # 同じ会社は、何か月あっても 1 社
    assert firms["shrunk"] == 1 and firms["bigger"] == 0 and seen["more"]["shrunk"][1] == 2                         # ⑧ の会社は、2 か月持つ（会社の数は 1）。⑨ の会社は、持たない
    assert (f"持つ会社の中の、会社の数（同じ会社は、何か月あっても 1 社と数える）: ① {firms['stale']} 社・② {firms['lopsided']} 社・③ 0 社・④ 0 社・⑤ 0 社・⑥ 0 社・⑦ 0 社・"
            f"⑧ {firms['shrunk']} 社・⑨ {firms['bigger']} 社・⑩ 0 社・金額 ÷ 株数が 3 倍より大きい 1 社・① だけの会社を除く、どれか 1 つでも {firms['rest']} 社／") in line


def test_the_union_of_the_marks_leaves_out_what_only_the_first_mark_covers():
    """「① だけの会社を除くと」は、① だけが付いた会社を数えない（① と、ほかの印の両方が付いた会社は、残る）。"""
    _, t, close, volume = flat()
    rows = [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame()) for k in range(8)]                               # t[0]〜t[2] は、取得状況が 1 つも無い（① だけ）
    rows += [(f"s{k}", "2024-06-04 15:30:00", t[k], STATUS, notice(3e8, 3e8)) for k in range(3, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert seen["held"]["stale"][0] == 12 and seen["any"][0] == 12 and seen["any_but_stale"] == (0, 0, 0, 0)           # 3 社 × 6〜9 月の末
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert f"どれか 1 つでも当てはまる 延べ 12 社（持つ会社では {seen['any'][1]} 社）。① だけの会社を除くと 延べ 0 社（持つ会社では 0 社）。さらに、" in line and seen["any"][1] > 0


def test_the_union_of_the_marks_takes_in_the_third_and_the_fourth_mark():
    """「どれか 1 つでも」には、③（決議ではない開示から始まった）・④（途中の月が読めない）も入る。"""
    _, t, close, volume = flat()
    got = " 取得した株式の総数 100,000株 株式の取得価額の総額 250,000,000円"
    rows = [("b0", "2024-05-10 15:30:00", t[0], STATUS, frame() + got),                                             # 決議の開示が無いまま、その月の分だけ書いた開示から始まる（③）
            ("h0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("h1", "2024-06-04 15:30:00", t[1], STATUS, PAD)]   # 読めない取得状況の開示（④）
    rows += [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame()) for k in range(2, 8)]
    rows += [(f"s{k}", "2024-06-04 15:30:00", t[k], STATUS, notice(3e8, 3e8)) for k in range(2, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    blind, holed, stale = prep.marks["blind"], prep.marks["holed"], prep.marks["stale"]
    assert int(blind.sum()) == 5 and int(holed.sum()) == 4 and not (blind & holed).any()                            # t[0] は 5〜9 月の末・t[1] は 6〜9 月の末
    rest = blind | holed
    assert seen["any_but_stale"] == (9, int((rest & prep.chosen).sum()), 0, 0) == seen["any_strict"]
    assert seen["any"] == (int((rest | stale).sum()), int(((rest | stale) & prep.chosen).sum()), 0, 0)
    assert seen["held_firms"]["blind"] == int((blind & prep.chosen).any(axis=0).sum()) and seen["held_firms"]["holed"] == int((holed & prep.chosen).any(axis=0).sum())


def test_the_added_watches_count_the_months_of_the_first_year_apart():
    """足した見張りは、2017 年までの月（始めの 1 年）の数も、別に見せる（印ごとに・持つ会社の数も、取り違えずに）。"""
    _, t, close, volume = flat(firms=9, start="2016-01-04", end="2019-06-28")
    old, new = "2017年5月15日～2017年10月31日", "2018年5月14日～2018年10月31日"

    def month(got, cum, year, m):                                                                                  # その年の枠の、m 月の分の開示
        return notice(got, cum, end=f"{year}年10月31日", own=f"{year}年{m}月1日～{year}年{m}月28日", since=old[:10] if year == 2017 else new[:10])

    rows = [("h0", "2017-05-12 15:30:00", t[0], DECIDE, frame(cap=23e9, shares=1_200_000, period=old)),             # 2017 年: 金額 ÷ 株数が 7.7 倍（いつも、持つ会社）
            ("k0", "2017-05-12 15:30:00", t[8], DECIDE, frame(cap=3e9, shares=3_000_000, period=old)),              # 2017 年: 0.4 倍（持たない）
            ("l0", "2018-05-11 15:30:00", t[1], DECIDE, frame(cap=33e8, shares=3_300_000, period=new)),             # 2018 年: 0.4 倍（枠が少し大きいので、いつも、持つ会社）
            ("c0", "2017-05-12 15:30:00", t[2], DECIDE, frame(period=old)), ("c1", "2017-06-02 15:30:00", t[2], STATUS, month(3e8, 9e8, 2017, 5)),
            ("c2", "2017-07-04 15:30:00", t[2], STATUS, month(3e8, 6e8, 2017, 6)),                                  # 2017 年: 累計が減った（⑧。持たない）
            ("d0", "2018-05-11 15:30:00", t[3], DECIDE, frame(period=new)), ("d1", "2018-06-04 15:30:00", t[3], STATUS, month(5e8, 3e8, 2018, 5))]   # 2018 年: その月の分 > 累計（⑨）
    for k in range(4, 8):                                                                                           # 印の付かない会社（両方の年）
        rows += [(f"f{k}", "2017-05-12 15:30:00", t[k], DECIDE, frame(period=old)), (f"g{k}", "2017-06-02 15:30:00", t[k], STATUS, month(3e8, 3e8, 2017, 5)),
                 (f"F{k}", "2018-05-11 15:30:00", t[k], DECIDE, frame(period=new)), (f"G{k}", "2018-06-04 15:30:00", t[k], STATUS, month(3e8, 3e8, 2018, 5))]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    col = {x: j for j, x in enumerate(prep.cc.columns)}
    assert seen["early"] == (35, 5) and int(prep.pool.sum()) == 65 and int(prep.chosen.sum()) == 10                 # 2017 年は 7 社 × 5 か月・2018 年は 6 社 × 5 か月。持つのは、月に 1 社
    assert prep.chosen[:, col[t[0]]].sum() == 5 and prep.chosen[:, col[t[1]]].sum() == 5
    gap, more = seen["gap"], seen["more"]
    assert gap["high"] == (5, 5, 5, 5) and gap["low"] == (10, 5, 5, 0)                                              # 延べ・持つ会社・2017 年までの延べ・その持つ会社
    assert more["shrunk"] == (3, 0, 3, 0) and more["bigger"] == (4, 0, 0, 0) and more["spent"] == more["revived"] == more["thin"] == (0, 0, 0, 0)
    assert seen["held"]["stale"] == (12, 8, 8, 4)                                                                   # t[0]・t[8]（2017 年）と t[1]（2018 年）の、6〜9 月の末
    assert seen["any"] == (20, 9, 12, 5) and seen["any_but_stale"] == (12, 5, 8, 5) == seen["any_strict"]
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("枠の金額 ÷ 株数の見張りの内わけ"))
    assert "うち、2017 年までの月では、3 倍より大きい 5 社（持つ会社 5 社）・0.5 倍より小さい 5 社（持つ会社 0 社）" in line
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert ("うち、2017 年までの月では、⑥ 0 社（持つ会社 0 社）・⑦ 0 社（持つ会社 0 社）・⑧ 3 社（持つ会社 0 社）・⑨ 0 社（持つ会社 0 社）・⑩ 0 社（持つ会社 0 社）・"
            "どれか 1 つでも 12 社（持つ会社 5 社）・① だけの会社を除くと 8 社（持つ会社 5 社）") in line


def test_a_total_in_yen_that_does_not_fit_the_total_in_shares_is_counted():
    """⑩: 金額の累計 ÷ 株数の累計（買った値段の平均）が、枠の始まりからの値段と、かけ離れて小さい会社を数える（金額の累計を小さく読みすぎたら、残りが大きく見える）。"""
    _, t, close, volume = flat()
    close = close.copy()
    close.loc["2024-07-01":, t[3]] = 6250.0                                                                        # 買った後で、値段が 2.5 倍になった会社（読み違いではない）

    def total(shares, yen=None):                                                                                   # 累計だけの開示（金額の見出しを変えると、株数だけが読める）
        return PAD + f" 決議日以降の累計 取得した株式の総数 {shares:,}株 " + ("取得金額 1円" if yen is None else f"株式の取得価額の総額 {int(yen):,}円")

    rows = [("a0", "2024-05-10 15:30:00", t[0], DECIDE, frame()), ("a1", "2024-06-04 15:30:00", t[0], STATUS, total(400_000, 1e8)),    # 平均 250 円: 値段の 0.1 倍
            ("b0", "2024-05-10 15:30:00", t[1], DECIDE, frame()), ("b1", "2024-06-04 15:30:00", t[1], STATUS, total(100_000, 1e9)),    # 平均 1 万円: 値段の 4 倍（残りは小さく見える向き）
            ("c0", "2024-05-10 15:30:00", t[2], DECIDE, frame()), ("c1", "2024-06-04 15:30:00", t[2], STATUS, total(120_000, 3e8)),
            ("c2", "2024-07-02 15:30:00", t[2], STATUS, total(600_000)),                                                               # 次の月は、株数の累計だけ読めた: 金額の累計が、置いていかれる
            ("d0", "2024-05-10 15:30:00", t[3], DECIDE, frame()), ("d1", "2024-06-04 15:30:00", t[3], STATUS, total(120_000, 3e8)),
            ("d2", "2024-08-02 15:30:00", t[3], STATUS, total(120_000, 3e8)),                                                          # 値段が上がった後の開示（累計は同じ）
            ("s0", "2024-05-10 15:30:00", t[4], DECIDE, "取得し得る株式の総数 1,200,000株（上限） 取得期間 2024年5月13日～2024年10月31日"),
            ("s1", "2024-06-04 15:30:00", t[4], STATUS, total(400_000, 1e8))]                                                          # 金額の枠が無い: 残りは株数で数えるので、数えない
    rows += [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame()) for k in range(5, 8)]
    rows += [(f"q{k}", "2024-06-04 15:30:00", t[k], STATUS, total(120_000, 3e8)) for k in range(5, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    docs = prep.docs.set_index("id")
    assert docs.loc["a1", "cum_ratio"] == pytest.approx(0.1) and docs.loc["b1", "cum_ratio"] == pytest.approx(4.0) and np.isnan(docs.loc["c2", "cum_ratio"])
    assert docs.loc["d2", "cum_ratio"] == pytest.approx(0.4) and docs.loc["s1", "cum_ratio"] == pytest.approx(0.1)   # 開示ごとの数は、その開示の前の営業日の値段で割る
    assert seen["cum_ratio"] == (9, 3, 1)                                                                          # 両方読めた開示・0.5 倍より小さい・3 倍より大きい
    months = [f"{d:%Y-%m}" for d in prep.index[prep.days]]
    where = {k: {m: sorted(prep.cc.columns[j] for j in np.flatnonzero(row)) for m, row in zip(months, prep.extra[k]) if row.any()} for k in ("thin", "thick")}
    assert where["thin"] == {"2024-06": [t[0]], "2024-07": [t[0], t[2]], "2024-08": [t[0], t[2]], "2024-09": [t[0], t[2]]}   # t[3]（値上がり）・t[4]（株数の枠だけ）は、数えない
    assert where["thick"] == {m: [t[1]] for m in ("2024-06", "2024-07", "2024-08", "2024-09")}
    thin, thick = prep.extra["thin"], prep.extra["thick"]
    assert seen["more"]["thin"] == (7, int((thin & prep.chosen).sum()), 0, 0) and seen["more"]["thick"] == (4, int((thick & prep.chosen).sum()), 0, 0)
    assert seen["any_but_stale"][0] == 7 and seen["held_firms"]["thin"] == int((thin & prep.chosen).any(axis=0).sum())   # ⑩ は「どれか 1 つでも」に入る。大きい側は、入らない
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=prep)
    line = next(x for x in lines if x.startswith("月の終わりの時点の、足した見張り"))
    assert (f"⑩金額の枠があり、累計の金額 ÷ 累計の株数が、枠の始まりからの値段のいちばん安い日の 0.5 倍より小さい 延べ 7 社（持つ会社では {seen['more']['thin'][1]} 社。"
            f"逆に、いちばん高い日の 3 倍より大きい 延べ 4 社〈持つ会社では {seen['more']['thick'][1]} 社〉は、残りが小さく見える向きで、「どれか 1 つでも」には入れない。"
            "開示ごとに見ると、累計の金額と株数の両方を読めた 9 件のうち、その開示の前の営業日の値段の 0.5 倍より小さい 3 件・3 倍より大きい 1 件）") in line
    assert not any("足した見張り" in w for w in warns) and "%" not in line and not re.search(r"\d{4}\.T|a1|b1", line)
    odd = [x for x in B.suspects(prep) if x.startswith("読み違いの疑い（累計の金額 ÷ 株数が、値段の")]
    assert [x.split(": ")[1].split("「")[0] for x in odd] == ["a1", "s1", "d2"] and "0.10 倍" in odd[0] and "0.40 倍" in odd[2]   # 小さい側だけを、画面に見せる（古い順）


def test_more_kinds_of_doubtful_notices_are_shown_on_the_screen():
    """数だけ見せていた 5 つの疑い（上限の金額が 2 つ以上・間に 1〜2 桁の数字・形の整っていない数字・期間の終わりが前すぎる／先すぎる）にも、画面の例を出す（文書には書かない）。"""
    _, t, close, volume = flat()
    two = "変更前 株式の取得価額の総額 2,000,000,000円（上限） 変更後 " + frame()
    wedge = "取得し得る株式の総数 1,200,000株（上限）\n株式の取得価額の総額 1\n3,000,000,000円（上限）\n取得期間 2024年5月13日～2024年10月31日"
    ragged = "取得し得る株式の総数 1,200,000株（上限） 株式の取得価額の総額 3000,000,000円（上限） 取得期間 2024年5月13日～2024年10月31日"
    rows = [("two", "2024-05-10 15:30:00", t[0], DECIDE, two), ("wdg", "2024-05-10 15:30:00", t[1], DECIDE, wedge), ("rag", "2024-05-10 15:30:00", t[2], DECIDE, ragged),
            ("far", "2024-05-10 15:30:00", t[3], DECIDE, frame(period="2024年5月13日～2026年10月31日")),
            ("old", "2024-05-10 15:30:00", t[4], STATUS, notice(3e8, 3e8, end="2023年10月31日", own="2023年6月1日～2023年6月30日", since="2023年5月13日"))]
    rows += [(f"r{k}", "2024-05-10 15:30:00", t[k], DECIDE, frame()) for k in range(5, 8)]
    disc, texts = table(rows)
    prep = B.prepare(disc, texts.get, close, close, volume)
    seen = B.watch(prep)
    assert (seen["caps"], seen["wedged"], seen["ragged"], seen["end_past"], seen["end_far"]) == (1, 1, 1, 1, 1)
    odd = B.suspects(prep)
    kinds = [x.split(": ")[0] for x in odd]
    labels = ["読み違いの疑い（違う「上限」の金額が、2 つ以上ある）", "読み違いの疑い（見出しと数字の間に、空白をはさんで 1〜2 桁の数字がある）", "読み違いの疑い（形の整っていない数字を読んだ）",
              "読み違いの疑い（読んだ期間の終わりが、開示の日よりずっと前）", "読み違いの疑い（読んだ期間の終わりが、開示の日から 1 年より先）"]
    assert [k for k in kinds if k in labels] == labels                                                             # この順で、1 件ずつ
    by = {x.split(": ")[0]: x for x in odd}
    assert "two「" in by[labels[0]] and "2,000,000,000円(上限)" in by[labels[0]] and "3,000,000,000円(上限)" in by[labels[0]]   # 「上限」の字のあたりを、全部（全角半角は、そろえてある）
    assert "wdg「" in by[labels[1]] and "総額 1 3,000,000,000円" in by[labels[1]]                                    # 空白を残して見せる（つながって読まれた所が分かる）
    assert "rag「" in by[labels[2]] and "3000,000,000円" in by[labels[2]] and "far「" in by[labels[4]] and "2026年10月31日" in by[labels[4]]
    assert "old「" in by[labels[3]] and "2023年10月31日" in by[labels[3]]
    lines, _ = B.check(disc, texts.get, close, close, volume, prep=prep)
    assert not any(k in x for x in lines for k in ("two「", "wdg「", "変更前"))                                       # 点検の行（文書に書き写す行）には、出さない


def test_the_added_watches_change_nothing_that_is_calculated(monkeypatch):
    """足した見張り（_more）を空にしても、点数・持つ会社・もとの点検の行・⚠ は同じ。足した行は、もとの行の後ろに、決まった順で 1 つずつ出る。"""
    disc, texts, close, volume = world(seed=5)
    full = B.prepare(disc, texts.get, close, close, volume)
    assert set(full.extra) == {"gap", "spent", "revived", "shrunk", "bigger", "thin", "thick"} and all(v.shape == full.score.shape for v in full.extra.values())
    lines, warns = B.check(disc, texts.get, close, close, volume, prep=full)
    added = ("枠の金額 ÷ 株数の見張りの内わけ", "終わりと始まり直しの見張りの内わけ", "月の終わりの時点の、足した見張り")
    place = [next(i for i, x in enumerate(lines) if x.startswith(k)) for k in added]
    old = [i for i, x in enumerate(lines) if x.startswith(("読み違いの見張り", "買った分の読み方の見張り", "状態の見張り", "題名の見張り", "ありえない値の中身", "値段の表に無い会社"))]
    assert all(sum(x.startswith(k) for x in lines) == 1 for k in added) and place == sorted(place) and place[0] > max(old)
    assert place == list(range(len(lines) - 3, len(lines)))                                                       # 足した行は、いちばん後ろ（もとの行の並びは、変えない）
    monkeypatch.setattr(B, "_more", lambda docs, days, pool, columns, then: {"gap": np.full(pool.shape, np.nan), "revived": np.zeros(pool.shape, dtype=int),
                                                                               **{k: np.zeros(pool.shape, dtype=bool) for k in ("spent", "shrunk", "bigger", "thin", "thick")}})
    bare = B.prepare(disc, texts.get, close, close, volume)
    for name in ("days", "score", "alt", "days_left", "chosen", "pool", "waiting"):
        assert np.array_equal(getattr(full, name), getattr(bare, name), equal_nan=True), name
    assert all(np.array_equal(full.marks[k], bare.marks[k]) for k in B.MARKS)
    again, warned = B.check(disc, texts.get, close, close, volume, prep=bare)
    assert again[:place[0]] == lines[:place[0]] and warned == warns
    got = B.study(disc, texts.get, close, close, volume, placebo=20, flips=200, log=lambda s: None, prep=full)
    same = B.study(disc, texts.get, close, close, volume, placebo=20, flips=200, log=lambda s: None, prep=bare)
    assert B.report(got) == B.report(same)                                                                        # 報告も同じ


def test_nothing_has_been_calculated_yet():
    assert B.RESULT == {}                                                           # 1 回計算して docs/buyback.md に書いたら、ここにも書く
    assert B.GO is None                                                             # 指令役が点検の数を見て、合図の日付を書いたら、ここも合わせる
