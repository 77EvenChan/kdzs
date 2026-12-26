param([string]$Target)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if (-not $Target) {
    $p = Get-Process -Name '肯度助手' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($p) { $Target = $p.Path }
}
if (-not $Target -or -not (Test-Path -LiteralPath $Target)) {
    Write-Host 'Drag 肯度助手.exe onto force_update.bat, or run while 肯度助手 is open.'
    exit 1
}
$tmp = Join-Path $env:TEMP 'kdzs_force_update'
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$manifest = $null
foreach ($u in @('https://gitee.com/kenduzhushou/kenduzhushou/raw/main/version.json',
                 'https://raw.githubusercontent.com/77EvenChan/kdzs/main/version.json')) {
    try { $manifest = Invoke-RestMethod -Uri ($u + '?t=' + $ts) -TimeoutSec 15; break } catch {}
}
if (-not $manifest) { Write-Host 'Update server unreachable. Check internet.'; exit 1 }
$dst = Join-Path $tmp 'kdzs.exe'
$ok = $false
if ($manifest.chunks -and $manifest.chunks.Count -gt 0) {
    $fs = $null
    try {
        $fs = [IO.File]::Create($dst)
        foreach ($c in $manifest.chunks) {
            $b = (Invoke-WebRequest -Uri $c -TimeoutSec 60).Content
            $fs.Write($b, 0, $b.Length)
        }
        $fs.Close(); $fs = $null; $ok = $true
    } catch {
        if ($fs) { try { $fs.Close() } catch {} }
    }
}
if (-not $ok) {
    foreach ($u in @($manifest.url, $manifest.github_url,
                     'https://raw.githubusercontent.com/77EvenChan/kdzs/main/release/kdzs.exe')) {
        if (-not $u) { continue }
        try { Invoke-WebRequest -Uri $u -OutFile $dst -TimeoutSec 180; $ok = $true; break } catch {}
    }
}
if (-not $ok) { Write-Host 'Download failed.'; exit 1 }
$sha = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash.ToLower()
if ($manifest.sha256 -and $sha -ne $manifest.sha256.ToLower()) {
    Write-Host 'SHA256 mismatch, aborted.'; exit 1
}
Get-Process -Name '肯度助手' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 800
Copy-Item -LiteralPath $dst -Destination $Target -Force
Start-Process -FilePath $Target
Write-Host ('Updated to ' + $manifest.version + '. Existing data kept.')
