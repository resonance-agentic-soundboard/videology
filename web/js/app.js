import { bindCacheModal, loadCacheList } from "./cache_modal.js";
import {
  bindExtractorControls,
  loadHealthAndConfig,
  populateResolutionOptions,
  updateFormControls,
} from "./extractor.js";
import { initVideologyLogs } from "./logs.js";

const logsController = initVideologyLogs();

bindCacheModal({
  onCacheMutated: () => loadHealthAndConfig(),
});

bindExtractorControls({
  onActionComplete: () => logsController.syncVideologyLogsAfterAction(),
  onAfterExtract: () => loadCacheList(),
});

let lastSyncedVideologyEndpoint = "";
window.addEventListener("resonance:sync", (e) => {
  const nextVid = e.detail?.endpoints?.videology || "";
  loadHealthAndConfig();
  loadCacheList();
  if (nextVid && nextVid !== lastSyncedVideologyEndpoint) {
    lastSyncedVideologyEndpoint = nextVid;
    logsController.refreshVideologyLogs();
  }
});

loadHealthAndConfig();
loadCacheList();
populateResolutionOptions();
updateFormControls();
logsController.refreshVideologyLogs();