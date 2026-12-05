// Shared by the background worker and the popup: finding, opening and talking to the app on this PC.
const VD_PROTOCOL = "videodownloader://open";

async function vdConfig() {
  const stored = await chrome.storage.local.get(["port", "token"]);
  let file = {};
  try { file = await (await fetch(chrome.runtime.getURL("config.json"), { cache: "no-store" })).json(); } catch (e) { /* none yet */ }
  return { port: Number(stored.port || file.port || 38551), token: stored.token || file.token || "" };
}

async function fetchTimeout(url, opts, ms) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try { return await fetch(url, Object.assign({ signal: ctl.signal, cache: "no-store" }, opts || {})); }
  finally { clearTimeout(t); }
}

// Finds the running app. It may have picked a nearby port if the default was busy.
async function vdFindApp() {
  const { port, token } = await vdConfig();
  for (let p = port; p < port + 6; p++) {
    try {
      const j = await (await fetchTimeout(`http://127.0.0.1:${p}/ping`, {}, 900)).json();
      if (j && j.app === "VideoDownloader") return { port: p, token, paired: !!j.paired };
    } catch (e) { /* nothing here, try the next port */ }
  }
  return null;
}

async function vdWaitForApp(ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const app = await vdFindApp();
    if (app) return app;
    await new Promise((r) => setTimeout(r, 700));
  }
  return null;
}

// Opens the app through its videodownloader:// link (the browser asks "Open Video Downloader?" the first time).
async function vdLaunchViaTab(tabId) {
  try { await chrome.tabs.update(tabId, { url: VD_PROTOCOL }); return true; } catch (e) { return false; }
}

// One request to the app. With pair:true a first-time "not allowed" makes the app ask you to allow this extension.
async function vdCall(app, method, path, body, opts) {
  const o = Object.assign({ pair: false, timeout: 15000 }, opts || {});
  const go = () => fetchTimeout(`http://127.0.0.1:${app.port}${path}`, {
    method,
    headers: Object.assign({ "Content-Type": "application/json" }, app.token ? { "X-VD-Token": app.token } : {}),
    body: method === "GET" ? undefined : JSON.stringify(body || {}),
  }, o.timeout);
  try {
    let r = await go();
    if (r.status === 401 && o.pair) {
      const pr = await fetchTimeout(`http://127.0.0.1:${app.port}/pair`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }, 125000);
      const pj = pr.ok ? await pr.json() : {};
      if (!pj.paired) return { ok: false, status: 401, error: "Not allowed yet. In Video Downloader choose Yes when it asks to allow this extension." };
      r = await go();
    }
    if (r.status === 401) return { ok: false, status: 401, error: "This extension is not allowed yet - press Connect in the extension." };
    if (!r.ok) return { ok: false, status: r.status, error: "The app refused the request (" + r.status + ")." };
    return { ok: true, status: r.status, data: await r.json() };
  } catch (e) {
    return { ok: false, status: 0, error: e.name === "AbortError" ? "The app took too long to answer." : "Could not talk to the app: " + e.message };
  }
}

// Quick send with the app's current settings (popup buttons, right-click menu).
async function vdSend(url, mode, tabId) {
  let app = await vdFindApp();
  if (!app && tabId != null) {
    await vdLaunchViaTab(tabId);
    app = await vdWaitForApp(30000);
  }
  if (!app) return { ok: false, error: "Video Downloader is not running and could not be opened." };
  const r = await vdCall(app, "POST", "/add", { url, mode }, { pair: true, timeout: 130000 });
  if (!r.ok) return { ok: false, error: r.error };
  return { ok: !!r.data.ok, error: r.data.ok ? "" : (r.data.message || "The app did not take that link."), message: r.data.message };
}
