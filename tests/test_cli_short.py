"""koten short todo：回に要る短い言い方のうち、確かめが要る行を書き出す。"""

from __future__ import annotations

import json
import shutil

from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.db import connect
from tests.short_fixture import FINDING_ROW, make_sconf, owner_row, write_short

PLAN = {"chapters": [{"role": "study", "finding_ids": ["FN-x"]},
                     {"role": "coping", "finding_ids": [], "senjin_id": "SJ-x"}]}  # fmt: skip


def _setup(tmp_path, settings_file):
    make_sconf(tmp_path)
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", tmp_path / "sources.yaml")
    conn = connect(tmp_path / "ssd")
    with conn:
        conn.execute(
            "INSERT INTO episodes(episode_id, format, worry_ids, state, plan_json) "
            "VALUES ('E20261209-01', 'S', '[]', 'planned', ?)",
            (json.dumps(PLAN, ensure_ascii=False),),
        )


def _run(settings_file, out):
    args = ["short", "todo", "--episode", "latest", "--settings", str(settings_file)]
    return CliRunner().invoke(app, [*args, "--out", str(out)])


def test_cli_short_todo_writes_file(tmp_path, settings_file):
    _setup(tmp_path, settings_file)
    write_short(tmp_path, [owner_row(FINDING_ROW)])
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 0, res.output
    todo = json.loads(out.read_text("utf-8"))
    assert list(todo) == ["episode_id", "made", "short"]
    assert todo["episode_id"] == "E20261209-01"
    assert [(x["short_id"], x["state"]) for x in todo["short"]] == [("senjin:SJ-x", "missing")]
    assert "短い言い方を下書きして" in res.output


def test_cli_short_todo_all_ok_writes_nothing(tmp_path, settings_file):
    _setup(tmp_path, settings_file)
    from tests.short_fixture import SENJIN_ROW

    write_short(tmp_path, [owner_row(FINDING_ROW), owner_row(SENJIN_ROW)])
    out = tmp_path / "x.json"
    res = _run(settings_file, out)
    assert res.exit_code == 0, res.output
    assert "どれもオーナーが確かめ済みです" in res.output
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
