"""回線がつながるまで待つ（毎朝・毎昼の自動実行のため）。

2026-12-31 の総点検で分かったこと: 暗号資産の朝の記録が抜けた 7 日は、どれも、6:30 に動いたが、回線がまだつながっておらず
（名前が引けない。Mac が起きた直後とみられる）、その場でやめていた。株の昼の自動実行にも、同じ日があった。

待っている間にするのは、名前を引けるかを見ることだけ（相手のサイトには、何も送らない）。
"""

from __future__ import annotations

import errno
import http.client
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Callable

import pandas as pd

STEP = 20.0                          # 名前を引いてみる間（秒）
PAUSES = (60, 120, 300, 600, 600, 600, 1800)   # つながったのに取れなかったとき・相手がメンテナンス中のときに、次に試すまでの間（秒）
TRIES = 40                           # 同じ回で試す数（間は長くても 30 分。全部で 17 時間ほど ＝ 朝 6:30 に始めた回が、その日の夜まで。次の朝の回には重ねない）
AWAKE = 300                          # 起きた直後に、また眠ってしまわないように、眠らせない秒数
LINE_LOST = {errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTDOWN, errno.EHOSTUNREACH}   # 読み取りの途中で回線が落ちたときの番号


def _say(text: str) -> None:
    print(text, flush=True)          # 自動実行の記録（run.log）に、すぐ残す


def jst_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None)


def net_down(e: BaseException) -> bool:
    """回線が無い・途中で切れた、か。待っても直らないもの（空き容量・サイトの断り）は含めない。

    証明書の誤りは含める: ログインの画面が出る Wi-Fi（カフェなど）では、つなぎ終わるまで、この誤りになる。
    """
    if isinstance(e, urllib.error.HTTPError):
        return False
    return (isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead, ssl.SSLError))
            or (isinstance(e, OSError) and e.errno in LINE_LOST))


def reachable(host: str) -> bool:
    """名前が引けるか。中継（proxy）を使う設定なら、名前は中継が引くので、確かめずに進む。"""
    if urllib.request.getproxies().get("https"):
        return True
    try:
        socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        return True
    except OSError:
        return False


def stay_awake(seconds: float) -> None:
    """短い間だけ、Mac を眠らせない（ふたを閉じた Mac は、それでも眠ることがある）。caffeinate の無い機械では、そのまま続ける。"""
    import subprocess

    quiet = subprocess.DEVNULL       # 出力の口を渡さない（渡すと、`| tail` を付けて動かした命令が、眠らせない間ずっと返ってこない）
    try:
        subprocess.Popen(["caffeinate", "-i", "-s", "-t", str(int(seconds))], stdin=quiet, stdout=quiet, stderr=quiet)
    except OSError:
        pass


def wait_for_net(host: str, until: pd.Timestamp | None = None, awake: float = 0.0, clock: Callable[[], pd.Timestamp] | None = None,
                 sleep: Callable[[float], None] | None = None, check: Callable[[str], bool] | None = None,
                 log: Callable[[str], None] = _say) -> bool:
    """名前が引けるまで待つ。引けたら True。until（日本時間）を過ぎても引けなければ False。

    待っている間に Mac が眠って until を過ぎたときも、起きた後に 1 回は見る。
    """
    clock, sleep, check = clock or jst_now, sleep or time.sleep, check or reachable
    if awake:
        stay_awake(awake)
    if check(host):
        return True
    log(f"[{clock():%m-%d %H:%M}] 回線がまだつながっていない（名前が引けない）。つながるまで待つ" + (f"（{until:%H:%M} まで）" if until is not None else ""))
    while until is None or clock() < until:
        sleep(STEP)
        if check(host):
            log(f"[{clock():%m-%d %H:%M}] 回線がつながった。続ける")
            if awake:
                stay_awake(awake)
            return True
    return False


def run_when_online(run: Callable[[], object], host: str, awake: float = 0.0, later: Callable[[BaseException], bool] | None = None,
                    clock: Callable[[], pd.Timestamp] | None = None, sleep: Callable[[float], None] | None = None,
                    check: Callable[[str], bool] | None = None, log: Callable[[str], None] = _say, tries: int = TRIES):
    """回線がつながるのを待ってから run() を動かす。途中で回線が切れたとき（と、later が「後でなら直る」と言う誤り）は、間をあけてやり直す。

    ほかの誤りは、そのまま上げる（たたみかけない）。run は、何度動かしても同じ結果になるものだけを渡す。
    """
    sleep = sleep or time.sleep
    for k in range(tries):
        wait_for_net(host, awake=awake, clock=clock, sleep=sleep, check=check, log=log)
        try:
            return run()
        except Exception as e:  # noqa: BLE001
            if k == tries - 1 or not (net_down(e) or (later is not None and later(e))):
                raise
            pause = PAUSES[min(k, len(PAUSES) - 1)]
            log(f"取れなかった（{type(e).__name__}: {str(e)[:120]}）。{pause // 60} 分後にもう一度")
            sleep(pause)
