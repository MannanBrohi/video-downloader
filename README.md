<p align="center">
  <img src="docs/img/logo.png" width="104" alt="Kilopo logo">
</p>

<h1 align="center">Kilopo</h1>

<p align="center">
  A fast Windows app for downloading video and audio up to 8K.<br>
  Smooth GPU-drawn window, built-in browser, browser extension, Premiere-ready files and five themes.
</p>

<p align="center">
  <a href="../../releases/latest/download/Kilopo-Setup.exe"><b>⬇ Download for Windows</b></a> &nbsp;·&nbsp;
  <a href="#install">Install</a> &nbsp;·&nbsp;
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#browser-extension">Browser extension</a> &nbsp;·&nbsp;
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <a href="../../releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/MannanBrohi/kilopo?style=flat-square&label=version&color=0A84FF"></a>
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0A84FF?style=flat-square">
  <img alt="Up to 8K" src="https://img.shields.io/badge/quality-up%20to%208K-30D158?style=flat-square">
  <img alt="Powered by yt-dlp" src="https://img.shields.io/badge/powered%20by-yt--dlp-FF9F0A?style=flat-square">
  <img alt="WebView2" src="https://img.shields.io/badge/UI-WebView2-5E5CE6?style=flat-square">
</p>

<p align="center">
  <img src="docs/img/app.jpg" alt="Kilopo main window" width="920">
</p>

## Features

| | |
|---|---|
| **Paste and go** | Paste a link and Kilopo fetches the title, length and best quality straight away. Video up to 8K as MP4 or MKV, or audio as MP3, M4A, WAV or FLAC. |
| **Fast downloads** | Split, multi-connection downloads with live speed, time left and a speed graph for the last minute. |
| **Smooth window** | The window is drawn on your graphics card by Microsoft Edge WebView2, so scrolling, resizing, the divider and every animation stay fluid. |
| **Windows 11 blur** | Acrylic or Mica: your desktop shows softly blurred behind the window. Windows draws it itself, so it costs no speed. |
| **Your queue, your way** | Run 1 to 5 downloads at once. Let them start by themselves, or switch Auto-start off and press **Start queue** when you're ready. |
| **Premiere ready** | Converts to H.264, HEVC or ProRes that opens in every Premiere version, with optional proxy files. |
| **Built-in browser** | A home page with Google search, YouTube and your favourite sites. Browse anything, hover a video and press the download button. |
| **Playlists** | Pick exactly which videos you want, with search, Select all and an "already downloaded" marker. |
| **Selection mode** | On a playlist page press **Start a selection**, tick the videos, set the options once and add them all. |
| **Five picker styles** | Ring, Bottom sheet, Fan arc, Dock bar or Popover card. |
| **Five themes** | Liquid Glass, Classic, Windows 11, Retro and Cyber, each in light and dark. Changes apply instantly. |
| **Browser extension** | The same button and picker on every site in Chrome, Edge and Brave. It opens Kilopo by itself when it's closed. |
| **Also** | Clips (start and end time), subtitles, SponsorBlock, presets, schedules, history with search, tray icon, automatic app updates. |

### Playlists

<p align="center"><img src="docs/img/playlist.jpg" alt="Choosing videos from a playlist" width="920"></p>

### Settings

Everything lives in one sheet that slides over the window: look, downloads, video and audio, browser, network, schedule and more.

<p align="center"><img src="docs/img/settings.jpg" alt="Settings" width="920"></p>

### The download picker

Hover any video or video link and press the round button. Pick the type, quality (qualities the video doesn't have are crossed out), format and extras, then **Add to queue**.

<p align="center"><img src="docs/img/picker-styles.jpg" alt="The five picker styles" width="900"></p>

### Selection mode

<p align="center"><img src="docs/img/selection.jpg" alt="Selecting videos from a playlist page" width="760"></p>

### Themes

<p align="center"><img src="docs/img/themes.jpg" alt="Liquid Glass, Classic, Windows 11, Retro, Cyber and Liquid Glass light" width="920"></p>

## Install

1. Download **[Kilopo-Setup.exe](../../releases/latest/download/Kilopo-Setup.exe)** (the [latest version](../../releases/latest)).
2. Run it. Everything the app needs is inside, and it adds a Start menu shortcut.

**Updates:** Kilopo checks for new versions by itself and offers to install them (Settings → Advanced → Check for app update). Your settings, queue and history are kept.

**Used Video Downloader or Klip before?** That was this app under its old names. Installing Kilopo updates it in place and keeps everything.

<details>
<summary>Build it yourself from the source code</summary>

Download the [source code](../../archive/refs/heads/main.zip), extract it and double-click **`command.bat`**. It installs Python, ffmpeg, deno and the WebView2 engine, builds the app and installs it. The first run takes about 5–10 minutes.

To publish your own copy: `command.bat` makes the installer (`output\Kilopo-Setup.exe`), then **`publish.bat`** uploads the code, the website and that version to GitHub.
</details>

## Browser extension

1. In Kilopo open **Settings → Browser → Open folder**.
2. In Chrome, Edge or Brave open the extensions page, turn on **Developer mode**, press **Load unpacked** and choose that folder.
3. The first time you add a video, the browser asks to open Kilopo. Tick **Always allow**. Kilopo then asks you once to allow the extension.

The extension works even when the app is closed: adding a video opens Kilopo in the tray and puts the video in the queue.

## FAQ

**Which sites work?** Everything [yt-dlp supports](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md): YouTube, Vimeo, TikTok, Instagram, X, Facebook, Twitch, Reddit and many more.

**Where are files saved?** In `Downloads\Kilopo` by default. Change it under *Save to* in the main window.

**I don't see the blur.** It needs Windows 11 (22H2 or newer) and Settings → General → Window blur set to Acrylic or Mica. Windows also turns the blur into a flat colour while the window isn't focused.

**The window looks like the old one.** Kilopo falls back to its classic window if WebView2 is missing. Run `command.bat` again, or install the Microsoft Edge WebView2 Runtime. You can also choose the window under Settings → General → Window.

## Please download responsibly

Only download videos you own or have permission to save, and follow the terms of the sites you use.

## Credits

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [pywebview](https://pywebview.flowrl.com) with Microsoft Edge WebView2, and [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter).
