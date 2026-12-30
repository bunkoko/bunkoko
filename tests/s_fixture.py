"""形式 S のテスト用：研究の台帳の行と、的の一覧（config/coping_targets.yaml）と、統計（系列の
台帳と stats.csv の行）の試しのデータ。

tests/test_targets.py・tests/test_storyline.py が使い、段2 のほかの task（物語・形式 S の企画）の
テストも import して足す。研究と的の文・系列と数は試しのもの（実の台帳・実の一覧の文ではない）。
"""

from __future__ import annotations

import csv
import shutil
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT, Settings, load_settings
from koten.db import AI_CHECKER, HUMAN_CHECKER, STATS_COLUMNS, connect, load_series, load_stats
from koten.findings import COLUMNS, FINDINGS_FILE, build_findings, read_findings
from koten.plan.targets import TARGETS_FILE, Question, Target, Tested, target_sha
from koten.sayings import write_sayings
from koten.senjin import SENJIN_COLUMNS, SENJIN_FILE
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    check_sha,
    meta_dir_for,
    parse_points,
    parse_series,
)
from tests.m4_corpus import WORKS, build, insert_worries
from tests.stat_keys_fixture import point_row, series_row

# tests/test_findings.py の GOOD と同じ形（人が本文で確かめた、台本で使える行）。
# 研究の行はこれを元に作る
_GOOD = {
    "finding_id": "FN-test-1",
    "themes": "仕事の量",
    "claim_ja": "",
    "limits_ja": "ヨーロッパの働く人を調べたもので、日本の働く人にも当てはまるかは分かっていません",
    "effect_ja": "小さい",
    "design": "survey",
    "use": "association",
    "approach": "",
    "target": "t_after",
    "population_ja": "ヨーロッパの会社員300人",
    "country": "DE",
    "affiliation_ja": "テスト大学",
    "authors_ja": "",
    "authors": "Doe, J.; Roe, R.",
    "year": "2019",
    "title": "Detachment from work after hours",
    "journal": "Journal of Examples",
    "volume": "12",
    "issue": "3",
    "pages": "45-67",
    "doi": "",  # write_findings が、行ごとに別の論文の DOI を入れる
    "url": "",
    "license": "COPYRIGHTED",
    "replication": "mixed",
    "replication_note": "後のメタ分析では効果はまちまち",
    "retraction_checked_at": "2026-11-05",
    "verified_from": "full_text",
    "checked_by": "オーナー",
    "checked_at": "2026-11-05",
    "status": "verified",
    "note": "",
}
# FN-s-why の一文にだけある言葉（除外の言葉に入れると、なぜの研究だけが使えなくなる）
WHY_WORD = "持ち帰り"
S_FINDINGS = [
    {
        **_GOOD,
        "finding_id": "FN-s-why",
        "claim_ja": "仕事の量が多いと感じている人ほど、仕事の気がかりを家に"
        f"{WHY_WORD}やすい傾向がありました",
    },
    {
        **_GOOD,
        "finding_id": "FN-s-try",
        "themes": "仕事の量;時間・忙しさ",
        "design": "experiment",
        "use": "intervention",
        "approach": "mindset",
        "claim_ja": "仕事のあとに仕事でないことへ頭を向けるよう伝えた組は、伝えなかった組より、"
        "夜に仕事を考える時間がやや短くなりました",
        "population_ja": "ドイツの会社員120人",
        "title": "A short experiment on switching off",
    },
    {
        **_GOOD,
        "finding_id": "FN-s-study1",
        "claim_ja": "仕事のあとに仕事のメールを読む人ほど、仕事から気持ちを離しにくい"
        "傾向がありました",
    },
    {
        **_GOOD,
        "finding_id": "FN-s-study2",
        "design": "longitudinal",
        "claim_ja": "終わっていない仕事が多い週ほど、週末に仕事から気持ちを離しにくい"
        "傾向がありました",
    },
    {
        **_GOOD,
        "finding_id": "FN-s-study3",
        "design": "meta_analysis",
        "claim_ja": "仕事から気持ちを離せている人ほど、疲れを感じにくい傾向がありました",
    },
    {
        **_GOOD,
        "finding_id": "FN-s-free",
        "themes": "職場の人間関係",
        "target": "",
        "claim_ja": "同僚と話す時間が長い人ほど、仕事に満足しやすい傾向がありました",
    },
]

# 問いの言い回し（1 つ目は設計 §6.12 の例）
QUESTIONS = [
    {
        "first": "仕事の重さは、働いている時間の中だけで終わるのか",
        "second": "終わらないなら、何ができるのか",
    },
    {
        "first": "仕事の気がかりを、家まで連れて帰っていないか",
        "second": "連れて帰るなら、何ができるのか",
    },
    {
        "first": "仕事を終えたあとの時間は、誰のものなのか",
        "second": "自分の時間に戻すには、何ができるのか",
    },
]
TRY_TEXT = (
    "仕事が終わったあと、仕事の作業ややりとりをしない時間を決め、その時間に仕事の嫌なことが"
    "浮かんだら、仕事でないこと（趣味など）に頭を向ける"
)
PROPOSAL = {
    "why": "FN-s-why",
    "untested": "仕事が終わったあと、仕事の作業ややりとりをしない時間を決める",
    "tested": [{"finding": "FN-s-try", "text": TRY_TEXT}],
}
# 確かめ方の形（1 つ目は設計 §6.12 の例）
FORMS = [
    "提案を試した日と、試さない日で、{howto_note}を一言ずつ書いて比べてほしい",
    "試した日の終わりに、{howto_note}を一言だけ書き留めてほしい",
    "提案を試した日と試さない日の{howto_note}を、短く書き残してほしい",
]
T_AFTER = {
    "id": "t_after",
    "target": "仕事が終わっても、仕事のことから気持ちが離れない",
    "themes": ["仕事の量", "時間・忙しさ"],
    "study_heading": "今の働く人では",
    "questions": QUESTIONS,
    "answer": "仕事は終わらなくても、仕事の終わりは決められる",
    "proposal": PROPOSAL,
    "howto_note": "夜に仕事のことを考えていた時間",
}
T_OTHER = {  # 研究の無い的（台帳に t_other の行は無い）
    "id": "t_other",
    "target": "仕事の量が多く、手が回らない",
    "themes": ["仕事の量"],
    "study_heading": "今の働く人では",
    "questions": [
        {
            "first": "仕事の量は、自分だけで抱えるものなのか",
            "second": "抱えきれないなら、何ができるのか",
        },
        {"first": "手が回らないのは、自分のせいなのか", "second": "そうでないなら、何ができるのか"},
        {
            "first": "終わらない仕事を前に、何を先にするのか",
            "second": "決められないなら、何ができるのか",
        },
    ],
    "answer": "量は変えられなくても、手をつける順は決められる",
    "proposal": {
        "why": "",
        "untested": "朝のうちに、その日に手をつける仕事を書き出してから始める",
        "tested": [],
    },
    "howto_note": "その日に手をつけた仕事",
}
T_LONELY = {
    "id": "t_lonely",
    "target": "人といても、ひとりだと感じる",
    "themes": ["孤独"],
    "study_heading": "今の人では",
    "questions": [
        {
            "first": "ひとりだという気持ちは、人の数で決まるのか",
            "second": "決まらないなら、何ができるのか",
        },
        {
            "first": "人といても寂しいのは、おかしなことなのか",
            "second": "おかしくないなら、何ができるのか",
        },
        {"first": "つながりは、待っていれば来るものなのか", "second": "来ないなら、何ができるのか"},
    ],
    "answer": "ひとりだと感じても、つながりは自分から作れる",
    "proposal": {"why": "", "untested": "自分から誰かに、短い連絡をする", "tested": []},
    "howto_note": "連絡をしたあとの気持ち",
}


def target_of(d: Mapping[str, Any]) -> Target:
    """T_AFTER などの dict から、read_targets と同じ欄を写すだけ（確かめはしない）。"""
    p = d.get("proposal") or {}
    return Target(
        target_id=d["id"],
        target=d["target"],
        themes=tuple(d["themes"]),
        study_heading=d["study_heading"],
        questions=tuple(Question(q["first"], q["second"]) for q in d["questions"]),
        answer=d["answer"],
        why=p.get("why") or "",
        untested=p.get("untested") or "",
        tested=tuple(Tested(x["finding"], x["text"]) for x in p.get("tested") or []),
        howto_note=d["howto_note"],
        checked_by=d.get("checked_by") or "",
        checked_at=d.get("checked_at") or "",
        checked_sha=d.get("checked_sha") or "",
        side=d.get("side") or "mind",
        partner=d.get("with") or "",
    )


def write_findings(config_dir: Path, rows: Iterable[Mapping[str, Any]] = S_FINDINGS) -> Path:
    path = config_dir / FINDINGS_FILE
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "doi": r["doi"] or f"10.0000/{r['finding_id']}"})
    return path


def write_targets(
    config_dir: Path,
    targets: Iterable[Mapping[str, Any]],
    *,
    forms: Iterable[str] = FORMS,
    owner: Iterable[str] = (),
) -> Path:
    """的の一覧を書く。どの的にも checked_by・checked_at・checked_sha の 3 つの鍵を書き
    （空なら ''）、
    owner の id にはオーナーの印（オーナー・2026-11-30・今の target_sha）を付ける。"""
    forms, owner = list(forms), set(owner)
    rows = []
    for d in targets:
        row = {**d, **{k: d.get(k, "") for k in ("checked_by", "checked_at", "checked_sha")}}
        if row["id"] in owner:
            sha = target_sha(target_of(row), tuple(forms))
            row.update(checked_by=HUMAN_CHECKER, checked_at="2026-11-30", checked_sha=sha)
        rows.append(row)
    body = yaml.safe_dump(
        {"howto_forms": forms, "targets": rows}, allow_unicode=True, sort_keys=False
    )
    path = config_dir / TARGETS_FILE
    path.write_text("# 的の一覧（試し）\n" + body, "utf-8")
    return path


def config_copy(tmp_path: Path) -> Path:
    """DEFAULT_CONFIG_DIR の写し（tmp_path / "repo" / "config"。隣に prompts の写し）。

    findings.csv は S_FINDINGS、coping_targets.yaml は [T_AFTER, T_OTHER, T_LONELY]（t_after は
    オーナーの印）、senjin.csv と sayings.csv は列の行だけ（実の台帳の行は試しの的の鍵に
    合わない）。
    返すのは config の Path。settings は settings_in でこの写しに置く。
    """
    repo = tmp_path / "repo"
    config_dir = repo / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, config_dir)
    shutil.copytree(REPO_ROOT / "prompts", repo / "prompts")
    write_findings(config_dir)
    write_targets(config_dir, [T_AFTER, T_OTHER, T_LONELY], owner=["t_after"])
    with (config_dir / SENJIN_FILE).open("w", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=list(SENJIN_COLUMNS)).writeheader()
    write_sayings(config_dir, [])
    for name in LEDGERS_HEADER_ONLY:
        header_only(config_dir / name)
    return config_dir


# 回ごとに増える実の台帳（あらすじ・人物の状況・この回の筋・音楽の曲）。テストは列の行だけから
# 始める（Mac の回や任せた確かめで行が増えても、テストの答えが変わらないように）
LEDGERS_HEADER_ONLY = ("synopses.csv", "scenes.csv", "episode_checks.csv", "music.csv")


def header_only(path: Path) -> None:
    """CSV を列の行だけにする。"""
    head = path.read_text("utf-8").splitlines()[0]
    path.write_text(head + "\n", "utf-8")


def settings_in(config_dir: Path, settings_file: Path) -> Path:
    """settings の中身を写しの settings.toml に置く（load_settings の config_dir が写しになる）。"""
    path = config_dir / "settings.toml"
    path.write_text(Path(settings_file).read_text("utf-8"), "utf-8")
    return path


# --- 統計の流れ（Task 5）：系列の台帳と stats.csv の行 ---------------------------------------

# 系列の台帳の行（tests/stat_keys_fixture.series_row の欄。書かない欄はその既定：AI が確かめた
# ファイルの系列・年）。label に 4 桁の数と値の文字を入れない（要約に数が無いことを確かめるため）
S_SERIES = (
    {  # オーナーの行。昔と比べる組は 2018〜2025（2021 より古い 2018 から）
        "series_id": "s_long",
        "themes": "仕事の量;時間・忙しさ",
        "label": "週60時間以上働いた人の数",
        "unit": "万人",
        "survey": "労働力調査",
        "publisher": "総務省統計局",
        "checked_by": HUMAN_CHECKER,
    },
    {  # 組にできるが、労働力調査の組は s_long が先に取る（今の値へ）
        "series_id": "s_week",
        "themes": "時間・忙しさ",
        "label": "働く人が週に働いた時間の平均",
        "unit": "時間",
        "survey": "労働力調査",
        "publisher": "総務省統計局",
    },
    {
        "series_id": "s_leave",
        "themes": "時間・忙しさ;仕事の量",
        "label": "年次有給休暇を取った日数の割合",
        "unit": "%",
        "survey": "就労条件総合調査",
        "publisher": "厚生労働省",
    },
    {  # 2024 年の区切りから始まる（昔と比べられない今の値。区切りの言い方 say がある）
        "series_id": "s_stress",
        "themes": "仕事の量",
        "label": "強いストレスの内容に仕事の量を挙げた人の割合",
        "unit": "%",
        "survey": "労働安全衛生調査（実態調査）",
        "publisher": "厚生労働省",
        "breaks": [
            {"before": "2024", "note": "設問の形が変わった", "say": "問いの形が一部変わった"}
        ],
    },
    {  # 昔と比べられないが、区切りは台帳に無い
        "series_id": "s_over",
        "themes": "時間・忙しさ",
        "label": "1か月の残業時間の平均",
        "unit": "時間",
        "survey": "毎月勤労統計調査",
        "publisher": "厚生労働省",
    },
    {  # 保留（外さなければ、テーマの順位 0 の組か今の値になる）
        "series_id": "s_held",
        "themes": "仕事の量",
        "label": "仕事が多すぎると感じる人の割合",
        "unit": "%",
        "survey": "架空の調査H",
        "publisher": "架空の役所",
        "status": "保留",
    },
    {  # 元の資料に新しい年がある（latest_known 2026・最新の数は 2025）
        "series_id": "s_stale",
        "themes": "仕事の量",
        "label": "仕事を家に持ち帰る人の割合",
        "unit": "%",
        "survey": "架空の調査S",
        "publisher": "架空の役所",
        "latest_known": "2026",
    },
    {  # 割合の分母（企画の skip_series で外す）
        "series_id": "s_deno",
        "themes": "仕事の量;時間・忙しさ",
        "label": "就業者の数（年平均）",
        "unit": "万人",
        "survey": "労働力調査",
        "publisher": "総務省統計局",
    },
    {  # 最新の数が 2019 年（2026 年の企画では 6 年より古い）。2016 と 2019 は組にならない
        "series_id": "s_old",
        "themes": "仕事の量",
        "label": "仕事の量に不満のある人の割合",
        "unit": "%",
        "survey": "架空の調査O",
        "publisher": "架空の役所",
    },
)
# (series_id, 年, 数の文字)
S_POINTS = (
    ("s_long", "2018", "398"),
    ("s_long", "2021", "300"),
    ("s_long", "2025", "253"),
    ("s_week", "2015", "42.0"),
    ("s_week", "2025", "39.0"),
    ("s_leave", "2015", "47.6"),
    ("s_leave", "2025", "66.9"),
    ("s_stress", "2024", "42.0"),
    ("s_stress", "2025", "39.5"),
    ("s_over", "2024", "13.5"),
    ("s_over", "2025", "13.2"),
    ("s_held", "2015", "20.0"),
    ("s_held", "2025", "25.0"),
    ("s_stale", "2015", "30.0"),
    ("s_stale", "2025", "31.0"),
    ("s_deno", "2018", "5758"),
    ("s_deno", "2025", "5954"),
    ("s_old", "2016", "5"),
    ("s_old", "2019", "6"),
)
# stats.csv の行（STATS_COLUMNS の欄）。l_stress は s_stress@2025 と同じ調査・同じ年の同じ数
S_STATS = (
    {
        "stat_id": "l_stress",
        "theme": "仕事の量",
        "label": "強いストレスがある労働者のうち、その内容に仕事の量を挙げた人の割合",
        "value": "39.5",
        "unit": "%",
        "survey": "労働安全衛生調査（実態調査）",
        "year": "2025",
        "url": "https://www.mhlw.go.jp/toukei/list/49-23.html",
        "checked_by": HUMAN_CHECKER,
        "checked_at": "2026-11-23",
    },
    {
        "stat_id": "l_busy",
        "theme": "時間・忙しさ",
        "label": "仕事が忙しくて学ぶ余裕がない人の割合",
        "value": "58.5",
        "unit": "%",
        "survey": "能力開発基本調査（令和7年度）",
        "year": "2025",
        "url": "https://www.mhlw.go.jp/toukei/list/104-1.html",
        "checked_by": AI_CHECKER,
        "checked_at": "2026-11-23",
    },
)


def _write_rows(path: Path, columns: Iterable[str], rows: Iterable[Mapping[str, Any]]) -> None:
    cols = list(columns)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") or "" for c in cols})


def load_s(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    only: set[str] | None = None,
    extra_series: Iterable[Mapping[str, Any]] = (),
    extra_points: Iterable[tuple[str, str, str]] = (),
    stats: Iterable[Mapping[str, Any]] | None = S_STATS,
) -> Path:
    """S_SERIES・S_POINTS（only があればその系列だけ）と extra_series・extra_points を
    tmp_path / "series" / "config" の台帳に書いて、SSD に読み込む（load_series）。

    表の情報の場所は meta_dir_for のとおり tmp_path / "series" / "docs" / "estat"（系列は
    estat_file なので無くてよい）。config_copy の tmp_path / "repo" / "config" とは別の所。
    themes.yaml・blocked_keywords.yaml は DEFAULT_CONFIG_DIR から写す。
    - extra_series：S_SERIES と同じ形の行（同じ series_id の行は置き換える）
    - extra_points：(series_id, 年, 数の文字)（同じ年の点は置き換える）
    - stats：stats.csv の行。None でなければ stats.csv に書いて load_stats（() なら行は無し）
    オーナーの行の checked_sha は、そのときの点の check_sha。返すのは config の Path。"""
    config = tmp_path / "series" / "config"
    config.mkdir(parents=True, exist_ok=True)
    for name in ("themes.yaml", "blocked_keywords.yaml"):
        shutil.copy(DEFAULT_CONFIG_DIR / name, config / name)
    series = {
        r["series_id"]: series_row(**r) for r in S_SERIES if only is None or r["series_id"] in only
    }
    for cells in extra_series:
        row = series_row(**cells)
        series[row["series_id"]] = row
    points = {(sid, y): point_row(sid, y, v) for sid, y, v in S_POINTS if sid in series}
    for sid, y, v in extra_points:
        points[(sid, y)] = point_row(sid, y, v)
    for row in series.values():
        if row["checked_by"] == HUMAN_CHECKER and not row["checked_sha"]:
            s = parse_series([row])[0]
            pts = parse_points([p for p in points.values() if p["series_id"] == s.series_id])
            row["checked_sha"] = check_sha(s, pts, None)
    _write_rows(config / SERIES_FILE, SERIES_COLUMNS, series.values())
    _write_rows(config / POINTS_FILE, POINTS_COLUMNS, points.values())
    if stats is not None:
        _write_rows(config / "stats.csv", STATS_COLUMNS, stats)
        load_stats(conn, config / "stats.csv")
    load_series(conn, config, meta_dir_for(config))
    return config


# --- 物語（Task 6）：仕事の量・時間・忙しさの作品と、形式 S の試しの環境 -----------------

# m4_corpus.build の作品の組（6 つ目は NDC）。著者は別々。どれも 3 章で、小説（913）の 101・103 は
# 3 つ目の一節が作品の終わり（索引の ending。R2-36）。随筆（914）の 102 は終わりを外さない
S_WORKS = [
    (
        "101",
        "夜の机",
        "p101",
        "午",
        [
            ("家に帰っても、机に残した仕事のことを考えてしまう", "仕事の量", "仕事が終わらない"),
            ("夜更けまで、片づかない仕事の段取りを考える", "時間・忙しさ", "休んでも仕事を考える"),
            ("勤めをやめて、ふるさとの町へ帰っていく", "仕事の量", "仕事をやめたい"),
        ],
        "NDC 913",
    ),
    (
        "102",
        "帰り道の手帖",
        "p102",
        "未",
        [
            ("仕事の帰り道も、終わらなかった仕事が頭に浮かぶ", "仕事の量", "仕事が終わらない"),
            ("休みの朝にも、仕事の段取りを考えている", "時間・忙しさ", "休んでも仕事を考える"),
            ("仕事のない時間を、少しずつ取り戻す", "時間・忙しさ", "自分の時間がない"),
        ],
        "NDC 914",
    ),
    (
        "103",
        "終わらない帳面",
        "p103",
        "申",
        [
            ("仕事を終えても、帳面の残りが気になって眠れない", "仕事の量", "仕事が終わらない"),
            ("家族と話していても、仕事のことを考えている", "時間・忙しさ", "家でも仕事を考える"),
            ("帳面を閉じて、主人公は店をたたむ", "仕事の量", "仕事をやめたい"),
        ],
        "NDC 913",
    ),
]


def s_env(settings_file: Path, tmp_path: Path) -> Settings:
    """形式 S の試しの環境（物語・形式 S の企画のテスト）。

    config_copy の写しに settings を置いて読む（Settings.config_dir が写し）。m4 の作品と S_WORKS の
    索引（HDD のチャンクも書く）、W0007「仕事の量が多すぎて業務が終わらない」（需要 3000 で、自動の
    企画の上位 5 件に入る）、統計の系列（load_s。stats.csv の行は m4 が読んだ写しのまま）と、
    研究の台帳の行（S_FINDINGS）を SSD に入れる。"""
    config_dir = config_copy(tmp_path)
    s = load_settings(settings_in(config_dir, settings_file))
    build(s.require_hdd(), s.ssd_root, config_dir, [*WORKS, *S_WORKS], chunks=True)
    conn = connect(s.ssd_root)
    insert_worries(
        conn, [("W0007", "仕事の量が多すぎて業務が終わらない", ["仕事の量", "時間・忙しさ"], 3000)]
    )
    load_s(conn, tmp_path, stats=None)
    build_findings(conn, read_findings(config_dir))
    conn.close()
    return s
