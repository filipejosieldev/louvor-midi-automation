"""Análise do áudio: andamento, tonalidade, grade de compassos e acordes.

Heurísticas simples e transparentes (autocorrelação do envelope de ataques,
croma + perfis de Krumhansl, casamento de acordes por compasso). Servem como
ponto de partida: tudo pode ser corrigido pelo arquivo de configuração.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import stft

from .music import Chord, ChordSegment, Key, Note, pc_name

_KRUMHANSL_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_KRUMHANSL_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class AudioData:
    sample_rate: int
    samples: np.ndarray  # mono float32 em [-1, 1]
    duration_s: float
    wav_path: Path       # WAV mono normalizado (para o Basic Pitch)


def decode_audio(input_path: str | Path, work_dir: str | Path | None = None) -> AudioData:
    """Decodifica qualquer formato suportado pelo ffmpeg para WAV mono 22050 Hz."""
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg não encontrado. Instale o ffmpeg (veja o README) — ele é "
            "necessário para ler MP3/MP4/WAV etc."
        )
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"arquivo de áudio não encontrado: {src}")
    out_dir = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="louvor-midi-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / "mono.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
         "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", str(wav_path)],
        check=True,
    )
    sr, data = wavfile.read(wav_path)
    samples = data.astype(np.float32) / 32768.0
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if peak > 0:
        samples = samples / peak * 0.95
        wavfile.write(wav_path, sr, (samples * 32767).astype(np.int16))
    return AudioData(sample_rate=sr, samples=samples,
                     duration_s=len(samples) / sr, wav_path=wav_path)


@dataclass
class Analysis:
    bpm: float
    key: Key
    offset_s: float                 # instante (s) do início do compasso 1
    beats_per_bar: int
    n_bars: int
    bar_chords: list[list[ChordSegment]]
    bar_intensity: list[float]      # 0..1 por compasso (dinâmica relativa)
    tempo_candidates: list[tuple[float, float]] = field(default_factory=list)
    key_candidates: list[tuple[float, str]] = field(default_factory=list)

    @property
    def beat_s(self) -> float:
        return 60.0 / self.bpm

    @property
    def bar_s(self) -> float:
        return self.beats_per_bar * self.beat_s

    def bar_start_s(self, bar: int) -> float:
        return self.offset_s + bar * self.bar_s


def _spectral_features(audio: AudioData):
    freqs, times, z = stft(audio.samples, audio.sample_rate,
                           window="hann", nperseg=4096, noverlap=3072)
    mag = np.abs(z)
    flux = np.sum(np.maximum(np.diff(np.log1p(mag * 10), axis=1), 0), axis=0)
    flux = np.concatenate([[0.0], flux])
    chroma = np.zeros((12, mag.shape[1]))
    for i, fr in enumerate(freqs):
        if 50 <= fr <= 4000:
            midi = 69 + 12 * math.log2(fr / 440.0)
            chroma[int(round(midi)) % 12] += mag[i]
    chroma /= (np.sum(chroma, axis=0, keepdims=True) + 1e-9)
    return times, flux, chroma


def estimate_bpm(times: np.ndarray, flux: np.ndarray,
                 min_bpm: float = 50.0, max_bpm: float = 180.0) -> tuple[float, list[tuple[float, float]]]:
    """Autocorrelação do envelope de ataques; devolve o melhor BPM e candidatos."""
    if len(times) < 3:
        return 80.0, []
    dt = float(times[1] - times[0])
    centered = flux - np.mean(flux)
    autocorr = np.correlate(centered, centered, "full")[len(centered) - 1:]
    if autocorr[0] <= 0:
        return 80.0, []
    scores: list[tuple[float, float]] = []
    bpm = min_bpm
    while bpm <= max_bpm + 1e-9:
        lag = int(round(60.0 / bpm / dt))
        if 0 < lag < len(autocorr):
            # Leve preferência pela faixa típica de louvor (60–120) para
            # desempatar oitavas de andamento (ex.: 77 vs 154).
            prior = 1.0 if 55 <= bpm <= 130 else 0.82
            scores.append((float(autocorr[lag] / autocorr[0]) * prior, bpm))
        bpm += 0.5
    scores.sort(reverse=True)
    best = round(scores[0][1]) if scores else 80
    return float(best), [(round(s, 3), b) for s, b in scores[:5]]


def _key_from_profile(profile: np.ndarray,
                      bass_profile: np.ndarray | None = None) -> tuple[Key, list[tuple[float, str]]]:
    results: list[tuple[float, Key]] = []
    for root in range(12):
        for mode, template in (("maior", _KRUMHANSL_MAJOR), ("menor", _KRUMHANSL_MINOR)):
            corr = float(np.corrcoef(np.roll(template, root), profile)[0, 1])
            if bass_profile is not None:
                # A fundamental aparece muito no baixo; bônus pequeno para
                # desempatar tonalidades vizinhas (ex.: Eb maior vs Bb maior).
                corr += 0.25 * float(bass_profile[root])
            results.append((corr, Key(root_pc=root, mode=mode)))
    results.sort(key=lambda x: -x[0])
    best = results[0][1]
    candidates = [(round(score, 3), key.label) for score, key in results[:5]]
    return best, candidates


def estimate_key(chroma: np.ndarray) -> tuple[Key, list[tuple[float, str]]]:
    return _key_from_profile(np.mean(chroma, axis=1))


def estimate_key_from_notes(notes: list[Note]) -> tuple[Key, list[tuple[float, str]]]:
    """Tonalidade pelo perfil de classes de altura das notas transcritas.

    Costuma ser bem mais confiável que o croma do áudio, porque a
    transcrição já separou as notas da mix.
    """
    profile = np.zeros(12)
    bass_profile = np.zeros(12)
    for n in notes:
        if n.amp < 0.40:
            continue
        weight = min(n.duration, 4.0) * n.amp
        profile[n.pitch % 12] += weight
        if n.pitch < 52:
            bass_profile[n.pitch % 12] += weight
    if profile.sum() == 0:
        return Key(root_pc=0, mode="maior"), []
    profile /= profile.sum()
    if bass_profile.sum() > 0:
        bass_profile /= bass_profile.sum()
    else:
        bass_profile = None
    return _key_from_profile(profile, bass_profile)


def _grid_alignment_score(starts: np.ndarray, weights: np.ndarray, bpm: float) -> float:
    grid_s = 30.0 / bpm  # colcheia
    best = 0.0
    for k in range(32):
        phase = k * grid_s / 32
        distance = np.abs(((starts - phase) / grid_s) % 1.0)
        distance = np.minimum(distance, 1.0 - distance) * grid_s
        score = float(np.sum(weights * np.exp(-((distance / 0.05) ** 2))))
        best = max(best, score)
    return best


def refine_bpm(notes: list[Note], initial_bpm: float) -> float:
    """Refina o andamento alinhando os ataques das notas à grade de colcheias.

    A autocorrelação do áudio tem resolução grossa (vários BPM empatam);
    o alinhamento das notas transcritas costuma ter um pico bem definido.
    Só aceita o refinamento se ele melhorar o alinhamento de forma clara,
    para não piorar músicas com andamento livre/rubato.
    """
    strong = [n for n in notes if n.amp >= 0.45]
    if len(strong) < 50:
        return initial_bpm
    starts = np.array([n.start for n in strong])
    weights = np.array([n.amp * (1.5 if n.pitch < 52 else 1.0) for n in strong])
    initial_score = _grid_alignment_score(starts, weights, initial_bpm)
    best_bpm, best_score = initial_bpm, initial_score
    candidate = max(40.0, initial_bpm - 6.0)
    while candidate <= initial_bpm + 6.0 + 1e-9:
        score = _grid_alignment_score(starts, weights, candidate)
        if score > best_score:
            best_bpm, best_score = candidate, score
        candidate += 0.25
    if best_score > 1.12 * initial_score:
        return round(best_bpm * 2) / 2  # arredonda para o meio BPM mais próximo
    return initial_bpm


def estimate_offset(notes: list[Note], bpm: float, beats_per_bar: int = 4) -> float:
    """Acha o deslocamento da grade de compassos que melhor alinha os ataques.

    Testa deslocamentos em passos de colcheia a partir do primeiro ataque
    forte, premiando notas (principalmente graves) no início do compasso.
    """
    if not notes:
        return 0.0
    beat_s = 60.0 / bpm
    bar_s = beats_per_bar * beat_s
    first = min(n.start for n in notes if n.amp >= 0.45) if any(n.amp >= 0.45 for n in notes) else notes[0].start
    base = max(0.0, first - bar_s)
    best_offset, best_score = base, -1.0
    steps = beats_per_bar * 4  # resolução de semicolcheia dentro de um compasso
    for k in range(steps + 1):
        offset = base + k * (bar_s / steps)
        score = 0.0
        for n in notes:
            if n.start < offset:
                continue
            phase = ((n.start - offset) % bar_s)
            distance = min(phase, bar_s - phase)
            weight = math.exp(-((distance / 0.06) ** 2)) * n.amp
            score += weight * (1.6 if n.pitch < 52 else 1.0)
        if score > best_score:
            best_offset, best_score = offset, score
    # Recua compassos inteiros para começar o mais cedo possível sem ficar negativo.
    while best_offset - bar_s >= 0:
        best_offset -= bar_s
    return round(best_offset, 3)


def _chord_candidates(key: Key) -> list[Chord]:
    """Campo harmônico + dominantes secundárias simples (V de cada grau maior)."""
    chords = list(key.diatonic_chords())
    seen = {(c.root_pc, c.quality) for c in chords}
    for chord in list(chords):
        dominant = Chord.from_parts((chord.root_pc + 7) % 12, "7")
        if (dominant.root_pc, dominant.quality) not in seen:
            chords.append(dominant)
            seen.add((dominant.root_pc, dominant.quality))
    return chords


def detect_bar_chords(notes: list[Note], key: Key, offset_s: float, bpm: float,
                      n_bars: int, beats_per_bar: int = 4) -> list[list[ChordSegment]]:
    """Um acorde por compasso (ou dois, se a segunda metade mudar claramente)."""
    beat_s = 60.0 / bpm
    bar_s = beats_per_bar * beat_s
    candidates = _chord_candidates(key)
    templates = []
    for chord in candidates:
        vec = np.zeros(12)
        for pc in chord.pcs:
            vec[pc] = 1.0
        templates.append(vec / np.linalg.norm(vec))

    def best_chord(start_s: float, end_s: float) -> tuple[Chord, float]:
        vec = np.zeros(12)
        bass = np.zeros(12)
        for n in notes:
            overlap = max(0.0, min(n.end, end_s) - max(n.start, start_s))
            if overlap > 0:
                vec[n.pitch % 12] += overlap * n.amp
                if n.pitch < 52:
                    bass[n.pitch % 12] += overlap * n.amp
        if vec.sum() == 0:
            return candidates[0], 0.0
        vec = vec / np.linalg.norm(vec)
        bass_total = bass.sum()
        best, best_score = candidates[0], -1.0
        for chord, template in zip(candidates, templates):
            score = float(np.dot(vec, template))
            if bass_total > 0:
                score += 0.30 * float(bass[chord.bass_pc] / bass_total)
            if score > best_score:
                best, best_score = chord, score
        return best, best_score

    bars: list[list[ChordSegment]] = []
    half = beats_per_bar / 2
    for bar in range(n_bars):
        start = offset_s + bar * bar_s
        whole, whole_score = best_chord(start, start + bar_s)
        first, first_score = best_chord(start, start + half * beat_s)
        second, second_score = best_chord(start + half * beat_s, start + bar_s)
        # Só divide o compasso se as duas metades concordarem melhor que o todo
        # e forem acordes diferentes (ex.: Ab -> Bb no fim do ciclo).
        if (first.label != second.label
                and (first_score + second_score) / 2 > whole_score + 0.04):
            bars.append([
                ChordSegment(first, start_beat=0.0, duration_beats=half),
                ChordSegment(second, start_beat=half, duration_beats=half),
            ])
        else:
            bars.append([ChordSegment(whole, start_beat=0.0,
                                      duration_beats=float(beats_per_bar))])
    return bars


def bar_intensities(audio: AudioData, offset_s: float, bpm: float,
                    n_bars: int, beats_per_bar: int = 4) -> list[float]:
    """RMS por compasso normalizado (0..1), usado para a dinâmica das camadas."""
    bar_s = beats_per_bar * 60.0 / bpm
    rms = []
    for bar in range(n_bars):
        start = int((offset_s + bar * bar_s) * audio.sample_rate)
        end = int((offset_s + (bar + 1) * bar_s) * audio.sample_rate)
        segment = audio.samples[max(0, start):end]
        rms.append(float(np.sqrt(np.mean(segment ** 2))) if len(segment) else 0.0)
    if not rms or max(rms) <= 0:
        return [0.7] * n_bars
    peak = max(rms)
    # Comprime a faixa para a dinâmica não exagerar (0.35..1.0).
    return [round(0.35 + 0.65 * (value / peak), 3) for value in rms]


def analyze(audio: AudioData, notes: list[Note], bpm: float | None = None,
            key: Key | None = None, offset_s: float | None = None,
            beats_per_bar: int = 4) -> Analysis:
    times, flux, chroma = _spectral_features(audio)
    tempo_candidates: list[tuple[float, float]] = []
    key_candidates: list[tuple[float, str]] = []
    if bpm is None:
        bpm, tempo_candidates = estimate_bpm(times, flux)
        bpm = refine_bpm(notes, bpm)
    if key is None:
        if len(notes) >= 50:
            key, key_candidates = estimate_key_from_notes(notes)
        else:
            key, key_candidates = estimate_key(chroma)
    if offset_s is None:
        offset_s = estimate_offset(notes, bpm, beats_per_bar)
    bar_s = beats_per_bar * 60.0 / bpm
    n_bars = max(1, math.ceil((audio.duration_s - offset_s) / bar_s))
    # Descarta compassos finais praticamente vazios (fade/silêncio).
    intensities = bar_intensities(audio, offset_s, bpm, n_bars, beats_per_bar)
    while n_bars > 1 and intensities[-1] <= 0.37:
        n_bars -= 1
        intensities.pop()
    bar_chords = detect_bar_chords(notes, key, offset_s, bpm, n_bars, beats_per_bar)
    return Analysis(
        bpm=float(bpm), key=key, offset_s=float(offset_s),
        beats_per_bar=beats_per_bar, n_bars=n_bars, bar_chords=bar_chords,
        bar_intensity=intensities,
        tempo_candidates=tempo_candidates, key_candidates=key_candidates,
    )


def format_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    return f"{int(seconds // 60)}:{seconds % 60:05.2f}"


def parse_time(text: str | float | int) -> float:
    """Aceita segundos ('172.5') ou 'm:ss' / 'm:ss.cc' ('2:52')."""
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).strip()
    if ":" in t:
        parts = t.split(":")
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        raise ValueError(f"tempo inválido: {text!r} (use segundos ou m:ss)")
    return float(t)


__all__ = [
    "Analysis", "AudioData", "analyze", "bar_intensities", "decode_audio",
    "detect_bar_chords", "estimate_bpm", "estimate_key", "estimate_offset",
    "format_time", "parse_time", "pc_name",
]
