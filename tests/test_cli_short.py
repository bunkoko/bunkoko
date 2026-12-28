"""koten short todo：回に要る短い言い方のうち、確かめが要る行を書き出す。"""

from __future__ import annotations

import json
import shutil

from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import connect
from tests.short_fixture import FINDING_ROW, HOW_ROW, make_sconf, owner_row, write_short

PLAN = {"chapters": [{"role": "study", "finding_ids": ["FN-x"]},
                     {"role": "coping", "finding_ids": [], "senjin_id": "SJ-x"}]}  # fmt: skip
# 先人の章の無い企画。short todo は台本と同じに、先人の行を先人の台帳（欄のそろった行）とオーナーの
# 印で選ぶ（M8）。ここの台帳の先人の行は欄が足りないので、先人の行の試しは tests/test_script_s.py
STUDY_ONLY = {"chapters": [{"role": "study", "finding_ids": ["FN-x"]}]}


def _setup(tmp_path, settings_file, plan=PLAN):
    make_sconf(tmp_path)
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", tmp_path / "sources.yaml")
    conn = connect(tmp_path / "ssd")
    with conn:
        conn.execute(
            "INSERT INTO episodes(episode_id, format, worry_ids, state, plan_json) "
            "VALUES ('E20261209-01', 'S', '[]', 'planned', ?)",
            (json.dumps(plan, ensure_ascii=False),),
        )


def _run(settings_file, out):
    args = ["short", "todo", "--episode", "latest", "--settings", str(settings_file)]
    return CliRunner().invoke(app, [*args, "--out", str(out)])


def test_cli_short_todo_writes_file(tmp_path, settings_file):
    _setup(tmp_path, settings_file, STUDY_ONLY)
    write_short(tmp_path, [])
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 0, res.output
    todo = json.loads(out.read_text("utf-8"))
    assert list(todo) == ["episode_id", "made", "short"]
    assert todo["episode_id"] == "E20261209-01"
    assert [(x["short_id"], x["state"]) for x in todo["short"]] == [
        ("finding:FN-x", "missing"),
        ("finding_how:FN-x", "missing"),
    ]
    assert "短い言い方を下書きして" in res.output
    # 研究の「誰に何をしたか」の一文は、無くても台本を書けると分かるように言う
    assert "うち 1 件（finding_how:FN-x）" in res.output and "無くても台本は書ける" in res.output


def test_cli_short_todo_all_ok_writes_nothing(tmp_path, settings_file):
    _setup(tmp_path, settings_file, STUDY_ONLY)
    write_short(tmp_path, [owner_row(FINDING_ROW), owner_row(HOW_ROW)])
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 0, res.output
    assert "どれも確かめ済みです" in res.output
    assert not out.exists()


def test_cli_short_todo_stops_when_base_row_is_absent(tmp_path, settings_file):
    _setup(tmp_path, settings_file)
    conn = connect(tmp_path / "ssd")
    plan = {"chapters": [{"role": "study", "finding_ids": ["FN-none"]}]}
    with conn:
        conn.execute(
            "UPDATE episodes SET plan_json = ? WHERE episode_id = 'E20261209-01'",
            (json.dumps(plan),),
        )
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code != 0
    assert "finding:FN-none" in res.output and "git pull" in res.output
    assert not out.exists()


def test_cli_short_todo_drops_an_optional_row_without_its_base(tmp_path, settings_file):
    """無くてもよい行（研究の調べ方の一文・提案の短い言い方）の元の行が無いだけでは止まらず、
    外したことを知らせて、ほかの行を書き出す。"""
    plan = {
        "chapters": [
            {"role": "study", "finding_ids": ["FN-x"]},
            {"role": "coping", "finding_ids": [], "target_id": "gone_target"},
        ],
        "thesis": {"target_id": "gone_target", "proposal": {"text": "あ" * 60}},
    }
    _setup(tmp_path, settings_file, plan)
    write_short(tmp_path, [])
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 0, res.output
    assert "元の行が無いので外しました（proposal:gone_target）" in res.output
    ids = [x["short_id"] for x in json.loads(out.read_text("utf-8"))["short"]]
    assert ids == ["finding:FN-x", "finding_how:FN-x"]


def test_cli_short_todo_says_plainly_when_blocked_words_are_broken(tmp_path, settings_file):  # M3
    _setup(tmp_path, settings_file)
    write_short(tmp_path, [owner_row(FINDING_ROW)])
    (tmp_path / "blocked_keywords.yaml").write_text("categories: [\n", "utf-8")
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 2 and isinstance(res.exception, SystemExit)  # 途中で落ちない
    assert "短い言い方を調べられません" in res.output and "blocked_keywords.yaml" in res.output
    assert not out.exists()


def test_cli_short_todo_says_plainly_when_the_plan_is_broken(tmp_path, settings_file):  # M3
    _setup(tmp_path, settings_file)
    conn = connect(tmp_path / "ssd")
    with conn:
        conn.execute("UPDATE episodes SET plan_json = '{' WHERE episode_id = 'E20261209-01'")
    res = _run(settings_file, tmp_path / "x.json")
    assert res.exit_code == 2 and isinstance(res.exception, SystemExit)
    assert "E20261209-01 の企画を読めません" in res.output
