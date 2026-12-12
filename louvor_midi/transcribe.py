"""Transcrição áudio -> notas com o Basic Pitch (modelo ONNX, roda local)."""
from __future__ import annotations

import json
from pathlib import Path

from .music import Note


def transcribe(wav_path: str | Path,
               onset_threshold: float = 0.55,
               frame_threshold: float = 0.35,
               minimum_note_length_ms: float = 90.0,
               minimum_frequency: float = 32.7,
               maximum_frequency: float = 2093.0) -> list[Note]:
    """Roda o Basic Pitch e devolve as notas ordenadas por início.

    Os limiares padrão são os usados no trabalho original: um pouco mais
    exigentes que o padrão da biblioteca, para reduzir nota falsa em mix cheia.
    """
    from ._stubs import install_missing_stubs

    install_missing_stubs()
    try:
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import predict
    except ImportError as exc:  # pragma: no cover - depende do ambiente
        raise RuntimeError(
            "basic-pitch não está instalado (ou falta alguma dependência dele). "
            "Siga a instalação do README: pip install --no-deps basic-pitch==0.4.0 "
            "e depois pip install -r requirements.txt. "
            f"Detalhe: {exc}"
        ) from exc

    _model_output, _midi_data, note_events = predict(
        str(wav_path),
        ICASSP_2022_MODEL_PATH,
        onset_threshold=onset_threshold,
        frame_threshold=frame_threshold,
        minimum_note_length=minimum_note_length_ms,
        minimum_frequency=minimum_frequency,
        maximum_frequency=maximum_frequency,
        multiple_pitch_bends=False,
        melodia_trick=True,
    )
    notes = [
        Note(start=float(start), end=float(end), pitch=int(pitch), amp=float(amp))
        for start, end, pitch, amp, *_rest in note_events
    ]
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes


def save_notes_json(notes: list[Note], path: str | Path) -> None:
    data = [{"start": n.start, "end": n.end, "pitch": n.pitch, "amp": n.amp}
            for n in notes]
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")


def load_notes_json(path: str | Path) -> list[Note]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    notes = [Note(start=float(d["start"]), end=float(d["end"]),
                  pitch=int(d["pitch"]), amp=float(d.get("amp", 0.6)))
             for d in data]
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes
