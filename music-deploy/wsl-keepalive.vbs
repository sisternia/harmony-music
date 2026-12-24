' Silent background launcher for Harmony Auralis WSL2 Keep-Alive Supervisor.
' Uses window style 0 so Windows logon & Task Scheduler runs never flash a console window.
Option Explicit
Dim shell, fs, distro, scriptPath, command
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
distro = "Ubuntu-22.04"
If WScript.Arguments.Count > 0 Then distro = WScript.Arguments(0)
If InStr(distro, Chr(34)) > 0 Then WScript.Quit 2
scriptPath = fs.BuildPath(fs.GetParentFolderName(WScript.ScriptFullName), "manage-wsl-keepalive.ps1")
command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File " & Chr(34) & scriptPath & Chr(34) & " -Action supervise -Distro " & Chr(34) & distro & Chr(34)
shell.Run command, 0, False
