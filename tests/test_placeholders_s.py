"""形式 S の記号（統計の名前・数・年・動き、研究の短い一文、先人、問い・答え・提案）。

SSD は tests/s_fixture.py の s_env（系列・研究・的）。短い言い方と先人の行は、その config に
オーナーが確かめた行として書く。鍵・ID は S の企画が実際に持つもの（s_long@2018~2025 など）。
"""

from __future__ import annotations

import csv
import shutil
from dataclasses import replace

import pytest

import koten.plan.planner as planner_mod
from koten.config import REPO_ROOT
from koten.db import connect
from koten.findings import finding_shas
from koten.script.data import EpisodeData
from koten.script.gates import resolver_for
from koten.script.placeholders import (
    STAT_KINDS,
    UnresolvedPlaceholder,
    marks,
    stat_keys,
    stat_refs,
)
from koten.senjin import SENJIN_COLUMNS, SENJIN_FILE
from koten.shortlines import (
    OPTIONAL_KINDS,
    SHORT_COLUMNS,
    SHORT_FILE,
    ShortLine,
    base_rows,
    proposal_ref,
    ref_sha_of,
)
from tests.s_fixture import T_AFTER, T_OTHER
from tests.s_fixture import s_env as make_s_env
from tests.short_fixture import owner_row, write_short
from tests.test_plan import NOW, make_planner
from tests.test_plan_s import S_CFG, owned
from tests.test_senjin import write_senjin

SERIES_SAY = {
    "s_long": "週60時間以上働いた人の数",
    "s_leave": "年次有給休暇を取った日数の割合",
    "s_stress": "強いストレスの内容に仕事の量を挙げた人の割合",
    "s_week": "働く人が週に働いた時間の平均",
    "s_over": "1か月の残業時間の平均",
}
FINDING_SHORT = {
    "FN-s-why": dict(
        say_ja="仕事の量が多いと感じている人ほど、仕事の気がかりを家に持ち帰りやすい傾向があった。",
        pop_point_ja="ヨーロッパの会社員300人に尋ねたもの",
        limits_point_ja="ヨーロッパの働く人だけで、日本の働く人に当てはまるかは分からない",
    ),
    "FN-s-try": dict(
        say_ja="仕事のあとに仕事以外へ頭を向けるよう伝えた組は、夜に仕事を考える時間がやや短かった。",
        pop_point_ja="ドイツの会社員120人に試してもらったもの",
        limits_point_ja="ヨーロッパの働く人だけで、日本の働く人に当てはまるかは分からない",
    ),
}
for _fid, _claim in (
    (
        "FN-s-study1",
        "仕事のあとに仕事のメールを読む人ほど、仕事から気持ちを離しにくい傾向があった。",
    ),
    (
        "FN-s-study2",
        "終わっていない仕事が多い週ほど、週末に仕事から気持ちを離しにくい傾向があった。",
    ),
):
    FINDING_SHORT[_fid] = {**FINDING_SHORT["FN-s-why"], "say_ja": _claim}
WHO = "毎晩、その日の行いを振り返って書き留めた人だ。"


@pytest.fixture(autouse=True)
def _targets_by_tier(monkeypatch):
    """的は「研究の段・鍵の順」で選ばれる前提（t_after が先。tests/test_plan_s.py と同じ）。"""
    real = planner_mod.choose_target
    monkeypatch.setattr(
        planner_mod, "choose_target", lambda *a, **k: real(*a, **{**k, "encoder": None})
    )


@pytest.fixture
def s_env(settings_file, tmp_path):
    return make_s_env(settings_file, tmp_path)


def short_row(kind, ref, bases, **vals):
    row = {c: "" for c in SHORT_COLUMNS}
    sid = f"{kind}:{ref}"
    row.update(short_id=sid, kind=kind, ref_id=ref, ref_sha=ref_sha_of(kind, bases[sid]), **vals)
    return owner_row(row)


def write_shorts(config_dir, *, skip=()):
    bases = base_rows(config_dir)
    rows = [short_row("series", sid, bases, say_ja=say) for sid, say in SERIES_SAY.items()]
    rows += [short_row("finding", fid, bases, **v) for fid, v in FINDING_SHORT.items()]
    rows.append(
        short_row(
            "senjin",
            "SJ-m",
            bases,
            who_ja=WHO,
            source_url="https://www.gutenberg.org/ebooks/148",
            source_where="第9章",
            evidence="Gutenberg 版 第9章の本文",
        )
    )
    write_short(config_dir, [r for r in rows if r["short_id"] not in skip])


def without_story(plan):
    """物語の章のあらすじ・人物の状況の ID と指紋を外した企画（段3-4 より前に作った企画と同じ形。
    台本は今までの物語の章の書き方で書く）。"""
    chapters = [
        {**c, "synopsis_ids": [], "scene_ids": []} if c["role"] == "story" else c
        for c in plan["chapters"]
    ]
    return {**plan, "chapters": chapters, "synopses": {}, "scenes": {}}


def with_why(plan, conn):
    """対処法の章（t_after）で、なぜの研究（FN-s-why）も読む企画。答えが 2 つ以上ある回は、研究を
    1 つの答えに 1 つまでにするが、答えが 1 つの回と前の企画は両方を読むので、その形も同じ企画で
    検査する。"""
    chapters = [
        {
            **c,
            "finding_ids": ["FN-s-why", *c["finding_ids"]],
            "basis": {**c["basis"], "why": "FN-s-why"},
        }
        if c["role"] == "coping"
        else c
        for c in plan["chapters"]
    ]
    shas = finding_shas(conn, ["FN-s-why"])
    return {**plan, "chapters": chapters, "findings": {**plan["findings"], **shas}}


def planned(s_env, *, skip=()):
    """t_after と t_other の形式 S の企画を保存し、先人 SJ-m と短い言い方を台帳に書く。企画は
    あらすじ・人物の状況の行の無い形（without_story）で、対処法の章はなぜの研究も読む（with_why）。
    行のある企画は tests/test_script_s_story.py が、台帳に行を書いて refresh_story で作る。"""
    # 系列の元の行（短い言い方の ref_sha の元）は、s_fixture.load_s が書いた台帳から写す
    series = s_env.config_dir.parent.parent / "series" / "config" / "stat_series.csv"
    shutil.copy(series, s_env.config_dir / "stat_series.csv")
    write_senjin(s_env.config_dir, owned(senjin_id="SJ-m", targets="t_after"))
    write_shorts(s_env.config_dir, skip=skip)
    p = make_planner(s_env, cfg=S_CFG)
    plan = with_why(without_story(p.plan("S", worry_id="W0007", now=NOW)), p.conn)
    return p.save(plan, now=NOW)


def load(s_env, eid):
    return EpisodeData.load(connect(s_env.ssd_root), s_env.ssd_root, eid, s_env.config_dir)


SAY = (
    "仕事が終わったあと、仕事の作業ややりとりをしない時間を決める。その時間に仕事の嫌なことが"
    "浮かんだら、仕事でないことに頭を向ける。"
)


def say_data(data, tid="t_after"):
    """的 tid の提案に、短い文に分けた言い方（オーナーが確かめた行）がある回。"""
    proposal = data.targets[tid]["proposal"]
    ref = proposal_ref(tid, proposal)
    row = short_row("proposal", ref, {f"proposal:{ref}": {"text": proposal["text"]}}, say_ja=SAY)
    return replace(data, short={**data.short, row["short_id"]: ShortLine(**row)})


@pytest.fixture
def s_data(s_env):
    return load(s_env, planned(s_env))


def test_stat_marks(s_data):
    r = resolver_for(s_data)
    assert r.resolve("{{stat_year:s_long@2025}}") == "2025年"
    assert r.resolve("{{stat_year:s_long@2018}}") == "2018年"
    assert r.resolve("{{stat_move:s_long@2018~2025}}") == "減った"
    assert r.resolve("{{stat_name:s_long@2025}}") == SERIES_SAY["s_long"]
    assert r.speak("{{stat_name:s_long@2018~2025}}") == SERIES_SAY["s_long"]
    assert r.resolve("{{stat_value:s_long@2018}}") == "398万人"
    assert r.resolve("{{stat_value:s_long@2025}}") == "253万人"
    assert r.resolve("{{stat_src:s_long@2018~2025}}") == "労働力調査（総務省統計局）"
    with pytest.raises(UnresolvedPlaceholder, match="年の記号"):
        r.resolve("{{stat_value:s_long@2018~2025}}")
    with pytest.raises(UnresolvedPlaceholder, match="年の記号"):
        r.resolve("{{stat_year:s_long@2018~2025}}")
    with pytest.raises(UnresolvedPlaceholder, match="比べる記号"):
        r.resolve("{{stat_move:s_long@2025}}")


def test_stat_value_of_an_index_has_no_unit():
    from koten.script.placeholders import Resolver

    point = {"kind": "point", "value": "101.5", "unit": "指数（2020年＝100）"}
    row = {"value": "5", "unit": "%", "year": "2024", "survey": "調査"}
    r = Resolver({}, {"x@2025": point, "st": row}, {})
    assert r.resolve("{{stat_value:x@2025}}") == "101.5"
    assert r.resolve("{{stat_value:st}}") == "5%"
    assert r.resolve("{{stat_year:st}}") == "2024年"
    assert r.resolve("{{stat_src:st}}") == "調査"
    with pytest.raises(UnresolvedPlaceholder, match="年が無い"):
        Resolver({}, {"st": {"value": "5", "unit": "%"}}, {}).resolve("{{stat_year:st}}")


def test_endpoint_keys_loaded(s_data):
    assert {"s_long@2018", "s_long@2025", "s_leave@2015", "s_leave@2025"} <= set(s_data.stats)
    assert set(s_data.plan["stats"]) <= set(s_data.stats) and s_data.stat_issues == []


def test_missing_short_line(s_env):
    data = load(s_env, planned(s_env, skip=("finding:FN-s-why",)))
    want = {"short_id": "finding:FN-s-why", "kind": "finding", "ref_id": "FN-s-why"}
    assert {**want, "state": "missing"} in data.short_missing
    r = resolver_for(data)
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        r.resolve("{{finding_say:FN-s-why}}")
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        r.resolve("{{finding_pop_point:FN-s-why}}")
    assert r.resolve("{{finding_say:FN-s-try}}") == FINDING_SHORT["FN-s-try"]["say_ja"]


def test_missing_series_short_line_stops_the_name(s_env):
    data = load(s_env, planned(s_env, skip=("series:s_long",)))
    assert "series:s_long" in {m["short_id"] for m in data.short_missing}
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        resolver_for(data).resolve("{{stat_name:s_long@2025}}")


def test_all_short_lines_present(s_data):
    # 無いのは、研究の「誰に何をしたか」の一文と、提案を短い文に分けた行だけ（無くても台本は書ける）
    assert {m["kind"] for m in s_data.short_missing} == {"finding_how", "proposal"}
    assert {m["kind"] for m in s_data.short_missing} == set(OPTIONAL_KINDS)
    r = resolver_for(s_data)
    for kind, col in (
        ("finding_say", "say_ja"),
        ("finding_pop_point", "pop_point_ja"),
        ("finding_limits_point", "limits_point_ja"),
    ):
        assert r.resolve(f"{{{{{kind}:FN-s-why}}}}") == FINDING_SHORT["FN-s-why"][col]
    assert r.resolve("{{senjin_who:SJ-m}}") == WHO


def test_proposal_say(s_data):
    """提案を短い文に分けた言い方：確かめた行があり、企画の提案の文が行の元の文と同じときだけ。"""
    here = "{{proposal_say:t_after}}"
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        resolver_for(s_data).resolve(here)  # 行が無い
    data = say_data(s_data)
    assert list(data.short)[-1] == "proposal:t_after/FN-s-try"  # 試した研究の手の文の行
    assert resolver_for(data).resolve(here) == SAY
    # 企画のあとで的の一覧の文が変わり、行の元の文が企画の文と違う
    proposal = {**data.targets["t_after"]["proposal"], "text": "別の提案をする"}
    changed = {**data.targets, "t_after": {**data.targets["t_after"], "proposal": proposal}}
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        resolver_for(replace(data, targets=changed)).resolve(here)


def test_thesis_and_senjin_marks(s_data):
    r = resolver_for(s_data)
    plan = s_data.plan
    assert set(s_data.targets) == {"t_after", "t_other"}
    assert r.resolve("{{answer:t_other}}") == T_OTHER["answer"]
    assert r.resolve("{{answer:t_after}}") == T_AFTER["answer"]
    assert plan["thesis"]["target_id"] == "t_after"  # 回の的（気持ちの面）。t_other は 2 つ目
    assert r.resolve("{{proposal:t_after}}") == plan["thesis"]["proposal"]["text"]
    assert r.resolve("{{proposal:t_other}}") == plan["thesis"]["extra"]["proposal"]["text"]
    assert r.resolve("{{question:t_after}}") == T_AFTER["questions"][0]["first"]
    assert r.resolve("{{question2:t_after}}") == T_AFTER["questions"][0]["second"]
    s = s_data.senjin["SJ-m"]
    assert r.resolve("{{senjin_name:SJ-m}}") == s.person_ja
    assert r.resolve("{{senjin:SJ-m}}") == s.text_ja
    assert r.speak("{{senjin_src:SJ-m}}") == s.source_ja
    for text in ("{{answer:t_lonely}}", "{{senjin:SJ-none}}", "{{senjin_who:SJ-none}}"):
        with pytest.raises(UnresolvedPlaceholder):
            r.resolve(text)
    with pytest.raises(UnresolvedPlaceholder, match="企画に無い的"):
        r.resolve("{{question:t_lonely}}")
    with pytest.raises(UnresolvedPlaceholder, match="企画に無い先人"):
        r.resolve("{{senjin_name:SJ-none}}")


def test_changed_senjin_is_an_issue(s_env):
    eid = planned(s_env)
    assert load(s_env, eid).senjin_issues == []
    write_senjin(
        s_env.config_dir, owned(senjin_id="SJ-m", targets="t_after", text_ja="別のしたこと")
    )
    data = load(s_env, eid)
    assert any("先人の行が変わった" in x for x in data.senjin_issues)
    assert data.senjin["SJ-m"].text_ja == "別のしたこと"  # 今の行を使う


def test_unchecked_senjin_row_is_left_out(s_env):
    eid = planned(s_env)
    # オーナーの印の無い行（draft）と、確かめたあとで文だけ書き換えた行（印の指紋が合わない）
    for row in (
        {"senjin_id": "SJ-m", "targets": "t_after"},
        {**owned(senjin_id="SJ-m", targets="t_after"), "text_ja": "印のあとで書き換えた"},
    ):
        write_senjin(s_env.config_dir, row)
        data = load(s_env, eid)
        assert data.senjin == {}
        assert data.senjin_issues == [
            "先人の行 SJ-m はオーナーの確かめ済みでない"
            "（台本で使わない。uv run koten senjin list で確かめる）"
        ]
        with pytest.raises(UnresolvedPlaceholder, match="企画に無い先人"):
            resolver_for(data).resolve("{{senjin:SJ-m}}")


def test_senjin_missing_from_the_ledger_is_an_issue(s_env):
    eid = planned(s_env)
    with (s_env.config_dir / SENJIN_FILE).open("w", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=list(SENJIN_COLUMNS)).writeheader()
    data = load(s_env, eid)
    assert any("先人の台帳に無い" in x for x in data.senjin_issues) and data.senjin == {}


def test_load_without_config_dir_has_no_s_extras(s_env):
    eid = planned(s_env)
    data = EpisodeData.load(connect(s_env.ssd_root), s_env.ssd_root, eid)
    assert (data.short, data.short_missing, data.senjin, data.senjin_issues, data.targets) == (
        {},
        [],
        {},
        [],
        {},
    )
    assert "s_long@2018" in data.stats  # 比べる記号の 2 点は config_dir が無くても入る


def test_marks_order_and_dedup():
    assert marks("{{answer:a}}と{{stat_value:x@2020}}、{{answer: a }}") == [
        ("answer", "a"),
        ("stat_value", "x@2020"),
    ]
    text = "{{stat:a}}{{stat_name: b@2020 }}{{finding_say:FN-1}}{{stat_year:b@2020}}{{stat_src:a}}"
    assert stat_refs(text) == ["a", "b@2020"]
    assert stat_keys(text) == ["a"]  # 今の stat_keys は {{stat:}} だけ
    assert set(STAT_KINDS) >= {"stat", "stat_value"}


def test_marks_do_not_overlap_and_ignore_unknown():
    assert marks("{{question2:t}}{{question:t}}{{nothing:t}}") == [
        ("question2", "t"),
        ("question", "t"),
    ]


def test_short_lines_file_is_read_from_the_config(s_env):
    planned(s_env)
    assert (s_env.config_dir / SHORT_FILE).exists() and REPO_ROOT.exists()


def test_equal_values_read_naturally_in_the_compare_template(s_data):
    """M7：2 つの数が同じとき、プロンプトの比べる文の形（…{{stat_value:年2}}に{{stat_move}}。）が
    「…に変わらなかった。」にならない。"""
    from dataclasses import replace

    from koten.script.placeholders import UNCHANGED

    stats = {k: dict(v) for k, v in s_data.stats.items()}
    stats["s_long@2018"]["value"] = stats["s_long@2025"]["value"]
    stats["s_long@2018~2025"]["move"] = UNCHANGED
    r = resolver_for(replace(s_data, stats=stats))
    template = (
        "{{stat_name:s_long@2018~2025}}は、{{stat_year:s_long@2018}}の{{stat_value:s_long@2018}}"
        "から、{{stat_year:s_long@2025}}には{{stat_value:s_long@2025}}に"
        "{{stat_move:s_long@2018~2025}}。"
    )
    assert r.resolve(template) == (
        "週60時間以上働いた人の数は、2018年の253万人から、2025年には253万人になり、変わらなかった。"
    )
    assert "に変わらなかった" not in r.resolve(template)
    assert r.resolve("{{stat_move:s_long@2018~2025}}") == "なり、変わらなかった"
    # 動きのある組は今のまま
    assert resolver_for(s_data).resolve("{{stat_move:s_long@2018~2025}}") == "減った"


def test_target_changed_after_planning_is_a_g6_note(s_env):
    """M5：企画のあとで的の一覧（coping_targets.yaml）の的が変わった・無くなったら、統計・研究・
    先人と同じに「企画のあとで…」の注にし、人の確かめ（G6）に回す。台本は企画のときの文で書く。"""
    from koten.script import gates
    from tests.s_fixture import T_LONELY, write_targets

    eid = planned(s_env)
    assert load(s_env, eid).target_issues == []
    edited = {**T_AFTER, "answer": T_AFTER["answer"] + "（直した）"}
    write_targets(s_env.config_dir, [edited, T_OTHER, T_LONELY], owner=["t_after"])
    data = load(s_env, eid)
    assert data.target_issues == ["t_after：企画のあとで的の文が変わった（企画のときの文を使う）"]
    assert resolver_for(data).resolve("{{answer:t_after}}") == T_AFTER["answer"]
    g6 = gates.g6_review(data, {"chapters": []})
    assert g6["review_required"]
    assert "的 t_after：企画のあとで的の文が変わった（企画のときの文を使う）" in g6["reasons"]
    write_targets(s_env.config_dir, [T_AFTER, T_LONELY], owner=["t_after"])
    assert load(s_env, eid).target_issues == [
        "t_other：企画のあとで的の一覧から無くなった（企画のときの文を使う）"
    ]


# --- 背景の事実の文を、形式 S ではである調で読む（オーナーの見直し②） --------------------------

AUTO_WORKS = [
    {  # 訳書：訳の事実ともとの題の事実
        "work_id": "aozora:100",
        "title": "茶の書",
        "license": "PD_JP",
        "url": "u",
        "translator_ids": ["aozora:person:000013"],
        "original_title": "THE BOOK",
        "first_pub": "「架空誌」1906（明治39）年5月",
    },
    {  # 続けて載った作品：初出（「…から載った」）と、世に出てからの年
        "work_id": "aozora:101",
        "title": "随想",
        "license": "PD_JP",
        "url": "u",
        "translator_ids": [],
        "first_pub": "「文學界」1938（昭和13）年6月号～1941（昭和16）年11月号",
    },
    {  # 1 度だけ載った作品：初出（「最初に載ったのは…だ」）
        "work_id": "aozora:102",
        "title": "夜の机",
        "license": "PD_JP",
        "url": "u",
        "translator_ids": [],
        "first_pub": "「架空誌」1906（明治39）年5月",
    },
]
AUTO_PERSONS = [
    {"person_id": "aozora:person:000011", "canonical_id": "aozora:person:000011",
     "name": "太宰治", "birth_date": "1909-06-19", "death_date": "1948-06-13"},
    {"person_id": "aozora:person:000013", "canonical_id": "aozora:person:000013",
     "name": "村岡博", "birth_date": "1895", "death_date": "1946"},
]  # fmt: skip


def auto_facts():
    """facts/store.py の自動の事実の文を、どの形も 1 つずつ作る。"""
    from datetime import date

    from koten.facts.store import derive_auto

    facts, _ = derive_auto(AUTO_WORKS, AUTO_PERSONS, date(2026, 12, 10))
    return {f.fact_id: f for f in facts}


def plain_expected(facts):
    years = facts["A-w101-years_since"].slots["number"]
    return {
        "A-p000011-lifespan": "太宰治は1909年に生まれ、1948年に亡くなった。",
        "A-p000013-lifespan": "村岡博は1895年に生まれ、1946年に亡くなった。",
        "A-w100-translation": "ここで読む『茶の書』は、村岡博による日本語訳だ。",
        "A-w100-original_title": "『茶の書』のもとの題は『THE BOOK』だ。",
        "A-w101-first_pub": "『随想』は、1938年6月から「文學界」に載った。",
        "A-w101-years_since": f"『随想』が最初に世に出てから、{years}がたつ。",
        "A-w102-first_pub": "『夜の机』が最初に載ったのは、1906年5月の「架空誌」だ。",
        "A-w102-years_since": (
            f"『夜の机』が最初に世に出てから、{facts['A-w102-years_since'].slots['number']}がたつ。"
        ),
    }


def test_s_resolver_reads_the_life_fact_plainly(s_data):
    """形式 S の語りはである調なので、項目の無い事実の記号（{{fact:ID}}）はである調の文で入る。
    A〜D（企画の形式が S でない回）は今までどおりです・ますの文のまま。"""
    facts = auto_facts()
    life = "{{fact:A-p000011-lifespan}}"
    s = resolver_for(replace(s_data, facts=facts))
    assert s.resolve(life) == "太宰治は1909年に生まれ、1948年に亡くなった。"
    assert s.speak(life) == "太宰治は1909年に生まれ、1948年に亡くなった。"
    a = resolver_for(replace(s_data, facts=facts, plan={**s_data.plan, "format": "A"}))
    assert a.resolve(life) == "太宰治は1909年に生まれ、1948年に亡くなりました。"
    # 項目の記号（年・名前）は、どちらも同じ値
    for slot in ("person", "year", "year2"):
        text = f"{{{{fact:A-p000011-lifespan.{slot}}}}}"
        assert s.resolve(text) == a.resolve(text) == facts["A-p000011-lifespan"].slot_text(slot)


def test_every_auto_fact_template_has_a_plain_form(s_data):
    """facts/store.py の自動の事実の形（生没年・訳・もとの題・初出の 2 つの形・世に出てからの
    年）は、どれも S ではである調の文になる。A〜D では文のまま（1 字も変えない）。"""
    facts = auto_facts()
    assert {f.kind for f in facts.values()} == {
        "lifespan",
        "translation",
        "original_title",
        "first_pub",
        "years_since",
    }
    want = plain_expected(facts)
    assert set(want) == set(facts)
    s = resolver_for(replace(s_data, facts=facts))
    a = resolver_for(replace(s_data, facts=facts, plan={**s_data.plan, "format": "B"}))
    for fid, f in facts.items():
        assert f.text_ja.endswith(("ました。", "です。", "ます。")), f.text_ja  # 元は丁寧な形
        assert s.resolve(f"{{{{fact:{fid}}}}}") == want[fid], fid
        assert a.resolve(f"{{{{fact:{fid}}}}}") == f.text_ja, fid


def test_plain_facts_change_only_sentence_ends():
    """人が確かめた事実の文も、文の終わりの「です。」「でした。」だけをである調にする。「」『』の
    中の言葉（手紙の文など）は変えない。flag が無ければ文のまま。"""
    from types import SimpleNamespace

    from koten.script.placeholders import Resolver

    fact = SimpleNamespace(
        text_ja="手紙には「元気です。」とある。もとは『雑誌でした。』の連載でした。題は短い一語です。"
    )
    plain = Resolver({}, {}, {}, {"F-1": fact}, plain_facts=True)
    assert plain.resolve("{{fact:F-1}}") == (
        "手紙には「元気です。」とある。もとは『雑誌でした。』の連載だった。題は短い一語だ。"
    )
    assert Resolver({}, {}, {}, {"F-1": fact}).resolve("{{fact:F-1}}") == fact.text_ja
