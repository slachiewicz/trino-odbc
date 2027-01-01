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
    try { & $body } catch {
        $detail = foreach ($e in $conn.Errors) { "[$($e.SQLState)] native $($e.NativeError): $($e.Description)" }
        Record $id $req '' "failed: $($_.Exception.Message) $($detail -join ' | ')" 'info'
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

# One query per type, so that a type MSDASQL cannot take does not hide the others.
$columns = [ordered]@{
    'integer'           = 'SELECT 1 AS c'
    'bigint'            = 'SELECT CAST(1 AS bigint) AS c'
    'double'            = 'SELECT CAST(1.5 AS double) AS c'
    'decimal'           = 'SELECT CAST(1.5 AS decimal(10,2)) AS c'
    'boolean'           = 'SELECT true AS c'
    'varchar-10'        = "SELECT CAST('x' AS varchar(10)) AS c"
    'varchar-unbounded' = "SELECT CAST('x' AS varchar) AS c"
    'json'              = "SELECT JSON '{""a"":1}' AS c"
    'array'             = 'SELECT ARRAY[1, 2] AS c'
    'uuid'              = "SELECT UUID '12151fd2-7586-11e9-8f9e-2a86e4085a59' AS c"
    'varbinary'         = 'SELECT X''0102'' AS c'
    'date'              = "SELECT DATE '2026-01-02' AS c"
    'timestamp'         = "SELECT TIMESTAMP '2026-01-02 03:04:05.678' AS c"
    'timestamp-tz'      = "SELECT TIMESTAMP '2026-01-02 03:04:05.678 Europe/Warsaw' AS c"
    'non-ascii'         = "SELECT '$text' AS c"
}
# Types for which the driver reports no column size (SQLDescribeCol 0, SQL_DESC_LENGTH SQL_NO_TOTAL).
$unsized = @('varchar-unbounded', 'json', 'array', 'uuid', 'varbinary')
foreach ($name in $columns.Keys) {
    $sized = $unsized -notcontains $name
    $claim = if ($sized) { 'a column with a size reads through MSDASQL' }
             else { 'the driver reports no size for this type, and MSDASQL then fails the whole query' }
    try {
        $rs = $conn.Execute($columns[$name])
        $f = $rs.Fields.Item(0)
        $value = $f.Value
        if ($value -is [byte[]]) { $value = [BitConverter]::ToString($value) }
        $note = ''
        $ok = $true
        if ($name -eq 'non-ascii') { $ok = $value -eq $text; $note = "; arrived intact: $ok" }
        $verdict = if ($sized -and $ok) { 'agrees' } else { 'DIFFERS' }
        Record "column-$name" 'M-6' $claim "ADO type $($f.Type), DefinedSize $($f.DefinedSize), value '$value'$note" $verdict
        $rs.Close()
    } catch {
        $detail = foreach ($e in $conn.Errors) { "[$($e.SQLState)] native $($e.NativeError): $($e.Description)" }
        $verdict = if ($sized) { 'DIFFERS' } else { 'agrees' }
        Record "column-$name" 'M-6' $claim "failed: $($_.Exception.Message) $($detail -join ' | ')" $verdict
        $conn.Errors.Clear()
    }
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
