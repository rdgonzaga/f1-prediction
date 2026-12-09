# Runs `f1pred next --publish --notify` hourly from Fri 16:00 to Mon 18:00 Manila: earliest sprint quali (China) lands Fri afternoon, latest result (Vegas) lands Mon afternoon. -Remove takes it off again.
param([switch]$Remove)

$name = "f1pred next"
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed the '$name' task."
    return
}

$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$log = Join-Path $root "data\next.log"
if (-not (Test-Path $python)) { throw "No $python; set up the .venv first." }

$action = New-ScheduledTaskAction -Execute $python -Argument "-m f1pred next --publish --notify --log `"$log`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Friday -At 16:00
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At 16:00 -RepetitionInterval (New-TimeSpan -Hours 1) `
    -RepetitionDuration (New-TimeSpan -Hours 74)).Repetition
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force `
    -Description "Predicts after quali and scores after the race, then pushes site/. Log: $log" | Out-Null
Write-Output "Scheduled '$name' hourly from Fri 16:00 to Mon 18:00. Log: $log"
