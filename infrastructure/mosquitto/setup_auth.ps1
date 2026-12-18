# Generates infrastructure/mosquitto/passwd for the authenticated broker
# profile. Passwords are read from environment variables, piped over stdin to
# mosquitto_passwd inside the running container, and never printed or placed on
# a command line.
#
# Usage:
#   $env:MQTT_BACKEND_PASSWORD   = '<strong password>'
#   $env:MQTT_SIMULATOR_PASSWORD = '<strong password>'
#   powershell -NoProfile -ExecutionPolicy Bypass -File infrastructure/mosquitto/setup_auth.ps1
#
# Device accounts (one per physical bin, username = bin id) can be added the
# same way, e.g.:
#   "pw`npw`n" | docker exec -i smartwaste-mosquitto mosquitto_passwd /tmp/passwd BIN101
#   docker cp smartwaste-mosquitto:/tmp/passwd infrastructure/mosquitto/passwd

param(
    [string]$Container = 'smartwaste-mosquitto',
    [string]$PasswdFile = (Join-Path $PSScriptRoot 'passwd')
)

$ErrorActionPreference = 'Stop'

$users = @(
    @{ Name = 'smartwaste-backend'; EnvVar = 'MQTT_BACKEND_PASSWORD' },
    @{ Name = 'smartwaste-simulator'; EnvVar = 'MQTT_SIMULATOR_PASSWORD' }
)

$tempFile = "/tmp/smartwaste-passwd-$([guid]::NewGuid().ToString('N'))"
$first = $true
try {
    foreach ($entry in $users) {
        $password = [Environment]::GetEnvironmentVariable($entry.EnvVar)
        if (-not $password) {
            throw "Set $($entry.EnvVar) before running this script (the value is never printed)."
        }
        if ($password.Length -lt 12) {
            throw "$($entry.EnvVar) must be at least 12 characters."
        }
        $arguments = @($tempFile, $entry.Name)
        if ($first) { $arguments = @('-c') + $arguments }
        "$password`n$password`n" | docker exec -i $Container mosquitto_passwd @arguments
        if ($LASTEXITCODE -ne 0) {
            throw "mosquitto_passwd failed for $($entry.Name)."
        }
        $first = $false
    }
    docker cp "${Container}:${tempFile}" $PasswdFile
    if ($LASTEXITCODE -ne 0) { throw "Could not copy the password file out of $Container." }
    # mosquitto_passwd writes a root-only file; the broker runs as user mosquitto.
    docker run --rm --mount "type=bind,source=$PSScriptRoot,target=/work" --entrypoint chmod eclipse-mosquitto:2 644 /work/passwd
    if ($LASTEXITCODE -ne 0) { throw "Could not adjust permissions on $PasswdFile." }
    Write-Host "Wrote $PasswdFile for $($users.Count) accounts. Passwords were not displayed."
    Write-Host "Add device accounts (username = bin id) manually; see the header of this script."
}
finally {
    docker exec $Container rm -f $tempFile 2>$null | Out-Null
}
