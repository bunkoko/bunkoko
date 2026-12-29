"""動く場面の絵（SVG の中の動き）を、画面に出せる短い動画にする（docs/m6_design.md「場面の絵」）。

絵は SVG 1 枚で、動きも SVG の中に書く（`<animate>`・`<animateTransform>`）。オーナーが確かめの
ページで見る絵と、動画に入る絵が同じファイルになる。根の要素に、次の 2 つを秒で書く。

- data-play：頭から 1 回だけ動く長さ（「渡す・置く・開ける」のように、一度で終わる動作）
- data-loop：そのあとくり返す 1 周の長さ（「こぐ・歩く・雨が降る」のように、続くのが自然な動作）

data-loop が無ければ、1 回動いて最後の姿で止まる。どちらも無い絵は、動かない絵（scenes.py が
画像に撮る）。Chromium で時刻を決めて 1 コマずつ撮り、ffmpeg で動画にする。同じ絵・同じ大きさの
動画があれば、作り直さない。
"""

from __future__ import annotations

import base64
import hashlib
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from koten.render.ffmpeg import SAY_BT709, TO_BT709
from koten.visuals.cards import DESIGN_HEIGHT, CardError, _browser, _new_page, safe_name

MAX_PLAY = 8.0  # 1 回だけの動きの長さの上限（秒）
MAX_LOOP = 5.0  # くり返す 1 周の長さの上限（ffmpeg が 1 周分のコマをメモリに持つ）
_PAGE = (
    "<style>html,body{margin:0;background:#1c2024}"
    "svg{display:block;width:100vw;height:100vh}</style>"
)


@dataclass(frozen=True)
class Motion:
    play: float  # 頭から 1 回だけ動く秒数
    loop: float  # そのあとくり返す秒数（0 なら止まる）


@dataclass(frozen=True)
class Clip:
    """できた動画（media からの相対パス）と、くり返すコマ（1 コマなら最後の姿で止まる）。"""

    path: str
    loop_from: int
    loop_len: int


def read_motion(svg: str) -> Motion | None:
    """根の要素の data-play・data-loop。動かない絵は None。数でない・長すぎるときは ValueError。"""
    head = re.search(r"<svg\b[^>]*>", svg)
    found = dict(re.findall(r'\bdata-(play|loop)="([^"]*)"', head.group(0) if head else ""))
    if not found:
        return None
    try:
        play, loop = (float(found.get(k, "0")) for k in ("play", "loop"))
    except ValueError as e:
        raise ValueError("data-play・data-loop は秒の数で書く") from e
    if not (0 <= play <= MAX_PLAY and 0 <= loop <= MAX_LOOP and play + loop > 0):
        raise ValueError(
            f"動きの長さが範囲の外（1 回だけの動きは {MAX_PLAY:g} 秒まで、くり返す 1 周は"
            f" {MAX_LOOP:g} 秒まで）"
        )
    return Motion(play, loop)


def render_moving(
    pictures: Mapping[str, Path],
    media: Path,
    *,
    width: int,
    height: int,
    fps: int,
    ffmpeg: str = "ffmpeg",
    log: Callable[[str], None] = print,
) -> dict[str, Clip]:
    """動く絵（名前 → SVG）を scenes/<名前>-<指紋>.mp4 にし、名前 → Clip を返す。"""
    out: dict[str, Clip] = {}
    todo: list[tuple[str, str, int, Path]] = []  # 名前・SVG・コマの数・動画
    for name, path in pictures.items():
        svg = path.read_text("utf-8")
        motion = read_motion(svg)
        if motion is None:
            raise ValueError(f"{path.name} は動かない絵です")
        first, around = round(motion.play * fps), round(motion.loop * fps)
        frames = first + (around or 1)  # 止まる絵は、最後の姿を 1 コマ足す
        print_ = hashlib.sha256(f"{width}x{height}@{fps}\n{svg}".encode()).hexdigest()[:12]
        rel = f"scenes/{safe_name(name)}-{print_}.mp4"
        out[name] = Clip(rel, first, around or 1)
        if not (media / rel).is_file():
            todo.append((name, svg, frames, media / rel))
    if not todo:
        return out
    exe = shutil.which(ffmpeg)
    if exe is None:
        raise CardError(f"{ffmpeg} が見つかりません。Mac なら brew install ffmpeg で入れてください")
    (media / "scenes").mkdir(parents=True, exist_ok=True)
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        cdp = page.context.new_cdp_session(page)
        for name, svg, frames, dest in todo:
            _film(page, cdp, exe, svg, frames, fps, dest)
            log(f"動く絵 {name}：{frames} コマ")
    return out


def _film(page: Any, cdp: Any, exe: str, svg: str, frames: int, fps: int, dest: Path) -> None:
    """1 枚の絵を、時刻を決めて 1 コマずつ撮り、動画に書く。"""
    page.set_content(_PAGE + svg, wait_until="load")
    page.evaluate("() => document.querySelector('svg').pauseAnimations()")
    tmp = dest.with_suffix(".tmp.mp4")
    cmd = [exe, "-hide_banner", "-nostdin", "-v", "error", "-y"]
    cmd += ["-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(fps), "-i", "-"]
    cmd += ["-vf", f"scale={TO_BT709},format=yuv420p,{SAY_BT709}"]
    cmd += ["-c:v", "libx264", "-crf", "12", "-preset", "fast", str(tmp)]
    shot = {"format": "jpeg", "quality": 97, "optimizeForSpeed": True}
    run = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(frames):
            page.evaluate("t => document.querySelector('svg').setCurrentTime(t)", i / fps)
            run.stdin.write(base64.b64decode(cdp.send("Page.captureScreenshot", shot)["data"]))
        _, err = run.communicate()
    except BrokenPipeError:
        _, err = run.communicate()
    finally:
        if run.poll() is None:
            run.kill()
            run.wait()
    if run.returncode != 0:
        tmp.unlink(missing_ok=True)
        lines = err.decode("utf-8", "replace").strip().splitlines()
        raise CardError(f"動く絵の動画を作れませんでした：{lines[-1] if lines else '不明なエラー'}")
    tmp.replace(dest)
