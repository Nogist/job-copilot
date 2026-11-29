# Job Copilot control script for Windows. Run:  .\jc.ps1 help
# Works with the PowerShell that comes with Windows (5.1) and with PowerShell 7.
param(
    [Parameter(Position = 0)] [string] $Command = "help",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)] [string[]] $Rest
)
# Docker prints progress on stderr; Windows PowerShell would treat that as fatal under "Stop".
$ErrorActionPreference = "Continue"
$Repo = $PSScriptRoot
Set-Location $Repo

function Say($msg)  { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host ""; Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

function Load-Env {
    if (-not (Test-Path ".env")) { Fail "No settings yet. Run: .\jc.ps1 setup" }
    $script:Env = @{}
    foreach ($line in Get-Content ".env") {
        $l = $line.Trim()
        if ($l -and -not $l.StartsWith("#") -and $l.Contains("=")) {
            $i = $l.IndexOf("=")
            $script:Env[$l.Substring(0, $i).Trim()] = $l.Substring($i + 1).Trim().Trim('"').Trim("'")
        }
    }
    if (-not $script:Env["JC_DATA_DIR"]) { Fail "JC_DATA_DIR is empty in .env. Run: .\jc.ps1 setup" }
    $script:DataDir    = $script:Env["JC_DATA_DIR"]
    $script:JcPort     = if ($script:Env["JC_PORT"]) { $script:Env["JC_PORT"] } else { "3200" }
    $script:RmPort     = if ($script:Env["RM_PORT"]) { $script:Env["RM_PORT"] } else { "3100" }
    $script:HelperPort = if ($script:Env["HELPER_PORT"]) { $script:Env["HELPER_PORT"] } else { "3299" }
    $script:RmVolume   = if ($script:Env["RM_VOLUME"]) { $script:Env["RM_VOLUME"] } else { "resume-data" }
    $script:State = Join-Path $script:DataDir "copilot-data"
    foreach ($d in @("$script:State/logs", "$script:State/backups", "$script:DataDir/applications", "$script:DataDir/masters")) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
    # Give the containers this computer's time zone (needs PowerShell 7 to convert; otherwise UTC).
    if (-not $env:TZ) {
        try {
            $iana = $null
            if ([System.TimeZoneInfo]::TryConvertWindowsIdToIanaId([System.TimeZoneInfo]::Local.Id, [ref]$iana)) { $env:TZ = $iana }
        } catch { }
    }
}

function Test-Url($url) {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri $url -ErrorAction Stop | Out-Null; return $true } catch { return $false }
}

function Docker-Ok {
    $null = & docker info 2>$null
    return ($LASTEXITCODE -eq 0)
}

function Ensure-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Fail "Docker isn't installed. Install Docker Desktop (README, Windows step 1) and try again."
    }
    if (Docker-Ok) { return }
    $exe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (Test-Path $exe) {
        Say "Starting Docker Desktop (this can take a minute)"
        Start-Process $exe | Out-Null
    }
    for ($i = 0; $i -lt 90; $i++) { if (Docker-Ok) { return }; Start-Sleep 2 }
    Fail "Docker didn't start. Open Docker Desktop yourself, wait until it says it's running, then try again."
}

function Find-Python {
    foreach ($c in @("py", "python", "python3")) {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notlike "*WindowsApps*") { return $cmd.Source }
    }
    return $null
}

function Helper-Running { return (Test-Url "http://127.0.0.1:$script:HelperPort/status") }

function Start-Helper {
    if (Helper-Running) { return }
    $py = Find-Python
    if (-not $py) { Write-Host "Note: Python isn't installed, so the Run now button is off. See the README (Windows step 4)."; return }
    $p = Start-Process -ErrorAction Stop -FilePath $py -ArgumentList "`"$Repo/helper/helper.py`"" -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput "$script:State/logs/helper.log" -RedirectStandardError "$script:State/logs/helper-errors.log"
    Set-Content -Path "$script:State/helper.pid" -Value $p.Id
    Start-Sleep 1
}

function Stop-Helper {
    $pidFile = "$script:State/helper.pid"
    if (Test-Path $pidFile) {
        $hp = Get-Content $pidFile
        Stop-Process -Id $hp -Force -ErrorAction SilentlyContinue
        Remove-Item $pidFile -Force
    }
}

function Cmd-Setup {
    Say "Setting up Job Copilot"
    if ((Test-Path ".env") -and (Select-String -Path ".env" -Pattern "^JC_DATA_DIR=.+" -Quiet)) {
        Write-Host "Already set up. To change the data folder, edit the .env file in $Repo"
        return
    }
    $default = Join-Path $env:USERPROFILE "Documents\Job-Copilot-Data"
    $answer = Read-Host "Where should your data (CVs, applications, backups) be kept? Press Enter for $default"
    $dir = if ($answer) { $answer } else { $default }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $dir = (Resolve-Path $dir).Path -replace "\\", "/"     # Docker prefers forward slashes
    $lines = Get-Content ".env.example" | ForEach-Object { if ($_ -like "JC_DATA_DIR=*") { "JC_DATA_DIR=$dir" } else { $_ } }
    # Plain \n line endings and no BOM, so Docker reads the values exactly.
    [System.IO.File]::WriteAllText("$Repo/.env", (($lines -join "`n") + "`n"))
    Write-Host "Saved. Your data folder is $dir"
    Write-Host "Next: double-click 'Start Job Copilot' (or run .\jc.ps1 start)"
}

function Cmd-Start($noOpen) {
    Load-Env
    Ensure-Docker
    $names = & docker ps -a --format "{{.Names}}"
    if ($names -contains "resume-matcher") {
        $labels = (& docker inspect --format '{{json .Config.Labels}}' resume-matcher) | ConvertFrom-Json
        $proj = $null
        if ($labels) { $proj = $labels.PSObject.Properties["com.docker.compose.project"] }
        if (-not $proj) { Say "Replacing an old Resume Matcher container (its saved data is kept)"; & docker rm -f resume-matcher | Out-Null }
    }
    Say "Starting Job Copilot (the first start downloads about 2 GB and takes a few minutes)"
    & docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { Fail "Docker couldn't start the app. Run .\jc.ps1 logs and see the README's troubleshooting section." }
    Write-Host -NoNewline "Waiting for the dashboard"
    for ($i = 0; $i -lt 90; $i++) { if (Test-Url "http://localhost:$script:JcPort/api/summary") { break }; Write-Host -NoNewline "."; Start-Sleep 2 }
    Write-Host ""
    for ($i = 0; $i -lt 90; $i++) { if (Test-Url "http://localhost:$script:RmPort/api/v1/health") { break }; Start-Sleep 2 }
    try {
        $status = Invoke-RestMethod -TimeoutSec 10 -ErrorAction Stop -Uri "http://localhost:$script:RmPort/api/v1/status"
        if (-not $status.agent_mode) {
            Invoke-RestMethod -Method Put -TimeoutSec 10 -ContentType "application/json" -Body '{"provider":"agent"}' `
                -Uri "http://localhost:$script:RmPort/api/v1/config/llm-api-key" | Out-Null
        }
    } catch { }
    Start-Helper
    Say "Job Copilot is running"
    Write-Host "Dashboard:       http://localhost:$script:JcPort"
    Write-Host "Resume Matcher:  http://localhost:$script:RmPort"
    if (Helper-Running) { Write-Host "Run now button:  ready" } else { Write-Host "Run now button:  off (see $script:State/logs/helper-errors.log)" }
    if (-not $noOpen) { Start-Process "http://localhost:$script:JcPort" }
}

function Cmd-Stop {
    Load-Env
    Stop-Helper
    & docker compose stop 2>$null | Out-Null
    Write-Host "Job Copilot is stopped."
}

function Cmd-Status {
    Load-Env
    & docker compose ps
    if (Helper-Running) { Write-Host "Helper: running on port $script:HelperPort" } else { Write-Host "Helper: not running" }
    Write-Host "Data folder: $script:DataDir"
}

function Cmd-ConnectClaude {
    Load-Env
    $docker = (Get-Command docker).Source
    Say "Connecting Claude Code"
    if (Get-Command claude -ErrorAction SilentlyContinue) {
        & claude mcp remove job-copilot -s user 2>$null | Out-Null
        & claude mcp remove resume-matcher -s user 2>$null | Out-Null
        & claude mcp add --scope user job-copilot '--' $docker exec -i job-copilot python -m copilot.mcp_server | Out-Null
        & claude mcp add --scope user resume-matcher '--' $docker exec -i -w /app/backend resume-matcher python -m app.mcp_server.server | Out-Null
        Write-Host "Done. Check with: claude mcp list"
    } else {
        Write-Host "Claude Code isn't installed, skipping (README, Windows step 4)."
    }
    $cfgDir = Join-Path $env:APPDATA "Claude"
    if (Test-Path $cfgDir) {
        Say "Connecting the Claude desktop app"
        $cfg = Join-Path $cfgDir "claude_desktop_config.json"
        $data = [ordered]@{}
        if (Test-Path $cfg) {
            Copy-Item $cfg "$cfg.backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
            $raw = Get-Content $cfg -Raw
            if ($raw.Trim()) { $obj = $raw | ConvertFrom-Json; foreach ($p in $obj.PSObject.Properties) { $data[$p.Name] = $p.Value } }
        }
        $servers = [ordered]@{}
        if ($data.Contains("mcpServers")) { foreach ($p in $data["mcpServers"].PSObject.Properties) { $servers[$p.Name] = $p.Value } }
        $servers["job-copilot"] = [ordered]@{ command = $docker; args = @("exec", "-i", "job-copilot", "python", "-m", "copilot.mcp_server") }
        $servers["resume-matcher"] = [ordered]@{ command = $docker; args = @("exec", "-i", "-w", "/app/backend", "resume-matcher", "python", "-m", "app.mcp_server.server") }
        $data["mcpServers"] = $servers
        [System.IO.File]::WriteAllText($cfg, ($data | ConvertTo-Json -Depth 20))
        Write-Host "Done. Quit the Claude app fully (right-click its tray icon, Quit) and open it again."
    }
}

function Cmd-Backup {
    Load-Env
    try { $r = Invoke-RestMethod -Method Post -TimeoutSec 300 -ErrorAction Stop -Uri "http://localhost:$script:JcPort/api/backups" }
    catch { Fail "The dashboard isn't running. Start Job Copilot first." }
    Write-Host "Backup saved: $script:State/backups/$($r.name)"
}

function Cmd-Restore($zip) {
    Load-Env
    if (-not $zip -or -not (Test-Path $zip)) { Fail "Usage: .\jc.ps1 restore C:\path\to\job-copilot-backup.zip" }
    $zip = (Resolve-Path $zip).Path
    $py = Find-Python
    if (-not $py) { Fail "Restoring needs Python (README, Windows step 4)." }
    Ensure-Docker
    Stop-Helper
    Say "Stopping Job Copilot"
    & docker compose stop 2>$null | Out-Null
    & docker compose create 2>$null | Out-Null      # makes sure Resume Matcher's storage exists
    Say "Restoring $(Split-Path $zip -Leaf)"
    & $py -c "import sys; sys.path.insert(0, sys.argv[4]); from copilot import backup as b; b.restore(sys.argv[1], sys.argv[2], rm_volume=sys.argv[3])" $zip $script:DataDir $script:RmVolume $Repo
    if ($LASTEXITCODE -ne 0) { Fail "Restore failed. Your previous database was kept in $script:State." }
    Cmd-Start $true
}

function Cmd-Logs {
    Load-Env
    & docker compose logs --tail 80
    if (Test-Path "$script:State/logs/helper-errors.log") { Get-Content "$script:State/logs/helper-errors.log" -Tail 20 }
}

function Cmd-Update {
    Load-Env
    Say "Getting the latest version"
    & git pull --ff-only
    if ($LASTEXITCODE -ne 0) { Fail "Couldn't update. If you changed files in this folder, see the README." }
    Stop-Helper
    Cmd-Start $false
}

switch ($Command.ToLower()) {
    "setup"          { Cmd-Setup }
    "start"          { Cmd-Start ($Rest -contains "--no-open") }
    "stop"           { Cmd-Stop }
    "status"         { Cmd-Status }
    "connect-claude" { Cmd-ConnectClaude }
    "backup"         { Cmd-Backup }
    "restore"        { Cmd-Restore ($Rest | Select-Object -First 1) }
    "logs"           { Cmd-Logs }
    "update"         { Cmd-Update }
    default {
        Write-Host @"
Job Copilot commands (run them in this folder, in PowerShell):
  .\jc.ps1 setup            first time only: choose your data folder
  .\jc.ps1 start            start everything and open the dashboard
  .\jc.ps1 stop             stop everything
  .\jc.ps1 status           show what's running
  .\jc.ps1 connect-claude   connect Claude Code and the Claude app to Job Copilot
  .\jc.ps1 backup           save a backup file
  .\jc.ps1 restore FILE     restore a backup file (replaces current data)
  .\jc.ps1 logs             show recent logs, for troubleshooting
  .\jc.ps1 update           get the latest version and restart
"@
    }
}
