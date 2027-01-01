# Download the pinned driver release, check its SHA-256 and register it with
# the Windows Driver Manager through the installer the release ships. Writes
# CONNECTOR, the path of the Power BI connector in the same archive, to
# $env:GITHUB_ENV when that is set.
$ErrorActionPreference = 'Stop'
$smoke = Split-Path -Parent $PSScriptRoot
$work = Join-Path $env:RUNNER_TEMP 'smoke-driver'
New-Item -ItemType Directory -Force -Path $work | Out-Null

$line = Get-Content (Join-Path $smoke 'assets.lock') | Where-Object { $_ -match '^driver ' }
$null, $url, $sha = $line -split '\s+'
$zip = Join-Path $work 'driver.zip'
& curl.exe --fail --silent --show-error --location --retry 3 --output $zip $url
if ($LASTEXITCODE -ne 0) { throw 'download of the driver failed' }
$got = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
if ($got -ne $sha) { throw "driver: SHA-256 is $got, assets.lock says $sha" }

Expand-Archive -Path $zip -DestinationPath (Join-Path $work 'release') -Force
$installer = Get-ChildItem -Path (Join-Path $work 'release') -Recurse -Filter install.bat | Select-Object -First 1
& cmd.exe /c "`"$($installer.FullName)`""
if ($LASTEXITCODE -ne 0) { throw "install.bat exited with $LASTEXITCODE" }
Get-ItemProperty 'HKLM:\SOFTWARE\ODBC\ODBCINST.INI\stackable_odbc_trino' | Format-List Driver, Setup
Write-Host '--- 64-bit drivers'
& reg.exe query 'HKLM\SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers'
Write-Host '--- 32-bit drivers'
& reg.exe query 'HKLM\SOFTWARE\WOW6432Node\ODBC\ODBCINST.INI\ODBC Drivers'
$mez = Get-ChildItem -Path (Join-Path $work 'release') -Recurse -Filter *.mez | Select-Object -First 1
if (-not $mez) { throw 'the release archive has no .mez' }
if ($env:GITHUB_ENV) { "CONNECTOR=$($mez.FullName)" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8 }
exit 0
