/* Libra STT live console - microphone PCM in, Whisper phrases out. */
"use strict";

const FALLBACK_LANGUAGES = [
  { code: "en", name: "English" },
  { code: "zh", name: "Chinese" },
  { code: "de", name: "German" },
  { code: "es", name: "Spanish" },
  { code: "ru", name: "Russian" },
  { code: "ko", name: "Korean" },
  { code: "fr", name: "French" },
  { code: "ja", name: "Japanese" },
  { code: "pt", name: "Portuguese" },
  { code: "tr", name: "Turkish" },
  { code: "pl", name: "Polish" },
  { code: "ca", name: "Catalan" },
  { code: "nl", name: "Dutch" },
  { code: "ar", name: "Arabic" },
  { code: "sv", name: "Swedish" },
  { code: "it", name: "Italian" },
  { code: "id", name: "Indonesian" },
  { code: "hi", name: "Hindi" },
  { code: "fi", name: "Finnish" },
  { code: "vi", name: "Vietnamese" },
  { code: "he", name: "Hebrew" },
  { code: "uk", name: "Ukrainian" },
  { code: "el", name: "Greek" },
  { code: "cs", name: "Czech" },
];

const FALLBACK_META = {
  model: "openai/whisper-large-v3-turbo",
  parameter_count_label: "809M",
  language_count: 99,
  languages: FALLBACK_LANGUAGES,
  tasks: [
    { id: "transcribe", name: "Transcribe" },
    { id: "translate", name: "Translate to English" },
  ],
  live: {
    sample_rate: 16000,
    frame_ms: 20,
    silence_ms: 700,
    max_segment_s: 28,
    partial_interval_s: 1.2,
  },
};

const PREFS_KEY = "stt-slow-live.prefs.v1";
const API_KEY = "stt-slow-live.api.base";
const API_PORT = 8010;

const $ = (id) => document.getElementById(id);

const el = {
  statusPill: $("statusPill"),
  statusText: $("statusText"),
  retryBtn: $("retryBtn"),
  apiDocs: $("apiDocs"),
  apiBaseLabel: $("apiBaseLabel"),
  apiConfig: $("apiConfig"),
  apiDialog: $("apiDialog"),
  apiForm: $("apiForm"),
  apiInput: $("apiInput"),
  apiHint: $("apiHint"),
  apiStatus: $("apiStatus"),
  useLocalApi: $("useLocalApi"),
  testApi: $("testApi"),
  apiClose: $("apiClose"),

  recordBtn: $("recordBtn"),
  recordLabel: $("recordLabel"),
  clearBtn: $("clearBtn"),
  waveform: $("waveform"),
  levelLabel: $("levelLabel"),
  modelLabel: $("modelLabel"),
  sessionClock: $("sessionClock"),

  language: $("language"),
  languageHint: $("languageHint"),
  taskGroup: $("taskGroup"),
  taskHint: $("taskHint"),
  partials: $("partials"),

  errorBox: $("errorBox"),
  errorText: $("errorText"),
  sessionHint: $("sessionHint"),

  emptyState: $("emptyState"),
  transcriptWrap: $("transcriptWrap"),
  segments: $("segments"),
  partialRow: $("partialRow"),
  partialText: $("partialText"),
  copyBtn: $("copyBtn"),
  downloadBtn: $("downloadBtn"),

  sessionStats: $("sessionStats"),
  statSegments: $("statSegments"),
  statSpeech: $("statSpeech"),
  statWords: $("statWords"),
  modelFooter: $("modelFooter"),
};

const state = {
  apiBase: resolveApiBase(),
  meta: FALLBACK_META,
  health: null,
  ready: false,
  recording: false,
  stopping: false,
  language: "auto",
  task: "transcribe",
  partials: false,

  socket: null,
  audioContext: null,
  stream: null,
  source: null,
  analyser: null,
  worklet: null,
  processor: null,
  sink: null,
  animation: null,

  segments: [],
  segmentCount: 0,
  speechSeconds: 0,
  sessionStart: 0,
  clockTimer: null,
  pollTimer: null,
  healthAbort: null,
  finalTimer: null,
  apiTestAbort: null,
};

function defaultApiBase() {
  const host = window.location.hostname || "127.0.0.1";
  const protocol = window.location.protocol === "file:" ? "http:" : window.location.protocol;
  return `${protocol}//${host}:${API_PORT}`;
}

function normalizeApiBase(value) {
  const raw = String(value || "").trim();
  if (!raw) throw new Error("Enter the API base URL.");
  const url = new URL(raw);
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("The API URL must start with http:// or https://.");
  }
  const path = url.pathname.replace(/\/+$/, "");
  return `${url.protocol}//${url.host}${path}`;
}

/* ---------------------------------------------------------------- helpers */

function resolveApiBase() {
  const override = new URLSearchParams(window.location.search).get("api");
  let base = override;
  if (override) {
    try { localStorage.setItem(API_KEY, override); } catch { /* private mode */ }
  }
  if (!base) {
    try { base = localStorage.getItem(API_KEY); } catch { base = null; }
  }
  if (!base) base = defaultApiBase();
  try {
    return normalizeApiBase(base);
  } catch {
    return defaultApiBase();
  }
}

function loadPrefs() {
  try {
    return JSON.parse(localStorage.getItem(PREFS_KEY)) || {};
  } catch {
    return {};
  }
}

function savePrefs() {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({
      language: state.language,
      task: state.task,
      partials: state.partials,
    }));
  } catch { /* storage is optional */ }
}

function setStatus(kind, text) {
  el.statusPill.classList.remove("is-loading", "is-ready", "is-error", "is-offline");
  el.statusPill.classList.add(`is-${kind}`);
  el.statusText.textContent = text;
}

function setHint(text) {
  el.sessionHint.textContent = text;
}

function showError(message) {
  el.errorText.textContent = message;
  el.errorBox.hidden = false;
}

function hideError() {
  el.errorBox.hidden = true;
  el.errorText.textContent = "";
}

function languageName(code) {
  if (code === "auto") return "Auto-detect";
  const item = state.meta.languages.find((entry) => entry.code === code);
  return item ? item.name : String(code).toUpperCase();
}

function formatClock(seconds) {
  const value = Math.max(0, Number(seconds) || 0);
  const minutes = Math.floor(value / 60);
  const rest = value % 60;
  return `${String(minutes).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}

function prefersReducedMotion() {
  return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/* ------------------------------------------------------------------- meta */

function buildLanguages() {
  const auto = document.createElement("option");
  auto.value = "auto";
  auto.textContent = "Auto-detect";
  const options = state.meta.languages.map((item) => {
    const option = document.createElement("option");
    option.value = item.code;
    option.textContent = `${item.name} · ${item.code}`;
    return option;
  });
  el.language.replaceChildren(auto, ...options);
  if (state.language !== "auto" && !state.meta.languages.some((item) => item.code === state.language)) {
    state.language = "auto";
  }
  el.language.value = state.language;
  syncLanguageUI();
}

function syncLanguageUI() {
  el.languageHint.textContent = state.language === "auto"
    ? "Whisper detects the spoken language from each phrase."
    : `Force ${languageName(state.language)} for every phrase.`;
}

function syncTaskUI() {
  for (const button of el.taskGroup.querySelectorAll("button")) {
    const active = button.dataset.task === state.task;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
  el.taskHint.textContent = state.task === "translate"
    ? "Translate every phrase into English."
    : "Write speech in its own language.";
}

function sanitizeSelection() {
  const tasks = state.meta.tasks.map((item) => item.id || item);
  if (!tasks.includes(state.task)) state.task = "transcribe";
  syncTaskUI();
  el.partials.checked = Boolean(state.partials);
}

function rebuildMetaUI() {
  sanitizeSelection();
  buildLanguages();
  const label = shortModel(state.meta.model || state.health?.model);
  el.modelLabel.textContent = label;
  el.modelFooter.textContent = label;
}

function shortModel(id) {
  const value = String(id || "whisper-large-v3-turbo");
  const parts = value.split("/");
  return parts[parts.length - 1] || value;
}

async function connect() {
  clearTimeout(state.pollTimer);
  if (state.healthAbort) state.healthAbort.abort();
  state.healthAbort = new AbortController();
  const base = state.apiBase;
  const signal = state.healthAbort.signal;

  setStatus("loading", "Connecting…");
  state.ready = false;
  el.recordBtn.disabled = true;

  try {
    const response = await fetch(`${base}/api/health`, { cache: "no-store", signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const health = await response.json();
    if (base !== state.apiBase) return;
    state.health = health;

    if (health.state === "ready") {
      await onReady(health);
    } else if (health.state === "error") {
      state.ready = false;
      setStatus("error", "Model error");
      showError(health.error || health.message || "The model failed to load.");
      setHint("Fix the error above, then press Retry.");
      el.retryBtn.hidden = false;
    } else {
      state.ready = false;
      setStatus("loading", health.state === "loading" ? "Loading model…" : "Starting…");
      setHint(health.message || "Preparing the model…");
      el.retryBtn.hidden = true;
      state.pollTimer = setTimeout(connect, 2000);
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    state.ready = false;
    setStatus("offline", "API offline");
    setHint(`Cannot reach the API at ${base}. Start it with ./api.sh or api.bat.`);
    hideError();
    el.retryBtn.hidden = true;
    state.pollTimer = setTimeout(connect, 3000);
  }
}

async function onReady(health) {
  state.ready = true;
  hideError();
  el.retryBtn.hidden = true;
  const device = health.device && health.device !== "auto" ? ` · ${health.device}` : "";
  setStatus("ready", `Ready${device}`);

  try {
    const response = await fetch(`${state.apiBase}/api/meta`, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.meta = await response.json();
    rebuildMetaUI();
    savePrefs();
  } catch (error) {
    console.error("Could not load model metadata", error);
    setHint("The model is ready, but its settings could not be loaded.");
    el.recordBtn.disabled = false;
    return;
  }

  const rate = state.meta.live?.sample_rate || 16000;
  setHint(`Ready. Live audio is sent as ${rate / 1000} kHz PCM.`);
  el.recordBtn.disabled = false;
}

/* ------------------------------------------------------------ transcript */

function updateTranscriptVisibility() {
  const has = state.segments.length > 0;
  el.emptyState.hidden = has || state.recording;
  el.transcriptWrap.hidden = !has;
  el.sessionStats.hidden = !has;
  el.clearBtn.disabled = state.segments.length === 0;
  el.copyBtn.disabled = !state.segments.some((segment) => segment.text);
  el.downloadBtn.disabled = !state.segments.some((segment) => segment.text);
}

function updateStats() {
  el.statSegments.textContent = String(state.segments.length);
  el.statSpeech.textContent = `${state.speechSeconds.toFixed(1)} s`;
  const words = state.segments
    .map((segment) => String(segment.text || "").trim())
    .join(" ")
    .split(/\s+/)
    .filter(Boolean).length;
  el.statWords.textContent = String(words);
}

function appendFinal(event) {
  const text = String(event.text || "").trim();
  if (!text) {
    setHint("That phrase did not produce any text. Try speaking a little longer.");
    updateTranscriptVisibility();
    return;
  }

  state.segments.push({
    segment: event.segment ?? state.segments.length + 1,
    text,
    start: event.start ?? 0,
    end: event.end ?? 0,
    duration: event.duration ?? 0,
    processing: event.processing_seconds ?? 0,
    speech: event.speech_seconds ?? event.duration ?? 0,
  });
  state.speechSeconds = state.segments.reduce((sum, segment) => sum + Number(segment.speech || 0), 0);
  hidePartial();
  renderSegments();
  updateStats();
  updateTranscriptVisibility();
  setHint(`Phrase ${state.segments.length} finalized in ${Number(event.processing_seconds || 0).toFixed(1)} s.`);
}

function renderSegments() {
  el.segments.replaceChildren(...state.segments.map((segment) => {
    const item = document.createElement("li");
    item.className = "segment";

    const meta = document.createElement("div");
    meta.className = "segment-meta";
    const kind = document.createElement("span");
    kind.className = "segment-kind";
    kind.textContent = `#${segment.segment}`;
    const time = document.createElement("span");
    time.textContent = `${formatClock(segment.start)} → ${formatClock(segment.end)} · ${Number(segment.processing || 0).toFixed(1)} s`;
    meta.append(kind, time);

    const text = document.createElement("p");
    text.className = "segment-text";
    text.textContent = segment.text;
    item.append(meta, text);
    return item;
  }));
  el.transcriptWrap.scrollTop = el.transcriptWrap.scrollHeight;
}

function showPartial(event) {
  const text = String(event.text || "").trim();
  if (!text) return;
  el.emptyState.hidden = true;
  el.transcriptWrap.hidden = false;
  el.partialRow.hidden = false;
  el.partialText.textContent = text;
  el.transcriptWrap.scrollTop = el.transcriptWrap.scrollHeight;
}

function hidePartial() {
  el.partialRow.hidden = true;
  el.partialText.textContent = "";
}

function clearTranscript() {
  state.segments = [];
  state.speechSeconds = 0;
  hidePartial();
  renderSegments();
  updateStats();
  updateTranscriptVisibility();
}

/* ------------------------------------------------------- microphone + PCM */

function floatToPcm16(input) {
  const output = new Int16Array(input.length);
  for (let index = 0; index < input.length; index += 1) {
    const sample = Math.max(-1, Math.min(1, Number(input[index]) || 0));
    output[index] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return output;
}

function websocketUrl() {
  return state.apiBase.replace(/^http/i, "ws") + "/ws/transcribe"
    + `?language=${encodeURIComponent(state.language)}`
    + `&task=${encodeURIComponent(state.task)}`
    + `&partials=${state.partials ? "1" : "0"}`
    + `&sample_rate=${state.audioContext ? Math.round(state.audioContext.sampleRate) : 16000}`;
}

function handleSocketMessage(message) {
  let event;
  try {
    event = JSON.parse(message.data);
  } catch {
    return;
  }

  if (event.type === "partial") {
    showPartial(event);
  } else if (event.type === "final") {
    appendFinal(event);
  } else if (event.type === "status") {
    if (event.state === "speech") setHint("Speech detected…");
    else if (event.state === "processing") setHint("Finalizing the last phrase…");
    else if (event.state === "listening") setHint("Listening for speech.");
    else if (event.state === "stopped") {
      setHint("Stopped.");
      finishRecording();
    }
  } else if (event.type === "error") {
    if (event.code === "model-not-ready") {
      state.ready = false;
      setStatus("loading", "Model loading");
      connect();
    }
    showError(event.message || "The live connection reported an error.");
    if (event.fatal) finishRecording();
  }
}

function closeSocket() {
  if (state.socket) {
    state.socket.onopen = null;
    state.socket.onmessage = null;
    state.socket.onerror = null;
    state.socket.onclose = null;
    try { state.socket.close(); } catch { /* already closed */ }
    state.socket = null;
  }
}

async function setupAudioCapture() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("This browser does not expose microphone capture.");
  }

  state.stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });

  try {
    state.audioContext = new AudioContext({ sampleRate: 16000 });
  } catch {
    state.audioContext = new AudioContext();
  }
  await state.audioContext.resume();

  state.source = state.audioContext.createMediaStreamSource(state.stream);
  state.analyser = state.audioContext.createAnalyser();
  state.analyser.fftSize = 1024;
  state.source.connect(state.analyser);

  const sendSamples = (samples) => {
    if (!state.socket || state.socket.readyState !== WebSocket.OPEN || !samples.length) return;
    state.socket.send(floatToPcm16(samples).buffer);
  };

  if (state.audioContext.audioWorklet) {
    const workletSource = `
      class PCMProcessor extends AudioWorkletProcessor {
        process(inputs) {
          const input = inputs[0] && inputs[0][0];
          if (input && input.length) this.port.postMessage(input.slice(0));
          return true;
        }
      }
      registerProcessor("pcm-collector", PCMProcessor);
    `;
    const url = URL.createObjectURL(new Blob([workletSource], { type: "application/javascript" }));
    await state.audioContext.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    state.worklet = new AudioWorkletNode(state.audioContext, "pcm-collector");
    state.worklet.port.onmessage = (event) => sendSamples(event.data);
    state.source.connect(state.worklet);
    state.sink = state.audioContext.createGain();
    state.sink.gain.value = 0;
    state.worklet.connect(state.sink);
    state.sink.connect(state.audioContext.destination);
  } else {
    state.processor = state.audioContext.createScriptProcessor(4096, 1, 1);
    state.processor.onaudioprocess = (event) => {
      sendSamples(event.inputBuffer.getChannelData(0));
    };
    state.source.connect(state.processor);
    state.sink = state.audioContext.createGain();
    state.sink.gain.value = 0;
    state.processor.connect(state.sink);
    state.sink.connect(state.audioContext.destination);
  }

  drawWaveform();
}

function stopAudioCapture() {
  if (state.animation) {
    cancelAnimationFrame(state.animation);
    state.animation = null;
  }
  if (state.worklet) {
    state.worklet.port.onmessage = null;
    try { state.worklet.disconnect(); } catch { /* node already stopped */ }
    state.worklet = null;
  }
  if (state.processor) {
    state.processor.onaudioprocess = null;
    try { state.processor.disconnect(); } catch { /* node already stopped */ }
    state.processor = null;
  }
  if (state.source) {
    try { state.source.disconnect(); } catch { /* node already stopped */ }
    state.source = null;
  }
  if (state.sink) {
    try { state.sink.disconnect(); } catch { /* node already stopped */ }
    state.sink = null;
  }
  if (state.stream) {
    for (const track of state.stream.getTracks()) track.stop();
    state.stream = null;
  }
  if (state.audioContext) {
    const context = state.audioContext;
    state.audioContext = null;
    context.close().catch(() => { /* closing is best-effort */ });
  }
  drawIdleWaveform();
}

function drawIdleWaveform() {
  const canvas = el.waveform;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = "rgba(147,176,167,.28)";
  const barWidth = 3;
  const gap = 5;
  for (let x = 14; x < canvas.width - 14; x += barWidth + gap) {
    const height = 4;
    context.fillRect(x, canvas.height / 2 - height / 2, barWidth, height);
  }
  el.levelLabel.textContent = state.recording ? "Input listening" : "Input idle";
}

function drawWaveform() {
  const canvas = el.waveform;
  const context = canvas.getContext("2d");
  const bins = new Uint8Array(state.analyser.frequencyBinCount);
  const bars = Math.floor((canvas.width - 28) / 8);
  const step = Math.max(1, Math.floor(bins.length / bars));

  const render = () => {
    if (!state.analyser) return;
    state.analyser.getByteFrequencyData(bins);
    context.clearRect(0, 0, canvas.width, canvas.height);
    const barWidth = 3;
    let peak = 0;

    for (let index = 0; index < bars; index += 1) {
      let value = 0;
      const offset = index * step;
      for (let offsetIndex = 0; offsetIndex < step; offsetIndex += 1) {
        value = Math.max(value, bins[offset + offsetIndex] || 0);
      }
      peak = Math.max(peak, value);
      const scaled = value / 255;
      const height = Math.max(3, scaled * (canvas.height - 34));
      const x = 14 + index * (barWidth + 5);
      const gradient = context.createLinearGradient(0, canvas.height / 2 - height / 2, 0, canvas.height / 2 + height / 2);
      gradient.addColorStop(0, "#4fd8dd");
      gradient.addColorStop(1, "#34d399");
      context.fillStyle = gradient;
      context.fillRect(x, canvas.height / 2 - height / 2, barWidth, height);
    }

    const level = peak / 255;
    el.levelLabel.textContent = level > 0.09
      ? `Input active · ${(level * 100).toFixed(0)}%`
      : "Input quiet";
    state.animation = requestAnimationFrame(render);
  };

  if (prefersReducedMotion()) {
    const once = () => {
      if (!state.analyser) return;
      state.analyser.getByteFrequencyData(bins);
      const peak = Math.max(...bins);
      el.levelLabel.textContent = peak > 22 ? "Input active" : "Input quiet";
      state.animation = setTimeout(once, 250);
    };
    once();
  } else {
    render();
  }
}

function startClock() {
  stopClock();
  state.sessionStart = performance.now();
  state.clockTimer = setInterval(() => {
    el.sessionClock.textContent = formatClock((performance.now() - state.sessionStart) / 1000);
  }, 100);
  el.sessionClock.textContent = "00:00.0";
}

function stopClock() {
  if (state.clockTimer) clearInterval(state.clockTimer);
  state.clockTimer = null;
}

function setRecordUI() {
  el.recordBtn.classList.toggle("is-active", state.recording);
  el.recordBtn.setAttribute("aria-pressed", String(state.recording));
  el.recordLabel.textContent = state.recording
    ? (state.stopping ? "Finishing…" : "Stop listening")
    : "Start listening";
  el.recordBtn.classList.toggle("is-busy", state.stopping);
  el.recordBtn.disabled = !state.ready && !state.recording;
  el.language.disabled = state.recording;
  el.taskGroup.querySelectorAll("button").forEach((button) => { button.disabled = state.recording; });
  el.partials.disabled = state.recording;
}

async function startRecording() {
  if (state.recording || !state.ready) return;
  hideError();
  state.stopping = false;
  state.recording = true;
  setRecordUI();
  setHint("Opening the microphone and live connection…");

  const socket = new WebSocket(websocketUrl());
  state.socket = socket;
  socket.binaryType = "arraybuffer";
  socket.onmessage = handleSocketMessage;
  socket.onerror = () => {
    showError("Could not reach the live API. Is api.bat or ./api.sh running?");
  };
  socket.onclose = () => {
    if (state.recording) {
      showError("The live API connection closed.");
      finishRecording();
    }
    state.socket = null;
  };

  try {
    await new Promise((resolve, reject) => {
      if (socket.readyState === WebSocket.OPEN) resolve();
      else {
        socket.onopen = resolve;
        socket.onerror = () => reject(new Error("WebSocket connection failed."));
      }
    });
    await setupAudioCapture();
    state.socket.send(JSON.stringify({ type: "start" }));
    startClock();
    updateTranscriptVisibility();
    setHint("Listening. Whisper will finalize each phrase after a short pause.");
  } catch (error) {
    console.error(error);
    showError(error.message || "Microphone access was denied.");
    stopAudioCapture();
    closeSocket();
    state.recording = false;
    state.stopping = false;
    setRecordUI();
    updateTranscriptVisibility();
    setHint("Microphone is not active.");
  }
}

function requestStop() {
  if (!state.recording || state.stopping) return;
  state.stopping = true;
  setRecordUI();
  setHint("Finishing the last phrase…");
  stopAudioCapture();
  if (state.socket && state.socket.readyState === WebSocket.OPEN) {
    state.socket.send(JSON.stringify({ type: "stop" }));
  } else {
    finishRecording();
  }
  state.finalTimer = setTimeout(() => {
    if (state.stopping) finishRecording();
  }, 30000);
}

function finishRecording() {
  clearTimeout(state.finalTimer);
  state.finalTimer = null;
  state.recording = false;
  state.stopping = false;
  stopClock();
  stopAudioCapture();
  closeSocket();
  setRecordUI();
  updateTranscriptVisibility();
  el.recordBtn.disabled = !state.ready;
}

/* ------------------------------------------------------------- downloads */

function transcriptText() {
  return state.segments.map((segment) => segment.text).join("\n\n") + "\n";
}

async function copyTranscript() {
  const text = transcriptText();
  if (!text.trim()) return;
  try {
    await navigator.clipboard.writeText(text);
    const original = el.copyBtn.textContent;
    el.copyBtn.textContent = "Copied";
    setTimeout(() => { el.copyBtn.textContent = original; }, 1500);
  } catch {
    el.copyBtn.textContent = "Select";
  }
}

function downloadTranscript() {
  const blob = new Blob([transcriptText()], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `live-transcript-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.txt`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

/* -------------------------------------------------------------------- UI */

function updateApiLabels() {
  el.apiDocs.href = `${state.apiBase}/docs`;
  el.apiBaseLabel.textContent = state.apiBase;
}

function setApiStatus(message, kind = "info") {
  el.apiStatus.textContent = message;
  el.apiStatus.dataset.kind = kind;
  el.apiStatus.hidden = false;
}

function clearApiStatus() {
  el.apiStatus.hidden = true;
  el.apiStatus.textContent = "";
  delete el.apiStatus.dataset.kind;
}

function openApiDialog() {
  if (state.recording) {
    setHint("Stop listening before changing the API.");
    return;
  }
  if (state.apiTestAbort) state.apiTestAbort.abort();
  el.apiInput.value = state.apiBase;
  clearApiStatus();
  el.apiDialog.showModal();
  el.apiInput.focus();
  el.apiInput.select();
}

function closeApiDialog() {
  if (state.apiTestAbort) state.apiTestAbort.abort();
  el.apiDialog.close();
}

async function testApiConnection() {
  if (state.apiTestAbort) state.apiTestAbort.abort();
  const controller = new AbortController();
  state.apiTestAbort = controller;
  setApiStatus("Testing connection…");
  try {
    const base = normalizeApiBase(el.apiInput.value);
    const response = await fetch(`${base}/api/health`, {
      cache: "no-store",
      signal: controller.signal,
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const health = await response.json();
    setApiStatus(`Connected · ${health.state} · ${health.model || "model"}`, "ok");
  } catch (error) {
    if (error.name === "AbortError") return;
    setApiStatus(`Could not connect: ${error.message}`, "error");
  }
}

function applyApiBase(event) {
  event.preventDefault();
  try {
    state.apiBase = normalizeApiBase(el.apiInput.value);
    try { localStorage.setItem(API_KEY, state.apiBase); } catch { /* private mode */ }
    closeApiDialog();
    state.ready = false;
    el.recordBtn.disabled = true;
    updateApiLabels();
    hideError();
    setHint("Connecting to the API…");
    connect();
  } catch (error) {
    setApiStatus(error.message, "error");
  }
}

function wireEvents() {
  el.recordBtn.addEventListener("click", () => {
    if (state.recording) requestStop();
    else startRecording();
  });

  el.clearBtn.addEventListener("click", clearTranscript);
  el.copyBtn.addEventListener("click", copyTranscript);
  el.downloadBtn.addEventListener("click", downloadTranscript);
  el.retryBtn.addEventListener("click", connect);
  el.apiConfig.addEventListener("click", openApiDialog);
  el.apiForm.addEventListener("submit", applyApiBase);
  el.apiClose.addEventListener("click", closeApiDialog);
  el.useLocalApi.addEventListener("click", () => {
    el.apiInput.value = defaultApiBase();
    clearApiStatus();
    el.apiInput.focus();
  });
  el.testApi.addEventListener("click", testApiConnection);
  el.apiInput.addEventListener("input", clearApiStatus);
  el.apiDialog.addEventListener("click", (event) => {
    if (event.target === el.apiDialog) closeApiDialog();
  });

  el.language.addEventListener("change", () => {
    state.language = el.language.value;
    syncLanguageUI();
    savePrefs();
  });

  for (const button of el.taskGroup.querySelectorAll("button")) {
    button.addEventListener("click", () => {
      if (state.recording) return;
      state.task = button.dataset.task;
      syncTaskUI();
      savePrefs();
    });
  }

  el.partials.addEventListener("change", () => {
    state.partials = el.partials.checked;
    savePrefs();
  });

  window.addEventListener("beforeunload", () => {
    if (state.recording) requestStop();
  });
}

function init() {
  const prefs = loadPrefs();
  state.language = prefs.language || "auto";
  state.task = prefs.task || "transcribe";
  state.partials = prefs.partials === true;
  el.partials.checked = state.partials;
  syncTaskUI();
  syncLanguageUI();
  updateApiLabels();
  wireEvents();
  drawIdleWaveform();
  updateTranscriptVisibility();
  connect();
}

init();
