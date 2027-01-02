# Register (or remove) the Windows scheduled task that runs scripts\fetch-mail.ps1.
# It runs as you, only while you are signed in. Preview with -WhatIf.
#   .\scripts\register-mail-task.ps1 -EveryHours 6
#   .\scripts\register-mail-task.ps1 -Remove
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidateRange(1, 24)][int]$EveryHours = 6,
    [string]$TaskName = 'Jobwatch fetch mail',
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'

if ($Remove) {
    if ($PSCmdlet.ShouldProcess($TaskName, 'Remove scheduled task')) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    return
}

$script = Join-Path $PSScriptRoot 'fetch-mail.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
    "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"")
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
    -RepetitionInterval (New-TimeSpan -Hours $EveryHours)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15)

if ($PSCmdlet.ShouldProcess($TaskName, "Register: every $EveryHours hour(s), $script")) {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Description 'Read job-alert mail (read-only) into Jobwatch.' -Force
}
