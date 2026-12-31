"""統計と研究の下書きを、スマホで確かめて台帳に入れる（koten.sources.check）。"""

from __future__ import annotations

import csv
import json
import shutil
import time

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.findings import NOTE_MAX, read_findings
from koten.sources.check import (
    SELECTOR_UNRESOLVED,
    SourcesError,
    build_page,
    finding_key,
    lead_key,
    merge_checks,
    page_items,
    stat_key,
)

STAT = {
    "stat_id": "anzen_r6_amount",
    "theme": "仕事の量",
    "label": "強い不安・悩み・ストレスがある労働者のうち、その内容に「仕事の量」を挙げた人の割合",
    "value": "43.2",
    "unit": "%",
    "survey": "労働安全衛生調査（実態調査）",
    "year": "2024",
    "url": "https://www.mhlw.go.jp/toukei/list/r06-46-50b.html",
    "publisher": "厚生労働省",
    "published": "2025-07-30",
    "where": "概況 第17表",
    "evidence": "仕事の量 43.2",
    "trend": "増加",
    "trend_note": "令和4年→令和6年で増えた（同じ設問）",
    "replaces": "rodo_r7_amount",
}
FINDING = {
    "finding_id": "FN-lonely-2021",
    "themes": "孤独",
    "claim_ja": "人との交流が少ない人ほど、孤独を感じやすい傾向がありました",
    "limits_ja": "ある時点の調査で、交流が孤独を生むかどうかまでは分かっていません",
    "effect_ja": "小さい",
    "design": "survey",
    "use": "association",
    "approach": "",
    "target": "",
    "population_ja": "イギリスの成人5万人",
    "country": "UK",
    "affiliation_ja": "マンチェスター大学",
    "authors_ja": "",
    "authors": "Smith, J.",
    "year": "2021",
    "title": "Loneliness",
    "journal": "PLOS ONE",
    "volume": "16",
    "issue": "3",
    "pages": "e1",
    "doi": "10.1371/journal.pone.0000001",
    "url": "",
    "license": "CC_BY",
    "replication": "not_tested",
    "replication_note": "",
    "retraction_checked_at": "",
    "verified_from": "",
    "checked_by": "",
    "checked_at": "",
    "status": "draft",
    "note": "",
    "license_evidence": "記事のページに CC BY 4.0",
}
PRIVATE = {
    "lead_id": "persol_growth",
    "kind": "private_survey",
    "theme": "学び・成長",
    "title": "働く1万人の成長実態調査",
    "publisher": "パーソル総合研究所",
    "date": "2025",
    "url": "https://rc.persol-group.co.jp/x",
    "terms_url": "https://rc.persol-group.co.jp/terms",
}
PAID = {
    "lead_id": "paid-envy",
    "kind": "paid_paper",
    "theme": "嫉妬・比較",
    "title": "Envy at work",
    "publisher": "Journal of X",
    "authors": "Doe, A.",
    "year": "2019",
    "journal": "Journal of X",
    "doi": "10.1000/envy",
    "url": "",
}


def _drafts():
    return {"made": "2026-11-21", "stats": [STAT], "findings": [FINDING], "leads": [PRIVATE, PAID]}


@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(DEFAULT_CONFIG_DIR / "themes.yaml", d / "themes.yaml")
    shutil.copy(DEFAULT_CONFIG_DIR / "blocked_keywords.yaml", d / "blocked_keywords.yaml")
    with (d / "stats.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            "stat_id,theme,label,value,unit,survey,year,url,trend,trend_note,status".split(",")
        )
        w.writerow(
            [
                "rodo_r7_amount",
                "仕事の量",
                "古い",
                "39.5",
                "%",
                "転載",
                "2025",
                "https://x.jp/",
                "",
                "",
                "",
            ]
        )
        w.writerow(
            ["keep_me", "孤独", "残る", "1", "%", "調査", "2025", "https://y.jp/", "", "", ""]
        )
    return d


def _at(day="2026-11-21"):
    return int(time.mktime(time.strptime(day + " 12:00", "%Y-%m-%d %H:%M")) * 1000)


def _stats(d):
    with (d / "stats.csv").open(encoding="utf-8") as f:
        return {r["stat_id"]: r for r in csv.DictReader(f)}


def test_page_shows_the_sentence_as_narrated_and_only_bibliography_for_leads():
    items = page_items(_drafts())
    by = {x["kind"]: x for x in items}
    assert by["stat"]["line"].startswith(STAT["label"] + "は43.2%（労働安全衛生調査")
    assert by["finding"]["lines"][0].startswith("マンチェスター大学の調査（2021年）では、")
    assert by["finding"]["lines"][1].startswith("ただ、この研究は、")
    # 民間の調査・有料の論文は、書誌と URL だけ（数字や一文の下書きは無い）
    assert "value" not in by["private_survey"]["f"] and "label" not in by["private_survey"]["f"]
    assert "claim_ja" not in by["paid_paper"]["f"]
    html = build_page({**_drafts(), "stats": [{**STAT, "label": "</script><b>"}]})
    assert "</script><b>" not in html and "\\u003c/script\\u003e" in html


def test_keys_change_when_the_draft_changes():
    assert stat_key(STAT) != stat_key({**STAT, "value": "43.3"})
    assert finding_key(FINDING) != finding_key({**FINDING, "claim_ja": "別の一文"})
    # 研究の使い方・手の種類・的を分け直したら、押し直す（設計 §6.6）
    for change in ({"use": "intervention"}, {"approach": "routine"}, {"target": "after_work_mind"}):
        assert finding_key(FINDING) != finding_key({**FINDING, **change}), change
    assert lead_key(PRIVATE) == lead_key({**PRIVATE, "why": "理由"})


def test_finding_item_shows_use_approach_target_and_the_s_source():
    tried = {
        **FINDING,
        "design": "experiment",
        "use": "intervention",
        "approach": "mindset",
        "target": "after_work_mind",
    }
    (item,) = [x for x in page_items({**_drafts(), "findings": [tried]}) if x["kind"] == "finding"]
    assert (item["use"], item["approach"], item["target"]) == (
        "試して確かめた研究",
        "考え方（マインドセット）",
        "after_work_mind",
    )
    assert item["src_s"] == "マンチェスター大学が、組に分けて試した実験（2021年）"
    assert item["src"] == "マンチェスター大学の実験（2021年）"  # 形式 A〜D の言い方は今のまま
    # 三つの短い文で話すときに声で読む、発表した所・人・年（名前の表記が要確認の行は読まない）
    assert item["by"] == "マンチェスター大学の研究者が、2021年に発表した"
    for name, by in (
        ("スミスら", "マンチェスター大学のスミスらが、2021年に発表した"),
        ("スミスら（表記は要確認）", ""),
    ):
        named = {**tried, "authors_ja": name}
        items = page_items({**_drafts(), "findings": [named]})
        assert [x["by"] for x in items if x["kind"] == "finding"] == [by]
    # use の無い下書き（前の形）でも止まらない
    old = {k: v for k, v in FINDING.items() if k not in ("use", "approach", "target")}
    (item,) = [x for x in page_items({**_drafts(), "findings": [old]}) if x["kind"] == "finding"]
    assert (item["use"], item["approach"], item["target"]) == ("", "", "")
    assert item["src_s"] == item["src"] == "マンチェスター大学の調査（2021年）"


def test_merge_writes_only_checked_rows(config_dir):
    checks = {
        stat_key(STAT): {"v": "ok", "at": _at(), "fix": {"value": "43.3"}, "trend": False},
        finding_key(FINDING): {"v": "ok", "at": _at(), "read": True, "retr": True},
        lead_key(PRIVATE): {
            "v": "ok",
            "at": _at(),
            "terms": True,
            "entry": {
                "label": "職場で学ぶ機会があると答えた人の割合",
                "value": "40",
                "unit": "%",
                "year": "2025",
                "survey": "パーソル総合研究所「働く1万人の成長実態調査」",
                "url": "https://rc.persol-group.co.jp/x",
            },
        },
        lead_key(PAID): {"v": "ng", "at": _at()},
        "s-unknown": {"v": "ok"},
    }
    res = merge_checks(_drafts(), checks, config_dir)
    assert res.stats_added == ["anzen_r6_amount", "priv_persol_growth"]
    assert res.stats_removed == ["rodo_r7_amount"] and res.rejected == ["paid-envy"]
    assert res.unknown == ["s-unknown"] and res.findings_added == ["FN-lonely-2021"]
    rows = _stats(config_dir)
    assert set(rows) == {"keep_me", "anzen_r6_amount", "priv_persol_growth"}
    new = rows["anzen_r6_amount"]
    # 人が直した数字を使う。増え方は「確かめた」に印が無ければ書かない
    assert (new["value"], new["trend"], new["trend_note"]) == ("43.3", "", "")
    assert (new["where"], new["checked_by"], new["checked_at"]) == (
        "概況 第17表",
        "オーナー",
        "2026-11-21",
    )
    assert rows["priv_persol_growth"]["survey"].startswith("パーソル総合研究所")
    found = read_findings(config_dir)
    assert [f.finding_id for f in found] == ["FN-lonely-2021"] and found[0].usable
    assert found[0].retraction_checked_at == "2026-11-21"


def test_merge_keeps_trend_only_when_ticked(config_dir):
    merge_checks(_drafts(), {stat_key(STAT): {"v": "ok", "at": _at(), "trend": True}}, config_dir)
    assert _stats(config_dir)["anzen_r6_amount"]["trend"] == "増加"


def test_merge_skips_rows_without_the_owner_checks(config_dir):
    checks = {
        finding_key(FINDING): {"v": "ok", "at": _at(), "read": True, "retr": False},
        lead_key(PRIVATE): {
            "v": "ok",
            "at": _at(),
            "terms": False,
            "entry": {"label": "x", "value": "1"},
        },
    }
    res = merge_checks(_drafts(), checks, config_dir)
    assert not res.findings_added and not res.stats_added and len(res.skipped) == 2
    assert not (config_dir / "findings.csv").exists()
    assert set(_stats(config_dir)) == {"rodo_r7_amount", "keep_me"}


def test_paid_paper_takes_the_owner_words_and_stays_copyrighted(config_dir):
    entry = {
        "claim_ja": "人と比べる人ほど、仕事に満足しにくい傾向がありました",
        "limits_ja": "ある会社の人を調べたもので、ほかの職場に当てはまるかは分かっていません",
        "population_ja": "アメリカの会社員300人",
        "design": "survey",
        "effect_ja": "",
        "replication": "not_tested",
        "authors_ja": "ドウら",
    }
    checks = {lead_key(PAID): {"v": "ok", "at": _at(), "read": True, "retr": True, "entry": entry}}
    res = merge_checks(_drafts(), checks, config_dir)
    assert res.findings_added == ["FN-paid-envy"]
    f = read_findings(config_dir)[0]
    assert f.license == "COPYRIGHTED" and f.usable and f.authors == "Doe, A."
    # 研究の種類を選ばなければ関係を調べた研究・手の種類なし。的は下書き（lead）のまま
    assert (f.use, f.approach, f.target) == ("association", "", "")
    lead = {**PAID, "target": "after_work_mind"}
    tried = {**entry, "design": "experiment", "use": "intervention", "approach": "mindset"}
    checks = {lead_key(lead): {"v": "ok", "at": _at(), "read": True, "retr": True, "entry": tried}}
    merge_checks({**_drafts(), "leads": [lead]}, checks, config_dir)
    f = read_findings(config_dir)[0]
    assert (f.use, f.approach, f.target) == ("intervention", "mindset", "after_work_mind")


def test_merge_trial_reads_the_blocked_keywords(config_dir):
    """取り込みの前の試しの読み込みも、除外の言葉（blocked_keywords.yaml）で臨床の研究を見る。"""
    clinical = {
        **FINDING,
        "design": "experiment",
        "use": "intervention",
        "approach": "mindset",
        "population_ja": "心療内科に通う会社員40人",  # 心療内科は除外の言葉の表にだけある
    }
    drafts = {**_drafts(), "findings": [clinical]}
    checks = {
        stat_key(STAT): {"v": "ok", "at": _at()},
        finding_key(clinical): {"v": "ok", "at": _at(), "read": True, "retr": True},
    }
    before = (config_dir / "stats.csv").read_text("utf-8")
    word = "除外カテゴリ『医療・診断・服薬』の言葉（「心療内科」）"
    with pytest.raises(SourcesError, match=word):
        merge_checks(drafts, checks, config_dir)
    assert (config_dir / "stats.csv").read_text("utf-8") == before
    assert not (config_dir / "findings.csv").exists()


def test_merge_writes_nothing_when_a_row_breaks_the_rules(config_dir):
    bad = {**FINDING, "claim_ja": "交流が孤独を必ず減らすことが証明されました"}
    drafts = {**_drafts(), "findings": [bad]}
    checks = {
        stat_key(STAT): {"v": "ok", "at": _at()},
        finding_key(bad): {"v": "ok", "at": _at(), "read": True, "retr": True},
    }
    before = (config_dir / "stats.csv").read_text("utf-8")
    with pytest.raises(SourcesError, match="findings.csv"):
        merge_checks(drafts, checks, config_dir)
    assert (config_dir / "stats.csv").read_text("utf-8") == before
    with pytest.raises(SourcesError, match="themes.yaml"):
        merge_checks(
            {**_drafts(), "stats": [{**STAT, "theme": "仕事"}]},
            {stat_key({**STAT, "theme": "仕事"}): {"v": "ok", "at": _at()}},
            config_dir,
        )
    # 研究の使い方・手の種類・的が決まりの言葉でない下書きも、何も書かない
    for change, word in (
        ({"use": "cause"}, "use・approach"),
        ({"use": ""}, "use・approach"),
        ({"approach": "habit"}, "use・approach"),
        ({"target": "After-Work"}, "target"),
    ):
        odd = {**FINDING, **change}
        checks = {finding_key(odd): {"v": "ok", "at": _at(), "read": True, "retr": True}}
        with pytest.raises(SourcesError, match=word):
            merge_checks({**_drafts(), "findings": [odd]}, checks, config_dir)
    assert (config_dir / "stats.csv").read_text("utf-8") == before
    assert not (config_dir / "findings.csv").exists()


def test_cli_page_and_merge(config_dir, tmp_path):
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps(_drafts(), ensure_ascii=False), "utf-8")
    out = tmp_path / "page.html"
    res = CliRunner().invoke(app, ["sources", "page", "--drafts", str(drafts), "--out", str(out)])
    assert res.exit_code == 0, res.output
    assert "統計 1・研究 1・あなたが読む資料 2 件" in res.output and out.exists()
    checks = tmp_path / "checks.json"
    checks.write_text(json.dumps({stat_key(STAT): {"v": "ok", "at": _at()}}), "utf-8")
    # 設定のファイルの隣に sources.yaml があれば、そのフォルダを config として読む
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        [
            "sources",
            "merge",
            "--drafts",
            str(drafts),
            "--from",
            str(checks),
            "--settings",
            str(settings),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "人が確かめた行：統計 1" in res.output and "koten db init" in res.output


def test_accept_rest_adds_ai_checked_rows_but_keeps_human_ones(config_dir):
    other = {**STAT, "stat_id": "anzen_r6_failure", "label": "失敗の割合", "replaces": ""}
    drafts = {**_drafts(), "stats": [STAT, other]}
    # 人が押した行・押していない行・違うを押した行
    checks = {stat_key(STAT): {"v": "ok", "at": _at("2026-11-23")}}
    res = merge_checks(drafts, checks, config_dir, accept_rest=True)
    assert res.stats_added == ["anzen_r6_amount"] and res.stats_ai == ["anzen_r6_failure"]
    assert res.findings_ai == ["FN-lonely-2021"] and not res.findings_added
    rows = _stats(config_dir)
    assert rows["anzen_r6_amount"]["checked_by"] == "オーナー"
    ai = rows["anzen_r6_failure"]
    # AI の行は下書きの日付、増え方は書かない（人が確かめたときだけ）
    assert (ai["checked_by"], ai["checked_at"], ai["trend"]) == (
        "AI（調べ役と見直し役）",
        "2026-11-21",
        "",
    )
    f = read_findings(config_dir)[0]
    assert f.status == "ai_checked" and f.usable and not f.human_verified
    assert f.retraction_checked_at == "2026-11-21"
    # 民間の調査・有料の論文は、押していなければ入れない
    assert "priv_persol_growth" not in rows
    # もう一度 AI で入れ直しても、人が確かめた行は上書きしない
    res = merge_checks(drafts, {}, config_dir, accept_rest=True)
    assert res.stats_ai == ["anzen_r6_failure"]
    assert _stats(config_dir)["anzen_r6_amount"]["checked_by"] == "オーナー"
    # 違うを押した行は入れない
    (config_dir / "stats.csv").write_text(
        "stat_id,theme,label,value,unit,survey,year,url,trend,trend_note,status\n", "utf-8"
    )
    res = merge_checks(drafts, {stat_key(other): {"v": "ng"}}, config_dir, accept_rest=True)
    assert "anzen_r6_failure" not in _stats(config_dir) and res.rejected == ["anzen_r6_failure"]


def test_ai_checked_needs_an_open_license(config_dir):
    from koten.findings import FindingsError

    row = {
        **FINDING,
        "license": "COPYRIGHTED",
        "status": "ai_checked",
        "verified_from": "full_text",
    }
    row.update(checked_by="AI", checked_at="2026-11-21", retraction_checked_at="2026-11-21")
    from koten.findings import COLUMNS
    from koten.sources.check import _csv_text

    (config_dir / "findings.csv").write_text(_csv_text(COLUMNS, [row]), "utf-8")
    with pytest.raises(FindingsError, match="CC BY・CC0"):
        read_findings(config_dir)


def test_todo_page_uses_the_ledger_text_and_the_draft_location(config_dir):
    from koten.sources.check import todo_drafts

    merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    # 台帳の数字を人が直したあとでも、ページは台帳の形（動画で言っている形）を出す
    text = (config_dir / "stats.csv").read_text("utf-8").replace(",43.2,", ",43.1,")
    (config_dir / "stats.csv").write_text(text, "utf-8")
    todo = {"episode_id": "E1", "stats": ["anzen_r6_amount"], "findings": ["FN-lonely-2021"]}
    data = todo_drafts(_drafts(), todo, config_dir)
    s = data["stats"][0]
    assert s["value"] == "43.1" and s["evidence"] == "仕事の量 43.2" and not s["replaces"]
    assert data["findings"][0]["status"] == "ai_checked" and data["made"] == "回 E1"
    with pytest.raises(SourcesError, match="台帳に無い"):
        todo_drafts(_drafts(), {"stats": ["nope"]}, config_dir)
    # 押したら人が確かめた行になる
    page = page_items(data)
    checks = {
        page[0]["k"]: {"v": "ok", "at": _at("2026-11-24")},
        page[1]["k"]: {"v": "ok", "at": _at("2026-11-24"), "read": True, "retr": True},
    }
    res = merge_checks(data, checks, config_dir)
    assert res.stats_added == ["anzen_r6_amount"] and res.findings_added == ["FN-lonely-2021"]
    assert _stats(config_dir)["anzen_r6_amount"]["value"] == "43.1"
    assert read_findings(config_dir)[0].human_verified


def _episode(script, data):
    """計算した数（企画の numbers）の無い回。"""
    from types import SimpleNamespace

    return SimpleNamespace(script=script, data=data, resolver=SimpleNamespace(numbers={}))


def test_unchecked_sources_lists_cited_rows_without_a_human_check():
    from types import SimpleNamespace

    from koten.media.produce import unchecked_sources

    script = {
        "chapters": [
            {
                "chapter_id": "ch1",
                "segments": [
                    {"seg_id": "a", "kind": "stat", "visual": {"ref": "s_ai"}},
                    {"seg_id": "b", "kind": "stat", "visual": {"ref": "s_human"}},
                    {"seg_id": "c", "kind": "narration", "findings": ["FN-ai", "FN-human"]},
                ],
            }
        ]
    }
    data = SimpleNamespace(
        stats={
            "s_ai": {"checked_by": "AI（調べ役と見直し役）"},
            "s_human": {"checked_by": "オーナー"},
            "s_unused": {"checked_by": ""},
        },
        findings={"FN-ai": {"status": "ai_checked"}, "FN-human": {"status": "verified"}},
    )
    assert unchecked_sources(_episode(script, data)) == ["s_ai", "FN-ai"]


def test_unchecked_parts_counts_delegated_stats_as_checked():
    from types import SimpleNamespace

    from koten.db import AI_CHECKER, DELEGATED_CHECKER
    from koten.media.produce import unchecked_parts

    script = {
        "chapters": [
            {
                "chapter_id": "ch1",
                "segments": [
                    {"seg_id": "a", "kind": "stat", "visual": {"ref": "s_ai"}},
                    {"seg_id": "b", "kind": "stat", "visual": {"ref": "s_deleg"}},
                ],
            }
        ]
    }
    data = SimpleNamespace(
        stats={"s_ai": {"checked_by": AI_CHECKER}, "s_deleg": {"checked_by": DELEGATED_CHECKER}},
        findings={},
    )
    got = unchecked_parts(_episode(script, data))
    assert got["stats"] == ["s_ai"]


def test_unchecked_sources_lists_the_series_behind_unchecked_keys():
    from types import SimpleNamespace

    from koten.db import AI_CHECKER
    from koten.media.produce import unchecked_parts, unchecked_sources

    # 系列の記号（1点・比べる2点）は、答えの unchecked（オーナーが確かめていない系列）で数える。
    # 語りに書いた記号も同じ（used_ids）。確かめ済みの系列の記号は並べない（R2-16）
    script = {
        "chapters": [
            {
                "chapter_id": "ch1",
                "segments": [
                    {"seg_id": "a", "kind": "stat", "visual": {"ref": "s_ai"}},
                    {"seg_id": "b", "kind": "stat", "visual": {"ref": "p@2025"}},
                    {"seg_id": "c", "kind": "narration", "text": "{{stat:q@2018~2025}}を見る"},
                    {"seg_id": "d", "kind": "narration", "text": "", "findings": ["FN-ai"]},
                ],
            }
        ]
    }
    data = SimpleNamespace(
        stats={
            "s_ai": {"checked_by": AI_CHECKER},
            "p@2025": {"kind": "point", "unchecked": ["p"]},
            "q@2018~2025": {"kind": "compare", "unchecked": []},
        },
        findings={"FN-ai": {"status": "ai_checked"}},
    )
    ep = _episode(script, data)
    assert unchecked_sources(ep) == ["s_ai", "p", "FN-ai"]
    assert unchecked_parts(ep) == {
        "stats": ["s_ai"],
        "series": ["p"],
        "keys": {"p": ["p@2025"]},
        "findings": ["FN-ai"],
        "facts": [],
        # 企画に筋も物語も無い回は、あらすじ・人物の状況・的・この回の筋が空
        "synopses": [],
        "scenes": [],
        "targets": [],
        "thesis": None,
    }


# --- 統計の系列（series） ----------------------------------------------------------

from koten.db import AI_CHECKER, HUMAN_CHECKER  # noqa: E402
from koten.sources.check import (  # noqa: E402
    collect_drafts,
    read_drafts,
    series_key,
    series_line,
    todo_drafts,
    with_series_data,
)
from koten.stats.report import series_from_draft  # noqa: E402
from koten.stats.series import (  # noqa: E402
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    check_sha,
    parse_points,
    read_point_rows,
    read_series_rows,
)

API_META = {
    "stats_data_id": "0003000001",
    "stat_name": "労働力調査",
    "gov_org": "総務省統計局",
    "title": "就業状態別人口",
    "title_no": "1-1",
    "survey_date": "2020",
    "open_date": "2021-02-01",
    "updated_date": "2021-03-01",
    "chosen": [{"class": "区分", "item": "計", "code": "001", "unit": ""}],
    "times": [{"code": "2020000000", "name": "2020年"}],
}
API_SERIES = {
    "series_id": "work_rate",
    "themes": ["仕事の量"],
    "label": "就業している人の割合",
    "unit": "％",
    "survey": "労働力調査",
    "publisher": "総務省統計局",
    "source_kind": "estat_api",
    "period_kind": "年",
    "selector": {"statsDataId": "0003000001", "cdCat01": "001"},
    "selector_names": {"cdCat01": "区分：計"},
    "table_title": "就業状態別人口",
    "url": "https://www.e-stat.go.jp/stat-search/files?toukei=1",
    "latest_known": "",
    "breaks": [],
    "trend": "増加",
    "trend_from": "2019",
    "trend_to": "2021",
    "trend_note": "3年続けて増えた",
    "where": "",
    "note": "",
    "evidence": "表 1-1 の計",
    "check_note": "",
}
FILE_SELECTOR = {
    "parts": [
        {
            "statInfId": "000031000001",
            "fileKind": "0",
            "sheet": "表1",
            "values": "D12:F12",
            "periods_cells": "D5:F5",
            "label_cells": ["A12"],
            "unit_cell": "B3",
        }
    ]
}
FILE_SERIES = {
    **API_SERIES,
    "series_id": "file_rate",
    "label": "ファイルの系列の割合",
    "source_kind": "estat_file",
    "selector": FILE_SELECTOR,
    "selector_names": {},
    "trend": "",
    "trend_from": "",
    "trend_to": "",
    "trend_note": "",
    "table_title": "表1",
}


def _prow(sid="work_rate", period="2019", value="10", **kw):
    row = {c: "" for c in POINTS_COLUMNS}
    row.update(series_id=sid, period=period, value=value, part="0", src_label="計")
    row.update(kw)
    return row


def _write_ledger(config_dir, points, series_rows=None):
    """series_rows を省くと、今の系列の行はそのまま（台帳に無い系列には数が付かない）。"""
    if series_rows is None:
        series_rows = read_series_rows(config_dir) if (config_dir / SERIES_FILE).exists() else []
    for name, cols, rows in (
        (POINTS_FILE, POINTS_COLUMNS, points),
        (SERIES_FILE, SERIES_COLUMNS, series_rows),
    ):
        with (config_dir / name).open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def _srow(item=API_SERIES, **kw):
    row = {c: "" for c in SERIES_COLUMNS}
    for c in SERIES_COLUMNS:
        v = item.get(c, "")
        if c == "themes":
            v = ";".join(v)
        elif isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        row[c] = v
    row.update(kw)
    if row["checked_by"] not in (
        HUMAN_CHECKER,
        DELEGATED_CHECKER,
    ):  # 増え方はオーナーか任せた確かめの行だけ（db.TREND_OWNER_PROBLEM）
        for c in ("trend", "trend_from", "trend_to", "trend_note"):
            row[c] = ""
    return row


@pytest.fixture
def sconf(config_dir):
    shutil.copy(DEFAULT_CONFIG_DIR / "blocked_keywords.yaml", config_dir / "blocked_keywords.yaml")
    meta_dir = config_dir.parent / "docs" / "estat"
    meta_dir.mkdir(parents=True)
    (meta_dir / "work_rate.json").write_text(json.dumps(API_META, ensure_ascii=False), "utf-8")
    _write_ledger(
        config_dir,
        [_prow(period="2019", value="10"), _prow(period="2020", value="11"),
         _prow(period="2021", value="12")],
        [_srow(API_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01")],
    )  # fmt: skip
    return config_dir


def _sdrafts(*series):
    return {"made": "2026-11-26", "stats": [], "findings": [], "leads": [], "series": list(series)}


def _skey(config_dir, item=API_SERIES):
    full = with_series_data(_sdrafts(item), config_dir)
    return series_key(full["series"][0])


def _only_ai_row(d):
    """台帳の系列の行が、最初の AI の行のまま（何も書いていない。全部の列を比べる）。"""
    return _series_file(d) == [_srow(API_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01")]


def _series_file(d):
    return read_series_rows(d)


def test_read_drafts_defaults_series_and_collect_keys_by_series_id(tmp_path):
    p1, p2 = tmp_path / "a.json", tmp_path / "b.json"
    p1.write_text(json.dumps({"made": "2026-11-01", "stats": []}), "utf-8")
    assert read_drafts(p1)["series"] == []
    p1.write_text(json.dumps(_sdrafts(API_SERIES)), "utf-8")
    p2.write_text(json.dumps(_sdrafts({**API_SERIES, "label": "あとの文"})), "utf-8")
    got = collect_drafts([p1, p2])
    assert [x["label"] for x in got["series"]] == ["あとの文"]
    assert collect_drafts([])["series"] == []


def test_with_series_data_adds_points_and_meta_without_touching_the_input(sconf):
    drafts = _sdrafts(API_SERIES, FILE_SERIES)
    full = with_series_data(drafts, sconf)
    assert "points" not in drafts["series"][0]
    api, file_ = full["series"]
    assert [p["period"] for p in api["points"]] == ["2019", "2020", "2021"]
    assert api["meta"]["title"] == "就業状態別人口"
    assert file_["points"] == [] and file_["meta"] is None


def test_series_card_shows_machine_values_and_only_label_is_editable(sconf):
    items = page_items(with_series_data(_sdrafts(API_SERIES), sconf))
    it = items[0]
    assert it["kind"] == "series" and it["id"] == "work_rate"
    assert list(it["f"]) == ["label"]
    assert it["line"] == "就業している人の割合は12％（労働力調査、2021年）"
    assert [(p["period"], p["value"]) for p in it["points"]] == [
        ("2019", "10"), ("2020", "11"), ("2021", "12")
    ]  # fmt: skip
    assert "区分：計" in it["chosen"]
    assert dict(it["source"])["統計名"] == "労働力調査"
    assert it["link"] == "https://www.e-stat.go.jp/dbview?sid=0003000001"
    assert it["trend"] == "増加" and it["trend_note"] == "3年続けて増えた"
    html = build_page(with_series_data(_sdrafts(API_SERIES), sconf))
    body = html.split("function cardSeries")[1].split("\nfunction ")[0]
    assert '"fix.label"' in body and '"fix.value"' not in body and '"fix.unit"' not in body
    assert "fix.year" not in body and "fix.survey" not in body


def test_series_line_is_the_newest_numeric_point(sconf):
    pts = parse_points([_prow(period="2021", value="", mark="-"), _prow(period="2020", value="11")])
    item = {**API_SERIES, "points": [dict(r) for r in [_prow(period="2020", value="11")]]}
    assert series_line(item, pts[1]) == "就業している人の割合は11％（労働力調査、2020年）"
    full = with_series_data(_sdrafts(API_SERIES), sconf)
    assert page_items(full)[0]["line"].endswith("12％（労働力調査、2021年）")


def test_series_line_reads_the_point_like_the_episode(sconf):
    # 今の値の文も、回で読む文と同じ（series_entry と format_stat）。指数の単位は値に付けず、
    # 基準を閉じ括弧の頭に置く（設計 §5.6・R2-14）
    pts = parse_points([_prow(period="2021", value="106.8")])
    idx = {**API_SERIES, "label": "所定外労働時間の指数", "unit": "指数（2020年平均＝100）"}
    assert series_line(idx, pts[0]) == (
        "所定外労働時間の指数は106.8（2020年平均＝100。労働力調査、2021年）"
    )
    # 保留の系列のカードにも文を出す（保留はカードの知らせで言う）
    held = {**API_SERIES, "status": "保留"}
    assert series_line(held, pts[0]) == "就業している人の割合は106.8％（労働力調査、2021年）"


def test_points_table_marks_gaps_marks_and_breaks(sconf):
    _write_ledger(
        sconf,
        [_prow(period="2018", value="9", src_label="計"),
         _prow(period="2020", value="", mark="x", src_label="総数"),
         _prow(period="2021", value="12", src_label="総数")],
    )  # fmt: skip
    pts = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["points"]
    assert [p["period"] for p in pts] == ["2018", "2019", "2020", "2021"]
    assert pts[1].get("gap") is True
    assert pts[2]["mark"] == "x" and pts[2]["brk"] is True and pts[3]["brk"] is False
    assert pts[0]["segment"] == 0 and pts[2]["segment"] == 1


def test_excerpt_provider_is_called_only_for_file_series(sconf):
    seen = []

    def provider(item):
        seen.append(item["series_id"])
        return {"rows": [["a", "b"]], "hl": [[0, 1]], "label_rows": [0]}

    items = page_items(with_series_data(_sdrafts(API_SERIES, FILE_SERIES), sconf), excerpt=provider)
    assert seen == ["file_rate"]
    assert items[0]["excerpt"] is None and items[1]["excerpt"]["hl"] == [[0, 1]]
    assert items[1]["link"].startswith("https://www.e-stat.go.jp/stat-search/file-download")


def test_draft_key_changes_once_points_exist(sconf):
    _write_ledger(sconf, [])
    before = _skey(sconf)
    _write_ledger(sconf, [_prow(period="2020", value="11")])
    after = _skey(sconf)
    assert before != after
    # 数が変われば、また変わる
    _write_ledger(sconf, [_prow(period="2020", value="12")])
    assert _skey(sconf) != after


def test_merge_ok_series_records_owner_and_sha(sconf):
    drafts = _sdrafts(API_SERIES)
    key = _skey(sconf)
    res = merge_checks(
        drafts, {key: {"v": "ok", "at": _at(), "fix": {"label": "働いている人の割合"}}}, sconf
    )
    assert res.series_added == ["work_rate"]
    row = _series_file(sconf)[0]
    assert list(row) == SERIES_COLUMNS
    assert row["checked_by"] == HUMAN_CHECKER and row["checked_at"] == "2026-11-21"
    assert row["label"] == "働いている人の割合" and row["themes"] == "仕事の量"
    assert json.loads(row["selector"]) == API_SERIES["selector"] and row["breaks"] == "[]"
    s = series_from_draft({**API_SERIES, "label": "働いている人の割合"})
    want = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    assert row["checked_sha"] == want
    # 直さなかったときの鍵・sha とは違う（label の直しを当てたあとの sha）
    plain = check_sha(series_from_draft(API_SERIES), parse_points(read_point_rows(sconf)), API_META)
    assert want != plain


def test_merge_ng_series_is_not_written(sconf):
    # 台帳の系列に「違う」：中身は書き換えず、保留にするだけ（L9）
    res = merge_checks(_sdrafts(API_SERIES), {_skey(sconf): {"v": "ng", "at": _at()}}, sconf)
    assert res.rejected == ["work_rate"] and res.series_added == [] and res.series_ai == []
    assert _series_file(sconf) == [
        _srow(API_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01", status="保留",
              note="2026-11-21 オーナーが「違う」")
    ]  # fmt: skip


def test_merge_replaces_same_id_keeps_order_and_appends(sconf):
    other = _srow({**FILE_SERIES, "series_id": "zzz_other"})
    old = _srow(API_SERIES, label="古い", checked_by=AI_CHECKER, checked_at="2026-11-01")
    _write_ledger(sconf, [_prow()], [old, other])
    key = _skey(sconf)
    merge_checks(_sdrafts(API_SERIES), {key: {"v": "ok", "at": _at()}}, sconf)
    ids = [r["series_id"] for r in _series_file(sconf)]
    assert ids == ["work_rate", "zzz_other"]  # 同じ場所で入れ替える（後ろに回さない）
    assert _series_file(sconf)[0]["label"] == API_SERIES["label"]
    new = _sdrafts({**FILE_SERIES, "series_id": "work_rate2"})
    assert merge_checks(new, {}, sconf, accept_rest=True).series_ai == ["work_rate2"]
    assert [r["series_id"] for r in _series_file(sconf)][-1] == "work_rate2"  # 新しいのは末尾


def test_accept_rest_series_is_ai_and_keeps_human_rows(sconf):
    file_item = {**FILE_SERIES}
    _write_ledger(sconf, [_prow(), _prow("file_rate", "2020", "5")])
    drafts = _sdrafts(API_SERIES, file_item)
    res = merge_checks(drafts, {}, sconf, accept_rest=True)
    assert sorted(res.series_ai) == ["file_rate", "work_rate"] and res.series_added == []
    rows = {r["series_id"]: r for r in _series_file(sconf)}
    assert rows["work_rate"]["checked_by"] == AI_CHECKER and rows["work_rate"]["checked_sha"] == ""
    assert rows["work_rate"]["trend"] == ""  # AI だけの行には増え方を入れない
    # 人が確かめた行は、AI の行で上書きしない
    human = {
        **rows["work_rate"],
        "checked_by": HUMAN_CHECKER,
        "checked_sha": "abc",
        "label": "人の文",
    }
    others = [r for r in _series_file(sconf) if r["series_id"] != "work_rate"]
    _write_ledger(sconf, [_prow(), _prow("file_rate", "2020", "5")], [human, *others])
    res = merge_checks(drafts, {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"]
    row = next(r for r in _series_file(sconf) if r["series_id"] == "work_rate")
    assert row["label"] == "人の文" and row["checked_by"] == HUMAN_CHECKER


def test_owner_ok_on_a_series_without_points_is_skipped(sconf):
    _write_ledger(sconf, [])
    drafts = _sdrafts(API_SERIES)
    res = merge_checks(drafts, {_skey(sconf): {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == [] and any(
        "数がまだ無い" in x and "koten stats fetch" in x for x in res.skipped
    )
    assert _only_ai_row(sconf)


def test_series_trend_kept_only_when_ticked_and_verified(sconf):
    key = _skey(sconf)
    merge_checks(_sdrafts(API_SERIES), {key: {"v": "ok", "at": _at(), "trend": False}}, sconf)
    assert _series_file(sconf)[0]["trend"] == ""
    assert _series_file(sconf)[0]["trend_from"] == ""
    merge_checks(_sdrafts(API_SERIES), {key: {"v": "ok", "at": _at(), "trend": True}}, sconf)
    row = _series_file(sconf)[0]
    assert (row["trend"], row["trend_from"], row["trend_to"]) == ("増加", "2019", "2021")
    assert row["trend_note"] == "3年続けて増えた"
    # 数が増え続けていないと、印を付けても入らない
    _write_ledger(sconf, [_prow(period="2019", value="10"), _prow(period="2020", value="9"),
                          _prow(period="2021", value="12")])  # fmt: skip
    assert page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["trend"] == ""
    key = _skey(sconf)
    merge_checks(_sdrafts(API_SERIES), {key: {"v": "ok", "at": _at(), "trend": True}}, sconf)
    assert _series_file(sconf)[0]["trend"] == ""


def test_broken_series_writes_nothing_anywhere(sconf):
    stats_before = (sconf / "stats.csv").read_text("utf-8")
    bad = {**API_SERIES, "themes": ["ない主題"]}
    drafts = {**_drafts(), "series": [bad]}
    checks = {
        stat_key(STAT): {"v": "ok", "at": _at()},
        finding_key(FINDING): {"v": "ok", "at": _at(), "read": True, "retr": True},
        _skey(sconf, bad): {"v": "ok", "at": _at()},
    }
    with pytest.raises(SourcesError, match="stat_series.csv"):
        merge_checks(drafts, checks, sconf)
    assert (sconf / "stats.csv").read_text("utf-8") == stats_before
    assert not (sconf / "findings.csv").exists()
    assert _only_ai_row(sconf)
    # 表の情報が無い estat_api の系列も止まる
    (sconf.parent / "docs" / "estat" / "work_rate.json").unlink()
    with pytest.raises(SourcesError, match="表の情報"):
        merge_checks(_sdrafts(API_SERIES), {_skey(sconf): {"v": "ok", "at": _at()}}, sconf)


def test_todo_series_comes_from_the_ledger(sconf):
    _write_ledger(
        sconf,
        [_prow()],
        [_srow(API_SERIES, label="台帳の文", checked_by=AI_CHECKER, checked_at="2026-11-01")],
    )
    drafts = _sdrafts({**API_SERIES, "label": "下書きの文", "evidence": "下書きの写し"})
    out = todo_drafts(drafts, {"episode_id": "E1", "series": ["work_rate"]}, sconf)
    (it,) = page_items(out)
    assert it["kind"] == "series" and it["label"] == "台帳の文" and it["evidence"] == "下書きの写し"
    assert [p["period"] for p in it["points"]] == ["2019"]
    assert it["source"] and out["made"] == "回 E1"
    with pytest.raises(SourcesError, match="台帳に無い行"):
        todo_drafts(drafts, {"series": ["nope"]}, sconf)


def test_episode_page_offers_the_series_trend_tick(sconf):  # R2-20
    # 台帳の行は AI の行で trend が無い。下書きの増え方（verify_trend が通る）を出す
    no_trend = {"trend": "", "trend_from": "", "trend_to": "", "trend_note": ""}
    _write_ledger(
        sconf,
        read_point_rows(sconf),
        [_srow(API_SERIES, **no_trend, checked_by=AI_CHECKER, checked_at="2026-11-01")],
    )
    todo = {"episode_id": "E1", "series": ["work_rate"]}
    it = page_items(todo_drafts(_sdrafts(API_SERIES), todo, sconf))[0]
    assert (it["trend"], it["trend_from"], it["trend_to"]) == ("増加", "2019", "2021")
    # 下書きにも増え方が無ければ出さない
    it = page_items(todo_drafts(_sdrafts({**API_SERIES, **no_trend}), todo, sconf))[0]
    assert it["trend"] == ""
    # 台帳の行にあれば台帳のまま（下書きで書き換えない）
    _write_ledger(
        sconf,
        read_point_rows(sconf),
        [
            _srow(
                API_SERIES, trend_note="台帳の注", checked_by=HUMAN_CHECKER, checked_at="2026-11-01"
            )
        ],
    )
    draft = {**API_SERIES, "trend_note": "下書きの注"}
    it = page_items(todo_drafts(_sdrafts(draft), todo, sconf))[0]
    assert it["trend_note"] == "台帳の注"


def test_todo_card_shows_the_sentences_read_in_the_episode(sconf):
    todo = {
        "episode_id": "E1",
        "series": ["work_rate"],
        "keys": {"work_rate": ["work_rate@2019~2021", "work_rate@2021"]},
    }
    it = page_items(todo_drafts(_sdrafts(), todo, sconf))[0]
    assert it["lines"] == [
        "就業している人の割合は、2019年の10％から、2021年には12％に上がった（労働力調査）",
        "就業している人の割合は12％（労働力調査、2021年）",
    ]
    assert it["tails"][0] == "、2019年の10％から、2021年には12％に上がった（労働力調査）"
    assert it["tails"][1] == "12％（労働力調査、2021年）"
    # 比べる文だけに動き（ページで label を直したときに、動きの言葉を決め直す）
    assert it["moves"] == [{"word": "上がった", "dir": "up", "ratio_unit": True}, {}]
    # 押した結果の鍵は、読む記号があっても無くても同じ（押した結果がそのまま使える）
    # （台帳の AI の行に増え方は無い。下書きの増え方は鍵に入るので、増え方の無い下書きで比べる）
    no_trend = {**API_SERIES, "trend": "", "trend_from": "", "trend_to": "", "trend_note": ""}
    assert it["k"] == _skey(sconf, no_trend)
    # 読む記号が無い系列（下書きのページなど）は3つとも空で、カードは今の1文
    plain = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    assert (plain["lines"], plain["tails"], plain["moves"]) == ([], [], [])
    assert plain["line"] == "就業している人の割合は12％（労働力調査、2021年）"


def test_todo_card_shows_keys_it_cannot_read_as_they_are(sconf):
    _write_ledger(
        sconf,
        [_prow(period="2019", value="12"), _prow(period="2020", value="12"),
         _prow(period="2021", value="", mark="…")],
        [_srow(API_SERIES, unit="人", checked_by=AI_CHECKER, checked_at="2026-11-01")],
    )  # fmt: skip
    keys = ["work_rate@2019~2020", "work_rate@2021", "work_rate@2020~2019", "work_rate@2019 ~2020",
            "other_rate@2020", "old_stat"]  # fmt: skip
    todo = {"episode_id": "E1", "series": ["work_rate"], "keys": {"work_rate": keys}}
    it = page_items(todo_drafts(_sdrafts(), todo, sconf))[0]
    assert it["lines"][0] == (
        "就業している人の割合は、2019年の12人から、2020年も12人で、変わらなかった（労働力調査）"
    )
    assert it["lines"][1:] == [
        "（work_rate@2021：2021 は数が無い（…））",
        "（work_rate@2020~2019：前の年を先に書く（2020~2019））",
        "（work_rate@2019 ~2020：記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>））",
        "（other_rate@2020：系列 work_rate の記号ではない）",
        "（old_stat：系列 work_rate の記号ではない）",
    ]
    # 読めない記号の文は、label を直しても組み直さない（tails は空）
    assert it["tails"][1:] == [""] * 5 and it["moves"][1:] == [{}] * 5
    assert it["moves"][0] == {"word": "変わらなかった", "dir": "same", "ratio_unit": False}


def test_cli_page_and_merge_with_series(sconf, tmp_path):
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps(_sdrafts(API_SERIES), ensure_ascii=False), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    out = tmp_path / "page.html"
    res = CliRunner().invoke(
        app,
        [
            "sources",
            "page",
            "--drafts",
            str(drafts),
            "--out",
            str(out),
            "--settings",
            str(settings),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "統計の系列 1" in res.output and "work_rate" in out.read_text("utf-8")
    checks = tmp_path / "checks.json"
    checks.write_text(json.dumps({_skey(sconf): {"v": "ok", "at": _at()}}), "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks),
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "統計の系列 1" in res.output and "koten db init" in res.output


def test_excerpt_from_grid_marks_value_cells_and_label_rows():
    from koten.sources.check import excerpt_from_grid

    grid = [[f"r{r}c{c}" for c in range(10)] for r in range(30)]
    # values D12:F12、periods_cells D5:F5、label A12、unit B3：全部が1つの表に入る
    x = excerpt_from_grid(FILE_SELECTOR["parts"][0], grid)
    assert [x["rows"][r][c] for r, c in x["hl"]] == ["r11c3", "r11c4", "r11c5"]
    assert (
        len(x["rows"]) <= 14
        and len(x["rows"][0]) <= 10
        and x["tables"] == [{k: x[k] for k in ("rows", "hl", "lab", "label_rows")}]
    )
    lab = {x["rows"][r][c] for r, c in x["lab"]}
    assert lab == {"r11c0", "r2c1", "r4c3", "r4c4", "r4c5"}  # 見出し・単位・年のセル
    red_row = x["hl"][0][0]
    assert x["rows"][red_row][0] == "r11c0"  # 見出しは数と同じ行の左に見える
    yellow = {x["rows"][i][3] for i in x["label_rows"]}
    assert {"r4c3", "r2c3"} <= yellow and red_row not in x["label_rows"]


def test_excerpt_from_grid_marks_every_cell_of_a_vertical_range():
    from koten.sources.check import excerpt_from_grid

    grid = [[f"r{r}c{c}" for c in range(10)] for r in range(30)]
    spec = {
        **FILE_SELECTOR["parts"][0],
        "values": "D5:D9",
        "label_cells": ["A6"],
        "unit_cell": "B2",
    }
    x = excerpt_from_grid(spec, grid)
    assert [x["rows"][r][c] for r, c in x["hl"]] == [f"r{r}c3" for r in range(4, 9)]
    # 数の列の中にある見出しの行（A6）は黄色にしない。窓の中の単位の行（B2）は黄色
    assert [x["rows"][i][1] for i in x["label_rows"]] == ["r1c1"]


def test_accept_rest_takes_in_a_series_without_points_as_ai(sconf):
    new = {**FILE_SERIES, "series_id": "brand_new"}  # 台帳に無い系列
    res = merge_checks(_sdrafts(new), {}, sconf, accept_rest=True)
    assert res.series_ai == ["brand_new"]
    row = {r["series_id"]: r for r in _series_file(sconf)}["brand_new"]
    assert row["checked_by"] == AI_CHECKER and row["checked_sha"] == ""
    assert read_point_rows(sconf) and "brand_new" not in {
        r["series_id"] for r in read_point_rows(sconf)
    }


def test_series_without_points_loads_into_the_ssd(sconf, tmp_path):
    from koten.db import connect, load_series

    _write_ledger(sconf, [])
    merge_checks(_sdrafts({**API_SERIES, "latest_known": "2023"}), {}, sconf, accept_rest=True)
    conn = connect(tmp_path / "ssd")
    assert load_series(conn, sconf, sconf.parent / "docs" / "estat")[0] == 1
    r = conn.execute("SELECT latest_period, stale FROM stat_series").fetchone()
    assert r["latest_period"] is None and r["stale"] == 1  # 数が無いので、今の数としては使えない


# --- 選び方（selector）の変更・数なしの「合っている」・鍵・抜き出し -----------------------

NEW_SELECTOR = {"parts": [{**FILE_SELECTOR["parts"][0], "values": "D13:F13"}]}


def _file_ledger(config_dir, by=HUMAN_CHECKER):
    """ファイル系列と api 系列が台帳にあり、それぞれ点がある。"""
    _write_ledger(
        config_dir,
        [_prow(), _prow("file_rate", "2019", "5"), _prow("file_rate", "2020", "6")],
        [
            _srow(API_SERIES),
            _srow(FILE_SERIES, checked_by=by, checked_at="2026-11-01"),
        ],
    )


def _changed_item():
    return {**FILE_SERIES, "selector": NEW_SELECTOR}


def test_selector_change_is_never_taken_in_ai_or_owner_row(sconf):
    NOTE = "台帳の file_rate と選び方が違う。新しい series_id で下書きする"
    for by in (HUMAN_CHECKER, AI_CHECKER):
        _file_ledger(sconf, by)
        it = page_items(with_series_data(_sdrafts(_changed_item()), sconf))[0]
        assert it["points"] == [] and it["has_numbers"] is False and it["line"] == ""
        assert it["selector_state"] == "different"
        before = [(sconf / f).read_text("utf-8") for f in (SERIES_FILE, POINTS_FILE)]
        for checks, rest in (({it["k"]: {"v": "ok", "at": _at()}}, False), ({}, True),
                             ({it["k"]: {"v": "ok", "at": _at()}}, True)):  # fmt: skip
            res = merge_checks(_sdrafts(_changed_item()), checks, sconf, accept_rest=rest)
            assert res.series_added == [] and res.series_ai == []
            assert any(NOTE in x and "--accept-rest" not in x for x in res.skipped), res.skipped
            # 行も数もそのまま
            assert [(sconf / f).read_text("utf-8") for f in (SERIES_FILE, POINTS_FILE)] == before
    same = page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]
    assert [p["period"] for p in same["points"]] == ["2019", "2020"] and same["has_numbers"]
    assert same["selector_state"] == "same"


def test_series_not_in_the_ledger_never_shows_stray_points(sconf):
    _write_ledger(sconf, [_prow(), _prow("stray_id", "2020", "9")])
    it = page_items(with_series_data(_sdrafts({**FILE_SERIES, "series_id": "stray_id"}), sconf))[0]
    assert it["points"] == [] and it["has_numbers"] is False and it["selector_state"] == "new"


def test_page_shows_the_instruction_and_refuses_ok_for_a_changed_selector(sconf):
    _file_ledger(sconf)
    html = build_page(with_series_data(_sdrafts(_changed_item()), sconf))
    assert 'it.kind === "series" && it.selector_note' in html
    assert "新しい series_id で下書きする" in html


def test_label_only_change_keeps_the_points(sconf):
    _file_ledger(sconf)
    item = {**FILE_SERIES, "label": "言い直したファイルの系列"}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["has_numbers"] and [p["period"] for p in it["points"]] == ["2019", "2020"]


def test_cli_prints_the_selector_note_and_writes_nothing(sconf, tmp_path):
    _file_ledger(sconf, AI_CHECKER)
    before = [(sconf / f).read_text("utf-8") for f in (SERIES_FILE, POINTS_FILE)]
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(_changed_item()), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest",
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "新しい series_id で下書きする" in res.output and "取り直す" not in res.output
    assert [(sconf / f).read_text("utf-8") for f in (SERIES_FILE, POINTS_FILE)] == before


def test_owner_ok_without_points_is_an_untapped_row(sconf):
    _write_ledger(sconf, [])
    drafts = _sdrafts(API_SERIES)
    key = _skey(sconf)
    res = merge_checks(drafts, {key: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == [] and res.series_ai == [] and _only_ai_row(sconf)
    assert any("--accept-rest" in x for x in res.skipped)
    res = merge_checks(drafts, {key: {"v": "ok", "at": _at()}}, sconf, accept_rest=True)
    assert res.series_ai == ["work_rate"] and res.series_added == []
    assert any("数がまだ無い" in x for x in res.skipped)
    assert _series_file(sconf)[0]["checked_by"] == AI_CHECKER


def test_page_refuses_ok_when_a_series_has_no_numbers(sconf):
    _write_ledger(sconf, [])
    html = build_page(with_series_data(_sdrafts(API_SERIES), sconf))
    assert 'it.kind === "series" && !it.has_numbers' in html and "数が入るまで押せません" in html
    assert page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["has_numbers"] is False
    # 数でない印だけの系列も「数が無い」
    _write_ledger(sconf, [_prow(value="", mark="x")])
    assert page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["has_numbers"] is False


def test_series_link_and_count_ignore_gaps_and_bad_schemes():
    html = build_page({"made": "", "stats": [], "findings": [], "leads": [], "series": []})
    assert "const webUrl" in html and "filter((p) => !p.gap).length" in html
    assert "opener(webUrl(it.link) || webUrl(it.url)" in html


def test_series_key_has_id_and_trend_and_survey(sconf):
    a = with_series_data(_sdrafts(API_SERIES), sconf)["series"][0]
    b = {**a, "series_id": "work_rate_b"}
    assert series_key(a) != series_key(b)  # 中身が同じでも、別の系列は別の鍵
    assert series_key(a) != series_key({**a, "trend_note": "言い直した"})
    assert series_key(a) != series_key({**a, "survey": "別の調査"})
    assert series_key(a) != series_key({**a, "period_kind": "年度"})
    # 取り込み：同じ中身の2系列がどちらも入る
    _write_ledger(sconf, [_prow(), _prow("work_rate_b", "2019", "10")])
    (sconf.parent / "docs" / "estat" / "work_rate_b.json").write_text(
        json.dumps(API_META, ensure_ascii=False), "utf-8"
    )
    drafts = _sdrafts(API_SERIES, {**API_SERIES, "series_id": "work_rate_b"})
    res = merge_checks(drafts, {}, sconf, accept_rest=True)
    assert sorted(res.series_ai) == ["work_rate", "work_rate_b"]


def test_stats_only_merge_cannot_reuse_a_series_id(sconf):
    _write_ledger(sconf, [_prow()], [_srow(API_SERIES)])
    before = (sconf / "stats.csv").read_text("utf-8")
    stat = {**STAT, "stat_id": "work_rate", "replaces": ""}
    with pytest.raises(SourcesError, match="work_rate"):
        merge_checks(
            {**_drafts(), "stats": [stat]}, {stat_key(stat): {"v": "ok", "at": _at()}}, sconf
        )
    assert (sconf / "stats.csv").read_text("utf-8") == before


def test_missing_blocked_keywords_stops_the_series_merge(sconf):
    (sconf / "blocked_keywords.yaml").unlink()
    before = [(sconf / f).read_bytes() for f in (SERIES_FILE, POINTS_FILE, "stats.csv")]
    with pytest.raises(SourcesError, match="blocked_keywords"):
        merge_checks(_sdrafts(API_SERIES), {}, sconf, accept_rest=True)
    assert [(sconf / f).read_bytes() for f in (SERIES_FILE, POINTS_FILE, "stats.csv")] == before


def test_todo_survives_a_short_ledger_row(sconf):
    (sconf / SERIES_FILE).write_text(",".join(SERIES_COLUMNS) + "\nwork_rate,仕事の量\n", "utf-8")
    out = todo_drafts(_sdrafts(API_SERIES), {"series": ["work_rate"]}, sconf)
    assert out["series"][0]["series_id"] == "work_rate"


# --- ファイルの抜き出し（file_excerpt・_series_excerpt） --------------------------------


def _csv_file(path):
    rows = [[f"r{r}c{c}" for c in range(8)] for r in range(16)]
    rows[11][3:6] = ["10.1", "10.2", "10.3"]
    path.write_text("\n".join(",".join(r) for r in rows), "utf-8")
    return path


def _file_item():
    spec = {**FILE_SELECTOR["parts"][0], "sheet": ""}
    return {**FILE_SERIES, "selector": {"parts": [spec]}, "points": [], "meta": None}


def test_file_excerpt_fetches_the_newest_part_and_cuts_the_cells(tmp_path):
    from koten.sources.check import file_excerpt

    seen = []

    def fetch(url, rel):
        seen.append((url, rel))
        return _csv_file(tmp_path / "f.csv"), "2026-11-27"

    x = file_excerpt(_file_item(), fetch)
    assert seen == [
        ("https://www.e-stat.go.jp/stat-search/file-download?statInfId=000031000001&fileKind=0",
         "files/000031000001_0")
    ]  # fmt: skip
    assert [x["rows"][r][c] for r, c in x["hl"]] == ["10.1", "10.2", "10.3"]


def test_file_excerpt_refuses_ids_that_are_not_digits(tmp_path):
    from koten.sources.check import file_excerpt

    item = _file_item()
    item["selector"]["parts"][0]["statInfId"] = "../../etc"
    with pytest.raises(SourcesError, match="数字"):
        file_excerpt(item, lambda url, rel: pytest.fail("取りに行かない"))


class _FakeFetcher:
    def __init__(self, path=None, error=None):
        self.path, self.error, self.manifest, self.calls = path, error, {}, []

    def fetch(self, url, rel, refresh=False, validate=None):
        self.calls.append(rel)
        if self.error:
            raise self.error
        return self.path, None


def _cli_settings(config_dir):
    import koten.cli as cli

    path = config_dir / "s.toml"
    root = config_dir.parent
    path.write_text(
        f'[paths]\nhdd_root = "{root / "nohdd"}"\nssd_root = "{root / "ssd"}"\n', "utf-8"
    )
    return cli, cli._settings(str(path))


def test_series_excerpt_provider_reads_through_the_fetcher(sconf, tmp_path, monkeypatch):
    cli, s = _cli_settings(sconf)
    fake = _FakeFetcher(_csv_file(tmp_path / "f.csv"))
    monkeypatch.setenv("KOTEN_CONTACT", "t@koten.invalid")
    monkeypatch.setattr(cli, "_make_fetcher", lambda s, raw_dir, client=None: fake)
    x = cli._series_excerpt(s)(_file_item())
    assert x and fake.calls == ["files/000031000001_0"]


def test_series_excerpt_provider_notes_failures_and_still_returns_none(
    sconf, tmp_path, monkeypatch, capsys
):
    cli, s = _cli_settings(sconf)
    monkeypatch.setenv("KOTEN_CONTACT", "t@koten.invalid")
    fake = _FakeFetcher(error=OSError("取れない"))
    monkeypatch.setattr(cli, "_make_fetcher", lambda s, raw_dir, client=None: fake)
    assert cli._series_excerpt(s)(_file_item()) is None
    assert "ファイルの抜き出しを作れません" in capsys.readouterr().err


def test_sources_page_works_without_a_contact_and_says_so_once(sconf, tmp_path, monkeypatch):
    monkeypatch.delenv("KOTEN_CONTACT", raising=False)
    drafts = tmp_path / "d.json"
    two = {**_file_item(), "series_id": "file_rate2"}
    drafts.write_text(json.dumps(_sdrafts(_file_item(), two), ensure_ascii=False), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    out = tmp_path / "p.html"
    res = CliRunner().invoke(
        app,
        [
            "sources",
            "page",
            "--drafts",
            str(drafts),
            "--out",
            str(out),
            "--settings",
            str(settings),
        ],
    )
    assert res.exit_code == 0, res.output
    assert res.output.count("KOTEN_CONTACT") == 1 and "file_rate2" in out.read_text("utf-8")


def test_series_excerpt_provider_survives_a_bad_manifest(sconf, monkeypatch, capsys):
    cli, s = _cli_settings(sconf)
    monkeypatch.setenv("KOTEN_CONTACT", "t@koten.invalid")

    def boom(s, raw_dir, client=None):
        raise TypeError("ManifestEntry.__init__() got an unexpected keyword argument 'x'")

    monkeypatch.setattr(cli, "_make_fetcher", boom)
    assert cli._series_excerpt(s)(_file_item()) is None
    assert "ファイルの抜き出しを作れません" in capsys.readouterr().err


def test_contact_note_tells_unset_from_malformed(sconf, monkeypatch, capsys):
    cli, s = _cli_settings(sconf)
    monkeypatch.delenv("KOTEN_CONTACT", raising=False)
    assert cli._series_excerpt(s)(_file_item()) is None
    assert "設定されていない" in capsys.readouterr().err
    monkeypatch.setenv("KOTEN_CONTACT", "nowhere")
    assert cli._series_excerpt(s)(_file_item()) is None
    assert "形が正しくない" in capsys.readouterr().err


# --- 部分を足した estat_file の系列（growth）・selector がまだ無い下書き ------------------

PART2 = {**FILE_SELECTOR["parts"][0], "statInfId": "000031000002", "values": "D12:F12"}


def _grown(**over):
    parts = [{**FILE_SELECTOR["parts"][0], **over.pop("first", {})}, PART2]
    return {**FILE_SERIES, "selector": {"parts": parts[: over.pop("n", 2)]}, **over}


def _pp(*part_years):
    """file_rate の点。(部分の番号, 年) の並びから。"""
    return parse_points([_prow("file_rate", y, "5", part=str(i)) for i, y in part_years])


def test_selection_change_rules():
    from koten.stats.series import selection_change as sc

    one = FILE_SELECTOR
    p0 = one["parts"][0]
    got0 = _pp((0, "2019"), (0, "2020"))  # 1 番目の部分は数を取った
    assert sc("estat_file", one, one, points=got0) == "same"
    assert sc("estat_file", {"parts": [p0, PART2]}, one, points=got0) == "growth"
    assert sc("estat_file", {"parts": [{**p0, "updated": "2027-01-01"}]}, one, points=got0) == (
        "growth"
    )
    assert (
        sc(
            "estat_file",
            {"parts": [{**p0, "label_cells": ["A13"], "unit_cell": "B4"}]},
            one,
            points=got0,
        )
        == "growth"
    )
    assert sc("estat_file", {"parts": [{**p0, "values": "D13:F13"}]}, one, points=got0) == (
        "different"
    )
    for key in ("statInfId", "fileKind", "sheet", "periods_cells"):
        assert sc("estat_file", {"parts": [{**p0, key: "9"}]}, one, points=got0) == "different"
    # 数を取った部分を外した下書きは、台帳より古い下書き
    assert sc("estat_file", {"parts": []}, one, points=got0) == "stale"
    two = {"parts": [p0, PART2]}
    assert sc("estat_file", {"parts": [PART2, p0]}, two, points=got0) == "different"  # 並べ替え
    assert sc("estat_file", {"parts": [PART2]}, two, points=got0) == "different"
    assert (
        sc("estat_api", {"statsDataId": "1", "cdCat01": "2"}, {"statsDataId": "1"}, points=[])
        == "different"
    )
    assert sc("estat_api", {"statsDataId": "1"}, {"statsDataId": "1"}, points=[]) == "same"


def _growth_ledger(config_dir, by):
    _write_ledger(
        config_dir,
        [_prow(), _prow("file_rate", "2019", "5"), _prow("file_rate", "2020", "6")],
        [_srow(API_SERIES), _srow(FILE_SERIES, checked_by=by, checked_at="2026-11-01",
                                  checked_sha="abc")],
    )  # fmt: skip


def test_growth_card_is_pointless_and_refuses_ok(sconf):
    _growth_ledger(sconf, HUMAN_CHECKER)
    it = page_items(with_series_data(_sdrafts(_grown()), sconf))[0]
    assert it["selector_state"] == "growth" and it["points"] == [] and not it["has_numbers"]
    note = it["selector_note"]
    assert note.startswith("部分を足した・直した")
    # 先に Mac の確かめるだけの取得で部分を確かめ、そのあと取り込んで数を取る
    a = note.index("uv run koten stats fetch --drafts <下書き>")
    b = note.index("merge --accept-rest")
    assert a < b and "koten stats fetch で数を取ってから確かめる" in note[b:]


def test_growth_merge_downgrades_an_owner_row_and_keeps_the_points(sconf):
    _growth_ledger(sconf, HUMAN_CHECKER)
    item = _grown()
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    points = (sconf / POINTS_FILE).read_bytes()
    # 押さないとき：何も書かない（--accept-rest の案内）
    before = (sconf / SERIES_FILE).read_bytes()
    res = merge_checks(_sdrafts(item), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_ai == [] and (sconf / SERIES_FILE).read_bytes() == before
    assert any(
        x.startswith("file_rate：部分を足した・直した")
        and x.index("uv run koten stats fetch --drafts <下書き>") < x.index("--accept-rest")
        for x in res.skipped
    ), res.skipped
    res = merge_checks(_sdrafts(item), {it["k"]: {"v": "ok", "at": _at()}}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"] and res.series_downgraded == ["file_rate"]
    assert res.series_added == []
    row = {r["series_id"]: r for r in _series_file(sconf)}["file_rate"]
    assert row["checked_by"] == AI_CHECKER and row["checked_sha"] == ""
    assert len(json.loads(row["selector"])["parts"]) == 2
    assert (sconf / POINTS_FILE).read_bytes() == points  # 数は外さない


def test_growth_merge_on_an_ai_row_is_not_a_downgrade_and_cli_prints_it(sconf, tmp_path):
    _growth_ledger(sconf, AI_CHECKER)
    res = merge_checks(_sdrafts(_grown()), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"] and res.series_downgraded == []
    _growth_ledger(sconf, HUMAN_CHECKER)
    drafts = tmp_path / "d.json"
    drafts.write_text(
        json.dumps(_sdrafts(_grown(first={"updated": "2027-01-01"})), ensure_ascii=False), "utf-8"
    )
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest",
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "file_rate：部分を足した・直したので AI の行に戻した。数を取ってから確かめ直す" in (
        res.output
    )


def test_updated_only_is_growth_and_identity_changes_are_different(sconf):
    _growth_ledger(sconf, AI_CHECKER)
    upd = _grown(n=1, first={"updated": "2027-01-01"})
    assert page_items(with_series_data(_sdrafts(upd), sconf))[0]["selector_state"] == "growth"
    for item in (_grown(n=1, first={"values": "D13:F13"}),
                 {**FILE_SERIES, "selector": {"parts": [PART2]}}):  # fmt: skip
        full = with_series_data(_sdrafts(item), sconf)
        got = page_items(full)[0]
        assert got["selector_state"] == "different"
        res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
        assert res.series_ai == [] and any(
            "新しい series_id で下書きする" in x for x in res.skipped
        )


def test_unresolved_selector_gets_the_meta_instruction(sconf):
    item = {**API_SERIES, "selector": {}, "series_id": "later_rate"}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["selector_state"] == "unresolved"
    assert it["selector_note"] == SELECTOR_UNRESOLVED["estat_api"]
    assert "uv run koten stats meta --drafts <下書き>" in it["selector_note"]
    html = build_page(with_series_data(_sdrafts(item), sconf))
    assert "it.selector_note" in html
    before = (sconf / SERIES_FILE).read_bytes()
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and (sconf / SERIES_FILE).read_bytes() == before
    assert any("selector がまだ無い" in x and "選び方が違う" not in x for x in res.skipped)
    # 台帳にある系列でも、selector が空なら「違う」ではなく「まだ無い」
    ledger_item = {**API_SERIES, "selector": {}}
    it = page_items(with_series_data(_sdrafts(ledger_item), sconf))[0]
    assert it["selector_state"] == "unresolved" and "選び方が違う" not in it["selector_note"]


# --- 数を取った部分だけが変えられない（R23）・重なる部分・古い下書き・selector の形 -------------

EXP0 = {"statInfId": "000031000001", "fileKind": "0", "sheet": "表1", "values": "D12:E12",
        "periods": ["2019", "2020"], "label_cells": ["A12"]}  # fmt: skip
EXP1 = {**EXP0, "statInfId": "000031000002", "periods": ["2021"]}


def _exp_item(parts):
    return {**FILE_SERIES, "selector": {"parts": parts}}


def _exp_ledger(config_dir, parts, part_years, by=AI_CHECKER):
    """file_rate（部分は parts）と work_rate が台帳にある。file_rate の点は (部分の番号, 年)。"""
    sha = "abc" if by == HUMAN_CHECKER else ""
    _write_ledger(
        config_dir,
        [_prow(), *(_prow("file_rate", y, "5", part=str(i)) for i, y in part_years)],
        [_srow(API_SERIES),
         _srow(_exp_item(parts), checked_by=by, checked_at="2026-11-01", checked_sha=sha)],
    )  # fmt: skip


def _ledger_bytes(config_dir):
    return [(config_dir / f).read_bytes() for f in (SERIES_FILE, POINTS_FILE, "stats.csv")]


def _file_row(config_dir):
    return {r["series_id"]: r for r in _series_file(config_dir)}["file_rate"]


def test_selection_change_freezes_only_the_parts_with_points():
    from koten.stats.series import selection_change as sc

    ledger = {"parts": [EXP0, EXP1]}
    only0 = _pp((0, "2019"), (0, "2020"))  # 2 番目の部分はまだ数を取っていない
    fixed1 = {**EXP1, "values": "D13:E13"}
    assert sc("estat_file", {"parts": [EXP0, fixed1]}, ledger, points=only0) == "growth"
    assert sc("estat_file", {"parts": [EXP0]}, ledger, points=only0) == "growth"  # 外す
    moved0 = {**EXP0, "values": "D13:E13"}
    assert sc("estat_file", {"parts": [moved0, EXP1]}, ledger, points=only0) == "different"
    # 数がまだ1つも無い系列は、どの部分を変えても growth。同じなら same
    other = {"parts": [{**EXP0, "statInfId": "000031000009"}]}
    assert sc("estat_file", other, ledger, points=[]) == "growth"
    assert sc("estat_file", ledger, ledger, points=[]) == "same"
    # 両方の部分に数がある：前の部分だけの下書きは台帳より古い。2 番目を変えるのは different
    both = _pp((0, "2019"), (1, "2021"))
    assert sc("estat_file", {"parts": [EXP0]}, ledger, points=both) == "stale"
    assert sc("estat_file", {"parts": [EXP0, fixed1]}, ledger, points=both) == "different"
    assert sc("estat_file", {"parts": [EXP0, fixed1, EXP1]}, ledger, points=both) == "different"
    # 番号の間の数の無い部分は直せる（数のある部分の番号は動かせない）
    three = {"parts": [EXP0, EXP1, {**EXP1, "statInfId": "000031000003"}]}
    gap = _pp((0, "2019"), (2, "2022"))
    assert sc("estat_file", {"parts": [EXP0, fixed1, three["parts"][2]]}, three, points=gap) == (
        "growth"
    )
    assert sc("estat_file", {"parts": [EXP0, three["parts"][2]]}, three, points=gap) == "different"
    # どの部分の数か分からない点があれば、台帳の部分は全部変えられない
    odd = parse_points([_prow("file_rate", "2019", "5", part="")])
    assert sc("estat_file", {"parts": [EXP0, fixed1]}, ledger, points=odd) == "different"
    assert sc("estat_file", {"parts": [EXP0]}, ledger, points=odd) == "stale"


def test_selection_change_normalizes_the_values_it_compares():
    from koten.stats.series import selection_change as sc

    p0 = FILE_SELECTOR["parts"][0]
    got0 = _pp((0, "2019"))
    one = {"parts": [p0]}
    # periods の [] と null と書いていない、statInfId の前後の空白は同じ
    for draft in ({**p0, "periods": []}, {**p0, "periods": None},
                  {**p0, "statInfId": " 000031000001 ", "values": "D12:F12 "}):  # fmt: skip
        assert sc("estat_file", {"parts": [draft]}, one, points=got0) == "same", draft
        assert sc("estat_file", {"parts": [draft, PART2]}, one, points=got0) == "growth", draft
    assert sc("estat_file", {"parts": [{**EXP0, "periods": [2019, 2020]}]}, {"parts": [EXP0]},
              points=got0) == "same"  # fmt: skip
    # sheet の "" は CSV。書いていないのとは違う
    csv0 = {**p0, "sheet": ""}
    no_sheet = {k: v for k, v in p0.items() if k != "sheet"}
    assert sc("estat_file", {"parts": [no_sheet]}, {"parts": [csv0]}, points=got0) == "different"


def test_normalized_same_selector_keeps_the_points_on_the_card(sconf):
    _growth_ledger(sconf, AI_CHECKER)
    spaced = {**FILE_SELECTOR["parts"][0], "statInfId": " 000031000001", "periods": []}
    it = page_items(with_series_data(_sdrafts(_exp_item([spaced])), sconf))[0]
    assert it["selector_state"] == "same" and it["has_numbers"] and it["selector_note"] == ""


def test_stale_draft_is_told_to_follow_the_ledger_and_writes_nothing(sconf):
    note = "下書きが台帳より古い（台帳の部分のほうが多い）。下書きを台帳に合わせる"
    _exp_ledger(sconf, [EXP0, EXP1], [(0, "2019"), (0, "2020"), (1, "2021")])
    item = _exp_item([EXP0])
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["selector_state"] == "stale" and not it["has_numbers"]
    assert it["selector_note"] == note
    before = _ledger_bytes(sconf)
    for checks, rest in (({it["k"]: {"v": "ok", "at": _at()}}, False), ({}, True)):
        res = merge_checks(_sdrafts(item), checks, sconf, accept_rest=rest)
        assert res.series_ai == [] and res.series_added == []
        assert f"file_rate：{note}" in res.skipped
        assert _ledger_bytes(sconf) == before


def test_growth_part_that_hits_a_fetched_year_is_refused(sconf):
    _exp_ledger(sconf, [EXP0], [(0, "2019"), (0, "2020")], by=HUMAN_CHECKER)
    bad = {**EXP1, "periods": ["2020", "2021"]}  # 新しい年のファイルに前の年も載っている
    item = _exp_item([EXP0, bad])
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["selector_state"] == "growth" and not it["has_numbers"]
    assert it["selector_note"] == (
        "足した部分が前の部分と重なる（2 番目の部分の 2020 年はもう数がある）。下書きを直す"
    )
    before = _ledger_bytes(sconf)
    for checks, rest in (({}, True), ({it["k"]: {"v": "ok", "at": _at()}}, True), ({}, False)):
        res = merge_checks(_sdrafts(item), checks, sconf, accept_rest=rest)
        assert res.series_ai == [] and res.series_downgraded == [] and res.series_added == []
        assert (
            "file_rate：足した部分が前の部分と重なる（2 番目の部分の 2020 年はもう数がある）。"
            "下書きを直す"
        ) in res.skipped, res.skipped
        assert _ledger_bytes(sconf) == before


def test_growth_parts_whose_periods_meet_each_other_are_refused(sconf):
    _exp_ledger(sconf, [EXP0], [(0, "2019"), (0, "2020")])
    twin = {**EXP1, "statInfId": "000031000003", "periods": ["2021", "2022"]}
    item = _exp_item([EXP0, EXP1, twin])
    before = _ledger_bytes(sconf)
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and _ledger_bytes(sconf) == before
    assert (
        "file_rate：足した部分が前の部分と重なる（3 番目の部分の 2021 年は 2 番目の部分にもある）。"
        "下書きを直す"
    ) in res.skipped, res.skipped


def test_growth_part_that_repeats_another_part_is_refused(sconf):
    _exp_ledger(sconf, [EXP0], [(0, "2019"), (0, "2020")])
    # 同じ表の同じセルを、別の年として読む（ファイルの取得では見つからない）
    dup = {**EXP0, "statInfId": " 000031000001", "periods": ["2021", "2022"]}
    item = _exp_item([EXP0, dup])
    assert page_items(with_series_data(_sdrafts(item), sconf))[0]["selector_note"].startswith(
        "足した部分が前の部分と重なる（2 番目の部分は 1 番目と同じセルを読む"
    )
    before = _ledger_bytes(sconf)
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and _ledger_bytes(sconf) == before
    assert any(
        x.startswith("file_rate：足した部分が前の部分と重なる（2 番目の部分は 1 番目と同じセル")
        for x in res.skipped
    ), res.skipped


def test_unfetched_part_can_be_fixed_or_removed_by_a_later_draft(sconf):
    fixed = [EXP0, {**EXP1, "values": "D13:E13"}]
    for parts in (fixed, [EXP0]):
        _exp_ledger(sconf, [EXP0, EXP1], [(0, "2019"), (0, "2020")], by=HUMAN_CHECKER)
        item = _exp_item(parts)
        assert with_series_data(_sdrafts(item), sconf)["series"][0]["selector_state"] == "growth"
        points = (sconf / POINTS_FILE).read_bytes()
        res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
        assert res.series_ai == ["file_rate"] and res.series_downgraded == ["file_rate"]
        row = _file_row(sconf)
        assert json.loads(row["selector"])["parts"] == parts and row["checked_by"] == AI_CHECKER
        assert (sconf / POINTS_FILE).read_bytes() == points
    # 数を取った部分を変えるのは、今までどおり different
    _exp_ledger(sconf, [EXP0, EXP1], [(0, "2019"), (0, "2020")])
    moved = _exp_item([{**EXP0, "values": "D13:E13"}, EXP1])
    assert with_series_data(_sdrafts(moved), sconf)["series"][0]["selector_state"] == "different"
    res = merge_checks(_sdrafts(moved), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and any("新しい series_id で下書きする" in x for x in res.skipped)


def test_overlapping_part_from_before_has_a_working_repair_path(sconf):
    # オーナーの行：1 番目の部分は 2019・2020 年。2020・2021 年の部分を足す下書きは入らない
    _exp_ledger(sconf, [EXP0], [(0, "2019"), (0, "2020")], by=HUMAN_CHECKER)
    bad = {**EXP1, "periods": ["2020", "2021"]}
    res = merge_checks(_sdrafts(_exp_item([EXP0, bad])), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and any("重なる" in x for x in res.skipped)
    # 前の決まりで、重なる部分が台帳に入ってしまった形（取れないので 2 番目の部分に数は無い）
    for parts in ([EXP0, {**bad, "periods": ["2021"]}], [EXP0]):
        _exp_ledger(sconf, [EXP0, bad], [(0, "2019"), (0, "2020")])
        res = merge_checks(_sdrafts(_exp_item(parts)), {}, sconf, accept_rest=True)
        assert res.series_ai == ["file_rate"], res.skipped
        assert json.loads(_file_row(sconf)["selector"])["parts"] == parts


def test_unresolved_note_follows_the_source_kind(sconf):
    file_item = {k: v for k, v in FILE_SERIES.items() if k != "selector"}
    for item in (file_item, {**FILE_SERIES, "selector": {}}, {**FILE_SERIES, "selector": ""}):
        it = page_items(with_series_data(_sdrafts(item), sconf))[0]
        assert it["selector_state"] == "unresolved"
        assert it["selector_note"] == "selector（parts）がまだ無い。ファイルの位置を下書きに書く"
        before = _ledger_bytes(sconf)
        res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
        assert res.series_ai == [] and _ledger_bytes(sconf) == before
        assert "file_rate：selector（parts）がまだ無い。ファイルの位置を下書きに書く" in res.skipped
    api = {k: v for k, v in API_SERIES.items() if k != "selector"}
    it = page_items(with_series_data(_sdrafts(api), sconf))[0]
    assert it["selector_note"] == SELECTOR_UNRESOLVED["estat_api"]


def test_selector_that_is_not_an_object_is_named_and_writes_nothing(sconf):
    note = "selector が JSON のオブジェクトになっていない"
    for bad in ("oops", [1, 2], 5, True, "[]", '"x"'):
        for base in (API_SERIES, FILE_SERIES):
            item = {**base, "series_id": "bad_sel", "selector": bad}
            it = page_items(with_series_data(_sdrafts(item), sconf))[0]
            assert it["selector_state"] == "invalid" and it["selector_note"] == note, bad
            assert not it["has_numbers"]
            before = _ledger_bytes(sconf)
            res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
            assert res.series_ai == [] and f"bad_sel：{note}" in res.skipped
            assert _ledger_bytes(sconf) == before
    # JSON の文字列で書いたオブジェクトは読む（台帳の行から作る todo の形）
    as_text = {**API_SERIES, "selector": json.dumps(API_SERIES["selector"])}
    assert with_series_data(_sdrafts(as_text), sconf)["series"][0]["selector_state"] == "same"
    out = todo_drafts(_sdrafts(API_SERIES), {"series": ["work_rate"]}, sconf)
    assert out["series"][0]["selector_state"] == "same"


# --- 最後の見直しの直し：単位・公の名前（R25・R33） --------------------------------------


def test_api_card_shows_the_e_stat_unit_next_to_the_ledger_unit(sconf):
    meta = {**API_META, "chosen": [{"class": "表章項目", "item": "人数", "code": "001",
                                    "unit": "千人"}]}  # fmt: skip
    (sconf.parent / "docs" / "estat" / "work_rate.json").write_text(
        json.dumps(meta, ensure_ascii=False), "utf-8"
    )
    _write_ledger(sconf, [_prow(period="2021", value="12", src_unit="千人")])
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    pairs = [p[0] for p in it["source"]]
    src = dict(it["source"])
    assert src["台帳の単位"] == "％"
    chosen_units = src["e-Stat の単位（選んだ項目）"]
    assert "千人" in chosen_units and "表章項目" in chosen_units
    assert src["e-Stat の単位（数）"] == "千人"
    assert pairs.index("台帳の単位") + 1 == pairs.index("e-Stat の単位（選んだ項目）")
    # 数がまだ無い系列は、選んだ項目の単位だけ
    _write_ledger(sconf, [])
    src = dict(page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["source"])
    assert "e-Stat の単位（数）" not in src and "千人" in src["e-Stat の単位（選んだ項目）"]
    # 表が単位を出さないときは「なし」と出す
    (sconf.parent / "docs" / "estat" / "work_rate.json").write_text(
        json.dumps(API_META, ensure_ascii=False), "utf-8"
    )
    src = dict(page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["source"])
    assert src["e-Stat の単位（選んだ項目）"] == "なし"


def test_file_card_shows_the_unit_cell_next_to_the_ledger_unit(sconf):
    _file_ledger(sconf, AI_CHECKER)
    _write_ledger(sconf, [_prow("file_rate", "2019", "5", src_unit="（％）")])
    src = page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]["source"]
    names = [p[0] for p in src]
    assert dict(src)["台帳の単位"] == "％" and dict(src)["単位のセル"] == "（％）"
    assert names.index("台帳の単位") + 1 == names.index("単位のセル")
    _write_ledger(sconf, [_prow("file_rate", "2019", "5", src_unit="")])
    src = dict(page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]["source"])
    assert src["単位のセル"] == "（なし）"


def test_merge_refuses_an_api_unit_that_differs_from_the_fetched_unit(sconf):
    _write_ledger(sconf, [_prow(period="2021", value="12", src_unit="千人")])
    before = _ledger_bytes(sconf)
    with pytest.raises(SourcesError, match="e-Stat の単位 '千人' と unit '％' が違う"):
        merge_checks(_sdrafts(API_SERIES), {}, sconf, accept_rest=True)
    key = _skey(sconf)
    with pytest.raises(SourcesError, match="e-Stat の単位"):
        merge_checks(_sdrafts(API_SERIES), {key: {"v": "ok", "at": _at()}}, sconf)
    assert _ledger_bytes(sconf) == before


def test_title_with_a_full_width_space_merges(sconf):
    meta = {**API_META, "title": "就業状態別　人口"}
    (sconf.parent / "docs" / "estat" / "new_rate.json").write_text(
        json.dumps(meta, ensure_ascii=False), "utf-8"
    )
    item = {**API_SERIES, "series_id": "new_rate", "table_title": "就業状態別　人口"}
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == ["new_rate"]
    from koten.db import connect, load_series

    conn = connect(sconf.parent / "ssd")
    assert load_series(conn, sconf, sconf.parent / "docs" / "estat")[0] == 2
    # 空白を抜いた題は違う題
    bad = {**item, "series_id": "bad_rate", "table_title": "就業状態別人口"}
    (sconf.parent / "docs" / "estat" / "bad_rate.json").write_text(
        json.dumps(meta, ensure_ascii=False), "utf-8"
    )
    with pytest.raises(SourcesError, match="と違う"):
        merge_checks(_sdrafts(bad), {}, sconf, accept_rest=True)


# --- 最後の見直しの直し：ID の空白・重なる部分・growth・保留・書き方（R26〜R28・L9・L10） ---------


def _owner_held_ledger(config_dir):
    """work_rate がオーナーの行で保留。確かめの sha は今の数と表の情報のもの。"""
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(config_dir)), API_META)
    row = _srow(API_SERIES, label="人が直した文", checked_by=HUMAN_CHECKER,
                checked_at="2026-11-01", checked_sha=sha, status="保留")  # fmt: skip
    _write_ledger(config_dir, read_point_rows(config_dir), [row])
    return row


@pytest.mark.parametrize("sid", ["work_rate ", "work_rate　", " work_rate"])
def test_padded_draft_id_never_overwrites_an_owner_row(sconf, sid):
    _owner_held_ledger(sconf)
    before = _ledger_bytes(sconf)
    res = merge_checks(_sdrafts({**API_SERIES, "series_id": sid}), {}, sconf, accept_rest=True)
    assert res.series_added == [] and res.series_ai == []
    assert _ledger_bytes(sconf) == before


def test_padded_kind_and_id_tap_takes_effect_for_the_stripped_id(sconf, tmp_path):
    from koten.db import connect, load_series

    item = {**API_SERIES, "series_id": " work_rate", "source_kind": "estat_api "}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["id"] == "work_rate" and dict(it["source"])["統計名"] == "労働力調査"
    res = merge_checks(_sdrafts(item), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["work_rate"] and res.unknown == []
    row = _series_file(sconf)[0]
    assert (row["series_id"], row["source_kind"], row["checked_by"]) == (
        "work_rate", "estat_api", HUMAN_CHECKER,
    )  # fmt: skip
    conn = connect(tmp_path / "ssd")
    load_series(conn, sconf, sconf.parent / "docs" / "estat")
    assert conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0] == 1


def test_file_series_round_trip_gives_owner_ok(sconf, tmp_path):
    from koten.db import connect, load_series

    _file_ledger(sconf, AI_CHECKER)
    item = {**FILE_SERIES, "series_id": "file_rate ", "period_kind": " 年"}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["has_numbers"]
    res = merge_checks(_sdrafts(item), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["file_rate"]
    conn = connect(tmp_path / "ssd")
    load_series(conn, sconf, sconf.parent / "docs" / "estat")
    got = dict(conn.execute("SELECT series_id, owner_ok FROM stat_series").fetchall())
    assert got["file_rate"] == 1


def test_padded_stat_id_never_overwrites_an_owner_stat(config_dir):
    owner = {**STAT, "stat_id": "keep_me", "replaces": ""}
    merge_checks(
        {**_drafts(), "stats": [owner]}, {stat_key(owner): {"v": "ok", "at": _at()}}, config_dir
    )
    assert _stats(config_dir)["keep_me"]["checked_by"] == HUMAN_CHECKER
    before = (config_dir / "stats.csv").read_bytes()
    padded = {**owner, "stat_id": "keep_me ", "label": "AI の文"}
    res = merge_checks({**_drafts(), "stats": [padded]}, {}, config_dir, accept_rest=True)
    assert res.stats_ai == [] and (config_dir / "stats.csv").read_bytes() == before


def test_page_and_merge_keys_agree_for_padded_stat_ids(config_dir):
    padded = {**STAT, "stat_id": " anzen_r6_amount "}
    (it,) = [x for x in page_items({**_drafts(), "stats": [padded]}) if x["kind"] == "stat"]
    res = merge_checks(
        {**_drafts(), "stats": [padded]}, {it["k"]: {"v": "ok", "at": _at()}}, config_dir
    )
    assert res.stats_added == ["anzen_r6_amount"] and res.unknown == []


def test_new_file_series_with_a_copied_part_is_refused(sconf):
    dup = {**EXP0, "periods": ["2021"]}
    item = {**_exp_item([EXP0, dup]), "series_id": "copy_rate"}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["selector_state"] == "new"
    assert it["selector_note"].startswith(
        "足した部分が前の部分と重なる（2 番目の部分は 1 番目と同じセルを読む"
    )
    before = _ledger_bytes(sconf)
    for checks, rest in (({}, True), ({it["k"]: {"v": "ok", "at": _at()}}, True)):
        res = merge_checks(_sdrafts(item), checks, sconf, accept_rest=rest)
        assert res.series_ai == [] and res.series_added == []
        assert any(x.startswith("copy_rate：足した部分が前の部分と重なる") for x in res.skipped)
        assert _ledger_bytes(sconf) == before
    # 年ごとに別のファイルなら入る
    ok = {**_exp_item([EXP0, {**EXP1, "periods": ["2021"]}]), "series_id": "year_rate"}
    assert merge_checks(_sdrafts(ok), {}, sconf, accept_rest=True).series_ai == ["year_rate"]


def test_same_draft_with_an_overlapping_unfetched_part_is_refused(sconf):
    bad = {**EXP1, "periods": ["2020", "2021"]}
    _exp_ledger(sconf, [EXP0, bad], [(0, "2019"), (0, "2020")])
    item = _exp_item([EXP0, bad])
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["selector_state"] == "same" and "重なる" in it["selector_note"]
    before = _ledger_bytes(sconf)
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and _ledger_bytes(sconf) == before
    assert any("重なる" in x for x in res.skipped)


def test_growth_keeps_the_ledger_label_and_names_and_says_so(sconf):
    _growth_ledger(sconf, HUMAN_CHECKER)
    rows = _series_file(sconf)
    for r in rows:
        if r["series_id"] == "file_rate":
            r.update(
                label="オーナーが直した文", status="保留", note="人のメモ", url="https://a.jp/"
            )
    _write_ledger(sconf, read_point_rows(sconf), rows)
    item = _grown(label="ファイルの系列の割合", survey="別の調査", url="https://b.jp/",
                  latest_known="2023", note="")  # fmt: skip
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"] and res.series_downgraded == ["file_rate"]
    assert res.series_label_kept == ["file_rate"]
    row = _file_row(sconf)
    assert row["label"] == "オーナーが直した文" and row["survey"] == FILE_SERIES["survey"]
    assert row["url"] == "https://a.jp/" and row["status"] == "保留"
    # 下書きの note が空なら、台帳の note のまま（N2）
    assert row["latest_known"] == "2023" and row["note"] == "人のメモ"
    assert len(json.loads(row["selector"])["parts"]) == 2
    assert row["checked_by"] == AI_CHECKER and row["checked_sha"] == "" and row["trend"] == ""


def test_growth_with_a_padded_id_downgrades_and_keeps_hold(sconf):
    _growth_ledger(sconf, HUMAN_CHECKER)
    rows = _series_file(sconf)
    for r in rows:
        if r["series_id"] == "file_rate":
            r["status"] = "保留"
    _write_ledger(sconf, read_point_rows(sconf), rows)
    res = merge_checks(_sdrafts(_grown(series_id="file_rate ")), {}, sconf, accept_rest=True)
    assert res.series_downgraded == ["file_rate"] and res.series_ai == ["file_rate"]
    assert _file_row(sconf)["status"] == "保留"


def test_cli_says_the_label_stays(sconf, tmp_path):
    _growth_ledger(sconf, HUMAN_CHECKER)
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(_grown(label="別の言い方")), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest",
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "file_rate：ラベルは台帳のまま（オーナーが直した言い方を残す）" in res.output


def test_held_series_card_says_so_and_an_ok_keeps_the_hold(sconf):
    rows = [_srow(API_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01", status="保留")]
    _write_ledger(sconf, read_point_rows(sconf), rows)
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    assert it["held"] is True
    html = build_page(with_series_data(_sdrafts(API_SERIES), sconf))
    assert "保留中" in html.split("function cardSeries")[1].split("\nfunction ")[0]
    res = merge_checks(_sdrafts(API_SERIES), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["work_rate"]
    row = _series_file(sconf)[0]
    assert row["checked_by"] == HUMAN_CHECKER and row["status"] == "保留"
    plain = page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]
    assert plain["held"] is False


def test_ng_on_a_ledger_series_puts_it_on_hold_with_the_owner_note(sconf):
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01",
                  checked_sha=sha, note="前のメモ")  # fmt: skip
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    res = merge_checks(
        _sdrafts(API_SERIES), {it["k"]: {"v": "ng", "at": _at(), "note": "分類が違う"}}, sconf
    )
    assert res.rejected == ["work_rate"] and res.series_held == ["work_rate"]
    assert res.series_added == [] and res.series_ai == []
    row = _series_file(sconf)[0]
    assert row["status"] == "保留" and row["note"].startswith("前のメモ")
    assert "分類が違う" in row["note"]
    # オーナーが確かめた行の「違う」は、その確かめを外す（AI の行にし、sha と増え方を消す。I2）
    checked = (row["checked_by"], row["checked_at"], row["checked_sha"])
    assert checked == (AI_CHECKER, "2026-11-21", "")
    assert (row["trend"], row["trend_from"], row["trend_to"], row["trend_note"]) == ("",) * 4
    changed = ("status", "note", "checked_by", "checked_at", "checked_sha", "trend", "trend_from",
               "trend_to", "trend_note")  # fmt: skip
    assert {k: v for k, v in row.items() if k not in changed} == {
        k: v for k, v in owner.items() if k not in changed
    }
    # 台帳に無い系列の「違う」は、何も書かない
    before = _ledger_bytes(sconf)
    new = {**FILE_SERIES, "series_id": "brand_new"}
    it = page_items(with_series_data(_sdrafts(new), sconf))[0]
    res = merge_checks(_sdrafts(new), {it["k"]: {"v": "ng", "at": _at()}}, sconf)
    assert res.rejected == ["brand_new"] and res.series_held == []
    assert _ledger_bytes(sconf) == before


def test_ledgers_are_written_through_temp_files(sconf, monkeypatch):
    (sconf / f"{SERIES_FILE}.tmp").mkdir()  # 系列の一時ファイルが書けない
    before = _ledger_bytes(sconf)
    drafts = {**_drafts(), "series": [{**FILE_SERIES, "series_id": "brand_new"}]}
    checks = {stat_key(STAT): {"v": "ok", "at": _at()}}
    with pytest.raises(OSError):
        merge_checks(drafts, checks, sconf, accept_rest=True)
    assert _ledger_bytes(sconf) == before and not (sconf / "findings.csv").exists()
    assert sorted(p.name for p in sconf.glob("*.tmp")) == [f"{SERIES_FILE}.tmp"]


# --- ファイルの抜き出しに、見出しと年のセルも入れる（R36） ----------------------------------------


def _layout_grid():
    grid = [["" for _ in range(20)] for _ in range(30)]
    grid[2][0] = "（％）"
    for i, y in enumerate(range(2019, 2034)):
        grid[4][3 + i] = f"{y}年"
    for r, name in ((11, "30〜34歳"), (12, "35〜39歳")):
        grid[r][0] = name
        for i in range(15):
            grid[r][3 + i] = f"{r}.{i}"
    return grid


def test_excerpt_puts_years_unit_and_row_label_next_to_the_numbers():
    from koten.sources.check import excerpt_from_grid

    spec = {"values": "D12:H12", "periods_cells": "D5:H5", "label_cells": ["A12"],
            "unit_cell": "A3"}  # fmt: skip
    x = excerpt_from_grid(spec, _layout_grid())
    red = {r for r, _ in x["hl"]}
    assert len(red) == 1 and x["rows"][red.pop()][0] == "30〜34歳"
    texts = [" ".join(r) for r in x["rows"]]
    assert any("2019年" in t and "2023年" in t for t in texts) and any("（％）" in t for t in texts)
    years_row = next(i for i, t in enumerate(texts) if "2019年" in t)
    unit_row = next(i for i, t in enumerate(texts) if "（％）" in t)
    assert years_row in x["label_rows"] and unit_row in x["label_rows"]


def test_excerpt_shows_a_values_row_that_is_one_off_from_its_label():
    from koten.sources.check import excerpt_from_grid

    spec = {"values": "D13:H13", "periods_cells": "D5:H5", "label_cells": ["A12"]}
    x = excerpt_from_grid(spec, _layout_grid())
    (red,) = {r for r, _ in x["hl"]}
    (lab_row,) = {r for r, c in x["lab"] if x["rows"][r][c] == "30〜34歳"}
    assert lab_row != red and x["rows"][red][0] == "35〜39歳"  # 数の行の見出しが違うのが見える


def test_wide_excerpt_splits_into_small_tables():
    from koten.sources.check import excerpt_from_grid

    spec = {"values": "D12:R12", "periods_cells": "D5:R5", "label_cells": ["A12", "D6"],
            "unit_cell": "A3"}  # fmt: skip
    grid = _layout_grid()
    grid[5][3] = "割合"
    x = excerpt_from_grid(spec, grid)
    main, *small = x["tables"]
    assert main["rows"] == x["rows"] and len(main["rows"]) <= 3  # 年の行・（…）・数の行
    (red,) = {r for r, _ in main["hl"]}
    assert main["rows"][red][0] == "30〜34歳" and "…" in main["rows"][red]
    assert len(main["hl"]) == 15 and "2033年" in main["rows"][0]
    caps = [s["caption"] for s in small]
    assert caps == ["見出しのセル D6", "単位のセル A3"]
    assert small[0]["rows"] == [["割合"]] and small[0]["lab"] == [[0, 0]]
    assert small[1]["rows"] == [["（％）"]]


def test_page_draws_every_excerpt_table():
    html = build_page({"made": "", "stats": [], "findings": [], "leads": [], "series": []})
    body = html.split("function cardSeries")[1].split("\nfunction ")[0]
    assert "it.excerpt.tables" in body and "caption" in body
    assert "td.lab" in html


def test_series_hint_asks_what_the_number_is_not_the_numbers():
    html = build_page({"made": "", "stats": [], "findings": [], "leads": [], "series": []})
    hint = next(x for x in html.splitlines() if x.strip().startswith('["series",'))
    assert "何の数か・分類・変わり目・読む文" in hint and "年ごとの数・分類" not in hint
    assert "Mac で uv run koten stats fetch のあとに作り直す" in html


# --- 取ったあとの下書きは台帳の名前と単位（N1）・growth の note（N2）・下書きの appId（S3） ---


FETCHED_TITLE = "就業状態別の人口（新）"


def _fetched_ledger(config_dir):
    """stats fetch が e-Stat の単位（千人）と新しい題を台帳と表の情報に写したあとの形。"""
    meta = {**API_META, "title": FETCHED_TITLE}
    (config_dir.parent / "docs" / "estat" / "work_rate.json").write_text(
        json.dumps(meta, ensure_ascii=False), "utf-8"
    )
    row = _srow(API_SERIES, unit="千人", table_title=FETCHED_TITLE, checked_by=AI_CHECKER,
                checked_at="2026-11-01")  # fmt: skip
    years = (("2019", "10"), ("2020", "11"), ("2021", "12"))
    pts = [_prow(period=y, value=n, src_unit="千人") for y, n in years]
    _write_ledger(config_dir, pts, [row])
    return meta


# 取る前の下書き：単位も題も e-Stat が今出すものと違う
STALE = {**API_SERIES, "unit": "人"}


def test_card_shows_the_names_and_unit_the_fetch_copied(sconf):
    _fetched_ledger(sconf)
    it = page_items(with_series_data(_sdrafts(STALE), sconf))[0]
    assert (it["unit"], it["table_title"]) == ("千人", FETCHED_TITLE)
    assert (it["survey"], it["publisher"]) == ("労働力調査", "総務省統計局")
    assert dict(it["source"])["台帳の単位"] == "千人"
    assert it["line"] == "就業している人の割合は12千人（労働力調査、2021年）"
    # 台帳に無い系列は下書きのまま
    (sconf.parent / "docs" / "estat" / "new_rate.json").write_text(
        json.dumps({**API_META, "title": FETCHED_TITLE}, ensure_ascii=False), "utf-8"
    )
    new = page_items(with_series_data(_sdrafts({**STALE, "series_id": "new_rate"}), sconf))[0]
    assert (new["unit"], new["table_title"]) == ("人", API_SERIES["table_title"])
    # 台帳にあっても、数がまだ無い系列は下書きのまま
    _write_ledger(sconf, [])
    early = page_items(with_series_data(_sdrafts(STALE), sconf))[0]
    assert (early["unit"], early["table_title"]) == ("人", API_SERIES["table_title"])
    # ファイルの系列は写さないので、下書きのまま
    _file_ledger(sconf, AI_CHECKER)
    item = {**FILE_SERIES, "unit": "人", "table_title": "表2"}
    got = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert (got["unit"], got["table_title"]) == ("人", "表2")


def test_tap_on_a_card_with_the_copied_names_is_taken_by_merge(sconf, tmp_path):
    from koten.db import connect, load_series

    _fetched_ledger(sconf)
    it = page_items(with_series_data(_sdrafts(STALE), sconf))[0]
    # 鍵は下書きの古い言葉によらない（台帳と同じ言葉の下書きと同じ鍵）
    fresh = {**API_SERIES, "unit": "千人", "table_title": FETCHED_TITLE}
    assert it["k"] == page_items(with_series_data(_sdrafts(fresh), sconf))[0]["k"]
    res = merge_checks(_sdrafts(STALE), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["work_rate"] and res.unknown == [] and res.skipped == []
    (row,) = _series_file(sconf)
    assert (row["unit"], row["table_title"], row["checked_by"]) == (
        "千人", FETCHED_TITLE, HUMAN_CHECKER,
    )  # fmt: skip
    conn = connect(tmp_path / "ssd")
    load_series(conn, sconf, sconf.parent / "docs" / "estat")
    assert conn.execute("SELECT owner_ok, unit FROM stat_series").fetchone()[:] == (1, "千人")
    # 押していない行（--accept-rest）も、台帳の言葉で書く
    _fetched_ledger(sconf)
    res = merge_checks(_sdrafts(STALE), {}, sconf, accept_rest=True)
    assert res.series_ai == ["work_rate"] and _series_file(sconf)[0]["unit"] == "千人"


def test_growth_keeps_the_hold_and_owner_notes_and_adds_the_draft_note(sconf):
    _growth_ledger(sconf, AI_CHECKER)
    it = page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]
    merge_checks(
        _sdrafts(FILE_SERIES), {it["k"]: {"v": "ng", "at": _at(), "note": "分類が違う"}}, sconf
    )
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(
        app, ["stats", "hold", "--series", "file_rate", "--note", "新しい表を待つ",
              "--settings", str(settings)],
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    held = _file_row(sconf)["note"]
    assert "オーナーが「違う」：分類が違う" in held and "保留：新しい表を待つ" in held
    res = merge_checks(_sdrafts(_grown(note="2021 年の部分を足した")), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"]
    row = _file_row(sconf)
    assert row["note"] == f"{held} ／ 2021 年の部分を足した" and row["status"] == "保留"
    # 下書きの note が空・台帳の末尾と同じなら、台帳の note のまま（同じ文を2回足さない）
    for note in ("", "2021 年の部分を足した"):
        _growth_ledger(sconf, AI_CHECKER)
        rows = _series_file(sconf)
        for x in rows:
            if x["series_id"] == "file_rate":
                x["note"] = f"{held} ／ 2021 年の部分を足した"
        _write_ledger(sconf, read_point_rows(sconf), rows)
        merge_checks(_sdrafts(_grown(note=note)), {}, sconf, accept_rest=True)
        assert _file_row(sconf)["note"] == f"{held} ／ 2021 年の部分を足した", note


LEAK = "f" * 40
API_URL = f"https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData?appId={LEAK}&statsDataId=1"


@pytest.mark.parametrize(
    ("col", "value"),
    [("evidence", f"表は {API_URL}"), ("check_note", API_URL), ("where", API_URL),
     ("note", f"appId={LEAK}"), ("url", API_URL),
     ("selector", {**FILE_SELECTOR, "appId": LEAK})],
    ids=["evidence", "check_note", "where", "note", "url", "selector"],
)  # fmt: skip
def test_draft_series_with_an_app_id_is_refused_by_the_page_and_the_merge(sconf, col, value):
    bad = {**FILE_SERIES, "series_id": "leak_rate", col: value}
    fine = {**FILE_SERIES, "series_id": "fine_rate"}
    with pytest.raises(SourcesError, match=f"leak_rate：{col} に appId が入っている") as e:
        page_items(with_series_data(_sdrafts(fine, bad), sconf))
    # URL や文の欄なら dbview の案内、selector などは「下書きを直す」だけ（M4）
    assert LEAK not in str(e.value) and str(e.value).endswith("下書きを直す")
    assert ("dbview?sid=" in str(e.value)) == (col != "selector")
    res = merge_checks(_sdrafts(bad, fine), {}, sconf, accept_rest=True)
    assert res.series_ai == ["fine_rate"]  # ほかの系列は入る
    (note,) = [x for x in res.skipped if x.startswith("leak_rate：")]
    assert f"{col} に appId が入っている" in note and LEAK not in note
    assert "leak_rate" not in {r["series_id"] for r in _series_file(sconf)}
    assert LEAK not in (sconf / SERIES_FILE).read_text("utf-8")
    if col == "selector":  # 台帳の系列の selector を変えると、選び方が違うので別の理由で入らない
        return
    # 数のある台帳の系列に押した「合っている」も入れない（appId が無ければ入る結果）
    tapped = {**API_SERIES, col: value}
    key = series_key(with_series_data(_sdrafts(tapped), sconf)["series"][0])
    before = _ledger_bytes(sconf)
    res = merge_checks(_sdrafts(tapped), {key: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == [] and _ledger_bytes(sconf) == before
    assert any(x.startswith(f"work_rate：{col} に appId が入っている") for x in res.skipped)
    # appId の無い下書きなら、同じように押した結果は入る
    clean = {**API_SERIES, col: "https://www.e-stat.go.jp/dbview?sid=0003000001"}
    key = series_key(with_series_data(_sdrafts(clean), sconf)["series"][0])
    res = merge_checks(_sdrafts(clean), {key: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["work_rate"]


def test_cli_page_refuses_and_merge_skips_a_draft_with_an_app_id(sconf, tmp_path):
    drafts = tmp_path / "d.json"
    bad = {**FILE_SERIES, "series_id": "leak_rate", "evidence": API_URL}
    drafts.write_text(json.dumps(_sdrafts(bad), ensure_ascii=False), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    out = tmp_path / "page.html"
    res = CliRunner().invoke(app, ["sources", "page", "--drafts", str(drafts), "--out", str(out),
                                   "--settings", str(settings)])  # fmt: skip
    assert res.exit_code == 2 and "leak_rate：evidence に appId が入っている" in res.output
    assert LEAK not in res.output and not out.exists()
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest",
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "入れなかった：leak_rate：evidence に appId が入っている" in res.output
    assert LEAK not in res.output


def test_plain_accept_rest_merge_keeps_the_owner_and_hold_notes(sconf):
    # 下書きから入った AI の行（note は下書きの note）
    _growth_ledger(sconf, AI_CHECKER)
    draft = {**FILE_SERIES, "note": "表1 の計を読む"}
    merge_checks(_sdrafts(draft), {}, sconf, accept_rest=True)
    assert _file_row(sconf)["note"] == "表1 の計を読む"
    # オーナーが「違う」→ stats hold --note
    it = page_items(with_series_data(_sdrafts(draft), sconf))[0]
    assert it["selector_state"] == "same"
    merge_checks(_sdrafts(draft), {it["k"]: {"v": "ng", "at": _at(), "note": "分類が違う"}}, sconf)
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(
        app, ["stats", "hold", "--series", "file_rate", "--note", "新しい表を待つ",
              "--settings", str(settings)],
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    held = _file_row(sconf)["note"]
    assert "オーナーが「違う」：分類が違う" in held and "保留：新しい表を待つ" in held
    # 同じ下書きを、ふつうの --accept-rest で何度取り込み直しても、台帳の note は消えない
    for _ in range(2):
        res = merge_checks(_sdrafts(draft), {}, sconf, accept_rest=True)
        assert res.series_ai == ["file_rate"]
        row = _file_row(sconf)
        assert row["note"] == held and row["status"] == "保留"
        assert row["note"].count("表1 の計を読む") == 1
    # 下書きの note を直したら、うしろに1回だけ足す
    edited = {**draft, "note": "表1 の計（2020 年は無い）"}
    for _ in range(2):
        merge_checks(_sdrafts(edited), {}, sconf, accept_rest=True)
        assert _file_row(sconf)["note"] == f"{held} ／ 表1 の計（2020 年は無い）"
    # オーナーが押した行も、note は足すだけ（メモが無ければそのまま・あればうしろに。M1）
    kept = _file_row(sconf)["note"]
    it = page_items(with_series_data(_sdrafts(edited), sconf))[0]
    merge_checks(_sdrafts(edited), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    row = _file_row(sconf)
    assert (row["checked_by"], row["note"], row["status"]) == (HUMAN_CHECKER, kept, "保留")
    merge_checks(_sdrafts(edited), {it["k"]: {"v": "ok", "at": _at(), "note": "見た"}}, sconf)
    assert _file_row(sconf)["note"] == f"{kept} ／ 見た"


def _db_init(config_dir):
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    path = config_dir / "db.toml"
    path.write_text(f'[paths]\nssd_root = "{config_dir.parent / "ssd"}"\n', "utf-8")
    return CliRunner().invoke(app, ["db", "init", "--settings", str(path)])


def test_unit_stays_from_the_draft_when_e_stat_gives_none(sconf):
    # sconf の API の系列の数には e-Stat の単位が無い（src_unit が空）。名前は台帳から取る
    draft = {**API_SERIES, "unit": "人", "table_title": "古い題"}
    it = page_items(with_series_data(_sdrafts(draft), sconf))[0]
    assert (it["unit"], it["table_title"]) == ("人", API_META["title"])
    assert dict(it["source"])["台帳の単位"] == "人"
    res = merge_checks(_sdrafts(draft), {}, sconf, accept_rest=True)
    assert res.series_ai == ["work_rate"]
    (row,) = _series_file(sconf)
    assert (row["unit"], row["table_title"]) == ("人", API_META["title"])
    r = _db_init(sconf)
    assert r.exit_code == 0, r.output


def test_series_id_with_an_app_id_is_refused_without_showing_it(sconf, tmp_path):
    bad = {**API_SERIES, "series_id": f"x_appId={LEAK}"}
    full = with_series_data(_sdrafts(bad), sconf)  # 表の情報の名前の文で値を出さない（M2）
    with pytest.raises(SourcesError, match="（series_id）：series_id に appId が入っている") as e:
        page_items(full)
    assert LEAK not in str(e.value)
    res = merge_checks(_sdrafts(bad), {}, sconf, accept_rest=True)
    assert res.series_ai == [] and _only_ai_row(sconf)
    assert any(x.startswith("（series_id）：series_id に appId") for x in res.skipped)
    assert all(LEAK not in x for x in res.skipped)
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(bad), ensure_ascii=False), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    for args in (
        ["sources", "page", "--drafts", str(drafts), "--out", str(tmp_path / "p.html")],
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest"],
    ):
        r = CliRunner().invoke(app, [*args, "--settings", str(settings)])
        assert "series_id に appId が入っている" in r.output and LEAK not in r.output, args


def test_page_lists_every_series_with_an_app_id(sconf):
    a = {**FILE_SERIES, "series_id": "leak_a", "evidence": API_URL}
    b = {**FILE_SERIES, "series_id": "leak_b", "selector": {**FILE_SELECTOR, "appId": LEAK}}
    with pytest.raises(SourcesError) as e:
        page_items(with_series_data(_sdrafts(a, FILE_SERIES, b), sconf))
    msg = str(e.value)
    assert "leak_a：evidence に appId が入っている" in msg and "leak_b：selector に appId" in msg
    assert LEAK not in msg


def test_notes_use_one_separator_and_old_notes_still_dedupe(sconf):
    from datetime import date

    _growth_ledger(sconf, AI_CHECKER)
    rows = _series_file(sconf)
    for x in rows:
        if x["series_id"] == "file_rate":
            x["note"] = "前のメモ"
    _write_ledger(sconf, read_point_rows(sconf), rows)
    it = page_items(with_series_data(_sdrafts(FILE_SERIES), sconf))[0]
    merge_checks(
        _sdrafts(FILE_SERIES), {it["k"]: {"v": "ng", "at": _at(), "note": "分類が違う"}}, sconf
    )
    assert _file_row(sconf)["note"] == "前のメモ ／ 2026-11-21 オーナーが「違う」：分類が違う"
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(
        app, ["stats", "hold", "--series", "file_rate", "--note", "表を待つ",
              "--settings", str(settings)],
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    assert _file_row(sconf)["note"] == (
        f"前のメモ ／ 2026-11-21 オーナーが「違う」：分類が違う ／ {date.today()} 保留：表を待つ"
    )
    # 前の「／」だけの形で書いた note でも、同じ文は足さない
    old_form = "表1 の計を読む／2026-11-21 オーナーが「違う」：分類が違う"
    rows = _series_file(sconf)
    for x in rows:
        if x["series_id"] == "file_rate":
            x["note"] = old_form
    _write_ledger(sconf, read_point_rows(sconf), rows)
    merge_checks(_sdrafts({**FILE_SERIES, "note": "表1 の計を読む"}), {}, sconf, accept_rest=True)
    assert _file_row(sconf)["note"] == old_form


# --- 見出しの言い方だけが違う年の境（joins。R44） ----------------------------------------------

JOINS = [{"before": "2021", "from": "計", "to": "総数", "note": "両方の年の調査票で問いが同じ"}]
JOINED = {**API_SERIES, "joins": JOINS}


def _joined_ledger(config_dir, points=None, **kw):
    """2021 年から見出しが「計」→「総数」に変わる。台帳の行は AI の行（joins つき）。"""
    if points is None:
        points = [_prow(period="2019", value="10"), _prow(period="2020", value="11"),
                  _prow(period="2021", value="12", src_label="総数")]  # fmt: skip
    _write_ledger(
        config_dir, points, [_srow(JOINED, checked_by=AI_CHECKER, checked_at="2026-11-01", **kw)]
    )


def _owner_ok_in_the_ssd(config_dir):
    from koten.db import connect, load_series

    conn = connect(config_dir.parent / "ssd")
    load_series(conn, config_dir, config_dir.parent / "docs" / "estat")
    return conn.execute("SELECT owner_ok FROM stat_series").fetchone()[0]


def test_series_card_lists_the_joins_and_marks_the_joined_year(sconf):
    _joined_ledger(sconf)
    other = {"before": "2020", "from": "計", "to": "別の言い方", "note": "n"}
    it = page_items(with_series_data(_sdrafts({**JOINED, "joins": [*JOINS, other]}), sconf))[0]
    assert it["joins"] == [
        {**JOINS[0], "used": True, "why": ""},
        {**other, "used": False, "why": "見出しが変わっていない"},
    ]
    assert [(p["period"], p["join"], p["brk"]) for p in it["points"]] == [
        ("2019", False, False), ("2020", False, False), ("2021", True, False),
    ]  # fmt: skip
    # つながない下書きでは、2021 は区切り（brk）で、join ではない
    plain = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    assert plain["joins"] == [] and (plain["points"][-1]["join"], plain["points"][-1]["brk"]) == (
        False, True,
    )  # fmt: skip
    # 抜けた年の行は join でも brk でもない
    _joined_ledger(sconf, [_prow(period="2019"), _prow(period="2021", src_label="総数")])
    rows = page_items(with_series_data(_sdrafts(JOINED), sconf))[0]["points"]
    assert [(p["period"], p["gap"], p["join"], p["brk"]) for p in rows] == [
        ("2019", False, False, False), ("2020", True, False, False), ("2021", False, True, False),
    ]  # fmt: skip


def test_card_of_a_series_without_points_says_the_year_has_no_point(sconf):
    item = {**JOINED, "series_id": "new_rate"}
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    assert it["joins"] == [{**JOINS[0], "used": False, "why": "その年の点が無い"}]


def test_owner_ok_with_the_joins_tick_keeps_the_joins_and_their_sha(sconf):
    _joined_ledger(sconf)
    key = _skey(sconf, JOINED)
    tap = {"v": "ok", "at": _at(), "trend": True, "joins": True}
    res = merge_checks(_sdrafts(JOINED), {key: tap}, sconf)
    assert res.series_added == ["work_rate"] and res.series_joins_dropped == []
    assert res.series_trend_dropped == [] and res.series_joins_unused == []
    row = _series_file(sconf)[0]
    assert json.loads(row["joins"]) == JOINS and row["checked_by"] == HUMAN_CHECKER
    # つないだので 2019〜2021 は1つの区切り。増え方も入る
    assert (row["trend"], row["trend_from"], row["trend_to"]) == ("増加", "2019", "2021")
    pts = parse_points(read_point_rows(sconf))
    want = check_sha(series_from_draft(JOINED), pts, API_META)
    assert row["checked_sha"] == want != check_sha(series_from_draft(API_SERIES), pts, API_META)
    assert _owner_ok_in_the_ssd(sconf) == 1


def test_owner_ok_without_the_joins_tick_writes_the_row_without_joins(sconf):
    _joined_ledger(sconf)
    key = _skey(sconf, JOINED)
    res = merge_checks(_sdrafts(JOINED), {key: {"v": "ok", "at": _at(), "trend": True}}, sconf)
    assert res.series_added == ["work_rate"] and res.series_joins_dropped == ["work_rate"]
    assert res.series_joins_unused == []
    row = _series_file(sconf)[0]
    assert row["joins"] == "" and row["checked_by"] == HUMAN_CHECKER
    # つながないと 2021 で区切るので、増え方の印があっても入らない。それを知らせる（m3）
    assert row["trend"] == "" and row["trend_from"] == ""
    assert res.series_trend_dropped == ["work_rate"]
    pts = parse_points(read_point_rows(sconf))
    assert row["checked_sha"] == check_sha(series_from_draft(API_SERIES), pts, API_META)
    assert _owner_ok_in_the_ssd(sconf) == 1


def test_ai_rows_keep_the_draft_joins(sconf):
    res = merge_checks(_sdrafts(JOINED), {}, sconf, accept_rest=True)
    assert res.series_ai == ["work_rate"] and res.series_joins_dropped == []
    row = _series_file(sconf)[0]
    assert json.loads(row["joins"]) == JOINS and row["checked_by"] == AI_CHECKER


def test_growth_takes_the_joins_from_the_draft(sconf):
    joins = [{"before": "2020", "from": "計", "to": "総数", "note": "n"}]
    _growth_ledger(sconf, HUMAN_CHECKER)
    res = merge_checks(_sdrafts(_grown(joins=joins)), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"] and res.series_downgraded == ["file_rate"]
    assert json.loads(_file_row(sconf)["joins"]) == joins


def test_todo_merge_drops_or_keeps_the_ledger_joins_by_the_tick(sconf):
    todo = {"episode_id": "E1", "series": ["work_rate"]}
    for tap, dropped in (({}, ["work_rate"]), ({"joins": True}, [])):
        _joined_ledger(sconf)
        it = page_items(todo_drafts(_sdrafts(), todo, sconf))[0]
        assert it["joins"][0]["used"] is True
        checks = {it["k"]: {"v": "ok", "at": _at(), **tap}}
        res = merge_checks(todo_drafts(_sdrafts(), todo, sconf), checks, sconf)
        assert res.series_added == ["work_rate"] and res.series_joins_dropped == dropped
        row = _series_file(sconf)[0]
        assert (json.loads(row["joins"]) if row["joins"] else []) == ([] if dropped else JOINS)
        assert _owner_ok_in_the_ssd(sconf) == 1


def test_cli_merge_says_the_joins_were_not_taken_in(sconf, tmp_path):
    _joined_ledger(sconf)
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(JOINED), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text(json.dumps({_skey(sconf, JOINED): {"v": "ok", "at": _at()}}), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks),
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "つないだ境の「確かめた」に印が無いので、つながずに入れた：work_rate" in res.output


def test_page_marks_the_joined_year_and_asks_for_the_joins_tick():
    html = build_page({"made": "", "stats": [], "findings": [], "leads": [], "series": []})
    table = html.split("function pointTable")[1].split("\nfunction ")[0]
    assert "▲ここから見出しの言い方が変わる（同じ問いとしてつないだ）" in table
    assert ".ptable tr.join td" in html
    body = html.split("function cardSeries")[1].split("\nfunction ")[0]
    assert "同じ問いとしてつないだ境（見出しの言い方だけが違う年）" in body
    assert "根拠：" in body and "使っていない：" in body
    assert 'tick(it, "joins", "つないだ境の根拠も読んで、同じ問いだと確かめた")' in body
    assert "j.used" in body  # 使ったつなぎがあるときだけ、印を出す
    answer = html.split("function answer")[1].split("\nfunction ")[0]
    assert "doc.joins = !!f.joins" in answer


def test_page_lets_pressed_cards_be_reopened_after_everything_is_pressed():
    # 開き直したページで全部押してあると「全部押しました」から始まり、「戻る」の行き先が無い。
    # その画面に1件ずつ開き直すボタンを並べ、開いた1件から「戻る」で一覧に戻れるようにする
    html = build_page({"made": "", "stats": [], "findings": [], "leads": [], "series": []})
    render = html.split("function render()")[1].split("\nfunction ")[0]
    done = render.split("if (cur < 0)")[1].split("return;")[0]
    assert "reopenList()" in done
    reopen = html.split("function reopenList()")[1].split("\nfunction ")[0]
    assert "押したものを開き直す（押し直せます）" in reopen
    assert "history.push(-1); cur = i; render();" in reopen  # 「戻る」で一覧（cur = -1）に戻る
    assert 'lastIndexOf("のうち、")' in reopen  # 系列は「何の数か」の所を出す


@pytest.mark.parametrize(
    "col,value",
    [
        (
            "joins",
            [{"before": "2021", "from": "計", "to": "総数", "note": f'{{"appId": "{LEAK}"}}'}],
        ),
        ("breaks", [{"before": "2020", "note": f'{{"appId": "{LEAK}"}}'}]),
    ],
)
def test_app_id_as_a_json_key_inside_a_draft_note_is_flagged(col, value):
    """下書きの並びの欄は JSON の文にして見るので、note の中の " は \\" になる（m5）。"""
    from koten.sources.check import app_id_fields, app_id_note

    item = {**FILE_SERIES, "series_id": "leak_rate", col: value}
    assert app_id_fields(item) == [col]
    note = app_id_note(item)
    assert note.startswith(f"leak_rate：{col} に appId が入っている") and LEAK not in note


def test_trend_kept_without_the_joins_is_not_reported_as_dropped(sconf):
    # 増え方の期間（2019〜2020）は見出しの変わる 2021 より前：つながなくても増え方は言える
    item = {**JOINED, "trend_to": "2020"}
    _joined_ledger(sconf)
    tap = {"v": "ok", "at": _at(), "trend": True}
    res = merge_checks(_sdrafts(item), {_skey(sconf, item): tap}, sconf)
    assert res.series_joins_dropped == ["work_rate"] and res.series_trend_dropped == []
    row = _series_file(sconf)[0]
    assert (row["joins"], row["trend"], row["trend_to"]) == ("", "増加", "2020")
    # 増え方に印を付けていなければ、外れた増え方も無い
    _joined_ledger(sconf)
    res = merge_checks(_sdrafts(JOINED), {_skey(sconf, JOINED): {"v": "ok", "at": _at()}}, sconf)
    assert res.series_joins_dropped == ["work_rate"] and res.series_trend_dropped == []


def test_joins_that_the_card_did_not_use_are_listed_apart(sconf):
    # 台帳の見出しは全部「計」：どのつなぎも使われず、カードに印は出なかった（m4）
    flat = [_prow(period="2019", value="10"), _prow(period="2020", value="11"),
            _prow(period="2021", value="12")]  # fmt: skip
    _joined_ledger(sconf, flat)
    it = page_items(with_series_data(_sdrafts(JOINED), sconf))[0]
    assert [j["used"] for j in it["joins"]] == [False]
    res = merge_checks(_sdrafts(JOINED), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_joins_unused == ["work_rate"] and res.series_joins_dropped == []
    assert _series_file(sconf)[0]["joins"] == ""
    # 1つでも使ったつなぎがあれば、印の無い「合っている」は series_joins_dropped
    other = {"before": "2020", "from": "計", "to": "別の言い方", "note": "n"}
    both = {**JOINED, "joins": [*JOINS, other]}
    _joined_ledger(sconf)
    res = merge_checks(_sdrafts(both), {_skey(sconf, both): {"v": "ok", "at": _at()}}, sconf)
    assert res.series_joins_dropped == ["work_rate"] and res.series_joins_unused == []


def _cli_merge(config_dir, tmp_path, item, tap):
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(item), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text(json.dumps({_skey(config_dir, item): {"at": _at(), **tap}}), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    return CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks),
         "--settings", str(settings)],
    )  # fmt: skip


def test_cli_merge_says_the_trend_and_unused_joins_were_not_taken_in(sconf, tmp_path):
    _joined_ledger(sconf)
    res = _cli_merge(sconf, tmp_path, JOINED, {"v": "ok", "trend": True})
    assert res.exit_code == 0, res.output
    assert "つないだ境の「確かめた」に印が無いので、つながずに入れた：work_rate" in res.output
    assert "つないだ境をつながなかったので、増え方も入れなかった：work_rate" in res.output
    assert "使われていないつないだ境" not in res.output
    flat = [_prow(period="2019", value="10"), _prow(period="2020", value="11"),
            _prow(period="2021", value="12")]  # fmt: skip
    _joined_ledger(sconf, flat)
    res = _cli_merge(sconf, tmp_path, JOINED, {"v": "ok"})
    assert res.exit_code == 0, res.output
    assert "使われていないつないだ境は入れなかった：work_rate" in res.output
    assert "印が無いので" not in res.output and "増え方も入れなかった" not in res.output


# --- 2回目の全体の見直し：5年ごとの調査（m14）・選び方の文字（I1b）・「違う」と確かめ（I2）・
# オーナーの行の下書き（m4） ----------------------------------------------------------------


def test_a_five_yearly_series_card_draws_no_missing_rows(sconf):
    years = [str(y) for y in range(1981, 2022, 5)]
    _write_ledger(sconf, [_prow(period=y, value="1") for y in years])
    rows = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["points"]
    assert [p["period"] for p in rows] == years and not any(p["gap"] for p in rows)
    # 1回抜けると、抜けた回の行だけが出る（2001 年の回だけ。あいだの年は出ない。R2-20）
    _write_ledger(sconf, [_prow(period=y, value="1") for y in years if y != "2001"])
    rows = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]["points"]
    gaps = [p["period"] for p in rows if p["gap"]]
    assert gaps == ["2001"] and len(rows) == 9


FIRST_PART = {"statInfId": "000028694620", "fileKind": "0", "sheet": "第３表－４", "values": "E5",
              "periods": ["2015"], "label_cells": ["B5"]}  # fmt: skip
SPACED_PART = {"statInfId": "000031547509", "fileKind": "0", "sheet": " 第7表-4", "values": "E9",
               "periods": ["2016"], "label_cells": ["B9"]}  # fmt: skip
LOST_SPACE = {**SPACED_PART, "sheet": "第7表-4"}  # 下書きが前の空白を落とした
NEXT_PART = {"statInfId": "000031632510", "fileKind": "0", "sheet": "労_第01-04", "values": "K11",
             "periods": ["2017"], "label_cells": ["B11"]}  # fmt: skip


def _spaced_ledger(config_dir, by=AI_CHECKER):
    """file_rate の 2 番目の部分のシートは ' 第7表-4'（前に空白。実データの anzen と同じ）。
    どちらの部分も数を取った。オーナーの行なら、確かめの sha は今の数のもの。"""
    pts = [_prow("file_rate", "2015", "5", part="0"), _prow("file_rate", "2016", "6", part="1")]
    row = _srow(_exp_item([FIRST_PART, SPACED_PART]), checked_by=by, checked_at="2026-11-01")
    if by == HUMAN_CHECKER:
        row["checked_sha"] = check_sha(series_from_draft(row), parse_points(pts), None)
    _write_ledger(config_dir, [_prow(), *pts], [_srow(API_SERIES), row])
    return row


def _ssd_row(config_dir, sid):
    from koten.db import connect, load_series

    conn = connect(config_dir.parent / "ssd")
    load_series(conn, config_dir, config_dir.parent / "docs" / "estat")
    got = conn.execute(
        "SELECT owner_ok, trend_ok, check_sha FROM stat_series WHERE series_id = ?", (sid,)
    ).fetchone()
    return tuple(got)


def test_growth_keeps_the_ledger_text_of_the_parts_already_in_the_ledger(sconf):
    before = _spaced_ledger(sconf)
    item = _exp_item([FIRST_PART, LOST_SPACE, NEXT_PART])
    assert with_series_data(_sdrafts(item), sconf)["series"][0]["selector_state"] == "growth"
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"], res.skipped
    parts = json.loads(_file_row(sconf)["selector"])["parts"]
    assert parts == [FIRST_PART, SPACED_PART, NEXT_PART]  # ' 第7表-4' のまま、3 番目を足す
    assert _file_row(sconf)["selector"].startswith(before["selector"][:-2])


def test_growth_still_takes_the_fixes_r22_and_r23_allow(sconf):
    # 数を取った部分の label_cells・updated（R22）と、数を取っていない部分の直し（R23）は下書きから
    pts = [_prow("file_rate", "2015", "5", part="0")]
    _write_ledger(sconf, [_prow(), *pts],
                  [_srow(API_SERIES), _srow(_exp_item([FIRST_PART, SPACED_PART]))])  # fmt: skip
    fixed0 = {**FIRST_PART, "statInfId": " 000028694620", "label_cells": ["A5"], "updated": "x"}
    fixed1 = {**SPACED_PART, "values": "E10"}
    item = _exp_item([fixed0, fixed1, NEXT_PART])
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"], res.skipped
    parts = json.loads(_file_row(sconf)["selector"])["parts"]
    # 1 番目：読むセル（statInfId など）は台帳の文字、label_cells・updated は下書き
    assert parts[0] == {**FIRST_PART, "label_cells": ["A5"], "updated": "x"}
    assert parts[1:] == [fixed1, NEXT_PART]


def test_same_ai_rewrite_keeps_the_ledger_selector_text(sconf):
    before = _spaced_ledger(sconf)
    item = {**_exp_item([FIRST_PART, LOST_SPACE]), "note": "直した note"}
    assert with_series_data(_sdrafts(item), sconf)["series"][0]["selector_state"] == "same"
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert res.series_ai == ["file_rate"]
    row = _file_row(sconf)
    assert row["selector"] == before["selector"] and "直した note" in row["note"]


def test_owner_row_keeps_its_selector_text_and_owner_ok(sconf):
    before = _spaced_ledger(sconf, HUMAN_CHECKER)
    assert _ssd_row(sconf, "file_rate")[0] == 1
    item = _exp_item([FIRST_PART, LOST_SPACE])
    # 下書き全部の取り込み直し（--accept-rest）：オーナーの行は書き換えない
    res = merge_checks(_sdrafts(item), {}, sconf, accept_rest=True)
    assert _file_row(sconf) == before and res.series_owner_kept == ["file_rate"]
    # 空白の違う下書きのカードで押し直しても、選び方の文字も確かめの sha も変わらない
    it = page_items(with_series_data(_sdrafts(item), sconf))[0]
    res = merge_checks(_sdrafts(item), {it["k"]: {"v": "ok", "at": _at()}}, sconf)
    assert res.series_added == ["file_rate"]
    row = _file_row(sconf)
    assert row["selector"] == before["selector"]
    assert row["checked_sha"] == before["checked_sha"] and row["checked_by"] == HUMAN_CHECKER
    assert _ssd_row(sconf, "file_rate")[0] == 1


def _hold_cli(config_dir, *args):
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    return CliRunner().invoke(app, ["stats", "hold", *args, "--settings", str(settings)])


def test_ng_on_an_owner_row_withdraws_the_owner_check_even_after_a_release(sconf):
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    assert _ssd_row(sconf, "work_rate")[:2] == (1, 1)  # 確かめ・増え方とも、オーナーの確かめのまま
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    merge_checks(_sdrafts(API_SERIES), {it["k"]: {"v": "ng", "at": _at()}}, sconf)
    assert _ssd_row(sconf, "work_rate")[:2] == (0, 0)
    # 保留を外しても AI の行のまま：回で使う前に、オーナーがもう一度確かめる
    res = _hold_cli(sconf, "--series", "work_rate", "--release")
    assert res.exit_code == 0, res.output
    row = _series_file(sconf)[0]
    assert row["status"] == "" and row["checked_by"] == AI_CHECKER
    assert _ssd_row(sconf, "work_rate")[:2] == (0, 0)


def test_withdrawal_sentence_and_series_unconfirmed(sconf, tmp_path):  # R2-20
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(API_SERIES), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text(json.dumps({it["k"]: {"v": "ng", "at": _at()}}), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks),
         "--settings", str(settings)],
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    assert "前の確かめも外した（戻しても、回で使う前にもう一度確かめる）。" in r.output


def test_ng_on_an_owner_row_lists_series_unconfirmed(sconf):  # R2-20
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    res = merge_checks(_sdrafts(API_SERIES), {it["k"]: {"v": "ng", "at": _at()}}, sconf)
    assert res.series_unconfirmed == ["work_rate"] and res.series_held == ["work_rate"]


def test_held_former_owner_row_takes_an_ai_fix_and_stays_held(sconf):
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    it = page_items(with_series_data(_sdrafts(API_SERIES), sconf))[0]
    merge_checks(_sdrafts(API_SERIES), {it["k"]: {"v": "ng", "at": _at()}}, sconf)
    # 下書きを直して --accept-rest：AI の行として入り、保留のまま
    fixed = {**API_SERIES, "label": "直した言い方"}
    res = merge_checks(_sdrafts(fixed), {}, sconf, accept_rest=True)
    assert res.series_ai == ["work_rate"] and res.series_owner_kept == []
    row = _series_file(sconf)[0]
    assert (row["label"], row["status"], row["checked_by"]) == ("直した言い方", "保留", AI_CHECKER)


def test_cli_says_which_owner_rows_the_drafts_did_not_rewrite(sconf, tmp_path):
    s = series_from_draft(API_SERIES)
    sha = check_sha(s, parse_points(read_point_rows(sconf)), API_META)
    owner = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha=sha)
    _write_ledger(sconf, read_point_rows(sconf), [owner])
    before = _ledger_bytes(sconf)
    fixed = {**API_SERIES, "label": "直した言い方"}
    drafts = tmp_path / "d.json"
    drafts.write_text(json.dumps(_sdrafts(fixed), ensure_ascii=False), "utf-8")
    checks = tmp_path / "c.json"
    checks.write_text("{}", "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    res = CliRunner().invoke(
        app,
        ["sources", "merge", "--drafts", str(drafts), "--from", str(checks), "--accept-rest",
         "--settings", str(settings)],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    assert "確かめ済みの系列なので、下書きでは書き換えなかった：work_rate" in res.output
    assert _ledger_bytes(sconf) == before


# --- 回で使った系列の記号（段2。承認の止めと回の確かめ） ---------------------------------

from koten.config import load_settings  # noqa: E402
from koten.media import produce  # noqa: E402
from koten.stats.keys import key_sha, resolve_key  # noqa: E402
from tests.stat_keys_fixture import SERIES, build_kdb, rewrite  # noqa: E402


@pytest.fixture
def kdb(settings_file, tmp_path):
    return build_kdb(settings_file, tmp_path)


def _key_episode(kdb, key):
    """台本の stat の段落が {{stat:<key>}} の回（企画の章の stat_ids と、記号の sha も key）を
    SSD に入れて、回の ID を返す。"""
    eid = "E20261201-01"
    plan = {
        "format": "A",
        "selection": [],
        "worries": [],
        "chapters": [{"chapter_id": "ch0", "stat_ids": [key]}],
        "stats": {key: key_sha(resolve_key(kdb.conn, key)[0])},
    }
    seg = {"seg_id": "ch0-s1", "kind": "stat", "text": f"{{{{stat:{key}}}}}",
           "visual": {"type": "chart", "ref": key}}  # fmt: skip
    script = {"chapters": [{"chapter_id": "ch0", "segments": [seg]}], "human_take": {}}
    with kdb.conn:
        kdb.conn.execute(
            "INSERT INTO episodes(episode_id, format, theme, worry_ids, state, plan_json, "
            "script_json) VALUES (?, 'A', '[]', '[]', 'rendered', ?, ?)",
            (eid, json.dumps(plan, ensure_ascii=False), json.dumps(script, ensure_ascii=False)),
        )
    return eid


def test_sources_todo_writes_series_and_the_keys_read(kdb, settings_file, tmp_path):
    eid = _key_episode(kdb, "work_rate@2019~2024")
    out = tmp_path / "todo.json"
    args = ["sources", "todo", "--episode", eid, "--settings", str(settings_file)]
    res = CliRunner().invoke(app, [*args, "--out", str(out)])
    assert res.exit_code == 0, res.output
    todo = json.loads(out.read_text("utf-8"))
    assert list(todo) == [
        "episode_id", "made", "stats", "series", "keys", "findings", "facts",
        "synopses", "scenes", "targets", "thesis",
    ]  # fmt: skip
    assert (todo["stats"], todo["series"], todo["keys"], todo["findings"]) == (
        [], ["work_rate"], {"work_rate": ["work_rate@2019~2024"]}, [],
    )  # fmt: skip
    said = res.output.replace("\n", "")
    assert "確かめが要る統計 0・系列 1・研究 0・あらすじ 0・人物の状況 0・事実 0・的 0" in said
    assert "この回の筋 0 件を書きました" in said
    # オーナーが確かめた系列だけなら、書かない
    rewrite(kdb, extra_series=[{**SERIES[0], "checked_by": HUMAN_CHECKER}])
    again = tmp_path / "again.json"
    res = CliRunner().invoke(app, [*args, "--out", str(again)])
    assert res.exit_code == 0, res.output
    assert "どれも確かめ済みです" in res.output
    assert not again.exists()


def test_a_break_note_that_says_changed_still_blocks_approval(kdb, settings_file, tmp_path):
    # 注意（承認は止めない）にするのは「企画のあとで…変わった（今の…を使う）」の文だけ。区切りの
    # note に「変わった（今の」があっても、新しい区切りで使えなくなった記号は止める（P10）
    key = "work_rate@2019~2024"
    eid = _key_episode(kdb, key)
    s = load_settings(settings_file)

    def check():
        ep = produce.load_episode(kdb.conn, kdb.ssd, eid)
        return produce.blockers_for(s, ep, holds=[], media=tmp_path / "media")

    rewrite(kdb, value={("work_rate", "2024"): "12.6"})
    blockers, warnings = check()
    changed = f"台本のあとで変わった：{key}：企画のあとで統計の文が変わった（今の文を使う）"
    assert changed in warnings and not any(key in b for b in blockers if "使えなくなった" in b)
    note = "設問が変わった（今の設問は「仕事をしているか」）"
    rewrite(kdb, breaks={"work_rate": ["2019", {"before": "2020", "note": note}]})
    blockers, warnings = check()
    gone = f"台本のあとで使えなくなった：{key}：調べ方が変わっている（{note}）"
    assert any(b.startswith(gone) for b in blockers), blockers
    assert not any(w.startswith("台本のあとで変わった：") for w in warnings), warnings


# --- 先人の行（設計 §7） -------------------------------------------------------------

SENJIN = {
    "senjin_id": "SJ-a",
    "targets": "t_other",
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
    "check_note": "第9章に書いてある",
}


@pytest.fixture
def sjconf(config_dir):
    from tests.s_fixture import T_OTHER, write_targets

    shutil.copy(DEFAULT_CONFIG_DIR / "canon.yaml", config_dir / "canon.yaml")
    write_targets(config_dir, [T_OTHER])
    return config_dir


def _sj_drafts(*rows):
    return {"made": "2026-12-05", "stats": [], "findings": [], "leads": [], "senjin": list(rows)}


def _sj_read(conf):
    from koten.plan.targets import read_targets
    from koten.senjin import read_senjin

    return read_senjin(conf, target_ids=[t.target_id for t in read_targets(conf).targets])


def _sj_tap(**kw):
    return {"v": "ok", "at": 1764892800000, "read": True, **kw}  # 2025-12-05 JST 9:00


def test_senjin_ok_becomes_owner_row(sjconf):
    from koten.sources.check import senjin_key

    res = merge_checks(_sj_drafts(SENJIN), {senjin_key(SENJIN): _sj_tap(note="確かめた")}, sjconf)
    row = _sj_read(sjconf)[0]
    assert res.senjin_added == ["SJ-a"] and row.owner_ok() and row.status == "verified"
    assert row.checked_by == "オーナー" and row.checked_at == "2025-12-05"
    assert row.note == "確かめた" and "check_note" not in (sjconf / "senjin.csv").read_text("utf-8")


def test_senjin_fix_text_is_written_and_hashed(sjconf):
    from koten.sources.check import senjin_key

    fix = {"text_ja": "毎晩、一日を振り返って書き留めた"}
    merge_checks(_sj_drafts(SENJIN), {senjin_key(SENJIN): _sj_tap(fix=fix)}, sjconf)
    row = _sj_read(sjconf)[0]
    assert row.text_ja == fix["text_ja"] and row.owner_ok()


def test_senjin_needs_the_read_tick(sjconf):
    from koten.sources.check import senjin_key

    res = merge_checks(_sj_drafts(SENJIN), {senjin_key(SENJIN): _sj_tap(read=False)}, sjconf)
    assert res.senjin_added == [] and "SJ-a" in res.skipped[0]
    assert not (sjconf / "senjin.csv").exists()


def test_senjin_never_from_accept_rest(sjconf):
    res = merge_checks(_sj_drafts(SENJIN), {}, sjconf, accept_rest=True)
    assert res.senjin_added == [] and res.unchecked == 1
    assert not (sjconf / "senjin.csv").exists()


def test_senjin_ng_not_written(sjconf):
    from koten.sources.check import senjin_key

    res = merge_checks(_sj_drafts(SENJIN), {senjin_key(SENJIN): {"v": "ng", "at": 1}}, sjconf)
    assert res.rejected == ["SJ-a"] and not (sjconf / "senjin.csv").exists()


def test_senjin_replaces_the_same_id_and_keeps_others(sjconf):
    from koten.sources.check import senjin_key

    other = {**SENJIN, "senjin_id": "SJ-b", "text_ja": "朝に五分、予定を書き出した"}
    merge_checks(
        _sj_drafts(SENJIN, other),
        {senjin_key(SENJIN): _sj_tap(), senjin_key(other): _sj_tap()},
        sjconf,
    )
    new = {**SENJIN, "text_ja": "毎晩、振り返りを書き留めた"}
    merge_checks(_sj_drafts(new), {senjin_key(new): _sj_tap()}, sjconf)
    rows = _sj_read(sjconf)
    assert [r.senjin_id for r in rows] == ["SJ-a", "SJ-b"]
    assert rows[0].text_ja == new["text_ja"] and rows[1].owner_ok()


def test_bad_senjin_writes_no_ledger(sjconf):
    from koten.sources.check import senjin_key

    stat_before = (sjconf / "stats.csv").read_text("utf-8")
    good = _sj_tap()
    merge_checks(_sj_drafts(SENJIN), {senjin_key(SENJIN): good}, sjconf)
    sj_before = (sjconf / "senjin.csv").read_text("utf-8")
    bad = {**SENJIN, "senjin_id": "SJ-bad", "text_ja": "朝に計画しました"}  # です・ます
    drafts = {**_sj_drafts(bad), "stats": [STAT]}
    checks = {senjin_key(bad): _sj_tap(), stat_key(STAT): {"v": "ok", "at": 1}}
    with pytest.raises(SourcesError, match="senjin.csv"):
        merge_checks(drafts, checks, sjconf)
    assert (sjconf / "senjin.csv").read_text("utf-8") == sj_before
    assert (sjconf / "stats.csv").read_text("utf-8") == stat_before
    assert not (sjconf / "findings.csv").exists()
    assert not list(sjconf.glob("*.tmp"))


def test_page_items_senjin(sjconf):
    items = page_items(_sj_drafts(SENJIN), renderings={"I-x": "原文の文"})
    it = items[0]
    assert (it["kind"], it["id"], it["text"], it["source"], it["url"], it["evidence"]) == (
        "senjin",
        "SJ-a",
        SENJIN["text_ja"],
        "フランクリンの自伝",
        SENJIN["source_url"],
        SENJIN["evidence"],
    )
    assert it["interp_text"] == "" and it["check_note"] == "第9章に書いてある"
    with_interp = page_items(
        _sj_drafts({**SENJIN, "interp_id": "I-x"}), renderings={"I-x": "原文の文"}
    )
    assert with_interp[0]["interp_text"] == "原文の文"
    assert "先人のやり方" in build_page(_sj_drafts(SENJIN), items=items)


def test_interp_texts_falls_back_to_empty(tmp_path):
    from koten.sources.check import interp_texts

    assert interp_texts(tmp_path / "nowhere") == {}


def test_senjin_key_covers_every_stamped_field(sjconf):
    from koten.sources.check import senjin_key

    drafts = _sj_drafts(SENJIN)
    res = merge_checks(drafts, {senjin_key(SENJIN): _sj_tap()}, sjconf)
    assert res.senjin_added == ["SJ-a"]
    (sjconf / "senjin.csv").unlink()
    for col, new in (("rights", "copyrighted"), ("evidence", "別の本文の場所"), ("era", "classic")):
        edited = {**SENJIN, col: new}
        res = merge_checks(_sj_drafts(edited), {senjin_key(SENJIN): _sj_tap()}, sjconf)
        assert res.senjin_added == [] and res.unknown == [senjin_key(SENJIN)], col
        assert not (sjconf / "senjin.csv").exists()
    assert senjin_key({**SENJIN, "check_note": "別"}) == senjin_key(SENJIN)


def test_interp_texts_reads_renderings(tmp_path):
    import shutil as sh

    from koten.sources.check import interp_texts
    from tests.ref_fixture import person, rendering, work, write, write_texts

    d = tmp_path / "config"
    d.mkdir()
    sh.copy(DEFAULT_CONFIG_DIR / "canon.yaml", d / "canon.yaml")
    write(
        d,
        [
            work(
                "R-kun",
                kind="kundoku",
                title="架空漢文大系",
                pub_year="1909",
                credit="『架空漢文大系』（1909）",
            )
        ],
        [person("R-kun", 1, "服部架空", "kundoku", 1939)],
    )
    write_texts(d, [rendering("I-kun-1.1", "lunyu:1.1", "R-kun", "学ビテ時ニ之ヲ習フ")])
    assert interp_texts(d) == {"I-kun-1.1": "学ビテ時ニ之ヲ習フ"}
    assert interp_texts(tmp_path / "none") == {}


# --- 短い言い方のカード（段3-1。tests/short_fixture.py） ----------------------------------

from koten.findings import COLUMNS as FINDING_COLUMNS  # noqa: E402
from koten.shortlines import base_rows  # noqa: E402
from koten.shortlines import short_id as _short_id  # noqa: E402
from koten.shortlines import short_problems as _short_problems  # noqa: E402
from tests.short_fixture import FINDING_ROW, SENJIN_ROW  # noqa: E402

_SHORT_DRAFT_COLS = (
    "kind",
    "ref_id",
    "say_ja",
    "pop_point_ja",
    "limits_point_ja",
    "who_ja",
    "source_url",
    "source_where",
    "evidence",
)
SHORT_FINDING = {c: FINDING_ROW[c] for c in _SHORT_DRAFT_COLS if FINDING_ROW[c]}
SHORT_SENJIN = {c: SENJIN_ROW[c] for c in _SHORT_DRAFT_COLS if SENJIN_ROW[c]}


@pytest.fixture
def shconf(tmp_path):
    from tests.short_fixture import make_sconf

    d = make_sconf(tmp_path)
    for name in ("themes.yaml", "blocked_keywords.yaml"):  # merge は両方を読む
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    return d


def _sh_drafts(*rows):
    return {"made": "2026-12-09", "stats": [], "findings": [], "leads": [], "series": [],
            "senjin": [], "short": list(rows)}  # fmt: skip


def test_page_items_short_shows_base_and_texts(shconf):
    it = page_items(_sh_drafts(SHORT_FINDING), config_dir=shconf)[0]
    assert it["kind"] == "short" and it["short_kind"] == "finding" and it["id"] == "finding:FN-x"
    assert it["theme"] == "研究の短い言い方"
    assert [b["label"] for b in it["base"]] == ["元の文", "調べた人", "限界"]
    assert it["say"] == SHORT_FINDING["say_ja"] and it["f"]["say_ja"] == SHORT_FINDING["say_ja"]
    assert set(it["f"]) == {"say_ja", "pop_point_ja", "limits_point_ja"}
    assert it["pop_point"] == SHORT_FINDING["pop_point_ja"]


def test_page_items_short_senjin_shows_person_and_source(shconf):
    it = page_items(_sh_drafts(SHORT_SENJIN), config_dir=shconf)[0]
    assert it["id"] == "senjin:SJ-x" and it["short_kind"] == "senjin"
    assert [b["label"] for b in it["base"]] == ["人", "行い"]
    assert it["who"] == SHORT_SENJIN["who_ja"] and it["url"] == SHORT_SENJIN["source_url"]
    assert it["source_where"] == "第1巻" and it["evidence"] == SHORT_SENJIN["evidence"]
    assert set(it["f"]) == {"who_ja", "source_url", "source_where", "evidence"}


def test_page_items_short_series_shows_label_and_unit(shconf):
    d = {"kind": "series", "ref_id": "sx_series", "say_ja": "週60時間以上働いた人の割合"}
    it = page_items(_sh_drafts(d), config_dir=shconf)[0]
    assert [b["label"] for b in it["base"]] == ["名前", "単位"]
    assert set(it["f"]) == {"say_ja"}


def test_page_refuses_unknown_ref(shconf):
    with pytest.raises(SourcesError, match="finding:FN-none"):
        page_items(_sh_drafts({**SHORT_FINDING, "ref_id": "FN-none"}), config_dir=shconf)


def test_page_refuses_draft_with_problems(shconf):
    bad = {**SHORT_FINDING, "say_ja": "切り離しにくい傾向がありました。"}
    with pytest.raises(SourcesError, match="です・ます"):
        page_items(_sh_drafts(bad), config_dir=shconf)


def test_page_refuses_short_without_config_dir():
    with pytest.raises(SourcesError, match="元の行"):
        page_items(_sh_drafts(SHORT_FINDING))


def test_short_draft_row_passes_the_ledger_rules(shconf):
    from koten.findings import read_blocked
    from koten.shortlines import base_rows, ref_sha_of

    base = base_rows(shconf)["finding:FN-x"]
    v = {**SHORT_FINDING, "short_id": _short_id("finding", "FN-x"), "status": "draft",
         "ref_sha": ref_sha_of("finding", base)}  # fmt: skip
    assert _short_problems(v, base=base, blocked=read_blocked(shconf)) == []


def test_key_changes_with_text():
    from koten.sources.check import short_key

    other = SHORT_FINDING["say_ja"].replace("晩", "夜")
    key = short_key(SHORT_FINDING, "b1")
    assert key != short_key({**SHORT_FINDING, "say_ja": other}, "b1")
    assert key != short_key({**SHORT_FINDING, "ref_id": "FN-y"}, "b1")
    assert key == short_key(dict(SHORT_FINDING), "b1")


def test_key_changes_with_the_base_fingerprint():  # I1・R10
    from koten.sources.check import short_key

    assert short_key(SHORT_FINDING, "b1") != short_key(SHORT_FINDING, "b2")


def test_short_key_covers_every_draft_field():
    from koten.sources.check import short_key

    for col in _SHORT_DRAFT_COLS:
        changed = short_key({**SHORT_SENJIN, col: "別の文"}, "b1")
        assert changed != short_key(SHORT_SENJIN, "b1"), col


def test_page_key_carries_the_current_base_fingerprint(shconf):  # I1・R10
    from koten.shortlines import ref_sha_of
    from koten.sources.check import short_key
    from tests.short_fixture import edit_finding

    k1 = page_items(_sh_drafts(SHORT_FINDING), config_dir=shconf)[0]["k"]
    assert k1 == short_key(SHORT_FINDING, ref_sha_of("finding", base_rows(shconf)["finding:FN-x"]))
    edit_finding(shconf, "FN-x", limits_ja="5日間だけで、どちらが先かは分かっていません。86人だけ")
    assert page_items(_sh_drafts(SHORT_FINDING), config_dir=shconf)[0]["k"] != k1


def test_short_page_item_keys_are_unique_per_row(shconf):
    d2 = {"kind": "series", "ref_id": "sx_series", "say_ja": "週60時間以上働いた人の割合"}
    keys = [x["k"] for x in page_items(_sh_drafts(SHORT_FINDING, d2), config_dir=shconf)]
    assert len(set(keys)) == 2
    with pytest.raises(SourcesError, match="finding:FN-x"):
        page_items(_sh_drafts(SHORT_FINDING, SHORT_FINDING), config_dir=shconf)


def test_page_refuses_two_drafts_for_the_same_short_id(shconf):  # M1
    other = {**SHORT_FINDING, "say_ja": SHORT_FINDING["say_ja"].replace("晩", "夜")}
    with pytest.raises(SourcesError, match="finding:FN-x.*2つ"):
        page_items(_sh_drafts(SHORT_FINDING, other), config_dir=shconf)


def test_page_lists_every_short_problem_at_once(shconf):  # M2
    bad1 = {**SHORT_FINDING, "say_ja": "切り離しにくい傾向がありました。"}
    bad2 = {"kind": "series", "ref_id": "sx_series", "say_ja": "週60時間以上働いた人が減った割合"}
    with pytest.raises(SourcesError) as e:
        page_items(_sh_drafts(bad1, bad2), config_dir=shconf)
    msg = str(e.value)
    assert "finding:FN-x" in msg and "です・ます" in msg
    assert "series:sx_series" in msg and "増え方の言葉" in msg


def test_read_drafts_and_collect_drafts_carry_short(tmp_path):
    from koten.sources.check import collect_drafts, normalize_drafts, read_drafts

    p = tmp_path / "a-source-drafts.json"
    row = {**SHORT_FINDING, "ref_id": " FN-x ", "kind": " finding "}
    p.write_text(json.dumps({"made": "x", "short": [row]}, ensure_ascii=False), "utf-8")
    assert read_drafts(p)["short"] == [row]
    got = normalize_drafts(read_drafts(p))["short"][0]
    assert got["ref_id"] == "FN-x" and got["kind"] == "finding"
    p2 = tmp_path / "b-source-drafts.json"
    p2.write_text(json.dumps({"short": [{**SHORT_FINDING, "say_ja": "後の文。"}]}), "utf-8")
    c = collect_drafts([p, p2])
    assert [x["say_ja"] for x in c["short"]] == ["後の文。"]  # 同じ short_id は後のファイル
    assert collect_drafts([p])["short"][0]["ref_id"] == "FN-x"


def test_sources_page_cli_writes_short_cards(shconf, tmp_path):
    p = tmp_path / "x-source-drafts.json"
    p.write_text(json.dumps(_sh_drafts(SHORT_FINDING), ensure_ascii=False), "utf-8")
    out = tmp_path / "page.html"
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", shconf / "sources.yaml")
    settings = shconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(app, ["sources", "page", "--drafts", str(p), "--out", str(out),
                                 "--settings", str(settings)])  # fmt: skip
    assert r.exit_code == 0, r.output
    assert "短い言い方 1" in r.output and "あなたが読む資料 0" in r.output
    assert "finding:FN-x" in out.read_text("utf-8")


# --- 短い言い方の押した結果を台帳に書く（段3-1 Task 3） -------------------------------------


def _sh_tap(**over):
    """「合っている」＋元の文と比べた印（先人は出典の本文の印も）の押した結果。"""
    return {
        "v": "ok",
        "at": 1796774400000,
        "cmp": True,
        "read": True,
        "fix": {},
        **over,
    }  # 2026-12-09 JST


def _sh_key(shconf, draft):
    """ページと同じ鍵（今の元の行の指紋つき）。ページを作ってから押したのと同じ。"""
    return page_items(_sh_drafts(draft), config_dir=shconf)[0]["k"]


def _sh_merge(shconf, draft, tap, **kw):
    return merge_checks(_sh_drafts(draft), {_sh_key(shconf, draft): tap}, shconf, **kw)


def test_short_ok_becomes_owner_row(shconf):
    from koten.shortlines import read_short_lines, ref_sha_of, short_sha, usable_lines

    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap())
    row = read_short_lines(shconf)[0]
    assert res.short_added == ["finding:FN-x"] and row.owner_ok()
    assert "finding:FN-x" in usable_lines(shconf)
    assert row.checked_by == HUMAN_CHECKER and row.status == "verified"
    assert row.checked_at == "2026-12-09" and row.checked_sha == short_sha(row)
    assert row.ref_sha == ref_sha_of("finding", base_rows(shconf)["finding:FN-x"])


def test_short_note_is_kept(shconf):
    from koten.shortlines import read_short_lines

    _sh_merge(shconf, SHORT_FINDING, _sh_tap(note="読みやすい"))
    assert read_short_lines(shconf)[0].note == "読みやすい"


def test_short_fix_text_is_written_and_hashed(shconf):
    from koten.shortlines import read_short_lines, short_sha

    fixed = "やり終えたと思えなかった日ほど、その晩に仕事の気持ちを切り離しにくい傾向があった。"
    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap(fix={"say_ja": fixed}))
    row = read_short_lines(shconf)[0]
    assert res.short_added == ["finding:FN-x"]
    assert row.say_ja == fixed and row.pop_point_ja == SHORT_FINDING["pop_point_ja"]
    assert row.checked_sha == short_sha(row) and row.owner_ok()


def test_short_needs_the_compare_tick(shconf):
    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap(cmp=False))
    assert res.short_added == [] and len(res.skipped) == 1 and "比べ" in res.skipped[0]
    assert not (shconf / "short_lines.csv").exists()


def test_short_senjin_needs_the_source_tick_too(shconf):
    res = _sh_merge(shconf, SHORT_SENJIN, _sh_tap(read=False))
    assert res.short_added == [] and "出典" in res.skipped[0]
    assert not (shconf / "short_lines.csv").exists()
    res = _sh_merge(shconf, SHORT_SENJIN, _sh_tap())
    assert res.short_added == ["senjin:SJ-x"]


def test_short_finding_does_not_need_the_source_tick(shconf):
    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap(read=False))
    assert res.short_added == ["finding:FN-x"]


def test_merge_only_tapped_ok(shconf):
    tap = {_sh_key(shconf, SHORT_FINDING): {"v": "ng", "at": 1}}
    res = merge_checks(_sh_drafts(SHORT_FINDING), tap, shconf)
    assert res.rejected == ["finding:FN-x"] and not (shconf / "short_lines.csv").exists()


def test_accept_rest_skips_short(shconf):
    res = merge_checks(_sh_drafts(SHORT_FINDING), {}, shconf, accept_rest=True)
    assert res.short_added == [] and res.unchecked == 1
    assert not (shconf / "short_lines.csv").exists()


def test_short_replaces_same_id_and_keeps_others(shconf):
    from koten.shortlines import read_short_lines
    from tests.short_fixture import SENJIN_ROW as SR
    from tests.short_fixture import owner_row, write_short

    write_short(shconf, [owner_row(FINDING_ROW), owner_row(SR)])
    fixed = "やり終えたと思えなかった日ほど、その晩に仕事から気持ちを切り離しにくかった。"
    _sh_merge(shconf, SHORT_FINDING, _sh_tap(fix={"say_ja": fixed}))
    rows = read_short_lines(shconf)
    assert [r.short_id for r in rows] == ["finding:FN-x", rows[1].short_id]
    assert rows[0].say_ja == fixed and rows[1].short_id.startswith("senjin:")
    assert rows[1].owner_ok() and len(rows) == 2


def test_bad_short_writes_no_ledger(shconf):
    bad = {"say_ja": "切り離しにくい傾向があった。必ず効く。"}  # 短すぎ・効き目の言葉
    res_err = None
    try:
        _sh_merge(shconf, SHORT_FINDING, _sh_tap(fix=bad))
    except SourcesError as e:
        res_err = e
    assert res_err is not None and "say_ja" in str(res_err)
    assert not (shconf / "short_lines.csv").exists()


def test_short_refuses_when_base_row_is_gone(shconf):
    # ページを作ったあとで元の行が消えた：押した結果は当てず、書かない。どの行かを言う
    from tests.short_fixture import write_csv

    key = _sh_key(shconf, SHORT_FINDING)
    write_csv(shconf / "findings.csv", FINDING_COLUMNS, [])
    res = merge_checks(_sh_drafts(SHORT_FINDING), {key: _sh_tap()}, shconf)
    assert res.short_added == [] and res.unknown == [] and res.unchecked == 0
    assert len(res.skipped) == 1 and "finding:FN-x" in res.skipped[0]
    assert "元の行が今の台帳に無い" in res.skipped[0]
    assert not (shconf / "short_lines.csv").exists()


def test_base_change_after_the_page_is_not_absorbed_into_the_tick(shconf):  # I1・R10
    # ページを作った（オーナーは今の限界の文を見た）→ そのあと元の行の限界が直された →
    # 押した結果で取り込む：書かない。「元の行が変わったので確かめ直す」と言う
    from tests.short_fixture import edit_finding

    key = _sh_key(shconf, SHORT_FINDING)
    limits = "5日間だけで、どちらが先かは分かっていません。86人だけの結果です"
    edit_finding(shconf, "FN-x", limits_ja=limits)
    res = merge_checks(_sh_drafts(SHORT_FINDING), {key: _sh_tap()}, shconf)
    assert res.short_added == [] and not (shconf / "short_lines.csv").exists()
    assert res.unknown == [] and res.unchecked == 0  # 押していない・知らない結果には数えない
    assert len(res.skipped) == 1 and res.skipped[0].startswith("finding:FN-x：")
    assert "元の行が変わったので確かめ直す" in res.skipped[0]
    # 作り直したページで押し直せば入る
    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap())
    assert res.short_added == ["finding:FN-x"]


def test_base_number_change_recovers_by_redrafting(shconf):  # C1・R9
    # 元の行の数字を直した（86人→90人）→ 台帳の行は確かめ直し（読み込みは止まらない）→
    # short todo に出る → 90人で下書きし直して押す → 取り込める → 使える
    from koten.shortlines import read_short_lines, short_todo, usable_lines
    from koten.sources.check import todo_drafts
    from tests.short_fixture import FINDING_ROW as FR
    from tests.short_fixture import edit_finding, owner_row, write_short

    write_short(shconf, [owner_row(FR)])
    edit_finding(shconf, "FN-x", population_ja="オランダの働く人90人")
    assert [r.short_id for r in read_short_lines(shconf)] == ["finding:FN-x"]
    assert usable_lines(shconf) == {}
    todo = short_todo({"chapters": [{"finding_ids": ["FN-x"]}]}, shconf)
    assert [(x["short_id"], x["state"]) for x in todo] == [
        ("finding:FN-x", "stale"),
        ("finding_how:FN-x", "missing"),
    ]
    fixed = {**SHORT_FINDING, "pop_point_ja": "オランダの働く人90人に尋ねたもの"}
    data = todo_drafts(_sh_drafts(fixed), {"episode_id": "E1", "short": todo}, shconf)
    items = page_items(data, config_dir=shconf)
    res = merge_checks(data, {items[0]["k"]: _sh_tap()}, shconf)
    assert res.short_added == ["finding:FN-x"]
    assert usable_lines(shconf)["finding:FN-x"].pop_point_ja == fixed["pop_point_ja"]


def test_page_waits_only_for_the_short_lines_a_script_cannot_do_without(shconf):
    """研究の「誰に何をしたか」の一文は、下書きが無くてもページを作れる（台本は書ける）。ほかの短い
    言い方の下書きが無ければ、今までどおり止まる。下書きがあれば、ページで確かめられる。"""
    from koten.sources.check import todo_drafts
    from tests.short_fixture import HOW_ROW

    def lines(*ids):
        return {"episode_id": "E1", "short": [{"short_id": i, "state": "missing"} for i in ids]}

    both = lines("finding:FN-x", "finding_how:FN-x")
    assert [d["kind"] for d in todo_drafts(_sh_drafts(SHORT_FINDING), both, shconf)["short"]] == [
        "finding"
    ]
    how = {k: v for k, v in HOW_ROW.items() if k in ("kind", "ref_id", "say_ja")}
    with pytest.raises(SourcesError, match="finding:FN-x"):
        todo_drafts(_sh_drafts(how), both, shconf)
    data = todo_drafts(_sh_drafts(SHORT_FINDING, how), both, shconf)
    items = page_items(data, config_dir=shconf)
    res = merge_checks(data, {i["k"]: _sh_tap() for i in items}, shconf)
    assert sorted(res.short_added) == ["finding:FN-x", "finding_how:FN-x"]


def test_short_uses_the_current_base_for_ref_sha(shconf):
    from koten.shortlines import read_short_lines, ref_sha_of, usable_lines
    from tests.short_fixture import edit_finding

    edit_finding(shconf, "FN-x", limits_ja="5日間だけの調査")
    _sh_merge(shconf, SHORT_FINDING, _sh_tap())
    row = read_short_lines(shconf)[0]
    assert row.ref_sha == ref_sha_of("finding", base_rows(shconf)["finding:FN-x"])
    assert "finding:FN-x" in usable_lines(shconf)


def _stats_ready(shconf):
    """shconf の stats.csv を、統計の取り込みが通る st_x の行にする（系列の台帳は外す）。"""
    from koten.sources.check import STATS_FILE_COLUMNS
    from tests.short_fixture import STAT_BASE, write_csv

    row = {**{k: v for k, v in STAT.items() if k in STATS_FILE_COLUMNS}, **STAT_BASE,
           "status": "", "checked_by": "AI", "checked_at": "2026-12-01",
           "trend": "", "trend_note": ""}  # fmt: skip
    write_csv(shconf / "stats.csv", STATS_FILE_COLUMNS, [row])
    (shconf / SERIES_FILE).unlink()


def test_bad_short_blocks_other_ledgers_too(shconf):  # M8
    # 同じ取り込みの統計（押した）も書かない
    _stats_ready(shconf)
    before = (shconf / "stats.csv").read_bytes()
    stat = {**STAT, "stat_id": "st_y", "replaces": ""}
    drafts = {**_sh_drafts(SHORT_FINDING), "stats": [stat]}
    checks = {
        stat_key(stat): {"v": "ok", "at": _at(), "fix": {}},
        _sh_key(shconf, SHORT_FINDING): _sh_tap(fix={"say_ja": "短い。"}),
    }
    with pytest.raises(SourcesError, match="say_ja"):
        merge_checks(drafts, checks, shconf)
    assert (shconf / "stats.csv").read_bytes() == before
    assert not (shconf / "short_lines.csv").exists()
    # 短い言い方が無ければ、同じ統計は書ける（上の止まり方は短い言い方のせい）
    del checks[_sh_key(shconf, SHORT_FINDING)]
    assert merge_checks(drafts, checks, shconf).stats_added == ["st_y"]


def test_stats_replaces_orphans_the_short_line_but_the_ledger_still_reads(shconf):  # I2・R11
    from koten.shortlines import line_state, read_short_lines, usable_lines
    from tests.short_fixture import STAT_ROW, owner_row, write_short

    _stats_ready(shconf)
    write_short(shconf, [owner_row(STAT_ROW), owner_row(FINDING_ROW)])
    assert "stat:st_x" in usable_lines(shconf)
    new = {**STAT, "stat_id": "st_y", "replaces": "st_x"}
    drafts = {**_sh_drafts(), "stats": [new]}
    res = merge_checks(drafts, {stat_key(new): {"v": "ok", "at": _at(), "fix": {}}}, shconf)
    assert res.stats_removed == ["st_x"] and res.stats_added == ["st_y"]
    assert res.short_orphaned == ["stat:st_x"]
    rows = read_short_lines(shconf)  # 止まらない
    assert [r.short_id for r in rows] == ["stat:st_x", "finding:FN-x"]  # 消さない
    assert line_state(rows[0], base_rows(shconf).get("stat:st_x")) == "no_base"
    assert set(usable_lines(shconf)) == {"finding:FN-x"}
    # そのあとの短い言い方の取り込みも止まらない
    assert _sh_merge(shconf, SHORT_FINDING, _sh_tap()).short_added == ["finding:FN-x"]


def test_sources_merge_cli_reports_short(shconf, tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps(_sh_drafts(SHORT_FINDING), ensure_ascii=False), "utf-8")
    t = tmp_path / "t.json"
    t.write_text(json.dumps({_sh_key(shconf, SHORT_FINDING): _sh_tap()}), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", shconf / "sources.yaml")
    settings = shconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(app, ["sources", "merge", "--from", str(t), "--drafts", str(p),
                                 "--settings", str(settings)])  # fmt: skip
    assert r.exit_code == 0, r.output
    assert "短い言い方：1" in r.output and "finding:FN-x" in r.output


def test_sources_merge_cli_reports_orphaned_and_rebased_short(shconf, tmp_path):  # I1・I2
    from tests.short_fixture import STAT_ROW, edit_finding, owner_row, write_short

    _stats_ready(shconf)
    write_short(shconf, [owner_row(STAT_ROW)])
    new = {**STAT, "stat_id": "st_y", "replaces": "st_x"}
    p = tmp_path / "d.json"
    p.write_text(json.dumps({**_sh_drafts(SHORT_FINDING), "stats": [new]}), "utf-8")
    t = tmp_path / "t.json"
    taps = {stat_key(new): {"v": "ok", "at": _at(), "fix": {}},
            _sh_key(shconf, SHORT_FINDING): _sh_tap()}  # fmt: skip
    t.write_text(json.dumps(taps), "utf-8")
    edit_finding(shconf, "FN-x", limits_ja="5日間だけの調査")  # ページを作ったあとで直した
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", shconf / "sources.yaml")
    settings = shconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(app, ["sources", "merge", "--from", str(t), "--drafts", str(p),
                                 "--settings", str(settings)])  # fmt: skip
    assert r.exit_code == 0, r.output
    assert "元の行が無くなった短い言い方：stat:st_x（使えなくなりました）" in r.output
    assert "finding:FN-x：元の行が変わったので確かめ直す" in r.output
    assert "下書きに無い結果" not in r.output


# --- 回に要る短い言い方のページ（段3-1 Task 4） ---------------------------------------------


def _short_todo(*ids):
    return {"episode_id": "E1", "made": "2026-12-09",
            "short": [{"short_id": i, "kind": i.split(":")[0], "ref_id": i.split(":")[1],
                       "state": "missing"} for i in ids]}  # fmt: skip


def test_todo_page_has_short_items(shconf):
    from koten.sources.check import todo_drafts

    drafts = _sh_drafts(SHORT_FINDING, SHORT_SENJIN)
    data = todo_drafts(drafts, _short_todo("senjin:SJ-x"), shconf)
    assert [(d["kind"], d["ref_id"]) for d in data["short"]] == [("senjin", "SJ-x")]
    items = page_items(data, config_dir=shconf)
    assert [x["id"] for x in items if x["kind"] == "short"] == ["senjin:SJ-x"]
    # short_id だけの文字列でも読める
    data = todo_drafts(drafts, {"episode_id": "E1", "short": ["finding:FN-x"]}, shconf)
    assert [d["ref_id"] for d in data["short"]] == ["FN-x"]


def test_todo_page_refuses_short_without_draft(shconf):
    from koten.sources.check import todo_drafts

    with pytest.raises(SourcesError, match="下書きがまだありません.*finding:FN-x"):
        todo_drafts(_sh_drafts(SHORT_SENJIN), _short_todo("finding:FN-x"), shconf)


def test_short_from_todo_page(shconf):
    from koten.shortlines import read_short_lines, usable_lines
    from koten.sources.check import todo_drafts

    data = todo_drafts(_sh_drafts(SHORT_FINDING), _short_todo("finding:FN-x"), shconf)
    items = page_items(data, config_dir=shconf)
    assert len(items) == 1
    res = merge_checks(data, {items[0]["k"]: _sh_tap()}, shconf)
    assert [r.short_id for r in read_short_lines(shconf)] == ["finding:FN-x"]
    assert "finding:FN-x" in usable_lines(shconf)
    assert res is not None


# --- オーナーが任せた確かめ（2026-12-09 オーナー「アは基本あなたの判断でおねがい」） ------------


def test_accept_short_writes_delegated_rows(shconf):
    from koten.shortlines import DELEGATED_CHECKER, read_short_lines, short_sha, usable_lines
    from koten.sources.check import accept_short

    res = accept_short(_sh_drafts(SHORT_FINDING, SHORT_SENJIN), shconf, day="2026-12-09")
    assert res.added == ["finding:FN-x", "senjin:SJ-x"] and res.kept == []
    rows = read_short_lines(shconf)
    assert {r.checked_by for r in rows} == {DELEGATED_CHECKER}
    assert all(r.status == "verified" and r.checked_at == "2026-12-09" for r in rows)
    assert all(r.checked_sha == short_sha(r) and not r.owner_ok() for r in rows)
    assert set(usable_lines(shconf)) == {"finding:FN-x", "senjin:SJ-x"}


def test_accept_short_keeps_a_current_owner_row(shconf):
    from koten.shortlines import read_short_lines
    from koten.sources.check import accept_short
    from tests.short_fixture import owner_row, write_short

    write_short(shconf, [owner_row(FINDING_ROW)])
    other = {**SHORT_FINDING, "say_ja": SHORT_FINDING["say_ja"].replace("傾向", "様子")}
    res = accept_short(_sh_drafts(other), shconf, day="2026-12-10")
    assert res.added == [] and res.kept == ["finding:FN-x"]
    row = read_short_lines(shconf)[0]
    assert row.owner_ok() and row.say_ja == FINDING_ROW["say_ja"]


def test_accept_short_replaces_a_stale_owner_row(shconf):
    from koten.shortlines import DELEGATED_CHECKER, read_short_lines, usable_lines
    from koten.sources.check import accept_short
    from tests.short_fixture import edit_finding, owner_row, write_short

    write_short(shconf, [owner_row(FINDING_ROW)])
    edit_finding(shconf, "FN-x", limits_ja="5日間だけで、どちらが先かも分かっていません")
    res = accept_short(_sh_drafts(SHORT_FINDING), shconf, day="2026-12-10")
    assert res.added == ["finding:FN-x"]
    assert read_short_lines(shconf)[0].checked_by == DELEGATED_CHECKER
    assert "finding:FN-x" in usable_lines(shconf)


def test_accept_short_only_the_listed_ids(shconf):
    from koten.shortlines import read_short_lines
    from koten.sources.check import accept_short

    res = accept_short(_sh_drafts(SHORT_FINDING, SHORT_SENJIN), shconf, ids=["senjin:SJ-x"],
                       day="2026-12-09")  # fmt: skip
    assert res.added == ["senjin:SJ-x"]
    assert [r.short_id for r in read_short_lines(shconf)] == ["senjin:SJ-x"]
    with pytest.raises(SourcesError, match="finding:FN-none"):
        accept_short(_sh_drafts(SHORT_FINDING), shconf, ids=["finding:FN-none"], day="2026-12-09")


def test_accept_short_with_a_bad_draft_writes_nothing(shconf):
    from koten.sources.check import accept_short

    bad = {**SHORT_FINDING, "say_ja": "切り離しにくい傾向があった。必ず効く。"}
    with pytest.raises(SourcesError, match="say_ja"):
        accept_short(_sh_drafts(bad, SHORT_SENJIN), shconf, day="2026-12-09")
    assert not (shconf / "short_lines.csv").exists()


def test_owner_tap_replaces_a_delegated_row(shconf):
    from koten.shortlines import read_short_lines
    from koten.sources.check import accept_short

    accept_short(_sh_drafts(SHORT_FINDING), shconf, day="2026-12-09")
    _sh_merge(shconf, SHORT_FINDING, _sh_tap())
    assert read_short_lines(shconf)[0].owner_ok()


def test_short_accept_cli(shconf, tmp_path):
    p = tmp_path / "x-source-drafts.json"
    p.write_text(json.dumps(_sh_drafts(SHORT_FINDING), ensure_ascii=False), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", shconf / "sources.yaml")
    settings = shconf / "s.toml"  # config は settings の隣（sources.yaml があるので）
    settings.write_text("[paths]\n", "utf-8")
    r = CliRunner().invoke(
        app, ["short", "accept", "--drafts", str(p), "--settings", str(settings)]
    )
    assert r.exit_code == 0, r.output
    assert "finding:FN-x" in r.output and "1 行" in r.output
    bad = tmp_path / "bad-source-drafts.json"
    bad.write_text(json.dumps(_sh_drafts({**SHORT_FINDING, "say_ja": "短い。"}),
                              ensure_ascii=False), "utf-8")  # fmt: skip
    r = CliRunner().invoke(
        app, ["short", "accept", "--drafts", str(bad), "--settings", str(settings)]
    )
    assert r.exit_code == 2 and "say_ja" in r.output


# --- 任せた確かめ：統計・統計の系列・研究（2026-12-11 オーナー） ------------------------------

from types import SimpleNamespace  # noqa: E402

from koten.db import DELEGATED_CHECKER, connect, load_series, load_stats  # noqa: E402
from koten.findings import build_findings, load_findings  # noqa: E402
from koten.media.produce import unchecked_parts  # noqa: E402
from koten.sources.check import senjin_key, trend_offered  # noqa: E402

DAY = "2026-12-11"
# 増え方の無い統計と系列（任せた確かめで入る）
PLAIN_STAT = {
    **STAT,
    "stat_id": "anzen_r6_plain",
    "label": "強い不安・悩み・ストレスがある労働者のうち、その内容に「仕事の質」を挙げた人の割合",
    "trend": "",
    "trend_note": "",
    "replaces": "",
}
TREND_STAT = {**STAT, "replaces": ""}  # 増え方の根拠（trend_note）つき：カードに増え方の印が出る
NO_TREND = {"trend": "", "trend_from": "", "trend_to": "", "trend_note": ""}
PLAIN_SERIES = {**API_SERIES, **NO_TREND}
OWNER_SKIP = "オーナーが確かめた行は書き換えない"


def _keys(drafts, config_dir):
    """ページと同じ鍵（種類, ID）→ k。"""
    full = with_series_data(drafts, config_dir)
    return {(it["kind"], it["id"]): it["k"] for it in page_items(full, config_dir=config_dir)}


def _files(config_dir, *names):
    return [
        (config_dir / n).read_bytes() if (config_dir / n).exists() else None
        for n in (names or (SERIES_FILE, POINTS_FILE, "stats.csv", "findings.csv"))
    ]


def test_trend_offered_matches_the_card_tick(sconf):
    assert trend_offered("stat", STAT)
    assert not trend_offered("stat", {**STAT, "trend_note": " "})  # 根拠の無い増え方は出さない
    assert not trend_offered("stat", {**STAT, "trend": "横ばい"})
    assert not trend_offered("stat", PLAIN_STAT)
    for stat in (STAT, {**STAT, "trend_note": ""}, PLAIN_STAT):
        (it,) = [x for x in page_items({**_drafts(), "stats": [stat]}) if x["kind"] == "stat"]
        assert bool(it["trend"]) == trend_offered("stat", stat)
        assert bool(it["trend_note"]) == trend_offered("stat", stat)
    full = with_series_data(_sdrafts(API_SERIES, {**API_SERIES, "trend_note": ""}), sconf)
    assert [trend_offered("series", d) for d in full["series"]] == [True, False]
    assert [bool(it["trend"]) for it in page_items(full)] == [True, False]
    # 数が増え続けていなければ、増え方の印は出ない（verify_trend）
    _write_ledger(sconf, [_prow(period="2019", value="10"), _prow(period="2020", value="9"),
                          _prow(period="2021", value="12")])  # fmt: skip
    (d,) = with_series_data(_sdrafts(API_SERIES), sconf)["series"]
    assert (
        not trend_offered("series", d) and not page_items({**_sdrafts(), "series": [d]})[0]["trend"]
    )
    assert not trend_offered("finding", FINDING) and not trend_offered("private_survey", PRIVATE)


def test_delegated_ok_writes_a_stat_series_and_finding(sconf):
    # 増え方の根拠（trend_note）の無い統計・系列は、カードに増え方の印が出ない：任せた確かめで入る。
    # 増え方の印が出ないので、印を付けても増え方は書かない（trend_offered）
    stat = {**PLAIN_STAT, "trend": "増加"}
    series = {**API_SERIES, "trend_note": ""}
    drafts = {**_sdrafts(series), "stats": [stat], "findings": [FINDING]}
    keys = _keys(drafts, sconf)
    assert set(keys) == {
        ("stat", stat["stat_id"]),
        ("finding", FINDING["finding_id"]),
        ("series", "work_rate"),
    }
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "read": True, "retr": True}
    res = merge_checks(drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER)
    assert res.skipped == res.unknown == res.rejected == []
    assert res.stats_added == [stat["stat_id"]] and res.findings_added == [FINDING["finding_id"]]
    assert res.series_added == ["work_rate"] and res.stats_ai == res.series_ai == []
    row = _stats(sconf)[stat["stat_id"]]
    assert (row["checked_by"], row["checked_at"], row["trend"], row["trend_note"]) == (
        DELEGATED_CHECKER,
        DAY,
        "",
        "",
    )
    srow = _series_file(sconf)[0]
    assert (srow["checked_by"], srow["checked_at"], srow["trend"]) == (DELEGATED_CHECKER, DAY, "")
    pts = parse_points(read_point_rows(sconf))
    assert srow["checked_sha"] == check_sha(series_from_draft(srow), pts, API_META) != ""
    assert _ssd_row(sconf, "work_rate")[:2] == (1, 0)  # owner_ok は通り、trend_ok は通らない
    (f,) = read_findings(sconf)
    assert (f.status, f.checked_by, f.checked_at, f.retraction_checked_at) == (
        "verified",
        DELEGATED_CHECKER,
        DAY,
        DAY,
    )
    assert f.verified_from == "full_text" and f.usable


def test_delegated_skips_owner_rows(sconf):
    # オーナーの統計・研究と、数が変わって確かめが外れたオーナーの系列（sha が今と違う）
    owner = {
        stat_key(TREND_STAT): {"v": "ok", "at": _at(), "trend": True},
        finding_key(FINDING): {"v": "ok", "at": _at(), "read": True, "retr": True},
    }
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT], "findings": [FINDING]}
    merge_checks({**drafts, "series": []}, owner, sconf)
    lapsed = _srow(API_SERIES, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha="old")
    _write_ledger(sconf, read_point_rows(sconf), [lapsed])
    assert _ssd_row(sconf, "work_rate")[:2] == (0, 0)
    before = _files(sconf)
    keys = _keys(drafts, sconf)
    for v in ("ok", "ng"):
        tap = {"v": v, "at": _at(DAY), "note": "違う", "trend": True, "read": True, "retr": True}
        res = merge_checks(
            drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER
        )
        # 増え方の印が出る行でも、オーナーの行はオーナーの行として断る
        assert res.skipped == [
            f"{TREND_STAT['stat_id']}：{OWNER_SKIP}",
            f"{FINDING['finding_id']}：{OWNER_SKIP}",
            f"work_rate：{OWNER_SKIP}",
        ]
        assert res.stats_added == res.findings_added == res.series_added == []
        assert res.rejected == res.series_held == res.series_unconfirmed == []
        assert _files(sconf) == before
    # オーナーは、確かめの外れた自分の行を押し直せる
    res = merge_checks(drafts, {keys[("series", "work_rate")]: {"v": "ok", "at": _at(DAY)}}, sconf)
    assert res.series_added == ["work_rate"] and _ssd_row(sconf, "work_rate")[0] == 1


def test_delegated_refuses_leads_short_and_senjin_but_not_trend_rows(sconf, sjconf, shconf):
    # 民間の調査・有料の論文は断る。増え方の印が出る統計・系列（台帳の AI の行）は断らない
    merge_checks({**_drafts(), "leads": []}, {}, sconf, accept_rest=True)
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT], "leads": [PRIVATE, PAID]}
    keys = _keys(drafts, sconf)
    tap = {
        "v": "ok",
        "at": _at(DAY),
        "trend": True,
        "read": True,
        "retr": True,
        "terms": True,
    }
    checks = {k: dict(tap) for k in keys.values()}
    res = merge_checks(drafts, checks, sconf, checker=DELEGATED_CHECKER)
    assert res.skipped == [
        "persol_growth：民間の調査・有料の論文はオーナーが確かめる",
        "paid-envy：民間の調査・有料の論文はオーナーが確かめる",
    ]
    assert res.stats_added == [TREND_STAT["stat_id"]] and res.series_added == ["work_rate"]
    assert res.findings_added == res.rejected == [] and res.series_held == []
    # 先人の行
    res = merge_checks(
        _sj_drafts(SENJIN), {senjin_key(SENJIN): _sj_tap()}, sjconf, checker=DELEGATED_CHECKER
    )
    assert res.skipped == ["SJ-a：短い言い方・先人は任せた確かめでは入れない"]
    assert res.senjin_added == [] and not (sjconf / "senjin.csv").exists()
    # 短い言い方（任せた確かめは short accept で入れる。ページの押しは入れない）
    short_before = _files(shconf, "short_lines.csv")
    res = _sh_merge(shconf, SHORT_FINDING, _sh_tap(), checker=DELEGATED_CHECKER)
    assert res.skipped == ["finding:FN-x：短い言い方・先人は任せた確かめでは入れない"]
    assert res.short_added == [] and _files(shconf, "short_lines.csv") == short_before


def test_delegated_finding_needs_read_and_retr(config_dir):
    drafts = {**_drafts(), "stats": [], "leads": []}
    for tap in ({}, {"read": True}, {"retr": True}):
        check = {finding_key(FINDING): {"v": "ok", "at": _at(DAY), **tap}}
        res = merge_checks(drafts, check, config_dir, checker=DELEGATED_CHECKER)
        assert res.skipped == [
            f"{FINDING['finding_id']}：本文の結果の節と、取り下げ・訂正を確かめた印が要る"
        ]
        assert res.findings_added == [] and not (config_dir / "findings.csv").exists()


def test_delegated_ng_holds_an_ai_series_and_downgrades_a_delegated_one(sconf):
    # Review Focus 2：台帳の AI の系列に「違う」→ 保留。メモは任せた確かめの言葉を足す
    key = _keys(_sdrafts(PLAIN_SERIES), sconf)[("series", "work_rate")]
    ng = {key: {"v": "ng", "at": _at(DAY), "note": "分類が違う"}}
    res = merge_checks(_sdrafts(PLAIN_SERIES), ng, sconf, checker=DELEGATED_CHECKER)
    assert res.series_held == ["work_rate"] and res.rejected == ["work_rate"]
    assert res.series_unconfirmed == [] and res.series_added == []
    row = _series_file(sconf)[0]
    assert (row["status"], row["checked_by"], row["checked_at"]) == (
        "保留",
        AI_CHECKER,
        "2026-11-01",
    )
    assert row["note"] == f"{DAY} {DELEGATED_CHECKER}が「違う」：分類が違う"
    # 任せた確かめの行に「違う」→ 保留にして、その確かめも外す（オーナーの行と同じ。I2）
    pts = parse_points(read_point_rows(sconf))
    sha = check_sha(series_from_draft(PLAIN_SERIES), pts, API_META)
    mine = _srow(
        PLAIN_SERIES, checked_by=DELEGATED_CHECKER, checked_at="2026-12-10", checked_sha=sha
    )
    _write_ledger(sconf, read_point_rows(sconf), [{**mine, "note": "前のメモ"}])
    assert _ssd_row(sconf, "work_rate")[0] == 1
    key = _keys(_sdrafts(PLAIN_SERIES), sconf)[("series", "work_rate")]
    res = merge_checks(
        _sdrafts(PLAIN_SERIES), {key: {"v": "ng", "at": _at(DAY)}}, sconf, checker=DELEGATED_CHECKER
    )
    assert res.series_held == res.series_unconfirmed == ["work_rate"]
    row = _series_file(sconf)[0]
    assert (row["status"], row["checked_by"], row["checked_at"], row["checked_sha"]) == (
        "保留",
        AI_CHECKER,
        DAY,
        "",
    )
    assert row["note"] == f"前のメモ ／ {DAY} {DELEGATED_CHECKER}が「違う」"
    assert _ssd_row(sconf, "work_rate")[:2] == (0, 0)


def test_accept_rest_keeps_delegated_rows(sconf):  # Review Focus 3
    drafts = {**_sdrafts(PLAIN_SERIES), "stats": [PLAIN_STAT], "findings": [FINDING]}
    tap = {"v": "ok", "at": _at(DAY), "read": True, "retr": True}
    keys = _keys(drafts, sconf)
    merge_checks(drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER)
    before = _files(sconf)
    # 次の AI の取り込み（下書きを直した）でも、任せた確かめの行は書き換えない
    edited = {
        **drafts,
        "stats": [{**PLAIN_STAT, "value": "50.1"}],
        "findings": [{**FINDING, "population_ja": "イギリスの成人6万人"}],
        "series": [{**PLAIN_SERIES, "label": "直した言い方"}],
    }
    res = merge_checks(edited, {}, sconf, accept_rest=True)
    assert res.stats_ai == res.findings_ai == res.series_ai == []
    assert res.series_owner_kept == ["work_rate"]
    assert _files(sconf) == before


def test_owner_ok_replaces_a_delegated_stat(sconf):  # Review Focus 3
    drafts = {**_sdrafts(PLAIN_SERIES), "stats": [PLAIN_STAT], "findings": [FINDING]}
    tap = {"v": "ok", "at": _at("2026-12-10"), "read": True, "retr": True}
    keys = _keys(drafts, sconf)
    merge_checks(drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER)
    assert _stats(sconf)[PLAIN_STAT["stat_id"]]["checked_by"] == DELEGATED_CHECKER
    later = {**tap, "at": _at(DAY)}
    res = merge_checks(drafts, {k: later for k in keys.values()}, sconf)
    assert res.stats_added == [PLAIN_STAT["stat_id"]] and res.series_added == ["work_rate"]
    assert res.findings_added == [FINDING["finding_id"]]
    row = _stats(sconf)[PLAIN_STAT["stat_id"]]
    assert (row["checked_by"], row["checked_at"]) == (HUMAN_CHECKER, DAY)
    (f,) = read_findings(sconf)
    assert (f.status, f.checked_by, f.checked_at) == ("verified", HUMAN_CHECKER, DAY)
    assert _series_file(sconf)[0]["checked_by"] == HUMAN_CHECKER


def test_merge_refuses_accept_rest_with_the_delegated_checker(config_dir):
    before = _files(config_dir)
    with pytest.raises(SourcesError, match="accept_rest"):
        merge_checks(_drafts(), {}, config_dir, accept_rest=True, checker=DELEGATED_CHECKER)
    assert _files(config_dir) == before
    with pytest.raises(SourcesError, match="確かめた人"):
        merge_checks(_drafts(), {}, config_dir, checker="誰か")


def _api_series(sid, code, label, **over):
    """API の系列の下書き（cdCat01 だけ違う。表の情報も同じ表）。"""
    return {
        **API_SERIES,
        "series_id": sid,
        "label": label,
        "selector": {"statsDataId": "0003000001", "cdCat01": code},
        "selector_names": {"cdCat01": f"区分：{code}"},
        **over,
    }


def _add_api_series(config_dir, item, **row):
    """台帳に系列を足す（2019〜2021 年に 10・11・12。表の情報 docs/estat/<series_id>.json も）。"""
    sid, code = item["series_id"], item["selector"]["cdCat01"]
    meta = {**API_META, "chosen": [{"class": "区分", "item": "計", "code": code, "unit": ""}]}
    path = config_dir.parent / "docs" / "estat" / f"{sid}.json"
    path.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    pts = [_prow(sid, y, v) for y, v in (("2019", "10"), ("2020", "11"), ("2021", "12"))]
    rows = read_series_rows(config_dir) + [_srow(item, **row)]
    _write_ledger(config_dir, read_point_rows(config_dir) + pts, rows)


def _cli_opts(config_dir, tmp_path, todo, drafts):
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config_dir / "sources.yaml")
    settings = config_dir / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    t, d = tmp_path / "todo.json", tmp_path / "drafts.json"
    t.write_text(json.dumps(todo, ensure_ascii=False), "utf-8")
    d.write_text(json.dumps(drafts, ensure_ascii=False), "utf-8")
    return ["--drafts", str(d), "--todo", str(t), "--settings", str(settings)]


def _page_items_cli(opts, tmp_path):
    listed = tmp_path / "items.json"
    args = ["sources", "page", *opts, "--out", str(tmp_path / "page.html"), "--items", str(listed)]
    r = CliRunner().invoke(app, args)
    assert r.exit_code == 0, r.output
    return {(x["kind"], x["id"]): x for x in json.loads(listed.read_text("utf-8"))}


def _merge_cli(opts, tmp_path, checks, *extra):
    path = tmp_path / "checks.json"
    path.write_text(json.dumps(checks, ensure_ascii=False), "utf-8")
    return CliRunner().invoke(app, ["sources", "merge", *opts, "--from", str(path), *extra])


def _unchecked(config_dir, keys, finding_ids):
    """SSD に入れ直して、keys（統計・系列の記号）と研究を読む回の、まだ確かめていない行。"""
    conn = connect(config_dir.parent / "ssd")
    load_stats(conn, config_dir / "stats.csv")
    load_series(conn, config_dir, config_dir.parent / "docs" / "estat")
    build_findings(conn, read_findings(config_dir))
    stats = {k: d for k in keys if (d := resolve_key(conn, k)[0]) is not None}
    segs = [{"seg_id": f"s{i}", "kind": "stat", "visual": {"ref": k}} for i, k in enumerate(keys)]
    segs.append({"seg_id": "f", "kind": "narration", "text": "", "findings": finding_ids})
    data = SimpleNamespace(stats=stats, findings=load_findings(conn, finding_ids))
    script = {"chapters": [{"chapter_id": "ch1", "segments": segs}]}
    got = unchecked_parts(_episode(script, data))
    return got["stats"], got["series"], got["findings"]


def test_owner_page_after_delegation_shows_only_undecided_stats(sconf, tmp_path):
    # Review Focus 5（回で使った行の確かめ。sources todo → ページ → 任せた確かめ → オーナー）。
    # 民間の調査・有料の論文は todo のページに出ない（todo_drafts の leads は空。押しの断りは
    # test_delegated_refuses_leads_short_senjin_and_trend_rows）
    held = _api_series("held_rate", "002", "保留にする系列の割合", **NO_TREND)
    trend = _api_series("trend_rate", "003", "増え方のある系列の割合")  # 下書きに増え方
    owner = _api_series("owner_rate", "004", "オーナーの系列の割合")
    _add_api_series(sconf, held, checked_by=AI_CHECKER, checked_at="2026-11-01")
    _add_api_series(sconf, trend, checked_by=AI_CHECKER, checked_at="2026-11-01")
    # オーナーが確かめたあとで数が変わった系列（sha が今と違う）
    _add_api_series(
        sconf, owner, checked_by=HUMAN_CHECKER, checked_at="2026-11-01", checked_sha="o"
    )
    drafts = {
        "made": "2026-12-10",
        "stats": [PLAIN_STAT, TREND_STAT],
        "findings": [FINDING],
        "leads": [PRIVATE],
        "series": [PLAIN_SERIES, held, trend, owner],
    }
    merge_checks({**drafts, "series": [], "leads": []}, {}, sconf, accept_rest=True)  # AI の行
    sids = ["work_rate", "held_rate", "trend_rate", "owner_rate"]
    stat_ids = [PLAIN_STAT["stat_id"], TREND_STAT["stat_id"]]
    fid = FINDING["finding_id"]
    keys = [
        *stat_ids,
        "work_rate@2021",
        "held_rate@2021",
        "trend_rate@2019~2021",
        "owner_rate@2021",
    ]
    todo = {
        "episode_id": "E20261211-01",
        "made": "2026-12-11",
        "stats": stat_ids,
        "series": sids,
        "keys": {sid: [k] for sid, k in zip(sids, keys[2:], strict=True)},
        "findings": [fid],
        "facts": [],
    }
    assert _unchecked(sconf, keys, [fid]) == (stat_ids, sids, [fid])
    opts = _cli_opts(sconf, tmp_path, todo, drafts)
    items = _page_items_cli(opts, tmp_path)
    assert set(items) == {("stat", x) for x in stat_ids} | {("series", x) for x in sids} | {
        ("finding", fid)
    }
    offered = {key for key, x in items.items() if x.get("trend")}
    assert offered == {("stat", TREND_STAT["stat_id"]), ("series", "trend_rate"),
                       ("series", "owner_rate")}  # fmt: skip
    # ページ（--items）の鍵と、取り込みが同じ todo から作り直す鍵は同じ（増え方の行も）
    merged = todo_drafts(collect_drafts([tmp_path / "drafts.json"]), todo, sconf)
    assert {key: x["k"] for key, x in items.items()} == {
        (it["kind"], it["id"]): it["k"] for it in page_items(merged)
    }

    # ア 任せた確かめ：系列の 1 つは「違う」、ほかは「合っている」（増え方にも印を付けた）
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "read": True, "retr": True}
    delegated = {x["k"]: dict(tap) for x in items.values()}
    delegated[items[("series", "held_rate")]["k"]] = {"v": "ng", "at": _at(DAY), "note": "区分違い"}
    r = _merge_cli(opts, tmp_path, delegated, "--delegated")
    assert r.exit_code == 0, r.output
    out = r.output
    assert out.startswith(f"任せた確かめ（{DELEGATED_CHECKER}）として入れました\n")
    assert "任せた確かめで確かめた行：統計 2・研究 1・統計の系列 2" in out
    assert f"  任せた確かめで確かめた統計：{PLAIN_STAT['stat_id']}、{TREND_STAT['stat_id']}" in out
    assert f"  任せた確かめで確かめた研究：{fid}" in out
    assert "  任せた確かめで確かめた統計の系列：work_rate、trend_rate" in out
    assert f"入れなかった：owner_rate：{OWNER_SKIP}" in out
    assert "held_rate：「違う」が押されたので保留にした" in out
    # 増え方も入れた行（統計と系列）を、オーナーが見られる
    assert f"増え方も入れた（任せた確かめ）：{TREND_STAT['stat_id']}、trend_rate" in out
    assert "下書きに無い結果" not in out  # 増え方の行の押しも、断りとして読んだ（鍵が合う）
    series = {r["series_id"]: r for r in _series_file(sconf)}
    assert series["work_rate"]["checked_by"] == DELEGATED_CHECKER
    assert (series["held_rate"]["status"], series["held_rate"]["checked_by"]) == (
        "保留",
        AI_CHECKER,
    )
    # 増え方に印を付けた増え方のある行は、任せた確かめでも増え方ごと入る
    assert (series["trend_rate"]["checked_by"], series["trend_rate"]["trend"]) == (
        DELEGATED_CHECKER,
        "増加",
    )
    assert series["owner_rate"]["checked_sha"] == "o"
    row = _stats(sconf)[TREND_STAT["stat_id"]]
    assert (row["checked_by"], row["trend"]) == (DELEGATED_CHECKER, "増加")
    assert _unchecked(sconf, keys, [fid]) == ([], ["owner_rate"], [])

    # イ 同じ todo から作り直したオーナーのページ：決まった行（任せた確かめの行・保留）は出ない
    owner_items = _page_items_cli(opts, tmp_path)
    assert set(owner_items) == {("series", "owner_rate")}
    assert all(owner_items[key]["k"] == items[key]["k"] for key in owner_items)

    # ウ オーナーが残りを押して（増え方にも印）、--delegated なしで取り込む
    pressed = {x["k"]: {"v": "ok", "at": _at(DAY), "trend": True} for x in owner_items.values()}
    r = _merge_cli(opts, tmp_path, pressed)
    assert r.exit_code == 0, r.output
    assert "人が確かめた行：統計 0・研究 0・統計の系列 1" in r.output
    series = {r["series_id"]: r for r in _series_file(sconf)}
    assert series["owner_rate"]["checked_by"] == HUMAN_CHECKER
    assert series["work_rate"]["checked_by"] == DELEGATED_CHECKER  # 任せた確かめの行はそのまま
    assert _unchecked(sconf, keys, [fid]) == ([], [], [])
    assert series["trend_rate"]["checked_by"] == DELEGATED_CHECKER  # 任せた確かめの増え方もそのまま
    assert [_ssd_row(sconf, sid)[:2] for sid in sids] == [(1, 0), (0, 0), (1, 1), (1, 1)]


def test_delegated_press_never_reports_a_lost_trend(sconf):
    # つないだ境の系列で、増え方の根拠（trend_note）が無いのでカードに増え方の印が出ない。任せた
    # 確かめがつないだ境に印を付けずに「合っている」：つながずに入れる。増え方はもともと書かない
    # ので、「増え方も入れなかった」とは言わない
    _joined_ledger(sconf)
    item = {**JOINED, "trend_note": ""}
    key = _keys(_sdrafts(item), sconf)[("series", "work_rate")]
    tap = {"v": "ok", "at": _at(DAY), "trend": True}
    res = merge_checks(_sdrafts(item), {key: tap}, sconf, checker=DELEGATED_CHECKER)
    assert res.series_added == ["work_rate"] and res.series_joins_dropped == ["work_rate"]
    assert res.series_trend_dropped == []
    row = _series_file(sconf)[0]
    assert (row["checked_by"], row["joins"], row["trend"]) == (DELEGATED_CHECKER, "", "")


def test_delegated_trend_tick_keeps_the_trend_on_stats_and_series(sconf):
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT]}
    keys = _keys(drafts, sconf)
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "read": True, "retr": True}
    res = merge_checks(drafts, {k: dict(tap) for k in keys.values()}, sconf,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.skipped == [] and res.series_trend_dropped == []
    row = _stats(sconf)[TREND_STAT["stat_id"]]
    assert (row["checked_by"], row["trend"], row["trend_note"]) == (
        DELEGATED_CHECKER,
        TREND_STAT["trend"],
        TREND_STAT["trend_note"],
    )
    srow = _series_file(sconf)[0]
    assert srow["checked_by"] == DELEGATED_CHECKER and srow["checked_sha"]
    assert (srow["trend"], srow["trend_from"], srow["trend_to"], srow["trend_note"]) == (
        API_SERIES["trend"],
        API_SERIES["trend_from"],
        API_SERIES["trend_to"],
        API_SERIES["trend_note"],
    )
    assert _ssd_row(sconf, "work_rate")[:2] == (1, 1)  # owner_ok も trend_ok も通る


def test_delegated_merge_lists_the_rows_it_wrote_with_a_trend(sconf):
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT]}
    keys = _keys(drafts, sconf)
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "read": True, "retr": True}
    res = merge_checks(drafts, {k: dict(tap) for k in keys.values()}, sconf,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert sorted(res.trend_delegated) == sorted([TREND_STAT["stat_id"], "work_rate"])
    # 増え方の印が無ければ、載らない
    other = {"v": "ok", "at": _at(DAY), "read": True, "retr": True}
    res = merge_checks(drafts, {k: dict(other) for k in keys.values()}, sconf,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.trend_delegated == []


def test_delegated_ok_without_trend_tick_clears_the_trend(sconf):
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT]}
    keys = _keys(drafts, sconf)
    tap = {"v": "ok", "at": _at(DAY), "read": True, "retr": True}
    res = merge_checks(drafts, {k: dict(tap) for k in keys.values()}, sconf,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.skipped == []
    row = _stats(sconf)[TREND_STAT["stat_id"]]
    assert (row["checked_by"], row["trend"], row["trend_note"]) == (DELEGATED_CHECKER, "", "")
    srow = _series_file(sconf)[0]
    assert srow["checked_by"] == DELEGATED_CHECKER
    assert [srow[c] for c in ("trend", "trend_from", "trend_to", "trend_note")] == [""] * 4
    assert _ssd_row(sconf, "work_rate")[:2] == (1, 0)


def test_delegated_trend_on_unoffered_stat_is_not_written(sconf):
    stat = {**TREND_STAT, "trend_note": ""}  # 根拠が無い：増え方の印が出ない
    drafts = {**_sdrafts(), "stats": [stat]}
    keys = _keys(drafts, sconf)
    tap = {"v": "ok", "at": _at(DAY), "trend": True}
    res = merge_checks(drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER)
    assert res.skipped == [] and res.stats_added == [stat["stat_id"]]
    row = _stats(sconf)[stat["stat_id"]]
    assert (row["checked_by"], row["trend"], row["trend_note"]) == (DELEGATED_CHECKER, "", "")


def test_delegated_trend_dropped_when_joins_unticked_is_reported(sconf):
    _joined_ledger(sconf)
    key = _skey(sconf, JOINED)
    res = merge_checks(_sdrafts(JOINED), {key: {"v": "ok", "at": _at(DAY), "trend": True}},
                       sconf, checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.series_added == ["work_rate"] and res.series_joins_dropped == ["work_rate"]
    assert res.series_trend_dropped == ["work_rate"]
    row = _series_file(sconf)[0]
    assert (row["checked_by"], row["joins"], row["trend"], row["trend_from"]) == (
        DELEGATED_CHECKER, "", "", "",
    )  # fmt: skip
    # つないだ境に印を付ければ、増え方も入る
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "joins": True}
    res = merge_checks(_sdrafts(JOINED), {key: tap}, sconf, checker=DELEGATED_CHECKER)
    assert res.series_trend_dropped == [] and _series_file(sconf)[0]["trend"] == "増加"


def test_owner_page_drops_trend_rows_the_delegated_check_decided(sconf):
    drafts = {**_sdrafts(API_SERIES), "stats": [TREND_STAT]}
    merge_checks(drafts, {}, sconf, accept_rest=True)  # AI の行
    keys = _keys(drafts, sconf)
    todo = {
        "episode_id": "E20261212-01",
        "made": "2026-12-12",
        "stats": [TREND_STAT["stat_id"]],
        "series": ["work_rate"],
        "keys": {"work_rate": ["work_rate@2021"]},
        "findings": [],
        "facts": [],
    }
    before = todo_drafts(drafts, todo, sconf, undecided_only=True)
    assert [d["stat_id"] for d in before["stats"]] == [TREND_STAT["stat_id"]]
    assert [d["series_id"] for d in before["series"]] == ["work_rate"]
    tap = {"v": "ok", "at": _at(DAY), "trend": True, "read": True, "retr": True}
    merge_checks(drafts, {k: dict(tap) for k in keys.values()}, sconf, checker=DELEGATED_CHECKER)
    after = todo_drafts(drafts, todo, sconf, undecided_only=True)
    assert after["stats"] == [] and after["series"] == []


# --- 任せた確かめの行に「違う」：統計は保留、研究は下書きに戻す（最終見直し C1・M3・I2・T2） ---

from koten.plan.storyline import _stat_cands  # noqa: E402

HELD_SKIP = "保留・下書きに戻った行は任せた確かめでは入れない（オーナーが確かめる）"
FIX_SKIP = "任せた確かめでは直さない（違うを押し、下書きを直してから確かめ直す）"


def _findings_file(config_dir):
    with (config_dir / "findings.csv").open(encoding="utf-8") as f:
        return {r["finding_id"]: r for r in csv.DictReader(f)}


def _delegate(config_dir, drafts, day="2026-12-10"):
    """drafts の行を、任せた確かめの「合っている」で入れる。押した鍵を返す。"""
    keys = _keys(drafts, config_dir)
    tap = {"v": "ok", "at": _at(day), "read": True, "retr": True}
    res = merge_checks(drafts, {k: tap for k in keys.values()}, config_dir,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.skipped == [], res.skipped
    return keys


def _offered(config_dir):
    conn = connect(config_dir.parent / "ssd")
    load_stats(conn, config_dir / "stats.csv")
    cands = _stat_cands(conn, ["仕事の量"], floor=2000, recent=set(), blocked={})
    return conn, {c.source_id for c in cands}


def test_owner_ng_holds_a_delegated_stat_and_an_owner_ok_releases_it(sconf):
    sid = PLAIN_STAT["stat_id"]
    drafts = {**_sdrafts(), "stats": [PLAIN_STAT]}
    key = _delegate(sconf, drafts)[("stat", sid)]
    before = _stats(sconf)[sid]
    assert before["checked_by"] == DELEGATED_CHECKER and sid in _offered(sconf)[1]
    ng = {key: {"v": "ng", "at": _at(DAY), "note": "年が違う"}}
    res = merge_checks(drafts, ng, sconf)
    assert res.stats_held == [sid] and res.rejected == [sid]
    assert res.stats_added == res.stats_removed == res.findings_reopened == []
    row = _stats(sconf)[sid]
    marks = ("status", "checked_by", "checked_at", "trend", "trend_note", "note")
    assert tuple(row[c] for c in marks) == (
        "保留",
        AI_CHECKER,
        DAY,
        "",
        "",
        f"{DAY} {HUMAN_CHECKER}が「違う」：年が違う",
    )
    assert {c: v for c, v in row.items() if c not in marks} == {
        c: v for c, v in before.items() if c not in marks
    }  # ほかの欄はそのまま
    conn, offered = _offered(sconf)
    assert sid not in offered  # 企画は保留の統計を出さない
    assert resolve_key(conn, sid) == (None, "保留になった（台本では使わない）")
    # オーナーが同じカードで「合っている」を押せば、保留が外れてオーナーの行になる
    res = merge_checks(drafts, {key: {"v": "ok", "at": _at(DAY)}}, sconf)
    assert res.stats_added == [sid] and res.stats_held == []
    row = _stats(sconf)[sid]
    assert (row["status"], row["checked_by"], row["checked_at"]) == ("", HUMAN_CHECKER, DAY)
    assert sid in _offered(sconf)[1]


def test_owner_ng_reopens_a_delegated_finding(sconf):
    fid = FINDING["finding_id"]
    drafts = {**_sdrafts(), "findings": [FINDING]}
    key = _delegate(sconf, drafts)[("finding", fid)]
    before = _findings_file(sconf)[fid]
    assert (before["status"], before["checked_by"]) == ("verified", DELEGATED_CHECKER)
    res = merge_checks(drafts, {key: {"v": "ng", "at": _at(DAY), "note": "人数が違う"}}, sconf)
    assert res.findings_reopened == [fid] and res.rejected == [fid]
    assert res.findings_added == res.stats_held == []
    row = _findings_file(sconf)[fid]
    marks = ("status", "checked_by", "checked_at", "note")
    assert tuple(row[c] for c in marks) == (
        "draft",
        AI_CHECKER,
        DAY,
        f"{DAY} {HUMAN_CHECKER}が「違う」：人数が違う",
    )
    assert {c: v for c, v in row.items() if c not in marks} == {
        c: v for c, v in before.items() if c not in marks
    }
    (f,) = read_findings(sconf)
    assert f.status == "draft" and not f.usable
    # オーナーの「合っている」で、オーナーの行に戻せる
    tap = {"v": "ok", "at": _at(DAY), "read": True, "retr": True}
    res = merge_checks(drafts, {key: tap}, sconf)
    assert res.findings_added == [fid]
    (f,) = read_findings(sconf)
    assert (f.status, f.checked_by, f.usable) == ("verified", HUMAN_CHECKER, True)


@pytest.mark.parametrize("ng_note", ["人数が違う", "違" * 200], ids=["short", "long"])
def test_owner_ng_on_a_delegated_finding_with_a_long_note_still_reopens_it(sconf, ng_note):
    # 台帳のメモが長くても（NOTE_MAX 近く）、オーナーの「違う」で取り込みが止まらない
    fid = FINDING["finding_id"]
    drafts = {**_sdrafts(), "findings": [FINDING]}
    keys = _keys(drafts, sconf)
    old_note = "前" * 190
    tap = {"v": "ok", "at": _at(DAY), "read": True, "retr": True, "note": old_note}
    merge_checks(drafts, {keys[("finding", fid)]: tap}, sconf, checker=DELEGATED_CHECKER)
    assert _findings_file(sconf)[fid]["note"] == old_note
    ng = {"v": "ng", "at": _at(DAY), "note": ng_note}
    res = merge_checks(drafts, {keys[("finding", fid)]: ng}, sconf)
    assert res.findings_reopened == [fid]
    note = _findings_file(sconf)[fid]["note"]
    assert len(note) <= NOTE_MAX
    mark = f"{DAY} {HUMAN_CHECKER}が「違う」：{ng_note}"
    if len(mark) < NOTE_MAX // 2:  # 押した印は全部残し、前のメモは頭から入るだけ
        assert note.startswith("前") and note.endswith(mark)
    else:  # 押した印だけで NOTE_MAX を超える：印の頭から NOTE_MAX まで
        assert note == mark[:NOTE_MAX]
    (f,) = read_findings(sconf)
    assert f.status == "draft" and not f.usable


def test_delegated_ng_on_its_own_rows_marks_them_with_the_delegated_name(sconf):
    sid, fid = PLAIN_STAT["stat_id"], FINDING["finding_id"]
    drafts = {**_sdrafts(), "stats": [PLAIN_STAT], "findings": [FINDING]}
    keys = _delegate(sconf, drafts)
    ng = {k: {"v": "ng", "at": _at(DAY)} for k in keys.values()}
    res = merge_checks(drafts, ng, sconf, checker=DELEGATED_CHECKER)
    assert res.stats_held == [sid] and res.findings_reopened == [fid] and res.skipped == []
    mark = f"{DAY} {DELEGATED_CHECKER}が「違う」"
    row = _stats(sconf)[sid]
    assert (row["status"], row["checked_by"], row["note"]) == ("保留", AI_CHECKER, mark)
    frow = _findings_file(sconf)[fid]
    assert (frow["status"], frow["checked_by"], frow["note"]) == ("draft", AI_CHECKER, mark)


def test_ng_on_ai_and_owner_stats_writes_nothing(sconf):
    drafts = {**_sdrafts(), "stats": [PLAIN_STAT], "findings": [FINDING]}
    merge_checks(drafts, {}, sconf, accept_rest=True)  # AI の行
    keys = _keys(drafts, sconf)
    before = _files(sconf)
    ng = {k: {"v": "ng", "at": _at(DAY), "note": "違う"} for k in keys.values()}
    res = merge_checks(drafts, ng, sconf)
    assert res.stats_held == res.findings_reopened == [] and len(res.rejected) == 2
    assert _files(sconf) == before
    # オーナーの行も、オーナーの「違う」では書き換えない（今までどおり）
    tap = {"v": "ok", "at": _at("2026-12-10"), "read": True, "retr": True}
    merge_checks(drafts, {k: tap for k in keys.values()}, sconf)
    before = _files(sconf)
    res = merge_checks(drafts, ng, sconf)
    assert res.stats_held == res.findings_reopened == [] and _files(sconf) == before


def test_delegated_refuses_held_stats_series_and_reopened_findings(sconf):
    # 任せた確かめの「違う」で保留にした統計と下書きに戻した研究、保留の系列（AI の行）
    drafts = {**_sdrafts(PLAIN_SERIES), "stats": [PLAIN_STAT], "findings": [FINDING]}
    keys = _keys(drafts, sconf)
    stat_find = [keys[("stat", PLAIN_STAT["stat_id"])], keys[("finding", FINDING["finding_id"])]]
    _delegate(sconf, {**drafts, "series": []})
    ng = {k: {"v": "ng", "at": _at("2026-12-10")} for k in stat_find}
    merge_checks(drafts, ng, sconf, checker=DELEGATED_CHECKER)
    held = _srow(PLAIN_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01", status="保留")
    _write_ledger(sconf, read_point_rows(sconf), [held])
    keys = _keys(drafts, sconf)
    before = _files(sconf)
    for v in ("ok", "ng"):
        tap = {"v": v, "at": _at(DAY), "read": True, "retr": True}
        res = merge_checks(
            drafts, {k: tap for k in keys.values()}, sconf, checker=DELEGATED_CHECKER
        )
        assert res.skipped == [
            f"{PLAIN_STAT['stat_id']}：{HELD_SKIP}",
            f"{FINDING['finding_id']}：{HELD_SKIP}",
            f"work_rate：{HELD_SKIP}",
        ]
        assert res.stats_added == res.findings_added == res.series_added == []
        assert res.rejected == res.stats_held == res.series_held == []
        assert _files(sconf) == before


def test_delegated_press_never_applies_its_own_edits(sconf):
    drafts = {**_sdrafts(PLAIN_SERIES), "stats": [PLAIN_STAT], "findings": [FINDING]}
    keys = _keys(drafts, sconf)
    k_stat, k_find, k_series = (
        keys[("stat", PLAIN_STAT["stat_id"])],
        keys[("finding", FINDING["finding_id"])],
        keys[("series", "work_rate")],
    )
    tap = {"v": "ok", "at": _at(DAY), "read": True, "retr": True}
    edits = {
        k_stat: {**tap, "fix": {"value": "50.1"}},
        k_find: {**tap, "fix": {"population_ja": "イギリスの成人6万人"}},
        k_series: {**tap, "fix": {"label": "直した言い方"}},
    }
    before = _files(sconf)
    res = merge_checks(drafts, edits, sconf, checker=DELEGATED_CHECKER)
    assert res.skipped == [
        f"{PLAIN_STAT['stat_id']}：{FIX_SKIP}",
        f"{FINDING['finding_id']}：{FIX_SKIP}",
        f"work_rate：{FIX_SKIP}",
    ]
    assert res.stats_added == res.findings_added == res.series_added == []
    assert _files(sconf) == before
    # 下書きと同じ文の fix は直しではない（入る）
    same = {
        k_stat: {**tap, "fix": {"value": PLAIN_STAT["value"], "label": ""}},
        k_find: {**tap, "fix": {"population_ja": f" {FINDING['population_ja']} "}},
        k_series: {**tap, "fix": {"label": PLAIN_SERIES["label"]}},
    }
    res = merge_checks(drafts, same, sconf, checker=DELEGATED_CHECKER)
    assert res.skipped == [] and res.series_added == ["work_rate"]
    assert res.stats_added == [PLAIN_STAT["stat_id"]]
    assert res.findings_added == [FINDING["finding_id"]]
    # オーナーの押しは、直した文で入る（今までどおり）
    res = merge_checks(drafts, edits, sconf)
    assert res.skipped == [] and res.series_added == ["work_rate"]
    assert _stats(sconf)[PLAIN_STAT["stat_id"]]["value"] == "50.1"
    (f,) = read_findings(sconf)
    assert f.population_ja == "イギリスの成人6万人" and f.checked_by == HUMAN_CHECKER
    assert _series_file(sconf)[0]["label"] == "直した言い方"


def test_delegated_ok_never_removes_an_owner_stat(config_dir):
    owner_old = {**PLAIN_STAT, "stat_id": "owner_old"}
    merge_checks({**_sdrafts(), "stats": [owner_old]},
                 {stat_key(owner_old): {"v": "ok", "at": _at()}}, config_dir)  # fmt: skip
    assert _stats(config_dir)["owner_old"]["checked_by"] == HUMAN_CHECKER
    new = {**PLAIN_STAT, "stat_id": "new_one", "replaces": " owner_old "}
    before = _files(config_dir)
    tap = {"v": "ok", "at": _at(DAY)}
    res = merge_checks({**_sdrafts(), "stats": [new]}, {stat_key(new): tap}, config_dir,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.skipped == [f"new_one：{OWNER_SKIP}（置き換える元の owner_old）"]
    assert res.stats_added == res.stats_removed == [] and _files(config_dir) == before
    # 置き換える元が AI の行（確かめた人の無い行）なら、任せた確かめでも外せる
    other = {**new, "replaces": "rodo_r7_amount"}
    res = merge_checks({**_sdrafts(), "stats": [other]}, {stat_key(other): tap}, config_dir,
                       checker=DELEGATED_CHECKER)  # fmt: skip
    assert res.stats_added == ["new_one"] and res.stats_removed == ["rodo_r7_amount"]
    assert "owner_old" in _stats(config_dir)


def test_cli_says_which_delegated_rows_it_held_and_reopened(sconf, tmp_path):
    sid, fid = PLAIN_STAT["stat_id"], FINDING["finding_id"]
    drafts = {**_sdrafts(), "stats": [PLAIN_STAT], "findings": [FINDING]}
    keys = _delegate(sconf, drafts)
    path, checks = tmp_path / "drafts.json", tmp_path / "checks.json"
    path.write_text(json.dumps(drafts, ensure_ascii=False), "utf-8")
    checks.write_text(json.dumps({k: {"v": "ng", "at": _at(DAY)} for k in keys.values()}), "utf-8")
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", sconf / "sources.yaml")
    settings = sconf / "s.toml"
    settings.write_text("[paths]\n", "utf-8")
    args = ["sources", "merge", "--drafts", str(path), "--from", str(checks)]
    r = CliRunner().invoke(app, [*args, "--settings", str(settings)])
    assert r.exit_code == 0, r.output
    assert f"保留にした統計（任せた確かめを外した）：{sid}\n" in r.output
    assert f"下書きに戻した研究（任せた確かめを外した）：{fid}\n" in r.output
    assert "uv run koten db init" in r.output and "uv run koten findings build" in r.output


def test_read_lines_trend_ok_needs_a_checked_row(monkeypatch):
    # カードの「回で読む文」の答えも、SSD（load_series）と同じに、増え方はオーナーか任せた確かめの
    # 行だけ（M2）
    from dataclasses import replace as _replace

    from koten.sources import check as check_mod

    seen = []
    real = check_mod.series_entry

    def spy(key, s, points, **flags):
        seen.append(flags)
        return real(key, s, points, **flags)

    monkeypatch.setattr(check_mod, "series_entry", spy)
    pts = parse_points([_prow(period=y, value=v) for y, v in (("2019", "10"), ("2020", "11"),
                                                               ("2021", "12"))])  # fmt: skip
    got = {}
    for by in (HUMAN_CHECKER, DELEGATED_CHECKER):
        s = _replace(series_from_draft(API_SERIES), checked_by=by)
        s = _replace(s, checked_sha=check_sha(s, pts, API_META))
        seen.clear()
        check_mod._read_lines({"keys": ["work_rate@2019~2021"], "meta": API_META}, s, pts)
        (flags,) = seen
        got[by] = (flags["owner_ok"], flags["trend_ok"])
    assert got == {HUMAN_CHECKER: (True, True), DELEGATED_CHECKER: (True, True)}
