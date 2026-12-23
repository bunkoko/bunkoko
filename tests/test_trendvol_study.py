"""AX-8 を 1 回だけ計算する道具（scripts/trendvol_study.py）。作ったデータだけ。Yahoo には取りに行かない（取る関数を差し替える）。"""

import importlib.util
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import optvol as V
from cfdbot import trendvol as T
from cfdbot.universe import BY_KEY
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
    (tmp_path / "data").mkdir()
    folder = tmp_path / "data" / "trendvol"
    folder.mkdir()
    for p in shared.glob("*.csv"):
        (folder / p.name).symlink_to(p)
    return tmp_path


@pytest.fixture(autouse=True)
def before_the_result_is_written(monkeypatch):
    """道具を動かす試験は、記録する前の形（RESULT が空）で動かす。1 回計算して RESULT に書いた後も、そのまま通るように。"""
    monkeypatch.setattr(T, "RESULT", {})


def go(root, *argv, today=TODAY, **kw):
    return load_script().main(list(argv), root=root, today=today, **kw)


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


def test_old_prices_alone_are_fetched_again_before_bothering_the_commander(root, capsys):
    """点検から日がたつと、全部の市場が「古い」になる。取り直すだけで消えるので、先にそれをする。"""
    late = TODAY + pd.Timedelta(days=20)
    first = "先に ./cfd trendvol --fetch で取り直して、もう一度 --check"
    go(root, "--check", today=late)
    out = capsys.readouterr().out.strip().splitlines()
    assert sum(t.startswith("⚠") for t in out) == 1 and "⚠ 4" in "".join(out)
    assert first in out[-1] and "それでも ⚠ が残るときだけ" in out[-1] and "指令役に見せる" in out[-1]
    with pytest.raises(SystemExit, match=f"(?s)⚠ 4.*何も計算していない.*{first}"):
        go(root, today=late)
    assert not (root / T.MARKER).exists()
    (root / "data/trendvol/SILVER.csv").unlink()                                    # ほかの ⚠ があっても、先に取り直す（一緒に消えることがある）
    capsys.readouterr()
    go(root, "--check", today=late)
    out = capsys.readouterr().out.strip().splitlines()
    assert sum(t.startswith("⚠") for t in out) == 2 and first in out[-1]
    with pytest.raises(SystemExit) as e:                                             # 指令役が ⚠ 4 を見た後は、残りの ⚠ のことだけを言う
        go(root, "--warnings-seen", "4", today=late)
    assert "⚠ 1" in str(e.value) and first not in str(e.value) and "指令役に見せる" in str(e.value)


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


AGAIN = "今日はもう動かさない。別の日に、もう一度 ./cfd trendvol --fetch（取れなかった分だけ取る）"
LEAVE = "どれも、別の日にも取れなかった市場なので、もう取りに行かない。次は ./cfd trendvol --check（外すかどうかは、道具が決める）"
ASK = "3 日やっても、そろわない。もう動かさずに、出た行を docs/trend_vol.md の 9 章に書き写して、指令役に見せる"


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
    assert "取れなかった 1（プラチナ）" in out and out.strip().endswith(AGAIN) and not (folder / "PLATINUM.csv").exists()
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
    assert len(asked) == 3 and [p.name for p in (tmp_path / "data" / "trendvol").glob("*")] == ["fetch_failed.json"]      # 残るのは、取れなかった日の控えだけ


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
    assert capsys.readouterr().out.strip().endswith(AGAIN)
    get, asked = yahoo()
    go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    out = capsys.readouterr().out
    assert len(asked) == 1 and out.strip().endswith("取った 1・もう新しいのがあった 41・取れなかった 0。次は ./cfd trendvol --check")


def test_fetch_stops_after_three_refusals_in_a_row(tmp_path):
    get, asked = yahoo(fail="all")
    with pytest.raises(SystemExit, match="続けて 3 回.*" + re.escape(AGAIN)):
        go(tmp_path, "--fetch", get=get, wait=lambda s: None)
    assert len(asked) == 3


def fetch_on(root, day, fail, capsys):
    """day 日後に取りに行って、（聞いた市場, 終わりの行）を返す。"""
    get, asked = yahoo(fail=fail)
    try:
        go(root, "--fetch", today=TODAY + pd.Timedelta(days=day), get=get, wait=lambda s: None)
        last = capsys.readouterr().out.strip().splitlines()[-1]
    except SystemExit as e:
        last = str(e)
    return [t for t, _ in asked], last


def test_markets_that_fail_on_two_different_days_are_left_out(tmp_path, capsys):
    """2 回やっても取れない市場は、外して点検へ。何回めかは、道具が覚えている（別の日の会話からは分からないため）。"""
    assert fetch_on(tmp_path, 0, ("PL=F",), capsys)[1].endswith(AGAIN)
    assert fetch_on(tmp_path, 0, ("PL=F",), capsys)[1].endswith(AGAIN)                # 同じ日に 2 度動かしても、まだ 1 回め
    asked, last = fetch_on(tmp_path, 1, ("PL=F",), capsys)
    assert asked == ["PL=F"] and "取れなかった 1（プラチナ）" in last and last.endswith(LEAVE)


def test_three_markets_that_never_come_do_not_stop_the_test_for_ever(tmp_path, capsys):
    """1 日めは間に取れた市場があるので「続けて 3 回」にならず、2 日めは残りの 3 つだけが続けて失敗する。そこで行き止まりにしない。"""
    gone = ("PL=F", "EURJPY=X", "8604.T")
    assert fetch_on(tmp_path, 0, gone, capsys)[1].endswith(AGAIN)
    asked, last = fetch_on(tmp_path, 1, gone, capsys)
    assert sorted(asked) == sorted(gone) and "続けて 3 回" in last and last.endswith(LEAVE)


def test_markets_not_asked_for_yet_come_before_the_ones_that_failed(tmp_path, capsys):
    """並んだ 3 つがいつも取れないと、その後ろの市場に、いつまでも届かない。別の日は、まだ聞いていない市場から。"""
    gone = ("PL=F", "PA=F", "RB=F")
    assert [T.KEYS.index(k) for k in ("PLATINUM", "PALLADIUM", "GASOLINE")] == [2, 3, 4]
    asked, last = fetch_on(tmp_path, 0, gone, capsys)
    assert len(asked) == 5 and "続けて 3 回" in last and last.endswith(AGAIN)
    asked, last = fetch_on(tmp_path, 1, gone, capsys)
    assert len(asked) == 40 and tuple(asked[-3:]) == gone and last.endswith(LEAVE)


@pytest.mark.parametrize("gone, days", [
    (("PL=F", "RB=F", "EURJPY=X", "8604.T"), 3),                                      # 1 日め: 4 つとも 1 回め。2 日め: 3 つで止まる。3 日め: 残りの 1 つ
    (("PL=F", "RB=F", "EURJPY=X", "8604.T", "9984.T", "ZB=F"), 3),
    (("PL=F", "RB=F", "EURJPY=X", "8604.T", "9984.T", "ZB=F", "SI=F"), 4),
])
def test_many_markets_that_never_come_do_not_stop_the_test_for_ever(tmp_path, capsys, gone, days):
    """続けて 3 回で止まるので、いつも同じ 3 つから頼み直すと、残りが「2 日め」にならない。取れなかった日の少ない市場から頼む。"""
    assert all(t in {BY_KEY[k].ticker for k in T.KEYS} for t in gone)
    last = ""
    for day in range(days):
        assert not last.endswith(LEAVE)
        last = fetch_on(tmp_path, day, gone, capsys)[1]
    assert last.endswith(LEAVE)


def test_a_market_that_failed_once_is_asked_again_even_next_to_three_that_never_come(tmp_path, capsys):
    """1 日だけの不調だった市場を、いつも取れない 3 つのとなりにあるせいで、聞き直さないまま外さない。"""
    gone = ("PL=F", "EURJPY=X", "8604.T")
    fetch_on(tmp_path, 0, (*gone, "GE"), capsys)
    fetch_on(tmp_path, 1, gone, capsys)
    asked, last = fetch_on(tmp_path, 2, gone, capsys)
    assert asked[0] == "GE" and last.endswith(LEAVE) and T.path(tmp_path / "data", "GE").exists()


def test_a_line_refused_on_three_days_goes_to_the_commander_and_drops_nothing(tmp_path, capsys):
    """待っても直らない理由で断られ続けるとき、「別の日に、もう一度」を何度も言わせない。聞いていない市場は、外さない。"""
    for day, said in ((0, AGAIN), (1, AGAIN), (2, ASK), (3, ASK)):
        asked, last = fetch_on(tmp_path, day, "all", capsys)
        assert len(asked) == 3 and last.endswith(said)
    asked, last = fetch_on(tmp_path, 4, (), capsys)                                  # 直れば、そのまま続きから
    assert len(asked) == 42 and last.endswith("取れなかった 0。次は ./cfd trendvol --check")


def test_the_three_days_are_counted_anew_after_the_fetch_was_finished(tmp_path, capsys):
    """外して点検へ進んだ後、ずっと後の取り直しで 1 日だけ断られても、「3 日やっても」とは言わない。"""
    gone = ("PL=F", "RB=F", "EURJPY=X", "8604.T")
    assert [fetch_on(tmp_path, d, gone, capsys)[1].endswith(t) for d, t in ((0, AGAIN), (1, AGAIN), (2, LEAVE))] == [True] * 3
    assert fetch_on(tmp_path, 30, "all", capsys)[1].endswith(AGAIN)
    assert fetch_on(tmp_path, 31, "all", capsys)[1].endswith(AGAIN)
    assert fetch_on(tmp_path, 32, "all", capsys)[1].endswith(ASK)


def test_a_market_that_came_back_starts_from_zero(tmp_path, capsys):
    fetch_on(tmp_path, 0, ("PL=F",), capsys)
    fetch_on(tmp_path, 1, (), capsys)                                                # 取れた
    late = 40                                                                       # 古くなったので、また全部を取りに行く
    assert fetch_on(tmp_path, late, ("PL=F",), capsys)[1].endswith(AGAIN)


def test_a_broken_memory_of_failures_is_only_forgotten(tmp_path, capsys):
    fetch_on(tmp_path, 0, ("PL=F",), capsys)
    (tmp_path / "data" / "trendvol" / "fetch_failed.json").write_text("{", encoding="utf-8")
    assert fetch_on(tmp_path, 1, ("PL=F",), capsys)[1].endswith(AGAIN)


def test_the_command_is_wired_and_listed():
    text = (ROOT / "cfd").read_text(encoding="utf-8")
    assert "trendvol) need_venv; exec \"$PY\" scripts/trendvol_study.py \"$@\" ;;" in text
    assert any("trendvol" in t for t in text.splitlines() if not t.strip().startswith("trendvol)"))
