"""./cfd jquants added（足す検証の点検と、1 回だけの計算）の試験。作ったファイルと、作った市場だけを使う。ネットには、つながない。"""

from __future__ import annotations

import json
import os
from dataclasses import replace

import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import recheck
from cfdbot.added import checks as K
from cfdbot.added import drill
from cfdbot.added import judge as Q
from cfdbot.added import ready as A
from cfdbot.added import study as T
from tests import added_files as F
from tests import added_market as M
from tests import test_added_extra as X
from tests.test_survivorship import _script

LONG = pd.bdate_range("2017-06-01", "2025-06-30")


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
    out = m.main([*args, "--check"])
    shown = capsys.readouterr().out.splitlines()
    assert out.name == "added_check.txt" and out.parent.parent == tmp_path / "out" and out.read_text(encoding="utf-8").splitlines() == shown          # いちばん終わりの行も、書き写すファイルに入れる
    assert shown[0].startswith("- 取得の記録: ") and any(x.startswith("- 日足: 2024-01-04〜") for x in shown) and any(x.startswith("- JM-39 ") for x in shown)
    assert sum(x.startswith("- 計算の通しの予行") for x in shown) == 1                # 計算の道も、でたらめな値段で、最後まで動かしてみる
    assert str(out) in shown[-1] and shown[-1].startswith("⚠ が ") and "指令役に見せる" in shown[-1]    # 60 日分の作り物なので、止める線に、いくつも当たる
    assert not (root / T.MARKER).exists()                                             # 点検だけのときは、印を置かない


def test_the_finished_lines_are_already_in_the_file_when_the_rehearsal_is_cut_off(files, tmp_path, monkeypatch, capsys):
    index, root = files
    m, args = tool(monkeypatch, root, tmp_path, index)

    def cut(r, found, plans, log=None):
        found.say("- 予行の行")
        raise KeyboardInterrupt
    monkeypatch.setattr(drill, "run", cut)
    with pytest.raises(KeyboardInterrupt):
        m.main([*args, "--check"])
    f, = (tmp_path / "out").glob("*/added_check.txt")
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("- 取得の記録: ") and any(x.startswith("- JM-39 ") for x in lines) and any(x.startswith("⚠ ") for x in lines) and "- 予行の行" not in lines
    assert lines[-1].startswith("（計算の通しの予行を始める前まで") and "この行が残っていたら" in lines[-1]
    said = capsys.readouterr()
    assert said.out == "" and str(f) in said.err                                       # 切れたときに、どのファイルを見ればよいかが、記録に残っている


def test_a_warning_of_the_fetch_record_is_counted_in_the_last_line(monkeypatch, tmp_path):
    (tmp_path / recheck.MARKER).write_text("{}", encoding="utf-8")
    found, path = K.Found(record=["⚠ 月末の一覧が無い月 1: 2024-12-30"]), tmp_path / "x.txt"
    line = T.next_step(found, tmp_path, path)
    assert line.startswith("取得の記録に ⚠ が 1 行ある（1 行目）。直そうとしない。") and "⚠ は無い" not in line and "まだ計算しない（指令役が、点検の行を見て、合図を書くまで待つ）" in line
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 16), before=116))
    line = T.next_step(found, tmp_path, path)                                         # 合図があっても、記録に ⚠ がある間は、「計算は…」と言わない（計算の側でも止まる）
    assert "計算は ./cfd" not in line and "まだ計算しない（理由: 取得の記録に ⚠ がある）" in line and "指令役に見せる" in line
    found.stop((22,), "作った理由")
    line = T.next_step(found, tmp_path, path)
    assert line.startswith("⚠ が 1 行ある（当たった番号: 22）。取得の記録にも ⚠ が 1 行ある（1 行目）。") and "計算は ./cfd" not in line


def test_the_look_carries_the_warnings_of_the_record(files, monkeypatch):
    index, root = files
    monkeypatch.setattr(T, "record", lambda *a: ["⚠ 作った記録の知らせ"])
    found = T.look(root, None)[1]
    assert found.record == ["⚠ 作った記録の知らせ"] and "⚠ 作った記録の知らせ" in found.lines[0]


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
    (tmp_path / recheck.MARKER).write_text(json.dumps({"before": 110, "done": ["S-E1", "S-F1", "S-J7", "S-M2b", "S-C3", "S-E1s"]}), encoding="utf-8")
    for before, why in ((100, "もう使った通し番号（116）より小さい"), (117, "最後の番号が 156")):                                   # 止まる理由が、合図の書き誤りなら、それを言う
        monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 16), before=before))
        assert "まだ計算しない" in T.next_step(clean, tmp_path, path) and why in T.next_step(clean, tmp_path, path)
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


def test_the_one_time_computation_does_not_rehearse(long, tmp_path, monkeypatch, capsys):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (22,), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])
    monkeypatch.setattr(drill, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("予行を始めた")))
    assert "- 計算の通しの予行" not in m.main(args).read_text(encoding="utf-8") and "予行" not in "".join(capsys.readouterr())


def test_two_computations_never_run_at_the_same_time(long, tmp_path, monkeypatch):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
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
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (10, 22), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])                             # 作った市場は短いので、止める線には、いくつも当たる
    f = m.main(args)
    shown = capsys.readouterr().out
    assert f.name == "added.md" and f"報告: {f}" in shown and "1 回だけの計算は済んだ" in shown and str(long / T.MARKER) in shown
    text = f.read_text(encoding="utf-8")
    assert "- 取得の記録: ⚠ は無い" in text.split("## 5.")[1] and "| JM-10 " in text and "| JM-22 " in text
    assert set(json.loads((long / T.MARKER).read_text(encoding="utf-8"))) == {"10", "22"}
    with pytest.raises(SystemExit, match="止めた: 合図のある番号は、どれも、もう 1 回計算した"):
        m.main(args)


def test_when_every_number_is_stopped_nothing_is_written(long, tmp_path, monkeypatch):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (16, 22), before=116))
    found = K.Found()
    found.stop((16, 22), "作った理由")
    monkeypatch.setattr(K, "check", lambda r, numbers=None, log=None: (found, {}))
    with pytest.raises(SystemExit, match="止めた: 合図のある番号（16・22）が、どれも、止める線に当たっている.*作った理由"):
        m.main(args)
    assert not (long / T.MARKER).exists() and not list((tmp_path / "out").glob("*/added.md"))


def test_the_words_on_the_screen_never_carry_a_result_before_the_report_is_written(long, tmp_path, monkeypatch, capsys):
    m, args = tool(monkeypatch, long, tmp_path, LONG)
    monkeypatch.setattr(T, "GO", T.Go("2027-01-10", (22,), before=116))
    monkeypatch.setattr(T, "unseen", lambda found, n: [])
    monkeypatch.setattr(T.P, "report", lambda *a, **k: (_ for _ in ()).throw(J.Stop("書けなかった")))
    with pytest.raises(SystemExit, match="止めた: 書けなかった"):
        m.main(args)
    shown = "".join(capsys.readouterr())
    assert not any(w in shown for w in (Q.GOOD, Q.UNSURE, Q.BAD)) and "t 値" not in shown.split("1 回だけの計算を始める")[1] and not (long / T.MARKER).exists()


# --------------------------------------------------------------------------- 別に取るデータ（--fetch）
def fetcher(monkeypatch, tmp_path):
    """もとのデータの取得の記録だけを置いた場所と、作り物の相手。同時に 1 本の印は、試験の場所に置く。"""
    monkeypatch.setattr(J, "LOCK_FILE", tmp_path / "home" / "jquants.lock")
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
    assert "頼まれた分は終わった" in shown.splitlines()[-1] and "⚠ は無い。頼む日は、全部取れている" in shown.splitlines()[-2] and X.SECRET not in shown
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
    assert "くわしい決算（番号 4・5・6）: 頼む日 20" in shown and "まだ取っていない分がある" in shown.splitlines()[-1]
    assert not site.calls and not (tmp_path / "jq_added").exists() and not list((tmp_path / "jq").glob("added_*"))


def test_the_fetch_says_why_it_stopped(tmp_path, monkeypatch, capsys):
    run, site, _ = fetcher(monkeypatch, tmp_path)
    run("--max-calls", "5")
    shown = capsys.readouterr().out
    assert "止めた: 呼び出しの上限（5 回）" in shown.splitlines()[-1] and "⚠ まだ取っていない分がある" in shown.splitlines()[-2]     # 止まった理由は、いちばん最後（記録の終わりの数行だけを見ても分かる）
    m = _script("jq_added")
    with pytest.raises(SystemExit, match="まだ無い"):
        m.main(["added", "--fetch", "--dir", str(tmp_path / "none")], getter=site, sleep=lambda s: None)
