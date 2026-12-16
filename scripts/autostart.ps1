# Bat/tat Souler tu chay khi dang nhap Windows (Task Scheduler, khong can quyen admin).
# (File nay viet khong dau vi Windows PowerShell 5.1 doc sai tieng Viet trong file khong co BOM.)
#   powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -On
#   powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -Off
param([switch]$On, [switch]$Off)

$name = "Souler"
$repo = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $repo ".venv\Scripts\pythonw.exe"

if ($On) {
    if (-not (Test-Path $pyw)) { throw "Khong thay $pyw. Hay chay 'uv sync' trong $repo truoc." }
    $action = New-ScheduledTaskAction -Execute $pyw -Argument "-m souler run" -WorkingDirectory $repo
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Da bat: Souler se tu chay moi khi ban dang nhap Windows."
} elseif ($Off) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Da tat tu chay Souler."
} else {
    Write-Host "Dung -On de bat, -Off de tat."
}
