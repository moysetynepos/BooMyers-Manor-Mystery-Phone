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
    ["control-room", "The Control Room", "settings"],
  ];
  const VISIBLE_RECENT_JOB_STATUSES = new Set([
    "queued",
    "running",
    "pause_requested",
    "paused",
    "billing_uncertain",
    "in_progress",
    "completed",
    "failed",
    "needs_review",
    "permanent_failure",
  ]);
  const THEME_EMBLEMS = Object.freeze({
    save_santa: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M20 48h24l-3-8H23zM24 40c-2-7 3-14 8-17 5 3 10 10 8 17M29 19c-2-6 3-11 8-13-1 6-3 10-8 13ZM17 50h30M22 55h20"/><circle cx="43" cy="17" r="3"/></svg>',
    christmas_ghost_story: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M14 51V30a18 18 0 0 1 36 0v21l-7-5-7 5-7-5-7 5zM23 29h.1M41 29h.1M27 39c3 3 7 3 10 0M12 15l4 4m32-4-4 4M32 7v6"/><circle cx="16" cy="17" r="2"/><circle cx="48" cy="17" r="2"/></svg>',
    ghost_ship_pirates_the_fog: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M11 43h42l-7 9H19zM19 40V17l13 10 13-13v26M32 27v13M8 56c7-3 12 3 19 0s12 3 19 0 8 0 10 1M21 17h23M29 12h8"/><circle cx="32" cy="21" r="2"/></svg>',
    stephen_king_horror: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M11 50 21 22l11 15 10-24 11 37zM18 45h28M29 31l3 6 4-8M10 16c5-4 9-4 14 0m16 0c5-4 9-4 14 0"/><circle cx="32" cy="18" r="3"/></svg>',
    gothic_haunted_mansion: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M9 52V30l9-8 7 8V18l8-10 8 10v12l7-8 7 8v22zM15 52V37h8v15M28 52V36h8v16M44 37h6v7h-6zM29 24h7M32 8V4M8 56h48"/><path d="M31 16h2"/></svg>',
    victorian_sherlock_holmes: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M18 21c0-9 6-15 14-15s14 6 14 15M14 22h36l-4 8H18zM25 31v5l-6 5v10h26V41l-6-5v-5M26 42h12M29 47h6M19 57h26"/><circle cx="32" cy="20" r="4"/></svg>',
    agatha_christie_whodunnit: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M13 51h38M19 48V22h26v26M24 22v-8h16v8M24 31h16M24 37h8M24 43h12M12 14l4 4m32-4-4 4M30 8h4"/><circle cx="32" cy="32" r="2"/></svg>',
    boomyers_manor_cat_caper: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="m17 24 2-13 11 8h4l11-8 2 13c5 5 7 11 5 18-2 8-9 13-20 13s-18-5-20-13c-2-7 0-13 5-18ZM23 34h.1M41 34h.1M27 43c3 2 7 2 10 0M14 39l-8-2m8 7-8 1m44-6 8-2m-8 7 8 1"/><path d="M27 38h10"/></svg>',
    wartime_coastal_wireless_1940s: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M12 50h40M17 44h30V25H17zM22 25l10-9 10 9M32 15V8M29 10l3-3 3 3M22 31h8M22 36h8M22 41h8M41 31h2M41 37h2M41 43h2M9 17c5-5 10-5 15 0m16 0c5-5 10-5 15 0"/><circle cx="32" cy="14" r="2"/></svg>',
    haunted_hotel_1930s: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M16 54V10h32v44M12 54h40M23 18h6v7h-6zM35 18h6v7h-6zM23 31h6v7h-6zM35 31h6v7h-6zM28 54V43h8v11M20 14h24"/><path d="M30 8h4M32 5v3"/></svg>',
    hammer_horror: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="m16 51 24-26M26 13l7-7 17 17-7 7zM22 17l7-7M13 54h38M18 48h28M31 27l6 6M37 21l6 6"/><circle cx="17" cy="17" r="4"/></svg>',
    daft_british_village_caper: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M8 51h48M12 51V32l10-8 10 8v19M32 51V29l11-9 9 9v22M18 51V38h8v13M39 35h8M39 41h8M18 32h8M10 18h10m24-7 7 7M27 14l5-5 5 5"/><circle cx="22" cy="33" r="2"/></svg>',
    village_that_vanished: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M9 52h46M13 51V32l9-8 9 8v19M34 51V26l9-9 9 9v25M19 34h6M39 30h8M39 37h8M17 51V41h8v10M39 51V43h8v8M8 15h10m28-4 8 8M27 12l5-7 5 7"/><path d="M11 57c6-3 11 3 17 0s11 3 17 0 8 0 10 1"/></svg>',
    the_house_is_calling: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M12 30 32 12l20 18v23H12zM25 53V36h14v17M18 31h28M29 23h6M5 18c4-4 8-4 12 0m30 0c4-4 8-4 12 0M8 11c6-6 12-6 18 0m12 0c6-6 12-6 18 0"/><circle cx="32" cy="29" r="2"/></svg>',
    great_british_cat_conspiracy: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="m18 25 2-12 11 8h3l10-8 2 12c5 5 7 11 4 18-3 7-10 11-19 11s-16-4-19-11c-3-7-1-13 5-18ZM24 34h.1M40 34h.1M27 42c3-2 7-2 10 0M14 39H5m9 5H5m45-5h9m-9 5h9"/><path d="M25 16h14M32 21v6"/></svg>',
    silent_hill: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M8 52h48M10 47l13-17 8 10 9-19 14 26M26 33l5-3 4 6M19 52V41h9v11M39 52V42h9v10M16 17h32M22 11l-6 6 6 6m20-12 6 6-6 6"/><path d="M28 17h8"/></svg>',
    resident_evil: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M32 8c6 0 9 6 6 11l-3 5 8-1c6-1 10 5 7 10-2 4-7 5-11 2l-6-4-3 8c-2 6-9 7-12 2-2-4 0-9 4-11l7-4-7-4c-5-3-4-10 1-13 4-2 8 0 9 4zM32 26v12M27 30l-7 5m17-5 7 5"/><circle cx="32" cy="30" r="3"/></svg>',
    the_last_shift: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M14 52V17h36v35M10 52h44M21 24h22v14H21zM25 29h14M25 34h9M24 43h16M27 52V44h10v8M32 17V8M27 10h10M32 5v3"/><circle cx="43" cy="46" r="2"/></svg>',
    midnight_conservatory: '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M32 54V33M32 41c-11 0-16-6-15-15 9-1 15 4 15 15ZM32 36c0-12 7-20 18-20 1 11-6 20-18 20ZM32 54c-8 0-14 3-19 6m19-6c8 0 14 3 19 6M13 12l4 4m30-4-4 4M30 7v6M8 51h48"/><circle cx="32" cy="31" r="3"/></svg>',
  });
  const FALLBACK_THEME_EMBLEM = '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false"><path d="M12 49V29l20-17 20 17v20M20 49V34h24v15M25 34c0-7 3-12 7-12s7 5 7 12M8 54h48M27 40h10M32 37v10"/><circle cx="32" cy="30" r="2"/></svg>';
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
  const historyFeedbackCache = new Map();
  let studioPackCache = null;
  let studioPackCacheGeneration = 0;
  let studioPackRequest = null;
  let notificationTimeout = null;
  let selectedAdventure = null;
  let keypadDraft = "";
  let selectedPackages = [];
  let importReportAvailable = false;
  let batchAdventureFile = null;
  let batchProductionFile = null;
  let batchAudioScriptFile = null;
  let batchPlan = null;
  let batchJob = null;
  let batchRecentJobs = [];
  let batchMode = "offline-assets";
  let combineTwoSpeakerScenes = true;
  let voiceReuseMode = "mix";
  let batchError = "";
  let batchRestoreError = "";
  let batchBusy = false;
  let batchJobsLoaded = false;
  let batchPollingTimer = null;
  let batchPollingController = null;
  let ambienceRepairAdventureId = "";
  let ambienceRepairRevision = "";
  let ambienceRepairFile = null;
  let ambienceRepairPayload = null;
  let ambienceRepairConfirmedUnmixed = false;
  let ambienceRepairPreview = null;
  let ambienceRepairReport = "";
  let ambienceRepairError = "";
  let ambienceRepairNotice = "";
  let ambienceRepairBusy = false;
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
  let storageBreakdown = null;
  let storageBreakdownLoaded = false;
  let storageBreakdownLoading = false;
  let storageBreakdownError = "";
  let storageBreakdownStale = false;
  let storageCleanupBusy = false;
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
  let randomChoices = { theme: "", difficulty: "" };
  let currentAudioUrl = "";
  let libraryRequestId = 0;
  let librarySearchTimer = null;
  let libraryPage = 1;
  let randomCatalog = null;
  let randomCatalogRequestId = 0;
  let playbackMessage = "";
  let playbackErrorMessage = "";
  let playbackSeeked = false;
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

  function updateRewindButton() {
    const rewind = document.getElementById("rewind-15");
    if (rewind) {
      rewind.disabled = audio.dataset.clipLoaded !== "true"
        || rewind.dataset.blocked === "true";
    }
  }

  function themeEmblem(themeId, className = "theme-emblem") {
    const emblem = node("span", className);
    emblem.setAttribute("aria-hidden", "true");
    emblem.innerHTML = THEME_EMBLEMS[themeId] || FALLBACK_THEME_EMBLEM;
    return emblem;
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
    } catch (error) {
      if (options.signal?.aborted || error?.name === "AbortError") throw error;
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

  function setDialog({
    icon = "sparkle",
    title,
    content,
    actions = [],
    danger = false,
    repairConfirmation = false,
    scrollableConfirmation = false,
  }) {
    dialogIcon.replaceChildren(svgIcon(icon, 30));
    dialogTitle.textContent = title;
    dialogContent.replaceChildren();
    dialogActions.replaceChildren();
    if (content) dialogContent.append(content);
    dialog.dataset.destructive = danger ? "true" : "false";
    dialog.classList.toggle("repair-confirmation-dialog", repairConfirmation);
    dialog.classList.toggle(
      "scrollable-confirmation-dialog",
      scrollableConfirmation,
    );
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
    destructive = false, repairConfirmation = false, onConfirm,
  }) {
    const copy = node("p", "body-copy", message);
    setDialog({
      icon,
      title,
      content: copy,
      danger: destructive,
      repairConfirmation,
      scrollableConfirmation: repairConfirmation,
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
      const summary = result.summary || {};
      const voiceRollup = summary.voice_coverage || {};
      const themeRollup = summary.theme_coverage || {};
      const puzzleRollup = summary.puzzle_coverage || {};
      if (summary.story_scale) {
        content.append(
          node("h3", "section-heading", "Permanent Variety Rollup"),
          node(
            "p",
            "body-copy",
            `Built: ${summary.story_scale.built_count || 0} · Plays: ${summary.story_scale.total_plays || 0} · Completions: ${summary.story_scale.total_completions || 0}`,
          ),
          node(
            "p",
            "muted-copy",
            `Untouched voices: ${(voiceRollup.untouched_voices || []).join(", ") || "none"} · Untouched active themes: ${(themeRollup.untouched_active_themes || []).join(", ") || "none"} · Untouched puzzle families: ${(puzzleRollup.untouched_families || []).join(", ") || "none"}`,
          ),
        );
      }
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
        const modelMix = entry.tts_model_mix || {};
        const modelSummary = (entry.tts_models_used || [])
          .map((model) => model.replace("gemini-3.8-", "").replace("-tts", ""))
          .join(", ") || "unknown";
        const summaryLines = [
          `Player rating: ${entry.rating === null || entry.rating === undefined ? "not rated" : `${entry.rating} of 5`}`,
          `Player note: ${entry.player_note || "none"}`,
          `Scale: ${entry.stage_count || 0} stages · ${entry.estimated_duration_minutes ?? "unknown"} minutes · ${entry.length_category || "length unknown"}`,
          `Plays: ${entry.play_count || 0} · completed: ${entry.completed_count || 0} · last outcome: ${entry.last_outcome || "unknown"}`,
          `Speech models: ${modelSummary} · Flash turns ${modelMix.flash_turns || 0} · Flash-Lite turns ${modelMix.flash_lite_turns || 0} · 2-speaker calls ${modelMix.two_speaker_batched_calls || 0}`,
          `Voices: ${voiceSummary}`,
          `Voice effects: ${(entry.voice_effects_used || []).join(", ") || "none"}`,
          `Puzzle families: ${familySummary}`,
          `Puzzle styles: ${(entry.puzzle_styles || []).join(", ") || "None recorded"}`,
          `Listening stages: ${(entry.listening_stages || []).join(", ") || "none"}`,
          `Keypad-word stages: ${(entry.keypad_word_stages || []).join(", ") || "none"}`,
        ];
        for (const [label, field] of [
          ["Format", "story_format"],
          ["Opening hook", "opening_hook"],
          ["Tone", "tone"],
          ["Victory flavour", "victory_flavour"],
          ["Failure flavour", "failure_flavour"],
          ["Twist", "twist"],
        ]) {
          if (typeof storyDna[field] === "string" && storyDna[field]) {
            summaryLines.push(`${label}: ${storyDna[field]}`);
          }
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
            "Rate / Note",
            "button-secondary button-wide",
            () => openHistoryFeedbackDialog(entry),
          ),
        );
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
      const serialized = JSON.stringify({ entries, summary }, null, 2);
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

  function historyFeedbackKey(adventureId, revision) {
    return `${adventureId}@${revision}`;
  }

  async function loadHistoryFeedback(adventureId, revision) {
    const key = historyFeedbackKey(adventureId, revision);
    if (historyFeedbackCache.has(key)) return historyFeedbackCache.get(key);
    const result = await api("api/prepared-adventures/history-ledger");
    const entry = result.entries?.find(
      (item) => item.adventure_id === adventureId && item.revision === revision,
    );
    if (!entry) return null;
    historyFeedbackCache.set(key, entry);
    return entry;
  }

  function createFeedbackControls(adventure, existing = null, onSaved = null) {
    let rating = existing?.rating ?? null;
    let note = existing?.player_note || "";
    let originalDisplayNote = note;
    let touched = existing !== null;
    const panel = node("section", "feedback-card");
    panel.append(
      node("h3", "feedback-heading", "How was this mystery?"),
      node("p", "muted-copy", "Your optional rating and one-line note stay in the permanent spoiler-free History Ledger."),
    );
    const ratingButtons = node("div", "feedback-rating-buttons");
    ratingButtons.setAttribute("role", "group");
    ratingButtons.setAttribute("aria-label", "Rate this mystery from 1 to 5");
    const drawRatings = () => {
      ratingButtons.replaceChildren();
      for (let value = 1; value <= 5; value += 1) {
        const control = button(
          `★ ${value}`,
          `feedback-rating${rating === value ? " is-selected" : ""}`,
          () => {
            touched = true;
            rating = rating === value ? null : value;
            drawRatings();
          },
        );
        control.setAttribute("aria-label", `${value} out of 5 stars`);
        control.setAttribute("aria-pressed", String(rating === value));
        ratingButtons.append(control);
      }
    };
    drawRatings();
    const noteInput = node("input", "feedback-note");
    noteInput.type = "text";
    noteInput.maxLength = 240;
    noteInput.placeholder = "Quick note for future stories (optional)";
    noteInput.value = note;
    noteInput.setAttribute("aria-label", "Quick note for future stories (optional)");
    noteInput.addEventListener("input", () => {
      touched = true;
      note = noteInput.value;
    });
    const save = button("Save Feedback", "button-primary button-wide", async () => {
      save.disabled = true;
      try {
        const feedback = {
          adventure_id: adventure.adventure_id,
          revision: adventure.revision,
          rating,
        };
        if (noteInput.value !== originalDisplayNote) {
          feedback.player_note = noteInput.value.trim() || null;
        }
        const response = await api("api/prepared-adventures/history/feedback", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(feedback),
        });
        historyFeedbackCache.set(
          historyFeedbackKey(adventure.adventure_id, adventure.revision),
          response.entry,
        );
        rating = response.entry.rating;
        note = response.entry.player_note || "";
        originalDisplayNote = note;
        noteInput.value = note;
        drawRatings();
        invalidateShowrunnerBriefCache();
        notify("Feedback saved in the permanent History Ledger.", "success", true);
        if (onSaved) onSaved(response.entry);
      } catch (error) {
        notify(
          formatErrorForDisplay(error, "Your feedback could not be saved."),
          "error",
          true,
        );
      } finally {
        save.disabled = false;
      }
    });
    panel.append(ratingButtons, noteInput, save);
    if (!existing) {
      void loadHistoryFeedback(adventure.adventure_id, adventure.revision)
        .then((saved) => {
          if (!saved) {
            panel.remove();
            return;
          }
          if (!touched) {
            rating = saved.rating;
            note = saved.player_note || "";
            originalDisplayNote = note;
            noteInput.value = note;
            drawRatings();
          }
        })
        .catch((error) => {
          if (!panel.isConnected) return;
          notify(
            formatErrorForDisplay(error, "Saved feedback could not be loaded."),
            "warning",
            true,
          );
        });
    }
    return panel;
  }

  function openHistoryFeedbackDialog(entry) {
    const content = node("div", "history-feedback-dialog");
    content.append(
      node("p", "muted-copy", `${entry.title || "Untitled adventure"} · revision ${entry.revision}`),
      createFeedbackControls(entry, entry, () => {
        if (dialog.open) dialog.close();
        window.setTimeout(() => { void viewHistoryLedger(); }, 0);
      }),
    );
    setDialog({
      icon: "document",
      title: "Rate / Note",
      content,
      actions: [
        { label: "Close", className: "button-quiet", onClick: () => dialog.close() },
      ],
    });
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

  async function loadStudioPack() {
    if (studioPackCache !== null) return studioPackCache;
    if (studioPackRequest) return studioPackRequest;
    const generation = studioPackCacheGeneration;
    const request = (async () => {
      const pack = await api("api/production/studio-pack");
      if (
        pack?.schema_version !== 1
        || typeof pack.showrunner_brief !== "string"
        || typeof pack.studio_pack_text !== "string"
        || !Array.isArray(pack.enabled_sound_archive)
        || !pack.history_summary
      ) {
        throw new Error("The spoiler-free Studio Pack response was incomplete.");
      }
      if (generation === studioPackCacheGeneration) {
        studioPackCache = pack;
      }
      return pack;
    })();
    studioPackRequest = request;
    try {
      return await request;
    } finally {
      if (studioPackRequest === request) studioPackRequest = null;
    }
  }

  function preloadStudioPack() {
    const copyButton = document.getElementById("copy-studio-pack");
    const status = document.getElementById("studio-pack-status");
    if (!copyButton || !status) return;
    if (studioPackCache) {
      copyButton.disabled = false;
      status.textContent = "Spoiler-free story context and verified enabled archive recordings are ready.";
      return;
    }
    copyButton.disabled = true;
    status.textContent = "Preparing the spoiler-free Studio Pack…";
    void loadStudioPack().then(() => {
      if (!copyButton.isConnected || !status.isConnected) return;
      copyButton.disabled = false;
      status.textContent = "Ready to download or copy.";
    }).catch((error) => {
      if (!status.isConnected) return;
      status.textContent = formatErrorForDisplay(
        error,
        "The Studio Pack could not be prepared.",
      );
    });
  }

  async function showStudioPack() {
    try {
      const pack = await loadStudioPack();
      showReportDialog(pack.studio_pack_text, "View / Copy Studio Pack");
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The Studio Pack could not be opened."),
        "error",
        true,
      );
    }
  }

  function invalidateShowrunnerBriefCache() {
    showrunnerBriefCacheGeneration += 1;
    historyFeedbackCache.clear();
    showrunnerBriefCache = null;
    showrunnerBriefRequest = null;
    showrunnerBriefPreloadAttempted = false;
    clearStudioPackCache();
    if (currentPage === "production") {
      preloadShowrunnerBrief();
      preloadStudioPack();
    }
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

  function batchSafeCount(value, fallback = 0) {
    return Number.isSafeInteger(value) && value >= 0 ? value : fallback;
  }

  function batchProgressMessage(job) {
    const status = job?.status;
    const stage = job?.stage;
    const message = job?.progress_message || job?.status_text;
    if (["completed", "needs_review"].includes(status)) {
      return "Step 3 of 3: Mixing finished scenes & packaging · Story package complete";
    }
    if (status === "cancelled") {
      return "Production cancelled; saved work was preserved.";
    }
    if (["failed", "permanent_failure", "billing_uncertain"].includes(status)) {
      return "Production stopped; review the reason below.";
    }
    if (status === "paused") {
      return "Production is safely paused between items.";
    }
    if (status === "queued" && stage === "queued") return "Waiting to start...";
    if (
      typeof message === "string"
      && message.trim()
      && !/\bmix:\d+\/\d+\b/i.test(message)
    ) return message.trim();
    if (["saved_recordings", "recording_verification", "resuming"].includes(stage)) {
      return "Step 1 of 3: Checking saved recordings";
    }
    if (["speech", "music", "provider_synthesis", "audio_resolution", "rate_limited"].includes(stage)) {
      return job?.mode === "execute"
        ? "Step 2 of 3: Recording new audio from Google"
        : "Step 2 of 3: Preparing rehearsal audio";
    }
    const legacyMix = typeof stage === "string"
      ? stage.match(/^mix:(\d+)\/(\d+)$/)
      : null;
    const mix = legacyMix || (
      stage === "mixing" && job?.mix_progress
        ? [
          "",
          batchSafeCount(job.mix_progress.scenes_ready),
          batchSafeCount(job.mix_progress.scenes_total),
        ]
        : null
    );
    if (mix) {
      return (
        "Step 3 of 3: Mixing finished scenes & packaging · "
        + `Mixing scenes: ${mix[1]} of ${mix[2]} ready`
      );
    }
    if (["packaging", "package_import", "package_import_report", "complete"].includes(stage)) {
      return (
        "Step 3 of 3: Mixing finished scenes & packaging · "
        + "Packaging finished story..."
      );
    }
    return "Production progress is being checked.";
  }

  function batchJobStatusText(status) {
    const labels = {
      queued: "Waiting to start",
      running: "In progress",
      pause_requested: "Pausing safely",
      paused: "Safely paused",
      billing_uncertain: "Stopped; provider result may be uncertain",
      failed: "Stopped with an error",
      permanent_failure: "Stopped; owner review needed",
      needs_review: "Needs review",
      completed: "Completed",
      cancelled: "Cancelled",
    };
    return labels[status] || "Status unavailable";
  }

  function batchJobDisplayStatus(job) {
    const stoppedStatuses = [
      "billing_uncertain",
      "failed",
      "permanent_failure",
      "paused",
    ];
    const title = job?.stop_reason_title;
    return stoppedStatuses.includes(job?.status)
      && typeof title === "string"
      && title.trim()
      ? title.trim()
      : batchJobStatusText(job?.status);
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
    if (isPlayerPage(currentPage) && !isPlayerPage(page) && page !== "keypad") {
      pauseForNavigation();
    }
    if (currentPage === "production" && page !== "production") {
      stopBatchProgressPolling();
    }
    if (page === "production" && currentPage !== "production") {
      clearStudioPackCache();
    }
    if (!isPlayerPage(page) && page !== "keypad") releaseStoryWakeLock();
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

  function isPlayerPage(page = currentPage) {
    return page === "player" || page === "telephone";
  }

  function clearStudioPackCache() {
    studioPackCacheGeneration += 1;
    studioPackCache = null;
    studioPackRequest = null;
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
      "archives", "player", "keypad",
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
    return state;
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


  function setAudioSource(url) {
    if (state?.silent_test_mode) {
      if (!audio.paused) audio.pause();
      if (audio.src) audio.removeAttribute("src");
      currentAudioUrl = "";
      audio.dataset.clipLoaded = "false";
      audio.load();
      updateRewindButton();
      playbackMessage = "Silent Test Mode is active; prepared audio is suppressed.";
      return;
    }
    if (!url) {
      if (!audio.paused) audio.pause();
      if (audio.src) audio.removeAttribute("src");
      currentAudioUrl = "";
      audio.dataset.clipLoaded = "false";
      audio.load();
      updateRewindButton();
      return;
    }
    if (url !== currentAudioUrl) {
      if (!audio.paused) audio.pause();
      currentAudioUrl = url;
      playbackMessage = "";
      playbackErrorMessage = "";
      playbackSeeked = false;
      audio.dataset.clipLoaded = "false";
      audio.src = url;
      audio.load();
      updateRewindButton();
    }
  }

  function audioToken() {
    return currentAudioUrl.split("/").pop() || "";
  }

  async function recordPlaybackEvent(eventName) {
    const token = audioToken();
    if (!token) return;
    try {
      await api("api/boomyers/playback-event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, event: eventName }),
      });
    } catch (error) {
      notify(`Playback status could not be saved: ${error.message}`, "warning", true);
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
    audio.dataset.clipLoaded = "false";
    updateRewindButton();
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
  audio.addEventListener("seeked", updatePlaybackPosition);
  audio.addEventListener("loadedmetadata", () => {
    audio.dataset.clipLoaded = "true";
    updateRewindButton();
    updatePlaybackPosition();
  });
  audio.addEventListener("canplay", () => {
    audio.dataset.clipLoaded = "true";
    updateRewindButton();
  });
  audio.addEventListener("emptied", () => {
    audio.dataset.clipLoaded = "false";
    updateRewindButton();
  });

  function handleVisibilityChange() {
    if (document.hidden) {
      stopBatchProgressPolling();
    } else if (currentPage === "production") {
      stopBatchProgressPolling();
      scheduleBatchProgress();
    }
    if (document.hidden && !audio.paused && !audio.ended) {
      audio.dataset.interrupted = "true";
    } else if (!document.hidden && !audio.paused && !audio.ended) {
      void requestStoryWakeLock();
    }
  }
  document.addEventListener("visibilitychange", handleVisibilityChange);
  function handleOnline() {
    if (currentPage === "production" && !document.hidden) {
      scheduleBatchProgress();
    }
  }
  window.addEventListener("online", handleOnline);
  window.addEventListener("pagehide", releaseStoryWakeLock);

  function updatePlaybackPosition() {
    updateRewindButton();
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

  function rewindAudio(audio) {
    if (audio.dataset.clipLoaded !== "true") return false;
    audio.currentTime = Math.max(0, (audio.currentTime || 0) - 15);
    return true;
  }

  function pauseForNavigation() {
    if (!audio.paused && !audio.ended) {
      audio.dataset.interrupted = "true";
      audio.pause();
    }
  }

  function stopBatchProgressPolling() {
    clearTimeout(batchPollingTimer);
    batchPollingTimer = null;
    batchPollingController?.abort();
    batchPollingController = null;
  }

  async function render() {
    app.replaceChildren();
    const page = currentPageFromHash();
    if (page.page === "adventure") {
      currentPage = "adventure";
      await renderAdventureDetail(page.id);
      return;
    }
    currentPage = page.page;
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
    const renderers = {
      dashboard: renderDashboard,
      library: renderLibrary,
      theme: () => renderTheme(page.id),
      "sound-archive": renderSoundArchive,
      production: renderProduction,
      "control-room": renderControlRoom,
      archives: renderArchives,
      player: renderPlayer,
      telephone: renderPlayer,
      keypad: renderAnswerKeypad,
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
    const playTonight = node("section", "dashboard-group dashboard-play-group");
    playTonight.append(
      node("h2", "dashboard-group-title", "Play Tonight"),
      node("p", "muted-copy", "Your next mystery is always ready in The Telephone."),
    );
    if (active?.status === "paused" && active.can_resume) {
      const resume = button(
        "",
        "continue-story-card",
        () => performAction("resume"),
      );
      const copy = node("span", "continue-story-copy");
      copy.append(
        node("strong", "", "Continue Paused Story"),
        node("span", "", active.title || "Your saved adventure"),
        node("span", "tile-status", "Resume in The Telephone"),
      );
      resume.append(
        themeEmblem(active.theme_id, "theme-emblem continue-story-emblem"),
        copy,
        svgIcon("chevronRight", 22),
      );
      playTonight.append(resume);
    } else if (active?.status === "active") {
      const resume = button(
        "",
        "continue-story-card",
        () => goto("telephone"),
      );
      const copy = node("span", "continue-story-copy");
      copy.append(
        node("strong", "", "Continue Story"),
        node("span", "", active.title || "Your active adventure"),
        node("span", "tile-status", "Open The Telephone"),
      );
      resume.append(
        themeEmblem(active.theme_id, "theme-emblem continue-story-emblem"),
        copy,
        svgIcon("chevronRight", 22),
      );
      playTonight.append(resume);
    }
    const playActions = node("div", "dashboard-play-actions");
    const libraryAction = button("", "play-action-card", () => goto("library"));
    libraryAction.append(
      tileIcon("library"),
      node("span", "tile-title", "Adventure Library"),
      node("span", "tile-subtitle", `${state.library.unplayed} unplayed mysteries`),
    );
    const randomAction = button(
      "",
      "play-action-card",
      () => performAction("random"),
      { disabled: state.library.unplayed === 0 },
    );
    randomAction.append(
      tileIcon("shuffle"),
      node("span", "tile-title", "Random Surprise"),
      node(
        "span",
        "tile-subtitle",
        state.library.unplayed
          ? "Start a ready mystery in The Telephone."
          : "No unplayed adventures are ready.",
      ),
    );
    playActions.append(libraryAction, randomAction);
    playTonight.append(playActions);
    app.append(playTonight);

    const studioTools = node("section", "dashboard-group dashboard-tools-group");
    studioTools.append(
      node("h2", "dashboard-group-title", "Studio & Tools"),
    );
    const tools = node("div", "management-grid");
    for (const [page, title, subtitle, icon] of [
      ["production", "The Production Office", "Prepare and import authored stories.", "package"],
      ["sound-archive", "The Sound Archive", "Review local recordings.", "waveform"],
      ["control-room", "The Control Room", "Silent Test Mode and diagnostics.", "settings"],
    ]) {
      const item = button("", "navigation-tile studio-tool-tile", () => goto(page));
      item.append(
        tileIcon(icon),
        node("span", "tile-title", title),
        node("span", "tile-subtitle", subtitle),
      );
      tools.append(item);
    }
    studioTools.append(tools);
    app.append(studioTools);
  }

  async function loadLibrary() {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== "") query.set(key, value);
    }
    catalog = await api(`api/boomyers/library?${query.toString()}`);
    return catalog;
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
    cover.append(themeEmblem(adventure.theme_id, "theme-emblem cover-theme-emblem"));
    if (adventure.cover_available) {
      const image = node("img");
      image.alt = "";
      image.loading = "lazy";
      image.src = `api/boomyers/adventures/${encodeURIComponent(adventure.adventure_id)}/cover?revision=${adventure.revision}`;
      image.onerror = () => image.remove();
      cover.replaceChildren(image);
    }
    const copy = node("span", "adventure-card-copy");
    const themeLine = node("p", "adventure-meta adventure-theme-meta");
    themeLine.append(
      themeEmblem(adventure.theme_id, "theme-emblem theme-emblem-small"),
      document.createTextNode(`${adventure.theme_name} · Level ${adventure.difficulty}`),
    );
    copy.append(
      node("h3", "", adventure.title),
      themeLine,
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
        cover.replaceChildren(themeEmblem(adventure.theme_id, "theme-emblem detail-theme-emblem"));
      };
      cover.append(image);
    } else {
      cover.append(themeEmblem(adventure.theme_id, "theme-emblem detail-theme-emblem"));
    }
    const metadata = node("div", "detail-meta");
    metadata.append(
      node("span", "state-pill", `Difficulty ${adventure.difficulty}`),
      node("span", "state-pill", `${adventure.estimated_duration_minutes} min`),
      node("span", `state-pill ${adventure.played ? "" : "positive"}`, adventure.played ? "Played" : "Unplayed"),
    );
    const description = node("p", "detail-description", adventure.description);
    const actions = node("div", "detail-actions");
    if (!adventure.played) {
      const start = button(
        "Start Adventure",
        "button-primary button-wide",
        () => performAction("start", {
          adventure_id: adventure.adventure_id,
          revision: adventure.revision,
          allow_replay: false,
        }),
      );
      prependIcon(start, "play", 20);
      actions.append(start);
    } else {
      actions.append(button(
        "Play Again",
        "button-primary button-wide",
        () => confirmAction({
          icon: "replay",
          title: "Play this adventure again?",
          message: "This starts the same prepared revision again. Your permanent History Ledger entry is kept.",
          confirm: "Start Again",
          onConfirm: () => performAction("start", {
            adventure_id: adventure.adventure_id,
            revision: adventure.revision,
            allow_replay: true,
          }),
        }),
      ));
    }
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
      actions,
    );
    if (adventure.played) {
      // Replaying remains an explicit owner action; no transport is selected here.
      const replayIcon = actions.querySelector("button");
      if (replayIcon) prependIcon(replayIcon, "replay", 20);
    }
    const deleteButton = button(
      "Delete Adventure",
      "button-danger button-wide",
      () => confirmDeleteAdventure(adventure),
    );
    detail.append(statusButton, node("hr"), deleteButton);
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
        invalidateStorageBreakdown();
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
        onConfirm: () => performAction("start", {
          adventure_id: adventure.adventure_id,
          revision: adventure.revision,
          allow_replay: true,
        }, { throwOnError: true }),
      });
      return;
    }
    performAction("start", {
      adventure_id: adventure.adventure_id,
      revision: adventure.revision,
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
          label: "Open The Telephone",
          className: "button-primary",
          disabled: !randomCatalog?.adventures?.length,
          id: "random-play-button",
          onClick: () => {
            const selection = {
              theme_id: randomChoices.theme || null,
              difficulty: randomChoices.difficulty
                ? Number(randomChoices.difficulty)
                : null,
            };
            void performAction("random", selection, { closeDialog: true });
          },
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
        currentPage = "telephone";
        window.history.pushState({ page: "telephone" }, "", "#telephone");
      } else if (action === "answer" || action === "hint" || action === "replay" ||
          action === "replay_hint" || action === "recap" || action === "pause" ||
          action === "resume" || action === "end") {
        if (action === "answer") keypadDraft = "";
        currentPage = "telephone";
        window.history.replaceState({ page: "telephone" }, "", "#telephone");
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
            else goto("telephone");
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
        ? "Silent Test Mode is active. The verified test fixture opens silently in The Telephone."
        : "Silent Test Mode is off. Normal local playback is restored.",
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
        ? "This suppresses browser audio and opens only the verified deterministic non-spoiler fixture in The Telephone."
        : "Normal prepared local playback will resume.",
      confirm: enabled ? "Enable Silent Test Mode" : "Leave Silent Test Mode",
      destructive: enabled,
      onConfirm: () => changeSilentTestMode(enabled),
    });
  }

  function startSilentTestDelivery() {
    const fixture = state?.silent_test_fixture;
    if (!state?.silent_test_mode || !fixture || busy) return;
    void performAction("start", {
      adventure_id: fixture.adventure_id,
      revision: fixture.revision,
      allow_replay: true,
    });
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
    app.append(sectionHeading("phone", "The Telephone", "Your prepared mystery player."));
    const playerLocked = Boolean(
      adventure.pending_action,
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
    const playbackControls = node("div", "playback-control-row");
    const rewindButton = button(
      "↺ 15s",
      "button-secondary rewind-button",
      () => {
        if (!rewindAudio(audio)) return;
        playbackSeeked = true;
        updatePlaybackPosition();
      },
      { disabled: audio.dataset.clipLoaded !== "true" || silentAudio || playerLocked },
    );
    rewindButton.id = "rewind-15";
    rewindButton.dataset.blocked = String(silentAudio || playerLocked);
    rewindButton.setAttribute("aria-label", "Rewind 15 seconds");
    playbackControls.append(playButton, rewindButton);
    audioPanel.append(
      transmissionHeading,
      audioStatus,
      playbackControls,
      position,
      playbackError,
    );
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
    if (shouldShowHistoryFeedback(adventure, state)) {
      player.append(createFeedbackControls(adventure));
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

  function shouldShowHistoryFeedback(adventure, currentState) {
    return (
      ["completed", "failed"].includes(adventure?.status)
      && adventure?.event_kind === "ordinary"
      && adventure.adventure_id !== currentState?.silent_test_fixture?.adventure_id
      && currentState?.silent_test_mode !== true
    );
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
        button("Back to Adventure", "button-primary", () => goto("telephone")),
      );
      app.append(sectionHeading("keypad", "Enter Answer", "Four digits are evaluated only after Submit."), info);
      return;
    }
    const submissionLocked = Boolean(
      adventure.pending_action,
    );
    app.append(sectionHeading("keypad", "Enter Answer", "Use the telephone-style keypad. Nothing is evaluated until you submit."));
    const panel = node("section", "surface-card keypad-shell");
    panel.append(node("p", "eyebrow", "Current adventure"));
    panel.append(node("p", "body-copy", adventure.title));
    const back = button("Back to Adventure", "button-quiet button-wide", () => goto("telephone"));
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
        if (isPlayerPage()) keypadDraft = answerValue;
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
      toolsOpen: app.querySelector(".production-tools-drawer")?.open === true,
      storageOpen: app.querySelector("[data-storage-drawer]")?.open === true,
      scrollX: window.scrollX,
      scrollY: window.scrollY,
    };
    app.replaceChildren();
    app.append(sectionHeading("package", "The Production Office", "Make story recordings and manage prepared story packages."));
    const studioPack = card("Studio Pack", null);
    studioPack.classList.add("studio-pack-bar");
    studioPack.append(
      node(
        "p",
        "muted-copy",
        "Share the spoiler-free Showrunner Brief, history rollup, and verified enabled Sound Archive list.",
      ),
    );
    const studioPackStatus = node("p", "report-copy-status", "Preparing the spoiler-free Studio Pack…");
    studioPackStatus.id = "studio-pack-status";
    studioPackStatus.setAttribute("role", "status");
    studioPackStatus.setAttribute("aria-live", "polite");
    const studioPackActions = node("div", "studio-pack-actions");
    studioPackActions.append(
      button(
        "Download Studio Pack",
        "button-primary",
        () => { void downloadFile("api/production/studio-pack", "boomyers-studio-pack.json"); },
      ),
      button(
        "Copy Studio Pack",
        "button-secondary",
        () => {
          if (!studioPackCache) return;
          if (copyTextSynchronously(studioPackCache.studio_pack_text)) {
            showCopySuccessToast("Studio Pack copied.");
          } else {
            showReportDialog(studioPackCache.studio_pack_text, "View / Copy Studio Pack");
          }
        },
        { id: "copy-studio-pack", disabled: true },
      ),
      button(
        "View / Copy Studio Pack",
        "button-quiet",
        () => { void showStudioPack(); },
      ),
    );
    studioPack.append(studioPackStatus, studioPackActions);
    app.append(studioPack);
    preloadStudioPack();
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
    tools.append(renderAmbienceRepairCard());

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
    tools.append(renderStorageDrawer(reviewViewState.storageOpen));
    app.append(tools);
    const toolsDrawer = app.querySelector(".production-tools-drawer");
    if (toolsDrawer) {
      toolsDrawer.open = reviewViewState.toolsOpen
        || Boolean(
          ambienceRepairFile
          || ambienceRepairBusy
          || ambienceRepairPreview
          || ambienceRepairError
          || ambienceRepairNotice,
        );
    }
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

  function invalidateStorageBreakdown() {
    if (storageBreakdownLoaded) storageBreakdownStale = true;
  }

  async function loadStorageBreakdown() {
    if (storageBreakdownLoading) return;
    storageBreakdownLoading = true;
    storageBreakdownError = "";
    if (currentPage === "production") renderProduction();
    try {
      const result = await api("api/storage/breakdown");
      if (
        !result
        || !Array.isArray(result.categories)
        || !Array.isArray(result.protected_jobs)
        || !Array.isArray(result.unimported_packages)
        || !result.cleanup_actions
        || typeof result.total_size !== "string"
      ) {
        throw new Error("The storage breakdown response was incomplete.");
      }
      storageBreakdown = result;
      storageBreakdownLoaded = true;
      storageBreakdownStale = false;
    } catch (error) {
      storageBreakdownError = formatErrorForDisplay(
        error,
        "Storage could not be measured safely.",
      );
    } finally {
      storageBreakdownLoading = false;
      if (currentPage === "production") renderProduction();
    }
  }

  function confirmStorageCleanup(action, label, bytes, size) {
    const protectedText = {
      unused_masters:
        "Only verified unused masters/ copies are removed. Playable story audio, installed stories, the Sound Archive, every job, active gameplay, and the permanent History Ledger stay untouched.",
      imported_packages:
        "Only exact source ZIPs for already-installed and verified revisions are removed. Unimported ZIPs, active or uncertain jobs, installed stories, the Sound Archive, active gameplay, and the permanent History Ledger stay untouched.",
      finished_caches:
        "Only finished cache files and duplicate clips already verified in the Sound Archive are removed. Every queued, active, paused, or billing-uncertain job and its resume files, playable stories, the Sound Archive, active gameplay, and the permanent History Ledger stay untouched.",
      cancelled_jobs:
        "Only cancelled or owner-dismissed story job metadata, matching reports, and plans no remaining non-cancelled job references are removed. Cleanup is refused while any production worker is running. Active, paused, and completed jobs, playable audio, The Sound Archive, and the permanent History Ledger stay untouched.",
    }[action];
    confirmAction({
      icon: "warning",
      title: label,
      message: `This can reclaim exactly ${size} (${bytes.toLocaleString()} bytes). ${protectedText}`,
      confirm: "Remove Verified Files",
      destructive: true,
      onConfirm: async () => {
        await performStorageAction(
          "api/storage/cleanup",
          { action, expected_reclaimable_bytes: bytes },
          "bytes_reclaimed",
          "Storage clean-up finished.",
        );
      },
    });
  }

  async function performStorageAction(
    path,
    body,
    resultField,
    successMessage,
    resultType = "number",
  ) {
    storageCleanupBusy = true;
    renderProduction();
    try {
      const result = await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (
        !result.breakdown
        || !Array.isArray(result.breakdown.categories)
        || !Array.isArray(result.breakdown.protected_jobs)
        || !Array.isArray(result.breakdown.unimported_packages)
        || typeof result[resultField] !== resultType
      ) {
        throw new Error("The server did not verify the storage action result.");
      }
      storageBreakdown = result.breakdown;
      storageBreakdownLoaded = true;
      storageBreakdownStale = false;
      if (body?.action === "cancelled_jobs") {
        await loadLatestBatchJob();
      }
      notify(result.summary || successMessage, "success", true);
    } catch (error) {
      storageBreakdownStale = storageBreakdownLoaded;
      throw error;
    } finally {
      storageCleanupBusy = false;
      if (currentPage === "production") renderProduction();
    }
  }

  function confirmDismissProtectedJob(job) {
    confirmAction({
      icon: "warning",
      title: "Dismiss Stale Job",
      message: `Dismiss “${job.title}” (${job.kind} job, ${job.status})? This cancels resume for this job so its leftover caches can be cleaned up. Installed stories, The Sound Archive, and the permanent History Ledger will remain untouched.`,
      confirm: "Dismiss Stale Job",
      destructive: true,
      onConfirm: async () => {
        await performStorageAction(
          "api/storage/dismiss-job",
          { kind: job.kind, job_id: job.job_id },
          "job_id",
          "The stale production job was dismissed.",
          "string",
        );
      },
    });
  }

  function confirmDeleteUnimportedPackage(packageInfo) {
    confirmAction({
      icon: "warning",
      title: "Delete Story ZIP",
      message: `Delete “${packageInfo.title}” (${packageInfo.size}, ${packageInfo.bytes.toLocaleString()} bytes)? Only this ZIP will be removed. Installed stories, The Sound Archive, and the permanent History Ledger will remain untouched.`,
      confirm: "Delete ZIP",
      destructive: true,
      onConfirm: async () => {
        await performStorageAction(
          "api/storage/delete-package",
          {
            filename: packageInfo.filename,
            expected_bytes: packageInfo.bytes,
          },
          "bytes_deleted",
          "The unimported story ZIP was deleted.",
        );
      },
    });
  }

  function renderStorageDrawer(restoreOpen) {
    const drawer = node("details", "production-drawer production-storage-drawer");
    drawer.dataset.storageDrawer = "true";
    drawer.open = restoreOpen;
    drawer.append(node("summary", "", "Storage & Clean-Up"));
    const content = node("div", "storage-content");
    const refresh = button(
      storageBreakdownLoading ? "Measuring storage…" : "Refresh Storage",
      "button-secondary button-wide",
      () => { void loadStorageBreakdown(); },
      { disabled: storageBreakdownLoading || storageCleanupBusy },
    );
    content.append(refresh);
    if (storageBreakdownLoading) {
      const loading = node("section", "loading-card storage-loading");
      loading.setAttribute("role", "status");
      loading.append(
        node("span", "loading-indicator"),
        node("p", "", "Measuring BooMyers storage…"),
      );
      content.append(loading);
    } else if (storageBreakdownError) {
      const error = node("p", "dialog-error", storageBreakdownError);
      error.setAttribute("role", "alert");
      content.append(error);
    } else if (!storageBreakdownLoaded) {
      content.append(node(
        "p",
        "muted-copy",
        "Storage is measured only when this section is opened or refreshed.",
      ));
    } else if (storageBreakdown) {
      if (storageBreakdownStale) {
        content.append(node(
          "p",
          "storage-stale-note",
          "Storage may have changed since this measurement. Refresh before clean-up.",
        ));
      }
      content.append(
        node("h3", "storage-total", `Total BooMyers data: ${storageBreakdown.total_size}`),
        node(
          "p",
          `storage-warning storage-warning-${storageBreakdown.backup_warning_level || "normal"}`,
          storageBreakdown.backup_warning,
        ),
      );
      const categories = node("div", "storage-category-list");
      for (const category of storageBreakdown.categories) {
        const row = node("article", "storage-category");
        const title = node("h4", "", category.title);
        const amount = node("strong", "storage-category-size", category.size);
        row.append(
          node("div", "storage-category-heading"),
        );
        row.firstChild.append(title, amount);
        row.append(
          node("span", `storage-protection storage-protection-${category.protection === "Protected" ? "protected" : "reclaimable"}`, category.protection),
          node("p", "muted-copy", category.description),
        );
        categories.append(row);
      }
      content.append(categories);
      if (storageBreakdown.protected_jobs.length) {
        const jobs = node("section", "storage-owner-list");
        jobs.append(node("h3", "storage-list-title", "Protected Production Jobs"));
        for (const job of storageBreakdown.protected_jobs) {
          const row = node("article", "storage-owner-item");
          row.append(
            node("h4", "", job.title),
            node("p", "muted-copy", `${job.kind} job · ${job.status}`),
            node("p", "storage-owner-note", job.reason),
          );
          if (job.updated_at) {
            row.append(node("p", "storage-owner-date", `Updated ${job.updated_at}`));
          }
          row.append(button(
            "Dismiss Stale Job",
            "button-secondary button-wide",
            () => confirmDismissProtectedJob(job),
            {
              disabled: storageCleanupBusy
                || storageBreakdownStale
                || job.can_dismiss !== true,
            },
          ));
          jobs.append(row);
        }
        content.append(jobs);
      }
      if (storageBreakdown.unimported_packages.length) {
        const packages = node("section", "storage-owner-list");
        packages.append(node("h3", "storage-list-title", "Unimported Story ZIPs"));
        for (const packageInfo of storageBreakdown.unimported_packages) {
          const row = node("article", "storage-owner-item");
          row.append(
            node("h4", "", packageInfo.title),
            node(
              "p",
              "muted-copy",
              packageInfo.revision
                ? `Revision ${packageInfo.revision} · ${packageInfo.size}`
                : `Revision unavailable · ${packageInfo.size}`,
            ),
            node("p", "storage-owner-note", packageInfo.status_note),
          );
          row.append(button(
            "Delete ZIP",
            "button-secondary button-wide",
            () => confirmDeleteUnimportedPackage(packageInfo),
            { disabled: storageCleanupBusy || storageBreakdownStale },
          ));
          packages.append(row);
        }
        content.append(packages);
      }
      const cleanupActions = [
        ["unused_masters", "Remove Unused Master Copies"],
        ["imported_packages", "Delete Already-Imported Story ZIPs"],
        ["finished_caches", "Clear Finished Job Caches & Temporary Artefacts"],
        ["cancelled_jobs", "Clear Cancelled Story Job Records"],
      ];
      const actionList = node("div", "storage-action-list");
      for (const [action, label] of cleanupActions) {
        const details = storageBreakdown.cleanup_actions[action];
        const bytes = Number(details?.reclaimable_bytes || 0);
        const size = details?.reclaimable_size || formatBytes(bytes);
        const row = node("section", "storage-cleanup-action");
        row.append(
          node("h4", "", label),
          node("p", "muted-copy", `${size} can be reclaimed after verification.`),
          button(
            label,
            "button-secondary button-wide",
            () => confirmStorageCleanup(action, label, bytes, size),
            {
              disabled: storageCleanupBusy || storageBreakdownStale || bytes <= 0,
            },
          ),
        );
        actionList.append(row);
      }
      content.append(actionList);
    }
    drawer.append(content);
    drawer.addEventListener("toggle", () => {
      if (
        drawer.open
        && (!storageBreakdownLoaded || storageBreakdownStale)
        && !storageBreakdownLoading
      ) {
        void loadStorageBreakdown();
      }
    });
    return drawer;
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

  function productionListLoading(message) {
    const loading = node("section", "loading-card production-list-loading");
    loading.setAttribute("role", "status");
    loading.append(node("span", "loading-indicator"), node("p", "", message));
    return loading;
  }

  function renderAmbienceRepairCard() {
    const panel = card("Repair Installed Story Ambience", null);
    const adventures = Array.isArray(
      state?.production_office?.ambience_repair_adventures,
    )
      ? state.production_office.ambience_repair_adventures
      : [];
    let selectedAdventure = adventures.find((item) => (
      item?.adventure_id === ambienceRepairAdventureId
      && String(item?.revision) === ambienceRepairRevision
    ));
    if (!selectedAdventure && adventures.length) {
      selectedAdventure = adventures[0];
      ambienceRepairAdventureId = selectedAdventure.adventure_id;
      ambienceRepairRevision = String(selectedAdventure.revision);
    } else if (!selectedAdventure) {
      ambienceRepairAdventureId = "";
      ambienceRepairRevision = "";
    }
    panel.append(node(
      "p",
      "body-copy",
      "Restore only missing looping Sound Archive ambience on an already-installed story. This local repair uses the installed 8 kHz WAVs and costs £0.00; it makes no provider calls and requires no master files.",
    ));
    panel.append(button(
      selectedAdventure
        ? `${selectedAdventure.title} · rev ${selectedAdventure.revision}`
        : "No published installed adventures available",
      "button-secondary button-wide",
      () => openAmbienceRepairAdventurePicker(adventures),
      {
        disabled: ambienceRepairBusy || adventures.length === 0,
        id: "ambience-repair-adventure-picker",
      },
    ));
    panel.append(jsonFilePicker(
      "Production JSON",
      ".json,application/json,text/json,text/plain,application/octet-stream",
      ambienceRepairFile,
      ambienceRepairBusy,
      (file) => {
        ambienceRepairFile = file;
        ambienceRepairPayload = null;
        ambienceRepairPreview = null;
        ambienceRepairReport = "";
        ambienceRepairError = "";
        ambienceRepairNotice = "";
      },
    ));
    const consentLabel = node("label", "checkbox-row");
    const consent = node("input");
    consent.type = "checkbox";
    consent.checked = ambienceRepairConfirmedUnmixed;
    consent.disabled = ambienceRepairBusy;
    consent.setAttribute(
      "aria-label",
      "Confirm previously layered ambience was explicitly removed",
    );
    consent.addEventListener("change", () => {
      ambienceRepairConfirmedUnmixed = consent.checked;
      ambienceRepairPreview = null;
      ambienceRepairReport = "";
      ambienceRepairError = "";
      ambienceRepairNotice = "";
      renderProduction();
    });
    consentLabel.append(
      consent,
      node(
        "span",
        "",
        "I have explicitly removed any previously layered ambience from the selected event WAVs.",
      ),
    );
    panel.append(consentLabel, node(
      "p",
      "muted-copy",
      "Leave this unchecked unless the installed WAVs were actually un-mixed. An unchanged repair is always blocked from being layered twice.",
    ));
    const previewButton = button(
      ambienceRepairBusy ? "Checking installed story…" : "Preview Repair (Free)",
      "button-primary button-wide",
      () => { void previewInstalledAmbienceRepair(); },
      {
        disabled: ambienceRepairBusy
          || !ambienceRepairAdventureId
          || !/^[1-9][0-9]{0,5}$/.test(ambienceRepairRevision)
          || !selectedAdventure
          || !ambienceRepairFile,
      },
    );
    panel.append(previewButton);
    if (ambienceRepairError) {
      panel.append(node(
        "p",
        "error-message",
        formatErrorForDisplay(ambienceRepairError),
      ));
    }
    if (ambienceRepairNotice) {
      const notice = node("p", "success-message ambience-repair-notice");
      notice.append(document.createTextNode(ambienceRepairNotice));
      if (ambienceRepairReport) {
        notice.append(
          document.createTextNode(" Offline report saved as "),
          node("code", "ambience-repair-report-name", ambienceRepairReport),
          document.createTextNode("."),
        );
      }
      panel.append(notice);
    }
    if (ambienceRepairReport) {
      panel.append(button(
        "View / Download Repair Report",
        "button-secondary button-wide",
        () => { void viewAmbienceRepairReport(ambienceRepairReport); },
      ));
    }
    if (ambienceRepairPreview) {
      const preview = ambienceRepairPreview;
      const details = node("section", "ambience-repair-preview");
      details.setAttribute("aria-live", "polite");
      details.append(
        statusRow("Adventure", `${preview.adventure_id}@${preview.revision}`),
        statusRow("Exact events to update", String(preview.events.length)),
        statusRow("Provider calls", "0"),
        statusRow("Estimated cost", "£0.00"),
      );
      for (const event of preview.events) {
        const eventCard = node("article", "review-item-card");
        eventCard.append(
          node("h4", "", event.event_id),
          node("p", "muted-copy", event.file),
          node(
            "p",
            "body-copy",
            `${event.duration_seconds} seconds · ${event.cues.length} looping ambience bed(s)`,
          ),
        );
        for (const cue of event.cues) {
          const assetLine = node(
            "p",
            "muted-copy ambience-repair-asset-id",
            `${cue.asset_id} revision ${cue.revision} · ${cue.gain_db} dB · starts at ${cue.start_seconds}s`,
          );
          eventCard.append(assetLine);
        }
        details.append(eventCard);
      }
      details.append(button(
        "Apply Repair",
        "button-danger button-wide",
        () => confirmInstalledAmbienceRepair(),
        { disabled: ambienceRepairBusy || !preview.preview_hash },
      ));
      panel.append(details);
    }
    return panel;
  }

  function openAmbienceRepairAdventurePicker(adventures) {
    const choices = node("div", "dialog-choice-list");
    for (const adventure of adventures) {
      const option = button(
        `${adventure.title} · rev ${adventure.revision}`,
        "button-secondary button-wide",
        () => {
          ambienceRepairAdventureId = adventure.adventure_id;
          ambienceRepairRevision = String(adventure.revision);
          ambienceRepairPayload = null;
          ambienceRepairPreview = null;
          ambienceRepairReport = "";
          ambienceRepairError = "";
          ambienceRepairNotice = "";
          dialog.close();
          renderProduction();
        },
      );
      option.setAttribute(
        "aria-pressed",
        String(
          adventure.adventure_id === ambienceRepairAdventureId
          && String(adventure.revision) === ambienceRepairRevision
        ),
      );
      choices.append(option);
    }
    setDialog({
      icon: "package",
      title: "Choose an installed adventure",
      content: choices,
      actions: [{
        label: "Close",
        className: "button-primary",
        onClick: () => dialog.close(),
      }],
    });
  }

  async function previewInstalledAmbienceRepair() {
    if (
      ambienceRepairBusy
      || !ambienceRepairAdventureId
      || !ambienceRepairRevision
      || !ambienceRepairFile
    ) return;
    ambienceRepairBusy = true;
    ambienceRepairPreview = null;
    ambienceRepairPayload = null;
    ambienceRepairReport = "";
    ambienceRepairError = "";
    ambienceRepairNotice = "";
    renderProduction();
    try {
      const parsedProduction = await readBatchJson(ambienceRepairFile);
      if (!Array.isArray(parsedProduction.sfx_cues)) {
        throw new Error("The selected Production JSON must contain an sfx_cues list.");
      }
      ambienceRepairPayload = { sfx_cues: parsedProduction.sfx_cues };
      const preview = await api(
        state?.production_office?.ambience_repair_preview_endpoint
          || "api/prepared-adventures/ambience-repair/preview",
        {
          method: "POST",
          body: JSON.stringify({
            adventure_id: ambienceRepairAdventureId,
            revision: Number(ambienceRepairRevision),
            production: ambienceRepairPayload,
            confirmed_unmixed: ambienceRepairConfirmedUnmixed,
          }),
        },
      );
      ambienceRepairPreview = preview;
      ambienceRepairReport = preview.report || "";
    } catch (error) {
      if (error?.status === 409) ambienceRepairPreview = null;
      ambienceRepairReport = error?.details?.report || "";
      ambienceRepairError = formatErrorForDisplay(
        error,
        "The installed-story ambience preview failed.",
      );
    } finally {
      ambienceRepairBusy = false;
      renderProduction();
    }
  }

  async function viewAmbienceRepairReport(filename) {
    if (!/^[0-9a-f]{32}\.txt$/.test(filename || "")) {
      notify("The repair report reference is invalid.", "error", true);
      return;
    }
    try {
      const response = await fetch(
        `api/prepared-adventures/ambience-repair/reports/${filename}`,
        {
          cache: "no-store",
          credentials: "same-origin",
        },
      );
      if (!response.ok) {
        throw new Error(
          `The repair report could not be opened (HTTP ${response.status}). Refresh and try again.`,
        );
      }
      const blob = await response.blob();
      const report = await blob.text();
      if (!response.headers.get("content-type")?.includes("text/plain")) {
        throw new Error("The repair report response was not plain text.");
      }
      const objectUrl = URL.createObjectURL(blob);
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
      const preformatted = node("pre", "report-viewer-text");
      preformatted.textContent = report;
      preformatted.tabIndex = 0;
      preformatted.setAttribute("aria-label", "Installed ambience repair report");
      const feedback = node("p", "report-copy-status");
      feedback.setAttribute("role", "status");
      feedback.setAttribute("aria-live", "polite");
      const content = node("div", "report-viewer");
      content.append(preformatted, feedback);
      setDialog({
        icon: "document",
        title: "Installed Ambience Repair Report",
        content,
        actions: [
          {
            label: "Download Report",
            className: "button-secondary",
            onClick: () => {
              const link = document.createElement("a");
              link.href = objectUrl;
              link.download = "boomyers-ambience-repair-report.txt";
              link.rel = "noopener";
              link.hidden = true;
              document.body.append(link);
              try {
                link.click();
              } finally {
                link.remove();
              }
            },
          },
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
    } catch (error) {
      notify(
        formatErrorForDisplay(error, "The repair report could not be opened."),
        "error",
        true,
      );
    }
  }

  function confirmInstalledAmbienceRepair() {
    if (
      !ambienceRepairPreview
      || !ambienceRepairPayload
      || ambienceRepairBusy
    ) return;
    const eventNames = ambienceRepairPreview.events
      .map((event) => event.event_id)
      .join(", ");
    confirmAction({
      icon: "warning",
      title: "Repair installed story ambience?",
      message: `This will atomically replace only the selected event WAVs (${eventNames}) and update their installed manifest hashes. Every event must pass the telephone-quality gate or all changes will be rolled back. The History Ledger, other adventures, The Sound Archive, and media files are not changed. This is offline and costs £0.00.`,
      confirm: "Repair installed WAVs",
      destructive: true,
      repairConfirmation: true,
      onConfirm: async () => {
        ambienceRepairBusy = true;
        ambienceRepairReport = "";
        ambienceRepairError = "";
        try {
          const result = await api(
            state?.production_office?.ambience_repair_apply_endpoint
              || "api/prepared-adventures/ambience-repair/apply",
            {
              method: "POST",
              body: JSON.stringify({
                adventure_id: ambienceRepairAdventureId,
                revision: Number(ambienceRepairRevision),
                production: ambienceRepairPayload,
                confirmed_unmixed: ambienceRepairConfirmedUnmixed,
                preview_hash: ambienceRepairPreview.preview_hash,
              }),
            },
          );
          ambienceRepairPreview = null;
          ambienceRepairReport = result.report || "";
          ambienceRepairNotice = `Repair completed for ${result.updated_events.join(", ")}.`;
          if (!result.report) {
            ambienceRepairNotice += (
              " The repair report could not be saved; check local storage diagnostics."
            );
          }
          try {
            await loadState();
          } catch (_error) {
            ambienceRepairNotice += " Refresh BooMyers to reload current state.";
          }
        } catch (error) {
          if (error?.status === 409) ambienceRepairPreview = null;
          ambienceRepairReport = error?.details?.report || "";
          ambienceRepairError = formatErrorForDisplay(
            error,
            "The installed-story ambience repair failed.",
          );
          throw error;
        } finally {
          ambienceRepairBusy = false;
          renderProduction();
        }
      },
    });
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
    panel.append(node("p", "muted-copy voice-quality-note", "Voice quality: 3.8 Flash (supports per-role Flash-Lite split)"));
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
    const batchingLabel = node("label", "checkbox-row");
    const batchingToggle = node("input");
    batchingToggle.type = "checkbox";
    batchingToggle.checked = pausedJobSelected
      && typeof batchJob?.combine_two_speaker_scenes === "boolean"
      ? batchJob.combine_two_speaker_scenes
      : combineTwoSpeakerScenes;
    batchingToggle.disabled = pausedJobSelected;
    batchingToggle.setAttribute(
        "aria-label",
        "Combine 2-speaker banter into single calls",
    );
    batchingToggle.addEventListener("change", () => {
        combineTwoSpeakerScenes = batchingToggle.checked;
        batchPlan = null;
        batchError = "";
        renderProduction();
    });
    batchingLabel.append(
        batchingToggle,
        node("span", "", "Combine 2-speaker banter into single calls"),
    );
    panel.append(batchingLabel);
    if (pausedJobSelected) {
        panel.append(node(
          "p",
          "muted-copy picker-lock-note",
          "Scene batching is locked to the choice saved with this paused job.",
        ));
    }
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
    if (!batchJobsLoaded) {
      panel.append(productionListLoading("Loading recent story jobs…"));
    }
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
      const speechModels = batchPlan.speech_model_breakdown || {};
      const flash = speechModels["gemini-3.8-flash-tts"] || {};
      const flashLite = speechModels["gemini-3.8-flash-lite-tts"] || {};
      const speechCosts = batchPlan.estimated_cost_usd?.speech_by_model_usd || {};
      const musicRequests = Object.entries(batchPlan.model_counts || {})
        .filter(([model]) => model.startsWith("lyria-"))
        .reduce((total, [, values]) => total + (values.billable || 0), 0);
      const speechRequests = (flash.billable || 0) + (flashLite.billable || 0);
      panel.append(
        statusRow("Playback events", String(batchPlan.event_count)),
        statusRow("Billable requests", String(batchPlan.request_count)),
        statusRow(
          "3.8 Flash",
          `${flash.planned || 0} planned · ${flash.cached || 0} cached · ${flash.billable || 0} / 100 billable`,
        ),
        statusRow(
          "3.8 Flash-Lite",
          `${flashLite.planned || 0} planned · ${flashLite.cached || 0} cached · ${flashLite.billable || 0} / 100 billable`,
        ),
        statusRow(
          "Estimated speech cost",
          `Flash $${Number(speechCosts["gemini-3.8-flash-tts"] || 0).toFixed(4)} · Flash-Lite $${Number(speechCosts["gemini-3.8-flash-lite-tts"] || 0).toFixed(4)}`,
        ),
        statusRow("Speech requests", String(speechRequests)),
        statusRow("Music requests", String(musicRequests)),
        statusRow(
          "Combined speech + music",
          String(speechRequests + musicRequests),
        ),
        statusRow(
          "Two-speaker calls",
          `${batchPlan.planned_multi_speaker_calls || 0} planned (${batchPlan.multi_speaker_call_count || 0} including cache hits)`,
        ),
        statusRow(
          "Single-speaker calls",
          String(batchPlan.planned_single_speaker_calls || 0),
        ),
        statusRow(
          "Requests saved by batching",
          String(batchPlan.requests_saved_by_batching || 0),
        ),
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
    const canStart = Boolean(batchPlan) || (
      batchJob?.status === "paused"
      && batchJob?.continue_available !== true
    );
    if (canStart && (
      !batchJob?.job_id
      || batchJob.status === "paused"
      || ["completed", "needs_review", "failed", "billing_uncertain", "cancelled"].includes(batchJob.status)
    )) {
      const modeLabel = node("div", "field-label", "Recording choice");
      const pausedMode = batchJob?.status === "paused"
        && !batchPlan
        && batchJob?.continue_available !== true;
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
        pausedMode
          ? "Resume Story Production"
          : "Start Story Production",
        "button-primary button-wide",
        pausedMode ? resumeBatchJob : startBatchJob,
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
          meta: `${batchJobDisplayStatus(job)} · ${batchSafeCount(job.story_pieces_ready, batchSafeCount(job.completed_items))} / ${batchSafeCount(job.story_pieces_total, batchSafeCount(job.total_items))}`,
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
              batchPollingController?.abort();
              batchPollingController = null;
              batchJob = selectedJob;
              batchError = "";
              renderProduction();
            },
            "package",
          ),
        ));
      }
      const paidRequestsSent = batchSafeCount(
        batchJob.paid_requests_sent,
        batchSafeCount(batchJob.requests_counted, batchSafeCount(batchJob.requests_started)),
      );
      const approvedBillableRequests = batchSafeCount(
        batchJob.approved_billable_requests,
        batchSafeCount(
          batchJob.max_provider_requests,
          batchSafeCount(batchJob.max_requests, batchSafeCount(batchJob.request_count)),
        ),
      );
      const storyPiecesReady = batchSafeCount(
        batchJob.story_pieces_ready,
        batchSafeCount(batchJob.completed_items),
      );
      const storyPiecesTotal = batchSafeCount(
        batchJob.story_pieces_total,
        batchSafeCount(batchJob.total_items),
      );
      const hasPieceBreakdown = batchJob.story_piece_breakdown_available === true
        && Number.isSafeInteger(batchJob.story_pieces_newly_recorded)
        && Number.isSafeInteger(batchJob.story_pieces_cached)
        && Number.isSafeInteger(batchJob.story_pieces_remaining);
      const piecesReadyText = hasPieceBreakdown
        ? (
          `${storyPiecesReady} / ${storyPiecesTotal} ready · `
          + `${batchSafeCount(batchJob.story_pieces_newly_recorded)} newly recorded · `
          + `${batchSafeCount(batchJob.story_pieces_cached)} cached · `
          + `${batchSafeCount(batchJob.story_pieces_remaining)} remaining`
        )
        : `${storyPiecesReady} / ${storyPiecesTotal} ready`;
      panel.append(
        statusRow(
          "Status",
          batchJobDisplayStatus(batchJob),
        ),
        statusRow("Progress", batchProgressMessage(batchJob)),
        statusRow(
          "Paid requests sent",
          `${paidRequestsSent} / ${approvedBillableRequests}`,
        ),
        statusRow("Story pieces ready", piecesReadyText),
        ...(typeof batchJob.story_piece_helper_note === "string"
          ? [node("p", "muted-copy story-piece-helper", batchJob.story_piece_helper_note)]
          : []),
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
      if (batchJob.continue_available === true) {
        panel.append(button(
          "Continue Interrupted Production",
          "button-primary button-wide",
          verifyAndContinueBatchJob,
          {
            disabled: batchBusy || info.provider_execution_enabled !== true,
          },
        ));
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
        const modelStatuses = batchJob.tts_model_status || {};
        for (const [model, label] of [
          ["gemini-3.8-flash-tts", "3.8 Flash"],
          ["gemini-3.8-flash-lite-tts", "3.8 Flash-Lite"],
        ]) {
          const status = modelStatuses[model];
          if (status) {
            panel.append(statusRow(
              label,
              `${status.status === "rate_limited" ? "daily limit reached" : "available"} · ${status.remaining_requests || 0} requests remaining`,
            ));
          }
        }
        if (batchJob.stage === "rate_limited") {
          panel.append(node(
            "p",
            "availability-note",
            batchJob.next_action
              || "One speech model reached its limit. The other model's eligible work and music have finished; no automatic retry was made. Resume this saved plan after the affected model's limit resets.",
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
      if (batchJob.package_available || batchJob.review_report_endpoint) {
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
      } else if (batchJob.package_cleanup_status === "imported_zip_cleared") {
        const cleanup = batchJob.auto_cleanup;
        const installedNote = cleanup?.caches_cleaned
          ? "Installed in Adventure Library (build files cleaned)"
          : cleanup?.deferred_reason
            ? `Installed in Adventure Library — ${cleanup.deferred_reason}`
            : cleanup
              ? "Installed in Adventure Library; some temporary files could not be removed."
              : "Installed in Adventure Library; the saved package ZIP has been cleared from storage.";
        panel.append(node(
          "p",
          "availability-note",
          installedNote,
        ));
      } else if (batchJob.import_status === "ready") {
        panel.append(node(
          "p",
          "availability-note",
          "Installed in Adventure Library.",
        ));
      }
    }
    app.append(panel);
    if (!batchJobsLoaded) loadLatestBatchJob();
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
    if (!voicePhraseBatchJobsLoaded) {
      panel.append(productionListLoading("Loading recent voice phrase jobs…"));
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
    if (!sfxBatchJobsLoaded) {
      panel.append(productionListLoading("Loading recent sound effect jobs…"));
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
      invalidateStorageBreakdown();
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
    invalidateStorageBreakdown();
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
    invalidateStorageBreakdown();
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
      const cleanup = response.job?.auto_cleanup;
      if (cleanup?.zip_deleted) {
        const freed = `freed ${formatBytes(cleanup.bytes_freed || 0)} of build files.`;
        const deferred = cleanup?.deferred_reason
          ? ` ${cleanup.deferred_reason}`
          : "";
        showCopySuccessToast(
          `Story imported and ready to play — ${freed}${deferred}`,
        );
      } else if (cleanup?.deferred_reason) {
        showCopySuccessToast(
          `Story imported and ready to play — ${cleanup.deferred_reason}`,
        );
      } else if (cleanup?.attempted) {
        showCopySuccessToast(
          "Story imported and ready to play — some temporary files could not be removed.",
        );
      } else {
        showCopySuccessToast("Story imported and ready to play.");
      }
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
      production.combine_two_speaker_scenes = combineTwoSpeakerScenes;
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

  async function verifyAndContinueBatchJob() {
    if (batchBusy || !batchJob?.job_id) return;
    const jobId = batchJob.job_id;
    batchBusy = true;
    batchError = "";
    renderProduction();
    try {
      const verification = await api(
        `api/batch-production/jobs/${jobId}/continue-verification`,
      );
      if (batchJob?.job_id === jobId && currentPage === "production") {
        showContinueBatchDialog(verification);
      }
    } catch (error) {
      batchError = formatErrorForDisplay(
        error,
        "The saved audio could not be verified for Continue.",
      );
    } finally {
      batchBusy = false;
      if (currentPage === "production") renderProduction();
    }
  }

  function showContinueBatchDialog(verification) {
    const verified = batchSafeCount(verification?.verified_clips);
    const total = batchSafeCount(verification?.total_clips);
    const remaining = batchSafeCount(verification?.remaining_requests);
    const alreadySent = batchSafeCount(verification?.already_sent);
    const minimum = batchSafeCount(
      verification?.minimum_request_limit,
      alreadySent + remaining,
    );
    const maximum = batchSafeCount(
      verification?.maximum_request_limit,
      10000,
    );
    const content = node("div", "continue-dialog-content");
    content.append(
      node(
        "p",
        "body-copy",
        verification?.stop_reason_title || "Production was interrupted",
      ),
      node(
        "p",
        "muted-copy",
        verification?.stop_reason_detail || "The saved audio will be verified again before continuing.",
      ),
      node(
        "p",
        "continue-verification-count",
        `${verified} of ${total} clips verified intact on disk · ${remaining} remaining requests needed to finish`,
      ),
      node(
        "p",
        "muted-copy",
        `Cumulative request limit: ${alreadySent} already sent + ${remaining} remaining = at least ${minimum}.`,
      ),
      node(
        "p",
        "continue-billing-acknowledgement",
        verification?.billing_acknowledgement
          || "An interrupted request may already have been billed. Continuing requests only audio missing from the disk check.",
      ),
    );
    const limit = node("input", "form-input");
    limit.type = "number";
    limit.min = String(minimum);
    limit.max = String(maximum);
    limit.step = "1";
    limit.value = String(minimum);
    limit.id = "continue-request-limit";
    limit.setAttribute("aria-label", "Cumulative request limit");
    const limitLabel = node("label", "field-label", "Cumulative request limit");
    limitLabel.append(limit);
    const approvalLabel = node("label", "checkbox-row");
    const approval = node("input");
    approval.type = "checkbox";
    approval.id = "continue-spend-approval";
    approvalLabel.append(
      approval,
      node(
        "span",
        "",
        verification?.billing_may_have_occurred === true
          ? "I understand the interrupted request may already have been billed by Google, and approve continuing within the cumulative request limit above."
          : "I approve continuing this saved plan within the cumulative request limit above.",
      ),
    );
    content.append(limitLabel, approvalLabel);
    setDialog({
      icon: "info",
      title: "Continue interrupted production?",
      content,
      scrollableConfirmation: true,
      actions: [
        {
          label: "Cancel",
          className: "button-quiet",
          onClick: () => dialog.close(),
        },
        {
          label: "Continue production",
          className: "button-primary",
          id: "confirm-batch-continue",
          disabled: true,
          onClick: async (event) => {
            const continueControl = event?.currentTarget;
            const requestLimit = Number(limit.value);
            if (
              approval.checked !== true
              || limit.value.trim() === ""
              || !Number.isSafeInteger(requestLimit)
              || requestLimit < minimum
              || requestLimit > maximum
            ) {
              showDialogError(
                `Approve the request limit and set a whole number from ${minimum} to ${maximum}.`,
              );
              return;
            }
            if (continueControl) {
              continueControl.disabled = true;
              continueControl.setAttribute("aria-busy", "true");
            }
            batchBusy = true;
            try {
              const job = await api(
                `api/batch-production/jobs/${verification.job_id}/continue`,
                {
                  method: "POST",
                  body: JSON.stringify({
                    verification_token: verification.verification_token,
                    confirm_continue: true,
                    confirm_spend: true,
                    approved_plan_hash: verification.plan_hash,
                    hard_request_limit: requestLimit,
                  }),
                },
              );
              rememberBatchJob(job);
              scheduleBatchProgress();
              dialog.close();
              batchBusy = false;
              renderProduction();
            } catch (error) {
              showDialogError(formatErrorForDisplay(
                error,
                "The verified job could not be continued.",
              ));
              if (continueControl) {
                continueControl.disabled = false;
                continueControl.removeAttribute("aria-busy");
              }
            } finally {
              batchBusy = false;
            }
          },
        },
      ],
    });
    const continueButton = document.getElementById("confirm-batch-continue");
    if (!continueButton) {
      showDialogError("The Continue confirmation control could not be created.");
      return;
    }
    const updateContinueButton = () => {
      const requestLimit = Number(limit.value);
      continueButton.disabled = (
        approval.checked !== true
        || limit.value.trim() === ""
        || !Number.isSafeInteger(requestLimit)
        || requestLimit < minimum
        || requestLimit > maximum
      );
    };
    limit.addEventListener("input", updateContinueButton);
    approval.addEventListener("change", updateContinueButton);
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
    if (
      job.dismissed_by_owner === true
      || !VISIBLE_RECENT_JOB_STATUSES.has(job.status)
    ) {
      batchRecentJobs = batchRecentJobs.filter(
        (saved) => saved.job_id !== job.job_id,
      );
      if (batchJob?.job_id === job.job_id) batchJob = null;
      return;
    }
    invalidateStorageBreakdown();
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
          (job) => job
            && typeof job === "object"
            && typeof job.job_id === "string"
            && job.dismissed_by_owner !== true,
        ).filter((job) => VISIBLE_RECENT_JOB_STATUSES.has(job.status))
        : [];
      const activeStatuses = new Set([
        "queued",
        "running",
        "pause_requested",
        "paused",
        "billing_uncertain",
        "in_progress",
      ]);
      if (
        batchJob
        && (
          batchJob.status === "cancelled"
          || batchJob.dismissed_by_owner === true
          || (
            !activeStatuses.has(batchJob.status)
            && !batchRecentJobs.some((job) => job.job_id === batchJob.job_id)
          )
        )
      ) {
        batchJob = null;
      }
      const latest = response.job;
      if (
        !batchJob
        && latest
        && latest.dismissed_by_owner !== true
        && latest.status !== "cancelled"
        && VISIBLE_RECENT_JOB_STATUSES.has(latest.status)
        && (
          activeStatuses.has(latest.status)
          || batchRecentJobs.some((job) => job.job_id === latest.job_id)
        )
      ) {
        rememberBatchJob(latest);
      }
    } catch (error) {
      batchRestoreError = formatErrorForDisplay(
        error,
        "The latest saved job is unavailable.",
      );
    }
    if (currentPage === "production") renderProduction();
  }

  function scheduleBatchProgress() {
    if (
      !batchJob?.job_id
      || currentPage !== "production"
      || document.hidden
    ) return;
    clearTimeout(batchPollingTimer);
    batchPollingTimer = setTimeout(async () => {
      batchPollingTimer = null;
      const jobId = batchJob?.job_id;
      if (!jobId || currentPage !== "production" || document.hidden) return;
      batchPollingController?.abort();
      const controller = typeof AbortController === "function"
        ? new AbortController()
        : null;
      batchPollingController = controller;
      try {
        const progress = await api(
          `api/batch-production/jobs/${jobId}/progress`,
          controller ? { signal: controller.signal } : {},
        );
        if (batchJob?.job_id !== jobId) return;
        batchError = "";
        rememberBatchJob(progress);
        if (currentPage === "production") renderProduction();
      } catch (error) {
        if (controller?.signal.aborted || error?.name === "AbortError" || document.hidden) return;
        batchError = formatErrorForDisplay(
          error,
          "Batch progress is temporarily unavailable.",
        );
        if (currentPage === "production") renderProduction();
      } finally {
        if (batchPollingController === controller) {
          batchPollingController = null;
        }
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
      invalidateStorageBreakdown();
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

  function updateApplicationState(nextState) {
    state = nextState;
  }

  function renderControlRoom() {
    app.append(sectionHeading("settings", "The Control Room", "Operational status and owner-friendly diagnostics."));
    const readiness = card("System readiness", null);
    readiness.append(
      statusRow("Application version", state.application_version || "Unavailable"),
      statusRow("Prepared adventures ready", String(state.library.ready)),
      statusRow("Unplayed adventures", String(state.library.unplayed)),
      statusRow("Local gameplay", state.system_status || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
      statusRow("Local audio", state.local_playback || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
    );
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
    app.append(readiness);

    const silent = card("Silent Test Mode", null);
    const silentMode = state.silent_test_mode === true;
    if (silentMode) {
      silent.append(
        node("span", "state-pill warning", "SILENT TEST MODE IS ON"),
        statusRow("Test fixture", "Opens directly in The Telephone"),
        statusRow("Prepared audio", "Suppressed while Silent Test Mode is on"),
      );
    } else {
      silent.append(
        statusRow("Silent Test Mode", "Off"),
        node(
          "p",
          "body-copy",
          "Enable this mode before testing. It plays only the deterministic fixture silently in The Telephone.",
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
          "Open Non-Spoiler Test Fixture",
          "button-primary",
          startSilentTestDelivery,
          { disabled: busy },
        ),
      );
    } else if (silentMode) {
      silentActions.append(
        node("p", "availability-note", "Import the deterministic technical fixture to open it directly in The Telephone."),
      );
    }
    silent.append(silentActions);
    if (silentMode) {
      silent.append(
        node(
          "p",
          "muted-copy",
          "The test uses only the verified deterministic fixture revision and never selects another adventure.",
        ),
      );
    }
    app.append(silent);

    const recovery = card("Diagnostics, reports and recovery", null);
    recovery.append(
      node("p", "body-copy", "Export a spoiler-free local support report with actionable recovery context."),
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
    if (currentPage === "production" && target.page !== "production") {
      stopBatchProgressPolling();
    }
    if (target.page === "production" && currentPage !== "production") {
      clearStudioPackCache();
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
    if (currentPage === "production" && target.page !== "production") {
      stopBatchProgressPolling();
    }
    if (target.page === "production" && currentPage !== "production") {
      clearStudioPackCache();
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
      await loadState();
      if (!wasSilentTestMode && state.silent_test_mode) {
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
        )
      ) {
        const scrollY = window.scrollY;
        randomCatalog = null;
        if (isPlayerPage()) {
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

  currentPage = currentPageFromHash().page;
  render();
})();
