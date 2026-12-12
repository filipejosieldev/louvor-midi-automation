# louvor-midi — do MP3 para o MIDI de teclado

Transforma um arquivo de áudio (MP3, WAV, M4A...) num **MIDI multitrilha
focado em teclado**, para você abrir no [Synthesia](https://synthesiagame.com/)
e tirar a música camada por camada:

- **Piano – mão direita** e **Piano – mão esquerda** (trilhas separadas,
  para colorir cada mão no Synthesia)
- **Piano elétrico**, **Strings** e **Pad** (camadas do arranjo)
- **Solo** em trilha própria, quando você informa onde ele acontece
- **Baixo** e **Bateria** de referência
- Marcadores de seção e o **acorde de cada compasso**
- Uma versão de estudo só com **piano + solo**, um **mapa de acordes** em
  Markdown e uma **prévia em áudio** para conferir sem abrir o Synthesia

Foi feito pensando num teclado de **61 teclas** (tipo Yamaha PSR-E383):
as notas ficam dentro dessa extensão e a polifonia fica bem abaixo do
limite do instrumento.

## O que ele NÃO faz (importante)

- **Não é extração nota por nota da gravação.** O piano vem de transcrição
  automática limpa (com preenchimento onde a mix deixa a parte esparsa).
  Piano elétrico, strings, pad, baixo e bateria são **reconstrução do
  arranjo** a partir do mapa de acordes e da dinâmica da música.
- **O solo é aproximado**: a automação extrai a linha principal do trecho
  que você informar, mas bends/vibrato de guitarra e notas de passagem
  podem faltar ou estar diferentes.
- **Não gera a melodia da voz**: separar a voz com confiança de uma mix
  completa não é confiável aqui.
- Andamento, tonalidade, início do compasso 1 e acordes são **estimativas**.
  Confira com o ouvido e corrija pelo arquivo de configuração (abaixo)
  quando algo soar diferente.

Use apenas áudios que você tem direito de usar (suas gravações, arquivos
que você comprou, material livre etc.), para estudo pessoal.

## Instalação

Você precisa de **Python 3.10 ou mais novo** e do **ffmpeg** instalado.

- Python: https://www.python.org/downloads/ (no Windows, marque
  “Add Python to PATH” na instalação)
- ffmpeg: https://ffmpeg.org/download.html (no Windows, baixe a versão
  “release full” e coloque a pasta `bin` no PATH; no Mac, `brew install ffmpeg`;
  no Linux, `sudo apt install ffmpeg`)

Depois, dentro da pasta do projeto:

```bash
python -m venv venv
# Windows:  venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate
pip install --no-deps basic-pitch==0.4.0
pip install -r requirements.txt
```

O `--no-deps` no Basic Pitch é de propósito: a instalação normal dele
arrasta TensorFlow e librosa (pesados e, em Python novo, às vezes nem
instalam). Aqui usamos o modelo **ONNX** dele, que já vem dentro do
pacote e roda 100% local no seu computador, sem chave de API e sem
custo por uso. As poucas funções de librosa/mir_eval/resampy que ele
chama nesse caminho são cobertas por substitutos mínimos dentro do
próprio projeto (`louvor_midi/_stubs.py`) — se você já tiver essas
bibliotecas instaladas, as de verdade são usadas.

## Uso

```bash
python -m louvor_midi musica.mp3 --saida resultados/
```

Isso gera na pasta `resultados/`:

| Arquivo | Para quê |
|---|---|
| `musica_completo.mid` | arranjo completo, todas as trilhas |
| `musica_so_teclado_e_solo.mid` | só piano (2 mãos) + solo, para estudar |
| `musica_mapa_e_notas.md` | estrutura, acordes por compasso e limitações |
| `musica_preview.mp3` | prévia em áudio do arranjo gerado |
| `musica_notas_transcritas.json` | cache da transcrição (acelera rodar de novo) |

### Opções mais úteis

```bash
# Se você já sabe o andamento e o tom, informe — fica mais confiável:
python -m louvor_midi musica.mp3 --bpm 77 --tom "Eb maior"

# Para gerar a trilha do solo, informe onde ele começa e termina:
python -m louvor_midi musica.mp3 --solo-inicio 2:52 --solo-fim 3:17

# Sem prévia em áudio / sem bateria de referência:
python -m louvor_midi musica.mp3 --sem-preview --sem-bateria

# Rodar de novo reusando a transcrição já feita (bem mais rápido):
python -m louvor_midi musica.mp3 --notas-json resultados/musica_notas_transcritas.json
```

Veja todas as opções com `python -m louvor_midi --help`.

## Corrigindo manualmente (arquivo de configuração)

Se algum acorde, seção ou o andamento saírem errados, crie um arquivo
`correcoes.json` (tem um exemplo em `exemplos/correcoes.exemplo.json`):

```json
{
  "bpm": 77,
  "tom": "Eb maior",
  "acordes": {
    "1": "Eb",
    "2": "Cm",
    "3": "Gm",
    "4": "Ab -> Bb"
  },
  "secoes": [
    {"compasso": 1, "nome": "Introdução"},
    {"compasso": 40, "nome": "Refrão"},
    {"compasso": 56, "nome": "Solo"}
  ],
  "solo": {"inicio": "2:52", "fim": "3:17"}
}
```

E rode com:

```bash
python -m louvor_midi musica.mp3 --config correcoes.json
```

Detalhes do formato:

- Compassos começam em **1**, do jeito que o músico conta.
- Em `acordes`, você só precisa listar os compassos que quer corrigir;
  os outros continuam detectados automaticamente. Dois acordes no mesmo
  compasso: `"Ab -> Bb"` (metade/metade). Inversões: `"Ab/Eb"`.
  Qualidades aceitas: maior (sem sufixo), `m`, `7`, `maj7`/`7M`, `m7`,
  `dim`, `aug`, `sus4`, `sus2`, `add9`, `6`, `m6`, `9`, `m9`, `5`.
- `tom` aceita `"Eb maior"`, `"C# menor"`, `"Am"` etc.
- Tempos do solo aceitam segundos (`172`) ou `m:ss` (`"2:52"`).
- Também aceita YAML (`.yaml`/`.yml`) com os mesmos campos.
- Campos opcionais: `offset_segundos` (instante em que o compasso 1 começa,
  se a grade ficar deslocada), `tempos_por_compasso` (padrão 4) e
  `bateria` (`true`/`false`).

## Estudando no Synthesia

1. Abra primeiro o `*_so_teclado_e_solo.mid`.
2. Em **Hands, Colors, and Instruments**, atribua **Right Hand** à trilha
   “Piano - mão direita” e **Left Hand** à “Piano - mão esquerda”.
3. No arquivo completo, oculte (Hidden) ou mute (Muted) piano elétrico,
   strings, pad, baixo e bateria; ligue **uma camada por vez** para ouvir
   o que cada uma faz sobre os mesmos acordes.
4. Achou um compasso estranho? Anote o número, corrija no
   `correcoes.json` e rode de novo.

## Como funciona por dentro

1. **ffmpeg** decodifica o áudio para WAV mono.
2. **Basic Pitch** (modelo ONNX, local) transcreve as notas.
3. Análise própria estima **andamento** (autocorrelação dos ataques),
   **tonalidade** (croma + perfis de Krumhansl), a **grade de compassos**
   e o **acorde de cada compasso**.
4. As notas são limpas (fora da escala, harmônicos de oitava, notas
   falsas), quantizadas de leve em colcheias e separadas em mão
   direita/esquerda.
5. As camadas de arranjo são geradas a partir do mapa de acordes e da
   dinâmica (volume) de cada compasso; o solo é extraído como linha
   monofônica aguda do trecho informado.
6. Exportação em MIDI Type 1 com marcadores, mapa em Markdown e prévia
   sintetizada.

## Testes

```bash
python -m unittest discover -s tests -v
```

Os testes usam dados sintéticos — nenhum áudio de terceiros entra no
repositório. Áudios, MIDIs gerados e prévias ficam fora do Git pelo
`.gitignore`.

## Licença

MIT — veja o arquivo [LICENSE](LICENSE). Use, modifique e compartilhe,
mantendo o aviso de copyright.
