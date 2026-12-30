"""1回分の読み上げを VOICEVOX で合成する（docs/m6_design.md・SPEC §8.9）。

段落（Line）を文に分け、文ごとに audio_query → synthesis で wav を作り、無音を挟んで章ごとの wav に
つなぐ。文と段落の時刻は、つないだ音声の実際のフレーム数から記録する（目安の長さは使わない）。
最後に、いちばん大きい所を PEAK にそろえる（音が割れない範囲でいちばん大きい声。2026-12-30 オーナー
「2.はい」）。VOICEVOX の声はそのままだと小さく、YouTube で見る人が音量を上げないと聞き取りにくい。

    voice/<chapter_id>.wav   章ごとの音声（16bit PCM・モノラル）
    voice/manifest.json      VoiceManifest
    voice/cache/<sha1>.wav   文ごとの音声（同じ読みを合成し直さないため。大きさは生のまま）

読みの直し（旧仮名・くの字点など）はここではしない。Line.reading は準備済みのものを受け取る。
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from koten.media.model import (
    MANIFEST,
    ChapterTiming,
    Line,
    SegmentTiming,
    Sentence,
    VoiceManifest,
    pair_sentences,
)
from koten.script.s_listener import LISTENER_KIND
from koten.voice.voicevox import VoiceError, VoicevoxClient

SAMPLE_WIDTH = 2  # 16bit
# 声のいちばん大きい所（1.0 を超えると音が割れる）。2 dB の余裕は、下に流す音楽
# （koten.render.music の MAX_AMPLITUDE）と、動画の音の形（AAC）に直すときのはみ出しの分
PEAK = 10 ** (-2 / 20)
SILENT = 0.01  # いちばん大きい所がこれより小さい音は、声が入っていないとみなして上げない
_CHAPTER_ID = re.compile(r"[\w-]+")


def synthesize(
    lines: list[Line],
    out_dir: Path,
    client: VoicevoxClient,
    *,
    listener_client: VoicevoxClient | None = None,
    episode_id: str,
    speed_scale: float = 1.0,
    sample_rate: int = 24000,
    pause_sentence: float = 0.25,
    pause_segment: float = 0.6,
    pause_chapter: float = 1.2,
    log: Callable[[str], object] = print,
) -> VoiceManifest:
    """Line の並びから章ごとの wav と voice/manifest.json を書き、VoiceManifest を返す。

    out_dir は media_dir（<hdd_root>/media/<episode_id>）。章は Line に最初に出てきた順。
    文のあいだに pause_sentence、段落のあいだに pause_segment、章の終わりに pause_chapter の無音。
    聞き手の猫の段（kind が listener）は listener_client の声で読む（audio_query と synthesis には
    それぞれ同じクライアントの同じ speaker ID を渡す）。数字の段落（hold_sec）のすぐあとに猫の段が
    続くときは、猫の段のあとで、数字の段落の頭から hold_sec に足りない分だけ無音を足す。
    声の大きさは、全部の章を合成したあとで、いちばん大きい所を PEAK にそろえる（倍率は 1 つなので、
    語りと猫、章と章の大きさの違いは変わらない）。
    """
    if not lines:
        raise ValueError("読み上げる段落がありません")
    by_chapter: dict[str, list[Line]] = {}
    for line in lines:
        by_chapter.setdefault(line.chapter_id, []).append(line)
    # 合成を始める前に確かめる（途中の章で止まって、合成の時間をむだにしないように）
    if listener_client is None and any(is_cat(x) for x in lines):
        raise ValueError(
            "聞き手の猫の声（listener_client）がありません。"
            "settings の [voicevox] listener_speaker_id を確かめてください"
        )
    for chapter_id in by_chapter:
        if not _CHAPTER_ID.fullmatch(chapter_id):
            raise ValueError(f"章の ID（{chapter_id!r}）はファイル名に使える字だけにしてください")

    voice = out_dir / "voice"
    engine_version = client.version()
    cache = _Cache(voice / "cache", client, speed_scale, sample_rate, engine_version)
    cat_cache = (
        _Cache(voice / "cache", listener_client, speed_scale, sample_rate, engine_version)
        if listener_client is not None and any(is_cat(x) for x in lines)
        else None
    )

    chapters: list[ChapterTiming] = []
    tracks: list[_Track] = []
    offset_frames = 0
    for chapter_id, group in by_chapter.items():
        track = _Track(sample_rate)
        segments: list[SegmentTiming] = []
        spoken: list[tuple[Line, list[tuple[str, str]]]] = []
        for line in group:
            pairs = [] if line.audio_path else pair_sentences(line.display, line.reading)
            if not line.audio_path and not pairs:
                log(f"  {line.seg_id}：読みが空なので飛ばしました")
                continue
            spoken.append((line, pairs))
        hold_from: tuple[float, float] | None = None  # 猫をはさんで待つ数字の段落（頭・秒）
        for i, (line, pairs) in enumerate(spoken):
            if segments:
                track.pause(pause_segment)
            if line.audio_path:
                segments.append(_human_take(line, out_dir, track))
            else:
                use = cat_cache if is_cat(line) and cat_cache is not None else cache
                segments.append(_speak(line, pairs, track, use, pause_sentence))
            if line.hold_sec > 0:
                hold_from = (segments[-1].start, line.hold_sec)
            nxt = spoken[i + 1][0] if i + 1 < len(spoken) else None
            if hold_from and not (nxt is not None and is_cat(nxt)):
                # 数字の画面：次の段落の頭まで hold_sec 秒に足りなければ無音（猫の段をはさんだら
                # 猫のあとで、数字の段落の頭から測る。猫の言葉も数字の画面の時間に数える）
                following = pause_chapter if nxt is None else pause_segment
                shortfall = hold_from[1] - (track.now - hold_from[0]) - following
                if shortfall > 0:
                    track.pause(shortfall)
                hold_from = None
        if not segments:
            log(f"{chapter_id}：読み上げる段落が無いので、章ごと飛ばしました")
            continue
        track.pause(pause_chapter)
        wav_rel = f"voice/{chapter_id}.wav"
        chapter = ChapterTiming(
            chapter_id=chapter_id,
            role=group[0].role,
            title=group[0].chapter_title,
            wav=wav_rel,
            offset=offset_frames / sample_rate,
            duration=track.now,
            segments=segments,
        )
        chapters.append(chapter)
        tracks.append(track)
        offset_frames += track.frames
        log(f"{chapter_id}「{chapter.title}」：{len(segments)}段落・{chapter.duration:.1f}秒")

    gain = _even_out([x for track in tracks for x in track.voices()])
    for chapter, track in zip(chapters, tracks, strict=True):
        _write_wav(out_dir / chapter.wav, bytes(track.pcm), sample_rate)
    if gain != 1.0:
        log(f"声の大きさ：{20 * math.log10(gain):+.1f} dB（音が割れない範囲でいちばん大きく）")

    manifest = VoiceManifest(
        episode_id=episode_id,
        speaker_id=client.speaker_id,
        speed_scale=speed_scale,
        engine_version=engine_version,
        sample_rate=sample_rate,
        chapters=chapters,
        listener_speaker_id=listener_client.speaker_id if cat_cache is not None else None,
    )
    manifest.save(out_dir / MANIFEST)
    log(
        f"音声：{len(chapters)}章・{manifest.total_sec:.1f}秒"
        f"（合成 {cache.made} 文・作り置き {cache.reused} 文）→ {out_dir / MANIFEST}"
    )
    return manifest


def is_cat(line: Line) -> bool:
    """聞き手の猫の段か（声の分け方は段の種類で決める）。"""
    return line.kind == LISTENER_KIND


# --- 段落 ---------------------------------------------------------------------


def _speak(
    line: Line,
    pairs: list[tuple[str, str]],
    track: _Track,
    cache: _Cache,
    pause_sentence: float,
) -> SegmentTiming:
    sentences: list[Sentence] = []
    for i, (display, reading) in enumerate(pairs):
        if i:
            track.pause(pause_sentence)
        start = track.now
        track.add(cache.sentence(reading))
        sentences.append(Sentence(display, reading, start, track.now))
    return SegmentTiming(
        seg_id=line.seg_id,
        kind=line.kind,
        start=sentences[0].start,
        end=sentences[-1].end,
        display=line.display,
        reading=line.reading,
        visual=dict(line.visual),
        sentences=sentences,
    )


def _human_take(line: Line, out_dir: Path, track: _Track) -> SegmentTiming:
    """人が自分の声で録った wav を、合成せずに入れる。大きさは、この録音だけで PEAK にそろえる
    （小さく録れた声が語りに負けず、大きく録れた声が語りを上げるじゃまをしないように）。"""
    path = out_dir / str(line.audio_path)
    if not path.is_file():
        raise VoiceError(
            f"人の一言の音声 {path} がありません。"
            "録った wav を置き直すか、人の一言の設定を見直してください"
        )
    try:
        frames, rate, channels, width = _read_pcm(path)
    except (wave.Error, EOFError) as e:
        raise VoiceError(_convert_hint(path, track.rate, "読めない形です")) from e
    if (rate, channels, width) != (track.rate, 1, SAMPLE_WIDTH):
        found = f"{rate}Hz・{channels}ch・{width * 8}bit です"
        raise VoiceError(_convert_hint(path, track.rate, found))
    take = np.frombuffer(bytearray(frames), "<i2")
    _even_out([take])
    start = track.now
    track.add(take.tobytes(), take=True)
    display = re.sub(r"\s*\n\s*", "", line.display).strip()
    # 録音の中の文の切れ目は分からないので、長さを字数の割合で割る（絵の一覧の見積もりと同じ分け方）
    said = line.reading if line.reading.strip() else line.display
    pairs = pair_sentences(line.display, said) if display else []
    letters = sum(len(d) for d, _ in pairs)
    sentences: list[Sentence] = []
    now = start
    for d, r in pairs:
        end = now + (track.now - start) * len(d) / letters
        sentences.append(Sentence(d, r, now, end))
        now = end
    return SegmentTiming(
        seg_id=line.seg_id,
        kind=line.kind,
        start=start,
        end=track.now,
        display=line.display,
        reading=line.reading,
        visual=dict(line.visual),
        sentences=sentences,
    )


def _convert_hint(path: Path, rate: int, found: str) -> str:
    return (
        f"人の一言の音声 {path.name} は{found}。"
        f"ffmpeg -i {path.name} -ac 1 -ar {rate} -sample_fmt s16 変換後.wav で"
        f"モノラル・{rate}Hz・16bit にしてから使ってください"
    )


# --- 大きさ --------------------------------------------------------------------


def _even_out(parts: list[np.ndarray]) -> float:
    """音（16bit）の全部に同じ倍率をかけて、いちばん大きい所を PEAK にそろえ、倍率を返す。
    声が入っていなければ、何もしない（1.0）。"""
    top = max((max(int(x.max()), -int(x.min())) for x in parts if len(x)), default=0) / 32767
    if top < SILENT:
        return 1.0
    gain = PEAK / top
    for x in parts:
        x[:] = np.round(x * gain)
    return gain


# --- 文ごとの音声と作り置き ---------------------------------------------------------


class _Cache:
    """文ごとの wav を voice/cache/ に残し、同じ条件の読みは合成し直さない。

    鍵は speaker・speed・サンプリング周波数・エンジンの版・ユーザー辞書の中身・読み。
    辞書に読みを足したあとは、同じ読みでも発音が変わりうるので作り直す。
    """

    def __init__(
        self,
        cache_dir: Path,
        client: VoicevoxClient,
        speed_scale: float,
        sample_rate: int,
        engine_version: str,
    ):
        self.dir = cache_dir
        self.client = client
        self.speed_scale = speed_scale
        self.sample_rate = sample_rate
        words = sorted(
            (w.get("surface", ""), w.get("pronunciation", ""), w.get("accent_type", 0))
            for w in client.user_dict().values()
        )
        self.base = "\n".join(
            [
                str(client.speaker_id),
                repr(float(speed_scale)),
                str(sample_rate),
                engine_version,
                json.dumps(words, ensure_ascii=False),
            ]
        )
        self.made = 0
        self.reused = 0

    def path(self, reading: str) -> Path:
        key = hashlib.sha1(f"{self.base}\n{reading}".encode()).hexdigest()
        return self.dir / f"{key}.wav"

    def sentence(self, reading: str) -> bytes:
        """1文の音声（16bit・モノラルの PCM のフレーム）。"""
        path = self.path(reading)
        if path.is_file():
            try:
                frames, rate, channels, width = _read_pcm(path)
                if (rate, channels, width) == (self.sample_rate, 1, SAMPLE_WIDTH):
                    self.reused += 1
                    return frames
            except (wave.Error, EOFError):
                pass  # 壊れた作り置きは作り直す
        query = self.client.audio_query(reading)
        query.update(
            speedScale=self.speed_scale, outputSamplingRate=self.sample_rate, outputStereo=False
        )
        data = self.client.synthesis(query)
        try:
            frames, rate, channels, width = _read_pcm(data)
        except (wave.Error, EOFError) as e:
            raise VoiceError(
                f"VOICEVOX から読めない音声が返りました（「{reading[:20]}」）。"
                "VOICEVOX を起動し直してから、もう一度動かしてください"
            ) from e
        if (rate, channels, width) != (self.sample_rate, 1, SAMPLE_WIDTH):
            raise VoiceError(
                f"VOICEVOX の音声が {rate}Hz・{channels}ch・{width * 8}bit でした"
                f"（{self.sample_rate}Hz・モノラル・16bit を頼みました）。"
                "VOICEVOX を新しい版にしてから、もう一度動かしてください"
            )
        _write_wav(path, frames, self.sample_rate)
        self.made += 1
        return frames


# --- wav ----------------------------------------------------------------------


class _Track:
    """章の音声をためる（16bit・モノラル）。時刻はたまったフレーム数から出す。"""

    def __init__(self, rate: int):
        self.rate = rate
        self.pcm = bytearray()
        self.takes: list[int] = []  # 人の一言の始めと終わり（フレーム）。大きさはもうそろえてある

    @property
    def frames(self) -> int:
        return len(self.pcm) // SAMPLE_WIDTH

    @property
    def now(self) -> float:
        return self.frames / self.rate

    def add(self, frames: bytes, *, take: bool = False) -> None:
        if take:
            self.takes += [self.frames, self.frames + len(frames) // SAMPLE_WIDTH]
        self.pcm += frames

    def voices(self) -> list[np.ndarray]:
        """合成した声の所（人の一言のほか）。書き換えると、章の音声も変わる。"""
        x = np.frombuffer(self.pcm, "<i2")
        edges = [0, *self.takes, len(x)]
        return [x[a:b] for a, b in zip(edges[::2], edges[1::2], strict=True)]

    def pause(self, sec: float) -> None:
        self.pcm += bytes(SAMPLE_WIDTH * max(0, round(sec * self.rate)))


def _read_pcm(src: bytes | Path) -> tuple[bytes, int, int, int]:
    """wav のフレーム・サンプリング周波数・チャンネル数・1サンプルのバイト数。"""
    f = io.BytesIO(src) if isinstance(src, bytes) else str(src)
    with wave.open(f, "rb") as w:
        return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels(), w.getsampwidth()


def _write_wav(path: Path, frames: bytes, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(SAMPLE_WIDTH)
        w.setframerate(rate)
        w.writeframes(frames)
    tmp.replace(path)
