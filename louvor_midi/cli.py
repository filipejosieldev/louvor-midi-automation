"""Interface de linha de comando (em português)."""
from __future__ import annotations

import argparse
import sys

from .analysis import parse_time
from .config import load_config
from .music import parse_key
from .pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="louvor-midi",
        description=(
            "Transforma um áudio (MP3/WAV/...) em MIDI multitrilha focado em "
            "teclado: piano mão direita/esquerda, piano elétrico, strings, "
            "pad, solo (opcional), baixo e bateria de referência, mais um "
            "mapa de acordes em Markdown. Pensado para estudar no Synthesia "
            "com um teclado de 61 teclas."
        ),
        epilog=(
            "Exemplos:\n"
            "  python -m louvor_midi musica.mp3 --saida resultados/\n"
            "  python -m louvor_midi musica.mp3 --bpm 77 --tom \"Eb maior\" "
            "--solo-inicio 2:52 --solo-fim 3:17\n"
            "  python -m louvor_midi musica.mp3 --config correcoes.json\n\n"
            "Use apenas áudios que você tem direito de usar. As camadas de "
            "arranjo são reconstrução a partir dos acordes, não extração "
            "nota por nota da gravação."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("audio", help="arquivo de áudio (MP3, WAV, M4A, FLAC...)")
    parser.add_argument("--saida", default="resultados",
                        help="pasta de saída (padrão: resultados/)")
    parser.add_argument("--bpm", type=float, default=None,
                        help="andamento em BPM (se omitido, é estimado)")
    parser.add_argument("--tom", default=None,
                        help='tonalidade, ex.: "Eb maior", "C# menor", "Am" '
                             "(se omitida, é estimada)")
    parser.add_argument("--solo-inicio", default=None, metavar="TEMPO",
                        help="início do solo em segundos ou m:ss (ex.: 2:52)")
    parser.add_argument("--solo-fim", default=None, metavar="TEMPO",
                        help="fim do solo em segundos ou m:ss (ex.: 3:17)")
    parser.add_argument("--config", default=None, metavar="ARQUIVO",
                        help="JSON/YAML com correções manuais de BPM, tom, "
                             "acordes por compasso, seções e solo")
    parser.add_argument("--sem-preview", action="store_true",
                        help="não gerar a prévia em áudio")
    parser.add_argument("--sem-bateria", action="store_true",
                        help="não gerar a trilha de bateria de referência")
    parser.add_argument("--notas-json", default=None, metavar="ARQUIVO",
                        help="reuse notas já transcritas (cache gerado numa "
                             "execução anterior) em vez de transcrever de novo")
    parser.add_argument("--nome", default=None,
                        help="nome base dos arquivos gerados "
                             "(padrão: nome do arquivo de áudio)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config) if args.config else None
        key = parse_key(args.tom) if args.tom else None
        solo_start = parse_time(args.solo_inicio) if args.solo_inicio else None
        solo_end = parse_time(args.solo_fim) if args.solo_fim else None
        result = run_pipeline(
            audio_path=args.audio,
            output_dir=args.saida,
            config=config,
            bpm=args.bpm,
            key=key,
            solo_start_s=solo_start,
            solo_end_s=solo_end,
            include_drums=not args.sem_bateria,
            make_preview=not args.sem_preview,
            notes_json=args.notas_json,
            base_name=args.nome,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print("\nPronto! Arquivos gerados:")
    for path in result.files.values():
        print(f"  - {path}")
    print("\nAbra o *_so_teclado_e_solo.mid no Synthesia para estudar, "
          "e confira o mapa *_mapa_e_notas.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
