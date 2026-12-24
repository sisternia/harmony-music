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
$TaskName = "HarmonyAuralisWSLKeepAlive"
$SupervisorPath = $PSCommandPath
$LogFile = Join-Path $env:TEMP "harmony-wsl-$Distro.supervisor.log"

function Write-SupervisorLog {
  param([string]$Message)
  try {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $LogFile) {
      $lines = @(Get-Content -LiteralPath $LogFile -ErrorAction SilentlyContinue)
      if ($lines.Count -gt 240) {
        $lines | Select-Object -Last 160 | Set-Content -LiteralPath $LogFile -Encoding UTF8 -ErrorAction SilentlyContinue
      }
    }
  } catch {
    # Logging must never crash the supervisor
  }
}

function Get-SupervisorProcesses {
  $escapedScript = [regex]::Escape($SupervisorPath)
  $escapedDistro = [regex]::Escape($Distro)
  Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      $_.CommandLine -and
      $_.CommandLine -match $escapedScript -and
      $_.CommandLine -match '-Action\s+["'']?supervise["'']?' -and
      $_.CommandLine -match ('-Distro\s+["'']?' + $escapedDistro + '["'']?')
    }
}

function Stop-LegacyLaunchers {
  Get-CimInstance Win32_Process -Filter "Name = 'wscript.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match [regex]::Escape($VbsPath) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Get-KeepAliveProcesses {
  $escapedDistro = [regex]::Escape($Distro)
  Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      $_.CommandLine -and
      $_.CommandLine -match "sleep\s+infinity" -and
      $_.CommandLine -match $escapedDistro
    }
}

function Get-WatchdogTask {
  Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

function Register-WatchdogTask {
  $arg = ('//B "{0}" "{1}"' -f $VbsPath, $Distro)
  $actionObj = New-ScheduledTaskAction -Execute "wscript.exe" -Argument $arg
  $userId = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
  $triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $userId),
    (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 2))
  )
  $settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -MultipleInstances IgnoreNew `
    -Hidden

  Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $actionObj `
    -Trigger $triggers `
    -Settings $settings `
    -Description "Keeps Harmony Auralis WSL2 + Docker containers & Cloudflare Tunnel alive across terminal closes, wsl --shutdown, Sleep/Wake, and Windows reboots." `
    -Force | Out-Null
}

function Launch-DetachedSupervisor {
  # Prefer launching via Task Scheduler so the supervisor is owned by svchost.exe,
  # completely outside the calling terminal/IDE Job Object.
  $task = Get-WatchdogTask
  if ($task) {
    try {
      if ($task.State -eq "Disabled") {
        Enable-ScheduledTask -TaskName $TaskName | Out-Null
      }
      Start-ScheduledTask -TaskName $TaskName
      return
    } catch {
      # Fall back to WMI detached creation below
    }
  }

  # WMI Win32_Process.Create spawns under WmiPrvSE.exe (also detached from terminal Job Objects).
  $cmdLine = ('wscript.exe //B "{0}" "{1}"' -f $VbsPath, $Distro)
  try {
    $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmdLine } -ErrorAction Stop
    if ($res.ReturnValue -eq 0) { return }
  } catch {
    # Final fallback
  }
  Start-Process -FilePath "wscript.exe" -ArgumentList ('//B "{0}" "{1}"' -f $VbsPath, $Distro) -WindowStyle Hidden
}

function Ensure-DockerAndContainers {
  param([int]$MaxWaitSec = 30)

  $deadline = (Get-Date).AddSeconds($MaxWaitSec)
  $dockerReady = $false
  while ((Get-Date) -lt $deadline) {
    try {
      $null = & wsl.exe --distribution $Distro --exec sh -lc "docker info >/dev/null 2>&1"
      if ($LASTEXITCODE -eq 0) {
        $dockerReady = $true
        break
      }
    } catch {
      # WSL still booting
    }
    Start-Sleep -Seconds 2
  }

  if (-not $dockerReady) {
    Write-SupervisorLog "Docker daemon not ready yet inside $Distro after ${MaxWaitSec}s."
    return
  }

  try {
    $stoppedRaw = & wsl.exe --distribution $Distro --exec sh -lc "docker ps -a --filter 'name=harmony-auralis-' --filter 'status=exited' --filter 'status=created' --filter 'status=dead' --format '{{.Names}}'" 2>$null
    $stopped = @($stoppedRaw | Where-Object { $_ -and $_.Trim() -ne "" } | ForEach-Object { $_.Trim() })
    if ($stopped.Count -gt 0) {
      $namesArg = $stopped -join " "
      Write-SupervisorLog "Reviving stopped containers: $namesArg"
      $null = & wsl.exe --distribution $Distro --exec sh -lc "docker start $namesArg >/dev/null 2>&1"
    }
  } catch {
    Write-SupervisorLog ("Container check warning: " + $_.Exception.Message)
  }
}

function Start-KeepAlive {
  Stop-LegacyLaunchers
  $existing = @(Get-SupervisorProcesses)
  if ($existing.Count -gt 0) {
    Write-Output "[keepalive] Supervisor already running (PID: $($existing[0].ProcessId)) for $Distro."
    $children = @(Get-KeepAliveProcesses)
    if ($children.Count -gt 0) {
      Write-Output "[keepalive] WSL keeper PID: $($children[0].ProcessId)."
      return
    }
  } else {
    Launch-DetachedSupervisor
  }

  for ($attempt = 0; $attempt -lt 40; $attempt++) {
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
  # Temporarily disable the 2-minute watchdog task so it does not immediately revive WSL.
  $task = Get-WatchdogTask
  if ($task) {
    try {
      Disable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
      Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
    } catch {
      # Ignore if already disabled
    }
  }

  foreach ($supervisor in @(Get-SupervisorProcesses)) {
    Stop-Process -Id $supervisor.ProcessId -Force -ErrorAction SilentlyContinue
  }
  Stop-LegacyLaunchers

  $procs = @(Get-KeepAliveProcesses)
  if ($procs.Count -eq 0) {
    Write-Output "[keepalive] Supervisor and WSL keeper stopped (watchdog task paused until -Action start)."
    return
  }
  foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
  }
  Write-Output "[keepalive] Stopped $($procs.Count) background keeper process(es) (watchdog task paused until -Action start)."
}

switch ($Action) {
  "supervise" {
    $createdNew = $false
    $mutex = New-Object System.Threading.Mutex($true, "Local\HarmonyAuralisWSLKeepAlive_$Distro", [ref]$createdNew)
    if (-not $createdNew) {
      $mutex.Dispose()
      return
    }

    $stdinFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stdin"
    $stdoutFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stdout.log"
    $stderrFile = Join-Path $env:TEMP "harmony-wsl-$Distro.stderr.log"
    Set-Content -LiteralPath $stdinFile -Value '' -NoNewline

    Write-SupervisorLog "Supervisor started (PID=$PID, Distro=$Distro)."
    try {
      # Clean up orphaned sleep-infinity processes from any dead previous supervisor
      foreach ($orphan in @(Get-KeepAliveProcesses)) {
        Stop-Process -Id $orphan.ProcessId -Force -ErrorAction SilentlyContinue
      }

      while ($true) {
        $keeper = $null
        try {
          $keeper = Start-Process -FilePath "wsl.exe" `
            -ArgumentList "--distribution $Distro --exec sleep infinity" `
            -WindowStyle Hidden `
            -PassThru `
            -RedirectStandardInput $stdinFile `
            -RedirectStandardOutput $stdoutFile `
            -RedirectStandardError $stderrFile

          Write-SupervisorLog "Started WSL keeper (PID=$($keeper.Id)) for $Distro."

          # Immediately ensure Docker daemon & Harmony Auralis containers are running
          Start-Sleep -Seconds 3
          if (-not $keeper.HasExited) {
            Ensure-DockerAndContainers -MaxWaitSec 35
          }

          # Poll periodically while keeper is alive to self-heal after Sleep/Wake or container exits
          $lastCheck = Get-Date
          while (-not $keeper.HasExited) {
            Start-Sleep -Seconds 5
            if (((Get-Date) - $lastCheck).TotalSeconds -ge 60) {
              $lastCheck = Get-Date
              if (-not $keeper.HasExited) {
                Ensure-DockerAndContainers -MaxWaitSec 15
              }
            }
          }

          Write-SupervisorLog "WSL keeper exited (PID=$($keeper.Id), ExitCode=$($keeper.ExitCode)). Reviving in 4s..."
        } catch {
          Write-SupervisorLog ("Supervisor error: " + $_.Exception.Message)
          $_ | Out-String | Set-Content -LiteralPath $stderrFile -ErrorAction SilentlyContinue
        } finally {
          if ($keeper) {
            try { $keeper.Dispose() } catch {}
          }
        }
        Start-Sleep -Seconds 4
      }
    } finally {
      Write-SupervisorLog "Supervisor stopping (PID=$PID)."
      try { $mutex.ReleaseMutex() } catch {}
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
    $runValue = ('wscript.exe //B "{0}" "{1}"' -f $VbsPath, $Distro)
    Set-ItemProperty -Path $RunKey -Name $RunName -Value $runValue
    Write-Output "[keepalive] Updated Windows logon auto-start ($RunName -> silent wscript)."

    try {
      Register-WatchdogTask
      Write-Output "[keepalive] Installed Windows Task Scheduler watchdog (${TaskName}: AtLogOn + every 2 min self-heal)."
    } catch {
      Write-Warning ("[keepalive] Could not register Scheduled Task (" + $_.Exception.Message + "); HKCU logon auto-start is still active.")
    }

    # Restart supervisor cleanly so it runs detached under Task Scheduler / WMI
    foreach ($supervisor in @(Get-SupervisorProcesses)) {
      Stop-Process -Id $supervisor.ProcessId -Force -ErrorAction SilentlyContinue
    }
    foreach ($orphan in @(Get-KeepAliveProcesses)) {
      Stop-Process -Id $orphan.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-KeepAlive
  }
  "uninstall" {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
    Write-Output "[keepalive] Removed Windows logon auto-start ($RunName)."
    $task = Get-WatchdogTask
    if ($task) {
      Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
      Write-Output "[keepalive] Removed Windows Scheduled Task ($TaskName)."
    }
    Stop-KeepAlive
  }
  "status" {
    $supervisors = @(Get-SupervisorProcesses)
    $procs = @(Get-KeepAliveProcesses)
    $auto = (Get-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue).$RunName
    $task = Get-WatchdogTask
    $taskStatus = if ($task) { "$($task.State) ($TaskName)" } else { "NOT INSTALLED" }

    Write-Output ("Supervisor         : " + $(if ($supervisors.Count -gt 0) { "RUNNING (PID: $($supervisors[0].ProcessId))" } else { "STOPPED" }))
    Write-Output ("Keep-alive process : " + $(if ($procs.Count -gt 0) { "RUNNING (PID: $($procs[0].ProcessId))" } else { "STOPPED" }))
    Write-Output ("Scheduled Task     : " + $taskStatus)
    Write-Output ("Windows logon Run  : " + $(if ($auto) { "ENABLED ($auto)" } else { "DISABLED" }))
    try {
      $runningContainers = @(& wsl.exe --distribution $Distro --exec sh -lc "docker ps --filter 'name=harmony-auralis-' --format '{{.Names}}'" 2>$null | Where-Object { $_ -and $_.Trim() -ne "" })
      Write-Output ("Docker containers  : $($runningContainers.Count) running (" + ($runningContainers -join ", ") + ")")
    } catch {
      Write-Output "Docker containers  : unavailable"
    }
  }
}
