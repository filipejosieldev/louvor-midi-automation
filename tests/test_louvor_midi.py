"""Testes com dados sintéticos (sem nenhum áudio de terceiros).

Rodam com unittest (python -m unittest discover -s tests) ou pytest.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mido

from louvor_midi.analysis import (
    Analysis, estimate_key_from_notes, parse_time, refine_bpm,
)
from louvor_midi.arrangement import ArrangementOptions, build_tracks, extract_solo
from louvor_midi.config import parse_config
from louvor_midi.midi_export import write_midi
from louvor_midi.music import (
    ChordSegment, MidiNote, Note, bar_label, limit_polyphony, merge_notes,
    parse_bar_chords, parse_chord, parse_key, quantize_tick, voicing,
)


def synthetic_analysis(n_bars=4, bpm=60.0):
    """4 compassos em C maior: C, Am, F, G (1s por tempo, 4s por compasso)."""
    chords = [parse_bar_chords(c) for c in ("C", "Am", "F", "G")][:n_bars]
    return Analysis(
        bpm=bpm, key=parse_key("C maior"), offset_s=0.0, beats_per_bar=4,
        n_bars=n_bars, bar_chords=chords, bar_intensity=[0.9] * n_bars,
    )


def synthetic_notes():
    notes = []
    # Piano: acorde no início de cada compasso + baixo.
    for bar, pitches in enumerate(([60, 64, 67], [57, 60, 64], [53, 57, 60], [55, 59, 62])):
        start = bar * 4.0
        for pitch in pitches:
            notes.append(Note(start, start + 1.8, pitch, 0.8))
        notes.append(Note(start, start + 1.8, pitches[0] - 24, 0.85))
    # Solo agudo no compasso 4 (12s–16s), com uma nota de acompanhamento grave.
    notes.append(Note(12.0, 13.0, 79, 0.9))
    notes.append(Note(12.0, 13.0, 72, 0.9))   # deve perder para a mais aguda
    notes.append(Note(13.0, 14.0, 76, 0.9))
    notes.append(Note(14.0, 15.5, 74, 0.9))
    notes.append(Note(14.0, 15.5, 50, 0.9))   # grave demais para o solo
    return notes


class TestMusic(unittest.TestCase):
    def test_parse_chord(self):
        self.assertEqual(parse_chord("Eb").label, "Eb")
        self.assertEqual(parse_chord("Cm").label, "Cm")
        self.assertEqual(parse_chord("Ab/Eb").label, "Ab/Eb")
        self.assertEqual(parse_chord("Ab/Eb").bass_pc, 3)
        self.assertEqual(parse_chord("F#m7").pcs, {6, 9, 1, 4})
        self.assertEqual(parse_chord("Bb7").label, "Bb7")
        self.assertEqual(parse_chord("C7M").label, "Cmaj7")
        with self.assertRaises(ValueError):
            parse_chord("H")
        with self.assertRaises(ValueError):
            parse_chord("Cxyz")

    def test_parse_bar_chords(self):
        segments = parse_bar_chords("Ab -> Bb")
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0].duration_beats, 2.0)
        self.assertEqual(segments[1].start_beat, 2.0)
        self.assertEqual(bar_label(segments), "Ab -> Bb")
        self.assertEqual(len(parse_bar_chords("Eb")), 1)

    def test_parse_key(self):
        self.assertEqual(parse_key("Eb maior").label, "Eb maior")
        self.assertEqual(parse_key("C# menor").mode, "menor")
        self.assertEqual(parse_key("Am").label, "A menor")
        self.assertEqual(parse_key("Eb").scale_pcs, {3, 5, 7, 8, 10, 0, 2})

    def test_voicing_inside_range(self):
        for label in ("Eb", "Cm7", "Bb7", "F#m7", "Gsus4"):
            pitches = voicing(parse_chord(label), center=62)
            self.assertTrue(all(36 <= p <= 84 for p in pitches), label)
            self.assertLessEqual(len(pitches), 4)

    def test_quantize(self):
        # 60 BPM -> tempo de 1s; colcheia = 0.5s = 240 ticks.
        self.assertEqual(quantize_tick(0.0, 0.0, 1.0), 0)
        self.assertEqual(quantize_tick(0.49, 0.0, 1.0), 240)
        self.assertEqual(quantize_tick(1.02, 0.0, 1.0), 480)
        self.assertEqual(quantize_tick(2.0, 0.5, 1.0), 720)

    def test_merge_and_limit(self):
        notes = [MidiNote(0, 240, 60, 80), MidiNote(240, 240, 60, 90),
                 MidiNote(0, 240, 64, 70), MidiNote(0, 240, 67, 60),
                 MidiNote(0, 240, 72, 50)]
        merged = merge_notes(notes, max_duration_tick=1920)
        self.assertEqual(len([n for n in merged if n.pitch == 60]), 1)
        limited = limit_polyphony(notes, max_simultaneous_onset=2)
        onset_zero = [n for n in limited if n.start_tick == 0]
        self.assertEqual(len(onset_zero), 2)
        self.assertEqual({n.pitch for n in onset_zero}, {60, 64})


class TestConfig(unittest.TestCase):
    def test_parse_config(self):
        config = parse_config({
            "bpm": 77, "tom": "Eb maior",
            "acordes": {"1": "Eb", "4": "Ab -> Bb"},
            "secoes": [{"compasso": 40, "nome": "Refrão"}],
            "solo": {"inicio": "2:52", "fim": "3:17"},
        })
        self.assertEqual(config.bpm, 77)
        self.assertEqual(config.key.label, "Eb maior")
        self.assertIn(0, config.chord_overrides)
        self.assertEqual(bar_label(config.chord_overrides[3]), "Ab -> Bb")
        self.assertEqual(config.sections, [(39, "Refrão")])
        self.assertEqual(config.solo_start_s, 172.0)
        self.assertEqual(config.solo_end_s, 197.0)

    def test_parse_time(self):
        self.assertEqual(parse_time("2:52"), 172.0)
        self.assertEqual(parse_time(90), 90.0)
        self.assertEqual(parse_time("1:02.5"), 62.5)


class TestAnalysis(unittest.TestCase):
    def test_key_from_notes_eb_major(self):
        # Notas só da escala de Eb maior, com Eb e Bb fortes no baixo.
        notes = []
        scale = [51, 53, 55, 56, 58, 60, 62]  # Eb F G Ab Bb C D
        for i in range(40):
            start = i * 0.5
            notes.append(Note(start, start + 0.45, scale[i % len(scale)], 0.8))
            if i % 4 == 0:
                notes.append(Note(start, start + 0.9, 39, 0.9))   # Eb grave
            if i % 4 == 2:
                notes.append(Note(start, start + 0.9, 46, 0.85))  # Bb grave
        key, _candidates = estimate_key_from_notes(notes)
        self.assertEqual(key.label, "Eb maior")

    def test_refine_bpm_finds_grid(self):
        # Ataques exatamente na grade de colcheias de 77 BPM.
        beat = 60.0 / 77
        notes = [Note(0.21 + i * beat / 2, 0.21 + i * beat / 2 + 0.2,
                      60 if i % 2 else 48, 0.8) for i in range(200)]
        self.assertEqual(refine_bpm(notes, 78.0), 77.0)


class TestArrangement(unittest.TestCase):
    def test_build_tracks(self):
        analysis = synthetic_analysis()
        options = ArrangementOptions(solo_start_s=12.0, solo_end_s=16.0)
        tracks = build_tracks(synthetic_notes(), analysis, options)
        names = [t.name for t in tracks]
        for expected in ("Piano - mão direita", "Piano - mão esquerda",
                         "Piano elétrico", "Strings", "Pad", "Solo",
                         "Baixo (referência)", "Bateria (referência)"):
            self.assertIn(expected, names)
        for track in tracks:
            self.assertGreater(len(track.notes), 0, track.name)
            if track.channel != 9:
                self.assertTrue(
                    all(36 <= n.pitch <= 96 for n in track.notes), track.name)

    def test_solo_is_monophonic_and_high(self):
        analysis = synthetic_analysis()
        options = ArrangementOptions(solo_start_s=12.0, solo_end_s=16.0)
        solo = extract_solo(synthetic_notes(), analysis, options)
        self.assertEqual([n.pitch for n in solo], [79, 76, 74])
        for prev, nxt in zip(solo, solo[1:]):
            self.assertLessEqual(prev.start_tick + prev.duration_tick, nxt.start_tick)

    def test_no_solo_without_range(self):
        analysis = synthetic_analysis()
        tracks = build_tracks(synthetic_notes(), analysis, ArrangementOptions())
        self.assertNotIn("Solo", [t.name for t in tracks])


class TestMidiExport(unittest.TestCase):
    def test_write_and_read_back(self):
        analysis = synthetic_analysis()
        options = ArrangementOptions(solo_start_s=12.0, solo_end_s=16.0)
        tracks = build_tracks(synthetic_notes(), analysis, options)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "teste.mid"
            write_midi(tracks, analysis, [(0, "Início")], out)
            mid = mido.MidiFile(str(out))
            self.assertEqual(mid.type, 1)
            self.assertEqual(len(mid.tracks), len(tracks) + 1)  # + condutor
            names = []
            note_ons = 0
            for track in mid.tracks:
                for msg in track:
                    if msg.type == "track_name":
                        names.append(msg.name)
                    if msg.type == "note_on" and msg.velocity > 0:
                        note_ons += 1
            self.assertIn("Piano - mão direita", names)
            self.assertIn("Solo", names)
            self.assertEqual(note_ons, sum(len(t.notes) for t in tracks))
            self.assertAlmostEqual(mid.length, 16.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
