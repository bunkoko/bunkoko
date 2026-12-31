"""./cfd update が、株の自動実行の途中で中身を入れ替えないこと（2026-12-31。回線を待つ時間が 15:05 までに延びたので、重なりやすくなった）。"""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_update(tmp_path, running: bool):
    """本物の cfd を写して、git と pgrep だけを偽物にして動かす（何も取りに行かない）。"""
    tools = tmp_path / "bin"
    tools.mkdir(parents=True)
    shutil.copy(ROOT / "cfd", tmp_path / "cfd")
    after = tmp_path / "after"                                                         # git pull の後に、新しい cfd で続きを動かす所のかわり
    (tools / "git").write_text(f'#!/bin/bash\necho "git $*" >> "{tmp_path}/did"\nprintf \'#!/bin/bash\\necho "続き $*" >> "{tmp_path}/did"\\n\' > "{after}"\n'
                               f'chmod +x "{after}"\nmv "{after}" "{tmp_path}/cfd"\n')
    (tools / "pgrep").write_text(f'#!/bin/bash\necho "pgrep $*" >> "{tmp_path}/asked"\nexit {0 if running else 1}\n')
    for f in tools.iterdir():
        f.chmod(0o755)
    r = subprocess.run(["bash", str(tmp_path / "cfd"), "update"], capture_output=True, text=True, env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"})
    did = (tmp_path / "did").read_text() if (tmp_path / "did").exists() else ""
    return r, did, (tmp_path / "asked").read_text()


def test_update_waits_while_the_stock_run_is_working(tmp_path):
    r, did, asked = run_update(tmp_path, running=True)
    assert r.returncode == 1 and did == "" and "株の自動実行" in r.stdout and "終わってから" in r.stdout
    assert "scripts/agents\\.py run" in asked                                          # ./cfd agents run の道具だけを見る（ほかの道具では止めない）


def test_update_goes_on_when_nothing_is_running(tmp_path):
    r, did, _ = run_update(tmp_path, running=False)
    assert r.returncode == 0 and did.startswith("git pull --ff-only") and "続き" in did
