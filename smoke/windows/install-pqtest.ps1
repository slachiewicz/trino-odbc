# Download the pinned Power Query SDK tools and check their SHA-256. Writes
# PQTEST, the path of PQTest.exe, to $env:GITHUB_ENV when that is set.
#
# The package's licence (license.md inside it) allows use "as part of a build or
# automated test process related to developing Connectors" and forbids passing
# the software on, so nothing from it may be committed or uploaded as an artifact.
$ErrorActionPreference = 'Stop'
$smoke = Split-Path -Parent $PSScriptRoot
$work = Join-Path $env:RUNNER_TEMP 'smoke-pqtest'
New-Item -ItemType Directory -Force -Path $work | Out-Null

$line = Get-Content (Join-Path $smoke 'assets.lock') | Where-Object { $_ -match '^pqtest ' }
$null, $url, $sha = $line -split '\s+'
$zip = Join-Path $work 'sdktools.zip'
& curl.exe --fail --silent --show-error --location --retry 3 --output $zip $url
if ($LASTEXITCODE -ne 0) { throw 'download of the Power Query SDK tools failed' }
$got = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
if ($got -ne $sha) { throw "pqtest: SHA-256 is $got, assets.lock says $sha" }

Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory($zip, (Join-Path $work 'sdk'))
$pqtest = Join-Path $work 'sdk\tools\PQTest.exe'
& $pqtest version
if ($LASTEXITCODE -ne 0) { throw "PQTest.exe version exited with $LASTEXITCODE" }
if ($env:GITHUB_ENV) { "PQTEST=$pqtest" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8 }
