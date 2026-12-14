const LOCAL_API = "http://127.0.0.1:8765/event";

async function sendEvent(event) {
  const {remoteIngestUrl = "", remoteDeviceToken = ""} =
    await chrome.storage.local.get({remoteIngestUrl: "", remoteDeviceToken: ""});
  const remoteConfigured = Boolean(remoteIngestUrl && remoteDeviceToken);
  const url = remoteConfigured ? remoteIngestUrl : LOCAL_API;
  const headers = {"Content-Type": "application/json"};
  if (remoteConfigured) headers.Authorization = `Bearer ${remoteDeviceToken}`;
  try {
    await fetch(url, {method: "POST", headers, body: JSON.stringify(event)});
  } catch (_) {
    // No offline queue: browsing activity is not retained for later upload.
  }
}

async function isSiteLoggingEnabled() {
  const result = await chrome.storage.local.get({siteLoggingEnabled: false});
  return result.siteLoggingEnabled === true;
}

function hostnameFromUrl(url) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.hostname.toLowerCase();
  } catch {
    return null;
  }
}

async function sendSiteVisit(url) {
  if (!(await isSiteLoggingEnabled())) return;

  const domain = hostnameFromUrl(url);
  if (!domain) return;

  await sendEvent({
    event_type: "site_visit",
    domain,
    timestamp: Date.now()
  });
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete" && tab.url) {
    void sendSiteVisit(tab.url);
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === "SEND_EVENT") {
    sendEvent(message.event).then(() => sendResponse({ok: true}));
    return true;
  }

  if (message?.type === "GET_REMOTE_CONFIG") {
    chrome.storage.local.get({remoteIngestUrl: "", remoteDeviceToken: ""})
      .then(config => sendResponse({configured: Boolean(config.remoteIngestUrl && config.remoteDeviceToken), url: config.remoteIngestUrl}));
    return true;
  }

  if (message?.type === "SET_SITE_LOGGING") {
    (async () => {
      const enabled = message.enabled === true;
      await chrome.storage.local.set({siteLoggingEnabled: enabled});

      if (enabled && message.currentUrl) {
        await sendSiteVisit(message.currentUrl);
      }

      sendResponse({ok: true, enabled});
    })();
    return true;
  }

  if (message?.type === "GET_SITE_LOGGING") {
    isSiteLoggingEnabled().then(enabled => {
      sendResponse({enabled});
    });
    return true;
  }
});
