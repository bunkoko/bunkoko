"""ChatGPT に描いてもらった絵を受け取る（2026-12-29 オーナー「質問3:はい」＝絵だけを ChatGPT に
描いてもらい、文字と数字はプログラムで重ねる）。

オーナーが手で保存した絵を、文字を重ねられる形にそろえる。

- 横長 16:9 でない絵には、背景の色を足す（描いた物は切らない）
- 背景の細かい色むらを平らにし、決まりの色に近ければ、決まりの色にする
- 文字を重ねる側（左）に文字が描いてあれば、背景の色で塗って消す
- 256 色の PNG にして軽くする（git に入れるため）

直せない所（空けておく所に絵がある、など）は、文にして返す。絵を使うかどうかは、文字を重ねた姿を
オーナーが見て決める。読み書きは ffmpeg（動画づくりに要るので、必ずある）。
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SCREENS_DIR = "screens"  # config の下。受け取った絵の置き場所（回ごと）
PICTURE_SIZE = (1536, 864)  # 受け取った絵をそろえる大きさ
WIDE = 16 / 9
QUIET, FLAT = 4, 12  # 背景の色とのちがい（0〜255）が QUIET までなら色むら、FLAT からは描いた物
SEEN = 28  # 背景の色とのちがいがこれを超えたら、描いた物
NEAR_RULE = 26  # 決まりの背景の色とのちがいがこれまでなら、決まりの色にする
GAP = 0.02  # 左の文字と絵のあいだの、何も無い縦の帯の幅（画面の幅との比）
TEXT_REACH = 0.35  # 描いた物がこれより左にあれば、文字とみなす
CROWDED = 0.002  # 空けておく所に、画面のこれより広く描いてあれば知らせる
WHOLE = (0.0, 1.0)
Box = tuple[float, float, float, float]  # 左・上・右・下（画面の幅・高さとの比）


class DrawnError(RuntimeError):
    """絵を読めない・背景が一色でない など、受け取れないとき。"""


@dataclass(frozen=True)
class Look:
    """絵を測った結果。位置は、左上を 0、右下を 1 とした比。"""

    ground: str  # 背景の色（#rrggbb）
    left: float  # 描いた物のいちばん左
    top: float
    right: float
    bottom: float

    @property
    def dark(self) -> bool:
        r, g, b = _rgb(self.ground)
        return 0.299 * r + 0.587 * g + 0.114 * b < 128


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def _hex(rgb: np.ndarray) -> str:
    return "#" + "".join(f"{int(v):02x}" for v in rgb)


def _ffmpeg(ffmpeg: str) -> str:
    exe = shutil.which(ffmpeg)
    if exe is None:
        raise DrawnError(
            f"{ffmpeg} が見つかりません。Mac なら brew install ffmpeg で入れてください"
        )
    return exe


def read_rgb(path: Path, *, ffmpeg: str = "ffmpeg") -> np.ndarray:
    """絵を（高さ, 幅, 3）の 0〜255 の並びにする。"""
    if not path.is_file():
        raise DrawnError(f"絵がありません：{path}")
    cmd = [_ffmpeg(ffmpeg), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path)]
    cmd += ["-frames:v", "1", "-pix_fmt", "rgb24", "-f", "image2pipe", "-c:v", "ppm", "-"]
    run = subprocess.run(cmd, capture_output=True)
    parts = run.stdout.split(b"\n", 3)  # P6／幅 高さ／255／中身
    if run.returncode != 0 or len(parts) < 4 or parts[0] != b"P6":
        raise DrawnError(f"{path.name} を絵として読めません")
    width, height = map(int, parts[1].split())
    body = np.frombuffer(parts[3], np.uint8, count=width * height * 3)
    return body.reshape(height, width, 3)


def write_png(rgb: np.ndarray, path: Path, size: tuple[int, int], *, ffmpeg: str = "ffmpeg"):
    """（高さ, 幅, 3）の並びを、size（幅, 高さ）の 256 色の PNG にする。"""
    height, width = rgb.shape[:2]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    palette = "split[a][b];[a]palettegen=max_colors=256:reserve_transparent=0[p]"
    vf = f"scale={size[0]}:{size[1]}:flags=lanczos,{palette};[b][p]paletteuse=dither=none"
    cmd = [_ffmpeg(ffmpeg), "-hide_banner", "-nostdin", "-v", "error", "-y"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-i", "-"]
    cmd += ["-vf", vf, "-frames:v", "1", "-c:v", "png", "-pred", "mixed", "-f", "image2", str(tmp)]
    run = subprocess.run(cmd, input=rgb.tobytes(), capture_output=True)
    if run.returncode != 0:
        tmp.unlink(missing_ok=True)
        lines = run.stderr.decode("utf-8", "replace").strip().splitlines()
        raise DrawnError(f"{path.name} を書けません（{lines[-1] if lines else '不明なエラー'}）")
    tmp.replace(path)


# --- 測る ---------------------------------------------------------------------


def _ground(rgb: np.ndarray) -> np.ndarray:
    """背景の色：ふちの色のまん中の値。ふちの半分より多くが、その色でなければ止める。"""
    h, w = rgb.shape[:2]
    m = max(round(min(h, w) * 0.015), 1)
    edge = np.concatenate([x.reshape(-1, 3) for x in (rgb[:m], rgb[-m:], rgb[:, :m], rgb[:, -m:])])
    color = np.median(edge, axis=0).round().astype(np.int16)
    if (np.abs(edge.astype(np.int16) - color).max(axis=1) <= FLAT).mean() < 0.5:
        raise DrawnError("背景が一色ではないので、文字を重ねられません")
    return color


def _away(rgb: np.ndarray, ground: np.ndarray) -> np.ndarray:
    """背景の色とのちがい（画素ごと）。"""
    return np.abs(rgb.astype(np.int16) - ground).max(axis=2)


def _span(marks: np.ndarray) -> tuple[int, int] | None:
    """印の付いた行（列）の、始めと終わり。印が 1 つだけの行は、色むらとして数えない。"""
    found = np.flatnonzero(marks >= 2)
    return (int(found[0]), int(found[-1]) + 1) if len(found) else None


def left_edge(rgb: np.ndarray, band: tuple[float, float] = WHOLE) -> float:
    """band（上・下の比）の高さで、描いた物のいちばん左（比）。何も無ければ 1。"""
    seen = _away(rgb, _ground(rgb)) > SEEN
    h, w = seen.shape
    x = _span(seen[round(h * band[0]) : round(h * band[1])].sum(axis=0))
    return x[0] / w if x else 1.0


def look(rgb: np.ndarray) -> Look:
    ground = _ground(rgb)
    seen = _away(rgb, ground) > SEEN
    x, y = _span(seen.sum(axis=0)), _span(seen.sum(axis=1))
    if x is None or y is None:
        raise DrawnError("何も描いてありません")
    h, w = seen.shape
    return Look(_hex(ground), x[0] / w, y[0] / h, x[1] / w, y[1] / h)


# --- そろえる -----------------------------------------------------------------


def _even(rgb: np.ndarray, ground: np.ndarray, color: np.ndarray) -> np.ndarray:
    """背景の色むらを消して、背景を color にする。色むらと描いた物のあいだは、少しずつつなぐ
    （ぼかした光の縁を、輪の形に切らないため）。"""
    far = np.maximum(_away(rgb, ground) - QUIET, 0)[..., None]
    keep = np.minimum(far / (FLAT - QUIET), 1)
    near = np.maximum(1 - far / (2 * SEEN), 0)  # 背景に近い色ほど、背景の色に合わせてずらす
    out = ground + (rgb.astype(np.int16) - ground) * keep + (color - ground) * near
    return np.clip(out, 0, 255).round().astype(np.uint8)


def _widen(rgb: np.ndarray, ground: np.ndarray, *, left_only: bool) -> np.ndarray:
    """16:9 になるように背景の色を足す。left_only なら、横に足す分は全部左に置く。"""
    h, w = rgb.shape[:2]
    wide, tall = max(round(h * WIDE), w), max(round(w / WIDE), h)
    if abs(w / h - WIDE) < 0.01:
        return rgb
    out = np.empty((tall if wide == w else h, wide, 3), np.uint8)
    out[:] = ground.astype(np.uint8)
    dx, dy = out.shape[1] - w, out.shape[0] - h
    x, y = dx if left_only else dx // 2, dy // 2
    out[y : y + h, x : x + w] = rgb
    return out


def _text_end(seen: np.ndarray) -> int | None:
    """左に文字が描いてあれば、文字と絵のあいだの帯のまん中の列。文字が無ければ 0。

    文字はあるのに、絵とのあいだに何も無い帯が無ければ None。"""
    w = seen.shape[1]
    drawn = seen.sum(axis=0) >= 2
    if not drawn[: round(w * TEXT_REACH)].any():
        return 0
    best = (0, 0)
    start = None
    for x in range(round(w * TEXT_REACH), round(w * 0.65)):
        if drawn[x]:
            start = None
            continue
        start = x if start is None else start
        best = max(best, (x + 1 - start, start))
    width, start = best
    return start + width // 2 if width >= w * GAP else None


def take_in(
    source: Path,
    dest: Path,
    *,
    grounds: tuple[str, ...],
    text_left: bool,
    text_band: tuple[float, float] = WHOLE,
    clear: Mapping[str, Box] | None = None,
    size: tuple[int, int] = PICTURE_SIZE,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """オーナーが保存した絵を、そろえて dest に書く。気になる所を文で返す。

    grounds は決まりの背景の色、text_left は、左に文字を重ねる絵かどうか、text_band は文字を重ねる
    高さ、clear は空けておく所（名前 → 場所）。"""
    rgb = read_rgb(source, ffmpeg=ffmpeg)
    ground = _ground(rgb)
    notes: list[str] = []
    rule = min(grounds, key=lambda c: np.abs(np.array(_rgb(c)) - ground).max())
    color = np.array(_rgb(rule), np.int16)
    if np.abs(color - ground).max() > NEAR_RULE:
        notes.append(f"背景の色（{_hex(ground)}）が、決まりの色（{'・'.join(grounds)}）とちがう")
        color = ground
    rgb = _widen(rgb, ground, left_only=text_left)
    flat = _even(rgb, ground, color)
    if text_left:
        end = _text_end(_away(rgb, ground) > SEEN)
        if end is None:
            notes.append("左に描いてある物が、絵とつながっているので消せない")
        elif end:
            flat[:, :end] = color.astype(np.uint8)
            notes.append("左に描いてあった物を、文字とみなして消した（絵の一部でないか見る）")
    look(flat)  # 何も描いていない絵は受け取らない
    seen = _away(flat, color) > SEEN
    h, w = seen.shape
    for name, (x0, y0, x1, y1) in (clear or {}).items():
        if seen[round(h * y0) : round(h * y1), round(w * x0) : round(w * x1)].sum() > (
            CROWDED * h * w
        ):
            notes.append(f"{name}に絵がある")
    if text_left and left_edge(flat, text_band) < 0.45:
        notes.append("絵が左まで広がっているので、文字が小さくなるか、絵に重なる")
    write_png(flat, dest, size, ffmpeg=ffmpeg)
    return notes
