"""Arquivo de configuração/correção manual (JSON ou YAML).

Exemplo mínimo:
{
  "bpm": 77,
  "tom": "Eb maior",
  "acordes": {"1": "Eb", "2": "Cm", "4": "Ab -> Bb"},
  "secoes": [{"compasso": 1, "nome": "Introdução"},
             {"compasso": 40, "nome": "Refrão"}],
  "solo": {"inicio": "2:52", "fim": "3:17"}
}
Compassos no config começam em 1 (como o músico conta).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .analysis import parse_time
from .music import ChordSegment, Key, parse_bar_chords, parse_key


@dataclass
class Config:
    bpm: float | None = None
    key: Key | None = None
    offset_s: float | None = None
    beats_per_bar: int | None = None
    # compasso (começando em 0) -> segmentos de acorde
    chord_overrides: dict[int, list[ChordSegment]] = field(default_factory=dict)
    # (compasso começando em 0, nome)
    sections: list[tuple[int, str]] = field(default_factory=list)
    solo_start_s: float | None = None
    solo_end_s: float | None = None
    include_drums: bool | None = None


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"arquivo de configuração não encontrado: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "PyYAML não instalado; use config .json ou rode pip install -r requirements.txt"
            ) from exc
        data = yaml.safe_load(text) or {}
    else:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("o arquivo de configuração deve ser um objeto JSON/YAML")
    return parse_config(data)


def parse_config(data: dict) -> Config:
    config = Config()
    beats_per_bar = int(data.get("tempos_por_compasso", 4))
    if "bpm" in data:
        config.bpm = float(data["bpm"])
    if "tom" in data:
        config.key = parse_key(str(data["tom"]))
    if "offset_segundos" in data:
        config.offset_s = float(data["offset_segundos"])
    if "tempos_por_compasso" in data:
        config.beats_per_bar = beats_per_bar

    acordes = data.get("acordes") or {}
    if isinstance(acordes, list):
        # Lista na ordem dos compassos; null/"" mantém o detectado.
        items = [(i + 1, value) for i, value in enumerate(acordes) if value]
    elif isinstance(acordes, dict):
        items = [(int(bar), value) for bar, value in acordes.items()]
    else:
        raise ValueError("'acordes' deve ser objeto {compasso: acorde} ou lista")
    for bar_number, value in items:
        if bar_number < 1:
            raise ValueError(f"compasso inválido no config: {bar_number} (começa em 1)")
        config.chord_overrides[bar_number - 1] = parse_bar_chords(str(value), beats_per_bar)

    for section in data.get("secoes") or []:
        if isinstance(section, dict):
            bar_number = int(section["compasso"])
            name = str(section["nome"])
        else:
            raise ValueError("cada item de 'secoes' deve ser {compasso, nome}")
        if bar_number < 1:
            raise ValueError(f"compasso inválido em 'secoes': {bar_number}")
        config.sections.append((bar_number - 1, name))
    config.sections.sort()

    solo = data.get("solo") or {}
    if solo:
        if "inicio" in solo:
            config.solo_start_s = parse_time(solo["inicio"])
        if "fim" in solo:
            config.solo_end_s = parse_time(solo["fim"])

    if "bateria" in data:
        config.include_drums = bool(data["bateria"])
    return config
