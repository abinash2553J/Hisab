const $ = (id) => document.getElementById(id);

const current = {
  scanId: null,
  requestNo: 0,
  blobUrl: null,
  clips: {},
  labLoadedScanId: null,
  voted: false,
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
  aiTag.className = "ai-label";
  aiTag.textContent = "AI-generated voice";

  readyRow.append(playBtn, aiTag);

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

  section.append(status, readyRow, errorRow, summary, player);
  return { section, status, readyRow, playBtn, errorRow, errorMsg, retryBtn, summary, player };
})();

function stopMainAudio() {
  audioUi.player.pause();
  audioUi.player.removeAttribute("src");
  audioUi.player.load();
  audioUi.playBtn.textContent = "▶ Play explanation";
}

async function loadClip(label) {
  const scanId = current.scanId;
  if (!scanId) throw new Error("Scan the bill again.");
  if (current.clips[label]) return current.clips[label];

  const promise = (async () => {
    const res = await fetch("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scan_id: scanId, label }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Could not create the audio.");
    return `data:audio/wav;base64,${data.audio}`;
  })();

  current.clips[label] = promise;
  try {
    return await promise;
  } catch (err) {
    if (current.clips[label] === promise) delete current.clips[label];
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
  audioUi.status.hidden = false;
  audioUi.status.textContent = "Making the audio…";

  try {
    const url = await loadClip("A");
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    audioUi.player.src = url;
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

audioUi.playBtn.addEventListener("click", () => {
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
  audioUi.playBtn.textContent = "▶ Play explanation";
});
audioUi.player.addEventListener("ended", () => {
  audioUi.player.currentTime = 0;
  audioUi.playBtn.textContent = "▶ Play explanation";
});
audioUi.retryBtn.addEventListener("click", () => requestMainAudio());

const stubMeta = (() => {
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
    wrap.append(label, val);
    return { wrap, val };
  }
  const period = makeBlock("stub-period", "Billing period");
  const units = makeBlock("stub-units", "Units");
  const bottom = $("stub-late-block")?.parentElement;
  if (bottom) bottom.append(period.wrap, units.wrap);

  const mathNotice = document.createElement("p");
  mathNotice.id = "math-warning";
  mathNotice.className = "math-warning";
  mathNotice.setAttribute("role", "alert");
  mathNotice.hidden = true;
  const list = $("charges-list");
  if (list?.parentElement) list.parentElement.insertBefore(mathNotice, list);

  return { period, units, mathNotice };
})();

function stopAllAudio(except = null) {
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
    .querySelectorAll("input, textarea")
    .forEach((el) => {
      el.disabled = false;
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

  try {
    const [urlA, urlB] = await Promise.all([loadClip("A"), loadClip("B")]);
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    $("lab-audio-a").src = urlA;
    $("lab-audio-b").src = urlB;
    current.labLoadedScanId = scanId;
    statusEl.hidden = true;
    statusEl.textContent = "";
  } catch (err) {
    if (reqNo !== current.requestNo || scanId !== current.scanId) return;
    statusEl.hidden = true;
    statusEl.textContent = "";
    $("lab-audio-error-msg").textContent =
      err instanceof TypeError
        ? "Could not reach the server for Voice B."
        : err.message || "Could not load both voices.";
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
      },
      B: {
        amount: $("caught-b-amount").checked,
        date: $("caught-b-date").checked,
        names: $("caught-b-names").checked,
      },
    },
    comment: $("lab-comment").value.trim().slice(0, 300),
    share_script: $("share-script").checked,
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
      else current.voted = true;
      $("lab-status").textContent = data.detail || "Could not save vote. Try again.";
      return;
    }

    current.voted = true;
    submitBtn.textContent = "Vote saved";
    $("lab-form")
      .querySelectorAll("input, textarea")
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
    $("lab-status").textContent = `Saved — Voice A: ${models.A || "?"}, Voice B: ${models.B || "?"}.`;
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

function formatAmount(value) {
  if (value == null || value === "") return "Not found";
  const n = Number(value);
  if (!Number.isNaN(n) && n < 0) return `-₹${Math.abs(n)}`;
  return `₹${value}`;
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
  if (itemNote.amount?.sources?.length) return itemNote.amount;
  if (itemNote.description?.sources?.length) return itemNote.description;
  return itemNote.amount || itemNote.description || itemNote;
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
  $("bill-caption").textContent = foundOnMain
    ? `${label}: ${amount}`
    : `${label}: location not marked on this bill.`;

  if (!window.matchMedia("(min-width: 800px)").matches) {
    $("dialog-label").textContent = label;
    $("dialog-amount").textContent = amount;
    const foundInDialog = placeBox($("dialog-box"), note);
    const noteEl = $("dialog-note");
    noteEl.hidden = foundInDialog;
    noteEl.textContent = foundInDialog ? "" : "Location not marked on this bill.";
    const dialog = $("source-dialog");
    if (!dialog.open) dialog.showModal();
    if (foundInDialog) {
      requestAnimationFrame(() => {
        $("dialog-box").scrollIntoView({ block: "center" });
      });
    }
  }
}

function renderBill(data) {
  const bill = data.bill || {};
  const notes = data.notes || {};

  $("bill-view").hidden = false;
  $("bill-box").hidden = true;
  $("bill-caption").textContent = "";
  if ($("source-dialog").open) $("source-dialog").close();

  stopMainAudio();
  audioUi.section.hidden = true;
  audioUi.summary.textContent = data.summary || "";
  audioUi.summary.hidden = !data.summary;
  resetVoiceLab(Boolean(data.voice_lab));

  $("stub-provider").textContent = bill.provider || "Bill";
  $("stub-amount").textContent = formatAmount(bill.total_amount);
  $("stub-due").textContent = formatPrinted(bill.due_date);

  const countdown = formatCountdown(data.days_left);
  const pill = $("stub-countdown");
  if (countdown) {
    pill.textContent = countdown;
    pill.hidden = false;
  } else {
    pill.textContent = "";
    pill.hidden = true;
  }

  const lateBlock = $("stub-late-block");
  if (bill.late_fee != null && bill.late_fee !== "") {
    $("stub-late").textContent = formatAmount(bill.late_fee);
    lateBlock.hidden = false;
  } else {
    $("stub-late").textContent = "";
    lateBlock.hidden = true;
  }

  const hasPeriod = bill.billing_period != null && String(bill.billing_period).trim() !== "";
  stubMeta.period.val.textContent = hasPeriod ? String(bill.billing_period).trim() : "";
  stubMeta.period.wrap.hidden = !hasPeriod;

  const hasUnits = bill.units_kwh != null && bill.units_kwh !== "";
  stubMeta.units.val.textContent = hasUnits ? `${bill.units_kwh} kWh` : "";
  stubMeta.units.wrap.hidden = !hasUnits;

  if (data.math?.status === "mismatch") {
    const gap = data.math.difference != null ? Math.abs(Number(data.math.difference)) : 0;
    stubMeta.mathNotice.textContent = gap
      ? `These lines don’t add up to the total (₹${gap} difference).`
      : "These lines don’t add up to the total.";
    stubMeta.mathNotice.hidden = false;
  } else {
    stubMeta.mathNotice.textContent = "";
    stubMeta.mathNotice.hidden = true;
  }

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
    const unsure = ch.amount != null && note?.confidence != null && note.confidence < 0.7;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `charge-row${isExtra ? " is-extra" : ""}`;
    const labelText = formatPrinted(ch.description);
    const amountText = formatAmount(ch.amount);
    btn.dataset.label = labelText;
    btn.dataset.amount = amountText;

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
        b.textContent = "Worth checking";
        badges.append(b);
      }
      if (unsure) {
        const u = document.createElement("span");
        u.className = "badge-unsure";
        u.textContent = "Check on bill";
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
  $("status").textContent = "Reading your bill. This can take a minute.";

  try {
    const blob = await prepareImage(file);
    if (reqNo !== current.requestNo) return;

    const form = new FormData();
    form.append("file", blob, "bill.jpg");
    form.append("lang", $("lang").value);

    const res = await fetch("/api/scan", { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (reqNo !== current.requestNo) return;
    if (!res.ok) throw new Error(data.detail || "Could not read the bill.");

    if (current.blobUrl) URL.revokeObjectURL(current.blobUrl);
    current.blobUrl = URL.createObjectURL(blob);
    $("bill-img").src = current.blobUrl;
    $("dialog-img").src = current.blobUrl;
    current.scanId = data.scan_id;
    current.clips = {};

    renderBill(data);
    $("status").textContent = "";
    requestMainAudio();
  } catch (err) {
    if (reqNo !== current.requestNo) return;
    $("status").textContent = err.message || "Something went wrong. Try again.";
  }
});
