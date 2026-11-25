export function getApiBase() {
  if (window.__RESONANCE_ENDPOINTS && window.__RESONANCE_ENDPOINTS.videology) {
    return window.__RESONANCE_ENDPOINTS.videology.replace(/\/+$/, "");
  }
  const origin = window.location.origin.replace(/\/+$/, "");
  if (window.location.protocol === "https:" || window.location.pathname.startsWith("/modules/")) {
    return `${origin}/proxy/videology`;
  }
  const host = window.location.hostname || "127.0.0.1";
  if (window.location.port === "8440") {
    return `http://${host}:8445`;
  }
  return origin;
}

export function showToast(msg, duration = 3000) {
  const toast = document.getElementById("toast");
  if (!toast) return;
  toast.textContent = msg;
  toast.style.display = "block";
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    toast.style.display = "none";
  }, duration);
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatBytes(bytes) {
  if (!bytes || bytes === 0) return "0 B";
  const k = 1024;
  const sizes = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + " " + sizes[i];
}

export function formatDuration(sec) {
  if (!sec || isNaN(sec)) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function formatResolutionLabel(height) {
  if (height === 2160) return "2160p (4K)";
  if (height === 1440) return "1440p (2K)";
  if (height === 1080) return "1080p (Full HD)";
  if (height === 720) return "720p (Default)";
  return `${height}p`;
}
