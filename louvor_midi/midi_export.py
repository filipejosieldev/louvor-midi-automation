"""Exportação MIDI Type 1 (multitrilha), pronta para o Synthesia."""
from __future__ import annotations

from pathlib import Path

import mido
from mido import Message, MetaMessage, MidiFile, MidiTrack

from .analysis import Analysis
from .arrangement import TICKS_PER_BEAT, Track
from .music import bar_label


def write_midi(tracks: list[Track], analysis: Analysis,
               sections: list[tuple[int, str]], out_path: str | Path) -> Path:
    """Escreve o MIDI com trilha condutora (andamento, marcadores e acordes).

    `sections` é uma lista de (compasso começando em 0, nome da seção).
    """
    beats = analysis.beats_per_bar
    mid = MidiFile(type=1, ticks_per_beat=TICKS_PER_BEAT)

    conductor = MidiTrack()
    mid.tracks.append(conductor)
    conductor.append(MetaMessage("track_name",
                                 name="Condutor - marcadores e acordes", time=0))
    conductor.append(MetaMessage("set_tempo",
                                 tempo=mido.bpm2tempo(analysis.bpm), time=0))
    conductor.append(MetaMessage("time_signature", numerator=beats,
                                 denominator=4, time=0))
    try:
        conductor.append(MetaMessage("key_signature",
                                     key=analysis.key.mido_key, time=0))
    except (ValueError, KeyError):
        pass  # tonalidade exótica: o arquivo continua válido sem a assinatura
    section_by_bar = dict(sections)
    markers: list[tuple[int, str]] = []
    for bar in range(analysis.n_bars):
        tick = bar * beats * TICKS_PER_BEAT
        if bar in section_by_bar:
            markers.append((tick, section_by_bar[bar]))
        markers.append((tick, f"Compasso {bar + 1}: {bar_label(analysis.bar_chords[bar])}"))
    markers.append((analysis.n_bars * beats * TICKS_PER_BEAT, "Fim"))
    last = 0
    for tick, text in sorted(markers, key=lambda x: x[0]):
        conductor.append(MetaMessage("marker", text=text, time=tick - last))
        last = tick
    conductor.append(MetaMessage("end_of_track", time=0))

    for track in tracks:
        midi_track = MidiTrack()
        mid.tracks.append(midi_track)
        midi_track.append(MetaMessage("track_name", name=track.name, time=0))
        if track.channel != 9:
            midi_track.append(Message("program_change", channel=track.channel,
                                      program=track.program, time=0))
        midi_track.append(Message("control_change", channel=track.channel,
                                  control=7, value=track.volume, time=0))
        midi_track.append(Message("control_change", channel=track.channel,
                                  control=10, value=track.pan, time=0))

        events: list[tuple[int, str, int, int]] = []
        if track.pedal_per_bar:
            for bar in range(analysis.n_bars):
                events.append((bar * beats * TICKS_PER_BEAT, "cc", 64, 105))
                events.append((((bar + 1) * beats * TICKS_PER_BEAT) - 20, "cc", 64, 0))
        if track.vibrato_long_notes:
            for n in track.notes:
                if n.duration_tick >= TICKS_PER_BEAT:
                    events.append((n.start_tick, "cc", 1, 0))
                    events.append((n.start_tick + n.duration_tick // 2, "cc", 1, 42))
                    events.append((n.start_tick + n.duration_tick - 10, "cc", 1, 0))
        for n in track.notes:
            events.append((n.start_tick, "on", n.pitch, n.velocity))
            events.append((n.start_tick + n.duration_tick, "off", n.pitch, 0))
        order = {"off": 0, "cc": 1, "on": 2}
        events.sort(key=lambda x: (x[0], order[x[1]], x[2]))
        last = 0
        for tick, kind, a, b in events:
            delta = tick - last
            last = tick
            if kind == "on":
                midi_track.append(Message("note_on", channel=track.channel,
                                          note=a, velocity=b, time=delta))
            elif kind == "off":
                midi_track.append(Message("note_off", channel=track.channel,
                                          note=a, velocity=0, time=delta))
            else:
                midi_track.append(Message("control_change", channel=track.channel,
                                          control=a, value=b, time=delta))
        midi_track.append(MetaMessage("end_of_track", time=0))

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(out))
    return out
