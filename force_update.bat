@echo off
setlocal
set "PS=%TEMP%\kdzs_force_run.ps1"
if exist "%PS%" del /q "%PS%" >nul 2>&1
>>"%PS%" echo $ErrorActionPreference='Stop'
>>"%PS%" echo $ProgressPreference='SilentlyContinue'
>>"%PS%" echo $app = -join ([char]0x80AF,[char]0x5EA6,[char]0x52A9,[char]0x624B)
>>"%PS%" echo $Target = '%~1'
>>"%PS%" echo if (-not $Target) { $p = Get-Process -Name $app -ErrorAction SilentlyContinue ^| Select-Object -First 1; if ($p) { $Target = $p.Path } }
>>"%PS%" echo if (-not $Target) { $batDir = '%~dp0'; $desk = Join-Path $env:USERPROFILE 'Desktop'; foreach ($c in @((Join-Path $batDir ($app + '.exe')), (Join-Path $desk ($app + '.exe')))) { if ($c -and (Test-Path -LiteralPath $c)) { $Target = $c; break } } }
>>"%PS%" echo if (-not $Target -or -not (Test-Path -LiteralPath $Target)) { Write-Host ('Cannot find ' + $app + '.exe. Put this bat beside the exe or drag the exe onto it.'); exit 1 }
>>"%PS%" echo $tmp = Join-Path $env:TEMP 'kdzs_force_update'
>>"%PS%" echo New-Item -ItemType Directory -Force -Path $tmp ^| Out-Null
>>"%PS%" echo $ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
>>"%PS%" echo $manifest = $null
>>"%PS%" echo foreach ($u in @('https://gitee.com/kenduzhushou/kenduzhushou/raw/main/version.json','https://raw.githubusercontent.com/77EvenChan/kdzs/main/version.json')) {
>>"%PS%" echo     try { $manifest = Invoke-RestMethod -Uri ($u + '?t=' + $ts) -TimeoutSec 15; break } catch {}
>>"%PS%" echo }
>>"%PS%" echo if (-not $manifest) { Write-Host 'Update server unreachable. Check internet.'; exit 1 }
>>"%PS%" echo Write-Host ('[1/3] Found ' + $manifest.version + ', downloading...')
>>"%PS%" echo $dst = Join-Path $tmp 'kdzs.exe'
>>"%PS%" echo $ok = $false
>>"%PS%" echo if ($manifest.chunks -and $manifest.chunks.Count -gt 0) {
>>"%PS%" echo     $fs = $null
>>"%PS%" echo     try {
>>"%PS%" echo         $fs = [IO.File]::Create($dst)
>>"%PS%" echo         foreach ($c in $manifest.chunks) { $b = (Invoke-WebRequest -Uri $c -TimeoutSec 60).Content; $fs.Write($b,0,$b.Length) }
>>"%PS%" echo         $fs.Close(); $fs = $null; $ok = $true
>>"%PS%" echo     } catch { if ($fs) { try { $fs.Close() } catch {} } }
>>"%PS%" echo }
>>"%PS%" echo if (-not $ok) {
>>"%PS%" echo     foreach ($u in @($manifest.url, $manifest.github_url, 'https://raw.githubusercontent.com/77EvenChan/kdzs/main/release/kdzs.exe')) {
>>"%PS%" echo         if (-not $u) { continue }
>>"%PS%" echo         try { Invoke-WebRequest -Uri $u -OutFile $dst -TimeoutSec 180; $ok = $true; break } catch {}
>>"%PS%" echo     }
>>"%PS%" echo }
>>"%PS%" echo if (-not $ok) { Write-Host 'Download failed.'; exit 1 }
>>"%PS%" echo Write-Host '[2/3] Verifying SHA256...'
>>"%PS%" echo $sha = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash.ToLower()
>>"%PS%" echo if ($manifest.sha256 -and $sha -ne $manifest.sha256.ToLower()) { Write-Host 'SHA256 mismatch, aborted.'; exit 1 }
>>"%PS%" echo Write-Host '[3/3] Replacing exe and restarting...'
>>"%PS%" echo Get-Process -Name $app -ErrorAction SilentlyContinue ^| Stop-Process -Force -ErrorAction SilentlyContinue
>>"%PS%" echo Start-Sleep -Milliseconds 800
>>"%PS%" echo $rt=Join-Path $env:LOCALAPPDATA (Join-Path $app '_runtime')
>>"%PS%" echo New-Item -ItemType Directory -Force -Path $rt ^| Out-Null
>>"%PS%" echo $env:TEMP=$rt;$env:TMP=$rt
>>"%PS%" echo Copy-Item -LiteralPath $dst -Destination $Target -Force
>>"%PS%" echo for($i=0;$i -lt 4;$i++){try{$pr=Start-Process -FilePath $Target -PassThru;Start-Sleep -Milliseconds 1800;if(-not $pr.HasExited){break}}catch{Start-Sleep -Milliseconds 1000}}
>>"%PS%" echo Write-Host ('Updated to ' + $manifest.version + '. Existing data kept.')
echo Kendo Assistant updater - please wait, do not close this window...
echo If you dragged an exe onto this file, keep this window open until it finishes.
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS%" "%~1"
set "RC=%ERRORLEVEL%"
if exist "%PS%" del /q "%PS%" >nul 2>&1
if "%RC%"=="0" (echo Update finished.) else (echo Update failed, please try again.)
echo.
pause
