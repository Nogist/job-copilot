$ErrorActionPreference = "SilentlyContinue"
$pidFile = "C:\Users\HP\Documents\Job-Copilot-Data\copilot-data\helper.pid"
if (Test-Path $pidFile) {
  Stop-Process -Id (Get-Content $pidFile) -Force
  Remove-Item $pidFile -Force
}
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -and ($_.CommandLine -like "*helper\helper.py*" -or $_.CommandLine -like "*helper/helper.py*") } |
  ForEach-Object { Write-Host "Stopping helper PID $($_.ProcessId)"; Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Seconds 1
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
# script lives in job-copilot/tools → repo is job-copilot
$repo = Split-Path $PSScriptRoot -Parent
Set-Location $repo
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { $py = "C:\Users\HP\AppData\Local\Programs\Python\Python312\python.exe" }
$logDir = "C:\Users\HP\Documents\Job-Copilot-Data\copilot-data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$p = Start-Process -FilePath $py -ArgumentList "`"$repo\helper\helper.py`"" -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$logDir\helper.log" -RedirectStandardError "$logDir\helper-errors.log"
Set-Content -Path $pidFile -Value $p.Id
Start-Sleep -Seconds 2
Write-Host "Helper started PID $($p.Id)"
try {
  $status = Invoke-RestMethod -Uri "http://127.0.0.1:3299/status" -TimeoutSec 5
  $status | ConvertTo-Json -Compress
} catch {
  Write-Host "STATUS_FAIL: $_"
}
