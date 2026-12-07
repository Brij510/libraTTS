/* Libra TTS local studio — all client logic, no build step. */
"use strict";

const FALLBACK_META = {
  voices: ["nina", "sofia", "aliya", "maya", "omar", "jon", "bob", "sam"],
  default_voice: "nina",
  languages: [
    { code: "en", name: "English" },
    { code: "zh", name: "Chinese" },
    { code: "ja", name: "Japanese" },
    { code: "ko", name: "Korean" },
    { code: "de", name: "German" },
    { code: "fr", name: "French" },
    { code: "es", name: "Spanish" },
    { code: "it", name: "Italian" },
    { code: "pt", name: "Portuguese" },
    { code: "ru", name: "Russian" },
    { code: "ar", name: "Arabic" },
    { code: "hi", name: "Hindi" },
    { code: "pa", name: "Punjabi" },
    { code: "bn", name: "Bengali" },
    { code: "ur", name: "Urdu" },
    { code: "id", name: "Indonesian" },
  ],
  styles: [
    "warm", "cheerful", "excited", "sad", "frightened", "calm",
    "serious", "wry", "tender", "whispering", "dramatic", "documentary",
  ],
  paces: ["slow", "fast"],
  tags: ["<laugh>", "<sigh>"],
  sample_rate: 24000,
  backend: "onnx",
  text_limit: 2000,
};

const MIXED_EXAMPLE =
  "Okay, you won't believe what just happened! <laugh> आज सुबह मैंने अपनी पहली नौकरी की चिट्ठी खोली, "
  + "और मेरे हाथ काँप रहे थे। I read it three times, just to be sure. <short pause> "
  + "उन्होंने मुझे चुन लिया, सच में चुन लिया! I'm so happy right now. मैं शब्दों में बता ही नहीं सकता।";

const EXAMPLES = [
  {
    label: "Warm welcome",
    text: "Hello from Libra. I can read your writing aloud, keep a secret, and switch languages mid-sentence. ¿Qué tal?",
    voice: "nina", style: "warm", pace: "", lang: "auto",
  },
  {
    label: "Code-switch",
    text: MIXED_EXAMPLE,
    voice: "aliya", style: "cheerful", pace: "", lang: "auto",
  },
  {
    label: "Whispered secret",
    text: "Come closer. I have something to tell you, and no one else needs to hear it.",
    voice: "nina", style: "whispering", pace: "slow", lang: "en",
  },
  {
    label: "Wry aside",
    text: "Oh, brilliant. Another meeting that could have been an email.",
    voice: "jon", style: "wry", pace: "", lang: "en",
  },
  {
    label: "Polyglot",
    text: "Good morning. おはようございます。Bonjour. Guten Morgen. ¡Buenos días!",
    voice: "nina", style: "", pace: "", lang: "auto",
  },
  {
    label: "Dramatic",
    text: "The city was quiet that night — too quiet. Somewhere below, a door closed.",
    voice: "omar", style: "dramatic", pace: "slow", lang: "en",
  },
];

const HISTORY_LIMIT = 12;
const PREFS_KEY = "libra.prefs.v1";
const API_KEY = "libra.api.base";
const API_PORT = 8000;

const PLAY_ICON = '<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M8 5.2v13.6a1 1 0 001.53.85l10.5-6.8a1 1 0 000-1.7L9.53 4.35A1 1 0 008 5.2z"/></svg>';
const DOWNLOAD_ICON = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" aria-hidden="true"><path d="M12 4v10m0 0l-3.5-3.5M12 14l3.5-3.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17.5v1A1.5 1.5 0 006.5 20h11a1.5 1.5 0 001.5-1.5v-1" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';

const $ = (id) => document.getElementById(id);

const el = {
  form: $("ttsForm"),
  text: $("text"),
  charCount: $("charCount"),
  examples: $("examples"),
  tagBar: $("tagBar"),
  tagChips: $("tagChips"),
  temperature: $("temperature"),
  temperatureValue: $("temperatureValue"),
  gap: $("gap"),
  gapValue: $("gapValue"),
  seed: $("seed"),
  randomSeed: $("randomSeed"),
  randomVoice: $("randomVoice"),
  voiceGrid: $("voiceGrid"),
  lang: $("lang"),
  langHint: $("langHint"),
  styleChips: $("styleChips"),
  paceGroup: $("paceGroup"),
  paceHint: $("paceHint"),
  generateBtn: $("generateBtn"),
  generateLabel: document.querySelector("#generateBtn .btn-label"),
  genHint: $("genHint"),
  statusPill: $("statusPill"),
  statusText: $("statusText"),
  retryBtn: $("retryBtn"),
  apiDocs: $("apiDocs"),
  downloadLink: $("downloadLink"),
  emptyState: $("emptyState"),
  loadingState: $("loadingState"),
  loadingText: $("loadingText"),
  playerWrap: $("playerWrap"),
  nowMeta: $("nowMeta"),
  player: $("player"),
  errorBox: $("errorBox"),
  errorText: $("errorText"),
  historySection: $("historySection"),
  historyList: $("historyList"),
  clearHistory: $("clearHistory"),
  backendLabel: $("backendLabel"),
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
  guideBtn: $("guideBtn"),
  guideOverlay: $("guideOverlay"),
  guideClose: $("guideClose"),
  guideText: $("guideText"),
  guideHint: $("guideHint"),
  copyPrompt: $("copyPrompt"),
  saveGuide: $("saveGuide"),
};

const state = {
  apiBase: resolveApiBase(),
  meta: FALLBACK_META,
  health: null,
  ready: false,
  generating: false,
  voice: FALLBACK_META.default_voice,
  style: "",
  pace: "",
  lang: "auto",
  pollTimer: null,
  healthAbort: null,
  currentUrl: null,
  currentFilename: "",
  history: [],
  guideText: "",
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
      voice: state.voice,
      style: state.style,
      pace: state.pace,
      lang: state.lang,
      seed: Number(el.seed.value) || 0,
      temperature: Number(el.temperature.value),
      gap: Number(el.gap.value),
      draft: el.text.value,
    }));
  } catch {
    /* private mode / quota: preferences are a nicety, not a requirement */
  }
}

function cap(value) {
  if (!value) return "";
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function languageName(code) {
  if (code === "auto") return "auto language";
  const language = state.meta.languages.find((item) => item.code === code);
  return language ? cap(language.name) : code;
}

function styleLabel(style, pace) {
  if (!style) return "natural";
  return cap(style) + (pace ? ` · ${pace}` : "");
}

function truncate(text, length) {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > length ? `${flat.slice(0, length - 1)}…` : flat;
}

/* ------------------------------------------------------------------ status */

function setStatus(kind, text) {
  el.statusPill.classList.remove("is-loading", "is-ready", "is-error", "is-offline");
  el.statusPill.classList.add(`is-${kind}`);
  el.statusText.textContent = text;
}

function setHint(text) {
  el.genHint.textContent = text;
}

function showError(message) {
  el.errorText.textContent = message;
  el.errorBox.hidden = false;
}

function hideError() {
  el.errorBox.hidden = true;
  el.errorText.textContent = "";
}

function refreshGenerateState() {
  el.generateBtn.disabled = !state.ready || state.generating;
  el.generateBtn.classList.toggle("is-busy", state.generating);
  el.generateBtn.setAttribute("aria-busy", String(state.generating));
  el.generateLabel.textContent = state.generating ? "Generating…" : "Generate speech";
}

/* -------------------------------------------------------------------- meta */

function sanitizeSelection() {
  const meta = state.meta;
  if (!meta.voices.includes(state.voice)) {
    state.voice = meta.default_voice || meta.voices[0] || "nina";
  }
  if (state.style && !meta.styles.includes(state.style)) state.style = "";
  if (state.pace && !meta.paces.includes(state.pace)) state.pace = "";
  if (!state.style) state.pace = "";
  if (state.lang !== "auto" && !meta.languages.some((item) => item.code === state.lang)) {
    state.lang = "auto";
  }
}

function buildVoices() {
  el.voiceGrid.replaceChildren(...state.meta.voices.map((voice) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "voice-chip";
    button.textContent = voice;
    button.dataset.voice = voice;
    button.setAttribute("aria-pressed", String(voice === state.voice));
    button.classList.toggle("is-active", voice === state.voice);
    button.title = `Voice: ${cap(voice)}`;
    button.addEventListener("click", () => {
      state.voice = voice;
      syncVoiceUI();
      savePrefs();
    });
    return button;
  }));
}

function buildStyles() {
  const chips = [["", "None"], ...state.meta.styles.map((style) => [style, cap(style)])];
  el.styleChips.replaceChildren(...chips.map(([value, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "style-chip";
    button.textContent = label;
    button.dataset.style = value;
    button.setAttribute("aria-pressed", String(value === state.style));
    button.classList.toggle("is-active", value === state.style);
    button.addEventListener("click", () => {
      state.style = value;
      if (!value) state.pace = "";
      syncStyleUI();
      syncPaceUI();
      savePrefs();
    });
    return button;
  }));
}

function syncLangUI() {
  const mixed = state.lang !== "auto";
  el.langHint.textContent = mixed
    ? "This language is forced on every sentence. To mix languages in one script, switch back to Auto-detect."
    : "One script can mix languages; auto detects per sentence, each with its own accent.";
  el.langHint.classList.toggle("is-warning", mixed);
}

function buildLanguages() {
  const items = [{ code: "auto", name: "Auto-detect each sentence" }, ...state.meta.languages];
  el.lang.replaceChildren(...items.map(({ code, name }) => {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = code === "auto" ? name : `${cap(name)} (${code})`;
    return option;
  }));
  el.lang.value = state.lang;
  syncLangUI();
}

function buildTags() {
  const tags = state.meta.tags || [];
  el.tagBar.hidden = tags.length === 0;
  el.tagChips.replaceChildren(...tags.map((tag) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tag-chip";
    button.textContent = tag;
    button.title = `Insert ${tag} at the cursor`;
    button.addEventListener("click", () => insertAtCursor(tag));
    return button;
  }));
}

function syncVoiceUI() {
  for (const button of el.voiceGrid.querySelectorAll(".voice-chip")) {
    const active = button.dataset.voice === state.voice;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
}

function syncStyleUI() {
  for (const button of el.styleChips.querySelectorAll(".style-chip")) {
    const active = button.dataset.style === state.style;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
}

function syncPaceUI() {
  const locked = !state.style;
  for (const button of el.paceGroup.querySelectorAll("button")) {
    const active = button.dataset.pace === state.pace;
    button.classList.toggle("is-active", active);
    button.disabled = locked && button.dataset.pace !== "";
    button.setAttribute("aria-pressed", String(active));
  }
  el.paceHint.textContent = locked
    ? "Pick a style to unlock pace."
    : "Pace is applied together with the selected style.";
}

function updateCount() {
  const limit = state.meta.text_limit || 2000;
  const length = el.text.value.length;
  el.charCount.textContent = `${length} / ${limit}`;
  el.charCount.classList.toggle("is-over", length > limit);
}

function rebuildUI() {
  sanitizeSelection();
  el.text.maxLength = state.meta.text_limit || 2000;
  buildVoices();
  buildStyles();
  buildLanguages();
  buildTags();
  syncPaceUI();
  updateCount();
  el.backendLabel.textContent = state.meta.backend === "onnx"
    ? "ONNX Runtime"
    : cap(state.meta.backend || "onnx");
}

function buildExamples() {
  el.examples.replaceChildren(...EXAMPLES.map((example) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "example-chip";
    button.textContent = example.label;
    button.addEventListener("click", () => {
      el.text.value = example.text;
      if (state.meta.voices.includes(example.voice)) state.voice = example.voice;
      state.style = state.meta.styles.includes(example.style) ? example.style : "";
      state.pace = state.style && state.meta.paces.includes(example.pace) ? example.pace : "";
      state.lang = example.lang === "auto" || state.meta.languages.some((item) => item.code === example.lang)
        ? example.lang
        : "auto";
      syncVoiceUI();
      syncStyleUI();
      el.lang.value = state.lang;
      syncLangUI();
      syncPaceUI();
      updateCount();
      savePrefs();
      el.text.focus();
      el.text.setSelectionRange(el.text.value.length, el.text.value.length);
    });
    return button;
  }));
}

/* --------------------------------------------------------------- API calls */

async function connect() {
  clearTimeout(state.pollTimer);
  if (state.healthAbort) state.healthAbort.abort();
  state.healthAbort = new AbortController();
  const base = state.apiBase;
  const signal = state.healthAbort.signal;

  setStatus("loading", "Connecting…");
  state.ready = false;
  refreshGenerateState();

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
      setHint("Fix the error above, then retry.");
      el.retryBtn.hidden = false;
      refreshGenerateState();
    } else {
      state.ready = false;
      setStatus("loading", health.state === "loading" ? "Loading model…" : "Starting…");
      setHint(health.message || "Preparing the model…");
      el.retryBtn.hidden = true;
      refreshGenerateState();
      state.pollTimer = setTimeout(connect, 2000);
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    state.ready = false;
    setStatus("offline", "API offline");
    setHint(`Cannot reach the API at ${base}. Start it with ./api.sh.`);
    hideError();
    el.retryBtn.hidden = true;
    refreshGenerateState();
    state.pollTimer = setTimeout(connect, 3000);
  }
}

async function onReady(health) {
  state.ready = true;
  hideError();
  el.retryBtn.hidden = true;
  setStatus("ready", `Ready · ${String(health.backend || "onnx").toUpperCase()}`);

  try {
    const response = await fetch(`${state.apiBase}/api/meta`, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.meta = await response.json();
    rebuildUI();
    savePrefs();
  } catch (error) {
    console.error("Could not load model metadata", error);
    setHint("Model is ready, but its settings could not be loaded.");
    refreshGenerateState();
    return;
  }

  const rate = state.meta.sample_rate ? `${(state.meta.sample_rate / 1000).toFixed(0)} kHz` : "24 kHz";
  setHint(`Ready · ${state.meta.backend ? String(state.meta.backend).toUpperCase() : "ONNX"} · ${rate}`);
  refreshGenerateState();
}

async function readError(response) {
  let message = `Request failed with HTTP ${response.status}.`;
  try {
    const data = await response.json();
    if (typeof data.detail === "string") {
      message = data.detail;
    } else if (Array.isArray(data.detail)) {
      message = data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
    }
  } catch {
    /* not JSON */
  }
  return message;
}

/* ---------------------------------------------------------------- generate */

async function generate(event) {
  event.preventDefault();
  if (!state.ready || state.generating) return;

  const text = el.text.value.trim();
  if (!text) {
    setHint("Write a script first.");
    el.text.focus();
    return;
  }
  const limit = state.meta.text_limit || 2000;
  if (text.length > limit) {
    setHint(`The script is too long (${text.length} / ${limit} characters).`);
    return;
  }

  state.generating = true;
  refreshGenerateState();
  hideError();
  savePrefs();
  el.player.pause();

  el.emptyState.hidden = true;
  el.playerWrap.hidden = true;
  el.loadingState.hidden = false;
  el.downloadLink.hidden = true;

  const startedAt = performance.now();
  el.loadingText.textContent = "Warming up the voice…";
  const ticker = setInterval(() => {
    const seconds = (performance.now() - startedAt) / 1000;
    el.loadingText.textContent = seconds < 2
      ? "Warming up the voice…"
      : `Generating speech… ${seconds.toFixed(0)} s`;
  }, 250);

  const payload = {
    text,
    voice: state.voice,
    lang: state.lang,
    style: state.style || null,
    pace: state.style ? (state.pace || null) : null,
    seed: Math.max(0, Math.min(2147483647, Number(el.seed.value) || 0)),
    temperature: Number(el.temperature.value),
    gap: Number(el.gap.value),
  };
  setHint("Generating locally…");

  let resultVisible = false;
  try {
    const response = await fetch(`${state.apiBase}/api/synthesize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(await readError(response));

    const blob = await response.blob();
    const audioSeconds = Number(response.headers.get("X-Audio-Seconds") || 0);
    const generationSeconds = Number(response.headers.get("X-Generation-Seconds") || 0);
    const backend = response.headers.get("X-Backend") || state.meta.backend || "onnx";
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = /filename="([^"]+)"/.exec(disposition);
    const filename = match ? match[1] : `libra-${state.voice}.wav`;

    displayResult(blob, {
      filename,
      text,
      voice: state.voice,
      style: state.style,
      pace: state.pace,
      lang: state.lang,
      audioSeconds,
      generationSeconds,
      backend,
    });
    resultVisible = true;
    setHint(
      `Done — ${formatDuration(audioSeconds)} of audio in ${generationSeconds.toFixed(1)} s on ${String(backend).toUpperCase()}.`,
    );
  } catch (error) {
    console.error(error);
    const message = error.message || "Generation failed.";
    showError(message);
    setHint("Generation failed. Check the message above and try again.");
    el.emptyState.hidden = Boolean(state.currentUrl);
    el.playerWrap.hidden = !state.currentUrl;
    el.downloadLink.hidden = !state.currentUrl;
  } finally {
    clearInterval(ticker);
    state.generating = false;
    el.loadingState.hidden = true;
    if (!resultVisible && !state.currentUrl) el.emptyState.hidden = false;
    refreshGenerateState();
  }
}

function displayResult(blob, info) {
  const url = URL.createObjectURL(blob);
  state.currentUrl = url;
  state.currentFilename = info.filename;

  el.player.src = url;
  el.player.load();
  el.player.play().catch(() => { /* autoplay may be blocked; controls remain */ });

  el.downloadLink.href = url;
  el.downloadLink.download = info.filename;
  el.downloadLink.hidden = false;

  el.nowMeta.textContent = [
    cap(info.voice),
    styleLabel(info.style, info.pace),
    languageName(info.lang),
    formatDuration(info.audioSeconds),
    `generated in ${info.generationSeconds.toFixed(1)} s on ${String(info.backend).toUpperCase()}`,
  ].join(" · ");

  el.playerWrap.hidden = false;
  el.emptyState.hidden = true;
  el.loadingState.hidden = true;
  el.backendLabel.textContent = String(info.backend).toUpperCase() === "ONNX"
    ? "ONNX Runtime"
    : cap(info.backend);

  state.history.unshift({ url, ...info, createdAt: Date.now() });
  while (state.history.length > HISTORY_LIMIT) {
    const dropped = state.history.pop();
    if (dropped.url !== state.currentUrl) URL.revokeObjectURL(dropped.url);
  }
  renderHistory();
}

/* ----------------------------------------------------------------- history */

function describeEntry(entry) {
  return [
    cap(entry.voice),
    styleLabel(entry.style, entry.pace),
    formatDuration(entry.audioSeconds),
    `${entry.generationSeconds.toFixed(1)} s generation`,
  ].join(" · ");
}

function renderHistory() {
  el.historySection.hidden = state.history.length === 0;
  el.historyList.replaceChildren(...state.history.map((entry) => {
    const item = document.createElement("li");
    item.className = "history-item";

    const play = document.createElement("button");
    play.type = "button";
    play.className = "history-play";
    play.setAttribute("aria-label", `Play ${entry.filename}`);
    play.innerHTML = PLAY_ICON;
    play.addEventListener("click", () => playEntry(entry));

    const textWrap = document.createElement("div");
    textWrap.className = "history-text";

    const quote = document.createElement("p");
    quote.className = "history-quote";
    quote.textContent = truncate(entry.text, 150) || "Untitled";

    const meta = document.createElement("span");
    meta.className = "history-meta";
    meta.textContent = describeEntry(entry);

    textWrap.append(quote, meta);

    const download = document.createElement("a");
    download.className = "history-download";
    download.href = entry.url;
    download.download = entry.filename;
    download.title = `Download ${entry.filename}`;
    download.setAttribute("aria-label", `Download ${entry.filename}`);
    download.innerHTML = DOWNLOAD_ICON;

    item.append(play, textWrap, download);
    return item;
  }));
}

function playEntry(entry) {
  state.currentUrl = entry.url;
  state.currentFilename = entry.filename;
  el.player.src = entry.url;
  el.player.load();
  el.player.play().catch(() => { /* keep controls usable */ });
  el.nowMeta.textContent = describeEntry(entry) + ` · ${languageName(entry.lang)}`;
  el.downloadLink.href = entry.url;
  el.downloadLink.download = entry.filename;
  el.downloadLink.hidden = false;
  el.playerWrap.hidden = false;
  el.emptyState.hidden = true;
  hideError();
  el.outputCard.scrollIntoView({ behavior: "smooth", block: "center" });
}

function clearHistory() {
  for (const entry of state.history) {
    if (entry.url !== state.currentUrl) URL.revokeObjectURL(entry.url);
  }
  state.history = [];
  renderHistory();
}

/* ------------------------------------------------------------------ misc UI */

function insertAtCursor(token) {
  const start = el.text.selectionStart ?? el.text.value.length;
  const end = el.text.selectionEnd ?? el.text.value.length;
  const before = el.text.value.slice(0, start);
  const after = el.text.value.slice(end);
  const needsLeadingSpace = before.length > 0 && !/\s$/.test(before);
  const needsTrailingSpace = after.length > 0 && !/^\s/.test(after);
  const inserted = `${needsLeadingSpace ? " " : ""}${token}${needsTrailingSpace ? " " : ""}`;
  el.text.value = before + inserted + after;
  const caret = start + inserted.length;
  el.text.setSelectionRange(caret, caret);
  el.text.focus();
  updateCount();
  savePrefs();
}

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
    refreshGenerateState();
    updateApiLabels();
    hideError();
    setHint("Connecting to the API…");
    connect();
  } catch (error) {
    setApiStatus(error.message, "error");
  }
}

/* ------------------------------------------------------------- prompt guide */

const VOICE_NOTES = {
  nina: "warm, versatile narrator — the default; balanced and friendly",
  sofia: "smooth, refined storyteller — calm and composed",
  aliya: "bright, youthful voice — light and clear",
  maya: "soft, gentle speaker — intimate and soothing",
  omar: "rich, resonant male voice — steady and grounded",
  jon: "dry, characterful male voice — good for wit and irony",
  bob: "mature, matter-of-fact male voice — plain and direct",
  sam: "young, energetic male voice — lively and casual",
};

const LANGUAGE_SCRIPTS = {
  en: "Latin letters",
  zh: "Han characters",
  ja: "Kana + Han",
  ko: "Hangul",
  ru: "Cyrillic",
  ar: "Arabic script",
  hi: "Devanagari",
  pa: "Gurmukhi",
  bn: "Bengali",
  ur: "Arabic script (Urdu letters)",
};

const TAG_NOTES = {
  "<laugh>": "a natural laugh",
  "<chuckle>": "a low, amused chuckle",
  "<giggle>": "a light giggle",
  "<snicker>": "a suppressed, mischievous snicker",
  "<sigh>": "an audible sigh",
  "<gasp>": "a sharp gasp of surprise",
  "<breath>": "a soft inhale",
  "<heavy breath>": "a heavy, laboured breath",
  "<exhales>": "a long exhale",
  "<phew>": "a relieved “phew”",
  "<short pause>": "a brief beat of silence",
  "<long pause>": "a dramatic, held pause",
  "<cough>": "a cough",
  "<throat-clearing>": "a throat-clearing sound",
  "<sneeze>": "a sneeze",
  "<yawn>": "a yawn",
  "<sob>": "a single sob",
  "<cry>": "audible crying",
  "<whimper>": "a small whimper",
  "<groan>": "a groan",
  "<tsk>": "a disapproving “tsk”",
  "<shout>": "a sudden shout",
};

const STYLE_NOTES = {
  warm: "warm and gentle — inviting, bedtime-story softness",
  cheerful: "cheerful and upbeat — bright, happy energy",
  excited: "excited and energetic — thrilled, lively",
  sad: "sad and subdued — sorrowful and quiet",
  frightened: "frightened and anxious — nervous, trembling",
  calm: "calm and soothing — relaxed, peaceful, steady",
  serious: "serious and grave — solemn, weighty",
  wry: "wry and amused — dry, playfully ironic",
  tender: "tender and intimate — loving, soft",
  whispering: "whispering — hushed, close to the mic",
  dramatic: "dramatic storytelling — animated, theatrical",
  documentary: "measured documentary narration — clear, factual",
};

function jsonLiteral(value) {
  const text = JSON.stringify(value);
  return text.replace(/</g, "\\u003c").replace(/>/g, "\\u003e");
}

function currentPayload() {
  return {
    text: el.text.value.trim() || "Hello from Libra. It can keep a secret.",
    voice: state.voice,
    lang: state.lang,
    style: state.style || null,
    pace: state.style ? (state.pace || null) : null,
    seed: Math.max(0, Math.min(2147483647, Number(el.seed.value) || 0)),
    temperature: Number(el.temperature.value),
    gap: Number(el.gap.value),
  };
}

function buildGuideText() {
  const meta = state.meta;
  const tags = meta.tags || [];
  const voiceLines = (meta.voices || []).map((voice) => {
    return `  - ${voice}: ${VOICE_NOTES[voice] || "Libra TTS voice"}`;
  }).join("\n");
  const styleLines = (meta.styles || []).map((style) => {
    const pace = style === "whispering" ? "" : "  · pace: slow | fast";
    return `  - ${style}: ${STYLE_NOTES[style] || style}${pace}`;
  }).join("\n");
  const langLine = (meta.languages || []).map((item) => {
    const note = LANGUAGE_SCRIPTS[item.code]
      ? `auto-detected by ${LANGUAGE_SCRIPTS[item.code]}`
      : "needs an explicit lang (Latin script reads as English)";
    return `    ${item.code}  ${item.name} — ${note}`;
  }).join("\n");
  const tagLines = tags.map((tag) => `  - ${tag} — ${TAG_NOTES[tag] || "an inline vocal event"}`).join("\n");
  const payload = currentPayload();
  const apiUrl = `${state.apiBase}/api/synthesize`;

  return `You are writing the perfect text for Libra TTS (a 0.3B multilingual TTS model, 24 kHz output, ${meta.voices ? meta.voices.length : 8} voices).

HOW TO WRITE THE BEST SCRIPT
- Write what should be HEARD, exactly. Spell words phonetically when a pronunciation matters (e.g. "Nye-man" for "Nyman").
- Use normal sentence punctuation — . , ? ! — to shape rhythm. Commas and full stops become natural pauses.
- Keep one emotion or style per request; the model applies a single style to the whole text.
- Insert tags inline where the event should happen: "Wait <gasp> — you're serious?" or "Well <long pause> that explains it."
- Keep paragraphs short; the model reads sentence by sentence and joins them with a gap (default 0.3 s).
- For mixed languages leave lang="auto": it detects each sentence by script. Latin-script languages other than English need an explicit lang.
- Aim for 1–3 sentences per call; long scripts work but take 3–5× real time to generate on CPU.

VOICES (pick one)
${voiceLines}

STYLES (optional; applies to the whole text)
${styleLines}

PACE (only with a style)
  - slow — slower, drawn-out delivery (pairs with warm, calm, sad, dramatic, whispering…)
  - fast — quicker, brisk delivery (pairs with cheerful, excited, serious…)
  - natural — omit pace

LANGUAGES (lang="auto" by default; one script can mix languages)
${langLine || "en zh ja ko de fr es it pt ru ar hi pa bn ur id"}

MIXING LANGUAGES IN ONE SCRIPT — KEEP lang="auto"
  THE RULE: leave lang="auto" (it is the default). Never set lang="en" for a mixed script.
  An explicit lang forces every sentence into that language and the foreign parts come out mispronounced.

  THE ACCENT RULE: each language is spoken in its OWN accent.
  The Hindi sentences are read with Hindi pronunciation, the English sentences with English
  pronunciation, the Chinese with Mandarin, the Japanese with Japanese - the same voice character,
  but each language carries its native accent, vowels and rhythm. It is not one accent reading
  everything, and it is not a translator - the words are spoken exactly as written.

  HOW IT IS ACHIEVED (what the API does with your text)
  1. The script is split into sentences (on . ! ? ... and on the CJK marks 。！？।).
  2. Every sentence is counted by script - Devanagari, Han, Kana, Hangul, Cyrillic, Arabic, Bengali, Gurmukhi.
  3. The sentence is assigned the language of its dominant script; Latin letters = English.
  4. Consecutive sentences in the same language are merged into one run.
  5. Each run is synthesized separately - with its own language id, so it gets its own accent -
     and the runs are joined with the gap (0.3 s by default).
  => The language switch has to happen BETWEEN sentences. One language per sentence.

  WORKED EXAMPLE (paste as it is; leave lang on "auto")
    Okay, you won't believe what just happened! <laugh> आज सुबह मैंने अपनी पहली नौकरी की चिट्ठी खोली, और मेरे हाथ काँप रहे थे। I read it three times, just to be sure. <short pause> उन्होंने मुझे चुन लिया, सच में चुन लिया! I'm so happy right now. मैं शब्दों में बता ही नहीं सकता।
    Detected runs: en -> hi -> en -> hi -> en -> hi
    Read as: English accent, Hindi accent, English accent, Hindi accent, English accent, Hindi accent.

  RULES FOR CLEAN MIXING
  - Switch language at a sentence boundary and close the sentence with . ! ? before switching.
  - Never mix inside one sentence: "आज I got the job." is one sentence and is read as one language - badly.
  - Keep the punctuation - it is what tells the model where the switch is.
  - A tag may sit next to a switch: "<short pause> उन्होंने मुझे चुन लिया" is fine, the tag opens the sentence.
  - CJK (zh/ja) needs no spaces; other scripts get a single space between runs.
  - Latin-script languages (de/fr/es/it/pt/id) cannot be mixed automatically - send those as their own
    request with an explicit lang, or keep the Latin parts in English.
  - Keep the seed fixed while you compare mixes, then change it for variety.
  - With POST /api/stream every sentence is its own chunk, so each language is audible as soon as it is ready.

INLINE TAGS (drop them into the text where the sound belongs)
${tagLines}

RECIPE FOR A GREAT RESULT
1. Decide the emotion first, then pick the style that matches it.
2. Match voice gender/character to the speaker; use "Surprise me" style pickers freely.
3. Write the text to be read aloud, then sprinkle 0–3 tags at the emotional beats.
4. Keep temperature ~0.5 (default) for stability; raise toward 0.8 for more expressive reads, lower toward 0.3 for consistency.
5. Fix the seed when you want to reproduce a take; change it (or randomize) for variety.
6. If a word is mispronounced, respell it phonetically in the text - there is no phoneme markup beyond the tags.
7. If speech runs long or rambles, add a full stop and lower temperature; if it clips, raise max chars or split the script.
8. Mixing languages? Keep lang="auto", switch language only at sentence boundaries, and let each language carry its own accent.

CURRENT SELECTION
  voice=${payload.voice}  lang=${payload.lang}  style=${payload.style || "(none)"}  pace=${payload.pace || "(natural)"}  seed=${payload.seed}  temperature=${payload.temperature}  gap=${payload.gap}

API CALL (curl — copy, paste, run)
curl -X POST ${apiUrl} \\
  -H 'Content-Type: application/json' \\
  -d '${jsonLiteral(payload)}' \\
  --output libra-out.wav

API CALL (Python)
import requests
r = requests.post("${apiUrl}", json=${jsonLiteral(payload)}, timeout=600)
r.raise_for_status()
open("libra-out.wav", "wb").write(r.content)

STREAMING (start playing before the script is finished)
  POST /api/stream  ->  chunked audio/wav: one self-contained WAV chunk per sentence,
                        sent the moment that sentence is synthesized (playback starts after ~1 sentence).
  Body = same fields as /api/synthesize, plus optional "chunk": "sentence" (default) | "utterance".
  "chunk": "sentence" is best for live playback; "utterance" groups like the model natively does.
  Each chunk is a valid WAV file; concatenate the PCM payloads if you need one single file.

  curl -N -X POST ${state.apiBase}/api/stream \\
    -H 'Content-Type: application/json' \\
    -d '${jsonLiteral(payload)}' \\
    --output libra-stream.wav

  Python (play each chunk as it arrives)
  import requests
  r = requests.post("${state.apiBase}/api/stream", json=${jsonLiteral(payload)}, stream=True, timeout=600)
  for chunk in r.iter_content(chunk_size=8192):
      play(chunk)          # each chunk is a complete WAV - decode and play it in order

  JavaScript (play each chunk as it arrives)
  const res = await fetch("${state.apiBase}/api/stream", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
  const reader = res.body.getReader();
  const ctx = new AudioContext();
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    const buffer = await ctx.decodeAudioData(value.buffer);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    source.start();
  }

ENDPOINTS
  GET  /api/health      -> load state: starting | loading | ready | error
  GET  /api/meta        -> voices, languages, styles, paces, tags
  POST /api/synthesize  -> JSON body, returns audio/wav (24 kHz, PCM_16) in one piece
  POST /api/stream      -> JSON body, returns chunked audio/wav (one chunk per sentence)
  POST /api/reload      -> retry a failed model load
  GET  /docs            -> interactive OpenAPI docs`;
}

function openGuide() {
  try {
    state.guideText = buildGuideText();
  } catch (error) {
    console.error("Could not build the prompt guide", error);
    state.guideText = `The prompt guide could not be built: ${error.message}`;
  }
  el.guideText.value = state.guideText;
  el.guideOverlay.hidden = false;
  document.body.style.overflow = "hidden";
  el.copyPrompt.focus();
}

function closeGuide() {
  el.guideOverlay.hidden = true;
  document.body.style.overflow = "";
  if (el.guideBtn) el.guideBtn.focus();
}

function guideIsOpen() {
  return !el.guideOverlay.hidden;
}

async function copyGuide() {
  const text = state.guideText || el.guideText.value;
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
    el.guideText.focus();
    el.guideText.select();
    el.guideText.setSelectionRange(0, text.length);
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
  }

  const hint = el.guideHint;
  const original = hint.textContent;
  if (copied) {
    hint.textContent = "Copied to the clipboard ✓";
    el.copyPrompt.textContent = "Copied ✓";
    setTimeout(() => {
      hint.textContent = original;
      el.copyPrompt.textContent = "Copy prompt";
    }, 1800);
  } else {
    hint.textContent = "Automatic copy is blocked here — the text is selected, press Ctrl+C (⌘C on macOS).";
    el.copyPrompt.textContent = "Select all";
    el.guideText.focus();
    el.guideText.select();
  }
}

function saveGuide() {
  const text = state.guideText || el.guideText.value;
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "libra-tts-prompt-guide.md";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function wireEvents() {
  el.form.addEventListener("submit", generate);

  el.text.addEventListener("input", () => {
    updateCount();
    savePrefs();
  });

  el.text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      el.form.requestSubmit();
    }
  });

  el.lang.addEventListener("change", () => {
    state.lang = el.lang.value;
    syncLangUI();
    savePrefs();
  });

  for (const button of el.paceGroup.querySelectorAll("button")) {
    button.addEventListener("click", () => {
      state.pace = button.dataset.pace || "";
      syncPaceUI();
      savePrefs();
    });
  }

  el.randomVoice.addEventListener("click", () => {
    const choices = state.meta.voices.filter((voice) => voice !== state.voice);
    const pool = choices.length ? choices : state.meta.voices;
    state.voice = pool[Math.floor(Math.random() * pool.length)];
    syncVoiceUI();
    savePrefs();
  });

  el.randomSeed.addEventListener("click", () => {
    el.seed.value = String(Math.floor(Math.random() * 2147483647));
    savePrefs();
  });

  el.seed.addEventListener("change", () => {
    const value = Math.max(0, Math.min(2147483647, Math.floor(Number(el.seed.value) || 0)));
    el.seed.value = String(value);
    savePrefs();
  });

  el.temperature.addEventListener("input", () => {
    el.temperatureValue.textContent = Number(el.temperature.value).toFixed(2);
    savePrefs();
  });

  el.gap.addEventListener("input", () => {
    el.gapValue.textContent = `${Number(el.gap.value).toFixed(2)} s`;
    savePrefs();
  });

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

  el.clearHistory.addEventListener("click", clearHistory);

  if (el.guideBtn && el.guideOverlay && el.guideText) {
    el.guideBtn.addEventListener("click", openGuide);
    el.guideClose.addEventListener("click", closeGuide);
    el.copyPrompt.addEventListener("click", copyGuide);
    el.saveGuide.addEventListener("click", saveGuide);

    el.guideOverlay.addEventListener("click", (event) => {
      if (event.target === el.guideOverlay) closeGuide();
    });

    document.addEventListener("keydown", (event) => {
      if (!guideIsOpen()) return;
      if (event.key === "Escape") {
        event.preventDefault();
        closeGuide();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = el.guideOverlay.querySelectorAll(
        "button, textarea, a[href], input, select, [tabindex]:not([tabindex='-1'])",
      );
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
  }
}

/* -------------------------------------------------------------------- init */

function init() {
  const prefs = loadPrefs();

  if (typeof prefs.draft === "string" && prefs.draft.trim()) el.text.value = prefs.draft;
  if (typeof prefs.voice === "string") state.voice = prefs.voice;
  if (typeof prefs.style === "string") state.style = prefs.style;
  if (typeof prefs.pace === "string") state.pace = prefs.pace;
  if (typeof prefs.lang === "string") state.lang = prefs.lang;

  const seed = Math.max(0, Math.min(2147483647, Math.floor(Number(prefs.seed) || 0)));
  el.seed.value = String(seed);

  if (Number.isFinite(prefs.temperature)) {
    el.temperature.value = String(Math.min(1.2, Math.max(0.1, prefs.temperature)));
  }
  if (Number.isFinite(prefs.gap)) {
    el.gap.value = String(Math.min(1, Math.max(0, prefs.gap)));
  }
  el.temperatureValue.textContent = Number(el.temperature.value).toFixed(2);
  el.gapValue.textContent = `${Number(el.gap.value).toFixed(2)} s`;

  buildExamples();
  rebuildUI();
  wireEvents();
  updateApiLabels();
  updateCount();
  savePrefs();
  connect();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
