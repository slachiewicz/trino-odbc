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
$ErrorActionPreference = 'Stop'
$bits = [IntPtr]::Size * 8
$results = New-Object System.Collections.ArrayList

function Record([string]$id, [string]$req, [string]$claim, [string]$observed, [string]$verdict = 'info') {
    [void]$results.Add([ordered]@{ id = "$id-$bits"; req = $req; claim = $claim; observed = $observed; verdict = $verdict })
}
function Attempt([string]$id, [string]$req, [scriptblock]$body) {
    try { & $body } catch {
        $detail = foreach ($e in $conn.Errors) { "[$($e.SQLState)] native $($e.NativeError): $($e.Description)" }
        Record $id $req '' "failed: $($_.Exception.Message) $($detail -join ' | ')" 'ERROR'
        $conn.Errors.Clear()
    }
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
    # Only "no such driver" confirms the claim; any other failure is a broken run.
    $absent = $_.Exception.Message -match 'IM002|Data source name not found'
    $verdict = if ($bits -eq 32 -and $absent) { 'agrees' } else { 'ERROR' }
    Record 'open' 'W-1' $claim "a $bits-bit process: ADODB.Connection.Open failed: $($_.Exception.Message)" $verdict
    Save
    exit 0
}
$verdict = if ($bits -eq 32) { 'DIFFERS' } else { 'agrees' }
Record 'open' 'W-1' $claim "a $bits-bit process opened the connection; provider $($conn.Provider), ADO $($conn.Version)" $verdict

# "Zazolc" with its Polish letters, spelled as code points so that this file stays
# ASCII: Windows PowerShell 5.1 reads a script without a byte-order mark as ANSI.
$text = 'Za' + [char]0x017C + [char]0x00F3 + [char]0x0142 + [char]0x0107

# What Trino itself says to a statement: '' when it succeeds, else the error name.
function Ask-Trino([string]$sql) {
    $page = Invoke-RestMethod -Method Post -Uri "http://${TrinoHost}:$Port/v1/statement" -Body $sql `
        -Headers @{ 'X-Trino-User' = 'smoke' } -UseBasicParsing
    while ($page.PSObject.Properties['nextUri']) { $page = Invoke-RestMethod -Uri $page.nextUri -UseBasicParsing }
    if ($page.PSObject.Properties['error']) { return $page.error.errorName }
    return ''
}

# Run one query and read its only column; says at which step it failed.
function Read-One([string]$sql) {
    $r = @{ step = 'Execute'; message = ''; errors = 0; value = $null; type = 0; size = 0 }
    try {
        $rs = $conn.Execute($sql)
        $r.step = 'Fields.Item'
        $f = $rs.Fields.Item(0)
        $r.type = $f.Type
        $r.size = $f.DefinedSize
        $r.step = 'Value'
        $r.value = $f.Value
        $r.step = 'done'
        $rs.Close()
    } catch {
        $r.message = $_.Exception.Message
        $r.errors = $conn.Errors.Count
        $detail = foreach ($e in $conn.Errors) { "[$($e.SQLState)] native $($e.NativeError): $($e.Description)" }
        if ($detail) { $r.message += " $($detail -join ' | ')" }
        $conn.Errors.Clear()
    }
    return $r
}

# One query per type, so that a type MSDASQL cannot take does not hide the others.
# Name, statement, and the value expected from PowerShell's culture-invariant formatting.
$sizedTypes = @(
    @('integer',      'SELECT 1 AS c', '1'),
    @('bigint',       'SELECT CAST(1 AS bigint) AS c', '1'),
    @('double',       'SELECT CAST(1.5 AS double) AS c', '1.5'),
    @('decimal',      'SELECT CAST(1.5 AS decimal(10,2)) AS c', '1.50'),
    @('boolean',      'SELECT true AS c', 'True'),
    @('varchar-10',   "SELECT CAST('x' AS varchar(10)) AS c", 'x'),
    @('varchar-2048', "SELECT CAST('x' AS varchar(2048)) AS c", 'x'),
    @('date',         "SELECT DATE '2026-01-02' AS c", '01/02/2026 00:00:00'),
    @('timestamp',    "SELECT TIMESTAMP '2026-01-02 03:04:05.678' AS c", '01/02/2026 03:04:05'),
    @('timestamp-tz', "SELECT TIMESTAMP '2026-01-02 03:04:05.678 Europe/Warsaw' AS c", '01/02/2026 02:04:05'),
    @('non-ascii',    "SELECT '$text' AS c", $text)
)
foreach ($t in $sizedTypes) {
    $r = Read-One $t[1]
    $intact = $r.step -eq 'done' -and "$($r.value)" -ceq $t[2]
    $verdict = if ($intact) { 'agrees' } else { 'DIFFERS' }
    $seen = if ($r.step -eq 'done') { "ADO type $($r.type), DefinedSize $($r.size), value '$($r.value)'; as expected: $intact" }
            else { "failed at $($r.step): $($r.message)" }
    Record "column-$($t[0])" 'M-6' 'a column with a size reads through MSDASQL' $seen $verdict
}

# Types for which the driver reports no column size (SQLDescribeCol 0, SQL_DESC_LENGTH
# SQL_NO_TOTAL). A failure confirms the claim only when it is the bare E_FAIL, Trino
# accepts the same statement over REST, and the connection still works afterwards.
$unsizedTypes = @(
    @('varchar-unbounded', "SELECT CAST('x' AS varchar) AS c"),
    @('json',              "SELECT JSON '{""a"":1}' AS c"),
    @('array',             'SELECT ARRAY[1, 2] AS c'),
    @('uuid',              "SELECT UUID '12151fd2-7586-11e9-8f9e-2a86e4085a59' AS c"),
    @('varbinary',         "SELECT X'0102' AS c")
)
foreach ($t in $unsizedTypes) {
    $r = Read-One $t[1]
    $trino = Ask-Trino $t[1]
    $after = Read-One 'SELECT 1 AS c'
    $sound = $trino -eq '' -and $after.step -eq 'done'
    $verdict = if ($r.step -eq 'done') { 'DIFFERS' }
               elseif ($sound -and $r.errors -eq 0 -and $r.message -match '0x80004005') { 'agrees' }
               else { 'ERROR' }
    $seen = if ($r.step -eq 'done') { "ADO type $($r.type), DefinedSize $($r.size), value '$($r.value)'" }
            else { "failed at $($r.step): $($r.message); ADO errors: $($r.errors); over REST Trino answers '$(if ($trino) { $trino } else { 'ok' })'; next query on the connection: $($after.step)" }
    Record "column-$($t[0])" 'M-6' 'the driver reports no size for this type, and MSDASQL fails on it' $seen $verdict
}

# Is it the missing size that MSDASQL cannot take, or the 17 GB octet length the driver
# computes for such a column? These declare a size and grow towards that octet length.
foreach ($n in 1000000, 500000000, 1073741823) {
    $r = Read-One "SELECT CAST('x' AS varchar($n)) AS c"
    $seen = if ($r.step -eq 'done') { "ADO type $($r.type), DefinedSize $($r.size), value '$($r.value)'" }
            else { "failed at $($r.step): $($r.message)" }
    Record "length-$n" 'M-6' '' "varchar($n): $seen"
}

Attempt 'prepared' 'F-12' {
    $cmd = New-Object -ComObject ADODB.Command
    $cmd.ActiveConnection = $conn
    $cmd.CommandText = 'SELECT ? AS p'
    $cmd.Prepared = $true
    [void]$cmd.Parameters.Append($cmd.CreateParameter('p', 3, 1, 4, 42))
    $rs = $cmd.Execute()
    $verdict = if ("$($rs.Fields.Item(0).Value)" -eq '42') { 'agrees' } else { 'DIFFERS' }
    Record 'prepared' 'F-12' 'a prepared ADO command works without prepare-time metadata' `
        "a prepared ADODB.Command with one integer parameter returned '$($rs.Fields.Item(0).Value)' in field '$($rs.Fields.Item(0).Name)'" $verdict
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
    $verdict = if ($rs.CursorType -eq 0 -and $count -eq 25) { 'agrees' } else { 'DIFFERS' }
    Record 'static-cursor' 'O-5' 'a request for a static cursor is substituted with a forward-only one, not refused' `
        "asked for a server-side static cursor (3); got cursor type $($rs.CursorType), read $count rows, first name '$first'" $verdict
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
    $verdict = if (($catalogs.Keys -join ',') -eq 'memory') { 'agrees' } else { 'DIFFERS' }
    Record 'open-schema' 'F-11' 'with no catalog named, only the session catalog is searched' `
        "OpenSchema(adSchemaTables) returned $count tables from catalogs: $(($catalogs.Keys | Sort-Object) -join ', ')" $verdict
    $rs.Close()
}

$conn.Close()
Save
