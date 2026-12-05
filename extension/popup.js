let current = null;
const $ = (id) => document.getElementById(id);

function say(text, cls) { $("status").className = cls || "muted"; $("status").textContent = text; }

async function refresh() {
  const app = await vdFindApp();
  const dot = $("dot"), st = $("conn"), btn = $("connect");
  if (!app) {
    dot.className = "dot"; st.textContent = "The app is closed. Connect opens it - or just add a video, it opens by itself.";
    btn.textContent = "Connect"; btn.disabled = false;
  } else if (!app.paired) {
    dot.className = "dot wait"; st.textContent = "The app is running. Connect once to allow this extension.";
    btn.textContent = "Connect"; btn.disabled = false;
  } else {
    dot.className = "dot ok"; st.textContent = "Connected to Video Downloader.";
    btn.textContent = "Connected"; btn.disabled = true;
  }
  return app;
}

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  current = tab;
  $("title").textContent = (tab && tab.title) || "";
  $("url").textContent = ((tab && tab.url) || "").slice(0, 70);
  const cfg = await vdConfig();
  $("port").value = cfg.port; $("token").value = cfg.token;
  await refresh();
}

function pageOk() {
  if (current && /^https?:/i.test(current.url || "")) return true;
  say("This page cannot be downloaded.", "bad");
  return false;
}

function toPage(msg) {
  if (!pageOk()) return;
  chrome.tabs.sendMessage(current.id, msg).then(() => window.close())
    .catch(() => say("Reload this page once - the extension was added after it opened.", "bad"));
}

function send(mode) {
  if (!pageOk()) return;
  say("Sending... (the app opens if it is closed)");
  chrome.runtime.sendMessage({ type: "send", url: current.url, mode, tabId: current.id }, (res) => {
    if (!res) { say("No answer from the extension worker.", "bad"); return; }
    say(res.ok ? (res.message || "Added to the queue.") : res.error, res.ok ? "ok" : "bad");
    refresh();
  });
}

$("connect").onclick = () => {
  $("connect").disabled = true;
  $("connect").textContent = "Connecting...";
  say("If the browser asks to open Video Downloader, choose Open (tick 'Always allow' to skip this next time).");
  chrome.runtime.sendMessage({ type: "connect", tabId: current && current.id }, async (res) => {
    if (res && res.ok) say("Connected.", "ok"); else say((res && res.error) || "Could not connect.", "bad");
    await refresh();
  });
};
$("pick").onclick = () => toPage({ vd: 1, t: "open", url: current && current.url, title: current && current.title });
$("select").onclick = () => toPage({ vd: 1, t: "select" });
$("video").onclick = () => send("video");
$("audio").onclick = () => send("audio");
$("save").onclick = async () => {
  await chrome.storage.local.set({ port: Number($("port").value) || 38551, token: $("token").value.trim() });
  say("Saved.", "ok");
  init();
};
init();
