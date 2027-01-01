# Observe the driver through MSDASQL (OLE DB Provider for ODBC) and ADO, the
# path a SQL Server linked server, classic ASP and much VBA takes. Run it under
# 64-bit and 32-bit Windows PowerShell; the bitness of the host process decides
# which ODBC driver registry is searched. Writes the same JSON shape as
# odbc_observe.py.
param(
    [string]$TrinoHost = 'localhost',
    [string]$Port = '8080',
    [string]$Driver = 'stackable_odbc_trino',
    [Parameter(Mandatory = $true)][string]$Out
)
$bits = [IntPtr]::Size * 8
$results = New-Object System.Collections.ArrayList

function Record([string]$id, [string]$req, [string]$claim, [string]$observed, [string]$verdict = 'info') {
    [void]$results.Add([ordered]@{ id = "$id-$bits"; req = $req; claim = $claim; observed = $observed; verdict = $verdict })
}
function Attempt([string]$id, [string]$req, [scriptblock]$body) {
    try { & $body } catch { Record $id $req '' "failed: $($_.Exception.Message)" 'info' }
}
function Save {
    [ordered]@{ suite = "msdasql-$bits"; platform = 'win32'; results = $results } |
        ConvertTo-Json -Depth 5 | Out-File -FilePath $Out -Encoding utf8
}

$cs = "Provider=MSDASQL;Driver={$Driver};Host=$TrinoHost;Port=$Port;Protocol=http;User=smoke;" +
      "Catalog=memory;Schema=default;Source=smoke-msdasql-$bits"
$conn = New-Object -ComObject ADODB.Connection
$claim = 'x64 only: no 32-bit build, so a 32-bit application cannot load the driver'
try {
    $conn.Open($cs)
} catch {
    $verdict = if ($bits -eq 32) { 'agrees' } else { 'ERROR' }
    Record 'open' 'W-1' $claim "a $bits-bit process: ADODB.Connection.Open failed: $($_.Exception.Message)" $verdict
    Save
    exit 0
}
$verdict = if ($bits -eq 32) { 'DIFFERS' } else { 'info' }
Record 'open' 'W-1' $claim "a $bits-bit process opened the connection; provider $($conn.Provider), ADO $($conn.Version)" $verdict

# "Zazolc" with its Polish letters, spelled as code points so that this file stays
# ASCII: Windows PowerShell 5.1 reads a script without a byte-order mark as ANSI.
$text = 'Za' + [char]0x017C + [char]0x00F3 + [char]0x0142 + [char]0x0107

Attempt 'select' 'M-6' {
    $rs = $conn.Execute("SELECT 1 AS a, CAST('x' AS varchar) AS b, CAST('y' AS varchar(10)) AS c, " +
                        "CAST(1.5 AS decimal(10,2)) AS d, DATE '2026-01-02' AS e, '$text' AS f")
    $fields = foreach ($f in $rs.Fields) { "$($f.Name): ADO type $($f.Type), DefinedSize $($f.DefinedSize), value '$($f.Value)'" }
    $intact = $rs.Fields.Item('f').Value -eq $text
    Record 'select' 'M-6' 'MSDASQL allocates from the reported column size' `
        "$($fields -join '; '); the non-ASCII value arrived intact: $intact"
    $rs.Close()
}

Attempt 'prepared' 'F-12' {
    $cmd = New-Object -ComObject ADODB.Command
    $cmd.ActiveConnection = $conn
    $cmd.CommandText = 'SELECT ? AS p'
    $cmd.Prepared = $true
    [void]$cmd.Parameters.Append($cmd.CreateParameter('p', 3, 1, 4, 42))
    $rs = $cmd.Execute()
    Record 'prepared' 'F-12' 'a tool that prepares before it executes gets no result-set metadata' `
        "a prepared ADODB.Command with one integer parameter returned '$($rs.Fields.Item(0).Value)' in field '$($rs.Fields.Item(0).Name)'"
    $rs.Close()
}

Attempt 'describe-param' 'F-12' {
    $cmd = New-Object -ComObject ADODB.Command
    $cmd.ActiveConnection = $conn
    $cmd.CommandText = 'SELECT ? AS p, ? AS q'
    $cmd.Parameters.Refresh()
    $found = foreach ($p in $cmd.Parameters) { "$($p.Name): ADO type $($p.Type), size $($p.Size)" }
    Record 'describe-param' 'F-12' '`SQLDescribeParam` has nothing from the server to go on' `
        "Parameters.Refresh() found $($cmd.Parameters.Count) parameters: $($found -join '; ')"
}

Attempt 'static-cursor' 'O-5' {
    $rs = New-Object -ComObject ADODB.Recordset
    $rs.CursorLocation = 2
    $rs.Open('SELECT nationkey, name FROM tpch.tiny.nation', $conn, 3, 1)
    $first = $rs.Fields.Item(1).Value
    $count = 0
    while (-not $rs.EOF) { $count++; $rs.MoveNext() }
    Record 'static-cursor' 'O-5' 'a request for a static cursor is substituted, not refused' `
        "asked for a server-side static cursor (3); got cursor type $($rs.CursorType), read $count rows, first name '$first'"
    $rs.Close()
}

Attempt 'client-cursor' 'O-7' {
    $rs = New-Object -ComObject ADODB.Recordset
    $rs.CursorLocation = 3
    $rs.Open('SELECT orderkey, comment FROM tpch.tiny.orders', $conn, 3, 1)
    Record 'client-cursor' 'O-7' '' "a client-side cursor over tpch.tiny.orders holds $($rs.RecordCount) records"
    $rs.Close()
}

Attempt 'open-schema' 'F-11' {
    $rs = $conn.OpenSchema(20)
    $count = 0
    $catalogs = @{}
    while (-not $rs.EOF) { $count++; $catalogs["$($rs.Fields.Item('TABLE_CATALOG').Value)"] = 1; $rs.MoveNext() }
    Record 'open-schema' 'F-11' 'with no catalog named, only the session catalog is searched' `
        "OpenSchema(adSchemaTables) returned $count tables from catalogs: $(($catalogs.Keys | Sort-Object) -join ', ')"
    $rs.Close()
}

$conn.Close()
Save
