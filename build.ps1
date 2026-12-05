# Video Downloader - one-command build / install / update.
#   0) checks what this PC already has   1) Python   2) ffmpeg + deno (split, IDM-style downloads) + WebView2
#   3) self-contained app folder   4) Inno Setup   5) compile installer   6) replace old app with new
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$work    = Join-Path $root 'build'
$stage   = Join-Path $work 'stage'
$cache   = Join-Path $root 'cache'
$tools   = Join-Path $cache 'tools'
$out     = Join-Path $root 'output'
$appGuid = '6B1F4C2E-9A3D-4F7B-8C55-2D0E7A91B3F4'
$version = Get-Date -Format 'yyyy.M.d.HHmm'
$uninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{$appGuid}_is1"
$script:pyExe = $null
$clock = [Diagnostics.Stopwatch]::StartNew()

function Say($m, $c = 'Gray') { Write-Host $m -ForegroundColor $c }
function Step($m)             { Write-Host ''; Write-Host $m -ForegroundColor Cyan }
function Line($name, $status, $color) {
    Write-Host ('   {0,-14}' -f $name) -NoNewline
    Write-Host $status -ForegroundColor $color
}

# ---------------------------------------------------------------------- download helpers (with progress bars)
function Show-Bar($done, $total, $speed) {
    $w = 28
    $f = 0
    if ($total -gt 0) { $f = [math]::Min(1.0, $done / $total) }
    $filled = [int]($w * $f)
    $bar = ('#' * $filled) + ('-' * ($w - $filled))
    $eta = '--:--'
    if ($speed -gt 1 -and $total -gt 0) { $eta = [TimeSpan]::FromSeconds(($total - $done) / $speed).ToString('mm\:ss') }
    $line = "`r      [{0}] {1,5:N1}%  {2,6:N1}/{3:N1} MB  {4,5:N1} MB/s  ETA {5}   " -f $bar, ($f * 100), ($done / 1MB), ($total / 1MB), ($speed / 1MB), $eta
    Write-Host $line -NoNewline
}

# one connection, with a progress bar (used for small files and as a fallback)
function Download-Bar($url, $file) {
    try {
        $req = [System.Net.HttpWebRequest]::Create($url)
        $req.UserAgent = 'VideoDownloader'
        $req.AllowAutoRedirect = $true
        $resp = $req.GetResponse()
        $total = $resp.ContentLength
        $in = $resp.GetResponseStream()
        $outFs = [System.IO.File]::Create($file)
        $buf = New-Object byte[] 81920
        $done = 0
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $last = 0
        while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
            $outFs.Write($buf, 0, $n)
            $done += $n
            if ($sw.ElapsedMilliseconds - $last -gt 250) {
                $last = $sw.ElapsedMilliseconds
                Show-Bar $done $total ($done / [math]::Max($sw.Elapsed.TotalSeconds, 0.001))
            }
        }
        $outFs.Close(); $in.Close(); $resp.Close()
        Show-Bar $done $total ($done / [math]::Max($sw.Elapsed.TotalSeconds, 0.001))
        Write-Host ''
        return $true
    } catch {
        Write-Host ''
        Say "      download failed: $($_.Exception.Message)" 'Yellow'
        return $false
    }
}

# many connections ("pieces") at once, like IDM - done by fetch.py with the same engine the app uses
function Fast-Download($url, $file, $conns) {
    if (-not $script:pyExe) { return $false }
    $fetch = Join-Path $root 'fetch.py'
    $argString = '"{0}" "{1}" "{2}" {3}' -f $fetch, $url, $file, $conns
    $p = Start-Process -FilePath $script:pyExe -ArgumentList $argString -NoNewWindow -Wait -PassThru
    return (($p.ExitCode -eq 0) -and (Test-Path $file))
}

function Get-File($urls, $file, $minBytes, $fast) {
    foreach ($u in $urls) {
        Say "      source: $u"
        $ok = $false
        if ($fast) { $ok = Fast-Download $u $file 16 }
        if (-not $ok) {
            Remove-Item "$file.json", "$file.key" -Force -ErrorAction SilentlyContinue
            $ok = Download-Bar $u $file
        }
        if ($ok -and (Test-Path $file) -and ((Get-Item $file).Length -gt $minBytes)) { return $true }
        Say '      that source did not work, trying the next one...' 'Yellow'
    }
    return $false
}

# ---------------------------------------------------------------------- finders
function Find-Python {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $check = Join-Path $work 'pycheck.py'
        $cands = @()
        $cands += ,@('py', @('-3'))
        $cands += ,@('python', @())
        $dirs = Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending
        foreach ($d in $dirs) { $cands += ,@((Join-Path $d.FullName 'python.exe'), @()) }
        foreach ($c in $cands) {
            if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
            $pre = $c[1]
            $r = & $c[0] @pre $check 2>$null
            if ($LASTEXITCODE -eq 0 -and $r) { return ($r | Select-Object -First 1).ToString().Trim() }
        }
    } catch { } finally { $ErrorActionPreference = $old }
    return $null
}

function Find-ISCC {
    $c = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($d in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, "$env:LOCALAPPDATA\Programs")) {
        if (-not $d) { continue }
        $m = Get-ChildItem -Path $d -Directory -Filter 'Inno Setup*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending
        foreach ($x in $m) { $p = Join-Path $x.FullName 'ISCC.exe'; if (Test-Path $p) { return $p } }
    }
    return $null
}

# a copy of ffmpeg / deno that is already on this PC (only single-file "static" builds can be bundled)
function Find-SystemTool($name, $minSize) {
    $c = Get-Command "$name.exe" -ErrorAction SilentlyContinue | Where-Object { $_.CommandType -eq 'Application' } | Select-Object -First 1
    if ($c -and (Test-Path $c.Source) -and ((Get-Item $c.Source).Length -gt $minSize)) { return $c.Source }
    return $null
}

function Tool-Version($path, $arg) {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { return (& $path $arg 2>$null | Select-Object -First 1).ToString().Trim() } catch { return '' } finally { $ErrorActionPreference = $old }
}

# Microsoft Edge WebView2 Runtime - the engine of the built-in browser (already on almost every Windows 10 / 11 PC)
function Get-WebView2Version {
    $id = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($k in @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$id",
                     "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$id",
                     "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$id")) {
        try {
            $pv = (Get-ItemProperty -LiteralPath $k -ErrorAction Stop).pv
            if ($pv -and $pv -ne '0.0.0.0') { return $pv }
        } catch {}
    }
    return $null
}

function Test-Online {
    try { Invoke-WebRequest -Uri 'https://github.com' -Method Head -UseBasicParsing -TimeoutSec 6 | Out-Null; return $true } catch { return $false }
}

try {
    Say '============================================================' 'Cyan'
    Say '   VIDEO DOWNLOADER  -  build, install and update everything' 'Cyan'
    Say '============================================================' 'Cyan'
    New-Item -ItemType Directory -Force -Path $work, $cache, $tools, $out | Out-Null
    Set-Content -Path (Join-Path $work 'pycheck.py') -Encoding ASCII -Value @'
import os, sys
p = sys.base_prefix
ok = ((3, 10) <= sys.version_info[:2] <= (3, 13)
      and os.path.isfile(os.path.join(p, "pythonw.exe"))
      and os.path.isdir(os.path.join(p, "tcl"))
      and os.path.isdir(os.path.join(p, "Lib", "tkinter"))
      and os.path.isdir(os.path.join(p, "Lib", "ensurepip"))
      and "WindowsApps" not in p)
if ok:
    print(p)
sys.exit(0 if ok else 1)
'@

    # ------------------------------------------------------------------ 0. what does this PC already have?
    Step '[0/6] Checking this PC'
    $pyRoot = Find-Python
    if ($pyRoot) { Line 'Python' "found     $pyRoot" 'Green' } else { Line 'Python' 'missing   will be installed' 'Yellow' }

    foreach ($t in @(@('ffmpeg', 'ffmpeg.exe', 30MB, '-version'), @('ffprobe', 'ffprobe.exe', 30MB, '-version'), @('deno', 'deno.exe', 20MB, '--version'))) {
        $cached = Join-Path $tools $t[1]
        $sys = Find-SystemTool $t[0] $t[2]
        if (Test-Path $cached) {
            $stampFile = Join-Path $tools ($t[0] + '.version')
            if (($t[0] -eq 'ffprobe') -and -not (Test-Path $stampFile)) { $stampFile = Join-Path $tools 'ffmpeg.version' }
            $v = ''
            if (Test-Path $stampFile) { $v = (Get-Content $stampFile -Raw).Trim() }
            Line $t[0] "ready     in app cache $v" 'Green'
        } elseif ($sys) {
            Line $t[0] "found     on this PC: $sys" 'Green'
        } else {
            Line $t[0] 'missing   will be downloaded' 'Yellow'
        }
    }
    $wv2 = Get-WebView2Version
    if ($wv2) { Line 'WebView2' "found     $wv2 (built-in browser)" 'Green' } else { Line 'WebView2' 'missing   will be installed (built-in browser)' 'Yellow' }
    $iscc = Find-ISCC
    if ($iscc) { Line 'Inno Setup' "found     $iscc" 'Green' } else { Line 'Inno Setup' 'missing   will be installed' 'Yellow' }
    $online = Test-Online
    if ($online) { Line 'Internet' 'online' 'Green' } else { Line 'Internet' 'offline   only cached parts can be used' 'Yellow' }

    # ------------------------------------------------------------------ 1. Python
    Step '[1/6] Python'
    if (-not $pyRoot) {
        Say '      installing Python 3.12 ...'
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            & winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
            $pyRoot = Find-Python
        }
        if (-not $pyRoot) {
            $f = Join-Path $cache 'python-setup.exe'
            if (Get-File @('https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe') $f 5242880 $false) {
                Say '      running the Python installer ...'
                Start-Process $f -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_test=0', 'Include_launcher=0', 'Shortcuts=0' -Wait
                $pyRoot = Find-Python
            }
        }
    }
    if (-not $pyRoot) { throw 'Could not find or install Python. Install Python 3.12 from python.org and run command.bat again.' }
    $script:pyExe = Join-Path $pyRoot 'python.exe'
    Say "      OK  ($pyRoot)" 'Green'

    # ------------------------------------------------------------------ 2. ffmpeg + deno
    Step '[2/6] ffmpeg and deno'

    function Update-Tool($name, $latest, $urls, $files, $minBytes, $sysNames, $sysMin) {
        $stamp = Join-Path $tools "$name.version"
        $have = ''
        if (Test-Path $stamp) { $have = (Get-Content $stamp -Raw).Trim() }
        $present = $true
        foreach ($f in $files) { if (-not (Test-Path (Join-Path $tools $f))) { $present = $false } }

        if ($present -and ((-not $latest) -or ($have -eq $latest) -or ($have -like 'system*'))) {
            Say "      $name is up to date  ($have)" 'Green'
            return
        }
        if (-not $present) {
            $found = @{}
            foreach ($n in $sysNames) { $p = Find-SystemTool $n $sysMin; if ($p) { $found[$n] = $p } }
            if ($found.Count -eq $sysNames.Count) {
                foreach ($n in $sysNames) { Copy-Item $found[$n] $tools -Force }
                Set-Content -Path $stamp -Value 'system' -Encoding ASCII
                $first = $found[$sysNames[0]]
                Say "      $name already installed on this PC - using it  ($first)" 'Green'
                return
            }
        }
        if (-not $online) {
            if ($present) { Say "      offline - keeping the existing $name" 'Yellow'; return }
            throw "$name is missing and there is no internet connection. Connect to the internet and run command.bat again."
        }
        Say "      downloading $name $latest ..."
        $tmp = Join-Path $env:TEMP "vd_$name"
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Force -Path $tmp | Out-Null
        $zip = Join-Path $tmp "$name.zip"
        if (Get-File $urls $zip $minBytes $true) {
            Say '      extracting ...'
            $x = Join-Path $tmp 'x'
            [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $x)
            Get-ChildItem -Path $x -Recurse -File | Where-Object { $files -contains $_.Name } | ForEach-Object { Copy-Item $_.FullName $tools -Force }
            if ($latest) { Set-Content -Path $stamp -Value $latest -Encoding ASCII } else { Set-Content -Path $stamp -Value 'unknown' -Encoding ASCII }
            Say "      $name installed" 'Green'
        } elseif ($present) {
            Say "      could not download $name - keeping the existing copy" 'Yellow'
        } else {
            throw "Could not download $name. Check your internet connection and run command.bat again."
        }
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }

    $ffLatest = $null
    if ($online) { try { $ffLatest = (Invoke-RestMethod 'https://www.gyan.dev/ffmpeg/builds/release-version' -UseBasicParsing).ToString().Trim() } catch {} }
    Update-Tool 'ffmpeg' $ffLatest @(
        'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',
        'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
    ) @('ffmpeg.exe', 'ffprobe.exe') 20971520 @('ffmpeg', 'ffprobe') 31457280

    $dnLatest = $null
    if ($online) { try { $dnLatest = (Invoke-RestMethod 'https://api.github.com/repos/denoland/deno/releases/latest' -Headers @{ 'User-Agent' = 'VideoDownloader' }).tag_name } catch {} }
    Update-Tool 'deno' $dnLatest @(
        'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip'
    ) @('deno.exe') 5242880 @('deno') 20971520

    # WebView2 runtime (optional: only the built-in browser needs it, so a failure here does not stop the build)
    if (-not (Get-WebView2Version)) {
        if ($online) {
            Say '      installing Microsoft Edge WebView2 Runtime (for the built-in browser) ...'
            $f = Join-Path $cache 'MicrosoftEdgeWebview2Setup.exe'
            if (Get-File @('https://go.microsoft.com/fwlink/p/?LinkId=2124703') $f 500000 $false) {
                try { Start-Process $f -ArgumentList '/silent', '/install' -Wait } catch {}
            }
            if (Get-WebView2Version) { Say '      WebView2 installed' 'Green' }
            else { Say '      WebView2 could not be installed - the app works, only the Browser tab needs it' 'Yellow' }
        } else {
            Say '      offline - WebView2 (for the Browser tab) will be installed next time' 'Yellow'
        }
    } else {
        Say "      WebView2 is ready  ($(Get-WebView2Version))" 'Green'
    }

    # ------------------------------------------------------------------ 3. self-contained app folder
    Step '[3/6] Building the app folder (private Python + latest yt-dlp)'
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    $pyStage = Join-Path $stage 'python'

    Say '      copying Python ...'
    & robocopy $pyRoot $pyStage /E /XD Doc include libs Tools test tests idlelib site-packages __pycache__ '$RECYCLE.BIN' /XF '*.pyc' '*.pdb' /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'Copying Python failed.' }
    New-Item -ItemType Directory -Force -Path (Join-Path $pyStage 'Lib\site-packages') | Out-Null
    $py = Join-Path $pyStage 'python.exe'

    Say '      installing yt-dlp, customtkinter, pillow and pystray ...'
    & $py -m ensurepip --upgrade | Out-Null
    & $py -m pip install --upgrade --no-warn-script-location --disable-pip-version-check 'yt-dlp[default]' customtkinter pillow pystray
    if ($LASTEXITCODE -ne 0) { throw 'Installing the Python packages failed (internet connection?).' }
    Say '      installing pywebview (main window + built-in browser) ...'
    & $py -m pip install --upgrade --no-warn-script-location --disable-pip-version-check pywebview
    if ($LASTEXITCODE -ne 0) { Say '      pywebview could not be installed - the app uses the classic window and no Browser tab' 'Yellow' }
    Remove-Item (Join-Path $pyStage 'Scripts') -Recurse -Force -ErrorAction SilentlyContinue

    Say '      self-test ...'
    Set-Content -Path (Join-Path $work 'smoke.py') -Encoding ASCII -Value "import tkinter, customtkinter, PIL, yt_dlp`nr = tkinter.Tk()`nr.destroy()`nprint(yt_dlp.version.__version__)"
    $ytv = & $py (Join-Path $work 'smoke.py')
    if ($LASTEXITCODE -ne 0) { throw 'Self-test of the packaged Python failed.' }
    Say "      OK  (yt-dlp $ytv)" 'Green'
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $py -c "import webview" 2>$null
    if ($LASTEXITCODE -eq 0) { Say '      OK  (built-in browser ready)' 'Green' } else { Say '      built-in browser not available (pywebview missing)' 'Yellow' }
    $ErrorActionPreference = $old

    Get-ChildItem -Path $root -Filter '*.py' -File | Where-Object { $_.Name -notin @('make_logo.py', 'fetch.py') } | ForEach-Object { Copy-Item $_.FullName $stage }
    # the GitHub repository this copy is published to (lets installed copies update themselves)
    try {
        $origin = (& git -C $root remote get-url origin 2>$null)
        if ($origin -match 'github\.com[:/]([^/]+)/([^/]+?)(\.git)?$') {
            Set-Content -Path (Join-Path $root 'assets\update_repo.txt') -Value "$($Matches[1])/$($Matches[2])" -Encoding ASCII -NoNewline
        }
    } catch {}
    Copy-Item (Join-Path $root 'assets') (Join-Path $stage 'assets') -Recurse
    Copy-Item (Join-Path $root 'extension') (Join-Path $stage 'extension') -Recurse
    Copy-Item (Join-Path $root 'ui') (Join-Path $stage 'ui') -Recurse   # the new WebView2 main window
    Set-Content -Path (Join-Path $stage 'version.txt') -Value $version -Encoding ASCII
    New-Item -ItemType Directory -Force -Path (Join-Path $stage 'bin') | Out-Null
    Copy-Item (Join-Path $tools '*.exe') (Join-Path $stage 'bin')

    # ------------------------------------------------------------------ 4. Inno Setup
    Step '[4/6] Inno Setup'
    if (-not $iscc) {
        Say '      installing Inno Setup (Windows may ask for permission once) ...'
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            & winget install -e --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements
            $iscc = Find-ISCC
        }
        if (-not $iscc) {
            $f = Join-Path $cache 'innosetup.exe'
            if (Get-File @('https://jrsoftware.org/download.php/is.exe') $f 1048576 $false) {
                Start-Process $f -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-' -Verb RunAs -Wait
                $iscc = Find-ISCC
            }
        }
    }
    if (-not $iscc) { throw 'Could not install Inno Setup. Install it from jrsoftware.org/isdl.php and run command.bat again.' }
    Say "      OK  ($iscc)" 'Green'

    # ------------------------------------------------------------------ 5. compile installer
    Step '[5/6] Compiling the installer'
    $cfgText = "#define AppVersion `"$version`"`r`n#define SourceDir `"$stage`"`r`n#define OutputDir `"$out`"`r`n"
    Set-Content -Path (Join-Path $work 'config.iss') -Value $cfgText -Encoding ASCII
    $proc = Start-Process -FilePath $iscc -ArgumentList @('/Q', ('"' + (Join-Path $root 'installer.iss') + '"')) -NoNewWindow -PassThru
    $null = $proc.Handle
    $spin = @('|', '/', '-', '\')
    $i = 0
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while (-not $proc.HasExited) {
        Write-Host ("`r      compressing and packing  {0}   elapsed {1:mm\:ss}   " -f $spin[$i % 4], $sw.Elapsed) -NoNewline
        $i++
        Start-Sleep -Milliseconds 250
    }
    $proc.WaitForExit()
    Write-Host ''
    if ($proc.ExitCode -ne 0) { throw 'Inno Setup could not compile the installer.' }
    $setup = Join-Path $out 'VideoDownloader-Setup.exe'
    if (-not (Test-Path $setup)) { throw 'Installer was not created.' }
    Say ("      OK  ({0}, {1:N0} MB)" -f $setup, ((Get-Item $setup).Length / 1MB)) 'Green'
    # keep the version number (and the GitHub address) next to the installer for publish.bat
    Set-Content -Path (Join-Path $out 'version.txt') -Value $version -Encoding ASCII -NoNewline
    $repoFile = Join-Path $stage 'assets\update_repo.txt'
    if (Test-Path $repoFile) { Copy-Item $repoFile (Join-Path $out 'update_repo.txt') -Force }
    else { Remove-Item (Join-Path $out 'update_repo.txt') -Force -ErrorAction SilentlyContinue }

    # ------------------------------------------------------------------ 6. replace old app with new
    Step '[6/6] Installing (the old version is removed automatically)'
    $oldLoc = $null
    try { $oldLoc = (Get-ItemProperty -LiteralPath $uninstKey -ErrorAction Stop).InstallLocation } catch {}
    if ($oldLoc) {
        Say '      closing the running app and removing the old version ...'
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($oldLoc, [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 1
    }
    Say '      installing the new version (the installer window shows its own progress) ...'
    $p = Start-Process $setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-' -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "The installer failed (exit code $($p.ExitCode))." }

    $loc = (Get-ItemProperty -LiteralPath $uninstKey).InstallLocation
    $pyw = Join-Path $loc 'python\pythonw.exe'
    if (Test-Path $pyw) {
        Start-Process $pyw -ArgumentList ('"' + (Join-Path $loc 'app.py') + '"') -WorkingDirectory $loc
    }
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue

    Write-Host ''
    Say '============================================================' 'Green'
    Say ("   DONE in {0:mm\:ss} - Video Downloader is installed and starting." -f $clock.Elapsed) 'Green'
    Say "   Installer for sharing: $setup" 'Green'
    Say '   Run command.bat again any time to update everything.' 'Green'
    Say '============================================================' 'Green'
    Start-Sleep -Seconds 3
    exit 0
}
catch {
    Write-Host ''
    Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
