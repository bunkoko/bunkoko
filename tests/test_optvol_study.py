"""OI-1 を 1 回だけ計算する道具（scripts/optvol_study.py）。作ったデータだけ。"""

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import optvol as V
from tests.test_optvol import TODAY, edit, write_files

ROOT = Path(__file__).resolve().parents[1]


def load_script():
    spec = importlib.util.spec_from_file_location("optvol_study", ROOT / "scripts" / "optvol_study.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FLIPS", 200)
    monkeypatch.setattr(V, "RESULT", {})
    write_files(tmp_path, info=1.0)
    return tmp_path


def go(root, *argv):
    return load_script().main(list(argv), root=root, today=TODAY)


def test_the_result_is_recorded():
    """2026-12-22 に 1 回計算した（docs/option_vol.md 10 章）。fixture で空にする前の、プログラムに書いた値を確かめる。"""
    assert V.RESULT == {"date": "2026-12-22", "words": {"OI-1a": V.GOOD, "OI-1b": V.BAD}, "trials": 105}


def test_the_check_writes_nothing_and_can_be_repeated(root, capsys):
    for _ in range(2):
        assert go(root, "--check") is None
    out = capsys.readouterr().out
    assert "203 か月" in out and "⚠ は無い" in out and "足しになる" not in out and "まだ計算していない" in out
    assert not (root / V.MARKER).exists() and not (root / "output").exists()


def test_it_runs_once_and_never_again(root, capsys):
    path = go(root)
    text = path.read_text(encoding="utf-8")
    assert "## 1. 判定" in text and path.parent.parent == root / "output" / "optvol"
    mark = json.loads((root / V.MARKER).read_text(encoding="utf-8"))
    assert set(mark["words"]) == {"OI-1a", "OI-1b"} and "\n".join(mark["report"]) + "\n" == text
    with pytest.raises(SystemExit, match="1 回計算してある"):
        go(root)
    path.unlink()                                                                   # 報告を消しても、印で止まる
    with pytest.raises(SystemExit, match="1 回計算してある"):
        go(root)
    (root / V.MARKER).write_text("{", encoding="utf-8")                             # 壊れた印も「計算した」とみなす
    with pytest.raises(SystemExit, match="1 回計算してある"):
        go(root)
    assert go(root, "--check") is None                                              # 点検は、いつでも


def test_a_written_result_also_stops_it(root, monkeypatch):
    monkeypatch.setattr(V, "RESULT", {"date": "2026-12-23", "words": {"OI-1a": V.GOOD, "OI-1b": V.BAD}})
    with pytest.raises(SystemExit, match="2026-12-23"):
        go(root)


def test_a_warning_stops_the_run_until_the_commander_has_seen_it(root, capsys):
    edit(root / "data", "fred/ovx.csv", lambda t: t[(t["date"] < "2015-01-01") | (t["date"] > "2015-05-01")])
    todo = "点検の行を全部、docs/option_vol.md の 9 章に書き写して、指令役に見せる"                                       # ⚠ の行だけでは、指令役が決められない
    go(root, "--check")
    assert todo in capsys.readouterr().out.splitlines()[-1]
    with pytest.raises(SystemExit, match=f"(?s)⚠.*{todo}"):
        go(root)
    assert not (root / V.MARKER).exists()
    assert go(root, "--warnings-seen", "OI-1a:5").exists()                          # 指令役が見た ⚠（商品の記号:⚠ の番号）を、名指しで


def test_a_warning_the_commander_has_not_seen_still_stops_it(root):
    """指令役が見た後に、取り直した時の失敗などで、新しい ⚠ が出ることがある。名指しした ⚠ のほかは通さない。"""
    spoil_oil(root)
    edit(root / "data", "fred/ovx.csv", lambda t: t[t["date"] < "2026-12-01"])                    # 原油の ⚠ 5 のほかに、⚠ 2（古い）も
    for seen in ("OI-1a:5", "OI-1b:2,OI-1a:5"):
        with pytest.raises(SystemExit, match="(?s)まだ見ていない ⚠.*OVXの終わりが.*何も計算していない"):
            go(root, "--warnings-seen", seen)
    assert not (root / V.MARKER).exists()
    assert go(root, "--warnings-seen", "OI-1a:2,OI-1a:5").exists()


@pytest.mark.parametrize("wrong", ["", "OI-1a", "5", "OI-1a:7", "OI-1c:5", "OI-1a:5,"])
def test_a_misspelled_warning_is_refused(root, wrong):
    spoil_oil(root)
    with pytest.raises(SystemExit):
        go(root, "--warnings-seen", wrong)
    assert not (root / V.MARKER).exists()


def test_the_check_after_the_run_says_it_is_already_done(root, capsys):
    go(root)
    capsys.readouterr()
    go(root, "--check")
    out = capsys.readouterr().out
    assert "計算は、もう済んでいる" in out and "10 章" in out and "まだ計算していない" not in out and "判定は ./cfd optvol" not in out


def spoil_oil(root):
    edit(root / "data", "fred/ovx.csv", lambda t: t[(t["date"] < "2015-01-01") | (t["date"] > "2015-05-01")])


def test_no_argument_gets_past_the_mark(root):
    spoil_oil(root)
    go(root, "--warnings-seen", "OI-1a:5")
    for argv in ((), ("--warnings-seen", "OI-1a:5"), ("--without", "OI-1a")):
        with pytest.raises(SystemExit, match="1 回計算してある"):
            go(root, *argv)


def test_the_product_with_a_warning_can_be_left_out(root, capsys):
    spoil_oil(root)
    text = go(root, "--without", "OI-1a").read_text(encoding="utf-8")
    assert f"**{V.OUT}**" in text and "| 金（OI-1b） |" in text
    assert json.loads((root / V.MARKER).read_text(encoding="utf-8"))["words"]["OI-1a"] == V.OUT


def test_only_a_product_with_a_warning_can_be_left_out(root):
    with pytest.raises(SystemExit, match="外せない"):
        go(root, "--without", "OI-1b")                                               # ⚠ が 1 つも無い
    spoil_oil(root)
    with pytest.raises(SystemExit, match="外せない"):
        go(root, "--without", "OI-1b")                                               # ⚠ は原油のほう
    assert not (root / V.MARKER).exists()


def test_a_warning_left_on_the_other_product_still_stops_it(root):
    spoil_oil(root)
    edit(root / "data", "fred/gvz.csv", lambda t: t[(t["date"] < "2015-01-01") | (t["date"] > "2015-05-01")])
    with pytest.raises(SystemExit, match="⚠"):
        go(root, "--without", "OI-1a")
    assert not (root / V.MARKER).exists()


def test_seen_is_not_needed_once_the_product_is_left_out(root):
    spoil_oil(root)
    with pytest.raises(SystemExit, match="⚠ は無い"):
        go(root, "--without", "OI-1a", "--warnings-seen", "OI-1a:5")
    assert not (root / V.MARKER).exists()


def test_seen_without_a_warning_is_refused(root):
    with pytest.raises(SystemExit, match="⚠ は無い"):
        go(root, "--warnings-seen", "OI-1a:5")
    assert not (root / V.MARKER).exists()


def test_a_missing_file_leaves_no_mark(root):
    (root / "data/context/fred/ovx.csv").unlink()
    for argv in ((), ("--check",)):
        with pytest.raises(SystemExit, match="ovx.csv"):
            go(root, *argv)
    assert not (root / V.MARKER).exists()


def test_the_mark_is_written_before_the_report(root, monkeypatch):
    script = load_script()
    monkeypatch.setattr(script, "save", lambda *a: (_ for _ in ()).throw(OSError("置き場所がいっぱい")))
    with pytest.raises(OSError):
        script.main([], root=root, today=TODAY)
    mark = json.loads((root / V.MARKER).read_text(encoding="utf-8"))
    assert any("## 1. 判定" in t for t in mark["report"])                             # 結果は印の中に残る


def test_the_command_is_wired_and_listed():
    text = (ROOT / "cfd").read_text(encoding="utf-8")
    assert "optvol) need_venv; exec \"$PY\" scripts/optvol_study.py \"$@\" ;;" in text
    assert any("optvol" in t for t in text.splitlines() if not t.strip().startswith("optvol)"))
