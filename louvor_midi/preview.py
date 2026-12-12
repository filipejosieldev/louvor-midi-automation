"""Prévia em áudio sintetizada a partir das trilhas geradas.

Síntese simples por harmônicos (sem samples): serve para conferir notas,
acordes e ritmo — não tenta imitar os timbres da gravação original.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from .arrangement import TICKS_PER_BEAT, Track

# nome contém -> (ganho, decaimento, ataque_s, harmônicos, pan -1..1)
_STYLES = [
    ("mão direita", (0.16, 3.5, 0.01, [1, 0.45, 0.18, 0.06], 0.0)),
    ("mão esquerda", (0.14, 3.0, 0.01, [1, 0.4, 0.15], -0.2)),
    ("elétrico", (0.08, 2.2, 0.01, [1, 0.25, 0.08], 0.25)),
    ("Strings", (0.04, 0.25, 0.35, [1, 0.35, 0.18, 0.08, 0.04], 0.35)),
    ("Pad", (0.035, 0.18, 0.6, [1, 0.18, 0.05], -0.35)),
    ("Solo", (0.13, 1.2, 0.02, [1, 0.55, 0.3, 0.15, 0.07], 0.0)),
    ("Baixo", (0.16, 1.8, 0.01, [1, 0.3, 0.08], 0.0)),
]
_DEFAULT_STYLE = (0.10, 2.0, 0.01, [1, 0.3, 0.1], 0.0)


def _style_for(track_name: str):
    for fragment, style in _STYLES:
        if fragment in track_name:
            return style
    return _DEFAULT_STYLE


def render_preview(tracks: list[Track], bpm: float, duration_s: float,
                   out_path: str | Path, sample_rate: int = 44100) -> Path:
    """Renderiza a prévia; MP3 se o ffmpeg estiver disponível, senão WAV."""
    seconds_per_tick = 60.0 / bpm / TICKS_PER_BEAT
    total_s = duration_s + 1.5
    left = np.zeros(int(total_s * sample_rate))
    right = np.zeros(int(total_s * sample_rate))
    rng = np.random.default_rng(7)

    for track in tracks:
        if track.channel == 9:
            for n in track.notes:
                start = n.start_tick * seconds_per_tick
                idx = int(start * sample_rate)
                amp = 0.22 * n.velocity / 100
                if n.pitch == 36:      # bumbo
                    t = np.arange(int(0.22 * sample_rate)) / sample_rate
                    sig = np.sin(2 * np.pi * (120 - 70 * t / 0.22) * t) * np.exp(-18 * t)
                elif n.pitch == 38:    # caixa
                    t = np.arange(int(0.16 * sample_rate)) / sample_rate
                    sig = (rng.standard_normal(len(t)) * 0.7
                           + np.sin(2 * np.pi * 190 * t) * 0.5) * np.exp(-22 * t)
                elif n.pitch == 49:    # prato de ataque
                    t = np.arange(int(0.9 * sample_rate)) / sample_rate
                    sig = rng.standard_normal(len(t)) * np.exp(-5 * t)
                    amp *= 0.5
                else:                  # chimbal e demais peças
                    t = np.arange(int(0.05 * sample_rate)) / sample_rate
                    noise = rng.standard_normal(len(t))
                    sig = np.diff(np.concatenate([[0], noise])) * np.exp(-60 * t)
                    amp *= 0.35
                count = min(len(sig), len(left) - idx)
                if count > 0:
                    left[idx:idx + count] += amp * sig[:count]
                    right[idx:idx + count] += amp * sig[:count]
            continue

        gain, decay, attack, harmonics, pan = _style_for(track.name)
        is_solo = "Solo" in track.name
        is_strings = "Strings" in track.name
        for n in track.notes:
            start = n.start_tick * seconds_per_tick
            duration = n.duration_tick * seconds_per_tick
            idx = int(start * sample_rate)
            length = min(len(left) - idx, int((duration + 0.8) * sample_rate))
            if length <= 0:
                continue
            t = np.arange(length) / sample_rate
            freq = 440.0 * 2 ** ((n.pitch - 69) / 12)
            vibrato = 0.004 * np.sin(2 * np.pi * 5.2 * t) if (is_solo and duration > 0.6) else 0.0
            sig = np.zeros(length)
            for i, h in enumerate(harmonics, start=1):
                phase = 0.1 * i if is_strings else 0.0
                sig += h * np.sin(2 * np.pi * freq * i * (t + vibrato) + phase)
            envelope = np.ones(length)
            attack_samples = int(attack * sample_rate)
            if attack_samples > 0:
                envelope[:attack_samples] = np.linspace(0, 1, attack_samples)
            envelope *= np.exp(-decay * np.maximum(0, t - duration * 0.7))
            fade = min(length, int(0.08 * sample_rate))
            if fade > 0:
                envelope[-fade:] *= np.linspace(1, 0, fade)
            amp = gain * (n.velocity / 100)
            left[idx:idx + length] += amp * sig * envelope * (1 - max(pan, 0) * 0.5)
            right[idx:idx + length] += amp * sig * envelope * (1 + min(pan, 0) * 0.5)

    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-9)
    stereo = np.column_stack([left, right]) / peak * 0.82
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wav_path = out.with_suffix(".wav")
    wavfile.write(wav_path, sample_rate, (stereo * 32767).astype(np.int16))
    if out.suffix.lower() == ".mp3" and shutil.which("ffmpeg"):
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-i", str(wav_path), "-codec:a", "libmp3lame", "-b:a", "160k", str(out)],
            check=True,
        )
        wav_path.unlink(missing_ok=True)
        return out
    return wav_path
