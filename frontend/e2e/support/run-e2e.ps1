<#
.SYNOPSIS
Runs the Playwright E2E suite for the Smart Waste project.

Starts the isolated E2E backend (127.0.0.1:8012, disposable smartwaste_e2e
database) itself, runs Playwright (which manages only the Vite server on
5181), and stops the backend afterwards. Your development servers on 8011 and
5180, and unrelated projects (e.g. the Smart Home Energy backend on 8010), are
never touched.

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File e2e/support/run-e2e.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File e2e/support/run-e2e.ps1 --headed
powershell -NoProfile -ExecutionPolicy Bypass -File e2e/support/run-e2e.ps1 e2e/auth.spec.ts
#>
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $PlaywrightArgs
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$backendPort = 8012

function Stop-E2eBackend {
    $listeners = Get-NetTCPConnection -LocalPort $backendPort -State Listen -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
        if ($process -and $process.CommandLine -match 'uvicorn app\.main:app --host 127\.0\.0\.1 --port 8012') {
            Write-Host "Stopping E2E backend (pid $($process.ProcessId))."
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        }
        else {
            throw "Port $backendPort is used by an unrelated process; refusing to continue."
        }
    }
}

Stop-E2eBackend

$outLog = Join-Path $env:TEMP 'smartwaste-e2e-backend.out.log'
$errLog = Join-Path $env:TEMP 'smartwaste-e2e-backend.err.log'
Remove-Item $outLog, $errLog -ErrorAction SilentlyContinue
$backend = Start-Process -FilePath (Join-Path $root 'backend\.venv\Scripts\python.exe') `
    -ArgumentList @('e2e\support\run-e2e-backend.py') `
    -WorkingDirectory (Join-Path $root 'frontend') `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog `
    -PassThru -WindowStyle Hidden

$ready = $false
for ($attempt = 0; $attempt -lt 120; $attempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $null = Invoke-RestMethod "http://127.0.0.1:$backendPort/api/health" -TimeoutSec 2
        $ready = $true
        break
    }
    catch { }
}
if (-not $ready) {
    Get-Content $errLog -Tail 20 -ErrorAction SilentlyContinue
    Stop-E2eBackend
    throw 'The E2E backend did not become ready.'
}
Write-Host "E2E backend ready on http://127.0.0.1:$backendPort (isolated smartwaste_e2e database)."

$exitCode = 1
try {
    Push-Location (Join-Path $root 'frontend')
    & (Join-Path $root 'frontend\node_modules\.bin\playwright.cmd') test @PlaywrightArgs
    $exitCode = $LASTEXITCODE
}
finally {
    Pop-Location
    Stop-E2eBackend
}
exit $exitCode
