@echo off
setlocal

powershell -NoProfile -Command ^
  "$targets = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'ngrok.exe' }; " ^
  "if (-not $targets) { Write-Host 'No ngrok tunnel is running.'; exit 0 } " ^
  "foreach ($proc in $targets) { taskkill /PID $proc.ProcessId /F | Out-Null; Write-Host ('Stopped ngrok PID ' + $proc.ProcessId) }"

endlocal
