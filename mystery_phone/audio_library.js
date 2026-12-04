"use strict";

const byId = (id) => document.getElementById(id);
let selectedAssetId = "";
let themes = [];
let characters = [];
let searchTimer = null;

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
    await refreshAssets();
  } catch (error) {
    showStatus(error.message, true);
    byId("storage").textContent = "Storage diagnostics are unavailable.";
  }
}

start();
