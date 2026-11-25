import { escapeHtml, formatBytes, formatDuration, getApiBase, showToast } from "./api.js";

export async function loadCacheList() {
  const api = getApiBase();
  const tbody = document.getElementById("cacheTableBody");
  if (!tbody) return;
  try {
    const res = await fetch(`${api}/api/cache`);
    if (!res.ok) throw new Error("Failed to fetch cache list");
    const data = await res.json();
    const items = data.items || [];

    if (items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-dim); padding: 24px;">No items cached yet. Extract clips or full media above to populate cache.</td></tr>`;
      return;
    }

    tbody.innerHTML = items.map((item) => {
      const isCanon = item.type === "canonical";
      const isVideo = item.mediaType === "video" || item.format === "mp4" || String(item.filename || "").endsWith(".mp4");

      let badgeHtml = "";
      if (isCanon) {
        const resLabel = item.resolution ? ` ${escapeHtml(item.resolution)}` : "";
        badgeHtml = `<span class="badge" style="font-size: 10px; background: rgba(168, 85, 247, 0.2); border-color: rgba(168, 85, 247, 0.5); color: #c084fc;">Master (${isVideo ? "Video" + resLabel : "Audio"})</span>`;
      } else if (isVideo) {
        badgeHtml = `<span class="badge" style="font-size: 10px; background: rgba(59, 130, 246, 0.2); border-color: rgba(59, 130, 246, 0.5); color: #60a5fa;">MP4 Video</span>`;
      } else {
        const fmtLabel = escapeHtml((item.format || "audio").toUpperCase());
        badgeHtml = `<span class="badge ok" style="font-size: 10px;">${fmtLabel} Audio</span>`;
      }

      const filename = String(item.filename || "");
      const safeFilename = escapeHtml(filename);
      const safeTitle = escapeHtml(item.title || item.canonicalId || item.soundId || "Untitled");
      const mediaType = isVideo ? "video" : "audio";

      return `
        <tr>
          <td>${badgeHtml}</td>
          <td><code>${safeFilename}</code></td>
          <td><strong>${safeTitle}</strong></td>
          <td>${formatDuration(item.duration)}</td>
          <td>${formatBytes(item.sizeBytes)}</td>
          <td>
            <div style="display: flex; gap: 6px;">
              <button type="button" class="btn" style="padding: 3px 8px; font-size: 11px;" data-action="play" data-filename="${safeFilename}" data-media-type="${mediaType}">Play</button>
              <a href="${api}/api/download/${encodeURIComponent(filename)}" class="btn" style="padding: 3px 8px; font-size: 11px; text-decoration: none;" download>Export</a>
              <button type="button" class="btn btn-danger" style="padding: 3px 8px; font-size: 11px;" data-action="delete" data-filename="${safeFilename}">Delete</button>
            </div>
          </td>
        </tr>
      `;
    }).join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--danger); padding: 20px;">Error loading cache: ${escapeHtml(err.message)}</td></tr>`;
  }
}

export async function playCachedFile(filename, mediaType = "audio") {
  const api = getApiBase();
  const isVideo = mediaType === "video" || filename.endsWith(".mp4");
  const audio = document.getElementById("resultAudio");
  const video = document.getElementById("resultVideo");
  const resultBox = document.getElementById("extractResult");
  const badge = document.getElementById("resultCacheBadge");
  const typeBadge = document.getElementById("resultTypeBadge");
  const exportBtn = document.getElementById("resultExportBtn");

  resultBox.style.display = "block";
  badge.textContent = "Cached: " + filename;
  badge.className = "badge";
  exportBtn.href = `${api}/api/download/${encodeURIComponent(filename)}`;
  exportBtn.textContent = "Export File";

  if (isVideo) {
    audio.pause();
    audio.style.display = "none";
    video.style.display = "block";
    video.src = `${api}/data/cache/${encodeURIComponent(filename)}`;
    typeBadge.textContent = "MP4 Video";
    typeBadge.className = "badge";
    typeBadge.style.color = "#60a5fa";
    typeBadge.style.borderColor = "rgba(59, 130, 246, 0.4)";
    video.play().catch(() => {});
  } else {
    video.pause();
    video.style.display = "none";
    audio.style.display = "block";
    audio.src = `${api}/data/cache/${encodeURIComponent(filename)}`;
    typeBadge.textContent = "Audio Clip";
    typeBadge.className = "badge ok";
    audio.play().catch(() => {});
  }

  resultBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

export function bindCacheModal({ onCacheMutated }) {
  async function deleteCachedFile(filename) {
    if (!confirm(`Delete "${filename}" from cache?`)) return;
    const api = getApiBase();
    try {
      const res = await fetch(`${api}/api/cache/${encodeURIComponent(filename)}`, { method: "DELETE" });
      if (res.ok) {
        showToast(`Deleted ${filename}`);
        loadCacheList();
        onCacheMutated?.();
      } else {
        showToast("Delete failed", 3000);
      }
    } catch (err) {
      showToast("Error deleting item: " + err.message);
    }
  }

  document.getElementById("cacheTableBody")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const filename = btn.dataset.filename || "";
    if (!filename) return;
    if (btn.dataset.action === "play") {
      playCachedFile(filename, btn.dataset.mediaType || "audio");
    } else if (btn.dataset.action === "delete") {
      deleteCachedFile(filename);
    }
  });

  document.getElementById("refreshCacheBtn")?.addEventListener("click", () => {
    loadCacheList();
    onCacheMutated?.();
  });

  document.getElementById("clearCacheBtn")?.addEventListener("click", async () => {
    if (!confirm("Are you sure you want to delete ALL cached canonical sources, videos, and audio clips?")) return;
    const api = getApiBase();
    try {
      const res = await fetch(`${api}/api/cache`, { method: "DELETE" });
      if (res.ok) {
        showToast("Cache cleared successfully");
        loadCacheList();
        onCacheMutated?.();
      } else {
        const errData = await res.json().catch(() => ({}));
        showToast(errData.detail || `Clear cache failed (HTTP ${res.status})`);
      }
    } catch (err) {
      showToast("Error: " + err.message);
    }
  });

  const cacheModal = document.getElementById("cacheModal");
  const openCacheBtn = document.getElementById("openCacheModalBtn");
  const closeCacheBtn = document.getElementById("closeCacheModalBtn");
  const cacheBackdrop = document.getElementById("cacheModalBackdrop");

  function openCacheModal() {
    if (cacheModal) {
      cacheModal.classList.add("active");
      loadCacheList();
    }
  }

  function closeCacheModal() {
    if (cacheModal) {
      cacheModal.classList.remove("active");
    }
  }

  openCacheBtn?.addEventListener("click", openCacheModal);
  closeCacheBtn?.addEventListener("click", closeCacheModal);
  cacheBackdrop?.addEventListener("click", closeCacheModal);

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && cacheModal?.classList.contains("active")) {
      closeCacheModal();
    }
  });
}
