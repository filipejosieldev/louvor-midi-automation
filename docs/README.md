# MIDI pelo celular (GitHub Pages)

PWA que converte MP3/WAV/M4A/OGG em MIDI **no próprio celular**, grátis e
sem upload, usando o modelo oficial [Basic Pitch](https://github.com/spotify/basic-pitch)
da Spotify (Apache-2.0, veja `LICENSE-basic-pitch.txt`) via TensorFlow.js.

- Página: `index.html` + `app.js` (mobile-first, pt-BR)
- Motor: `basic-pitch.bundle.js` (bundle esbuild de `@spotify/basic-pitch`
  + TensorFlow.js), carregado só na primeira conversão
- Modelo: `model.js` — topologia + pesos do Basic Pitch embutidos em
  base64 (texto), carregados com `tf.io.fromMemory`, sem rede
- PWA: `manifest.webmanifest` + `sw.js` (cache do app e do motor/modelo
  para funcionar offline após o primeiro acesso) + `icon.svg`
- Limpeza musical ligada por padrão (mesma lógica da automação Python):
  limiares exigentes, filtro de amplitude/duração, limpeza no tom
  detectado por janelas (acompanha modulação), remoção de harmônico de
  oitava, quantização em colcheias no andamento detectado, fusão de
  fragmentos e teto de polifonia por mão — a transcrição crua de
  banda+voz vem com milhares de notas falsas
- Saídas: MIDI de estudo (mais limpo/tocável) e MIDI completo (limpeza
  leve, mais notas), os dois com mão direita/esquerda em trilhas e
  canais separados, andamento gravado e notas trazidas por oitava para
  as 61 teclas do PSR-E383 (MIDI 36–96)

Publicação: GitHub Pages servindo a branch `main`, pasta `/docs`
(Settings → Pages → Deploy from a branch → `main` / `/docs`).
URL: https://filipejosieldev.github.io/louvor-midi-automation/

Todos os arquivos desta pasta são texto UTF-8 (sem binários), para caber
na publicação via snapshot.
