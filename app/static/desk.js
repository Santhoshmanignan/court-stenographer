/* Per-case recovery and court paper review. */
const fields = ["order-dictation-input", "order-formatted-output", "dictation-textarea",
  "transcript-raw-input", "transcript-formatted-output", "order-status-select", "transcript-style-select"];
const headerFields = {court_name:"meta-court-name", case_number:"meta-case-number",
  judge_name:"meta-judge-name", hearing_date:"meta-hearing-date", petitioner:"meta-petitioner", respondent:"meta-respondent"};
const endpoints = (resource, id = state.activeCaseId) => "/api/" + resource + "?case=" + encodeURIComponent(id);
const post = (url, data) => apiJson(url, {method:"POST", body:JSON.stringify(data)});
let loaded = false;
let switching = false;
let pendingSaves = Promise.resolve();
let saveTimer;
let version;
let dirty = false;
let savingRecovery = 0;
let access;
let lastActivity = Date.now();
let activeWrites = 0;
const report = error => showToast(error.message, true);

function snapshot() {
  return {
    meta: getActiveMeta(), values: Object.fromEntries(fields.map(id => [id, $(id).value])),
    type: state.orderDocType, notes: state.orderReviewNotes, engine: state.paperEngine,
    orderId: state.currentOrderDocId, transcriptId: state.currentTranscriptDocId,
    liveId: state.currentDictateDocId, revisions: state.revisions,
    source: state.draftSource, reviewed: $("order-review").open,
  };
}

function changed() {
  if (!loaded) return;
  dirty = true;
  $("recovery-state").textContent = "Saving…";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => flushDraft().catch(report), 320);
}

function flushDraft() {
  clearTimeout(saveTimer);
  if (!loaded || !dirty) return pendingSaves;
  const data = snapshot();
  const url = endpoints("workspace");
  dirty = false;
  savingRecovery++;
  pendingSaves = pendingSaves.catch(() => {}).then(async () => {
    try {
      const saved = await post(url, {...data, version});
      version = saved.version;
      if (!dirty) $("recovery-state").textContent = "Saved for recovery";
    } catch (error) {
      dirty = true;
      $("recovery-state").textContent = "Recovery save failed";
      throw error;
    } finally { savingRecovery--; }
  });
  return pendingSaves;
}

function setHeader(meta) {
  for (const [name, id] of Object.entries(headerFields)) $(id).value = meta[name] || "";
  $("meta-confidential").checked = Boolean(meta.confidential);
  applyDefaultsToMeta();
}

function restoreWorkspace(draft) {
  loaded = false;
  version = draft.version;
  state.currentOrderDocId = draft.orderId || "";
  state.currentTranscriptDocId = draft.transcriptId || "";
  state.currentDictateDocId = draft.liveId || "";
  state.revisions = draft.revisions || {};
  state.orderReviewNotes = draft.notes || [];
  state.paperEngine = draft.engine || "";
  state.draftSource = draft.source || "";
  if (draft.meta) setHeader(draft.meta);
  $("comparison").classList.remove("comparing");
  $("compare-order").textContent = "Compare with dictation";
  const choice = [...document.querySelectorAll("[data-doc-type]")].find(b => b.dataset.docType === draft.type);
  selectOrderType(choice || document.querySelector("[data-doc-type]"));
  for (const id of fields) {
    const value = draft.values?.[id] ?? $(id).options?.[0]?.value ?? "";
    if (EDITORS[id]) setEditorValue(id, value, {resetUndo:true});
    else $(id).value = value;
  }
  $("order-review").open = Boolean(draft.reviewed && $("order-formatted-output").value);
  renderTranscriptReviewPanel([], findVerifyMatches($("transcript-formatted-output").value).map(m => m.text));
  $("recovery-state").textContent = version ? "Recovered draft" : "";
  $("keep-audio").checked = false;
  $("audio-file-input").value = "";
  if (state.uploadedAudioUrl) URL.revokeObjectURL(state.uploadedAudioUrl);
  $("uploaded-audio-player").removeAttribute("src");
  $("uploaded-audio-player").classList.add("hidden");
  $("clips").replaceChildren();
  loaded = true;
  reviewChanges();
  loadClips().catch(report);
}

function mayChangePaper() {
  if (state.isRecording || state.micStarting || switching || activeWrites || $("btn-draft-order").disabled ||
      $("btn-format-transcript").disabled || state.uploading) {
    showToast("Finish the current recording or operation first.", true);
    return false;
  }
  return true;
}

async function switchCase(id, initial = false) {
  $("active-case-select").value = state.activeCaseId;
  if (!initial && !mayChangePaper()) return false;
  if (!initial && id === state.activeCaseId) return true;
  switching = true;
  $("tab-orders").inert = true;
  $("tab-dictate").inert = true;
  $("tab-transcript").inert = true;
  try {
    await flushDraft();
    const draft = await apiJson(endpoints("workspace", id));
    await flushDraft();
    stopReadAloud();
    selectCaseById(id);
    restoreWorkspace(draft);
    localStorage.setItem("desk_last_case"+(window.deskTab || ""), id);
    return true;
  } catch (error) {
    report(error);
    return false;
  } finally {
    switching = false;
    $("tab-orders").inert = false;
    $("tab-dictate").inert = false;
    $("tab-transcript").inert = false;
  }
}

function resetPaper() {
  state.orderReviewNotes = [];
  state.draftSource = "";
  state.paperEngine = "";
  state.currentOrderDocId = "";
  $("order-status-select").value = "Draft";
  for (const id of fields.slice(0,2)) setEditorValue(id, "", {resetUndo:true});
  $("order-review").open = false;
  $("meta-hearing-date").value = "";
  if (!state.activeCaseId) setHeader({});
  $("order-dictation-input").focus();
  changed();
}

async function newPaper() {
  if (!mayChangePaper()) return;
  const raw = $("order-dictation-input").value;
  const formatted = $("order-formatted-output").value;
  if (raw.trim() || formatted.trim()) {
    if (!confirm("Save the current work as a separate copy before starting a new dictation? Cancel keeps this paper open.")) return;
    await saveDocumentRecord(state.orderDocType, state.orderDocType + " — " + (getActiveMeta().case_number || "Undated"),
      raw, formatted, "Draft");
  }
  resetPaper();
}

async function openPaper(doc, copy = false) {
  if (!mayChangePaper()) return;
  if (!await switchCase(doc.case_id || "")) return;
  const transcript = ["Transcript","Proceedings"].includes(doc.doc_type);
  const current = transcript ? state.currentTranscriptDocId : state.currentOrderDocId;
  const input = $(transcript ? "transcript-raw-input" : "order-dictation-input").value;
  const output = $(transcript ? "transcript-formatted-output" : "order-formatted-output").value;
  if ((input || output) && (current !== doc.id || input !== doc.raw_text || output !== doc.formatted_text)
      && !confirm("Replace the open notes and draft with this saved version?")) return;
  stopReadAloud();
  setHeader(doc);
  state.revisions[doc.id] = doc.revision || 1;
  if (transcript) {
    state.currentTranscriptDocId = copy ? "" : doc.id;
    $("transcript-raw-input").value = doc.raw_text || "";
    setEditorValue("transcript-formatted-output", doc.formatted_text || doc.raw_text, {resetUndo:true});
    renderTranscriptReviewPanel([],findVerifyMatches(doc.formatted_text).map(m=>m.text));
    switchTab("transcript");
  } else {
    state.currentOrderDocId = copy ? "" : doc.id;
    const kind = LEGACY_DOC_TYPE_MAP[doc.doc_type] || doc.doc_type;
    const button = [...document.querySelectorAll("[data-doc-type]")].find(b=>b.dataset.docType===kind);
    if (button) selectOrderType(button);
    state.orderReviewNotes = doc.review_notes || [];
    state.paperEngine = doc.engine || "";
    state.draftSource = doc.source || doc.raw_text || "";
    setEditorValue("order-dictation-input",doc.raw_text || "",{resetUndo:true});
    setEditorValue("order-formatted-output",doc.formatted_text || "",{resetUndo:true});
    $("order-status-select").value = copy ? "Draft" : doc.status;
    switchTab("orders");
    if (doc.formatted_text) showOrderReview(true);
    else $("order-review").open = false;
  }
  changed();
}

async function historyFor(doc) {
  const {versions} = await apiJson("/api/revisions?id=" + encodeURIComponent(doc.id));
  const list = $("history-list");
  list.replaceChildren();
  for (const item of versions.length ? versions : [doc]) {
    const button = document.createElement("button");
    button.className = "btn btn-outline";
    button.textContent = "Open copy · Revision " + (item.revision || 1) + " · " + new Date(item.updated_at).toLocaleString("en-IN");
    button.onclick = () => { $("history-dialog").close(); openPaper(item,true).catch(report); };
    list.append(button);
  }
  $("history-dialog").showModal();
}

function reviewChanges() {
  const notes = $("order-dictation-input").value;
  const source = state.draftSource || notes;
  const paper = $("order-formatted-output").value;
  $("source-notes").textContent = source;
  $("paper-engine").textContent = state.paperEngine || "";
  const issues = [];
  if (paper && source !== notes) issues.push("Notes changed after drafting. Check the latest wording.");
  if (paper) {
    const tokens = /\b(?:IPC|BNS|CrPC|BNSS|BSA|Evidence Act|allowed|dismissed|rejected|granted|refused|adjourned|directed|denied|not|shall|must|lakhs?|crores?)\b|[\p{N}]+(?:[.,/-][\p{N}]+)*/giu;
    const extract = text => {
      const names = text.match(/\b[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)+/g) || [];
      return new Set([...names, ...(text.match(tokens) || [])].map(x=>x.toLowerCase()));
    };
    const original = extract(source);
    const result = extract(paper.replace(/^\d+\.\s/gm,"").split("--- TRANSLATION")[0]);
    const missing = [...original].filter(x => !result.has(x));
    const added = [...result].filter(x => !original.has(x));
    const directions = /\b(?:allowed|dismissed|rejected|granted|refused|adjourned|directed|denied|not|shall|must|pronounced|sealed|served)\b/gi;
    const verbs = text => (text.match(directions) || []).join(" ").toLowerCase();
    if (verbs(source) !== verbs(paper.split("--- TRANSLATION")[0])) {
      issues.push("Check operative directions, negations and procedural statements against the dictation.");
    }
    if (missing.length) issues.push("Check missing wording or figures — " + missing.join(", "));
    if (added.length) issues.push("Check added wording or figures — " + added.join(", "));
    for (const name of [getActiveMeta().petitioner, getActiveMeta().respondent]) {
      if (name && !paper.includes(name)) issues.push("Check party name — " + name);
    }
  }
  $("accuracy").textContent = issues.join("\n");
  $("accuracy").classList.toggle("hidden", !issues.length);
}

function previewOrder() {
  const text = $("order-formatted-output").value;
  if (!text.trim()) return showToast("Prepare a draft first.");
  const pages = $("pages");
  pages.replaceChildren();
  $("preview-dialog").showModal();
  function addPage() {
    const page = document.createElement("article");
    page.className = "a4";
    pages.append(page);
    return page;
  }
  // Bound layout measurements per page even for long judgments.
  const words = text.match(/\S+|[^\S\n]+|\n/g) || [];
  let start = 0;
  while (start < words.length) {
    const page = addPage();
    let low = start, high = Math.min(words.length, start + 1024);
    let bounded = false;
    while (low < high) {
      const end = Math.ceil((low + high) / 2);
      page.textContent = words.slice(start, end).join("");
      if (page.scrollHeight > page.clientHeight + 1) {
        high = end - 1;
        bounded = true;
      } else if (!bounded && end === high && high < words.length) {
        low = end;
        high = Math.min(words.length, start + (end - start) * 2);
      } else low = end;
    }
    const end = Math.max(start + 1, low);
    page.textContent = words.slice(start, end).join("");
    start = end;
  }
}

function applyVoiceCommand(text) {
  if (state.activeTarget !== "order" || !state.commandMode) return false;
  const command = text.trim().toLowerCase().replace(/[.!?]+$/, "");
  const input = $("order-dictation-input");
  const current = input.value.trimEnd();
  if (command === "new paragraph") setEditorValue(input.id,current + "\n\n");
  else if (command === "full stop") setEditorValue(input.id,current + ".");
  else if (command === "undo last sentence") {
    const previous = current.replace(/[^.!?।\n]+[.!?।]*$/u,"").trimEnd();
    setEditorValue(input.id,previous);
  } else if (command === "pause dictation") {
    if (!state.isPaused && !state.finishingMic) togglePauseDictation();
  } else return false;
  return true;
}

function meter(samples) {
  if (state.activeTarget !== "order") return;
  const canvas = $("waveform");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle = "#efcf91";
  for (let i=0; i<80; i++) {
    const offset = Math.floor(i*samples.length/80);
    const size = Math.min(65,2+Math.abs(samples[offset])*300);
    ctx.fillRect(i*6,33-size/2,3,size);
  }
}

async function loadClips() {
  const id = state.activeCaseId;
  const {clips} = await apiJson(endpoints("clips",id));
  if (id !== state.activeCaseId) return;
  const box = $("clips");
  box.replaceChildren();
  box.classList.toggle("hidden",!clips.length);
  for (const name of clips) {
    const row = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = "Replay " + name.slice(0,19).replace("_"," ");
    const player = document.createElement("audio");
    const url = endpoints("clips",id) + "&name=" + encodeURIComponent(name);
    player.controls = true;
    player.preload = "none";
    player.src = url + (tabQuery ? "&"+tabQuery : "");
    const remove = document.createElement("button");
    remove.className = "btn btn-outline btn-sm";
    remove.textContent = "Delete recording";
    remove.onclick = async () => {
      if (!confirm("Permanently delete this recording?")) return;
      try { await apiJson(url,{method:"DELETE"}); await loadClips(); } catch (error) { report(error); }
    };
    row.append(label,player,remove);
    box.append(row);
  }
}

function recordClip(stream) {
  if (state.activeTarget !== "order" || !$("keep-audio").checked) return;
  const url = endpoints("clips");
  const chunks = [];
  try {
    const recorder = new MediaRecorder(stream);
    state.clipRecorder = recorder;
    recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
    recorder.onstop = async () => {
      if (!chunks.length) return;
      try {
        const result = await fetch(url,{method:"POST",headers:tabHeaders,body:new Blob(chunks,{type:recorder.mimeType})});
        if (!result.ok) throw new Error("Audio could not be retained. Check disk space and recording length.");
        await loadClips();
      } catch (error) { report(error); }
    };
    recorder.start(1000);
  } catch (error) { showToast("Audio retention unavailable. " + error.message,true); }
}

function reconnectMic(mode) {
  if (state.retries >= 2 || state.finishingMic || state.isPaused || !state.isRecording) {
    stopDictation("Connection lost. Check the last words before continuing.");
    return;
  }
  const session = state.micSession;
  releaseAudioHardware();
  state.retries++;
  updateMicUI(true,"Connection lost. Pause speaking while reconnecting…");
  setTimeout(async () => {
    if (session !== state.micSession || state.finishingMic || state.isPaused || state.ws) return;
    state.smartPrefix = getTargetTextarea().value;
    state.smartSnapshotTaken = false;
    await startGeminiLiveMic(mode);
  }, 800*state.retries);
}

function templates() {
  const selected = state.settings.templates?.[$("template-kind").value] || {};
  for (const prop of ["heading","closing","style"]) $("template-"+prop).value = selected[prop] || "";
}

function bindPreferences() {
  const choices = $("template-kind");
  for (const button of document.querySelectorAll("[data-doc-type]")) choices.add(new Option(button.textContent,button.dataset.docType));
  choices.onchange = templates;
  templates();
  $("save-template").onclick = async () => {
    const template = {};
    for (const prop of ["heading","closing","style"]) template[prop] = $("template-"+prop).value.trim();
    try {
      state.settings = await post("/api/settings",{templates:{...state.settings.templates,[choices.value]:template}});
      showToast("Template saved.");
    } catch (error) { report(error); }
  };
  $("model").value = state.settings.text_model;
  $("model").onchange = async () => {
    try { state.settings = await post("/api/settings",{text_model:$("model").value}); }
    catch (error) { $("model").value = state.settings.text_model; report(error); }
  };
  for (const [kind,label] of Object.entries({key:"Flash-Lite key test",text:"Drafting model",live:"Live microphone connection",audio:"Recording transcription"})) {
    const button = document.createElement("button");
    const result = document.createElement("span");
    button.className = "btn btn-outline btn-sm";
    button.textContent = label;
    button.onclick = async () => {
      button.disabled = true;
      result.textContent = "Checking…";
      try { result.textContent = (await post("/api/test-model",{kind})).message; }
      catch (error) { result.textContent = error.message; }
      finally { button.disabled = false; }
    };
    $("model-tests").append(button,result);
  }
  $("theme").value = localStorage.getItem("desk_theme") || "light";
  $("theme").onchange = () => {
    document.body.dataset.theme = $("theme").value;
    localStorage.setItem("desk_theme",$("theme").value);
  };
  $("theme").onchange();
  $("text-size").value = localStorage.getItem("desk_size") || (document.body.classList.contains("font-large") ? 20 : 17);
  $("text-size").oninput = () => {
    document.body.style.setProperty("--desk-size",$("text-size").value+"px");
    localStorage.setItem("desk_size",$("text-size").value);
  };
  $("text-size").oninput();
  $("btn-font-toggle").addEventListener("click", () => {
    $("text-size").value = document.body.classList.contains("font-large") ? 20 : 17;
    $("text-size").oninput();
  });
}

async function lockDesk() {
  if (state.isRecording || state.micStarting) stopDictation("Desk locked.");
  stopReadAloud();
  try { await flushDraft(); } catch (error) {
    report(error);
    if (window.deskTab && Date.now()-lastActivity < 900000 &&
        !confirm("Your last changes could not be saved. Sign out anyway?")) return;
  }
  dirty = false;
  document.body.inert = true;
  document.body.style.visibility = "hidden";
  try { await post("/api/access",{action:"lock"}); }
  finally { location.reload(); }
}

function bindProtection() {
  $("lock-now").classList.toggle("hidden",!access.enabled);
  $("lock-now").onclick = lockDesk;
  $("enable-protection").classList.toggle("hidden",access.enabled);
  $("protection-status").textContent = access.enabled ? "Encryption enabled. Desk locks after 15 minutes of inactivity." : "";
  if (window.deskTab) {
    $("lock-now").textContent = "Sign out";
    $("lock-now").title = access.email;
    $("protection-status").textContent = access.email + " · Signs out after 15 minutes of inactivity.";
    $("protection-status").closest("details").querySelector("p:last-child").hidden = true;
  }
  $("enable-lock").onclick = async () => {
    const pin = $("new-pin").value;
    if (pin !== $("confirm-pin").value || pin.length < 8) return showToast("Enter matching PINs of at least eight characters.",true);
    if (!mayChangePaper() || !confirm("Encrypt this desk now? Store your PIN securely before continuing.")) return;
    try {
      await flushDraft();
      await post("/api/access",{action:"enable",pin});
      location.reload();
    } catch (error) { report(error); }
  };
  $("protect-key").classList.toggle("hidden",!state.settings.windows_credentials || Boolean(state.settings.credential_saved));
  $("protect-key").onclick = async () => {
    try {
      state.settings = await post("/api/settings",{protect_key:true});
      if (!state.settings.credential_saved) return showToast("Save a Gemini key in Settings first.",true);
      $("protect-key").classList.add("hidden");
      showToast("Key stored in Windows Credential Manager.");
    } catch (error) { report(error); }
  };
  if (!access.enabled) return;
  for (const event of ["pointerdown","keydown","input","wheel"]) {
    document.addEventListener(event,()=>{ lastActivity = Date.now(); },{passive:true});
  }
  setInterval(async () => {
    if (state.isRecording && !state.isPaused) lastActivity = Date.now();
    if (Date.now()-lastActivity >= 900000) return lockDesk();
    try {
      const result = await apiJson("/api/access");
      if (result.locked) location.reload();
      else if (Date.now()-lastActivity < 60000) await apiJson("/api/keepalive");
    } catch (error) { report(error); }
  },30000);
}

function bindDesk() {
  bindProtection();
  bindPreferences();
  $("new-order").onclick = () => newPaper().catch(report);
  $("recent-papers").onchange = event => {
    const doc = state.documents.find(d=>d.id===event.target.value);
    event.target.value = "";
    if (doc) openPaper(doc).catch(report);
  };
  $("focus-order").onclick = () => {
    const focus = document.body.classList.toggle("focused");
    $("focus-order").setAttribute("aria-pressed", String(focus));
    $("focus-order").textContent = focus ? "Exit focus" : "Focus mode";
  };
  $("compare-order").onclick = () => {
    const compare = $("comparison").classList.toggle("comparing");
    $("compare-order").textContent = compare ? "Hide original" : "Compare with dictation";
  };
  $("copy-revision").onclick = () => saveOrderDocument(true);
  $("preview-order").onclick = previewOrder;
  $("preview-print").onclick = () => window.print();
  $("restore-documents").onclick = async () => {
    if (!confirm("Restore this document register and preserve the damaged copy?")) return;
    try {
      await post("/api/revisions",{name:$("document-backup").value});
      await loadDocuments();
    } catch (error) { report(error); }
  };
  document.addEventListener("keydown",event=>{
    if (event.key==="Escape" && document.body.classList.contains("focused")) $("focus-order").click();
    if (!event.altKey || event.repeat || !$("tab-orders").classList.contains("active") || document.querySelector("dialog[open]")) return;
    const button = {m:"btn-order-mic",p:"btn-order-mic-pause",d:"btn-draft-order"}[event.key.toLowerCase()];
    if (button) { event.preventDefault(); $(button).click(); }
  });
  for (const id of [...Object.values(headerFields),"meta-confidential","transcript-raw-input","order-status-select","transcript-style-select"]) {
    $(id).addEventListener("input",changed);
  }
  document.addEventListener("visibilitychange",()=>{ if (document.hidden) flushDraft().catch(report); });
  window.addEventListener("beforeunload",event=>{
    if (dirty || savingRecovery || state.isRecording || activeWrites) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
}

async function startDesk() {
  access = await apiJson("/api/access");
  if (access.locked) {
    $("unlock").showModal();
    $("unlock").oncancel = event => event.preventDefault();
    $("unlock-form").onsubmit = async event => {
      event.preventDefault();
      try {
        await post("/api/access",{action:"unlock",pin:$("unlock-pin").value});
        location.reload();
      } catch (error) { $("unlock-error").textContent = error.message; }
    };
    return;
  }
  await init();
  bindDesk();
  const last = localStorage.getItem("desk_last_case"+(window.deskTab || ""));
  const id = state.cases.some(c=>c.id===last) ? last : "";
  if (!await switchCase(id,true)) return;
  if (!window.deskTab && !id && !version) {
    for (const [key,field] of [["steno_draft_order",fields[0]],["steno_draft_dictation",fields[2]]]) {
      const previous = localStorage.getItem(key);
      if (previous) {
        setEditorValue(field,previous,{resetUndo:true});
        await flushDraft();
        localStorage.removeItem(key);
      }
    }
  }
}
if (window.deskTab) {
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
}
startDesk().catch(report);
