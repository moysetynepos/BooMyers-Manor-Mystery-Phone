"use strict";

const byId = (id) => document.getElementById(id);
let selectedAssetId = "";
let themes = [];
let characters = [];
let searchTimer = null;
let jobTimer = null;
let lastJobStateSignature = "";
let collections = [];
let currentSpeechPlan = null;

function showStatus(message, isError = false) {
  const element = byId("status");
  element.textContent = message;
  element.style.color = isError ? "var(--error-color, #b3261e)" : "";
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    cache: "no-store",
    credentials: "same-origin",
    ...options,
  });
  const type = response.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = body && body.error ? body.error : `Request failed (${response.status}).`;
    throw new Error(message);
  }
  return body;
}

function fillOptions(select, items, includeShared = false) {
  select.replaceChildren();
  if (includeShared) {
    select.add(new Option("Shared / general purpose", ""));
  }
  for (const item of items) {
    select.add(new Option(item.name, item.id));
  }
}

function selectedValues(select) {
  return Array.from(select.selectedOptions, (option) => option.value).filter(Boolean);
}

function selectedCommaValues(value) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function appendTechnical(container, technical) {
  container.replaceChildren();
  const items = [
    ["Duration", `${technical.duration_seconds ?? "Unknown"} seconds`],
    ["Format", technical.file_format || "Unknown"],
    ["Sample rate", `${technical.sample_rate_hz ?? "Unknown"} Hz`],
    ["Channels", technical.channels ?? "Unknown"],
    ["Original file size", `${technical.file_size_bytes ?? "Unknown"} bytes`],
    ["Telephone file size", `${technical.telephone_file_size_bytes ?? "Unknown"} bytes`],
    ["Validation", technical.validation_status || "Unknown"],
    ["Telephone conversion", technical.telephone_conversion_status || "Unknown"],
    ["Audio quality", technical.quality?.status || "Not checked"],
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

function fillSelectValues(select, values) {
  const selected = new Set(values || []);
  for (const option of select.options) {
    option.selected = selected.has(option.value);
  }
}

function setFormValue(form, name, value) {
  const input = form.elements.namedItem(name);
  if (!input) return;
  if (input.type === "checkbox") {
    input.checked = value === true;
  } else {
    input.value = value ?? "";
  }
}

function populateMetadata(asset) {
  const form = byId("metadata-form");
  selectedAssetId = asset.id;
  form.dataset.metadataRevision = String(asset.metadata_revision);
  byId("empty-selection").hidden = true;
  form.hidden = false;
  byId("asset-title").textContent = `${asset.display_name} (${asset.id})`;
  byId("asset-revision").textContent = `Revision ${asset.revision}`;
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
  setFormValue(form, "alternative_group", asset.alternative_group);
  setFormValue(form, "selection_weight", asset.selection_weight);
  setFormValue(form, "overrides", (asset.overrides || []).join(", "));
  setFormValue(form, "source", asset.source);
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
  const prefix = `api/assets/${encodeURIComponent(asset.id)}`;
  byId("original-preview").src = `${prefix}/master?revision=${asset.revision}`;
  byId("telephone-preview").src = `${prefix}/telephone?revision=${asset.revision}`;
}

async function openAsset(assetId) {
  try {
    const asset = await request(`api/assets/${encodeURIComponent(assetId)}`);
    populateMetadata(asset);
    for (const button of byId("asset-list").querySelectorAll("button[data-asset-id]")) {
      button.setAttribute("aria-current", String(button.dataset.assetId === assetId));
    }
  } catch (error) {
    showStatus(error.message, true);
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
  const detail = document.createElement("span");
  detail.className = "muted";
  detail.textContent = ` — ${asset.category}; ${(asset.themes || []).length ? asset.themes.join(", ") : "shared"}; ${asset.enabled ? "enabled" : "disabled"}`;
  button.append(title, document.createElement("br"), detail);
  button.addEventListener("click", () => openAsset(asset.id));
  item.append(button);
  list.append(item);
}

async function refreshAssets() {
  const query = new URLSearchParams();
  const search = byId("search").value.trim();
  const state = byId("state-filter").value;
  if (search) query.set("q", search);
  if (state !== "all") query.set("enabled", state === "enabled" ? "true" : "false");
  if (byId("theme-filter").value) query.set("theme", byId("theme-filter").value);
  if (byId("category-filter").value) query.set("category", byId("category-filter").value);
  if (byId("character-filter").value) query.set("character", byId("character-filter").value);
  try {
    const assets = await request(`api/assets?${query}`);
    const list = byId("asset-list");
    list.replaceChildren();
    for (const asset of assets) appendAssetItem(list, asset);
    if (!assets.length) {
      const empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "No recordings match these filters.";
      list.append(empty);
    }
  } catch (error) {
    showStatus(error.message, true);
  }
}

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
    speech_overlap_behavior: String(data.get("speech_overlap_behavior") || "duck_under_dialogue"),
    puzzle_safety: String(data.get("puzzle_safety") || "not_verified"),
    alternative_group: String(data.get("alternative_group") || ""),
    selection_weight: Number(data.get("selection_weight") || 1),
    overrides: selectedCommaValues(String(data.get("overrides") || "")),
    source: String(data.get("source") || ""),
    attribution: String(data.get("attribution") || ""),
    licence: String(data.get("licence") || ""),
    owner_supplied: data.get("owner_supplied") === "on",
    enabled: data.get("enabled") === "on",
    speech_text: String(data.get("speech_text") || ""),
    speech_key: String(data.get("speech_key") || ""),
    expected_metadata_revision: Number(form.dataset.metadataRevision),
  };
  if (!metadata.speech_text) delete metadata.speech_text;
  return metadata;
}

byId("metadata-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedAssetId) return;
  try {
    const saved = await request(`api/assets/${encodeURIComponent(selectedAssetId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(formMetadata(event.currentTarget)),
    });
    populateMetadata(saved);
    showStatus("Recording descriptions saved.");
    await refreshAssets();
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
  try {
    const asset = await request("api/assets", { method: "POST", body: data });
    form.reset();
    await refreshAssets();
    await openAsset(asset.id);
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
    populateMetadata(asset);
    await refreshAssets();
    showStatus(`Validated replacement saved as revision ${asset.revision}.`);
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId("disable-button").addEventListener("click", async () => {
  if (!selectedAssetId || !window.confirm("Disable this recording without deleting it?")) return;
  try {
    const asset = await request(`api/assets/${encodeURIComponent(selectedAssetId)}/disable`, {
      method: "POST",
      headers: {
        "If-Match": `"${byId("metadata-form").dataset.metadataRevision}"`,
      },
    });
    populateMetadata(asset);
    await refreshAssets();
    showStatus("Recording disabled. Its files and history were retained.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

function renderCollectionPlan(plan) {
  const counts = plan.counts || {};
  byId("collection-summary").textContent =
    `${plan.name}: ${counts.existing_valid_assets || 0} exact manifest recordings already valid; ` +
    `${counts.eligible_existing_recordings || 0} eligible library recordings available; ` +
    `${counts.procedural_ready || 0} original procedural assets ready; ` +
    `${counts.awaiting_source_verification || 0} source candidates need individual verification; ` +
    `${counts.rights_review_required || 0} assets blocked for rights review.`;
  const list = byId("collection-assets");
  list.replaceChildren();
  for (const asset of plan.assets || []) {
    const item = document.createElement("li");
    item.textContent =
      `${asset.display_name} (${asset.id}) — ${asset.state}. ` +
      `${asset.description || ""} Intended use: ${asset.intended_use || ""} ` +
      `${asset.reason || ""}`;
    list.append(item);
  }
  byId("collection-prepare-button").disabled =
    !(counts.procedural_ready || counts.awaiting_source_verification);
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
    fillOptions(byId("collection-select"), collections);
    if (collections.length) await refreshCollectionPlan();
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
    `Expected provider attempts: ${plan.expected_provider_requests}; worst case with the existing ` +
    `${plan.maximum_attempts_per_phrase}-attempt retry policy: ${plan.maximum_provider_requests}. ` +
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
  if (!Number.isInteger(count) || count < 4 || count > 1000) {
    throw new Error("Approve at least four and no more than 1,000 additional attempts.");
  }
  if (maximum && count > maximum) {
    throw new Error("The requested speech attempt limit exceeds the remaining batch maximum.");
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
        ? `Approved attempts: ${job.approved_request_budget}; worst-case reserved: ${job.reserved_request_upper_bound}.`
        : ""}`;
    item.append(detail);
    const itemList = document.createElement("ul");
    for (const jobItem of job.items || []) {
      const child = document.createElement("li");
      child.textContent =
        `${jobItem.asset_id}: ${jobItem.status}` +
        `${jobItem.error ? ` — ${jobItem.error}` : ""}`;
      if (jobItem.status === "failed") {
        appendJobAction(child, "Retry this item", async () => {
          let body = { asset_id: jobItem.asset_id };
          if (job.kind === "operator_speech") {
            body = {
              ...body,
              additional_max_requests: speechApproval(),
              confirm_paid_synthesis: true,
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
      && (job.items || []).some((jobItem) => jobItem.status === "pending")
    ) {
      appendJobAction(item, "Resume pending items", async () => {
        let body = {};
        if (job.kind === "operator_speech") {
          const pending = job.items.filter((jobItem) => jobItem.status === "pending").length;
          const available = job.approved_request_budget - job.reserved_request_upper_bound;
          const additional = available >= 4 ? 0 : speechApproval();
          if (additional && additional < Math.min(4, pending * 4)) {
            throw new Error("Approve at least four additional attempts to resume speech.");
          }
          body = {
            additional_max_requests: additional,
            confirm_paid_synthesis: additional > 0,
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

async function refreshJobs() {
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
      await Promise.all([
        refreshAssets(),
        refreshCollectionPlan(),
        refreshSpeechBatchPlan(),
      ]);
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

byId("collection-select").addEventListener("change", refreshCollectionPlan);
byId("collection-preview-button").addEventListener("click", refreshCollectionPlan);
byId("collection-prepare-button").addEventListener("click", async () => {
  const collectionId = byId("collection-select").value;
  if (!collectionId) return;
  try {
    await jobAction(
      `api/preparations/collections/${encodeURIComponent(collectionId)}`,
    );
    showStatus("The owner-initiated collection job has started.");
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
    if (!Number.isInteger(cap) || cap < 4 || cap > 1000) {
      throw new Error("Approve between four and 1,000 maximum provider attempts.");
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
        speech_key: data.get("speech_key"),
        display_name: data.get("display_name"),
        confirm_paid_synthesis: data.get("confirm_paid_synthesis") === "on",
      }),
    });
    event.currentTarget.reset();
    await refreshAssets();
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
    fillOptions(byId("theme-filter"), themes, true);
    fillOptions(byId("themes"), themes);
    fillOptions(byId("new-themes"), themes);
    fillOptions(byId("character-filter"), characters, true);
    fillOptions(byId("characters"), characters);
    fillOptions(byId("new-characters"), characters);
    for (const category of options.categories || []) {
      byId("category-filter").add(new Option(category, category));
    }
    const themeFilter = byId("theme-filter");
    themeFilter.options[0].value = "";
    const characterFilter = byId("character-filter");
    characterFilter.options[0].value = "";
    byId("storage").textContent =
      `Permanent library: ${diagnostics.permanent_bytes} bytes. ` +
      `Soft allocation: ${diagnostics.soft_limit_bytes} bytes` +
      `${diagnostics.soft_limit_exceeded ? " (above allocation; files were not deleted)" : ""}. ` +
      `Free storage: ${diagnostics.free_bytes} bytes` +
      `${diagnostics.low_space ? " (low-space safeguard active)" : ""}.`;
    await Promise.all([
      refreshAssets(),
      loadCollections(),
      refreshSpeechBatchPlan(),
      refreshJobs(),
    ]);
  } catch (error) {
    showStatus(error.message, true);
    byId("storage").textContent = "Storage diagnostics are unavailable.";
  }
}

start();
