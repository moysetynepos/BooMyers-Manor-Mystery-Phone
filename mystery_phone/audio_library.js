"use strict";

const byId = (id) => document.getElementById(id);
const SVG_NS = "http://www.w3.org/2000/svg";
const ARCHIVE_ICON_SHAPES = {
  home: [["path", { d: "m3 10 9-7 9 7M5 9v11h14V9M9 20v-6h6v6" }]],
  phone: [["path", { d: "M5 4.5 8.2 3a1.5 1.5 0 0 1 2 .7l1.3 2.8a1.5 1.5 0 0 1-.4 1.8l-1.6 1.3a14 14 0 0 0 4.9 4.9l1.3-1.6a1.5 1.5 0 0 1 1.8-.4l2.8 1.3a1.5 1.5 0 0 1 .7 2L19.5 19a2 2 0 0 1-2.2 1.1A17 17 0 0 1 3.9 6.7 2 2 0 0 1 5 4.5Z" }]],
  library: [["path", { d: "M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 1 4 17.5zM4 5.5v12M8 7h8M8 10h8M8 13h5" }]],
  waveform: [["path", { d: "M3 12h2l2-6 4 12 3-9 2 6 2-3h3" }]],
  package: [["path", { d: "m12 3 9 5-9 5-9-5zM3 8v9l9 5 9-5V8M12 13v9M7.5 5.5l9 5" }]],
  gift: [["path", { d: "M20 12v9H4v-9M2 7h20v5H2zM12 7v14" }], ["path", { d: "M12 7H8.5a2.5 2.5 0 1 1 2.5-2.5V7ZM12 7h3.5A2.5 2.5 0 1 0 13 4.5V7Z" }]],
  settings: [["path", { d: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z" }], ["path", { d: "m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.7a8 8 0 0 1-1.5.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.5-.9l-1.7.7L6.3 16l1.4-1.1a8 8 0 0 1 0-1.8L6.3 12l1.4-2.4 1.7.7a8 8 0 0 1 1.5-.9l.3-1.8H14l.3 1.8a8 8 0 0 1 1.5.9l1.7-.7 1.4 2.4-1.4 1.1a8 8 0 0 1-.1 1.9Z" }]],
  menu: [["path", { d: "M4 6h16M4 12h16M4 18h16" }]],
  caretDown: [["path", { d: "m6 9 6 6 6-6" }]],
  chevronLeft: [["path", { d: "m15 18-6-6 6-6" }]],
  archive: [["path", { d: "M3 4h18v5H3zM5 9v11h14V9M9 13h6M10 16h4" }]],
};
let selectedAssetId = "";
let currentAsset = null;
let deletionUsageAvailable = false;
let eligibleDeletions = [];
let themes = [];
let characters = [];
let searchTimer = null;
let jobTimer = null;
let lastJobStateSignature = "";
let collections = [];
let currentSpeechPlan = null;
let usageSort = "least_used";

function archiveIcon(name, size = 22, className = "button-icon") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.7");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  if (className) svg.setAttribute("class", className);
  for (const [tag, attributes] of ARCHIVE_ICON_SHAPES[name] || []) {
    const shape = document.createElementNS(SVG_NS, tag);
    for (const [attribute, value] of Object.entries(attributes)) {
      shape.setAttribute(attribute, value);
    }
    svg.append(shape);
  }
  return svg;
}

function setArchiveDialogIcon(name) {
  byId("archive-dialog-icon").replaceChildren(archiveIcon(name, 30));
}

function ingressUrl(path) {
  return new URL(path, new URL("../", window.location.href)).toString();
}

async function downloadServerFile(path, filename) {
  try {
    const response = await fetch(ingressUrl(path), {
      cache: "no-store",
      credentials: "same-origin",
    });
    if (!response.ok) {
      throw new Error(
        `The Sound Archive download failed (HTTP ${response.status}). Refresh the page and try again.`,
      );
    }
    const responseBlob = await response.blob();
    const contentType = response.headers.get("content-type")
      || responseBlob.type
      || "application/octet-stream";
    const blob = new Blob([responseBlob], { type: contentType });
    const objectUrl = URL.createObjectURL(blob);
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);

    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.rel = "noopener";
    link.hidden = true;
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
    }
    showStatus("Download requested. Check your browser's download list.");
  } catch (error) {
    showStatus(
      error?.message || "The Sound Archive download could not be completed. Refresh the page and try again.",
      true,
    );
  }
}

function bindServerDownload(id, path, filename) {
  byId(id).addEventListener("click", (event) => {
    event.preventDefault();
    return downloadServerFile(path, filename);
  });
}

function showStatus(message, isError = false) {
  const element = byId("status");
  element.textContent = isError ? formatErrorForDisplay(message) : message;
  element.classList.toggle("archive-status-error", isError);
  element.setAttribute("role", isError ? "alert" : "status");
}

function archiveNextAction(message, status = 0, code = "") {
  const text = String(message || "").toLowerCase();
  if (
    status === 429
    || code.includes("rate_limit")
    || /daily limit|quota/.test(text)
  ) {
    return "Google AI Studio daily limits reset at 8:00 AM UK time / midnight Pacific Time. Resume the saved plan after then; completed clips stay cached and reuse costs £0.00.";
  }
  if (/asset|recording|sound archive|audio file/.test(text) || code.includes("asset")) {
    return "Open the Sound Archive, refresh the recording, and enable a valid approved asset or choose a replacement.";
  }
  if (/disk|storage|space/.test(text) || status === 507) {
    return "Free space in the add-on data storage or archive, then check the Support Report before trying again.";
  }
  if (/playback|browser|play the/.test(text)) {
    return "Tap Play again after allowing audio in the Home Assistant Companion App, and keep the saved recording unchanged.";
  }
  if (/provider|paid|speech|voice/.test(text) || code === "provider_execution_disabled") {
    return "Check Home Assistant Settings > Add-ons > BooMyers > Configuration. Confirm Audio production, Batch audio execution, and the provider key before approving another request.";
  }
  if (status === 401 || status === 403) {
    return "Open the Sound Archive through the authenticated Home Assistant ingress panel and check that archive management is enabled in add-on Configuration.";
  }
  if (status === 409) {
    return "Refresh the recording before saving again; existing files and revision history are unchanged.";
  }
  if (status >= 500) {
    return "Download the Support Report and check that the add-on is healthy. Do not repeat a provider request if it may already have been sent.";
  }
  return "Refresh the Sound Archive, check the selected values, and download the Support Report if the problem continues.";
}

function formatErrorForDisplay(error, fallback = "The Sound Archive could not complete this action.") {
  const message = typeof error === "string"
    ? error
    : (error && typeof error.message === "string" ? error.message : fallback);
  if (message.includes("What to do next:")) return message;
  const action = error && typeof error.nextAction === "string" && error.nextAction
    ? error.nextAction
    : archiveNextAction(
      message,
      error && Number.isInteger(error.status) ? error.status : 0,
      error && typeof error.code === "string" ? error.code : "",
    );
  return `${message} What to do next: ${action}`;
}

function requestOperation(path) {
  const endpoint = path.split("?")[0];
  const operations = {
    "api/options": "Load Sound Archive filter options",
    "api/diagnostics": "Load Sound Archive storage diagnostics",
    "api/audio-library/recordings": "Load Sound Archive recordings",
    "api/attributions.csv": "Load the Sound Archive attribution report",
    "api/preparations/collections": "Load audio preparation collections",
    "api/speech/batch-plan": "Load the Operator speech preparation preview",
    "api/preparations/jobs": "Load audio preparation jobs",
    "api/audio-library/catalogue.json": "Export the Sound Archive catalogue",
  };
  return {
    endpoint,
    label: operations[endpoint] || "Complete the Sound Archive request",
  };
}

async function request(path, options = {}) {
  const { endpoint, label } = requestOperation(path);
  let response;
  try {
    response = await fetch(ingressUrl(path), {
      cache: "no-store",
      credentials: "same-origin",
      ...options,
    });
  } catch (error) {
    throw new Error(
      `${label} could not reach BooMyers through Home Assistant ingress.`,
    );
  }
  const type = response.headers.get("content-type") || "";
  let body;
  try {
    body = type.includes("application/json")
      ? await response.json()
      : await response.text();
  } catch (_error) {
    throw new Error(
      `${label} returned an unreadable response.`,
    );
  }
  if (!response.ok) {
    const detail = body && typeof body === "object" && body.error
      ? body.error
      : "The request could not be completed.";
    const code = body && typeof body === "object" && typeof body.code === "string"
      ? body.code
      : "";
    let message = detail;
    let nextAction = body && typeof body === "object" && typeof body.next_action === "string"
      ? body.next_action
      : "";
    if (response.status === 429 || code.includes("rate_limit")) {
      message = "Google AI Studio has reached its current speech-request limit. No automatic retry was made.";
      nextAction = archiveNextAction(message, response.status, code);
    } else if (code === "provider_execution_disabled") {
      message = "Paid audio production is turned off in this add-on.";
      nextAction = archiveNextAction(message, response.status, code);
    } else if (!nextAction) {
      nextAction = archiveNextAction(detail, response.status, code);
    }
    const failure = new Error(`${message} What to do next: ${nextAction}`);
    failure.code = code;
    failure.status = response.status;
    failure.nextAction = nextAction;
    throw failure;
  }
  return body;
}

const archiveDialog = byId("archive-dialog");

function openTextExportDialog(title, text, label) {
  const textarea = document.createElement("textarea");
  textarea.className = "archive-export-text";
  textarea.readOnly = true;
  textarea.rows = 16;
  textarea.value = text;
  textarea.setAttribute("aria-label", label);

  const feedback = document.createElement("p");
  feedback.className = "report-copy-status";
  feedback.setAttribute("role", "status");
  feedback.setAttribute("aria-live", "polite");
  feedback.textContent = "If copying is blocked, use Select All and choose Copy from your phone's selection menu.";

  const actions = byId("archive-dialog-actions");
  actions.replaceChildren();
  const makeAction = (text, className, onClick) => {
    const control = document.createElement("button");
    control.type = "button";
    control.className = `button ${className}`;
    control.textContent = text;
    control.addEventListener("click", onClick);
    actions.append(control);
    return control;
  };
  const selectAll = () => {
    textarea.focus();
    textarea.select();
    textarea.setSelectionRange(0, textarea.value.length);
    feedback.textContent = `${label} selected. Tap Copy in your phone app's selection menu.`;
    feedback.className = "report-copy-status";
  };

  const copyText = async () => {
    let copied = false;
    textarea.focus();
    textarea.select();
    textarea.setSelectionRange(0, textarea.value.length);
    try {
      copied = typeof document.execCommand === "function"
        && document.execCommand("copy") === true;
    } catch (_error) {
      copied = false;
    }
    if (!copied) {
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(textarea.value);
          copied = true;
        }
      } catch (_error) {
        copied = false;
      }
    }
    if (copied) {
      feedback.textContent = `${label} copied to the clipboard.`;
      feedback.className = "report-copy-status report-copy-success";
      return;
    }
    selectAll();
    feedback.textContent = "Automatic copying is unavailable. The text is selected; choose Copy from your phone app's selection menu.";
  };

  byId("archive-dialog-content").replaceChildren(textarea, feedback);
  setArchiveDialogIcon("archive");
  byId("archive-dialog-title").textContent = title;
  makeAction("Copy", "button-secondary", copyText);
  makeAction("Select All", "button-secondary", selectAll);
  makeAction("Close", "button-primary", () => archiveDialog.close());
  if (!archiveDialog.open) archiveDialog.showModal();
  textarea.focus();
}

async function viewTextExport(path, title, label) {
  try {
    const exported = await request(path);
    const text = typeof exported === "string"
      ? exported
      : JSON.stringify(exported, null, 2);
    if (typeof text !== "string") {
      throw new Error("The requested export could not be displayed as text.");
    }
    openTextExportDialog(title, text, label);
  } catch (error) {
    showStatus(error?.message || "The requested export could not be opened.", true);
  }
}

async function viewCatalogueExport() {
  await viewTextExport(
    "api/audio-library/catalogue.json",
    "Sound Archive Catalogue",
    "Sound Archive catalogue JSON",
  );
}

async function viewAttributionExport() {
  await viewTextExport(
    "api/attributions.csv",
    "Sound Archive Attribution Report",
    "Sound Archive attribution CSV",
  );
}

byId("view-catalogue-button").addEventListener("click", viewCatalogueExport);
byId("view-attributions-button").addEventListener("click", viewAttributionExport);
bindServerDownload(
  "download-catalogue-button",
  "api/audio-library/catalogue.json",
  "boomyers-sound-archive-catalogue.json",
);
bindServerDownload(
  "download-attributions-button",
  "api/attributions.csv",
  "audio-library-attributions.csv",
);

function pickerValues(control) {
  if (!control?._archivePicker) return [];
  return control._archiveValues || [];
}

function refreshCustomSelect(control) {
  if (!control?._archivePicker) return;
  const selectedValues = pickerValues(control);
  const selected = selectedValues.map((value) => (
    control._archiveOptions.find((option) => option.value === value)?.label || value
  ));
  const text = control._archiveMultiple
    ? selected.length ? `${selected.length} selected` : "None selected"
    : selected[0] || control._archivePlaceholder || "Choose";
  control.textContent = text;
  control.title = selected.join(", ");
  control.setAttribute("aria-label", `${control._archiveLabel}: ${text}`);
}

function setCustomSelectValue(control, values, dispatchChange = false) {
  const requested = Array.isArray(values) ? values.map(String) : [];
  const options = control._archiveOptions || [];
  const selected = requested.map((value) => {
    const option = options.find((candidate) => (
      candidate.value === value || candidate.aliases?.includes(value)
    ));
    return options.length ? option?.value : value;
  }).filter((value) => value !== undefined);
  control._archiveValues = control._archiveMultiple
    ? [...new Set(selected)]
    : selected.slice(0, 1);
  control.value = control._archiveMultiple ? "" : (control._archiveValues[0] || "");
  refreshCustomSelect(control);
  if (dispatchChange) {
    control.dispatchEvent(new Event("change", { bubbles: true }));
  }
}

function fillOptions(control, items, includeShared = false) {
  const current = pickerValues(control);
  const allLabel = control.id === "theme-filter"
    ? "All themes"
    : control.id === "character-filter"
      ? "All characters"
      : control.id === "category-filter"
        ? "All categories"
        : "Choose";
  const options = control.id.endsWith("-filter")
    ? [{ value: "", label: allLabel }]
    : [];
  if (includeShared) {
    options.push({ value: "shared", label: "Shared / general purpose" });
  }
  options.push(...items.map((item) => ({
    value: String(item.id),
    label: String(item.label || item.name),
    aliases: Array.isArray(item.aliases) ? item.aliases.map(String) : [],
  })));
  control._archiveOptions = options;
  control._archivePlaceholder = allLabel;
  setCustomSelectValue(control, current);
}

function formatAudioTime(seconds) {
  if (!Number.isFinite(seconds)) return "0:00";
  return `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60).toString().padStart(2, "0")}`;
}

function installCustomAudioPlayer(audio, label) {
  const controls = document.createElement("div");
  controls.className = "archive-audio-controls";
  const play = document.createElement("button");
  play.type = "button";
  play.className = "button button-secondary archive-audio-play";
  play.textContent = "▶  Play";
  play.setAttribute("aria-label", `Play ${label}`);
  const progress = document.createElement("input");
  progress.type = "range";
  progress.min = "0";
  progress.max = "1000";
  progress.value = "0";
  progress.disabled = true;
  progress.setAttribute("aria-label", `${label} playback position`);
  const time = document.createElement("span");
  time.className = "archive-audio-time";
  time.textContent = "0:00 / 0:00";
  controls.append(play, progress, time);
  audio.classList.add("archive-audio-element");
  audio.insertAdjacentElement("afterend", controls);

  play.addEventListener("click", async () => {
    try {
      if (audio.paused) await audio.play();
      else audio.pause();
    } catch (error) {
      showStatus(
        error?.name === "NotAllowedError"
          ? `${label} could not be played because the browser has not allowed audio yet.`
          : `${label} could not be played.`,
        true,
      );
    }
  });
  progress.addEventListener("input", () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      audio.currentTime = (Number(progress.value) / 1000) * audio.duration;
    }
  });
  const update = () => {
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    const elapsed = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    progress.disabled = duration <= 0;
    progress.value = duration > 0 ? String(Math.round((elapsed / duration) * 1000)) : "0";
    time.textContent = `${formatAudioTime(elapsed)} / ${formatAudioTime(duration)}`;
    const playing = !audio.paused && !audio.ended;
    play.textContent = playing ? "Ⅱ  Pause" : "▶  Play";
    play.setAttribute("aria-label", `${playing ? "Pause" : "Play"} ${label}`);
  };
  for (const event of ["play", "pause", "ended", "timeupdate", "loadedmetadata", "durationchange", "error"]) {
    audio.addEventListener(event, update);
  }
}

function openCustomSelect(control) {
  const values = new Set(pickerValues(control));
  const options = document.createElement("div");
  options.className = "dialog-options archive-select-options";
  options.setAttribute("role", "listbox");
  options.setAttribute("aria-label", control._archiveLabel);
  options.setAttribute("aria-multiselectable", String(control._archiveMultiple));
  const selectable = [];
  for (const item of control._archiveOptions) {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "dialog-option";
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(values.has(item.value)));
    option.textContent = item.label;
    option.addEventListener("click", () => {
      if (control._archiveMultiple) {
        if (values.has(item.value)) values.delete(item.value);
        else values.add(item.value);
        option.setAttribute("aria-selected", String(values.has(item.value)));
        option.classList.toggle("is-selected", values.has(item.value));
      } else {
        setCustomSelectValue(control, [item.value], true);
        archiveDialog.close();
      }
    });
    if (values.has(item.value)) option.classList.add("is-selected");
    options.append(option);
    selectable.push(option);
  }
  setArchiveDialogIcon(control._archiveMultiple ? "menu" : "caretDown");
  byId("archive-dialog-title").textContent = control._archiveLabel;
  byId("archive-dialog-content").replaceChildren(options);
  const actions = byId("archive-dialog-actions");
  actions.replaceChildren();
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "button button-quiet";
  cancel.textContent = "Cancel";
  cancel.addEventListener("click", () => archiveDialog.close());
  actions.append(cancel);
  if (control._archiveMultiple) {
    const apply = document.createElement("button");
    apply.type = "button";
    apply.className = "button button-primary";
    apply.textContent = "Apply Selection";
    apply.addEventListener("click", () => {
      setCustomSelectValue(control, [...values], true);
      archiveDialog.close();
    });
    actions.append(apply);
  }
  archiveDialog.showModal();
  selectable[0]?.focus();
}

function installCustomSelectors(root = document) {
  const speechKeys = [
    ["", "Not an Operator message"],
    ["technical_failure", "Technical connection failure"],
    ["switchboard_greeting", "Switchboard greeting"],
    ["connection_failure", "Connection failure"],
    ["no_active_adventure", "No active adventure"],
    ["progress_saved", "Progress saved"],
    ["hint_introduction", "Hint introduction"],
    ["replay_introduction", "Replay introduction"],
    ["recovery_message", "Recovery message"],
    ["invalid_number", "Invalid number"],
    ["maintenance_message", "Maintenance message"],
    ["incorrect_answer_4", "Incorrect answer — four lives"],
    ["incorrect_answer_3", "Incorrect answer — three lives"],
    ["incorrect_answer_2", "Incorrect answer — two lives"],
    ["final_life_warning", "Final-life warning"],
    ["directory_instructions", "Directory instructions"],
  ].map(([value, label]) => ({ value, label }));
  const overlapChoices = [
    ["duck_under_dialogue", "Quieter beneath speech"],
    ["between_dialogue_only", "Only between spoken lines"],
    ["never_overlap_dialogue", "Never over speech"],
    ["allow_overlap", "May overlap speech"],
  ].map(([value, label]) => ({ value, label }));
  const puzzleChoices = [
    ["not_verified", "Not checked for sound puzzles"],
    ["owner_approved_single_event", "I verified one clear audible event"],
  ].map(([value, label]) => ({ value, label }));
  const staticOptions = {
    "state-filter": [
      ["all", "All recordings"],
      ["enabled", "Enabled"],
      ["disabled", "Disabled"],
      ["needs_review", "Needs review"],
    ].map(([value, label]) => ({ value, label })),
    "edit-speech-overlap": overlapChoices,
    "new-speech-overlap": overlapChoices,
    "edit-puzzle-safety": puzzleChoices,
    "new-puzzle-safety": puzzleChoices,
    "edit-speech-key": speechKeys,
    "upload-speech-key": speechKeys,
    "speech-form-key": speechKeys.filter((option) => option.value),
  };
  for (const control of root.querySelectorAll("[data-archive-picker]")) {
    if (control._archivePicker) continue;
    control._archivePicker = true;
    control._archiveLabel = control.getAttribute("aria-label")
      || control.closest("label")?.firstChild?.textContent?.trim()
      || "Choose an option";
    control._archiveMultiple = control.dataset.multiple === "true";
    control._archiveOptions = staticOptions[control.id] || [];
    control._archivePlaceholder = control.textContent.trim();
    control.setAttribute("aria-haspopup", "dialog");
    control.addEventListener("click", () => openCustomSelect(control));
    setCustomSelectValue(
      control,
      control.value ? [control.value] : [],
    );
  }
}

archiveDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  archiveDialog.close();
});
archiveDialog.addEventListener("click", (event) => {
  if (event.target === archiveDialog) archiveDialog.close();
});

byId("archive-open-navigation").addEventListener("click", () => {
  const content = document.createElement("div");
  content.className = "dialog-options";
  for (const [page, label, icon] of [
    ["dashboard", "Main Dashboard", "home"],
    ["telephone", "The Telephone", "phone"],
    ["library", "Adventure Library", "library"],
    ["sound-archive", "The Sound Archive", "waveform"],
    ["production", "The Production Office", "package"],
    ["christmas", "Christmas Eve", "gift"],
    ["control-room", "The Control Room", "settings"],
  ]) {
    const link = document.createElement("a");
    link.className = "dialog-option";
    link.href = `../#${page}`;
    link.setAttribute("aria-current", String(page === "sound-archive"));
    const labelContent = document.createElement("span");
    labelContent.className = "dialog-option-label";
    labelContent.append(archiveIcon(icon, 22), document.createTextNode(label));
    link.append(labelContent);
    if (page === "sound-archive") {
      const current = document.createElement("span");
      current.className = "dialog-current-badge";
      current.textContent = "Current";
      link.append(current);
    }
    link.addEventListener("click", () => archiveDialog.close());
    content.append(link);
  }
  setArchiveDialogIcon("menu");
  byId("archive-dialog-title").textContent = "BooMyers Sections";
  byId("archive-dialog-content").replaceChildren(content);
  byId("archive-dialog-actions").replaceChildren();
  const close = document.createElement("button");
  close.type = "button";
  close.className = "button button-quiet";
  close.textContent = "Close";
  close.addEventListener("click", () => archiveDialog.close());
  byId("archive-dialog-actions").append(close);
  archiveDialog.showModal();
  content.querySelector("a")?.focus();
});

function confirmArchiveAction({
  title,
  message,
  confirm = "Confirm",
  danger = false,
  onConfirm,
  preview = null,
}) {
  byId("archive-dialog-icon").textContent = danger ? "!" : "?";
  byId("archive-dialog-title").textContent = title;
  const copy = document.createElement("p");
  copy.className = "body-copy";
  copy.textContent = message;
  byId("archive-dialog-content").replaceChildren(copy);
  if (preview) byId("archive-dialog-content").append(preview);
  const actions = byId("archive-dialog-actions");
  actions.replaceChildren();
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "button button-quiet";
  cancel.textContent = "Cancel";
  cancel.addEventListener("click", () => archiveDialog.close());
  const accept = document.createElement("button");
  accept.type = "button";
  accept.className = `button ${danger ? "button-danger" : "button-primary"}`;
  accept.textContent = confirm;
  accept.addEventListener("click", async () => {
    accept.disabled = true;
    try {
      await onConfirm();
      archiveDialog.close();
    } catch (error) {
      accept.disabled = false;
      const notice = document.createElement("p");
      notice.className = "dialog-error";
      notice.setAttribute("role", "alert");
      notice.textContent = formatErrorForDisplay(error);
      byId("archive-dialog-content").append(notice);
    }
  });
  actions.append(cancel, accept);
  archiveDialog.showModal();
  cancel.focus();
}

function formatFileSize(bytes) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value < 0) return "Unknown";
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024).toFixed(1)} KB`;
}

function formatStorageSize(bytes) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value < 0) return "Unknown";
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(1)} GB`;
  return `${(value / 1024 ** 2).toFixed(1)} MB`;
}

function updateStorageSummary(diagnostics) {
  const notes = [];
  if (diagnostics.soft_limit_exceeded) {
    notes.push("Soft allocation exceeded; existing recordings were kept.");
  }
  if (diagnostics.low_space) notes.push("Free storage is low.");
  byId("storage").textContent =
    `Library: ${formatStorageSize(diagnostics.permanent_bytes)} used · ` +
    `${formatStorageSize(diagnostics.free_bytes)} free` +
    (notes.length ? ` · ${notes.join(" ")}` : "");
}

function humanize(value) {
  if (value == null || value === "") return "Unknown";
  return String(value)
    .replace(/[._-]+/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function friendlyCategory(category) {
  const labels = {
    ambience: "Ambient sound",
    music: "Music",
    operator_speech: "Voice phrase",
    reusable_speech: "Voice phrase",
    sfx: "Sound effect",
    sound_effect: "Sound effect",
    puzzle_sound: "Sound clue",
  };
  return labels[category] || humanize(category);
}

function statusForAsset(asset) {
  if (asset.technical_metadata?.approval_status === "needs_review") {
    return { label: "Needs review", value: "needs-review" };
  }
  return asset.enabled
    ? { label: "Enabled", value: "enabled" }
    : { label: "Disabled", value: "disabled" };
}

function setRecordingStatus(element, asset) {
  const status = statusForAsset(asset);
  element.textContent = status.label;
  element.className = `recording-status recording-status-${status.value}`;
}

function updateDeleteControl(asset = currentAsset) {
  if (!asset) return;
  const deleteButton = byId("delete-recording-button");
  const deleteReason = byId("delete-recording-reason");
  const usedIn = asset.used_in_adventures || [];
  let blockedReason = "";
  if (asset.id.startsWith("core_foley.")) {
    blockedReason = "Built-in sound effects can be disabled but cannot be permanently deleted.";
  } else if (!deletionUsageAvailable) {
    blockedReason = "Saved-adventure use could not be checked, so deletion is unavailable. Refresh the Sound Archive and try again.";
  } else if (usedIn.length || Number(asset.usage_count || 0) > 0) {
    blockedReason = usedIn.length
      ? `This recording is used by saved adventure(s): ${usedIn.join(", ")}.`
      : "This recording is in use by a saved adventure.";
  }
  deleteButton.disabled = Boolean(blockedReason);
  deleteButton.setAttribute("aria-describedby", "delete-recording-reason");
  deleteReason.textContent = blockedReason;
  deleteReason.hidden = !blockedReason;
}

function selectedValues(select) {
  return pickerValues(select).filter(Boolean);
}

function selectedCommaValues(value) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function appendTechnical(container, technical) {
  container.replaceChildren();
  const items = [
    ["Duration", `${technical.duration_seconds ?? "Unknown"} seconds`],
    ["Format", technical.file_format === "pcm_s16le" ? "PCM, 16-bit" : humanize(technical.file_format)],
    ["Sample rate", `${technical.sample_rate_hz ?? "Unknown"} Hz`],
    ["Channels", technical.channels ?? "Unknown"],
    ["Original file size", formatFileSize(technical.file_size_bytes)],
    ["Telephone file size", formatFileSize(technical.telephone_file_size_bytes)],
    ["Recording checks", humanize(technical.validation_status)],
    ["Telephone conversion", humanize(technical.telephone_conversion_status)],
    ["Audio quality", humanize(technical.quality?.status || "Not checked")],
    ["Peak level", technical.quality?.peak_dbfs == null ? "Unknown" : `${technical.quality.peak_dbfs} dBFS`],
    ["RMS level", technical.quality?.rms_dbfs == null ? "Unknown" : `${technical.quality.rms_dbfs} dBFS`],
    ["Clipped samples", technical.quality?.clipped_fraction == null ? "Unknown" : `${(technical.quality.clipped_fraction * 100).toFixed(3)}%`],
  ];
  for (const [label, value] of items) {
    const cell = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = `${label}: `;
    cell.append(strong, document.createTextNode(String(value)));
    container.append(cell);
  }
}

function appendPhraseMetadata(container, asset) {
  container.replaceChildren();
  const entries = [
    ["Phrase purpose", asset.phrase_slot],
    ["Theme", asset.theme_scope],
    ["Speaker role", asset.role],
    ["Character", asset.character_id],
    ["Voice assignment", asset.voice_id],
    ["Speech model", asset.tts_model],
    ["Performance notes", asset.performance_direction],
  ].filter(([, value]) => value);
  container.hidden = entries.length === 0;
  for (const [label, value] of entries) {
    const cell = document.createElement("div");
    if (label === "Performance notes") {
      cell.className = "technical-multiline";
    }
    const strong = document.createElement("strong");
    strong.textContent = `${label}: `;
    cell.append(strong, document.createTextNode(String(value)));
    container.append(cell);
  }
}

function appendProvenance(container, asset) {
  container.replaceChildren();
  const relevance = asset.source_relevance || {};
  const entries = [
    ["Source", asset.source || "Not recorded"],
    ["Original source title", asset.source_title || "Not recorded"],
    ["Original source description", asset.source_description || "Not recorded"],
    ["Source creator", asset.source_creator || asset.attribution || "Not recorded"],
    ["Licence", asset.source_licence || asset.licence || "Not recorded"],
    ["Attribution", asset.attribution || "Not recorded"],
    ["Changes made", asset.modification_notice || "None recorded"],
    ["Recording checks", humanize(asset.technical_validation_status || "Not assessed")],
    ["Source match review", `${humanize(relevance.status || "not_assessed")} (${Number(relevance.score || 0).toFixed(3)})`],
    ["Matched required concepts", (relevance.matched_required_concepts || []).join("; ") || "None"],
    ["Missing required concepts", (relevance.missing_required_concepts || []).join("; ") || "None"],
    ["Matched preferred concepts", (relevance.matched_preferred_concepts || []).join("; ") || "None"],
    ["Incompatible concepts", (relevance.incompatible_concepts || []).join("; ") || "None"],
    ["Metadata fields checked", (relevance.metadata_fields_considered || []).join(", ") || "None"],
    ["Assessment uncertainty", relevance.uncertainty || "Metadata matching does not verify audible contents."],
    ["Original generation prompt", asset.source_prompt || "Not applicable"],
    ["Prompt SHA-256", asset.source_prompt_sha256 || "Not applicable"],
  ];
  for (const [label, value] of entries) {
    const cell = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = `${label}: `;
    cell.append(strong, document.createTextNode(String(value)));
    container.append(cell);
  }
  if (asset.source_url) {
    const cell = document.createElement("div");
    const link = document.createElement("a");
    link.textContent = "Open original source / provider documentation";
    link.href = asset.source_url;
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    cell.append(link);
    container.append(cell);
  }
}

function fillSelectValues(select, values) {
  setCustomSelectValue(select, values || []);
}

function setFormValue(form, name, value) {
  const input = form.elements.namedItem(name);
  if (!input) return;
  if (input._archivePicker) {
    setCustomSelectValue(input, value == null || value === "" ? [] : [String(value)]);
  } else if (input.type === "checkbox") {
    input.checked = value === true;
  } else {
    input.value = value ?? "";
  }
}

function populateMetadata(asset) {
  const form = byId("metadata-form");
  selectedAssetId = asset.id;
  form.dataset.metadataRevision = String(asset.metadata_revision);
  form.dataset.assetRevision = String(asset.revision);
  byId("empty-selection").hidden = true;
  form.hidden = false;
  byId("asset-name").textContent = asset.display_name;
  byId("asset-id").textContent = `Asset ID: ${asset.id}`;
  byId("asset-revision").textContent = `Revision ${asset.revision}`;
  byId("asset-usage").textContent = `Used ${asset.usage_count || 0} times`;
  setRecordingStatus(byId("asset-status"), asset);
  const fileHealth = asset.recording_file_health || {};
  const fileWarning = byId("recording-file-warning");
  fileWarning.hidden = !["missing", "broken"].includes(fileHealth.status);
  fileWarning.textContent = fileWarning.hidden
    ? ""
    : fileHealth.message || "The saved recording file is unavailable.";
  const wording = asset.spoken_text || asset.speech_text || "";
  const spokenWording = byId("spoken-wording");
  spokenWording.hidden = !wording;
  spokenWording.replaceChildren();
  if (wording) {
    const heading = document.createElement("strong");
    heading.textContent = "Spoken wording: ";
    spokenWording.append(heading, document.createTextNode(wording));
  }
  const approvalPending =
    asset.technical_metadata?.approval_status === "needs_review";
  currentAsset = asset;
  const primary = byId("primary-action");
  primary.textContent = approvalPending
    ? "Approve & Enable"
    : asset.enabled ? "Disable" : "Enable";
  primary.dataset.action = approvalPending
    ? "approve"
    : asset.enabled ? "disable" : "enable";
  primary.className = `button ${asset.enabled && !approvalPending ? "button-secondary" : "button-primary"}`;

  updateDeleteControl(asset);
  byId("replace-button").disabled = false;
  setFormValue(form, "display_name", asset.display_name);
  setFormValue(form, "category", asset.category);
  setFormValue(form, "description", asset.description);
  setFormValue(form, "intended_use", asset.intended_use);
  setFormValue(form, "prohibited_uses", (asset.prohibited_uses || []).join("\n"));
  setFormValue(form, "default_gain_db", asset.default_gain_db);
  setFormValue(form, "speech_overlap_behavior", asset.speech_overlap_behavior);
  setFormValue(form, "puzzle_safety", asset.puzzle_safety || "not_verified");
  setFormValue(form, "loop_suitable", asset.loop_suitable);
  setFormValue(form, "fade_in", asset.fade_preferences?.in_seconds);
  setFormValue(form, "fade_out", asset.fade_preferences?.out_seconds);
  setFormValue(form, "maximum_duration", asset.suggested_duration_limits?.maximum_seconds);
  setFormValue(
    form,
    "default_playback_duration_seconds",
    asset.default_playback_duration_seconds,
  );
  setFormValue(form, "alternative_group", asset.alternative_group);
  setFormValue(form, "selection_weight", asset.selection_weight);
  setFormValue(form, "overrides", (asset.overrides || []).join(", "));
  setFormValue(form, "source", asset.source);
  setFormValue(form, "source_url", asset.source_url);
  setFormValue(form, "source_title", asset.source_title);
  setFormValue(form, "source_description", asset.source_description);
  setFormValue(form, "source_categories", (asset.source_categories || []).join(", "));
  setFormValue(form, "source_creator", asset.source_creator);
  setFormValue(form, "source_licence", asset.source_licence);
  setFormValue(form, "modification_notice", asset.modification_notice);
  setFormValue(form, "attribution", asset.attribution);
  setFormValue(form, "licence", asset.licence);
  setFormValue(form, "owner_supplied", asset.owner_supplied);
  setFormValue(form, "speech_text", asset.speech_text || "");
  setFormValue(form, "speech_key", asset.speech_key);
  setFormValue(form, "enabled", asset.enabled);
  setFormValue(form, "interpretations", (asset.interpretations || []).join(", "));
  fillSelectValues(byId("themes"), asset.themes);
  fillSelectValues(byId("characters"), asset.characters);
  appendTechnical(byId("technical"), asset.technical_metadata || {});
  appendPhraseMetadata(byId("phrase-metadata"), asset);
  appendProvenance(byId("provenance"), asset);
  const prefix = `api/assets/${encodeURIComponent(asset.id)}`;
  byId("original-preview").src = ingressUrl(`${prefix}/master?revision=${asset.revision}`);
  byId("telephone-preview").src = ingressUrl(`${prefix}/telephone?revision=${asset.revision}`);
  byId("original-preview").load();
  byId("telephone-preview").load();
}

async function openAsset(assetId) {
  try {
    const asset = await request(`api/assets/${encodeURIComponent(assetId)}`);
    populateMetadata(asset);
    for (const button of byId("asset-list").querySelectorAll("button[data-asset-id]")) {
      button.setAttribute("aria-current", String(button.dataset.assetId === assetId));
    }
    byId("metadata-form").scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "start",
    });
    return null;
  } catch (error) {
    showStatus(error.message, true);
    return error;
  }
}

function appendAssetItem(list, asset) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.assetId = asset.id;
  button.setAttribute("aria-current", String(asset.id === selectedAssetId));
  const title = document.createElement("strong");
  title.textContent = asset.display_name;
  const status = document.createElement("span");
  setRecordingStatus(status, asset);
  const category = document.createElement("span");
  category.className = "recording-category";
  category.textContent = friendlyCategory(asset.category);
  const identifier = document.createElement("span");
  identifier.className = "recording-identifier";
  identifier.textContent = `Asset ID: ${asset.id} · Revision ${asset.revision}`;
  const usage = document.createElement("span");
  usage.className = "recording-usage";
  usage.textContent = `Used ${asset.usage_count || 0} times`;
  button.append(title, status, category, identifier, usage);
  button.addEventListener("click", () => openAsset(asset.id));
  item.append(button);
  list.append(item);
}

async function refreshAssets() {
  const query = new URLSearchParams();
  const search = byId("search").value.trim();
  const state = byId("state-filter").value;
  if (search) query.set("q", search);
  if (state !== "all") query.set("status", state);
  if (byId("theme-filter").value) query.set("theme", byId("theme-filter").value);
  if (byId("category-filter").value) query.set("category", byId("category-filter").value);
  if (byId("character-filter").value) query.set("character", byId("character-filter").value);
  try {
    const assets = await request(`api/audio-library/recordings?${query}`);
    assets.sort((left, right) => {
      if (usageSort === "most_used") {
        return (right.usage_count || 0) - (left.usage_count || 0)
          || left.display_name.localeCompare(right.display_name);
      }
      if (usageSort === "title") {
        return left.display_name.localeCompare(right.display_name);
      }
      return (left.usage_count || 0) - (right.usage_count || 0)
        || left.display_name.localeCompare(right.display_name);
    });
    const list = byId("asset-list");
    list.replaceChildren();
    for (const asset of assets) appendAssetItem(list, asset);
    if (!assets.length) {
      const empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "No recordings match these filters.";
      list.append(empty);
    }
    return null;
  } catch (error) {
    showStatus(error.message, true);
    return error;
  }
}

async function refreshDeletionSummary() {
  const button = byId("delete-unused-button");
  button.disabled = true;
  button.textContent = "Delete Unused Disabled (checking…)";
  button.title = "Checking saved adventures before allowing deletion.";
  try {
    const summary = await request(
      "api/audio-library/recordings/unused-disabled",
    );
    const count = Number(summary.eligible_count);
    if (
      !Number.isInteger(count)
      || count < 0
      || !Array.isArray(summary.eligible_recordings)
      || summary.eligible_recordings.length !== count
      || summary.eligible_recordings.some((item) => (
        !item
        || typeof item.asset_id !== "string"
        || typeof item.title !== "string"
        || !Number.isInteger(item.revision)
        || !["disabled", "needs_review"].includes(item.status)
      ))
    ) {
      throw new Error("The unused-recording count was invalid.");
    }
    eligibleDeletions = summary.eligible_recordings;
    button.dataset.eligibleCount = String(count);
    button.textContent = `Delete Unused Disabled (${count})`;
    button.disabled = count === 0;
    deletionUsageAvailable = true;
    updateDeleteControl();
    button.title = count
      ? `Permanently delete ${count} disabled or waiting-for-review recording(s) not used by a saved adventure.`
      : "There are no unused disabled or waiting-for-review recordings eligible for deletion.";
    return null;
  } catch (error) {
    eligibleDeletions = [];
    button.dataset.eligibleCount = "0";
    button.textContent = "Delete Unused Disabled (unavailable)";
    button.title = "Saved-adventure recording use could not be verified.";
    deletionUsageAvailable = false;
    updateDeleteControl();
    showStatus(error.message, true);
    return error;
  }
}

async function refreshAfterMutation(assetId, completedMessage) {
  const [assetsError, summaryError] = await Promise.all([
    refreshAssets(),
    refreshDeletionSummary(),
  ]);
  let error = assetsError || summaryError;
  if (!error && assetId) error = await openAsset(assetId);
  if (!error) return true;
  showStatus(
    `${completedMessage} The change was saved, but the Sound Archive could not be fully refreshed: ${error.message}. Reload the Sound Archive before making another change.`,
    true,
  );
  return false;
}

function openUsageSortChooser() {
  const choices = [
    ["least_used", "Least used first"],
    ["most_used", "Most used first"],
    ["title", "Title"],
  ];
  const options = document.createElement("div");
  options.className = "dialog-options";
  options.setAttribute("role", "listbox");
  options.setAttribute("aria-label", "Sort recordings");
  for (const [value, label] of choices) {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "dialog-option";
    option.textContent = label;
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(value === usageSort));
    option.addEventListener("click", () => {
      usageSort = value;
      byId("usage-sort-trigger").textContent = label;
      archiveDialog.close();
      void refreshAssets();
    });
    options.append(option);
  }
  byId("archive-dialog-icon").textContent = "↕";
  byId("archive-dialog-title").textContent = "Sort Sound Archive recordings";
  byId("archive-dialog-content").replaceChildren(options);
  byId("archive-dialog-actions").replaceChildren();
  const close = document.createElement("button");
  close.type = "button";
  close.className = "button button-quiet";
  close.textContent = "Close";
  close.addEventListener("click", () => archiveDialog.close());
  byId("archive-dialog-actions").append(close);
  archiveDialog.showModal();
  options.querySelector("button")?.focus();
}

byId("usage-sort-trigger").addEventListener("click", openUsageSortChooser);

function formMetadata(form) {
  const data = new FormData(form);
  const metadata = {
    display_name: String(data.get("display_name") || ""),
    category: String(data.get("category") || ""),
    themes: selectedValues(byId("themes")),
    characters: selectedValues(byId("characters")),
    interpretations: selectedCommaValues(String(data.get("interpretations") || "")),
    description: String(data.get("description") || ""),
    intended_use: String(data.get("intended_use") || ""),
    prohibited_uses: String(data.get("prohibited_uses") || "").split("\n").map((item) => item.trim()).filter(Boolean),
    default_gain_db: Number(data.get("default_gain_db")),
    loop_suitable: data.get("loop_suitable") === "on",
    fade_preferences: {
      in_seconds: Number(data.get("fade_in") || 0),
      out_seconds: Number(data.get("fade_out") || 0),
    },
    suggested_duration_limits: {
      minimum_seconds: 0,
      maximum_seconds: Number(data.get("maximum_duration") || 600),
    },
    default_playback_duration_seconds:
      String(data.get("default_playback_duration_seconds") || "").trim()
        ? Number(data.get("default_playback_duration_seconds"))
        : null,
    speech_overlap_behavior: pickerValues(byId("edit-speech-overlap"))[0]
      || "duck_under_dialogue",
    puzzle_safety: pickerValues(byId("edit-puzzle-safety"))[0]
      || "not_verified",
    alternative_group: String(data.get("alternative_group") || ""),
    selection_weight: Number(data.get("selection_weight") || 1),
    overrides: selectedCommaValues(String(data.get("overrides") || "")),
    source: String(data.get("source") || ""),
    source_url: String(data.get("source_url") || ""),
    source_title: String(data.get("source_title") || ""),
    source_description: String(data.get("source_description") || ""),
    source_categories: selectedCommaValues(
      String(data.get("source_categories") || ""),
    ),
    source_creator: String(data.get("source_creator") || ""),
    source_licence: String(data.get("source_licence") || ""),
    modification_notice: String(data.get("modification_notice") || ""),
    attribution: String(data.get("attribution") || ""),
    licence: String(data.get("licence") || ""),
    owner_supplied: data.get("owner_supplied") === "on",
    enabled: data.get("enabled") === "on",
    speech_text: String(data.get("speech_text") || ""),
    speech_key: pickerValues(byId("edit-speech-key"))[0] || "",
    expected_metadata_revision: Number(form.dataset.metadataRevision),
  };
  if (!metadata.speech_text) delete metadata.speech_text;
  return metadata;
}

byId("metadata-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedAssetId) return;
  const assetId = selectedAssetId;
  try {
    await request(`api/assets/${encodeURIComponent(assetId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(formMetadata(event.currentTarget)),
    });
    if (!await refreshAfterMutation(assetId, "Recording changes were saved.")) return;
    showStatus("Recording changes saved.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  data.set("themes", JSON.stringify(selectedValues(byId("new-themes"))));
  data.set("characters", JSON.stringify(selectedValues(byId("new-characters"))));
  data.set(
    "speech_overlap_behavior",
    pickerValues(byId("new-speech-overlap"))[0] || "duck_under_dialogue",
  );
  data.set(
    "puzzle_safety",
    pickerValues(byId("new-puzzle-safety"))[0] || "not_verified",
  );
  data.set("speech_key", pickerValues(byId("upload-speech-key"))[0] || "");
  try {
    const asset = await request("api/assets", { method: "POST", body: data });
    form.reset();
    fillSelectValues(byId("new-themes"), []);
    fillSelectValues(byId("new-characters"), []);
    setCustomSelectValue(byId("new-speech-overlap"), ["duck_under_dialogue"]);
    setCustomSelectValue(byId("new-puzzle-safety"), ["not_verified"]);
    setCustomSelectValue(byId("upload-speech-key"), []);
    if (!await refreshAfterMutation(asset.id, `Uploaded and validated ${asset.display_name}.`)) return;
    showStatus(`Uploaded and validated ${asset.display_name}.`);
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("replace-button").addEventListener("click", async () => {
  const file = byId("replacement").files[0];
  if (!selectedAssetId || !file) {
    showStatus("Choose an asset and a replacement file first.", true);
    return;
  }
  const data = new FormData();
  data.set("audio", file);
  try {
    const asset = await request(`api/assets/${encodeURIComponent(selectedAssetId)}/recording`, {
      method: "PUT",
      headers: {
        "If-Match": `"${byId("metadata-form").dataset.metadataRevision}"`,
      },
      body: data,
    });
    byId("replacement").value = "";
    if (!await refreshAfterMutation(
      asset.id,
      `Validated replacement saved as revision ${asset.revision}.`,
    )) return;
    showStatus(`Validated replacement saved as revision ${asset.revision}.`);
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("primary-action").addEventListener("click", async () => {
  if (!selectedAssetId) return;
  const assetId = selectedAssetId;
  const action = byId("primary-action").dataset.action;
  const metadataRevision = byId("metadata-form").dataset.metadataRevision;
  if (action === "disable") {
    confirmArchiveAction({
      title: "Disable this recording?",
      message: "It will no longer be selected for new playback. Its files and revision history will remain in the Sound Archive.",
      confirm: "Disable Recording",
      danger: true,
      onConfirm: async () => {
        await request(`api/assets/${encodeURIComponent(assetId)}/disable`, {
          method: "POST",
          headers: { "If-Match": `"${metadataRevision}"` },
        });
        if (!await refreshAfterMutation(
          assetId,
          "Recording disabled. Its files and revision history were retained.",
        )) return;
        showStatus("Recording disabled. Its files and revision history were retained.");
      },
    });
    return;
  }
  try {
    if (action === "approve") {
      await request(`api/assets/${encodeURIComponent(assetId)}/approve`, {
        method: "POST",
        headers: { "If-Match": `"${metadataRevision}"` },
      });
    } else {
      await request(`api/assets/${encodeURIComponent(assetId)}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "If-Match": `"${metadataRevision}"`,
        },
        body: JSON.stringify({ enabled: true }),
      });
    }
    if (!await refreshAfterMutation(
      assetId,
      action === "approve"
        ? "Recording approved and enabled for new playback."
        : "Recording enabled for new playback.",
    )) return;
    showStatus(
      action === "approve"
        ? "Recording approved and enabled for new playback."
        : "Recording enabled for new playback.",
    );
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("delete-recording-button").addEventListener("click", () => {
  if (!selectedAssetId || byId("delete-recording-button").disabled) return;
  const assetId = selectedAssetId;
  const revision = byId("metadata-form").dataset.assetRevision;
  const title = byId("asset-name").textContent;
  confirmArchiveAction({
    title: "Permanently delete this recording?",
    message: `${title} and its local audio files will be permanently removed from the Sound Archive. This cannot be undone.`,
    confirm: "Delete Permanently",
    danger: true,
    onConfirm: async () => {
      const query = new URLSearchParams({ revision });
      const result = await request(
        `api/assets/${encodeURIComponent(assetId)}?${query}`,
        { method: "DELETE" },
      );
      selectedAssetId = "";
      currentAsset = null;
      byId("metadata-form").hidden = true;
      byId("empty-selection").hidden = false;
      byId("empty-selection").textContent = "Choose a recording or add one below.";
      byId("replace-button").disabled = true;
      updateStorageSummary(result.storage_usage || {});
      const completion = result.cleanup_warning
        ? `${result.title} was removed from the archive. ${result.cleanup_warning}`
        : `${result.title} was permanently deleted.`;
      if (!await refreshAfterMutation("", completion)) return;
      showStatus(
        completion,
        Boolean(result.cleanup_warning),
      );
    },
  });
});

byId("delete-unused-button").addEventListener("click", () => {
  const count = Number(byId("delete-unused-button").dataset.eligibleCount || 0);
  const recordings = eligibleDeletions.slice();
  if (!Number.isInteger(count) || count < 1 || recordings.length !== count) return;
  const preview = document.createElement("ul");
  preview.className = "deletion-preview-list";
  for (const recording of recordings) {
    const item = document.createElement("li");
    item.className = "deletion-preview-item";
    const heading = document.createElement("div");
    heading.className = "deletion-preview-heading";
    const title = document.createElement("strong");
    title.textContent = recording.title;
    const status = document.createElement("span");
    status.className = `recording-status recording-status-${
      recording.status === "needs_review" ? "needs-review" : "disabled"
    }`;
    status.textContent = recording.status === "needs_review"
      ? "Waiting for review"
      : "Disabled";
    heading.append(title, status);
    const identifier = document.createElement("span");
    identifier.className = "deletion-preview-id";
    identifier.textContent = `${recording.asset_id} · Revision ${recording.revision}`;
    item.append(heading, identifier);
    preview.append(item);
  }
  confirmArchiveAction({
    title: "Delete unused disabled recordings?",
    message: `The ${count} recordings listed below will be permanently deleted. This includes disabled and waiting-for-review recordings not used by any saved adventure. Enabled recordings, built-in sound effects, and recordings used by saved adventures will be kept.`,
    confirm: "Delete Permanently",
    danger: true,
    preview,
    onConfirm: async () => {
      const query = new URLSearchParams({ expected_count: String(count) });
      const result = await request(
        `api/audio-library/recordings/unused-disabled?${query}`,
        { method: "DELETE" },
      );
      if (
        selectedAssetId
        && result.deleted_recordings.some((item) => item.asset_id === selectedAssetId)
      ) {
        selectedAssetId = "";
        currentAsset = null;
        byId("metadata-form").hidden = true;
        byId("empty-selection").hidden = false;
        byId("empty-selection").textContent = "Choose a recording or add one below.";
        byId("replace-button").disabled = true;
      }
      updateStorageSummary(result.storage_usage || {});
      const notes = [];
      if (result.skipped_count) {
        notes.push(`${result.skipped_count} protected or in-use recording(s) were kept.`);
      }
      if (result.failed_count) {
        notes.push(`${result.failed_count} recording(s) could not be deleted.`);
      }
      if (result.cleanup_warnings?.length) {
        notes.push("Some removed recordings still need local file cleanup.");
      }
      const completion = `Deleted ${result.deleted_count} recording(s).${notes.length ? ` ${notes.join(" ")}` : ""}`;
      if (!await refreshAfterMutation(selectedAssetId, completion)) return;
      showStatus(completion, Boolean(result.failed_count || result.cleanup_warnings?.length));
    },
  });
});

function renderCollectionPlan(plan) {
  const counts = plan.counts || {};
  byId("collection-summary").textContent =
    `${plan.name}: ${counts.existing_valid_assets || 0} installed manifest recordings; ` +
    `${counts.eligible_existing_recordings || 0} other eligible recordings in the library; ` +
    `${counts.installed_procedural_recordings || 0} installed procedural; ` +
    `${counts.external_recordings_obtained || 0} externally sourced; ` +
    `${counts.owner_supplied_recordings || 0} owner-supplied; ` +
    `${counts.procedural_ready || 0} locally preparable procedural assets; ` +
    `${counts.automatically_obtainable_candidates || 0} unverified Commons candidates; ` +
    `${counts.optional_paid_music_clips || 0} optional Lyria clips (up to US$${(counts.estimated_optional_music_cost_usd || 0).toFixed(2)}); ` +
    `${counts.rights_review_required || 0} rights-review items. ` +
    `Planned candidates are not counted as installed recordings. ${plan.music_cost_note || ""}`;
  const list = byId("collection-assets");
  list.replaceChildren();
  for (const asset of plan.assets || []) {
    const item = document.createElement("li");
    if (asset.state === "optional_paid_generation") {
      const label = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.dataset.paidMusicAssetId = asset.id;
      label.append(checkbox, ` Select for paid music: ${asset.display_name}`);
      item.append(label);
    }
    const details = document.createElement("p");
    details.textContent =
      `${asset.display_name} (${asset.id}) — ${asset.state}. ` +
      `${asset.description || ""} Intended use: ${asset.intended_use || ""} ` +
      `${asset.reason || ""}` +
      `${asset.installed_origin ? ` Installed origin: ${asset.installed_origin}.` : ""}` +
      `${asset.installed_source ? ` Source: ${asset.installed_source}.` : ""}` +
      `${asset.installed_source_url ? ` URL: ${asset.installed_source_url}.` : ""}` +
      `${asset.prompt ? ` Preparation prompt: ${asset.prompt}` : ""}`;
    item.append(details);
    list.append(item);
  }
  byId("collection-prepare-button").disabled =
    !(
      counts.procedural_ready
      || counts.awaiting_source_verification
      || counts.optional_paid_music_clips
    );
}

async function refreshCollectionPlan() {
  const collectionId = byId("collection-select").value;
  if (!collectionId) return;
  try {
    const plan = await request(
      `api/preparations/collections/${encodeURIComponent(collectionId)}`,
    );
    renderCollectionPlan(plan);
  } catch (error) {
    showStatus(error.message, true);
  }
}

async function loadCollections() {
  try {
    collections = await request("api/preparations/collections");
    const picker = byId("collection-select");
    fillOptions(picker, collections);
    if (
      collections.length
      && !collections.some((collection) => (
        String(collection.id) === picker.value
      ))
    ) {
      setCustomSelectValue(picker, [String(collections[0].id)]);
    }
    if (picker.value) await refreshCollectionPlan();
  } catch (error) {
    showStatus(error.message, true);
  }
}

function renderSpeechBatchPlan(plan) {
  currentSpeechPlan = plan;
  byId("speech-batch-summary").textContent =
    `${plan.total_phrases} original phrases; ${plan.existing_valid} enabled recordings already valid; ` +
    `${plan.disabled_existing} valid recordings are disabled; ` +
    `${plan.existing_needs_review} existing recordings need review; ${plan.missing} missing. ` +
    `Expected initial provider attempts: ${plan.expected_provider_requests}; ` +
    `approved initial maximum: ${plan.maximum_provider_requests}; one attempt per phrase. ` +
    plan.cost_estimate_note;
  const list = byId("speech-batch-phrases");
  list.replaceChildren();
  for (const phrase of plan.items || []) {
    const item = document.createElement("li");
    item.textContent =
      `${phrase.display_name} [${phrase.state}] — ${phrase.text}`;
    list.append(item);
  }
  byId("speech-batch-form").querySelector("button[type=submit]").disabled =
    plan.missing === 0;
}

async function refreshSpeechBatchPlan() {
  try {
    renderSpeechBatchPlan(await request("api/speech/batch-plan"));
  } catch (error) {
    showStatus(error.message, true);
    byId("speech-batch-summary").textContent = "The speech batch preview is unavailable.";
  }
}

function speechApproval(maximum) {
  if (!byId("speech-additional-confirm").checked) {
    throw new Error("Confirm the additional paid speech request limit first.");
  }
  const input = byId("speech-additional-requests");
  const count = Number(input.value);
  if (!Number.isInteger(count) || count < 1 || count > 1000) {
    throw new Error("Approve at least one and no more than 1,000 additional attempts.");
  }
  if (maximum !== undefined && count > maximum) {
    throw new Error("The requested speech attempt limit exceeds the remaining batch maximum.");
  }
  return count;
}

function musicApproval(maximum) {
  if (!byId("music-additional-confirm").checked) {
    throw new Error("Confirm the additional paid music request limit first.");
  }
  const input = byId("music-additional-requests");
  const count = Number(input.value);
  if (!Number.isInteger(count) || count < 1 || count > 20) {
    throw new Error("Approve between one and 20 additional music requests.");
  }
  if (maximum !== undefined && count > maximum) {
    throw new Error("The requested music limit exceeds the remaining safety budget.");
  }
  return count;
}

async function jobAction(path, body) {
  await request(path, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  await refreshJobs();
}

function appendJobAction(container, label, callback) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", async () => {
    try {
      await callback();
    } catch (error) {
      showStatus(error.message, true);
    }
  });
  container.append(button);
}

function renderJobs(jobs) {
  const list = byId("preparation-jobs");
  list.replaceChildren();
  for (const job of jobs) {
    const item = document.createElement("li");
    const heading = document.createElement("strong");
    heading.textContent =
      `${job.collection_name || "Operator speech"} — ${job.status}`;
    item.append(heading);
    const detail = document.createElement("p");
    detail.className = "muted";
    detail.textContent =
      `${job.message || ""} ` +
      `${job.kind === "operator_speech"
        ? `Expected requests: ${job.expected_provider_requests}; approved maximum: ${job.approved_request_budget}; actual attempted: ${job.actual_attempted_requests}; successful recordings: ${job.successful_recordings}; failed: ${job.failed_recordings}; uncertain: ${job.uncertain_results}; remaining authorization: ${job.remaining_authorization}.`
        : job.kind === "collection"
          ? `Expected initial Lyria requests: ${job.expected_paid_music_requests}; approved maximum: ${job.approved_paid_music_requests}; actual attempted: ${job.actual_attempted_paid_requests}; installed: ${job.installed_recordings}; already available: ${job.already_available_recordings}; failed: ${job.failed_recordings}; skipped: ${job.skipped_recordings}; awaiting separate paid approval: ${job.awaiting_paid_approval_recordings}; uncertain: ${job.uncertain_results}; remaining authorization: ${job.remaining_paid_music_authorization}.`
          : ""}`;
    item.append(detail);
    const itemList = document.createElement("ul");
    for (const jobItem of job.items || []) {
      const child = document.createElement("li");
      const sourceDiagnostics = jobItem.source_diagnostics;
      child.textContent =
        `${jobItem.asset_id}: ${jobItem.status}` +
        `${jobItem.provider_attempt_count ? ` (${jobItem.provider_attempt_count} TTS request attempts)` : ""}` +
        `${jobItem.paid_request_attempt_count ? ` (${jobItem.paid_request_attempt_count} paid music request attempts)` : ""}` +
        `${sourceDiagnostics
          ? ` — Commons: ${sourceDiagnostics.search_queries_attempted || 0} queries; ${sourceDiagnostics.search_results_returned || 0} results; ${sourceDiagnostics.audio_candidates_found || 0} audio candidates; rejected for licensing ${sourceDiagnostics.candidates_rejected_for_licensing || 0}, relevance ${sourceDiagnostics.candidates_rejected_for_relevance || 0}, technical reasons ${sourceDiagnostics.candidates_rejected_for_technical_reasons || 0}; network/API failures ${sourceDiagnostics.network_or_api_failures || 0}.`
          : ""}` +
        `${jobItem.error ? ` — ${jobItem.error}` : ""}`;
      if (
        job.kind === "collection"
        && jobItem.source_kind === "google_lyria"
        && jobItem.status === "awaiting_approval"
      ) {
        const label = document.createElement("label");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.resumeMusicAssetId = jobItem.asset_id;
        label.append(checkbox, " Select for paid music preparation");
        child.append(label);
      }
      if (["failed", "uncertain"].includes(jobItem.status)) {
        appendJobAction(child, "Retry this item", async () => {
          let body = { asset_id: jobItem.asset_id };
          if (job.kind === "operator_speech") {
            const alreadyApproved = jobItem.retry_request_budget > 0;
            const additional = alreadyApproved ? 0 : speechApproval(1);
            body = {
              ...body,
              additional_max_requests: additional,
              confirm_paid_synthesis: additional > 0,
            };
          } else if (jobItem.source_kind === "google_lyria") {
            const alreadyApproved = jobItem.retry_paid_request_budget > 0;
            const additional = alreadyApproved ? 0 : musicApproval(1);
            body = {
              ...body,
              additional_max_music_requests: additional,
              confirm_paid_music: additional > 0,
            };
          }
          await jobAction(
            `api/preparations/jobs/${encodeURIComponent(job.id)}/retry`,
            body,
          );
        });
      }
      itemList.append(child);
    }
    item.append(itemList);
    if (["queued", "running"].includes(job.status)) {
      appendJobAction(item, "Cancel after current item", async () => {
        await jobAction(
          `api/preparations/jobs/${encodeURIComponent(job.id)}/cancel`,
        );
      });
    } else if (
      ["paused", "awaiting_approval", "completed_with_errors"].includes(job.status)
      && (
        (job.items || []).some((jobItem) => jobItem.status === "pending")
        || job.kind === "collection"
          && (job.items || []).some((jobItem) => jobItem.status === "awaiting_approval")
        || job.kind === "operator_speech"
          && (job.items || []).some((jobItem) => jobItem.status === "pending")
      )
    ) {
      appendJobAction(item, "Resume pending items", async () => {
        let body = {};
        if (job.kind === "operator_speech") {
          const pending = job.items.filter((jobItem) => jobItem.status === "pending").length;
          const available = job.remaining_authorization;
          const additional = available >= 1 ? 0 : speechApproval();
          if (additional && additional > pending) {
            throw new Error("The additional speech request cap exceeds the pending phrase count.");
          }
          body = {
            additional_max_requests: additional,
            confirm_paid_synthesis: additional > 0,
          };
        } else if (job.kind === "collection") {
          const selectedAssetIds = Array.from(
            itemList.querySelectorAll("input[data-resume-music-asset-id]:checked"),
            (checkbox) => checkbox.dataset.resumeMusicAssetId,
          );
          const available = job.remaining_paid_music_authorization;
          const needed = Math.max(0, selectedAssetIds.length - available);
          if (needed > 20 - job.approved_paid_music_requests) {
            throw new Error("The selected clips exceed the remaining Lyria request safety budget.");
          }
          const additional = needed ? musicApproval(needed) : 0;
          if (additional !== needed) {
            throw new Error(`Approve at least ${needed} additional Lyria request(s) for the selected clips.`);
          }
          body = {
            selected_asset_ids: selectedAssetIds,
            additional_max_music_requests: additional,
            confirm_paid_music: additional > 0,
          };
        }
        await jobAction(
          `api/preparations/jobs/${encodeURIComponent(job.id)}/resume`,
          body,
        );
      });
    }
    list.append(item);
  }
}

async function refreshJobs(refreshRelated = true) {
  try {
    const jobs = await request("api/preparations/jobs");
    renderJobs(jobs);
    const signature = JSON.stringify(
      jobs.map((job) => [
        job.id,
        job.status,
        (job.items || []).map((item) => [item.asset_id, item.status]),
      ]),
    );
    if (signature !== lastJobStateSignature) {
      lastJobStateSignature = signature;
      if (refreshRelated) {
        await Promise.all([
          refreshAssets(),
          refreshDeletionSummary(),
          refreshCollectionPlan(),
          refreshSpeechBatchPlan(),
        ]);
      }
    }
    const active = jobs.some((job) => ["queued", "running"].includes(job.status));
    if (jobTimer) clearTimeout(jobTimer);
    jobTimer = active
      ? setTimeout(() => {
        jobTimer = null;
        refreshJobs();
      }, 1200)
      : null;
  } catch (error) {
    showStatus(error.message, true);
  }
}

byId("audio-bundle-input").addEventListener("change", (event) => {
  byId("audio-bundle-import-button").disabled =
    !event.currentTarget.files?.length;
});

byId("audio-bundle-import-button").addEventListener("click", async () => {
  const input = byId("audio-bundle-input");
  const file = input.files?.[0];
  if (!file) return;
  const button = byId("audio-bundle-import-button");
  confirmArchiveAction({
    title: "Import audio-library bundle?",
    message: "The validated bundle will be checked locally. Existing destination assets will not be replaced and review states will not be changed.",
    confirm: "Validate and Import",
    onConfirm: async () => {
      button.disabled = true;
      showStatus(
        `Uploading ${formatFileSize(file.size)}. Keep this panel open while the bundle is validated and imported.`,
      );
      try {
        const result = await request("api/library/import", {
          method: "POST",
          headers: { "Content-Type": "application/zip" },
          body: file,
        });
        await Promise.all([
          refreshAssets(),
          refreshDeletionSummary(),
          refreshCollectionPlan(),
        ]);
        input.value = "";
        showStatus(
          `${result.imported_asset_count} new assets imported; ` +
          `${result.already_present_asset_count} already present; ` +
          `${result.imported_revision_count} recording revisions added. ` +
          "Review and eligibility states were preserved; no recordings were approved or replaced.",
        );
      } catch (error) {
        showStatus(error.message, true);
        throw error;
      } finally {
        button.disabled = !input.files?.length;
      }
    },
  });
});

byId("collection-select").addEventListener("change", refreshCollectionPlan);
byId("collection-preview-button").addEventListener("click", refreshCollectionPlan);
byId("collection-prepare-button").addEventListener("click", async () => {
  const collectionId = byId("collection-select").value;
  if (!collectionId) return;
  try {
    const maximum = Number(byId("music-max-requests").value);
    const confirmPaid = byId("music-paid-confirm").checked;
    const available = Number(
      collections.find((collection) => collection.id === collectionId)
        ?.counts?.optional_paid_music_clips || 0,
    );
    const selectedAssetIds = [
      ...byId("collection-assets").querySelectorAll(
        "input[data-paid-music-asset-id]:checked",
      ),
    ].map((input) => input.dataset.paidMusicAssetId);
    if (!Number.isInteger(maximum) || maximum < 0 || maximum > Math.min(20, available)) {
      throw new Error("Choose no more than the missing clips or the 20-request safety maximum.");
    }
    if (maximum > 0 && !confirmPaid) {
      throw new Error("Confirm the optional paid music request maximum first.");
    }
    if (maximum === 0 && confirmPaid) {
      throw new Error("Uncheck paid music approval or choose at least one request.");
    }
    if (selectedAssetIds.length !== maximum) {
      throw new Error(
        "Check exactly as many specific Lyria clips as the paid request maximum.",
      );
    }
    const options = {
      max_approved_music_requests: maximum,
      confirm_paid_music: confirmPaid,
    };
    if (maximum > 0) options.selected_asset_ids = selectedAssetIds;
    await jobAction(
      `api/preparations/collections/${encodeURIComponent(collectionId)}`,
      options,
    );
    showStatus(
      maximum
        ? `The selected ${maximum} Lyria clip(s) started in a paid-only job.`
        : "The collection started without authorising any paid music generation.",
    );
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("speech-batch-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  if (!currentSpeechPlan || currentSpeechPlan.missing === 0) return;
  try {
    const cap = Number(data.get("max_approved_requests"));
    if (!Number.isInteger(cap) || cap < 1 || cap > 1000) {
      throw new Error("Approve between one and 1,000 maximum provider attempts.");
    }
    if (data.get("confirm_paid_synthesis") !== "on") {
      throw new Error("Explicit approval is required before paid speech preparation.");
    }
    const job = await request("api/speech/batches", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        max_approved_requests: cap,
        confirm_paid_synthesis: true,
      }),
    });
    showStatus("The explicitly approved Operator phrase batch has started.");
    await refreshJobs();
    await refreshSpeechBatchPlan();
    return job;
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("speech-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  try {
    const result = await request("api/speech/prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: data.get("text"),
        speech_key: pickerValues(byId("speech-form-key"))[0],
        display_name: data.get("display_name"),
        confirm_paid_synthesis: data.get("confirm_paid_synthesis") === "on",
      }),
    });
    event.currentTarget.reset();
    await Promise.all([refreshAssets(), refreshDeletionSummary()]);
    await openAsset(result.id);
    showStatus("Kore Operator recording prepared, validated, and stored locally.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

for (const id of ["state-filter", "theme-filter", "category-filter", "character-filter"]) {
  byId(id).addEventListener("change", refreshAssets);
}
byId("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(refreshAssets, 180);
});

async function start() {
  try {
    const [options, diagnostics] = await Promise.all([
      request("api/options"),
      request("api/diagnostics"),
    ]);
    themes = options.themes || [];
    characters = options.characters || [];
    const archiveThemes = options.archive_themes || themes;
    const archiveCharacters = options.archive_characters || characters;
    fillOptions(byId("theme-filter"), archiveThemes, true);
    fillOptions(byId("themes"), archiveThemes);
    fillOptions(byId("new-themes"), themes);
    fillOptions(byId("character-filter"), archiveCharacters, true);
    fillOptions(byId("characters"), archiveCharacters);
    fillOptions(byId("new-characters"), characters);
    fillOptions(
      byId("category-filter"),
      (options.categories || []).map((category) => ({
        id: category,
        label: friendlyCategory(category),
      })),
    );
    updateStorageSummary(diagnostics);
    await Promise.all([
      refreshAssets(),
      refreshDeletionSummary(),
      loadCollections(),
      refreshSpeechBatchPlan(),
      refreshJobs(false),
    ]);
  } catch (error) {
    showStatus(error.message, true);
    byId("storage").textContent = "Storage diagnostics are unavailable.";
  }
}

installCustomSelectors();
installCustomAudioPlayer(byId("original-preview"), "the original recording");
installCustomAudioPlayer(byId("telephone-preview"), "the telephone-quality recording");
start();
