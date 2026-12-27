"""Edge-TTS playback, pure-numpy 24kHz Animalese synth, instant barge-in & micro-SFX chimes."""

from __future__ import annotations

import asyncio
import concurrent.futures
import re
import threading
import time
from typing import Callable

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

SAMPLE_RATE = 24000
ANIMALESE_MAX_SEC = 2.6

# Pentatonic ratios (major pentatonic: 1, 9/8, 5/4, 3/2, 5/3, 2)
_PENTATONIC_RATIOS = (1.0, 1.125, 1.25, 1.5, 1.667, 2.0)

_PERSONA_BASE_HZ = {
    "lively": 520.0,  # ~520-880 Hz
    "gentle": 380.0,  # ~380-620 Hz
    "pro": 280.0,     # ~280-440 Hz
}

_MOOD_PITCH_MULT = {
    "cheerful": 1.04,
    "proud": 1.08,
    "focused": 0.98,
    "worried": 0.92,
    "sleepy": 0.86,
}


def _synth_tone(freq: float, dur_s: float, vol: float = 0.12, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = int(sr * dur_s)
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
    wave = np.sin(2.0 * np.pi * freq * t) * vol
    fade = min(n // 4, int(sr * 0.012))
    if fade > 0:
        env = np.ones(n, dtype=np.float32)
        env[:fade] = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        env[-fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)
        wave *= env
    return wave


def _synth_syllable(freq_start: float, freq_end: float, dur_s: float, vol: float = 0.14, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Warm triangle + soft 2nd harmonic syllable with 8ms Hann anti-click fade."""
    n = max(1, int(sr * dur_s))
    t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
    freqs = np.linspace(freq_start, freq_end, n, endpoint=False, dtype=np.float32)
    phase = 2.0 * np.pi * np.cumsum(freqs) / float(sr)
    tri = (2.0 / np.pi) * np.arcsin(np.sin(phase))
    harm2 = 0.24 * np.sin(2.0 * phase)
    wave = (0.76 * tri + harm2).astype(np.float32) * vol
    fade = min(n // 2, int(sr * 0.008))  # 8ms Hann fade
    if fade > 1:
        win = np.hanning(fade * 2).astype(np.float32)
        wave[:fade] *= win[:fade]
        wave[-fade:] *= win[fade:]
    return wave


def synthesize_animalese_pcm(
    text: str,
    persona: str = "lively",
    mood: str = "cheerful",
    sr: int = SAMPLE_RATE,
    max_sec: float = ANIMALESE_MAX_SEC,
) -> np.ndarray:
    """Pure-numpy 24kHz Animalese/syllable-chime generator (0 GPU VRAM, <=2.6s)."""
    clean = (text or "").strip()
    if not clean:
        return np.zeros(0, dtype=np.float32)

    base_hz = _PERSONA_BASE_HZ.get(str(persona).lower(), 520.0)
    mood_mult = _MOOD_PITCH_MULT.get(str(mood).lower(), 1.0)
    max_samples = int(sr * max_sec)

    # Subsample long replies so total duration stays crisp and <= max_sec
    chars = list(clean)
    if len(chars) > 36:
        step = len(chars) / 36.0
        chars = [chars[int(i * step)] for i in range(36)]

    chunks: list[np.ndarray] = []
    word_gap = np.zeros(int(sr * 0.025), dtype=np.float32)
    punct_gap = np.zeros(int(sr * 0.09), dtype=np.float32)
    total = 0

    for idx, ch in enumerate(chars):
        if total >= max_samples:
            break
        if ch.isspace():
            chunks.append(word_gap)
            total += word_gap.size
            continue
        if ch in "。，！？!?,.;:；：、…~～":
            chunks.append(punct_gap)
            total += punct_gap.size
            continue

        code = ord(ch)
        ratio = _PENTATONIC_RATIOS[code % len(_PENTATONIC_RATIOS)]
        f0 = base_hz * ratio * mood_mult
        # Slight upward glide for questions, punchy peak for exclamations, gentle fall for endings
        next_ch = chars[idx + 1] if idx + 1 < len(chars) else ""
        if next_ch in ("？", "?"):
            f1 = f0 * 1.18
        elif next_ch in ("！", "!"):
            f1 = f0 * 1.12
        elif next_ch in ("。", ".") or idx == len(chars) - 1:
            f1 = f0 * 0.90
        else:
            f1 = f0 * (1.04 if (code & 1) else 0.97)

        dur_s = 0.046 + (code % 3) * 0.008  # 46..62ms syllable
        syl = _synth_syllable(f0, f1, dur_s, vol=0.14, sr=sr)
        chunks.append(syl)
        chunks.append(word_gap[: int(sr * 0.012)])
        total += syl.size + int(sr * 0.012)

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(chunks)
    if pcm.size > max_samples:
        pcm = pcm[:max_samples]
        tail_fade = min(pcm.size, int(sr * 0.012))
        if tail_fade > 0:
            pcm[-tail_fade:] *= np.linspace(1.0, 0.0, tail_fade, dtype=np.float32)
    return np.clip(pcm, -0.95, 0.95).astype(np.float32)


def _build_chime(kind: str) -> np.ndarray:
    gap = np.zeros(int(SAMPLE_RATE * 0.03), dtype=np.float32)
    if kind == "mic_on":
        return np.concatenate([_synth_tone(523.25, 0.075, 0.11), gap, _synth_tone(783.99, 0.11, 0.12)])
    if kind == "mic_off":
        return np.concatenate([_synth_tone(659.25, 0.075, 0.10), gap, _synth_tone(392.00, 0.12, 0.10)])
    if kind == "toggle_on":
        return np.concatenate([_synth_tone(587.33, 0.065, 0.09), gap, _synth_tone(880.00, 0.09, 0.09)])
    if kind == "toggle_off":
        return np.concatenate([_synth_tone(587.33, 0.065, 0.09), gap, _synth_tone(349.23, 0.09, 0.09)])
    if kind == "change":
        return np.concatenate([_synth_tone(659.25, 0.06, 0.09), gap, _synth_tone(987.77, 0.09, 0.10)])
    if kind == "error":
        return np.concatenate([_synth_tone(293.66, 0.11, 0.11), gap, _synth_tone(220.00, 0.14, 0.11)])
    # v4.0 micro-SFX cues
    if kind == "happy":
        return np.concatenate([_synth_tone(523.25, 0.055, 0.10), _synth_tone(659.25, 0.055, 0.10), _synth_tone(783.99, 0.09, 0.11)])
    if kind == "low_hp":
        return np.concatenate([_synth_tone(330.0, 0.08, 0.12), gap, _synth_tone(293.66, 0.11, 0.12)])
    if kind == "build_done":
        return np.concatenate([
            _synth_tone(523.25, 0.07, 0.10),
            _synth_tone(659.25, 0.07, 0.10),
            _synth_tone(783.99, 0.07, 0.10),
            _synth_tone(1046.5, 0.14, 0.11),
        ])
    if kind == "found_ore":
        return np.concatenate([_synth_tone(880.0, 0.05, 0.09), _synth_tone(1174.66, 0.09, 0.10)])
    if kind == "creeper":
        return np.concatenate([_synth_tone(980.0, 0.045, 0.11), _synth_tone(620.0, 0.055, 0.11)])
    # ping
    return _synth_tone(740.0, 0.08, 0.08)


def split_tts_sentences(text: str, min_chunk: int = 6) -> list[str]:
    """Split natural Chinese/English speech into clauses for low-latency pipelined TTS."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    raw_parts = [p.strip() for p in re.split(r"(?<=[。！？!?；;\n])", clean) if p and p.strip()]
    if len(raw_parts) <= 1:
        return [clean]
    merged: list[str] = []
    for part in raw_parts:
        if merged and (len(merged[-1]) < min_chunk or len(part) < 4):
            merged[-1] = (merged[-1] + part).strip()
        else:
            merged.append(part)
    return merged


class TTSPlayer:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._play_lock = threading.Lock()
        self._gen_lock = threading.Lock()
        self._gen = 0
        self._chime_lock = threading.Lock()
        self.is_speaking = False
        self.last_spoken_end = 0.0
        self.current_level = 0.0

    def stop(self) -> None:
        """Immediately interrupt active or queued TTS playback."""
        with self._gen_lock:
            self._gen += 1
            self._stop_event.set()

    def play_chime(self, kind: str) -> None:
        def _worker() -> None:
            if not self._chime_lock.acquire(blocking=False):
                return
            try:
                samples = _build_chime(kind)
                with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    stream.write(samples.reshape(-1, 1))
            except Exception:
                pass
            finally:
                self._chime_lock.release()

        threading.Thread(target=_worker, name=f"chime-{kind}", daemon=True).start()

    async def synthesize_pcm(self, text: str, voice: str, rate: str = "+8%") -> np.ndarray:
        comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
        buf = bytearray()
        async for chunk in comm.stream():
            if self._stop_event.is_set():
                return np.zeros(0, dtype=np.float32)
            if chunk.get("type") == "audio":
                buf.extend(chunk["data"])
        if not buf:
            return np.zeros(0, dtype=np.float32)
        decoded = miniaudio.decode(
            bytes(buf),
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1,
            sample_rate=SAMPLE_RATE,
        )
        pcm = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32) / 32768.0
        return pcm

    def speak_blocking(
        self,
        text: str,
        voice: str,
        rate: str = "+8%",
        on_start: Callable[[], None] | None = None,
        on_end: Callable[[], None] | None = None,
        mode: str = "edge_tts",
        persona: str = "lively",
        mood: str = "cheerful",
    ) -> bool:
        """Synthesize and play text synchronously. Returns True if completed, False if interrupted/failed."""
        clean = (text or "").strip()
        if not clean:
            return False

        sfx_mode = str(mode or "edge_tts").lower().strip()
        if sfx_mode == "silent":
            # Subtitle-only mode: still invoke lifecycle hooks cleanly without audio output
            if on_start:
                on_start()
            self.last_spoken_end = time.monotonic()
            if on_end:
                on_end()
            return True

        with self._gen_lock:
            self._gen += 1
            my_gen = self._gen
            self._stop_event.set()

        with self._play_lock:
            with self._gen_lock:
                if my_gen != self._gen:
                    # A newer speak() or stop() arrived while we were waiting on _play_lock
                    return False
                self._stop_event.clear()

            self.is_speaking = True
            self.current_level = 0.0
            completed = False
            try:
                if sfx_mode == "animalese":
                    pcm = synthesize_animalese_pcm(clean, persona=persona, mood=mood)
                    if pcm.size == 0 or self._stop_event.is_set() or my_gen != self._gen:
                        return False
                    if on_start:
                        on_start()
                    chunk_size = int(SAMPLE_RATE * 0.04)
                    with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                        idx = 0
                        while idx < pcm.size:
                            if self._stop_event.is_set() or my_gen != self._gen:
                                return False
                            part = pcm[idx : idx + chunk_size]
                            rms = float(np.sqrt(np.mean(part * part))) if part.size else 0.0
                            self.current_level = min(1.0, rms * 5.2)
                            stream.write(part.reshape(-1, 1))
                            idx += chunk_size
                    completed = True
                else:
                    sentences = split_tts_sentences(clean)
                    if not sentences:
                        return False

                    def _synth_one(sent: str) -> np.ndarray:
                        if self._stop_event.is_set() or my_gen != self._gen:
                            return np.zeros(0, dtype=np.float32)
                        return asyncio.run(self.synthesize_pcm(sent, voice=voice, rate=rate))

                    started_cb = False
                    chunk_size = int(SAMPLE_RATE * 0.04)
                    if len(sentences) == 1:
                        pcm = _synth_one(sentences[0])
                        if pcm.size == 0 or self._stop_event.is_set() or my_gen != self._gen:
                            return False
                        if on_start:
                            on_start()
                        with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                            idx = 0
                            while idx < pcm.size:
                                if self._stop_event.is_set() or my_gen != self._gen:
                                    return False
                                part = pcm[idx : idx + chunk_size]
                                rms = float(np.sqrt(np.mean(part * part))) if part.size else 0.0
                                self.current_level = min(1.0, rms * 5.2)
                                stream.write(part.reshape(-1, 1))
                                idx += chunk_size
                        completed = True
                    else:
                        # Sentence-pipelined prefetch: play sentence 0 while synthesizing sentence 1+
                        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                            futures = [pool.submit(_synth_one, s) for s in sentences]
                            with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                                for fut in futures:
                                    if self._stop_event.is_set() or my_gen != self._gen:
                                        return False
                                    try:
                                        pcm = fut.result(timeout=20.0)
                                    except Exception:
                                        continue
                                    if pcm.size == 0 or self._stop_event.is_set() or my_gen != self._gen:
                                        return False
                                    if not started_cb and on_start:
                                        started_cb = True
                                        on_start()
                                    idx = 0
                                    while idx < pcm.size:
                                        if self._stop_event.is_set() or my_gen != self._gen:
                                            return False
                                        part = pcm[idx : idx + chunk_size]
                                        rms = float(np.sqrt(np.mean(part * part))) if part.size else 0.0
                                        self.current_level = min(1.0, rms * 5.2)
                                        stream.write(part.reshape(-1, 1))
                                        idx += chunk_size
                            completed = started_cb or bool(sentences)
            except Exception:
                return False
            finally:
                self.is_speaking = False
                self.current_level = 0.0
                self.last_spoken_end = time.monotonic()
                if completed and on_end:
                    on_end()
            return completed
