(() => {
  "use strict";

  const crest = document.querySelector(".crest");
  const title = document.querySelector("#call-title");
  const status = document.querySelector("#call-status");
  const dialog = document.querySelector("#owner-dialog");
  const form = document.querySelector("#owner-form");
  const pin = document.querySelector("#owner-pin");
  const message = document.querySelector("#owner-message");
  const previewEnd = document.querySelector("#preview-end");
  let taps = 0;
  let lastTap = 0;

  async function refresh() {
    try {
      const response = await fetch("api/boomyers/guest-state", {
        credentials: "same-origin", cache: "no-store",
      });
      if (response.status === 409) {
        window.location.reload();
        return;
      }
      if (!response.ok) throw new Error("state unavailable");
      const value = await response.json();
      title.textContent = value.title;
      previewEnd.hidden = !value.preview;
      status.textContent = "Waiting for the call.";
    } catch {
      status.textContent = "The call screen is unavailable. What to do next: Ask the owner for help.";
    }
  }

  async function post(path, body) {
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
      message.textContent = `${value.error} What to do next: ${value.next_action}`;
      return;
    }
    window.location.reload();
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
    } catch {
      message.textContent = "Owner access is unavailable. What to do next: Check the connection and try again.";
    } finally {
      pin.value = "";
    }
  });
  previewEnd.addEventListener("click", async () => {
    try {
      await post("api/boomyers/guest-preview", { enabled: false });
    } catch {
      message.textContent = "The preview could not be closed. What to do next: Check the connection and try again.";
    }
  });

  refresh();
  window.setInterval(refresh, 30000);
})();
