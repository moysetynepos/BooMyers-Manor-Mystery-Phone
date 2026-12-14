(() => {
  "use strict";

  const crest = document.querySelector(".crest");
  const title = document.querySelector("#call-title");
  const status = document.querySelector("#call-status");
  const nextStep = document.querySelector("#call-next-step");
  const waitingView = document.querySelector("#waiting-view");
  const incomingView = document.querySelector("#incoming-view");
  const activeView = document.querySelector("#active-view");
  const completionView = document.querySelector("#completion-view");
  const completionMessage = document.querySelector("#completion-message");
  const progress = document.querySelector("#call-progress");
  const keypadEntry = document.querySelector("#answer-code");
  const keypad = document.querySelector("#telephone-keypad");
  const audioPanel = document.querySelector("#audio-panel");
  const audio = document.querySelector("#call-audio");
  const callNotice = document.querySelector("#call-notice");
  const ringtone = document.querySelector("#ringtone");
  const dialog = document.querySelector("#owner-dialog");
  const form = document.querySelector("#owner-form");
  const pin = document.querySelector("#owner-pin");
  const message = document.querySelector("#owner-message");
  const previewEnd = document.querySelector("#preview-end");
  let taps = 0;
  let lastTap = 0;
  let call = { status: "waiting" };
  let audioSource = "";
  let busy = false;
  let ringSource = "";
  let ringRestartTimer = null;
  let ringStartPending = false;
  let noticeTimer = null;
  let playbackCompletionPending = false;
  let chainedHandoffPending = false;
  let completionAudioComplete = false;
  let reloadAfterAudio = false;
  const completedPlaybackTokens = new Set();

  const digits = [
    ["1", ""], ["2", "ABC"], ["3", "DEF"],
    ["4", "GHI"], ["5", "JKL"], ["6", "MNO"],
    ["7", "PQRS"], ["8", "TUV"], ["9", "WXYZ"],
    ["*", ""], ["0", "+"], ["#", ""],
  ];

  function actionId() {
    if (window.crypto?.randomUUID) {
      return window.crypto.randomUUID().replaceAll("-", "");
    }
    const bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  function show(view) {
    waitingView.hidden = view !== "waiting";
    incomingView.hidden = view !== "incoming";
    activeView.hidden = view !== "active";
    completionView.hidden = view !== "completion";
  }

  function stopRingtone() {
    if (ringRestartTimer !== null) {
      window.clearTimeout(ringRestartTimer);
      ringRestartTimer = null;
    }
    ringStartPending = false;
    ringtone.pause();
    ringtone.currentTime = 0;
  }

  function showNotice(text, persist = false) {
    callNotice.textContent = text;
    callNotice.hidden = false;
    if (noticeTimer !== null) window.clearTimeout(noticeTimer);
    noticeTimer = null;
    if (persist) return;
    noticeTimer = window.setTimeout(() => {
      callNotice.hidden = true;
      noticeTimer = null;
    }, 6000);
  }

  function clearNotice() {
    callNotice.hidden = true;
    if (noticeTimer !== null) window.clearTimeout(noticeTimer);
    noticeTimer = null;
  }

  function startRingtone() {
    if (
      ringRestartTimer !== null
      || ringStartPending
      || (!ringtone.paused && !ringtone.ended)
    ) return;
    const source = "api/boomyers/ringtone.wav";
    if (ringSource !== source) {
      ringSource = source;
      ringtone.src = source;
      ringtone.load();
    }
    ringtone.currentTime = 0;
    ringStartPending = true;
    const playback = ringtone.play();
    if (playback && typeof playback.catch === "function") {
      playback.catch(() => {
        ringStartPending = false;
        showNotice("A call is waiting. What to do next: Tap Answer; your phone may block sound until then.");
      });
      playback.then(() => {
        ringStartPending = false;
      }, () => {});
    } else {
      ringStartPending = false;
    }
  }

  function setCallAudio(source, play = false) {
    if (!source || typeof source !== "string") return;
    audioPanel.hidden = false;
    if (source !== audioSource) {
      audioSource = source;
      completionAudioComplete = false;
      audio.src = source;
      audio.load();
    } else if (play) {
      audio.currentTime = 0;
      completionAudioComplete = false;
    }
    if (play) {
      const playback = audio.play();
      if (playback && typeof playback.catch === "function") {
        playback.catch(() => {
          showNotice(
            "The call is ready. What to do next: Tap Play above to listen.",
            true,
          );
        });
      }
    }
  }

  function setPuzzleControlsEnabled(enabled) {
    for (const selector of [
      "#clear-answer",
      "#submit-answer",
      "#replay-call",
      "#hint-call",
      "#recap-call",
    ]) {
      document.querySelector(selector).disabled = !enabled || busy;
    }
    keypad.querySelectorAll("button").forEach((button) => {
      button.disabled = !enabled || busy;
    });
  }

  function render(value) {
    call = value;
    title.textContent = value.title || "A special call";
    previewEnd.hidden = !value.preview;
    const audioPlaying = !audio.paused && !audio.ended;
    if (!audioPlaying && value.call?.audio_url) {
      setCallAudio(value.call.audio_url);
    }
    audioPanel.hidden = !audioSource
      || !["active", "paused", "completion"].includes(value.status);
    if (value.status === "incoming") {
      show("incoming");
      status.textContent = "An incoming call is waiting.";
      nextStep.textContent = "What to do next: Tap Answer to begin.";
      startRingtone();
      return;
    }
    stopRingtone();
    if (value.status === "active" || value.status === "paused") {
      show("active");
      const stage = Number.isInteger(value.call?.stage_number)
        ? `Stage ${value.call.stage_number}${Number.isInteger(value.call.stage_count) ? ` of ${value.call.stage_count}` : ""}`
        : "Private call";
      const lives = Number.isInteger(value.call?.lives_left)
        ? ` · ${value.call.lives_left} lives remaining`
        : "";
      progress.textContent = `${stage}${lives}`;
      status.textContent = value.status === "paused"
        ? "The call is paused."
        : "The private call is connected.";
      nextStep.textContent = value.status === "paused"
        ? "What to do next: Tap Resume when you are ready."
        : "What to do next: Listen to the caller, then use the keypad or call controls.";
      const paused = value.status === "paused";
      document.querySelector("#pause-call").hidden = paused;
      document.querySelector("#resume-call").hidden = !paused;
      document.querySelector("#pause-call").disabled = busy;
      document.querySelector("#resume-call").disabled = busy;
      setPuzzleControlsEnabled(!paused);
      return;
    }
    if (value.status === "completion" || value.status === "test_completed") {
      show("completion");
      if (value.status === "test_completed") {
        status.textContent = "Ring and call screen test succeeded. No story audio was played.";
        completionMessage.hidden = true;
      } else {
        const endingPlaying = !audio.paused && !audio.ended;
        const endingComplete = (completionAudioComplete || audio.ended)
          && !playbackCompletionPending
          && !chainedHandoffPending;
        completionMessage.hidden = !endingComplete;
        if (endingPlaying || playbackCompletionPending || chainedHandoffPending) {
          status.textContent = "The final call message is playing.";
          nextStep.textContent = "What to do next: Keep listening until the call finishes.";
        } else if (endingComplete) {
          status.textContent = "The call is complete. Thank you for taking the time to listen.";
        } else {
          status.textContent = "The final call message is ready.";
          nextStep.textContent = "What to do next: Tap Play above to hear the final message.";
        }
      }
      if (value.status === "test_completed") {
        nextStep.textContent = "What to do next: Keep this screen open; it will remain private until the owner unlocks it.";
      } else if (completionMessage.hidden === false) {
        nextStep.textContent = "What to do next: Keep this screen open; it will remain private until the owner unlocks it.";
      }
      setPuzzleControlsEnabled(false);
      return;
    }
    audioPanel.hidden = true;
    show("waiting");
    status.textContent = "Waiting for the call.";
    nextStep.textContent = "What to do next: Keep this screen open while you wait.";
  }

  function handleCallAudioEnded() {
    if (reloadAfterAudio) {
      window.location.reload();
      return;
    }
    void recordPlayback("completed");
  }

  function handleRingtoneEnded() {
    if (call.status !== "incoming" || ringRestartTimer !== null) return;
    ringRestartTimer = window.setTimeout(() => {
      ringRestartTimer = null;
      startRingtone();
    }, 1700);
  }

  async function request(path, body) {
    const response = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        "X-BooMyers-Request": "same-origin",
      },
      body: JSON.stringify(body),
    });
    const value = await response.json();
    if (!response.ok) {
      const error = new Error(value.error || "The call action could not be completed.");
      error.nextAction = value.next_action;
      throw error;
    }
    return value;
  }

  async function refresh() {
    try {
      const response = await fetch("api/boomyers/guest-state", {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (response.status === 409) {
        if (!audio.paused && !audio.ended) {
          reloadAfterAudio = true;
        } else {
          window.location.reload();
        }
        return;
      }
      if (!response.ok) throw new Error("state unavailable");
      const value = await response.json();
      render({ ...value, call: value.call || { status: "waiting" } });
    } catch {
      status.textContent = "The call screen is unavailable. What to do next: Ask the owner for help.";
    }
  }

  function answerCode(digit) {
    if (keypadEntry.value.length < 4 && /^\d$/.test(digit)) {
      keypadEntry.value += digit;
    }
  }

  for (const [digit, letters] of digits) {
    const button = document.createElement("button");
    button.className = "call-button keypad-button";
    button.type = "button";
    button.setAttribute("aria-label", letters ? `${digit}, ${letters}` : digit);
    const number = document.createElement("strong");
    number.textContent = digit;
    button.append(number);
    if (letters) {
      const letterLabel = document.createElement("span");
      letterLabel.textContent = letters;
      button.append(letterLabel);
    }
    button.addEventListener("click", () => answerCode(digit));
    keypad.append(button);
  }

  async function answerCall() {
    if (busy || call.status !== "incoming") return;
    busy = true;
    stopRingtone();
    status.textContent = "Answering the call...";
    try {
      const result = await request("api/boomyers/guest-answer", {
        delivery_id: call.call.delivery_id,
        attempt_id: call.call.attempt_id,
      });
      if (result.status === "test_completed") {
        render({
          ...call,
          status: "test_completed",
          call: { status: "test_completed" },
        });
      } else {
        setCallAudio(result.audio_url, true);
        await refresh();
      }
    } catch (error) {
      showNotice(`${error.message} What to do next: ${error.nextAction || "Refresh the screen and wait for the owner to send another call."}`);
      await refresh();
    } finally {
      busy = false;
      render(call);
    }
  }

  async function performAction(action, extra = {}) {
    if (busy || !call.call?.state_version) return;
    if (call.status === "paused" && action !== "resume") return;
    busy = true;
    try {
      const result = await request("api/boomyers/guest-action", {
        action,
        action_id: actionId(),
        state_version: call.call.state_version,
        ...extra,
      });
      setCallAudio(result.audio_url, true);
      await refresh();
    } catch (error) {
      showNotice(`${error.message} What to do next: ${error.nextAction || "Refresh the screen and try again."}`);
    } finally {
      busy = false;
      render(call);
    }
  }

  async function recordPlayback(event) {
    const token = new URL(audioSource, window.location.href).pathname.split("/").pop();
    if (!/^[0-9a-f]{32}$/.test(token)) return;
    if (event === "completed" && completedPlaybackTokens.has(token)) return;
    if (event === "completed") {
      completedPlaybackTokens.add(token);
      playbackCompletionPending = call.status === "completion";
      chainedHandoffPending = playbackCompletionPending;
    }
    try {
      const result = await request("api/boomyers/guest-playback-event", {
        token,
        event,
      });
      if (result.chained_handoff && result.audio_url) {
        completionAudioComplete = false;
        setCallAudio(result.audio_url, true);
        await refresh();
      } else if (event === "completed") {
        if (call.status === "completion") {
          completionAudioComplete = true;
        }
        await refresh();
      }
    } catch (error) {
      if (event === "completed") completedPlaybackTokens.delete(token);
      showNotice(`${error.message} What to do next: ${error.nextAction || "Keep this screen open and ask the owner to check the local call report."}`);
    } finally {
      if (event === "completed") {
        playbackCompletionPending = false;
        chainedHandoffPending = false;
        if (reloadAfterAudio) window.location.reload();
      }
    }
  }

  document.querySelector("#answer-call").addEventListener("click", answerCall);
  document.querySelector("#submit-answer").addEventListener("click", () => {
    if (keypadEntry.value.length === 4) {
      void performAction("answer", { answer: keypadEntry.value });
      keypadEntry.value = "";
    } else {
      showNotice("Enter all 4 digits on the keypad first.");
    }
  });
  document.querySelector("#clear-answer").addEventListener("click", () => {
    keypadEntry.value = "";
  });
  document.querySelector("#replay-call").addEventListener("click", () => void performAction("replay"));
  document.querySelector("#hint-call").addEventListener("click", () => void performAction("hint"));
  document.querySelector("#recap-call").addEventListener("click", () => void performAction("recap"));
  document.querySelector("#pause-call").addEventListener("click", () => void performAction("pause"));
  document.querySelector("#resume-call").addEventListener("click", () => void performAction("resume"));
  ringtone.addEventListener("ended", handleRingtoneEnded);
  audio.addEventListener("ended", handleCallAudioEnded);
  audio.addEventListener("play", () => {
    clearNotice();
    void recordPlayback("started");
  });
  audio.addEventListener("error", () => {
    showNotice("The local call recording could not be played. What to do next: Ask the owner to check the saved audio.");
    void recordPlayback("failed");
  });

  async function post(path, body) {
    const response = await request(path, body);
    window.location.reload();
    return response;
  }

  async function declineNotificationReference(reference) {
    stopRingtone();
    busy = true;
    try {
      await request("api/boomyers/guest-decline", { reference });
      showNotice("The incoming call was declined.");
    } catch {
      showNotice(
        "This incoming call is no longer available. What to do next: Keep this screen open while you wait for the next call.",
        true,
      );
    }
    try {
      await refresh();
    } finally {
      busy = false;
    }
  }

  crest.addEventListener("click", () => {
    const now = Date.now();
    taps = now - lastTap > 4000 ? 1 : taps + 1;
    lastTap = now;
    if (taps === 5) {
      taps = 0;
      pin.value = "";
      message.textContent = "";
      dialog.showModal();
      pin.focus();
    }
  });
  document.querySelector("#owner-cancel").addEventListener("click", () => dialog.close());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await post("api/boomyers/guest-unlock", { pin: pin.value });
    } catch (error) {
      message.textContent = `${error.message} What to do next: ${error.nextAction || "Check the connection and try again."}`;
    } finally {
      pin.value = "";
    }
  });
  previewEnd.addEventListener("click", async () => {
    try {
      await post("api/boomyers/guest-preview", { enabled: false });
    } catch (error) {
      message.textContent = `${error.message} What to do next: ${error.nextAction || "Check the connection and try again."}`;
    }
  });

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

  const notificationLink = findNotificationLink();
  const notificationReference = notificationLink?.url.searchParams.get("notification_ref");
  const notificationAction = notificationLink?.url.searchParams.get("action");
  if (notificationReference) {
    notificationLink.frame.history.replaceState(
      notificationLink.frame.history.state,
      "",
      cleanNotificationParams(notificationLink.url),
    );
  }
  if (
    notificationAction === "decline"
    && /^[A-Za-z0-9_-]{43}$/.test(notificationReference || "")
  ) {
    void declineNotificationReference(notificationReference);
  } else {
    void refresh();
  }
  window.setInterval(() => {
    if (!busy) void refresh();
  }, 5000);
})();
