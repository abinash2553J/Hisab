const $ = (id) => document.getElementById(id);

const current = {
  scanId: null,
  stateVersion: 0,
  audioAvailable: true,
  requestNo: 0,
  blobUrl: null,
  clips: {},
  segments: [],
  playState: { token: 0, playing: false, index: 0 },
  labLoadedScanId: null,
  voted: false,
  zoomed: false,
  edited: {},
  notes: {},
};

const GLOSSARY = {
  "en-IN": {
    heading: "Common bill terms",
    items: [
      [
        "Fixed charge",
        "Monthly base fee for keeping your connection active, charged even if you use zero units.",
      ],
      [
        "Energy charge",
        "Cost of the electricity units (kWh) you actually used during this billing period.",
      ],
      [
        "Late fee",
        "Extra penalty added if the bill is paid after the printed due date.",
      ],
      [
        "Billing period",
        "The dates or month whose usage is counted in this bill.",
      ],
    ],
  },
  "hi-IN": {
    heading: "सामान्य बिल शब्द (Glossary)",
    items: [
      [
        "फिक्स्ड चार्ज (स्थायी शुल्क)",
        "कनेक्शन चालू रखने का मासिक तय शुल्क। बिजली कम या शून्य खर्च होने पर भी यह लगता है।",
      ],
      [
        "एनर्जी चार्ज (बिजली खपत शुल्क)",
        "इस बिलिंग अवधि में आपने जितनी यूनिट (kWh) बिजली इस्तेमाल की, उसका शुल्क।",
      ],
      [
        "लेट फ़ीस (विलंब शुल्क)",
        "अंतिम तारीख के बाद बिल जमा करने पर लगने वाला अतिरिक्त जुर्माना।",
      ],
      [
        "बिलिंग अवधि",
        "वह महीना या तारीख़ों की अवधि जिसके इस्तेमाल का हिसाब इस बिल में जुड़ा है।",
      ],
    ],
  },
  "od-IN": {
    heading: "ସାଧାରଣ ବିଲ୍ ଶବ୍ଦ (Glossary)",
    items: [
      [
        "ଫିକ୍ସଡ୍ ଚାର୍ଜ (ସ୍ଥାୟୀ ଶୁଳ୍କ)",
        "ସଂଯୋଗ ଚାଲୁ ରଖିବା ପାଇଁ ମାସିକ ନିର୍ଦ୍ଧାରିତ ଶୁଳ୍କ। ଗୋଟିଏ ବି ୟୁନିଟ୍ ବ୍ୟବହାର ନ କଲେ ମଧ୍ୟ ଏହା ଦେବାକୁ ପଡ଼େ।",
      ],
      [
        "ଏନର୍ଜି ଚାର୍ଜ (ବିଦ୍ୟୁତ୍ ବ୍ୟବହାର ଶୁଳ୍କ)",
        "ଏହି ବିଲିଂ ଅବଧିରେ ଆପଣ ବ୍ୟବହାର କରିଥିବା ବିଦ୍ୟୁତ୍ ୟୁନିଟ୍ (kWh) ପାଇଁ ଶୁଳ୍କ।",
      ],
      [
        "ଲେଟ୍ ଫି (ବିଳମ୍ବ ଶୁଳ୍କ)",
        "ଦେୟ ତାରିଖ ପରେ ବିଲ୍ ପୈଠ କଲେ ଲାଗୁଥିବା ଅତିରିକ୍ତ ଜରିମାନା।",
      ],
      [
        "ବିଲିଂ ଅବଧି",
        "ଯେଉଁ ମାସ ବା ତାରିଖ ମଧ୍ୟରେ ହୋଇଥିବା ବ୍ୟବହାରର ହିସାବ ଏହି ବିଲ୍‌ରେ ଅଛି।",
      ],
    ],
  },
};

const audioUi = (() => {
  const section = $("audio-section");

  const status = document.createElement("p");
  status.id = "audio-status";
  status.className = "audio-loading";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");

  const readyRow = document.createElement("div");
  readyRow.id = "audio-ready";
  readyRow.className = "audio-ready";
  readyRow.hidden = true;

  const playBtn = document.createElement("button");
  playBtn.type = "button";
  playBtn.id = "play-btn";
  playBtn.className = "btn-primary play-btn";
  playBtn.textContent = "▶ Play explanation";

  const aiTag = document.createElement("span");
  aiTag.id = "audio-ai-tag";
  aiTag.className = "ai-label";
  aiTag.textContent = "AI-generated voice";

  readyRow.append(playBtn, aiTag);

  const fallbackRow = document.createElement("div");
  fallbackRow.id = "translation-warning";
  fallbackRow.className = "confidence-attention";
  fallbackRow.hidden = true;

  const fallbackMsg = document.createElement("span");
  fallbackMsg.id = "translation-warning-msg";

  const retryTransBtn = document.createElement("button");
  retryTransBtn.type = "button";
  retryTransBtn.id = "retry-translation-btn";
  retryTransBtn.className = "btn-secondary btn-small";
  retryTransBtn.textContent = "Retry translation";

  fallbackRow.append(fallbackMsg, retryTransBtn);

  const errorRow = document.createElement("div");
  errorRow.id = "audio-error";
  errorRow.className = "audio-error";
  errorRow.hidden = true;

  const errorMsg = document.createElement("span");
  errorMsg.id = "audio-error-msg";
  errorMsg.className = "audio-error-msg";

  const retryBtn = document.createElement("button");
  retryBtn.type = "button";
  retryBtn.id = "retry-audio-btn";
  retryBtn.className = "btn-secondary";
  retryBtn.textContent = "Try the audio again";

  errorRow.append(errorMsg, retryBtn);

  const summary = document.createElement("p");
  summary.id = "audio-summary";
  summary.className = "audio-summary";

  const player = document.createElement("audio");
  player.id = "main-audio";
  player.preload = "auto";

  section.append(fallbackRow, status, readyRow, errorRow, summary, player);
  return {
    section,
    aiTag,
    fallbackRow,
    fallbackMsg,
    retryTransBtn,
    status,
    readyRow,
    playBtn,
    errorRow,
    errorMsg,
    retryBtn,
    summary,
    player,
  };
})();

function getFieldTarget(field) {
  if (!field) return null;
  if (field === "provider") return $("stub-provider");
  if (field === "total_amount") return $("stub-amount");
  if (field === "due_date") return $("stub-due")?.parentElement || $("stub-due");
  if (field === "late_fee") return $("stub-late-block");
  if (field === "billing_period") return stubMeta.period.wrap;
  if (field === "units_kwh") return stubMeta.units.wrap;
  if (field === "math") return $("math-card");
  if (field === "major_charges" || field === "credits" || field === "previous_balance") {
    return $("charges-list");
  }
  if (field.startsWith("charges.")) {
    const idx = Number(field.split(".")[1]);
    return $("charges-list")?.children?.[idx] || null;
  }
  return null;
}

function highlightSpeakingField(field) {
  for (const el of document.querySelectorAll(".is-speaking")) {
    el.classList.remove("is-speaking");
  }
  for (const span of audioUi.summary.children || []) {
    if (span.classList) span.classList.toggle("is-speaking", Boolean(field && span.dataset?.field === field));
  }
  if (!field) return;
  const target = getFieldTarget(field);
  if (target) {
    target.classList.add("is-speaking");
    if (target.scrollIntoView) target.scrollIntoView({ block: "nearest" });
  }
}

function stopMainAudio() {
  current.playState.token++;
  current.playState.playing = false;
  current.playState.index = 0;
  highlightSpeakingField(null);
  audioUi.player.pause();
  audioUi.player.removeAttribute("src");
  audioUi.player.load();
  audioUi.playBtn.textContent = "▶ Play explanation";
}

async function loadClip(label, segment = null) {
  const scanId = current.scanId;
  if (!scanId) throw new Error("Scan the bill again.");
  const key = segment == null ? label : `${label}:${segment}`;
  if (current.clips[key]) return current.clips[key];

  const payload =
    segment == null ? { scan_id: scanId, label } : { scan_id: scanId, label, segment };
  const promise = (async () => {
    const res = await fetch("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not create the audio.");
    return `data:audio/wav;base64,${data.audio}`;
  })();

  current.clips[key] = promise;
  try {
    return await promise;
  } catch (err) {
    if (current.clips[key] === promise) delete current.clips[key];
    throw err;
  }
}

async function requestMainAudio() {
  const reqNo = current.requestNo;
  const scanId = current.scanId;
  if (!scanId) return;

  stopMainAudio();
  audioUi.section.hidden = false;
  audioUi.readyRow.hidden = true;
  audioUi.errorRow.hidden = true;
  if (!current.audioAvailable) {
    audioUi.status.hidden = true;
    audioUi.status.textContent = "";
    return;
  }
  audioUi.status.hidden = false;
  audioUi.status.textContent = "Making the audio…";

  try {
    const hasSegments = current.segments.length > 0;
    const url = hasSegments ? await loadClip("A", 0) : await loadClip("A");
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    if (!hasSegments) audioUi.player.src = url;
    audioUi.status.hidden = true;
    audioUi.status.textContent = "";
    audioUi.readyRow.hidden = false;
  } catch (err) {
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    audioUi.status.hidden = true;
    audioUi.status.textContent = "";
    audioUi.errorMsg.textContent =
      err instanceof TypeError
        ? "Could not reach the server for audio."
        : err.message || "Could not create the audio.";
    audioUi.errorRow.hidden = false;
  }
}

async function playListenAlong(startIndex) {
  const token = ++current.playState.token;
  const scanId = current.scanId;
  const reqNo = current.requestNo;
  current.playState.playing = true;
  audioUi.errorRow.hidden = true;
  audioUi.playBtn.textContent = "❚❚ Pause explanation";

  const segs = current.segments;
  for (let i = startIndex; i < segs.length; i++) {
    if (token !== current.playState.token || scanId !== current.scanId || reqNo !== current.requestNo) {
      return;
    }
    current.playState.index = i;
    highlightSpeakingField(segs[i].field);

    try {
      const url = await loadClip("A", i);
      if (token !== current.playState.token || scanId !== current.scanId || reqNo !== current.requestNo) {
        return;
      }
      if (i + 1 < segs.length) {
        loadClip("A", i + 1).catch(() => {});
      }
      if (audioUi.player.src !== url) {
        audioUi.player.src = url;
      }
      await new Promise((resolve, reject) => {
        const cleanup = () => {
          audioUi.player.removeEventListener("ended", onEnd);
          audioUi.player.removeEventListener("error", onErr);
        };
        const onEnd = () => {
          cleanup();
          resolve();
        };
        const onErr = () => {
          cleanup();
          reject(new Error("Could not play the audio."));
        };
        audioUi.player.addEventListener("ended", onEnd);
        audioUi.player.addEventListener("error", onErr);
        audioUi.player.play().catch((err) => {
          cleanup();
          reject(err);
        });
      });
    } catch (err) {
      if (token !== current.playState.token) return;
      current.playState.playing = false;
      highlightSpeakingField(null);
      audioUi.playBtn.textContent = "▶ Play explanation";
      audioUi.errorMsg.textContent =
        err instanceof TypeError
          ? "Could not reach the server for audio."
          : err.message || "Could not play the audio.";
      audioUi.errorRow.hidden = false;
      return;
    }
  }

  if (token !== current.playState.token) return;
  current.playState.playing = false;
  current.playState.index = 0;
  audioUi.player.removeAttribute("src");
  highlightSpeakingField(null);
  audioUi.playBtn.textContent = "▶ Play explanation";
}

audioUi.playBtn.addEventListener("click", () => {
  if (current.segments.length > 0) {
    if (current.playState.playing) {
      current.playState.token++;
      current.playState.playing = false;
      audioUi.player.pause();
      audioUi.playBtn.textContent = "▶ Play explanation";
    } else {
      stopAllAudio(audioUi.player);
      playListenAlong(current.playState.index);
    }
    return;
  }

  if (audioUi.player.paused) {
    audioUi.player.play().catch(() => {
      audioUi.errorMsg.textContent = "Could not play the audio.";
      audioUi.errorRow.hidden = false;
    });
  } else {
    audioUi.player.pause();
  }
});
audioUi.player.addEventListener("play", () => {
  audioUi.playBtn.textContent = "❚❚ Pause explanation";
});
audioUi.player.addEventListener("pause", () => {
  if (!current.playState.playing) {
    audioUi.playBtn.textContent = "▶ Play explanation";
  }
});
audioUi.player.addEventListener("ended", () => {
  if (current.segments.length === 0) {
    audioUi.player.currentTime = 0;
    audioUi.playBtn.textContent = "▶ Play explanation";
  }
});
function applyTranslationState(translation, voiceLabEnabled, audioAvailable = true) {
  current.translation = translation || null;
  current.audioAvailable = audioAvailable !== false && translation?.audio_available !== false;
  const isFallback = Boolean(translation?.fallback);
  if (isFallback) {
    audioUi.fallbackMsg.textContent =
      (translation.warning || "Translation temporarily unavailable. Showing fallback summary.") + " ";
    audioUi.fallbackRow.hidden = false;
    audioUi.aiTag.textContent = current.audioAvailable
      ? `AI-generated voice (${translation.audio_language || translation.effective_language || "en-IN"} fallback)`
      : "Audio paused (mixed-script fallback)";
  } else {
    audioUi.fallbackMsg.textContent = "";
    audioUi.fallbackRow.hidden = true;
    audioUi.aiTag.textContent = "AI-generated voice";
  }
  if (typeof voiceLabEnabled === "boolean") {
    resetVoiceLab(voiceLabEnabled);
  }
}

audioUi.retryBtn.addEventListener("click", () => requestMainAudio());
audioUi.retryTransBtn.addEventListener("click", async () => {
  const scanId = current.scanId;
  const reqNo = current.requestNo;
  if (!scanId) return;
  audioUi.retryTransBtn.disabled = true;
  audioUi.retryTransBtn.textContent = "Translating…";
  let hitQuota = false;
  try {
    const res = await fetch("/api/translate-retry", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scan_id: scanId }),
    });
    const data = await res.json().catch(() => ({}));
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    if (!res.ok) {
      hitQuota = res.status === 429;
      audioUi.fallbackMsg.textContent = `${data.detail || "Translation is still unavailable."} `;
      return;
    }
    current.clips = {};
    current.labLoadedScanId = null;
    stopMainAudio();
    stopAllAudio();
    if (typeof data.state_version === "number") current.stateVersion = data.state_version;
    if (Array.isArray(data.segments)) current.segments = data.segments;
    renderTranscript(data.summary, current.segments);
    applyTranslationState(
      data.translation,
      Boolean(data.voice_lab),
      data.audio_available !== false
    );
    requestMainAudio();
  } catch (err) {
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    audioUi.fallbackMsg.textContent = "Could not reach the server to retry translation. ";
  } finally {
    audioUi.retryTransBtn.disabled = hitQuota;
    audioUi.retryTransBtn.textContent = "Retry translation";
  }
});

const stubMeta = (() => {
  function makeBadge(id) {
    const b = document.createElement("span");
    b.id = id;
    b.hidden = true;
    return b;
  }

  function makeBlock(idPrefix, labelText) {
    const wrap = document.createElement("div");
    wrap.id = `${idPrefix}-block`;
    wrap.className = "stub-late-block";
    wrap.hidden = true;
    const label = document.createElement("span");
    label.className = "stub-meta-label";
    label.textContent = labelText;
    const val = document.createElement("strong");
    val.id = idPrefix;
    val.className = "stub-late";
    const badge = makeBadge(`${idPrefix}-badge`);
    wrap.append(label, val, badge);
    return { wrap, val, badge };
  }

  const billNo = makeBlock("stub-bill-no", "Bill no.");
  const billDate = makeBlock("stub-bill-date", "Issue date");
  const period = makeBlock("stub-period", "Billing period");
  const units = makeBlock("stub-units", "Units");
  const readings = makeBlock("stub-readings", "Meter readings");
  const lateBadge = makeBadge("stub-late-badge");
  $("stub-late-block")?.append(lateBadge);
  const bottom = $("stub-late-block")?.parentElement;
  if (bottom) bottom.append(billNo.wrap, billDate.wrap, period.wrap, units.wrap, readings.wrap);

  function makeEditor(field, inputType, placeholder) {
    const row = document.createElement("div");
    row.className = "stub-meta-actions";

    const badge = makeBadge(`${field}-badge`);

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.id = `edit-${field}-btn`;
    editBtn.className = "link-btn";
    editBtn.textContent = "Edit";

    row.append(badge, editBtn);

    const form = document.createElement("form");
    form.id = `edit-${field}-form`;
    form.className = "inline-edit-form";
    form.hidden = true;

    const input = document.createElement("input");
    input.id = `edit-${field}-input`;
    input.type = inputType;
    if (inputType === "number") {
      input.step = "0.01";
      input.min = "0";
    } else {
      input.maxLength = 80;
    }
    input.placeholder = placeholder;

    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "btn-primary btn-small";
    saveBtn.textContent = "Save";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn-secondary btn-small";
    cancelBtn.textContent = "Cancel";

    form.append(input, saveBtn, cancelBtn);
    return { row, badge, editBtn, form, input, saveBtn, cancelBtn };
  }

  const amountEdit = makeEditor("total_amount", "number", "Amount in ₹");
  const dueEdit = makeEditor("due_date", "text", "e.g. 15 January 2027");

  const editStatus = document.createElement("p");
  editStatus.id = "edit-status";
  editStatus.className = "edit-status";
  editStatus.setAttribute("role", "status");
  editStatus.hidden = true;

  $("stub-amount")?.parentElement?.append(amountEdit.row, amountEdit.form, editStatus);
  $("stub-due")?.parentElement?.append(dueEdit.row, dueEdit.form);

  const attentionNotice = document.createElement("p");
  attentionNotice.id = "confidence-attention";
  attentionNotice.className = "confidence-attention";
  attentionNotice.setAttribute("role", "status");
  attentionNotice.hidden = true;
  $("stub-top")?.append(attentionNotice) || $("bill-stub")?.querySelector(".stub-top")?.append(attentionNotice);

  const mathNotice = document.createElement("div");
  mathNotice.id = "math-warning";
  mathNotice.className = "math-warning";
  mathNotice.setAttribute("role", "alert");
  mathNotice.hidden = true;
  const list = $("charges-list");
  if (list?.parentElement) list.parentElement.insertBefore(mathNotice, list);

  function wrapStage(imgId, boxId) {
    const img = $(imgId);
    const box = $(boxId);
    const frame = img?.parentElement;
    if (!frame) return null;
    const stage = document.createElement("div");
    stage.className = "bill-stage";
    stage.append(img, box);
    frame.append(stage);
    return { frame, stage, box };
  }

  const mainLens = wrapStage("bill-img", "bill-box");
  const dialogLens = wrapStage("dialog-img", "dialog-box");

  function makeZoomBtn(id) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = id;
    btn.className = "btn-secondary btn-small zoom-btn";
    btn.textContent = "Zoom in";
    btn.setAttribute("aria-pressed", "false");
    btn.hidden = true;
    return btn;
  }

  const zoomBtn = makeZoomBtn("zoom-btn");
  const dialogZoomBtn = makeZoomBtn("dialog-zoom-btn");
  $("bill-caption")?.parentElement?.append(zoomBtn);
  $("dialog-close")?.parentElement?.insertBefore(dialogZoomBtn, $("dialog-close"));

  const glossaryDetails = document.createElement("details");
  glossaryDetails.id = "glossary-details";
  glossaryDetails.className = "glossary-details";
  const glossarySummary = document.createElement("summary");
  glossarySummary.id = "glossary-heading";
  glossarySummary.className = "lab-summary";
  const glossaryList = document.createElement("dl");
  glossaryList.id = "glossary-list";
  glossaryList.className = "glossary-list";
  glossaryDetails.append(glossarySummary, glossaryList);
  const tools = $("tools-section");
  const extrasHead = tools?.querySelector?.(".extras-head");
  if (tools) {
    if (extrasHead?.nextSibling) tools.insertBefore(glossaryDetails, extrasHead.nextSibling);
    else tools.insertBefore(glossaryDetails, tools.firstChild || null);
  } else {
    const voiceLab = $("voice-lab");
    if (voiceLab?.parentElement) voiceLab.parentElement.insertBefore(glossaryDetails, voiceLab);
  }

  return {
    billNo,
    billDate,
    period,
    units,
    readings,
    lateBadge,
    amountEdit,
    dueEdit,
    editStatus,
    attentionNotice,
    mathNotice,
    mainLens,
    dialogLens,
    zoomBtn,
    dialogZoomBtn,
    glossarySummary,
    glossaryList,
  };
})();

function renderGlossary(lang) {
  const entry = GLOSSARY[lang] || GLOSSARY["en-IN"];
  stubMeta.glossarySummary.textContent = entry.heading;
  stubMeta.glossaryList.textContent = "";
  for (const [term, desc] of entry.items) {
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    dd.textContent = desc;
    stubMeta.glossaryList.append(dt, dd);
  }
}

const urlLang =
  typeof window !== "undefined" && window.location?.search
    ? new URLSearchParams(window.location.search).get("lang")
    : null;
if (urlLang && GLOSSARY[urlLang] && $("lang")) {
  $("lang").value = urlLang;
}
renderGlossary($("lang")?.value || "od-IN");
$("lang")?.addEventListener("change", () => renderGlossary($("lang").value));

function getConfidenceTier(value, note) {
  if (value == null || value === "") return "unknown";
  const c = note?.confidence;
  if (c == null || Number.isNaN(Number(c))) return "unknown";
  const num = Number(c);
  if (num >= 0.85) return "high";
  if (num >= 0.6) return "review";
  return "low";
}

function setFieldBadge(badgeEl, { edited = false, value = null, note = null }) {
  if (!badgeEl) return;
  if (edited) {
    badgeEl.className = "badge-edited";
    badgeEl.textContent = "Edited by you";
    badgeEl.hidden = false;
    return;
  }
  const hasVal = value != null && String(value).trim() !== "";
  if (!hasVal) {
    badgeEl.textContent = "";
    badgeEl.hidden = true;
    return;
  }
  const tier = getConfidenceTier(value, note);
  if (tier === "low") {
    badgeEl.className = "badge-low-conf";
    badgeEl.textContent = "⚠ Low confidence";
    badgeEl.hidden = false;
  } else if (tier === "review") {
    badgeEl.className = "badge-unsure";
    badgeEl.textContent = "⚠ Review recommended";
    badgeEl.hidden = false;
  } else if (tier === "unknown") {
    badgeEl.className = "badge-unsure";
    badgeEl.textContent = "⚠ Confidence unknown · review";
    badgeEl.hidden = false;
  } else {
    badgeEl.textContent = "";
    badgeEl.hidden = true;
  }
}

function syncEditLock() {
  const locked = current.voted || !current.scanId;
  for (const ed of [stubMeta.amountEdit, stubMeta.dueEdit]) {
    ed.editBtn.hidden = locked;
    if (locked) ed.form.hidden = true;
  }
}

function applyZoom(zoomed) {
  current.zoomed = zoomed;
  for (const btn of [stubMeta.zoomBtn, stubMeta.dialogZoomBtn]) {
    btn.textContent = zoomed ? "Full bill" : "Zoom in";
    btn.setAttribute("aria-pressed", String(zoomed));
  }
  for (const lens of [stubMeta.mainLens, stubMeta.dialogLens]) {
    if (!lens) continue;
    lens.stage.classList.toggle("is-zoomed", zoomed);
    if (zoomed && !lens.box.hidden) {
      requestAnimationFrame(() => {
        lens.box.scrollIntoView({ block: "center", inline: "center" });
      });
    }
  }
}

stubMeta.zoomBtn.addEventListener("click", () => applyZoom(!current.zoomed));
stubMeta.dialogZoomBtn.addEventListener("click", () => applyZoom(!current.zoomed));

function wireEditor(field, editor, getInitial) {
  editor.editBtn.addEventListener("click", () => {
    if (current.voted || !current.scanId) return;
    stubMeta.editStatus.hidden = true;
    editor.input.value = getInitial();
    editor.form.hidden = false;
    editor.input.focus();
  });
  editor.cancelBtn.addEventListener("click", () => {
    editor.form.hidden = true;
    stubMeta.editStatus.hidden = true;
  });
  editor.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (current.voted || !current.scanId) return;
    const scanId = current.scanId;
    const reqNo = current.requestNo;
    editor.saveBtn.disabled = true;
    stubMeta.editStatus.hidden = true;

    try {
      const res = await fetch("/api/correct", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scan_id: scanId, field, value: editor.input.value }),
      });
      const data = await res.json().catch(() => ({}));
      if (reqNo !== current.requestNo || scanId !== current.scanId) return;
      if (!res.ok) {
        stubMeta.editStatus.textContent = data.detail || "Could not save correction.";
        stubMeta.editStatus.hidden = false;
        return;
      }

      editor.form.hidden = true;
      if (data.changed === false) return;

      current.edited[field] = true;
      current.clips = {};
      current.labLoadedScanId = null;
      stopMainAudio();
      stopAllAudio();
      for (const id of ["lab-audio-a", "lab-audio-b"]) {
        $(id).removeAttribute("src");
        $(id).load();
      }

      if (typeof data.state_version === "number") current.stateVersion = data.state_version;
      if (Array.isArray(data.segments)) current.segments = data.segments;
      applyTranslationState(
        data.translation,
        Boolean(data.voice_lab),
        data.audio_available !== false
      );
      updateStubAndMath(data.bill, data.days_left, data.math, data.summary, current.segments);
      requestMainAudio();
      if ($("lab-details").open) loadVoiceLabClips();
    } catch (err) {
      if (reqNo !== current.requestNo || scanId !== current.scanId) return;
      stubMeta.editStatus.textContent =
        err instanceof TypeError
          ? "Could not reach the server."
          : err.message || "Could not save correction.";
      stubMeta.editStatus.hidden = false;
    } finally {
      editor.saveBtn.disabled = false;
    }
  });
}

wireEditor("total_amount", stubMeta.amountEdit, () =>
  $("stub-amount").dataset.raw ?? ""
);
wireEditor("due_date", stubMeta.dueEdit, () =>
  $("stub-due").dataset.raw ?? ""
);

function stopAllAudio(except = null) {
  if (except !== audioUi.player && current.playState.playing) {
    current.playState.token++;
    current.playState.playing = false;
    highlightSpeakingField(null);
    audioUi.playBtn.textContent = "▶ Play explanation";
  }
  for (const el of [audioUi.player, $("lab-audio-a"), $("lab-audio-b")]) {
    if (el && el !== except && !el.paused) el.pause();
  }
}

function resetVoiceLab(enabled) {
  const section = $("voice-lab");
  const details = $("lab-details");
  for (const id of ["lab-audio-a", "lab-audio-b"]) {
    const a = $(id);
    a.pause();
    a.removeAttribute("src");
    a.load();
  }
  current.labLoadedScanId = null;
  current.voted = false;
  details.open = false;
  section.hidden = !enabled;

  $("lab-form").reset();
  $("share-script").checked = false;
  $("lab-comment").value = "";
  $("lab-submit").disabled = false;
  $("lab-submit").textContent = "Save vote";
  $("lab-status").textContent = "";
  $("lab-results-wrap").hidden = true;
  $("lab-audio-status").hidden = true;
  $("lab-audio-status").textContent = "";
  $("lab-audio-error").hidden = true;
  $("model-reveal-a").hidden = true;
  $("model-reveal-a").textContent = "";
  $("model-reveal-b").hidden = true;
  $("model-reveal-b").textContent = "";
  $("lab-form")
    .querySelectorAll("input, textarea, select")
    .forEach((el) => {
      el.disabled = false;
    });
  $("lab-form")
    .querySelectorAll?.("details.ratings-disclosure")
    ?.forEach((d) => {
      d.open = false;
    });
}

async function loadVoiceLabClips() {
  const reqNo = current.requestNo;
  const scanId = current.scanId;
  if (!scanId || current.labLoadedScanId === scanId) return;

  const statusEl = $("lab-audio-status");
  const errRow = $("lab-audio-error");
  errRow.hidden = true;
  statusEl.textContent = "Making comparison audio…";
  statusEl.hidden = false;

  const [resA, resB] = await Promise.allSettled([loadClip("A"), loadClip("B")]);
  if (reqNo !== current.requestNo || scanId !== current.scanId) return;
  statusEl.hidden = true;
  statusEl.textContent = "";

  const errors = [];
  if (resA.status === "fulfilled") {
    $("lab-audio-a").src = resA.value;
  } else {
    errors.push("Voice A is temporarily unavailable.");
  }
  if (resB.status === "fulfilled") {
    $("lab-audio-b").src = resB.value;
  } else {
    errors.push("Voice B is temporarily unavailable.");
  }
  if (resA.status === "fulfilled" && resB.status === "fulfilled") {
    current.labLoadedScanId = scanId;
  } else {
    $("lab-audio-error-msg").textContent = errors.join(" ");
    errRow.hidden = false;
  }
}

audioUi.player.addEventListener("play", () => stopAllAudio(audioUi.player));
$("lab-audio-a").addEventListener("play", () => stopAllAudio($("lab-audio-a")));
$("lab-audio-b").addEventListener("play", () => stopAllAudio($("lab-audio-b")));

$("lab-details").addEventListener("toggle", () => {
  if ($("lab-details").open) loadVoiceLabClips();
});
$("lab-retry-btn").addEventListener("click", () => loadVoiceLabClips());

const RATING_KEYS = [
  ["clarity", "Clarity"],
  ["pronunciation", "Pronunciation"],
  ["naturalness", "Naturalness"],
  ["pacing", "Pacing"],
];
const ISSUES = [
  ["", "No issue"],
  ["numbers", "Numbers or amounts"],
  ["dates", "Dates"],
  ["names", "Names"],
  ["pronunciation", "Pronunciation"],
  ["speed", "Too fast or slow"],
  ["robotic", "Sounded robotic"],
  ["other", "Other"],
];

for (const v of ["a", "b"]) {
  const card = $(`caught-${v}-amount`)?.closest?.("fieldset");
  if (!card) continue;
  const disclosure = document.createElement("details");
  disclosure.className = "ratings-disclosure";
  const discSummary = document.createElement("summary");
  discSummary.textContent = "Optional 1–5 ratings & main issue";
  const box = document.createElement("div");
  box.className = "ratings";
  for (const [key, label] of [...RATING_KEYS, ["issue", "Main issue"]]) {
    const row = document.createElement("label");
    row.className = "rating-row";
    const name = document.createElement("span");
    name.textContent = label;
    const sel = document.createElement("select");
    sel.id = `rate-${v}-${key}`;
    const opts =
      key === "issue" ? ISSUES : [["", "–"], ...[1, 2, 3, 4, 5].map((n) => [String(n), String(n)])];
    for (const [val, text] of opts) {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = text;
      sel.append(o);
    }
    row.append(name, sel);
    box.append(row);
  }
  disclosure.append(discSummary, box);
  card.append(disclosure);
}

function readRatings(v) {
  const out = {};
  for (const [key] of RATING_KEYS) {
    const val = $(`rate-${v}-${key}`).value;
    out[key] = val ? Number(val) : null;
  }
  out.issue = $(`rate-${v}-issue`).value || null;
  return out;
}

$("lab-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (current.voted || !current.scanId) return;

  const chosen = $("lab-form").querySelector('input[name="winner"]:checked');
  if (!chosen) {
    $("lab-status").textContent = "Choose which voice was clearer before saving.";
    const firstRadio = $("lab-form").querySelector('input[name="winner"]');
    if (firstRadio) firstRadio.focus();
    return;
  }

  const scanId = current.scanId;
  const reqNo = current.requestNo;
  const submitBtn = $("lab-submit");
  submitBtn.disabled = true;
  $("lab-status").textContent = "Saving your vote…";

  const payload = {
    scan_id: scanId,
    winner: chosen.value,
    caught: {
      A: {
        amount: $("caught-a-amount").checked,
        date: $("caught-a-date").checked,
        names: $("caught-a-names").checked,
        clarity: Boolean($("caught-a-clarity")?.checked),
      },
      B: {
        amount: $("caught-b-amount").checked,
        date: $("caught-b-date").checked,
        names: $("caught-b-names").checked,
        clarity: Boolean($("caught-b-clarity")?.checked),
      },
    },
    comment: $("lab-comment").value.trim().slice(0, 300),
    ratings: { A: readRatings("a"), B: readRatings("b") },
    share_script: $("share-script").checked,
    state_version: current.stateVersion,
  };

  try {
    const res = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    if (!res.ok) {
      if (res.status !== 409) submitBtn.disabled = false;
      else {
        current.voted = true;
        syncEditLock();
      }
      $("lab-status").textContent = data.detail || "Could not save vote. Try again.";
      return;
    }

    current.voted = true;
    syncEditLock();
    submitBtn.textContent = "Vote saved";
    $("lab-form")
      .querySelectorAll("input, textarea, select")
      .forEach((el) => {
        el.disabled = true;
      });

    const models = data.models || {};
    if (models.A) {
      $("model-reveal-a").textContent = models.A;
      $("model-reveal-a").hidden = false;
    }
    if (models.B) {
      $("model-reveal-b").textContent = models.B;
      $("model-reveal-b").hidden = false;
    }
    const sessionTag = `${(data.evaluation_id || scanId).slice(0, 8)} · ${current.outputLang || $("lang").value}`;
    $("lab-status").textContent = `Saved (${sessionTag}) — Voice A: ${models.A || "?"}, Voice B: ${models.B || "?"}.`;
    $("lab-results-wrap").hidden = false;
  } catch (err) {
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    submitBtn.disabled = false;
    $("lab-status").textContent =
      err instanceof TypeError
        ? "Could not reach the server. Try saving again."
        : err.message || "Could not save vote. Try again.";
  }
});

const INR_FMT = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

function formatAmount(value) {
  if (value == null || value === "") return "Not found";
  const n = Number(value);
  if (Number.isNaN(n)) return `₹${value}`;
  const formatted = INR_FMT.format(Math.abs(n));
  return n < 0 ? `-₹${formatted}` : `₹${formatted}`;
}

function formatPrinted(value) {
  return value == null || String(value).trim() === "" ? "Not found" : String(value);
}

function formatCountdown(days) {
  if (days == null) return null;
  if (days === 0) return "Due today";
  if (days > 0) return days === 1 ? "Due in 1 day" : `Due in ${days} days`;
  const ago = Math.abs(days);
  return ago === 1 ? "Was due 1 day ago" : `Was due ${ago} days ago`;
}

function pickChargeNote(itemNote) {
  if (!itemNote) return null;
  const a = itemNote.amount;
  const d = itemNote.description;
  const scores = [a?.confidence, d?.confidence, itemNote.confidence].filter(
    (c) => c != null && !Number.isNaN(Number(c))
  );
  const minConf = scores.length ? Math.min(...scores.map(Number)) : null;
  const base = a?.sources?.length ? a : d?.sources?.length ? d : a || d || itemNote;
  return minConf != null ? { ...base, confidence: minConf } : base;
}

function placeBox(boxEl, note) {
  const s = note?.sources?.[0];
  const b = s?.bbox_norm || s?.region_norm;
  if (!b) {
    boxEl.hidden = true;
    return false;
  }
  boxEl.hidden = false;
  Object.assign(boxEl.style, {
    left: `${b[0] * 100}%`,
    top: `${b[1] * 100}%`,
    width: `${(b[2] - b[0]) * 100}%`,
    height: `${(b[3] - b[1]) * 100}%`,
  });
  return true;
}

function showSource(note, rowElement) {
  document.querySelectorAll(".charge-row.is-active").forEach((el) => {
    el.classList.remove("is-active");
  });
  if (rowElement) rowElement.classList.add("is-active");

  const label = rowElement?.dataset.label || "Charge";
  const amount = rowElement?.dataset.amount || "Not found";
  const foundOnMain = placeBox($("bill-box"), note);
  stubMeta.zoomBtn.hidden = !foundOnMain;
  if (!foundOnMain && current.zoomed) applyZoom(false);
  else if (foundOnMain && current.zoomed) applyZoom(true);

  $("bill-caption").textContent = foundOnMain
    ? `${label}: ${amount}`
    : `${label}: location not marked on this bill.`;

  if (!window.matchMedia("(min-width: 800px)").matches) {
    $("dialog-label").textContent = label;
    $("dialog-amount").textContent = amount;
    const foundInDialog = placeBox($("dialog-box"), note);
    stubMeta.dialogZoomBtn.hidden = !foundInDialog;
    const noteEl = $("dialog-note");
    noteEl.hidden = foundInDialog;
    noteEl.textContent = foundInDialog ? "" : "Location not marked on this bill.";
    const dialog = $("source-dialog");
    if (!dialog.open) dialog.showModal();
    if (foundInDialog) {
      requestAnimationFrame(() => {
        $("dialog-box").scrollIntoView({ block: "center", inline: "center" });
      });
    }
  }
}

function wireSourceTap(el, getNoteAndLabel) {
  if (!el) return;
  el.classList.add("is-locatable");
  el.tabIndex = 0;
  el.setAttribute("role", "button");
  const trigger = () => {
    const info = getNoteAndLabel();
    if (!info) return;
    showSource(info.note, { dataset: { label: info.label, amount: info.value }, classList: { add() {} } });
  };
  el.addEventListener("click", trigger);
  el.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      trigger();
    }
  });
}

wireSourceTap($("stub-provider"), () => ({
  note: current.notes?.provider,
  label: "Provider",
  value: $("stub-provider")?.textContent || "Not found",
}));
wireSourceTap($("stub-amount"), () => ({
  note: current.notes?.total_amount,
  label: "Amount due",
  value: $("stub-amount")?.textContent || "Not found",
}));
wireSourceTap($("stub-due"), () => ({
  note: current.notes?.due_date,
  label: "Due date",
  value: $("stub-due")?.textContent || "Not found",
}));
wireSourceTap($("stub-late"), () => ({
  note: current.notes?.late_fee,
  label: "Late fee",
  value: $("stub-late")?.textContent || "Not found",
}));
wireSourceTap(stubMeta.billNo.val, () => ({
  note: current.notes?.bill_number,
  label: "Bill number",
  value: stubMeta.billNo.val?.textContent || "Not found",
}));
wireSourceTap(stubMeta.billDate.val, () => ({
  note: current.notes?.bill_date,
  label: "Issue date",
  value: stubMeta.billDate.val?.textContent || "Not found",
}));
wireSourceTap(stubMeta.period.val, () => ({
  note: current.notes?.billing_period || current.notes?.billing_period_start,
  label: "Billing period",
  value: stubMeta.period.val?.textContent || "Not found",
}));
wireSourceTap(stubMeta.units.val, () => ({
  note: current.notes?.units_kwh,
  label: "Units consumed",
  value: stubMeta.units.val?.textContent || "Not found",
}));
wireSourceTap(stubMeta.readings.val, () => ({
  note: current.notes?.current_reading || current.notes?.previous_reading,
  label: "Meter readings",
  value: stubMeta.readings.val?.textContent || "Not found",
}));

function renderTranscript(summary, segs) {
  audioUi.summary.textContent = "";
  if (Array.isArray(segs) && segs.length > 0) {
    segs.forEach((seg, idx) => {
      const span = document.createElement("span");
      span.className = "transcript-seg";
      span.dataset.field = seg.field;
      span.textContent = (idx > 0 ? " " : "") + seg.text;
      audioUi.summary.append(span);
    });
    audioUi.summary.hidden = false;
  } else {
    audioUi.summary.textContent = summary || "";
    audioUi.summary.hidden = !summary;
  }
}

function updateStubAndMath(bill, daysLeft, math, summary, segs) {
  current.bill = bill;
  current.daysLeft = daysLeft;
  refreshShare();
  const notes = current.notes || {};

  $("stub-provider").textContent = bill.provider || "Bill";
  $("stub-amount").textContent = formatAmount(bill.total_amount);
  $("stub-amount").dataset.raw = bill.total_amount ?? "";
  setFieldBadge(stubMeta.amountEdit.badge, {
    edited: Boolean(current.edited.total_amount),
    value: bill.total_amount,
    note: notes.total_amount,
  });

  $("stub-due").textContent = formatPrinted(bill.due_date);
  $("stub-due").dataset.raw = bill.due_date ?? "";
  setFieldBadge(stubMeta.dueEdit.badge, {
    edited: Boolean(current.edited.due_date),
    value: bill.due_date,
    note: notes.due_date,
  });

  const countdown = formatCountdown(daysLeft);
  const pill = $("stub-countdown");
  if (countdown) {
    pill.textContent = countdown;
    pill.classList.toggle("is-urgent", daysLeft != null && daysLeft <= 2);
    pill.hidden = false;
  } else {
    pill.textContent = "";
    pill.classList.remove("is-urgent");
    pill.hidden = true;
  }

  const lateBlock = $("stub-late-block");
  if (bill.late_fee != null && bill.late_fee !== "") {
    $("stub-late").textContent = formatAmount(bill.late_fee);
    setFieldBadge(stubMeta.lateBadge, { value: bill.late_fee, note: notes.late_fee });
    lateBlock.hidden = false;
  } else {
    $("stub-late").textContent = "";
    stubMeta.lateBadge.hidden = true;
    lateBlock.hidden = true;
  }

  const hasBillNo = bill.bill_number != null && String(bill.bill_number).trim() !== "";
  stubMeta.billNo.val.textContent = hasBillNo ? String(bill.bill_number).trim() : "";
  setFieldBadge(stubMeta.billNo.badge, { value: bill.bill_number, note: notes.bill_number });
  stubMeta.billNo.wrap.hidden = !hasBillNo;

  const hasBillDate = bill.bill_date != null && String(bill.bill_date).trim() !== "";
  stubMeta.billDate.val.textContent = hasBillDate ? String(bill.bill_date).trim() : "";
  setFieldBadge(stubMeta.billDate.badge, { value: bill.bill_date, note: notes.bill_date });
  stubMeta.billDate.wrap.hidden = !hasBillDate;

  const periodStr =
    (bill.billing_period != null && String(bill.billing_period).trim() !== ""
      ? String(bill.billing_period).trim()
      : null) ||
    (bill.billing_period_start && bill.billing_period_end
      ? `${bill.billing_period_start} – ${bill.billing_period_end}`
      : null);
  stubMeta.period.val.textContent = periodStr || "";
  setFieldBadge(stubMeta.period.badge, {
    value: periodStr,
    note: notes.billing_period || notes.billing_period_start,
  });
  stubMeta.period.wrap.hidden = !periodStr;

  const hasUnits = bill.units_kwh != null && bill.units_kwh !== "";
  const prevUnits = bill.previous_units_kwh;
  stubMeta.units.val.textContent = hasUnits
    ? prevUnits != null && prevUnits !== ""
      ? `${bill.units_kwh} kWh (prev ${prevUnits})`
      : `${bill.units_kwh} kWh`
    : "";
  setFieldBadge(stubMeta.units.badge, { value: bill.units_kwh, note: notes.units_kwh });
  stubMeta.units.wrap.hidden = !hasUnits;

  const hasReadings = bill.previous_reading != null && bill.current_reading != null;
  stubMeta.readings.val.textContent = hasReadings
    ? `${bill.previous_reading} → ${bill.current_reading}`
    : "";
  setFieldBadge(stubMeta.readings.badge, {
    value: hasReadings ? `${bill.previous_reading}` : null,
    note: notes.current_reading || notes.previous_reading,
  });
  stubMeta.readings.wrap.hidden = !hasReadings;

  // Special attention banner when total_amount, due_date, or bill_date has low/review confidence
  const attnAlerts = [];
  for (const [key, label] of [
    ["total_amount", "Amount due"],
    ["due_date", "Due date"],
    ["bill_date", "Issue date"],
  ]) {
    if (current.edited[key]) continue;
    const tier = getConfidenceTier(bill[key], notes[key]);
    if (tier === "low") attnAlerts.push(`${label} has low confidence — tap to verify on the bill.`);
    else if (tier === "review") attnAlerts.push(`${label}: review recommended on the original bill.`);
  }
  if (attnAlerts.length) {
    stubMeta.attentionNotice.textContent = attnAlerts.join(" ");
    stubMeta.attentionNotice.hidden = false;
  } else {
    stubMeta.attentionNotice.textContent = "";
    stubMeta.attentionNotice.hidden = true;
  }

  const mathCard = $("math-card");
  const mathBadge = $("math-badge");
  const mathExpl = $("math-explanation");
  const mathFigs = $("math-figures");
  const ver =
    math?.verification ||
    (math?.status === "match" ? "MATCH" : math?.status === "mismatch" ? "MISMATCH" : "INSUFFICIENT_DATA");
  const displayStatus =
    math?.display_status ||
    (ver === "MISMATCH" ? "MISMATCH" : ver === "INSUFFICIENT_DATA" ? "INSUFFICIENT_DATA" : "REVIEW_REQUIRED");

  if (mathCard && mathBadge && mathExpl) {
    mathCard.classList.remove("is-match", "is-review", "is-mismatch", "is-unknown");
    if (displayStatus === "ARITHMETIC_MATCH") {
      mathCard.classList.add("is-match");
      mathBadge.textContent = "✓ Arithmetic reconciles";
      mathExpl.textContent =
        math?.confidence_review?.reason ||
        math?.explanation ||
        "Extracted line items add up to the printed total and have high OCR confidence.";
    } else if (displayStatus === "REVIEW_REQUIRED") {
      mathCard.classList.add("is-review");
      mathBadge.textContent = "⚠ Source values need review";
      mathExpl.textContent =
        math?.confidence_review?.reason ||
        "Extracted figures add up, but one or more values used in the calculation have low or unknown OCR confidence. Check them against the original bill.";
    } else if (displayStatus === "MISMATCH") {
      mathCard.classList.add("is-mismatch");
      mathBadge.textContent = "✕ Calculation discrepancy";
      mathExpl.textContent = math?.explanation || "These lines do not add up to the printed total.";
    } else {
      mathCard.classList.add("is-unknown");
      mathBadge.textContent = "Insufficient data for full reconciliation";
      mathExpl.textContent =
        math?.explanation || "Not enough unambiguous line items were printed to reconcile the total.";
    }
    if (mathFigs) {
      const hasNums = math?.printed_total != null && math?.calculated_total != null;
      mathFigs.hidden = !hasNums;
      if (hasNums) {
        $("math-printed").textContent = formatAmount(math.printed_total);
        $("math-calculated").textContent = formatAmount(math.calculated_total);
        $("math-diff").textContent = formatAmount(math.difference ?? 0);
      }
    }
  }

  if (ver === "MISMATCH" || math?.status === "mismatch") {
    const gap = math?.difference != null ? Math.abs(Number(math.difference)) : 0;
    stubMeta.mathNotice.textContent = gap
      ? `Discrepancy: itemised lines differ from the printed total by ${formatAmount(gap)}.`
      : "Discrepancy: itemised lines do not add up to the printed total.";
    stubMeta.mathNotice.hidden = false;
  } else {
    stubMeta.mathNotice.textContent = "";
    stubMeta.mathNotice.hidden = true;
  }

  if (summary !== undefined || segs !== undefined) {
    renderTranscript(summary, segs);
  }
}

function renderBill(data) {
  const bill = data.bill || {};
  const notes = data.notes || {};
  current.notes = notes;
  current.stateVersion = typeof data.state_version === "number" ? data.state_version : 0;
  current.outputLang = data.output_language || $("lang")?.value || "od-IN";
  current.edited = {};
  current.segments = Array.isArray(data.segments) ? data.segments : [];
  renderGlossary($("lang")?.value || "od-IN");

  $("bill-view").hidden = false;
  $("bill-box").hidden = true;
  $("bill-caption").textContent = "";
  stubMeta.zoomBtn.hidden = true;
  stubMeta.dialogZoomBtn.hidden = true;
  applyZoom(false);
  stubMeta.editStatus.hidden = true;
  stubMeta.amountEdit.form.hidden = true;
  stubMeta.dueEdit.form.hidden = true;
  if ($("source-dialog").open) $("source-dialog").close();

  stopMainAudio();
  audioUi.section.hidden = true;
  applyTranslationState(
    data.translation,
    Boolean(data.voice_lab),
    data.audio_available !== false
  );
  syncEditLock();

  updateStubAndMath(bill, data.days_left, data.math, data.summary, current.segments);

  const list = $("charges-list");
  list.textContent = "";
  const charges = bill.charges || [];

  if (!charges.length) {
    const empty = document.createElement("p");
    empty.className = "empty-note";
    empty.textContent = "No individual charge lines found.";
    list.append(empty);
    return;
  }

  charges.forEach((ch, i) => {
    const isExtra = (ch.kind || "").toLowerCase() === "extra";
    const note = pickChargeNote(notes.charges?.[i]);
    const hasValue = ch.amount != null || (ch.description != null && String(ch.description).trim() !== "");
    const confTier = hasValue ? getConfidenceTier(ch.amount ?? ch.description, note) : "unknown";
    const unsure = hasValue && (confTier === "review" || confTier === "low" || confTier === "unknown");

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `charge-row${isExtra ? " is-extra" : ""}${unsure ? " has-uncertainty" : ""}`;
    const labelText = formatPrinted(ch.description);
    const amountText = formatAmount(ch.amount);
    btn.dataset.label = labelText;
    btn.dataset.amount = amountText;
    btn.dataset.field = `charges.${i}`;

    const left = document.createElement("span");
    left.className = "charge-left";

    const name = document.createElement("span");
    name.className = "charge-name";
    name.textContent = labelText;
    left.append(name);

    if (isExtra || unsure) {
      const badges = document.createElement("span");
      badges.className = "charge-badges";
      if (isExtra) {
        const b = document.createElement("span");
        b.className = "badge-extra";
        b.textContent = "Additional charge";
        badges.append(b);
      }
      if (unsure) {
        const u = document.createElement("span");
        u.className = confTier === "low" ? "badge-low-conf" : "badge-unsure";
        u.textContent =
          confTier === "low"
            ? "⚠ Low confidence"
            : confTier === "review"
              ? "⚠ Review recommended"
              : "⚠ Confidence unknown · review";
        badges.append(u);
      }
      left.append(badges);
    }

    const right = document.createElement("span");
    right.className = "charge-amount";
    right.textContent = amountText;

    btn.append(left, right);
    btn.addEventListener("click", () => showSource(note, btn));
    list.append(btn);
  });
}

async function prepareImage(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close();
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error("Could not read that image."))),
      "image/jpeg",
      0.9
    );
  });
}

$("upload-btn").addEventListener("click", () => $("file").click());

function resetCompare() {
  $("compare-block").hidden = !current.prevScanId;
  $("compare-status").textContent = "";
  $("compare-result").textContent = "";
}

function describeChange(label, row, unit) {
  const fmt = (v) => (v == null ? "Not found" : unit ? `${v} ${unit}` : formatAmount(v));
  let text = `${label}: ${fmt(row.previous)} → ${fmt(row.current)}`;
  if (row.change != null) {
    const n = Number(row.change);
    const size = unit ? `${Math.abs(n)} ${unit}` : formatAmount(Math.abs(n));
    const pct = row.percent != null ? `, ${Math.abs(Number(row.percent))}%` : "";
    text += n === 0 ? " (no change)" : ` (${n > 0 ? "up" : "down"} ${size}${pct})`;
  }
  return text;
}

function renderCompare(data) {
  const box = $("compare-result");
  box.textContent = "";
  const add = (tag, text, className) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (className) el.className = className;
    box.append(el);
    return el;
  };
  if (data.provider_differs) {
    add("p", "These bills are from different providers, so the comparison may not line up.", "math-warning");
  }
  add("p", describeChange("Total", data.total));
  if (data.units.previous != null || data.units.current != null) {
    add("p", describeChange("Units", data.units, "kWh"));
  }
  const list = document.createElement("ul");
  list.className = "compare-list";
  for (const ch of data.charges) {
    const li = document.createElement("li");
    if (ch.status === "new") li.textContent = `New: ${ch.name}, ${formatAmount(ch.current)}`;
    else if (ch.status === "gone") li.textContent = `Gone: ${ch.name} (was ${formatAmount(ch.previous)})`;
    else li.textContent = describeChange(ch.name, ch);
    list.append(li);
  }
  if (data.charges.length) box.append(list);
}

$("compare-btn").addEventListener("click", async () => {
  const previousId = current.prevScanId;
  const currentId = current.scanId;
  if (!previousId || !currentId) return;
  const btn = $("compare-btn");
  btn.disabled = true;
  $("compare-status").textContent = "Comparing…";
  try {
    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ previous_id: previousId, current_id: currentId }),
    });
    const data = await res.json().catch(() => ({}));
    if (currentId !== current.scanId) return;
    if (res.status === 404) {
      current.prevScanId = null;
      $("compare-status").textContent = "Your last scan is no longer available. Scan it again to compare.";
      return;
    }
    if (!res.ok) throw new Error(data.detail || "Could not compare the bills.");
    $("compare-status").textContent = "";
    renderCompare(data);
  } catch (err) {
    if (currentId !== current.scanId) return;
    $("compare-status").textContent =
      err instanceof TypeError ? "Could not reach the server." : err.message || "Could not compare the bills.";
  } finally {
    btn.disabled = false;
  }
});

function refreshShare() {
  const bill = current.bill || {};
  const hasTotal = bill.total_amount != null && bill.total_amount !== "";
  const hasDate = current.daysLeft != null;
  $("share-make-btn").hidden = !hasTotal;
  $("share-preview").hidden = true;
  $("share-download").removeAttribute("href");
  $("share-empty").hidden = hasTotal || hasDate;
  const ics = $("ics-link");
  if (hasDate) {
    const text = HisabShare.icsFor(
      HisabShare.dueDate(current.daysLeft),
      hasTotal ? formatAmount(bill.total_amount) : null
    );
    ics.href = `data:text/calendar;charset=utf-8,${encodeURIComponent(text)}`;
    ics.hidden = false;
  } else {
    ics.removeAttribute("href");
    ics.hidden = true;
  }
}

$("share-make-btn").addEventListener("click", async () => {
  const bill = current.bill || {};
  if (bill.total_amount == null || bill.total_amount === "") return;
  if (document.fonts?.ready) await document.fonts.ready;
  const canvas = $("share-canvas");
  HisabShare.drawCard(canvas, {
    amount: formatAmount(bill.total_amount),
    due: formatPrinted(bill.due_date),
    units: bill.units_kwh != null && bill.units_kwh !== "" ? `${bill.units_kwh} kWh` : null,
  });
  $("share-download").href = canvas.toDataURL("image/png");
  $("share-preview").hidden = false;
});

$("delete-scan-btn").addEventListener("click", async () => {
  const scanId = current.scanId;
  if (!scanId) return;
  const btn = $("delete-scan-btn");
  btn.disabled = true;
  try {
    const res = await fetch(`/api/scan/${encodeURIComponent(scanId)}`, { method: "DELETE" });
    if (!res.ok && res.status !== 404) throw new Error("Could not delete the scan. Try again.");
    if (scanId !== current.scanId) return;
    current.requestNo++;
    current.scanId = null;
    if (current.lastScanId === scanId) current.lastScanId = null;
    current.clips = {};
    stopMainAudio();
    stopAllAudio();
    if ($("source-dialog").open) $("source-dialog").close();
    if (current.blobUrl) URL.revokeObjectURL(current.blobUrl);
    current.blobUrl = null;
    $("bill-img").removeAttribute("src");
    $("dialog-img").removeAttribute("src");
    $("bill-view").hidden = true;
    $("status").textContent = "Scan deleted from this app. Sarvam's processing copy is not affected.";
  } catch (err) {
    $("status").textContent = err.message || "Could not delete the scan. Try again.";
  } finally {
    btn.disabled = false;
  }
});

$("dialog-close").addEventListener("click", () => $("source-dialog").close());
$("source-dialog").addEventListener("click", (e) => {
  if (e.target === $("source-dialog")) $("source-dialog").close();
});

$("file").addEventListener("change", async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;

  const reqNo = ++current.requestNo;
  current.scanId = null;
  current.clips = {};
  stopMainAudio();
  const uploadBtn = $("upload-btn");
  uploadBtn.disabled = true;
  uploadBtn.textContent = "Scanning…";
  $("status").textContent = "Preparing and reading your bill with Sarvam Document AI…";

  try {
    const blob = await prepareImage(file);
    if (reqNo !== current.requestNo) return;

    const outLang = $("lang").value;
    const docLang = $("doc-lang")?.value || "en-IN";
    const form = new FormData();
    form.append("file", blob, "bill.jpg");
    form.append("lang", outLang);
    form.append("output_language", outLang);
    form.append("document_language", docLang);

    const res = await fetch("/api/scan", { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (reqNo !== current.requestNo) return;
    if (!res.ok) throw new Error(data.detail || "Could not read the bill.");

    if (current.blobUrl) URL.revokeObjectURL(current.blobUrl);
    current.blobUrl = URL.createObjectURL(blob);
    $("bill-img").src = current.blobUrl;
    $("dialog-img").src = current.blobUrl;
    current.scanId = data.scan_id;
    current.prevScanId = current.lastScanId || null;
    current.lastScanId = data.scan_id;
    current.clips = {};

    renderBill(data);
    resetCompare();
    $("status").textContent = "";
    requestMainAudio();
  } catch (err) {
    if (reqNo !== current.requestNo) return;
    $("status").textContent = err.message || "Something went wrong. Try again.";
  } finally {
    if (reqNo === current.requestNo) {
      uploadBtn.disabled = false;
      uploadBtn.textContent = "Scan a bill";
    }
  }
});
