' Keeps the Ubuntu-22.04 WSL distro (Docker + Cloudflare Tunnel) running silently
' in the background even after all Ubuntu terminal windows are closed.
' Stop anytime with: powershell -ExecutionPolicy Bypass -File music-deploy\manage-wsl-keepalive.ps1 -Action stop
Set shell = CreateObject("WScript.Shell")
shell.Run "wsl.exe -d Ubuntu-22.04 --exec sleep infinity", 0, False

