"""Mapa em Markdown: estrutura, acordes, trilhas, Synthesia e limitações."""
from __future__ import annotations

from .analysis import Analysis, format_time
from .arrangement import Track, max_simultaneous
from .music import bar_label, note_name


def default_sections(analysis: Analysis,
                     solo_start_s: float | None = None) -> list[tuple[int, str]]:
    """Seções genéricas por dinâmica quando o usuário não informa as suas.

    São rótulos de navegação, não uma leitura definitiva da forma da música;
    o config permite nomear as seções de verdade.
    """
    sections: list[tuple[int, str]] = [(0, "Início")]
    previous = analysis.bar_intensity[0] if analysis.bar_intensity else 0.7
    for bar in range(1, analysis.n_bars):
        intensity = analysis.bar_intensity[bar]
        if intensity - previous >= 0.18:
            sections.append((bar, "Parte mais forte"))
        elif previous - intensity >= 0.22:
            sections.append((bar, "Parte mais suave"))
        previous = intensity
    if solo_start_s is not None:
        solo_bar = int((solo_start_s - analysis.offset_s) // analysis.bar_s)
        if 0 <= solo_bar < analysis.n_bars:
            sections = [(b, n) for b, n in sections if b != solo_bar]
            sections.append((solo_bar, "Solo"))
    # Evita seções coladas demais (menos de 4 compassos entre elas).
    cleaned: list[tuple[int, str]] = []
    for bar, name in sorted(sections):
        if cleaned and bar - cleaned[-1][0] < 4 and name != "Solo":
            continue
        cleaned.append((bar, name))
    return cleaned


def build_report(title: str, analysis: Analysis, tracks: list[Track],
                 sections: list[tuple[int, str]],
                 solo_range: tuple[float, float] | None = None) -> str:
    lines: list[str] = []
    lines.append(f"# Mapa de acordes e trilhas — {title}")
    lines.append("")
    lines.append(f"- Andamento: **{analysis.bpm:g} BPM**, compasso "
                 f"**{analysis.beats_per_bar}/4**")
    lines.append(f"- Tonalidade detectada/informada: **{analysis.key.label}**")
    lines.append(f"- Compassos: **{analysis.n_bars}** "
                 f"(início do compasso 1 em {format_time(analysis.offset_s)} do áudio)")
    if solo_range:
        lines.append(f"- Solo: **{format_time(solo_range[0])}–{format_time(solo_range[1])}** "
                     "em trilha própria")
    if analysis.tempo_candidates:
        cands = ", ".join(f"{bpm:g} BPM" for _score, bpm in analysis.tempo_candidates[:3])
        lines.append(f"- Candidatos de andamento: {cands}")
    if analysis.key_candidates:
        cands = ", ".join(label for _score, label in analysis.key_candidates[:3])
        lines.append(f"- Candidatas de tonalidade: {cands}")
    lines.append("")

    lines.append("## Estrutura e acordes")
    lines.append("")
    section_by_bar = dict(sections)
    current_section = ""
    for bar in range(analysis.n_bars):
        if bar in section_by_bar:
            current_section = section_by_bar[bar]
            lines.append(f"### {current_section} — compasso {bar + 1} "
                         f"({format_time(analysis.bar_start_s(bar))})")
            lines.append("")
        lines.append(f"- Compasso {bar + 1} "
                     f"({format_time(analysis.bar_start_s(bar))}): "
                     f"**{bar_label(analysis.bar_chords[bar])}**")
    lines.append("")

    lines.append("## Trilhas geradas")
    lines.append("")
    lines.append("| Trilha | Canal | Programa GM | Notas | Extensão |")
    lines.append("|---|---:|---:|---:|---|")
    for track in tracks:
        if track.notes:
            pitches = [n.pitch for n in track.notes]
            extent = f"{note_name(min(pitches))}–{note_name(max(pitches))}"
        else:
            extent = "—"
        lines.append(f"| {track.name} | {track.channel + 1} | {track.program} "
                     f"| {len(track.notes)} | {extent} |")
    lines.append("")
    lines.append(f"Polifonia simultânea máxima (sem bateria): "
                 f"**{max_simultaneous(tracks)} notas**.")
    lines.append("")

    lines.append("## Como estudar no Synthesia")
    lines.append("")
    lines.append("1. Abra primeiro o arquivo `*_so_teclado_e_solo.mid` "
                 "(piano das duas mãos + solo, sem camadas de fundo).")
    lines.append("2. Em **Hands, Colors, and Instruments**, atribua "
                 "**Right Hand** à trilha “Piano - mão direita” e "
                 "**Left Hand** à “Piano - mão esquerda”.")
    lines.append("3. No arquivo completo, oculte (Hidden) ou mute (Muted) "
                 "piano elétrico, strings, pad, baixo e bateria e ligue "
                 "uma camada por vez para ouvir o que cada uma faz.")
    lines.append("4. Se um compasso soar diferente da música, anote o número "
                 "dele: corrija o acorde/seção no arquivo de configuração "
                 "e rode a automação de novo.")
    lines.append("")

    lines.append("## Limitações (leia antes de confiar)")
    lines.append("")
    lines.append("- O piano vem de transcrição automática limpa, com "
                 "preenchimento de voicing onde a mix deixava a parte esparsa.")
    lines.append("- Piano elétrico, strings, pad, baixo e bateria são "
                 "**reconstrução de arranjo** a partir do mapa de acordes e "
                 "da dinâmica — não são extração nota por nota da gravação.")
    lines.append("- O solo é uma extração heurística monofônica do trecho "
                 "informado; bends/vibrato e notas de passagem podem estar "
                 "aproximados ou faltando.")
    lines.append("- Melodia da voz não é gerada: separá-la com confiança de "
                 "uma mix completa não é confiável nesta automação.")
    lines.append("- Andamento, tonalidade, início do compasso 1 e acordes "
                 "são estimativas; confira com o ouvido e corrija pelo "
                 "arquivo de configuração quando necessário.")
    lines.append("")
    return "\n".join(lines)
