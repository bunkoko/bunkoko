"""語りの下に小さく流す「曲だけの音」を作る（docs/music.md。2026-12-29 オーナー「1.はい」）。

動画と同じ長さの wav を 1 つ作るところまで。語りとの重ね合わせは、koten.render.ffmpeg の最後の所
（mix_filter）でする。語りの音には、ここでは触らない。

1. quiet_spans：昔の人や有名な人の言葉（引用の段落）を読むあいだと、人の一言のあいだは、音楽を消す
2. plan_plays：どの曲を、いつからいつまで流すか。1 の静けさの中か、章の変わり目で替える
3. loudness・tune_gain：語りと曲の大きさを LUFS（人の耳で感じる大きさ）で測り、倍率を決める
4. BedMaker：語りと曲を一度だけ測ってほどき、「曲だけの音」を何通りでも書く
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import wave
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from koten.media.model import VoiceManifest

RECORD = "render/music.json"  # 完成した動画に入れた音楽の記録（media/<回>/ の中）
RATE = 48000  # 動画の音と同じ（koten.render.ffmpeg の AUDIO）
BLOCK = 10 * RATE  # 一度に計算する長さ（10 秒。長い動画でもメモリを使いすぎない）

MIN_PLAY = 45.0  # 1 つの曲を、これより短く切らない（秒）
FADE_START, FADE_END = 1.0, 4.0  # 動画の始めと終わり（秒）
FADE_IN, FADE_OUT = 1.5, 3.0  # 章の変わり目で曲が替わるとき（秒）
OVERLAP = 1.0  # 章の変わり目で、前の曲が次の曲の頭に重なる長さ（秒）
# 読むあいだ音楽を消す段落：引用の言葉と、人の一言（録った声の大きさは、語りとそろっていない）
QUIET_KINDS = ("quote", "human_take")
QUIET_FADE = 2.0  # 引用の言葉の前に消え、あとに戻るまで（秒）

STEREO = f"aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"
# 語り（モノラル）を、章の wav と同じ大きさで両方の耳に入れる。ffmpeg の「モノラルをステレオに」
# （-ac 2）に任せると、両方とも 0.707 倍（−3 dB）になり、動画の声がその分だけ小さくなる
VOICE = f"aresample={RATE},aformat=sample_fmts=fltp,pan=stereo|c0=c0|c1=c0"
PEAK_ROOM = 4.0  # 曲のいちばん大きい 3 秒でも、決めた大きさからこれだけしか超えない（LU）
SILENT = -69.0  # ebur128 は、音の無いものを −70 と答える
# 曲のいちばん大きい振れ。語りは koten.voice.synth の PEAK（0.79）までで、24kHz から 48kHz に直す
# ときのはみ出しを入れても 0.82 まで。曲を足しても 1.0 を超えない大きさ
MAX_AMPLITUDE = 0.17


class MusicError(RuntimeError):
    """音楽を作れないとき（曲のファイルが無い・読めない など）。"""


@dataclass(frozen=True)
class Tune:
    n: int  # 一覧の番号
    title: str
    artist: str
    path: Path
    under_db: float  # 語りより何 dB 小さくするか
    sha: str = ""  # 曲のファイルの指紋（動画に入れた曲の記録に残す）
    level: str = ""  # 小さめ・ふつう・大きめ（同じ）


@dataclass(frozen=True)
class Play:
    tune: int  # 曲の並びの中の位置（0 から）
    start: float  # 動画の頭から（秒）
    end: float
    fade_in: float
    fade_out: float
    skip: float = 0.0  # 曲の頭から、どれだけ進んだ所から流すか（動画では、いつも頭から）


@dataclass(frozen=True)
class Loudness:
    whole: float  # 全体（LUFS）
    loudest: float  # いちばん大きい 3 秒（LUFS）
    loudest_end: float  # その 3 秒の終わり（音の頭からの秒）


def mix_filter(voice: int, music: int) -> str:
    """語り（入力の番号 voice）に、曲だけの音（music）を足して [a] に出す、ffmpeg の指定。
    normalize=0 なので、語りの音は 1 サンプルも変わらない。"""
    return (
        f"[{voice}:a]{VOICE}[voice];[{music}:a]{STEREO}[music];"
        "[voice][music]amix=inputs=2:duration=first:normalize=0[a]"
    )


# --- 引用の言葉のあいだは消す ------------------------------------------------------


def quiet_spans(
    manifest: VoiceManifest, kinds: Collection[str] = QUIET_KINDS
) -> list[tuple[float, float]]:
    """音楽を消すあいだ（動画の頭からの秒。早い順）：昔の人や有名な人の言葉を読む段落と、人の一言。

    ふくらんですぐ消える音にしない：消えて戻る前に次の引用が来るなら、つないで 1 つにする。動画の
    始めのすぐあとの引用は始めから、終わりのすぐ前の引用は終わりまで消す。"""
    out: list[tuple[float, float]] = []
    near = 3 * QUIET_FADE
    for ch in manifest.chapters:
        for seg in ch.segments:
            if seg.kind not in kinds:
                continue
            a, b = ch.offset + seg.start, ch.offset + seg.end
            if a - (out[-1][1] if out else 0.0) < near:
                out = [*out[:-1], (out[-1][0] if out else 0.0, b)]
            else:
                out.append((a, b))
    if out and manifest.total_sec - out[-1][1] < near:
        out[-1] = (out[-1][0], manifest.total_sec)
    return out


def volume_at(t: np.ndarray, quiet: Sequence[tuple[float, float]]) -> np.ndarray:
    """時刻ごとの音楽の倍率（0〜1）：引用の言葉の前に少しずつ消え、あとに少しずつ戻る。"""
    out = np.ones(len(t))
    for a, b in quiet:
        away = np.maximum(a - t, t - b)  # 引用の言葉から、どれだけ離れているか（中は負）
        out *= _ease(away / QUIET_FADE)
    return out


def _ease(x: np.ndarray) -> np.ndarray:
    """0 から 1 へ、なめらかに上がる曲線。"""
    return np.sin(np.clip(x, 0, 1) * math.pi / 2) ** 2


# --- 曲の並び ------------------------------------------------------------------


def plan_plays(
    total: float,
    starts: Sequence[float],
    lengths: Sequence[float],
    quiet: Sequence[tuple[float, float]] = (),
) -> list[Play]:
    """曲を順にくり返して、動画の頭から終わりまでを覆う。

    starts は章の頭（動画の頭から）、lengths は曲の長さ、quiet は音楽を消すあいだ。
    曲は、消えているあいだに替える。そのあいだが長いときは、曲が終わる前の、いちばん遅い章の
    変わり目でも替える。どの曲も MIN_PLAY より短く切らない（それより短くなる所では替えない）。
    """
    if not lengths or min(lengths) <= 2 * OVERLAP:
        raise MusicError("流す曲がありません（短すぎる曲は使えません）")
    plays: list[Play] = []
    begin = 0.0
    for a, b in quiet:
        if a - begin <= QUIET_FADE:  # 引用の言葉から始まる動画：言葉のあとから流す
            begin = b
        elif a - begin >= MIN_PLAY and total - b >= MIN_PLAY:
            _fill(plays, begin, a, starts, lengths, last=False)
            begin = b
    _fill(plays, begin, total, starts, lengths, last=True)
    return plays


def _fill(
    plays: list[Play],
    begin: float,
    end: float,
    starts: Sequence[float],
    lengths: Sequence[float],
    *,
    last: bool,
) -> None:
    """begin から end までを曲で覆い、plays に足す。両端が引用の言葉の所なら、上げ下げは
    volume_at に任せる（ここでは 0）。"""
    t, fade_in = begin, FADE_START if begin == 0 else 0.0
    while True:
        i = len(plays) % len(lengths)
        done = t + lengths[i]  # この曲がいちばん長く流れたときの終わり
        if done >= end:
            plays.append(Play(i, t, end, fade_in, FADE_END if last else 0.0))
            return
        good = [c for c in starts if t + MIN_PLAY <= c <= done - OVERLAP and end - c >= MIN_PLAY]
        if good:
            change = max(good)
        else:
            change = done - OVERLAP
            if end - change < MIN_PLAY and end - MIN_PLAY >= t + MIN_PLAY:
                change = end - MIN_PLAY  # 最後だけ短い別の曲、にしない
        plays.append(Play(i, t, min(change + OVERLAP, done), fade_in, FADE_OUT))
        t, fade_in = change, FADE_IN


# --- 曲のファイル ----------------------------------------------------------------


def song_seconds(path: Path, ffmpeg: str = "ffmpeg") -> float:
    """曲の長さ（秒）。ほどいた音の数で数える。長さの書いていない MP3 では、ffprobe の答えが、
    本当の長さの 2 倍を超えることがある（静かに始まる 3 分の曲を、7 分 30 秒と答えた）。"""
    rate = 8000
    r = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1"]
        + ["-ar", str(rate), "-f", "s16le", "-c:a", "pcm_s16le", "-"],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        raise MusicError(f"曲を読めません（ffmpeg：{_last(r.stderr.decode('utf-8', 'replace'))}）")
    return len(r.stdout) / 2 / rate


def from_library(path: Path, ffprobe: str = "ffprobe") -> bool:
    """YouTube の「オーディオ ライブラリ」の MP3 らしい印（作った道具が Google か、アルバムの名前が
    YouTube Audio Library）があるか。手がかりだけで、「帰属表示が不要」かどうかは分からない。"""
    r = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        errors="replace",
    )
    try:
        tags = json.loads(r.stdout)["format"]["tags"]
    except (ValueError, KeyError, TypeError):
        return False
    low = {str(k).lower(): str(v).lower() for k, v in tags.items()}
    return low.get("encoder") == "google" or "youtube audio library" in low.get("album", "")


# --- 大きさ --------------------------------------------------------------------

_WHOLE = re.compile(r"\bI:\s*(-?[\d.]+) LUFS")
_EACH = re.compile(r"\bt:\s*([\d.]+)\s.*?\bS:\s*(-?[\d.]+)")  # 0.1 秒ごとの、それまでの 3 秒


def loudness(source: Sequence[str], ffmpeg: str, *, before: str = "") -> Loudness:
    """音の大きさを測る。source は ffmpeg の -i のあと（concat なら、その前の指定も）。before は、
    測る前にかける直し（語りは VOICE：動画に入るときの大きさで測る）。"""
    args = ["-i", source[0]] if len(source) == 1 else list(source)
    af = f"{before},ebur128" if before else "ebur128"
    r = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-nostats", *args, "-vn", "-af", af]
        + ["-f", "null", "-"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    found = _WHOLE.findall(r.stderr)
    if r.returncode != 0 or not found:
        raise MusicError(f"音の大きさを測れません（ffmpeg：{_last(r.stderr)}）")
    whole = float(found[-1])
    if whole <= SILENT:
        raise MusicError("音が入っていないファイルです")
    each = [(float(db), float(t)) for t, db in _EACH.findall(r.stderr)]
    top, at = max(each, default=(whole, 0.0))
    return Loudness(whole, top, at)


def _last(stderr: str) -> str:
    lines = [x for x in stderr.strip().splitlines() if x.strip()]
    return lines[-1] if lines else "不明なエラー"


def tune_gain(voice: float, tune: Loudness, under_db: float, peak: float) -> float:
    """曲の倍率。語り（voice LUFS）より under_db 小さくし、曲のいちばん大きい 3 秒も抑える。
    peak は曲のいちばん大きい振れ（0〜1）。語りと足しても割れない大きさ（MAX_AMPLITUDE）まで。"""
    target = voice - under_db
    db = min(target - tune.whole, target + PEAK_ROOM - tune.loudest)
    return min(10 ** (db / 20), MAX_AMPLITUDE / max(peak, 1e-6))


# --- 曲だけの音 ----------------------------------------------------------------


@dataclass(frozen=True)
class Opened:
    """ほどいた曲（48000Hz・ステレオ）と、その大きさ。"""

    samples: np.ndarray
    size: Loudness
    peak: float  # いちばん大きい振れ（0〜1）

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE


class BedMaker:
    """「曲だけの音」を作る。語りと曲を測ってほどくのは、一度だけ。

    voice は、動画に入るときの語り全体の大きさ（LUFS）。work は途中のファイルの置き場所。"""

    def __init__(self, manifest: VoiceManifest, media: Path, work: Path, ffmpeg: str) -> None:
        work.mkdir(parents=True, exist_ok=True)
        self.manifest, self.work, self.ffmpeg = manifest, work, ffmpeg
        self.quiet = quiet_spans(manifest)
        self.plays: Sequence[Play] = ()  # 最後に書いた音の、曲の並び
        self.voice_input = voice_input(manifest, media, work)
        self.voice = _measure("語りの声", self.voice_input, ffmpeg, before=VOICE).whole
        self._opened: dict[Path, Opened] = {}

    def opened(self, tune: Tune) -> Opened:
        if tune.path not in self._opened:
            samples = _open(tune, self.work / f"tune-{len(self._opened)}.raw", self.ffmpeg)
            size = _measure(_name(tune), [str(tune.path)], self.ffmpeg)
            self._opened[tune.path] = Opened(samples, size, _peak(samples))
        return self._opened[tune.path]

    def bed(
        self,
        tunes: Sequence[Tune],
        *,
        start: float = 0.0,
        end: float | None = None,
        plays: Sequence[Play] | None = None,
    ) -> Iterator[np.ndarray]:
        """曲だけの音を、頭から少しずつ出す（16bit・ステレオ）。

        start・end を渡すと、動画のその所だけ（動画の同じ所と同じ音）。plays を渡すと、動画の
        並びの代わりに、その並びで流す。"""
        total = self.manifest.total_sec
        songs = [self.opened(t) for t in tunes]
        if plays is None:
            starts = [c.offset for c in self.manifest.chapters]
            plays = plan_plays(total, starts, [x.seconds for x in songs], self.quiet)
        self.plays = plays
        gains = [
            tune_gain(self.voice, x.size, t.under_db, x.peak)
            for t, x in zip(tunes, songs, strict=True)
        ]
        first, last = round(start * RATE), round((total if end is None else end) * RATE)
        return _blocks(first, last, plays, [x.samples for x in songs], gains, self.quiet)

    def write(self, out: Path, tunes: Sequence[Tune]) -> Path:
        """動画の頭から終わりまでの、曲だけの音を out（wav）に書く。"""
        save_wav(out, self.bed(tunes))
        return out

    def voice_piece(self, start: float, end: float) -> np.ndarray:
        """語りの、動画の start から end まで（動画に入るときと同じ音。16bit・ステレオ）。"""
        first, last = round(start * RATE), round(end * RATE)
        trim = f"{VOICE},atrim=start_sample={first}:end_sample={last}"
        r = subprocess.run(
            [self.ffmpeg, "-hide_banner", "-nostdin", "-v", "error", *self.voice_input]
            + ["-af", trim, "-f", "s16le", "-c:a", "pcm_s16le", "-"],
            capture_output=True,
        )
        if r.returncode != 0 or not r.stdout:
            raise MusicError(
                f"語りの声を開けません（ffmpeg：{_last(r.stderr.decode(errors='replace'))}）"
            )
        return np.frombuffer(r.stdout, dtype="<i2").reshape(-1, 2)


def record(maker: BedMaker, tunes: Sequence[Tune]) -> dict[str, Any]:
    """動画に入れた音楽の記録（render/music.json）：曲・流れる所・消える所（動画の頭からの秒）。"""
    keys = ("n", "title", "artist", "sha", "level")
    return {
        "songs": [{k: getattr(t, k) for k in keys} for t in tunes],
        "plays": [
            {"n": tunes[p.tune].n, "start": round(p.start, 1), "end": round(p.end, 1)}
            for p in maker.plays
        ],
        "quiet": [[round(a, 1), round(b, 1)] for a, b in maker.quiet],
    }


def voice_input(manifest: VoiceManifest, media: Path, work: Path) -> list[str]:
    """章の wav をつないで読む、ffmpeg の入力の指定。"""
    lines = []
    for ch in manifest.chapters:
        escaped = str((media / ch.wav).resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'\n")
    path = work / "voice.txt"
    path.write_text("".join(lines), "utf-8")
    return ["-f", "concat", "-safe", "0", "-i", str(path)]


def _measure(what: str, source: Sequence[str], ffmpeg: str, *, before: str = "") -> Loudness:
    try:
        return loudness(source, ffmpeg, before=before)
    except MusicError as e:
        raise MusicError(f"{what}：{e}") from e


def _name(tune: Tune) -> str:
    return f"{tune.n} 番の曲「{tune.title}」"


def _open(tune: Tune, out: Path, ffmpeg: str) -> np.ndarray:
    """曲を 48000Hz・ステレオ・16bit にほどいて、（サンプル, 2）の並びとして開く。"""
    if not tune.path.is_file():
        raise MusicError(f"{_name(tune)}のファイルがありません：{tune.path}")
    r = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", str(tune.path), "-vn"]
        + ["-ac", "2", "-ar", str(RATE), "-f", "s16le", "-c:a", "pcm_s16le", str(out)],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if r.returncode != 0 or not out.is_file() or out.stat().st_size < 4 * RATE:
        raise MusicError(f"{_name(tune)}を読めません（ffmpeg：{_last(r.stderr)}）")
    return np.memmap(out, dtype="<i2", mode="r").reshape(-1, 2)


def _peak(song: np.ndarray) -> float:
    """曲のいちばん大きい振れ（0〜1）。"""
    blocks = [song[i : i + BLOCK] for i in range(0, len(song), BLOCK)]
    return max(max(int(b.max()), -int(b.min())) for b in blocks) / 32768


def _blocks(
    first: int,
    last: int,
    plays: Sequence[Play],
    songs: Sequence[np.ndarray],
    gains: Sequence[float],
    quiet: Sequence[tuple[float, float]],
) -> Iterator[np.ndarray]:
    """動画の first から last（サンプル）までの、曲だけの音。"""
    # 区切りは動画の頭から数える（どこから出しても、同じ所は同じ計算になる）
    for block in range(first // BLOCK * BLOCK, last, BLOCK):
        t = np.arange(block, block + BLOCK) / RATE
        mix = np.zeros((BLOCK, 2))
        for p in plays:
            a = max(block, round(p.start * RATE))
            b = min(block + BLOCK, round(p.end * RATE))
            from_ = a - round(p.start * RATE) + round(p.skip * RATE)
            part = songs[p.tune][from_ : from_ + (b - a)] if a < b else ()
            if len(part):
                here = slice(a - block, a - block + len(part))
                mix[here] += part / 32768.0 * (_fade(t[here], p) * gains[p.tune])[:, None]
        mix *= volume_at(t, quiet)[:, None]
        cut = mix[max(0, first - block) : last - block]
        yield np.round(np.clip(cut, -1, 1) * 32767).astype("<i2")


def save_wav(out: Path, blocks: Iterable[np.ndarray]) -> None:
    """16bit・ステレオの音を wav に書く。"""
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        for x in blocks:
            w.writeframes(x.tobytes())


def _fade(t: np.ndarray, p: Play) -> np.ndarray:
    """始めと終わりの、少しずつの上げ下げ（0〜1）。"""
    up = _ease((t - p.start) / p.fade_in) if p.fade_in > 0 else 1.0
    down = _ease((p.end - t) / p.fade_out) if p.fade_out > 0 else 1.0
    return np.ones(len(t)) * up * down
