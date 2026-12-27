"""Offline CPU Chinese STT (Sherpa-ONNX SenseVoice-Small INT8 + Silero VAD) with barge-in, wake-word & PTT."""

from __future__ import annotations

import ctypes
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np
import sherpa_onnx
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK_SIZE = 512  # 32ms frame matching Silero VAD window_size

TAG_RE = re.compile(r"<\|([^|]+)\|>")

PTT_VK_MAP: dict[str, int] = {
    "ralt": 0xA5,      # VK_RMENU
    "f8": 0x77,        # VK_F8
    "caps": 0x14,      # VK_CAPITAL
    "xbutton1": 0x05,  # VK_XBUTTON1
}


def parse_wake_words(raw: str) -> list[str]:
    parts = re.split(r"[,，;；\s]+", str(raw or "").strip())
    return [p.strip() for p in parts if p.strip()]


def filter_wake_word(
    text: str,
    wake_words: list[str],
    now_mono: float,
    last_awake_mono: float,
    window_sec: float = 15.0,
) -> tuple[bool, str, bool]:
    """Gate STT utterances by wake word or follow-up conversation window.

    Returns (accepted, cleaned_text, matched_wake_word).
    """
    clean = str(text or "").strip()
    if not clean:
        return False, "", False
    words = [w.strip() for w in (wake_words or []) if w and w.strip()]
    if not words:
        return True, clean, False
    lower_txt = clean.lower()
    for w in words:
        lw = w.lower()
        idx = lower_txt.find(lw)
        if idx >= 0:
            # Strip leading wake word + trailing polite punctuation
            if idx <= 3:
                after = clean[idx + len(w) :].lstrip("，,。！!？?、:： ")
                return True, (after or clean), True
            return True, clean, True
    if last_awake_mono > 0 and (now_mono - last_awake_mono) <= window_sec:
        return True, clean, False
    return False, "", False


def is_ptt_pressed(ptt_key: str) -> bool:
    """Poll Win32 async key state for push-to-talk; returns False on non-Windows."""
    if os.name != "nt":
        return False
    vk = PTT_VK_MAP.get(str(ptt_key or "ralt").lower().strip(), PTT_VK_MAP["ralt"])
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


def parse_sense_voice_text(raw: str) -> tuple[str, str]:
    """Extract clean text and emotion/event tags from SenseVoice output."""
    tags = TAG_RE.findall(raw or "")
    text = TAG_RE.sub("", raw or "").strip()
    emotion = ""
    for t in tags:
        if t.upper() in ("HAPPY", "SAD", "ANGRY", "FEARFUL", "DISGUSTED", "SURPRISED"):
            emotion = t.upper()
        elif t.upper() in ("LAUGHTER", "CRY", "SIGH"):
            emotion = f"{emotion}+{t.upper()}" if emotion else t.upper()
    return text, emotion


class VoiceListener:
    def __init__(
        self,
        sense_voice_dir: Path,
        vad_model_path: Path,
        on_utterance: Callable[[str, str], None],
        on_barge_in: Callable[[], None],
        is_tts_speaking: Callable[[], bool],
        num_threads: int = 4,
        get_last_tts_end: Callable[[], float] | None = None,
    ) -> None:
        self.sense_voice_dir = sense_voice_dir
        self.vad_model_path = vad_model_path
        self.on_utterance = on_utterance
        self.on_barge_in = on_barge_in
        self.is_tts_speaking = is_tts_speaking
        self.get_last_tts_end = get_last_tts_end or (lambda: 0.0)
        self.num_threads = num_threads
        self.mic_ready = False
        self.mic_device = ""
        self.last_error = ""

        self._recognizer: sherpa_onnx.OfflineRecognizer | None = None
        self._vad: sherpa_onnx.VoiceActivityDetector | None = None
        self._audio_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=200)
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._listening = False
        self._load_lock = threading.Lock()
        self._vad_lock = threading.Lock()
        self._last_barge_in = 0.0
        # v6.0: wake-word & push-to-talk trigger mode
        self.trigger_mode: str = "continuous"  # "continuous" | "wake_word" | "ptt"
        self.wake_words: list[str] = ["晓伊", "小伊", "小艺", "xiaoyi"]
        self.ptt_key: str = "ralt"
        self.wake_window_sec: float = 15.0
        self._last_awake_mono: float = 0.0
        self._ptt_buf: list[np.ndarray] = []
        self._ptt_was_down: bool = False
        # v7.0: smoothed live mic energy & wake-window state for HUD/panel waveform
        self.current_rms: float = 0.0

    def is_awake_window(self) -> bool:
        if self.trigger_mode != "wake_word":
            return False
        return bool(self._last_awake_mono and (time.monotonic() - self._last_awake_mono) <= self.wake_window_sec)

    def configure_trigger(self, mode: str = "continuous", wake_words: str = "", ptt_key: str = "ralt") -> None:
        m = str(mode or "continuous").lower().strip()
        self.trigger_mode = m if m in ("continuous", "wake_word", "ptt") else "continuous"
        if wake_words is not None and str(wake_words).strip():
            self.wake_words = parse_wake_words(wake_words)
        pk = str(ptt_key or "ralt").lower().strip()
        self.ptt_key = pk if pk in PTT_VK_MAP else "ralt"
        self._ptt_buf.clear()
        self._ptt_was_down = False

    def ensure_loaded(self) -> None:
        with self._load_lock:
            if self._recognizer is not None and self._vad is not None:
                return
            model_file = str(self.sense_voice_dir / "model.int8.onnx")
            tokens_file = str(self.sense_voice_dir / "tokens.txt")
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=model_file,
                tokens=tokens_file,
                num_threads=self.num_threads,
                sample_rate=SAMPLE_RATE,
                provider="cpu",
                language="auto",
                use_itn=True,
                debug=False,
            )
            vad_cfg = sherpa_onnx.VadModelConfig()
            vad_cfg.silero_vad.model = str(self.vad_model_path)
            vad_cfg.silero_vad.threshold = 0.50
            vad_cfg.silero_vad.min_silence_duration = 0.55
            vad_cfg.silero_vad.min_speech_duration = 0.25
            vad_cfg.silero_vad.window_size = BLOCK_SIZE
            vad_cfg.silero_vad.max_speech_duration = 18.0
            vad_cfg.sample_rate = SAMPLE_RATE
            vad_cfg.num_threads = 1
            vad_cfg.provider = "cpu"
            self._vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30)

    def transcribe_samples(self, samples: np.ndarray) -> tuple[str, str, float]:
        """Transcribe 16kHz mono float32 array directly. Returns (text, emotion, latency_ms)."""
        self.ensure_loaded()
        assert self._recognizer is not None
        t0 = time.perf_counter()
        stream = self._recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples.astype(np.float32))
        self._recognizer.decode_stream(stream)
        text, emotion = parse_sense_voice_text(stream.result.text)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return text, emotion, dt_ms

    def set_listening(self, enabled: bool) -> None:
        self._listening = enabled
        if not enabled:
            with self._vad_lock:
                if self._vad is not None:
                    try:
                        self._vad.reset()
                    except Exception:
                        pass
            while not self._audio_q.empty():
                try:
                    self._audio_q.get_nowait()
                except queue.Empty:
                    break

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="mc-stt", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._listening = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)

    def _run(self) -> None:
        try:
            self.ensure_loaded()
        except Exception as e:
            self.last_error = f"语音模型加载失败: {e}"
            return

        def _callback(indata, frames, time_info, status):
            if not self._listening or self._stop_event.is_set():
                return
            mono = indata[:, 0].copy()
            try:
                self._audio_q.put_nowait(mono)
            except queue.Full:
                pass

        while not self._stop_event.is_set():
            stream = None
            try:
                try:
                    dev_info = sd.query_devices(kind="input")
                    self.mic_device = str(dev_info.get("name") or "") if isinstance(dev_info, dict) else ""
                except Exception:
                    self.mic_device = ""
                stream = sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=BLOCK_SIZE,
                    callback=_callback,
                )
                stream.start()
                self.mic_ready = True
                self.last_error = ""
            except Exception as e:
                self.mic_ready = False
                self.last_error = f"麦克风打开失败，3 秒后重试: {e}"
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                self._stop_event.wait(3.0)
                continue

            assert self._vad is not None
            try:
                while not self._stop_event.is_set():
                    try:
                        block = self._audio_q.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if not self._listening:
                        continue

                    # Post-TTS 0.35s echo guard so speaker tail reverb doesn't self-trigger
                    last_end = self.get_last_tts_end()
                    if last_end and (time.monotonic() - last_end) < 0.35 and not self.is_tts_speaking():
                        continue

                    # v6.0 Push-to-Talk mode: buffer only while PTT key is held down
                    if self.trigger_mode == "ptt":
                        down = is_ptt_pressed(self.ptt_key)
                        if down:
                            rms_p = float(np.sqrt(np.mean(block * block)))
                            self.current_rms = 0.6 * self.current_rms + 0.4 * min(1.0, rms_p * 14.0)
                        else:
                            self.current_rms *= 0.72
                        if down:
                            if not self._ptt_was_down and self.is_tts_speaking():
                                self.on_barge_in()
                            self._ptt_was_down = True
                            if len(self._ptt_buf) < 600:  # ~19s cap
                                self._ptt_buf.append(block)
                        elif self._ptt_was_down:
                            self._ptt_was_down = False
                            if self._ptt_buf:
                                samples = np.concatenate(self._ptt_buf).astype(np.float32)
                                self._ptt_buf.clear()
                                if samples.size >= int(SAMPLE_RATE * 0.25):
                                    text, emotion, _ms = self.transcribe_samples(samples)
                                    if len(text.strip("。，！？.,!? ")) >= 1 and text.strip() not in ("嗯", "啊", "哦", "呃"):
                                        try:
                                            self.on_utterance(text, emotion)
                                        except Exception:
                                            pass
                        continue

                    rms = float(np.sqrt(np.mean(block * block)))
                    lvl = min(1.0, rms * 14.0)
                    self.current_rms = 0.65 * self.current_rms + 0.35 * lvl
                    # While TTS is speaking, require stronger RMS to reduce speaker echo self-triggering
                    if self.is_tts_speaking():
                        if rms < 0.045:
                            continue
                        now = time.monotonic()
                        if now - self._last_barge_in > 0.8:
                            self._last_barge_in = now
                            self.on_barge_in()

                    segments: list[np.ndarray] = []
                    with self._vad_lock:
                        if not self._listening:
                            continue
                        self._vad.accept_waveform(block)
                        while not self._vad.empty():
                            seg = self._vad.front
                            samples = np.asarray(seg.samples, dtype=np.float32).copy()
                            self._vad.pop()
                            segments.append(samples)

                    for samples in segments:
                        if samples.size < int(SAMPLE_RATE * 0.25):
                            continue
                        text, emotion, _ms = self.transcribe_samples(samples)
                        if len(text.strip("。，！？.,!? ")) < 1:
                            continue
                        if text.strip() in ("嗯", "啊", "哦", "呃"):
                            continue
                        if self.trigger_mode == "wake_word":
                            now_m = time.monotonic()
                            ok_wake, cleaned, matched = filter_wake_word(
                                text, self.wake_words, now_m, self._last_awake_mono, self.wake_window_sec
                            )
                            if not ok_wake:
                                continue
                            if matched or ok_wake:
                                self._last_awake_mono = now_m
                            text = cleaned
                        try:
                            self.on_utterance(text, emotion)
                        except Exception:
                            pass
            except Exception as e:
                self.last_error = f"录音流中断，3 秒后重试: {e}"
                self.mic_ready = False
            finally:
                if stream is not None:
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass
            if not self._stop_event.is_set():
                self._stop_event.wait(3.0)
        self.current_rms = 0.0
        self.mic_ready = False
