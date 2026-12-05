<p align="center">
  <img src="docs/img/logo.png" width="96" alt="Video Downloader logo">
</p>

<h1 align="center">Video Downloader</h1>

<p align="center">
  A fast, good-looking Windows app for downloading videos and audio, with a built-in browser,<br>
  a browser extension, Premiere-ready files and five themes.
</p>

<p align="center">
  <a href="../../releases/latest/download/VideoDownloader-Setup.exe"><b>⬇ Download for Windows</b></a> &nbsp;·&nbsp;
  <a href="#install">Install</a> &nbsp;·&nbsp;
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#browser-extension">Browser extension</a> &nbsp;·&nbsp;
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <a href="../../releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/MannanBrohi/video-downloader?style=flat-square&label=version&color=0A84FF"></a>
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0A84FF?style=flat-square">
  <img alt="Up to 8K" src="https://img.shields.io/badge/quality-up%20to%208K-30D158?style=flat-square">
  <img alt="Powered by yt-dlp" src="https://img.shields.io/badge/powered%20by-yt--dlp-FF9F0A?style=flat-square">
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%E2%80%933.13-5E5CE6?style=flat-square">
</p>

<p align="center">
  <img src="docs/img/app.jpg" alt="Video Downloader main window" width="900">
</p>

## Features

| | |
|---|---|
| **Paste and go** | Paste a link and its details load straight away. Up to 8K, MP4 / MKV, or audio as MP3, M4A, WAV or FLAC. |
| **Fast** | Split, multi-connection downloads (IDM style) with live speed, ETA and a speed graph. |
| **Premiere ready** | Converts to H.264, HEVC or ProRes that opens in every Premiere version, with optional proxy files. |
| **Queue your way** | Several downloads at once. Start automatically, or turn that off and press **Start queue** when you're ready. |
| **Built-in browser** | Opens on a home page with Google search, YouTube and tiles for the big social sites. Browse anything, hover a video and press the download button. |
| **Selection mode** | On a playlist, press **Start a selection**, tick the videos you want, set the options once and add them all. |
| **Five picker styles** | Ring, Bottom sheet, Fan arc, Dock bar or Popover card. |
| **Smooth window** | The main window is drawn by Microsoft Edge WebView2 on the graphics card, so scrolling, dragging and animations stay fluid. Settings and the playlist picker open inside it too. The older window is still there under Settings > General > Window. |
| **Windows 11 blur** | Acrylic or Mica: the desktop shows softly blurred behind the window. Windows draws it, so the app stays just as fast. |
| **Five themes** | Liquid Glass, Classic, Windows 11, Retro and Cyber, each in light and dark. Theme changes apply right away. |
| **Browser extension** | The same download button and picker on every site in Chrome, Edge and Brave. It opens the app by itself. |
| **Also** | Clips (start and end time), playlists, subtitles, SponsorBlock, presets, schedules, history, tray icon. |

### The download picker

Hover any video or video link and press the round button. Pick the type, quality (qualities the video doesn't have are crossed out), format and extras, then **Add to queue**.

<p align="center"><img src="docs/img/picker-styles.jpg" alt="The five picker styles" width="900"></p>

### Selection mode

<p align="center"><img src="docs/img/selection.jpg" alt="Selecting videos from a playlist" width="760"></p>

### Themes

<p align="center"><img src="docs/img/themes.jpg" alt="App themes" width="900"></p>

## Install

1. Download **[VideoDownloader-Setup.exe](../../releases/latest/download/VideoDownloader-Setup.exe)** (the [latest version](../../releases/latest)).
2. Run it. Everything the app needs is inside; it adds a Start-menu shortcut.

**Updates:** the app checks this page for new versions by itself and offers to install them (Settings → Advanced → Check for app update). Your settings and unfinished queue are kept.

<details>
<summary>Build it yourself from the source code</summary>

Download the [source code](../../archive/refs/heads/main.zip), extract it and double-click **`command.bat`**. It installs Python, ffmpeg, deno and the browser engine, builds the app and installs it. The first run takes about 5–10 minutes. To publish: `command.bat` makes the app version (`output\VideoDownloader-Setup.exe`), then **`publish.bat`** uploads the code, the website and that version.
</details>

## Browser extension

1. In the app open **Settings → Browser → Open folder**.
2. In Chrome / Edge / Brave open the extensions page, turn on **Developer mode**, press **Load unpacked** and choose that folder.
3. The first time you add a video, the browser asks to open Video Downloader. Tick **Always allow**. The app then asks you once to allow the extension.

The extension works even when the app is closed: adding a video opens the app in the tray and puts the video in the queue.

## FAQ

**Which sites work?** Everything [yt-dlp supports](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md): YouTube, Vimeo, TikTok, Instagram, X, Facebook, Twitch, Reddit and many more.

**Where are files saved?** In your Downloads folder by default. Change it under *Save to* in the main window.

**The built-in browser says a part is missing.** Run `command.bat` again; it installs Microsoft Edge WebView2 and pywebview.

## Please download responsibly

Only download videos you own or have permission to save, and follow the terms of the sites you use.

## Credits

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) and [pywebview](https://pywebview.flowrl.com).
