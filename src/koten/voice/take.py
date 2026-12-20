"""人の一言の録音を、動画と同じ音の形式（モノラル・24000Hz・16bit の wav）にそろえる。

2026-12-20 オーナー：物語で振り返る章の人の一言は、オーナーが自分の言葉で書き、自分の声で録って
入れる（そのあとの返事で、一言が無くても動画は作れて承認できるようにした）。
録った音（m4a・mp3・wav など、ffmpeg が読めるもの）をここでそろえ、
回のフォルダの voice/human_take.wav に置く。合成音声（voice/synth.py）はこれをそのまま入れる。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path

# 回のフォルダ（media/<回>）の中の、そろえた録音の置き場所
TAKE_PATH = "voice/human_take.wav"
SAMPLE_WIDTH = 2  # 16bit。voice/synth.py の SAMPLE_WIDTH と同じ


class TakeError(RuntimeError):
    pass


def resolve_source(audio: str, media: Path) -> Path:
    """--audio の値から録音のファイルを探す。絶対パス → 今いる場所から → 回のフォルダから。"""
    raw = Path(audio).expanduser()
    if raw.is_absolute():
        if raw.is_file():
            return raw
    else:
        here = (Path.cwd() / raw).resolve()
        if here.is_file():
            return here
        in_media = Path(media) / raw
        if in_media.is_file():
            return in_media
    raise TakeError(f"録音のファイル {audio} が見つかりません（絶対パスで書くと確かです）")


def convert_take(source: Path, media: Path, *, rate: int = 24000, ffmpeg: str = "ffmpeg") -> float:
    """source をモノラル・rate Hz・16bit の wav にして media/voice/human_take.wav に置く。

    戻り値はそろえた音の秒数。

    いったん別の名前に書き、読めることを確かめてから置き換える（失敗しても前のファイルは残る）。
    """
    path = shutil.which(ffmpeg)
    if path is None:
        raise TakeError(f"録音をそろえるのに {ffmpeg} が要ります（Mac なら brew install ffmpeg）")
    dest = Path(media) / TAKE_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name("human_take.new.wav")
    cmd = [path, "-v", "error", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", str(rate)]
    cmd += ["-c:a", "pcm_s16le", str(tmp)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode != 0 or not tmp.is_file():
            msg = (done.stderr or "").strip().splitlines()[-1:] or ["?"]
            raise TakeError(f"録音 {Path(source).name} が読めません（ffmpeg：{msg[0]}）")
        try:
            with wave.open(str(tmp), "rb") as w:
                shape = (w.getframerate(), w.getnchannels(), w.getsampwidth())
                frames = w.getnframes()
        except (wave.Error, EOFError) as e:
            name = Path(source).name
            raise TakeError(f"録音 {name} が読めません（そろえた音が壊れている）") from e
        if shape != (rate, 1, SAMPLE_WIDTH) or frames == 0:
            raise TakeError(f"録音 {Path(source).name} が読めません（音が入っていない）")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return frames / rate
