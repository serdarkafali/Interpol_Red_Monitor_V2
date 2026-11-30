<#
.SYNOPSIS
    Takes a backup of the PostgreSQL database into backups\ (docs/runbook.md).

.DESCRIPTION
    pg_dump runs INSIDE the postgres container (its version always matches the server)
    and writes a custom-format dump (-Fc: compressed, restorable table by table) to the
    container's /tmp. The file is then copied out with "docker compose cp". The dump is
    not piped through PowerShell, because PowerShell's ">" re-encodes text and would
    corrupt the binary file.

    The backup holds personal data (notices, photos' metadata, face vectors): backups\ is
    git-ignored and must stay on this computer.

.EXAMPLE
    .\scripts\backup-db.ps1
#>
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

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$name = "interpol-$stamp.dump"
New-Item -ItemType Directory -Force -Path "backups" | Out-Null

Write-Host "1/3 pg_dump in the postgres container"
# Single quotes: $POSTGRES_USER and $POSTGRES_DB are read by the container's shell.
Invoke-Checked { docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/backup.dump' }

Write-Host "2/3 copy it to backups\$name"
Invoke-Checked { docker compose cp postgres:/tmp/backup.dump "backups/$name" }

Write-Host "3/3 remove the copy inside the container"
Invoke-Checked { docker compose exec -T postgres rm -f /tmp/backup.dump }

$size = [math]::Round((Get-Item "backups/$name").Length / 1MB, 2)
Write-Host "Done: backups\$name ($size MB)"
