"""統計の流れ（src/koten/plan/storyline.py。設計 §6.4・R2-4〜R2-9・R2-34）。

悩みのテーマから、今の値と昔と比べる組をコードが選び、数の無い要約（brief）と、昔と比べられない
今の値の区切りの一文の材料を作る。系列と数は tests/s_fixture.py の試しのもの。
"""

from __future__ import annotations

import re
from dataclasses import asdict
from datetime import UTC, datetime

import pytest

from koten.config import DEFAULT_CONFIG_DIR
from koten.db import HUMAN_CHECKER, connect, load_series, load_stats
from koten.embed.encoder import HashEncoder
from koten.plan.storyline import (
    BRIEF_MAX,
    LABEL_MAX,
    SMALL,
    Item,
    StorylineError,
    break_of,
    choose,
    make_brief,
    norm_survey,
    short_label,
    small_move,
)
from koten.stats.keys import resolve_key
from koten.stats.series import meta_dir_for, parse_points, parse_series
from tests.s_fixture import S_STATS, load_s
from tests.stat_keys_fixture import point_row, series_row

WORRY = "仕事の量が多すぎて業務が終わらない"
THEMES = ["仕事の量", "時間・忙しさ"]
NOW = datetime(2026, 11, 1, tzinfo=UTC)

# 架空の調査C の組にできる系列（テーマの順位 1）
C_PAIR = {
    "series_id": "c_pair",
    "themes": "時間・忙しさ",
    "label": "急いで仕事を片づけた人の割合",
    "unit": "%",
    "survey": "架空の調査C",
    "publisher": "架空の役所",
}
C_PAIR_POINTS = [("c_pair", "2015", "1"), ("c_pair", "2025", "2")]
# 架空の調査C の今の値だけの系列（2024・2025 年だけ。テーマの順位 0）
C_NOW = [
    {**C_PAIR, "series_id": "c1", "themes": "仕事の量", "label": "仕事を家に持ち帰る人の割合"},
    {**C_PAIR, "series_id": "c2", "themes": "仕事の量", "label": "仕事の量を減らしたい人の割合"},
]
C_NOW_POINTS = [(s, y, v) for s in ("c1", "c2") for y, v in (("2024", "10.0"), ("2025", "11.0"))]
L_X = {  # stats.csv の行（架空の調査D）
    "stat_id": "l_x",
    "theme": "仕事の量",
    "label": "仕事の量が多いと感じる人の割合",
    "value": "45.0",
    "unit": "%",
    "survey": "架空の調査D",
    "year": "2025",
    "url": "https://www.example.com/d",
}
L_YEAR = {  # stats.csv の行。label の「のうち、」のあとに年が残る（R2-9）
    **L_X,
    "stat_id": "l_year",
    "label": "働く人のうち、2024年に休んだ人の割合",
    "survey": "架空の調査E",
}
L_EDGE = {**L_X, "stat_id": "l_edge", "survey": "架空の調査W", "year": "2019"}  # 6 年の端
# 就労条件総合調査（括弧の付いた名前）の 2025 年。s_leave の組の 2025 年と同じ数（R2-6）
L_LEAVE = {
    **L_X,
    "stat_id": "l_leave",
    "label": "年次有給休暇を取った日数の割合",
    "survey": "就労条件総合調査（令和7年）",
}
# 労働安全衛生調査（半角の括弧）の 2024 年。今の値の調査ごとの上限は 2 つの台帳をまたいで数える
L_STRESS24 = {
    **L_X,
    "stat_id": "l_stress24",
    "label": "強いストレスがある人の割合",
    "survey": "労働安全衛生調査(実態調査)",
    "year": "2024",
}
# s_stress と同じ調査・同じ区切りと言い方の割合
S_STRESS2 = {
    "series_id": "s_stress2",
    "themes": "仕事の量",
    "label": "強いストレスの内容に仕事の質を挙げた人の割合",
    "unit": "%",
    "survey": "労働安全衛生調査（実態調査）",
    "publisher": "厚生労働省",
    "breaks": [{"before": "2024", "note": "設問の形が変わった", "say": "問いの形が一部変わった"}],
}
S_STRESS2_POINTS = [("s_stress2", "2024", "30.1"), ("s_stress2", "2025", "28.0")]
# オーナーが確かめた増え方のある組（2015〜2025 年に増え続けた）
T_UP = {
    "series_id": "t_up",
    "themes": "仕事の量",
    "label": "仕事を急いだと感じる人の割合",
    "unit": "%",
    "survey": "架空の調査T",
    "publisher": "架空の役所",
    "checked_by": HUMAN_CHECKER,
    "trend": "増加",
    "trend_from": "2015",
    "trend_to": "2025",
    "trend_note": "同じ調査・同じ問いで、数のある年ごとに増えた",
}
T_UP_POINTS = [("t_up", "2015", "10.0"), ("t_up", "2020", "12.0"), ("t_up", "2025", "14.0")]


def sdb_of(tmp_path, **kw):
    """load_s（tests/s_fixture.py）で台帳を読み込んだ SSD。"""
    conn = connect(tmp_path / "ssd")
    load_s(conn, tmp_path, **kw)
    return conn


@pytest.fixture
def sdb(tmp_path):
    return sdb_of(tmp_path)


def choose_s(sdb, *, worry_text=WORRY, themes=THEMES, **kw):
    """既定（2026-11-01・仕事の量と時間・忙しさ・HashEncoder・s_deno を外す）で choose を呼ぶ。"""
    args = {
        "encoder": HashEncoder(),
        "query_prefix": "query: ",
        "recent": set(),
        "blocked": {},
        "skip_series": {"s_deno"},
        "now": NOW,
        **kw,
    }
    return choose(sdb, worry_text, list(themes), **args)


def test_default_two_pairs_three_now(sdb):
    line = choose_s(sdb)
    # 労働力調査は1組（s_week は今の値へ）
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"]
    assert set(line.now_keys()) == {"s_stress@2025", "s_week@2025", "s_over@2025"}
    assert line.numbers() == line.as_json()["numbers"] == 7  # 今の値 3＋組 2×2
    assert not {k.split("@")[0] for k in line.stats} & {"s_held", "s_stale", "s_deno", "s_old"}
    # 最近の回で使った系列は後ろに回すだけ
    recent = choose_s(sdb, recent={"s_long"})
    assert recent.past_keys() == ["s_leave@2015~2025", "s_long@2018~2025"]
    assert "s_over@2025" not in choose_s(sdb, blocked={"テスト": ["残業"]}).stats
    assert "s_over@2025" not in choose_s(sdb, blocked={"テスト": ["毎月勤労"]}).stats  # 調査名


def test_items_say_where_each_number_comes_from(sdb):
    line = choose_s(sdb, recent={"s_leave"})
    assert [i.kind for i in line.items] == ["now", "now", "now", "past", "past"]  # 章の順
    it = {i.key: i for i in line.items}
    assert it["s_long@2018~2025"] == Item(
        key="s_long@2018~2025",
        kind="past",
        source_id="s_long",
        label="週60時間以上働いた人の数",
        years="2018年→2025年",
        move="減った",
        survey="労働力調査",
        reason="テーマ「仕事の量」・オーナーが確かめた",
    )
    assert it["s_leave@2015~2025"].reason == (
        "テーマ「仕事の量」・AI が確かめた・最近の5回で使った（後ろに回した）"
    )
    stress = it["s_stress@2025"]
    assert (stress.source_id, stress.years, stress.move, stress.survey) == (
        "s_stress",
        "2025年",
        "",
        "労働安全衛生調査",
    )
    assert it["s_week@2025"].reason == "テーマ「時間・忙しさ」・AI が確かめた"
    assert line.stats == {k: resolve_key(sdb, k)[0] for k in it}
    assert line.as_json() == {
        "themes": THEMES,
        "brief": line.brief,
        "numbers": 7,
        "items": [asdict(i) for i in line.items],
        "breaks": [
            {
                "keys": ["s_stress@2025"],
                "text": "この数は、2024年の調査で問いの形が一部変わったので、"
                "それより前の年とは比べない",
            }
        ],
    }


def test_stats_rows_fill_in_without_double_numbers(tmp_path):
    line = choose_s(sdb_of(tmp_path, only={"s_long", "s_week", "s_stress"}))
    assert line.past_keys() == ["s_long@2018~2025"]
    assert set(line.now_keys()) == {"s_stress@2025", "s_week@2025", "l_busy"}
    assert "l_stress" not in line.stats  # s_stress@2025 と同じ調査・同じ年（R2-6）
    busy = {i.key: i for i in line.items}["l_busy"]
    assert (busy.source_id, busy.label, busy.years, busy.survey, busy.reason) == (
        "l_busy",
        "仕事が忙しくて学ぶ余裕がない人の割合",
        "2025年",
        "能力開発基本調査",
        "テーマ「時間・忙しさ」・AI が確かめた",
    )
    sdb = sdb_of(tmp_path / "b", only={"s_long", "s_week", "s_stress", "s_over"})
    line = choose_s(sdb)
    assert len(line.past_keys()) == 1 and len(line.now_keys()) == 4  # 組が足りないので今の値を4まで
    assert "l_busy" not in choose_s(sdb, blocked={"テスト": ["能力開発"]}).stats  # 調査名


def test_a_series_is_never_both_a_now_value_and_a_pair(tmp_path):
    # c_pair（架空の調査C・時間・忙しさ（テーマの順位 1）・2015 "1"・2025 "2"。組にできる）、
    # l_x（stats.csv の行：架空の調査D・仕事の量・2025）
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_leave"},
        extra_series=[C_PAIR],
        extra_points=C_PAIR_POINTS,
        stats=[L_X],
    )
    line = choose_s(sdb)
    # 数字は 6 個（今の値 2＋組 2×2）。今の値が 3 に届かないが、c_pair は組に上げない
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"]
    assert set(line.now_keys()) == {"c_pair@2025", "l_x"}
    past = {k.split("@")[0] for k in line.past_keys()}
    assert not past & {k.split("@")[0] for k in line.now_keys()}


def test_shortage_and_the_six_year_window(tmp_path):
    four = {"s_long", "s_leave", "s_stress", "s_old"}
    with pytest.raises(StorylineError, match="統計が足りない"):
        choose_s(sdb_of(tmp_path, only=four, stats=[L_EDGE]))
    sdb = sdb_of(tmp_path / "b", only=four, stats=[L_EDGE])
    line = choose_s(sdb, now=datetime(2025, 6, 1, tzinfo=UTC))
    assert "s_old@2019" in line.now_keys() and "l_edge" in line.now_keys()  # 2025 − 6 年


def test_four_numbers_are_not_enough(tmp_path):
    # 組 1・今の値 2 の数字 4 個（案C：5 個が要る）
    sdb = sdb_of(tmp_path, only={"s_long", "s_week", "s_stress"}, stats=())
    with pytest.raises(StorylineError) as e:
        choose_s(sdb)
    assert str(e.value) == (
        "統計が足りない（数字 4 個：昔と比べる組 1・今の値 2。組 1 つ以上・今の値 2 つ以上で"
        " 5 個が要る。テーマ：仕事の量、時間・忙しさ）"
    )


def test_three_pairs_when_now_values_are_short(tmp_path):
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_leave"},
        extra_series=[*C_NOW, C_PAIR],
        extra_points=[*C_NOW_POINTS, *C_PAIR_POINTS],
        stats=(),
    )
    line = choose_s(sdb)
    # c_pair の今の値は調査Cの2点（c1・c2）で止まり、今の値が 3 に届かないので組を 3 まで足す
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025", "c_pair@2015~2025"]
    assert set(line.now_keys()) == {"c1@2025", "c2@2025"} and line.numbers() == 8
    # 今の値が 3 つあれば（数字 7 個）、組は 2 のまま
    sdb = sdb_of(
        tmp_path / "b",
        only={"s_long", "s_leave", "s_over"},
        extra_series=[*C_NOW, C_PAIR],
        extra_points=[*C_NOW_POINTS, *C_PAIR_POINTS],
        stats=(),
    )
    line = choose_s(sdb)
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"]
    assert set(line.now_keys()) == {"c1@2025", "c2@2025", "s_over@2025"}


def test_a_pair_with_a_checked_trend_comes_first(tmp_path):
    # 組の候補は、増え方の確かめを最近より先に見る（最近の回で使っても先）
    sdb = sdb_of(tmp_path, extra_series=[T_UP], extra_points=T_UP_POINTS)
    line = choose_s(sdb, recent={"t_up"})
    assert line.past_keys() == ["t_up@2015~2025", "s_long@2018~2025"]
    assert {i.key: i for i in line.items}["t_up@2015~2025"].reason == (
        "テーマ「仕事の量」・オーナーが確かめた・最近の5回で使った（後ろに回した）"
        "・増え方を確かめてある"
    )
    # 同じ調査のもう 1 つは今の値（増え方は言わないので、理由にも書かない）
    t_up2 = {**T_UP, "series_id": "t_up2", "label": "仕事を急ぐ日が多い人の割合"}
    points = [("t_up2", y, v) for _, y, v in T_UP_POINTS]
    sdb = sdb_of(tmp_path / "b", extra_series=[T_UP, t_up2], extra_points=[*T_UP_POINTS, *points])
    (now,) = [i for i in choose_s(sdb).items if i.kind == "now" and i.survey == "架空の調査T"]
    assert now.reason == "テーマ「仕事の量」・オーナーが確かめた"


def test_the_old_point_of_a_pair_is_five_years_or_more_before(tmp_path):
    g5 = {**C_PAIR, "series_id": "g5", "themes": "仕事の量", "survey": "架空の調査G5"}
    g4 = {**C_PAIR, "series_id": "g4", "themes": "仕事の量", "survey": "架空の調査G4"}
    points = [("g5", "2020", "1"), ("g5", "2025", "2"), ("g4", "2021", "1"), ("g4", "2025", "2")]
    sdb = sdb_of(
        tmp_path, only={"s_long", "s_stress"}, extra_series=[g5, g4], extra_points=points, stats=()
    )
    line = choose_s(sdb)
    assert line.past_keys() == ["s_long@2018~2025", "g5@2020~2025"]
    assert set(line.now_keys()) == {"s_stress@2025", "g4@2025"}  # 4 年前の点とは組にしない


def test_survey_limits_and_same_numbers_use_the_normalized_survey_name(tmp_path):  # R2-6
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_leave", "s_stress"},
        extra_series=[S_STRESS2],
        extra_points=S_STRESS2_POINTS,
        stats=(L_LEAVE, L_STRESS24, *S_STATS),
    )
    line = choose_s(sdb)
    # l_leave は s_leave の組の 2025 年と同じ数。l_stress24 は、労働安全衛生調査の今の値が
    # 系列でもう 2 つあるので入らない（どちらも名前の括弧は見ない）
    assert set(line.now_keys()) == {"s_stress@2025", "s_stress2@2025", "l_busy"}


def test_small_move():  # 2026-12-06 オーナー「はい」：始めの値の 5% 未満は「動きが小さい」
    assert small_move("30.4", "31.0")  # 約 2%
    assert not small_move("32.3", "40.8")  # 約 26%
    assert small_move("100", "104.9")
    assert not small_move("100", "105")  # ちょうど 5% は小さくない
    assert small_move("100", "95.1")  # 下がるときも同じ
    assert small_move("-10", "-10.4")  # 始めが負の数でも、始めの値の大きさで比べる
    assert small_move("0", "0")
    assert not small_move("0", "0.1")  # 0 からの動きは小さくない
    assert not small_move("x", "1")  # 数として読めなければ、小さいとは言わない


def test_a_pair_that_barely_moved_goes_behind_in_the_same_survey(tmp_path):
    # 同じ調査（組は 1 つ）の 2 系列。悩みの文に近い方がほぼ動いていなければ、動いた方を組にする
    # （W0011：賃金が減った人の割合 30.4→31.0 より、増えた人の割合 32.3→40.8。2026-12-06 オーナー）
    near = {
        **C_PAIR,
        "series_id": "w_near",
        "themes": "仕事の量",
        "survey": "架空の調査W",
        "label": "業務が終わらない人の割合",
    }
    far = {**near, "series_id": "w_far", "label": "通勤の時間が長い人の割合"}

    def pick(near_2025, tmp):
        points = [
            ("w_near", "2015", "30.4"),
            ("w_near", "2025", near_2025),
            ("w_far", "2015", "32.3"),
            ("w_far", "2025", "40.8"),
        ]
        sdb = sdb_of(
            tmp,
            only={"s_long", "s_stress", "s_over"},
            extra_series=[near, far],
            extra_points=points,
        )
        line = choose_s(sdb)
        return [k for k in line.past_keys() if k.startswith("w_")], line

    # どちらも動いていれば、今までどおり悩みの文に近い方
    keys, _ = pick("38.0", tmp_path / "a")
    assert keys == ["w_near@2015~2025"]
    # 近い方がほぼ動いていなければ（2%）、動いた方
    keys, line = pick("31.0", tmp_path / "b")
    assert keys == ["w_far@2015~2025"]
    assert "w_near@2025" in line.now_keys()  # 近い方は今の値にはなれる


def test_a_barely_moved_pair_still_comes_when_nothing_else_can(tmp_path):
    # ほかに組にできる候補が無ければ、動きの小さい組も選び、理由にそう書く
    near = {
        **C_PAIR,
        "series_id": "w_near",
        "themes": "仕事の量",
        "survey": "架空の調査W",
        "label": "業務が終わらない人の割合",
    }
    points = [("w_near", "2015", "30.4"), ("w_near", "2025", "31.0")]
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_stress", "s_week", "s_over"},
        extra_series=[near],
        extra_points=points,
    )
    line = choose_s(sdb)
    assert "w_near@2015~2025" in line.past_keys()
    item = {i.key: i for i in line.items}["w_near@2015~2025"]
    assert item.reason.endswith(SMALL)


def _now_only(sid, label, survey, **cells):
    """2024・2025 年だけの系列（組にならない。今の値だけ）。テーマの順位 1。"""
    return {
        "series_id": sid,
        "themes": "時間・忙しさ",
        "label": label,
        "unit": "%",
        "survey": survey,
        "publisher": "架空の役所",
        **cells,
    }


def test_closeness_only_breaks_ties(tmp_path):
    far = _now_only("a_far", "通勤の時間が長いと感じる人の割合", "架空の調査F")
    close = _now_only("z_close", "業務が終わらないと感じる人の割合", "架空の調査G")
    owner = _now_only(
        "b_owner", "通勤の時間を短くしたい人の割合", "架空の調査K", checked_by=HUMAN_CHECKER
    )
    points = [
        (s, y, v)
        for s in ("a_far", "z_close", "b_owner")
        for y, v in (("2024", "1.0"), ("2025", "2.0"))
    ]
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_leave"},
        extra_series=[far, close, owner],
        extra_points=points,
        stats=(),
    )
    # 同じ順位の 2 系列は、悩みの文と bigram の重なる label が先。オーナーの行は近さに関係なく先
    assert choose_s(sdb).now_keys() == ["b_owner@2025", "z_close@2025", "a_far@2025"]
    assert choose_s(sdb, worry_text="通勤の時間が長い").now_keys() == [
        "b_owner@2025",
        "a_far@2025",
        "z_close@2025",
    ]
    # 最近の回で使った系列は、オーナーの行でも後ろに回す
    assert choose_s(sdb, recent={"b_owner"}).now_keys() == [
        "z_close@2025",
        "a_far@2025",
        "b_owner@2025",
    ]


def test_norm_survey():
    assert norm_survey("毎月勤労統計調査（2025年分結果確報）") == "毎月勤労統計調査"
    assert norm_survey("就労条件総合調査(令和7年)") == "就労条件総合調査"
    assert norm_survey("労働安全衛生調査（実態調査）") == "労働安全衛生調査"
    assert norm_survey("日本財団18歳意識調査 第78回") == "日本財団18歳意識調査第78回"


def test_brief_has_no_numbers_or_years(sdb):
    line = choose_s(sdb)
    vals = {
        str(d[k]) for d in line.stats.values() for k in ("value", "value1", "value2") if d.get(k)
    }
    assert (
        not any(v in line.brief for v in vals)
        and not re.search(r"[0-9]{4}", line.brief)
        and len(line.brief) <= 500
    )
    assert "昔と比べる：" in line.brief and "減った" in line.brief


def test_brief_lines_and_the_limit():
    def item(kind, label, move=""):
        return Item(f"k_{label[:2]}", kind, "x", label, "", move, "", "")

    assert make_brief([item("now", "残業時間の平均"), item("past", "人の数", "減った")]) == (
        "今の値：残業時間の平均\n昔と比べる：人の数は減った"
    )
    # 500 字を超える行（6 つ目）から後ろは入れない（短い 7 つ目も）
    long = [item("now", ch * LABEL_MAX) for ch in "あいうえおか"]
    got = make_brief([*long, item("now", "短い")])
    assert got == "\n".join(f"今の値：{ch * LABEL_MAX}" for ch in "あいうえお")
    assert len(got) <= BRIEF_MAX


def test_a_period_clause_never_reaches_the_brief(tmp_path):
    # R2-9。「20代」「10人以上」のような数は残る（外すのは値と期）
    head = "2024年度の1年間に、自己啓発をした労働者の割合"
    assert short_label(head) == "自己啓発をした労働者の割合"
    assert short_label("働く人のうち、2024年に休んだ人の割合") == "2024年に休んだ人の割合"
    assert short_label("会社のうち、20代の社員のうち、10人以上で働く人の割合") == (
        "10人以上で働く人の割合"
    )
    assert short_label("あ" * 100) == "あ" * LABEL_MAX
    # L_YEAR：stats.csv の行（仕事の量・label「働く人のうち、2024年に休んだ人の割合」・
    # 架空の調査E・2025）。年が残らなければ l_busy より先に選ばれる。系列の label の 4 桁の数も
    big = {**C_PAIR, "series_id": "s_big", "themes": "仕事の量", "survey": "架空の調査Z",
           "label": "従業員1000人以上の会社で働く人の割合"}  # fmt: skip
    sdb = sdb_of(
        tmp_path,
        only={"s_long", "s_week", "s_stress"},
        extra_series=[big],
        extra_points=[("s_big", "2024", "1"), ("s_big", "2025", "2")],
        stats=(*S_STATS, L_YEAR),
    )
    line = choose_s(sdb)
    assert not {"l_year", "s_big@2025"} & set(line.stats)
    assert not re.search(r"[0-9０-９]{4}", line.brief) and "l_busy" in line.stats


def test_brief_is_the_same_when_only_numbers_change(tmp_path):  # Review Focus 5
    assert (
        choose_s(sdb_of(tmp_path / "b", extra_points=[("s_long", "2025", "250")])).brief
        == choose_s(sdb_of(tmp_path)).brief
    )


def test_real_ledgers_give_enough_for_work_themes(tmp_path):  # 実の台帳のゆるい test（R2-23）
    real = connect(tmp_path / "ssd")
    load_series(real, DEFAULT_CONFIG_DIR, meta_dir_for(DEFAULT_CONFIG_DIR))
    load_stats(real, DEFAULT_CONFIG_DIR / "stats.csv")
    line = choose_s(
        real, skip_series={"lfs_at_work_employees"}, now=datetime(2026, 11, 29, tzinfo=UTC)
    )
    assert (
        len(line.past_keys()) >= 1
        and len(line.now_keys()) >= 2
        and not any(k.startswith("lfs_at_work_employees") for k in line.stats)
    )
    assert not re.search(r"[0-9０-９]{4}", line.brief) and len(line.brief) <= BRIEF_MAX


def test_now_values_carry_the_break_sentence(tmp_path):  # R2-34
    # S_STRESS2：s_stress と同じ調査・同じ区切りと say の割合（仕事の量・2024 "30.1"・2025 "28.0"）
    four = {"s_long", "s_leave", "s_stress", "s_over"}
    sdb = sdb_of(tmp_path, only=four, extra_series=[S_STRESS2], extra_points=S_STRESS2_POINTS)
    line = choose_s(sdb)
    it = {i.key: i for i in line.items}
    stress = it["s_stress@2025"]
    assert (stress.break_year, stress.break_say) == ("2024年", "問いの形が一部変わった")
    assert line.break_sentences() == [
        "この2つの割合は、2024年の調査で問いの形が一部変わったので、それより前の年とは比べない"
    ]
    assert it["s_over@2025"].break_year == ""  # 比べられないが、言える区切りが台帳に無い
    groups = [sorted(b["keys"]) for b in line.as_json()["breaks"]]
    assert groups == [["s_stress2@2025", "s_stress@2025"]]
    # 割合でない今の値が混ざれば「数」
    hours = {**S_STRESS2, "label": "強いストレスを感じた時間の平均", "unit": "時間"}
    sdb = sdb_of(tmp_path / "b", only=four, extra_series=[hours], extra_points=S_STRESS2_POINTS)
    assert choose_s(sdb).break_sentences() == [
        "この2つの数は、2024年の調査で問いの形が一部変わったので、それより前の年とは比べない"
    ]
    # 別の調査なら、同じ区切りの年と言い方でも別の文
    other = {**S_STRESS2, "survey": "架空の調査B"}
    sdb = sdb_of(tmp_path / "c", only=four, extra_series=[other], extra_points=S_STRESS2_POINTS)
    one = "この数は、2024年の調査で問いの形が一部変わったので、それより前の年とは比べない"
    assert choose_s(sdb).break_sentences() == [one, one]


# --- 区切りの一文の材料（break_of。R2-34） --------------------------------------------------


def _series(breaks, period_kind="年"):
    return parse_series([series_row(series_id="x", label="仕事の量を挙げた人の割合", unit="%",
                                    survey="架空の調査", publisher="架空の役所", breaks=breaks,
                                    period_kind=period_kind)])[0]  # fmt: skip


def _points(*periods, labels=()):
    rows = [point_row("x", y, "1") for y in periods]
    for r, label in zip(rows, labels, strict=False):
        r["src_label"] = label
    return parse_points(rows)


def test_break_of_follows_the_start_of_the_newest_segment():
    said = {"before": "2024", "note": "設問の形が変わった", "say": "問いの形が一部変わった"}
    got = ("2024年", "問いの形が一部変わった")
    # 区切りの最初の点より前に点が無い：before が最初の点の年まで
    assert break_of(_series([said]), _points("2024", "2025"), "2025") == got
    in_fy = break_of(_series([said], "年度"), _points("2024", "2025"), "2025")
    assert in_fy == ("2024年度", "問いの形が一部変わった")
    # say の無い区切りは決まった言い方
    plain = _series([{"before": "2024", "note": "設問の形が変わった"}])
    assert break_of(plain, _points("2024", "2025"), "2025") == ("2024年", "調べ方が変わった")
    # 前の点と、区切りの最初の点のあいだの区切りが 2 つなら新しいほう
    two = _series([{"before": "2016", "note": "a", "say": "郵送で答えるようになった"}, said])
    assert break_of(two, _points("2015", "2024", "2025"), "2025") == got
    # 同じ区切りの中に 5 年以上前の数のある点があれば（比べられる）付けない。4 年前なら付ける
    old = _series([{"before": "2016", "note": "a"}])
    assert break_of(old, _points("2015", "2020", "2025"), "2025") == ("", "")
    four = _series([{"before": "2021", "note": "a", "say": "郵送で答えるようになった"}])
    got4 = ("2021年", "郵送で答えるようになった")
    assert break_of(four, _points("2015", "2021", "2025"), "2025") == got4
    # 区切りが見出しの変化だけ（台帳の区切りは前の点より古い）なら付けない
    drift = _points("2015", "2020", "2024", "2025", labels=("計", "計", "総数", "総数"))
    assert break_of(old, drift, "2025") == ("", "")
    assert break_of(_series([]), _points("2024", "2025"), "2025") == ("", "")
