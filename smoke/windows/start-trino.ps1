# Start Trino for the smoke run on a Windows host that has WSL.
# Trino does not start on Windows itself, so it runs in a WSL distribution
# imported from a pinned Ubuntu root filesystem. Writes TRINO_HOST to
# $env:GITHUB_ENV when that is set. It also adds the throwaway authority behind
# Trino's HTTPS certificate to the machine's trusted roots, so run it only on a
# machine that is thrown away, such as a hosted runner.
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'
$smoke = Split-Path -Parent $PSScriptRoot
$work = Join-Path $env:RUNNER_TEMP 'smoke'
New-Item -ItemType Directory -Force -Path $work | Out-Null

function Get-Asset([string]$name) {
    $line = Get-Content (Join-Path $smoke 'assets.lock') | Where-Object { $_ -match "^$name " }
    $null, $url, $sha = $line -split '\s+'
    $file = Join-Path $work ([IO.Path]::GetFileName([Uri]::UnescapeDataString($url)))
    & curl.exe --fail --silent --show-error --location --retry 3 --output $file $url
    if ($LASTEXITCODE -ne 0) { throw "download of $name failed" }
    $got = (Get-FileHash -Algorithm SHA256 $file).Hash.ToLower()
    if ($got -ne $sha) { throw "${name}: SHA-256 is $got, assets.lock says $sha" }
    Write-Host "${name} ok: $file"
    return $file
}

Write-Host '--- WSL on this host'
& wsl.exe --version
& wsl.exe --status
$rootfs = Get-Asset 'rootfs'
$trino = Get-Asset 'trino'
$jdk = Get-Asset 'jdk'

$version = 2
& wsl.exe --import smoke (Join-Path $work 'distro') $rootfs --version 2
if ($LASTEXITCODE -ne 0) {
    Write-Host 'WSL 2 import failed; trying WSL 1'
    $version = 1
    & wsl.exe --import smoke (Join-Path $work 'distro') $rootfs --version 1
    if ($LASTEXITCODE -ne 0) { throw 'WSL import failed for both versions' }
}
& wsl.exe -l -v
& wsl.exe -d smoke -- uname -a
if ($LASTEXITCODE -ne 0) { throw 'the imported distribution does not run' }

# A distribution stops soon after its last session ends, and the Trino
# launcher daemonises, so one session is kept open for the rest of the job.
Start-Process wsl.exe -ArgumentList '-d', 'smoke', '--', 'sleep', '86400' -WindowStyle Hidden

function To-Wsl([string]$path) { (& wsl.exe -d smoke -- wslpath -a ($path -replace '\\', '/')).Trim() }
& wsl.exe -d smoke -- bash (To-Wsl (Join-Path $smoke 'start-trino.sh')) (To-Wsl $trino) (To-Wsl $jdk) /opt/smoke
if ($LASTEXITCODE -ne 0) { throw 'Trino did not start inside WSL' }

# WSL 2 normally forwards localhost; fall back to the distribution's address.
$candidates = @('localhost') + ((& wsl.exe -d smoke -- hostname -I) -split '\s+' | Where-Object { $_ })
$trinoHost = $null
foreach ($candidate in $candidates) {
    try {
        $info = Invoke-RestMethod -Uri "http://${candidate}:8080/v1/info" -TimeoutSec 10
        Write-Host "Trino $($info.nodeVersion.version) answers on $candidate (WSL $version)"
        $trinoHost = $candidate
        break
    } catch {
        Write-Host "no answer on ${candidate}: $($_.Exception.Message)"
    }
}
if (-not $trinoHost) { throw 'Trino runs inside WSL but is not reachable from Windows' }

$ca = Join-Path $work 'ca.pem'
& wsl.exe -d smoke -- cat /opt/smoke/ca.pem | Out-File -FilePath $ca -Encoding ascii
Import-Certificate -FilePath $ca -CertStoreLocation Cert:\LocalMachine\Root | Format-List Subject, Thumbprint
if ($env:GITHUB_ENV) {
    "TRINO_HOST=$trinoHost" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8
    "WSL_VERSION=$version" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8
}
