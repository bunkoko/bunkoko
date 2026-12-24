"""./cfd jquants added（足す検証の点検と、1 回だけの計算）の試験。作ったファイルと、作った市場だけを使う。ネットには、つながない。"""

from __future__ import annotations

import json
import os
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import recheck
from cfdbot.added import checks as K
from cfdbot.added import judge as Q
from cfdbot.added import ready as A
from cfdbot.added import study as T
from tests import added_files as F
from tests import added_market as M
from tests import test_added_extra as X
from tests.test_survivorship import _script

LONG = pd.bdate_range("2017-06-01", "2025-06-30")


def yahoo(monkeypatch, index) -> list:
    """投資信託の日足の替え玉（Yahoo には、つながない）。返り値は、呼ばれた数を見るため。"""
    calls = []
    line = 100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0002, 0.01, len(index)))

    def fetch(ticker, since):
        calls.append(ticker)
        return pd.DataFrame({"date": index.strftime("%Y-%m-%d"), "open": line * 0.999, "close": line, "paid": 0.0})
    monkeypatch.setattr(A, "yahoo", fetch)
    return calls


def tool(monkeypatch, root, tmp_path, index):
    m = _script("jq_added")
    monkeypatch.setattr(J, "LOCK_FILE", tmp_path / "home" / "jquants.lock")
    monkeypatch.setattr(m, "_getter", lambda: (_ for _ in ()).throw(AssertionError("J-Quants につなごうとした")))
    days = tmp_path / "days.csv"
    days.write_text("Date\n" + "\n".join(index.strftime("%Y-%m-%d")) + "\n", encoding="utf-8")
    return m, ["added", "--dir", str(root), "--trading-days", str(days), "--out", str(tmp_path / "out")]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    index = pd.bdate_range("2024-01-04", "2025-12-30")
    return index[:60], F.write(tmp_path_factory.mktemp("jq"), F.cut(M.lively(index, n=30, seed=1), 60))


@pytest.fixture(scope="module")
def market():
    return M.ready_of(**M.lively(LONG, n=260, seed=5))


@pytest.fixture
def long(market, tmp_path, monkeypatch):
    """本物の大きさに近い長さ（8 年）の市場を、ファイルを読む所だけ替え玉にして、コマンドに渡す。"""
    root = tmp_path / "jq"
    J.save_state(root, {"version": 1, "items": {"bars": {f"{LONG[-1]:%Y-%m-%d}": {"status": 200, "rows": 1, "pages": 1, "plan": "premium"}}}})
    (root / recheck.MARKER).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(A, "prepare", lambda *a, **k: replace(market, root=root))
    monkeypatch.setattr(T, "record", lambda *a: [])
    return root


# --------------------------------------------------------------------------- 点検
def test_the_check_reads_the_files_shows_the_lines_and_writes_them_to_a_file(files, tmp_path, monkeypatch, capsys):
    index, root = files
    m, args = tool(monkeypatch, root, tmp_path, index)
    calls = yahoo(monkeypatch, index)
    out = m.main([*args, "--check"])
    shown = capsys.readouterr().out.splitlines()
    assert out.name == "added_check.txt" and out.parent.parent == tmp_path / "out" and out.read_text(encoding="utf-8").splitlines() == shown[:-1]
    assert shown[0].startswith("- 取得の記録: ") and any(x.startswith("- 日足: 2024-01-04〜") for x in shown) and any(x.startswith("- JM-39 ") for x in shown)
    assert str(out) in shown[-1] and shown[-1].startswith("⚠ が ") and "指令役に見せる" in shown[-1]    # 60 日分の作り物なので、止める線に、いくつも当たる
    assert not calls and not (root / T.MARKER).exists() and not (root / "added_1306.csv").exists()   # 点検だけのときは、どこにもつながない・印も置かない


def test_the_last_line_of_the_check_says_what_may_be_done_next(monkeypatch, tmp_path):
    (tmp_path / recheck.MARKER).write_text("{}", encoding="utf-8")
    clean, bad = K.Found(), K.Found()
    bad.stop((16, 22), "作った理由")
    path = tmp_path / "x.txt"
    assert T.next_step(clean, tmp_path, path).startswith("⚠ は無い。まだ計算しない") and str(path) in T.next_step(clean, tmp_path, path)
    line = T.next_step(bad, tmp_path, path)
    assert line.startswith("⚠ が 1 行ある（当たった番号: 16・22）") and "直そうとしない" in line and str(path) in line
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 16), before=116))
    assert "計算は ./cfd jquants added --trading-days data/jquants_days.csv（1 回だけ）" in T.next_step(clean, tmp_path, path) and "10・16" in T.next_step(clean, tmp_path, path)
    line = T.next_step(bad, tmp_path, path)                                           # 合図にある番号が、止める線に当たっている間は、先に指令役へ
    assert "計算は" not in line and "直そうとしない" in line and "合図のある番号のうち、指令役がまだ見ていない ⚠ のあるもの: 16。" in line
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 16), before=116, seen={"作った理由": (16,)}))
    line = T.next_step(bad, tmp_path, path)
    assert "計算は ./cfd jquants added --trading-days data/jquants_days.csv（1 回だけ）" in line      # 指令役が見て「進めてよい」とした番号だけなら、進める
    assert "指令役が、もう見て「進めてよい」とした番号: 16。" in line and "今回は計算しない番号: 22。" in line and "指令役に見せる" not in line
    bad.stop((16,), "合図の後に出た理由")
    line = T.next_step(bad, tmp_path, path)
    assert "計算は" not in line and "指令役がまだ見ていない ⚠ のあるもの: 16。" in line and "指令役に見せる" in line
    lost = K.Found(absent={16: "まだ取っていない", 26: "まだ取っていない"})             # 合図にある番号の、使うデータが無い間も、先に指令役へ
    assert "合図のある番号のうち、使うデータがまだ無いもの: 16。" in T.next_step(lost, tmp_path, path) and "計算は" not in T.next_step(lost, tmp_path, path)
    (tmp_path / T.MARKER).write_text(json.dumps({"10": {}, "16": {}}), encoding="utf-8")
    assert "もう済んでいる" in T.next_step(clean, tmp_path, path)
    (tmp_path / T.MARKER).write_text("{こわれた", encoding="utf-8")
    assert "まだ計算しない" in T.next_step(clean, tmp_path, path) and "読めない" in T.next_step(clean, tmp_path, path)
    (tmp_path / T.MARKER).unlink()
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 16), before=100))
    assert "まだ計算しない" in T.next_step(clean, tmp_path, path) and "最後の番号が 139" in T.next_step(clean, tmp_path, path)      # 止まる理由が、合図の書き誤りなら、それを言う
    (tmp_path / recheck.MARKER).unlink()                                              # 登録済みの 6 つが、まだ済んでいない間は、合図があっても「計算は…」と言わない
    line = T.next_step(clean, tmp_path, path)
    assert "まだ計算しない" in line and "6 つの計算が、まだ済んでいない" in line and "計算は ./cfd" not in line


def test_the_check_says_why_when_there_is_nothing_to_read(tmp_path, monkeypatch):
    m, args = tool(monkeypatch, tmp_path / "none", tmp_path, LONG[:40])
    with pytest.raises(SystemExit, match="止めた: 取ったものがまだ無い"):
        m.main([*args, "--check"])


# --------------------------------------------------------------------------- 計算
@pytest.mark.parametrize(("more", "word"), [(["--dry-run"], "--dry-run"), (["--max-calls", "5"], "--max-calls"), (["--from", "2008-05-07"], "--from"), (["--retry-empty"], "--retry-empty"),
                                            (["--check", "--dry-run"], "--dry-run"), (["--before", "116"], "--before"), (["--warnings-seen"], "--warnings-seen"),
                                            (["--today", "2027-01-10"], "--today"), (["--universe", "x.csv"], "--universe"), (["--days-file", "x.csv"], "--days-file")])
def test_an_argument_of_another_command_never_starts_the_only_computation(long, tmp_path, monkeypatch, more, word):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (22,), before=116))
    monkeypatch.setattr(T, "look", lambda *a, **k: (_ for _ in ()).throw(AssertionError("読み始めた")))
    with pytest.raises(SystemExit, match=f"止めた: {word} は、足す検証の点検と計算には使わない.*--fetch"):
        m.main([*args, *more])


def test_two_computations_never_run_at_the_same_time(long, tmp_path, monkeypatch):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    yahoo(monkeypatch, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (22,), before=116))
    held = []
    monkeypatch.setattr(T, "look", lambda *a, **k: held.append(J.LOCK_FILE.exists()) or (_ for _ in ()).throw(J.Stop("ここまで")))
    with pytest.raises(SystemExit, match="ここまで"):
        m.main(args)
    assert held == [True] and not J.LOCK_FILE.exists()                                # 計算の間だけ、印を置く（終わったら、止まっても消す）
    J.LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")                        # もう 1 本が動いている
    with pytest.raises(SystemExit, match="もう 1 本"):
        m.main(args)
    with pytest.raises(SystemExit, match="ここまで"):                                   # 点検だけなら、取得や計算と重なってもよい
        m.main([*args, "--check"])
    assert len(held) == 2 and J.LOCK_FILE.exists()


def test_nothing_is_computed_without_the_signal(files, tmp_path, monkeypatch, capsys):
    index, root = files
    m, args = tool(monkeypatch, root, tmp_path, index)
    monkeypatch.setattr(A, "prepare", lambda *a, **k: (_ for _ in ()).throw(AssertionError("読み始めた")))
    with pytest.raises(SystemExit, match="止めた: 登録済みの 6 つの計算が、まだ済んでいない"):
        m.main(args)
    other = tmp_path / "jq"
    J.save_state(other, J.load_state(root))
    (other / recheck.MARKER).write_text("{}", encoding="utf-8")
    m, args = tool(monkeypatch, other, tmp_path, index)
    for table in (args, [x.replace("days.csv", "nofile.csv") for x in args]):           # 合図が無いことを、営業日の表が読めないことより先に言う
        with pytest.raises(SystemExit, match="止めた: 指令役の「計算してよい」が、まだ道具に書かれていない"):
            m.main(table)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10,), before=116))
    with pytest.raises(SystemExit, match="止めた: --trading-days"):
        m.main([a for a in args if a != "--trading-days" and not a.endswith("days.csv")])
    assert capsys.readouterr().out == "" and not (other / T.MARKER).exists()


def test_the_command_checks_again_computes_once_and_says_where_the_report_is(long, tmp_path, monkeypatch, capsys):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    calls = yahoo(monkeypatch, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 22), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])                             # 作った市場は短いので、止める線には、いくつも当たる
    f = m.main(args)
    shown = capsys.readouterr().out
    assert f.name == "added.md" and f"報告: {f}" in shown and "1 回だけの計算は済んだ" in shown and str(long / T.MARKER) in shown
    text = f.read_text(encoding="utf-8")
    assert "- 取得の記録: ⚠ は無い" in text.split("## 5.")[1] and "| JM-10 " in text and "| JM-22 " in text and calls == ["1306.T"]
    assert set(json.loads((long / T.MARKER).read_text(encoding="utf-8"))) == {"10", "22"}
    with pytest.raises(SystemExit, match="止めた: 合図のある番号は、どれも、もう 1 回計算した"):
        m.main(args)


def test_a_failed_fetch_of_the_fund_stops_before_any_number_is_computed(long, tmp_path, monkeypatch):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10,), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])
    monkeypatch.setattr(A, "yahoo", lambda *a: (_ for _ in ()).throw(OSError("回線")))
    monkeypatch.setattr(T, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("計算を始めた")))
    with pytest.raises(SystemExit, match="止めた: 1306.T の日足を取れなかった"):
        m.main(args)
    assert not (long / T.MARKER).exists()


def test_when_every_number_is_stopped_nothing_is_written(long, tmp_path, monkeypatch):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    yahoo(monkeypatch, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (16, 22), before=116))
    found = K.Found()
    found.stop((16, 22), "作った理由")
    monkeypatch.setattr(K, "check", lambda r, numbers=None, log=None: (found, {}))
    with pytest.raises(SystemExit, match="止めた: 合図のある番号（16・22）が、どれも、止める線に当たっている.*作った理由"):
        m.main(args)
    assert not (long / T.MARKER).exists() and not list((tmp_path / "out").glob("*/added.md"))


def test_the_words_on_the_screen_never_carry_a_result_before_the_report_is_written(long, tmp_path, monkeypatch, capsys):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    yahoo(monkeypatch, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (22,), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])
    monkeypatch.setattr(T.P, "report", lambda *a, **k: (_ for _ in ()).throw(J.Stop("書けなかった")))
    with pytest.raises(SystemExit, match="止めた: 書けなかった"):
        m.main(args)
    shown = "".join(capsys.readouterr())
    assert not any(w in shown for w in (Q.GOOD, Q.UNSURE, Q.BAD)) and "t 値" not in shown.split("1 回だけの計算を始める")[1] and not (long / T.MARKER).exists()


# --------------------------------------------------------------------------- 別に取るデータ（--fetch）
def fetcher(monkeypatch, tmp_path):
    """もとのデータの取得の記録だけを置いた場所と、作り物の相手。同時に 1 本の印は、試験の場所に置く。投資信託の日足も、替え玉。"""
    monkeypatch.setattr(J, "LOCK_FILE", tmp_path / "home" / "jquants.lock")
    yahoo(monkeypatch, pd.DatetimeIndex(X.DAYS))
    m, root = _script("jq_added"), X.basis(tmp_path / "jq")
    locked = []
    site = X.Site(lambda path, params: locked.append(J.LOCK_FILE.exists()))
    run = lambda *more, getter=site: m.main(["added", "--fetch", "--dir", str(root), "--out", str(tmp_path / "out"), "--today", "2027-01-20", *more], getter=getter, sleep=lambda s: None)
    return run, site, locked


def test_the_extra_data_goes_beside_the_main_data_one_process_at_a_time(tmp_path, monkeypatch, capsys):
    run, site, locked = fetcher(monkeypatch, tmp_path)
    assert run() == tmp_path / "jq_added"
    shown = capsys.readouterr().out
    assert locked and all(locked) and not J.LOCK_FILE.exists()
    assert (tmp_path / "jq_added" / "details").is_dir() and not (tmp_path / "jq" / "details").exists()
    assert "頼まれた分は終わった" in shown and "⚠ は無い。頼む日は、全部取れている" in shown.splitlines()[-1] and X.SECRET not in shown
    many = len(site.calls)
    run()
    assert len(site.calls) == many                                                    # もう 1 度動かしても、取った分は頼まない


def test_an_argument_that_the_extra_fetch_would_ignore_is_refused(tmp_path, monkeypatch):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    for more, word in ((("--from", "2026-12-01"), "--from"), (("--plan", "premium"), "--plan"), (("--retry-empty",), "--retry-empty"),
                       (("--trading-days", "x.csv"), "--trading-days"), (("--universe", "x.csv"), "--universe"), (("--days-file", "x.csv"), "--days-file")):
        with pytest.raises(SystemExit, match=f"止めた: {word} は、足す検証の、別のデータの取得には使わない"):
            run(*more)
    assert not site.calls


def test_the_funds_are_fetched_with_the_extra_data_and_a_failure_is_only_a_line(tmp_path, monkeypatch, capsys):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    good = A.yahoo
    monkeypatch.setattr(A, "yahoo", lambda ticker, since: good(ticker, since) if ticker == A.FUND else (_ for _ in ()).throw(OSError("回線")))
    run()
    shown = capsys.readouterr().out.splitlines()
    assert "- 投資信託の日足（1306.T）: 取れている" in shown and any(x.startswith("- 投資信託の日足（1321.T）: ⚠ まだ無い（1321.T の日足を取れなかった（OSError: 回線）") for x in shown)
    assert shown[-1].startswith("⚠ まだ取っていない分がある") and "同じコマンドで" in shown[-1] and "は無い。頼む日は" not in shown[-1]
    monkeypatch.setattr(A, "yahoo", good)
    many = len(site.calls)
    run()
    shown = capsys.readouterr().out.splitlines()
    assert "- 投資信託の日足（1321.T）: 取れている" in shown and "⚠ は無い" in shown[-1] and len(site.calls) == many
    assert (tmp_path / "jq" / "added_1306.csv").exists() and (tmp_path / "jq" / "added_1321.csv").exists()


def test_the_first_look_writes_the_names_to_a_file(tmp_path, monkeypatch, capsys):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    f = run("--check")
    shown = capsys.readouterr().out.splitlines()
    assert f.name == "added_names.txt" and f.read_text(encoding="utf-8").splitlines() == shown[:-1] and str(f) in shown[-1]
    assert len(site.calls) < 30 and any("Current assets" in x for x in shown) and "続きを取ってよい" in shown[-2]


def test_the_plan_of_the_fetch_can_be_seen_without_connecting(tmp_path, monkeypatch, capsys):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    run("--dry-run", getter=None)
    shown = capsys.readouterr().out
    assert "くわしい決算（番号 4・5・6）: 頼む日 20" in shown and "- 投資信託の日足（1306.T）: ⚠ まだ無い\n" in shown
    assert not site.calls and not (tmp_path / "jq_added").exists() and not list((tmp_path / "jq").glob("added_*"))


def test_the_fetch_says_why_it_stopped(tmp_path, monkeypatch, capsys):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    run("--max-calls", "5")
    shown = capsys.readouterr().out
    assert "止めた: 呼び出しの上限（5 回）" in shown and "⚠ まだ取っていない分がある" in shown.splitlines()[-1]
    m = _script("jq_added")
    with pytest.raises(SystemExit, match="まだ無い"):
        m.main(["added", "--fetch", "--dir", str(tmp_path / "none")], getter=site, sleep=lambda s: None)
