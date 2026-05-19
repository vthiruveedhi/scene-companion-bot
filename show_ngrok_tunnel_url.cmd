@echo off
setlocal

powershell -NoProfile -Command ^
  "try {" ^
  "  $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 5;" ^
  "  $url = $resp.tunnels | Where-Object { $_.public_url -like 'https://*' } | Select-Object -ExpandProperty public_url -First 1;" ^
  "  if ($url) { Write-Host $url } else { Write-Host 'No active ngrok HTTPS tunnel found.'; exit 1 }" ^
  "} catch {" ^
  "  Write-Host 'ngrok is not running or the local API is unavailable.'; exit 1" ^
  "}"

endlocal
