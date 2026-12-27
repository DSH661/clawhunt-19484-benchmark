"""Start a native PostgreSQL 16 instance on Windows (no Docker required).

Usage:
  powershell -ExecutionPolicy Bypass -File scripts\native_pg.ps1 start
  powershell -ExecutionPolicy Bypass -File scripts\native_pg.ps1 stop
"""
param(
    [Parameter(Mandatory = $true)]
    [string]$Action,
    [string]$DataDir = "$env:TEMP\dispatch-pgdata",
    [int]$Port = 54329
)

$pgBin = if ($env:PGBIN) { $env:PGBIN } else { "C:\Program Files\PostgreSQL\16\bin" }
if (-not (Test-Path (Join-Path $pgBin "pg_ctl.exe"))) {
    Write-Error "pg_ctl.exe not found in $pgBin (set `$env:PGBIN to your PostgreSQL 16 bin directory)"
    exit 1
}

if ($Action -eq "start") {
    if (-not (Test-Path $DataDir)) {
        & (Join-Path $pgBin "initdb.exe") -D $DataDir -U postgres -A trust --encoding=UTF8 | Out-Null
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Output "initialized data dir $DataDir"
    }
    & (Join-Path $pgBin "pg_ctl.exe") -D $DataDir -o "-p $Port -c listen_addresses=127.0.0.1 -c log_statement=all -c lc_messages=C" -l "$DataDir\postgresql.log" start
    if ($LASTEXITCODE -ne 0) {
        # maybe already running
        & (Join-Path $pgBin "pg_ctl.exe") -D $DataDir status
        exit 0
    }
    Write-Output "PostgreSQL 16 started on 127.0.0.1:$Port (log: $DataDir\postgresql.log)"
}
elseif ($Action -eq "stop") {
    & (Join-Path $pgBin "pg_ctl.exe") -D $DataDir stop
}
elseif ($Action -eq "status") {
    & (Join-Path $pgBin "pg_ctl.exe") -D $DataDir status
}
else {
    Write-Error "unknown action $Action"
    exit 1
}
