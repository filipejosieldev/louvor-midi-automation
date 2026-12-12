"""Montagem das trilhas: piano (MD/ME), camadas de arranjo, solo e referência.

Importante (e dito também no README/mapa gerado):
- O piano vem da transcrição automática limpa, com preenchimento de voicing
  onde a mix deixa a parte esparsa demais.
- Piano elétrico, strings, pad, baixo e bateria são RECONSTRUÇÃO de arranjo
  a partir do mapa de acordes e da dinâmica por compasso — não são extração
  nota por nota da gravação.
- O solo é uma extração heurística monofônica do trecho informado; bends e
  vibrato de guitarra não são recuperados com confiança.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .analysis import Analysis
from .music import (
    MidiNote, Note, bass_pitch, fold_into_range, limit_polyphony, merge_notes,
    quantize_duration, quantize_tick, velocity_from_amp, voicing,
)

TICKS_PER_BEAT = 480
EIGHTH = TICKS_PER_BEAT // 2
KEYBOARD_LOW, KEYBOARD_HIGH = 36, 96  # 61 teclas (C2–C7 na numeração MIDI)


@dataclass
class Track:
    name: str
    channel: int          # 0–15 (9 = bateria GM)
    program: int          # programa General MIDI (ignorado no canal 9)
    notes: list[MidiNote] = field(default_factory=list)
    volume: int = 96
    pan: int = 64
    pedal_per_bar: bool = False   # sustain (CC64) renovado a cada compasso
    vibrato_long_notes: bool = False


@dataclass
class ArrangementOptions:
    split_pitch: int = 60            # a partir daqui, mão direita
    min_amp: float = 0.40            # limiar de limpeza da transcrição
    min_note_s: float = 0.09
    solo_start_s: float | None = None
    solo_end_s: float | None = None
    include_drums: bool = True
    strings_min_intensity: float = 0.62   # strings entram quando a dinâmica sobe
    drums_min_intensity: float = 0.55
    fill_sparse_piano: bool = True


def _clean_notes(notes: list[Note], analysis: Analysis,
                 options: ArrangementOptions) -> list[Note]:
    scale = analysis.key.scale_pcs
    end_limit = analysis.offset_s + analysis.n_bars * analysis.bar_s
    clean = [
        n for n in notes
        if analysis.offset_s - 0.05 <= n.start < end_limit
        and n.pitch % 12 in scale
        and n.amp >= options.min_amp
        and n.duration >= options.min_note_s
        and KEYBOARD_LOW <= n.pitch <= 84
    ]
    # Remove harmônico de oitava: nota aguda fraca com a mesma nota uma
    # oitava abaixo soando junto costuma ser harmônico, não nota tocada.
    by_onset: dict[int, dict[int, Note]] = {}
    for n in clean:
        tick = quantize_tick(n.start, analysis.offset_s, analysis.beat_s)
        by_onset.setdefault(tick, {})[n.pitch] = n
    filtered: list[Note] = []
    for group in by_onset.values():
        for n in group.values():
            lower = group.get(n.pitch - 12)
            if n.pitch >= 72 and lower is not None and lower.amp >= 0.75 * n.amp:
                continue
            filtered.append(n)
    return filtered


def extract_solo(notes: list[Note], analysis: Analysis,
                 options: ArrangementOptions) -> list[MidiNote]:
    """Extrai a linha monofônica aguda do trecho de solo informado."""
    if options.solo_start_s is None or options.solo_end_s is None:
        return []
    scale = analysis.key.scale_pcs
    candidates: list[MidiNote] = []
    for n in notes:
        if not (options.solo_start_s - 0.1 <= n.start < options.solo_end_s):
            continue
        pitch = n.pitch
        if pitch % 12 not in scale or n.amp < options.min_amp:
            continue
        if n.duration < options.min_note_s:
            continue
        # Harmônicos de oitava muito agudos são dobrados para baixo.
        while pitch > 79:
            pitch -= 12
        if pitch < 62:  # solo fica na região aguda; o resto é acompanhamento
            continue
        start_tick = quantize_tick(n.start, analysis.offset_s, analysis.beat_s)
        duration = quantize_duration(n.start, n.end, analysis.beat_s, max_steps=10)
        candidates.append(MidiNote(start_tick, duration, pitch,
                                   velocity_from_amp(n.amp, lo=62, hi=112)))
    # Monofônico: a nota mais aguda de cada ataque vence.
    by_onset: dict[int, list[MidiNote]] = {}
    for n in candidates:
        by_onset.setdefault(n.start_tick, []).append(n)
    lead = [max(group, key=lambda x: x.pitch) for group in by_onset.values()]
    lead = merge_notes(lead, max_duration_tick=12 * EIGHTH)
    # Corta sobreposições para a linha ser realmente monofônica.
    lead.sort(key=lambda x: x.start_tick)
    trimmed: list[MidiNote] = []
    for n in lead:
        if trimmed and trimmed[-1].start_tick + trimmed[-1].duration_tick > n.start_tick:
            prev = trimmed[-1]
            trimmed[-1] = MidiNote(prev.start_tick,
                                   max(EIGHTH // 2, n.start_tick - prev.start_tick),
                                   prev.pitch, prev.velocity)
        trimmed.append(n)
    return trimmed


def _piano_tracks(clean: list[Note], analysis: Analysis,
                  options: ArrangementOptions,
                  solo: list[MidiNote]) -> tuple[list[MidiNote], list[MidiNote]]:
    solo_keys = {(n.start_tick, n.pitch) for n in solo}
    solo_bars: set[int] = set()
    if options.solo_start_s is not None and options.solo_end_s is not None:
        first = int((options.solo_start_s - analysis.offset_s) // analysis.bar_s)
        last = int((options.solo_end_s - analysis.offset_s) // analysis.bar_s)
        solo_bars = set(range(max(0, first), min(analysis.n_bars, last + 1)))

    right: list[MidiNote] = []
    left: list[MidiNote] = []
    for n in clean:
        start_tick = quantize_tick(n.start, analysis.offset_s, analysis.beat_s)
        bar = start_tick // (analysis.beats_per_bar * TICKS_PER_BEAT)
        if bar >= analysis.n_bars:
            continue
        duration = quantize_duration(n.start, n.end, analysis.beat_s, max_steps=6)
        intensity = analysis.bar_intensity[bar]
        velocity = int(velocity_from_amp(n.amp) * (0.75 + 0.25 * intensity))
        if n.pitch >= options.split_pitch:
            # Durante o solo, a MD não duplica a linha do solo.
            if bar in solo_bars and (n.pitch >= 70 or (start_tick, n.pitch) in solo_keys):
                continue
            right.append(MidiNote(start_tick, duration, n.pitch, velocity))
        elif n.pitch >= 43:
            left.append(MidiNote(start_tick, duration, n.pitch, max(38, velocity - 8)))

    right = limit_polyphony(merge_notes(right, 6 * EIGHTH), 4)
    left = limit_polyphony(merge_notes(left, 6 * EIGHTH), 3)

    if options.fill_sparse_piano:
        beats = analysis.beats_per_bar
        for bar in range(analysis.n_bars):
            intensity = analysis.bar_intensity[bar]
            for segment in analysis.bar_chords[bar]:
                seg_start = int((bar * beats + segment.start_beat) * TICKS_PER_BEAT)
                seg_dur = int(segment.duration_beats * TICKS_PER_BEAT)
                count = sum(1 for n in right
                            if seg_start <= n.start_tick < seg_start + seg_dur)
                if count < 3:
                    for pitch in voicing(segment.chord, center=66):
                        if pitch < options.split_pitch:
                            pitch += 12
                        right.append(MidiNote(seg_start, seg_dur, pitch,
                                              int(60 * intensity) + 8))
                # Âncora grave da mão esquerda em cada acorde.
                anchor = bass_pitch(segment.chord)
                left.append(MidiNote(seg_start, min(2 * TICKS_PER_BEAT, seg_dur),
                                     anchor, int(72 * intensity) + 10))
        right = merge_notes(limit_polyphony(right, 4), 8 * EIGHTH)
        left = merge_notes(limit_polyphony(left, 3), 8 * EIGHTH)
    return right, left


def _arrangement_layers(analysis: Analysis,
                        options: ArrangementOptions) -> dict[str, list[MidiNote]]:
    beats = analysis.beats_per_bar
    ep: list[MidiNote] = []
    strings: list[MidiNote] = []
    pad: list[MidiNote] = []
    bass: list[MidiNote] = []
    prev_string_voicing: list[int] | None = None

    for bar in range(analysis.n_bars):
        intensity = analysis.bar_intensity[bar]
        for segment in analysis.bar_chords[bar]:
            seg_start = int((bar * beats + segment.start_beat) * TICKS_PER_BEAT)
            seg_dur = int(segment.duration_beats * TICKS_PER_BEAT)
            full_bar = segment.duration_beats >= beats

            # Piano elétrico: comping esparso no começo, mais sincopado depois.
            if intensity < 0.62:
                hits = [TICKS_PER_BEAT] if full_bar else []
            elif intensity < 0.88:
                hits = [TICKS_PER_BEAT, 3 * TICKS_PER_BEAT] if full_bar else [TICKS_PER_BEAT]
            else:
                hits = ([TICKS_PER_BEAT, 2 * TICKS_PER_BEAT + EIGHTH, 3 * TICKS_PER_BEAT]
                        if full_bar else [TICKS_PER_BEAT])
            for hit in hits:
                if hit >= seg_dur:
                    continue
                for pitch in voicing(segment.chord, center=62):
                    ep.append(MidiNote(seg_start + hit, EIGHTH, pitch,
                                       int(56 * intensity) + 6))

            # Strings: camada sustentada aguda, entra com a dinâmica,
            # com condução de vozes suave entre acordes vizinhos.
            if intensity >= options.strings_min_intensity:
                current = voicing(segment.chord, center=68)
                if prev_string_voicing:
                    adjusted = []
                    for pitch in current:
                        opts = [o for o in (pitch - 12, pitch, pitch + 12)
                                if 60 <= o <= 84]
                        adjusted.append(min(
                            opts,
                            key=lambda o: min(abs(o - q) for q in prev_string_voicing),
                        ))
                    current = sorted(set(adjusted))
                prev_string_voicing = current
                for pitch in current:
                    strings.append(MidiNote(seg_start, seg_dur, pitch,
                                            int(62 * intensity) + 6))

            # Pad: sustentação em toda a música.
            for pitch in voicing(segment.chord, center=55):
                pad.append(MidiNote(seg_start, seg_dur, pitch,
                                    int(46 * intensity) + 6))

            # Baixo de referência.
            root = bass_pitch(segment.chord)
            if intensity < 0.62 or not full_bar:
                bass.append(MidiNote(seg_start, seg_dur, root,
                                     int(74 * intensity) + 8))
            else:
                bass.append(MidiNote(seg_start, TICKS_PER_BEAT, root,
                                     int(82 * intensity) + 6))
                fifth = fold_into_range(root + 7, low=36, high=58)
                bass.append(MidiNote(seg_start + 2 * TICKS_PER_BEAT,
                                     TICKS_PER_BEAT, fifth, int(72 * intensity) + 6))
                bass.append(MidiNote(seg_start + 3 * TICKS_PER_BEAT, EIGHTH,
                                     fold_into_range(root + 12, low=36, high=58),
                                     int(66 * intensity) + 6))

    return {
        "ep": merge_notes(limit_polyphony(ep, 3), 2 * EIGHTH),
        "strings": merge_notes(strings, 16 * EIGHTH),
        "pad": merge_notes(pad, 16 * EIGHTH),
        "bass": merge_notes(bass, 8 * EIGHTH),
    }


def _drums(analysis: Analysis, options: ArrangementOptions) -> list[MidiNote]:
    """Padrão de bateria de referência (sem viradas reais da gravação)."""
    if not options.include_drums:
        return []
    beats = analysis.beats_per_bar
    drums: list[MidiNote] = []
    # GM: 36 bumbo, 38 caixa, 42 chimbal fechado, 49 prato de ataque.
    previous_active = False
    for bar in range(analysis.n_bars):
        intensity = analysis.bar_intensity[bar]
        if intensity < options.drums_min_intensity:
            previous_active = False
            continue
        bar_start = bar * beats * TICKS_PER_BEAT
        drums.append(MidiNote(bar_start, EIGHTH, 36, int(88 * intensity) + 8))
        if intensity >= 0.88:  # antecipações típicas de refrão
            drums.append(MidiNote(bar_start + 2 * TICKS_PER_BEAT + EIGHTH,
                                  EIGHTH, 36, int(76 * intensity) + 8))
            drums.append(MidiNote(bar_start + 3 * TICKS_PER_BEAT + EIGHTH,
                                  EIGHTH, 36, int(70 * intensity) + 8))
            drums.append(MidiNote(bar_start + 2 * TICKS_PER_BEAT,
                                  EIGHTH, 36, int(66 * intensity) + 8))
        for beat in range(beats):
            if beat % 2 == 1:  # caixa nos tempos 2 e 4 (em 4/4)
                drums.append(MidiNote(bar_start + beat * TICKS_PER_BEAT,
                                      EIGHTH, 38, int(84 * intensity) + 8))
        if intensity >= options.strings_min_intensity:
            for k in range(beats * 2):
                drums.append(MidiNote(bar_start + k * EIGHTH, EIGHTH // 2, 42,
                                      int((52 if k % 2 == 0 else 38) * intensity) + 6))
        if not previous_active:
            drums.append(MidiNote(bar_start, TICKS_PER_BEAT, 49, 72))
        previous_active = True
    return sorted(drums, key=lambda n: (n.start_tick, n.pitch))


def build_tracks(notes: list[Note], analysis: Analysis,
                 options: ArrangementOptions | None = None) -> list[Track]:
    options = options or ArrangementOptions()
    clean = _clean_notes(notes, analysis, options)
    solo = extract_solo(notes, analysis, options)
    right, left = _piano_tracks(clean, analysis, options, solo)
    layers = _arrangement_layers(analysis, options)
    drums = _drums(analysis, options)

    tracks = [
        Track("Piano - mão direita", channel=0, program=0, notes=right,
              volume=100, pan=64, pedal_per_bar=True),
        Track("Piano - mão esquerda", channel=1, program=0, notes=left,
              volume=96, pan=64, pedal_per_bar=True),
        Track("Piano elétrico", channel=2, program=4, notes=layers["ep"],
              volume=76, pan=58),
        Track("Strings", channel=3, program=48, notes=layers["strings"],
              volume=80, pan=70),
        Track("Pad", channel=4, program=88, notes=layers["pad"],
              volume=68, pan=64),
    ]
    if solo:
        tracks.append(Track("Solo", channel=5, program=29, notes=solo,
                            volume=104, pan=64, vibrato_long_notes=True))
    tracks.append(Track("Baixo (referência)", channel=6, program=33,
                        notes=layers["bass"], volume=90, pan=64))
    if drums:
        tracks.append(Track("Bateria (referência)", channel=9, program=0,
                            notes=drums, volume=88, pan=64))
    return tracks


def max_simultaneous(tracks: list[Track], include_drums: bool = False) -> int:
    points: list[tuple[int, int]] = []
    for track in tracks:
        if track.channel == 9 and not include_drums:
            continue
        for n in track.notes:
            points.append((n.start_tick, 1))
            points.append((n.start_tick + n.duration_tick, -1))
    current = maximum = 0
    for _tick, delta in sorted(points, key=lambda x: (x[0], x[1])):
        current += delta
        maximum = max(maximum, current)
    return maximum
