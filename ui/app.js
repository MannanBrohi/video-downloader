/* Video Downloader - main window logic. All real work happens in the engine (app.py); this page only draws
   what the engine reports and sends back what you click. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  // ------------------------------------------------------------------ talking to the engine
  const outbox = [];
  function api() { return window.pywebview && window.pywebview.api; }
  function post(msg) {
    const a = api();
    if (a && a.send) a.send(msg); else outbox.push(msg);
  }
  function cmd(name, args) { post({ t: "cmd", name, args: args || {} }); }
  function flush() {
    const a = api();
    if (!a || !a.send) return;
    while (outbox.length) a.send(outbox.shift());
  }
  let booted = false;
  function boot() {
    if (booted || !api()) return;
    booted = true;
    flush();
    post({ t: "booted" });
  }
  window.addEventListener("pywebviewready", boot);

  const S = { opts: {}, info: {}, items: [], history: [], browser: {}, view: "Queue", init: null, speed: [] };

  window.vd = {
    recv(msg) {
      try {
        if (msg.t === "init") onInit(msg.data);
        else if (msg.t === "state") onState(msg.data);
        else if (msg.t === "look") applyLook(msg.theme, msg.dark);
        else if (msg.t === "url") setUrl(msg.value, true);
        else if (msg.t === "toast") toast(msg.text);
        else if (msg.t === "backdrop") document.documentElement.classList.toggle("backdrop", !!msg.on);
        else if (msg.t === "settings") onSettings(msg.page, msg.open);
        else if (msg.t === "ask") askYesNo(msg.text, (yes) => cmd("answer", { id: msg.id, yes }));
        else if (msg.t === "playlist") openPlaylist(msg.title, msg.rows);
      } catch (e) { console.error(e); }
    },
    state: S,
  };

  // ------------------------------------------------------------------ look
  let palettes = {};
  let look = { theme: "glass", dark: true };
  function applyLook(theme, dark) {
    theme = theme || look.theme;
    dark = dark == null ? look.dark : !!dark;
    look = { theme, dark };
    const b = document.body;
    b.className = b.className.replace(/\bt-\w+/g, "").replace(/\bdark\b/g, "").trim();
    b.classList.add("t-" + theme);
    if (dark) b.classList.add("dark");
    const p = palettes[theme];
    if (p) {
      const vars = Object.assign({}, p.common, dark ? p.dark : p.light);
      const r = document.documentElement.style;
      for (const k in vars) r.setProperty(k, vars[k]);
    }
    requestAnimationFrame(() => { segs.forEach((s) => s.place()); drawGraph(); });
  }

  // ------------------------------------------------------------------ segmented controls (sliding thumb)
  const segs = [];
  function Seg(node, onPick) {
    const thumb = el("i", "thumb-s");
    node.appendChild(thumb);
    let values = [], cur = null;
    const self = {
      set(vals, value) {
        if (vals && vals.join("\u0001") !== values.join("\u0001")) {
          values = vals.slice();
          [...node.querySelectorAll("button")].forEach((b) => b.remove());
          values.forEach((v) => {
            const b = el("button", "", v);
            b.type = "button";
            b.addEventListener("click", () => { if (v !== cur) { self.value(v); onPick(v); } });
            node.appendChild(b);
          });
          cur = null;
        }
        self.value(value);
      },
      value(v) {
        if (v === cur) return;
        cur = v;
        [...node.querySelectorAll("button")].forEach((b) => b.classList.toggle("on", b.textContent === v));
        self.place();
      },
      place(snap) {
        const b = [...node.querySelectorAll("button")].find((x) => x.textContent === cur);
        if (!b || !node.offsetWidth) { thumb.style.opacity = b ? "1" : "0"; return; }
        thumb.style.opacity = "1";
        if (snap) thumb.style.transition = "none"; // follow a resize at once, no sliding behind
        thumb.style.width = b.offsetWidth + "px";
        thumb.style.transform = `translateX(${b.offsetLeft}px)`;
        if (snap) { void thumb.offsetWidth; thumb.style.transition = ""; }
      },
      get: () => cur,
    };
    self.node = node;
    self.ro = new ResizeObserver(() => self.place(true));
    self.ro.observe(node);
    segs.push(self);
    return self;
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => segs.forEach((s) => s.place(true)));

  function sw(node, onChange) {
    node.addEventListener("click", () => {
      const on = node.getAttribute("aria-checked") !== "true";
      node.setAttribute("aria-checked", on ? "true" : "false");
      onChange(on);
    });
    return { set: (on) => node.setAttribute("aria-checked", on ? "true" : "false") };
  }

  // ------------------------------------------------------------------ left side
  const segKind = Seg($("seg-kind"), (v) => { cmd("opt", { key: "kind", value: v }); S.opts.kind = v; renderOpts(); });
  const segQ = Seg($("seg-q"), (v) => cmd("opt", { key: "quality", value: v }));
  const segFmt = Seg($("seg-fmt"), (v) => { cmd("opt", { key: "format", value: v }); S.opts.format = v; renderOpts(); });
  const segPc = Seg($("seg-pc"), (v) => { cmd("opt", { key: "pcodec", value: v }); S.opts.pcodec = v; renderOpts(); });
  const segPar = Seg($("seg-par"), (v) => cmd("opt", { key: "parallel", value: v }));
  const segView = Seg($("seg-view"), (v) => { cmd("view", { value: v }); showView(v); });

  const url = $("url");
  let urlTyped = 0;
  url.addEventListener("input", () => { urlTyped = Date.now(); cmd("url", { value: url.value }); });
  url.addEventListener("keydown", (e) => { if (e.key === "Enter") { cmd("url", { value: url.value }); cmd("download"); } });
  url.addEventListener("paste", () => setTimeout(() => {
    cmd("url", { value: url.value });
    if (url.value.trim()) { busyFetch(true); cmd("fetch"); }
  }, 0));
  function setUrl(v, force) {
    if (v == null || v === url.value) return;
    if (!force && document.activeElement === url && Date.now() - urlTyped < 1500) return;
    url.value = v;
  }
  $("btn-paste").addEventListener("click", () => { busyFetch(true); cmd("paste"); cmd("fetch"); });
  $("btn-fetch").addEventListener("click", () => { cmd("url", { value: url.value }); busyFetch(true); cmd("fetch"); });
  $("btn-playlist").addEventListener("click", () => { cmd("url", { value: url.value }); cmd("playlist"); });
  $("btn-download").addEventListener("click", () => {
    const b = $("btn-download");
    b.animate([{ transform: "scale(1)" }, { transform: "scale(.97)" }, { transform: "scale(1)" }], { duration: 220 });
    cmd("url", { value: url.value });
    cmd("download");
  });
  $("btn-settings").addEventListener("click", () => { openSheet("settings"); cmd("settings"); });
  $("btn-folder").addEventListener("click", () => cmd("browse"));
  $("btn-open-folder").addEventListener("click", () => cmd("open_folder"));
  $("preset").addEventListener("change", (e) => cmd("preset", { value: e.target.value }));
  $("btn-preset-save").addEventListener("click", () => ask("Name for this preset (it also remembers the save folder):", "", (name) => cmd("preset_save", { value: name })));
  $("btn-preset-del").addEventListener("click", () => cmd("preset_delete"));

  const trimSw = sw($("sw-trim"), (on) => { S.opts.trim = on; sendTrim(); renderTrim(); });
  function sendTrim() { cmd("trim", { on: !!S.opts.trim, from: $("trim-from").value, to: $("trim-to").value }); }
  $("trim-from").addEventListener("change", sendTrim);
  $("trim-to").addEventListener("change", sendTrim);
  function renderTrim() { $("trim").classList.toggle("off", !S.opts.trim); }

  let fetchBusy = false;
  function busyFetch(on) {
    fetchBusy = on;
    $("btn-fetch").classList.toggle("busy", on);
    $("info").classList.toggle("loading", on);
  }

  function renderOpts() {
    const o = S.opts, init = S.init;
    if (!init) return;
    segKind.set(["Video", "Audio"], o.kind);
    const video = o.kind !== "Audio";
    $("q-label").textContent = video ? "Quality" : "Audio";
    segQ.set(video ? init.video_q : init.audio_q, video ? o.vq : o.aq);
    $("row-fmt").classList.toggle("gone", !video);
    segFmt.set(init.formats, o.format);
    const prem = video && o.format === "Premiere";
    $("row-pc").classList.toggle("gone", !prem);
    segPc.set(init.pcodecs, o.pcodec);
    $("pc-note").classList.toggle("gone", !prem);
    $("pc-note").textContent = (init.notes || {})[o.pcodec] || "";
    segPar.set(init.parallel, o.parallel);
    trimSw.set(!!o.trim);
    renderTrim();
    $("btn-folder").textContent = o.folder || "Choose folder";
    $("btn-folder").title = "Change the download folder";
    const sel = $("preset");
    const names = o.presets || ["Custom"];
    if ([...sel.options].map((x) => x.value).join("\u0001") !== names.join("\u0001")) {
      sel.textContent = "";
      names.forEach((n) => sel.appendChild(new Option(n, n)));
    }
    sel.value = o.preset || "Custom";
    $("btn-preset-del").disabled = !o.preset || o.preset === "Custom";
    autoSw.set(o.queue_auto !== false);
    renderStartQ();
  }

  function renderInfo() {
    const i = S.info;
    const t = $("info-title");
    if (t.textContent !== i.title) {
      t.textContent = i.title || "Nothing loaded yet";
      t.classList.remove("fade-in"); void t.offsetWidth; t.classList.add("fade-in");
    }
    $("info-meta").textContent = i.meta || "";
    $("info-badge").textContent = i.badge || "";
    const th = $("thumb");
    const want = i.thumb ? `url("${String(i.thumb).replace(/"/g, "%22")}")` : "";
    if (th.dataset.src !== (i.thumb || "")) {
      th.dataset.src = i.thumb || "";
      th.style.backgroundImage = want;
      th.classList.toggle("has", !!want);
    }
    if (fetchBusy !== !!i.busy) busyFetch(!!i.busy);
  }

  let statusText = "";
  function renderStatus(st) {
    const s = $("status");
    s.className = "status " + (st.kind || "");
    if (st.text !== statusText) {
      statusText = st.text;
      s.textContent = st.text || " ";
      s.classList.remove("flash"); void s.offsetWidth; s.classList.add("flash");
    }
  }

  // ------------------------------------------------------------------ divider
  (function divider() {
    const sp = $("split");
    let x0 = 0, w0 = 0, raf = 0, w = 0;
    const min = 420;
    function maxW() { return Math.max(min, window.innerWidth - 540); }
    sp.addEventListener("pointerdown", (e) => {
      sp.setPointerCapture(e.pointerId);
      x0 = e.clientX; w0 = $("left").getBoundingClientRect().width; w = w0;
      document.body.classList.add("dragging");
    });
    sp.addEventListener("pointermove", (e) => {
      if (!document.body.classList.contains("dragging")) return;
      w = Math.max(min, Math.min(maxW(), w0 + e.clientX - x0));
      if (!raf) raf = requestAnimationFrame(() => { raf = 0; document.documentElement.style.setProperty("--left", w + "px"); });
    });
    const end = () => {
      if (!document.body.classList.contains("dragging")) return;
      document.body.classList.remove("dragging");
      cmd("left_width", { value: Math.round(w) });
    };
    sp.addEventListener("pointerup", end);
    sp.addEventListener("pointercancel", end);
    sp.addEventListener("dblclick", () => {
      document.documentElement.style.setProperty("--left", "560px");
      cmd("left_width", { value: 560 });
    });
  })();

  // ------------------------------------------------------------------ views
  function showView(v) {
    S.view = v;
    segView.value(v);
    document.querySelectorAll(".view").forEach((n) => n.classList.toggle("on", n.dataset.view === v));
    document.querySelectorAll(".actions").forEach((n) => n.classList.toggle("on", n.dataset.view === v));
    setWide(v === "Browser" && !!(S.browser.wide || S.browser.full));
    if (v === "Queue") requestAnimationFrame(drawGraph);
    if (v === "History") renderHistory(true);
    reportHost();
  }

  // ------------------------------------------------------------------ queue
  const autoSw = sw($("sw-auto"), (on) => { S.opts.queue_auto = on; cmd("queue_auto", { value: on }); renderStartQ(); });
  $("btn-startq").addEventListener("click", () => cmd("queue_go"));
  $("btn-pause-all").addEventListener("click", () => cmd("pause_all"));
  $("btn-start-all").addEventListener("click", () => cmd("start_all"));
  $("btn-clear-done").addEventListener("click", () => cmd("clear_done"));
  function renderStartQ() {
    const b = $("btn-startq");
    const manual = S.opts.queue_auto === false;
    b.classList.toggle("gone", !manual);
    b.classList.toggle("held", !!S.queue_go);
    b.textContent = S.queue_go ? "Hold queue" : "Start queue";
  }

  const rows = new Map();
  const ACT = { running: "Pause", queued: "Pause", paused: "Resume", error: "Retry", done: "Show" };
  function renderItems() {
    const list = $("qlist");
    const seen = new Set();
    S.items.forEach((it, idx) => {
      seen.add(it.id);
      let r = rows.get(it.id);
      if (!r) {
        r = { n: el("div", "item"), t: el("div", "t"), a: el("button", "a"), x: el("button", "a x", "✕"),
              b: el("div", "bar2"), i: el("i"), s: el("div", "s") };
        r.b.appendChild(r.i);
        r.n.append(r.t, r.a, r.x, r.b, r.s);
        r.a.addEventListener("click", () => cmd("item", { id: it.id, action: "toggle" }));
        r.x.title = "Remove";
        r.x.addEventListener("click", () => {
          r.n.classList.add("leaving");
          cmd("item", { id: it.id, action: "remove" });
        });
        rows.set(it.id, r);
      }
      if (r.n.parentNode !== list || list.children[idx] !== r.n) list.insertBefore(r.n, list.children[idx] || null);
      if (r.state !== it.state) {
        r.n.className = "item " + it.state;
        r.state = it.state;
        r.a.textContent = ACT[it.state] || "";
      }
      if (r.title !== it.title) { r.t.textContent = r.title = it.title; r.t.title = it.url || ""; }
      if (r.text !== it.text) r.s.textContent = r.text = it.text;
      const f = it.state === "done" ? 1 : Math.max(0, Math.min(1, it.frac || 0));
      if (r.frac !== f) {
        if (r.frac != null && f < r.frac) r.i.style.transition = "none"; // a restart jumps back, no slide
        r.i.style.transform = `scaleX(${f})`;
        if (r.i.style.transition === "none") { void r.i.offsetWidth; r.i.style.transition = ""; }
        r.frac = f;
      }
    });
    for (const [id, r] of rows) {
      if (!seen.has(id)) {
        rows.delete(id);
        r.n.classList.add("leaving");
        setTimeout(() => r.n.remove(), 230);
      }
    }
    $("qempty").classList.toggle("on", !S.items.length);
  }

  // speed graph (smooth, drawn on the GPU canvas)
  const human = (n) => {
    n = +n || 0;
    const u = ["B", "KB", "MB", "GB"];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(n < 10 ? 1 : 0) : Math.round(n)) + " " + u[i];
  };
  function drawGraph() {
    if (S.view !== "Queue") return;
    const c = $("graph"), dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const d = S.speed.length ? S.speed : [0, 0];
    const peak = Math.max(Math.max(...d), 1 << 20);
    const pts = d.map((v, i) => [i * (w / (d.length - 1)), h - 4 - (v / peak) * (h - 24)]);
    const cs = getComputedStyle(document.documentElement);
    g.beginPath();
    g.moveTo(0, h);
    pts.forEach(([x, y], i) => {
      if (!i) g.lineTo(x, y);
      else { const [px, py] = pts[i - 1]; const mx = (px + x) / 2; g.bezierCurveTo(mx, py, mx, y, x, y); }
    });
    g.lineTo(w, h);
    g.closePath();
    g.fillStyle = cs.getPropertyValue("--graph-fill").trim() || "#10294A";
    g.fill();
    g.beginPath();
    pts.forEach(([x, y], i) => {
      if (!i) g.moveTo(x, y);
      else { const [px, py] = pts[i - 1]; const mx = (px + x) / 2; g.bezierCurveTo(mx, py, mx, y, x, y); }
    });
    g.strokeStyle = cs.getPropertyValue("--graph-line").trim() || "#0A84FF";
    g.lineWidth = 2;
    g.stroke();
    $("graph-label").textContent = `${human(d[d.length - 1])}/s now     peak ${human(Math.max(...d))}/s   (last minute)`;
  }
  new ResizeObserver(() => drawGraph()).observe($("graph"));

  // ------------------------------------------------------------------ history
  let histSig = "";
  $("btn-clear-hist").addEventListener("click", () => cmd("clear_history"));
  $("hist-filter").addEventListener("input", () => renderHistory(true));
  function renderHistory(force) {
    if (S.view !== "History" && !force) return;
    const q = $("hist-filter").value.trim().toLowerCase();
    const list = q ? S.history.filter((e) => (e.title || "").toLowerCase().includes(q)) : S.history;
    const sig = q + "\u0001" + JSON.stringify(list);
    if (sig === histSig) return;
    histSig = sig;
    const box = $("hlist");
    const frag = document.createDocumentFragment();
    list.forEach((e) => {
      const r = el("div", "hrow" + (e.gone ? " gone" : ""));
      const t = el("div", "t", e.title || "Untitled");
      const play = el("button", "a", "Play");
      const show = el("button", "a m", "Show");
      play.disabled = show.disabled = !e.path;
      play.addEventListener("click", () => cmd("play", { value: e.path }));
      show.addEventListener("click", () => cmd("show_file", { value: e.path }));
      r.append(t, play, show, el("div", "s", (e.sub || "") + (e.gone ? "   -   file moved or deleted" : "")));
      frag.appendChild(r);
    });
    box.textContent = "";
    box.appendChild(frag);
    $("hempty").classList.toggle("on", !list.length);
  }

  // ------------------------------------------------------------------ browser
  const addr = $("br-addr");
  addr.addEventListener("keydown", (e) => { if (e.key === "Enter") { cmd("browser", { action: "go", value: addr.value }); addr.blur(); } });
  addr.addEventListener("focus", () => addr.select());
  $("br-back").addEventListener("click", () => cmd("browser", { action: "back" }));
  $("br-fwd").addEventListener("click", () => cmd("browser", { action: "forward" }));
  $("br-reload").addEventListener("click", () => cmd("browser", { action: "reload" }));
  $("br-home").addEventListener("click", () => cmd("browser", { action: "home" }));
  $("br-pick").addEventListener("click", () => cmd("browser", { action: "pick" }));
  $("br-select").addEventListener("click", () => cmd("browser", { action: "select" }));
  $("br-note-btn").addEventListener("click", () => cmd("browser", { action: "note" }));
  $("btn-wide").addEventListener("click", () => {
    S.browser.wide = !S.browser.wide;
    cmd("wide", { value: S.browser.wide });
    renderBrowser();
  });
  let popOpen = false;
  function setPop(on) {
    popOpen = on;
    $("vids-pop").classList.toggle("on", on);
    peekSync();
    if (on) renderVids();
  }
  $("br-vids").addEventListener("click", () => setPop(!popOpen));
  $("vids-close").addEventListener("click", () => setPop(false));
  $("vids-all").addEventListener("click", () => {
    cmd("browser", { action: "add_all", items: S.browser.videos || [] });
    setPop(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!$("ask").hidden) return;
      if (!$("settings").hidden) { closeSheet("settings"); return; }
      if (!$("pl").hidden) { closeSheet("pl"); cmd("playlist_close"); return; }
      if (popOpen) setPop(false);
    }
    if (e.key === "," && e.ctrlKey) { e.preventDefault(); openSheet("settings"); cmd("settings"); }
  });
  function renderVids() {
    const list = $("vids-list");
    const v = S.browser.videos || [];
    $("vids-count").textContent = v.length ? `${v.length} video${v.length === 1 ? "" : "s"} on this page` : "No videos found on this page";
    list.textContent = "";
    v.forEach((x) => {
      const r = el("div", "vid");
      const b = el("button", "btn ghost small", "Add");
      b.addEventListener("click", () => { cmd("browser", { action: "add", url: x.url, title: x.title }); b.textContent = "Added"; b.disabled = true; });
      r.append(el("span", "", x.title || x.url), b);
      list.appendChild(r);
    });
    $("vids-all").disabled = !v.length;
  }
  function renderBrowser() {
    const b = S.browser;
    $("br-back").disabled = !b.back;
    $("br-fwd").disabled = !b.fwd;
    if (document.activeElement !== addr) addr.value = b.url && !/^file:/i.test(b.url) ? b.url : "";
    $("br-pick").disabled = !b.page;
    const n = b.count || 0;
    $("br-vids").textContent = n ? `${n} video${n === 1 ? "" : "s"} ▾` : "Videos ▾";
    $("btn-wide").textContent = b.wide ? "Normal view" : "Wide view";
    const note = $("br-note");
    if (b.note) {
      $("br-note-title").textContent = b.note[0];
      $("br-note-text").textContent = b.note[1] || "";
      $("br-note-btn").textContent = b.note[2] || "";
      $("br-note-btn").hidden = !b.note[2];
    }
    note.classList.toggle("on", !!b.note || !b.ready);
    if (!b.note && !b.ready) { $("br-note-title").textContent = "Starting the browser..."; $("br-note-text").textContent = "Your sign-ins are kept between sessions."; $("br-note-btn").hidden = true; }
    if (popOpen) renderVids();
    const wide = S.view === "Browser" && !!(b.wide || b.full);
    setWide(wide);
    reportHost();
  }

  let wideT = 0;
  function setWide(on) {
    const b = document.body;
    if (b.classList.contains("wide") === on) return;
    b.classList.add("wide-anim"); // only this change slides; window resizes and drags follow at once
    b.classList.toggle("wide", on);
    clearTimeout(wideT);
    wideT = setTimeout(() => b.classList.remove("wide-anim"), 320);
  }

  // Tell the engine where the native browser should sit (physical pixels), once per frame at most.
  let hostRaf = 0, hostSent = "";
  function reportHost() {
    if (hostRaf) return;
    hostRaf = requestAnimationFrame(() => {
      hostRaf = 0;
      const h = $("br-host");
      if (S.view !== "Browser" || !h.offsetWidth) return;
      const r = h.getBoundingClientRect(), d = window.devicePixelRatio || 1;
      const rect = { x: Math.round(r.left * d), y: Math.round(r.top * d), w: Math.round(r.width * d), h: Math.round(r.height * d) };
      const sig = JSON.stringify(rect);
      if (sig === hostSent) return;
      hostSent = sig;
      cmd("browser_rect", rect);
    });
  }
  new ResizeObserver(reportHost).observe($("br-host"));
  window.addEventListener("resize", () => { reportHost(); sizeSoon(); });
  document.getElementById("left").addEventListener("transitionend", reportHost);
  document.getElementById("left").addEventListener("transitionrun", () => {
    // follow the left side while it slides (wide view)
    const t0 = performance.now();
    (function loop(now) { hostSent = ""; reportHost(); if (now - t0 < 320) requestAnimationFrame(loop); })(t0);
  });
  let sizeT = 0;
  function sizeSoon() {
    clearTimeout(sizeT);
    sizeT = setTimeout(() => cmd("size", { w: window.outerWidth, h: window.outerHeight }), 600);
  }

  // ------------------------------------------------------------------ log, modal, toast
  $("log-toggle").addEventListener("click", () => {
    const w = $("log-wrap");
    w.classList.toggle("open");
    $("log-toggle").textContent = w.classList.contains("open") ? "Hide details" : "Details";
    reportHost();
    setTimeout(reportHost, 300);
  });
  function addLog(lines) {
    const log = $("log");
    const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
    log.textContent += lines.join("\n") + "\n";
    if (log.textContent.length > 60000) log.textContent = log.textContent.slice(-40000);
    if (stick) log.scrollTop = log.scrollHeight;
  }
  function ask(title, value, done) {
    const m = $("modal");
    $("modal-title").textContent = title;
    const inp = $("modal-input");
    inp.value = value || "";
    m.hidden = false;
    peekSync();
    setTimeout(() => inp.focus(), 30);
    const close = (ok) => {
      m.hidden = true;
      peekSync();
      $("modal-ok").onclick = $("modal-cancel").onclick = inp.onkeydown = null;
      if (ok && inp.value.trim()) done(inp.value.trim());
    };
    $("modal-ok").onclick = () => close(true);
    $("modal-cancel").onclick = () => close(false);
    inp.onkeydown = (e) => { if (e.key === "Enter") close(true); if (e.key === "Escape") close(false); };
  }
  let toastT = 0;
  function toast(text) {
    const t = $("toast");
    t.textContent = text;
    t.classList.add("on");
    clearTimeout(toastT);
    toastT = setTimeout(() => t.classList.remove("on"), 2600);
  }

  // ------------------------------------------------------------------ sheets (Settings, playlist), questions
  // The native built-in browser sits above the page, so it is hidden while a sheet or question is open.
  function overlaysOpen() { return !$("settings").hidden || !$("pl").hidden || !$("ask").hidden || !$("modal").hidden; }
  function peekSync() { cmd("browser", { action: "peek", on: overlaysOpen() || popOpen }); }
  function openSheet(id) { if ($(id).hidden) { $(id).hidden = false; peekSync(); } }
  function closeSheet(id) { if (!$(id).hidden) { $(id).hidden = true; peekSync(); } }

  function askYesNo(text, done) {
    const m = $("ask");
    $("ask-text").textContent = text;
    m.hidden = false;
    peekSync();
    const close = (yes) => {
      m.hidden = true;
      $("ask-yes").onclick = $("ask-no").onclick = null;
      document.removeEventListener("keydown", key, true);
      peekSync();
      done(yes);
    };
    const key = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(false); }
      if (e.key === "Enter") { e.stopPropagation(); close(true); }
    };
    document.addEventListener("keydown", key, true);
    $("ask-yes").onclick = () => close(true);
    $("ask-no").onclick = () => close(false);
    setTimeout(() => $("ask-yes").focus(), 30);
  }

  // Settings: the engine sends each page as data (sections, cards, rows, controls)
  let setPage = "";
  $("set-close").addEventListener("click", () => closeSheet("settings"));
  $("settings").addEventListener("mousedown", (e) => { if (e.target.id === "settings") closeSheet("settings"); });
  function onSettings(page, open) {
    if (open) openSheet("settings");
    const tabs = $("set-tabs");
    if (tabs.childElementCount !== page.tabs.length) {
      tabs.textContent = "";
      page.tabs.forEach((n) => {
        const b = el("button", "", n);
        b.addEventListener("click", () => { if (n !== setPage) cmd("settings_page", { value: n }); });
        tabs.appendChild(b);
      });
    }
    [...tabs.children].forEach((b) => b.classList.toggle("on", b.textContent === page.name));
    const body = $("set-body");
    const keep = page.name === setPage ? body.scrollTop : 0;
    const focusId = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.cid : null;
    setPage = page.name;
    body.textContent = "";
    for (let i = segs.length - 1; i >= 0; i--) {  // forget the controls of the page being replaced
      if (!segs[i].node.isConnected) { segs[i].ro.disconnect(); segs.splice(i, 1); }
    }
    const frag = document.createDocumentFragment();
    frag.appendChild(el("h2", "", page.name));
    page.blocks.forEach((b) => {
      if (b.t === "section") { frag.appendChild(el("div", "set-sec", b.title)); return; }
      const card = el("div", "set-card" + (b.footer ? " has-foot" : ""));
      b.rows.forEach((r) => {
        const row = el("div", "set-row");
        const txt = el("div", "txt");
        txt.appendChild(el("div", "lab", r.label));
        if (r.desc) txt.appendChild(el("div", "desc", r.desc));
        const ctl = el("div", "ctl");
        r.controls.forEach((c) => ctl.appendChild(control(c)));
        row.append(txt, ctl);
        card.appendChild(row);
      });
      frag.appendChild(card);
      if (b.footer) frag.appendChild(el("div", "set-foot", b.footer));
    });
    body.appendChild(frag);
    body.scrollTop = keep;
    requestAnimationFrame(() => {
      segs.forEach((x) => x.place(true));
      if (focusId) { const f = body.querySelector(`[data-cid="${focusId}"]`); if (f && f.tagName === "INPUT") f.focus(); }
    });
  }
  function control(c) {
    const send = (value) => cmd("settings_ctl", { id: c.id, value });
    if (c.k === "seg") {
      const n = el("div", "seg");
      const sg = Seg(n, send);
      setTimeout(() => sg.set(c.values, c.value), 0);
      return n;
    }
    if (c.k === "menu") {
      const n = el("select", "field");
      n.style.width = Math.max(90, Math.min(c.width || 170, 240)) + "px";
      c.values.forEach((v) => n.appendChild(new Option(v, v)));
      n.value = c.value;
      n.addEventListener("change", () => send(n.value));
      return n;
    }
    if (c.k === "switch") {
      const n = el("button", "switch");
      n.setAttribute("role", "switch");
      n.appendChild(el("i"));
      sw(n, send).set(!!c.value);
      return n;
    }
    if (c.k === "entry") {
      const n = el("input", "field small");
      n.dataset.cid = c.id;
      n.value = c.value || "";
      n.placeholder = c.ph || "";
      n.spellcheck = false;
      n.style.width = Math.max(70, Math.min(c.width || 200, 280)) + "px";
      if (c.time) n.style.textAlign = "center";
      let last = n.value;
      const save = () => { if (n.value !== last) { last = n.value; send(n.value); } };
      n.addEventListener("change", save);
      n.addEventListener("keydown", (e) => { if (e.key === "Enter") { save(); n.blur(); } });
      return n;
    }
    if (c.k === "folder") {
      const n = el("button", "btn ghost small", (c.value || "Choose...") + "   ›");
      n.addEventListener("click", () => send(true));
      return n;
    }
    if (c.k === "button") {
      const n = el("button", "btn ghost small" + (c.bad ? " bad" : ""), c.text);
      n.addEventListener("click", () => send(true));
      return n;
    }
    return el("div", "val" + (c.small ? " small" : ""), c.value || "");
  }

  // Playlist picker
  let pl = { rows: [], on: [] };
  function openPlaylist(title, rows) {
    pl = { rows, on: rows.map((r) => !r.done) };
    $("pl-title").textContent = title || "Playlist";
    $("pl-search").value = "";
    renderPl();
    openSheet("pl");
    setTimeout(() => $("pl-search").focus(), 50);
  }
  const fmtDur = (s) => {
    s = Math.round(+s || 0);
    if (!s) return "";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0");
  };
  function plVisible() {
    const q = $("pl-search").value.trim().toLowerCase();
    return pl.rows.map((r, i) => i).filter((i) => !q || String(pl.rows[i].title).toLowerCase().includes(q));
  }
  function plCount() {
    const n = pl.on.filter(Boolean).length;
    $("pl-sub").textContent = `${pl.rows.length} videos   -   ${n} selected`;
    $("pl-add").textContent = n ? `Add ${n} to queue` : "Select videos";
    $("pl-add").disabled = !n;
  }
  function renderPl() {
    const list = $("pl-list");
    const frag = document.createDocumentFragment();
    plVisible().forEach((i) => {
      const r = pl.rows[i];
      const row = el("div", "pl-row" + (pl.on[i] ? " on" : "") + (r.done ? " done" : ""));
      row.append(el("span", "box"), el("span", "n", r.n != null ? r.n + "." : ""),
                 el("span", "t", r.title + (r.done ? "   (already downloaded)" : "")), el("span", "d", fmtDur(r.dur)));
      row.addEventListener("click", () => { pl.on[i] = !pl.on[i]; row.classList.toggle("on", pl.on[i]); plCount(); });
      frag.appendChild(row);
    });
    list.textContent = "";
    list.appendChild(frag);
    plCount();
  }
  $("pl-search").addEventListener("input", renderPl);
  $("pl-all").addEventListener("click", () => { plVisible().forEach((i) => (pl.on[i] = true)); renderPl(); });
  $("pl-none").addEventListener("click", () => { plVisible().forEach((i) => (pl.on[i] = false)); renderPl(); });
  $("pl-cancel").addEventListener("click", () => { closeSheet("pl"); cmd("playlist_close"); });
  $("pl-add").addEventListener("click", () => {
    cmd("playlist_add", { rows: pl.on.map((v, i) => (v ? i : -1)).filter((i) => i >= 0) });
    closeSheet("pl");
  });

  // ------------------------------------------------------------------ incoming state
  function onInit(d) {
    S.init = d;
    palettes = d.palettes || {};
    applyLook(d.theme, look.dark);
    document.documentElement.style.setProperty("--left", (d.left || 560) + "px");
    segView.set(["Queue", "History", "Browser"], S.view);
    renderOpts();
  }
  function onState(d) {
    if (d.look) applyLook(d.look.theme, d.look.dark);
    if (d.opts) { S.opts = d.opts; renderOpts(); }
    if ("queue_go" in d) { S.queue_go = d.queue_go; renderStartQ(); }
    if (d.info) { S.info = d.info; renderInfo(); }
    if (d.status) renderStatus(d.status);
    if ("footer" in d) $("footer").textContent = d.footer || "";
    if ("pl_busy" in d) { const b = $("btn-playlist"); b.classList.toggle("busy", !!d.pl_busy); b.disabled = !!d.pl_busy; }
    if ("header" in d) $("hstat").textContent = d.header || "";
    if (d.items) { S.items = d.items; renderItems(); }
    if (d.speed) { S.speed = d.speed; drawGraph(); }
    if (d.history) { S.history = d.history; renderHistory(); }
    if (d.browser) { S.browser = Object.assign(S.browser, d.browser); renderBrowser(); }
    if (d.view && d.view !== S.view) showView(d.view);
    if (d.log && d.log.length) addLog(d.log);
    if ("url" in d) setUrl(d.url);
    if (document.body.classList.contains("booting")) {
      requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.remove("booting")));
    }
  }

  showView("Queue");
  if (api()) boot();
})();
