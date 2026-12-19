"""Edge-TTS playback with instant barge-in interruption and synthesized UI chimes."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Callable

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

SAMPLE_RATE = 24000


def _synth_tone(freq: float, dur_s: float, vol: float = 0.12, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = int(sr * dur_s)
    t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
    wave = np.sin(2.0 * np.pi * freq * t) * vol
    # Smooth fade-in/out envelope to avoid clicks
    fade = min(n // 4, int(sr * 0.012))
    if fade > 0:
        env = np.ones(n, dtype=np.float32)
        env[:fade] = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        env[-fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)
        wave *= env
    return wave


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
    # ping
    return _synth_tone(740.0, 0.08, 0.08)


class TTSPlayer:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._play_lock = threading.Lock()
        self._chime_lock = threading.Lock()
        self.is_speaking = False
        self.last_spoken_end = 0.0

    def stop(self) -> None:
        """Immediately interrupt active TTS playback."""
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
    ) -> bool:
        """Synthesize and play text synchronously. Returns True if completed, False if interrupted/failed."""
        clean = (text or "").strip()
        if not clean:
            return False
        self.stop()
        with self._play_lock:
            self._stop_event.clear()
            self.is_speaking = True
            completed = False
            try:
                pcm = asyncio.run(self.synthesize_pcm(clean, voice=voice, rate=rate))
                if pcm.size == 0 or self._stop_event.is_set():
                    return False
                if on_start:
                    on_start()
                chunk_size = int(SAMPLE_RATE * 0.04)  # 40ms chunks for fast barge-in
                with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    idx = 0
                    while idx < pcm.size:
                        if self._stop_event.is_set():
                            return False
                        part = pcm[idx : idx + chunk_size]
                        stream.write(part.reshape(-1, 1))
                        idx += chunk_size
                completed = True
            except Exception:
                return False
            finally:
                self.is_speaking = False
                self.last_spoken_end = time.monotonic()
                if on_end:
                    on_end()
            return completed
