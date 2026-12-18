param(
  [ValidateSet("start", "stop", "status", "install", "uninstall", "supervise")]
  [string]$Action = "status",
  [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]*$')]
  [string]$Distro = "Ubuntu-22.04"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VbsPath = Join-Path $ScriptDir "wsl-keepalive.vbs"
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RunName = "HarmonyAuralisWSLKeepAlive"
$SupervisorPath = $PSCommandPath

function Get-SupervisorProcesses {
  Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      $_.CommandLine -and $_.CommandLine -match [regex]::Escape($SupervisorPath) -and
      $_.CommandLine -match '-Action\s+supervise' -and
      $_.CommandLine -match [regex]::Escape('"' + $Distro + '"')
    }
}

function Stop-LegacyLaunchers {
  Get-CimInstance Win32_Process -Filter "Name = 'wscript.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match [regex]::Escape($VbsPath) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Get-KeepAliveProcesses {
  Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match "sleep\s+infinity" -and $_.CommandLine -match [regex]::Escape($Distro) }
}

function Start-KeepAlive {
  Stop-LegacyLaunchers
  $existing = @(Get-SupervisorProcesses)
  if ($existing.Count -gt 0) {
    Write-Output "[keepalive] Supervisor already running (PID: $($existing[0].ProcessId)) for $Distro."
  } else {
    Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$SupervisorPath`" -Action supervise -Distro `"$Distro`"" -WindowStyle Hidden
  }
  for ($attempt = 0; $attempt -lt 30; $attempt++) {
    $supervisors = @(Get-SupervisorProcesses)
    $children = @(Get-KeepAliveProcesses)
    if ($supervisors.Count -gt 0 -and $children.Count -gt 0) {
      Write-Output "[keepalive] Supervisor PID: $($supervisors[0].ProcessId); WSL keeper PID: $($children[0].ProcessId)."
      return
    }
    Start-Sleep -Milliseconds 500
  }
  throw "Could not verify the supervisor and WSL keeper for $Distro. Check wsl --list --verbose."
}

function Stop-KeepAlive {
  # Stop Windows supervision first, otherwise killing sleep immediately restarts WSL.
  foreach ($supervisor in @(Get-SupervisorProcesses)) {
    Stop-Process -Id $supervisor.ProcessId -Force -ErrorAction SilentlyContinue
  }
  Stop-LegacyLaunchers
  $procs = @(Get-KeepAliveProcesses)
  if ($procs.Count -eq 0) {
    Write-Output "[keepalive] Supervisor and WSL keeper stopped."
    return
  }
  foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
  }
  Write-Output "[keepalive] Stopped $($procs.Count) background keeper process(es)."
}

switch ($Action) {
  "supervise" {
    $mutex = New-Object System.Threading.Mutex($false, "Local\HarmonyAuralisWSLKeepAlive_$Distro")
    if (-not $mutex.WaitOne(0)) { $mutex.Dispose(); return }
    $stdinFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stdin"
    $stdoutFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stdout.log"
    $stderrFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stderr.log"
    Set-Content -LiteralPath $stdinFile -Value '' -NoNewline
    try {
      while ($true) {
        try {
          # A hidden Windows host has no console handles. Give WSL independent
          # streams so closing the terminal that installed us cannot end it.
          $keeper = Start-Process -FilePath "wsl.exe" -ArgumentList "--distribution $Distro --exec sleep infinity" -WindowStyle Hidden -PassThru -RedirectStandardInput $stdinFile -RedirectStandardOutput $stdoutFile -RedirectStandardError $stderrFile
          $keeper.WaitForExit()
          $keeper.Dispose()
        } catch {
          $_ | Out-String | Set-Content -LiteralPath $stderrFile
          # Windows supervision survives temporary WSL startup failures.
        }
        Start-Sleep -Seconds 5
      }
    } finally {
      $mutex.ReleaseMutex()
      $mutex.Dispose()
    }
  }
  "start" {
    Start-KeepAlive
  }
  "stop" {
    Stop-KeepAlive
  }
  "install" {
    Set-ItemProperty -Path $RunKey -Name $RunName -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$SupervisorPath`" -Action supervise -Distro `"$Distro`""
    Write-Output "[keepalive] Enabled Windows logon auto-start ($RunName)."
    Start-KeepAlive
  }
  "uninstall" {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
    Write-Output "[keepalive] Removed Windows logon auto-start ($RunName)."
    Stop-KeepAlive
  }
  "status" {
    $supervisors = @(Get-SupervisorProcesses)
    $procs = @(Get-KeepAliveProcesses)
    $auto = (Get-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue).$RunName
    Write-Output ("Supervisor        : " + $(if ($supervisors.Count -gt 0) { "RUNNING (PID: $($supervisors[0].ProcessId))" } else { "STOPPED" }))
    Write-Output ("Keep-alive process : " + $(if ($procs.Count -gt 0) { "RUNNING (PID: $($procs[0].ProcessId))" } else { "STOPPED" }))
    Write-Output ("Windows auto-start : " + $(if ($auto) { "ENABLED ($auto)" } else { "DISABLED" }))
  }
}
