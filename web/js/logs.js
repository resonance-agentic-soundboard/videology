import { getApiBase, showToast } from "./api.js";

export function initVideologyLogs() {
  const MAX_LOG_ITEMS = 1000;
  let allEvents = [];
  const seenIds = new Set();
  let activeCategory = "ALL";
  let liveEnabled = false;
  let eventSource = null;
  let reconnectTimer = null;

  const feedEl = document.getElementById("videologyLogFeed");
  const statusBadge = document.getElementById("videologyLogStreamStatus");
  const searchInput = document.getElementById("videologyLogSearch");
  const autoScrollChk = document.getElementById("videologyLogAutoScroll");
  const liveBtn = document.getElementById("btnVideologyLiveLogs");
  const refreshLogsBtn = document.getElementById("btnVideologyRefreshLogs");
  const copyLogsBtn = document.getElementById("btnVideologyCopyLogs");
  const clearLogsBtn = document.getElementById("btnVideologyClearLogs");
  if (!feedEl) {
    return {
      refreshVideologyLogs: async () => {},
      syncVideologyLogsAfterAction: async () => {},
    };
  }

  function formatTs(epochSec) {
    const d = new Date((epochSec || 0) * 1000);
    return d.toTimeString().slice(0, 8);
  }

  function safeToken(val, fallback) {
    return String(val || fallback).replace(/[^A-Za-z0-9_-]/g, "") || fallback;
  }

  function matchesFilter(ev) {
    if (activeCategory === "ERROR") {
      if (ev.level !== "ERROR" && ev.level !== "WARN") return false;
    } else if (activeCategory !== "ALL" && ev.category !== activeCategory) {
      return false;
    }
    const q = (searchInput?.value || "").toLowerCase().trim();
    if (q) {
      const hay = `${ev.category} ${ev.message} ${JSON.stringify(ev.meta || {})}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function buildRow(ev) {
    const row = document.createElement("div");
    row.className = `log-row lvl-${safeToken(ev.level, "INFO")}`;

    const tsSpan = document.createElement("span");
    tsSpan.className = "log-ts";
    tsSpan.textContent = formatTs(ev.ts);

    const catSpan = document.createElement("span");
    catSpan.className = `log-cat cat-${safeToken(ev.category, "SYSTEM")}`;
    catSpan.textContent = String(ev.category || "SYSTEM");

    const msgSpan = document.createElement("span");
    msgSpan.className = "log-msg";
    msgSpan.textContent = String(ev.message || "");

    row.appendChild(tsSpan);
    row.appendChild(catSpan);
    row.appendChild(msgSpan);

    if (ev.meta && Object.keys(ev.meta).length > 0) {
      const pre = document.createElement("pre");
      pre.className = "log-meta-pre";
      pre.textContent = JSON.stringify(ev.meta, null, 2);
      row.appendChild(pre);
    }
    return row;
  }

  function renderFeed() {
    const frag = document.createDocumentFragment();
    const visible = allEvents.filter(matchesFilter).slice(-MAX_LOG_ITEMS);

    if (!visible.length) {
      const empty = document.createElement("div");
      empty.className = "log-empty";
      empty.textContent = allEvents.length
        ? "No log entries match the active filter."
        : "No log entries yet. Click Refresh or turn Live ON to watch extractions.";
      frag.appendChild(empty);
    } else {
      visible.forEach((ev) => frag.appendChild(buildRow(ev)));
    }

    feedEl.innerHTML = "";
    feedEl.appendChild(frag);
    if (autoScrollChk?.checked) {
      feedEl.scrollTop = feedEl.scrollHeight;
    }
  }

  function appendRow(ev) {
    if (!matchesFilter(ev)) return;
    const emptyEl = feedEl.querySelector(".log-empty");
    if (emptyEl) emptyEl.remove();
    feedEl.appendChild(buildRow(ev));

    while (feedEl.childElementCount > MAX_LOG_ITEMS) {
      feedEl.removeChild(feedEl.firstElementChild);
    }
    if (autoScrollChk?.checked) {
      feedEl.scrollTop = feedEl.scrollHeight;
    }
  }

  function ingestEvent(ev, renderNow) {
    if (ev.id && seenIds.has(ev.id)) return;
    if (ev.id) {
      seenIds.add(ev.id);
      if (seenIds.size > MAX_LOG_ITEMS * 2) {
        const firstId = seenIds.values().next().value;
        seenIds.delete(firstId);
      }
    }
    allEvents.push(ev);
    if (allEvents.length > MAX_LOG_ITEMS) {
      allEvents.shift();
    }
    if (renderNow) appendRow(ev);
  }

  function updateControls(state) {
    const label = liveBtn ? liveBtn.querySelector(".live-label") : null;
    if (liveBtn) {
      liveBtn.classList.toggle("btn-live-active", liveEnabled);
      liveBtn.setAttribute("aria-pressed", liveEnabled ? "true" : "false");
    }
    if (label) {
      label.textContent = liveEnabled ? "Live: ON" : "Live: OFF";
    }
    if (!statusBadge) return;

    if (!liveEnabled) {
      statusBadge.className = "badge";
      statusBadge.textContent = "LIVE: OFF";
    } else if (state === "connected") {
      statusBadge.className = "badge ok";
      statusBadge.textContent = "LIVE: ON";
    } else if (state === "reconnecting") {
      statusBadge.className = "badge warn";
      statusBadge.textContent = "LIVE: RECONNECTING...";
    } else {
      statusBadge.className = "badge warn";
      statusBadge.textContent = "LIVE: CONNECTING...";
    }
  }

  function closeSocket() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  }

  async function fetchSnapshot() {
    try {
      const res = await fetch(`${getApiBase()}/api/logs?limit=${MAX_LOG_ITEMS}`);
      if (!res.ok) return;
      const data = await res.json();
      allEvents = [];
      seenIds.clear();
      (data.events || []).forEach((ev) => ingestEvent(ev, false));
      renderFeed();
    } catch (e) {}
  }

  function openStream() {
    closeSocket();
    if (!liveEnabled) return;

    updateControls("connecting");
    eventSource = new EventSource(`${getApiBase()}/api/logs/stream`);

    eventSource.onopen = () => {
      if (!liveEnabled) {
        closeSocket();
        return;
      }
      updateControls("connected");
    };

    eventSource.onmessage = (msg) => {
      if (!liveEnabled) {
        closeSocket();
        return;
      }
      updateControls("connected");
      try {
        ingestEvent(JSON.parse(msg.data), true);
      } catch (e) {}
    };

    eventSource.onerror = () => {
      closeSocket();
      if (!liveEnabled) {
        updateControls("off");
        return;
      }
      updateControls("reconnecting");
      reconnectTimer = setTimeout(async () => {
        if (!liveEnabled) return;
        await fetchSnapshot();
        openStream();
      }, 2500);
    };
  }

  function stopLive() {
    liveEnabled = false;
    closeSocket();
    updateControls("off");
  }

  async function startLive() {
    liveEnabled = true;
    updateControls("connecting");
    await fetchSnapshot();
    if (liveEnabled) openStream();
  }

  async function refreshVideologyLogs() {
    await fetchSnapshot();
    if (liveEnabled) openStream();
  }

  async function syncVideologyLogsAfterAction() {
    if (!liveEnabled) {
      await fetchSnapshot();
    }
  }

  document.querySelectorAll("[data-vid-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-vid-cat]").forEach((b) => b.classList.remove("active-filter"));
      btn.classList.add("active-filter");
      activeCategory = btn.dataset.vidCat;
      renderFeed();
    });
  });

  if (searchInput) searchInput.addEventListener("input", renderFeed);

  if (liveBtn) {
    liveBtn.addEventListener("click", () => {
      if (liveEnabled) stopLive();
      else startLive();
    });
  }

  if (refreshLogsBtn) {
    refreshLogsBtn.addEventListener("click", async () => {
      await fetchSnapshot();
      showToast("Videology logs refreshed");
    });
  }

  if (copyLogsBtn) {
    copyLogsBtn.addEventListener("click", async () => {
      const events = allEvents.filter(matchesFilter);
      if (!events.length) {
        showToast("No log entries to copy");
        return;
      }
      const plainText = events.map((ev) => {
        const line = `[${formatTs(ev.ts)}] [${ev.level}] [${ev.category}] ${ev.message}`;
        return ev.meta && Object.keys(ev.meta).length > 0
          ? `${line}\n  ${JSON.stringify(ev.meta)}`
          : line;
      }).join("\n");

      try {
        await navigator.clipboard.writeText(plainText);
      } catch (err) {
        const ta = document.createElement("textarea");
        ta.value = plainText;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`Copied ${events.length} log entries`);
    });
  }

  if (clearLogsBtn) {
    clearLogsBtn.addEventListener("click", async () => {
      await fetch(`${getApiBase()}/api/logs/clear`, { method: "POST" });
      await fetchSnapshot();
    });
  }

  window.addEventListener("beforeunload", closeSocket);

  return { refreshVideologyLogs, syncVideologyLogsAfterAction };
}
