"""Teoria musical básica: notas, tonalidades, acordes, voicings e quantização.

Este módulo não depende de áudio nem de bibliotecas externas, para poder ser
testado com dados sintéticos.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Nomes preferindo bemóis (comuns em louvor: Eb, Bb, Ab...). O índice é a
# classe de altura (pitch class): C=0, C#=1, ..., B=11.
PC_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
PC_NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

_ROOT_RE = re.compile(r"^([A-G])(#|b)?(.*)$")

QUALITIES = {
    "": ([0, 4, 7], ""),
    "maj": ([0, 4, 7], ""),
    "M": ([0, 4, 7], ""),
    "m": ([0, 3, 7], "m"),
    "min": ([0, 3, 7], "m"),
    "-": ([0, 3, 7], "m"),
    "7": ([0, 4, 7, 10], "7"),
    "maj7": ([0, 4, 7, 11], "maj7"),
    "M7": ([0, 4, 7, 11], "maj7"),
    "m7": ([0, 3, 7, 10], "m7"),
    "mMaj7": ([0, 3, 7, 11], "mMaj7"),
    "dim": ([0, 3, 6], "dim"),
    "°": ([0, 3, 6], "dim"),
    "aug": ([0, 4, 8], "aug"),
    "+": ([0, 4, 8], "aug"),
    "sus4": ([0, 5, 7], "sus4"),
    "sus2": ([0, 2, 7], "sus2"),
    "sus": ([0, 5, 7], "sus4"),
    "add9": ([0, 4, 7, 14], "add9"),
    "6": ([0, 4, 7, 9], "6"),
    "m6": ([0, 3, 7, 9], "m6"),
    "9": ([0, 4, 7, 10, 14], "9"),
    "m9": ([0, 3, 7, 10, 14], "m9"),
    "5": ([0, 7], "5"),
}

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]  # menor natural


def parse_root(text: str) -> tuple[int, str]:
    """'Eb' -> (3, 'Eb'); 'F#' -> (6, 'F#'). Levanta ValueError se inválido."""
    m = _ROOT_RE.match(text.strip())
    if not m:
        raise ValueError(f"nota fundamental inválida: {text!r}")
    letter, accidental, _ = m.groups()
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[letter]
    if accidental == "#":
        base += 1
    elif accidental == "b":
        base -= 1
    return base % 12, letter + (accidental or "")


def pc_name(pc: int, prefer_flat: bool = True) -> str:
    names = PC_NAMES if prefer_flat else PC_NAMES_SHARP
    return names[pc % 12]


def note_name(midi_pitch: int, prefer_flat: bool = True) -> str:
    return f"{pc_name(midi_pitch, prefer_flat)}{midi_pitch // 12 - 1}"


@dataclass(frozen=True)
class Key:
    root_pc: int
    mode: str  # "maior" ou "menor"

    @property
    def scale_pcs(self) -> set[int]:
        steps = MAJOR_SCALE if self.mode == "maior" else MINOR_SCALE
        return {(self.root_pc + s) % 12 for s in steps}

    @property
    def label(self) -> str:
        return f"{pc_name(self.root_pc)} {self.mode}"

    @property
    def mido_key(self) -> str:
        """Nome aceito pelo mido em key_signature (ex.: 'Eb', 'Cm')."""
        return pc_name(self.root_pc) + ("m" if self.mode == "menor" else "")

    def diatonic_chords(self) -> list["Chord"]:
        """Acordes de tríade do campo harmônico, na ordem dos graus."""
        if self.mode == "maior":
            degrees = [(0, ""), (2, "m"), (4, "m"), (5, ""), (7, ""), (9, "m"), (11, "dim")]
        else:
            degrees = [(0, "m"), (2, "dim"), (3, ""), (5, "m"), (7, "m"), (8, ""), (10, "")]
        return [Chord.from_parts((self.root_pc + step) % 12, quality) for step, quality in degrees]


def parse_key(text: str) -> Key:
    """Aceita 'Eb', 'Eb maior', 'C# menor', 'Am', 'sol maior' não — só cifras."""
    t = text.strip()
    mode = "maior"
    low = t.lower()
    for word, m in (("menor", "menor"), ("minor", "menor"), ("maior", "maior"), ("major", "maior")):
        if low.endswith(word):
            mode = m
            t = t[: -len(word)].strip()
            break
    else:
        # 'Am' / 'C#m' sem a palavra: 'm' final indica menor.
        m = _ROOT_RE.match(t)
        if m and m.group(3) == "m":
            mode = "menor"
            t = t[:-1]
    root_pc, _ = parse_root(t)
    return Key(root_pc=root_pc, mode=mode)


@dataclass(frozen=True)
class Chord:
    root_pc: int
    quality: str  # chave normalizada de QUALITIES (ex.: '', 'm', '7')
    bass_pc: int  # nota do baixo (inversão), igual à fundamental se não houver barra

    @classmethod
    def from_parts(cls, root_pc: int, quality: str, bass_pc: int | None = None) -> "Chord":
        if quality not in QUALITIES:
            raise ValueError(f"qualidade de acorde não suportada: {quality!r}")
        return cls(root_pc=root_pc % 12, quality=quality,
                   bass_pc=(root_pc if bass_pc is None else bass_pc) % 12)

    @property
    def intervals(self) -> list[int]:
        return QUALITIES[self.quality][0]

    @property
    def pcs(self) -> set[int]:
        return {(self.root_pc + i) % 12 for i in self.intervals}

    @property
    def label(self) -> str:
        base = pc_name(self.root_pc) + QUALITIES[self.quality][1]
        if self.bass_pc != self.root_pc:
            base += "/" + pc_name(self.bass_pc)
        return base


def parse_chord(text: str) -> Chord:
    """Aceita 'Eb', 'Cm', 'Ab/Eb', 'Bb7', 'F#m7', 'Gsus4', 'Cadd9'..."""
    t = text.strip()
    if not t:
        raise ValueError("acorde vazio")
    main, _, bass = t.partition("/")
    m = _ROOT_RE.match(main.strip())
    if not m:
        raise ValueError(f"acorde inválido: {text!r}")
    root_pc, _ = parse_root(main.strip())
    quality = m.group(3).strip()
    # Extensões digitadas como '7M' (comum no Brasil) viram maj7.
    if quality == "7M":
        quality = "maj7"
    if quality not in QUALITIES:
        raise ValueError(
            f"qualidade de acorde não suportada em {text!r}: {quality!r}. "
            f"Suportadas: {', '.join(sorted(k for k in QUALITIES if k))} e tríade maior sem sufixo."
        )
    bass_pc = parse_root(bass.strip())[0] if bass.strip() else None
    return Chord.from_parts(root_pc, quality, bass_pc)


@dataclass(frozen=True)
class ChordSegment:
    """Um acorde ocupando parte de um compasso (em tempos, 0 = início)."""
    chord: Chord
    start_beat: float = 0.0
    duration_beats: float = 4.0

    @property
    def label(self) -> str:
        return self.chord.label


def parse_bar_chords(text: str, beats_per_bar: int = 4) -> list[ChordSegment]:
    """'Eb' -> um segmento; 'Ab -> Bb' -> metade/metade; 'Eb | Cm Gm' idem.

    Separadores aceitos: '->', '→', '|', ',' ou espaço entre acordes.
    Os acordes dividem o compasso em partes iguais.
    """
    cleaned = text.replace("→", "->")
    if "->" in cleaned:
        parts = [p.strip() for p in cleaned.split("->") if p.strip()]
    elif "|" in cleaned:
        parts = [p.strip() for p in cleaned.split("|") if p.strip()]
    elif "," in cleaned:
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    else:
        parts = cleaned.split()
    if not parts:
        raise ValueError(f"nenhum acorde em {text!r}")
    each = beats_per_bar / len(parts)
    return [ChordSegment(parse_chord(p), start_beat=i * each, duration_beats=each)
            for i, p in enumerate(parts)]


def bar_label(segments: list[ChordSegment]) -> str:
    return " -> ".join(s.label for s in segments)


def voicing(chord: Chord, center: int, low: int = 36, high: int = 84,
            max_notes: int = 4) -> list[int]:
    """Posiciona as notas do acorde em volta de `center`, dentro de [low, high].

    Para acordes com mais de `max_notes` notas, mantém fundamental, terça,
    sétima e a extensão mais alta (descarta a quinta primeiro).
    """
    intervals = list(chord.intervals)
    if len(intervals) > max_notes:
        # Prioridade: fundamental (0), terça (3/4), sétima (10/11), extensão.
        keep = [intervals[0]]
        for wanted in (3, 4, 10, 11):
            if wanted in intervals:
                keep.append(wanted)
        for i in intervals:
            if len(keep) >= max_notes:
                break
            if i not in keep:
                keep.append(i)
        intervals = sorted(keep[:max_notes])
    out: list[int] = []
    for i in intervals:
        target = center + (i - 4)
        candidates = [p for p in range(low, high + 1) if (p - chord.root_pc) % 12 == i % 12]
        if candidates:
            out.append(min(candidates, key=lambda p: abs(p - target)))
    return sorted(set(out))


def bass_pitch(chord: Chord, low: int = 36, high: int = 58) -> int:
    """Nota do baixo do acorde na região grave do teclado de 61 teclas."""
    candidates = [p for p in range(low, high + 1) if p % 12 == chord.bass_pc]
    return candidates[0] if candidates else 36 + chord.bass_pc


# ---------------------------------------------------------------------------
# Quantização e limpeza de notas transcritas
# ---------------------------------------------------------------------------

@dataclass
class Note:
    start: float   # segundos (transcrição) — convertido para ticks depois
    end: float
    pitch: int
    amp: float = 0.6

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class MidiNote:
    start_tick: int
    duration_tick: int
    pitch: int
    velocity: int


def quantize_tick(time_s: float, offset_s: float, beat_s: float,
                  ticks_per_beat: int = 480, subdivision: int = 2) -> int:
    """Arredonda um instante para a grade (subdivision=2 -> colcheias)."""
    grid_s = beat_s / subdivision
    steps = round((time_s - offset_s) / grid_s)
    return max(0, steps * (ticks_per_beat // subdivision))


def quantize_duration(start_s: float, end_s: float, beat_s: float,
                      ticks_per_beat: int = 480, subdivision: int = 2,
                      max_steps: int = 8) -> int:
    grid_s = beat_s / subdivision
    steps = max(1, round((end_s - start_s) / grid_s))
    return min(steps, max_steps) * (ticks_per_beat // subdivision)


def velocity_from_amp(amp: float, lo: int = 42, hi: int = 108) -> int:
    return int(max(lo, min(hi, lo + (amp - 0.35) * 135)))


def merge_notes(notes: list[MidiNote], max_duration_tick: int) -> list[MidiNote]:
    """Funde notas repetidas da mesma altura coladas uma na outra."""
    out: list[MidiNote] = []
    last_index_by_pitch: dict[int, int] = {}
    for n in sorted(notes, key=lambda x: (x.start_tick, x.pitch)):
        index = last_index_by_pitch.get(n.pitch)
        if index is not None:
            prev = out[index]
            if n.start_tick <= prev.start_tick + prev.duration_tick + 60:
                end = max(prev.start_tick + prev.duration_tick,
                          n.start_tick + n.duration_tick)
                out[index] = MidiNote(
                    prev.start_tick,
                    min(end - prev.start_tick, max_duration_tick),
                    prev.pitch, max(prev.velocity, n.velocity))
                continue
        last_index_by_pitch[n.pitch] = len(out)
        out.append(n)
    return sorted(out, key=lambda x: (x.start_tick, x.pitch))


def limit_polyphony(notes: list[MidiNote], max_simultaneous_onset: int) -> list[MidiNote]:
    """Limita quantas notas começam juntas (mantém as mais fortes, sem duplicar altura)."""
    by_onset: dict[int, list[MidiNote]] = {}
    for n in notes:
        by_onset.setdefault(n.start_tick, []).append(n)
    out: list[MidiNote] = []
    for onset, group in by_onset.items():
        best: dict[int, MidiNote] = {}
        for n in group:
            if n.pitch not in best or n.velocity > best[n.pitch].velocity:
                best[n.pitch] = n
        out.extend(sorted(best.values(), key=lambda x: -x.velocity)[:max_simultaneous_onset])
    return sorted(out, key=lambda x: (x.start_tick, x.pitch))


def fold_into_range(pitch: int, low: int = 36, high: int = 96) -> int:
    """Dobra a nota por oitavas para caber na extensão (61 teclas: 36–96)."""
    while pitch > high:
        pitch -= 12
    while pitch < low:
        pitch += 12
    return pitch
