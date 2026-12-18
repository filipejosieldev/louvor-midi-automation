'use strict';
/* MIDI pelo celular — conversor MP3→MIDI 100% no aparelho.
   Motor: Basic Pitch oficial da Spotify (basic-pitch.bundle.js + model.js,
   carregados só na primeira conversão). Nenhum áudio sai do celular.
   A saída passa por limpeza musical (a mesma lógica da automação Python do
   projeto): limiares exigentes, filtro de amplitude/duração, limpeza no tom
   por janelas (acompanha modulação), remoção de harmônico de oitava,
   quantização em colcheias, fusão de fragmentos e teto de polifonia. */

const SAMPLE_RATE = 22050; // taxa que o Basic Pitch espera
const PPQ = 480;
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
  summary: $('summary'),
  noteCount: $('note-count'),
  pianoRoll: $('piano-roll'),
  onset: $('onset-slider'),
  frame: $('frame-slider'),
  minLen: $('minlen-slider'),
  onsetVal: $('onset-val'),
  frameVal: $('frame-val'),
  minLenVal: $('minlen-val'),
  keyFilter: $('key-filter'),
  quantize: $('quantize'),
  bpmInput: $('bpm-input'),
  downloadStudy: $('download-study'),
  downloadFull: $('download-full'),
  shareBtn: $('share-btn'),
  installBtn: $('install-btn'),
};

const state = {
  file: null,
  audioBuffer: null,
  matrices: null,
  rawNotes: [],
  analysis: null, // {bpm, bpmConfidence, offset, key, keyTrack}
  study: { right: [], left: [] },
  full: { right: [], left: [] },
  engine: null,
  backend: null,
  token: null,
  converting: false,
  baseName: 'musica',
  convertSeconds: null,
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

function nextPaint() {
  return new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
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

// Mistura para mono e reamostra para 22050 Hz manualmente (sinc janelado).
// Não usa OfflineAudioContext: em alguns celulares o reamostrador do
// navegador devolve o áudio com a altura alterada, e a transcrição sai
// transposta. Aqui a conta é nossa e igual em qualquer aparelho.
async function resampleMono(buffer, onProgress) {
  const inRate = buffer.sampleRate;
  const inLen = buffer.length;
  const outLen = Math.floor(buffer.duration * SAMPLE_RATE);
  // mistura mono primeiro
  const mono = new Float32Array(inLen);
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const ch = buffer.getChannelData(c);
    for (let i = 0; i < inLen; i++) mono[i] += ch[i] / buffer.numberOfChannels;
  }
  if (inRate === SAMPLE_RATE) return mono.subarray(0, outLen);
  const out = new Float32Array(outLen);
  const ratio = inRate / SAMPLE_RATE;
  const cutoff = Math.min(1, SAMPLE_RATE / inRate); // anti-aliasing ao reduzir
  const half = 16; // metade da janela do sinc, em amostras de saída
  const taps = Math.ceil(half * ratio);
  // tabela de pesos por fase fracionária: evita sin/cos no laço quente
  const PHASES = 512;
  const table = new Float32Array(PHASES * (2 * taps + 1));
  for (let p = 0; p < PHASES; p++) {
    const frac = p / PHASES;
    let wsum = 0;
    for (let j = -taps; j <= taps; j++) {
      const x = (j - frac) / ratio;
      const t = x / half;
      let w = 0;
      if (t > -1 && t < 1) {
        const arg = Math.PI * cutoff * x;
        const sinc = arg === 0 ? cutoff : Math.sin(arg) / (Math.PI * x);
        w = sinc * (0.5 + 0.5 * Math.cos(Math.PI * t));
      }
      table[p * (2 * taps + 1) + (j + taps)] = w;
      wsum += w;
    }
    for (let j = 0; j <= 2 * taps; j++) table[p * (2 * taps + 1) + j] /= wsum;
  }
  const chunk = SAMPLE_RATE * 10; // 10s por vez, pra interface respirar
  for (let start = 0; start < outLen; start += chunk) {
    const end = Math.min(outLen, start + chunk);
    for (let i = start; i < end; i++) {
      const center = i * ratio;
      const base = Math.floor(center);
      const phase = Math.floor((center - base) * PHASES) % PHASES;
      const wBase = phase * (2 * taps + 1);
      let sum = 0;
      const from = Math.max(-taps, -base);
      const to = Math.min(taps, inLen - 1 - base);
      for (let j = from; j <= to; j++) {
        sum += table[wBase + j + taps] * mono[base + j];
      }
      out[i] = sum;
    }
    if (onProgress) onProgress(end / outLen);
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  return out;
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
  const startedAt = performance.now();
  setProgress(0, null, 'preparando');
  setStatus('Preparando o áudio…');

  try {
    const audio = await resampleMono(state.audioBuffer, (p) =>
      setProgress(p * 0.05, (performance.now() - startedAt) / 1000, 'preparando o áudio'));
    if (state.token.cancelled) {
      const err = new Error('Conversão cancelada.');
      err.cancelled = true;
      throw err;
    }
    let matrices;
    const onProgress = (p, elapsed) =>
      setProgress(0.05 + p * 0.93, elapsed, 'convertendo');
    // ?backend=cpu força CPU (diagnóstico; GPU é o padrão)
    const forceCpu = new URLSearchParams(location.search).get('backend') === 'cpu';
    try {
      if (forceCpu) throw new Error('CPU forçada');
      const engine = await ensureEngine('webgl');
      setStatus('Convertendo no seu celular (GPU)… não feche a página.');
      matrices = await engine.convert(audio, onProgress, state.token);
    } catch (err) {
      if (err && err.cancelled) throw err;
      // GPU/WebGL falhou: tenta de novo em CPU, mais lento mas funciona.
      state.engine = null;
      const engine = await ensureEngine('cpu');
      setStatus(forceCpu ? 'Convertendo em CPU… não feche a página.' : 'A GPU falhou; convertendo em CPU (mais lento)… não feche a página.');
      matrices = await engine.convert(audio, onProgress, state.token);
    }
    state.matrices = matrices;
    setProgress(0.99, (performance.now() - startedAt) / 1000, 'limpando as notas');
    setStatus('Limpando as notas…');
    await nextPaint();
    reextract();
    state.convertSeconds = (performance.now() - startedAt) / 1000;
    updateSummary();
    els.result.hidden = false;
    setStatus('Pronto! Confira o resumo, ajuste se quiser e baixe o MIDI.');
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

function setProgress(percent, elapsedSec, phase) {
  const pct = Math.min(100, Math.round(percent * 100));
  els.progressBar.style.width = pct + '%';
  let text = pct + '%';
  if (phase) text += ' · ' + phase;
  if (elapsedSec != null) {
    text += ' · ' + Math.round(elapsedSec) + 's decorridos';
    if (percent > 0.08 && percent < 0.98) {
      const remaining = elapsedSec / percent - elapsedSec;
      text += ' · faltam ~' + Math.max(1, Math.round(remaining)) + 's';
    }
  }
  els.progressText.textContent = text;
}

/* ---------- presets ---------- */

// Recalibrados com música real (banda + voz): o Equilibrado antigo
// (0,50/0,30/5) gerava 4,5 mil notas cruas numa música de 4:30.
const PRESETS = {
  sensivel: {
    onset: 0.42, frame: 0.28, minLen: 5, minAmp: 0.32, minDur: 0.09,
    polyRight: 5, polyLeft: 4,
  },
  equilibrado: {
    onset: 0.55, frame: 0.35, minLen: 8, minAmp: 0.40, minDur: 0.12,
    polyRight: 4, polyLeft: 3,
  },
  limpo: {
    onset: 0.65, frame: 0.42, minLen: 11, minAmp: 0.48, minDur: 0.16,
    polyRight: 3, polyLeft: 3,
  },
};
let activePreset = 'equilibrado';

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

/* ---------- análise: andamento e tonalidade ---------- */

const MAJOR = [0, 2, 4, 5, 7, 9, 11];
const MINOR = [0, 2, 3, 5, 7, 8, 10];
const KRUM_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88];
const KRUM_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17];
const PC_NAMES = ['Dó', 'Ré♭', 'Ré', 'Mi♭', 'Mi', 'Fá', 'Sol♭', 'Sol', 'Lá♭', 'Lá', 'Si♭', 'Si'];

// Andamento pelo alinhamento dos ataques fortes à grade de colcheias.
function estimateBpm(notes) {
  const strong = notes.filter((n) => n.amp >= 0.45 && n.dur >= 0.08);
  if (strong.length < 40) return { bpm: 90, confidence: 0 };
  const weights = strong.map((n) => n.amp * (n.pitch < 52 ? 1.5 : 1));
  const wSum = weights.reduce((a, b) => a + b, 0);
  const scoreAt = (bpm) => {
    const grid = 30 / bpm;
    let re = 0, im = 0;
    for (let i = 0; i < strong.length; i++) {
      const th = (2 * Math.PI * strong[i].start) / grid;
      re += weights[i] * Math.cos(th);
      im += weights[i] * Math.sin(th);
    }
    let score = Math.hypot(re, im) / wSum;
    if (bpm > 125) score *= 0.82; // desempata o dobro do andamento
    else if (bpm < 58) score *= 0.9;
    return score;
  };
  let best = { bpm: 90, score: -1 };
  const scores = [];
  for (let bpm = 50; bpm <= 160; bpm += 0.5) {
    const score = scoreAt(bpm);
    scores.push([score, bpm]);
    if (score > best.score) best = { bpm, score };
  }
  for (let bpm = best.bpm - 2; bpm <= best.bpm + 2; bpm += 0.25) {
    if (bpm < 45 || bpm > 165) continue;
    const score = scoreAt(bpm);
    if (score > best.score) best = { bpm, score };
  }
  scores.sort((a, b) => b[0] - a[0]);
  const second = scores.find(([, b]) =>
    Math.abs(b - best.bpm) > 4 && Math.abs(b - best.bpm * 2) > 4 && Math.abs(b * 2 - best.bpm) > 4);
  return {
    bpm: Math.round(best.bpm * 2) / 2,
    confidence: second ? best.score / Math.max(second[0], 1e-9) : 2,
  };
}

function estimateOffset(notes, bpm) {
  const grid = 30 / bpm;
  const strong = notes.filter((n) => n.amp >= 0.45);
  if (!strong.length) return 0;
  let best = { phase: 0, score: -1 };
  for (let k = 0; k < 32; k++) {
    const phase = (k * grid) / 32;
    let score = 0;
    for (const n of strong) {
      const d = Math.abs((((n.start - phase) % grid) + grid) % grid);
      const dist = Math.min(d, grid - d);
      score += n.amp * Math.exp(-((dist / 0.05) ** 2)) * (n.pitch < 52 ? 1.4 : 1);
    }
    if (score > best.score) best = { phase, score };
  }
  return best.phase;
}

function keyFromProfile(profile, bassProfile) {
  const corr = (tpl, root) => {
    let mt = 0, mp = 0;
    for (let i = 0; i < 12; i++) { mt += tpl[i]; mp += profile[i]; }
    mt /= 12; mp /= 12;
    let num = 0, dt = 0, dp = 0;
    for (let i = 0; i < 12; i++) {
      const t = tpl[(i - root + 12) % 12] - mt;
      const p = profile[i] - mp;
      num += t * p; dt += t * t; dp += p * p;
    }
    return num / Math.sqrt(dt * dp || 1e-9);
  };
  const results = [];
  for (let root = 0; root < 12; root++) {
    for (const [mode, tpl] of [['maior', KRUM_MAJOR], ['menor', KRUM_MINOR]]) {
      let score = corr(tpl, root);
      if (bassProfile) score += 0.25 * bassProfile[root];
      results.push({ root, mode, score });
    }
  }
  results.sort((a, b) => b.score - a.score);
  const best = results[0];
  const scale = new Set((best.mode === 'maior' ? MAJOR : MINOR).map((i) => (i + best.root) % 12));
  return {
    ...best, scale,
    margin: best.score - results[1].score,
    label: PC_NAMES[best.root] + ' ' + best.mode,
  };
}

function profileOf(notes) {
  const profile = new Array(12).fill(0);
  const bass = new Array(12).fill(0);
  for (const n of notes) {
    if (n.amp < 0.4) continue;
    const w = Math.min(n.dur, 4) * n.amp;
    profile[n.pitch % 12] += w;
    if (n.pitch < 52) bass[n.pitch % 12] += w;
  }
  const sum = profile.reduce((a, b) => a + b, 0);
  if (!sum) return null;
  const bassSum = bass.reduce((a, b) => a + b, 0);
  return {
    profile: profile.map((v) => v / sum),
    bass: bassSum ? bass.map((v) => v / bassSum) : null,
  };
}

// Tom por janelas deslizantes: acompanha modulação (ex.: Ré → Mi♭ no
// refrão final) em vez de forçar um tom único na música inteira.
function estimateKeyTrack(notes, duration, windowSec = 28, hopSec = 7) {
  const windows = [];
  for (let start = 0; start < duration; start += hopSec) {
    const slice = notes.filter((n) => n.start >= start && n.start < start + windowSec);
    const p = slice.length >= 30 ? profileOf(slice) : null;
    windows.push({ start, key: p ? keyFromProfile(p.profile, p.bass) : null });
  }
  // suaviza rótulos isolados na transição de modulação (mediana de 3 janelas)
  const labels = windows.map((w) => (w.key ? w.key.label : null));
  for (let i = 1; i < windows.length - 1; i++) {
    if (labels[i] && labels[i - 1] && labels[i - 1] === labels[i + 1] && labels[i] !== labels[i - 1]) {
      windows[i].key = windows[i - 1].key;
    }
  }
  for (let i = 0; i < windows.length; i++) {
    if (windows[i].key && windows[i].key.margin >= 0.04) continue;
    let best = null, bestDist = 1e9;
    for (let j = 0; j < windows.length; j++) {
      if (windows[j].key && windows[j].key.margin >= 0.04 && Math.abs(j - i) < bestDist) {
        bestDist = Math.abs(j - i);
        best = windows[j].key;
      }
    }
    if (best) windows[i].key = best;
  }
  const keyAt = (t) => {
    let cur = null;
    for (const w of windows) {
      if (w.start <= t + windowSec / 2) cur = w.key;
      else break;
    }
    return cur;
  };
  return { windows, keyAt };
}

/* ---------- limpeza musical ---------- */

function foldPitch(pitch) {
  let p = pitch;
  while (p < MIN_PITCH) p += 12;
  while (p > MAX_PITCH) p -= 12;
  return p;
}

function mergeFragments(notes, gapSec) {
  const sorted = [...notes].sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  const out = [];
  const lastByPitch = new Map();
  for (const n of sorted) {
    const idx = lastByPitch.get(n.pitch);
    if (idx != null) {
      const prev = out[idx];
      if (n.start <= prev.start + prev.dur + gapSec) {
        const end = Math.max(prev.start + prev.dur, n.start + n.dur);
        out[idx] = { ...prev, dur: end - prev.start, amp: Math.max(prev.amp, n.amp) };
        continue;
      }
    }
    lastByPitch.set(n.pitch, out.length);
    out.push({ ...n });
  }
  return out;
}

function limitPolyphony(notes, maxOnset) {
  const byStep = new Map();
  for (const n of notes) {
    if (!byStep.has(n.step)) byStep.set(n.step, []);
    byStep.get(n.step).push(n);
  }
  const out = [];
  for (const group of byStep.values()) {
    const best = new Map();
    for (const n of group) {
      const prev = best.get(n.pitch);
      if (!prev || n.amp > prev.amp) best.set(n.pitch, n);
    }
    out.push(...[...best.values()].sort((a, b) => b.amp - a.amp).slice(0, maxOnset));
  }
  return out;
}

// opts: {minAmp, minDur, maxPitch, polyRight, polyLeft}
function cleanNotes(raw, opts) {
  const { bpm, offset, keyTrack } = state.analysis;
  const grid = 30 / bpm; // colcheia em segundos
  let notes = raw.filter((n) =>
    n.amp >= opts.minAmp && n.dur >= opts.minDur && n.pitch <= opts.maxPitch);
  if (els.keyFilter.checked && keyTrack) {
    notes = notes.filter((n) => {
      const key = keyTrack.keyAt(n.start);
      return !key || key.scale.has(n.pitch % 12);
    });
  }
  notes = notes.map((n) => ({ ...n, pitch: foldPitch(n.pitch) }));

  if (els.quantize.checked) {
    notes = notes.map((n) => {
      const step = Math.max(0, Math.round((n.start - offset) / grid));
      const durSteps = Math.min(6, Math.max(1, Math.round(n.dur / grid)));
      return { ...n, start: offset + step * grid, dur: durSteps * grid, step };
    });
  } else {
    notes = notes.map((n) => ({ ...n, step: Math.round((n.start - offset) / grid) }));
  }

  // harmônico de oitava: nota aguda com a mesma nota uma oitava abaixo no
  // mesmo ataque costuma ser harmônico, não nota tocada
  const byStep = new Map();
  for (const n of notes) {
    if (!byStep.has(n.step)) byStep.set(n.step, new Map());
    const g = byStep.get(n.step);
    const prev = g.get(n.pitch);
    if (!prev || n.amp > prev.amp) g.set(n.pitch, n);
  }
  notes = [];
  for (const g of byStep.values()) {
    for (const n of g.values()) {
      const lower = g.get(n.pitch - 12);
      if (n.pitch >= 72 && lower && lower.amp >= 0.75 * n.amp) continue;
      notes.push(n);
    }
  }

  const right = [], left = [];
  for (const n of notes) (n.pitch >= SPLIT_POINT ? right : left).push(n);
  const finish = (list, maxPoly) => {
    let out = mergeFragments(list, 0.12);
    out = limitPolyphony(out, maxPoly);
    out = mergeFragments(out, 0.12);
    return out.sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  };
  return { right: finish(right, opts.polyRight), left: finish(left, opts.polyLeft) };
}

/* ---------- extração + análise + limpeza ---------- */

// Reextrai das matrizes já calculadas: não roda o modelo de novo.
function reextract() {
  if (!state.matrices || !state.engine) return;
  const extracted = state.engine.extract(state.matrices, currentOptions());
  state.rawNotes = extracted.map((n) => ({
    start: n.startTimeSeconds,
    dur: n.durationSeconds,
    pitch: n.pitchMidi,
    amp: n.amplitude,
  }));
  const duration = state.audioBuffer ? state.audioBuffer.duration : 0;
  const bpmEst = estimateBpm(state.rawNotes);
  const manualBpm = parseFloat(els.bpmInput.value);
  const bpm = manualBpm >= 40 && manualBpm <= 220 ? manualBpm : bpmEst.bpm;
  const offset = estimateOffset(state.rawNotes, bpm);
  const keyTrack = estimateKeyTrack(state.rawNotes, duration);
  const globalProfile = profileOf(state.rawNotes);
  state.analysis = {
    bpm,
    bpmDetected: bpmEst.bpm,
    bpmConfidence: bpmEst.confidence,
    offset,
    keyTrack,
    key: globalProfile ? keyFromProfile(globalProfile.profile, globalProfile.bass) : null,
  };
  const preset = PRESETS[activePreset] || PRESETS.equilibrado;
  state.study = cleanNotes(state.rawNotes, { ...preset, maxPitch: 88 });
  state.full = cleanNotes(state.rawNotes, {
    minAmp: Math.max(0.2, preset.minAmp - 0.07),
    minDur: preset.minDur * 0.75,
    maxPitch: 96,
    polyRight: preset.polyRight + 2,
    polyLeft: preset.polyLeft + 1,
  });
  updateSummary();
  drawPianoRoll();
  updateShareVisibility();
}

function keySummary() {
  const { keyTrack } = state.analysis;
  if (!keyTrack || !keyTrack.windows.length) return null;
  const labels = [];
  for (const w of keyTrack.windows) {
    if (!w.key) continue;
    if (!labels.length || labels[labels.length - 1].label !== w.key.label) {
      labels.push({ label: w.key.label, start: w.start });
    }
  }
  if (!labels.length) return null;
  if (labels.length === 1) return labels[0].label;
  return labels.map((l, i) =>
    i === 0 ? l.label : l.label + ' a partir de ~' + formatDuration(l.start + 14)).join(' → ');
}

function updateSummary() {
  if (!state.analysis) return;
  const studyCount = state.study.right.length + state.study.left.length;
  const fullCount = state.full.right.length + state.full.left.length;
  const a = state.analysis;
  const parts = [];
  parts.push(state.rawNotes.length + ' notas detectadas → ' + studyCount +
    ' após a limpeza (estudo) · ' + fullCount + ' no completo');
  parts.push('mão direita ' + state.study.right.length +
    ' · mão esquerda ' + state.study.left.length);
  const manualBpm = parseFloat(els.bpmInput.value);
  parts.push('andamento ' + (manualBpm >= 40 && manualBpm <= 220
    ? manualBpm + ' BPM (informado por você)'
    : a.bpm + ' BPM (detectado' + (a.bpmConfidence < 1.15 ? ', incerto — confira' : '') + ')'));
  const keys = keySummary();
  if (keys) parts.push('tom detectado: ' + keys);
  if (state.convertSeconds != null) {
    parts.push('conversão levou ' + Math.round(state.convertSeconds) + 's neste aparelho');
  }
  els.summary.textContent = parts.join(' · ');
  els.noteCount.textContent =
    'Se o tom detectado não bater com o da música, desligue a “limpeza no tom” abaixo.';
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
  const notes = [
    ...state.study.right.map((n) => ({ ...n, hand: 'r' })),
    ...state.study.left.map((n) => ({ ...n, hand: 'l' })),
  ];
  if (!notes.length) return;

  const duration = Math.max(
    state.audioBuffer ? state.audioBuffer.duration : 0,
    ...notes.map((n) => n.start + n.dur)
  );
  let minPitch = Math.min(...notes.map((n) => n.pitch));
  let maxPitch = Math.max(...notes.map((n) => n.pitch));
  minPitch = Math.max(21, minPitch - 2);
  maxPitch = Math.min(108, maxPitch + 2);
  const pitchSpan = Math.max(12, maxPitch - minPitch + 1);
  const noteH = Math.max(2, height / pitchSpan);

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

  for (const n of notes) {
    const x = (n.start / duration) * width;
    const w = Math.max(2, (n.dur / duration) * width);
    const y = height - ((n.pitch - minPitch + 1) / pitchSpan) * height;
    ctx.fillStyle = n.hand === 'r' ? '#4f8cff' : '#f5a623';
    ctx.fillRect(x, y, w, noteH);
  }
}

/* ---------- MIDI ---------- */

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
  const { bpm, offset } = state.analysis;
  const ticksPerSecond = (bpm / 60) * PPQ;
  const events = [];
  const nameBytes = Array.from(new TextEncoder().encode(name));
  events.push({ tick: 0, order: 0, bytes: [0xff, 0x03, ...vlq(nameBytes.length), ...nameBytes] });
  if (includeTempo) {
    const mpqn = Math.round(60000000 / bpm);
    events.push({
      tick: 0, order: 1,
      bytes: [0xff, 0x51, 0x03, (mpqn >> 16) & 0xff, (mpqn >> 8) & 0xff, mpqn & 0xff],
    });
    events.push({ tick: 0, order: 1, bytes: [0xff, 0x58, 0x04, 4, 2, 24, 8] }); // 4/4
  }
  events.push({ tick: 0, order: 2, bytes: [0xc0 | channel, 0] }); // piano acústico
  for (const n of notes) {
    const start = Math.max(0, Math.round((n.start - offset) * ticksPerSecond));
    const end = Math.max(start + 60, Math.round((n.start + n.dur - offset) * ticksPerSecond));
    const velocity = Math.max(38, Math.min(112, Math.round(42 + (n.amp - 0.35) * 135)));
    events.push({ tick: start, order: 4, bytes: [0x90 | channel, n.pitch, velocity] });
    events.push({ tick: end, order: 3, bytes: [0x80 | channel, n.pitch, 0] });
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
    0, 0, 0, 6,
    0, 1, // formato 1
    (tracks.length >> 8) & 0xff, tracks.length & 0xff,
    (PPQ >> 8) & 0xff, PPQ & 0xff,
  ];
  return new Uint8Array([...header, ...tracks.flat()]);
}

// Os dois downloads têm mãos separadas, andamento detectado/informado e
// notas dentro das 61 teclas. O de estudo é o mais limpo/tocável; o
// completo mantém mais notas (limpeza mais leve).
function studyMidiBytes() {
  return buildMidi([
    buildTrack('Mao direita', 0, state.study.right, true),
    buildTrack('Mao esquerda', 1, state.study.left, false),
  ]);
}

function fullMidiBytes() {
  return buildMidi([
    buildTrack('Mao direita', 0, state.full.right, true),
    buildTrack('Mao esquerda', 1, state.full.left, false),
  ]);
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
  state.rawNotes = [];
  state.analysis = null;
  state.convertSeconds = null;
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
    activePreset = btn.dataset.preset;
    els.onset.value = preset.onset;
    els.frame.value = preset.frame;
    els.minLen.value = preset.minLen;
    document.querySelectorAll('[data-preset]').forEach((b) =>
      b.classList.toggle('ativo', b === btn));
    scheduleReextract();
  });
});

[els.onset, els.frame, els.minLen].forEach((slider) =>
  slider.addEventListener('input', scheduleReextract)
);
[els.keyFilter, els.quantize].forEach((toggle) =>
  toggle.addEventListener('change', scheduleReextract)
);
els.bpmInput.addEventListener('change', scheduleReextract);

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
