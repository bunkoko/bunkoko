"""形式 S のテスト用：研究の台帳の行と、的の一覧（config/coping_targets.yaml）の試しのデータ。

tests/test_targets.py が使い、段2 のほかの task（統計の流れ・物語・形式 S の企画）のテストも
import して足す。研究と的の文は試しのもの（実の台帳・実の一覧の文ではない）。
"""

from __future__ import annotations

import csv
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.db import HUMAN_CHECKER
from koten.findings import COLUMNS, FINDINGS_FILE
from koten.plan.targets import TARGETS_FILE, Question, Target, Tested, target_sha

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
    "doi": "10.0000/example.s",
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
    )


def write_findings(config_dir: Path, rows: Iterable[Mapping[str, Any]] = S_FINDINGS) -> Path:
    path = config_dir / FINDINGS_FILE
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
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
    オーナーの印）。返すのは config の Path。settings は settings_in でこの写しに置く。
    """
    repo = tmp_path / "repo"
    config_dir = repo / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, config_dir)
    shutil.copytree(REPO_ROOT / "prompts", repo / "prompts")
    write_findings(config_dir)
    write_targets(config_dir, [T_AFTER, T_OTHER, T_LONELY], owner=["t_after"])
    return config_dir


def settings_in(config_dir: Path, settings_file: Path) -> Path:
    """settings の中身を写しの settings.toml に置く（load_settings の config_dir が写しになる）。"""
    path = config_dir / "settings.toml"
    path.write_text(Path(settings_file).read_text("utf-8"), "utf-8")
    return path
