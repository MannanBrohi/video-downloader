// Video Downloader - page overlay, shared by the app's built-in browser and the browser extension.
// Finds video links on the page, shows a download button when you hover one, opens a download picker
// (five styles: Ring, Bottom sheet, Fan arc, Dock bar, Popover card) and a selection mode that collects
// many videos into a floating list with one set of options. Never uses innerHTML (YouTube enforces Trusted Types).
(() => {
  "use strict";
  if (window.top !== window || window.__vdOverlayLoaded) return;
  try { Object.defineProperty(window, "__vdOverlayLoaded", { value: true }); } catch (e) { return; }

  // ------------------------------------------------------------------ where we run: app browser or extension
  const WV = window.chrome && window.chrome.webview;            // the app's built-in browser (WebView2)
  let EXT = null;                                              // a browser extension content script
  try { if (!WV && typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.id) EXT = chrome.runtime; } catch (e) { /* none */ }
  if (!WV && !EXT) return;

  const TOKEN = "__VD_TOKEN__";
  let THEME = "__VD_THEME__";
  if (String(THEME).startsWith("__")) THEME = "glass";
  let DARK = "__VD_DARK__";
  if (typeof DARK !== "boolean") DARK = !!(window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches);
  let HOVER = "__VD_HOVER__";
  if (typeof HOVER !== "boolean") HOVER = true;
  let STYLE = "__VD_STYLE__";
  if (String(STYLE).startsWith("__")) STYLE = "Ring";

  // Keep our own references before any page script can replace them.
  const stringify = JSON.stringify, parse = JSON.parse;
  const attachShadow = Element.prototype.attachShadow;
  const mkEl = Document.prototype.createElement;
  const mkNS = Document.prototype.createElementNS;
  const SVGNS = "http://www.w3.org/2000/svg";
  const postRaw = WV ? WV.postMessage.bind(WV) : null;
  const onHostMessage = WV ? WV.addEventListener.bind(WV) : null;

  function send(t, extra) {
    const msg = Object.assign({ t }, extra || {});
    if (WV) {
      try { postRaw("VD1:" + stringify(Object.assign({ k: TOKEN }, msg))); } catch (e) { /* ignore */ }
      return;
    }
    try {
      EXT.sendMessage(Object.assign({ vd: 1 }, msg), (resp) => {
        void (chrome.runtime && chrome.runtime.lastError);
        if (resp) receive(resp);
      });
    } catch (e) {
      if (t === "add" || t === "addmany") toast("The extension was updated - reload this page.", "warn");
    }
  }

  // ------------------------------------------------------------------ download options
  const VIDEO_Q = ["Best", "8K", "4K", "1440p", "1080p", "720p", "480p"];
  const Q_PX = { "8K": 4320, "4K": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480 };
  const AUDIO_Q = ["MP3", "M4A", "WAV", "FLAC"];
  const FORMATS = ["MP4", "MKV", "Premiere"];
  const PCODECS = ["H.264", "HEVC", "ProRes"];
  const EXTRAS = [["subs", "Subtitles"], ["embed", "Embed info"], ["save_thumb", "Thumbnail"], ["sponsorblock", "No sponsors"]];
  const OPT_KEYS = ["kind", "vq", "aq", "format", "pcodec", "subs", "embed", "save_thumb", "sponsorblock"];
  const STYLES = ["Ring", "Bottom sheet", "Fan arc", "Dock bar", "Popover card"];
  let defaults = { kind: "Video", vq: "Best", aq: "MP3", format: "MP4", pcodec: "H.264",
                   subs: false, embed: false, save_thumb: false, sponsorblock: false };
  const pickOpts = (st) => { const o = {}; for (const k of OPT_KEYS) o[k] = st[k]; return o; };

  function cats(st) { return st.kind === "Video" ? ["Type", "Quality", "Format", "Extras"] : ["Type", "Audio", "Extras"]; }
  function catValue(cat, st) {
    if (cat === "Type") return st.kind;
    if (cat === "Quality") return st.vq;
    if (cat === "Audio") return st.aq;
    if (cat === "Format") return st.format === "Premiere" ? "Premiere " + st.pcodec : st.format;
    const n = EXTRAS.filter(([k]) => st[k]).length;
    return n ? n + " on" : "None";
  }
  function optionsFor(cat, st, pr) {
    if (cat === "Type") return ["Video", "Audio"].map((k) => ({ v: k, sel: st.kind === k, act: () => { st.kind = k; } }));
    if (cat === "Quality") return VIDEO_Q.map((q) => ({
      v: q, sel: st.vq === q, na: !!(pr && pr.max && Q_PX[q] && pr.max < Q_PX[q] * 0.9), act: () => { st.vq = q; } }));
    if (cat === "Audio") return AUDIO_Q.map((q) => ({ v: q, sel: st.aq === q, act: () => { st.aq = q; } }));
    if (cat === "Format") {
      const list = FORMATS.map((f) => ({ v: f, sel: st.format === f, act: () => { st.format = f; } }));
      if (st.format === "Premiere") PCODECS.forEach((c) => list.push({ v: c, sub: true, sel: st.pcodec === c, act: () => { st.pcodec = c; } }));
      return list;
    }
    return EXTRAS.map(([k, label]) => ({ v: label, check: true, sel: !!st[k], act: () => { st[k] = !st[k]; } }));
  }
  function summary(st) {
    if (st.kind === "Audio") return `Audio  ·  ${st.aq}`;
    const f = st.format === "Premiere" ? `Premiere ${st.pcodec}` : st.format;
    const extras = EXTRAS.filter(([k]) => st[k]).length;
    return `${st.vq}  ·  ${f}${extras ? `  ·  +${extras}` : ""}`;
  }
  function probeNote(pr) {
    if (!pr) return "Checking available qualities...";
    if (pr.offline) return "Video Downloader opens when you add";
    if (!pr.ok) return pr.playlist ? "Playlist - you pick the videos in the app" : "Could not check - you can still add it";
    const bits = [];
    if (pr.max) bits.push(`Up to ${pr.maxLabel}`);
    if (pr.duration) bits.push(pr.duration);
    if (pr.live) bits.push("LIVE");
    return bits.join("  ·  ");
  }

  // ------------------------------------------------------------------ which links are videos
  const RULES = [
    /^https?:\/\/(www\.|m\.|music\.)?youtube\.com\/(watch\?(.*&)?v=[\w-]{11}|shorts\/[\w-]{11}|live\/[\w-]{11}|playlist\?list=)/i,
    /^https?:\/\/youtu\.be\/[\w-]{11}/i,
    /^https?:\/\/(www\.|player\.)?vimeo\.com\/(video\/)?\d+/i,
    /^https?:\/\/(www\.|m\.)?tiktok\.com\/@[^/]+\/video\/\d+/i,
    /^https?:\/\/(www\.)?instagram\.com\/(reels?|p|tv)\/[\w-]+/i,
    /^https?:\/\/(www\.|mobile\.)?(twitter|x)\.com\/[^/]+\/status\/\d+/i,
    /^https?:\/\/(www\.|m\.|web\.)?facebook\.com\/(.+\/videos\/|watch\/?\?v=|reel\/|share\/[vr]\/)/i,
    /^https?:\/\/fb\.watch\//i,
    /^https?:\/\/(www\.)?twitch\.tv\/(videos\/\d+|[^/]+\/clip\/)/i,
    /^https?:\/\/clips\.twitch\.tv\/[\w-]+/i,
    /^https?:\/\/(www\.)?dailymotion\.com\/video\//i,
    /^https?:\/\/dai\.ly\//i,
    /^https?:\/\/(www\.|old\.|new\.)?reddit\.com\/r\/[^/]+\/comments\//i,
    /^https?:\/\/(www\.|m\.)?bilibili\.com\/video\//i,
    /^https?:\/\/(www\.)?rumble\.com\/v[\w-]+/i,
    /^https?:\/\/(www\.)?streamable\.com\/\w+/i,
    /^https?:\/\/(www\.)?soundcloud\.com\/[^/?#]+\/(?!sets$|likes$|followers$|following$|tracks$|albums$|reposts$|popular-tracks$)[^/?#]+\/?$/i,
    /^https?:\/\/[^?#]+\.(mp4|webm|mkv|mov|m4v|m3u8|mp3|m4a|flac|wav|ogg)(\?|#|$)/i,
  ];
  const isVideoUrl = (u) => typeof u === "string" && /^https?:/i.test(u) && RULES.some((r) => r.test(u));
  const keyOf = (u) => {
    const m = /(?:[?&]v=|youtu\.be\/|\/shorts\/|\/live\/)([\w-]{11})/.exec(u);
    return m ? "yt:" + m[1] : u.split("#")[0].replace(/[?&](si|feature|pp|t|utm_[a-z]+)=[^&]*/g, "");
  };
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();

  function titleOf(a) {
    let t = a.getAttribute("title") || a.getAttribute("aria-label") || "";
    if (!t) {
      const box = a.closest("ytd-rich-item-renderer,ytd-video-renderer,ytd-compact-video-renderer,ytd-grid-video-renderer,ytd-playlist-video-renderer,ytd-reel-item-renderer,article,li");
      const v = box && box.querySelector("#video-title,#video-title-link,h3,[title]");
      if (v) t = v.getAttribute("title") || v.textContent;
    }
    if (!t) t = a.textContent;
    if (!clean(t)) { const img = a.querySelector("img[alt]"); if (img) t = img.alt; }
    return clean(t).slice(0, 160);
  }

  const pageIsVideo = () => isVideoUrl(location.href);

  function targetFrom(node) {
    for (let n = node, i = 0; n && i < 14; n = n.parentElement, i++) {
      if (n === host) return null;
      if (n.tagName === "A" && n.href && isVideoUrl(n.href)) return { el: n, url: n.href, title: titleOf(n) };
      if (n.tagName === "VIDEO") {
        // A preview playing over a thumbnail usually sits inside (or next to) a link to the video.
        for (let p = n.parentElement, j = 0; p && j < 10; p = p.parentElement, j++) {
          if (p.tagName === "A" && p.href && isVideoUrl(p.href)) return { el: n, url: p.href, title: titleOf(p) };
          const prev = p.matches && p.matches("ytd-video-preview,#video-preview") ? p.querySelector('a[href*="/watch"],a[href*="/shorts/"]') : null;
          if (prev) return { el: n, url: prev.href, title: titleOf(prev) };
        }
        const src = n.currentSrc || n.src || "";
        if (pageIsVideo()) return { el: n, url: location.href, title: clean(document.title) };
        if (/^https?:/i.test(src)) return { el: n, url: src, title: clean(document.title) };
        if (!/youtube\.com$/i.test(location.hostname)) return { el: n, url: location.href, title: clean(document.title) };
        return null;
      }
    }
    return null;
  }

  // ------------------------------------------------------------------ DOM helpers (no innerHTML)
  function h(tag, attrs, ...kids) {
    const el = mkEl.call(document, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const c of kids.flat()) if (c != null) el.append(c);
    return el;
  }
  function s(tag, attrs, ...kids) {
    const el = mkNS.call(document, SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    for (const c of kids.flat()) if (c != null) el.append(c);
    return el;
  }
  const icon = (d, size = 18) => s("svg", { viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true" },
    s("path", { d, fill: "none", stroke: "currentColor", "stroke-width": "2.2", "stroke-linecap": "round", "stroke-linejoin": "round" }));
  const ICON_DOWN = "M12 4v11M6.5 10.5 12 16l5.5-5.5M5 20h14";
  const ICON_PLUS = "M12 5v14M5 12h14";
  const ICON_X = "M6 6l12 12M18 6 6 18";

  // Single videos opened from a playlist keep only the video (no &list=, &index=), so one click = one video.
  function cleanUrl(u) {
    const m = /^https?:\/\/(?:www\.|m\.|music\.)?youtube\.com\/watch\?(?:.*&)?v=([\w-]{11})/i.exec(u);
    if (m) return "https://www.youtube.com/watch?v=" + m[1];
    const s = /^https?:\/\/(?:www\.|m\.)?youtube\.com\/shorts\/([\w-]{11})/i.exec(u);
    if (s) return "https://www.youtube.com/shorts/" + s[1];
    const b = /^https?:\/\/youtu\.be\/([\w-]{11})/i.exec(u);
    if (b) return "https://www.youtube.com/watch?v=" + b[1];
    return u;
  }
  function thumbFor(u) {
    const m = /(?:[?&]v=|youtu\.be\/|\/shorts\/|\/live\/)([\w-]{11})/.exec(u || "");
    return m ? `https://i.ytimg.com/vi/${m[1]}/mqdefault.jpg` : "";
  }
  const isPlaylistOnly = (u) => /[?&]list=/.test(u) && !/[?&]v=|youtu\.be\//.test(u);

  // Every video link on the page, once each (used for the counter, "Select all" and the app's list).
  function collectItems(max) {
    const seen = new Set(), items = [];
    if (pageIsVideo()) { seen.add(keyOf(location.href)); items.push({ url: cleanUrl(location.href), title: clean(document.title) }); }
    const links = document.getElementsByTagName("a");
    for (let i = 0; i < links.length && items.length < (max || 500); i++) {
      const a = links[i], u = a.href;
      if (!u || !isVideoUrl(u) || isPlaylistOnly(u)) continue;
      const key = keyOf(u);
      if (seen.has(key)) continue;
      seen.add(key);
      items.push({ url: cleanUrl(u), title: titleOf(a) });
    }
    return items;
  }

  // ------------------------------------------------------------------ styles
  const CSS = `
  :host { all: initial; }
  * { box-sizing: border-box; }
  .vd { --font: "SF Pro Text", "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif;
        --accent: #0A84FF; --on-accent: #fff; --text: #0b0d12; --muted: rgba(40,44,56,.72);
        --glass: rgba(255,255,255,.30); --glass-strong: rgba(255,255,255,.58); --pill: rgba(255,255,255,.34);
        --pill-hover: rgba(255,255,255,.55); --edge: rgba(255,255,255,.75); --edge-soft: rgba(255,255,255,.28);
        --border: 0 solid transparent; --shadow: 0 12px 40px rgba(0,0,0,.25), 0 2px 8px rgba(0,0,0,.12);
        --blur: blur(14px) saturate(190%) brightness(1.06); --r-pill: 999px; --r-disc: 50%;
        --r-card: 26px; --scrim: rgba(10,12,18,.16); font-family: var(--font); color: var(--text);
        -webkit-font-smoothing: antialiased; }
  .vd.dark { --text: #f5f7fb; --muted: rgba(235,238,245,.70); --glass: rgba(24,26,34,.30);
        --glass-strong: rgba(22,24,32,.58); --pill: rgba(255,255,255,.10); --pill-hover: rgba(255,255,255,.20);
        --edge: rgba(255,255,255,.42); --edge-soft: rgba(255,255,255,.12); --scrim: rgba(0,0,0,.30); }

  /* Liquid glass: blurred + refracted backdrop, specular rim, soft sheen */
  .glass { position: relative; isolation: isolate; background: var(--glass); border: var(--border);
           box-shadow: inset 0 1px 0 var(--edge), inset 0 -1px 0 var(--edge-soft), inset 0 0 0 .5px var(--edge-soft), var(--shadow);
           -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); }
  .t-glass .glass > .fx { position: absolute; inset: 0; z-index: -1; border-radius: inherit; overflow: hidden;
           -webkit-backdrop-filter: blur(2px); backdrop-filter: blur(2px); filter: url(#vd-refract); pointer-events: none; }
  .t-glass .glass::after { content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
           background: linear-gradient(140deg, rgba(255,255,255,.55) 0%, rgba(255,255,255,.08) 34%, rgba(255,255,255,0) 60%, rgba(255,255,255,.20) 100%);
           mix-blend-mode: soft-light; }
  .fx { display: none; } .t-glass .fx { display: block; }

  /* hover button */
  .hb { position: fixed; z-index: 3; height: 38px; min-width: 38px; padding: 0 10px; border-radius: var(--r-pill);
        display: flex; flex-direction: row-reverse; align-items: center; gap: 0; color: var(--text); cursor: pointer;
        opacity: 0; pointer-events: none; transform: scale(.7); transform-origin: right center;
        transition: opacity .16s ease, transform .22s cubic-bezier(.2,.9,.3,1.3), gap .2s, padding .2s; }
  .hb.on { opacity: 1; pointer-events: auto; transform: scale(1); }
  .hb svg { flex: none; }
  .hb .lbl { max-width: 0; overflow: hidden; white-space: nowrap; font: 600 13px var(--font); transition: max-width .25s ease; }
  .hb:hover { gap: 6px; padding: 0 11px 0 14px; }
  .hb:hover .lbl { max-width: 120px; }
  .hb:active { transform: scale(.94); }

  /* page pill */
  .pp { position: fixed; right: 18px; bottom: 18px; z-index: 2; height: 44px; padding: 0 16px 0 13px; border-radius: var(--r-pill);
        display: flex; align-items: center; gap: 8px; font: 600 13.5px var(--font); color: var(--text); cursor: pointer;
        transition: transform .2s, opacity .2s, padding .25s, gap .25s; opacity: 0; transform: translateY(10px); pointer-events: none; }
  .pp.on { opacity: 1; transform: none; pointer-events: auto; }
  .pp.mini { padding: 0 13px; gap: 0; } .pp.mini .lbl { max-width: 0; }
  .pp .lbl { max-width: 160px; overflow: hidden; white-space: nowrap; transition: max-width .25s; }
  .pp:hover { padding: 0 16px 0 13px; gap: 8px; } .pp:hover .lbl { max-width: 160px; }

  /* orbit (radial picker) */
  .scrim { position: fixed; inset: 0; z-index: 10; background: var(--scrim); opacity: 0; transition: opacity .2s;
           -webkit-backdrop-filter: blur(2px) saturate(120%); backdrop-filter: blur(2px) saturate(120%); }
  .scrim.on { opacity: 1; }
  .orbit { position: fixed; z-index: 11; width: 0; height: 0; }
  .ring { position: absolute; left: -178px; top: -178px; width: 356px; height: 356px; border-radius: 50%;
          border: 1.5px solid var(--edge-soft); pointer-events: none; opacity: 0; transform: scale(.6);
          transition: opacity .35s, transform .45s cubic-bezier(.2,.9,.25,1.2); }
  .orbit.on .ring { opacity: 1; transform: scale(1); }
  .disc { position: absolute; left: -86px; top: -86px; width: 172px; height: 172px; border-radius: var(--r-disc);
          display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
          padding: 16px 14px; overflow: hidden; transform: scale(.5); opacity: 0;
          transition: transform .38s cubic-bezier(.2,.9,.3,1.25), opacity .2s; background: var(--glass-strong); }
  .orbit.on .disc { transform: scale(1); opacity: 1; }
  .disc .thumb { position: absolute; inset: 0; z-index: -2; background-size: cover; background-position: center; opacity: .0; transition: opacity .4s; }
  .disc .thumb.on { opacity: .26; }
  .disc .ttl { font: 600 12.5px/1.25 var(--font); max-width: 122px; max-height: 32px; overflow: hidden; display: -webkit-box;
               -webkit-line-clamp: 2; -webkit-box-orient: vertical; word-break: break-word; }
  .disc .sum { margin-top: 4px; font: 500 11px var(--font); color: var(--muted); white-space: nowrap; }
  .disc .note { margin-top: 2px; font: 500 10.5px var(--font); color: var(--muted); min-height: 13px; white-space: nowrap; }
  .add { margin-top: 9px; height: 34px; padding: 0 14px; border: 0; border-radius: var(--r-pill); display: inline-flex;
         align-items: center; gap: 6px; background: var(--accent); color: var(--on-accent); font: 650 13px var(--font);
         cursor: pointer; box-shadow: 0 6px 18px rgba(10,132,255,.38), inset 0 1px 0 rgba(255,255,255,.45);
         transition: transform .15s, filter .15s; white-space: nowrap; outline: none; }
  .add:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
  .add:hover { filter: brightness(1.08); transform: translateY(-1px); } .add:active { transform: scale(.96); }
  .add.busy { opacity: .7; pointer-events: none; }

  .spoke { position: absolute; left: 0; top: 0; width: 0; height: 0; }
  .pill { position: absolute; transform: translate(-50%, -50%); height: 34px; min-width: 62px; padding: 0 13px;
          border-radius: var(--r-pill); display: flex; align-items: center; justify-content: center; gap: 5px;
          font: 600 12.5px var(--font); color: var(--text); background: var(--pill); cursor: pointer; white-space: nowrap;
          border: var(--border); box-shadow: inset 0 1px 0 var(--edge), inset 0 0 0 .5px var(--edge-soft), 0 6px 16px rgba(0,0,0,.16);
          -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); transition: background .15s, transform .15s, box-shadow .2s; }
  .pill:hover { background: var(--pill-hover); transform: translate(-50%, -50%) scale(1.07); }
  .pill.sel { background: var(--accent); color: var(--on-accent); box-shadow: 0 6px 20px rgba(10,132,255,.42), inset 0 1px 0 rgba(255,255,255,.5); }
  .pill.na { opacity: .38; } .pill.na::after { content: ""; position: absolute; left: 12px; right: 12px; top: 50%; height: 1.5px; background: currentColor; opacity: .6; }
  .pill.sub { height: 30px; min-width: 54px; font-size: 11.5px; }
  .pill .chk { width: 14px; height: 14px; border-radius: 50%; border: 1.5px solid currentColor; display: inline-flex; align-items: center; justify-content: center; opacity: .8; }
  .pill.sel .chk { background: var(--on-accent); }
  .pill.sel .chk::after { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
  .cat { position: absolute; transform: translate(-50%, -50%); height: 24px; padding: 0 10px; border-radius: var(--r-pill);
         font: 650 10.5px var(--font); letter-spacing: .04em; text-transform: uppercase; color: var(--text); cursor: pointer;
         background: var(--glass-strong); border: var(--border); box-shadow: inset 0 1px 0 var(--edge), 0 3px 10px rgba(0,0,0,.14);
         -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); opacity: .78;
         transition: opacity .15s, background .15s, color .15s; white-space: nowrap; }
  .cat:hover { opacity: 1; }
  .cat.sel { opacity: 1; color: var(--on-accent); background: var(--accent); box-shadow: 0 4px 12px rgba(10,132,255,.35); }
  .x { position: absolute; transform: translate(-50%, -50%); width: 30px; height: 30px; border-radius: 50%; border: 0;
       display: flex; align-items: center; justify-content: center; color: var(--muted); background: var(--pill); cursor: pointer;
       box-shadow: inset 0 1px 0 var(--edge); }
  .x:hover { color: var(--text); background: var(--pill-hover); }

  /* toast */
  .toast { position: fixed; left: 50%; bottom: 26px; z-index: 20; transform: translate(-50%, 16px); opacity: 0; height: 42px;
           padding: 0 18px; border-radius: var(--r-pill); display: flex; align-items: center; gap: 8px; font: 600 13px var(--font);
           color: var(--text); transition: opacity .2s, transform .3s cubic-bezier(.2,.9,.3,1.25); pointer-events: none; }
  .toast.on { opacity: 1; transform: translate(-50%, 0); }
  .toast .dot { width: 8px; height: 8px; border-radius: 50%; background: #30D158; }
  .toast.bad .dot { background: #FF453A; } .toast.warn .dot { background: #FF9F0A; }

  /* ---------- Classic: solid Apple sheets ---------- */
  .t-classic { --r-card: 18px; --glass: rgba(255,255,255,.97); --glass-strong: rgba(255,255,255,.98); --pill: #F2F2F7; --pill-hover: #E5E5EA;
               --edge: rgba(255,255,255,0); --edge-soft: rgba(0,0,0,.06); --blur: none; --accent: #007AFF; }
  .t-classic.dark { --glass: rgba(28,28,30,.97); --glass-strong: rgba(28,28,30,.98); --pill: #2C2C2E; --pill-hover: #3A3A3C;
               --edge-soft: rgba(255,255,255,.08); --accent: #0A84FF; }

  /* ---------- Windows 11: acrylic, 1px strokes, small radius ---------- */
  .t-win11 { --font: "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif; --r-pill: 6px; --r-disc: 14px; --r-card: 8px;
             --glass: rgba(249,249,249,.82); --glass-strong: rgba(249,249,249,.90); --pill: rgba(255,255,255,.75);
             --pill-hover: rgba(249,249,249,1); --edge: rgba(255,255,255,0); --edge-soft: rgba(0,0,0,.07);
             --border: 1px solid rgba(0,0,0,.08); --blur: blur(30px) saturate(125%); --accent: #005FB8;
             --shadow: 0 8px 16px rgba(0,0,0,.14); }
  .t-win11.dark { --glass: rgba(44,44,44,.82); --glass-strong: rgba(44,44,44,.90); --pill: rgba(255,255,255,.07);
             --pill-hover: rgba(255,255,255,.12); --edge-soft: rgba(255,255,255,.07); --border: 1px solid rgba(0,0,0,.35);
             --accent: #60CDFF; --on-accent: #000; --shadow: 0 8px 16px rgba(0,0,0,.36); }
  .t-win11 .ring { border-radius: 50%; border-style: dashed; }

  /* ---------- Retro: paper, ink outlines, hard shadows ---------- */
  .t-retro { --font: "Courier New", "Consolas", monospace; --r-pill: 4px; --r-disc: 6px; --r-card: 4px; --blur: none;
             --glass: #FBF5E6; --glass-strong: #FBF5E6; --pill: #F2E8D2; --pill-hover: #FFFDF6; --text: #2B2118;
             --muted: #76664F; --edge: rgba(0,0,0,0); --edge-soft: rgba(0,0,0,0); --border: 2px solid #2B2118;
             --shadow: 4px 4px 0 #2B2118; --accent: #D9541E; --on-accent: #FFF8EC; --scrim: rgba(43,33,24,.22); }
  .t-retro.dark { --glass: #231D16; --glass-strong: #231D16; --pill: #2E261D; --pill-hover: #3E3428; --text: #F6E7C8;
             --muted: #B8A584; --border: 2px solid #F6E7C8; --shadow: 4px 4px 0 #000; --accent: #FFB000; --on-accent: #17130E; }
  .t-retro .pill, .t-retro .add, .t-retro .x { box-shadow: 3px 3px 0 currentColor; font-weight: 700; }
  .t-retro .pill.sel { box-shadow: 3px 3px 0 #2B2118; }
  .t-retro .ring { border: 2px dashed currentColor; opacity: .35; }

  /* ---------- Cyber: neon strokes on near-black ---------- */
  .t-cyber { --font: "Bahnschrift", "Segoe UI", system-ui, sans-serif; --r-pill: 3px; --r-disc: 6px; --r-card: 4px;
             --glass: rgba(8,10,24,.86); --glass-strong: rgba(8,10,24,.92); --pill: rgba(20,25,54,.9); --pill-hover: rgba(34,42,90,.95);
             --text: #E6F8FF; --muted: #8090B8; --edge: rgba(0,229,255,.0); --edge-soft: rgba(0,229,255,.0);
             --border: 1px solid #00E5FF; --shadow: 0 0 0 1px rgba(0,229,255,.25), 0 0 22px rgba(0,229,255,.32), inset 0 0 18px rgba(255,42,109,.10);
             --blur: blur(8px) saturate(140%); --accent: #00E5FF; --on-accent: #04050B; --scrim: rgba(2,3,10,.45); }
  .t-cyber .pill { text-transform: uppercase; letter-spacing: .06em; font-size: 11.5px; }
  .t-cyber .pill.sel { border-color: #FF2A6D; box-shadow: 0 0 16px rgba(0,229,255,.7); }
  .t-cyber .disc { background-image: repeating-linear-gradient(0deg, rgba(0,229,255,.05) 0 1px, transparent 1px 3px); }
  .t-cyber .ring { border: 1px solid #FF2A6D; box-shadow: 0 0 18px rgba(255,42,109,.35); }
  .t-cyber .add { box-shadow: 0 0 18px rgba(0,229,255,.6); text-transform: uppercase; letter-spacing: .06em; }

  /* ---------- shared picker parts ---------- */
  .hd { display: flex; gap: 12px; align-items: center; min-width: 0; }
  .hd .th { width: 96px; height: 54px; border-radius: calc(var(--r-card) / 2.4); flex: none; background: rgba(0,0,0,.18) center / cover no-repeat; }
  .hd .th.none { display: none; }
  .hd .tx { min-width: 0; flex: 1; }
  .hd .tt { font: 650 14px/1.25 var(--font); overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; word-break: break-word; }
  .hd .sm { margin-top: 3px; font: 500 12px var(--font); color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .rows { margin-top: 12px; display: grid; grid-template-columns: auto 1fr; gap: 9px 12px; align-items: center; }
  .rl { font: 650 10.5px var(--font); letter-spacing: .05em; text-transform: uppercase; color: var(--muted); white-space: nowrap; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { position: relative; height: 30px; padding: 0 12px; border-radius: var(--r-pill); border: var(--border); background: var(--pill);
          color: var(--text); font: 600 12.5px var(--font); cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
          box-shadow: inset 0 1px 0 var(--edge), inset 0 0 0 .5px var(--edge-soft); transition: background .15s, transform .12s; white-space: nowrap; }
  .chip:hover { background: var(--pill-hover); } .chip:active { transform: scale(.95); }
  .chip.sel { background: var(--accent); color: var(--on-accent); }
  .chip.na { opacity: .42; } .chip.na::after { content: ""; position: absolute; left: 10px; right: 10px; top: 50%; height: 1.5px; background: currentColor; opacity: .6; }
  .chip.sub { height: 26px; font-size: 11.5px; }
  .chk { width: 14px; height: 14px; border-radius: 50%; border: 1.5px solid currentColor; display: inline-flex; align-items: center; justify-content: center; opacity: .8; flex: none; }
  .sel > .chk { background: var(--on-accent); }
  .sel > .chk::after { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
  .segd { gap: 0; padding: 2px; background: var(--pill); border-radius: calc(var(--r-pill) / 1); box-shadow: inset 0 0 0 .5px var(--edge-soft); width: fit-content; max-width: 100%; }
  .segd .chip { background: transparent; box-shadow: none; border: 0; height: 28px; padding: 0 8px; font-size: 12px; }
  .segd .chip.sel { background: var(--accent); box-shadow: 0 2px 8px rgba(0,0,0,.18); }
  .ft { display: flex; gap: 8px; justify-content: flex-end; align-items: center; margin-top: 14px; }
  .ft .add { margin-top: 0; }
  .ghost { height: 34px; padding: 0 14px; border: 0; border-radius: var(--r-pill); background: var(--pill); color: var(--text);
           font: 600 13px var(--font); cursor: pointer; box-shadow: inset 0 1px 0 var(--edge); }
  .ghost:hover { background: var(--pill-hover); }
  .panel { position: fixed; z-index: 11; border-radius: var(--r-card); padding: 16px 18px; }

  /* ---------- Bottom sheet ---------- */
  .sheet { left: 50%; bottom: 14px; width: min(580px, calc(100vw - 20px)); max-height: calc(100vh - 28px); overflow: auto;
           transform: translate(-50%, calc(100% + 40px)); transition: transform .42s cubic-bezier(.2,.9,.25,1.08); }
  .sheet.on { transform: translate(-50%, 0); }
  .sheet .grab { width: 38px; height: 5px; border-radius: 3px; background: var(--muted); opacity: .45; margin: -6px auto 12px; }

  /* ---------- Popover card ---------- */
  .pop { width: 388px; max-width: calc(100vw - 16px); padding: 14px; opacity: 0; transform: scale(.9);
         transition: opacity .16s, transform .24s cubic-bezier(.2,.9,.3,1.25); }
  .pop.on { opacity: 1; transform: none; }
  .pop .rows { grid-template-columns: 1fr; gap: 5px; }
  .pop .rl { margin-top: 5px; }
  .pop .hd .th { width: 72px; height: 41px; }
  .pop .add { width: 100%; justify-content: center; }

  /* ---------- Fan arc ---------- */
  .fan { position: fixed; z-index: 11; width: 0; height: 0; }
  .fan .arc { position: absolute; border-radius: 50%; border: 1.5px solid var(--edge-soft); pointer-events: none; opacity: 0;
              transform: scale(.5); transition: opacity .3s, transform .45s cubic-bezier(.2,.9,.25,1.2); }
  .fan.on .arc { opacity: 1; transform: scale(1); }
  .fan .mid { position: absolute; left: 0; top: 0; transform: translate(-50%, -50%); display: flex; flex-direction: column;
              align-items: center; gap: 7px; opacity: 0; transition: opacity .25s; }
  .fan.on .mid { opacity: 1; }
  .fan .tabs { display: flex; gap: 4px; padding: 3px; border-radius: var(--r-pill); }
  .tab { height: 26px; padding: 0 10px; border: 0; border-radius: var(--r-pill); background: transparent; color: var(--text);
         font: 650 10.5px var(--font); letter-spacing: .04em; text-transform: uppercase; cursor: pointer; opacity: .75; white-space: nowrap; }
  .tab:hover { opacity: 1; background: var(--pill-hover); }
  .tab.sel { opacity: 1; background: var(--accent); color: var(--on-accent); }
  .fan .add { margin-top: 0; }
  .fan .cap { position: absolute; left: 0; transform: translate(-50%, -50%); max-width: 300px; padding: 6px 14px; border-radius: var(--r-pill);
              text-align: center; opacity: 0; transition: opacity .3s .1s; }
  .fan.on .cap { opacity: 1; }
  .cap .tt { font: 650 12.5px var(--font); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cap .sm { font: 500 11px var(--font); color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .fan .x { position: absolute; }

  /* ---------- Dock bar ---------- */
  .dock { position: fixed; z-index: 11; display: flex; align-items: flex-end; gap: 4px; padding: 6px 8px; border-radius: var(--r-card);
          opacity: 0; transform: translateY(8px) scale(.96); transition: opacity .18s, transform .28s cubic-bezier(.2,.9,.3,1.25); }
  .dock.on { opacity: 1; transform: none; }
  .dock .th { width: 46px; height: 46px; border-radius: calc(var(--r-card) / 2); flex: none; background: rgba(0,0,0,.2) center / cover; align-self: center; }
  .dock .th.none { display: none; }
  .dseg { height: 46px; padding: 0 12px; border-radius: calc(var(--r-card) / 1.6); display: flex; flex-direction: column; justify-content: center;
          align-items: flex-start; cursor: pointer; transform-origin: 50% 100%; transition: transform .16s cubic-bezier(.2,.9,.3,1.4), background .15s;
          border: 0; background: transparent; color: var(--text); min-width: 64px; }
  .dseg:hover, .dseg.open { background: var(--pill-hover); }
  .dseg .k { font: 650 9.5px var(--font); letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }
  .dseg .v { font: 650 13.5px var(--font); white-space: nowrap; }
  .dseg .v::after { content: " \\25BE"; font-size: 10px; opacity: .6; }
  .dock .add { margin: 0 0 4px 4px; align-self: center; }
  .dock .x { position: static; transform: none; align-self: center; margin-left: 2px; }
  .dmenu { position: fixed; z-index: 12; min-width: 132px; padding: 6px; border-radius: calc(var(--r-card) / 1.4); display: flex; flex-direction: column;
           gap: 2px; opacity: 0; transform: translateY(-6px); transition: opacity .14s, transform .2s cubic-bezier(.2,.9,.3,1.3); }
  .dmenu.up { transform: translateY(6px); }
  .dmenu.on { opacity: 1; transform: none; }
  .mi { position: relative; height: 32px; padding: 0 12px; border-radius: calc(var(--r-pill) / 1); display: flex; align-items: center; gap: 8px;
        font: 600 12.5px var(--font); cursor: pointer; color: var(--text); background: transparent; border: 0; text-align: left; white-space: nowrap; }
  .mi:hover { background: var(--pill-hover); }
  .mi.sel { background: var(--accent); color: var(--on-accent); }
  .mi.na { opacity: .42; } .mi.na::after { content: ""; position: absolute; left: 10px; right: 10px; top: 50%; height: 1.5px; background: currentColor; opacity: .55; }
  .mi.sub { padding-left: 24px; font-size: 11.5px; }
  .dcap { position: fixed; z-index: 11; max-width: 420px; padding: 5px 12px; border-radius: var(--r-pill); opacity: 0; transition: opacity .25s .08s; }
  .dcap.on { opacity: 1; }

  /* ---------- selection mode ---------- */
  .selpanel { position: fixed; left: 14px; top: 76px; bottom: 14px; width: 304px; z-index: 9; border-radius: var(--r-card); padding: 14px;
              display: flex; flex-direction: column; transform: translateX(calc(-100% - 30px)); transition: transform .38s cubic-bezier(.2,.9,.25,1.08); }
  .selpanel.on { transform: none; }
  .selpanel.min { bottom: auto; }
  .selpanel.min .sbody { display: none; }
  .sh { display: flex; align-items: center; gap: 6px; }
  .sh .tt { flex: 1; font: 700 14.5px var(--font); }
  .sh .n { min-width: 22px; height: 22px; padding: 0 7px; border-radius: 11px; background: var(--accent); color: var(--on-accent);
           font: 700 12px/22px var(--font); text-align: center; }
  .ib { width: 28px; height: 28px; flex: none; border-radius: 50%; border: 0; background: var(--pill); color: var(--muted); cursor: pointer;
        display: flex; align-items: center; justify-content: center; box-shadow: inset 0 1px 0 var(--edge); }
  .ib:hover { color: var(--text); background: var(--pill-hover); }
  .sbody { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .stools { display: flex; gap: 6px; margin-top: 10px; }
  .stools .ghost { height: 28px; padding: 0 11px; font-size: 12px; }
  .sl { flex: 1; min-height: 70px; overflow: auto; margin: 10px -4px 6px; padding: 0 4px; display: flex; flex-direction: column; gap: 6px; }
  .si { display: flex; gap: 8px; align-items: center; padding: 6px; border-radius: calc(var(--r-card) / 2.2); background: var(--pill); flex: none; }
  .si .th { width: 64px; height: 36px; border-radius: calc(var(--r-card) / 4); flex: none; background: rgba(0,0,0,.2) center / cover; }
  .si .tx { flex: 1; min-width: 0; font: 600 12px/1.25 var(--font); overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; word-break: break-word; }
  .si .ib { width: 24px; height: 24px; background: transparent; box-shadow: none; }
  .se { font: 500 12.5px/1.4 var(--font); color: var(--muted); text-align: center; padding: 18px 10px; }
  .selpanel .rows { grid-template-columns: 1fr; gap: 4px; margin-top: 4px; }
  .selpanel .rl { margin-top: 4px; }
  .selpanel .chip { height: 26px; padding: 0 9px; font-size: 11.5px; }
  .selpanel .add { width: 100%; justify-content: center; margin-top: 12px; }
  .sb { position: fixed; z-index: 8; height: 30px; padding: 0 11px 0 9px; border-radius: var(--r-pill); display: flex; align-items: center; gap: 5px;
        font: 650 12px var(--font); color: var(--text); cursor: pointer; transition: transform .12s, background .15s; }
  .sb:hover { transform: scale(1.06); } .sb:active { transform: scale(.94); }
  .sb.in { background: var(--accent); color: var(--on-accent); }
  .sp { bottom: 72px; }
  .inl { display: inline-flex; height: 36px; padding: 0 15px 0 12px; border-radius: var(--r-pill); align-items: center; gap: 7px;
         font: 600 14px var(--font); color: var(--text); cursor: pointer; white-space: nowrap; }
  .inl.on { background: var(--accent); color: var(--on-accent); }
  .t-retro .chip, .t-retro .sb, .t-retro .ghost { box-shadow: 2px 2px 0 currentColor; }
  .t-cyber .chip, .t-cyber .tab, .t-cyber .dseg .v, .t-cyber .mi { text-transform: uppercase; letter-spacing: .05em; }
  .t-cyber .chip.sel, .t-cyber .mi.sel { box-shadow: 0 0 14px rgba(0,229,255,.6); }
  `;

  // ------------------------------------------------------------------ build the overlay
  let host = null, root = null, wrap = null, hb = null, pp = null, sp = null, toastEl = null, sheetObj = null;
  const NA_TIP = "Not available for this video - the best lower quality is used";
  const ICON_SEL = "M4 6h11M4 12h8M4 18h8M15 15l2.5 2.5L22 12";
  const ICON_CHECK = "M5 12.5l4.5 4.5L19 7";
  const ICON_MIN = "M6 12h12";
  const ICON_MAX = "M6 9l6 6 6-6";

  function sheetFor(r) {
    try {
      if (!sheetObj) { sheetObj = new CSSStyleSheet(); sheetObj.replaceSync(CSS); }
      r.adoptedStyleSheets = [sheetObj];
    } catch (e) {
      r.append(h("style", { text: CSS }));
    }
  }
  const themeClass = () => `vd t-${THEME}${DARK ? " dark" : ""}`;

  function ensureUI() {
    if (host) { if (!host.isConnected && document.documentElement) document.documentElement.append(host); return true; }
    if (!document.documentElement) return false;
    host = mkEl.call(document, "vd-overlay");
    host.style.cssText = "all:initial;position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;";
    root = attachShadow.call(host, { mode: "closed" });
    sheetFor(root);
    root.append(s("svg", { width: "0", height: "0", style: "position:absolute" },
      s("defs", {},
        s("filter", { id: "vd-refract", x: "0%", y: "0%", width: "100%", height: "100%", "color-interpolation-filters": "sRGB" },
          s("feTurbulence", { type: "fractalNoise", baseFrequency: "0.012 0.012", numOctaves: "2", seed: "7", result: "noise" }),
          s("feGaussianBlur", { in: "noise", stdDeviation: "2.5", result: "map" }),
          s("feDisplacementMap", { in: "SourceGraphic", in2: "map", scale: "38", xChannelSelector: "R", yChannelSelector: "G" })))));
    wrap = h("div", { class: themeClass() });
    root.append(wrap);

    hb = h("div", { class: "hb glass", role: "button", "aria-label": "Download with Video Downloader" },
      h("i", { class: "fx" }), icon(ICON_DOWN), h("span", { class: "lbl", text: "Download" }));
    hb.addEventListener("click", (e) => {
      e.preventDefault(); e.stopPropagation();
      if (!cur) return;
      if (sel.on) { selToggle({ url: cur.url, title: cur.title }); hb.classList.remove("on"); return; }
      openPicker(cur, hb.getBoundingClientRect());
    });
    hb.addEventListener("pointerenter", () => clearTimeout(hideTimer));
    hb.addEventListener("pointerleave", () => scheduleHide());

    pp = h("div", { class: "pp glass", role: "button" },
      h("i", { class: "fx" }), icon(ICON_DOWN, 19), h("span", { class: "lbl", text: "Download this video" }));
    pp.addEventListener("click", () => openPicker({ url: cleanUrl(location.href), title: clean(document.title) }, pp.getBoundingClientRect()));

    sp = h("div", { class: "pp sp glass", role: "button" },
      h("i", { class: "fx" }), icon(ICON_SEL, 19), h("span", { class: "lbl", text: "Select videos" }));
    sp.addEventListener("click", () => (sel.on ? selStop() : selStart()));

    toastEl = h("div", { class: "toast glass" }, h("i", { class: "fx" }), h("span", { class: "dot" }), h("span", { class: "msg" }));
    wrap.append(hb, pp, sp, toastEl);
    document.documentElement.append(host);
    if (sel.on) renderSel();
    return true;
  }

  function setThemeClasses() {
    if (wrap) wrap.className = themeClass();
    if (inlineWrap) inlineWrap.className = themeClass();
  }
  function setDark(d) { DARK = !!d; setThemeClasses(); }
  function applyUI(u) {
    if (!u) return;
    if (typeof u.hover === "boolean") { HOVER = u.hover; if (!HOVER && hb) hb.classList.remove("on"); }
    if (STYLES.includes(u.style)) STYLE = u.style;
    if (typeof u.theme === "string" && /^[a-z0-9]+$/.test(u.theme)) THEME = u.theme;
    if (typeof u.dark === "boolean") DARK = u.dark;
    setThemeClasses();
    lastHref = "";  // re-evaluate the floating pills
  }

  // ------------------------------------------------------------------ hover button (grows to the left)
  let cur = null, hideTimer = 0;

  function placeHover() {
    if (!cur || !hb) return;
    let r = cur.el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) {
      const c = cur.el.firstElementChild;
      if (c) r = c.getBoundingClientRect();
    }
    const vw = innerWidth, vh = innerHeight;
    if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw || r.width < 2) { hb.classList.remove("on"); return; }
    let right, y;
    if (r.width >= 150 && r.height >= 80) { right = r.right - 10; y = Math.max(r.top, 0) + 10; }   // on the thumbnail / player
    else { right = Math.min(r.right + 44, vw - 4); y = r.top + r.height / 2 - 19; }                 // next to a text link
    right = Math.min(Math.max(right, 42), vw - 4);
    y = Math.min(Math.max(y, 4), vh - 44);
    hb.querySelector(".lbl").textContent = sel.on ? (inSel(cur.url) ? "In the list" : "Add to list") : "Download";
    hb.style.left = "auto";
    hb.style.right = (vw - right) + "px";
    hb.style.top = y + "px";
    hb.classList.add("on");
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => { if (hb) hb.classList.remove("on"); cur = null; }, 380);
  }

  function onOver(e) {
    if (!HOVER || P) return;
    const t = e.target;
    if (t === host) { clearTimeout(hideTimer); return; }
    const found = targetFrom(t);
    if (found) {
      if (!ensureUI()) return;
      found.url = cleanUrl(found.url);
      clearTimeout(hideTimer);
      if (!cur || cur.el !== found.el || cur.url !== found.url) cur = found;
      placeHover();
    } else if (cur) {
      scheduleHide();
    }
  }

  document.addEventListener("pointerover", onOver, true);
  addEventListener("scroll", () => { if (cur) placeHover(); queueSB(); }, { capture: true, passive: true });
  addEventListener("resize", () => { if (cur) placeHover(); if (P) closePicker(true); queueSB(); }, { passive: true });

  // ------------------------------------------------------------------ the picker (five styles)
  let P = null;  // the open picker

  function makeHead(withThumb) {
    const th = h("div", { class: "th" });
    const tu = thumbFor(P.target.url);
    if (tu && withThumb) th.style.backgroundImage = `url("${tu}")`; else th.classList.add("none");
    const tt = h("div", { class: "tt", text: P.target.title });
    const sm = h("div", { class: "sm", text: summary(P.st) + "   ·   " + probeNote(P.pr) });
    P.titleEls.push(tt);
    P.noteEls.push(sm);
    return h("div", { class: "hd" }, th, h("div", { class: "tx" }, tt, sm));
  }
  function addButton(label) {
    const b = h("button", { class: "add" }, icon(ICON_PLUS, 16), h("span", { text: label || "Add to queue" }));
    b.addEventListener("click", (e) => { e.stopPropagation(); doAdd(b); });
    P.addBtn = b;
    return b;
  }
  function closeButton() {
    const x = h("button", { class: "x", title: "Close (Esc)" }, icon(ICON_X, 15));
    x.addEventListener("click", (e) => { e.stopPropagation(); closePicker(); });
    return x;
  }
  function rowsFor(st, pr, onChange, seg) {
    const box = h("div", { class: "rows" });
    for (const c of cats(st)) {
      box.append(h("div", { class: "rl", text: c }));
      const chips = h("div", { class: "chips" + (seg && c !== "Extras" ? " segd" : "") });
      for (const o of optionsFor(c, st, pr)) {
        const b = h("button", { class: `chip${o.sel ? " sel" : ""}${o.na ? " na" : ""}${o.sub ? " sub" : ""}`, title: o.na ? NA_TIP : "" },
          o.check ? h("span", { class: "chk" }) : null, h("span", { text: o.v }));
        b.addEventListener("click", (e) => { e.stopPropagation(); o.act(); onChange(); });
        chips.append(b);
      }
      box.append(chips);
    }
    return box;
  }
  function updateNotes() {
    if (!P) return;
    for (const el of P.noteEls) el.textContent = P.noteText ? P.noteText() : summary(P.st) + "   ·   " + probeNote(P.pr);
  }

  function openPicker(t, fromRect) {
    if (!ensureUI()) return;
    closePicker(true);
    if (hb) hb.classList.remove("on");
    const st = Object.assign({}, defaults);
    P = { target: { url: t.url, title: t.title || clean(document.title) || t.url }, st, pr: null,
          cat: st.kind === "Video" ? "Quality" : "Audio", els: [], noteEls: [], titleEls: [], render: () => {} };
    P.scrim = h("div", { class: "scrim" });
    P.scrim.addEventListener("click", () => closePicker());
    P.scrim.addEventListener("wheel", (e) => e.preventDefault(), { passive: false });
    wrap.append(P.scrim);
    P.els.push(P.scrim);
    const style = STYLES.includes(STYLE) ? STYLE : "Ring";
    P.style = style;
    ({ "Ring": buildRing, "Bottom sheet": buildSheet, "Fan arc": buildFan, "Dock bar": buildDock, "Popover card": buildPop })[style](fromRect || null);
    const mine = P;
    requestAnimationFrame(() => { if (P === mine) P.els.forEach((el) => el.classList.add("on")); });
    send("probe", { url: P.target.url });
    setTimeout(() => { if (P === mine && P.addBtn) P.addBtn.focus({ preventScroll: true }); }, 60);
  }

  function closePicker(instant) {
    if (!P) return;
    const p = P;
    P = null;
    if (p.onClose) p.onClose();
    if (instant) { p.els.forEach((el) => el.remove()); return; }
    p.els.forEach((el) => el.classList.remove("on"));
    if (p.spokes) {
      for (const sp2 of p.spokes()) {
        const a = Number(sp2.dataset.angle) + (p.spin || 0);
        sp2.animate([{ transform: spokeTransform(a, p.radius), opacity: 1 }, { transform: spokeTransform(a + 60, 0), opacity: 0 }],
                    { duration: 240, easing: "cubic-bezier(.5,0,.8,.4)", fill: "forwards" });
      }
    }
    setTimeout(() => p.els.forEach((el) => el.remove()), 300);
  }

  function doAdd(btn) {
    if (!P) return;
    btn.classList.add("busy");
    send("add", { url: P.target.url, title: P.target.title, opts: pickOpts(P.st) });
    setTimeout(() => closePicker(), 160);
  }

  function onProbe(d) {
    if (!d || !P || keyOf(d.url || "") !== keyOf(P.target.url)) return;
    P.pr = d;
    if (d.title && (!P.target.title || P.target.title === P.target.url)) {
      P.target.title = d.title;
      P.titleEls.forEach((el) => { el.textContent = d.title; });
    }
    if (P.onThumb && d.thumb && /^https:\/\//.test(d.thumb)) P.onThumb(d.thumb);
    P.render(false);
    updateNotes();
  }

  addEventListener("keydown", (e) => {
    if (!P) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePicker(); }
    else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (P.addBtn) doAdd(P.addBtn); }
  }, true);

  const clampN = (v, a, b) => Math.min(Math.max(v, a), Math.max(a, b));
  function spokeTransform(angle, radius) { return `rotate(${angle}deg) translate(${radius}px) rotate(${-angle}deg)`; }

  function spokePills(box, opts, angles, radius, animate, onPick) {
    box.replaceChildren();
    opts.forEach((o, i) => {
      const angle = angles[i];
      const pill = h("div", { class: `pill${o.sel ? " sel" : ""}${o.na ? " na" : ""}${o.sub ? " sub" : ""}`, role: "button", title: o.na ? NA_TIP : "" },
        o.check ? h("span", { class: "chk" }) : null, h("span", { text: o.v }));
      pill.addEventListener("click", (e) => { e.stopPropagation(); o.act(); onPick(); });
      const spoke = h("div", { class: "spoke" }, pill);
      spoke.dataset.angle = String(angle);
      spoke.style.transform = spokeTransform(angle + (P.spin || 0), radius);
      box.append(spoke);
      if (animate) {
        spoke.animate([
          { transform: spokeTransform(angle - 110, 0), opacity: 0 },
          { transform: spokeTransform(angle - 20, radius * 1.04), opacity: 1, offset: 0.78 },
          { transform: spokeTransform(angle, radius), opacity: 1 },
        ], { duration: 560, delay: i * 34, easing: "cubic-bezier(.2,.85,.25,1)", fill: "backwards" });
      }
    });
  }

  // ---- 1. Ring: pills orbit around a glass disc
  function buildRing(fromRect) {
    const R_PILLS = 178, R_CATS = 112;
    const vw = innerWidth, vh = innerHeight, need = 2 * (R_PILLS + 52);
    const k = Math.min(1, (Math.min(vw, vh) - 16) / need), half = (need * k) / 2;
    const cx = clampN(fromRect ? fromRect.left + fromRect.width / 2 : vw / 2, half + 4, vw - half - 4);
    const cy = clampN(fromRect ? fromRect.top + fromRect.height / 2 : vh / 2, half + 4, vh - half - 4);
    P.spin = 0;
    P.radius = R_PILLS;
    const thumb = h("div", { class: "thumb" });
    const tu = thumbFor(P.target.url);
    if (tu) { thumb.style.backgroundImage = `url("${tu}")`; thumb.classList.add("on"); }
    P.onThumb = (u) => { thumb.style.backgroundImage = `url("${u.replace(/["\\]/g, "")}")`; thumb.classList.add("on"); };
    const ttl = h("div", { class: "ttl", text: P.target.title });
    const sum = h("div", { class: "sum" });
    const note = h("div", { class: "note" });
    P.titleEls.push(ttl);
    const disc = h("div", { class: "disc glass" }, h("i", { class: "fx" }), thumb, ttl, sum, note, addButton());
    disc.addEventListener("click", (e) => e.stopPropagation());
    const xa = 32 * Math.PI / 180;
    const x = closeButton();
    x.style.cssText = `left:${Math.cos(xa) * 122}px;top:${Math.sin(xa) * 122}px`;
    const pillsBox = h("div", {}), catsBox = h("div", {});
    const orbit = h("div", { class: "orbit", style: `left:${cx}px;top:${cy}px;transform:scale(${k})` },
      h("div", { class: "ring" }), disc, catsBox, x, pillsBox);
    orbit.addEventListener("wheel", (e) => {
      e.preventDefault();
      P.spin += e.deltaY * 0.12;
      for (const spk of pillsBox.children) spk.style.transform = spokeTransform(Number(spk.dataset.angle) + P.spin, R_PILLS);
    }, { passive: false });
    wrap.append(orbit);
    P.els.push(orbit);
    P.spokes = () => pillsBox.children;
    P.noteText = null;
    const renderCats = () => {
      catsBox.replaceChildren();
      const list = cats(P.st);
      if (!list.includes(P.cat)) P.cat = list[1];
      const span = 44, first = -90 - (span * (list.length - 1)) / 2;
      list.forEach((c, i) => {
        const a = (first + i * span) * Math.PI / 180;
        const b = h("button", { class: `cat${c === P.cat ? " sel" : ""}`, text: c, style: `left:${Math.cos(a) * R_CATS}px;top:${Math.sin(a) * R_CATS}px` });
        b.addEventListener("click", (e) => { e.stopPropagation(); P.cat = c; P.render(true); });
        catsBox.append(b);
      });
    };
    P.render = (animate) => {
      renderCats();
      const opts = optionsFor(P.cat, P.st, P.pr), n = opts.length;
      const step = n <= 2 ? 180 : n <= 4 ? 90 : 360 / n, start = n <= 2 ? -90 : n <= 4 ? -135 : -90;
      spokePills(pillsBox, opts, opts.map((_, i) => start + i * step), R_PILLS, animate, () => P.render(false));
      sum.textContent = summary(P.st);
      note.textContent = probeNote(P.pr);
    };
    P.render(true);
  }

  // ---- 2. Bottom sheet: slides up with a row of chips per setting
  function buildSheet() {
    const box = h("div", { class: "panel sheet glass" });
    box.addEventListener("click", (e) => e.stopPropagation());
    const head = makeHead(true);
    const rowsHolder = h("div", {});
    const close = h("button", { class: "ghost", text: "Close" });
    close.addEventListener("click", (e) => { e.stopPropagation(); closePicker(); });
    box.append(h("i", { class: "fx" }), h("div", { class: "grab" }), head, rowsHolder, h("div", { class: "ft" }, close, addButton()));
    wrap.append(box);
    P.els.push(box);
    P.render = () => { rowsHolder.replaceChildren(rowsFor(P.st, P.pr, () => P.render(), false)); updateNotes(); };
    P.render();
  }

  // ---- 3. Popover card: a compact card next to the button, segmented controls
  function buildPop(fromRect) {
    const box = h("div", { class: "panel pop glass" });
    box.addEventListener("click", (e) => e.stopPropagation());
    const rowsHolder = h("div", {});
    box.append(h("i", { class: "fx" }), makeHead(true), rowsHolder, h("div", { class: "ft" }, addButton()));
    wrap.append(box);
    P.els.push(box);
    P.render = () => { rowsHolder.replaceChildren(rowsFor(P.st, P.pr, () => { P.render(); place(); }, true)); updateNotes(); };
    const place = () => {
      const vw = innerWidth, vh = innerHeight, w = box.offsetWidth, hh = box.offsetHeight;
      const r = fromRect || { left: vw / 2, right: vw / 2, top: vh / 2 - 20, bottom: vh / 2 + 20, width: 0, height: 40 };
      let left = r.right - w, top = r.bottom + 10, origin = "top right";
      if (top + hh > vh - 8) { top = r.top - hh - 10; origin = "bottom right"; }
      if (top < 8) { top = clampN((vh - hh) / 2, 8, vh - hh - 8); }
      left = clampN(left, 8, vw - w - 8);
      box.style.left = left + "px";
      box.style.top = top + "px";
      box.style.transformOrigin = origin;
    };
    P.render();
    place();
  }

  // ---- 4. Fan arc: a half circle of pills opens out of the button
  function buildFan(fromRect) {
    const R = 172, vw = innerWidth, vh = innerHeight;
    const k = Math.min(1, (vw - 16) / (2 * (R + 56)), (vh - 16) / (R + 140));
    let cx = fromRect ? fromRect.left + fromRect.width / 2 : vw / 2;
    let cy = fromRect ? fromRect.top + fromRect.height / 2 : vh / 2 + R / 2;
    const up = cy - (R + 70) * k >= 0 || cy + (R + 70) * k > vh;
    cx = clampN(cx, (R + 56) * k + 4, vw - (R + 56) * k - 4);
    cy = up ? clampN(cy, (R + 70) * k, vh - 70 * k) : clampN(cy, 70 * k, vh - (R + 70) * k);
    const dir = up ? -1 : 1;
    P.spin = 0;
    P.radius = R;
    const arc = h("div", { class: "arc", style: `left:${-R}px;top:${-R}px;width:${2 * R}px;height:${2 * R}px;clip-path:${up ? "inset(0 0 50% 0)" : "inset(50% 0 0 0)"}` });
    const tabs = h("div", { class: "tabs glass" });
    const sum = h("div", { class: "sm", style: "font:600 11.5px var(--font);color:var(--text);opacity:.85" });
    // the tabs and Add button sit on the side away from the pills, so nothing overlaps
    const mid = h("div", { class: "mid", style: `top:${-dir * 16}px` }, up ? sum : tabs, addButton(), up ? tabs : sum);
    const ttl = h("div", { class: "tt", text: P.target.title });
    const note = h("div", { class: "sm" });
    P.titleEls.push(ttl);
    const cap = h("div", { class: "cap glass", style: `top:${dir * (R + 44)}px` }, h("i", { class: "fx" }), ttl, note);
    const x = closeButton();
    x.style.cssText = `left:${R + 26}px;top:${dir * 4}px`;
    const pillsBox = h("div", {});
    const fan = h("div", { class: "fan", style: `left:${cx}px;top:${cy}px;transform:scale(${k})` }, arc, cap, mid, x, pillsBox);
    fan.addEventListener("click", (e) => e.stopPropagation());
    wrap.append(fan);
    P.els.push(fan);
    P.spokes = () => pillsBox.children;
    P.render = (animate) => {
      tabs.replaceChildren();
      const list = cats(P.st);
      if (!list.includes(P.cat)) P.cat = list[1];
      for (const c of list) {
        const b = h("button", { class: `tab${c === P.cat ? " sel" : ""}`, text: c });
        b.addEventListener("click", (e) => { e.stopPropagation(); P.cat = c; P.render(true); });
        tabs.append(b);
      }
      const opts = optionsFor(P.cat, P.st, P.pr), n = opts.length;
      const a0 = up ? -162 : 18, span = 144;
      const angles = n === 1 ? [up ? -90 : 90] : opts.map((_, i) => a0 + (span * i) / (n - 1));
      spokePills(pillsBox, opts, angles, R, animate, () => P.render(false));
      sum.textContent = summary(P.st);
      note.textContent = probeNote(P.pr);
    };
    P.render(true);
  }

  // ---- 5. Dock bar: one slim bar; each part opens its choices, parts magnify like the macOS Dock
  function buildDock(fromRect) {
    const vw = innerWidth, vh = innerHeight;
    const bar = h("div", { class: "dock glass" });
    bar.addEventListener("click", (e) => e.stopPropagation());
    const th = h("div", { class: "th" });
    const tu = thumbFor(P.target.url);
    if (tu) th.style.backgroundImage = `url("${tu}")`; else th.classList.add("none");
    P.onThumb = (u) => { th.style.backgroundImage = `url("${u.replace(/["\\]/g, "")}")`; th.classList.remove("none"); };
    const segs = h("div", { style: "display:flex;gap:2px;align-items:flex-end" });
    const ttl = h("span", { class: "tt", style: "font:650 12px var(--font)", text: P.target.title });
    const note = h("span", { class: "sm", style: "font:500 11.5px var(--font);color:var(--muted)" });
    P.titleEls.push(ttl);
    P.noteEls.push(note);
    P.noteText = () => "   ·   " + probeNote(P.pr);
    const cap = h("div", { class: "dcap glass", style: "white-space:nowrap;overflow:hidden;text-overflow:ellipsis" }, h("i", { class: "fx" }), ttl, note);
    bar.append(h("i", { class: "fx" }), th, segs, addButton("Add"), closeButton());
    wrap.append(bar, cap);
    P.els.push(bar, cap);
    let menu = null, menuCat = null, menuTimer = 0, below = true;

    const closeMenu = () => {
      clearTimeout(menuTimer);
      if (menu) { const m = menu; m.classList.remove("on"); setTimeout(() => m.remove(), 180); }
      menu = null; menuCat = null;
      for (const b of segs.children) b.classList.remove("open");
    };
    P.onClose = closeMenu;
    const openMenu = (segEl, cat) => {
      if (menuCat === cat && menu) return;
      closeMenu();
      menuCat = cat;
      segEl.classList.add("open");
      menu = h("div", { class: "dmenu glass" + (below ? "" : " up") });
      menu.addEventListener("click", (e) => e.stopPropagation());
      menu.addEventListener("pointerenter", () => clearTimeout(menuTimer));
      menu.addEventListener("pointerleave", () => { menuTimer = setTimeout(closeMenu, 260); });
      for (const o of optionsFor(cat, P.st, P.pr)) {
        const it = h("button", { class: `mi${o.sel ? " sel" : ""}${o.na ? " na" : ""}${o.sub ? " sub" : ""}`, title: o.na ? NA_TIP : "" },
          o.check ? h("span", { class: "chk" }) : null, h("span", { text: o.v }));
        it.addEventListener("click", (e) => {
          e.stopPropagation();
          o.act();
          const keep = cat === "Extras" || (cat === "Format" && P.st.format === "Premiere");
          renderSegs();
          if (keep) { const sEl = [...segs.children].find((b) => b.dataset.cat === cat); menuCat = null; if (sEl) openMenu(sEl, cat); }
          else closeMenu();
          updateNotes();
        });
        menu.append(it);
      }
      wrap.append(menu);
      P.els.push(menu);
      const r = segEl.getBoundingClientRect(), mw = menu.offsetWidth, mh = menu.offsetHeight;
      menu.style.left = clampN(r.left + r.width / 2 - mw / 2, 6, vw - mw - 6) + "px";
      menu.style.top = (below ? r.bottom + 8 : r.top - mh - 8) + "px";
      requestAnimationFrame(() => menu && menu.classList.add("on"));
    };
    const renderSegs = () => {
      segs.replaceChildren();
      for (const c of cats(P.st)) {
        const b = h("button", { class: "dseg" }, h("span", { class: "k", text: c }), h("span", { class: "v", text: catValue(c, P.st) }));
        b.dataset.cat = c;
        b.addEventListener("click", (e) => { e.stopPropagation(); if (menuCat === c) closeMenu(); else openMenu(b, c); });
        b.addEventListener("pointerenter", () => { clearTimeout(menuTimer); menuTimer = setTimeout(() => openMenu(b, c), 140); });
        b.addEventListener("pointerleave", () => { clearTimeout(menuTimer); menuTimer = setTimeout(() => { if (menuCat === c) closeMenu(); }, 320); });
        segs.append(b);
      }
    };
    bar.addEventListener("pointermove", (e) => {   // macOS Dock style magnification
      for (const b of segs.children) {
        const r = b.getBoundingClientRect(), d = Math.abs(e.clientX - (r.left + r.width / 2));
        b.style.transform = `scale(${1 + 0.16 * Math.max(0, 1 - d / 130)})`;
      }
    });
    bar.addEventListener("pointerleave", () => { for (const b of segs.children) b.style.transform = ""; });
    P.render = () => { renderSegs(); updateNotes(); };
    P.render();
    const w = bar.offsetWidth, hh = bar.offsetHeight;
    const r = fromRect || { left: vw / 2, right: vw / 2 + w / 2, top: vh / 2, bottom: vh / 2 };
    let top = r.bottom + 10;
    below = top + hh + 40 + 200 < vh;
    if (!below) top = r.top - hh - 10;
    if (top < 8) { top = 8; below = true; }
    const left = clampN(r.right - w, 8, vw - w - 8);
    bar.style.left = left + "px";
    bar.style.top = top + "px";
    cap.style.left = left + 6 + "px";
    cap.style.maxWidth = Math.max(220, w - 12) + "px";
    cap.style.top = (below ? top - 34 : top + hh + 8) + "px";
    if (below && top - 34 < 4) cap.style.top = top + hh + 8 + "px";
  }

  // ------------------------------------------------------------------ selection mode (many videos, one set of options)
  const SEL_KEY = "__vd_selection";
  let sel = { on: false, items: [], opts: null, min: false };
  try {
    const saved = parse(sessionStorage.getItem(SEL_KEY) || "null");
    if (saved && Array.isArray(saved.items)) sel = Object.assign(sel, saved);
  } catch (e) { /* storage blocked */ }
  const saveSel = () => { try { sessionStorage.setItem(SEL_KEY, stringify(sel)); } catch (e) { /* ignore */ } };
  const inSel = (url) => sel.items.some((i) => keyOf(i.url) === keyOf(url));
  let selPanel = null, selList = null, selRows = null, selCount = null, selAdd = null, sbPool = [], sbRaf = 0;

  function selToggle(item) {
    const k = keyOf(item.url);
    const at = sel.items.findIndex((i) => keyOf(i.url) === k);
    if (at >= 0) sel.items.splice(at, 1);
    else sel.items.push({ url: cleanUrl(item.url), title: clean(item.title).slice(0, 160) || item.url, thumb: thumbFor(item.url) });
    saveSel();
    renderSel();
    placeSelButtons();
  }
  function selStart() {
    if (!ensureUI()) return;
    closePicker(true);
    sel.on = true;
    sel.min = false;
    if (!sel.opts) sel.opts = Object.assign({}, defaults);
    saveSel();
    renderSel();
    placeSelButtons();
    updateInline();
  }
  function selStop() {
    sel.on = false;
    saveSel();
    if (selPanel) selPanel.classList.remove("on");
    placeSelButtons();
    updateInline();
  }
  function selAll() {
    for (const it of collectItems(1000)) if (!inSel(it.url)) sel.items.push({ url: it.url, title: it.title || it.url, thumb: thumbFor(it.url) });
    saveSel();
    renderSel();
    placeSelButtons();
  }
  function selSend() {
    if (!sel.items.length) return;
    send("addmany", { items: sel.items.map((i) => ({ url: i.url, title: i.title })), opts: pickOpts(sel.opts) });
    sel.items = [];
    saveSel();
    selStop();
  }
  function renderSel() {
    if (!ensureUI()) return;
    if (!selPanel) {
      selCount = h("span", { class: "n", text: "0" });
      const minB = h("button", { class: "ib", title: "Minimise" }, icon(ICON_MIN, 14));
      minB.addEventListener("click", () => { sel.min = !sel.min; saveSel(); renderSel(); });
      const xB = h("button", { class: "ib", title: "Leave selection mode" }, icon(ICON_X, 14));
      xB.addEventListener("click", () => selStop());
      const allB = h("button", { class: "ghost", text: "Select all on page" });
      allB.addEventListener("click", selAll);
      const clrB = h("button", { class: "ghost", text: "Clear" });
      clrB.addEventListener("click", () => { sel.items = []; saveSel(); renderSel(); placeSelButtons(); });
      selList = h("div", { class: "sl" });
      selRows = h("div", {});
      selAdd = h("button", { class: "add" }, icon(ICON_PLUS, 16), h("span", { text: "Add to queue" }));
      selAdd.addEventListener("click", selSend);
      selPanel = h("div", { class: "selpanel glass" }, h("i", { class: "fx" }),
        h("div", { class: "sh" }, h("span", { class: "tt", text: "Selection" }), selCount, minB, xB),
        h("div", { class: "sbody" }, h("div", { class: "stools" }, allB, clrB), selList,
          h("div", { class: "rl", text: "Options for every video in the list", style: "margin-top:6px" }), selRows, selAdd));
      selPanel.addEventListener("wheel", (e) => e.stopPropagation(), { passive: true });
      wrap.append(selPanel);
      selPanel._min = minB;
    }
    selPanel.classList.toggle("min", !!sel.min);
    selPanel._min.replaceChildren(icon(sel.min ? ICON_MAX : ICON_MIN, 14));
    selCount.textContent = String(sel.items.length);
    selList.replaceChildren();
    if (!sel.items.length) {
      selList.append(h("div", { class: "se", text: "Press + Add to list on the videos you want. Everything here is downloaded with the options below." }));
    }
    for (const it of sel.items) {
      const th = h("div", { class: "th" });
      if (it.thumb) th.style.backgroundImage = `url("${it.thumb}")`;
      const rm = h("button", { class: "ib", title: "Remove" }, icon(ICON_X, 13));
      rm.addEventListener("click", () => selToggle(it));
      selList.append(h("div", { class: "si" }, th, h("div", { class: "tx", text: it.title }), rm));
    }
    if (!sel.opts) sel.opts = Object.assign({}, defaults);
    selRows.replaceChildren(rowsFor(sel.opts, null, () => { saveSel(); renderSel(); }, false));
    selAdd.querySelector("span").textContent = sel.items.length ? `Add ${sel.items.length} to queue` : "Add to queue";
    selAdd.classList.toggle("busy", !sel.items.length);
    if (sel.on) requestAnimationFrame(() => selPanel.classList.add("on"));
  }

  function placeSelButtons() {
    if (!wrap) return;
    if (!sel.on) { for (const b of sbPool) b.style.display = "none"; return; }
    const vw = innerWidth, vh = innerHeight, best = new Map();
    const links = document.getElementsByTagName("a");
    for (let i = 0; i < links.length; i++) {
      const a = links[i], u = a.href;
      if (!u || !isVideoUrl(u) || isPlaylistOnly(u)) continue;
      const r = a.getBoundingClientRect();
      if (r.width < 100 || r.height < 50 || r.bottom < 30 || r.top > vh || r.right < 0 || r.left > vw) continue;
      const key = keyOf(u), prev = best.get(key);
      if (!prev || r.width * r.height > prev.r.width * prev.r.height) best.set(key, { a, r, url: cleanUrl(u) });
      if (best.size >= 80) break;
    }
    let n = 0;
    for (const v of best.values()) {
      if (selPanel && !sel.min && v.r.left < 330 && v.r.right < 330) continue;   // hidden behind the list
      let b = sbPool[n];
      if (!b) {
        b = h("div", { class: "sb glass", role: "button" }, h("i", { class: "fx" }), h("span", { class: "ic" }), h("span", { class: "l" }));
        b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); if (b._d) selToggle(b._d); });
        wrap.append(b);
        sbPool.push(b);
      }
      const on = inSel(v.url);
      b._d = { url: v.url, title: titleOf(v.a) };
      b.classList.toggle("in", on);
      b.querySelector(".ic").replaceChildren(icon(on ? ICON_CHECK : ICON_PLUS, 14));
      b.querySelector(".l").textContent = on ? "Added" : "Add to list";
      b.style.display = "flex";
      b.style.left = (Math.max(v.r.left, 0) + 8) + "px";
      b.style.top = (Math.max(v.r.top, 0) + 8) + "px";
      n++;
    }
    for (; n < sbPool.length; n++) sbPool[n].style.display = "none";
  }
  function queueSB() {
    if (!sel.on || sbRaf) return;
    sbRaf = requestAnimationFrame(() => { sbRaf = 0; placeSelButtons(); });
  }

  // "Start a selection" next to the playlist's three-dot menu on YouTube
  let inlineHost = null, inlineWrap = null, inlineBtn = null;
  function updateInline() {
    if (!inlineBtn) return;
    inlineBtn.classList.toggle("on", sel.on);
    inlineBtn.querySelector("span").textContent = sel.on ? "Selecting..." : "Start a selection";
  }
  function placeInline() {
    const onPlaylist = /(^|\.)youtube\.com$/i.test(location.hostname) && /^\/playlist/.test(location.pathname);
    if (!onPlaylist) { if (inlineHost) { inlineHost.remove(); inlineHost = null; } return false; }
    if (inlineHost && inlineHost.isConnected) return true;
    const header = document.querySelector("yt-page-header-renderer, yt-page-header-view-model, ytd-playlist-header-renderer");
    const row = header && (header.querySelector("yt-flexible-actions-view-model") || header.querySelector("#top-level-buttons-computed")
      || header.querySelector(".metadata-buttons-wrapper") || header.querySelector("ytd-menu-renderer"));
    if (!row) return false;
    inlineHost = mkEl.call(document, "vd-inline");
    inlineHost.style.cssText = "display:inline-flex;align-items:center;margin-left:8px;vertical-align:middle;flex:none;";
    const r = attachShadow.call(inlineHost, { mode: "closed" });
    sheetFor(r);
    inlineWrap = h("div", { class: themeClass() });
    inlineBtn = h("div", { class: "inl glass", role: "button", title: "Pick videos from this playlist and download them together" },
      h("i", { class: "fx" }), icon(ICON_SEL, 17), h("span", { text: "Start a selection" }));
    inlineBtn.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); if (sel.on) selStop(); else selStart(); });
    inlineWrap.append(inlineBtn);
    r.append(inlineWrap);
    row.append(inlineHost);
    updateInline();
    return true;
  }

  // ------------------------------------------------------------------ toast
  let toastTimer = 0;
  function toast(text, kind) {
    if (!ensureUI()) return;
    toastEl.className = `toast glass ${kind || ""}`;
    toastEl.querySelector(".msg").textContent = text;
    requestAnimationFrame(() => toastEl.classList.add("on"));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("on"), 2800);
  }

  // The extension asks the PC to open the app (registered as videodownloader:// by the app).
  function launchApp() {
    toast("Opening Video Downloader...", "warn");
    try {
      const a = mkEl.call(document, "a");
      a.href = "videodownloader://open";
      a.style.display = "none";
      document.documentElement.append(a);
      a.click();
      a.remove();
    } catch (e) { /* ignore */ }
  }

  // ------------------------------------------------------------------ messages from the app / extension
  function receive(m) {
    if (!m || typeof m !== "object") return;
    if (m.t === "defaults") {
      const d = m.data || {};
      Object.assign(defaults, d.opts || {});
      if (d.ui) applyUI(d.ui);
      if (typeof m.dark === "boolean") setDark(m.dark);
    } else if (m.t === "look") setDark(m.dark);
    else if (m.t === "probe") onProbe(m.data);
    else if (m.t === "toast") toast(m.text, m.kind);
    else if (m.t === "open") openPicker({ url: cleanUrl(m.url || location.href), title: m.title || clean(document.title) }, null);
    else if (m.t === "select") { if (sel.on) selStop(); else selStart(); }
    else if (m.t === "launch") launchApp();
  }
  if (WV) {
    onHostMessage("message", (e) => {
      const d = e.data;
      if (typeof d !== "string" || d.slice(0, 4) !== "VD1:") return;
      try { receive(parse(d.slice(4))); } catch (err) { /* ignore */ }
    });
  } else {
    EXT.onMessage.addListener((m) => { if (m && m.vd) receive(m); });
  }

  // ------------------------------------------------------------------ page scan: counter, pills, url changes
  let lastSig = "", lastHref = "", ppTimer = 0, spTimer = 0, spShown = false;
  function scan() {
    try {
      const items = collectItems(400);
      const sig = items.length + "|" + (items[0] ? items[0].url : "") + "|" + (items[1] ? items[1].url : "") + "|" + location.href;
      if (sig !== lastSig) {
        lastSig = sig;
        send("videos", { count: items.length, items: items.slice(0, 60), page: pageIsVideo() });
      }
      const inline = placeInline();
      if (location.href !== lastHref) {
        lastHref = location.href;
        if (WV) send("nav", {});
        if (P) closePicker();
        if (ensureUI()) {
          const on = HOVER && pageIsVideo();
          pp.querySelector(".lbl").textContent = isPlaylistOnly(location.href) ? "Download playlist" : "Download this video";
          pp.classList.toggle("on", on);
          pp.classList.remove("mini");
          clearTimeout(ppTimer);
          if (on) ppTimer = setTimeout(() => pp.classList.add("mini"), 4500);
          spShown = false;
        }
      }
      if (wrap) {
        const want = HOVER && !inline && !sel.on && items.length >= 3;
        sp.classList.toggle("on", want);
        sp.style.bottom = pp.classList.contains("on") ? "72px" : "18px";
        if (want && !spShown) { spShown = true; sp.classList.remove("mini"); clearTimeout(spTimer); spTimer = setTimeout(() => sp.classList.add("mini"), 4500); }
      }
      if (sel.on) { renderSelIfNeeded(); placeSelButtons(); }
    } catch (e) { /* a page must never break because of us */ }
  }
  function renderSelIfNeeded() { if (!selPanel || !selPanel.classList.contains("on")) renderSel(); }

  const start = () => {
    send("hello", {});
    scan();
    setInterval(scan, 1500);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
})();
