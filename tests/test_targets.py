"""的の一覧（config/coping_targets.yaml）と、対処法・「今の働く人では」の章の研究の選び方。

設計 §6.6・§6.12・R2-29〜R2-33。研究の台帳の use・approach・target の読み込みの決まりは
tests/test_findings.py。
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import connect, db_path
from koten.facts.store import text_sha
from koten.findings import (
    FINDING_ROLES,
    allowed_findings,
    build_findings,
    finding_roles,
    read_findings,
    strength_label,
)
from koten.plan.targets import (
    Basis,
    Pick,
    Targets,
    TargetsError,
    accept_targets,
    choose_target,
    coping_basis,
    owner_ok,
    pair_for,
    read_targets,
    study_findings,
    target_sha,
    text_problem,
)
from koten.plan.targets import Tested as Pair  # 名前が Test で始まると pytest が集めようとする
from tests.s_fixture import (
    FORMS,
    PROPOSAL,
    QUESTIONS,
    S_FINDINGS,
    T_AFTER,
    T_LONELY,
    T_OTHER,
    TRY_TEXT,
    WHY_WORD,
    config_copy,
    settings_in,
    write_findings,
    write_targets,
)


@pytest.fixture
def tconf(tmp_path):
    d = tmp_path / "tconf"
    d.mkdir()
    for name in ("themes.yaml", "blocked_keywords.yaml"):
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    write_findings(d, S_FINDINGS)
    write_targets(d, [T_AFTER, T_OTHER, T_LONELY])
    return d


@pytest.fixture
def conn(tconf, tmp_path):
    c = connect(tmp_path / "ssd")
    build_findings(c, read_findings(tconf))
    yield c
    c.close()


def test_coping_basis_by_target(tconf, conn):  # R2-31・R2-32
    t = read_targets(tconf).get("t_after")
    assert coping_basis(conn, t, blocked={}) == Basis(
        "FN-s-why", "FN-s-try", None, "tested", TRY_TEXT, ()
    )
    used = {"FN-s-why", "FN-s-try"}
    assert study_findings(conn, "t_after", blocked={}, exclude=used, recent=set()) == [
        "FN-s-study1",
        "FN-s-study2",
    ]
    assert study_findings(conn, "t_after", blocked={}, exclude=used, recent={"FN-s-study1"}) == [
        "FN-s-study2",
        "FN-s-study3",
    ]
    # 対処法で使った研究（FN-s-why）は、最近の回で使った研究より後ろにも入らない
    recent = {"FN-s-study1", "FN-s-study2"}
    assert study_findings(conn, "t_after", blocked={}, exclude=used, recent=recent) == [
        "FN-s-study3",
        "FN-s-study1",
    ]
    b = coping_basis(conn, replace(t, tested=()), blocked={})
    assert (b.tested, b.kind, b.proposal, b.notes) == (
        None,
        "untested",
        PROPOSAL["untested"],
        ("的の一覧に、この試した研究の提案が無い（FN-s-try）",),
    )
    # WHY_WORD は FN-s-why の一文にだけある
    b = coping_basis(conn, t, blocked={"テスト": [WHY_WORD]})
    assert b.why is None and "なぜの研究 FN-s-why が使えない（台帳で使える行でない）" in b.notes


def test_study_chapter_does_not_wait_for_why_or_tested(tconf, conn):  # 裁き P3（設計 §6.6）
    """除外の言葉でなぜの研究が隠れ、試した研究の組も無くても、残る関係の研究で章ができる。"""
    t = replace(read_targets(tconf).get("t_after"), tested=())
    blocked = {"テスト": [WHY_WORD]}
    b = coping_basis(conn, t, blocked=blocked)
    assert (b.why, b.tested, b.kind) == (None, None, "untested")
    exclude = {x for x in (b.why, b.tested) if x}
    got = study_findings(conn, "t_after", blocked=blocked, exclude=exclude, recent=set())
    assert got == ["FN-s-study1", "FN-s-study2"]  # 隠れた FN-s-why と、試した研究は入らない


def test_coping_basis_without_a_tried_row_and_with_an_old_table(tconf, conn):
    t = read_targets(tconf).get("t_after")
    # 一覧の組の研究が SSD で使えなければ、その ID を言う（ほかの組が使えれば、そちらの手で
    # 提案する）
    gone = replace(t, tested=(Pair("FN-gone", "仕事が終わったら、少し歩く"), *t.tested))
    assert coping_basis(conn, gone, blocked={}) == Basis(
        "FN-s-why",
        "FN-s-try",
        None,
        "tested",
        TRY_TEXT,
        ("試した研究 FN-gone が使えない（台帳で使える行でない）",),
    )
    # 台帳から試した研究を外す → 一覧の組の研究が使えない（なぜの研究と、試していない提案）
    build_findings(conn, [f for f in read_findings(tconf) if f.finding_id != "FN-s-try"])
    b = coping_basis(conn, t, blocked={})
    assert b == Basis(
        "FN-s-why",
        None,
        None,
        "untested",
        PROPOSAL["untested"],
        ("試した研究 FN-s-try が使えない（台帳で使える行でない）",),
    )
    # 一覧に試した研究の組が無く、台帳にも無い的は「試した研究なし」
    assert coping_basis(conn, read_targets(tconf).get("t_other"), blocked={}).notes == (
        "試した研究なし",
    )
    # use の列が無い古い表・表が無い：当て推量で使わない
    with conn:
        conn.execute("DROP TABLE findings")
        conn.execute(
            "CREATE TABLE findings (finding_id TEXT PRIMARY KEY, themes TEXT, usable INTEGER, "
            "status TEXT, claim_ja TEXT, target TEXT)"
        )
        conn.execute(
            "INSERT INTO findings VALUES ('FN-s-why', '仕事の量', 1, 'verified', 'x', 't_after')"
        )
    for _ in range(2):
        b = coping_basis(conn, t, blocked={})
        assert (b.why, b.tested, b.kind, b.proposal) == (
            None,
            None,
            "untested",
            PROPOSAL["untested"],
        )
        assert any("findings build" in x for x in b.notes)
        assert study_findings(conn, "t_after", blocked={}, exclude=set(), recent=set()) == []
        with conn:
            conn.execute("DROP TABLE IF EXISTS findings")


def test_read_targets_rules(tconf, tmp_path):
    # 一覧が無ければ空（どの S の企画も「的が無い」）
    assert read_targets(tmp_path / "none") == Targets((), ())
    ts = read_targets(tconf)
    assert [t.target_id for t in ts.targets] == ["t_after", "t_other", "t_lonely"]
    assert ts.howto_forms == tuple(FORMS) and ts.get("t_after").checked_by == ""
    assert ts.get("t_after").questions[0].first == QUESTIONS[0]["first"]
    for change, word in [
        ({"id": "After"}, "id"),
        ({"id": "3"}, "id"),
        ({"themes": ["未知"]}, "themes"),
        ({"questions": QUESTIONS[:2]}, "questions"),
        ({"answer": "仕事の終わりを2つ決める"}, "数"),
        ({"answer": "昭和のころとは違う終わり"}, "数"),
        ({"answer": "昔より終わりが見えない"}, "移り変わり"),
        ({"answer": "終わりを決めれば楽になる"}, "効き目"),
        ({"answer": "研究では、終わりは決められる"}, "研究"),
        ({"answer": "終わりは決められます"}, "です・ます"),
        (
            {"questions": [{**QUESTIONS[0], "second": "何ができますか？"}, *QUESTIONS[1:]]},
            "です・ます",
        ),
        ({"answer": "決められますよね"}, "です・ます"),
        # G1 の割合・人数の言い方（NUMBER_CLAIM）と、漢数字の数え方（日・回・度・人・倍・割）
        ({"answer": "仕事の大半は、終わりを決められる"}, "数"),
        ({"answer": "半数の人と同じように、終わりを決める"}, "数"),
        ({"answer": "量が二倍になっても、終わりは決められる"}, "数"),
        ({"answer": "三日だけ、仕事の終わりを決めてみる"}, "数"),
        ({"target": "あ" * 41}, "40字"),
        ({"proposal": {**PROPOSAL, "why": "FN-s-try"}}, "association"),
        (
            {"proposal": {**PROPOSAL, "tested": [{"finding": "FN-s-why", "text": "時間を決める"}]}},
            "intervention",
        ),
        ({"proposal": {**PROPOSAL, "why": ""}}, "why"),  # 台帳に t_after の association の行がある
        ({"howto_note": "通院した日の気分"}, "除外"),  # blocked_keywords.yaml の言葉
    ]:
        write_targets(tconf, [{**T_AFTER, **change}])
        with pytest.raises(TargetsError, match=word):
            read_targets(tconf)
    write_targets(tconf, [T_AFTER], forms=FORMS[:2])
    with pytest.raises(TargetsError, match="howto_forms"):
        read_targets(tconf)
    # {howto_note} が無い形
    write_targets(tconf, [T_AFTER], forms=[*FORMS[:2], "次の日に書き留めてほしい"])
    with pytest.raises(TargetsError, match="howto_forms"):
        read_targets(tconf)
    write_targets(tconf, [{**T_AFTER, "answer": "甲乙丙の考える終わり"}])
    assert read_targets(tconf).get("t_after").answer == "甲乙丙の考える終わり"
    with pytest.raises(TargetsError, match="人名"):
        read_targets(tconf, names=["甲乙丙"])
    # 問題は全部を 1 つの TargetsError に（読み込みは全部か何もしないか）
    write_targets(tconf, [{**T_AFTER, "answer": "終わりは決められます"}, {**T_OTHER, "id": "3"}])
    with pytest.raises(TargetsError, match="です・ます") as e:
        read_targets(tconf)
    assert "id" in str(e.value)
    # 空のファイル・コメントだけのファイルは、無いのと同じ
    (tconf / "coping_targets.yaml").write_text("", "utf-8")
    assert read_targets(tconf) == Targets((), ())
    (tconf / "coping_targets.yaml").write_text("# まだ的は無い\n", "utf-8")
    assert read_targets(tconf) == Targets((), ())
    # 年でない「一言」「一つ」は数として止めない（確かめ方の形の「一言ずつ」）
    assert text_problem("一言ずつ書いて、一つだけ比べる", blocked={}) is None


def test_read_targets_wraps_keyword_and_ledger_errors(tconf):
    """除外の言葉の表・研究の台帳が読めなければ、TargetsError（全部か何もしないか）。"""
    good = (tconf / "blocked_keywords.yaml").read_text("utf-8")
    (tconf / "blocked_keywords.yaml").write_text("categories: [\n", "utf-8")
    with pytest.raises(TargetsError, match="blocked_keywords"):
        read_targets(tconf)
    (tconf / "blocked_keywords.yaml").write_text(good, "utf-8")
    write_findings(tconf, [{**S_FINDINGS[0], "use": "cause"}])
    with pytest.raises(TargetsError, match="研究の台帳"):
        read_targets(tconf)


def test_owner_check_follows_the_text(tconf):
    path = tconf / "coping_targets.yaml"

    def edit(old, new):
        text = path.read_text("utf-8")
        assert old in text
        path.write_text(text.replace(old, new), "utf-8")

    write_targets(tconf, [T_AFTER, T_OTHER])
    assert set(accept_targets(tconf, ["t_after"], day="2026-11-30")) == {"t_after"}
    ts = read_targets(tconf)
    assert owner_ok(ts.get("t_after"), ts.howto_forms)
    assert not owner_ok(ts.get("t_other"), ts.howto_forms)
    assert "# 的の一覧（試し）" in path.read_text("utf-8")  # コメントは残る
    edit(T_AFTER["answer"], "仕事の終わりは、自分で決められる")  # answer を直す → t_after は外れる
    ts = read_targets(tconf)
    assert not owner_ok(ts.get("t_after"), ts.howto_forms)
    write_targets(tconf, [T_AFTER, T_OTHER], owner=["t_after", "t_other"])
    ts = read_targets(tconf)
    assert all(owner_ok(t, ts.howto_forms) for t in ts.targets)
    # howto_forms の 1 つを直す → どの行も外れる
    edit(FORMS[2], "次の日に、{howto_note}を一言だけ書き留めてほしい")
    ts = read_targets(tconf)
    assert not any(owner_ok(t, ts.howto_forms) for t in ts.targets)
    # §6.12 の例のように checked_by の行だけの的：無い鍵は '' と読み、accept は 2 行を
    # checked_by の行のすぐ後に同じ字下げで足す
    write_targets(tconf, [T_AFTER, T_OTHER])
    path.write_text(
        "".join(
            x
            for x in path.read_text("utf-8").splitlines(True)
            if not x.lstrip().startswith(("checked_at:", "checked_sha:"))
        ),
        "utf-8",
    )
    assert read_targets(tconf).get("t_after").checked_sha == ""
    got = accept_targets(tconf, ["t_after"], day="2026-11-30")
    ts, lines = read_targets(tconf), path.read_text("utf-8").splitlines()
    assert owner_ok(ts.get("t_after"), ts.howto_forms) and ts.get("t_other").checked_sha == ""
    assert got == {"t_after": target_sha(ts.get("t_after"), ts.howto_forms)}
    assert ts.get("t_after").checked_at == "2026-11-30"  # '…' で囲むので日付に読まない
    i = next(
        i for i, x in enumerate(lines) if x.lstrip().startswith("checked_by:") and "オーナー" in x
    )
    ind = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
    assert lines[i + 1].startswith(ind + "checked_at:")
    assert lines[i + 2].startswith(ind + "checked_sha:")
    before = path.read_text("utf-8")
    with pytest.raises(TargetsError):
        accept_targets(tconf, ["nope"], day="2026-11-30")
    # checked_by の行も無い的は、入れる場所が決まらないので何も書かない
    path.write_text(
        "".join(x for x in before.splitlines(True) if not x.lstrip().startswith("checked_")),
        "utf-8",
    )
    stripped = path.read_text("utf-8")
    with pytest.raises(TargetsError, match="checked_by"):
        accept_targets(tconf, ["t_after", "t_other"], day="2026-11-30")
    assert path.read_text("utf-8") == stripped
    # 印を付ける前にも、人名の表の名前を見る（targets list と同じ）
    write_targets(tconf, [{**T_AFTER, "answer": "甲乙丙の考える終わり"}])
    named = path.read_text("utf-8")
    with pytest.raises(TargetsError, match="人名"):
        accept_targets(tconf, ["t_after"], day="2026-11-30", names=["甲乙丙"])
    assert path.read_text("utf-8") == named


def test_choose_target_order(
    tconf, conn
):  # R2-30。T_AFTER（tested まで）・T_OTHER（研究なし）・T_LONELY（孤独）
    ts = read_targets(tconf)
    pick = lambda themes, recent=frozenset(): choose_target(  # noqa: E731
        conn, ts, themes, recent=set(recent), blocked={}
    )
    assert pick(["仕事の量"]).target_id == "t_after"  # 研究の段が先
    assert pick(["仕事の量"], {"t_after"}).target_id == "t_other"
    assert pick(["孤独", "仕事の量"]).target_id == "t_lonely"  # テーマの順位が先
    assert pick(["嫉妬・比較"]) is None
    # 研究の段は鍵の順より先：試した研究まで（0）・なぜの研究だけ（1）は、研究の無い的（2）より先
    bare = replace(ts.get("t_other"), target_id="a_bare")
    for t in (ts.get("t_after"), replace(ts.get("t_after"), tested=())):
        both = Targets(ts.howto_forms, (bare, t))
        assert choose_target(conn, both, ["仕事の量"], recent=set(), blocked={}) == t
    # 裁き P11：なぜの研究が隠れ、試した研究の組も無くても、「今の働く人では」の研究があれば段 1
    t = replace(ts.get("t_after"), tested=())
    both = Targets(ts.howto_forms, (bare, t))
    hidden = {"テスト": [WHY_WORD]}
    assert choose_target(conn, both, ["仕事の量"], recent=set(), blocked=hidden) == t


def test_finding_roles_by_format():
    assert finding_roles("S") == {
        "study",
        "coping_work",
        "coping",
        "coping_extra",
    }  # 2本立ての設計 §6.3
    assert finding_roles("A") == FINDING_ROLES == finding_roles("D")


def test_allowed_findings_by_format():  # run.py の S の許す章（R2-11）
    used, offered = {"FN-a"}, {"FN-b"}
    assert (
        allowed_findings("coping", "S", used, offered)
        == allowed_findings("study", "S", used, offered)
        == {"FN-a", "FN-b"}
    )
    assert allowed_findings("summary", "A", used, offered) == {"FN-a", "FN-b"}
    assert allowed_findings("stats_now", "S", used, offered) == set()
    assert allowed_findings("coping", "A", used, offered) == set()
    assert allowed_findings("summary", "S", used, offered) == set()


def test_strength_labels():  # R2-33
    row = {
        "use": "association",
        "design": "meta_analysis",
        "affiliation_ja": "ドイツ連邦労働安全衛生研究所",
        "authors_ja": "",
        "year": "2017",
    }
    assert (
        strength_label(row)
        == "ドイツ連邦労働安全衛生研究所による、関係を調べた多くの研究をまとめた分析（2017年）"
    )
    tried = {
        **row,
        "use": "intervention",
        "design": "experiment",
        "affiliation_ja": "マンハイム大学など",
        "year": "2020",
    }
    assert strength_label(tried) == "マンハイム大学などが、組に分けて試した実験（2020年）"
    # ほかは source_label と同じ
    assert strength_label({**row, "design": "theory"}) == (
        "ドイツ連邦労働安全衛生研究所が示した考え方（2017年）"
    )
    labels = {
        (use, design): strength_label(
            {**row, "use": use, "design": design, "affiliation_ja": "", "authors_ja": "ドウら"}
        )
        for use, design in [
            ("association", "survey"),
            ("association", "longitudinal"),
            ("intervention", "field_experiment"),
            ("intervention", "meta_analysis"),
            ("association", "experiment"),
        ]
    }
    assert labels == {
        ("association", "survey"): "ドウらの、関係を調べた調査（2017年）",
        (
            "association",
            "longitudinal",
        ): "ドウらの、同じ人を長く追いかけて関係を調べた調査（2017年）",
        ("intervention", "field_experiment"): "ドウらが、職場などで組に分けて試した実験（2017年）",
        ("intervention", "meta_analysis"): "ドウらによる、試した研究を多くまとめた分析（2017年）",
        ("association", "experiment"): "ドウらの実験（2017年）",
    }
    # use の無い行（古い表・前の下書き）は source_label と同じ。SSD の行（sqlite3.Row）でも読める
    old = {k: v for k, v in row.items() if k != "use"}
    assert (
        strength_label(old)
        == "ドイツ連邦労働安全衛生研究所による、多くの研究をまとめた分析（2017年）"
    )


def test_strength_label_reads_ssd_rows(tconf, conn):
    """SSD の行（sqlite3.Row のまま・dict にしたもの）でも、Finding の row() でも同じ言い方。"""
    q = "SELECT * FROM findings WHERE finding_id = ?"
    r = conn.execute(q, ("FN-s-try",)).fetchone()
    assert strength_label(r) == "テスト大学が、組に分けて試した実験（2019年）"
    assert strength_label(dict(conn.execute(q, ("FN-s-study2",)).fetchone())) == (
        "テスト大学の、同じ人を長く追いかけて関係を調べた調査（2019年）"
    )
    (f,) = [f for f in read_findings(tconf) if f.finding_id == "FN-s-study3"]
    assert strength_label(f.row()) == (
        "テスト大学による、関係を調べた多くの研究をまとめた分析（2019年）"
    )


def test_the_ledger_rows_have_their_use():
    rows = {f.finding_id: (f.use, f.approach, f.target) for f in read_findings(DEFAULT_CONFIG_DIR)}
    assert rows.pop("FN-anger-reappraisal-2019")[:2] == ("intervention", "mindset")
    assert rows.pop("FN-detachment-offhours-2017") == ("association", "routine", "after_work_mind")
    # ほかの行の決まりは read_findings が見る
    # 2026-12-04 に仕事の量の的（work_overload）へ付け替えた
    assert rows.pop("FN-detachment-demands-2017") == ("association", "", "work_overload")
    read_targets(DEFAULT_CONFIG_DIR)  # 実の一覧（Step 7 で書く）は、あってもなくても読める


def test_targets_cli_list_and_accept(tmp_path, settings_file):
    cfg = config_copy(tmp_path)
    st = ["--settings", str(settings_in(cfg, settings_file))]
    run = lambda *args: CliRunner().invoke(app, [*args, *st])  # noqa: E731
    r = run("targets", "list")
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert any(x.startswith("○ t_after") for x in lines)
    assert any(x.startswith("△ t_other") for x in lines)
    assert any(x.startswith("△ t_lonely") for x in lines)
    for text in (
        QUESTIONS[0]["first"],
        QUESTIONS[2]["second"],
        T_AFTER["answer"],
        PROPOSAL["untested"],
        TRY_TEXT,
        FORMS[0].replace("{howto_note}", T_AFTER["howto_note"]),
        T_AFTER["study_heading"],
    ):
        assert text in r.output, text
    ts = read_targets(cfg)
    for t in ts.targets:
        assert target_sha(t, ts.howto_forms) in r.output
    assert not db_path(tmp_path / "ssd").exists()  # SSD が無ければ作らない（人名は見ない）
    tokyo = lambda: datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()  # noqa: E731
    day = tokyo()
    r = run("targets", "accept", "--id", "t_other")
    assert r.exit_code == 0, r.output
    ts = read_targets(cfg)
    sha = target_sha(ts.get("t_other"), ts.howto_forms)
    assert "t_other" in r.output and sha in r.output
    assert owner_ok(ts.get("t_other"), ts.howto_forms) and owner_ok(
        ts.get("t_after"), ts.howto_forms
    )
    assert not owner_ok(ts.get("t_lonely"), ts.howto_forms)
    assert ts.get("t_other").checked_at in {day, tokyo()}
    r = run("targets", "accept", "--id", "nope")
    assert r.exit_code == 2 and "nope" in r.output
    # 一覧に問題があれば、全部を出して終わりの値 2
    write_targets(cfg, [{**T_AFTER, "answer": "終わりは決められます"}, {**T_OTHER, "id": "3"}])
    r = run("targets", "list")
    assert r.exit_code == 2 and "です・ます" in r.output and "id" in r.output
    # SSD があれば、人名の表の名前を見る
    write_targets(cfg, [{**T_AFTER, "answer": "甲乙丙の考える終わり"}])
    assert run("targets", "list").exit_code == 0
    c = connect(tmp_path / "ssd")
    with c:
        c.execute(
            "INSERT INTO persons(person_id, canonical_id, name) VALUES ('p:1', 'p:1', '甲乙丙')"
        )
    c.close()
    r = run("targets", "list")
    assert r.exit_code == 2 and "人名" in r.output
    # accept も同じ人名の表で見て、何も書かない
    before = (cfg / "coping_targets.yaml").read_text("utf-8")
    r = run("targets", "accept", "--id", "t_after")
    assert r.exit_code == 2 and "人名" in r.output
    assert (cfg / "coping_targets.yaml").read_text("utf-8") == before


# --- side・with（仕事面の型と、組の気持ちの面の型） ---------------------------------------


def _sw(tid, **kw):
    return {**T_OTHER, "id": tid, **kw}


def test_side_and_with_are_read(tconf):
    write_targets(tconf, [_sw("work_a", side="work", **{"with": "mind_a"}), _sw("mind_a")])
    ts = read_targets(tconf)
    assert ts.get("work_a").side == "work" and ts.get("work_a").partner == "mind_a"
    assert ts.get("mind_a").side == "mind" and ts.get("mind_a").partner == ""


@pytest.mark.parametrize(
    "patch, words",
    [
        ({"side": "other"}, "side は mind か work"),
        ({"side": "work"}, "with が無い"),
        ({"side": "work", "with": "nope"}, "with の nope が一覧に無い"),
        ({"side": "work", "with": "work_b"}, "with の work_b は仕事面"),
        ({"with": "mind_b"}, "気持ちの面の型に with は書かない"),
    ],
)
def test_side_and_with_are_refused(tconf, patch, words):
    write_targets(
        tconf,
        [_sw("work_a", **patch), _sw("mind_b"), _sw("work_b", side="work", **{"with": "mind_b"})],
    )
    with pytest.raises(TargetsError, match=words):
        read_targets(tconf)


def test_two_work_targets_cannot_share_one_mind(tconf):
    write_targets(
        tconf,
        [
            _sw("mind_a"),
            _sw("work_a", side="work", **{"with": "mind_a"}),
            _sw("work_b", side="work", **{"with": "mind_a"}),
        ],
    )
    with pytest.raises(TargetsError, match="mind_a を 2 つの仕事面の型"):
        read_targets(tconf)


def test_sha_unchanged_without_side(tconf):
    write_targets(tconf, [T_AFTER])
    ts = read_targets(tconf)
    t = ts.get("t_after")
    old = {
        "id": t.target_id,
        "target": t.target,
        "study_heading": t.study_heading,
        "questions": [[q.first, q.second] for q in t.questions],
        "answer": t.answer,
        "why": t.why,
        "untested": t.untested,
        "tested": [[x.finding, x.text] for x in t.tested],
        "howto_note": t.howto_note,
        "howto_forms": list(ts.howto_forms),
    }
    assert target_sha(t, ts.howto_forms) == text_sha(
        json.dumps(old, ensure_ascii=False, sort_keys=True)
    )


def test_sha_covers_side_and_with_of_work(tconf):
    write_targets(
        tconf,
        [
            _sw("mind_a"),
            _sw("mind_b"),
            _sw("work_a", side="work", **{"with": "mind_a"}),
            _sw("work_b", side="work", **{"with": "mind_b"}),
        ],
    )
    ts = read_targets(tconf)
    a, b = ts.get("work_a"), ts.get("work_b")
    assert target_sha(a, ts.howto_forms) != target_sha(replace(a, partner="mind_b"), ts.howto_forms)
    assert target_sha(a, ts.howto_forms) != target_sha(
        replace(a, side="mind", partner=""), ts.howto_forms
    )
    assert b.partner == "mind_b"


def test_targets_cli_list_shows_work_side(tmp_path, settings_file):
    cfg = config_copy(tmp_path)
    write_targets(cfg, [_sw("mind_a"), _sw("work_a", side="work", **{"with": "mind_a"})])
    st = ["--settings", str(settings_in(cfg, settings_file))]
    r = CliRunner().invoke(app, ["targets", "list", *st])
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert f"△ work_a［仕事の量］仕事面（組：mind_a）{T_OTHER['target']}" in lines
    assert f"△ mind_a［仕事の量］{T_OTHER['target']}" in lines


class FakeEncoder:
    """近さを決めるための偽の encoder。最初の文（悩み）は [1, 0]、あとは文ごとに決めたベクトル。"""

    def __init__(self, vecs: dict[str, list[float]]):
        self.vecs = vecs

    def encode(self, texts: list[str]) -> np.ndarray:
        return np.array([self.vecs.get(t, [1.0, 0.0]) for t in texts], dtype=np.float32)


def test_closeness_before_research_tier(tconf, conn):
    # 同じテーマの 2 つの型。研究の段は t_after が上、悩みの文に近いのは t_other
    ts = read_targets(tconf)
    enc = FakeEncoder(
        {
            "query: w": [1.0, 0.0],
            "query: " + ts.get("t_after").target: [0.0, 1.0],
            "query: " + ts.get("t_other").target: [1.0, 0.0],
        }
    )
    t = choose_target(
        conn, ts, ["仕事の量"], recent=set(), blocked={}, worry_text="w",
        encoder=enc, query_prefix="query: ",
    )  # fmt: skip
    assert t.target_id == "t_other"
    # 近さより、テーマの順位と最近使ったかが先
    t = choose_target(
        conn, ts, ["仕事の量"], recent={"t_other"}, blocked={}, worry_text="w",
        encoder=enc, query_prefix="query: ",
    )  # fmt: skip
    assert t.target_id == "t_after"


def test_without_encoder_order_is_tier_then_id(tconf, conn):
    ts = read_targets(tconf)  # 近さ 0：今の並び（研究の段・鍵）
    t = choose_target(conn, ts, ["仕事の量"], recent=set(), blocked={}, worry_text="w")
    assert t.target_id == "t_after"


def _pair_targets(ts):
    base = ts.get("t_other")
    mind_a = replace(base, target_id="mind_a", themes=("孤独",))
    work_a = replace(base, target_id="work_a", side="work", partner="mind_a")
    mind_b = replace(base, target_id="mind_b", themes=("孤独",))
    return Targets(ts.howto_forms, (mind_a, work_a, mind_b))


def test_pair_for_both_directions(tconf):
    ts = _pair_targets(read_targets(tconf))
    assert pair_for(ts, ts.get("work_a")) == Pick(ts.get("mind_a"), ts.get("work_a"))
    assert pair_for(ts, ts.get("mind_a")) == Pick(ts.get("mind_a"), ts.get("work_a"))
    assert pair_for(ts, ts.get("mind_b")) == Pick(ts.get("mind_b"), None)


def test_pair_when_only_one_side_matches_theme(tconf, conn):
    ts = _pair_targets(read_targets(tconf))
    # work_a だけが悩みのテーマ（仕事の量）と重なる → 組は mind_a と work_a
    t = choose_target(conn, ts, ["仕事の量"], recent=set(), blocked={})
    assert t.target_id == "work_a"
    assert pair_for(ts, t) == Pick(ts.get("mind_a"), ts.get("work_a"))
    # mind_a だけが重なる（孤独）：mind_a と mind_b のうち鍵の順で mind_a → 同じ組
    t = choose_target(conn, ts, ["孤独"], recent=set(), blocked={})
    assert t.target_id == "mind_a"
    assert pair_for(ts, t) == Pick(ts.get("mind_a"), ts.get("work_a"))


def test_choose_target_recent_counts_either_side_of_the_pair(tconf, conn):
    """気持ちの面だけで最近使った型に仕事面の相手が足されても、同じ組を続けて選ばない。"""
    base = _pair_targets(read_targets(tconf))
    mind_a, work_a, mind_b = (base.get(k) for k in ("mind_a", "work_a", "mind_b"))
    mind_b = replace(mind_b, themes=mind_a.themes)  # どちらも同じテーマ
    ts = Targets(base.howto_forms, (mind_a, work_a, mind_b))
    t = choose_target(conn, ts, list(mind_a.themes), recent={"mind_a"}, blocked={})
    assert t.target_id == "mind_b"
    t = choose_target(conn, ts, list(mind_a.themes), recent={"work_a"}, blocked={})
    assert t.target_id == "mind_b"
