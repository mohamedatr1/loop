# Nightly logical backup (Windows). Task Scheduler example:
#   powershell -File D:\loop\scripts\backup.ps1
$Dest = if ($env:LOOP_BACKUP_DIR) { $env:LOOP_BACKUP_DIR } else { ".\backups" }
New-Item -ItemType Directory -Force $Dest | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
loop backup create --file "$Dest\loop-backup-$Stamp.json"
Get-ChildItem "$Dest\loop-backup-*.json" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item -Force
Write-Output "backup written to $Dest\loop-backup-$Stamp.json"
