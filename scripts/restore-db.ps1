<#
.SYNOPSIS
    Restores the database from a backup made by backup-db.ps1 (docs/runbook.md).

.DESCRIPTION
    REPLACES everything in the database with the backup's content. Steps:
      1. stops the services that write to or read from the database,
      2. copies the dump into the postgres container,
      3. pg_restore --clean --if-exists: drops each object the dump contains, then
         creates it again from the dump (--single-transaction: all or nothing),
      4. starts the services again.
    The database users (the web interface's read-only login) live outside the database
    and are not touched; their rights (GRANTs) are in the dump.

.PARAMETER File
    The dump to restore, e.g. backups\interpol-20261130-230000.dump

.EXAMPLE
    .\scripts\restore-db.ps1 -File backups\interpol-20261130-230000.dump
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$File
)
$ErrorActionPreference = "Stop"

# Runs a native command (docker) and stops the script if it fails. Windows PowerShell 5.1
# does not stop on a failing native command by itself, so the exit code is checked here.
function Invoke-Checked {
    param([scriptblock]$Command)
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed (exit code $LASTEXITCODE): $Command"
    }
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path $File)) {
    throw "No such file: $File"
}

$answer = Read-Host "Every row in the database will be replaced by $File. Type YES to go on"
if ($answer -cne "YES") {
    Write-Host "Stopped; nothing changed."
    exit 1
}

# Services that touch the database. collector and face-worker are in profiles; stopping
# a service that is not running does nothing.
$services = @("web", "ingestor", "face-worker", "collector")

Write-Host "1/4 stop $($services -join ', ')"
Invoke-Checked { docker compose --profile collector --profile face-worker stop @services }

Write-Host "2/4 copy the dump into the postgres container"
Invoke-Checked { docker compose cp $File postgres:/tmp/restore.dump }

Write-Host "3/4 pg_restore"
Invoke-Checked { docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --single-transaction /tmp/restore.dump' }
Invoke-Checked { docker compose exec -T postgres rm -f /tmp/restore.dump }

Write-Host "4/4 start web and ingestor again (collector and face-worker: start them yourself if you use them)"
Invoke-Checked { docker compose up -d web ingestor }

Write-Host "Done."
