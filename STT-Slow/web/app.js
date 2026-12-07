/* Whisper STT local studio - all client logic, no build step. */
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
  { code: "it", name: "Italian" },
  { code: "nl", name: "Dutch" },
  { code: "ar", name: "Arabic" },
  { code: "hi", name: "Hindi" },
  { code: "bn", name: "Bengali" },
  { code: "id", name: "Indonesian" },
  { code: "vi", name: "Vietnamese" },
  { code: "th", name: "Thai" },
  { code: "uk", name: "Ukrainian" },
  { code: "he", name: "Hebrew" },
  { code: "fa", name: "Persian" },
  { code: "ur", name: "Urdu" },
  { code: "ta", name: "Tamil" },
  { code: "te", name: "Telugu" },
  { code: "mr", name: "Marathi" },
  { code: "pa", name: "Punjabi" },
  { code: "gu", name: "Gujarati" },
  { code: "yue", name: "Cantonese" },
];

const FALLBACK_META = {
  model: "openai/whisper-large-v3-turbo",
  parameters: "809M",
  languages: FALLBACK_LANGUAGES,
  tasks: ["transcribe", "translate"],
  timestamp_modes: ["none", "sentence"],
  sample_rate: 16000,
  max_upload_mb: 200,
  chunk_length: 30,
  device: "auto",
  dtype: "auto",
  defaults: { language: "auto", task: "transcribe" },
};

const PREFS_KEY = "stt-slow.prefs.v1";
const API_KEY = "stt-slow.api.base";
const API_PORT = 8010;
const AUDIO_EXT = /\.(wav|flac|ogg|oga|opus|mp3|m4a|aac|wma|aiff|aif|caf|webm|mp4|m4b|amr|3gp)$/i;

const $ = (id) => document.getElementById(id);

const el = {
  form: $("sttForm"),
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

  dropzone: $("dropzone"),
  fileInput: $("fileInput"),
  fileMeta: $("fileMeta"),
  fileCard: $("fileCard"),
  fileName: $("fileName"),
  fileInfo: $("fileInfo"),
  clearFile: $("clearFile"),
  preview: $("preview"),
  fileHint: $("fileHint"),

  language: $("language"),
  languageHint: $("languageHint"),
  taskGroup: $("taskGroup"),
  taskHint: $("taskHint"),
  timestampsGroup: $("timestampsGroup"),
  timestampsHint: $("timestampsHint"),
  chunkLength: $("chunkLength"),

  transcribeBtn: $("transcribeBtn"),
  btnLabel: document.querySelector("#transcribeBtn .btn-label"),
  runState: $("runState"),
  modelLabel: $("modelLabel"),
  deviceLabel: $("deviceLabel"),
  progress: $("progress"),
  progressBar: $("progressBar"),
  progressText: $("progressText"),
  progressPct: $("progressPct"),
  runHint: $("runHint"),
  errorBox: $("errorBox"),
  errorText: $("errorText"),

  resultEmpty: $("resultEmpty"),
  resultWrap: $("resultWrap"),
  resultActions: $("resultActions"),
  langBadge: $("langBadge"),
  resultMetaText: $("resultMetaText"),
  transcriptText: $("transcriptText"),
  segmentsWrap: $("segmentsWrap"),
  segmentsList: $("segmentsList"),
  segmentCount: $("segmentCount"),
  copyBtn: $("copyBtn"),
  srtBtn: $("srtBtn"),
  modelFooter: $("modelFooter"),
};

const state = {
  apiBase: resolveApiBase(),
  meta: FALLBACK_META,
  health: null,
  ready: false,
  busy: false,
  file: null,
  objectUrl: null,
  duration: null,
  result: null,
  lastRequest: null,
  language: "auto",
  task: "transcribe",
  timestamps: "none",
  chunkLength: "30",
  pollTimer: null,
  healthAbort: null,
  xhr: null,
  elapsedTimer: null,
  runStartedAt: 0,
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
  const params = new URLSearchParams(window.location.search);
  const override = params.get("api");
  let base = override || null;
  if (override) {
    try { localStorage.setItem(API_KEY, override); } catch { /* storage may be blocked */ }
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
      timestamps: state.timestamps,
      chunkLength: state.chunkLength,
    }));
  } catch {
    /* preferences are a nicety, not a requirement */
  }
}

function cap(value) {
  if (!value) return "";
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function shortModel(id) {
  const value = String(id || "whisper-large-v3-turbo");
  const parts = value.split("/");
  return parts[parts.length - 1] || value;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  }
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function formatClock(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "—";
  const value = Math.max(0, Number(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const rest = value % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
  }
  return `${minutes}:${rest.toFixed(1).padStart(4, "0")}`;
}

function languageDisplay(code) {
  if (!code || code === "unknown") return "Unknown";
  const hit = state.meta.languages.find((item) => item.code === code);
  return hit ? hit.name : String(code).toUpperCase();
}

function baseFilename() {
  const name = state.file ? state.file.name : "transcript";
  return name.replace(/\.[^.]+$/, "").replace(/[^\w.\- ]+/g, "-").slice(0, 80) || "transcript";
}

function prefersReducedMotion() {
  return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/* ------------------------------------------------------------------ status */

function setStatus(kind, text) {
  el.statusPill.classList.remove("is-loading", "is-ready", "is-error", "is-offline");
  el.statusPill.classList.add(`is-${kind}`);
  el.statusText.textContent = text;
}

function setHint(text) {
  el.runHint.textContent = text;
}

function setFileHint(text, warning = false) {
  el.fileHint.textContent = text;
  el.fileHint.classList.toggle("is-warning", warning);
}

function showError(message) {
  el.errorText.textContent = message;
  el.errorBox.hidden = false;
}

function hideError() {
  el.errorBox.hidden = true;
  el.errorText.textContent = "";
}

function setBusy(value) {
  state.busy = value;
  refreshButton();
}

function refreshButton() {
  const disabled = !state.ready || !state.file || state.busy;
  el.transcribeBtn.disabled = disabled;
  el.transcribeBtn.classList.toggle("is-busy", state.busy);
  el.transcribeBtn.setAttribute("aria-busy", String(state.busy));
  el.btnLabel.textContent = state.busy ? "Transcribing…" : "Transcribe audio";
}

/* --------------------------------------------------------------- selection */

function syncLanguageUI() {
  const forced = state.language !== "auto";
  el.languageHint.textContent = forced
    ? "This language is forced on the whole file. Auto is usually better for short or noisy clips."
    : "Whisper identifies the spoken language from the audio.";
  el.languageHint.classList.toggle("is-warning", forced);
}

function syncTaskUI() {
  for (const button of el.taskGroup.querySelectorAll("button")) {
    const active = button.dataset.task === state.task;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
  el.taskHint.textContent = state.task === "translate"
    ? "Translate the speech into English. The source language is still detected."
    : "Write down what is said, in the spoken language.";
}

function syncTimestampsUI() {
  for (const button of el.timestampsGroup.querySelectorAll("button")) {
    const active = button.dataset.timestamps === state.timestamps;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
  if (state.timestamps === "sentence") {
    el.timestampsHint.textContent = "One timed segment per sentence. Also enables SRT export.";
  } else if (state.timestamps === "word") {
    el.timestampsHint.textContent = "One timed segment per word. Useful for close review; SRT groups words into cues.";
  } else {
    el.timestampsHint.textContent = "Plain text only. Sentence timing also enables SRT export.";
  }
}

function buildLanguages() {
  const auto = document.createElement("option");
  auto.value = "auto";
  auto.textContent = "Auto-detect (Whisper decides)";

  const options = state.meta.languages.map(({ code, name }) => {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = `${name} · ${code}`;
    return option;
  });

  el.language.replaceChildren(auto, ...options);
  if (state.language !== "auto" && !state.meta.languages.some((item) => item.code === state.language)) {
    state.language = "auto";
  }
  el.language.value = state.language;
  syncLanguageUI();
}

function sanitizeSelection() {
  if (!state.meta.tasks.includes(state.task)) state.task = "transcribe";
  if (!state.meta.timestamp_modes.includes(state.timestamps)) state.timestamps = "none";
  if (state.language !== "auto" && !state.meta.languages.some((item) => item.code === state.language)) {
    state.language = "auto";
  }
  const wordButton = el.timestampsGroup.querySelector('[data-timestamps="word"]');
  if (wordButton) wordButton.hidden = !state.meta.timestamp_modes.includes("word");
  const chunkOptions = [...el.chunkLength.options];
  if (!state.chunkLength || !chunkOptions.some((option) => option.value === state.chunkLength)) {
    const serverDefault = String(state.meta.chunk_length ?? "30");
    state.chunkLength = chunkOptions.some((option) => option.value === serverDefault) ? serverDefault : "30";
  }
  el.chunkLength.value = state.chunkLength;
}

function updateRuntimeLabels(health) {
  const source = health || state.health || {};
  const model = state.meta.model || source.model || FALLBACK_META.model;
  const device = source.device || state.meta.device || "auto";
  const dtype = source.dtype || state.meta.dtype || "auto";

  el.modelLabel.textContent = shortModel(model);
  el.modelFooter.textContent = shortModel(model);
  if (device === "auto") {
    el.deviceLabel.textContent = "probing…";
  } else if (dtype && dtype !== "auto") {
    el.deviceLabel.textContent = `${device} · ${dtype}`;
  } else {
    el.deviceLabel.textContent = device;
  }
}

function rebuildMetaUI() {
  sanitizeSelection();
  buildLanguages();
  syncTaskUI();
  syncTimestampsUI();
  updateRuntimeLabels(state.health);
}

/* -------------------------------------------------------------------- meta */

async function connect() {
  clearTimeout(state.pollTimer);
  if (state.healthAbort) state.healthAbort.abort();
  state.healthAbort = new AbortController();
  const base = state.apiBase;
  const signal = state.healthAbort.signal;

  setStatus("loading", "Connecting…");
  state.ready = false;
  refreshButton();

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
      refreshButton();
    } else {
      state.ready = false;
      setStatus("loading", health.state === "loading" ? "Loading model…" : "Starting…");
      setHint(health.message || "Preparing the model…");
      el.retryBtn.hidden = true;
      refreshButton();
      state.pollTimer = setTimeout(connect, 2000);
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    state.ready = false;
    setStatus("offline", "API offline");
    setHint(`Cannot reach the API at ${base}. Start it with ./api.sh or api.bat.`);
    hideError();
    el.retryBtn.hidden = true;
    refreshButton();
    state.pollTimer = setTimeout(connect, 3000);
  }
}

async function onReady(health) {
  state.ready = true;
  hideError();
  el.retryBtn.hidden = true;
  const device = health.device && health.device !== "auto" ? ` · ${health.device}` : "";
  setStatus("ready", `Ready${device}`);
  el.statusPill.title = `${health.model || FALLBACK_META.model} · ${health.device || "auto"} · ${health.dtype || "auto"}`;

  try {
    const response = await fetch(`${state.apiBase}/api/meta`, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.meta = await response.json();
    rebuildMetaUI();
    savePrefs();
  } catch (error) {
    console.error("Could not load model metadata", error);
    updateRuntimeLabels(health);
    setHint("Model is ready, but its settings could not be loaded.");
    refreshButton();
    return;
  }

  updateRuntimeLabels(health);
  setHint(
    state.file
      ? "Ready. Press Transcribe audio to send this file to the model."
      : "Ready. Choose an audio file to begin.",
  );
  refreshButton();
}

/* -------------------------------------------------------------------- files */

function clearSelectedFile() {
  if (state.busy) return;
  if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
  state.objectUrl = null;
  state.file = null;
  state.duration = null;
  el.fileInput.value = "";
  el.preview.pause();
  el.preview.removeAttribute("src");
  el.preview.load();
  el.preview.hidden = true;
  el.fileCard.hidden = true;
  el.dropzone.hidden = false;
  el.fileMeta.textContent = "No file selected";
  setFileHint("Nothing is uploaded until you press Transcribe.");
  refreshButton();
}

function updateFileInfo() {
  if (!state.file) return;
  const parts = [formatBytes(state.file.size)];
  if (Number.isFinite(state.duration)) parts.push(formatDuration(state.duration));
  parts.push(String(state.file.type || "audio").toUpperCase());
  el.fileInfo.textContent = parts.join(" · ");
  el.fileMeta.textContent = `${formatBytes(state.file.size)}${Number.isFinite(state.duration) ? ` · ${formatDuration(state.duration)}` : ""}`;
}

function selectFile(file) {
  if (!file || state.busy) return;

  const looksAudio = file.type.startsWith("audio/") || AUDIO_EXT.test(file.name);
  if (!looksAudio) {
    setFileHint("That does not look like an audio file. Choose WAV, FLAC, OGG, MP3, M4A or similar.", true);
    return;
  }
  if (file.size === 0) {
    setFileHint("That file is empty.", true);
    return;
  }
  const limitMb = Number(state.meta.max_upload_mb) || 200;
  if (file.size > limitMb * 1024 * 1024) {
    setFileHint(`That file is larger than the ${limitMb} MB upload limit.`, true);
    return;
  }

  if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
  state.file = file;
  state.duration = null;
  state.objectUrl = URL.createObjectURL(file);

  el.fileName.textContent = file.name;
  el.fileInfo.textContent = `${formatBytes(file.size)} · reading duration…`;
  el.fileMeta.textContent = formatBytes(file.size);
  el.fileCard.hidden = false;
  el.dropzone.hidden = true;
  el.preview.src = state.objectUrl;
  el.preview.hidden = false;
  el.preview.load();
  setFileHint("Ready. The browser preview is only a local check; the server decodes the file itself.");

  el.preview.onloadedmetadata = () => {
    if (Number.isFinite(el.preview.duration) && el.preview.duration > 0) {
      state.duration = el.preview.duration;
    }
    updateFileInfo();
    if (state.ready) {
      setHint(state.busy ? "Transcribing…" : "Ready. Press Transcribe audio to send this file to the model.");
    }
  };
  el.preview.onerror = () => {
    setFileHint("This browser cannot preview the format, but the server can still decode it. Press Transcribe to try.");
    updateFileInfo();
  };

  updateFileInfo();
  hideError();
  refreshButton();
  if (state.ready) setHint("Ready. Press Transcribe audio to send this file to the model.");
}

/* ------------------------------------------------------------------- upload */

function startRun() {
  if (!state.ready || !state.file || state.busy) return;
  hideError();
  state.result = null;
  el.resultWrap.hidden = true;
  el.resultEmpty.hidden = false;
  el.resultActions.hidden = true;

  setBusy(true);
  el.runState.textContent = "running";
  el.progress.hidden = false;
  el.progress.classList.remove("is-unknown");
  el.progressBar.style.width = "0%";
  el.progressText.textContent = "Uploading…";
  el.progressPct.textContent = "0%";
  setHint("Uploading the file to the local API…");

  const form = new FormData();
  form.append("file", state.file, state.file.name);
  form.append("language", state.language);
  form.append("task", state.task);
  form.append("timestamps", state.timestamps);
  form.append("chunk_length", state.chunkLength);

  state.lastRequest = {
    language: state.language,
    task: state.task,
    timestamps: state.timestamps,
    chunkLength: state.chunkLength,
    filename: state.file.name,
  };

  const xhr = new XMLHttpRequest();
  state.xhr = xhr;
  xhr.open("POST", `${state.apiBase}/api/transcribe`);
  xhr.responseType = "text";
  xhr.timeout = 60 * 60 * 1000;

  xhr.upload.onprogress = (event) => {
    if (!event.lengthComputable) return;
    const percent = Math.min(100, Math.round((event.loaded / event.total) * 100));
    el.progressBar.style.width = `${percent}%`;
    el.progressPct.textContent = `${percent}%`;
    el.progressText.textContent = percent >= 100 ? "Upload complete…" : "Uploading…";
  };

  xhr.upload.onload = () => {
    el.progress.classList.add("is-unknown");
    el.progressBar.style.width = "";
    el.progressPct.textContent = "…";
    setHint("Upload complete. The model is listening now…");
    startElapsed();
  };

  xhr.onload = () => {
    if (xhr.status >= 200 && xhr.status < 300) {
      let data;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        finishRun();
        showError("The API returned a response that could not be read as JSON.");
        setHint("Transcription failed. Check the message above.");
        return;
      }
      finishRun();
      displayResult(data);
      return;
    }

    finishRun();
    const message = readXhrError(xhr);
    showError(message);
    setHint("Transcription failed. Check the message above and try again.");
    el.runState.textContent = "failed";
  };

  xhr.onerror = () => {
    finishRun();
    showError(`Could not reach the API at ${state.apiBase}. Is it running?`);
    setHint("Transcription failed. Check that the API is running.");
    el.runState.textContent = "failed";
  };

  xhr.ontimeout = () => {
    finishRun();
    showError("The request timed out. Very long files can take a long time on CPU.");
    setHint("Transcription timed out.");
    el.runState.textContent = "failed";
  };

  xhr.onabort = () => {
    finishRun();
    setHint("Transcription was cancelled.");
    el.runState.textContent = "idle";
  };

  try {
    xhr.send(form);
  } catch (error) {
    finishRun();
    showError(`Could not start the request: ${error.message}`);
  }
}

function startElapsed() {
  stopElapsed();
  state.runStartedAt = performance.now();
  const tick = () => {
    const seconds = (performance.now() - state.runStartedAt) / 1000;
    const audio = Number.isFinite(state.duration) ? `${formatDuration(state.duration)} of audio · ` : "";
    el.progressText.textContent = `Transcribing ${audio}${seconds.toFixed(0)} s`;
  };
  tick();
  state.elapsedTimer = setInterval(tick, 500);
}

function stopElapsed() {
  if (state.elapsedTimer) clearInterval(state.elapsedTimer);
  state.elapsedTimer = null;
}

function finishRun() {
  stopElapsed();
  state.xhr = null;
  setBusy(false);
  el.progress.hidden = true;
  el.progress.classList.remove("is-unknown");
  el.progressBar.style.width = "0%";
}

function readXhrError(xhr) {
  let message = `Request failed with HTTP ${xhr.status}.`;
  try {
    const data = JSON.parse(xhr.responseText);
    if (typeof data.detail === "string") {
      message = data.detail;
    } else if (Array.isArray(data.detail)) {
      message = data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
    }
  } catch {
    if (xhr.responseText && xhr.responseText.length < 500) message = xhr.responseText;
  }
  return message;
}

/* ------------------------------------------------------------------ results */

function displayResult(data) {
  state.result = data;
  el.runState.textContent = "complete";
  hideError();

  el.resultEmpty.hidden = true;
  el.resultWrap.hidden = false;
  el.resultActions.hidden = false;

  const text = String(data.text || "").trim();
  el.transcriptText.textContent = text || "No speech was detected in this audio.";
  el.transcriptText.classList.toggle("is-empty", !text);

  const code = String(data.language || "unknown");
  el.langBadge.textContent = code === "unknown"
    ? "Unknown language"
    : `${data.language_name || languageDisplay(code)} · ${code}`;

  const parts = [];
  if (Number.isFinite(Number(data.duration_seconds))) parts.push(`${formatDuration(Number(data.duration_seconds))} audio`);
  if (Number.isFinite(Number(data.processing_seconds))) {
    parts.push(`${Number(data.processing_seconds).toFixed(1)} s processing`);
    if (Number(data.duration_seconds) > 0 && Number(data.processing_seconds) > 0) {
      parts.push(`${(Number(data.duration_seconds) / Number(data.processing_seconds)).toFixed(2)}x real time`);
    }
  }
  if (data.device) parts.push(String(data.device));
  if (state.file) parts.push(state.file.name);
  el.resultMetaText.textContent = parts.join(" · ");

  renderSegments(data.segments || []);
  el.srtBtn.hidden = !(data.segments && data.segments.length);

  const duration = Number(data.duration_seconds) || 0;
  const processing = Number(data.processing_seconds) || 0;
  if (text) {
    setHint(`Done — ${formatDuration(duration)} of audio in ${processing.toFixed(1)} s on ${data.device || "this machine"}.`);
  } else {
    setHint("Done, but no speech was detected. Try a clearer or longer recording.");
  }

  updateRuntimeLabels(state.health);
  el.resultWrap.scrollIntoView({
    behavior: prefersReducedMotion() ? "auto" : "smooth",
    block: "start",
  });
}

function renderSegments(segments) {
  const items = segments.filter((segment) => String(segment.text || "").trim() || segment.start !== null);
  el.segmentsWrap.hidden = items.length === 0;
  el.segmentCount.textContent = `${items.length} segment${items.length === 1 ? "" : "s"}`;
  el.segmentsList.replaceChildren();

  for (const segment of items) {
    const item = document.createElement("li");
    const time = document.createElement("span");
    time.className = "segment-time";
    time.textContent = `${formatClock(segment.start)} → ${formatClock(segment.end)}`;

    const content = document.createElement("span");
    content.className = "segment-text";
    content.textContent = String(segment.text || "(silence)");

    let row;
    if (el.preview.src && segment.start !== null && segment.start !== undefined) {
      row = document.createElement("button");
      row.type = "button";
      row.className = "segment";
      row.title = "Play the preview from this point";
      row.addEventListener("click", () => {
        el.preview.currentTime = Math.max(0, Number(segment.start) || 0);
        el.preview.play().catch(() => { /* controls remain available */ });
      });
    } else {
      row = document.createElement("div");
      row.className = "segment";
    }
    row.append(time, content);
    item.append(row);
    el.segmentsList.append(item);
  }
}

/* --------------------------------------------------------------- downloads */

function downloadText(content, type, extension) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `stt-${baseFilename()}.${extension}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function srtTimestamp(value) {
  const safe = Math.max(0, Number(value) || 0);
  const totalMs = Math.round(safe * 1000);
  const hours = Math.floor(totalMs / 3600000);
  const minutes = Math.floor((totalMs % 3600000) / 60000);
  const seconds = Math.floor((totalMs % 60000) / 1000);
  const millis = totalMs % 1000;
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")},${String(millis).padStart(3, "0")}`;
}

function groupWordSegments(segments) {
  const groups = [];
  let current = null;
  for (const segment of segments) {
    const piece = String(segment.text || "").trim();
    if (!piece) continue;
    if (!current) {
      current = { text: piece, start: segment.start, end: segment.end };
    } else {
      const separator = /^[,.;:!?%)\]}]/.test(piece) ? "" : " ";
      current.text += separator + piece;
      if (segment.end !== null && segment.end !== undefined) current.end = segment.end;
    }
    const words = current.text.trim().split(/\s+/).length;
    if (words >= 12 || /[.!?。！？]$/.test(piece)) {
      groups.push(current);
      current = null;
    }
  }
  if (current) groups.push(current);
  return groups;
}

function buildSrt(segments) {
  let cues = segments;
  if (state.lastRequest && state.lastRequest.timestamps === "word") {
    cues = groupWordSegments(segments);
  }
  const lines = [];
  cues.forEach((segment, index) => {
    const start = Number(segment.start) || 0;
    let end = Number(segment.end);
    if (!Number.isFinite(end) || end <= start) end = start + 0.5;
    lines.push(String(index + 1));
    lines.push(`${srtTimestamp(start)} --> ${srtTimestamp(end)}`);
    lines.push(String(segment.text || "").trim());
    lines.push("");
  });
  return lines.join("\n");
}

async function copyTranscript() {
  const text = state.result ? String(state.result.text || "") : "";
  if (!text) return;
  let copied = false;

  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      copied = false;
    }
  }
  if (!copied) {
    const helper = document.createElement("textarea");
    helper.value = text;
    helper.setAttribute("readonly", "");
    helper.style.position = "fixed";
    helper.style.opacity = "0";
    document.body.appendChild(helper);
    helper.select();
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    helper.remove();
  }

  const original = "Copy";
  el.copyBtn.textContent = copied ? "Copied ✓" : "Select text";
  setTimeout(() => { el.copyBtn.textContent = original; }, 1800);
  if (!copied) {
    el.transcriptText.focus();
    const range = document.createRange();
    range.selectNodeContents(el.transcriptText);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
}

function handleDownload(format) {
  if (!state.result) return;
  if (format === "txt") {
    downloadText(`${state.result.text || ""}\n`, "text/plain;charset=utf-8", "txt");
  } else if (format === "json") {
    downloadText(`${JSON.stringify(state.result, null, 2)}\n`, "application/json;charset=utf-8", "json");
  } else if (format === "srt") {
    const segments = state.result.segments || [];
    if (!segments.length) return;
    downloadText(buildSrt(segments), "application/x-subrip;charset=utf-8", "srt");
  }
}

/* -------------------------------------------------------------------- misc */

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
    refreshButton();
    updateApiLabels();
    hideError();
    setHint("Connecting to the API…");
    connect();
  } catch (error) {
    setApiStatus(error.message, "error");
  }
}

function wireEvents() {
  el.form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!state.ready) {
      setHint("The model is not ready yet.");
      return;
    }
    if (!state.file) {
      setHint("Choose an audio file first.");
      el.dropzone.focus();
      return;
    }
    startRun();
  });

  el.dropzone.addEventListener("click", (event) => {
    if (event.target === el.fileInput) return;
    el.fileInput.click();
  });

  el.dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      el.fileInput.click();
    }
  });

  el.fileInput.addEventListener("click", (event) => event.stopPropagation());
  el.fileInput.addEventListener("change", () => {
    const file = el.fileInput.files && el.fileInput.files[0];
    if (file) selectFile(file);
    el.fileInput.value = "";
  });

  el.clearFile.addEventListener("click", (event) => {
    event.stopPropagation();
    clearSelectedFile();
  });

  for (const eventName of ["dragenter", "dragover"]) {
    el.dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (!state.busy) el.dropzone.classList.add("is-over");
    });
  }
  for (const eventName of ["dragleave", "dragend"]) {
    el.dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();
      el.dropzone.classList.remove("is-over");
    });
  }
  el.dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    event.stopPropagation();
    el.dropzone.classList.remove("is-over");
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) selectFile(file);
  });

  // Dropping a file outside the dropzone should not navigate away.
  for (const eventName of ["dragover", "drop"]) {
    document.addEventListener(eventName, (event) => {
      if (event.target !== el.dropzone && !el.dropzone.contains(event.target)) {
        event.preventDefault();
      }
    });
  }

  el.language.addEventListener("change", () => {
    state.language = el.language.value;
    syncLanguageUI();
    savePrefs();
  });

  el.taskGroup.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-task]");
    if (!button) return;
    state.task = button.dataset.task;
    syncTaskUI();
    savePrefs();
  });

  el.timestampsGroup.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-timestamps]");
    if (!button) return;
    state.timestamps = button.dataset.timestamps;
    syncTimestampsUI();
    savePrefs();
  });

  el.chunkLength.addEventListener("change", () => {
    state.chunkLength = el.chunkLength.value;
    savePrefs();
  });

  el.copyBtn.addEventListener("click", copyTranscript);
  for (const button of document.querySelectorAll("[data-download]")) {
    button.addEventListener("click", () => handleDownload(button.dataset.download));
  }

  el.retryBtn.addEventListener("click", async () => {
    el.retryBtn.disabled = true;
    hideError();
    setStatus("loading", "Reloading…");
    setHint("Retrying the model load…");
    try {
      await fetch(`${state.apiBase}/api/reload`, { method: "POST" });
    } catch {
      /* connect() will report the failure */
    }
    el.retryBtn.disabled = false;
    setTimeout(connect, 700);
  });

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

  document.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      if (!state.busy) el.form.requestSubmit();
    }
  });
}

/* -------------------------------------------------------------------- init */

function init() {
  const prefs = loadPrefs();
  if (typeof prefs.language === "string") state.language = prefs.language;
  if (typeof prefs.task === "string") state.task = prefs.task;
  if (typeof prefs.timestamps === "string") state.timestamps = prefs.timestamps;
  if (typeof prefs.chunkLength === "string") state.chunkLength = prefs.chunkLength;
  else state.chunkLength = "";

  buildLanguages();
  rebuildMetaUI();
  wireEvents();
  updateApiLabels();
  updateRuntimeLabels(null);
  refreshButton();
  setFileHint("Nothing is uploaded until you press Transcribe.");
  setHint("Waiting for the model…");
  connect();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
