/* Court Stenographer Assistant — Frontend Controller */

const VERIFY_MARKER_REGEX =
  /\[(?:_{2,}[^\]\r\n]*\]?|VERIFY[^\]\r\n]*\]?|unclear(?::[^\]\r\n]*)?\]?|inaudible\]|crosstalk\]|overlapping speech\]|sic\]|confirm\])/gi;
const MAX_UNDO_STACK = 50;

const LEGACY_DOC_TYPE_MAP = {
  "Daily Order": "ORDER",
  "Daily / Interim Order": "ORDER",
  "Final Judgment": "JUDGMENT",
  Judgment: "JUDGMENT",
  "Notice / Summons": "NOTICE",
  "Official Correspondence": "LETTER",
  "Chambers Letter": "LETTER",
};

const EDITORS = {
  "order-dictation-input": {
    statsId: null,
    undoBtnId: "btn-order-input-undo",
    verifyPillId: null,
  },
  "order-formatted-output": {
    statsId: "order-stats",
    undoBtnId: "btn-order-undo",
    verifyPillId: "order-verify-pill",
  },
  "dictation-textarea": {
    statsId: "dictation-stats",
    undoBtnId: "btn-dictate-undo",
    verifyPillId: null,
  },
  "transcript-formatted-output": {
    statsId: "transcript-stats",
    undoBtnId: "btn-transcript-undo",
    verifyPillId: "transcript-verify-pill",
  },
};

const MIC_DOM = {
  order: {
    btnId: "btn-order-mic",
    labelId: "order-mic-label",
    pauseBtnId: "btn-order-mic-pause",
    pauseLabelId: "order-mic-pause-label",
    statusId: "order-mic-status-text",
    timerId: "order-mic-timer",
    volumeId: "order-volume-fill",
    interimBoxId: "order-interim-preview",
    interimTextId: "order-interim-text",
    textareaId: "order-dictation-input",
  },
  dictation: {
    btnId: "btn-mic-toggle",
    labelId: "mic-btn-label",
    pauseBtnId: "btn-mic-pause",
    pauseLabelId: "mic-pause-label",
    statusId: "mic-status-text",
    timerId: "mic-timer",
    volumeId: "volume-fill",
    interimBoxId: "interim-preview",
    interimTextId: "interim-text",
    textareaId: "dictation-textarea",
  },
};

const undoState = Object.fromEntries(
  Object.keys(EDITORS).map((id) => [
    id,
    { stack: [], lastValue: "", burstActive: false, burstTimer: null },
  ])
);

const state = {
  micSession: 0,
  settings: null,
  cases: [],
  documents: [],
  activeCaseId: "",
  captureMode: "VERBATIM",
  orderDocType: "ORDER",
  orderReviewNotes: [],
  isRecording: false,
  finishingMic: false,
  finishTimer: null,
  receivedWords: false,
  isPaused: false,
  recEngineActive: "", // "gemini" | "browser" | ""
  activeTarget: "order", // "order" | "dictation"
  ws: null,
  audioCtx: null,
  mediaStream: null,
  processorNode: null,
  speechRec: null,
  smartPrefix: "",
  smartSnapshotTaken: false,
  lastSpeechMs: 0,
  spokeSinceEnd: false,
  timerAccumulatedMs: 0,
  timerLastStartMs: 0,
  micTimerInterval: null,
  currentDictateDocId: "",
  currentTranscriptDocId: "",
  currentOrderDocId: "",
  caseSearchQuery: "",
  caseFilter: "all",
  docSearchQuery: "",
  docFilter: "all",
  playbackRate: 1,
  uploadedAudioUrl: "",
  speakingButtonId: "",
  speechSessionId: 0,
};

const $ = (id) => document.getElementById(id);

function setButtonLabel(btn, label) {
  if (!btn) return;
  const span = btn.querySelector(".btn-label");
  if (span) {
    span.textContent = label;
  } else {
    btn.textContent = label;
  }
}

function showToast(msg, isError = false) {
  const el = $("toast-banner");
  el.textContent = msg;
  el.classList.remove("hidden", "toast-error");
  if (isError) el.classList.add("toast-error");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 4500);
}

const tabHeaders = window.deskTab ? {"X-Desk-Tab":window.deskTab} : {};
const tabQuery = window.deskTab ? "tab="+window.deskTab : "";
async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: { ...tabHeaders, "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && (window.deskTab || url !== "/api/access")) location.reload();
    const error = new Error(data.error || data.message || `Request failed (${res.status})`);
    error.backups = data.backups;
    throw error;
  }
  return data;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getDictationLanguage() {
  return $("dictation-language-select")?.value || state.settings?.default_language || "en-IN";
}

function getTranslateTo() {
  return $("translate-to-select")?.value || "";
}

function formatCurrentTimeStamp() {
  return new Date().toLocaleTimeString("en-IN", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/* ---------- Navigation & Accessibility ---------- */
function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    if (active) $("view-title").textContent = btn.querySelector(".tab-text").textContent;
    btn.setAttribute("aria-selected", active ? "true" : "false");
    btn.tabIndex = active ? 0 : -1;
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
}

function toggleFontSize() {
  const isLarge = document.body.classList.toggle("font-large");
  $("font-size-label").textContent = isLarge ? "Large" : "Normal";
  localStorage.setItem("steno_font_large", isLarge ? "1" : "0");
}

/* ---------- Live Stats, Undo Stack & Verify Scanner ---------- */
function computeTextStats(text) {
  const raw = String(text || "");
  const trimmed = raw.trim();
  if (!trimmed) {
    return { words: 0, lines: 0, pages: 0 };
  }
  const words = trimmed.split(/\s+/).filter(Boolean).length;
  const lines = raw.split(/\r?\n/).length;
  const pages = Math.ceil(words / 250);
  return { words, lines, pages };
}

function formatStatsLabel(stats) {
  const wLabel = stats.words === 1 ? "word" : "words";
  const lLabel = stats.lines === 1 ? "line" : "lines";
  const pLabel = stats.pages === 1 ? "page" : "pages";
  return `${stats.words} ${wLabel} · ${stats.lines} ${lLabel} · ~${stats.pages} ${pLabel}`;
}

function findVerifyMatches(text) {
  const matches = [];
  const src = String(text || "");
  const re = new RegExp(VERIFY_MARKER_REGEX.source, "gi");
  let m;
  while ((m = re.exec(src)) !== null) {
    matches.push({ start: m.index, end: m.index + m[0].length, text: m[0] });
    if (m[0].length === 0) re.lastIndex += 1;
  }
  return matches;
}

function refreshEditorMetrics(editorId) {
  const cfg = EDITORS[editorId];
  if (!cfg) return;
  const ta = $(editorId);
  if (!ta) return;

  const val = ta.value || "";
  if (loaded) {
    changed();
    if (fields.slice(0,2).includes(editorId)) reviewChanges();
  }
  if (editorId === "order-dictation-input") {
    const words = computeTextStats(val).words;
    $("dictated-word-count").textContent = words + (words === 1 ? " word" : " words");
  }
  const statsEl = cfg.statsId ? $(cfg.statsId) : null;
  if (statsEl) {
    statsEl.textContent = formatStatsLabel(computeTextStats(val));
  }

  const verifyPill = cfg.verifyPillId ? $(cfg.verifyPillId) : null;
  if (verifyPill) {
    const matches = findVerifyMatches(val);
    const isOrder = editorId === "order-formatted-output";
    const count = matches.length + (isOrder ? state.orderReviewNotes.length : 0);
    if (isOrder) {
      renderOrderConfirmPanel(matches);
      $("order-review-state").textContent = !val.trim() ? "No draft prepared"
        : count ? count + (count === 1 ? " item to confirm" : " items to confirm") : "Draft available";
    }
    verifyPill.classList.remove("has-issues", "all-clear");
    if (!val.trim()) {
      verifyPill.textContent = "0 checks needed";
    } else if (count > 0) {
      verifyPill.textContent = `${count} check${count === 1 ? "" : "s"} needed`;
      verifyPill.classList.add("has-issues");
    } else {
      verifyPill.textContent = "0 checks needed · All clear";
      verifyPill.classList.add("all-clear");
    }
  }

  const undoBtn = cfg.undoBtnId ? $(cfg.undoBtnId) : null;
  if (undoBtn) {
    undoBtn.disabled = undoState[editorId].stack.length === 0;
  }
}

function pushUndoSnapshot(editorId) {
  const entry = undoState[editorId];
  const ta = $(editorId);
  if (!entry || !ta) return;

  clearTimeout(entry.burstTimer);
  entry.burstActive = false;

  const currentVal = ta.value;
  if (entry.stack[entry.stack.length - 1] !== currentVal) {
    entry.stack.push(currentVal);
    if (entry.stack.length > MAX_UNDO_STACK) {
      entry.stack.shift();
    }
  }
  entry.lastValue = currentVal;
}

function setEditorValue(editorId, newValue, { recordUndo = true, resetUndo = false } = {}) {
  const ta = $(editorId);
  const entry = undoState[editorId];
  if (!ta) return;

  if (resetUndo && entry) {
    clearTimeout(entry.burstTimer);
    entry.stack = [];
    entry.burstActive = false;
  } else if (recordUndo && entry && ta.value !== newValue) {
    pushUndoSnapshot(editorId);
  }

  ta.value = newValue;
  if (entry) {
    entry.lastValue = newValue;
    entry.burstActive = false;
  }
  if (!state.isRecording && getTargetTextarea()?.id === editorId) {
    state.smartPrefix = newValue;
  }
  refreshEditorMetrics(editorId);
}

function handleEditorInput(editorId) {
  const ta = $(editorId);
  const entry = undoState[editorId];
  if (!ta || !entry) return;

  if (!entry.burstActive && entry.lastValue !== ta.value) {
    if (entry.stack[entry.stack.length - 1] !== entry.lastValue) {
      entry.stack.push(entry.lastValue);
      if (entry.stack.length > MAX_UNDO_STACK) {
        entry.stack.shift();
      }
    }
    entry.burstActive = true;
  }

  clearTimeout(entry.burstTimer);
  entry.burstTimer = setTimeout(() => {
    entry.burstActive = false;
  }, 1000);

  entry.lastValue = ta.value;
  if (!state.isRecording && getTargetTextarea()?.id === editorId) {
    state.smartPrefix = ta.value;
  }
  refreshEditorMetrics(editorId);
}

function undoEditor(editorId) {
  const ta = $(editorId);
  const entry = undoState[editorId];
  if (!ta || !entry) return;

  if (!entry.stack.length) {
    showToast("Nothing earlier to undo.");
    refreshEditorMetrics(editorId);
    return;
  }

  clearTimeout(entry.burstTimer);
  entry.burstActive = false;
  const previous = entry.stack.pop();
  ta.value = previous;
  entry.lastValue = previous;

  if (!state.isRecording && getTargetTextarea()?.id === editorId) {
    state.smartPrefix = previous;
  }
  refreshEditorMetrics(editorId);
  ta.focus();
  showToast("Undid last change.");
}

function selectAndScrollTextarea(ta, start, end) {
  if (!ta) return;

  const cs = window.getComputedStyle(ta);
  const mirror = document.createElement("div");
  mirror.style.position = "absolute";
  mirror.style.visibility = "hidden";
  mirror.style.pointerEvents = "none";
  mirror.style.left = "-9999px";
  mirror.style.top = "0";
  mirror.style.boxSizing = cs.boxSizing;
  mirror.style.width = `${ta.clientWidth}px`;
  mirror.style.padding = cs.padding;
  mirror.style.border = cs.border;
  mirror.style.fontFamily = cs.fontFamily;
  mirror.style.fontSize = cs.fontSize;
  mirror.style.fontWeight = cs.fontWeight;
  mirror.style.lineHeight = cs.lineHeight;
  mirror.style.letterSpacing = cs.letterSpacing;
  mirror.style.whiteSpace = "pre-wrap";
  mirror.style.wordWrap = "break-word";
  mirror.style.overflowWrap = "break-word";

  let targetTop = 0;
  try {
    mirror.textContent = ta.value.slice(0, start);
    const marker = document.createElement("span");
    marker.textContent = ta.value.slice(start, end) || "\u200b";
    mirror.appendChild(marker);
    document.body.appendChild(mirror);
    targetTop = marker.offsetTop;
  } finally {
    mirror.remove();
  }

  ta.focus();
  ta.setSelectionRange(start, end);
  ta.scrollTop = Math.max(0, targetTop - Math.floor(ta.clientHeight / 3));
}

function jumpToNextVerify(editorId) {
  const ta = $(editorId);
  if (!ta) return;
  const matches = findVerifyMatches(ta.value);
  if (!matches.length) {
    showToast("No [____], [sic], [confirm], [inaudible], or [VERIFY] marks found.");
    return;
  }

  const cursor = ta.selectionEnd || 0;
  let nextIdx = matches.findIndex((m) => m.start >= cursor);
  let wrapped = false;
  if (nextIdx === -1) {
    nextIdx = 0;
    wrapped = true;
  }
  const match = matches[nextIdx];
  selectAndScrollTextarea(ta, match.start, match.end);
  showToast(
    `${wrapped ? "Wrapped to first mark — " : ""}Check ${nextIdx + 1} of ${matches.length}: ${match.text}`
  );
}

/* ---------- Review Panels (Please Confirm & Changes Made / Needs Decision) ---------- */
function renderReviewList(listId, items, emptyFallback = "") {
  const ul = $(listId);
  if (!ul) return;
  ul.innerHTML = "";
  const list = items.length ? items : emptyFallback ? [emptyFallback] : [];
  list.forEach((txt) => {
    const li = document.createElement("li");
    li.textContent = txt;
    ul.appendChild(li);
  });
}

function renderOrderConfirmPanel(matches) {
  const list = $("order-confirm-list");
  list.replaceChildren();
  for (const match of matches) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "review-location";
    button.textContent = match.text;
    button.addEventListener("click", () => {
      selectAndScrollTextarea($("order-formatted-output"), match.start, match.end);
    });
    item.append(button);
    list.append(item);
  }
  for (const note of state.orderReviewNotes) {
    const item = document.createElement("li");
    item.textContent = note;
    list.append(item);
  }
  $("order-confirm-panel").classList.toggle("hidden", !list.childElementCount);
}

function showOrderReview(focus = false) {
  const review = $("order-review");
  review.open = true;
  if (focus && $("tab-orders").classList.contains("active") && !state.isRecording) {
    review.querySelector("summary").focus({ preventScroll: true });
    review.scrollIntoView({ block: "start" });
  }
}

function selectOrderType(button) {
  state.orderDocType = button.dataset.docType;
  changed();
  document.querySelectorAll("[data-doc-type]").forEach((choice) => {
    choice.classList.toggle("active", choice === button);
    choice.setAttribute("aria-pressed", String(choice === button));
  });
}

function updateVoiceSummary() {
  const language = $("dictation-language-select").selectedOptions[0].textContent;
  const translation = getTranslateTo();
  const voice = state.settings?.local_only ? (window.deskTab ? "Gemini off" : "Local only") : $("voice-engine-select").selectedOptions[0].textContent.split(" (")[0];
  $("order-voice-summary").textContent = [language, voice, translation && "Translate to " + translation]
    .filter(Boolean).join(" · ");
}

function renderTranscriptReviewPanel(changesMade, needsDecision) {
  const panel = $("transcript-review-panel");
  if (!panel) return;
  const changes = (Array.isArray(changesMade) ? changesMade : [])
    .map((s) => String(s || "").trim())
    .filter(Boolean);
  const decisions = (Array.isArray(needsDecision) ? needsDecision : [])
    .map((s) => String(s || "").trim())
    .filter(Boolean);

  if (!changes.length && !decisions.length) {
    panel.classList.add("hidden");
    renderReviewList("transcript-changes-list", []);
    renderReviewList("transcript-decisions-list", []);
    return;
  }

  renderReviewList("transcript-changes-list", changes, "No wording changes were required.");
  renderReviewList("transcript-decisions-list", decisions, "No uncertain items flagged.");
  panel.classList.remove("hidden");
}

/* ---------- Find & Replace (Proceedings Sheet) ---------- */
function toggleFindReplaceBar(forceOpen = null) {
  const bar = $("find-replace-bar");
  const shouldOpen = forceOpen !== null ? forceOpen : bar.classList.contains("hidden");
  bar.classList.toggle("hidden", !shouldOpen);
  if (shouldOpen) {
    const ta = $("dictation-textarea");
    const sel = ta.value.slice(ta.selectionStart || 0, ta.selectionEnd || 0).trim();
    if (sel && !sel.includes("\n") && sel.length <= 80 && !$("find-input").value) {
      $("find-input").value = sel;
    }
    $("find-input").focus();
    $("find-input").select();
  } else {
    $("dictation-textarea").focus();
  }
}

function findNextInDictation() {
  const ta = $("dictation-textarea");
  const query = $("find-input").value;
  if (!query) {
    showToast("Enter a word or phrase to find.", true);
    $("find-input").focus();
    return;
  }

  const haystack = ta.value.toLowerCase();
  const needle = query.toLowerCase();
  const startAt = Math.max(ta.selectionEnd || 0, 0);
  let idx = haystack.indexOf(needle, startAt);
  let wrapped = false;
  if (idx === -1 && startAt > 0) {
    idx = haystack.indexOf(needle, 0);
    wrapped = idx !== -1;
  }

  if (idx === -1) {
    showToast(`"${query}" was not found.`, true);
    return;
  }

  selectAndScrollTextarea(ta, idx, idx + query.length);
  if (wrapped) showToast("Wrapped to top of proceedings notes.");
}

function replaceAllInDictation() {
  const ta = $("dictation-textarea");
  const query = $("find-input").value;
  const replacement = $("replace-input").value;
  if (!query) {
    showToast("Enter the word or phrase to find first.", true);
    $("find-input").focus();
    return;
  }

  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(escaped, "gi");
  const matches = ta.value.match(re);
  if (!matches || !matches.length) {
    showToast(`No matches found for "${query}".`, true);
    return;
  }

  const updated = ta.value.replace(re, () => replacement);
  setEditorValue("dictation-textarea", updated, { recordUndo: true });
  showToast(`Replaced ${matches.length} occurrence${matches.length === 1 ? "" : "s"}.`);
}

/* ---------- Read Aloud Proofreading ---------- */
function detectVoiceLangForText(text) {
  const selected = getDictationLanguage();
  if (selected && selected !== "auto") return selected;
  if (/[\u0900-\u097F]/.test(text)) return "hi-IN";
  if (/[\u0C00-\u0C7F]/.test(text)) return "te-IN";
  return "en-IN";
}

function pickSpeechVoice(targetLang) {
  const voices = (window.speechSynthesis?.getVoices?.() || []).filter(v => !state.settings?.local_only || v.localService);
  if (!voices.length) return null;
  const norm = String(targetLang || "en-IN").toLowerCase();
  const prefix = norm.split("-")[0];
  return (
    voices.find((v) => v.lang && v.lang.toLowerCase() === norm) ||
    voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(`${prefix}-`)) ||
    voices.find((v) => v.lang && v.lang.toLowerCase() === "en-in") ||
    voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("en-")) ||
    null
  );
}

function splitSpeechChunks(text, maxLen = 240) {
  const rawSegments = String(text || "")
    .split(/(?<=[.!?\u0964\n])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const chunks = [];
  for (const seg of rawSegments) {
    if (seg.length <= maxLen) {
      chunks.push(seg);
      continue;
    }
    const words = seg.split(/\s+/);
    let current = "";
    for (const w of words) {
      if (current && current.length + w.length + 1 > maxLen) {
        chunks.push(current);
        current = w;
      } else {
        current = current ? `${current} ${w}` : w;
      }
    }
    if (current) chunks.push(current);
  }
  return chunks;
}

function stopReadAloud() {
  state.speechSessionId += 1;
  state.speakingButtonId = "";
  if ("speechSynthesis" in window) {
    try {
      window.speechSynthesis.cancel();
    } catch (_e) {}
  }
  document.querySelectorAll(".btn-read-aloud").forEach((btn) => {
    btn.classList.remove("speaking");
    setButtonLabel(btn, "Read Aloud Check");
  });
}

function toggleReadAloud(btnId, textareaId) {
  if (!("speechSynthesis" in window) || typeof SpeechSynthesisUtterance === "undefined") {
    showToast("Read Aloud is not supported in this browser.", true);
    return;
  }

  const wasSpeakingThis = state.speakingButtonId === btnId;
  stopReadAloud();
  if (wasSpeakingThis) {
    return;
  }

  const text = $(textareaId)?.value?.trim() || "";
  if (!text) {
    showToast("There is no text to read aloud yet.", true);
    return;
  }

  const chunks = splitSpeechChunks(text);
  if (!chunks.length) return;

  const sessionId = ++state.speechSessionId;
  state.speakingButtonId = btnId;
  const btn = $(btnId);
  if (btn) {
    btn.classList.add("speaking");
    setButtonLabel(btn, "Stop Reading");
  }

  const targetLang = detectVoiceLangForText(text);
  const preferredVoice = pickSpeechVoice(targetLang);
  if (state.settings?.local_only && !preferredVoice) {
    stopReadAloud();
    return showToast("Install an on-device read-aloud voice first.",true);
  }
  let idx = 0;

  const speakNext = () => {
    if (state.speechSessionId !== sessionId) return;
    if (idx >= chunks.length) {
      stopReadAloud();
      return;
    }
    const utter = new SpeechSynthesisUtterance(chunks[idx++]);
    utter.lang = preferredVoice?.lang || targetLang;
    if (preferredVoice) utter.voice = preferredVoice;
    utter.rate = 0.94;
    utter.onend = () => {
      if (state.speechSessionId === sessionId) speakNext();
    };
    utter.onerror = (ev) => {
      if (state.speechSessionId !== sessionId) return;
      if (ev.error !== "interrupted" && ev.error !== "canceled") {
        showToast("Read Aloud stopped due to browser speech error.", true);
      }
      stopReadAloud();
    };
    window.speechSynthesis.speak(utter);
  };

  speakNext();
}

/* ---------- Metadata & Case Context ---------- */
function formatTodayIndia() {
  const d = new Date();
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  return `${dd}.${mm}.${d.getFullYear()}`;
}

function formatTodayIso() {
  const d = new Date();
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

function getActiveMeta() {
  return {
    case_id: state.activeCaseId,
    court_name: $("meta-court-name").value.trim(),
    court_level: state.settings?.court_level || "District & Sessions Court",
    case_number: $("meta-case-number").value.trim(),
    hearing_date: $("meta-hearing-date").value.trim(),
    petitioner: $("meta-petitioner").value.trim(),
    respondent: $("meta-respondent").value.trim(),
    judge_name: $("meta-judge-name").value.trim(),
    judge_designation: state.settings?.judge_designation || "",
    confidential: $("meta-confidential").checked,
  };
}

function applyDefaultsToMeta() {
  const s = state.settings || {};
  if (!$("meta-court-name").value) $("meta-court-name").value = s.court_name || "";
  if (!$("meta-judge-name").value) $("meta-judge-name").value = s.judge_name || "";
}

function selectCaseById(caseId) {
  if (state.activeCaseId !== (caseId || "")) $("meta-hearing-date").value = "";
  state.activeCaseId = caseId || "";
  $("active-case-select").value = state.activeCaseId;
  const c = state.cases.find((item) => item.id === caseId);
  const summaryEl = $("active-case-summary");

  if (!c) {
    setHeader({});
    summaryEl.innerHTML = "";
    return;
  }

  $("meta-court-name").value = c.court_name || state.settings?.court_name || "";
  $("meta-case-number").value = c.case_number || "";
  $("meta-petitioner").value = c.petitioner || "";
  $("meta-respondent").value = c.respondent || "";
  $("meta-judge-name").value = c.judge_name || state.settings?.judge_name || "";
  $("meta-confidential").checked = Boolean(c.confidential);

  const metaParts = [];
  if ((c.stage || "").trim()) metaParts.push(`Stage: ${c.stage.trim()}`);
  if ((c.next_hearing_date || "").trim()) {
    const timeSuffix = (c.hearing_time || "").trim() ? ` (${c.hearing_time.trim()})` : "";
    metaParts.push(`Next: ${c.next_hearing_date.trim()}${timeSuffix}`);
  }
  const summaryText = metaParts.length ? metaParts.join(" · ") : "Active case loaded";
  const confBadge = c.confidential ? ` <span class="badge-conf">Confidential</span>` : "";

  summaryEl.innerHTML = `<span class="pill-active">${escapeHtml(summaryText)}</span>${confBadge}`;
}

/* ---------- Settings, AI Status & Personal Shorthand Dictionary ---------- */
function renderShorthandList() {
  const listEl = $("shorthand-list");
  if (!listEl) return;
  const entries = state.settings?.custom_abbreviations || [];
  if (!entries.length) {
    listEl.innerHTML = `<p class="helper-text">No custom shorthand entries added yet. Add your own above anytime.</p>`;
    return;
  }

  listEl.innerHTML = "";
  entries.forEach((entry) => {
    const row = document.createElement("div");
    row.className = "shorthand-item";
    row.innerHTML = `
      <div class="shorthand-mapping">
        <span class="shorthand-short">${escapeHtml(entry.short)}</span>
        <span class="helper-text-inline">expands to</span>
        <span class="shorthand-full">${escapeHtml(entry.full)}</span>
      </div>
      <button class="btn btn-danger btn-sm" type="button">Remove</button>
    `;
    row.querySelector("button").addEventListener("click", async () => {
      try {
        const remaining = (state.settings?.custom_abbreviations || []).filter(
          (item) => item.short.toLowerCase() !== entry.short.toLowerCase()
        );
        const updated = await apiJson("/api/settings", {
          method: "POST",
          body: JSON.stringify({ custom_abbreviations: remaining }),
        });
        state.settings = updated;
        renderShorthandList();
        showToast(`Removed "${entry.short}" from shorthand dictionary.`);
      } catch (err) {
        showToast(err.message, true);
      }
    });
    listEl.appendChild(row);
  });
}

async function addShorthandEntry() {
  const shortInput = $("shorthand-short-input");
  const fullInput = $("shorthand-full-input");
  const shortVal = shortInput.value.trim();
  const fullVal = fullInput.value.trim();

  if (!shortVal || !fullVal) {
    showToast("Please enter both a short form and its full legal phrase.", true);
    if (!shortVal) shortInput.focus();
    else fullInput.focus();
    return;
  }

  const btn = $("btn-add-shorthand");
  btn.disabled = true;
  try {
    const current = state.settings?.custom_abbreviations || [];
    const next = [...current, { short: shortVal, full: fullVal }];
    const updated = await apiJson("/api/settings", {
      method: "POST",
      body: JSON.stringify({ custom_abbreviations: next }),
    });
    state.settings = updated;
    shortInput.value = "";
    fullInput.value = "";
    renderShorthandList();
    shortInput.focus();
    showToast(`Saved shorthand "${shortVal}" -> "${fullVal}".`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function loadSettings() {
  const s = await apiJson("/api/settings");
  state.settings = s;

  const pill = $("btn-ai-status");
  $("local-only").checked = s.local_only;
  $("voice-engine-select").disabled = s.local_only;
  $("btn-save-test-key").disabled = s.local_only;
  $("btn-transcribe-file").disabled = s.local_only;
  $("voice-engine-select").querySelector('[value="browser"]').textContent = s.local_only
    ? "On-device voice" : "Free Browser Voice (may use internet)";
  if (s.local_only) {
    pill.textContent = (window.deskTab ? "Gemini off" : "Local only");
    pill.className = "status-pill status-ok";
    $("voice-engine-select").value = "browser";
  } else if (s.api_key_configured) {
    pill.textContent = "Gemini configured";
    pill.className = "status-pill status-ok";
    $("voice-engine-select").value = "gemini";
  } else {
    pill.textContent = "Set up Gemini";
    pill.className = "status-pill status-warn";
    $("voice-engine-select").value = "browser";
  }

  if (window.deskTab) {
    $("set-api-key").closest(".field").querySelector("span").textContent =
      {shared:"Shared key in use · Personal key optional", personal:"Personal key in use", none:"No key configured"}[s.key_source];
    $("btn-clear-key").disabled = s.key_source !== "personal";
    $("btn-clear-key").textContent = "Remove personal key";
  }
  $("set-api-key").value = s.api_key_masked || "";
  $("set-court-name").value = s.court_name || "";
  $("set-court-level").value = s.court_level || "District & Sessions Court";
  $("set-default-language").value = s.default_language || "en-IN";
  $("dictation-language-select").value = s.default_language || "en-IN";
  $("set-judge-name").value = s.judge_name || "";
  $("set-judge-designation").value = s.judge_designation || "";
  $("set-steno-name").value = s.stenographer_name || "";

  updateVoiceSummary();
  applyDefaultsToMeta();
  renderShorthandList();
}

async function saveAndTestApiKey() {
  const keyVal = $("set-api-key").value.trim();
  const feedback = $("key-test-feedback");
  feedback.className = "feedback-box";
  feedback.textContent = "Testing connection to Gemini AI...";
  feedback.classList.remove("hidden");

  try {
    if (keyVal && !keyVal.includes("••••")) {
      await apiJson("/api/settings", {
        method: "POST",
        body: JSON.stringify({ gemini_api_key: keyVal }),
      });
    }
    const res = await apiJson("/api/settings/test-key", {
      method: "POST",
      body: JSON.stringify({ gemini_api_key: keyVal }),
    });
    feedback.textContent = res.message;
    feedback.classList.add(res.ok ? "feedback-ok" : "feedback-err");
    await loadSettings();
    showToast(res.ok ? "Gemini AI is ready!" : res.message, !res.ok);
  } catch (err) {
    feedback.textContent = err.message;
    feedback.classList.add("feedback-err");
  }
}

async function clearApiKey() {
  try {
    await apiJson("/api/settings", {
      method: "POST",
      body: JSON.stringify({ clear_api_key: true, gemini_api_key: "" }),
    });
    $("set-api-key").value = "";
    $("key-test-feedback").classList.add("hidden");
    await loadSettings();
    showToast(window.deskTab ? "Personal key removed." : "Gemini API key removed. Switched to Free Browser Voice.");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveCourtDefaults() {
  try {
    const updated = await apiJson("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        court_name: $("set-court-name").value.trim(),
        court_level: $("set-court-level").value,
        default_language: $("set-default-language").value,
        judge_name: $("set-judge-name").value.trim(),
        judge_designation: $("set-judge-designation").value.trim(),
        stenographer_name: $("set-steno-name").value.trim(),
      }),
    });
    state.settings = updated;
    await loadSettings();
    showToast("Default court & bench details saved.");
  } catch (err) {
    showToast(err.message, true);
  }
}

/* ---------- Live Dictation (Unified for Judge's Dictation & Record of Proceedings) ---------- */
function getMicDom(target = state.activeTarget) {
  return MIC_DOM[target] || MIC_DOM.order;
}

function getTargetTextarea(target = state.activeTarget) {
  return $(getMicDom(target).textareaId);
}

function appendDictatedText(textarea, addition, replaceSmartSession = false) {
  const clean = (addition || "").trim();
  if (!clean || !textarea) return;

  const editorId = textarea.id;
  const addTimestamp =
    editorId === "dictation-textarea" && Boolean($("proceedings-timestamp-check")?.checked);

  if (replaceSmartSession) {
    const prefix = state.smartPrefix || "";
    const sep = prefix && !/\s$/.test(prefix) ? " " : "";
    const nextVal = prefix + sep + clean;
    if (EDITORS[editorId]) {
      const shouldRecord = !state.smartSnapshotTaken;
      state.smartSnapshotTaken = true;
      setEditorValue(editorId, nextVal, { recordUndo: shouldRecord });
    } else {
      textarea.value = nextVal;
    }
  } else {
    const cur = textarea.value;
    const isFreshLine = !cur || /\n$/.test(cur);
    const stamped = addTimestamp && isFreshLine ? `[${formatCurrentTimeStamp()}] ${clean}` : clean;
    const sep = cur && !/\s$/.test(cur) ? " " : "";
    const nextVal = cur + sep + stamped;
    if (EDITORS[editorId]) {
      setEditorValue(editorId, nextVal, { recordUndo: true });
    } else {
      textarea.value = nextVal;
    }
  }
  textarea.scrollTop = textarea.scrollHeight;
}

function formatElapsedMmSs(totalSeconds) {
  const sec = Math.max(0, Math.floor(totalSeconds));
  const mm = String(Math.floor(sec / 60)).padStart(2, "0");
  const ss = String(sec % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function updateMicTimerDisplay() {
  let elapsedMs = state.timerAccumulatedMs;
  if (state.isRecording && !state.isPaused && state.timerLastStartMs) {
    elapsedMs += Date.now() - state.timerLastStartMs;
  }
  const dom = getMicDom(state.activeTarget);
  const timerEl = $(dom.timerId);
  if (timerEl) timerEl.textContent = formatElapsedMmSs(elapsedMs / 1000);
}

function startMicTimer() {
  clearInterval(state.micTimerInterval);
  state.timerAccumulatedMs = 0;
  state.timerLastStartMs = Date.now();
  updateMicTimerDisplay();
  state.micTimerInterval = setInterval(updateMicTimerDisplay, 250);
}

function pauseMicTimer() {
  if (state.timerLastStartMs) {
    state.timerAccumulatedMs += Date.now() - state.timerLastStartMs;
    state.timerLastStartMs = 0;
  }
  updateMicTimerDisplay();
}

function resumeMicTimer() {
  state.timerLastStartMs = Date.now();
  updateMicTimerDisplay();
}

function stopMicTimer() {
  clearInterval(state.micTimerInterval);
  state.micTimerInterval = null;
  state.timerAccumulatedMs = 0;
  state.timerLastStartMs = 0;
  Object.values(MIC_DOM).forEach((dom) => {
    const el = $(dom.timerId);
    if (el) el.textContent = "00:00";
  });
}

function updateMicUI(recording, statusMsg) {
  state.isRecording = recording;
  Object.entries(MIC_DOM).forEach(([targetKey, dom]) => {
    const activeHere = recording && state.activeTarget === targetKey;
    const btn = $(dom.btnId);
    const label = $(dom.labelId);
    const pauseBtn = $(dom.pauseBtnId);
    const pauseLabel = $(dom.pauseLabelId);
    const statusEl = $(dom.statusId);
    const volEl = $(dom.volumeId);
    const interimBox = $(dom.interimBoxId);

    if (btn) btn.classList.toggle("recording", activeHere);
    if (btn) btn.disabled = state.finishingMic;
    if (label) label.textContent = activeHere ? "Stop microphone" : "Start microphone";
    if (pauseBtn) {
      pauseBtn.classList.toggle("hidden", !activeHere);
      pauseBtn.classList.toggle("paused", activeHere && state.isPaused);
    }
    if (pauseLabel) pauseLabel.textContent = activeHere && state.isPaused ? "Resume" : "Pause";

    if (statusMsg && statusEl && (activeHere || (!recording && state.activeTarget === targetKey))) {
      statusEl.textContent = statusMsg;
    }
    if (!activeHere || state.isPaused) {
      if (volEl) volEl.style.width = "0%";
      if (interimBox) interimBox.classList.add("hidden");
    }
  });
}

function downsampleToInt16(floatSamples, inputRate, targetRate = 16000) {
  if (inputRate === targetRate) {
    const out = new Int16Array(floatSamples.length);
    for (let i = 0; i < floatSamples.length; i++) {
      const s = Math.max(-1, Math.min(1, floatSamples[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  const ratio = inputRate / targetRate;
  const newLen = Math.round(floatSamples.length / ratio);
  const out = new Int16Array(newLen);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < newLen) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < floatSamples.length; i++) {
      accum += floatSamples[i];
      count++;
    }
    const avg = count > 0 ? accum / count : 0;
    const clamped = Math.max(-1, Math.min(1, avg));
    out[offsetResult] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return out;
}

async function startDictation(target = "order") {
  if (state.finishingMic || switching || !loaded || state.micStarting) return;
  if (state.isRecording) {
    finishDictation();
    return;
  }

  state.micStarting = true;
  const session = ++state.micSession;
  try {
    const settings = await apiJson("/api/settings");
    if (session !== state.micSession) return;
    state.settings = settings;
  } catch (err) {
    showToast("Could not verify privacy settings. Microphone remains off.", true);
    return;
  } finally { state.micStarting = false; }
  state.activeTarget = target;
  state.receivedWords = false;
  state.retries = 0;
  state.commandMode = target === "order" && $("commands").checked;
  state.isPaused = false;
  state.smartSnapshotTaken = false;
  const textarea = getTargetTextarea(target);
  state.smartPrefix = textarea ? textarea.value : "";
  const engine = state.settings.local_only ? "browser" : $("voice-engine-select").value;
  const effectiveMode = target === "order" ? "VERBATIM" : state.captureMode;

  if (engine === "gemini" && state.settings?.api_key_configured) {
    state.recEngineActive = "gemini";
    startMicTimer();
    await startGeminiLiveMic(effectiveMode);
  } else {
    if (engine === "gemini" && !state.settings?.api_key_configured) {
      showToast("No Gemini API key yet — using Free Browser Voice right now!");
    }
    state.recEngineActive = "browser";
    startMicTimer();
    state.micStarting = true;
    try { await startBrowserSpeechMic(); } finally { state.micStarting = false; }
  }
}

async function startGeminiLiveMic(mode) {
  const session = state.micSession;
  const dom = getMicDom(state.activeTarget);
  const textarea = getTargetTextarea();
  const lang = getDictationLanguage();
  try {
    updateMicUI(true, "Connecting microphone to Gemini AI...");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (session !== state.micSession) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    state.mediaStream = stream;
    recordClip(stream);

    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/ws/live-transcribe${tabQuery ? "?"+tabQuery : ""}`);
    state.ws = ws;

    ws.onopen = async () => {
      if (state.ws !== ws || !state.isRecording) return;
      ws.send(
        JSON.stringify({
          type: "init",
          mode,
          lang,
          source_text: "",
        })
      );

      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        const ctx = new AudioCtx();
        state.audioCtx = ctx;
        if (ctx.state === "suspended") await ctx.resume();
        if (state.ws !== ws || state.finishingMic) return;
        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(4096, 1, 1);
        state.processorNode = processor;

        state.lastSpeechMs = Date.now();
        state.spokeSinceEnd = false;

        processor.onaudioprocess = (ev) => {
          if (
            !state.isRecording ||
            state.finishingMic ||
            state.isPaused ||
            !state.ws ||
            state.ws !== ws ||
            state.ws.readyState !== WebSocket.OPEN
          ) {
            return;
          }
          const input = ev.inputBuffer.getChannelData(0);
          meter(input);

          let sumSq = 0;
          for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
          const rms = Math.sqrt(sumSq / input.length);
          const pct = Math.min(100, Math.round(rms * 420));
          const volEl = $(dom.volumeId);
          if (volEl) volEl.style.width = `${pct}%`;

          if (rms > 0.014) {
            state.lastSpeechMs = Date.now();
            state.spokeSinceEnd = true;
          } else if (state.spokeSinceEnd && Date.now() - state.lastSpeechMs > 1200) {
            state.spokeSinceEnd = false;
            state.ws.send(JSON.stringify({ type: "audio_stream_end" }));
          }

          const pcm16 = downsampleToInt16(input, ctx.sampleRate, 16000);
          state.ws.send(pcm16.buffer);
        };

        source.connect(processor);
        processor.connect(ctx.destination);
      } catch (err) {
        if (state.ws === ws && !state.finishingMic) stopDictation("Microphone audio could not start. " + err.message);
      }
    };

    ws.onmessage = (event) => {
      if (state.ws !== ws) return;
      const msg = JSON.parse(event.data);
      if (msg.type === "ready") {
        if (!state.isPaused && !state.finishingMic) {
          updateMicUI(
            true,
            `Listening (${msg.mode === "SMART" ? "Clean Dictation" : "Word-for-Word"}) — speak clearly.`
          );
        }
      } else if (msg.type === "interim") {
        if (msg.text && !state.isPaused) {
          $(dom.interimBoxId)?.classList.remove("hidden");
          const it = $(dom.interimTextId);
          if (it) it.textContent = msg.text;
        }
      } else if (msg.type === "final") {
        $(dom.interimBoxId)?.classList.add("hidden");
        const isSmart = msg.mode === "SMART";
        if (msg.text?.trim()) state.receivedWords = true;
        if (!applyVoiceCommand(msg.text)) appendDictatedText(textarea, msg.text, isSmart);
      } else if (msg.type === "done") {
        stopDictation(finishedMicMessage());
      } else if (msg.type === "error") {
        showToast(msg.message || "Microphone error", true);
        if (/connect|network|timeout|temporar/i.test(msg.message) && !state.finishingMic && !state.isPaused) {
          state.ws = null;
          ws.close();
          reconnectMic(mode);
        } else stopDictation(msg.message || "The voice service reported an error.");
      }
    };

    ws.onerror = () => {
      if (state.ws === ws) showToast("Live connection interrupted.", true);
    };

    ws.onclose = () => {
      if (state.ws !== ws) return;
      state.ws = null;
      if (state.isRecording && state.isPaused) {
        const statusEl = $(dom.statusId);
        if (statusEl) statusEl.textContent = "Paused (will reconnect on Resume).";
      } else if (state.isRecording) {
        reconnectMic(mode);
      }
    };
  } catch (err) {
    if (session !== state.micSession) return;
    showToast(`Could not open microphone: ${err.message}. Please allow Microphone permission in your browser.`, true);
    stopDictation("Microphone unavailable. " + err.message);
  }
}

async function startBrowserSpeechMic() {
  const session = state.micSession;
  const dom = getMicDom(state.activeTarget);
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    stopMicTimer();
    updateMicUI(false, "Browser voice is unavailable here.");
    showToast("Browser voice is not available here. Please type your dictation or select a supported browser.", true);
    return;
  }

  const selectedLang = getDictationLanguage();
  const browserLang = selectedLang === "auto" ? "en-IN" : selectedLang;

  const rec = new SpeechRec();
  if (state.settings?.local_only) {
    try {
      if (selectedLang === "auto" || !("processLocally" in rec) ||
          typeof SpeechRec.available !== "function" ||
          await SpeechRec.available({ langs: [browserLang], processLocally: true }) !== "available") {
        throw new Error("Choose a language with installed on-device recognition, or type your dictation.");
      }
      if (session !== state.micSession) return;
      rec.processLocally = true;
    } catch (err) {
      stopMicTimer();
      updateMicUI(false, "On-device voice unavailable. Typing is available.");
      showToast(err.message, true);
      return;
    }
  }
  rec.lang = browserLang;
  rec.continuous = true;
  rec.interimResults = true;
  if (state.activeTarget === "order" && $("keep-audio").checked && !state.mediaStream) {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio:true});
      if (session !== state.micSession) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      state.mediaStream = stream;
      recordClip(stream);
    } catch (error) {
      stopDictation("Recording unavailable. " + error.message);
      return;
    }
  }
  state.speechRec = rec;

  updateMicUI(true, `Listening with ${state.settings?.local_only ? "on-device voice" : "browser voice"} (${browserLang}) — speak clearly.`);

  const textarea = getTargetTextarea();
  rec.onresult = (event) => {
    if (state.speechRec !== rec) return;
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const res = event.results[i];
      if (res.isFinal) {
        if (res[0].transcript.trim()) state.receivedWords = true;
        if (!applyVoiceCommand(res[0].transcript)) appendDictatedText(textarea, res[0].transcript, false);
        $(dom.interimBoxId)?.classList.add("hidden");
      } else {
        interim += res[0].transcript;
      }
    }
    if (interim.trim() && !state.isPaused) {
      $(dom.interimBoxId)?.classList.remove("hidden");
      const it = $(dom.interimTextId);
      if (it) it.textContent = interim;
    }
  };

  rec.onerror = (ev) => {
    if (state.speechRec !== rec || ev.error === "no-speech") return;
    const message = {
      "not-allowed": "Microphone access was denied. Allow microphone access in your browser.",
      "audio-capture": "No microphone input is available. Check your Windows input device.",
      "network": "Browser speech recognition could not connect to its service.",
    }[ev.error] || "Browser voice stopped: " + ev.error;
    stopDictation(message);
  };

  rec.onend = () => {
    if (state.speechRec !== rec) return;
    if (state.finishingMic) {
      stopDictation(finishedMicMessage());
      return;
    }
    if (state.isRecording && !state.isPaused && state.speechRec === rec) {
      try {
        rec.start();
      } catch (_e) {
        stopDictation();
      }
    }
  };

  try {
    rec.start();
  } catch (err) {
    showToast(`Could not start browser voice: ${err.message}`, true);
    stopDictation();
  }
}

async function togglePauseDictation() {
  if (!state.isRecording || state.finishingMic) return;

  if (!state.isPaused) {
    state.isPaused = true;
    pauseMicTimer();
    if (state.clipRecorder?.state === "recording") state.clipRecorder.pause();

    if (state.recEngineActive === "gemini") {
      if (state.spokeSinceEnd && state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.spokeSinceEnd = false;
        try {
          state.ws.send(JSON.stringify({ type: "audio_stream_end" }));
        } catch (_e) {}
      }
      if (state.mediaStream) {
        state.mediaStream.getAudioTracks().forEach((t) => {
          t.enabled = false;
        });
      }
      if (state.audioCtx && typeof state.audioCtx.suspend === "function") {
        try {
          await state.audioCtx.suspend();
        } catch (_e) {}
      }
    } else if (state.recEngineActive === "browser" && state.speechRec) {
      try {
        state.speechRec.stop();
      } catch (_e) {}
    }

    updateMicUI(true, "Paused. Click Resume to continue.");
  } else {
    state.isPaused = false;
    resumeMicTimer();
    if (state.clipRecorder?.state === "paused") state.clipRecorder.resume();

    if (state.recEngineActive === "gemini") {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        if (state.mediaStream) {
          state.mediaStream.getAudioTracks().forEach((t) => {
            t.enabled = true;
          });
        }
        if (state.audioCtx && typeof state.audioCtx.resume === "function") {
          try {
            await state.audioCtx.resume();
          } catch (_e) {}
        }
        state.lastSpeechMs = Date.now();
        const modeLabel =
          state.activeTarget !== "order" && state.captureMode === "SMART"
            ? "Clean Dictation"
            : "Word-for-Word";
        updateMicUI(true, `Listening (${modeLabel}) — speak clearly.`);
      } else {
        cleanupAudioResources();
        const textarea = getTargetTextarea();
        state.smartPrefix = textarea ? textarea.value : "";
        state.smartSnapshotTaken = false;
        const effectiveMode = state.activeTarget === "order" ? "VERBATIM" : state.captureMode;
        await startGeminiLiveMic(effectiveMode);
      }
    } else if (state.recEngineActive === "browser") {
      if (state.speechRec) {
        const browserLang = getDictationLanguage() === "auto" ? "en-IN" : getDictationLanguage();
        updateMicUI(true, `Listening with ${state.settings?.local_only ? "on-device voice" : "browser voice"} (${browserLang}) — speak clearly.`);
        try {
          state.speechRec.start();
        } catch (_e) {
          startBrowserSpeechMic();
        }
      } else {
        startBrowserSpeechMic();
      }
    }
  }
}

function cleanupAudioResources() {
  if (state.speechRec) {
    const rec = state.speechRec;
    state.speechRec = null;
    try {
      rec.stop();
    } catch (_e) {}
  }
  releaseAudioHardware();
  if (state.ws) {
    const ws = state.ws;
    state.ws = null;
    try {
      ws.close();
    } catch (_e) {}
  }
}

function releaseAudioHardware() {
  if (state.clipRecorder && state.clipRecorder.state !== "inactive") state.clipRecorder.stop();
  state.clipRecorder = null;
  meter(new Float32Array(80));
  if (state.processorNode) {
    try {
      state.processorNode.disconnect();
    } catch (_e) {}
    state.processorNode = null;
  }
  if (state.audioCtx) {
    try {
      state.audioCtx.close();
    } catch (_e) {}
    state.audioCtx = null;
  }
  if (state.mediaStream) {
    state.mediaStream.getTracks().forEach((t) => t.stop());
    state.mediaStream = null;
  }
}

function finishedMicMessage() {
  return state.receivedWords ? "Dictation added. Review your notes." :
    "No transcript received. Check the microphone input and voice settings, then try again.";
}

function finishDictation() {
  const ws = state.ws;
  const rec = state.speechRec;
  if ((!ws || ws.readyState !== WebSocket.OPEN) && !rec) {
    stopDictation("Stopped before the microphone was ready.");
    return;
  }
  state.finishingMic = true;
  pauseMicTimer();
  releaseAudioHardware();
  updateMicUI(true, "Finishing transcription…");
  const dom = getMicDom();
  $(dom.labelId).textContent = "Finishing…";
  $(dom.pauseBtnId).classList.add("hidden");
  state.finishTimer = setTimeout(() => stopDictation(
    "Transcription timed out. Review any words already received."
  ), 12000);
  try {
    if (rec) rec.stop();
    else ws.send(JSON.stringify({ type: "stop" }));
  } catch (err) {
    stopDictation("Could not finish transcription. " + err.message);
  }
}

function stopDictation(message = "Microphone stopped.") {
  clearTimeout(state.finishTimer);
  state.finishingMic = false;
  state.micSession++;
  state.isRecording = false;
  state.isPaused = false;
  state.recEngineActive = "";
  state.smartSnapshotTaken = false;
  stopMicTimer();
  cleanupAudioResources();
  updateMicUI(false, message);
}

/* ---------- Text Insertion (Speaker Labels, Notations & Order Stamps) ---------- */
function insertTextAtCursor(
  textarea,
  rawText,
  { prependNewlineIfNeeded = false, applyProceedingsTimestamp = false } = {}
) {
  if (!textarea) return;
  const start = textarea.selectionStart ?? textarea.value.length;
  const end = textarea.selectionEnd ?? textarea.value.length;
  const before = textarea.value.slice(0, start);
  const after = textarea.value.slice(end);

  let inserted = rawText;
  const isSpeakerLine = /^\n[A-Z][A-Z\s]*:\s$/.test(rawText);
  if (applyProceedingsTimestamp && isSpeakerLine) {
    const stamp = `[${formatCurrentTimeStamp()}] `;
    inserted = `\n${stamp}${rawText.slice(1)}`;
  }

  if (prependNewlineIfNeeded) {
    inserted = before && !/\n$/.test(before) ? `\n${inserted}` : inserted;
  } else if (before === "" && inserted.startsWith("\n")) {
    inserted = inserted.slice(1);
  }

  const nextVal = before + inserted + after;
  if (EDITORS[textarea.id]) {
    setEditorValue(textarea.id, nextVal, { recordUndo: true });
  } else {
    textarea.value = nextVal;
  }

  const pos = before.length + inserted.length;
  textarea.focus();
  textarea.setSelectionRange(pos, pos);
  if (!state.isRecording && getTargetTextarea()?.id === textarea.id) {
    state.smartPrefix = textarea.value;
  }
}

/* ---------- Instant Shorthand Expand & Quick Exhibit Log ---------- */
async function expandDictationShorthand() {
  const ta = $("dictation-textarea");
  const text = ta.value;
  if (!text.trim()) {
    showToast("Please type or dictate some notes first.", true);
    return;
  }

  const btn = $("btn-dictate-expand");
  btn.disabled = true;
  try {
    const res = await apiJson("/api/expand-shorthand", {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    const expanded = res.expanded_text ?? text;
    if (expanded === text) {
      showToast("No shorthand abbreviations found to expand.");
      return;
    }
    setEditorValue("dictation-textarea", expanded, { recordUndo: true });
    showToast("Shorthand abbreviations expanded!");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function logExhibitToActiveCase() {
  if (!state.activeCaseId) {
    showToast("Please select an Active Case at the top before logging an exhibit.", true);
    $("active-case-select").focus();
    return;
  }

  const activeCase = state.cases.find((c) => c.id === state.activeCaseId);
  const ta = $("dictation-textarea");
  const selected = ta.value.slice(ta.selectionStart || 0, ta.selectionEnd || 0).trim();
  const nextNo = (activeCase?.exhibits || []).length + 1;
  const defaultPrompt =
    selected && selected.length <= 120 && !selected.includes("\n")
      ? selected
      : `Ex. P-${nextNo}: `;

  const entered = window.prompt(
    `Log exhibit to ${activeCase?.case_number || "active case"} (e.g. Ex. P-${nextNo}: Sale Deed):`,
    defaultPrompt
  );
  if (entered === null) return;

  const cleaned = entered.trim();
  if (!cleaned) {
    showToast("Please enter an exhibit description to log.", true);
    return;
  }

  const alreadyExists = (activeCase?.exhibits || []).some(
    (ex) => ex.trim().toLowerCase() === cleaned.toLowerCase()
  );

  try {
    const res = await apiJson(`/api/cases/${encodeURIComponent(state.activeCaseId)}/exhibits`, {
      method: "POST",
      body: JSON.stringify({ exhibit: cleaned }),
    });
    if (res.case) {
      const idx = state.cases.findIndex((c) => c.id === res.case.id);
      if (idx >= 0) state.cases[idx] = res.case;
      renderCasesList();
    }
    if (alreadyExists) {
      showToast(`Exhibit already recorded on ${res.case?.case_number || "case"}.`);
    } else {
      showToast(`Logged "${cleaned}" to ${res.case?.case_number || "active case"}.`);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

/* ---------- Audio File Playback & Upload Transcription ---------- */
function handleAudioFileSelected() {
  const input = $("audio-file-input");
  const player = $("uploaded-audio-player");
  const file = input.files?.[0];

  if (state.uploadedAudioUrl) {
    URL.revokeObjectURL(state.uploadedAudioUrl);
    state.uploadedAudioUrl = "";
  }

  if (!file) {
    player.pause();
    player.removeAttribute("src");
    player.classList.add("hidden");
    return;
  }

  const objUrl = URL.createObjectURL(file);
  state.uploadedAudioUrl = objUrl;
  player.src = objUrl;
  player.playbackRate = state.playbackRate || 1;
  player.classList.remove("hidden");
  showToast(`Loaded "${file.name}" — ready to play or transcribe.`);
}

function setAudioPlaybackRate(rate) {
  const numRate = Number(rate) || 1;
  state.playbackRate = numRate;
  document.querySelectorAll("[data-playback-rate]").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.playbackRate) === numRate);
  });
  const player = $("uploaded-audio-player");
  if (player) {
    player.playbackRate = numRate;
  }
}

async function transcribeUploadedAudio() {
  const input = $("audio-file-input");
  const file = input.files?.[0];
  if (!file) {
    showToast("Please choose an audio recording file first.", true);
    return;
  }

  if (!mayChangePaper()) return;
  state.uploading = true;
  const btn = $("btn-transcribe-file");
  btn.disabled = true;
  setButtonLabel(btn, "Transcribing audio...");

  try {
    const fd = new FormData();
    fd.append("audio", file);
    fd.append("mode", "smart");
    fd.append("diarize", $("audio-diarize-check").checked ? "true" : "false");
    fd.append("language_code", getDictationLanguage());

    const res = await fetch("/api/transcribe-audio", { method: "POST", headers:tabHeaders, body: fd });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.error || "Could not transcribe audio file.");
    }
    if (!data.text?.trim()) throw new Error("No speech was recognised in the recording.");
    const ta = $("order-dictation-input");
    const existing = ta.value.trim();
    const sep = existing ? "\n\n" : "";
    setEditorValue("order-dictation-input", existing + sep + data.text, { recordUndo: true });
    showToast("Recording transcribed into Judge's Dictation!");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    state.uploading = false;
    btn.disabled = Boolean(state.settings?.local_only);
    setButtonLabel(btn, "Transcribe Recording");
  }
}

/* ---------- Tab 3: Proofread & Format ---------- */
async function runFormatTranscript() {
  const rawText = $("transcript-raw-input").value.trim();
  if (!rawText) {
    showToast("Please paste or copy some notes or draft text first.", true);
    return;
  }

  if (!mayChangePaper()) return;
  const btn = $("btn-format-transcript");
  btn.disabled = true;
  setButtonLabel(btn, "Formatting record...");

  try {
    const data = await apiJson("/api/format-transcript", {
      method: "POST",
      body: JSON.stringify({
        raw_text: rawText,
        transcript_style: $("transcript-style-select").value,
        meta: getActiveMeta(),
        language_code: getDictationLanguage(),
        translate_to: getTranslateTo(),
      }),
    });
    setEditorValue("transcript-formatted-output", data.formatted_text, { recordUndo: true });
    const isAi = data.engine && !String(data.engine).startsWith("offline");
    $("transcript-engine-badge").textContent = isAi ? "AI Proofread" : "Offline Format";
    renderTranscriptReviewPanel(data.changes_made || [], data.needs_decision || []);
    showToast(data.note || "Record proofread and formatted!");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    setButtonLabel(btn, "Proofread & Format");
  }
}

/* ---------- Tab 1: Judge's Dictation -> Finished Court Paper ---------- */
async function runDraftOrder() {
  if (!mayChangePaper()) return;
  const template = state.settings.templates?.[state.orderDocType] || {};
  const closing = template.closing && confirm("Include this approved closing for this paper?\n" + template.closing)
    ? template.closing : "";
  const requestContext = JSON.stringify([getActiveMeta(),state.orderDocType]);
  const previousPaper = $("order-formatted-output").value;
  const dictatedText = $("order-dictation-input").value.trim();
  if (!dictatedText) {
    showToast("Please speak or type your dictation points first.", true);
    return;
  }

  const btn = $("btn-draft-order");
  btn.disabled = true;
  setButtonLabel(btn, "Preparing paper...");

  try {
    const data = await apiJson("/api/draft-document", {
      method: "POST",
      body: JSON.stringify({
        doc_type: state.orderDocType,
        dictated_text: dictatedText,
        meta: {...getActiveMeta(), closing_line:closing, heading:template.heading, style:template.style},
        language_code: getDictationLanguage(),
        translate_to: getTranslateTo(),
      }),
    });
    if (requestContext !== JSON.stringify([getActiveMeta(),state.orderDocType]) ||
        $("order-dictation-input").value.trim() !== dictatedText || previousPaper !== $("order-formatted-output").value) {
      return showToast("The paper changed during drafting. Review your notes and prepare it again.",true);
    }
    state.draftSource = $("order-dictation-input").value;
    $("comparison").classList.toggle("comparing", !data.engine.startsWith("offline"));
    $("compare-order").textContent = $("comparison").classList.contains("comparing") ? "Hide original" : "Compare with dictation";
    state.paperEngine = data.engine;
    const markers = new Set(findVerifyMatches(data.draft_text).map((match) => match.text));
    state.orderReviewNotes = (data.please_confirm || []).filter((item) => !markers.has(item));
    setEditorValue("order-formatted-output", data.draft_text, { recordUndo: true });
    $("order-status-select").value = "Draft";
    showOrderReview(true);
    showToast(data.note || "Draft prepared for review.");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    setButtonLabel(btn, "Prepare draft");
  }
}

/* ---------- Save & Export (.docx / .txt) ---------- */
async function downloadExportedFile(endpoint, payload, fallbackFilename) {
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { ...tabHeaders, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errData = await res.json().catch(() => ({}));
    throw new Error(errData.error || "Could not create export file.");
  }
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="([^"]+)"/);
  const encoded = disp.match(/filename\*=UTF-8''([^;]+)/i);
  const filename = encoded ? decodeURIComponent(encoded[1]) : match ? match[1] : fallbackFilename;

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return filename;
}

async function downloadDocx(contentText, title, meta = getActiveMeta()) {
  const text = (contentText || "").trim();
  if (!text) {
    showToast("There is no document text to download yet.", true);
    return;
  }
  try {
    const filename = await downloadExportedFile(
      "/api/export-docx",
      {
        content_text: text,
        title,
        case_number: meta.case_number,
        confidential: meta.confidential,
      },
      "Court_Document.docx"
    );
    showToast(`Downloaded ${filename}!`);
  } catch (err) {
    showToast(err.message || "Could not download Word document.", true);
  }
}

async function downloadText(contentText, title, meta = getActiveMeta()) {
  const text = (contentText || "").trim();
  if (!text) {
    showToast("There is no document text to download yet.", true);
    return;
  }
  try {
    const filename = await downloadExportedFile(
      "/api/export-text",
      {
        content_text: text,
        title,
        case_number: meta.case_number,
      },
      "Court_Document.txt"
    );
    showToast(`Downloaded ${filename}!`);
  } catch (err) {
    showToast(err.message || "Could not download Plain Text file.", true);
  }
}

async function saveDocumentRecord(docType, title, rawText, formattedText, status = "Draft", existingId = "") {
  const meta = getActiveMeta();
  if (activeWrites || switching) throw new Error("A save is in progress.");
  activeWrites++;
  try {
    const {document: saved} = await post("/api/documents", {
      ...meta, id:existingId, revision:state.revisions[existingId], doc_type:docType, title,
      raw_text:rawText, formatted_text:formattedText, status,
      ...(docType === "Transcript" ? {} : {engine:state.paperEngine, review_notes:state.orderReviewNotes, source:state.draftSource}),
    });
    state.revisions[saved.id] = saved.revision;
    await loadDocuments();
    changed();
    showToast("Saved to Case Files.");
    return saved;
  } finally { activeWrites--; }
}

/* ---------- Tab 4: Cases & Saved Documents (Search + Filter) ---------- */
function renderCasesList() {
  const listEl = $("cases-list");
  if (!state.cases.length) {
    listEl.innerHTML = `<p class="helper-text">No cases added yet. Click <strong>Add New Case</strong> above.</p>`;
    return;
  }

  const q = state.caseSearchQuery.trim().toLowerCase();
  const todayIso = formatTodayIso();
  const todayIndia = formatTodayIndia();

  const filtered = state.cases.filter((c) => {
    if (state.caseFilter === "today") {
      const d = (c.next_hearing_date || "").trim();
      if (d !== todayIso && d !== todayIndia) return false;
    } else if (state.caseFilter === "confidential") {
      if (!c.confidential) return false;
    }
    if (q) {
      const hay = [
        c.case_number,
        c.petitioner,
        c.respondent,
        c.stage,
        c.hearing_time,
        c.court_name,
        c.judge_name,
        c.notes,
        (c.exhibits || []).join(" "),
        (c.file_index || []).map((r) => `${r.date} ${r.description} ${r.pages}`).join(" "),
        (c.chambers_notes || []).map((n) => `${n.date} ${n.note}`).join(" "),
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    listEl.innerHTML = `<p class="helper-text">No cases match the current search or filter.</p>`;
    return;
  }

  listEl.innerHTML = "";
  filtered.forEach((c) => {
    const timeLabel = (c.hearing_time || "").trim() ? ` · ${escapeHtml(c.hearing_time)}` : "";
    const idxCount = (c.file_index || []).length;
    const notesCount = (c.chambers_notes || []).length;
    const item = document.createElement("div");
    item.className = "list-item";
    item.innerHTML = `
      <div class="list-item-top">
        <span class="list-item-title">${escapeHtml(c.case_number)} — ${escapeHtml(c.petitioner)} vs. ${escapeHtml(c.respondent)}</span>
        <span>
          ${c.confidential ? `<span class="badge-conf">Confidential</span>` : ""}
          <span class="badge-muted">Next: ${escapeHtml(c.next_hearing_date || "Not set")}${timeLabel}</span>
        </span>
      </div>
      <div class="list-item-meta">
        Stage: ${escapeHtml(c.stage || "—")} · Exhibits: ${(c.exhibits || []).length} · Index: ${idxCount} · Chambers Notes: ${notesCount}
      </div>
      <div class="list-item-actions">
        <button class="btn btn-primary btn-sm" data-act="use" type="button">Start Dictation</button>
        <button class="btn btn-outline btn-sm" data-act="edit" type="button">Edit</button>
        <button class="btn btn-danger btn-sm" data-act="del" type="button">Delete</button>
      </div>
    `;
    item.querySelector('[data-act="use"]').onclick = async () => {
      if (!await switchCase(c.id)) return;
      switchTab("orders");
      showToast(`Loaded ${c.case_number}`);
    };
    item.querySelector('[data-act="edit"]').onclick = () => openCaseForm(c);
    item.querySelector('[data-act="del"]').onclick = async () => {
      if (!mayChangePaper()) return;
      if (!confirm(`Delete case ${c.case_number}?`)) return;
      try {
        await apiJson(`/api/cases/${encodeURIComponent(c.id)}`, { method: "DELETE" });
        if (state.activeCaseId === c.id) await switchCase("");
        await loadCases();
        showToast("Case deleted.");
      } catch (err) {
        showToast(err.message, true);
      }
    };
    listEl.appendChild(item);
  });
}

async function loadCases() {
  try {
    const data = await apiJson("/api/cases");
    state.cases = data.cases || [];
    $("case-recovery").classList.add("hidden");
    $("btn-new-case").disabled = false;
  } catch (err) {
    if (!Array.isArray(err.backups)) throw err;
    state.cases = [];
    const backups = $("case-backup");
    backups.replaceChildren(...err.backups.map((name) => new Option(name, name)));
    $("case-recovery-message").textContent = err.message + (err.backups.length
      ? " Choose a dated backup. A copy of the damaged file will be kept."
      : " No local backups are available. Keep the original file for manual recovery.");
    $("case-recovery").classList.remove("hidden");
    $("restore-register").disabled = !err.backups.length;
    $("btn-new-case").disabled = true;
  }

  const select = $("active-case-select");
  const prev = state.activeCaseId;
  select.innerHTML = `<option value="">Free dictation</option>`;
  state.cases.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c.id;
    opt.textContent = `${c.case_number} — ${c.petitioner} vs. ${c.respondent}`;
    select.appendChild(opt);
  });
  if (prev && state.cases.some((c) => c.id === prev)) {
    selectCaseById(prev);
  }

  renderCasesList();
}

function openCaseForm(c = null) {
  const form = $("case-form");
  form.classList.remove("hidden");
  $("case-form-title").textContent = c ? "Edit Case" : "Add New Case";
  $("case-edit-id").value = c?.id || "";
  $("case-number").value = c?.case_number || "";
  $("case-date").value = c?.next_hearing_date || "";
  $("case-time").value = c?.hearing_time || "";
  $("case-petitioner").value = c?.petitioner || "";
  $("case-respondent").value = c?.respondent || "";
  $("case-court").value = c?.court_name || state.settings?.court_name || "";
  $("case-judge").value = c?.judge_name || state.settings?.judge_name || "";
  $("case-stage").value = c?.stage || "";
  $("case-exhibits").value = (c?.exhibits || []).join("\n");
  $("case-file-index").value = (c?.file_index || [])
    .map((row) =>
      row.date || row.pages
        ? `${row.date || ""} | ${row.description || ""} | ${row.pages || ""}`
        : row.description || ""
    )
    .filter(Boolean)
    .join("\n");
  $("case-chambers-notes").value = (c?.chambers_notes || [])
    .map((row) => (row.date ? `${row.date} | ${row.note || ""}` : row.note || ""))
    .filter(Boolean)
    .join("\n");
  $("case-notes").value = c?.notes || "";
  $("case-confidential").checked = Boolean(c?.confidential);
  form.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function handleCaseSubmit(ev) {
  ev.preventDefault();
  const payload = {
    id: $("case-edit-id").value.trim(),
    case_number: $("case-number").value.trim(),
    next_hearing_date: $("case-date").value,
    hearing_time: $("case-time").value.trim(),
    petitioner: $("case-petitioner").value.trim(),
    respondent: $("case-respondent").value.trim(),
    court_name: $("case-court").value.trim(),
    judge_name: $("case-judge").value.trim(),
    stage: $("case-stage").value.trim(),
    exhibits: $("case-exhibits").value,
    file_index: $("case-file-index").value,
    chambers_notes: $("case-chambers-notes").value,
    notes: $("case-notes").value.trim(),
    confidential: $("case-confidential").checked,
  };
  try {
    const res = await apiJson("/api/cases", { method: "POST", body: JSON.stringify(payload) });
    $("case-form").classList.add("hidden");
    await loadCases();
    await switchCase(res.case.id);
    showToast("Case saved!");
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderDocumentsList() {
  const listEl = $("documents-list");
  if (!state.documents.length) {
    $("docs-count-badge").textContent = "0 saved";
    listEl.innerHTML = `<p class="helper-text">No saved transcripts or orders yet.</p>`;
    return;
  }

  const q = state.docSearchQuery.trim().toLowerCase();
  const filtered = state.documents.filter((d) => {
    if (state.docFilter !== "all" && (d.status || "") !== state.docFilter) {
      return false;
    }
    if (q) {
      const hay = [
        d.title,
        d.doc_type,
        d.case_number,
        d.petitioner,
        d.respondent,
        d.status,
        d.hearing_date,
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  $("docs-count-badge").textContent =
    filtered.length === state.documents.length
      ? `${state.documents.length} saved`
      : `${filtered.length} of ${state.documents.length} saved`;

  if (!filtered.length) {
    listEl.innerHTML = `<p class="helper-text">No saved documents match the current search or filter.</p>`;
    return;
  }

  listEl.innerHTML = "";
  filtered.forEach((d) => {
    const item = document.createElement("div");
    item.className = "list-item";
    item.innerHTML = `
      <div class="list-item-top">
        <span class="list-item-title">${escapeHtml(d.title)}</span>
        <span>
          ${d.confidential ? `<span class="badge-conf">Confidential</span>` : ""}
          <span class="badge-muted">${escapeHtml(d.status)}</span>
        </span>
      </div>
      <div class="list-item-meta">
        ${escapeHtml(d.doc_type)} · ${escapeHtml(d.case_number || "No Case No.")} · ${escapeHtml(d.hearing_date)}
      </div>
      <div class="list-item-actions">
        <button class="btn btn-primary btn-sm" data-act="open" type="button">Open</button>
        <button class="btn btn-outline btn-sm" data-act="history" type="button">History</button>
        <button class="btn btn-outline btn-sm" data-act="docx" type="button">Word (.docx)</button>
        <button class="btn btn-outline btn-sm" data-act="txt" type="button">Plain Text (.txt)</button>
        <button class="btn btn-danger btn-sm" data-act="del" type="button">Delete</button>
      </div>
    `;
    item.querySelector('[data-act="open"]').onclick = () => openPaper(d).catch(report);
    item.querySelector('[data-act="history"]').onclick = () => historyFor(d).catch(report);
    item.querySelector('[data-act="docx"]').onclick = () =>
      downloadDocx(d.formatted_text || d.raw_text, d.title, d);
    item.querySelector('[data-act="txt"]').onclick = () =>
      downloadText(d.formatted_text || d.raw_text, d.title, d);
    item.querySelector('[data-act="del"]').onclick = async () => {
      if (!mayChangePaper()) return;
      if (!confirm(`Delete saved document "${d.title}"?`)) return;
      try {
        await apiJson(`/api/documents/${encodeURIComponent(d.id)}`, { method: "DELETE" });
        for (const prop of ["currentOrderDocId","currentTranscriptDocId","currentDictateDocId"]) {
          if (state[prop] === d.id) state[prop] = "";
        }
        changed();
        await loadDocuments();
        showToast("Document deleted.");
      } catch (err) {
        showToast(err.message, true);
      }
    };
    listEl.appendChild(item);
  });
}

async function loadDocuments() {
  try {
    const data = await apiJson("/api/documents");
    state.documents = data.documents || [];
    $("documents-recovery").classList.add("hidden");
  } catch (error) {
    if (!error.backups) throw error;
    $("documents-recovery").classList.remove("hidden");
    $("document-backup").replaceChildren(...error.backups.map(name => new Option(name,name)));
    state.documents = [];
  }
  const recent = state.documents.filter(d=>d.doc_type !== "Transcript").slice(0,10);
  $("recent-papers").replaceChildren(new Option("Recent papers",""), ...recent.map(d=>new Option(d.title,d.id)));
  renderDocumentsList();
}

/* ---------- Workspace Save Actions (Shared by Buttons & Ctrl+S) ---------- */
async function saveLiveDictationDraft() {
  const text = $("dictation-textarea").value;
  if (!text.trim()) {
    showToast("There is no proceedings record text to save yet.", true);
    return;
  }
  try {
    const saved = await saveDocumentRecord(
      "Transcript",
      `Proceedings Record — ${$("meta-case-number").value.trim() || $("meta-hearing-date").value.trim() || "Undated"}`,
      text,
      text,
      "Draft",
      state.currentDictateDocId
    );
    state.currentDictateDocId = saved.id;
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveTranscriptDocument() {
  const txt = $("transcript-formatted-output").value || $("transcript-raw-input").value;
  if (!txt.trim()) {
    showToast("Please enter or proofread transcript text first.", true);
    return;
  }
  const styleVal = $("transcript-style-select").value;
  const label =
    styleVal === "deposition"
      ? "Deposition"
      : styleVal === "proofread"
        ? "Proofread Record"
        : "Record of Proceedings";
  try {
    const saved = await saveDocumentRecord(
      "Transcript",
      `${label} — ${$("meta-case-number").value.trim() || $("meta-hearing-date").value.trim() || "Undated"}`,
      $("transcript-raw-input").value,
      txt,
      "Proofread",
      state.currentTranscriptDocId
    );
    state.currentTranscriptDocId = saved.id;
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveOrderDocument(copy = false) {
  if (!mayChangePaper()) return;
  const txt = $("order-formatted-output").value;
  if (["Signed & Sealed","Ready for Judge"].includes($("order-status-select").value) &&
      (findVerifyMatches(txt).length || state.orderReviewNotes.length || $("accuracy").textContent)) {
    if (!confirm("Review flags remain. Have you verified the details and chosen the correct status?")) return;
  }
  if (!txt.trim()) {
    showToast("Please click Prepare draft first.", true);
    return;
  }
  try {
    const saved = await saveDocumentRecord(
      state.orderDocType,
      `${state.orderDocType} — ${$("meta-case-number").value.trim() || $("meta-hearing-date").value.trim() || "Undated"}`,
      $("order-dictation-input").value,
      txt,
      $("order-status-select").value,
      copy === true ? "" : state.currentOrderDocId
    );
    state.currentOrderDocId = saved.id;
  } catch (err) {
    showToast(err.message, true);
  }
}

/* ---------- Wire Up Events ---------- */
function bindEvents() {
  $("restore-register").onclick = async () => {
    const backup = $("case-backup").value;
    if (!backup || !confirm("Restore " + backup + " as the working case register?")) return;
    try {
      await apiJson("/api/cases/restore", { method: "POST", body: JSON.stringify({ backup }) });
      await loadCases();
      showToast("Case register restored.");
    } catch (err) { showToast(err.message, true); }
  };
  $("use-today").onclick = () => { $("meta-hearing-date").value = formatTodayIndia(); changed(); };
  $("local-only").onchange = async (event) => {
    const toggle = event.target;
    toggle.disabled = true;
    stopDictation();
    stopReadAloud();
    try {
      state.settings = await apiJson("/api/settings", {
        method: "POST", body: JSON.stringify({ local_only: toggle.checked }),
      });
      localStorage.setItem("steno_privacy_changed", String(Date.now()));
      await loadSettings();
    } catch (err) {
      toggle.checked = Boolean(state.settings?.local_only);
      showToast(err.message, true);
    } finally {
      toggle.disabled = false;
    }
  };
  window.addEventListener("storage", async (event) => {
    if (event.key === "steno_privacy_changed") {
      stopDictation();
      stopReadAloud();
      try { await loadSettings(); } catch (err) { showToast(err.message, true); }
    }
  });
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    btn.addEventListener("keydown", (event) => {
      const tabs = Array.from(btn.parentElement.querySelectorAll(".tab-btn"));
      const index = tabs.indexOf(btn);
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
      if (!step && event.key !== "Home" && event.key !== "End") return;
      event.preventDefault();
      let next = (index + (step || 0) + tabs.length) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      switchTab(tabs[next].dataset.tab);
      tabs[next].focus();
    });
  });

  $("btn-font-toggle").addEventListener("click", toggleFontSize);
  $("btn-ai-status").addEventListener("click", () => switchTab("settings"));
  $("btn-toggle-case-details").addEventListener("click", () =>
    $("case-header-drawer").classList.toggle("hidden")
  );
  $("active-case-select").addEventListener("change", (e) => switchCase(e.target.value));

  // Mode toggle (Tab 2 Proceedings)
  document.querySelectorAll("[data-capture-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.captureMode = btn.dataset.captureMode;
      document.querySelectorAll("[data-capture-mode]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
    });
  });

  // Mic & Pause buttons (Tab 1 Judge's Dictation + Tab 2 Proceedings)
  $("btn-order-mic").addEventListener("click", () => startDictation("order"));
  $("btn-order-mic-pause").addEventListener("click", togglePauseDictation);
  $("btn-mic-toggle").addEventListener("click", () => startDictation("dictation"));
  $("btn-mic-pause").addEventListener("click", togglePauseDictation);

  // Editor input listeners (Live Stats + Undo history)
  Object.keys(EDITORS).forEach((editorId) => {
    const el = $(editorId);
    if (el) {
      el.addEventListener("input", () => handleEditorInput(editorId));
    }
  });

  // Tab 1: Judge's Dictation Controls & Audio Upload
  document.querySelectorAll("[data-doc-type]").forEach((btn) => {
    btn.addEventListener("click", () => selectOrderType(btn));
  });
  for (const id of ["dictation-language-select", "translate-to-select", "voice-engine-select"]) {
    $(id).addEventListener("change", updateVoiceSummary);
  }

  document.querySelectorAll("[data-order-stamp]").forEach((btn) => {
    btn.addEventListener("click", () =>
      insertTextAtCursor($("order-dictation-input"), btn.dataset.orderStamp, {
        prependNewlineIfNeeded: true,
      })
    );
  });

  $("btn-order-sample").addEventListener("click", () => {
    const sample =
      "Heard Ld. counsel for petitioner and Ld. counsel for respondent. Perused the affidavit filed in I.A. No. 2 of 2026 u/o 6 rule 17 CPC. " +
      "No serious prejudice will be caused if amendment is permitted. Accordingly, I.A. is allowed subject to payment of costs of Rs. 500 to respondent. " +
      "Post the suit on 18.12.2026 for filing amended plaint.";
    if ($("order-dictation-input").value.trim() && !confirm("Replace the current notes with the practice dictation?")) return;
    if (!mayChangePaper()) return;
    resetPaper();
    switchTab("orders");
    setEditorValue("order-dictation-input", sample, { recordUndo: true });
    $("order-dictation-input").focus();
    showToast("Sample Judge dictation loaded! Click 'Prepare draft'.");
  });

  $("btn-order-input-undo").addEventListener("click", () => undoEditor("order-dictation-input"));

  $("btn-order-clear").addEventListener("click", () => {
    if (!mayChangePaper()) return;
    if ($("order-dictation-input").value && !confirm("Clear the Judge's dictation box?")) return;
    setEditorValue("order-dictation-input", "", { recordUndo: true });
  });

  $("btn-draft-order").addEventListener("click", runDraftOrder);
  $("btn-order-next-verify").addEventListener("click", () =>
    jumpToNextVerify("order-formatted-output")
  );
  $("btn-order-read-aloud").addEventListener("click", () =>
    toggleReadAloud("btn-order-read-aloud", "order-formatted-output")
  );
  $("btn-order-undo").addEventListener("click", () => undoEditor("order-formatted-output"));
  $("btn-save-order").addEventListener("click", saveOrderDocument);
  $("btn-order-docx").addEventListener("click", () =>
    downloadDocx($("order-formatted-output").value, state.orderDocType.replace(/\s+/g, "_"))
  );
  $("btn-order-txt").addEventListener("click", () =>
    downloadText($("order-formatted-output").value, state.orderDocType.replace(/\s+/g, "_"))
  );
  $("btn-copy-order").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("order-formatted-output").value);
      showToast("Copied court paper!");
    } catch (_e) {
      showToast("Could not copy automatically — please select and press Ctrl+C.", true);
    }
  });

  // Audio upload & playback speed
  $("audio-file-input").addEventListener("change", handleAudioFileSelected);
  $("uploaded-audio-player").addEventListener("loadedmetadata", (e) => {
    e.target.playbackRate = state.playbackRate || 1;
  });
  document.querySelectorAll("[data-playback-rate]").forEach((btn) => {
    btn.addEventListener("click", () => setAudioPlaybackRate(btn.dataset.playbackRate));
  });
  $("btn-transcribe-file").addEventListener("click", transcribeUploadedAudio);

  // Tab 2: Record of Proceedings
  document.querySelectorAll("[data-insert]").forEach((btn) => {
    btn.addEventListener("click", () =>
      insertTextAtCursor($("dictation-textarea"), btn.dataset.insert, {
        prependNewlineIfNeeded: false,
        applyProceedingsTimestamp: Boolean($("proceedings-timestamp-check")?.checked),
      })
    );
  });

  $("btn-end-record").addEventListener("click", () =>
    insertTextAtCursor($("dictation-textarea"), "-- End of record --", {
      prependNewlineIfNeeded: true,
    })
  );
  $("btn-log-exhibit").addEventListener("click", logExhibitToActiveCase);

  $("btn-dictate-expand").addEventListener("click", expandDictationShorthand);
  $("btn-dictate-undo").addEventListener("click", () => undoEditor("dictation-textarea"));
  $("btn-dictate-find-toggle").addEventListener("click", () => toggleFindReplaceBar());
  $("btn-find-close").addEventListener("click", () => toggleFindReplaceBar(false));
  $("btn-find-next").addEventListener("click", findNextInDictation);
  $("btn-replace-all").addEventListener("click", replaceAllInDictation);
  $("find-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      findNextInDictation();
    }
  });
  $("btn-dictate-read-aloud").addEventListener("click", () =>
    toggleReadAloud("btn-dictate-read-aloud", "dictation-textarea")
  );

  $("btn-dictate-sample").addEventListener("click", () => {
    const sample =
      "JUDGE: Call the witness PW-1.\n" +
      "[witness sworn in]\n" +
      "WITNESS: I am the plaintiff in the present suit. On 14.03.2021 I executed the sale deed [exhibit marked: Ex. P-1].\n" +
      "COUNSEL FOR RESPONDENT: Q: Did you issue any prior legal notice u/s 80 CPC before filing this suit?\n" +
      "WITNESS: A: Yes, the legal notice dated 08.01.2026 was sent by registered post.\n" +
      "JUDGE: Cross-examination deferred at request of Ld. counsel for deft. Matter adj. to 18.12.2026.\n" +
      "-- End of record --";
    setEditorValue("dictation-textarea", sample, { recordUndo: true });
    showToast("Sample proceedings loaded! Click 'Send to Proofread & Format' to review.");
  });

  $("btn-dictate-clear").addEventListener("click", () => {
    if ($("dictation-textarea").value && !confirm("Clear the proceedings record box?")) return;
    setEditorValue("dictation-textarea", "", { recordUndo: true });
    state.currentDictateDocId = "";
  });

  $("btn-send-to-transcript").addEventListener("click", () => {
    $("transcript-raw-input").value = $("dictation-textarea").value;
    switchTab("transcript");
  });

  $("btn-send-to-orders").addEventListener("click", () => {
    setEditorValue("order-dictation-input", $("dictation-textarea").value, { recordUndo: true });
    switchTab("orders");
  });

  $("btn-dictate-save").addEventListener("click", saveLiveDictationDraft);
  $("btn-dictate-docx").addEventListener("click", () =>
    downloadDocx($("dictation-textarea").value, "Record_of_Proceedings")
  );
  $("btn-dictate-txt").addEventListener("click", () =>
    downloadText($("dictation-textarea").value, "Record_of_Proceedings")
  );

  // Tab 3: Proofread & Format
  $("btn-pull-from-live").addEventListener("click", () => {
    $("transcript-raw-input").value = $("dictation-textarea").value;
    showToast("Copied notes from Record of Proceedings.");
  });
  $("btn-format-transcript").addEventListener("click", runFormatTranscript);
  $("btn-transcript-next-verify").addEventListener("click", () =>
    jumpToNextVerify("transcript-formatted-output")
  );
  $("btn-transcript-read-aloud").addEventListener("click", () =>
    toggleReadAloud("btn-transcript-read-aloud", "transcript-formatted-output")
  );
  $("btn-transcript-undo").addEventListener("click", () =>
    undoEditor("transcript-formatted-output")
  );
  $("btn-save-transcript").addEventListener("click", saveTranscriptDocument);
  $("btn-transcript-docx").addEventListener("click", () =>
    downloadDocx($("transcript-formatted-output").value, "Proofread_Record")
  );
  $("btn-transcript-txt").addEventListener("click", () =>
    downloadText($("transcript-formatted-output").value, "Proofread_Record")
  );
  $("btn-copy-transcript").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("transcript-formatted-output").value);
      showToast("Copied proofread record!");
    } catch (_e) {
      showToast("Could not copy automatically — please select and press Ctrl+C.", true);
    }
  });

  // Print buttons
  let reviewWasClosed = false;
  window.addEventListener("beforeprint", () => {
    if ($("tab-orders").classList.contains("active") && !$("order-review").open) {
      reviewWasClosed = true;
      $("order-review").open = true;
    }
  });
  window.addEventListener("afterprint", () => {
    if (reviewWasClosed) $("order-review").open = false;
    reviewWasClosed = false;
  });
  document.querySelectorAll(".btn-print-page").forEach((btn) => {
    btn.addEventListener("click", () => btn.closest("#tab-orders") ? previewOrder() : window.print());
  });

  // Tab 4: Cases & Documents Search/Filter + Form
  $("btn-new-case").addEventListener("click", () => openCaseForm(null));
  $("btn-cancel-case").addEventListener("click", () => $("case-form").classList.add("hidden"));
  $("case-form").addEventListener("submit", handleCaseSubmit);

  $("case-search-input").addEventListener("input", (e) => {
    state.caseSearchQuery = e.target.value;
    renderCasesList();
  });
  document.querySelectorAll("[data-case-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.caseFilter = btn.dataset.caseFilter;
      document.querySelectorAll("[data-case-filter]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderCasesList();
    });
  });

  $("doc-search-input").addEventListener("input", (e) => {
    state.docSearchQuery = e.target.value;
    renderDocumentsList();
  });
  document.querySelectorAll("[data-doc-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.docFilter = btn.dataset.docFilter;
      document.querySelectorAll("[data-doc-filter]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderDocumentsList();
    });
  });

  // Tab 5: Privacy Notice, Settings & Personal Shorthand Dictionary
  $("btn-dismiss-privacy-notice").addEventListener("click", () => {
    $("privacy-notice-box").classList.add("hidden");
    localStorage.setItem("steno_hide_privacy_notice", "1");
  });
  $("btn-save-test-key").addEventListener("click", saveAndTestApiKey);
  $("btn-clear-key").addEventListener("click", clearApiKey);
  $("btn-save-court-defaults").addEventListener("click", saveCourtDefaults);
  $("btn-add-shorthand").addEventListener("click", addShorthandEntry);
  $("shorthand-full-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addShorthandEntry();
    }
  });

  // Global keyboard shortcuts (Ctrl+S saves active draft/document; Escape closes Find & Replace)
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("find-replace-bar").classList.contains("hidden")) {
      toggleFindReplaceBar(false);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") {
      const activePanel = document.querySelector(".tab-panel.active")?.id;
      if (!activePanel) return;
      e.preventDefault();
      if (activePanel === "tab-orders") {
        saveOrderDocument();
      } else if (activePanel === "tab-dictate") {
        saveLiveDictationDraft();
      } else if (activePanel === "tab-transcript") {
        saveTranscriptDocument();
      } else if (activePanel === "tab-records" && !$("case-form").classList.contains("hidden")) {
        $("case-form").requestSubmit();
      } else if (activePanel === "tab-settings") {
        saveCourtDefaults();
      }
    }
  });

  window.addEventListener("beforeunload", () => {
    stopReadAloud();
    if (state.uploadedAudioUrl) {
      URL.revokeObjectURL(state.uploadedAudioUrl);
      state.uploadedAudioUrl = "";
    }
  });
}

async function init() {
  const today = new Date();
  $("desk-date").dateTime = formatTodayIso();
  $("desk-date").textContent = today.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  if (localStorage.getItem("steno_font_large") === "0") {
    document.body.classList.remove("font-large");
    $("font-size-label").textContent = "Normal";
  }
  if (localStorage.getItem("steno_hide_privacy_notice") === "1") {
    $("privacy-notice-box")?.classList.add("hidden");
  }

  switchTab("orders");

  bindEvents();
  try {
    await loadSettings();
    await loadCases();
    await loadDocuments();
  } catch (err) {
    showToast(`Startup warning: ${err.message}`, true);
  }
}
