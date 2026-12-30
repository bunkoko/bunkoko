"""語りの下に流す「曲だけの音」（koten.render.music）と、語りとの重ね合わせ。

曲の代わりに、ffmpeg で作った短い音を使う。ffmpeg が無ければ、それを使うテストは skip する。
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from koten.media.model import ChapterTiming, SegmentTiming, Sentence, VoiceManifest
from koten.render import music
from koten.render.music import (
    MIN_PLAY,
    RATE,
    MusicError,
    Play,
    Tune,
    plan_plays,
    quiet_spans,
    volume_at,
)
from koten.voice.synth import PEAK

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg がありません")


# --- 曲の並び ------------------------------------------------------------------


def _covered(plays: list[Play], total: float) -> bool:
    """動画の頭から終わりまで、音楽が途切れないか。"""
    if not plays or plays[0].start != 0 or plays[-1].end != total:
        return False
    return all(b.start <= a.end for a, b in zip(plays, plays[1:], strict=False))


def test_plays_change_at_the_last_chapter_start_inside_each_song():
    starts = [0.0, 50.0, 130.0, 215.0, 300.0, 390.0, 480.0, 560.0]
    plays = plan_plays(640.0, starts, [200.0, 180.0])
    assert [p.tune for p in plays] == [0, 1, 0, 1]
    # 1 曲目は 200 秒なので 130 秒の章で、2 曲目は 130+180=310 より前の 300 秒の章で替わる
    assert [p.start for p in plays] == [0.0, 130.0, 300.0, 480.0]
    assert _covered(plays, 640.0)
    for a, b in zip(plays, plays[1:], strict=False):
        assert 0 < a.end - b.start <= 2.0  # 重なりは短い


def test_plays_never_run_past_the_end_of_a_song():
    starts = [0.0, 60.0, 170.0, 260.0, 420.0, 505.0, 610.0, 700.0]
    lengths = [121.0, 95.5, 240.0]
    plays = plan_plays(800.0, starts, lengths)
    assert _covered(plays, 800.0)
    for p in plays:
        assert p.end - p.start <= lengths[p.tune] + 1e-6


def test_no_short_leftover_at_the_end():
    # 100 秒の曲。最後の章（180 秒から 20 秒だけ）で替えると、20 秒だけの切れはしになる
    plays = plan_plays(200.0, [0.0, 90.0, 180.0], [195.0, 195.0])
    assert [p.start for p in plays] == [0.0, 90.0]
    assert all(p.end - p.start >= MIN_PLAY for p in plays)


def test_one_song_longer_than_the_video_plays_once():
    plays = plan_plays(120.0, [0.0, 40.0], [300.0])
    assert plays == [Play(0, 0.0, 120.0, music.FADE_START, music.FADE_END)]


def test_one_song_is_repeated_and_long_chapters_change_inside():
    # 章の変わり目が無いほど長い章：曲の終わりに次を重ねる
    plays = plan_plays(400.0, [0.0], [150.0])
    assert {p.tune for p in plays} == {0}
    assert _covered(plays, 400.0)
    assert all(p.end - p.start <= 150.0 + 1e-6 for p in plays)


def test_very_short_songs_still_cover_the_video():
    plays = plan_plays(130.0, [0.0, 70.0], [20.0, 25.0])
    assert _covered(plays, 130.0)
    assert all(p.end - p.start <= [20.0, 25.0][p.tune] + 1e-6 for p in plays)


def test_plan_needs_a_song():
    with pytest.raises(MusicError):
        plan_plays(100.0, [0.0], [])
    with pytest.raises(MusicError):
        plan_plays(100.0, [0.0], [0.5])


def test_the_song_changes_inside_the_silence_of_an_old_text():
    # 昔の文章（300〜320 秒）で音楽が消える。曲は、その静けさの中で替わる
    starts = [0.0, 90.0, 200.0, 290.0, 330.0]
    plays = plan_plays(420.0, starts, [250.0, 250.0], [(300.0, 320.0)])
    assert [(p.tune, p.start, p.end) for p in plays] == [
        (0, 0.0, 201.0),  # 章の変わり目（200 秒）で替わる
        (1, 200.0, 300.0),
        (0, 320.0, 420.0),  # 昔の文章のあとは、終わりまで同じ曲
    ]
    # 昔の文章の前後は、volume_at が少しずつ消して戻すので、曲の側では上げ下げしない
    assert plays[1].fade_out == 0 and plays[2].fade_in == 0


def test_a_silence_near_the_end_does_not_start_another_song():
    plays = plan_plays(200.0, [0.0, 100.0], [300.0, 300.0], [(150.0, 170.0)])
    assert [(p.tune, p.start, p.end) for p in plays] == [(0, 0.0, 200.0)]


def test_a_video_that_opens_with_a_saying_starts_the_music_after_it():
    plays = plan_plays(200.0, [0.0, 100.0], [300.0], [(0.0, 9.0)])
    assert [(p.start, p.end) for p in plays] == [(9.0, 200.0)]


# --- 昔の人や有名な人の言葉のあいだは消す -------------------------------------------


def _manifest(chapters: list[tuple[float, list[tuple[float, float]]]], quotes=()) -> VoiceManifest:
    """（章の長さ, 文の始めと終わりの並び）から、時刻だけの VoiceManifest。文ごとに 1 段落。
    quotes は、昔の人の言葉にする段落（章の番号, 段落の番号）。"""
    out, offset = [], 0.0
    for i, (duration, sentences) in enumerate(chapters):
        segs = [
            SegmentTiming(
                f"ch{i}-s{k}", "quote" if (i, k) in quotes else "narration", a, b, "あ", "あ", {},
                [Sentence("あ", "あ", a, b)],
            )
            for k, (a, b) in enumerate(sentences)
        ]  # fmt: skip
        out.append(ChapterTiming(f"ch{i}", "", "", f"voice/ch{i}.wav", offset, duration, segs))
        offset += duration
    return VoiceManifest("E20261229-01", 13, 1.4, "0.25.0", 24000, out)


def test_quiet_spans_are_the_quoted_words_on_the_video_clock():
    m = _manifest(
        [(20.0, [(0.0, 3.0), (3.6, 18.8)]), (40.0, [(0.0, 9.0), (9.6, 24.0), (24.6, 38.8)])],
        quotes=[(1, 1)],
    )
    assert quiet_spans(m) == [(29.6, 44.0)]
    assert quiet_spans(_manifest([(10.0, [(0.0, 8.0)])])) == []


def test_the_recorded_words_of_the_owner_are_silent_too():
    """録った声の大きさは語りとそろっていないので、人の一言のあいだも音楽を消す。"""
    m = _manifest([(30.0, [(0.0, 9.0), (9.6, 24.0)]), (30.0, [(0.0, 9.0), (9.6, 28.8)])], [(0, 1)])
    m.chapters[1].segments[1].kind = "human_take"
    assert quiet_spans(m) == [(9.6, 24.0), (39.6, 60.0)]
    assert quiet_spans(m, ("quote",)) == [(9.6, 24.0)]


def test_two_quotes_close_together_are_one_silence():
    m = _manifest([(60.0, [(0.0, 9.0), (10.0, 20.0), (21.0, 24.0), (25.0, 40.0)])],
                  quotes=[(0, 1), (0, 3)])  # fmt: skip
    assert quiet_spans(m) == [(10.0, 40.0)]


@pytest.mark.parametrize(
    ("first", "last", "want"),
    [
        # 語りが 5 秒だけ流れて引用に入る・引用のあとの語りが 5 秒だけ：音楽を一瞬だけ鳴らさない
        (5.0, 55.0, [(0.0, 20.0), (40.0, 60.0)]),
        (7.0, 53.0, [(7.0, 20.0), (40.0, 53.0)]),
    ],
)
def test_music_does_not_come_in_for_a_moment(first, last, want):
    m = _manifest(
        [(60.0, [(0.0, first - 0.6), (first, 20.0), (20.6, 39.4), (40.0, last), (last + 0.6, 59)])],
        quotes=[(0, 1), (0, 3)],
    )
    quiet = quiet_spans(m)
    assert quiet == want
    plays = plan_plays(60.0, [0.0], [180.0], quiet)
    assert [(p.start, p.end) for p in plays] == [(want[0][1] if want[0][0] == 0 else 0.0, 60.0)]


def test_volume_goes_to_zero_and_comes_back():
    t = np.array([0.0, 27.5, 28.6, 29.6, 35.0, 44.0, 45.0, 46.1, 60.0])
    got = volume_at(t, [(29.6, 44.0)])
    assert got == pytest.approx([1, 1, 0.5, 0, 0, 0, 0.5, 1, 1], abs=1e-6)
    assert volume_at(t, []) == pytest.approx(np.ones(len(t)))
    assert volume_at(np.array([0.0, 5.0]), [(0.0, 9.0)]) == pytest.approx([0, 0])


@needs_ffmpeg
def test_the_mark_of_the_audio_library(tmp_path):
    path = tmp_path / "a.mp3"
    subprocess.run(
        [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=440:d=1", "-id3v2_version", "0",
         "-write_xing", "0", str(path)],
        check=True,
    )  # fmt: skip
    plain = path.read_bytes()
    assert not music.from_library(path)
    # 今の「オーディオ ライブラリ」の MP3 には、作った道具（TSSE）が Google とだけ書いてある
    text = b"\x00Google"
    frame = b"TSSE" + len(text).to_bytes(4, "big") + b"\x00\x00" + text
    path.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00" + bytes([len(frame)]) + frame + plain)
    assert music.from_library(path)
    path.write_text("音ではない", "utf-8")
    assert not music.from_library(path)


# --- 曲だけの音 ----------------------------------------------------------------


def _tone(path: Path, sec: float, *, freq: float = 440.0, level: float = 0.2, rate: int = 44100):
    """両方の耳から同じ高さの音が出る曲の代わり。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='{level}*sin(2*PI*{freq}*t)|{level}*sin(2*PI*{freq}*t)':s={rate}:d={sec}",
         str(path)],
        check=True,
    )  # fmt: skip
    return path


def _join(path: Path, parts: list[Path]) -> Path:
    """音をつないで 1 つの曲にする。"""
    inputs = [x for p in parts for x in ("-i", str(p))]
    pads = "".join(f"[{i}:a]" for i in range(len(parts)))
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", *inputs, "-filter_complex",
         f"{pads}concat=n={len(parts)}:v=0:a=1[a]", "-map", "[a]", str(path)],
        check=True,
    )  # fmt: skip
    return path


def _voice(path: Path, spans: list[tuple[float, float]], sec: float, level: float = 0.3) -> Path:
    """語りの代わり：spans のあいだだけ音の出る、24000Hz・モノラルの wav。"""
    rate = 24000
    t = np.arange(round(sec * rate)) / rate
    on = np.zeros_like(t)
    for a, b in spans:
        on[(t >= a) & (t < b)] = 1.0
    x = level * np.sin(2 * math.pi * 200 * t) * on
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return path


def _bed(tmp_path: Path, m: VoiceManifest, tunes: list[Tune], **kw) -> Path:
    maker = music.BedMaker(m, tmp_path, tmp_path / "work", FFMPEG)
    return maker.write(tmp_path / "music.wav", tunes, **kw)


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (RATE, 2, 2)
        raw = np.frombuffer(w.readframes(w.getnframes()), "<i2")
    return raw.reshape(-1, 2) / 32768.0


def _rms_db(x: np.ndarray) -> float:
    return 20 * math.log10(max(float(np.sqrt(np.mean(np.square(x)))), 1e-9))


@needs_ffmpeg
def test_song_seconds_counts_the_sound(tmp_path):
    """長さの書いていない MP3（可変ビットレート）でも、本当の長さを答える。"""
    path = tmp_path / "静かに始まる.mp3"
    sound = "anoisesrc=d=40:a=0.3:r=44100,volume='if(lt(t,10),0.001,1)':eval=frame"
    cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", sound, "-q:a", "2", "-write_xing", "0"]
    subprocess.run([*cmd, str(path)], check=True)
    assert music.song_seconds(path) == pytest.approx(40, abs=0.2)
    (tmp_path / "こわれた.mp3").write_text("音ではない", "utf-8")
    with pytest.raises(MusicError, match="曲を読めません"):
        music.song_seconds(tmp_path / "こわれた.mp3")


@needs_ffmpeg
def test_loudness_of_a_known_tone(tmp_path):
    # 997Hz・両方の耳・−20dBFS の正弦波は −20 LUFS（ITU-R BS.1770 の決まりの確かめ方：
    # 片方の耳だけなら −23.01）
    f = _tone(tmp_path / "t.wav", 20, freq=997, level=0.1 * math.sqrt(1), rate=48000)
    got = music.loudness([str(f)], FFMPEG)
    assert got.whole == pytest.approx(-20.0, abs=0.3)
    assert got.loudest == pytest.approx(-20.0, abs=0.3)


@needs_ffmpeg
def test_the_loudest_place_is_found(tmp_path):
    parts = [_tone(tmp_path / f"{i}.wav", s, level=v) for i, (s, v) in
             enumerate([(12, 0.05), (4, 0.4), (10, 0.05)])]  # fmt: skip
    song = _join(tmp_path / "song.wav", parts)
    got = music.loudness([str(song)], FFMPEG)
    assert 14.9 <= got.loudest_end <= 16.1  # 3 秒の終わりの時刻


@needs_ffmpeg
def test_silence_is_refused(tmp_path):
    f = _tone(tmp_path / "t.wav", 5, level=0.0)
    with pytest.raises(MusicError, match="音が入っていない"):
        music.loudness([str(f)], FFMPEG)


@needs_ffmpeg
def test_bed_is_quiet_under_speech_and_silent_under_old_texts(tmp_path):
    spans = [(0.0, 20.0), (22.6, 40.0), (42.6, 58.8)]
    m = _manifest([(60.0, spans)], quotes=[(0, 1)])
    _voice(tmp_path / "voice/ch0.wav", spans, 60.0)
    song = _tone(tmp_path / "song.wav", 90, freq=440)
    out = _bed(tmp_path, m, [Tune(1, "曲", "作者", song, 20.0)])
    x = _read(out)
    assert len(x) == 60 * RATE  # 動画と同じ長さ
    voice = music.loudness([str(tmp_path / "voice/ch0.wav")], FFMPEG, before=music.VOICE).whole
    speaking = tmp_path / "speaking.wav"
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-ss", "5", "-t", "14", "-i", str(out), str(speaking)],
        check=True,
    )
    assert music.loudness([str(speaking)], FFMPEG).whole == pytest.approx(voice - 20, abs=1.0)
    assert np.abs(x[round(22.6 * RATE) : 40 * RATE]).max() == 0  # 昔の文章のあいだは無音
    # 始めと終わりは、少しずつ
    low = _rms_db(x[10 * RATE : 18 * RATE])
    assert _rms_db(x[: RATE // 50]) < low - 20
    assert _rms_db(x[-RATE // 50 :]) < low - 20


@needs_ffmpeg
def test_a_piece_is_the_same_sound_as_that_place_in_the_video(tmp_path):
    # 聞き比べで聞く音は、動画の同じ所の音と同じ
    spans = [(0.0, 9.0), (9.6, 20.0)]
    m = _manifest([(12.0, [(0.0, 11.0)]), (21.2, spans)], quotes=[(1, 0)])
    _voice(tmp_path / "voice/ch0.wav", [(0.0, 11.0)], 12.0)
    _voice(tmp_path / "voice/ch1.wav", spans, 21.2)
    tune = Tune(1, "曲", "作者", _tone(tmp_path / "song.wav", 60, freq=440), 20.0)
    maker = music.BedMaker(m, tmp_path, tmp_path / "work", FFMPEG)
    maker.write(tmp_path / "bed.wav", [tune])
    here = slice(round(8.3 * RATE), round(25.7 * RATE))
    bed = np.concatenate(list(maker.bed([tune], start=8.3, end=25.7))) / 32768.0
    assert np.array_equal(bed, _read(tmp_path / "bed.wav")[here])

    whole = tmp_path / "whole.wav"
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", *maker.voice_input, "-i", str(tmp_path / "bed.wav"),
         "-filter_complex", music.mix_filter(0, 1), "-map", "[a]", "-c:a", "pcm_s16le", str(whole)],
        check=True,
    )  # fmt: skip
    ours = maker.voice_piece(8.3, 25.7) / 32768.0 + bed
    assert np.abs(ours - _read(whole)[here]).max() <= 2 / 32768


@needs_ffmpeg
def test_loud_part_of_a_song_is_held_down(tmp_path):
    """静かに始まって大きく盛り上がる曲：いちばん大きい所でも、語りに近づきすぎない。"""
    spans = [(0.0, 60.0)]
    m = _manifest([(61.2, spans)])
    _voice(tmp_path / "voice/ch0.wav", spans, 61.2)
    quiet = _tone(tmp_path / "q.wav", 50, level=0.03)
    loud = _tone(tmp_path / "l.wav", 20, level=0.5)
    song = _join(tmp_path / "song.wav", [quiet, loud])
    out = _bed(tmp_path, m, [Tune(1, "曲", "作者", song, 20.0)])
    voice = music.loudness([str(tmp_path / "voice/ch0.wav")], FFMPEG, before=music.VOICE).whole
    assert music.loudness([str(out)], FFMPEG).loudest <= voice - 20 + music.PEAK_ROOM + 0.5


@needs_ffmpeg
def test_missing_or_broken_song_is_a_message(tmp_path):
    spans = [(0.0, 9.0)]
    m = _manifest([(10.2, spans)])
    _voice(tmp_path / "voice/ch0.wav", spans, 10.2)
    with pytest.raises(MusicError, match="曲"):
        _bed(tmp_path, m, [Tune(3, "無い曲", "", tmp_path / "no.mp3", 20.0)])
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not music")
    with pytest.raises(MusicError, match="こわれた曲"):
        _bed(tmp_path, m, [Tune(4, "こわれた曲", "", bad, 20.0)])


# --- 語りとの重ね合わせ ----------------------------------------------------------


def _decode(path: Path, *args: str) -> np.ndarray:
    """音を 48000Hz・ステレオの小数にほどく。"""
    cmd = [FFMPEG, "-v", "error", "-nostdin", "-i", str(path), *args, "-vn", "-ar", str(RATE)]
    raw = subprocess.run([*cmd, "-ac", "2", "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(raw.stdout, "<f4").reshape(-1, 2)


@needs_ffmpeg
def test_the_voice_is_not_changed_by_the_mix(tmp_path):
    """無音の曲を重ねた音は、曲の無い動画の語りと 1 サンプルも違わない。語りは、動画と
    同じように、半端な長さの章をつないだもの。"""
    spans, lengths = [(0.0, 1.0), (1.4, 2.5)], [70001 / 24000, 64999 / 24000, 72345 / 24000]
    voices = [_voice(tmp_path / f"{i}.wav", spans, x, level=PEAK) for i, x in enumerate(lengths)]
    chapters = tmp_path / "voice.txt"
    chapters.write_text("".join(f"file '{v}'\n" for v in voices), "utf-8")
    joined = ["-f", "concat", "-safe", "0", "-i", str(chapters)]
    silence = tmp_path / "silence.wav"
    with wave.open(str(silence), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(4 * round(sum(lengths) * RATE)))
    whole, mixed = tmp_path / "whole.wav", tmp_path / "mixed.wav"
    pcm = ["-c:a", "pcm_f32le", "-ar", str(RATE), "-ac", "2"]
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", *joined, "-af", music.VOICE, *pcm, str(whole)], check=True
    )
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-i", str(silence), *joined, "-i", str(silence),
         "-filter_complex", music.mix_filter(1, 2), "-map", "[a]", *pcm, str(mixed)],
        check=True,
    )  # fmt: skip
    plain = _decode(whole)
    assert len(plain) == 2 * (70001 + 64999 + 72345)
    assert np.array_equal(_decode(mixed), plain)
    # 語りは、章の wav と同じ大きさ（PEAK まで）で両方の耳に入る。ffmpeg の「モノラルをステレオに」
    # に任せると 0.707 倍になる。曲（MAX_AMPLITUDE まで）を足しても、1 を超えない
    assert np.array_equal(plain[:, 0], plain[:, 1])
    assert 0.999 * PEAK < np.abs(plain).max() < 1.03 * PEAK
    assert 1.03 * PEAK + music.MAX_AMPLITUDE < 1.0


@needs_ffmpeg
def test_render_episode_with_music(tmp_path, monkeypatch):
    from koten.media.model import Shot, ShotList
    from koten.render import ffmpeg as mod
    from koten.render.ffmpeg import RenderError, probe_duration, render_episode

    media = tmp_path / "SD カード's 古典" / "media"
    spans = [(0.0, 6.0), (6.4, 10.8)]
    m = _manifest([(12.0, spans), (12.0, spans)])
    for ch in m.chapters:
        _voice(media / ch.wav, spans, ch.duration)
    card = media / "cards" / "a.png"
    card.parent.mkdir(parents=True)
    subprocess.run(
        [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=navy:s=160x90", "-frames:v", "1",
         str(card)],
        check=True,
    )  # fmt: skip
    shots = ShotList(
        m.episode_id, 160, 90, 10,
        [Shot(c.chapter_id, 0.0, c.duration, "cards/a.png", "still", "title_card")
         for c in m.chapters],
    )  # fmt: skip
    commands: list[list[str]] = []
    run = mod._run
    monkeypatch.setattr(mod, "_run", lambda cmd, what: (commands.append(cmd), run(cmd, what)))
    plain = render_episode(media, m, shots, bitrate="200k", log=lambda _: None)
    assert not any("-filter_complex" in cmd for cmd in commands)  # 曲が無ければ、前と同じ作り方
    alone, video = _decode(plain), probe_duration(plain)
    # 声は、章の wav（_voice の 0.3）と同じ大きさで、両方の耳に入る（章ごとの mp4 も同じ）
    for path in (plain, media / "render" / "ch0.mp4"):
        ears = _rms_db(_decode(path)[2 * RATE : 5 * RATE])
        assert ears == pytest.approx(20 * math.log10(0.3 / math.sqrt(2)), abs=0.1)
    chapter = (media / "render" / "ch0.mp4").read_bytes()

    song = _tone(tmp_path / "曲's.wav", 30, freq=900)
    logs: list[str] = []
    out = render_episode(
        media, m, shots, bitrate="200k", log=logs.append,
        music=[Tune(1, "夜の曲", "作者", song, 20.0)],
    )  # fmt: skip
    assert out == plain and probe_duration(out) == pytest.approx(video, abs=0.03)
    assert any("「夜の曲」" in x for x in logs)
    both = _decode(out)
    n = min(len(alone), len(both))
    # 語りの休みの所（話していない 0.4 秒）で、曲の音がある・無い
    rest = slice(round(6.1 * RATE), round(6.3 * RATE))
    assert _rms_db(both[rest]) > _rms_db(alone[rest]) + 20
    # 足したのは小さな曲だけ：違いの大きさは、語りより 15dB より小さい
    talk = slice(2 * RATE, 5 * RATE)
    assert _rms_db(both[:n][talk] - alone[:n][talk]) < _rms_db(alone[talk]) - 15
    # 動画に入れた曲と、流れる所の記録
    inside = json.loads((media / music.RECORD).read_text("utf-8"))
    assert inside["songs"] == [
        {"n": 1, "title": "夜の曲", "artist": "作者", "sha": "", "level": ""}
    ]
    assert inside["plays"] == [{"n": 1, "start": 0.0, "end": 24.0}] and inside["quiet"] == []
    # 章ごとの mp4 は語りだけ（今までと同じ）
    assert (media / "render" / "ch0.mp4").read_bytes() == chapter
    assert not (media / "render" / "tmp").exists()

    # 曲を開けないときは、画面を作る前に止まり、前の動画と記録は残る
    before, commands[:] = out.read_bytes(), []
    with pytest.raises(RenderError, match="夜の曲"):
        render_episode(
            media, m, shots, bitrate="200k", log=lambda _: None,
            music=[Tune(1, "夜の曲", "作者", tmp_path / "no.mp3", 20.0)],
        )  # fmt: skip
    assert commands == [] and out.read_bytes() == before
    assert json.loads((media / music.RECORD).read_text("utf-8")) == inside
    render_episode(media, m, shots, bitrate="200k", log=lambda _: None)
    assert not (media / music.RECORD).exists()  # 音楽なしで作り直したら、記録も消える
