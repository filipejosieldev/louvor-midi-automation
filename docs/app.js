'use strict';
/* MIDI pelo celular — conversor MP3→MIDI 100% no aparelho.
   Motor: Basic Pitch oficial da Spotify (basic-pitch.bundle.js + model.js,
   carregados só na primeira conversão). Nenhum áudio sai do celular. */

const SAMPLE_RATE = 22050; // taxa que o Basic Pitch espera
const BPM = 90;
const PPQ = 480;
const TICKS_PER_SECOND = (BPM / 60) * PPQ;
const SPLIT_POINT = 60; // Dó central: abaixo = mão esquerda, acima = mão direita
const MIN_PITCH = 36; // tecla mais grave do PSR-E383 (61 teclas: 36–96)
const MAX_PITCH = 96;

const $ = (id) => document.getElementById(id);
const els = {
  fileInput: $('file-input'),
  fileInfo: $('file-info'),
  convertBtn: $('convert-btn'),
  cancelBtn: $('cancel-btn'),
  progressWrap: $('progress-wrap'),
  progressBar: $('progress-bar'),
  progressText: $('progress-text'),
  status: $('status'),
  result: $('result'),
  noteCount: $('note-count'),
  pianoRoll: $('piano-roll'),
  onset: $('onset-slider'),
  frame: $('frame-slider'),
  minLen: $('minlen-slider'),
  onsetVal: $('onset-val'),
  frameVal: $('frame-val'),
  minLenVal: $('minlen-val'),
  downloadStudy: $('download-study'),
  downloadFull: $('download-full'),
  shareBtn: $('share-btn'),
  installBtn: $('install-btn'),
};

const state = {
  file: null,
  audioBuffer: null,
  matrices: null,
  notes: [],
  engine: null,
  backend: null,
  token: null,
  converting: false,
  baseName: 'musica',
};

/* ---------- utilidades ---------- */

function formatBytes(n) {
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB';
  return (n / (1024 * 1024)).toFixed(1).replace('.', ',') + ' MB';
}

function formatDuration(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return m + ':' + String(s).padStart(2, '0');
}

function setStatus(msg, isError) {
  els.status.textContent = msg || '';
  els.status.classList.toggle('erro', !!isError);
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error('Não consegui carregar ' + src));
    document.head.appendChild(s);
  });
}

/* ---------- áudio ---------- */

async function decodeFile(file) {
  const arrayBuffer = await file.arrayBuffer();
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  try {
    return await ctx.decodeAudioData(arrayBuffer);
  } finally {
    ctx.close();
  }
}

// Mistura para mono e reamostra para 22050 Hz (o que o modelo espera).
async function resampleMono(buffer) {
  const length = Math.ceil(buffer.duration * SAMPLE_RATE);
  const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  const rendered = await offline.startRendering();
  return rendered.getChannelData(0);
}

/* ---------- motor ---------- */

async function ensureEngine(backend) {
  if (state.engine && state.backend === backend) return state.engine;
  if (!window.BasicPitchEngine) {
    setStatus('Carregando o motor Basic Pitch…');
    await loadScript('basic-pitch.bundle.js');
    await loadScript('model.js');
  }
  setStatus('Carregando o modelo (' + (backend === 'webgl' ? 'GPU' : 'CPU') + ')…');
  state.engine = await window.BasicPitchEngine.createEngine(window.BASIC_PITCH_MODEL, backend);
  state.backend = state.engine.backend;
  return state.engine;
}

async function convert() {
  if (!state.audioBuffer || state.converting) return;
  state.converting = true;
  state.token = { cancelled: false };
  els.convertBtn.disabled = true;
  els.cancelBtn.hidden = false;
  els.progressWrap.hidden = false;
  els.result.hidden = true;
  setProgress(0, null);
  setStatus('Preparando o áudio…');

  try {
    const audio = await resampleMono(state.audioBuffer);
    let matrices;
    try {
      const engine = await ensureEngine('webgl');
      setStatus('Convertendo no seu celular (GPU)… não feche a página.');
      matrices = await engine.convert(audio, setProgress, state.token);
    } catch (err) {
      if (err && err.cancelled) throw err;
      // GPU/WebGL falhou: tenta de novo em CPU, mais lento mas funciona.
      state.engine = null;
      const engine = await ensureEngine('cpu');
      setStatus('A GPU falhou; convertendo em CPU (mais lento)… não feche a página.');
      setProgress(0, null);
      matrices = await engine.convert(audio, setProgress, state.token);
    }
    state.matrices = matrices;
    setStatus('Extraindo as notas…');
    await nextPaint();
    reextract();
    els.result.hidden = false;
    setStatus('Pronto! Ajuste a sensibilidade se quiser e baixe o MIDI.');
  } catch (err) {
    if (err && err.cancelled) {
      setStatus('Conversão cancelada.');
    } else {
      console.error(err);
      setStatus('Deu erro na conversão: ' + (err && err.message ? err.message : err), true);
    }
  } finally {
    state.converting = false;
    els.convertBtn.disabled = !state.audioBuffer;
    els.cancelBtn.hidden = true;
    els.progressWrap.hidden = true;
  }
}

function nextPaint() {
  return new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
}

function setProgress(percent, elapsedSec) {
  const pct = Math.round(percent * 100);
  els.progressBar.style.width = pct + '%';
  let text = pct + '%';
  if (elapsedSec != null && percent > 0.02 && percent < 1) {
    const remaining = elapsedSec / percent - elapsedSec;
    text += ' · faltam ~' + Math.max(1, Math.round(remaining)) + 's';
  }
  els.progressText.textContent = text;
}

/* ---------- notas / presets ---------- */

const PRESETS = {
  sensivel: { onset: 0.35, frame: 0.2, minLen: 3 },
  equilibrado: { onset: 0.5, frame: 0.3, minLen: 5 },
  limpo: { onset: 0.65, frame: 0.4, minLen: 8 },
};

function currentOptions() {
  return {
    onsetThreshold: parseFloat(els.onset.value),
    frameThreshold: parseFloat(els.frame.value),
    minNoteLengthFrames: parseInt(els.minLen.value, 10),
  };
}

function syncSliderLabels() {
  els.onsetVal.textContent = parseFloat(els.onset.value).toFixed(2).replace('.', ',');
  els.frameVal.textContent = parseFloat(els.frame.value).toFixed(2).replace('.', ',');
  els.minLenVal.textContent = els.minLen.value;
}

// Reextrai das matrizes já calculadas: não roda o modelo de novo.
function reextract() {
  if (!state.matrices || !state.engine) return;
  state.notes = state.engine.extract(state.matrices, currentOptions());
  const right = state.notes.filter((n) => clampPitch(n.pitchMidi) >= SPLIT_POINT).length;
  els.noteCount.textContent =
    state.notes.length + ' notas detectadas · mão direita ' + right +
    ' · mão esquerda ' + (state.notes.length - right);
  drawPianoRoll();
  updateShareVisibility();
}

let reextractTimer = null;
function scheduleReextract() {
  syncSliderLabels();
  if (!state.matrices) return;
  clearTimeout(reextractTimer);
  reextractTimer = setTimeout(reextract, 180);
}

/* ---------- piano roll ---------- */

function drawPianoRoll() {
  const canvas = els.pianoRoll;
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = 220;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.fillStyle = '#10131a';
  ctx.fillRect(0, 0, width, height);
  if (!state.notes.length) return;

  const duration = Math.max(
    state.audioBuffer ? state.audioBuffer.duration : 0,
    ...state.notes.map((n) => n.startTimeSeconds + n.durationSeconds)
  );
  let minPitch = Math.min(...state.notes.map((n) => n.pitchMidi));
  let maxPitch = Math.max(...state.notes.map((n) => n.pitchMidi));
  minPitch = Math.max(21, minPitch - 2);
  maxPitch = Math.min(108, maxPitch + 2);
  const pitchSpan = Math.max(12, maxPitch - minPitch + 1);
  const noteH = Math.max(2, height / pitchSpan);

  // linhas dos Dós
  ctx.strokeStyle = 'rgba(255,255,255,0.12)';
  ctx.fillStyle = 'rgba(255,255,255,0.55)';
  ctx.font = '10px system-ui, sans-serif';
  for (let p = minPitch; p <= maxPitch; p++) {
    if (p % 12 !== 0) continue;
    const y = height - ((p - minPitch + 1) / pitchSpan) * height;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
    ctx.fillText('C' + (Math.floor(p / 12) - 1), 4, y - 2);
  }

  for (const n of state.notes) {
    const x = (n.startTimeSeconds / duration) * width;
    const w = Math.max(2, (n.durationSeconds / duration) * width);
    const y = height - ((n.pitchMidi - minPitch + 1) / pitchSpan) * height;
    ctx.fillStyle = clampPitch(n.pitchMidi) >= SPLIT_POINT ? '#4f8cff' : '#f5a623';
    ctx.fillRect(x, y, w, noteH);
  }
}

/* ---------- MIDI ---------- */

// Traz a nota para dentro das 61 teclas (36–96) mudando de oitava,
// sem mudar a nota (um Dó continua Dó, só mais grave/agudo).
function clampPitch(pitch) {
  let p = pitch;
  while (p < MIN_PITCH) p += 12;
  while (p > MAX_PITCH) p -= 12;
  return p;
}

function vlq(value) {
  const bytes = [value & 0x7f];
  value >>= 7;
  while (value > 0) {
    bytes.unshift((value & 0x7f) | 0x80);
    value >>= 7;
  }
  return bytes;
}

function buildTrack(name, channel, notes, includeTempo) {
  const events = [];
  const nameBytes = Array.from(new TextEncoder().encode(name));
  events.push({ tick: 0, order: 0, bytes: [0xff, 0x03, ...vlq(nameBytes.length), ...nameBytes] });
  if (includeTempo) {
    const mpqn = Math.round(60000000 / BPM);
    events.push({
      tick: 0, order: 1,
      bytes: [0xff, 0x51, 0x03, (mpqn >> 16) & 0xff, (mpqn >> 8) & 0xff, mpqn & 0xff],
    });
  }
  events.push({ tick: 0, order: 2, bytes: [0xc0 | channel, 0] }); // piano acústico
  for (const n of notes) {
    const start = Math.round(n.startTimeSeconds * TICKS_PER_SECOND);
    const end = Math.max(start + 60, Math.round((n.startTimeSeconds + n.durationSeconds) * TICKS_PER_SECOND));
    const velocity = Math.max(24, Math.min(127, Math.round(30 + (n.amplitude || 0.5) * 97)));
    events.push({ tick: start, order: 4, bytes: [0x90 | channel, n.pitchMidi, velocity] });
    events.push({ tick: end, order: 3, bytes: [0x80 | channel, n.pitchMidi, 0] });
  }
  events.sort((a, b) => a.tick - b.tick || a.order - b.order);

  const data = [];
  let lastTick = 0;
  for (const ev of events) {
    data.push(...vlq(ev.tick - lastTick), ...ev.bytes);
    lastTick = ev.tick;
  }
  data.push(0x00, 0xff, 0x2f, 0x00); // fim da trilha
  const header = [
    0x4d, 0x54, 0x72, 0x6b, // MTrk
    (data.length >> 24) & 0xff, (data.length >> 16) & 0xff,
    (data.length >> 8) & 0xff, data.length & 0xff,
  ];
  return [...header, ...data];
}

function buildMidi(tracks) {
  const header = [
    0x4d, 0x54, 0x68, 0x64, // MThd
    0, 0, 0, 6, // tamanho
    0, 1, // formato 1
    (tracks.length >> 8) & 0xff, tracks.length & 0xff,
    (PPQ >> 8) & 0xff, PPQ & 0xff,
  ];
  return new Uint8Array([...header, ...tracks.flat()]);
}

// MIDI de estudo: mão direita (canal 1) e mão esquerda (canal 2),
// notas dentro das 61 teclas do PSR-E383.
function studyMidiBytes() {
  const right = [];
  const left = [];
  for (const n of state.notes) {
    const pitch = clampPitch(n.pitchMidi);
    (pitch >= SPLIT_POINT ? right : left).push({ ...n, pitchMidi: pitch });
  }
  return buildMidi([
    buildTrack('Mao direita', 0, right, true),
    buildTrack('Mao esquerda', 1, left, false),
  ]);
}

// MIDI completo: todas as notas detectadas, sem limitar o alcance.
function fullMidiBytes() {
  return buildMidi([buildTrack('Basic Pitch', 0, state.notes, true)]);
}

function download(bytes, filename) {
  const blob = new Blob([bytes], { type: 'audio/midi' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function studyFile() {
  return new File([studyMidiBytes()], state.baseName + '-estudo-maos-separadas.mid', {
    type: 'audio/midi',
  });
}

function updateShareVisibility() {
  let canShare = false;
  try {
    canShare = !!(navigator.canShare && navigator.canShare({ files: [studyFile()] }));
  } catch (e) { /* sem suporte */ }
  els.shareBtn.hidden = !canShare;
}

/* ---------- eventos ---------- */

els.fileInput.addEventListener('change', async () => {
  const file = els.fileInput.files && els.fileInput.files[0];
  if (!file) return;
  state.file = file;
  state.baseName = file.name.replace(/\.[^.]+$/, '').replace(/[^\w-]+/g, '-').toLowerCase() || 'musica';
  state.matrices = null;
  state.notes = [];
  els.result.hidden = true;
  els.convertBtn.disabled = true;
  els.fileInfo.textContent = file.name + ' · ' + formatBytes(file.size) + ' · lendo…';
  setStatus('');
  try {
    state.audioBuffer = await decodeFile(file);
    els.fileInfo.textContent =
      file.name + ' · ' + formatDuration(state.audioBuffer.duration) + ' · ' + formatBytes(file.size);
    if (state.audioBuffer.duration > 15 * 60) {
      setStatus('Áudio muito longo (mais de 15 min). Corte um trecho menor pra converter no celular.', true);
      return;
    }
    els.convertBtn.disabled = false;
    if (state.audioBuffer.duration > 90) {
      setStatus('Dica: pra primeiro teste, um trecho de 30–60s converte bem mais rápido.');
    }
  } catch (err) {
    console.error(err);
    state.audioBuffer = null;
    setStatus('Não consegui ler esse arquivo. Tente MP3, WAV, M4A ou OGG.', true);
  }
});

els.convertBtn.addEventListener('click', convert);
els.cancelBtn.addEventListener('click', () => {
  if (state.token) state.token.cancelled = true;
});

document.querySelectorAll('[data-preset]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const preset = PRESETS[btn.dataset.preset];
    if (!preset) return;
    els.onset.value = preset.onset;
    els.frame.value = preset.frame;
    els.minLen.value = preset.minLen;
    document.querySelectorAll('[data-preset]').forEach((b) =>
      b.classList.toggle('ativo', b === btn));
    scheduleReextract();
  });
});

[els.onset, els.frame, els.minLen].forEach((slider) =>
  slider.addEventListener('input', () => {
    document.querySelectorAll('[data-preset]').forEach((b) => b.classList.remove('ativo'));
    scheduleReextract();
  })
);

els.downloadStudy.addEventListener('click', () =>
  download(studyMidiBytes(), state.baseName + '-estudo-maos-separadas.mid'));
els.downloadFull.addEventListener('click', () =>
  download(fullMidiBytes(), state.baseName + '-completo.mid'));
els.shareBtn.addEventListener('click', async () => {
  try {
    await navigator.share({ files: [studyFile()], title: 'MIDI de estudo' });
  } catch (e) { /* usuário cancelou */ }
});

window.addEventListener('resize', () => {
  if (!els.result.hidden) drawPianoRoll();
});

/* ---------- PWA ---------- */

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('sw.js').catch((err) => console.warn('SW:', err));
  });
}

let installPrompt = null;
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installPrompt = event;
  els.installBtn.hidden = false;
});
els.installBtn.addEventListener('click', async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  els.installBtn.hidden = true;
});

syncSliderLabels();
