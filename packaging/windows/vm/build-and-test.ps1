# Runs INSIDE the Windows build VM (over SSH, from scripts/windows/vm-build.sh).
# Builds Webable (exe + portable zip + installer), installs it silently, launches it and checks
# that it serves pages. Exit code 0 only if the installer exists AND the installed app answered.
param(
    [string]$BuildDir = "C:\Users\builder\webable-build"
)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
Set-Location $BuildDir
$env:PATH = 'C:\Program Files\Python312;C:\Program Files\Python312\Scripts;' + $env:PATH
Get-Process Webable -ErrorAction SilentlyContinue | Stop-Process -Force

'==> Building'
powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Installer -Python 'C:\Program Files\Python312\python.exe' *>&1 |
    Tee-Object -FilePath "$BuildDir\build.log" |
    Select-String -Pattern '==>|Successful compile|Error on|failed|Traceback|ERROR' | ForEach-Object { $_.Line }

$ver = (Get-Content "$BuildDir\VERSION" -TotalCount 1).Trim()
$setup = "$BuildDir\dist\installer\Webable-Setup-$ver.exe"
if (-not (Test-Path $setup)) { 'RESULT: FAILED (no installer was produced; see build.log)'; exit 1 }

'==> Installing silently'
$log = Join-Path $env:LOCALAPPDATA 'Webable\logs\webable.log'
Remove-Item $log -ErrorAction SilentlyContinue
Start-Process -Wait -FilePath $setup -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CURRENTUSER'
$exe = Join-Path $env:LOCALAPPDATA 'Programs\Webable\Webable.exe'
"installed: $(Test-Path $exe)"

'==> Launching and probing http://127.0.0.1:17890'
$p = Start-Process -FilePath $exe -PassThru
$ok = $false
foreach ($i in 1..60) {
    Start-Sleep -Seconds 2
    try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:17890/health' -TimeoutSec 3; $ok = $true; break } catch {}
}
"server up: $ok after ~$($i * 2)s; process alive: $(-not $p.HasExited)"
$pagesOk = $ok
if ($ok) {
    foreach ($u in '/', '/static/js/webable-currency.js', '/static/js/webable-page-data.js', '/api/build-info') {
        try { $x = Invoke-WebRequest -UseBasicParsing -Uri ('http://127.0.0.1:17890' + $u) -TimeoutSec 15; "$u -> HTTP $($x.StatusCode), $($x.Content.Length) bytes" }
        catch { "$u -> FAILED $($_.Exception.Message)"; $pagesOk = $false }
    }
}
'--- log errors:'
Get-Content $log -ErrorAction SilentlyContinue | Select-String -Pattern 'ERROR|FAILED|Traceback' | Select-Object -First 8 | ForEach-Object { $_.Line }
Get-Process Webable -ErrorAction SilentlyContinue | Stop-Process -Force

if ($ok -and $pagesOk) { 'RESULT: OK'; exit 0 }
'RESULT: FAILED (installed app did not serve pages)'
exit 2
