param(
  [ValidateSet("start", "stop", "status", "install", "uninstall")]
  [string]$Action = "status",
  [string]$Distro = "Ubuntu-22.04"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VbsPath = Join-Path $ScriptDir "wsl-keepalive.vbs"
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RunName = "HarmonyAuralisWSLKeepAlive"

function Get-KeepAliveProcesses {
  Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match "sleep\s+infinity" -and $_.CommandLine -match [regex]::Escape($Distro) }
}

function Start-KeepAlive {
  $existing = @(Get-KeepAliveProcesses)
  if ($existing.Count -gt 0) {
    Write-Output "[keepalive] Already running (PID: $($existing[0].ProcessId)) for $Distro."
    return
  }
  Start-Process -FilePath "wscript.exe" -ArgumentList "`"$VbsPath`"" -WindowStyle Hidden
  Start-Sleep -Seconds 2
  $started = @(Get-KeepAliveProcesses)
  if ($started.Count -gt 0) {
    Write-Output "[keepalive] Started hidden background keeper (PID: $($started[0].ProcessId)) for $Distro."
  } else {
    throw "Failed to verify wsl.exe keep-alive process."
  }
}

function Stop-KeepAlive {
  $procs = @(Get-KeepAliveProcesses)
  if ($procs.Count -eq 0) {
    Write-Output "[keepalive] Not running."
    return
  }
  foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
  }
  Write-Output "[keepalive] Stopped $($procs.Count) background keeper process(es)."
}

switch ($Action) {
  "start" {
    Start-KeepAlive
  }
  "stop" {
    Stop-KeepAlive
  }
  "install" {
    Set-ItemProperty -Path $RunKey -Name $RunName -Value "wscript.exe `"$VbsPath`""
    Write-Output "[keepalive] Enabled Windows logon auto-start ($RunName)."
    Start-KeepAlive
  }
  "uninstall" {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
    Write-Output "[keepalive] Removed Windows logon auto-start ($RunName)."
    Stop-KeepAlive
  }
  "status" {
    $procs = @(Get-KeepAliveProcesses)
    $auto = (Get-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue).$RunName
    Write-Output ("Keep-alive process : " + $(if ($procs.Count -gt 0) { "RUNNING (PID: $($procs[0].ProcessId))" } else { "STOPPED" }))
    Write-Output ("Windows auto-start : " + $(if ($auto) { "ENABLED ($auto)" } else { "DISABLED" }))
  }
}

