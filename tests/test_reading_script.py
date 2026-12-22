"""./cfd reading（scripts/reading_aids.py）。作った表だけで動かす。"""

import importlib.util
from pathlib import Path

from cfdbot import reading as G
from tests.test_reading import ROWS

ROOT = Path(__file__).resolve().parents[1]


def test_it_prints_and_saves_the_report_and_can_be_repeated(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("reading_aids", ROOT / "scripts" / "reading_aids.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.main.__defaults__[-1] == G.PATHS == 200_000                        # 何も付けなければ 20 万回（docs/reading_aids.md 3.1）
    (tmp_path / G.PAST).parent.mkdir(parents=True)
    (tmp_path / G.PAST).write_text(ROWS, encoding="utf-8")
    path = m.main(root=tmp_path, paths=2_000)
    text = path.read_text(encoding="utf-8")
    assert path.parent.parent == tmp_path / "output" / "reading" and "### 3. 先の記録" in text and "### 3. 先の記録" in capsys.readouterr().out
    assert m.main(root=tmp_path, paths=2_000).read_text(encoding="utf-8").split("\n", 1)[1] == text.split("\n", 1)[1]      # 何度動かしても同じ（日時の行のほかは）


def test_the_command_is_wired_and_listed():
    text = (ROOT / "cfd").read_text(encoding="utf-8")
    assert 'reading) need_venv; exec "$PY" scripts/reading_aids.py "$@" ;;' in text
    assert any("reading" in t for t in text.splitlines() if not t.strip().startswith("reading)"))
