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
  const sections = [
    ["dashboard", "Main Dashboard", "⌂"],
    ["telephone", "The Telephone", "☎"],
    ["library", "Adventure Library", "▤"],
    ["sound-archive", "The Sound Archive", "♫"],
    ["production", "The Production Office", "⌁"],
    ["christmas", "Christmas Eve", "✦"],
    ["control-room", "The Control Room", "⚙"],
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
  let selectedAdventure = null;
  let keypadDraft = "";
  let directDialDraft = "";
  let directDialActionId = "";
  let directDialRecoveryRequired = false;
  let selectedPackages = [];
  let importReportAvailable = false;
  let busy = false;
  let currentPage = "dashboard";
  let lastNotificationTimer = null;
  let randomChoices = { theme: "", difficulty: "" };
  let currentAudioUrl = "";
  let libraryRequestId = 0;
  let librarySearchTimer = null;
  let randomCatalog = null;
  let randomCatalogRequestId = 0;
  let playbackMessage = "";
  let playbackErrorMessage = "";

  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };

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

  function iconText(icon, text) {
    const span = node("span");
    const mark = node("span", "button-icon", icon);
    mark.setAttribute("aria-hidden", "true");
    span.append(mark, document.createTextNode(text));
    return span;
  }

  function sectionHeading(icon, title, subtitle) {
    const header = node("header", "page-title-card");
    const mark = node("span", "page-title-icon", icon);
    mark.setAttribute("aria-hidden", "true");
    const copy = node("div", "page-title-copy");
    copy.append(node("h1", "", title), node("p", "", subtitle));
    header.append(mark, copy);
    return header;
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

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.method && options.method !== "GET") {
      headers.set("X-BooMyers-Request", "same-origin");
    }
    const response = await fetch(path, {
      cache: "no-store",
      credentials: "same-origin",
      ...options,
      headers,
    });
    const contentType = response.headers.get("content-type") || "";
    const body = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
    if (!response.ok) {
      const error = new Error(
        body && typeof body === "object" && body.error
          ? body.error
          : `The request failed (${response.status}).`,
      );
      error.code = body && typeof body === "object" ? body.code : "";
      error.nextAction = body && typeof body === "object" ? body.next_action : "";
      error.status = response.status;
      error.details = body && typeof body === "object" ? body.details : null;
      throw error;
    }
    return body;
  }

  function notify(message, type = "info", persistent = false) {
    const currentFailure = !notification.hidden
      && (notification.classList.contains("warning") || notification.classList.contains("error"));
    if (currentFailure && !["warning", "error"].includes(type)) return;
    window.clearTimeout(lastNotificationTimer);
    notification.className = `notification ${type}`;
    notification.querySelector(".notification-icon").textContent = ({
      success: "✓",
      warning: "!",
      error: "×",
      processing: "◌",
      info: "i",
    })[type] || "i";
    notification.querySelector(".notification-text").textContent = message;
    notification.hidden = false;
    notification.querySelector(".notification-dismiss").onclick = () => {
      notification.hidden = true;
    };
    if (!persistent && type === "success") {
      lastNotificationTimer = window.setTimeout(() => {
        notification.hidden = true;
      }, 4500);
    }
  }

  function showErrorPage(message, retry) {
    const section = node("section", "empty-state");
    section.append(
      node("h2", "", "The manor exchange is unavailable"),
      node("p", "", message),
      button("Retry", "button-primary", retry),
    );
    app.replaceChildren(section);
  }

  function setDialog({ icon = "✦", title, content, actions = [], danger = false }) {
    dialogIcon.textContent = icon;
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
    icon = "?", title, message, confirm = "Confirm",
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
              showDialogError(error.message);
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

  function chooseOne(title, choices, selectedValue, onChoose, icon = "⌄") {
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
      if (choice.value === selectedValue) option.append(node("span", "", "✓"));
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
      node("span", "filter-caret", "⌄"),
    );
    wrapper.append(control);
    return wrapper;
  }

  function goto(page, options = {}) {
    if (currentPage === "player" && page !== "player" && page !== "keypad") {
      pauseForNavigation();
    }
    currentPage = page;
    if (page !== "adventure") selectedAdventure = options.adventure || selectedAdventure;
    const hash = page === "adventure" && selectedAdventure
      ? `#adventure:${selectedAdventure.adventure_id}`
      : `#${page}`;
    if (window.location.hash !== hash) window.history.pushState({ page }, "", hash);
    render();
  }

  function currentPageFromHash() {
    const value = window.location.hash.slice(1);
    if (value.startsWith("adventure:")) {
      return { page: "adventure", id: value.slice("adventure:".length) };
    }
    return { page: sections.some(([id]) => id === value) || [
      "archives", "player", "keypad", "dial-keypad",
    ].includes(value) ? value : "dashboard" };
  }

  function openNavigation() {
    const content = node("div", "dialog-options");
    for (const [id, label, icon] of sections) {
      const option = button(
        "",
        "dialog-option",
        () => {
          dialog.close();
          goto(id);
        },
      );
      option.setAttribute("aria-current", String(currentPage === id));
      option.append(node("span", "", `${icon}  ${label}`));
      if (currentPage === id) option.append(node("span", "", "Current"));
      content.append(option);
    }
    setDialog({
      icon: "☷",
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

  function setAudioSource(url) {
    if (!url) {
      if (audio.src) audio.removeAttribute("src");
      currentAudioUrl = "";
      audio.load();
      return;
    }
    if (url !== currentAudioUrl) {
      currentAudioUrl = url;
      playbackMessage = "";
      playbackErrorMessage = "";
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
      await api("api/boomyers/playback-event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, event: eventName }),
      });
    } catch {
      // Transport lifecycle reporting is best-effort; gameplay state is independent.
    }
  }

  audio.addEventListener("play", () => {
    playbackMessage = "Playing";
    playbackErrorMessage = "";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = "Playing";
    const control = document.getElementById("playback-toggle");
    if (control) {
      control.textContent = "Ⅱ";
      control.setAttribute("aria-label", "Pause local recording");
    }
    recordPlaybackEvent("started");
  });
  audio.addEventListener("pause", () => {
    const control = document.getElementById("playback-toggle");
    if (control && !audio.ended) {
      control.textContent = "▶";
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
    playbackMessage = "Recording complete";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = "Recording complete";
    const control = document.getElementById("playback-toggle");
    if (control) {
      control.textContent = "▶";
      control.setAttribute("aria-label", "Play local recording");
    }
    recordPlaybackEvent("completed");
  });
  audio.addEventListener("error", () => {
    playbackMessage = "Playback unavailable";
    playbackErrorMessage = "The local recording could not be played. Your adventure is safe; use Replay Scene or export a support report.";
    const status = document.getElementById("transmission-status");
    if (status) status.textContent = "Playback unavailable";
    const message = document.getElementById("playback-error");
    if (message) message.textContent = "The local recording could not be played. Your adventure is safe; use Replay Scene or export a support report.";
    recordPlaybackEvent("failed");
  });
  audio.addEventListener("timeupdate", updatePlaybackPosition);
  audio.addEventListener("loadedmetadata", updatePlaybackPosition);

  document.addEventListener("visibilitychange", () => {
    if (document.hidden && !audio.paused && !audio.ended) {
      audio.dataset.interrupted = "true";
    }
  });

  function updatePlaybackPosition() {
    const slider = document.getElementById("playback-position");
    const elapsed = document.getElementById("playback-elapsed");
    const total = document.getElementById("playback-total");
    if (!slider || !Number.isFinite(audio.duration) || audio.duration <= 0) return;
    slider.value = String(Math.round((audio.currentTime / audio.duration) * 1000));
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
      telephone: renderTelephone,
      "dial-keypad": renderDirectDialKeypad,
      library: renderLibrary,
      "sound-archive": renderSoundArchive,
      production: renderProduction,
      christmas: renderChristmas,
      "control-room": renderControlRoom,
      archives: renderArchives,
      player: renderPlayer,
      keypad: renderAnswerKeypad,
    };
    (renderers[currentPage] || renderDashboard)();
  }

  function renderDashboard() {
    const hero = node("header", "dashboard-hero");
    const heroIcon = node("span", "hero-icon", "☎");
    heroIcon.setAttribute("aria-hidden", "true");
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
        icon: "▤",
        status: `${state.library.unplayed} unplayed · ${state.library.ready} ready`,
      },
      {
        page: "telephone",
        title: "The Telephone",
        subtitle: "Continue your game.",
        icon: "☎",
        status: active?.adventure_id ? `${active.title} · ${active.status}` : "No active adventure",
      },
      {
        page: "random",
        title: "Random Surprise",
        subtitle: "Choose an unplayed mystery.",
        icon: "✦",
        status: state.library.unplayed ? `${state.library.unplayed} eligible` : "No eligible adventures",
        disabled: state.library.unplayed === 0,
      },
      {
        page: "resume",
        title: "Resume Adventure",
        subtitle: active?.can_resume ? active.title : "Return to a paused game.",
        icon: "▶",
        status: active?.can_resume ? "Paused and ready" : "No paused adventure",
        disabled: !active?.can_resume,
      },
      {
        page: "christmas",
        title: "Christmas Eve",
        subtitle: "Protected event status.",
        icon: "✧",
        status: "Not available for play",
      },
      {
        page: "archives",
        title: "The Archives",
        subtitle: "Sound archive and tools.",
        icon: "▣",
        status: "Management",
      },
    ];
    for (const tile of tiles) {
      const item = button("", "navigation-tile", () => {
        if (tile.disabled) return;
        if (tile.page === "random") {
          openRandomDialog();
        } else if (tile.page === "resume") {
          void performAction("resume");
        } else {
          goto(tile.page);
        }
      }, { disabled: tile.disabled });
      item.append(
        node("span", "tile-icon", tile.icon),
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

  function renderLibrary() {
    const requestId = ++libraryRequestId;
    app.replaceChildren(sectionHeading("▤", "Adventure Library", "Browse ready local adventures and choose a named story."));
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
        node("p", "", `${error.message} Adventure data was not changed.`),
        button("Retry", "button-secondary", () => renderLibrary()),
      );
      app.replaceChildren(sectionHeading("▤", "Adventure Library", "Browse ready local adventures and choose a named story."), errorCard);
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
        renderLibrary();
      });
      option.setAttribute("aria-pressed", String(filters.status === value));
      segmented.append(option);
    }
    fragment.append(segmented);

    const themesSection = card("Browse by theme", null);
    const themeGrid = node("div", "theme-grid");
    for (const theme of data.themes) {
      const tile = button("", "theme-tile", () => {
        filters.theme = filters.theme === theme.id ? "" : theme.id;
        renderLibrary();
      });
      tile.setAttribute("aria-pressed", String(filters.theme === theme.id));
      tile.append(
        node("span", "theme-mark", "✧"),
        node("span", "theme-name", theme.name),
        node("span", "theme-count", `${theme.ready_count} ready · ${theme.unplayed_count} unplayed`),
      );
      themeGrid.append(tile);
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
        (value) => { filters.theme = value; renderLibrary(); },
        "✧",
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
        (value) => { filters.difficulty = value; renderLibrary(); },
        "⚑",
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
        (value) => { filters.length = value; renderLibrary(); },
        "◷",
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
          renderLibrary();
        }));
      }
      actions.append(button("Import Adventures", "button-primary", () => goto("production")));
      empty.append(actions);
      fragment.append(empty);
    } else {
      const results = node("div", "adventure-list");
      for (const adventure of data.adventures) {
        results.append(adventureCard(adventure));
      }
      fragment.append(results);
    }
    app.replaceChildren(sectionHeading("▤", "Adventure Library", "Browse ready local adventures and choose a named story."), fragment);
    if (searchFocus) {
      const restored = app.querySelector(".title-search input");
      restored?.focus();
      restored?.setSelectionRange(searchFocus.start, searchFocus.end);
    }
  }

  function adventureCard(adventure) {
    const item = button("", "adventure-card", async () => {
      selectedAdventure = adventure;
      goto("adventure", { adventure });
    });
    item.setAttribute("aria-label", `${adventure.title}, ${adventure.theme_name}, difficulty ${adventure.difficulty}, ${adventure.estimated_duration_minutes} minutes, ${adventure.played ? "played" : "unplayed"}`);
    const cover = node("span", "cover-fallback", "✧");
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
    item.append(cover, copy, node("span", "adventure-arrow", "›"));
    return item;
  }

  async function renderAdventureDetail(adventureId) {
    app.append(sectionHeading("▤", "Adventure Library", "A spoiler-free adventure card from the prepared library."));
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
        node("p", "", `${error.message} Unpublished and protected adventures are not shown here.`),
        button("Back to Adventure Library", "button-secondary", () => goto("library")),
      );
      app.replaceChildren(sectionHeading("▤", "Adventure Library", "A spoiler-free adventure card from the prepared library."), missing);
    }
  }

  function drawAdventureDetail(adventure) {
    const detail = node("section", "surface-card adventure-detail");
    const back = node("a", "back-link", "‹  Back to Adventure Library");
    back.href = "#library";
    back.addEventListener("click", (event) => {
      event.preventDefault();
      goto("library");
    });
    const cover = node("div", "adventure-cover");
    if (adventure.cover_available) {
      const image = node("img");
      image.alt = `Cover artwork for ${adventure.title}`;
      image.src = `api/boomyers/adventures/${encodeURIComponent(adventure.adventure_id)}/cover?revision=${adventure.revision}`;
      image.onerror = () => {
        cover.replaceChildren(node("span", "", "✧"));
      };
      cover.append(image);
    } else {
      cover.append(node("span", "", "✧"));
    }
    const metadata = node("div", "detail-meta");
    metadata.append(
      node("span", "state-pill", `Difficulty ${adventure.difficulty}`),
      node("span", "state-pill", `${adventure.estimated_duration_minutes} min`),
      node("span", `state-pill ${adventure.played ? "" : "positive"}`, adventure.played ? "Played" : "Unplayed"),
    );
    const description = node("p", "detail-description", adventure.description);
    const playButton = button(
      adventure.played ? "Play Again on Mobile" : "Play on Mobile",
      "button-primary button-wide",
      () => beginAdventure(adventure),
    );
    playButton.prepend(node("span", "button-icon", "▶"));
    const telephone = button(
      "Ring the Physical Telephone",
      "button-secondary button-wide",
      () => explainTelephoneUnavailable(),
    );
    telephone.prepend(node("span", "button-icon", "☎"));
    const availability = node(
      "p",
      "unavailable-explanation",
      "Unavailable from this mobile browser: a validated physical call requires an originating Asterisk channel and correlation context.",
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
    const actions = detail.querySelector(".detail-actions");
    actions.append(playButton, telephone);
    detail.append(availability, node("hr"), statusButton);
    app.replaceChildren(sectionHeading("▤", "Adventure Information", "Prepared, local and spoiler-free."), detail);
  }

  function explainTelephoneUnavailable() {
    const content = node("p", "body-copy", "A browser session does not provide the originating Asterisk channel required by the existing delivery claim and callback safeguards. No call was placed. Continue on mobile or start a physical session from the configured telephone route.");
    setDialog({
      icon: "☎",
      title: "Physical telephone unavailable",
      content,
      actions: [{ label: "Close", className: "button-primary", onClick: () => dialog.close() }],
    });
  }

  function confirmPlayedOverride(adventure) {
    const willPlay = !adventure.played;
    confirmAction({
      icon: "◷",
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
        notify(
          result.status === "unchanged"
            ? "Played status was already current."
            : "Played status updated.",
          "success",
        );
        goto("library");
      },
    });
  }

  function beginAdventure(adventure, allowReplay = false) {
    if (adventure.played && !allowReplay) {
      confirmAction({
        icon: "↻",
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
        icon: "✦",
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
        const content = node("p", "body-copy", `${error.message} No adventure was started.`);
        setDialog({
          icon: "!",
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
      icon: "✦",
      title: "Random Surprise",
      content,
      actions: [
        { label: "Cancel", className: "button-quiet", onClick: () => dialog.close() },
        {
          label: "Play on Mobile",
          className: "button-primary",
          disabled: !randomCatalog?.adventures?.length,
          id: "random-play-button",
          onClick: async () => {
            try {
              await performAction("random", {
                theme_id: randomChoices.theme || null,
                difficulty: randomChoices.difficulty ? Number(randomChoices.difficulty) : null,
              }, { closeDialog: true, throwOnError: true });
            } catch (error) {
              showDialogError(error.message);
            }
          },
        },
      ],
    });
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
      state = result.state;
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
      notify(result.message || "The local action completed.", "success");
      if (action === "start" || action === "random") {
        selectedAdventure = state.active_adventure;
        keypadDraft = "";
        currentPage = "player";
        window.history.pushState({ page: "player" }, "", "#player");
      } else if (action === "answer" || action === "hint" || action === "replay" ||
          action === "recap" || action === "pause" || action === "resume" || action === "end") {
        if (action === "answer") keypadDraft = "";
        currentPage = "player";
        window.history.replaceState({ page: "player" }, "", "#player");
      }
      render();
      return result;
    } catch (error) {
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
      const reason = error.nextAction ? `${error.message} ${error.nextAction}` : error.message;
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
      icon: "☎",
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
      icon: "!",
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

  function renderPlayer() {
    const adventure = state?.active_adventure;
    if (!adventure || !["active", "paused", "completed", "failed", "abandoned"].includes(adventure.status)) {
      const empty = node("section", "empty-state");
      empty.append(
        node("h2", "", "No adventure is open"),
        node("p", "", "Choose a ready prepared adventure from the library to begin."),
        button("Open Adventure Library", "button-primary", () => goto("library")),
      );
      app.append(sectionHeading("☎", "The Telephone", "The dedicated mobile adventure player."), empty);
      return;
    }
    app.append(sectionHeading("☎", "BooMyers Mystery Phone", "Local adventure player and transmission console."));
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
    const max = Number.isInteger(adventure.maximum_lives) ? adventure.maximum_lives : 5;
    const remaining = Number.isInteger(adventure.lives_left) ? adventure.lives_left : 0;
    for (let index = 0; index < max; index += 1) {
      const heart = node("span", index < remaining ? "" : "life-lost", index < remaining ? "♥" : "♡");
      heart.setAttribute("aria-hidden", "true");
      hearts.append(heart);
    }
    lives.append(hearts, node("span", "life-count", `Lives: ${remaining} of ${max}`));
    player.append(lives);

    const audioPanel = node("section", "surface-card audio-panel");
    const audioStatus = node("p", "transmission-status", playbackMessage || state.current_audio_status || "Recording ready");
    audioStatus.id = "transmission-status";
    const playButton = node("button", "playback-button");
    playButton.type = "button";
    playButton.id = "playback-toggle";
    playButton.textContent = audio.paused ? "▶" : "Ⅱ";
    playButton.setAttribute("aria-label", audio.paused ? "Play local recording" : "Pause local recording");
    playButton.disabled = playerLocked || (!state.current_audio_url && !currentAudioUrl);
    playButton.addEventListener("click", async () => {
      if (audio.paused) {
        try {
          if (audio.ended) audio.currentTime = 0;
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
    position.append(node("span", "", "0:00"));
    position.lastChild.id = "playback-elapsed";
    const slider = node("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = "1000";
    slider.value = "0";
    slider.id = "playback-position";
    slider.setAttribute("aria-label", "Current recording position");
    slider.addEventListener("input", () => {
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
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
    audioPanel.append(audioStatus, playButton, position, playbackError);
    player.append(audioPanel);

    const answer = button(
      "ENTER ANSWER",
      "button-primary button-wide answer-entry",
      () => goto("keypad"),
      { disabled: adventure.status !== "active" || playerLocked },
    );
    answer.prepend(node("span", "button-icon", "⌨"));
    answer.dataset.gameAction = "answer";
    player.append(answer);

    const actions = node("div", "game-action-grid");
    const hint = button("Request Hint", "button-secondary", () => performAction("hint"), {
      disabled: adventure.status !== "active" || playerLocked,
    });
    hint.prepend(node("span", "button-icon", "✧"));
    hint.dataset.gameAction = "hint";
    const replay = button("Replay Scene", "button-secondary", () => performAction("replay"), {
      disabled: adventure.status !== "active" || playerLocked,
    });
    replay.prepend(node("span", "button-icon", "↻"));
    replay.dataset.gameAction = "replay";
    const pauseResume = adventure.status === "paused"
      ? button("Resume Adventure", "button-positive", () => performAction("resume"), {
        disabled: playerLocked,
      })
      : button("Pause Adventure", "button-secondary", () => performAction("pause"), {
        disabled: adventure.status !== "active" || playerLocked,
      });
    pauseResume.prepend(node("span", "button-icon", adventure.status === "paused" ? "▶" : "Ⅱ"));
    pauseResume.dataset.gameAction = adventure.status === "paused" ? "resume" : "pause";
    const end = button("End Adventure", "button-danger", () => confirmEndAdventure(() => performAction("end", {}, { throwOnError: true })), {
      disabled: !adventure.can_end || playerLocked,
    });
    end.prepend(node("span", "button-icon", "×"));
    end.dataset.gameAction = "end";
    actions.append(hint, replay, pauseResume, end);
    player.append(actions);

    if (state.transport_message) {
      const transportNote = node("section", "surface-card");
      transportNote.append(node("p", "body-copy", state.transport_message));
      player.append(transportNote);
    }
    app.append(player);
    setAudioSource(state.current_audio_url);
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
      app.append(sectionHeading("⌨", "Enter Answer", "Four digits are evaluated only after Submit."), info);
      return;
    }
    const submissionLocked = Boolean(
      adventure.pending_action || state.transport === "physical_in_flight",
    );
    app.append(sectionHeading("⌨", "Enter Answer", "Use the telephone-style keypad. Nothing is evaluated until you submit."));
    const panel = node("section", "surface-card keypad-shell");
    panel.append(node("p", "eyebrow", "Current adventure"));
    panel.append(node("p", "body-copy", adventure.title));
    panel.append(button("‹  Back to Adventure", "button-quiet button-wide", () => goto("player")));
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
      control.setAttribute("aria-label", supported ? `Enter ${key}` : `${key === "*" ? "Star" : "Hash"} not used for puzzle answers`);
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
    panel.append(edit);
    const submit = button("Submit Answer", "button-primary keypad-submit", () => {
      if (!/^\d{4}$/.test(keypadDraft) || busy) return;
      const answerValue = keypadDraft;
      performAction("answer", { answer: answerValue }).catch(() => {
        if (currentPage === "player") keypadDraft = answerValue;
      });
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
      state = result.state;
      setAudioSource(result.audio_url || state.current_audio_url);
      directDialDraft = "";
      directDialActionId = "";
      directDialRecoveryRequired = false;
      selectedAdventure = state.active_adventure || null;
      currentPage = state.active_adventure ? "player" : "telephone";
      window.history.pushState({ page: currentPage }, "", `#${currentPage}`);
      notify(result.message || "The local test code completed.", "success");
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
      const reason = error.nextAction
        ? `${error.message} ${error.nextAction}`
        : error.message;
      notify(reason, "error", true);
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
      "☎",
      "Direct Dial Code",
      "Enter a safe local theme and difficulty code. No telephone call is placed.",
    ));
    const active = state?.active_adventure;
    const unavailable = state?.transport === "physical_in_flight"
      || (active && ["active", "paused"].includes(active.status));
    if (unavailable) {
      const message = node("section", "empty-state");
      message.append(
        node("h2", "", "Direct test dialling is unavailable"),
        node("p", "", "An adventure or physical transport is already in progress. Return to the current player without changing its state."),
        button(
          "Return to Current Adventure",
          "button-primary",
          () => goto("player"),
        ),
      );
      app.append(message);
      return;
    }

    const panel = node("section", "surface-card telephone-keypad");
    panel.append(
      node("p", "eyebrow", "Local test keypad"),
      button("‹  Back to Telephone", "button-quiet button-wide", () => goto("telephone")),
    );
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
      control.setAttribute(
        "aria-label",
        supported ? `Enter ${key}` : `${key === "*" ? "Star" : "Hash"} not used for test codes`,
      );
      grid.append(control);
    }
    panel.append(grid);

    const edit = node("div", "keypad-edit-actions");
    edit.append(
      button("Delete", "button-secondary", () => {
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
    panel.append(edit);
    panel.append(button(
      directDialRecoveryRequired ? "Retry Same Code" : "Dial Code Locally",
      "button-primary keypad-submit",
      submitDirectDialCode,
      {
        id: "direct-dial-submit",
        disabled: !/^\d{4}$/.test(directDialDraft) || busy,
      },
    ));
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
    app.append(sectionHeading("☎", "The Telephone", "Your saved mobile adventure and physical telephone availability."));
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
      if (
        !["active", "paused"].includes(active.status)
        && state.transport !== "physical_in_flight"
      ) {
        panel.append(button(
          "Open Direct Dial Keypad",
          "button-secondary button-wide",
          () => goto("dial-keypad"),
        ));
      }
    } else {
      panel.append(
        node("p", "body-copy", "Choose a prepared adventure to begin on this mobile device. Your game uses the same pinned revision and transactional rules as the physical telephone."),
        button("Browse Adventure Library", "button-primary button-wide", () => goto("library")),
        button("Open Direct Dial Keypad", "button-secondary button-wide", () => goto("dial-keypad")),
      );
    }
    app.append(panel);
    const physical = card("Physical telephone", null);
    physical.append(
      node("p", "body-copy", "Calling the physical telephone from this browser is unavailable. The existing authenticated, Asterisk-correlated telephone route remains unchanged."),
      statusRow("Availability", "Not available from browser", "state-warning"),
      node("p", "muted-copy", "No call or notification was placed from this page."),
    );
    app.append(physical);
  }

  function renderSoundArchive() {
    app.append(sectionHeading("♫", "The Sound Archive", "Manage the existing local audio catalogue."));
    const intro = card("Existing sound management", null);
    intro.append(node("p", "body-copy", "The existing authenticated archive manages local recordings, audition previews, metadata, revisions and validated library bundles. Its available functions are preserved; this area does not start paid preparation."));
    const open = node("a", "button button-primary button-wide", "Open Audio Management");
    open.href = "sound-archive/";
    open.append(node("span", "button-icon", "♫"));
    intro.append(open);
    app.append(intro);
    const categories = node("div", "archive-category-grid");
    const rows = [
      ["Character Voices", "Voice profiles and auditions are not implemented.", "Not implemented"],
      ["The Operator", "A dedicated Operator collection is not implemented.", "Not implemented"],
      ["Music Collection", "Category shortcuts are not implemented; use Audio Management.", "Not implemented"],
      ["Sound Effects", "Category shortcuts are not implemented; use Audio Management.", "Not implemented"],
      ["Atmospheres", "Category shortcuts are not implemented; use Audio Management.", "Not implemented"],
      ["Audio Management", "Browse, audition and validate local recordings.", "Open Audio Management"],
    ];
    for (const [title, subtitle, status] of rows) {
      const item = title === "Audio Management"
        ? node("a", "navigation-tile")
        : node("section", "navigation-tile tile-disabled");
      if (title === "Audio Management") item.href = "sound-archive/";
      item.append(
        node("span", "tile-icon", title === "The Operator" ? "☎" : "♫"),
        node("span", "tile-title", title),
        node("span", "tile-subtitle", subtitle),
        node("span", `tile-status ${title === "Audio Management" ? "state-positive" : "state-warning"}`, status),
      );
      categories.append(item);
    }
    app.append(categories);
    app.append(node("p", "muted-copy", "Adventure-specific authored audio editing is deferred to Assignment 26."));
  }

  function renderArchives() {
    app.append(sectionHeading("▣", "The Archives", "Management tools, kept separate from everyday play."));
    const grid = node("div", "management-grid");
    const items = [
      ["sound-archive", "The Sound Archive", "Browse local recordings.", "♫"],
      ["production", "The Production Office", "Import prepared adventures and review reports.", "⌁"],
      ["control-room", "The Control Room", "System status and support diagnostics.", "⚙"],
    ];
    for (const [page, title, subtitle, icon] of items) {
      const tile = button("", "navigation-tile", () => goto(page));
      tile.append(node("span", "tile-icon", icon), node("span", "tile-title", title), node("span", "tile-subtitle", subtitle));
      grid.append(tile);
    }
    app.append(grid);
  }

  function renderProduction() {
    app.replaceChildren();
    app.append(sectionHeading("⌁", "The Production Office", "Import complete, validated prepared adventures."));
    const registry = card("Prepared library", null);
    registry.append(
      statusRow("Ready adventures", String(state.library.ready)),
      statusRow("Unplayed adventures", String(state.library.unplayed)),
      statusRow("Import validation", "Assignment 24 package validator"),
      node("p", "muted-copy", "Ordinary valid packages publish automatically. Special-event packages remain unavailable and inactive."),
    );
    app.append(registry);

    const importCard = card("Import Prepared Adventures", null);
    const copy = node("p", "body-copy", "Select one or more complete prepared ZIP packages. Each package receives an independent import result. Uploads are limited to eight files and 64 MiB total.");
    const download = button("Download Deterministic Test Fixture", "button-secondary button-wide", () => {
      downloadFile("api/boomyers/fixture.zip", "BooMyers-Prepared-Test-Fixture.zip");
    });
    download.prepend(node("span", "button-icon", "↓"));
    const pickerLabel = node("label", "file-picker");
    pickerLabel.append(
      node("span", "", "Choose prepared adventure ZIP packages"),
      node("span", "muted-copy", "The operating-system file picker is used only to select files."),
    );
    const picker = node("input");
    picker.type = "file";
    picker.multiple = true;
    picker.accept = ".zip,application/zip,application/x-zip-compressed";
    picker.disabled = busy;
    picker.setAttribute("aria-label", "Choose prepared adventure ZIP packages");
    picker.addEventListener("change", () => {
      selectedPackages = Array.from(picker.files || []).map((file) => ({ file, key: createActionId() }));
      renderProduction();
    });
    pickerLabel.append(picker);
    importCard.append(copy, download, pickerLabel);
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
      busy ? "Importing packages…" : "Import Prepared Adventures",
      "button-primary button-wide",
      importSelectedPackages,
      { disabled: busy || selectedPackages.length === 0 },
    );
    importButton.prepend(node("span", "button-icon", "⇧"));
    importCard.append(importButton);
    const results = node("div", "import-results");
    results.id = "import-results";
    importCard.append(results);
    if (importReportAvailable) {
      const reportButton = button("Download Import Report", "button-secondary button-wide", () => {
        downloadFile("api/boomyers/import/report", "prepared-adventure-support-report.txt");
      });
      reportButton.prepend(node("span", "button-icon", "↓"));
      importCard.append(reportButton);
    }
    app.append(importCard);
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
            ? "Import finished with rejected or incomplete packages. Review each result and the report."
            : "Package checks completed. Review each package result.",
          hasPackageIssues ? "warning" : "success",
          true,
        );
      }
    } catch (error) {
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
        notify(error.nextAction ? `${error.message} ${error.nextAction}` : error.message, "error", true);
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
      if (item.failed_condition) {
        outcome.append(
          node("p", "", `Failed condition: ${item.failed_condition.code} · ${item.failed_condition.field}`),
          node("p", "", `Expected: ${item.failed_condition.expected} · Actual: ${item.failed_condition.actual}`),
        );
      }
      outcome.append(node("p", "", `Next action: ${item.next_action}`));
      content.append(outcome);
    }
    setDialog({
      icon: summary.rejected || summary.incomplete ? "!" : "✓",
      title: "Prepared package import results",
      content,
      actions: [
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

  function renderChristmas() {
    app.append(sectionHeading("✦", "Christmas Eve", "Protected special-event area."));
    const readiness = card("Special-event readiness", null);
    readiness.append(
      node("span", "state-pill warning", "Not available for play"),
      node("p", "body-copy", "The new prepared-architecture Christmas Eve adventure has not been produced or validated."),
      node("p", "body-copy", "Special-event content is excluded from ordinary library selection. No start, schedule, rehearsal, or delivery action is enabled here."),
      statusRow("Christmas delivery", "Inactive"),
      statusRow("Activation blocker", "Fail-closed status-file recovery and separate readiness acceptance remain outstanding.", "state-warning"),
      node("p", "muted-copy", "No Christmas story material is included in this interface or its support reports."),
    );
    app.append(readiness);
  }

  function renderControlRoom() {
    app.append(sectionHeading("⚙", "The Control Room", "Operational status and owner-friendly diagnostics."));
    const status = card("System status", null);
    status.append(
      statusRow("Application version", state.application_version || "Unavailable"),
      statusRow("Prepared adventures ready", String(state.library.ready)),
      statusRow("Unplayed adventures", String(state.library.unplayed)),
      statusRow("Local gameplay", state.system_status || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
      statusRow("Local audio", state.local_playback || "Unavailable", state.library.ready ? "state-positive" : "state-warning"),
      statusRow("Physical telephone from browser", "Unavailable — no originating Asterisk channel"),
    );
    const active = state.active_adventure;
    if (active?.adventure_id) {
      status.append(
        statusRow("Current adventure", active.title),
        statusRow("Pinned revision", `${active.adventure_id}@${active.revision}`),
        statusRow("Gameplay state", active.status),
        statusRow("Remaining lives", `${active.lives_left} of ${active.maximum_lives}`),
      );
    } else {
      status.append(statusRow("Current adventure", "None"));
    }
    app.append(status);

    const grid = node("div", "management-grid");
    const categories = [
      ["Telephone", state.physical_telephone?.reason || "Unavailable from this browser session.", "☎", true],
      ["Preferences", "Not implemented in this assignment.", "⚙", false],
      ["AI Services", "No provider is used during ordinary prepared play.", "✧", false],
      ["Notifications", "Advanced settings are not implemented.", "♧", false],
      ["Storage", "Capacity management is not implemented.", "▤", false],
      ["Backup and Restore", "Backup controls are not implemented.", "⇅", false],
      ["Diagnostics", "Export a spoiler-safe owner support report.", "⇩", true],
      ["System Information", `BooMyers version ${state.application_version || "unavailable"}; hardware discovery is not implemented.`, "ⓘ", false],
    ];
    for (const [title, subtitle, icon, enabled] of categories) {
      if (title === "Diagnostics") {
        const diagnostics = button("", "navigation-tile", exportSupportReport);
        diagnostics.append(node("span", "tile-icon", icon), node("span", "tile-title", title), node("span", "tile-subtitle", subtitle), node("span", "tile-status state-positive", "Available"));
        grid.append(diagnostics);
        continue;
      }
      const item = node("section", `navigation-tile ${enabled ? "" : "tile-disabled"}`);
      item.append(
        node("span", "tile-icon", icon),
        node("span", "tile-title", title),
        node("span", "tile-subtitle", subtitle),
        node("span", `tile-status ${enabled ? "state-positive" : "state-warning"}`, enabled ? "Status only" : "Not implemented"),
      );
      grid.append(item);
    }
    app.append(grid);
    const exportButton = button("EXPORT SUPPORT REPORT", "button-primary button-wide", exportSupportReport);
    exportButton.prepend(node("span", "button-icon", "⇩"));
    exportButton.style.marginTop = "14px";
    app.append(exportButton);
  }

  async function exportSupportReport() {
    await downloadFile("api/boomyers/support-report", "boomyers-support-report.txt");
  }

  async function downloadFile(path, filename) {
    try {
      notify("Preparing the requested local download…", "processing", true);
      const response = await fetch(path, {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!response.ok) {
        let message = `The download failed (${response.status}).`;
        if ((response.headers.get("content-type") || "").includes("application/json")) {
          const error = await response.json();
          if (error.error) message = error.error;
          if (error.next_action) message += ` ${error.next_action}`;
        }
        throw new Error(message);
      }
      const blob = await response.blob();
      const link = document.createElement("a");
      const objectUrl = URL.createObjectURL(blob);
      link.href = objectUrl;
      link.download = filename;
      link.hidden = true;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
      notify("The requested file is ready in the browser download list.", "success");
    } catch (error) {
      notify(error.message, "error", true);
    }
  }

  document.querySelector(".notification-dismiss").addEventListener("click", () => {
    notification.hidden = true;
  });

  window.addEventListener("popstate", () => {
    const target = currentPageFromHash();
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
    currentPage = target.page;
    render();
  });

  window.addEventListener("focus", async () => {
    if (busy) return;
    try {
      const oldVersion = state?.state_version;
      await loadState();
      if (oldVersion && state.state_version !== oldVersion && currentPage === "player") {
        notify("The adventure changed on another transport. The server state is current.", "warning", true);
        render();
      }
    } catch {
      if (currentPage === "player") {
        notify("Connection interrupted. Your saved adventure remains on the server; refresh when connected.", "error", true);
      }
    }
  });

  currentPage = currentPageFromHash().page;
  if (currentPage === "adventure") {
    render();
  } else {
    render();
  }
})();
