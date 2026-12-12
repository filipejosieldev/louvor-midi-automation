"""Pipeline completo: áudio -> análise -> transcrição -> arranjo -> arquivos."""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .analysis import Analysis, analyze, decode_audio
from .arrangement import ArrangementOptions, Track, build_tracks
from .config import Config
from .midi_export import write_midi
from .music import Key, Note
from .preview import render_preview
from .report import build_report, default_sections
from .transcribe import load_notes_json, save_notes_json, transcribe

STUDY_TRACK_NAMES = {"Piano - mão direita", "Piano - mão esquerda", "Solo"}


@dataclass
class PipelineResult:
    analysis: Analysis
    tracks: list[Track]
    sections: list[tuple[int, str]]
    files: dict[str, Path]


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return slug or "musica"


def run_pipeline(audio_path: str | Path,
                 output_dir: str | Path,
                 config: Config | None = None,
                 bpm: float | None = None,
                 key: Key | None = None,
                 solo_start_s: float | None = None,
                 solo_end_s: float | None = None,
                 include_drums: bool = True,
                 make_preview: bool = True,
                 notes_json: str | Path | None = None,
                 base_name: str | None = None,
                 log=print) -> PipelineResult:
    config = config or Config()
    audio_path = Path(audio_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    base = slugify(base_name or audio_path.stem)

    bpm = bpm if bpm is not None else config.bpm
    key = key if key is not None else config.key
    solo_start_s = solo_start_s if solo_start_s is not None else config.solo_start_s
    solo_end_s = solo_end_s if solo_end_s is not None else config.solo_end_s
    if config.include_drums is not None:
        include_drums = include_drums and config.include_drums
    if (solo_start_s is None) != (solo_end_s is None):
        raise ValueError("informe início E fim do solo (ou nenhum dos dois)")
    if solo_start_s is not None and solo_end_s is not None and solo_end_s <= solo_start_s:
        raise ValueError("o fim do solo precisa ser depois do início")

    with tempfile.TemporaryDirectory(prefix="louvor-midi-") as tmp:
        log(f"[1/5] Lendo o áudio: {audio_path.name}")
        audio = decode_audio(audio_path, work_dir=tmp)
        log(f"      duração {audio.duration_s:.1f}s")

        if notes_json:
            log(f"[2/5] Reusando notas transcritas de {notes_json}")
            notes: list[Note] = load_notes_json(notes_json)
        else:
            log("[2/5] Transcrevendo notas (Basic Pitch, roda local)...")
            notes = transcribe(audio.wav_path)
            cache_path = output_dir / f"{base}_notas_transcritas.json"
            save_notes_json(notes, cache_path)
            log(f"      {len(notes)} notas; cache em {cache_path.name} "
                "(reuse com --notas-json para rodar de novo mais rápido)")

        log("[3/5] Analisando andamento, tonalidade e acordes...")
        analysis = analyze(
            audio, notes, bpm=bpm, key=key, offset_s=config.offset_s,
            beats_per_bar=config.beats_per_bar or 4,
        )
        for bar, segments in config.chord_overrides.items():
            if 0 <= bar < analysis.n_bars:
                analysis.bar_chords[bar] = segments
            else:
                log(f"      aviso: acorde do compasso {bar + 1} ignorado "
                    f"(a música tem {analysis.n_bars} compassos)")
        log(f"      {analysis.bpm:g} BPM, {analysis.key.label}, "
            f"{analysis.n_bars} compassos, compasso 1 em {analysis.offset_s:.2f}s")

        sections = config.sections or default_sections(analysis, solo_start_s)

        log("[4/5] Montando as trilhas do arranjo...")
        options = ArrangementOptions(
            solo_start_s=solo_start_s, solo_end_s=solo_end_s,
            include_drums=include_drums,
        )
        tracks = build_tracks(notes, analysis, options)
        for track in tracks:
            log(f"      {track.name}: {len(track.notes)} notas")

        log("[5/5] Exportando arquivos...")
        files: dict[str, Path] = {}
        files["completo"] = write_midi(
            tracks, analysis, sections, output_dir / f"{base}_completo.mid")
        study_tracks = [t for t in tracks if t.name in STUDY_TRACK_NAMES]
        files["estudo"] = write_midi(
            study_tracks, analysis, sections,
            output_dir / f"{base}_so_teclado_e_solo.mid")
        solo_range = ((solo_start_s, solo_end_s)
                      if solo_start_s is not None and solo_end_s is not None else None)
        report_path = output_dir / f"{base}_mapa_e_notas.md"
        report_path.write_text(
            build_report(audio_path.stem, analysis, tracks, sections, solo_range),
            encoding="utf-8",
        )
        files["mapa"] = report_path
        if make_preview:
            duration_s = analysis.n_bars * analysis.bar_s
            files["previa"] = render_preview(
                tracks, analysis.bpm, duration_s,
                output_dir / f"{base}_preview.mp3")
        for name, path in files.items():
            log(f"      {name}: {path}")

    return PipelineResult(analysis=analysis, tracks=tracks,
                          sections=sections, files=files)
