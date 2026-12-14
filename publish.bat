@echo off
setlocal
title Publish Kilopo to GitHub
cd /d "%~dp0"
set "REPO=kilopo"
rem the repository used to be called video-downloader; it is renamed once (GitHub keeps old links working)
set "OLDREPO=video-downloader"
set "DESC=Kilopo: fast Windows video downloader up to 8K. Smooth WebView2 window, Windows 11 blur, built-in browser, browser extension, playlists, Premiere-ready files, five themes."
echo.
echo  Publish Kilopo to GitHub
echo  ==================================
echo  This creates the repository "%REPO%" on your GitHub account, uploads everything
echo  turns on the website (GitHub Pages) and publishes the app version that command.bat made
echo  as a Release. For a new version: run command.bat first, then this.
echo.

where git >nul 2>nul || (
  echo  Installing Git ...
  winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
)
where gh >nul 2>nul || (
  echo  Installing GitHub CLI ...
  winget install --id GitHub.cli -e --silent --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;%ProgramFiles%\GitHub CLI"
)
where git >nul 2>nul || (echo  Git is missing. Install it from https://git-scm.com and run this again.& pause & exit /b 1)
where gh  >nul 2>nul || (echo  GitHub CLI is missing. Install it from https://cli.github.com and run this again.& pause & exit /b 1)

gh auth status >nul 2>nul || (
  echo  Sign in to GitHub in the browser window that opens ...
  gh auth login --web --git-protocol https || (pause & exit /b 1)
)
for /f "delims=" %%u in ('gh api user --jq .login') do set "GHUSER=%%u"
echo  Signed in as %GHUSER%
echo.

rem ---- rename the old repository (video-downloader) to the new name, once
gh repo view "%GHUSER%/%REPO%" >nul 2>nul
if not errorlevel 1 goto named
gh repo view "%GHUSER%/%OLDREPO%" >nul 2>nul
if errorlevel 1 goto named
echo  Renaming github.com/%GHUSER%/%OLDREPO% to %REPO% ...
gh repo rename "%REPO%" -R "%GHUSER%/%OLDREPO%" --yes || (pause & exit /b 1)
:named

rem ---- the app's own repository, built into the app so installed copies can update themselves
set "NEWREPO=0"
>"assets\update_repo.txt" echo %GHUSER%/%REPO%
powershell -NoProfile -Command "$f='README.md'; $t=[IO.File]::ReadAllText($f).Replace('{{REPO}}','%GHUSER%/%REPO%'); [IO.File]::WriteAllText($f,$t)"

rem ---- the installer is made by command.bat; this script only publishes it
set "SETUP=%~dp0output\Kilopo-Setup.exe"
if not exist "%SETUP%" (
  echo  No app version found yet. Run command.bat first - it makes output\Kilopo-Setup.exe -
  echo  then run publish.bat again.
  pause
  exit /b 1
)
set "BUILTREPO="
if exist "output\update_repo.txt" set /p BUILTREPO=<"output\update_repo.txt"
rem a build that still points at the old name is fine: GitHub forwards it to the renamed repository
if /i not "%BUILTREPO%"=="%GHUSER%/%REPO%" if /i not "%BUILTREPO%"=="%GHUSER%/%OLDREPO%" set "NEWREPO=1"

:source
if not exist ".git" git init -b main >nul
git config core.autocrlf false
git config core.safecrlf false
git config user.name  >nul 2>nul || git config user.name "%GHUSER%"
git config user.email >nul 2>nul || git config user.email "%GHUSER%@users.noreply.github.com"
gh auth setup-git >nul 2>nul
git add -A
git commit -m "Update Kilopo" >nul 2>nul

rem ---- make sure the repository exists on GitHub (it is created again if it was deleted)
gh repo view "%GHUSER%/%REPO%" >nul 2>nul
if not errorlevel 1 goto haverepo
echo  Creating github.com/%GHUSER%/%REPO% ...
gh repo create "%GHUSER%/%REPO%" --public --description "%DESC%" || (pause & exit /b 1)
rem a brand-new repository has no old releases, so the version can be published again
:haverepo
git remote remove origin >nul 2>nul
git remote add origin "https://github.com/%GHUSER%/%REPO%.git"
echo  Uploading the source code ...
git push -u origin main --force || (pause & exit /b 1)

:pages
echo  Updating the description, topics and website ...
gh repo edit "%GHUSER%/%REPO%" --description "%DESC%" --homepage "https://%GHUSER%.github.io/%REPO%/" >nul 2>nul
gh repo edit "%GHUSER%/%REPO%" --add-topic kilopo --add-topic video-downloader --add-topic youtube-downloader --add-topic yt-dlp --add-topic windows --add-topic webview2 --add-topic premiere-pro --add-topic browser-extension >nul 2>nul
gh api -X POST "repos/%GHUSER%/%REPO%/pages" -f "source[branch]=main" -f "source[path]=/docs" >nul 2>nul
gh api -X PUT "repos/%GHUSER%/%REPO%/pages" -f "source[branch]=main" -f "source[path]=/docs" >nul 2>nul

rem ---- publish the app version as a GitHub Release (the Download buttons and the in-app updater use it)
set "VER="
if exist "output\version.txt" set /p VER=<"output\version.txt"
rem older builds did not save version.txt: read it from the installer itself
if "%VER%"=="" for /f "delims=" %%v in ('powershell -NoProfile -Command "$i=Get-Item -LiteralPath $env:SETUP; $v=$i.VersionInfo.ProductVersion; if (-not $v -or $v -match '^0[.0]*$') { $v=$i.LastWriteTime.ToString('yyyy.M.d.HHmm') }; $v.Trim()"') do set "VER=%%v"
if "%VER%"=="" (echo  No version number found - skipping the release.& goto done)
gh release view "v%VER%" >nul 2>nul
if not errorlevel 1 (echo  Version %VER% is already published.& goto done)
echo  Publishing app version %VER% ...
gh release create "v%VER%" "%SETUP%#Kilopo-Setup.exe" --title "Kilopo %VER%" --latest --notes-file "release-notes.md" || (pause & exit /b 1)

:done
if "%NEWREPO%"=="1" (
  echo.
  echo  Note: this app version was made before it knew its GitHub address, so installed copies
  echo  will not find updates by themselves. Run command.bat once more, then publish.bat again.
)
echo.
echo  Done.
echo    Repository: https://github.com/%GHUSER%/%REPO%
echo    Download:   https://github.com/%GHUSER%/%REPO%/releases/latest
echo    Website:    https://%GHUSER%.github.io/%REPO%/   (ready in about a minute)
echo.
start "" "https://github.com/%GHUSER%/%REPO%"
pause
