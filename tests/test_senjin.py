"""先人の台帳（config/senjin.csv。設計 §7）。"""

from __future__ import annotations

import csv
import shutil
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import HUMAN_CHECKER
from koten.senjin import (
    SENJIN_COLUMNS,
    SENJIN_FILE,
    Senjin,
    SenjinError,
    assign_senjin,
    choose_senjin,
    read_senjin,
    row_of,
    senjin_sha,
)
from tests.s_fixture import config_copy, settings_in, write_targets

GOOD = {
    "senjin_id": "SJ-a",
    "targets": "work_a",
    "person_ja": "ベンジャミン・フランクリン",
    "person_id": "",
    "era": "modern",
    "text_ja": "毎晩、その日に何をしたかを振り返って書き留めた",
    "interp_id": "",
    "passage_id": "lunyu:1.1",
    "source_ja": "フランクリンの自伝",
    "source_title": "The Autobiography of Benjamin Franklin",
    "source_where": "第9章",
    "edition": "1791",
    "source_url": "https://www.gutenberg.org/ebooks/148",
    "rights": "public_domain",
    "evidence": "Gutenberg 版 第9章の本文",
    "status": "draft",
    "checked_by": "",
    "checked_at": "",
    "checked_sha": "",
    "note": "",
}


def write_senjin(conf, *rows):
    with (conf / SENJIN_FILE).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(SENJIN_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow({**GOOD, **r})


@pytest.fixture
def conf(tmp_path):
    d = tmp_path / "sconf"
    d.mkdir()
    for name in ("canon.yaml", "blocked_keywords.yaml"):
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    return d


def test_reads_a_good_row(conf):
    write_senjin(conf, {})
    rows = read_senjin(conf, target_ids={"work_a"})
    assert rows[0].targets == ("work_a",)
    assert row_of(rows[0])["targets"] == "work_a"


@pytest.mark.parametrize(
    "patch, words",
    [
        ({"senjin_id": "S-x"}, "SJ- で始まる"),
        ({"targets": "nope"}, "型の一覧に無い"),
        ({"era": "old"}, "era は classic か modern"),
        ({"rights": "free"}, "rights は public_domain か copyrighted"),
        ({"text_ja": "あ" * 121}, "120字まで"),
        ({"text_ja": "毎朝の段取りで仕事が改善した"}, "効き目"),
        ({"text_ja": "研究によれば朝に計画した"}, "研究と調査"),
        ({"text_ja": "朝に計画しました"}, "です・ます"),
        ({"rights": "copyrighted", "text_ja": "「点と点」を語った"}, "引用"),
        ({"interp_id": "X-1"}, "interp_id"),
        ({"passage_id": "nowork:1"}, "作品記号"),
        ({"source_url": "https://ja.wikipedia.org/wiki/x"}, "ウィキペディア"),
        ({"evidence": ""}, "evidence が空"),
        ({"evidence": "ウィキペディアの記事で確かめた"}, "evidence にウィキペディア"),
        ({"evidence": "Wikipedia (English) の記事"}, "evidence にウィキペディア"),
        ({"evidence": "x" * 201}, "evidence が長い（201字。200字まで）"),
        ({"rights": "copyrighted", "evidence": "第3章の「点と点」"}, "evidence に引用"),
        ({"person_id": "someone"}, "person_id"),
    ],
)
def test_refused(conf, patch, words):
    write_senjin(conf, patch)
    with pytest.raises(SenjinError, match=words):
        read_senjin(conf, target_ids={"work_a"})


def test_years_in_text_are_allowed(conf):
    write_senjin(conf, {"text_ja": "1726年から毎晩、一日を振り返った"})
    assert read_senjin(conf, target_ids={"work_a"})


def test_all_or_nothing(conf):
    write_senjin(conf, {}, {"senjin_id": "SJ-b", "era": "old", "evidence": ""})
    with pytest.raises(SenjinError) as e:
        read_senjin(conf, target_ids={"work_a"})
    assert "era は classic か modern" in str(e.value)
    assert "evidence が空" in str(e.value)


def test_owner_ok_breaks_when_text_changes(conf):
    write_senjin(conf, {})
    s = read_senjin(conf, target_ids={"work_a"})[0]
    assert not s.owner_ok()
    ok = replace(s, checked_by=HUMAN_CHECKER, checked_sha=senjin_sha(s), status="verified")
    assert ok.owner_ok()
    assert not replace(ok, text_ja=ok.text_ja + "た").owner_ok()
    assert replace(ok, note="メモ", status="verified").owner_ok()


def test_owner_stamped_draft_is_not_ok_and_not_chosen(conf):
    write_senjin(conf, {})
    s = read_senjin(conf, target_ids={"work_a"})[0]
    stamped = replace(s, checked_by=HUMAN_CHECKER, checked_sha=senjin_sha(s), status="draft")
    assert not stamped.owner_ok()
    assert choose_senjin([stamped], "work_a", recent=set(), taken=set()) is None
    assert choose_senjin([replace(stamped, status="verified")], "work_a", recent=set(), taken=set())


def test_empty_file_is_empty(conf):
    assert read_senjin(conf, target_ids=set()) == []
    write_senjin(conf)
    assert read_senjin(conf, target_ids=set()) == []


def test_cli_list(tmp_path, settings_file):
    cfg = config_copy(tmp_path)
    st = ["--settings", str(settings_in(cfg, settings_file))]
    r = CliRunner().invoke(app, ["senjin", "list", *st])
    assert r.exit_code == 0 and "先人の行はまだありません" in r.output
    from tests.test_targets import _sw

    write_targets(cfg, [_sw("work_a")])
    s = {**GOOD}
    write_senjin(cfg, {})
    r = CliRunner().invoke(app, ["senjin", "list", *st])
    assert r.exit_code == 0, r.output
    assert (
        f"△ SJ-a［work_a］ベンジャミン・フランクリン（フランクリンの自伝）{s['text_ja']}"
        in r.output
    )
    # オーナーの印
    sj = read_senjin(cfg, target_ids={"work_a"})[0]
    write_senjin(
        cfg,
        {
            "status": "verified",
            "checked_by": HUMAN_CHECKER,
            "checked_at": "2026-12-05",
            "checked_sha": senjin_sha(sj),
        },
    )
    r = CliRunner().invoke(app, ["senjin", "list", *st])
    assert "○ SJ-a［work_a］" in r.output
    write_senjin(cfg, {"era": "old"})
    r = CliRunner().invoke(app, ["senjin", "list", *st])
    assert r.exit_code == 2


def sj(*, owner: bool = True, **kw) -> Senjin:
    """GOOD の行（targets は work_a）に kw を当てた Senjin。owner なら、今の sha でオーナーの
    印を付ける。"""
    s = Senjin(**{**GOOD, "targets": ("work_a",), "status": "verified", **kw})
    return replace(s, checked_by=HUMAN_CHECKER, checked_sha=senjin_sha(s)) if owner else s


def test_choose_owner_rows_classic_first():  # 2本立ての設計 §6.4
    rows = [
        sj(senjin_id="SJ-d", era="modern"),
        sj(senjin_id="SJ-e", era="classic"),
        sj(senjin_id="SJ-c", era="classic"),
        sj(senjin_id="SJ-b", era="classic", owner=False),  # オーナーの印が無い
        sj(senjin_id="SJ-a", era="classic", targets=("mind_a",)),  # 別の型
    ]

    def pick(**kw):
        s = choose_senjin(rows, "work_a", **{"recent": set(), "taken": set(), **kw})
        return s and s.senjin_id

    assert pick() == "SJ-c"  # 古典の人が先、同じなら senjin_id の順
    assert pick(recent={"SJ-c"}) == "SJ-e"
    assert pick(recent={"SJ-c", "SJ-e"}) == "SJ-d"  # 最近の回で使った行は後ろ（古典でも）
    assert pick(recent={"SJ-c", "SJ-d", "SJ-e"}) == "SJ-c"  # 全部最近なら、その中で古典 → ID
    assert pick(taken={"SJ-c", "SJ-d", "SJ-e"}) is None  # オーナーでない行・別の型の行は選ばない
    got = choose_senjin(rows, "mind_a", recent=set(), taken=set())
    assert got is not None and got.senjin_id == "SJ-a"
    # 文が変わってオーナーの印が外れた行も選ばない
    changed = [replace(r, text_ja=r.text_ja + "た") for r in rows]
    assert choose_senjin(changed, "work_a", recent=set(), taken=set()) is None


def test_same_senjin_row_used_once():  # Review Focus 5：1 つの先人の行は 1 回の中で 1 度だけ
    both = sj(senjin_id="SJ-both", era="classic", targets=("work_a", "mind_a"))
    other = sj(senjin_id="SJ-m", era="modern", targets=("mind_a",))
    taken: set[str] = set()
    w = choose_senjin([both, other], "work_a", recent=set(), taken=taken)
    assert w is both and taken == set()  # 選ぶだけ（taken に足すのは企画）
    taken.add(w.senjin_id)
    assert choose_senjin([both, other], "mind_a", recent=set(), taken=taken) is other
    assert choose_senjin([both], "mind_a", recent=set(), taken=taken) is None


def test_assign_fills_every_chapter_it_can():  # W0007：前の章が古典の人を取り、あとの章が空になった
    marcus_w = sj(senjin_id="SJ-ma-4", era="classic", person_ja="マルクス", targets=("work_a",))
    franklin = sj(senjin_id="SJ-fr", era="modern", targets=("work_a", "after_a"))
    marcus_m = sj(senjin_id="SJ-ma-5", era="classic", person_ja="マルクス", targets=("mind_a",))
    pollio = sj(senjin_id="SJ-po", era="classic", person_ja="ポッリオ", targets=("after_a",))
    rows = [marcus_w, franklin, marcus_m, pollio]
    sides = [("coping_work", "work_a"), ("coping", "mind_a"), ("coping_extra", "after_a")]
    got = assign_senjin(rows, sides, recent=set())
    assert {k: v and v.senjin_id for k, v in got.items()} == {
        "coping_work": "SJ-fr",
        "coping": "SJ-ma-5",
        "coping_extra": "SJ-po",
    }
    # どの組でも同じ数しか入らないなら、前の章から choose_senjin と同じ並びで良い行
    got = assign_senjin([marcus_w, marcus_m], sides[:2], recent=set())
    assert got["coping_work"] is marcus_w and got["coping"] is None
    got = assign_senjin([marcus_w, marcus_m], sides[:2], recent={"SJ-ma-4"})
    assert got["coping_work"] is marcus_w and got["coping"] is None
    # 1 つの行も 1 回に 1 度。オーナーの印の無い行は選ばない
    both = sj(senjin_id="SJ-both", targets=("work_a", "mind_a"))
    got = assign_senjin([both], sides[:2], recent=set())
    assert got == {"coping_work": both, "coping": None}
    got = assign_senjin([sj(senjin_id="SJ-x", owner=False)], sides[:1], recent=set())
    assert got == {"coping_work": None}
    assert assign_senjin(rows, [], recent=set()) == {}
