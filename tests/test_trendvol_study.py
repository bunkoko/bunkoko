"""AX-8 を 1 回だけ計算する道具（scripts/trendvol_study.py）。作ったデータだけ。Yahoo には取りに行かない（取る関数を差し替える）。"""

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import optvol as V
from cfdbot import trendvol as T
from tests.test_trendvol import KEYS, bars, write

ROOT = Path(__file__).resolve().parents[1]
N = 4400
TODAY = pd.Timestamp("2001-01-01") + pd.offsets.BDay(N)


def load_script():
    spec = importlib.util.spec_from_file_location("trendvol_study", ROOT / "scripts" / "trendvol_study.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """30 の市場の、作った日足（1 度だけ書く）。"""
    folder = tmp_path_factory.mktemp("trendvol")
    keep = [*T.GROUPS["商品"], *T.GROUPS["為替"], *T.GROUPS["株の指数"], *T.GROUPS["国債"], *T.GROUPS["個別株"][:10]]
    for i, k in enumerate(keep):
        write(folder, k, bars(N, 300 + i))
    return folder


@pytest.fixture()
def root(tmp_path, shared, monkeypatch):
    monkeypatch.setattr(T, "SHIFTS", 2)
    monkeypatch.setattr(V, "FLIPS", 100)
    monkeypatch.setattr(T, "RESULT", {})
    (tmp_path / "data").mkdir()
    folder = tmp_path / "data" / "trendvol"
    folder.mkdir()
    for p in shared.glob("*.csv"):
        (folder / p.name).symlink_to(p)
    return tmp_path


def go(root, *argv, **kw):
    return load_script().main(list(argv), root=root, today=TODAY, **kw)


def test_the_check_writes_nothing_and_can_be_repeated(root, capsys):
    for _ in range(2):
        assert go(root, "--check") is None
    out = capsys.readouterr().out
    assert "残った市場: 30" in out and "⚠ は無い" in out and "まだ計算していない" in out and "足しになる" not in out
    assert not (root / T.MARKER).exists() and not (root / "output").exists()


def test_it_runs_once_and_never_again(root):
    path = go(root)
    text = path.read_text(encoding="utf-8")
    assert "## 1. 判定" in text and path.parent.parent == root / "output" / "trendvol"
    mark = json.loads((root / T.MARKER).read_text(encoding="utf-8"))
    assert mark["word"] in (V.GOOD, V.UNSURE, V.BAD) and "\n".join(mark["report"]) + "\n" == text
    path.unlink()                                                                   # 報告を消しても、印で止まる
    for argv in ((), ("--warnings-seen", "1"), ("--fetch",)):
        with pytest.raises(SystemExit, match="1 回計算してある"):
            go(root, *argv)
    (root / T.MARKER).write_text("{", encoding="utf-8")                             # 壊れた印も「計算した」とみなす
    with pytest.raises(SystemExit, match="1 回計算してある"):
        go(root)


def test_the_check_after_the_run_says_it_is_already_done(root, capsys, monkeypatch):
    monkeypatch.setattr(T, "RESULT", {"date": "2026-12-23", "word": V.BAD, "trials": 106})
    go(root, "--check")
    out = capsys.readouterr().out
    assert "計算は、もう済んでいる" in out and "まだ計算していない" not in out
    with pytest.raises(SystemExit, match="2026-12-23"):
        go(root)


def test_a_warning_stops_the_run_until_the_commander_has_seen_it(root, capsys):
    (root / "data/trendvol/SILVER.csv").unlink()                                    # 残りが 29 で、⚠ 1
    todo = "点検の行を全部、docs/trend_vol.md の 9 章に書き写して、指令役に見せる"
    go(root, "--check")
    assert todo in capsys.readouterr().out.splitlines()[-1]
    for argv in ((), ("--warnings-seen", "2")):
        with pytest.raises(SystemExit, match=f"(?s)⚠ 1.*{todo}"):
            go(root, *argv)
    assert not (root / T.MARKER).exists()
    assert go(root, "--warnings-seen", "1").exists()


@pytest.mark.parametrize("wrong", ["", "5", "1,", "AX-8:1"])
def test_a_misspelled_warning_is_refused(root, wrong):
    with pytest.raises(SystemExit):
        go(root, "--warnings-seen", wrong)
    assert not (root / T.MARKER).exists()


def test_seen_without_a_warning_is_refused(root):
    with pytest.raises(SystemExit, match="⚠ は無い"):
        go(root, "--warnings-seen", "1")
    assert not (root / T.MARKER).exists()


def test_the_mark_is_written_before_the_report(root, monkeypatch):
    script = load_script()
    monkeypatch.setattr(script, "save", lambda *a: (_ for _ in ()).throw(OSError("置き場所がいっぱい")))
    with pytest.raises(OSError):
        script.main([], root=root, today=TODAY)
    assert any("## 1. 判定" in t for t in json.loads((root / T.MARKER).read_text(encoding="utf-8"))["report"])


# --------------------------------------------------------------------------- 取得
def test_a_failed_save_shows_nothing_and_can_be_repeated(root, monkeypatch, capsys):
    real = T.mark
    monkeypatch.setattr(T, "mark", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(SystemExit, match="印を書けなかった.*結果は、まだ見せていない.*同じコマンドで"):
        go(root)
    out = capsys.readouterr().out
    assert "判定（1 回目として）" not in out and not (root / T.MARKER).exists() and not (root / "output").exists()
    monkeypatch.setattr(T, "mark", real)
    assert go(root).exists() and (root / T.MARKER).exists()


def yahoo(fail=()):
    asked = []

    def get(ticker, since):
        asked.append((ticker, since))
        if ticker in fail or fail == "all":
            raise RuntimeError("Too Many Requests")
        b = bars(N + 2, 1)
        return b.rename_axis("date").reset_index().assign(date=lambda f: f["date"].dt.strftime("%Y-%m-%d"))
    return get, asked


def test_fetch_takes_only_what_is_missing_or_old_and_leaves_unfinished_days_out(tmp_path, capsys):
    folder = tmp_path / "data" / "trendvol"
    write(folder, "SILVER", bars(N, 1))                                             # 新しい
    write(folder, "BRENT", bars(N - 30, 1))                                         # 古い
    get, asked = yahoo(fail=("PL=F",))
    waits = []
    go(tmp_path, "--fetch", get=get, wait=waits.append)
    assert len(asked) == 41 and ("SI=F", "2000-01-01") not in asked and ("BZ=F", "2000-01-01") in asked
    assert len(waits) == 40 and set(waits) == {1.0}                                 # 1 秒に 1 つ
    got = pd.read_csv(folder / "BRENT.csv")
    assert pd.Timestamp(got["date"].iloc[-1]) < TODAY - pd.Timedelta(days=1)          # まだ途中かもしれない、きのうと今日の行は捨てる
    out = capsys.readouterr().out
    assert "プラチナ" in out and "取れなかった 1" in out and "--check" in out and not (folder / "PLATINUM.csv").exists()
    assert not list(folder.glob("*.tmp"))


def test_a_bad_answer_never_replaces_a_good_file(tmp_path, capsys):
    """空の表や、前よりずっと短い表が返ってきても、手元の良いファイルを残して「取れなかった」に数える。"""
    folder = tmp_path / "data" / "trendvol"
    for k in ("SILVER", "BRENT"):
        write(folder, k, bars(N - 30, 1))                                           # 2 つとも古いので、取り直しに行く
    good, _ = yahoo()
    get = lambda ticker, since: good(ticker, since).iloc[{"SI=F": slice(0, 0), "BZ=F": slice(3000, None)}.get(ticker, slice(None))]      # noqa: E731
    go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    assert len(pd.read_csv(folder / "SILVER.csv")) == len(pd.read_csv(folder / "BRENT.csv")) == N - 30
    out = capsys.readouterr().out
    assert "空の表が返った" in out and "前より短い表が返った" in out and "取った 40・もう新しいのがあった 0・取れなかった 2（銀・ブレント原油）" in out
    assert not list(folder.glob("*.tmp"))


def test_empty_answers_in_a_row_also_stop_the_fetch(tmp_path):
    good, asked = yahoo()
    with pytest.raises(SystemExit, match="続けて 3 回"):
        go(tmp_path, "--fetch", get=lambda *a: good(*a).iloc[:0], wait=lambda s: None)
    assert len(asked) == 3 and not list((tmp_path / "data" / "trendvol").glob("*"))


def test_an_unreadable_old_file_is_fetched_again(tmp_path):
    folder = tmp_path / "data" / "trendvol"
    folder.mkdir(parents=True)
    (folder / "SILVER.csv").write_text("date,open,high,low,close\n", encoding="utf-8")          # 見出しだけ
    (folder / "BRENT.csv").write_text("", encoding="utf-8")
    get, asked = yahoo()
    go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    assert len(asked) == 42 and len(pd.read_csv(folder / "SILVER.csv")) > 4000 and len(pd.read_csv(folder / "BRENT.csv")) > 4000


def test_missing_markets_are_asked_for_again_on_another_day_before_the_one_and_only_run(tmp_path, capsys):
    """回線の不調で取れなかった市場を、1 回だけの計算から、うっかり外さない。"""
    get, _ = yahoo(fail=("PL=F",))
    go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    assert "次は、別の日にもう一度 ./cfd trendvol --fetch（取れなかった分だけ取る）。2 回やっても取れない市場は、そのまま外して ./cfd trendvol --check" in capsys.readouterr().out
    get, asked = yahoo()
    go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    out = capsys.readouterr().out
    assert len(asked) == 1 and out.strip().endswith("取った 1・もう新しいのがあった 41・取れなかった 0。次は ./cfd trendvol --check")


def test_fetch_stops_after_three_refusals_in_a_row(tmp_path):
    get, asked = yahoo(fail="all")
    with pytest.raises(SystemExit, match="続けて 3 回.*今日はもう動かさない"):
        go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    assert len(asked) == 3


def test_the_command_is_wired_and_listed():
    text = (ROOT / "cfd").read_text(encoding="utf-8")
    assert "trendvol) need_venv; exec \"$PY\" scripts/trendvol_study.py \"$@\" ;;" in text
    assert any("trendvol" in t for t in text.splitlines() if not t.strip().startswith("trendvol)"))
