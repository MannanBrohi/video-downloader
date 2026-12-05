VIDEO DOWNLOADER - installer edition
====================================
ONE command does everything:   double-click  command.bat
(the window shows what your PC already has, live download bars with speed and ETA,
 and ffmpeg / deno download in split pieces over 16 connections like IDM; first run needs internet, roughly 5-10 minutes; run it again any time to update everything
 and reinstall cleanly - your settings and unfinished queue are kept)

FEATURES
- Two-pane window: download controls on the left, Queue, History and Browser on the right.
- Settings window (button top-left, or Ctrl+,): General, Downloads, Video & Audio, Premiere, Workflow, Schedule,
  Browser, Network, Advanced.
- Download a clip only: set a start and end time and only that part is downloaded.
- Speed limit, retries, timeout, proxy, cookies file, IPv4 mode, file name templates, auto folders,
  clipboard watching, light / dark / system appearance, download history with Play / Show.
- Premiere Pro format: Format > Premiere. Premiere cannot play AV1 / VP9 (what YouTube uses above 1080p).
    H.264 (default)  plays everywhere; files that are already H.264 + AAC are only re-wrapped (seconds)
    HEVC             smaller files for 4K / 8K
    ProRes           smoothest editing, big files, saved as .mov
  Above 4K, H.264 is impossible, so HEVC is used automatically.
  Conversion uses your GPU (NVIDIA / Intel / AMD) when available, otherwise the CPU.
  Output is constant-frame-rate with AAC audio, named "... [Premiere].mp4".
- Turbo speed: IDM-style - every file is split into pieces fetched over up to 16 connections at once,
  with resume. If a site refuses it, the app quietly falls back to the normal downloader.
- Queue: add as many links as you like; choose 1-4 downloads at the same time; pause / resume /
  retry / remove each one. The queue survives closing the app.
- Playlists and channels: press Playlist (or just paste a playlist link and press Download), tick
  the videos you want, add them to the queue. They go into a folder named after the playlist.
- Extras: subtitles, thumbnail + metadata embedding, cookies from your browser (fixes "confirm you're
  not a bot"), shut down / play a sound when the queue finishes, automatic yt-dlp updates.

WORKFLOW FEATURES (all in Settings, Ctrl+,)
- Premiere > Match your project: HDR to SDR, frame rate, resolution (letterboxed), loudness normalization.
- Premiere > Proxies: a small <name>_Proxy.mp4 in a Proxies folder, ready for Attach Proxies.
- Presets: set things up, press Save next to Preset (it remembers the save folder, so one preset per project).
- Workflow: send finished files (and proxies) to your project folder, skip videos already downloaded,
  write Sources.txt credits, tray icon + notifications, minimize to tray.
- Schedule: night-mode window and a daytime speed limit.
- Browser extension: Settings > Browser shows the folder to load with "Load unpacked" in Chrome / Edge / Brave.
  Then right-click any page or link > "Send to Video Downloader".
- Audio: MP3, M4A, WAV, FLAC (48 kHz); optional thumbnail image next to the video.
- App updates: enter a GitHub repository in Settings > Advanced (release asset: VideoDownloader-Setup.exe,
  tag like v2026.12.1.0900) or install an update from a file. Updating replaces the old version.

BUILT-IN BROWSER (Browser tab) AND THE BROWSER EXTENSION
- The Browser tab is a small browser inside the app (Microsoft Edge WebView2). The extension brings the same
  download button, picker and selection list to Chrome, Edge and Brave.
- Hover a video, a thumbnail or a video link: a round download button appears (it opens to the left).
  Click it and pick Type, Quality (qualities the video does not have are crossed out), Format / Premiere
  codec and Extras, then Add to queue. Enter adds, Esc closes.
- Picker styles (Settings > Browser > Picker style): Ring (pills orbit the video; the mouse wheel spins it),
  Bottom sheet, Fan arc, Dock bar (parts magnify like the macOS Dock) and Popover card.
- Selection mode: on a YouTube playlist press "Start a selection" next to the playlist's three-dot menu
  (on other pages use the "Select videos" pill or the extension). Every video gets "+ Add to list"; the
  floating list on the left has one set of options for all of them, "Select all on page", and
  "Add N to queue".
- The extension works when the app is closed: adding a video opens the app in the tray and queues it.
  The popup has a Connect button. The first time, the browser asks to open Video Downloader (tick
  Always allow) and the app asks you to allow the extension.
  Install: Settings > Browser > Open folder, then in the browser's extensions page turn on Developer mode,
  Load unpacked, and pick that folder. After an update press the extension's reload arrow.
- In the Browser tab, the "N videos" button lists every video link on the page. Wide view hides the left side.
- Sign-ins are kept. Settings > Browser: home page, inside the app or its own window, hover button,
  restart the browser, clear browsing data.

QUEUE
- "Start downloads automatically" (above the queue): on = a video starts as soon as it is added.
  Off = videos wait and a "Start queue" button appears; press it to start them all.
- Paste puts the link in and fetches its details at once ("Fetch Video" does the same by hand).
- Only one copy of the app runs; opening it again brings the window forward.

THEMES (Settings > General > Look)
- Liquid Glass (default): frosted panels, rim highlights, capsule buttons. The download ring in the browser
  uses real refraction and blur.
- Classic: the original look of the app.   Windows 11: Fluent / Mica style.   Retro: paper and ink.
  Cyber: neon on black.  Every theme has light and dark (Appearance).
- Window glass: your desktop, blurred, shows live behind the main window (Windows 10 / 11). Auto = on for
  Liquid Glass and Windows 11. Text always sits on solid panels, so it stays readable. Clicks on the
  see-through gaps go to the window behind. While the browser is docked, the window turns solid.
- A new theme or glass setting is used after a restart (the app offers to restart).

TIPS
- MP4 = most compatible, MKV = safest for 4K/8K when you do not need Premiere.
- Turn Turbo off or lower Connections if a site complains.
- Windows SmartScreen may warn about the unsigned installer: More info > Run anyway.
- Only download content you have the right to download.
