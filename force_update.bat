@echo off
setlocal
set "PS=%TEMP%\kdzs_force_run.ps1"
(
echo $ErrorActionPreference='Stop'
echo $ProgressPreference='SilentlyContinue'
echo $app = -join ([char]0x80AF,[char]0x5EA6,[char]0x52A9,[char]0x624B^)
echo $Target = '%~1'
echo if (-not $Target) { $p = Get-Process -Name $app -ErrorAction SilentlyContinue ^| Select-Object -First 1; if ($p) { $Target = $p.Path } }
echo if (-not $Target -or -not (Test-Path -LiteralPath $Target)) { Write-Host 'Drag the old exe onto force_update.bat, or run while it is open.'; exit 1 }
echo $tmp = Join-Path $env:TEMP 'kdzs_force_update'
echo New-Item -ItemType Directory -Force -Path $tmp ^| Out-Null
echo $ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
echo $manifest = $null
echo foreach ($u in @('https://gitee.com/kenduzhushou/kenduzhushou/raw/main/version.json',
echo                  'https://raw.githubusercontent.com/77EvenChan/kdzs/main/version.json')) {
echo     try { $manifest = Invoke-RestMethod -Uri ($u + '?t=' + $ts) -TimeoutSec 15; break } catch {}
echo }
echo if (-not $manifest) { Write-Host 'Update server unreachable. Check internet.'; exit 1 }
echo $dst = Join-Path $tmp 'kdzs.exe'
echo $ok = $false
echo if ($manifest.chunks -and $manifest.chunks.Count -gt 0) {
echo     $fs = $null
echo     try {
echo         $fs = [IO.File]::Create($dst)
echo         foreach ($c in $manifest.chunks) { $b = (Invoke-WebRequest -Uri $c -TimeoutSec 60).Content; $fs.Write($b,0,$b.Length) }
echo         $fs.Close(); $fs = $null; $ok = $true
echo     } catch { if ($fs) { try { $fs.Close() } catch {} } }
echo }
echo if (-not $ok) {
echo     foreach ($u in @($manifest.url, $manifest.github_url, 'https://raw.githubusercontent.com/77EvenChan/kdzs/main/release/kdzs.exe')) {
echo         if (-not $u) { continue }
echo         try { Invoke-WebRequest -Uri $u -OutFile $dst -TimeoutSec 180; $ok = $true; break } catch {}
echo     }
echo }
echo if (-not $ok) { Write-Host 'Download failed.'; exit 1 }
echo $sha = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash.ToLower()
echo if ($manifest.sha256 -and $sha -ne $manifest.sha256.ToLower()) { Write-Host 'SHA256 mismatch, aborted.'; exit 1 }
echo Get-Process -Name $app -ErrorAction SilentlyContinue ^| Stop-Process -Force -ErrorAction SilentlyContinue
echo Start-Sleep -Milliseconds 800
echo $oldTemp=$env:TEMP
echo $rt=Join-Path $env:LOCALAPPDATA (Join-Path $app '_runtime')
echo New-Item -ItemType Directory -Force -Path $rt ^| Out-Null
echo Get-ChildItem -LiteralPath $oldTemp -Directory -Filter '_MEI*' -ErrorAction SilentlyContinue ^| Where-Object {$_.LastWriteTime -lt (Get-Date).AddDays(-1)} ^| Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
echo $env:TEMP=$rt;$env:TMP=$rt
echo Copy-Item -LiteralPath $dst -Destination $Target -Force
echo for($i=0;$i -lt 4;$i++){try{$pr=Start-Process -FilePath $Target -PassThru;Start-Sleep -Milliseconds 1800;if(-not $pr.HasExited){break}}catch{Start-Sleep -Milliseconds 1000}}
echo Write-Host ('Updated to ' + $manifest.version + '. Existing data kept.')
) > "%PS%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS%" %1
set "RC=%ERRORLEVEL%"
del /q "%PS%" >nul 2>&1
if "%RC%"=="0" (echo Update finished.) else (echo Update failed, please try again.)
pause
