"""朝・昼の自動実行が、回線のつながる前にあきらめないこと（2026-12-31 の総点検。docs/crypto.md 6 章・docs/agents.md 12.6）。"""

import errno
import http.client
import importlib.util
import socket
import ssl
import urllib.error
from argparse import Namespace
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import netwait as W

ROOT = Path(__file__).resolve().parents[1]
NO_NAME = urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided, or not known"))


class Clock:
    """時計と待ち時間のかわり（本当には待たない）。"""

    def __init__(self, start="2026-12-25 06:30"):
        self.now, self.waits = pd.Timestamp(start), []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.waits.append(s)
        self.now += pd.Timedelta(seconds=s)


def _script(name):
    spec = importlib.util.spec_from_file_location(name + "_netwait", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("e, want", [
    (NO_NAME, True), (urllib.error.URLError("timed out"), True), (TimeoutError("read"), True), (ConnectionResetError(), True),
    (http.client.RemoteDisconnected("x"), True), (http.client.IncompleteRead(b""), True),
    (OSError(errno.ENETDOWN, "Network is down"), True), (OSError(errno.ENETUNREACH, "Network is unreachable"), True),   # 読み取りの途中は、URLError に包まれずに来る
    (OSError(errno.EHOSTUNREACH, "No route to host"), True), (ssl.SSLEOFError(8, "EOF occurred in violation of protocol"), True),
    (urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")), True),        # ログインの画面が出る Wi-Fi（カフェなど）
    (urllib.error.HTTPError("u", 503, "x", None, None), False),                                         # 相手までは届いている
    (OSError(errno.ENOSPC, "No space left on device"), False), (PermissionError("x"), False), (RuntimeError("HTTP 500"), False),
])
def test_only_a_missing_line_counts_as_offline(e, want):
    """回線の不調だけを「待てば直る」とみる。空き容量・サイトの断りは、今までどおり、すぐ止まって理由を残す。"""
    assert W.net_down(e) is want


def test_reachable_looks_up_the_name_only(monkeypatch):
    """相手のサイトには何も送らない。中継を使う設定のときは、名前は中継が引くので、待たずに進む（永遠に待たない）。"""
    asked = []
    monkeypatch.setattr(W.urllib.request, "getproxies", lambda: {})
    monkeypatch.setattr(W.socket, "getaddrinfo", lambda host, port, **k: asked.append((host, port)) or [1])
    assert W.reachable("api.coin.z.com") and asked == [("api.coin.z.com", 443)]

    def missing(*a, **k):
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    monkeypatch.setattr(W.socket, "getaddrinfo", missing)
    assert not W.reachable("api.coin.z.com")
    monkeypatch.setattr(W.urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:1"})
    assert W.reachable("api.coin.z.com")


def test_wait_looks_up_the_name_every_20_seconds_and_says_so_once():
    c, said, asked = Clock(), [], []

    def check(host):
        asked.append(host)
        return len(asked) > 5

    assert W.wait_for_net("api.coin.z.com", clock=c, sleep=c.sleep, check=check, log=said.append) is True
    assert c.waits == [20] * 5 and set(asked) == {"api.coin.z.com"}
    assert len(said) == 2 and "つながるまで待つ" in said[0] and "つながった" in said[1]              # 20 秒ごとに同じ行を書かない
    said.clear()
    assert W.wait_for_net("x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append) is True
    assert said == []                                                                                     # つながっている朝は、何も書かない


def test_wait_gives_up_at_the_limit_but_looks_once_more_after_a_long_sleep():
    c = Clock("2026-11-19 13:05")
    assert W.wait_for_net("x", until=pd.Timestamp("2026-11-19 15:05"), clock=c, sleep=c.sleep, check=lambda h: False,
                          log=lambda s: None) is False
    assert c.now == pd.Timestamp("2026-11-19 15:05")
    c, seen = Clock("2026-12-28 14:01"), []

    def nap(s):                                                                       # 待っている間に Mac が眠り、時刻を過ぎてから起きた
        c.now = pd.Timestamp("2026-12-28 15:30")

    def check(host):
        seen.append(host)
        return len(seen) == 2

    assert W.wait_for_net("x", until=pd.Timestamp("2026-12-28 15:05"), clock=c, sleep=nap, check=check, log=lambda s: None) is True


def test_run_when_online_tries_again_only_for_the_line_and_only_so_many_times():
    c, calls, said = Clock(), [], []

    def run():
        calls.append(1)
        if len(calls) < 3:
            raise NO_NAME
        return "記録した"

    assert W.run_when_online(run, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append) == "記録した"
    assert len(calls) == 3 and c.waits == [60, 120] and all("もう一度" in s for s in said)            # つながったのに途中で切れたら、間をあける
    calls.clear(), c.waits.clear()

    def refused():
        calls.append(1)
        raise RuntimeError("BTC_JPY の値段を取れなかった（HTTP 500）")

    with pytest.raises(RuntimeError, match="HTTP 500"):
        W.run_when_online(refused, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append)
    assert len(calls) == 1 and c.waits == []                                          # サイトの断りは、たたみかけない

    def never():
        calls.append(1)
        raise NO_NAME

    calls.clear()
    with pytest.raises(urllib.error.URLError):
        W.run_when_online(never, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append)
    assert len(calls) == W.TRIES and c.waits[:4] == [60, 120, 300, 600] and max(c.waits) == 1800
    calls.clear()
    c = Clock("2026-12-25 06:30")
    with pytest.raises(urllib.error.URLError):
        W.run_when_online(never, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append)
    assert pd.Timestamp("2026-12-25 22:00") < c.now < pd.Timestamp("2026-12-26 05:00")                 # 夜まで試すが、次の朝の回には重ねない
    calls.clear()
    with pytest.raises(urllib.error.URLError):
        W.run_when_online(never, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=said.append, tries=3)
    assert len(calls) == 3


def test_maintenance_is_waited_out_when_the_caller_says_so():
    c, calls = Clock("2027-01-09 09:30"), []                                          # 土曜の朝に Mac を開いた: GMO の定期メンテナンス（9〜11 時）

    def run():
        calls.append(1)
        if len(calls) < 4:
            raise RuntimeError("GMOコインの API が断った: [{'message_code': 'ERR-5201', 'message_string': 'MAINTENANCE. Please wait for a while'}]")
        return "記録した"

    crypto = _script("crypto_study")
    assert W.run_when_online(run, "x", clock=c, sleep=c.sleep, check=lambda h: True, log=lambda s: None, later=crypto.maintenance) == "記録した"
    assert len(calls) == 4
    # 相手の機械の不調（5xx）も、待てば直る。断り（403・429）と、日足が無い、は待たない
    assert crypto.maintenance(RuntimeError("BTC_JPY の日足を取れなかった（2026 年、HTTP 503）"))
    assert not any(crypto.maintenance(RuntimeError(x)) for x in ("BTC_JPY の値段を取れなかった（HTTP 429）", "BTC_JPY の値段を取れなかった（HTTP 403）",
                                                                "BTC_JPY の日足が 1 本も取れなかった（2018〜2026 年）"))
    assert not crypto.maintenance(OSError("HTTP 503"))


def test_the_morning_record_waits_for_the_line_and_the_report_does_not(tmp_path, monkeypatch, capsys):
    """2026-12-25・27・28・29 の朝 6:30 は、動いたが名前が引けずに、その場でやめていた。つながってから、その日の分を書く。"""
    from cfdbot import crypto as K

    mod, c, ran, up = _script("crypto_study"), Clock(), [], [False, False, True]
    monkeypatch.setattr(W, "reachable", lambda host: up.pop(0) if up else True)
    monkeypatch.setattr(W.time, "sleep", c.sleep)
    monkeypatch.setattr(W, "stay_awake", lambda s: ran.append(("起きている", s)))
    monkeypatch.setattr(K, "paper_run", lambda store, equity: ran.append(("記録", equity)))
    monkeypatch.setattr(mod, "run_extra", lambda store, equity, patient=False: ran.append(("他の通貨", equity, patient)))
    args = Namespace(root=str(tmp_path / "crypto"), equity=1_000_000, out=str(tmp_path / "out"), report=False, no_extra=False)
    mod.cmd_paper(args)
    awake = ("起きている", 300)                                                        # 動き始めと、つながった後の 2 回、5 分だけ眠らせない
    assert ran == [awake, awake, ("記録", 1_000_000), ("他の通貨", 1_000_000, True)] and c.waits == [20, 20]
    assert "つながるまで待つ" in capsys.readouterr().out
    ran.clear()
    monkeypatch.setattr(W, "reachable", lambda host: pytest.fail("--report は、回線を見ない"))
    mod.cmd_paper(Namespace(**{**vars(args), "report": True}))
    assert ran == []


def _paper(tmp_path, monkeypatch, run, extra=lambda store, equity: {"problems": [], "logged": 9}):
    from cfdbot import crypto as K

    mod, c = _script("crypto_study"), Clock()
    monkeypatch.setattr(W, "reachable", lambda host: True)
    monkeypatch.setattr(W.time, "sleep", c.sleep)
    monkeypatch.setattr(W, "stay_awake", lambda s: None)
    monkeypatch.setattr(K, "paper_run", run)
    monkeypatch.setattr(K, "paper_extra_run", extra)
    return mod, c, Namespace(root=str(tmp_path / "crypto"), equity=1_000_000, out=str(tmp_path / "out"), report=False, no_extra=False)


def test_the_morning_record_waits_out_the_maintenance_of_the_exchange(tmp_path, monkeypatch, capsys):
    tried = []

    def run(store, equity):
        tried.append(1)
        if len(tried) == 1:
            raise RuntimeError("GMOコインの API が断った: [{'message_code': 'ERR-5201', 'message_string': 'MAINTENANCE.'}]")

    mod, c, args = _paper(tmp_path, monkeypatch, run)
    mod.cmd_paper(args)
    assert len(tried) == 2 and c.waits == [60] and "他の通貨: 9 件を記録" in capsys.readouterr().out


def test_the_other_coins_are_tried_again_when_some_are_missing(tmp_path, monkeypatch, capsys):
    """他の通貨にも「途切れ 30 日で無効」の決まりがある。1 つ取れなかった・途中で回線が切れた朝も、その場であきらめない。"""
    seen = []

    def extra(store, equity):
        seen.append(1)
        if len(seen) == 1:
            raise NO_NAME
        return {"problems": ["SOL_JPY: 時間切れ"] if len(seen) == 2 else [], "logged": 8 if len(seen) == 2 else 1}

    mod, c, args = _paper(tmp_path, monkeypatch, lambda store, equity: None, extra)
    mod.cmd_paper(args)
    out = capsys.readouterr().out
    assert len(seen) == 3 and c.waits == [60, 120] and "他の通貨: 1 件を記録" in out
    seen.clear(), c.waits.clear()
    mod, c, args = _paper(tmp_path, monkeypatch, lambda store, equity: None, lambda store, equity: seen.append(1) or {"problems": ["SOL_JPY: 無い"], "logged": 0})
    mod.cmd_paper(args)                                                               # ずっとだめでも、BTC・ETH の記録と報告は済ませて、ふつうに終わる
    out = capsys.readouterr().out
    assert len(seen) == mod.EXTRA_TRIES <= 8 and "⚠ 他の通貨の記録に失敗（BTC・ETH の記録には影響なし）" in out and "SOL_JPY: 無い" in out
    seen.clear(), c.waits.clear()
    refused = {"problems": ["SOL_JPY: 値段を取れなかった（HTTP 429）"], "logged": 0}
    mod, c, args = _paper(tmp_path, monkeypatch, lambda store, equity: None, lambda store, equity: seen.append(1) or refused)
    mod.cmd_paper(args)                                                               # 断られたら、たたみかけない（次の朝に取る）
    assert len(seen) == 1 and c.waits == [] and "HTTP 429" in capsys.readouterr().out
    for mixed in (["SOL_JPY: 値段を取れなかった（HTTP 429）", "XRP_JPY: 値段を取れなかった（HTTP 503）"],               # ほかの不調と混じる朝・番号の無い断り
                  ["SOL_JPY: GMOコインの API が断った: [{'message_code': 'ERR-5003', 'message_string': 'Requests are too many.'}]"]):
        seen.clear(), c.waits.clear()
        refused["problems"] = mixed
        mod.cmd_paper(args)
        assert len(seen) == 1 and c.waits == []
        capsys.readouterr()


def test_a_morning_run_that_slept_past_the_next_6_00_writes_that_day_too(tmp_path, monkeypatch):
    """他の通貨をやり直す間に眠って、次の朝 6 時を過ぎると、その朝の 6:30 の合図は捨てられることがある。その日の分も書いてから終わる。"""
    ran = []
    mod, c, args = _paper(tmp_path, monkeypatch, lambda store, equity: ran.append(1))
    days = [pd.Timestamp("2026-12-30"), pd.Timestamp("2026-12-31"), pd.Timestamp("2026-12-31"), pd.Timestamp("2026-12-31")]
    monkeypatch.setattr(mod, "bar_day", lambda: days.pop(0))
    mod.cmd_paper(args)
    assert ran == [1, 1]
    days[:] = [pd.Timestamp("2026-12-31")] * 2
    ran.clear()
    mod.cmd_paper(args)
    assert ran == [1]
    days[:] = [pd.Timestamp(f"2026-12-{d}") for d in (28, 29, 29, 30, 30, 30)]           # 2 日続けて、やり直しの間に眠った
    ran.clear()
    mod.cmd_paper(args)
    assert ran == [1, 1, 1]
    monkeypatch.undo()
    real = _script("crypto_study")
    assert real.bar_day(pd.Timestamp("2026-12-31 05:59")) == pd.Timestamp("2026-12-30") and real.bar_day(pd.Timestamp("2026-12-31 06:00")) == pd.Timestamp("2026-12-31")


def test_two_morning_runs_do_not_write_at_the_same_time(tmp_path, monkeypatch, capsys):
    """朝の回が回線を待っている間に、手で重ねて動かしても、同じ日の行が 2 つにならない（日足のファイルもこわさない）。"""
    from cfdbot.crypto import PaperStore

    ran = []
    mod, c, args = _paper(tmp_path, monkeypatch, lambda store, equity: ran.append(1))
    with mod.only_one(PaperStore(args.root)) as first:
        assert first
        mod.cmd_paper(args)
        out = capsys.readouterr().out
        assert ran == [] and "もう 1 つの記録の回が動いている" in out and "# 記録だけの売買（暗号資産）" in out     # 報告は出す
    mod.cmd_paper(args)
    assert ran == [1]


def test_the_real_order_path_is_untouched(tmp_path, monkeypatch):
    """少額の本番（crypto live）は、今までどおり、回線が無ければその場で止まる（遅い時刻に注文を出さない）。"""
    from cfdbot import crypto as K

    mod = _script("crypto_study")
    monkeypatch.setattr(W, "reachable", lambda host: pytest.fail("本番の道は変えない"))

    def down(store, equity):
        raise NO_NAME

    monkeypatch.setattr(K, "paper_run", down)
    with pytest.raises(urllib.error.URLError):
        mod.cmd_live(Namespace(root=str(tmp_path), equity=1_000_000, no_paper=False, offline=True, real=False))


def test_stay_awake_is_short_and_never_stops_the_run(monkeypatch):
    import subprocess

    got = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: got.append((cmd, k)))
    W.stay_awake(300)
    quiet = subprocess.DEVNULL                                                        # 出力の口を渡すと、`| tail` を付けた命令が、眠らせない間（5〜15 分）返ってこない
    assert got == [(["caffeinate", "-i", "-s", "-t", "300"], {"stdin": quiet, "stdout": quiet, "stderr": quiet})]

    def missing(cmd, **k):
        raise FileNotFoundError("caffeinate")

    monkeypatch.setattr(subprocess, "Popen", missing)
    W.stay_awake(300)                                                                 # 無い機械でも止まらない
