# Add the throwaway authority behind Trino's HTTPS certificate to the machine's
# trusted roots. Run it only on a machine that is thrown away, such as a hosted
# runner. It is a step of its own because the ODBC checks run before it and
# expect the certificate to be refused.
$ErrorActionPreference = 'Stop'
$ca = Join-Path $env:RUNNER_TEMP 'smoke-ca.pem'
& wsl.exe -d smoke -- cat /opt/smoke/ca.pem | Out-File -FilePath $ca -Encoding ascii
if ($LASTEXITCODE -ne 0) { throw 'no ca.pem inside WSL' }
Import-Certificate -FilePath $ca -CertStoreLocation Cert:\LocalMachine\Root | Format-List Subject, Thumbprint
