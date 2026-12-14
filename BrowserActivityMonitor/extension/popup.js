const status = document.getElementById("status");
const siteStatus = document.getElementById("siteStatus");
const remoteStatus = document.getElementById("remoteStatus");

async function activeTab() {
  const [tab] = await chrome.tabs.query({
    active: true,
    currentWindow: true
  });
  return tab;
}

async function refreshSiteStatus() {
  const result = await chrome.runtime.sendMessage({
    type: "GET_SITE_LOGGING"
  });
  siteStatus.textContent = result?.enabled
    ? "Site logging: ENABLED"
    : "Site logging: DISABLED";
}

async function setSiteLogging(enabled) {
  const tab = await activeTab();
  const result = await chrome.runtime.sendMessage({
    type: "SET_SITE_LOGGING",
    enabled,
    currentUrl: enabled ? tab?.url : undefined
  });

  siteStatus.textContent = result?.enabled
    ? "Site logging: ENABLED"
    : "Site logging: DISABLED";
}

async function setKeyboardMonitoring(enabled) {
  const tab = await activeTab();

  if (!tab?.id || !/^https?:/.test(tab.url || "")) {
    status.textContent = "Open a normal HTTP or HTTPS webpage first.";
    return;
  }

  try {
    await chrome.scripting.executeScript({
      target: {tabId: tab.id},
      func: (turnOn) => {
        const FLAG = "__keyboardTestMonitorInstalled";

        if (window[FLAG] && window.__keyboardTestMonitorCleanup) {
          window.__keyboardTestMonitorCleanup();
        }

        if (!turnOn) {
          window.__keyboardTestMonitorEnabled = false;
          window.__keyboardTestMonitorCleanup = null;
          window[FLAG] = false;
          return;
        }

        window.__keyboardTestMonitorEnabled = true;

        const handler = (event) => {
          if (!window.__keyboardTestMonitorEnabled || event.isComposing) return;

          const el = event.target;
          if (!(el instanceof HTMLElement)) return;

          const tag = el.tagName;
          const type = (el.getAttribute("type") || "").toLowerCase();
          const editable = el.isContentEditable;

          if (tag !== "INPUT" && tag !== "TEXTAREA" && !editable) return;

          if (
            type === "password" || type === "hidden" ||
            el.getAttribute("autocomplete") === "current-password" ||
            el.getAttribute("autocomplete") === "new-password"
          ) return;

          const marked = el.getAttribute("data-km-test") === "true";
          const named = ((el.id || "") + " " + (el.getAttribute("name") || ""))
            .split(/\s+/)
            .some(value => value.toLowerCase().startsWith("km-test"));

          if (!marked && !named) return;

          const key = event.key;
          if (typeof key !== "string" || key.length > 40) return;

          const payload = {
            event_type: "keyboard_test",
            key,
            tag: editable ? "CONTENTEDITABLE" : tag,
            field_type: editable ? "contenteditable" : (type || tag.toLowerCase()),
            domain: location.hostname.toLowerCase(),
            timestamp: Date.now()
          };

          chrome.runtime.sendMessage({type: "SEND_EVENT", event: payload}).catch(() => {});
        };

        document.addEventListener("keydown", handler, true);
        window.__keyboardTestMonitorCleanup = () => {
          document.removeEventListener("keydown", handler, true);
        };
        window[FLAG] = true;
      },
      args: [enabled]
    });

    status.textContent = enabled
      ? "Test-field monitoring enabled on this tab."
      : "Test-field monitoring disabled on this tab.";
  } catch {
    status.textContent = "Could not access this tab. Reload and retry.";
  }
}

document.getElementById("siteOn").addEventListener(
  "click", () => setSiteLogging(true)
);
document.getElementById("siteOff").addEventListener(
  "click", () => setSiteLogging(false)
);
document.getElementById("enableKeys").addEventListener(
  "click", () => setKeyboardMonitoring(true)
);
document.getElementById("disableKeys").addEventListener(
  "click", () => setKeyboardMonitoring(false)
);

async function refreshRemoteStatus() {
  const config = await chrome.runtime.sendMessage({type: "GET_REMOTE_CONFIG"});
  remoteStatus.textContent = config?.configured
    ? `Remote dashboard: configured (${config.url})`
    : "Remote dashboard: not configured (local receiver mode)";
}

async function saveRemoteConfig() {
  const urlText = document.getElementById("ingestUrl").value.trim();
  const token = document.getElementById("deviceToken").value.trim();
  try {
    const parsed = new URL(urlText);
    if (!(parsed.protocol === "https:" ||
          (parsed.protocol === "http:" && ["localhost", "127.0.0.1"].includes(parsed.hostname)))) {
      throw new Error("Use HTTPS for remote ingest (HTTP is allowed only for localhost testing). ");
    }
    if (parsed.pathname !== "/ingest" || parsed.username || parsed.password || parsed.search || parsed.hash) {
      throw new Error("Use the exact /ingest endpoint without credentials, query strings, or fragments.");
    }
    if (!token || token.length < 32) throw new Error("Enter the device token generated by the dashboard.");
    const originPattern = `${parsed.origin}/*`;
    const granted = await chrome.permissions.request({origins: [originPattern]});
    if (!granted) throw new Error("Browser permission was not granted.");
    await chrome.storage.local.set({remoteIngestUrl: parsed.toString(), remoteDeviceToken: token});
    remoteStatus.textContent = `Remote dashboard configured: ${parsed.origin}`;
    document.getElementById("deviceToken").value = "";
  } catch (error) {
    remoteStatus.textContent = error.message;
  }
}

document.getElementById("saveRemote").addEventListener("click", saveRemoteConfig);
document.getElementById("clearRemote").addEventListener("click", async () => {
  await chrome.storage.local.remove(["remoteIngestUrl", "remoteDeviceToken"]);
  document.getElementById("deviceToken").value = "";
  refreshRemoteStatus();
});

refreshSiteStatus();
refreshRemoteStatus();
