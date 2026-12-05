importScripts("common.js");

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "vd-pick", title: "Download with Video Downloader...", contexts: ["page", "link", "video", "audio"] });
    chrome.contextMenus.create({ id: "vd-video", title: "Send to Video Downloader (current settings)", contexts: ["page", "link", "video", "audio"] });
    chrome.contextMenus.create({ id: "vd-audio", title: "Send to Video Downloader (audio only)", contexts: ["page", "link", "video", "audio"] });
    chrome.contextMenus.create({ id: "vd-select", title: "Select videos on this page", contexts: ["page"] });
  });
});

function flash(text, color, tabId) {
  chrome.action.setBadgeBackgroundColor({ color });
  chrome.action.setBadgeText({ text, tabId });
  setTimeout(() => chrome.action.setBadgeText({ text: "", tabId }), 2500);
}

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.srcUrl || info.pageUrl || (tab && tab.url);
  if (!tab || !url || !/^https?:/i.test(url)) return flash("!", "#FF3B30");
  if (info.menuItemId === "vd-pick" || info.menuItemId === "vd-select") {
    const msg = info.menuItemId === "vd-pick" ? { vd: 1, t: "open", url } : { vd: 1, t: "select" };
    chrome.tabs.sendMessage(tab.id, msg).catch(() => flash("!", "#FF9500", tab.id));
    return;
  }
  const res = await vdSend(url, info.menuItemId === "vd-audio" ? "audio" : "video", tab.id);
  flash(res.ok ? "OK" : "!", res.ok ? "#34C759" : "#FF3B30", tab.id);
});

// Messages from the popup and from the overlay on web pages.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === "send") {
    vdSend(msg.url, msg.mode, msg.tabId).then((res) => { flash(res.ok ? "OK" : "!", res.ok ? "#34C759" : "#FF3B30"); sendResponse(res); });
    return true;
  }
  if (msg && msg.type === "connect") {
    connect(msg.tabId).then(sendResponse);
    return true;
  }
  if (!msg || !msg.vd) return false;
  const tabId = sender.tab ? sender.tab.id : null;
  fromPage(msg, tabId).then((resp) => { try { sendResponse(resp || null); } catch (e) { /* page went away */ } });
  return true;
});

// Popup "Connect": open the app if needed, then make sure this extension is allowed.
async function connect(tabId) {
  let app = await vdFindApp();
  if (!app) {
    if (tabId != null) await vdLaunchViaTab(tabId);
    app = await vdWaitForApp(30000);
    if (!app) return { ok: false, error: "Video Downloader did not open. Is it installed? Start it once from the Start menu." };
  }
  if (!app.paired) {
    const r = await vdCall(app, "GET", "/defaults", null, { pair: true, timeout: 130000 });
    if (!r.ok) return { ok: false, error: r.error };
    await chrome.storage.local.set({ vdDefaults: r.data });
  }
  return { ok: true };
}

async function fromPage(m, tabId) {
  if (m.t === "hello") {
    let d = (await chrome.storage.local.get("vdDefaults")).vdDefaults || null;
    const app = await vdFindApp();
    if (app && (app.paired || app.token)) {   // never asks for permission on page load
      const r = await vdCall(app, "GET", "/defaults", null, { timeout: 3000 });
      if (r.ok) { d = r.data; chrome.storage.local.set({ vdDefaults: d }); }
    }
    return d ? { vd: 1, t: "defaults", data: d, dark: d.ui ? d.ui.dark : undefined } : null;
  }
  if (m.t === "videos") {
    if (tabId != null) {
      chrome.action.setBadgeBackgroundColor({ color: "#0A84FF", tabId });
      chrome.action.setBadgeText({ text: m.count ? String(Math.min(m.count, 999)) : "", tabId });
    }
    return null;
  }
  if (m.t === "probe") {
    const app = await vdFindApp();
    if (!app) return { vd: 1, t: "probe", data: { url: m.url, ok: false, offline: true } };
    if (!app.paired && !app.token) return { vd: 1, t: "probe", data: { url: m.url, ok: false } };
    const r = await vdCall(app, "POST", "/probe", { url: m.url }, { timeout: 60000 });
    return { vd: 1, t: "probe", data: r.ok ? r.data : { url: m.url, ok: false } };
  }
  if (m.t === "add" || m.t === "addmany") return deliver(m, tabId);
  return null;
}

async function deliver(m, tabId) {
  let app = await vdFindApp();
  if (!app) {
    // The page opens the app itself (it still has the click that started this), then we wait for it.
    if (tabId != null) chrome.tabs.sendMessage(tabId, { vd: 1, t: "launch" }).catch(() => {});
    app = await vdWaitForApp(35000);
    if (!app) return { vd: 1, t: "toast", kind: "bad", text: "Video Downloader did not open. Start it once from the Start menu, then try again." };
  }
  const body = m.t === "add"
    ? { url: m.url, title: m.title, opts: m.opts, mode: m.opts && m.opts.kind === "Audio" ? "audio" : "video" }
    : { items: m.items, opts: m.opts };
  const r = await vdCall(app, "POST", m.t === "add" ? "/add" : "/addmany", body, { pair: true, timeout: 130000 });
  if (!r.ok) return { vd: 1, t: "toast", kind: "bad", text: r.error };
  return { vd: 1, t: "toast", kind: r.data.ok ? "" : "warn", text: r.data.message || (r.data.ok ? "Added to the queue" : "Not added") };
}
