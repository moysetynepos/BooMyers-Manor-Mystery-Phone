"use strict";

(() => {
  const app = document.getElementById("app");
  const dialog = document.getElementById("application-dialog");
  const dialogTitle = document.getElementById("dialog-title");
  const dialogIcon = document.getElementById("dialog-icon");
  const dialogContent = document.getElementById("dialog-content");
  const dialogActions = document.getElementById("dialog-actions");
  const notification = document.getElementById("notification");
  const audio = document.getElementById("transmission-audio");
  const SVG_NS = "http://www.w3.org/2000/svg";
  const stateSyncChannel = "BroadcastChannel" in window
    ? new BroadcastChannel("boomyers-state-sync")
    : null;
  const ICON_SHAPES = {
    home: [["path", { d: "m3 10 9-7 9 7M5 9v11h14V9M9 20v-6h6v6" }]],
    phone: [["path", { d: "M5 4.5 8.2 3a1.5 1.5 0 0 1 2 .7l1.3 2.8a1.5 1.5 0 0 1-.4 1.8l-1.6 1.3a14 14 0 0 0 4.9 4.9l1.3-1.6a1.5 1.5 0 0 1 1.8-.4l2.8 1.3a1.5 1.5 0 0 1 .7 2L19.5 19a2 2 0 0 1-2.2 1.1A17 17 0 0 1 3.9 6.7 2 2 0 0 1 5 4.5Z" }]],
    phoneOff: [
      ["path", { d: "M5 4.5 8.2 3a1.5 1.5 0 0 1 2 .7l1.3 2.8a1.5 1.5 0 0 1-.4 1.8l-1.6 1.3a14 14 0 0 0 4.9 4.9l1.3-1.6a1.5 1.5 0 0 1 1.8-.4l2.8 1.3a1.5 1.5 0 0 1 .7 2L19.5 19a2 2 0 0 1-2.2 1.1A17 17 0 0 1 3.9 6.7 2 2 0 0 1 5 4.5Z" }],
      ["path", { d: "m3 3 18 18" }],
    ],
    library: [
      ["path", { d: "M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 1 4 17.5zM4 5.5v12M8 7h8M8 10h8M8 13h5" }],
    ],
    shuffle: [["path", { d: "m16 3 5 4-5 4M3 7h2.5a5 5 0 0 1 4 2l5 6a5 5 0 0 0 4 2H21M16 13l5 4-5 4M3 17h2.5a5 5 0 0 0 3-1" }]],
    play: [["path", { d: "m8 5 11 7-11 7z" }]],
    playCircle: [
      ["circle", { cx: "12", cy: "12", r: "9" }],
      ["path", { d: "m10 8 6 4-6 4z" }],
    ],
    pause: [
      ["path", { d: "M8 5v14M16 5v14" }],
    ],
    gift: [
      ["path", { d: "M20 12v9H4v-9M2 7h20v5H2zM12 7v14" }],
      ["path", { d: "M12 7H8.5a2.5 2.5 0 1 1 2.5-2.5V7ZM12 7h3.5A2.5 2.5 0 1 0 13 4.5V7Z" }],
    ],
    archive: [
      ["path", { d: "M3 4h18v5H3zM5 9v11h14V9M9 13h6M10 16h4" }],
    ],
    radio: [
      ["rect", { x: "3", y: "5", width: "18", height: "14", rx: "2" }],
      ["path", { d: "M7 9h6M7 12h6M7 15h.01" }],
      ["circle", { cx: "17", cy: "12", r: "2" }],
    ],
    waveform: [["path", { d: "M3 12h2l2-6 4 12 3-9 2 6 2-3h3" }]],
    package: [
      ["path", { d: "m12 3 9 5-9 5-9-5zM3 8v9l9 5 9-5V8M12 13v9M7.5 5.5l9 5" }],
    ],
    settings: [
      ["path", { d: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z" }],
      ["path", { d: "m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.7a8 8 0 0 1-1.5.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.5-.9l-1.7.7L6.3 16l1.4-1.1a8 8 0 0 1 0-1.8L6.3 12l1.4-2.4 1.7.7a8 8 0 0 1 1.5-.9l.3-1.8H14l.3 1.8a8 8 0 0 1 1.5.9l1.7-.7 1.4 2.4-1.4 1.1a8 8 0 0 1-.1 1.9Z" }],
    ],
    microphone: [
      ["rect", { x: "9", y: "2.5", width: "6", height: "12", rx: "3" }],
      ["path", { d: "M5 11v1a7 7 0 0 0 14 0v-1M12 19v3M8 22h8" }],
    ],
    headset: [["path", { d: "M3 13v-1a9 9 0 0 1 18 0v1M3 13v5h5v-6H5a2 2 0 0 0-2 1ZM21 13v5h-5v-6h3a2 2 0 0 1 2 1ZM16 20a4 4 0 0 1-4 2" }]],
    music: [["path", { d: "M9 18V5l12-2v13M9 18a3 3 0 1 1-3-3c1.7 0 3 1.3 3 3ZM21 16a3 3 0 1 1-3-3c1.7 0 3 1.3 3 3ZM9 8l12-2" }]],
    cloud: [["path", { d: "M7 18h10a4 4 0 0 0 .4-8A6 6 0 0 0 6 8.5 4.8 4.8 0 0 0 7 18Z" }]],
    activity: [["path", { d: "M3 12h4l3-8 4 16 3-8h4" }]],
    harddrive: [
      ["rect", { x: "3", y: "4", width: "18", height: "16", rx: "2" }],
      ["path", { d: "M3 14h18M7 17h.01M11 17h.01" }],
    ],
    database: [
      ["ellipse", { cx: "12", cy: "5", rx: "8", ry: "3" }],
      ["path", { d: "M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" }],
      ["path", { d: "m16 18 2 2 4-4" }],
    ],
    bulb: [
      ["path", { d: "M9 18h6M10 22h4M8.2 14.5A7 7 0 1 1 15.8 14.5c-.9.7-1.3 1.4-1.5 2.5h-4.6c-.2-1.1-.6-1.8-1.5-2.5Z" }],
    ],
    replay: [["path", { d: "M4 11a8 8 0 1 1 2.3 6M4 5v6h6" }]],
    delete: [["path", { d: "M9 5H20v14H9l-6-7zM12 9l5 6M17 9l-5 6" }]],
    keypad: [["rect", { x: "4", y: "2.5", width: "16", height: "19", rx: "2" }], ["path", { d: "M8 7h.01M12 7h.01M16 7h.01M8 11h.01M12 11h.01M16 11h.01M8 15h.01M12 15h.01M16 15h.01M9 19h6" }]],
    info: [["circle", { cx: "12", cy: "12", r: "9" }], ["path", { d: "M12 11v5M12 8h.01" }]],
    menu: [["path", { d: "M4 6h16M4 12h16M4 18h16" }]],
    check: [["path", { d: "m5 12 4 4L19 6" }]],
    warning: [["path", { d: "M10.3 4.3 2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0Z" }], ["path", { d: "M12 9v4M12 17h.01" }]],
    close: [["path", { d: "m6 6 12 12M18 6 6 18" }]],
    caretDown: [["path", { d: "m6 9 6 6 6-6" }]],
    chevronLeft: [["path", { d: "m15 18-6-6 6-6" }]],
    chevronRight: [["path", { d: "m9 18 6-6-6-6" }]],
    clock: [["circle", { cx: "12", cy: "12", r: "9" }], ["path", { d: "M12 7v5l3 2" }]],
    sparkle: [["path", { d: "m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3ZM19 16l1 2.5 2.5 1-2.5 1L19 23l-1-2.5-2.5-1 2.5-1L19 16Z" }]],
    heart: [["path", { d: "M20.8 8.8c0 5.2-8.8 11-8.8 11s-8.8-5.8-8.8-11A4.8 4.8 0 0 1 12 6.2a4.8 4.8 0 0 1 8.8 2.6Z" }]],
    upload: [["path", { d: "M12 16V4m-5 5 5-5 5 5M4 16v4h16v-4" }]],
    download: [["path", { d: "M12 4v12m-5-5 5 5 5-5M4 16v4h16v-4" }]],
    document: [["path", { d: "M6 3h8l4 4v14H6zM14 3v5h5M9 12h6M9 16h6" }]],
  };
  const sections = [
    ["dashboard", "Main Dashboard", "home"],
    ["telephone", "The Telephone", "phone"],
    ["library", "Adventure Library", "library"],
    ["sound-archive", "The Sound Archive", "waveform"],
    ["production", "The Production Office", "package"],
    ["christmas", "Christmas Eve", "gift"],
    ["control-room", "The Control Room", "settings"],
  ];
  const filters = {
    status: "unplayed",
    theme: "",
    difficulty: "",
    length: "",
    q: "",
  };
  let state = null;
  let catalog = null;
  let showrunnerBriefCache = null;
  let showrunnerBriefRequest = null;
  let showrunnerBriefCacheGeneration = 0;
  let showrunnerBriefPreloadAttempted = false;
  let notificationTimeout = null;
  let ownerControlsAvailable = false;
  let lastRenderedPage = null;
  let selectedAdventure = null;
  let keypadDraft = "";
  let directDialDraft = "";
  let directDialActionId = "";
  let directDialRecoveryRequired = false;
  let selectedPackages = [];
  let importReportAvailable = false;
  let batchAdventureFile = null;
  let batchProductionFile = null;
  let batchAudioScriptFile = null;
  let batchPlan = null;
  let batchJob = null;
  let batchRecentJobs = [];
  let batchMode = "offline-assets";
  let voiceReuseMode = "mix";
  let batchError = "";
  let batchRestoreError = "";
  let batchBusy = false;
  let batchJobsLoaded = false;
  let batchPollingTimer = null;
  let voicePhraseBatchFile = null;
  let voicePhraseBatchPlan = null;
  let voicePhraseBatchJob = null;
  let voicePhraseBatchRecentJobs = [];
  let voicePhraseBatchError = "";
  let voicePhraseBatchRestoreError = "";
  let voicePhraseBatchBusy = false;
  let voicePhraseBatchJobsLoaded = false;
  let voicePhraseBatchPollingTimer = null;
  let sfxBatchFile = null;
  let sfxBatchPlan = null;
  let sfxBatchJob = null;
  let sfxBatchRecentJobs = [];
  let sfxBatchError = "";
  let sfxBatchRestoreError = "";
  let sfxBatchBusy = false;
  let sfxBatchJobsLoaded = false;
  let sfxBatchPollingTimer = null;
  let phraseReviewSelection = new Set();
  let sfxReviewSelection = new Set();
  let showReviewedPhraseItems = false;
  let showReviewedSfxItems = false;
  let phraseReviewActionBusy = false;
  let sfxReviewActionBusy = false;
  let phraseReviewActionMessage = "";
  let sfxReviewActionMessage = "";
  let busy = false;
  let currentPage = "dashboard";
  let randomChoices = { theme: "", difficulty: "", destination: "home_assistant" };
  let currentAudioUrl = "";
  let libraryRequestId = 0;
  let librarySearchTimer = null;
  let libraryPage = 1;
  let randomCatalog = null;
  let randomCatalogRequestId = 0;
  let playbackMessage = "";
  let playbackErrorMessage = "";
  let playbackSeeked = false;
  let pendingDelivery = null;
  let deliveryAvailability = "unknown";
  let deliveryPollTimer = null;
  let deliveryPollCount = 0;
  let incomingNotificationError = "";
  let specialRingService = "";
  let specialWakeScreen = false;
  let specialCallMode = "test_ring_only";
  let specialDispatchPackages = null;
  let managedSpecialEvents = null;
  let managedSpecialEventsError = "";
  let managedSpecialEventsLoading = false;
  let managedSpecialEventsOpen = false;
  let specialTutorialId = "";
  let specialMainId = "";
  let specialLiveLock = true;
  let specialLiveLockTitle = "BooMyers Manor Exchange";
  let specialLiveLockExpiry = defaultGuestLockExpiry();
  function normalizeIngressBase(path) {
    if (typeof path !== "string" || path.includes("..")) return null;
    const legacy = path.match(
      /^\/hassio\/ingress\/([A-Za-z0-9_.-]{1,120})\/?$/,
    );
    if (legacy && legacy[1] !== ".") return `/hassio/ingress/${legacy[1]}/`;
    const appPanel = path.match(/^\/app\/([A-Za-z0-9_.-]{1,120})\/?$/);
    if (appPanel && appPanel[1] !== ".") return `/app/${appPanel[1]}`;
    const panel = path.match(/^\/([A-Za-z0-9_.-]{1,120})\/?$/);
    if (panel && panel[1] !== ".") return `/${panel[1]}`;
    return null;
  }
  function detectIngressBase() {
    const paths = [];
    try {
      paths.push(window.parent.location.pathname);
    } catch {
      // Fall back to the path visible inside the panel frame.
    }
    paths.push(window.location.pathname);
    for (const path of paths) {
      const base = normalizeIngressBase(path);
      if (base) return base;
    }
    return "";
  }
  let specialIngressBase = detectIngressBase();
  let specialCallImageUrl = "";
  let specialCallImageLoaded = false;
  let specialPanelInfoLoaded = false;
  let christmasPackageChoice = null;
  let christmasTransport = "home_assistant";
  let christmasSoundcheck = null;
  let soundcheckAudioToken = "";
  let ringTarget = (() => {
    try {
      const saved = window.localStorage.getItem("boomyers.ringTarget");
      return ["this_screen", "owner", "partner", "telephone"].includes(saved)
        ? saved
        : "this_screen";
    } catch {
      return "this_screen";
    }
  })();
  let screenOwnerId = (() => {
    try {
      const saved = window.sessionStorage.getItem("boomyers.screenOwnerId");
      if (/^[0-9a-f]{32}$/.test(saved || "")) return saved;
      const generated = createActionId();
      window.sessionStorage.setItem("boomyers.screenOwnerId", generated);
      return generated;
    } catch {
      return createActionId();
    }
  })();
  let ringtoneContext = null;
  let ringtoneTimer = null;
  let ringtoneOscillators = [];
  let ringtoneSources = [];
  let ringtoneMessage = "";
  let ringtoneBuffer = null;
  let ringtoneBufferPromise = null;
  let ringtonePlaybackMode = null;
  let ringtoneStartingGeneration = null;
  let ringtonePlaybackGeneration = 0;
  let storyWakeLock = null;
  let storyWakeLockRequest = null;
  let storyWakeLockGeneration = 0;

  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };

  function svgIcon(name, size = 24, className = "") {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", `ui-icon ${className}`.trim());
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    for (const [tag, attributes] of ICON_SHAPES[name] || []) {
      const shape = document.createElementNS(SVG_NS, tag);
      for (const [key, value] of Object.entries(attributes)) {
        shape.setAttribute(key, value);
      }
      svg.append(shape);
    }
    return svg;
  }

  function button(label, className, action, options = {}) {
    const element = node("button", `button ${className || ""}`.trim());
    element.type = "button";
    element.textContent = label;
    if (options.label) element.setAttribute("aria-label", options.label);
    if (options.disabled) element.disabled = true;
    if (options.id) element.id = options.id;
    if (action) element.addEventListener("click", action);
    return element;
  }

  function downloadLink(label, path, filename) {
    const element = node(
      "a",
      "button button-secondary button-wide",
      label,
    );
    element.href = path;
    element.download = filename;
    if (!filename.toLowerCase().endsWith(".zip")) {
      element.addEventListener("click", (event) => {
        event.preventDefault();
        return downloadFile(path, filename);
      });
    }
    return element;
  }

  function iconText(iconName, text, size = 22) {
    const span = node("span");
    span.append(svgIcon(iconName, size, "button-icon"), document.createTextNode(text));
    return span;
  }

  function prependIcon(control, iconName, size = 22) {
    control.prepend(svgIcon(iconName, size, "button-icon"));
  }

  function sectionHeading(iconName, title, subtitle) {
    const header = node("header", "page-title-card");
    const mark = node("span", "page-title-icon");
    mark.append(svgIcon(iconName, 34));
    const copy = node("div", "page-title-copy");
    copy.append(node("h1", "", title), node("p", "", subtitle));
    header.append(mark, copy);
    return header;
  }

  function tileIcon(iconName, className = "") {
    const wrapper = node("span", `tile-icon-wrap ${className}`.trim());
    wrapper.append(svgIcon(iconName, 34, "tile-icon"));
    return wrapper;
  }

  function backLink(label, action) {
    const link = node("button", "back-link");
    link.type = "button";
    link.append(svgIcon("chevronLeft", 18), document.createTextNode(label));
    link.addEventListener("click", action);
    return link;
  }

  function themeArtwork(theme) {
    const artwork = node("span", "theme-art");
    const fallback = () => {
      artwork.classList.add("theme-art-fallback");
      artwork.replaceChildren(svgIcon("library", 30));
    };
    if (theme.artwork_available && theme.artwork_url) {
      const image = node("img");
      image.alt = "";
      image.loading = "lazy";
      image.src = theme.artwork_url;
      image.onerror = fallback;
      artwork.append(image);
    } else {
      fallback();
    }
    return artwork;
  }

  function themeTile(theme, onOpen) {
    const tile = button("", "theme-tile", onOpen);
    const empty = theme.ready_count === 0;
    if (empty) tile.classList.add("theme-empty");
    tile.setAttribute(
      "aria-label",
      `${theme.name}, ${theme.ready_count} ready adventures, ${theme.unplayed_count} unplayed; browse theme`,
    );
    tile.append(
      themeArtwork(theme),
      node("span", "theme-name", theme.name),
      node(
        "span",
        "theme-count",
        empty
          ? "NO ADVENTURES AVAILABLE"
          : `${theme.ready_count} ready · ${theme.unplayed_count} unplayed`,
      ),
    );
    return tile;
  }

  function card(title, body) {
    const section = node("section", "surface-card");
    if (title) section.append(node("h2", "section-heading", title));
    if (body) section.append(body);
    return section;
  }

  function statusRow(label, value, className = "") {
    const row = node("div", "status-row");
    row.append(node("span", "status-label", label));
    row.append(node("span", `status-value ${className}`.trim(), value));
    return row;
  }

  function apiFailureMessage(path, status, body) {
    const endpoint = path.split("?")[0];
    const code = body && typeof body === "object" ? body.code : "";
    const detail = body && typeof body === "object" && typeof body.error === "string"
      ? body.error
      : "The request could not be completed.";
    let explanation = detail;
    const processingStage = body && typeof body === "object" ? body.stage : null;
    if (
      typeof processingStage === "string"
      && processingStage
      && !explanation.includes(processingStage)
    ) {
      explanation += ` Validation stage: ${processingStage}.`;
    }
    const details = body && typeof body === "object" ? body.details : null;
    if (details && typeof details === "object") {
      if (Number.isSafeInteger(details.stage_number) && details.stage_number > 0) {
        const stageLabel = `Adventure stage: stage ${details.stage_number}.`;
        if (!explanation.includes(stageLabel)) explanation += ` ${stageLabel}`;
      }
      for (const [label, key] of [
        ["Field", "field"],
        ["Event ID", "event_id"],
        ["Expected", "expected"],
        ["Actual", "actual"],
      ]) {
        const value = details[key];
        if (typeof value === "string" && value && !explanation.includes(value)) {
          explanation += ` ${label}: ${value}.`;
        }
      }
      if (Array.isArray(details.issues)) {
        for (const issue of details.issues) {
          if (!issue || typeof issue !== "object") continue;
          const issueText = `${issue.field || "Production input"}: ${issue.reason || "failed pre-flight"}.`;
          if (!explanation.includes(issueText)) explanation += ` ${issueText}`;
        }
      }
    }
    let nextAction = body && typeof body === "object" && body.next_action;
    if (
      status === 429
      || code === "rate_limited"
      || code === "provider_rate_limited"
    ) {
      explanation = "Google AI Studio has reached its current speech-request limit. No automatic retry was made.";
      nextAction = "Wait until 8:00 AM UK time / midnight Pacific Time, then resume the saved plan. Completed clips remain cached and reuse costs £0.00.";
    } else if (code === "provider_execution_disabled") {
      explanation = "Paid audio production is turned off in this add-on.";
      nextAction = "In Home Assistant, open Settings > Add-ons > BooMyers > Configuration. Check Audio production and Batch audio execution, confirm the provider key, save, and restart.";
    } else if (code === "spend_approval_required" || code === "audition_confirmation_required") {
      explanation = "The paid request was not started because explicit spend approval is missing.";
      nextAction = "Review the displayed request limit and select the paid-spend confirmation before starting.";
    } else if (
      code === "offline_asset_missing"
      || code === "essential_music_missing"
      || code === "essential_ambience_missing"
      || code === "sound_archive_asset_missing"
    ) {
      explanation = "A required approved recording is missing or disabled.";
      nextAction = "Open the Sound Archive, refresh the recording, and enable a valid approved asset or choose a replacement before creating a new plan.";
    } else if (
      code === "active_adventure_conflict"
      || code === "adventure_in_progress"
      || code === "pending_action_recovery_failed"
    ) {
      explanation = "The saved adventure is still active, paused, or recovering; it has not been replaced.";
      nextAction = "Use Resume or Replay Scene when available. If recovery is still blocked, download the Support Report before taking another action.";
    } else if (status >= 500) {
      explanation = "BooMyers could not safely finish this request.";
      nextAction = "Download the Support Report and check that the add-on is healthy. Do not repeat a provider request if it may already have been sent.";
    } else if (!nextAction) {
      nextAction = endpoint.startsWith("api/batch-production/")
        ? "Correct the field or rule shown here, then check the story again. Validation must pass before production can start."
        : "Refresh the page, check the selected values, and download the Support Report if the problem continues.";
    }
    return `${explanation} What to do next: ${nextAction}`;
  }

  function inferredNextAction(message) {
    const text = String(message || "").toLowerCase();
    if (/8:00 am|midnight pacific|reset.*limit/.test(text)) {
      return "Wait until 8:00 AM UK time / midnight Pacific Time, then resume the saved plan; cached clips are reused for £0.00.";
    }
    if (/sound archive|recording|asset|audio file/.test(text)) {
      return "Open the Sound Archive, refresh the recording, and enable a valid asset or choose a replacement.";
    }
    if (/paused|active adventure|saved adventure|game state|gameplay/.test(text)) {
      return "Keep the saved adventure unchanged and use Resume or Replay Scene when available; download the Support Report if recovery is blocked.";
    }
    if (/provider|paid|speech|voice|quota|rate limit/.test(text)) {
      return "Check the BooMyers add-on Configuration and its paid-production settings before authorizing another request.";
    }
    if (/json|package|plan|script/.test(text)) {
      return "Correct the field or rule shown here and check the story again. Validation must pass before production can start.";
    }
    return "Check the highlighted values, keep saved work unchanged, and correct the indicated issue before retrying.";
  }

  function formatErrorForDisplay(error, fallback = "The request could not be completed.") {
    const message = typeof error === "string"
      ? error
      : (error && typeof error.message === "string" ? error.message : fallback);
    if (message.includes("What to do next:")) return message;
    const nextAction = error && typeof error.nextAction === "string" && error.nextAction
      ? error.nextAction
      : inferredNextAction(message);
    return `${message} What to do next: ${nextAction}`;
  }

  async function api(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = new Headers(options.headers || {});
    if (method !== "GET") {
      headers.set("X-BooMyers-Request", "same-origin");
    }
    let response;
    try {
      response = await fetch(path, {
        cache: "no-store",
        credentials: "same-origin",
        ...options,
        headers,
      });
    } catch (_error) {
      throw new Error(
        `Request to ${path.split("?")[0]} could not reach the BooMyers API. Check Home Assistant ingress connectivity and retry.`,
      );
    }
    const contentType = response.headers.get("content-type") || "";
    let body;
    try {
      body = contentType.includes("application/json")
        ? await response.json()
        : await response.text();
    } catch (_error) {
      throw new Error(
        `Request to ${path.split("?")[0]} returned an unreadable response. Retry after confirming the add-on is healthy.`,
      );
    }
    if (!response.ok) {
      const error = new Error(
        apiFailureMessage(path, response.status, body),
      );
      error.code = body && typeof body === "object" ? body.code : "";
      error.nextAction = body && typeof body === "object" ? body.next_action : "";
      error.status = response.status;
      error.details = body && typeof body === "object" ? body.details : null;
      error.currentHaUsername = body && typeof body === "object"
        ? body.current_ha_username
        : null;
      throw error;
    }
    if (method !== "GET") announceStateChange();
    return body;
  }

  function announceStateChange() {
    if (stateSyncChannel) {
      stateSyncChannel.postMessage({ type: "state-changed" });
      return;
    }
    try {
      window.localStorage.setItem("boomyers-state-changed", String(Date.now()));
    } catch {
      // Focus refresh remains available where browser storage is restricted.
    }
  }

  function notify(message, type = "info", persistent = false) {
    if (!["warning", "error"].includes(type)) return;
    if (type === "error") message = formatErrorForDisplay(message);
    if (notificationTimeout !== null) {
      window.clearTimeout(notificationTimeout);
      notificationTimeout = null;
    }
    notification.className = `notification ${type}`;
    const notificationIcons = {
      warning: "warning",
      error: "close",
    };
    notification.querySelector(".notification-icon").replaceChildren(
      svgIcon(notificationIcons[type] || "info", 20),
    );
    notification.querySelector(".notification-text").textContent = message;
    notification.hidden = false;
    notification.querySelector(".notification-dismiss").onclick = () => {
      notification.hidden = true;
    };
  }

  function showCopySuccessToast(message) {
    if (notificationTimeout !== null) {
      window.clearTimeout(notificationTimeout);
      notificationTimeout = null;
    }
    notification.className = "notification success";
    notification.querySelector(".notification-icon").replaceChildren(
      svgIcon("check", 20),
    );
    notification.querySelector(".notification-text").textContent = message;
    notification.hidden = false;
    notification.querySelector(".notification-dismiss").onclick = () => {
      notification.hidden = true;
    };
    notificationTimeout = window.setTimeout(() => {
      notification.hidden = true;
      notificationTimeout = null;
    }, 2800);
  }

  function clearProcessingToast() {
    if (!notification.hidden && notification.classList.contains("processing")) {
      notification.hidden = true;
    }
  }

  function showErrorPage(message, retry) {
    const section = node("section", "empty-state");
    section.append(
      node("h2", "", "The manor exchange is unavailable"),
      node("p", "", formatErrorForDisplay(message)),
      button("Retry", "button-primary", retry),
    );
    app.replaceChildren(section);
  }

  function setDialog({ icon = "sparkle", title, content, actions = [], danger = false }) {
    dialogIcon.replaceChildren(svgIcon(icon, 30));
    dialogTitle.textContent = title;
    dialogContent.replaceChildren();
    dialogActions.replaceChildren();
    if (content) dialogContent.append(content);
    dialog.dataset.destructive = danger ? "true" : "false";
    for (const action of actions) {
      const control = button(
        action.label,
        action.className || "button-secondary",
        action.onClick,
        { disabled: action.disabled, id: action.id },
      );
      dialogActions.append(control);
    }
    if (!dialog.open) dialog.showModal();
  }

  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    if (dialog.dataset.destructive === "true") return;
    dialog.close();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog && dialog.dataset.destructive !== "true") {
      dialog.close();
    }
  });

  function confirmAction({
    icon = "info", title, message, confirm = "Confirm",
    destructive = false, onConfirm,
  }) {
    const copy = node("p", "body-copy", message);
    setDialog({
      icon,
      title,
      content: copy,
      danger: destructive,
      actions: [
        {
          label: "Cancel",
          className: "button-quiet",
          onClick: () => dialog.close(),
        },
        {
          label: confirm,
          className: destructive ? "button-danger" : "button-primary",
          onClick: async (event) => {
            event?.currentTarget?.setAttribute("aria-busy", "true");
            if (event?.currentTarget) event.currentTarget.disabled = true;
            try {
              await onConfirm();
              if (dialog.open) dialog.close();
            } catch (error) {
              if (event?.currentTarget) event.currentTarget.disabled = false;
              showDialogError(formatErrorForDisplay(error));
            }
          },
        },
      ],
    });
  }

  function showDialogError(message) {
    let panel = dialogContent.querySelector(".dialog-error");
    if (!panel) {
      panel = node("p", "dialog-error");
      panel.setAttribute("role", "alert");
      dialogContent.append(panel);
    }
    panel.textContent = message;
  }

  async function copyReportText(text, feedback) {
    let copied = false;
    let temporary = null;
    try {
      temporary = document.createElement("textarea");
      temporary.value = text;
      temporary.readOnly = true;
      temporary.setAttribute("readonly", "");
      temporary.setAttribute("aria-hidden", "true");
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      dialog.append(temporary);
      temporary.focus();
      temporary.select();
      temporary.setSelectionRange(0, temporary.value.length);
      try {
        copied = typeof document.execCommand === "function"
          && document.execCommand("copy") === true;
      } catch (_error) {
        copied = false;
      }
      if (!copied && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (_error) {
      copied = false;
    } finally {
      temporary?.remove();
    }
    feedback.textContent = copied
      ? "Report copied to the clipboard."
      : "Your phone app blocked automatic copying. Tap Select All below, then tap Copy.";
    feedback.className = copied
      ? "report-copy-status report-copy-success"
      : "report-copy-status";
  }

  function selectReportText(reportText, feedback) {
    const selection = window.getSelection();
    if (!selection || !reportText) {
      feedback.textContent = "The report text could not be selected. Tap and hold the report to select it manually.";
      return;
    }
    const range = document.createRange();
    range.selectNodeContents(reportText);
    selection.removeAllRanges();
    selection.addRange(range);
    reportText.focus();
    feedback.textContent = "Report selected. Tap Copy in your phone app's selection menu.";
    feedback.className = "report-copy-status";
  }

  function showReportDialog(report, title) {
    const content = node("div", "report-viewer");
    const preformatted = node("pre", "report-viewer-text");
    preformatted.textContent = report;
    preformatted.tabIndex = 0;
    preformatted.setAttribute("aria-label", title);
    const feedback = node("p", "report-copy-status");
    feedback.setAttribute("role", "status");
    feedback.setAttribute("aria-live", "polite");
    content.append(
      preformatted,
      button(
        "Select All",
        "button-secondary report-select-all",
        () => selectReportText(preformatted, feedback),
      ),
      feedback,
    );
    setDialog({
      icon: "document",
      title,
      content,
      actions: [
        {
          label: "Copy Report",
          className: "button-secondary",
          onClick: () => copyReportText(report, feedback),
        },
        {
          label: "Close",
          className: "button-primary",
          onClick: () => dialog.close(),
        },
      ],
    });
    return feedback;
  }

  async function viewPlainTextReport(path, title) {
    try {
      const report = await api(path);
      if (typeof report !== "string") {
        throw new Error("The requested report was not plain text.");
      }
      showReportDialog(report, title);
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The report could not be opened."),
        "error",
        true,
      );
    }
  }

  async function viewJsonReport(path, title) {
    try {
      const report = await api(path);
      if (!report || typeof report !== "object" || Array.isArray(report)) {
        throw new Error("The requested review report was not a JSON object.");
      }
      showReportDialog(JSON.stringify(report, null, 2), title);
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The review report could not be opened."),
        "error",
        true,
      );
    }
  }

  async function viewJsonExport(path, title) {
    try {
      const report = await api(path);
      if (report === null || typeof report !== "object") {
        throw new Error("The requested export was not valid JSON data.");
      }
      showReportDialog(JSON.stringify(report, null, 2), title);
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The export could not be opened."),
        "error",
        true,
      );
    }
  }

  async function viewHistoryLedger() {
    try {
      const result = await api("api/prepared-adventures/history-ledger");
      if (!Array.isArray(result?.entries)) {
        throw new Error("The history ledger response was incomplete.");
      }
      const entries = result.entries;
      const content = node("div", "history-ledger-viewer");
      content.append(node(
        "p",
        "body-copy",
        "This permanent local ledger contains ordinary adventures only. Removing an entry never deletes installed audio.",
      ));
      if (!entries.length) {
        content.append(node("p", "muted-copy", "No ordinary adventure history is recorded."));
      }
      for (const entry of entries) {
        const row = node("article", "history-ledger-entry");
        const storyDna = entry.story_dna || {};
        const voiceSummary = (entry.voices || [])
          .filter((voice) => voice && typeof voice.voice_id === "string")
          .map((voice) => {
            const effects = Array.isArray(voice.voice_effects)
              ? voice.voice_effects.filter((effect) => typeof effect === "string")
              : [];
            return effects.length
              ? `${voice.voice_id} (${effects.join(", ")})`
              : voice.voice_id;
          })
          .join(", ") || "No non-Operator voices recorded";
        const familySummary = (entry.puzzle_families || [])
          .map((family) => `Family ${family}`)
          .join(", ") || "None recorded";
        const summaryLines = [
          `Voices: ${voiceSummary}`,
          `Puzzle families: ${familySummary}`,
          `Listening stages: ${(entry.listening_stages || []).join(", ") || "none"}`,
          `Keypad-word stages: ${(entry.keypad_word_stages || []).join(", ") || "none"}`,
        ];
        if (typeof storyDna.story_format === "string" && storyDna.story_format) {
          summaryLines.push(`Format: ${storyDna.story_format}`);
        }
        if (typeof storyDna.tone === "string" && storyDna.tone) {
          summaryLines.push(`Tone: ${storyDna.tone}`);
        }
        row.append(
          node(
            "h3",
            "history-ledger-title",
            `${entry.title || "Untitled adventure"} · revision ${entry.revision}`,
          ),
          node(
            "p",
            "muted-copy",
            `${entry.theme_id || "Unknown theme"} · difficulty ${entry.difficulty} · ${
              entry.removed_from_library ? "removed from library" : "in library"
            } · ${entry.played_at ? "played" : "unplayed"}`,
          ),
        );
        for (const line of summaryLines) {
          row.append(node("p", "body-copy", line));
        }
        row.append(
          button(
            "Remove from history",
            "button-danger button-wide",
            () => confirmAction({
              icon: "archive",
              title: "Remove from history",
              message: "This removes only the ledger entry. Any installed story audio stays untouched; an installed revision will not be added by automatic backfill.",
              confirm: "Remove History Entry",
              destructive: true,
              onConfirm: async () => {
                try {
                  await api("api/prepared-adventures/history/remove", {
                    method: "POST",
                    body: JSON.stringify({
                      adventure_id: entry.adventure_id,
                      revision: entry.revision,
                      confirm: true,
                    }),
                  });
                  invalidateShowrunnerBriefCache();
                  notify("The history entry was removed. Installed audio was not changed.", "success", true);
                  window.setTimeout(() => { void viewHistoryLedger(); }, 0);
                } catch (error) {
                  notify(
                    formatErrorForDisplay(error, "The history entry could not be removed."),
                    "error",
                    true,
                  );
                  throw error;
                }
              },
            }),
          ),
        );
        content.append(row);
      }
      const serialized = JSON.stringify({ entries }, null, 2);
      const report = node("pre", "report-viewer-text");
      report.textContent = serialized;
      report.tabIndex = 0;
      report.setAttribute("aria-label", "Spoiler-safe adventure history");
      const feedback = node("p", "report-copy-status");
      feedback.setAttribute("role", "status");
      feedback.setAttribute("aria-live", "polite");
      const fullData = node("details", "history-ledger-json");
      fullData.append(
        node("summary", "", "Full History Data (JSON)"),
        report,
        button(
          "Select All",
          "button-secondary report-select-all",
          () => selectReportText(report, feedback),
        ),
      );
      content.append(fullData, feedback);
      setDialog({
        icon: "document",
        title: "View / Copy History",
        content,
        actions: [
          {
            label: "Copy History",
            className: "button-secondary",
            onClick: () => copyReportText(serialized, feedback),
          },
          {
            label: "Close",
            className: "button-primary",
            onClick: () => dialog.close(),
          },
        ],
      });
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The history ledger could not be opened."),
        "error",
        true,
      );
    }
  }

  async function loadShowrunnerBrief() {
    if (showrunnerBriefCache !== null) return showrunnerBriefCache;
    if (showrunnerBriefRequest) return showrunnerBriefRequest;
    const generation = showrunnerBriefCacheGeneration;
    const request = (async () => {
      const result = await api("api/prepared-adventures/showrunner-brief");
      if (typeof result?.brief !== "string") {
        throw new Error("The Showrunner Brief response was incomplete.");
      }
      if (generation === showrunnerBriefCacheGeneration) {
        showrunnerBriefCache = result.brief;
      }
      return result.brief;
    })();
    showrunnerBriefRequest = request;
    try {
      return await request;
    } finally {
      if (showrunnerBriefRequest === request) {
        showrunnerBriefRequest = null;
      }
    }
  }

  function preloadShowrunnerBrief() {
    if (
      showrunnerBriefCache !== null
      || showrunnerBriefRequest
      || showrunnerBriefPreloadAttempted
    ) return;
    showrunnerBriefPreloadAttempted = true;
    void loadShowrunnerBrief().catch((error) => {
      console.warn(
        "Showrunner Brief prefetch failed; an on-demand retry remains available.",
        error?.name || "Error",
      );
    });
  }

  function invalidateShowrunnerBriefCache() {
    showrunnerBriefCacheGeneration += 1;
    showrunnerBriefCache = null;
    showrunnerBriefRequest = null;
    showrunnerBriefPreloadAttempted = false;
    if (currentPage === "production") preloadShowrunnerBrief();
  }

  function copyTextSynchronously(text) {
    let temporary = null;
    try {
      temporary = document.createElement("textarea");
      temporary.value = text;
      temporary.readOnly = true;
      temporary.setAttribute("readonly", "");
      temporary.setAttribute("aria-hidden", "true");
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      temporary.style.top = "0";
      temporary.style.left = "0";
      app.append(temporary);
      temporary.focus();
      temporary.select();
      temporary.setSelectionRange(0, temporary.value.length);
      return typeof document.execCommand === "function"
        && document.execCommand("copy") === true;
    } catch (_error) {
      return false;
    } finally {
      temporary?.remove();
    }
  }

  async function showShowrunnerBrief(copyImmediately) {
    try {
      const brief = await loadShowrunnerBrief();
      const feedback = showReportDialog(brief, "Showrunner Brief");
      if (copyImmediately) {
        await copyReportText(brief, feedback);
      }
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The Showrunner Brief could not be opened."),
        "error",
        true,
      );
    }
  }

  function reportActionRow(downloadControl, path, title, options = {}) {
    const actions = node("div", "report-actions");
    actions.append(
      downloadControl,
      button(
        options.viewLabel || "View Report",
        "button-secondary button-wide",
        () => (options.viewReport || viewPlainTextReport)(path, title),
      ),
    );
    return actions;
  }

  function batchRemainingWorkText(job) {
    if (
      !Number.isInteger(job?.remaining_items)
      || !Number.isInteger(job?.remaining_speech_items)
      || !Number.isInteger(job?.remaining_music_items)
    ) return "";
    return `${job.remaining_items} remaining (${job.remaining_speech_items} speech · ${job.remaining_music_items} music)`;
  }

  function batchResumeRequestBudget(job) {
    const rawUsed = Number(job?.requests_counted ?? job?.requests_started ?? 0);
    const rawRemaining = Number(
      job?.remaining_speech_items ?? 0,
    ) + Number(job?.remaining_music_items ?? 0);
    const used = Number.isSafeInteger(rawUsed) && rawUsed >= 0 ? rawUsed : 0;
    const remaining = Number.isSafeInteger(rawRemaining) && rawRemaining >= 0
      ? rawRemaining
      : 0;
    return { used, remaining, minimum: used + remaining };
  }

  function batchCompletedWorkText(job) {
    const completed = Number.isInteger(job?.completed_items)
      ? job.completed_items
      : 0;
    const cached = Number.isInteger(job?.cached_items) ? job.cached_items : 0;
    return `${completed} completed · ${cached} cached`;
  }

  function chooseOne(title, choices, selectedValue, onChoose, icon = "caretDown") {
    const content = node("div");
    const list = node("div", "dialog-options");
    for (const choice of choices) {
      const option = button(
        "",
        "dialog-option",
        () => {
          dialog.close();
          onChoose(choice.value);
        },
      );
      option.setAttribute("aria-pressed", String(choice.value === selectedValue));
      const copy = node("span");
      copy.append(node("span", "", choice.label));
      if (choice.meta) copy.append(node("span", "dialog-option-meta", choice.meta));
      option.append(copy);
      if (choice.value === selectedValue) option.append(svgIcon("check", 18));
      list.append(option);
    }
    content.append(list);
    setDialog({
      icon,
      title,
      content,
      actions: [
        { label: "Cancel", className: "button-quiet", onClick: () => dialog.close() },
      ],
    });
    list.querySelector("button")?.focus();
  }

  function themedSelector(label, value, open) {
    const wrapper = node("div");
    wrapper.append(node("span", "field-label", label));
    const control = button(
      "",
      "filter-trigger",
      open,
    );
    control.setAttribute("aria-haspopup", "dialog");
    control.append(
      node("span", "filter-current", value || "Any"),
      svgIcon("caretDown", 18, "filter-caret"),
    );
    wrapper.append(control);
    return wrapper;
  }

  function goto(page, options = {}) {
    if (
      currentPage === "incoming"
      && page !== "incoming"
      && pendingDelivery?.status === "visual_pending"
    ) {
      void declineIncomingDelivery();
      return;
    }
    if (currentPage === "player" && page !== "player" && page !== "keypad") {
      pauseForNavigation();
    }
    if (page !== "player" && page !== "keypad") releaseStoryWakeLock();
    currentPage = page;
    if (page !== "adventure") selectedAdventure = options.adventure || selectedAdventure;
    const hash = page === "adventure" && selectedAdventure
      ? `#adventure:${selectedAdventure.adventure_id}`
      : page === "theme" && options.themeId
        ? `#theme:${options.themeId}`
      : `#${page}`;
    if (window.location.hash !== hash) window.history.pushState({ page }, "", hash);
    render();
  }

  function currentPageFromHash() {
    const value = window.location.hash.slice(1);
    if (value.startsWith("adventure:")) {
      return { page: "adventure", id: value.slice("adventure:".length) };
    }
    if (value.startsWith("theme:")) {
      return { page: "theme", id: value.slice("theme:".length) };
    }
    return { page: sections.some(([id]) => id === value) || [
      "archives", "player", "keypad", "dial-keypad", "incoming", "delivery",
    ].includes(value) ? value : "dashboard" };
  }

  function openNavigation() {
    const content = node("div", "dialog-options");
    for (const [id, label, iconName] of sections) {
      const option = button(
        "",
        "dialog-option",
        () => {
          dialog.close();
          goto(id);
        },
      );
      option.setAttribute("aria-current", String(currentPage === id));
      option.append(iconText(iconName, label, 22));
      if (currentPage === id) option.append(node("span", "", "Current"));
      content.append(option);
    }
    setDialog({
      icon: "menu",
      title: "BooMyers Sections",
      content,
      actions: [
        { label: "Close", className: "button-quiet", onClick: () => dialog.close() },
      ],
    });
    content.querySelector("button")?.focus();
  }

  document.getElementById("open-navigation").addEventListener("click", openNavigation);

  async function loadState() {
    state = await api("api/boomyers/state");
    if (!specialRingService && state.owner_mobile_notification_service) {
      specialRingService = state.owner_mobile_notification_service;
    }
    ownerControlsAvailable = state?.owner_controls_available === true;
    state.christmas_readiness_transport = "home_assistant";
    pendingDelivery = state.current_delivery || null;
    if (!specialCallImageLoaded) {
      specialCallImageUrl = state.owner_mobile_notification_image_url || "";
      specialCallImageLoaded = true;
    }
    return state;
  }

  async function loadSpecialPanelInfo() {
    if (specialPanelInfoLoaded) return;
    specialPanelInfoLoaded = true;
    try {
      const result = await api("api/boomyers/mobile-panel-info");
      if (result.available && result.ingress_base) {
        specialIngressBase = result.ingress_base;
        const input = document.getElementById("special-ingress-base");
        if (input) input.value = specialIngressBase;
      }
    } catch {
      // The address bar path remains the safe fallback in local development.
    }
  }

  function destinationStatus(destination) {
    if (
      state?.delivery_simulation === true
      && ["linphone", "physical_telephone"].includes(destination?.destination)
    ) {
      if (destination.availability === "unavailable") {
        return "Preview only · simulated unavailable";
      }
      if (destination.availability === "available") {
        return "Preview only · simulated available";
      }
      return "Preview only · availability unknown";
    }
    if (!destination?.enabled) {
      return destination?.reason || "Not configured";
    }
    if (destination.availability === "unknown") {
      return "Configured · availability unknown";
    }
    return destination.availability === "available"
      ? "Available on this local interface"
      : destination.availability;
  }

  function destinationCards(action, extra = {}, selected = "home_assistant", compact = false) {
    const destinations = state?.delivery_destinations || {};
    const choices = [
      destinations.home_assistant,
      destinations.linphone,
      destinations.physical_telephone,
    ].filter(Boolean);
    const grid = node("div", `destination-grid${compact ? " destination-grid-compact" : ""}`);
    for (const destination of choices) {
      const selectedRingTarget = state?.silent_test_mode ? "this_screen" : ringTarget;
      const matchesRingTarget = selectedRingTarget === "telephone"
        ? destination.destination !== "home_assistant"
        : destination.destination === "home_assistant";
      const usable = destination.enabled === true && matchesRingTarget;
      const control = button(
        "",
        `destination-card${selected === destination.destination ? " destination-selected" : ""}`,
        () => {
          if (compact) {
            randomChoices.destination = destination.destination;
            drawRandomDialog();
          } else {
            void requestDelivery(destination.destination, action, extra);
          }
        },
        { disabled: !usable },
      );
      control.setAttribute("aria-pressed", selected === destination.destination ? "true" : "false");
      const heading = node("span", "destination-card-heading");
      heading.append(
        svgIcon(destination.icon || "phone", 25),
        node("strong", "", destination.title),
      );
      control.append(
        heading,
        node("span", "destination-card-copy", destination.subtitle),
        node(
          "span",
          `destination-state ${destination.availability === "unknown" ? "state-warning" : destination.enabled ? "state-positive" : "state-muted"}`,
          destinationStatus(destination),
        ),
      );
      grid.append(control);
    }
    return grid;
  }

  function prepareRingtone() {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      ringtoneMessage = "Local ringtone is not supported by this browser.";
      return Promise.resolve(null);
    }
    try {
      ringtoneContext ||= new AudioContextClass();
      return Promise.resolve(ringtoneContext.resume()).then(
        () => ringtoneContext,
        () => {
          ringtoneMessage = "Browser audio is blocked. Use the on-screen Answer control.";
          return null;
        },
      );
    } catch {
      ringtoneMessage = "Local ringtone could not start. Use the on-screen Answer control.";
      return Promise.resolve(null);
    }
  }

  function loadRingtoneBuffer() {
    if (ringtoneBuffer) return Promise.resolve(ringtoneBuffer);
    if (ringtoneBufferPromise) return ringtoneBufferPromise;
    if (!ringtoneContext?.decodeAudioData || typeof fetch !== "function") {
      return Promise.reject(new Error("Buffered ringtone playback is unavailable."));
    }
    ringtoneBufferPromise = fetch("api/boomyers/ringtone.wav", {
      credentials: "same-origin",
      cache: "force-cache",
    }).then((response) => {
      if (!response.ok) throw new Error("The local ringtone could not be loaded.");
      return response.arrayBuffer();
    }).then((content) => ringtoneContext.decodeAudioData(content)).then((buffer) => {
      if (!buffer || !Number.isFinite(buffer.duration) || buffer.duration <= 0) {
        throw new Error("The local ringtone recording is invalid.");
      }
      ringtoneBuffer = buffer;
      return buffer;
    }).catch((error) => {
      ringtoneBufferPromise = null;
      throw error;
    });
    return ringtoneBufferPromise;
  }

  function playRingtoneBell(when) {
    const partials = [
      [820, 0.024],
      [1240, 0.016],
      [1690, 0.009],
      [2480, 0.004],
    ];
    const bells = [
      { detune: -6, offset: 0, level: 0.58 },
      { detune: 7, offset: 0.02, level: 0.42 },
    ];
    const hammerInterval = 1 / 25;
    const ringEndsAt = when + 0.4;
    for (const [frequency, level] of partials) {
      for (const bell of bells) {
        const oscillator = ringtoneContext.createOscillator();
        const gain = ringtoneContext.createGain();
        const startAt = when + bell.offset;
        const peak = level * bell.level;
        oscillator.type = "sine";
        oscillator.frequency.value = frequency;
        oscillator.detune.value = bell.detune;
        gain.gain.setValueAtTime(0.0001, startAt);
        gain.gain.exponentialRampToValueAtTime(peak, startAt + 0.002);
        for (let strike = hammerInterval; strike <= 0.28; strike += hammerInterval) {
          const strikeAt = startAt + strike;
          gain.gain.setValueAtTime(peak * 0.18, strikeAt - 0.006);
          gain.gain.exponentialRampToValueAtTime(peak, strikeAt + 0.0015);
          gain.gain.exponentialRampToValueAtTime(peak * 0.3, strikeAt + 0.026);
        }
        gain.gain.setValueAtTime(peak * 0.2, when + 0.34);
        gain.gain.exponentialRampToValueAtTime(0.0001, ringEndsAt);
        oscillator.connect(gain);
        gain.connect(ringtoneContext.destination);
        oscillator.start(startAt);
        oscillator.stop(ringEndsAt + 0.005);
        ringtoneOscillators.push(oscillator);
        oscillator.addEventListener("ended", () => {
          ringtoneOscillators = ringtoneOscillators.filter((item) => item !== oscillator);
          oscillator.disconnect();
          gain.disconnect();
        }, { once: true });
      }
    }
  }

  function playRingtoneCycle() {
    if (!ringtoneContext || ringtoneContext.state !== "running") {
      ringtoneMessage = "Browser audio is blocked. Use the on-screen Answer control.";
      return;
    }
    const now = ringtoneContext.currentTime;
    playRingtoneBell(now);
    playRingtoneBell(now + 0.6);
  }

  function playOfflineRingtone(generation, repeat) {
    if (generation !== ringtonePlaybackGeneration) return;
    const showBlocked = () => {
      if (generation !== ringtonePlaybackGeneration) return;
      ringtoneMessage = "Browser audio is blocked. Use the on-screen Answer control.";
      if (currentPage === "incoming") render();
    };
    prepareRingtone().then((context) => {
      if (generation !== ringtonePlaybackGeneration) return;
      if (!context || context.state !== "running") {
        showBlocked();
        return;
      }
      ringtoneStartingGeneration = null;
      ringtonePlaybackMode = "synthetic";
      ringtoneMessage = "Local offline ringtone is playing on this device.";
      playRingtoneCycle();
      if (repeat) ringtoneTimer = window.setInterval(playRingtoneCycle, 2700);
      if (currentPage === "incoming") render();
    }).catch(showBlocked);
  }

  function playBufferedRingtone(generation, repeat, buffer) {
    if (generation !== ringtonePlaybackGeneration) return;
    if (!ringtoneContext || ringtoneContext.state !== "running") {
      throw new Error("Browser audio is blocked.");
    }
    const source = ringtoneContext.createBufferSource();
    source.buffer = buffer;
    source.connect(ringtoneContext.destination);
    ringtoneSources.push(source);
    source.addEventListener("ended", () => {
      ringtoneSources = ringtoneSources.filter((item) => item !== source);
      source.disconnect();
    }, { once: true });
    source.start();
    if (repeat) {
      ringtoneTimer = window.setTimeout(() => {
        ringtoneTimer = null;
        if (generation !== ringtonePlaybackGeneration) return;
        try {
          playBufferedRingtone(generation, true, buffer);
        } catch {
          ringtoneMessage = "The buffered ringtone stopped. Use the on-screen controls.";
          if (currentPage === "incoming") render();
        }
      }, Math.max(1000, Math.round((buffer.duration - 0.3) * 1000)));
    }
    ringtoneStartingGeneration = null;
    ringtonePlaybackMode = "recorded";
    ringtoneMessage = repeat
      ? "The fully buffered Sound Archive twin-bell recording is playing on this device."
      : "Playing one fully buffered Sound Archive twin-bell recording.";
    if (currentPage === "incoming") render();
  }

  function playRecordedRingtone(generation, repeat) {
    if (generation !== ringtonePlaybackGeneration) return;
    ringtoneStartingGeneration = generation;
    prepareRingtone().then((context) => {
      if (generation !== ringtonePlaybackGeneration) return null;
      if (!context || context.state !== "running") {
        throw new Error("Browser audio is blocked.");
      }
      return loadRingtoneBuffer();
    }).then((buffer) => {
      if (generation !== ringtonePlaybackGeneration || !buffer) return;
      playBufferedRingtone(generation, repeat, buffer);
    }).catch(() => {
      if (generation !== ringtonePlaybackGeneration) return;
      if (ringtonePlaybackMode === "recorded") {
        ringtoneStartingGeneration = null;
        ringtoneMessage = "The buffered ringtone stopped. Use the on-screen controls.";
        if (currentPage === "incoming") render();
        return;
      }
      playOfflineRingtone(generation, repeat);
    });
  }

  function startRingtone() {
    const delivery = pendingDelivery || state?.current_delivery;
    if (state?.silent_test_mode || delivery?.silent_test === true) {
      stopRingtone();
      ringtoneMessage = "Silent Test Mode is active; audible browser ringing is suppressed.";
      return;
    }
    if (
      !delivery
      || delivery.destination !== "home_assistant"
      || delivery.notification_target !== "this_screen"
      || delivery.screen_owner_id !== screenOwnerId
    ) {
      stopRingtone();
      ringtoneMessage = delivery?.notification_target === "owner"
        ? "The owner phone is selected; browser ringing is suppressed to prevent double ringing."
        : delivery?.notification_target === "partner"
          ? "The partner phone is selected; browser ringing is suppressed to prevent double ringing."
          : "This screen does not own the incoming call; use the on-screen controls.";
      return;
    }
    if (
      ringtonePlaybackMode
      || ringtoneStartingGeneration === ringtonePlaybackGeneration
    ) return;
    stopRingtone(false);
    playRecordedRingtone(ringtonePlaybackGeneration, true);
  }

  async function testRingtone() {
    try {
      updateApplicationState(await api("api/boomyers/state"));
    } catch (error) {
      notify(
        `Silent Test Mode could not be verified; no ringtone was played. ${error.message}`,
        "error",
        true,
      );
      return;
    }
    if (state?.silent_test_mode === true) {
      ringtoneMessage = "Silent Test Mode is active; audible ringing is suppressed.";
      notify(ringtoneMessage, "warning", true);
      return;
    }
    if (ringTarget !== "this_screen") {
      ringtoneMessage = "Test Ringtone is available only when Ring on is set to This screen only.";
      notify(ringtoneMessage, "warning", true);
      return;
    }
    stopRingtone(false);
    playRecordedRingtone(ringtonePlaybackGeneration, false);
  }

  function ringTargetLabel(value = ringTarget) {
    return {
      this_screen: "This screen only",
      owner: "Owner phone",
      partner: "Partner phone",
      telephone: "Physical / SIP Telephone",
    }[value] || "This screen only";
  }

  function chooseRingTarget(value) {
    if (
      value === "owner"
      && state?.mobile_notification_targets?.owner !== true
    ) {
      notify("The owner phone is not configured for incoming BooMyers notifications.", "warning", true);
      return;
    }
    if (
      value === "partner"
      && state?.mobile_notification_targets?.partner !== true
    ) {
      notify("The partner phone is not configured for incoming BooMyers notifications.", "warning", true);
      return;
    }
    if (
      value === "telephone"
      && !["linphone", "physical_telephone"].some(
        (destination) => state?.delivery_destinations?.[destination]?.enabled === true,
      )
    ) {
      notify("No dashboard telephone destination is enabled; use This screen only or configure an endpoint.", "warning", true);
      return;
    }
    ringTarget = value;
    try {
      window.localStorage.setItem("boomyers.ringTarget", value);
      notify(`Ring preference saved on this device: ${ringTargetLabel(value)}.`, "success");
    } catch {
      notify("The ring preference applies to this screen but could not be saved on this device.", "warning", true);
    }
    render();
  }

  function stopRingtone(clearMessage = true) {
    ringtonePlaybackGeneration += 1;
    ringtonePlaybackMode = null;
    ringtoneStartingGeneration = null;
    if (ringtoneTimer !== null) {
      window.clearInterval(ringtoneTimer);
      window.clearTimeout(ringtoneTimer);
      ringtoneTimer = null;
    }
    for (const source of ringtoneSources) {
      try {
        source.stop();
      } catch {
        // The source may already have ended.
      }
    }
    ringtoneSources = [];
    for (const oscillator of ringtoneOscillators) {
      try {
        oscillator.stop();
      } catch {
        // The oscillator may already have stopped at the end of its local pulse.
      }
    }
    ringtoneOscillators = [];
    if (clearMessage) ringtoneMessage = "";
  }

  function releaseStoryWakeLock() {
    storyWakeLockGeneration += 1;
    storyWakeLockRequest = null;
    const lock = storyWakeLock;
    storyWakeLock = null;
    if (lock) {
      try {
        Promise.resolve(lock.release()).catch(() => {});
      } catch {
        return;
      }
    }
  }

  function requestStoryWakeLock() {
    if (
      typeof navigator === "undefined"
      || !navigator.wakeLock?.request
      || audio.paused
      || audio.ended
    ) return Promise.resolve();
    if (storyWakeLock && storyWakeLock.released !== true) {
      return Promise.resolve(storyWakeLock);
    }
    if (storyWakeLockRequest) return storyWakeLockRequest;
    const generation = storyWakeLockGeneration;
    let request;
    try {
      request = navigator.wakeLock.request("screen").then((lock) => {
        if (
          generation !== storyWakeLockGeneration
          || audio.paused
          || audio.ended
        ) {
          return Promise.resolve(lock.release()).catch(() => {});
        }
        storyWakeLock = lock;
        lock.addEventListener("release", () => {
          if (storyWakeLock === lock) storyWakeLock = null;
        }, { once: true });
        return lock;
      }).catch(() => {}).finally(() => {
        if (storyWakeLockRequest === request) storyWakeLockRequest = null;
      });
      storyWakeLockRequest = request;
    } catch {
      storyWakeLockRequest = null;
      return Promise.resolve();
    }
    return storyWakeLockRequest;
  }

  function updateStoryMediaSession() {
    if (typeof navigator === "undefined" || !navigator.mediaSession) return;
    try {
      if (typeof MediaMetadata === "function") {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: "BooMyers Mystery Phone",
          artist: "Active Telephone Call",
        });
      }
      navigator.mediaSession.setActionHandler("play", () => {
        void audio.play().catch(() => {});
      });
      navigator.mediaSession.setActionHandler("pause", () => audio.pause());
    } catch {
      return;
    }
  }

  function stopDeliveryPolling() {
    if (deliveryPollTimer !== null) {
      window.clearTimeout(deliveryPollTimer);
      deliveryPollTimer = null;
    }
  }

  function isDeliveryTerminal(status) {
    return [
      "audio_preparation_failed",
      "playback_completed",
      "playback_failed",
      "playback_interrupted",
      "busy",
      "unanswered",
      "declined",
      "unavailable",
      "origination_failed",
      "ready_webhook_failed",
      "cancelled",
      "expired",
      "ring_test_completed",
    ].includes(status);
  }

  function isRingOnlyTest(delivery) {
    return delivery?.purpose === "special_ring_test"
      && (delivery.special_call_mode || "test_ring_only") === "test_ring_only";
  }

  function isSpecialAdventureCall(delivery) {
    return ["tutorial_only", "live_special"].includes(
      delivery?.special_call_mode,
    );
  }

  function scheduleDeliveryPoll() {
    stopDeliveryPolling();
    if (!pendingDelivery || isDeliveryTerminal(pendingDelivery.status) || deliveryPollCount >= 120) {
      return;
    }
    deliveryPollTimer = window.setTimeout(async () => {
      deliveryPollTimer = null;
      deliveryPollCount += 1;
      try {
        const result = await api("api/boomyers/deliveries/status", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            delivery_id: pendingDelivery.delivery_id,
            attempt_id: pendingDelivery.attempt_id,
          }),
        });
        const previousStatus = pendingDelivery?.status;
        pendingDelivery = result.delivery;
        deliveryAvailability = result.availability || "unknown";
        if (result.state) updateApplicationState(result.state);
        if (
          result.soundcheck
          && pendingDelivery?.status === "playback_completed"
          && previousStatus !== "playback_completed"
        ) {
          christmasSoundcheck = {
            ...christmasSoundcheck,
            status: "completed",
            message: "Generic operator audio completed; readiness is recorded for the selected revision.",
          };
          applyLocalSoundcheckReadiness();
          notify(christmasSoundcheck.message, "success", true);
        }
        render();
      } catch (error) {
        notify(`Delivery status could not be refreshed: ${error.message}`, "error", true);
      }
      scheduleDeliveryPoll();
    }, 2500);
  }

  async function requestDelivery(destination, action, extra = {}) {
    if (busy) return null;
    stopDeliveryPolling();
    busy = true;
    if (destination === "home_assistant") prepareRingtone();
    notify("Preparing the selected local delivery…", "processing", true);
    try {
      if (!state) await loadState();
      if (
        currentPage === "incoming"
        && pendingDelivery?.status === "visual_pending"
        && ringtoneTimer === null
      ) {
        startRingtone();
      }
      const result = await api("api/boomyers/deliveries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          action_id: createActionId(),
          state_version: state.state_version,
          destination,
          notification_target: (
            destination === "home_assistant"
              ? ringTarget === "owner" || ringTarget === "partner"
                ? ringTarget
                : "this_screen"
              : "this_screen"
          ),
          screen_owner_id: screenOwnerId,
          ...extra,
        }),
      });
      updateApplicationState(result.state);
      pendingDelivery = result.delivery;
      deliveryAvailability = result.availability || "unknown";
      deliveryPollCount = 0;
      if (destination === "home_assistant" && result.status === "incoming") {
        currentPage = "incoming";
        window.history.pushState({ page: "incoming" }, "", "#incoming");
        startRingtone();
      } else {
        currentPage = "delivery";
        window.history.pushState({ page: "delivery" }, "", "#delivery");
      }
      if (dialog.open) dialog.close();
      clearProcessingToast();
      render();
      scheduleDeliveryPoll();
      return result;
    } catch (error) {
      stopRingtone();
      const reason = formatErrorForDisplay(error);
      if (dialog.open) showDialogError(reason);
      else notify(reason, "error", true);
      if (error.code === "replay_confirmation_required" && extra.adventure_id) {
        confirmAction({
          icon: "replay",
          title: "Replay this adventure?",
          message: "A deliberate replay starts the same selected revision as a new game. No destination is called until you confirm.",
          confirm: "Continue to Destination",
          onConfirm: () => requestDelivery(
            destination,
            action,
            { ...extra, allow_replay: true },
          ),
        });
      }
      return null;
    } finally {
      busy = false;
      render();
    }
  }

  function openDestinationDialog(action, extra = {}, title = "Choose how to play") {
    const content = node("div");
    content.append(
      node("p", "body-copy", "Choose one delivery method. Telephone reachability is not observed; an unavailable destination is never redirected automatically."),
      destinationCards(action, extra),
    );
    setDialog({
      icon: "phone",
      title,
      content,
      actions: [
        { label: "Cancel", className: "button-quiet", onClick: () => dialog.close() },
      ],
    });
  }

  function setAudioSource(url) {
    if (state?.silent_test_mode) {
      if (!audio.paused) audio.pause();
      if (audio.src) audio.removeAttribute("src");
      currentAudioUrl = "";
      audio.load();
      playbackMessage = "Silent Test Mode is active; prepared audio is suppressed.";
      return;
    }
    if (!url) {
      if (!audio.paused) audio.pause();
      if (audio.src) audio.removeAttribute("src");
      currentAudioUrl = "";
      audio.load();
      return;
    }
    if (url !== currentAudioUrl) {
      if (!audio.paused) audio.pause();
      currentAudioUrl = url;
      playbackMessage = "";
      playbackErrorMessage = "";
      playbackSeeked = false;
      audio.src = url;
      audio.load();
    }
  }

  function audioToken() {
    return currentAudioUrl.split("/").pop() || "";
  }

  async function recordPlaybackEvent(eventName) {
    const token = audioToken();
    if (!token) return;
    try {
      const result = await api("api/boomyers/playback-event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, event: eventName }),
      });
      if (result.chained_handoff && result.audio_url) {
        await loadState();
        pendingDelivery = state.current_delivery || null;
        currentPage = "player";
        window.history.replaceState({ page: "player" }, "", "#player");
        setAudioSource(result.audio_url);
        playbackMessage = "The next prepared call is ready on this screen.";
        render();
        return;
      }
      if (token === soundcheckAudioToken && eventName === "completed") {
        christmasSoundcheck = {
          ...christmasSoundcheck,
          status: "completed",
          message: "Generic operator audio completed; readiness is recorded for the selected revision.",
        };
        applyLocalSoundcheckReadiness();
        render();
      } else if (
        token === soundcheckAudioToken
        && ["interrupted", "failed"].includes(eventName)
      ) {
        christmasSoundcheck = {
          ...christmasSoundcheck,
          status: "incomplete",
          message: "Generic soundcheck playback did not complete; readiness was not changed. Start a new soundcheck explicitly.",
        };
        render();
      }
    } catch (error) {
      if (token === soundcheckAudioToken) {
        christmasSoundcheck = {
          ...christmasSoundcheck,
          status: "failed",
          message: `Soundcheck status could not be saved: ${error.message}`,
        };
        notify(`${christmasSoundcheck.message} Readiness remains unchanged.`, "error", true);
        render();
      }
    }
  }

  audio.addEventListener("play", () => {
    void requestStoryWakeLock();
    updateStoryMediaSession();
    try {
      if (navigator.mediaSession) navigator.mediaSession.playbackState = "playing";
    } catch {}
    if (state?.silent_test_mode) {
      audio.pause();
      return;
    }
    playbackMessage = "Starting playback";
    playbackErrorMessage = "";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = playbackMessage;
    const control = document.getElementById("playback-toggle");
    if (control) {
      control.replaceChildren(svgIcon("pause", 30));
      control.setAttribute("aria-label", "Pause local recording");
    }
  });
  audio.addEventListener("playing", () => {
    void requestStoryWakeLock();
    playbackMessage = "Playing";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = playbackMessage;
    recordPlaybackEvent("started");
  });
  audio.addEventListener("waiting", () => {
    playbackMessage = "Buffering recording";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = playbackMessage;
  });
  audio.addEventListener("pause", () => {
    releaseStoryWakeLock();
    try {
      if (navigator.mediaSession) navigator.mediaSession.playbackState = "paused";
    } catch {}
    const control = document.getElementById("playback-toggle");
    if (control && !audio.ended) {
      control.replaceChildren(svgIcon("play", 30));
      control.setAttribute("aria-label", "Play local recording");
    }
    if (audio.dataset.interrupted === "true" && !audio.ended) {
      recordPlaybackEvent("interrupted");
      audio.dataset.interrupted = "false";
      playbackMessage = "Playback interrupted — tap to continue";
      const status = document.getElementById("transmission-status");
      if (status) status.textContent = playbackMessage;
    } else if (audio.dataset.userPause === "true" && !audio.ended) {
      playbackMessage = "Recording paused";
      const status = document.getElementById("transmission-status");
      if (status) status.textContent = playbackMessage;
      audio.dataset.userPause = "false";
    }
  });
  audio.addEventListener("ended", () => {
    releaseStoryWakeLock();
    try {
      if (navigator.mediaSession) navigator.mediaSession.playbackState = "none";
    } catch {}
    playbackMessage = playbackSeeked
      ? "Recording ended after seeking"
      : "Recording complete";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = playbackMessage;
    const control = document.getElementById("playback-toggle");
    if (control) {
      control.replaceChildren(svgIcon("play", 30));
      control.setAttribute("aria-label", "Play local recording");
    }
    recordPlaybackEvent(playbackSeeked ? "interrupted" : "completed");
  });
  audio.addEventListener("error", () => {
    releaseStoryWakeLock();
    try {
      if (navigator.mediaSession) navigator.mediaSession.playbackState = "none";
    } catch {}
    playbackMessage = "Playback unavailable";
    playbackErrorMessage = "The local recording could not be played. Your adventure is safe; use Replay Scene or export a support report.";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = "Playback unavailable";
    const control = document.getElementById("playback-toggle");
    if (control) {
      control.replaceChildren(svgIcon("play", 30));
      control.setAttribute("aria-label", "Play local recording");
    }
    const message = document.getElementById("playback-error");
    if (message) message.textContent = "The local recording could not be played. Your adventure is safe; use Replay Scene or export a support report.";
    recordPlaybackEvent("failed");
  });
  audio.addEventListener("timeupdate", updatePlaybackPosition);
  audio.addEventListener("loadedmetadata", updatePlaybackPosition);

  document.addEventListener("visibilitychange", () => {
    if (document.hidden && !audio.paused && !audio.ended) {
      audio.dataset.interrupted = "true";
    } else if (!document.hidden && !audio.paused && !audio.ended) {
      void requestStoryWakeLock();
    }
  });
  window.addEventListener("pagehide", releaseStoryWakeLock);

  function updatePlaybackPosition() {
    const slider = document.getElementById("playback-position");
    const elapsed = document.getElementById("playback-elapsed");
    const total = document.getElementById("playback-total");
    if (!slider || !Number.isFinite(audio.duration) || audio.duration <= 0) return;
    const progress = Math.round((audio.currentTime / audio.duration) * 1000);
    slider.value = String(progress);
    slider.style.setProperty("--progress", `${(progress / 10).toFixed(1)}%`);
    slider.disabled = false;
    slider.closest(".playback-position").hidden = false;
    if (elapsed) elapsed.textContent = formatTime(audio.currentTime);
    if (total) total.textContent = formatTime(audio.duration);
  }

  function formatTime(seconds) {
    if (!Number.isFinite(seconds)) return "0:00";
    const minutes = Math.floor(seconds / 60);
    const remainder = Math.floor(seconds % 60).toString().padStart(2, "0");
    return `${minutes}:${remainder}`;
  }

  function pauseForNavigation() {
    if (!audio.paused && !audio.ended) {
      audio.dataset.interrupted = "true";
      audio.pause();
    }
  }

  async function render() {
    const initialLoad = state === null;
    app.replaceChildren();
    const page = currentPageFromHash();
    const enteringChristmas = (
      page.page === "christmas"
      && lastRenderedPage !== "christmas"
    );
    if (enteringChristmas) christmasTransport = "home_assistant";
    lastRenderedPage = page.page;
    if (page.page !== "incoming") stopRingtone();
    if (page.page !== "delivery") stopDeliveryPolling();
    if (page.page === "adventure") {
      currentPage = "adventure";
      await renderAdventureDetail(page.id);
      return;
    }
    currentPage = page.page;
    if (
      currentPage === "incoming"
      && pendingDelivery?.status === "visual_pending"
      && ringtoneTimer === null
    ) {
      startRingtone();
    }
    try {
      if (!state) await loadState();
    } catch (error) {
      showErrorPage(
        `${error.message} Your saved adventure has not been changed.`,
        async () => {
          try {
            await loadState();
            render();
          } catch (retryError) {
            showErrorPage(retryError.message, () => render());
          }
        },
      );
      return;
    }
    if (
      initialLoad
      && (window.location.hash === "" || window.location.hash === "#dashboard")
      && state?.current_delivery?.status === "visual_pending"
    ) {
      currentPage = "incoming";
      lastRenderedPage = "incoming";
      window.history.replaceState({ page: "incoming" }, "", "#incoming");
    }
    if (enteringChristmas && christmasPackageChoice) {
      if (!busy) {
        await chooseChristmasPackage(christmasPackageChoice, false);
      } else if (
        state.christmas_readiness_transport !== "home_assistant"
      ) {
        state.christmas_readiness = {
          ...state.christmas_readiness,
          checks: {},
          ready: false,
        };
        state.christmas_readiness_transport = "home_assistant";
      }
    }
    const renderers = {
      dashboard: renderDashboard,
      telephone: renderTelephone,
      "dial-keypad": renderDirectDialKeypad,
      library: renderLibrary,
      theme: () => renderTheme(page.id),
      "sound-archive": renderSoundArchive,
      production: renderProduction,
      christmas: renderChristmas,
      "control-room": renderControlRoom,
      archives: renderArchives,
      player: renderPlayer,
      keypad: renderAnswerKeypad,
      incoming: renderIncoming,
      delivery: renderDelivery,
    };
    (renderers[currentPage] || renderDashboard)();
  }

  function renderDashboard() {
    const hero = node("header", "dashboard-hero");
    const heroIcon = node("span", "hero-icon");
    heroIcon.append(svgIcon("phone", 36));
    const heroCopy = node("div");
    heroCopy.append(
      node("h1", "", "BOOMYERS MANOR"),
      node("p", "hero-subtitle", "MYSTERY PHONE"),
      node("p", "dashboard-status", state.system_status || "System status unavailable"),
    );
    hero.append(heroIcon, heroCopy);
    app.append(hero);

    const active = state.active_adventure;
    const nav = node("div", "navigation-grid");
    const tiles = [
      {
        page: "library",
        title: "Adventure Library",
        subtitle: "Browse ready stories.",
        icon: "library",
        status: `${state.library.unplayed} unplayed · ${state.library.ready} ready`,
      },
      {
        page: "telephone",
        title: "The Telephone",
        subtitle: "Continue your game.",
        icon: "phone",
        status: active?.adventure_id ? `${active.title} · ${active.status}` : "No active adventure",
      },
      {
        page: "random",
        title: "Random Surprise",
        subtitle: "Choose an unplayed mystery.",
        icon: "shuffle",
        status: state.library.unplayed ? `${state.library.unplayed} eligible` : "No eligible adventures",
        disabled: state.library.unplayed === 0,
      },
      {
        page: "resume",
        title: "Resume Adventure",
        subtitle: active?.can_resume ? active.title : "Return to a paused game.",
        icon: "playCircle",
        status: active?.can_resume ? "Paused and ready" : "No paused adventure",
        disabled: !active?.can_resume,
      },
      {
        page: "christmas",
        title: "Christmas Eve",
        subtitle: "Protected event status.",
        icon: "gift",
        status: "Not available for play",
      },
      {
        page: "archives",
        title: "The Archives",
        subtitle: "Sound archive and tools.",
        icon: "archive",
        status: "Management",
      },
    ];
    for (const tile of tiles) {
      const item = button("", "navigation-tile", () => {
        if (tile.disabled) return;
        if (tile.page === "random") {
          openRandomDialog();
        } else if (tile.page === "resume") {
          openDestinationDialog("resume", {}, "Resume Adventure");
        } else {
          goto(tile.page);
        }
      }, { disabled: tile.disabled });
      item.append(
        tileIcon(tile.icon),
        node("span", "tile-title", tile.title),
        node("span", "tile-subtitle", tile.subtitle),
        node("span", "tile-status", tile.status),
      );
      if (tile.page === "resume" && tile.disabled) {
        item.setAttribute("aria-disabled", "true");
      }
      if (tile.page === "random" && tile.disabled) {
        item.setAttribute("aria-disabled", "true");
      }
      nav.append(item);
    }
    app.append(nav);
  }

  async function loadLibrary() {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== "") query.set(key, value);
    }
    catalog = await api(`api/boomyers/library?${query.toString()}`);
    return catalog;
  }

  function publishedChristmasPackages() {
    if (!ownerControlsAvailable) return [];
    return (state?.christmas_readiness?.packages || []).filter((item) => (
      item.publication_status === "published"
      && item.enabled === true
      && typeof item.adventure_id === "string"
      && Number.isInteger(item.revision)
    ));
  }

  async function startChristmasDirect(item, control) {
    if (busy || !item) return;
    busy = true;
    control.disabled = true;
    control.setAttribute("aria-busy", "true");
    const originalLabel = control.textContent;
    control.textContent = "Starting…";
    notify("Starting the published local adventure…", "processing", true);
    let notice = null;
    try {
      const result = await api("api/boomyers/christmas/start-direct", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          adventure_id: item.adventure_id,
          revision: item.revision,
        }),
      });
      updateApplicationState(result.state);
      if (result.audio_url) {
        state.current_audio_url = result.audio_url;
        state.current_audio_status = "recording ready";
      }
      setAudioSource(result.audio_url || result.state.current_audio_url);
      selectedAdventure = state.active_adventure;
      keypadDraft = "";
      currentPage = "player";
      window.history.pushState({ page: "player" }, "", "#player");
      notice = ["The published adventure is ready in The Telephone.", "success"];
    } catch (error) {
      let recovered = false;
      try {
        await loadState();
        const active = state?.active_adventure;
        if (
          active?.adventure_id === item.adventure_id
          && active?.revision === item.revision
          && active?.status === "active"
        ) {
          selectedAdventure = active;
          setAudioSource(state.current_audio_url);
          keypadDraft = "";
          currentPage = "player";
          window.history.replaceState({ page: "player" }, "", "#player");
          recovered = true;
          notice = [
            "The adventure is active; the player refreshed after the launch response was interrupted.",
            "warning",
          ];
        }
      } catch (refreshError) {
        notice = [
          `${formatErrorForDisplay(error)} The launch state could not be refreshed: ${formatErrorForDisplay(refreshError)}`,
          "error",
        ];
      }
      if (!recovered && !notice) {
        notice = [
          `${formatErrorForDisplay(error)} No different adventure was started. Refresh the page before trying again.`,
          "error",
        ];
      }
    } finally {
      busy = false;
      if (control.isConnected) {
        control.disabled = false;
        control.removeAttribute("aria-busy");
        control.textContent = originalLabel;
      }
      render();
      if (notice) notify(notice[0], notice[1], true);
    }
  }

  function renderPublishedChristmasDirectStarts() {
    const packages = publishedChristmasPackages();
    if (!packages.length) return null;
    const section = node("section", "surface-card");
    section.append(
      node("h2", "section-heading", "Published Christmas Special"),
      node(
        "p",
        "body-copy",
        "This owner-only launch stays out of the ordinary library and Random Surprise. It opens the prepared adventure directly in The Telephone without incoming-call ringing.",
      ),
    );
    for (const item of packages) {
      const cardItem = node("div", "christmas-direct-start");
      cardItem.append(
        node("p", "muted-copy", `Published package revision ${item.revision}.`),
      );
      const start = button(
        "Start Adventure",
        "button button-primary button-wide",
        () => void startChristmasDirect(item, start),
        { disabled: busy },
      );
      cardItem.append(start);
      section.append(cardItem);
    }
    return section;
  }

  function renderLibrary() {
    const requestId = ++libraryRequestId;
    app.replaceChildren(sectionHeading("library", "Adventure Library", "Browse ready local adventures and choose a named story."));
    const loading = node("section", "loading-card");
    loading.append(node("span", "loading-indicator"), node("p", "", "Loading the prepared library…"));
    app.append(loading);
    loadLibrary().then((data) => {
      if (currentPage !== "library" || requestId !== libraryRequestId) return;
      drawLibrary(data);
    }).catch((error) => {
      if (currentPage !== "library" || requestId !== libraryRequestId) return;
      const errorCard = node("section", "empty-state");
      errorCard.append(
        node("h2", "", "Library information unavailable"),
        node(
          "p",
          "",
          `${formatErrorForDisplay(error)} Adventure data was not changed.`,
        ),
        button("Retry", "button-secondary", () => renderLibrary()),
      );
      app.replaceChildren(sectionHeading("library", "Adventure Library", "Browse ready local adventures and choose a named story."), errorCard);
    });
  }

  function drawLibrary(data, searchFocus = null) {
    const fragment = document.createDocumentFragment();
    const summary = node("div", "summary-grid");
    for (const [label, value] of [
      ["Ready", data.summary.ready],
      ["Unplayed", data.summary.unplayed],
      ["Played", data.summary.played],
    ]) {
      const item = node("div", "summary-card");
      item.append(node("strong", "summary-value", String(value)), node("span", "summary-label", label));
      summary.append(item);
    }
    fragment.append(summary);
    const directChristmas = renderPublishedChristmasDirectStarts();
    if (directChristmas) fragment.append(directChristmas);

    const segmented = node("div", "segmented-control");
    segmented.setAttribute("role", "group");
    segmented.setAttribute("aria-label", "Played status filter");
    for (const [value, label] of [
      ["unplayed", "Unplayed"],
      ["played", "Played"],
      ["all", "All"],
    ]) {
      const option = button(label, "segment-button", () => {
        filters.status = value;
        libraryPage = 1;
        renderLibrary();
      });
      option.setAttribute("aria-pressed", String(filters.status === value));
      segmented.append(option);
    }
    fragment.append(segmented);

    const themesSection = node("details", "surface-card theme-browse-panel");
    themesSection.append(node("summary", "", `Browse all ${data.themes.length} active themes`));
    themesSection.append(node(
      "p",
      "muted-copy",
      "Browse the active theme collection. Empty themes stay visible and never start or generate an adventure.",
    ));
    const themeGrid = node("div", "theme-grid");
    for (const theme of data.themes) {
      themeGrid.append(themeTile(theme, () => goto("theme", { themeId: theme.id })));
    }
    themesSection.append(themeGrid);
    fragment.append(themesSection);

    const details = node("details", "surface-card filter-panel");
    const summaryLabel = node("summary", "", "Additional filters");
    details.append(summaryLabel);
    const filterGrid = node("div", "filter-grid");
    const theme = data.themes.find((item) => item.id === filters.theme);
    filterGrid.append(themedSelector(
      "Theme",
      theme?.name || "Any theme",
      () => chooseOne(
        "Choose a theme",
        [{ value: "", label: "Any theme" }, ...data.themes.map((item) => ({
          value: item.id,
          label: item.name,
          meta: `${item.ready_count} ready adventures`,
        }))],
        filters.theme,
        (value) => { filters.theme = value; libraryPage = 1; renderLibrary(); },
        "library",
      ),
    ));
    filterGrid.append(themedSelector(
      "Difficulty",
      filters.difficulty ? `Level ${filters.difficulty}` : "Any difficulty",
      () => chooseOne(
        "Choose a difficulty",
        [{ value: "", label: "Any difficulty" }, ...[1, 2, 3, 4, 5].map((value) => ({
          value: String(value),
          label: `Level ${value}`,
          meta: "Fixed adventure difficulty",
        }))],
        filters.difficulty,
        (value) => { filters.difficulty = value; libraryPage = 1; renderLibrary(); },
        "settings",
      ),
    ));
    filterGrid.append(themedSelector(
      "Length",
      filters.length ? filters.length.replace("_", " ") : "Any length",
      () => chooseOne(
        "Choose a length",
        [
          { value: "", label: "Any length" },
          { value: "short", label: "Short" },
          { value: "standard", label: "Standard" },
          { value: "extended", label: "Extended" },
          { value: "feature_special", label: "Feature special" },
        ],
        filters.length,
        (value) => { filters.length = value; libraryPage = 1; renderLibrary(); },
        "clock",
      ),
    ));
    const searchWrap = node("label", "title-search");
    searchWrap.append(node("span", "field-label", "Title search"));
    const search = node("input", "text-field");
    search.type = "search";
    search.maxLength = 120;
    search.placeholder = "Search adventure titles";
    search.value = filters.q;
    search.setAttribute("aria-label", "Search adventure titles");
    search.addEventListener("input", () => {
      filters.q = search.value;
      libraryPage = 1;
      const requestId = ++libraryRequestId;
      const selection = { start: search.selectionStart, end: search.selectionEnd };
      window.clearTimeout(librarySearchTimer);
      librarySearchTimer = window.setTimeout(() => {
        loadLibrary().then((result) => {
          if (currentPage === "library" && requestId === libraryRequestId) {
            drawLibrary(result, selection);
          }
        }).catch((error) => {
          if (currentPage !== "library" || requestId !== libraryRequestId) return;
          showErrorPage(`${error.message} Your search did not change library data.`, renderLibrary);
        });
      }, 180);
    });
    searchWrap.append(search);
    filterGrid.append(searchWrap);
    details.append(filterGrid);
    const filterActions = node("div", "filter-actions");
    const activeCount = [
      filters.theme,
      filters.difficulty,
      filters.length,
      filters.q,
    ].filter(Boolean).length;
    filterActions.append(
      node("span", "muted-copy filter-active", activeCount ? `${activeCount} active filter${activeCount > 1 ? "s" : ""}` : "No additional filters"),
      button("Clear Filters", "button-quiet", () => {
        filters.theme = "";
        filters.difficulty = "";
        filters.length = "";
        filters.q = "";
        libraryPage = 1;
        renderLibrary();
      }),
    );
    details.append(filterActions);
    fragment.append(details);

    const resultsHeading = node("h2", "section-heading", `Adventures (${data.adventures.length})`);
    fragment.append(resultsHeading);
    if (!data.adventures.length) {
      const empty = node("section", "empty-state");
      empty.append(
        node("h2", "", data.summary.ready ? "No adventures match these filters" : "No ready adventures yet"),
        node("p", "", data.summary.ready
          ? "Try another theme, difficulty, length or title; or clear the current filters."
          : "Import a complete prepared adventure in the Production Office. Live generation is not used."),
      );
      const actions = node("div", "button-row");
      if (data.summary.ready) {
        actions.append(button("Clear Filters", "button-secondary", () => {
          filters.theme = "";
          filters.difficulty = "";
          filters.length = "";
          filters.q = "";
          libraryPage = 1;
          renderLibrary();
        }));
      }
      actions.append(button("Import Adventures", "button-primary", () => goto("production")));
      empty.append(actions);
      fragment.append(empty);
    } else {
      const results = node("div", "adventure-list");
      const pageCount = Math.max(1, Math.ceil(data.adventures.length / 12));
      libraryPage = Math.min(Math.max(libraryPage, 1), pageCount);
      const pageStart = (libraryPage - 1) * 12;
      for (const adventure of data.adventures.slice(pageStart, pageStart + 12)) {
        results.append(adventureCard(adventure));
      }
      fragment.append(results);
      if (pageCount > 1) {
        const pagination = node("nav", "library-pagination");
        pagination.setAttribute("aria-label", "Adventure library pages");
        pagination.append(
          button(
            "Previous",
            "button-secondary",
            () => {
              libraryPage = Math.max(1, libraryPage - 1);
              drawLibrary(data);
            },
            { disabled: libraryPage <= 1 },
          ),
          node("span", "library-page-number", `Page ${libraryPage} of ${pageCount}`),
          button(
            "Next",
            "button-secondary",
            () => {
              libraryPage = Math.min(pageCount, libraryPage + 1);
              drawLibrary(data);
            },
            { disabled: libraryPage >= pageCount },
          ),
        );
        fragment.append(pagination);
      }
    }
    app.replaceChildren(sectionHeading("library", "Adventure Library", "Browse ready local adventures and choose a named story."), fragment);
    if (searchFocus) {
      const restored = app.querySelector(".title-search input");
      restored?.focus();
      restored?.setSelectionRange(searchFocus.start, searchFocus.end);
    }
  }

  async function renderTheme(themeId) {
    const heading = sectionHeading(
      "library",
      "Adventure Library",
      "Browse active themes and their published prepared adventures.",
    );
    const loading = node("section", "loading-card");
    loading.append(
      node("span", "loading-indicator"),
      node("p", "", "Opening the selected theme…"),
    );
    app.replaceChildren(heading, loading);
    try {
      const query = new URLSearchParams({ status: "all", theme: themeId });
      const data = await api(`api/boomyers/library?${query.toString()}`);
      if (currentPage !== "theme" || window.location.hash !== `#theme:${themeId}`) return;
      const theme = data.themes.find((item) => item.id === themeId);
      if (!theme) throw new Error("This theme is not currently available.");
      const content = node("section", "surface-card theme-detail");
      content.append(
        backLink("Back to Adventure Library", () => goto("library")),
        themeArtwork(theme),
        node("h2", "theme-detail-title", theme.name),
        node(
          "p",
          "theme-detail-count",
          `${theme.ready_count} ready · ${theme.unplayed_count} unplayed`,
        ),
      );
      if (theme.ready_count === 0) {
        const empty = node("section", "empty-state theme-empty-state");
        empty.append(
          node("h2", "", "NO ADVENTURES AVAILABLE"),
          node(
            "p",
            "",
            "This active theme has no published, locally ready adventures. Nothing will be generated or selected on your behalf.",
          ),
        );
        const actions = node("div", "button-row");
        actions.append(
          button("Browse Another Theme", "button-secondary", () => goto("library")),
          button("Import Prepared Adventures", "button-primary", () => goto("production")),
        );
        empty.append(actions);
        content.append(empty);
      } else {
        content.append(node("h3", "section-heading", "Prepared adventures"));
        const list = node("div", "adventure-list");
        for (const adventure of data.adventures) {
          list.append(adventureCard(adventure));
        }
        content.append(list);
      }
      app.replaceChildren(
        sectionHeading("library", theme.name, "Prepared adventures in this active theme."),
        content,
      );
    } catch (error) {
      if (currentPage !== "theme") return;
      const failed = node("section", "empty-state");
      failed.append(
        node("h2", "", "Theme information unavailable"),
        node(
          "p",
          "",
          `${formatErrorForDisplay(error)} No adventure was started or changed.`,
        ),
        button("Back to Adventure Library", "button-primary", () => goto("library")),
      );
      app.replaceChildren(heading, failed);
    }
  }

  function adventureCard(adventure) {
    const item = button("", "adventure-card", async () => {
      selectedAdventure = adventure;
      goto("adventure", { adventure });
    });
    item.setAttribute("aria-label", `${adventure.title}, ${adventure.theme_name}, difficulty ${adventure.difficulty}, ${adventure.estimated_duration_minutes} minutes, ${adventure.played ? "played" : "unplayed"}`);
    const cover = node("span", "cover-fallback");
    cover.append(svgIcon("library", 30));
    if (adventure.cover_available) {
      const image = node("img");
      image.alt = "";
      image.loading = "lazy";
      image.src = `api/boomyers/adventures/${encodeURIComponent(adventure.adventure_id)}/cover?revision=${adventure.revision}`;
      image.onerror = () => image.remove();
      cover.replaceChildren(image);
    }
    const copy = node("span", "adventure-card-copy");
    copy.append(
      node("h3", "", adventure.title),
      node("p", "adventure-meta", `${adventure.theme_name} · Level ${adventure.difficulty}`),
      node("p", "adventure-meta", `${adventure.estimated_duration_minutes} minutes · ${adventure.length_category.replace("_", " ")}`),
      node("p", `adventure-state ${adventure.played ? "" : "state-positive"}`, adventure.played ? "Played" : "Unplayed"),
    );
    const arrow = node("span", "adventure-arrow");
    arrow.append(svgIcon("chevronRight", 20));
    item.append(cover, copy, arrow);
    return item;
  }

  async function renderAdventureDetail(adventureId) {
    app.append(sectionHeading("library", "Adventure Library", "A spoiler-free adventure card from the prepared library."));
    const loading = node("section", "loading-card");
    loading.append(node("span", "loading-indicator"), node("p", "", "Opening adventure details…"));
    app.append(loading);
    try {
      const adventure = await api(`api/boomyers/adventures/${encodeURIComponent(adventureId)}`);
      if (currentPage !== "adventure") return;
      selectedAdventure = adventure;
      drawAdventureDetail(adventure);
    } catch (error) {
      const missing = node("section", "empty-state");
      missing.append(
        node("h2", "", "Adventure information unavailable"),
        node(
          "p",
          "",
          `${formatErrorForDisplay(error)} Unpublished and protected adventures are not shown here.`,
        ),
        button("Back to Adventure Library", "button-secondary", () => goto("library")),
      );
      app.replaceChildren(sectionHeading("library", "Adventure Library", "A spoiler-free adventure card from the prepared library."), missing);
    }
  }

  function drawAdventureDetail(adventure) {
    const detail = node("section", "surface-card adventure-detail");
    const back = backLink("Back to Adventure Library", () => goto("library"));
    const cover = node("div", "adventure-cover");
    if (adventure.cover_available) {
      const image = node("img");
      image.alt = `Cover artwork for ${adventure.title}`;
      image.src = `api/boomyers/adventures/${encodeURIComponent(adventure.adventure_id)}/cover?revision=${adventure.revision}`;
      image.onerror = () => {
        cover.replaceChildren(svgIcon("library", 38));
      };
      cover.append(image);
    } else {
      cover.append(svgIcon("library", 38));
    }
    const metadata = node("div", "detail-meta");
    metadata.append(
      node("span", "state-pill", `Difficulty ${adventure.difficulty}`),
      node("span", "state-pill", `${adventure.estimated_duration_minutes} min`),
      node("span", `state-pill ${adventure.played ? "" : "positive"}`, adventure.played ? "Played" : "Unplayed"),
    );
    const description = node("p", "detail-description", adventure.description);
    const destinations = card("Choose a delivery method", null);
    destinations.append(
      node("p", "muted-copy", "Telephone reachability is not observed. Choose one destination explicitly; a failed call will not be redirected."),
      destinationCards("start", {
        adventure_id: adventure.adventure_id,
        revision: adventure.revision,
        allow_replay: false,
      }),
    );
    const statusButton = button(
      adventure.played ? "Mark as Unplayed" : "Mark as Played",
      "button-quiet button-wide",
      () => confirmPlayedOverride(adventure),
    );
    detail.append(
      back,
      cover,
      node("p", "detail-theme", adventure.theme_name),
      node("h2", "detail-title", adventure.title),
      metadata,
      description,
      node("div", "detail-actions"),
    );
    if (adventure.played) {
      const replay = button("Play Again", "button-quiet button-wide", () => openDestinationDialog("start", {
        adventure_id: adventure.adventure_id,
        revision: adventure.revision,
        allow_replay: true,
      }, "Play Again"));
      prependIcon(replay, "replay", 20);
      detail.querySelector(".detail-actions").append(replay);
    }
    const deleteButton = button(
      "Delete Adventure",
      "button-danger button-wide",
      () => confirmDeleteAdventure(adventure),
    );
    detail.append(destinations, node("hr"), statusButton, node("hr"), deleteButton);
    app.replaceChildren(sectionHeading("library", "Adventure Information", "Prepared, local and spoiler-free."), detail);
  }

  function confirmDeleteAdventure(adventure) {
    confirmAction({
      icon: "warning",
      title: "Delete this prepared adventure?",
      message: "This permanently removes the selected adventure package and its registry entry from BooMyers. It cannot be deleted while active, paused, or armed. Shared files in the local Audio Library are not removed.",
      confirm: "Delete Adventure",
      destructive: true,
      onConfirm: async () => {
        const result = await api("api/boomyers/library/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            adventure_id: adventure.adventure_id,
            confirm: true,
          }),
        });
        if (result.status !== "deleted") {
          throw new Error("The server did not confirm adventure deletion.");
        }
        invalidateShowrunnerBriefCache();
        selectedAdventure = null;
        randomCatalog = null;
        libraryPage = 1;
        notify("Adventure deleted. Shared Audio Library assets were preserved.", "success", true);
        goto("library");
      },
    });
  }

  function confirmPlayedOverride(adventure) {
    const willPlay = !adventure.played;
    confirmAction({
      icon: "check",
      title: willPlay ? "Mark this adventure as played?" : "Mark this adventure as unplayed?",
      message: willPlay
        ? "This changes the library's played marker only. It does not change the prepared revision or gameplay history."
        : "This returns the adventure to the Unplayed filter. Its historical revision records remain preserved.",
      confirm: willPlay ? "Mark Played" : "Mark Unplayed",
      onConfirm: async () => {
        const result = await api(`api/boomyers/adventures/${encodeURIComponent(adventure.adventure_id)}/played`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            played: willPlay,
            expected_played: adventure.played,
          }),
        });
        invalidateShowrunnerBriefCache();
        const previousScroll = window.scrollY;
        randomCatalog = null;
        let refreshFailure = null;
        try {
          state = await loadState();
        } catch (error) {
          refreshFailure = error;
        }
        notify(
          refreshFailure
            ? `Played status was saved, but dashboard data could not refresh: ${refreshFailure.message}. The server remains authoritative; return to this page or refocus the app to retry.`
            : result.status === "unchanged"
              ? "Played status was already current."
              : "Played status updated.",
          refreshFailure ? "warning" : "success",
          Boolean(refreshFailure),
        );
        goto("library");
        window.requestAnimationFrame(() => window.scrollTo(0, previousScroll));
      },
    });
  }

  function beginAdventure(adventure, allowReplay = false) {
    if (adventure.played && !allowReplay) {
      confirmAction({
        icon: "replay",
        title: "Replay this adventure?",
        message: "This adventure is already marked Played. A deliberate replay will keep its played status.",
        confirm: "Play Again",
        onConfirm: () => performAction("start", { adventure_id: adventure.adventure_id, allow_replay: true }, { throwOnError: true }),
      });
      return;
    }
    performAction("start", {
      adventure_id: adventure.adventure_id,
      allow_replay: allowReplay,
    });
  }

  async function openRandomDialog(preserveChoices = false) {
    if (!preserveChoices) randomChoices = { theme: "", difficulty: "" };
    if (!preserveChoices || !randomCatalog) {
      const requestId = ++randomCatalogRequestId;
      const loading = node("div", "loading-card");
      loading.append(node("span", "loading-indicator"), node("p", "", "Checking eligible local adventures…"));
      setDialog({
        icon: "shuffle",
        title: "Random Surprise",
        content: loading,
        actions: [{
          label: "Cancel",
          className: "button-quiet",
          onClick: () => {
            randomCatalogRequestId += 1;
            dialog.close();
          },
        }],
      });
      try {
        const result = await api("api/boomyers/library?status=unplayed");
        if (requestId !== randomCatalogRequestId || !dialog.open) return;
        randomCatalog = result;
      } catch (error) {
        if (requestId !== randomCatalogRequestId || !dialog.open) return;
        const content = node(
          "p",
          "body-copy",
          `${formatErrorForDisplay(error)} No adventure was started.`,
        );
        setDialog({
          icon: "warning",
          title: "Eligible adventures unavailable",
          content,
          actions: [
            { label: "Close", className: "button-quiet", onClick: () => dialog.close() },
            { label: "Retry", className: "button-primary", onClick: () => openRandomDialog(false) },
          ],
        });
        return;
      }
    }
    drawRandomDialog();
  }

  function drawRandomDialog() {
    const content = node("div");
    content.append(
      node("p", "body-copy", "Choose any eligible theme and difficulty, or narrow the local unplayed selection. No provider or live generation is used."),
    );
    const themeChoices = (randomCatalog?.themes || []).filter((item) => item.unplayed_count > 0);
    const availableDifficulties = [...new Set(
      (randomCatalog?.adventures || []).map((item) => item.difficulty),
    )].sort((a, b) => a - b);
    const themeSelector = themedSelector("Theme", "Any eligible theme", () => chooseOne(
      "Choose a theme",
      [{ value: "", label: "Any eligible theme" }, ...themeChoices.map((item) => ({
        value: item.id,
        label: item.name,
        meta: `${item.unplayed_count} unplayed`,
      }))],
      randomChoices.theme,
      (value) => {
        randomChoices.theme = value;
        openRandomDialog(true);
      },
    ));
    const difficultySelector = themedSelector("Difficulty", "Any available level", () => chooseOne(
      "Choose a difficulty",
      [{ value: "", label: "Any available level" }, ...availableDifficulties.map((value) => ({
        value,
        label: `Level ${value}`,
        meta: `${randomCatalog.adventures.filter((item) => item.difficulty === value).length} unplayed`,
      }))],
      randomChoices.difficulty,
      (value) => {
        randomChoices.difficulty = value;
        openRandomDialog(true);
      },
    ));
    content.append(themeSelector, difficultySelector);
    content.append(node("h3", "section-heading destination-choice-heading", "Delivery method"));
    content.append(destinationCards("random", {
      theme_id: randomChoices.theme || null,
      difficulty: randomChoices.difficulty ? Number(randomChoices.difficulty) : null,
    }, randomChoices.destination, true));
    const name = themeChoices.find((item) => item.id === randomChoices.theme)?.name || "Any eligible theme";
    const level = randomChoices.difficulty ? `Level ${randomChoices.difficulty}` : "Any available level";
    themeSelector.querySelector(".filter-current").textContent = name;
    difficultySelector.querySelector(".filter-current").textContent = level;
    if (!randomCatalog?.adventures?.length) {
      content.append(node("p", "empty-state", "No unplayed adventures are currently eligible. Import a ready package or change your filters in the Adventure Library."));
    }
    setDialog({
      icon: "shuffle",
      title: "Random Surprise",
      content,
      actions: [
        { label: "Cancel", className: "button-quiet", onClick: () => dialog.close() },
        {
          label: randomChoices.destination === "home_assistant"
            ? "Continue to Incoming Call"
            : randomChoices.destination === "linphone"
              ? "Call My Mobile"
              : "Ring the Landline",
          className: "button-primary",
          disabled: !randomCatalog?.adventures?.length,
          id: "random-play-button",
          onClick: () => requestDelivery(
            randomChoices.destination,
            "random",
            {
              theme_id: randomChoices.theme || null,
              difficulty: randomChoices.difficulty ? Number(randomChoices.difficulty) : null,
            },
          ),
        },
      ],
    });
    const playButton = document.getElementById("random-play-button");
    if (playButton) prependIcon(playButton, "play", 20);
  }

  async function performAction(action, extra = {}, options = {}) {
    if (busy) return null;
    busy = true;
    notify("Processing the local action…", "processing", true);
    const processingControl = document.querySelector(`[data-game-action="${action}"]`)
      || (action === "random" ? document.getElementById("random-play-button") : null);
    const controlWasDisabled = processingControl?.disabled ?? false;
    if (processingControl) {
      processingControl.disabled = true;
      processingControl.setAttribute("aria-busy", "true");
    }
    try {
      if (!state) await loadState();
      if (action === "answer" && !audio.paused) audio.pause();
      const actionId = createActionId();
      const result = await api("api/boomyers/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          action_id: actionId,
          state_version: state.state_version,
          ...extra,
        }),
      });
      if (
        action === "answer"
        && ["completed", "failed"].includes(result.state?.active_adventure?.status)
      ) {
        invalidateShowrunnerBriefCache();
      }
      updateApplicationState(result.state);
      if ((action === "pause" || action === "end") && !audio.paused) {
        audio.dataset.userPause = "true";
        audio.pause();
      }
      if (result.audio_url) {
        state.current_audio_url = result.audio_url;
        state.current_audio_status = result.playback || "recording ready";
      }
      setAudioSource(result.audio_url || result.state.current_audio_url);
      if (options.closeDialog && dialog.open) dialog.close();
      clearProcessingToast();
      if (action === "start" || action === "random") {
        selectedAdventure = state.active_adventure;
        keypadDraft = "";
        currentPage = "player";
        window.history.pushState({ page: "player" }, "", "#player");
      } else if (action === "answer" || action === "hint" || action === "replay" ||
          action === "replay_hint" || action === "recap" || action === "pause" ||
          action === "resume" || action === "end") {
        if (action === "answer") keypadDraft = "";
        currentPage = "player";
        window.history.replaceState({ page: "player" }, "", "#player");
      }
      render();
      return result;
    } catch (error) {
      const reason = formatErrorForDisplay(error);
      if (error.code === "active_adventure_conflict") {
        openActiveAdventureConflict(extra);
        return null;
      }
      if (error.code === "replay_confirmation_required") {
        const adventure = selectedAdventure || { adventure_id: extra.adventure_id, played: true };
        beginAdventure(adventure, false);
        return null;
      }
      if (error.code === "stale_action") {
        try {
          state = await loadState();
          render();
        } catch {
          // Keep the current screen and surface the original stale-action outcome.
        }
      }
      notify(reason, "error", true);
      if (options.throwOnError) throw error;
      return null;
    } finally {
      busy = false;
      if (processingControl && processingControl.isConnected) {
        processingControl.disabled = controlWasDisabled;
        processingControl.removeAttribute("aria-busy");
      }
    }
  }

  function openActiveAdventureConflict(newSelection) {
    const content = node("p", "body-copy", "An adventure is already active or paused. Its pinned revision and lives were preserved.");
    const existing = state?.active_adventure;
    if (existing) content.append(node("p", "eyebrow", `${existing.title} · ${existing.status}`));
    setDialog({
      icon: "phone",
      title: "Another adventure is in progress",
      content,
      danger: false,
      actions: [
        { label: "Cancel", className: "button-quiet", onClick: () => dialog.close() },
        {
          label: "Resume Existing",
          className: "button-secondary",
          onClick: async () => {
            dialog.close();
            if (existing?.status === "paused") await performAction("resume");
            else goto("player");
          },
        },
        {
          label: "End Existing",
          className: "button-danger",
          onClick: () => {
            confirmEndAdventure(async () => {
              const ended = await performAction("end", {}, { throwOnError: true });
              if (!ended) return;
              if (newSelection.adventure_id) {
                await beginAdventure(newSelection, Boolean(newSelection.allow_replay));
              } else {
                openRandomDialog(true);
              }
            });
          },
        },
      ],
    });
  }

  function confirmEndAdventure(onConfirm) {
    confirmAction({
      icon: "phoneOff",
      title: "End this adventure?",
      message: "This deliberately abandons the current adventure and marks it Played. The action cannot be undone. Cancel is the safe choice.",
      confirm: "End Adventure",
      destructive: true,
      onConfirm,
    });
  }

  function createActionId() {
    if (window.crypto?.randomUUID) return window.crypto.randomUUID().replaceAll("-", "");
    const bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  async function answerIncomingDelivery() {
    if (busy || !pendingDelivery) return;
    busy = true;
    stopRingtone();
    notify("Answering the local incoming call…", "processing", true);
    try {
      const result = await api("api/boomyers/deliveries/answer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          delivery_id: pendingDelivery.delivery_id,
          attempt_id: pendingDelivery.attempt_id,
        }),
      });
      updateApplicationState(result.state);
      pendingDelivery = result.delivery;
      if (isRingOnlyTest(pendingDelivery)) {
        setAudioSource(null);
        currentPage = "incoming";
        window.history.replaceState({ page: "incoming" }, "", "#incoming");
        clearProcessingToast();
        render();
        return;
      }
      setAudioSource(result.audio_url || result.state.current_audio_url);
      currentPage = "player";
      window.history.replaceState({ page: "player" }, "", "#player");
      clearProcessingToast();
      render();
    } catch (error) {
      notify(`${error.message} The prepared adventure remains unchanged.`, "error", true);
      try {
        const status = await api("api/boomyers/deliveries/status", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            delivery_id: pendingDelivery.delivery_id,
            attempt_id: pendingDelivery.attempt_id,
          }),
        });
        pendingDelivery = status.delivery;
        updateApplicationState(status.state);
        currentPage = "incoming";
        render();
      } catch {
        render();
      }
    } finally {
      busy = false;
      render();
    }
  }

  async function declineIncomingDelivery() {
    if (busy || !pendingDelivery) return;
    busy = true;
    stopRingtone();
    notify("Declining the incoming call…", "processing", true);
    try {
      const result = await api("api/boomyers/deliveries/decline", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          delivery_id: pendingDelivery.delivery_id,
          attempt_id: pendingDelivery.attempt_id,
        }),
      });
      updateApplicationState(result.state);
      pendingDelivery = result.delivery;
      if (
        pendingDelivery?.purpose === "special_ring_test"
        && pendingDelivery?.special_call_mode === "test_ring_only"
      ) {
        currentPage = "control-room";
        window.history.replaceState({ page: "control-room" }, "", "#control-room");
        notify("The test was declined. What to do next: Check the phone before sending another test.", "warning", true);
        render();
        return;
      }
      if (pendingDelivery?.purpose === "special_ring_test") {
        currentPage = "control-room";
        window.history.replaceState({ page: "control-room" }, "", "#control-room");
        notify("The special call was declined. What to do next: Check the phone before sending another call.", "warning", true);
        render();
        return;
      }
      currentPage = "delivery";
      window.history.replaceState({ page: "delivery" }, "", "#delivery");
      notify(result.message, "warning", true);
      render();
    } catch (error) {
      notify(`${error.message} No new adventure was started.`, "error", true);
      render();
    } finally {
      busy = false;
      render();
    }
  }

  function renderIncoming() {
    if (pendingDelivery?.status !== "visual_pending") stopRingtone();
    if (
      isRingOnlyTest(pendingDelivery)
      && pendingDelivery?.status === "ring_test_completed"
    ) {
      app.append(sectionHeading("phone", "Ring & call screen test succeeded", "No story audio was played."));
      const completed = node("section", "surface-card incoming-call-panel");
      completed.append(
        node("p", "body-copy", "The call screen was answered. What to do next: Return to the Control Room."),
        button("Return to Control Room", "button-primary button-wide", () => goto("control-room")),
      );
      app.append(completed);
      return;
    }
    if (incomingNotificationError) {
      app.append(sectionHeading("phone", "Incoming Call Unavailable", "This notification cannot start an adventure."));
      const panel = node("section", "surface-card incoming-call-panel");
      panel.append(
        node("p", "delivery-warning", incomingNotificationError),
        node("p", "body-copy", "No adventure was started. Return to the library to request a new call."),
        button("Return to Adventure Library", "button-primary button-wide", () => {
          incomingNotificationError = "";
          goto("library");
        }),
      );
      app.append(panel);
      return;
    }
    const answerRecoverable = ["visual_pending", "answer_claimed"].includes(
      pendingDelivery?.status,
    );
    const resuming = pendingDelivery?.action === "resume";
    const ringTest = isRingOnlyTest(pendingDelivery);
    const specialAdventureCall = isSpecialAdventureCall(pendingDelivery);
    app.append(sectionHeading("phone", "Incoming BooMyers Call", "A local Home Assistant call presentation."));
    const panel = node("section", "surface-card incoming-call-panel");
    const phoneMark = node("span", "incoming-call-mark");
    if (ringTest || specialAdventureCall) {
      const emblem = node("img", "incoming-call-emblem");
      emblem.src = "special-call-emblem.png";
      emblem.alt = "BooMyers crest";
      phoneMark.append(emblem);
    } else {
      phoneMark.append(svgIcon("phone", 40));
    }
    const callDetails = [
      phoneMark,
      node("p", "eyebrow", ringTest ? "Ring and screen test" : specialAdventureCall ? "Special call" : resuming ? "Paused adventure" : "Prepared adventure"),
      node("h2", "incoming-call-title", ringTest ? "A test call is waiting" : specialAdventureCall ? "A special call is waiting" : resuming ? "Your adventure is waiting to resume" : "A mystery is waiting"),
      node(
        "p",
        "body-copy",
        ringTest
          ? "Answer to check this screen. No story audio will play."
          : specialAdventureCall
          ? "Answer to begin the prepared call. Declining leaves it unstarted."
          : resuming
          ? "Answer to return to your saved local adventure. Declining leaves it paused."
          : "Answer to open the existing local player. Declining does not start the adventure.",
      ),
      statusRow("Destination", "Home Assistant visual player"),
      statusRow("Delivery", deliveryStatusText(
        pendingDelivery?.status,
        pendingDelivery?.destination,
      )),
    ];
    if (pendingDelivery?.mobile_notification_request_status) {
      callDetails.push(statusRow(
        "Mobile notification request",
        ["home_assistant_webhook_accepted", "home_assistant_service_accepted"].includes(pendingDelivery.mobile_notification_request_status)
          ? "Home Assistant accepted the request; device receipt and opening are unconfirmed."
          : pendingDelivery.mobile_notification_request_status === "failed"
            ? "Home Assistant did not accept the notification request."
            : pendingDelivery.mobile_notification_request_status === "uncertain"
              ? "The request outcome is unknown. Check the phone before trying again."
            : "Requesting the configured owner's device.",
      ));
    }
    if (ringTest && pendingDelivery?.special_wake_screen_status
      && pendingDelivery.special_wake_screen_status !== "not_requested") {
      callDetails.push(statusRow(
        "Screen wake",
        pendingDelivery.special_wake_screen_status === "accepted"
          ? "Home Assistant accepted the request; screen wake is not confirmed."
          : "Screen wake was not confirmed. What to do next: Open the notification on the phone.",
      ));
    }
    callDetails.push(node(
        "p",
        "ringtone-status",
        ringtoneMessage || "Local ringtone is off. Use the on-screen controls.",
    ));
    panel.append(...callDetails);
    const actions = node("div", "incoming-call-actions");
    const decline = button("DECLINE", "button-danger", declineIncomingDelivery, {
      disabled: busy || pendingDelivery?.status !== "visual_pending",
    });
    const answer = button("ANSWER", "button-positive", answerIncomingDelivery, {
      disabled: busy || !answerRecoverable,
    });
    prependIcon(decline, "phoneOff", 20);
    prependIcon(answer, "phone", 20);
    actions.append(decline, answer);
    panel.append(actions);
    const cancel = button("Cancel and return", "button-quiet button-wide", declineIncomingDelivery, {
      disabled: busy || pendingDelivery?.status !== "visual_pending",
    });
    panel.append(cancel);
    if (pendingDelivery?.status !== "visual_pending") {
      panel.append(
        node("p", "delivery-warning", `${deliveryStatusText(pendingDelivery?.status, pendingDelivery?.destination)} No adventure started.`),
        button("Return to Adventure Library", "button-quiet button-wide", () => goto("library")),
      );
    }
    app.append(panel);
  }

  function deliveryStatusText(status, destination) {
    if (["origination_requested", "ringing"].includes(status)) {
      const target = destination === "linphone"
        ? "your mobile endpoint"
        : destination === "physical_telephone"
          ? "the physical telephone"
          : "the selected destination";
      return `Calling ${target}; a ring has not been confirmed.`;
    }
    return ({
      incoming_call: "Incoming call presentation is ready.",
      visual_pending: "Awaiting answer.",
      answer_claimed: "Answer is being confirmed.",
      answer_claim_released: "Awaiting answer.",
      queued: "Saved; delivery has not been dispatched.",
      audio_prepared: "Recording ready.",
      ready_webhook_dispatching: "Sending the request to Home Assistant.",
      ready_webhook_accepted: "Home Assistant accepted the request; ringing is not confirmed.",
      origination_claimed: "Preparing the selected call.",
      answered: "The endpoint answered; playback has not yet been confirmed.",
      playback_started: "Prepared audio playback started.",
      playback_completed: "The transport completed playback; this does not prove a person heard it.",
      playback_failed: "Prepared audio playback failed.",
      playback_interrupted: "The call ended before prepared playback completed.",
      busy: "The selected endpoint reported busy.",
      unanswered: "The selected endpoint did not answer.",
      declined: "The selected endpoint declined the call.",
      unavailable: "The selected endpoint is unreachable.",
      unregistered: "The selected SIP endpoint is not registered.",
      unreachable: "The selected endpoint cannot be reached.",
      origination_failed: "Asterisk could not start the call.",
      ready_webhook_failed: "Home Assistant did not accept the delivery request.",
      audio_preparation_failed: "The local recording could not be prepared for this delivery.",
      cancelled: "Call declined or cancelled. No new adventure was started.",
      expired: "This incoming call expired. No new adventure was started.",
    })[status] || "Delivery status is unavailable; export a support report for details.";
  }

  function initiationTypeText(source) {
    return ({
      telephone_originated: "Started by the physical telephone",
      linphone_originated: "Started by Linphone",
      dashboard_originated: "Started from the dashboard",
      scheduled_authorized: "Scheduled delivery (disabled)",
    })[source] || "Initiation source unavailable";
  }

  async function startTransportOnDestination(destination) {
    try {
      await loadState();
      if (state.active_adventure?.status === "active") {
        const paused = await performAction("pause");
        if (!paused) return;
      }
      if (state.active_adventure?.status !== "paused") {
        notify("There is no safely paused adventure to switch. Its current state is unchanged.", "error", true);
        return;
      }
      await requestDelivery(destination, "resume");
    } catch (error) {
      notify(`The transport switch could not start: ${error.message}`, "error", true);
    }
  }

  async function openAlternativeDestinations() {
    try {
      await loadState();
      if (state.active_adventure?.status === "active") {
        const paused = await performAction("pause");
        if (!paused) return;
      }
      if (state.active_adventure?.status !== "paused") {
        notify("A transport switch requires a safely paused adventure.", "warning", true);
        return;
      }
      openDestinationDialog("resume", {}, "Choose another destination");
    } catch (error) {
      notify(`The saved adventure could not be refreshed: ${error.message}`, "error", true);
    }
  }

  async function cancelCurrentDelivery() {
    if (busy || !pendingDelivery) return;
    busy = true;
    stopRingtone();
    try {
      const result = await api("api/boomyers/deliveries/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          delivery_id: pendingDelivery.delivery_id,
          attempt_id: pendingDelivery.attempt_id,
        }),
      });
      pendingDelivery = result.delivery;
      updateApplicationState(result.state);
      notify(result.message, result.delivery.call_may_still_ring ? "warning" : "success", true);
      render();
    } catch (error) {
      notify(`${error.message} The delivery state was not assumed cancelled.`, "error", true);
    } finally {
      busy = false;
      render();
    }
  }

  async function changeSilentTestMode(enabled) {
    const result = await api("api/boomyers/silent-test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enabled,
        expected_enabled: state?.silent_test_mode === true,
      }),
    });
    updateApplicationState(result.state);
    notify(
      enabled
        ? "Silent Test Mode is active. Telephone delivery and browser ringing are blocked."
        : "Silent Test Mode is off. Normal delivery behavior is restored.",
      "success",
      true,
    );
    render();
  }

  function confirmSilentTestMode(enabled) {
    confirmAction({
      icon: enabled ? "warning" : "check",
      title: enabled ? "Enable Silent Test Mode?" : "Leave Silent Test Mode?",
      message: enabled
        ? "This blocks telephone origination and audible prepared playback. Only the verified deterministic non-spoiler fixture can be opened in the visual player. If owner-device notifications are configured, test alerts use the separate Silent Test channel, which must be silent in Android settings."
        : "Pending test calls will be cancelled. Normal delivery behavior will resume; Android notification sound remains controlled by Companion App and Android settings.",
      confirm: enabled ? "Enable Silent Test Mode" : "Leave Silent Test Mode",
      destructive: enabled,
      onConfirm: () => changeSilentTestMode(enabled),
    });
  }

  function startSilentTestDelivery() {
    const fixture = state?.silent_test_fixture;
    if (!state?.silent_test_mode || !fixture || busy) return;
    void requestDelivery(
      "home_assistant",
      "start",
      {
        adventure_id: fixture.adventure_id,
        revision: fixture.revision,
        allow_replay: false,
      },
    );
  }

  function renderDelivery() {
    const destination = state?.delivery_destinations?.[pendingDelivery?.destination];
    const soundcheck = pendingDelivery?.purpose === "christmas_soundcheck";
    const title = soundcheck
      ? "Spoiler-Free Operator Soundcheck"
      : destination?.title || "Telephone delivery";
    app.append(sectionHeading(
      "phone",
      title,
      soundcheck
        ? "Generic local test audio only; no Christmas package content is sent."
        : "Delivery status and explicit recovery controls.",
    ));
    const panel = card(soundcheck ? "Soundcheck delivery" : "Current delivery", null);
    if (state?.delivery_simulation === true) {
      panel.append(node(
        "p",
        "delivery-warning",
        "SIMULATED PREVIEW: no SIP request, telephone call, or endpoint registration is real.",
      ));
    }
    panel.append(
      statusRow("Destination", title),
      statusRow("Endpoint availability", deliveryAvailability === "unknown"
        ? "Unknown — this endpoint is not monitored"
        : deliveryAvailability),
      statusRow("Initiation", initiationTypeText(
        pendingDelivery?.initiation_type || "dashboard_originated",
      )),
      statusRow("Delivery state", deliveryStatusText(
        pendingDelivery?.status,
        pendingDelivery?.destination,
      )),
      node("p", "body-copy delivery-status-copy", deliveryStatusText(
        pendingDelivery?.status,
        pendingDelivery?.destination,
      )),
    );
    if (pendingDelivery?.call_may_still_ring) {
      panel.append(node("p", "delivery-warning", "Cancellation prevents playback authorization but cannot retract a call already accepted by Asterisk."));
    }
    if (pendingDelivery?.failure_condition) {
      panel.append(node("p", "delivery-warning", `Failure: ${pendingDelivery.failure_condition}`));
    }
    if (soundcheck) {
      panel.append(node(
        "p",
        "muted-copy",
        pendingDelivery?.status === "playback_completed"
          ? "The endpoint reported completed playback. The exact selected revision is marked rehearsed; no adventure was started."
          : "Readiness remains unchanged until the endpoint reports playback_completed. Uncertain attempts are never redialed automatically.",
      ));
    } else if (pendingDelivery?.status === "playback_completed") {
      panel.append(node("p", "muted-copy", "No Home Assistant call was played automatically; the shared gameplay state is preserved."));
    }
    const activeStatus = pendingDelivery?.status;
    if (!isDeliveryTerminal(activeStatus)) {
      panel.append(button("Cancel delivery", "button-danger button-wide", cancelCurrentDelivery, {
        disabled: busy || activeStatus === "playback_started",
      }));
      panel.append(node("p", "muted-copy", "No alternate destination is called automatically. Cancel first if the outcome is uncertain."));
    } else {
      panel.append(
        button("Choose another destination", "button-primary button-wide", openAlternativeDestinations, {
          disabled: busy || !["active", "paused"].includes(state?.active_adventure?.status),
        }),
        button("Try this destination again", "button-secondary button-wide", () => {
          void startTransportOnDestination(pendingDelivery.destination);
        }, {
          disabled: busy || !["active", "paused"].includes(state?.active_adventure?.status),
        }),
        button("Open Home Assistant Player", "button-quiet button-wide", () => goto("player"), {
          disabled: !state?.active_adventure,
        }),
      );
    }
    panel.append(button("Export delivery report", "button-quiet button-wide", exportSupportReport));
    app.append(panel);
  }

  function renderPlayer() {
    const adventure = state?.active_adventure;
    if (!adventure || !["active", "paused", "completed", "failed", "abandoned"].includes(adventure.status)) {
      const empty = node("section", "empty-state");
      empty.append(
        node("h2", "", "No adventure is open"),
        node("p", "", "Choose a ready prepared adventure from the library to begin."),
        button("Open Adventure Library", "button-primary", () => goto("library")),
      );
      app.append(sectionHeading("phone", "The Telephone", "The dedicated mobile adventure player."), empty);
      return;
    }
    app.append(sectionHeading("phone", "BooMyers Mystery Phone", "Prepared adventure player."));
    const playerLocked = Boolean(
      adventure.pending_action || state.transport === "physical_in_flight",
    );
    const player = node("div", "player-shell");
    const statusCard = node("section", "surface-card player-status-card");
    statusCard.append(
      node("h2", "player-title", adventure.title),
      node("p", "player-theme", `${adventure.theme} · Difficulty ${adventure.difficulty || "fixed"}`),
      node("p", "player-interaction", playerStatusLabel(adventure.status)),
    );
    player.append(statusCard);

    const lives = node("section", "surface-card lives-panel");
    const hearts = node("span", "life-icons");
    const remaining = Number.isInteger(adventure.lives_left)
      ? Math.max(0, Math.min(5, adventure.lives_left))
      : 0;
    hearts.setAttribute("role", "img");
    hearts.setAttribute("aria-label", `Lives: ${remaining} of 5`);
    for (let index = 0; index < 5; index += 1) {
      const heart = svgIcon("heart", 28, index < remaining ? "life-heart" : "life-heart life-lost");
      hearts.append(heart);
    }
    lives.append(hearts, node("span", "life-count", `LIVES: ${remaining} OF 5`));
    player.append(lives);

    const audioPanel = node("section", "surface-card audio-panel");
    const silentAudio = state.silent_test_mode === true;
    const transmissionHeading = node("h3", "transmission-heading");
    transmissionHeading.append(svgIcon("radio", 20), document.createTextNode("Live Transmission"));
    const audioStatus = node(
      "p",
      "transmission-status",
      silentAudio
        ? "Silent Test Mode is active. The local recording is suppressed; puzzle controls remain available."
        : playbackMessage || state.current_audio_status || "Recording ready",
    );
    audioStatus.id = "transmission-status";
    const playButton = node("button", "playback-button");
    playButton.type = "button";
    playButton.id = "playback-toggle";
    playButton.append(svgIcon(audio.paused ? "play" : "pause", 30));
    playButton.setAttribute(
      "aria-label",
      silentAudio
        ? "Local recording suppressed in Silent Test Mode"
        : audio.paused ? "Play local recording" : "Pause local recording",
    );
    playButton.disabled = silentAudio || playerLocked || (!state.current_audio_url && !currentAudioUrl);
    playButton.addEventListener("click", async () => {
      if (audio.paused) {
        try {
          if (audio.ended) {
            audio.currentTime = 0;
            playbackSeeked = false;
          }
          if (audio.ended) playbackSeeked = false;
          await audio.play();
        } catch (error) {
          playbackErrorMessage =
            error.name === "NotAllowedError"
              ? "Playback needs a user gesture. Tap Play again to continue."
              : "The browser could not play this local recording. Your adventure is preserved; use Replay Scene.";
          audioStatus.textContent = "Tap to continue";
          document.getElementById("playback-error").textContent = playbackErrorMessage;
          notify("The browser did not start local playback. Your adventure is safe.", "error", true);
        }
      } else {
        audio.dataset.userPause = "true";
        audio.pause();
      }
    });
    const position = node("div", "playback-position");
    position.hidden = true;
    position.append(node("span", "", "0:00"));
    position.lastChild.id = "playback-elapsed";
    const slider = node("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = "1000";
    slider.value = "0";
    slider.disabled = true;
    slider.id = "playback-position";
    slider.setAttribute("aria-label", "Current recording position");
    slider.addEventListener("input", () => {
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
        playbackSeeked = true;
        audio.currentTime = (Number(slider.value) / 1000) * audio.duration;
      }
    });
    position.append(slider);
    const duration = node("span", "", "0:00");
    duration.id = "playback-total";
    position.append(duration);
    const playbackError = node("p", "playback-error");
    playbackError.textContent = playbackErrorMessage;
    playbackError.id = "playback-error";
    playbackError.setAttribute("role", "status");
    audioPanel.append(transmissionHeading, audioStatus, playButton, position, playbackError);
    player.append(audioPanel);

    const answer = button(
      "ENTER ANSWER",
      "button-primary button-wide answer-entry",
      () => goto("keypad"),
      { disabled: adventure.status !== "active" || playerLocked },
    );
    prependIcon(answer, "keypad", 22);
    answer.dataset.gameAction = "answer";
    player.append(answer);

    const actions = node("div", "game-action-grid");
    const hint = button("REQUEST HINT", "button-secondary", () => performAction("hint"), {
      disabled: adventure.status !== "active" || playerLocked,
    });
    prependIcon(hint, "bulb", 22);
    hint.dataset.gameAction = "hint";
    const replay = button("REPLAY SCENE", "button-secondary", () => performAction("replay"), {
      disabled: adventure.status !== "active" || playerLocked,
    });
    prependIcon(replay, "replay", 22);
    replay.dataset.gameAction = "replay";
    const unlockedHints = Number.isInteger(adventure.hints_used_on_stage)
      ? Math.max(0, Math.min(3, adventure.hints_used_on_stage))
      : 0;
    const replayHint = button("REPLAY HINT", "button-secondary", () => {
      if (unlockedHints === 1) {
        void performAction("replay_hint", { hint_number: 1 });
        return;
      }
      const choices = Array.from({ length: unlockedHints }, (_, index) => ({
        value: index + 1,
        label: `Hint ${index + 1}`,
      }));
      choices.push({
        value: "all",
        label: "Play All Unlocked Hints",
        meta: "In order",
      });
      chooseOne(
        "Replay an Unlocked Hint",
        choices,
        null,
        (hintNumber) => {
          void performAction("replay_hint", { hint_number: hintNumber });
        },
        "bulb",
      );
    }, {
      disabled: adventure.status !== "active" || playerLocked || unlockedHints === 0,
    });
    prependIcon(replayHint, "bulb", 22);
    replayHint.dataset.gameAction = "replay_hint";
    const pauseResume = adventure.status === "paused"
      ? button("Resume Adventure", "button-positive", () => performAction("resume"), {
        disabled: playerLocked,
      })
      : button("PAUSE ADVENTURE", "button-secondary", () => performAction("pause"), {
        disabled: adventure.status !== "active" || playerLocked,
      });
    if (adventure.status === "paused") pauseResume.textContent = "RESUME ADVENTURE";
    prependIcon(pauseResume, adventure.status === "paused" ? "play" : "pause", 22);
    pauseResume.dataset.gameAction = adventure.status === "paused" ? "resume" : "pause";
    const end = button("END ADVENTURE", "button-danger", () => confirmEndAdventure(() => performAction("end", {}, { throwOnError: true })), {
      disabled: !adventure.can_end || playerLocked,
    });
    prependIcon(end, "phoneOff", 22);
    end.dataset.gameAction = "end";
    actions.append(hint, replay, replayHint, pauseResume, end);
    player.append(actions);

    if (state.transport_message) {
      const transportNote = node("section", "surface-card");
      transportNote.append(node("p", "body-copy", state.transport_message));
      player.append(transportNote);
    }
    app.append(player);
    setAudioSource(state.current_audio_url);
    updatePlaybackPosition();
    window.requestAnimationFrame(updatePlaybackPosition);
  }

  function playerStatusLabel(status) {
    return ({
      active: "Adventure in progress",
      paused: "Adventure paused safely",
      completed: "Adventure complete",
      failed: "Adventure ended after all lives were used",
      abandoned: "Adventure deliberately abandoned",
    })[status] || "Adventure state";
  }

  function appendTelephoneLetters(control, key, ariaLabel) {
    const letters = {
      "2": "ABC",
      "3": "DEF",
      "4": "GHI",
      "5": "JKL",
      "6": "MNO",
      "7": "PQRS",
      "8": "TUV",
      "9": "WXYZ",
    }[key] || "";
    control.replaceChildren(
      node("span", "keypad-digit", key),
      node(
        "span",
        letters ? "keypad-letters" : "keypad-letter-spacer",
        letters || "\u00a0",
      ),
    );
    control.setAttribute("aria-label", ariaLabel);
  }

  function renderAnswerKeypad() {
    app.replaceChildren();
    const adventure = state?.active_adventure;
    if (!adventure || adventure.status !== "active") {
      const info = node("section", "empty-state");
      info.append(
        node("h2", "", "Answer entry is unavailable"),
        node("p", "", "Resume an active adventure before entering an answer."),
        button("Back to Adventure", "button-primary", () => goto("player")),
      );
      app.append(sectionHeading("keypad", "Enter Answer", "Four digits are evaluated only after Submit."), info);
      return;
    }
    const submissionLocked = Boolean(
      adventure.pending_action || state.transport === "physical_in_flight",
    );
    app.append(sectionHeading("keypad", "Enter Answer", "Use the telephone-style keypad. Nothing is evaluated until you submit."));
    const panel = node("section", "surface-card keypad-shell");
    panel.append(node("p", "eyebrow", "Current adventure"));
    panel.append(node("p", "body-copy", adventure.title));
    const back = button("Back to Adventure", "button-quiet button-wide", () => goto("player"));
    prependIcon(back, "chevronLeft", 18);
    panel.append(back);
    const display = node("div", `answer-display ${keypadDraft ? "" : "answer-placeholder"}`, keypadDraft || "----");
    display.setAttribute("aria-live", "polite");
    display.setAttribute("aria-label", keypadDraft ? `Entered digits ${keypadDraft}` : "No digits entered");
    panel.append(display);
    const grid = node("div", "keypad-grid");
    for (const key of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"]) {
      const supported = /^\d$/.test(key);
      const control = button(key, "keypad-key", () => {
        if (!supported || keypadDraft.length >= 4) return;
        keypadDraft += key;
        renderAnswerKeypad();
      }, { disabled: !supported || keypadDraft.length >= 4 || submissionLocked });
      appendTelephoneLetters(
        control,
        key,
        supported
          ? `Enter ${key}${({
            "2": ", ABC", "3": ", DEF", "4": ", GHI", "5": ", JKL",
            "6": ", MNO", "7": ", PQRS", "8": ", TUV", "9": ", WXYZ",
          })[key] || ""}`
          : `${key === "*" ? "Star" : "Hash"} not used for puzzle answers`,
      );
      grid.append(control);
    }
    panel.append(grid);
    const edit = node("div", "keypad-edit-actions");
    edit.append(
      button("Delete", "button-secondary", () => {
        keypadDraft = keypadDraft.slice(0, -1);
        renderAnswerKeypad();
      }, { disabled: keypadDraft.length === 0 }),
      button("Clear", "button-quiet", () => {
        keypadDraft = "";
        renderAnswerKeypad();
      }, { disabled: keypadDraft.length === 0 }),
    );
    prependIcon(edit.children[0], "delete", 20);
    prependIcon(edit.children[1], "close", 20);
    panel.append(edit);
    const submit = button("Submit Answer", "button-primary keypad-submit", () => {
      if (!/^\d{4}$/.test(keypadDraft) || busy) return;
      const answerValue = keypadDraft;
      performAction("answer", { answer: answerValue }).catch(() => {
        if (currentPage === "player") keypadDraft = answerValue;
      });
      prependIcon(submit, "check", 20);
    }, { disabled: !/^\d{4}$/.test(keypadDraft) || busy || submissionLocked });
    submit.dataset.gameAction = "answer";
    panel.append(submit);
    panel.append(node("p", "keypad-note", submissionLocked
      ? "The answer is preserved. Wait for the current transport or transaction to finish before submitting."
      : "Leading zeroes are preserved. Editing and returning do not use a life."));
    app.append(panel);
  }

  async function submitDirectDialCode() {
    if (busy || !/^\d{4}$/.test(directDialDraft)) return;
    busy = true;
    notify("Checking the local test code…", "processing", true);
    const control = document.getElementById("direct-dial-submit");
    const wasDisabled = control?.disabled ?? false;
    if (control) {
      control.disabled = true;
      control.setAttribute("aria-busy", "true");
    }
    try {
      if (!state) await loadState();
      if (!directDialActionId) directDialActionId = createActionId();
      const result = await api("api/boomyers/test-dial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: directDialDraft,
          action_id: directDialActionId,
          state_version: state.state_version,
        }),
      });
      updateApplicationState(result.state);
      setAudioSource(result.audio_url || state.current_audio_url);
      directDialDraft = "";
      directDialActionId = "";
      directDialRecoveryRequired = false;
      selectedAdventure = state.active_adventure || null;
      currentPage = "player";
      window.history.pushState({ page: currentPage }, "", `#${currentPage}`);
      clearProcessingToast();
      render();
    } catch (error) {
      if (error.code === "stale_action") {
        directDialActionId = "";
        directDialRecoveryRequired = false;
        try {
          state = await loadState();
        } catch {
          // Keep the draft and surface the original stale-action outcome.
        }
      } else if (!error.status || error.status >= 500) {
        directDialRecoveryRequired = true;
      } else {
        directDialActionId = "";
        directDialRecoveryRequired = false;
      }
      notify(formatErrorForDisplay(error), "error", true);
    } finally {
      busy = false;
      if (control?.isConnected) {
        control.disabled = wasDisabled;
        control.removeAttribute("aria-busy");
      }
      if (currentPage === "dial-keypad") renderDirectDialKeypad();
    }
  }

  function renderDirectDialKeypad() {
    app.replaceChildren(sectionHeading(
      "keypad",
      "Direct Dial Code",
      "Enter a safe local theme and difficulty code. No telephone call is placed.",
    ));
    const active = state?.active_adventure;
    if (["active", "paused"].includes(active?.status)) {
      const message = node("section", "empty-state");
      message.append(
        node("h2", "", "An adventure is in progress"),
        node("p", "", "Direct test dialling is unavailable while an adventure is active or paused. Return to the Mobile Player without changing its state."),
        button(
          "Return to Mobile Player",
          "button-primary",
          () => goto("player"),
        ),
      );
      app.append(message);
      return;
    }

    const panel = node("section", "surface-card telephone-keypad");
    panel.append(node("p", "eyebrow", "Local brass keypad"));
    const back = button("Back to Telephone", "button-quiet button-wide", () => goto("telephone"));
    prependIcon(back, "chevronLeft", 18);
    panel.append(back);
    const display = node(
      "div",
      `answer-display telephone-code-display ${directDialDraft ? "" : "answer-placeholder"}`,
      directDialDraft || "----",
    );
    display.setAttribute("aria-live", "polite");
    display.setAttribute(
      "aria-label",
      directDialDraft ? `Entered dial code ${directDialDraft}` : "No dial code entered",
    );
    panel.append(display);

    const grid = node("div", "keypad-grid telephone-grid");
    grid.setAttribute("aria-label", "Direct dial code keypad");
    for (const key of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"]) {
      const supported = /^\d$/.test(key);
      const control = button(key, "keypad-key", () => {
        if (!supported || directDialRecoveryRequired || directDialDraft.length >= 4) return;
        directDialDraft += key;
        directDialActionId = "";
        renderDirectDialKeypad();
      }, {
        disabled: !supported || directDialDraft.length >= 4 || directDialRecoveryRequired || busy,
      });
      appendTelephoneLetters(
        control,
        key,
        supported
          ? `Enter ${key}${({
            "2": ", ABC", "3": ", DEF", "4": ", GHI", "5": ", JKL",
            "6": ", MNO", "7": ", PQRS", "8": ", TUV", "9": ", WXYZ",
          })[key] || ""}`
          : `${key === "*" ? "Star" : "Hash"} not used for test codes`,
      );
      grid.append(control);
    }
    panel.append(grid);

    const edit = node("div", "keypad-edit-actions");
    edit.append(
      button("Backspace", "button-secondary", () => {
        directDialDraft = directDialDraft.slice(0, -1);
        directDialActionId = "";
        renderDirectDialKeypad();
      }, { disabled: directDialDraft.length === 0 || directDialRecoveryRequired || busy }),
      button("Clear", "button-quiet", () => {
        directDialDraft = "";
        directDialActionId = "";
        renderDirectDialKeypad();
      }, { disabled: directDialDraft.length === 0 || directDialRecoveryRequired || busy }),
    );
    prependIcon(edit.children[0], "delete", 20);
    prependIcon(edit.children[1], "close", 20);
    panel.append(edit);
    const dialButton = button(
      directDialRecoveryRequired ? "Retry Same Code" : "Dial Code",
      "button-primary keypad-submit",
      submitDirectDialCode,
      {
        id: "direct-dial-submit",
        disabled: !/^\d{4}$/.test(directDialDraft) || busy,
      },
    );
    prependIcon(dialButton, "phone", 20);
    panel.append(dialButton);
    panel.append(node(
      "p",
      "keypad-note",
      directDialRecoveryRequired
        ? "The first request may still be recovering. Retry the same code to safely resolve it."
        : "Only server-approved non-destructive test codes are accepted. Star and hash are not used.",
    ));
    app.append(panel);
  }

  function renderTelephone() {
    app.replaceChildren();
    app.append(sectionHeading("phone", "The Telephone", "Your saved adventure and available transports."));
    const active = state.active_adventure;
    const hasAdventure = active && ["active", "paused", "completed", "failed", "abandoned"].includes(active.status);
    const panel = card(hasAdventure ? "Current adventure" : "Ready when you are", null);
    if (hasAdventure) {
      panel.append(
        statusRow("Adventure", active.title),
        statusRow("Status", playerStatusLabel(active.status)),
        statusRow("Lives remaining", `${active.lives_left} of ${active.maximum_lives}`),
        button("Open Mobile Player", "button-primary button-wide", () => goto("player")),
      );
    } else {
      panel.append(
        node("p", "body-copy", "Choose a prepared adventure to begin on this mobile device. Your game uses the same pinned revision and transactional rules as the physical telephone."),
        button("Browse Adventure Library", "button-primary button-wide", () => goto("library")),
      );
    }
    panel.append(button(
      "Open Direct Dial Keypad",
      "button-secondary button-wide",
      () => goto("dial-keypad"),
    ));
    app.append(panel);
    const transports = card("Independent delivery methods", null);
    transports.append(
      node(
        "p",
        "muted-copy",
        state.delivery_simulation
          ? "Home Assistant playback is local and independent. Telephone availability labels below are simulations, not real endpoint observations."
          : "Home Assistant playback is local and does not depend on either SIP endpoint. Telephone reachability remains unknown unless an endpoint reports an outcome.",
      ),
    );
    for (const destination of Object.values(state.delivery_destinations || {})) {
      transports.append(
        statusRow(destination.title, destinationStatus(destination),
          destination.availability === "unknown" ? "state-warning" : destination.enabled ? "state-positive" : "state-warning"),
      );
    }
    if (active?.status === "paused") {
      transports.append(button(
        "Choose destination to resume",
        "button-primary button-wide",
        () => openDestinationDialog("resume", {}, "Resume Adventure"),
      ));
    }
    app.append(transports);
  }

  function renderSoundArchive() {
    app.append(sectionHeading("waveform", "The Sound Archive", "Manage the existing local audio catalogue."));
    const intro = card("Local audio management", null);
    intro.append(node(
      "p",
      "body-copy",
      "Browse, audition, organize and validate local recordings and library bundles. Adventure playback uses reviewed local audio and does not start paid preparation.",
    ));
    const open = node("a", "navigation-tile archive-management-tile");
    open.href = "sound-archive/";
    open.append(
      tileIcon("waveform"),
      node("span", "tile-title", "OPEN AUDIO MANAGEMENT"),
      node("span", "tile-subtitle", "Browse and validate local recordings."),
    );
    intro.append(open);
    app.append(intro);
    app.append(node(
      "p",
      "availability-note",
      "Authored-script batch planning and production controls are available in the Production Office. Normal gameplay remains prepared-only and offline.",
    ));
    app.append(button(
      "Open Production Office",
      "button-secondary button-wide",
      () => goto("production"),
    ));
  }

  function renderArchives() {
    app.append(sectionHeading("archive", "The Archives", "Management tools, kept separate from everyday play."));
    const grid = node("div", "management-grid");
    const items = [
      ["sound-archive", "The Sound Archive", "Browse local recordings.", "waveform"],
      ["production", "The Production Office", "Import prepared adventures and review reports.", "package"],
      ["control-room", "The Control Room", "System status and support diagnostics.", "settings"],
    ];
    for (const [page, title, subtitle, iconName] of items) {
      const tile = button("", "navigation-tile", () => goto(page));
      tile.append(tileIcon(iconName), node("span", "tile-title", title), node("span", "tile-subtitle", subtitle));
      grid.append(tile);
    }
    app.append(grid);
  }

  function renderProduction() {
    preloadShowrunnerBrief();
    const reviewViewState = {
      phraseOpen: app.querySelector('[data-review-drawer="phrases"]')?.open === true,
      sfxOpen: app.querySelector('[data-review-drawer="sfx"]')?.open === true,
      scrollX: window.scrollX,
      scrollY: window.scrollY,
    };
    app.replaceChildren();
    app.append(sectionHeading("package", "The Production Office", "Make story recordings and manage prepared story packages."));
    renderBatchProduction();
    renderReusableVoicePhraseCard();
    renderSoundEffectsCard();

    const tools = node("details", "production-drawer production-tools-drawer");
    tools.append(node("summary", "", "More Tools & Exports"));
    const historyExport = card("Adventure & Puzzle History", null);
    historyExport.append(
      node(
        "p",
        "body-copy",
        "Download spoiler-free adventure and puzzle-style history. Answers, hints, proofs, and story text are never included.",
      ),
      reportActionRow(
        downloadLink(
          "Export Adventure & Puzzle History (JSON)",
          "api/prepared-adventures/history-export.json",
          "boomyers-adventure-puzzle-history.json",
        ),
        "api/prepared-adventures/history-export.json",
        "Adventure & Puzzle History",
        { viewLabel: "View / Copy History", viewReport: viewHistoryLedger },
      ),
    );
    const briefActions = node("div", "report-actions");
    briefActions.append(
      button(
        "Copy Showrunner Brief",
        "button-primary button-wide",
        () => {
          if (
            showrunnerBriefCache !== null
            && copyTextSynchronously(showrunnerBriefCache)
          ) {
            showCopySuccessToast("Showrunner Brief copied.");
            return;
          }
          void showShowrunnerBrief(true);
        },
      ),
      button(
        "View / Copy Brief",
        "button-secondary button-wide",
        () => { void showShowrunnerBrief(false); },
      ),
    );
    historyExport.append(briefActions);
    tools.append(historyExport);

    const importCard = card("Import Story Package", null);
    importCard.append(node(
      "p",
      "body-copy",
      "Choose one or more complete story packages. Each package is checked separately. Select up to eight ZIP files, with a combined limit of 512 MiB.",
    ));
    const picker = node("input");
    picker.type = "file";
    picker.multiple = true;
    picker.accept = ".zip,application/zip,application/x-zip-compressed";
    picker.disabled = busy;
    picker.className = "production-file-input";
    picker.setAttribute("aria-label", "Choose story package ZIP files");
    const pickerControl = node("div", "production-file-picker");
    pickerControl.append(
      button(
        "Choose story package files",
        "button-secondary",
        () => picker.click(),
        { disabled: busy },
      ),
      node(
        "span",
        "selected-file-name",
        selectedPackages.length
          ? `${selectedPackages.length} file${selectedPackages.length === 1 ? "" : "s"} selected`
          : "No files selected",
      ),
      picker,
    );
    picker.addEventListener("change", () => {
      selectedPackages = Array.from(picker.files || []).map((file) => ({ file, key: createActionId() }));
      renderProduction();
    });
    importCard.append(pickerControl);
    const list = node("ul", "selected-files");
    list.setAttribute("aria-label", "Selected package files");
    for (const selected of selectedPackages) {
      const row = node("li");
      row.append(node("span", "selected-file-name", `${selected.file.name} · ${formatBytes(selected.file.size)}`));
      row.append(button("Remove", "button-quiet", () => {
        selectedPackages = selectedPackages.filter((item) => item.key !== selected.key);
        renderProduction();
      }, { disabled: busy }));
      list.append(row);
    }
    if (selectedPackages.length) {
      importCard.append(node("p", "eyebrow", `${selectedPackages.length} package${selectedPackages.length === 1 ? "" : "s"} selected`), list);
    }
    const importButton = button(
      busy ? "Checking packages…" : "Import Story Package",
      "button-primary button-wide",
      importSelectedPackages,
      { disabled: busy || selectedPackages.length === 0 },
    );
    prependIcon(importButton, "upload", 20);
    importCard.append(importButton);
    const results = node("div", "import-results");
    results.id = "import-results";
    importCard.append(results);
    if (importReportAvailable) {
      const reportButton = button("Download Import Report", "button-secondary button-wide", () => {
        downloadFile("api/boomyers/import/report", "prepared-adventure-support-report.txt");
      });
      prependIcon(reportButton, "download", 20);
      importCard.append(reportActionRow(
        reportButton,
        "api/boomyers/import/report",
        "Prepared Adventure Import Report",
      ));
    }
    tools.append(importCard);
    app.append(tools);
    const phraseDrawer = app.querySelector('[data-review-drawer="phrases"]');
    const sfxDrawer = app.querySelector('[data-review-drawer="sfx"]');
    if (phraseDrawer) phraseDrawer.open = reviewViewState.phraseOpen;
    if (sfxDrawer) sfxDrawer.open = reviewViewState.sfxOpen;
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        window.scrollTo(reviewViewState.scrollX, reviewViewState.scrollY);
      });
    } else {
      window.scrollTo(reviewViewState.scrollX, reviewViewState.scrollY);
    }
  }

  function jsonFilePicker(title, accept, selectedFile, disabled, onChange) {
    const picker = node("div", "production-file-picker");
    const input = node("input");
    input.type = "file";
    input.accept = accept;
    input.disabled = disabled;
    input.className = "production-file-input";
    input.setAttribute("aria-label", title);
    const filename = node(
      "span",
      "selected-file-name",
      selectedFile
        ? (selectedFile.name?.trim() || "Selected file (filename unavailable)")
        : "No file selected",
    );
    filename.setAttribute("aria-live", "polite");
    input.addEventListener("change", () => {
      onChange(input.files?.[0] || null);
      renderProduction();
    });
    picker.append(
      button(
        selectedFile ? "Change file" : "Choose file",
        "button-secondary",
        () => input.click(),
        { disabled },
      ),
      filename,
      input,
    );
    return picker;
  }

  function batchJsonPicker(title, accept, selectedFile, onChange) {
    const field = node("div", "field-label");
    field.append(
      node("span", "", title),
      jsonFilePicker(title, accept, selectedFile, batchBusy, onChange),
    );
    return field;
  }

  function voiceReuseModePicker(value, onChange, disabled = false) {
    const field = node("div", "field-label");
    field.append(node("span", "", "Reusable Operator phrases"));
    const segmented = node("div", "segmented-control voice-reuse-choices");
    segmented.setAttribute("role", "group");
    segmented.setAttribute("aria-label", "Reusable phrase mode");
    for (const [mode, label] of [
      ["pre_recorded_only", "Pre-recorded only"],
      ["mix", "Mix (recommended)"],
      ["newly_created_only", "New recordings only"],
    ]) {
      const option = button(label, "segment-button", () => onChange(mode), {
        disabled,
      });
      option.setAttribute("aria-pressed", String(value === mode));
      segmented.append(option);
    }
    field.append(segmented);
    return field;
  }

  function renderBatchProduction() {
    const info = state?.production_office || {};
    const pausedJobSelected = batchJob?.status === "paused";
    const panel = card("Produce a Story", null);
    panel.append(node(
      "p",
      "body-copy",
      "Choose a reviewed story, then add optional music or dialogue files. Checking is free; story playback uses prepared recordings.",
    ));
    panel.append(node("p", "muted-copy voice-quality-note", "Voice quality: 3.8 Flash"));
    panel.append(
      voiceReuseModePicker(
        voiceReuseMode,
        (mode) => {
          voiceReuseMode = mode;
          batchPlan = null;
          batchError = "";
          renderProduction();
        },
        pausedJobSelected,
      ),
      ...(pausedJobSelected
        ? [node(
          "p",
          "muted-copy picker-lock-note",
          "Reusable Operator phrases are locked for this saved job. Check a new story to change this choice.",
        )]
        : []),
    );
    panel.append(
      batchJsonPicker(
        "Story file (adventure.json)",
        ".json,application/json,text/json,text/plain,application/octet-stream",
        batchAdventureFile,
        (file) => {
          batchAdventureFile = file;
          batchPlan = null;
          batchError = "";
        },
      ),
      batchJsonPicker(
        "Music & sound cues file (optional)",
        ".json,application/json,text/json,text/plain,application/octet-stream",
        batchProductionFile,
        (file) => {
          batchProductionFile = file;
          batchPlan = null;
          batchError = "";
        },
      ),
    );
    const scriptDrawer = node("details", "production-drawer optional-production-file-drawer");
    scriptDrawer.append(
      node("summary", "", "Optional extra script file"),
      batchJsonPicker(
        "Separate dialogue script (optional)",
        ".json,application/json,text/json,text/plain,application/octet-stream",
        batchAudioScriptFile,
        (file) => {
          batchAudioScriptFile = file;
          batchPlan = null;
          batchError = "";
        },
      ),
    );
    panel.append(scriptDrawer);
    const planButton = button(
      batchBusy ? "Checking story…" : "Check Story (Free)",
      "button-primary button-wide",
      createBatchPlan,
      { disabled: batchBusy || !batchAdventureFile },
    );
    panel.append(planButton);
    if (batchError) {
      panel.append(node("p", "error-message", formatErrorForDisplay(batchError)));
    }
    if (batchRestoreError) {
      panel.append(
        node(
          "p",
          "error-message",
          formatErrorForDisplay(
            batchRestoreError,
            "Saved production progress is unavailable.",
          ),
        ),
        button("Retry loading saved job", "button-secondary button-wide", () => {
          batchJobsLoaded = false;
          batchRestoreError = "";
          renderProduction();
        }),
      );
    }
    if (batchPlan) {
      panel.append(
        statusRow("Playback events", String(batchPlan.event_count)),
        statusRow("Billable requests", String(batchPlan.request_count)),
        statusRow(
          "Reused from cache",
          String(batchPlan.reusable_phrases?.length || 0),
        ),
      );
      for (const [title, warnings] of [
        ["Variety Advisories", batchPlan.variety_advisories || []],
        [
          "Production JSON Preflight Warnings",
          batchPlan.production_preflight_warnings || [],
        ],
      ]) {
        const group = node("section", "preflight-warning-group");
        group.append(node("h3", "section-heading", title));
        if (warnings.length) {
          const warningList = node("ul", "warning-list");
          for (const warning of warnings) {
            warningList.append(node("li", "body-copy", warning));
          }
          group.append(warningList);
        } else {
          group.append(node("p", "muted-copy", "No advisory warnings."));
        }
        panel.append(group);
      }
    }
    const canStart = batchPlan || batchJob?.status === "paused";
    if (canStart && (
      !batchJob?.job_id
      || batchJob.status === "paused"
      || ["completed", "needs_review", "failed", "billing_uncertain", "cancelled"].includes(batchJob.status)
    )) {
      const modeLabel = node("div", "field-label", "Recording choice");
      const pausedMode = batchJob?.status === "paused";
      const selectedMode = pausedMode ? (batchJob.mode || "mock") : batchMode;
      const mode = node("div", "segmented-control");
      mode.setAttribute("role", "group");
      mode.setAttribute("aria-label", "Recording choice");
      for (const [value, label] of [
        ["offline-assets", "Prepared recordings only"],
        ["execute", "Make new paid recordings"],
      ]) {
        const option = button(label, "segment-button", () => {
          if (pausedMode) return;
          batchMode = value;
          renderProduction();
        }, {
          disabled: (pausedMode && value !== selectedMode)
            || (value === "execute" && info.provider_execution_enabled !== true),
        });
        option.setAttribute("aria-pressed", String(value === selectedMode));
        mode.append(option);
      }
      modeLabel.append(mode);
      const maxRequests = node("input", "form-input");
      maxRequests.type = "number";
      maxRequests.min = "0";
      maxRequests.max = "10000";
      maxRequests.step = "1";
      const resumeBudget = pausedMode
        ? batchResumeRequestBudget(batchJob)
        : null;
      const requiredRequests = pausedMode && selectedMode === "execute"
        ? resumeBudget.minimum
        : batchPlan?.request_count ?? 0;
      const savedRequestLimit = Number(
        batchJob?.max_provider_requests ?? batchJob?.max_requests ?? 0,
      );
      maxRequests.value = String(
        pausedMode && selectedMode === "execute"
          ? Math.max(
            Number.isSafeInteger(savedRequestLimit) ? savedRequestLimit : 0,
            requiredRequests,
          )
          : batchJob?.max_provider_requests
            ?? batchJob?.max_requests
            ?? batchPlan?.request_count
            ?? 0,
      );
      if (pausedMode && selectedMode === "execute") {
        maxRequests.min = String(requiredRequests);
      }
      maxRequests.id = "batch-max-requests";
      maxRequests.setAttribute("aria-label", "Request limit");
      const maxLabel = node("label", "field-label", "Request limit");
      maxLabel.append(maxRequests);
      const resumeLimitNote = pausedMode && selectedMode === "execute"
        ? node(
          "p",
          "muted-copy resume-limit-note",
          `Cumulative job limit: ${resumeBudget.used} already used + ${resumeBudget.remaining} remaining = set at least ${requiredRequests} to finish.`,
        )
        : null;
      const resumeLimitError = pausedMode && selectedMode === "execute"
        ? node("p", "resume-limit-error", "")
        : null;
      if (resumeLimitError) {
        resumeLimitError.hidden = true;
        resumeLimitError.setAttribute("role", "status");
      }
      const approvalLabel = node("label", "checkbox-row");
      const approval = node("input");
      approval.type = "checkbox";
      approval.id = "batch-paid-approval";
      approvalLabel.append(
        approval,
        node("span", "", "I approve the paid recordings shown for this story."),
      );
      if (pausedMode && selectedMode === "mock") {
        panel.append(node(
          "p",
          "muted-copy",
          "This saved offline rehearsal can be resumed safely.",
        ));
      } else {
        panel.append(modeLabel);
      }
      panel.append(approvalLabel, maxLabel);
      if (resumeLimitNote) {
        panel.append(resumeLimitNote, resumeLimitError);
      }
      if (pausedMode) {
        const remaining = batchRemainingWorkText(batchJob);
        if (remaining) {
          panel.append(node(
            "p",
            "availability-note",
            `Before resuming: ${remaining}; ${batchCompletedWorkText(batchJob)}.`,
          ));
        }
      }
      const actionButton = button(
        batchJob?.status === "paused"
          ? "Resume Story Production"
          : "Start Story Production",
        "button-primary button-wide",
        batchJob?.status === "paused" ? resumeBatchJob : startBatchJob,
        {
          disabled: batchBusy || (
            selectedMode === "execute"
            && (
              info.provider_execution_enabled !== true
              || !approval.checked
              || !Number.isInteger(Number(maxRequests.value))
              || Number(maxRequests.value) > 10000
              || Number(maxRequests.value) < requiredRequests
            )
          ),
        },
      );
      const refreshActionState = () => {
        const execute = selectedBatchMode() === "execute";
        const requestLimit = Number(maxRequests.value);
        const validLimit = Number.isInteger(requestLimit)
          && requestLimit <= 10000
          && requestLimit >= requiredRequests;
        if (resumeLimitError) {
          if (requestLimit < requiredRequests || !Number.isInteger(requestLimit)) {
            resumeLimitError.textContent = (
              `Set at least ${requiredRequests} cumulative requests: `
              + `${resumeBudget.used} are already used and `
              + `${resumeBudget.remaining} remain. Resume Production is disabled below this minimum.`
            );
            resumeLimitError.hidden = false;
          } else if (requestLimit > 10000) {
            resumeLimitError.textContent =             "The request limit cannot exceed 10,000.";
            resumeLimitError.hidden = false;
          } else {
            resumeLimitError.textContent = "";
            resumeLimitError.hidden = true;
          }
        }
        actionButton.disabled = batchBusy || (
          execute
          && (
            info.provider_execution_enabled !== true
            || !approval.checked
            || !validLimit
          )
        );
      };
      maxRequests.addEventListener("input", refreshActionState);
      approval.addEventListener("change", refreshActionState);
      refreshActionState();
      panel.append(actionButton);
    }
    if (batchPlan) {
      if (batchPlan.special_event) {
        panel.append(node(
          "p",
          "availability-note",
          "Special-event stories remain inactive until separately approved.",
        ));
      }
      const planDetails = node("details", "production-drawer");
      planDetails.append(
        node("summary", "", "View plan reference"),
        node("p", "muted-copy plan-hash", `Plan reference: ${batchPlan.plan_hash}`),
      );
      panel.append(
        reportActionRow(
          button(
            "Download Plan Report",
            "button-secondary button-wide",
            () => downloadFile(
              `api/batch-production/plans/${batchPlan.plan_hash}/report`,
              `audio-production-plan-${batchPlan.plan_hash.slice(0, 12)}.txt`,
            ),
          ),
          `api/batch-production/plans/${batchPlan.plan_hash}/report`,
          "Production Plan Report",
        ),
        planDetails,
      );
    }
    if (batchJob?.job_id) {
      panel.append(node("h3", "section-heading", "Recent Story Jobs"));
      if (batchRecentJobs.length > 1) {
        const jobChoices = batchRecentJobs.map((job) => ({
          value: job.job_id,
          label: job.adventure_title || job.adventure_id || job.package_id || "Saved story",
          meta: `${job.status || "unknown"} · ${job.completed_items ?? 0} / ${job.total_items ?? 0}`,
        }));
        const selectedChoice = jobChoices.find(
          (choice) => choice.value === batchJob.job_id,
        );
        panel.append(themedSelector(
          "Recent story job",
          selectedChoice
            ? `${selectedChoice.label} · ${selectedChoice.meta}`
            : "",
          () => chooseOne(
            "Recent story job",
            jobChoices,
            batchJob.job_id,
            (jobId) => {
              const selectedJob = batchRecentJobs.find(
                (job) => job.job_id === jobId,
              );
              if (!selectedJob) return;
              clearTimeout(batchPollingTimer);
              batchPollingTimer = null;
              batchJob = selectedJob;
              batchError = "";
              renderProduction();
            },
            "package",
          ),
        ));
      }
      panel.append(
        statusRow("Status", String(batchJob.status || "unknown")),
        statusRow("Stage", String(batchJob.stage || "queued")),
        statusRow(
          "Completed / cached",
          `${batchJob.completed_items || 0} / ${batchJob.total_items || 0}`,
        ),
        ...(batchRemainingWorkText(batchJob)
          ? [
            statusRow("Remaining work", batchRemainingWorkText(batchJob)),
            statusRow("Completed / cached", batchCompletedWorkText(batchJob)),
          ]
          : []),
        statusRow(
          "Requests used",
          String(batchJob.requests_counted ?? batchJob.requests_started ?? 0),
        ),
        node(
          "p",
          "muted-copy",
          batchJob.next_action
            ? `What to do next: ${batchJob.next_action}`
            : "",
        ),
      );
      if (
        ["billing_uncertain", "failed", "permanent_failure", "paused"].includes(
          batchJob.status,
        )
        && batchJob.failure_summary
      ) {
        const reason = node(
          "p",
          "production-failure-summary",
          batchJob.failure_summary,
        );
        reason.setAttribute("role", "status");
        reason.setAttribute("aria-live", "polite");
        panel.append(reason);
      }
      if (
        batchJob.package_available
        && batchJob.import_status !== "ready"
      ) {
        panel.append(button(
          "Import Saved Package",
          "button-primary button-wide",
          importSavedPackage,
          { disabled: batchBusy },
        ));
      }
      if (["queued", "running", "pause_requested"].includes(batchJob.status)) {
        panel.append(button(
          "Pause Safely",
          "button-secondary button-wide",
          pauseBatchJob,
          { disabled: batchBusy },
        ));
        panel.append(button(
          "Cancel Safely",
          "button-quiet button-wide",
          cancelBatchJob,
          { disabled: batchBusy },
        ));
      }
      if (batchJob.status === "paused") {
        if (batchJob.stage === "rate_limited") {
          panel.append(node(
            "p",
            "availability-note",
            "Google AI Studio has reached its current speech-request limit. No automatic retry was made. What to do next: wait until 8:00 AM UK time / midnight Pacific Time, then resume this saved plan. Completed clips remain cached and reuse costs £0.00; starting a fresh plan also reuses matching cached clips.",
          ));
        }
        panel.append(node(
          "p",
          "availability-note",
          "The batch is safely paused. Resume requires fresh explicit approval if paid production was selected.",
        ));
      }
      if (batchJob.report_available) {
        const reportPath = batchJob.report_endpoint
          || `api/batch-production/jobs/${batchJob.job_id}/report`;
        panel.append(reportActionRow(
          downloadLink(
            "Download Spoiler-Free Report",
            reportPath,
            `audio-production-${batchJob.job_id}-report.txt`,
          ),
          reportPath,
          "Spoiler-Free Production Report",
        ));
      }
      if (batchJob.import_summary) {
        panel.append(
          node("p", "availability-note", batchJob.import_summary),
          reportActionRow(
            downloadLink(
              "Download Package Import Report",
              batchJob.import_report_endpoint
                || `api/batch-production/jobs/${batchJob.job_id}/import-report`,
              `package-import-${batchJob.job_id}-report.txt`,
            ),
            batchJob.import_report_endpoint
              || `api/batch-production/jobs/${batchJob.job_id}/import-report`,
            "Package Import Report",
          ),
        );
      }
      if (batchJob.package_available) {
        const reviewReportPath = batchJob.review_report_endpoint
          || `api/batch-production/jobs/${batchJob.job_id}/production-review-report`;
        panel.append(reportActionRow(
          downloadLink(
            "Download Production Review Report",
            reviewReportPath,
            `production-review-report-${batchJob.job_id}.json`,
          ),
          reviewReportPath,
          "Production Review Report",
          { viewLabel: "View Review Report", viewReport: viewJsonReport },
        ));
      }
      if (batchJob.package_available) {
        panel.append(downloadLink(
          "Download Prepared Package",
          batchJob.package_endpoint
            || `api/batch-production/jobs/${batchJob.job_id}/package`,
          `prepared-adventure-${batchJob.job_id}.zip`,
        ));
      }
    }
    app.append(panel);
    if (!batchJobsLoaded && !batchJob) loadLatestBatchJob();
    if (batchJob && ["queued", "running", "pause_requested"].includes(batchJob.status)) {
      scheduleBatchProgress();
    }
  }

  function renderReusableVoicePhraseCard() {
    const info = state?.production_office || {};
    const panel = card("Record Voice Phrases", null);
    panel.append(node(
      "p",
      "body-copy",
      "Upload a phrase batch file (up to 40 lines). Checking is free and skips duplicates. Finished recordings save straight into The Sound Archive — no import needed.",
    ));
    panel.append(
      node(
        "p",
        "muted-copy voice-quality-note",
        "Voice quality: 3.8 Flash",
      ),
    );
    const phrasePicker = jsonFilePicker(
      "Phrase batch file (.json)",
      ".json,application/json,text/json,text/plain,application/octet-stream",
      voicePhraseBatchFile,
      voicePhraseBatchBusy || ["queued", "running"].includes(voicePhraseBatchJob?.status),
      (file) => {
        voicePhraseBatchFile = file;
        voicePhraseBatchPlan = null;
        voicePhraseBatchError = "";
      },
    );
    panel.append(phrasePicker);
    panel.append(button(
      voicePhraseBatchBusy ? "Checking phrases…" : "Check Phrases (Free)",
      "button-primary button-wide",
      createVoicePhrasePlan,
      { disabled: voicePhraseBatchBusy || !voicePhraseBatchFile },
    ));
    if (voicePhraseBatchError) {
      panel.append(node(
        "p",
        "error-message",
        formatErrorForDisplay(
          voicePhraseBatchError,
          "The reusable phrase operation failed.",
        ),
      ));
    }
    if (voicePhraseBatchRestoreError) {
      panel.append(
        node(
          "p",
          "error-message",
          formatErrorForDisplay(
            voicePhraseBatchRestoreError,
            "Saved reusable phrase progress is unavailable.",
          ),
        ),
        button(
          "Retry loading saved phrase batch",
          "button-secondary button-wide",
          () => {
            voicePhraseBatchJobsLoaded = false;
            voicePhraseBatchRestoreError = "";
            renderProduction();
          },
        ),
      );
    }
    if (voicePhraseBatchPlan) {
      panel.append(
        statusRow("Phrases in file", String(voicePhraseBatchPlan.phrase_count)),
        statusRow(
          "New recordings needed",
          String(voicePhraseBatchPlan.request_count),
        ),
        statusRow(
          "Duplicates skipped",
          String(voicePhraseBatchPlan.skipped_count),
        ),
      );
      if (voicePhraseBatchPlan.request_count > 0) {
        const approvalLabel = node("label", "checkbox-row");
        const approval = node("input");
        approval.type = "checkbox";
        approval.id = "voice-phrase-paid-approval";
        approvalLabel.append(
          approval,
          node(
            "span",
            "",
            `Approve up to ${voicePhraseBatchPlan.request_count} paid voice recordings.`,
          ),
        );
        const maxRequests = node("input", "form-input");
        maxRequests.type = "number";
        maxRequests.min = String(voicePhraseBatchPlan.request_count);
        maxRequests.max = "40";
        maxRequests.step = "1";
        maxRequests.value = String(voicePhraseBatchPlan.request_count);
        maxRequests.id = "voice-phrase-max-requests";
        maxRequests.setAttribute(
          "aria-label",
          "Request limit",
        );
        const maxLabel = node("label", "field-label", "Request limit");
        maxLabel.append(maxRequests);
        const startButton = button(
          voicePhraseBatchBusy ? "Starting recording batch…" : "Start Recording Batch",
          "button-primary button-wide",
          startVoicePhraseBatch,
          { disabled: true },
        );
        const refreshStartState = () => {
          const maximum = Number(maxRequests.value);
          startButton.disabled = voicePhraseBatchBusy
            || info.provider_execution_enabled !== true
            || !approval.checked
            || !Number.isInteger(maximum)
            || maximum < voicePhraseBatchPlan.request_count
            || maximum > 40;
        };
        approval.addEventListener("change", refreshStartState);
        maxRequests.addEventListener("input", refreshStartState);
        panel.append(approvalLabel, maxLabel, startButton);
        if (info.provider_execution_enabled !== true) {
          panel.append(node(
            "p",
            "availability-note",
            "New voice recordings are currently turned off in BooMyers settings.",
          ));
        }
      } else {
        panel.append(node(
          "p",
          "availability-note",
          "No new recordings are needed; every phrase is already in The Sound Archive.",
        ));
      }
      const planReportPath = `api/batch-production/phrase-batches/plans/${voicePhraseBatchPlan.plan_hash}/report`;
      panel.append(
        reportActionRow(
          downloadLink(
            "Download Phrase Plan Report",
            planReportPath,
            `voice-phrase-plan-${voicePhraseBatchPlan.plan_hash.slice(0, 12)}.txt`,
          ),
          planReportPath,
          "Voice Phrase Plan Report",
        ),
      );
      const phraseDrawer = node("details", "production-drawer");
      const phraseList = node("ul", "selected-files");
      phraseList.setAttribute("aria-label", "Planned voice phrases");
      for (const item of voicePhraseBatchPlan.items || []) {
        const row = node("li", "phrase-asset-row");
        row.append(
          node("span", "selected-file-name", `${item.title} · ${item.status}`),
          node("span", "phrase-asset-id", `Asset ID: ${item.asset_id}`),
        );
        if (item.skip_reason) {
          row.append(node("span", "muted-copy", item.skip_reason));
        }
        phraseList.append(row);
      }
      phraseDrawer.append(
        node(
          "summary",
          "",
          `View planned phrases (${voicePhraseBatchPlan.phrase_count})`,
        ),
        node(
          "p",
          "muted-copy plan-hash",
          `Plan reference: ${voicePhraseBatchPlan.plan_hash}`,
        ),
        phraseList,
      );
      panel.append(phraseDrawer);
    }
    if (voicePhraseBatchJob?.job_id) {
      const job = voicePhraseBatchJob;
      const items = job.items || [];
      const readyCount = items.filter((item) => (
        item.enabled === true && item.approval_status !== "needs_review"
      )).length;
      const reviewCount = items.filter((item) => (
        !isReviewDismissed(job, item)
        && (item.approval_status
          ? item.approval_status === "needs_review"
          : item.status === "needs_review")
      )).length;
      panel.append(
        statusRow(
          "Completed",
          `${job.completed_items || 0} / ${job.total_items || 0}`,
        ),
        statusRow("Ready in Sound Archive", String(readyCount)),
        statusRow("Waiting for review", String(reviewCount)),
        statusRow(
          "Requests used",
          `${job.requests_counted || 0} / ${job.hard_request_limit || 0}`,
        ),
        node(
          "p",
          "availability-note",
          "Finished recordings are already saved in The Sound Archive. No import is needed.",
        ),
        node(
          "p",
          "muted-copy",
          job.next_action ? `What to do next: ${job.next_action}` : "",
        ),
      );
      if (job.report_available) {
        const reportPath = job.report_endpoint
          || `api/batch-production/phrase-batches/jobs/${job.job_id}/report`;
        panel.append(reportActionRow(
          downloadLink(
            "Download Plain-English Batch Report",
            reportPath,
            `voice-phrase-batch-${job.job_id}-report.txt`,
          ),
          reportPath,
          "Reusable Phrase Batch Report",
        ));
      }
      panel.append(buildPhraseReviewDrawer(job));
      if (["queued", "running"].includes(job.status)) {
        panel.append(button(
          "Cancel Recording Batch Safely",
          "button-secondary button-wide",
          cancelVoicePhraseBatch,
          { disabled: voicePhraseBatchBusy },
        ));
      }
      if ((job.items || []).some(
        (item) => item.status === "audio_ready_for_recovery",
      )) {
        panel.append(button(
          "Save recovered recordings (no new request)",
          "button-secondary button-wide",
          recoverVoicePhraseBatch,
          { disabled: voicePhraseBatchBusy },
        ));
      }
    }
    app.append(panel);
    if (!voicePhraseBatchJobsLoaded) loadLatestVoicePhraseBatchJob();
    if (
      voicePhraseBatchJob
      && ["queued", "running"].includes(voicePhraseBatchJob.status)
    ) {
      scheduleVoicePhraseBatchProgress();
    }
  }

  function renderSoundEffectsCard() {
    const info = state?.production_office || {};
    const panel = card("Create Sound Effects", null);
    panel.append(node(
      "p",
      "body-copy",
      "Create original effects with ElevenLabs SFX v3 using its Free-tier-compatible MP3 format. Your API key comes from Home Assistant add-on Configuration. Finished effects save straight into The Sound Archive automatically.",
    ));
    if (info.elevenlabs_api_key_configured !== true) {
      panel.append(node(
        "p",
        "availability-note",
        "What to do next: Add your ElevenLabs API key in Home Assistant → Settings → Add-ons → BooMyers Mystery Phone → Configuration, then save and restart the add-on.",
      ));
    } else if (info.sfx_provider_execution_enabled !== true) {
      panel.append(node(
        "p",
        "availability-note",
        "Sound Effects generation is currently turned off. Enable Audio production and Batch audio execution in BooMyers add-on Configuration.",
      ));
    }
    panel.append(jsonFilePicker(
      "Sound effects batch file (.json)",
      ".json,application/json,text/json,text/plain,application/octet-stream",
      sfxBatchFile,
      sfxBatchBusy || ["queued", "running"].includes(sfxBatchJob?.status),
      (file) => {
        sfxBatchFile = file;
        sfxBatchPlan = null;
        sfxBatchError = "";
      },
    ));
    panel.append(button(
      sfxBatchBusy ? "Checking sound effects…" : "Check Sound Effects (Free)",
      "button-primary button-wide",
      createSfxBatchPlan,
      { disabled: sfxBatchBusy || !sfxBatchFile },
    ));
    if (sfxBatchError) {
      panel.append(node(
        "p",
        "error-message",
        formatErrorForDisplay(
          sfxBatchError,
          "The sound-effects operation failed.",
        ),
      ));
    }
    if (sfxBatchRestoreError) {
      panel.append(
        node(
          "p",
          "error-message",
          formatErrorForDisplay(
            sfxBatchRestoreError,
            "Saved sound-effects progress is unavailable.",
          ),
        ),
        button(
          "Retry loading saved sound-effects batch",
          "button-secondary button-wide",
          () => {
            sfxBatchJobsLoaded = false;
            sfxBatchRestoreError = "";
            renderProduction();
          },
        ),
      );
    }
    if (sfxBatchPlan) {
      panel.append(
        statusRow("Effects in file", String(sfxBatchPlan.effect_count)),
        statusRow(
          "Effects to create",
          String(sfxBatchPlan.billable_request_count),
        ),
        statusRow("Duplicates skipped", String(sfxBatchPlan.skipped_count)),
        statusRow(
          "Estimated ElevenLabs credits",
          String(sfxBatchPlan.estimated_elevenlabs_credits),
        ),
      );
      if (sfxBatchPlan.validation_errors?.length) {
        const validationList = node("ul", "selected-files");
        validationList.setAttribute(
          "aria-label",
          "Sound-effects plan validation errors",
        );
        for (const error of sfxBatchPlan.validation_errors) {
          validationList.append(node("li", "error-message", error));
        }
        panel.append(validationList);
      }
      if (
        sfxBatchPlan.request_count > 0
        && sfxBatchPlan.invalid_count === 0
      ) {
        const approvalLabel = node("label", "checkbox-row");
        const approval = node("input");
        approval.type = "checkbox";
        approval.id = "sfx-paid-approval";
        approvalLabel.append(
          approval,
          node(
            "span",
            "",
            `Approve up to ${sfxBatchPlan.request_count} ElevenLabs sound-effect requests.`,
          ),
        );
        const maxRequests = node("input", "form-input");
        maxRequests.type = "number";
        maxRequests.min = String(sfxBatchPlan.request_count);
        maxRequests.max = "40";
        maxRequests.step = "1";
        maxRequests.value = String(sfxBatchPlan.request_count);
        maxRequests.id = "sfx-max-requests";
        maxRequests.setAttribute("aria-label", "Request limit");
        const maxLabel = node("label", "field-label", "Request limit");
        maxLabel.append(maxRequests);
        const startButton = button(
          sfxBatchBusy ? "Creating sound effects…" : "Create Sound Effects",
          "button-primary button-wide",
          startSfxBatch,
          { disabled: true },
        );
        const refreshStartState = () => {
          const maximum = Number(maxRequests.value);
          startButton.disabled = sfxBatchBusy
            || info.sfx_provider_execution_enabled !== true
            || !approval.checked
            || !Number.isInteger(maximum)
            || maximum < sfxBatchPlan.request_count
            || maximum > 40;
        };
        approval.addEventListener("change", refreshStartState);
        maxRequests.addEventListener("input", refreshStartState);
        panel.append(approvalLabel, maxLabel, startButton);
      } else if (
        sfxBatchPlan.request_count === 0
        && sfxBatchPlan.invalid_count === 0
      ) {
        panel.append(node(
          "p",
          "availability-note",
          "No new requests are needed; every valid effect is already in The Sound Archive.",
        ));
      }
      const planReportPath = (
        `api/batch-production/sfx-batches/plans/${sfxBatchPlan.plan_hash}/report`
      );
      panel.append(reportActionRow(
        downloadLink(
          "Download Sound Effects Plan Report",
          planReportPath,
          `sound-effects-plan-${sfxBatchPlan.plan_hash.slice(0, 12)}.txt`,
        ),
        planReportPath,
        "Sound Effects Plan Report",
      ));
      const plannedDrawer = node("details", "production-drawer");
      const plannedList = node("ul", "selected-files");
      plannedList.setAttribute("aria-label", "Planned sound effects");
      for (const item of sfxBatchPlan.items || []) {
        const row = node("li", "phrase-asset-row");
        row.append(
          node(
            "span",
            "selected-file-name",
            `${item.title || `Effect ${item.effect_index + 1}`} · ${item.status}`,
          ),
          node("span", "phrase-asset-id", `Asset ID: ${item.asset_id || "not assigned"}`),
        );
        if (item.skip_reason) {
          row.append(node("span", "muted-copy", item.skip_reason));
        }
        for (const error of item.errors || []) {
          row.append(node("span", "error-message", error));
        }
        plannedList.append(row);
      }
      plannedDrawer.append(
        node("summary", "", `View planned effects (${sfxBatchPlan.effect_count})`),
        node("p", "muted-copy plan-hash", `Plan reference: ${sfxBatchPlan.plan_hash}`),
        plannedList,
      );
      panel.append(plannedDrawer);
    }
    if (sfxBatchJob?.job_id) {
      const job = sfxBatchJob;
      const items = job.items || [];
      const savedCount = items.filter((item) => (
        ["completed", "disabled", "needs_review", "skip_existing"].includes(item.status)
      )).length;
      panel.append(
        statusRow("Status", String(job.status || "unknown")),
        statusRow("Saved or skipped", `${savedCount} / ${job.total_items || 0}`),
        statusRow(
          "Requests used",
          `${job.requests_counted || 0} / ${job.hard_request_limit || 0}`,
        ),
        statusRow(
          "Estimated ElevenLabs credits",
          String(job.estimated_elevenlabs_credits || 0),
        ),
        node(
          "p",
          "muted-copy",
          job.next_action ? `What to do next: ${job.next_action}` : "",
        ),
        button(
          "Refresh Sound Archive Status",
          "button-secondary button-wide",
          refreshSfxBatchJob,
          { disabled: sfxBatchBusy },
        ),
      );
      if (job.report_available) {
        const reportPath = job.report_endpoint
          || `api/batch-production/sfx-batches/jobs/${job.job_id}/report`;
        panel.append(reportActionRow(
          downloadLink(
            "Download Plain-English Batch Report",
            reportPath,
            `sound-effects-batch-${job.job_id}-report.txt`,
          ),
          reportPath,
          "Sound Effects Batch Report",
        ));
      }
      panel.append(buildSfxReviewDrawer(job));
      if (["queued", "running"].includes(job.status)) {
        panel.append(button(
          "Cancel Sound Effects Batch Safely",
          "button-secondary button-wide",
          cancelSfxBatch,
          { disabled: sfxBatchBusy },
        ));
      }
      if (items.some((item) => item.status === "audio_ready_for_recovery")) {
        panel.append(button(
          "Retry Local Save (No New Request)",
          "button-secondary button-wide",
          recoverSfxBatch,
          { disabled: sfxBatchBusy },
        ));
      }
    }
    app.append(panel);
    if (!sfxBatchJobsLoaded) loadLatestSfxBatchJob();
    if (
      sfxBatchJob
      && ["queued", "running"].includes(sfxBatchJob.status)
    ) {
      scheduleSfxBatchProgress();
    }
  }

  function reviewStateFor(kind) {
    if (kind === "phrases") {
      return {
        job: voicePhraseBatchJob,
        selected: phraseReviewSelection,
        showReviewed: showReviewedPhraseItems,
        busy: phraseReviewActionBusy,
        message: phraseReviewActionMessage,
      };
    }
    return {
      job: sfxBatchJob,
      selected: sfxReviewSelection,
      showReviewed: showReviewedSfxItems,
      busy: sfxReviewActionBusy,
      message: sfxReviewActionMessage,
    };
  }

  function isReviewDismissed(job, item) {
    return item.review_dismissed === true
      || (Array.isArray(job.dismissed_review_asset_ids)
        && job.dismissed_review_asset_ids.includes(item.asset_id));
  }

  function reviewItemsFor(kind, job) {
    const allItems = (job.items || []).filter(
      (item) => item && item.status !== "deleted",
    );
    const active = allItems.filter((item) => !isReviewDismissed(job, item));
    const reviewed = allItems.filter((item) => isReviewDismissed(job, item));
    return {
      active,
      reviewed,
      visible: reviewStateFor(kind).showReviewed
        ? [...active, ...reviewed]
        : active,
    };
  }

  function reviewItemLabel(kind, item) {
    return kind === "phrases"
      ? item.title || "Voice phrase"
      : item.title || `Effect ${(item.effect_index || 0) + 1}`;
  }

  function hasHardReviewQualityFailure(item) {
    const status = item.quality?.status;
    const sourceClipped = item.quality?.source_clipped_fraction;
    return [
      "clipping",
      "clipping_review",
      "silent_or_near_silent",
      "silent_or_near_silent_review",
      "failed",
      "failed_review",
      "invalid",
      "invalid_review",
      "unplayable",
      "unplayable_review",
    ].includes(status) || (
      Number.isFinite(sourceClipped) && sourceClipped > 0.001
    );
  }

  function buildReviewDrawer(kind, job) {
    const state = reviewStateFor(kind);
    const { active, reviewed, visible } = reviewItemsFor(kind, job);
    const isPhrase = kind === "phrases";
    const label = isPhrase ? "recorded phrases" : "saved effects";
    const summary = active.length
      ? `Review ${label} (${active.length} left)`
      : `Review ${label} (All reviewed)`;
    const drawer = node("details", "production-drawer review-queue-drawer");
    drawer.dataset.reviewDrawer = kind;
    drawer.append(node("summary", "", summary));

    const queueControls = node("div", "review-queue-controls");
    const selectionControls = node("div", "review-selection-controls");
    const visibleIds = visible
      .filter((item) => (
        typeof item.asset_id === "string"
        && item.asset_id
        && Number.isInteger(item.metadata_revision)
      ))
      .map((item) => item.asset_id);
    const selectAllButton = button(
      "Select all visible",
      "button-secondary review-selection-button",
      () => {
        for (const assetId of visibleIds) state.selected.add(assetId);
        refreshReviewDrawerInPlace(kind);
      },
      { disabled: visibleIds.length === 0 || state.busy },
    );
    const clearSelectionButton = button(
      "Clear selection",
      "button-quiet review-selection-button",
      () => {
        state.selected.clear();
        refreshReviewDrawerInPlace(kind);
      },
      { disabled: state.selected.size === 0 || state.busy },
    );
    clearSelectionButton.dataset.clearReviewSelection = kind;
    selectionControls.append(selectAllButton, clearSelectionButton);
    queueControls.append(selectionControls);
    if (reviewed.length) {
      queueControls.append(button(
        state.showReviewed
          ? "Hide reviewed items"
          : `Show reviewed items (${reviewed.length})`,
        "button-quiet review-toggle-button",
        () => {
          if (kind === "phrases") {
            showReviewedPhraseItems = !showReviewedPhraseItems;
          } else {
            showReviewedSfxItems = !showReviewedSfxItems;
          }
          refreshReviewDrawerInPlace(kind);
        },
        { disabled: state.busy },
      ));
    }
    drawer.append(queueControls);

    const resultCards = node("div", "phrase-review-list");
    resultCards.setAttribute(
      "aria-label",
      isPhrase ? "Recorded voice phrase review queue" : "Saved sound effect review queue",
    );
    if (!visible.length) {
      resultCards.append(node(
        "p",
        "availability-note",
        active.length
          ? "There are no items to show."
          : "All saved items in this batch have been reviewed.",
      ));
    }
    for (const item of visible) {
      const result = node("article", "audition-recording phrase-review-card");
      const assetId = item.asset_id;
      const hasSavedAsset = typeof assetId === "string" && assetId.length > 0;
      const reviewedItem = isReviewDismissed(job, item);
      const title = reviewItemLabel(kind, item);
      const titleRow = node("div", "review-card-title-row");
      const selection = node("label", "review-checkbox-row");
      const checkbox = node("input");
      checkbox.type = "checkbox";
      const canSelect = hasSavedAsset && Number.isInteger(item.metadata_revision);
      checkbox.checked = canSelect && state.selected.has(assetId);
      checkbox.disabled = !canSelect || state.busy;
      checkbox.setAttribute(
        "aria-label",
        canSelect
          ? `Select ${title}`
          : `${title} is not available for batch review`,
      );
      if (canSelect) {
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) state.selected.add(assetId);
          else state.selected.delete(assetId);
          updateReviewBulkBar(kind, drawer, visible);
        });
      }
      selection.append(checkbox, node("span", "", "Select"));
      titleRow.append(
        selection,
        node("p", "body-copy", `${title} · ${item.status}`),
      );
      if (reviewedItem) {
        titleRow.append(node("span", "reviewed-badge", "Reviewed"));
      }
      result.append(
        titleRow,
        node("p", "phrase-asset-id", `Asset ID: ${assetId || "not saved"}`),
      );
      if (item.approval_status) {
        const quality = item.quality?.status
          ? ` · quality: ${item.quality.status}`
          : "";
        result.append(node(
          "p",
          "muted-copy",
          `Archive approval: ${item.approval_status}${quality}`,
        ));
      } else if (item.quality?.status) {
        result.append(node(
          "p",
          "muted-copy",
          `Telephone quality: ${item.quality.status}`,
        ));
      }
      if (item.audio_endpoint) {
        const player = node("audio", "operator-audition-player");
        player.controls = true;
        player.preload = "none";
        player.src = item.audio_endpoint;
        player.setAttribute(
          "aria-label",
          isPhrase ? `Play reusable phrase ${title}` : `Telephone preview ${title}`,
        );
        result.append(player);
      }
      if (
        !isPhrase
        && item.enabled !== true
        && item.status === "disabled"
        && item.enable_endpoint
      ) {
        result.append(button(
          "Enable",
          "button-primary button-wide",
          () => enableSfxAsset(item),
          {
            disabled: sfxBatchBusy
              || !Number.isInteger(item.metadata_revision),
          },
        ));
      }
      if (hasSavedAsset && item.status !== "deleted") {
        const hardQualityFailure = hasHardReviewQualityFailure(item);
        const alreadyApproved = item.enabled === true
          && item.approval_status === "approved"
          && !hardQualityFailure;
        const canApprove = item.can_approve === true && !hardQualityFailure;
        if (alreadyApproved || canApprove) {
          result.append(button(
            alreadyApproved ? "Keep & Clear" : "Approve & Clear",
            "button-primary button-wide",
            () => runBatchReviewAction(kind, "accept", [item]),
            { disabled: state.busy || !Number.isInteger(item.metadata_revision) },
          ));
        } else if (
          item.approval_status === "needs_review"
          || item.status === "needs_review"
          || hardQualityFailure
        ) {
          result.append(node(
            "p",
            "availability-note",
            "This recording has not passed the required approval checks. It stays in the list for deletion or retry.",
          ));
        }
        if (!(item.enabled === false && item.status === "disabled")) {
          result.append(button(
            "Disable",
            "button-quiet",
            () => runBatchReviewAction(kind, "disable", [item]),
            { disabled: state.busy || !Number.isInteger(item.metadata_revision) },
          ));
        }
        result.append(button(
          "Delete",
          "button-danger button-wide",
          () => confirmReviewDeletion(kind, [item]),
          {
            disabled: state.busy || !Number.isInteger(item.revision),
          },
        ));
      }
      if (item.skip_reason) {
        result.append(node("p", "muted-copy", item.skip_reason));
      }
      resultCards.append(result);
    }
    drawer.append(resultCards);

    const bulkBar = node("div", "review-bulk-bar");
    bulkBar.dataset.reviewBulkBar = kind;
    const visibleSelected = visible.filter(
      (item) => item.asset_id && state.selected.has(item.asset_id),
    );
    const getCurrentlySelectedVisibleItems = () => {
      const currentState = reviewStateFor(kind);
      if (!currentState.job) return [];
      return reviewItemsFor(kind, currentState.job).visible.filter(
        (item) => (
          typeof item.asset_id === "string"
          && currentState.selected.has(item.asset_id)
        ),
      );
    };
    const selectedCount = node(
      "strong",
      "review-selected-count",
      `Selected: ${visibleSelected.length}`,
    );
    const bulkButtons = node("div", "review-bulk-buttons");
    bulkButtons.append(
      button(
        "Accept / Approve Selected",
        "button-primary",
        () => runBatchReviewAction(
          kind,
          "accept",
          getCurrentlySelectedVisibleItems(),
        ),
        { disabled: visibleSelected.length === 0 || state.busy },
      ),
      button(
        "Disable Selected",
        "button-quiet",
        () => runBatchReviewAction(
          kind,
          "disable",
          getCurrentlySelectedVisibleItems(),
        ),
        { disabled: visibleSelected.length === 0 || state.busy },
      ),
      button(
        "Delete Selected",
        "button-danger",
        () => {
          const deletable = getCurrentlySelectedVisibleItems().filter(
            (item) => Number.isInteger(item.revision),
          );
          confirmReviewDeletion(kind, deletable);
        },
        {
          disabled: visibleSelected.length === 0
            || state.busy
            || !visibleSelected.some((item) => Number.isInteger(item.revision)),
        },
      ),
    );
    if (state.message) {
      const message = node(
        "p",
        "availability-note review-action-message review-bulk-message",
        state.message,
      );
      message.setAttribute("role", "status");
      message.setAttribute("aria-live", "polite");
      bulkBar.append(message);
    }
    bulkBar.append(selectedCount, bulkButtons);
    drawer.append(bulkBar);
    return drawer;
  }

  function buildPhraseReviewDrawer(job) {
    return buildReviewDrawer("phrases", job);
  }

  function buildSfxReviewDrawer(job) {
    return buildReviewDrawer("sfx", job);
  }

  function updateReviewBulkBar(kind, drawer, visibleItems) {
    const bar = drawer.querySelector(`[data-review-bulk-bar="${kind}"]`);
    if (!bar) return;
    const selected = reviewStateFor(kind).selected;
    const visibleIds = visibleItems
      .filter((item) => (
        typeof item.asset_id === "string"
        && item.asset_id
        && Number.isInteger(item.metadata_revision)
      ))
      .map((item) => item.asset_id);
    const count = visibleIds.filter((assetId) => selected.has(assetId)).length;
    const countLabel = bar.querySelector(".review-selected-count");
    if (countLabel) countLabel.textContent = `Selected: ${count}`;
    const clearSelection = drawer.querySelector(
      `[data-clear-review-selection="${kind}"]`,
    );
    if (clearSelection) {
      clearSelection.disabled = selected.size === 0 || reviewStateFor(kind).busy;
    }
    for (const control of bar.querySelectorAll("button")) {
      control.disabled = count === 0 || reviewStateFor(kind).busy;
    }
    const deleteButton = Array.from(bar.querySelectorAll("button")).find(
      (control) => control.textContent === "Delete Selected",
    );
    if (deleteButton) {
      const hasRevision = visibleItems.some((item) => (
        selected.has(item.asset_id) && Number.isInteger(item.revision)
      ));
      deleteButton.disabled = !hasRevision || reviewStateFor(kind).busy;
    }
  }

  function refreshReviewDrawerInPlace(kind) {
    const state = reviewStateFor(kind);
    if (!state.job?.job_id) return;
    const existing = app.querySelector(
      `[data-review-drawer="${kind}"]`,
    );
    if (!existing) return;
    const wasOpen = existing.open;
    const previousScrollX = window.scrollX;
    const previousScrollY = window.scrollY;
    const replacement = kind === "phrases"
      ? buildPhraseReviewDrawer(state.job)
      : buildSfxReviewDrawer(state.job);
    existing.replaceChildren(...Array.from(replacement.childNodes));
    existing.open = wasOpen;
    updateReviewStatusRows(kind);
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        window.scrollTo(previousScrollX, previousScrollY);
      });
    } else {
      window.scrollTo(previousScrollX, previousScrollY);
    }
  }

  function updateReviewStatusRows(kind) {
    const drawer = app.querySelector(`[data-review-drawer="${kind}"]`);
    const panel = drawer?.closest(".surface-card");
    const job = reviewStateFor(kind).job;
    if (!panel || !job) return;
    const items = job.items || [];
    const values = kind === "phrases"
      ? {
        "Ready in Sound Archive": items.filter((item) => (
          item.enabled === true && item.approval_status !== "needs_review"
        )).length,
        "Waiting for review": items.filter((item) => (
          !isReviewDismissed(job, item)
          && (item.approval_status
            ? item.approval_status === "needs_review"
            : item.status === "needs_review")
        )).length,
      }
      : {
        "Saved or skipped": items.filter((item) => (
          ["completed", "disabled", "needs_review", "skip_existing"].includes(item.status)
        )).length,
      };
    for (const row of panel.querySelectorAll(".status-row")) {
      const label = row.querySelector(".status-label")?.textContent;
      if (Object.prototype.hasOwnProperty.call(values, label)) {
        const value = row.querySelector(".status-value");
        if (value) value.textContent = String(values[label]);
      }
    }
  }

  function reviewRoute(kind, jobId) {
    const category = kind === "phrases" ? "phrase-batches" : "sfx-batches";
    return `api/batch-production/${category}/jobs/${jobId}/review`;
  }

  function setReviewActionState(kind, { busy, message } = {}) {
    if (kind === "phrases") {
      if (typeof busy === "boolean") phraseReviewActionBusy = busy;
      if (typeof message === "string") phraseReviewActionMessage = message;
    } else {
      if (typeof busy === "boolean") sfxReviewActionBusy = busy;
      if (typeof message === "string") sfxReviewActionMessage = message;
    }
  }

  function rememberReviewedBatch(kind, job) {
    if (kind === "phrases") rememberVoicePhraseBatchJob(job);
    else rememberSfxBatchJob(job);
  }

  function reviewActionFeedback(action, response) {
    const results = Array.isArray(response.results) ? response.results : [];
    const qualityFailures = results.filter((item) => (
      item.status === "skipped"
      && /failed clipping, silence|failed the Sound Archive approval checks/i
        .test(item.message || "")
    )).length;
    let message = response.summary || "The review action was completed.";
    if (action === "accept" && qualityFailures) {
      message += ` ${qualityFailures} recording(s) failed quality checks and were kept in the list for deletion or retry.`;
    }
    const otherSkipped = results.filter((item) => (
      item.status === "skipped"
      && !/failed clipping, silence|failed the Sound Archive approval checks/i
        .test(item.message || "")
    ));
    if (otherSkipped.length) {
      message += ` ${otherSkipped.slice(0, 3).map((item) => (
        `${item.title}: ${item.message}`
      )).join(" ")}`;
    }
    return message;
  }

  async function runBatchReviewAction(kind, action, items) {
    const state = reviewStateFor(kind);
    if (state.busy || !state.job?.job_id || !Array.isArray(items) || !items.length) return;
    const assetIds = Array.from(new Set(items
      .map((item) => item?.asset_id)
      .filter((assetId) => typeof assetId === "string" && assetId)));
    if (!assetIds.length) return;
    const expectedMetadataRevisions = {};
    for (const item of items) {
      if (assetIds.includes(item.asset_id)) {
        expectedMetadataRevisions[item.asset_id] = item.metadata_revision;
      }
    }
    setReviewActionState(kind, { busy: true, message: "" });
    refreshReviewDrawerInPlace(kind);
    try {
      const response = await api(reviewRoute(kind, state.job.job_id), {
        method: "POST",
        body: JSON.stringify({
          action,
          asset_ids: assetIds,
          expected_metadata_revisions: expectedMetadataRevisions,
        }),
      });
      if (response.job?.job_id !== state.job.job_id) {
        throw new Error("The batch review response could not be matched to the selected job.");
      }
      rememberReviewedBatch(kind, response.job);
      const completedIds = new Set(
        (response.results || [])
          .filter((item) => item.status === "completed")
          .map((item) => item.asset_id),
      );
      const selection = reviewStateFor(kind).selected;
      for (const assetId of completedIds) selection.delete(assetId);
      setReviewActionState(kind, {
        message: reviewActionFeedback(action, response),
      });
    } catch (error) {
      setReviewActionState(kind, {
        message: formatErrorForDisplay(
          error,
          "The review action could not be completed safely.",
        ),
      });
    } finally {
      setReviewActionState(kind, { busy: false });
      refreshReviewDrawerInPlace(kind);
    }
  }

  function confirmReviewDeletion(kind, items) {
    const state = reviewStateFor(kind);
    const deletable = items.filter((item) => (
      item?.asset_id
      && Number.isInteger(item.revision)
      && item.status !== "deleted"
    ));
    if (state.busy || !state.job?.job_id || !deletable.length) return;
    const content = node("div", "review-delete-confirmation");
    content.append(node(
      "p",
      "body-copy",
      `Permanently delete ${deletable.length} recording(s) from The Sound Archive? This cannot be undone. Built-in recordings and recordings used by saved adventures are protected.`,
    ));
    const list = node("ul", "review-delete-list");
    for (const item of deletable) {
      const row = node("li", "review-delete-row");
      row.append(
        node("strong", "", reviewItemLabel(kind, item)),
        node("code", "phrase-asset-id", item.asset_id),
      );
      list.append(row);
    }
    content.append(list);
    setDialog({
      icon: "delete",
      title: deletable.length === 1
        ? "Delete this recording permanently?"
        : `Delete ${deletable.length} recordings permanently?`,
      content,
      danger: true,
      actions: [
        {
          label: "Cancel",
          className: "button-quiet",
          onClick: () => dialog.close(),
        },
        {
          label: "Delete permanently",
          className: "button-danger",
          onClick: async (event) => {
            event?.currentTarget?.setAttribute("aria-busy", "true");
            if (event?.currentTarget) event.currentTarget.disabled = true;
            try {
              await deleteReviewAssets(kind, deletable);
              if (dialog.open) dialog.close();
            } catch (error) {
              if (event?.currentTarget) event.currentTarget.disabled = false;
              showDialogError(formatErrorForDisplay(
                error,
                "The selected recordings could not be deleted safely.",
              ));
            }
          },
        },
      ],
    });
  }

  async function deleteReviewAssets(kind, items) {
    const state = reviewStateFor(kind);
    const successful = [];
    const failures = [];
    setReviewActionState(kind, { busy: true, message: "" });
    refreshReviewDrawerInPlace(kind);
    try {
      for (const item of items) {
        try {
          const result = await api(
            `api/assets/${encodeURIComponent(item.asset_id)}?revision=${item.revision}`,
            { method: "DELETE" },
          );
          if (result.deleted !== true || result.asset_id !== item.asset_id) {
            throw new Error("The Sound Archive did not confirm permanent deletion.");
          }
          successful.push(item);
        } catch (error) {
          failures.push({
            title: reviewItemLabel(kind, item),
            asset_id: item.asset_id,
            message: formatErrorForDisplay(
              error,
              "The recording could not be deleted safely.",
            ),
          });
        }
      }
      if (successful.length) {
        try {
          const response = await api(reviewRoute(kind, state.job.job_id), {
            method: "POST",
            body: JSON.stringify({
              action: "dismiss_deleted",
              asset_ids: successful.map((item) => item.asset_id),
              expected_metadata_revisions: {},
            }),
          });
          if (response.job?.job_id === state.job.job_id) {
            rememberReviewedBatch(kind, response.job);
          }
        } catch (_error) {
          try {
            const refreshed = await api(
              `api/batch-production/${kind === "phrases" ? "phrase-batches" : "sfx-batches"}/jobs/${state.job.job_id}`,
            );
            rememberReviewedBatch(kind, refreshed);
          } catch (refreshError) {
            failures.push({
              title: "Batch review list",
              asset_id: "",
              message: formatErrorForDisplay(
                refreshError,
                "The saved batch could not be refreshed after deletion.",
              ),
            });
          }
        }
        for (const item of successful) {
          reviewStateFor(kind).selected.delete(item.asset_id);
        }
      }
      let message = successful.length
        ? `Deleted ${successful.length} recording(s) from The Sound Archive.`
        : "No recordings were deleted.";
      if (failures.length) {
        message += ` ${failures.length} item(s) were not deleted: ${failures.slice(0, 3).map((failure) => (
          `${failure.title}${failure.asset_id ? ` (${failure.asset_id})` : ""}: ${failure.message}`
        )).join(" ")}`;
      }
      setReviewActionState(kind, { message });
    } finally {
      setReviewActionState(kind, { busy: false });
      refreshReviewDrawerInPlace(kind);
    }
  }

  function rememberVoicePhraseBatchJob(job) {
    if (!job || !job.job_id) return;
    if (
      voicePhraseBatchJob
      && voicePhraseBatchJob.job_id !== job.job_id
    ) {
      phraseReviewSelection.clear();
      showReviewedPhraseItems = false;
      phraseReviewActionMessage = "";
    }
    voicePhraseBatchJob = job;
    voicePhraseBatchRecentJobs = [
      job,
      ...voicePhraseBatchRecentJobs.filter(
        (previous) => previous.job_id !== job.job_id,
      ),
    ].slice(0, 10);
    try {
      window.localStorage.setItem(
        "boomyers.voicePhraseBatchId",
        job.job_id,
      );
    } catch (_error) {
      // The current page retains the job ID when browser storage is unavailable.
    }
  }

  async function createVoicePhrasePlan() {
    if (voicePhraseBatchBusy || !voicePhraseBatchFile) return;
    voicePhraseBatchBusy = true;
    voicePhraseBatchPlan = null;
    voicePhraseBatchError = "";
    renderProduction();
    try {
      const batch = await readBatchJson(voicePhraseBatchFile);
      if (Object.keys(batch).some((key) => key !== "phrases")) {
        throw new Error("The phrase batch JSON must contain only a phrases array.");
      }
      if (!Array.isArray(batch.phrases) || batch.phrases.length === 0) {
        throw new Error("The phrase batch JSON must contain one or more entries in its phrases array.");
      }
      if (batch.phrases.length > 40) {
        throw new Error("A batch can contain no more than 40 phrases. Split the JSON into smaller batches.");
      }
      voicePhraseBatchPlan = await api(
        "api/batch-production/phrase-batches/plan",
        {
          method: "POST",
          body: JSON.stringify({
            phrases: batch.phrases,
            tts_model: "gemini-3.8-flash-tts",
          }),
        },
      );
      voicePhraseBatchJob = null;
    } catch (error) {
      voicePhraseBatchError = formatErrorForDisplay(
        error,
        "The phrase file could not be checked.",
      );
    } finally {
      voicePhraseBatchBusy = false;
      renderProduction();
    }
  }

  async function startVoicePhraseBatch() {
    if (voicePhraseBatchBusy || !voicePhraseBatchPlan) return;
    const approve = document.getElementById(
      "voice-phrase-paid-approval",
    )?.checked === true;
    const maxRequests = Number(
      document.getElementById("voice-phrase-max-requests")?.value,
    );
    if (
      !approve
      || !Number.isInteger(maxRequests)
      || maxRequests < voicePhraseBatchPlan.request_count
      || maxRequests > 40
    ) {
      voicePhraseBatchError = "Approve this recording batch and set a request limit from the number needed through 40.";
      renderProduction();
      return;
    }
    voicePhraseBatchBusy = true;
    voicePhraseBatchError = "";
    renderProduction();
    try {
      rememberVoicePhraseBatchJob(await api(
        "api/batch-production/phrase-batches/jobs",
        {
          method: "POST",
          body: JSON.stringify({
            plan_hash: voicePhraseBatchPlan.plan_hash,
            approve_paid_spend: true,
            max_provider_requests: maxRequests,
          }),
        },
      ));
    } catch (error) {
      voicePhraseBatchError = formatErrorForDisplay(
        error,
        "The explicitly approved phrase batch could not be started.",
      );
    } finally {
      voicePhraseBatchBusy = false;
      renderProduction();
    }
  }

  async function loadLatestVoicePhraseBatchJob() {
    if (voicePhraseBatchJobsLoaded) return;
    voicePhraseBatchJobsLoaded = true;
    voicePhraseBatchRestoreError = "";
    try {
      const jobs = await api(
        "api/batch-production/phrase-batches/jobs",
      );
      voicePhraseBatchRecentJobs = Array.isArray(jobs) ? jobs : [];
      let savedId = "";
      try {
        savedId = window.localStorage.getItem(
          "boomyers.voicePhraseBatchId",
        ) || "";
      } catch (_error) {
        savedId = "";
      }
      const saved = voicePhraseBatchRecentJobs.find(
        (job) => job.job_id === savedId,
      );
      if (saved) {
        voicePhraseBatchJob = saved;
      } else if (voicePhraseBatchRecentJobs.length) {
        voicePhraseBatchJob = voicePhraseBatchRecentJobs[0];
      }
      renderProduction();
    } catch (error) {
      voicePhraseBatchRestoreError = formatErrorForDisplay(
        error,
        "Saved phrase batch progress could not be loaded.",
      );
      renderProduction();
    }
  }

  function scheduleVoicePhraseBatchProgress() {
    if (
      !voicePhraseBatchJob?.job_id
      || currentPage !== "production"
      || !["queued", "running"].includes(voicePhraseBatchJob.status)
    ) return;
    clearTimeout(voicePhraseBatchPollingTimer);
    voicePhraseBatchPollingTimer = setTimeout(async () => {
      const jobId = voicePhraseBatchJob?.job_id;
      if (!jobId) return;
      try {
        rememberVoicePhraseBatchJob(await api(
          `api/batch-production/phrase-batches/jobs/${jobId}`,
        ));
        voicePhraseBatchError = "";
      } catch (error) {
        voicePhraseBatchError = formatErrorForDisplay(
          error,
          "Phrase batch progress could not be refreshed.",
        );
      }
      renderProduction();
    }, 1500);
  }

  async function cancelVoicePhraseBatch() {
    if (!voicePhraseBatchJob?.job_id || voicePhraseBatchBusy) return;
    voicePhraseBatchBusy = true;
    voicePhraseBatchError = "";
    renderProduction();
    try {
      rememberVoicePhraseBatchJob(await api(
        `api/batch-production/phrase-batches/jobs/${voicePhraseBatchJob.job_id}/cancel`,
        { method: "POST", body: "{}" },
      ));
    } catch (error) {
      voicePhraseBatchError = formatErrorForDisplay(
        error,
        "The phrase batch could not be cancelled safely.",
      );
    } finally {
      voicePhraseBatchBusy = false;
      renderProduction();
    }
  }

  async function recoverVoicePhraseBatch() {
    if (!voicePhraseBatchJob?.job_id || voicePhraseBatchBusy) return;
    voicePhraseBatchBusy = true;
    voicePhraseBatchError = "";
    renderProduction();
    try {
      rememberVoicePhraseBatchJob(await api(
        `api/batch-production/phrase-batches/jobs/${voicePhraseBatchJob.job_id}/recover`,
        { method: "POST", body: "{}" },
      ));
    } catch (error) {
      voicePhraseBatchError = formatErrorForDisplay(
        error,
        "Saved provider audio could not be recovered locally.",
      );
    } finally {
      voicePhraseBatchBusy = false;
      renderProduction();
    }
  }

  async function approveVoicePhrase(item) {
    return runBatchReviewAction("phrases", "accept", [item]);
  }

  async function disableVoicePhrase(item) {
    return runBatchReviewAction("phrases", "disable", [item]);
  }

  function rememberSfxBatchJob(job) {
    if (!job || !job.job_id) return;
    if (sfxBatchJob && sfxBatchJob.job_id !== job.job_id) {
      sfxReviewSelection.clear();
      showReviewedSfxItems = false;
      sfxReviewActionMessage = "";
    }
    sfxBatchJob = job;
    sfxBatchRecentJobs = [
      job,
      ...sfxBatchRecentJobs.filter(
        (previous) => previous.job_id !== job.job_id,
      ),
    ].slice(0, 10);
    try {
      window.localStorage.setItem("boomyers.sfxBatchId", job.job_id);
    } catch (_error) {
      // The current page retains the job ID when browser storage is unavailable.
    }
  }

  async function createSfxBatchPlan() {
    if (sfxBatchBusy || !sfxBatchFile) return;
    sfxBatchBusy = true;
    sfxBatchPlan = null;
    sfxBatchError = "";
    renderProduction();
    try {
      const batch = await readBatchJson(sfxBatchFile);
      if (Object.keys(batch).some((key) => key !== "effects")) {
        throw new Error("The sound-effects JSON must contain only an effects array.");
      }
      if (!Array.isArray(batch.effects) || batch.effects.length === 0) {
        throw new Error("The sound-effects JSON must contain one or more entries in its effects array.");
      }
      if (batch.effects.length > 40) {
        throw new Error("A batch can contain no more than 40 effects. Split the JSON into smaller batches.");
      }
      sfxBatchPlan = await api(
        "api/batch-production/sfx-batches/plan",
        {
          method: "POST",
          body: JSON.stringify({ effects: batch.effects }),
        },
      );
      sfxBatchJob = null;
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "The sound-effects file could not be checked.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  async function startSfxBatch() {
    if (sfxBatchBusy || !sfxBatchPlan) return;
    const approve = document.getElementById("sfx-paid-approval")?.checked === true;
    const maxRequests = Number(
      document.getElementById("sfx-max-requests")?.value,
    );
    if (
      !approve
      || sfxBatchPlan.invalid_count !== 0
      || !Number.isInteger(maxRequests)
      || maxRequests < sfxBatchPlan.request_count
      || maxRequests > 40
    ) {
      sfxBatchError = "Correct every plan error, approve this batch, and set a request limit from the number needed through 40.";
      renderProduction();
      return;
    }
    sfxBatchBusy = true;
    sfxBatchError = "";
    renderProduction();
    try {
      const job = await api(
        "api/batch-production/sfx-batches/jobs",
        {
          method: "POST",
          body: JSON.stringify({
            plan_hash: sfxBatchPlan.plan_hash,
            approve_paid_spend: true,
            max_provider_requests: maxRequests,
          }),
        },
      );
      sfxBatchPlan = null;
      rememberSfxBatchJob(job);
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "The explicitly approved sound-effects batch could not be started.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  async function loadLatestSfxBatchJob() {
    if (sfxBatchJobsLoaded) return;
    sfxBatchJobsLoaded = true;
    sfxBatchRestoreError = "";
    try {
      const jobs = await api("api/batch-production/sfx-batches/jobs");
      sfxBatchRecentJobs = Array.isArray(jobs) ? jobs : [];
      let savedId = "";
      try {
        savedId = window.localStorage.getItem("boomyers.sfxBatchId") || "";
      } catch (_error) {
        savedId = "";
      }
      const saved = sfxBatchRecentJobs.find((job) => job.job_id === savedId);
      if (saved) {
        sfxBatchJob = saved;
      } else if (sfxBatchRecentJobs.length) {
        sfxBatchJob = sfxBatchRecentJobs[0];
      }
      renderProduction();
    } catch (error) {
      sfxBatchRestoreError = formatErrorForDisplay(
        error,
        "Saved sound-effects batch progress could not be loaded.",
      );
      renderProduction();
    }
  }

  async function refreshSfxBatchJob() {
    if (!sfxBatchJob?.job_id || sfxBatchBusy) return;
    sfxBatchBusy = true;
    sfxBatchError = "";
    renderProduction();
    try {
      rememberSfxBatchJob(await api(
        `api/batch-production/sfx-batches/jobs/${sfxBatchJob.job_id}`,
      ));
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "Sound Archive status could not be refreshed.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  function scheduleSfxBatchProgress() {
    if (
      !sfxBatchJob?.job_id
      || currentPage !== "production"
      || !["queued", "running"].includes(sfxBatchJob.status)
    ) return;
    clearTimeout(sfxBatchPollingTimer);
    sfxBatchPollingTimer = setTimeout(async () => {
      const jobId = sfxBatchJob?.job_id;
      if (!jobId) return;
      try {
        rememberSfxBatchJob(await api(
          `api/batch-production/sfx-batches/jobs/${jobId}`,
        ));
        sfxBatchError = "";
      } catch (error) {
        sfxBatchError = formatErrorForDisplay(
          error,
          "Sound-effects batch progress could not be refreshed.",
        );
      }
      renderProduction();
    }, 1500);
  }

  async function cancelSfxBatch() {
    if (!sfxBatchJob?.job_id || sfxBatchBusy) return;
    sfxBatchBusy = true;
    sfxBatchError = "";
    renderProduction();
    try {
      rememberSfxBatchJob(await api(
        `api/batch-production/sfx-batches/jobs/${sfxBatchJob.job_id}/cancel`,
        { method: "POST", body: "{}" },
      ));
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "The sound-effects batch could not be cancelled safely.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  async function recoverSfxBatch() {
    if (!sfxBatchJob?.job_id || sfxBatchBusy) return;
    sfxBatchBusy = true;
    sfxBatchError = "";
    renderProduction();
    try {
      rememberSfxBatchJob(await api(
        `api/batch-production/sfx-batches/jobs/${sfxBatchJob.job_id}/recover`,
        { method: "POST", body: "{}" },
      ));
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "The saved sound-effect audio could not be recovered locally.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  async function approveSfxAsset(item) {
    return runBatchReviewAction("sfx", "accept", [item]);
  }

  async function disableSfxAsset(item) {
    return runBatchReviewAction("sfx", "disable", [item]);
  }

  async function enableSfxAsset(item) {
    if (
      sfxBatchBusy
      || !item?.enable_endpoint
      || !Number.isInteger(item.metadata_revision)
    ) return;
    sfxBatchBusy = true;
    sfxBatchError = "";
    renderProduction();
    try {
      const enabled = await api(item.enable_endpoint, {
        method: "POST",
        body: "{}",
        headers: {
          "If-Match": `"${item.metadata_revision}"`,
        },
      });
      if (enabled.enabled !== true) {
        throw new Error("The Sound Archive did not confirm that the effect was enabled.");
      }
      rememberSfxBatchJob(await api(
        `api/batch-production/sfx-batches/jobs/${sfxBatchJob.job_id}`,
      ));
    } catch (error) {
      sfxBatchError = formatErrorForDisplay(
        error,
        "The sound effect could not be enabled.",
      );
    } finally {
      sfxBatchBusy = false;
      renderProduction();
    }
  }

  async function importSavedPackage() {
    if (
      batchBusy
      || !batchJob?.job_id
      || !batchJob.package_available
      || batchJob.import_status === "ready"
    ) return;
    batchBusy = true;
    batchError = "";
    renderProduction();
    try {
      const response = await api(
        `api/batch-production/jobs/${batchJob.job_id}/import`,
        { method: "POST" },
      );
      rememberBatchJob(response.job);
    } catch (error) {
      batchError = formatErrorForDisplay(
        error,
        "The saved package could not be imported.",
      );
    } finally {
      batchBusy = false;
      renderProduction();
    }
  }

  async function readBatchJson(file) {
    if (!file) return undefined;
    if (file.size === 0) {
      throw new Error("The selected JSON file is empty.");
    }
    const content = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("The selected JSON file could not be read."));
      reader.onload = () => {
        if (typeof TextDecoder !== "function") {
          reject(new Error("This browser cannot decode the selected JSON file as UTF-8."));
          return;
        }
        try {
          resolve(new TextDecoder("utf-8", { fatal: true }).decode(reader.result));
        } catch (_error) {
          reject(new Error("The selected JSON file is not valid UTF-8."));
        }
      };
      reader.readAsArrayBuffer(file);
    });
    const text = content.replace(/^\uFEFF/, "");
    if (!text.trim()) {
      throw new Error("The selected JSON file is empty.");
    }
    let value;
    try {
      value = JSON.parse(text);
    } catch (error) {
      if (error instanceof SyntaxError) {
        throw new Error(
          "The selected file is not valid JSON. Correct its punctuation or structure and choose it again.",
        );
      }
      throw error;
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error("The selected JSON file must contain a JSON object.");
    }
    return value;
  }

  async function createBatchPlan() {
    if (batchBusy || !batchAdventureFile) return;
    batchBusy = true;
    batchPlan = null;
    batchError = "";
    renderProduction();
    try {
      const adventure = await readBatchJson(batchAdventureFile);
      const production = await readBatchJson(batchProductionFile) || {};
      production.character_tts_model ||= "gemini-3.8-flash-tts";
      production.operator_tts_model ||= "gemini-3.8-flash-tts";
      production.voice_reuse_mode = voiceReuseMode || "mix";
      if (batchAudioScriptFile) {
        if (production.audio_script) {
          throw new Error("Provide the authored audio script in one file only.");
        }
        production.audio_script = await readBatchJson(batchAudioScriptFile);
      }
      batchPlan = await api("api/batch-production/plan", {
        method: "POST",
        body: JSON.stringify({ adventure, production }),
      });
      batchJob = null;
    } catch (error) {
      batchError = formatErrorForDisplay(
        error,
        "The story could not be checked.",
      );
    } finally {
      batchBusy = false;
      renderProduction();
    }
  }

  function selectedBatchMode() {
    return batchJob?.status === "paused"
      ? (batchJob.mode || "offline-assets")
      : batchMode;
  }

  async function startBatchJob() {
    if (batchBusy || !batchPlan) return;
    const mode = selectedBatchMode();
    const approve = document.getElementById("batch-paid-approval")?.checked === true;
    const maxRequests = Number(document.getElementById("batch-max-requests")?.value);
    if (mode === "execute" && (!approve || !Number.isInteger(maxRequests) || maxRequests < batchPlan.request_count)) {
      batchError = "Paid story production needs the approval checkbox and a request limit at least as high as the planned count.";
      renderProduction();
      return;
    }
    batchBusy = true;
    batchError = "";
    renderProduction();
    try {
      rememberBatchJob(await api("api/batch-production/jobs", {
        method: "POST",
        body: JSON.stringify({
          plan_hash: batchPlan.plan_hash,
          mode,
          approve_paid_spend: mode === "execute" && approve,
          max_provider_requests: Number.isInteger(maxRequests) ? maxRequests : 0,
        }),
      }));
      scheduleBatchProgress();
    } catch (error) {
      batchError = formatErrorForDisplay(error, "The batch could not be started.");
    } finally {
      batchBusy = false;
      renderProduction();
    }
  }

  async function resumeBatchJob() {
    if (batchBusy || !batchJob?.job_id) return;
    const mode = batchJob.mode || "mock";
    const approve = document.getElementById("batch-paid-approval")?.checked === true;
    const maxRequests = Number(document.getElementById("batch-max-requests")?.value);
    const requestBudget = batchResumeRequestBudget(batchJob);
    if (
      mode === "execute"
      && (
        !approve
        || !Number.isInteger(maxRequests)
        || maxRequests > 10000
        || maxRequests < requestBudget.minimum
      )
    ) {
      batchError = (
        `Resume needs explicit approval and a cumulative limit of at least `
        + `${requestBudget.used} already used + ${requestBudget.remaining} remaining `
        + `= ${requestBudget.minimum} requests.`
      );
      renderProduction();
      return;
    }
    batchBusy = true;
    batchError = "";
    renderProduction();
    try {
      rememberBatchJob(await api(`api/batch-production/jobs/${batchJob.job_id}/resume`, {
        method: "POST",
        body: JSON.stringify({
          plan_hash: batchJob.plan_hash,
          approve_paid_spend: mode === "execute" && approve,
          max_provider_requests: maxRequests,
        }),
      }));
      scheduleBatchProgress();
    } catch (error) {
      batchError = formatErrorForDisplay(
        error,
        "The paused batch could not be resumed.",
      );
    } finally {
      batchBusy = false;
      renderProduction();
    }
  }

  async function batchAction(action) {
    if (batchBusy || !batchJob?.job_id) return;
    batchBusy = true;
    batchError = "";
    try {
      rememberBatchJob(await api(
        `api/batch-production/jobs/${batchJob.job_id}/${action}`,
        { method: "POST" },
      ));
    } catch (error) {
      batchError = formatErrorForDisplay(
        error,
        `The batch could not be ${action}ed.`,
      );
    } finally {
      batchBusy = false;
      renderProduction();
    }
  }

  function pauseBatchJob() { return batchAction("pause"); }
  function cancelBatchJob() { return batchAction("cancel"); }

  function rememberBatchJob(job) {
    if (!job || typeof job !== "object" || typeof job.job_id !== "string") {
      batchJob = job;
      return;
    }
    const savedJob = batchRecentJobs.find((saved) => saved.job_id === job.job_id);
    batchJob = { ...(savedJob || {}), ...job };
    batchRecentJobs = [
      batchJob,
      ...batchRecentJobs.filter((saved) => saved.job_id !== job.job_id),
    ].slice(0, 10);
  }

  async function loadLatestBatchJob() {
    batchJobsLoaded = true;
    batchRestoreError = "";
    try {
      const response = await api("api/batch-production/latest");
      if (
        !response
        || !Object.prototype.hasOwnProperty.call(response, "job")
        || (response.job !== null && typeof response.job !== "object")
      ) {
        throw new Error("The saved production-job response was invalid.");
      }
      batchRecentJobs = Array.isArray(response.recent_jobs)
        ? response.recent_jobs.filter(
          (job) => job && typeof job === "object" && typeof job.job_id === "string",
        )
        : [];
      if (!batchJob && response.job) rememberBatchJob(response.job);
    } catch (error) {
      batchRestoreError = formatErrorForDisplay(
        error,
        "The latest saved job is unavailable.",
      );
    }
    if (currentPage === "production") renderProduction();
  }

  function scheduleBatchProgress() {
    if (!batchJob?.job_id || currentPage !== "production") return;
    clearTimeout(batchPollingTimer);
    batchPollingTimer = setTimeout(async () => {
      const jobId = batchJob?.job_id;
      if (!jobId || currentPage !== "production") return;
      try {
        const progress = await api(`api/batch-production/jobs/${jobId}/progress`);
        if (batchJob?.job_id !== jobId) return;
        rememberBatchJob(progress);
        if (currentPage === "production") renderProduction();
      } catch (error) {
        batchError = formatErrorForDisplay(
          error,
          "Batch progress is temporarily unavailable.",
        );
        if (currentPage === "production") renderProduction();
      }
    }, 1000);
  }

  function formatBytes(value) {
    if (value < 1024) return `${value} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
    return `${(value / (1024 * 1024)).toFixed(1)} MiB`;
  }

  async function importSelectedPackages() {
    if (busy || !selectedPackages.length) return;
    const chosen = selectedPackages.slice();
    busy = true;
    renderProduction();
    const importContainer = document.getElementById("import-results");
    importContainer?.append(node("p", "processing-message", "Validating and importing each package…"));
    try {
      const form = new FormData();
      for (const selected of chosen) form.append("packages", selected.file, selected.file.name);
      const result = await api("api/boomyers/import", {
        method: "POST",
        body: form,
      });
      invalidateShowrunnerBriefCache();
      selectedPackages = [];
      importReportAvailable = true;
      randomCatalog = null;
      let refreshError = null;
      try {
        state = await loadState();
      } catch (error) {
        refreshError = error;
      }
      busy = false;
      renderProduction();
      showImportResults(result);
      const hasPackageIssues = (result.summary?.rejected || 0) > 0
        || (result.summary?.incomplete || 0) > 0;
      if (refreshError) {
        notify(
          `Import processing returned its package results, but the library refresh failed: ${refreshError.message} Download the import report and retry the page refresh.`,
          "warning",
          true,
        );
      } else {
        notify(
          hasPackageIssues
            ? "Import finished with rejected or incomplete packages. Review the field-level reason shown for each package."
            : "Package checks completed. Review each package result.",
          hasPackageIssues ? "warning" : "success",
          true,
        );
      }
    } catch (error) {
      invalidateShowrunnerBriefCache();
      busy = false;
      renderProduction();
      if (error.status === undefined) {
        importReportAvailable = true;
        notify(
          `The import response was interrupted, so its outcome is uncertain. Do not repeat the upload until you review the Import Report; accepted packages remain preserved.`,
          "error",
          true,
        );
      } else {
        notify(formatErrorForDisplay(error), "error", true);
      }
    } finally {
      busy = false;
    }
  }

  function showImportResults(result) {
    const content = node("div");
    const summary = result.summary || {};
    content.append(node("p", "body-copy", `${summary.imported || 0} imported or already available · ${summary.rejected || 0} rejected or conflicting · ${summary.incomplete || 0} incomplete.`));
    for (const item of result.results || []) {
      const passed = ["imported", "already_available"].includes(item.import_operation_status);
      const outcome = node("section", `import-result ${passed ? "success" : "failure"}`);
      outcome.append(
        node("h3", "", `Package ${item.package_index}: ${item.package_id}`),
        node("p", "", `Import: ${item.import_operation_status} · Validation: ${item.validation_status} · Publication: ${item.publication_status} · Playback: ${item.playback_readiness}`),
      );
      if (item.history_ledger_status) {
        outcome.append(node(
          "p",
          item.history_ledger_status === "unavailable" ? "state-warning" : "muted-copy",
          `History ledger: ${item.history_ledger_status}`,
        ));
      }
      if (item.history_ledger_warning) {
        outcome.append(node("p", "availability-note", item.history_ledger_warning));
      }
      if (item.failed_condition) {
        const condition = item.failed_condition;
        outcome.append(
          node(
            "p",
            "",
            `Failure reason: ${condition.reason || "The package did not pass validation."}`,
          ),
          node(
            "p",
            "",
            `Stage: ${condition.stage || "validation"} · Field: ${condition.field || "not identified"}`,
          ),
          node("p", "", `Expected: ${condition.expected || "not specified"} · Actual: ${condition.actual || "not specified"}`),
        );
      }
      outcome.append(node("p", "", `What to do next: ${item.next_action}`));
      content.append(outcome);
    }
    setDialog({
      icon: summary.rejected || summary.incomplete ? "warning" : "check",
      title: "Prepared package import results",
      content,
      actions: [
        {
          label: "View Report",
          className: "button-secondary",
          onClick: () => viewPlainTextReport(
            "api/boomyers/import/report",
            "Prepared Adventure Import Report",
          ),
        },
        {
          label: "Download Report",
          className: "button-secondary",
          onClick: () => {
            dialog.close();
            downloadFile("api/boomyers/import/report", "prepared-adventure-support-report.txt");
          },
        },
        { label: "Close", className: "button-primary", onClick: () => dialog.close() },
      ],
    });
  }

  async function chooseChristmasPackage(item, renderAfter = true) {
    if (busy) return;
    christmasPackageChoice = {
      adventure_id: item.adventure_id,
      revision: item.revision,
    };
    busy = true;
    try {
      const query = new URLSearchParams({
        adventure_id: item.adventure_id,
        revision: String(item.revision),
        transport: christmasTransport,
      });
      const result = await api(`api/boomyers/christmas/readiness?${query}`);
      state.christmas_readiness = result.readiness;
      state.christmas_readiness_transport = christmasTransport;
    } catch (error) {
      notify(`Readiness could not be refreshed: ${error.message}`, "error", true);
    } finally {
      busy = false;
      if (renderAfter) render();
    }
  }

  function christmasPackageRequest(item, extra = {}) {
    return {
      adventure_id: item.adventure_id,
      revision: item.revision,
      ...extra,
    };
  }

  function updateApplicationState(nextState) {
    if (typeof nextState?.owner_controls_available === "boolean") {
      ownerControlsAvailable = nextState.owner_controls_available;
    }
    if (!specialRingService && nextState?.owner_mobile_notification_service) {
      specialRingService = nextState.owner_mobile_notification_service;
    }
    if (
      !specialCallImageLoaded
      && typeof nextState?.owner_mobile_notification_image_url === "string"
    ) {
      specialCallImageUrl = nextState.owner_mobile_notification_image_url;
      specialCallImageLoaded = true;
    }
    state = nextState;
    if (state && typeof state === "object") {
      state.owner_controls_available = ownerControlsAvailable;
      if (state.christmas_readiness) {
        state.christmas_readiness_transport = "home_assistant";
      }
    }
  }

  function confirmPublishChristmas(item) {
    confirmAction({
      icon: "package",
      title: "Publish this special package?",
      message: "The validated special revision will become explicitly published and enabled. This does not start a game or change owner arming; scheduled delivery remains disabled in this release.",
      confirm: "Publish Special Package",
      onConfirm: async () => {
        const result = await api("api/boomyers/christmas/publish", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(christmasPackageRequest(item, {
            confirm: true,
            transport: christmasTransport,
          })),
        });
        updateApplicationState(result.state);
        christmasPackageChoice = {
          adventure_id: item.adventure_id,
          revision: item.revision,
        };
        notify("The special package is published and enabled; it remains disarmed.", "success", true);
        render();
      },
    });
  }

  function applyLocalSoundcheckReadiness() {
    const readiness = state?.christmas_readiness;
    if (
      !readiness
      || readiness.adventure_id !== christmasSoundcheck?.adventure_id
      || readiness.revision !== christmasSoundcheck?.revision
      || !readiness.checks
    ) return;
    readiness.checks.rehearsal_complete = true;
    readiness.ready = Object.values(readiness.checks).every((check) => check === true);
  }

  async function playChristmasSoundcheckAudio() {
    if (
      state?.silent_test_mode
      || !christmasSoundcheck?.audio_url
      || !["ready", "audio_blocked"].includes(christmasSoundcheck.status)
    ) {
      return;
    }
    setAudioSource(christmasSoundcheck.audio_url);
    soundcheckAudioToken = audioToken();
    try {
      await audio.play();
      christmasSoundcheck = {
        ...christmasSoundcheck,
        status: "playing",
        message: "Playing generic operator audio only; the Christmas package is not streamed.",
      };
      render();
    } catch {
      christmasSoundcheck = {
        ...christmasSoundcheck,
        status: "audio_blocked",
        message: "Browser audio was blocked. Use Play Generic Soundcheck Audio to try once from this screen.",
      };
      render();
    }
  }

  async function runChristmasSoundcheck(item) {
    if (busy) return;
    busy = true;
    let startLocalPlayback = false;
    try {
      const result = await api("api/boomyers/christmas/soundcheck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(christmasPackageRequest(item, {
          transport: christmasTransport,
          action_id: createActionId(),
          state_version: state.state_version,
        })),
      });
      if (christmasTransport === "home_assistant") {
        christmasSoundcheck = {
          adventure_id: item.adventure_id,
          revision: item.revision,
          transport: christmasTransport,
          status: "ready",
          audio_url: result.audio_url,
          message: result.message,
        };
        soundcheckAudioToken = result.audio_url.split("/").pop() || "";
        startLocalPlayback = true;
      } else {
        pendingDelivery = result.delivery || null;
        christmasSoundcheck = {
          adventure_id: item.adventure_id,
          revision: item.revision,
          transport: christmasTransport,
          status: "requested",
          message: "Telephone handoff requested. Readiness is recorded only after a playback-completed callback.",
        };
        deliveryPollCount = 0;
        currentPage = "delivery";
        window.history.pushState({ page: "delivery" }, "", "#delivery");
        scheduleDeliveryPoll();
      }
      notify(
        result.message || "The generic operator soundcheck was requested.",
        "success",
        true,
      );
    } catch (error) {
      notify(
        formatErrorForDisplay(error),
        "error",
        true,
      );
    } finally {
      busy = false;
      render();
    }
    if (startLocalPlayback && christmasSoundcheck?.audio_url) {
      void playChristmasSoundcheckAudio();
    }
  }

  function confirmArmChristmas(item) {
    confirmAction({
      icon: "warning",
      title: "Arm Christmas Eve?",
      message: "This records owner arming for the validated, rehearsed revision. Scheduled delivery is disabled in this release; no call or automatic gameplay will occur.",
      confirm: "Arm Christmas Eve",
      onConfirm: async () => {
        const result = await api("api/boomyers/christmas/arm", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(christmasPackageRequest(item, {
            confirm: true,
            transport: christmasTransport,
          })),
        });
        updateApplicationState(result.state);
        notify("Owner arming is saved. Scheduled delivery remains disabled in this release.", "success", true);
        render();
      },
    });
  }

  function confirmDisarmChristmas() {
    confirmAction({
      icon: "warning",
      title: "Disarm Christmas Eve?",
      message: "Remove the saved owner-arming state for this special. Scheduled delivery is disabled in this release.",
      confirm: "Disarm",
      destructive: true,
      onConfirm: async () => {
        const result = await api("api/boomyers/christmas/disarm", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: true }),
        });
        updateApplicationState(result.state);
        notify("Christmas Eve is disarmed. Scheduled delivery remains disabled.", "success", true);
        render();
      },
    });
  }

  function renderChristmas() {
    app.append(sectionHeading(
      "gift",
      "Christmas Eve",
      "Protected prepared-special publication, spoiler-free soundcheck, and owner arming. Home Assistant mobile arming does not require physical telephone origination; scheduled delivery remains disabled.",
    ));
    const readiness = state.christmas_readiness || {
      checks: {},
      packages: [],
      ready: false,
      armed: false,
    };
    const packages = Array.isArray(readiness.packages) ? readiness.packages : [];
    const selected = packages.find((item) => (
      item.adventure_id === christmasPackageChoice?.adventure_id
      && item.revision === christmasPackageChoice?.revision
    )) || packages.find((item) => (
      item.adventure_id === readiness.adventure_id
      && item.revision === readiness.revision
    )) || (packages.length === 1 ? packages[0] : null);
    if (selected && !christmasPackageChoice) {
      christmasPackageChoice = {
        adventure_id: selected.adventure_id,
        revision: selected.revision,
      };
    }
    const readinessMatchesSelection = Boolean(
      selected
      && readiness.adventure_id === selected.adventure_id
      && readiness.revision === selected.revision
    );
    const checks = readinessMatchesSelection ? readiness.checks || {} : {};
    const statusCard = card("Special-event readiness", null);
    statusCard.append(
      node(
        "p",
        "body-copy",
        selected
          ? `Selected package revision ${selected.revision}. Story content is never shown in readiness status.`
          : "No Christmas special package is available to inspect.",
      ),
    );
    if (packages.length > 1) {
      const packageChoices = node("div", "christmas-package-choices");
      for (const item of packages) {
        const active = selected
          && item.adventure_id === selected.adventure_id
          && item.revision === selected.revision;
        const choice = button(
          `${item.adventure_id} · revision ${item.revision}`,
          `button button-secondary christmas-package-choice${active ? " is-selected" : ""}`,
          () => void chooseChristmasPackage(item),
          { disabled: busy },
        );
        choice.setAttribute("aria-pressed", active ? "true" : "false");
        packageChoices.append(choice);
      }
      statusCard.append(packageChoices);
    }
    const labels = {
      package_present: "Valid special package is present",
      integrity_valid: "Manifest hashes match every package file",
      audio_ready: "Required local WAV recordings pass validation; no review is pending",
      reviews_approved: "Editorial and puzzle reviews are approved by distinct reviewers",
      published_enabled: "Special package is explicitly published and enabled",
      transport_safety_ready: christmasTransport === "home_assistant"
        ? "Home Assistant delivery is healthy; no active game or Silent Test Mode"
        : "Selected telephone safety settings and destination are ready; no game is active",
      rehearsal_complete: "Spoiler-free operator soundcheck completed for this exact revision",
    };
    const checksList = node("div", "christmas-readiness-list");
    for (const [checkId, label] of Object.entries(labels)) {
      const ready = checks[checkId] === true;
      const check = node(
        "div",
        `christmas-readiness-check ${ready ? "is-ready" : "is-blocked"}`,
      );
      check.append(
        svgIcon(ready ? "check" : "warning", 20),
        node("span", "", label),
        node("strong", "", ready ? "Ready" : "Blocked"),
      );
      checksList.append(check);
    }
    statusCard.append(checksList);

    const canPublish = Boolean(
      selected
      && readinessMatchesSelection
      && ["package_present", "integrity_valid", "audio_ready", "reviews_approved"]
        .every((checkId) => checks[checkId] === true)
      && checks.published_enabled !== true,
    );
    const publish = button(
      "Publish Special Package",
      "button button-primary",
      () => selected && confirmPublishChristmas(selected),
      { disabled: busy || !canPublish },
    );
    statusCard.append(publish);

    const activeStatus = state.active_adventure?.status;
    const noActiveGame = !["active", "paused"].includes(activeStatus);
    const canSoundcheck = Boolean(
      selected
      && readinessMatchesSelection
      && checks.published_enabled === true
      && noActiveGame
      && !state.current_delivery,
    );
    const rehearsalCard = card("Spoiler-free soundcheck", null);
    rehearsalCard.append(
      node("p", "body-copy", "Choose a transport. Mobile Player uses local Home Assistant playback and does not require enabling physical telephone origination. The soundcheck plays only generic local operator test audio; no Christmas package text or audio is opened or played."),
    );
    const transportSelector = node("div", "christmas-transport-selector");
    const transportChoices = [
      ["home_assistant", "Mobile Player"],
      ["linphone", "Configured Linphone test extension"],
      ["physical_telephone", "Physical Telephone"],
    ];
    for (const [transport, label] of transportChoices) {
      const destination = state.delivery_destinations?.[transport];
      const enabled = transport === "home_assistant"
        ? destination?.available === true
        : destination?.enabled === true;
      const choice = button(
        label,
        `button button-secondary christmas-transport-choice${christmasTransport === transport ? " is-selected" : ""}`,
        () => {
          christmasTransport = transport;
          if (selected) void chooseChristmasPackage(selected);
          else render();
        },
        { disabled: !enabled || busy },
      );
      choice.setAttribute("aria-pressed", christmasTransport === transport ? "true" : "false");
      transportSelector.append(choice);
    }
    rehearsalCard.append(transportSelector);
    if (christmasSoundcheck) {
      const soundcheckMatchesSelection = (
        christmasSoundcheck.adventure_id === selected?.adventure_id
        && christmasSoundcheck.revision === selected?.revision
      );
      if (soundcheckMatchesSelection) {
        rehearsalCard.append(
          statusRow(
            "Soundcheck",
            christmasSoundcheck.message || christmasSoundcheck.status,
            christmasSoundcheck.status === "completed"
              ? "state-positive"
              : "state-warning",
          ),
        );
        if (
          christmasSoundcheck.transport === "home_assistant"
          && ["ready", "audio_blocked"].includes(christmasSoundcheck.status)
        ) {
          rehearsalCard.append(button(
            "Play Generic Soundcheck Audio",
            "button-secondary button-wide",
            () => void playChristmasSoundcheckAudio(),
            { disabled: busy || state.silent_test_mode === true },
          ));
        }
      }
    }
    rehearsalCard.append(button(
      "Run Spoiler-Free Soundcheck",
      "button button-primary",
      () => selected && void runChristmasSoundcheck(selected),
      { disabled: busy || !canSoundcheck || state.silent_test_mode === true },
    ));

    const armCard = card("Owner arming control", null);
    armCard.append(
      node(
        "p",
        "body-copy",
        "Arming is saved only for this exact valid revision. Scheduled delivery is disabled in this release; arming does not place a call.",
      ),
    );
    const armed = readiness.armed === true
      || packages.some((item) => item.armed === true);
    const anotherRevisionArmed = packages.some((item) => (
      item.armed === true
      && (
        item.adventure_id !== selected?.adventure_id
        || item.revision !== selected?.revision
      )
    ));
    if (armed) {
      armCard.append(button(
        "Disarm",
        "button button-danger",
        confirmDisarmChristmas,
        { disabled: busy },
      ));
    } else {
      armCard.append(button(
        "Arm Christmas Eve (24 Dec, 20:00)",
        "button button-primary",
        () => selected && confirmArmChristmas(selected),
        {
          disabled: busy
            || !readinessMatchesSelection
            || readiness.ready !== true
            || anotherRevisionArmed,
        },
      ));
    }
    const directPackage = publishedChristmasPackages().find((item) => (
      selected
      && item.adventure_id === selected.adventure_id
      && item.revision === selected.revision
    ));
    const directCard = directPackage ? card("Direct owner launch", null) : null;
    if (directCard) {
      directCard.append(
        node(
          "p",
          "body-copy",
          "Open this published local adventure directly in The Telephone. This does not place an incoming call or send a mobile notification.",
        ),
      );
      const playNow = button(
        "Play Now in The Telephone",
        "button button-primary button-wide",
        () => void startChristmasDirect(directPackage, playNow),
        { disabled: busy },
      );
      directCard.append(playNow);
    }
    app.append(statusCard, rehearsalCard, armCard);
    if (directCard) app.append(directCard);
  }

  function showSpecialCallConflict() {
    setDialog({
      icon: "phone",
      title: "Another call may be in progress",
      content: node(
        "p", "body-copy",
        "The saved call has not been changed. What to do next: Wait for playback to finish, or resume or deliberately end the existing call before requesting a ring test.",
      ),
      actions: [{ label: "Close", className: "button-primary", onClick: () => dialog.close() }],
    });
  }

  async function discoverSpecialRingServices() {
    if (busy) return;
    busy = true;
    try {
      const result = await api("api/boomyers/mobile-notification-services");
      if (!result.available || !result.services.length) {
        notify(`${result.message} What to do next: ${result.next_action}`, "warning", true);
        return;
      }
      chooseOne(
        "Choose a mobile notification service",
        result.services.map((value) => ({ value, label: value })),
        specialRingService,
        (value) => {
          specialRingService = value;
          render();
        },
        "phone",
      );
    } catch (error) {
      notify(formatErrorForDisplay(error, "Mobile service discovery is unavailable."), "error", true);
    } finally {
      busy = false;
    }
  }

  function specialPackageLabel(adventureId, optional = false) {
    if (!adventureId && optional) return "No lead-in (optional)";
    const item = (specialDispatchPackages || []).find(
      (candidate) => candidate.adventure_id === adventureId,
    );
    return item
      ? `${item.title} · ${item.status || "Active special"} · revision ${item.revision}`
      : "Choose a prepared special call";
  }

  async function chooseSpecialPackage(target, optional = false) {
    if (busy) return;
    try {
      const result = await api("api/boomyers/special-dispatch/adventures");
      specialDispatchPackages = Array.isArray(result.adventures)
        ? result.adventures
        : [];
      const options = specialDispatchPackages.map((item) => ({
        value: item.adventure_id,
        label: item.title,
        meta: `${item.status || "Active special"} · revision ${item.revision} · difficulty ${item.difficulty}`,
      }));
      if (optional) {
        options.unshift({
          value: "",
          label: "No lead-in",
          meta: "Start the main call directly.",
        });
      }
      if (!specialDispatchPackages.length && !optional) {
        notify("No prepared special calls are available. What to do next: Keep special events inactive until their separate readiness phase is approved.", "warning", true);
        return;
      }
      chooseOne(
        optional ? "Choose an optional lead-in" : "Choose a prepared special call",
        options,
        optional && !specialTutorialId
          ? ""
          : target === "main" ? specialMainId : specialTutorialId,
        (value) => {
          if (target === "main") specialMainId = value;
          else specialTutorialId = value;
          render();
        },
        "phone",
      );
    } catch (error) {
      notify(formatErrorForDisplay(error, "Special-call choices are unavailable."), "error", true);
    }
  }

  async function refreshManagedSpecialEvents(renderAfter = true) {
    if (managedSpecialEventsLoading) return;
    managedSpecialEventsLoading = true;
    managedSpecialEventsError = "";
    if (renderAfter) render();
    try {
      const result = await api("api/boomyers/special-events");
      if (!Array.isArray(result.special_events)) {
        throw new Error("The special-event list was not valid.");
      }
      managedSpecialEvents = result.special_events;
    } catch (error) {
      managedSpecialEventsError = formatErrorForDisplay(
        error,
        "Validated non-Christmas special packages could not be loaded.",
      );
    } finally {
      managedSpecialEventsLoading = false;
      if (renderAfter) render();
    }
  }

  function confirmActivateManagedSpecial(item) {
    confirmAction({
      icon: "package",
      title: "Activate this special for calls?",
      message: `${item.title} will be explicitly published and made available to owner-only special mobile dispatch. It stays out of normal menus and Random Surprise.`,
      confirm: "Activate for Special Calls",
      onConfirm: async () => {
        const result = await api("api/boomyers/special-events/activate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            adventure_id: item.adventure_id,
            revision: item.revision,
            confirm: true,
          }),
        });
        if (result.special?.active_for_dispatch !== true) {
          throw new Error("The special was not confirmed active for dispatch.");
        }
        specialDispatchPackages = null;
        await refreshManagedSpecialEvents(false);
        notify("The special is active for owner-only special calls.", "success", true);
        render();
      },
    });
  }

  function confirmDeactivateManagedSpecial(item) {
    confirmAction({
      icon: "warning",
      title: "Deactivate this special?",
      message: `${item.title} will be removed from special-call choices. An active or paused game using this special must finish before it can be deactivated.`,
      confirm: "Deactivate",
      destructive: true,
      onConfirm: async () => {
        await api("api/boomyers/special-events/deactivate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            adventure_id: item.adventure_id,
            revision: item.revision,
            confirm: true,
          }),
        });
        specialDispatchPackages = null;
        if (specialTutorialId === item.adventure_id) specialTutorialId = "";
        if (specialMainId === item.adventure_id) specialMainId = "";
        await refreshManagedSpecialEvents(false);
        notify("The special is no longer available for special calls.", "success", true);
        render();
      },
    });
  }

  function renderManagedSpecialEvents() {
    if (!ownerControlsAvailable) return null;
    const drawer = node("details", "production-drawer");
    drawer.open = managedSpecialEventsOpen;
    drawer.append(
      node("summary", "", "Manage Non-Christmas Special Calls"),
    );
    drawer.addEventListener("toggle", () => {
      if (drawer.open === managedSpecialEventsOpen) return;
      managedSpecialEventsOpen = drawer.open;
      if (drawer.open && managedSpecialEvents === null) {
        void refreshManagedSpecialEvents();
      }
    });
    drawer.append(
      node(
        "p",
        "muted-copy",
        "Only validated non-Christmas specials are listed. Activation never adds a special to the ordinary library, theme menus, or Random Surprise.",
      ),
      button(
        managedSpecialEventsLoading ? "Refreshing Special List…" : "Refresh Special List",
        "button-secondary button-wide",
        () => void refreshManagedSpecialEvents(),
        { disabled: managedSpecialEventsLoading || busy },
      ),
    );
    if (managedSpecialEventsError) {
      const error = node("p", "state-warning", managedSpecialEventsError);
      error.setAttribute("role", "alert");
      drawer.append(error);
    } else if (managedSpecialEventsLoading && managedSpecialEvents === null) {
      drawer.append(node("p", "muted-copy", "Loading validated local specials…"));
    } else if (managedSpecialEvents === null) {
      drawer.append(node("p", "muted-copy", "Open this section to load validated local specials."));
    } else if (!managedSpecialEvents.length) {
      drawer.append(node("p", "muted-copy", "No validated non-Christmas special revisions are imported."));
    } else {
      for (const item of managedSpecialEvents) {
        const packageCard = card(`${item.title} · revision ${item.revision}`, null);
        packageCard.append(
          statusRow("Difficulty", item.difficulty || "Unavailable"),
          statusRow(
            "Publication",
            item.publication_status === "published"
              ? "Published"
              : "Awaiting explicit publication",
          ),
          statusRow("Enabled", item.enabled ? "Yes" : "No"),
          statusRow(
            "Special-call dispatch",
            item.active_for_dispatch ? "Active" : "Inactive",
            item.active_for_dispatch ? "state-positive" : "state-warning",
          ),
          item.active_for_dispatch
            ? button(
              "Deactivate",
              "button button-danger button-wide",
              () => confirmDeactivateManagedSpecial(item),
              { disabled: busy || managedSpecialEventsLoading },
            )
            : button(
              "Activate for Special Calls",
              "button button-primary button-wide",
              () => confirmActivateManagedSpecial(item),
              { disabled: busy || managedSpecialEventsLoading },
            ),
        );
        drawer.append(packageCard);
      }
    }
    return drawer;
  }

  async function sendSpecialRingTest() {
    if (busy) return;
    if (state?.active_adventure && ["active", "paused"].includes(state.active_adventure.status)) {
      showSpecialCallConflict();
      return;
    }
    if (!/^notify\.mobile_app_[A-Za-z0-9_]{1,80}$/.test(specialRingService)) {
      notify("Choose a valid mobile service. What to do next: Find or enter a notify.mobile_app_* service.", "warning", true);
      return;
    }
    if (
      specialCallMode === "tutorial_only" && !specialTutorialId
      || specialCallMode === "live_special" && !specialMainId
    ) {
      notify("Choose the special call first. What to do next: Open the picker and select an available call.", "warning", true);
      return;
    }
    if (
      specialCallMode === "live_special"
      && specialTutorialId
      && specialTutorialId === specialMainId
    ) {
      notify(
        "Choose a different package for the lead-in tutorial and the main call. What to do next: Select a separate lead-in or choose No lead-in.",
        "warning",
        true,
      );
      return;
    }
    const normalizedIngressBase = normalizeIngressBase(specialIngressBase);
    if (!normalizedIngressBase) {
      notify("The panel path is not valid. What to do next: Enter a fixed Home Assistant panel path such as /<addon_slug>, not a temporary session link.", "warning", true);
      return;
    }
    specialIngressBase = normalizedIngressBase;
    if (specialCallImageUrl && !/^\/local\/[A-Za-z0-9._/-]{1,160}\.(?:png|jpg|jpeg|webp)$/i.test(specialCallImageUrl)) {
      notify("The emblem path is not valid. What to do next: Use a Home Assistant /local image path ending in PNG, JPG, JPEG, or WEBP.", "warning", true);
      return;
    }
    let autoUnlockAt = null;
    if (specialCallMode === "live_special" && specialLiveLock && specialLiveLockExpiry) {
      const unlockDate = new Date(specialLiveLockExpiry);
      if (!Number.isFinite(unlockDate.getTime())) {
        notify("The automatic unlock time is not valid. What to do next: Choose a valid local date and time.", "warning", true);
        return;
      }
      autoUnlockAt = unlockDate.toISOString();
    }
    busy = true;
    try {
      const request = {
        mode: specialCallMode,
        service: specialRingService,
        wake_screen: specialWakeScreen,
        ingress_base: specialIngressBase,
        image_url: specialCallImageUrl,
        action_id: createActionId(),
        state_version: state.state_version,
      };
      if (specialCallMode === "tutorial_only") {
        request.adventure_id = specialTutorialId;
      } else if (specialCallMode === "live_special") {
        request.main_adventure_id = specialMainId;
        request.tutorial_adventure_id = specialTutorialId || "";
        request.guest_lock = specialLiveLock;
        if (specialLiveLock) {
          request.guest_lock_title = specialLiveLockTitle.trim()
            || "BooMyers Manor Exchange";
          request.auto_unlock_at = autoUnlockAt;
        }
      }
      const result = await api("api/boomyers/special-dispatch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      updateApplicationState(result.state);
      pendingDelivery = result.delivery;
      incomingNotificationError = "";
      setAudioSource(null);
      deliveryPollCount = 0;
      currentPage = "incoming";
      window.history.pushState({ page: "incoming" }, "", "#incoming");
      notify("The call request was started. What to do next: Check the phone; delivery is not yet confirmed.", "info", true);
      render();
      scheduleDeliveryPoll();
    } catch (error) {
      if (["active_adventure_conflict", "stale_action"].includes(error.code)) {
        showSpecialCallConflict();
      } else {
        notify(formatErrorForDisplay(error, "The test call could not be requested."), "error", true);
      }
    } finally {
      busy = false;
      render();
    }
  }

  function defaultGuestLockExpiry() {
    const midnight = new Date();
    midnight.setHours(24, 0, 0, 0);
    return new Date(midnight.getTime() - midnight.getTimezoneOffset() * 60_000)
      .toISOString()
      .slice(0, 16);
  }

  function toDateTimeLocal(value) {
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return "";
    return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
      .toISOString()
      .slice(0, 16);
  }

  function renderGuestLockControls() {
    const lockCard = card("Special Call Guest Lockdown", null);
    const titleLabel = node("label", "field-label", "Spoiler-free screen title");
    titleLabel.htmlFor = "guest-lock-title";
    const titleInput = node("input", "text-field");
    titleInput.id = "guest-lock-title";
    titleInput.type = "text";
    titleInput.maxLength = 120;
    titleInput.value = "BooMyers Manor Exchange";
    const expiryLabel = node("label", "field-label", "Automatic unlock time");
    expiryLabel.htmlFor = "guest-lock-expiry";
    const expiryInput = node("input", "text-field");
    expiryInput.id = "guest-lock-expiry";
    expiryInput.type = "datetime-local";
    expiryInput.value = defaultGuestLockExpiry();
    const status = node("p", "body-copy", "Checking private-call settings...");
    const usernameHelp = node("p", "muted-copy");
    usernameHelp.hidden = true;
    const actions = node("div", "guest-lock-actions");
    const onButton = button(
      "Turn Guest Lockdown On",
      "button-primary button-wide",
      async () => {
        if (busy) return;
        const title = titleInput.value.trim() || "BooMyers Manor Exchange";
        const unlockDate = expiryInput.value
          ? new Date(expiryInput.value)
          : null;
        if (unlockDate && !Number.isFinite(unlockDate.getTime())) {
          status.textContent = "The automatic unlock time is invalid. What to do next: Choose a valid local date and time.";
          return;
        }
        busy = true;
        try {
          const result = await api("api/boomyers/guest-lock", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              enabled: true,
              title,
              auto_unlock_at: unlockDate ? unlockDate.toISOString() : null,
              active_session_only: false,
            }),
          });
          ownerControlsAvailable = false;
          managedSpecialEvents = null;
          managedSpecialEventsOpen = false;
          if (state) state.owner_controls_available = false;
          notify("Guest Lockdown is on. What to do next: Preview the guest screen before sharing this panel.", "success", true);
          status.textContent = `Guest Lockdown is on. Automatic unlock: ${result.auto_unlock_at || "not scheduled"}.`;
          offButton.hidden = false;
          previewButton.hidden = false;
          onButton.hidden = true;
          currentLockId = result.lock_id;
        } catch (error) {
          status.textContent = `${formatErrorForDisplay(error, "Guest Lockdown could not be changed.")} What to do next: Check the owner account and refresh this screen.`;
        } finally {
          busy = false;
          render();
        }
      },
    );
    const offButton = button(
      "Turn Guest Lockdown Off",
      "button-secondary button-wide",
      async () => {
        if (busy || !currentLockId) return;
        busy = true;
        try {
          await api("api/boomyers/guest-lock", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ enabled: false, lock_id: currentLockId }),
          });
          notify("Guest Lockdown is off. What to do next: The usual dashboard is available again.", "success", true);
          currentLockId = "";
          await loadState();
        } catch (error) {
          status.textContent = `${formatErrorForDisplay(error, "Guest Lockdown could not be turned off.")} What to do next: Refresh the Control Room and try again.`;
        } finally {
          busy = false;
          render();
        }
      },
    );
    offButton.hidden = true;
    const previewButton = button(
      "Preview Guest Locked View",
      "button-secondary button-wide",
      async () => {
        if (busy) return;
        busy = true;
        try {
          await api("api/boomyers/guest-preview", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ enabled: true }),
          });
          window.location.reload();
        } catch (error) {
          status.textContent = `${formatErrorForDisplay(error, "The guest view could not be opened.")} What to do next: Turn Guest Lockdown on and check the owner account.`;
        } finally {
          busy = false;
        }
      },
    );
    previewButton.hidden = true;
    actions.append(onButton, offButton, previewButton);
    lockCard.append(
      node("p", "body-copy", "This hides the usual sections from guest accounts. What to do next: Choose a plain, spoiler-free title and an automatic unlock time."),
      titleLabel,
      titleInput,
      expiryLabel,
      expiryInput,
      status,
      usernameHelp,
      actions,
    );
    let currentLockId = "";
    void api("api/boomyers/guest-lock-state").then((result) => {
      currentLockId = result.lock_id || "";
      if (result.active) {
        titleInput.value = result.title;
        expiryInput.value = result.auto_unlock_at
          ? toDateTimeLocal(result.auto_unlock_at)
          : "";
        status.textContent = `Guest Lockdown is on. Automatic unlock: ${result.auto_unlock_at || "not scheduled"}.`;
        onButton.hidden = true;
        offButton.hidden = false;
        previewButton.hidden = false;
      } else {
        status.textContent = "Guest Lockdown is off.";
      }
    }).catch((error) => {
      status.textContent = formatErrorForDisplay(
        error,
        "Owner controls are unavailable. What to do next: Add this Home Assistant username to the owner list and reload BooMyers.",
      );
      const username = typeof error.currentHaUsername === "string"
        ? error.currentHaUsername.trim()
        : "";
      if (username) {
        usernameHelp.textContent = `Your Home Assistant login username: ${username}`;
        usernameHelp.hidden = false;
      }
      onButton.disabled = true;
      offButton.disabled = true;
      previewButton.disabled = true;
    });
    return lockCard;
  }

  function renderControlRoom() {
    void loadSpecialPanelInfo();
    app.append(sectionHeading("settings", "The Control Room", "Operational status and owner-friendly diagnostics."));
    const readiness = card("System readiness and integration compatibility", null);
    readiness.append(
      statusRow("Application version", state.application_version || "Unavailable"),
      statusRow("Prepared adventures ready", String(state.library.ready)),
      statusRow("Unplayed adventures", String(state.library.unplayed)),
      statusRow("Local gameplay", state.system_status || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
      statusRow("Local audio", state.local_playback || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
      statusRow(
        "Asterisk compatibility",
        "Unknown — this add-on cannot inspect a separate Asterisk add-on's configuration.",
        "state-warning",
      ),
    );
    const destinationStatusCard = card("Delivery destinations", null);
    for (const destination of Object.values(state.delivery_destinations || {})) {
      destinationStatusCard.append(
        statusRow(
          destination.title,
          destinationStatus(destination),
          destination.availability === "unknown"
            ? "state-warning"
            : destination.enabled
              ? "state-positive"
              : "state-warning",
        ),
      );
    }
    const active = state.active_adventure;
    if (active?.adventure_id) {
      readiness.append(
        statusRow("Current adventure", active.title),
        statusRow("Pinned revision", `${active.adventure_id}@${active.revision}`),
        statusRow("Gameplay state", playerStatusLabel(active.status)),
        statusRow("Remaining lives", `${active.lives_left} of ${active.maximum_lives}`),
      );
    } else {
      readiness.append(statusRow("Current adventure", "None"));
    }
    app.append(readiness, destinationStatusCard, renderGuestLockControls());

    const notification = card("Mobile notification configuration", null);
    notification.append(
      themedSelector(
        "Ring on",
        ringTargetLabel(),
        () => chooseOne(
          "Choose where this device rings",
          [
            {
              value: "this_screen",
              label: "This screen only",
              meta: "Only the browser session that starts the call rings.",
            },
            {
              value: "owner",
              label: "Owner phone",
              meta: state.mobile_notification_targets?.owner
                ? "Notify only the configured owner phone."
                : "Owner incoming-call notification is not configured.",
            },
            {
              value: "partner",
              label: "Partner phone",
              meta: state.mobile_notification_targets?.partner
                ? "Notify only the configured partner phone."
                : "Partner incoming-call notification is not configured.",
            },
            {
              value: "telephone",
              label: "Physical / SIP Telephone",
              meta: "Use an explicitly selected configured telephone endpoint; mobile browsers stay silent.",
            },
          ],
          ringTarget,
          chooseRingTarget,
          "phone",
        ),
      ),
      button(
        "Test Ringtone",
        "button-secondary button-wide",
        testRingtone,
        { disabled: state.silent_test_mode === true },
      ),
      statusRow(
        "Companion App incoming call",
        state.mobile_incoming_notifications_enabled
          ? "Enabled for explicitly selected owner or partner devices"
          : "Not configured; no incoming notification will be sent",
        state.mobile_incoming_notifications_enabled ? "state-positive" : "state-warning",
      ),
      node(
        "p",
        "body-copy",
        "Notifications contain no adventure details. The device selected in Ring on is the only phone notified. Tapping opens the authenticated BooMyers ingress screen; Answer remains an explicit in-app action. Home Assistant acceptance does not confirm device receipt or opening.",
      ),
      node(
        "p",
        "muted-copy",
        "Android creates each channel on its first notification. Configure BooMyers Telephone's sound on-device; the Silent Test channel must be set to silent. An audio file in Home Assistant is not automatically an Android notification sound.",
      ),
    );
    const ringtoneGuide = node("details", "production-drawer");
    ringtoneGuide.append(
      node("summary", "", "Android ringtone setup"),
      node(
        "p",
        "body-copy",
        "What to do next: Set Home Assistant's battery use to Unrestricted on your phone. Download the ringtone and copy it to the phone's Notifications or Ringtones folder.",
      ),
      node(
        "p",
        "body-copy",
        "Send Test Ring Only to create the boomyers_incoming_call channel. In Home Assistant's Android notification settings, choose the twin-bell sound and vibration for that channel. Android controls notification permission and sound; delivery and background behaviour still need testing on your phone.",
      ),
      node(
        "p",
        "muted-copy",
        "If the Home Assistant app saves the downloaded file ending in .bin, rename it to .wav (or .png for the emblem), or download it in Chrome.",
      ),
      node(
        "p",
        "muted-copy",
        "Before testing, check that the target phone's Notification and Ring volumes are turned up and Do Not Disturb is off.",
      ),
    );
    notification.append(
      button(
        "Download Mobile Ringtone",
        "button-secondary button-wide",
        () => downloadFile(
          "api/boomyers/mobile-ringtone.wav",
          "boomyers-mobile-ringtone.wav",
          "Check the twin-bell recording in the Sound Archive is enabled and approved, or replace it if damaged.",
        ),
      ),
      button(
        "Download Call Emblem (PNG)",
        "button-secondary button-wide",
        () => downloadFile(
          "api/boomyers/mobile-call-emblem.png",
          "boomyers-emblem.png",
          "Restore the BooMyers emblem image in the add-on and try again.",
        ),
      ),
      node(
        "p",
        "muted-copy",
        "Copy the emblem to /config/www/boomyers-emblem.png and set /local/boomyers-emblem.png to show it in Android notifications.",
      ),
      ringtoneGuide,
      reportActionRow(
        button(
          "Download Ringtone Report",
          "button-secondary button-wide",
          () => downloadFile("api/boomyers/mobile-ringtone/report", "boomyers-ringtone-report.txt"),
        ),
        "api/boomyers/mobile-ringtone/report",
        "Mobile Ringtone Report",
      ),
    );
    app.append(notification);

    const specialTest = card("Special call mobile dispatch", null);
    const serviceLabel = node("label", "field-label", "Mobile notification service");
    serviceLabel.htmlFor = "special-ring-service";
    const serviceInput = node("input", "text-field");
    serviceInput.id = "special-ring-service";
    serviceInput.type = "text";
    serviceInput.value = specialRingService;
    serviceInput.placeholder = "notify.mobile_app_...";
    serviceInput.autocomplete = "off";
    serviceInput.addEventListener("input", () => { specialRingService = serviceInput.value.trim(); });
    const mobileServiceActions = node("div", "mobile-service-actions");
    mobileServiceActions.append(
      button(
        "Find mobile services",
        "button-secondary",
        discoverSpecialRingServices,
        { disabled: busy },
      ),
    );
    for (const [serviceName, label] of [
      ["owner_mobile_notification_service", "Use Owner Phone"],
      ["partner_mobile_notification_service", "Use Partner Phone"],
    ]) {
      const service = state[serviceName];
      if (typeof service === "string" && service) {
        mobileServiceActions.append(
          button(label, "button-secondary button-compact", () => {
            specialRingService = service;
            render();
          }, { disabled: busy }),
        );
      }
    }
    const modeNames = {
      test_ring_only: "Test Ring & Screen Only",
      tutorial_only: "Test Tutorial Only",
      live_special: "Send Live Special Call",
    };
    const modeSelector = themedSelector(
      "Special call mode",
      modeNames[specialCallMode],
      () => chooseOne(
        "Choose a special call mode",
        Object.entries(modeNames).map(([value, label]) => ({ value, label })),
        specialCallMode,
        (value) => {
          specialCallMode = value;
          render();
        },
        "phone",
      ),
    );
    const specialChoiceFields = [];
    if (specialCallMode === "tutorial_only") {
      specialChoiceFields.push(themedSelector(
        "Active tutorial special",
        specialPackageLabel(specialTutorialId),
        () => chooseSpecialPackage("tutorial"),
      ));
    }
    if (specialCallMode === "live_special") {
      specialChoiceFields.push(
        themedSelector(
          "Main special call",
          specialPackageLabel(specialMainId),
          () => chooseSpecialPackage("main"),
        ),
        themedSelector(
          "Optional lead-in tutorial",
          specialPackageLabel(specialTutorialId, true),
          () => chooseSpecialPackage("tutorial", true),
        ),
      );
      const liveLockLabel = node("label", "body-copy");
      const liveLockInput = node("input");
      liveLockInput.type = "checkbox";
      liveLockInput.checked = specialLiveLock;
      liveLockInput.addEventListener("change", () => {
        specialLiveLock = liveLockInput.checked;
        render();
      });
      liveLockLabel.append(liveLockInput, node("span", "", " Turn Guest Lockdown on for this call (recommended)"));
      specialChoiceFields.push(liveLockLabel);
      if (specialLiveLock) {
        const title = node("input", "text-field");
        title.type = "text";
        title.maxLength = 120;
        title.value = specialLiveLockTitle;
        title.addEventListener("input", () => { specialLiveLockTitle = title.value; });
        const expiry = node("input", "text-field");
        expiry.type = "datetime-local";
        expiry.value = specialLiveLockExpiry || defaultGuestLockExpiry();
        expiry.addEventListener("input", () => { specialLiveLockExpiry = expiry.value; });
        specialChoiceFields.push(
          node("label", "field-label", "Spoiler-free guest screen title"),
          title,
          node("label", "field-label", "Automatic unlock time"),
          expiry,
        );
      }
    }
    const ingressOptions = node("details", "production-drawer");
    const ingressLabel = node("label", "field-label", "BooMyers ingress panel path");
    ingressLabel.htmlFor = "special-ingress-base";
    const ingressInput = node("input", "text-field");
    ingressInput.id = "special-ingress-base";
    ingressInput.type = "text";
    ingressInput.value = specialIngressBase;
    ingressInput.autocomplete = "off";
    ingressInput.addEventListener("input", () => { specialIngressBase = ingressInput.value.trim(); });
    const emblemLabel = node("label", "field-label", "Optional Android notification emblem URL");
    emblemLabel.htmlFor = "special-call-image-url";
    const emblemInput = node("input", "text-field");
    emblemInput.id = "special-call-image-url";
    emblemInput.type = "text";
    emblemInput.value = specialCallImageUrl;
    emblemInput.placeholder = "/local/boomyers-emblem.png";
    emblemInput.autocomplete = "off";
    emblemInput.addEventListener("input", () => { specialCallImageUrl = emblemInput.value.trim(); });
    ingressOptions.append(
      node("summary", "", "Mobile link settings"),
      node("p", "muted-copy", "Use the fixed Home Assistant panel path shown in your address bar. Never enter a temporary session link."),
      ingressLabel,
      ingressInput,
      node("p", "muted-copy", "Modern Home Assistant uses /<addon_slug> for the BooMyers sidebar panel."),
      emblemLabel,
      emblemInput,
      node("p", "muted-copy", "Copy the emblem to /config/www/boomyers-emblem.png and enter /local/boomyers-emblem.png to show it in Android notifications."),
    );
    const wakeLabel = node("label", "body-copy");
    const wakeInput = node("input");
    wakeInput.type = "checkbox";
    wakeInput.checked = specialWakeScreen;
    wakeInput.addEventListener("change", () => { specialWakeScreen = wakeInput.checked; });
    wakeLabel.append(wakeInput, node("span", "", " Also wake the screen automatically if unlocked"));
    specialTest.append(
      node(
        "p",
        "body-copy",
        specialCallMode === "test_ring_only"
          ? "This test plays no story audio. What to do next: Find or enter your phone's mobile service, then send a test."
          : "Choose a prepared special call and a mobile service. What to do next: Select the main call and, if wanted, a different lead-in tutorial.",
      ),
      modeSelector,
      ...specialChoiceFields,
      serviceLabel,
      serviceInput,
      mobileServiceActions,
      ingressOptions,
      wakeLabel,
      node("p", "muted-copy", "Screen wake is optional and may require Android permission. Its behaviour has not been verified on your device."),
      button(modeNames[specialCallMode], "button-primary button-wide", sendSpecialRingTest, {
        disabled: busy || state.silent_test_mode === true,
      }),
      reportActionRow(
        button(
          "Download Ring Test Report",
          "button-secondary button-wide",
          () => downloadFile("api/boomyers/special-ring-test/report", "boomyers-special-ring-test.txt"),
        ),
        "api/boomyers/special-ring-test/report",
        "Special Call Ring Test Report",
      ),
    );
    app.append(specialTest);
    const managedSpecialEvents = renderManagedSpecialEvents();
    if (managedSpecialEvents) app.append(managedSpecialEvents);

    const silent = card("Silent Test Mode and non-spoiler test delivery", null);
    const silentMode = state.silent_test_mode === true;
    if (silentMode) {
      silent.append(
        node("span", "state-pill warning", "SILENT TEST MODE IS ON"),
        statusRow("Browser ringtone", "Suppressed"),
        statusRow("Prepared audio", "Suppressed in the player"),
        statusRow("Telephone origination", "Blocked"),
        statusRow(
          "Owner-device notification",
          state.mobile_incoming_notifications_enabled
            ? "Uses the separate low-importance Silent Test channel"
            : "Not configured; delivery remains visual in the open interface",
        ),
      );
    } else {
      silent.append(
        statusRow("Silent Test Mode", "Off"),
        node(
          "p",
          "body-copy",
          "Enable this mode before testing. It blocks telephone origination and browser ringing; it does not change Android sound or notification permissions.",
        ),
      );
    }
    const silentActions = node("div", "control-room-actions");
    silentActions.append(
      button(
        silentMode ? "Leave Silent Test Mode" : "Enable Silent Test Mode",
        silentMode ? "button-danger" : "button-secondary",
        () => confirmSilentTestMode(!silentMode),
        { disabled: !silentMode && !state.silent_test_fixture_available },
      ),
    );
    if (silentMode && state.silent_test_fixture_available) {
      silentActions.append(
        button(
          "Deliver Non-Spoiler Test Call",
          "button-primary",
          startSilentTestDelivery,
          { disabled: busy },
        ),
      );
    } else if (silentMode) {
      silentActions.append(
        node("p", "availability-note", "Import the deterministic technical fixture to enable test delivery."),
      );
    }
    silent.append(silentActions);
    if (silentMode) {
      silent.append(
        node(
          "p",
          "muted-copy",
          "The test uses only the verified deterministic fixture revision. It never selects Christmas content or originates a telephone call. Notification testing targets only the configured owner service and uses the Silent Test channel. Set that channel to silent on the phone before testing. Leaving the mode cancels unanswered test calls and clears their notifications.",
        ),
      );
    }
    app.append(silent);

    if (state.current_delivery) {
      const current = card("Current delivery", null);
      current.append(
        statusRow("Destination", state.current_delivery.destination || "unknown"),
        statusRow("Initiation", initiationTypeText(
          state.current_delivery.initiation_type,
        )),
        statusRow("State", deliveryStatusText(
          state.current_delivery.status,
          state.current_delivery.destination,
        )),
      );
      app.append(current);
    }

    const installation = card("Installation and update management", null);
    installation.append(
      statusRow("BooMyers dialplan include", "Not installed or verifiable from this add-on", "state-warning"),
      node(
        "p",
        "body-copy",
        "Home Assistant isolates add-ons. BooMyers has no supported access to the Asterisk add-on's custom configuration, so automatic compatibility checks, backup, conflict detection, validation and rollback cannot be performed safely here.",
      ),
      node(
        "p",
        "muted-copy",
        "No Asterisk file is changed by this interface. The managed include/update workflow remains blocked pending an approved cross-add-on integration path.",
      ),
    );
    app.append(installation);

    const recovery = card("Diagnostics, reports and recovery", null);
    recovery.append(
      node("p", "body-copy", "Export the local support report for readable timestamps, delivery state and actionable recovery context."),
    );
    recovery.append(reportActionRow(
      button(
        "Download Support Report",
        "button-secondary button-wide",
        exportSupportReport,
      ),
      "api/boomyers/support-report",
      "BooMyers Support Report",
    ));
    app.append(recovery);
  }

  async function exportSupportReport() {
    await downloadFile("api/boomyers/support-report", "boomyers-support-report.txt");
  }

  async function downloadFile(path, filename, nextAction = "Refresh the page and try again.") {
    try {
      const response = await fetch(path, {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!response.ok) {
        throw new Error(
          `The download failed (HTTP ${response.status}). What to do next: ${nextAction}`,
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
      notify(
        "Download requested. Check your browser's download list.",
        "processing",
        true,
      );
    } catch (error) {
      notify(error.message, "error", true);
    }
  }

  document.querySelector(".notification-dismiss").addEventListener("click", () => {
    notification.hidden = true;
  });

  window.addEventListener("popstate", () => {
    const target = currentPageFromHash();
    if (
      currentPage === "incoming"
      && target.page !== "incoming"
      && pendingDelivery?.status === "visual_pending"
    ) {
      void declineIncomingDelivery();
      return;
    }
    if (target.page === "adventure") {
      currentPage = "adventure";
      render();
    } else {
      currentPage = target.page;
      render();
    }
  });
  window.addEventListener("hashchange", () => {
    const target = currentPageFromHash();
    if (
      currentPage === "incoming"
      && target.page !== "incoming"
      && pendingDelivery?.status === "visual_pending"
    ) {
      void declineIncomingDelivery();
      return;
    }
    currentPage = target.page;
    render();
  });

  async function refreshFromServer() {
    if (busy) return;
    try {
      const wasSilentTestMode = state?.silent_test_mode === true;
      const oldVersion = state?.state_version;
      const oldLibrary = JSON.stringify(state?.library);
      const oldDelivery = JSON.stringify(state?.current_delivery);
      await loadState();
      if (!wasSilentTestMode && state.silent_test_mode) {
        stopRingtone();
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
        currentAudioUrl = "";
        playbackMessage = "Silent Test Mode is active; prepared audio is suppressed.";
      }
      if (
        oldVersion
        && (
          state.state_version !== oldVersion
          || JSON.stringify(state.library) !== oldLibrary
          || JSON.stringify(state.current_delivery) !== oldDelivery
        )
      ) {
        const scrollY = window.scrollY;
        randomCatalog = null;
        if (currentPage === "player") {
          notify("The adventure changed in another open session. Server state is current.", "warning", true);
        }
        render();
        window.requestAnimationFrame(() => window.scrollTo(0, scrollY));
      }
    } catch {
      notify(
        "Connection interrupted. The server remains authoritative; return to this page or refocus the app to retry.",
        "error",
        true,
      );
    }
  }

  window.addEventListener("focus", refreshFromServer);
  if (stateSyncChannel) {
    stateSyncChannel.addEventListener("message", (event) => {
      if (event.data?.type === "state-changed") void refreshFromServer();
    });
  } else {
    window.addEventListener("storage", (event) => {
      if (event.key === "boomyers-state-changed") void refreshFromServer();
    });
  }

  async function openNotificationReference(reference, declineAfterOpen = false) {
    currentPage = "incoming";
    try {
      const result = await api("api/boomyers/notifications/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reference }),
      });
      updateApplicationState(result.state);
      pendingDelivery = result.delivery;
      incomingNotificationError = "";
      if (isRingOnlyTest(pendingDelivery)) setAudioSource(null);
      if (declineAfterOpen && pendingDelivery?.status === "visual_pending") {
        await declineIncomingDelivery();
        return;
      }
      if (declineAfterOpen) {
        notify(
          "This incoming call is no longer available. No adventure was started.",
          "warning",
          true,
        );
      } else {
        notify(
          isRingOnlyTest(pendingDelivery)
            ? "Test call opened. What to do next: Answer to check the screen; no story audio will play."
            : "Incoming call opened. Answer explicitly to begin or resume the prepared adventure.",
          "info",
          true,
        );
      }
    } catch (error) {
      pendingDelivery = null;
      incomingNotificationError = `${formatErrorForDisplay(error)} No adventure was started.`;
      notify(incomingNotificationError, "warning", true);
    }
    render();
  }

  function findNotificationLink() {
    const currentUrl = new URL(window.location.href);
    if (currentUrl.searchParams.has("notification_ref")) {
      return { frame: window, url: currentUrl };
    }
    try {
      const parentWindow = window.parent;
      const parentUrl = new URL(parentWindow.location.href);
      if (parentUrl.searchParams.has("notification_ref")) {
        return { frame: parentWindow, url: parentUrl };
      }
    } catch {
      // The parent may be cross-origin outside Home Assistant.
    }
    return null;
  }

  function cleanNotificationParams(url) {
    const cleanUrl = new URL(url.href);
    cleanUrl.searchParams.delete("notification_ref");
    cleanUrl.searchParams.delete("action");
    return `${cleanUrl.pathname}${cleanUrl.search}${cleanUrl.hash}`;
  }

  currentPage = currentPageFromHash().page;
  const notificationLink = findNotificationLink();
  const notificationReference = notificationLink?.url.searchParams.get("notification_ref");
  const notificationAction = notificationLink?.url.searchParams.get("action");
  if (notificationReference) {
    if (notificationLink.frame === window) {
      const cleanUrl = new URL(notificationLink.url.href);
      cleanUrl.searchParams.delete("notification_ref");
      cleanUrl.searchParams.delete("action");
      cleanUrl.hash = "#incoming";
      window.history.replaceState(
        { page: "incoming" },
        "",
        `${cleanUrl.pathname}${cleanUrl.search}${cleanUrl.hash}`,
      );
    } else {
      notificationLink.frame.history.replaceState(
        notificationLink.frame.history.state,
        "",
        cleanNotificationParams(notificationLink.url),
      );
      const innerUrl = new URL(window.location.href);
      innerUrl.hash = "#incoming";
      window.history.replaceState(
        { page: "incoming" },
        "",
        `${innerUrl.pathname}${innerUrl.search}${innerUrl.hash}`,
      );
    }
    currentPage = "incoming";
    void openNotificationReference(
      notificationReference,
      notificationAction === "decline",
    );
  } else {
    render();
  }
})();
