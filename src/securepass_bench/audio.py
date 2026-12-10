"""Audio input and output: read a recording (wav, or anything ffmpeg decodes), write a wav, resample, and the
keypad tones a call may carry."""

from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

DTMF = {'1': (697, 1209), '2': (697, 1336), '3': (697, 1477), 'A': (697, 1633),
        '4': (770, 1209), '5': (770, 1336), '6': (770, 1477), 'B': (770, 1633),
        '7': (852, 1209), '8': (852, 1336), '9': (852, 1477), 'C': (852, 1633),
        '*': (941, 1209), '0': (941, 1336), '#': (941, 1477), 'D': (941, 1633)}
RATE = 16000


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.clip(audio, -1, 1)
    channels = 1 if data.ndim == 1 else data.shape[1]
    pcm = (data * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def read_audio(path: Path) -> Tuple[np.ndarray, int]:
    """Read a 16-bit PCM wav (anything else is decoded with ffmpeg)."""
    path = Path(path)
    try:
        with wave.open(str(path), 'rb') as w:
            if w.getsampwidth() != 2 or w.getcomptype() != 'NONE':
                raise wave.Error('not 16-bit PCM')
            sr, channels = w.getframerate(), w.getnchannels()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
    except (wave.Error, EOFError):
        return _ffmpeg_read(path)
    if channels > 1:
        data = data.reshape(-1, channels)
    return data, sr


def _ffmpeg_read(path: Path) -> Tuple[np.ndarray, int]:
    import shutil
    import subprocess
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                            'stream=sample_rate,channels', '-of', 'json', str(path)], capture_output=True, check=True)
    info = json.loads(probe.stdout)['streams'][0]
    sr, channels = int(info['sample_rate']), int(info['channels'])
    raw = subprocess.run([shutil.which('ffmpeg') or 'ffmpeg', '-v', 'error', '-i', str(path), '-f', 'f32le', '-'],
                         capture_output=True, check=True).stdout
    data = np.frombuffer(raw, dtype='<f4').astype(np.float32)
    return (data.reshape(-1, channels) if channels > 1 else data), sr


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def dtmf_tone(key: str, sr: int = RATE, seconds: float = 0.11, level: float = 0.25) -> np.ndarray:
    low, high = DTMF[key]
    t = np.arange(int(seconds * sr)) / sr
    ramp = np.minimum(1, np.minimum(t, t[::-1]) / 0.004)
    return (level * (np.sin(2 * np.pi * low * t) + 0.8 * np.sin(2 * np.pi * high * t)) / 1.8 * ramp).astype(np.float32)


def resample(x: np.ndarray, sr: int, target: int) -> np.ndarray:
    """Band-limited resampling by FFT (exact length, no external tools)."""
    if sr == target:
        return x
    n_out = int(round(len(x) * target / sr))
    spec = np.fft.rfft(x, axis=0)
    n_bins = n_out // 2 + 1
    if n_bins <= spec.shape[0]:
        spec = spec[:n_bins]
    else:
        spec = np.concatenate([spec, np.zeros((n_bins - spec.shape[0],) + spec.shape[1:], spec.dtype)])
    y = np.fft.irfft(spec, n=n_out, axis=0) * (n_out / len(x))
    return y.astype(np.float32)


def dtmf_key(segment: np.ndarray, rate: int = RATE) -> Optional[str]:
    """The keypad key a tone stretch carries (Goertzel power at the 8 DTMF frequencies), or None."""
    if len(segment) < rate // 50:
        return None
    x = segment.astype(np.float64)

    def power(f):
        k = 2 * np.cos(2 * np.pi * f / rate)
        s1 = s2 = 0.0
        for v in x:
            s1, s2 = v + k * s1 - s2, s1
        return s1 * s1 + s2 * s2 - k * s1 * s2
    lows, highs = (697, 770, 852, 941), (1209, 1336, 1477, 1633)
    pl = {f: power(f) for f in lows}
    ph = {f: power(f) for f in highs}
    lo, hi = max(pl, key=pl.get), max(ph, key=ph.get)
    if pl[lo] <= 4 * sorted(pl.values())[-2] or ph[hi] <= 4 * sorted(ph.values())[-2]:
        return None
    return next((k for k, v in DTMF.items() if v == (lo, hi)), None)
