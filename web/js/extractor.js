import { formatBytes, formatDuration, formatResolutionLabel, getApiBase, showToast } from "./api.js";

export function populateResolutionOptions(heights = []) {
  const sel = document.getElementById("resolutionSelect");
  if (!sel) return;

  const list = Array.isArray(heights) && heights.length > 0 ? heights : [1080, 720, 480, 360];
  sel.innerHTML = "";

  list.forEach((h) => {
    const opt = document.createElement("option");
    opt.value = `${h}p`;
    opt.textContent = formatResolutionLabel(h);
    sel.appendChild(opt);
  });

  const bestOpt = document.createElement("option");
  bestOpt.value = "best";
  bestOpt.textContent = "Best Available";
  sel.appendChild(bestOpt);

  if (list.includes(720)) {
    sel.value = "720p";
  } else {
    const fallback = list.find((h) => h < 720) || list[0];
    sel.value = fallback ? `${fallback}p` : "720p";
  }
}

export async function loadHealthAndConfig() {
  const api = getApiBase();
  try {
    const res = await fetch(`${api}/api/health`);
    if (res.ok) {
      const data = await res.json();
      document.getElementById("healthBadge").className = "badge ok";
      document.getElementById("healthBadge").textContent = `Service Live (${api.replace(/^https?:\/\//, "")})`;
      document.getElementById("cacheSummaryBadge").textContent =
        `${data.cachedItems || 0} items (${formatBytes(data.totalSizeBytes || 0)})`;

      if (data.config) {
        document.getElementById("cfgMaxDuration").value = data.config.max_clip_duration_sec || 60;
        document.getElementById("cfgDefaultBitrate").value = data.config.default_bitrate || "128k";
      }
    }
  } catch (err) {
    document.getElementById("healthBadge").className = "badge warn";
    document.getElementById("healthBadge").textContent = "Offline / Unreachable";
  }
}

export function updateFormControls() {
  const isFull = document.getElementById("fullDurationCheck").checked;
  const isVideo = document.getElementById("formatSelect").value === "mp4";
  const startSec = document.getElementById("startSecInput");
  const endSec = document.getElementById("endSecInput");
  const resSelect = document.getElementById("resolutionSelect");
  const btnText = document.getElementById("extractBtnText");

  startSec.disabled = isFull;
  endSec.disabled = isFull;
  startSec.style.opacity = isFull ? "0.4" : "1";
  endSec.style.opacity = isFull ? "0.4" : "1";

  if (resSelect) {
    resSelect.disabled = !isVideo;
    resSelect.style.opacity = isVideo ? "1" : "0.45";
  }

  if (isFull) {
    btnText.textContent = isVideo ? "Download & Cache Full Video (.mp4)" : "Download & Cache Full Audio";
  } else {
    btnText.textContent = isVideo ? "Extract Video Clip (.mp4)" : "Extract Audio Clip";
  }
}

export function bindExtractorControls({ onActionComplete, onAfterExtract }) {
  document.getElementById("fullDurationCheck")?.addEventListener("change", updateFormControls);
  document.getElementById("formatSelect")?.addEventListener("change", updateFormControls);

  document.getElementById("probeBtn")?.addEventListener("click", async () => {
    const url = document.getElementById("urlInput").value.trim();
    if (!url) {
      showToast("Enter a media URL first");
      return;
    }
    const btn = document.getElementById("probeBtn");
    btn.disabled = true;
    btn.textContent = "Probing...";

    const api = getApiBase();
    try {
      const res = await fetch(`${api}/api/probe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Probe failed");

      document.getElementById("probePreview").style.display = "flex";
      document.getElementById("probeThumb").src = data.thumbnail || "";
      document.getElementById("probeTitle").textContent = data.title;
      document.getElementById("probeAuthor").textContent = data.uploader ? `Channel: ${data.uploader}` : "";
      document.getElementById("probeDuration").textContent = `Duration: ${formatDuration(data.duration)}`;
      if (data.duration && !document.getElementById("endSecInput").value && !document.getElementById("fullDurationCheck").checked) {
        document.getElementById("endSecInput").value = Math.min(30.0, data.duration);
      }
      if (Array.isArray(data.resolutions) && data.resolutions.length > 0) {
        populateResolutionOptions(data.resolutions);
      }
      showToast("Metadata probed successfully!");
    } catch (err) {
      showToast("Probe failed: " + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Probe Metadata";
      onActionComplete?.();
    }
  });

  document.getElementById("extractBtn")?.addEventListener("click", async () => {
    const url = document.getElementById("urlInput").value.trim();
    if (!url) {
      showToast("Enter a media URL first");
      return;
    }

    const isFull = document.getElementById("fullDurationCheck").checked;
    const startSec = !isFull ? (parseFloat(document.getElementById("startSecInput").value) || 0) : 0;
    const rawEnd = document.getElementById("endSecInput").value.trim();
    const endSec = (!isFull && rawEnd !== "") ? parseFloat(rawEnd) : null;
    const format = document.getElementById("formatSelect").value;
    const bitrate = document.getElementById("bitrateSelect").value;
    const resolution = document.getElementById("resolutionSelect")?.value || "720p";

    const btn = document.getElementById("extractBtn");
    const status = document.getElementById("extractStatus");
    btn.disabled = true;
    status.textContent = isFull ? "Downloading entire media & packaging..." : "Downloading & slicing range...";

    const api = getApiBase();
    try {
      const res = await fetch(`${api}/api/extract`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          startSec,
          endSec,
          format,
          bitrate,
          resolution,
          fullDuration: isFull,
          retainVideo: format === "mp4",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Extraction failed");

      const resultBox = document.getElementById("extractResult");
      const audio = document.getElementById("resultAudio");
      const video = document.getElementById("resultVideo");
      const badge = document.getElementById("resultCacheBadge");
      const typeBadge = document.getElementById("resultTypeBadge");
      const exportBtn = document.getElementById("resultExportBtn");

      resultBox.style.display = "block";
      badge.textContent = data.cached ? "Reused Master Cache ⚡" : "Fresh yt-dlp Download";
      badge.className = data.cached ? "badge ok" : "badge";

      const mediaSrc = `${api}${data.mediaUrl || ("/data/cache/" + data.filename)}`;
      exportBtn.href = `${api}${data.downloadUrl || ("/api/download/" + data.filename)}`;
      exportBtn.textContent = `Export ${data.format.toUpperCase()} (${formatBytes(data.sizeBytes)})`;

      if (data.format === "mp4" || data.mediaType === "video") {
        audio.pause();
        audio.style.display = "none";
        video.style.display = "block";
        video.src = mediaSrc;
        const resLabel = data.resolution ? ` · ${data.resolution}` : "";
        typeBadge.textContent = `MP4 Video${resLabel} (${formatDuration(data.duration)})`;
        typeBadge.className = "badge";
        typeBadge.style.color = "#60a5fa";
        typeBadge.style.borderColor = "rgba(59, 130, 246, 0.4)";
        video.play().catch(() => {});
      } else {
        video.pause();
        video.style.display = "none";
        audio.style.display = "block";
        audio.src = data.audioData && data.audioData.startsWith("data:") ? data.audioData : mediaSrc;
        typeBadge.textContent = `${data.format.toUpperCase()} Audio (${formatDuration(data.duration)})`;
        typeBadge.className = "badge ok";
        audio.play().catch(() => {});
      }

      showToast(`✓ Processed ${data.format.toUpperCase()} (${formatDuration(data.duration)})!`);
      onAfterExtract?.();
      loadHealthAndConfig();
      resultBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      showToast("Processing error: " + err.message);
    } finally {
      btn.disabled = false;
      status.textContent = "";
      onActionComplete?.();
    }
  });

  document.getElementById("saveConfigBtn")?.addEventListener("click", async () => {
    const maxSec = parseFloat(document.getElementById("cfgMaxDuration").value) || 60;
    const bitrate = document.getElementById("cfgDefaultBitrate").value;

    const api = getApiBase();
    try {
      const res = await fetch(`${api}/api/config`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          max_clip_duration_sec: maxSec,
          default_bitrate: bitrate,
        }),
      });
      if (res.ok) {
        showToast("Configuration saved!");
      }
    } catch (err) {
      showToast("Failed to save config: " + err.message);
    }
  });

  const toggleAdvancedBtn = document.getElementById("toggleAdvancedBtn");
  const advancedContent = document.getElementById("advancedDrawerContent");
  if (toggleAdvancedBtn && advancedContent) {
    toggleAdvancedBtn.addEventListener("click", () => {
      const isHidden = advancedContent.style.display === "none";
      advancedContent.style.display = isHidden ? "block" : "none";
      toggleAdvancedBtn.setAttribute("aria-expanded", isHidden ? "true" : "false");
      toggleAdvancedBtn.classList.toggle("open", isHidden);
    });
  }
}
